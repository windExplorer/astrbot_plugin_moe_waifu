# -*- coding: utf-8 -*-
"""萌萌今日老婆 · 角色库工坊后端（AstrBot 插件 Page 桥接 API）。

路由前缀 ``/astrbot_plugin_moe_waifu``，前端经 ``window.AstrBotPluginPage`` 桥调用
（Dashboard 登录墙内，仅管理员使用）。返回信封遵循 AstrBot 桥接约定：
  成功 → {"status": "ok", "data": ...}
  失败 → {"status": "error", "message": "..."}

试画走后台 job + 前端轮询（萌绘单张 20~120s，不能占着 HTTP 请求等）。
试画没有真实聊天事件——萌绘 handler 会校验 event 类型，这里合成一个最小
AstrMessageEvent 桩（platform=webui）；构造失败回落 None（萌绘自行回落
_last_event，再不行就报错，绝不影响主流程）。
"""
from __future__ import annotations

import asyncio
import base64
import functools
import hashlib
import io
import json
import re
import shutil
import time
import traceback
from pathlib import Path

try:  # AstrBot 运行期
    from astrbot.api import logger
except Exception:  # pragma: no cover - 本地平铺调试
    import logging

    logger = logging.getLogger("moe_waifu")

try:  # quart 是 AstrBot 的运行期依赖
    from quart import request
except Exception:  # pragma: no cover
    request = None  # type: ignore

try:  # 双形态导入（包内正常加载 / 平铺调试）
    from . import pool, draw, prompt_gen, batch_fill, avatars, fixed_themes
except ImportError:  # pragma: no cover
    import pool  # type: ignore
    import draw  # type: ignore
    import prompt_gen  # type: ignore
    import batch_fill  # type: ignore
    import avatars  # type: ignore
    import fixed_themes  # type: ignore

ROUTE_PREFIX = "/astrbot_plugin_moe_waifu"
PLUGIN_NAME = "astrbot_plugin_moe_waifu"

# 后台试画 job 上限（超出时先清理最旧的已完成 job）
_JOB_KEEP = 40


def ok(data=None) -> dict:
    return {"status": "ok", "data": data if data is not None else {}}


def err(message: str) -> dict:
    return {"status": "error", "message": str(message)}


def _q(name: str, default=None):
    if request is None:
        return default
    try:
        return request.args.get(name, default)
    except Exception:
        return default


async def _body() -> dict:
    if request is None:
        return {}
    try:
        data = await request.get_json(silent=True)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _pools_dir(plugin) -> Path:
    return Path(plugin._data_dir) / "pools"


def _disabled_tags_of(plugin) -> set:
    """停用标签集合（配置 disabled_user_tags，逗号分隔）——抽卡候选过滤用。"""
    return set(pool.parse_user_tags(str(plugin._cfg("disabled_user_tags", "") or "")))


def _load_pack_file(plugin, pack_name: str) -> tuple | None:
    """按卷名读卷数据，返回 (虚拟 path, data)；不存在返回 None。

    v0.69.0 DB 真源：data 来自 `store.load_pack_data`（内存 dict），不再是磁盘文件。
    返回的 path 仍是 `pools/<name>.json` 形状——调用方把它当句柄传给 `_json_save`，
    后者靠 `path.parent.name == "pools"` 判定走 DB 写入，调用方无需改动。
    """
    store_obj = getattr(plugin, "_store", None)
    pack_name = str(pack_name or "").strip()
    if store_obj is not None and hasattr(store_obj, "load_pack_data"):
        try:
            data = store_obj.load_pack_data(pack_name)
        except Exception as exc:
            logger.error(f"[{PLUGIN_NAME}] 卷读取失败（DB）{pack_name}: {exc}")
            return None
        if data is None:
            return None
        return _pools_dir(plugin) / f"{pack_name}.json", data
    # 兜底：无 store（早期初始化 / 独立工具）时仍读旧 JSON 底稿
    path = _pools_dir(plugin) / f"{pack_name}.json"
    if not path.is_file():
        return None
    try:
        return path, _json_load(path)
    except Exception as exc:
        logger.error(f"[{PLUGIN_NAME}] 卷文件解析失败 {path.name}: {exc}")
        return None


def _json_load(path: Path) -> dict:
    import json

    return json.loads(Path(path).read_text(encoding="utf-8"))


# v0.25.0：卷文件落盘后的同步回调（写 JSON → 同步新表）——v0.69.0 起仅作兼容保留，
# 真机写路径已走 _PACK_SAVE 直接落 DB，不再触发它。
_PACK_SYNC = None
# v0.69.0：DB 真源写入回调（data dict → store.save_pack_data）。register() 时挂上。
_PACK_SAVE = None


def set_pack_sync(fn) -> None:
    """兼容旧钩子（None = 不同步）。register() 时挂 store.sync_pack_file。"""
    global _PACK_SYNC
    _PACK_SYNC = fn


def set_pack_save(fn) -> None:
    """设置 DB 真源写入回调（None = 未挂，回退写 JSON 文件）。"""
    global _PACK_SAVE
    _PACK_SAVE = fn


def _json_save(path: Path, data) -> None:
    import json

    path = Path(path)
    # v0.69.0：pools/ 下的角色卷直接写 DB，不再落 JSON 文件——JSON 退为只读底稿/导出格式。
    if path.parent.name == "pools" and _PACK_SAVE is not None:
        try:
            _PACK_SAVE(data)
            return
        except Exception:
            logger.error(f"[{PLUGIN_NAME}] 卷写入 DB 失败 {path.name}\n"
                         f"{traceback.format_exc()}")
            raise  # 真源写失败必须让 handler 报错，不能静默回落文件造成双源不一致
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    # 兼容：无 DB 钩子时（早期初始化 / 独立工具）仍按旧方式同步
    if _PACK_SYNC is not None and path.parent.name == "pools":
        try:
            _PACK_SYNC(path)
        except Exception:
            logger.warning(f"[{PLUGIN_NAME}] 卷同步新表失败 {path.name}\n"
                           f"{traceback.format_exc()}")


# ---------- 类型注册表与卷收敛（v0.68.0） ----------
# 用户口径：卷收敛为「类型」——类型可自定义添加（内置 动漫/游戏/其他），
# 每个类型一个卷文件（pools/<类型key>.json），卷对用户不可见，心智只剩
# 「类型 + 作品」两层。作品（series）仍是自由文本，不受任何限制。

def _types_path(plugin) -> Path:
    return Path(plugin._data_dir) / "category_types.json"


def safe_type_key(name: str) -> str:
    """类型名 → 卷 key / 文件名（去文件系统非法字符，限长 24）。"""
    s = re.sub(r'[\\/:*?"<>|\r\n\t]', "", str(name or "")).strip()[:24]
    return s


def _builtin_types() -> list:
    return [{"key": "anime", "title": "动漫", "builtin": True},
            {"key": "game", "title": "游戏", "builtin": True},
            {"key": "other", "title": "其他", "builtin": True}]


def load_type_registry(plugin) -> list:
    """类型注册表：内置三类型 + 用户自定义（category_types.json 的 custom 列表）。

    key 全局唯一、title 也不得与现有 key/title 重名（避免「游戏」出现两份）。
    """
    types = _builtin_types()
    keys = {t["key"] for t in types}
    titles = {t["title"] for t in types}
    try:
        data = _json_load(_types_path(plugin))
        for t in (data.get("custom") or []):
            if not isinstance(t, dict):
                continue
            k = str(t.get("key") or "").strip()
            title = str(t.get("title") or "").strip()
            if not k or k in keys or title in titles:
                continue
            types.append({"key": k, "title": title or k, "builtin": False})
            keys.add(k)
            titles.add(title or k)
    except FileNotFoundError:
        pass
    except Exception:
        logger.warning(f"[{PLUGIN_NAME}] 类型注册表读取失败，只用内置类型\n"
                       f"{traceback.format_exc()}")
    return types


def _save_type_registry(plugin, custom: list) -> None:
    _types_path(plugin).write_text(
        json.dumps({"custom": custom}, ensure_ascii=False, indent=2),
        encoding="utf-8")


def _rename_pack_file(plugin, old_key: str, new_key: str, title: str) -> None:
    """卷文件改键名：pools/<old>.json → pools/<new>.json（旧文件进回收站）。"""
    old_fp = Path(plugin._data_dir) / "pools" / f"{old_key}.json"
    if not old_fp.is_file():
        return
    data = _json_load(old_fp)
    data["pack"] = new_key
    data["title"] = title
    _json_save(Path(plugin._data_dir) / "pools" / f"{new_key}.json", data)
    _trash_files(plugin, [f"pools/{old_key}.json"])


def migrate_pack_collapse(plugin) -> dict:
    """卷收敛迁移（v0.68.0，幂等；v0.69.0 DB 真源后改在 DB 上做）。

    非标准卷（历史导入的 wuthering_waves / gal / demo / imported…）按条目
    类型并入固定类型卷（anime/game/other + 自定义类型）；gal 一次性并入游戏；
    同 id 冲突保留资产分高的一份；旧卷的 packs 记录由 `delete_pack` 清掉
    （角色行随 save_pack_data 重写挂到新卷）。旧 JSON 底稿原地冻结、不删不动。

    前置条件：`migrate_relational` 已把老用户 JSON 灌进 DB。DB 为空时直接返回
    （首启灌库还没做，交给调用方排序）。
    """
    store_obj = getattr(plugin, "_store", None)
    if store_obj is None or not hasattr(store_obj, "load_packs"):
        return {"merged": 0, "removed_packs": []}
    packs = store_obj.load_packs()
    if not packs:
        return {"merged": 0, "removed_packs": []}
    types = load_type_registry(plugin)
    canonical = {t["key"] for t in types}
    titles = {t["key"]: t["title"] for t in types}
    # 卷名 → 卷 dict（DB 已是真源）
    files: dict = {p["pack"]: dict(p) for p in packs}
    merged_total, removed_packs = 0, []
    # 1) 标准卷内的 gal → game 重写
    for key in list(files):
        if key not in canonical:
            continue
        d = files[key]
        changed = False
        for raw in d["entries"]:
            if isinstance(raw, dict) and str(raw.get("category") or "").strip().lower() == "gal":
                raw["category"] = "game"
                changed = True
        if changed:
            store_obj.save_pack_data(d)
    # 2) 非标准卷 → 按条目类型并入标准卷
    for key in list(files):
        if key in canonical:
            continue
        d = files[key]
        if not d.get("enabled", True):
            logger.info(f"[{PLUGIN_NAME}] 卷收敛：停用卷 {key} 的角色一并并入"
                        "（如需排除请用标签或关闭 verified）")
        for raw in d["entries"]:
            if not isinstance(raw, dict):
                continue
            cat = pool.normalize_category(raw.get("category"))
            if cat not in canonical:
                cat = "other"
            raw["category"] = cat
            if cat not in files:
                files[cat] = {"pack": cat, "title": titles.get(cat, cat),
                              "enabled": True, "entries": []}
            target = files[cat]
            cid = str(raw.get("id") or "").strip()
            dup_idx = next((i for i, r in enumerate(target["entries"])
                            if isinstance(r, dict)
                            and str(r.get("id") or "").strip() == cid), None) if cid else None
            if dup_idx is not None:
                if pool.asset_score(raw, 0) > pool.asset_score(
                        target["entries"][dup_idx], 0):
                    target["entries"][dup_idx] = raw
                continue
            target["entries"].append(raw)
            merged_total += 1
        removed_packs.append(key)
    # 3) 写回标准卷（DB，move=True 允许跨卷改 pack_id）+ 删旧卷记录
    for key in canonical:
        if key in files:
            store_obj.save_pack_data(files[key], move=True)
    for key in removed_packs:
        store_obj.delete_pack(key)
    if removed_packs:
        logger.info(f"[{PLUGIN_NAME}] 卷收敛完成：并入 {merged_total} 个角色，"
                    f"移除卷 {removed_packs}（旧 JSON 底稿原地冻结）")
    return {"merged": merged_total, "removed_packs": removed_packs}


def _version_of() -> str:
    """本模块**加载时**读到的 metadata.yaml version（带 v 前缀）。

    ⚠️ 不能找 plugin._plugin_version —— 那是 main.py 的模块级函数而非类方法，
    hasattr 永远 False，页面版本号就会显示成 v?（v0.3.1 及以前真机如此）。

    v0.35.0 起改为**导入时读一次并缓存**（此前每次请求都重读磁盘）：
    页面版本号必须反映「正在运行的代码」而不是「磁盘上的文件」。文件更新了
    但插件没重载时，旧模块继续跑旧代码——若按磁盘读，顶栏显示新版号、
    /queue/list 等新端点却 404（v0.34.2 真机「队列一直空闲」的根因），
    版本号在撒谎；缓存于导入时，旧模块如实显示旧版号，一眼可辨。
    """
    return _VERSION_AT_IMPORT


_VERSION_AT_IMPORT = ""
try:
    _t = (Path(__file__).resolve().parent / "metadata.yaml").read_text(encoding="utf-8")
    _m = re.search(r"(?m)^\s*version:\s*v?([0-9][^\s#]*)", _t)
    if _m:
        _VERSION_AT_IMPORT = f"v{_m.group(1).strip()}"
    del _t, _m
except Exception:
    pass


_THUMB_CACHE: dict = {}
# v0.18.2：立绘缩略也进这份缓存（切角色要重取一整墙图），给个上限防常驻内存
# 无限涨。每条上限约 40~60KB（420px JPEG base64），600 条约 30MB 封顶。
_THUMB_CACHE_MAX = 600


def _trim_thumb_cache() -> None:
    """超上限按插入顺序丢最旧的（dict 保序；近似 LRU 足够，不必精确）。"""
    while len(_THUMB_CACHE) > _THUMB_CACHE_MAX:
        try:
            _THUMB_CACHE.pop(next(iter(_THUMB_CACHE)))
        except (StopIteration, KeyError):  # pragma: no cover - 并发删同名键
            break


def _thumb_cached(path, max_w: int = 160) -> str | None:
    """缩略 data URL（带 mtime+size 缓存）：/pools 每次装载都会全量重取，别每次重编码。

    缓存键含路径与宽度；stamp 同时看 mtime 与文件大小——图片被原地覆盖
    但 mtime 精度不足（1s 内 / copy2 保留 mtime）时，旧 data URL 不会继续命中
    （v0.10.1：设完封面仍是旧图的次要隐患）。

    v0.18.2：`/portraits/list` 也改走这里——切角色要重新编码一整墙立绘（每张
    420px JPEG，几十毫秒），真机上就是「换角色后要等 1~3 秒」的主要开销。
    """
    p = Path(path)
    if not p.is_file():
        return None
    key = f"{p}|{max_w}"
    try:
        stat = p.stat()
        stamp = (stat.st_mtime, stat.st_size)
    except Exception:
        return None
    cached = _THUMB_CACHE.get(key)
    if cached and cached[0] == stamp:
        return cached[1]
    durl = _thumb_data_url(str(p), max_w)
    _THUMB_CACHE[key] = (stamp, durl)
    _trim_thumb_cache()
    return durl


def _safe_data_file(plugin, path: str) -> Path | None:
    """校验图片路径可用作封面/参考图：绝对路径必须落在 data 目录内，
    相对路径按 data 目录解析；文件必须存在。返回可用的 Path 或 None。"""
    p = str(path or "").strip()
    if not p:
        return None
    try:
        fp = Path(p)
        if not fp.is_absolute():
            fp = Path(plugin._data_dir) / fp
        fp = fp.resolve()
        data_root = Path(plugin._data_dir).resolve()
        if data_root not in fp.parents and fp != data_root:
            return None
        return fp if fp.is_file() else None
    except Exception:
        return None


def _image_rel_key(plugin, fp: Path | None, raw: str) -> str:
    """图片在 data 目录下的正斜杠相对路径——显示名映射表的统一 key。

    调用方可能传相对路径，也可能传绝对路径；统一归一后前端拿同一个 key
    读写名字，不会因为书写形式不同而映射出两份名字。
    """
    if fp is not None:
        try:
            return fp.relative_to(Path(plugin._data_dir).resolve()).as_posix()
        except Exception:
            pass
    return str(raw or "").strip().replace("\\", "/")


def _attach_image_names(plugin, items: list, path_key: str = "path") -> list:
    """给图片列表项补 `display_name`（v0.82.0）：只读映射，不改路径。

    一个列表一次批量查，避免每张图一次 SQL。各列表的路径字段不统一
    （立绘是 `file`，参考图 / 全局图库是 `path`），所以允许指定 key；
    没有映射的项返回空串，前端继续回落文件名 / #序号。
    """
    out = list(items or [])
    if not out:
        return out
    st = getattr(plugin, "_store", None)
    keys = {}
    for it in out:
        raw = (it.get(path_key) or it.get("file") or it.get("abs")) if isinstance(it, dict) else ""
        # v0.83.1：这里必须和 /image/name 写映射时同一套归一。角色 refs 里
        # 可能存绝对路径，直接拿 raw 当 key 会永远查不到 ✎ 改过的名字。
        key = _image_rel_key(plugin, _safe_data_file(plugin, str(raw or "")), str(raw or ""))
        if key:
            keys[id(it)] = key
    names = (st.get_image_names(list(keys.values()))
             if st is not None and hasattr(st, "get_image_names") and keys else {})
    for it in out:
        if isinstance(it, dict):
            it["display_name"] = names.get(keys.get(id(it), ""), "")
    return out


def _works_meta_path(plugin) -> Path:
    return Path(plugin._data_dir) / "works_meta.json"


def _load_works_meta(plugin) -> dict:
    try:
        data = _json_load(_works_meta_path(plugin))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_works_meta(plugin, data: dict) -> None:
    _json_save(_works_meta_path(plugin), data)


def _char_cover_path(plugin, entry: dict) -> str | None:
    """角色封面路径：entry.cover 优先，其次第一张立绘。返回绝对路径或 None。"""
    cover = str(entry.get("cover") or "").strip()
    if cover:
        fp = _safe_data_file(plugin, cover)
        if fp is not None:
            return str(fp)
    if plugin._store:
        rows = plugin._store.list_portraits(entry["id"])
        if rows:
            fp = Path(plugin._data_dir) / rows[0]["file"]
            if fp.is_file():
                return str(fp)
    return None


def _set_entry_field(plugin, cid: str, mutate) -> str | None:
    """找到包含该角色的卷文件，mutate(e_normalized, raw_entry) 原地改，写回。
    返回卷名；找不到返回 None。"""
    for pack in pool.load_packs(_pools_dir(plugin), logger):
        loaded = _load_pack_file(plugin, pack["pack"])
        if loaded is None:
            continue
        path, data = loaded
        entries = data.get("entries") if isinstance(data.get("entries"), list) else []
        changed = False
        for raw in entries:
            e = pool.normalize_entry(raw, pack["pack"])
            if e and e["id"] == cid:
                mutate(e, raw)
                changed = True
                break
        if changed:
            _json_save(path, data)
            return pack["pack"]
    return None


def _thumb_data_url(image_path: str, max_w: int = 420) -> str | None:
    """图片 → 缩略 data URL（JPEG）；失败返回 None。"""
    try:
        from PIL import Image

        with Image.open(image_path) as img:
            w, h = img.size
            if w > max_w:
                img = img.resize((max_w, max(1, round(h * max_w / w))), Image.LANCZOS)
            buf = io.BytesIO()
            img.convert("RGB").save(buf, "JPEG", quality=82)
        return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        return None


def _synthetic_event():
    """工坊试画用的最小 AstrMessageEvent 桩（platform=webui）。

    萌绘 handler 会 ``isinstance(event, AstrMessageEvent)`` 校验，无效时回落
    它自己的 _last_event（可能是任何会话的最后一条消息）——桩事件保证
    「工坊里试画」不借用聊天会话上下文。构造失败返回 None（行为退化为萌绘默认）。
    """
    try:
        from types import SimpleNamespace

        from astrbot.core.platform.astrbot_message import AstrBotMessage
        from astrbot.core.platform.astr_message_event import AstrMessageEvent
        from astrbot.core.platform.platform_metadata import PlatformMetadata

        msg = AstrBotMessage()
        try:
            from astrbot.core.platform.astrbot_message import MessageType

            msg.type = MessageType.OtherMessage
        except Exception:
            msg.type = "OtherMessage"
        msg.self_id = "moe_waifu_workshop"
        msg.session_id = "moe_waifu_workshop"
        msg.message_id = f"waifu_workshop_{int(time.time() * 1000)}"
        msg.sender = SimpleNamespace(user_id="waifu_workshop", nickname="工坊", avatar_url="")
        msg.message = []
        msg.message_str = ""
        msg.raw_message = ""
        meta = PlatformMetadata(name="webui", description="萌萌今日老婆 工坊", id="moe_waifu_workshop")
        return AstrMessageEvent("", msg, meta, "moe_waifu_workshop")
    except Exception:
        # 构造失败返回 None：萌绘 v7.8.4 起会把「外部调用 + 无事件」按无头模式
        # 处理，不再直接报「未能获取到会话事件」；这里留日志便于排查原因。
        logger.warning(f"[{PLUGIN_NAME}] 合成事件构造失败（萌绘将按无会话模式处理）\n"
                       f"{traceback.format_exc()}")
        return None


# ---------- 角色库 ----------

async def h_pools(plugin) -> dict:
    packs = pool.load_packs(_pools_dir(plugin), logger)
    counts: dict = {}
    thumbs: dict = {}
    cover_paths: dict = {}
    out_packs = []
    for pack in packs:
        entries = []
        for raw in pack["entries"]:
            entry = pool.normalize_entry(raw, pack["pack"])
            if entry is None:
                continue
            if entry["id"] not in counts:
                rows = plugin._store.list_portraits(entry["id"]) if plugin._store else []
                counts[entry["id"]] = len(rows)
                # 卡片视图封面（v0.5.0）：角色 cover 优先 → 首张立绘
                cover_fp = _char_cover_path(plugin, entry)
                if cover_fp:
                    # 420（v0.7.0）：角色卡封面在卡上显示约 260px，160 太糊
                    thumbs[entry["id"]] = _thumb_cached(cover_fp, 420)
                cover_paths[entry["id"]] = cover_fp
            entry["cover_path"] = cover_paths.get(entry["id"])
            entries.append(entry)
        out_packs.append({"pack": pack["pack"], "title": pack["title"],
                          "enabled": pack["enabled"], "entries": entries})
    anima_ready = draw._get_tool_handler(plugin.context, "comfyui_draw") is not None
    return ok({
        "packs": out_packs,
        "counts": counts,
        "thumbs": thumbs,
        "cover_paths": cover_paths,
        "version": _version_of(),
        "anima_ready": anima_ready,
        # v0.68.0：类型注册表（内置 + 自定义），前端下拉 / 筛选全读它
        "categories": load_type_registry(plugin),
        "quota": int(plugin._cfg("portraits_per_char", 5)),
        "draw_timeout": int(plugin._cfg("draw_timeout", 120)),
        "allow_unverified": bool(plugin._cfg("allow_unverified", False)),
    })


async def h_save_entry(plugin) -> dict:
    """单条角色保存（v0.69.0 DB 真源，卷维度删：pack 即 category）。

    旧版在 JSON 层做「扫所有卷找 owner → 摘原卷 → 写目标卷」三步移动；
    DB 真源后 char_id 全库唯一、category 就是那一列——移动=改 category，
    一步 `store.save_entry` 完成，且保留 merge_saved_entry 的资产合并语义
    （strategy.refs / cover / profile / avatar 不丢）。
    """
    body = await _body()
    pack_name = str(body.get("pack") or "").strip()
    entry = body.get("entry")
    if not pack_name or not isinstance(entry, dict):
        return err("缺少 pack 或 entry 字段")
    if pack_name not in {t["key"] for t in load_type_registry(plugin)}:
        return err(f"未知类型：{pack_name}（请先在「类型管理」里添加）")
    normalized = pool.normalize_entry(entry, pack_name)
    if normalized is None:
        return err("条目不完整：id / name 必填（tags_en 可留空，后补即可）")
    st = getattr(plugin, "_store", None)
    if st is None or not hasattr(st, "save_entry"):
        return err("角色库尚未初始化（DB 不可用）")
    existing = st.find_entry(normalized["id"])
    merged = pool.merge_saved_entry(existing, normalized) if existing else normalized
    if not str(merged.get("added_at") or "").strip():
        try:
            merged["added_at"] = plugin._today()
        except Exception:
            merged["added_at"] = time.strftime("%Y-%m-%d")
    res = st.save_entry(merged, pack_name)
    if res.get("moved_from"):
        logger.info(f"[{PLUGIN_NAME}] 角色跨类型移动：{normalized['id']}"
                    f" {res['moved_from']} -> {pack_name}")
    return ok({"replaced": res["replaced"], "moved_from": res["moved_from"],
               "entry": res["entry"]})


async def h_export_pack(plugin) -> dict:
    """v0.69.0：DB→JSON 导出（备份 / 分享用）。

    JSON 在这里只是**导出格式**，不是真源——与 `/pools/import` 对称：导入是
    JSON→DB 的边界转换，导出是 DB→JSON 的边界转换。返回与 seed_pool.json
    同构的卷数组（pack/title/enabled/entries），调用方可存文件或分享。
    可选 body.type：只导出指定类型卷。
    """
    store_obj = getattr(plugin, "_store", None)
    if store_obj is None or not hasattr(store_obj, "export_packs"):
        return err("角色库尚未初始化（DB 不可用）")
    packs = store_obj.export_packs()
    try:
        body = await _body()
        only = str(body.get("type") or "").strip()
        if only:
            packs = [p for p in packs if str(p.get("pack") or "") == only]
    except Exception:
        pass  # 无 body / GET 调用时导出全部
    return ok({"packs": packs, "total": sum(len(p.get("entries") or []) for p in packs)})


async def h_import_pack(plugin) -> dict:
    """批量导入角色：把粘贴/上传的 JSON 按类型落卷（卷收敛后无「目标卷」）。

    接受两种 JSON 形态：
      - 整卷对象：{"pack": "卷名", "title": "...", "entries": [ {...}, ... ]}
      - 纯数组：[{...}, ...]
    每条需含 id / name（tags_en 可留空，走 normalize_entry 校验，不合格整条跳过）。

    v0.23.0：查重范围扩到**全库**——同 id 已存在算重复；overwrite 开启时只用
    导入内容更新基础字段，`strategy` / `cover` / `verified` 全部保留本地值。
    同名同作品但 id 不同的不自动合并，交给「重复角色」工具处理。

    v0.29.0：可选 `series`——导入的条目统一归到该作品，留空按条目自带。

    v0.67.0：新增可选 `category`（导入时可选类型）；条目没写 series → 并入
    「其他」作品。

    v0.68.0：卷收敛——**pack 由条目类型决定，不再有目标卷 / JSON 自带 pack**：
    选了类型 = 全部落该类型卷；未选 = 按条目自带 category（gal→game），条目
    没写 → other 卷。跨类型覆盖不再生效（同 id 已存在于其他类型时跳过并提示
    用编辑抽屉改类型——那是移动语义，走合并保资产）。
    """
    body = await _body()
    text = str(body.get("text") or "").strip()
    series_override = str(body.get("series") or "").strip()[:60]
    overwrite = bool(body.get("overwrite", False))
    category = str(body.get("category") or "").strip().lower()
    if category == "gal":
        category = "game"
    types = load_type_registry(plugin)
    type_keys = {t["key"] for t in types}
    type_titles = {t["key"]: t["title"] for t in types}
    if category and category not in type_keys:
        return err(f"未知类型：{category}（请先在「类型管理」里添加）")
    if not text:
        return err("请粘贴或上传 JSON 文本")
    try:
        obj = json.loads(text)
    except Exception as exc:
        return err("JSON 解析失败：" + str(exc)[:120])
    if isinstance(obj, dict):
        entries = obj.get("entries")
    elif isinstance(obj, list):
        entries = obj
    else:
        return err("JSON 需为「角色数组」或「{pack, entries}」对象")
    if not isinstance(entries, list) or not entries:
        return err("entries 为空或非数组")
    good, skipped = [], []
    for raw in entries:
        e = pool.normalize_entry(raw, "other")
        if e:
            # 类型路由：选了类型 = 全部落该类型；未选 = 按条目自带（gal→game），
            # 条目没写 → other。注册表之外的类型落 other。
            cat = category or pool.normalize_category(raw.get("category"))
            if cat not in type_keys:
                cat = "other"
            e["category"] = cat
            e["pack"] = cat
            if series_override:
                e["series"] = series_override
            if not str(e["series"] or "").strip():
                e["series"] = "其他"   # 未选作品且条目没写 → 并入「其他」作品
            good.append(e)
        else:
            skipped.append({"id": str((raw or {}).get("id")
                                      or (raw or {}).get("name") or "?"),
                            "reason": "字段不合法"})
    if not good:
        return err("没有合法条目（每条需 id / name；tags_en 可留空）")

    pools_dir = _pools_dir(plugin)
    pools_dir.mkdir(parents=True, exist_ok=True)
    # 全库索引（id / 名字+作品）→ (卷名, 条目下标)；同时缓存卷文件内容，
    # 覆盖写回时按卷批量保存，避免逐条读写把同一卷改花。
    by_id: dict = {}
    by_ns: dict = {}
    pack_data: dict = {}
    for p in pool.load_packs(pools_dir, logger):
        loaded = _load_pack_file(plugin, p["pack"])
        if loaded is None:
            continue
        path, data = loaded
        if not isinstance(data, dict):
            continue
        if not isinstance(data.get("entries"), list):
            data["entries"] = []
        pack_data[p["pack"]] = (path, data)
        for idx, raw in enumerate(data["entries"]):
            ne = pool.normalize_entry(raw, p["pack"])
            if not ne:
                continue
            by_id.setdefault(ne["id"], (p["pack"], idx))
            ns = (str(ne["name"]).strip().lower(),
                  str(ne["series"] or "").strip().lower())
            if ns[0]:
                by_ns.setdefault(ns, (p["pack"], idx))

    added = updated = dup_skipped = 0
    dirty: set = set()
    touched: list = []
    created = False
    # 按（最终）类型分组写回：每类一个卷文件（v0.68.0：卷=类型）
    groups: dict = {}
    for e in good:
        groups.setdefault(e["pack"], []).append(e)
    for pack_name in sorted(groups):
        target_path = pools_dir / f"{pack_name}.json"
        if pack_name not in pack_data:
            created = True
            pack_data[pack_name] = (target_path, {
                "pack": pack_name,
                "title": type_titles.get(pack_name, pack_name),
                "enabled": True, "entries": []})
        _, target_data = pack_data[pack_name]
        if not isinstance(target_data.get("entries"), list):
            target_data["entries"] = []
        target_data["pack"] = pack_name
        target_data["title"] = (target_data.get("title")
                                or type_titles.get(pack_name, pack_name))
        target_data["enabled"] = bool(target_data.get("enabled", True))
        touched.append(pack_name)
        for e in groups[pack_name]:
            cid = e["id"]
            ns = (str(e["name"]).strip().lower(),
                  str(e["series"] or "").strip().lower())
            if cid in by_id:
                loc = by_id[cid]
                if overwrite and loc[0] == pack_name and loc[0] in pack_data:
                    _, data = pack_data[loc[0]]
                    lst = data["entries"]
                    if 0 <= loc[1] < len(lst):
                        cur_e = pool.normalize_entry(lst[loc[1]], loc[0])
                        # 索引可能因脏数据（非 dict 条目被装载层过滤）错位，
                        # 写回前再对一次 id，绝不误改别的角色。
                        if cur_e and cur_e["id"] == cid:
                            lst[loc[1]] = pool.merge_imported_entry(lst[loc[1]], e)
                            updated += 1
                            dirty.add(loc[0])
                            continue
                reason = "全库已存在" + ("" if overwrite else "（未开启覆盖）")
                if overwrite and loc[0] != pack_name:
                    reason = (f"已存在于类型「{type_titles.get(loc[0], loc[0])}」"
                              "（改类型请用编辑抽屉，移动会保留参考图等资产）")
                dup_skipped += 1
                skipped.append({"id": cid, "reason": reason})
                continue
            if ns[0] and ns in by_ns:
                dup_skipped += 1
                skipped.append({"id": cid,
                                "reason": "同名同作品已存在（请用重复角色工具处理）"})
                continue
            # v0.31.0：入库日期随新建条目记录（导入的覆盖更新不动旧值）
            try:
                e["added_at"] = plugin._today()
            except Exception:
                e["added_at"] = time.strftime("%Y-%m-%d")
            target_data["entries"].append(e)
            idx = len(target_data["entries"]) - 1
            by_id[cid] = (pack_name, idx)
            if ns[0]:
                by_ns.setdefault(ns, (pack_name, idx))
            added += 1
            dirty.add(pack_name)
    for name in dirty:
        path, data = pack_data[name]
        _json_save(path, data)
    return ok({
        "pack": "、".join(type_titles.get(t, t) for t in touched),
        "created": created, "series": series_override,
        "category": category,
        "imported": added, "updated": updated, "duplicates": dup_skipped,
        "total": len(good), "skipped": skipped, "overwrite": overwrite,
    })


async def h_categories(plugin) -> dict:
    """类型注册表清单（内置 动漫/游戏/其他 + 用户自定义）。"""
    return ok({"items": load_type_registry(plugin)})


async def h_category_add(plugin) -> dict:
    """添加自定义类型（即建一个同名的类型卷；有角色落入时才真正落盘）。"""
    body = await _body()
    name = str(body.get("name") or "").strip()
    key = safe_type_key(name)
    if not name or not key:
        return err("类型名不能为空（且需含合法字符）")
    types = load_type_registry(plugin)
    if key in {t["key"] for t in types} or name in {t["title"] for t in types}:
        return err(f"类型已存在：{name}")
    try:
        custom = _json_load(_types_path(plugin)).get("custom") or []
    except Exception:
        custom = []
    custom = [t for t in custom if isinstance(t, dict)]
    custom.append({"key": key, "title": name})
    _save_type_registry(plugin, custom)
    return ok({"items": load_type_registry(plugin), "added": key})


async def h_category_rename(plugin) -> dict:
    """类型改名：注册表、卷文件、新表 packs 行三处一起改（内置类型拒绝）。

    新表侧 packs 行原位改名（characters 的 pack_id 指向不变，不存在行时是
    0 行更新、无害）；卷文件改名走回收站备份。
    """
    body = await _body()
    key = str(body.get("key") or "").strip()
    name = str(body.get("name") or "").strip()
    new_key = safe_type_key(name)
    if not name or not new_key:
        return err("类型名不能为空（且需含合法字符）")
    types = load_type_registry(plugin)
    cur = next((t for t in types if t["key"] == key), None)
    if cur is None:
        return err(f"类型不存在：{key}")
    if cur.get("builtin"):
        return err("内置类型（动漫 / 游戏 / 其他）不能改名")
    if new_key in {t["key"] for t in types if t["key"] != key} \
            or name in {t["title"] for t in types if t["key"] != key}:
        return err(f"类型已存在：{name}")
    try:
        custom = _json_load(_types_path(plugin)).get("custom") or []
    except Exception:
        custom = []
    custom = [t for t in custom if isinstance(t, dict)]
    for t in custom:
        if t.get("key") == key:
            t["key"], t["title"] = new_key, name
    _save_type_registry(plugin, custom)
    # v0.69.0 DB 真源：store.rename_pack 已同步改卷名 + 角色 category，
    # 旧 JSON 底稿原地冻结，不再做文件改名/回收站搬运。
    if plugin._store:
        plugin._store.rename_pack(key, new_key, name)
    return ok({"items": load_type_registry(plugin), "renamed": new_key})


async def h_category_delete(plugin) -> dict:
    """删除自定义类型：仅限空类型（卷内还有角色时拒绝）。内置类型拒绝。"""
    body = await _body()
    key = str(body.get("key") or "").strip()
    types = load_type_registry(plugin)
    cur = next((t for t in types if t["key"] == key), None)
    if cur is None:
        return err(f"类型不存在：{key}")
    if cur.get("builtin"):
        return err("内置类型（动漫 / 游戏 / 其他）不能删除")
    count = 0
    st = getattr(plugin, "_store", None)
    if st is not None and hasattr(st, "load_pack_data"):
        d = st.load_pack_data(key)
        count = len(d["entries"]) if d else 0
    else:
        for pack in pool.load_packs(_pools_dir(plugin), logger):
            if pack["pack"] == key:
                count = len(pack["entries"])
                break
    if count:
        return err(f"类型「{cur['title']}」还有 {count} 个角色，"
                   "请先在编辑抽屉里改类型移走后再删除")
    try:
        custom = _json_load(_types_path(plugin)).get("custom") or []
    except Exception:
        custom = []
    custom = [t for t in custom if isinstance(t, dict) and t.get("key") != key]
    _save_type_registry(plugin, custom)
    # v0.69.0：旧 JSON 底稿原地冻结，不再移回收站；DB 侧删空卷记录即可
    if plugin._store:
        plugin._store.delete_pack(key)
    return ok({"items": load_type_registry(plugin), "deleted": key})


async def h_delete_entry(plugin) -> dict:
    body = await _body()
    pack_name = str(body.get("pack") or "").strip()
    cid = str(body.get("id") or "").strip()
    loaded = _load_pack_file(plugin, pack_name)
    if loaded is None or not cid:
        return err("缺少 pack 或 id，或卷不存在")
    path, data = loaded
    entries = data.get("entries") if isinstance(data.get("entries"), list) else []
    kept = []
    removed = 0
    for raw in entries:
        e = pool.normalize_entry(raw, pack_name)
        if e and e["id"] == cid:
            removed += 1
            continue
        kept.append(raw)
    if not removed:
        return err(f"卷 {pack_name} 中找不到 {cid}")
    data["entries"] = kept
    _json_save(path, data)
    orphan = plugin._store.count_portraits(cid) if plugin._store else 0
    return ok({"removed": removed, "portraits_left": orphan})


def _dedupe_snapshot(plugin) -> list:
    """重复角色预览：重复组 + 每条资产信息 + 建议保留下标（只读）。

    keep 规则：资产最全（立绘 > 参考图 > 封面 > 已验证）优先，同分取组内
    靠前（items 已按 pack/index 排序，结果确定）。不改任何数据。
    """
    store = plugin._store
    out = []
    for g in pool.duplicate_groups(pool.load_packs(_pools_dir(plugin), logger)):
        items = []
        for m in g["items"]:
            e = m["entry"]
            pc = store.count_portraits(e["id"]) if store else 0
            refs = len(pool.ref_paths(e))
            cover = bool(str(e.get("cover") or "").strip())
            items.append({
                "pack": m["pack"], "index": m["index"],
                "id": e["id"], "name": e["name"],
                "series": str(e["series"] or ""),
                "verified": bool(e["verified"]),
                "portrait_count": pc, "refs_count": refs,
                "has_cover": cover, "score": pool.asset_score(e, pc),
                # modal slot 内插值调 .join()/.map() 会打断整块渲染（v0.16.0
                # 实测），展示文本一律后端拼好，模板只做纯字段插值。
                "asset_text": f"立绘 {pc}、参考图 {refs}"
                              + ("、封面" if cover else ""),
            })
        keep = max(range(len(items)), key=lambda i: (items[i]["score"], -i))
        first = items[0] if items else {}
        out.append({"key": g["key"], "reasons": g["reasons"],
                    "reasons_text": " + ".join(g["reasons"]),
                    "title": f"{first.get('name', '')}（{first.get('series') or '无作品'}）",
                    "items": items, "keep": keep})
    return out


async def h_relational_status(plugin) -> dict:
    """关系模型阶段 1 只读状态：各表数量与立绘 asset_id 覆盖情况。

    阶段 1 只建表 + 迁移，不改现有读写路径；这个接口供工坊核对地基是否
    就绪（assets 是否覆盖全部图片、characters 是否只含约定作品）。
    """
    if not plugin._store:
        return err("插件未初始化完成")
    return ok({"status": plugin._store.relational_status()})


async def h_duplicates(plugin) -> dict:
    """扫描全库重复角色（只读预览，不改动数据）。"""
    groups = _dedupe_snapshot(plugin)
    return ok({"groups": groups, "total_groups": len(groups),
               "total_dup": sum(len(g["items"]) - 1 for g in groups)})


async def h_dedupe(plugin) -> dict:
    """按预览结果清理重复角色（需 confirm + keys），保留资产最全的一条。

    安全口径：① 执行前重新扫描，keep/drop 由后端按资产分数决定，不信任前端
    传来的保留项；② 被移除条目的参考图/封面并入保留条目；③ 立绘行按
    char_id 迁移到保留 id（图片文件一个不删），不产生孤儿立绘；④ 改动前的
    全部卷文件备份到 data/dedupe_backups/<时间戳>/（不在 pools/ 内，不会被
    当成角色卷装载）。
    """
    body = await _body()
    if not bool(body.get("confirm", False)):
        return err("请先扫描预览并确认后再清理")
    wanted = {str(k) for k in (body.get("keys") or []) if str(k).strip()}
    if not wanted:
        return err("没有选择要清理的重复组")
    groups = [g for g in _dedupe_snapshot(plugin) if g["key"] in wanted]
    if not groups:
        return err("选中的重复组已不存在，请重新扫描")
    pack_data: dict = {}
    for p in pool.load_packs(_pools_dir(plugin), logger):
        loaded = _load_pack_file(plugin, p["pack"])
        if loaded is None:
            continue
        path, data = loaded
        if isinstance(data, dict) and isinstance(data.get("entries"), list):
            pack_data[p["pack"]] = (path, data)
    stamp = time.strftime("%Y%m%d_%H%M%S") + f"_{int(time.time() * 1000) % 1000}"
    backup_dir = Path(plugin._data_dir) / "dedupe_backups" / stamp
    backup_dir.mkdir(parents=True, exist_ok=True)
    for name, (_p, data) in pack_data.items():
        (backup_dir / f"{name}.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    removed = moved = 0
    drops: set = set()
    touched: set = set()
    for g in groups:
        items = g["items"]
        keep = items[g["keep"]]
        if keep["pack"] not in pack_data:
            continue
        base_list = pack_data[keep["pack"]][1]["entries"]
        if not (0 <= keep["index"] < len(base_list)):
            continue
        keep_raw = base_list[keep["index"]]
        for i, it in enumerate(items):
            if i == g["keep"] or it["pack"] not in pack_data:
                continue
            loc = (it["pack"], it["index"])
            if loc in drops:
                continue
            plist = pack_data[it["pack"]][1]["entries"]
            if not (0 <= it["index"] < len(plist)):
                continue
            drop_raw = plist[it["index"]]
            ne = pool.normalize_entry(drop_raw, it["pack"])
            if not ne or ne["id"] != it["id"]:
                continue
            keep_raw = pool.merge_entry_assets(keep_raw, drop_raw)
            if it["id"] != keep["id"] and plugin._store:
                moved += plugin._store.reassign_portraits(it["id"], keep["id"])
            drops.add(loc)
            removed += 1
            touched.add(it["pack"])
        base_list[keep["index"]] = keep_raw
        touched.add(keep["pack"])
    for name in touched:
        path, data = pack_data[name]
        for idx in sorted((i for p, i in drops if p == name), reverse=True):
            if 0 <= idx < len(data["entries"]):
                data["entries"].pop(idx)
        _json_save(path, data)
    return ok({"removed": removed, "moved_portraits": moved,
               "groups": len(groups), "backup": str(backup_dir)})


async def h_set_verified(plugin) -> dict:
    body = await _body()
    cid = str(body.get("id") or "").strip()
    verified = bool(body.get("verified", False))
    if not cid:
        return err("缺少 id")
    for pack in pool.load_packs(_pools_dir(plugin), logger):
        if pack["pack"] == "":  # pragma: no cover
            continue
        loaded = _load_pack_file(plugin, pack["pack"])
        if loaded is None:
            continue
        path, data = loaded
        entries = data.get("entries") if isinstance(data.get("entries"), list) else []
        changed = False
        for raw in entries:
            e = pool.normalize_entry(raw, pack["pack"])
            if e and e["id"] == cid:
                raw["verified"] = verified
                changed = True
                break
        if changed:
            _json_save(path, data)
            return ok({"id": cid, "verified": verified})
    return err(f"角色库里找不到 {cid}")


# ---------- 立绘库 ----------

async def h_portraits_index(plugin) -> dict:
    if not plugin._store:
        return err("插件未初始化完成")
    name_of: dict = {}
    for pack in pool.load_packs(_pools_dir(plugin), logger):
        for raw in pack["entries"]:
            e = pool.normalize_entry(raw, pack["pack"])
            if e:
                name_of.setdefault(e["id"], (e["name"], e["color"], pack["pack"]))
    grouped_ids: set = set(name_of.keys())
    # 也把「有立绘但条目已删」的角色列出来（孤立图，可在此清理）
    for row in _all_portrait_rows(plugin):
        grouped_ids.add(row["char_id"])
    chars = []
    for cid in sorted(grouped_ids):
        rows = plugin._store.list_portraits(cid)
        first = rows[0] if rows else None
        meta = name_of.get(cid) or (cid, "#8A8A9A", "")
        chars.append({
            "id": cid,
            "name": meta[0],
            "color": meta[1],
            "pack": meta[2],
            "count": len(rows),
            "thumb": _thumb_cached(str(plugin._data_dir / first["file"]), 420) if first else None,
        })
    return ok({"chars": chars})


def _all_portrait_rows(plugin) -> list:
    """全部立绘行（孤立图发现用）。"""
    try:
        return plugin._store.list_portraits_all()
    except Exception:
        return []


async def h_portraits_list(plugin) -> dict:
    body = await _body()
    cid = str(body.get("char_id") or _q("char_id", "") or "").strip()
    if not cid or not plugin._store:
        return err("缺少 char_id")
    items = []
    # v0.21.0：连停用行一起返回（active 字段区分），前端默认隐藏、可切换查看
    # v0.23.1：seq 是唯一序列（删图不回收、会跳号），另给一个按现存档案
    # 顺排的 display_no 供界面显示；排序 / 种子 / 文件名一律仍用 seq。
    for idx, row in enumerate(plugin._store.list_portraits(cid, include_disabled=True)):
        full = Path(plugin._data_dir) / row["file"]
        items.append({
            "file": row["file"], "seq": row["seq"],
            # v0.24.0：全局图片唯一编号（assets.id），与角色内 seq 分开
            "asset_id": int(row.get("asset_id") or 0),
            "display_no": idx + 1, "date": row["date"],
            "seed": row["seed"], "exists": full.is_file(),
            # abs：绝对路径（v0.6.0）——立绘可被选为图生图源；draw 侧
            # Path(ref).exists() 按 CWD 解析相对路径，必须传绝对路径
            "abs": str(full),
            # v0.18.2：走缓存（原先每次都重新编码 420px JPEG，切一次角色就是
            # 一整墙重编码——真机「换角色要等 1~3 秒」的主要开销）
            "thumb": _thumb_cached(full, 420) if full.is_file() else None,
            # v0.15.0：详情弹窗用（旧行 prompt 为 null）
            "created_at": row["created_at"],
            "prompt": row["prompt"],
            "theme": row["theme"],
            "strategy": row["strategy"],
            # v0.20.0：变化维度（JSON 串，旧行为空）与图片尺寸（未知为 0）
            "dims": row.get("dims") or "",
            "width": int(row.get("width") or 0),
            "height": int(row.get("height") or 0),
            # v0.30.0：生成耗时（毫秒，非生成路径为 0 = 未知）
            "duration_ms": int(row.get("duration_ms") or 0),
            # v0.21.0：软删除标记（0 = 已停用）
            "active": int(row.get("active") or 0),
        })
    # v0.82.0：立绘墙也要显示大图里改过的名字（file 是路径字段）
    _attach_image_names(plugin, items, "file")
    return ok({"char_id": cid, "items": items})


def _safe_portrait_rel(rel: str) -> bool:
    """立绘相对路径白名单形状：portraits/<char_id>/<file>.png，禁路径穿越。"""
    if not re.fullmatch(r"portraits/[^/\\]+/[^/\\]+", str(rel or "").replace("\\", "/")):
        return False
    return ".." not in rel


# ---------- 立绘 ↔ 参考图互转（v0.9.1） ----------
# 旧行为「加入参考图库」只是把立绘路径追加进 strategy.refs：两个列表指向同一个
# 文件，立绘没消失，删立绘又会把参考图变死链。这里改成真·移动语义：
#   立绘 → 参考图：另存 refs/ → 改写所有引用 → 删原立绘行与文件
#   参考图 → 立绘：另存 portraits/ → 从 refs 解绑 → 无其它引用时删原文件
# 两边列表互斥，文件各自独立，删一边不影响另一边。

def _norm_ref(plugin, path: str) -> str:
    """引用路径规范化成「相对 data 目录的 POSIX 串」。

    历史数据里 refs 混着绝对路径（上传走的 res.path）和相对路径（绑立绘走的
    it.file），不规范化就没法比较是不是同一张图。URL / 目录外字符串原样返回。
    """
    s = str(path or "").strip().replace("\\", "/")
    if not s or re.match(r"^[a-zA-Z]+://", s):
        return s
    fp = Path(s)
    if not fp.is_absolute():
        fp = Path(plugin._data_dir) / fp
    try:
        return fp.resolve().relative_to(Path(plugin._data_dir).resolve()).as_posix()
    except Exception:
        return s


def _walk_pack_entries(plugin, mutate) -> int:
    """遍历所有卷的**原始**条目；mutate(raw) 返回 True 表示该条有改动。
    有改动的卷整体写回，返回被改写的卷数。"""
    touched = 0
    for pack in pool.load_packs(_pools_dir(plugin), logger):
        loaded = _load_pack_file(plugin, pack["pack"])
        if loaded is None:
            continue
        path, data = loaded
        entries = data.get("entries") if isinstance(data.get("entries"), list) else []
        changed = False
        for raw in entries:
            if isinstance(raw, dict) and mutate(raw):
                changed = True
        if changed:
            _json_save(path, data)
            touched += 1
    return touched


def _rewrite_path_refs(plugin, old: str, new: str) -> int:
    """把条目 strategy.ref / refs、entry.cover 及作品封面里指向 old 的引用
    全部改成 new。用在「文件搬家后保活引用」，返回改动的条目数。"""
    target = _norm_ref(plugin, old)
    if not target or target == _norm_ref(plugin, new):
        return 0
    count = 0

    def mutate(raw):
        nonlocal count
        hit = False
        st = raw.get("strategy") if isinstance(raw.get("strategy"), dict) else None
        if st is not None:
            if _norm_ref(plugin, st.get("ref")) == target:
                st["ref"] = new
                hit = True
            # 出卡图生图源跟着改指新文件（v0.10.0）
            if _norm_ref(plugin, st.get("draw_ref")) == target:
                st["draw_ref"] = new
                hit = True
            refs = st.get("refs")
            if isinstance(refs, list):
                replaced = []
                for x in refs:
                    v = new if _norm_ref(plugin, x) == target else x
                    # 绝对/相对两种写法可能同时存在，改写后要顺手去重
                    if v not in replaced:
                        replaced.append(v)
                if replaced != refs:
                    st["refs"] = replaced
                    hit = True
        if _norm_ref(plugin, raw.get("cover")) == target:
            raw["cover"] = new
            hit = True
        if hit:
            count += 1
        return hit

    _walk_pack_entries(plugin, mutate)
    meta = _load_works_meta(plugin)
    meta_hit = False
    for slot in meta.values():
        if isinstance(slot, dict) and _norm_ref(plugin, slot.get("cover")) == target:
            slot["cover"] = new
            meta_hit = True
    if meta_hit:
        _save_works_meta(plugin, meta)
        count += 1
    return count


def _path_is_referenced(plugin, rel: str) -> bool:
    """该路径是否仍被任何角色条目 / 作品封面引用（只读探测，不写回）。

    v0.65.0：`strategy.refs_disabled`（已停用参考图）也算引用——图只是停用，
    绑定还在，别处不能把它当孤儿 / 无引用文件清掉。
    """
    target = _norm_ref(plugin, rel)
    found = False

    def probe(raw):
        nonlocal found
        st = raw.get("strategy") if isinstance(raw.get("strategy"), dict) else {}
        vals = [st.get("ref"), st.get("draw_ref"), raw.get("cover")]
        for key in ("refs", "refs_disabled"):
            vals += list(st.get(key) or []) if isinstance(st.get(key), list) else []
        if any(_norm_ref(plugin, v) == target for v in vals):
            found = True
        return False

    _walk_pack_entries(plugin, probe)
    for slot in _load_works_meta(plugin).values():
        if isinstance(slot, dict) and _norm_ref(plugin, slot.get("cover")) == target:
            found = True
    return found


def _copy_into_refs(plugin, src: Path) -> str:
    """按内容寻址另存一份到 data/refs/，返回相对路径；同内容复用不重复堆文件。"""
    raw = src.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()[:16]
    suffix = (src.suffix or ".png").lower()
    if suffix not in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        suffix = ".png"
    refs_dir = Path(plugin._data_dir) / "refs"
    refs_dir.mkdir(parents=True, exist_ok=True)
    dest = refs_dir / f"mv_{digest}{suffix}"
    if not dest.is_file():
        dest.write_bytes(raw)
    return f"refs/{dest.name}"


def _unlink_portrait(plugin, rel: str) -> None:
    """立绘转参考图后移除原立绘 —— v0.42.1 起走回收站，不再硬 unlink。

    旧版直接 `unlink` + 删行，是「立绘转参考图」这个**日常操作**里唯一
    不可恢复的删除：内容虽已复制到 refs/，但原文件名、seq、prompt、停用态
    全丢，用户反悔只能重新出图。现在与「彻底删除」统一口径：整行写进
    `_meta.json` 后移入 data/_trash/，回收站能一键还原成原来的立绘。
    """
    row = plugin._store.portrait_by_file(rel) if plugin._store else None
    _trash_files(plugin, [rel], meta={rel: dict(row)} if row else None)
    if plugin._store:
        plugin._store.delete_portrait(rel, row_id=row.get("id") if row else None)


def _move_portrait_to_ref(plugin, rel: str, cid: str = "") -> dict:
    """立绘 → 参考图（同步 core，可直测）。失败抛 ValueError。"""
    if not _safe_portrait_rel(rel):
        raise ValueError("非法立绘路径")
    src = Path(plugin._data_dir) / rel
    if not src.is_file():
        raise ValueError("立绘文件不存在")
    cid = str(cid or "").strip() or rel.split("/")[1]
    if pool.find_entry(pool.load_packs(_pools_dir(plugin), logger), cid) is None:
        raise ValueError(f"角色库里找不到「{cid}」，无法绑定参考图")
    new_rel = _copy_into_refs(plugin, src)
    # 历史脏数据：同一个立绘路径可能早被老版「加入参考图库」绑进 refs，
    # 先统一改到新路径，再去重追加，避免出现两条引用同一张图。
    rewritten = _rewrite_path_refs(plugin, rel, new_rel)
    # v0.20.0：立绘行的生成信息（提示词/主题/种子/尺寸）随文件带走
    if plugin._store:
        try:
            prow = plugin._store.portrait_by_file(rel)
            if prow:
                plugin._store.set_ref_meta(
                    new_rel, prompt=prow.get("prompt"),
                    theme=str(prow.get("theme") or ""), seed=prow.get("seed"),
                    source="moved",
                    width=int(prow.get("width") or 0),
                    height=int(prow.get("height") or 0),
                    duration_ms=int(prow.get("duration_ms") or 0))
        except Exception:
            logger.warning(f"[{PLUGIN_NAME}] 参考图生成信息记录失败（不影响转移）\n"
                           f"{traceback.format_exc()}")

    def bind(_e, raw):
        st = raw.get("strategy") if isinstance(raw.get("strategy"), dict) else {}
        refs = [str(x) for x in (st.get("refs") or []) if str(x or "").strip()]
        if new_rel not in refs:
            refs.append(new_rel)
        st["refs"] = refs
        raw["strategy"] = st

    if _set_entry_field(plugin, cid, bind) is None:
        raise ValueError(f"角色库里找不到 {cid}")
    _unlink_portrait(plugin, rel)
    logger.info(f"[{PLUGIN_NAME}] 立绘转参考图：{rel} → {new_rel}")
    return {"from": rel, "to": new_rel, "char_id": cid, "rewritten_refs": rewritten}


def _move_ref_to_portrait(plugin, cid: str, path: str) -> dict:
    """参考图 → 立绘（同步 core，可直测）。失败抛 ValueError。"""
    norm = _norm_ref(plugin, path)
    if not norm.startswith("refs/"):
        raise ValueError("这张参考图不在 refs/ 目录里；若它本来就是立绘，请直接移除绑定")
    src = _safe_data_file(plugin, path)
    if src is None:
        raise ValueError("参考图文件不存在或不在数据目录内")
    if pool.find_entry(pool.load_packs(_pools_dir(plugin), logger), cid) is None:
        raise ValueError(f"角色库里找不到「{cid}」")
    if not plugin._store:
        raise ValueError("插件未初始化完成")
    date = plugin._today()
    seq = plugin._store.alloc_portrait_seq(cid)
    seed = int(hashlib.sha256(src.read_bytes()).hexdigest()[:8], 16) % 100000
    # v0.87.2：保留原图后缀——上传立绘允许 jpg/webp，硬写 .png 会让文件内容与
    # 扩展名不符（萌绘生成的 png 仍走 archive_portrait 的默认参数，零回归）。
    new_rel = draw.archive_portrait(str(src), plugin._data_dir, cid, date, seq, seed,
                                    suffix=(src.suffix.lower() or ".png"))
    plugin._store.add_portrait(cid, new_rel, seed, date, seq, "moved")

    main_ref_cleared = False

    def mutate(raw):
        # 只解绑「当前角色」：同一张 refs 可能被别的角色共用，牵连别人会让
        # 那边的参考图凭空消失（v0.9.1 实测踩到）。
        nonlocal main_ref_cleared
        if str(raw.get("id") or "") != cid:
            return False
        hit = False
        st = raw.get("strategy") if isinstance(raw.get("strategy"), dict) else None
        if st is not None:
            refs = st.get("refs")
            if isinstance(refs, list):
                kept = [x for x in refs if _norm_ref(plugin, x) != norm]
                if kept != refs:
                    st["refs"] = kept
                    hit = True
            if _norm_ref(plugin, st.get("ref")) == norm:
                st["ref"] = ""   # 主参考跟着解绑，避免指向已搬走的文件
                main_ref_cleared = True
                hit = True
            if _norm_ref(plugin, st.get("draw_ref")) == norm:
                st["draw_ref"] = ""   # 出卡源同理，不能指向已搬走的文件
                hit = True
        if _norm_ref(plugin, raw.get("cover")) == norm:
            raw["cover"] = new_rel  # 封面只是展示，图还在，改指新立绘
            hit = True
        return hit

    _walk_pack_entries(plugin, mutate)
    # v0.12.5：**不再删除原 refs 文件**。转移 = 复制进立绘库 + 解绑参考图，
    # 原图留在 refs/ 里成为「未绑定图片」，误操作也能在参考图区一键找回。
    # （用户反馈过「生成后参考图消失」；宁可多占一份空间也不静默删文件。）
    logger.info(f"[{PLUGIN_NAME}] 参考图转立绘：{norm} → {new_rel}（原图保留在 refs/）")
    return {"from": norm, "to": new_rel, "char_id": cid,
            "file_removed": False, "main_ref_cleared": main_ref_cleared}


async def h_portrait_move_to_ref(plugin) -> dict:
    body = await _body()
    try:
        return ok(await asyncio.to_thread(
            _move_portrait_to_ref, plugin,
            str(body.get("file") or "").strip(), str(body.get("id") or "").strip()))
    except ValueError as exc:
        return err(str(exc))
    except Exception as exc:
        logger.warning(f"[{PLUGIN_NAME}] 立绘转参考图失败\n{traceback.format_exc()}")
        return err(f"转移失败：{exc}")


async def h_ref_move_to_portrait(plugin) -> dict:
    body = await _body()
    try:
        return ok(await asyncio.to_thread(
            _move_ref_to_portrait, plugin,
            str(body.get("id") or "").strip(), str(body.get("path") or "").strip()))
    except ValueError as exc:
        return err(str(exc))
    except Exception as exc:
        logger.warning(f"[{PLUGIN_NAME}] 参考图转立绘失败\n{traceback.format_exc()}")
        return err(f"转移失败：{exc}")


def _disable_portrait_core(plugin, rel: str) -> dict:
    """v0.21.0：软删除（停用）。文件与行都保留——已抽到这张的用户仍可溯源
    （draws / draw_events 里的 portrait_file 指向不变），只是该图不再参与
    抽卡（当日复用/满库取图）与配额。"""
    if not _safe_portrait_rel(rel):
        raise ValueError("非法路径")
    if not plugin._store:
        raise ValueError("插件未初始化完成")
    if plugin._store.set_portrait_active(rel, False) == 0:
        raise ValueError("立绘行不存在")
    return {"disabled": rel}


def _restore_portrait_core(plugin, rel: str) -> dict:
    """v0.21.0：恢复停用的立绘（重新参与抽卡与配额）。"""
    if not _safe_portrait_rel(rel):
        raise ValueError("非法路径")
    if not plugin._store:
        raise ValueError("插件未初始化完成")
    if plugin._store.set_portrait_active(rel, True) == 0:
        raise ValueError("立绘行不存在")
    return {"restored": rel}


def _delete_portrait_core(plugin, rel: str) -> dict:
    """彻底删除（文件进回收站可手动找回；v0.71.3 起启用中 / 已停用均可）；
    若它还被参考图引用（老版脏数据），先另存到 refs/ 保活。"""
    if not _safe_portrait_rel(rel):
        raise ValueError("非法路径")
    full = Path(plugin._data_dir) / rel
    relocated = ""
    if full.is_file() and _path_is_referenced(plugin, rel):
        relocated = _copy_into_refs(plugin, full)
        _rewrite_path_refs(plugin, rel, relocated)
    # v0.27.0：删行前把整行写进回收站 _meta.json——否则光有文件、还原时
    # 缺 char_id / seq / seed / prompt，搬回来也进不了库。
    row = plugin._store.portrait_by_file(rel) if plugin._store else None
    moved, trash_dir = _trash_files(
        plugin, [rel], meta={rel: dict(row)} if row else None)
    if moved != 1:
        raise RuntimeError("移入回收站失败")
    plugin._store.delete_portrait(rel, row_id=row.get("id") if row else None)
    return {"deleted": rel, "relocated_to": relocated, "trash": trash_dir}


async def h_portrait_delete(plugin) -> dict:
    """v0.21.0：单张删除 = 软删除（停用），文件与行保留、可恢复、可溯源。"""
    body = await _body()
    try:
        return ok(await asyncio.to_thread(
            _disable_portrait_core, plugin, str(body.get("file") or "").strip()))
    except (ValueError, RuntimeError) as exc:
        return err(str(exc))
    except Exception as exc:
        logger.warning(f"[{PLUGIN_NAME}] 停用立绘失败\n{traceback.format_exc()}")
        return err(f"停用失败：{exc}")


async def h_portrait_restore(plugin) -> dict:
    body = await _body()
    try:
        return ok(await asyncio.to_thread(
            _restore_portrait_core, plugin, str(body.get("file") or "").strip()))
    except (ValueError, RuntimeError) as exc:
        return err(str(exc))
    except Exception as exc:
        logger.warning(f"[{PLUGIN_NAME}] 恢复立绘失败\n{traceback.format_exc()}")
        return err(f"恢复失败：{exc}")


async def h_portraits_set_active(plugin) -> dict:
    """批量停用 / 恢复立绘（v0.26.1）。

    body: {files: [...], active: bool}。逐条走与单张相同的核心逻辑
    （`_restore_portrait_core` / `_disable_portrait_core`），非法路径或不存在的
    行单独计入 skipped，不影响其余条目——批量操作不能因为一条脏路径整批失败。
    上限 500 张，避免一次传入过大批量。
    """
    body = await _body()
    files = body.get("files")
    if not isinstance(files, list) or not files:
        return err("缺少 files（要处理的立绘路径列表）")
    if not plugin._store:
        return err("插件未初始化完成")
    active = bool(body.get("active", True))
    core = _restore_portrait_core if active else _disable_portrait_core
    changed, skipped = 0, []
    for raw in files[:500]:
        rel = str(raw or "").strip()
        try:
            await asyncio.to_thread(core, plugin, rel)
            changed += 1
        except (ValueError, RuntimeError):
            skipped.append(rel)
    return ok({"changed": changed, "active": active,
               "skipped": skipped[:20], "skipped_count": len(skipped)})


async def h_portrait_delete_hard(plugin) -> dict:
    """彻底删除（文件进回收站 + 删行）。v0.71.3 起不再要求「先停用」——启用中的
    立绘也可直接删（前端两段确认 + 服务端 confirm 强校验，对齐调试区危险操作
    口径）；仍被引用的文件由 `_delete_portrait_core` 另存保活并改写封面 / 出卡源
    等指针，回收站可手动找回。"""
    body = await _body()
    if not body.get("confirm"):
        return err("缺少 confirm=true（彻底删除是不可逆操作）")
    rel = str(body.get("file") or "").strip()
    try:
        if not plugin._store:
            return err("插件未初始化完成")
        if plugin._store.portrait_by_file(rel) is None:
            return err("立绘行不存在")
        return ok(await asyncio.to_thread(_delete_portrait_core, plugin, rel))
    except (ValueError, RuntimeError) as exc:
        return err(str(exc))
    except Exception as exc:
        logger.warning(f"[{PLUGIN_NAME}] 彻底删除立绘失败\n{traceback.format_exc()}")
        return err(f"彻底删除失败：{exc}")


# ---------- 试画 / 补图（后台 job + 轮询） ----------

async def h_refs_upload(plugin) -> dict:
    """工坊上传参考图（bridge.upload → Dashboard 以 multipart 字段 file 转发到这里）。

    存入 data 目录 refs/（持久保留，路径可直接填进条目 strategy.ref）。
    """
    if request is None:
        return err("无请求上下文")
    try:
        files = await request.files
    except Exception:
        files = getattr(request, "files", None)
    f = files.get("file") if files else None
    if f is None:
        return err("缺少 file 字段（multipart）")
    suffix = Path(f.filename or "").suffix.lower()
    if suffix not in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        return err("仅支持 png/jpg/jpeg/webp/gif")
    raw = f.read()
    if not raw:
        return err("空文件")
    if len(raw) > 15 * 1024 * 1024:
        return err("图片超过 15MB 上限")
    refs_dir = Path(plugin._data_dir) / "refs"
    refs_dir.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^0-9A-Za-z._-]", "_", Path(f.filename or "ref").stem)[:40] or "ref"
    fname = f"upload_{int(time.time())}_{stem}{suffix}"
    (refs_dir / fname).write_bytes(raw)
    return ok({"path": str(refs_dir / fname), "rel": f"refs/{fname}",
               "size": len(raw), "name": fname})


# ---------- 全局参考图库（v0.56.0：角色替换的「画布」） ----------

def _image_dims(path: Path) -> tuple:
    """读图片尺寸 (w,h)；失败 (0,0)（与 draw.image_size 同口径，延迟导入 Pillow）。"""
    try:
        from PIL import Image
        with Image.open(str(path)) as im:
            return int(im.width), int(im.height)
    except Exception:
        return 0, 0


async def h_global_refs_list(plugin) -> dict:
    """全局参考图列表（带缩略 / 存在性），供图库页与两个「角色替换」选择器用。"""
    if not plugin._store:
        return err("插件未初始化完成")
    items = []
    for row in plugin._store.list_global_refs():
        rel = str(row.get("file") or "")
        fp = _safe_data_file(plugin, rel)
        try:
            size = int(fp.stat().st_size) if fp is not None else 0
        except OSError:
            size = 0
        items.append({
            "path": rel, "rel": rel, "exists": fp is not None,
            "thumb": _thumb_cached(fp, 420) if fp is not None else None,
            # v0.64.0：瀑布流封面用——缩略 420px 在宽卡上发糊，单独给一份 1000px
            # 的高清封面（带缓存，选择器仍用 420 的 thumb，不拖慢首屏）。
            "cover": _thumb_cached(fp, 1000) if fp is not None else None,
            "sha256": row.get("sha256", ""), "note": row.get("note", ""),
            "width": int(row.get("width") or 0), "height": int(row.get("height") or 0),
            "created_at": row.get("created_at", ""),
            # v0.56.1：卡片信息展示用——文件大小 / 文件名 / 后缀，实时读盘不入库
            "size": size, "file_name": Path(rel).name,
            "ext": Path(rel).suffix.lower().lstrip("."),
        })
    # v0.82.0：全局图库卡片的名字用映射名，note 仍是用户自己的标签
    _attach_image_names(plugin, items, "path")
    return ok({"items": items, "total": len(items)})


async def h_global_refs_upload(plugin) -> dict:
    """上传全局参考图到 data/global_refs/，sha256 内容寻址（同内容不重复堆文件）。"""
    if request is None:
        return err("无请求上下文")
    if not plugin._store:
        return err("插件未初始化完成")
    try:
        files = await request.files
    except Exception:
        files = getattr(request, "files", None)
    f = files.get("file") if files else None
    if f is None:
        return err("缺少 file 字段（multipart）")
    suffix = Path(f.filename or "").suffix.lower()
    if suffix not in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        return err("仅支持 png/jpg/jpeg/webp/gif")
    raw = f.read()
    if not raw:
        return err("空文件")
    if len(raw) > 15 * 1024 * 1024:
        return err("图片超过 15MB 上限")
    digest = hashlib.sha256(raw).hexdigest()[:16]
    gr_dir = Path(plugin._data_dir) / "global_refs"
    gr_dir.mkdir(parents=True, exist_ok=True)
    dest = gr_dir / f"g_{digest}{suffix}"
    if not dest.is_file():
        dest.write_bytes(raw)
    w, h = _image_dims(dest)
    rel = f"global_refs/{dest.name}"
    plugin._store.add_global_ref(rel, digest, w, h)
    return ok({"path": rel, "rel": rel, "size": len(raw),
               "name": dest.name, "sha256": digest, "width": w, "height": h})


async def h_global_refs_note(plugin) -> dict:
    """改全局参考图备注（只写 note 列，不碰其它字段）。"""
    body = await _body()
    rel = str(body.get("path") or "").strip()
    if not rel:
        return err("缺少 path")
    if not plugin._store or not plugin._store.get_global_ref(rel):
        return err("图库里没有这张图")
    plugin._store.set_global_ref_note(rel, str(body.get("note") or ""))
    return ok({"path": rel, "note": str(body.get("note") or "")[:500]})


async def h_global_refs_delete(plugin) -> dict:
    """删全局参考图：两段确认，文件移回收站，删行（可手动搬回）。"""
    body = await _body()
    if not bool(body.get("confirm")):
        return err("请二次确认删除")
    rel = str(body.get("path") or "").strip()
    if not rel:
        return err("缺少 path")
    if not plugin._store or not plugin._store.get_global_ref(rel):
        return err("图库里没有这张图")
    row = plugin._store.get_global_ref(rel)
    _trash_files(plugin, [rel], meta={rel.replace("\\", "/"): dict(row)})
    plugin._store.delete_global_ref(rel)
    return ok({"path": rel, "deleted": True})


# ---------- 衣柜（v0.72.0：角色试穿，Qwen Edit 多图链路） ----------
# 图1 = 角色参考图（身份 / 姿势 / 背景锚点），图2... = 衣服图。
# 与 swap 复用同一套 jobs/start + raw_prompt 直通，不新增绘图链路。

_WARDROBE_CAT_KEYS = {k for k, _label, _hint in prompt_gen.WARDROBE_CATEGORIES}


def _wardrobe_cat(value: str) -> str:
    s = str(value or "").strip()
    return s if s in _WARDROBE_CAT_KEYS else "other"


async def h_wardrobe_list(plugin) -> dict:
    """衣柜清单（带缩略 / 存在性 / 类型），图库页与试穿选衣器共用。"""
    if not plugin._store:
        return err("插件未初始化完成")
    items = []
    for row in plugin._store.list_wardrobe():
        rel = str(row.get("file") or "")
        fp = _safe_data_file(plugin, rel)
        try:
            size = int(fp.stat().st_size) if fp is not None else 0
        except OSError:
            size = 0
        cat = _wardrobe_cat(row.get("category"))
        items.append({
            "path": rel, "rel": rel, "exists": fp is not None,
            "thumb": _thumb_cached(fp, 420) if fp is not None else None,
            "cover": _thumb_cached(fp, 1000) if fp is not None else None,
            "sha256": row.get("sha256", ""),
            "name": row.get("name", ""), "category": cat,
            "category_label": prompt_gen.wardrobe_cat_label(cat),
            "note": row.get("note", ""),
            "width": int(row.get("width") or 0), "height": int(row.get("height") or 0),
            "created_at": row.get("created_at", ""),
            "size": size, "file_name": Path(rel).name,
            "ext": Path(rel).suffix.lower().lstrip("."),
        })
    # v0.82.0：衣柜也有自己的 name，但大图 ✎ 的显示名优先级更高
    _attach_image_names(plugin, items, "path")
    return ok({"items": items, "total": len(items)})


async def h_wardrobe_upload(plugin) -> dict:
    """上传衣物图到 data/wardrobe/，sha256 内容寻址（同内容只存一份）。"""
    if request is None:
        return err("无请求上下文")
    if not plugin._store:
        return err("插件未初始化完成")
    try:
        files = await request.files
    except Exception:
        files = getattr(request, "files", None)
    f = files.get("file") if files else None
    if f is None:
        return err("缺少 file 字段（multipart）")
    suffix = Path(f.filename or "").suffix.lower()
    if suffix not in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        return err("仅支持 png/jpg/jpeg/webp/gif")
    raw = f.read()
    if not raw:
        return err("空文件")
    if len(raw) > 15 * 1024 * 1024:
        return err("图片超过 15MB 上限")
    try:
        form = await request.form
    except Exception:
        form = getattr(request, "form", None)
    form = form or {}
    name = str(form.get("name") or "").strip()[:120] or Path(f.filename or "").stem[:120]
    category = _wardrobe_cat(form.get("category"))
    digest = hashlib.sha256(raw).hexdigest()[:16]
    wd_dir = Path(plugin._data_dir) / "wardrobe"
    wd_dir.mkdir(parents=True, exist_ok=True)
    dest = wd_dir / f"c_{digest}{suffix}"
    if not dest.is_file():
        dest.write_bytes(raw)
    w, h = _image_dims(dest)
    rel = f"wardrobe/{dest.name}"
    plugin._store.add_wardrobe(rel, digest, w, h, name, category)
    return ok({"path": rel, "rel": rel, "size": len(raw), "name": name,
               "category": category, "sha256": digest, "width": w, "height": h})


async def h_wardrobe_update(plugin) -> dict:
    """改衣物名 / 类型 / 备注（只改元数据，不碰文件与其它字段）。"""
    body = await _body()
    rel = str(body.get("path") or "").strip()
    if not rel:
        return err("缺少 path")
    if not plugin._store or not plugin._store.get_wardrobe(rel):
        return err("衣柜里没有这件衣服")
    name = str(body.get("name") or "").strip()[:120]
    category = _wardrobe_cat(body.get("category"))
    note = str(body.get("note") or "").strip()[:500]
    plugin._store.set_wardrobe_meta(rel, name, category, note)
    return ok({"path": rel, "name": name, "category": category, "note": note})


async def h_wardrobe_delete(plugin) -> dict:
    """删衣物：两段确认，文件移回收站，删行（误删可手动搬回）。"""
    body = await _body()
    if not bool(body.get("confirm")):
        return err("请二次确认删除")
    rel = str(body.get("path") or "").strip()
    if not rel:
        return err("缺少 path")
    row = plugin._store.get_wardrobe(rel) if plugin._store else None
    if not row:
        return err("衣柜里没有这件衣服")
    _trash_files(plugin, [rel], meta={rel.replace("\\", "/"): dict(row)})
    plugin._store.delete_wardrobe(rel)
    return ok({"path": rel, "deleted": True})


async def h_wardrobe_prompt(plugin) -> dict:
    """本地生成试穿编辑指令（确定性，不调用 LLM，供前端提示词框一键重建）。"""
    body = await _body()
    cats = body.get("categories")
    cats = [str(x or "").strip() for x in cats] if isinstance(cats, list) else []
    text = prompt_gen.wardrobe_edit_prompt(
        cats, str(body.get("description") or ""),
        str(body.get("scheme") or "complete"),
        str(body.get("outfit_text") or ""),
        bool(body.get("multi_view")))
    # v0.72.1：显式下发立绘尺寸。draw.generate_portrait 的 img2img 分支在
    # strategy.width/height 缺失时会 detect_view_layout(prompt) 猜尺寸——用户
    # 若在「衣物说明」里写了视图词就会被切成横版；试穿的产物始终是单人竖版立绘，
    # 所以直接把配置尺寸写进 override，彻底绕开这个猜测。
    cfg = plugin._draw_cfg()
    return ok({"prompt": text, "length": len(text),
               "width": int(cfg.get("draw_width", 700) or 700),
               "height": int(cfg.get("draw_height", 1200) or 1200)})


async def h_wardrobe_expand(plugin) -> dict:
    """AI 扩写穿搭：把单件衣物描述补成上衣 / 下装 / 鞋履齐全的整套文字。"""
    body = await _body()
    cats = body.get("categories")
    cats = [str(x or "").strip() for x in cats] if isinstance(cats, list) else []
    try:
        text, source = await prompt_gen.build_wardrobe_outfit(
            plugin.context, plugin._draw_cfg(),
            str(body.get("description") or ""), cats,
            str(body.get("char_name") or ""))
    except RuntimeError as exc:
        return err(str(exc))
    except Exception as exc:
        logger.warning(f"[{PLUGIN_NAME}] AI 扩写穿搭失败\n{traceback.format_exc()}")
        return err(f"AI 扩写穿搭失败：{exc}")
    return ok({"text": text, "source": source})


async def h_job_start(plugin) -> dict:
    body = await _body()
    kind = str(body.get("kind") or "try").strip()
    cid = str(body.get("id") or "").strip()
    # v0.7.5：no_archive=true 时 refill 生成完不自动归档（配合 /jobs/to_ref
    # 转成参考图，不进立绘列表）
    no_archive = bool(body.get("no_archive"))
    if kind not in ("try", "refill"):
        return err("kind 只能是 try / refill")
    entry = pool.find_entry(pool.load_packs(_pools_dir(plugin), logger), cid)
    if entry is None:
        return err(f"角色库里找不到「{cid}」")
    if not plugin._store:
        return err("插件未初始化完成")
    # 试画台临时参数（v0.4.0）：override 存在时按其生成生效条目（不改原条目）
    override = body.get("override") if isinstance(body.get("override"), dict) else None
    if override:
        entry = draw.effective_entry(entry, override)
        if entry["strategy_type"] == "img2img":
            # 主参考或参考图库任一**真实可用**即可（v0.7.2：补一张带工作流
            # override 的 img2img 条目走 refs[] 随机；v0.9.9：与出图同口径，
            # 相对 data 目录的路径/失效文件不能再混过这道检查）
            st_now = entry.get("strategy") or {}
            # v0.11.0：多图源（gen_refs / refs）与旧单图 ref 都算显式指定
            if not draw.has_gen_refs({"strategy": st_now}, plugin._data_dir):
                return err("请先指定本次图生图源：选一张或多张参考图/立绘，或填 URL / 本地路径（不会自动取参考图列表里的图）")
    # 预览确认过的提示词直通（v0.5.9）：非空时不再走 prompt_gen，按原文出图
    prompt_override = str(body.get("prompt") or "").strip()[:2000]
    # v0.21.0：确认提示词直通时前端同步带来本轮变化维度（预览面板展示的那份，
    # 与提示词同源）——manual 路径没有维度就无法随档、详情弹窗看不到维度
    dims_override = str(body.get("dims") or "").strip()[:2000]
    # v0.15.0：主题 id 随任务记录（未确认提示词时也参与生成），归档写进立绘行
    theme_id = str(body.get("theme") or "").strip()
    job_id = f"{kind}:{cid}:{int(time.time() * 1000)}"
    plugin._jobs[job_id] = {"status": "queued", "kind": kind, "char_id": cid,
                            "entry_label": pool.entry_label(entry), "src_path": "",
                            "theme": theme_id, "created": time.time()}
    _prune_jobs(plugin)
    # v0.34.0：提交即入队返回（status=queued + queue_pos），前端可继续配置
    # 下一张；worker 串行执行，排队等待不吃 draw_timeout
    dq = _draw_queue(plugin)
    pos = dq.enqueue(job_id, functools.partial(
        _run_job, plugin, job_id, entry, kind, prompt_override,
        no_archive, theme_id, dims_override))
    return ok({"job_id": job_id, "label": pool.entry_label(entry),
               "queued": True, "queue_pos": pos})


def _prune_jobs(plugin) -> None:
    jobs = plugin._jobs
    if len(jobs) <= _JOB_KEEP:
        return
    for jid in sorted(jobs, key=lambda k: k.rsplit(":", 1)[-1])[: max(0, len(jobs) - _JOB_KEEP)]:
        # v0.34.0：queued（排队待跑）同样不可清理——清理会把队列里待执行的任务
        # 丢掉状态；running / queued 都保留
        if jobs[jid].get("status") in ("running", "queued"):
            continue
        jobs.pop(jid, None)


class _DrawSerialQueue:
    """工坊出图串行队列（v0.34.0）：提交即返回，worker 依次执行。

    前端「生成立绘 / 试画 / 头像」提交后立即入队返回（status=queued +
    queue_pos），用户可以继续选主题 / 换角色提交下一张，不用等上一张画完；
    worker 串行执行，**排队等待不吃 draw_timeout**（任务真正开跑时才置
    running、才开始计时）。与列表页批量补图（BatchRunner 自带串行）互不
    影响；与抽卡主链路（main._gen_lock）在萌绘侧仍会串行。
    """

    def __init__(self) -> None:
        self.pending: list[str] = []
        self._q: asyncio.Queue = asyncio.Queue()
        self._worker: "asyncio.Task | None" = None

    def enqueue(self, job_id: str, factory) -> int:
        """入队并确保 worker 在跑；返回当前排队位次（1 起）。"""
        self.pending.append(job_id)
        pos = self.pending.index(job_id) + 1
        self.ensure_worker()
        self._q.put_nowait((job_id, factory))
        return pos

    def position(self, job_id: str) -> int:
        return self.pending.index(job_id) + 1 if job_id in self.pending else 0

    def ensure_worker(self) -> None:
        if self._worker is None or self._worker.done():
            self._worker = asyncio.get_running_loop().create_task(self._run())

    async def _run(self) -> None:
        while True:
            job_id, factory = await self._q.get()
            if job_id in self.pending:
                self.pending.remove(job_id)
            try:
                await factory()
            except Exception:
                logger.warning(f"[{PLUGIN_NAME}] 出图队列任务异常（job={job_id}）\n"
                               f"{traceback.format_exc()}")
            finally:
                self._q.task_done()


def _draw_queue(plugin) -> _DrawSerialQueue:
    """插件实例上的串行队列（懒建；进程内存态，重启即清）。"""
    q = getattr(plugin, "_webui_draw_queue", None)
    if q is None:
        q = _DrawSerialQueue()
        plugin._webui_draw_queue = q
    return q


async def _run_job(plugin, job_id: str, entry: dict, kind: str,
                   prompt_override: str = "", no_archive: bool = False,
                   theme_id: str = "", dims_override: str = "") -> None:
    job = plugin._jobs.get(job_id, {})
    # v0.34.0：worker 真正开跑时才置 running（排队阶段保持 queued，
    # draw_timeout 从此刻起才开始有意义）
    job["status"] = "running"
    char_id = entry["id"]
    date = plugin._today()
    salt = str(plugin._cfg("salt", "moe-waifu"))
    # v0.15.0：seq 改单调「历史最大 + 1」，修「删过立绘后编号重复、种子撞车」
    seq = plugin._store.alloc_portrait_seq(char_id)
    seed_int = pool.portrait_seed_int(char_id, date, seq, salt)
    draw_cfg = plugin._draw_cfg()
    # v0.20.0：「random」= 从内容主题池按种子实摇（预览与生成同口径），
    # 实摇中的主题 id 随档记录——详情弹窗能看到「随机到底摇出了什么主题」
    theme_res, theme_rec = prompt_gen.resolve_theme(theme_id, seed_int)
    if prompt_override:
        # 试画台「确认提示词」直通（v0.5.9）：预览面板确认的文本按原文出图
        prompt_text, prompt_src = prompt_override, "manual"
    else:
        prompt_text, prompt_src = await prompt_gen.build_generation_prompt(
            plugin.context, draw_cfg, entry, seed_int, theme_res or ""
        )
    logger.info(f"[{PLUGIN_NAME}] 立绘提示词（{prompt_src}）：{prompt_text[:80]}")
    t0 = time.monotonic()
    # v0.66.0：萌绘忙时 generate_portrait 内部会先排队等空闲（不占 draw_timeout），
    # 等待状态经 progress 写进任务的 queue_note，队列面板实时可见
    src, status, error, _dur = await draw.generate_portrait(
        plugin.context, draw_cfg, entry, seed_int, _synthetic_event(),
        prompt=prompt_text,
        progress=lambda note: job.update({"queue_note": str(note)}),
    )
    duration = int((time.monotonic() - t0) * 1000)
    # v0.20.0：变化维度 / 图片尺寸随档记录。
    # v0.21.0：manual（确认提示词直通）路径改用前端随 prompt 带来的维度
    # （预览面板展示的那份，含 attempt/dim_state 影响，比后端复算更准确）
    dims_json = ""
    if prompt_src != "manual":
        dims_json = json.dumps(prompt_gen.describe_variations(
            seed_int, theme_rec,
            force_single=(str(entry.get("strategy_type") or "") == "img2img"),
            keep=prompt_gen.keep_dims_of(entry)),
            ensure_ascii=False)
    elif dims_override:
        dims_json = dims_override
    img_w, img_h = draw.image_size(src) if src else (0, 0)
    # v0.87.3：提示词 / 主题 / job_id 落库——此前只在内存 job 里，重启即丢
    plugin._store.log_job(char_id, date, "try" if kind == "try" else "refill", status,
                          "workshop", entry["strategy_type"], seed_int, error, duration, src or "",
                          kind=kind, job_id=job_id, prompt=prompt_text, theme=theme_rec)
    job.update({"status": status, "error": error, "duration_ms": duration,
                "seed": seed_int, "src_path": src or "", "char_id": char_id,
                "prompt": prompt_text[:500], "prompt_src": prompt_src, "theme": theme_rec,
                "dims": dims_json, "width": img_w, "height": img_h})
    if src and kind == "refill" and not no_archive:
        rel = draw.archive_portrait(src, plugin._data_dir, char_id, date, seq, seed_int)
        plugin._store.add_portrait(char_id, rel, seed_int, date, seq,
                                   entry["strategy_type"], prompt=prompt_text, theme=theme_rec,
                                   dims=dims_json, width=img_w, height=img_h,
                                   duration_ms=duration)
        job["archived"] = rel
    if src:
        # 试画缓存（v0.5.9）：萌绘产物在其自己的数据目录里，/image/data 只认本插件
        # 数据目录——大图查看前先把成品拷进 try_cache/，src_path 指向这份拷贝
        # （归档/add_portrait 都是再拷贝语义，不受影响）。7 天后由启动清理回收。
        try:
            cache_dir = Path(plugin._data_dir) / "try_cache"
            cache_dir.mkdir(parents=True, exist_ok=True)
            cached = cache_dir / f"{job_id.replace(':', '_')}.png"
            shutil.copy2(src, cached)
            job["src_path"] = str(cached)
        except Exception:
            logger.warning(f"[{PLUGIN_NAME}] 试画缓存拷贝失败（大图查看将不可用）\n"
                           f"{traceback.format_exc()}")
    if job.get("src_path"):
        job["preview"] = _thumb_data_url(job["src_path"], 420)
    plugin._jobs[job_id] = job


async def h_queue_list(plugin) -> dict:
    """全局出图队列快照（v0.34.2）：工坊顶部指示器 + 队列面板共用。

    合并三类来源：单张任务（_jobs：试画 / 生成立绘 / 头像，含排队位次）、
    批量补图队列（BatchRunner）、批量头像队列（AvatarRunner）。
    活跃（queued / running）在前；最近完成的任务带一段（最多 8 条，供面板
    展示结果，随 _prune_jobs 自然淡出）。
    """
    dq = _draw_queue(plugin)
    active, finished = [], []
    for jid, job in (getattr(plugin, "_jobs", {}) or {}).items():
        status = str(job.get("status") or "")
        row = {
            "job_id": jid, "kind": str(job.get("kind") or "refill"),
            "label": str(job.get("entry_label") or ""),
            "char_id": str(job.get("char_id") or ""),
            "status": status,
            "created": float(job.get("created") or 0),
            "duration_ms": int(job.get("duration_ms") or 0),
        }
        if status == "queued":
            row["queue_pos"] = dq.position(jid)
            active.append(row)
        elif status == "running":
            # v0.66.0：萌绘忙排队等待的实时状态（generate_portrait progress 回调写入）
            if job.get("queue_note"):
                row["note"] = str(job.get("queue_note"))
            active.append(row)
        elif status in ("ok", "error", "timeout"):
            row["error"] = str(job.get("error") or "")[:120]
            finished.append(row)
    active.sort(key=lambda r: (0 if r["status"] == "running" else 1,
                               r.get("queue_pos") or 0))
    finished.sort(key=lambda r: -r["created"])
    # v0.43.2：修「补齐配额 / 批量补图在顶部队列里完全看不到」。
    # 旧代码读的是 getattr(plugin, "_batch_runner") —— 那是**模块级函数名**，
    # 插件实例上根本没有这个属性（真实属性是 _batch_runner() 里挂的 plugin._batch），
    # 于是 batch 恒为 None；同理 _avatar_runner 在首个批量头像跑起来之前也不存在。
    # 结果 /queue/list 只回单张任务（试画 / 生成立绘 / 头像），批量补图这条线
    # 在顶栏永远是「空闲」，队列面板也永远「没有排队中的任务」。
    runner = getattr(plugin, "_batch", None)
    batch = runner.snapshot() if runner is not None else None
    av = getattr(plugin, "_avatar_runner", None)
    avatar_batch = av.snapshot() if av is not None else None
    return ok({"jobs": active + finished[:8], "batch": batch,
               "avatar_batch": avatar_batch})


async def h_job_status(plugin) -> dict:
    body = await _body()
    jid = str(body.get("job_id") or _q("job_id", "") or "").strip()
    job = plugin._jobs.get(jid)
    if job is None:
        return err("job 不存在（可能已过期）")
    out = {k: v for k, v in job.items()}
    # v0.34.0：排队中的任务带回位次（前端显示「排队中（第 N 位）」）
    if job.get("status") == "queued":
        out["queue_pos"] = _draw_queue(plugin).position(jid)
    return ok(out)


async def h_job_archive(plugin) -> dict:
    body = await _body()
    jid = str(body.get("job_id") or "").strip()
    job = plugin._jobs.get(jid)
    if job is None or job.get("status") != "ok" or not job.get("src_path"):
        return err("job 不存在或未成功")
    if job.get("archived"):
        return ok({"archived": job["archived"]})
    if not plugin._store:
        return err("插件未初始化完成")
    cid = job["char_id"]
    date = plugin._today()
    seq = plugin._store.alloc_portrait_seq(cid)
    rel = draw.archive_portrait(job["src_path"], plugin._data_dir, cid, date, seq,
                                int(job.get("seed") or 0))
    plugin._store.add_portrait(cid, rel, int(job.get("seed") or 0), date, seq, "try",
                               prompt=str(job.get("prompt") or "") or None,
                               theme=str(job.get("theme") or ""),
                               dims=str(job.get("dims") or ""),
                               width=int(job.get("width") or 0),
                               height=int(job.get("height") or 0),
                               duration_ms=int(job.get("duration_ms") or 0))
    job["archived"] = rel
    return ok({"archived": rel})


async def h_job_to_ref(plugin) -> dict:
    """把已成功 job 的成品图转存为该角色的参考图（不进立绘库，v0.7.5）。

    文件拷到 data/refs/gen_<时间戳>_<角色>.png 并绑进 strategy.refs（去重追加）。
    同一 job 只拷一次文件，重复调用只补绑定（幂等）；与归档互不影响。
    """
    body = await _body()
    jid = str(body.get("job_id") or "").strip()
    job = plugin._jobs.get(jid)
    if job is None or job.get("status") != "ok" or not job.get("src_path"):
        return err("job 不存在或未成功")
    cid = str(job.get("char_id") or body.get("id") or "").strip()
    if not cid:
        return err("job 缺角色 id，无法绑定")
    rel = str(job.get("to_ref") or "")
    if not rel:
        src = Path(job["src_path"])
        if not src.is_file():
            return err("成品文件已不存在（try_cache 已过期回收）")
        refs_dir = Path(plugin._data_dir) / "refs"
        refs_dir.mkdir(parents=True, exist_ok=True)
        safe_cid = re.sub(r"[^0-9A-Za-z_-]", "_", cid)[:30] or "char"
        fname = f"gen_{int(time.time())}_{safe_cid}{(src.suffix or '.png').lower()}"
        shutil.copy2(src, refs_dir / fname)
        rel = f"refs/{fname}"
        job["to_ref"] = rel

    def mutate(e, raw):
        st = raw.get("strategy") if isinstance(raw.get("strategy"), dict) else {}
        refs = [str(x) for x in (st.get("refs") if isinstance(st.get("refs"), list) else [])]
        if rel not in refs:
            refs.append(rel)
        st["refs"] = refs
        raw["strategy"] = st

    pack_name = _set_entry_field(plugin, cid, mutate)
    if pack_name is None:
        return err(f"角色库里找不到 {cid}")
    # v0.20.0：生成信息随参考图记录（详情弹窗查看；同一文件重复转存时覆盖）
    if plugin._store:
        try:
            plugin._store.set_ref_meta(
                rel, prompt=str(job.get("prompt") or "") or None,
                theme=str(job.get("theme") or ""),
                seed=(int(job.get("seed")) if job.get("seed") else None),
                source="try",
                width=int(job.get("width") or 0), height=int(job.get("height") or 0),
                duration_ms=int(job.get("duration_ms") or 0))
        except Exception:
            logger.warning(f"[{PLUGIN_NAME}] 参考图生成信息记录失败（不影响绑定）\n"
                           f"{traceback.format_exc()}")
    return ok({"rel": rel, "path": str(Path(plugin._data_dir) / rel)})


# ---------- 试穿成果图库（v0.73.0：角色详情「试穿」页签） ----------
# 试穿走 kind="try"，_run_job 天然不归档立绘；生成成功后前端调
# /tryon/save 按分类存进独立图库，用户确认后再 /tryon/to_portrait 转正式立绘。

async def h_tryon_list(plugin) -> dict:
    """按角色列出试穿成果（带缩略 / 存在性），试穿页与图库汇总页共用。"""
    if not plugin._store:
        return err("插件未初始化完成")
    body = await _body()
    cid = str(body.get("id") or _q("id", "") or "").strip()
    items = []
    for row in plugin._store.list_tryons(cid):
        rel = str(row.get("file") or "")
        fp = _safe_data_file(plugin, rel)
        cat = _wardrobe_cat(row.get("category"))
        items.append({
            "id": int(row.get("id") or 0), "char_id": row.get("char_id", ""),
            "path": rel, "rel": rel, "exists": fp is not None,
            "thumb": _thumb_cached(fp, 420) if fp is not None else None,
            "cover": _thumb_cached(fp, 1000) if fp is not None else None,
            "category": cat, "category_label": prompt_gen.wardrobe_cat_label(cat),
            "name": row.get("name", ""), "prompt": row.get("prompt", ""),
            "width": int(row.get("width") or 0), "height": int(row.get("height") or 0),
            "seed": int(row.get("seed") or 0),
            "portrait_file": row.get("portrait_file", ""),
            "created_at": row.get("created_at", ""),
        })
    # v0.82.0：试穿成果有自己的 name，但大图 ✎ 的显示名优先级更高
    _attach_image_names(plugin, items, "path")
    return ok({"items": items, "total": len(items)})


async def h_tryon_save(plugin) -> dict:
    """把已成功 job 的试穿成品存进图库（内容寻址，按分类；不进立绘）。"""
    body = await _body()
    jid = str(body.get("job_id") or "").strip()
    job = plugin._jobs.get(jid)
    if job is None or job.get("status") != "ok" or not job.get("src_path"):
        return err("job 不存在或未成功")
    if job.get("tryon_saved"):
        return ok({"row_id": job["tryon_saved"], "reused": True})
    cid = str(job.get("char_id") or body.get("id") or "").strip()
    if not cid:
        return err("job 缺角色 id，无法归档试穿成果")
    src = Path(job["src_path"])
    if not src.is_file():
        return err("成品文件已不存在（try_cache 已过期回收）")
    raw = src.read_bytes()
    if not raw:
        return err("成品文件为空")
    if not plugin._store:
        return err("插件未初始化完成")
    digest = hashlib.sha256(raw).hexdigest()[:16]
    td = Path(plugin._data_dir) / "tryons"
    td.mkdir(parents=True, exist_ok=True)
    dest = td / f"t_{digest}{(src.suffix or '.png').lower()}"
    if not dest.is_file():
        dest.write_bytes(raw)
    rel = f"tryons/{dest.name}"
    category = _wardrobe_cat(body.get("category"))
    cats = body.get("categories")
    if not body.get("category") and isinstance(cats, list) and cats:
        category = _wardrobe_cat(cats[0])
    row_id = plugin._store.add_tryon(
        cid, rel, digest, category, str(body.get("name") or "").strip()[:120],
        str(job.get("prompt") or ""), int(job.get("width") or 0),
        int(job.get("height") or 0), int(job.get("seed") or 0))
    job["tryon_saved"] = row_id
    return ok({"row_id": row_id, "path": rel, "category": category})


async def h_tryon_update(plugin) -> dict:
    """改试穿成果的分类 / 名称备注（只改元数据，不碰文件）。"""
    body = await _body()
    try:
        rid = int(body.get("row_id") or 0)
    except (TypeError, ValueError):
        rid = 0
    if not plugin._store or not plugin._store.get_tryon(rid):
        return err("试穿成果不存在")
    category = _wardrobe_cat(body.get("category"))
    name = str(body.get("name") or "").strip()[:120]
    plugin._store.set_tryon_meta(rid, category, name)
    return ok({"row_id": rid, "category": category, "name": name})


async def h_tryon_delete(plugin) -> dict:
    """删试穿成果：两段确认，文件进回收站，删行（可手动搬回）。"""
    body = await _body()
    if not bool(body.get("confirm")):
        return err("请二次确认删除")
    try:
        rid = int(body.get("row_id") or 0)
    except (TypeError, ValueError):
        rid = 0
    row = plugin._store.get_tryon(rid) if plugin._store else None
    if not row:
        return err("试穿成果不存在")
    rel = str(row.get("file") or "")
    _trash_files(plugin, [rel], meta={rel.replace("\\", "/"): dict(row)})
    plugin._store.delete_tryon(rid)
    return ok({"row_id": rid, "deleted": True})


async def h_tryon_to_portrait(plugin) -> dict:
    """把试穿成果正式转成立绘（走与试画归档同一套 seq / archive_portrait）。"""
    body = await _body()
    try:
        rid = int(body.get("row_id") or 0)
    except (TypeError, ValueError):
        rid = 0
    if not plugin._store:
        return err("插件未初始化完成")
    row = plugin._store.get_tryon(rid)
    if not row:
        return err("试穿成果不存在")
    if row.get("portrait_file"):
        return ok({"archived": row["portrait_file"], "reused": True})
    rel = str(row.get("file") or "")
    src = _safe_data_file(plugin, rel)
    if src is None or not src.is_file():
        return err("试穿成果文件已丢失")
    cid = str(row.get("char_id") or "")
    date = plugin._today()
    seq = plugin._store.alloc_portrait_seq(cid)
    archived = draw.archive_portrait(str(src), plugin._data_dir, cid, date, seq,
                                     int(row.get("seed") or 0))
    plugin._store.add_portrait(
        cid, archived, int(row.get("seed") or 0), date, seq, "tryon",
        prompt=str(row.get("prompt") or "") or None,
        width=int(row.get("width") or 0), height=int(row.get("height") or 0))
    plugin._store.mark_tryon_portrait(rid, archived)
    return ok({"archived": archived})


# ---------- 分群绑定 ----------

async def h_group_pools_get(plugin) -> dict:
    return ok({"text": str(plugin._cfg("group_pools", "") or "")})


async def h_group_pools_set(plugin) -> dict:
    body = await _body()
    text = str(body.get("text") or "")
    parsed = pool.parse_group_pools(text)
    cfg = getattr(plugin, "config", None)
    if cfg is None or not callable(getattr(cfg, "save_config", None)):
        return err("插件配置不可写（self.config 缺失）")
    cfg["group_pools"] = text
    cfg.save_config()
    return ok({"groups": parsed})


# ---------- 作品库（按 series 聚合） ----------

async def h_works(plugin) -> dict:
    """按条目 series 聚合作品。封面优先级（v0.5.0）：works_meta.json 手动指定 →
    角色条目 cover → 第一张立绘。没有 series 的条目不进作品库（角色库仍可见）。
    """
    if not plugin._store:
        return err("插件未初始化完成")
    works_meta = _load_works_meta(plugin)
    work_map: dict = {}
    for pack in pool.load_packs(_pools_dir(plugin), logger):
        for raw in pack["entries"]:
            e = pool.normalize_entry(raw, pack["pack"])
            if e is None or not e["series"]:
                continue
            w = work_map.setdefault(e["series"], {
                "series": e["series"], "category": e["category"],
                "color": e["color"], "total": 0, "verified": 0,
                "portrait_count": 0, "characters": [],
            })
            w["total"] += 1
            if e["verified"]:
                w["verified"] += 1
            rows = plugin._store.list_portraits(e["id"])
            n = len(rows)
            w["portrait_count"] += n
            char_cover = _char_cover_path(plugin, e)
            w["characters"].append({
                "id": e["id"], "name": e["name"], "tier": e["tier"],
                "color": e["color"], "verified": e["verified"], "portraits": n,
                "thumb": _thumb_cached(char_cover, 420) if char_cover else None,
                "cover_path": char_cover,   # 作品封面候选（v0.5.0）
            })
    works = []
    for w in work_map.values():
        w["characters"].sort(key=lambda c: (not c["verified"], c["id"]))
        cover = None
        meta_cover = str((works_meta.get(w["series"]) or {}).get("cover") or "")
        if meta_cover:
            fp = _safe_data_file(plugin, meta_cover)
            if fp is not None:
                cover = _thumb_cached(fp, 420)
        if cover is None:
            for c in w["characters"]:
                if c.get("cover_path"):
                    cover = _thumb_cached(c["cover_path"], 420)
                    if cover:
                        break
        w["cover"] = cover
        w["meta_cover"] = meta_cover
        works.append(w)
    works.sort(key=lambda w: (-w["total"], w["series"]))
    return ok({"works": works, "version": _version_of()})


async def h_works_migrate(plugin) -> dict:
    """作品角色迁移：把源作品里选中的角色改 series 到目标作品（v0.80.0）。

    只改条目的 series——work_id 由 sync_pack_file 自动派生；角色、立绘、
    参考图、封面一个不删。ids 省略 / 空数组 = 迁移该作品全部角色。
    """
    body = await _body()
    src = str(body.get("from") or "").strip()
    dst = str(body.get("to") or "").strip()
    if not src or not dst:
        return err("缺少源作品或目标作品")
    if src == dst:
        return err("源作品和目标作品不能相同")
    if not bool(body.get("confirm")):
        return err("请二次确认迁移（会改这些角色的作品归属）")
    ids = body.get("ids")
    if ids is not None and not isinstance(ids, list):
        return err("ids 需为角色 id 数组")
    targets = []
    for pack in pool.load_packs(_pools_dir(plugin), logger):
        for raw in pack.get("entries") or []:
            e = pool.normalize_entry(raw, pack["pack"])
            if e is not None and e["series"] == src:
                targets.append(e["id"])
    if not targets:
        return err(f"源作品「{src}」下没有角色")
    wanted = [str(x).strip() for x in ids] if ids else list(targets)
    sel = [cid for cid in dict.fromkeys(wanted) if cid in targets]
    if not sel:
        return err("选中的角色不在源作品里")
    migrated, missing = [], []
    for cid in sel:
        pack_name = _set_entry_field(
            plugin, cid, lambda e, raw: raw.__setitem__("series", dst))
        (migrated if pack_name else missing).append(cid)
    return ok({"from": src, "to": dst, "migrated": migrated,
               "count": len(migrated), "missing": missing})


async def h_set_cover(plugin) -> dict:
    """设置/清除角色封面（entry.cover）。path 传空串清除。"""
    body = await _body()
    cid = str(body.get("id") or "").strip()
    cover = str(body.get("path") or "").strip()
    if not cid:
        return err("缺少 id")
    if cover and _safe_data_file(plugin, cover) is None:
        return err("封面文件不存在或不在数据目录内")
    pack_name = _set_entry_field(
        plugin, cid,
        lambda e, raw: (raw.__setitem__("cover", cover) if cover
                        else raw.pop("cover", None)),
    )
    if pack_name is None:
        return err(f"角色库里找不到 {cid}")
    _THUMB_CACHE.clear()  # 封面变了，缩略缓存整体失效（键含路径，旧的不会命中，保险起见清掉）
    return ok({"id": cid, "cover": cover})


async def h_works_set_cover(plugin) -> dict:
    """设置/清除作品封面（works_meta.json）。path 传空串清除。"""
    body = await _body()
    series = str(body.get("series") or "").strip()
    cover = str(body.get("path") or "").strip()
    if not series:
        return err("缺少 series")
    if cover and _safe_data_file(plugin, cover) is None:
        return err("封面文件不存在或不在数据目录内")
    meta = _load_works_meta(plugin)
    slot = meta.get(series) if isinstance(meta.get(series), dict) else {}
    if cover:
        slot["cover"] = cover
        meta[series] = slot
    else:
        meta.pop(series, None)
    _save_works_meta(plugin, meta)
    _THUMB_CACHE.clear()   # 与 h_set_cover 对称：作品封面变了，缩略整体失效
    return ok({"series": series, "cover": cover})


async def h_refs_list(plugin) -> dict:
    """某角色的参考图库：strategy.refs 列表 + 主参考（strategy.ref）。

    v0.65.0：`refs_disabled`（已停用参考图）一并返回 —— `items` 仍只含启用中
    的（抽屉 / 试画台等选图面自动不见停用图），停用清单走 `items_disabled`。
    """
    body = await _body()
    cid = str(body.get("id") or _q("id", "") or "").strip()
    if not cid:
        return err("缺少 id")
    entry = pool.find_entry(pool.load_packs(_pools_dir(plugin), logger), cid)
    if entry is None:
        return err(f"角色库里找不到「{cid}」")
    st = entry.get("strategy") or {}

    def build(paths) -> list:
        items = []
        for p in paths:
            p = str(p or "").strip()
            if not p:
                continue
            fp = _safe_data_file(plugin, p)
            # v0.83.1：底部信息条要显示名字 / 像素尺寸 / 文件大小 / 存储文件名
            try:
                size = int(fp.stat().st_size) if fp is not None else 0
            except OSError:
                size = 0
            w, h = _image_dims(fp) if fp is not None else (0, 0)
            # 缩略 420（v0.6.2）：旧值 120 在参考图墙上放大约 2.5 倍，糊到没法看
            items.append({
                "path": p, "exists": fp is not None,
                "thumb": _thumb_cached(fp, 420) if fp is not None else None,
                "size": size, "width": w, "height": h,
                "file_name": Path(fp).name if fp is not None else Path(p).name,
            })
        return items

    refs = st.get("refs") if isinstance(st.get("refs"), list) else []
    refs_dis = (st.get("refs_disabled")
                if isinstance(st.get("refs_disabled"), list) else [])
    items = build(refs)
    items_disabled = build(refs_dis)
    # v0.20.0：生成信息随图返回（试画转入 / 立绘转入时有，手动上传为 null）
    metas = {}
    if plugin._store and (items or items_disabled):
        try:
            metas = plugin._store.get_ref_meta(
                [it["path"] for it in items + items_disabled])
        except Exception:
            metas = {}
    for it in items + items_disabled:
        m = metas.get(it["path"])
        it["meta"] = dict(m) if m else None
    # v0.82.0：启用 / 停用的参考图都带回大图里改过的名字
    _attach_image_names(plugin, items + items_disabled, "path")
    # draw_ref 存的是归一后的相对路径；立绘卡用绝对路径比较，所以再给一份
    # 绝对路径（v0.12.0：否则「设为出卡源」的立绘卡片不会高亮）。
    draw_raw = str(st.get("draw_ref") or "")
    draw_abs = ""
    if draw_raw:
        if re.match(r"^[a-zA-Z]+://", draw_raw):
            draw_abs = draw_raw
        else:
            fp = _safe_data_file(plugin, draw_raw)
            draw_abs = str(fp) if fp is not None else ""
    return ok({"id": cid, "items": items, "items_disabled": items_disabled,
               "designated": str(st.get("ref") or ""),
               "draw_ref": draw_raw, "draw_ref_abs": draw_abs})


async def h_refs_set_draw_source(plugin) -> dict:
    """设置 / 清空角色的「出卡图生图源」（strategy.draw_ref）。

    与参考图库、主参考完全独立：只有这里指定的一张能用于 `/今日老婆`
    的图生图；path 传空串 = 取消指定（之后抽卡不再走图生图）。
    """
    body = await _body()
    cid = str(body.get("id") or "").strip()
    path = str(body.get("path") or "").strip()
    if not cid:
        return err("缺少 id")
    norm = ""
    if path:
        if re.match(r"^[a-zA-Z]+://", path):
            norm = path
        else:
            if _safe_data_file(plugin, path) is None:
                return err("出卡图生图源文件不存在或不在数据目录内")
            norm = _norm_ref(plugin, path)
            if not norm:
                return err("路径无法归一化")

    def mutate(e, raw):
        st = raw.get("strategy") if isinstance(raw.get("strategy"), dict) else {}
        st["draw_ref"] = norm
        raw["strategy"] = st

    if _set_entry_field(plugin, cid, mutate) is None:
        return err(f"角色库里找不到 {cid}")
    return ok({"id": cid, "draw_ref": norm})


def _orphan_items(plugin) -> list:
    """data/refs/ 下没被任何角色 / 作品封面 / 出卡源引用的图片（找回用）。

    v0.9.10 之前「编辑角色点保存」会静默清空 strategy.refs，文件其实还在
    磁盘上，只是没有任何列表能找到它们。不扫描 data 目录以外，不改任何文件。
    """
    refs_dir = Path(plugin._data_dir) / "refs"
    if not refs_dir.is_dir():
        return []
    used = set()

    def probe(raw):
        st = raw.get("strategy") if isinstance(raw.get("strategy"), dict) else {}
        vals = [st.get("ref"), st.get("draw_ref"), raw.get("cover")]
        # v0.65.0：已停用参考图（refs_disabled）绑定还在，不能算孤儿——
        # 否则停用一张，它会出现在「未绑定图片」里被二次物理删除。
        for key in ("refs", "refs_disabled"):
            vals += list(st.get(key) or []) if isinstance(st.get(key), list) else []
        for v in vals:
            n = _norm_ref(plugin, v)
            if n:
                used.add(n)
        return False

    _walk_pack_entries(plugin, probe)
    for slot in _load_works_meta(plugin).values():
        if isinstance(slot, dict):
            n = _norm_ref(plugin, slot.get("cover"))
            if n:
                used.add(n)
    items = []
    for f in sorted(refs_dir.iterdir()):
        if not f.is_file() or f.suffix.lower() not in (
                ".png", ".jpg", ".jpeg", ".webp", ".gif"):
            continue
        rel = f"refs/{f.name}"
        if rel in used:
            continue
        try:
            items.append({"path": rel, "thumb": _thumb_cached(f, 240),
                          "size": f.stat().st_size})
        except Exception:
            items.append({"path": rel, "thumb": None, "size": 0})
    # v0.33.2：历史生成的孤儿图带出耗时（ref_meta 有记录的才有；手动上传无）
    if items and plugin._store:
        try:
            metas = plugin._store.get_ref_meta([it["path"] for it in items])
            for it in items:
                m = metas.get(it["path"]) or {}
                it["duration_ms"] = int(m.get("duration_ms") or 0)
        except Exception:
            for it in items:
                it["duration_ms"] = 0
    # v0.82.0：找回的孤儿图也显示用户改过的名字
    return _attach_image_names(plugin, items, "path")


async def h_refs_orphans(plugin) -> dict:
    """列出未绑定图片，工坊可一键重新绑定到当前角色。"""
    return ok({"items": await asyncio.to_thread(_orphan_items, plugin)})


async def h_refs_orphan_delete(plugin) -> dict:
    """物理删除一张**未绑定**的参考图（data/refs/ 下的孤儿文件）。

    安全约束与 /refs/orphans 同一套：路径必须落在 refs/ 内，且当前没有任何
    角色条目 / 作品封面 / 出卡源引用它；仍被引用时拒绝，避免「删孤儿把别人
    还在用的图删了」。真正的删除语义只有用户在这里点两段确认才会发生。
    """
    body = await _body()
    path = str(body.get("path") or "").strip()
    if not path:
        return err("缺少 path")
    fp = _safe_data_file(plugin, path)
    if fp is None:
        return err("文件不存在或不在数据目录内")
    norm = _norm_ref(plugin, path)
    if not norm.startswith("refs/"):
        return err("只能删除 refs/ 下的未绑定参考图")
    if _path_is_referenced(plugin, norm):
        return err("这张图仍被某个角色或作品封面引用，请先解绑再删除")
    # v0.42.1：与其它破坏性动作统一口径，移入回收站而不是硬 unlink
    moved, trash_dir = await asyncio.to_thread(_trash_files, plugin, [path])
    if not moved:
        return ok({"deleted": path, "already_gone": True})
    logger.info(f"[{PLUGIN_NAME}] 未绑定参考图移入回收站：{norm} → {trash_dir}")
    return ok({"deleted": path, "trash_dir": trash_dir})


async def h_refs_bind(plugin) -> dict:
    """把一张已存在的图片绑进角色的参考图库（strategy.refs，去重追加）。"""
    body = await _body()
    cid = str(body.get("id") or "").strip()
    path = str(body.get("path") or "").strip()
    if not cid or not path:
        return err("缺少 id 或 path")
    if _safe_data_file(plugin, path) is None and not re.match(r"^[a-zA-Z]+://", path):
        return err("文件不存在或不在数据目录内")

    def mutate(e, raw):
        st = raw.get("strategy") if isinstance(raw.get("strategy"), dict) else {}
        refs = [str(x) for x in (st.get("refs") if isinstance(st.get("refs"), list) else [])]
        if path not in refs:
            refs.append(path)
        st["refs"] = refs
        raw["strategy"] = st

    pack_name = _set_entry_field(plugin, cid, mutate)
    if pack_name is None:
        return err(f"角色库里找不到 {cid}")
    return ok({"id": cid, "bound": path})


async def h_refs_unbind(plugin) -> dict:
    """从参考图库移除一张（可选连带删除文件）；若是主参考一并清空。"""
    body = await _body()
    cid = str(body.get("id") or "").strip()
    path = str(body.get("path") or "").strip()
    delete_file = bool(body.get("delete_file"))
    if not cid or not path:
        return err("缺少 id 或 path")

    # 归一后比较：refs 里同一张图可能同时存着绝对路径与 `refs/xxx.png`
    norm = _norm_ref(plugin, path)

    def mutate(e, raw):
        st = raw.get("strategy") if isinstance(raw.get("strategy"), dict) else {}
        refs = [str(x) for x in (st.get("refs") or []) if _norm_ref(plugin, x) != norm]
        st["refs"] = refs
        if _norm_ref(plugin, st.get("ref")) == norm:
            st["ref"] = ""
        if _norm_ref(plugin, st.get("draw_ref")) == norm:
            st["draw_ref"] = ""   # 出卡源指向这张图时一并取消，避免死链
        raw["strategy"] = st

    pack_name = _set_entry_field(plugin, cid, mutate)
    if pack_name is None:
        return err(f"角色库里找不到 {cid}")
    removed_file, skipped = False, ""
    if delete_file:
        fp = _safe_data_file(plugin, path)
        if fp is not None:
            try:
                rel_s = fp.resolve().relative_to(
                    Path(plugin._data_dir).resolve()).as_posix()
            except Exception:
                rel_s = ""
            # v0.42.1：参考图解绑绝不能碰 portraits/。旧版 `_safe_data_file`
            # 只校验「落在 data 目录内」，若 path 指向立绘，解绑后引用为空就
            # 直接 unlink —— portraits 行还在，立绘墙变成「文件丢失」且不可恢复。
            if rel_s.startswith("portraits/"):
                skipped = "立绘文件请到「立绘」页删除（会进回收站）"
            # 同一张 refs 可能被多个角色 / 作品封面共用：解绑当前角色后还有引用
            # 就绝不能删文件，否则别的角色参考图会凭空消失（v0.9.10 修复）。
            elif not _path_is_referenced(plugin, norm):
                # v0.42.1：硬 unlink 改成回收站，误删也能从回收站搬回来
                moved, _ = _trash_files(plugin, [path])
                removed_file = moved > 0
    return ok({"id": cid, "removed": path, "file_deleted": removed_file,
               "file_skipped": skipped})


# ---------- 参考图停用 / 启用（v0.65.0：与立绘同款软删除口径） ----------
# 旧「移除绑定」是硬语义：绑定一摘，图就从库面上消失（变成孤儿文件），
# 试画台还带 delete_file 直接进回收站。用户口径改成与立绘一致：
#   删除 = 停用（strategy.refs → refs_disabled，文件与绑定都保留，可恢复）；
#   停用列表里才能「启用」（回到备选）与「彻底删除」（摘绑定 + 文件进回收站）。
# refs_disabled 存在条目 strategy JSON 里——编辑表单 merge 只更新提交的键，
# 该字段天然不会被「改个名字保存」冲掉（pool.merge_saved_entry）。

def _disable_ref_core(plugin, cid: str, path: str) -> dict:
    """停用参考图（软删除）。主参考 / 出卡源指向它时一并清空（与解绑同处理，
    避免停用图仍被抽卡 / 图生图引用）。"""
    norm = _norm_ref(plugin, path)
    if not norm:
        raise ValueError("路径无法归一化")

    def mutate(e, raw):
        st = raw.get("strategy") if isinstance(raw.get("strategy"), dict) else {}
        refs = [str(x) for x in (st.get("refs") or []) if str(x or "").strip()]
        rest = [x for x in refs if _norm_ref(plugin, x) != norm]
        if len(rest) == len(refs):
            raise ValueError("这张图不在该角色的参考图库里")
        dis = [str(x) for x in (st.get("refs_disabled") or [])
               if str(x or "").strip()]
        if norm not in [_norm_ref(plugin, x) for x in dis]:
            dis.append(norm)
        st["refs"] = rest
        st["refs_disabled"] = dis
        if _norm_ref(plugin, st.get("ref")) == norm:
            st["ref"] = ""
        if _norm_ref(plugin, st.get("draw_ref")) == norm:
            st["draw_ref"] = ""
        raw["strategy"] = st

    pack_name = _set_entry_field(plugin, cid, mutate)
    if pack_name is None:
        raise ValueError(f"角色库里找不到 {cid}")
    return {"id": cid, "disabled": norm, "pack": pack_name}


def _enable_ref_core(plugin, cid: str, path: str) -> dict:
    """恢复停用的参考图：refs_disabled → refs（回到备选，不自动还原主参考）。"""
    norm = _norm_ref(plugin, path)
    if not norm:
        raise ValueError("路径无法归一化")

    def mutate(e, raw):
        st = raw.get("strategy") if isinstance(raw.get("strategy"), dict) else {}
        dis = [str(x) for x in (st.get("refs_disabled") or [])
               if str(x or "").strip()]
        rest = [x for x in dis if _norm_ref(plugin, x) != norm]
        if len(rest) == len(dis):
            raise ValueError("这张图不在该角色的已停用参考图里")
        refs = [str(x) for x in (st.get("refs") or []) if str(x or "").strip()]
        if norm not in [_norm_ref(plugin, x) for x in refs]:
            refs.append(norm)
        st["refs"] = refs
        st["refs_disabled"] = rest
        raw["strategy"] = st

    pack_name = _set_entry_field(plugin, cid, mutate)
    if pack_name is None:
        raise ValueError(f"角色库里找不到 {cid}")
    return {"id": cid, "enabled": norm, "pack": pack_name}


def _delete_ref_hard_core(plugin, cid: str, path: str) -> dict:
    """彻底删除已停用的参考图：先摘掉 refs_disabled 绑定，再把文件移入回收站。

    与立绘彻底删除同口径：只对已停用的开放；摘完绑定后仍被其他角色 / 作品
    封面引用时文件保留（v0.9.10 共用图守卫），只摘本角色的绑定。回收站 meta
    记 char_id，回收站清单能显示归属；还原只是文件搬回 refs/（变孤儿，
    工坊「未绑定图片」可重新绑定），与解绑后删除的还原路径一致。
    """
    norm = _norm_ref(plugin, path)
    if not norm:
        raise ValueError("路径无法归一化")

    def mutate(e, raw):
        st = raw.get("strategy") if isinstance(raw.get("strategy"), dict) else {}
        dis = [str(x) for x in (st.get("refs_disabled") or [])
               if str(x or "").strip()]
        rest = [x for x in dis if _norm_ref(plugin, x) != norm]
        if len(rest) == len(dis):
            raise ValueError("只有已停用的参考图才能彻底删除：请先停用")
        st["refs_disabled"] = rest
        raw["strategy"] = st

    pack_name = _set_entry_field(plugin, cid, mutate)
    if pack_name is None:
        raise ValueError(f"角色库里找不到 {cid}")

    fp = _safe_data_file(plugin, path)
    skipped = ""
    moved, trash_dir = 0, ""
    if fp is None:
        skipped = "文件本就不存在（只摘了停用绑定）"
    else:
        try:
            rel_s = fp.resolve().relative_to(
                Path(plugin._data_dir).resolve()).as_posix()
        except Exception:
            rel_s = ""
        if rel_s.startswith("portraits/"):
            skipped = "立绘文件请到「立绘」页删除（会进回收站）"
        elif _path_is_referenced(plugin, norm):
            skipped = ("这张图仍被其他角色或作品封面引用，文件保留"
                       "（只摘了本角色的停用绑定）")
        else:
            meta = {rel_s: {"char_id": cid, "kind": "ref"}} if rel_s else None
            moved, trash_dir = _trash_files(plugin, [path], meta=meta)
    return {"id": cid, "deleted": norm, "file_deleted": bool(moved),
            "file_skipped": skipped, "trash": trash_dir}


async def h_refs_disable(plugin) -> dict:
    """停用参考图（软删除，v0.65.0）：refs → refs_disabled，可恢复。"""
    body = await _body()
    cid = str(body.get("id") or "").strip()
    path = str(body.get("path") or "").strip()
    if not cid or not path:
        return err("缺少 id 或 path")
    try:
        res = await asyncio.to_thread(_disable_ref_core, plugin, cid, path)
    except ValueError as exc:
        return err(str(exc))
    except Exception as exc:
        logger.warning(f"[{PLUGIN_NAME}] 停用参考图失败\n{traceback.format_exc()}")
        return err(f"停用失败：{exc}")
    return ok(res)


async def h_refs_enable(plugin) -> dict:
    """恢复停用的参考图（v0.65.0）：refs_disabled → refs。"""
    body = await _body()
    cid = str(body.get("id") or "").strip()
    path = str(body.get("path") or "").strip()
    if not cid or not path:
        return err("缺少 id 或 path")
    try:
        res = await asyncio.to_thread(_enable_ref_core, plugin, cid, path)
    except ValueError as exc:
        return err(str(exc))
    except Exception as exc:
        logger.warning(f"[{PLUGIN_NAME}] 恢复参考图失败\n{traceback.format_exc()}")
        return err(f"恢复失败：{exc}")
    return ok(res)


async def h_refs_delete_hard(plugin) -> dict:
    """彻底删除已停用的参考图（v0.65.0）：摘停用绑定 + 文件进回收站。
    confirm 强校验对齐立绘彻底删除与调试区危险操作口径。"""
    body = await _body()
    if not body.get("confirm"):
        return err("缺少 confirm=true（彻底删除是不可逆操作）")
    cid = str(body.get("id") or "").strip()
    path = str(body.get("path") or "").strip()
    if not cid or not path:
        return err("缺少 id 或 path")
    try:
        res = await asyncio.to_thread(_delete_ref_hard_core, plugin, cid, path)
    except ValueError as exc:
        return err(str(exc))
    except Exception as exc:
        logger.warning(f"[{PLUGIN_NAME}] 彻底删除参考图失败\n{traceback.format_exc()}")
        return err(f"彻底删除失败：{exc}")
    return ok(res)


async def h_image_data(plugin) -> dict:
    """按路径返回整图 data URL（工坊点击放大查看用，走桥的 apiGet 通道）。

    路径经 _safe_data_file 校验（必须落在 data 目录内）。
    """
    body = await _body()
    path = str(body.get("path") or _q("path", "") or "").strip()
    fp = _safe_data_file(plugin, path)
    if fp is None:
        return err("图片不存在或不在数据目录内")
    st = fp.stat()
    if st.st_size > 25 * 1024 * 1024:
        return err("图片超过 25MB，无法预览")
    w, h = _image_dims(fp)
    import base64 as _b64
    import mimetypes as _mimetypes
    mime = _mimetypes.guess_type(str(fp))[0] or "image/png"
    data_url = "data:" + mime + ";base64," + _b64.b64encode(fp.read_bytes()).decode("ascii")
    # v0.77.2：大图查看器顶栏的「尺寸 / 存储大小」直接取磁盘真值，
    # 不依赖前端从 base64 反推（本地原图这条路必须精确到字节）。
    # v0.79.0：display_name 取显示名映射，前端顶栏优先显示它。
    rel = _image_rel_key(plugin, fp, path)
    store_obj = getattr(plugin, "_store", None)
    display = (store_obj.get_image_name(rel)
               if store_obj is not None and hasattr(store_obj, "get_image_name") else "")
    return ok({"data_url": data_url, "name": fp.name, "display_name": display,
               "path": rel, "width": w, "height": h, "size": int(st.st_size)})


async def h_image_name(plugin) -> dict:
    """图片显示名读写（v0.79.0）：只改 image_names 映射，磁盘文件与引用都不动。

    POST 带 name = 改名（空串清除映射，界面回退文件名）；不带 name = 只读当前名。
    与 /image/data 共用 _safe_data_file + _image_rel_key，路径口径完全一致。
    """
    body = await _body()
    path = str(body.get("path") or _q("path", "") or "").strip()
    fp = _safe_data_file(plugin, path)
    if fp is None:
        return err("图片不存在或不在数据目录内")
    rel = _image_rel_key(plugin, fp, path)
    store_obj = getattr(plugin, "_store", None)
    if store_obj is None or not hasattr(store_obj, "set_image_name"):
        return err("插件尚未初始化完成（DB 不可用）")
    if "name" in body:
        name = store_obj.set_image_name(rel, str(body.get("name") or ""))
        return ok({"path": rel, "name": name})
    return ok({"path": rel, "name": store_obj.get_image_name(rel)})


async def h_llm_providers(plugin) -> dict:
    """列出可用的对话模型（LLM 提供商），供配置页「提示词用对话模型」下拉。

    provider 元数据读 provider_config（id / model_config.model）；单个实例
    读取失败只跳过该实例，不影响整体。
    """
    items = []
    seen: set = set()
    try:
        provs = plugin.context.get_all_providers() or []
    except Exception:
        provs = []
    for p in provs:
        try:
            conf = getattr(p, "provider_config", None) or {}
            pid = str(conf.get("id") or getattr(p, "id", "") or "").strip()
            if not pid or pid in seen:
                continue
            seen.add(pid)
            model = ""
            try:
                model = str(p.get_model() or "")
            except Exception:
                model = ""
            if not model:
                mc = conf.get("model_config") or {}
                model = str(mc.get("model") or "") if isinstance(mc, dict) else ""
            items.append({"id": pid, "model": model})
        except Exception:
            continue
    items.sort(key=lambda it: it["id"])
    return ok({"providers": items})


# ---------- 自定义素材库（v0.43.0：工坊「素材库」页签） ----------
# 主题 / 模板 / 场景 / 维度词表原本全是 prompt_gen.py 的硬编码常量，用户想调
# 只能改源码重打包。这里把「用户自建 / 停用」独立落到
# data_dir/waifu_presets.json：内置项只读但可停用、可复制成自定义；自定义项
# 可增删改。内存缓存给 prompt_gen 的 provider 用（每次出图都会调，不能读盘），
# 保存后立刻 reload，试画台 / 批量补图 / 抽卡预览同步生效。
_PRESETS_FILE = "waifu_presets.json"
_PRESETS_CACHE = {"themes": [], "disabled_builtin": [],
                  "dim_custom": {}, "dim_disabled": {}}
_DIM_KEYS = tuple(prompt_gen.DIMS.keys())
_DIM_LABELS = {
    "compose": "构图", "framing": "取景", "artstyle": "画风",
    "outfit": "服装", "footwear": "鞋袜", "headwear": "头饰",
    "outerwear": "外套", "background": "背景", "pose": "姿势",
    "expression": "表情", "body": "体型",
}
_GROUP_LABELS = {"content": "内容主题", "tpl": "立绘模板",
                 "art": "纯画风", "scene": "完整场景"}
_THEME_KW_FIELDS = ("outfit_kw", "bg_kw", "pose_kw", "compose_kw",
                    "expression_kw", "artstyle_kw")


def _theme_group(tid) -> str:
    tid = str(tid or "")
    if tid.startswith("tpl_"):
        return "tpl"
    if tid.startswith("art_"):
        return "art"
    if tid.startswith("scene_"):
        return "scene"
    return "content"


def _presets_path(plugin) -> Path:
    return Path(plugin._data_dir) / _PRESETS_FILE


def _clean_str_list(v, limit=40, item_len=80) -> list:
    """任意输入 → 去空去重的短字符串数组（按行或逗号分隔都可）。"""
    if isinstance(v, str):
        v = [x.strip() for x in v.replace("，", ",").replace("\n", ",").split(",")]
    if not isinstance(v, (list, tuple)):
        return []
    out, seen = [], set()
    for x in list(v)[:limit]:
        s = str(x or "").strip()[:item_len]
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def _normalize_presets(data) -> dict:
    """把前端送来的任意形状收成固定结构 + 白名单，脏数据不进运行时。"""
    d = data if isinstance(data, dict) else {}
    builtin_ids = {str(t["id"]) for t in prompt_gen.THEMES}
    disabled = [x for x in _clean_str_list(d.get("disabled_builtin"), 200)
                if x in builtin_ids]
    themes = {}
    for t in (d.get("themes") or [])[:200]:
        if not isinstance(t, dict):
            continue
        tid = str(t.get("id") or "").strip()[:48]
        label = str(t.get("label") or "").strip()[:60]
        # 自定义 id 必须 usr_ 前缀：random/tpl_/art_/scene_ 都承载业务语义
        # （轮换池排除、下拉分组），撞前缀会把内置逻辑搞乱。
        if not tid.startswith("usr_") or not label:
            continue
        grp = str(t.get("group") or "content")
        item = {"id": tid, "label": label,
                "group": grp if grp in _GROUP_LABELS else "content",
                "enabled": bool(t.get("enabled", True))}
        for k in _THEME_KW_FIELDS:
            item[k] = _clean_str_list(t.get(k))
        item["plain_dims"] = [x for x in _clean_str_list(t.get("plain_dims"), 20)
                              if x in _DIM_KEYS]
        # v0.43.3：固定短语只要中英任一非空就保留——旧版只认 zh，纯英文工作流
        # （danbooru 串）写的自定义固定短语会被静默丢掉。
        fd = t.get("fixed_dims")
        if isinstance(fd, dict):
            item["fixed_dims"] = {
                k: {"zh": str(v.get("zh") or "")[:80],
                    "en": str(v.get("en") or "")[:120]}
                for k, v in list(fd.items())[:20]
                if k in _DIM_KEYS and isinstance(v, dict)
                and (str(v.get("zh") or "").strip()
                     or str(v.get("en") or "").strip())}
        themes[tid] = item
    dim_custom, dim_disabled = {}, {}
    dc = d.get("dim_custom") if isinstance(d.get("dim_custom"), dict) else {}
    dd = d.get("dim_disabled") if isinstance(d.get("dim_disabled"), dict) else {}
    for dim in _DIM_KEYS:
        words = _clean_str_list(dc.get(dim), 200)
        if words:
            dim_custom[dim] = words
        off = _clean_str_list(dd.get(dim), 1000)
        if off:
            dim_disabled[dim] = off
    return {"version": 1, "themes": list(themes.values()),
            "disabled_builtin": disabled,
            "dim_custom": dim_custom, "dim_disabled": dim_disabled}


def reload_presets(plugin) -> dict:
    """读盘 → 规范化 → 换掉内存缓存（register 与保存后调用）。"""
    global _PRESETS_CACHE
    raw = {}
    try:
        raw = _json_load(_presets_path(plugin))
    except FileNotFoundError:
        pass
    except Exception:
        logger.warning(f"[{PLUGIN_NAME}] 自定义素材读取失败，按内置处理\n"
                       f"{traceback.format_exc()}")
    _PRESETS_CACHE = _normalize_presets(raw)
    return _PRESETS_CACHE


async def h_presets_get(plugin) -> dict:
    c = reload_presets(plugin)
    return ok({
        "builtin_themes": [
            dict(t, group=_theme_group(t.get("id")), builtin=True)
            for t in prompt_gen.THEMES],
        "dim_pools": {
            k: [str(it.get("zh") or "") for it in v
                if str(it.get("zh") or "").strip()]
            for k, v in prompt_gen.DIMS.items()},
        "dim_keys": list(_DIM_KEYS),
        "dim_labels": _DIM_LABELS,
        "group_labels": _GROUP_LABELS,
        "custom": c,
    })


async def h_presets_set(plugin) -> dict:
    body = await _body()
    payload = body.get("presets") if isinstance(body.get("presets"), dict) else body
    data = _normalize_presets(payload)
    try:
        _json_save(_presets_path(plugin), data)
    except Exception as exc:
        return err(f"素材库写盘失败：{exc}")
    reload_presets(plugin)
    return ok({"custom": _PRESETS_CACHE,
               "themes": len(prompt_gen.all_themes()),
               "content_ids": len(prompt_gen.content_theme_ids())})


# ---------- 主题与提示词预览（试画台第 2 步，v0.6.0） ----------

async def h_themes(plugin) -> dict:
    # v0.43.0：下拉走合并后的主题（自定义可用、被停用的内置不再出现）
    # v0.83.0：固定 30 套单列返回，不混进手动下拉 / 随机池
    return ok({"themes": [{"id": t["id"], "label": t["label"]}
                          for t in prompt_gen.all_themes()],
               "fixed_themes": [{"id": t["id"], "label": t["label"],
                                 "portrait_fit": t.get("portrait_fit", ""),
                                 "style_family": t.get("style_family", "")}
                                for t in fixed_themes.THEMES]})


async def h_prompt_preview(plugin) -> dict:
    """生成提示词预览（不绘图）：返回维度标签 + 最终提示词文本。

    attempt 用于「换一版」：混进种子做预览层扰动（不影响抽卡主链路的决定论）。
    dim_state（v0.14.0）：维度级控制 {attempts, fixed, disabled, enabled}——
    面板每个维度 chip 可单独重摇/锁定/移除/启用，见 prompt_gen.apply_dim_state。
    用户确认后的提示词文本经 jobs/start 的 prompt 字段直通出图。
    响应 dims 字段保持旧形状（非空维度 [{label, zh}]，试画台只读展示用），
    全量维度状态另放 dim_control（生成立绘弹窗的可交互 chip 用）。
    """
    body = await _body()
    cid = str(body.get("id") or "").strip()
    if not cid:
        return err("缺少 id")
    entry = pool.find_entry(pool.load_packs(_pools_dir(plugin), logger), cid)
    if entry is None:
        return err(f"角色库里找不到「{cid}」")
    override = body.get("override") if isinstance(body.get("override"), dict) else None
    if override:
        entry = draw.effective_entry(entry, override)
    theme_id = str(body.get("theme") or "random").strip()
    custom = str(body.get("custom") or "").strip()[:300]
    outfit = str(body.get("outfit") or "").strip().strip("。，,")[:80]
    try:
        attempt = max(0, int(body.get("attempt") or 0))
    except (TypeError, ValueError):
        attempt = 0
    dim_state = body.get("dim_state") if isinstance(body.get("dim_state"), dict) else {}
    # 穿搭输入框非空时 outfit 由 override 接管（pick_variations 末段覆盖），
    # 维度级重摇/锁定对 outfit 不生效——避免「面板锁了款、输入框又盖掉」的歧义
    if outfit:
        dim_state = dict(dim_state)
        fixed = dict(dim_state.get("fixed") or {})
        fixed.pop("outfit", None)
        attempts = dict(dim_state.get("attempts") or {})
        attempts.pop("outfit", None)
        dim_state["fixed"] = fixed
        dim_state["attempts"] = attempts
        dim_state["disabled"] = [d for d in (dim_state.get("disabled") or [])
                                 if d != "outfit"]
        dim_state["enabled"] = [d for d in (dim_state.get("enabled") or [])
                                if d != "outfit"]
    date = plugin._today()
    salt = str(plugin._cfg("salt", "moe-waifu"))
    # v0.23.1：预览只读查询「下一个可用 seq」，绝不消耗号；实际生成走
    # alloc_portrait_seq() 原子占用，正常情况下预览编号 = 实出编号。
    seq = plugin._store.next_portrait_seq(cid) if plugin._store else 0
    seed_int = pool.portrait_seed_int(cid, date, seq, salt)
    if attempt:
        seed_int = (seed_int + attempt * 7919) % (2 ** 31)
    cfg = plugin._draw_cfg()
    prompt_text, source = await prompt_gen.build_generation_prompt(
        plugin.context, cfg, entry, seed_int, theme_id, custom, outfit, dim_state
    )
    # dims 展示与提示词文本必须同源同序：镜像 build_generation_prompt 内部的
    # picks 计算链（全池→主题子集→图生图强制单图→维度级控制），两处改动要同步。
    # v0.20.0：random 在预览与生成两侧都按同一种子实摇（resolve_theme 决定论）
    theme, _theme_rec = prompt_gen.resolve_theme(theme_id, seed_int)
    # v0.29.10：random 实摇出的主题带回前端展示（「本轮摇出：X」）——预览种子
    # 按 角色+日期+seq 恒定，摇中什么此前完全黑箱，维度重摇被困在单元素主题
    # 子集里时（实测画风永远黏土手办）用户无从排查
    # v0.85.0：手动指定 fx_ 套装时也要在提示词预览里显示套装名（旧版只查
    # all_themes()，固定主题不在里面 → 名字空白），统一走 _theme_labels()。
    _theme_label = ""
    if _theme_rec:
        _theme_label = str(_theme_labels().get(str(_theme_rec), ""))
    theme_resolved = ({"id": str(_theme_rec), "label": _theme_label}
                      if _theme_rec else None)
    picks = prompt_gen.pick_variations(seed_int, theme, outfit,
                                       prompt_gen.keep_dims_of(entry))
    # v0.22.4：与 build_generation_prompt 同口径——非模板主题一律强制单图，
    # 不再按 strategy_type 区分（文生图此前会漏，预览显示三视图、实际出单图）。
    # v0.35.0：keep 同口径——预览维度 chip 与提示词一致（人设固装维度不出现）。
    if not (theme and theme.get("compose_kw")):
        picks = prompt_gen.force_single_view(picks)
    picks = prompt_gen.apply_dim_state(picks, seed_int, dim_state, theme,
                                       prompt_gen.keep_dims_of(entry))
    dims = [{"label": label, "zh": zh}
            for label, zh in prompt_gen.variation_zh_list(picks)]
    body_zh = str((picks.get("body") or {}).get("zh") or "").strip()
    style = ""
    if str(entry.get("strategy_type") or "base") != "img2img":
        # v0.29.7：与生成侧同口径——按条目/本次覆盖的实际工作流探测底模风格
        style = prompt_gen.detect_t2i_style(
            plugin.context, prompt_gen.effective_workflow(entry, cfg))
    # v0.14.0：全量维度状态（生成立绘弹窗 chip 渲染 + 增删维度菜单用）
    fixed_map = dim_state.get("fixed") if isinstance(dim_state.get("fixed"), dict) else {}
    disabled = set(dim_state.get("disabled") or [])
    dim_control = {
        "dims": [{"dim": tag, "label": label,
                  "zh": str((picks.get(tag) or {}).get("zh") or "").strip(),
                  "fixed": tag in fixed_map, "off": tag in disabled}
                 for label, tag in prompt_gen.DIM_ORDER],
        "seed": seed_int, "attempt": attempt,
    }
    return ok({"prompt": prompt_text, "source": source, "style": style,
               "dims": dims, "body": body_zh, "seed": seed_int, "attempt": attempt,
               "theme_resolved": theme_resolved,
               "dim_control": dim_control})


async def h_prompt_artist(plugin) -> dict:
    """AI 画师模式（v0.38.0）：不经预设维度池，LLM 以画师身份整体创作提示词。

    产出落回前端提示词框，走既有的「确认后 prompt 直通」链路出图——绘图链路
    零改动。theme 只作题材灵感（可空）；outfit 是用户指定穿搭；attempt 用于
    「再想一张」扰动。未配置对话模型 / 超时 / 空返回时返回可读错误信封。
    """
    body = await _body()
    cid = str(body.get("id") or "").strip()
    if not cid:
        return err("缺少 id")
    entry = pool.find_entry(pool.load_packs(_pools_dir(plugin), logger), cid)
    if entry is None:
        return err(f"角色库里找不到「{cid}」")
    override = body.get("override") if isinstance(body.get("override"), dict) else None
    if override:
        entry = draw.effective_entry(entry, override)
    theme_id = str(body.get("theme") or "").strip()
    custom = str(body.get("custom") or "").strip()[:300]
    outfit = str(body.get("outfit") or "").strip().strip("。，,")[:80]
    try:
        attempt = max(0, int(body.get("attempt") or 0))
    except (TypeError, ValueError):
        attempt = 0
    date = plugin._today()
    salt = str(plugin._cfg("salt", "moe-waifu"))
    seq = plugin._store.next_portrait_seq(cid) if plugin._store else 0
    seed_int = pool.portrait_seed_int(cid, date, seq, salt)
    if attempt:
        seed_int = (seed_int + attempt * 7919) % (2 ** 31)
    cfg = plugin._draw_cfg()
    try:
        prompt_text, source = await prompt_gen.build_artist_prompt(
            plugin.context, cfg, entry, seed_int,
            theme_id=theme_id, custom=custom, outfit=outfit)
    except RuntimeError as exc:
        return err(str(exc))
    except Exception as exc:
        logger.warning(f"[{PLUGIN_NAME}] AI 画师出词失败\n{traceback.format_exc()}")
        return err(f"AI 画师出词失败：{exc}")
    return ok({"prompt": prompt_text, "source": source, "seed": seed_int,
               "attempt": attempt})


async def h_prompt_pools(plugin) -> dict:
    """维度池下拉选项（v0.14.0）：每个维度池的非空中文短语，按权重降序。

    生成立绘弹窗打开时拉一次即可（池是静态数据），供「点击 chip 选定值 /
    单独随机」用；不含配色（配色跟随种子随机，锁定款式时不叠色）。
    """
    return ok({"pools": prompt_gen.dim_pool_options()})


# ---------- 作品发现（v0.18.0）：作品名 → websearch(可选增强) + LLM → 角色草稿 → 勾选入库 ----------

_DISCOVER_SYSTEM = (
    "你为「萌萌今日老婆」插件的角色库草稿补充角色。只输出一个 JSON 数组——不要 "
    "markdown 围栏、不要解释、不要多余文本。每项字段：name（角色中文常用译名）、"
    "series（作品名）、category（anime / gal / game / other 之一）、tier（S/A/B/C，"
    "人气越高越高档，宁低勿高）、tags_en（英文 danbooru 风格画图 tags，逗号分隔，"
    "必须包含发色、瞳色、发型、显著服饰或特征）、color（贴合角色形象的 #RRGGBB "
    "主题色）。只收录女性角色（本插件抽卡对象为女角色）；5~12 位；拿不准的角色"
    "宁缺勿编。"
)


def _extract_json_array(text: str) -> list:
    """从 LLM 输出里抠第一个平衡的 JSON 数组（容错围栏/前后废话/转义引号）。"""
    s = str(text or "")
    start = s.find("[")
    if start < 0:
        return []
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(s)):
        ch = s[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                import json as _json
                try:
                    arr = _json.loads(s[start:i + 1])
                    return arr if isinstance(arr, list) else []
                except Exception:
                    return []
    return []


def _ws_run_context(plugin):
    """给内部 websearch 工具的 call(context) 造最小 ContextWrapper 桩。

    TavilyWebSearchTool.call 等只经 _get_runtime(context) 读
    context.context.event.unified_msg_origin 与 context.context.context.get_config(umo)
    （拿 provider_settings 里的 API key），三个属性齐即可。
    """
    import types as _types
    try:
        cfg = plugin.context.get_config()
    except Exception:
        cfg = {}
    event = _types.SimpleNamespace(unified_msg_origin="webui")
    inner = _types.SimpleNamespace(get_config=lambda umo=None: cfg)
    agent_ctx = _types.SimpleNamespace(event=event, context=inner)
    return _types.SimpleNamespace(context=agent_ctx)


_WEB_SEARCH_TOOL_NAMES = (
    "web_search_tavily", "web_search_bocha", "web_search_brave",
    "web_search_baidu", "web_search_exa", "web_search_anysearch",
    "web_search_serpapi", "web_search_deepseek",
)


def _tool_getter(manager):
    """拿到 FunctionToolManager 的按名取工具方法。

    ⚠️ AstrBot 4.29 起把 `get_tool` 改名成 `get_func`（内置 web_search_* 也走
    这个入口）。v0.29.0 这里只写了 `manager.get_tool(name)`，AttributeError 被
    下面的 except 静默吞掉 → 每次都 `tool = None` → 联网检索恒为空 → 「联网校对」
    实际一直只用模型瞎猜（用户反馈「总是拿角色名硬编，和作品设定对不上」就是这个）。
    两个名字都探测，往后 AstrBot 再改名不至于又静默降级。
    """
    for attr in ("get_func", "get_tool"):
        fn = getattr(manager, attr, None)
        if callable(fn):
            return fn
    return None


# 检索失败原因 → 给用户看的人话（前端弹 warning 用；空串 = 成功）
_WS_FAIL_TEXT = {
    "no_manager": "拿不到 AstrBot 的 LLM 工具管理器",
    "no_getter": "AstrBot 工具管理器接口不兼容（既无 get_func 也无 get_tool）",
    "no_tools": "AstrBot 未启用任何 web_search_* 工具（管理面板 → 提供商设置 → "
                "启用联网搜索并填 API Key）",
    "all_failed": "web_search 工具存在但全部调用失败（检查 API Key 是否有效、"
                  "网络与余额）",
}

# 工具名 → AstrBot provider_settings 里的 Key 字段（状态页用来判断「配没配 Key」）
_WEBSEARCH_KEY_FIELDS = {
    "web_search_tavily": "websearch_tavily_key",
    "web_search_bocha": "websearch_bocha_key",
    "web_search_brave": "websearch_brave_key",
    "web_search_baidu": "websearch_baidu_app_builder_key",
    "web_search_exa": "websearch_exa_key",
    "web_search_anysearch": "websearch_anysearch_key",
    "web_search_serpapi": "websearch_serpapi_key",
    "web_search_deepseek": "websearch_deepseek_key",
}


def _ws_provider_settings(plugin) -> dict:
    """读 AstrBot 全局配置里的 provider_settings（拿不到就空 dict，别炸）。"""
    try:
        cfg = plugin.context.get_config()
    except Exception:
        return {}
    try:
        ps = cfg.get("provider_settings", {}) if isinstance(cfg, dict) else {}
        return ps if isinstance(ps, dict) else {}
    except Exception:
        return {}


async def _web_search_text_ex(plugin, query: str, max_results: int = 10,
                              timeout: int = 25) -> tuple:
    """联网检索完整版：返回 (摘要文本, 失败原因码)。

    原因码见 _WS_FAIL_TEXT（"" = 成功）。v0.29.2：失败原因要能回到前端——
    用户点了「联网补写」却拿到纯模型瞎编的结果，必须明确告诉他是没启用工具、
    没配 Key 还是调用全挂，而不是一句含糊的「未取到网络检索」。
    """
    try:
        manager = plugin.context.get_llm_tool_manager()
        if manager is None:
            logger.warning("[" + PLUGIN_NAME + "] 拿不到 LLM 工具管理器，联网检索不可用")
            return "", "no_manager"
        getter = _tool_getter(manager)
        if getter is None:
            logger.warning("[" + PLUGIN_NAME + "] FunctionToolManager 既无 get_func 也无 "
                           "get_tool，联网检索不可用（AstrBot 接口可能又改名了）")
            return "", "no_getter"
        tools = []
        for name in _WEB_SEARCH_TOOL_NAMES:
            try:
                tool = getter(name)
            except Exception:
                tool = None
            if tool is not None:
                tools.append(tool)
        if not tools:
            logger.info("[" + PLUGIN_NAME + "] 没有可用的 web_search_* 工具："
                        "请在 AstrBot 里启用任一联网搜索提供商并填 API Key")
            return "", "no_tools"
        # 已激活优先，禁用/未激活的排后面兜底（它们的 call 里还会自己校验 Key）
        tools.sort(key=lambda t: 0 if bool(getattr(t, "active", True)) else 1)
        run_ctx = _ws_run_context(plugin)
        for tool in tools:
            try:
                res = await asyncio.wait_for(
                    tool.call(run_ctx, query=query, max_results=max_results),
                    timeout=timeout)
            except Exception:
                continue
            text = res if isinstance(res, str) else str(res)
            if text and not text.startswith("Error") and len(text.strip()) > 10:
                logger.info("[" + PLUGIN_NAME + "] 联网检索命中 "
                            + str(getattr(tool, "name", "?"))
                            + f"（{len(text)} 字）：{query}")
                return text[:6000], ""
        logger.info("[" + PLUGIN_NAME + "] websearch 全部失败/未配 Key，降级 LLM-only："
                    + query)
        return "", "all_failed"
    except Exception:
        logger.warning("[" + PLUGIN_NAME + "] websearch 不可用，降级 LLM-only",
                       exc_info=True)
        return "", "all_failed"


async def _web_search_text(plugin, query: str, max_results: int = 10,
                           timeout: int = 25) -> str:
    """内部 websearch 工具链（按常用顺序探测第一个真的能出结果的）。

    失败/未配置/超时一律返回空串（调用方降级 LLM-only，功能不因此不可用）。
    要拿失败原因（弹给用户看）请用 _web_search_text_ex。
    """
    return (await _web_search_text_ex(plugin, query, max_results=max_results,
                                      timeout=timeout))[0]


async def h_websearch_status(plugin) -> dict:
    """联网检索可用性自检：哪些 web_search_* 工具在、激活没、Key 配没配。

    详情页印象语卡进页面时拉一次，把「联网可用 / 为什么不可用」直接摆在
    用户眼前，而不是等点了补写才发现生成的内容是瞎编的。
    """
    try:
        manager = plugin.context.get_llm_tool_manager()
    except Exception:
        manager = None
    if manager is None:
        return ok({"available": False, "getter": "", "tools": [],
                   "reason": _WS_FAIL_TEXT["no_manager"]})
    getter = _tool_getter(manager)
    if getter is None:
        return ok({"available": False, "getter": "", "tools": [],
                   "reason": _WS_FAIL_TEXT["no_getter"]})
    ps = _ws_provider_settings(plugin)
    tools = []
    for name in _WEB_SEARCH_TOOL_NAMES:
        try:
            tool = getter(name)
        except Exception:
            tool = None
        if tool is None:
            continue
        key_field = _WEBSEARCH_KEY_FIELDS.get(name, "")
        has_key = False
        try:
            # Key 字段可能是 str 或 list（多 Key 轮换），有内容就算配了
            has_key = bool(ps.get(key_field)) if key_field else False
        except Exception:
            has_key = False
        tools.append({"name": name,
                      "active": bool(getattr(tool, "active", True)),
                      "key": has_key})
    reason = "" if tools else _WS_FAIL_TEXT["no_tools"]
    return ok({"available": bool(tools),
               "getter": "get_func" if callable(getattr(manager, "get_func", None))
                         else "get_tool",
               "tools": tools, "reason": reason})


def _character_query(name: str, series: str, extra: str = "角色设定 性格 名台词") -> str:
    """角色检索查询串：作品名打头锚定，避免同名角色串台。

    只用角色名去搜是这次「印象语和作品对不上」的另一半原因——二次元同名角色
    （樱 / 凛 / 零 / Saber 之类）一抓一大把，搜出来常常是别的作品那位。
    作品名放最前并加书名号，搜索引擎才会按作品收敛。
    """
    name = str(name or "").strip()
    series = str(series or "").strip()
    extra = str(extra or "").strip()
    if series:
        return f"《{series}》{name} {extra}".strip()
    return f"{name} 动漫 角色 {extra}".strip()


async def _discover_search_text(plugin, series: str) -> str:
    """作品发现的检索入口（保留旧名字，内部复用 _web_search_text）。"""
    return await _web_search_text(plugin, series + " 角色 成员 列表 资料")


async def _discover_llm_draft(plugin, series: str, search_text: str) -> list:
    """LLM 生成角色草稿（复用提示词 LLM 通道）；失败返回空表。"""
    try:
        cfg = plugin._draw_cfg()
        provider = await prompt_gen._resolve_provider(
            plugin.context, cfg.get("prompt_llm_provider", ""))
        if provider is None:
            return []
        timeout = int(cfg.get("prompt_llm_timeout", 30) or 30)
        if timeout <= 0:
            timeout = 30
        segs = ["作品：" + series + "。请给出该作品中适合抽取的女性角色草稿。"]
        if search_text:
            segs.append("网络检索摘要（仅供参考，可能截断或失效）：\n" + search_text)
        resp = await asyncio.wait_for(
            provider.text_chat(prompt="\n".join(segs), session_id=None,
                               system_prompt=_DISCOVER_SYSTEM),
            timeout=timeout + 30)
        arr = _extract_json_array(getattr(resp, "completion_text", "") or "")
        out = []
        for it in arr if isinstance(arr, list) else []:
            if not isinstance(it, dict):
                continue
            name = str(it.get("name") or "").strip()
            tags = str(it.get("tags_en") or "").strip()
            if not name or not tags:
                continue
            out.append({
                "id": "disc_" + str(abs(hash((series, name))) % 10 ** 8),
                "name": name[:40],
                "series": str(it.get("series") or series).strip()[:60],
                "category": str(it.get("category") or "anime").strip().lower(),
                "tier": str(it.get("tier") or "C").strip().upper()[:2],
                "tags_en": tags[:300],
                "color": str(it.get("color") or "#E8B4C8").strip()[:9],
            })
        return out[:12]
    except Exception:
        logger.warning("[" + PLUGIN_NAME + "] 作品发现 LLM 草稿失败", exc_info=True)
        return []


async def h_works_discover(plugin) -> dict:
    """作品发现：作品名 → 角色草稿（不入库）。source 标注 llm / websearch+llm。"""
    body = await _body()
    series = str(body.get("series") or "").strip()[:60]
    if not series:
        return err("请输入作品名")
    search_text = await _discover_search_text(plugin, series)
    candidates = await _discover_llm_draft(plugin, series, search_text)
    if not candidates:
        return err("没有生成候选：检查对话模型是否可用，或换一个作品名")
    return ok({"series": series, "candidates": candidates,
               "source": "websearch+llm" if search_text else "llm"})


def _discover_add_core(plugin, pack_name: str, rows: list) -> dict:
    """勾选草稿批量入库（同步 core，脱离 quart 可直测）。"""
    # v0.69.0：DB 真源下 _load_pack_file 对空 category 也返回结构，
    # 「目标是否存在」改按类型注册表判定。
    if pack_name not in {t["key"] for t in load_type_registry(plugin)}:
        return {"error": "类型不存在：" + pack_name}
    loaded = _load_pack_file(plugin, pack_name)
    if loaded is None:
        return {"error": "类型不存在：" + pack_name}
    path, data = loaded
    entries = data.get("entries") if isinstance(data.get("entries"), list) else []
    existing_ids = set()
    for pack in pool.load_packs(_pools_dir(plugin), logger):
        for raw in pack["entries"]:
            other = pool.normalize_entry(raw, pack["pack"])
            if other:
                existing_ids.add(other["id"])
    added, dup = 0, 0
    for row in rows[:12]:
        if not isinstance(row, dict):
            continue
        normalized = pool.normalize_entry(row, pack_name)
        if normalized is None:
            continue
        if normalized["id"] in existing_ids:
            dup += 1
            continue
        # v0.31.0：入库日期随条目记录（作品发现新建的角色）
        try:
            normalized["added_at"] = plugin._today()
        except Exception:
            normalized["added_at"] = time.strftime("%Y-%m-%d")
        entries.append(normalized)
        existing_ids.add(normalized["id"])
        added += 1
    if added:
        data["entries"] = entries
        _json_save(path, data)
    return {"added": added, "dup": dup}


async def h_works_discover_add(plugin) -> dict:
    """勾选的草稿批量入库（unverified，入库后去试画验证）。"""
    body = await _body()
    pack_name = str(body.get("pack") or "").strip()
    rows = body.get("entries")
    if not pack_name or not isinstance(rows, list) or not rows:
        return err("缺少 pack 或 entries")
    result = _discover_add_core(plugin, pack_name, rows)
    if "error" in result:
        return err(result["error"])
    return ok(result)


# ---------- 批量补图队列（v0.16.0） ----------
# 前提（用户口径）：① 角色有可用图生图源（strategy.ref / gen_refs 文件真实存在，
# 「不存在则跳过」；batch_require_ref=false 可关）② 立绘数不足配额（缺几张补几张）。
# 主题由 batch_fill.theme_plan 伪随机轮换（相邻不重复），随档记录。

def _batch_runner(plugin):
    """插件实例常驻的队列（进程内存态，重启即清）；首次访问惰性创建。"""
    runner = getattr(plugin, "_batch", None)
    if runner is None:
        runner = batch_fill.BatchRunner()
        plugin._batch = runner
    return runner


def _batch_scope_entries(plugin, body) -> list:
    """范围筛选：启用卷 ∩ verified，再按 mode=all/packs/series/chars 过滤。"""
    packs = pool.load_packs(_pools_dir(plugin), logger)
    mode = str(body.get("mode") or "all").strip()
    # v0.25.3：空串 / 占位项一律忽略。「全部作品」由**空列表**表达——旧前端
    # 把哨兵 value="" 当成真实 series 发过来，过滤后 0 命中（用户截图）。
    def _ids(key: str) -> set:
        return {str(x).strip() for x in (body.get(key) or []) if str(x).strip()}

    sel_packs = _ids("packs")
    sel_series = _ids("series")
    sel_chars = _ids("chars")
    out = []
    for p in packs:
        if not p.get("enabled", True):
            continue
        # v0.25.4：卷名只在卷对象上，条目里通常没有 pack 字段——用原始条目
        # `e.get("pack")` 判断会让「按卷」模式连选了卷都 0 命中。
        pack_name = str(p.get("pack") or "")
        for e in p.get("entries") or []:
            if not e.get("verified", False):
                continue
            # v0.25.4：**空选择 = 不过滤（全部）**。旧写法 `not sel_x or ...`
            # 会在没勾任何项时把所有角色都 continue 掉——这正是「不选作品就
            # 补不了图」的原因；只有真的选了才收窄范围。
            if mode == "packs" and sel_packs and pack_name not in sel_packs:
                continue
            if mode == "series" and sel_series \
                    and str(e.get("series") or "") not in sel_series:
                continue
            if mode == "chars" and sel_chars \
                    and str(e.get("id") or "") not in sel_chars:
                continue
            out.append(e)
    return out


def _batch_candidates(plugin, body) -> tuple:
    """按前提筛出补图对象，返回 (candidates, skipped_ref, quota, require_ref)。"""
    entries = _batch_scope_entries(plugin, body)
    quota = max(1, int(plugin._cfg("portraits_per_char", 5)))
    require_ref = bool(plugin._cfg("batch_require_ref", True))
    cands = batch_fill.pick_candidates(
        entries,
        lambda cid: (plugin._store.count_portraits(cid) if plugin._store else 0),
        quota, require_ref,
        lambda e: draw.has_gen_refs(e, plugin._data_dir))
    # 预览友好：因「无可用参考图」被跳过的角色（立绘不足配额的那部分）
    chosen = {c["entry"].get("id") for c in cands}
    skipped = []
    for e in entries:
        if e.get("id") in chosen:
            continue
        have = plugin._store.count_portraits(e.get("id")) if plugin._store else 0
        if have < quota and require_ref and not draw.has_gen_refs(e, plugin._data_dir):
            skipped.append({"char_id": e.get("id"), "name": e.get("name"),
                            "reason": "无可用参考图"})
    # v0.22.4：该角色已用过的主题一并交给 theme_plan，续补不再重放老主题。
    # 预览与实际启动共用这份 cands，主题序列才不会「预览一套、实出一套」。
    for c in cands:
        try:
            rows = (plugin._store.list_portraits(str(c["entry"].get("id") or ""))
                    if plugin._store else [])
        except Exception:
            rows = []
        used = []
        for r in rows or []:
            try:
                t = str(r["theme"] or "").strip()
            except (KeyError, IndexError, TypeError):
                t = ""
            if t:
                used.append(t)
        c["used_themes"] = used
    return cands, skipped, quota, require_ref


def _batch_art_every(plugin) -> int:
    """补图主题里纯画风（art_*）的掺入间隔：每 N 张 1 张，0 = 不掺（v0.54.8）。"""
    try:
        return _int_clamp(plugin._cfg("batch_art_every", 5), 5, 0, 50)
    except Exception:
        return 5


def _theme_mode(body) -> str:
    """批量主题模式（v0.85.0）：fixed 固定随机 / order 按编号顺序 / legacy 旧版随机。

    保留原来的赋值行写法（test_ui_v042 有源码守卫）；只在返回值上新增 order。
    """
    m = str((body or {}).get("theme_mode") or "fixed").strip().lower()
    if m in ("order", "ordered", "顺序", "按编号"):
        return "order"
    return "legacy" if m in ("legacy", "old", "旧版") else "fixed"


def _theme_labels() -> dict:
    """旧版 + 固定主题的名字表（固定主题不进手动下拉，但预览要显示名字）。"""
    labels = {str(t["id"]): str(t["label"]) for t in prompt_gen.all_themes()}
    labels.update(fixed_themes.labels())
    return labels


async def h_batch_preview(plugin) -> dict:
    """dry-run：返回将补图的角色清单（含每张将套用的主题序列）与跳过名单。"""
    body = await _body()
    cands, skipped, quota, require_ref = _batch_candidates(plugin, body)
    salt = str(plugin._cfg("salt", "moe-waifu"))
    date = plugin._today()
    mode = _theme_mode(body)
    labels = _theme_labels()
    art_every = _batch_art_every(plugin)
    items = []
    for c in cands:
        e = c["entry"]
        themes = batch_fill.plan_themes(
            str(e.get("id") or ""), salt, c["need"],
            have=c["have"], date=date, used=c.get("used_themes") or [],
            art_every=art_every, mode=mode)
        labels_list = [labels.get(t, t) for t in themes]
        items.append({
            "char_id": e.get("id"), "name": e.get("name"),
            "series": e.get("series"), "pack": e.get("pack"),
            "have": c["have"], "need": c["need"],
            # v0.28.3：重随机时继续避开这些已用主题，别换了个寂寞
            "used_themes": list(c.get("used_themes") or []),
            "themes": labels_list,
            # v0.16.0：拼好的展示文本——⚠️ 工坊页跑在 sandbox iframe 里，
            # modal slot 内插值调用 .join()/.map() 会在数据更新时打断整块
            # 渲染（内容静默清空、无任何 console 警告；复现页实测），模板
            # 一律纯字段插值，join/map 留在后端
            "themes_text": " / ".join(labels_list),
        })
    items.sort(key=lambda x: (str(x.get("pack") or ""), str(x.get("name") or "")))
    skipped_text = "、".join(str(s.get("name") or s.get("char_id") or "")
                             for s in skipped)
    return ok({"items": items, "total": sum(c["need"] for c in cands),
               "skipped": skipped, "skipped_text": skipped_text,
               "quota": quota, "require_ref": require_ref, "mode": mode})


async def h_batch_reroll(plugin) -> dict:
    """预览里给**单个角色**换一组主题（dry-run，不写库、不生图）。

    body: {char_id, need, have, nonce, used_themes}。nonce 由前端递增；预览
    与 `batch/start` 都靠它派生同一个盐（`batch_fill.char_salt`），所以这里
    看到什么，实跑就是什么。
    """
    body = await _body()
    cid = str(body.get("char_id") or "").strip()
    if not cid:
        return err("缺少 char_id")
    salt = str(plugin._cfg("salt", "moe-waifu"))
    nonce = int(body.get("nonce") or 0)
    used = [str(x) for x in (body.get("used_themes") or []) if str(x).strip()]
    mode = _theme_mode(body)
    themes = batch_fill.plan_themes(
        cid, batch_fill.char_salt(salt, cid, nonce),
        int(body.get("need") or 0), have=int(body.get("have") or 0),
        date=plugin._today(), used=used,
        art_every=_batch_art_every(plugin), mode=mode)
    labels = _theme_labels()
    labels_list = [labels.get(t, t) for t in themes]
    return ok({"char_id": cid, "nonce": nonce, "mode": mode,
               "themes": labels_list, "themes_text": " / ".join(labels_list)})


async def h_batch_start(plugin) -> dict:
    """启动批量补图队列。running 时拒绝重复启动。"""
    if not plugin._store:
        return err("插件未初始化完成")
    body = await _body()
    cands, skipped, quota, require_ref = _batch_candidates(plugin, body)
    if not cands:
        return err("没有满足前提的角色：检查配额是否已满、或角色是否有可用参考图")
    salt = str(plugin._cfg("salt", "moe-waifu"))
    # v0.28.3：预览里「换一个」过的角色，启动时按同一个 nonce 派生盐
    overrides = body.get("overrides") if isinstance(body.get("overrides"), dict) else {}
    mode = _theme_mode(body)
    tasks = batch_fill.build_tasks(cands, salt, date=plugin._today(),
                                   overrides=overrides,
                                   art_every=_batch_art_every(plugin), mode=mode)
    runner = _batch_runner(plugin)
    # v0.39.1：画师模式按次勾选（弹窗复选框）——LLM 整体创作，题材作灵感
    artist = bool(body.get("artist"))
    n = runner.start(plugin, tasks, artist=artist)
    if n < 0:
        return err("批量补图正在运行中，请先停止或等待完成")
    logger.info(f"[{PLUGIN_NAME}] 批量补图启动：{len(cands)} 角色 / {n} 张"
                f"（require_ref={require_ref}, 主题模式={mode}, 跳过 {len(skipped)}"
                f"{', 画师出词' if artist else ''}）")
    return ok({"queued": n, "chars": len(cands), "skipped": len(skipped)})


async def h_batch_status(plugin) -> dict:
    """队列进度快照（工坊 2s 轮询）。"""
    return ok({"batch": _batch_runner(plugin).snapshot(),
               "quota": max(1, int(plugin._cfg("portraits_per_char", 5)))})


async def h_batch_stop(plugin) -> dict:
    """请求停止：当前张完成后不再开始下一张（在跑的单张不中断）。"""
    was_running = _batch_runner(plugin).stop()
    return ok({"stopped": True, "was_running": was_running})


def _char_fill_ctx(plugin, cid: str) -> tuple:
    """单角色补齐的公共前置（v0.32.2）：条目 / 配额差 / 已用主题。

    返回 (entry, have, quota, need, used)；need <= 0 由调用方决定如何提示。
    """
    entry = pool.find_entry(pool.load_packs(_pools_dir(plugin), logger), cid)
    if entry is None:
        return None, 0, 0, 0, []
    quota = max(1, int(plugin._cfg("portraits_per_char", 5)))
    have = int(plugin._store.count_portraits(cid) or 0)
    need = quota - have
    used = []
    try:
        rows = plugin._store.list_portraits(cid)
    except Exception:
        rows = []
    for r in rows or []:
        try:
            t = str(r["theme"] or "").strip()
        except (KeyError, IndexError, TypeError):
            t = ""
        if t:
            used.append(t)
    return entry, have, quota, need, used


# v0.54.13：单角色自定义批量（不止补齐配额）的单次上限——防手滑填 999 把队列塞爆
_CHAR_BATCH_MAX = 40


def _fill_need_with_count(body: dict, need: int) -> int:
    """「本次生成几张」口径（v0.54.13）：`body.count` 优先，缺省=配额缺口。

    详情页「批量生成立绘」是「补齐配额」的进化版：既能补齐到配额（不传 count），
    也能自定义 N 张、允许超过配额（用户口径：想多存几张好看的）。上限
    `_CHAR_BATCH_MAX`，非法值一律回落配额缺口。
    """
    try:
        want = int((body or {}).get("count") or 0)
    except (TypeError, ValueError):
        want = 0
    if want <= 0:
        return int(need)
    return min(max(1, want), _CHAR_BATCH_MAX)


def _char_fill_ref_guard(plugin, entry) -> str:
    """batch_require_ref 开启时的图生图源校验（与列表页批量同口径）。"""
    if bool(plugin._cfg("batch_require_ref", True)) \
            and not draw.has_gen_refs(entry, plugin._data_dir):
        return ("该角色没有可用图生图源（配置 batch_require_ref 开启时批量补图"
                "需要）：先在「参考图」页签上传绑定，或改用「补一张」，"
                "或在插件配置里关闭该要求")
    return ""


async def h_batch_char_preview(plugin) -> dict:
    """单角色补齐 dry-run（v0.32.2）：返回将补的张数与逐张主题序列。

    前端弹窗逐张展示（可单独换一个 / 整体重随机），确认后的序列经
    /batch/char_start 的 themes 字段原样下发——预览 = 实出。
    """
    if not plugin._store:
        return err("插件未初始化完成")
    body = await _body()
    cid = str(body.get("id") or "").strip()
    if not cid:
        return err("缺少角色 id")
    entry, have, quota, need, used = _char_fill_ctx(plugin, cid)
    if entry is None:
        return err(f"角色库里找不到「{cid}」")
    # v0.54.13：显式张数优先（可超过配额）；不传即「补齐到配额」
    need = _fill_need_with_count(body, need)
    if need <= 0:
        return ok({"queued": 0, "have": have, "quota": quota, "themes": [],
                   "need": 0,
                   "note": f"立绘已满配额（{have}/{quota}），无需补齐"})
    guard = _char_fill_ref_guard(plugin, entry)
    if guard:
        return err(guard)
    # v0.54.9：弹窗「全部重随机」也走后端（nonce 派生盐）——之前是前端在
    # 「内容 + 画风」的整个主题池里等权乱抽，26 个画风 vs 11 个内容主题，
    # 于是重随机后满屏画风，绕过了 batch_art_every。
    nonce = int(body.get("nonce") or 0)
    mode = _theme_mode(body)
    themes = batch_fill.plan_themes(
        cid, batch_fill.char_salt(str(plugin._cfg("salt", "moe-waifu")), cid, nonce),
        need, have=have, date=plugin._today(), used=used,
        art_every=_batch_art_every(plugin), mode=mode)
    labels = _theme_labels()
    return ok({
        "queued": len(themes), "have": have, "quota": quota, "need": need,
        "mode": mode, "used_themes": list(used),
        "themes": [{"index": i, "theme_id": tid,
                    "label": labels.get(tid, tid)}
                   for i, tid in enumerate(themes)],
    })


async def h_batch_char_start(plugin) -> dict:
    """单角色批量生成（v0.32.1 起预览制；v0.54.13 支持自定义张数）。

    详情页立绘页签「批量生成」= 「补齐配额」的进化版：不传 `count` 就补齐到配额，
    传了就按该张数生成（允许超过配额，上限 `_CHAR_BATCH_MAX`）。

    与列表页批量补图共用同一套机制：BatchRunner 队列（互斥运行）、
    effective_batch_entry 照常把挂了图生图源的角色纠正为 img2img 出图。
    v0.32.2：body 可带 `themes`（预览弹窗确认过的显式主题序列）——带则按
    该序列出图（校验合法 + 张数与本次张数一致），不带则回落 theme_plan 自动
    轮换。batch_require_ref 开启时同样要求可用图生图源（与列表页批量同
    口径），报错文案给出替代路径。
    """
    if not plugin._store:
        return err("插件未初始化完成")
    body = await _body()
    cid = str(body.get("id") or "").strip()
    if not cid:
        return err("缺少角色 id")
    entry, have, quota, need, used = _char_fill_ctx(plugin, cid)
    if entry is None:
        return err(f"角色库里找不到「{cid}」")
    need = _fill_need_with_count(body, need)
    if need <= 0:
        return ok({"queued": 0, "have": have, "quota": quota,
                   "note": f"立绘已满配额（{have}/{quota}），无需补齐"})
    guard = _char_fill_ref_guard(plugin, entry)
    if guard:
        return err(guard)
    themes_in = body.get("themes")
    if themes_in is not None:
        if not isinstance(themes_in, list) or len(themes_in) != need:
            return err(f"主题序列与需补张数不符（应为 {need} 张），请重新预览")
        # v0.83.0：预览里单张「换一个」可能换成固定主题，两套 id 都放行
        valid = set(batch_fill.content_theme_ids()) | set(fixed_themes.ids())
        themes = []
        for x in themes_in:
            t = str(x or "").strip()
            if t not in valid:
                return err(f"主题不合法或不允许轮换：{t or '（空）'}")
            themes.append(t)
    else:
        themes = batch_fill.plan_themes(
            cid, batch_fill.char_salt(str(plugin._cfg("salt", "moe-waifu")), cid),
            need, have=have, date=plugin._today(), used=used,
            art_every=_batch_art_every(plugin), mode=_theme_mode(body))
    tasks = batch_fill.build_char_tasks(entry, themes, have=have)
    runner = _batch_runner(plugin)
    # v0.39.1：画师模式按次勾选（补齐配额弹窗复选框）
    artist = bool(body.get("artist"))
    n = runner.start(plugin, tasks, artist=artist)
    if n < 0:
        return err("批量补图队列正在运行中（可能是列表页的批量），请等待完成或先停止")
    logger.info(f"[{PLUGIN_NAME}] 单角色补齐启动：{cid}（{have}/{quota}，补 {n} 张"
                f"{', 画师出词' if artist else ''}）")
    return ok({"queued": n, "have": have, "quota": quota})


async def h_workflows(plugin) -> dict:
    """直接读萌绘配置的工作流条目，按用户口径计算图生图能力（v0.3.6）。

    不再解析 comfyui_workflows 文本——其 [支持图生图] 标记只看手填 image_node，
    新版工作流（base_id 引用基础工作流库）节点以解析为准、配置字段不参与，
    标记必然失真（用户指出的「新版不是根据这个来的」）。
    现逻辑：绑定基础工作流 → 查 anima.workflow_store 的解析注记里有没有图节点；
    未绑定 → 名字带「图生图」；手填 image_node 亦可用。
    萌绘实例经 context.get_registered_star("astrbot_plugin_comfyui_anima").star_cls
    获取（4.29.4 实测接口），其 config/workflow_store 均为插件自身属性。
    """
    meta = None
    try:
        meta = plugin.context.get_registered_star("astrbot_plugin_comfyui_anima")
    except Exception:
        meta = None
    anima = getattr(meta, "star_cls", None) if meta is not None else None
    cfg = getattr(anima, "config", None)
    raw = cfg.get("workflows") if isinstance(cfg, dict) else None
    if not isinstance(raw, list) or not raw:
        return ok({"available": False, "workflows": [],
                   "reason": "萌绘未安装或未配置任何工作流"})
    store = getattr(anima, "workflow_store", None)
    workflows = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "").strip()
        if not name:
            continue
        base_roles = None
        base_id = str(entry.get("base_id") or "").strip()
        if base_id and store is not None:
            try:
                rec = store.get(int(base_id))
                base_roles = (rec or {}).get("roles") or {}
            except Exception:
                base_roles = None  # 查询失败按可用兜底（见 draw.workflow_img2img_capable）
        workflows.append({
            "name": name,
            "img2img": draw.workflow_img2img_capable(entry, base_roles),
            "anima": bool(entry.get("is_anima", True)),
        })
    return ok({"available": bool(workflows), "workflows": workflows, "reason": ""})


# ---------- 配置（schema 白名单 + 类型校验，星语同款） ----------

_SKIP = object()


def _schema_of(plugin) -> dict:
    try:
        path = Path(__file__).resolve().parent / "_conf_schema.json"
        import json

        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _coerce(value, meta):
    """按 schema 类型收敛；不合法返回 _SKIP（调用方记 skipped，绝不写脏配置）。"""
    t = str((meta or {}).get("type") or "string").lower()
    try:
        if t == "int":
            return int(value)
        if t == "float":
            return float(value)
        if t == "bool":
            if isinstance(value, bool):
                return value
            return str(value).strip().lower() in ("1", "true", "on", "yes")
        if value is None:  # 下拉 clearable 会给 null → 存空串（= 回落默认）
            return ""
        s = str(value)
        opts = (meta or {}).get("options")
        if isinstance(opts, list) and opts and s not in [str(o) for o in opts]:
            return _SKIP
        return s
    except Exception:
        return _SKIP


async def h_config_get(plugin) -> dict:
    schema = _schema_of(plugin)
    items = []
    for key, meta in schema.items():
        if not isinstance(meta, dict):
            continue
        default = meta.get("default")
        items.append({
            "key": key,
            "description": str(meta.get("description") or key),
            "hint": str(meta.get("hint") or ""),
            "type": str(meta.get("type") or "string"),
            "options": meta.get("options"),
            "labels": meta.get("labels"),
            "default": default,
            "value": plugin._cfg(key, default),
        })
    group_pools = str(plugin._cfg("group_pools", "") or "")
    return ok({
        "items": items, "version": _version_of(),
        # 时间显示与「已绑定群」快捷标签用：前端不该再去猜时区或让用户盲填群号
        "timezone": str(plugin._cfg("timezone", "Asia/Shanghai")),
        "bound_groups": sorted(pool.parse_group_pools(group_pools).keys()),
    })


async def h_config_set(plugin) -> dict:
    body = await _body()
    values = body.get("values")
    if not isinstance(values, dict) or not values:
        return err("缺少 values 字段（形状：{values: {配置键: 值}}）")
    schema = _schema_of(plugin)
    if not schema:
        return err("读取插件配置 schema 失败，已拒绝写入（避免写坏配置）")
    cfg = getattr(plugin, "config", None)
    if cfg is None or not callable(getattr(cfg, "save_config", None)):
        return err("插件配置不可写（self.config 缺失）")
    changed: list = []
    skipped: list = []
    for key, value in values.items():
        meta = schema.get(key)
        if meta is None:  # schema 之外的键一律忽略（防越权写入）
            skipped.append(f"{key}（未在 _conf_schema.json 中定义）")
            continue
        coerced = _coerce(value, meta)
        if coerced is _SKIP:
            skipped.append(f"{key}（类型或取值不符合 schema）")
            continue
        try:
            cfg[key] = coerced
            changed.append(key)
        except Exception:
            skipped.append(f"{key}（写入失败）")
    if changed:
        try:
            cfg.save_config()
        except Exception:
            logger.error(f"[{PLUGIN_NAME}] 配置写盘失败\n{traceback.format_exc()}")
            return err("配置写盘失败，请查看控制台日志")
    return ok({"changed": changed, "skipped": skipped})


# ---------- 工坊页签路由记忆（v0.5.12） ----------
# 页面跑在无 allow-same-origin 的 sandbox iframe 里（localStorage 一碰就抛
# SecurityError），Dashboard 刷新时又按服务端 content_path 重建 iframe src，
# 页内 hash 留不住——所以「刷新停在上次页签」只能落在服务端。

# 页签白名单：与前端 menuOpts 的 key 一致，防越权写入。
# v0.8.0：角色详情改为二级页面（不再是导航页签，旧记忆值自动回落 chars）。
# v0.9.0：原「记录 · 调试」拆成 抽签记录 / 数据统计 / 用户查询 / 调试工具 四页，
# 旧键 records 保留（老记忆值仍落在抽签记录页，不会跳回角色库）。
# v0.10.0：新增「总览」并放到第一栏，同时成为无记忆时的默认页签。
# v0.43.0：新增「素材库」页签（主题 / 模板 / 场景 / 维度词表增删改）
# v0.44.0：新增「帮助」页签（导入格式等文档；放在「配置」之前）
# v0.46.0：新增「卡片调试」页签（网页里模拟抽卡直接出卡；放在「调试工具」之后）
# v0.56.0：新增「全局图库」页签（角色替换的画布管理）
# v0.72.0：新增「衣柜」页签（角色试穿：衣服图管理 + 扩写补全 + 出图）
_UI_MENUS = ("overview", "chars", "works", "try", "records", "tasklog", "stats",
             "users", "debug", "carddbg", "bind", "presets", "global_refs",
             "wardrobe", "help", "config")


def _ui_state_path(plugin) -> Path:
    return Path(plugin._data_dir) / "ui_state.json"


async def h_ui_state_get(plugin) -> dict:
    menu = "overview"
    gr_cols = 0   # 0 = 前端按数量自适应
    try:
        data = _json_load(_ui_state_path(plugin))
        if isinstance(data, dict):
            if data.get("menu") in _UI_MENUS:
                menu = data["menu"]
            # v0.64.0：全局图库瀑布流列数偏好（2~8，0=自适应）
            try:
                v = int(data.get("gr_cols", 0) or 0)
                gr_cols = v if 2 <= v <= 8 else 0
            except (TypeError, ValueError):
                gr_cols = 0
    except FileNotFoundError:
        pass
    except Exception:
        logger.warning(f"[{PLUGIN_NAME}] ui_state 读取失败，回落默认页签\n{traceback.format_exc()}")
    return ok({"menu": menu, "gr_cols": gr_cols})


async def h_ui_state_set(plugin) -> dict:
    body = await _body()
    menu = body.get("menu")
    # v0.64.0：menu 可选（只改列数时前端不传 menu），兼容旧调用必传 menu。
    # 两种都没给才算错，避免「调列数必须带 menu」的耦合。
    if menu is None and "gr_cols" not in body:
        return err(f"menu 必须是 {' / '.join(_UI_MENUS)} 之一")
    if menu is not None and menu not in _UI_MENUS:
        return err(f"menu 必须是 {' / '.join(_UI_MENUS)} 之一")
    try:
        data = _json_load(_ui_state_path(plugin))
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}
    if menu is not None:
        data["menu"] = menu
    if "gr_cols" in body:
        try:
            cols = int(body.get("gr_cols") or 0)
        except (TypeError, ValueError):
            cols = 0
        data["gr_cols"] = cols if 2 <= cols <= 8 else 0
    try:
        _json_save(_ui_state_path(plugin), data)
    except Exception:
        logger.warning(f"[{PLUGIN_NAME}] ui_state 写盘失败\n{traceback.format_exc()}")
        return err("页签记忆写盘失败")
    out = {"menu": data.get("menu", "overview"), "gr_cols": data.get("gr_cols", 0)}
    return ok(out)


async def h_overview(plugin) -> dict:
    """总览页聚合（只读）：库存规模 / 出卡源配置 / 抽卡概况 / 今日抽签。

    v0.54.0：用户口径「总览要能看出启用中的角色还缺什么」——补全清单一律只
    数 verified（工坊里的「启用」开关）的角色，停用角色不参与统计；榜单给出
    id/name（前端 chips 点击直接进角色详情），数字口径全部以启用角色为分母。
    """
    TODAY_ROWS = 15

    def build():
        packs = pool.load_packs(_pools_dir(plugin), logger)
        entries = []
        for p in packs:
            for raw in p["entries"]:
                e = pool.normalize_entry(raw, p["pack"])
                if e:
                    entries.append(e)
        quota = max(1, int(plugin._cfg("portraits_per_char", 5) or 5))
        all_portraits = plugin._store.list_portraits_all() if plugin._store else []
        # v0.42.0：总览的「立绘」只数启用中的行——停用图不占配额、不参与抽卡，
        # 把它算进总数会让「已满配额的角色」和配额完成度看着对不上（用户口径）。
        portraits = [r for r in all_portraits if int(r.get("active") or 0) == 1]
        by_char = {}
        for row in portraits:
            by_char[row["char_id"]] = by_char.get(row["char_id"], 0) + 1

        # v0.54.0：启用（verified）角色的补全清单
        enabled = [e for e in entries if e["verified"]]
        quota_short, no_avatar, no_quote = [], [], []
        for e in enabled:
            have = by_char.get(e["id"], 0)
            if have < quota:
                quota_short.append({"id": e["id"], "name": e["name"], "have": have})
            if not str(e.get("avatar") or "").strip():
                no_avatar.append({"id": e["id"], "name": e["name"]})
            if not (e.get("quotes") or str(e.get("quote") or "").strip()):
                no_quote.append({"id": e["id"], "name": e["name"]})
        # 缺口最大的排前面（0 张的最该补），同缺口按 id 稳定排序
        quota_short.sort(key=lambda c: (c["have"], c["id"]))

        refs_bound = 0
        draw_sources = 0
        draw_sources_enabled = 0
        no_source = []
        for e in entries:
            st = e.get("strategy") or {}
            refs = st.get("refs") if isinstance(st.get("refs"), list) else []
            refs_bound += sum(1 for x in refs if str(x or "").strip())
            has_draw = bool(draw.draw_source(e, plugin._data_dir))
            if has_draw:
                draw_sources += 1
                if e["verified"]:
                    draw_sources_enabled += 1
            if str(e.get("strategy_type") or "") == "img2img" \
                    and not has_draw and not draw.explicit_ref(st, plugin._data_dir):
                no_source.append({"id": e["id"], "name": e["name"]})

        # v0.54.4（用户）：「没设置主出卡源 / 主参考图」的启用角色也要在总览列出。
        # 两者都没有 = 抽卡只能走路子（文生图或立绘库），是最该补配置的一批。
        no_assets = []
        for e in enabled:
            st = e.get("strategy") if isinstance(e.get("strategy"), dict) else {}
            if not draw.draw_source(e, plugin._data_dir) \
                    and not draw.explicit_ref(st, plugin._data_dir):
                no_assets.append({"id": e["id"], "name": e["name"]})

        today = plugin._today()
        today_recent, today_draws, total_draws, today_draw_times = [], 0, 0, 0
        if plugin._store:
            # v0.71.10：今日抽签改读 draw_events 时间线——draws 一人一天一行，
            # 换老婆原地覆盖，总览里「首抽抽到了谁」直接消失（用户口径：按
            # 时间线全部展示，不只最后一次）。事件行补 nickname（events 不存
            # 昵称，用当日 draws 的最新昵称回填）。
            # v0.71.11：卡面文件名带 nonce 后每个事件都有自己的卡文件，全部
            # 事件都给缩略；升级前的旧数据共享同一个文件名（被覆盖过），按
            # 「路径与更新的同用户事件重复则不展示」防张冠李戴。
            today_draws = plugin._store.list_records(1, 1, today, today)["total"]
            total_draws = plugin._store.list_records(1, 1)["total"]
            today_draw_times = plugin._store.count_events(today)
            today_rows = plugin._store.list_records(1, 500, today, today)["rows"]
            nick_of = {r["user_id"]: (r.get("nickname") or "")
                       for r in today_rows}
            today_recent, _ev_total = plugin._store.list_events(
                limit=TODAY_ROWS, date=today)
            newer_paths = {}  # uid -> 该用户「更新事件」已出现的卡路径集合
            for row in today_recent:
                uid = str(row.get("user_id") or "")
                row["nickname"] = nick_of.get(uid, "")
                cp = str(row.get("card_path") or "")
                fp = _safe_data_file(plugin, cp) if cp else None
                if fp is not None and cp not in newer_paths.get(uid, set()):
                    row["card_thumb"] = _thumb_cached(str(fp), 120)
                else:
                    row["card_thumb"] = ""
                if cp:
                    newer_paths.setdefault(uid, set()).add(cp)
        try:
            anima_ready = draw._get_tool_handler(plugin.context, "comfyui_draw") is not None
        except Exception:
            anima_ready = False
        return {
            "version": _version_of(), "anima_ready": anima_ready,
            "quota": quota,
            "gen_source_mode": str(plugin._cfg("gen_source_mode", "mix") or "mix"),
            "img2img_prob": _int_clamp(plugin._cfg("img2img_prob", 50), 50, 0, 100),
            "artist_draw_enabled": bool(plugin._cfg("artist_draw_enabled", False)),
            "packs": len(packs), "chars": len(entries),
            "verified": len(enabled),
            # v0.54.0：总数 / 启用 / 停用（前端只展示数字文案）
            "chars_enabled": len(enabled),
            "chars_disabled": len(entries) - len(enabled),
            "portraits": len(portraits),
            # 配额口径同步换成「启用中的角色」，否则分母混着停用角色看着对不上
            "chars_full": sum(1 for e in enabled if by_char.get(e["id"], 0) >= quota),
            "chars_with_portrait": sum(1 for e in enabled if by_char.get(e["id"], 0) > 0),
            "portraits_disabled": len(all_portraits) - len(portraits),
            "refs_bound": refs_bound, "orphans": len(_orphan_items(plugin)),
            "draw_sources": draw_sources,
            "draw_sources_enabled": draw_sources_enabled,
            "no_source": no_source[:6],
            "no_assets": no_assets,
            # v0.54.0：补全清单（点击进角色详情）
            "quota_short": quota_short, "no_avatar": no_avatar, "no_quote": no_quote,
            "today": today, "today_draws": today_draws, "total_draws": total_draws,
            "today_draw_times": today_draw_times,
            "today_recent": today_recent,
        }
    return ok(await asyncio.to_thread(build))


# ---------- 记录 / 统计 / 调试（v0.8.0） ----------

def _name_color_map(plugin) -> dict:
    """角色 id → (名称, 颜色, 卷名)，统计榜显示用。"""
    name_of: dict = {}
    for pack in pool.load_packs(_pools_dir(plugin), logger):
        for raw in pack["entries"]:
            e = pool.normalize_entry(raw, pack["pack"])
            if e:
                name_of.setdefault(e["id"], (e["name"], e["color"], pack["pack"]))
    return name_of


def _delete_card_files(plugin, paths) -> int:
    """删 data 目录内的卡图/立绘文件（越界或不存在则跳过）。返回实际处理数。

    v0.42.1：调试类删除一律走回收站。旧版这里是全仓唯一漏网的硬 unlink，
    「强制换签」删掉的卡图再也找不回来；CHANGELOG 里声称的「统一回收站」
    其实没覆盖到这条路径。
    """
    moved, _ = _trash_files(plugin, list(paths or []))
    return moved


def _trash_root(plugin) -> Path:
    return Path(plugin._data_dir) / "_trash"


def _trash_files(plugin, paths, meta: dict | None = None) -> tuple:
    """把 data 目录内的文件**移进回收站**而非直接删除，返回 (移动数, 回收站目录)。

    v0.19.5 事故教训（用户实测）：调试页「清空老婆立绘库」直接把 portraits/
    下的文件 unlink 了，误点之后角色的立绘彻底找不回来。调试类破坏性动作一律
    先搬到 `data/_trash/<时间戳>/<原相对路径>`——误点还能手动搬回原处，
    而且不会悄悄占着 portraits/（不影响库存计数与配额判定）。

    v0.27.0：可传 `meta={相对路径: 立绘行 dict}`，写入同目录 `_meta.json`。
    光有文件是救不回来的——删行后工坊不认孤儿文件，还原时得靠这份记录把
    char_id / seq / seed / prompt 一起写回去。同一秒多次删除会各自建目录
    （stamp 冲突时加 `-2`、`-3`），避免后一次覆盖前一次的 meta。
    """
    moved = 0
    if not paths:
        return moved, ""
    base = time.strftime("%Y%m%d-%H%M%S")
    stamp, n = base, 1
    while (_trash_root(plugin) / stamp).exists():
        n += 1
        stamp = f"{base}-{n}"
    trash_root = _trash_root(plugin) / stamp
    try:
        data_root = Path(plugin._data_dir).resolve()
    except Exception:
        return moved, ""
    saved: dict = {}
    for p in paths:
        fp = _safe_data_file(plugin, str(p or ""))
        if fp is None:
            continue
        try:
            rel = fp.resolve().relative_to(data_root)
        except Exception:
            rel = Path(fp.name)
        dest = trash_root / rel
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(fp), str(dest))
            moved += 1
            key = str(rel).replace("\\", "/")
            if meta and isinstance(meta.get(key), dict):
                saved[key] = meta[key]
        except Exception:
            logger.warning(f"[{PLUGIN_NAME}] 移入回收站失败：{fp}")
    if saved:
        try:
            (trash_root / "_meta.json").write_text(
                json.dumps({"files": saved}, ensure_ascii=False, indent=2),
                encoding="utf-8")
        except Exception:
            logger.warning(f"[{PLUGIN_NAME}] 回收站元数据写入失败\n"
                           f"{traceback.format_exc()}")
    return moved, (str(trash_root) if moved else "")


# 归档文件名：`<日期>_<seq三位>_<seed后五位>[_<摘要>].png`（见 draw.archive_portrait）
_PORTRAIT_NAME_RE = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2})_(?P<seq>\d{1,4})_(?P<seed>\d{1,8})"
    r"(?:_(?P<digest>[0-9a-f]{6,16}))?$")


def _safe_trash_file(plugin, stamp: str, rel: str) -> Path | None:
    """校验「回收站时间戳 + 相对路径」并返回可读文件（防路径穿越）。"""
    st = str(stamp or "").strip()
    r = str(rel or "").strip().replace("\\", "/")
    if not st or not r or "/" in st or ".." in Path(st).parts:
        return None
    if ".." in Path(r).parts:
        return None
    try:
        root = (_trash_root(plugin) / st).resolve()
        fp = (root / r).resolve()
        if root not in fp.parents:
            return None
    except Exception:
        return None
    return fp if fp.is_file() else None


def _char_of_portrait_rel(rel: str) -> str:
    """`portraits/<char_id>/xxx.png` → char_id（取不到返回空串）。"""
    parts = str(rel or "").replace("\\", "/").split("/")
    if len(parts) >= 3 and parts[0] == "portraits":
        return parts[1]
    return ""


def _trash_scan(plugin) -> list:
    """扫描回收站：按时间戳分组返回可展示清单（只读，含小缩略图）。"""
    root = _trash_root(plugin)
    if not root.is_dir():
        return []
    out = []
    for stamp_dir in sorted((d for d in root.iterdir() if d.is_dir()),
                            key=lambda d: d.name, reverse=True):
        meta: dict = {}
        try:
            mf = stamp_dir / "_meta.json"
            if mf.is_file():
                meta = (json.loads(mf.read_text(encoding="utf-8")) or {}).get("files") or {}
                if not isinstance(meta, dict):
                    meta = {}
        except Exception:
            meta = {}
        files = []
        for fp in sorted(stamp_dir.rglob("*")):
            if not fp.is_file() or fp.name == "_meta.json":
                continue
            if fp.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
                continue
            try:
                rel = str(fp.relative_to(stamp_dir)).replace("\\", "/")
                size = int(fp.stat().st_size)
            except Exception:
                continue
            row = meta.get(rel) if isinstance(meta.get(rel), dict) else {}
            files.append({
                "rel": rel,
                # v0.28.0：可直接给 openViewer 用的相对 data 路径（看大图）
                "path": f"_trash/{stamp_dir.name}/{rel}",
                "name": fp.name,
                "size": size,
                "thumb": _thumb_data_url(str(fp), 120),
                "kind": rel.split("/")[0] if "/" in rel else "其它",
                "meta_ok": bool(row),
                "char_id": str(row.get("char_id") or _char_of_portrait_rel(rel)),
            })
            if len(files) >= 200:
                break
        if files:
            out.append({"stamp": stamp_dir.name,
                        "count": len(files),
                        "size": sum(f["size"] for f in files),
                        "files": files})
    return out


async def h_trash_list(plugin) -> dict:
    """回收站清单（只读）：按时间戳分组，附缩略图与是否带还原元数据。"""
    groups = _trash_scan(plugin)
    return ok({"groups": groups,
               "total_files": sum(g["count"] for g in groups),
               "total_size": sum(g["size"] for g in groups)})


async def h_trash_restore(plugin) -> dict:
    """还原回收站条目：搬回原位置，能重建的立绘行一并写回。

    body: {items: [{stamp, rel}, ...]}。优先级：`_meta.json` 里的行数据 >
    从归档文件名解析（`<日期>_<seq>_<seed后五位>`）。目标已存在一律不覆盖。
    """
    body = await _body()
    items = body.get("items")
    if not isinstance(items, list) or not items:
        return err("缺少 items（要还原的回收站条目）")
    if not plugin._store:
        return err("插件未初始化完成")
    data_root = Path(plugin._data_dir)
    restored, rebuilt, skipped = [], [], []
    for it in items[:200]:
        if not isinstance(it, dict):
            continue
        stamp = str(it.get("stamp") or "").strip()
        rel = str(it.get("rel") or "").strip().replace("\\", "/")
        src = _safe_trash_file(plugin, stamp, rel)
        if src is None:
            skipped.append({"rel": rel, "reason": "文件不存在或路径非法"})
            continue
        dest = (data_root / rel)
        try:
            dest.resolve().relative_to(data_root.resolve())
        except Exception:
            skipped.append({"rel": rel, "reason": "目标路径非法"})
            continue
        if dest.exists():
            skipped.append({"rel": rel, "reason": "目标位置已有同名文件"})
            continue
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dest))
        except Exception as exc:
            skipped.append({"rel": rel, "reason": f"搬回失败：{exc}"})
            continue
        restored.append(rel)
        # 只给立绘重建行（参考图 / 卡片不需要 portraits 行）
        if not rel.startswith("portraits/") or plugin._store.portrait_by_file(rel):
            continue
        row: dict = {}
        try:
            mf = _trash_root(plugin) / stamp / "_meta.json"
            if mf.is_file():
                raw = (json.loads(mf.read_text(encoding="utf-8")) or {}).get("files") or {}
                if isinstance(raw.get(rel), dict):
                    row = raw[rel]
        except Exception:
            row = {}
        cid = str(row.get("char_id") or _char_of_portrait_rel(rel))
        if not cid:
            continue
        m = _PORTRAIT_NAME_RE.match(Path(rel).stem)
        date = str(row.get("date") or (m.group("date") if m else ""))
        seq = int(row.get("seq") if row.get("seq") is not None
                  else (m.group("seq") if m else 0) or 0)
        seed = int(row.get("seed") if row.get("seed") is not None
                   else (m.group("seed") if m else 0) or 0)
        plugin._store.add_portrait(
            cid, rel, seed, date, seq, str(row.get("strategy") or "base"),
            prompt=row.get("prompt") or "", theme=str(row.get("theme") or ""),
            dims=str(row.get("dims") or ""),
            width=int(row.get("width") or 0), height=int(row.get("height") or 0))
        if row and int(row.get("active", 1) or 0) == 0:
            plugin._store.set_portrait_active(rel, False)
        rebuilt.append(rel)
    return ok({"restored": len(restored), "rebuilt": len(rebuilt),
               "skipped": skipped[:20], "skipped_count": len(skipped)})


async def h_trash_purge(plugin) -> dict:
    """清空回收站（需 confirm）。body.stamps 非空 = 只清这几组，空 = 全清。"""
    body = await _body()
    if not body.get("confirm"):
        return err("缺少 confirm=true（清空回收站不可逆）")
    root = _trash_root(plugin)
    if not root.is_dir():
        return ok({"dirs": 0, "files": 0})
    wanted = [str(s).strip() for s in (body.get("stamps") or [])
              if str(s).strip() and "/" not in str(s) and ".." not in str(s)]
    # v0.42.1：旧版「stamps 为空 = 全清」，前端漏传 / 误构造请求就能把整个
    # 回收站（所有可恢复的立绘）一次 rmtree 掉。全清必须显式带 purge_all。
    if not wanted and not bool(body.get("purge_all")):
        return err("清空全部回收站需显式带 purge_all=true（防止漏传 stamps 误全清）")
    dirs = files = 0
    for d in sorted(root.iterdir()):
        if not d.is_dir():
            continue
        if wanted and d.name not in wanted:
            continue
        try:
            files += sum(1 for f in d.rglob("*") if f.is_file())
            shutil.rmtree(d)
            dirs += 1
        except Exception:
            logger.warning(f"[{PLUGIN_NAME}] 清除回收站目录失败：{d}")
    return ok({"dirs": dirs, "files": files})


async def h_records_draws(plugin) -> dict:
    """抽取记录分页（draws 表，updated_at 倒序）。可按 user_id / date 过滤。"""
    if not plugin._store:
        return err("插件未初始化完成")
    body = await _body()
    uid = str(body.get("user_id") or _q("user_id", "") or "").strip()
    date = str(body.get("date") or _q("date", "") or "").strip()
    try:
        limit = max(1, min(500, int(body.get("limit") or _q("limit", 100) or 100)))
        offset = max(0, int(body.get("offset") or _q("offset", 0) or 0))
    except (TypeError, ValueError):
        limit, offset = 100, 0
    rows, total = plugin._store.list_draws(limit, offset, uid, date)
    return ok({"items": rows, "total": total, "limit": limit, "offset": offset})


async def h_records_jobs(plugin) -> dict:
    """任务记录分页（draw_jobs 表）。可按 char_id / status / mode / kind / user_id 过滤。"""
    if not plugin._store:
        return err("插件未初始化完成")
    body = await _body()
    cid = str(body.get("char_id") or _q("char_id", "") or "").strip()
    status = str(body.get("status") or _q("status", "") or "").strip()
    mode = str(body.get("mode") or _q("mode", "") or "").strip()
    # v0.87.3：任务记录页按任务类型 / 提交来源过滤
    kind = str(body.get("kind") or _q("kind", "") or "").strip()
    uid = str(body.get("user_id") or _q("user_id", "") or "").strip()
    try:
        limit = max(1, min(500, int(body.get("limit") or _q("limit", 100) or 100)))
        offset = max(0, int(body.get("offset") or _q("offset", 0) or 0))
    except (TypeError, ValueError):
        limit, offset = 100, 0
    rows, total = plugin._store.list_jobs(limit, offset, cid, status, mode, uid, kind)
    return ok({"items": rows, "total": total, "limit": limit, "offset": offset})


async def h_records_stats(plugin) -> dict:
    """总览统计：抽取侧 + 生成侧汇总 + 用户榜 / 角色热度榜。"""
    if not plugin._store:
        return err("插件未初始化完成")
    today = plugin._today()
    name_of = _name_color_map(plugin)

    def with_name(rows):
        out = []
        for r in rows:
            r = dict(r)
            meta = name_of.get(str(r.get("char_id") or ""))
            r["char_name"] = meta[0] if meta else (str(r.get("char_id") or ""))
            r["color"] = meta[1] if meta else "#8A8A9A"
            out.append(r)
        return out

    return ok({
        "today": today,
        "draw": plugin._store.draw_stats(today),
        "job": plugin._store.job_stats(today),
        "top_users": plugin._store.top_users(10),
        "top_chars": with_name(plugin._store.top_chars(10)),
    })


async def h_debug_clear_draws(plugin) -> dict:
    """清抽取签：可按 user_id / date 过滤（都空 = 全部），连带删除卡图文件。"""
    if not plugin._store:
        return err("插件未初始化完成")
    body = await _body()
    uid = str(body.get("user_id") or "").strip()
    date = str(body.get("date") or "").strip()
    if not uid and not date:
        return err("清空全部签属于高危操作：请明确指定 user_id 或 date")
    rows = plugin._store.clear_draws(uid, date)
    # v0.19.5：卡图也进回收站（误清还能手动找回），不再 unlink
    trashed, trash_dir = _trash_files(plugin, [r.get("card_path") for r in rows])
    users_reset = len({r.get("user_id") for r in rows if r.get("user_id")})
    plugin._store.debug_log("reset", uid or date,
                            f"清抽取签 {len(rows)} 条（{date or '全部日期'}），"
                            f"扣减计数并重派 {users_reset} 位用户种子")
    return ok({"cleared": len(rows), "cards_deleted": trashed,
               "cards_trashed": trashed, "trash_dir": trash_dir,
               "users_reset": users_reset})


async def h_debug_force_reroll(plugin) -> dict:
    """强制换签（调试版换老婆）：nonce+1 按新种子重派角色、清卡图。

    直接改库，不受 reroll_daily_limit 限制。v0.9.4 起除了 nonce+1 还会
    真正重算 char_id（旧实现只加 nonce 不换人——/今日老婆 对已有签只重渲染
    旧角色卡，导致"强制换签抽出来还是同一个人"）；候选为空时保留旧角色
    只加 nonce。角色候选集沿用该签当时的 group_id（群绑定口径一致）。
    """
    if not plugin._store:
        return err("插件未初始化完成")
    body = await _body()
    uid = str(body.get("user_id") or "").strip()
    if not uid:
        return err("缺少 user_id")
    date = str(body.get("date") or plugin._today()).strip()
    old = plugin._store.get_draw(uid, date)
    row = plugin._store.force_reroll(uid, date)
    if row is None:
        return err(f"{uid} 在 {date} 没有抽取记录")
    nonce = int(row.get("nonce") or 0)
    seed = pool.derive_seed(date, uid, str(plugin._cfg("salt", "moe-waifu")), nonce,
                            plugin._store.get_epoch(uid))
    candidates = pool.candidates_for(
        plugin._load_packs(), str(row.get("group_id") or ""),
        str(plugin._cfg("group_pools", "") or ""),
        bool(plugin._cfg("allow_unverified", False)),
        disabled_tags=_disabled_tags_of(plugin),
    )
    reassigned = ""
    if candidates:
        entry = pool.pick_character(seed, candidates)
        if entry["id"] != row.get("char_id"):
            plugin._store.update_draw_char(
                uid, date, entry["id"],
                char_name=str(entry.get("name") or ""),
                series=str(entry.get("series") or ""),
                seed_hex=seed.hex(),
            )
            reassigned = pool.entry_label(entry)
    row = plugin._store.get_draw(uid, date) or row
    deleted = _delete_card_files(plugin, [(old or {}).get("card_path")])
    detail = f"{date} 强制换签 → nonce={nonce}"
    if reassigned:
        detail += f"，重派 {reassigned}"
    plugin._store.debug_log("reset", uid, detail)
    return ok({"row": row, "reassigned": reassigned, "cards_deleted": deleted})


async def h_debug_reset_char_day(plugin) -> dict:
    """重试某角色当日生成：**只**清与该签关联的那一张当日立绘、清卡路径。

    v0.42.0：底层 `store.reset_char_day` 已收敛成「最多删一行」——批量补图会让
    同一角色当天有十几张立绘，旧版按 `date` 批量删会把整面墙清空。本端点
    只服务于「重试今日老婆立绘」，与「重置今日记录」（纯删签）彻底解耦。
    """
    if not plugin._store:
        return err("插件未初始化完成")
    body = await _body()
    cid = str(body.get("char_id") or "").strip()
    if not cid:
        return err("缺少 char_id")
    date = str(body.get("date") or plugin._today()).strip()
    res = plugin._store.reset_char_day(cid, date)
    # v0.42.1：带上整行 meta，还原时 prompt/seq/停用态不丢
    trashed, trash_dir = _trash_files(
        plugin, res["removed_files"], meta=res.get("removed_rows"))
    plugin._store.debug_log("reset", cid,
                            f"{date} 重试当日生成，移入回收站 {trashed} 张")
    return ok({"char_id": cid, "date": date, "cleared_draws": res["cleared_draws"],
               "files_deleted": trashed, "files_trashed": trashed,
               "trash_dir": trash_dir})


async def h_debug_clear_portraits(plugin) -> dict:
    """清空某角色全部立绘库存（行 + 文件移入回收站），下次抽取从 0 重新生成。

    ⚠️ 作用对象是**角色**，不是某个 QQ 用户的抽签记录：
    清掉的是「角色详情」里那面立绘墙（所有用户共用），与 draws/draw_events 无关。
    v0.19.5 事故：用户点调试页的「清空老婆立绘库」以为是清某个用户的抽取记录，
    结果角色立绘全没了（当时是直接 unlink，无法恢复）。两道修正：
      ① 必须显式带 confirm=true 才执行（防误点/误调）；
      ② 文件 `shutil.move` 进 data/_trash/<时间戳>/，误点还能手动搬回。
    """
    if not plugin._store:
        return err("插件未初始化完成")
    body = await _body()
    cid = str(body.get("char_id") or "").strip()
    if not cid:
        return err("缺少 char_id")
    if not bool(body.get("confirm")):
        return err("该操作清空的是「角色」的立绘库（不是某个用户的抽签记录），"
                   "请带 confirm=true 再次提交")
    # v0.42.1：删行前先抓完整行，批量清空也能逐张还原（含停用态与提示词）。
    # 旧版只把文件搬进回收站，_meta.json 为空，还原全靠文件名解析 → 数据半残。
    rows = plugin._store.char_portrait_rows(cid)
    meta = {str(r["file"]).replace("\\", "/"): dict(r) for r in rows}
    files = plugin._store.clear_char_portraits(cid)
    trashed, trash_dir = _trash_files(plugin, files, meta=meta)
    plugin._store.debug_log(
        "reset", cid,
        f"清空立绘库 {len(files)} 张（回收站：{trash_dir or '—'}）")
    logger.warning(f"[{PLUGIN_NAME}] 清空角色立绘库 {cid}：{len(files)} 张，"
                   f"已移入 {trash_dir or '（无文件）'}")
    return ok({"char_id": cid, "cleared": len(files), "files_deleted": trashed,
               "files_trashed": trashed, "trash_dir": trash_dir})


# ---------- 抽签记录 / 统计 / 用户查询 / 调试（v0.9.0） ----------
# 参照萌萌星语的分层：handler 只夹参数 + asyncio.to_thread，业务全在同步
# _xxx_core 里——不启 quart 也能直接喂 SimpleNamespace 桩跑真 SQL。

def _int_clamp(value, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(value)))
    except (TypeError, ValueError):
        return default


def _range_of(plugin, days=30, date_from="", date_to="") -> tuple[str, str]:
    """按插件时区算「含今天」的区间；显式传日期时以传参为准。"""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    try:
        tz = ZoneInfo(str(plugin._cfg("timezone", "Asia/Shanghai")))
        end = datetime.now(tz).date()
    except Exception:
        end = datetime.now().date()
    start = end - timedelta(days=max(1, min(180, int(days))) - 1)
    return (str(date_from or start.isoformat()), str(date_to or end.isoformat()))


def _enrich_char_rows(rows, name_of: dict, id_key: str = "char_id") -> None:
    """角色名快照为空（老库 / 角色已删）时用当前角色库回填，颜色也一并补上。

    只改返回值、不写库：历史记录读得懂，但不会把已删角色「复活」进库。
    """
    for r in rows:
        meta = name_of.get(str(r.get(id_key) or ""))
        if not r.get("char_name"):
            r["char_name"] = meta[0] if meta else str(r.get(id_key) or "")
        r["char_color"] = meta[1] if meta else "#8A8A9A"
        r["pack"] = meta[2] if meta else ""


def _mask_salt(salt: str) -> str:
    s = str(salt or "")
    return s if len(s) <= 2 else f"{s[:2]}***{s[-1:]}"


# ---- core ----

def _records_core(plugin, p: dict) -> dict:
    data = plugin._store.list_records(
        page=_int_clamp(p.get("page"), 1, 1, 100000),
        size=_int_clamp(p.get("size"), 20, 1, 100),
        date_from=str(p.get("date_from") or ""), date_to=str(p.get("date_to") or ""),
        q=str(p.get("q") or ""), char_id=str(p.get("char_id") or ""),
        group_id=str(p.get("group_id") or ""), platform=str(p.get("platform") or ""),
        rerolled=str(p.get("rerolled") or ""),
    )
    name_of = _name_color_map(plugin)
    _enrich_char_rows(data["rows"], name_of)
    # v0.54.4：换过老婆的行补上「首抽」——draws 被覆盖了，首抽只能从流水里取
    for row in data["rows"]:
        if int(row.get("nonce") or 0) <= 0:
            continue
        try:
            first = plugin._store.first_event(row["user_id"], row["date"])
        except Exception:
            first = None
        if not first:
            continue
        row["first_char_id"] = str(first.get("char_id") or "")
        row["first_char_name"] = str(first.get("char_name") or "")
        row["first_created_at"] = str(first.get("created_at") or "")
    return data


def _record_detail_core(plugin, uid: str, date: str) -> dict | None:
    detail = plugin._store.record_detail(uid, date)
    if detail is None:
        return None
    name_of = _name_color_map(plugin)
    _enrich_char_rows([detail["draw"]], name_of)
    _enrich_char_rows(detail["events"], name_of)
    _enrich_char_rows(detail["jobs"], name_of)
    # v0.71.11：流水事件附卡面缩略——卡面文件带 nonce 后每次换签的卡都保留
    # 在 cards/ 里，详情页能逐条回看。升级前共享一个文件名（被覆盖过）：
    # 「路径与更新的事件重复则不展示」防张冠李戴（events 按 id ASC，倒序收集）。
    newer_paths = set()
    for ev in reversed(detail["events"]):
        cp = str(ev.get("card_path") or "")
        fp = _safe_data_file(plugin, cp) if cp else None
        if fp is not None and cp not in newer_paths:
            ev["card_thumb"] = _thumb_cached(str(fp), 120)
        else:
            ev["card_thumb"] = ""
        if cp:
            newer_paths.add(cp)
    return detail


def _stats_core(plugin, days=30, date_from="", date_to="") -> dict:
    lo, hi = _range_of(plugin, days, date_from, date_to)
    data = plugin._store.stats_range(
        lo, hi, tz_name=str(plugin._cfg("timezone", "Asia/Shanghai")))
    _enrich_char_rows(data["chars"], _name_color_map(plugin))
    data["today"] = plugin._today()
    return data


def _users_core(plugin, page, size, q, order) -> dict:
    data = plugin._store.list_users(
        _int_clamp(page, 1, 1, 100000), _int_clamp(size, 24, 1, 100),
        str(q or ""), str(order or "last"), plugin._today())
    return data


def _user_core(plugin, uid: str, months=3) -> dict:
    prof = plugin._store.user_profile(uid, plugin._today(),
                                      _int_clamp(months, 3, 1, 12))
    if prof is None:
        return {"found": False, "user_id": uid}
    prof["found"] = True
    name_of = _name_color_map(plugin)
    _enrich_char_rows(prof["history"], name_of)
    _enrich_char_rows(prof["events"], name_of)
    _enrich_char_rows(prof["jobs"], name_of)
    _enrich_char_rows(prof["calendar"], name_of)
    _enrich_char_rows(prof["top_chars"], name_of)
    if prof.get("today"):
        _enrich_char_rows([prof["today"]], name_of)
    return prof


def _debug_state_core(plugin, uid: str) -> dict:
    s = plugin._store
    today = plugin._today()
    row = s.get_draw(uid, today) if uid else None
    card_exists = False
    if row and row.get("card_path"):
        try:
            card_exists = Path(str(row["card_path"])).is_file()
        except Exception:
            pass
    events, events_total = s.list_events(10, 0, uid) if uid else ([], 0)
    jobs, jobs_total = s.list_jobs(10, 0, user_id=uid) if uid else ([], 0)
    name_of = _name_color_map(plugin)
    if row:
        _enrich_char_rows([row], name_of)
    _enrich_char_rows(events, name_of)
    _enrich_char_rows(jobs, name_of)
    packs = pool.load_packs(_pools_dir(plugin), logger)
    group_pools = str(plugin._cfg("group_pools", "") or "")
    allow_unverified = bool(plugin._cfg("allow_unverified", False))
    candidates = pool.candidates_for(packs, "", group_pools, allow_unverified,
                                _disabled_tags_of(plugin))
    portraits = s.count_portraits(row["char_id"]) if row else 0
    return {
        "user_id": uid, "today": today,
        "draw": row, "card_exists": card_exists,
        "portraits_of_current": portraits,
        "nonce": int(row["nonce"]) if row else 0,
        "reroll_limit": int(plugin._cfg("reroll_daily_limit", 1)),
        "events": events, "events_total": events_total,
        "jobs": jobs, "jobs_total": jobs_total,
        "pool": {"packs": len(packs), "candidates": len(candidates),
                 "verified": sum(1 for p in packs for e in p["entries"] if e.get("verified"))},
        "config": {
            "timezone": str(plugin._cfg("timezone", "Asia/Shanghai")),
            "salt": _mask_salt(str(plugin._cfg("salt", "moe-waifu"))),
            "reroll_daily_limit": int(plugin._cfg("reroll_daily_limit", 1)),
            "portraits_per_char": int(plugin._cfg("portraits_per_char", 5)),
            "allow_unverified": allow_unverified,
            "group_pools": group_pools,
            "draw_workflow": str(plugin._cfg("draw_workflow", "") or ""),
            "draw_timeout": int(plugin._cfg("draw_timeout", 120)),
        },
    }


def _draw_history_rows(plugin, uid: str, date: str = "", nonce: int = 0) -> list:
    """抽签流水（旧→新），排除当前这一签；读不到就按「没有历史」处理。

    抽卡（加权避开最近抽到的角色）与立绘轮回都吃这一份；模拟抽签也必须用同一份，
    否则「预览会抽到谁」和真机结果不一致。
    """
    try:
        rows = plugin._store.draw_history(uid)
    except Exception:
        logger.warning(f"[{PLUGIN_NAME}] 读取抽签流水失败（按无历史处理）\n"
                       f"{traceback.format_exc()}")
        return []
    if not date:
        return rows
    out = []
    for r in rows:
        if str(r.get("date") or "") == date and int(r.get("nonce") or 0) >= int(nonce):
            continue
        out.append(r)
    return out


def _recency_strength(plugin) -> float:
    """`draw_recency` 配置（百分比）→ 0.0~2.0 的惩罚强度（0 = 关闭）。"""
    try:
        pct = float(plugin._cfg("draw_recency", 100) or 0)
    except (TypeError, ValueError):
        pct = 0.0
    return max(0.0, min(2.0, pct / 100.0))


def _used_portrait_files(plugin, uid: str, char_id: str, date: str = "",
                         nonce: int = 0) -> list:
    """该用户在这个角色上已经抽到过的立绘文件（旧→新）。"""
    return [str(r.get("portrait_file") or "")
            for r in _draw_history_rows(plugin, uid, date, nonce)
            if str(r.get("char_id") or "") == char_id and r.get("portrait_file")]


def _debug_simulate_core(plugin, uid: str, date: str, nonce: int,
                         salt: str, group_id: str) -> dict:
    """只读模拟抽签（dry-run）：不写库、不生图、不发消息。

    复用真实链路的纯函数 derive_seed / candidates_for / decision_of / pool_index，
    所以预览结果和 `/今日老婆` 完全一致；改 nonce 就能看清「换老婆」会换到谁。
    """
    packs = pool.load_packs(_pools_dir(plugin), logger)
    group_pools = str(plugin._cfg("group_pools", "") or "")
    allow_unverified = bool(plugin._cfg("allow_unverified", False))
    candidates = pool.candidates_for(packs, group_id, group_pools, allow_unverified,
                                _disabled_tags_of(plugin))
    # v0.68.1：与真机同口径——pool 模式先剔除库空角色（自动换到有图的）
    if hasattr(plugin, "_drawable_candidates"):
        candidates = plugin._drawable_candidates(candidates)
    # 把「该群绑定作品 ∩ verified」这条规则的实际生效范围一并返回，
    # 前端才说得清为什么候选是 N 位（群号留空时 = 全部启用卷）。
    bound = pool.parse_group_pools(group_pools)
    want = pool.series_for_group(bound, group_id)  # 作品集合或 None
    scope = {
        "group_series": list(want) if want is not None else None,  # None = 未绑定（含私聊）→ 全部启用卷
        "enabled_packs": [p["pack"] for p in packs
                          if p["enabled"] and (want is None or any(
                              (e.get("series") or "") in want for e in p.get("entries", [])))],
        "allow_unverified": allow_unverified,
    }
    if not candidates:
        return {"ok": False, "readonly": True,
                "reason": "候选角色为空：请检查启用卷、群绑定与 verified 标记",
                "candidates": 0, "scope": scope,
                "note": "只读预览不会写库；把角色卷启用或标为 verified 后再试"}
    seed = pool.derive_seed(date, uid, salt, nonce,
                            plugin._store.get_epoch(uid) if plugin._store else 0)
    # v0.48.0：与真机同口径——等概率基线 + 近期重复降权（draw_recency）
    strength = _recency_strength(plugin)
    weights = None
    if strength > 0:
        hist = [(r.get("date"), r.get("char_id"))
                for r in _draw_history_rows(plugin, uid, date, nonce)]
        weights = pool.recency_weights(candidates, hist, date, strength)
    entry = pool.pick_character_weighted(seed, candidates, weights)
    index = candidates.index(entry) if entry in candidates else 0
    s = plugin._store
    today_row = s.portrait_by_date(entry["id"], date)
    pool_size = s.count_portraits(entry["id"])
    quota = max(1, int(plugin._cfg("portraits_per_char", 5)))
    gen_mode = str(plugin._cfg("gen_source_mode", "mix") or "mix")
    # v0.19.3：mode 参与决策（img2img 不受满配额短路），模拟与真实出卡同口径
    decision = draw.decision_of(entry["id"], date, today_row, pool_size, quota, gen_mode)
    try:
        i2i_prob = int(plugin._cfg("img2img_prob", 50))
    except (TypeError, ValueError):
        i2i_prob = 50
    has_src = draw.has_draw_source(entry, plugin._data_dir)
    roll = pool.sub_int(seed, "genmode", 100)
    if decision == "generate":
        # 与真实出卡同口径：只认显式指定的出卡图生图源（v0.10.0）
        decision = draw.plan_source(gen_mode, pool_size, quota, has_src, roll, i2i_prob)
    # v0.19.4：模拟也给出「为什么这么出图」，与落库的 decision_note 同一句
    decision_note = draw.explain_decision(gen_mode, decision, pool_size, quota,
                                          has_src, i2i_prob, roll,
                                          today_portrait=bool(today_row))
    pick = None
    # v0.48.0：与真机同口径——有「这人没抽到过」的库存图时优先取库存
    prefer_note = ""
    pool_rows = s.list_portraits(entry["id"]) or []
    pool_files = [str(r["file"]) for r in pool_rows]
    used = _used_portrait_files(plugin, uid, entry["id"], date, nonce)
    unused = [f for f in pool_files if f not in set(used)]
    if (decision == "generate"
            and bool(plugin._cfg("prefer_unused_portrait", True)) and unused):
        decision = "from_pool"
        prefer_note = f"；优先用没抽到过的库存立绘（还剩 {len(unused)} 张没抽到过）"
    if decision == "skip":
        pick = None  # pool 模式库空：真机会自动换一位有立绘的角色，此处无图可预览
    elif decision == "from_pool":
        rel, used_n, new_round = pool.portrait_cycle_pick(pool_files, used, seed)
        pidx = pool_files.index(rel) if rel in pool_files else None
        pick = {"file": rel, "index": pidx, "used": used_n, "new_round": new_round}
    if prefer_note:
        decision_note += prefer_note
    current = s.get_draw(uid, date)
    return {
        "ok": True, "readonly": True,
        "user_id": uid, "date": date, "nonce": int(nonce),
        "group_id": group_id, "seed_hex": seed.hex(),
        "candidates": len(candidates), "index": index, "scope": scope,
        "char": {
            "char_id": entry["id"], "char_name": entry["name"],
            "series": entry.get("series") or "", "pack": entry.get("pack") or "",
            "category": entry.get("category") or "", "tier": entry.get("tier") or "",
            "color": entry.get("color") or "#E8B4C8",
            "strategy_type": entry.get("strategy_type") or "base",
            "verified": bool(entry.get("verified")),
        },
        "decision": decision, "decision_note": decision_note,
        "portrait_pool_size": pool_size, "quota": quota,
        "gen_mode": gen_mode, "i2i_prob": i2i_prob,
        "portrait_pick": pick,
        "current": ({"char_id": current["char_id"],
                     "char_name": current.get("char_name") or current["char_id"],
                     "nonce": int(current["nonce"])} if current else None),
        "matches_current": bool(current and current["char_id"] == entry["id"]),
        "note": "只读预览：不写库、不生图、不发消息，也不消耗换老婆次数",
    }


# ---- handlers ----

_RECORD_KEYS = ("page", "size", "date_from", "date_to", "q", "char_id",
                "group_id", "platform", "rerolled")


def _params(body: dict, keys) -> dict:
    return {k: (body.get(k) if body.get(k) not in (None, "") else _q(k, "")) for k in keys}


async def h_records(plugin) -> dict:
    if not plugin._store:
        return err("插件未初始化完成")
    body = await _body()
    return ok(await asyncio.to_thread(_records_core, plugin, _params(body, _RECORD_KEYS)))


async def h_record_detail(plugin) -> dict:
    if not plugin._store:
        return err("插件未初始化完成")
    body = await _body()
    uid = str(body.get("user_id") or _q("user_id", "") or "").strip()
    date = str(body.get("date") or _q("date", "") or "").strip()
    if not uid or not date:
        return err("缺少 user_id 或 date")
    data = await asyncio.to_thread(_record_detail_core, plugin, uid, date)
    if data is None:
        return err(f"{uid} 在 {date} 没有抽取记录")
    return ok(data)


async def h_record_events(plugin) -> dict:
    if not plugin._store:
        return err("插件未初始化完成")
    body = await _body()
    uid = str(body.get("user_id") or _q("user_id", "") or "").strip()
    date = str(body.get("date") or _q("date", "") or "").strip()
    kind = str(body.get("kind") or _q("kind", "") or "").strip()
    limit = _int_clamp(body.get("limit") or _q("limit", 50), 50, 1, 200)
    offset = _int_clamp(body.get("offset") or _q("offset", 0), 0, 0, 100000)
    rows, total = await asyncio.to_thread(
        plugin._store.list_events, limit, offset, uid, date, kind)
    _enrich_char_rows(rows, _name_color_map(plugin))
    return ok({"total": total, "rows": rows})


async def h_stats(plugin) -> dict:
    if not plugin._store:
        return err("插件未初始化完成")
    body = await _body()
    days = _int_clamp(body.get("days") or _q("days", 30), 30, 1, 180)
    lo = str(body.get("date_from") or _q("date_from", "") or "")
    hi = str(body.get("date_to") or _q("date_to", "") or "")
    return ok(await asyncio.to_thread(_stats_core, plugin, days, lo, hi))


async def h_users(plugin) -> dict:
    if not plugin._store:
        return err("插件未初始化完成")
    body = await _body()
    return ok(await asyncio.to_thread(
        _users_core, plugin,
        body.get("page") or _q("page", 1), body.get("size") or _q("size", 24),
        body.get("q") or _q("q", ""), body.get("order") or _q("order", "last")))


async def h_user(plugin) -> dict:
    if not plugin._store:
        return err("插件未初始化完成")
    body = await _body()
    uid = str(body.get("uid") or body.get("user_id") or _q("uid", "") or "").strip()
    if not uid:
        return err("缺少 uid")
    await asyncio.to_thread(plugin._store.debug_log, "query", uid, "用户查询")
    return ok(await asyncio.to_thread(
        _user_core, plugin, uid, body.get("months") or _q("months", 3)))


# ---------- 用户头像（v0.13.2） ----------
# 前端在记录表 / 用户卡 / 总览批量展示头像，逐个直连 QQ 图床既慢又不稳，
# 统一走本代理拉小图转 data URL；进程内缓存 + TTL，失败返回 err（前端静默回落色块）。
#
# v0.54.3：`q4.qlogo.cn/headimg_dl?qq=` 这个老端点现在直接回 400（实测 2026-11-15），
# 头像因此一张都取不到。现改用 `q.qlogo.cn/headimg_dl?dst_uin=`（主）+ 
# `q1.qlogo.cn/g?b=qq&nk=`（备），两条都实测 200 image/jpeg。
_AVATAR_TTL = 6 * 3600
_AVATAR_CACHE_MAX = 500
_avatar_cache: dict[str, tuple[float, str]] = {}
_AVATAR_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 " \
             "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"


async def _http_image_data_url(urls) -> str | None:
    """按顺序试一组图床 URL，返回第一个能拿到的 data URL（全失败返回 None）。"""
    if isinstance(urls, str):
        urls = [urls]
    try:
        import aiohttp  # AstrBot 运行期依赖；缺席时返回 None 走降级
    except Exception:
        return None
    headers = {"User-Agent": _AVATAR_UA, "Referer": "https://qzone.qq.com/"}
    timeout = aiohttp.ClientTimeout(total=6)
    try:
        async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
            for url in urls:
                try:
                    async with session.get(url) as resp:
                        if resp.status != 200:
                            continue
                        raw = await resp.read()
                except Exception:
                    continue
                if raw:
                    ctype = "png" if raw[:4] == b"\x89PNG" else "jpeg"
                    return f"data:image/{ctype};base64," + base64.b64encode(raw).decode("ascii")
    except Exception:
        return None
    return None


async def _fetch_avatar_data_url(uid: str) -> str | None:
    return await _http_image_data_url([
        f"https://q.qlogo.cn/headimg_dl?dst_uin={uid}&spec=100",
        f"https://q1.qlogo.cn/g?b=qq&nk={uid}&s=100",
    ])


# v0.54.0：群头像缓存（与用户头像同一套 TTL / 上限，键是群号）
_group_avatar_cache: dict[str, tuple[float, str]] = {}


async def _fetch_group_avatar_data_url(gid: str) -> str | None:
    """QQ 群头像 → data URL。群号非法或网络失败返回 None（前端回落色块）。"""
    return await _http_image_data_url(
        f"https://p.qlogo.cn/gh/{gid}/{gid}/100")


async def h_user_avatar(plugin) -> dict:
    body = await _body()
    uid = str(body.get("uid") or _q("uid", "") or "").strip()
    if not uid or not uid.isdigit():
        return err("缺少合法 uid")
    now = time.time()
    hit = _avatar_cache.get(uid)
    if hit and now - hit[0] < _AVATAR_TTL:
        return ok({"data_url": hit[1], "cached": True})
    data_url = await _fetch_avatar_data_url(uid)
    if not data_url:
        return err("头像获取失败")
    if len(_avatar_cache) >= _AVATAR_CACHE_MAX:
        # 简单淘汰：丢掉最旧的一半，避免无限增长
        for k in sorted(_avatar_cache, key=lambda k: _avatar_cache[k][0])[
            : _AVATAR_CACHE_MAX // 2
        ]:
            _avatar_cache.pop(k, None)
    _avatar_cache[uid] = (now, data_url)
    return ok({"data_url": data_url, "cached": False})


async def h_group_avatar(plugin) -> dict:
    """QQ 群头像（v0.54.0）。只做 QQ（aiocqhttp 后续平台暂不适配）。

    群名/群号在 draws 里是快照，头像没有必要落库：QQ 群头像是固定形态的
    公开图床 `p.qlogo.cn/gh/<群号>/<群号>/100`，服务端代理成 data URL 即可，
    与用户头像同策略（进程内缓存 + TTL，失败前端静默回落色块）。
    """
    body = await _body()
    gid = str(body.get("gid") or body.get("group_id")
              or _q("gid", "") or _q("group_id", "") or "").strip()
    if not gid or not gid.isdigit():
        return err("缺少合法群号")
    now = time.time()
    hit = _group_avatar_cache.get(gid)
    if hit and now - hit[0] < _AVATAR_TTL:
        return ok({"data_url": hit[1], "cached": True})
    data_url = await _fetch_group_avatar_data_url(gid)
    if not data_url:
        return err("群头像获取失败")
    if len(_group_avatar_cache) >= _AVATAR_CACHE_MAX:
        for k in sorted(_group_avatar_cache,
                        key=lambda k: _group_avatar_cache[k][0])[
                : _AVATAR_CACHE_MAX // 2]:
            _group_avatar_cache.pop(k, None)
    _group_avatar_cache[gid] = (now, data_url)
    return ok({"data_url": data_url, "cached": False})


# ---------- 群名补全（v0.54.3） ----------
# aiocqhttp 的群消息事件本身不带群名（OneBot V11 只给 group_id），历史记录会
# 一直是空的。抽卡时的实时回填只对之后的签生效，老签要在工坊里补：这里直接问
# 活着的适配器（platform_manager → aiocqhttp inst.bot.call_action），拿到就写回库。
_group_name_cache: dict[str, str] = {}


def _aiocqhttp_clients(plugin) -> list:
    """当前存活的 aiocqhttp 适配器的 CQHttp 客户端（优先级：meta.name 前缀）。"""
    out = []
    try:
        insts = list(plugin.context.platform_manager.get_insts())
    except Exception:
        return out
    for inst in insts:
        try:
            pname = str(inst.meta().name or "")
        except Exception:
            pname = ""
        client = getattr(inst, "bot", None)
        if client is None:
            getter = getattr(inst, "get_client", None)
            try:
                client = getter() if callable(getter) else None
            except Exception:
                client = None
        if client is not None and pname.startswith("aiocqhttp"):
            out.append(client)
    return out


async def _resolve_group_name(plugin, gid: str) -> str:
    """向适配器要一次群名；拿不到返回空串（不抛异常）。"""
    gid = str(gid or "").strip()
    if not gid.isdigit():
        return ""
    for client in _aiocqhttp_clients(plugin):
        try:
            info = await asyncio.wait_for(
                client.call_action("get_group_info", group_id=int(gid)), timeout=6)
        except Exception:
            logger.debug(f"[{PLUGIN_NAME}] 群名查询失败 gid={gid}\n"
                         f"{traceback.format_exc()}")
            continue
        if isinstance(info, dict):
            name = str(info.get("group_name") or "").strip()
            if name:
                return name
    return ""


async def h_groups_names(plugin) -> dict:
    """批量补群名（v0.54.3）：传入群号列表，返回能解析到的 {群号: 群名}。

    命中后顺手写回 draws / draw_events 的空群名行（`Store.set_group_name`），
    前端下次刷新就自带群名，不用每次重复问适配器。
    """
    body = await _body()
    raw = body.get("gids") or _q("gids", "") or ""
    if isinstance(raw, str):
        gids = [g.strip() for g in raw.replace("，", ",").split(",") if g.strip()]
    elif isinstance(raw, (list, tuple)):
        gids = [str(g).strip() for g in raw if str(g).strip()]
    else:
        gids = []
    gids = [g for g in dict.fromkeys(gids) if g.isdigit()][:30]
    if not gids:
        return err("缺少群号")
    names, patched = {}, 0
    for gid in gids:
        name = _group_name_cache.get(gid) or await _resolve_group_name(plugin, gid)
        if not name:
            continue
        _group_name_cache[gid] = name
        names[gid] = name
        try:
            patched += plugin._store.set_group_name(gid, name)
        except Exception:
            logger.debug(f"[{PLUGIN_NAME}] 群名写回失败 gid={gid}\n"
                         f"{traceback.format_exc()}")
    if not names:
        return err("没能从适配器读到群名（确认机器人仍在群里、适配器在线）")
    return ok({"names": names, "patched": patched})


async def h_filter_options(plugin) -> dict:
    """记录筛选下拉：群 / 平台 / 角色（一次取齐，避免每开一页发三个请求）。"""
    if not plugin._store:
        return err("插件未初始化完成")

    def build():
        name_of = _name_color_map(plugin)
        chars = [{"char_id": cid, "char_name": meta[0], "char_color": meta[1],
                  "pack": meta[2]} for cid, meta in sorted(name_of.items())]
        return {"groups": plugin._store.list_groups(),
                "platforms": plugin._store.list_platforms(), "chars": chars}
    return ok(await asyncio.to_thread(build))


async def h_debug_state(plugin) -> dict:
    if not plugin._store:
        return err("插件未初始化完成")
    body = await _body()
    uid = str(body.get("uid") or body.get("user_id") or _q("uid", "") or "").strip()
    if not uid:
        return err("缺少 uid")
    await asyncio.to_thread(plugin._store.debug_log, "query", uid, "调试状态查询")
    return ok(await asyncio.to_thread(_debug_state_core, plugin, uid))


async def h_debug_history(plugin) -> dict:
    if not plugin._store:
        return err("插件未初始化完成")
    body = await _body()
    limit = _int_clamp(body.get("limit") or _q("limit", 30), 30, 1, 200)
    recent = await asyncio.to_thread(plugin._store.debug_recent, 8)
    audit = await asyncio.to_thread(plugin._store.debug_audit, limit)
    # v0.42.0：补完整查询流水（调试页「查询历史」列表），不只是去重 uid 标签
    queries = await asyncio.to_thread(plugin._store.debug_queries, min(limit, 30))
    return ok({"recent": recent, "audit": audit, "queries": queries})


async def h_debug_simulate(plugin) -> dict:
    if not plugin._store:
        return err("插件未初始化完成")
    body = await _body()
    uid = str(body.get("user_id") or _q("user_id", "") or "").strip()
    if not uid:
        return err("缺少 user_id")
    date = str(body.get("date") or _q("date", "") or "").strip() or plugin._today()
    nonce = _int_clamp(body.get("nonce") or _q("nonce", 0), 0, 0, 9999)
    salt = str(body.get("salt") or _q("salt", "") or "").strip() \
        or str(plugin._cfg("salt", "moe-waifu"))
    gid = str(body.get("group_id") or _q("group_id", "") or "").strip()
    data = await asyncio.to_thread(_debug_simulate_core, plugin, uid, date, nonce, salt, gid)
    await asyncio.to_thread(plugin._store.debug_log, "simulate", uid,
                            f"{date} nonce={nonce} → {data.get('char', {}).get('char_name', '-')}")
    return ok(data)


async def h_debug_rerender(plugin) -> dict:
    """按已存签重渲染卡片（改了 card.py 后看效果），不重抽、不生图。"""
    if not plugin._store:
        return err("插件未初始化完成")
    body = await _body()
    uid = str(body.get("user_id") or _q("user_id", "") or "").strip()
    if not uid:
        return err("缺少 user_id")
    date = str(body.get("date") or _q("date", "") or "").strip() or plugin._today()
    row = plugin._store.get_draw(uid, date)
    if not row:
        return err(f"{uid} 在 {date} 没有抽取记录")
    packs = pool.load_packs(_pools_dir(plugin), logger)
    entry = pool.find_entry(packs, row["char_id"])
    if entry is None:
        return err("角色条目已不在角色库，无法重渲染")
    rel = str(row.get("portrait_file") or "")
    if not rel:
        pr = plugin._store.portrait_by_date(row["char_id"], date)
        pr = pr or (plugin._store.list_portraits(row["char_id"]) or [None])[-1]
        rel = str(pr["file"]) if pr else ""
    src = Path(plugin._data_dir) / rel
    if not rel or not src.is_file():
        return err("该签的立绘文件已不存在，无法重渲染")
    # 印象语按签随机选句（与 /今日老婆 同口径）：优先用落库的种子快照
    seed_hex = str(row.get("seed_hex") or "")
    if len(seed_hex) == 64:
        seed_bytes = bytes.fromhex(seed_hex)
    else:
        salt = str(plugin._cfg("salt", "moe-waifu"))
        seed_bytes = pool.derive_seed(date, uid, salt, int(row.get("nonce") or 0),
                                      plugin._store.get_epoch(uid))
    entry = dict(entry)
    entry["quote"] = pool.pick_quote(entry, seed_bytes)
    out = Path(plugin._data_dir) / "cards" / f"{uid}_{date}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        from . import card  # 延迟导入：Pillow 只在真的重渲染时才需要
    except ImportError:  # pragma: no cover - 平铺调试
        import card  # type: ignore
    # v0.54.2：重渲染也用真实统计（口径跟卡面配置一致），并把快照写回去——
    # 否则下一次 /今日老婆 会拿旧快照比，误判「没变」继续发那张 1 人版旧卡
    same, rank = plugin._store.today_char_stats(
        str(row["char_id"]), date, uid, str(row.get("group_id") or ""),
        str(plugin._cfg("same_stat_scope", "all") or "all"))
    total = plugin._store.user_char_count(uid, str(row["char_id"])) or 1
    card_path = await asyncio.to_thread(
        card.render_card, src, entry, date_str=date, same_count=same,
        total_count=total, today_rank=rank,
        rerolled=bool(row["rerolled"]), out_path=str(out),
        data_dir=Path(plugin._data_dir),
        seal_pos=plugin._cfg("card_seal_pos", "name"),
        scrim=plugin._cfg("card_scrim", 100))
    plugin._store.update_draw_card(uid, date, card_path, same_count=same,
                                   today_rank=rank, total_count=total,
                                   card_ver=getattr(card, "CARD_VER", 0))
    await asyncio.to_thread(plugin._store.debug_log, "rerender", uid, f"{date} 重渲染卡片")
    return ok({"card_path": card_path, "date": date})


# ---------- 卡片调试（v0.46.0）：网页里模拟抽卡 → 直接出一张卡 ----------
# 用户诉求：「找个地方做一下模拟抽卡吧，免得每次都要 qq 上输入指令然后重置，
# 你直接在 webui 里面弄一个，这样出卡就能很方便调试了」。
# 与 /debug/simulate 的分工：那个只算「会抽到谁」（不出图），这里真的渲染一张卡。
# 三条纪律：不写 draws、不生图、不消耗换老婆次数；产物落 debug_cards/，
# 不进 cards/（那是正式卡图，按 uid_date 命名且会被 _prune_cards 清）。

_CARD_DEBUG_DIR = "debug_cards"
_CARD_DEBUG_KEEP = 24        # 只留最近 24 张，调试产物不该无限长
_CARD_DEBUG_MAX_SKIP = 40    # 随机抽时最多跳过多少个「没有立绘」的角色


def _card_debug_rows(plugin, char_id: str) -> list:
    """该角色「文件真的在磁盘上」的立绘行（只读，顺序同 list_portraits）。"""
    out = []
    for row in plugin._store.list_portraits(char_id) or []:
        rel = str(row.get("file") or "")
        if rel and (Path(plugin._data_dir) / rel).is_file():
            out.append(row)
    return out


def _card_debug_src(rows: list, pick: str, char_id: str, date: str,
                    salt: str, seed: bytes = None, used=None) -> tuple:
    """按 pick 选一张立绘 → (相对路径, 序号)。

    auto = 与真机同口径（v0.48.0：`portrait_cycle_pick` 在这个用户没用过的图里挑）；
    其余是人工指定（latest / first / index:N）。
    """
    if not rows:
        return "", None
    pick = str(pick or "auto").strip()
    files = [str(r["file"]) for r in rows]
    if pick.startswith("index:"):
        try:
            idx = int(pick.split(":", 1)[1])
        except (TypeError, ValueError):
            idx = 0
        idx = max(0, min(idx, len(rows) - 1))
    elif pick == "first":
        idx = 0
    elif pick == "latest":
        idx = len(rows) - 1
    elif seed is not None:
        rel, _n, _nr = pool.portrait_cycle_pick(files, used or [], seed)
        return rel, (files.index(rel) if rel in files else None)
    else:
        idx = pool.pool_index(char_id, date, len(rows), salt) % len(rows)
    return str(rows[idx]["file"]), idx


def _card_debug_prune(out_dir: Path) -> None:
    """只留最近 _CARD_DEBUG_KEEP 张调试卡（按 mtime），清不掉不致命。"""
    try:
        files = sorted((p for p in out_dir.glob("*.png") if p.is_file()),
                       key=lambda p: p.stat().st_mtime, reverse=True)
        for old in files[_CARD_DEBUG_KEEP:]:
            try:
                old.unlink()
            except OSError:
                break
    except Exception:
        logger.warning(f"[{PLUGIN_NAME}] 清理调试卡失败（忽略）\n{traceback.format_exc()}")


def _card_debug_core(plugin, body: dict) -> dict:
    """渲染一张调试卡（同步、只读业务数据）。

    mode=random：复用 `derive_seed → candidates_for → pick_character` 真实链路，
    撞到「没有立绘」的角色就 nonce+1 继续抽（`ensure_portrait` 关闭则只抽一次）；
    mode=char：直接指定角色 + 立绘序号。两种模式都可覆盖档位 / 简介 / 印象语 /
    同款人数 / 重抽标——**只影响这一次渲染，绝不写回角色库**。
    """
    packs = pool.load_packs(_pools_dir(plugin), logger)
    date = str(body.get("date") or "").strip() or plugin._today()
    salt = str(body.get("salt") or "").strip() or str(plugin._cfg("salt", "moe-waifu"))
    uid = str(body.get("user_id") or "").strip() or "10000"
    gid = str(body.get("group_id") or "").strip()
    mode = "char" if str(body.get("mode") or "").strip() == "char" else "random"
    try:
        nonce = max(0, int(body.get("nonce") or 0))
    except (TypeError, ValueError):
        nonce = 0
    ensure = bool(body.get("ensure_portrait", True))
    pick_pref = str(body.get("portrait") or "auto").strip() or "auto"
    epoch = plugin._store.get_epoch(uid) if plugin._store else 0

    entry, rows, seed_bytes, src_rel, src_idx = None, [], b"", "", None
    decision, decision_note, skipped = "", "", 0

    if mode == "char":
        cid = str(body.get("char_id") or "").strip()
        entry = pool.find_entry(packs, cid) if cid else None
        if entry is None:
            return {"ok": False, "mode": mode,
                    "reason": "没找到这个角色（可能刚被改名或删除），刷新角色库再试"}
        rows = _card_debug_rows(plugin, entry["id"])
        if not rows:
            return {"ok": False, "mode": mode,
                    "char": {"char_id": entry["id"], "char_name": entry["name"],
                             "series": entry.get("series") or ""},
                    "reason": "该角色还没有可用立绘：先去「试画台 / 角色详情」补一张，"
                              "或改用随机抽（会自动跳过没立绘的角色）",
                    "note": "卡片必须有一张立绘才渲染（PRD 铁律：不存在无图版式）"}
        seed_bytes = pool.derive_seed(date, uid, salt, nonce, epoch)
        used = _used_portrait_files(plugin, uid, entry["id"], date, nonce)
        src_rel, src_idx = _card_debug_src(rows, pick_pref, entry["id"], date, salt,
                                           seed=seed_bytes, used=used)
        decision = "manual"
        decision_note = (f"指定角色调试：用第 {(src_idx or 0) + 1}/{len(rows)} 张立绘"
                         f"（该角色已抽到过 {len(set(used))} 张）")
    else:
        candidates = pool.candidates_for(
            packs, gid, str(plugin._cfg("group_pools", "") or ""),
            bool(plugin._cfg("allow_unverified", False)),
            disabled_tags=_disabled_tags_of(plugin))
        if not candidates:
            return {"ok": False, "mode": mode,
                    "reason": "候选角色为空：检查卷是否启用、群绑定与 verified 标记"}
        tried = _CARD_DEBUG_MAX_SKIP if ensure else 1
        strength = _recency_strength(plugin)
        for _ in range(max(1, tried)):
            seed = pool.derive_seed(date, uid, salt, nonce, epoch)
            weights = None
            if strength > 0:
                hist = [(r.get("date"), r.get("char_id"))
                        for r in _draw_history_rows(plugin, uid, date, nonce)]
                weights = pool.recency_weights(candidates, hist, date, strength)
            cand = pool.pick_character_weighted(seed, candidates, weights)
            cand_rows = _card_debug_rows(plugin, cand["id"])
            if cand_rows:
                entry, rows, seed_bytes = cand, cand_rows, seed
                used = _used_portrait_files(plugin, uid, cand["id"], date, nonce)
                src_rel, src_idx = _card_debug_src(cand_rows, pick_pref,
                                                   cand["id"], date, salt,
                                                   seed=seed, used=used)
                break
            skipped += 1
            nonce += 1
        if entry is None:
            return {"ok": False, "mode": mode, "skipped": skipped,
                    "reason": f"连抽 {skipped} 位角色都没有可用立绘：先在工坊补几张，"
                              "或关掉「跳过没立绘的角色」看看具体是谁",
                    "note": "抽卡链路本身没问题，只是立绘库存是空的"}
        decision = "debug_simulate"
        decision_note = ("按真实种子链路抽到（未写库）；改用户 ID / 日期 / nonce "
                         "就等于换一个人 / 换一天 / 换老婆")

    entry = dict(entry)
    tier = str(body.get("tier") or "").strip().upper()[:2]
    if tier:
        entry["tier"] = tier
    quote = str(body.get("quote") or "").strip()
    if quote:
        entry["quote"] = quote
    elif seed_bytes:
        # 与真实出卡同口径：印象语按签从 quotes 池确定性选一句
        entry["quote"] = pool.pick_quote(entry, seed_bytes)
    tagline = str(body.get("tagline") or "").strip()
    if tagline:
        prof = dict(entry.get("profile") or {})
        prof["tagline"] = tagline
        entry["profile"] = prof
    try:
        same = max(1, int(body.get("same_count") or 1))
    except (TypeError, ValueError):
        same = 1
    try:
        total = max(1, int(body.get("total_count") or 1))
    except (TypeError, ValueError):
        total = 1
    # v0.54.5：卡面不再有「重抽」标（用户红线），改为可调「今日第 N 个抽到她」
    try:
        rank = max(1, int(body.get("today_rank") or same))
    except (TypeError, ValueError):
        rank = same

    data_root = Path(plugin._data_dir)
    src = data_root / src_rel
    out_dir = data_root / _CARD_DEBUG_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_id = re.sub(r"[^\w\-]+", "_", str(entry.get("id") or "char"))[:40] or "char"
    out = out_dir / f"{date}_{safe_id}_{nonce}_{int(time.time() * 1000)}.png"
    try:
        from . import card  # 延迟导入：Pillow 只在真的渲染时才需要
    except ImportError:  # pragma: no cover - 平铺调试
        import card  # type: ignore
    card_path = card.render_card(
        src, entry, date_str=date, same_count=same, total_count=total,
        today_rank=rank, out_path=str(out), data_dir=data_root,
        seal_pos=plugin._cfg("card_seal_pos", "name"),
        scrim=plugin._cfg("card_scrim", 100))
    _card_debug_prune(out_dir)
    try:
        rel_card = Path(card_path).resolve().relative_to(data_root.resolve()).as_posix()
    except ValueError:  # pragma: no cover - 理论上不会发生
        rel_card = Path(card_path).name
    return {
        "ok": True, "readonly": True, "mode": mode,
        "date": date, "user_id": uid, "nonce": nonce, "skipped": skipped,
        "seed_hex": seed_bytes.hex() if seed_bytes else "",
        "char": {
            "char_id": entry["id"], "char_name": entry["name"],
            "series": entry.get("series") or "", "pack": entry.get("pack") or "",
            "category": entry.get("category") or "",
            "tier": entry.get("tier") or "", "color": entry.get("color") or "",
            "verified": bool(entry.get("verified")),
        },
        "portrait": {"file": src_rel, "index": src_idx, "count": len(rows)},
        "quote": entry.get("quote") or "",
        "decision": decision, "decision_note": decision_note,
        "card_path": rel_card,
        # 预览给 560px JPEG（700 宽 PNG 的 base64 有 1~2MB，过 postMessage 太慢）；
        # 「看原图」走 openViewer → /image/data 取真 PNG。
        "preview": _thumb_data_url(card_path, 560),
        "note": "调试卡：不写抽签记录、不生图、不消耗换老婆次数；"
                f"文件在 {_CARD_DEBUG_DIR}/，只保留最近 {_CARD_DEBUG_KEEP} 张",
    }


async def h_card_debug(plugin) -> dict:
    """卡片调试：网页里模拟抽卡 / 指定角色 → 直接渲染一张卡（不写库、不生图）。"""
    if not plugin._store or not plugin._data_dir:
        return err("插件未初始化完成")
    body = await _body()
    data = await asyncio.to_thread(_card_debug_core, plugin, body)
    if data.get("ok"):
        try:
            await asyncio.to_thread(
                plugin._store.debug_log, "card_debug", str(data.get("user_id") or ""),
                f"{data.get('date')} {data['char']['char_name']} → {data['portrait']['file']}")
        except Exception:  # 只写调试日志，失败不影响出卡
            logger.warning(f"[{PLUGIN_NAME}] 调试日志写入失败（忽略）\n{traceback.format_exc()}")
    return ok(data)


# ---------- 印象语 LLM 补写（v0.9.5） ----------

# 角色卡片「印象语」生成：一句中文台词/印象，显示在立绘卡片上。
_QUOTE_SYSTEM_PROMPT = (
    "你为二次元角色卡片撰写「印象语」——贴在该角色抽卡立绘卡片上的一句话中文"
    "台词或印象描述。要求：贴合角色性格与原作设定、口语自然、每句不超过 30 字；"
    "可以是角色第一人称台词，也可以是简短的旁观印象。\n"
    "定位纪律（重要）：只写「给定的这位角色 + 给定的这部作品」，二次元同名角色很多，"
    "别的作品里同名的那位一律不算；没有可靠资料时宁可写性格气质层面的通用印象，"
    "也不要编造具体剧情、人际关系、名台词出处。\n"
    "输出纪律：每行一句，不要编号、不要引号、不要 markdown、不要解释。"
)


_NO_SEARCH_HINT = (
    "【注意】本次没有拿到网络资料（联网检索不可用或未配置 Key）。同名角色可能串台，"
    "只写不涉及具体剧情、人际关系与名场面的通用印象（性格、气质、说话风格），"
    "不要编造具体台词与出处。"
)


def _character_brief(name: str, series: str, tags: str) -> str:
    """给模型的角色头：作品名必须显式出现，缺失时明确告知模型「无法确认设定」。"""
    head = f"角色：{str(name or '').strip()}"
    series = str(series or "").strip()
    if series:
        head += f"（作品：{series}；一切设定以这部作品为准）"
    else:
        head += "（条目没有填作品名，只能确认名字，无法确认是哪部作品里的哪位）"
    tags = str(tags or "").strip()
    if tags:
        head += "\n外观特征 tags：" + tags
    return head


def _search_block(text: str) -> str:
    """检索摘要段：明确「以摘要为准」，并提醒剔除同名不同作品的噪声。"""
    return ("网络检索摘要（用于核对角色与作品设定，可能被截断；与模型记忆冲突时"
            "以本摘要为准；若其中明显是另一部作品里的同名角色，忽略那一部分）：\n"
            + str(text or ""))


def _strip_quote_prefix(text: str) -> str:
    """剥掉模型爱加的行首编号 / 项目符号（sanitize_llm_output 不管这一层）。"""
    return re.sub(r"^\s*(?:\d+\s*[.、)）:：]|[-*•·])\s*", "", str(text or "")).strip()


def _parse_quote_lines(text: str, count: int) -> list:
    """LLM 返回 → 干净的印象语列表（去编号/引号/空行，去重，截到 count）。"""
    out = []
    for line in str(text or "").splitlines():
        line = _strip_quote_prefix(prompt_gen.sanitize_llm_output(line, limit=60))
        if not line:
            continue
        if line in out:
            continue
        out.append(line)
        if len(out) >= count:
            break
    return out


async def h_quote_gen(plugin) -> dict:
    """LLM 补写角色印象语：按角色名/作品/tags 生成 N 句，前端填进表单再人工确认保存。

    v0.29.0：body 带 `web: true` 时先联网检索该角色的原作设定（性格/名台词），
    把摘要喂给模型——生成内容比纯靠参数记忆更贴角色、少张冠李戴。检索失败自动
    降级为 LLM-only，返回值里 source 标明实际走的链路。
    """
    body = await _body()
    name = str(body.get("name") or "").strip()
    if not name:
        return err("缺少角色名")
    series = str(body.get("series") or "").strip()
    tags = str(body.get("tags_en") or "").strip()
    want_web = bool(body.get("web", False))
    try:
        count = max(1, min(10, int(body.get("count") or 5)))
    except (TypeError, ValueError):
        count = 5
    provider = await prompt_gen._resolve_provider(
        plugin.context, str(plugin._cfg("prompt_llm_provider", "") or ""))
    if provider is None:
        return err("未找到可用的对话模型：请先在 AstrBot 配置 LLM，"
                   "或在本插件配置里指定「提示词模型 ID」")
    timeout = int(plugin._cfg("prompt_llm_timeout", 30) or 30) or 30
    search_text = ""
    web_reason = ""
    if want_web:
        search_text, web_code = await _web_search_text_ex(
            plugin, _character_query(name, series, "角色设定 性格 名台词 口癖"),
            max_results=8)
        if not search_text:
            web_reason = _WS_FAIL_TEXT.get(web_code, web_code)
    segs = [_character_brief(name, series, tags)]
    if search_text:
        segs.append(_search_block(search_text))
    else:
        segs.append(_NO_SEARCH_HINT)
    segs.append(f"请写 {count} 句风格多样的印象语（招呼/傲娇/温柔/俏皮等各来一点，"
                "不要句式雷同）。")
    try:
        resp = await asyncio.wait_for(
            provider.text_chat(prompt="\n".join(segs), session_id=None,
                               system_prompt=_QUOTE_SYSTEM_PROMPT),
            timeout=timeout + (25 if search_text else 0),
        )
    except asyncio.TimeoutError:
        return err(f"LLM 超时（>{timeout}s），稍后再试")
    except Exception as exc:
        return err(f"LLM 调用失败：{exc}")
    quotes = _parse_quote_lines(getattr(resp, "completion_text", "") or "", count)
    if not quotes:
        return err("LLM 没有返回可用句子，请重试")
    return ok({"quotes": quotes, "search_len": len(search_text),
               "web_reason": web_reason,
               "source": "websearch+llm" if search_text else "llm"})


# ---------- 印象语校对（v0.29.0）：逐句判断是否贴合角色，可叠加联网检索 ----------

# 用户反馈「有的印象语和角色不匹配」——不是重写，而是逐句体检：贴合的保留、
# 张冠李戴/空泛到放谁身上都行的改写，输出与输入严格一一对应（前端按序替换）。
_QUOTE_CHECK_SYSTEM = (
    "你在校对二次元角色卡片上的「印象语」（显示在立绘卡片上的一句中文台词或"
    "旁观印象）。给你角色名、作品、外观 tags、已有的每句印象语，可能还有网络"
    "检索摘要。逐句判断：\n"
    "0) 先锁定「给定的这部作品里的这位角色」——二次元同名角色极多，检索摘要里"
    "若出现别的作品/别的同名角色，那段资料一律不要采用，也不要拿它当依据改写；\n"
    "1) 是否与该角色及其作品的设定相符（性格、说话腔调、身份、人际关系）——"
    "张冠李戴、像是别的角色的台词、或与作品世界观明显冲突的必须改写；\n"
    "2) 是否空泛到放哪个角色身上都行——改写时加进该角色的具体特征（口癖、"
    "身份、标志物、关系），别写成通用土味情话；\n"
    "3) 是否超过 30 字、带编号/引号/markdown/多句拼一段——修成一句话。\n"
    "纪律：已贴合的原样保留（note 写「保留」）；资料不足时改写成不涉具体剧情与"
    "关系的稳妥版本，不要凭空编造名场面；改写要保住原句的语气倾向与多样性，"
    "不要把每句都改成同一种腔调；条数、顺序与输入严格一一对应，不新增也不删减。"
    "只输出 JSON 数组，每项 {\"text\": \"（改写后的）一句中文\", "
    "\"note\": \"不超过 20 字的说明：保留 / 改了哪里\"}；不要 markdown 围栏、"
    "不要解释、不要多余文本。"
)


def _clean_quote_lines(raw, limit: int = 20) -> list:
    """前端传来的 quotes（数组或按行文本）→ 干净去重列表。"""
    if isinstance(raw, str):
        raw = raw.splitlines()
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw:
        seg = _strip_quote_prefix(
            prompt_gen.sanitize_llm_output(str(item or ""), limit=120))
        if seg and seg not in out:
            out.append(seg)
        if len(out) >= limit:
            break
    return out


async def h_quote_check(plugin) -> dict:
    """印象语联网/离线校对：返回逐句建议（原句 → 改后 + 说明），不写库。

    前端（角色详情页）拿到 items 后由用户逐句「采用」，再调 /pools/quote_save
    落库——校对结果绝不自动覆盖用户手写的句子。
    """
    body = await _body()
    name = str(body.get("name") or "").strip()
    if not name:
        return err("缺少角色名")
    series = str(body.get("series") or "").strip()
    tags = str(body.get("tags_en") or "").strip()
    quotes = _clean_quote_lines(body.get("quotes"))
    if not quotes:
        return err("这个角色还没有印象语：先「AI 补写」或手写几句再来校对")
    want_web = bool(body.get("web", True))
    provider = await prompt_gen._resolve_provider(
        plugin.context, str(plugin._cfg("prompt_llm_provider", "") or ""))
    if provider is None:
        return err("未找到可用的对话模型：请先在 AstrBot 配置 LLM，"
                   "或在本插件配置里指定「提示词模型 ID」")
    timeout = int(plugin._cfg("prompt_llm_timeout", 30) or 30) or 30
    search_text = ""
    web_reason = ""
    if want_web:
        search_text, web_code = await _web_search_text_ex(
            plugin, _character_query(name, series, "角色设定 性格 名台词 口癖"),
            max_results=8)
        if not search_text:
            web_reason = _WS_FAIL_TEXT.get(web_code, web_code)
    segs = [_character_brief(name, series, tags)]
    if search_text:
        segs.append(_search_block(search_text))
    else:
        segs.append(_NO_SEARCH_HINT)
    segs.append("待校对印象语（共 %d 句，按顺序）：\n%s"
                % (len(quotes), "\n".join(f"{i + 1}. {q}"
                                          for i, q in enumerate(quotes))))
    try:
        resp = await asyncio.wait_for(
            provider.text_chat(prompt="\n".join(segs), session_id=None,
                               system_prompt=_QUOTE_CHECK_SYSTEM),
            timeout=timeout + (25 if search_text else 0),
        )
    except asyncio.TimeoutError:
        return err(f"LLM 超时（>{timeout}s），稍后再试")
    except Exception as exc:
        return err(f"LLM 调用失败：{exc}")
    arr = _extract_json_array(getattr(resp, "completion_text", "") or "")
    items = []
    for i, old in enumerate(quotes):
        obj = arr[i] if i < len(arr) and isinstance(arr[i], dict) else None
        new_text = ""
        note = ""
        if obj is not None:
            new_text = _strip_quote_prefix(prompt_gen.sanitize_llm_output(
                str(obj.get("text") or ""), limit=120))
            note = prompt_gen.sanitize_llm_output(
                str(obj.get("note") or ""), limit=40)
        if not new_text:
            # 模型漏项 / 结构不合规：原句原样回传，绝不让句子凭空消失
            new_text = old
        items.append({"old": old, "text": new_text,
                      "note": note or ("保留" if new_text == old else "已改写")})
    changed = sum(1 for it in items if it["text"] != it["old"])
    return ok({"items": items, "changed": changed,
               "search_len": len(search_text),
               "web_reason": web_reason if not search_text else "",
               "source": "websearch+llm" if search_text else "llm"})


async def h_quote_save(plugin) -> dict:
    """角色详情页直接保存印象语：只动 quote / quotes，其它字段一概不碰。

    为什么不用 /pools/save_entry：那个是整条替换（前端必须带全量字段），在详情页
    只改一句话却要走整条表单，一次字段漏传（如 strategy.refs / cover）就会把
    参考图或封面清掉（v0.10.x 踩过）。这里用 _set_entry_field 原地只改这两个键。
    """
    body = await _body()
    cid = str(body.get("id") or "").strip()
    if not cid:
        return err("缺少角色 id")
    raw_quotes = body.get("quotes")
    if raw_quotes is None:
        return err("缺少 quotes（要清空请传空数组）")
    if not isinstance(raw_quotes, (list, str)):
        return err("印象语格式不对：请传数组或按行文本")
    quotes = _clean_quote_lines(raw_quotes)

    def mutate(_e, raw):
        if not isinstance(raw, dict):
            return
        if quotes:
            raw["quotes"] = quotes
            raw["quote"] = quotes[0]
        else:
            raw["quotes"] = []
            raw.pop("quote", None)

    pack = _set_entry_field(plugin, cid, mutate)
    if pack is None:
        return err("角色条目不存在（可能已被删除，或 id 改了名）")
    return ok({"id": cid, "pack": pack, "quotes": quotes,
               "quote": quotes[0] if quotes else ""})


# ---------- 注册 ----------

# ---------- 角色资料 / 评级 / 首次日期（v0.31.0） ----------

# 资料字段白名单（值统一字符串、逐字段限长；LLM/前端都按这份清单走）
# v0.45.1：新增 tagline（一句话简介）——专门给卡面用的一行字，卡面优先它，
# 没填才退到 bio / title。bio 往往写得像百科条目，印在卡上太长。
_PROFILE_KEYS = ("tagline", "bio", "birthday", "height", "cv", "title",
                 "personality", "traits", "memo")


def _sanitize_profile(raw) -> dict:
    """资料 dict 清洗：未知键丢弃、值转字符串限长、空值剔除。"""
    out = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            key = str(k or "").strip()
            if not key or key not in _PROFILE_KEYS or len(out) >= len(_PROFILE_KEYS):
                continue
            val = str(v or "").strip()[:500]
            if val:
                out[key] = val
    return out


def _extract_json_object(text: str) -> dict:
    """从 LLM 输出里抠第一个平衡的 JSON 对象（容错围栏/前后废话/转义引号）。"""
    s = str(text or "")
    start = s.find("{")
    if start < 0:
        return {}
    depth = 0
    in_str = False
    esc = False
    end = -1
    for i in range(start, len(s)):
        ch = s[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = i + 1
                break
    if end < 0:
        return {}
    try:
        loaded = json.loads(s[start:end])
        return loaded if isinstance(loaded, dict) else {}
    except Exception:
        return {}


async def h_profile_save(plugin) -> dict:
    """只改 profile / tier 的轻量保存（思路同 quote_save：绝不走整条替换）。

    profile 传 dict（按 _PROFILE_KEYS 清洗，空 dict = 清空资料）；tier 传
    评级（S/A/B/C/D，空串 = 清除）。两者至少传一个。
    """
    body = await _body()
    cid = str(body.get("id") or "").strip()
    if not cid:
        return err("缺少角色 id")
    profile = body.get("profile")
    tier = body.get("tier")
    if profile is None and tier is None:
        return err("profile / tier 至少传一个")

    def mutate(_e, raw):
        if profile is not None:
            sp = _sanitize_profile(profile)
            if sp:
                raw["profile"] = sp
            else:
                raw.pop("profile", None)
        if tier is not None:
            t = str(tier or "").strip().upper()[:2]
            if t:
                raw["tier"] = t
            else:
                raw.pop("tier", None)

    pack = _set_entry_field(plugin, cid, mutate)
    if pack is None:
        return err("角色条目不存在（可能已被删除，或 id 改了名）")
    return ok({"pack": pack})


_PROFILE_SYSTEM = (
    "你为「萌萌今日老婆」插件补全二次元女性角色的百科资料。只输出一个 JSON 对象"
    "——不要 markdown 围栏、不要解释文字。字段（拿不准就留空字符串，宁缺勿编）："
    "tagline（卡面用的一句话简介，不超过 24 字，要有画面感与角色味道，"
    "不要复述身份头衔、不要书名号、不要句末感叹号的堆砌）、"
    "bio（百科式简介，不超过 80 字）、birthday（生日，如「8月31日」，不知道留空）、"
    "height（身高，含单位）、cv（声优/配音演员中文名）、"
    "title（作品内身份/称号，不超过 30 字）、personality（性格关键词，不超过 60 字）、"
    "traits（萌点/标志性特征，顿号分隔，不超过 40 字）、"
    "memo（其他值得展示的备注，不超过 100 字）。"
    "一切设定以给定作品里的这位角色为准，检索摘要与模型记忆冲突时以摘要为准；"
    "同名不同作品的资料一律不用。"
)


async def h_profile_gen(plugin) -> dict:
    """AI 补全角色资料：web=true 先联网检索（v0.29.1 同款工具链），失败自动降级。

    只返回建议，**不写库**——前端填进表单，人工确认后走 profile_save。
    """
    body = await _body()
    cid = str(body.get("id") or "").strip()
    if not cid:
        return err("缺少角色 id")
    entry = pool.find_entry(pool.load_packs(_pools_dir(plugin), logger), cid)
    if entry is None:
        return err(f"角色库里找不到「{cid}」")
    want_web = bool(body.get("web", False))
    name = str(entry.get("name") or "").strip()
    series = str(entry.get("series") or "").strip()
    tags = str(entry.get("tags_en") or "").strip()
    provider = await prompt_gen._resolve_provider(
        plugin.context, str(plugin._cfg("prompt_llm_provider", "") or ""))
    if provider is None:
        return err("未找到可用的对话模型：请先在 AstrBot 配置 LLM，"
                   "或在本插件配置里指定「提示词模型 ID」")
    timeout = int(plugin._cfg("prompt_llm_timeout", 30) or 30) or 30
    search_text = ""
    web_reason = ""
    if want_web:
        search_text, web_code = await _web_search_text_ex(
            plugin, _character_query(name, series, "角色资料 生日 身高 声优 性格 称号"),
            max_results=8)
        if not search_text:
            web_reason = _WS_FAIL_TEXT.get(web_code, web_code)
    segs = [_character_brief(name, series, tags)]
    if search_text:
        segs.append(_search_block(search_text))
    else:
        segs.append(_NO_SEARCH_HINT)
    if isinstance(entry.get("profile"), dict) and entry.get("profile"):
        segs.append("现有资料（供参考与纠错，缺的字段补全，错的内容纠正）："
                    + json.dumps(entry["profile"], ensure_ascii=False))
    segs.append("请输出该角色的资料 JSON 对象（只输出 JSON 本体）。")
    try:
        resp = await asyncio.wait_for(
            provider.text_chat(prompt="\n".join(segs), session_id=None,
                               system_prompt=_PROFILE_SYSTEM),
            timeout=timeout + (25 if search_text else 0),
        )
    except asyncio.TimeoutError:
        return err(f"LLM 超时（>{timeout}s），稍后再试")
    except Exception as exc:
        return err(f"LLM 调用失败：{exc}")
    profile = _sanitize_profile(_extract_json_object(
        getattr(resp, "completion_text", "") or ""))
    if not profile:
        return err("LLM 没有返回可用资料，请重试")
    return ok({"profile": profile, "search_len": len(search_text),
               "web_reason": web_reason})


# ---------- 角色资料导入（v0.44.0） ----------
# 背景：插件侧联网检索经常拿不到资料（无搜索提供商 / 模型没联网 / 站方反爬），
# 用户手上往往已经有整理好的角色档案。这里提供一条「离线灌资料」的通道：
# 粘贴或上传 JSON → 预览（逐条匹配结果 + 逐维度将写/将跳过）→ 勾维度与策略后落库。
# 与 /pools/import 的分工：那个是**建角色**（id/name/tags_en + 画法），
# 这个是**补资料**（profile / 印象语 / 评级），两者互不替代。

# 可导入的「维度」：8 个百科字段 + 印象语 + 评级 + tags_en（v0.81.0 可选）。
# 与 _PROFILE_KEYS 的差别：quotes / tier / tags_en 不在 profile dict 里。
# tags_en 默认不写：老用户开 overwrite 不应突然冲掉工坊里手调的画图标签。
PROFILE_IMPORT_FIELDS = tuple(_PROFILE_KEYS) + ("quotes", "tier", "tags_en")

# 手写 JSON 常见的中文键别名（键名大小写、空格不敏感）。
# 用户多半是照着角色页手抄或让别家 AI 生成，不该强迫他们记住英文键名。
_PROFILE_KEY_ALIASES = {
    "简介": "bio", "介绍": "bio", "角色简介": "bio", "角色介绍": "bio", "bio": "bio",
    "一句话简介": "tagline", "一句话": "tagline", "卡面简介": "tagline",
    "一句话介绍": "tagline", "tagline": "tagline", "slogan": "tagline",
    "生日": "birthday", "出生日期": "birthday", "birthday": "birthday",
    "身高": "height", "height": "height",
    "声优": "cv", "配音": "cv", "声优/配音": "cv", "cv": "cv",
    "身份": "title", "称号": "title", "职业": "title", "title": "title",
    "性格": "personality", "personality": "personality",
    "萌点": "traits", "特征": "traits", "萌点/特征": "traits", "traits": "traits",
    "备注": "memo", "memo": "memo",
    "印象语": "quotes", "台词": "quotes", "语录": "quotes", "口头禅": "quotes",
    "quotes": "quotes", "quote": "quotes",
    "评级": "tier", "稀有度": "tier", "tier": "tier",
    "tags_en": "tags_en", "tagsen": "tags_en", "tags": "tags_en",
    "画图标签": "tags_en", "英文标签": "tags_en", "出图标签": "tags_en",
    "标签": "tags_en",
}

# 冲突策略：skip = 只补空（已有内容的字段一律不动）；overwrite = 用导入内容覆盖。
PROFILE_IMPORT_CONFLICTS = ("skip", "overwrite")


def _imp_str(value, limit: int = 500) -> str:
    """导入值统一成去空白、限长的字符串（None / 数字 / 布尔都能吃）。"""
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        value = "、".join(str(x).strip() for x in value if str(x).strip())
    return str(value).strip()[:limit]


def _imp_field_key(key) -> str:
    """任意键名 → 维度 key；不认识返回空串。"""
    k = str(key or "").strip()
    if not k:
        return ""
    low = k.lower().replace(" ", "").replace("_", "")
    return _PROFILE_KEY_ALIASES.get(low) or _PROFILE_KEY_ALIASES.get(k) or ""


def _imp_field_value(key: str, value):
    """维度取值清洗：quotes 去重成列表、tier 限定评级、tagline 限 60 字。"""
    if key == "quotes":
        return _clean_quote_lines(value)
    if key == "tags_en":
        return _imp_str(value, 400)
    if key == "tier":
        t = _imp_str(value, 2).upper()
        return t if t in ("S", "A", "B", "C", "D") else ""
    # 卡面一句话简介印在卡上，超长排版会挤成一团——按 60 字截断（卡面自己
    # 还有 2 行折行 + 省略号兜底）。
    return _imp_str(value, 60 if key == "tagline" else 500)


def _profile_import_item(raw) -> tuple:
    """单条归一化 → (item, reason)；reason 非空表示这条不可用。"""
    if not isinstance(raw, dict):
        return None, "条目不是 JSON 对象"
    name = _imp_str(raw.get("name") or raw.get("名字") or raw.get("角色名")
                    or raw.get("角色"), 60)
    cid = _imp_str(raw.get("id") or raw.get("char_id") or raw.get("角色id"), 80)
    series = _imp_str(raw.get("series") or raw.get("作品") or raw.get("作品名")
                      or raw.get("所属作品"), 60)
    if not name and not cid:
        return None, "缺少 name / id，无法识别是哪个角色"
    incoming: dict = {}
    # 先读 profile 子对象、再读平铺键：同名字段以 profile 块为准（更明确）
    for src in (raw.get("profile") or raw.get("资料") or {}, raw):
        if not isinstance(src, dict):
            continue
        for k, v in src.items():
            key = _imp_field_key(k)
            if not key or key in incoming:
                continue
            val = _imp_field_value(key, v)
            if val:
                incoming[key] = val
    # v0.81.0：tags_en 既是「未匹配时新建」的字段，也是可选覆盖维度。
    # 走别名表读进 incoming，纯 tags_en 的条目也算有可导入维度。
    tags = _imp_str(incoming.get("tags_en") or "", 400)
    if not incoming:
        return None, "没有任何可导入的资料字段"
    return {
        "id": cid,
        "name": name,
        "series": series,
        "tags_en": tags,
        "category": _imp_str(raw.get("category") or raw.get("分类") or "", 20).lower(),
        "color": _imp_str(raw.get("color") or raw.get("颜色") or "", 20),
        "incoming": incoming,
    }, ""


def _profile_import_parse(text: str) -> tuple:
    """解析导入文本 → (items, pack_hint, series_hint, bad)。解析失败抛 ValueError。

    接受三种顶层形态（与 /pools/import 口径一致，降低用户心智负担）：
      单个角色对象 {"name": ...} / 角色数组 [...] / 卷对象 {"pack":..., "entries":[...]}。
    """
    try:
        obj = json.loads(text)
    except Exception as exc:
        raise ValueError("JSON 解析失败：" + str(exc)[:160])
    pack_hint = series_hint = ""
    if isinstance(obj, dict):
        arr = None
        for key in ("entries", "characters", "items", "roles", "characters_list"):
            if isinstance(obj.get(key), list):
                arr = obj[key]
                break
        if arr is None:
            arr = [obj]
        pack_hint = _imp_str(obj.get("pack") or obj.get("卷名"), 60)
        series_hint = _imp_str(obj.get("series") or obj.get("作品"), 60)
    elif isinstance(obj, list):
        arr = obj
    else:
        raise ValueError('JSON 顶层需为「角色对象」「角色数组」或 {"entries": [...]}')
    if not arr:
        raise ValueError("没有解析到任何角色条目")
    if len(arr) > 500:
        raise ValueError("一次最多导入 500 条（当前 %d 条）" % len(arr))
    items, bad = [], []
    for idx, raw in enumerate(arr):
        item, reason = _profile_import_item(raw)
        if item is None:
            bad.append({"index": idx, "reason": reason,
                        "name": _imp_str((raw or {}).get("name")
                                         if isinstance(raw, dict) else "", 40)})
            continue
        item["index"] = idx
        items.append(item)
    if not items:
        raise ValueError("没有可用条目：" + (bad[0]["reason"] if bad else "内容为空"))
    return items, pack_hint, series_hint, bad


def _profile_import_index(plugin) -> dict:
    """全库索引 + 卷数据缓存。

    by_id / by_ns（名字+作品）/ by_name（同名可能多条，只有唯一命中才算匹配）——
    匹配顺序就是这三档，与用户直觉一致：先按 id，再按「作品 + 名字」，最后
    只剩名字且全库唯一才认。
    """
    idx = {"by_id": {}, "by_ns": {}, "by_name": {}, "packs": {}}
    for pack in pool.load_packs(_pools_dir(plugin), logger):
        loaded = _load_pack_file(plugin, pack["pack"])
        if loaded is None:
            continue
        path, data = loaded
        if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
            continue
        idx["packs"][pack["pack"]] = (path, data)
        for i, raw in enumerate(data["entries"]):
            e = pool.normalize_entry(raw, pack["pack"])
            if not e:
                continue
            idx["by_id"].setdefault(e["id"], (pack["pack"], i))
            nm = str(e["name"]).strip().lower()
            sr = str(e["series"] or "").strip().lower()
            if nm:
                idx["by_name"].setdefault(nm, []).append((pack["pack"], i))
                if sr:
                    idx["by_ns"].setdefault((nm, sr), (pack["pack"], i))
    return idx


def _profile_locate(idx: dict, item: dict) -> tuple:
    """定位已有角色 → ((卷名, 下标), 匹配方式)；没匹到返回 (None, "")。"""
    cid = item.get("id") or ""
    if cid and cid in idx["by_id"]:
        return idx["by_id"][cid], "id"
    nm = str(item.get("name") or "").strip().lower()
    sr = str(item.get("series") or "").strip().lower()
    if nm and sr:
        hit = idx["by_ns"].get((nm, sr))
        if hit:
            return hit, "名字+作品"
    if nm:
        hits = idx["by_name"].get(nm) or []
        if len(hits) == 1:
            return hits[0], "名字"
    return None, ""


def _entry_profile_now(raw) -> dict:
    """条目当前值（只取可导入维度；空值不出现）——预览与冲突判定都用它。"""
    e = raw if isinstance(raw, dict) else {}
    prof = e.get("profile") if isinstance(e.get("profile"), dict) else {}
    out = {}
    for key in _PROFILE_KEYS:
        val = _imp_str(prof.get(key), 500)
        if val:
            out[key] = val
    quotes = []
    if isinstance(e.get("quotes"), list):
        quotes = [str(q).strip() for q in e["quotes"] if str(q).strip()]
    single = _imp_str(e.get("quote"), 500)
    if single and single not in quotes:
        quotes.insert(0, single)
    if quotes:
        out["quotes"] = quotes[:20]
    tier = _imp_str(e.get("tier"), 2).upper()
    if tier:
        out["tier"] = tier
    # v0.81.0：tags_en 也进「当前值」，前端预览才能算出写入 / 覆盖 / 跳过
    tags = _imp_str(e.get("tags_en"), 400)
    if tags:
        out["tags_en"] = tags
    return out


def _apply_profile_fields(raw, incoming: dict, current: dict,
                          fields: list, conflict: str) -> tuple:
    """把一条导入写进原始条目（原地改）→ (已写维度, 跳过维度)。"""
    if not isinstance(raw, dict):
        return [], []
    written, skipped = [], []
    prof = raw.get("profile") if isinstance(raw.get("profile"), dict) else {}
    prof_dirty = False
    for key in fields:
        val = incoming.get(key)
        if not val:
            continue
        if key in _PROFILE_KEYS:
            if current.get(key) and conflict == "skip":
                skipped.append(key)
                continue
            prof[key] = val
            prof_dirty = True
        elif key == "quotes":
            if current.get("quotes") and conflict == "skip":
                skipped.append(key)
                continue
            raw["quotes"] = list(val)
            raw["quote"] = val[0]
        elif key == "tier":
            if current.get("tier") and conflict == "skip":
                skipped.append(key)
                continue
            raw["tier"] = val
        elif key == "tags_en":
            # v0.81.0：显式开启维度才到这里；仍按现有冲突策略，且只写 tags_en
            if current.get("tags_en") and conflict == "skip":
                skipped.append(key)
                continue
            raw["tags_en"] = val
        else:
            continue
        written.append(key)
    if prof_dirty:
        # 只更新本次写入的键：条目原有、本次没导入的字段原样保留
        raw["profile"] = prof
    return written, skipped


def _slug_char_id(name: str) -> str:
    """中文名也能用的 id：能转 ASCII 就转，否则 imp_<短哈希>。"""
    s = re.sub(r"[^0-9A-Za-z]+", "_", name or "").strip("_").lower()[:24]
    tail = hashlib.sha1((name or "").encode("utf-8")).hexdigest()[:6]
    return f"{s}_{tail}" if s else f"imp_{tail}"


def _profile_import_new_entry(plugin, item: dict, pack_name: str,
                              series_hint: str, idx: dict) -> dict | None:
    """未匹配条目建成新角色（v0.78.0：tags_en 可留空，只有名字是硬门槛）。"""
    if not item.get("name"):
        return None
    cid = item.get("id") or _slug_char_id(item["name"])
    while cid in idx["by_id"]:
        cid = _slug_char_id(item["name"] + "_" + str(len(idx["by_id"])))
    inc = item.get("incoming") or {}
    prof = {k: v for k, v in inc.items() if k in _PROFILE_KEYS and v}
    quotes = list(inc.get("quotes") or [])
    entry = {
        "id": cid,
        "name": item["name"],
        "series": item.get("series") or series_hint,
        "pack": pack_name,
        # v0.69.0：卷维度删、category 是唯一分组——新建角色归入目标类型
        # （pack_name），否则 category=other 会被随后 other 卷的整卷写入当
        # 「消失角色」删掉（实测新建角色秒丢）。
        "category": pack_name,
        "tier": inc.get("tier") or "",
        "strategy": {"type": "base"},
        "tags_en": item.get("tags_en") or "",
        "quote": quotes[0] if quotes else "",
        "quotes": quotes,
        "color": item.get("color") or "#E8B4C8",
        "profile": prof,
        "verified": False,
    }
    try:
        entry["added_at"] = plugin._today()
    except Exception:
        entry["added_at"] = time.strftime("%Y-%m-%d")
    return pool.normalize_entry(entry, pack_name)


async def h_profile_import_preview(plugin) -> dict:
    """角色资料导入 · 解析预览（只读，不写盘）。

    返回逐条匹配结果 + 每条的「当前值 / 本次值」+ 各维度命中条数，
    前端据此在本地算「将写入 / 将覆盖 / 将跳过」，改开关与策略不必再请求。
    """
    body = await _body()
    text = str(body.get("text") or "").strip()
    if not text:
        return err("请粘贴或上传 JSON 文本")
    try:
        items, pack_hint, series_hint, bad = _profile_import_parse(text)
    except ValueError as exc:
        return err(str(exc))
    idx = _profile_import_index(plugin)
    rows = []
    for it in items:
        loc, how = _profile_locate(idx, it)
        pack, current, raw = "", {}, None
        if loc is not None:
            pack, pos = loc
            data = idx["packs"].get(pack)
            if data and 0 <= pos < len(data[1]["entries"]):
                raw = data[1]["entries"][pos]
            current = _entry_profile_now(raw)
        # 只给 id 不给名字的条目（单角色导入常见）用库里那条的名字补全，
        # 否则预览列表里是一行空白，用户根本认不出勾了谁。
        known = pool.normalize_entry(raw, pack) if raw is not None else None
        rows.append({
            "key": str(it["index"]),
            "id": it["id"] or (known["id"] if known else ""),
            "name": it["name"] or (known["name"] if known else ""),
            "series": it["series"] or (known["series"] if known else "")
                      or series_hint,
            "matched": loc is not None,
            "match_by": how,
            "pack": pack,
            "current": current,
            "incoming": it["incoming"],
            "can_create": bool(it["name"]),
            "tags_en": it["tags_en"],
        })
    fields = [{"key": k, "count": sum(1 for r in rows if r["incoming"].get(k))}
              for k in PROFILE_IMPORT_FIELDS]
    return ok({
        "total": len(rows), "items": rows, "fields": fields, "bad": bad,
        "pack_hint": pack_hint, "series_hint": series_hint,
        "matched": sum(1 for r in rows if r["matched"]),
        "unmatched": sum(1 for r in rows if not r["matched"]),
        "create_ready": sum(1 for r in rows if not r["matched"] and r["can_create"]),
    })


async def h_profile_import(plugin) -> dict:
    """角色资料导入 · 执行。

    body：text（同预览）、fields（启用的维度，缺省 = 除 tags_en 外全开）、
    conflict（skip=只补空 / overwrite=覆盖）、create_missing（未匹配是否建新角色）、
    only（勾选的条目 key 列表，缺省全部）、pack（新建角色的卷名）。
    tags_en 必须显式列进 fields 才会处理（v0.81.0，默认关）；写的是卷文件原条目
    （只动本次维度），不动 strategy / 参考图 / 封面 / 头像。
    """
    body = await _body()
    text = str(body.get("text") or "").strip()
    if not text:
        return err("请粘贴或上传 JSON 文本")
    try:
        items, pack_hint, series_hint, _bad = _profile_import_parse(text)
    except ValueError as exc:
        return err(str(exc))
    # v0.81.0：tags_en 是可选覆盖项，缺省 / 空 fields 都不带它，
    # 老调用方与老用户的 overwrite 不会突然改掉工坊里手调的画图标签。
    default_fields = [f for f in PROFILE_IMPORT_FIELDS if f != "tags_en"]
    raw_fields = body.get("fields")
    fields = ([str(f) for f in raw_fields if str(f) in PROFILE_IMPORT_FIELDS]
              if isinstance(raw_fields, list) else list(default_fields))
    if not fields:
        fields = list(default_fields)
    conflict = str(body.get("conflict") or "").strip().lower()
    if conflict not in PROFILE_IMPORT_CONFLICTS:
        conflict = "skip"
    create_missing = bool(body.get("create_missing", False))
    only = body.get("only")
    only_set = ({str(x) for x in only} if isinstance(only, list) else None)
    pack_name = str(body.get("pack") or "").strip() or pack_hint or "imported"

    idx = _profile_import_index(plugin)
    results = []
    created = updated = 0
    written_total = skipped_total = 0
    dirty: set = set()
    for it in items:
        key = str(it["index"])
        loc, how = _profile_locate(idx, it)
        head = {"key": key, "id": it["id"], "name": it["name"]}
        if loc is not None:
            # 只给 id 的条目用库里那条补全名字/作品，结果列表才看得懂
            data = idx["packs"].get(loc[0])
            rows_raw = data[1]["entries"] if data else []
            if 0 <= loc[1] < len(rows_raw):
                known = pool.normalize_entry(rows_raw[loc[1]], loc[0])
                if known:
                    head["name"] = head["name"] or known["name"]
                    head["id"] = head["id"] or known["id"]
        if only_set is not None and key not in only_set:
            results.append({**head, "status": "unselected"})
            continue
        if loc is None:
            new_entry = (_profile_import_new_entry(plugin, it, pack_name,
                                                  series_hint, idx)
                         if create_missing else None)
            if new_entry is None:
                reason = ("未匹配到角色" if not create_missing
                          else "未匹配到角色，且缺少名字无法新建")
                results.append({**head, "status": "skipped", "reason": reason,
                                "written": [], "skipped": []})
                continue
            if pack_name not in idx["packs"]:
                target = _pools_dir(plugin) / f"{pack_name}.json"
                data = {"pack": pack_name, "title": pack_name,
                        "enabled": True, "entries": []}
                idx["packs"][pack_name] = (target, data)
            data = idx["packs"][pack_name][1]
            data["entries"].append(new_entry)
            pos = len(data["entries"]) - 1
            idx["by_id"][new_entry["id"]] = (pack_name, pos)
            nm = str(new_entry["name"]).strip().lower()
            idx["by_name"].setdefault(nm, []).append((pack_name, pos))
            sr = str(new_entry["series"] or "").strip().lower()
            if sr:
                idx["by_ns"].setdefault((nm, sr), (pack_name, pos))
            dirty.add(pack_name)
            created += 1
            written = sorted((new_entry.get("profile") or {}).keys())
            if new_entry.get("quotes"):
                written.append("quotes")
            if new_entry.get("tier"):
                written.append("tier")
            written_total += len(written)
            results.append({**head, "id": new_entry["id"], "status": "created",
                            "pack": pack_name, "match_by": "",
                            "written": written, "skipped": []})
            continue
        pack, pos = loc
        entries = idx["packs"][pack][1]["entries"]
        if not (0 <= pos < len(entries)):
            results.append({**head, "status": "skipped", "reason": "索引错位，请刷新后重试",
                            "written": [], "skipped": []})
            continue
        raw = entries[pos]
        current = _entry_profile_now(raw)
        written, skipped = _apply_profile_fields(raw, it["incoming"], current,
                                                 fields, conflict)
        if written:
            dirty.add(pack)
            updated += 1
            written_total += len(written)
        skipped_total += len(skipped)
        results.append({**head, "status": "updated" if written else "unchanged",
                        "pack": pack, "match_by": how,
                        "written": written, "skipped": skipped})

    if dirty:
        st = getattr(plugin, "_store", None)
        for name in dirty:
            path, data = idx["packs"][name]
            # v0.69.0：显式走 store 写 DB，不依赖全局 _PACK_SAVE 钩子
            # （钩子可能在 profile import 之前被别的流程重置，导致新建角色丢失）
            if st is not None and hasattr(st, "save_pack_data"):
                st.save_pack_data(data)
            else:
                _json_save(path, data)
    return ok({
        "created": created, "updated": updated,
        "written": written_total, "skipped_fields": skipped_total,
        "conflict": conflict, "fields": fields, "pack": pack_name,
        "results": results,
        "skipped_items": sum(1 for r in results if r["status"] == "skipped"),
        "unselected": sum(1 for r in results if r["status"] == "unselected"),
    })


async def h_char_summary(plugin) -> dict:
    """角色速览：入库日期 / 首次与最近被抽 / 被抽次数 / 立绘数 / 平均生成耗时。

    入库日期读条目 added_at（v0.31.0 起新建条目才写，种子卷旧条目为空）；
    其余来自 draws / portraits 表。
    """
    body = await _body()
    cid = str(body.get("id") or _q("id", "") or "").strip()
    if not cid:
        return err("缺少角色 id")
    entry = pool.find_entry(pool.load_packs(_pools_dir(plugin), logger), cid)
    if entry is None:
        return err(f"角色库里找不到「{cid}」")
    summary = plugin._store.char_summary(cid) if plugin._store else {}
    out = {
        "added_at": str(entry.get("added_at") or ""),
        "tier": str(entry.get("tier") or ""),
        "avatar": str(entry.get("avatar") or ""),
        "portrait_count": int(summary.get("portrait_count") or 0),
        "portrait_avg_ms": int(summary.get("portrait_avg_ms") or 0),
        "first_draw": str(summary.get("first_draw") or ""),
        "last_draw": str(summary.get("last_draw") or ""),
        "draw_count": int(summary.get("draw_count") or 0),
    }
    if out["avatar"]:
        fp = _safe_data_file(plugin, out["avatar"])
        out["thumb"] = _thumb_data_url(fp, 240) if fp else None
    return ok(out)


# ---------- 角色头像（v0.31.0）：上传 / 从已有图裁取 / 工作流生成 / 批量 ----------

def _avatar_abs(plugin, cid: str) -> Path:
    return Path(plugin._data_dir) / avatars.AVATAR_DIR / (
        avatars.safe_avatar_name(cid) + ".png")


async def h_avatar_set(plugin) -> dict:
    """设置头像：file 必须是插件数据目录内的图片（上传产物 / 立绘 / 参考图），
    裁成方形 512 存 avatars/<id>.png 并写条目 avatar 字段。"""
    body = await _body()
    cid = str(body.get("id") or "").strip()
    file = str(body.get("file") or "").strip()
    if not cid or not file:
        return err("缺少 id 或 file")
    src = _safe_data_file(plugin, file)
    if src is None:
        return err("图片不可用：必须是插件数据目录内的有效文件")
    dst = _avatar_abs(plugin, cid)
    try:
        avatars.crop_square(src, dst)
    except Exception as exc:
        return err(f"头像裁剪失败：{exc.__class__.__name__}: {exc}")
    rel = avatars.avatar_rel(cid)

    def mutate(_e, raw):
        raw["avatar"] = rel

    pack = _set_entry_field(plugin, cid, mutate)
    if pack is None:
        return err("角色条目不存在")
    return ok({"avatar": rel, "thumb": _thumb_data_url(dst, 240),
               "width": avatars.AVATAR_SIDE, "height": avatars.AVATAR_SIDE})


async def h_avatar_clear(plugin) -> dict:
    """移除头像引用（文件保留在 avatars/，再次生成会覆盖）。"""
    body = await _body()
    cid = str(body.get("id") or "").strip()
    if not cid:
        return err("缺少角色 id")

    def mutate(_e, raw):
        raw.pop("avatar", None)

    pack = _set_entry_field(plugin, cid, mutate)
    if pack is None:
        return err("角色条目不存在")
    return ok({"pack": pack})


async def generate_avatar_for(plugin, entry: dict, workflow: str = "",
                              mode: str = "", ref: str = "",
                              apply: bool = True, progress=None) -> tuple:
    """生成单个角色头像并落盘（单发 job 与批量队列共用），返回 (rel, w, h)。

    v0.42.0 三条口径（工坊「生成头像」弹窗）：
    - `mode="i2i"` 强制图生图，`ref` 指定图源（空则自动挑主参考 / 出卡源）；
      `mode="t2i"` 强制文生图；空 = 沿用条目画法。
    - `apply=False` 产物落到 `avatars/_pending_<cid>_<ts>.png` 且**不写条目**，
      由前端预览后决定要不要调 /pools/avatar_set 替换（结果可选是否替换）。
    - 批量队列始终 apply=True（没有预览环节）。
    v0.66.0：`progress` 透传 generate_portrait——萌绘忙排队等待的状态上报
    （单发 job 写 queue_note，批量头像走 AvatarRunner 自己的进度展示）。
    """
    cid = str(entry.get("id") or "").strip()
    if not cid:
        raise RuntimeError("条目缺 id")
    cfg = plugin._draw_cfg()
    # v0.59.0：头像直接按方形出图（不再竖图生成后裁方）。读 avatar_size 配置，
    # 文生图覆盖 draw_width/draw_height；图生图靠下面 effective_entry 的 width/height。
    avatar_side = avatars.avatar_gen_size(cfg)
    cfg["draw_width"] = avatar_side
    cfg["draw_height"] = avatar_side
    data_dir = str(plugin._data_dir or "")
    want_i2i = str(mode or "").strip().lower() == "i2i"
    want_t2i = str(mode or "").strip().lower() == "t2i"
    prompt = ""
    use_entry = entry
    st = entry.get("strategy") or {}
    # 图生图：条目本身是 img2img，或本次在弹窗里显式选了「图生图」
    if not want_t2i and (want_i2i
                         or str(entry.get("strategy_type") or "base") == "img2img"):
        gen = draw.gen_refs(st, data_dir)
        picked = draw._ref_path(str(ref), data_dir) if str(ref or "").strip() else ""
        if picked and picked not in gen:
            gen.insert(0, picked)
        if not gen:
            fallback = (draw.explicit_ref(st, data_dir)
                        or draw.draw_source(entry, data_dir))
            if fallback:
                gen.insert(0, fallback)
        if gen:
            use_entry = draw.effective_entry(
                entry, {"strategy_type": "img2img", "ref": gen[0], "refs": gen,
                        "width": avatar_side, "height": avatar_side})
            prompt = avatars.I2I_INSTRUCTION
        elif want_i2i:
            raise RuntimeError(
                "图生图生成头像需要先选一张图源（主参考 / 出卡源 / 立绘）")
    if not prompt:
        # 强制文生图：把 img2img 条目临时改成 base，否则 generate_portrait
        # 会按 strategy_type 走 comfyui_img2img 并把参考图喂进去
        if want_t2i and str(use_entry.get("strategy_type") or "") == "img2img":
            use_entry = draw.effective_entry(use_entry, {"strategy_type": "base"})
        style = prompt_gen.detect_t2i_style(
            plugin.context, prompt_gen.effective_workflow(use_entry, cfg))
        prompt = avatars.build_avatar_prompt(use_entry, style)
    wf = str(workflow or "").strip()
    if wf:
        use_entry = draw.effective_entry(
            use_entry, {"workflow": wf, "img2img_workflow": wf})
    seed = int(time.time() * 1000) % (2 ** 31)
    src, status, err, _dur = await draw.generate_portrait(
        plugin.context, cfg, use_entry, seed, _synthetic_event(), prompt=prompt,
        progress=progress)
    if src is None:
        raise RuntimeError(str(err or status or "萌绘生成失败"))
    if apply:
        dst = _avatar_abs(plugin, cid)
        rel = avatars.avatar_rel(cid)
    else:
        stamp = int(time.time() * 1000)
        rel = (f"{avatars.AVATAR_DIR}/_pending_"
               f"{avatars.safe_avatar_name(cid)}_{stamp}.png")
        dst = Path(plugin._data_dir) / rel
    # v0.59.0：方形产物直接缩放落盘（不裁）；工作流若忽略尺寸仍按参考图出竖图，
    # finalize_avatar 会回退偏上裁方保脸，两种口径都归一到 avatar_side。
    w, h = avatars.finalize_avatar(src, dst, avatar_side)
    if apply:
        def mutate(_e, raw):
            raw["avatar"] = rel

        _set_entry_field(plugin, cid, mutate)
    return rel, w, h


async def h_avatar_generate(plugin) -> dict:
    """单发头像生成：后台 job + 前端轮询 /jobs/status（kind=avatar）。

    v0.42.0：支持 mode=i2i|t2i、ref=指定图源、apply=false（只出候选不替换）。
    """
    body = await _body()
    cid = str(body.get("id") or "").strip()
    if not cid:
        return err("缺少角色 id")
    entry = pool.find_entry(pool.load_packs(_pools_dir(plugin), logger), cid)
    if entry is None:
        return err(f"角色库里找不到「{cid}」")
    workflow = str(body.get("workflow") or "").strip()
    mode = str(body.get("mode") or "").strip().lower()
    if mode not in ("", "i2i", "t2i"):
        return err("mode 只能是 i2i / t2i")
    ref = str(body.get("ref") or "").strip()
    apply = body.get("apply", True) is not False
    job_id = f"avatar:{cid}:{int(time.time() * 1000)}"
    plugin._jobs[job_id] = {"status": "queued", "kind": "avatar", "char_id": cid,
                            "entry_label": pool.entry_label(entry), "src_path": "",
                            "created": time.time()}
    _prune_jobs(plugin)
    # v0.34.0：头像生成同样进出图串行队列（与生成立绘共用，互不并发）
    pos = _draw_queue(plugin).enqueue(
        job_id, functools.partial(_run_avatar_job, plugin, job_id, entry,
                                  workflow, mode, ref, apply))
    return ok({"job_id": job_id, "label": pool.entry_label(entry),
               "queued": True, "queue_pos": pos,
               "mode": mode or "auto", "applied": apply})


async def h_avatar_discard(plugin) -> dict:
    """丢弃未采用的头像候选（只清 avatars/_pending_*，绝不碰正式头像）。"""
    body = await _body()
    rel = str(body.get("file") or "").strip()
    if not rel:
        return ok({"removed": 0})
    p = Path(rel)
    if p.parent.as_posix() != avatars.AVATAR_DIR \
            or not p.name.startswith("_pending_"):
        return err("只能丢弃本次生成的候选文件")
    fp = Path(plugin._data_dir) / avatars.AVATAR_DIR / p.name
    if not fp.is_file():
        return ok({"removed": 0})
    try:
        fp.unlink()
    except OSError as exc:
        return err(f"清理候选文件失败：{exc}")
    return ok({"removed": 1})


def heal_avatar_pointers(plugin) -> dict:
    """头像指针自愈（v0.67.2，启动时跑一次）。

    v0.67.0 的跨卷移动把条目上的 avatar 指针丢了（文件 avatars/<id>.png 本来
    就在磁盘上，命名按 char_id 确定）。这里扫描全部卷：avatar 为空但标准路径
    文件存在的条目，原位补回指针。幂等，只在有修补时写盘；文件不存在 /
    指针仍在的条目一律不动。
    """
    healed, changed_packs = 0, 0
    data_root = Path(plugin._data_dir)
    for pack in pool.load_packs(_pools_dir(plugin), logger):
        loaded = _load_pack_file(plugin, pack["pack"])
        if loaded is None:
            continue
        path, data = loaded
        entries = data.get("entries") if isinstance(data.get("entries"), list) else []
        changed = False
        for raw in entries:
            if not isinstance(raw, dict) or str(raw.get("avatar") or "").strip():
                continue   # 指针还在的条目一律不动
            cid = str(raw.get("id") or "").strip()
            if not cid:
                continue
            rel = avatars.avatar_rel(cid)
            if (data_root / rel).is_file():
                raw["avatar"] = rel
                changed = True
                healed += 1
        if changed:
            _json_save(path, data)
            changed_packs += 1
    if healed:
        logger.info(f"[{PLUGIN_NAME}] 头像指针自愈：补回 {healed} 个条目"
                    f"（{changed_packs} 个卷落盘）")
    return {"healed": healed, "packs": changed_packs}


async def _run_avatar_job(plugin, job_id: str, entry: dict, workflow: str,
                          mode: str = "", ref: str = "",
                          apply: bool = True) -> None:
    job = plugin._jobs.get(job_id, {})
    job["status"] = "running"   # v0.34.0：worker 真正开跑时才置 running
    t0 = time.monotonic()
    try:
        rel, w, h = await generate_avatar_for(
            plugin, entry, workflow=workflow, mode=mode, ref=ref, apply=apply,
            progress=lambda note: job.update({"queue_note": str(note)}))
        fp = _safe_data_file(plugin, rel)
        job.update({"status": "ok", "avatar": rel, "width": w, "height": h,
                    "thumb": _thumb_data_url(fp, 240) if fp else None,
                    "applied": bool(apply),
                    "pending": "" if apply else rel,
                    "duration_ms": int((time.monotonic() - t0) * 1000)})
    except Exception as exc:
        job.update({"status": "error", "error": str(exc)[:200],
                    "duration_ms": int((time.monotonic() - t0) * 1000)})
    # v0.87.3：头像任务也进任务记录——此前失败只在内存 error，重启即丢
    if plugin._store:
        plugin._store.log_job(
            str(entry.get("id") or ""), plugin._today(), "avatar",
            str(job.get("status") or "error"), "workshop", "avatar", 0,
            str(job.get("error") or ""), int(job.get("duration_ms") or 0),
            str(job.get("avatar") or job.get("pending") or ""),
            kind="avatar", job_id=job_id)
    plugin._jobs[job_id] = job


def _avatar_runner(plugin):
    r = getattr(plugin, "_avatar_runner", None)
    if r is None:
        r = avatars.AvatarRunner()
        plugin._avatar_runner = r
    return r


def _avatar_batch_plan(plugin, overwrite=None) -> dict:
    """批量头像候选计划（v0.49.0 / v0.50.1）。

    用户口径（v0.49.0）：批量头像 = 以角色的**图生图参考图**为基准生成头像
    特写，产物直接覆盖原头像（不再二次确认）；**没有参考图的角色一律跳过**，
    不再像旧版那样回落文生图（批量重画容易把角色画歪，用户明确要求跳过）。

    v0.50.1：`overwrite` 为 None 时读配置 `avatar_batch_overwrite`（默认开）。
    关掉后**已有头像的角色也跳过**（只补空缺），跳过的分两拨返回，前端统计
    能清楚看出「因已有头像跳过」和「因无参考图跳过」各多少。

    返回 {"total", "targets": [{"entry", "has_avatar"}], "skipped": [entry],
          "skipped_avatar": [entry], "overwrite", "overwrite_cfg"}；
    `overwrite` = targets 里已有可用头像文件的人数。
    """
    data_dir = str(plugin._data_dir or "")
    if overwrite is None:
        overwrite = bool(plugin._cfg("avatar_batch_overwrite", True))
    seen = set()
    entries = []
    for pack in pool.load_packs(_pools_dir(plugin), logger):
        if not bool(pack.get("enabled", True)):
            continue
        for raw in pack["entries"]:
            e = pool.normalize_entry(raw, pack["pack"])
            if e is None or e["id"] in seen:
                continue
            seen.add(e["id"])
            entries.append(e)
    targets, skipped = avatars.split_batch_targets(
        entries, lambda e: draw.has_gen_refs(e, data_dir))
    for t in targets:
        t["has_avatar"] = _safe_data_file(
            plugin, t["entry"].get("avatar")) is not None
    skipped_avatar = []
    if not overwrite:
        skipped_avatar = [t["entry"] for t in targets if t["has_avatar"]]
        targets = [t for t in targets if not t["has_avatar"]]
    return {"total": len(entries), "targets": targets, "skipped": skipped,
            "skipped_avatar": skipped_avatar,
            "overwrite": sum(1 for t in targets if t["has_avatar"]),
            "overwrite_cfg": bool(overwrite)}


def _avatar_batch_preview(plan: dict, limit: int = 300) -> dict:
    """计划 → 前端预览（统计 + 清单 + 跳过文本）。纯组装，方便直测。"""

    def label(e: dict) -> str:
        name = str(e.get("name") or "").strip() or str(e.get("id") or "")
        series = str(e.get("series") or "").strip()
        return f"{name}（{series}）" if series else name

    items = [{
        "id": str(t["entry"].get("id") or ""),
        "name": str(t["entry"].get("name") or ""),
        "series": str(t["entry"].get("series") or ""),
        "has_avatar": bool(t["has_avatar"]),
    } for t in plan["targets"]]
    skipped = [label(e) for e in plan["skipped"]]
    skipped_av = [label(e) for e in (plan.get("skipped_avatar") or [])]
    return {
        "total": int(plan["total"]),
        "with_refs": len(items),
        "overwrite": int(plan["overwrite"]),
        "overwrite_cfg": bool(plan.get("overwrite_cfg", True)),
        "skipped": len(skipped),
        "skipped_text": "、".join(skipped[:20]) + ("…" if len(skipped) > 20 else ""),
        "skipped_avatar": len(skipped_av),
        "skipped_avatar_text": ("、".join(skipped_av[:20])
                               + ("…" if len(skipped_av) > 20 else "")),
        "items": items[:limit],
        "truncated": len(items) > limit,
    }


async def h_avatars_batch_preview(plugin) -> dict:
    """批量头像预览（v0.49.0 / v0.50.1）：将生成 / 覆盖 / 两类跳过 / 总角色数。

    body 可选 `overwrite`（bool）：不带则用配置 `avatar_batch_overwrite`；
    预览弹窗里按次勾选时前端会显式带上。
    """
    body = await _body()
    ov = body.get("overwrite")
    plan = _avatar_batch_plan(plugin, None if ov is None else bool(ov))
    return ok(_avatar_batch_preview(plan))


async def h_avatars_batch(plugin) -> dict:
    """批量生成头像：串行后台队列，无参考图的角色跳过。

    body（都可选）：`ids` 限定角色子集；`overwrite` 覆盖已有头像与否
    （不带则用配置 `avatar_batch_overwrite`，默认覆盖）；`workflow` 指定工作流。
    """
    body = await _body()
    workflow = str(body.get("workflow") or "").strip()
    ids = body.get("ids")
    id_sel = ({str(x).strip() for x in ids if str(x or "").strip()}
              if isinstance(ids, list) else set())
    ov = body.get("overwrite")
    plan = _avatar_batch_plan(plugin, None if ov is None else bool(ov))
    targets = [t for t in plan["targets"]
               if not id_sel or str(t["entry"].get("id")) in id_sel]
    entries = [t["entry"] for t in targets]
    if not entries:
        if not plan["targets"]:
            if plan["skipped_avatar"]:
                note = ("批次里没有需要生成的角色：已有头像的都跳过了"
                        "（想重画就勾上「覆盖已有头像」）")
            else:
                note = ("没有可生成的角色：批量头像只处理有参考图的角色，"
                        "没有参考图的会跳过（先去「参考图」给角色上传并设为生成源）")
        else:
            note = "筛选后没有需要生成的角色"
        return ok({"total": 0, "note": note,
                   "skipped": len(plan["skipped"]),
                   "skipped_avatar": len(plan["skipped_avatar"]),
                   "with_refs": len(plan["targets"])})
    over = sum(1 for t in targets if t["has_avatar"])
    n = _avatar_runner(plugin).start(plugin, entries, workflow=workflow,
                                    overwrite=over)
    if n < 0:
        return err("批量头像已在运行中")
    return ok({"total": n, "overwrite": over,
               "skipped": len(plan["skipped"]),
               "skipped_avatar": len(plan["skipped_avatar"]),
               "with_refs": len(plan["targets"])})


async def h_avatars_thumbs(plugin) -> dict:
    """角色头像墙缩略（v0.49.0）：id → data URL（160px JPEG，走 mtime 缓存）。

    单独成端点而不是塞进 `/pools`：头像墙是可选视图，全量头像 data URL 会把
    每次角色库刷新都撑大（几百个角色就是几 MB）。
    """
    thumbs: dict = {}
    for pack in pool.load_packs(_pools_dir(plugin), logger):
        for raw in pack["entries"]:
            e = pool.normalize_entry(raw, pack["pack"])
            if e is None or e["id"] in thumbs:
                continue
            fp = _safe_data_file(plugin, e.get("avatar"))
            if fp is None:
                continue
            url = _thumb_cached(str(fp), 160)
            if url:
                thumbs[e["id"]] = url
    return ok({"thumbs": thumbs})


async def h_avatars_list(plugin) -> dict:
    """头像图库（v0.86.0）：枚举 avatars/ 下所有已生成头像，含未采用的候选。

    根因修复：此前候选头像（``_pending_<id>_<ts>.png``）只是磁盘孤儿文件，
    引用仅活在内存 job / 前端 ref 里，关弹窗还会主动删文件，刷新后彻底找不到。
    现在生成产物一律留在磁盘，本接口按目录扫描 → 任何一张都能在图库里找回、
    设为当前头像。正式头像（``<id>.png``）也一并列出，带 `is_current` 标记。

    只读：不写库、不删文件。缩略走 `_thumb_cached` 的 mtime 缓存，不重复编码。
    """
    root = Path(plugin._data_dir) / avatars.AVATAR_DIR
    if not root.is_dir():
        return ok({"items": [], "total": 0})

    # id → 角色展示名：用于候选文件反查归属（safe_avatar_name 是单向映射，
    # 只能靠遍历角色表比对归一化后的名字，不能从文件名反推原始 id）
    safe_to_entry: dict = {}
    for pack in pool.load_packs(_pools_dir(plugin), logger):
        for raw in pack["entries"]:
            e = pool.normalize_entry(raw, pack["pack"])
            if e is None:
                continue
            safe_to_entry.setdefault(
                avatars.safe_avatar_name(e["id"]),
                {"id": e["id"], "name": pool.entry_label(e)})

    current: set = set()
    for pack in pool.load_packs(_pools_dir(plugin), logger):
        for raw in pack["entries"]:
            e = pool.normalize_entry(raw, pack["pack"])
            if e is not None and e.get("avatar"):
                cur = Path(str(e["avatar"])).name
                if cur:
                    current.add(cur)

    items = []
    for fp in root.iterdir():
        if not fp.is_file() or fp.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
            continue
        name = fp.name
        pending = name.startswith("_pending_")
        stem = name[len("_pending_"):] if pending else fp.stem
        # 候选名形如 _pending_<safe>_<毫秒>，正式名形如 <safe>
        safe = stem.rsplit("_", 1)[0] if pending and "_" in stem else stem
        owner = safe_to_entry.get(safe, {})
        rel = f"{avatars.AVATAR_DIR}/{name}"
        url = _thumb_cached(str(fp), 420)
        if not url:
            continue
        try:
            mtime = fp.stat().st_mtime
        except OSError:
            mtime = 0
        items.append({
            "file": rel, "name": name, "thumb": url,
            "char_id": owner.get("id", ""), "char_name": owner.get("name", ""),
            "pending": pending, "is_current": name in current,
            "mtime": mtime,
            "size": fp.stat().st_size if fp.is_file() else 0,
        })
    items.sort(key=lambda x: (not x["is_current"], -x["mtime"], x["name"]))
    return ok({"items": items, "total": len(items),
               "note": "候选头像已持久保存；刷新页面或关闭弹窗都不会丢失"})


async def h_avatars_batch_status(plugin) -> dict:
    runner = _avatar_runner(plugin)
    return ok(runner.snapshot())


async def h_avatars_batch_stop(plugin) -> dict:
    running = _avatar_runner(plugin).stop()
    return ok({"stopped": True, "was_running": bool(running)})


def register(plugin) -> None:
    # v0.43.0：挂自定义素材 provider。用「读内存缓存」的 lambda 而不是读盘函数，
    # 因为 prompt_gen 每次出图都会问一次；保存 handler 里 reload 换掉缓存即可。
    try:
        reload_presets(plugin)
        prompt_gen.set_custom_presets(lambda: _PRESETS_CACHE)
    except Exception:
        logger.warning(f"[{PLUGIN_NAME}] 自定义素材 provider 挂载失败\n"
                       f"{traceback.format_exc()}")
    # v0.25.0：读路径已切新表，写 JSON 后必须同步，否则会出现「改完看不到」
    # v0.69.0：真源切 DB——写入直接 save_pack_data，不再经过 JSON 文件
    try:
        store_obj = getattr(plugin, "_store", None)
        set_pack_sync(getattr(store_obj, "sync_pack_file", None)
                      if store_obj is not None else None)
        set_pack_save(getattr(store_obj, "save_pack_data", None)
                      if store_obj is not None else None)
    except Exception:
        logger.warning(f"[{PLUGIN_NAME}] 卷写入钩子设置失败\n"
                       f"{traceback.format_exc()}")
    routes = [
        ("/pools", h_pools, ["GET"]),
        ("/works", h_works, ["GET"]),
        ("/works/migrate", h_works_migrate, ["POST"]),
        ("/workflows", h_workflows, ["GET"]),
        ("/llm_providers", h_llm_providers, ["GET"]),
        ("/themes", h_themes, ["GET"]),
        # v0.43.0：素材库（主题 / 模板 / 场景 / 维度词表）读 + 整体写
        ("/presets", h_presets_get, ["GET"]),
        ("/presets", h_presets_set, ["POST"]),
        ("/prompt/preview", h_prompt_preview, ["POST"]),
        # v0.38.0：AI 画师模式——不经预设维度池，LLM 以画师身份整体创作
        ("/prompt/artist", h_prompt_artist, ["POST"]),
        ("/prompt/pools", h_prompt_pools, ["GET"]),
        ("/works/discover", h_works_discover, ["POST"]),
        ("/works/discover_add", h_works_discover_add, ["POST"]),
        ("/batch/preview", h_batch_preview, ["POST"]),
        # v0.28.3：预览里给单个角色重新随机主题
        ("/batch/reroll", h_batch_reroll, ["POST"]),
        ("/batch/start", h_batch_start, ["POST"]),
        ("/batch/status", h_batch_status, ["GET", "POST"]),
        ("/batch/stop", h_batch_stop, ["POST"]),
        # v0.32.1：详情页单角色补齐配额（与列表页批量共用队列）
        ("/batch/char_start", h_batch_char_start, ["POST"]),
        # v0.32.2：补齐配额预览（逐张主题序列，弹窗可换随机后确认）
        ("/batch/char_preview", h_batch_char_preview, ["POST"]),
        ("/pools/save_entry", h_save_entry, ["POST"]),
        # v0.68.0：类型注册表管理（卷收敛后 卷=类型，可自定义添加）
        ("/categories", h_categories, ["GET", "POST"]),
        ("/categories/add", h_category_add, ["POST"]),
        ("/categories/rename", h_category_rename, ["POST"]),
        ("/categories/delete", h_category_delete, ["POST"]),
        ("/pools/import", h_import_pack, ["POST"]),
        ("/pools/export", h_export_pack, ["GET", "POST"]),
        # v0.29.0：角色详情页印象语——只改 quote/quotes 的轻量保存 + 逐句校对
        ("/pools/quote_save", h_quote_save, ["POST"]),
        ("/quote_check", h_quote_check, ["POST"]),
        # v0.29.2：联网检索可用性自检（详情页印象语卡常驻显示，失败早知道）
        ("/websearch/status", h_websearch_status, ["GET"]),
        # v0.31.0：角色资料 / 评级 / 首次日期 / 头像（详情页「资料」页签）
        ("/pools/profile_save", h_profile_save, ["POST"]),
        ("/pools/profile_gen", h_profile_gen, ["POST"]),
        # v0.44.0：角色资料导入（离线灌档案：预览 + 执行，维度开关 / 覆盖或跳过）
        ("/pools/profile_import/preview", h_profile_import_preview, ["POST"]),
        ("/pools/profile_import", h_profile_import, ["POST"]),
        ("/char/summary", h_char_summary, ["GET", "POST"]),
        ("/pools/avatar_set", h_avatar_set, ["POST"]),
        ("/pools/avatar_clear", h_avatar_clear, ["POST"]),
        ("/avatar/generate", h_avatar_generate, ["POST"]),
        ("/avatar/discard", h_avatar_discard, ["POST"]),
        # v0.49.0：批量头像改「预览制」——统计 + 只收有参考图的角色；
        # 头像墙（可选视图）单独拉缩略，不塞进 /pools
        ("/avatars/batch_preview", h_avatars_batch_preview, ["GET", "POST"]),
        ("/avatars/list", h_avatars_list, ["GET", "POST"]),
        ("/avatars/thumbs", h_avatars_thumbs, ["GET", "POST"]),
        ("/avatars/batch", h_avatars_batch, ["POST"]),
        ("/avatars/batch_status", h_avatars_batch_status, ["GET", "POST"]),
        ("/avatars/batch_stop", h_avatars_batch_stop, ["POST"]),
        ("/pools/duplicates", h_duplicates, ["GET", "POST"]),
        ("/pools/dedupe", h_dedupe, ["POST"]),
        ("/relational/status", h_relational_status, ["GET", "POST"]),
        # v0.27.0：回收站（删除的文件先落 data/_trash，可查看 / 还原 / 清空）
        ("/trash/list", h_trash_list, ["GET", "POST"]),
        ("/trash/restore", h_trash_restore, ["POST"]),
        ("/trash/purge", h_trash_purge, ["POST"]),
        ("/pools/delete_entry", h_delete_entry, ["POST"]),
        ("/pools/set_verified", h_set_verified, ["POST"]),
        ("/portraits/index", h_portraits_index, ["GET"]),
        ("/portraits/list", h_portraits_list, ["GET", "POST"]),
        ("/portraits/delete", h_portrait_delete, ["POST"]),
        # v0.21.0：软删除的恢复 / 彻底删除
        ("/portraits/restore", h_portrait_restore, ["POST"]),
        ("/portraits/set_active", h_portraits_set_active, ["POST"]),
        ("/portraits/delete_hard", h_portrait_delete_hard, ["POST"]),
        # v0.9.1：真·移动语义的互转（旧 /refs/bind 保留给上传/外部调用）
        ("/portraits/move_to_ref", h_portrait_move_to_ref, ["POST"]),
        ("/refs/move_to_portrait", h_ref_move_to_portrait, ["POST"]),
        ("/refs/upload", h_refs_upload, ["POST"]),
        # v0.56.0：全局参考图库（角色替换的画布，与角色 refs 身份来源分开）
        ("/global_refs/list", h_global_refs_list, ["GET", "POST"]),
        ("/global_refs/upload", h_global_refs_upload, ["POST"]),
        ("/global_refs/note", h_global_refs_note, ["POST"]),
        ("/global_refs/delete", h_global_refs_delete, ["POST"]),
        # v0.72.0：衣柜（角色试穿，衣服图管理 + 编辑指令 + AI 扩写）
        ("/wardrobe/list", h_wardrobe_list, ["GET", "POST"]),
        ("/wardrobe/upload", h_wardrobe_upload, ["POST"]),
        ("/wardrobe/update", h_wardrobe_update, ["POST"]),
        ("/wardrobe/delete", h_wardrobe_delete, ["POST"]),
        ("/wardrobe/prompt", h_wardrobe_prompt, ["POST"]),
        ("/wardrobe/expand", h_wardrobe_expand, ["POST"]),
        ("/refs/list", h_refs_list, ["GET", "POST"]),
        ("/refs/orphans", h_refs_orphans, ["GET", "POST"]),
        ("/refs/orphan_delete", h_refs_orphan_delete, ["POST"]),
        ("/refs/set_draw_source", h_refs_set_draw_source, ["POST"]),
        ("/image/data", h_image_data, ["GET", "POST"]),
        ("/image/name", h_image_name, ["GET", "POST"]),
        ("/refs/bind", h_refs_bind, ["POST"]),
        ("/refs/unbind", h_refs_unbind, ["POST"]),
        # v0.65.0：参考图软删除（与立绘同款停用 / 启用口径）
        ("/refs/disable", h_refs_disable, ["POST"]),
        ("/refs/enable", h_refs_enable, ["POST"]),
        ("/refs/delete_hard", h_refs_delete_hard, ["POST"]),
        ("/pools/set_cover", h_set_cover, ["POST"]),
        ("/works/set_cover", h_works_set_cover, ["POST"]),
        ("/jobs/start", h_job_start, ["POST"]),
        ("/jobs/status", h_job_status, ["GET", "POST"]),
        # v0.34.2：全局出图队列快照（顶部指示器 + 队列面板）
        ("/queue/list", h_queue_list, ["GET", "POST"]),
        ("/jobs/archive", h_job_archive, ["POST"]),
        ("/jobs/to_ref", h_job_to_ref, ["POST"]),
        # v0.73.0：角色试穿成果图库（不自动进立绘，确认后再转）
        ("/tryon/list", h_tryon_list, ["GET", "POST"]),
        ("/tryon/save", h_tryon_save, ["POST"]),
        ("/tryon/update", h_tryon_update, ["POST"]),
        ("/tryon/delete", h_tryon_delete, ["POST"]),
        ("/tryon/to_portrait", h_tryon_to_portrait, ["POST"]),
        ("/records/draws", h_records_draws, ["GET", "POST"]),
        ("/records/jobs", h_records_jobs, ["GET", "POST"]),
        ("/records/stats", h_records_stats, ["GET", "POST"]),
        # v0.9.0：独立页签各自的数据出口（旧三条路由保留给老页面/外部调用）
        ("/records", h_records, ["GET", "POST"]),
        ("/records/detail", h_record_detail, ["GET", "POST"]),
        ("/records/events", h_record_events, ["GET", "POST"]),
        ("/stats", h_stats, ["GET", "POST"]),
        ("/users", h_users, ["GET", "POST"]),
        ("/user", h_user, ["GET", "POST"]),
        ("/user/avatar", h_user_avatar, ["GET", "POST"]),
        # v0.54.0：QQ 群头像（记录页 / 总览按群展示；只做 QQ 平台）
        ("/group/avatar", h_group_avatar, ["GET", "POST"]),
        # v0.54.3：群名补全（老记录群名空 → 问适配器并写回库）
        ("/groups/names", h_groups_names, ["GET", "POST"]),
        ("/filters", h_filter_options, ["GET"]),
        ("/debug/state", h_debug_state, ["GET", "POST"]),
        ("/debug/history", h_debug_history, ["GET", "POST"]),
        ("/debug/simulate", h_debug_simulate, ["POST"]),
        ("/debug/rerender", h_debug_rerender, ["POST"]),
        ("/debug/card", h_card_debug, ["POST"]),
        ("/debug/clear_draws", h_debug_clear_draws, ["POST"]),
        ("/debug/force_reroll", h_debug_force_reroll, ["POST"]),
        ("/debug/reset_char_day", h_debug_reset_char_day, ["POST"]),
        ("/debug/clear_portraits", h_debug_clear_portraits, ["POST"]),
        ("/group_pools", h_group_pools_get, ["GET"]),
        ("/group_pools", h_group_pools_set, ["POST"]),
        ("/config", h_config_get, ["GET"]),
        ("/config", h_config_set, ["POST"]),
        ("/quote_gen", h_quote_gen, ["POST"]),
        ("/ui_state", h_ui_state_get, ["GET"]),
        ("/ui_state", h_ui_state_set, ["POST"]),
        ("/overview", h_overview, ["GET", "POST"]),
    ]
    for path, fn, methods in routes:
        plugin.context.register_web_api(
            f"{ROUTE_PREFIX}{path}",
            _bind(plugin, fn),
            methods,
            f"MoeWaifu {path}",
        )
    logger.info(f"[{PLUGIN_NAME}] 已注册 {len(routes)} 条工坊路由")


def _bind(plugin, fn):
    """把 fn(plugin) 绑定成 AstrBot 可直接调用的无参协程（异常转 err 信封）。"""

    async def handler():
        try:
            return await fn(plugin)
        except Exception as e:
            logger.exception(f"[{PLUGIN_NAME}] {fn.__name__} 处理异常")
            return err(f"{fn.__name__} 失败: {e}")

    handler.__name__ = f"moe_waifu_{fn.__name__}"
    return handler

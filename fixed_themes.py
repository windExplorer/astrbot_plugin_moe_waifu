# -*- coding: utf-8 -*-
"""萌萌今日老婆 · 固定主题库（v0.84.0 起 40 套细化版）。

主题真源是同目录的 ``fixed_themes.json``（用户 2026-12-04 提供的「细化版
40 主题」），本模块只负责加载与纯函数查询——改主题直接改 JSON 即可，
不用动 Python，也不改磁盘上的输出图引用。

口径不变：
- 按角色随机抽、一轮内不重复；40 套用完后才回退旧版 52 条随机池。
- 已用主题只认启用中立绘的 ``portraits.theme``（``fx_`` 前缀），停用 / 删除不算。
- 每套主题的 ``lighting_kw / props_kw / camera_kw / detail_kw`` 是自由文本，
  由 ``prompt_gen`` 拼进提示词（维度池子串命中机制管不了这些细描述）。
"""
from __future__ import annotations

import json
from pathlib import Path

_DATA_PATH = Path(__file__).with_name("fixed_themes.json")


def _load() -> tuple:
    try:
        payload = json.loads(_DATA_PATH.read_text(encoding="utf-8"))
        rows = payload.get("themes") if isinstance(payload, dict) else None
        if isinstance(rows, list) and rows:
            return tuple(row for row in rows if isinstance(row, dict))
    except Exception:
        pass
    return ()


THEMES = _load()

# 自由文本键：这些是给模型读的描述，不参与维度池子串命中
_DETAIL_KEYS = ("lighting_kw", "props_kw", "camera_kw", "detail_kw")


def ids() -> list:
    """固定主题 id 列表（顺序即展示 / 编号顺序；抽取时另行洗牌）。"""
    return [str(t.get("id") or "") for t in THEMES if t.get("id")]


def get(theme_id: str) -> dict | None:
    tid = str(theme_id or "").strip()
    return next((t for t in THEMES if str(t.get("id") or "") == tid), None)


def labels() -> dict:
    return {str(t.get("id") or ""): str(t.get("label") or "")
            for t in THEMES if t.get("id")}


def detail_text(theme_or_id) -> str:
    """把细化描述拼成一段自然语言，交给 prompt_gen 并入提示词。

    重复调用同输入恒定；顺序固定，JSON 里改文案即可生效。
    """
    theme = theme_or_id if isinstance(theme_or_id, dict) else get(theme_or_id)
    if not theme:
        return ""
    parts = []
    for key in _DETAIL_KEYS:
        for raw in (theme.get(key) or []):
            s = str(raw or "").strip().strip("。；;")
            if s:
                parts.append(s)
    return "，".join(parts)

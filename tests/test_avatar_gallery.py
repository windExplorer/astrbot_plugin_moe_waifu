# -*- coding: utf-8 -*-
"""v0.86.0 头像图库自检：生成过的头像刷新后仍可找回（可直接运行）。"""
import asyncio
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image  # noqa: E402

import webui_api as api  # noqa: E402

FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(name)
        print(f"FAIL: {name} {detail}")
    else:
        print(f"ok: {name}")


API = (Path(__file__).resolve().parent.parent / "webui_api.py").read_text(encoding="utf-8")
PAGE = (Path(__file__).resolve().parent.parent / "pages" / "waifu-console"
        / "index.html").read_text(encoding="utf-8")


def main():
    # 1) 后端：新增目录扫描端点 + 路由注册
    check("头像图库接口按目录枚举 avatars/", "async def h_avatars_list(" in API
          and "root.iterdir()" in API
          and 'f"{avatars.AVATAR_DIR}/{name}"' in API
          and '"pending": pending' in API
          and '"is_current": name in current' in API)
    check("头像图库路由已注册", '("/avatars/list", h_avatars_list' in API)

    # 2) 真跑：候选文件能被扫出来、标 pending、刷新等价（再次调用结果一致）
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "avatars"
        root.mkdir()
        Image.new("RGB", (64, 64), (200, 100, 50)).save(
            root / "_pending_charA_1700000000000.png")
        Image.new("RGB", (64, 64), (30, 120, 200)).save(root / "charB.png")

        class FakePlugin:
            _data_dir = Path(td)

        import shutil
        packs_dir = Path(td) / "data" / "packs"
        packs_dir.mkdir(parents=True, exist_ok=True)
        (packs_dir / "p.json").write_text(
            '{"name":"测试卷","entries":[{"id":"charA","name":"角色A"},'
            '{"id":"charB","name":"角色B","avatar":"avatars/charB.png"}]}',
            encoding="utf-8")

        def fake_pools_dir(plugin):
            return packs_dir

        old_pool_dir = api._pools_dir
        api._pools_dir = fake_pools_dir
        try:
            first = asyncio.run(api.h_avatars_list(FakePlugin()))["data"]
            second = asyncio.run(api.h_avatars_list(FakePlugin()))["data"]
        finally:
            api._pools_dir = old_pool_dir
        items = first["items"]
        by_name = {it["name"]: it for it in items}
        check("候选与正式头像都出现在图库", len(items) == 2, str(items))
        check("候选被正确标记 pending 且反查到角色",
              by_name.get("_pending_charA_1700000000000.png", {}).get("pending") is True
              and by_name.get("_pending_charA_1700000000000.png", {}).get("char_id") == "charA",
              str(by_name))
        check("正式头像标记 is_current",
              by_name.get("charB.png", {}).get("is_current") is True, str(by_name))
        check("刷新等价：两次扫描结果相同",
              first == second, "两次调用结果不一致")

    # 3) 前端：关弹窗不再丢弃、图库有头像分区、生成后进图库
    check("关闭弹窗不再自动 discard 候选",
          "Vue.watch(galAvatarGenOpen" in PAGE
          and "关弹窗不再删候选图" in PAGE
          and 'if (!open) { avatarGenResult.value = null; }' in PAGE)
    check("图库有头像图库分区与设为当前按钮",
          "头像图库" in PAGE and "galAvatars.length" in PAGE
          and "setGalAvatar(a)" in PAGE and "galAvatars: galAvatars" in PAGE)
    check("生成完成后候选立刻进图库",
          "loadGalAvatars();   // v0.86.0：候选已落盘" in PAGE
          and "if (k === \"library\") { loadGalAvatars(); }" in PAGE)
    # 显式「放弃这一次」仍保留手动删除能力
    check("显式放弃仍可删除候选",
          "async function discardAvatarResult(" in PAGE
          and 'apiPost("avatar/discard", { file: r.file })' in PAGE)

    if FAILURES:
        print(f"test_avatar_gallery: {len(FAILURES)} FAILED")
        sys.exit(1)
    print("test_avatar_gallery: ALL OK")


if __name__ == "__main__":
    main()

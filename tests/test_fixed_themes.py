# -*- coding: utf-8 -*-
"""v0.84.1 细化版 50 套主题自检（可直接运行，退出码即结论）。

守卫点：JSON 真源 50 套 / 字段齐全 / detail_kw 自由文本可拼；fx_ 不进手动下拉
与旧随机池；按角色随机不重复、已用套装避开（旧版主题的立绘不算占用）、
50 套耗尽回退旧版；预览 nonce 与实跑同盐；停用立绘不占套装（真库）。
"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import batch_fill as bf  # noqa: E402
import fixed_themes as ft  # noqa: E402
import prompt_gen as pg  # noqa: E402
import store as store_mod  # noqa: E402

FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(name)
        print(f"FAIL: {name} {detail}")
    else:
        print(f"ok: {name}")


def main():
    ids = ft.ids()
    check("固定主题恰好 50 套且 id 唯一",
          len(ids) == 50 and len(set(ids)) == 50
          and all(i.startswith("fx_") for i in ids))
    check("固定主题标签唯一",
          len({t["label"] for t in ft.THEMES}) == 50)

    # 细化版：JSON 里应有八类关键词 + 评级 / 风格族；长描述走自由文本通道
    keys = ("outfit_kw", "bg_kw", "pose_kw", "expression_kw", "lighting_kw",
            "props_kw", "camera_kw", "artstyle_kw", "detail_kw")
    miss = [f"{t['id']}.{k}" for t in ft.THEMES for k in keys if not (t.get(k) or [])]
    check("50 套主题的九类关键词齐全", not miss, str(miss[:6]))
    check("评级 / 风格族字段齐全",
          all(t.get("portrait_fit") in ("S", "A", "B", "C")
              and str(t.get("style_family") or "") for t in ft.THEMES))
    d1 = ft.detail_text("fx_01")
    check("细化自由文本可拼且含光线 / 细节",
          "清晨金色低角度逆光" in d1 and "发丝边缘透光金边" in d1
          and ft.detail_text("fx_00") == "" and ft.detail_text("不存在的") == "")
    th1 = ft.get("fx_01")
    picks1 = pg.pick_variations(123, th1)
    local1 = pg.build_local_instruction(
        {"id": "x", "name": "测试", "strategy_type": "img2img"},
        picks1, custom=ft.detail_text(th1), theme_id="fx_01")
    check("长描述直接落位维度且并入本地提示词",
          "米白色宽松粗针织毛衣" in picks1["outfit"]["zh"]
          and "法式水彩绘本" in picks1["artstyle"]["zh"]
          and "清晨金色低角度逆光" in local1)

    check("fx_ 不进手动下拉与旧随机池",
          pg.get_theme("fx_01") is not None
          and "fx_01" not in [t["id"] for t in pg.all_themes()]
          and "fx_01" not in pg.content_theme_ids()
          and "fx_01" not in bf.content_theme_ids())
    check("未知 fx_ 不崩", pg.get_theme("fx_99") is None)

    # —— 固定模式抽取 ——
    p5 = bf.plan_themes("c1", "salt", 5, mode="fixed")
    check("抽 5 套：5 个唯一 fx_ 主题",
          len(p5) == 5 and len(set(p5)) == 5 and all(i in ids for i in p5))
    check("同输入决定论 / 不同角色各自独立",
          bf.plan_themes("c1", "salt", 5, mode="fixed") == p5
          and bf.plan_themes("c2", "salt", 5, mode="fixed") != p5)
    salt2 = bf.char_salt("salt", "c1", 3)
    check("reroll nonce 换一组（预览 = 实跑同一套盐）",
          bf.plan_themes("c1", salt2, 5, mode="fixed") != p5
          and bf.plan_themes("c1", "salt", 5, mode="fixed") == p5)

    used10 = ids[:10]
    p10 = bf.plan_themes("c1", "salt", 10, used=used10, mode="fixed")
    check("已用 10 套 → 从剩余 40 套里抽，不重复",
          len(p10) == 10 and not set(p10) & set(used10) and len(set(p10)) == 10)

    # 关键口径：旧版生成的立绘主题不能把 50 套池子缩成 45 套
    legacy_used = [t for t in pg.content_theme_ids()[:5]]
    p_legacy = bf.plan_themes("c1", "salt", 5, used=legacy_used, mode="fixed")
    check("旧版主题不算占用固定套装（5 张仍从 50 套里抽）",
          len(p_legacy) == 5 and all(i in ids for i in p_legacy)
          and not set(p_legacy) & set(legacy_used))

    p55 = bf.plan_themes("c1", "salt", 55, mode="fixed")
    check("50 套用尽后剩余张数回退旧版随机模板",
          len(p55) == 55 and len(set(p55[:50])) == 50
          and set(p55[:50]) == set(ids)
          and all(i not in ids for i in p55[50:])
          and len(set(p55[50:])) == 5)

    # v0.85.0：按编号顺序批量——严格 fx_01 → fx_50，跳过该角色已用套装
    seq = bf.plan_themes("c1", "salt", 8, mode="order")
    check("顺序模式严格按 fx_01 → fx_08 推进",
          seq == ids[:8] and bf.plan_themes("c1", "salt", 8, mode="order") == seq)
    check("顺序模式不吃 nonce（换一个不改变顺序）",
          bf.plan_themes("c1", "salt2", 8, mode="order") == seq
          and bf.plan_themes("c2", "salt", 8, mode="order") == seq)
    used_mid = [ids[2], ids[5]]
    seq_used = bf.plan_themes("c1", "salt", 8, used=used_mid, mode="order")
    check("顺序模式跳过已用套装但保持相对顺序",
          [i for i in seq_used if i in ids] == [i for i in ids[:10] if i not in used_mid])
    seq_all = bf.plan_themes("c1", "salt", 55, mode="order")
    check("顺序模式 50 套用尽后回退旧池 5 张",
          len(seq_all) == 55 and seq_all[:50] == ids
          and all(i not in ids for i in seq_all[50:]))

    check("legacy 模式仍是旧池、不含 fx_",
          all(i in pg.content_theme_ids() for i in
              bf.plan_themes("c1", "salt", 8, mode="legacy")))

    cands = [{"entry": {"id": "c1"}, "need": 4, "have": 0, "used_themes": []},
             {"entry": {"id": "c2"}, "need": 4, "have": 0, "used_themes": []}]
    tasks = bf.build_tasks(cands, "salt", date="2026-12-04", mode="fixed")
    t1 = [t["theme_id"] for t in tasks if t["char_id"] == "c1"]
    t2 = [t["theme_id"] for t in tasks if t["char_id"] == "c2"]
    check("多角色批量各自独立随机",
          len(t1) == len(t2) == 4 and set(t1).issubset(ids)
          and set(t2).issubset(ids) and t1 != t2)

    # —— 真库：停用立绘不占套装 ——
    with tempfile.TemporaryDirectory() as td:
        st = store_mod.Store(str(Path(td) / "waifu.db"))
        st.add_portrait("c1", "portraits/c1/a.png", 1, "2026-12-04", 0, "base",
                        theme="fx_01")
        st.add_portrait("c1", "portraits/c1/b.png", 2, "2026-12-04", 1, "base",
                        theme="fx_02")
        st.set_portrait_active("portraits/c1/b.png", False)
        used = [str(r["theme"]) for r in st.list_portraits("c1")]
        p = bf.plan_themes("c1", "salt", 2, used=used, mode="fixed")
        check("停用的 fx_02 仍可被重新抽到",
              used == ["fx_01"] and "fx_02" in p and "fx_01" not in p,
              f"used={used} plan={p}")
        st.close()

    if FAILURES:
        print(f"test_fixed_themes: {len(FAILURES)} FAILED")
        sys.exit(1)
    print("test_fixed_themes: ALL OK")


if __name__ == "__main__":
    main()

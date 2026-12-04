# -*- coding: utf-8 -*-
"""v0.83.0 固定 30 套主题自检（可直接运行，退出码即结论）。

守卫点：主题数量 / 关键词命中维度池 / 画风收束；fx_ 不进手动下拉与旧随机池；
按角色随机不重复、已用套装避开（旧版主题的立绘不算占用）、30 套耗尽回退旧版；
预览 nonce 与实跑同盐；停用立绘不占套装（真库）。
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
    check("固定主题恰好 30 套且 id 唯一",
          len(ids) == 30 and len(set(ids)) == 30
          and all(i.startswith("fx_") for i in ids))
    check("固定主题标签唯一",
          len({t["label"] for t in ft.THEMES}) == 30)

    # 关键词必须真能命中维度池，否则主题等于没约束
    dim_key = {"outfit_kw": "outfit", "bg_kw": "background",
               "pose_kw": "pose", "expression_kw": "expression",
               "artstyle_kw": "artstyle"}
    miss = []
    for t in ft.THEMES:
        for key, dim in dim_key.items():
            kws = t.get(key) or []
            pool = pg._pool_for(dim)
            if not any(any(k in str(it.get("zh") or "") for it in pool) for k in kws):
                miss.append(f"{t['id']}.{key}")
    check("所有固定主题关键词命中维度池", not miss, str(miss))

    arts = {tuple(t.get("artstyle_kw") or ()) for t in ft.THEMES}
    check("画风收束到同一条现代日式动画",
          arts == {("现代日式动画",)}, str(arts))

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
    check("已用 10 套 → 从剩余 20 套里抽，不重复",
          len(p10) == 10 and not set(p10) & set(used10) and len(set(p10)) == 10)

    # 关键口径：旧版生成的立绘主题不能把 30 套池子缩成 25 套
    legacy_used = [t for t in pg.content_theme_ids()[:5]]
    p_legacy = bf.plan_themes("c1", "salt", 5, used=legacy_used, mode="fixed")
    check("旧版主题不算占用固定套装（5 张仍从 30 套里抽）",
          len(p_legacy) == 5 and all(i in ids for i in p_legacy)
          and not set(p_legacy) & set(legacy_used))

    p35 = bf.plan_themes("c1", "salt", 35, mode="fixed")
    check("30 套用尽后剩余张数回退旧版随机模板",
          len(p35) == 35 and len(set(p35[:30])) == 30
          and set(p35[:30]) == set(ids)
          and all(i not in ids for i in p35[30:])
          and len(set(p35[30:])) == 5)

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

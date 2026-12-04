# -*- coding: utf-8 -*-
"""萌萌今日老婆 · 30 套固定风格主题（v0.83.0，独立于旧随机主题池）。

用户口径：
- 这 30 套是**固定**的，按角色随机抽、一轮内不重复；旧版 52 条主题池只在
  某角色 30 套全部用完后兜底剩余张数。
- 已用主题只认启用中的立绘（`portraits.theme`，前缀 ``fx_``），停用 / 删除的
  不算——所以不能拿「已有几张立绘」反推用了几套固定主题。
- 画风刻意收束到一条（现代日式动画），变化交给穿搭 / 场景 / 姿势 / 表情，
  避免 30 套主题把画风搅得太杂。

本模块只放数据与纯函数，不 import 任何兄弟模块，避免循环依赖；结构沿用
``prompt_gen.THEMES``（``*_kw`` 是维度池中文子串，不是完整提示词）。
"""
from __future__ import annotations

# 全部主题共用同一画风关键词：子集只有 1 项 → 该维度恒定，画风不乱跳。
_ART = ["现代日式动画"]

THEMES = (
    {"id": "fx_01", "label": "固定01 · 晨光薄纱窗边",
     "outfit_kw": ["宽松针织毛衣与长裙"], "bg_kw": ["晨光透过薄纱窗帘的房间"],
     "pose_kw": ["坐在窗台上双腿悬空"], "expression_kw": ["温柔微笑"],
     "artstyle_kw": _ART},
    {"id": "fx_02", "label": "固定02 · 樱花树下逆光",
     "outfit_kw": ["碎花夏日连衣裙"], "bg_kw": ["樱花树下的春日午后"],
     "pose_kw": ["迈步走路"], "expression_kw": ["害羞脸红"],
     "artstyle_kw": _ART},
    {"id": "fx_03", "label": "固定03 · 雨后霓虹街角",
     "outfit_kw": ["Y2K 短上衣与低腰牛仔裤"], "bg_kw": ["雨后的街角"],
     "pose_kw": ["撑着伞回头"], "expression_kw": ["微微移开视线"],
     "artstyle_kw": _ART},
    {"id": "fx_04", "label": "固定04 · 台灯书桌夜读",
     "outfit_kw": ["学院风百褶裙与短款针织毛衣"], "bg_kw": ["台灯下的书桌学习角"],
     "pose_kw": ["把书盖在脸上打盹"], "expression_kw": ["困倦惺忪"],
     "artstyle_kw": _ART},
    {"id": "fx_05", "label": "固定05 · 金色黄昏原野",
     "outfit_kw": ["宽松针织毛衣与长裙"], "bg_kw": ["金色黄昏的原野"],
     "pose_kw": ["迎着风张开双臂"], "expression_kw": ["闭眼享受微风"],
     "artstyle_kw": _ART},
    {"id": "fx_06", "label": "固定06 · 天台晾晒午后",
     "outfit_kw": ["宽松T恤与居家短裤"], "bg_kw": ["午后天台"],
     "pose_kw": ["双手撑在栏杆上探头望向镜头"], "expression_kw": ["俏皮地眨眼吐舌"],
     "artstyle_kw": _ART},
    {"id": "fx_07", "label": "固定07 · 咖啡馆窗边",
     "outfit_kw": ["风衣通勤装"], "bg_kw": ["暖色调的咖啡馆内景"],
     "pose_kw": ["双手捧着马克杯"], "expression_kw": ["莞尔一笑"],
     "artstyle_kw": _ART},
    {"id": "fx_08", "label": "固定08 · 夏日泳池",
     "outfit_kw": ["复古高腰比基尼"], "bg_kw": ["泳池边"],
     "pose_kw": ["坐在椅子上、双腿并拢斜放"], "expression_kw": ["开怀大笑"],
     "artstyle_kw": _ART},
    {"id": "fx_09", "label": "固定09 · 灯笼夜市",
     "outfit_kw": ["改良短款旗袍"], "bg_kw": ["挂满红灯笼的夜市"],
     "pose_kw": ["手里举着冰淇淋"], "expression_kw": ["得意的坏笑"],
     "artstyle_kw": _ART},
    {"id": "fx_10", "label": "固定10 · 雪后初晴",
     "outfit_kw": ["冬季大衣与围巾"], "bg_kw": ["雪后初晴"],
     "pose_kw": ["抬手搭在额前眺望远方"], "expression_kw": ["平静淡然的表情"],
     "artstyle_kw": _ART},
    {"id": "fx_11", "label": "固定11 · 演唱会聚光",
     "outfit_kw": ["亮片演出服"], "bg_kw": ["演唱会舞台"],
     "pose_kw": ["单手叉腰自信站立"], "expression_kw": ["星星眼兴奋表情"],
     "artstyle_kw": _ART},
    {"id": "fx_12", "label": "固定12 · 和室榻榻米",
     "outfit_kw": ["日式浴衣"], "bg_kw": ["传统和室榻榻米"],
     "pose_kw": ["盘腿坐在地上"], "expression_kw": ["安静若有所思"],
     "artstyle_kw": _ART},
    {"id": "fx_13", "label": "固定13 · 秋日银杏道",
     "outfit_kw": ["西装夹克JK制服（格纹百褶裙）"], "bg_kw": ["秋日银杏街道"],
     "pose_kw": ["迈步走路"], "expression_kw": ["微微移开视线"],
     "artstyle_kw": _ART},
    {"id": "fx_14", "label": "固定14 · 深夜便利店",
     "outfit_kw": ["连帽卫衣与居家裤"], "bg_kw": ["深夜便利店门口"],
     "pose_kw": ["站在自动贩卖机前弯腰取饮料"], "expression_kw": ["困倦惺忪"],
     "artstyle_kw": _ART},
    {"id": "fx_15", "label": "固定15 · 社团体育馆",
     "outfit_kw": ["校园体操服"], "bg_kw": ["室内体育馆"],
     "pose_kw": ["原地轻跳"], "expression_kw": ["开怀大笑"],
     "artstyle_kw": _ART},
    {"id": "fx_16", "label": "固定16 · 月下古堡阳台",
     "outfit_kw": ["哥特洋装（黑白蕾丝）"], "bg_kw": ["月光下的古堡阳台"],
     "pose_kw": ["背对镜头回眸"], "expression_kw": ["无语地半眯着眼"],
     "artstyle_kw": _ART},
    {"id": "fx_17", "label": "固定17 · 花园下午茶",
     "outfit_kw": ["荷叶边蛋糕裙与吊带上衣（开衫披肩）"], "bg_kw": ["绿意花园"],
     "pose_kw": ["坐在椅子上、双腿并拢斜放"], "expression_kw": ["温柔微笑"],
     "artstyle_kw": _ART},
    {"id": "fx_18", "label": "固定18 · 海边黄昏",
     "outfit_kw": ["连体裙式泳衣"], "bg_kw": ["海边黄昏"],
     "pose_kw": ["拎着凉鞋赤脚走在沙滩边"], "expression_kw": ["闭眼享受微风"],
     "artstyle_kw": _ART},
    {"id": "fx_19", "label": "固定19 · 放学后走廊",
     "outfit_kw": ["水手服JK制服"], "bg_kw": ["放学后的走廊"],
     "pose_kw": ["双手比出剪刀手"], "expression_kw": ["俏皮地眨眼吐舌"],
     "artstyle_kw": _ART},
    {"id": "fx_20", "label": "固定20 · 现代办公室",
     "outfit_kw": ["干练的职业西装套裙"], "bg_kw": ["现代办公室"],
     "pose_kw": ["双臂抱胸、自信地站立"], "expression_kw": ["得意的坏笑"],
     "artstyle_kw": _ART},
    {"id": "fx_21", "label": "固定21 · 电台直播间",
     "outfit_kw": ["蝴蝶结舞台连衣裙"], "bg_kw": ["电台直播间"],
     "pose_kw": ["戴上头戴式耳机"], "expression_kw": ["安静若有所思"],
     "artstyle_kw": _ART},
    {"id": "fx_22", "label": "固定22 · 田园烘焙厨房",
     "outfit_kw": ["宽松针织毛衣与长裙"], "bg_kw": ["飘着烘焙香气的厨房"],
     "pose_kw": ["双手捧住脸颊"], "expression_kw": ["害羞脸红"],
     "artstyle_kw": _ART},
    {"id": "fx_23", "label": "固定23 · 星空屋顶",
     "outfit_kw": ["西装外套披在肩上（内搭吊带裙）"], "bg_kw": ["星空下的夜晚屋顶"],
     "pose_kw": ["坐在窗台上双腿悬空"], "expression_kw": ["平静淡然的表情"],
     "artstyle_kw": _ART},
    {"id": "fx_24", "label": "固定24 · 祭典夜灯",
     "outfit_kw": ["日式浴衣"], "bg_kw": ["夏日祭典夜晚"],
     "pose_kw": ["举着手机给自己拍立得式自拍"], "expression_kw": ["开怀大笑"],
     "artstyle_kw": _ART},
    {"id": "fx_25", "label": "固定25 · 撞色几何海报",
     "outfit_kw": ["Y2K 伞摆喇叭短裙与短款上衣"], "bg_kw": ["撞色几何背景"],
     "pose_kw": ["单手叉腰自信站立"], "expression_kw": ["得意地挺起胸膛"],
     "artstyle_kw": _ART},
    {"id": "fx_26", "label": "固定26 · 沙发晨懒",
     "outfit_kw": ["宽松居家睡衣"], "bg_kw": ["洒满阳光的客厅沙发"],
     "pose_kw": ["半躺在沙发上、双臂举过头顶舒展身体"], "expression_kw": ["困倦惺忪"],
     "artstyle_kw": _ART},
    {"id": "fx_27", "label": "固定27 · 花束告白",
     "outfit_kw": ["吊带礼服"], "bg_kw": ["白花拱门下的婚礼花园"],
     "pose_kw": ["抱着一束花低头轻嗅"], "expression_kw": ["害羞脸红"],
     "artstyle_kw": _ART},
    {"id": "fx_28", "label": "固定28 · 萤火河堤",
     "outfit_kw": ["碎花夏日连衣裙"], "bg_kw": ["萤火虫漂浮的夏夜河堤"],
     "pose_kw": ["蹲在草地上吹散手心的蒲公英"], "expression_kw": ["闭眼享受微风"],
     "artstyle_kw": _ART},
    {"id": "fx_29", "label": "固定29 · 中式庭院",
     "outfit_kw": ["旗袍"], "bg_kw": ["中式庭院"],
     "pose_kw": ["单手撩动头发"], "expression_kw": ["莞尔一笑"],
     "artstyle_kw": _ART},
    {"id": "fx_30", "label": "固定30 · 流动车窗光斑",
     "outfit_kw": ["oversize 连帽卫衣滑落单肩（内搭吊带）"], "bg_kw": ["车窗边"],
     "pose_kw": ["倚着墙低头专注刷手机"], "expression_kw": ["平静淡然的表情"],
     "artstyle_kw": _ART},
)


def ids() -> list:
    """固定主题 id 列表（顺序即展示顺序；随机抽取时另行洗牌）。"""
    return [str(t["id"]) for t in THEMES]


def get(theme_id: str) -> dict | None:
    tid = str(theme_id or "").strip()
    return next((t for t in THEMES if t["id"] == tid), None)


def labels() -> dict:
    return {str(t["id"]): str(t["label"]) for t in THEMES}

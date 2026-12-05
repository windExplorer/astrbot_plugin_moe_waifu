# 更新日志

> 倒序（最新在上）。版本唯一来源为 `metadata.yaml` 的 `version`，条目号与其严格一致。

## v0.87.5 (2026-12-05)

**任务页里的英文枚举全部改中文，不再直接显示 `from_pool` 这类库内值。**

- **现象（用户实报）**：任务记录页「状态」「模式」列显示 `from_pool` 等英文枚举；
  筛选下拉也是「成功 ok」「库存复用 from_pool」这种中英混排。
- **根因**：`draw_jobs` 存的是英文枚举，页面直接 `{{ j.status }}` / `{{ j.mode }}` 渲染。
- **修复**：新增 `taskEnumLabel()` 统一映射——成功 / 失败 / 超时 / 库存复用 /
  跳过（无萌绘）、抽卡生成 / 试画 / 补图 / 批量补图 / 头像、底模直出 / 参考图重绘；
  未知值原样回退，不丢信息。任务记录页、抽签记录里的生成任务审计卡、记录详情
  与调试页的相关任务子表一并改中文，筛选下拉 label 去掉英文后缀。
- **守卫**：`test_webui_contract` 断言页面不再出现 `{{ j.status }}` / `{{ j.mode }}`
  直显和「成功 ok」文案；相关前端测试全过。

## v0.87.4 (2026-12-05)

**修 v0.87.3 的热重载隐患：老库缺列时 `log_job` 报错，甚至中断抽卡。**

- **现象**：装了 v0.87.3 后若走热重载（只 reload 模块、不重建 `Store` 实例），
  `draw_jobs` 的新四列还没补上，带新参数的 `log_job` INSERT 直接抛
  `table draw_jobs has no column named kind`；抽卡主链路的调用没有 try 包裹，
  会跟着整体失败——用户完全抽不了卡。
- **根因**：补列只在 `Store.__init__()` 的 `_migrate()` 里执行，热重载不会重跑；
  v0.87.3 只加了列和写入，没考虑「老实例 + 老库文件」这一路径。
- **修复**：`log_job()` 捕获缺列错误后就地 `_migrate()` 并重试一次；兼容 SQLite 3
  的两种措辞（`has no column named` / `no such column`）。迁移幂等，正常路径零额外开销。
- **守卫**：`test_records` 用「只含旧列的 draw_jobs」模拟热重载实例，断言自愈后
  `kind` / `prompt` 正确落库；`test_profile_avatar` / `test_batch_fill` /
  `test_today_stats` / `test_webui_contract` 全过。

## v0.87.3 (2026-12-05)

**新增「任务记录」页：提交了哪些任务、为什么失败，现在都能查到。**

- **现象（用户实报）**：工坊里任务信息散落，经常不知道什么问题导致任务失败，
  也看不到提交了哪些任务——「任务信息一点都找不到」。
- **根因**：数据并非没有，而是三处割裂：
  ① `draw_jobs` 有 `status` / `error`，却没有提示词 / 任务类型 / job_id，工坊任务的
  提示词只在内存 `job["prompt"]`（重启或 40 条上限即丢）；
  ② 批量补图（`_batch.items`）与头像（内存 `_jobs`）的失败完全不落库；
  ③ 唯一的任务表格塞在「抽签记录」页的小卡片里，没有独立入口、筛选和详情。
- **数据层**：
  - `draw_jobs` 新增 `kind / job_id / prompt / theme` 四列，`_MIGRATIONS` 按既有
    机制就地 ALTER，老库不丢数据；`error` 截断从 300 放宽到 1000 字（失败原因能读全）。
  - `log_job()` 新增四个可选参数，抽卡 / 试画 / 补图 / 批量 / 头像五条链路统一打点；
    批量侧的 `failed` / `skipped` 落库时归一成 `error` / `skipped_no_anima`，
    避免与 `job_stats()` 的失败口径打架。
  - `/records/jobs` 新增 `kind` / `user_id` 过滤，不新增接口。
- **页面**：工坊菜单新增「任务记录」（键 `tasklog`，前后端白名单顺序一致），
  支持按状态 / 任务类型 / 角色筛选、分页、点行看详情（完整提示词、完整失败原因、
  job_id、主题、种子、耗时、产物、提交来源）。切页懒加载，`refreshAll` 一并刷新。
- **守卫**：`test_records` 新增 5 条纯 SQL 断言（四列落库 / 类型过滤 / 长错误 /
  迁移清单），`test_webui_contract` 加整页接线守卫，页签数 15 → 16；
  全套 41 通过 / 7 既有 Windows 文件锁失败。

## v0.87.2 (2026-12-05)

**新增上传立绘；修封面操作条被套装名遮挡；修 fx 套装仍走 LLM；发色备注支持角 / 兽耳且「无挑染」不落提示词。**

### 新增：上传立绘（用户要求）

- 工坊角色详情「立绘」区新增「上传立绘」按钮 + 多选弹窗，支持 png / jpg / jpeg / webp，
  单张 ≤15MB，直接入当前角色立绘库并占配额。
- 后端**不新增接口**：bridge 的 `upload(endpoint, file)` 只能带文件、带不了角色 id，
  所以走既有 `refs/upload` → `refs/move_to_portrait` 两步链路（与头像上传同模式）。
  原图按仓库口径保留在 refs/ 的「未绑定图片」里，可找回。
- `draw.archive_portrait()` 新增 `suffix` 参数（默认 `.png`，生成路径零回归）：
  原先硬写 `.png` 会让上传的 jpg / webp 归档后文件名与内容不符。

### 修复：悬浮操作面板被左上角套装名盖住

- 现象：鼠标悬浮立绘封面时右上角操作按钮被左上角的 `fx_xx · 套装名` 压住。
- 根因：`.gal-theme-badge` 是 `z-index:2`，`.gal-ops` 完全没写 z-index（auto），
  正 z-index 永远画在 auto 之上；长套装名按 `calc(100% - 70px)` 伸进操作条区域。
- 修复：`.gal-ops` 补 `z-index:2`，角标降到 `1`；`.gal-pick` 仍是 `3`，批量遮罩照旧压最上层。

### 修复：固定套装（fx）仍调用 LLM 改词

- 现象：选了「固定套装（fx 50 套）」生成，提示词预览仍走对话模型改写，同套装两次出词不一致。
- 根因：`build_generation_prompt()` 的「固定主题跳过 LLM」判断只列了 `tpl_` / `scene_`，
  **漏了 `fx_`**。九类关键词 + detail 全在 JSON 里定死，LLM 改写恰是「固定套装」不该有的随机源。
- 修复：`is_fixed` 纳入 `fx_`，文生图 / 图生图两个分支自动受益；`jobs/start`、
  `prompt/preview`、批量补图、抽卡主链路共用该函数，一并修正。画师出词是独立功能，
  不受影响（它通过另一个 `build_artist_prompt` 走 LLM）。

### 改造：发色备注支持角 / 兽耳，「无挑染」不写进提示词

- 用户口径：备注可写「头上有角，无挑染」这类自由描述；不写挑染就默认无挑染，
  提示词里**不要出现「无挑染」字样**（直接不写挑染条款，不要多此一举）。
- 根因：`hair_highlight_clause()` 原是「备注非空就整串原文拼进发色保全句」，
  填「头上有角，无挑染」会得到「头发发色按角色设定为头上有角，无挑染…挑染条纹必须保留」——
  既出现否定词，又自相矛盾。
- 修复：新增纯函数 `split_hair_note()`，按原标点切段并保留原文：
  - 否定片段（无挑染 / 纯色 / no highlight…）直接丢弃，且显式否定会压掉 tags 多色证据；
  - 正向挑染片段（挑染 / 渐变 / 双色…）仍整串注入，v0.71.9 零回归；
  - 其余片段（角 / 兽耳…）不再塞进发色句，改由 `identity_feature_text()` 作为
    「固有特征」逐项点名保留。
  - 前端 `swapPromptWithHair()` 同步同规则，角色替换路径也不会写入否定词。
- 守卫：`test_prompt_gen`（否定词不出现 / 角进固有特征 / tags 覆盖 / 正向零回归）、
  `test_global_refs_swap`、`test_draw`（jpg 后缀）、`test_ui_v042`（上传入口）、
  `test_card`、`test_inline_js` 等全过；全套 41 通过 / 7 既有失败（Windows 临时文件问题）。

## v0.87.1 (2026-12-05)

**撤掉群发卡片左上角的 fx 套装角标——套装标注只留在 WebUI 图库封面。**

- **现象（用户实报）**：群里收到的 `/今日老婆` 卡片左上角出现 `fx_01 · ...` 小胶囊。
  这是 WebUI 图库封面用的标注，不该混进发到群里的卡面。
- **根因**：v0.85.0 的变更日志写的是「抽卡主链路（无主题）不画」，但实现时给
  `main.py` 两处、`webui_api.py` 两处 `card.render_card()` 调用全都传了 `theme_id`
  （从立绘行反查 `theme`）。注释与代码相反，测试又把「传了就画」写成守卫，
  于是代码、注释、测试三道关卡同时失效。
- **修复**：
  - `card.py` 删除 `theme_id` 参数与 `_theme_badge` / `_fixed_theme_label`，卡面渲染
    不再具备画套装角标的能力；`fixed_themes.json` 仍供 WebUI 封面查名。
  - `main.py` 抽卡首抽 / 重渲染两处、`webui_api.py` 重渲染 / 卡片调试两处不再传 `theme_id`。
  - `CARD_VER` 4 → 5：已生成、带角标的旧卡下次发送时自动重渲染，不用手动清图。
  - WebUI 图库封面的 `.gal-theme-badge` 原样保留（v0.85.0 用户明确要的「封面标注」）。
- **守卫**：`test_card` 改为断言卡面模块无 `theme_id` / `fx_`、同一底图两次渲染像素一致；
  `test_ui_v042` 改为断言四个调用点都不传 `theme_id`，同时保留图库封面前端角标断言。

## v0.87.0 (2026-12-05)

**把「选某个固定套装（fx）生成」做成独立模式：fx 与旧版主题不再并排混选。**

- **现象（用户实报）**：v0.85.0 虽在「生成立绘」弹窗加了「固定套装」下拉，但它只是
  挂在旧版「主题」下拉旁边，两套主题同屏；试画台完全没有 fx 入口。用户看到的仍是
  「选套装生成」没做、且跟老主题混在一起。
- **根因**：v0.85.0 用 `galFixedTheme.value || galTheme.value` 做优先级选择，两个下拉
  永远同时渲染；选了 fx 之后旧版主题 / 随机穿搭输入框仍在界面上，也仍随预览一起
  传给后端，套装自带的穿搭描述会被 `outfit` 覆盖。
- **改动**：
  - 试画台第 2 步、生成立绘弹窗都加「主题来源：旧版主题 / 固定套装（fx 50 套）」
    单选，只渲染当前来源的下拉与穿搭输入框；fx 模式只显示 50 套 fx 下拉，界面上
    不再两套主题混选。角色详情面板的快选跟随当前来源，并加一键切档按钮。
  - 主题统一经 `tryThemeEffective()` / `galThemeEffective()` 取值：fx 模式恒传
    `fx_xx`（空选默认 `fx_01`），`outfit` 明确传空串，杜绝旧版主题 / 随机穿搭覆盖
    套装自带描述；`prompt/preview`、画师出词、`jobs/start` 三处共用同一取值，
    生成立绘的提示词指纹也计入来源，切档即重算预览。
  - 旧版模式零回归：原有主题下拉 / 穿搭输入、`random` 实摇提示保持原样；批量弹窗
    的固定 / 按编号顺序 / 旧版随机三档不变。
- **守卫**：`test_ui_v042` 改成互斥模式断言（两处单选、fx 取值函数、三条传参点、
  穿搭隔离、setup 暴露）；`test_webui_contract` 补 6 个新绑定。
  `test_ui_v042` / `test_webui_contract` / `test_html_integrity` / `test_inline_js` /
  `test_template_compile` / `test_fixed_themes` / `test_theme_options` 全过。

## v0.86.0 (2026-12-05)

**修复头像生成后关弹窗 / 刷新页面就再也找不到的致命问题——生成过的头像现在都留在「图库 → 头像图库」。**

- **现象（用户实报）**：AI 生成头像完成后，不小心点走或刷新页面，那张图再也找不到。
- **根因**：单发头像走 `apply:false` 只出候选（`avatars/_pending_<id>_<ts>.png`），
  不写角色条目 / 数据库；候选的唯一引用只在内存 `plugin._jobs[job_id]["pending"]`
  与前端 `avatarGenResult` 里。图库页头像区只读 `entry.avatar`（正式头像单槽），
  从不扫描 `avatars/` 目录。更糟的是关闭弹窗的 `watch` 会主动调 `/avatar/discard`
  **把候选文件真删掉**，刷新则两端内存态尽失——不是「显示问题」，是产物被销毁 + 无召回入口。
- **修复**：
  - 后端新增 `/avatars/list` 只读端点：遍历 `avatars/` 目录，返回所有生成过的头像
    （候选 + 正式），带 `char_id` / `char_name` 归属、`pending` / `is_current` 标记、mtime
    排序；缩略沿用 `_thumb_cached` 的 mtime 缓存。正式头像也纳入，方便统一回看。
  - 前端关闭头像弹窗**不再自动 discard**，候选图落盘即成为可召回资产；只有显式点
    「放弃这一次」才真删（保留用户主动清理能力）。生成完成即刻刷新头像图库。
  - 「图库」页新增「头像图库」分区：所有头像平铺，标「当前 / 候选」，点缩略看大图，
    点星标「设为当前头像」走既有 `pools/avatar_set` 正式生效（候选属于别的角色时
    先切到该角色）。生成后候选 / 刷新 / 切页回来都还在。
- **守卫**：新增 `test_avatar_gallery.py`（接口目录枚举、路由注册、候选反查归属、
  `is_current` 标记、刷新等价、关弹窗不 discard、显式放弃仍可删）；
  `test_webui_contract.py` 补 `/avatars/list` 路由与 `galAvatars / setGalAvatar` 绑定。
  相关测试全过；全套 48 项仍是原有的 7 项失败（干净 HEAD 复现），无新回归。

## v0.85.0 (2026-12-05)

**补齐三个套装相关操作：手动指定某套生成、按套装编号顺序批量生成、封面标注套装编号与名称。**

- **需求（用户）**：① 希望能手动选一个固定套装出一张立绘；② 批量生成时能按 `fx_01`→`fx_50`
  顺序推进而不是每次洗牌；③ 立绘封面左上角能看到这次用的是哪一套（编号 + 名称）。
- **后端**：
  - `batch_fill.py` 新增纯函数 `ordered_theme_plan()`：严格按 `fixed_themes.ids()` 的编号
    顺序取，跳过该角色启用中立绘已用的套装，50 套耗尽后照旧回退旧版 `theme_plan()`；
    种子 / nonce 不影响顺序（顺序模式点「换一个」不会打乱）。`plan_themes()` 接受
    `mode="order"`（兼容 ordered / 顺序 / 按编号）。
  - `webui_api._theme_mode()` 透传 `order`；`h_batch_preview/reroll/start` 与
    `h_batch_char_preview/start` 原有的 mode 传递链路自动生效，无需新接口。
  - 提示词预览的主题名查表改用 `_theme_labels()`（旧版只查 `all_themes()`，手动指定 fx_
    套装时「本轮摇出」名字会空白）。
- **前端（单文件 Vue）**：
  - 「生成立绘」弹窗在普通主题下拉旁新增「固定套装」可选下拉（`fixedThemeOpts` 由
    `/themes.fixed_themes` 生成，标签带 `fx_xx` 编号），优先于普通主题传给
    `prompt/preview` 与 `jobs/start`；纳入提示词指纹，切换即重算预览。
  - 两个批量弹窗的主题模式各加一档「按编号顺序」；单张「换一个」的候选池在固定 /
    顺序模式下都取 50 套池。
  - 立绘网格（角色详情 + 图库）封面左上角叠加 `.gal-theme-badge`，显示 `fx_xx · 套装名`，
    `themeLabel()` 已能同时查普通主题与固定主题。新增 ref / computed 已同步进 setup return。
- **卡面**：`card.render_card()` 新增可选 `theme_id`（空值行为完全不变），从
  `fixed_themes.json` 直接读展示名，在「今日老婆」胶囊正下方画同款小胶囊
  `fx_01 · 固定01 · 晨光薄纱窗边`；抽卡主链路（无主题）不画。三个调用点
  （`main.py` 两处 + `webui_api.py` 重渲染 / 调试卡）按立绘行的 `theme` 传值。
  `CARD_VER` 3 → 4，旧卡下次发会自动重渲染带角标。
- **守卫**：`test_fixed_themes.py` 加 4 条顺序模式断言（严格顺序 / 不吃 nonce /
  跳过已用仍相对有序 / 50 套用尽回退）；`test_card.py` 加套装名查询与角标像素断言；
  `test_ui_v042.py` 加三组静态守卫（手动下拉、order 模式、封面角标）。相关测试全过；
  全套 47 项仍是原有的 7 项失败（干净 HEAD 上同样失败，与本次改动无关）。

## v0.84.1 (2026-12-05)

**固定主题库从 40 套扩到 50 套（用户更新版），并把 5 套低评级「画风向」主题换成 S/A 级日系场景。**

- **需求（用户）**：提供更新后的 `fixed_themes.json`（源自 sticker-studio 的 `fixed_themes.json`，
  `version: 0.96.0-portrait-detailed`），要求复制过来替换插件内的 40 套主题库。
- **内容变更**：新增 `fx_41`~`fx_50`（樱花通学路 / 晨光窗边抱猫 / 江桥晚风耳机 /
  雨后植物园透明伞 / 夏夜便利店关东煮 / 云海谪仙 / 月宫桂影 / 碧海沙滩比基尼 /
  泳池边汽水 / 海岛度假泳衣）；
  `fx_32 / fx_33 / fx_37 / fx_38 / fx_40` 由蒸汽波、极简线描、浮世绘、美漫网点、扁平矢量
  （C/B 级、风格化插画系）改成日系插画的祭典 / 图书馆 / 雨天车站 / 便利店 / 樱花朗读
  （`portrait_fit` 升到 S/A），立绘主体更清晰。顶层 `portrait_style_library` 与
  `detail_prompt_guide` 沿用新文件。
- **改动**：直接以用户文件替换 `fixed_themes.json`（JSON 仍是唯一真源，`fixed_themes.py`
  只读不写）。插件里所有「40 套」文案 / 注释同步到 50：批量弹窗两个「固定主题（50 套）」
  单选钮与提示语、`fixed_themes.py` / `prompt_gen.py` / `batch_fill.py` 注释、`docs/设计说明.md`。
- **守卫**：`test_fixed_themes.py` 把「恰好 40 套」「九类关键词齐全」「40 套用尽回退」改为
  50 套口径，耗尽测试从 45 张改 55 张（前 50 固定 + 后 5 旧版兜底）；`test_batch_reroll.py`
  与 `test_ui_v042.py` 的文案守卫同步。`test_fixed_themes.py`、`test_batch_reroll.py`、
  `test_theme_options.py` 全过。

## v0.84.0 (2026-12-04)

**固定主题库整体升级为用户细化版 40 套：旧 30 套彻底废弃，JSON 成为唯一真源。**

- **需求（用户）**：提供「立绘提示词_细化版_40主题.json」，每套把穿搭 / 背景 / 姿势 /
  表情 / 光线 / 道具 / 镜头 / 画风 / `detail_kw` 都写成带材质、色彩、光型、焦段的
  长描述，并要求不再保留旧版 30 套短词主题。
- **根因（接入上的坑）**：旧 `prompt_gen._pick_dim()` 是「主题关键词 → 维度池子串命中」，
  细化版 439 个关键词只有 5 个能命中，直接照搬等于主题完全没约束；新字段
  `lighting_kw / props_kw / camera_kw / detail_kw` 原引擎也完全不读。
- **改动**：
  - 新文件 `fixed_themes.json`（用户提供的 40 套，UTF-8）随包发布；`fixed_themes.py`
    改成只加载 JSON + 纯查询 + `detail_text()`，旧 30 套 Python 定义整段删除。
    改主题直接改 JSON，不再动 Python。
  - `prompt_gen._pick_dim()` 对 `fx_` 主题直接把长描述作为该维度自定义条目落位，
    并跳过随机配色前缀，保证主题真的控制服装 / 场景 / 姿势 / 表情 / 画风。
  - 光线 / 道具 / 镜头 / `detail_kw` 经 `detail_text()` 并入 `custom`，本地编辑指令、
    Qwen/natural 文生图与 LLM meta 三条路都吃得到；danbooru 兜底把中文逗号归一成 tag 分隔符。
  - 批量弹窗「固定主题」从 30 套改 40 套；40 套用完才回退旧随机池；`/themes.fixed_themes`
    额外带回 `portrait_fit` / `style_family`；`build_zip.ps1` 加入 JSON。
- **守卫**：`test_fixed_themes.py` 全面重写（40 套、九类字段、评级、细化文本落位与
  真库规则）；`test_ui_v042.py` 加 JSON 真源 / 提示词接入 / 打包清单守卫；
  相关测试全过。旧的 `docs/fixed_themes_30.json` 导出已删除。

## v0.83.4 (2026-12-04)

**生成源整张卡片都能点选 / 反选；点封面只查看大图，不再误切换选中。**

- **需求（用户）**：生成源条原来只有标题文字可点，标题短时经常点不到。
- **改动**：角色详情「生成源」的 `.gal-item` 整卡挂 `selectGenSource(g)`，
  整卡 `cursor:pointer`；卡片上的缩略图保留 `@click.stop="openViewer(...)"`，
  点封面只看大图、不冒泡触发选中；标题区不再单独挂 `.stop` 处理器（由整卡统一接管，
  不会一次点击切两次）。tooltip 同步写明「点卡片选中/取消，点封面看大图」。
- **守卫**：`test_ui_v042` 静态守卫整卡点击、封面 `.stop`、旧的标题单独点击已移除。
  相关测试全过。

## v0.83.3 (2026-12-04)

**没命名的图片一律不显示名字——自动产物名和原始文件名都不往界面上糊。**

- **需求（用户）**：v0.83.2 只是把 `upload_...` 换成「未命名参考图」，用户要的是
  「没命名就别展示名字」，占位名和原来的磁盘文件名都不要出现。
- **改动**：`grName(r, fallback)` 现在只返回 ✎ 写进 `image_names` 的显示名；没有映射
  就返回空串（只有明确传 `fallback` 的下拉 / 提示语才给可读标题，卡片区域不传）。
  参考图墙 / 已停用 / 图库汇总 / 未绑定图的底部信息条改成条件拼接，名字为空时
  直接从「尺寸 · 存储 · 主参考/备选」开始，不再出现前导分隔符；同时去掉这几处
  会露出路径文件名的 tooltip。
- **守卫**：`test_image_picker.js` 真跑 `grName` 断言未命名返回空串、✎ 名仍优先；
  `test_ui_v042` 加静态守卫。相关测试全过。

## v0.83.2 (2026-12-04)

**自动产物文件名（upload_... / Qwen_image_...）不再糊到界面上，改显示友好占位名。**

- **需求（用户）**：参考图卡底部出现 `upload_1795767362_Qwen_image_2.1_00001.png`
  这类自动拼出来的文件名，用户看不懂也不该占地方。
- **改动**：`grName(r, fallback)` 在没有 ✎ 显示名时识别 `upload_<时间戳>_`、
  `Qwen_image` 与纯哈希文件名，回退到调用方给的占位名（参考图「未命名参考图」、
  未绑定图「未绑定图片」、全局图「未命名全局图」，其余「未命名图片」）；
  用户自己传的正常文件名照旧显示。`refInfo()` 不再把 `file_name` 拼进底部信息条，
  仍保留尺寸与文件大小。
- **守卫**：`test_image_picker.js` 从页面原样抠出 `grName` 真跑（改名优先 / 自动名回退 /
  正常名保留）；`test_ui_v042` 加静态守卫。相关测试全过。

## v0.83.1 (2026-12-04)

**修复整页只剩标题：模板新增的辅助函数忘了暴露给 Vue；参考图改名与卡片资料一并补齐。**

- **现象（用户实报）**：升级后立绘界面顶部一排控件全没了，只剩一个标题；参考图即使
  用 ✎ 改过名，卡片下方仍只显示「主参考 / 备选」。
- **根因**：
  ① v0.82.1 把生成源条 / 头像弹窗的标签改成 `genSourceLabel(g)`，v0.83.1 参考图卡
     又加了 `refInfo(r)`，但这两个函数都没写进 Vue `setup()` 的 `return`。模板渲染时
     `_ctx.xxx is not a function`，整个动态区渲染失败，只剩静态标题。
  ② `_attach_image_names()` 拿列表项的原始路径直接查 `image_names`，而 ✎ 写映射时
     走 `_image_rel_key()` 把绝对路径归一成 data 相对路径；角色 refs 里存绝对路径时
     两边 key 对不上，名字永远查不到。
  ③ `/refs/list` 原来只回 path / exists / thumb，没有尺寸与文件大小，底部没资料可显示。
- **改动**：
  - `setup()` 返回补 `genSourceLabel` / `refInfo`；`test_ui_v042` 加守卫，漏暴露直接挂。
  - `_attach_image_names()` 改为先 `_safe_data_file()` 再 `_image_rel_key()`，与写映射
    同一套归一；绝对路径参考图也能取到改过的名字。
  - `/refs/list` 每项补 `size` / `width` / `height` / `file_name`（读取失败回 0），
    参考图墙、已停用区、图库汇总的底部信息条统一改成「显示名 · 尺寸 · 存储 · 文件名 · 主参考/备选」，
    tooltip 给完整路径。
- **守卫**：`test_global_refs_swap` 真库补绝对路径取名；`test_ui_v042` 补函数暴露与
  资料字段守卫。相关测试全过。

## v0.83.0 (2026-12-04)

**批量立绘新增独立 30 套固定风格主题：默认按角色从未用套装里随机抽，旧版随机池保留为可选项。**

- **需求（用户）**：30 套固定主题、顺序随机但不重复；多角色各自独立抽；改大配额后只从
  该角色**未用过**的套装里补；30 套用尽才回退旧版随机模板。强调「已有 5 张旧版立绘
  不能算用掉 5 套」——缺口按立绘数算，但套装池不能被旧版立绘偷扣。预览必须可信、
  能单张换 / 全部重随机；只算启用中的立绘，停用 / 删除的不占套装；画风别太杂。
- **根因**：旧 `theme_plan()` 只有一个混合池（内容 + 画风），「已用主题」直接取
  `list_portraits()` 的全部 theme 值，无法区分旧版随机主题与新版固定套装；前端
  单张「换一个」又在浏览器里另抽一套，预览/实跑只能靠 nonce 保守对齐。
- **改动**：
  - 新模块 `fixed_themes.py`：`fx_01`~`fx_30` 共 30 套，画风统一「现代日式动画」，
    变化放在穿搭 / 背景 / 姿势 / 表情；不进手动下拉、不进旧随机池（`/themes.fixed_themes`
    单独下发），`prompt_gen.get_theme()` 只对 `fx_` 前缀单独查表。
  - `batch_fill.py` 新增 `fixed_theme_plan()` / `plan_themes(mode=...)`：按
    `char_id|date|have` 洗牌，跳过**启用中**立绘已用的 `fx_` 主题；不足张数回退旧
    `theme_plan()`；`build_tasks()` 透传 mode。旧纯函数默认仍是 legacy，老调用方零影响。
  - `webui_api.py`：`theme_mode` 默认 `fixed`、显式 `legacy` 才走旧版；四个批量接口
    （列表预览 / 单角色换一个 / 列表启动 / 单角色预览与启动）统一走同一入口和同一套
    名字表，单张换的 id 校验两套都放行；`/themes` 增加 `fixed_themes` 字段。
  - 前端两个批量弹窗都加「固定主题（30 套）/ 旧版随机」切换（默认新版），切模式自动
    重算预览并清掉旧 nonce；单张「换一个」按当前模式取候选、避开已用套装；预览回传
    `used_themes`，`themeLabel()` 同时认固定主题名字。
- **守卫**：新增 `test_fixed_themes.py`（关键词命中池、30 套不重复、旧版主题不占额、
  耗尽回退、nonce 决定论、真库停用不占额）；`test_batch_reroll.py` 补固定模式的
  预览=实跑；`test_ui_v042.py` 加模式切换 / 传参 / 默认固定静态守卫。相关测试全过。

## v0.82.1 (2026-12-04)

**补上生成源 / 头像弹窗漏网的类型标签：改名后的名字终于在这些列表里当主标题。**

- **现象（用户实报）**：大图 ✎ 改名后，图库墙等列表已经显示新名字，但角色详情「生成源」条、
  从立绘 / 参考图裁头像、AI 生成头像图源与角色替换身份图候选里，依然只写「参考图」「立绘 #N」，
  看不出改过什么。
- **根因**：v0.82.0 只改了各图片列表接口与 `grName(r)`；这几处标签在模板 / computed 中另写了
  一套按 `g.kind` 拼死的文案，`display_name` 从未参与渲染。
- **改动**：
  - 前端新增 `genSourceLabel(g)`：统一「显示名 · 类型」口径（优先 `display_name`，回落文件名，
    类型降级为后缀）；生成源条、头像裁剪 / 生成弹窗、角色替换身份图候选全部改走它。
  - 点图看大图的标题同步用这个名字，不再写死「参考图 / #N」；试画台身份图候选也把
    「立绘 #序号」挪到名字后面。
  - **守卫**：`test_ui_v042` 新增静态断言；`test_image_picker.js` 从页面原样抠出函数真跑，
    验证改名优先、去重与路径不丢。相关测试全过。

## v0.82.0 (2026-11-27)

**图片改名后，所有图片列表直接显示改过的名字——名字不再只活在大图顶栏里。**

- **现象 / 需求（用户）**：v0.79.0 的大图 ✎ 能改显示名，但列表仍显示文件名 / #序号；
  用户指出「这才是名字的用处体现之一」。
- **根因**：`image_names` 映射当时只有 `/image/data` 与 `/image/name` 两条路在读，
  各列表接口没有把它带出来；前端也直接 `path.split("/").pop()` 显示文件名。
- **改动**：
  - `webui_api.py` 新增 `_attach_image_names()`：一次批量查映射（`store.get_image_names`），
    给 `/portraits/list`（`file`）、`/refs/list` 启用与停用图、`/refs/orphans`、
    `/global_refs/list`、`/wardrobe/list`、`/tryon/list` 都补 `display_name`。
    没有映射的项为空串，前端照旧回落文件名 / #序号；不改磁盘、不改引用。
  - `pages/waifu-console/index.html`：`grName(r)` 成为统一显示名入口（优先 `display_name`，
    再认 `path` / `file` / `abs`），全局图库卡片、参考图墙、立绘墙、图库页、未绑定图、
    试穿 / 衣柜卡片以及各处选图下拉都改走它；卡片 meta 与看大图标题同步用名字。
    衣柜 note / 试穿自身 name 仍保留，但显示名优先；真实路径留在 tooltip / 详情。
  - 改名保存成功后 `patchImageDisplayName()` 立即改内存里的列表项，不用切页刷新。
- **守卫**：`test_global_refs_swap` 真库批量带名；`test_ui_v042` 三条静态守卫；
  `test_image_picker.js` 的 picker 桩同步注入 `grName`。相关九套测试全过。

## v0.81.0 (2026-11-27)

**角色资料导入新增「画图标签 tags_en」可选维度：默认关，显式开启后才按只补空 / 覆盖策略写入。**

- **现象 / 需求（用户）**：「导入资料」勾了「覆盖」后，已有角色的 `tags_en` 还是原值。
  根因是这条通道只识别 profile 8 字段 + `quotes` / `tier`，`tags_en` 以前只用于
  「未匹配时新建」，从未参与已有条目的覆盖。用户要求导入处加个是否覆盖 tags_en 的配置。
- **改动**：
  - `webui_api.py`：把 `tags_en` 加进 `PROFILE_IMPORT_FIELDS`；新增 `tags_en` / `tags` /
    画图标签 / 英文标签 / 出图标签 / 标签 别名，`current` 带回当前标签，
    `_apply_profile_fields` 只写 `tags_en` 本身；接口缺省 `fields`（或空数组）仍**不含**
    `tags_en`，老调用方与老用户勾 overwrite 不会突然冲掉工坊手调的出图标签。
  - `pages/waifu-console/index.html`：「导入维度」增加「画图标签（tags_en）」开关，默认
    关闭；打开后沿用现有「已有内容时：跳过 / 覆盖」策略，预览同步显示写入 / 覆盖 / 跳过。
    帮助页同步说明：空值不写（不能靠导入清空标签），不牵连作品 / 颜色 / 画法 / 封面。
  - `docs/设计说明.md`：修正「未匹配需带 tags_en 才新建」的过期口径（v0.78.0 起已可留空）。
- **守卫**：`test_profile_import` 新增别名解析、预览命中数、默认不写、显式覆盖 / 补空、
  不牵连资料与资产等用例；`test_ui_v042` 加默认关与后端可选字段守卫。四个相关测试全过。

## v0.80.0 (2026-11-27)

**作品角色迁移：源作品里勾选角色（可全选）迁到另一部作品，只改作品归属、不动资产。**

- **需求（用户）**：有些作品其实是同一部但名字不同；用户改为「把某部作品的角色迁到另一部」，
  并且要能选择迁哪些、也能一键全选。
- **改动**：
  - `webui_api.py` 新增 `/works/migrate`：按条目 `series` 精确匹配源作品角色，
    `ids` 省略 / 空数组 = 该作品全部角色；逐条复用 `_set_entry_field` 只写 `series`
    （与编辑保存同一条写入路径），`work_id` 由 `sync_pack_file` 自动派生。
    角色条目、立绘、参考图、封面一个不删；源=目标拦截、`ids` 归属校验、两段确认。
  - 前端作品详情工具栏加「迁移角色」：目标作品下拉（排除当前作品）、全选 / 逐选角色、
    两段确认，完成后刷新全页；弹窗里提示配置页「分群绑定」若写了旧作品名需手动同步。
- **守卫**：`test_db_source` 真库四条（勾选迁移 / 只影响选中项 / `work_id` 跟随 /
  `ids` 省略=全部）、`test_ui_v042` 两条静态守卫；九个相关测试全过。

## v0.79.0 (2026-11-27)

**图片可以命名 / 重命名：大图顶栏 ✎ 改的是显示名映射，磁盘文件名与所有引用都不动。**

- **需求（用户）**：图片要能起名、改名，但不能直接改磁盘文件名（角色立绘 / 参考图
  都按路径引用，改文件名等于把引用改坏）；入口放在大图上，看图时随手改。
- **改动**：
  - `store.py` 新增 `image_names(path→name)` 表与 `set_image_name` /
    `get_image_name` / `get_image_names`：path 是 data 目录下的正斜杠相对路径，
    与图片类型无关——立绘 / 参考图 / 全局画布 / 卡图共用一张表；清空名字 = 删映射行，
    界面回退到文件名。老库启动时随 SCHEMA 自动建表，不需要迁移。
  - `webui_api.py` 新增 `/image/name`（与 `/image/data` 共用 `_safe_data_file` 与
    `_image_rel_key`，相对 / 绝对路径归一成同一个 key）；`/image/data` 顺带返回
    `display_name` 和归一后的 `path`。
  - `pages/waifu-console/index.html` 的公共 lightbox 顶栏加 ✎ 与纯 DOM 输入层：
    Enter 保存 / Esc 取消，改名后标题立即更新；只有拿到本地 path 的图才显示按钮，
    QQ 头像这类 data URL 入口自动隐藏。
- **守卫**：`test_ui_v042` 三条、`test_global_refs_swap` 真库三条（写 / 批量读 / 清空）；
  九个相关测试全过。

## v0.78.0 (2026-11-27)

**角色 tag（tags_en）留空也能保存——撤掉必填限制，三条建角色路径统一口径。**

- **需求（用户）**：角色 tag 为空就不让保存，不合理；应当允许留空，想补时再到工坊补。
- **根因**：`pool.normalize_entry` 把 `tags_en` 当硬门槛，前端 `saveForm`、导入、
  资料导入新建又各自拦了一道；出图侧 `draw.build_prompt` 其实早就能处理空 tags
  （退回基础提示词），限制只存在于保存层。
- **改动**：
  - `pool.normalize_entry`：硬门槛只剩 `id` / `name`，`tags_en` 留空保留为空串。
  - `webui_api.py`：`/pools/save_entry`、`/pools/import` 的错误文案同步改；
    资料导入未匹配新建只看名字（`can_create` 同理），空 tags 照常写入新角色。
  - 前端 `saveForm` 只校验 id / 名字；编辑抽屉、导入说明、帮助页与 README
    全部改口「可留空」，并提醒空 tags 出图只靠参考图 / LoRA，建议后补。
- **守卫**：`test_pool` 空 tags 放行、`test_profile_import` 两条改为空 tags 也能建、
  `test_ui_v042` 两条（保存校验 + 文案）；十个相关测试全过。

## v0.77.2 (2026-11-27)

**大图查看器顶栏补上原图尺寸与存储大小；本地原图取磁盘真值，不靠 base64 估算。**

- **需求（用户）**：工坊点开大图只能看图，看不出这张图实际多少像素、占多少存储。
- **改动**：
  - `webui_api.py` 的 `/image/data` 在 data URL 之外多返回 `width` / `height`
    （沿用 `_image_dims`，Pillow 延迟导入）与 `size`（`stat().st_size`，精确到字节）；
    `stat()` 只调一次，25MB 预览上限不变。
  - `pages/waifu-console/index.html` 的公共 lightbox 顶栏新增 `wlb-meta`，
    显示 `宽 × 高 · B/KB/MB`。本地原图用后端真值；QQ 头像这类只有 data URL
    的入口（`openImageViewerUrl`）读 `naturalWidth/naturalHeight`，字节数按
    base64 载荷扣掉 padding 反推——两条看图路径都有元信息。换图 / 打开时
    先清残留，加载失败不显示上一张的旧值。
  - 长标题 `text-overflow: ellipsis`、元信息 `flex: none`，窄屏不被标题挤没。
- **守卫**：`test_ui_v042.py` 加两条（顶栏元信息三件套、后端 stat 真值）；
  `test_ui_v042` / `test_webui_contract` / `test_inline_js` /
  `test_template_compile` / `test_html_integrity` / `test_waifu_api` /
  `test_mobile_responsive` 全过。

## v0.77.1 (2026-11-26)

**修复 swap 固定提示词强行要求挑染：纯色发角色不再被写死加「不得涂成单一发色」。**

- **现象 / 需求（用户）**：六档 swap 指令里有「含挑染、渐变等多色发色的分布，不得
  涂成单一发色」——有的角色根本没有挑染，这句属于强行加。
- **根因**：v0.76.0 落地用户验证的主推提示词时把这句连同整段写死进固定档位，
  跳过了插件既有判断（挑染保全只应由角色 `hair_note` 或 tags 证据触发）。
- **修复**：标准 / 彻底 / 发型三档固定指令里删掉该句，只保留「发型发色」；
  发型档 hint 同步改掉并提示挑染角色填「发色备注」。`swapPromptWithHair()` 不动——
  仍按角色 `hair_note` 有值时才注入保全条款，挑染角色不会丢保护。
- **守卫**：`test_global_refs_swap.py` 加两条（固定档不写死挑染句、按角色备注注入仍在）；
  `test_global_refs_swap` / `test_inline_js` / `test_template_compile` /
  `test_webui_contract` 全过。

## v0.77.0 (2026-11-26)

**补上「模板 · 半身」主题：膝上取景 + 上半身占主画面 + 面部清晰。**

- **需求（用户）**：v0.76.0 只落地了单图模板的全身占满画幅主推版，用户指出
  「模板半身的没加吗」——当时那条膝上取景备选指令被当成备选留着，没做成主题。
- **改动**：
  - `prompt_gen.THEMES` 新增 `tpl_half`（【模板】半身 · 正面（灰底）），沿用模板
    固定底稿口径（灰底 / 标准站姿 / 微笑 / 服装画风体型取景置空），出现在试画台
    与角色详情三处主题下拉。
  - `_TPL_SINGLE_BASE` 旁新增 `_TPL_HALF_BASE`（真机验证的备选指令），
    `_tpl_single_instruction(..., half=True)` 复用同一套固有特征 / 挑染 / 显式附加
    要求追加与「无参考图不提参考图」逻辑；`build_local_instruction` 的
    `theme_id in ("tpl_single", "tpl_half")` 短路里按 half 选择基底。
  - 与 `tpl_single` 的区别只在取景：全身占满画幅 vs 膝上构图上半身占主画面，
    两者都以「面部大而清晰、日系动漫画风」解决远景看不清脸。
- **守卫**：`test_prompt_gen.py` 新增四条（半身主题存在、膝上取景 + 面部清晰、
  不混入全身占满口径、灰底站姿微笑单人单头）；`test_prompt_gen` / `test_inline_js` /
  `test_template_compile` / `test_webui_contract` / `test_global_refs_swap` 全过。

## v0.76.0 (2026-11-26)

**角色替换三档提示词真机重做 + 新增三档 + 单图模板指令优化（占满画幅、面部清晰）。**

- **需求（用户）**：三档 swap 指令实测「什么都没换 / 衣服换了体型没换 / 胸还是图1 的」；
  用户逐档给出验证通过的提示词，要求落地，并「角色替换可以再多一点档位」；
  单图模板「角色占比画面多一点、面部清晰一点，现在距离有点远」。
- **根因（三档共通）**：旧模板以「图1 是画布……一律不改」开头做超长保留列表，
  换脸/替换只用一句弱动词；Qwen-Image-Edit 对这种句式极度保守，容易整图照抄，
  或只动最好动的衣服、体型留在图1。用户验证的新框架是「动作先行 + 图2 只给指定
  维度 + 结尾双向锚定」，且不用否定句（激活被否定的词反而更容易改错）。
- **改动（前端 `SWAP_SCHEMES`，三档 → 六档）**：
  - 保守 / 标准 / 彻底三档换成用户逐档验证通过的主推版（标准档把体型点名到胸的
    大小、腰粗细、腿长短粗细、肩宽；彻底档连服装配饰一起锚图2）。
  - 新增「发型 · 只换发型发色与头饰」「体型 · 只换身材比例」「穿搭 · 只换衣服配饰」
    三档，同一 C 框架；默认仍是标准档，试画台与角色详情两处共用。
- **改动（`prompt_gen.py`）**：`build_local_instruction` 新增 `theme_id` 参数；
  `tpl_single` 主题短路到真机验证的固定指令 `_TPL_SINGLE_BASE`（标准日系动漫画风、
  镜头拉近、角色占满画面高度、面部大而清晰、浅灰渐变摄影棚、标准站姿、温柔微笑），
  解决「远景全身看不清脸」。固有特征 / 挑染 / 用户显式附加要求照旧追加；无参考图
  不提参考图；其它模板与主题一律走原拼装，不受影响。
- **守卫**：`test_global_refs_swap.py` 三档断言升级六档 + C 框架口径；
  `test_prompt_gen.py` 新增四条（占满画幅/面部清晰/灰底站姿微笑单人单头/其它主题不受影响/
  无图不提参考图）。`test_prompt_gen` / `test_global_refs_swap` / `test_inline_js` /
  `test_template_compile` / `test_webui_contract` / `test_wardrobe` /
  `test_tryon_gallery` / `test_card` 全过。

## v0.75.0 (2026-11-26)

**内置负面词里的「排除男性」与「排除 NSFW」改成可配置开关（不再固定排除）。**

- **需求（用户）**：配置里加个开关控制是否排除 NSFW 和男性，现在是固定排除，不太好。
- **现状**：`draw.DEFAULT_DRAW_NEGATIVE` 把男性词、`nsfw`、多视图词与质量词写死成一串；
  `draw_negative_prompt` 留空时整体用它，用户没法只放开其中一类。
- **改动**：
  - `_conf_schema.json` 新增 `draw_exclude_male` / `draw_exclude_nsfw` 两个 bool 开关，
    默认都 `true`（行为与旧版一致）；已登记到配置页「萌绘生图」分区。
  - `draw.DEFAULT_DRAW_NEGATIVE` 拆成 `_NEG_MALE` / `_NEG_NSFW` / `_NEG_BASE` 三组，
    `resolve_negative` 在内置兜底路径上按开关拼装；多视图底稿照旧剥掉
    `multiple views / multiple girls`，质量词恒定保留。
  - **自定义 `draw_negative_prompt` 仍整体覆盖**，两个开关不插手用户自己的词
    （schema hint 与 README 都写明了优先级）。
  - `main._draw_cfg()` 把两个开关传进出图配置，`README.md` 配置表同步。
- **守卫**：`test_draw.py` 新增五条（默认不变、分别关闭、两个都关、自定义词优先）；
  `test_draw` / `test_schema` / `test_webui_contract` 全过。

## v0.74.0 (2026-11-26)

**卡面左上角加回「今日老婆」标识（v0.45.0 曾去掉，用户要求加回看看）。**

- **需求（用户）**：图卡左上角加上今日老婆标识。
- **实现（`card.py`）**：新增 `_today_badge()` 画一个不抢戏的小胶囊——半透明深色底
  （24,16,26,176）+ 粉色细描边 + 漫画体白字「今日老婆」，自带底色，浅色立绘上也看得清，
  不依赖顶部压暗。合成在 `render_card` 的装饰层里，位置 `(_PAD_X, 34)`；
  档位印章选 `top_left` 时会占 (28,28)~(152,152)，标识自动下移到章下方避免叠字。
- **版式版本**：`CARD_VER` 2 → 3。这样已经落库的旧卡在重发时会按版本号强制重渲染一次，
  不会一直带着没有标识的旧图；不重发的历史卡不受影响。
- **守卫**：`test_card.py` 新增四条（标识是 RGBA 胶囊、左上角差异像素 > 600、
  `CARD_VER == 3`、top_left 避让逻辑存在）；`test_card` 全过，实渲示例卡已目视确认。

## v0.73.2 (2026-11-26)

**修复试穿扩写：生成出来的衣服和衣服图完全不一样（模板提示词重写）。**

- **现象（用户实报）**：选了角色参考图 + 衣服图，点 AI 扩写后出图，
  「生成出来的服装和图片中的完全不一样」。
- **根因（两条叠加）**：
  ① 旧模板先写「让角色穿上 图2 里的X」，紧接着写「原服装的款式与轮廓不要残留」。
  「原服装」指代不明，编辑模型很容易理解成「图2 那件参考服装的款式不要残留」，
  于是直接把图2 的衣服款式抹掉重画。
  ② `build_wardrobe_outfit` 让文本模型「扩写成一套完整协调的穿搭」，但文本模型
  看不到图2，写出来的整套描述常常与实际衣服不符；旧模板又把它写成
  「完整穿搭：…」塞在指令末尾，等于用不可靠文字压过了图2 的视觉信息。
- **修复（`prompt_gen.wardrobe_edit_prompt` / `build_wardrobe_outfit`）**：
  - 图2 从「灵感」升级为**硬约束**：明写「这件衣服的款式、廓形、颜色、图案、
    材质与细节全部以 图2 为准，必须原样照穿，不得重新设计，也不得换成别的款式或颜色」。
  - 「原服装」改为无歧义的「**图1 角色原本穿着的服装**要完全换掉，旧款式不得残留」。
  - 扩写只发生在图2 没展示的部位：「只在缺失的上衣、鞋履上做补充……
    补充的部分不得改变 图2 已展示的这件衣服」；不再写「形成完整协调的整套穿搭」。
  - AI 扩写后端改为**只输出缺失部位的搭配建议**，并要求「不要描述或改动已有的那件衣服」；
    产出落回提示词时降级为「补充搭配建议（只用于 图2 没展示的部位；与 图2 冲突时以 图2 为准）」，
    不再叫「完整穿搭」。
  - `full`（整套重做）是管理员主动选的自由度档，保留自由发挥但要求保留图2 主色与关键元素。
  - 前端两处结果标签同步改成「补充搭配建议（仅缺失部位，冲突以衣服图为准）」。
- **守卫**：`test_wardrobe.py` 新增五条断言（缺失部位限定、图2 硬约束、旧衣服指代明确、
  扩写文本降级、扩写后端不重写整套）；衣柜 / 试穿图库 / 契约 / JS / 模板编译全过。

## v0.73.1 (2026-11-26)

**修复试穿选衣卡片的样式：图序徽章被拉成粉色横条、衣服名显示一长串哈希。**

- **现象（用户截图）**：已选衣服的缩略卡片顶部出现一条横贯全宽的粉色条（里面只有数字「2」），
  名称是 `[其他衣物] 895951b72e57d32ad928…`，很难看。
- **根因**：`w-pick-thumb` 的 `index` 徽章复用了 `.picker-strip-ord`——那个 class 本来是给
  「横向条带」设计的小圆序号（`flex:none; min-width:17px`）。放进 `w-pick-thumb` 的
  `pick-thumb-txt`（`display:flex; flex-direction:column`）后，flex item 默认
  `align-items:stretch`，于是被拉满整行，变成粉色横条。另外上传时没改名字会落成一串
  内容寻址哈希，卡片上直接显示，既长又无意义。
- **修复**：① 图序徽章改用专用 `.pick-thumb-ord`（`align-self:flex-start` + 小圆角胶囊），
  横向条带继续用原 class，互不干扰；② 新增 `clothDisplayName()`，纯十六进制文件名
  显示「未命名衣物」，其余限长 14 字，衣柜页与角色详情试穿页两处共用。
- **守卫**：`test_tryon_gallery.py` 加两条断言锁住专用 class 与友好文件名，防复发。

## v0.73.0 (2026-11-26)

**角色详情新增「试穿」页签：成品按分类进图库，不自动进立绘，确认后才可设为立绘。**

- **需求（用户）**：衣柜功能也要能在角色详情页用，并且生成图先分类进图库、
  暂时不进立绘，但允许手动设置成立绘。
- **为什么这样分层**：`_run_job` 只在 `kind="refill"` 且未设 `no_archive` 时自动归档；
  `kind="try"` 天然不进立绘（产物只落 `try_cache/` 7 天）。所以不需要改绘图链路——
  试穿照旧走 `jobs/start` 的 manual 直通，成功后由前端调 `/tryon/save` 把成品拷进
  `data/tryons/t_<sha16>.<ext>` 并登记到独立图库；用户点「设为立绘」才走
  `/tryon/to_portrait`，复用 `draw.archive_portrait` + `alloc_portrait_seq` 与试画归档
  同一套 seq 口径，落库后 `portrait_file` 回填、不重复转。
- **后端**：`store.py` 新表 `tryon_works`（`char_id` / `file` 内容寻址且 UNIQUE /
  `category` / `name` / `prompt` / 宽高 / seed / `portrait_file` / 时间，按角色建索引）
  与六个方法（`add/list/get/set_meta/mark_portrait/delete`）；`webui_api.py` 新增
  `/tryon/list|save|update|delete|to_portrait` 五条路由。分类取所选衣服的类型
  （多件取第一件），可事后改。删除照旧两段确认 + `_trash_files` 回收站。
- **前端**：角色详情二级页签从 资料 / 立绘 / 参考图 / 图库 变成
  资料 / 立绘 / 参考图 / **试穿** / 图库：
  - 试穿页复用衣柜同一套选图与指令口径（图1 角色参考图，图2 起衣服，三档方案、
    扩写补全、三视图锁单人输出、显式竖版尺寸），但角色固定为当前详情角色；
    成功后自动存图库并提示「未进立绘」。
  - 试穿图库按分类分组，卡片可看大图 / 设为立绘 / 改分类名称 / 删除（两段确认）。
  - 原「图库」汇总页新增一节「试穿成果」，两处都能看到，管理操作仍只在试穿页签。
  - 换角色时清空上一位的试穿选择、按新角色重取成果，避免串图。
- **守卫**：新增 `tests/test_tryon_gallery.py`（路由 / 表 / store 方法、页签顺序、
  refs `[角色, 衣服…]` + `kind:"try"`、成功后存图库、转立绘走专门接口、回收站删除、
  真库 CRUD 含同文件去重）；`test_webui_contract.py` 同步 BINDINGS / 路由 / 方法。
  `test_tryon_gallery` / `test_wardrobe` / `test_webui_contract` / `test_html_integrity` /
  `test_template_structure` / `test_template_compile` / `test_inline_js` /
  `test_global_refs_swap` / `test_ui_v042` 全过。

## v0.72.1 (2026-11-26)

**修复衣柜试穿：三视图参考图最终出的是三视图拼图，用户要的是一张单人立绘。**

- **现象 / 需求**：用户问「角色图如果是三视图，最后穿上衣服出的图也是单人照，可以吗」。
  v0.72.0 把开关做成了「锁住三视图并列排布」——方向与需求相反。
- **根因**：`wardrobe_edit_prompt(multi_view=True)` 曾往指令里写「三视图设定稿 / 三个视角
  并列排布」，编辑模型照做，产出自然是并列拼图。同时 `draw.detect_view_layout` 会按
  「三视图 / 四视图 / multiple views」把图生图尺寸切成 1216×832 横版，和「单人竖版立绘」
  再撞一次。
- **修复**：
  - 开关语义改为「图1 是多视角设定稿」：多个视角只用于核对正面外观一致性，
    指令明写「只输出一张单人全身立绘（正面朝向镜头），不要复刻多视角并列排版」。
    措辞刻意避开尺寸检测触发词（不再出现「三视图 / 四视图 / multiple views」）。
  - `/wardrobe/prompt` 同时按插件配置下发 `width`/`height`，前端存进 `wardSize` 并在
    `jobs/start` 的 override 里显式传给 `strategy`——`generate_portrait` 的
    `_strategy_size` 优先级高于 `detect_view_layout`，即使用户在「衣物说明」里写了
    视图词也不会再被切成横版。
  - 界面文案同步：复选框改「角色图是三视图（出图仍是单人照）」，面板说明写清
    「多视角只用于核对角色外观，最终仍是一张单人全身立绘（竖版），不会输出三视图拼图」。
- **守卫**：`test_wardrobe.py` 新增四条断言（三视图输入→单人输出、指令不含尺寸检测词、
  前端显式钉住尺寸、后端按配置下发尺寸）；衣柜 / 契约 / JS / 模板编译全过。

## v0.72.0 (2026-11-26)

**新增「衣柜」：选角色参考图 + 衣服图让角色试穿，衣服只有下装时自动扩写补全上衣与鞋。**

- **需求（用户）**：想有一套可反复用的衣服图库——选一张角色参考图（单人 or 三视图）
  和一件 / 多件衣服，让角色穿上；衣服常常只有裤子或裙子、没有上衣和鞋，
  这种情况要能「扩写」成完整穿搭。
- **为什么能直接做**：v0.56.0 的角色替换已经打通萌绘 `comfyui_img2img` 多图链路
  （Qwen-Image-2.1 Edit，`image` 在前、`images` 依次在后）与 manual 提示词直通
  （`jobs/start` 的 `prompt` 字段原样送进工作流，`raw_prompt=True` 不过萌绘润色）。
  所以衣柜**不造新绘图链路**，只换 `refs` 的语义和编辑指令：
  - swap = `[画布, 角色身份]`；
  - 试穿 = `[角色参考图, 衣服图1, 衣服图2, …]`（图1 永远是「人」，后面只提供衣服）。
- **后端**：`store.py` 新增 `wardrobe` 表（内容寻址 `wardrobe/c_<sha16>.<ext>`，
  存 name/category/note/宽高/时间）与五个 CRUD；`webui_api.py` 新增六条路由
  `/wardrobe/list|upload|update|delete|prompt|expand`，上传沿用 15MB / 后缀白名单 /
  sha16 去重，删除照旧两段确认 + `_trash_files` 进回收站（绝不 `unlink`）。
- **扩写补全（核心）**：`prompt_gen.wardrobe_edit_prompt` 是纯函数，按已选衣服类型算出
  图里没覆盖的核心部位（`wardrobe_missing_parts`：只有裙子/裤子 → 缺上衣 + 鞋履，
  连衣裙 → 只缺鞋履，套装自带上下装），在编辑指令里明写「图2 没有展示上衣、鞋履，
  请按它的颜色、材质与风格扩写搭配……形成完整协调的整套穿搭」，并锁住图1 的五官、
  发型发色、体型、姿势、背景与画风。三视图参考图勾选后额外锁「三个视角并列排布」，
  避免编辑模型把设定稿收敛成单图。三档方案：扩写补全（默认）/ 只换指定衣物 / 整套重做。
- **AI 扩写**：`/wardrobe/expand` 复用插件已配的对话模型与 `prompt_llm_provider` /
  `prompt_llm_timeout`，把用户写的单件衣物描述扩成 120 字整套穿搭，结果落回提示词框
  由用户确认后再出图；文本模型看不到图片，所以界面提示「描述越具体越好」。
- **前端**：单文件 `pages/waifu-console/index.html` 新增一级页签「衣柜」
  （`menuOpts` 15 项，`_UI_MENUS` 同步）：上半是衣物图库（上传 / 命名 / 类型 / 备注 /
  删除），下半是试穿面板（选角色 → 选角色参考图（角色参考图 / 立绘 / 全局图库三选源）
  → 多选衣服（最多 4 件，点选顺序即图2/图3）→ 选方案 → 衣物说明 / AI 扩写 →
  可编辑指令 → Qwen Edit 工作流 → 开始试穿），结果可查看大图 / 存入立绘库。
  数据纳入首屏加载、`refreshAll` 与页签恢复链路；容器用 `div.wd-row` 不用 `n-space`
  承载 v-if 子元素。
- **守卫**：新增 `tests/test_wardrobe.py`（路由 / 表 / store 方法、refs 顺序
  `[角色, 衣服…]`、强制 img2img 且不注入 denoise、扩写纯函数四组断言、真库 CRUD）；
  `test_webui_contract.py` 同步 14→15 页签、6 路由、5 store 方法与全部前端绑定。
  `compileall` + `test_wardrobe` / `test_webui_contract` / `test_html_integrity` /
  `test_template_structure` / `test_template_compile` / `test_inline_js` 全过。

## v0.71.13 (2026-11-21)

**waifu.v1 契约小版本升到 1.1：`main_ref_map` 的每个角色增补头像 / 立绘缩略图。**

- **需求（用户）**：萌绘角色卡页要展示角色的头像与立绘，并加头像列。
- **改动（`WaifuApi._map_sync`）**：`data[cid]` 新增
  `avatar_thumb`（头像 160px JPEG data URL）与 `portrait_thumb`（第一张立绘 420px
  data URL）；复用 `webui_api._safe_data_file` 做路径白名单 + `_thumb_cached` 做
  mtime/size 缓存。缩略图失败为 None，不影响角色映射主数据。只取第一张立绘，
  避免全量编码上千张拖慢加载。
- `fingerprint()` → `waifu.v1:1.1`（主版本不变，调用方 `startswith("waifu.v1")`
  兼容）；契约测试同步更新并加字段断言。
- 验证：`py_compile` + `test_waifu_api` 全过。

## v0.71.12 (2026-11-21)

**给萌绘（astrbot-comfyui-anima）加跨插件契约 waifu.v1：读角色与主参考图。**

- **需求（用户）**：萌绘重构角色卡功能，要读老婆插件整理好的角色和主参考图，
  走设定好的图生图工作流（Qwen Image 2.1 图生图）出图。其它立绘 / 三视图不读。
- **新增（`main.py` 的 `WaifuApi`）**：契约 `waifu.v1`，调用方
  `context.get_registered_star("astrbot_plugin_moe_waifu").star_cls.api`：
  - `fingerprint()` → `waifu.v1:1`；
  - `async main_ref_map()` → `{"status","data","missing"}`，
    `data[char_id] = {char_id,name,aliases,series,tags_en,ref}`，`ref` 是
    `strategy.ref` 经 `draw._ref_path` 解析后的绝对路径 / URL（失效为空），
    空主参考的角色 id 进 `missing`（萌绘 WebUI 据此提示、不参与生图）。
  - 只读 `strategy.ref`（主参考），**不碰** `refs` 资料库 / `gen_refs` / 立绘 / 三视图。
  - 全部 async + `asyncio.to_thread`（DB 读不卡事件循环）；异常返回 error 信封，
    调用方按 `status != "ok"` 安全降级（沿用 affinity.v1 的契约纪律）。
- **不动**：抽签 / 出卡 / 角色库写入 / WebUI 一律不改；本版只是只读出口。
- **验证**：新增 `tests/test_waifu_api.py`（fingerprint / 映射 / 只取 ref /
  tags_en 与别名透传 / 空主参考进 missing / 未初始化降级）全过；`main.py` 编译通过。
- 版本 v0.71.11 -> v0.71.12。

## v0.71.11 (2026-11-19)

**换老婆后旧卡保留可回看：卡面文件名带 nonce，每次换签的卡各自成文件。**

- **需求（用户）**：换老婆之后，之前抽到的卡就看不到了吗——有没有办法保留，
  只需要能看到卡。
- **根因**：卡面固定渲染到 `cards/{uid}_{date}.png` 一个文件，换签直接覆盖，
  旧卡永久丢失（只能看到当前那张）。
- **修复（`main.py`，两处渲染点）**：文件名改为 `{uid}_{date}_{nonce}.png`——
  首抽（nonce=0）与每次换签各自成文件，旧卡不再被覆盖；同一 nonce 的统计
  快照重渲染（重发卡）仍覆盖同名文件（同一签的卡面刷新）。`_prune_cards`
  的 90 天过期清理照常兜底存储量。
- **修复（`webui_api.py`）**：总览时间线与记录详情流水的事件行都附卡面缩略；
  展示规则用**路径去重**——某事件的 card_path 与「更新的同用户事件」相同
  （升级前共享一个文件名、被覆盖过）就不展示缩略，防张冠李戴；升级后每张
  卡有独立路径，时间线上每条都能看到自己那次的卡。
- **修复（前端 `index.html`）**：抽签记录详情的「抽签流水」表新增「卡」列，
  缩略点击看大图（走 openViewer）。
- **注意**：升级前已发生的换签，旧卡内容已被覆盖、无法找回（历史事件仍会
  展示，但旧事件的卡列显示「—」或与最后一次相同的那张）；升级后换签才会
  逐张保留。
- **验证**：`test_webui_contract` 新增两处文件名与缩略规则守卫（含
  `f"{uid}_{date}.png"` 旧名清零断言）；`test_ui_v042` / `test_inline_js` /
  `test_html_integrity` / `test_template_compile` / `test_records` /
  `test_today_stats` 全过；`python -m compileall main.py webui_api.py` 通过。
- 版本 v0.71.10 -> v0.71.11。

## v0.71.10 (2026-11-19)

**总览「今日抽签」改按事件时间线展示：首抽与每次换签都在（不只最后一次）。**

- **需求（用户）**：有人换老婆之后，之前的记录也应该展示——按时间线全部展示，
  而不是只展示最后一次抽取记录（首抽那位在总览里「消失」了）。
- **根因**：总览 `today_recent` 读的是 `draws` 表——**一人一天一行，换老婆原地
  覆盖**，于是列表里只剩每人最后一次的结果；完整时间线在只追加的 `draw_events`
  流水表里（v0.54.4 给「抽签记录」页配过 `first_event`，总览一直没跟上）。
- **修复（`webui_api.py`）**：`today_recent` 数据源换 `list_events(date=today)`
  ——首抽（nonce=0）与每次换签（nonce=1,2…）按时间倒序全部进列表。事件行补两样：
  - `nickname`：draw_events 不存昵称，用当日 draws 的最新昵称按 user_id 回填；
  - 卡面缩略只给每人「当前 nonce」的那条事件——`update_draw_card` 本来就只回填
    最新事件，且旧事件的 card_path 指向的是被覆盖后的同一张卡文件，展示出来
    张冠李戴。
  头部统计口径不变（`N 人 / M 次`：人数来自 draws、次数来自 count_events）。
- **修复（前端 `index.html`）**：行 `:key` 从 `user_id + date` 改事件 `id`
  （同一人今天多条事件，旧 key 会撞重渲染告警）；时间字段改 `created_at`
  （事件行没有 updated_at，兼容写法 `r.created_at || r.updated_at`）。
- **顺手修**：`tests/test_ui_v042.py` 的 `fake_gen` 桩缺 `progress` kwarg
  （draw 侧 v0.66.0 加排队回调时桩没跟上）——该文件从 159 行起崩溃，**后面
  全部断言（含总览行守卫）从未真正执行过**。补上参数后整套跑通。
- **验证**：`test_today_stats` 新增时间线守卫（换签后首抽事件仍在、nonce 序列
  0→1、事件行带时间与群字段）；`test_ui_v042` 全套复活后全过（含 3 条总览行
  断言更新）；`test_inline_js` / `test_html_integrity` / `test_template_compile` /
  `test_webui_contract` / `test_records` 全过。
- 版本 v0.71.9 -> v0.71.10。

## v0.71.9 (2026-11-19)

**发色备注做成角色级配置项：编辑抽屉可填，普通图生图 / 抽卡 / 角色替换的提示词自动注入。**

- **需求（用户）**：v0.71.7 的 tags 证据推断不够用——挑染条款没出现在提示词里
  （手导入角色没有多色 hair tags 就无从识别；tag 也写不出「发梢渐变红」这类
  精确分布）。要求做成可配置项：角色单独配置，生成提示词时注入。
- **实现（`prompt_gen.py`）**：
  - `hair_highlight_clause` 增加 `hair_note`（发色备注）优先级——条目上有备注
    就按备注注入（`头发发色按角色设定为「金发、发梢渐变红」…不得把头发涂成
    单一发色`），**不依赖 tags 证据**；无备注回落 v0.71.7 的 tags 推断。
  - 新增纯函数 `ensure_hair_clause`：LLM 输出保底——产出文本里没有该子句时
    强制拼到尾部（LLM 可能把必写要求润没了；已有则不叠加）。接线 img2img
    LLM 分支 sanitize 之后。
  - 注入面（同一 `hair_highlight_clause` 出口，全部自动生效）：普通图生图
    本地指令尾 / LLM 元提示词字段 / LLM 输出保底 / 抽卡主链路与批量补图
    （同走 `build_generation_prompt`）。
- **实现（`pool.py` + 编辑抽屉）**：`normalize_entry` 透传 `hair_note`
  （同 user_tags 走 extra_json overlay 往返，不占固定列）；编辑抽屉新增
  「发色备注」输入框（user_tags 下方），emptyForm / formToEntry /
  entryToForm 三处接线；`merge_saved_entry` 无需改动（表单托管字段随保存更新）。
- **实现（角色替换，`index.html`）**：新增 `swapPromptWithHair` 助手，swap
  三处提示词组装点（trySwapPrompt / 方案切换 watch / genPromptPreview）按
  当前角色注入发色备注——与后端普通图生图同口径。
- **验证**：`test_prompt_gen` 新增 hair_note 优先级 / 注入 / ensure 保底与不叠加
  共 9 项；`test_pool` 新增 normalize 透传与编辑保存往返 4 项；
  `test_global_refs_swap` 三处 swap 组装点形状断言同步（并新增 hair_note 注入
  守卫）；`test_inline_js`（node --check）/ `test_html_integrity` /
  `test_template_compile` / `test_template_structure` / `test_webui_contract` /
  `test_drag_overlay` 全过。
- 版本 v0.71.8 -> v0.71.9。

## v0.71.8 (2026-11-19)

**紧急修复 v0.71.7 引入的整页白屏：SWAP_SCHEMES 相邻字符串缺 `+`（JS 不支持隐式拼接）。**

- **现象（用户）**：工坊页直接 `Uncaught SyntaxError: Unexpected string`（注入页 5233 行）
  ——整段内联脚本无法解析，页面白屏。
- **根因**：v0.71.7 给角色替换三档指令补挑染条款时，把 JS 多行字符串写成了 Python
  风格——`"...发型发色（含挑染、"` 换行后直接跟 `"渐变等多色发色的分布…"`,
  **JS 相邻字符串字面量不会像 Python 那样自动拼接，缺 `+` 就是语法错**。face /
  appearance / full 三档各一处，共 3 处；一处就足以让整个 `<script>` 块解析失败。
- **为何测试没拦住（流程教训）**：`test_inline_js`（node --check）能精确抓住这类
  错误，但 v0.71.7 发版时只跑了 `test_prompt_gen` / `test_webui_contract` /
  `test_global_refs_swap`——后两者只做正则断言不解析 JS，`test_template_compile`
  只编译 Vue 模板也不查脚本语法。**改 `index.html` 后必须跑 `test_inline_js`**，
  这条已作为硬规矩记入发版清单。
- **修复**：三处补上 `+`。文案内容与 v0.71.7 完全一致（挑染保全条款不变）。
- **验证**：`test_inline_js`（node --check 语法实检）/ `test_html_integrity` /
  `test_template_compile` / `test_template_structure` / `test_webui_contract` /
  `test_global_refs_swap` / `test_drag_overlay` / `test_mobile_responsive` /
  `test_theme_options` 九套全过；挑染条款经生产入口 `build_generation_prompt`
  实跑验证（local 链路指令含「头发带挑染…不得把头发涂成单一发色」）。
- 版本 v0.71.7 -> v0.71.8。

## v0.71.7 (2026-11-19)

**修复挑染 / 多色头发图生图被洗成单色：tags 有挑染证据时指令逐项点名保全发色分布。**

- **现象（用户）**：头发有挑染的角色（三月七、长离这类），图生图之后挑染大概率
  消失——即使提示词里写了「保留参考图的发型发色」。
- **根因**：句尾笼统的「发型发色不变」对编辑模型执行很弱。这与 v0.25.7 的
  「尾巴 / 兽耳被洗掉」同一机制——编辑模型重绘头发时最容易把多色抹成单一发色，
  **笼统的「保持辨识度」不够，必须逐项点名**（当时的解法就是把固有特征逐项写进
  每条指令，挑染此前没有享受同款待遇）。而挑染的证据链在角色 tags 里现成放着：
  `multicolored hair` / `gradient hair` / `two-tone hair` 等形状 tag +
  若干 `X hair` 颜色 tag（pink hair, red hair…）——只是从来没人读它。
- **修复（`prompt_gen.py`）**：
  - 新增纯函数 `hair_multicolor_info`（形状 tag 识别 + 从 `X hair` 抽颜色词，
    只认内置颜色表，`long hair` / `hair ornament` 之类不误判）与
    `hair_highlight_clause`（拼装保全子句）。触发条件：有形状 tag，**或颜色
    tag ≥ 2 个**（blonde hair + red hair 双色组合本身就是挑染证据）；单一
    发色的角色不加子句——保留描述本身有把头发拉去重绘的风险（v0.38.0 教训），
    无关角色不加噪。
  - 子句形如：「头发带挑染（粉、蓝），各发色的分布、分界与挑染条纹必须原样
    保留，不得把头发涂成单一发色」。
  - 三处接线：`build_local_instruction` 句尾（本地确定性链路）；
    `build_meta_prompt` 新增「挑染发色保全」字段；`_SYSTEM_PROMPT` 新增必写
    规则（LLM 链路）。
  - **预算同步放宽**：system 输出纪律 300→330 字、img2img sanitize 限额
    340→380——v0.37.0 的教训（预算不动，新增必写子句会被 sanitize 整条截掉）。
- **修复（`pages/waifu-console/index.html`）**：角色替换三档指令的「发型发色」
  处补「（含挑染、渐变等多色发色的分布，不得涂成单一发色）」——标准 / 彻底档
  从图2 带发型时挑染一起带走；保守档画布保留条款同样点名。
- **验证**：`test_prompt_gen.py` 新增挑染一组 13 项（形状识别 / 颜色抽取去重 /
  双发色触发 / 单色不触发 / hair ornament 不误判 / local+meta 接线 /
  system 规则 / 预算纪律），431 项全过；`test_webui_contract` /
  `test_global_refs_swap` 全过。
- 版本 v0.71.6 -> v0.71.7。

## v0.71.6 (2026-11-19)

**修复拖拽提示层再次卡死：新增「心跳兜底」，任何漏事件路径 1.2 秒内自愈 + Esc 手动收尾。**

- **现象（用户）**：没拖文件，页面却挂着「松手上传参考图 → xxx（角色详情·参考图）」
  的全屏提示层，切页也关不掉（v0.71.2 修过一次同类卡死，这次是另一条漏网路径）。
- **根因**：遮罩显隐靠 `dragenter`/`dragleave` 的**深度配平**收尾。但拖拽途中页面
  DOM 会被 Vue 重渲染（缩略图加载、tooltip 挂载等），悬停下的元素被删后它那条
  `dragleave` 永远不会来——深度恒 >0，遮罩就永久留着；且 `relatedTarget` 指向已删
  节点时既不是「离开窗口」（空值才强制收尾）也没有后续事件，v0.71.2 的捕获级
  drop/dragend 兜底同样接不到（OS 来源的拖拽根本不发 dragend）。触发本身不需要
  用户「真的拖文件」：任何带 Files 的拖拽掠过窗口即可点亮（误触 + 断配平 = 卡死）。
- **修复（`pages/waifu-console/index.html`）**：**心跳兜底**——真拖拽期间 `dragover`
  会持续高频触发，所以只要遮罩开着就盯一个 1.2s 看门狗：超过 1.2s 没有任何
  `dragover` 必然不是活拖拽，`resetDragVisual()` 强制收尾。实现：dragenter 点亮
  遮罩时布防、dragover 持续记录 `lastDragTs` 并保活、超时或遮罩已关即停；
  `resetDragVisual` 顺手清掉定时器；另挂 `keydown` Esc 手动收尾（沙箱无 alert，
  键盘事件可用）。这是最后一道防线，与既有的 drop/dragend 捕获兜底、
  relatedTarget 空值强制收尾共存——任何一条先到都能收，心跳负责兜住其余全部。
- **验证**：`tests/test_drag_overlay.py` 新增第 6 组守卫（心跳时间戳 / 超时收尾 /
  dragenter 布防 / dragover 保活 / 收尾清定时器 / Esc）；`test_drag_overlay` /
  `test_html_integrity` / `test_inline_js` / `test_template_compile` /
  `test_template_structure` / `test_webui_contract` / `test_mobile_responsive` 全过。
- 版本 v0.71.5 -> v0.71.6。

## v0.71.5 (2026-11-19)

**修复覆盖安装 / 重启「转圈半天」：资产登记改增量，启动不再全量重读图片库算哈希。**

- **现象（用户）**：上传安装包覆盖安装本插件要转圈很久才成功；其他插件同样的
  覆盖安装几秒完成。且这个耗时随使用时间越来越长。
- **根因（实测定位）**：`Store.migrate_relational` 的资产登记阶段（阶段 2/3）**每次
  启动都全量重跑**——把每一张立绘、每一张历史卡图、每张参考图、试画缓存**重新
  读盘计算 SHA-256**，再逐条 `register_asset`（该函数**每调用一次 COMMIT 一次**，
  Windows 上一次 fsync 约 10~20ms）。图片库随日常使用只增不减：几百张几 MB 的
  立绘 + 数千张卡图 = 每次安装 / 重启都要读几个 GB + 几千次 fsync。AstrBot 安装
  流程里 `initialize()` 是被 await 的，安装转圈时长 = 整个 initialize 耗时。
  本地桩环境实测（60 角色 / 300 立绘真文件 / 2000 流水 / 3000 卡图合成数据）：
  冷启动 6.8~8.5s，其中 `migrate_relational` 占 5.5s+（真机数据量大数倍至数十倍，
  即「半天」）；导入仅 0.25s、其余环节均 <0.5s——pip 依赖预检（已装跳过）与解压
  都不是瓶颈（moe_box requirements 更重也装得快，佐证）。
- **修复（`store.py`，增量登记）**：
  - 阶段 2（立绘）：assets 已有该路径且 sha256 非空、立绘行已挂 asset_id → 整行
    跳过（不读盘、不 UPDATE、不 COMMIT）。立绘 rel 含日期+seq+seed，同路径即同
    内容，跳过安全；缺登记 / 缺哈希的行走原路径补齐（新装用户一次性登记）。
  - 阶段 3（refs/cards/try_cache）：assets 已登记的路径直接跳过。旧文件哈希在
    assets 表之外没有任何消费方（全局核对过），无回算必要；卡图按天滚动，新
    文件照常登记。
  - 效果：老用户升级后的首次启动即走增量路径。实测同数据集 6.8~8.5s → **0.97s**
    （剩余大头是 `_prune_cards` 的 0.4s 目录 walk，量级可接受）。
- **验证**：桩包计时Harness（astrbot 懒加载桩 + 合成数据，冷/热各两轮）前后对比；
  `test_db_source` / `test_pack_collapse` / `test_import_pack` / `test_dedupe` /
  `test_profile_import` / `test_records` / `test_store_extra` 全过；`test_relational`
  33 项过、1 项「同步更新了字段」为 master 预存失败（stash 实证，与本版无关）。
- 版本 v0.71.4 -> v0.71.5。

## v0.71.4 (2026-11-19)

**角色替换固定指令文案优化：图片引用改自然语言「图1/图2」，罗列分隔「 / 」改顿号「、」。**

- **需求（用户）**：角色替换三档指令里的 `<image1>` / `<image2>` 标记改成「图1」「图2」这种
  自然语言引用；「头顶悬浮饰物 / 头环 / 发饰」这类罗列里的「 / 」改成「、」。
- **改动（仅 `pages/waifu-console/index.html` 的 `SWAP_SCHEMES` 一处，试画台与角色详情共用）**：
  - 三档 prompt（face / appearance / full）里全部 `<image1>` → 图1、`<image2>` → 图2；
  - appearance / full 两档的「头顶悬浮饰物 / 头环 / 发饰」→「头顶悬浮饰物、头环、发饰」；
  - 下拉提示文案（hint）同步：face 的「只换五官 / 脸型」、appearance 的
    「头顶悬浮物 / 头环」也统一顿号（提示文案本来就是图2/画布的自然语言口径）。
- **注意事项**：anima 侧（v7.8.21）Qwen 编辑规范文档写的是「多图必须用 `<image1>` 标记、
  禁用图1 类自然语言引用」——那只是它的 LLM 润色规范文案（代码层无任何 `<imageN>` 替换逻辑，
  本插件 raw_prompt=True 也绕过润色直送模型），与本次改动不冲突；真机出图效果如异常可回退本版。
  anima 仓库的规范文案是否同步改，由用户另行决定（不在本仓库范围）。
- **验证**：`tests/test_global_refs_swap.py` 守卫翻转——断言三档指令含「图1/图2」且全页不再出现
  `<image1>`/`<image2>` 标记（防回退），罗列断言收紧为「头顶悬浮饰物、头环、发饰」；
  `test_global_refs_swap` / `test_html_integrity` / `test_inline_js` / `test_template_compile` /
  `test_template_structure` / `test_webui_contract` 全过。
- 版本 v0.71.3 -> v0.71.4。

## v0.71.3 (2026-11-18)

**立绘卡片「停用」与「删除」拆开：停用不再二次确认，新增独立删除图标（保留两段确认）。**

- **需求（用户）**：立绘里删除和停用混在一起——同一个垃圾桶图标（tip 写「停用（软删除）」）
  还要二次确认，语义不清：想快速下掉一张图嫌麻烦，想真删又怕点到「停用」以为删了。
- **方案（前端 `pages/waifu-console/index.html`）**：
  - 启用中立绘的操作条由 5 键变 6 键：详情 / 封面 / 出卡源 / 转参考图 / **停用（新 pause 双竖条图标，
    点一下直接生效，不再两段确认——可随时恢复，误触无损失）** / **删除（垃圾桶，两段确认：
    文件进回收站 + 删行）**。垃圾桶图标从此只代表真删除。
  - `doDeletePortrait` 改名 `doDisablePortrait`（函数名跟上语义，删掉 `armDelete` 两段确认）；
    删除按钮复用 `doDeletePortraitHard`（与已停用卡片的「彻底删除」同款，armed key 同为 `hard:<file>`，
    两种卡片状态互斥不会冲突）。
  - `ICONS` 新增 `pause` 图标（feather 风格双竖条，与既有线性图标同族）。
- **方案（后端 `webui_api.py`）**：`/portraits/delete_hard` 原本拒绝启用中的行
  （「请先停用再彻底删除」），前端拆开后该限制失去意义——删掉 active 校验，只保留
  `confirm=true` 服务端强校验（两段确认仍是唯一防线）。被引用文件的安全网不变：
  `_delete_portrait_core` 照旧先把被引用文件另存 refs/ 保活、改写封面 / 出卡源等指针，
  删除走回收站可手动找回。
- **验证**：`tests/test_refs_move.py` 新增 `test_hard_delete_active_row`（启用行带 confirm
  直接彻底删除）；`test_webui_contract.py` 刷新链路守卫同步改名并纳入 `doDeletePortraitHard`。
  实测：`test_refs_move` 两个目标用例（点名直跑，该文件 `test_move_to_ref` 等用例为
  v0.68.0 卷收敛后的**预存失败**，与本版无关）/ `test_webui_contract` / `test_html_integrity` /
  `test_inline_js` / `test_template_compile` / `test_template_structure` /
  `test_mobile_responsive` / `test_theme_options` / `test_trash` 全过；
  `test_portrait_delete_safety` 仅剩的失败为「只剩一处硬 unlink」计数守卫（master 预存）。
- 版本 v0.71.2 -> v0.71.3。

## v0.71.2 (2026-11-18)

**修复全局图库拖拽上传后「当前页面不接收文件」全屏遮罩卡死、跨页关不掉。**

- **现象（用户）**：在全局图库把图拖进上传框上传完，整个工坊页一直盖着
  「当前页面不接收文件」的粉色全屏提示层，切到任何页签都还在，点不掉。
- **根因**：提示层（`dragOverlay`）此前只靠 document 冒泡级 `drop` / `dragleave`
  收尾；而全局图库的 `w-upload-panel` 在 `onDrop` 里先 `preventDefault()` 再
  `stopPropagation()`，drop 根本到不了 document，`dragDepth` 没归零、
  `dragOverlay` 一直是 `true`。该层是 `position:fixed; z-index:9999;
  pointer-events:none` 且没有关闭按钮，于是跨页残留、无从关闭。另外全局图库页
  不在 `dropTargetInfo()` 的白名单里，拖到上传框上方时文案也误报「不接收文件」。
- **修复（前端单文件 `pages/waifu-console/index.html`）**：
  - 新增 `resetDragVisual()` 统一清零 `dragDepth` / 关遮罩，并在 `window` 上用
    **捕获级** `drop` / `dragend` 监听兜底——捕获阶段先于目标组件执行，
    `stopPropagation` 拦不住，任何上传框完成拖拽都能收尾。此处只清视觉、不路由
    文件，避免与小 dropzone 双传；冒泡级 drop 的 `defaultPrevented` 防双传逻辑原样保留。
  - `dragleave` 在 `relatedTarget` 为空（拖拽离开窗口 / 取消）时直接强制收尾，
    堵住 `dragenter`/`dragleave` 配不平导致遮罩残留的另一条路径。
  - `dragenter` 落在 `.dropzone` 上时文案改为「松手上传到上传框」，不再误报
    「当前页面不接收文件」；非上传框区域仍保留原兜底文案。
- **验证**：新增 `tests/test_drag_overlay.py` 守卫；`test_drag_overlay` /
  `test_global_refs_swap` / `test_html_integrity` / `test_inline_js` /
  `test_template_compile` / `test_template_structure` / `test_webui_contract` /
  `test_mobile_responsive` / `test_theme_options` 全过。
- 版本 v0.71.1 -> v0.71.2。

## v0.71.1 (2026-11-18)

**修复 `/签到` 不触发联动：正则同时认裸词与带斜杠命令，优先级提到最高。**

- **现象（用户）**：两个插件的签到联动都开了，发裸词「签到」能联动抽老婆 + 星语签，
  但发 `/签到` 只有 get_px 的签到卡，联动完全不触发。
- **根因**：入口正则 `^签到$` 只覆盖裸词写法；且 `/签到` 会额外激活 get_px 的
  command handler，若其 `stop_event()` 先于本入口执行，联动就永远建不起后台任务。
- **修复**：`CHECKIN_LINK_RE` 改为 `^/?签到$`（裸词 / `/签到` 都认，兼容个别平台
  未剥 wake_prefix 的情况）；入口 priority 由 20 提到 **999**，确保抢在 get_px 之前
  `create_task`，后续它 stop_event 也不影响已建的联动任务。
- **验证**：`tests/test_checkin_link.py` 全过（含裸词/斜杠/非签到指令匹配断言），
  `test_schema.py`、`test_webui_contract.py` 回归全绿。

## v0.71.0 (2026-11-17)

**工坊页首套移动端适配：窄屏收起侧栏改横向页签条，网格 / 表格 / 弹窗 / 触屏操作全面收口。**

- **现象（用户）**：「移动端页面样式很烂」——手机上打开工坊，176px 固定侧栏吃掉近一半宽度，内容挤成一条；n-grid 写死 4/6 列、表格 nowrap 直接撑破卡片，hover 才浮现的操作条在触屏上根本看不到。
- **根因**：`pages/waifu-console/index.html` 从 v0.42.0 重构至今**一条媒体查询都没有**，`n-layout-sider :width="176"` 与所有 `:cols` 都是固定值；`.gal-ops` / `.cover-zoom` / `.av-zoom` / `.work-hint` 全靠 `:hover` 显示。v0.64.0 的 `grCols` 注释里写着「窄屏 CSS 媒体查询再降」，但那套媒体查询从未落地。
- **改动（前端单文件 `index.html`）**：
  - 新增 `.m-nav` 横向可滚页签条（≤768px 显示、侧栏 `display:none`），遍历 `menuOpts` 走 `onMenu`；刻意用纯 `div` + `button` 而非 `n-menu` / `n-space`——vendored naive 在 v-if 切换 + sandbox iframe 下有 keyed diff 错位前科。切页/服务端恢复页签后 `ensureMobileTabVisible()` 用 `nav.scrollTo` 把当前项滚到可视中央（不用 `scrollIntoView`，避免连带滚动外层 Dashboard）。
  - 视口高度 `100vh` → `100dvh`（避开手机地址栏收起时的底部裁切）；`.page-scroll` 内边距 22px→12px，`.sticky-head` / `.sticky-sec` 负 margin 同步收窄，避免固定头两侧留白。
  - n-grid（含 `.ov-grid`）窄屏强制两列 `!important` 覆盖 naive 的 inline style；瀑布流降 2 列、data-table 加 min-width + 横滚；`.rec-table` / `.kv-table` 块级横滚。
  - 抽屉全宽、弹窗限 `calc(100vw - 20px)`、图片选择浮层窄屏两列；横向 `n-space` 统一换行，定宽控件（`.batch-scope-slot` / `.prof-grid` / `.queue-row` / `.config-save-float`）收窄。
  - 触屏没有 hover：`.gal-ops` / `.cover-zoom` / `.av-zoom` / `.work-hint` 常驻可见；卡片图 max-height 320px→240px。
- **验证**：新增 `tests/test_mobile_responsive.py` 守卫（页签条契约 / 媒体查询 / 网格表格弹窗适配 / 触屏操作条 / sticky 同步）；`test_mobile_responsive` / `test_template_structure` / `test_html_integrity` / `test_inline_js` / `test_template_compile` / `test_webui_contract` / `test_theme_options` 全过。
- 版本 v0.70.0 -> v0.71.0。

## v0.70.0 (2026-11-17)

**清掉角色库页最后一批「卷」残留：删卷筛选、卷启停开关、X卷统计；角色只按类型管理。**

- **现象（用户）**：「为什么角色库还有卷的筛选和启用停用」——v0.69.0 虽把真源切到 DB、代码层删了 pack 维度，但前端角色库页还留着旧 UI。
- **根因**：这些是 v0.6.x 卷粒度时代的遗留，在 category 真源下已失效或冗余：①「角色卷」启停开关改的是卷 dict 的 `enabled`，而 DB 的 `save_pack_data` 根本没有 enabled 列，点了刷新就回弹（等于没用）；②「全部卷」筛选下拉按 `e.pack` 筛，而 pack 现在就是 category，与旁边的「类型筛选」重复；③统计里的「X 卷」是把类型数当卷显示。
- **用户拍板**：全删，且「按类型启停」能力不要（v0.68.0 口径：停用标签已替代——角色编辑抽屉打标签 + 配置页 `disabled_user_tags` 声明，命中者不入抽卡）。
- **改动（前端 pages/waifu-console/index.html）**：
  - 删角色库页 `filterPack` 卷筛选下拉 + 其过滤/watch/return 绑定；类型筛选（`filterCat`）保留。
  - 删「角色卷」pill 启停开关区 + `togglePack` 函数 + 死 CSS（`.pack-pill` 等）。
  - 删总览与角色卡统计里的「/ X 卷 · N 卷」文案。
  - **保留** `packOpts` 下拉选项源：批量补图「按卷范围」与作品发现「入卷」仍要用它选目标类型（pack 值 = category），仅把 label「全部卷」改成「全部类型」——这两处是选类型不是卷筛选，不能删。
- **改动（后端 webui_api.py）**：删 `/pools/set_pack` 路由与 `h_set_pack` handler（写卷 enabled 的无用 API）。
- **验证**：前端结构 / 内联 JS 语法 / 模板编译 / 契约 5 个守卫全过；后端 9 个核心测试（db_source/pack_collapse/import_pack/profile_import/records/pool/dedupe/draw/fairness）全过。
- 版本 v0.69.0 -> v0.70.0。

## v0.69.0 (2026-11-17)

**角色库真源切到 SQLite，`packs` 卷维度彻底删除——角色只按 `category`（类型）存。**

- **需求（用户）**：「一些数据没存数据库存 json，为什么不入库」→ 选定「角色库彻底改 DB 真源、去掉 pools/*.json 写入」；随后追加「卷这个维度应该删掉了，没有这个维度了」→ 选定「彻底删：角色只按 category 存，DB 内部不读写 pack_id/packs 表」。
- **边界决策（用户拍板）**：① JSON 格式（seed_pool.json / 导入 / 导出）的 `pack` 字段**保留兼容**（值=category），只是内部 DB 按 category 存；② `pack_id` 列与 `packs` 表**物理保留但代码完全不读写**，老库零迁移风险；③ 老用户升级后旧 JSON 只读冻结、种子继续对比补新、保留 DB→JSON 导出接口。
- **改动（store.py）**：
  - `save_pack_data(data)` 按 `data["pack"]`（=category）归位，不再写 packs 表；`_upsert_character` 去掉 pack_id，分组只用 `category`。
  - 灌库 `sync_pack_file` 传 `ignore_existing=True`（先到先得、后到的残留卷不洗掉先到者的 strategy/verified —— 实测不这么做会把富资产条目洗成空）。
  - `load_packs` / `load_pack_data` 按 `category` 分组，不再 join packs 表；抽 `_row_to_entry` 公共装配。
  - 新增 `find_entry` / `find_entry_category` / `save_entry`（单条跨类型移动，冲突即改 category）；`rename_pack` 直接改 characters.category；`delete_pack` / `prune_packs` 降为空操作（保留签名兼容）。
  - `migrate_relational(only_if_empty=True)`：仅 characters 空时灌 JSON，防止升级后二次启动用冻结底稿覆盖真源编辑。
- **改动（webui_api.py）**：
  - 两个总闸 `_load_pack_file` 改从 DB 读、`_json_save` 对 pools 卷直接写 DB（新增 `set_pack_save` 钩子），30+ 写入调用方零改动。
  - `migrate_pack_collapse` 改 DB 版（灌库时按自身 category 已自动收敛）；`h_save_entry` 简化成 `store.save_entry` 一步移动；`h_category_rename/delete` 去掉文件操作（底稿冻结）。
  - `h_import_pack` / 资料导入 / 作品发现 / 去重全部随两个总闸自动走 DB；修掉「资料导入新建角色 category=other 被随后 other 卷整卷写入删掉」的资产丢失（新建角色归入目标 pack）。
  - 新增 `/pools/export`（DB→JSON 导出）；调试模拟同口径。
- **改动（pool.py / main.py）**：`install_seed_pool` 加 `read_pack`/`save_pack` 回调，种子对比补新直接读写 DB；main 启动顺序重排为「建 Store → 一次性灌库 → DB 版卷收敛 → prune → 种子补新 → 挂 provider/save → register」。
- **升级后不能回滚到 v0.68.x**：旧版读 `data/pools/*.json`，而这些文件升级后冻结；升级后的编辑只在新 DB 里。旧 JSON 原样保留作人工底稿。
- **守卫**：新增 `test_db_source`（灌库一次/冻结底稿不污染/写入落 DB 不落文件/重开不回滚/导出/改名同步 category）；`test_drawable_candidates`；改写 `test_pack_collapse` / `test_relational` / `test_import_pack` / `test_profile_import` / `test_records` / `test_dedupe` 的断言为 category/DB 口径。`test_db_source`、`test_pack_collapse`、`test_import_pack`、`test_profile_import`、`test_records`、`test_store_extra`、`test_pool`、`test_drawable_candidates`、`test_dedupe`、`test_draw`、`test_fairness`、`test_webui_contract`、`test_schema`、`test_template_structure`、`test_html_integrity`、`test_inline_js`、`test_today_stats` 全过；`test_relational` 逻辑断言全过，仅 Windows 临时目录清理偶发文件锁噪音（既有环境问题）。
- 版本 v0.68.1 -> v0.69.0。

## v0.68.1 (2026-11-17)

**废除「当日已有立绘（复用）」：同一角色多人抽到，人人从立绘库随机挑不同的图。**

- **现象（用户）**：「为什么出现『当日已有立绘（复用）』，一个人抽到了，其他人都用这个人的」；追问「到底有没有随机，感觉每次都是第一张/最后一张」「第一天抽到的立绘，后续再抽到这个人要从剩余里随机，这个逻辑没忘吧」。
- **根因**：`draw.decision_of` 的第一条是 `if today_row is not None: return "reuse_today"`。`today_row` 来自 `store.portrait_by_date(char_id, date)`，**只按「角色 + 当天」查，不看是谁抽的**——某角色当天被 A 画出一张后，B/C/D 抽到同一角色全部被钉在那张上，直接 `src = data_dir / today_row["file"]`，把 v0.48.0 写好的 `portrait_cycle_pick`（按各人种子 + 用户历史已用图挑）整条短路。所以「人人不同 / 跨天从剩余挑」的代码一直在，只是永远走不到；用户看到的就是固定一张。
- **实测取证**（写修复前先跑真实代码）：300 个不同用户挑同一角色的 5 张图分布 `62/64/57/59/58`（均匀，非固定首末）；用掉第 1 张后跨天再抽 10 次一次都没回到它；同一人连抽 8 天序列 `4,3,5,2,1,5,1,4`（前 5 张全不同、抽满一轮才轮换）。确认挑图函数本身没问题，病灶只在 `reuse_today` 短路。
- **修复（后端）**：
  - `draw.decision_of` 删除 `reuse_today` 分支；`today_row` 参数保留兼容调用点、不再参与决策。新决策域 `skip / generate / from_pool`。**画不画新图始终只由 `gen_source_mode` 决定**，与「当天有没有被谁画过」无关。
  - `main._produce` 的 `reuse_today` 取图分支改成 `skip` 兜底（pool 库空、不画新图、提示后退出）；`from_pool` 照旧走 `portrait_cycle_pick`，人人不同、跨天避重、抽满轮换。
  - `pool` 模式库空自动换人：新增 `main._drawable_candidates`，在首抽与 `/换老婆` 选角**之前**剔除库空角色（候选里全是有图的人，种子照常抽）——自动换到有图的角色，**不消耗 `/换老婆` 每日次数**；全库无图时给可读提示。调试模拟 `webui_api._debug_simulate_core` 同口径过滤。
  - `mix` / `img2img` 决策原样不动（用户口径：只有图生图/混合才画图）。
  - 决策文案同步：`skip` = 「库空·跳过换人」；pool 取库写明「随机取图、避开这个人抽过的」；前端 `DECISION_LABELS` 加 `skip`，旧 `reuse_today` 映射保留仅供历史旧签显示（标注「旧版」）。
- **边界（已向用户说明）**：某角色库里只有 1 张图时，pool 模式按规则不画新图，谁抽都是那张（随机无从谈起）；要彻底每张不同需先在工坊补图把库攒起来。
- **守卫**：`test_draw` 改写 decision_of 断言（当日有图不再复用 / pool 库空 skip / pool 有图取库）+ 新增 skip 文案断言；`test_records` 模拟决策值域加 `skip`；新增 `test_drawable_candidates`（AST 抠真代码，验证 pool 剔库空 / mix·img2img 不过滤 / 全库无图 / 无 store 降级）。`test_draw` / `test_fairness` / `test_records` / `test_drawable_candidates` 全过。
- 版本 v0.68.0 -> v0.68.1。

## v0.68.0 (2026-11-17)

**卷收敛：卷=类型（可自定义），作品不再受限；标签替代卷的启停粒度。**

- **需求**（用户口径）：①「类型可以替代卷，卷是干啥的搞混了」——卷收敛为按
  类型的固定卷，卷对用户不可见，心智只剩「类型 + 作品」两层；②类型要能
  **自定义添加**（不止动漫/游戏/其他）；③单独启停的需求用**标签**实现更合适；
  ④「以后有其他作品咋办」——新表 scope 门禁（只认原神/鸣潮/异环）移除，
  任何新作品完整可见可抽可管。
- **类型注册表（工坊「类型管理」）**：内置 动漫(anime) / 游戏(game) /
  其他(other) 三个类型，可自定义添加 / 改名 / 删除（**删除仅限空类型**，
  内置不可动）；注册表落 `category_types.json`，`/pools` 与新增的
  `/categories*` 端点全站下发；类型名即卷 key（文件名安全过滤，限长 24）。
  `normalize_entry` 不再校验写死枚举（gal 一次性并入 game、空值落 other），
  改类型 = 编辑抽屉里改类型保存（v0.67.2 合并移动，不丢资产）。
- **卷收敛迁移（启动自动，幂等）**：非标准卷（wuthering_waves / gal / demo /
  imported…）按条目类型并入固定类型卷；同 id 冲突保留资产分高的一份；原卷
  文件整体移入 `data/_trash/<时间戳>/` 备份；停用卷的角色一并并入（日志提示
  可用标签 / verified 再排除）。`install_seed_pool` 的种子 gal 卷直接装进
  游戏卷（不再每次启动重建 gal.json 制造回收站垃圾）；stale 卷记录由
  `store.prune_packs` 清理。编辑保存 / 导入的 pack 参数强校验为注册表类型，
  堵住再造一次性卷的口子（JSON 自带 pack 字段不再生效）。
- **标签**：条目新增 `user_tags`（编辑抽屉可填，逗号分隔；新表经 extra_json
  往返）；配置键 `disabled_user_tags`（配置页「抽卡规则」分区），命中停用
  标签的角色不入抽卡候选（`candidates_for` 新增过滤，抽卡 / 重抽回放 /
  调试模拟 / 预览全链路生效）。
- **store scope 门禁移除**：`migrate_relational` / `sync_pack_file` 纳入全部
  作品（`series_scope` 参数保留兼容、不再生效）；新增 `store.rename_pack` /
  `delete_pack` / `prune_packs`。
- **导入改造**：目标卷下拉删除，只选类型；按最终类型分组落卷；跨类型已存在
  时跳过并提示「改类型请用编辑抽屉」（移动语义，保资产）；编辑抽屉删除
  「所在卷」下拉（改类型即移动）。
- **守卫**：新增 `tests/test_pack_collapse.py`（迁移合并 / gal→game / 回收站
  备份 / 幂等 / 同 id 择优 / 注册表增改名删 / rename_pack 三处联动 /
  prune_packs / 标签过滤）；`test_relational` 全量改写为「全部作品入库」口径；
  `test_pool` / `test_import_pack` / `test_dedupe` 同步新语义；模板编译 /
  HTML 完整性 / 契约全过。浏览器桩桥冒烟：类型管理添加自定义类型「小说」、
  导入类型下拉与 payload、抽屉改类型保存（pack=category、user_tags 随条目），
  全链路无新增异常。
- 版本 v0.67.2 -> v0.68.0（架构变更，Y 位递增）。

## v0.67.2 (2026-11-17)

**修复 v0.67.0 跨卷移动丢资产（参考图 / 头像 / 资料 / 封面全没，用户实测）+ 头像指针自愈。**

- **根因**：v0.67.0 的移动把「表单重建的条目」直接写进目标卷——编辑表单只托管
  部分字段（strategy 是重建的、cover / profile / avatar 不在表单里），旧条目上的
  `strategy.refs / refs_disabled / draw_ref`（参考图绑定与出卡源）、`cover`、
  `profile`、`avatar`、`added_at` 全部丢失；同卷编辑走 `merge_saved_entry` 所以
  没事，跨卷移动漏了这层合并。
- **修复**：移动 / JSON 级重复自愈统一走 `merge_saved_entry(旧条目, 表单条目)`
  ——与同卷编辑同一套合并语义：表单字段更新、旧条目的 strategy 键与
  cover / profile / avatar / added_at 全保留。入库日期只在两头都没有时才记今天。
- **头像指针自愈**：丢掉的 avatar 指针可以自动恢复——头像文件按
  `avatars/<角色id>.png` 确定性命名，文件都还在磁盘上。启动时扫描全部卷：
  avatar 为空但标准路径文件存在的条目，原位补回指针（幂等，只在有修补时写盘）。
- **守卫**：`test_import_pack` 移动用例升级为「旧条目带全量资产 + 表单只托管
  部分」的回归现场（移动后 refs / 出卡源 / 封面 / 资料 / 头像 / 入库日期逐项
  断言 + 同卷编辑不丢资产 + 自愈幂等），34 断言全过。
- **已丢数据的找回指引**：①参考图——文件都还在 data/refs/，角色详情 → 参考图
  页签的「未绑定图片」区逐张重新绑定（生成信息随 ref_meta 保留）；②头像——
  本版启动自愈直接补回；③立绘 / 抽卡记录 / 签到——按 char_id 存储不受影响；
  ④资料 / 封面 / 出卡源——确实丢了，需重新设置（资料可 AI 补写）。
- 版本 v0.67.1 -> v0.67.2。

## v0.67.1 (2026-11-17)

**修复挂载期必现的 Uncaught (in promise) TypeError（用户真机控制台报）。**

- **现象**：打开工坊页控制台必现一条 `Uncaught (in promise) TypeError: Cannot
  read properties of undefined (reading 'value')`，栈指向
  `loadAvatarThumbs ← loadOverview ← setup`。功能不受影响（总览正常出数据、
  下一次刷新就走通了），但每开一次页面都报一次。
- **根因**：`loadOverview();` 首屏调用写在 setup **前段**（定义处，5745 行），
  而它内部 `loadAvatarThumbs()` 依赖的 `avatarThumbsLoading` /
  `avatarThumbsLoaded` 等 ref 用 `var` 声明在 setup **后段**（~9350 行）——
  var 提升只把声明提上去、赋值不会，调用瞬间这些变量还是 `undefined`，
  读 `.value` 直接抛。异步函数里的同步段抛错 = 返回已拒绝的 Promise，
  无人接住 → unhandled rejection。
- **修复**：首屏调用挪到 setup **末尾**（`return` 前、与 `pollQueueTop()`
  同区），此时全部 ref 已初始化；其余四处 `loadOverview()` 都是挂载后的
  运行时调用（切页签 / 恢复页签），本就安全。
- **守卫**：`test_template_structure` 加两条源码断言——setup 末尾的调用必须在
  `var avatarThumbsLoading` 声明之后；旧「setup 前段 + // 首屏 注释」的调用
  形状不得回归。冒烟实测：修复前挂载必报 1 条 rejection，修复后 `__errs` 为空。
- 版本 v0.67.0 -> v0.67.1。

## v0.67.0 (2026-11-17)

**导入角色可选类型 / 默认并入其他卷；修复改卷报「id 与卷 X 重复」的假重复。**

- **需求 / 问题**：①导入角色没法选类型（用户口径：类型就「游戏 / 动漫」两大类）；
  ②编辑角色改「所在卷」报「id 与卷 X 中的角色重复」，但去那个卷里搜根本找不到；
  ③导入随手造一次性卷（本次鸣潮查漏补缺 8 人落进了 JSON 自带的
  `wuthering_waves` 卷，没有并入游戏卷）。
- **假重复根因（实测复现）**：v0.25.0 起读路径切 SQLite 新表，`characters.char_id`
  **全库唯一**；`h_save_entry` 的跨卷查重只跳过**目标卷**——把角色改到别的卷时，
  它自己在**原卷**的那行必然被扫出来 → 一律误报「id 与卷 X 中的角色重复」，
  且 X 就是角色当前所在卷（用户去目标卷里找当然「搜不到」）。所有跨卷移动
  保存全被这条查重拦死。
- **修复（改卷 = 跨卷移动）**：`h_save_entry` 先定位该 id 现在归属的卷（排除
  目标卷）；目标卷内已有同 id → 原位替换（同卷编辑，语义不变）；否则视为
  **移动**——先从原卷文件摘除并落盘（同步钩子删掉旧表行），再写入目标卷
  （同步钩子按新卷重建行）。**顺序不能反**：char_id 全库唯一 + 冲突
  「先同步的卷胜」，反了行会留在旧卷、界面上角色纹丝不动。返回值带
  `moved_from`；抽屉「所在卷」下加提示文案。
- **导入改造（`h_import_pack` + 前端弹窗）**：
  - 弹窗新增「类型」下拉（动漫 / 游戏 / 按条目自带，默认不指定）与「目标卷」
    下拉（**其他卷（默认）** / 现有全部卷 / 跟随 JSON 自带卷），替换原卷名
    手填框；结果条目带类型显示；
  - 后端：`category` 参数覆盖条目自带分类（非法枚举按未指定）；未选卷且
    JSON 没写 pack → 并入 **其他卷**（key=`other`，自动创建，标题「其他卷」，
    替代旧的 `imported` 兜底卷）；条目没写 series 且未指定作品 → 并入
    **「其他」作品**；指定现有卷 / 跟随 JSON 自带卷的行为保留。
- **守卫**：新增 `tests/test_import_pack.py`（跨卷移动：目标卷新增 + 原卷摘除
  + 新表行随同步落到目标卷；同卷编辑原位替换；导入默认其他卷 / 类型覆盖 /
  空 series 并入其他 / 现有卷并入 / 跟随 JSON 自带卷）；相关既有守卫
  （pool / relational / dedupe / 契约 / 模板 / HTML 完整性 / refs）全过。
  浏览器桩桥冒烟：弹窗两个下拉默认值正确，默认导入 payload
  `pack:"other"`，切「动漫 + 游戏卷」后 payload 变为 `pack:"game",
  category:"anime"`，全链路无新增异常。
- 版本 v0.66.0 -> v0.67.0。

## v0.66.0 (2026-11-17)

**参考图删除全站统一停用口径；萌绘忙时排队等待空闲，不再直接报错。**

- **需求**：①v0.65.0 只改了角色详情，试画台选图弹窗 / 编辑抽屉的删参考图还是
  旧的「解绑 + delete_file 送回收站」硬语义；②萌绘正在画图时本插件再提交会
  直接报错（萌绘侧「单张等待硬上限」与本方 `wait_for(draw_timeout)` 都可能把
  等待掐断），按口径应加入队列等萌绘空闲再出图。
- **停用口径统一（前端）**：编辑抽屉删除改 `refs/disable`（函数更名
  `disableDrawerRef`，主参考本地表单同步清空）；试画台选图弹窗删除改
  `refs/disable`（`WImagePicker` 新增 `delLabel` prop，参考图弹窗角标显示
  「停用 / 确认停用」，hint 文案同步）；已无模板引用的旧 `unbindGalRef` /
  死代码 `deleteTryRef` 一并下线 / 统一——全页 `refs/unbind` 调用清零，
  解绑 / 恢复 / 彻底删除唯一入口收敛到角色详情「已停用参考图」区。
- **萌绘忙排队等待（后端 `draw.py` + 接线）**：
  - 新增 `anima_queue_ahead()`：防御性反射读取萌绘本地队列
    （`_server_pending`，解析工作流 → 定位服务器 → 队列深度，含正在生成）；
    萌绘未装 / 版本结构变化 / 解析异常一律返回 -1，绝不让探测把出图搞挂；
  - 新增 `wait_anima_idle()`：提交前轮询（3s 间隔）直到队列空闲；
    等待放在 `generate_portrait` 计时起点之前——**不占 draw_timeout、
    不进耗时统计**（抽卡 / 工坊单张 / 批量补图 / 头像全链路覆盖）；
  - 预算耗尽仍忙 → 返回「等待空闲超时，仍尝试提交」并照常提交
    （回落旧行为，萌绘侧动态等待兜底），绝不抛异常打断队列；
  - 新配置键 `anima_queue_wait`（默认 600s，0 = 关闭预等待）：
    `_conf_schema.json` + `main._draw_cfg` + 前端配置页「萌绘生图」分区三处同步；
  - 等待状态可见：`generate_portrait` 新增 `progress(note)` 回调——工坊任务
    （试画 / 生成立绘 / 头像）写 `queue_note` 经 `/queue/list` 与 `/jobs/status`
    上报，队列面板 running 行实时显示「萌绘忙：排队等待空闲（前面 N 个任务，
    已等 Xs）」；批量补图逐行写 `note`（不动 status，snapshot 的 done/failed
    统计口径不被新状态值污染）。
- **守卫**：新增 `tests/test_anima_queue_wait.py`（反射四态 / 忙→空闲 /
  空闲直提交 / budget=0 关闭 / 预算耗尽返回超时说明 / 源码级「等待在 t0 之前」
  断言）；`test_webui_contract` 抓到新键漏登记配置分区（正是该守卫的用途）。
  真机冒烟：抽屉停用、选图弹窗「停用 → 确认停用 → refs/disable」、队列面板
  等待提示、参考图页签回归，全过；`refs/unbind` 全程零调用。
- 版本 v0.65.0 -> v0.66.0。

## v0.65.0 (2026-11-17)

**角色详情参考图删除改软删除：与立绘同款「停用 / 启用」，彻底删除才进回收站。**

- **需求 / 问题**：参考图旧「删除」是硬语义——角色详情的垃圾桶只解绑（图变成
  「未绑定图片」孤儿，库面上凭空消失），试画台删图还带 `delete_file` 直接把
  文件送回收站；而立绘早就是「停用（软删除）→ 恢复 / 彻底删除（进回收站）」
  的两段式。用户口径：参考图删除也做成和立绘一样。
- **方案（后端 `webui_api.py`）**：条目 `strategy` 新增 `refs_disabled` 停用清单
  （与 `refs` 并列，编辑表单 merge 只更新提交的键，`改个名字保存` 不会冲掉它，
  `pool.ref_paths` 也不含它——停用图不参与生成、不计资产分）：
  - 新端点 `refs/disable`（`_disable_ref_core`）：`refs → refs_disabled`，主参考
    `ref` / 出卡源 `draw_ref` 指向它时一并清空（与解绑同处理，不留死链）；
  - 新端点 `refs/enable`（`_enable_ref_core`）：`refs_disabled → refs` 回到备选
    （不自动还原主参考，与立绘恢复口径一致）；
  - 新端点 `refs/delete_hard`（`_delete_ref_hard_core`）：仅对已停用的开放且必须
    `confirm=true`；摘绑定后文件移入回收站（meta 记 `char_id`，清单显示归属）；
    摘完仍被其他角色 / 作品封面引用时文件保留只摘绑定（v0.9.10 共用图守卫）；
    `portraits/` 路径照旧拒绝（立绘去立绘页删）；
  - `refs/list` 新增返回 `items_disabled`（`items` 仍只含启用中的——试画台 /
    抽屉等选图面自动看不见停用图）；`_path_is_referenced` 与 `_orphan_items`
    都把 `refs_disabled` 算作持有引用：停用图不出现在「未绑定图片」里，
    不会被孤儿清理误删。
- **方案（前端 `pages/waifu-console/index.html`）**：参考图页签垃圾桶按钮改
  「停用（软删除：不参与生成，文件与绑定保留，可随时恢复）」；网格末尾新增
  「已停用参考图」区（`is-disabled` 置灰，同立绘墙口径），停用卡只提供
  「恢复启用」与「彻底删除（摘停用绑定 + 文件进回收站）」两颗按钮；页签计数
  与说明文案同步。已停用图**不进** `galRefsView`——生成源推导、已选清理等
  下游仍以「启用中」为准。
- **守卫**：新增 `tests/test_refs_soft_delete.py`（停用/启用移动语义与互斥、
  主参考/出卡源联动清空、彻底删除 confirm 强校验 + 回收站 meta 归属、
  共用图文件保留、停用图不算孤儿且 `refs_disabled` 算引用、编辑保存保留
  停用清单、`refs/list` 双清单形状）；`test_refs_move` / `test_trash` /
  `test_pool` / 模板编译 / 模板结构 / HTML 完整性 / WebUI 契约 / 内联 JS
  全过。真机冒烟：桩桥 + 浏览器实测停用 → 恢复 → 彻底删除三链路与置灰渲染。
- 版本 v0.64.0 -> v0.65.0。

## v0.64.0 (2026-11-16)

**全局图库封面更清晰；瀑布流列数可手动设置（自适应上限也提高）。**

- ① **封面发糊**：v0.62.0 瀑布流封面直接沿用列表缩略 `_thumb_cached(fp, 420)`，
  宽卡上被拉大后明显糊。`h_global_refs_list` 现在每项单独给一份 1000px 高清
  `cover`（带 mtime+size 缓存，路径不命中旧缓存），卡片模板用 `:src="r.cover || r.thumb"`；
  图片选择弹窗仍用 420px `thumb`，不为首屏把每张图都按 1000px 拉一遍。
- ② **只有 3 列**：原 `grCols` 按数量自适应，≤10 张只给 3 列——正是图库常见
  区间，想多列只能改代码。现在上传固定条里加「列数」下拉：`自适应 / 2~8 列`，
  偏好写进 `/ui_state` 的 `gr_cols`（sandbox iframe 不能用 `localStorage`，
  与页签记忆同走服务端），改动即时写盘、刷新自动恢复；`menu` 改为可选，
  只改列数时前端不再被迫带页签。自适应上限同时从 5 提到 6
  （≤4→2、≤10→4、≤20→5、再多→6）。
- 守卫：`tests/test_image_picker.js` 新增 cover 接入、列数下拉挂载 / 暴露、
  `gr_cols` 读写、`grCols` 手动优先与自适应列数真跑求值；
  `tests/test_global_refs_swap.py` 新增后端 1000px `cover` 字段与 `gr_cols`
  范围钳制（2~8，越界归 0）断言。内联 JS / 模板编译 / 模板结构 / HTML 完整 /
  WebUI 契约 / UI / 图片选择 / 全局图库全过。
- 版本 v0.63.0 -> v0.64.0。

## v0.63.0 (2026-11-16)

**头像墙点头像直接进详情；进详情加加载动画；顶部头像改成看大图。**

- ① **头像墙点击直进详情**：原版点头像本身只弹出大图，要进详情得点右下角小小的
  「详情」角标，不顺手。现在 `.av-tile` 整块（含头像）点击都走 `gotoGallery(e.id)`
  直接进角色详情；看大图移到头像右上角放大镜 `.av-zoom`（悬停出现，
  `@click.stop` 拦住不误进详情），文字头像兜底不变。
- ② **进详情加载动画**：切角色 / 首次进详情要等 `portraits/list` + `refs/list` +
  `char/summary` 并行返回（1~3 秒）。原来只有头部一个灰字「载入中…」和各页签内
  的骨架，容易觉得卡住。现在头部角标加旋转小圈 `.gal-spin`，固定页签下方加
  一条流动进度条 `.gal-loadbar`（所有页签可见、不挡操作），与已有骨架叠加，
  明显知道在加载。
- ③ **顶部头像改用法**：角色详情右上那张头像原来是点一下跳到「资料」页签，
  用处不大。现在改成点击弹出头像大图（`openCharAvatarViewer(null)`，与资料页 /
  图库页的头像点击一致）；换头像仍在资料页签的「上传头像 / 从立绘参考图裁取 /
  AI 生成」三个入口。
- 顺带：修正 `test_ui_v042` 里一条陈旧断言（私聊 guard 数量写死 `==2`，现为 `>=2`，
  语义不变——该断言此前一直是红的，与本次无关）。
- 守卫：`tests/test_template_structure.py` 新增——头像墙整块进详情且旧「详情」角标
  已撤、放大镜看大图、加载旋转圈+进度条动画、顶部头像看大图而非跳 tab。内联 JS /
  模板编译 / 结构 / HTML 完整 / WebUI 契约 / UI / 图片选择全过。
- 版本 v0.62.0 -> v0.63.0。

## v0.62.0 (2026-11-16)

**身份图可选立绘；全局图库改瀑布流排版，上传区固定不随滚动。**

- ① **角色参考图支持选立绘**：此前两处身份图（图2）弹窗只列已绑定参考图——试画台
  `tryRefPickerItems` 来自 `refs/list`（只有参考图），角色详情 `galSwapCharPickerItems`
  又显式过滤掉 `kind === "portrait"`。用户要求立绘也能当身份来源。
  - 试画台：`loadTryRefs()` 改为 `Promise.all` 并行拉 `refs/list` + `portraits/list`
    （`char_id = tryCharId`，条目的 id 就是角色 id）；新增 `trySwapCharPickerItems`
    = 参考图 + 该角色立绘（立绘用 `abs` 当 path、标注「立绘 · #序号」、只收 active
    且存在的），身份弹窗改用它，缩略图兜底也加 `tryPortraits`。
  - 角色详情：`genSources` 本就含 portrait 项（path=abs、thumb 可用），
    `galSwapCharPickerItems` 去掉 `kind !== "ref"` 过滤、只去重并标注「参考图 / 立绘」。
  - 两处弹窗标题改「参考图 / 立绘」，hint 说明按当前方案迁移身份特征。
- ② **全局图库瀑布流**：原 `<n-grid :cols="5">` 定 5 列 + 封面强制 4:3，图少时卡片
  稀、图多时长短图留白。改 CSS columns 瀑布流（`.gr-waterfall`，`break-inside:avoid`），
  封面按原图 `width/height` 比例铺；列数 `grCols` 按图库数量自适应（≤4→2、≤10→3、
  ≤20→4、再多 5），不做分页，参考角色库卡片墙。
  - 上传区（说明 + `w-upload-panel`）包进 `.gr-toolbar`（`position: sticky; top: 0`
    + 不透明背景遮住滚上来的卡片），滚动卡片墙时固定不跟随。
  - 卡片容器从 `n-space` 换 `div`（沿用「v-if 兄弟撞 key」纪律）。
- 守卫：`tests/test_image_picker.js` 真跑两个候选 computed——角色详情应含 ref+立绘且
  去重、试画台应=参考图+启用立绘（停用排除）、立绘项 path/label 正确；新增瀑布流 /
  固定条 CSS、`grCols` 自适应、全局图库段内无 `n-grid` 等守卫。内联 JS / 模板编译 /
  模板结构 / HTML 完整 / WebUI 契约全过。
- 版本 v0.61.0 -> v0.62.0。

## v0.61.0 (2026-11-16)

**角色替换从「固定只换脸」升级为三档方案可选，默认档补上体型 / 头发 / 头顶饰物跟随图2。**

- 需求：用户实测 v0.60.4 的「只换脸」仍不够——**角色体型、头发、头顶悬浮物
  （头环之类）属于角色固有外观，应该跟随图2**；服装 / 动作 / 表情仍跟随画布。
  并要求「出几套方案我可以选」。
- 实现：`SWAP_INSTRUCTION` 常量改为 `SWAP_SCHEMES` 三档方案表 + `swapSchemePrompt(key)`：
  - `face` 保守 · 只换脸：五官/脸型用图2，头发/体型/头饰/服装/动作/表情全用画布（=v0.60.4）
  - `appearance` 标准 · 换脸+体型+发型头饰（**默认**）：五官脸型、发型发色、头顶悬浮
    饰物/头环/发饰、体型身材轮廓用图2；服装/动作/表情用画布
  - `full` 彻底 · 连服装一起换：上述全部 + 服装配饰用图2，只保留画布的姿势动作与背景
- 共享状态 `swapScheme`（默认 `appearance`），试画台与角色详情两处 swap 面板各加一个
  方案下拉 `swapSchemeOpts` + 当前档说明 `swapSchemeHint`；两处生成提示词都走
  `swapSchemePrompt(swapScheme.value)`，`promptSource` 标注当前方案。
  加 `Vue.watch(swapScheme, …)`：换档立即同步刷新两处已生成的提示词（不动 tryStep /
  galPromptConfirmed，避免打断编辑）。
- 每条指令都是完整 prompt（`raw_prompt` 原样送工作流），三档各自写全画布保留项与
  图2 接管项，不再有单一固定指令。
- 守卫：`tests/test_global_refs_swap.py` 重写指令段——校验三档齐全、标准档含
  体型/发型/头顶饰物、服装动作表情仍归画布、默认档为 appearance、方案函数回退、
  两处下拉与 watch 同步、旧「表情跟随 image2」措辞不得回归。内联 JS / 模板编译 /
  模板结构 / WebUI 契约 / HTML 完整 / 图片选择全过。
- 版本 v0.60.4 -> v0.61.0。

## v0.60.4 (2026-11-16)

**纠正 v0.60.1：角色替换只换脸——画布的服装、动作、表情全部保留原样。**

- 需求澄清：v0.60.1 我把用户反馈的「角色表情没有跟随」理解成了「表情要跟随角色
  参考图 image2」，于是指令里加了「表情与神态同样跟随 `<image2>`，不要用
  `<image1>` 的表情」。用户明确否决：**「我要的是跟随画布的服装、动作，表情等等，
  现在越画越回去了」**——正确语义是只把脸换成角色，画布上的服装、动作姿势、
  表情神态、背景光线一律保持原样。
- 修复：`SWAP_INSTRUCTION` 重写——画布侧明确列全「构图、人物姿势与动作、服装与
  配饰、面部表情与神态、背景、光线、镜头视角与画风，一律不改」；image2 侧收窄为
  「只换脸部身份——五官长相、脸型与发型发色」；再补一句「服装、动作姿势、表情
  神态一律以 `<image1>` 画布为准，不要带 `<image2>` 的服装、动作或表情」。
  v0.60.1 那两句错误措辞全部移除。试画台 / 角色详情共用的单一常量，两处同时生效。
- 同步文案：两处选图弹窗 hint 改为「只迁移五官 / 脸型 / 发型发色，画布的服装、
  动作、表情全部保持不变」；两个 swap 面板说明也写明只换脸、其余保持原样。
- 守卫：`tests/test_global_refs_swap.py` 反转 v0.60.1 的断言——现在校验指令明确
  「服装/动作/表情以 image1 画布为准、不带 image2 的」、image2 限定为脸部身份、
  且不得再出现「表情跟随 image2」的错误措辞。指令守卫 / 内联 JS / 模板编译 /
  模板结构 / 图片选择全过。
- 版本 v0.60.3 -> v0.60.4。

## v0.60.3 (2026-11-16)

**修：图2选完图仍显示占位「图」；已选卡片点击区域拆分（缩略图看大图 / 文字进弹窗）。**

- 现象（用户截图）：角色详情角色替换里，①画布缩略图正常，②身份却只有占位「图」，
  标签显示 `gen_..._ganyu.png` 这种没有可读名的路径；另外整块卡片都能点，点图也是进
  选择弹窗，与页面「生成源」条「点图片看大图、点文字选中」的约定不一致。
- 根因 ①：`pickThumbOf` 靠路径反查缩略图。`gen_` 前缀图是立绘转入参考图，ref 行的
  `thumb` 可能为 null，仅查 `genSources` 又找不到同名可用缩略图，于是落回占位。
  更隐蔽的是换角色 watch 只清了 `galRefsSel` / refs / 提示词，**没清 `galSwapChar`**，
  换角色后 ②身份 残留上一位角色的路径——既没名字也没缩略图。
- 根因 ②：`WPickThumb` 整个是 `<button onClick=进弹窗>`，缩略图没有独立的看大图入口。
- 修复：① 四个 picker 确认回调（试画台 global/char、角色详情 global/char）在写入 path
  的当下把对应 item 的 `thumb` 一起存进新 ref（`*Swap*Thumb`），按钮优先用存下来的，
  `pickThumbOf` 退回路径归一 + **文件名兜底**（跨表按 basename 找可用缩略图）；
  ② 换角色 watch 同步清 `galSwapChar` / `galSwapCharThumb`；
  ③ `WPickThumb` 根元素改 `div`，缩略图 `img` 绑 `preview`（emit path+label → 看大图，
  占位块无 path 时放行到根节点进弹窗），文字区绑 `click` 进选择弹窗；四处挂载补
  `:path` 与 `@preview`，文案同步改「点图看大图 / 点文字重选」。
- 守卫：`tests/test_image_picker.js` 真跑 WPickThumb render，断言看大图 emit preview、
  文字区 emit click、占位块不 emit preview；新增四个确认回调必须存 thumb、换角色必须
  清 galSwapChar 等守卫。前端 JS / 模板编译 / 模板结构 / HTML / 契约 / 全局图替换 /
  schema 全过。
- 版本 v0.60.2 -> v0.60.3。

## v0.60.2 (2026-11-16)

**修：角色替换不再传「重绘强度」——Qwen Edit 双图编辑根本不支持这个参数。**

- 背景：v0.60.1 修表情跟随时，我在发布说明里建议「表情仍偏画布就把重绘强度从
  0.75 往上调」——这是错的。用户指出 Qwen Image 2.1 图片编辑工作流不支持
  denoise，调它无效，这个建议会白费时间。
- 根因：swap 模式强制 `strategy_type: "img2img"` 让萌绘走双图链路，但 override 里
  仍按普通 img2img 的习惯塞了 `denoise`（试画台 `trySwapDenoise=0.75`、角色详情
  `galDenoise=0.75`），界面上也摆着「重绘强度」输入框。Qwen Edit 工作流不读这个
  参数，传了是被忽略的无效值；更糟的是它给人「调这个能改表情」的错误暗示。
- 修复：① 试画台 swap 面板移除 `trySwapDenoise` 控件、overrideOf 的 swap 分支不再
  注入 denoise；② 角色详情「重绘强度」控件改为仅 `galMode === 'img2img'` 显示、
  swap override 不再注入 denoise；③ 两处 swap 面板补说明「走 Qwen Edit 双图编辑，
  不支持重绘强度，改动范围由提示词指令控制」。普通 img2img 重绘的 denoise 不受影响。
- 守卫：`tests/test_global_refs_swap.py` 新增——两处 swap override 不得含
  `denoise`、swap 模式不得显示重绘强度控件。全局图替换 / 内联 JS / 模板编译 /
  模板结构 / WebUI 契约 / 图片选择全过。
- 版本 v0.60.1 -> v0.60.2。

## v0.60.1 (2026-11-16)

**修：角色替换出图表情不跟随角色参考图。**

- 现象：角色替换（swap）出来的图，身份/五官/发型换了，但表情还是画布图原来的——
  用户反馈「角色表情没有跟随」。
- 根因：`SWAP_INSTRUCTION`（Qwen 双图编辑固定指令）把表情归到了画布侧。原句
  「完整保留人物姿势……一律不改」+「除人物身份外不做任何其它改动」，模型据此
  把面部表情也当作「画布要保留的部分」，只换五官不换神态。表情/神态本就属于
  角色身份表现，应跟 `image2` 走。
- 修复：指令中补一句「人物面部表情与神态同样跟随 `<image2>`，以 `<image2>` 为准，
  不要用 `<image1>` 的表情」，并把兜底句从「除人物身份外不做任何其它改动」改为
  「除人物身份与表情外不做任何其它改动」。指令是试画台 / 角色详情共用的单一常量，
  后端 `raw_prompt` 原样透传，改一处两处生效。denoise 两处默认 0.75，无需调整。
- 守卫：`tests/test_global_refs_swap.py` 新增两条——指令须含表情/神态跟随
  `<image2>` 的明确措辞、且不得再用「除人物身份外……」压制表情。全局图替换 /
  内联 JS / 模板编译 / 图片选择全过。
- 版本 v0.60.0 -> v0.60.1。

## v0.60.0 (2026-11-16)

**选完图片直接看到图；角色详情的角色替换也同步成图片弹窗，不再是老下拉。**

- ① **选中后展示缩略图**：此前试画台 swap 的「① 画布 / ② 身份」和 img2img 已选条
  只显示文件名，选完看不出选了哪张。新增全局组件 `WPickThumb`（缩略图 + 短标签 +
  序号，点击重新选），三处共用：试画台 swap 两个按钮、角色详情 swap 两个按钮；
  img2img 已选条每个 chip 也加缩略图。缩略图经 `pickThumbOf(path, lists)` 从
  `globalRefs` / `tryRefs` / `genSources` 里按 `_samePath` 归一找（绝对 / 相对混存
  也能命中），没有则显示占位「图」。
- ② **角色详情同步图片弹窗**：角色详情「角色替换」原来是两个纯文本 `n-select`
  （`galSwapGlobal` / `galSwapChar`），与试画台 v0.58 起的表情弹窗脱节。现在换成
  两个 `WImagePicker` 弹窗（与试画台同款）：全局图候选复用 `trySwapGlobalPickerItems`，
  角色身份候选新增 `galSwapCharPickerItems`（口径沿用原下拉——只取 `kind === "ref"`
  的本角色参考图，不含立绘）。选中值仍回写同一对 ref，出图 override 与
  `[全局, 角色]` 图序不变。
- `tryNameOf` 同时覆盖 `genSources`（角色详情拿得到可读名），路径比较改 `_samePath`。
- 守卫：`tests/test_image_picker.js` 新增——`WPickThumb` 真跑 render 校验缩略图 img
  存在、四处挂载齐全、角色详情 swap 无残留老下拉、两个 picker 已挂、setup 已暴露
  全部新键、`galSwapCharPickerItems` 口径只含 ref 不含立绘。前端 JS / HTML / 模板
  编译 / 结构 / 契约 / 全局图替换 / schema 全过。
- 版本 v0.59.3 -> v0.60.0。

## v0.59.3 (2026-11-16)

**修：试画台「确认提示词」整块重复渲染多份（用户截图实测 4 份）。**

- 现象：进试画台第 2 步，操作步骤行、提示词文本、「来源」行、开始试画按钮整组重复
  出现 4 次；`n-steps` 进度条本身正常。
- 根因：试画台三步流的外层容器是 `<n-space vertical size="medium">`，里面直接放着
  `<div v-if="tryStep === 1">` / `=== 2` / `=== 3` 三个互斥分支。vendored naive 的
  Space 给每个槽子元素包一层 div 且 key 全是字面量 `1`，`tryStep` 在 1/2/3 间切换时
  keyed diff 全撞同一 key → 错位补丁 → DOM 节点被复制且不回收。这与本项目
  v0.9.8「分群绑定」页签、批量头像预览弹窗踩的是同一个坑，只是这次漏在了试画台。
- 修复：该容器换成 `<div class="stack">`，间距由既有 `.stack > * + *`（12px）提供，
  视觉与 `n-space vertical size="medium"` 一致；闭合标签同步改 `</div>`。
- 守卫：`tests/test_template_structure.py` 新增两条——试画台步骤容器不得是
  `<n-space vertical size="medium">` 且必须是 `div.stack`，三个 `tryStep` 分支都还在。
  模板编译 / 模板结构 / 内联 JS / HTML 完整 / WebUI 契约 / 全局图替换 / 图片选择全过。
- 版本 v0.59.2 -> v0.59.3。

## v0.59.2 (2026-11-16)

**修：试画台选图弹窗「明明有数据却空白」——真正根因是数据源没加载，不是渲染层。**

- 现象：v0.59.1 把 `WImagePicker` 从 `NS.NModal` 改成自绘浮层后，弹窗壳（标题 / 提示 /
  按钮）正常出现，但三处选图弹窗仍显示「这里还没有图片」；而「全局图库」页和角色详情
  「参考图」页都能看到图。说明 `items` prop 是空数组，不是 slot 丢失。
- 根因 ① **`globalRefs` 首屏根本没加载**：启动只有 `loadAll()`（=`fetchPools()`）+
  `loadGallery/loadConfig/...`，`loadGlobalRefs()` 只在 `refreshAll()` 和手点「全局图库」
  页签时调用；`restoreUiMenu()` 又直接写 `menu.value` 绕过 `setMenu()`。用户从「试画台」
  直达并点「全局参考图（画布）」时，列表仍是初始 `[]`。
- 根因 ② **swap 模式把 `tryRefs` 清空了**：`tryCharId/tryMode` 的 watcher 仅在
  `tryMode === "img2img"` 时 `loadTryRefs()`，其余模式（含「角色替换」）走
  `else { tryRefs.value = []; }`。而角色替换的「图2 身份」选择器正是从 `tryRefs` 取，
  所以角色参考图弹窗必空（角色详情里的 11 张是另一份 `drawerRefs`，不受影响）。
- 修复：① 首屏 `Promise.all` 增加 `loadGlobalRefs()`；menu watcher 补
  `m === "global_refs"` 分支覆盖页签记忆恢复。② watcher 条件改为
  `v[1] === "img2img" || v[1] === "swap"`，swap 也拉该角色的参考图（清空 overrides
  仍只在 img2img 做，避免误伤）；无角色时才清空。顺手把误写成 v0.60.0 的注释改回 v0.59.1。
- 守卫：`tests/test_image_picker.js` 新增两组——加载时机（首屏 / menu watcher / swap
  分支）+ 真跑 `tryRefPickerItems`、`trySwapGlobalPickerItems` 两个 computed，源数组有
  数据时 items 必须非空且 path 不丢。前端 JS / HTML / 模板编译 / 结构 / 契约 / 角色替换
  / UI 全过（注：`test_ui_v042` 的「私聊开关」断言因 main.py 现有 3 处 guard 而测试写 2
  处，属既有的陈旧断言，与本次无关）。
- 版本 v0.59.1 -> v0.59.2。

## v0.59.1 (2026-11-16)

**修：试画台图片选择弹窗空白；全局图库卡片重排，加标签不再撑乱布局。**

- ① **弹窗空白（bug）**：`WImagePicker`（v0.58.0）用 `h(NS.NModal, {...}, {default, action})`
  在 render function 里给 naive 的 dialog preset 传 slot——vendored naive-ui 不转发这两个
  slot，弹窗壳出来了、网格内容全丢，所以全局图 / 角色参考图 / img2img 三处选图弹窗都是空的
  （数据其实在，只是没渲染进弹窗）。改为**自绘浮层**（`.picker-overlay` / `.picker-dialog`，
  纯 div + h，与久经考验的 lightbox 同路），内容作为真实子节点直接渲染，不再依赖 naive
  的 slot 转发；`show=false` 返回 null 不常驻遮挡；点遮罩 / × / 取消关闭。
- ② **全局图库样式**：卡片改「封面 4:3 + 信息区 + 操作行」三段布局，缩略图裁切保构图、
  序号角标、hover 抬升；备注改叫「标签 / 备注」，定高两行省略号。
- ③ **加标签不撑布局**：原来点备注在卡片内嵌输入 + 保存/取消按钮，展开就把该卡片撑高、
  整行网格错位。改成独立「编辑标签 / 备注」弹窗（`grNoteOpen`），卡片高度恒定。
- 守卫：`tests/test_image_picker.js` 增补——禁止再用 `NS.NModal`、校验自绘浮层结构、
  `show=false` 隐藏、备注弹窗存在且卡片无内嵌编辑器。前端 JS / HTML / 模板 / 结构 /
  契约 / 角色替换守卫全过。
- 版本 v0.59.0 -> v0.59.1。

## v0.59.0 (2026-11-16)

**头像改为直接生成正方形（默认 1024×1024，尺寸可配），不再「画竖图再裁方」。**

- 原链路：头像生成沿用立绘尺寸（700×1200 竖图），再用 `crop_square` 偏上裁成
  512×512。竖图里的脸常被裁掉一截、细节也只剩 512。用户要求直接按方形出图、
  尺寸可配默认 1024。
- 新配置 `avatar_size`（int，默认 1024，256~2048、自动对齐 16 的倍数），
  登记在配置页「萌绘生图」分区；`main._draw_cfg` 注入，`generate_avatar_for` 读取。
- 生成阶段：文生图覆盖 `cfg["draw_width"/"draw_height"]` 为方形边长；图生图经
  `effective_entry` 的 `width/height` 把方形尺寸写进本次 strategy。两条路径都让
  萌绘直接按正方形出图。
- 落盘阶段 `avatars.finalize_avatar` 替代 `crop_square`：产物已是正方形就**只缩放不裁剪**
  （构图/脸部占比由提示词控制，不该二次裁切）；若所用工作流忽略尺寸请求、仍按参考图
  出竖图，才回退偏上裁方保脸再缩到目标边长——是兜底，不再是主路径。
- 手动上传 / 从立绘裁取仍走 `crop_square` 归一 512（那是已有图，不是生成），不受影响。
- 预览弹窗结果行改为显示实际边长（读 job 的 width/height，不再是写死「512×512」）；
  资料页说明同步。生成结果 `avatarGenResult` 带回 w/h。
- 守卫：新增 `tests/test_avatar_square.py`（配置对齐 / 方形不裁 / 非方形兜底 / 契约接线），
  `test_ui_v042` 头像断言改 1024 且校验尺寸贯穿到 strategy 与落盘。
  schema / 契约 / 前端 / 模板 / 角色替换 / 图片选择 / profile_avatar 全过。
- 版本 v0.58.0 -> v0.59.0。

## v0.58.0 (2026-11-16)

**试画台选图改为弹窗展示，并抽成全局组件 `WImagePicker`（可在页面任意处复用）。**

- 用户反馈试画台选图简陋：img2img 参考图只能平铺在一长条缩略墙里逐张点、角色替换
  只能靠两个纯文本下拉（看不到图）。现在做成弹窗网格选择器，缩略图 + 备注 / 文件名 +
  尺寸信息一屏看清，点图看大图、点卡片选中，多选带「图1/图2/图3」顺序编号。
- 新全局组件 `WImagePicker`（`app.component("w-image-picker", ...)`）：props 接收
  `{path,thumb,label,sub,exists}` 列表 + path 数组 value，支持单选/多选、最多张数、
  可删除（组件内两段确认后 emit delete）、看大图（emit preview）；打开时以 value 初始化
  草稿，确定才 emit `update:value`，取消不改动父级——沿用项目 render function +
  `NS.NModal` 风格，不引新依赖。
- 试画台三处接入：① img2img 参考图（多选，可删）②角色替换的全局图（单选）
  ③角色替换的角色参考图（单选）。原平铺缩略墙收成一个入口按钮 + 已选图 chip 条。
- 新增 `tests/test_image_picker.js`（node 直跑，抽组件真跑 render/toggle 与三处挂载守卫），
  静态检查抓不到的 render 抛错 / 单选多选坏掉能兜住。前端 JS / HTML / 模板编译 / 结构 /
  契约 / 角色替换守卫全过。
- 版本 v0.57.0 -> v0.58.0。

## v0.57.0 (2026-11-16)

**试画台角色选择新增「作品 / 是否验证」两个筛选下拉。**

- 此前试画台只有一个可搜索的角色下拉，作品名和「未验证」只是 label 里的附带文字，
  角色一多就很难按作品或验证状态定位。现在角色下拉前并列两个筛选：
  作品（复用角色库 `seriesOpts`，带「全部作品」哨兵 + 每部计数）、
  验证状态（复用 `verifiedOpts`：全部 / 已验证 / 未验证）。
- `charOpts` 按这两个条件过滤后再映射选项；两筛选任一变化会把已被筛掉的
  `tryCharId` 清空，避免下拉里看不到、却还选着那个角色的鬼影状态。
- 前端 JS / HTML / 模板编译 / 结构 / 契约 / 角色替换守卫自检全过。
- 版本 v0.56.1 -> v0.57.0。

## v0.56.1 (2026-11-16)

**全局图库信息增强：卡片从「只显示尺寸」改为铺开完整元数据 + 单张详情弹窗。**

- 用户反馈图库简陋：卡片上只能看到尺寸（备注没填时连名称都没有），其它信息一概不知。
- 后端 `/global_refs/list` 每项补 `size` / `file_name` / `ext`（实时读盘，不入库）：
  文件大小、文件名、格式后缀此前没返回，前端无从展示；`created_at` / `sha256`
  其实一直在返回，只是原卡片没用。
- 前端卡片改为分层小字：备注（可点文字直接编辑，未填给引导语）、`宽×高 + 横版/竖版/方图`、
  `大小 + 格式 + 添加时间`、文件名，并加「详情」按钮。
- 新增完整信息弹窗（dialog）：预览、备注、尺寸画幅、文件大小/格式、添加时间、
  相对路径、`sha256` 内容标识、用途说明——卡片放不下的都在这里。
- 前端 JS / HTML / 模板编译 / 模板结构 / 契约 / 角色替换守卫自检全过。
- 版本 v0.56.0 -> v0.56.1。

## v0.56.0 (2026-11-16)

**新增「全局参考图库 + 角色替换」：把画布图里的人物换成所选角色（Qwen-Image-2.1 双图编辑）。**

- 用户手上有一批精美图片想当「画布」，选一张 + 某个角色的参考图，把图里的人物换成该角色，
  构图 / 姿势 / 背景 / 画风保留。试画台和角色详情「生成立绘」两处都能用。
- **不造新出图链路**：复用现有 `img2img` 多图 + `jobs/start` 串行队列。萌绘侧
  `comfyui_img2img` 的 `images` 按「`image` 在前、依次在后」并入（见萌绘 `llm_img2img`），
  即 `refs[0] → <image1>`（画布）、`refs[1] → <image2>`（身份）。所以**全局图必须 refs[0]、角色图 refs[1]**，
  顺序写反功能全废——`tests/test_global_refs_swap.py` 两处 override 分支都守着这个顺序。
- 提示词是固定 Qwen 双图编辑指令（`<image1>` 画布保留、` <image2>` 身份替换），本插件
  `raw_prompt=True` 跳过萌绘 LLM 润色，指令必须自己写全；因两处都走 manual 直通
  （`_run_job` 的 `prompt_override`），改 `prompt_gen` 无效，指令在前端预览框注入、可手改。
- 后端：`store.py` 新增 `global_refs` 表（file / sha256 / w / h / note）+ 五个 CRUD 方法；
  `webui_api.py` 新增 `/global_refs/list|upload|delete|note` 四条路由，上传 sha256 内容寻址
  到 `data/global_refs/`，删除两段确认 + 走回收站。
- 前端：新增一级页签「全局图库」（上传 / 备注 / 删除），与后端 `_UI_MENUS`、契约测试
  页数 13→14 同步；`apiUpload(file, endpoint)` 支持自定义端点，旧调用保持 `refs/upload` 不变。
  试画台新画法「角色替换」、角色详情生成面板新同模式，各有全局图 + 角色图两个选择器
  （顺序固定），工作流可临时选 Qwen Edit。
- 测试：新增 `test_global_refs_swap.py`（路由 / 表 / 方法 / refs 顺序 / 指令 / store 真库 CRUD），
  `test_webui_contract` 页签数 13→14；前端 JS / HTML / 模板编译 / 契约 / schema / store
  自检全过。
- 版本 v0.55.0 -> v0.56.0。

## v0.55.0 (2026-11-16)

**新增「签到联动」：一条 `签到` 串起今日老婆 + 星语签，不用再逐条发三条指令。**

- 用户只发一条「签到」（`/签到` 或裸词「签到」），本插件当编排者：
  1. 当天还没抽老婆 → 先抽一位并发卡；
  2. 抽完再叫「萌萌星语」补一张当日星语签（同样只在当天首签时发）；
  3. `astrbot_plugin_get_px` 的签到卡完全不动——入口只 `create_task` 后立即返回，
     **不 stop_event、不 yield**，那边照常渲染出卡，两套出图并行。
- **为什么必须抢在 get_px 前面**：它的 `/签到` 第一行就 `event.stop_event()`，
  排在它后面的同名指令永远不会执行（它自己的 `checkin_omnidraw` 桥接注释里也
  写明了这点）。所以入口用 `@filter.regex(r"^签到$", priority=20)`，高于它的默认 0。
  裸词也要能触发，所以用 regex 而不是 `@filter.command`（wake 前缀在唤醒阶段
  已被剥离，`/签到` 的 message_str 同样是「签到」）。
- **只做当日首签**：`checkin_link_only_first`（默认开）下，今天已经抽过老婆的
  签到静默跳过（不重发、不重抽）；正在抽（`_inflight`）时也跳过，让那次请求
  自己发结果。手动发 `/今日老婆` 不受影响，仍走原来的重发逻辑。
- 顺序与并行：老婆 → 星语**串行**（老婆出完才轮到星语）；签到卡与这条链并行，
  不会被拖慢。
- 新配置（控制台「签到联动」分区）：`checkin_link_enabled`（默认关）、
  `checkin_link_only_first`、`checkin_link_include_star`、`checkin_link_require_wake`、
  `checkin_link_delay`。
- 跨插件调用：`context.get_registered_star("astrbot_plugin_moe_star_whisper")`
  → `star_cls.linked_fortune(event)`；没装 / 未启用 / 版本旧（无该方法）时静默降级
  并记一条日志，绝不炸主流程。联动结果统一走 `context.send_message()`，不跟
  get_px 的 respond 抢同一个 event 的发送路径。
- 生命周期：后台任务登记在 `_link_tasks`，`terminate()` 统一取消（否则插件重载后
  旧任务还会往旧实例上写）。
- 测试：新增 `tests/test_checkin_link.py`（配置键 / 优先级 / 不吞事件 / 编排顺序 /
  首签判定 / 降级 / 生命周期）；`test_webui_contract.py` 的配置页归属守卫要求
  新键必须进 `CONFIG_SECTIONS`。
- 版本 v0.54.13 -> v0.55.0。

## v0.54.13 (2026-11-16)

- **角色详情 → 立绘 新增「批量生成」**（用户：补齐配额的进化版，不只能补齐，还能
  自定义生成 N 张）。原来的「补齐配额」按钮升级为该功能：
  - 弹窗顶部新增「生成张数」输入：默认值 = 配额缺口（沿用原补齐行为），可改成任意
    N（**允许超过配额**，想多囤几张好看的立绘）；上限 40 张防手滑，旁边有
    「按配额缺口」一键回填。
  - 改张数后自动重算预览（350ms 防抖，走 `batch/char_preview` + nonce 派生盐），
    序列前缀不变，不会把已看到的顺序洗乱；仍可单张「换一个」/ 整体「全部重随机」，
    画师出词按次勾选。
  - 确认后按预览序列原样下发 `batch/char_start`（预览 = 实出），队列与列表页批量
    补图共享同一个 BatchRunner（互斥运行、可停止、逐张进度）。
  - 满配额时不再直接提示「无需补齐」——照样能打开弹窗按 1~40 张生成。
- 后端：新增 `_fill_need_with_count(body, need)`（`count` 优先、夹在
  `1.._CHAR_BATCH_MAX`、非法值回落配额缺口）；`/batch/char_preview` 与
  `/batch/char_start` 都接受 `count`，preview 额外回传 `need` 供前端算默认值。
  主题仍走 `theme_plan`（每 `batch_art_every` 张掺 1 张纯画风、避开已用主题）。
- 前端：`galFillCount` / `galFillNeed` / `previewFillCount()` / 防抖 watch；
  按钮文案「补齐配额」→「批量生成」（运行中显示「补图中 x/y」），弹窗标题
  「批量生成立绘」。
- 测试：`test_records.py` 加 4 条张数口径断言（优先 / 回落 / 上限 / 非法）；
  `test_ui_v042.py` 加 2 条守卫（自定义张数链路、预览=实出不被破坏）；
  `test_webui_contract.py` 契约键补 `galFillCount` / `galFillNeed`。
- 版本 v0.54.12 -> v0.54.13。

## v0.54.12 (2026-11-16)

- **修「补齐配额预览的清单缩在中间一条小列」**——是我 v0.54.11 引入的回归：
  那条兜底规则 `.n-dialog__content > .n-space:last-child:has(.n-button)
  { width:100%; justify-content:flex-end; align-items:center }` 会命中文档根节点
  这层**纵向** `n-space`（清单里有「换一个」按钮，所以 `:has(.n-button)` 成立）。
  列方向 flex 一旦 `align-items: center`，所有子块都变成 shrink-to-fit 并水平居中
  ——于是 9 行主题挤成 ~270px 的窄条，滚动条跑到列中间。
  - 撤掉该兜底规则（并在注释里写明为什么不能再这么干）；操作行一律显式搬进
    `#action` 插槽，不再用 CSS 猜。
  - 补齐配额弹窗加宽 560 → 620px；清单三列 grid（62px 序号 / 主题名 1fr 省略 /
    按钮 auto）现在占满弹窗内容宽度。
- 测试：`test_ui_v042.py` 加 2 条守卫（`:has(.n-button)` 必须不存在、
  `.fill-row` 三列 grid 与 620px 弹窗在位）。
- 版本 v0.54.11 -> v0.54.12。

## v0.54.11 (2026-11-16)

- **全局弹窗版式统一**（用户：头 / 内容 / 脚要分明，按钮放右下角）：
  - CSS 层给 naive 的 `.n-dialog__title` 加下边线、`.n-dialog__action` 加上边线 +
    `justify-content: flex-end` —— 所有走 `#action` 插槽的弹窗立刻变成「标题 /
    内容 / 页脚」三段分明。
  - 老弹窗很多把按钮行写在 content 末尾，加了一条兜底：
    `.n-dialog__content > .n-space:last-child:has(.n-button) { width:100%;
    justify-content:flex-end }`（`:has` 不支持的旧 Chromium 会自动忽略，不会炸版）。
  - 主要弹窗（出图队列 / 补齐配额预览 / 批量补图 / 生成立绘 / 作品发现 / 作品封面）
    的操作行搬进 `<template #action>`：关闭 / 取消在右，主操作（开始补图 / 开始生成 /
    入库所选）放最右；勾选项与提示文案靠左（`margin-right:auto`）。
- **出图队列的「表格」错乱**（用户截图：长错误文案把角色名挤成一字一行）：
  - 行布局从 `flex` 改 **三列 grid**：`84px` 标签 / `minmax(0,1fr)` 名字（单行省略）
    / `minmax(0,1.3fr)` 状态（最多两行截断，`title` 里可看全文）。
  - 补齐配额预览行同款改 grid（`62px` 序号 / 名字单行省略 / 「换一个」按钮），
    批量补图进度行加 `min-width:0 + 单行省略`，长错误不再撑破布局。
- 测试：`test_ui_v042.py` 加 3 条守卫（弹窗头脚分隔线 + 至少 6 处 `#action`、
  队列三列 grid 与两行截断）。
- 版本 v0.54.10 -> v0.54.11。

## v0.54.10 (2026-11-16)

- **角色详情 / 调试页的「页签」与正文之间补足间距**（用户第二次反馈：还是像贴
  在一起）。根因不是「留白不够 12px」而是**两条线叠在一起**：`.gal-tabs` /
  `.dbg-tabs` 自带一条下边线做基线，`.sticky-head` 自己又有一条 border-bottom，
  两者相距 16px —— 中间这 16px 只填着渐隐阴影，正文再隔 20px 才开始，视觉上就是
  「页签 → 灰带 → 灰线 → 正文」挤成一坨。
  - 新增 `.sticky-head.has-tabs`（角色详情、调试工具两处加上该类）：去掉固定条
    那条**重复的**边线，只留页签自己的基线；与正文的间距从 20px 提到 **30px**
    （`.stack` 的 12px 会被 margin 折叠吸收，实际就是 30px）。
  - 不带页签的固定头（卡片调试 / 素材库 / 帮助 / 配置）下沿间距同步 20 → 24px。
- 测试：`test_ui_v042.py` 加 1 条守卫（`has-tabs` 规则存在且至少两处使用）。
- 版本 v0.54.9 -> v0.54.10。

## v0.54.9 (2026-11-15)

- **修「补齐配额点『全部重随机』后还是一堆画风」**（用户实报，v0.54.8 的比例没生效
  在重随机上）。根因：那个按钮是**纯前端**实现——把 `fillThemePool`（内容主题 11 个
  + 纯画风主题 26 个，等权）整体洗牌后取前 N 个，37 个里 26 个是画风，所以重随机
  后 10 张里能出 6~7 张「画风 · XX」，完全绕过了后端的 `batch_art_every`。
  - 现在「全部重随机」改为调 `POST /batch/char_preview`，带递增 `nonce`
    （`char_salt(salt, cid, nonce)` 派生盐）→ 走 `theme_plan`，和初次预览、
    实跑同一套比例与「一轮不重复 / 避开已用主题」规则；失败保留当前序列不炸。
  - `h_batch_char_preview` 新增 `nonce` 入参（默认 0，行为与之前完全一致）。
  - 单张「换一个」仍在前端即时换（不来回打请求），但**优先只在内容主题里挑**，
    内容候选不够时才用画风兜底。
- 测试：`test_batch_fill.py` 加「换 nonce 能换一批主题 / 重随机后 10 张画风 ≤ 2」；
  `test_ui_v042.py` 加 2 条守卫（重随机走服务端、单张换优先内容主题、旧的
  前端洗牌循环必须消失）。
- 版本 v0.54.8 -> v0.54.9。

## v0.54.8 (2026-11-15)

- **「头饰固定」默认改为开启**（用户口径）：`pool.normalize_entry` 里
  `keep_headwear` 缺字段时按 `true` 归一（显式存 `false` 的条目照旧可随机摘帽）；
  新建/编辑表单默认也是开（`emptyForm` / `entryToForm` 老条目缺字段回落 true）。
  外套 / 鞋袜仍默认关——外套鞋袜按场景换才自然，帽类（女巫帽 / 发带 / 贝雷帽）
  多是角色特征，默认不该被摘换。
  注意：这会让**所有没有显式写过该字段的角色**从此整维沉默头饰（不产出
  「摘掉帽子 / 换贝雷帽」），要恢复就进抽屉把它关掉并保存。
- **补齐配额的「纯画风主题」掺入频率可配**（用户：经常随出画风而不是套装）：
  - 现状根因：`theme_plan` 自 v0.22.4 起是「内容 : 画风 = 3 : 2」交错，配额 5
    张里就有 2 张是 `art_*`（26 个纯画风主题 vs 11 个穿搭/套装主题），而且画风
    主题只锁 `artstyle`、不换穿搭/背景/姿势——观感就是「同一套衣服换个滤镜」，
    连续出还会让立绘风格跳。
  - 新口径：**每 N 张掺 1 张纯画风**，默认 `N = 5`（20%）；新增配置
    `batch_art_every`（0 = 完全不掺，仅在内容主题耗尽时兜底；想多试画风就配小）。
    批量补图预览 / 单角色「换一个」/ 补齐配额预览与实际启动全部走同一配置。
  - `theme_plan(..., art_every=5)` 保持纯函数、决定论；池子用尽时的兜底顺序也
    按该配置（`0` 时不会拿画风主题凑数）。
- 测试：`test_pool.py` 改为「头饰默认 True、外套/鞋袜 False」并加「显式 false
  仍为 false」；`test_batch_fill.py` 加「默认 5 张至多 1 张画风 / art_every=0
  一张不掺 / art_every=2 明显变多」；`test_schema.py` 加 `batch_art_every` 默认
  值守卫；`test_ui_v042.py` 加 2 条 v0.54.8 守卫。README / `docs/设计说明.md`
  的固装默认值同步。
- 版本 v0.54.7 -> v0.54.8。

## v0.54.7 (2026-11-15)

- **修「明明是第一个抽到的，重发一次卡变成第 2 个」**（用户实报）。根因不是名次
  算错，是名次排错了依据：
  1. `today_char_stats` 的名次原先按 `draws.updated_at`（同一秒再按 user_id）排；
  2. 而 `update_draw_card`（刷新卡图缓存）顺手把 `updated_at` 刷成当前时间。
  于是 A 10:00 第一个抽到 X、B 11:00 也抽到 X，A 12:00 再发一次 `/今日老婆` →
     卡面统计变了触发重渲染 → A 的 `updated_at` 变成 12:00 → 名次算成「第 2 个」。
     每重发一次就往后挪一位，越看越不对。
  - 修法一：名次改按 `draw_events.id`（只追加、单调、不受任何刷新影响）排——
    取「产生当前签的那条流水」的 `MAX(id)` 做序，重发多少次都不变；人数仍以
    `draws`（当日最终结果）为准。
  - 修法二：`update_draw_card` **不再改 `updated_at`**（只是刷新卡图缓存，不是
    「又抽了一次」）。顺带修掉记录页「抽卡时间」被显示成重发时间的问题。
  - 修法三：新增 `_backfill_draw_times()`（`_migrate` 里跑，幂等）——把历史被
    污染成「重发时间」的 `updated_at` 修回该人当天最后一条流水的 `created_at`；
    只改「比流水更晚」的行，正常数据不会被动。
- 测试：`test_today_stats.py` 加「重发卡不改 updated_at / 人数与名次都不变 /
  时间列被改老也不影响名次」；`test_ui_v042.py` 加 3 条 v0.54.7 守卫（不再刷
  updated_at、按 `MAX(id)` 排、有回填修复）。
- 版本 v0.54.6 -> v0.54.7。

## v0.54.6 (2026-11-15)

- **旧卡自动换新**（v0.54.5 删除「重抽」标之后暴露的问题）：磁盘上已经画好的卡
  图仍带旧元素，而重发逻辑只看统计有没有变——统计没变就会一直发那张旧图。
  - `card.CARD_VER = 2`：卡面版式版本，`draws.card_ver` 落库（老库 ALTER 补列）。
  - `waifu_cmd` 的 stale 判断加一条 `card_ver < card.CARD_VER`：旧版式的卡在用户
    下次发 `/今日老婆` 时无条件重画一次（不重新生图，底图仍取库存），之后写回新
    版本号就不会再重画。以后改版式把 `CARD_VER` +1 即可全量刷新。
  - 工坊「重绘卡片」也会写回 `card_ver`。
- 测试：`test_today_stats.py` 加 `card_ver` 落库守卫；`test_ui_v042.py` 加
  `CARD_VER` / `card_ver` 链路守卫。
- 版本 v0.54.5 -> v0.54.6。

## v0.54.5 (2026-11-15)

- **卡面绝不出现「重抽 / 首抽」标记**（用户红线：「万万不可啊」）。卡面是给抽到
  的人看的，把「他换过老婆」印上去不合适。
  - `card.render_card` 删掉日期左侧的「重抽」胶囊标（含描边与文字绘制）。
    `rerolled` 参数**保留但不生效**（只为兼容旧调用签名与测试），传 True/False
    输出像素完全一致——`test_card.py` 里用「两张图 bytes 相等」守住这条。
  - 卡面文案只剩：今日同款人数 · 今日第 N 个抽到她 · 第 N 次抽到她 + 日期。
  - 卡片调试页把「显示『重抽』标」开关换成「今日第几个」输入（`cdRerolled` →
    `cdRank`，后端 `_card_debug_core` 读 `today_rank`），调试台与线上版式一致。
  - 重抽信息只留在工坊后台：记录页「重抽」列、总览「今日抽签」的首抽/换签标、
    详情流水（这些都没有进图片）。
- 测试：`test_card.py` 把「重抽标渲染不报错」换成「rerolled 不影响像素」；
  `test_ui_v042.py` 加 2 条守卫（card.py 无该绘制文案、页面无 `cdRerolled`）；
  `test_webui_contract.py` 契约键 `cdRerolled` → `cdRank`。
- 版本 v0.54.4 -> v0.54.5。

## v0.54.4 (2026-11-15)

- **总览列出「没指定主出卡源 / 主参考图」的启用角色**（用户口径）：新增
  `no_assets`——启用的角色里 `draw_source`（出卡图生图源）与 `explicit_ref`
  （主参考图）**都为空**的那些，作为可点击 chip 列在「出卡源 / 主参考图」小节，
  点一下直接进该角色详情。原来那条「画法是图生图却没指定出卡源（会回退文生图）」
  保留为独立子清单，两者语义不同：前者是「什么都没配」，后者是「配了图生图但没给源」。
- **记录页新增「首抽」列**（用户：「换一次之后首抽的记录就消失了吗」）：
  - 事实：`draws` 一人一天一行，`/换老婆` 是原地覆盖，所以列表里首抽那位确实
    不在了——它只留在只追加的 `draw_events` 里（记录详情 → 流水能看到）。
  - 现在 `_records_core` 对 `nonce > 0` 的行补 `first_char_id / first_char_name /
    first_created_at`（`Store.first_event` 按 `(user_id, date)` 走索引取最早一条），
    记录表在「老婆」后面多一列「首抽」：头像 + 名字，点击进角色详情；
    没换过的行显示「—」，也不会多发查询。
  - 首抽仍是「当日第一次抽到的那位」，换两次以上只显示第一位；完整轨迹看详情流水。
- 测试：`test_records.py` 新增 `test_first_char_in_records`（首抽回填 / 未换签不带
  字段 / 与流水一致）；`test_ui_v042.py` 加 2 条 v0.54.4 守卫；
  `test_webui_contract.py` 补 `first_event` 方法清单。
- 版本 v0.54.3 -> v0.54.4。

## v0.54.3 (2026-11-15)

- **用户头像一张都取不到**：根因是 `q4.qlogo.cn/headimg_dl?qq=<号>` 这个老端点
  已经失效（2026-11-15 实测直接回 `400 text/plain`）。改用
  `q.qlogo.cn/headimg_dl?dst_uin=<号>&spec=100`（主）+
  `q1.qlogo.cn/g?b=qq&nk=<号>&s=100`（备），两条实测都是 `200 image/jpeg`；
  统一收口到 `_http_image_data_url()`：带 UA / Referer（部分图床拦默认 UA），
  按字节头嗅探 png/jpeg，多个 URL 顺序回退，全失败才返回 None（前端静默回落色块）。
- **群名读不到（记录页 tooltip「没读到群名」）**，三层修：
  1. `_group_name_of` 把 `message_obj.self_id` 又 `str()` 了一遍——aiocqhttp 用它
     路由到具体连接，int/str 不通用，路由不上就抛错，群名永远空。现改为**原样
     透传**，并且失败后去掉 `self_id` 再试一次（单连接场景不需要它）。
  2. 先看事件里现成的 `message_obj.group.group_name`（有些适配器会给），没有才打 API。
  3. 失败原因从 `logger.debug` 提到 `logger.warning`（打印异常类型/文本、返回里的
     `retcode`），以前排查时日志里完全看不到。
- **老记录群名补齐**：新增 `POST /groups/names`（`h_groups_names`）——批量（≤30 个）
  问活着的 aiocqhttp 适配器（`context.platform_manager.get_insts()` → `inst.bot
  .call_action("get_group_info")`），命中后 `Store.set_group_name` 写回
  `draws` + `draw_events` 里所有空群名的行，成功结果在进程内缓存。
  前端在记录页 / 总览「今日抽签」/ 用户详情 / 流水加载完后自动补名，并就地改名
  （`patchGroupNames`），不用整页重刷；补不到就用「群 <群号>」显示，
  tooltip 不再出现「没读到群名」这种吓人措辞。
- 测试：`test_today_stats.py` 加群名回填（两张表都写、不覆盖已有名字）守卫；
  `test_ui_v042.py` 加 4 条 v0.54.3 守卫（不再用 q4 端点 / 带 UA / 群名补全链路 /
  失败进 warning 日志）；`test_webui_contract.py` 补 `/groups/names` 路由与
  `set_group_name` / `user_char_count` / `today_char_stats` 方法清单。
- 版本 v0.54.2 -> v0.54.3。

## v0.54.2 (2026-11-15)

- **新增配置「允许私聊抽卡」（默认关闭）**：默认只允许群聊抽卡，私聊发
  `/今日老婆` / `/换老婆` 一律回「私聊暂未开放抽卡，请在群里发送…」；
  开启后私聊也能抽（私聊没有群，卡面统计一律按「所有群共用」算）。
  拦截点分别落在 `waifu_cmd` 与 `reroll_cmd`（换老婆也要拦，否则可以先私聊抽
  再换）。
- **新增配置「卡面统计口径」（默认所有群共用）**：`same_stat_scope` = `all`
  （跨群合并成一份统计）/ `group`（仅当前群，各群各算各的；私聊无群回落 all）。
  - `store.today_char_stats(char_id, date, user_id, group_id, scope)` 一次返回
    `(今日同款人数, 今日第几个抽到她)`；名次按「最近一次抽到她」的时间排（同秒
    用 user_id 兜底，保证名次稳定不并列），且被夹在 `[1, count]` 里。
  - 老的 `same_group_today` 保留不动（外部/老调用兼容），新代码全走新方法。
- **卡面不再是快照**：`draws` 新增 `same_count / today_rank / total_count`
  三列（老库 `ALTER TABLE` 就地补列），每次出卡把渲染用的统计快照写回。
  重复发 `/今日老婆` 时先算实时统计：
  - 与快照一致 → 直接重发原图（省一次 Pillow 渲染）；
  - 同款人数或名次变了 → 用库存底图重渲染再发（不重新生图、印象语不变），
    并把新快照写回；
  - 卡图被清理 / 老行快照为 0 → 同样重渲染（一次性自愈）。
  工坊「重绘卡片」也改成用真实统计渲染并写回快照，否则下一次指令会拿旧快照
  误判「没变」继续发 1 人版旧卡。
- **卡面新增「今日第 N 个抽到她」**：页脚三段（今日同款人数 / 今日第几个 /
  累计第几次）按可用宽度逐档缩字号（17→12px），避免在 700px 宽卡上撞到日期；
  `render_card(today_rank=0)`（老调用 / 卡片调试）保持旧文案，版式不变。
- 记录详情新增「今日同款 / 名次」一行（展示快照值，方便核对重渲染）。
- 总览的「今日同款」口径说明与 README/帮助页同步（默认所有群共用、卡面会刷新、
  私聊默认关闭）。
- 测试：新增 `tests/test_today_stats.py`（跨群/本群口径、换签后旧角色不计入、
  私聊回落、统计快照落库、不传快照不覆盖）；`test_card.py` 加 today_rank 版式
  差异守卫；`test_schema.py` 加两个新配置键默认值守卫；`test_ui_v042.py` 加
  私聊拦截 / 口径可配 / 快照比对 / 新列迁移守卫。
- 版本 v0.54.1 -> v0.54.2。

## v0.54.1 (2026-11-15)

- 帮助页「指令与玩法」篇的收尾：页头文案从「帮助 · 格式速查」改为
  「帮助 · 玩法与格式速查」（现在不只有导入格式），表格小标题按篇章可覆写
  （`fieldsLabel`，指令篇显示「指令 / 口径」而不是「字段说明」）。
- 版本 v0.54.0 -> v0.54.1。

## v0.54.0 (2026-11-15)

- **总览改版：最近 5 条换成「今日抽签」，并新增启用角色的补全统计**（用户：
  「最近抽签可以多一点数据，改成今日抽签；哪些启用中的角色立绘不达标 / 没头像 /
  没印象语，点击可以直接进入该角色详情」）。
  - 总览「今日抽签」：条数 5 → 15，按最近抽卡时间倒序。每行显示用户头像 + 昵称、
    角色头像 + 名字、**所属群（群头像 + 群名）**、**首抽 / 换 N 次**标、
    **时分秒**（完整时间在悬停 title）与卡面缩略。后端新增 `today_recent`
    （当日 draws，一人一行）与 `today_draw_times`（draw_events 条数，含换签）。
  - 新增「角色补全与立绘配额」卡：三个数字块（立绘未满配额 / 缺头像 / 缺印象语）
    + 三条进度条（配额已满 / 已有立绘 / 已指定出卡源）+ 可点击的缺项清单；
    chip 点击直接 `gotoGallery(id)` 进角色详情。
  - 角色指标卡显示「总数 / 启用 / 停用」；hero 横幅同步。
  - **口径修正**：配额完成度、已有立绘、已指定出卡源三个分母从「全部角色」改为
    「启用中的角色」（`verified`）——停用角色不抽卡、不占配额，混进分母会让
    完成度永远差一截；补全清单一律只列启用角色。
- **抽签记录页的三处修正**：
  - 群列此前整列显示「私聊」：aiocqhttp 的群消息事件（OneBot V11）只带
    `group_id`、不带 `group_name`，适配器把空群名塞进 `message_obj.group`，
    `get_group_name()` 恒空。修法三层：① 抽卡时群名缺失主动调一次
    `get_group_info` 回填（失败/超时不阻塞抽卡）；② 群名仍缺失时前端显示
    「群 <群号>」而不是「私聊」（空群号才是真私聊）；③ 群列改成
    「群头像 + 群名 + 群号」两行，与「用户 + 昵称」同款。
  - 平台列不再显示 `PlatformMetadata(name='aiocqhttp', description='适用于 OneBot
    标准的消息平台适配器…')` 这类 dataclass repr：写入改走
    `event.get_platform_name()`；历史脏值在 `Store.__init__` 里幂等清洗
    （`normalize_platform` / `_normalize_platforms`，两张表都洗）；前端
    `platformLabel` 把 aiocqhttp 映射成「QQ」（只做 QQ，其它原样），筛选下拉同。
  - 新增「抽卡时间」列（时分秒，完整时间在 title），原「日期」列保留。
  - 用户详情「今日老婆」卡补群与时间；历史表群列同步修掉「私聊」。
- **群头像（只做 QQ）**：新增 `/group/avatar`，把
  `p.qlogo.cn/gh/<群号>/<群号>/100` 代理成 data URL（6h TTL + 上限 500，
  与用户头像同策略）；总览 / 记录页按群懒加载，缺失回落首字色块；
  非数字群号（其它平台）不拉图。
- **角色库默认视图改头像墙**：`charsMode` 默认 `avatar`，按钮顺序改为
  「头像 / 卡片 / 列表」；进页即预载头像缩略（此前只在切到头像墙时才拉）。
- **帮助页新增「指令与玩法」篇**：从 README 搬入 `/今日老婆`、`/换老婆`、
  `/老婆帮助` 三条指令，以及抽取范围、卡面内容、今日同款口径、种子决定论、
  换老婆次数限制、清签入口（帮助页仅管理员可见）。
- 测试：`tests/test_ui_v042.py` 新增 11 条 v0.54.0 守卫（今日抽签时分秒 / 群名群号 /
  补全清单可点击 / 记录页时间列 / 平台短名 / 默认头像墙 / 帮助指令篇 / 群图床与
  平台归一 / 脏值幂等清洗）；`test_webui_contract.py` 的绑定键、路由、store 方法
  清单同步（`fmtClock` / `groupNameOf` / `groupTitle` / `groupAvatarOf` /
  `platformLabel`、`/group/avatar`、`count_events`）。
- 版本 v0.53.3 -> v0.54.0。

## v0.53.3 (2026-11-15)

- **去掉 `/老婆` 指令别名**（用户：「‘老婆’指令去掉吧，这个很多地方都需要，
  不适合当做指令」）——日常对话里「老婆」一词太常见，注册成指令会误触发。
  - `main.py`：`waifu_cmd` 的 alias `{"老婆", "jrlp"}` → `{"jrlp"}`，抽卡入口
    剩 `/今日老婆`（别名 `/jrlp`）；`/换老婆`、`/老婆帮助` 不受影响。
  - 帮助图（`card.render_help`）、`/老婆帮助` 文本回落、README 指令表同步
    改为「别名 /jrlp」。
  - 版本 v0.53.2 -> v0.53.3。

## v0.53.2 (2026-11-15)

- **帮助图 / 帮助文本瘦身：内部机制不再对终端用户暴露**（用户：「帮助图卡
  需要优化一下……有些文案是不能让用户知道的」）。
  - 删掉的文案（均属管理员视角或内部机制）：立绘库「满配额后秒出图」（暴露
    复用/配额机制）、「换老婆解锁不同画法」（暴露画法轮换内部口径）、「工坊
    可为主题补立绘」与「后台批量补图队列自动生成（管理员配置）」（管理员
    功能）、尾注「角色库 / 试画 / 立绘维护 / 批量补图在插件页，仅管理员可见」
    （向群员列举后台功能清单）。
  - 文案重写为纯用户视角（帮助图与 `/老婆帮助` 文本回落同步）：三条指令
    描述口语化（「抽取今天缘定的那位」「每日有次数限制」——不再引用配置项
    原名「每日换老婆次数」）；玩法区收成三条（一人一天一位 / 专属印象语与
    评级徽章 / 专属立绘会不断丰富）；尾注换一句「祝今天也遇见心动的那位」。
  - 帮助图高度 1092px 画布内容自适应裁剪，实测渲染 700×681（v0.53.1 文案
    版本），无溢出、四区完整。测试对帮助文案无锚点，`test_card` 等不受影响。
  - 版本 v0.53.1 -> v0.53.2。

## v0.53.1 (2026-11-15)

- **半身裙套装整体化：鞋子跟套装绑死、换一套=裙+上衣+鞋袜整套换、英文 tag
  按参考裙型图补剪裁特征**（用户：「鞋子对不上啊，而且感觉和图上的裙子差别
  很大，不能出一整套吗……点击换一套也是一整套的换」）。
  - **鞋子对不上**：根因是鞋袜从「穿搭家族候选池」按种子摇（街头族四选一，
    迷你裙可能摇出帆布鞋、蛋糕裙可能摇出马丁靴）。新增 `_FEET_SET_OVERRIDES`
    精确绑定表（`feet_candidates` 优先于家族命中）：12 套各绑一双——包臀
    迷你裙→马丁靴、Y2K 伞摆→厚底运动鞋、不对称围裹→罗马凉鞋、泡泡裙→
    帆布鞋白袜、双层叠穿→玛丽珍白袜、高开衩→黑色长靴、铅笔裙→黑色高跟鞋、
    围裹裙→裤袜配高跟鞋、鱼尾裙→白色高跟鞋、大蝴蝶结→玛丽珍黑裤袜、
    蛋糕裙→罗马凉鞋、学院百褶→及膝袜乐福鞋。单候选 ⇒ 鞋袜跨种子恒定；
    匹配子串避开 zh 开头，配色前缀（白色/黑色…）不影响命中。
  - **换一套=整套换**：重摇穿搭后鞋袜本就会随新穿搭重新派生（v0.32.0 机制），
    绑定表让新套装必然带来自己的鞋。另把 outfit 的 attempts 重摇改回**主题
    子集内**（v0.29.10 的「全池重摇」只为了修画风单元素子集困死，套在 outfit
    上会出现「选了套装主题、点重摇跳出主题摇成女仆装」——现在选「半身裙 ·
    套装」点重摇必出另一套裙装组合；其余维度维持全池口径）。
  - **和图差别大**：12 套的 en tag 逐条补裙子剪裁特征（包臀/伞摆 flowy、
    d-ring 皮带、two-tone 双色、puffy、front slit、buckled belt、tucked in、
    multiple frills 等），迷你裙改名「紧身包臀迷你裙」（主题关键词同步为
    「包臀迷你裙」）。
  - 守卫：`test_prompt_gen` 新增五项——套装鞋袜逐一绑定（单候选）、配色
    前缀不影响命中、鞋袜跨配色恒定、套装主题重摇 40 次不跳出子集、重摇
    鞋袜均为绑定款。
  - 版本 v0.53.0 -> v0.53.1。

## v0.53.0 (2026-11-15)

- **新增「半身裙 · 套装」主题，12 套裙型组合可以整体选择**（用户：「有办法
  做成套装进行选择吗」）。
  - `prompt_gen.py` 的 `THEMES` 新增内容主题 `skirt`（半身裙 · 套装）：
    `outfit_kw` 用只命中 v0.52.0 十二条裙型×上衣组合的精确子串（紧身迷你裙 /
    伞摆 / 不对称围裹 / 泡泡裙 / 双层叠穿 / 高开衩 / 铅笔裙与 / 围裹半身裙 /
    鱼尾裙 / 大蝴蝶结半身裙 / 蛋糕裙 / 学院风百褶裙），**选该主题 = 服装必为
    12 套组合之一**，不会混入鱼尾婚纱、蝴蝶结舞台连衣裙、JK 格纹百褶裙等
    旧条目；背景走街道/咖啡馆/霓虹/花园子集，表情走柔和子集。
  - 主题下拉（试画台 / 立绘库 / 生成弹窗）由后端 `themes` 接口喂的
    `all_themes()` 驱动，新主题自动出现，且自动进批量补图轮换池
    （`content_theme_ids`）；素材库服装 chip / 试画台「穿搭」自填框仍可把
    任意单套锁定。
  - 守卫：`test_prompt_gen` 新增四项——套装子集恰好 12 款、全为裙型组合、
    无旧条目泄漏（婚纱/连衣裙/JK/水手）、200 种子款式 ≥ 8 种。
  - 版本 v0.52.0 -> v0.53.0。

## v0.52.0 (2026-11-15)

- **穿搭池新增「半身裙型库」12 条**（用户参考裙型图：mini / flared / pencil /
  asymmetric / ruffle / wrap / pleated / mermaid / slit hem / layered /
  bubble / ribbon 十二种半身裙，要求逐一搭配合适的上衣组合）。
  - 上衣搭配按通用穿搭口径组合（网上检索校对）：迷你裙配挂脖露脐上衣 +
    腿环、大廓形泡泡裙/层叠裙「上简下繁」配短上衣或吊带、铅笔裙/鱼尾裙/
    围裹裙配修身衬衫（通勤优雅系）、甜酷系配牛仔短上衣、荷叶边蛋糕裙配
    吊带 + 披肩开衫、学院百褶裙配短款针织毛衣。
  - **家族联动刻意挂接**（`prompt_gen.py` 的 `_FEET_FAMILIES` /
    `_HEADWEAR_FAMILIES` / `_OUTERWEAR_FAMILIES` 关键词命中）：
    「挂脖 / Y2K / 叠穿 / 牛仔 / 开衫」→ 街头族（厚底运动鞋 / 帆布鞋 /
    马丁靴 / 罗马凉鞋）；「衬衫 / 铅笔裙」→ 通勤族（高跟鞋）；「学院」→
    JK 族（乐福鞋 + 及膝袜）。铅笔裙条目顺带进职场主题子集（含「通勤」
    「铅笔裙」），学院百褶裙顺带进校园主题子集（含「百褶裙」）。
  - 新增条目全部满足既有守卫：`test_prompt_gen` 的「头饰/外套家族全覆盖
    （无泛用兜底漏网）」与各主题子集 ≥5 款校验。
  - 版本 v0.51.1 -> v0.52.0。

## v0.51.1 (2026-11-15)

- **重复发 `/今日老婆` 不再附「这是你今天抽到的角色，明天可以再抽一位。」**（用户：
  「这种提示不应该出现吧」）。
  - 现象：当天已经抽过、卡图还在时再发 `/今日老婆`（或 `/老婆`），机器人会在卡图后面
    跟一条解释性文案，显得多余——抽没抽过、要不要换老婆（`/换老婆` 有次数提示）用户
    自己都清楚。
  - 修复：`waifu_cmd` 的已抽分支改为只重发卡图（`chain_result([Image])`），删掉
    `Plain(...)` 文案。卡图被清理后的重渲染分支本来就无文案，不受影响。
  - 该文案自 v0.1.0 起就有（当时当作「今天已经抽过」的引导），后续 `/换老婆`、帮助图
    等引导体系建全后就成了噪音，本次清理。

## v0.51.0 (2026-11-15)
## v0.51.0 (2026-11-15)

- **总览「最近抽签」重做，角色一律「头像 + 名字」点击进详情**（用户：「总览页面的最近抽签
  应该显示抽签的卡面，以及角色头像和名字，点击头像或者名字都能进入角色详情页；其他界面的
  类似的地方也应该这样，之前用角色封面替代的地方可以换成头像，点击直接进入角色详情页；
  这部分的头像点击就不需要查看大图了」）。
  - **最近抽签行**（总览）：`[QQ 头像 + 昵称] → [角色头像 + 名字] → [卡面缩略] → 日期`。
    角色头像/名字整块可点（`gotoGallery` 进角色详情，**不再看大图**）；卡面缩略由后端
    `h_overview` 给 `recent` 行附 `card_thumb`（≤5 张、120px data URL，走 `_thumb_cached`
    缓存），点开走 `openViewer(card_path)` 看原图。
  - **同类位置同步**：抽签记录表「老婆」列、用户详情「今日老婆」卡、「老婆偏好」条目、
    「历史抽签」表——全部换成 `char-av-link`（角色头像 + 名字，点击进角色详情）。
    原先的角色色点/裸文本全部退役；无头像的角色用名字首字 + 应援色文字头像兜底
    （`.char-av-letter`，与头像墙同口径）。
  - **头像数据源**：新 `charAvatarOf(charId)`（`/avatars/thumbs` 的 160px 缓存 data URL）；
    `loadOverview()` 会顺手触发 `loadAvatarThumbs()`（有 loaded 标记，全站只拉一次），
    总览首屏就能看到头像。
  - **下线**：`thumbOf`（封面缩略）与 `openCharCoverViewer`（封面点开大图）一并删除——
    角色缩略不再承担「看大图」职责，封面图只在角色库卡片视图里作为封面本身存在。
  - 守卫：`test_ui_v042` 改 ⑤b（最近抽签角色头像/名字进详情 + 卡面看大图，记录表 /
    用户详情老婆列带头像可进详情，文字头像兜底 ≥4 处）；`test_webui_contract`
    契约清单摘掉 `thumbOf` / `openCharCoverViewer`、补登 `charAvatarOf`。

## v0.50.1 (2026-11-15)
## v0.50.1 (2026-11-15)

- **批量头像加「已有头像不覆盖」开关**（用户：「批量头像 能不能加个配置，已经有头像就不覆盖了」）。
  - 新配置 `avatar_batch_overwrite`（bool，默认**开**，在「配置 → 萌绘生图」里）：
    关闭后批量头像只补「还没有头像」的角色，已有头像的一律跳过；开启则维持 v0.49.0
    的覆盖语义。
  - 预览弹窗顶部加**按次勾选**的「覆盖已有头像」开关，初始值取上面的配置
    （后端 `batch_preview` 回传 `overwrite_cfg`），勾/去勾会立即重新统计——只影响
    这一次，不写回配置。`POST /avatars/batch` 也随之接收 `overwrite`。
  - 预览统计拆成两拨跳过：**跳过（无参考图）** 与 **跳过（已有头像）**，清单与底部
    两行跳过文本分开列，避免「关闭覆盖后 0 张」看起来像统计出错。
  - 后端 `_avatar_batch_plan(plugin, overwrite=None)`：`None` = 读配置，
    `skipped_avatar` 单独返回；`h_avatars_batch` 的提示文案同步（「想重画就勾上
    覆盖已有头像」）。
  - 守卫：`test_profile_avatar` 新增 3 项（关闭覆盖后的 `skipped_avatar` 统计、
    `webui_api` 真的读配置、schema 默认值）；`test_template_structure` 新增 1 项
    （预览弹窗有覆盖开关）；`test_webui_contract` 契约清单补登 `galAvOverwrite` /
    `setAvOverwrite`（schema 键同时登记进 CONFIG_SECTIONS，否则配置页看不见）。

## v0.50.0 (2026-11-15)

- **调试工具「状态与修签」：查询历史卡片下线，改成按钮右侧的最近 QQ 标签**（用户：「状态标签里的
  『查询历史』没必要展示，只需要在查询状态按钮右侧展示最近查询的 qq 号，点击可以直接查询」）。
  - 删掉 v0.42.0 加的整张「查询历史」卡（带时间戳的流水列表），前端不再保存/渲染
    `dbgQueries`（后端 `debug/history` 仍返回 `queries`，接口不变）。
  - 「查询状态」按钮右侧现在是一排小标签：`最近查询` + 去重后的最近 8 个 QQ 号
    （`debug_recent`），点一下即按该 QQ 重新查询；提示文案收成一句「查询只读，不改任何数据」。
  - 顺带把这一卡的外层 `n-space` 换成 `div.stack` + `.dbg-query-bar`（普通 flex）——
    带 `v-if` 的兄弟节点（标签组）在 Space 里会因槽 key 冲突出错位补丁。

- **头像 / 缩略图点开看大图**（用户：「头像点击也应该能查看大图，还有总览页面的最近抽签，
  不知道还有没有地方，都加一下」）。
  - 新增 `openImageViewerUrl(url, title)`：手里已经是 data URL（QQ 头像 / 后端缩略）时直接
    喂 lightbox，不走 `/image/data`（那条只认 data 目录内的文件路径）。
  - 新增三个入口：`openCharAvatarViewer`（角色头像：原图优先，拿不到回退缩略）、
    `openAvatarBig`（用户 QQ 头像）、`openCharCoverViewer`（角色缩略：封面原图 → 缩略兜底）。
  - 挂载点：**头像墙**（点头像看大图，右下角新增「详情」角标进角色页——此前点哪儿都是进详情）、
    角色详情「资料」页 96px 头像 +「图库」页 120px 头像、AI 生成头像的结果预览图、
    总览「最近抽签」的用户头像与角色缩略、抽签记录表的用户头像、用户查询列表与用户详情头像。
  - 可点的图统一加 `.zoomable`（`cursor: zoom-in`）+ `title="点击查看…大图"`。

- 守卫：`tests/test_ui_v042.py` 改 ⑤ 为「查询历史卡片已下线 / 最近查询标签可直接查」，
  新增 4 项（头像与 QQ 头像可点大图、总览角色缩略可点、data URL 直进 lightbox）；
  `tests/test_webui_contract.py` 契约清单摘掉 `dbgQueries`、补登 4 个新函数。

## v0.49.0 (2026-11-15)

- **批量头像改成「预览制」，且只认真参考图**（用户：「①批量头像应该加个预览总览统计功能，
  没有参考图的要跳过，批量生成就是覆盖原头像，不需要二次确认」）。
  - **旧行为的问题**：点「批量头像」直接开跑，只补「没有头像」的角色，界面上看不到
    这批会处理谁、多少张、要多久；生成时条目是 img2img 才走图生图，`base` / `lora`
    条目即使有参考图也走文生图（参考图白绑），而真的没有参考图的角色又会被画一张
    文生图头像（批量重画最容易把角色画歪）。
  - **预览**：新增 `POST /avatars/batch_preview`（`_avatar_batch_plan` +
    `_avatar_batch_preview`，两个都是可直接单测的纯组装）。弹窗给四个统计块
    ——**将生成 / 覆盖已有头像 / 跳过（无参考图）/ 角色总数**，下面按角色列清单
    （新增 / 覆盖标签），跳过的人以「名字（作品）」串成一列。
  - **候选口径**：`avatars.split_batch_targets` 只收 `draw.has_gen_refs` 为真的角色
    （`strategy.gen_refs` 或旧主参考 `strategy.ref`，且文件真实存在）；没有参考图的
    一律进 skipped，**不再回落文生图**。
  - **覆盖**：候选不再按「还没有头像」过滤，生成成功即覆盖 `avatars/<id>.png` 并改写
    `entry.avatar`，**不弹二次确认**（用户明确要求）。`POST /avatars/batch` 仍收
    `ids`（限定子集）与 `overwrite:false`（退回旧语义：只补缺失），前端默认都不带。
  - **生成方式收敛**：`AvatarRunner._run` 固定 `mode="i2i"`（与单张「AI 生成头像 →
    图生图」同一口径），队列项与 snapshot 增加 `series` / `overwrite` 字段，顶部队列
    面板照常可见。
  - 守卫：`tests/test_profile_avatar.py` 新增 7 项（候选筛选、脏输入、预览统计口径、
    limit 截断、snapshot 字段、源码必须有 `mode="i2i"`）。

- **角色库新增第三种视图「头像墙」**（用户：「②角色界面再加一个视图，就是纯头像的形式，
  没有头像就用文字头像，鼠标悬浮可以知道作品和名字」）。
  - 工具栏视图切换多了「头像」：`repeat(auto-fill, minmax(76px, 1fr))` 的圆形头像墙，
    点击进角色详情；**没有头像时用角色名首字 + 角色色**做文字头像兜底。
  - 悬停浮出一个小气泡（`.av-hover`，名字 + 作品名，绝对定位不吃布局行高），另有原生
    `title` 兜底。头像墙不分页（卡片视图才分页），一屏看全。
  - 头像缩略**单独成端点** `GET /avatars/thumbs`（`id → 160px JPEG data URL`，走
    `_thumb_cached` 的 mtime 缓存），不塞进 `/pools`——头像墙是可选视图，跟着每次
    角色库刷新下载几百张 base64 会白白撑大响应。切到「头像」视图才懒加载；单张头像
    上传 / 裁取 / 移除 / 替换与批量头像跑完后都会 `invalidateAvatarThumbs()` 重取。
  - 守卫：`tests/test_template_structure.py` 新增 3 项（头像墙视图存在、文字头像兜底、
    预览弹窗容器必须是 `div.stack` 而非 `n-space`——带 `v-if` 兄弟节点的老坑）；
    `tests/test_webui_contract.py` 补登 6 个新变量与 2 条新路由。

## v0.48.0 (2026-11-15)

- **抽卡公平性：角色等概率 + 近期重复降权 + 立绘按用户遍历**（用户：「接下来看一下随机功能、抽卡功能的公平性，会不会出现某些角色概率很高、某些很难抽到，我要的是概率全都一样；而且最好用户每天抽到的不一样的角色概率会变大；如果是抽到了同角色，立绘也要不一样，可以在剩余的立绘里面随机，直到所有的立绘都抽到，然后进入另一个随机轮回。但别把角色也做成这样了，抽角色只是增大不一样的概率，并不是完全避免。完事后把规则写到帮助页面」；随后补充「老婆帮助指令不需要加，不需要给用户知道」）。
  - **先体检（实测 10 万次）**：用仓库 145 位角色、10 万个不同用户同一天抽卡，期望每角色 689.7 次，实际 623~772，最大相对偏差 11.94% —— 在 145 个样本的 3σ 涨落内，**角色本来就是等概率的**（`candidates_for` 按 id 去重 + `sub_int` 均匀取模，跨卷同 id 不会翻倍）。真正不公平的是**立绘**：`pool_index(char, date, salt)` 只按日期哈希，同一角色会反复命中同一张，而且与用户无关（全群同款同一张图）。
  - **角色：近期重复降权（不是排除）**。权重 = 1 × 表值，同一角色取最近一次：今天（换老婆上一签）×0.15 / 1 天 ×0.25 / 2 天 ×0.4 / 3~4 天 ×0.55 / 5~7 天 ×0.75 / 更早 ×1.0。100 个候选时「昨天那位」从 1% 降到约 0.25%，「7 天内没抽过的」总概率从 ~93% 提到 ~97%；权重恒 > 0，任何角色都抽得到，长期频率仍趋同。
    - 新纯函数 `pool.recency_weight / recency_weights / pick_character_weighted`；`draw_recency` 配置（int，100=标准）是**幂指数**：0 = 关闭、200 = 表值平方（昨天 ×0.0625）。刻意不用线性——线性在 >100 时会越过 0 变负、语义反转。
    - 历史读 `draw_events`（只追加；`draws` 每天只留最后一行，看不出「换老婆前抽过谁」），并**排除当前 `(date, nonce)` 这一签**：同一天重复计算、换老婆、重渲染、模拟抽签结果都稳定。
  - **立绘：按「用户 × 角色」遍历**。`pool.portrait_cycle_pick`：在这个人用过的文件里做差集，在剩余里确定性挑；整轮凑齐 → 清空已用进下一轮，新一轮第一张不会立刻撞上一轮最后一张（池里只有 1 张时无从避免）。补进新图会被优先轮到。
    - `prefer_unused_portrait`（默认开）：本来要文生图时，只要还有「这个人没见过」的库存图就直接取库存（不重复 + 不烧算力）；图生图重绘（`generate_i2i`）始终现画。
    - 副作用（刻意接受）：同群抽到同一角色的人会拿到**不同**立绘；「今日同款」只统计角色，不受影响。工坊「清签」会删流水 → 该用户的降权历史与立绘轮回一并重置。
  - **一致性**：`main.py`（抽卡）、`webui_api._debug_simulate_core`（模拟抽签）、`_card_debug_core`（卡片调试）现在共用同一套历史与权重，否则预览会和真机对不上；`store.draw_history` 是唯一读口（走已有 `idx_draw_events_user_date`）。
  - **配置**（工坊「配置 → 抽卡规则」）：`draw_recency`（0~200，默认 100）、`prefer_unused_portrait`（默认开）。schema 加了键就必须登记 `CONFIG_SECTIONS`，v0.47.2 的守卫会盯着。
  - **帮助**：工坊「帮助」页新增「抽卡规则与概率」（权重表 / 实际效果 / 立绘轮回 / 清签影响 / 可调项）。**`/老婆帮助` 按用户要求不加**，终端用户看不到这些规则。
  - **守卫**：新增 `tests/test_fairness.py`（20 项）——10 万次等概率（偏差 < 15%）、权重全等时与等概率一致、权重表与幂指数、命中项打折/近期优先、昨天那位概率降一半以上但仍 > 0、长期「连续两天同角色」低于基线 60%、5 张立绘连抽 5 次全不同、抽完进新一轮且不撞上一张、补图后能被轮到、单张池/空池/历史含已删图不炸、`draw_history` 只取本人且旧→新。

## v0.47.3 (2026-11-15)

- **作品名（眉标）放大一档**（用户：「感觉作品名字可以大一点」）。
  - `brow_f` 20px → **24px**，字距 1.6 → 2.0（字号变大后字距不跟着放会显得挤）。
  - 左侧档位色竖条改成**跟字号联动**（`brow_f.size * 0.84`，原写死 17px），否则字号一变大，竖条就缩成一根小短杠。
  - 层次没动：名字 78 / 印象语 27~30 / 简介 23 / 作品 24 / 统计 17 / 日期 19，作品名只比简介大一档，仍明显低于角色名。
  - 守卫：`test_card` 的「眉标不显示分类」等断言不受影响，全过。

## v0.47.2 (2026-11-15)

- **上一版加的两个卡面配置在工坊里根本看不到**（用户：「配置项放哪里了」）。
  - **根因**：工坊「配置」页不是按 schema 平铺，而是 `CONFIG_SECTIONS` **白名单驱动**
    ——每个分区写死 keys，`configSections` 只渲染命中白名单的项。v0.47.0 加的
    `card_scrim` / `card_seal_pos` 只写进了 `_conf_schema.json`（AstrBot 后台插件配置能改），
    **没登记分区**，所以工坊配置页里一条都不显示，也没法保存。
  - **修复**：新增「卡面」分区（`card_scrim` + `card_seal_pos`），位置在「基础」之后；
    `card_scrim` 走 `n-input-number`，`card_seal_pos` 走带中文 labels 的下拉
    （名字右侧 / 左上角 / 右上角）。
  - **兜底**：`configSections` 结尾加「其他」分区，把**没登记进任何分区**的键收进来
    ——以后再漏登记，至少能在页面上看见，而不是静默消失。`group_pools` 显式放进
    `CONFIG_HIDDEN`（它在「分群绑定」页签管理，不能在两处同时改）。
  - **守卫**（`test_webui_contract` 新增 4 项）：解析 `_conf_schema.json` 的全部顶层键，
    逐个要求「落在某个分区的 `keys:` 里」或「在 `CONFIG_HIDDEN` 里」，漏一个就 FAIL 并
    报键名；反向再查「分区里写的键必须真实存在于 schema」（防拼错成死键）。
  - 顺带体检：schema 现有 27 个顶层键，除 `group_pools`（隐藏）外已全部有分区归属，无遗留孤儿。

## v0.47.1 (2026-11-15)

- **页脚再往下压：统计 / 日期当页脚看待**（用户：「说的是左下角和右下角，目前还不够底部，你把这两个当做页脚看待」）。
  - 上一版虽然把两者排到了同一行的最底部，但下沿还留着 58px（那是当初正文最后一行留下的余量），看起来仍像「正文最后一行」而不是页脚。
  - 现在下沿收到 **36px**（`_FOOT_PAD`），贴着卡片底边；与左右 54px 的安全边一起读，就是标准的海报页脚。
  - **顺带修一个圆角裁剪**：贴底之后日期右下角落进半径 30 的圆角里，不改的话最后一个数字的底部会被裁掉一小块看不出来但确实缺了。日期右沿改为比正文多收 8px（`CARD_W - _PAD_X - 8`），左下的统计圆点仍对齐 54px 正文边。
  - 守卫沿用 `test_card` 的「差异区必须落在右下/左下」两项（阈值 `CARD_H - 90` 对新位置仍成立），全部通过。

## v0.47.0 (2026-11-15)

- **卡面第二轮优化（版式 v5）**（用户：「①日期的字体得优化一下，而且日期和今日同款 x 人、第几次抽到最好放到底部，日期放到右下角、另一个放到左下角 ②去掉『游戏』，只需要显示作品 ③遮罩层太黑了，变浅一点，并且最好出一个配置项可以调节 ④印章位置也可以配置位置……默认就当前状态，不用改」）。
  - **页脚合成一整行**：左 = `今日同款 N 人 · 第 M 次抽到她`（17px + 档位色圆点），右 = **日期**（改用漫画体 19px、逐字加 1.2 字距、右对齐到安全边），`重抽` 标贴在日期左侧。原来日期与统计各占一行、还都挤在左边，看着像两行注释。
  - **眉标只写作品名**：不再拼「作品 · 游戏 / 动漫」的类型后缀（`CATEGORY_LABELS` 彻底不参与卡面），作品名为空时整条眉标不画。
  - **遮罩浓度可配 `card_scrim`**（int，百分比，默认 100）：缩放底部双层遮罩的黑（峰值 246）与角色色染色（峰值 150）；0~160 归一（`normalize_scrim`），配置写坏回落 100。默认值刻意保持与 v0.46 一致（用户说「默认就当前状态」），觉得太黑调到 70~85 即可。
  - **印章位置可配 `card_seal_pos`**（`name` / `top_left` / `top_right`，默认 `name` = 名字右侧）：
    - 左下与右下已被页脚占着，所以不提供；写错（如 `bottom_left`）一律回落默认（`normalize_seal_pos`）。
    - 放顶部时自动叠一层 `_top_scrim`（黑，峰值 120×浓度），亮色立绘上白字母仍读得清；顶部位置时角色名不再为印章让宽度（可排更长的名字）。
  - **调用点全传参**：`render_card(..., seal_pos=, scrim=)` 直接吃配置原始值（内部归一）。四处都接上——`main.py` 的「今日签重渲染」与正式出卡、`webui_api` 的重渲染、以及卡片调试（`_card_debug_core`）。**漏一处那条路径就还是默认样式**，这是最容易忘的地方。
  - **守卫**（`test_card` 新增 9 项）：只改日期文本 → 差异像素必须落在右下角；只改同款人数/次数 → 差异必须落在左下角（用 `ImageChops.difference(...).getbbox()` 判位置，比断字符串靠谱）；分类从 anime 改成 game → 卡图**字节完全相同**（证明类型后缀真的不参与渲染）；`scrim=40` 比 `scrim=130` 在文字区更亮；`top_right` 在顶部区间有档位色像素、默认样式同区间没有；两个归一函数对乱值/越界值不炸。

## v0.46.1 (2026-11-15)

- **工坊整页白屏：`ReferenceError: galQuoteCount is not defined`**（用户实报：控制台第一行
  `vue.global.prod.js:5 ReferenceError: galQuoteCount is not defined at setup`，紧跟着
  `TypeError: Cannot read properties of undefined (reading 'anima_ready')`）。
  - **根因（v0.45.1 埋的）**：加「印象语当前 N 句」时，`galQuoteCount` 只写进了**模板**
    （`{{ galQuoteCount }}`）和 **setup 的 `return`**，脚本里**从来没有 `var` 定义**。
    setup 执行到 `return { galQuoteCount: galQuoteCount, … }` 时直接抛 ReferenceError，
    整个 setup 中断 → 所有绑定都没返回 → 接着模板渲染 `meta.anima_ready` 又炸一次
    （第二条报错是假象，不是两个 bug）。
  - **修复**：在 `galQuotes` 旁边补上 computed，句数口径直接复用保存时用的
    `galQuoteList()`（`galQuotes` 是 textarea 的字符串，按行去空去重后的条数），
    「当前 N 句」与实际保存的条数从此一致。
  - **为什么守卫没拦住**：`test_webui_contract` 的 BINDINGS 只校验「模板用到 +
    return 暴露」，**不检查有没有定义**；v0.45.1 那条 `galQuoteCount` 恰好两项都过。
  - **新增守卫（堵这一类）**：从 setup 的 `return {...}` 抽出**全部键**（619 个，不再
    只查 BINDINGS 清单），逐个要求脚本里有 `var/let/const 键 =` 或 `function 键(`。
    以后再出现「只在 return / 模板里出现、脚本没定义」的绑定，`test_webui_contract`
    直接 FAIL 并列出缺的键名。

## v0.46.0 (2026-11-15)

- **新增「卡片调试」页签：网页里模拟抽卡，直接出一张卡**（用户：「找个地方做一下模拟抽卡吧，免得每次都要 qq 上输入指令然后重置，挺繁琐的，你直接在 webui 里面弄一个，这样出卡就能很方便调试了」）。
  - **为什么新开一页而不是塞进调试工具**：原「模拟抽签」是纯 dry-run，只告诉你「会抽到谁」，卡片还得去 QQ 里发指令才看得到；改完 `card.py` 想看效果更是要重抽一次。这一页是**真出卡**：参数面板 + 右侧 700×1200 预览，改完立刻重渲。
  - **两种模式**：
    - 随机抽 = 与 `/今日老婆` **同一条种子链路**（`derive_seed → candidates_for → pick_character`），用户 ID / 日期 / nonce / 群号都可改，改 nonce 就是「换老婆」的结果；「换一个人」按钮随机换 uid 一键再看一张。
    - 指定角色 = 直接选角色 + 选立绘（按种子取图 / 最新 / 第一张 / 第 N 张），适合专挑某张立绘调版式。
  - **覆盖项**（只影响这一次渲染，**绝不写回角色库**）：档位、一句话简介、印象语、同款人数、总次数、「重抽」标。印象语留空时按签从 `quotes` 池确定性选一句，与真实抽卡一致。
  - **三条纪律**：不写 `draws`、不生图、不消耗换老婆次数；产物落 `data/debug_cards/`（**不进 `cards/`**，否则会混进正式卡图并被 `_prune_cards` 一起清），后端只保留最近 24 张。
  - **跳过没立绘的角色**：角色库里大半条目可能还没有立绘，随机抽撞上就等于空转。默认开启「跳过没立绘的角色」（内部 nonce+1 继续抽，最多 40 次），并回报「跳过 N 位」；关掉时明确告诉你为什么出不了卡（而不是静默失败）。
  - **预览与看原图**：接口返回 560px JPEG 的 `preview` data URL（700 宽 PNG 的 base64 有 1~2MB，过 postMessage 太慢），点图走既有的 `openViewer` → `/image/data` 拿真 PNG。
  - **后端**：`_card_debug_rows` / `_card_debug_src` / `_card_debug_prune` / `_card_debug_core` + `h_card_debug`，路由 `POST /debug/card`；`_UI_MENUS` 加 `carddbg`（放在 `debug` 之后）。
  - **前端**：`menuOpts` 加「卡片调试」页签，容器用普通 div + flex（**不用 n-space**，vendored Space 的固定 key 在 v-if 切换时会串页）；切页签时若 `/pools` 还没到就补拉一次（角色下拉与立绘张数都来自它）。
  - **守卫**：新增 `tests/test_card_debug.py`（临时库 + 桩插件，26 项）：随机抽只落在有立绘的角色、失败给人话原因、覆盖不写回角色库、不写 `draws`、不新增立绘行、`debug_cards/` 按上限清理。`test_webui_contract` 页签数 12→13 并新增「carddbg 紧跟 debug」断言、BINDINGS 补 21 个键、ROUTES 补 `/debug/card`。

## v0.45.1 (2026-11-15)

- **导入成功了但资料页是空的（只有印象语显示）+ 新增卡面「一句话简介」+ 印象语可到 10 句**（用户实报三条：①「导入成功了，但貌似只有印象语是成功渲染出来了，其他资料都是空的」②「导入文件的印象语可以弄10条」③「可以加一个字段：AI一句话简介，卡面上也许需要这个」）。
  - **根因（①，前端回填漏在页签上）**：`galProfile`（资料表单）只在 `switchGalTab('profile')` 里从 `detailEntry` 填充，而换角色那条 watch **只把表单清空**（`galProfile.value = {}`）——角色详情进来时页签本来就是「资料」，用户不会去点它，于是表单永远空着。印象语之所以正常，是因为它另有 `Vue.watch([galCharId, detailEntry])` 在同步。也就是说 v0.42.0 合并页签时就埋下了这个坑，只是没导入资料时「空着也不明显」。
  - **修复（①）**：换角色时 `fillGalProfileFromEntry(true)` 立刻回填；新增 `Vue.watch([galCharId, detailEntry])` 跟随数据刷新（导入资料、AI 落库、别处改条目都会同步过来）。回填前用**内容指纹** `galProfileBaseline` 比对：表单内容与上次回填不一致 = 用户改过（或 AI 刚填了建议），此时跳过，绝不用后台刷新冲掉正在敲的字。没用「dirty 标志 + `@update:value`」是因为 `n-input` 上 `v-model:value` 与 `@update:value` 同时写会互相顶掉监听。
  - **新增 tagline（③）**：`_PROFILE_KEYS` 加 `tagline`（一句话简介，≤60 字）。卡面取 `tagline → bio → title`（`bio` 往往像百科条目，印在卡上太长）；资料页新增「一句话简介」输入框 + **「AI 写一句」**（只跑一次 `profile_gen` 且只取 `tagline`，不动其它字段）；导入维度、中文别名（一句话简介 / 一句话 / 卡面简介 / slogan）、帮助页字段表与示例、样例文件全部同步。
  - **印象语 10 句（②）**：存储上限本来就是 20 句，这次把 UI 与文档说清楚——输入框 rows 4→6、加「当前 N 句」实时计数、提示改成「建议 10 句左右（最多 20 句）」；`docs/samples/` 两份样例每位角色给满 **10 句**印象语并补上 `tagline`。
  - **守卫**：`test_profile_import` 新增 5 项（导入维度含 tagline / 中文别名映射且「简介」仍归 bio / 60 字截断 / 维度计数含 tagline / skip 补上空的 tagline）；`test_card` 新增「tagline 优先于 bio」（同图对比字节）；`test_ui_v042` 新增 5 项（换角色立刻回填 / 跟随 detailEntry 同步 / 指纹保护 / tagline 字段 / 印象语句数与 rows）；`test_webui_contract` 的 BINDINGS 补齐 `galTaglineBusy / genGalTagline / galQuoteCount`。全部脚本式自检通过。

## v0.45.0 (2026-11-15)

- **今日老婆卡改版（版式 v4）**（用户：「接下来优化一下卡片，感觉金边没啥必要，也有可能是现在的金边太丑了，有改进的方案吗，还有 SABC 可以用一种艺术字体或者艺术图案放上去，而不是现在的五角星。其他地方就是排版了，现在没有层次感，作品信息，角色名字，角色一句话简介，角色印象语的分布，左上角的『今日老婆』好像不要会更好一些。而且感觉字体不太好看，可以用漫画体吗。」）
  - **去掉档位色宽边框**：原来 14px 宽边框 + 纵向渐变 + 高斯泛光 + 内侧高光环，四层叠起来又厚又抢戏。现在立绘满版铺到圆角边上，最外圈只留 1px 半透明白线收边；档位色改为**只做小面积点缀**（印章 / 眉标竖线 / 印象语引文竖线 / 统计圆点），金不再铺满一圈。
  - **档位徽章 → 档位印章**：删掉 `_tier_emblem`（S 五角星 / A 菱形 / B 圆环 / C 圆点）。新增 `_tier_seal`：圆角方块 + 档位色纵向渐变 + 白色内描边 + 大写字母，整体 `-7°` 微倾做出贴纸感，落在名字右侧。字母特意**用名字字体（等线 Bold / Noto Sans CJK Bold）而不是漫画体**——实测随包漫画体的 A~D 太花哨（B 像折角、C 像方括号），印章上一眼认错档位，得不偿失。
  - **排版分层**（原来名字/统计/日期挤在一起，没有主次）：自上而下按字号与透明度递减——作品眉标（小字 + 档位色竖线 + 字距）→ 角色名（78px 大标题，超长自动缩到 44）→ 一句话简介（新进卡，取 `profile.bio`，没填时退到 `profile.title`，柔和小字最多两行）→ 档位色短分隔线 → 印象语（左侧 3px 引文竖线，漫画体）→ 统计行 → 日期。
  - **去掉左上角「今日老婆」胶囊**（题目 + 玻璃底 + 柔光三层），同时删掉只服务它的 `_glass_pill` / `_pill_glow` / `_title_pill` / `_top_scrim`。
  - **底部遮罩重写**（`_bottom_gradient` → `_bottom_scrim`）：黑（峰值 246）+ 角色色染色（峰值 150）双层，曲线换成**折线 + smoothstep**（`_pw` / `_ramp`）而不是幂函数。根因：幂函数在下半部（文字区）压暗不足，白/浅粉这类亮色立绘上白字直接糊掉（本地用纯白立绘实测复现）。
  - **字体换漫画体**：随包分发 `fonts/ZCOOLKuaiLe-Regular.ttf`（站酷快乐体，SIL OFL 1.1，1.5MB，GB2312 6763 字全合成），名字 / 印象语 / 眉标优先用它。字体链 `_comic_font_path`：用户 `data_dir/fonts/`（文件名含 comic / kuaile / 漫画 等关键字即优先，**换字体不用改代码**）→ 随包 `fonts/` → 系统 STHUPO / SIMYOU 等。
  - **缺字逐字回落**：漫画体没有生僻日文汉字字形（凪 / 雫 / 栞 / 緒 …）。新增 `_has_glyph`（单字位图与「必然缺字」的 PUA 位图比对）、`_runs` / `_mixed` / `_wrap(fallback=…)`，缺字自动换等线逐字绘，名字里混异体字也不会出现豆腐块。
  - **打包**：`build_zip.ps1` 的 `$includeList` 补 `fonts`（显式清单，漏了就是「仓库有字体、包内没有」的静默失效）。
  - **守卫**：`tests/test_card.py` 改写边框相关断言——立绘满版（边缘像素必须等于立绘原色）、四档印章底色互不相同 + S 为金色系、`profile.bio` 加与不加输出不同、漫画体覆盖常用汉字且能识别缺字、生僻字名字仍可渲染。

## v0.44.0 (2026-11-15)

- **新增「角色资料导入」与「帮助」页**（用户：「插件那边可能无法联网搜索角色资料，能不能做一个导入功能，导入角色资料（包含印象语）呢，可以单角色导入，可以多角色导入，导入功能要做弹窗面板看解析概览，能看到导入的维度（维度加开关可选导入），还有选项（出现已经存在内容的字段是覆盖，还是跳过）……最好再做一个帮助页面」）。
  - **需求背景**：`/pools/profile_gen`（AI 补资料）走的是「websearch + LLM」，真机上经常拿不到资料（没有搜索提供商 / 模型没联网 / 站方反爬）——用户手上却常已有整理好的档案。原 `/pools/import` 是**建角色**（id / name / tags_en），补不了已有角色的百科字段。
  - **后端（新，webui_api.py）**：`POST /pools/profile_import/preview` 只读解析 + `POST /pools/profile_import` 落库。
    - 解析容错：单对象（单角色）/ 数组 / `{"entries":[...]}`（可带 `pack` / `series`）三种顶层形态；键名支持**中文别名**（简介/生日/身高/声优/身份/性格/萌点/备注/印象语/评级）；`profile` 子对象与平铺字段都认；未知键丢弃；单条不合格只进 `bad` 列表不拖垮整批；上限 500 条。
    - **维度** = 资料 8 字段 + 印象语 + 评级。`fields` 只写启用的维度，关掉的整维绝不写库。
    - **匹配三档**：`id` → 名字+作品（精确、忽略大小写）→ 全库唯一的名字；同名多条不猜，算未匹配。
    - **冲突策略**：`skip`（只补空，已有内容的字段一个字都不改）／`overwrite`（用导入值替换）。
    - **未匹配**：`create_missing` + 条目自带 `tags_en` 才新建（`verified=false`、写 `added_at`、卷名取 `pack` 或解析出的 `pack_hint`）；否则跳过并给原因。
    - **只动资料**：改的是卷文件里的**原条目**，`strategy`（参考图/画法）、`cover`、`avatar`、`verified`、`added_at` 一概不碰（同 v0.9.10「改个名字把参考图清空」的教训口径）。
    - 预览按条返回 `current`（库里现值）/ `incoming`（本次值）/ `match_by` / `can_create`，前端本地算「写入 / 覆盖 / 跳过」，改开关与策略不再往返后端。
  - **前端（新弹窗 + 新页签）**：
    - 角色库工具栏「导入资料」、角色详情「资料」页签「从 JSON 导入资料」（从详情页进来默认勾「只处理这个角色」，JSON 里没有这个角色时自动放开筛选并提示）。
    - 弹窗两步走：单角色 / 多角色模式 + 「填入示例」+ .json 文件选择 + 解析预览 → 概览（共几条 / 已匹配 / 未匹配 / 可新建 / 坏条目原因）；**维度开关**（两列网格，每维显示「N 条有值」+ 维度全开/全关）；**冲突策略**（跳过 / 覆盖）；**未匹配新建**开关 + 卷名；**逐条勾选**（每条一行：勾选框 + 名字 id + 库里已有/将新建 + 逐维度 chip 显示「写入 / 覆盖 / 跳过 / 不导入」，chip 有 tooltip 说明）；底部实时汇总「将写入 N 项 · 覆盖 N 项 · 跳过 N 项 · 新建 N 个角色」。导入后重新拉一次预览，让「当前值」反映刚落库的结果。
    - **「帮助」页签**（放在素材库与配置之间）：文档**数据驱动**——`helpDocs` 数组里一条一篇（`intro` / `fields` 表格 / `example` 代码块 / `notes`），模板通用渲染，后续补「工作流格式」「配置项说明」直接加数组项即可，不会再堆成一坨文字。首发三篇：通用约定、角色导入（建角色）、角色资料导入（补档案，含匹配规则 / 冲突策略 / 维度开关 / 新建条件）。弹窗里的「看格式说明 →」跳 `gotoHelp('import_profile')`。
  - **样例数据（不进包）**：`docs/samples/异环角色资料_多角色.json`（《异环》5 位角色：薄荷 / 娜娜莉 / 早雾 / 浔 / 哈索尔，带 tags_en，两套导入都能用）与 `异环角色资料_单角色_薄荷.json`（单对象 + 中文键名，覆盖别名路径）。资料 2026-11-15 检索自萌娘百科 / 百度百科等公开资料，可能与游戏内最新文本有出入。
  - **守卫**：新增 `tests/test_profile_import.py`（41 项）：三种顶层形态 / 中文键别名 / 印象语按行 / 坏条目隔离 / 匹配三档 / skip 不覆盖且只补空 / overwrite 覆盖 / 资产字段原样保留 / 维度开关不写库 / `only` 只写勾选项 / 未匹配新建与缺 tags_en 不建 / 预览不写盘。`test_webui_contract` 的页签数量守卫 11 → 12、BINDINGS / ROUTES 同步。`test_template_structure` / `test_html_integrity` / `test_inline_js` / `test_ui_v042`（含 CRLF）/ `test_dedupe` / `test_schema` 全过。

## v0.43.3 (2026-11-15)

- **三件事一起修**（用户反馈：①「不仅是角色详情页的 tab，其他页面一样存在问题，主要是因为顶部悬浮固定了，导致下面内容区域没有跟顶部的间距」②「素材库的主题、场景那些，没办法编辑提示词吗」③「顺便在角色详情立绘页面默认选择图生图重绘」）。
  - **① 固定条下沿间距（全站）**：v0.43.2 只改了角色详情的 `.sticky-head`（12px→22px），但工坊里其实有**三种**固定条，另外两种一直没管：
    `.sticky-sec`（分区标题，12px）、`.sticky-tools`（各页工具行，**0px**）。所以除详情页外，角色库 / 作品库 / 试画台 / 抽签记录 / 用户 / 调试 / 素材库 / 配置页的工具行钉住后，正文是直接贴着条底边滑过去的。现在三者统一：整页头 20px、分区头 18px、工具行 16px 下沿留白 + 统一 `border-bottom` 分隔线 + 略强的下投影（钉住时正文从阴影下「滑过」）。
    ⚠️ 踩坑记一笔：`.stack > * + *` 的 `margin-top: 12px` 会与固定条的 `margin-bottom` **折叠取 max**，所以只调 padding、或把 margin 写成 ≤12px，视觉上一点变化都没有。
  - **② 主题 / 场景的提示词现在可以直接编辑**：原设计里主题由三部分组成——`*_kw`（按中文子串从维度池筛子集，**不直接进提示词**）、`fixed_dims`（**原样写进提示词**的固定短语，中英各一份）、`plain_dims`（整维不提）。第三项以前只能在弹窗里手写 **JSON**，等于「场景包的提示词改不了」，所以看起来像不能改。
    - 弹窗重做：`fixed_dims` 改成**逐条可编辑的提示词行**（维度下拉 + 中文短语 + 英文 tag + 删），`+ 添加固定短语` 一次加一条；中英都空的行保存时直接丢弃，维度重复后者覆盖前者。
    - **内置项也能「编辑」**：内置是 `prompt_gen.THEMES` 源码常量，点「编辑」自动**复制成 `usr_` 自定义副本**再打开弹窗（提示文案说明「想彻底替换就把原内置项停用」），不用再先点「复制为自定义」。
    - 列表新增**「提示词」列**：显示「固定 4 维 · 关键词 3 组 · 置空 1 维」（全随机的显示「全随机」），一眼分出「固定提示词的场景包」与「只筛子集的普通主题」。
    - 顺带修两个会静默吞配置的坑：①`_normalize_presets` 以前只认 `fixed_dims[dim].zh`，**纯英文（danbooru 串）写的固定短语会被丢掉**，现在中英任一非空即保留；②内置场景里「zh/en 都空」的固定维（如沙滩包的鞋袜 = 该维不提）在后端规范化时会被丢，导致复制出来的副本「鞋袜又变回随机」——编辑器读入时把这种条目自动转成 `plain_dims`（两者在 `pick_variations` 里效果一致），语义不再丢。
  - **③ 详情页生成面板默认「图生图重绘」**：进角色详情 → 立绘页签，只要有可用生成源（参考图 / 启用中的立绘），画法默认就是「图生图重绘」并把默认源自动选好；一个可用源都没有的角色回落「补一张」，避免对着空生成源点不出图。用户手动点过画法后按「当前值 ≠ 上次自动值」锁定，数据再变也不覆盖；换角色时重新回到自动判定。
  - **守卫**：`test_presets` 新增 8 项（fixed_dims 英文保活 / 中英都空与未知维度丢弃 / 编辑器逐行编辑 / 内置可编辑自动复制 / 提示词概况列 / 默认图生图重绘），`test_webui_contract` 的 BINDINGS 清单同步（`duplicatePresetTheme` 不再暴露——内置项「编辑」已覆盖复制语义，清单腐化守卫要求暴露的键必须被模板用到）。`test_inline_js`（node --check）、`test_template_compile`（Vue.compile）、`test_template_structure`、`test_html_integrity`、`test_ui_v042`（含 CRLF）、`test_batch_fill` 全过。

## v0.43.2 (2026-11-15)

- **详情页「补齐配额」后顶部队列一片空白、画完的图不自动出现**（用户实报两条：①「点击补齐配额，提交之后应该在导航栏展示队列信息，现在顶部队列那块无任何显示」；②「每次画完一张，界面就应该自动显示出那张照片」）+ **页签下沿贴内容太近**（用户实报）。
  - **现象**：详情页点「补齐配额」确认后，顶栏「出图队列」一直显示「空闲」，点开队列面板也写着「当前没有排队 / 进行中的出图任务」；立绘墙要等整批结束才一次性冒出一堆图。
  - **根因（后端读错属性名，队列快照里根本没有批量补图）**：`h_queue_list` 写的是
    `runner = getattr(plugin, "_batch_runner", None)` —— `_batch_runner` 是 **webui_api 的模块级函数名**，插件实例上从来没有这个属性（真正的属性是 `_batch_runner(plugin)` 里挂的 `plugin._batch`）。于是 `batch` 恒为 `None`，`/queue/list` 只回单张任务（试画 / 生成立绘 / 头像），批量补图这条线在顶栏与队列面板里**完全不存在**。`avatar_batch` 同理（`_avatar_runner` 在首个批量头像跑起来之前也不存在）。
  - **根因（前端只在整批结束时才刷墙）**：`pollGalFill` 只在 `snap.running === false` 时 `refreshAll()`；运行期间每 2s 轮询只更新计数，从不重取立绘列表 → 墙上一张不动。
  - **修复（后端）**：`h_queue_list` 改读真实属性 `plugin._batch` / `plugin._avatar_runner`（不存在则回 `None`），批量补图与批量头像的 `snapshot()` 正常并入快照。
  - **修复（前端·顶栏）**：新增 `queueTopText` computed，顶栏文案收口——批量在跑时显示「出图队列 · N 张（批量 x/y）」；`doFillStart` / `doBatchStart` 成功后立刻 `pollQueueTop()`，不必等 3s 轮询。队列面板把批量补图**逐张展开**：`角色名 · 第 x/y 张 · 题材` + 状态（生成中 / 待画 / 失败原因 / 跳过），已完成的图不占行（在墙上看）。
  - **修复（前端·逐张刷新）**：新增 `noteBatchProgress(snap)` 增量钩子，按 `snapshot.done` 的增量决定要不要重取数据——在详情页就刷立绘墙（`loadGalItems(..., keepSel=true)`，顺手不清用户正在勾的批量选择）+ 速览卡，在总览就刷指标卡。`pollBatch` / `pollGalFill` 两条轮询都接上，`doFillStart` / `doBatchStart` 时把 `batchDoneSeen` 归零。刷新页面后接上正在跑的队列也能逐张出图。
  - **修复（样式）**：`.sticky-head` 下沿留白 12px → 22px、内边距 10px → 14px、头部与页签间距 8px → 10px，页签容器再补 2px 下沿。注意 `.stack > * + *` 的 `margin-top: 12px` 会与固定头的 `margin-bottom` **折叠取 max**，所以必须写到大于 12 才有实际效果（只调 padding 不够）。
  - **守卫**：`test_batch_fill` 新增 `queue_snapshot_guard()` 4 项——桩插件（`_batch` 为真 `BatchRunner`、`_avatar_runner` 不存在）实走 `h_queue_list`，断言快照带出 `batch.running/total/items/done` 且 `avatar_batch` 为 `None` 时不炸。`test_ui_v042` / `test_webui_contract` / `test_html_integrity` / 内联脚本 `node --check` / 模板配对 / `Vue.compile` / CRLF 全过。

## v0.43.1 (2026-11-15)

- **自动选源选了 #1 号立绘，而不是主参考图 / 出卡图**（用户实报）。
  - **现象**：角色明明设了主参考或出卡图生图源，切到「图生图重绘」时生成源却默认选中了立绘 #1。
  - **根因（加载竞态，两层叠加）**：
    ① 角色详情是 `Promise.all([loadGalItems(cid), loadGalRefs(cid)])` **并行**加载的。立绘索引走 SQLite 查询，通常比参考图（读卷 JSON + 读图片文件 + 生成缩略图 data URL）先返回；`watch([galItems, galRefs])` 第一次触发时 `galRefs` 还是空数组、`galMainRef` 还是空串，`genSources` 里只有立绘 → 自动选源只能落到第一条立绘。
    ② 参考图后到、`watch` 第二次触发时，`ensureDefaultGenSource` 开头是 `if (galRefsSel.value.length) return` —— 把**自动填进去的值**当成了「用户的选择」，从此永不纠正。
  - **次要因素**：匹配用的是 `paths.indexOf(prefer)` 严格相等，而卷里 `strategy.refs` 混存绝对路径（上传）与相对路径（`refs/xxx.png`，立绘转参考图）—— 即使参考图已在列表里，格式不同也匹配不上。
  - **修复**：
    ① 新增 `galSrcAutoPicked` 记录「当前值是自动填的哪一张」；`ensureDefaultGenSource` 只在「还没选」或「当前值就是上次自动填的那张」时才动手，找到更优候选（出卡源 → 主参考 → 第一张）就替换；`selectGenSource` 用户一动手立刻清标记，之后数据再变也不覆盖。
    ② 新增 `_samePath(a, b)` 归一比较：反斜杠统一、大小写不敏感、绝对 vs 相对按后缀匹配，且**要求短的一方至少带目录**（否则 `main.png` 会和 `portraits/c1/main.png` 误判同图）。
    ③ `watch(galRefsLoading)` 在参考图加载完成后再补一次自动选源（不再依赖 `galRefs` 与 `galItems` 谁先到）。
    ④ `_defaultGenSource()` 拆成纯计算并返回 `{path, label}`，生成源条上新增一行「已自动选中：**主参考图**（手动点其它图即可覆盖）」，用户不用再猜为什么选的是这张。
    ⑤ 头像生成弹窗的 `pickDefaultAvatarSrc` / `avatarGenSrcLabel` 同步改用 `_samePath`（同一类绝对/相对混存问题）。
  - **验证**：`test_ui_v042` 新增 6 条守卫（可纠正、用户优先、loading 补选、归一比较、UI 说明、优先级顺序），并把页面里的 `_samePath` **原样抠出来交给 node 真跑 8 个用例**（绝对 vs 相对、反斜杠、大小写、空值、仅 basename 相同、同名不同目录）。28 个脚本式自检全过。

## v0.43.0 (2026-11-15)

- **新增「素材库」页签：主题 / 模板 / 场景 / 维度词表可视化增删改**（用户：「找个地方可以配置主题，模板，场景那些，专门搞个页面做这些事情，增删改」）。
  - **现状调研结论**：这几类数据**全是 `prompt_gen.py` 里的硬编码常量，全仓零 CRUD**。`THEMES` 共 50 条（`random` 1 + `tpl_` 立绘模板 4 + 内容主题 10 + `art_` 纯画风 25 + `scene_` 完整场景包 10），`DIMS` 11 个维度词池；`/themes` 只吐 `{id,label}`，前端只有三处只读下拉，要改只能改源码重打包。配置项 25 个键类型只有 `string/int/float/bool`，`_coerce` 会把 list 强转成 str，**不能**塞进 `_conf_schema.json`。工作流列表真源在外部萌绘 `config.workflows`，本插件只读选用。
  - **方案**：用户数据独立落 `data_dir/waifu_presets.json`（不进包、升级不丢、不进 SQLite），结构为 `{themes[], disabled_builtin[], dim_custom{}, dim_disabled{}}`。`prompt_gen` 增加 `set_custom_presets(provider)` / `all_themes()` / `_pool_for(dim)`，由 `webui_api.register()` 挂一个「读内存缓存」的 lambda（每次出图都会问，不能读盘）；保存 handler 落盘后 `reload_presets()` 换缓存，下一张图就吃到新数据。**无自定义时返回的列表与内置常量逐项相同，抽签结果逐位不变**（守卫验过）。
  - **页面**：固定头部 + 三个分区锚点。①「主题 / 模板 / 场景」表格：内置 50 条源码只读、可停用/恢复、可「复制为自定义」；自定义项可新建 / 编辑 / 删除 / 停用，编辑弹窗支持 `label`、`group`、6 个 `*_kw` 关键词、`plain_dims` 置空维度、`fixed_dims` 固定短语（完整场景包用）。②「维度词表」：11 个池切换，内置短语可禁用/恢复，自定义短语可增删（以中等权重参与随机抽取，也能被主题关键词筛中）。③「工作流（只读）」：列出萌绘提供的工作流，文案明确「本插件没有写权限」，指到配置页与角色编辑抽屉去选用。
  - **交互**：所有增删改走**整体 POST 即时保存**（不用滚回顶部点保存），并用 `_presetsSaveChain` 串行化请求——每次 POST 带完整 state，若不串行，A 先发后到会用旧 state 覆盖 B。保存后自动 `loadThemes()` 刷新三处主题下拉。
  - **数据护栏**：自定义主题 id 强制 `usr_` 前缀（`random/tpl_/art_/scene_` 都承载业务语义：轮换池排除、`themeOpts` 分组、`fillThemePool`，撞前缀会搞乱内置逻辑）；`_normalize_presets` 做白名单 + 去重 + 长度/数量上限，`disabled_builtin` 只允许内置 id，`dim_custom`/`dim_disabled` 只认 11 个已知维度，`plain_dims` 只认维度名。
  - **全链路接线**：`get_theme` / `content_theme_ids` / `resolve_theme` / `apply_theme` 的关键词子集 / `_pick_dim` / `_fixed_item` / `dim_pool_options` / `h_themes` / 批量补图的 4 处标签映射全部改走合并后的数据；`batch_fill.content_theme_ids()` 用 `getattr` 兜底，保持测试桩只给 `THEMES` 时仍可独立跑。
  - **顺手修**：配置页 `CONFIG_SECTIONS` 漏收录 `batch_require_ref`（`_conf_schema.json` 里有这个开关，但工坊配置页根本看不到）——已补进「萌绘生图」分区。

- **验证**：新增 `tests/test_presets.py`（44 项）：无 provider 时行为逐位不变、自定义主题进 `get_theme`/轮换池/`resolve_theme` 随机摇池、内置主题停用、自定义短语进抽签池与下拉、内置短语禁用、`_fixed_item` 兜底、`_normalize_presets` 脏数据白名单、以及**真跑 asyncio + 临时目录**验 `GET/POST /presets` 写盘 → reload → provider 立刻生效 → `h_themes` 返回合并列表。`test_webui_contract` 的页签数量守卫 10 → 11、BINDINGS / ROUTES 同步补齐。**28 个脚本式自检全过**（含 `Vue.compile` / `node --check` / 标签配对 / CRLF）。
  - 额外做了**无头 Chrome 真渲染**：注入桩桥切到素材库页截图 + `getBoundingClientRect()` 量各区块，确认固定头部、主题表、维度词表、工作流三区无重叠。这一步抓到一个静态检查抓不到的白屏：`workflows` ref 一直没暴露给 `setup return`，模板里 `workflows.length` 抛 `TypeError` 让右侧整片空白；已补暴露并写进 `test_presets` 守卫。

## v0.42.2 (2026-11-15)

- **总览页区块重叠修复**（用户实报「总览页面样式有问题，有区块重叠了」）。
  - **现象**：四张指标卡底部的进度条被裁掉半截；第二行「立绘配额与出卡源 / 最近抽签」压在指标卡下缘；最下面的快捷入口按钮行又压在第二行卡上。三行内容层层叠在一起。
  - **根因**：`.ov-card` 写了 `height: 100%`，而本页**没有全局 `box-sizing: border-box`**（默认 `content-box`）。百分比高度按 `n-gi` 的 grid 行高解析成**内容盒**高度，`padding: 14px 16px`（上下共 28px）+ 1px 边框（共 2px）额外加在外面 → 每张卡实际比 grid 行高出 30px；但 `n-grid` 父容器仍按行高排布，后面的兄弟元素就按「矮了 30px」的位置继续排，视觉上直接压上来。同时 `overflow: hidden` 把超出的 `.ov-bar` 裁掉，看起来又像内容缺失。
  - **实测证据**（headless Chrome 1440×1000 + 桩桥注入假数据，`getBoundingClientRect()`）：第一个 `n-grid` 行高 `120.375px`、卡片 border-box `150px`；第二个 `n-grid` 行高 `211.125px`、卡片 `241px`；`.ov-quick` 的 `top=537` 落在第二行卡片 `bottom=555` 之上 → 重叠 18px。这个 bug 纯 JS/CSS 静态检查抓不到，必须真渲染量几何。
  - **修复**：① `.ov-card` 去掉 `height: 100%`、显式 `box-sizing: border-box`；② 两个总览 `n-grid` 加 `class="ov-grid"`，用 `.ov-grid > div { display: flex; }` + `.ov-grid .ov-card { flex: 1 1 auto; width: 100%; }` 让卡片在 grid 行内等高对齐而不溢出（`n-gi` 渲染为无 class 的直接子 div，所以选择器用 `> div`）；③ `.ov-icon` 从 `float: right` 改成绝对定位右上角，不再挤占标题行的文本流。
  - **验证**：修复后重新截图 + 逐块测量 —— `n-grid#0 bottom=302` 与 4 张指标卡 `bottom=302` 完全一致，`n-grid#1 bottom=525` 与 2 张卡一致，快捷入口 `top=537` 与其保持 12px 间距；6 张卡内部最后一个子元素的 bottom 全部小于卡片 bottom（无裁切）。`tests/test_ui_v042.py` 加静态守卫，防止 `height: 100%` 被加回来或 `ov-grid` 类被漏掉。27 个脚本式自检全过。

## v0.42.1 (2026-11-14)

- **「删除立绘图片」全仓安全审计 + 加固**（用户要求对 v0.42.0 那个数据事故做全局复查，而不是只修触发它的那一条路径）。审计范围：`store.py` 全部 `DELETE FROM`、`webui_api.py` 全部破坏性路由与 `unlink`/`shutil.move`/`rmtree`、`main.py`/`draw.py`/`batch_fill.py` 的后台清理、前端所有 `apiPost` 删除端点与两段确认。结论：**没有任何后台自动逻辑会删 `portraits/`**（启动时只清 `cards/*.png` >90 天与 `try_cache/*.png` >7 天；出图 staging 只删副本）；但查出 5 处同类隐患，其中 2 处是真会「删了找不回来」的。

- **① 日常操作「立绘转参考图」是硬删，不进回收站（最高危，且是常用功能）**：
  - **根因**：`webui_api._unlink_portrait` 直接 `(data_dir/rel).unlink()` + `delete_portrait(rel)`。虽然内容先复制成了 `refs/mv_<digest>.png`，但原文件名、seq、prompt、停用态全丢，用户反悔只能重新出图。CHANGELOG 里「调试类删除一律走回收站」的口径从没覆盖到这条路径。
  - **修复**：与「彻底删除」统一——先 `portrait_by_file()` 取整行，`_trash_files(meta={rel: 整行})` 写 `_meta.json` 后移入 `data/_trash/`，再按主键删行。回收站一键还原能把停用态、提示词、尺寸一起写回。
  - 顺带把 `store.delete_portrait` 改成可选 `row_id`（按主键最多删一行）；历史脏数据里出现过两行共用同一 file，按路径删会一次带走两行。

- **② 批量删除进回收站却没写 meta ——「找得回文件、找不回数据」**：
  - **根因**：`/debug/reset_char_day` 与 `/debug/clear_portraits` 调 `_trash_files(plugin, files)` 时都不传 `meta`；`_trash_files` 的 `saved` 为空就不写 `_meta.json`。还原只能靠文件名正则猜 `date/seq/seed`，`prompt/theme/dims/active` 一律丢失，停用图还原后还会被重置成启用。
  - **修复**：`store.reset_char_day` 改为 `SELECT *` 并返回 `removed_rows`；新增 `store.char_portrait_rows(cid)` 让「按角色清空」在删行**之前**抓全部整行；两个 handler 都把完整 meta 传给 `_trash_files`。守卫真跑验证：6 张立绘（含 1 张停用）→ reset 删 1 张、转参考图删 1 张、批量清空删 4 张，三种路径的 `_meta.json` 都逐张保留 `prompt/active`。

- **③ `reset_char_day` 仍按 `(char_id, date)` 批量清卡路径**：SQL 是 `UPDATE draws SET card_path='' WHERE char_id=? AND date=?`，会把该角色当日**所有用户**的卡路径清空，制造一片死链，与 v0.42.0 刚收敛的「只删一张立绘」口径矛盾。收窄为 `AND portrait_file=?`（只清用了那张立绘的签）；`cleared_draws` 也只在确有其图时统计。

- **④ 前端两个「按角色清库」入口同名覆盖 —— 作用对象错乱**：
  - **根因**：`index.html` 里定义了两次 `async function doClearCharPortraits()`，JS 后定义覆盖前定义。「今日签操作」区的按钮文案写着清 `dbgState.draw` 的角色、armed key 是 `quick:clear_portraits`，实际执行的却是高级区那个用 `dbgChar2` / `dbg:clrport` 的版本 → 按钮点了像没反应（arm 状态永远对不上），`dbgChar2` 为空时直接报「请选择角色」，更糟的是可能清掉**另一个角色**的立绘。
  - **修复**：抽 `_clearCharPortraits(cid, label, armKey)` 共用实现，拆成 `doClearCharPortraitsQuick()`（用刚查到的角色）与 `doClearCharPortraits()`（用 `dbgChar2`），两个按钮各绑各的；`setup return` 里重复的同名 key 也去掉。两段确认现在统一显示「作用对象 + 页面张数 + 含已停用 + 所有用户共用 + 文件进回收站可还原」。

- **⑤ 其它护栏（同一轮收口）**：
  - `/refs/unbind` 的 `delete_file=true` 以前只校验「落在 data 目录内」，若 path 指向 `portraits/` 会在解绑后硬删文件而 `portraits` 行还在 → 立绘墙出现「文件丢失」且不可恢复。现在拒绝 `portraits/` 路径并给明确提示，refs 文件的删除也改走回收站。
  - `/refs/orphan_delete`、强制换签的 `_delete_card_files` 两处硬 `unlink` 改走 `_trash_files`（后者是调试类删除里唯一漏网的，历史 CHANGELOG 声称已统一其实没有）。现在 `webui_api.py` 只剩 `/avatar/discard` 一处硬删，且只作用于 `avatars/_pending_*` 候选图。
  - `/trash/purge` 旧版「`stamps` 为空 = 全清」，漏传参数即可一次 `rmtree` 掉所有可恢复的立绘。全清现在必须显式带 `purge_all=true`，前端 `doTrashPurgeAll` 同步适配。
  - 批量去重 `pools/dedupe` 补两段确认（以前前端硬编码 `confirm:true` 一键提交，是维护区唯一没有两段确认的批量破坏入口）。

- **审计结论（保留项，非遗漏）**：`store.clear_char_portraits` 的 `DELETE FROM portraits WHERE char_id=?` 是全仓**唯一**仍会一次删多张立绘的宽条件，语义就是用户主动的「清空该角色立绘库」，不改；它现在有服务端 `confirm`、前端两段确认、逐张完整 meta 三重约束，且函数注释写死了调用方必须满足这三条。`/trash/purge` 与 `/portraits/set_active`（≤500 张，可逆）同样保留。
- **给之前那次误删的补救说明**：v0.42.0 之前被删的图在 `data/_trash/<时间戳>/` 里（没被硬删），调试工具 →「回收站」按时间戳「全部还原」即可搬回；那一批没有 `_meta.json`，还原会从文件名恢复 `date/seq/seed`、停用态按启用处理，提示词等元数据找不回来（旧版限制）。新版本之后的删除不再有这个损失。
- **验证**：新增 `tests/test_portrait_delete_safety.py`（AST 抠函数体做静态约束 + 真 SQLite/真回收站跑 reset、转参考图、批量清空三条路径）；`test_webui_contract` 契约清单补新入口。**27 个脚本式自检全过**（含 `Vue.compile` / `node --check` / 标签配对 / CRLF）。

## v0.42.0 (2026-11-14)

- **工坊改版 + 四个旧问题挖根因**（用户一轮提了 11 条：图生图默认图源 / 角色图库 / 头像生成报错与预览 / 立绘启用停用计数 / 顶部固定 / 速览与资料合并 / tab 与总览样式 / 配置悬浮保存 / 抽卡提示别提绘图 / 重置误删十几张立绘 / 调试搜索历史消失）。按「现象 → 根因 → 修复」分四条记，尤其第 ② 条是数据事故，别只当 UI 小改。

- **① 生成头像报 `No module named 'prompt_gen'`；还要能选文生图/图生图、结果自己决定要不要替换、生成期间不能连点**：
  - **根因**：`avatars.py` 的 `build_avatar_prompt` 在 qwen / natural 两分支写的是顶层绝对导入 `import prompt_gen`（批量队列 `AvatarRunner._run` 的 `import webui_api` 同病）。AstrBot 以包形式装载插件时 `sys.path` 上只有 `data.plugins.<名>.prompt_gen`，没有顶层模块；danbooru 分支不 import，所以只有部分底模风格会炸，看起来像「偶尔报错」。自检脚本一律 `sys.path.insert(0, 插件目录)` 平铺导入，把这条链路掩盖了整整一个版本。另：`doAvatarGenerate` 把 `galAvatarBusy.value = false` 写进 `finally`，而 `pollJob` 只是注册回调、并不 `await` —— API 一返回就解锁，loading 一闪而过，连点能堆出一串并发头像任务。
  - **修复**：①三处绝对导入统一改成 `try: from . import X` + `except ImportError: import X`（包内相对优先，本地平铺调试仍能跑），与 `webui_api` / `batch_fill` 顶部口径一致；②新增**「AI 生成头像」弹窗**：默认图生图、默认用指定图源（出卡源 / 主参考，没有则第一张），可切文生图、可手选图源；③后端 `generate_avatar_for` 新增 `mode=i2i|t2i` / `ref` / `apply`，`apply=false` 时产物只落 `avatars/_pending_<id>_<ts>.png` **不写条目**，弹窗里先预览（当前 / 本次并排），由用户点「替换当前头像」（复用 `/pools/avatar_set`）或放弃，新增 `/avatar/discard` 只清 `_pending_*` 候选；强制文生图会把 img2img 条目临时切 `base`，否则 `generate_portrait` 按 `strategy_type` 会误走 `comfyui_img2img`；④busy 只在 `pollJob` 成功 / 失败回调里释放 + `settled` 防重，按钮同时 `:loading` + `:disabled`。批量头像队列仍 `apply=true`（没有预览环节）。

- **② 调试页点「重置」把今日角色的十几张立绘一次删光（数据事故）**：
  - **现象**：用户只想重置某个 QQ 的抽卡记录，结果该角色的立绘墙全空了，和 v0.19.5 那次「清空老婆立绘库」事故观感一样但入口完全不同。
  - **根因**：两层叠加。前端 `doQuickAction('clear_today')` 删完签会「顺手」再调 `debug/reset_char_day`（v0.19.6 为了绕开「重置后仍当日复用立绘」加的）；后端 `store.reset_char_day` 的删除条件是 `DELETE FROM portraits WHERE char_id=? AND date=?` —— **按日期批量删**。批量补图 / 手工补图会让同一角色当天攒下十几张立绘（`date` 全是今天），一次「重置」全命中。文件被 `_trash_files` 移进回收站（没硬删，可还原），但库行全没、界面看起来就是「没了」。
  - **修复**：①前端「重置」彻底解耦，只调 `debug/clear_draws`，**不碰任何立绘**；说明文案与成功提示同步改成「立绘库不受影响」，并给出「之前误删的图在回收站按时间戳还原」的找回路径；②`store.reset_char_day` 收敛成**按自增主键最多删一行**——优先删当日签 `draws.portrait_file` 指向的那张，取不到才退化为当日最后生成的一张，误调的破坏面钉死在一张图，服务「重试今日老婆立绘」本来的语义；③顺手修「高级」区清空立绘库漏传 `confirm: true`（后端必然拒绝，按钮一直无效）。守卫 `test_ui_v042` 用真 SQLite 造 5 张同日立绘验证只删 1 张、其余 4 张仍在。

- **③ 抽卡提示抖出绘图细节 / 调试页搜索历史消失**：
  - **根因**：`main.py` 的 `_I2I_LINES` 是给内部出图决策 `generate_i2i` 配的专属台词（「今日这一签要照着参考图画，稍等片刻～」等三句），`_summon_line` 按 decision 分支把它发到了群里；`_SUMMON_LINES` 里还有一句「画完马上发你～」。调试页的 `loadDebugHistory` 只在切到「操作审计」页签时调用，默认停在「状态与修签」时 `dbgRecent` 恒为空，且历史只有 8 个去重 uid 小标签、没有带时间的列表。
  - **修复**：删除 `_I2I_LINES` 与按 decision 分支，抽卡播报统一走纯抽卡口径（守卫用 AST 抠出常量逐句扫「画/绘/参考图/出图/生图」）；后端 `h_debug_history` 补 `queries`（新增 `store.debug_queries`，带时间与 uid），前端新增「查询历史」卡、进调试页 / 首屏 / 查完状态都会拉历史（`Vue.watch(menu)` + `loadAll().then` 兜底）。

- **④ 角色详情页与全站样式（其余 7 条）**：
  - **图生图默认图源**：新增 `ensureDefaultGenSource()`，优先级 出卡源（`galDrawRefAbs`/`galDrawRef`）→ 主参考（`galMainRef`）→ `genSources` 第一张；在切模式 / 数据到位 / 开生成面板 / 提交四个入口兜底，用户主动清空后不会被立刻强行补回。
  - **图库页签**：角色详情新增「图库」，一屏汇总头像 / 参考图 / 立绘（含停用置灰与封面标记），只读总览，管理操作仍留在各自页签避免两处抢状态。
  - **立绘计数口径**：新增 `galActiveCount`，详情页头部 / 页签 / 速览 / 配额行全部改用启用中的数量，停用的单独标注「不占配额」；总览 `/overview` 的 `portraits` 也改成只数 `active=1`，并补 `chars_with_portrait` / `portraits_disabled` 供进度条使用。
  - **速览并入资料**：删掉独立的「概览」页签，速览卡 + 头像 + 角色资料 + 印象语合并为「资料」页，默认页签改为 `profile`，旧的「去概览生成」文案改成「立绘」。
  - **顶部固定**：滚动容器仍是 `.page-scroll`，新增 `.sticky-head`（角色详情头部+页签、调试页签、配置工具条+锚点，负 margin 撑满 + 不透明背景 + 底部阴影）与 `.sticky-tools`（角色库 / 作品库 / 试画台 / 抽签记录 / 数据统计 / 用户查询的工具行，只钉住不改 display）。
  - **tab 与配色**：胶囊药丸（`border-radius: 999px`）换成顶部圆角分段 + 渐变下划线指示条，引入 `--wf-brand` / `--wf-brand-2`（粉→紫）/ `--wf-bg` / `--wf-surface` CSS 变量，暗色由 `html.is-dark` 切换。总览加渐变横幅、四张带图标与进度条的指标卡、配额/立绘/验证/出卡源四项完成度、卡片式快捷入口。
  - **配置页**：分区加锚点跳转（`.cfg-sec` + `scroll-margin-top`）+ 左侧渐变色条；保存按钮移到右下角**悬浮固定条**（`position: fixed`），带 `configDirty` 未保存提示与「放弃修改」，改哪一项都不用滚回页首。
  - 守卫：新增 `tests/test_ui_v042.py`（AST 抠抽卡常量、包内导入桩测、头像生成链路真跑桩测、reset 真 SQL、CRLF 行尾、11 条改动的静态断言），`test_webui_contract` 的 BINDINGS / ROUTES / STORE_METHODS 同步补齐。26 个脚本式自检全过（`uv run --no-project --python 3.12 --with aiohttp --with pillow`）。

## v0.41.0 (2026-11-14)

- **新功能：完整场景主题包（scene_，整套构图手动选用）**（用户参考图「女仆踩凳穿高跟鞋 + 白蕾丝过膝袜 + 吊袜带」这类组合，维度池各自随机永远摇不出来）：
  - **现象 / 需求**：内容主题只「收窄」维度子集，穿搭 / 姿势 / 取景仍按种子各摇各的；想要一张设计好的整套构图（固定穿搭 + 鞋袜 + 姿势 + 取景，只留背景 / 画风 / 表情小幅变化）时，只能一条条手动锁定维度。
  - **实现**：`prompt_gen.THEMES` 新增 10 个 `scene_` 主题（女仆换鞋 / 雨天窗边 / 夏日海边 / 咖啡馆午后 / 深夜便利店 / 夏日祭典 / 放学后天台 / 冬日街头 / 周末宅家 / 演唱会舞台），主题级 `fixed_dims` 由 `pick_variations` 末段整体覆盖；中文短语进图生图编辑指令、英文 tag 进文生图串，三条 builder 零改动接入。`/themes` 自动带出，工坊三处主题下拉与提示词预览直接可用。
  - **边界**：整套构图复制到每个角色身上会千篇一律，故 `prompt_gen.content_theme_ids` 与 `batch_fill.content_theme_ids` 都排除 `scene_`（同 `tpl_` 待遇）——抽卡主链路 theme 恒空天然无涉、面板「随机」与批量补图轮换都摇不中，只在工坊显式选择时生效。LLM 通道一并短路（`is_fixed`），避免白蕾丝过膝袜这类池外细节被改写丢约束；用户在穿搭框手填服装时 outfit 让位、鞋袜跟随新穿搭派生，不硬套场景原配。
  - 守卫：`test_prompt_gen` 新增场景段（固定维度齐全 / 背景画风表情子集非空 / 跨种子恒定 / 文生图与图生图两条链路落词 / 三视图源处理 / 用户穿搭让位），`test_batch_fill` 轮换池断言加 `scene_` 排除。
- **修复：主题下拉分组表头不生效 + 补齐配额预览漏掉整个「画风」组**（本轮发现的两个问题）：
  - **现象**：① 页面 vendored 的 naive-ui 不支持 `type:"group"` 表头，选项被拍平显示、没有分组标题；② `fillThemePool` 只遍历 `themeOpts` 顶层，组项本身没有 `value`、而「画风」整组都在 `group.children` 里 —— 补齐配额弹窗的「换一个 / 整体重随机」里全部 `art_*` 主题消失，与后端 `content_theme_ids`（`art_*` 本就在轮换池里）口径不一致；前端池子还会把 `scene_` 场景包混进补图序列。
  - **根因**：下拉按 `type:"group"` 组织三类特殊主题，`fillThemePool` / `rerollFillRow` / `rerollFillAll` 这些消费方却一直按平铺数组遍历；`scene_` 排除规则只加在后端，前端没跟上。
  - **修复**：① `themeOpts` 改回平铺（顺序仍是 完整场景 → 普通 → 模板 → 画风），分类靠 label 自带的「完整场景 ·」「画风 ·」前缀区分，`filterable` 不受影响；② `fillThemePool` 先把 group 项拍平再筛，排除 `random` / `tpl_` / `scene_`，即使分组结构以后回来也不复发；③ 新增 `tests/test_theme_options.py`：抽出页面内联 JS 交给 node 真跑，比对后端 `THEMES` 全量覆盖、轮换池与 `content_theme_ids` 同口径、画风组一个不少、喂回分组结构仍不漏。
  - 验证：25 个脚本式自检全过（含 `test_inline_js` / `test_template_compile` / `test_html_integrity` / `test_webui_contract`；`uv run --no-project --python 3.12 --with aiohttp --with pillow`）。

## v0.40.0 (2026-11-14)

- **修复：人设固装开关保存后重开即丢**（用户报「人设固定无法保存」）：
  - **根因**：v0.25.0 起读路径走 SQLite 新表，`characters` 表是**固定列**——`keep_headwear / keep_outerwear / keep_footwear` 三个固装开关、`profile`、`avatar`、`added_at` 都不在列清单里。「编辑保存 → 写卷 JSON（真源没丢）→ sync_pack_file 同步入库 → 读回」时非列字段被整批丢掉。固装是 v0.35.0 加的、刚好踩在这条潜伏链上；profile / avatar / added_at（v0.31.0）同样潜伏。
  - **修复**：characters 表加 `extra_json` 兜底列（ALTER 就地迁移，老库无损）——同步时把非固定列字段整体存 JSON，`load_packs` 读回时 overlay 回条目，与卷 JSON 同构；启动幂等迁移会自动重同步所有卷，**已丢的字段从 JSON 真源自动回填，无需手动操作**。守卫：新增 `test_store_extra.py`（真 SQLite 往返：固装三开关 / profile / avatar / added_at 全链路存活 + 编辑后再读回 + normalize 输出带扩展字段）。
- **修复：base 直出 tags 里的背景设定杂质（S-rank / E.T.D）**（用户报「S-rank 这种东西没必要存在，都是人物背景故事的设定，跟绘图没关系」）：
  - **来源**：种子卷生成的 tags_en 混进了角色稀有度（S-rank ×64 / A-rank ×34）与组织设定（异环 E.T.D ×2）——底模不认识这些词，轻则无效重则召唤奇怪概念，且每张图都带着。
  - **修复**：①种子源一次性清洗（98 条）；②`pool.strip_lore_tags`（整段精确匹配、大小写不敏感、幂等、保序）+ `install_seed_pool` 安装/合并前对**整卷做 tags 卫生**——历史装机卷里已嵌入的杂质在下次启动时自动清理（幂等，不动用户其他编辑）；③守卫：`test_pool` +6（剥离用例 / 幂等 / 外观词不受影响 / **种子源零杂质**）。
- **修复：画师模式两个问题**（用户报「画师出词生成的立绘，主题用的是另一套出图方案的；选了参考图提示词却是文生图的，角色都变了」）：
  - **img2img 条目整体切换编辑指令口径**：旧版只在文生图格式后追加一句「以参考图为基准」——LLM 照旧写独立场景描述，编辑模型拿不到人物锚定 → 参考图角色被自由重绘。现在 `artist_system_prompt(img2img=True)` 整体切换为**编辑指令口径**（`_SYSTEM_ARTIST_I2I`，与 build_local_instruction 成熟纪律对齐）：第一句「以参考图中的人物为基准重绘」、服装完全替换原款式、光照单独成句、句尾面部/发型/辨识度锚定 + 唯一姿势 + 单人单头、300 字纪律。创意部分仍归画师（瞬间/服装/光线/色调全权设计）。此口径与底模风格无关（图生图工作流吃指令不吃成品描述）。
  - **主题随档诚实化**：画师直出的提示词不随档预设主题——前端新增 `galArtistMade / tryArtistMade` 旗标（画师出词置位、重新走池子预览清除），出图 payload 的 theme 置空；立绘详情弹窗空主题文案改为「未套预设主题（画师直出 / 手动提示词 / 抽卡链不套主题）」。此前画师出词后点生成，详情里挂的是主题选择器里残留的池子主题（用户看到的「另一套出图方案的主题」）。
  - 守卫：`test_prompt_gen` 画师段重写（img2img 编辑口径三断言 + 桩测 system 验证 +1）。

## v0.39.2 (2026-11-14)

- **体验：列表页补加载效果**（用户「一些列表页也要加上加载效果」——盘点后补齐七处此前加载期整块空白或显示假空态的列表）：
  - **角色库**：卡片网格加载期显示「正在载入角色库…」+ 8 格卡片骨架（复用立绘墙的 `.gal-loading` / `.gal-skel` 既有样式），列表视图 n-data-table 补 `:loading`；
  - **作品库**：网格加载期「正在载入作品库…」+ 6 格骨架；
  - **抽签记录**：表格加载期「正在载入抽签记录…」（此前表格区空白）；
  - **用户查询**：卡片加载期「正在载入用户…」；
  - **分群绑定**：修假空态——此前载入期会显示「还没有分群绑定：点添加新建一行」（误导性空文案），加载期改显示载入占位；
  - **总览 · 最近抽签**：修假空态——首屏载入期会显示「还没有抽签记录」，新增 `ovLoading` 旗标，载入期显示占位；
  - **调试 · 操作审计**：新增 `dbgAuditLoading` 旗标（此前切页签载入期空白）；
  - **数据统计**：载入期顶部显示「正在载入统计数据…」（此前卡片全 0、图表空轴）。
  - 实现口径：全部复用立绘墙既有的 `.gal-loading`（虚线框 + 转圈 + 文案）与 `.gal-skel`（渐变扫光骨架）样式，无新增依赖；空态文案一律加 `!loading` 守卫，杜绝「载入中显示没有数据」的假空态。
  - 冒烟实证（桩桥延迟 1.5s）：总览/角色库载入期占位与骨架可见，数据到达后自动消失、网格正常渲染，控制台零报错。契约测试 BINDINGS +4（ovLoading / dbgAuditLoading / batchArtist / galFillArtist）。

## v0.39.1 (2026-11-14)

- **新功能：批量补图支持画师模式（按次勾选）**（用户问「批量补图我可以选画师模式吗」——v0.39.0 刻意没接批量，现在按用户口径补上）：
  - **入口**：「批量补图」弹窗与「补齐配额」弹窗的开始按钮旁各加一个 **「🎨 画师出词」** 复选框——按次勾选，本次批量生效，不占全局配置；运行中不可改。
  - **题材序列不浪费**：勾选画师后，theme_plan 的主题轮换降级为**「题材灵感」**喂给画师（`build_artist_prompt(theme_id=…)`，「只作灵感参考，画面由你自由发挥」）——相邻不重复的轮换机制保住批量内的多样性，随档记录照常（立绘详情仍显示本张的灵感主题）。
  - **失败语义**：单张画师出词失败（LLM 超时 / 未配置 / 空返回）**该张回落池子链路并留 warning 日志，批量不中断**；与抽卡画师模式同款回落纪律。
  - 实现：`BatchRunner.start(artist=)` 按次旗标 + `_run` 画师/回落双路；`/batch/start` 与 `/batch/char_start` 透传 `artist`；画师 img2img 条目自动走编辑指令口径（与工坊一致）。
  - 守卫：`test_batch_fill` 新增 5 项（画师批次完成 / 题材灵感传入 / 画师产出落档 / 单张失败回落池子 / 不勾选时完全不调画师）。
  - **行尾事故复发与即时修复**：本轮误用 `sed -i` 插行把 index.html 全文 CRLF 翻成 LF（v0.34.1 同款事故），当即二进制方式整文件转回 CRLF，`git diff` 复核仅剩 16 行真实改动。教训升级：**该文件禁用 `sed -i`，插行只用 Edit 工具或二进制写**。

## v0.39.0 (2026-11-14)

- **新功能：抽卡画师模式——抽卡「现画」也可由 LLM 画师出词**（用户拿着配置页「萌绘生图」区块问：加了画师出图功能，这里是不是也要加上、怎么操作比较好）：
  - **设计判断：「出图方式」（mix/pool/img2img）与画师模式是正交的两件事**——前者管「图从哪来」（库存取图 vs 现画），后者管「现画时提示词谁写」（池子 vs LLM 画师）。不往「出图方式」下拉里塞第四个选项，避免语义混乱。
  - **新配置键 `artist_draw_enabled`（抽卡画师模式，默认关）**：开启后，抽卡**现画**分支的提示词改由 `build_artist_prompt` 整体创作（不经预设维度池）；LLM 任何失败（未配置模型 / 超时 / 空返回）**自动回落池子链路并留 warning 日志，抽卡永不因画师中断**。库存命中时直接复用立绘、根本不产提示词——画师不会触发也不消耗 LLM；库存满后 mix/pool 全走库存，画师自然停火，算力与开销都有界。
  - **批量补图不接**：它的主题序列（theme_plan 伪随机轮换 + 随档）是有意设计的机制，画师模式会绕开它；批量继续走池子。工坊「🎨 画师出词」按钮不受此开关影响（显式点击即用）。
  - **可见性**：总览页「出图方式」标签在开启时追加「🎨 现画走画师出词」；配置页「萌绘生图」分区新增开关（schema 驱动自动渲染，含使用边界说明）。
  - 管道：`_conf_schema.json` +1 键；配置页 CONFIG_SECTIONS 同步；overview 响应 +`artist_draw_enabled`；main.py 现画分支接入（失败回落）。

## v0.38.1 (2026-11-14)

- **修复：提示词跨维度环境矛盾——「雨天」配「闭眼享受阳光」**（用户实测图生图指令：背景改为雨天窗边 + 表情改为闭眼享受阳光，同一句话里又是雨天又有阳光）：
  - **根因**：表情「闭眼享受阳光」把「阳光」硬编码进了措辞——背景维度摇到雨天 / 夜晚 / 烛光暗室等场景时就直接撞车；居家主题的背景关键词里正好有「雨」，命中概率不低。维度各自独立随机，跨维度的环境语义从来没人管。
  - **修复①（根治）**：表情改为天气中性的「**闭眼享受微风**」（en 不含天气词，本来就没问题；「闭眼享受」前缀不变，泳装 / 居家 / 暗黑主题的 expression_kw 照常命中）。全表情池新增**天气中性守卫**——zh 不得含 阳光 / 烈日 / 星空 / 雨天 / 下雨 / 雪（后续加表情不会再埋雷）。
  - **修复②（同类隐患）**：姿势「逆光里抬手挡在眼前眺望远方」把「逆光」硬编码进措辞——烛光暗室配「逆光眺望」同样矛盾。改为「抬手搭在额前眺望远方」，光线交给背景维度表达；姿势池新增「不硬编码光线时刻」守卫。
  - **修复③（LLM 兜底）**：图生图 `_SYSTEM_PROMPT` 新增**环境一致性**规则——子句间出现天气 / 时刻矛盾时，以背景场景为基准**调和措辞**（例：雨天把「享受阳光」调和成「听雨」的意境），不要原样拼出矛盾；qwen / natural 文生图 system 同步补「天气、时刻与人物状态必须一致」。
  - 守卫：`test_prompt_gen` +5（表情池天气中性 / 姿势池无光线时刻硬编码 / 居家主题 300 种子表情无「阳光」/ 两处 system 环境一致条款）。

## v0.38.0 (2026-11-14)

- **新功能：AI 画师模式——不经预设维度池，LLM 以 pixiv 画师身份整体创作提示词**（用户口径：预设维度池出来的图「一点感觉都没有、很粗制滥造」，希望不用预设、让 LLM 自己出像 pixiv 大佬画师写的那种提示词）：
  - **入口**：工坊两处出词面板（立绘库「生成立绘」弹窗、试画台第 2 步）在「重新生成 / 换一版」旁新增 **「🎨 画师出词」** 按钮。产出直接落回提示词框（来源标注「AI 画师 · 不经预设维度池」），后续走既有的「确认后 prompt 直通」链路出图——**绘图链路零改动**，出词前可自由改文本。
  - **画师守则**（system prompt，从参考好图拆解的内化）：光是画面的主角（先定光源方向/时间/色温，拒绝白底站桩均匀打光）、画面要有「瞬间」（动作+道具+情绪的抓拍感，不是摆拍）、服装有时装配感（层叠/材质对比/点睛单品，细节写到能照着画）、背景要么讲角色的故事要么是图形化构成、明确的色调倾向与主次关系、每次创作换思路。红线：单人物单头部、不加 tags 之外的非人类部件、无水印文字拼接、无质量词堆砌。
  - **格式跟工作流走**：按条目/本次工作流探测底模风格（danbooru → 1girl, solo 开头的 tags 行；qwen → 中文长描述 8~14 句、光照单独成句；natural → 英文 caption 60~120 词）；条目是 img2img 时追加「作为图生图编辑指令使用、以参考图为基准重绘、保持面部发型可辨认」口径。角色名 / 特征 tags / 固有特征 / 用户指定穿搭 / 题材灵感（可空）/ 用户附加要求 / 创作编号（拉开每次构思差异）都喂给画师。
  - **新端点 `POST /prompt/artist`**：未配置对话模型 / 超时 / 空返回时返回可读错误（「AI 画师模式需要先在插件配置里选好对话模型」）。限额 900 字；复用现有 `prompt_llm_provider` / `prompt_llm_timeout` 配置，无新增配置键。
  - 说明：抽卡主链路与批量补图**仍走维度池**（决定论、不依赖 LLM、零成本）；画师模式是工坊里的显式创作入口。画师产出不受「人设固装」约束（固装拦的是池子随机，画师全权构思——角色固有特征仍由红线与喂入信息锚定）。
- **泳装池二次整治**（用户实测「基本千篇一律的连体泳装，市面上那么多好看的泳装」）：
  - 连体系整体降权（5/4/4 → 3/3/2），补设计款：蕾丝比基尼（镂空罩纱）、复古高腰比基尼、单肩不对称比基尼、流苏比基尼、豹纹比基尼、露背交叉细带设计款连体。泳装主题 300 种子实测：连体系 45% → **19%**，设计款合计过半。
- **图生图换装失效的针对性修复**（用户测试泳装的伴随发现：图生图换装经常换不动）：
  - 根因：编辑模型默认「保留原服装」，「把角色的服装换成 X」这种正向描述经常只改个别元素、款式还是原来那套。三处点名**「完全替换」**：`build_local_instruction` 尾部锚定（「服装以「X」为准，完全替换参考图中的原有服装，原服装的款式与轮廓不要残留」）、`build_meta_prompt` 服装锚定行、`_SYSTEM_PROMPT` 通用规则；无参考图（mode=none）时措辞改为纯着装声明（「无参考图指令不提参考图」守卫拦住过第一版措辞）。
  - 守卫：`test_prompt_gen` 新增 10 项（泳装连体占比 < 30% / 设计款在池 / 本地指令与元提示词的换装锚点 / system 规则 / 画师 system 三格式与 img2img 口径 / 画师桩测产出与喂入 / 未配置对话模型报可读错误）。

## v0.37.0 (2026-11-14)

- **穿搭池扩充 + 图生图链路同权受益**（用户两条反馈：①「你只补充了光，那些姿势和穿搭呢」②「图生图是主要的，我也要图生图受益」）：
  - **图生图假空闲的真凶找到了：编辑指令字数纪律**。实测本地兜底指令 295~324 字（约 7 个改动点），而 LLM 输出纪律只有 **130 字**——LLM 被迫砍掉一半子句，背景 / 光照 / 姿势在图生图里被整条丢掉，这就是「图生图画面单调」的直接推手（v0.31.1 三视图压缩同款问题的非模板版）。修复：
    - `_SYSTEM_PROMPT` 输出纪律 130 → **300 字**，并新增两条硬要求：**改动子句必须全部保留、一条都不能丢**（按人物 → 服装 → 场景 → 氛围排序，绝不合并省略——丢子句 = 那个维度这轮白改）；**背景子句括号里的光线描述必须一并写进指令**——编辑模型默认保留原图光线与色调，只换地点不换光，画面就会发闷。
    - `sanitize_llm_output` 图生图限额 150 → 340（匹配新纪律）。
    - `build_local_instruction` 背景子句升级：背景条目自带 `light` 光照句（v0.36.0 光线驱动组）时，写成「把背景改为 X，**整体光照与色调也随之改为** Y」——光照成为显式改动目标，不再指望模型自己领会。
  - **穿搭池 74 → 90 条，从「规矩成衣」到「层叠混搭、有细节有态度」**（对齐参考图的穿衣方式）：
    - 街头混搭 9 条：露脐短上衣+工装短裤（腿环）、oversize 连帽卫衣滑落单肩、Y2K 短上衣+低腰牛仔裤、皮夹克+百褶裙、衬衫下摆系结、针织开衫滑落露单肩、西装外套披肩、挂脖露脐+宽腿裤、吊带裙叠穿 T 恤；
    - 泳装混搭 2 条（比基尼上装+羽毛短裙+条纹臂套、泳装外罩防晒开衫——自动进泳装主题子集，「开衫」触发外套维度自洽沉默）；
    - 异域华丽 2 条（黑金短外套+挂脖露脐+多重腰带金饰、部族风舞衣银饰流苏——对应埃及猫神那类参考）；
    - 慵懒滑肩 1 条（oversize 毛衣滑落+格纹裙，进居家主题）、哥特束腰 1 条（腰封+薄纱层叠裙，进哥特主题）。
    - 配套：三张家族表（鞋袜 / 头饰 / 外套）新增**街头族**（厚底鞋/帆布鞋/马丁靴/罗马凉鞋；棒球帽/发带；脱掉为主），`_OUTER_SILENT_KWS` 补「夹克」（皮夹克穿搭不再派生「换上牛仔外套」这类自相矛盾）。新条目关键词只命中新条目，老条目派生零影响。
  - **姿势池 46 → 58 条（第二批）**：沙发舒展（双臂举过头顶）、原地转圈裙摆飞扬、高脚凳回头、跪床回眸、抱花轻嗅、贩卖机弯腰取饮料、草地枕臂躺、逆光抬手眺望、插兜倚栏、拎鞋赤脚沙滩、兜帽低头快走、栏杆探头。`_GAZE_AWAY_KWS` 补「looking down / looking into distance」（低头、眺望不再盯着镜头）。
  - 守卫：`test_prompt_gen` 新增 13 项（穿搭池规模 / 街头·异域·哥特条目在池 / 居家·泳装·哥特主题子集挂接 / 皮夹克自洽沉默 / 姿势第二批 / gaze 扩展 / 图生图 light 显式改动目标与原句式回归 / 300 字纪律与氛围要求在 system）；「danbooru tags 已剥离」等三断言改用确定性构造的摘帽+脱外套 picks（种子可能摇中自带开衫的新穿搭——外套维度自洽沉默、tags 保留 jacket 是正确行为，剥离机制用显式 picks 测）。
  - 收益范围修正：上一版说「收益集中在文生图」判断有误——新背景 / 姿势 / 穿搭一直都会进图生图的编辑指令子句，真正卡住图生图的是 130 字纪律逼 LLM 丢子句，本轮修复后**图生图与文生图同权受益**。

## v0.36.0 (2026-11-14)

- **画面表现力升级——产出不再「中规中矩」**（用户发来 8 张参考好图拆解启发：逆光吃西瓜、秋日银杏、女仆穿鞋瞬间、物件满屋的粉色房间、埃及猫神的网点海报背景……要求不必照搬、但让后续立绘往这个方向走）。拆解结论：好图与「同质化立绘」的差距不在画风，而在四条轴——**光是主角、生活瞬间、物件叙事、图形化构成**。落法刻意**不加新维度**（维度结构牵动主题子集 / 预览 / 固装 / 契约测试面），全部灌进现有池与组装逻辑：
  - **背景池 43 → 64 条，从「地点名单」升级为「光线与叙事」**：
    - 影棚纯色底降权（w 8/7/6 → 4/4/3）——「干净但空」是同质化推手之一；
    - 老条目补光线语言（樱花逆光花瓣、教室百叶光斑、黄昏长影子、海面波光）；
    - 新增**光线驱动**组 10 条（叶隙强逆光与浮尘光点、金色黄昏金边轮廓、晨光薄纱窗帘、秋日银杏斑驳树影、雨后霓虹倒影、雪后反光、天台逆光床单、夏夜烟火、萤火虫河堤、车窗流动光斑），每条带独立 `light` 光照句；新增**物件叙事**组 5 条（收藏房间、深夜便利店、台灯书桌角、烘焙厨房、飘窗读书角）、**图形化背景**组 4 条（半调网点+斜色块、放射集中线、渐变+漂浮符号、报纸拼贴）、**装饰拼贴**组 2 条（波点相框贴纸颜文字、拍立得叠贴——doujin 封面风低权重实验位）；
    - 300 种子实测 63 种不同背景（此前地点池轮来轮去就那几样）。
  - **姿势池 30 → 46 条，补「正在做某件事」的抓拍感**：吃西瓜、捧马克杯吹气、单脚踩凳穿鞋、趴地毯玩掌机、戴耳机闭眼听歌、抱快递箱小跑、咬吐司冲出门、转伞跳水洼、吹蒲公英、低角度仰拍腾空跳跃（镜头语言 `from below` 直接绑进条目，不新增维度）等 16 条；`_POSE_EXPR_LOCK` 补两组——进食/饮品配开心系表情、闭眼类动作配闭眼系（此前「闭眼听歌 + 星星眼」这类自相矛盾没人拦）。
  - **视线不再硬编码**：danbooru 底稿此前写死 `looking at viewer`——与回眸 / 闭眼 / 移开视线的姿势表情直接打架（「闭眼享受阳光」却盯着镜头），也是「每张都盯着镜头」的推手。改 `_gaze_tag(picks)` 派生：视线类姿势 / 表情在场时让位，默认仍看镜头（立绘惯例）。
  - **qwen 本地兜底的光照句不再每张同一句**：跟随背景条目自带的 `light` 光照句（「叶隙漏下的强逆光在轮廓上镶出金边……」），无 light 的条目回落通用光句。
  - **LLM 通道全面加厚**（「提示词写丰富点」的主杠杆）：qwen / natural 两套 system prompt 新增**氛围三件套**硬要求——光（方向 / 时间感 / 光斑粒子）、环境层次（前后景与空气感）、整体色调倾向，并明确「背景与光照不要写成空荡的纯色底」「视线服从动作」；sanitize 限额 qwen 400→650 字、natural 300→450 字（system 要求上去了，旧限额会把写好的氛围再掐掉）、natural 词数 20~60 → 40~90（上限 140）。img2img 编辑指令保持 130 字纪律不动——那是改图指令，不是氛围描述。
  - 守卫：`test_prompt_gen` 新增 14 项（四组新背景在池 / light 字段 / 300 种子背景多样性 / 生活瞬间与镜头语言条目 / 表情锁定关键词全可命中 / gaze 三态 / qwen 光照句跟随与回落），并把「Qwen 兜底光照单独成句」改为按种子对应条目的 light 断言（守卫意图不变）。
  - 说明：本轮收益集中在 **base / lora 文生图与 natural / qwen 提示词通道**；img2img 图生图以参考图为构图基准，收益体现在背景 / 光照改写子句。真机试画验证画风与光照的实际出图效果后，再决定要不要继续加码（如独立色调维度、装饰框主题化）。

## v0.35.0 (2026-11-14)

- **新功能：人设固装——角色特色的帽子 / 外套 / 鞋袜不再被随机摘换**（用户反馈：有的角色帽子或其他东西是角色特色，摘掉就不符合人设了，要有配置项）：
  - **角色条目三个开关**：编辑抽屉（角色库 → 编辑）在 verified 下方新增「人设固装」区块——**头饰固定 / 外套固定 / 鞋袜固定**三个开关（`keep_headwear` / `keep_outerwear` / `keep_footwear`，默认关 = 现状不变）。README 字段表已补。
  - **语义是「整维沉默」而不是「过滤候选」**：勾选后该派生维度对这位角色整轮置空——种子随机**永远不产出**「摘掉帽子 / 脱掉外套 / 换鞋袜」类指令，外观 tags 也不剥离（v0.33.0/v0.34.1 的剥离逻辑只认 picks 的 strip 标记，维度置空即不剥）。之所以不是把「摘掉帽子」从候选里去掉：女巫的尖顶帽被换成贝雷帽同样是破坏人设，只有整维不提及才保证「始终按角色原本设定画」。
  - **贯穿全部出图链路**：`build_generation_prompt`（文生图 / 图生图 / 异常回落三条路）、随档记录 `describe_variations`（抽卡主链路 main / 工坊单张 _run_job / 批量补图 batch_fill 三处调用同步传 keep，记录与提示词不错位）、预览镜像链 `h_prompt_preview`（维度 chip 与提示词同口径，固装维度不出现在预览里）。
  - **显式操作优先**：预览面板上的**锁定（📌）/ 重新启用**是管理员当面点的，仍可覆盖固装；固装拦的是「随机抽中」——穿搭重摇 / 锁定穿搭引发的派生重摇依然尊重固装。
  - 实现：`prompt_gen.keep_dims_of(entry)` + `_follow_item(keep=)`（与 v0.34.1 自洽沉默同一置空口径）；`pool.normalize_entry` 布尔归一（旧卷旧条目缺字段默认不保护，种子卷无需迁移）；`effective_entry` 深拷贝条目自动携带，试画台 override 不用单列。
  - 守卫：`test_prompt_gen` 新增 18 项（200 种子全沉默 / 同种子无固装对照恒产出摘帽 / tags 剥离对照 / 随档同口径 / 编辑指令无摘帽子句 / 显式启用与锁定可覆盖 / 重摇穿搭与锁定穿搭仍尊重固装）；`test_pool` 新增 3 项（布尔归一 / 旧条目默认 / 编辑保存覆盖）；`test_webui_contract` BINDINGS +1（queueTopBroken）。

- **修复：出图队列「假空闲」——顶栏「空闲」必须是查到的空闲**（用户反馈：详情页点补图，顶部队列一直显示空闲）：
  - **根因**：v0.34.2 后端桩测整链通过（queued → running → ok 全程正确进 `/queue/list` 快照），真机症状指向**运行中的插件后端还是旧模块**——文件更新了但 AstrBot 侧没有重载，旧模块没有 `/queue/list` 路由，前端每 3 秒的轮询一直 404、被 `catch` 静默吞掉，指示器便永远显示「空闲」；而顶栏版本号当时是**每次请求重读磁盘** `metadata.yaml`，文件已更新就显示 v0.34.2——版本号在撒谎，用户无从分辨。
  - **修复 ①（可见性）**：`/queue/list` 连续失败 3 次，顶栏指示器显示橙色「出图队列 · 不可用」、悬浮提示指向「重载插件 / 重启 AstrBot」，队列面板顶部同步 n-alert 说明原因；成功一次即恢复（真机冒烟实测两种状态互转）。轮询改走静默通道——此前共用 `apiPost`，它失败会弹 message 错误提示，3 秒一次等于打扰轰炸；且首次轮询发生在 setup 同步段，彼时桥还未就绪（bridge 为 null）。
  - **修复 ②（诚实版本号）**：`_version_of()` 改为**导入时读一次** `metadata.yaml` 并缓存（`_VERSION_AT_IMPORT`）——页面版本号如实反映「正在运行的代码」；旧模块如实显示旧版号，更新未重载一眼可辨。
  - 提示：这次更新装完后，请**重载插件或重启 AstrBot** 一次——顶栏版本应显示 v0.35.0，之后详情页补图时顶栏即正常显示「出图队列 · N」。

## v0.34.2 (2026-11-14)

- **新功能：全局出图队列——顶部指示器 + 可展开的队列面板**（用户需求：出图队列放到顶部全局可见，点击像消息面板那样看到简洁信息，批量补立绘、头像等也要加入）：
  - **顶部指示器**：工坊顶栏（全局所有页签可见）新增「出图队列 · 空闲 / · N」——空闲灰色、有任务时品牌粉加粗；点击展开队列面板。3 秒轮询一次 `/queue/list`。
  - **新端点 `POST /queue/list`**：合并三类出图来源——单张任务（jobs：试画 / 生成立绘 / 头像，含排队位次与耗时）、批量补图队列（BatchRunner 摘要 + 进度）、批量头像队列（AvatarRunner 摘要）。活跃（queued / running）排序在前，最近完成的任务带 8 条（含失败原因与耗时），随任务清理自然淡出。
  - **队列面板**：逐行「类型标签 + 角色 + 状态」——排队中（第 N 位）/ 生成中 / 完成 · 耗时 / 失败原因；批量任务显示整批进度（共 N 张，已完成 X，失败 Y）。批量补图运行中可从面板直接「停止批量补图」。
  - 建任务时补记 `created` 时间戳（完成排序用）。任务清理保护 queued（v0.34.0 已做）。
  - 说明：批量补图 / 批量头像各自内部串行（BatchRunner / AvatarRunner），与单张队列并行时可能出现跨队列的两并发出图（萌绘侧全局锁兜底）——本版只做统一**可视**，执行合并留待后续需要时再做。
  - 守卫：契约 ROUTES +1（`/queue/list`）、BINDINGS +3（queueTopCount / queuePanelOpen / queueRows）。桩桥冒烟实走：顶部指示器空闲态「出图队列 · 空闲」→ 连发两张变「出图队列 · 2」加粗 → 点击展开面板两行「生成立绘 | 测试娘 | 完成 · 耗时 41.0s」→ 完成后队列清空。

## v0.34.1 (2026-11-14)

- **重做头饰/外套处理（用户反馈 v0.33.0 的合并「帽子外套」做得敷衍，实际情况不是这样）**——合并单维度有三处硬伤：
  - **一刀切摘掉 95%**：冬装配大衣时应穿外套、女巫的尖顶帽是穿搭的一部分——一律摘掉不合常理；
  - **帽子与外套绑死**：「摘掉帽子，脱掉外套」一条子句，无法表达「保留帽子只换外套」「外套换防晒开衫、帽子戴草帽」这类独立变化；
  - **自相矛盾**：穿搭条目本身就是外套的（冬季呢子校服大衣与围巾、运动外套与短裤）会配上「脱掉外套」，穿搭自带帽子的（女巫斗篷与尖顶帽）会配上「摘掉帽子」。
  - **重做**：拆成 **头饰（headwear）与外套（outerwear）两个独立维度**，各自按穿搭家族派生、与鞋袜共用 `_FOLLOW_DIMS` 统一结构（含联动：重摇/锁定/移除穿搭时跟随重派生、自身可独立重摇/锁定/移除/启用）：
    - **头饰**：摘掉为主（60%~73% 按家族），戴帽候选按家族给足——JK→贝雷帽/发带、夏日连衣裙与泳装→草帽/宽檐遮阳帽、冬装→毛线帽/贝雷帽、运动→棒球帽/发带、偶像→贝雷帽；
    - **外套**：脱掉为主（73%~80%），候选按季节给——泳装→防晒开衫、连衣裙→针织开衫/牛仔外套、哥特→斗篷；
    - **自洽沉默**：穿搭 zh 本身含「帽」→ 头饰沉默；含「外套/大衣/斗篷/披风/开衫/披肩」→ 外套沉默（女巫斗篷与尖顶帽 → 两维都沉默，交给穿搭条目定义）；
    - **剥离 tags 分离**：头饰剥 hat/cap/beret/hood/helmet/veil/headband，外套剥 jacket/coat/cape/cloak/robe/cardigan/poncho/blazer/hoodie——互不越界（剥帽不碰 jacket、剥衣不碰 cap）。
  - **自洽修正**：校园主题含「运动外套」穿搭 → 棒球帽是正确搭配（外套归运动族），不再按主题名一刀切。
  - 守卫：`test_prompt_gen` 重写该段 15 项——两维齐全、家族关键词全覆盖、全部主题+模板各 60 种子家族不变式零违例、自洽沉默（女巫/大衣）、JK 家族锁定戴帽占比 20%~50%、泳装防晒开衫 5%~30%、模板置空、编辑指令独立子句、剥离互不越界、联动；维度数升为十一。

## v0.34.0 (2026-11-14)

- **新功能：工坊出图串行队列——提交即入队，不用等上一张画完**（用户反馈：点击生成立绘之后应该能继续选主题继续生成、其他角色也可以，而不是每次都等上一张出来才能进行下一张的提示词生成和绘制）：
  - **根因**：前端 `refillRunning` 单旗标把详情页出图完全阻塞（生成中不能再提交）；后端 jobs/start 直接 `create_task` 并发跑——多个任务同时打到萌绘（靠萌绘内部锁排队），**排队等待期间 draw_timeout 照跑**，前面排得久后面的任务会被误判超时。
  - **后端 `_DrawSerialQueue`**：提交即入队返回（任务 `status="queued"` + `queue_pos`），单个 worker 串行执行——**任务真正开跑时才置 running**，排队等待不吃 `draw_timeout`；worker 把任务按入队顺序依次跑完。生成立绘（try/refill）与头像生成共用同一条队列；任务清理保护 queued 状态不被剪掉；`/jobs/status` 对 queued 任务返回 `queue_pos`。列表页批量补图（BatchRunner 自带串行）保持独立不受影响。
  - **前端**：详情页提交后不再阻塞——新任务进前端队列追踪器（`galQueue`），面板显示「生图队列：生成中 N 张，排队 M 张——可继续换主题 / 换角色提交下一张，自动依次出图」；每张完成 toast + 自动刷新立绘墙与速览；提示词在提交时即已生成（确认直通 / 预览现生成），**不进队列等待**。`refillRunning` 单旗标移除（提示词面板改用提交态 `galSubmitting`）。试画台 / 头像的轮询兼容 `queued` 状态（排队等待不吃超时，排队超 15 分钟才提示）。
  - 守卫：`test_refs_move` 新增串行队列 4 项（入队位次 / 串行按序执行 / 开跑即出队位次前移 / 开跑顺序）；契约 BINDINGS +2（galQueueTip / galSubmitting）。桩桥冒烟实走：连发两张不被阻塞、队列提示「排队 2 张」、串行完成后立绘墙与速览自动刷新、队列清空。
  - 注意：批量补图队列（BatchRunner）与单张队列并行时仍可能出现两张并发出图（萌绘侧有全局锁兜底），为既有行为，本版不改。

## v0.33.2 (2026-11-14)

- **生成耗时覆盖参考图与未绑定图片**（用户反馈：参考图和未绑定的图如果也是生成的，也要加上耗时）——v0.33.1 只覆盖了立绘墙，参考图墙 / 孤儿图缺位：
  - **记录**：`ref_meta` 表补列 `duration_ms`（老库就地迁移）+ `set_ref_meta` 增参。两条生成转入路径随档：**试画/生成后转入**（`jobs/to_ref`，取 job 的 duration_ms）、**立绘转入**（`_move_portrait_to_ref`，取立绘行的 duration_ms 一并带走）。手动上传的图没有 meta 行 = 不显示。
  - **回填**：启动迁移按 `ref_meta.seed` 匹配 draw_jobs 成功任务的耗时（同键多条取最小；只动 duration_ms = 0 的行，幂等；手动上传无 meta 行不参与）。历史已生成的参考图补齐。
  - **显示**：① 参考图墙卡片 meta 行（主参考/备选 · 出卡源 · **耗时 45.0s**）；② 参考图详情弹窗新增耗时标签；③ 「未绑定图片」折叠区卡片显示「生成转入 · 耗时 xx」——顺带解决孤儿图看不出是不是生成来的问题。
  - 守卫：`test_refs_move` 新增「转参考图带走生成耗时」；`test_profile_avatar` 新增 2 项 ref_meta 回填（seed 匹配 / 无匹配保持 0）。

## v0.33.1 (2026-11-14)

- **修「生成耗时看不到」（用户反馈：找不到之前说的生成耗时，要的是生成耗时不是时间戳）**——v0.30.0 的耗时功能本身在（详情弹窗「耗时 xx.xs」标签 + 统计页每日均值折线 + 抽签记录任务表耗时列），但有两处体验问题让它「等于没有」：
  - **历史立绘全是 0**：duration_ms 从 v0.30.0 起才随新生成记录，更新前的立绘全是 0 → 详情弹窗不显示标签。**回填**：draw_jobs（生成任务流水）一直记录每张的 duration_ms 且带 char_id + seed，启动迁移时按 `(char_id, seed)` 匹配给历史立绘补上（同键多条成功任务取最小值；失败任务不参与；参考图转入/恢复等非生成路径没有对应任务自然保持 0；幂等——已 >0 的行不再进入 WHERE）。种子不含 epoch，重置轮次后同键可能对应多次生成，取 MIN 为可接受的展示近似。
  - **藏得太深**：耗时只在详情弹窗里有，立绘墙上看不到。卡片 meta 行现在直接显示「· 耗时 45.0s」（有值才显示；完整数值仍在详情弹窗）。
  - 看的位置汇总：① 立绘墙卡片 meta 行（本版新增）；② 立绘详情弹窗（ⓘ 图标）；③ 数据统计页「每日平均生成耗时」折线 + 汇总表「平均生成耗时」；④ 抽签记录页任务表「耗时」列。
  - 守卫：`test_profile_avatar` 新增 3 项——回填匹配（同键多条成功任务取 MIN）、已有值不覆盖、失败任务/无匹配行不参与。

## v0.33.0 (2026-11-14)

- **新功能：帽子外套维度——合理去掉或更换，不再一成不变**（用户反馈：有的角色有帽子和外套，生图时应该合理去掉或更换、跟随主题，不能一直存在）。两层根因：
  - **文生图层**：角色 `tags_en` 里就带着 `hat` / `jacket` 等外观 tag，`build_t2i_prompt` 每次原样带上——底模按 tag 照画，泳装婚纱主题也顶着帽子、套着夹克；
  - **图生图层**：编辑指令只说「把角色的服装换成X」，从不提帽子外套——编辑模型默认保留配饰，换装后帽子照戴。
  - **修复（与 v0.32.0 鞋袜同构的「帽子外套」维度 `outer`）**：
    - **穿搭家族派生**：`outer_candidates(outfit_zh)` 按 11 个家族给候选，**摘掉为主**（400 种子实测占比 95.5%），偶尔戴该穿搭合适的帽子（JK→贝雷帽、冬装→毛线帽、泳装/夏日→草帽、运动→棒球帽）——「不要一成不变」；
    - **文生图剥离 tags**：本轮为「摘掉/更换」时，`strip_outer_tags` 用**词边界匹配**从角色 tags 里剥掉 hat / cap / beret / hood / hoodie / helmet / jacket / coat / cape / cloak / robe / cardigan / poncho / blazer（不误伤 wardrobe 复合词、不碰耳机/发饰/眼镜等角色固有物，twintails / fox ears 完整保留）；三套文生图本地拼装与两套 LLM 元提示词全部换用剥离后的 tags（否则元提示词里的 tags 与「摘掉帽子」维度指令自相矛盾）；
    - **图生图指令**：zh 条目本身是祈使短语（「摘掉帽子，脱掉外套」/「脱掉外套，戴上贝雷帽」）直接作为指令子句；
    - **联动**：穿搭空项（跟随角色原本 / tpl_ 模板底稿 `_TPL_PLAIN` 新增 outer）时该维度不提及 = 帽子外套照旧保留；重摇/锁定/移除穿搭时帽子外套跟随重派生；自身可独立 🎲 重摇 / 📌 锁定 / × 移除 / ＋ 启用。
  - 守卫：`test_prompt_gen` 新增 12 项——维度表/展示序、家族全覆盖、全部主题+模板各 60 种子「帽子外套 ∈ 实际穿搭家族」零违例、摘掉占比 >70%、偶尔戴帽（≥3 种状态）、模板置空、编辑指令条款、三处 tags 剥离（danbooru/qwen/元提示词）、空穿搭保留原样、词边界不误伤、重摇/锁定联动；「九个维度」升级为十维。

## v0.32.2 (2026-11-14)

- **修「补齐配额没有预览与重随机」**（用户反馈：应该弹窗列出所有准备画的图，可单张重随机）——v0.32.1 的补齐配额点击即静默开跑，把列表页批量补图最核心的「预览 → 确认 → 实跑」流程丢掉了。改为**预览制**：
  - **新端点 `POST /batch/char_preview`**（dry-run）：返回将补的张数与逐张主题序列（同一个 `theme_plan`：内容:画风 3:2、避开已用主题；`batch_require_ref` 校验同步前移到预览）。前端点「补齐配额」先弹预览弹窗，逐行列出「第 N 张 → 主题」。
  - **弹窗交互**：每行「换一个」（单张重随机——从可轮换主题池挑一个当前序列里没有的；池子用尽才放宽）；「全部重随机」（洗牌重排，池子不足配额时循环补齐并避开相邻重复）；「开始补图」把**确认后的序列原样下发**。
  - **预览 = 实出的实现**：`/batch/char_start` 接受可选 `themes` 显式序列（校验：合法可轮换主题 + 张数与配额差一致），新纯函数 `batch_fill.build_char_tasks` 直接按显式列表建任务、**不再后端复算**——列表页批量靠 nonce 派生盐保证预览=实出，详情页这里序列本身就由前端逐张确认，直接下发更直接。不带 themes 时回落 theme_plan 自动轮换（v0.32.1 行为）。
  - 顺带：单张换一个的「不重复」约束只在预览层维护，与 theme_plan 的「一轮内不重复」同口径；实跑队列与列表页批量的互斥、进度轮询、完成刷新不变。
  - 守卫：`test_batch_fill` 新增 `build_char_tasks` 形状/顺序/空序列 2 项；契约 ROUTES +1（`/batch/char_preview`）、BINDINGS +6。桩桥冒烟实走：弹窗列出 3 行主题、单张换一个后序列变化且不与其它行重复、开始补图载荷为确认后的序列（`{id, themes:[...]}` 唯一性成立）、队列完成后立绘墙与速览自动刷新。

## v0.32.1 (2026-11-14)

- **角色详情页两处调整**（用户需求）：
  - **生成立绘面板挪到「立绘」页签**——v0.31.0 把它放在概览页签，但生成与立绘墙分在两页，出图后要切页签看结果；现在面板与立绘墙同屏（页签顶部），概览只留速览卡。图生图提示文案同步改为「在下方生成源条点图」（原本的「墙上 ⊕」说法是 v0.15.0 交互改版前的遗留）。
  - **新增「补齐配额」**（立绘页签标题行，批量停用/启用旁）：专注当前角色的批量补图——缺几张补几张（至多 quota - have，满配额时提示无需补齐），主题序列与列表页批量补图**共用同一个 `theme_plan`**（内容:画风 3:2 交错、一轮内不重复、避开该角色已用主题），队列也**共用同一个 BatchRunner**（互斥运行：列表页批量在跑时按钮显示「批量队列运行中」并禁用；反之亦然）；`batch_require_ref` 开启时同样要求可用图生图源，报错给出替代路径。按钮自带进度（补图中 n/N）与「停止」，完成后自动刷新立绘墙与速览卡。新端点 `POST /batch/char_start`。
  - 守卫：契约测试 ROUTES +1、BINDINGS +4；桩桥冒烟实走——概览无生成面板/速览仍在、立绘页签含面板与补齐按钮、点击补齐 → `batch/char_start` → 轮询完成 → 立绘墙与速览自动刷新 → 按钮复位。

## v0.32.0 (2026-11-14)

- **新功能：鞋袜维度——鞋与裤袜跟随穿搭变动**（用户反馈：全身照的鞋子基本还是参考图的，裤袜同理，「该光腿就光腿，该什么丝袜就什么丝袜」）。根因是维度池里只有服装、从不提鞋袜：img2img 编辑指令只说「把角色的服装换成X」，图生图模型换衣服不换鞋；danbooru 文生图的 `tags_en` 里带着参考图的鞋袜 tag，穿搭 tag 压不过它。
  - **新维度 `footwear`（鞋袜）**：danbooru 的 legwear + footwear 两族逐项点名（kneehighs / thighhighs / pantyhose / bare legs / loafers / mary janes / geta…），共 26 个候选条目。
  - **穿搭家族派生**（核心机制）：`feet_candidates(outfit_zh)` 按 11 个「穿搭家族」关键词映射给候选——校园/JK（及膝袜·短袜·过膝绝对领域·光腿 × 乐福鞋）、泳装（光脚·凉鞋·光腿）、和风（足袋草履·木屐）、女仆（玛丽珍×短袜/裤袜）、哥特（过膝靴·长靴）、居家（光脚·毛绒拖鞋）、偶像（高筒靴·短靴）、职场（高跟鞋·裤袜×高跟鞋·短靴）、冬装（长靴·裤袜短靴）、婚纱礼服旗袍（高跟鞋·凉鞋·光腿·白裤袜）、运动（运动鞋×短袜/光腿）。`pick_variations` 先定穿搭再按家族**种子决定论内摇**——该光腿光腿、该什么丝袜就什么丝袜、鞋配穿搭。家族命中顺序有讲究：「运动系比基尼」必须先命中泳装族再轮到运动族（实测修正过一次）。
  - **联动规则**：穿搭为空项（跟随角色原本 / tpl_ 模板底稿 `_TPL_PLAIN` 新增 footwear）时鞋袜同样不提及；面板「🎲 重摇穿搭」后鞋袜跟新穿搭的家族重摇；**锁定穿搭**后鞋袜按锁定的穿搭重派生；**移除穿搭**时鞋袜一并置空（不与未提及的穿搭脱节）；鞋袜自身可独立 🎲 重摇（全池）/ 📌 锁定 / × 移除 / ＋ 启用（重新启用 = 按当前穿搭家族派生，不是全池乱摇）；自填穿搭（穿搭输入框）按关键词命中家族（「女仆装」→玛丽珍），命中不了回落泛用候选。
  - **提示词接入**：编辑指令新条款「把鞋袜改为X」；danbooru tags 与 natural caption 在服装 tag 后接鞋袜 tag；qwen 中文长描述的动作/服装句加入鞋袜。
  - 守卫：`test_prompt_gen` 新增 14 项——维度表/展示序、74 条穿搭家族全覆盖、全部主题+模板各 60 种子「鞋袜 ∈ 实际穿搭家族」零违例、400 种子 ≥12 种分布、泳装不再配乐福鞋、模板置空、重摇/锁定/移除联动、四个 builder 接入、override 命中；「八个维度齐全」升级为九维。

## v0.31.1 (2026-11-14)

- **修「三视图模板『有时候』得到 LLM 压缩版指令：丢并列设定稿强调与参考图对齐条款」**——用户实测三视图模板偶尔产出「把构图改为正面侧面背面同框的三视图，浅灰渐变摄影棚背景，标准站姿双臂下垂，温柔微笑，原样保留长黑发、兽耳及所有服装细节…」这类一句话指令。排查结论：
  - **提示词链路里唯一的非确定源是 LLM 通道**。模板主题的维度选取早已全部锁死（v0.29.3：tpl_ 模板 = 固定底稿，plain_dims + 各维子集单元素），本地拼装（`build_local_instruction` / `build_t2i_*_local` / tags）都是逐位确定的；但配了对话模型时 `build_generation_prompt` 走 LLM 通道——**LLM 每次改写措辞就是随机源**：130 字上限的压力下有时把「在同一张图内并列展示上述各个视角，输出角色设定稿」压缩没了、把「参考图对齐（以单图为基准补全其余视角 / 各视角与对应参考图一致）」整条丢掉——Qwen-Image-Edit 拿到这种指令就容易退化成单张立绘或各视角不一致；文生图 qwen 通道甚至会写出「把构图改为…」的编辑指令口吻（元提示词的维度清单被转写成指令句）。这与 v0.29.3 用户定的口径「模板是固定提示词，不能充满随机性」直接冲突——LLM 改写本身就是随机。
  - **修复**：`build_generation_prompt` 里 tpl_ 模板主题**跳过 LLM 通道**（图生图与文生图两条链都短路）：图生图走 `build_local_instruction`、文生图按底模风格走 `_t2i_local_of`——模板提示词从此逐位确定（同角色同模板同 seed 两次生成一字不差），关键约束（并列多视角、输出角色设定稿、参考图对齐、固有特征点名）永远完整。非模板主题照常走 LLM 润色（对照测试守住这条边界）。用户自填的「附加要求」「穿搭」在本地拼装里照常生效。
  - 守卫：`test_prompt_gen` 新增 5 项——带可用对话模型桩验证「模板 + LLM 开启 → 不调用对话模型、source=local」「两次调用逐位一致」「指令含并列设定稿 + 参考图对齐条款」「模板 + qwen 文生图走本地长描述」「非模板主题仍走 LLM（对照）」。

## v0.31.0 (2026-11-14)

- **新功能：角色详情页页签化 + 角色资料 / 评级 / 首次日期 / 头像**（用户需求 ②③）。此前详情页把生成面板、立绘墙、参考图墙、印象语一股脑堆一页，越长越难找；角色也只有名字/tags，没有任何百科位。按用户口径重排并允许自由发挥后的形态：
  - **页签化**：详情页拆成 **概览**（速览卡 + 生成立绘面板）/ **资料**（头像 + 评级 + 百科资料 + 印法语）/ **立绘** / **参考图** 四个页签（品牌粉 pill 页签，带张数计数；切角色回概览）。未绑定图片（孤儿）保持在「参考图」页签内独立折叠区——绑定与未绑定不再混看。
  - **速览卡**：入库日期（`entry.added_at`，v0.31.0 起新建条目才写，种子卷旧条目显示「—」）、首次/最近被抽日期、累计被抽次数（draws 流水）、立绘数 + 平均生成耗时（v0.30.0 的 duration_ms）。
  - **角色资料**：新增条目字段 `profile`（bio / birthday / height / cv / title / personality / traits / memo 八个白名单键）。手动填写保存走新端点 `/pools/profile_save`（与 quote_save 同思路**只改 profile/tier、绝不整条替换**）；「AI 获取资料（联网）」复用 v0.29.1 的 websearch 工具链 + `_character_query` 作品锚定查询，LLM 返回 JSON（`_extract_json_object` 平衡扫描）——建议**只填进表单，人工检查后保存才写库**，绝不自动覆盖。
  - **评级**：条目 `tier`（S/A/B/C/D）在资料页下拉可改，随「保存资料」写库；详情头部保留徽标展示。
  - **头像**：新顶层模块 `avatars.py`（includeList 与 main.py 热重载列表已同步）。三条来源：上传（任意尺寸自动裁成 512×512 方形，竖图偏上取保脸）、从立绘/参考图点选裁取、**工作流生成**——有显式生成源的角色走 comfyui_img2img + 固定「头像特写」编辑指令（身份锚定最强），否则按底模风格拼头像提示词走 comfyui_draw；产物统一裁方落 `avatars/<id>.png` 并写条目 `avatar`。单发生成走 jobs 轮询；**批量生成缺失头像**在角色库工具栏发起（`AvatarRunner` 串行队列 + 进度弹窗，可停止，只处理还没有头像的角色）。头像同步显示在详情头部。
  - **保护性改动**：`normalize_entry` 透传 profile/avatar/added_at；`merge_saved_entry` 把三者与 cover 同列为「编辑表单不托管」字段——改名保存不会把资料/头像引用冲掉（v0.9.10 同类事故预防）。AI 资料建议清洗白名单限长（500 字/字段）。
  - **守卫**：新增 `tests/test_profile_avatar.py` 22 项（normalize/merge 保护、profile 清洗、JSON 抠取容错、裁剪几何与偏上取脸、三种底模风格提示词、`char_summary`/逐日 `avg_ms` 真 SQL 口径）；`test_webui_contract` BINDINGS +25 名、ROUTES +9 条。**mock-bridge 桩桥冒烟**（工作区临时夹具，不入库）实走：概览/资料/立绘/参考图四页签渲染、AI 获取资料填表、保存资料 POST、AI 生成头像 job 链路（头像同步到头部与资料卡）、立绘详情弹窗耗时标签、角色库批量头像按钮——全过。冒烟中顺手修一处竞态：job 侧刚拿到的头像缩略不再被迟到的空 summary 冲掉（summary 明确 `avatar` 为空才清空显示）。

## v0.30.0 (2026-11-14)

- **新功能：每张立绘记录萌绘生成耗时，并进入统计**（用户需求 ①）。此前 `draw_jobs` 表只记「生成任务」的耗时（工坊统计页有总体平均），立绘行本身不记——详情弹窗看不到「这张画了多久」，统计也只有全期均值、看不出走势。
  - **记录**：`portraits` 表补列 `duration_ms`（老库 PRAGMA + ALTER 就地迁移，默认 0）。四条生成入库路径全部随档：抽卡主链路（`main.py`）、工坊试画/补图（`_run_job`）、工坊「入库」补归档（`h_job_archive`，取 job 上已记的 duration_ms）、批量补图（`batch_fill`）。参考图转立绘 / 回收站恢复等**非生成路径不传（0）**——0 = 「不是萌绘画的 / 未知」，展示层按 >0 过滤，绝不显示假数据。
  - **展示**：立绘详情弹窗新增「耗时 xx.xs / 1m05s」标签（`fmtDur` 助手，≥1 分钟换分秒格式）。
  - **统计**：`stats_range` 的 trend 逐日数据补 `avg_ms`（当日成功任务耗时均值，与页脚 totals 平均耗时同口径同源）；统计页新增「每日平均生成耗时」折线卡（秒刻度，按日峰值自适应；**没有成功项的日子不画点**——「当天没出图」不能画成 0s）。
  - 守卫：既有 22 个测试脚本全过（schema 迁移 / 契约 / 模板编译 / inline JS）。

## v0.29.10 (2026-11-14)

- **修「画风维度点『🎲 单独随机』永远黏土手办：重摇被困在单元素主题子集里」**——v0.29.9 修完「预览缺参考图」后用户继续实测：画风下拉点「单独随机一项」，值一动不动、永远是黏土手办，只有提示词措辞在变。继续追出两层问题：
  - **根因一（重摇困在主题子集）**：`apply_dim_state` 的 attempts 语义是「主题子集内重摇」（v0.14.0 设计）。但 v0.19.0 起每个内容主题都配 `artstyle_kw`，其中 `art_*` 纯画风主题（占内容主题约七成）的 artstyle 子集普遍只有 1~2 项，`art_clay` 更是**单元素子集**——子集内重摇点了等于没点，摇一万次都是「黏土手办质感」。而「就提示词变了」是 LLM 通道每次重写措辞，维度值其实分毫未动。同病维度：取景/体型/构图的重摇可能被摇成空项（chip 直接消失）。
  - **根因二（退池画风从主题后门复活）**：v0.26.4 按用户反馈「黏土手办有点丑」把「黏土手办质感」在画风池里权重归零（纯随机抽不到），但只清了批量轮换（`theme_plan` 走 `_ART_THEME_W`）；面板主题选「随机」时 `resolve_theme` 等权摇内容主题、**不看该权重**，照样能摇中 `art_clay` 主题。预览种子按「角色+日期+下一个 seq」恒定（🎲 不动 attempt、seq 未消耗）→ 同角色当天开多少次面板都摇中黏土 → 「从来不变」。
  - **修复**：
    - 🎲 单独随机改为**从该维度全池重摇**（非空项；w=0 项加权抽天然抽不中）——显式点骰子 = 用户明确要换一个，与下拉选项（`dim_pool_options` 全池）同一口径；主题子集只管种子初摇，初摇行为不变。重摇统一 `non_empty_only=True`，已展示的维度不会再被摇成空项消失。
    - `resolve_theme` 摇「随机」主题时排除 `art_theme_weight == 0` 的退池画风（现仅 art_clay）——要黏土请在主题下拉显式选「画风 · 黏土手办」。
    - 预览响应新增 `theme_resolved`（实摇主题 id + label），前端在主题选「随机」时显示「本轮摇出：X」——摇中什么不再黑箱，维度被主题约束时看得见原因。
  - 守卫：`test_prompt_gen` 新增 6 项——art_clay 子集单元素、子集初摇仍约束、attempts 40 次重摇全池不出现黏土且 ≥8 种、重摇后取景/构图/体型仍非空、random 实摇 300 种子不含 art_clay；`test_webui_contract` BINDINGS 补 `galThemeResolved`。

## v0.29.9 (2026-11-14)

- **修「图生图预览提示词是文生图口径：选了参考图却不提参考图；维度点『随机』画面不动」**——用户实测两案：① 明明在生成源墙上选了参考图，预览出来的提示词却是「一幅XX风格的单人立绘插画」这类文生图描述，只字不提参考图；② 画风维度下拉点「🎲 单独随机一项」，提示词文本在变、出的图却不动。追根因是同一个：
  - **根因（前端预览 override 缺生成源）**：`galPreviewOverride()` 只传 `strategy_type` / `img2img_workflow` / `denoise`，从不传 `ref` / `refs`——注释还停留在 v0.29.4 之前的口径（「ref 不参与提示词生成」）。而 v0.29.4 起提示词按 `template_ref_mode(entry)` 的 none / single / multi 三态分流：override 不带图生图源，`effective_entry` 建出的 img2img 条目就没有 `gen_refs` → 判 none → `build_generation_prompt` 按设计降级成文生图口径（danbooru tags / qwen 中文长描述）。v0.29.4 的条目写过「试画台预览自动跟随：/preview 传了 override.refs 时预览就是多图源版本」——**后端一直支持，是前端从来没传**。
  - **加重因素（过期预览不重算）**：`openPromptModal` 只在提示词文本为空时才自动预览——「先开过面板（没选图）→ 后选生成源 → 再开面板」，看到的还是无图口径的旧文本；在主面板换主题同理（外面那个主题下拉只置 `confirmed=false`，不重算）。
  - **为什么案②也是它**：确认过的提示词经 `jobs/start` 的 `prompt` 字段直通出图（manual），出图侧按 override 的 refs 正常走 `comfyui_img2img`——于是 Qwen-Image-Edit 拿到的是一段「描述成品」而非「改图指令」，模型只能照参考图复刻：维度重摇改的只是文本，画面纹丝不动。
  - **修复（前端）**：① `galPreviewOverride()` 与 `doDetailGenerate` 的出图 override 同源——`galRefsSel` 选了图就带 `ov.ref = 第一张`、`ov.refs = 全部`，没选图时不带（条目自带 ref 照常参与形态判定），预览口径 = 实际出图口径；② 新增预览指纹 `galPromptKey`（画法 + 生成源 + 主题），`genPromptPreview` 成功后记录，`openPromptModal` 发现指纹变了就重算——手改过文本、输入没变时不重算，手改内容不丢。
  - **后端可观测**：`build_generation_prompt` 的 img2img 缺源降级分支补一条 info 日志（此前静默，「为什么提示词像文生图」无据可查）。
  - 守卫：`test_html_integrity` 新增 2 项——预览 override 必须带 `ov.ref` / `ov.refs`（断言用赋值形态，与 `doDetailGenerate` 的字面量形态互不误判）、开面板时指纹不一致必须重算；`test_inline_js` / `test_template_compile` / `test_webui_contract` / `test_prompt_gen` 全过。

## v0.29.8 (2026-11-14)

- **修「非兽耳娘被画出兽耳尾巴：LLM 按系统提示词例词清单虚构特征」**——莉莉（鸣潮）的 `tags_en` 为 `lily (wuthering waves), wuthering waves, 1girl, solo, full body, long hair, S-rank`，不含任何固有特征关键词，`build_meta_prompt` 据此**不输出**「必须保留的固有特征」字段；但文生图的两套 LLM 系统提示词里无条件列举了例词：
  - `_SYSTEM_T2I_QWEN` 规则①原为「角色固有特征（尾巴、兽耳、角、翅膀、光环等，**若有**）逐项写进主体描述并强调清晰可见、不可省略」——LLM 无视「若有」限定，把例词清单当成了必写项，于是无特征角色的提示词里出现了「她拥有清晰可见且不可省略的兽耳与尾巴等固有特征」，出图凭空长出兽耳尾巴。
  - `_SYSTEM_T2I_NATURAL` 的身份锚定段同病：要求「单独点名 tail / animal ears / horns / wings / halo 等必须清晰可见、不可省略」，同样没说以什么为准。
  - 修复：两处系统提示词改为**严格锚定 meta 提示词的显式字段**——「必须保留的固有特征」字段有则逐项写明并强调不可省略；字段未给出时**严禁凭空添加尾巴、兽耳、角、翅膀、光环等任何非人类部件**，人物特征只以已给 tags 为准。`_SYSTEM_PROMPT`（图生图编辑指令）原本就是「若给定了…」的条件句式，不需改。
  - 该问题与 v0.29.5 的误报修复互补：v0.29.5 管「tags 里有 tail 字样但不是真尾巴」（识别层），本版管「tags 里根本没有特征却被系统提示词教唆虚构」（生成层）。两层都堵住后，固有特征链路只信 `tags_en` 的词边界命中结果。
  - 守卫：`test_prompt_gen.py` 197 项全过。

## v0.29.7 (2026-11-14)

- **修「提示词全变成标签串：风格探测没跟着所选工作流走」**——用户主力 Qwen Image 2.1，出图却满屏 danbooru tags。两层原因：
  - **探测看错了工作流（主因）**：出图时实际工作流的解析顺序是「条目 `strategy.workflow`（试画台/补一张下拉、条目级覆盖）> 全局 `draw_workflow`」，但 `build_generation_prompt` 里的风格探测只传了全局 `draw_workflow`——用户本次选的 Qwen 工作流根本没参与探测，按全局（没配/绑了别的底模）一路回落 danbooru。
    - 新增 `prompt_gen.effective_workflow(entry, cfg)`：与 `draw._base_kwargs` 同序解析「实际会用的工作流名」；生成链路（`build_generation_prompt`）与试画台预览（`/preview` 的 style 字段）都改按它探测。预览面板显示的风格从此 = 实际出图的风格。
  - **底模库没标注就砸回 tags**：工作流绑了基础库、也查到了 `model_file`，但萌绘底模库里该底模没建档/没填提示词风格时，旧逻辑一律回落 danbooru。
    - 现在退而**按模型文件名猜**：含 `qwen` → qwen（中文长描述），含 `moss` → natural，其余才 danbooru；日志会提示「要精确请在萌绘底模库里给该底模设提示词风格」。
  - **可观测**：每次探测留一条 info 日志（`工作流「X」→ 底模「Y」→ 风格`，或回落原因），「为什么变标签串」从此直接看萌绘/本插件日志即可。
  - 配套：风格探测对没有 `get_registered_star` 的环境（无 astrbot 测试桩）静默回落；`test_prompt_gen.py` 新增 8 项——`effective_workflow` 优先级、底模档案命中 / 未标注猜文件名 / 未建档猜文件名 / moss / 认不出 / 未绑基础库 / 萌绘未装。

## v0.29.6 (2026-11-14)

- **修「已停用的立绘出现在图生图生成源里」**——角色详情的「生成源」条（`genSources`）直接遍历原始立绘列表，没带 `active` 过滤；立绘墙有「停用默认隐藏」开关，生成源条没有，于是停用（软删除）的立绘混进候选、还能被点选喂进图生图工作流。
  - 生成源条只收 `active` 的立绘：停用图即使在「显示停用」模式下可见，也只供查看/恢复，不作为生成源候选。
  - **已选中的也要清**：新增 watcher——立绘/参考图列表刷新时，`galRefsSel` 里属于已停用或已移除图片的路径自动剔除（否则「先选中、后停用」的图留在选中数组里，生成时照喂，界面上却看不见）。
  - 后端 `h_portraits_list` 行为不变（仍返回全量 + `active` 字段，立绘墙的「显示停用」功能依赖它），过滤在前端生成源与选中态两处收口。
  - 守卫：模板编译 / inline JS / 页面契约 / HTML 完整性测试全过。

## v0.29.5 (2026-11-14)

- **修「固有特征误报：twintails 被当成尾巴」**——`identity_features` 原来用裸子串匹配 `tags_en`，`twintails` / `ponytail` 都包含 `tail`，于是「双马尾角色」的每条图生图编辑指令里都被塞进「角色固有的『尾巴』必须原样保留、清晰可见」——模型莫名其妙给双马尾角色画尾巴，还会稀释真正要保留的指令权重。
  - 改为**词边界正则**（`\b<feature>(?:es|s|e)?\b`）：整词命中并容忍 danbooru 常见复数形态（`fox tails` / `antennae` / `fangs`）；复合词内部（`twintails` / `ponytail`）因无词边界不再命中。实现上用显式交替 `(?:es|s|e)?` 而非 `(?:e?s)?`——后者在 `antennae` 上有诡异的回溯失配（实测 `re.search` 返回 None，同义的交替形式却能命中），不赌它。
  - 守卫：`test_prompt_gen.py` 新增 5 项——`twintails` / `ponytail` 不误报、`fox tails` 复数命中、`antennae` 命中触角、真尾巴角色照常命中。

## v0.29.4 (2026-11-14)

- **修「模板/编辑指令不分参考图形态」**——用户要求：无参考图、1 张参考图、多张参考图三种情况的模板提示词必须区分。此前所有 img2img 指令都用同一套话：不管几张图都写「参考图可能是单张立绘也可能是多视角拼接设定稿」，三/四视图模板的元提示词甚至自相矛盾（前面要求并列多视角、后面要求「收敛为单张立绘」）；无参考图时更是凭空谈论不存在的参考图。
  - 新增 `template_ref_mode(entry)`：判定本次参考图形态 `none / single / multi`，口径与 `draw.generate_portrait` 完全一致（只认 `strategy.gen_refs` 多图源 + 主参考 `ref`，去重后 ref 在前；不碰资料库 `refs` 参考图墙）。
  - `build_local_instruction` / `build_meta_prompt` 按形态分流：
    - **多视图模板 + 单图源**：以参考图的角色形象与服装为基准，补全未给出的视角（按角色设定合理推演，确保同一角色同一套服装）；
    - **多视图模板 + 多图源**：各视角的形象与服装与其对应的参考图保持一致，未覆盖的视角推演补全；
    - **多视图模板 + 无图**：直接按角色 tags 与设定生成并列设定稿（元提示词）；
    - **单图输出 + 多图源**：以正面全身那张为主，其余仅用于核对服装与配色细节；
    - **单图输出 + 单图源**：保留原「多视角拼接源收敛为单图」条款（防 Qwen 复刻拼接布局）；
    - **无参考图**：不提「根据参考图」，兜底指令改「直接生成该角色的单人竖版立绘」。
  - **img2img 缺源同步降级**：`build_generation_prompt` 里 img2img 却没有显式参考图时，与 `generate_portrait` 一样降级走文生图链路（此前会出现「指令说把构图改为三视图、实际按 tags 文生图」两边打架）。
  - 无参考图 + 三视图模板的正确姿势：走 base/lora 文生图，tag 串为 `1girl, solo, ..., character sheet, three views, front view, side view, back view, grey background, standing, ...`（构图/站姿/表情/灰底同样是固定项）。
  - 试画台预览自动跟随：`/preview` 传了 `override.refs` 多图源时，预览提示词就是「多图源」版本，与实际出图一致。
  - 守卫：`test_prompt_gen.py` 新增 12 项——三态判定、多视图模板 × {单图/多图} 源的指令与元提示词、单图模板 × 多图源、单图源收敛条款保留、无图不提参考图、缺源降级、t2i tag 串含 character sheet；默认样例 ENTRY 补 `strategy.ref`（历史用例的「单图源」口径不变）。

## v0.29.3 (2026-11-14)

- **修「模板出图充满随机性」**——用户口径：单图 / 三视图 / 四视图模板是**固定底稿**，提示词应该锁死，不需要随机、不吃维度池。实际四个 `tpl_` 模板主题只锁了构图 / 站姿 / 表情 / 背景四个维度，其余照旧随种子摇：
  - **服装全池随机**（40+ 款）+ 配色独立随机（13 色）——同一模板每次穿搭都不一样，这是最大的随机源（v0.7.4「模板恢复随机穿搭」的旧决策，与现在的口径冲突）；
  - **画风在子集里摇**（`artstyle_kw: ["赛璐璐", "厚涂"]` 能筛出好几种）；
  - **取景随机**（模板可能被摇成「半身构图 / 胸像特写」，和全身立绘底稿直接打架）；
  - **体型随机**（10% 概率被改成高挑成熟 / 萝莉等，设定稿不该动体型）。
  - 修复：四个 `tpl_` 主题统一加 `plain_dims: [outfit, artstyle, body, framing]`（机制 v0.7.2 就有，此前无主题使用）——提示词不提及这四维：**服装跟随角色原始设定、画风交底模默认、体型不动、取景不裁**。模板剩余四维（构图 / 站姿 / 表情 / 背景）的子集本来就各只有一项，天然锁定。
  - `tpl_standing` 的背景原先 `bg_kw: ["纯"]` 会在纯白 / 浅粉两间摇，改为锁 `["纯白色摄影棚"]`（经典棚拍白底）。
  - **换装 / 换画风不受影响**：预览面板「穿搭」框（`outfit_override`）与维度 chip / fixed 锁定都作用在 `plain_dims` 之后，显式指定照常生效；批量轮换池本来就排除 `tpl_`，不受影响。
  - 守卫：`test_prompt_gen.py` 模板段重写——四套模板「跨 200 种子逐位一致（无随机）」、plain 四维置空、构图/站姿/表情/灰底锁定、`outfit_override` 仍生效；「内容主题都约束画风」守卫排除 `tpl_`。
  - 注意：插件配置里若存过旧的「模板也随机穿搭」备注，以本条为准；v0.7.4 的随机穿搭决策自本版起作废。

## v0.29.2 (2026-11-14)

- **修「联网失败不吭声」**——用户拿着「AI 补写 5 句（联网）」生成的《异环》安魂曲印象语来对质：5 句全是把「安魂曲」当哥特歌姬的望文生义（弹安魂曲、唱到最后一刻、本小姐……），和真角色（嗜睡番茄萝莉、第三人称自称）完全不搭。这正是「联网失败却只给一行小字」的直接后果：v0.29.1 的提示埋在印象语卡的小 alert 里，用户根本注意不到，还以为真的联网了。
  - **失败原因带回前端**：`_web_search_text` 拆出 `_web_search_text_ex` 返回 `(摘要, 失败原因码)`（`no_manager` / `no_getter` / `no_tools` / `all_failed`），`_WS_FAIL_TEXT` 映射成人话；`/quote_gen`、`/quote_check` 返回 `web_reason` 字段。
  - **失败必须又响又明**：详情页「AI 补写 / 联网校对」、编辑抽屉「AI 补写印象语」三条链路，凡是要联网而没拿到资料的，一律 `message.warning` toast + 红色 alert 双提示，写清「没拿到网络资料：<原因>。本次只按角色名生成，可能与原作不符」；成功时则明示「已联网核对《作品》设定（摘要 N 字）」。
  - **进页面就自检**：新端点 `GET /websearch/status` 报告哪些 `web_search_*` 工具在、激活没、Key 配没配（读 AstrBot `provider_settings` 的 `websearch_*_key`，含 baidu 的 `websearch_baidu_app_builder_key` 特例）；详情页印象语卡加载时拉一次，卡顶常驻一行「联网检索可用：tavily / bocha（未配 Key）…」或「⚠️ 联网检索不可用：<原因>」——点按钮之前就知道联网是好是坏。
  - 测试：`test_quote.py` 新增 `_ex` 版原因码 4 项 + 降级带 `web_reason` 1 项，monkeypatch 目标同步改为 `_web_search_text_ex`；`test_webui_contract` 路由清单补 `/websearch/status`。

## v0.29.1 (2026-11-14)

- **修「印象语联网校对其实从来没联网成功」**——用户反馈「总是只按角色名生成，和作品里实际的角色设定对不上」，实查是两层问题叠加：
  - **根因一（致命，静默失效）：AstrBot 4.29 把 `FunctionToolManager.get_tool` 改名成了 `get_func`**（内置 `web_search_*` 也走这个入口）。v0.29.0 的 `_web_search_text` 只写了 `manager.get_tool(name)`，`AttributeError` 被 `except` 吞掉 → 每次都拿不到工具 → 检索恒为空串 → 「联网校对 / 联网补写」一直在**无声降级为纯模型瞎猜**，界面上只会看到「未取到网络检索结果」一句小字。照 AstrBot 4.29.4 源码（`astrbot/core/provider/func_tool_manager.py`）核实：`get_tool` 已不存在。
    - 修复：`_tool_getter()` 同时探测 `get_func` / `get_tool` 两个名字，AstrBot 以后再改名也不会静默降级；拿不到管理器 / 一个 websearch 工具都没有时打 warning/info 留痕（旧版一条日志都没有）。
    - 顺带：已激活的工具优先尝试，禁用的排后面兜底；工具抛异常或返回 `Error: ...` 文本视为失败继续试下一个。
  - **根因二（检索词没有锚定作品）**：旧查询是 `角色名 作品 角色 性格…`，二次元同名角色极多（樱 / 凛 / 零 / Saber…），搜出来的常常是别的作品那位，摘要反而把模型带偏。
    - 新增 `_character_query()`：**作品名打头并加书名号**（`《作品》角色名 角色设定 性格 名台词 口癖`），没填作品时退化为 `角色名 动漫 角色 …`。
    - 新增 `_character_brief()`：给模型的角色头显式写「作品：X；一切设定以这部作品为准」；条目没填作品名时明确告知「只能确认名字，无法确认是哪位」，让模型别编。
    - `_QUOTE_SYSTEM_PROMPT` / `_QUOTE_CHECK_SYSTEM` 加定位纪律：只写「给定作品里的这位角色」，同名不同作品的资料一律不用；检索摘要段明确「与模型记忆冲突时以摘要为准、剔除别的作品的同名角色」。
    - 没拿到网络资料时给模型 `_NO_SEARCH_HINT`：只写性格气质层面的通用印象，不编造剧情 / 关系 / 名台词。
  - **让降级可见**：`/quote_check` / `/quote_gen` 返回 `search_len`（检索摘要字数）；前端提示改为「已联网检索《作品》设定（摘要 N 字）后逐句校对」，没拿到网络资料时改成醒目 warning「AstrBot 未启用 web_search_* 或没配 Key，本次只按角色名用模型判断，同名角色容易串台」。角色详情页在条目没填作品名时直接常驻一条 warning，提醒先补作品名。
  - 编辑抽屉的「AI 补写印象语」也改为走联网（此前只有详情页的按钮带 `web`，同一个角色两处补出来味道不一样）。
  - 测试：`test_quote.py` 新增 8 项——`get_func`（4.29+）/ `get_tool`（旧版）/ 两者皆无 三种管理器、工具异常续试、`Error:` 文本视为失败、已激活优先、查询串书名号锚定、角色头/检索段提示词纪律。

## v0.29.0 (2026-11-14)

- **两根用户需求线：作品页批量导入 + 角色详情页印象语（可联网校对）**。
  - **① 作品库也能批量导入角色**。此前只有角色库工具栏有「导入角色」，从作品页要给某个作品补一批角色，得先切到角色库、导完再回来确认落没落对作品。
    - 作品列表工具栏加「批量导入角色」；作品详情头加「批量导入」（作品名已预填本作品）。
    - 复用同一个弹窗，新增「作品名」输入框：填了则导入的条目**统一归到该作品**（JSON 里写错作品名的也一并纠正），留空完全按条目自带 `series`（角色库原行为不变）。
    - 后端 `h_import_pack` 新增可选 `series`：只覆盖作品名，`id / name / tags_en / strategy / cover / verified` 一律不动；返回值带上 `series`，弹窗与 toast 都会显示「作品：X」。
    - 导入后仍走 `refreshAll()`（含 `resyncCurrentWork`），作品详情的角色网格立刻刷新，不用手动刷新页面。
  - **② 角色详情页新增「印象语」卡片**。之前印象语只能在编辑抽屉里改——改一句话要点开整套表单，`/quote_gen` 也只能补写、没法校验，于是出现「有的印象语和角色不匹配」。
    - 详情页直接显示 + 编辑该角色的 quotes（每行一句），`保存印象语` 走新端点 `/pools/quote_save`：**只改 `quote` / `quotes`**，参考图绑定、主参考、封面、验证状态、画法一概不碰（编辑抽屉那条 `save_entry` 是整条替换，v0.10.x 曾因此丢过资产）。
    - `AI 补写 5 句（联网）`：`/quote_gen` 新增 `web` 参数——先走 AstrBot 内置 websearch 拿角色设定摘要，再喂给对话模型；检索不可用自动降级 LLM-only，返回 `source` 标明实际链路。
    - `联网校对` / `仅模型校对`：新端点 `/quote_check` 逐句判断是否贴合角色（张冠李戴、像别的角色的台词、空泛到放谁身上都行的、超 30 字 / 带编号引号的都改），返回 `{old, text, note}` **与输入严格一一对应**；模型漏项用原句兜底，句子绝不凭空消失。结果只做建议展示，用户逐句点「采用」才写回 textarea，再点保存才落库——校对绝不自动覆盖手写内容。
    - 联网检索函数从「作品发现」里抽成 `_web_search_text(plugin, query)` 复用（同一套工具探测顺序与 ContextWrapper 桩），作品发现行为不变。
    - 顺手：模型爱加的行首编号（`1.` / `-` / `·`）统一剥掉（新增 `_strip_quote_prefix`，补写与校对两条链路都过一遍）。
  - 守卫：新增 `tests/test_quote.py` 29 项（只改 quote/quotes、清空语义、参数校验、逐句一一对应与漏项兜底、检索降级、校对不写库、导入 series 覆盖只改作品名、不传 series 保留原值）；`test_webui_contract` 路由清单补 `/pools/quote_save`、`/quote_check`。全量自检 22 个脚本全绿。

## v0.28.4 (2026-11-14)

- **修「角色卡封面点了进不去详情」**。用户反馈作品详情里点某个角色的封面区域没有任何跳转，反倒是卡片其它地方（名字 / 元信息）能进。
  - 根因（不是样式或冒泡 bug）：封面 `<img>` 自己绑了 `@click.stop="openViewer(...)"`，而 `.work-cover-img` 是 `width/height: 100%`（外层 `.work-cover` 还带 `aspect-ratio: 7/12`），**整块封面基本被这张图铺满**。点封面 → 被 `openViewer` 接住并 `stop`，永远冒泡不到 `<n-card @click="gotoGallery(...)">`，弹的是大图 lightbox；封面没有 `cover_path` 时还会弹「该图片还没有文件」，观感像功能坏了。
  - 修复：角色库卡片视图、作品详情角色网格两处封面 `<img>` 去掉点击拦截与 `clickable-img`（放大镜光标也跟着撤掉），点击封面 = 点卡片 = 进角色详情；作品详情底部那句「点击查看角色详情 →」终于名实相符。
  - 保留看大图能力：封面左上角新增悬停才出现的「看大图」角标（`.cover-zoom`，唯一保留 `@click.stop` 的地方），点它才开 lightbox；右上角启用/停用开关与卡片操作栏按钮行为不变。
  - 未改动：作品库一级列表卡片（本来就整卡可点）、角色库列表视图的 36px 封面缩略列（刻意保留「点击看大图」）、立绘墙 / 参考图墙的看大图交互。
  - 守卫：`test_html_integrity` / `test_template_compile` / `test_template_structure` / `test_webui_contract` / `test_inline_js` 全过。

## v0.28.3 (2026-11-14)

- **批量补图预览：每个角色可单独「换一个」**。范围选好后预览是一串角色 + 各自的主题序列，但之前只能整体重抽（改范围或重开预览），没法只给某一位换主题。
  - 预览每行新增「换一个」按钮：`/batch/reroll` 按 `nonce` 派生独立盐（`batch_fill.char_salt`）重算该角色的主题序列，只读、不写库、不生图。
  - **预览与实跑同口径**：点击次数记在 `overrides`（`char_id → nonce`），启动时 `batch/start` 带上去，`build_tasks` 用同一个盐算任务——所以界面上看到什么主题就实跑什么，不会「换了但实跑还是老的」。
  - `nonce=0` 表示没换过，盐与原逻辑完全一致，默认行为不变；覆盖只作用于点过的角色，其它角色不受影响。
  - 重新点「预览」会清空覆盖（新候选、旧覆盖作废），避免对已不存在的角色留无效覆盖。
  - 重随机仍会避开该角色已用过的主题（预览行带出 `used_themes`）。
  - 验证：21 个自检脚本全绿；新增 `tests/test_batch_reroll.py`（盐的确定性、多 nonce 能换出多种序列、只影响目标角色、**预览接口与启动实算一致**、缺参被拒）。

## v0.28.2 (2026-11-14)

- **配合萌绘 v7.8.4：批量补图不再因「⚠️ 绘图工具未能获取到会话事件」失败**。批量补图是后台任务、没有聊天事件，`_synthetic_event()` 构造失败时会返回 `None`；萌绘旧版入口要求真实 `AstrMessageEvent`，退回 `_last_event` 也空时直接报上面那句错。萌绘 v7.8.4 起「外部调用 + 无事件」改按无头模式继续。
  - `_synthetic_event()` 构造失败从静默改为打 warning（含 traceback），并注明「萌绘将按无会话模式处理」——以后 AstrBot 改了事件构造签名，能从日志一眼看出来。
  - 装新版时请把萌绘一并更到 **v7.8.4**，否则我们这边只能看到日志、错误仍会返回。
  - 验证：20 个自检脚本全绿。

## v0.28.1 (2026-11-13)

- **合并「状态查询」与「修签 / 重渲染」两个分页**：用户指出这两块本是一条工作流——先查某个 QQ 的状态，再在下面直接换签 / 重置 / 重绘 / 清库，拆成两页每次都要来回切。
  - 分页从 5 个减到 4 个：**状态与修签**（状态查询、今日签操作、按角色清库、模拟抽签、重渲染、高级）→ **操作审计** → **诊断** → **回收站**。
  - 操作卡仍受 `dbgState` 约束：没查状态时这一页只有「状态查询 + 模拟抽签」两张，查完才展开那四张危险操作，不会一上来就堆满。
  - 守卫：`test_webui_contract.py` 新增「状态查询与修签合并在同一页（不再拆成 fix）」。
  - 验证：20 个自检脚本全绿。

## v0.28.0 (2026-11-13)

- **调试工具页改成分页**：原来一页堆了 9 张卡（关系模型 / 回收站 / 状态查询 / 今日签操作 / 按角色清库 / 模拟抽签 / 重渲染 / 高级 / 操作审计），找功能要滚半天。
  - 按使用频率分成 5 页：**状态查询**（状态查询 + 模拟抽签）→ **修签 / 重渲染**（今日签操作、按角色清库、重渲染指定日期、高级指定目标）→ **操作审计** → **诊断**（关系模型阶段 1）→ **回收站**（最后）。
  - 切页才加载该页数据（审计 / 诊断 / 回收站各自按需拉接口），不再一次打三个请求。
  - 容器从 `n-space` 换成普通 `div.stack-v`：vendored naive 的 Space 给槽子元素包固定 key，`v-if` 切页会撞 key 导致内容串页（与 v0.16.0 同族坑）。
  - 回收站缩略图支持**点击看大图**（`/trash/list` 返回可直接喂 `openViewer` 的相对路径）。
  - 守卫：`test_webui_contract.py` 新增「分页存在且回收站排最后」「九张卡片都受分页控制」，并把 dbgState 约束的统计口径改成兼容 `dbgTab === 'fix' && dbgState`。
  - 验证：20 个自检脚本全绿。

## v0.27.0 (2026-11-13)

- **新增回收站：删除的文件可查看、可还原**。此前 `data/_trash/<时间戳>/` 只是搬文件，工坊里没有任何入口；而且彻底删除会同时删掉 `portraits` 行，光把文件搬回去数据库不认，等于救不回来。
  - 删除时落元数据：`_trash_files()` 支持 `meta`，彻底删除前把整行（`char_id / seq / seed / 日期 / prompt / theme / dims / 尺寸 / active`）写进同目录 `_meta.json`。同一秒多次删除会各自建目录（`-2`、`-3` 后缀），不会互相覆盖。
  - 新接口：`/trash/list`（按时间戳分组，附 120px 缩略图、大小、是否带元数据）、`/trash/restore`（搬回原位并重建立绘行）、`/trash/purge`（按组 / 全清，必须带 `confirm`）。
  - 还原优先级：`_meta.json` 里的行数据 > 从归档文件名解析（`<日期>_<seq>_<seed后五位>.png`）。目标位置已有同名文件、路径穿越（`..`）一律跳过，不覆盖任何现有文件；还原后立绘保持原来的停用状态，不擅自占配额。
  - 工坊：调试工具页新增「回收站」卡片——切到该页自动加载，按时间戳分组展示缩略图与原路径，支持单文件还原、整组还原、整组清空、整站清空（后两者两段确认，按钮文案会变成「确认清空 N 个文件？」）。
  - 验证：20 个自检脚本全绿；新增 `tests/test_trash.py`（删除写 meta、清单分组、按 meta 还原并重建行、无 meta 按文件名还原、目标冲突与路径穿越跳过、清空需 confirm）。

## v0.26.4 (2026-11-13)

- **黏土手办画风退出随机池**（用户反馈「有点丑」）。它同时挂在两处，只改一处不够：
  - `ARTSTYLES` 里「黏土手办质感」权重 3 → 0：`_weighted_pick` 抽不到 `w=0` 的项，全池随机和「启用画风维度」都不会再出黏土。
  - `_ART_THEME_W["art_clay"]` 1 → 0：批量补图的主题轮换不再选 `art_clay`（该主题 `artstyle_kw: ["黏土"]` 会精确筛到这一项，只改池子仍会出）。
  - 仍保留手动入口：提示词面板的画风 chip 可以锁定「黏土手办质感」，主题列表里的「画风 · 黏土手办」也还能选——屏蔽的是随机，不是禁止。
  - 守卫：`test_prompt_gen.py` 新增「权重归零 / 主题不进轮换 / 1000 次随机不命中 / 仍可手动锁定」。
  - 验证：19 个自检脚本全绿。

## v0.26.3 (2026-11-13)

- **表情与主题 / 姿势协调**：用户实测批量 10 张里「惊讶地睁大眼睛」反复出现，还常和泳装、婚纱这类场景不搭。
  - 根因不是随机坏了：表情是从池里按种子**独立**抽的，和主题、服装、场景没有任何关联——`_sub()` 用 sha256 派生、`_weighted_pick()` 按权重摇，分布是均匀的。真正的问题是**十个内容主题一个都没配 `expression_kw`**（只有 `tpl_*` 模板配了），所以泳装照样抽得到「惊讶瞪眼」。
  - 修复一（表情跟主题走）：`swimsuit / campus / wedding / office / kimono / maid / gothic / home / idol / party` 全部补上协调的 `expression_kw`，例如泳装 = 微笑 / 害羞 / 闭眼享受 / 开怀大笑，哥特 = 半眯 / 若有所思 / 坏笑 / 平静。
  - 修复二（权重再平衡）：惊讶瞪眼 5→2、惊讶捂嘴 3→1、眨眼吐舌 5→3、开怀大笑 5→3；温柔微笑 8→12，并新增「平静淡然的表情」「莞尔一笑」「微微移开视线、带着浅笑」三款立绘常用表情。柔和类占比约 47%，惊讶类压到 3.6%。
  - 修复三（姿势锁表情）：睡着 / 蜷缩 / 躺着的姿势配「惊讶瞪眼」是硬伤，这类姿势把表情收窄到困倦 / 闭眼 / 平静，**并与主题子集取交集**（泳装 + 睡姿 → 只剩「闭眼享受阳光」，两边不会互相覆盖）。
  - 修复四（纯画风主题）：`art_*` 只锁画风、表情仍全池随机，实测出现「婚纱 + 困倦惺忪」；这类主题改用通用立绘表情池（排除困倦 / 惊讶 / 疑惑 / 傲娇）。
  - 实测（5 角色 × 10 张 = 50 张模拟批量）：惊讶类 **0 张**，柔和类 88%，搭配合理（浴衣+平静、居家+闭眼享受、旗袍+微笑、职场+若有所思）。
  - 验证：19 个自检脚本全绿；新增守卫（内容主题都配表情子集、惊讶占比 <5%、柔和类 ≥40%、泳装主题表情限定在子集内、睡姿表情被锁定）。

## v0.26.2 (2026-11-13)

- **修批量停用 / 启用「点了没反应」+ 操作区太弱**：用户实测「批量选择之后点停用没反应」「按钮找半天才找到，一点反馈都没有」。
  - 根因：批量操作复用了单张的两段确认 `armDelete()`——第一次点击它只把 key 记进 `delArm` 并返回 false，`doBulkPortrait` 直接 return，**没有任何提示**，3 秒后自动复位。看起来就是按钮坏了。
  - 修复（确认可见）：第一次点击弹「再点一次确认停用 N 张（3 秒内有效）」，同时按钮文案变成「确认停用 N 张？/ 确认启用 N 张？」（`bulkOffText` / `bulkOnText` 由 `delArm` 状态驱动），点对了才执行；执行期间按钮 loading（`bulkBusy`）。
  - 修复（视觉）：入口从 tiny 灰按钮改成常规尺寸 + 浅色主色（进入后变「退出批量」）；批量条从灰底改成蓝框高亮面板，已选数量放大加粗，停用用 warning 色、启用用 primary 色，右侧补一句「停用不参与抽卡与配额」说明。
  - 守卫：`test_webui_contract.py` 新增「批量立绘确认态有可见文案与提示」。
  - 验证：19 个自检脚本全绿。

## v0.26.1 (2026-11-13)

- **立绘批量停用 / 启用**：立绘区标题行多了「批量停用/启用」开关，进入后点卡片即选中（不会触发看大图），批量条里可全选 / 反选、一次停用或启用选中项，两段确认后执行。
  - 后端新增 `POST /portraits/set_active`（`{files: [...], active: bool}`）：逐条复用单张的 `_disable_portrait_core` / `_restore_portrait_core`，非法路径与不存在的行只计入 `skipped`，不会因为一条脏数据让整批失败；单次上限 500 张。
  - 停用仍是软删除：文件与行都保留、已抽到的记录可溯源、不占配额，随时可批量恢复。
  - 切换角色 / 刷新会清空选择，避免误操作到上一个角色的图。
  - 验证：19 个自检脚本全绿；新增 `tests/test_portrait_bulk.py`（批量停用后配额减少、批量恢复、脏路径只跳过、空 / 非数组参数被拒）。

## v0.26.0 (2026-11-13)

- **立绘画质四连改：尾巴丢失 / 画风太复古 / 全是全身照 / 提示词结构按 Qwen-Image-2.1 官方指南重写**。用户四条反馈，全部落到提示词链路。
  - ① **固有特征丢失**（「角色有尾巴，出图尾巴没了」）：`tags_en` 里的 `tail / fox ears / horns / wings / halo / elf ears / fangs / ahoge …` 现在由 `identity_features()` 识别，img2img 编辑指令逐项写「原样保留、清晰可见、不得丢失或改写」；文生图三条链路（danbooru / natural / qwen）也各自点名，不再只靠一句笼统的「保持角色辨识度」。
  - ② **画风太复古**：`ARTSTYLES` 新增 5 款 2026 现代动漫画风并给最高权重（现代日式动画 12 / 新海诚式电影动画 11 / 清透厚涂 10 / 轻小说插画 9 / 潮流插画 8）；复古 90s、古典油画、浮世绘、铜版画、Riso、Y2K、故障 VHS、复古印刷、岩彩、彩绘玻璃统一降到 2~3，韩漫半写实提到 5。新增 3 个现代画风主题（`art_modern` / `art_shinkai` / `art_glossy`），并给 `art_*` 主题加权重（`art_theme_weight()`：现代 4/3、中性 2、复古 1），批量轮换时现代画风出现概率显著高于复古。
  - ③ **几乎全是全身照**：新增独立维度 `FRAMING`（取景）——半身 7 / 胸像特写 6 / 膝上 4 / 全身 3 / 不指定 4，非全身合计约 71%。它与 `COMPOSE`（单图 vs 三/四视图）正交，`force_single_view` 只清视图不清取景。取景已接入 `DIMS` / `DIM_ORDER` / 预览 chip / 随档 dims；danbooru 链路会顺手摘掉姿势 tag 里与取景矛盾的 `full body`，避免「upper body + full body」同串。
  - ④ **按官方指南重写提示词结构**（查了 Qwen-Image-2.1 官方提示词指南与 2026-09 发布说明）：Qwen-Image-2.1 是文生图 + 图像编辑三合一的模型（不是旧的 Qwen-Image-Edit）。文生图按「媒介与画风 → 主体 → 动作 → 服装 → 构图取景 → 背景 → 光照 → 材质」的黄金公式写，首句定框架、光照单独成句、只描述成品而不写「请画 / 帮我生成」；编辑模式强调「只改该改的，其余逐项锁定」。`_SYSTEM_T2I_QWEN` / `_SYSTEM_T2I_NATURAL` / `_SYSTEM_PROMPT` 与 `build_t2i_qwen_local` / `build_t2i_natural_local` / `build_local_instruction` / 两个 meta prompt 全部按此对齐。
  - 说明：只影响**之后新生成**的立绘，已归档的图不会重画；取景与画风都能在提示词预览面板的 chip 里看到并单独锁定。
  - 验证：18 个自检脚本全绿；新增守卫（取景非全身占比 ≥60%、尾巴/兽耳识别、编辑指令含「不得丢失」、现代画风权重高于复古、复古 90s ≤2、Qwen 兜底首句框架 + 光照独立成句 + 无指令腔）。

## v0.25.6 (2026-11-13)

- **批量补图可以放心切后台**：队列本来就是后端常驻的（`BatchRunner` 挂在插件实例上，异步跑），关弹窗 / 切页签 / 关浏览器都不中断；但前端只在弹窗打开时轮询，关掉后既看不到进度、也不知道跑完没有。
  - 轮询条件从「弹窗打开」放宽为「弹窗打开 **或队列在跑**」，并做单链防重；关闭弹窗时若队列还在跑就继续跟，停了才收定时器。
  - 工具栏「批量补图」按钮实时显示 `补图中 3/12`，运行中变为浅色主色，关掉弹窗也能一眼看到还在跑。
  - 跑完给一次性提示，三种文案分开：全部成功 / 有失败（带成功与失败张数）/ 被手动停止。
  - `refreshAll()` 里也拉一次 `batch/status`，刷新页面或切页签后能立刻恢复进度显示。
  - 注意：队列是进程内存态，**重启 AstrBot 会清空**（既有设计，不落盘）。
  - 守卫：`test_webui_contract.py` 新增「补图进度跟到工具栏按钮（不依赖弹窗打开）」。
  - 验证：18 个自检脚本全绿。

## v0.25.5 (2026-11-13)

- **批量补图范围行：固定「预览」按钮位置**。三个范围下拉是 `v-if` 切换的，选「全部角色」时没有下拉，预览按钮就平移到单选框右边；切到按卷 / 按作品 / 按角色又被推到下拉框右侧——同一个按钮随范围左右跳，不容易定位。
  - 新增 `.batch-scope-slot`：248px 固定槽位，三个下拉在槽位里切换；「全部角色」时槽位显示灰字「全部角色 · 无需再筛选」，按钮始终落在同一位置。
  - 预览按钮改成 `type="primary" secondary`（浅色主色），在整行控件里更醒目。
  - 验证：18 个自检脚本全绿（模板配对 / 内联 JS / 暴露契约均未受影响）。

## v0.25.4 (2026-11-13)

- **批量补图：不选作品就是「全部作品」**。v0.25.3 只清了前端哨兵项，后端口径没改，属于「只改形没改神」。
  - 根因：`_batch_scope_entries` 的范围判断写成 `not sel_x or ... not in sel_x`——没勾任何项时 `not sel_x` 为真，反而把每个角色都 `continue` 掉。于是「按作品」必须先选一个作品才能补，空选 = 0 命中；前端 placeholder 写的「留空 = 全部作品」对不上后端。
  - 修复：三种范围统一改成「选了才收窄」——`sel_x` 非空才做 `not in` 判断，空选择表示不过滤（全部）。`mode=all` 行为不变。
  - 顺带修「按卷」一直 0 命中：卷名只在卷对象上，条目里通常没有 `pack` 字段，原代码用 `e.get("pack")` 判断，选了卷也匹配不到；改用当前卷的 `pack` 名。
  - 前端：按卷 / 按作品 / 按角色三个下拉都写明「留空 = 全部卷 / 全部作品 / 全部角色」。
  - 验证：18 个自检脚本全绿；新增 `tests/test_batch_scope.py`（空选择 = 全部、选了才收窄、空串占位容错、未验证角色排除、`mode=all` 不受选择影响、按卷 / 按作品 / 按角色三种模式）。

## v0.25.3 (2026-11-13)

- **修批量补图「按作品」选「全部作品」后 0 命中**：作品下拉复用了角色库筛选的 `seriesOpts`，其中有个 `{label: "全部作品", value: ""}` 哨兵项；批量补图把它当成真实作品发给后端，后端按 `series ∈ {""}` 过滤，所有角色都被排除 → 预览显示「将补 0 个角色 / 0 张」。
  - 前端新增 `batchSeriesOpts`（过滤掉空值哨兵），批量补图下拉改用它，placeholder 写明「留空 = 全部作品」；`batchPayload()` 提交前再过滤一遍空串（历史残留值也不会误发）。
  - 后端 `_batch_scope_entries` 对 `packs / series / chars` 三个范围一律忽略空串占位值，旧客户端或旧值也不会再触发 0 命中。
  - 守卫：`test_webui_contract.py` 新增「批量补图作品下拉排除空值哨兵」。
  - 验证：18 个自检脚本全绿。

## v0.25.2 (2026-11-13)

- **空卷不再出现在角色库的卷筛选里**：v0.25.1 把跨卷重复角色统一归到 `game` 卷后，v0.22.0 遗留的 `genshin` / `wuthering_waves` / `nte` 卷在 `packs` 表里还留着记录，界面上显示成一排「0 条」的空卷（用户截图里被红框标出的三个）。
  - `sync_pack_file()` 在该卷没有任何「已纳入」角色时删除 `packs` 记录（返回值新增 `pack_dropped`）；`load_packs()` 再兜底跳过 0 条目卷，历史残留也会消失。
  - **卷 JSON 文件一个都没删**：它们在 `data/plugin_data/astrbot_plugin_moe_waifu/pools/` 下，里面仍保留这些角色的原始条目；将来把作品加回 `series_scope` 重新迁移就会自动恢复。想彻底清掉可手动删对应 `<卷名>.json`（不可逆，自行决定）。
  - 验证：18 个自检脚本全绿；`test_relational.py` 新增「空卷不保留记录 / 读路径不含空卷」守卫。

## v0.25.1 (2026-11-13)

- **修跨卷重复角色的卷归属**：v0.25.0 切读路径后，`migrate_relational` 按文件名顺序逐卷同步（anime → game → genshin → nte → wuthering_waves…），而 `_upsert_character` 的 `ON CONFLICT` 会把 `pack_id` 改成后同步的卷——旧三游戏卷排在 `game` 之后，会把异环 20 位「抢」到 genshin 等遗留卷上，工坊按卷筛选和候选排序都跟着错位。
  - 改为**先见者胜**：`ON CONFLICT(char_id)` 只更新字段（name / tags / strategy / cover …），**不再改 `pack_id`（归属卷）**。遗留卷同步后自然变空（`packs` 里留空卷，不影响抽卡与候选）。
  - 增补守卫：同一 `char_id` 同时出现在 game 与遗留卷时，角色仍归 game，遗留卷角色计数为 0。
  - 验证：18 个自检脚本全绿。

## v0.25.0 (2026-11-13)

- **关系模型改造 阶段 2：读路径切到 SQLite 新表，抽卡 / 工坊正式收敛到三游戏**。
  - 背景：v0.24.0 只建了地基（`assets` / `packs` / `works` / `characters`），读写仍走卷 JSON。本版把**读**切到新表：`pool.load_packs()` 增加数据源钩子，初始化时挂 `store.load_packs`，所有既有调用点（抽卡候选 `candidates_for`、工坊角色库 / 作品库 / 试画 / 批量补图 / 重复角色）零改动生效。
  - 预期后果：抽卡候选从「全部启用卷」收敛到 **原神 / 鸣潮 / 异环 128 位**；`data/pools/` 里残留的旧三游戏卷（真实日志显示 `packs: 6` 个卷文件）不再造成一人两份——新表 `char_id` 唯一，天然去重。
  - 写路径保持 JSON 真源：所有工坊写操作仍落 `pools/*.json`，写完经 `webui_api._json_save` 钩子调 `store.sync_pack_file()` 同步新表（upsert + 删除该卷里已消失的角色），所以改完立刻可见；不同步就会出现「工坊改完还是旧数据」。
  - `characters` 表补齐条目字段（`category` / `tier` / `quote` / `quotes_json` / `color`，老库 PRAGMA + ALTER 就地加列）；`store.load_packs()` 还原出与卷 JSON 同构的条目，`normalize_entry` 与全部调用方无需改动。
  - 安全兜底：新表为空或读取异常时 `pool.load_packs()` 自动回退卷 JSON（抽卡不会没候选）；`sync_pack_file` 只纳入 `series_scope`，非三游戏角色不入库、也**不删除**其它卷数据。
  - 阶段 3（未做）：工坊 CRUD 全部改写新表、JSON 降级为导入导出格式，完成才到 v1.0.0。
  - 验证：18 个自检脚本全绿；`test_relational.py` 新增读路径同构、钩子优先 / 空表回退、候选只含三游戏、单卷同步增删改（改字段 / 删角色 / kept-removed 计数 / 读路径立刻可见）等守卫。

## v0.24.1 (2026-11-13)

- **补上关系模型状态的可视入口**：v0.24.0 只给了 `/relational/status` 后端接口，工坊里没有任何地方能看到，用户装完新版本无法核对地基是否就绪。
  - 调试工具页新增常驻卡片「关系模型 · 阶段 1（只读）」：切到该页签自动加载，也可点「刷新状态」；展示 `assets`（全部图片唯一编号）、`characters / works / packs`、`portraits` 与已挂 `asset_id` 的立绘数。
  - 卡片本身不带 `v-if`（只有内部展示区带），避免给 `n-space` 增加 v-if 切换槽位——vendored naive 的 Space 会给槽子元素包固定 key，切换时撞 key 会导致 DOM 重复 / 跨页残留。
  - 把 `relStatus` / `relBusy` / `loadRelStatus` 纳入 `test_webui_contract.py` 的暴露契约清单。
  - 仍是阶段 1：不改任何现有读写路径，JSON 仍是真源，抽卡候选仍是全部启用卷；等阶段 2 切读路径才收敛到三游戏。
  - 验证：18 个自检脚本全绿。

## v0.24.0 (2026-11-13)

- **关系模型改造 阶段 1：全部图片 / 角色 / 作品 / 卷建立唯一主键（只加不拆）**。
  - 背景：现状是混合模型——抽签 / 立绘 / 审计在 SQLite，角色库在 `pools/*.json`、作品在 `works_meta.json`，图片靠路径字符串互引；只有少数表有自增主键，且 `portraits.id` 从未被业务当 ID 用（查图走 `(char_id, seq)`、引用走 `file`）。用户要求「每张图都有唯一编号，不单指某角色立绘；角色、作品也应有主键」，并确认 ① 库几乎全新、允许清空重建；② 保留 `hatsune_miku` 这类语义化 `char_id`；③ 首版只做原神 / 鸣潮 / 异环，其余作品等稳定再加。实测三游戏 69 + 39 + 20 = **128 条**，其余 17 条分散在 14 个作品。
  - 口径：**主键与业务键分离**。四张新表各有自增整数主键，`char_id` / 作品名等语义化字符串保留为 `UNIQUE` 自然键，抽签种子、候选排序、日志、工坊 API、跨插件引用继续用它们——换成数字主键要把全链路改一遍而收益几乎为零。方案与三阶段计划落盘 `docs/关系模型改造_v1.md`（阶段 3 完成才到 v1.0.0）。
  - 新增表：`assets`（`id` PK、`kind`、`path UNIQUE`、`sha256`、`width/height`，覆盖立绘 / 参考图 / 封面 / 卡片 / 试画产物，**一张图一个编号**）、`packs`（`name UNIQUE`）、`works`（作品名 `UNIQUE`、`cover_asset_id`）、`characters`（`char_id UNIQUE`、`pack_id` / `work_id` 外键、`strategy_json`）。`portraits` 经 PRAGMA 探测 + ALTER 就地补 `asset_id`，不重建表。
  - 幂等迁移器 `Store.migrate_relational()`：启动时从 `pools/*.json` 解析入库，只纳入 `series ∈ {原神, 鸣潮, 异环}`，其余作品**留在 JSON 不删**；扫描 data 目录把现存图片登记进 `assets` 并回填所有立绘行的 `asset_id`。重复启动不产生重复行，新表可随时重建；迁移异常只记日志、不阻塞插件启动。
  - `add_portrait()` 写入时自动登记 `assets` 并回填；`portraits/list` 返回 `asset_id`；新增只读 `/relational/status` 展示各表数量与覆盖情况。
  - **本阶段不改任何现有读写路径**：JSON 仍是唯一真源，抽卡 / 工坊 / 导入 / 去重行为完全不变，新表只是地基。等阶段 2 切读路径后，抽卡候选才收敛到三游戏（候选排序键保持 `(pack, char_id)` 自然键，避免决定论再受扰动）。
  - 验证：18 个自检脚本全绿；新增 `tests/test_relational.py`（四表主键、老库补列、只纳入三游戏、迁移幂等、四类图片都有唯一 `asset_id`、路径 / ID 唯一、内容哈希、语义化 `char_id` 与外键、状态接口、老库升级）。

## v0.23.1 (2026-11-13)

- **立绘 seq 改为唯一序列：删掉的号永不回收；展示编号与唯一序列分离**。
  - 现象 / 隐患：v0.15.0 起 `next_portrait_seq()` = `MAX(seq)+1`。彻底删除（硬删行）如果删掉的正好是最大 seq 那张，`MAX` 会回退，下一次生图复用旧号 → 同角色同日算出同一个 `portrait_seed_int`、归档文件名 `日期_seq_seed.png` 也可能撞（靠内容摘要兜底才没覆盖）。用户口径：序列号相当于 ID、必须唯一，页面上显示的可以是另一个序号，排序用唯一序列。
  - 根因：序号来源只依赖「还活着的行」，没有任何只增不减的分配记录；且生成前没有原子占用，抽卡与工坊补图并发也可能拿到同一个号。
  - 修复（store）：新增 `portrait_seq(char_id, next_seq)` 计数器表（只增不减）；`alloc_portrait_seq()` 用 RLock 串行「读 → +1 → 提交」原子分配一个号，实际生成路径（抽卡主链 / `_run_job` / 参考图转立绘 / 试画归档 / 批量补图）全部改用它；`next_portrait_seq()` 退化为**只读查询**（`h_prompt_preview` 用，不消耗号，正常情况预览编号 = 实出编号）。`add_portrait()` 写入时把计数器推到 `max(next_seq, seq+1)`，兼容外部直接指定 seq 的路径。老库在 `_migrate()` 里按 `MAX(seq)+1` 用 `INSERT OR IGNORE` 播种（只加表 / 补列，不重建表）。允许跳号（生成失败 / 取消也消耗号）——这是 ID 该有的语义。
  - 修复（展示）：`portraits/list` 另给 `display_no`（按现存档案 1..N 连续编号，含停用行），立绘墙卡片、生成源条、详情弹窗、停用 / 恢复 / 彻底删除 / 转参考图的提示一律显示它；排序、种子、文件名、归档路径仍全用 `seq`。于是删图后界面编号依旧连续，底层唯一序列却不会复用。
  - 注意：从旧版本热更新上来的进程若 `Store` 实例未重建会没有新方法，升级后建议完整重启一次 AstrBot（新实例才会带上计数器与 `alloc_portrait_seq`）。
  - 验证：17 个自检脚本全绿；新增 `tests/test_seq_unique.py`（硬删最大号不回退、连删不回退、alloc 连续唯一、预览不消耗、6 线程 ×20 次并发分配 120 个号全不重复、重启持久化、老库按 MAX 播种、display_no 连续而 seq 保持跳号原值）；`test_batch_fill.py` 桩补 `alloc_portrait_seq`；`docs/设计说明.md` 同步口径。

## v0.23.0 (2026-11-13)

- **导入角色跨卷去重 + 可选安全覆盖 + 工坊「重复角色」清理工具**。
  - 现象：作品里出现重复角色，怀疑是某版导入导致；希望导入「已存在就不导入」，或加个「是否覆盖」选项（默认不覆盖，且覆盖只改基础信息、不能把参考图 / 立绘弄丢）；已有的脏数据需要一个去重工具。
  - 根因（重复来源）：种子卷本身是干净的（3 卷 145 条、无重复 id、无同名同作品）。v0.22.0 导入把三游戏角色落成独立卷文件写进 data/pools/，v0.22.1 把它们并入 `game` 卷后，`install_seed_pool()` 只会新建卷 / 按 id 追加条目，**从不删除已不存在的旧卷文件**，旧卷就留在用户 data 目录里；而 `h_works` / 角色库直接遍历全量 `entries`（只有抽卡层 `candidates_for` 做了跨卷 id 去重），于是界面上一人两份。
  - 根因（导入放大）：`h_import_pack` 其实已经是「同 id 就跳过」，但查重集合 `have` 只从**目标卷**构建，同 id 在别的卷已存在时照样新增；且一直没有覆盖能力。
  - 修复（导入）：查重扩到全库（`load_packs` 扫所有卷），按 id + 同名同作品两种口径拦；新增 `overwrite` 开关，默认 false = 已存在一律跳过，开启时经 `pool.merge_imported_entry()` **只覆盖** name/series/category/tier/tags_en/quote/quotes/color，`strategy`（ref/refs/gen_refs 参考图绑定与画法）、`cover`、`verified`、`id`、`pack` 全部保留本地值。同名同作品但 id 不同的一律不自动合并（避免误并两个不同角色），交给去重工具。顺带修 `doImport` 用 `res.ok` 判断成功——桥返回的是脱层后的纯 data，没有 `ok` 字段，导入结果一直被显示成失败。
  - 新增（去重工具）：角色库工具栏「重复角色」→ 预览弹窗，`/pools/duplicates` 只读扫描、`/pools/dedupe` 执行清理。`pool.duplicate_groups()` 用并查集把「同 id」与「同 (name, series)」两种边连通，一个条目只属于一组；执行时后端**重新扫描**、按资产分数（立绘 >> 参考图 > 封面 > 已验证）保留最全的一条，被移除条目的参考图 / 封面经 `merge_entry_assets()` 并入保留条目，立绘经 `store.reassign_portraits()` 整体改挂到保留 id（**不删任何图片文件、不删立绘行**，避免产生孤儿），改动前全部卷文件备份到 `data/dedupe_backups/<时间戳>/`（不在 pools/ 内，不会被当成卷装载）。执行必须带 `confirm: true`，keep/drop 由后端决定、不信任前端传参。
  - 前端：导入弹窗加「覆盖已有角色的基础信息」复选框（默认关）与新增 / 更新 / 重复跳过计数；去重弹窗按组勾选，展示每条的立绘 / 参考图 / 封面资产与「保留 / 移除」标记。模板一律用后端拼好的纯字段插值（modal slot 内调 `.join()` / `.map()` 会打断整块渲染），v-if 容器不用 `n-space`。
  - 验证：15 个自检脚本全绿；新增 `tests/test_dedupe.py` 含真实 handler 集成用例（跨卷导入拦截、覆盖后参考图 / 封面 / 验证状态逐项不变、同名不同 id 拦截、预览保留项、清理后立绘总数守恒 + 参考图并入 + 备份目录 + 重扫无重复 + 未 confirm 拒绝）。

## v0.22.4 (2026-11-13)

- **批量补图三连：主题同质化 / 吐出多视图设定稿 / 部分角色 base 直出**（三个现象同源，一并修）。
  - 现象：① 一个角色是「画风·X / 画风·Y / 画风·Z / 画风·W / 一个场景」，另一个角色也是这些，几乎没有随机感；② 批量出的立绘里混进三视图/四视图拼接设定稿；③ 明明都挂了参考图，有的角色还是按 `base` 文生图直出。
  - 根因一（主题）：轮换池 32 个里 22 个是 `art_*` 纯画风主题，等权抽 → 每角色 5 张平均 3~4 张只换画风；`theme_plan` 只保证「相邻不重复」（145 角色里 24 个一轮内隔位撞主题），且种子只有 `salt|batch|char_id`，二次补图 100% 重放开头两个主题。真实分布实测：内容主题只占 31%、pose/expression 在各主题间分布逐项相同（纯画风主题不约束这两维），所以「换主题」体感上只换了层皮。
  - 根因二（多视图）：`COMPOSE` 池三/四视图共 3/30 权重参与随机，而 v0.13.3 的 `force_single_view` 只加在 img2img 分支；文生图（base/lora）连提示词带 LLM 元提示都写着「角色设定稿、多视角」，于是真的吐出拼接图。
  - 根因三（base 直出）：入列前提 `has_gen_refs()` 只看有没有 `ref`/`gen_refs` 文件，不看 `strategy_type`；工坊把画法切回 base 时旧 `ref` 会刻意保留（`merge_saved_entry` 不 pop 旧值），这些角色过了筛选却被 `generate_portrait` 按 base 出图——参考图白挂，并顺带踩中根因二。
  - 修复（批量链路）：新增 `batch_fill.effective_batch_entry()`，有可用图生图源就把条目纠正为 `img2img`（`effective_entry` 只改 type，`ref`/`gen_refs`/`denoise` 全部沿用），提示词与出图共用同一份条目；`batch_require_ref=false` 且确无参考图的角色仍按原画法。
  - 修复（单视图双保险）：`COMPOSE` 三/四视图权重归零，只由 `tpl_*` 模板主题的 `compose_kw` 精确命中或面板显式锁定；文生图分支补上 `force_single_view`；`_pick_dim` 显式启用维度时排除 `w=0` 的模板专用项；`describe_variations` / 预览维度链统一为「非模板主题一律单图」，不再靠调用方按 `strategy_type` 传 `force_single`（此前文生图漏传，随档维度与提示词错位）。
  - 修复（主题计划）：`theme_plan` 改为内容:画风 = 3:2 分层交错、两池各自按种子洗牌，一轮内不重复、优先排除该角色已用过的主题，种子加入 `have`/`date`；预览与实出同参（`used_themes` 由 `list_portraits` 取，预览/启动都传当天日期）。实测 145 个角色：内容主题占比 31%→60%、一轮内重复 24→0、续补与已用主题重合 0/145（旧版 100% 重放）、5 张主题集合仍 145/145 各不相同。
  - 顺带修 `tests/test_webui_contract.py` 的契约清单：v0.22.2 群绑定改名成 `bindSeriesOpts` / `setRowSeries` 后清单里还是旧名 `bindPackOpts` / `setRowPacks`，该守卫自上一版起一直报 2 条 FAIL。
  - 验证：14 个自检脚本全绿（新增分层配比 / 避历史 / 续补不重放 / 有参考图强制 img2img / 文生图 60 种子无随机多视图 / 模板仍可出设定稿 等守卫）。

## v0.22.3 (2026-11-13)

- **修复分群绑定页 `ReferenceError: bindPackOpts is not defined`**：上轮把群绑定维度从「卷」改成「作品」时，`bindPackOpts`→`bindSeriesOpts`、`setRowPacks`→`setRowSeries` 的改名漏改了 `setup` 的 `return {…}` 暴露对象，导致页面一进 `setup` 就抛错、绑定页整页挂掉。已把暴露对象里的 `bindPackOpts: bindPackOpts` / `setRowPacks: setRowPacks` 一并改为 `bindSeriesOpts` / `setRowSeries`，全局搜索确认无旧名残留。

## v0.22.2 (2026-11-13)

- **分群绑定改为「按作品（series）控制」**：绑定页从「群号 + 卷多选」改为「群号 + 作品下拉多选」，可一次勾选多个作品（如 原神/鸣潮/异环）。后端 `candidates_for` 的群过滤维度由 pack 名改为 `series`，`group_pools` 配置语义变为「群号=作品,作品」；未绑定群 / 私聊仍走全部启用卷。配置提示文案、前端说明与测试同步更新。

## v0.22.1 (2026-11-13)

- **游戏角色合并进单一 `game` 卷**：此前把原神/鸣潮/异环拆成三个独立卷是冗余的——`series`（作品）字段本就承载「原神/鸣潮/异环」这一维度，工坊也早有「按作品筛选」。现将三卷并入 `game` 卷（`category=game` 不变），种子里卷从 6 个收敛为 `anime` / `gal` / `game` 三个；`game` 卷现共 133 位。后续若要做群维度控制，按 `series`（作品）而非卷来绑定。

## v0.22.0 (2026-11-13)

- **三游戏专属角色卷**：新增 `genshin` / `wuthering_waves` / `nte` 三卷，共 109 位女性可玩角色（原神 7.1 / 鸣潮 3.8 / 异环 1.5 阵容），全部经 `normalize_entry` 校验、id 全局唯一；沿用「试画验证」流程，不自动进抽卡池。异环卷已剔除男角色与伪造条目，S/A 稀有度按官方公告 + 萌娘百科核对校准。
- **工坊「导入角色」**：角色库工具栏新增按钮，弹窗支持粘贴或上传 JSON（「角色数组」或「整卷对象 {pack, entries}」），后端 `/pools/import` 校验后写入 `pools/<卷名>.json`，可新建卷或按 id 合并进已有卷。导入的角色存于插件 data 目录，**更新插件不会被覆盖**（种子卷只按 id 合并、永不覆盖用户卷），从此本地采集的角色无需每次更新插件。

## v0.21.0 (2026-11-13)

详情维度补全（manual 直通路径）+ 立绘删除改软删除（停用/恢复/彻底删除）（版本 v0.20.0 -> v0.21.0）。

- **现象 1（用户，附截图）**：v0.20.0 详情弹窗没有「本轮变化维度」区——那张图明明
  有尺寸、主题，唯独缺维度。
- **根因 1**：工坊「生成立绘」与试画台**永远走确认提示词直通（manual）**——
  `_run_job` 对 manual 路径刻意跳过了维度随档（当时理由是「后端复算可能与预览面板
  锁定/重摇的结果不一致」），结果工坊出的图全部没有维度随档。
- **修复 1**：`jobs/start` 新增 `dims` 参数——前端随确认提示词把预览面板展示的
  维度（`galDims` / `tryDims`+体型，与提示词同源、含 attempt 与维度锁定的实际结果）
  一起直通；`_run_job` manual 路径改用这份随档。非 manual 路径维持后端复算。
- **现象 2（用户）**：立绘删除希望做成软删除（停用）——可能有人已经抽到这张，
  删了就没法溯源。
- **实现 2（新语义，`store` + `webui_api` + 前端）**：
  - portraits 新列 `active`（INTEGER 默认 1，老库 ALTER 补列）；
  - 单张删除（`/portraits/delete`）改为**软删除**：文件与行都保留（draws /
    draw_events 的 portrait_file 指向不变，已抽到的用户可溯源），只是不再参与
    当日复用、满库取图与配额（`count_portraits` / `list_portraits` /
    `portrait_by_date` 均过滤 active=1）；`next_portrait_seq` 仍按全部行取
    MAX+1（停用行也占号，防 seq 复用导致种子撞车）；
  - 新路由 `/portraits/restore`（恢复启用）与 `/portraits/delete_hard`
    （彻底删除：仅对已停用的行开放 + 服务端 `confirm=true` 强校验；文件走
    回收站 `_trash_files` 而非直接 unlink）；
  - 前端立绘区：停用的图默认隐藏，标题行显示「已停用 N（不占配额）」+
    「查看已停用」开关；置灰展示，操作区只剩 详情 / 恢复启用 / 彻底删除；
    详情弹窗加「已停用」标记；删除按钮文案改为「停用（软删除…可恢复）」。
- **守卫**：`test_records` 新增软删除 store 级守卫（配额/列表/当日复用/seq 占号/
  恢复）；`test_refs_move` 新增软删全链路用例（删除=停用、文件保留、未确认拒绝
  彻底删除、彻底删除走回收站）；contract 路由清单补两条新路由。

## v0.20.0 (2026-11-13)

立绘信息增强：random 主题实摇随档 + 参考图生成信息 + 立绘详情弹窗丰富（版本 v0.19.10 -> v0.20.0）。

- **需求（用户三条）**：① 主题选「随机」时随机出来的没有主题吗；② 参考图里有些图
  也是生成的，也应该能看到提示词等信息；③ 立绘详情缺生成时间、维度、尺寸的查看，
  详情弹窗应该更丰富。
- **① random 主题实摇（行为变更）**：旧实现里「随机」= `get_theme("random") → None`
  ——**根本不套主题**，只有变化维度纯随机，详情弹窗「随机（未指定主题）」让用户误以为
  摇了主题没记。v0.20.0 起选「随机」会**从内容主题池（排除 random/tpl_）按种子等权
  摇一个真主题**（`resolve_theme`，决定论：预览与实际生成各自调用同种子结果一致），
  实摇中的主题 id 随档写进 `portraits.theme`——详情弹窗能看到「随机到底摇出了什么」。
  抽卡主链路（不传主题）维持不套主题、维度纯随机不变；试画台预览（`h_prompt_preview`）
  与工坊生成（`_run_job`）两侧同口径。
- **② 参考图生成信息（新表 `ref_meta`）**：参考图文件本体在 `data/refs/`、绑定在
  角色包 strategy JSON 里，生成信息此前随「立绘转参考图 / 试画转参考图」直接丢失。
  新增 store 表 `ref_meta`（file 主键：prompt/theme/seed/source/width/height/created_at）：
  - `h_job_to_ref`（试画转参考图）：写入 job 的提示词/主题/seed/尺寸，source=try；
  - `_move_portrait_to_ref`（立绘转参考图）：读立绘行带走 prompt/theme/seed/尺寸，
    source=moved（新增 `store.portrait_by_file`）；
  - `refs/list` 合并 meta 随 items 返回；手动上传的图无记录，前端如实提示。
- **③ 立绘详情弹窗丰富**：生成时间（fmtTime）+ 尺寸 tag（新列 `width`/`height`，
  归档时 `draw.image_size` 读文件，旧图/读不到显示「尺寸未知」）+ **本轮变化维度**
  chips（新列 `dims`，JSON 数组随档；抽卡链 `describe_variations` 复算，与提示词文本
  同种子同口径；旧行为空不渲染）+ 主题文案改为「抽卡链未套主题（变化维度纯随机）」。
  参考图卡新增 info 按钮 → 参考图详情弹窗（来源/尺寸/主题/seed/入库时间/提示词）。
- **随档链路全覆盖**：抽卡链（main.py）/ 工坊试画·补图（webui_api `_run_job`、
  `h_job_archive`）/ 批量补图（batch_fill）三条生成立绘的路径都写 dims/width/height。
- **守卫**：`test_records` 新增 ref_meta/dims 落库与覆盖段；`test_refs_move` 新增
  「转移带走生成信息」用例；`test_prompt_gen` 新增 random 实摇决定论/分布/
  内容主题池边界 + describe_variations 同源断言。

## v0.19.10 (2026-11-13)

防双头/双人 + 体型维度重做：默认跟随参考图体型（90%），补少女/萝莉两档（版本 v0.19.9 -> v0.19.10）。

- **现象 1（用户，附图）**：一张立绘随机命中「丝网印刷波普 + 红色蝴蝶结舞台连衣裙 +
  暖色咖啡馆 + 趴在桌上打瞌睡 + 高挑成熟体型」的组合提示词，结果画出了**两个头**——
  桌上一颗睡着的头 + 原姿势的完整人物又画了一遍。
- **根因 1（三层叠加）**：
  1. 姿势池「趴在桌上打瞌睡」的英文 tag 是 `sleeping on desk, dozing off, full body`
     ——趴在桌上与「全身像」自相矛盾，模型只好把睡头和全身人各画一套；
  2. 编辑指令（本地兜底与 LLM 通道）都没有「单人单头」硬约束，LLM 自己生成的
     指令还把句尾写成了「输出单人完整竖版全身立绘」，与趴桌姿势打架；
  3. 编辑模型会强烈复刻输入图布局，姿势类改动不写明「新姿势唯一」就容易残留原姿势。
- **修复 1（`prompt_gen.py`）**：
  - 睡姿两条（趴桌 / 抱枕蜷缩）去掉 `full body` tag；
  - 本地兜底指令：姿势命中时追加「姿势以『…』为唯一姿势，不要保留原姿势」，
    所有单图指令加「画面中只出现这一个人物、只保留一颗头部」；
  - LLM 通道三处同步：编辑指令系统提示加「画面纪律」段、`build_meta_prompt`
    目标行加单人单头 + 唯一姿势、文生图两路系统提示（qwen / natural）也强调单人；
  - 本地文生图兜底模板 head 加「（画面中只有一个人物）」。
- **现象 2（用户）**：「体型现在经常是成熟高挑」——旧 BODY 池 66/34 的变化概率，
  且高挑成熟占变化里的 8/34，出场太频繁；池里也缺少女/萝莉两档。
- **修复 2**：BODY 池重排——空项（不提及体型 = 跟随参考图/角色原本体型）权重 90/100，
  变化合计压到 10%（高挑 2 / 少女 2 / 娇小 2 / 萝莉 1 / 胸 1+1 / 健身 1）。
  **手动选择**：生成立绘弹窗点「体型」chip 即可从池内（含新增两档）手动选定/重摇，
  该能力 v0.14.0 已有，池更新后下拉自动多出这两项。
- **守卫**：`test_prompt_gen.py` 新增 v0.19.10 回归段（睡姿无 full body、体型池含
  少女/萝莉、变化权重 <= 15%、唯一姿势/单人单头四路齐全、三视图不受约束），
  旧的 66% 保持率断言同步更新为 90%。

## v0.19.9 (2026-11-13)

抽卡过程提示全部改口语化：去掉「进行中，完成后会发送」这类系统工单腔（版本 v0.19.8 -> v0.19.9）。

- **现象（用户）**：抽卡时 bot 回了「基于参考图的抽取进行中，完成后会发送。」——
  这是 `main.py` `_I2I_LINES`（图生图模式等待提示）随机命中的一条，纯粹是文案写得
  像系统工单（「进行中…完成后会发送」），发到群里非常出戏，不像萌系 bot 说的话。
- **根因**：v0.12.2 统一提示文案时只约束了「不提绘制细节」，没约束语气；
  三组提示（普通抽卡 / 图生图 / 排队）里混进了「XX 进行中，完成后会发送」这类
  后台任务播报腔。
- **修复（纯文案，`main.py` 顶部三组常量）**：
  - `_SUMMON_LINES`：「抽卡进行中，完成后会直接发送。」→「签已经抽好了，画完马上发你～」；
  - `_I2I_LINES`：「基于参考图的抽取进行中，完成后会发送。」→「正在照着参考图把她画出来，
    画好马上发给你～」等三条全部重写，顺带交代图生图更慢的原因；
  - `_QUEUE_LINES`：「当前有 {n} 个抽卡请求在排队」→「前面还有 {n} 位在排队抽卡，请稍等～」。
- 逻辑不变（`_summon_line` 仍按 decision/queued 选组随机）；无测试锁这些文案。

## v0.19.8 (2026-11-13)

参考图区排序：主参考第一、出卡源第二，两张卡片加框 + 淡色底区分；顶部「生成源」条同序（版本 v0.19.7 -> v0.19.8）。

- **需求（用户）**：角色详情的参考图墙目前按「新传在前」排，主参考 / 出卡源混在中间
  不显眼，要求把这两张固定排在最前，并视觉上框起来区分；顶部「生成源」条也按同样顺序。
- **实现**（`pages/waifu-console/index.html`，纯前端展示层，不动后端数据序）：
  - 新增 `galRefsView` computed：`galRefs` 重排——主参考（`galMainRef`）第一、
    出卡源（`galDrawRef`）第二（同一张兼任时只排一次、占第一位），其余保持原序；
    参考图网格 `v-for` 与 `genSources`（生成源条）都改用它，原 `galRefs` 只作数据源。
    存储层 `strategy.refs` 顺序不变，纯展示层重排。
  - 卡片样式：新增 `.pin-main`（粉框 + 淡粉底）/ `.pin-draw`（橙框 + 淡橙底），
    兼任时双框叠加；用 `inset box-shadow` 做框（与既有 `ref-selected` / `draw-ref`
    outline 共存），淡色底在卡片下部 meta 条可见。meta 文字本就显示「主参考 · 出卡源」。
- **验证**：`test_template_compile` / `test_inline_js`（node --check）/
  `test_template_structure` / `test_html_integrity` / `test_webui_contract`
  （含 BINDINGS ↔ 模板 ↔ store 三向校验，`galRefsView` 已同步暴露）全过。

## v0.19.7 (2026-11-13)

维度值下拉改为自绘列表：真正封顶 280px + 内部滚动（版本 v0.19.6 -> v0.19.7）。

- **现象（用户，附截图）**：v0.19.2 号称给下拉加了高度上限，真机上**完全没生效**——
  点「画风」chip 的值，31 项一次铺开，菜单比弹窗还高、把整页撑出滚动条。
- **根因**：v0.19.2 的修法是「改 naive 内部类名」——给 `.n-popselect-menu` /
  `.n-base-select-menu` 兜底 `--n-height: 300px`，再给内层 `.n-scrollbar` /
  `.n-virtual-list` 钉 `max-height !important`。实测 vendored naive 的 popselect
  菜单结构与假设不一致：`--n-height` 由组件**内联样式**写入（类选择器压不过内联），
  且内层滚动容器的类名不稳（没有稳定命中的 `.n-scrollbar`），于是两条规则都空转。
  **教训：不要靠改第三方组件内部类名控高。**
- **修复（自绘下拉）**：chip 的值改用 `n-popover`（`trigger="manual"` + 受控 `:show`）
  包一层**我们自己渲染的列表** `.dim-menu`：
  - `.dim-menu { max-height: 280px; overflow-y: auto; }` —— 高度与滚动完全归我们管；
  - 列表项来自预计算 `galDimOptsMap`（`galPools` → `{dim: [{label,value}]}），
    模板里**不调方法**（modal slot 内方法调用的老坑），只做 `galDimOptsMap[d.dim]`
    取值 + `o.value === d.zh` 比较；
  - 当前选中的值高亮（`.is-on`）、点击后自动收起（`pickDimValue` 里置空 `galDimOpen`）、
    点外面收起（`@clickoutside`）、关弹窗也清展开态（`@update:show`）。
  - 仍走 popover 的 **Teleport 到 body**，所以不会被弹窗的滚动容器裁掉（这是当初用
    popselect 的原因，保留）。
- **验证（jsdom 真 DOM，非静态断言）**：临时装 jsdom 跑最小复现（vendored
  `vue.global.prod.js` + `naive-ui.min.js`，同样的 `n-popover` 受控写法 + 61 项列表）：
  初始不展开 → 点击展开 → 列表 61 项齐全 → `getComputedStyle` 得到
  `max-height: 280px` / `overflow-y: auto` → 点选项写回值并自动收起，全部通过。
- **守卫**：`test_inline_js`（node --check）/ `test_template_structure`（标签配对）/
  `test_html_integrity` / `test_webui_contract` / `test_template_compile` 全 OK。

## v0.19.6 (2026-11-13)

img2img 模式不再被「当日已有立绘」拦掉 + 重置连带清当日立绘 + 流水/任务审计分页（版本 v0.19.5 -> v0.19.6）。

- **现象 1（用户）**：「为什么没有图生图抽卡了，后台显示『当日复用立绘』，可我已经在
  调试页点了『重置』，怎么还会有今日的记录？」
- **根因 1（两处叠加，都是语义错位）**：
  ① `reuse_today` 判断的是 **`portraits` 表里该角色当天是否生成过立绘**（同角色同一天
  人人同款，省算力），跟某个 QQ 的 `draws` 完全无关——所以「重置今日签」删不掉它，
  再抽到同一角色必然还是当日复用；而且它是 `decision_of` 的第一条，`img2img` 模式
  （每次都按出卡源现画）也被它拦在前面，图生图自然不出现。
  ② 调试页「重置」只清签 + 卡图，**不清该角色今天那张立绘**，所以重置后重抽依旧复用。
- **修复 1**：
  - `draw.decision_of`：`img2img` 分支提到 `today_row` 之前——只用图生图模板时**连当日
    复用也不参与**，每次现画（mix/pool 的「同角色同天同款」保持不变）。
  - 调试页「重置」在清签后追加 `reset_char_day`：把该角色**今日立绘也移入回收站**，
    所以重置后重抽会真的重新生成；提示语写明删了几条签、几张卡、几张立绘。
  - 决策文案「当日复用立绘」→「**当日已有立绘（复用）**」，原因说明补上「同角色同一天
    人人同款」与重画办法（重试今日立绘 / 改 img2img 模式）；`explain_decision` 新增
    `today_portrait` 参数，img2img 现画时会写明「当日已有立绘，该模式不共享、仍现画」。
- **现象 2（用户）**：抽签记录页的「抽签流水」「生成任务审计」记录太多，页面被拉得很长。
- **修复 2（分页）**：两张表都改成每页 15 条 + 页码条（总条数在卡片头部显示）。
  后端 `/records/events`、`/records/jobs` 本来就支持 `limit`+`offset` 并返回 `total`，
  只是前端固定拉 50/100 条且丢弃 `total`；现在过滤条件变化时自动回到第 1 页
  （`setRecEventPage` / `setRecJobPage`，新增 `recEventsTotal` / `recEventPage` /
  `recEventSize` / `recJobPage` / `recJobSize` 五个模板契约键）。
- **守卫**：`test_draw.py` 新增/改写 4 条（img2img 当日已有立绘仍现画、mix 仍复用、
  复用说明含「同角色同一天人人同款」与重画入口、img2img 的 `today_portrait` 文案）。
- **验证**：`test_draw` / `test_records` / `test_webui_contract` / `test_schema` /
  `test_template_structure` / `test_inline_js` / `test_html_integrity` 全 OK。

## v0.19.5 (2026-11-13)

修复「清空老婆立绘库」误伤角色立绘：作用域拆分 + 文件进回收站 + 补上按用户清签（版本 v0.19.4 -> v0.19.5）。

- **事故（用户实测）**：调试页点「清空老婆立绘库」，结果**角色详情里的立绘全没了**。
  用户本意是「清除所选 QQ 用户抽取的老婆记录」。
- **根因（是 UI 误导，不是用户按错）**：那颗按钮调的是 `/debug/clear_portraits`，
  作用对象是**角色**（`portraits` 表按 `char_id`，所有用户共用，就是「角色详情」那面
  立绘墙），却被摆在「今日签操作 · <QQ> · <今天>」那一排——同一排其它按钮（强制换签 /
  重置 / 重绘卡片 / 重试今日立绘）全是「某个 QQ + 今天」维度，任何人的合理推断都是
  它也是按用户清的。更糟的是当时用 `fp.unlink()`，文件直接没了、救不回来。
- **修复（三件事）**：
  1. **作用域拆开**：新增独立卡片「按角色清库（危险 · 与 QQ 用户无关）」——点名角色名、
     张数，明说「清空后所有 QQ 用户都受影响」「它不是清除某个用户的抽签记录」，
     并指向正确入口；原来那颗按钮从「今日签操作」那排移除。
  2. **补上用户真正要的动作**：「清空该用户全部签（所有日期）」——调
     `debug/clear_draws` 不带 date，只清该 QQ 的 `draws`/`draw_events` 与卡图，
     **立绘库完全不动**；高级区「清抽取签」文案也改成「这才是清某个 QQ 用户的抽取记录」。
  3. **回收站**：新增 `_trash_files()`，调试类破坏性动作（清角色立绘库 / 重试当日生成 /
     清签的卡图）不再 `unlink`，而是 `shutil.move` 到 `data/_trash/<时间戳>/<原相对路径>`
     ——误点还能手动搬回。库表的行照删，所以配额/统计立即正确，不影响库存判定。
  4. `debug/clear_portraits` 服务端强制 `confirm=true`（缺了直接拒绝并说明作用对象），
     前端两段确认文案带角色名与张数。
- **守卫（`test_webui_contract.py` 新增 5 条 + `test_records.py` 新增 5 条）**：
  清库需服务端 confirm、破坏性删除走 `_trash_files`/`shutil.move`、前端两个口径各有独立
  入口、`clear_portraits` 不再出现在今日签快捷操作里；回收站用例覆盖「原位置清空 /
  保留原相对路径 / 越界路径不搬 / 空清单安全」。
- **已经删掉的文件**：我们这边救不回来（旧版是 unlink）。可查的两个地方：① 萌绘
  （`astrbot_plugin_comfyui_anima`）自己的图库 `gallery/YYYY-MM/`——我们归档是
  copy 不是 move，原图大概率还在；② `data/plugin_data/astrbot_plugin_moe_waifu/cards/`
  里那几张卡图。也可以直接对角色重新补图（立绘不足配额会自动生成）。
- **验证**：`test_webui_contract` / `test_records` / `test_draw` / `test_schema` /
  `test_template_structure` / `test_inline_js` / `test_html_integrity` 全 OK。

## v0.19.4 (2026-11-13)

抽卡决策可解释：每次抽卡用的什么方式、为什么、什么原因回退，全部落库 + 进日志 + 工坊可见（版本 v0.19.3 -> v0.19.4）。

- **需求（用户）**：「如果你觉得是因为没指定出卡图生图源，那我觉得你应该做一下日志
  功能，每次抽卡用的什么方式，为什么，什么原因导致回退等等」。
  之前落库的只有 `decision` 一个词（`generate` / `from_pool` / `reuse_today`），
  而回退有三条完全不同的岔路——满配额、没指定出卡源、概率没命中——光看这个词根本
  分不出，只能翻代码猜。
- **实现（`draw.explain_decision` 纯函数）**：把「模式 + 决策 + 前提」翻成一句中文：
  - `img2img` → 「按出卡源图生图（库存已满，该模式仍现画）」/「未指定「出卡图生图源」
    → 回退立绘库取图（库存 5/5）」；
  - `mix` → 「种子掷点 10 < 图生图概率 50% → 按出卡源图生图」/「立绘库已满配额（5/5）
    → 直接取库存，不再消耗绘图算力」/「掷点 80 ≥ 概率 50% → 从立绘库取图」/
    「掷点本可命中但未指定出卡源 → 回退取图」；
  - `pool` → 「只用立绘库 → 从库存取图」；库存空 → 「按角色画法生成（文生图/LoRA）」；
  - `reuse_today` → 「当天已抽到过同一角色，复用当日立绘（一人一天一位）」。
  另外在真实链路里追加两种边角原因：「库存立绘文件已丢失，本次改为重新生成」、
  「出卡源在规划后不可用，降级为按角色画法生成」。
- **落库（迁移不重建表）**：`draws.decision_note` + `draw_events.decision_note`，
  走 `_MIGRATIONS` 的 PRAGMA 探测 + ALTER 补列（老库开机自动加，历史签读出来是空串）。
  `upsert_draw(..., decision_note=...)` 同事务写两处，**换老婆前那条流水也留得住原因**。
- **日志**：每次抽卡一条 `logger.info`：「抽卡决策 <角色>（id）uid=… date=… nonce=…
  → <decision>｜<原因>」，服务端日志直接可查。
- **工坊可见**：抽签记录「决策」列悬停看原因；记录详情抽屉新增「为什么」一行；
  抽签流水新增「决策」列（悬停看原因）；调试工具的模拟抽签直接显示「为什么：…」
  ——**不用真抽就能验证配置会不会按预期生效**（模拟与真实出卡同一句说明）。
- **守卫**：`test_draw.py` 新增 11 条（六种模式的说明文案 + 脏输入不抛异常）；
  `test_records.py` 断言 `draws` 与 `draw_events` 都带上 `decision_note`、
  调试模拟返回非空 `decision_note`。
- **验证**：`test_draw` / `test_records` / `test_webui_contract` / `test_schema` /
  `test_template_structure` / `test_inline_js` / `test_html_integrity` 全 OK。

## v0.19.3 (2026-11-13)

修复「只用图生图模板」被满配额短路：img2img 模式不再取立绘库旧图（版本 v0.19.2 -> v0.19.3）。

- **现象（用户）**：出图方式配成 `img2img`（只用图生图模板），抽卡却一直拿立绘库
  里的旧图，再没画过新图。
- **根因（真实链路走查）**：`decision_of` 只按配额决策——`pool_size >= quota`
  直接返回 `from_pool`，**根本没看 `gen_source_mode`**；即使进到
  `plan_source`，函数开头也是「满配额一律 from_pool」短路，`img2img` 分支排在它后面
  永远走不到。于是「只用图生图模板」在立绘攒满配额（默认 5 张）之后就彻底失效。
  v0.9.6 引入这条短路的本意是「满配额省算力」，但它不该覆盖管理员显式选择的模式。
- **修复**：
  - `draw.decision_of(..., mode="")` 新增 `mode` 参数：`img2img` → 一律走 `generate`
    （当日已抽过仍 `reuse_today`，一人一天一位的规则不变）；mix / pool / 未知模式
    维持「满配额取库」。参数默认空串，旧调用点行为不变。
  - `draw.plan_source` 把满配额短路挪到 `img2img` 分支之后：img2img 有出卡源 →
    `generate_i2i`（库满也画），没出卡源 → 回退取库（无库存才回老链路）。
  - `main.py::_produce`、`webui_api.py` 调试模拟两处调用点都传入 `gen_source_mode`
    （模拟与真实出卡同口径，否则模拟结论会骗人）。
- **代价与口径（写清楚，别当 bug 再报）**：img2img 模式下立绘库**会随抽卡持续增长**
  （每天每个角色的第一张都是新图，无淘汰）；想收住就改回 mix / pool，或在工坊删图。
  mix / pool 的「满配额取库、不浪费算力」保持不变。
- **前端提示（防同一困惑复发）**：总览的「出图方式」改成中文标签；mix 才显示
  「图生图命中 x%」，img2img 显示「每次都现画（库存满也画）」；并新增一条橙色提示
  ——**已设 img2img 但没有任何角色指定「出卡图生图源」**时，明确告诉用户这些角色会
  回退取立绘库，以及去哪指定（角色详情 → 参考图区 → 卡片上的靶心按钮）。
- **配置文案**：`gen_source_mode` 的 hint 按模式逐条写清「库存满了会怎样」，不再让
  「只用图生图模板」的语义含糊。
- **守卫**：`tests/test_draw.py` 新增 8 条（img2img 满配额仍现画 / 无源回退 /
  当日复用优先 / mix 与 pool 满配额仍取库 / 未知 mode 按老规则）。
- **验证**：`test_draw` / `test_records` / `test_webui_contract` / `test_schema` /
  `test_template_structure` / `test_inline_js` / `test_html_integrity` 全 OK；
  `draw.py` / `main.py` / `webui_api.py` compileall 通过。

## v0.19.2 (2026-11-13)

维度下拉加高度上限 + 内部滚动条：不再把整个页面撑出滚动（版本 v0.19.1 -> v0.19.2）。

- **现象（用户）**：生成立绘弹窗里点维度 chip 的值（服装 / 背景 / 画风 / 姿势…），
  下拉（`n-popselect`）把整个池子一次铺开——服装池 50+ 项、画风池 31 项——菜单比
  视口还高，连带**整个页面**被撑出滚动条。
- **根因**：vendored naive-ui 的菜单高度不是写死的，而是靠 CSS 变量 `--n-height`
  控制（`InternalSelectMenu` 的样式里 `.n-scrollbar / .n-virtual-list
  { max-height: var(--n-height) }`）。这个变量只在调用方显式传了 height 时才由内联
  样式写入；`n-popselect` 不传 → 变量未定义 → `max-height` 整条失效 → 菜单无限高。
  （实测 vendored bundle：`--n-height` 由 `useStyles` 输出到菜单根节点的 style 上。）
- **修复（纯 CSS，`pages/waifu-console/index.html`）**：
  - 给菜单根类兜底 `--n-height: 300px`（`.n-popselect-menu` / `.n-base-select-menu`）；
  - 双保险：把内层 `.n-scrollbar` / `.n-virtual-list` 也钉一次
    `max-height: 300px !important`（去掉任一条都还能正常封顶；内联样式也压得住）；
  - 顺带收益：主题下拉（27→37 项）、角色选择下拉等所有 `n-select` 菜单一起封顶，
    超出部分走 naive 自己的滚动条，不再顶穿 iframe。
- **验证**：`test_template_structure` / `test_inline_js`（node --check）/
  `test_html_integrity` 全 OK。

## v0.19.1 (2026-11-13)

画风扩容：补 15 款「介质系」非主流画风 + 10 个对应纯画风主题（版本 v0.19.0 -> v0.19.1）。

- **需求（用户）**：「还有其他优质画风吗，感觉你这举的这些太过于大众化了」。
  v0.19.0 那 16 款确实都是**上色流派**（赛璐璐 / 厚涂 / 水彩 / 油画 / 水墨…），
  换的是「上色方式」——同一张构图同一套笔触，只是质感不同，AI 味依旧。
- **思路**：第二批改从**创作介质与工艺**切进去，换的是「这张图是怎么被做出来的」，
  构图层级、笔触走向、色域都会跟着变，出来才是另一路东西：
  - 印厂工艺：**复古印刷海报风**（70s 广告插画 / 半调网点 / 套印错位 / 有限色盘）、
    **丝网印刷波普**（ben-day 点）、**Riso 孔版印刷**（双色 + 油墨颗粒 + 套印偏移）；
  - 画材：**钢笔淡彩速写**（露白纸的水彩罩染）、**铜版画蚀刻**（交叉排线 / 单色凹版）、
    **岩彩重彩**（矿物颜料 / 金箔 / 敦煌壁画色）、**细密画金箔**（波斯细密画 / 装饰边）；
  - 实体工艺：**彩绘玻璃镶嵌**（铅条 + 背光透色）、**剪纸纸雕**（分层 + 投影）、
    **低多边形体素**（等距 / 平直着色）；
  - 年代电子：**Y2K 千禧金属**（铬银 / 液态金属 / 镭射虹彩）、**故障艺术 VHS**
    （扫描线 / 色散 / datamosh）；
  - 镜头语言：**电影感厚涂**（体积光 / 逆光边缘 / 浅景深）；
  - 区域流派：**美式漫画**（粗墨线 + 半调阴影）、**韩漫半写实**（干净线稿 + 柔光）。
- **实现**：`ARTSTYLES` 从 16 款扩到 31 款（新 15 款权重 3~6，介质类不压过主力风格）；
  新增 10 个 `art_*` 纯画风主题（钢笔淡彩 / 电影感厚涂 / 复古印刷海报 / 岩彩重彩 /
  铜版画蚀刻 / 彩绘玻璃 / Riso 孔版 / 故障 VHS / Y2K 千禧 / 韩漫半写实）——另外 5 款
  （波普 / 细密画 / 剪纸 / 低多边形 / 美式漫画）不单独开主题，仍可在提示词面板的
  「画风」chip 里锁定。
- **主题联动**：把新画风按气质并入既有内容主题的 `artstyle_kw`——哥特加铜版画/彩绘玻璃/
  故障，和风旗袍加岩彩/细密画，婚纱加彩绘玻璃/细密画/岩彩，偶像加 Y2K/故障，
  居家加淡彩/剪纸，职场加复古印刷/韩漫，泳装女仆加 Riso/淡彩。这样「按主题补图」
  也能吃到非主流画风，而不是只在纯画风主题里出现。
- **守卫**：`test_prompt_gen.py` 把画风池下限提到 ≥30，并逐个断言 15 款介质画风在池
  （写错中文名 = 主题关键词悄悄失效，历史踩过）。
- **验证**：`test_prompt_gen` / `test_batch_fill` 全过；`node --check`
  （内联脚本）与其余自检未受影响。当前表：37 个主题（random + 4 模板 + 10 内容 +
  22 纯画风）、31 款画风。

## v0.19.0 (2026-11-13)

新增「画风」变化维度：16 款画风 + 每个主题都带画风约束 + 12 个纯画风主题（版本 v0.18.2 -> v0.19.0）。

- **需求（用户）**：「主题里面应该要加上画风，现在画风太单一了，可以多一些画风」。
  此前变化维度只有服装 / 背景 / 姿势 / 表情 / 体型，**画风完全由底模决定**——同一角色的
  多张图看起来像同一个画师同一套流程，换主题也只换了衣服与背景。
- **实现（`prompt_gen.py`）**：
  - 新维度池 `ARTSTYLES`（16 款 + 一个小权重空项=交给底模默认风格，避免每张都硬换风格
    到失真）：日系动画赛璐璐 / 厚涂半写实 / 清透水彩 / 古典油画 / 赛博霓虹 / 暗黑哥特 /
    复古 90s / 国风水墨 / 浮世绘 / 黑白漫画网点 / 粉彩少女漫画 / 3D 渲染 / 黏土手办 /
    像素 / 彩色铅笔 / 扁平矢量。进 `DIMS`（键 `artstyle`）与 `DIM_ORDER`
    （预览面板 chip 多出「画风」，可单独重摇 / 锁定 / 移除，位置排在构图之后）。
  - 主题补 `artstyle_kw`：**除 random 外每个主题都约束画风**（校园→赛璐璐/少女漫画/水彩、
    和风→浮世绘/水墨/水彩、哥特→哥特/油画、偶像→赛博/3D/赛璐璐、模板→赛璐璐/厚涂…），
    主题内也仍有画风变化（不是锁死单一风格）。
  - 新增 12 个 `art_*` **纯画风主题**（清透水彩 / 古典油画 / 国风水墨 / 浮世绘 / 赛博霓虹 /
    暗黑哥特 / 复古 90s / 黑白漫画 / 3D 渲染 / 黏土手办 / 像素 / 扁平插画）：只约束画风，
    服装/背景/姿势仍随种子——想要「这角色这一批图统一成某画风」时直接选。
  - 四条提示词链路都追加画风：danbooru tag 紧跟质量词（booru 惯例：质量/风格 → 角色 → 其余）、
    natural caption 紧跟质量词、qwen 长描述写成「整体画风为…」、img2img 编辑指令写成
    「把整体画风改为…（人物面部与发型保持可辨认）」——画风类改动最易丢脸，指令里额外锚一次
    辨识度（句尾那条统一约束仍保留）。三份 system prompt 同步说明画风该怎么写。
- **批量补图**：`content_theme_ids()` 本来就只排除 `random` / `tpl_`，因此 `art_*` 主题
  自动进入轮换（「这一批换成水彩」不必一张张手点）。`tests/test_batch_fill.py` 加守卫。
- **前端**：三处主题下拉（试画台第 2 步 / 角色详情「生成立绘」/ 提示词弹窗）加
  `filterable` 并放宽宽度——主题表从 15 项涨到 27 项（random + 4 模板 + 10 内容 +
  12 画风），不能筛就只能滚。
- **配置文案**：`variations_enabled` 的 hint 补上「画风」维度说明（键与语义未变，
  老配置不受影响）。
- **守卫（`tests/test_prompt_gen.py` 新增 14 条）**：画风池 ≥14 款、分布非退化、
  空项占比 <25%、可锁定且 en 从池内反查、四条提示词链路都带画风、`variation_zh_list`
  与元提示词含「画风」、纯画风主题只收束画风（服装/背景与随机逐位一致）、除 random
  外所有主题都有 `artstyle_kw` 且关键词能筛出非空子集、同一主题内画风仍多变。
- **验证**：`tests/` 全部自检通过（`test_card` 需 `--with pillow`，`test_prompt_gen` /
  `test_batch_fill` / `test_draw` / `test_webui_contract` / `test_template_*` /
  `test_html_integrity` / `test_inline_js` / `test_pool` / `test_records` /
  `test_refs_move` / `test_reset_epoch` / `test_schema` 均 OK）。

## v0.18.2 (2026-11-13)

角色详情切换角色不再「生硬等 1~3 秒」：切换即立骨架载入态 + 缩略图缓存（版本 v0.18.1 -> v0.18.2）。

- **现象（用户）**：从角色库点卡片进角色详情、或在详情页用下拉换角色后，要等
  1~3 秒页面才「变」；这段时间里挂着的还是**上一位角色**的立绘墙与参考图墙
  （名字已经是新的、图还是旧的），观感就是「点了没反应」。
- **根因（两条）**：
  1. **前端取数顺序**：`Vue.watch(galCharId)` 里只是发起 `loadGalItems` /
     `loadGalRefs`，**没有先清空**上一位的数据——新数据到达前模板照旧渲染旧数组，
     所以「图与名字对不上」；且没有竞态保护，连点 A→B 时 A 的慢响应后到会盖掉 B
     （显示错的角色，得再点一次才对）。参考图区的 `galDrawRef/MainRef` 同样残留。
  2. **后端每次都重编码缩略图**：`/portraits/list` 里每张立绘都走
     `_thumb_data_url`（Image.open 解码 700×1200 PNG + LANCZOS 缩放到 420 + JPEG
     编码，每张几十毫秒），切一次角色就是一整墙重编码；`/portraits/index` 同理
     每角色一张，而它这个 `thumb` 字段前端根本没用。`_thumb_cached` 早已存在，
     只是这两处没走。
- **修复（前端 `pages/waifu-console/index.html`）**：
  - 新增 `galSwitching`（详情数据是否在途）+ `galLoadSeq`（序号令牌）。
    watch 里**先清空** `galItems`/`galRefs`/`galMainRef`/`galDrawRef(Abs)`，
    再并行取数；`loadGalItems(cid, token)` / `loadGalRefs(cid, token)` 拿到
    过期令牌的响应直接丢弃（快速连点也不会串图）。
  - 载入态 UI：立绘区与参考图区各给一块「转圈 + 正在载入『X』的立绘与参考图…」
    文字条 + 骨架占位（`.gal-skel` 呼吸动画），标题旁加「载入中…」小标。
    骨架卡沿用立绘的 7:12 竖版比例、参考图骨架为 1:1，切换时不会跳版。
  - 载入完成的判定收口到 `Promise.all([...])` + 令牌比对，不会出现「A 的响应
    把 B 的载入态提前关掉」。
- **修复（后端 `webui_api.py`）**：`/portraits/list` 与 `/portraits/index` 改走
  `_thumb_cached(fp, 420)`；给 `_THUMB_CACHE` 加 600 条上限（`_trim_thumb_cache`
  按插入序丢最旧，防浏览很多角色后常驻内存无限涨）。缩略图按 mtime+size 命中，
  立绘是内容寻址文件名、正常不会被原地覆盖，缓存不会吐旧图。
- **守卫**：`tests/test_template_structure.py` 新增两条（`galSwitching` 两块载入态
  存在、`.gal-skel` 样式存在），防止以后被「顺手删掉」退回生硬等待。
- **验证**：`test_html_integrity` / `test_inline_js`(node --check) /
  `test_template_structure` / `test_webui_contract` 全 OK；`webui_api.py`
  `compileall` 通过。

## v0.18.1 (2026-11-13)

批量补图「预览」报 postMessage 克隆错误：出站参数统一纯化（版本 v0.18.0 -> v0.18.1）。

- **现象（用户）**：工坊 → 角色库 →「批量补图」→ 点「预览」，弹窗报
  `Failed to execute 'postMessage' on 'Window': [object Object] could not be cloned.`，
  预览表格永远是空的；「开始补图」同样受影响。
- **根因**：插件页的桥（`astrbot/dashboard/plugin_page_bridge.js`）把
  `{channel, kind, requestId, action, endpoint, body}` **整包**交给
  `window.parent.postMessage`，而 postMessage 走**结构化克隆**——结构化克隆
  不支持 `Proxy`。`batchPayload()` 直接把 `batchPacks.value` /
  `batchSeries.value` / `batchChars.value` 放进了 body，而 `Vue.ref([]).value`
  是 `reactive()` 代理（数组属于对象，深响应式）。于是 `send()` 里同步抛
  `DataCloneError`，Promise 被 reject，`apiPost` 的 catch 把原始报错弹了出来
  ——请求**根本没发出**，后端 `/batch/preview` 从未被调用（日志无痕）。
  其它调用点（试画台 / 立绘详情）都是现拼的纯对象/`slice()` 出来的普通数组，
  所以只有批量补图这一处暴露。
- **修复（前端 `pages/waifu-console/index.html`）**：
  - 新增 `plain(v, fallback)`：JSON 深拷贝（`JSON.parse(JSON.stringify(v))`），
    把响应式代理转成纯数据。
  - `apiGet` / `apiPost` 的出站参数一律过 `plain()`——从根上封住这一类问题，
    以后新增接口不会再踩；顺带把 `null/undefined` 统一收敛成 `{}`。
  - `batchPayload()` 的三个数组显式 `slice()` 出新数组（双保险 + 语义更清楚）。
- **守卫**：`tests/test_html_integrity.py` 新增三条静态检查（`plain()` 存在、
  `apiGet`/`apiPost` 出站参数经 `plain()` 包裹），防止以后有人绕过统一出口。
- **验证**：`tests/test_inline_js.py`（node --check）、`tests/test_template_structure.py`、
  `tests/test_html_integrity.py` 全通过。

## v0.18.0 (2026-11-13)

作品发现：输入作品名 → websearch(可选增强) + 对话模型起草角色清单 → 勾选入库（待办清单最后一项主功能）（版本 v0.17.0 -> v0.18.0）。

- **需求（用户）**：完成待办清单剩余项——作品发现（作品名 → 核心 websearch_provider → LLM 草稿 → 人工勾选入库）。
- **实现（后端）**：
  - `POST /works/discover {series}`：先探测内部 websearch 工具链（4.29.4 的
    `astr_agent_runtime` 内置工具 `web_search_tavily/bocha/brave/baidu/exa/
    anysearch/serpapi/deepseek`，经 `get_llm_tool_manager().get_tool(name)` 取
    active 的第一个，`tool.call(run_ctx, query=...)` 的 ContextWrapper 用
    SimpleNamespace 桩——工具内部只经 `_get_runtime` 读 event.unified_msg_origin
    与 `get_config(umo)` 的 provider_settings）；websearch 未配置/失败/超时一律
    **降级 LLM-only**（设计文档既定方案，发现功能不依赖它闭环）。随后经
    `prompt_gen._resolve_provider`（提示词 LLM 通道复用）按 system prompt 产出
    JSON 数组，`_extract_json_array` 平衡扫描解析（容错围栏/前后废话/转义引号/
    嵌套数组，独立可测），候选上限 12 位、只收女性角色、tags_en 必填。
  - `POST /works/discover_add {pack, entries}`：`_discover_add_core`（同步 core，
    handler 薄、脱离 quart 可直测）逐条 `normalize_entry` + **跨卷 id 查重**
    + 批量入库 **unverified**——tags 是 AI 草稿，UI 明示「先去试画验证画得像
    不像，再启用抽卡」（未验证条目本就不参与抽卡）。
- **实现（前端）**：作品库工具栏「＋ 作品发现」→ 弹窗（dialog 预设，遵守
  modal slot 纪律：纯 div 布局 / 纯字段插值 / span v-if）：作品名 + 目标卷 →
  「开始发现」→ 候选列表（勾选 + tier/series/tags 展示）→「入库所选（未验证）」
  → 结果提示 + 自动刷新角色库。
- **守卫**：`_extract_json_array`（围栏/转义引号/嵌套数组/无数组）与
  `_discover_add_core`（入库计数/跨卷查重/unverified 落库/坏条目丢弃/卷不存在）
  进 `test_records`；`test_webui_contract` 路由表补 `/works/discover(_add)`。
  websearch 链路依赖真机 API key，真机联调时验证；LLM-only 兜底路径不依赖它。

## v0.17.0 (2026-11-13)

帮助图：`/老婆帮助` 从纯文本升级为品牌粉竖版说明卡（版本 v0.16.0 -> v0.17.0）。

- **需求（用户）**：完成待办清单剩余项——帮助图。
- **实现**：`card.render_help(version, data_dir)` 纯 Pillow 竖版帮助卡（700px 宽，
  高度内容驱动裁剪），复用卡图视觉语言（品牌粉 #d63384 / 等线软体标题 / 圆角
  指令胶囊 / 粉点列表）：三条指令（含别名）+ 五条玩法说明（种子同款、立绘库
  沉淀、卡图徽章、主题立绘、批量补图队列）+ 管理入口尾注，版本号取自
  `metadata.yaml`（`_plugin_version()`，唯一来源不落第二份）。
  `/老婆帮助`（`/waifu帮助`）渲染失败时自动回落原纯文本（帮助不可阻塞）。
  缓存用固定文件名 `data/cache/help.png` 覆盖写（内容随版本变化，防堆积）。
- **守卫**：`python -m compileall` 通过；本机 Pillow 渲染目检（标题/指令卡/
  玩法列表/尾注四区完整、无溢出）。

## v0.16.0 (2026-11-13)

后台批量补图队列：全局/按卷/按作品/按角色自动补立绘（前提筛选 + 主题轮换伪随机 + 任务队列 + 单张超时不卡队）（版本 v0.15.0 -> v0.16.0）。

- **需求（用户）**：做一个自动伪随机生成立绘的后台任务——全局或批量选择某些作品/角色补立绘；前提两条：①存在指定参考图（不存在则跳过）②角色立绘数量不足配置的配额；做成任务队列，每张遵循超时时间，避免一张卡住整体进度；每张随机套一个主题场景（多整点避免主题重复）。即待办清单里的「批量补图队列」。
- **实现（后端，新顶层模块 `batch_fill.py`）**：
  - 纯函数（可独立测）：`content_theme_ids()`（内容主题池，排除 random/tpl_ 模板）、
    `theme_plan(char_id, salt, n)`（伪随机 + **相邻不重复**的主题序列，种子源
    sha256(salt|batch|char_id)，60 张覆盖 ≥6 个主题有守卫）、`pick_candidates`
    （前提筛选：`count < quota` 且 require_ref 时 `draw.has_gen_refs` 为真——
    strategy.ref / gen_refs 文件真实存在，「不存在则跳过」；配置
    `batch_require_ref` 默认开，关闭后 base 直出条目无图也补）、`build_tasks`
    （每角色展开逐张任务并附主题）。
  - `BatchRunner`：插件实例内存态队列（重启即清，面板如实提示），串行逐张；
    单张超时由 `draw.generate_portrait` 内部的 draw_timeout 兜底——超时/失败/
    萌绘未就绪都只记状态继续下一张，绝不卡整体；每张生成前现取
    `next_portrait_seq`（中途有人抽卡/手补也不撞号）；提示词按该张主题生成，
    归档随档记录 prompt + theme（v0.15.0 的详情弹窗直接可见）；停止 =
    当前张完成后不再开始下一张。
  - API：`POST /batch/preview`（dry-run：将补角色清单 + 每张将套用的主题序列
    + 因无参考图跳过的名单）、`POST /batch/start`、`GET|POST /batch/status`
    （进度快照）、`POST /batch/stop`。verified 条目限定，与抽卡同口径。
  - 配置新增 `batch_require_ref`（默认开）。
- **实现（前端）**：角色库工具栏「批量补图」按钮 → 弹窗（dialog 预设）：
  范围四选（全部/按卷/按作品/按角色，多选下拉）→ 预览（角色行显示
  已有/配额 → 补几张 + 主题序列文本）→ 开始/停止 + 进度条 + 逐张状态
  （成功/跳过/失败 + 错误摘要），2s 轮询；队列在后端继续运行可安全离开页面。
- **守卫与教训**：
  - `tests/test_batch_fill.py`：主题轮换（相邻不重复/分布不退化/决定论）、
    前提筛选（require_ref 开关/满额跳过/缺几张补几张）、任务展开、
    BatchRunner 状态机（假 draw/prompt_gen 桩跑真队列：全完成计数、
    随档记录、停止语义 done<total）。
  - `test_webui_contract` 路由表补 4 条 batch 端点；`build_zip.ps1`
    `$includeList` 与 `main.py` 热重载列表同步 batch_fill.py（守卫通过）。
  - **⚠️ 工坊 modal slot 纪律（本版本踩实，写入 docs/设计说明.md）**：
    sandbox iframe + naive Teleport 下，modal slot 内插值/属性表达式调用
    方法（join/map/Math.round）、`<template v-if>`、slot 子树 `:key` 重建，
    都会在数据更新时打断渲染或永久丢内容（全部无 console 警告）——弹窗
    内容一律纯 div 布局 + 纯字段插值 + span v-if，join/map 后端拼好
    （preview 响应新增 `themes_text`/`skipped_text`）或收口 computed
    （`batchPct`）。
  - **⚠️ 冒烟 fixture 教训（v0.13.5 同类）**：桩桥的 batch/status 必须
    模拟真实状态机（idle→running→done）；恒返回 running 会让面板按钮
    全 disabled、点击静默无效，症状与「渲染坏了」一模一样，排障两小时
    才发现是 fixture 问题。复现页（docs/_preview/waifu_smoke/_repro*.html，
    不入库）是本次定位的关键工具。

## v0.15.0 (2026-11-13)

角色详情三连：立绘编号重复根因修复 + 最新在前可排序、立绘随档记录主题/提示词（详情弹窗）、生成源区正方形缩略与选中交互重做（版本 v0.14.0 -> v0.15.0）。

- **现象（用户）**：① 立绘应最新在最前（默认、可排序）；赞成编号排序，但出现重复编号，不清楚为什么；② 生成的立绘应记录对应主题和提示词，点详情按钮可查看；③ 生成源区图片改正方形、点图看大图、选中点底部信息区；选中后页面不要往下跳（「本次已选 1 张生成源。」这行字出现导致布局位移）。
- **根因（编号重复）**：生成时 `seq = count_portraits(角色)`——删除立绘（单删 / 转参考图 / 清空）后计数回退，下一次生成复用已用过的 seq → 编号重复，且同角色同日同 seq 的种子完全相同（种子撞车）。
- **修复（后端）**：
  - `store.next_portrait_seq()` = `MAX(seq)+1` 单调派发，删老行不再复用（删最新行会复用该号但已无行、不产生可见重复）；历史重复行排序按 `created_at, id` 决胜保持稳定。`main.py` 抽卡链 / `_run_job` / `h_job_archive` / 参考图转立绘 / `h_prompt_preview`（预览编号与实出同口径）全部换用；配额判定仍用 count。
  - `portraits` 表补列 `prompt`（可空）/ `theme`（默认空串，老库 `_migrate` ALTER 就地补列）；四条入库路径随档记录：抽卡链（prompt，主题恒为随机）、工坊补图 / 试画（prompt + jobs/start 新增 `theme` 字段下传 `_run_job` → `build_generation_prompt`）、试画后归档（job 内的 prompt/theme）。`/portraits/list` 响应带 `created_at / prompt / theme / strategy`。
- **修复（前端）**：
  - 立绘墙排序收口到 `galItemsView`：默认「最新在前」（seq 降序 + 归档时间决胜，修掉 v0.12.0 反转后重复编号行序错乱），可切「编号正序」；后端升序原样保留（满库取图 `pool_index` 确定性不能动）。
  - 新增「立绘详情」弹窗（dialog 预设）：编号 / 日期 / 画法 / seed 全文 / 归档时间 / 主题标签 / 生成提示词（只读可复制）；v0.15.0 之前的旧行如实提示「未记录」。
  - 生成源区：缩略图改正方形裁切（object-position 偏上保脸）；交互拆分——点图片看大图、点图片下方文字条选中/取消（文字条 hover 高亮）；「本次已选 N 张」提示行并入常驻说明行（选中计数写进文案），选中不再引起任何布局位移（冒烟断言 scrollHeight 差值 = 0）。
- **守卫**：`test_records` 新增 portraits 单调 seq / prompt-theme 落库 / 老库补列断言；桩桥冒烟（排序两种 + 详情弹窗两形态 + 生成源交互零位移 + 点图大图）全过。

## v0.14.0 (2026-11-13)

立绘主题款式大扩充 + 生成立绘弹窗维度 chip 交互化（单独随机 / 选定值锁定 / 删除 / 添加维度）（版本 v0.13.5 -> v0.14.0）。

- **现象（用户）**：① 「款式很少，比如说泳装，为啥每次点击换一版都是连体泳衣，泳衣不应该还有很多种吗，甚至是比基尼也算……其他主题我感觉也是这种情况」；② 生成立绘弹窗里维度摘要区（服装 / 背景与光照 / 姿势动作 / 表情）希望可以独立选择或点击单独随机，「甚至可以删除或者添加颗粒度」。
- **根因（量化实测）**：主题是在维度池里按中文子串筛子集再加权随机的，而子集普遍太小——
  泳装主题服装子集只有 3 项且「连体泳装」独占 46% 权重（所以经常摇中它），「连体竞技泳衣」
  因为叫「泳**衣**」不叫「泳装」根本没进子集；泳装背景子集只有「海边」1 项（永远海边）；
  偶像主题服装子集只有「打歌服」1 项；和风 / 哥特 / 居家各 2 项；职场主题被「西装」「马甲」
  两个宽泛关键词吸进了 2 款 JK 制服；女仆系 5 款没有挂任何主题（只有随机模式能抽到）。
  维度区则是纯展示标签，`prompt/preview` 只有全局 attempt 一个种子扰动。
- **修复（后端）**：
  - `prompt_gen.py` 池大扩充：OUTFITS 41 → 74 款（泳装系 10 款：分体比基尼 / 荷叶边比基尼 /
    运动系比基尼 / 系带比基尼 / 连体裙式泳衣 / 长袖防晒泳衣等；和服系 6、女仆系 5、
    偶像系 5、职场系 8、居家系 6、哥特系 6、婚庆系 7）；BACKGROUNDS 14 → 33 个
    （泳池边 / 水上乐园 / 演唱会舞台 / 教堂彩窗 / 祭典夜市 / 学校天台 / 中式庭院等，
    按主题成组命名）；POSES +6、EXPRESSIONS +5。
  - 主题关键词修正（swimsuit 补「泳衣 / 比基尼 / 纱笼」、office 改用「职业西装 / 通勤 /
    铅笔裙」等专属词排除 JK、campus 补「校服 / 体操服 / 拉拉队」等），并新增
    「女仆 · 咖啡厅」主题（15 → 16 个主题）。
  - 新增纯函数 `apply_dim_state(picks, seed, dim_state, theme)`：维度级 attempts（单独重摇，
    outfit 重摇时配色同种子重抽）/ fixed（锁定为选定短语，en 从池反查、不叠配色）/
    disabled（本轮不提及）/ enabled（把默认沉默的构图 / 体型显式启用且保证非空），
    优先级 disabled > fixed > enabled > attempts。`build_generation_prompt` 增加
    `dim_state` 通道（抽卡主链路不传 = 决定论不变）；面板显式锁定 / 启用的 compose
    在 `force_single_view` 之后生效，可覆盖 v0.13.3 的强制单图（只拦随机命中）。
  - `webui_api.py`：`/prompt/preview` 接受 `dim_state`、响应新增 `dim_control`
    （全量六维 [{dim,label,zh,fixed,off}]，`dims` 旧形状保留给试画台只读展示）；
    新增 `GET /prompt/pools`（各维度池非空短语按权重降序，弹窗首开拉一次）。
    穿搭输入框非空时后端剥离 outfit 的维度控制（override 优先，避免歧义）。
- **修复（前端）**：维度区从静态标签重写为可交互 chip——点值弹下拉（🎲 单独随机一项 /
  从池里选定值并 📌 锁定）、× 移除该维度（本轮提示词不提及）、「＋ 添加维度」把
  构图视图 / 体型或刚移除的维度加回（启用维度保证非空值）；「重新生成」/ 换主题
  重置维度级状态，「换一版」只全局重摇并保留已锁定的维度；穿搭指定时服装 chip
  转静态（仅显示输入框内容）。
- **守卫**：`test_prompt_gen` 新增 `apply_dim_state` 全套断言（锁定 / 重摇不影响其它维度 /
  删除跳过短语列表 / 启用非空 / 优先级 / 非法输入安全 / 重摇配色变化），并加主题子集
  多样性阈值（每个内容主题 outfit 子集 ≥5 款、background ≥4 项、泳装含 ≥3 款比基尼、
  泳装 200 种子摇出 ≥5 种款式、职场子集无 JK 泄漏）；`test_webui_contract` 路由表
  补 `/prompt/pools`。桩桥浏览器冒烟（docs/_preview/waifu_smoke，不入库）实测：
  重摇 / 锁定 / 移除 / 添加 / 重新生成重置 / 穿搭联动全链路通过。

## v0.13.5 (2026-11-13)

修真机「角色详情页立绘只剩标题、图片墙整个没了」（v0.13.2 引入的渲染崩溃）+ 未绑定图片折叠条醒目化（版本 v0.13.4 -> v0.13.5）。

- **现象（用户）**：角色详情页立绘区只剩「立绘 5/5…」标题，图片墙没了（与文件路径无关）。
- **根因**：v0.13.2 把立绘卡 meta 的 seed 改为截断显示时，模板写的是
  `(it.seed || "").slice(0, 8)`——而 `portraits` 表的 `seed` 列是 **INTEGER**，
  数字没有 `.slice`，**每张立绘卡渲染都抛 `TypeError: .slice is not a function`**，
  Vue 渲染中断 → 立绘墙整个消失，只剩 sec-title。本机 mock fixture 的 seed 是
  字符串（历史上照抄了 draw_events 的 seed_hex 形状），所以桩桥回归一直没炸——
  **mock 数据形状与真实库不一致，是这次漏网的根本教训**。
- **修复**：模板改为 `String(it.seed == null ? "" : it.seed).slice(0, 8)`；
  排查了模板里其余 9 处 `.slice`（均为字符串字段）确认无同类隐患。
- **守卫**：`test_webui_contract` 新增断言「立绘卡 seed 截断先 String 化」；
  桩桥 fixture 的 seed 改为数字（对齐真实库形状）后截图回归通过。
- **顺带（用户要求）**：参考图区「未绑定图片」折叠条从一行灰色小字
  （`▸ 展开 · 发现 N 张…`，用户：「好丑」「根本注意不到里面有图」）改为醒目的
  品牌色折叠横条——粉色描边底 + 加粗标题 + 数量徽章 + 旋转箭头，整条可点，
  悬停加深；展开行为不变（默认收起，仍可重新绑定 / 物理删除）。

## v0.13.4 (2026-11-13)

文生图链补传 `custom_size` 尺寸开关——配置宽高在带尺寸开关的新版工作流上真正生效（版本 v0.13.3 -> v0.13.4）。

- **现象（用户）**：「咱们插件可以直接调用改尺寸，传那个参数就可以了」——v0.13.3 只在
  图生图链传了萌绘的 `custom_size` 调用级开关，文生图链（base/lora 直出、抽卡、补一张）
  传了宽高却没传它。
- **根因**：`_base_kwargs` 只塞 `width/height`。萌绘 v7.7.100+ 的
  `comfyui_draw` / `comfyui_img2img` 都带 `custom_size` 参数（`_do_draw` 的
  「本次调用临时覆盖工作流尺寸开关」契约）：绑定了尺寸来源开关
  （ComfySwitchNode + EmptyLatentImage）的新版工作流上，`custom_size=None` 会按
  工作流条目配置（默认关）处理——只传宽高被忽略，出图回落工作流默认尺寸。
- **修复**：`_base_kwargs` 在传宽高的同时显式 `custom_size=True`——配置的
  `draw_width/height` 与多视图自动横/方版（1216×832 / 1024×1024）在所有链路
  （文生图 / 图生图 / 抽卡 / 工坊试画补图）一致生效；旧版萌绘丢弃未知参数并
  WARN、无开关的工作流忽略该请求，均无害。
- **守卫**：`test_draw` 新增「文生图传配置宽高 + 尺寸开关」断言；13 个自检全过。

## v0.13.3 (2026-11-13)

修「以多视图设定稿为源重绘立绘，输出还是多视图」+ 图生图补尺寸传参与改尺寸（版本 v0.13.2 -> v0.13.3）。

- **现象（用户）**：①用多视图设定稿当图生图源生成正常立绘，出图仍是多视图拼接；
  ②正常生成立绘走配置尺寸，但「图生图重绘」没传尺寸、也没法改——输出尺寸跟参考图走。
- **根因（多视图残留，提示词链）**
  1. `COMPOSE` 构图池带约 10% 权重的三/四视图项——图生图编辑模式同样全池随机，
     随机命中时编辑指令直接变成「把构图改为三视图」；且种子决定论让重试也复现同一结果。
  2. `build_meta_prompt` 硬编码「参考图是该角色的官方立绘（单人）」——源其实是
     多视角设定稿时，LLM 写不出「转单图」指令，Qwen 编辑模型强烈复刻输入布局 → 输出仍是拼接稿。
  3. 本地兜底指令只说「输出单人完整竖版立绘」，对编辑类模型约束力不够。
- **修复（提示词）**
  - 图生图编辑模式（非模板主题）`compose` 维度强制单视图（`force_single_view`）：
    编辑指令绝不随机混入三/四视图；想出设定稿请显式选【模板】主题（其 `compose_kw`
    仍会约束该维度，tpl_3view/tpl_4view 行为不变）。
  - `build_local_instruction` 与 `build_meta_prompt`：明确写「若参考图是多视角拼接的
    角色设定稿，只保留其中一个视角（通常是正面），去掉其余视角的拼接」——对单图源无害、
    对多视图源是必需的转换指令；LLM 元提示不再硬编码「源是单人立绘」。
- **修复（尺寸）**
  - `generate_portrait` img2img 分支**默认也传宽高**（配置 `draw_width/height`，
    对齐 16）+ `custom_size=True`（萌绘 v7.7.100+ 尺寸开关）——旧版只有多视图底稿
    才传宽高，普通重绘输出尺寸跟参考图走。多视图底稿自动横/方版（v0.7.3）保持。
  - 新增本次显式尺寸：`effective_entry` 接收 override 的 `width/height`（成对生效、
    单边视为未指定并弹旧值防残留），写入 `strategy` 由 `_strategy_size` 读取；
    优先级 = 本次显式指定 > 多视图自动横/方版 > 配置默认。
  - 工坊两处 img2img 面板（角色详情「生成立绘 · 图生图重绘」、试画台第 1 步）
    新增「宽 / 高（空=配置）」输入（256~4096，步进 16），只对本次生成生效、
    不随「按本次参数保存到角色」固化；无尺寸开关的普通工作流忽略宽高（仍跟参考图），旧版萌绘丢弃未知参数，均无害。
- **守卫**：`test_prompt_gen` 新增 7 项（非多视图指令带转单图条款、tpl_3view 仍并列多视角、
  `force_single_view` 纯函数性、元提示不再硬编码、img2img 非模板主题 60 种子扫描无随机
  多视图、tpl 主题仍出三视图指令）；`test_draw` 新增 8 项（img2img 默认配置宽高 + 尺寸开关、
  多视图提示词自动横版、显式尺寸覆盖、单边/越界不生效、`_strategy_size` 边界、
  override 尺寸写入 strategy）。13 个自检全过。

## v0.13.2 (2026-11-13)

工坊 WebUI 全局 UI 优化一轮：审查实锤的 4 个真 Bug + 十项体验改进 + 用户头像体系（版本 v0.13.1 -> v0.13.2）。

- **审查方式**：通读 `pages/waifu-console/index.html` 全部 4646 行与 `webui_api.py` 相关路由，
  并用桩桥（mock bridge + 全量假数据）在真实浏览器把十个页签、试画三步流、角色详情、
  用户档案、暗色模式逐一渲染截图核查。
- **真 Bug 修复**
  1. **分群绑定页（P1）**：文本框永远空开——后端 `GET /group_pools`（`h_group_pools_get`）
     一直存在但前端从不调用；而 `POST /group_pools` 对空文本不设防，进页面直接点「保存」
     会静默清空全部分群绑定。现在进入页签自动拉取当前绑定，编辑器改为结构化
     （群号输入 + 卷多选 chips，「高级」区保留文本编辑、与列表共用同一份数据），
     保存只收完整行；保存空内容需两段确认（复用 `armDelete`，第一段弹警告 toast）。
  2. **全部筛选下拉的占位语失效**：naive-ui 只对 `null/undefined` 显示 placeholder，
     页面里十余个 select 初始值是 `""`，打开就是空框（试画台「选择要试画的角色」、
     抽签记录 4 个筛选、调试高级区「选择角色」等）。初始值统一改 `null`
     （提交参数处已有 `|| ""` 兜底，行为不变）。
  3. **vendored naive 未配 locale**：生成任务审计筛选显示英文「Please Select」、
     配置页空文本框显示「Please Input」。`n-config-provider` 接上 `naive.zhCN`。
  4. **模板引用了不存在的变量**：立绘空态守卫写的是 `!galLoading`，setup 里叫
     `loadingGal`——真机加载中会闪「还没有立绘」。已改正。
- **UI 优化**
  1. 用户档案「抽签日历」从 7 列 1fr 撑满容器（每格 ~150px、3 个月要滚 ~3000px）
     改为 30px 固定小格子（GitHub 风格），一个月 ~200px 高。
  2. 总览页：标题行删掉与顶部状态栏重复的版本/萌绘状态（一信息一显示）；
     「最近抽签」从裸文本行升级为 头像 + QQ/昵称 + 角色缩略 + 角色色点 + 日期；
     统计卡数字上品牌色（暗色自动换浅粉）。
  3. **头像体系**：新增 `GET /user/avatar` 路由——服务端代理 `q4.qlogo.cn/headimg_dl`
     （q1 端点已死，星语同款通道），spec=100 小图转 data URL，进程内缓存
     （TTL 6h、500 条上限、最旧一半淘汰）；前端按 uid 缓存、批量拉取走裸 bridge
     （失败静默回落首字母色块，绝不为头像弹错误 toast）。落点：用户查询卡、
     抽签记录表、总览最近抽签、用户档案头。
  4. 立绘卡 seed 只显前 8 位（全文挪 tooltip），meta 行回到单行。
  5. 角色库列表视图新增封面缩略列（36×62，点击进大图；无封面回落角色色块首字母）。
  6. 卡片语言全站统一：radius 10、同一灰阶描边，总览 / 统计 / 图表 / 调试卡同款。
  7. 作品库「刷新」并入筛选行与详情头（旧版孤零零占一行）。
  8. 配置页三个分区卡片化、控件宽度统一（选择器与输入框对齐 420px）。
  9. 试画台：未选角色时给引导文案；选完角色左侧出 52px 封面锚点；
     结果页补画法 / 耗时 / attempt 元信息 chips。
  10. 抽签记录「重抽」列从裸 nonce 数字改为「首抽 / 换 N 次」（nonce 0 = 首抽）；
      统计页 kv 表与统计卡对缺失字段兜底「—」（旧版直接渲染 `undefined` / `NaNs`）。
- **性能**：`refreshAll` 由「先串行等 `fetchPools` 再并行其余」改为一层 `Promise.all`
  全并行——每个写操作后的统一刷新少一个串行往返（各 loader 互不依赖，
  `allEntries` 是 computed，meta 到位自动重算）。
- **清理**：删除死代码 `ovLoading`（设了没人读）、`useAsSource`（v0.7.0 起模板只用
  `selectGenSource`）、重复的 `var theme` 声明。
- **守卫**：`test_webui_contract` 的 BINDINGS 新增头像 / 绑定编辑器等 16 个模板名、
  ROUTES 新增 `/user/avatar`；13 个自检脚本全过；桩桥回归截图覆盖全部改动页签
  （浅色 + 暗色）。

## v0.13.1 (2026-11-13)

服装配色独立抽取（旗袍不再永远是黑色）+ 旗袍款式扩充（版本 v0.13.0 -> v0.13.1）。

- **现象（用户）**：「旗袍每次都是黑色的，感觉其他衣服也会有这种问题，而且旗袍
  有很多种类」。
- **根因**：`OUTFITS` 把颜色写死在款式名里——「黑色旗袍」权重 7，另两项旗袍
  不写颜色 → 模型默认回落到经典黑；其它款式（白色婚纱等）同理。主题子集越小
  越明显（`party` 主题只有 3 项旗袍）。
- **修复**
  - 新增独立配色维度 `OUTFIT_COLORS`（黑色 / 白色 / 藏青 / 酒红 / 墨绿 / 浅蓝 /
    香槟金 / 浅粉 / 米白 / 浅紫 / 灰 / 棕 / 正红 + 大权重「不指定」），按种子
    确定性抽取后拼到款名前（`f"{color}{style}"` / `"{color_en}, {style_en}"`）。
    46/102 概率保留款式本来配色，黑色只占约 6%。
  - 用户显式指定穿搭（预览面板「穿搭」输入框）时不叠颜色前缀，按原文照用。
  - 款式池去色：「黑色旗袍」→「旗袍」，「白色婚纱」→「婚纱」，
    「简约白色吊带礼服」→「吊带礼服」，「秀禾服（中式红色婚服）」→「秀禾服」。
  - 旗袍款式 3 → 8 款：旗袍 / 改良短款 / 缎面提花 / 蕾丝无袖 / 长款修身（侧开叉）/
    鱼尾摆改良 / 立领盘扣（双层袖口）/ 配毛披肩。
- **守卫**：`test_prompt_gen` 新增 4 项（配色池 >= 10 色、旗袍主题 300 种子内
  款式 + 配色 >= 8 种、黑色占比 < 40%、显式穿搭不叠颜色前缀）；「维度取自池内」
  与三/四/站姿模板穿搭断言改为「款式部分在池内」。13 个自检全过。

## v0.13.0 (2026-11-13)

三/四/单视图模板文案统一（正/侧/背 + 灰底）+ 服装池扩充（JK 等多款式）
（版本 v0.12.7 -> v0.13.0，新功能系列）。

- **需求（用户）**：
  1. 「三视图模板文案（默认 + 可选）：根据参考图生成这个角色的三视图，包含
     正面、侧面、背面、灰色背景；四视图同理；单图也可以，都加一下」；
  2. 「其他主题为啥服装都是一成不变的，比如 JK 每次都是水手服，JK 有那么多款式」。
- **模板文案**
  - `COMPOSE` 三视图改为「三视图（正面、侧面、背面同框，灰色纯色背景）」、
    四视图改为「四视图（正面、侧面、背面、四分之三侧面同框，灰色纯色背景）」；
    单图项只描述构图（背景交给 background 维度，避免「纯色」与模板灰底打架）。
  - 新增主题 `tpl_single`（单图 · 正面全身 · 灰底）；`tpl_3view` / `tpl_4view`
    背景统一改灰底、标签写明视角与灰底。配合图生图「本次生成源」多选
    （正/侧/背分图）即可按参考图出底稿。
  - 修掉一个会让三视图退化成单图的冲突：图生图指令句尾原先固定「输出单人
    完整竖版立绘」，现在三/四视图时改为「在同一张图内并列展示上述各个视角，
    输出角色设定稿」；LLM 元提示词、Qwen / MOSS 兜底与两套文生图系统提示词
    同步（多视图时写 character sheet / 角色设定稿）。
- **服装池**
  - 根因：`campus` 主题的 `outfit_kw` 只有「水手服」「运动外套」，子集里
    水手服权重 9、运动外套 5 → 六成以上都是水手服。
  - `OUTFITS` 从 16 款扩到 36 款：JK 系新增西装夹克（格纹裙）、针织开衫、
    背带裙、马甲衬衫、白衬衫百褶裙、冬季校服大衣，水手服权重 9→5；
    另补婚纱（吊带礼服 / 秀禾服）、旗袍（短款 / 毛披肩）、泳装（竞技款 /
    外搭衬衫）、和风（振袖）、女仆（咖啡厅 / 和风）、职场（裤装 / 马甲）。
  - 主题子集同步扩容：`campus` 7 个关键词、`kimono`（浴衣 / 和服 / 振袖）、
    `office`（西装 / 毛衣 / 马甲）、`wedding`（婚纱 / 礼服 / 秀禾）。
- **守卫**：`test_prompt_gen` 新增 6 项（三视图文案含正 / 侧 / 背与灰底、
  单图模板存在且构图 / 灰底正确、校园主题 400 种子内 JK 款式 >= 5、
  服装池 >= 28 款、三视图指令不再要求单人竖版）；三视图模板背景断言由
  「纯」改为「灰」。13 个自检全过。

## v0.12.7 (2026-11-13)

未绑定图片区可折叠 + 支持物理删除（版本 v0.12.6 -> v0.12.7）。

- **需求（用户）**：「能折叠一下删除的未绑定的图吗，顺便加一个物理删除」。
- **前端**：角色详情参考图区的「发现 N 张未绑定图片」默认**折叠**（点标题行展开 /
  收起，避免一堆图刷屏）；展开后每张图除「绑定」外新增**物理删除**按钮，
  两段确认（再点一次才真删）。
- **后端**：新端点 `POST /refs/orphan_delete`，三重安全约束——
  1. 路径必须落在 data 目录内的 `refs/` 下（越界 / 立绘路径一律拒绝）；
  2. 必须当前**没有任何角色条目 / 作品封面 / 出卡源引用**它（与 `/refs/orphans`
     同一套判定），仍被引用就报错提示先解绑；
  3. 文件不存在按「已删除」幂等返回，不报错。
  删除成功写一条 `logger.info` 留痕。
- **守卫**：`test_refs_move` 新增 5 项（被引用图拒删、孤儿可删、删后不再出现在
  孤儿列表、越界路径拒绝、非 refs/ 路径拒绝）；契约补 `/refs/orphan_delete`
  与新暴露 `galOrphansOpen` / `deleteOrphan`。13 个自检全过。

## v0.12.6 (2026-11-13)

修复「多图参考生成后参考图消失（变文件丢失卡片）」：传图前先 staging 副本
（版本 v0.12.5 -> v0.12.6）。

- **现象（用户）**：「选择了多张图进行图生图，得到结果之后那几张参考图都没有了，
  刷新也没出现，倒是出现了几张提示文件丢失的卡片」。
- **根因（跨插件）**：萌绘图库归档是「移动转正」语义——
  `image_store.archive_image` 落盘时用 `os.replace(src, dest)` 把源文件**搬进
  萌绘自己的 `refs/YYYY-MM/<sha>.png`**。v0.11.0 把 `data/refs/` 里的原图直接
  传给 `comfyui_img2img`，萌绘归档参考图时就把它们全搬走了：本插件的
  `strategy.refs` 绑定还在、文件没了 → 正是「文件丢失」卡片。单图时代也会中招，
  多图一次丢好几张所以最明显。
- **修复（本插件 · 双保险）**：新增 `draw._stage_refs()`，img2img 传参前先把参考图
  **复制**到 `data_dir/refs_stage/<tmp>/`，交给萌绘的是副本；生成结束
  （成功 / 超时 / 异常）在 `finally` 里清理 staging 目录，并顺手清 >1h 的残留。
  原图从头到尾不动。
- **修复（萌绘 · 根因）**：见 `astrbot_plugin_comfyui_anima v7.8.2`——
  `archive_image(..., keep_src=True)` 只复制不搬源；图生图 / 放大 / 抠图三处
  参考图归档都传 `keep_src=True`。
- **已有丢失的图怎么找回**：文件被萌绘搬到了
  `data/plugin_data/astrbot_plugin_comfyui_anima/refs/<年-月>/<sha>.png`
  （按修改时间找最近几张），复制回本插件 `refs/` 后在工坊「未绑定图片」里
  重新绑定即可。
- **守卫**：`test_draw` 断言改为「交给萌绘的是 staging 副本 + 原参考图仍在
  refs/」；13 个自检全过。

## v0.12.5 (2026-11-13)

修复「生成后参考图消失」：转移按钮加二次确认 + 转回立绘不再物理删原图
（版本 v0.12.4 -> v0.12.5）。

- **现象（用户）**：「我选择参考图生成图完成之后，选择的参考图被删了」。
- **排查结论**：生成链路（`jobs/start → _run_job → generate_portrait`）与萌绘侧
  都不会删除 refs 文件；唯一能删的是「转回立绘 / 转参考图」两个转移按钮——
  它们**单击即移动文件、没有二次确认**，又紧挨着「设为出卡源」和删除按钮，
  生成完成后列表还会重新排序（最新在前），极易点错。
- **修复**
  - 两个转移按钮改为两段确认（`armDelete`），tip 明确「再点一次确认转移」；
  - `_move_ref_to_portrait` **不再删除原 refs 文件**：转移 = 复制进立绘库 + 解绑，
    原图留在 `refs/` 成为「未绑定图片」，误操作可在参考图区一键找回；
    成功提示也说明「原图仍保留在参考图库的『未绑定图片』里」；
  - 两个方向的转移都加 `logger.info` 留痕，便于排查。
- **已丢失的图怎么找回**：误点「转回立绘」时图已复制进 `portraits/<角色>/`，
  去角色详情的**立绘区**能看到，点「→ 参考图」即可转回。
- **守卫**：`test_refs_move` 的 roundtrip 断言改为「原 refs 文件保留 + 出现在
  未绑定图片里」；13 个自检全过。

## v0.12.4 (2026-11-12)

作品详情「添加角色」改为新建角色并预填作品名（版本 v0.12.3 -> v0.12.4）。

- **问题（用户）**：作品详情的「添加角色」变成了「从角色库挑一个」，这不对——
  很多时候角色库里还没有这个角色，要的是给该作品新建角色。
- **修复**：按钮改为打开「新增角色」编辑抽屉，并把 `series` 预填成当前作品名
  （`openNewForWork`）；保存后自动归入该作品。删掉了「从角色库多选移入」的
  弹窗与 `works/add_character` 端点（那会把已有角色从别的作品挪走，不是用户要的）。
- 空态文案改为「点上方『添加角色』新建一个」。
- **守卫**：契约改为 `openNewForWork`，移除 `workAdd*` / `addWorkChars` 与
  `/works/add_character` 路由；13 个自检全过。

## v0.12.3 (2026-11-12)

抽卡失败提示不再向普通用户暴露绘图 / 依赖细节（版本 v0.12.2 -> v0.12.3）。

- **需求（用户）**：「错误提示不行啊，都说不要发送给用户的提示有绘图相关的，
  甚至你还加上了其他插件…… 这是管理员在 webui 和 astrbot 日志能看到，普通用户
  就直接说抽卡失败什么的就可以了」。
- **改动**：`_draw_error_text` 重写——萌绘未安装、超时秒数、异常文本只在
  AstrBot 日志（`logger.warning`）里给出；群里统一回「抽卡失败，请稍后再试」/
  「抽卡超时，请稍后再试」。
- 顺带清理其它面向用户的文案：
  - 没有可抽角色：不再发 `data/.../pools/` 路径与 verified 说明，只回
    「抽卡失败，暂时没有可抽的角色，请稍后再试」，细节进日志；
  - 本群停用：「本群暂未开启抽卡。」（不再提插件配置项）；
  - `/老婆帮助`：去掉萌绘依赖、版本号、data 目录路径，只留用户关心的用法；
  - 卡图渲染 / 重渲染异常：捕获后日志记录 + 回通用失败提示，不再把异常
    抛给用户（之前会变成「处理函数出现异常」）。
- **守卫**：13 个自检全过。

## v0.12.2 (2026-11-12)

抽卡提示语统一到「抽卡」语境，不再描述绘制过程（版本 v0.12.1 -> v0.12.2）。

- **需求（用户）**：「围绕抽卡这块比较好，不要说绘制」。
- **改动**：三个文案池全部改写为抽卡语境，去掉「绘制 / 画师 / 构图 / 上色 /
  卡面」等生图过程措辞：
  - `_SUMMON_LINES`：正在为你抽今日角色 / 抽卡中，正在确认今日这一签 /
    抽卡进行中，完成后会直接发送…
  - `_I2I_LINES`：正在按参考图抽取今日角色 / 基于参考图的抽取进行中…
  - `_QUEUE_LINES`：当前有 N 个抽卡请求在排队 / 轮到你会立即发送…
- 「正在生成中」改为「正在抽卡中」；`_draw_error_text` 三条错误提示改为
  「抽卡出图需要萌绘 / 抽卡出图超时 / 抽卡出图失败」。
- `_conf_schema.json` 配置项改「抽卡过程提示」，hint 同步（「需要现抽一张新卡时…」）。
- **守卫**：13 个自检全过。

## v0.12.1 (2026-11-12)

抽卡过程提示语改为中性表述（版本 v0.12.0 -> v0.12.1）。

- **需求（用户）**：「抽取老婆的提示语改一下，中性一点，现在有点太那个了」。
- **改动**：去掉所有 `♥` 前缀与「画师大大 / 梳妆打扮 / 专属老婆 / 细节控狂喜 /
  召唤阵」这类拟人化、肉麻措辞，统一改成说明「在做什么 + 请稍候」的简洁句子：
  - `_SUMMON_LINES`（6 句）：正在准备 / 绘制今日角色立绘、调整画面与光影…
  - `_I2I_LINES`（3 句）：正在按参考图重绘今日角色…
  - `_QUEUE_LINES`（2 句）：当前有 N 个绘制任务在排队…
- 顺带把其它面向用户的提示语一并中性化：未初始化 / 识别不到账号 / 已抽过 /
  正在生成中 / 角色库为空 / 重抽未开启 / 重抽次数用完 / `老婆帮助` 抬头与说明；
  `_draw_error_text` 三条错误提示改成「请稍后再试」的口吻。
- 指令名 `/今日老婆`、`/换老婆`、`老婆帮助` 保持不变（功能入口不改）。
- `_conf_schema.json` 的「召唤提示」改名「生成过程提示」，hint 同步。
- **守卫**：13 个自检全过（文案无测试锚点，schema 与契约守卫不受影响）。

## v0.12.0 (2026-11-12)

角色详情列表排序与出卡源交互重做 + 作品库筛选 / 加角色 / 启停
（版本 v0.11.0 -> v0.12.0，新功能）。

- **需求（用户）**
  1. 角色详情：后生成的图排最前面（参考图也一样）；卡片右上角「作为图生图源」
     点了没反应，应该点它就指定为出卡图生图源；现在的下拉框全是文件路径看不懂。
  2. 作品库：列表太简陋要筛选；作品详情能添加角色；角色列表能控制启用 / 禁用。
- **角色详情**
  - 立绘与参考图列表改为**最新在前**（`loadGalItems` / `loadGalRefs` 在前端
    反转；后端 `list_portraits` 仍按 seq 升序，满库取图的确定性不受影响）。
  - 「作为图生图源」按钮语义改为**出卡图生图源**：点一下即设
    `strategy.draw_ref`，再点取消；卡片金色描边 + 「出卡源」角标，
    区标题显示「出卡源已指定 / 未指定（抽卡不会走图生图）」。
  - 移除全是路径的 `n-select` 下拉（删掉 `galDrawOpts`），改为一行说明：
    靶心按钮 = 出卡源（单张），「生成立绘 → 图生图重绘」面板里点图 =
    本次生成源（可多选）。
  - `h_refs_list` 新增 `draw_ref_abs`：立绘卡用绝对路径比较才能正确高亮
    （`draw_ref` 本身归一化成相对 data 目录的路径，参考图卡继续用相对比较）。
- **作品库**
  - 列表新增筛选 / 排序：关键词（作品名 / 角色名 / id）、分类、验证状态、
    排序（角色数 / 立绘数 / 作品名），并显示「筛选出 N / 总 M 个作品」。
  - 作品详情新增「添加角色」：弹窗多选角色（显示当前所属作品），新端点
    `/works/add_character` 把角色 `series` 改成当前作品（跨作品即移动）。
  - 角色卡片新增启用 / 停用开关（写 `pools/set_verified`），卡片文案同步
    「启用 / 停用」，空态提示改用「添加角色」。
- **守卫**：`test_webui_contract` 新增 4 项（列表最新在前、出卡源由卡片按钮
  指定、不再有路径下拉、作品库筛选 / 加角色 / 启停存在）+ 路由与暴露清单同步；
  `test_refs_move` 新增 `h_works_add_character` 用例（改 series / 返回原作品 /
  角色不存在报错）。13 个自检全过。

## v0.11.0 (2026-11-12)

参考图多选：角色详情与试画台可一次选多张喂给多图工作流（Qwen 2.1 等）
（版本 v0.10.1 -> v0.11.0，新功能）。

- **需求（用户）**：参考图要做多选——不是指令出卡的出卡源，而是 WebUI 里
  角色详情 / 试画台的参考图选择。有的工作流支持多张图参考（例如同一角色的
  正面 / 侧面 / 背面三张，经 Qwen Image 2.1 之类工作流生成三视图）。
- **语义（与 v0.10.0 出卡源严格分开）**：
  - `strategy.draw_ref`：出卡（`/今日老婆`）专用单图源，**不变**；
  - `strategy.ref`：主参考（旧单图链路），仍兼容；
  - `strategy.gen_refs`：**新增**，本次图生图的多图源（按用户点选顺序），
    只来自角色详情 / 试画台的显式勾选，不碰资料库 `strategy.refs`。
- **后端**
  - `draw.gen_refs()` / `has_gen_refs()`：解析多图源（相对 data 目录 / 绝对
    路径 / URL，失效跳过、去重）；`effective_entry()` 支持 override `refs`
    写入 `gen_refs`，并把首张回填 `ref`（兼容旧链路）；资料库 refs 不受影响。
  - `generate_portrait()` img2img：按 `gen_refs`（无则退回主参考）传
    `image=第一张` + `images=[全部]`；萌绘 < v7.8.1 不认 `images` 时自动
    降级单图重试（TypeError 兜底），不会把出图打挂。
  - `jobs/start` 缺源守卫改用 `has_gen_refs`（多图源也算显式指定）；
    出卡链路显式把 `refs` 收窄成 `[draw_ref]`，绝不混入条目多图源。
- **萌绘契约**：`astrbot_plugin_comfyui_anima v7.8.1` 的 `comfyui_img2img`
  新增 `images` 参数（内部 `_do_draw` 本就支持多张 `init_images`，默认上限 3，
  Qwen 2.1 的 `images.image_N` 逐路注入）。需配套升级萌绘才能多图生效。
- **前端**
  - 角色详情「生成立绘 · 图生图」：墙上的 ⊕ 改为多选（点一次加入、再点移出），
    卡片显示「已选 #N」，面板显示「本次已选 N 张」；override 同时带
    `refs`（全部）与 `ref`（第一张）。
  - 试画台「图生图重绘」：参考图墙同样多选 + 序号；上传 / 拖入自动加入本次
    选择（不覆盖已有）；换角色 / 换画法清空。
  - 文案统一说明「多图工作流（如 Qwen 2.1）可用正 / 侧 / 背多张，顺序即
    图1/图2/图3，多数最多 3 张」，并移除「留空按种子随机选一张」的旧说法。
- **守卫**：`test_draw` 新增 12 项（gen_refs 解析 / 资料库隔离、override refs、
  images 透传 3 张、image=首张、旧版萌绘 TypeError 降级单图重试）；
  13 个自检全过。

## v0.10.1 (2026-11-12)

修复「设了封面还显示旧图 / 很多地方不实时刷新」，补齐全局与各页签刷新入口
（版本 v0.10.0 -> v0.10.1）。

- **现象（用户）**：「设置某张图片为封面，结果一直是原来的，而且好像很多地方都
  缺少刷新按钮操作」。
- **根因（前端数据是十几份互不相干的快照）**
  1. **封面根本没消费后端缩略**：`/pools` 把封面缩略放在响应顶层
     `thumbs` / `cover_paths` 字典里，条目本身只挂了 `cover_path`、**没有
     `thumb`**；而角色卡模板写的是 `v-if="e.thumb"` → 恒 false，永远落到
     首字母占位。`loadAll()` 刷再多次也不会变。
  2. `loadAll()` 只写 `meta`；`setPortraitCover` 只 `loadAll + loadGalItems`，
     **没刷 `works` / `currentWork`**，所以作品列表 `w.cover`、作品详情
     `c.thumb`、作品封面候选 `workCoverCandidates` 全是首屏旧快照。
     `setWorkCover` 提交的 `c.cover_path` 还可能来自那个旧候选，等于把旧封面
     又存了一遍。
  3. `Vue.watch(menu)` 只对 records/stats/users/debug 四个页签懒加载，
     `chars/works/try/gallery/bind/config` 切回去不会重拉。
  4. 多数写操作只刷 0~2 个局部 `load*`（`doTryToRef` 甚至完全不刷、
     `togglePack`/`doToggleVerified` 只改本地对象），其它视图保持旧值。
  5. 后端次要隐患：`_thumb_cached` 只按 mtime 失效（图片原地覆盖且 mtime
     精度不足时会命中旧 data URL），`h_works_set_cover` 也没像
     `h_set_cover` 那样清缩略缓存。
- **修复**
  - `allEntries` 改为把响应顶层 `thumbs` / `cover_paths` 合并进每个条目
    （`thumb` + `cover_path`），角色卡封面终于读得到后端算好的图。
  - 新增统一入口 `refreshAll(opts)`：`loadAll + loadWorks + loadGallery +
    loadGalRefs + loadTryRefs + loadDrawerRefs + loadOverview`，并重挂
    `currentWork`（按 series 找新数组元素，封面候选不再陈旧）；
    `{full:true}` 额外刷统计/记录/用户/调试/筛选项/工作流，
    `{config:true}` 才重置配置表单（默认绝不覆盖正在编辑的输入）。
  - 15 处写操作的 `await loadAll()` 统一换成 `await refreshAll()`；
    另补 `togglePack`、`doToggleVerified`、`bindAndReloadRefs`、
    `unbindDrawerRef`、`deleteTryRef`、`doTryToRef`、`setWorkCover`、
    `doArchive`、`doDetailGenerate` 回调、`doDeletePortrait`、
    `movePortraitToRef`、`refreshAfterDebug`、`saveConfig`、`doSaveBind`。
  - `Vue.watch(menu)` 补 overview/chars/works/try/gallery/bind/config 分支。
  - 界面：顶栏新增「刷新全部」；overview / chars / gallery 的刷新改绑
    `refreshAll`；works / try / 分群绑定 / 配置页内各补「刷新」按钮
    （配置页文案注明「丢弃未保存修改」）。
  - 后端：`_thumb_cached` 缓存 stamp 改为 `(mtime, size)`；`h_works_set_cover`
    补 `_THUMB_CACHE.clear()`，与 `h_set_cover` 对称。
- **守卫**：`test_webui_contract.py` 新增 9 项——`allEntries` 必须合并
  thumbs/cover_paths、`refreshAll` 必须覆盖主要快照、7 个关键写操作
  （setPortraitCover / setWorkCover / doArchive / doTryToRef /
  doDeletePortrait / movePortraitToRef / moveRefToPortrait）函数体内必须有
  `refreshAll(`、切页签必须补 chars/works/try/bind/config。13 个自检全过；
  `docs/设计说明.md` 补第 17 条决策。

## v0.10.0 (2026-11-12)

总览页（第一栏）+ 刷新停在上次页签 + 出卡图生图源与参考图列表解耦
（版本 v0.9.10 -> v0.10.0，新功能系列）。

- **需求（用户三点）**：①「不希望刷新页面就跳转得到第一个页面」；②「加一个总览
  页面，放到第一栏」；③「参考图虽然有很多，但是我没指定图生图参考图就不能私自
  用参考图列表里面的，这个图生图生成老婆的参考图和参考图列表有点不太一样」。
- **根因**
  1. 页签记忆其实早就有（`/ui_state` 落 `data_dir/ui_state.json`，切页 POST、
     挂载 GET 恢复），但前端 `restoreUiMenu` 写的是 `res.data.menu`。桥 SDK 已经
     把 `{status,data}` 信封解包、返回的就是 data 本身——`res.data` 恒为
     undefined，恢复分支永远不命中，于是每次刷新都落在默认第一页。写盘一直
     是好的，只是读不出来。
  2. 图生图源语义混淆：旧 `generate_portrait` 取图顺序是「主参考
     `strategy.ref` → 按种子从 `strategy.refs` 随机选一张」，`has_template_ref`
     也把 `refs` 算作「有模板图」。于是角色只要往参考图库塞过图，即使管理员
     没指定任何图生图参考图，抽卡规划也会命中 `generate_i2i`、播「照着官方图
     精心重绘」、并从列表里随便挑一张重绘。
- **修复 · 路由与总览**
  - `restoreUiMenu` 改读 `res.menu`（兼容 `res.data.menu`）；`setMenu` 与恢复
     成功时都会刷新总览数据。
  - 新增「总览」页签放第一栏并设为默认；后端 `_UI_MENUS` /
     `h_ui_state_get` 默认值、`test_webui_contract` 页签数量守卫同步。
  - 新端点 `/overview` 聚合只读数据：版本 / 萌绘状态 / 配额 / 出图方式、
     角色数与已验证数 / 卷数、立绘总数与满配额角色数、参考图绑定数与待找回
     孤儿数、已指定出卡源角色数、今日与累计抽卡、最近 5 条抽签；前端四张
     数字卡 + 出卡源状态卡 + 最近抽签 + 快捷入口，并提示「画法为图生图但
     没指定出卡源」的角色会回退文生图。
- **修复 · 出卡图生图源独立**
  - 新增 `strategy.draw_ref`（`/今日老婆` 专用，必须在工坊显式指定），与
     `strategy.ref`（主参考，试画 / 条目画法用）、`strategy.refs`（资料库）
     三者彻底分开。`h_refs_list` 回传 `draw_ref`，角色详情参考图区新增
     「出卡图生图源」下拉（可清空 = 不指定），新端点 `/refs/set_draw_source`
     只改这一个字段。
  - 抽卡规划 `plan_source` 的 `has_ref` 改为 `draw.has_draw_source()`，
     只认 `draw_ref`；命中 `generate_i2i` 时 `_produce` 把该路径注入 `ref`
     再临时转 img2img（顺带保留条目级 `img2img_workflow`），工坊「模拟抽签」
     同口径。**没指定就完全不走图生图**：不播图生图台词、不转换画法。
  - `generate_portrait` 删掉「从 refs 按种子随机取图」兜底，只认显式
     `strategy.ref`；条目画法写着 img2img 却没指定源时回退文生图（不报错、
     不私自取图）。试画 / 补图守卫同步改为只认显式源，错误文案提示
     「先指定一张，不会自动取参考图列表里的图」。
  - 解绑 / 转回立绘 / 引用探测 / 保活路径改写 / 孤儿扫描全部带上
     `draw_ref`，避免出卡源变死链、或被引用的文件被误判成孤儿。
  - `_conf_schema.json` 两处 hint 改成「只对显式指定出卡源的角色生效」。
- **守卫**：`test_draw` 图生图源一节重写（refs 不算显式指定、出卡源解析、
     没指定源回退 `comfyui_draw` 且不传 `image`、显式源才走 img2img）；
     `test_refs_move` 新增出卡源设置 / 取消 / 解绑清理 / 孤儿排除；
     `test_webui_contract` 页签 10 项且首项 overview、新路由与新暴露变量。
     13 个自检全过；`docs/设计说明.md` 补第 15、16 条决策。

## v0.9.10 (2026-11-12)

排查「图片自己不见了」：修掉三条静默丢图路径 + 未绑定图片找回
（版本 v0.9.9 -> v0.9.10）。

- **现象（用户）**：「有些图片不见了，包括立绘和参考图，不知道咋消失了，我也没删呀」。
- **根因（代码全链路排查，按可能性排序）**：
  1. **编辑角色点保存清空参考图绑定（主因）**：工坊 `formToEntry()` 会重建
     `strategy`（只带 type / loras / ref / denoise / img2img_workflow），既不带
     `strategy.refs`（参考图库）也不带 `cover`；`h_save_entry` 又是整体替换
     `entries[i] = normalized`。于是改个名字 / 标签 / 验证状态点保存，该角色
     全部参考图绑定、主参考、封面就没了。**文件仍在 `data/refs/`，只是没有任何
     列表还引用它们**——完全符合「没删却不见了」。
  2. **立绘归档同名覆盖**：`draw.archive_portrait` 文件名只由
     `(date, seq, seed%100000)` 决定，`copy2` 前不检查目标是否已存在；删过立绘
     行后 `seq` 会被复用、抽卡与工坊补图同日也容易撞名 → 旧图被新图静默覆盖，
     或两行 DB 指向同一文件，删一行另一行变「文件丢失」。
  3. **试画台删参考图误伤共用文件**：`/refs/unbind` 前端传 `delete_file: true`，
     旧实现只按精确字符串解绑、删文件前不做跨角色引用探测 → 同一张
     `refs/xxx.png` 被多角色共用时，删一次别的角色就变死链。
  4. 非 bug 但容易误会：删除角色条目会连 `refs` 绑定一起从卷里移除（文件不删）；
     调试页「清空老婆立绘库 / 重试今日老婆立绘」确实会删立绘文件 + 行（两段确认）；
     启动时只清 `cards/`（90 天）与 `try_cache/`（7 天），**不碰 `portraits/`
     与 `refs/`**，但试画成品没手动归档的话 7 天后大图会失效。所有图片都在
     `StarTools.get_data_dir()` 下，插件升级时 `remove_dir` 安装目录不会删图。
- **修复**
  - `pool.merge_saved_entry`（新纯函数）+ `h_save_entry`：编辑保存改成
    「只覆盖表单实际提交的字段」，`strategy` 用 `update` 而非整体替换，
    `refs` / 主参考 / `cover` / 扩展字段全部保留；切换画法时残留的
    ref / loras / denoise 对当前画法无副作用，切回来还能继续用。
  - `draw.archive_portrait`：目标已存在时按内容比对——相同则复用路径，
    不同则追加内容哈希另起文件名，绝不覆盖旧立绘。
  - `h_refs_unbind`：解绑改走 `_norm_ref` 归一比较（兼容绝对 / 相对两种写法），
    `delete_file` 前用 `_path_is_referenced` 探测其它角色与作品封面，
    仍有引用就只解绑、不删文件。
  - **找回**：新端点 `/refs/orphans` 扫描 `data/refs/` 下没有任何条目引用的
    图片；工坊角色详情「参考图」区自动显示「发现 N 张未绑定图片」，缩略图 +
    「绑定到本角色」一键恢复（文件本身不记归属，需人工选对角色）。
- **守卫**：`test_pool.py` +8（编辑保存保留 refs / 主参考 / 封面 / 扩展字段、
  改名生效、原条目不变）、`test_draw.py` +2（同名不覆盖、同内容复用）、
  `test_refs_move.py` 新增 3 组（真文件 + 真 SQLite 跑 `h_save_entry`、
  共用图解绑保护、孤儿扫描与重绑）、`test_webui_contract.py` 契约清单同步
  新绑定与路由。13 个自检全过。

## v0.9.9 (2026-11-12)

修复「没绑图生图源却播图生图台词 + waifu_cmd 解包崩溃」，卡片版式 v3
（宽边框 / 标题胶囊 / 底部布局）（版本 v0.9.8 -> v0.9.9）。

- **现象（用户）**：`/今日老婆` 报「在调用插件 astrbot_plugin_moe_waifu 的处理函数
  waifu_cmd 时出现异常：not enough values to unpack (expected 4, got 3)」；
  全局明明没有角色指定图生图源，却先收到「正在照着官方图精心重绘你的老婆，
  细节控狂喜……」。另外左上角「今日老婆」胶囊样式丑、边框几乎看不见；
  名字下方的黄色强调条贴着名字像下划线，作品名与名字挤在一起。
- **根因（三处串成一条链）**：
  1. `webui_api._copy_into_refs` / 立绘转参考图会把 `refs/xxx.png` 这种**相对 data
     目录**的路径写进 `strategy.refs`，而 `draw.pick_ref` 用 `Path(p).exists()`
     按**进程 CWD** 判断——AstrBot 里永远找不到；参考图文件被清掉后同理。
  2. `draw.has_template_ref` 只查「字符串非空」，上面这些失效 / 相对路径被当成
     「已绑模板图」→ `plan_source` 决策 `generate_i2i` → `_summon_line` 播图生图
     台词 → `_produce` 用 `effective_entry` 把 base 条目临时转成 img2img 画法。
  3. `generate_portrait` 的「img2img 无可用参考图」分支
     `return None, "error", (...)` **只有 3 个元素**，而调用方是
     `raw_src, status, err, dur = await ...` → 解包抛异常，AstrBot 把整个 handler
     标成 waifu_cmd 出错。
- **修复（后端）**
  - `draw.py` 新增 `_ref_path` / `usable_refs`：统一把 ref / refs 解析成绝对路径或
    URL，相对路径按 `cfg["data_dir"]` 解析、失效文件直接过滤；`has_template_ref`
    改为「文件真实存在 / URL」判定，`pick_ref` 与出图共用同一份口径。
    `main._draw_cfg()` 注入 `data_dir`，`_produce`、工坊「模拟抽签」与
    `jobs/start` 的缺图守卫全部改用新判定；`_produce` 另加一层二次确认，
    规划后参考图失效就回退普通生成，不再播误导台词、不临时转画法。
  - `generate_portrait` 缺参考图分支补齐第 4 个元素（`0`），docstring 写死
    「所有分支必须返回 4 元组」的约束；错误文案改成「文件不存在或已被清理」，
    直接告诉用户去工坊重新上传或改回文生图。
- **修复（卡片 · `card.py` 版式 v3）**
  - 档位色宽边框：`_frame_layers` 用环带 mask + 纵向渐变（上亮下深）做 14px
    S/A/B/C 专属色边框，叠高斯泛光与内侧高光环；无档位回落角色应援色。
    圆角 26→30，半透明层一律 `Image.alpha_composite` 真混合，最后统一裁圆角。
  - 标题胶囊重做：档位色描边 + 柔光（独立模糊层）+ 左侧档位色圆点，去掉原来
    右挂的小黄点；右上角档位徽章同步内移避让宽边框。
  - 布局：底部起始 36→52 留白、各行间距统一；黄色强调条从「紧贴名字的粗短条」
    改成独立细分隔线并拉开 28px，名字左侧加档位色竖条、作品名改带色点的眉标
    并与名字拉开 16px；底部遮罩 620→680px 且再压深一档，文字不压在人物轮廓上。
- **守卫**：`test_draw.py` 的 `has_template_ref` 一节重写为 13 项（相对 data 路径 /
  URL / 失效文件、`pick_ref` 解析、img2img 缺图恒返回 4 元组、相对参考图确实以
  绝对路径交给萌绘）；`test_card.py` 新增 3 项（S/A/B/C 边框颜色互不相同、
  边框确实覆盖边缘、圆角外透明）。13 个自检脚本全过，四档位卡片实渲染目视通过。

## v0.9.8 (2026-11-12)

修复工坊「分群绑定」页签点一次多一份表单、内容泄漏到其它页签的复发 bug
（版本 v0.9.7 -> v0.9.8）。

- **现象（用户）**：老问题又出现了——分群绑定页面点一次就多一个绑定的框和
  保存按钮，而且其它页签也能看到。
- **根因（jsdom 装载真页面 + 桩桥实证复现）**：页面主容器是 naive 的
  `<n-space vertical>`，而 vendored naive-ui 的 `Space` 组件渲染时给每个槽
  子元素包一层 `div` 且 **key 全部是字面量 1**——页签 `v-if` 切换时槽 children
  数组变化，keyed diff 全部撞同一个 key → 错位补丁 → 旧节点残留、新节点多插：
  实测旧页面第一次进「分群绑定」就渲染出 2 份表单，切到其它页签残留 1 份，
  与用户描述完全一致；v0.2.1 当时只把 `<template v-if>` 换成了 `<div v-if>`
  （缓解但没铲掉机制），v0.9.0 四页签扩充后子元素更多，复发。
- **修复**：页面主容器（`page-scroll` 下）与角色编辑抽屉表单容器从
  `<n-space vertical>` 换成普通 `<div class="stack">`（v0.5.10 的间距工具类，
  `.stack > * + *` 12px 间距），彻底铲掉机制；**带 v-if 切换的容器一律不要用
  n-space** 已写进模板纪律注释。
- **守卫**：`test_template_structure.py` 新增 3 条——页面主容器不是 n-space、
  用 div.stack、编辑抽屉表单容器不是 n-space；复现脚本（jsdom + 桩桥）验证
  修复前后行为：旧版副本 2 且跨页残留，新版恒为 1 且零泄漏。

## v0.9.7 (2026-11-12)

卡片版式 v2：档位可视化（S/A/B 各有专属徽章与配色）、去掉分类与档位文字、
字体换软润的等线、印象语按字数自适应字号（版本 v0.9.6 -> v0.9.7）。

- **现象（用户）**：卡片最大的问题是不好看；既然有 S/A/B/C 档位，不同档位的
  卡片也应该不一样；排版有问题；分类不用展示、S/A/B/C 等级也不用展示文字、
  字体用软润点的；印象语很长时应该按字数改变文字大小。
- **档位可视化（不写字）**：右上角档位徽章——S=金色五角星 / A=紫色菱形 /
  B=蓝色圆环 / C=灰色圆点（`card._tier_emblem`，纯几何绘制不依赖字形），
  带柔光底；档位色同时用于卡片内描边、名字下的强调条、统计行圆点与标题胶囊
  圆点——不同档位一眼能分辨；未设档位时回落角色应援色提亮 + 细白描边。
- **排版精简**：分类徽章（动漫/游戏等）整列移除；档位文字徽章移除（换星/菱/环
  点徽章）；底部块自下而上收成「日期+重抽标 → 统计行 → 印象语 → 档位色强调条
  → 名字 → 作品」五层，去掉了游离的玻璃胶囊行；底部渐变加深一档、覆盖到
  620px，长文案对比更好。
- **字体**：名字改等线 Bold（Dengb，比楷体软润现代，回落幼圆/雅黑粗/楷体）；
  印象语改等线（Deng）；统计/日期仍雅黑；字体不打包、多级查找不变。
- **印象语自适应字号**：`_quote_layout` 按字数分四档——≤16 字 30 号两行、
  ≤26 字 27 号两行、≤42 字 24 号三行、更长 21 号三行放不下打省略号；
  长句实测三行不溢出不重叠。
- **守卫**：`test_card.py` 全过（尺寸 / 无图拒绝 / cover-fit / 折行）；
  四档位 + 长句卡片渲染实测通过。

## v0.9.6 (2026-11-12)

出图方式规划：立绘库取图 / 图生图模板生成可按概率混合（或各选其一），生图加串行
队列与随机友好提示（版本 v0.9.5 -> v0.9.6）。

- **需求（用户）**：抽今日老婆时按概率分成两种出图情况——①从立绘库取图、
  ②用指定的图生图模板图生成；没绑模板图就不考虑②；可配置只用①或只用②
  （②没图回退①）。另外文生图不确定性太大（不是所有角色都有 LoRA），图生图
  更稳但更慢，所以要有队列和不那么干巴巴的等待提示。
- **新功能 · 出图方式规划（`draw.plan_source` 纯函数 + 新配置两项）**
  - `gen_source_mode`（默认 `mix`）：`mix` 按种子概率在「立绘库取图」与「图生图
    模板生成」间分配；`pool` 只从立绘库取图（库存空才按角色画法生成，老链路）；
    `img2img` 只用模板图生图（没绑模板图回退取库，库存也空回退老链路）；
  - `img2img_prob`（默认 50）：mix 模式命中图生图的百分比，只对绑定了模板参考图
    （`strategy.ref` / `refs`）的角色生效；
  - 概率判定走签种子（`sub_int(seed, "genmode", 100)`）——同一签恒定，重试不漂移；
  - 满配额仍一律取库存（不浪费算力）；`generate_i2i` 产出照常归档进立绘库，
    配额照常增长；base/lora 条目命中图生图时经 `effective_entry` 临时转 img2img
    画法（沿用角色绑定参考图），不做无图降级；
  - 决策链全程决定论：工坊「模拟抽签」同步 `plan_source`，预览与真实一致；
    记录/流水/统计新增决策值 `generate_i2i`（前端标签「图生图模板生成」）。
- **新功能 · 生图串行队列 + 随机友好提示（`main.py`）**
  - `_gen_lock` 串行化萌绘调用：多人同时召唤逐张画，防把后端打爆；提示词生成
    不占槽（本地/LLM 的活，不堵队列）；
  - 召唤过程提示改为随机文案池（普通生成 6 句 / 图生图模板 3 句专属），排队时
    明说「前面还有 N 位召唤在排队」——不再是一句干巴巴的「正在召唤」。
- **守卫**：`test_draw.py` 新增 18 项（`has_template_ref` 5 + `plan_source` 13，
  覆盖三模式、回退链、概率钳制与非法 mode）；全部自检通过。

## v0.9.5 (2026-11-12)

印象语多条 + LLM 补写；清签重置真正「重置」（扣计数 + 种子重派，不再抽回同一个人）
（版本 v0.9.4 -> v0.9.5）。

- **现象（用户）**：①印象语想多搞几条随机显示，最好能用 LLM 生成；②工坊「重置
  （删除今日记录）」应该把今天记录和抽到的次数也减掉；③重置之后再用指令，抽到的
  老婆跟之前一模一样——「难不成种子一直不变？这做法不对吧」。
- **根因（③）**：种子决定论 `seed = SHA-256(日期|QQ|salt|nonce)` 里没有「重置」
  这个维度。清签只是删行，下次首抽 nonce 仍是 0，同一天同人种子恒定 → 必然抽回
  同一个人。这是设计层面的口径问题（用户明确判定不对），不是实现 bug。
- **修复 · 重置轮次 epoch 入种子（`store.py` / `pool.py` / `main.py` / `webui_api.py`）**
  - 新表 `user_epochs(user_id, epoch)`；`store.clear_draws` 删签后对受影响用户
    epoch +1；`pool.derive_seed` 增加 `epoch` 参数（默认 0，与旧调用完全兼容）。
  - `/今日老婆` 首抽、`/换老婆`、强制换签重派、模拟抽签全部带当前 epoch——
    每清一次签，种子整体重派，重置后再抽换个人（决定论保留：同一轮次内仍恒定）。
  - 清签 handler 返回 `users_reset`，前端两处成功提示补「统计次数已同步扣减、
    种子已重派」。
- **修复 · 清签同步扣减计数（`store.clear_draws`）**
  - 按 `draw_events` 流水逐 (user_id, char_id) 扣回 `user_char_counts`、逐 char_id
    扣回 `char_stats`（流水与 bump 一一对应，换老婆来回换人的场景也扣得准）；
  - 扣到 0 的计数行直接删除；`char_stats.last_date` 从剩余 draws 重算。
- **新功能 · 印象语多条 + 按签随机（`pool.py` / `card.py` 调用侧）**
  - 条目新增 `quotes` 列表（旧 `quote` 单条字段完全兼容，归一化时并入列表首位）；
  - `pool.pick_quote(entry, seed)`：按签种子确定性选一句——同一签恒定，
    换老婆/重置重派种子后句子跟着变；
  - 出卡全链路（`_produce` / 已有签重渲染 / 工坊「重渲染卡片」）都按落库的
    `seed_hex` 选句，口径一致。
- **新功能 · LLM 补写印象语（`webui_api.py` 新路由 `POST /quote_gen` + 前端）**
  - 工坊角色表单里印象语改成多行输入（每行一句），旁边新增「AI 补写印象语」
    按钮：按角色名/作品/tags 调所配对话模型（走 `prompt_llm_provider` /
    `prompt_llm_timeout` 配置）生成 5 句，去重后追加进表单，人工删改再保存；
  - 试画参数固化（adoptTryParams）保存时保留 `quotes` 列表不丢。
- **守卫**：新增 `tests/test_reset_epoch.py` 18 项（epoch 派生 / quotes 归一化与
  pick_quote 恒定 / 清签扣减计数与 epoch 重派、重复清签幂等）；全部 13 个自检通过。

## v0.9.4 (2026-11-12)

修复调试「强制换签」抽出来还是同一个人的 bug，卡片版式整体翻新（版本 v0.9.3 -> v0.9.4）。

- **现象（用户）**：①调试重置后反复抽 `/今日老婆`，每次都是同一个人，而且立绘
  库一直攒不满；②老婆卡片不太美观，希望调整。
- **根因（同一个人）**：两层原因叠加——
  - 「清抽取签」重置后再抽必然同一个人，这是种子决定论的设计（`seed =
    SHA-256(日期|QQ|salt|nonce)`，同一天同一人 nonce=0 恒定），不算 bug，
    调试换人本应走「强制换签」；
  - 但「强制换签」自己也是坏的：`store.force_reroll` 只把 nonce+1 并清卡图，
    **不改签里的 char_id**；而 `/今日老婆` 对已有签的处理是「重渲染旧角色卡」，
    不会按新 nonce 重新选人 → 换签后抽出来还是原来那个人（docstring 说
    「下次抽取出新角色」，实际不成立）。
- **修复 · 强制换签真正换人（`webui_api.py` / `store.py` / `main.py`）**
  - `h_debug_force_reroll`：nonce+1 后按新种子真正重算 char_id 并经新增的
    `store.update_draw_char` 刷新签行（char_name/series/seed_hex 快照一并更新，
    portrait_file/decision 清空）；候选集沿用该签当时的 group_id（群绑定口径
    一致）；候选为空时保留旧角色只加 nonce；返回体新增 `reassigned` 字段。
  - `main.py` 已有签分支：底图不可用（立绘库被清 / 强制换签换了角色）时不再报
    「明天再来吧」，而是按当前 nonce 走完整产出流程重出（出图/取库存 → 落库 →
    渲染）——换到新角色会真正触发生图，立绘库才能攒起来。
- **卡片版式翻新（`card.py`，纯 Pillow）**
  - 圆角卡片 + 细白内描边；顶部新增轻微压暗渐变，亮色立绘上标题也可读；
  - 标题「今日老婆」改深色玻璃胶囊（白字 + 角色色圆点点缀）；
  - 分类徽章改玻璃描边样式；tier 徽章改档位实色（S 金 / A 紫 / B 蓝 / C 灰，
    未列出档位随角色色，亮底深字暗底白字）；
  - 名字与徽章之间加角色应援色强调条；统计行前加角色色小圆点；
  - 底部渐变加深一档（白字对比更好）、行距微调；重抽标改玻璃描边胶囊。
- **立绘攒不满的说明**：立绘库每角色每天最多新增 1 张（当天已生成过就整日复用），
  攒满配额（默认 5 张）需要 5 个不同日期各抽到她；同一天反复重置/换签同一角色
  不会涨库存——这是「同款共享同图」的设计而非 bug。
- **守卫**：`tests/test_card.py` 全过（尺寸 / 无图拒绝 / cover-fit / 折行不变）。

## v0.9.3 (2026-11-12)

时间显示本地化，群号抽取范围说清并自动联动（版本 v0.9.2 -> v0.9.3）。

- **现象（用户）**：①「现在每个页面都有输入群号的组件，关键词：只在「该群绑定卷 ∩
  verified」里抽」——群号组件散在各页、规则没说清、还得手输；模拟抽签的群号与
  状态查询查到的 QQ 完全不联动；②「时间格式不太对，现在咋是这样呢：
  `2026-11-12T04:36:28Z` 正常一点」。
- **根因**：
  - 时间：库里 `created_at` / `updated_at` 是 `_now()` 生成的 UTC ISO（`...Z`），
    模板里 9 处直接裸显，既不好读又比本地时间早 8 小时。
  - 群号：`pool.candidates_for` 的规则本来就是「启用卷 ∩（群绑定卷）∩ verified」，
    但 UI 上没有任何一处把生效范围说清楚；更关键的是上一版 `loadDebugState()`
    只同步了 uid / 角色，没同步 `group_id`——查完状态去做模拟抽签，群号留空会按
    **全部启用卷**算候选，和真实抽签的结果对不上（这是正确性 bug，不只是文案）。
- **修复 · 时间（前端 + `h_config_get`）**
  - 新增 `fmtTime()`：用 `Intl.DateTimeFormat` 按插件配置的 `timezone` 把 UTC ISO
    转成 `YYYY-MM-DD HH:mm:ss`；时区非法时回落浏览器本地时间；解析不了的原样返回。
  - 模板 9 处时间字段（抽签流水 / 生成任务 / 操作审计 / 用户档案流水 / 详情抽屉
    的创建与更新）全部改走 `fmtTime`；`h_config_get` 返回 `timezone`，`loadConfig()`
    写入 `cfgTimezone`（响应式，改配置后时间显示跟着变）。
- **修复 · 群号（前端 + `_debug_simulate_core`）**
  - `loadDebugState()` 现在把今日签的 `group_id` 同步进模拟抽签，保证预览与真实
    抽取用同一个候选集；调试状态 kv 增加「群 / 平台」一行。
  - `_debug_simulate_core` 返回 `scope`：`group_packs`（群绑定卷，null = 全部启用卷）、
    `enabled_packs`（实际参与的启用卷）、`allow_unverified`；前端 `simScopeText`
    把「群 → 绑定卷 ∩ verified → 候选 N 位」直接显示在结果卡上。
  - 抽签记录筛选区与模拟抽签区统一标注「只在「该群绑定卷 ∩ verified」里抽；
    留空 / 私聊 = 全部启用卷」，与分群绑定页的口径一致。
  - `h_config_get` 返回 `bound_groups`（从 `group_pools` 解析出的已绑定群号），
    模拟抽签区显示「已绑定群」标签，点一下即填入——不用再手打群号。
  - `saveConfig` / `doSaveBind` 保存后重新拉 `/config`，时区与已绑定群标签即时刷新，
    不用刷新页面。
- **守卫**：`test_records.py` 新增 3 项真逻辑断言（scope 字段、绑定群限定到指定卷、
  未列出群回落全部启用卷）；`test_webui_contract.py` 新增 8 条静态约束
  （时间字段不再裸显、时区来自配置、群规则至少 3 处统一提示、已绑定群可一键填入、
  查状态自动带出群号、模拟结果返回 scope），并把 4 个新变量纳入暴露清单。
  全部 12 个自检 + 模板真编译 + compileall 通过。
- 文档：`README.md` 补时间/群号说明，`docs/设计说明.md` 补第 14 条决策。

## v0.9.2 (2026-11-12)

调试工具改成星语式「查状态 → 才出现操作按钮」（版本 v0.9.1 -> v0.9.2）。

- **现象（用户）**：调试页输入 QQ 号查完状态，下面的重置按钮还是常驻的一堆
  独立输入框，得把 QQ 号 / 日期 / 角色再填一遍；星语是查到状态后，操作按钮
  直接挂在「今日签」卡里、自动对当前 uid 生效。
- **根因**：v0.9.0 只是把 v0.8.0 的四项调试动作原样搬进新页签，它们的参数
  （`dbgUid` / `dbgDate` / `dbgChar`）与状态查询的 `dbgStateUid` 完全不相干，
  页面也从不根据「有没有查过状态」来决定显隐。
- **修复（前端 · `pages/waifu-console/index.html`）**
  - 新增「今日签操作 · {{ uid }}」卡，`v-if="dbgState"`：只有查到状态才出现，
    标题直接显示 QQ 与日期；五个按钮全部自动带上当前 QQ、今天、今日老婆的
    角色 id，不用再填任何参数，且沿用 `armDelete` 两段确认：
    **强制换签（换种子）**、**重置（删除今日记录）**、**重绘卡片**、
    **重试今日老婆立绘**、**清空老婆立绘库**。
    今天没抽时角色相关的按钮禁用并给出说明；「重置」仍可用（只删今日一条，
    连带卡图与当天流水，历史记录不动）。
  - `doQuickAction(kind)` 统一分发五个动作，成功后清 armed 并走
    `refreshAfterDebug()`（状态、抽签记录、统计、筛选下拉、审计一起刷新），
    与星语 `act() → loadState(true)` 的闭环一致。
  - `loadDebugState()` 现在把查到的 uid 同步进模拟抽签、重渲染、以及高级区的
    输入框，今日老婆的角色也预填进两个角色下拉——查一次，全页上下文一致。
  - 「卡片重渲染」改为「重渲染 · 指定其它日期」、原「危险操作 · 重置」改为
    「高级 · 指定任意目标」，两者同样 `v-if="dbgState"`，仅用于其它日期 /
    其它用户 / 其它角色。没查状态前，调试页只剩状态查询、只读模拟、操作审计。
- **后端**：无需改动——五个动作复用既有 `/debug/force_reroll`、
  `/debug/clear_draws`（传 uid + 今天，只删当日）、`/debug/rerender`、
  `/debug/reset_char_day`、`/debug/clear_portraits`，它们本就写审计。
- **守卫**：`test_webui_contract.py` 新增三条静态约束——重置 / 重绘 / 高级区
  都受 `dbgState` 约束（至少 4 处 `v-if`）、旧的常驻危险区已移除、快捷卡带
  两段确认；`doQuickAction` 加进暴露清单。全部 12 个自检、模板真编译通过。
- 文档：`README.md` 更新调试工具说明，`docs/设计说明.md` 补第 13 条决策。

## v0.9.1 (2026-11-12)

立绘 / 参考图改成真·移动语义，支持双向互转（版本 v0.9.0 -> v0.9.1）。

- **现象（用户）**：「立绘里面将图片转移到参考图，为啥立绘列表中还存在，并且删除之后，
  参考图那边的就没有了，按道理是可以互转，转之后就去对应列表，而不是两个列表都有」。
- **根因**：v0.7.5 的「加入参考图库」（`bindPortraitAsRef` → `POST /refs/bind`）只是把
  **立绘自身的相对路径** `portraits/<角色>/<文件>` 追加进 `strategy.refs`——既不搬文件，
  也不删 `portraits` 库行。于是：① 立绘列表照旧显示这张图（行还在）；
  ② 两个列表指向**同一个磁盘文件**；③ 点「删除立绘」时 `h_portrait_delete` 直接
  `unlink` 那个文件，参考图那条绑定瞬间变成死链，看起来就是「参考图也没了」。
  本质是「建立关联」被当成了「转移」，而且完全没有反向操作。
- **修复（后端 · `webui_api.py`）**
  - 新增两条路由：`/portraits/move_to_ref`（立绘 → 参考图）、
    `/refs/move_to_portrait`（参考图 → 立绘）。业务抽成同步 core
    `_move_portrait_to_ref` / `_move_ref_to_portrait` / `_delete_portrait_core`，
    handler 只夹参数 + `asyncio.to_thread`，不启 quart 也能喂桩跑真文件。
  - **真·移动**：立绘转参考图时按内容寻址另存到 `data/refs/mv_<sha16>.png`
    （同内容复用不堆重复文件），把所有引用改到新路径，再删原立绘文件与库行；
    参考图转立绘时用 `draw.archive_portrait` 归档、写 `portraits` 行、从
    `strategy.refs` 解绑，无其它引用时删原 refs 文件。两边列表互斥、文件独立。
  - **历史脏数据保活**：`_delete_portrait_core` 删立绘前先探测该路径是否仍被
    `strategy.ref / refs`、`entry.cover` 或作品封面引用；若有，先另存一份到 refs/
    并把引用整体改过去再删——旧数据里「删立绘导致参考图消失」从此不再发生，
    返回 `relocated_to`，前端提示「已自动另存到参考图库」。
  - **引用改写规范化**：`_norm_ref` 把绝对路径（上传走的 `res.path`）与相对路径
    （旧版绑立绘走的 `it.file`）统一成「相对 data 目录的 POSIX 串」，
    `_rewrite_path_refs` 顺手去重；主参考在转回立绘时清空，封面改指新文件，
    避免转移后留下死链。
  - **跨角色共用保护**：转回立绘只解绑当前角色，不动其它角色 / 作品封面；
    只有全库都无引用时才删原 refs 文件（实测踩到过「一把梭从所有角色移除」的 bug）。
  - 旧 `/refs/bind`、`/refs/unbind` 保留给上传与「只移除绑定」场景，不破坏外部调用。
- **修复（前端 · `pages/waifu-console/index.html`）**
  - 立绘卡「加入参考图库」→「**转移到参考图（从立绘库移走）**」，换方向箭头图标；
    参考图卡新增「**转回立绘（从参考图库移走）**」，双向可点。
  - 两个操作都刷新**两侧**列表（旧版只刷参考图，所以视觉上像没移走）；
    删除立绘时按 `relocated_to` 提示已自动保活；参考图区标题注明「与立绘库互斥，可双向转移」。
- **测试**：新增 `tests/test_refs_move.py` —— 临时目录真文件 + 真 SQLite，
  6 组 33 项断言，覆盖单向转移、往返互转、历史脏数据保活、干净立绘直接删、
  跨角色共用不误删、路径规范化与越界拒绝；`test_webui_contract.py` 同步加入
  两条新路由与两个新方法名。既有 11 个自检全部保持通过。
- 文档：`README.md` 补互转说明，`docs/设计说明.md` 补第 12 条设计决策。

## v0.9.0 (2026-11-12)

抽签记录 / 数据统计 / 用户查询 / 调试工具四条能力线补齐，对齐萌萌星语的控制台（版本 v0.8.0 -> v0.9.0）。

- **需求（用户）**：参考 `astrbot_plugin_moe_star_whisper`，那边「抽签记录、数据统计、
  用户查询、调试工具」做得刚刚好，本插件 v0.8.0 的「记录·调试」太敷衍。
- **根因**：不只是「少几个页面」。① `draws` 是 `(user_id, date)` 主键 + `ON CONFLICT
  DO UPDATE`，重抽会把「换老婆前抽到谁」永久抹掉，且行里没有种子 / 角色名快照 /
  立绘文件 / 决策模式，角色删了记录就只剩 id；② 查询层只有精确 `user_id/date`
  过滤 + `LIMIT 100`，`draw_stats` 只算「今天」，没有区间、分页、关键词、图表；
  ③ 没有单用户维度，也没有任何只读调试手段——四个调试动作全是破坏性改库；
  ④ 四类能力挤在同一个页签里，零图表、无下钻；⑤ `store.py` 只有 `CREATE TABLE
  IF NOT EXISTS`，老库加列无处下手。
- **① 数据层：状态表 + 事件流双表口径**（`store.py`）
  - 新增 `draw_events`（每次抽 / 重抽只追加一行：`kind=first|reroll`、`seed_hex`、
    `char_name`、`series`、`decision`、`portrait_file`、`card_path`、群 / 平台快照）
    与 `debug_history`（调试查询与动作审计，环形保留 200 条）；补 9 条索引
    （`draws.date/char,date/user,date`、`draw_jobs.date/user,date/status`、
    `draw_events.user,date,idx/date`、`debug_history.kind,id`）；
  - `draws` 就地补 5 列（`seed_hex/char_name/series/portrait_file/decision`）：
    `_migrate()` 用 `PRAGMA table_info` 探测后 `ALTER TABLE`，**不重建表、不动旧数据**，
    老用户直接热更可用；
  - `upsert_draw` 同时写 `draw_events`，`update_draw_card` 回补当天最后一条流水的卡图路径；
    `clear_draws` 同步删对应流水，避免「签没了、事件还在」的假历史；
  - `main._produce` 现在把种子 / 角色名 / 作品 / 立绘相对路径 / 立绘决策随签落库，
    并把「满库取图但文件已丢 → 回退重新生成」的 `decision` 如实记成 `generate`。
  - **口径**：统计一律以 `draws`（一人一天一行）为准，重抽覆盖不重复计人数；
    流水另算 `events_rerolls`，UI 如实标注两者可能不一致（历史数据没有流水）。
    **升级前的重抽轨迹无法回填**，这是覆盖语义的固有代价。
- **② 查询层（`store.py`，全部公开方法自动被 `_serialized` 加锁）**
  - `list_records`：统一 `{total,page,size,rows}` 分页，支持日期区间（含两端）、
    QQ / 昵称 / 角色名关键词、角色 / 群（含伪群 `__private__`）/ 平台 / 只看重抽；
    `record_detail` 给单条签的当天流水 + 相关出图任务；
  - `list_users`（搜索 / 排序白名单 / 连签天数）与 `user_profile`（今日签、汇总、
    角色偏好 Top、历史签、流水、抽签日历）；连签用纯函数 `_streak_stats`，
    「今天还没抽」从昨天起算，早上打开面板不会误判断签；
  - `stats_range`：趋势（补齐无数据的日子）、时段（UTC→配置时区换算）、角色热度、
    群 / 私聊占比、立绘决策分布、出图成功率与平均耗时；除时段外全走 SQL 聚合，
    不引 JSON1 扩展；区间上限由 API 夹在 1~180 天；
  - `debug_log/debug_recent/debug_audit`：最近查询 uid 的快捷标签 + 动作审计。
- **③ API 层（`webui_api.py`，星语同款薄分层）**
  - handler 只夹参数 + `asyncio.to_thread`，业务全在同步 `_xxx_core`
    （`_records_core/_stats_core/_users_core/_user_core/_debug_state_core/
    _debug_simulate_core`），不启 quart 就能喂桩跑真 SQL；
  - 新增 11 条路由：`/records`、`/records/detail`、`/records/events`、`/stats`、
    `/users`、`/user`、`/filters`、`/debug/state`、`/debug/history`、
    `/debug/simulate`、`/debug/rerender`；v0.8.0 的三条 `/records/*` 与四个重置保留；
  - **模拟抽签是纯 dry-run**：复用真实链路的 `derive_seed / candidates_for /
    sub_int / decision_of / pool_index`，返回种子、候选数、命中索引、角色、立绘决策、
    取图槽位与「是否与当前签一致」，不写库 / 不生图 / 不发消息 / 不消耗换老婆次数；
  - `/debug/rerender` 按已存签的立绘重画卡片（改 `card.py` 后看效果）；
    四个破坏性重置现在都写审计；四条统计型 handler 全部走 `to_thread`；
    配置快照里的盐值脱敏后回显。
- **④ 前端：一个合并页签拆成四个独立页签**（`pages/waifu-console/index.html`）
  - 导航 6 → 9：抽签记录 / 数据统计 / 用户查询 / 调试工具；`_UI_MENUS` 同步扩白名单，
    旧记忆值 `records` 仍落在抽签记录页，不会跳回角色库；
  - **抽签记录**：筛选栏（关键词 / 日期区间 + 快捷近 7·30·90 天 / 群 / 角色 / 平台 /
    首抽重抽）、分页表格、点用户下钻用户查询、卡图预览、详情抽屉（全部字段 +
    当天重抽轨迹 + 相关任务）、抽签流水与生成任务审计两张表；
  - **数据统计**：7/30/90/180 天区间、8 张指标卡、每日趋势折线（抽签 / 独立用户 /
    成功出图）、24 小时分布、角色热度 Top12、群占比环图、立绘来源与出图质量，
    底部写明统计口径；
  - **用户查询**：搜索 / 排序 / 分页的用户卡、单用户档案（连签、今日老婆、近 3 月
    抽签日历、老婆偏好、历史签、流水），记录页点 QQ 号可直接跳进来；
  - **调试工具**：状态查询（今日签 / 配置快照 / 流水 / 任务 + 最近 uid 标签）、
    只读模拟抽签（可换 nonce 预览 `/换老婆`）、卡片重渲染、四项带两段确认的
    危险操作、操作审计表；
  - **图表用内联 SVG 字符串经 `v-html` 注入，不引 ECharts**：单文件零构建前端多一个
    vendored `<script>` 就会撞 `test_html_integrity` 的「script 恰好 3 个」守卫，
    而这几个维度用 SVG 完全够画；`v-html` 也顺带避开 in-DOM 模板把 `viewBox`
    大小写吃掉的问题。
- **⑤ 守卫**（`tests/`，均可直接运行、退出码即结论）
  - 新增 `test_records.py`：临时库真 SQL，覆盖老库迁移、重抽轨迹、分页筛选、
    连签、区间统计口径、审计环形保留，以及 6 个 `_xxx_core` 的桩测（65 项断言）；
  - 新增 `test_webui_contract.py`：页签前后白名单一致、模板变量全部暴露、
    新路由全部注册、store 方法齐全、迁移靠 ALTER；
  - 新增 `test_template_structure.py`：引号感知的标签配对扫描（能正确处理
    `v-if="recTotal > recSize"` 里的 `>`），防漏 `</div>` 把页签吞掉；
  - 新增 `test_template_compile.py`：用页面自带的 Vue 3.5 全局构建真编译 in-DOM
    模板，抓 `{{ }}` / 指令表达式语法错（Node 里给最小 DOM 桩）；
  - 既有 `test_inline_js` / `test_html_integrity` / `test_schema` 与 4 个纯函数
    守卫全部保持通过。
- 文档：`README.md` 更新九页签与控制台说明、`docs/设计说明.md` 补双表口径与
  前端取舍。版本按「新功能系列升次版本」从 v0.8.0 升到 v0.9.0。

## v0.8.0 (2026-11-12)

角色详情降为二级页面 + 新增「记录·调试」页（版本 v0.7.5 -> v0.8.0）。

- **需求（用户）**：① 角色详情应该属于二级页面，现在变成了左侧导航的顶级页面；
  ② 缺少用户抽取记录、统计，以及调试和重置等功能。
- **① 角色详情降级为二级页面**：
  - 左侧导航去掉「角色详情」顶级页签，入口收敛为：角色库卡片（现在整卡可点，
    内部按钮/验证开关已加 `.stop` 防冒泡）与作品库角色卡——原有返回按钮
    （返回角色库/作品库）保留；
  - `ui_state` 页签记忆白名单同步收敛（`gallery` 移出、`records` 加入），
    旧记忆值自动回落「角色库」。
- **② 新增「记录·调试」页签**（数据早已在库里，缺的是出口）：
  - **统计卡**：累计/今日抽签、累计用户、重抽总次数、生成任务成功/失败、
    今日生成、平均生成耗时、立绘库存；
  - **抽取记录**（`draws` 表）：日期/用户/昵称/群/角色/重抽次数/平台，按更新时间
    倒序，支持用户 ID 过滤；**生成任务审计**（`draw_jobs` 表）：时间/角色/模式/
    状态/种子/耗时/错误，支持状态过滤；
  - **用户抽签榜**（按抽签次数、含重抽与不同角色数）与**角色热度榜**
    （`char_stats` 全局热度，显示角色名）；
  - **调试 · 重置**四项操作（均带两段确认）：
    - 强制换签：`nonce+1` 重派种子并清卡图，下次「今日老婆」出新角色
      （不受每日换签上限限制，调试语义直接改库）；
    - 清抽取签：删签记录并连带删卡图文件（必须指定 user_id 或 date，防误清全部）；
    - 重试角色当日生成：删该角色当日立绘行与文件、清指向它的签卡路径，下次抽到即重画；
    - 清空角色立绘库：删全部库存（文件+行），配额自动补生从 0 重建。
  - 新增 store 查询/调试方法（`list_draws` / `draw_stats` / `top_users` /
    `top_chars` / `list_jobs` / `job_stats` / `clear_draws` / `force_reroll` /
    `reset_char_day` / `clear_char_portraits`——文件删除一律由 webui 层做，
    store 只动库并返回受影响路径）与新路由 `/records/draws`、`/records/jobs`、
    `/records/stats`、`/debug/clear_draws`、`/debug/force_reroll`、
    `/debug/reset_char_day`、`/debug/clear_portraits`。
- 测试：compileall / `test_inline_js` / `test_html_integrity` / `test_schema` 全过。

## v0.7.5 (2026-11-12)

生成图可转参考图、不入立绘列表（版本 v0.7.4 -> v0.7.5）。

- **需求（用户）**：立绘里生成的图片希望可以转成参考图，且不进入立绘列表。
- **① 后端 `/jobs/to_ref`（新增）**：把已成功 job 的成品图拷到 `data/refs/gen_<时间戳>_<角色>.png`
  并绑进该角色 `strategy.refs`（去重追加）；不写 `portraits` 表——不进立绘列表。
  同一 job 只拷一次文件，重复调用只补绑定（幂等）；与「存入立绘库」互不影响。
- **② `jobs/start` 新增 `no_archive` 参数**：`refill` 生成完不再自动归档进立绘库
  （默认行为不变），配合 to_ref 实现「生成即参考图」。
- **③ 前端三个入口**：
  - 试画台第 3 步新增「⤴ 转为参考图（不入立绘库）」按钮——试画结果在
    「存入立绘库 / 转为参考图 / 舍弃」三种去向间自由选，转参考后仍可再存库；
  - 角色详情「生成立绘」弹窗新增「转为参考图（不入立绘库）」勾选——勾上后
    「开始生成」走 no_archive，生成完自动转存绑定并刷新参考图墙；
  - 立绘卡片新增「加入参考图库」按钮（link 图标）——已有立绘也可一键绑进
    参考图库（不拷文件，直接把立绘路径加进 `strategy.refs`）。
- 测试：`test_inline_js` / `test_html_integrity` 全过；后端语法 compileall 过。

## v0.7.4 (2026-11-12)

模板立绘恢复随机穿搭 + 支持指定穿搭（版本 v0.7.3 -> v0.7.4）。

- **需求（用户）**：模板立绘「怎么没办法修改穿搭了」，应该可以随机穿搭，也可以指定。
- **根因**：v0.7.2「按行业标准收紧」时给三套 tpl_ 模板主题加了 `plain_dims: ["outfit"]`，
  `apply_theme` 对列出的维度直接置空（提示词不提及服装）——模板图被锁死在角色原始服装，
  完全无法换装。这层「稳定底稿」收紧对模板场景过于激进，穿搭自由度被误伤。
- **修复**：
  - **① 模板恢复随机穿搭**：站姿 / 三视图 / 四视图三套模板主题去掉 `plain_dims` 里的
    `outfit`，服装恢复按种子从 `OUTFITS` 池随机；构图 / 姿势 / 表情 / 背景的行业约束
    （三视图、标准站姿、微笑上限、纯色背景）不变。`plain_dims` 置空机制保留（当前无主题使用）。
  - **② 指定穿搭**：`pick_variations` / `build_generation_prompt` 新增 `outfit` 参数，
    非空时整体覆盖 outfit 维度（zh/en 同文，任意自定义服装文本可用）；
    `/prompt/preview` 接收 `outfit` 字段，空串 = 不干预（随机）。
  - **③ 前端**：试画台第 2 步与立绘库「生成立绘」弹窗各加「穿搭」输入框
    （占位提示「留空 = 随机」，失焦/回车自动刷新预览，维度标签出现「服装：xxx」）；
    确认后的提示词照旧经 `jobs/start` 直通出图。
- 测试：`test_prompt_gen` 模板断言改为「随机穿搭在池内」并新增指定穿搭 5 条
  （覆盖 / 不动其它维度 / 任意文本 / 空串不干预 / 进编辑指令）；
  `test_prompt_gen` / `test_inline_js` / `test_html_integrity` 全过。

## v0.7.3 (2026-11-12)

多视图底稿专用尺寸 + 负面词自适应（版本 v0.7.2 -> v0.7.3）。

- **需求（用户）**：三视图/四视图模板仍用竖版 700×1200 出图，几个人挤在一个瘦长条里，
  躯干四肢全部变形；要求按模板类型给合理尺寸，图生图（Qwen 2.1 Edit）与文生图都要处理。
- **① 多视图尺寸自动决策**（`draw.detect_view_layout` + `_VIEW_SIZES`）：
  - 三视图（正/侧/背横排）→ **1216×832 横版**（每人约 400px 宽，够画清全身）；
  - 四视图（多角度同框）→ **1024×1024 方形**（模型通常自发排 2×2 网格）；
  - 「纯色站姿全身」等普通立绘不受影响，仍用配置的 draw_width/draw_height。
  识别中英文双路：文生图命中英文 tags（`three views` / `multiple views, four views`），
  图生图命中中文 LLM 编辑指令（「三视图（正面、侧面、背面同框）」等）；普通立绘
  描述（「正面朝向镜头」）不会被误判。
- **② 文生图**：`_base_kwargs` 检测到多视图提示词即覆盖宽高；顺带把配置尺寸**对齐到
  16 的倍数**（700×1200 → 704×1200，扩散模型 latent 习惯步长，对模型更友好）。
- **③ 图生图**（依赖萌绘 v7.8.0+）：多视图时额外传顶层 `width/height` +
  `custom_size=True`——对带「尺寸来源开关」的工作流（Qwen 2.1 Edit）会拨开关注入
  宽高，真正画出横/方形底稿；普通图生图工作流宽高被忽略（尺寸仍跟参考图，
  萌绘日志有说明）；旧版萌绘丢弃未知参数并 WARN，无害。
- **④ 负面词自适应（顺手修掉的隐患）**：`DEFAULT_DRAW_NEGATIVE` 里固定含
  `multiple views, multiple girls`——跟三/四视图「同框多视图」直接打架，模型大概率
  被压回单人图。检测到多视图提示词时自动从负面剥离这两条，其余排除项保留。
- 已知边界：多视图底稿若被选为当日立绘，卡面（700×1200 竖版）仍按居中裁切展示，
  想看完整底稿去立绘库看原图。
- 测试：`tests/test_draw.py` 新增 14 条（识别 6 + 尺寸/负面 8，含兼容旧签名），
  `test_draw` / `test_prompt_gen` 全过。

## v0.7.2 (2026-11-12)

立绘模板按行业标准收紧 + 补一张可选工作流（版本 v0.7.1 -> v0.7.2）。

- **① 立绘模板按 character sheet 行业惯例收紧（用户反馈「生成的角色很奇怪」）**：
  模板此前的实现只强制构图/姿势/背景，服装与表情仍在按种子随机——
  「纯色站姿模板」可能出泳装+坏笑的诡异组合。行业规则是模板图 =
  **正常站立 + 平静表情（微笑上限）+ 角色原始服装（不注入变装）**，穿搭变化交给
  普通主题。落地：
  - `apply_theme` 新增 `expression_kw`（表情约束）与 `plain_dims`（维度置空语义：
    zh/en 均空 = 提示词不提及该维度）。
  - 三套【模板】主题统一改为：compose 强制 + `pose_kw ["标准站姿"]`（新增专用
    姿势条目「双臂自然下垂的标准站姿」，不再泛匹配抱胸/单腿等性格姿势）+
    `expression_kw ["微笑"]` + `plain_dims ["outfit"]`（回归 entry tags 自带服装）。
    img2img 编辑指令相应变成「构图改 X、标准站姿、微笑、纯色背景」，
    文生图 tags 相应不再追加服装变化词。
- **② 补一张可选工作流（用户需求）**：角色详情生成面板在「补一张」模式下新增
  工作流下拉（文生图+图生图合并列表，留空=跟随配置）。链路：override 带
  `workflow` + `img2img_workflow`（不带 strategy_type，画法跟随条目）→
  `effective_entry` 写入 `strategy.workflow` / `strategy.img2img_workflow` →
  `draw.generate_portrait` base/lora 分支读 `strategy.workflow` 优先于全局
  `draw_workflow`；img2img 条目走既有 `img2img_workflow` 三级解析。
  `h_job_start` 的 img2img 参考图校验放宽：主参考或 refs[] 任一有图即可
  （补一张带工作流 override 的 img2img 条目不再误报缺参考图）。
- **测试**：test_prompt_gen 模板断言补微笑/置空服装/标准站姿（多 seed）+
  关键词命中循环加 expression_kw；test_draw 补工作流覆盖两条（base 写入 /
  img2img 走 img2img_workflow 键）。全过；HTML/内联脚本守卫全过；冒烟实测
  补一张选工作流后 `jobs/start` 负载 `{override:{workflow, img2img_workflow}}`
  正确且不带 strategy_type。

## v0.7.1 (2026-11-12)

修正「重绘强度」的误导性提示（版本 v0.7.0 -> v0.7.1；纯文案勘误）。

- **起因（用户，附工作流文件）**：Qwen2.1 Turbo 图生图工作流里根本没有重绘强度，
  v0.7.0 的提示「把重绘强度调高到 0.75 以上姿势变化更大」是误导。
- **核实（anima 源码 + 用户提供的 qwen2.1turbo-图生图api.json）**：
  - anima `set_denoise` 只写「已存在 `denoise` 字段」的采样器节点（KSampler 家族）；
    该 Qwen 工作流是 `SamplerCustomAdvanced + CFGGuider + ManualSigmas`（固定 8 步
    调度表 1.0→0），全图无 denoise 字段 → anima 告警「【denoise】未生效」并忽略
    （v7.7.93 注释原话就是这种 ComfyOrg Turbo i2i 模板场景）。
  - **编辑类工作流里姿势变化的真正杠杆是编辑指令文本**（v0.7.0 的全身姿势池
    方向正确）与工作流自身的提示词通路。
- **修复**：图生图提示改为「姿势变化主要靠提示词（随机全身姿势）+ 模板主题固定
  构图；重绘强度仅对带 KSampler 的经典 img2img 工作流生效，Qwen2.1 Turbo 编辑类
  （ManualSigmas 固定调度表）没有该字段、会被忽略」。`galDenoise` 默认 0.75 保留
  （对经典工作流仍是合理的变体默认值，对编辑类工作流无副作用）。
  提示词注入通路由萌绘侧工作流配置负责，插件不做假设。
- 纯前端文案；守卫全过。

## v0.7.0 (2026-11-12)

立绘模板 + 全身姿势池 + 生成流重排 + 缩略清晰度补完（版本 v0.6.5 -> v0.7.0；新功能系列，Y 位递增）。

- **① 生成流重排（用户口径）**：角色详情面板的主按钮（按所选图生成…/开始补图…）
  现在**只打开生成立绘弹窗**，弹窗内看完/改完提示词按「开始生成」才真正出图；
  原独立按钮「查看 / 编辑提示词」并入主按钮（同一弹窗）。弹窗内换主题/附加要求
  仍会自动重新生成预览。空源等校验在「开始生成」时拦截，不关弹窗。
- **② 立绘模板主题**：新增 `compose`（构图视图）变化维度（默认大权重不提及；
  低权重随机全身站姿/三视图/四视图），新增三套 **【模板】主题**：
  纯色背景·正常站姿 / 三视图（正/侧/背）/ 四视图（多角度同框）——强制
  构图 + 站立姿势 + 纯色背景，给图生图当稳定底稿。`apply_theme` 从只约束
  outfit/background 扩到四维（pose_kw / compose_kw）。
  **⚠️ 顺手抓到一个隐藏回归**：apply_theme 新写法用 `f"{dim}_kw"` 查键，
  而 background 的主题键是历史沿革的 **`bg_kw`**——键名错位会让所有旧主题的
  背景约束静默失效（泳装不再在海边）。已改显式键位映射并补回归断言
  （「主题后背景在海边子集」）。教训：dict 键名别用 f-string 拼约定俗成的缩写。
- **③ 姿势变化（用户反馈「腿脚几乎不变」）**：两个原因——POSES 池全是上半身
  小动作（比心/挥手/撩头发），编辑指令带不动下半身；且图生图重绘强度全局兜底
  0.6 偏保守。修复：POSES 补 15 个**全身姿势**（zh 写明腿/脚动作：盘腿坐/
  坐椅斜腿/侧躺/仰躺翘腿/蹲下抱膝/单腿站立/轻跳/走路/趴桌打瞌睡/抱枕蜷睡/
  搞怪鬼脸/伸懒腰/背身回眸…），编辑指令按 zh 直译带动下半身；角色详情图生图
  的重绘强度**默认 0.75**（面板明示「想姿势变化更大调高到 0.75+」）。
- **④ 缩略清晰度补完**：剩余 5 处全部提到 420px——角色卡封面（pools 160）、
  立绘索引（160）、作品详情角色卡（160）、作品封面两处（320）。至此全部
  缩略出口 ≥420，`_thumb_cached` 按 `path|max_w` 缓存自动重编码。
- **测试**：test_prompt_gen 扩到六维断言 + 模板主题强制约束（多 seed）+
  全身姿势池含量（≥10 个腿脚姿势）+ compose 大权重保持 + bg_kw 回归断言，全过；
  pool/draw/card/schema 守卫全过；HTML 完整性 / node --check 全过。
- **冒烟**（桩桥 + 真实浏览器）：主按钮点击零 jobs/start（不直接生成）、
  弹窗自动预览、「开始生成」负载实测
  `{kind:"refill", override:{img2img+ref+denoise:0.75}, prompt:<弹窗确认文本>}`。
  冒烟环境仍存在「弹窗不关闭」的双 Vue 运行时怪癖（v-model 关闭失效，
  生产环境的抽屉/封面弹窗关闭是长期在用的功能，判定为环境局限）。

## v0.6.5 (2026-11-12)

修卡片封面宽度被钉死在 187px（v0.6.4 -> v0.6.5；v0.6.1 引入的回归）。

- **现象（用户）**：卡片上的图片宽度固定死不自适应——每行 4 张时封面只有
  约 187px 宽，卡片再宽图片也不跟着拉伸。
- **根因**：v0.6.1 给 `.work-cover` 加 `max-height: 320px` 封顶时不知道 CSS
  的「约束转移」规则——块级元素 `width: auto`（依赖 stretch 填满）时，
  `max-height` 会按 `aspect-ratio` **转移成 max-width**（320×7/12 ≈ 186.7px），
  封面被钉死在这个宽度。每行 6 张时卡片本身约 185px 宽、转移约束恰好不生效，
  所以 v0.6.1 的冒烟截图没暴露；4 张及更少列数必现。
- **修复**：`.work-cover` 显式 `width: 100%`（宽度定了之后转移不生效，
  max-height 只裁高度）。`.gal-item img` 本就是定宽（width:100%），实测无此问题。
- **实测**（桩桥 + 真实浏览器）：每行 4 张卡片 294px → 封面 260px 全宽；
  8 列 108px、2 列 566px、窄窗口 53px 全部随卡片拉伸，高度 320 封顶不变；
  立绘墙 img 填满格子无转移。守卫全过。
- **经验**：`aspect-ratio` + `max-height` 的元素若宽度依赖 stretch，必须显式
  `width: 100%`，否则高度上限会悄悄变成宽度上限。

## v0.6.4 (2026-11-12)

插件图标（版本 v0.6.3 -> v0.6.4）。

- **需求（用户）**：给插件加个图标。
- **机制（查 AstrBot 4.29.4 源码确认）**：`star_manager` 在插件装载时探测插件根目录的
  `logo.png`（`self.logo_fname`），存在则写入 `metadata.logo_path`；Dashboard 的
  插件详情/列表经 `plugin_service.resolve_plugin_logo_url` 走 `/api/file/<token>`
  展示（无 logo 回落默认图标），零配置——放对位置即生效。
- **实现**：新增插件根目录 `logo.png`（256×256，品牌粉紫对角渐变圆角方块 +
  白色爱心 + 三颗星光，4x 超采样抗锯齿，与工坊侧栏渐变同色系），Pillow 程序化
  生成（临时脚本用完即删）；打包清单加 `logo.png`；工坊侧栏标题 ♥ 替换为
  24px 圆角 logo 图（`pages/waifu-console/assets/logo.png`，与 vendored 资产同路，
  避免依赖插件根目录的静态路由可达性）。
- 守卫全过；logo 资产 200、侧栏标记在位。

## v0.6.3 (2026-11-12)

上传公共组件 `w-upload-panel` + 粘贴上传（版本 v0.6.2 -> v0.6.3）。

- **需求（用户）**：上传最好还能加上粘贴上传（Ctrl+V 贴图），并做成公共组件。
- **公共组件 `w-upload-panel`**：拖拽 / 点击选择 / **Ctrl+V 粘贴** 三合一上传面板，
  只负责「拿文件」（`@files` 抛出 File 数组），上传与绑定留在父级（绑定目标各不相同）。
  props：`multiple`（多选）、`compact`（试画台/抽屉的内联小尺寸）、`disabled`、
  `title`、`hint`。实现要点：
  - **粘贴走「面板栈」路由**：document 级 paste 监听只挂一份（首挂载注册、末卸载移除），
    后挂载的可见面板优先吃剪贴板——顶层上传弹窗 > 抽屉面板 > 试画台内联面板，
    面板随弹窗关闭自动回落；剪贴板里没图时不拦截（文本正常粘贴进输入框）。
  - drop 处理先 `preventDefault`（页面级拖拽路由靠 defaultPrevented 跳过，防双传）
    再 `stopPropagation`（嵌套时不让外层 dropzone 再收一次）。
- **三处接入**：参考图上传弹窗（多选大面板）、试画台 img2img（内联小面板，多选时
  全部入库并自动选用第一张为本次参考图）、编辑抽屉 img2img（内联小面板）。
  旧的散装 dropzone / 隐藏 input / 单文件 handler（onRefFile / onDropDrawer 等
  六套）全部删除收口。
- **冒烟**（桩桥 + 真实浏览器）：粘贴双图经弹窗 2 上传 2 绑定（进度提示正确）；
  关闭弹窗后粘贴自动回落到试画台面板（2 上传 2 绑定到当前角色）；守卫全过。

## v0.6.2 (2026-11-12)

工坊体验五连修（用户反馈）（版本 v0.6.1 -> v0.6.2）。

- **① 作品卡无「进入详情」指示**：作品库/作品详情的角色卡封面底部加悬停渐变条
  「点击查看角色详情 →」（`.work-hint`，hover 才浮现；卡片本来就可点，只是没有视觉提示）。
- **② 参考图/立绘缩略太糊**：`refs/list` 缩略从 120px、`portraits/list` 从 220px
  统一提到 420px——120px 的图在参考图墙上被放大约 2.5 倍，糊到没法看。
  `_thumb_cached` 按 `path|max_w` 缓存，改宽度自然重编码。
- **③ 参考图上传改弹窗**：新「上传参考图」弹窗（拖拽 + 多选 + 进度提示，
  逐张上传绑定，单张失败不挡后续）；参考图区标题栏的「上传」按钮改为打开弹窗，
  页面级拖拽路由保留。
- **④ 大图查看器残留**：lightbox `open()` 时先 `removeAttribute("src")` +
  `visibility: hidden`，新图就位（`setSrc`）才显示——之前会显示上一张大图约一秒。
- **⑤ 角色详情生成支持主题/提示词**：生成面板加主题下拉（与试画台同款主题库）+
  「查看 / 编辑提示词」弹窗（自动预览、重新生成、换一版、可直接编辑、维度标签，
  确认后按钮变「提示词已确认 ✓」）；点「生成」时确认过的提示词直通出图，
  未确认则按当前主题/附加要求现生成一版（一键直出）。管线零改动：
  `prompt/preview` + `jobs/start` 的 `prompt` 字段直通都是既有能力。
  换角色/换主题会作废已确认提示词（防串味）。
- **⚠️ 踩坑记录（新弹窗必须 preset="dialog"）**：冒烟实测 `preset="card"` 的
  n-modal 和 n-drawer 内的 n-button 点击全部无效（`click()`/合成事件/真实坐标点击
  三种方式都不触发，事件能派发到 document 但组件监听器没挂上），而
  `preset="dialog"` 内按钮正常（旧的作品封面弹窗即 dialog，生产验证过）。
  疑似 vendored naive-ui UMD 自带 Vue 与页面 Vue 双运行时下 Teleport 插槽的
  跨运行时监听器问题。新弹窗一律用 dialog 预设并在模板处留了注释。
- 冒烟（桩桥 + 真实浏览器）：五条全过——作品卡 hover 指示显形、lightbox 开启瞬间
  旧图隐藏、上传弹窗双文件拖入 2 上传 2 绑定、提示词弹窗确认后
  `jobs/start` 负载实测 `{kind:"refill", override:{img2img+ref}, prompt:<确认文本>}`。
  守卫全过。

## v0.6.1 (2026-11-12)

卡片等高 + 每行张数快捷调整（版本 v0.6.0 -> v0.6.1）。

- **需求（用户）**：改每行卡片数时高度要跟着适应；卡片高度做成固定的（每张卡等高），
  现在卡片参差不齐。
- **根因**：① 封面是纯 `aspect-ratio: 7/12`——列数调少时卡片按比例疯长
  （每行 2 张时封面高约 1000px）；② 卡片文字区（名字行/元信息行）没有定高，
  作品名长就折行，同一行里名字短的卡比名字长的卡矮一截，网格看起来参差不齐。
- **修复**：
  - 封面加 `max-height: 320px` 封顶（角色卡/作品卡/作品详情角色卡/立绘墙/参考图墙
    统一生效）：窄卡仍按 7:12 显示整图，宽卡封顶后用 `object-fit: cover` +
    `object-position: 50% 12%` 偏上裁切（保住脸，裁掉腿部）；点缩略图仍看全图大图。
  - 文字区定高：新增 `.card-title-row`（22px，名字单行省略号 + 标签不缩）与
    `.card-meta`（15px，单行省略号）替代会折行的 `n-space` 行——三种卡片
    全部换用，卡片总高恒定。
  - 工具栏新增「每行 N 张」快捷下拉（2~10，写回 `ui_grid_cols` 即时保存，
    免去去配置页改；保存失败下拉自动弹回原值，配置页模型同步）。
- **冒烟**（桩桥 + 真实浏览器）：14 张卡混入超长作品名/超长角色名，实测 12 张
  （第 1 页）高度全部 429px 唯一值、封面统一 320px、元信息零折行；「每行」切 6 张
  后网格 6 列重排且 `POST /config {values:{ui_grid_cols:6}}` 实测发出；
  分页器仍钉底。守卫全过。

## v0.6.0 (2026-11-12)

工坊 UI 大改：角色详情页 + 全局图标操作 + 固定布局（版本 v0.5.12 -> v0.6.0；新功能系列，Y 位递增）。

- **需求（用户，四条）**：① 二级页面缺返回按钮；② 卡片上的文字按钮又挤又丑，
  编辑/删除应该用图标；③ 立绘页太简陋，应做成角色详情页（不止立绘，还有参考图等），
  并且支持「用参考图或立绘 + 图生图工作流生成新立绘」，替代现在简陋的「补一张」；
  ④ 顶部导航要固定，滚动只滚内容区，分页器固定底部。

- **② 图标体系**：vendored 的 naive-ui 不带 @vicons，手写内联 SVG 线性图标
  （feather/lucide 风格，stroke=currentColor 跟随按钮变色）+ 全局组件 `w-icon-btn`
  （props：icon/tip/type/mode(ghost|soft|solid)/armed；tooltip 用 NTooltip 包装）。
  替换了五处文字按钮：角色卡操作行（试画/详情/编辑/删除，`justify-content: space-between` 铺开）、
  角色列表操作列（删掉与验证开关列重复的「标记验证」按钮）、作品详情角色卡、
  试画台参考图墙、编辑抽屉参考图墙、立绘/参考图卡悬停层。
  **两段确认删除改为图标态**：垃圾桶（淡态）→ 点击后变红色实心确认钩 + tooltip
  「再点一次确认删除」，3 秒超时还原（armed 逻辑内置在组件里，调用方只绑 delArm）。

- **③ 立绘库 → 角色详情页**：
  - 头部：返回（图标）+ 角色下拉 + 名字/作品/稀有度/分类标签 + verified 开关 +
    试画/编辑直达 + 立绘与参考图计数 + 刷新；孤立立绘（条目已删）显示警示标签并隐藏条目操作。
  - 「生成立绘」面板：补一张（跟随条目画法）/ 图生图重绘 双模式；图生图模式有
    工作流下拉（留空=全局配置）+ 重绘强度 + 生成源选择条（参考图 ∪ 立绘，点选/再点取消，
    选中粉圈高亮）。**后端零新增端点**——`jobs/start` 的 override 早已支持
    `{strategy_type:"img2img", ref, denoise, img2img_workflow}`（试画台同款管线），
    `kind:"refill"` 生成后自动归档入库；唯一改动是 `portraits/list` 每项新增 `abs`
    绝对路径字段（draw 侧 `Path(ref).exists()` 按 CWD 解析相对路径，必须传绝对路径；
    参考图存的本来就是绝对路径，无需处理）。
  - 立绘区 + 参考图区：悬停浮现操作条（`opacity` 过渡），立绘=设封面(星)/作为图生图源(靶)/删除(桶)，
    参考图=设主参考(星)/作为图生图源(靶)/移除绑定(桶)。设主参考走 `pools/save_entry`
    整条回写（`normalize_entry` 原样透传 strategy.refs，回写安全）；参考图上传按钮 +
    页面级拖拽路由绑定后同步刷新两面墙。
  - 菜单更名「立绘库」→「角色详情」。

- **① 返回**：角色详情加返回按钮（`galFrom` 记录来路页签，只可能是角色库/作品库）；
  `gotoGallery` 不再清空 `currentWork`（从作品详情跳过去，返回后作品详情保留）。
  作品详情、试画台原本就有返回，未动。

- **④ 固定布局**：`n-layout-content` 的 content-style 加 `display:flex; flex-direction:column`
  ——**content-style 落在 `n-layout-scroll-container` 上，不加 flex 的话 `.page-scroll`
  的 `flex:1` 不生效、内容被 `overflow:hidden` 裁掉且无法滚动**（冒烟实测踩中：
  scrollTop 恒 0）。结构：`page-top`（版本/萌绘状态/配额）+ `page-scroll`（唯一滚动区）
  + `page-foot`（角色卡分页器，仅卡片视图且超出一页时渲染），实测滚动中顶栏 top 恒 0、
  分页器 bottom 恒贴视口底。

- **冒烟**（桩桥 + 本地 HTTP + 真实浏览器，IAB）：挂载无控制台报错；角色卡/列表/角色详情
  截图目检；图生图选立绘生成 → `jobs/start` 负载实测
  `{kind:"refill", id, override:{strategy_type:"img2img", ref:<立绘绝对路径>}}`；
  空源点生成被拦截且零请求；返回流三条路径全过；分页栏钉底实测；孤立分支走数据层兜底。
  守卫（HTML 完整性 / 内联脚本 node --check / compileall）全过。

## v0.5.12 (2026-11-11)

工坊页签路由记忆：刷新页面不再跳回「角色库」（版本 v0.5.11 -> v0.5.12）。

- **需求（用户）**：工坊切到任意页签后一刷新就回到「角色库」（首页），希望停在上次离开的地方。
- **根因**：页签状态 `menu` 是纯内存 Vue ref，而本页没有任何可用的持久化通道——
  页面跑在 Dashboard 的 sandbox iframe 里（`sandbox="allow-scripts allow-forms allow-downloads"`，
  无 `allow-same-origin`），`localStorage` / `sessionStorage` 一访问就抛 `SecurityError`；
  试着往 `location.hash` 写路由也没用：Dashboard 的 `PluginViewPage.vue` 刷新时按服务端返回的
  `content_path` 重建 iframe `src`（只追加 `theme` 参数），页内 hash 必然丢失。
- **实现**：
  - 后端 `webui_api.py` 新增 `/ui_state`（GET 恢复 / POST 留痕）：`menu` 按六个页签键白名单
    校验（`chars/works/try/gallery/bind/config`），落盘
    `data/plugin_data/astrbot_plugin_moe_waifu/ui_state.json`（与 `works_meta.json` 同目录）；
    文件缺失/损坏/值非法一律回落默认页签 `chars`，不抛错。
  - 前端把全部五处页签切换（侧边菜单 `onMenu`、列表行「试画」、`gotoTry` / `gotoTryFromChars` /
    `gotoGallery`，含试画台「← 返回」`backFromTry`）统一收口到 `setMenu()`：内存切换 +
    fire-and-forget POST 留痕；挂载时 GET 恢复上次页签（恢复返回前用户已手点则不覆盖，
    避免竞态回跳）。
  - 恢复/留痕失败一律静默：「停在哪」只是体验项，不值得弹错误提示打断切页。
  - 多端共享同一份记忆（控制台是管理员页面，可接受）；所有视图数据本来就是挂载时全量加载，
    恢复页签不引入额外请求时序问题。
- HTML 守卫 / 内联脚本 node --check / `webui_api` compileall / ui_state handler 临时自检全过
  （自检脚本用完已删）。

## v0.5.11 (2026-11-11)

工坊卡片网格列数可配置（版本 v0.5.10 -> v0.5.11）。

- **需求（用户）**：卡片太大、一行只显示 4 个，一屏内容太少——加个配置项，
  而且**全局生效**（其他页面的卡片也跟随）。
- **实现**：新配置键 `ui_grid_cols`（int，默认 4，工坊配置页「基础」分区 +
  AstrBot 插件配置页都可见）；前端 `uiCols` 计算属性统一钳制在 2~10
  （非法值/未装载时回落 4），角色库卡片网格、作品库列表网格、作品详情角色
  网格、立绘库缩略墙四处全部由写死的 `:cols="4"`/`":cols="5"` 改绑
  `uiCols`。参考图墙（6 列小图）、封面候选、表单网格等小尺寸网格保持
  固定列数不受影响。
- 纯前端 + schema 变更；HTML 守卫 / 内联脚本 node --check / schema 守卫全过。

## v0.5.10 (2026-11-11)

工坊样式修缮：区块间距 + 图片卡改竖版比例（版本 v0.5.9 -> v0.5.10）。

- **需求（用户两点）**：①很多地方没有间距（尤其筛选栏那一块上下挤在一起）；
  ②图片卡应该是竖图，现在全是横图裁切，体验差。
- **竖版比例**：立绘本来就是 700×1200 竖图，但缩略卡 CSS 是固定高度
  （`.gal-item img` 150px、`.work-cover` 140px）+ `object-fit: cover`，
  等于把竖图按横卡裁切——脸和构图都被切掉。改为 `aspect-ratio: 7/12`
  竖版比例（与立绘原始比例一致），全站图片卡统一：立绘库缩略、角色卡封面、
  作品卡封面、参考图墙全部竖版显示。
- **间距**：新增 `.stack` 工具类（`.stack > * + * { margin-top: 12px }`），
  立绘库 / 作品库（列表与详情）区块级子元素统一留白；角色库筛选栏两行之间
  `margin-top: 2px → 12px`，卡片网格/列表表格与筛选区之间补 14px。
- 纯样式改动，无后端变更；HTML 结构守卫与内联脚本 `node --check` 全过。

## v0.5.9 (2026-11-11)

试画台三步流重做：提示词预览确认 + 主题预设 + 公共大图组件（版本 v0.5.8 -> v0.5.9）。

- **需求（用户五点）**：①试画结果点不开大图（「图片不存在或不在数据目录内」）；
  ②连续两次都画了泳装——希望加提示词预览、预设主题/自定义主题，确认后再画；
  ③点「舍弃本次结果」弹两个错误提示框；④整个试画台布局与操作流程不友好；
  ⑤大图做成公共组件（参考 personal-management-system 的 image-viewer）。
- **大图打不开（根因）**：试画产物的 `src_path` 是萌绘自己数据目录里的路径
  （其 gallery/临时区），而 `/image/data` 出于安全只认本插件数据目录——
  点击必报「不在数据目录内」。修复：job 成功后把成品拷进本插件
  `try_cache/<job_id>.png`，`src_path` 指向拷贝（归档本来就是再拷贝语义，
  不受影响）；`try_cache` 启动时清理（保留 7 天）。
- **公共大图组件（对齐 PMS `packages/ui/image-viewer` 的交互口径）**：
  新建 `createLightbox()`（页面级公共组件，替换旧的 n-modal 查看器）——
  滚轮缩放（原生非 passive 监听，否则 preventDefault 失效）、指针捕获拖拽
  平移（不捕获则指针一离开图 pointermove 就断）、双指捏合缩放、双击复位、
  Esc 在捕获阶段处理并 stopPropagation、点空白关闭、+/-/0 键盘缩放、
  缩放百分比、下载原图。角色库封面/立绘库/参考图/试画结果全部走它。
- **试画台三步流（`n-steps`）**：
  1. **选角色与画法**：角色 + 画法单选 + 参考图/LoRA 配置，校验通过才放行；
  2. **确认提示词**（新增）：**主题预设**（泳装夏日/校园JK/婚纱典礼/职场通勤/
     和风浴衣/暗黑哥特/居家慵懒/偶像舞台/旗袍东方，实现为维度池子集内重摇：
     `THEMES` 表按中文关键词筛 outfit/background 子集、种子决定论）+
     **自定义附加要求**（自由文本，融入指令/描述）→ 「生成提示词预览」
     展示变化维度标签 + 最终提示词（可编辑）→ 「换一版」（attempt 混入种子
     扰动，只影响预览不影响抽卡主链路）；
  3. **生成与结果**：确认过的提示词经 `jobs/start` 的 `prompt` 字段
     **直通出图**（`prompt_src=manual`），结果确认/舍弃/存库。
  连续同主题的问题由此根治：维度选择不再黑箱，预览可见、可改、可重摇。
- **双提示框（根因）**：「舍弃本次结果」把「已舍弃」这种非错误文案写进
  `tryError`（错误 alert）再叠加结果 toast。修复：舍弃/停止等待只发一条
  info toast，同时停掉轮询定时器（否则轮询超时还会再弹一条错误）。
- **后端**：新端点 `GET /themes`、`POST /prompt/preview`（不绘图，返回维度
  标签 + 最终提示词 + 来源 + 底模风格）；`prompt_gen` 新增 `THEMES`/
  `apply_theme`/`get_theme`，`build_generation_prompt` 支持 `theme_id`/
  `custom` 参数（抽卡主链路默认 random/空，行为不变）。
- **测试**：`tests/test_prompt_gen.py` 新增主题表完整性/关键词命中池守卫/
  主题决定论与子集生效/自定义附加共 9 项；新增 `tests/test_inline_js.py`
  （抽出内联脚本跑 `node --check`）；HTML 结构守卫与 schema 守卫全过。

## v0.5.8 (2026-11-11)

文生图提示词按工作流底模风格自适应（MOSS-Image / Qwen / danbooru）（版本 v0.5.7 -> v0.5.8）。

- **需求（用户指出「你是不是不懂 moss 模型」）**：v0.5.6 起文生图一律按
  danbooru tag 拼装（`1girl, solo, best quality, …` + 变化 tag），但用户
  文生图工作流底模不只有 anima——还有 **Moss-Image**（复旦 OpenMOSS，
  自然语言/Tag 串/JSON Layout 三式混合，英文优先）等。萌绘底模库早就按
  `prompt_style`（danbooru / natural / qwen）区分了每族底模的提示词口径，
  本插件此前没有跟随。
- **MOSS-Image 口径（依据萌绘 `skills/moss-image/moss-image.md` 规范）**：
  单主体走 A 档自然语言 caption——英文优先、一段连贯描述（15~50 词）、
  身份锚定逐项写明（发色/发型/瞳色/服装/标志性饰品）、禁 8k/highly
  detailed 之类质量词堆砌；Tag 串模式顺序 Quality→Score→Meta→Year→
  Character→Series→Artist→General。
- **实现（`prompt_gen.py`）**：
  - 新增 `detect_t2i_style(context, workflow_name)`：萌绘 star_cls 的
    config["workflows"] 找到配置的文生图工作流 → base_id → workflow_store
    解析注记的 `model_file` → basemodel_store.match_model → `prompt_style`；
    任一环节失败（萌绘未装 / 未绑基础工作流库 / 查询异常）回落
    `"danbooru"`（历史上一直 tag 拼，最安全）。
  - 分风格派送：`danbooru` → 原 tag 拼装（anima/illustrious/NoobAI/Pony…）；
    `natural` → LLM 生成英文 caption（系统提示词按 MOSS A 档规范，本地兜底
    `best quality, highres, solo, full body portrait, …` 按 MOSS Tag 顺序）；
    `qwen` → LLM 生成中文连贯长描述（Qwen-Image-2.1 官方格式长段的精简版，
    本地兜底为结构完整的中文短版）。
  - LLM 输出限长按风格放宽（qwen 400 / natural 300 / 编辑指令 150）。
- **图生图不受影响**：仍是 LLM 生成 Qwen-Image-2.1 编辑指令（用户口径：
  图生图主力就是 qwen image 2.1）。
- **测试**：`tests/test_prompt_gen.py` 新增 natural 兜底顺序/禁堆砌、qwen
  中文兜底、风格探测失败回落 danbooru、分风格元提示词共 6 项；全量自检过。

## v0.5.7 (2026-11-11)

修正提示词体系里的目标模型名：Qwen-Image-Edit → Qwen-Image-2.1（版本 v0.5.6 -> v0.5.7）。

- **问题（用户指出）**：v0.5.6 把图生图目标模型写成了 `Qwen-Image-Edit`——
  实际用的是 **Qwen-Image-2.1**（2026-09-20 开源：文生图与图像编辑统一在同一
  模型，7B 视觉生成，支持最多 10 张参考图、局部标注编辑、原生透明图）。
- **影响面核实**：仅文案与元提示词错误，链路逻辑无需改——2.1 的编辑仍由
  自然语言指令驱动，且是 Qwen-Image-Edit 的同线延续，官方「动作+目标+约束、
  句尾强调保持不变」的写法直接沿用；2.1 发布页强调的人像/商品保真与主体
  一致性，与指令句尾「保持面部特征、发色与辨识度」一致。
- **修正**：`prompt_gen._SYSTEM_PROMPT`（该文本会真实发给生成提示词的 LLM，
  必须准确）、`build_local_instruction` docstring、`_conf_schema.json` 的
  `prompt_llm_enabled` hint，统一改为 Qwen-Image-2.1。

## v0.5.6 (2026-11-11)

立绘提示词体系重做：LLM 生成 Qwen-Image-Edit 编辑指令 + 种子变化维度（版本 v0.5.5 -> v0.5.6）。

- **需求（用户）**：①图生图主用 Qwen-Image-Edit（单图编辑），旧提示词是
  danbooru tag 拼装（`1girl, solo, …, <tags_en>`），不是该模型吃的「自然语言
  编辑指令」，效果差；②参考图生成立绘必须由 LLM 生成提示词，所以要加「选哪个
  LLM」的配置；③立绘不能千篇一律——背景（纯色/浅色/丰富场景）、服装（泳装/
  旗袍/职业装等）、身体部位（胸部大小、身高，如矮小萝莉→高挑版本）都要由
  提示词控制，且不止这些维度。
- **Qwen-Image-Edit 提示词写法（调研结论）**：该模型单图编辑吃自然语言指令，
  官方指南要点是一句话内「动作 + 目标 + 约束」——明确说清改什么，句尾强调
  什么必须保持不变（面部特征/发色/辨识度），避免一次塞太多改动。
- **新模块 `prompt_gen.py`**（纯函数部分可独立测试）：
  - **变化维度池**：服装 16 项（水手服/婚纱/旗袍/泳装/西装/浴衣/女仆装…）、
    背景与光照 14 项（纯白摄影棚/浅粉纯色/樱花树下/黄昏街道/霓虹夜景…）、
    姿势 10 项、表情 10 项、**体型 6 项**（约 2/3 权重保持原样，小概率触发
    身高/体型/胸部变化——「萝莉变高挑」「胸部更丰满」一类）。每项带中文短语
    （编辑指令用）与英文 tag（文生图用）。
  - **种子决定论**：维度选择由 `SHA-256(seed|维度标签)` 加权派生，同角色同天
    第 seq 张恒定（重试不换装），与 pool.py 的种子体系同构。
  - **LLM 通道**：把角色信息 + 本轮维度选择交给所配对话模型，按系统提示词
    （动作+目标+约束、单条指令、≤110 字、无 markdown）产出 Qwen-Image-Edit
    编辑指令；超时/失败/返回空 → **本地模板兜底**，绝不阻塞出卡。
    本地模板同样按「改动列举 + 句尾保持约束」拼装。
  - **LLM 输出清洗** `sanitize_llm_output`：剥 markdown/引号/「编辑指令：」
    前缀（前缀剥离后可能再露引号，strip 两次），取首个非空行，限 150 字。
  - base/lora（文生图）不走 LLM：tags + 变化维度英文 tag 追加
    （`build_t2i_prompt`）；`variations_enabled` 关闭时完全按旧拼装出图。
- **LLM 选择配置**（`_conf_schema.json` 新增 4 键，均带 type，schema 装载期
  守卫 `tests/test_schema.py` 复刻 AstrBot 解析规则）：`prompt_llm_enabled`
  （默认开）、`prompt_llm_provider`（提供商 ID，留空 = AstrBot 当前默认对话
  模型；解析序：显式 ID → `get_using_provider_async` → 任一 chat provider）、
  `prompt_llm_timeout`（默认 30s）、`variations_enabled`（默认开）。
- **调用链**：抽卡主链路（`main._produce`）与工坊试画/补图（`webui_api._run_job`）
  统一先经 `prompt_gen.build_generation_prompt` 产提示词，再传给
  `draw.generate_portrait`（新增可选 `prompt` 参数，留 None 保持旧行为）；
  两条链路的提示词与来源（llm/local/static）都记入插件日志。
- **工坊前端**：配置页新增「提示词与变化」分区；「提示词用对话模型」为下拉
  （新端点 `GET /llm_providers` 列出全部 chat provider 的 id 与模型名，可
  filterable/手填，留空=默认）。`build_zip.ps1` includeList 与 `main.py`
  热重载列表已同步加入 `prompt_gen`。
- **测试**：新增 `tests/test_prompt_gen.py`（决定论/分布非退化/体型大权重保持/
  本地指令结构/清洗/元提示词/无 astrbot 环境兜底）、`tests/test_schema.py`
  （每节点 type 白名单 + object 递归 + 新键齐全）；`test_draw` / `test_pool` /
  `test_card` / `test_html_integrity` 全过。

## v0.5.5 (2026-11-11)

修图生图工作流传参缺失 + 大图查看（版本 v0.5.4 -> v0.5.5）。

- **需求（用户，附萌绘日志）**：①图生图用错了工作流——「我配置的图生图工作流不是
  这个，不知道为什么你用的是配置的文生图工作流」；②上传的参考图和生成成功的立绘
  要能点击查看大图。
- **工作流传参缺失（根因）**：真机日志「未指定工作流，沿用本会话最近显式指定的
  文生图工作流=moss」→ moss 无图加载节点 → 图生图失败。根因是 `main._draw_cfg()`
  **漏了 `img2img_workflow` 键**——工坊配置页配的图生图工作流从未传到萌绘
  （draw.py 的解析链一直等着一个永远为空的键）。已补上。
- **顺带**：img2img 不再传 width/height（萌绘 llm_img2img 不收这两个参数，
  每次调用刷两条「丢弃 LLM 传入的未知参数」WARN）。
- **大图查看**：新端点 `GET /image/data`（路径经 _safe_data_file 校验、≤25MB，
  返回整图 data URL）+ 前端查看器弹窗——角色库卡片封面、立绘库缩略、编辑抽屉
  参考图、试画结果图的图片均可**点击放大**（zoom-in 光标 + 「点击查看大图」提示）；
  任务状态透传 src_path 供试画结果回看原图。

## v0.5.4 (2026-11-11)

角色库按作品筛选 + 卷胶囊重做 + 工具栏重排（版本 v0.5.3 -> v0.5.4）。

- **需求（用户）**：①角色库要能根据作品筛选；②卷标签那一排样式难看
  （挤在一起、贴着工具栏，「停用」字样像状态其实是按钮）。
- **作品筛选**：工具栏新增「作品」下拉（按 series 聚合、带数量如「原神 (5)」，
  filterable），与卷/分类/验证/关键词叠加过滤；「全部作品」空选项作占位；
  筛选变化回第 1 页。
- **卷胶囊重做**：旧的灰 tag + 「停用」文字按钮改为**胶囊**——卷名 + 条数 +
  启用开关（粉色描边、停用整颗半透明），状态与操作一眼可分。
- **工具栏重排**：模式切换/新增角色/刷新靠前，五个筛选在后——窄屏换行时
  不再把按钮孤行（旧版新增角色和刷新被挤到两行）。

## v0.5.3 (2026-11-11)

试画台参考图缩略墙 + 结果确认/舍弃 + 报错可读化（版本 v0.5.2 -> v0.5.3）。

- **需求（用户三点）**：①手动上传的角色图片要显示出来（可多张、可增删）；
  ②选一张作为本次参考图 → 试画即把该图与提示词发给萌绘重绘；
  ③结果图可确认或舍弃。
- **参考图缩略墙**：试画台图生图模式下展示该角色绑定的全部参考图缩略——
  点击选中为本次参考图（粉圈高亮 + 「本次参考」标），再点取消回按种子随机；
  每张可删（连带删文件，二次确认）；上传/拖入即绑定并自动选用。
- **结果操作**：「✓ 确认，存入立绘库」与「✗ 舍弃本次结果」（清预览不落库，
  萌绘侧原图保留在其图库）。
- **报错可读化**：萌绘失败返回（如「本次生图失败。请用一句话简短向用户说明…」）
  只取首句展示为「萌绘侧生成失败：<首句>（请检查所选图生图工作流与参考图是否
  匹配，详见萌绘日志）」，不再把给 LLM 的提示语尾巴原样吐出
  （`draw._first_sentence` + 测试）。

## v0.5.2 (2026-11-11)

拖拽上传改整页级路由（版本 v0.5.1 -> v0.5.2）。

- **现象（用户）**：拖拽上传没反应——旧版只有试画台/编辑抽屉里两个小虚线框能接
  drop，鼠标没对准松手就落到了 Dashboard 父页面（浏览器默认行为，页面还可能被
  打开成文件）。
- **修复**：document 级接管 dragover/drop——**整个工坊页面都能拖**，拖入时显示
  全屏虚线提示层（按当前页签标注绑定目标，如「→ 芙莉莲（本次按参考图重绘）」）；
  松手后按上下文路由：试画台（img2img 模式）→ 绑定参考图库 + 填入参考图；
  立绘库 → 绑定当前角色；编辑抽屉（img2img）→ 绑定；其他页签提示不接收并
  阻止浏览器打开文件。
- **双传防护**：小虚线框的处理在事件冒泡到 document 前已 preventDefault 标记，
  document 级路由见标记即跳过——⚠️ 实现上必须**先读 defaultPrevented 再
  preventDefault**（顺序反了会把自己的标记当成「已处理」而永远跳过路由，
  冒烟合成 DragEvent 实证踩过）。
- dataTransfer 兜底：从网页拖图片（files 可能为空）时改从 items 的 file 项取。

## v0.5.1 (2026-11-11)

工坊全局样式优化（版本 v0.5.0 -> v0.5.1）。

- **品牌主题**：Naive 主题全局注入「萌萌粉」主色（`#d63384`，暗色用亮粉 `#e879b5`）
  ——菜单选中、开关、按钮、下拉等控件统一品牌色，不再混用默认绿；全局圆角 6px、
  卡片 10px。
- **页面底色**：浅色主题页面底改粉白 `#faf7fb`（侧栏纯白），与卡片分层；logo 改
  粉紫渐变文字。
- **细节**：细滚动条；作品卡/参考图卡悬停轻浮起 + 柔和投影；试画结果图带投影；
  拖拽区拖入时粉色高亮。
- **暗色主题**：跟随 Dashboard 的 isDark——darkTheme + 亮粉主色，自定义样式
  （bind-tip/卡片/渐变占位）均用透明度与图片实现，深浅两套实测目检通过。

## v0.5.0 (2026-11-11)

多参考图库 / 拖拽上传 / 角色与作品封面（版本 v0.4.0 -> v0.5.0，新功能系列）。

- **需求（用户）**：①立绘数量不够时也能按参考图图生图补画；②参考图可上传多张，
  之后可指定用哪张、也可以随机；③上传的图都要存起来；④角色封面、作品封面等的设置。
- **多参考图库**：条目 `strategy.refs`（路径数组）绑定每个角色的参考图集合，
  `strategy.ref` 为主参考（可空）。img2img 取图顺序：试画临时覆盖 → 主参考 →
  **按种子从 refs 随机选一张**（`draw.pick_ref`，确定性随机：同种子同图、文件已删自动跳过）
  → 没有可用参考图才报错。立绘不足时的补画（抽卡按需生成 / 立绘库「补一张」）
  因此天然支持按参考图图生图。
- **抽屉参考图管理**：img2img 条目的编辑抽屉新增参考图网格——上传（点击/拖拽）
  自动绑定进该角色、可多张；「设为主参考」写回 strategy.ref；「移除」可选删文件；
  主参考带 ★ 标记。
- **拖拽上传**：试画台与编辑抽屉的参考图区均支持拖拽上传（拖入即上传并绑定）；
  试画台上传/拖入的图自动同步绑进该角色参考图库。
- **角色封面**：条目新增 `cover` 字段；立绘库每张图「设为封面」（当前封面带 ★ 角标），
  角色库卡片与作品详情角色卡的缩略随之更新（cover 优先于首张立绘）。
- **作品封面**：`works_meta.json`（data 目录）按作品存储手动封面；作品详情新增
  「设置作品封面」——弹窗列出该作品角色的立绘候选，点击即设，可清除回退自动。
- **路径安全**：封面/参考图路径统一经 `_safe_data_file` 校验（必须落在 data 目录内
  且文件存在）；缩略缓存 mtime 失效。
- 端点新增：`/refs/list` `/refs/bind` `/refs/unbind` `/pools/set_cover`
  `/works/set_cover`。

## v0.4.0 (2026-11-11)

试画台支持图生图重绘与参考图上传；修转圈圈与缺返回按钮（版本 v0.3.6 -> v0.4.0，新功能系列）。

- **需求（用户四问）**：①立绘能否用图生图重绘；②文生图画不出时能否**手动上传角色图**
  走图生图；③这些图片都要能存起来；④试画台一直转圈圈 + 缺返回按钮。
- **试画台本次画法**：新增「本次画法」单选——跟随条目 / base 直出 / lora / **图生图重绘**；
  选图生图时可**上传参考图**（走桥的 upload 通道 → Dashboard multipart 转发 →
  `POST /refs/upload` 存入 data 目录 `refs/`，持久保留，路径直接可用于条目）
  或填 URL / 本地路径，并支持本次临时重绘强度；也可临时换 LoRA。
- **参数回写**：试画满意后「按本次参数保存到角色」——把本次用的画法/参考图/重绘强度
  写回条目（`draw.effective_entry` 深拷贝合并，纯函数 + 测试）。
- **图片存储**：上传的参考图落 `refs/` 持久保留（可反复用于该角色的图生图）；
  试画成功图走原有「存入立绘库」沉淀进立绘库。
- **转圈圈修复（根因 + 防呆）**：旧轮询 180s 硬编码、状态查询连续失败会静默轮询到超时、
  job_id 为空也照转——改为：等待上限跟随「生图超时」配置 +30s；状态查询连续失败
  4 次即报错停止；任务未创建成功立即报错；等待中显示**已等待秒数**并可「停止等待」
  （后台任务可能仍在跑，说明文案已注明）。
- **返回按钮**：试画台左上加「← 返回」，按进入来源回角色库/作品库（作品详情进入后
  返回仍停在原作品的角色卡页）。

## v0.3.6 (2026-11-11)

图生图能力判定改按新版萌绘逻辑（版本 v0.3.5 -> v0.3.6）。

- **背景（用户指正）**：「你确定吗，翻一下萌绘的代码，新版好像不是根据这个来的」。
  翻码证实：新版工作流（base_id 引用基础工作流库）节点定位**以解析为准**，
  配置条目上的 image_node 字段不参与（schema hint 明言留空自动查找 LoadImage）；
  而 `comfyui_workflows` 的 [支持图生图] 标记只看手填 image_node——对新版必然失真，
  这正是「图生图列表缺少图生图的」的根因。
- **新判定**（`draw.workflow_img2img_capable`，用户口径）：
  ① 绑定了基础工作流 → 查 `anima.workflow_store` 的解析注记里有没有图节点；
  ② 未绑定 → 名字带「图生图」；③ 手填 image_node 亦可用；
  绑定了但注记查询失败按可用兜底（不误伤）。
- **实现**：不再解析 `comfyui_workflows` 文本（连同 v0.3.4 的标记行解析一并废弃）；
  `/workflows` 改为经 `context.get_registered_star("astrbot_plugin_comfyui_anima").star_cls`
  直接读萌绘配置的 workflows 条目与 `workflow_store`（4.29.4 实测接口）。
  严格互斥下拉口径不变：文生图只列判定为纯文生图的，图生图只列可图生图的。
- `parse_workflow_list` 及其测试移除，替换为能力判定的六个用例。

## v0.3.5 (2026-11-11)

工作流下拉改严格互斥口径（版本 v0.3.4 -> v0.3.5）。

- **需求（用户）**：文生图就只拉取文生图，图生图就只拉取图生图——上一版
  「文生图显示全部（含 [支持图生图] 两用流）」的口径不对。
- **口径**：文生图工作流下拉只列 `[仅文生图]`；图生图工作流下拉只列
  `[支持图生图]`（配置页两个键 + 编辑抽屉的图生图选择，三处统一）。
- **空列表提示**：图生图下拉为空时给出说明——工作流需在**萌绘的工作流配置里
  声明图生图节点**（image_node）才会被标 [支持图生图]；没声明的即使实际能图生图
  也只会标 [仅文生图]，这类情况请在萌绘侧补声明，或在下拉里直接手输名称应急
  （filterable+tag 支持任意输入）。

## v0.3.4 (2026-11-11)

修工作流下拉的筛选错乱（版本 v0.3.3 -> v0.3.4）。

- **现象（用户）**：图生图和文生图的筛选搞错了。
- **根因 1**：`comfyui_workflows` 返回末尾的「默认工作流：」小节每行也是 `- ` 开头，
  解析器把它们当成了工作流条目（无标记的垃圾项混进下拉）。
- **根因 2**：萌绘的动漫工作流本身文生图/图生图**两用**（[支持图生图] = 带可选图节点），
  而旧标签把 [图生图] 贴在所有支持图生图的选项上——于是「文生图工作流」下拉里
  也全是 [图生图] 标记，与「图生图工作流」下拉看起来一样，像筛选没生效。
- **修复**：解析器只认「- 前缀 + [支持图生图]/[仅文生图] 标记」的行（默认工作流
  小节与缩进说明行排除，`draw.parse_workflow_list` 纯函数 + 测试守卫）；
  下拉标签简化为「名称 【动漫】」——筛选本身是对的：图生图下拉只留
  [支持图生图]（两用工作流也能文生图，所以文生图下拉显示全部）。
- **语义说明**：文生图下拉能看到你所有工作流是**有意为之**；如果某条是
  强制要图的图生图专用流，别选它作文生图工作流即可。

## v0.3.3 (2026-11-11)

补齐图生图工作流的配置项与配套功能（版本 v0.3.2 -> v0.3.3）。

- **需求（用户）**：缺少图生图工作流的配置项和相关功能。
- **全局配置**：`_conf_schema.json` 新增 `img2img_workflow`（图生图工作流）——
  条目未单独指定时的全局兜底，留空用萌绘默认图生图工作流。
- **工作流三级解析**（draw.py img2img 分支）：条目 `strategy.img2img_workflow`
  → 全局配置 `img2img_workflow` → 留空（萌绘默认）。顺带支持条目级
  `strategy.denoise` 覆盖全局重绘强度（逐角色调 0.2~0.95）。
- **配套功能**：新端点 `GET /workflows` 转发萌绘 `comfyui_workflows`（该工具只收
  event，传桩事件；15s 超时），解析 `- 名称 [支持图生图] 【Anima】` 行；
  配置页的「文生图/图生图工作流」与编辑抽屉的图生图工作流全部改为**下拉选择**
  （标注 [图生图]/[仅文生图]/【动漫】，filterable+tag 支持手输任意名，clearable
  清空回落默认）——不再盲填工作流名。萌绘未装/查询失败时下拉为空、手输兜底。
- 细节：n-select clearable 产生的 null 在后端 `_coerce` 归一为空串（存回落语义）。

## v0.3.2 (2026-11-11)

工坊角色库卡片/列表双视图 + 三处修复（版本 v0.3.1 -> v0.3.2）。

- **需求（用户）**：①头部版本号显示 v?；②角色库里没法查看立绘列表；
  ③角色库做成卡片形式和列表形式、默认卡片、加分页。
- **v? 根因**：`_version_of` 找的是 `plugin._plugin_version()`——那是 main.py 的
  模块级函数而非类方法，hasattr 永远 False。改为 webui_api 直接读 metadata.yaml
  （带 v 前缀返回）。
- **角色库双视图**：卡片（默认）+ 列表切换；卡片墙展示立绘缩略（无立绘时用应援色
  渐变 + 名字首字）、tier/分类徽章、verified 开关（叠在封面右上）、
  试画/立绘/编辑/删除四操作；分页 12/页（筛选变化自动回第 1 页）。
- **立绘直达**：卡片、表格行、作品详情角色卡都有「立绘」按钮——跳立绘库并自动
  选中该角色（复用 galCharId 的 watch 装载）。
- **后端**：`/pools` 每条目带首张立绘缩略（`/works` 角色卡同步）；缩略图加
  mtime 缓存（`_thumb_cached`），避免每次装载全量重编码。

## v0.3.1 (2026-11-11)

种子卷新增鸣潮与异环角色（版本 v0.3.0 -> v0.3.1）。

- **需求（用户）**：加异环和鸣潮的角色，优先级高。
- **鸣潮 12 位**（base 策略，外观 tag 按各自稳定特征精修）：
  维里奈/今汐/椿/卡提希娅（S），吟霖/长离/折枝/珂莱塔/安可/菲比/坎特蕾拉/赞妮（A）。
- **异环 4 位**（首批公布的确认女角色 + 高人气位）：娜娜莉（红发猫耳，S）、
  薄荷（A）、早雾（S）、安魂曲（S）。tags 只写角色 tag + 系列 tag
  （`neverness to everness`）——外观资料不足不凭记忆硬写，角色 tag 是否被底模认识
  交给工坊试画实证，不认识就补参考图走 img2img。
- **种子卷合并机制（关键）**：`install_seed_pool` 从「只装缺失卷」升级为
  「缺失卷整卷安装 + 已有卷按 id 合并新条目」——种子卷更新（如本次鸣潮/异环）
  会自动追加进已装机用户的 data 卷；id 已存在的一律以用户卷为准，**绝不覆盖**。
  升级后重启 AstrBot 即可看到新角色（全部 verified:false，试画验证后进抽卡池）。
- 种子卷规模 20 → 36；`tests/test_pool.py` 新增合并语义与种子卷完整性守卫。

## v0.3.0 (2026-11-11)

工坊新增「作品库」页签（版本 v0.2.4 -> v0.3.0，新功能系列）。

- **需求（用户）**：加一个作品库页面，卡片形式（原神、鸣潮、葬送的芙莉莲等），
  点进去是角色卡片列表。
- **后端** `GET /works`：按条目 `series` 聚合作品——总数/已验证数/立绘数、
  分类与应援色取自条目、封面取该作品第一个有立绘角色的缩略图（320px）；
  角色按「已验证优先」排序；没有 series 的条目不进作品库（角色库仍可见）。
- **前端**：作品卡片墙（封面图 / 无立绘时用应援色渐变 + 作品名前两字占位）→
  点进角色卡片墙（缩略图、tier/验证徽章、立绘数、编辑入口）→ 点角色直接跳
  试画台并选中该角色；「← 返回作品列表」。

## v0.2.4 (2026-11-11)

修复真机「整页都是代码」（版本 v0.2.3 -> v0.2.4）。

- **现象（真机）**：从后台打开工坊，整个页面显示为源代码文本。
- **根因（本地沙箱 1:1 复现实证）**：Dashboard 注入桥标签的实现是
  `html.replace("</body>", 桥标签 + "</body>", 1)` —— 取**第一个**匹配；
  v0.2.3 在主脚本的注释里写了字面量 `</body>`（描述注入时机），服务端注入就命中
  注释里的字面量，桥标签自带的 `</script>` 把主脚本拦腰截断，剩余 JS 被浏览器
  当正文渲染——整页源码。
- **修复**：改写注释去掉该字面量，全文件唯一 `</body>` 是真闭合标签。
- **防回归**：新增 `tests/test_html_integrity.py`（8 项断言：闭合字面量全文件唯一 /
  script 开闭平衡 / 主脚本内无闭合字面量 / 结构次序 / 关键钩子仍在）；
  沙箱 iframe + 服务端注入模拟复验：完整渲染、零代码泄漏。

## v0.2.3 (2026-11-11)

修复真机上工坊「桥未检测到 + 页面全空」（版本 v0.2.2 -> v0.2.3）。

- **现象（真机）**：从 Dashboard 打开工坊显示「未检测到 AstrBot 桥」横幅，配置页等
  全部为空。
- **根因**：Dashboard 在 `</body>` 前**自动注入** `bridge-sdk.js`
  （`plugin_page_service.process_plugin_page_html`），执行时机晚于页面自身脚本；
  旧实现「轮询 3 秒等不到桥就降级内置桩并挂载」——注入稍慢就整页跑在桩上
  （所有 GET 返回空对象），且「桥缺失」横幅是 setup 时一次性计算的，桥晚到也不会消失。
- **修复**：改为 box member_panel 同款的成熟模式——每 120ms 轮询桥对象、
  **找到才挂载**（上限 4 秒）；等不到则整页替换为友好错误提示
  （提示从插件拓展页打开），废弃内置桩降级。横幅随之删除。
- 冒烟双路径复验：注入假桥 → 正常挂载、配置页 14 项渲染 + 保存载荷类型正确；
  不注桥 → 4 秒后出现错误提示文案。

## v0.2.2 (2026-11-11)

工坊新增「配置」页签（版本 v0.2.1 -> v0.2.2）。

- **需求（用户）**：WebUI 里没有配置项——补上。
- **后端**：`GET/POST /config`，读 `_conf_schema.json` 驱动；写回走白名单 + 类型收敛
  （int/float/bool/string，options 取值校验），schema 外的键一律拒绝（防越权），
  `save_config()` 落盘；失败返回 skipped 明细（星语 `_config_set_core` 同款思路）。
- **前端**：「配置」页签按「基础 / 萌绘生图」两组渲染全部配置项，控件按 schema 类型
  自动选择（bool→开关、int/float→数字框、options→下拉、多行文本→textarea、
  其余→输入框），每项带 hint 说明；`group_pools` 不在此页重复展示（归「分群绑定」页签）。
- 配置改动即时生效；改「种子盐值」会洗牌所有人当天抽卡结果（hint 已注明）。

## v0.2.1 (2026-11-11)

修复工坊页面视图重叠（版本 v0.2.0 -> v0.2.1）。

- **现象**：浏览器冒烟发现角色库表格与立绘库网格同时出现、内容各渲染两份；
  切换菜单后旧视图残留，四个视图叠加显示。
- **根因**：in-DOM 模板里用 `<template v-if>` 包裹四个视图分块，而它们都在
  naive `n-space` 的默认槽里——n-space 对 `<template>` 分片的槽内容会重复渲染
  且 `v-if` 条件失效（in-DOM 模板已知坑的新变体，本地截图与 DOM 计数实证：
  `.n-data-table` ×2、`.n-grid` ×2）。头部条形区没有 template 包裹，渲染正常。
- **修复**：四个视图分块与抽屉里的 img2img 条件块全部改为 `<div v-if>` 包裹；
  冒烟复验：三视图互斥、各渲染一份、立绘库卡片数正确（2 张）。
- v0.2.0 本地包从未发布（含此缺陷），按打包纪律作废保留在 `dist/`。

## v0.2.0 (2026-11-11)

角色库工坊 WebUI（版本 v0.1.0 -> v0.2.0）。

- **需求（用户）**：试画、角色库管理这些操作都应该在 WebUI 里做，不该做成聊天指令
  ——v0.1.0 的 `/老婆试画` 过渡指令撤销。
- **新增插件 Page「角色库工坊」**（`pages/waifu-console/` 单文件 Vue3+NaiveUI，
  box member_panel 同款形态；`webui_api.py` 后端 13 条路由，桥接信封 `{"status":"ok"}`）：
  - **角色库**：卷/分类/验证/关键词筛选，新增与编辑抽屉（含画法策略三选一与各自
    专属字段、应援色取色器）、verified 开关、跨卷 id 查重、两段式删除确认
    （sandbox 无 confirm/alert）；
  - **试画台**：选角色 → 后台 job 生成 → 前端轮询（1.5s 间隔，180s 超时）→ 预览图；
    「画对了，标记 verified」与「存入立绘库」一键闭环；
  - **立绘库**：按角色图集缩略图网格（含孤立图发现）、两段式删图、单角色「补一张」
    （成功即归档）；
  - **分群绑定**：`group_pools` 多行文本编辑 + 解析预览 + 即时写回插件配置
    （schema 白名单键，`save_config()`）。
- **试画的事件问题（关键实现）**：萌绘 handler 会 `isinstance(event, AstrMessageEvent)`
  校验并在无效时回落其 `_last_event`（可能是任意会话的最后一条消息）。工坊试画合成
  一个最小桩事件（`platform=webui`，`session_id=moe_waifu_workshop`），保证不借用聊天
  会话上下文；构造失败回落 None（退化为萌绘默认行为）。
- **试画 job 内存管理**：`plugin._jobs` 字典 + `asyncio.create_task`，上限 40 个、
  满时清最旧的非运行 job；job 状态接口不回传 `src_path`（服务端持有，归档接口专用）。
- **删除立绘**：相对路径白名单形状校验（`portraits/<id>/<file>`，禁 `..` 穿越）后
  删文件 + 删 `portraits` 表行；低于配额的角色恢复按需补生。
- **打包**：`$includeList` 增补 `webui_api.py` 与 `pages`（含 vendored
  `vue.global.prod.js` / `naive-ui.min.js`，取自 moe_box member_panel 同源资产）；
  顶层 .py 守卫会拦截漏列。

## v0.1.0 (2026-11-11)

首个发布版本：萌萌今日老婆（版本从 v0.1.0 起计数）。

- **玩法**：`/今日老婆`（别名 `/老婆`）一人一天一位，种子决定论
  （SHA-256(date|uid|salt|nonce)，重启不变）；`/换老婆` 每日限次重抽；
  `/老婆帮助` 帮助。
- **立绘库**：每角色配额（默认 5 张）。未满配额时群聊首抽触发生成并存档，
  当日已生成直接复用（同群同款共享同一张图）；满配额后按种子取模从库存取图，
  **零绘图秒出**，对萌绘零依赖。立绘只增不淘汰，WebUI 删图后自动恢复补生（M2）。
- **萌绘联动（硬依赖）**：走 `comfyui_draw` / `comfyui_img2img` 的 `external=True`
  契约（v7.7.58+）；`source` 只作审计标识；`raw_prompt=True` 直接使用库里精修的
  英文 danbooru tag。**需要生图而萌绘不可用 → 报错不出卡，不做无图降级**
  （立绘即产品本体）。
- **策略分派**：`base`（底模原生认识的角色 tag）/ `lora`（走萌绘 loras 参数）/
  `img2img`（官方立绘参考图 + denoise 0.65，覆盖底模不认识的冷门角色）。
- **角色库**：不打包死库——包内仅 20 条种子卷（动漫 8 / gal 4 / 游戏 8），首启复制到
  `data/plugin_data/astrbot_plugin_moe_waifu/pools/`，此后 data 目录唯一真源；
  分卷分类（anime/gal/game/other）；`group_pools` 分群绑定卷；只有 verified
  角色参与抽卡；`/老婆试画`（管理员）过渡精修端点。
- **卡片**：纯 Pillow 700×1200 竖版，立绘全幅打底 + 角色应援色渐变遮罩 + 白字信息面板
  （名字楷体 / 分类与稀有度徽章 / 印象语 / 今日同款 N 人 / 第 N 次抽到她 / 重抽标）；
  缺立绘拒绝渲染。
- **存储**：SQLite 五表（draws / user_char_counts / char_stats / portraits /
  draw_jobs），同步 sqlite3 + 公开方法串行化（星语同款）；卡图 90 天自动清理。

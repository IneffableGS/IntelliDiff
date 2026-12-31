# IntelliDiff Design System（瑞智核芯 • 智核比对）

唯一的前端视觉规范。模式是 **Operate**：瑞智核芯 • 智核比对（RZCore · IntelliDiff）多格式内容与双版文档比对工作台（基准文档 × 目标文档，覆盖 PDF、图片、纯文本、Markdown、结构化数据与代码，并保留电子保单与产品说明书行业预设）。

最后更新：2026-12-15（三栏工作台顶栏：删除「跨页重排流」、右侧并列「同步缩放 / 同步滚动 / 高亮显示」、缩放上限 `200%`、核对/归档按钮去图标；此前完成信息架构、全局导航与工作台 UI/UX 系统化升级：左侧导航重组为独立主入口「＋ 新建对比」及 5 大可折叠分组「内容对比 / 业务核验 / 任务中心 / 系统管理 / 帮助与文档」，按 RBAC 角色动态过滤菜单；桌面端采用非覆盖式平滑伸缩布局 `240px ↔ 64px` / `220ms` 过渡且同步驱动主内容区与专业查看器重算，引擎状态移至「系统设置 → 系统诊断」实时探测；全站移除主标题/工作台标题/章节标题前装饰性 Icon 与大型网站式 `DirectoryFooter`，仅保留紧凑状态栏；专业格式工作台锁定对应引擎、移除冗余格式路由下拉并补齐直接粘贴对比、基准/目标互换、参数记忆、常用模板、任务恢复与 `Ctrl+K` 快速跳转面板）。此前 2026-12-15 全系统品牌统一更名为「瑞智核芯 • 智核比对」/ `IntelliDiff` / `RZCore · IntelliDiff`；此前 2026-12-11 手动跑批时间范围配置栏；此前 2026-12-10（差异侧边栏完成前保留搜索与分类、移除「高亮差异」开关；此前 2026-12-09（新增对比工作台独立可观测双面板——「JSON 对比结果」与「AI 调用情况」默认折叠且支持独立展开；批量任务告警推送新增独立「源 JSON 附件」开关与发送前 5 格附件摘要校验卡；承接 2026-12-07 通用文档比对体系重塑：全站品牌与界面命名统一为「瑞智核芯 • 通用文档比对」，双版比对角色统一为「基准文档」与「目标文档」，主工作区标题更新为「双版文档对比」，文档类型切换按「自动识别 | 通用文档 | 电子保单 | 产品说明书」排序，保留行业特化预设插件能力；同步双屏画布精确高亮保护 + Engine v3.0 Phase 3：双屏画布支持按需字符级精确 BBox 与五级低噪分层高亮框——`critical`/`substantive` 沿用樱桃红 `--color-danger` 实线 `2px`、`review` 沿用品牌蓝 `--color-brand-600` 实线 `2px`、`informational`/`noise` 沿用中性灰 `--color-ink-400` 虚线 `1px`，严格零新增色相并保持 `2px` 微倒角；对面积超过单页 `50%` 或无局部定位意义的整页/技术类差异，默认不渲染半透明红底遮罩，仅在选中该差异卡片时以 `1px` 细虚线透明外框提示；侧边差异卡片自动将底层 SHA256 图像指纹转译为业务可读的局部图像位置说明）。在严格保留冷白纯蓝 `@theme` 品牌色板（`#2563eb`）、六字体协同体系（汇文明朝体 / Adobe Jenson Pro / 源云明体 / 思源黑体 / Inter / Geist Mono）及全部底层业务契约的前提下，全站升级为**建筑级高通透切割玻璃（Cut-Glass）× 光学景深虚实网格衬底**系统：所有主模块容器强制直角（`border-radius: 0`）并点缀四角 `8×8px` `1px` 品牌蓝 L 型建筑刻度角标；仅非主模块的局部控件保留 `2px–4px` 极克制微倒角；顶部主导航升级为**无外框悬空发丝轨道 + Uiverse 蓝光游标（方案 01）**，页内单选与筛选组升级为**无外框四角准星框（方案 03，支持横向与纵向）**，并全站定点引入源自 Uiverse `alexmaracinaru/empty-moose-12`（MIT）的无底框下划线箭头 CTA 组件 `CtaArrowButton`（6 处精确落点）。对比验证工作态使用三栏语义对比工作台，不再挂载首屏扇形卡。

视觉系统以 `src/index.css` 的冷白与纯蓝 `@theme` 色板为核心（品牌强调色 `#2563eb` / `--color-brand-600`）。页面底由三层光学景深衬底（`OpticalDepthBackdrop`）构成：`#eef5fe → #f6faff → #f2f7fe` 冷白柔光基底 + 两处缓慢漂移的钴蓝/天蓝弥散光斑（`blur(95px–110px)`）+ `2%` 极细 SVG `fractalNoise` 颗粒层 + `80px` 清晰焦点网格（`#2563eb` 13% 发丝线与 `7px` 交点十字准星）+ `80px` 失焦散景模糊网格（`blur(3.2px)`），在画面局部自然形成「清晰 → 模糊 → 消失」的景深层次；主面板采用 `135deg` `rgba(255,255,255,0.34) → rgba(235,244,255,0.16)`、`blur(22px) saturate(185%)` 切割玻璃与 `@supports not (backdrop-filter)` 降级方案，令底层景深网格清晰穿透产生折射。

## Design Philosophy

复核人要在一屏里完成登录、上传、双版比对、定位和归档。界面保持明亮、通透、有建筑精密感、可长时间无疲劳扫读。

- **冷白纯蓝与克制语义**：冰白底（`#eef5fe`–`#f6faff` + 三层光学景深虚实网格）承担全局折射衬底，纯蓝（`#2563eb`）只承担品牌标记、主按钮、当前步骤、准星游标、建筑刻度角标、焦点环与链接。
- **中性双端对比原则**：基准文档与目标文档信息统一使用默认文本色（`ink-900` / `ink-700`）与中性玻璃底色，不以绿/红区分基准与目标版本；绿表达通过，樱桃红（`#D2042D`）表达警告、严重、印章页提示、失败与真实差异。
- **建筑级高通透切割玻璃（Cut-Glass）、直角硬约束与无编号英文眉标**：主模块容器（`.glass-panel` / `.dir-sheet` / `.wb-glass-panel` / `.wb-glass-card` / `.wb-glass-well` / `.wb-glass-kpi` / `.wb-matrix-wrap` / `.wb-card` / `.wb-code` / `.wb-login-card` / `.wb-collage-card` / 双屏画布容器与表格外框）四角严格 `border-radius: 0`，辅以顶部与左侧 `1px` 镜面亮边、`rgba(15,23,42,0.075)` 发丝外环及四角 `8×8px` `1px` 品牌蓝 L 型刻度线（`rgba(37,99,235,0.42)`）；仅非主模块的局部元素（按钮、输入、徽章、芯片、图标徽标、弹窗/下拉浮层）允许 `2px–4px` 克制微倒角。**全站严禁使用「编号 + 全大写英文」装饰眉标**，各页面与模块直接使用简洁清晰的中文主标题与必要的中文业务说明。
- **纵向舒展与去嵌套化（Hairline Grid）**：主内容柱放宽至 `1280px`，模块纵向间距收敛于 `28px–36px`（`space-y-8 sm:space-y-9`）；数据源上传槽位与 KPI 区块统一采用 `1px` 发丝线内部切分（`.wb-hairline-grid` / `.wb-hairline-cell`），大幅减少「卡片套卡片」冗余嵌套。
- **无装饰性标题图标与紧凑状态栏硬约束（2026-12-15 固化）**：
  - 全系统页面主标题（`h2.wb-title`）、工作台标题及内容区章节标题（`h3.wb-subtitle`）前严禁放置装饰性图标或 `GlassIconBadge`，统一通过六字体体系的字号、字重与间距建立清晰视觉层级；仅保留导航图标、操作按钮图标、文件类型图标、状态徽章图标、差异标记与品牌 Logo。
  - 专业对比、业务核验、任务中心、系统设置与帮助文档页面一律不挂载大型网站式多栏 `DirectoryFooter`，仅在工作台底部保留紧凑状态栏（`AppShell` Zone 5）。
  - 桌面端（`≥ 1024px`）左侧导航栏（`SidebarNav`）采用**非覆盖式 Flex 伸缩布局**（展开 `240px` ↔ 折叠 `64px`，`220ms cubic-bezier(0.22, 1, 0.36, 1)` 平滑过渡，主内容区 `flex-1 min-w-0` 同步自适应且在过渡结束后触发 `resize` 通知画布/图表重算，严格零遮挡、零跳动、零横向溢出）；侧栏展开态与移动抽屉品牌 Logo 视觉高 `h-12`（`48px`），折叠态 `h-10` 且 `max-w-[2.75rem]` 防溢出；系统名三行堆叠为「瑞智核芯 / 智核比对 / IntelliDiff」（`.wb-sidebar-brand-stack`）；主导航 `.wb-sidebar-nav` **隐藏垂直滚动条**（仍可滚轮滚动）。引擎连接状态移至「系统设置 → 系统诊断」真实探测，不在侧边栏底部展示。顶栏面包屑「/」后的页面标题使用衬线体（`font-serif` / `--font-serif` 源云明体栈）；顶栏不展示「专注模式」按钮；顶栏「快速跳转」按钮**不展示** `Ctrl+K` `kbd` 角标；侧栏展开态顶部**不展示**「收起导航栏」按钮（`[` 快捷键仍可切换侧栏展开/折叠）；底部工作台状态栏**不展示**引擎版本标识与快捷键提示（仅保留格式、状态与耗时）。
  - 左侧导航统一组织为独立主入口「＋ 新建对比」+ 5 大可折叠持久化分组（`内容对比` / `业务核验` / `任务中心` / `系统管理` / 分隔线 + `帮助与文档`：`使用指南 | 更新日志 | 关于系统`，**侧栏不再挂载「实施指南」**，该页仍可由页脚 / 使用指南内链进入 `/guides`），并由 `navPolicy.ts` 按 RBAC 角色（`viewer / reviewer / admin`）动态过滤菜单。
- **舒展排版与留白节奏**：全站保持 `≥ 12px` 可读字号底线（正文 `15.5px / 1.72`，元信息 `13.5px / 1.62`，表格 `14px / 1.6`），六字体分工保持不变。

## Visual Direction

场景：质检人员在办公室显示器前长时间扫差异。环境光是普通室内光，界面坚持高明度亮色光学玻璃体系，不使用深色控制台，也不引入紫色/紫罗兰色板或 3D/WebGL 装饰特效。

| 测量对象 | 实测 / Token 值 | 工作台用法 |
|---|---|---|
| 光学景深衬底 | `#eef5fe → #f6faff → #f2f7fe` 基底 + 2 处缓慢漂移钴蓝/天蓝光斑（`blur(95px–110px)`）+ `2%` `fractalNoise` 噪点 + `80px` 清晰焦点网格（`#2563eb` 13% + `7px` 十字准星）+ `80px` 失焦散景模糊网格（`1.5px`、`blur(3.2px)`） | `OpticalDepthBackdrop`（`.wb-optical-backdrop`），为全站高通透切割玻璃提供「清晰 → 模糊 → 消失」折射景深 |
| 正文色 | `#334155`（`ink-700`） / `#475569`（`ink-600`） | 正文段落与次要元信息，对比度满足 WCAG AA ≥ 4.5:1 |
| 强文字 | `#0b1220`（`ink-900`） / `#182235`（`ink-800`） | 标题、当前导航、主业务数据 |
| 输入 / 下拉控件 | `rgba(255, 255, 255, 0.34)` + `blur(10px) saturate(150%)`，高 `42px`，微倒角 `3px`，发丝外环 + 轻内凹阴影；`select.wb-input` 采用 `appearance: none` 自定义居中下拉箭头 | `.wb-input`、搜索框、筛选下拉与表单域 |
| 凹陷玻璃井 | `135deg` `rgba(232,242,255,0.22) → rgba(244,249,255,0.12)` + `blur(12px) saturate(155%)`，严格直角 `0px`，顶/左镜面高光 + 轻内凹影 + 发丝外边 | `.wb-glass-well`、工具条、筛选区、设置分区 |
| 强调色 | `#2563eb`（`--color-brand-600`） | 主按钮、蓝光游标、准星角标、建筑刻度、焦点环与交互链接 |
| 焦点环 | `0 0 0 1px #2563eb, 0 0 0 4px color-mix(in srgb, #2563eb 18%, transparent)` | 全局 `:focus-visible` 与 `.wb-input:focus` |
| 主面板切割玻璃 | `--glass-bg-panel`（`135deg` `0.34 → 0.16`）、`blur(22px) saturate(185%)`、严格直角 `0px`、顶/左 `1px` 镜面亮边、`rgba(15,23,42,0.075)` 发丝外环 + 四角 `8×8px` `1px` 品牌蓝 L 刻度线 | `.glass-panel` / `.dir-sheet` / `.wb-glass-panel` / `.wb-login-card` |
| 子卡片与发丝网格 | `.wb-glass-card` / `.wb-card` / `.wb-matrix-wrap` 严格 `0px` 直角；KPI 与双侧上传槽采用 `.wb-hairline-grid`（`gap: 1px` 发丝切分）避免卡片套卡片 | 嵌套数据区、KPI 指标带、双端上传槽位 |
| 顶栏主导航（方案 01） | 无外框无底盒 `.wb-nav-rail`，底部两端渐隐 `1px` 发丝轨道基线；选中项通过 `ResizeObserver` 驱动 `.wb-nav-glider`（`cubic-bezier(0.37, 1.95, 0.66, 0.56)`、`2px` 品牌蓝亮条 + 光晕核 + 向上渐隐淡蓝光束） | `DirectoryFloatingPillNav`（5 项主导航，移动端 `grid-cols-5`） |
| 页内单选组（方案 03） | 无外框无底槽 `.wb-radio-group`（支持 `horizontal` / `vertical`）；选中态为 `ResizeObserver` 驱动的弹性准星聚焦框（四角 `7×7px` `1.5px` `#2563eb` L 括号 + `5.5%` 淡纯蓝内光，未选 `ink-600` / 悬停 `ink-900` / 选中 `brand-700 (600)`） | `GlassRadioGroup`（`.wb-radio-group` / `.wb-glider`） |
| 无底框箭头 CTA | 无底色无边框 `.wb-cta-arrow`，字距 `0.12em`，悬停文字转 `#2563eb`、底部 `1.5px` 纯蓝下划线自左向右展开（`scaleX(0→1)`）、长箭头 SVG 滑移（`translateX(-8px→0)`，按下 `scale(0.9)`） | `CtaArrowButton`（源自 Uiverse `alexmaracinaru/empty-moose-12` MIT，6 处定点跳转/展开操作） |
| 微倒角局部控件 | 按钮/输入/芯片/图标 `3px`、状态徽章/实时芯片/kbd `2px`、弹窗与下拉浮层 `4px` | `.wb-btn-*`、`.wb-input`、`.wb-badge`、`.wb-chip`、`.wb-glass-icon`、`.wb-glass-modal` |
| 数字与指标 | `Inter` `--font-num` `12.5–28px`，`tabular-nums lining-nums` | `.wb-kpi-value`、`.wb-count`、`.wb-num`、`.wb-data`、SVG 图表 |
| 缓动 | `cubic-bezier(0.37,1.95,0.66,0.56)`（游标/准星弹性）/ `cubic-bezier(.22,1,.36,1)` / `cubic-bezier(.2,.7,.2,1)` | 导航游标、准星聚焦框、显隐与图表绘制 |

不带走：居中 540px 作品集窄栏、暗黑控制台主调、紫色/紫罗兰色板、3D 模型或 WebGL/GLSL 着色器特效、底部重度雾化遮罩。

## Color System

全部定义在 `src/index.css` 的 `@theme`。Tailwind 用法是去掉 `--color-` 前缀，例如 `bg-surface-1`、`text-ink-900`、`bg-brand-600`。

### 表面与边框基色

| Token | HEX | 用途 |
|---|---|---|
| `--color-surface-0` | `#ffffff` | 高光基底、激活态芯片与焦点输入框白底 |
| `--color-surface-1` | `#fbfdff` | 浅白基调 |
| `--color-surface-2` | `#f1f5fb` | 代码区底、中性矩阵列头、次级底色 |
| `--color-surface-3` | `#e6eef9` | 进度条轨道、按钮轻悬停底 |
| `--color-border-subtle` | `#e2e9f3` | 表格分隔线与内部分隔 |
| `--color-border-strong` | `#d5e0ef` | 表头下划线、页脚分隔、区块分割线 |

### 文字

| Token | HEX | 用途 |
|---|---|---|
| `--color-ink-900` | `#0b1220` | 标题、当前步骤、主数据 |
| `--color-ink-800` | `#182235` | 接近纯黑的正文强调与业务数值 |
| `--color-ink-700` | `#334155` | 正文与列表说明 |
| `--color-ink-600` | `#475569` | 次要说明、表单占位符（对比度 ≥ 4.5:1） |
| `--color-ink-500` | `#475569` | 与 ink-600 相同，兼容旧类名 |
| `--color-ink-400` | `#5c687a` | 眉标、刻度文字与最弱可读提示 |

不要用 `#a3a3a3` 做可读文字。

### 蓝色与语义色

| Token | HEX | 用途 |
|---|---|---|
| `--color-brand-50` | `#eff6ff` | 极浅选中底、矩阵偶行 |
| `--color-brand-100` | `#dbeafe` | 品牌徽章底、矩阵默认表头 |
| `--color-brand-200` | `#bfdbfe` | 浅色伴随、矩阵表头分隔 |
| `--color-brand-400` | `#3b82f6` | 主按钮高光起色、焦点线 |
| `--color-brand-600` | `#2563eb` | 主按钮、品牌蓝标记、当前蓝点 |
| `--color-brand-700` | `#1d4ed8` | 主按钮悬停、选中名称 |
| `--color-brand-800` | `#1e40af` | 主按钮按下、品牌徽章字 |
| `--color-brand-900` | `#1e3a8a` | 少量深色品牌字 |

| 语义 Token | HEX | 软底 | 分隔 | 用途 |
|---|---|---|---|---|
| `--color-success` | `#0a7d32` | `#eef8f2` | `#c5e4d0` | 通过、一致 |
| `--color-warning` | `#D2042D` | `#fdf2f4` | `#f0c4cc` | 警告、严重、待复测、单边预核对、印章页提示（樱桃红） |
| `--color-danger` | `#D2042D` | `#fdf2f4` | `#f0c4cc` | 失败、致命、实际比对差异与不一致（与 warning 同色樱桃红） |
| `--color-orange-bright` | `#f97316` | — | — | 更新日志「架构调整」分类标题亮橙强调色 |
| `--color-roadmap-ui` | `#0d9488` | — | — | 更新日志「界面与交互」分类标题明亮冷青绿 |
| `--color-roadmap-engine` | `#0ea5e9` | — | — | 更新日志「比对引擎」分类标题明亮天蓝 |
| `--color-roadmap-fix` | `#ef4444` | — | — | 更新日志「Bug 修复」分类标题明亮柔红 |

基准文档与目标文档信息统一使用中性文本色（`ink-900` / `ink-700`）与中性底色，不以绿/红区分基准与目标版本。禁止引入紫色/紫罗兰色板、Three.js 3D 物体或 WebGL 特效。

## Glassmorphism Surface System

建筑级高通透切割玻璃（Cut-Glass）体系严格基于冷白与纯蓝色相，以**三层光学景深虚实网格衬底 + 严格直角主容器 + 四角建筑刻度线 + 顶/左 1px 镜面亮边**构建通透、精密且高可读的空间层次。工作台保持单层主容器，不使用退役的 `.dir-tray` 双重外框。

- **三层光学景深虚实网格衬底（`OpticalDepthBackdrop` / `.wb-optical-backdrop`）**：
  1. **底层基底与弥散光斑**：`body` 为 `#eef5fe → #f6faff → #f2f7fe` 冷白柔光渐变；`.wb-optical-glows` 承载两处缓慢漂移的钴蓝/天蓝径向光斑（`filter: blur(95px)` 与 `blur(110px)`）；`.wb-optical-noise` 叠加约 `2%` 不透明度的极细 SVG `fractalNoise` 颗粒层消除渐变断层。
  2. **清晰焦点网格层（`.wb-optical-grid-sharp`）**：`80px` 间距、`#2563eb`（`13%` 透明度）发丝线 + 交点 `7px` 十字准星（`+`），经多组非对称径向 `mask-image` 在左上、右中、左下局部清晰聚焦。
  3. **失焦散景模糊网格层（`.wb-optical-grid-bokeh`）**：同为 `80px` 对齐、`1.5px` 线宽并施加 `filter: blur(3.2px)`，通过错位径向蒙版分布在清晰区外缘与散景带；画面中央偏左、右上与右下自然淡出为纯净留白，形成「清晰 → 模糊 → 消失」的景深层次。`< 640px` 自动收敛光斑至 `blur(62px)`、散景网格至 `blur(2px)`、`background-attachment: scroll` 保障移动端帧率；`prefers-reduced-motion: reduce` 停止漂移动画。
- **模糊与圆角 Token（严格直角主模块 × 克制微倒角局部控件）**：
  - 模糊：`--glass-blur-xs` `blur(8px) saturate(145%)`、`--glass-blur-sm` `blur(12px) saturate(155%)`、`--glass-blur-md` `blur(16px) saturate(170%)`、`--glass-blur-lg` / `--glass-blur-panel` `blur(22px) saturate(185%)`；`< 640px` 收敛为 `6px–16px`；不支持 `backdrop-filter` 时自动通过 `@supports not (backdrop-filter: blur(1px))` 降级至 `0.88–0.96` 清晰浅底（无外框导航与单选组保持透明）。
  - 圆角：`--radius-panel: 0px`、`--radius-xl: 0px`（所有主面板、分区板、子卡、井、KPI、画布外框、表格外框、代码块、登录卡与扇形卡严格 `border-radius: 0`）；仅局部控件保留微倒角：`--radius-sm: 2px`（徽章/实时芯片/kbd/行高亮）、`--radius-md: 3px`（按钮/输入框/上传钮/分段/芯片/账号芯片/图标容器）、`--radius-lg: 4px`（模态弹窗与下拉浮层 `.wb-glass-modal`、`lg` 图标容器）。
- **四级建筑切割玻璃表面与发丝网格**：
  1. **Layer 1 主切割玻璃面板（`.glass-panel` / `.dir-sheet` / `.wb-glass-panel` / `.wb-card-lifted`）**：`135deg` 高通透渐变 `rgba(255,255,255,0.34) → rgba(235,244,255,0.16)`，`--glass-blur-panel`（`blur(22px) saturate(185%)`），严格 `0px` 直角，顶/左 `1px` 镜面亮边（`inset 0 1px 0 rgba(255,255,255,0.95), inset 1px 0 0 rgba(255,255,255,0.68)`），`rgba(15,23,42,0.075)` 发丝外环与轻柔漫反射阴影；`::before` 在四角自动绘制 `8×8px` `1px` 品牌蓝（`rgba(37,99,235,0.42)`）L 型建筑刻度线（注意不可在主面板本身施加 `overflow-x-auto` 以免裁切角标，应置于内部包装层）。
  2. **Layer 2 发丝切分网格与嵌套子面板（`.wb-hairline-grid` + `.wb-hairline-cell*` / `.glass-subcard` / `.wb-glass-card` / `.wb-card` / `.wb-glass-kpi` / `.wb-matrix-wrap`）**：
     - 数据源上传双槽、验收台账 4 枚放行 KPI、批量任务 4 枚指标带及逐页概览指标优先采用 `.wb-hairline-grid`（`gap: 1px; background: rgba(15,23,42,0.085)`）配合 `.wb-hairline-cell`（及 `-brand/-success/-warning/-danger` 语义淡染）取代独立套盒。
     - 独立子面板严格 `0px` 直角，底色 `135deg` `rgba(255,255,255,0.28) → rgba(238,246,255,0.14)`、`--glass-blur-md`。
  3. **Layer 3 凹陷切割玻璃井（`.wb-glass-well`）**：严格 `0px` 直角，`135deg` `rgba(232,242,255,0.22) → rgba(244,249,255,0.12)`，`--glass-blur-sm`，用于工具条、筛选区、调度信息条与设置分区。
  4. **Layer 4 悬浮层、登录卡与扇形卡**：
     - 弹窗与下拉浮层 `.wb-glass-modal`（`z-50`）：`135deg` `rgba(255,255,255,0.76) → rgba(240,247,255,0.60)`、`blur(28px) saturate(185%)`、微倒角 `4px`；遮罩 `.wb-glass-backdrop` 为 `blur(12px) saturate(150%)`。
     - 登录卡 `.wb-login-card`：严格 `0px` 直角 + 四角 `8×8px` 建筑刻度线，`135deg` `0.36 → 0.18`、`blur(26px) saturate(185%)`，保持全屏瑞众壁纸清晰透景。
     - 首屏扇形卡 `.wb-collage-card`：严格 `0px` 直角切割玻璃卡面与内部 `rounded-none` 纸面及进度轨，悬浮提示 `.wb-collage-caption` 为 `2px` 微倒角。
- **磨砂玻璃图标容器（`GlassIconBadge` / `.wb-glass-icon`）**：`sm`（`30px`、`3px`）、`md`（`36px`、`3px`）、`lg`（`44px`、`4px`），保留 5 组语义色调与四层光学质感。
- **顶部边缘氛围（`DirectoryEdgeScrims`）**：仅保留顶部 `h-14`（移动端 `h-8`）轻柔渐隐衬垫，为无外框悬空顶导航提供柔和衬底而不遮挡底层网格。

## Typography

整体排版定位：**人文编辑气质与金融级理性克制并存**。全站统一采用「**汇文明朝体 + Adobe Jenson Pro + 源云明体 + 思源黑体 + Inter + Geist Mono**」六字体协同体系，并将全站可读字号底线严格锁定在 `12px`（彻底清零 `9px / 10px / 11px` 极小字号），全面放大正文、次要元信息与表格行高。

### 六字体角色分工与边界

| 字体 | 核心定位与适用场景 | 对应 Token / 类名 | 严格约束与禁用范围 |
|---|---|---|---|
| **汇文明朝体 (`Huiwen-mincho`)** | 品牌视觉表达与文化质感主标题：Hero 品牌展示名、登录页主品牌标题、页脚品牌名 | `--font-display` / `.wb-display` | `font-weight: 400; font-synthesis: none`，禁止合成假粗体；严禁用于导航、按钮、正文、表单或表格 |
| **Adobe Jenson Pro**（未本机安装时由 **`EB Garamond`** 无缝承接） | 英文衬线标题、品牌标语与重点编辑展示（如 `or`、更新日志 L1 日期） | `--font-serif-en` / `.wb-serif-en`、`.wb-tagline`、`.wb-filetree-date`；并置于 `--font-display` 与 `--font-serif` 首位 | 仅用于英文标题、标语、更新日志日期及克制强调，不用于表格数据、KPI 数值或常规控件，也不做编号英文装饰眉标 |
| **源云明体 (`GenWanMin2`)** | 全站中文标题与重点文字：页面主标题（`h2`）、子分区与弹窗标题（`h3`）、重点强调语句、更新日志 L2 分类标题 | `--font-serif` / `.wb-title`、`.wb-subtitle`、`.wb-emphasis`、`.wb-filetree-category` | 与正文黑体形成明确温润的衬线层级锚点；不铺设到常规按钮、输入框或长段说明 |
| **思源黑体 (`Source Han Sans SC` / `Noto Sans SC`)** | 中文界面、正文段落、顶部导航、卡片常规标题、表单控件、表格内容及次要元信息 | `--font-sans` / `.wb-body`、`.wb-card-title`、`.wb-meta`、全局 `body` | 排在 `Inter` 之后作为全站中文主力阅读字，优先保障长时间高密度审阅的可读性与低视觉疲劳 |
| **Inter** | 英文正文、数字、核心 KPI 指标、百分比、图表刻度、保单号、日期时间及核对值 | `--font-num` / `.wb-kpi-value`、`.wb-num`、`.wb-data`、`.wb-count`、`.wb-matrix-value`；并置于 `--font-sans` 首位 | 全局启用 `tabular-nums lining-nums` 及 `"tnum" 1, "cv05" 1, "cv11" 1` |
| **Geist Mono** | 代码块、字段路径/XPath、任务与记录 ID、SHA256 哈希、对象存储前缀、规则/执行版本号、系统状态徽章与实时轮询芯片 | `--font-mono` / `.wb-mono`、`.wb-code`、`.wb-eyebrow`、`.wb-badge`、`.wb-chip-live`、`.wb-matrix-xpath`、`.wb-kbd` | 排在思源黑体之前使徽章/状态条中的代码、编号与数值呈现精致等宽质感；不用于大号 KPI 数值 |

### 字号、字重、行高与字间距规范（2026-11-26 升级后）

| 角色 / 类名 | 桌面端 (`≥ 640px`) | 平板 / 移动端 (`≤ 820px` / `< 640px`) | 字重 | 行高 | 字间距 | 字体与用途 |
|---|---|---|---|---|---|---|
| `.wb-display` | `2.25rem` (36px) | `1.75rem` (28px) `< 640px` | `400` | `1.2` | `0.025em` | Adobe Jenson Pro + 汇文明朝体；Hero 品牌展示名（登录页 `28–31px`、页脚 `21px`） |
| `.wb-tagline` | `1rem` (16px) | `0.9375rem` (15px) `< 640px` | `400` | `1.6` | `0.02em` | Adobe Jenson Pro + 源云明体；品牌标语与编辑副题 |
| `.wb-serif-en` | 随上下文 (`14–16px`) | 随上下文 | `500` | 继承 | `0.015em` | Adobe Jenson Pro；双语眉标（`Baseline PDF` / `Stack`）与登录分隔 `or` |
| `.wb-kpi-value` | `1.75rem` (28px) | `1.5rem` (24px) `≤ 820px` / `1.375rem` (22px) `< 640px` | `600` | `1.15` | `-0.028em` | Inter (`--font-num`)；KPI 卡片主数值（等宽数字） |
| `.wb-title` | `1.5rem` (24px) | `1.25rem` (20px) `< 640px` | `600` | `1.38` | `0.015em` | Adobe Jenson Pro + 源云明体；页面与主要分区标题（`h2`，`text-wrap: balance`） |
| `.wb-subtitle` | `1.125rem` (18px) | `1.0625rem` (17px) `< 640px` | `600` | `1.48` | `0.012em` | Adobe Jenson Pro + 源云明体；子区块、弹窗与面板标题（`h3`） |
| `.wb-emphasis` | 随上下文 | 随上下文 | `500` | 继承 | `0.015em` | Adobe Jenson Pro + 源云明体；行内中文重点强调词句 |
| `.wb-card-title` | `1rem` (16px) | `0.9375rem` (15px) `< 640px` | `600` | `1.5` | `-0.008em` | Inter + 思源黑体；卡片、控件组与清单分组标题 |
| `.wb-body` / `body` | `0.96875rem` (15.5px) | `0.9375rem` (15px) `< 640px` | `400` | `1.72` | `0.005em` | Inter + 思源黑体；正文段落与引导说明 |
| `--text-control` | `0.875rem` (14px) | `0.875rem` (14px) | `500` | `1` / `1.6` | `normal` | Inter + 思源黑体；按钮、输入框、分段控件、表格正文 |
| `.wb-meta` | `0.84375rem` (13.5px) | `0.8125rem` (13px) `< 640px` | `400` | `1.62` | `0.008em` | Inter + 思源黑体；次要说明、KPI 标签、表单提示（表头 `13px / 600`） |
| `.wb-data` | `0.875rem` (14px) | `0.84375rem` (13.5px) `< 640px` | `500` | `1.58` | `-0.006em` | Inter (`--font-num`)；保单号、日期时间、核对值与常规业务数据 |
| `.wb-mono` | `0.8125rem` (13px) | `0.8125rem` (13px) | `400` | `1.6` | `-0.01em` | Geist Mono；任务 ID、记录 UUID、SHA256 哈希、对象存储前缀、版本号与技术标识 |
| `.wb-eyebrow` | `0.78125rem` (12.5px) | `0.78125rem` (12.5px) | `500` | `1.4` | `0.05em` | Geist Mono；页脚分组标、排行序号与技术眉标 |
| `.wb-badge` / `.wb-chip-live` | `0.75rem` (12px) | `0.75rem` (12px) | `500` | `1.4` | `-0.005em` | Geist Mono + 思源黑体；状态徽章与实时轮询芯片（全站最小可读底线 `12px`） |
| `.wb-count` | `0.78125rem` (12.5px) | `0.78125rem` (12.5px) | `500` | `1.4` | `normal` | Inter (`--font-num`)；轻量计数与图表刻度 |

### 中英文混排与字体加载规则

1. **西文优先栈序**：拉丁字体始终置于中文字体之前（`Adobe Jenson Pro` → `汇文明朝体 / 源云明体`；`Inter` → `思源黑体`；`Geist Mono` → `思源黑体`）。
2. **Preconnect 与异步分片加载（`display=swap`）**：`index.html` 预连接 Google Fonts、jsDelivr 与 ZeoSeven FontsAPI，加载 `Inter`、`Noto Sans SC`、`Geist Mono`、`EB Garamond`、`Noto Serif SC`、`汇文明朝体` 与 `源云明体` WOFF2 分片；本机优先匹配 `"Adobe Jenson Pro"`。
3. **抗锯齿渲染**：`html` 开启 `-webkit-font-smoothing: antialiased; -moz-osx-font-smoothing: grayscale`；`body` 开启 `font-kerning: normal; text-rendering: optimizeLegibility; font-feature-settings: "cv05" 1, "cv11" 1`。

## Spacing System & Layout

| Token / 位置 | 桌面端 (`≥ 1024px`) | 平板 (`640–1023px`) | 移动端 (`< 640px`) | 用途 |
|---|---|---|---|---|
| `--layout-max-w` | `1280px` | `100%` | `100%` | 主内容柱最大宽度 |
| `--space-section` | `2.25rem` (36px) | `2.25rem` (36px) | `2rem` (32px) | 模块纵向间距（`space-y-8 sm:space-y-9`，`28–36px` 舒展节奏） |
| `--space-block` | `1.75rem` (28px) | `1.75rem` (28px) | `1.375rem` (22px) | 区块内子模块间距 |
| `--space-card-pad` | `1.5rem` (24px) | `1.25rem` (20px) | `1.125rem` (18px) | 标准卡片内边距 |
| `--space-sheet-pad` (`.wb-sheet-pad`) | `2rem` (32px) | `1.5rem` (24px) | `1.125rem` (18px) | `.dir-sheet` / `.glass-panel` 统一业务内边距 |
| `<main>` 外边距 | `px-10 pt-36 pb-24` | `px-8 pt-36 pb-24` | `px-4 pt-32 pb-24` | 适配无外框悬空顶导航、账号芯片与页脚呼吸 |
| `.wb-hairline-cell` / `.wb-glass-kpi` | `20px` / `20px 22px` | `20px` | `16px` | 发丝网格单元与指标内部留白 |
| `.wb-table` / `.wb-matrix` | `15px 18px` / `16px 18px` | `15px 18px` | `12px 14px`（table） | 表格与核心字段矩阵单元格内边距 |

布局约定：
- **统一三段式单行顶栏（`.wb-topbar` + 方案 01 无外框发丝轨道导航）**：固定于顶部 `fixed top-0 inset-x-0 z-40`（内容区 `max-w-[1440px] mx-auto px-4 sm:px-6 lg:px-10`），静息态完全透明让底层景深网格透出，向下滚动超 `24px` 时平滑切换为轻透磨砂玻璃底（`.wb-topbar.is-scrolled`，`blur(18px) saturate(165%)` + 底部 `1px` 发丝线）。桌面端（`≥ 1024px`）采用 `grid-cols-[1fr_auto_1fr] items-center h-16` 三列布局：
  - 左列（`justify-self-start`）：紧凑品牌锁区 `.wb-topbar-brand`（品牌 Logo 视觉高约 `26px` + `16px` `1px` 竖线分隔 + 汇文明朝体 `18px` `whitespace-nowrap`「瑞智核芯 • 智核比对」），点击回到 `/` 对比验证页；正文顶部不再重复渲染独立品牌大标题，`<main>` 顶部内边距收紧至 `pt-28 lg:pt-24`。
  - 中列（`justify-self-center`）：`DirectoryFloatingPillNav` 5 项主导航（`对比验证` / `批量任务` / `验收台账` / `系统设置` / `更新日志`），底部仅保留两端渐隐 `1px` 发丝基线；导航文字采用**源云明体（`--font-serif`）`16px / 500`（激活态 `600`）+ `0.06em` 字距、高 `44px`**；激活态由 `ResizeObserver` 实测驱动 Uiverse `june7011/kind-donkey-56`（MIT）弹性纯蓝游标（`cubic-bezier(0.37, 1.95, 0.66, 0.56)`、`2px` 品牌蓝亮线 + 光晕核 + 向上渐隐淡蓝光束）。
  - 右列（`justify-self-end`）：`OperatorIdentityBar`（`embedded` 模式常驻顶栏不随滚动隐藏），高 `40px`（`h-10`）微倒角 `.wb-account-chip`，点击展开 `4px` 微倒角 `.wb-glass-modal` 账号菜单（支持工号姓名映射如 `17018690 → Lyn`）。
  - 平板与移动端（`< 1024px`）：自动切换为紧凑两行布局（第一行左缩小品牌 + 右工号芯片，第二行 5 项导航 `grid-cols-5` 等分完整展示），确保 `390px` 视口零横向溢出、零文字裁切。`实施指南`（`/guides`）通过页脚 `CtaArrowButton`（「查阅实施指南」）及配置文档列进入。
- **路由切换回顶与防遮挡**：通过 SPA `go()` 切换路由时自动滚动至顶部（`window.scrollTo({ top: 0, behavior: 'auto' })`），`ScrollReveal` 采用 `threshold: 0` + `120px` 预视口判定与 `360ms` 兜底。
- **双屏 PDF 契约不变**：三栏语义对比工作台放在 `.dir-sheet` 内部，左右 PDF 画布在各自滚动层内缩放与滚动（不裁切外层四角建筑刻度）。`RealPdfDualViewer` 的画布缩放公式仍为 `(compact ? 1.15 : 1.35) * (zoom / 100)`，BBox 点击定位保持不变。窄于 `1024px` 时三栏改为纵向堆叠。

## Component Design

### 壳层与页脚（`DirectoryPrimitives.tsx`、`CtaArrowButton.tsx`、`OperatorIdentityBar.tsx`、`App.tsx`）
- **三层景深背景 `OpticalDepthBackdrop`**：挂载于工作台根容器内（`z-[-1]`、`pointer-events: none`），承载漂移双光斑、清晰焦点网格、失焦散景网格与 `2%` 噪点层。
- **统一顶栏品牌锁区 `.wb-topbar-brand`**：位于 `fixed top-0` 顶栏左列（品牌 Logo + `16px` 竖线分隔 + 汇文明朝体「瑞智核芯 • 智核比对」，桌面 `22px` / 平板 `18px` / 窄屏 `16px`），点击返回 `/`。
- **账号入口 `OperatorIdentityBar`**：常驻顶栏右列（`embedded` 模式不随滚动隐藏），高 `40px` `.wb-account-chip`（微倒角 `3px`、内部 `2px` 蓝标），点击展开较窄的 `4px` 微倒角 `.wb-glass-modal` 账号菜单（约 `240–256px` 宽：工号、姓名映射、可选访问口令与退出登录）。
- **首屏扇形状态览 `DirectoryCollage`**：组件仍保留（严格 `0px` 直角 `.wb-collage-card`，`228px` 宽，移动端 `--scale: 0.56`）。对比验证工作态不再挂载。
- **数据源上传 `ThreeWayUploadPanel`**：单层直角 `.glass-panel`。展开态头栏仅保留标题「双版对比文件」与徽章「已启用：PDF」，**不展示**引擎版本串（如 `引擎 pdf_v31 · …`）与 Phase/签名说明长句。未上传或仅单边时展开 `.wb-hairline` 式双栏拖拽区（`1px` 竖线切分，`h-2` 直角进度条，`.wb-drop` 严格保留绝对定位 `<input type="file">` 遮罩），不载入样例 PDF。双侧标题不前置图标。不展示「正在解析 PDF 第 N 页」文案、单边 `local_ocr_preview` 长文风险提示条，也不展示「后端结论：…」引擎摘要井。双版都就绪后自动收成一行文件条：两侧文件名、页数、大小对称排列，页数不一致时居中警示（如 `43 页 vs 44 页 · 页数差 +1`），右侧为次级按钮「更换 / 展开上传区」与「清空」。
- **对比验证空态与底部终端条**：未上传 PDF 的空态页内居中提供 `CtaArrowButton`（「前往批量任务」）；对比验证页底部设直角玻璃终端条，右侧为次级玻璃按钮 `.wb-btn-secondary`（「查看操作审计」），打开 `z-50` `AuditLogsModal`。工作态**不挂载**「引擎证据契约与覆检审计」面板（`EngineV31AuditPanel`）。
- **多栏页脚 `DirectoryFooter`**：左侧品牌简介下方提供 `CtaArrowButton`（「查阅实施指南」），右侧 3 列提供工作台模块、配置与文档及核验体系摘要。

### 无底框下划线箭头 CTA 按钮（`src/components/CtaArrowButton.tsx`）
源自 Uiverse `alexmaracinaru/empty-moose-12`（保留 MIT 许可证署名注释），无背景、无边框，默认 `#0b1220`、悬停转 `#2563eb`，中文 `letter-spacing: 0.12em`；悬停时底部 `1.5px` 纯蓝下划线自左向右展开（`scaleX(0→1)`，移出向右收回），长箭头 SVG 平滑滑移（`translateX(-8px→0)`，按下 `scale(0.9)`），支持 `direction?: 'right' | 'down' | 'up'` 与 `ariaExpanded`。仅用于非主按钮的跨页跳转、下钻与深度展开操作，全站精确落位于以下 6 处（对比验证的「前往验收台账」「查看操作审计」，以及验收台账的「操作审计」「前往批量任务」「展开/收起深度分析」统一使用微倒角次级玻璃按钮 `.wb-btn-secondary`）：
1. 对比验证空态（`App.tsx`）：「前往批量任务」
2. 批量任务调度信息井右侧（`BatchJobsPanel.tsx`）：「配置调度策略」
3. 批量任务单合同详情归档提示条（`BatchJobsPanel.tsx`）：「下钻验收台账」
4. 系统设置「告警与推送」面板底部（`WorkbenchSettingsPanel.tsx`）：「查看投递审计」
5. 站点页脚（`DirectoryPrimitives.tsx` `DirectoryFooter`）：「查阅实施指南」
6. 验收台账详情弹窗底栏（`VerificationRecordsPanel.tsx`）：「导出离线报告」

### 登录页 `LoginPage.tsx`（`.wb-login-stage` + `.wb-login-topbar` + `.wb-login-card` + `LoginSceneCanvas`）
- 默认入口 `/login`，挂载全视口实时渲染画布 `LoginSceneCanvas.tsx`（`LandscapeLiquidGlassRenderer.ts` + `sceneMath.ts` + `craneSprites.ts`），基于纯本地静态素材（`/assets/RUI_wallpaper_clean.jpg`、`/assets/RUI_wallpaper_masks.png`、`/assets/RUI_wallpaper_brand_mask.png`，缺失品牌遮罩时自动降级 1×1 黑色画布，零 404、零外网 CDN）提供 WebGL 双 Pass 硬件加速（自动降级 Canvas 2D 与 `static-clear`，响应 `prefers-reduced-motion`）的动态东方山水云雾/水纹/飞鹤背景与登录卡片边缘 Clear Liquid Glass 光学折射效果。顶栏右侧仅保留 `Contact support`（`.wb-btn-secondary`）与 `.wb-glass-modal` 技术支持浮层。
- 居中切割玻璃登录卡 `.wb-login-card`：最大宽度 `448px`，**严格直角 `0px` + 四角 `8×8px` 建筑刻度线**，内边距 `p-7 sm:p-9`；仅保留「统一认证平台登录」、正体 `or` 分割线、「工号」与「密码」两个 `h-12` 输入框（`3px` 微倒角）及 `h-12` 品牌蓝主登录按钮，认证 API 契约（`POST /api/v1/sessions`、`/api/v1/auth/bootstrap`）不变。

### 对比验证主页面（`/`）纵向 6 大模块（`App.tsx`、`ThreeWayUploadPanel.tsx`、`RealPdfDualViewer.tsx`、`QuickExemptControl.tsx`）
主内容柱 `1280px`，纵向模块间距 `28px–36px`（`space-y-8 sm:space-y-9`）。工作态不挂载首屏扇形卡。严格自上而下：
- **模块 1 · 页头（无外框，直接呼吸在光学画布上）**：单行展示源云明体主标「双版文档对比」（保单核验模式展示「保单核验」及专项徽标），不在页头重复展示文档标识或裁定/终验徽标（文档标识统一在三栏工作台顶条展示，裁定仍在 KPI 摘要带）。核对 / 归档主操作不放在页头。
- **模块 2 · 双版数据源（`ThreeWayUploadPanel`）**：见壳层说明。未上传与单边上传保持展开拖拽区；双版就绪后自动收成紧凑文件条，可再展开；并在展开态头栏与紧凑文件条同时提供文档类型切换（`自动识别 | 通用文档 | 电子保单 | 产品说明书`）及单次「AI 辅助」开关（默认由系统设置同步开启）。双侧标题「基准文档」「目标文档」不前置图标。上传后不自动跑本地 OCR；图片页识别仅由「本页核对 / 全部页核对 / 识别本页图像」显式触发。页图识别使用本地 OCR，优先复用可靠的矢量文字。结构化预审未覆盖的页图显示「待复核」，沿用现有警示徽章。设置页的 AI 辅助输入上限以核心矩阵行数计，缺失字段补抽显示禁用状态。
- **模块 3 · 4 格核验遥测摘要带（上传后展示）**：单层直角 `.glass-panel`，内部 `1px` 竖线均分 4 格（移动端 `2×2`）。四格统一 `px-5 sm:px-6 py-5` 内边距与左对齐结构：① 最终裁定，副标「双版 PDF 一致性裁定」，仅呈现两份 PDF 的一致性裁定（`待上传 / 单边预核对 / 待比对 / 比对中… / 一致 / 不一致 / 需复核 / 无法判定`），不展示「严禁上线 · 致命」等放行风险拼接文案；② 全页差异统计（致命 / 严重·印章 / 轻微 / 已豁免，点击平滑滚到三栏工作台）；③ 核心结构化字段一致率，副标「核心字段口径」，点击平滑滚到核心字段矩阵；④ 终验引擎与核对耗时，超过 60 秒显示为 `Xm Ys`，耗时用中性文字降权，**不展示具体模型名**（如 `GLM-5.3-Flash`）。可点击格 `.wb-kpi-hit` 不得清零内边距。
- **模块 4 · 三栏语义对比工作台（`RealPdfDualViewer`）**：单层直角 `.dir-sheet`。顶栏一行：左侧方案 03 `GlassRadioGroup`（`双栏页对照 | 视觉热力图`；已移除「跨页重排流」视图入口；`视觉热力图` 在引擎返回 `visualPages` 后可用且严格按当前页匹配、无图时显示诚实空态提示）；工作区顶部仅精简保留「文档类型」与「文档标识」两枚徽章（不在画布上方堆叠运行进度文案、分通道覆盖度标签或内嵌 AI 辅助抽屉，AI 辅助详情与诊断归口至下方「AI 调用情况」面板与「系统设置 → 系统诊断」）；中间为可见页码下拉框（`select.wb-input`），右侧保留「归档至验收台账」纯蓝主按钮（已移除手工「本页核对 / 全部页核对」按钮；所有对比默认自动调用 AI 基座兜底核对，过程时间线实时展示 `llm_assist` 阶段进度，待 AI 兜底核对落定后侧边差异栏才展示全部差异结果）；**顶栏最右侧**为「同步缩放」「同步滚动」「高亮显示」三枚独立开关（默认同步缩放关闭、同步滚动与高亮显示开启；高亮仅作用于双栏对照画布）。主体桌面端 `grid-template-columns: minmax(0,1fr) 22px minmax(0,1fr) 22px 340px`。左/中栏各自缩放；**`100%` 定义为视口内完整显示一页（contain）**，渲染倍率 = `min(availW/pageW, availH/pageH) * (zoom/100)`，缩放范围 `70%–200%`，canvas 以 CSS 像素宽高呈现，画布工具栏使用清晰的 `- / +` 缩放按钮；鼠标在画布上滚轮，页内无溢出或已到页缘时翻页。右栏差异清单在对比任务完成前仍展示搜索框与「全部 / 文本 / 表格 / 印章」分类控件（侧栏不再放置「高亮差异」开关；高亮改由顶栏右侧「高亮显示」控制），并在列表区以类 AI Agent 过程式纵向时间线实时呈现后端真实推送的各阶段执行状态、关键操作、实时进度百分比与阶段耗时（严禁模拟或虚构进度），任务完成后无缝切换为具体差异卡片；比对完成后不展示「终验模型 …」行，严禁出现基准与目标同时为空且无 PDF 定位框的幽灵卡片；产品说明书比对时，侧边差异栏隐藏 PDF 元数据（`metadata`）与 PDF 页面结构尺寸（`page_geometry`）差异；差异卡为「基准 / 目标」上下对照，并支持 `PDF 对象差异` 与 `提示项` 标签。
- **模块 5 · 核心字段对照矩阵（`.wb-matrix`）**：独立直角 `.glass-panel`。表头单行：左侧标题「核心字段对照矩阵」与一致 / 差异 / 已豁免徽标；右侧搜索框、方案 03 `GlassRadioGroup`（`全部 | 仅看差异 | 已豁免`）与次级按钮「前往验收台账」。每行保留归档前核心字段勾选，点击行定位到三栏对应页，差异行右侧保留 `QuickExemptControl`。
- **模块 6 · 可观测独立展示区（`ComparisonJsonPanel` + `AiObservabilityPanel`，双面板默认折叠且独立展开）**：紧接核心字段矩阵之下的两块独立 `0px` 直角 `.glass-panel`；两者默认均为折叠态（`defaultExpanded = false`），折叠顶条常驻核心摘要徽标与旋转箭头按钮，互不影响地独立展开/收起，且折叠状态不阻塞后台任务轮询、持久化与可观测记录；**不再渲染**「引擎证据契约与覆检审计」面板：
  - **JSON 对比结果（`ComparisonJsonPanel.tsx`）**：内嵌 4 格 `.wb-hairline-grid` 指标条与 `.wb-glass-well` `Geist Mono` 交互式折叠树/格式化源码双视图，支持 `GlassRadioGroup` 切换「完整 JSON / 页面级 / 区域级 / 字段级」、键名检索、全部展开/折叠、复制与下载 JSON。
  - **AI 调用情况（`AiObservabilityPanel.tsx`）**：内嵌 4 格 `.wb-hairline-grid` 概览条（AI 基座配置与执行态、真实调用次数与耗时、Token 用量或不支持说明、处理分工：AI 基座 vs 传统 OCR vs 确定性规则引擎）、引擎阶段耗时分解（`stageTimingsMs`）、可展开调用明细与纵向细线裁决时间线（区分确定性引擎、传统 OCR、AI 建议、系统最终裁决与人工复核，标明采纳结果及原因），全部来自后端真实执行记录，严禁模拟数据。
- **模块 7 · 底部终端遥测与审计条**：紧贴页面底部的直角 `.glass-panel`（`Geist Mono`），回显最近一条核对 / 豁免 / 归档日志；右侧 `.wb-btn-secondary`「查看操作审计」打开 `z-50` `AuditLogsModal`（放大灯箱仍为 `z-[60]`）。

页级预审沿用本地 OCR、原生矢量文字和规则检查，不显示远程页图识别或逐页 AI 操作。状态、差异证据与面板验收见 [内网验收交接清单](docs/INTRANET_ACCEPTANCE_1.0.0.md)。

对比耗时以浏览器提交双版任务到收到终态结果的实际时间显示，包含上传和轮询等待。可观测面板中的 `stageTimingsMs` 是后端引擎阶段耗时，AI 调用耗时只来自实际模型执行记录。任务成功返回时，覆盖状态和一致性裁定继续按后端结果展示。

### 验收台账、批量任务、审计弹窗、设置、实施指南与更新日志
- **验收台账（`/verification-records`，兼容 `/analytics` 与 `/contracts`，纵向 4 大模块）**：
  - **模块 1 · 无外框页头与统一口径控制栏**：左侧源云明体主标「验收台账」（全页大小标题均无前置装饰图标符号）与中文说明，右侧同行并排「操作审计」（`.wb-btn-secondary` + 时钟/审计图标）、「刷新」（`.wb-btn-secondary`）与「+ 保存当前对比为验证记录」（`.wb-btn-primary`）；次行左侧方案 03 `GlassRadioGroup` 切换「最新文档口径（去重）/ 全部流水」，中间轻量联动提示，右侧方案 03 `GlassRadioGroup` 切换「近 7 天 / 近 30 天 / 全部」。
  - **模块 2 · 4 格放行 KPI 摘要带（`AcceptanceAnalyticsSection.tsx`）**：单层直角 `.glass-panel` 均分 4 格（`1px` 发丝切分，桌面 4 列 / 平板 2×2 / 移动单列）；第 4 格「严重 / 轻微缺陷」以 `1px` 竖向发丝线并排呈现数值（无嵌套白底子盒）；激活筛选态顶部点亮 `2px` `#2563eb` 指示条与极淡蓝晕（`.wb-kpi-cell.is-active`）。
  - **模块 3 · 双轨健康摘要条 + 可折叠深度分析区**：直角 `.glass-panel` 左侧并排呈现手工与批量轨道通过率及 `h-2` 进度条（`0%` 或 `0/0` 时严格渲染 `0%` 纯空轨道，无误导性蓝色短块）；右侧并排放置次级玻璃按钮 `.wb-btn-secondary`「前往批量任务」（右箭头）与「展开深度分析 / 收起深度分析」（可旋转 `180deg` Chevron，展开态应用 `.wb-btn-secondary.is-active` 轻品牌蓝玻璃激活态）；下方通过 `.wb-collapse-panel`（CSS Grid `0fr → 1fr`）平滑展开双轨 4 格矩阵、终验引擎占比、Top 8 缺陷排行与每日双轨趋势。
  - **模块 4 · 主工作区（独立直角 `.glass-panel`）与详情弹窗**：
    - 顶栏左为方案 03 `GlassRadioGroup` 主视图切换（「批量任务报告 | 核验明细 | 归档文件」，正常台账默认展示「批量任务报告」，回收站视图仅保留「核验明细 | 归档文件」），右为轻量 `.wb-seg`「正常台账 | 回收站 (N)」分段开关。
    - 「批量任务报告」（`BatchLedgerReportsSection.tsx`）以批次为最小归档与展示单位，提供按单日/日期范围（含今日/近 7 天/近 30 天快捷芯片）、状态及关键词检索；顶部 6 格 `.wb-hairline-grid` 汇总批次数、保单总数、一致数、差异数、异常数与综合通过率，列表每行对应一个批次，支持在 `z-50` `.wb-glass-modal` 弹窗中在线预览完整批次 HTML 对比报告（含批次总体统计、逐单核心字段矩阵及仅限核心矩阵字段直接相关的「引擎差异与结构化证据」）以及导出离线 HTML / JSON。
    - 离线 HTML 对比报告（单笔与按批次共享 `_SHARED_REPORT_CSS`）严格对齐本规范：主容器/表格/KPI 发丝网格/差异卡/截图框一律 `border-radius: 0`（仅状态徽章保留 `2px` 微倒角）、四角 `8×8px` `1px` 品牌蓝建筑刻度、樱桃红 `#D2042D` 语义色、最小 `12px` 字号底线与统一中文化结论展示，零外网 CDN 依赖。
    - 筛选条收敛为单行「搜索输入框 + 4 枚带前缀标签的高通透玻璃下拉框（`.wb-filter-select-wrap`：来源 / 风险等级 / 核验结论 / 终验引擎）+ 动态「重置筛选」按钮」，彻底消除多组准星框扎堆。
    - 「核验明细」采用 `.wb-ledger-grid-head` / `.wb-ledger-grid-row` CSS Grid 严格 6 列对齐（表头左标准全选/半选复选框 + 已选计数，右「导出图文 ZIP (N)」与「导出离线 HTML」；行内保留 `local_ocr_preview` 琥珀色警告、`.wb-collapse-panel` 平滑展开 `历史(N)` 与软删除/恢复）；「归档文件」复用同筛选口径与同详情弹窗。
    - 详情弹窗（`z-50` `.wb-glass-modal`）与放大灯箱（`z-[60]`）保留多轮复测演化、BBox 截图证据与 `QuickExemptControl`，关闭时重置聚焦 ID。
- **批量任务（`/batch-jobs`，纵向 4 大模块）**：
  - 模块 1（无外框，直接呼吸于光学画布）：左侧源云明体主标「批量任务」与中文说明，右侧「刷新」与纯蓝主按钮「立即执行跑批」（青云未配置时禁用不创建任务）。
  - 手动跑批时间范围栏紧随标题，使用既有 `.glass-panel`、`.wb-input` 和 `.wb-badge`；业务日期、起始时间、结束时间在桌面三列、窄屏单列展示；**不展示**头栏「时区 / 目录」徽章与「00:00–09:00」快捷按钮；扫描窗口摘要为 `YYYY-MM-DD [HH:MM, HH:MM)`，**不附** `(Asia/Shanghai)`。实时展示左闭右开窗口和校验提示；无效时禁用「立即执行跑批」。
  - 模块 2：单层直角 `.glass-panel` 4 枚运行 KPI 摘要带（带 `StudioSparkline`，`1px` 发丝切分）+ 下方 `1.75fr / 1fr` `.glass-panel` `StudioDualTrendChart` 与 `StudioDistributionBars`（`≤ 820px` 自动折叠单列；批次层仅展示 `执行中`，文档队列展示 `排队中`）。
  - 模块 3：独立直角 `.glass-panel` 定时调度与执行底座信息井（定时状态、下次自动触发徽章、独立子进程池隔离、`QINGCLOUD_ORACLE` 模式下仅展示「基准文档（青云）/ 目标文档（Oracle）」配置态徽章如「已配置」，**不展示**对象路径、Oracle 地址与下载落盘目录），右侧配置 `CtaArrowButton`（「配置调度策略」）。
  - 模块 4：独立直角 `.glass-panel` 任务筛选条与批次/文档队列列表，保留方案 03 状态筛选、「断点续跑 / 重试失败项」、「仅看异常/差异」、配对状态标识与 `CtaArrowButton`（「下钻验收台账」）；任务概览头栏提供次级玻璃按钮 `.wb-btn-secondary`「批量报告 JSON」（展开态 `.is-active`）与「导出报告 JSON」，按需展开直角 `.wb-glass-panel`「批量处理报告（JSON）」面板（含「统一最终裁决 · FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS」徽章、4 格 `.wb-hairline-grid` 最终一致率摘要、方案 03 `GlassRadioGroup` 保单筛选、复制/下载 JSON 按钮与 Geist Mono `.wb-code` 预览区），单份合同速览同步标注核心字段口径一致状态徽章；当邮件「源 JSON 附件」开启时，批量任务详情同步展示 `BatchEmailAttachmentSummaryCard` 发送前附件摘要校验卡并支持校验后发送邮件通知。
- **报告中心（`/reports`，兼容 `/report-preview`，`ArchivedEvidenceReportPreview.tsx`）**：
  - 顶栏通过方案 03 `GlassRadioGroup` 在「批次验收报告」与「单案归档 HTML 报告」双模式间切换，并提供返回验收台账快捷入口。
  - 「批次验收报告」直接挂载 `BatchLedgerReportsSection.tsx`，以批次为最小归档与展示单位（`GET /api/v1/batch/ledger-reports`），支持单日/日期范围（含今日/近 7 天/近 30 天快捷芯片）、状态及关键词检索、6 格 `.wb-hairline-grid` 汇总与 `z-50` `.wb-glass-modal` 在线 HTML 预览及 HTML/JSON 导出。
  - 「单案归档 HTML 报告」左侧按核验记录勾选目标归档单，右侧调用后端权威接口 `POST /api/v1/verification-records/exports`（`format: "html"`）生成实时 HTML 报告并在 `<iframe sandbox="allow-same-origin" srcDoc={...} />` 内嵌预览，同时支持新窗口打开及下载 HTML / Markdown / ZIP 证据包。
- **操作审计独立页与弹窗（`/settings/audit`，`AuditLogsView.tsx` + `AuditLogsModal.tsx`）**：管理员可通过左侧导航进入独立全页操作审计视图（`variant="page"`），其余角色与快捷入口仍兼容 `z-50` `4px` 微倒角 `.wb-glass-modal`，筛选区统一使用方案 03 无外框准星 `GlassRadioGroup`。
- **系统设置（`/settings`，`WorkbenchSettingsPanel.tsx`）**：
  - **顶部与全局交互**：极简无外框中文主标题（无副标题长段与编号英文眉标），右侧 `CtaArrowButton`（「查看操作审计日志」）；不设分区快捷导航栏；底部常驻直角切割玻璃脏状态保存条 `.wb-settings-savebar`（静息态低干扰显示「当前配置已同步」，有变更时高亮显示 `有 N 项未保存更改`、提供「放弃更改」一键还原与纯蓝「保存设置」按钮，支持 `Ctrl+S / ⌘+S` 快捷键）。
  - **分区 1 · 默认关注字段**：顶部内置纯文本关键词搜索框（无内嵌图标与冗余符号）、已选计数与「全选 / 仅选核心 (6) / 恢复默认」，主体采用 2×2 `1px` 发丝线语义网格（基础单证 / 人名与证件 / 险种与保费 / 银行与受益人，每组配单组全选/取消与至少保留 1 项保护）；字段芯片 `.wb-field-chip` **严禁展示任何对勾图标（`✓` / Check SVG）**，已选态以 `1px solid rgba(37,99,235,0.45)` 实线蓝框 + `rgba(239,246,255,0.55)` 浅蓝玻璃底 + 顶部 `1px` 镜面高光 + `brand-700 (500)` 表达，未选态以 `1px dashed rgba(15,23,42,0.16)` 虚线浅框 + `rgba(255,255,255,0.16)` 通透底 + `ink-600 (400)` 表达。
  - **分区 2 · 批量任务**：方案 03 `GlassRadioGroup` 控制定时开关（关闭时时刻选择器置灰禁用并示「已暂停自动触发」，开启时实时示 `下次自动触发 · 今日/明日 HH:MM` 徽章）；移除前端新旧合同源配置块，由后端保留原字段透传兼容。
  - **分区 3 · 容差与忽略白名单**：无标题装饰图标徽标；已生效规则前置展示，右上角「新增白名单规则」按需展开凹陷玻璃表单（方案 03 切换字段级/坐标区容差，提交后自动收起）；规则行支持一键启停与「删除 → 确认删除?」两步防误删确认。
  - **分区 4 · 告警与推送**：无标题装饰图标徽标，默认展开且支持 `.wb-collapse-panel` CSS Grid 平滑折叠（`.wb-collapse-inner` 预留 `px-2 pb-2` 安全留白避免输入框外环与焦点环被裁切）；新增独立 `GlassRadioGroup` 开关「源 JSON 附件：开启 / 关闭」（默认关闭，开启后仅在开启态渲染 `BatchEmailAttachmentSummaryCard` 5 格 `.wb-hairline-grid` 附件摘要校验卡，校验文件名、体积、批量任务 ID、包含任务数及 `ready` 状态）；自动告警关闭时对 SMTP 参数区施加轻度降噪并展示「自动告警已关闭，仍可预先配置 SMTP 参数」提示（保持可编辑）；SMTP 密码框内置 `.wb-input-with-action` 明文显隐眼睛按钮；「待配对积压阈值」与「值班收件人」采用 `md:grid-cols-[240px_minmax(0,1fr)]` 同行水平并排；收件人支持回车添加、邮箱格式校验与标签式一键移除；收件人为 0 时「发送测试邮件」自动禁用；底部右侧配置 `CtaArrowButton`（「查看投递审计」）。绝不暴露服务端环境变量密钥，不提供本地原件 TTL 清理配置。
  - **分区 5 · Batch LLM 辅助分析**：独立 `.glass-panel` 分区，提供默认启用开关、单次调用超时（`1–60` 秒）、每任务最大入参差异条数（`maxBatchSize: 1–50`）与兜底抽取开关（`allowFallbackExtract`），明确标注仅提供只读辅助摘要与建议、不改写确定性差异与裁定，随 `/api/v1/workbench-settings` `llmAssist` 同步持久化。
- **实施指南（`MethodologyGuide.tsx`）**：正误对比卡与三阶段井统一 `0px` 直角，步骤序号徽标为 `2px` 微倒角。
- **更新日志（`RoadmapPanel.tsx` + `RoadmapFileTree.tsx`）**：严格保持纯粹透明无玻璃态只读目录树（`.wb-filetree`），顶部切换接入方案 03 无外框准星 `GlassRadioGroup`。已交付视图中，归档待补日期沿用现有日期标题和条目摘要样式，仅显示资料待补提示，不计入交付条目数。

### 通用控件与数据可视化
- **按钮 `.wb-btn-*`**：高 `38px`，微倒角 `3px`，`14px / 500`，`gap: 7px`。主按钮使用品牌蓝微浮雕 `--glass-shadow-primary`；次级 `.wb-btn-secondary` / `.wb-btn-raised` 使用磨砂触感 `--glass-shadow-button`。
- **输入框与下拉 `.wb-input`**：高 `42px`，微倒角 `3px`，发丝外环 + 轻内凹影；`select.wb-input` 自定义垂直居中箭头。
- **无外框准星单选组 `GlassRadioGroup`（方案 03，`.wb-radio-group`）**：去掉外层凹槽与边框（`background: transparent; box-shadow: none; backdrop-filter: none`），支持 `orientation?: 'horizontal' | 'vertical'` 双向排布；保留原生 `<input type="radio">` 语义与 `--wb-focus` 焦点环；选中项由 `ResizeObserver` 实测 `x/y/w/h` 并以 `cubic-bezier(0.37, 1.95, 0.66, 0.56)` 弹性定位 `.wb-glider` 准星聚焦框（四角 `7×7px` `1.5px` `#2563eb` L 形括号 + `rgba(37,99,235,0.055)` 淡纯蓝内光；未选 `ink-600`、悬停 `ink-900`、选中 `brand-700 (600)`；`prefers-reduced-motion: reduce` 关闭位移动画）。
- **徽章 `.wb-badge` / `.wb-chip-live`**：最小高度 `24px`，微倒角 `2px`，`12px / 500`。
- **动效与无障碍**：`ScrollReveal`、`wb-enter-*`、`wb-svg-draw`、`wb-bar-fill`、`wb-ring-draw`；`@media (prefers-reduced-motion: reduce)` 强制直达终态并关闭漂移与弹性位移动画。

## Responsive Design

| 宽度 | 行为 |
|---|---|
| `< 640px` | 移动端缩阶排版（`.wb-display` 28px、`.wb-kpi-value` 22px、`.wb-title` 20px、`.wb-body` 15px、最小可读 `12px`）与收敛间距；顶栏无外框发丝轨道导航自动切换 `grid-cols-5` 五列等分（高 `36px`、`12px`），`390px` 零裁切零溢出；光学光斑收敛至 `blur(62px)`、散景网格收敛至 `blur(2px)`；扇形卡缩至 `--scale: 0.56`；账号芯片滚动 `20px` 淡出 |
| `≤ 820px` | `.wb-kpi-value` 收敛至 `24px`，`.wb-steps-strip` 折叠为单列，`StudioDualTrendChart` 高度收敛至 `140px`，页脚链接网格切换 2 列且保持 `0px` 横向溢出 |
| `640px–1023px` | `.wb-sheet-pad` 收敛至 `24px`，`.wb-card-pad` 收敛至 `20px`；验收台账 KPI 发丝网格为 2×2 |
| `≥ 1024px` | 上传区发丝双列；内容柱 `max-w-[1280px]`；`.wb-sheet-pad` `32px`；KPI 发丝 4 列；图表行 `1.75fr / 1fr` 并排 |
| 任意宽度 | 顶栏无外框发丝轨道导航保留；三栏对比工作台在 `< 1024px` 改为纵向堆叠，PDF 画布只在栏内滚动 |

## Implementation Guidelines

| 规范 | 代码 |
|---|---|
| Token 与光学/切割玻璃样式 | `src/index.css` `@theme` 与 `:root`（`--font-*`、`--text-*`、`--space-*`、`--layout-max-w: 1280px`、`--radius-panel: 0px`、`--radius-{sm,md,lg}`、`--glass-*`、`--glass-tick-color`、`--wb-focus`、`--ease-*`） |
| 字体 | `index.html` + `public/fonts/fonts.css`（全量自托管 WOFF2 分片：`EB Garamond` / `Inter` / `Geist Mono` / 汇文明朝体 `Huiwen-mincho` / 源云明体 `GenWanMin2 TC R` / `Noto Sans SC` / `Noto Serif SC`，零外网 CDN 依赖；本机优先匹配 `Adobe Jenson Pro`） |
| 壳层、景深背景与原语 | `src/App.tsx` + `src/components/DirectoryPrimitives.tsx`（含 `OpticalDepthBackdrop`、`GlassIconBadge`、`ScrollReveal`、`DirectoryEdgeScrims`、`DirectoryFloatingPillNav`、`DirectoryCollage`、`WorkbenchStepsStrip`、`DirectoryFooter`）+ `src/components/CtaArrowButton.tsx` + `src/components/OperatorIdentityBar.tsx` + `src/components/ErrorBoundary.tsx` |
| 图表组件 | `src/components/StudioAnalytics.tsx`（`StudioSparkline` / `StudioDualTrendChart` / `StudioDistributionBars`） |
| 核验、上传与可观测 | `src/components/ThreeWayUploadPanel.tsx` + `src/components/RealPdfDualViewer.tsx` + `src/components/PageElementsInspector.tsx` + `src/components/QuickExemptControl.tsx` + `src/components/ComparisonJsonPanel.tsx` + `src/components/AiObservabilityPanel.tsx` |
| 台账、报告、批量、设置与文档 | `src/components/VerificationRecordsPanel.tsx` + `src/components/ArchivedEvidenceReportPreview.tsx` + `src/components/BatchLedgerReportsSection.tsx` + `src/components/AcceptanceAnalyticsSection.tsx` + `src/components/GlassRadioGroup.tsx` + `src/components/BatchJobsPanel.tsx` + `src/components/BatchEmailAttachmentSummaryCard.tsx` + `src/components/WorkbenchSettingsPanel.tsx` + `src/components/AuditLogsView.tsx` + `src/components/AuditLogsModal.tsx` + `src/components/LoginPage.tsx` + `src/components/login/LoginSceneCanvas.tsx` + `src/components/login/LandscapeLiquidGlassRenderer.ts` + `src/components/MethodologyGuide.tsx` + `src/components/RoadmapPanel.tsx` + `src/components/RoadmapFileTree.tsx` + `src/config/navigationRegistry.ts` |
| 景深、玻璃与导航类 | `.wb-optical-backdrop` `.wb-optical-glows` `.wb-optical-grid-sharp` `.wb-optical-grid-bokeh` `.wb-optical-noise` `.glass-panel` `.dir-sheet` `.wb-glass-panel` `.wb-cut-ticks` `.wb-hairline-grid` `.wb-hairline-cell*` `.wb-nav-rail` `.wb-nav-tab` `.wb-nav-glider` `.glass-subcard` `.wb-glass-card` `.wb-glass-kpi` `.wb-glass-well` `.wb-glass-modal` `.wb-glass-backdrop` `.wb-glass-icon*` `.wb-account-chip` |
| 字体与控件类 | `.wb-display` `.wb-tagline` `.wb-serif-en` `.wb-title` `.wb-subtitle` `.wb-emphasis` `.wb-card-title` `.wb-body` `.wb-meta` `.wb-eyebrow` `.wb-kpi-value` `.wb-num` `.wb-data` `.wb-mono` `.wb-btn-*` `.wb-cta-arrow` `.wb-radio-group` `.wb-radio-group-vertical` `.wb-glider` `.wb-chip*` `.wb-seg` `.wb-collapse-panel` `.wb-input` `.wb-badge*` `.wb-code` `.wb-table` `.wb-matrix` `.wb-drop` `.wb-filetree*` |

以下交互与功能契约不可破坏：
- `RealPdfDualViewer` 画布缩放：`100%` = 视口 contain 整页；渲染倍率 `min(availW/pageW, availH/pageH) * (zoom/100)`；缩放范围 `70%–200%`；canvas 必须以 viewport CSS 像素设置 `style.width/height`，禁止 `width: 100%`
- `pdfBrowser` 的 pdf.js worker 固定为 `/pdfjs/pdf.worker.min.mjs`（`public/pdfjs/`），不依赖 Vite 哈希 `/assets/` 路径
- `ThreeWayUploadPanel` 里文件输入的绝对定位遮罩
- `ContractViewer` 的 `transform: scale(...)`
- 点击差异框或明细后定位到对应页码并选中诊断项
- 详情弹窗的 `z-50` 层次（高于 `z-30` scrim 与 `z-40` 导航）与放大灯箱的 `z-[60]` 层次

## Change Log

### 2026-12-24 (Round 2: SVG Corporate Brand Assets, PDF History Restore, Single-Flight Caching & Modal Readability)

- **SVG 矢量品牌资产正式上线与收起热区分离（`SidebarNav.tsx`、`index.html`、`src/index.css`、`public/assets/rui-insurance-{logo,mark}.svg`）**：
  - 经 XML 安全与内容区审计确认用户新增两个 SVG 均为 100% 纯离线安全矢量（零 `<image>`/`<script>`/`<foreignObject>`/外链/事件处理器），内容填充率 `99.3%×95.9%` / `97.9%×95.9%`；正式迁移展开态与移动抽屉至 `rui-insurance-logo.svg`（`211×46.1px` / `219×47.9px`）、折叠态与 Favicon 至 `rui-insurance-mark.svg`（`44×24.9px`），保留无损 PNG 与原 `.jpg` 作兼容资产。
  - `.wb-sidebar-collapse-btn` 将视觉 `28×28px` 边框盒（`::before`）与实际点击热区分离（桌面 `36×36px`，触控 `@media (pointer: coarse)` `44×44px`），与两行文字垂直中心对齐误差 `0.00px`。
  - 提升 `--glass-bg-modal` 不透明度至 `0.94 → 0.90`，消除顶部账号下拉菜单透出底层 KPI 数字问题。
- **PDF 历史任务只读深层恢复与登录 404 修复（`App.tsx`、`workbenchRoutes.ts`、`RecentCompareDrawer.tsx`、`HelpCenterPanel.tsx`、`LandscapeLiquidGlassRenderer.ts`）**：
  - 首页「最近工作」、顶栏「最近对比」抽屉、任务中心及直达 URL `/compare/pdf?taskId=PC-...`（含登录后带 query 恢复）统一走只读 `GET /api/v1/pdf-compare/tasks/{id}` 恢复任务状态与差异（兼容大小写终态，绝不自动重跑比对，404/403 诚实提示）；修复 `RecentCompareDrawer` 与 `HelpCenterPanel` 中旧 `pdf: '/'` 死链及 `RUI_wallpaper_clean_4k.webp` 404 回退请求；收敛 `App.tsx` 后台 `audit-logs` 与 `ai-invocations` 拉取至对应 RBAC 角色，消除 `viewer` 登录 403 噪声。

### 2026-12-24 (Brand Navigation Refactor, Lossless Logo Assets & Unified Workspace Home)

- **侧边栏三行品牌区与瑞众保险官方 LOGO 无损清晰度治理（`SidebarNav.tsx`、`src/index.css`、`public/assets/rui-insurance-{logo,mark}.png`）**：
  - 根治原 `rui-insurance-logo.jpg`（实为 `1024×389` RGBA PNG、垂直留白 `64%` / 水平留白 `36%`）与 `mix-blend-mode: multiply` 导致的图标过小及白色 `RUI` 发暗问题；逐像素无损裁切导出 `rui-insurance-logo.png`（`663×145`，展开态 `208×45.5px`）与 `rui-insurance-mark.png`（`256×145`，折叠态 `42×23.8px`），移除混合模式、对比度滤镜与悬停透明淡化。
  - 展开态（保持 `240px`）改为三行架构：第一行独立全宽公司 LOGO（点击返回首页 `/`）；第二行单行 `瑞智核芯·智核比对`（零换行/截断/省略号），第三行 `IntelliDiff`；右侧设置 `28×28px` 直角独立收起图标按钮并垂直居中对齐。移除展开态整区点击收起及悬停「收起边栏」遮罩浮层；折叠态保留悬停切换展开图标；同步更新移动抽屉（`248px`）。
- **独立「首页」统一工作门户与路由重构（`HomeWorkspace.tsx`、`useHomeSummary.ts`、`navigationRegistry.ts`、`workbenchRoutes.ts`、`App.tsx`）**：
  - 新增 `首页`（`/`，兼容 `/home` 与 `/overview` 重定向）位于 `＋ 新建对比` 下方、`内容对比` 分组上方并接入动态垂直光轨；PDF 对比工作台迁至 `/compare/pdf`；登录守卫安全保留并恢复原访问目标路由。
  - 首页采用 6 区域建筑级 Cut-Glass 直角布局（无标题装饰图标、无重复「新建对比」主按钮、零圆形大屏图表）：页头、4 格发丝 KPI 条、待处理事项行动收件箱（KPI 与列表口径严格 1:1）、按后端权限动态装配的快速工作入口、含真实 5 阶段流转与 `LiveTaskDuration` 的作业动态及最近工作续作、轻量缓存系统运行状态。
  - 顶栏 `OperatorIdentityBar` 桌面端账号展示宽限放宽至 `sm:max-w-[10rem]`，减少长账号名不必要截断。

### 2026-12-19 (Default AI Base Verification, Multi-Format Workbench Parity, Rules/Settings/Tasks/Quality Global Redesign)

- **PDF 对比默认 AI 基座兜底核对与交互收口（`RealPdfDualViewer.tsx`、`PageElementsInspector.tsx`、`ThreeWayUploadPanel.tsx`、`pdfCompareHelpers.ts`、`engine.py`、`ai_matrix.py`）**：
  - 移除双屏工作台与页面要素检查器中的手工「本页核对」「全部页核对」按钮；所有双版比对默认调用 AI 基座兜底核对，并在过程时间线实时展示 `llm_assist` 阶段进度，待 AI 核对落定（settled）后侧边差异栏才展示全部差异结果；工作台顶栏保留「归档至验收台账」主操作。
- **多格式内容对比工作台视觉与交互统一（`MultiFormatWorkbench.tsx`、`viewers/*DiffViewer.tsx`、`UnifiedDiffInspector.tsx`、`multiFormatHelpers.ts`）**：
  - 代码、纯文本、图片、Markdown 与结构化数据 5 类工作台全面对齐本规范（`0px` 直角面板、樱桃红 `#D2042D` 差异语义、4 格 `.wb-hairline-grid` KPI 摘要带、局部 `ErrorBoundary`、统一差异检查侧栏与默认折叠 JSON 对比结果面板）。
- **「核验规则」与「系统设置」全局配置枢纽重构（`IgnoreRulesSection.tsx`、`SystemSettingsHub.tsx`、`WorkbenchSettingsPanel.tsx`、`ignoreRules.ts`）**：
  - 「核验规则」（`/settings/rules`）新增规则健康度 KPI 条、不可豁免硬护栏字段徽标与白名单命中试算模拟器；「系统设置」（`/settings`）移除重复的 7 标签堆叠，重构为 SSOT 全局配置枢纽（全域总览、AI 辅助护栏、存储生命周期清理、本地工作台偏好），数据源前缀配置独立归口 `/settings/datasources`。
- **「任务中心」三页解耦与「质量与证据」精简为 3 页（`TaskCenterPanel.tsx`、`BatchJobsPanel.tsx`、`BatchSchedulesPanel.tsx`、`navigationRegistry.ts`、`AcceptanceAnalyticsSection.tsx`、`VerificationRecordsPanel.tsx`、`VerificationRecordDetailModal.tsx`、`verificationRecordHelpers.tsx`、`ArchivedEvidenceReportPreview.tsx`）**：
  - 「任务中心」明确解耦为全部任务（全格式任务监控）、批量任务（折叠式手动窗口 + 轻量调度状态丝带 + 跑批队列）与独立调度管理（`BatchSchedulesPanel.tsx`）；
  - 「质量与证据」由 4 项精简为 3 项（质量分析 / 验收台账 / 报告中心，保留 `/evidence`、`/contracts` 路由兼容）：质量分析页采用独立纯洞察模式并支持跨页下钻；验收台账改为轻量 4 格 KPI 筛选条并统一承载核验明细与归档文件；报告中心新增实时检索、结论筛选胶囊与一键全选差异项，全面消除多余圆角与标题装饰图标。

### 2026-12-18 (Enterprise 7-Domain Navigation IA, Dynamic Liquid Glass Login & Report Center Integration)

- **企业级 7 域导航治理与单一权威注册表（`docs/adr/ADR-0003-enterprise-ia-and-navigation-governance.md`、`src/config/navigationRegistry.ts`、`src/workbenchRoutes.ts`、`src/components/SidebarNav.tsx`、`src/utils/sidebarRailMath.ts`）**：
  - 将左侧可折叠导航重构为统一权威注册表，覆盖激活域（`内容对比`、`业务核验` [含保单核验 `/verify/policy` 与产品说明书核验 `/verify/manual`]、`任务中心` [含全部任务 `/tasks`、批量任务 `/tasks/batch`、调度管理 `/tasks/schedules`]、`质量与证据` [含质量分析 `/quality/analytics`、验收台账 `/verification-records`、报告中心 `/reports`、证据与归档 `/evidence`]、`系统管理` [含核验规则/数据源/告警通知/操作审计/系统诊断/通用配置]）与底部默认折叠的「帮助与文档」，并为直达 URL 提供统一 RBAC 路由守卫与侧栏滑轨精确对齐。
- **登录页动态山水与 Clear Liquid Glass 光学折射引擎（`src/components/LoginPage.tsx`、`src/components/login/*`、`public/assets/RUI_wallpaper_*.{jpg,png}`）**：
  - 保留并整合 WebGL / Canvas 2D 动态东方山水与卡片边缘透明液态玻璃折射效果；补齐 `/assets/RUI_wallpaper_brand_mask.png` 静态资源与运行时画布兜底降级，彻底消除 404 静默退化，全程零外网 CDN 依赖。
- **报告中心整合与前端构建启动修复（`src/components/ArchivedEvidenceReportPreview.tsx`、`src/utils/api.ts`、`src/App.tsx`、`package.json`、`vite.config.ts`）**：
  - 新增并对接 `ArchivedEvidenceReportPreview.tsx` 承接 `/reports`（兼容 `/report-preview`），将原有按批次「批次验收报告」（`BatchLedgerReportsSection.tsx`）与多选「单案归档 HTML 报告」后端实时预览（`POST /api/v1/verification-records/exports`）及 HTML/Markdown/ZIP 导出有机整合；同步修复 `package.json` 开发脚本与 `vite.config.ts` Vite 8 `import.meta.dirname` 配置。

### 2026-12-16 (Comparison Report Core-Matrix Evidence, Unified Chinese Conclusions, DESIGN.md Styling & Per-Batch Ledger View)

- **对比报告核心矩阵证据恢复、结论中文化与视觉规范统一（`backend/app/services/report_export.py`、`backend/app/services/batch_report.py`）**：
  - 恢复单笔与批次对比报告中的「引擎差异与结构化证据」模块，通过 `filter_core_matrix_diffs` 严格过滤并去重，仅统计和展示与核心对比矩阵字段直接相关的差异及结构化证据，排除无关噪声信息。
  - 统一对比报告（HTML / Markdown / CSV / 批次报告）中所有「结论」与状态字段的中文展示（如 `match` / `MATCH` → `一致`、`BOTH_DIFF` → `双端差异`、`OLD_PLATFORM_DIFF` → `基准差异`、`NEW_PLATFORM_ERR` → `目标异常`、`PASS` → `一致`、`FAIL` → `不一致`、`REVIEW_REQUIRED` → `需复核`、`INCOMPLETE` → `无法判定`），不修改底层数据及状态定义。
  - 单笔与批次 HTML 报告共享 `_SHARED_REPORT_CSS`，严格遵循本规范：取消所有面板/卡片/表格/KPI/差异框圆角（`border-radius: 0`），仅状态徽章保留 `2px` 微倒角；统一冷白纯蓝与樱桃红 `#D2042D` 语义色、四角建筑刻度、发丝线 KPI 网格、`≥ 12px` 字号与六字体回退栈，零外网 CDN。
  - 修复批次摘要核心字段差异键名口径（统一 `diffCoreFields` 与 `totalCoreFieldsDiff`），补齐互不重叠的 `abnormalPolicies` 与 `passRate` 口径。
- **验收台账按批次展示批量任务报告（`backend/app/api/v1/batch.py`、`src/components/BatchLedgerReportsSection.tsx`、`src/components/VerificationRecordsPanel.tsx`、`src/App.tsx`）**：
  - 新增 `GET /api/v1/batch/ledger-reports` 按批次聚合报告检索接口（支持按单日、日期范围、状态和关键词筛选，含精确批次总体统计）及 `GET /api/v1/batch/jobs/{job_id}/ledger-report?inline=true` 在线预览参数，并同步登记 RBAC 策略。
  - 验收台账主工作区新增「批量任务报告」主视图，按批次展示完整对比报告并支持在 `z-50` `.wb-glass-modal` 中在线查看与一键导出 HTML/JSON，同时完整保留单笔核验明细与归档文件能力。

### 2026-12-15 (Sidebar: drop guides entry, hide nav scrollbar, three-line brand)

- **侧栏再收口（`SidebarNav.tsx`、`src/index.css`）**：移除「实施指南」菜单项；主导航隐藏垂直滚动条（`.wb-sidebar-nav`）；品牌区 Logo `h-12`，系统名三行「瑞智核芯 / 智核比对 / IntelliDiff」。

### 2026-12-15 (Sidebar logo max & breadcrumb serif title)

- **侧栏 Logo 与顶栏面包屑（`SidebarNav.tsx`、`AppShell.tsx`）**：展开态 Logo 提至 `h-11`（折叠态 `h-10` + 宽度上限）；顶栏面包屑「/」后标题改用 `font-serif`（`--font-serif`）。

### 2026-12-15 (Batch jobs & sidebar chrome: hide paths, timezone badges, shortcut kbd)

- **批量任务与侧栏再精简（`BatchJobsPanel.tsx`、`batchTimeRange.ts`、`SidebarNav.tsx`）**：删除手动跑批头栏「时区 / 目录」徽章与「00:00–09:00」快捷按钮；扫描窗口摘要去掉 `(Asia/Shanghai)`；调度底座数据源行仅保留「已配置/未配置」徽章，去掉路径、地址与「下载落盘」；侧栏「收起导航栏」去掉 `[` kbd 角标。

### 2026-12-15 (Workbench chrome cleanup: logo, upload header, focus toggle, audit panel)

- **壳层与上传头栏精简（`SidebarNav.tsx`、`ThreeWayUploadPanel.tsx`、`AppShell.tsx`、`App.tsx`）**：侧栏/抽屉品牌 Logo 放大为 `h-8`；上传头栏删除 Phase/签名说明长句与「已启用：PDF」后的引擎版本串；顶栏移除「专注模式」按钮；对比验证页不再挂载「引擎证据契约与覆检审计」面板。

### 2026-12-15 (Workbench toolbar: drop reflow mode, add highlight switch, raise zoom cap)

- **三栏工作台顶栏收口（`RealPdfDualViewer.tsx`、`viewerRegistry.ts`、`src/index.css`）**：移除视图态「跨页重排流」；顶栏最右侧并列「同步缩放 / 同步滚动 / 高亮显示」三开关（高亮默认开启，仅双栏对照生效）；画布缩放上限由 `145%` 提至 `200%`；「本页核对 / 全部页核对 / 归档至验收台账」改为纯文字按钮（加载中保留旋转指示）。

### 2026-12-09 (Comparison JSON & AI Observability Workspace Sections + Batch Email Source JSON Attachment)

- **工作台新增两个独立可观测展示区（`ComparisonJsonPanel.tsx`、`AiObservabilityPanel.tsx`、`App.tsx`）**：
  - **默认折叠与独立展开**：两个面板默认均为折叠态（`defaultExpanded = false`），折叠顶条保留核心实时摘要徽标（页数/区域/字段/JSON 体积；AI 执行态/调用数/时间线数）与旋转箭头按钮，互不影响地独立展开/收起；折叠不阻塞后台数据获取、任务执行、持久化或可观测性记录。
  - **JSON 对比结果**：采用 `0px` 直角 `.glass-panel` 切角玻璃面板与 `.wb-hairline-grid` 4 格指标条、内嵌 `.wb-glass-well` `Geist Mono` 交互式折叠树与格式化源码双视图，支持 `GlassRadioGroup` 切换「完整 JSON / 页面级 / 区域级 / 字段级」、键名/字段检索、一键展开/折叠、复制与下载 JSON，真实汇总后端引擎结果与浏览器逐页矢量核对结构。
  - **AI 调用情况**：采用 `0px` 直角 `.glass-panel`、4 格 `.wb-hairline-grid` 概览条（AI 基座配置与执行态、请求次数与耗时、Token 用量真实统计/不支持说明、处理引擎分工：AI 基座 vs 传统 OCR vs 确定性规则引擎）、流水线阶段耗时分解、可展开调用明细与纵向细线裁决时间线（明确区分确定性引擎、传统 OCR、AI 建议/调用链路、系统最终裁决与人工复核确认，标明采纳结果及原因），全程严禁虚构调用与 Token 数据，无紫色调或装饰性脉冲动效。
- **批量对比邮件源 JSON 附件开关与发送前摘要（`WorkbenchSettingsPanel.tsx`、`BatchJobsPanel.tsx`、`BatchEmailAttachmentSummaryCard.tsx`）**：
  - 在设置页「告警与推送」新增独立 `GlassRadioGroup` 开关「源 JSON 附件：开启 / 关闭」（默认关闭，保持既有纯文本邮件行为）。
  - 仅在开关开启时，于设置页与批量任务详情页展示「邮件发送前 · 源 JSON 附件摘要」（`.wb-glass-well` 内嵌 5 格 `.wb-hairline-grid`）：展示 JSON 文件名（`wb-mono`）、文件大小（`wb-num`）、批量任务 ID（`wb-mono`）、包含的 PDF 比对任务数及 JSON 生成状态徽标（`已生成且匹配` / `源 JSON 缺失` / `任务 ID 不匹配` / `附件生成失败`）。
  - 发送前强制校验附件状态为 `ready` 且与当前批量任务 ID 一致，不匹配或缺失时阻断推送并明确展示错误原因。

### 2026-12-08 (Core-Fields-Only Batch Report & Frontend JSON Viewer)

- **批量处理报告核心字段口径与前端 JSON 视图（`src/components/BatchJobsPanel.tsx`、`src/utils/batchReport.ts`、`src/types/batch.ts`）**：
  - 在「批量任务 → 任务概览」头栏新增次级玻璃按钮 `.wb-btn-secondary`「批量报告 JSON」（展开态应用 `.is-active`）与「导出报告 JSON」，支持直接预览、按保单状态（`全部保单 / 仅核心不一致 / 仅核心一致`）筛选、一键复制及导出标准 `batch-report-{jobId}.json`。
  - 展开面板沿用 `0px` 直角 `.wb-glass-panel`、`.wb-hairline-grid` 4 格核心一致性 KPI（已比对保单 / 核心一致保单 / 核心差异保单 / 核心一致率）、方案 03 `GlassRadioGroup` 与 Geist Mono `.wb-code` 等宽代码区；明确标示「仅关注核心字段 · 核心一致即保单一致」口径，并在单份合同速览同步展示批量报告核心字段一致性徽章。

### 2026-12-01 (Compare Upload UX, PDF Worker Path & Cherry-Red Semantics)

- **对比验证上传与 OCR 触发收敛（`App.tsx`、`ThreeWayUploadPanel.tsx`）**：移除「正在解析 PDF 第 N 页」文案与单边 `local_ocr_preview` 长文风险提示条；上传完成后不再自动调用本地/远端 OCR，图片页识别改由「本页核对 / 全部页核对 / 识别本页图像」显式触发；「全部页核对」按钮文案固定不改写。
- **PDF.js worker 固定路径（`src/utils/pdfBrowser.ts`、`public/pdfjs/pdf.worker.min.mjs`）**：`GlobalWorkerOptions.workerSrc` 改为 `/pdfjs/pdf.worker.min.mjs`，避免在后端静态托管（`:8011`）下动态导入哈希 `/assets/pdf.worker.min-*.mjs` 失败。
- **警告 / 严重语义色统一为樱桃红（`src/index.css`）**：`--color-warning` 与 `--color-danger` 均改为 `#D2042D`，软底 `#fdf2f4`、分隔 `#f0c4cc`；「单边预核对」「严重」等徽标与文案跟随该色。
- **对比工作台工具条与缩放修复（`App.tsx`、`RealPdfDualViewer.tsx`、`ThreeWayUploadPanel.tsx`、`pdfBrowser.ts`、`src/index.css`）**：核对/归档按钮移到三栏工作台页码下拉框右侧；删除「上一/下一差异页」；页码改为可见 `select.wb-input`；上传区双侧标题去掉前置图标；差异卡文案改为「基准」「候选」；KPI 可点击格恢复与邻格一致的内边距；默认同步缩放关闭，canvas 以 CSS 像素宽高呈现以修复缩放无效。
- **对比页续修（顶栏字号 / 整页 100% / 文案收敛 / 滚轮翻页）**：顶栏标题加大至桌面 `22px`；`100%` 改为视口 contain 整页；移除上传区「后端结论」井、KPI 与差异清单中的模型名展示；画布支持页缘滚轮翻页。
- **对比页交互收口**：页头去掉「待上传 / AI 终验」等徽标；账号菜单收窄；页码选择闭合态不显示差异数、展开才显示；修复同步滚动开关闭包；压低三栏工作台高度；加强「高亮差异」定位框；删除「核验本页印章图像」入口（保留纯图片页的「识别本页图像」）。

### 2026-11-30 (Compare Workbench — Three-Column Semantic Bench)

- **对比验证（`/`）改为三栏语义对比工作台（`App.tsx`、`ThreeWayUploadPanel.tsx`、`RealPdfDualViewer.tsx`、`src/index.css`）**：
  - 工作态移除首屏扇形卡。页头只留一组操作：未核对时「全部页核对」是唯一纯蓝主按钮；核对完成后「归档至验收台账」升为唯一纯蓝主按钮，页内不再重复核对按钮。
  - 双版 PDF 就绪后上传区收成单行文件条，页数不一致时居中警示；未上传与单边仍展开拖拽区，并保留文件输入遮罩。
  - 4 格遥测改为裁定、全页差异、核心字段一致率、终验引擎与耗时；差异格与字段格可滚到对应模块，超过 60 秒的耗时写成 `Xm Ys`。
  - 原双屏画布与逐页检查器并入同一直角玻璃工作台：左基准 PDF、中候选 PDF、右 340px 差异清单。支持独立或同步的缩放与滚动、热力叠加、高亮开关、Old/New 对照卡片，以及画布 BBox 与清单的双向定位。快捷豁免仍走原白名单接口并重算结论。
  - 核心字段矩阵改为「全部 / 仅看差异 / 已豁免」加搜索，保留归档前勾选与行内豁免；「前往验收台账」和底部「查看操作审计」改为次级玻璃按钮。主模块保持 `0px` 直角与四角建筑刻度，不使用编号英文眉标。画布缩放公式、`ContractViewer` 的 `transform: scale(...)`、`z-50` 弹窗与 `z-[60]` 灯箱未改。

### 2026-11-28 (Architectural Cut-Glass, Optical Depth Grid, Frameless Nav/Radio & CtaArrowButton)

- **验收台账（`/verification-records`）系统级 UI/UX 重构（`VerificationRecordsPanel.tsx`、`AcceptanceAnalyticsSection.tsx`、`src/index.css`）**：
  - 将「操作审计」「前往批量任务」「展开/收起深度分析」统一更换为微倒角次级玻璃按钮 `.wb-btn-secondary`（展开态新增 `.wb-btn-secondary.is-active` 轻品牌蓝激活态 + `180deg` Chevron），不再使用无框下划线箭头样式。
  - 4 格 KPI 摘要带新增顶部 `2px` `#2563eb` 联动指示条（`.wb-kpi-cell.is-active`），第 4 格取消嵌套白底小盒改用 `1px` 竖向发丝线并排；双轨进度条修复 `0%` 误导性蓝色短块，严格渲染纯空轨道；深度分析区接入 `.wb-collapse-panel` 平滑展开。
  - 主工作区重构为「主视图准星切换（核验明细 | 归档文件）+ 轻量回收站分段开关（`.wb-seg`）+ 单行搜索框与带前缀标签玻璃下拉筛选条（`.wb-filter-select-wrap`）」，彻底消除多组准星框扎堆；明细列表改用 `.wb-ledger-grid-row` CSS Grid 6 列严格对齐，表头内置全选/半选复选框，移除冗余「全选/清空/点行开详情」文案。
- **系统设置（`/settings`）深度交互重构（`WorkbenchSettingsPanel.tsx`、`src/index.css`）**：
  - 新增底部实时脏状态保存条（`.wb-settings-savebar`，跨分区精准计数、一键放弃更改与 `Ctrl+S / ⌘+S` 快捷保存），并移除分区快捷导航栏。
  - 「默认关注字段」重构为 2×2 发丝线语义网格（基础单证 / 人名与证件 / 险种与保费 / 银行与受益人）+ 搜索与快捷预设，新增严格无对勾符号的 `.wb-field-chip` 实线纯蓝/虚线通透状态区分；「批量任务」升级为定时联动 + 双列发丝源配对；「容差与忽略白名单」改为已生效规则前置 + 按需展开新增表单 + 两步确认防误删；「告警与推送」补充关闭态视觉降噪、SMTP 密码显隐眼睛按钮、收件人邮箱校验标签及空收件人智能禁用测试发送。
- **对比验证主页面（`/`）纵向 5 大模块重构（`App.tsx`、`ThreeWayUploadPanel.tsx`、`RealPdfDualViewer.tsx`）**：
  - 模块 1 顶部标题与实时结论条直接悬浮于光学景深画布之上（无外框），聚合实时裁定/终验引擎徽标与「本页核对 / 全部页核对 / 归档至验收台账」快捷入口；模块 2 双版数据源上传面板收敛为单层直角切割玻璃 + 内部 `1px` 竖向发丝分栏，并显式呈现单边预核对 `local_ocr_preview` 琥珀色警告条；模块 3 新增单层 4 格发丝遥测摘要带（裁定风险 / 差异与豁免实时重算 / 一致率与页覆盖 / 引擎与耗时）；模块 4 双屏画布左侧接入垂直版方案 03 `GlassRadioGroup` 页码章节快速索引轨；模块 5A 逐页要素检查器与模块 5B 核心字段矩阵拆分为独立直角切割玻璃面板，矩阵新增方案 03 状态筛选与归档前关注字段复选框；模块 5C 底部终端审计条以 Geist Mono 实时回显最近操作日志并衔接 `z-50` `AuditLogsModal`。
- **三层光学景深虚实网格衬底（`src/index.css`、`src/components/DirectoryPrimitives.tsx`、`src/App.tsx`）**：
  - 退役旧单平面 `body::before`/`body::after` 网格，引入 `OpticalDepthBackdrop`（`.wb-optical-backdrop`）：冷白基底 `#eef5fe → #f6faff → #f2f7fe` + 2 处缓慢漂移钴蓝/天蓝光斑（`blur(95px–110px)`）+ `2%` `fractalNoise` 颗粒防断层 + `80px` 清晰焦点网格（`#2563eb` 13% 与 `7px` 交点十字准星，非对称聚焦左上/右中/左下）+ `80px` 失焦散景模糊网格（`1.5px`、`blur(3.2px)`，错位分布外缘），自然呈现「清晰 → 模糊 → 消失」空间景深；移动端 `< 640px` 自动收敛模糊半径。
- **建筑级切割玻璃（Cut-Glass）、严格直角主模块与发丝网格（`src/index.css` 及全部业务组件）**：
  - 所有主模块、分区面板、玻璃井、KPI 容器、双屏画布容器、登录卡、扇形卡与表格外框强制 `border-radius: 0`，主面板采用 `135deg` `rgba(255,255,255,0.34) → rgba(235,244,255,0.16)`、`blur(22px) saturate(185%)`、顶/左 `1px` 镜面亮边与四角 `8×8px` `1px` 品牌蓝 L 型建筑刻度角标；仅按钮/输入框/徽章/芯片/图标/弹窗浮层保留 `2px–4px` 极克制微倒角。
  - 主内容柱放宽至 `1280px`，模块纵向间距调整为 `28px–36px`（`space-y-8 sm:space-y-9`）；数据源上传、验收台账 KPI、批量任务 KPI/详情与逐页概览指标升级为 `.wb-hairline-grid` `1px` 发丝切分，消除卡片套卡片嵌套。
- **顶部主导航方案 01 与页内单选组方案 03（`DirectoryPrimitives.tsx`、`GlassRadioGroup.tsx`）**：
  - `DirectoryFloatingPillNav` 去掉外层胶囊与底盒包裹，改为无外框悬空发丝轨道（`.wb-nav-rail`）+ `ResizeObserver` 驱动的 Uiverse `june7011/kind-donkey-56`（MIT）纯蓝弹性光束游标（`cubic-bezier(0.37, 1.95, 0.66, 0.56)`），移动端保持 `grid-cols-5` 零裁切。
  - `GlassRadioGroup` 去掉外层凹槽与边框，改为四角 `7×7px` `1.5px` `#2563eb` L 形准星聚焦框 + `5.5%` 淡纯蓝内光，并扩展支持 `orientation?: 'horizontal' | 'vertical'`。
- **新增无底框下划线箭头 CTA 组件（`src/components/CtaArrowButton.tsx`）**：
  - 基于 Uiverse `alexmaracinaru/empty-moose-12`（MIT）实现 `.wb-cta-arrow`，并按规范精确落地至全站 10 处非主按钮跳转与展开点位（对比空态、核心字段矩阵、批量调度与下钻、台账双轨摘要跳转/展开、对比底部审计、设置投递审计、站点页脚、台账详情弹窗导出离线报告）。

### 2026-11-27 (Batch Job Status Clarity, Next Scheduled Trigger Badge & Read-Only PDF Storage)

- **批量任务状态语义澄清与下次触发提示（`src/components/BatchJobsPanel.tsx`、`src/types/batch.ts`）**：
  - 批次任务层移除「等待」文案（分布图由 `执行中 / 等待` 收敛为 `执行中`，批次徽章统一映射为 `执行中`），消除“定时未到点会预生成等待任务”的误解；单批次内部并发队列中的待执行合同统一表述为 `排队中`。
  - 在「定时调度与执行底座」`.wb-glass-well` 新增 `.wb-badge-brand` 下次触发时间展示（`下次自动触发 · 今日/明日 HH:MM（到点生成任务）`），并优化空列表引导说明。
- **批量比对源 PDF 原位只读与 `/pdf-verify` 结果输出**：批量任务不再移动或删除 Linux 本地与青云对象存储中的源 PDF，比对结果仅以 JSON 写入青云 `pdf-verify/{yyyy}/{mm}/{dd}/{policyNo}/result.json`（失败写 `error.json`），并在后续跑批时自动跳过未变更的已核对合同。

### 2026-11-27 (Global High-Transparency Glassmorphism Upgrade, Login Simplification & Collapsible Alerts)

- **全站高通透玻璃拟态系统重构（`src/index.css` 及全部业务页面/组件）**：
  - 大幅降低四级光学玻璃表面不透明度：主面板 `0.36→0.22`、嵌套子卡片/KPI `0.30→0.18`（悬停 `0.46→0.30`）、凹陷玻璃井 `0.24→0.14`、玻璃按钮 `0.42→0.24`、悬浮顶导航 `0.44→0.28`（滚动态 `0.66→0.50`）、高清晰弹窗 `0.72→0.58`、登录卡 `0.34→0.20`、输入框 `0.34`、首屏扇形卡 `0.44→0.26`；背景网格提升至 `11.5%` / `0.28` 蒙版并增加 `@supports not (backdrop-filter)` 优雅降级。
  - 全面清理各业务组件内残留的 `bg-surface-0/65–95` 实色/高不透明遮挡块，统一为 `/24–/56` 通透磨砂玻璃与轻语义高光（保留 PDF 双屏 `<canvas>` 与放大灯箱图像画布的清晰衬底边界）。
- **全站统一 `GlassRadioGroup` 覆盖（`src/components/GlassRadioGroup.tsx` + 各工作区）**：
  - 扩展 `GlassRadioGroup` 支持 `disabled` 单项、通栏 `fullWidth` 与高条 `tall`（`40px`）模式；保留 Uiverse `june7011/kind-donkey-56` MIT 许可证署名与水平品牌蓝发光 `.wb-glider`。
  - 在「批量任务」（状态筛选）、「对比验证 → 双屏比对/要素检查/快速豁免」（视图切换、画布模式、页码筛选、要素分类、白名单类型）、「操作审计弹窗」（操作类型筛选）、「系统设置」（定时开关、旧合同来源、忽略规则类型、自动告警/STARTTLS）、「更新日志」（已交付变更/后续待办提醒）全量接入 `GlassRadioGroup`；仅保留翻页器与缩放步进器使用 `.wb-seg`。
- **登录页面及顶部账号简化（`src/components/LoginPage.tsx`、`src/components/OperatorIdentityBar.tsx`、`src/utils/api.ts`、`src/App.tsx`）**：
  - 去除登录及账号下拉中的「复核人姓名」输入与依赖，登录保留「工号」与「密码」两个字段，严格保持后端认证 API 契约不变。
- **「系统设置 → 告警与推送」平滑折叠交互（`src/components/WorkbenchSettingsPanel.tsx`、`src/index.css`）**：
  - 默认保持展开，支持点击标题区一键折叠/展开（通过 `.wb-collapse-panel` CSS Grid `0fr → 1fr` 过渡且适配 `prefers-reduced-motion`）；收起态持续呈现 `Bell` 玻璃图标徽标、功能说明与自动告警/收件人/最近发送状态徽章，内部原有 SMTP 与测试邮件能力全部完整保留。

### 2026-11-27 (High-Transparency Glassmorphism Glider Radio Group on Acceptance Ledger)

- **新增高通透横向玻璃滑块单选组件（`src/components/GlassRadioGroup.tsx`、`src/index.css`）**：
  - 基于 Uiverse `june7011/kind-donkey-56`（MIT License, Copyright Smit-Prajapati & june7011）重构为单行水平排布的高通透玻璃拟态单选组（`.wb-radio-group`），保留完整许可证署名注释与原生 `<input type="radio">` 语义及键盘方向键/焦点环（`--wb-focus`）可访问性。
  - 彻底移除原版硬编码紫色 `#9f3dff` 与纵向排布，改用工作台 `--color-brand-600`（`#2563eb`）/ `--color-brand-700`（`#1d4ed8`）品牌蓝体系；容器采用 `rgba(255,255,255,0.24→0.12)` 极高通透磨砂底、`blur(8px) saturate(145%)`、`rgba(15,23,42,0.07)` 细腻发丝环与顶部内高光，使底层冰白蓝网格清晰透现。
  - `.wb-glider` 由纵向 `translateY` 改造为水平 `translate3d`（结合 CSS `--wb-radio-count` / `--wb-radio-index` 等分兜底与 `ResizeObserver` 动态实测选中标签宽度/偏移，天然支持任意数量与不等宽文案选项），呈现底部 `2px` 品牌蓝渐变发光滑条与向上渐隐柔光束，保留 `cubic-bezier(0.37, 1.95, 0.67, 1)` 灵动过渡并兼容 `prefers-reduced-motion: reduce` 与窄屏单行自适应。
- **统一升级验收台账页内单选筛选与切换控件（`src/components/VerificationRecordsPanel.tsx`）**：将去重口径、时间范围、台账/回收站、来源轨道、风险等级、结论筛选及主工作区（核验明细/归档文件）共 7 处单选分段条统一替换为 `GlassRadioGroup`，消除同栏混用两套单选样式的割裂感，原有筛选联动与业务逻辑完全不变。

### 2026-12-03 (Track B3 — Dual-Mode Document Workbench, Coverage Honesty & Guardrailed Batch LLM UI)

- **文档类型切换与单次 AI 开关（`src/components/ThreeWayUploadPanel.tsx`、`src/App.tsx`）**：在「双版数据源」面板头栏接入紧凑 `GlassRadioGroup`（`自动识别 / 电子保单 / 产品说明书 / 通用文档`）与 `.wb-switch`（「AI 辅助」单次任务开关，默认由系统设置同步开启），复用冷白 Cut-Glass 面板规范与 `2-4px` 局部控制圆角，无序号大写眉标。
- **双模对比工作台升级（`src/components/RealPdfDualViewer.tsx`、`src/utils/pdfCompareHelpers.ts`）**：
  - 修复 `V-10`（移除热力图 `visualPages[0]` 越界回退，无当前页配对时在画布内展示诚实空态提示）与 `V-13`（后端引擎成功时抑制本地启发式 `allPageComparisons` 差异混入 `changeCards`）。
  - 在 `GlassRadioGroup` 新增第 3 视图态「跨页重排流」（`reflow`），呈现页间关联拓扑标签（`旧 P.X -> 新 P.Y` 与置信态）及跨页逻辑表核验摘要；新增 `pdf_object`（`PDF 对象差异`）与 `提示项`（`low + informational`）差异标签；展示分通道覆盖度状态胶囊（正文/表格/矢量/图像/视觉/OCR/二维码/PDF对象）及可折叠只读 `.wb-glass-well`「AI 辅助分析（只读建议，不改裁定）」抽屉。
- **通用文档标识归档与 Batch LLM 全局设置（`src/components/VerificationRecordsPanel.tsx`、`src/components/WorkbenchSettingsPanel.tsx`）**：验收台账列表与详情弹窗主标识升级为 `documentKey || policyNo` 并附文档类型 `.wb-badge`，支持产品说明书等无保单号文档完整归档；系统设置新增 `.glass-panel`「Batch LLM 辅助分析」配置区（全局开关、超时、最大差异数及兜底开关），同步绑定 `llmAssist` 脏状态检查与底部保存栏。

### 2026-11-27 (Batch Runtime Badges & Roadmap Follow-up Reminders Toggle)

- **批量任务执行底座状态徽章（`src/components/BatchJobsPanel.tsx`、`src/types/batch.ts`）**：在「定时调度与执行底座」`.wb-glass-well` 内复用现有 `.wb-badge` / `.wb-badge-brand` 展示当前主库方言（`MySQL` / `SQLite`）与跑批隔离模式（`独立子进程池 · N 并发 · Ts 超时隔离`）。
- **更新日志「已交付变更 / 后续待办提醒」分段切换（`src/components/RoadmapPanel.tsx`、`src/components/RoadmapFileTree.tsx`、`src/data/roadmapSeed.ts`）**：在透明目录树顶部新增 `.wb-seg` 双段开关（默认展示 `已交付变更`，可一键切至 `后续待办提醒` 查看已登记的潜在风险与后续演进计划，标题旁配 `.wb-badge-brand` 状态标），全程保持纯自然语言可读表述、零代码文件名暴露。

### 2026-11-26 (Systemic Aesthetic & UI/UX Upgrade — Kobra Systems × Nucleo Glass)

- **全局 Design System 光学玻璃与微浮雕重构（`src/index.css`）**：
  - 保留冷白纯蓝品牌色板与六字体协同体系，升级为四级校准光学磨砂表面（主面板 `0.64→0.48`、子卡片 `0.74→0.58`、凹陷井 `0.46→0.36`、悬浮导航 `0.74→0.90`、弹窗 `0.95→0.90`），全面引入 Kobra 风格发丝外环（`rgba(15,23,42,0.065–0.095)`）、顶部 `1px` 镜面内高光与多段物理漫反射阴影。
  - 新增 Nucleo Glass 风格四层光学磨砂图标容器 `.wb-glass-icon`（`sm / md / lg` 及 5 组语义色调）与 React 原语 `GlassIconBadge`。
  - 升级全站排版字阶与行高节奏：主标题 `24px / 1.38`、副标题 `18px / 1.48`、卡片标题 `16px / 1.5`、正文 `15.5px / 1.72`、元信息 `13.5px / 1.62`、业务数据 `14px / 1.58`、等宽代码 `13px / 1.6`、KPI 主值 `28px / 1.15`；清零全站活跃组件中所有 `< 12px`（`9px / 10px / 11px`）极小字号。
  - 放宽布局与组件空间节奏：主内容柱扩至 `1220px`，区块间距 `56px`，面板内边距 `32px`，KPI 内边距 `20px 22px`，表格单元格 `15–16px × 18px`，按钮高 `38px`（圆角 `10px`）、输入框高 `42px`（圆角 `10px`），`select.wb-input` 统一自定义垂直居中下拉箭头；独立 `.wb-chip` 增加清晰磨砂底与发丝外边，与激活态蓝框白卡区分明确。
  - 同步升级 `RoadmapFileTree` 只读目录树字号（`13.5px–24px`）、行高（`1.65–1.72`）与节点间距（`18px`），保持无玻璃态轻盈质感。
- **壳层、导航、扇形卡与交互稳定性修复（`src/App.tsx`、`src/components/DirectoryPrimitives.tsx`、`src/components/OperatorIdentityBar.tsx`、`src/components/ErrorBoundary.tsx`）**：
  - `DirectoryFloatingPillNav` 升级为 `rounded-2xl` 悬浮磨砂胶囊，桌面项高 `40px`，移动端切换 `grid-cols-5` 实现 `390px` 视口 5 项全览零裁切；`DirectoryEdgeScrims` 移除底部 `128px` 重度雾化遮罩，仅保留顶部轻柔渐隐衬垫。
  - 修复 `ScrollReveal` 在 SPA 切页至超高面板或滚动后停滞于 `opacity: 0` 的问题（改为 `threshold: 0` + `120px` 预视口判定 + `360ms` 兜底），并在 `App.tsx` 路由切换 `go()` 时自动回顶。
  - `OperatorIdentityBar` 账号菜单升级为高清晰 `.wb-glass-modal`（`316–336px`），展开态免疫 `.is-away` 隐藏，移动端滚动 `20px` 即自动淡出避免遮挡正文；`DirectoryCollage` 卡片增宽至 `228px`、移动端缩至 `--scale: 0.56` 防左右裁切并稳定触发悬浮目的地标签。
- **全站业务页面与弹窗系统性升级**：
  - `src/components/LoginPage.tsx`：居中磨砂登录卡加宽至 `448px`（圆角 `22px`、`p-7 sm:p-9`），按钮与输入统一 `48px`（`h-12`），技术支持浮层升级为 `.wb-glass-modal`，入场动效收紧至 `480ms / 40ms delay`。
  - `src/components/ThreeWayUploadPanel.tsx`：两侧 PDF 子卡嵌入 `GlassIconBadge`、增高至 `188px`、`h-2` 玻璃进度条与 `44px` 触感上传区，保留绝对定位文件输入契约。
  - `src/components/RealPdfDualViewer.tsx`、`src/components/PageElementsInspector.tsx`、`src/components/QuickExemptControl.tsx`：统一工具条 `h-10` 高度与页码索引卡片 `12px+` 字号；彻底改造 `PageElementsInspector` 的微字徽章与紧缩键值/表格/视觉要素区，全面对齐 `.wb-table`、`.wb-badge` 与 `GlassIconBadge`；白名单浮层升级为 `340px` `.wb-glass-modal`。
  - `src/components/VerificationRecordsPanel.tsx`、`src/components/AcceptanceAnalyticsSection.tsx`、`src/components/StudioAnalytics.tsx`：验收台账 4 枚放行 KPI 移动端切换单列防纵折，双轨拆解卡锁定右侧按钮防挤换行，Top 8 缺陷与每日致命芯片全面 ≥ `12px`，归档表单、明细行与详情/灯箱弹窗留白与字号系统升级。
  - `src/components/BatchJobsPanel.tsx`、`src/components/WorkbenchSettingsPanel.tsx`、`src/components/AuditLogsModal.tsx`、`src/components/MethodologyGuide.tsx`：统一各模块卡片与井内边距（`p-5 sm:p-6`）、`GlassIconBadge` 标题点缀、`AuditLogsModal` 移动端页头防折行、以及方法论页 4 卡片升级与阶段三文案术语修正。

### 2026-11-25 (Six-Font Typography System & Editorial Pairing)

- 全站字体体系升级为六字体协同规范，明确单一职责边界并同步更新 `index.html`、`src/index.css`、全站业务组件与 `DESIGN.md`：
  - **汇文明朝体（`--font-display` / `.wb-display`）**：统一用于 Hero 品牌标题、登录页卡片品牌主标与页脚品牌名，`400` 字重禁止假粗体。
  - **Adobe Jenson Pro（`--font-serif-en` / `.wb-serif-en`、`EB Garamond` WebFont 光学伴侣）**：承接英文衬线标题、标语、上传卡片/指南双语眉标、登录分隔 `or`、更新日志 L1 日期及衬线标题中的拉丁字母。
  - **源云明体（`--font-serif` / `.wb-title`、`.wb-subtitle`、`.wb-emphasis`、`GenWanMin2` WOFF2 动态分片）**：全面接管页面主标题、子标题、重点强调文字与更新日志 L2 分类标题，配 `text-wrap: balance` 与舒展行高字距。
  - **思源黑体（`--font-sans`）**：承接全站中文正文、导航、表格与常规 UI，位于 `Inter` 之后保障中英文自然混排。
  - **Inter（`--font-num`）**：承接英文正文、KPI 指标、计数、百分比、保单号与核对值，全局启用 `tabular-nums lining-nums` 与 `cv05 / cv11`。
  - **Geist Mono（`--font-mono` / `.wb-mono`）**：全面替换 `JetBrains Mono`，统一用于代码、字段 XPath、任务/台账/审计 ID、SHA256 哈希、对象存储前缀、版本号、技术眉标及系统状态徽章/实时轮询芯片。

### 2026-11-25 (Batch Jobs vs Acceptance Ledger Responsibility Split & Nav Reorder)

- 顶部主导航与页脚将「批量任务」调整至「验收台账」之前（`对比验证 / 合同文件 / 批量任务 / 验收台账 / 系统设置 / 实施指南 / 更新日志`），契合先执行跑批、再复核验收的业务流程。
- 彻底消除「批量任务」与「验收台账」的双向功能重叠：
  - `BatchJobsPanel.tsx` 移除页内重复渲染的 4 列核心字段对照矩阵，改为轻量「单份合同问题速览与执行诊断」+ 一键「验收台账详情」直达裁定弹窗；合同明细新增「仅看异常/差异」快捷筛选芯片，本批次问题汇总新增直达「验收台账」入口，并将旧标签「偏差台账」统一为「验收台账」。
  - `AcceptanceAnalyticsSection.tsx` 移除深度分析区重复的「批量任务与新旧配对汇总（batch_jobs）」指标卡，保留轻量「前往批量任务 →」跳转条及待配对/待续跑提示。
  - `VerificationRecordsPanel.tsx` 与 `App.tsx` 支持关闭详情弹窗时重置聚焦 ID，确保从「批量任务」反复跳转同一合同详情始终稳定弹出。

### 2026-11-25 (Roadmap Transparent Glass-Free Delivered Directory Tree & Development Log)

- 将「路线图」（`/roadmap`）精简为仅保留 `roadmap/` 主体展示区域的透明无玻璃态视图：移除外层 `.dir-sheet` 玻璃面板、顶部独立标题与 4 张 KPI 子图层，直接呈现于轻量通透的冰白网格画布上。
- 严格仅展示已完成并实际交付的系统变更（不展示规划中、待开发或进行中事项），彻底移除代码片段、接口/文件路径及技术标识符展示；目录树通过四级递增首段缩进（`.wb-filetree-l1`–`l4`）与 `1px` 无图标连接线逐级清晰呈现日期、开发类别与易读事项描述。
- 新增根目录 `development-log.md` Markdown 开发文档，按日期沉淀系统每日开发内容与变更记录。

### 2026-11-25 (Unified Acceptance Ledger — Merge 偏差清单 & 验收看板)

- 按方案 A 将原「偏差清单」与「验收看板」合并为单一主导航页 **「验收台账」**（`/verification-records`，主导航收敛为 7 项；保留 `/analytics` 路由别名并自动展开深度分析区）。
- 新增模块化子组件 `AcceptanceAnalyticsSection.tsx` 并移除旧 `AcceptanceDashboardPanel.tsx`：顶栏统一「最新合同口径（去重）/ 全部流水」与「近 7 天 / 近 30 天 / 全部」联动控制上方统计与下方台账；退役原偏差清单重复的 4 枚 sparkline KPI 卡、16 条旧趋势/分布图及 Top 5 评估条，保留 4 枚放行 KPI 卡 + 双轨健康摘要条 + 可折叠深度分析区（双轨 4 格矩阵、引擎占比、Top 8 缺陷分轨排行、每日双轨通过率趋势、`batch_jobs` 配对汇总），点击任意指标就地筛选下方明细列表。

### 2026-11-25 (Daily Development Roadmap & System Changelog)

- 主导航新增第 8 项「路线图」（`/roadmap`）及页脚入口，引入 `RoadmapPanel.tsx` 按日时间轴展示系统演进与每日开发内容，支持按状态/分类/日期/关键字筛选、在线增删改、状态快捷流转与 Markdown 导出，并配套 `/api/v1/roadmap-entries` 持久化接口与审计留痕。

### 2026-11-25 (Terminology, brand, settings)

- 「旧平台」统一为「打印服务商」，「新平台」统一为「打印平台」。产品名改为「瑞智核芯•电子保单核验」，Logo 与标题间距收紧。
- 设置页移除「本地保单原件保留与 TTL 清理」分区及相关前端状态。

### 2026-11-25 (Upload and preview chrome)

- 上传区去掉「已就绪」胶囊、比对进行中的后端提示，以及两侧眉题上的文件图标。
- 原件画面标题与双屏画布合成同一块玻璃卡。要素页去掉「完整识别文本与段落」和识别引擎说明。

### 2026-11-25 (Login gate, grid, upload progress)

- 未登录默认进入 `/login`，业务路由在登录后使用资源路径。接口 `401` 清除会话并回到登录页。
- 背景网格改为 `80px`，并用多层径向蒙版做出同一色调的虚实变化。
- 打印服务商与打印平台 PDF 上传位增加无描边、无阴影的玻璃进度条，绑定文件读取和页面解析进度。

### 2026-11-25 (Footer wordmark and glass shadow)

- 页脚去掉「电子保单双版比对」水印。玻璃主容器、导航、弹窗、登录卡、扇形卡、玻璃按钮和输入框恢复外阴影与顶部内高光，描边仍为无。

### 2026-12-31 (Dual PDF Verification Mode & Document Profile Selector)

- **双核验模式与文档规范选择（`ThreeWayUploadPanel.tsx`、`RealPdfDualViewer.tsx`、`pdfCompareHelpers.ts`）**：在 PDF 上传工具条（展开态与收起文件条）新增 `GlassRadioGroup` 策略切换「容错兼容 | 严格核验」；切换至「严格核验」时动态展示 `.wb-input` 文档规范下拉（无固定纸型 / ISO B5 横版保单 250×176mm / ISO A4 竖版 / ISO A4 横版 / 产品说明书 / 保险批单），在保单核验工作区自动建议 ISO B5 横版但允许自由切换；工作台元信息栏仅对严格模式任务渲染樱桃红 `.wb-badge-danger` 策略徽章及 `.wb-badge-warning` 规格偏离计数（严禁将历史容错任务误标为严格模式），且严格模式侧栏放行全部版式位移、字体样式、矢量装饰与几何规格差异。

### 2026-12-31 (Unified Stop-Compare Control)

- **全格式统一「停止对比」交互控件（`StopCompareButton.tsx`）**：在 PDF 对比工作台（`RealPdfDualViewer.tsx` 侧栏实时进度头、`PolicyReleaseGateBanner.tsx`、`GenericPdfOverviewStrip.tsx`、历史运行中恢复卡片）以及全部非 PDF 多格式工作台（`MultiFormatWorkbench.tsx` 展开操作栏与收起文件条，覆盖图片/TXT/Markdown/JSON/XML/YAML/CSV/代码）复用统一的 `StopCompareButton` 组件；严格沿用 `.wb-btn-danger-ghost`（`3px` 微倒角、樱桃红 `--color-danger` `#D2042D`、`≥ 12px` 字号、`Square` 图标，停止中切 `Loader2` 禁用防连点）；任务主动停止后状态统一呈中性「已停止」徽章并提供「重新比对」恢复入口，遵循 Fail-Closed 不将未完成任务标为一致。

### 2026-11-25 (Glass chrome)

- 玻璃主容器、子卡片、玻璃按钮和输入框的常态去掉描边、外阴影和顶部内高光。底色、透明度、模糊和主题色不变。输入聚焦与文件拖拽仍保留品牌色提示。

### 2026-11-25 (Login card)

- 登录顶栏去掉玻璃底、Logo 和产品名，只留 Back 与 Contact support。卡片标题改为「瑞智核芯•电子保单核验」，快捷入口收成「统一认证平台登录」。登录卡改为白 25% 底、`blur(40px) saturate(160%)`、1px 白边和顶部内高光。

### 2026-11-25 (Account menu)

- 对比验证页移除核心运行统计带与 CST 时钟。右上角账号入口改为未登录只显示「登录」、登录后显示用户芯片；点击芯片可退出并回到登录页。

### 2026-11-25 (High-Transparency Glass)

- **单层高通透玻璃（`src/index.css`、`ThreeWayUploadPanel.tsx`、`UploadedContractsPanel.tsx`）**：退役 `.dir-tray` 外框。面板 25%、子卡片 20%、上传/次级按钮 30%，模糊 `saturate(150%)`，只保留 1px 白边与克制内高光。拖拽悬停边框仍为 `#2563eb`。品牌色、语义色和字体 Token 未改。
- **折射底**：网格透明度提到品牌蓝 11%，并增加两处品牌色弥散光斑。导航、弹窗和登录卡保持更高不透明度，避免字落到滚动内容或壁纸上。

### 2026-11-25 (Login Page Redesign — Full-Screen RUI Wallpaper × Centered Glassmorphism Card)

- **全屏壁纸与居中玻璃卡片布局（`LoginPage.tsx`、`src/index.css`）**：退役旧版 `1:1` 左右分栏 `.wb-login-brand`，改为以 `/assets/RUI_wallpaper.jpg`（`cover` + `center bottom`）为全屏背景的 `.wb-login-stage`、通栏悬浮极简玻璃顶栏 `.wb-login-topbar`（无 `Back`、无 Logo；右 `Contact support`）以及居中 `.wb-studio-frame.wb-login-card` 核心玻璃面板（通栏 `.wb-btn-raised` 统一认证、正体 `or` 分割线、`工号`/`密码` `.wb-input` 与主题蓝 `.wb-btn-primary`「登录」按钮；登录页字号整体大一号）。

### 2026-11-24 (Acceptance Dashboard — Dual-Track Quality Analytics & Ledger Drill-Down)

- **7 项主导航与「验收看板」（`AcceptanceDashboardPanel.tsx`、`App.tsx`）**：主导航扩展为 7 项（在「偏差清单」与「批量任务」之间新增「验收看板」），严格沿用冷白纯蓝玻璃卡片与四字体规范，采用原生 SVG 与 CSS 进度条呈现全局汇总、左「手工上传轨道」× 右「批量对象存储轨道」对照、Top 8 高频缺陷字段双轨分布、按日趋势及批量配对汇总，无记录时展示 `0` / `—` 空态。
- **看板与「偏差清单」一键联动下钻（`VerificationRecordsPanel.tsx`、`contract.ts`）**：在「偏差清单」增补来源（手工/批量对象存储）、风险等级（通过/严禁上线/严重/轻微）及终验引擎过滤芯片，支持从「验收看板」点击任意状态数字或缺陷字段直达对应合同列表。

### 2026-11-24 (Stage 2 Enhancement — False Positive Suppression, Evidence Persistence, Decision Strip & Batch Recovery)

- **误报治理与差异白名单（`QuickExemptControl.tsx`、`WorkbenchSettingsPanel.tsx`、`ignoreRules.ts`）**：新增共享内联控件 `QuickExemptControl` 及设置页「容差与忽略白名单」管理区；在「对比验证」与「偏差清单」详情实时识别并折叠 `exempted` 合理差异，移除其阻断裁定计数但完整保留审计线索。
- **BBox 缺陷截图固化与带图导出（`VerificationRecordsPanel.tsx`、`api.ts`）**：在台账详情字段表与引擎差异区并排嵌入 `.data/evidence/{record_id}/` 局部截图缩略图与 `z-50` 放大灯箱，并在列表批量区及弹窗头部接入图文 ZIP 与离线 HTML 报告导出。
- **上线质量评估概览条与多轮复测串联（`VerificationRecordsPanel.tsx`）**：新增紧凑型评估概览区（总合同数、最新通过率、致命待清零合同与高频缺陷 Top 5 筛选芯片），新增「最新轮次 / 全部归档」切换、行内 `历史(N)` 折叠展开与详情弹窗多轮复测对比（复测关闭 / 仍未修复 / 本轮新增）。
- **批量双端对象存储对齐与中断续跑交互（`BatchJobsPanel.tsx`、`WorkbenchSettingsPanel.tsx`）**：增加旧合同本地目录 / 青云对象存储前缀双模配置（严格保持凭证仅读环境变量）、任务「断点续跑 / 重试失败项」按钮，以及合同明细的 `对象存储旧件` / `待补齐配对` / `已重配` 状态标识。

### 2026-11-24 (Stage 1 P0 Base & Compliance Governance Hardening)

- **方案 A 免登录直入与轻量复核人治理（`OperatorIdentityBar.tsx`）**：恢复单机桌面免登录直接进入工作台（保留 `LoginPage.tsx` 置于 `VITE_REQUIRE_LOGIN=true` 可选开关之后）；在顶栏右侧引入 `OperatorIdentityBar`，维护复核人姓名与工号并通过 `X-Operator-Name` 随请求头上报，当服务端启用 `ADMIN_ACCESS_TOKEN` 时自动弹出管理口令录入态。
- **台账软删除回收站、终验引擎来源与本地 OCR 风险提示（`VerificationRecordsPanel.tsx`）**：新增「正常台账 / 回收站」切换、`恢复记录`、顶栏「操作审计」入口、`批量导出` 交互绑定；每条台账持久化并渲染 `verifyEngine` 来源徽章（`AI 终验` / `规则降级终验` / `本地 OCR 预览`），并对 `local_ocr_preview` 增加语义化琥珀警告条提示其不作双版本一致结论。
- **操作审计（`AuditLogsModal.tsx`）**：在 `z-50` 弹窗层级新增操作审计日志查看器，全程保持既有白色/冷蓝配色与四字体规范。设置页的本地保单原件 TTL 清理分区已退役。

### 2026-11-24 (v2 — Nectarline Studio craft × preserved fonts & cool-blue/white palette)

- **严格锁定现有字体族与配色 Token**：完整保留 `src/index.css` 中 `@theme` 定义的全部 5 组 `--font-*` 字体族栈及 `--color-*` 品牌与语义色值，未引入紫色调、`Three.js` 3D 物体或 WebGL 着色器特效。
- **引入 Nectarline Studio 视觉工艺与微交互**：新增导航滚动深化状态 `.is-scrolled`、Hero/登录页文字 `.wb-line-mask` 滑升入场、`.dir-sheet` 与 `.wb-studio-frame` 顶部 `1px` 镜面高光线、4 列发丝边框统计带 `WorkbenchStatsStrip`（`≤ 820px` 自动 `2×2`）、带生长高光线的 3 步流程条 `WorkbenchStepsStrip`、脉冲 `LiveStatusChip` 与箭头微移 `ArrowActionLink`。
- **升级台账与批量分析图表（`StudioAnalytics.tsx`）**：基于真实台账与批量历史数据构建零依赖立方平滑 SVG `StudioSparkline`、`1.75fr / 1fr` `StudioDualTrendChart` 面积趋势图与 `StudioDistributionBars` 分布条，并全面支持 `prefers-reduced-motion: reduce`。
- **清理死代码与升级结构化页脚**：重构 `DirectoryFooter` 为多栏工作台导航页脚并附低不透明水印字标 `.wb-footer-wordmark`，移除 `DirectoryPrimitives.tsx` 中已退役的无用旧导出。

### 2026-11-24 (restore latest business baseline + calibrated glassmorphism + 4-font typography)

- 基于 `stash@{0}` 完整恢复登录页（`LoginPage.tsx` 与会话门禁）、纯双版本 PDF（移除 XML 上传与核对列）、内嵌定时调度与页内审计的 `BatchJobsPanel` 以及邮件告警设置。
- 加固 `WorkbenchSettingsPanel.tsx` 异步读取/保存/测试邮件的 `try / catch / finally` 与默认关注字段初始化，避免服务异常时停留在“正在读取设置…”。
- 重构亮色光学玻璃拟态系统：通过 `#f1f6fe` 冰蓝径向光晕与 `body::before` 极细冷蓝网格作为折射介质，搭配 46%–82% 校准透光层与镜面内高光边，为登录右卡、上传卡片、双屏对比、KPI 看板、设置分区与详情弹窗提供真实可读的磨砂层次。
- 全站应用「汇文明朝体 + 思源宋体 SC + 思源黑体 SC + Inter」四字体体系、响应式字号/间距 Token（`1160px` 内容柱、`.wb-sheet-pad`、`@media (max-width: 639px)`），并修复 `<main>` `z-10` 与 `.wb-reveal.is-visible` 的层叠/定位陷阱。

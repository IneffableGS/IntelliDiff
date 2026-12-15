# CIVS 多格式内容对比与差异验证平台 — Phase 2–3 全量功能建设实施报告

> **文档路径**：`docs/proposals/multi-format-platform/PHASE_2_3_IMPLEMENTATION_REPORT.md`  
> **交付日期**：2026-12-14  
> **覆盖阶段**：Phase 2A（TXT / JSON / XML / YAML / CSV）、Phase 2B（图片）、Phase 3A（Markdown）、Phase 3B（多语言代码）、对应前端专业查看器与统一工作台、文档同步  
> **工程口径声明**：本报告严格区分**当前沙箱容器内已实际执行并通过的验证**与**受限于容器环境而留待 Phase 4–5 在宿主机/内网补齐的验收门禁**；Phase 0–1 既有的 Gate 0–3 生产发布限制保持 `BLOCKED` 不变，绝不越权宣告生产就绪。

---

## 一、Phase 2–3 实现总览

在 Phase 0–1 统一对比平台底座（`/api/v1/compare/*`、`unified-diff-protocol-v1.0`、`compare_tasks`、左侧可折叠导航五区 `AppShell`）基础上，本轮一次性完成了 **5 套新增后端原生对比引擎**、**5 套前端 Cut-Glass 专业差异查看器**、**统一多格式工作台（`MultiFormatWorkbench`）** 以及 **嵌入 API 实机桥接（`cli_runner.py` + `server.ts`）** 的全量研发与集成：

| 阶段 | 格式家族 | 引擎标识 | 支持格式 | 前端查看器 | 当前状态 |
|---|---|---|---|---|---|
| Phase 1（既有保护） | PDF 文档 | `pdf_v31` (`engine-v3.1-recovery-rc1`) | `.pdf` | `RealPdfDualViewer`（既有 100% 保护） | **Active（0 字节改动）** |
| Phase 2A | 纯文本 | `text_v1` | `.txt`, `.log`, `.ini`, `.conf`, `.cfg`, `.env` | `TextDiffViewer` | **Active（已上线并实测）** |
| Phase 2A | 结构化数据 | `structured_v1` | `.json`, `.xml`, `.yaml`, `.yml`, `.csv`, `.tsv` | `StructuredDataViewer` | **Active（已上线并实测）** |
| Phase 2B | 图片 | `image_v1` | `.png`, `.jpg`, `.jpeg`, `.bmp`, `.tif`, `.tiff`, `.webp` | `ImageDiffViewer` | **Active（已上线并实测）** |
| Phase 3A | Markdown 文档 | `markdown_v1` | `.md`, `.markdown`, `.mdx` | `MarkdownDiffViewer` | **Active（已上线并实测）** |
| Phase 3B | 多语言代码 | `code_v1` | `.py`, `.ts`, `.tsx`, `.js`, `.jsx`, `.java`, `.sql`, `.go`, `.sh`, `.html`, `.css`, `.c`, `.cpp`, `.h` | `CodeDiffViewer` | **Active（已上线并实测）** |

全平台所有 6 大格式家族统一接入 `/api/v1/compare/*` 接口簇，统一输出 `unified-diff-protocol-v1.0` 结构化结果，统一遵守 `FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS` 的 Fail-Closed 裁决优先级，且新增功能**零外网依赖、零新增必选 Python/npm 生产包、零默认外部 LLM 调用**。

---

## 二、后端新增引擎清单与核心能力说明

全部新增后端引擎位于 `backend/app/services/compare_engines/`，继承统一的 `NativeCompareEnginePlugin` 抽象基类（`base_native.py`），并注册在 `backend/app/services/compare_platform/registry.py` 中。

### 1. 公共引擎基础与文本算法层
- **`backend/app/services/compare_engines/base_native.py`**：封装统一输入校验（文件存在性、大小上限）、Fail-Closed 结论收敛（解析异常、未覆盖区域、截断或安全拦截严禁返回 `PASS`）、统一 `UnifiedDiffResult` 组装与耗时统计。
- **`backend/app/services/compare_engines/text_common.py`**：提供全离线编码嗅探（UTF-8 BOM / UTF-16 BOM / UTF-8 / GB18030 / Latin-1）、行尾符检测（`LF` / `CRLF` / `CR` / `MIXED`）、二进制/NUL 字节检测、大文件行数/字节上限保护（超限标记 `truncated=True` 并触发 Fail-Closed）、行级序列对齐（`SequenceMatcher`）与行内字符级修订分段（`inlineSegments`）。

### 2. 纯文本对比引擎（`text_v1`）
- **文件**：`backend/app/services/compare_engines/text_engine.py`
- **核心能力**：
  - 自动识别两侧文件编码与换行符，显式上报编码或行尾符不一致元数据差异。
  - 支持配置项：`ignoreWhitespace`、`ignoreBlankLines`、`ignoreCase`、`ignoreLineEndings`、`contextLines`。
  - 输出统一差异列表（含旧/新行号锚点、修改类型 `added`/`removed`/`modified`、风险等级）与面向查看器的 `hunks` / `rows` 行内高亮载荷。

### 3. 结构化数据对比引擎（`structured_v1`）
- **调度入口**：`backend/app/services/compare_engines/structured_engine.py`（根据子格式路由至 JSON / XML / YAML / CSV 专用内核，统一归一化 `primaryKey`、`arrayMatchMode`、`numericTolerance`、`ignoreKeyOrder`、`ignoreComments`、`delimiter` 等配置）。
- **JSON 内核（`json_engine.py`）**：
  - 递归构建 JSONPath 语义树（如 `$.policy.premium`、`$.riders[0].amount`），精确区分键新增、键删除、类型变更与值变更。
  - 支持数值容差比较（`numericTolerance`）、数组按索引或主键字段对齐（`arrayMatchMode` + `primaryKey`），并支持忽略键顺序与空白格式差异。
  - 语法解析失败时直接返回 `INCOMPLETE` 并携带行列报错位置，绝不降级成误导性 `PASS`。
- **XML 内核（`xml_engine.py`）**：
  - 在解析前强制扫描并拦截 `<!DOCTYPE`、`<!ENTITY` 及外部实体声明，杜绝 XXE 与实体扩展攻击（直接返回 `INCOMPLETE` 并记录安全阻断证据）。
  - 逐层比较元素路径、命名空间、属性字典与规范化文本节点，输出 XPath 风格路径锚点。
- **YAML 内核（`yaml_engine.py`）**：
  - 当宿主环境安装 `PyYAML` 时优先使用 `yaml.safe_load`（禁止不安全反序列化），未安装时自动切换至内置纯 Python YAML 1.2 安全子集解析器。
  - 强制拦截显式不安全标签（如 `!!python/`），并内置**锚点与别名展开节点计数上限（`MAX_YAML_NODES = 60000`，含块级与流式列表/映射 `[*a, *a]` 递归计数）**，确定性阻断 Billion Laughs 指数膨胀炸弹并返回 `INCOMPLETE`。
- **CSV/TSV 内核（`csv_engine.py`）**：
  - 自动识别分隔符（逗号 / 制表符 / 分号 / 竖线）与表头行，检测列头增删与列序变化。
  - 支持按主键列（支持单列或复合主键列表）对齐数据行或按行号对齐，精确输出行号/主键、列名与单元格旧/新值差异，同时提供结构化表格差异矩阵供前端渲染。

### 4. 图片对比引擎（`image_v1`）
- **文件**：`backend/app/services/compare_engines/image_engine.py`
- **核心能力**：
  - 通过文件头魔数严格校验 PNG / JPEG / BMP / TIFF / WebP，拒绝伪装扩展名；读取尺寸、位深与颜色空间元数据。
  - **解码策略**：优先使用已安装的 `Pillow` / `opencv-python-headless` 实现全格式 RGBA 像素级比对；在仅含 Python 标准库的受限环境中，内置纯 Python 原生 PNG（支持 zlib 解压、全部 5 种扫描线滤波器与 RGB/RGBA/灰度/调色板色彩类型）及 BMP（24/32-bit）像素解码器，对非 PNG/BMP 且缺 Pillow 的场景明确上报未像素覆盖并执行 Fail-Closed（字节不同或无法完整像素解析时绝不返回 `PASS`）。
  - 计算逐像素 L1 差异掩码、差异像素数、差异占比（`diffPixelRatio`）、最大通道差值、连通区域差异包围框（`diffRegions`），并离线生成叠加差异高亮图与热力图（PNG base64 data URI，无任何外部资源）。

### 5. Markdown 文档对比引擎（`markdown_v1`）
- **文件**：`backend/app/services/compare_engines/markdown_engine.py`
- **核心能力**：
  - 同步产出三类视图数据：**源码行级 diff**、**结构区块树 diff**（标题层级 `h1–h6`、段落、有序/无序列表、GFM 表格、围栏代码块、引用块、链接与图片引用）与**安全渲染 HTML**。
  - 渲染器采用纯 Python 离线 Markdown-to-HTML 生成加**严格白名单 XSS 净化**：剥离 `<script>`、`<iframe>`、`<object>`、`<embed>`、`<style>`、`on*` 内联事件处理器以及 `javascript:` / `vbscript:` / 危险 `data:` URI，确保前端渲染对比安全可控。

### 6. 多语言代码对比引擎（`code_v1`）
- **文件**：`backend/app/services/compare_engines/code_engine.py`
- **核心能力**：
  - **纯静态只读分析**：严禁 `exec` / `eval` / 子进程执行待对比源码。
  - 支持 11+ 语言自动识别与手动指定（Python、TypeScript、JavaScript、Java、SQL、Go、Shell、HTML、CSS、C、C++ 等）。
  - **Python 原生 `ast` 分析**：解析类、函数/异步函数、参数签名、装饰器、导入依赖变更，精确报告符号级新增/删除/签名修改/函数体修改。
  - **非 Python 语言轻量结构解析器**：按语言正则与词法规则提取类/接口/函数/DDL 表与视图定义，并支持可选忽略注释（`ignoreComments`）与空白缩进（`ignoreWhitespace`），结合行级与行内 diff 输出代码符号目录与变更定位。

### 7. 平台统一编排与嵌入服务桥接
- **`backend/app/services/compare_platform/formats.py`**：扩展魔数与扩展名映射覆盖 6 大格式家族与子格式（JSON/XML/YAML/CSV/TSV、PNG/JPEG/BMP/TIFF/WebP、Markdown、11+ 代码语言），保留魔数优先与伪装拦截规则。
- **`backend/app/services/compare_platform/registry.py` & `service.py`**：将 `text_v1`、`structured_v1`、`image_v1`、`markdown_v1`、`code_v1` 全部注册为 `active` 状态；在 `service.py` 接入统一任务执行、持久化 `unified_result_json`、差异人工复核状态写回与 Fail-Closed 校验。
- **`backend/app/services/compare_platform/cli_runner.py` & `/server.ts`**：为当前 Node 嵌入 API 运行时提供隔离桥接——`server.ts` 使用 `multer` 将上传文件暂存于受限目录 `.data/tmp/`，通过 `execFile('python3', [CLI_RUNNER_PATH, requestJsonPath])`（参数数组调用，无 shell 拼接）真实运行全部 5 个 Python 原生引擎并写回任务存储，确保前后端在实时预览环境 100% 走真实引擎，无任何前端模拟结果。

---

## 三、前端新增查看器清单与统一工作台说明

所有新增前端组件严格遵循 `DESIGN.md` 的 **Cut-Glass 极简现代审阅风**（浅灰纸底 `#F5F6F8`、纯白卡片 `#FFFFFF`、细实线边框 `#E2E6ED`、零彩色渐变/零霓虹阴影、语义色仅用于差异增删改与风险标识、代码/数据使用等宽字体与 `tabular-nums`）。

### 1. 五套专业查看器 + 统一审阅侧栏
- **`src/components/viewers/UnifiedDiffInspector.tsx`**：统一右侧差异审阅栏，支持按关键词、风险等级、分类与复核状态筛选，支持点击联动主视图定位，以及「确认差异 / 标记忽略 / 待复核」单条复核操作。
- **`src/components/viewers/TextDiffViewer.tsx`**：支持「并排对照 / 统一行内」双视图切换、仅看差异折叠开关、行号对齐、行内增删字符高亮及编码/行尾符元信息条。
- **`src/components/viewers/StructuredDataViewer.tsx`**：支持 JSON/XML/YAML 路径树差异列表（路径筛选、类型变更徽标、旧/新值结构化对比）与 CSV/TSV 表格矩阵高亮视图，同时支持切换查看原始规范化源码差异。
- **`src/components/viewers/ImageDiffViewer.tsx`**：支持「并排对照 / 叠加高亮 / 滑动卷帘（Split Slider）/ 差异热力图」4 种审阅模式、缩放倍率调节、尺寸/色彩模式与差异像素占比 KPI 摘要，以及差异包围框坐标定位。
- **`src/components/viewers/MarkdownDiffViewer.tsx`**：支持「安全渲染对照 / 源码行级 diff / 结构大纲（标题与区块树）」3 视图切换，右侧大纲可直达变动章节，安全 HTML 经过后端白名单清洗后展示。
- **`src/components/viewers/CodeDiffViewer.tsx`**：支持语言与解析级别徽标（如 `Python Native AST` vs `轻量结构/Token`）、左侧符号变更树（函数/类/导入签名变更摘要）、右侧双栏/统一代码 diff 与行内字符高亮。

### 2. 统一多格式工作台与导航整合
- **`src/components/MultiFormatWorkbench.tsx`**：统一承载 TXT、结构化数据、图片、Markdown 与代码 5 个格式工作台及 `/compare/new` 通用新建入口：
  - 支持文件拖拽上传、自动格式检测（`POST /api/v1/compare/detect-format`）、PDF 文件自动识别并一键跳转至既有专业 `RealPdfDualViewer` 工作台（零降级）。
  - 内置纯离线快速示例对（涵盖全部非 PDF 格式，其中图片示例由客户端零依赖实时生成合法 PNG 二进制），便于无网环境下开箱体验。
  - 根据目标格式动态渲染可调参数面板（如 JSON 数值容差/CSV 主键/图片像素容差/代码忽略注释），并保留最近任务切换列表与结果 JSON 可折叠观测抽屉。
- **`src/utils/viewerRegistry.ts` & `src/utils/compareApi.ts`**：将全部 6 类查看器状态更新为 `active`，封装 `/api/v1/compare/*` 全套 API 调用（能力查询、格式探测、提交任务、轮询详情、历史列表、单条差异复核）。
- **`src/workbenchRoutes.ts`、`src/components/SidebarNav.tsx`、`src/App.tsx`**：左侧可折叠导航全面激活 6 大格式入口与「新建对比」，在切入各非 PDF 格式路由时直接加载 `MultiFormatWorkbench`，切入 PDF 路由时保持既有 `RealPdfDualViewer`、保险核验矩阵与产品说明书功能 100% 原样运行。

---

## 四、平台公共能力与安全防护清单

| 安全与治理维度 | 已落地控制措施 | 对应位置 |
|---|---|---|
| 默认拒绝 RBAC & 会话鉴权 | `/api/v1/compare/*` 全部纳入显式权限矩阵，未登录调用返回 `HTTP 401` | `backend/app/api/v1/compare.py`, `rbac_policy.py`, `server.ts` |
| 文件类型伪装与魔数校验 | 以文件头魔数/内容嗅探为准，拦截后缀伪装及损坏文件 | `backend/app/services/compare_platform/formats.py` |
| XXE 与 XML 实体炸弹防护 | 解析前显式阻断 `<!DOCTYPE` 与 `<!ENTITY`，返回 `INCOMPLETE` | `backend/app/services/compare_engines/xml_engine.py` |
| YAML 反序列化与 Billion Laughs 防护 | 禁用不安全标签，内置块级+流式别名展开节点上限（`MAX_YAML_NODES=60000`） | `backend/app/services/compare_engines/yaml_engine.py` |
| Markdown 渲染 XSS 防护 | 白名单标签与属性过滤，移除 `<script>`、`<iframe>`、`on*` 事件与 `javascript:` 协议 | `backend/app/services/compare_engines/markdown_engine.py` |
| 代码静态安全红线 | 仅使用 Python `ast.parse` 与静态词法规则，绝不执行用户源码 | `backend/app/services/compare_engines/code_engine.py` |
| 上传体积与临时文件隔离 | 流式大小校验、`server.ts` 限制上传临时目录在 `.data/tmp/` 并用后清理、无 shell 拼接调用 Python | `upload_guard.py`, `server.ts`, `cli_runner.py` |
| Fail-Closed 裁决不变量 | 解析异常、截断、安全拦截、未解码像素或未知覆盖率严禁返回 `PASS` | `base_native.py`, `protocol.py`, `structured_engine.py`, `image_engine.py` |

---

## 五、核心文档同步更新清单

本轮同步更新全部 8 份核心项目文档，确保代码与文档口径一致且无任何机器本地 `file:///` 绝对路径链接：

1. `PRODUCT.md`：更新产品定位、6 大格式当前已上线状态、功能边界与 Phase 4–5 验收边界。
2. `DESIGN.md`：补充 5 套新增专业查看器及统一多格式工作台的 Cut-Glass 布局、交互与状态规范。
3. `ARCHITECTURE.md`：新增第 9 节详细记录 Phase 2–3 五大原生引擎分层、静态安全策略、降级矩阵与 `cli_runner` 桥接机制。
4. `AGENTS.md`：增补多格式引擎安全与诚实降级不变量（XXE/YAML 炸弹/XSS/代码纯静态/Fail-Closed）。
5. `ROADMAP.md`：更新 Phase 2–3 达成状态并将宿主机全量测试、离线打包与内网实机验收清晰归口至 Phase 4–5。
6. `README.md`：同步顶部简介与「统一多格式对比平台与 PDF 核心引擎」章节。
7. `docs/DEPLOY_OFFLINE_LINUX.md`：补充 Phase 2–3 零新增必选 Linux wheel 依赖与可选 Pillow/OpenCV/PyYAML 自动增强说明。
8. `docs/development-log.md`：顶部新增 `2026-12-14` Phase 2–3 实施、缺陷修复与实测记录。

同时已核验：**未创建 `CLAUDE.md`**，保留 `.claude/launch.json`，单一编码规则文件仍为 `AGENTS.md`。

---

## 六、测试与基础验证结果

以下全部为**当前容器环境中实际执行并取得真实退出码与输出**的验证记录（未执行项在第九节单列）：

| 编号 | 验证项 | 执行命令 / 工具 | 实测结果 |
|---|---|---|---|
| T1 | 后端全部新增引擎、平台底座与 API 语法编译 | `python3 -m py_compile backend/app/services/compare_engines/*.py backend/app/services/compare_platform/*.py backend/app/api/v1/compare.py` | **PASS**（退出码 `0`） |
| T2 | 后端协议与 Phase 2–3 全引擎单元测试（覆盖 TXT 编码/行尾/截断、JSON 路径/容差/主键、XML XXE 拦截、YAML 正常解析与 Billion Laughs 拦截、CSV 主键对齐、PNG 像素 diff 与热力图生成、Markdown AST 与 XSS 清洗、Python AST 与多语言代码分析、`cli_runner` 端到端） | `python3 -m unittest backend/tests/test_compare_platform_protocol.py backend/tests/test_compare_engines_phase2_3.py -v` | **PASS**（**40/40 通过**，耗时 `0.434s`） |
| T3 | 前端单元测试与 Cut-Glass 设计治理测试（含 `unifiedCompare.test.ts` 与 `u1DesignGovernance.test.ts`） | `npm test` | **PASS**（**69/69 通过**，0 失败） |
| T4 | 前端 TypeScript 严格类型检查 | `lint_applet` (`tsc --noEmit`) | **PASS**（0 错误） |
| T5 | 前端生产构建（Vite bundle） | `compile_applet` (`npm run build`) | **PASS**（构建成功） |
| T6 | 实机开发服务器 HTTP 联调与默认拒绝 RBAC 校验 | `restart_dev_server` + `curl` 探针：`GET /`、`GET /api/v1/health`、`GET /api/v1/auth/bootstrap-status`、未登录 `GET /api/v1/compare/capabilities` | **PASS**（`200` / `200` / `200` / `401`；确认默认拒绝鉴权与嵌入 API 正常运行） |
| T7 | 受保护 PDF 引擎与 Frozen Ground Truth 完整性校验 | 42 个受保护文件联合 SHA-256 清单比对 | **PASS**（0 字节变动，详见第八节） |

**测试中实际捕获并已修复的缺陷**：
1. `structured_engine.py` `validate_options` 将列表形态的 `primaryKey`（如 `["id"]`）错误强转为 `"['id']"` 字符串 -> 已修复为统一规范化列表与逗号分隔字符串。
2. `yaml_engine.py` 纯 Python 回退路径未展开流式容器别名（`[*prev, *prev]`）导致 Billion Laughs 变体漏检 -> 已补齐流式别名展开与递归节点上限（`MAX_YAML_NODES = 60000`），实测确定性阻断并返回 `INCOMPLETE`。
3. `StructuredDataViewer.tsx` / `CodeDiffViewer.tsx` / `MarkdownDiffViewer.tsx` 中 `useMemo` 位于提前条件返回之后 -> 已统一提前至顶层以严格遵守 React Hooks 规则。

---

## 七、能力边界与降级说明

所有降级均会在结果元数据（`capabilities` / `warnings` / `uninspectedRegions`）中显式披露，绝不伪装高精度能力：

| 格式 / 引擎 | 完整能力路径（宿主/离线完整环境） | 零额外依赖标准库路径（纯 Python 3.11） | 诚实降级与 Fail-Closed 行为 |
|---|---|---|---|
| **YAML (`yaml_engine.py`)** | 已装 `PyYAML` 时优先调用 `yaml.safe_load` 支持完整 YAML 1.2 安全子集 | 内置纯 Python 安全子集解析器（支持映射、列表、标量、引号字符串、多行块、流式容器与受限别名） | 遇不安全标签、语法错误或超出 `MAX_YAML_NODES` 节点上限时，立即阻断并返回 `INCOMPLETE` |
| **图片 (`image_engine.py`)** | 已装 `Pillow` / `opencv-python-headless` 时支持 PNG/JPEG/BMP/TIFF/WebP 全像素解码、缩放对齐与连通区域分析 | 原生纯 Python 完整解码 PNG（全滤波器/色彩类型）与 24/32-bit BMP 像素并生成差异叠加图 | 若仅含标准库且上传 JPEG/TIFF/WebP，仅能完成魔数与尺寸解析，显式登记未像素检查区域；两侧字节不一致时返回 `REVIEW_REQUIRED` / `INCOMPLETE`，绝不误报 `PASS` |
| **代码 (`code_engine.py`)** | Python 使用标准库原生 `ast` 完整语法树；非 Python 语言使用确定性轻量结构化符号与词法解析器 | 与完整路径一致（零第三方编译依赖） | 在 `metadata.analysisLevel` 明确标注 `python_native_ast` 或 `lightweight_structural`；Python 语法错误时降级至行级 diff 并显式附加语法告警与非 `PASS` 提示 |
| **超大文件 / 截断保护** | 默认受配置上限约束（文本行数/文件字节/图片像素总数上限） | 同左 | 任何触发截断或超限的场景均设置 `truncated=True` 与 `uninspectedRegions`，强制 Fail-Closed（禁止返回 `PASS`） |

---

## 八、对现有 PDF 引擎、保险验证与核心规则的保护核验

本轮开发严格遵守 0 字节触碰红线，未修改以下 3 组受保护路径中的任何文件：
- `backend/app/services/pdf_compare/*`（全部 PDF 核心引擎模块）
- `backend/app/services/execution_governance.py`（执行治理与子进程隔离模块）
- `backend/tests/ground_truth/baseline/*`（冻结基准测试集）

**联合完整性核验实测指纹（实施前后精确一致）**：
```text
PROTECTED_COUNT=42
MANIFEST_SHA256=35076a272d4befa2cfd288a7bff97aa9aa84f02f8fda9a37d9bab626bc7b9ed2
```

同时确认：
- 前端 `RealPdfDualViewer`、保险核心字段核验矩阵（`coreChecks`）、产品说明书过滤规则、`ComparisonJsonPanel` / `AiObservabilityPanel` 默认折叠行为及批量邮件原件附件策略均保持 100% 原样无改动。
- `/api/v1/pdf-compare/*` 全部既有路由与返回结构保持完全向后兼容。

---

## 九、已知未验证事项与 Phase 4–5 待审计清单

基于工程诚实原则，以下事项因当前容器缺少 `.git` 仓库、完整 Python `backend/.venv` 第三方依赖、真实数据库实例、Chromium 浏览器与目标离线 Linux 服务器，**维持 `BLOCKED` 状态，统一移交 Phase 4–5 开展系统级独立审计与发布验收**：

1. **Gate 0（Git 血缘与基线核验 — `BLOCKED`）**：需在真实开发仓库 `D:\Print-Platform` 核验当前分支、提交记录、`candidate/engine-v3.1-recovery-win` / `1bce595` 血缘及既往 `engine_version.py` 15B 差异溯源。
2. **Gate 1（宿主机完整后端 `pytest` 与持久化验证 — `BLOCKED`）**：需在包含 `fastapi`、`sqlalchemy`、`alembic`、`pytest`、`Pillow`、`opencv-python-headless`、`PyYAML`、`pymupdf` 的 `backend/.venv` 中运行全量 `pytest`（含 `test_compare_platform_api.py`、RBAC 路由测试、PDF Ground Truth 评测与 Pillow/OpenCV/PyYAML 完整路径实测）及 Alembic `upgrade head` / `downgrade -1` 实库验证。
3. **Gate 2（真实浏览器 E2E 与高负载性能基准 — `BLOCKED`）**：需在真实浏览器中对 6 大格式查看器开展端到端交互测试（含大文件、超大图像、多语言代码与移动端抽屉布局），并针对各格式建立精度数据集与内存/耗时基准测试。
4. **Gate 3（离线打包、内网实机与 4C/8G/30s 性能门禁 — `BLOCKED`）**：需重新执行 `scripts/build_civs_offline_packages.py` 生成离线全量/增量包，在无网 Linux x86_64 目标机执行 `offline-install.sh` / `offline-verify.sh`，并完成授权真实保单 PDF 的 4 核 8 GiB 30 秒连续三轮验收。

---

## 十、Git 提交记录与代码状态说明

- **容器环境事实**：当前工作区为无 `.git` 元数据的构建沙箱，因此在容器内无法生成真实 Git commit hash 或推送分支。
- **代码同步状态**：全部 Phase 2–3 后端引擎、平台桥接、前端 5 套专业查看器、统一工作台、测试文件及 8 份核心项目文档均已落盘并通过本报告第六节所列全部容器内验证。
- **宿主机落地建议**：将本轮变更同步至真实 Git 仓库 `D:\Print-Platform` 后，建议按逻辑模块拆分检查 `git status` / `git diff`，先确认上述 42 个受保护文件 `git diff` 为空，再生成正式阶段提交并进入 Phase 4–5。

---

## 十一、Phase 4–5 建议入口

建议按以下顺序启动 Phase 4–5 系统审计、强化与发布验收：

1. **宿主机环境全量回归（入口优先级 P0）**：在 `D:\Print-Platform` 激活 `backend/.venv`，依次执行 `pytest` 全量测试（重点核验 `test_compare_platform_api.py`、`test_track_s1_rbac_and_sessions.py` 与 `test_baseline_evaluation.py`）以及 `alembic upgrade head`。
2. **多格式专项精度与安全压测（入口优先级 P1）**：补充大规模 CSV/JSON/XML/YAML、高分辨率 JPEG/TIFF/WebP（Pillow/OpenCV 路径）、复杂 GFM Markdown 与 11 种语言真实代码样本的精度/延迟/RSS 基准，对 `image_engine.py`（大图下采样策略与 OCR 联动）、`code_engine.py`（可选 tree-sitter 离线 wheel 评估）进行针对性强化。
3. **离线打包与内网实机封板（入口优先级 P1）**：构建最新离线压缩包并在无网 Linux 目标机完成 V1/V2/V3 与 4C/8G/30s 真实保单验收，逐项关闭 Gate 0–3 门禁后再解除生产发布限制。

# Track B3 Implementation Report — 前端双模工作台、V-10/V-13 修复与通用归档闭环

**Branch**: `codex/engine-v2.0-b3` (parent: `codex/engine-v2.0-b2` @ `fd2d91c`)  
**Engine / Platform Baseline**: `engine-v2.0-b2` backend + B3 Dual-Mode Frontend Workbench

## 1. 核心改造清单

1. **契约与通用辅助层 (`src/types/pdfCompare.ts`, `src/types/contract.ts`, `src/utils/pdfCompareHelpers.ts`)**
   - `PdfCompareDiffType` 补全 `'pdf_object'`（`PDF 对象差异`）；`PdfCompareCoverage` 增加可选通道 `objects` / `integrity`。
   - `PdfCompareTask` 补充 `documentType`、`policyInfo`、`documentIdentity`、`coreChecks`、`llmAssist`、`summary.coverageCompleteness`、`summary.logicalTables`、`summary.globalReflow`。
   - `VerificationRecord` 增加可选 `documentType`、`documentKey`，兼容已有 `policyNo` 电子保单记录。
   - 抽取可测试纯函数模块 `src/utils/pdfCompareHelpers.ts`：`resolveHeatmapPair`、`shouldIncludeLocalComparisonDiffs`、`isInformationalDiff`、`formatDiffTypeLabel`、`hasReflowOrMultiPageMatches`、`resolveArchiveIdentityPayload`。

2. **对比工作台与历史缺陷修复 (`src/components/RealPdfDualViewer.tsx`)**
   - **修复 V-13（双源差异混杂）**：当 `enginePhase === 'succeeded' && Boolean(engineTask)` 时，`shouldIncludeLocalComparisonDiffs` 返回 `false`，停止将前端启发式 `allPageComparisons` 差异合并进 `changeCards`，确保界面只呈现权威后端引擎差异与规则。
   - **修复 V-10（热力图 `[0]` 越界回退）**：`resolveHeatmapPair` 严格匹配当前页码对（`oldPage === currentPage && newPage === shownRightPage` 或 `oldPage === currentPage`），移除 `visualPages[0]` 兜底；无当前页热力图配对时展示诚实空态提示卡片，指引切回「双栏页对照」或「跨页重排流」。
   - **双模视图与跨页重排流**：`GlassRadioGroup` 扩展至三态（`双栏页对照` / `跨页重排流` / `视觉热力图`），在 `reflow` 视图中呈现页间关联拓扑芯片（点击直接跳转对应基准/新版页码）与跨页逻辑表核验摘要。
   - **覆盖度诚实化、提示项区分与只读 LLM 抽屉**：工作台顶栏展示各通道真实覆盖状态胶囊（正文/表格/矢量/图像/视觉/OCR/二维码/PDF对象），对 `low + informational` 差异追加 `提示项` 标识；新增可折叠只读「AI 辅助分析（只读建议，不改裁定）」抽屉，展示状态、摘要、`LLM_SUGGESTION` 引用条及 `deterministic_authoritative` 冲突提醒。

3. **文档类型切换、单任务 AI 开关与无保单号通用归档 (`src/components/ThreeWayUploadPanel.tsx`, `src/App.tsx`, `src/components/VerificationRecordsPanel.tsx`)**
   - 「双版数据源」面板头栏新增 `GlassRadioGroup` 文档类型选择器（`自动识别 / 电子保单 / 产品说明书 / 通用文档`）与「AI 辅助」单次 `.wb-switch` 开关（初始及保存设置后自动与 `llmAssist.enabled` 同步）。
   - `App.tsx` 上传比对请求向 `/api/v1/pdf-compare/tasks` 附加 `documentType` 与 `llmEnabled` 表单字段，并响应二者切换自动重跑。
   - `handleCreateVerificationRecord` 通过 `resolveArchiveIdentityPayload` 统一解析 `documentType`、`documentKey` 与可选 `policyNo`，解除非电子保单缺少 `policyNo` 无法归档的前端限制；`VerificationRecordsPanel.tsx` 列表行与详情弹窗主标识统一展示 `documentKey || policyNo` 与文档类型胶囊。

4. **Batch LLM 全局设置与规范同步 (`src/components/WorkbenchSettingsPanel.tsx`, `DESIGN.md`)**
   - 设置页新增「Batch LLM 辅助分析」独立 `.glass-panel` 分区，支持全局默认开关、超时时间、最大差异数与兜底开关配置，随 `/api/v1/workbench-settings` 读写并参与脏状态提示与底栏保存。
   - 按 `AGENTS.md` 规范在同一次变更内更新 `DESIGN.md`（新增 `2026-12-03` Track B3 条目，全面复用已有 Cut-Glass 面板、`.wb-glass-well`、`.wb-badge` 与 `.wb-switch` Token）。

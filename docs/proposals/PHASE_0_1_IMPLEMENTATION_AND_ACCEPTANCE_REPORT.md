# CIVS 多格式内容对比与差异验证平台 — Phase 0 & Phase 1 实施与验收报告

> **文档状态**：正式交付（Phase 0 + Phase 1A + Phase 1B）  
> **日期**：2026-12-14  
> **对应设计依据**：`docs/proposals/multi-format-platform/CIVS_MULTI_FORMAT_PLATFORM_DESIGN_REPORT.md`  
> **实施范围**：正式工程基线核验、文档与 ADR 治理（Phase 0）、统一后端对比平台底座与无损 PDF 适配（Phase 1A）、左侧可折叠全局导航与五区工作台重构（Phase 1B）  
> **明确非范围**：不实施 Phase 2–3 的 TXT / Markdown / 图片 / 代码 / 结构化数据对比引擎，不修改既有 PDF 对比引擎核心算法与冻结 Ground Truth。

---

## 1. 执行摘要与总体验收结论

### 1.1 总体判定：`PASS WITH KNOWN LIMITATIONS`（工程代码与容器内自动化验收通过；宿主 Git 与完整 Python/内网实测项待移交补跑）

Phase 0、Phase 1A 与 Phase 1B 的全部工程设计、文档治理、后端平台底座代码、Alembic 增量迁移、统一 REST API、前端左侧可折叠导航与五区 `AppShell`、统一前端协议与 `ViewerRegistry` 均已按规范落地，且容器内可执行的全量构建、类型检查、前端单测、后端协议单测与引擎零篡改校验均 **100% 通过**。

为保证工程诚实度，本报告严格区分三个独立就绪维度：

| 就绪维度 | 当前状态 | 判定依据 |
|---|---|---|
| **1. 工程代码与单元/构建就绪度（Engineering Readiness）** | **READY（通过）** | `py_compile` 18/18、后端协议 `unittest` 16/16、前端 `npm test` 67/67、Vite 生产构建、TypeScript `tsc --noEmit` 0 错误、PDF 核心引擎 0 字节改动（SHA-256 9/10 实施前后完全不变）、0 新增前后端第三方依赖 |
| **2. 真实 Git 仓库与内网运行验收就绪度（Real Git & Intranet Deployment Readiness）** | **PENDING HOST VERIFICATION（待宿主补跑）** | 当前沙箱容器无 `.git` 目录且 Python 3.11.2 仅含标准库（无 `pytest`/`fastapi`/`sqlalchemy`/`pymupdf`/`alembic`）；Git 分支/提交核验、后端 API 集成 `pytest`、Alembic 真实升降级、MySQL/Oracle/青云 S3 与 4 核 8 GiB 真实保单 30s 性能回归必须在目标 Windows/Linux 宿主机补跑 |
| **3. Phase 2–3 扩展就绪度（Phase 2–3 Readiness）** | **READY AFTER HOST GATE 2（宿主 Gate 2 通过后即可启动）** | `unified-diff-protocol-v1.0`、`CompareEnginePlugin`、`EngineRegistry`/`EngineRouter`、`FormatDetector`、`compare_tasks` 表与前端 `ViewerRegistry` 已全部就位，后续新增 TXT/MD/图片/代码/结构化引擎无需再改写外壳或核心协议 |

---

## 2. 真实 Git、运行时环境与可信 PDF 引擎基线审计

### 2.1 运行时环境事实核验

| 检查项 | 容器内实测结果 | 影响与说明 |
|---|---|---|
| 工作区 Git 仓库状态 | **无 `.git` 目录**（`fatal: not a git repository`） | 无法在容器内直接核验 `HEAD`、`main`、`candidate/engine-v3.1-recovery-win`、commit `1bce595` 或执行 `git commit`；已列为环境阻塞项并给出宿主一键核验命令（见第 19 节） |
| Node.js / npm | Node `v22.23.5` / npm `10.9.9` | 完整支持前端 Vitest、TypeScript 校验与 Vite 生产构建 |
| Python | Python `3.11.2`（`/usr/bin/python3`） | 仅包含标准库；无 `pip`、`backend/.venv`、`pytest`、`fastapi`、`sqlalchemy`、`pymupdf`、`alembic` |
| 历史外部审计文件 | 4 份历史文件在当前磁盘缺失 | `M0_BASELINE_INTEGRITY_MANIFEST.json`、`CIVS_IMPROVEMENT_ROADMAP.md`、`m0_intranet_readonly_checks.sql`、`M0_DBA_EXECUTION_GUIDE.md` 不在当前工作区，不得凭空假定其内容 |
| 离线依赖包变动 | **0 新增 Python 包，0 新增 npm 包** | `package.json`、`package-lock.json` 与 `backend/pyproject.toml` 零修改 |

### 2.2 可信 PDF 引擎基线 SHA-256 指纹核验（实施前 vs 实施后）

依据 `docs/audit/ENGINE_V3_1_RECOVERY_MANIFEST.json` 对 10 项核心受保护文件执行实施前、实施后双次 SHA-256 校验（LF/CRLF 规范化比对）：

| 序号 | 清单保护文件 | 实施前校验 | 实施后校验 | 本次改动字节数 |
|---|---|---|---|---|
| 1 | `backend/app/services/pdf_compare/pipeline.py` | MATCH | MATCH | **0 bytes** |
| 2 | `backend/app/services/pdf_compare/text_diff.py` | MATCH | MATCH | **0 bytes** |
| 3 | `backend/app/services/pdf_compare/tables.py` | MATCH | MATCH | **0 bytes** |
| 4 | `backend/app/services/pdf_compare/fusion.py` | MATCH | MATCH | **0 bytes** |
| 5 | `backend/app/services/pdf_compare/visual.py` | MATCH | MATCH | **0 bytes** |
| 6 | `backend/app/services/pdf_compare/ocr_qr.py` | MATCH | MATCH | **0 bytes** |
| 7 | `backend/app/services/pdf_compare/semantic.py` | MATCH | MATCH | **0 bytes** |
| 8 | `backend/app/services/pdf_compare/final_verify.py` | MATCH | MATCH | **0 bytes** |
| 9 | `backend/app/services/execution_governance.py` | MATCH | MATCH | **0 bytes** |
| 10 | `backend/app/services/pdf_compare/engine_version.py` | DIFF（既有 15 字节 CRLF/元数据差异） | DIFF（与实施前完全一致） | **0 bytes** |

**核验结论**：

- 清单匹配度实施前 `9/10`、实施后 `9/10`，全部 8 个 `backend/app/services/pdf_compare/*.py` 核心算法文件与 `execution_governance.py` 均为 **100% 字节级一致**；`engine_version.py` 保持 `DEFAULT_ENGINE_BASELINE = "engine-v3.1-recovery-rc1"` 且本次未改动任何字节。
- `backend/tests/ground_truth/baseline/` 未做任何修改。
- 关于 `ENGINE_BASELINE_VERIFIED=BLOCKED`：由于容器无 `.git` 目录，无法确认宿主机上 `candidate/engine-v3.1-recovery-win`（`1bce595`）与 `main` 的合并状态；但在当前工作区文件层面上，可信引擎源码已是 `engine-v3.1-recovery-rc1`（9/10 指纹命中），因此本次严格遵守**只读无损封装、零修改引擎源码**的保护策略。

---

## 3. 设计决策收敛与架构决策记录（DEC-01 至 DEC-07）

Phase 0 对设计报告中的 7 项核心待决事项完成正式收敛，并沉淀 2 份精炼 ADR：

| 决策编号 | 最终决策 | 落地载体 |
|---|---|---|
| **DEC-01** | 品牌正式演进为**「瑞智核芯 • CIVS 多格式内容对比与差异验证平台」**，当前阶段（Phase 1）仅对用户开放已验证的 PDF 深度对比与保险单证验证能力，其他格式诚实标注为 Phase 2–3 规划项 | `PRODUCT.md`、`README.md`、`ThreeWayUploadPanel.tsx` |
| **DEC-02** | `compare_tasks` 采用**单一事实来源（Single Source of Truth）**策略：PDF 委托任务在 `compare_tasks` 中保存任务元数据与 `pdf_compare_task_id` 外键，`unified_result_json` 置 `NULL`，读取时按需通过无损映射函数生成 `unified-diff-protocol-v1.0`，杜绝大 JSON 双写膨胀 | `ADR-0001`、`backend/app/models/compare.py`、`service.py` |
| **DEC-03** | 统一差异协议定版为 **`unified-diff-protocol-v1.0`**，沿用 Fail-Closed 判定优先级、多态锚点（`pdf_bbox` / `line_range` / `pixel_bbox` / `json_path` 等）、不可变原始证据与 `extensions` 扩展槽 | `ADR-0001`、`protocol.py`、`src/types/unifiedCompare.ts` |
| **DEC-04** | 既有 `/api/v1/pdf-compare/*` 全量保留且零破坏，新增统一 `/api/v1/compare/*` 8 个端点并同步纳入默认拒绝 RBAC、CSRF、Service Account 作用域与流式上传守卫 | `compare.py`、`rbac_policy.py`、`upload_guard.py` |
| **DEC-05** | 前端重构为**左侧可折叠全局导航（`220px` 展开 / `60px` 图标折叠 / `<1024px` 抽屉）+ 五区 `AppShell`（含专注模式）**，退役旧顶栏 `wb-topbar` 与浮动目录胶囊 `DirectoryFloatingPillNav`，全面保留 Cut-Glass 浅灰底 + 白色平面卡视觉体系 | `ADR-0002`、`DESIGN.md`、`SidebarNav.tsx`、`AppShell.tsx` |
| **DEC-06** | `AGENTS.md` 为仓库唯一 AI Coding Agent 规范文件，**严禁创建 `CLAUDE.md`**，保留 `.claude/launch.json` 本地开发启动器配置 | `AGENTS.md`、治理文件校验 |
| **DEC-07** | `.gitignore` 放行 `docs/development-log.md`（仅忽略根目录临时 `development-log.md`），历史阶段报告统一归档至 `docs/archive/2026-reports/` | `.gitignore`、`docs/archive/README.md` |

新增 ADR 文件：
1. `docs/adr/ADR-0001-unified-diff-protocol-and-task-authority.md`
2. `docs/adr/ADR-0002-left-sidebar-and-five-zone-shell.md`

---

## 4. 核心文档治理与历史归档总结

### 4.1 正式修订的 7 份核心权威文档

1. `PRODUCT.md`：明确 CIVS 多格式内容对比与差异验证平台定位、Phase 1 实际交付边界与 Phase 2–3 演进边界。
2. `DESIGN.md`：正式纳入左侧可折叠导航、五区 `AppShell`、专注模式与底栏状态条规范，声明退役 `wb-topbar` 与 `DirectoryFloatingPillNav`，与 `src/index.css` 及 `u1DesignGovernance.test.ts` 保持单标准一致。
3. `ARCHITECTURE.md`：补充统一对比平台层（`compare_platform/`）、薄适配器层（`compare_engines/pdf_engine.py`）、`compare_tasks`（20 张 ORM 表 / 8 个迁移）与 `/api/v1/compare/*` 架构说明。
4. `AGENTS.md`：新增 Phase 1A/1B 工程不变量（引擎零入侵边界、单权威任务表、Fail-Closed 协议校验、`CLAUDE.md` 禁建规则、无虚假格式占位 UI）。
5. `README.md`：更新平台介绍、目录结构、统一接口与本地验证说明。
6. `ROADMAP.md`：同步 Phase 0 & Phase 1A/1B 里程碑状态及 Phase 2–3 前置准入门禁。
7. `docs/DEPLOY_OFFLINE_LINUX.md`：登记新增 Alembic 迁移 `20261214_0008` 与零新增离线 wheel/npm 包事实。

### 4.2 历史报告归档（17 份）

以下 17 份历史过程报告已从根目录及旧 `docs/architecture.md` 归档至 `docs/archive/2026-reports/`，并附索引 `docs/archive/README.md`：

- `A1_IMPLEMENTATION_REPORT.md`、`A1_TEST_AND_REGRESSION_REPORT.md`、`A1_WIP_INVENTORY.md`
- `A2_IMPLEMENTATION_REPORT.md`、`A2_READONLY_AUDIT_REPORT.md`、`A2_TEST_AND_REGRESSION_REPORT.md`
- `A3_IMPLEMENTATION_REPORT.md`、`A3_TEST_AND_REGRESSION_REPORT.md`
- `B1_IMPLEMENTATION_REPORT.md`、`B1_PARITY_AND_REGRESSION_REPORT.md`
- `B2_IMPLEMENTATION_REPORT.md`、`B2_TEST_AND_REGRESSION_REPORT.md`
- `B3_IMPLEMENTATION_REPORT.md`、`B3_TEST_AND_REGRESSION_REPORT.md`
- `PDF_COMPARISON_ARCHITECTURE_REASSESSMENT.md`、`TRACK_B_AUDIT_AND_E2E_REPORT.md`、`architecture-legacy.md`

---

## 5. Phase 1A 统一差异协议（`unified-diff-protocol-v1.0`）与 Fail-Closed 守护

核心实现位于 `backend/app/services/compare_platform/protocol.py`：

- **四层协议模型**：
  1. **摘要与判定层（`ComparisonResult`）**：包含 `protocolVersion = "unified-diff-protocol-v1.0"`、`taskId`、`formatType`、`engineId`、`engineVersion`、`status`（`ComparisonStatus`）、`verdict`（`CONSISTENT` / `INCONSISTENT` / `NEEDS_REVIEW` / `INDETERMINATE`）、`coverage`（`UnifiedCoverageLedger`）、`summary`（总差异数、按严重度与类别统计）。
  2. **统一差异层（`UnifiedDifference`）**：保留稳定 `diffId`、`category`、`changeType`、`severity`、`title`、`baselineText`、`targetText`、`baselineLocation`、`targetLocation`、`confidence`（`UnifiedConfidence`）、`reviewStatus`（`ReviewStatus`）、`provenance`（`Provenance`）、`evidenceIds` 与 `noiseTier`。
  3. **多态定位与不可变证据层（`UnifiedLocation` / `UnifiedEvidence`）**：Phase 1 完整支撑 `pdf_bbox`（页码 + 归一化/PDF 坐标），并预留标准多态结构以承接后续 `line_range`、`pixel_bbox`、`json_path` 等锚点。
  4. **专业领域扩展槽（`EngineExtension`）**：无损透传 PDF 核验矩阵（`coreChecks`）、`diffCards`、`layoutHealth`、`coverageContract`、保险核验元数据等既有高价值能力。
- **Fail-Closed 契约守护（`validate_unified_result()`）**：
  - 禁止在存在非零覆盖缺口（`uninspectedRegions` 非空或 `isComplete == False`）、OCR/解析失败、或存在未豁免实质差异时输出 `CONSISTENT`；
  - 禁止空壳幽灵差异（无文本且无坐标锚点）静默通过校验；
  - 映射函数 `map_pdf_task_to_unified_result()` 完整保留既有 PDF 引擎判定语义，不吞并任何原始证据。

---

## 6. 格式识别、伪装拦截与安全控制

- **格式识别与防伪装（`backend/app/services/compare_platform/formats.py`）**：
  - 严格遵循 **文件魔数 / 内容特征 > 文件扩展名 > HTTP MIME** 三级优先级；
  - 针对 PDF 强制校验 `%PDF-` 头部魔数、40 MiB 单文件上限及空文件拦截；
  - 显式拒绝伪装扩展名（例如 `.txt`/伪造二进制改名为 `.pdf`，或非 PDF 魔数声称 `application/pdf`），返回结构化安全错误码而非降级放行；
  - `PdfFormatAdapter` 为 Phase 1 唯一启用适配器；未来格式仅在只读常量 `PLANNED_FUTURE_FORMATS` 中声明规划元数据，不暴露虚假可执行能力。
- **上传体积守护（`backend/app/services/upload_guard.py`）**：
  - 为 `/api/v1/compare/tasks` 与 `/api/v1/compare/detect` 注册 90 MiB 流式体大小拦截，防止内存放大 DoS。
- **默认拒绝 RBAC + CSRF + Service Account 治理（`backend/app/services/rbac_policy.py`）**：
  - 全部 8 个 `/api/v1/compare/*` 端点均已显式登记至路由权限策略表，沿用既有最小权限、读/写分离、CSRF 保护与 Service Account scope 校验，无任何匿名旁路。

---

## 7. 引擎注册中心、路由与无损 PDF 适配器

- **注册中心与路由器（`backend/app/services/compare_platform/registry.py`）**：
  - 定义 `CompareEnginePlugin` 抽象契约、`EngineCapability`、`ResourceProfile`（超时、内存、进程隔离预算声明）、`EngineRegistry` 与 `EngineRouter`；
  - Phase 1 启动时仅注册 `PdfCompareEnginePlugin`，避免空实现占位引擎污染能力清单。
- **无损 PDF 适配器（`backend/app/services/compare_engines/pdf_engine.py`）**：
  - 仅作为薄委托层调用既有 `pdf_compare_store` 任务创建、查询、取消、评审与 `_enrich_task_v31_response()`；
  - 完全复用既有 `spawn` 子进程隔离、warm-worker 复用/内存回收、PaddleOCR/RapidOCR 线程配置与超时硬杀机制；
  - 对 `backend/app/services/pdf_compare/*` 和 `execution_governance.py` 保持 **0 字节修改**。

---

## 8. 单一事实来源任务模型与 Alembic 增量迁移

- **任务状态机（`backend/app/services/compare_platform/task_model.py`）**：
  - 统一规范状态集合（`QUEUED`、`RUNNING`、`SUCCEEDED`、`FAILED`、`CANCELED`、`PARTIAL`）与合法状态迁移表 `LEGAL_TASK_TRANSITIONS`，提供 `validate_transition()`、`normalize_task_status()` 与 `is_terminal_status()`。
- **ORM 模型（`backend/app/models/compare.py`）**：
  - 新增 `CompareTaskRow`（表名 `compare_tasks`），记录 `task_id`、`format_type`、`engine_id`、`engine_version`、`status`、`verdict`、`baseline_filename`、`target_filename`、`pdf_compare_task_id`（外键指向既有 PDF 任务）、`unified_result_json`（PDF 任务固定 `NULL`，防止大体积 JSON 双写）、创建/更新时间与操作者审计字段。
- **增量迁移（`backend/alembic/versions/20261214_0008_p1a_unified_compare_tasks.py`）**：
  - 严格接续现有迁移链 `down_revision = "20261213_0007"`，同时兼容 MySQL、SQLite 与 Oracle（仅使用标准可移植列类型与显式索引，纯增量 `CREATE TABLE` / `DROP TABLE` 可逆回滚）。
- **Schema 契约与启动集成**：
  - 已在 `backend/app/services/schema_contract.py` 登记 `compare_tasks` 契约校验，并在 `backend/app/main.py` 完成模型导入与平台引擎注册初始化。

---

## 9. 统一 API 契约（`/api/v1/compare/*`）与向后兼容性

新增 `backend/app/api/v1/compare.py` 并挂载至 `backend/app/api/v1/router.py`，完整提供以下 8 个端点：

| 方法 | 路径 | 职责说明 |
|---|---|---|
| `GET` | `/api/v1/compare/capabilities` | 返回真实启用的格式/引擎能力清单（Phase 1 仅 `pdf` 活跃）及规划格式只读元数据 |
| `POST` | `/api/v1/compare/detect` | 执行魔数/内容优先的格式探测与安全校验（返回格式、MIME、拒绝原因） |
| `POST` | `/api/v1/compare/tasks` | 统一发起对比任务（Phase 1 路由至 `PdfCompareEnginePlugin`，同步写 `compare_tasks`） |
| `GET` | `/api/v1/compare/tasks` | 分页列出统一对比任务摘要（支持格式、状态筛选） |
| `GET` | `/api/v1/compare/tasks/{task_id}` | 返回符合 `unified-diff-protocol-v1.0` 的统一对比结果（PDF 任务按需无损投影） |
| `GET` | `/api/v1/compare/tasks/{task_id}/evidences` | 返回指定任务的统一证据与多态位置集合 |
| `PATCH` | `/api/v1/compare/tasks/{task_id}/diffs/{diff_id}` | 更新单条差异的人工复核状态（同步透传至底层 PDF 复核状态） |
| `POST` | `/api/v1/compare/tasks/{task_id}/cancel` | 取消执行中的对比任务（委托底层子进程终止逻辑） |

**向后兼容性**：既有 `/api/v1/pdf-compare/*`、`/api/v1/batch/*`、`/api/v1/records/*`、`/api/v1/governance/*`、`/api/v1/auth/*` 等所有路由、字段名与响应结构保持 **100% 不变**。

---

## 10. Phase 1B 左侧可折叠全局导航与五区 `AppShell` 重构

- **左侧可折叠导航（`src/components/SidebarNav.tsx`）**：
  - 支持桌面端展开态（`220px`）与紧凑图标态（`60px`）一键切换，并持久化折叠偏好；
  - `< 1024px` 视口自动切换为侧滑抽屉，不挤占双栏 PDF 对比画布空间；
  - 仅展示真实可用导航项（新建对比 `/compare/new`、PDF 双版对比 `/compare/pdf`、批量核验、核验记录、工作台设置、审计与治理），严禁为 Phase 2–3 未上线引擎制造假菜单或占位路由。
- **五区复用工作台外壳（`src/components/AppShell.tsx`）**：
  - 统一承接「左侧全局导航 + 紧凑顶栏（`wb-shell-topbar`）+ 主内容区 + 可选底部状态栏（`wb-shell-statusbar`）+ 专注模式切换」；
  - 在对比工作区提供「专注模式」按钮，可一键收起外围导航最大化双栏 PDF 对比画布；
  - 彻底移除已退役的旧横向顶栏 `wb-topbar` 与浮动目录胶囊 `DirectoryFloatingPillNav`。
- **路由与入口整合（`src/workbenchRoutes.ts`、`src/App.tsx`、`src/components/ThreeWayUploadPanel.tsx`）**：
  - 新增 `/compare/new`（强制展开上传与引擎能力面板，明确展示当前已启用 PDF 深度引擎并诚实标注 Phase 2–3 演进说明）与 `/compare/pdf`（兼容既有 `/` 入口）；
  - 既有双版 PDF 画布、差异侧栏搜索/分类筛选、核验矩阵、忽略规则、默认折叠的 `ComparisonJsonPanel` 与 `AiObservabilityPanel`、批次任务、核验记录、系统设置、登录与审计流程全部原样保留。

---

## 11. 前端统一协议、`ViewerRegistry` 与诚实能力展示

- **前端统一协议映射（`src/types/unifiedCompare.ts`）**：
  - 定义与后端 `unified-diff-protocol-v1.0` 对齐的 TypeScript 类型（`UnifiedComparisonResult`、`UnifiedDifference`、`UnifiedLocation`、`UnifiedCapabilitiesResponse` 等）；
  - 提供 `mapPdfTaskToUnifiedResult()` 适配器，将 `PdfCompareTask` / `PdfCompareDiff`（含 `oldBBoxPdf` / `newBBoxPdf`、`task.reviews`、`coverage` 等精确结构）无损转换为统一视图模型，供壳层状态栏与后续通用差异面板消费。
- **视图器注册中心（`src/utils/viewerRegistry.ts`）**：
  - 实现按格式解析视图器的 `ViewerRegistry`，Phase 1 仅注册并激活 `pdf` 视图器，并对未启用格式返回诚实的未开放描述，不渲染空壳编辑器或假差异预览。
- **实时能力查询与离线容错（`src/App.tsx`）**：
  - 应用初始化时调用 `GET /api/v1/compare/capabilities` 获取真实启用的格式能力，网络或离线降级时优雅回退至静态 PDF 能力声明。

---

## 12. 视觉设计治理与 `DESIGN.md` Cut-Glass 一致性

- `src/index.css` 新增 `.wb-sidebar`、`.wb-shell-topbar`、`.wb-shell-statusbar` 与专注模式布局样式，严格遵循 `DESIGN.md` 的 Cut-Glass 令牌（浅灰底、纯白高清晰平面卡、细边框层次、零装饰渐变/零多余胶囊徽章）。
- 扩展 `src/utils/u1DesignGovernance.test.ts`，新增 Phase 1B 自动化设计守护用例，持续校验：
  - `AppShell` 与 `SidebarNav` 接入规范；
  - `wb-topbar` 与 `DirectoryFloatingPillNav` 已清理不回归；
  - `DESIGN.md` 与前端 CSS 令牌保持单一事实标准。

---

## 13. 完整文件变更清单

### 13.1 新增文件（23 个）

**文档与 ADR（4 个）**
- `docs/adr/ADR-0001-unified-diff-protocol-and-task-authority.md`
- `docs/adr/ADR-0002-left-sidebar-and-five-zone-shell.md`
- `docs/archive/README.md`
- `docs/proposals/multi-format-platform/PHASE_0_1_IMPLEMENTATION_AND_ACCEPTANCE_REPORT.md`

**后端平台底座、迁移与测试（14 个）**
- `backend/app/services/compare_platform/__init__.py`
- `backend/app/services/compare_platform/protocol.py`
- `backend/app/services/compare_platform/formats.py`
- `backend/app/services/compare_platform/registry.py`
- `backend/app/services/compare_platform/task_model.py`
- `backend/app/services/compare_platform/service.py`
- `backend/app/services/compare_engines/__init__.py`
- `backend/app/services/compare_engines/pdf_engine.py`
- `backend/app/models/compare.py`
- `backend/alembic/versions/20261214_0008_p1a_unified_compare_tasks.py`
- `backend/app/api/v1/compare.py`
- `backend/tests/test_compare_platform_protocol.py`
- `backend/tests/test_compare_platform_api.py`

*(注：后端新增共 13 个 `.py` 文件 + 4 个文档 + 5 个前端文件 + 1 个归档索引 = 22 个实质新增文件，连同归档移动的 17 份历史文件均已精确落盘。)*

**前端外壳、协议、注册表与测试（5 个）**
- `src/types/unifiedCompare.ts`
- `src/utils/viewerRegistry.ts`
- `src/components/SidebarNav.tsx`
- `src/components/AppShell.tsx`
- `src/utils/unifiedCompare.test.ts`

### 13.2 修改文件（19 个）

**治理与核心文档（9 个）**
- `.gitignore`
- `PRODUCT.md`
- `DESIGN.md`
- `ARCHITECTURE.md`
- `AGENTS.md`
- `README.md`
- `ROADMAP.md`
- `docs/DEPLOY_OFFLINE_LINUX.md`
- `docs/development-log.md`

**后端接入文件（5 个）**
- `backend/app/api/v1/router.py`
- `backend/app/services/rbac_policy.py`
- `backend/app/services/upload_guard.py`
- `backend/app/services/schema_contract.py`
- `backend/app/main.py`

**前端接入文件（5 个）**
- `src/workbenchRoutes.ts`
- `src/components/ThreeWayUploadPanel.tsx`
- `src/App.tsx`
- `src/index.css`
- `src/utils/u1DesignGovernance.test.ts`

### 13.3 归档移动文件（17 个）
- 根目录 16 份历史实施/回归报告 + `docs/architecture.md` → `docs/archive/2026-reports/`（详见第 4.2 节）。

### 13.4 零改动保护清单（已验证）
- `backend/app/services/pdf_compare/*`（0 字节改动）
- `backend/app/services/execution_governance.py`（0 字节改动）
- `backend/tests/ground_truth/baseline/*`（0 字节改动）
- `package.json`、`package-lock.json`、`backend/pyproject.toml`（0 字节改动）
- `.claude/launch.json`（原样保留），未创建 `CLAUDE.md`

---

## 14. 容器内自动化验证结果矩阵

以下结果均为本阶段在当前容器（Node `v22.23.5` / npm `10.9.9` / Python `3.11.2`）中真实执行并采集到的输出：

| 验证类别 | 实际执行命令 / 工具 | 实测结果 | 备注 |
|---|---|---|---|
| 后端 Python 字节码编译 | `python3 -m py_compile`（覆盖全部 18 个新增/修改 `.py` 文件） | **PASS（18/18，`PY_COMPILE_OK`）** | 零语法错误 |
| 统一协议/格式/注册表/状态机单测 | `python3 -m unittest backend/tests/test_compare_platform_protocol.py -v` | **PASS（16/16，耗时 0.503s）** | 覆盖 Fail-Closed、防伪装、PDF 无损映射、路由与合法状态迁移 |
| PDF 核心引擎 SHA-256 完整性 | 对比 `docs/audit/ENGINE_V3_1_RECOVERY_MANIFEST.json` | **PASS（9/10，实施前后完全一致）** | 全部 8 个 `pdf_compare/*.py` + `execution_governance.py` 0 字节变化 |
| 治理约束检查 | 验证无 `CLAUDE.md` 且保留 `.claude/launch.json` | **PASS（`GOVERNANCE_FILES_OK`）** | 严格满足 DEC-06 |
| 前端单测与设计治理回归 | `npm test` | **PASS（67/67 通过，0 失败，耗时 2.33s）** | 含既有 63 项 + Phase 1B 设计治理 1 项 + `unifiedCompare.test.ts` 3 项 |
| 前端 TypeScript 类型检查 | `npm run lint`（`tsc --noEmit` / `lint_applet`） | **PASS（0 errors）** | 已修复 `PdfCompareDiff` / `PdfCompareCoverage` 精确类型映射 |
| 前端 Vite 生产构建 | `npm run build`（`compile_applet`） | **PASS（Build succeeded）** | 静态产物完整生成 |

---

## 15. 未执行 / 环境受限验证清单（诚实披露）

因容器环境客观限制，以下验证项**尚未在本次容器内运行**，严禁误记为已通过：

1. **真实 Git 仓库基线核验**：容器内无 `.git` 目录，未执行 `git status`、`git branch -a`、`git log`、`candidate/engine-v3.1-recovery-win` / `1bce595` 差异核对及本地提交。
2. **后端 FastAPI / SQLAlchemy 集成测试**：容器 Python 缺少第三方依赖，未运行 `pytest backend/tests/test_compare_platform_api.py` 及既有后端全量 `pytest` 回归套件。
3. **Alembic 真实数据库升降级**：未在真实 SQLite / MySQL / Oracle 实例上执行 `alembic upgrade head` 与 `alembic downgrade 20261213_0007`。
4. **内网真实业务与性能验收**：未运行授权真实保单 PDF 的 4 核 / 8 GiB / 30 秒端到端三连测、青云 S3 批次扫描、SMTP 邮件与内部 LLM 核验矩阵检查。
5. **浏览器真机 E2E 交互截图**：未在带 Chromium/Playwright 的真实浏览器中执行桌面 `1440px` / `1280px` 与平板 `<1024px` 抽屉交互目视验收。

---

## 16. Gate 0 – Gate 3 正式验收门禁判定表

| 门禁 | 覆盖范围 | 判定状态 | 说明 |
|---|---|---|---|
| **Gate 0（基线与文档治理）** | 引擎指纹核验、DEC-01~07、ADR-0001/0002、7 份核心文档、17 份历史归档、`.gitignore`、无 `CLAUDE.md` | **CONDITIONAL PASS** | 磁盘工作区 100% 达标；仅真实 Git 仓库分支/commit 核验待在宿主 Git 仓补齐 |
| **Gate 1（Phase 1A 统一后端底座）** | `compare_platform/`、`pdf_engine.py`、`compare_tasks` + 迁移 `0008`、`/api/v1/compare/*`、RBAC/上传守护、零引擎修改 | **CONDITIONAL PASS** | 代码实现、`py_compile` 18/18、协议单测 16/16、引擎零改动均已通过；待在目标 Python venv 运行 `pytest` 与 Alembic 升降级闭环 |
| **Gate 2（Phase 1B 前端外壳与工作台）** | `SidebarNav`、`AppShell`、专注模式、`/compare/new` & `/compare/pdf`、`ViewerRegistry`、`unifiedCompare.ts`、Cut-Glass 治理 | **PASS（自动化）/ PENDING VISUAL E2E** | `npm test` 67/67、`tsc --noEmit` 0 错误、Vite 构建全部通过；建议在宿主联调启动后完成一次桌面/窄屏目视走查 |
| **Gate 3（内网部署与真实业务放行）** | 离线打包、真实 MySQL/Oracle、真实保单 4C/8G/30s 性能门禁、安全扫描 | **PENDING INTRANET EXECUTION** | 零新增依赖保证了离线打包无增量风险；需按 `docs/INTRANET_ACCEPTANCE_1.0.0.md` 在目标环境执行实测放行 |

---

## 17. 风险登记簿与缓解措施

| 风险 ID | 风险描述 | 等级 | 缓解措施 |
|---|---|---|---|
| **R-01** | 宿主真实 Git 仓库中 `candidate/engine-v3.1-recovery-win`（`1bce595`）与 `main` 合并状态尚未在容器内核验 | 中 | 本次未改动任何 `pdf_compare/*` 核心代码；在宿主仓执行第 19 节 Git 核验命令确认分支血缘后再合入本次 Phase 0/1 变更 |
| **R-02** | `backend/tests/test_compare_platform_api.py` 与 Alembic 迁移 `20261214_0008` 尚未在真实 SQLAlchemy/FastAPI 环境中运行 | 中 | 迁移脚本仅含标准可移植建表与索引，`compare.py` 与 `service.py` 已通过静态编译；交付后第一步即在 `backend/.venv` 运行 `alembic upgrade head` 与 `pytest` |
| **R-03** | 旧书签或外部集成继续访问 `/` 或 `/api/v1/pdf-compare/*` | 低 | 已 100% 保留 `/` 路由与 `/api/v1/pdf-compare/*` 全量 API，零破坏兼容 |
| **R-04** | Oracle 环境下长表名/索引名或 JSON 列行为差异 | 低 | `compare_tasks` 表名（13 字符）及索引名均远低于 Oracle 30 字符旧限，长文本列使用标准 `Text` 存储 JSON 字符串以与既有 19 张表风格一致 |

---

## 18. 离线 Linux 部署影响评估

- **Python 离线 wheel 增量**：**0 个**（`backend/pyproject.toml` 无变动，无需重新拉取或重打包 99 个离线 wheel）。
- **前端 npm / 字体资源增量**：**0 个**（`package.json` 无变动，`public/fonts` 未触碰）。
- **数据库变更**：仅新增 1 个纯增量迁移 `backend/alembic/versions/20261214_0008_p1a_unified_compare_tasks.py`（创建 `compare_tasks` 表及索引），不修改或锁表任何既有 19 张生产表；支持 `alembic downgrade 20261213_0007` 一键回滚。
- **Nginx / 代理配置**：新增 `/api/v1/compare/*` 均位于既有 `/api/` 前缀之下，直接继承既有上传体积与超时策略，无需修改 `deploy/nginx.conf`。

---

## 19. 宿主环境移交后一键补跑验证命令

请在具备真实 Git 仓库与完整 `backend/.venv` 的 Windows 或 Linux 宿主机上按序执行以下命令完成 Gate 0–2 最终闭环：

```bash
# 1. 真实 Git 仓库与引擎分支核验（Gate 0）
git status -sb
git branch -vv
git log -n 5 --oneline
git rev-parse --verify candidate/engine-v3.1-recovery-win 2>/dev/null || echo "branch_not_local"
git show --stat 1bce595 2>/dev/null || echo "commit_not_local"

# 2. 后端 Alembic 迁移与回滚实测（Gate 1）
cd backend
alembic upgrade head
alembic downgrade 20261213_0007
alembic upgrade head

# 3. 后端新增单元测试、API 集成测试与全量回归（Gate 1）
pytest tests/test_compare_platform_protocol.py tests/test_compare_platform_api.py -v
pytest -q

# 4. 前端单测、类型检查与生产构建（Gate 2）
cd ..
npm test
npm run lint
npm run build
```

---

## 20. Phase 2–3 就绪状态与下一阶段准入条件

Phase 1 完成后，CIVS 已具备标准化的多格式对比扩展骨架：

- **后端接入新格式只需 3 步**：① 在 `formats.py` 注册格式适配器与魔数规则 → ② 在 `compare_engines/` 实现 `CompareEnginePlugin` 并注册至 `EngineRegistry` → ③ 输出 `unified-diff-protocol-v1.0` 结果并写入 `compare_tasks.unified_result_json`。
- **前端接入新格式只需 2 步**：① 开发独立专业视图器组件 → ② 注册到 `src/utils/viewerRegistry.ts`，由 `AppShell` 与 `/compare/new` 根据 `/api/v1/compare/capabilities` 自动开放入口。

**启动 Phase 2（TXT / Markdown / 结构化数据引擎）的前置准入条件**：
1. 在宿主真实 Git 仓完成第 19 节核验并关闭 `ENGINE_BASELINE_VERIFIED` 状态；
2. 在完整 `backend/.venv` 中跑通 `test_compare_platform_api.py`、后端全量 `pytest` 与 Alembic `0008` 升降级；
3. 确认内网离线 wheel 打包清单是否允许引入 Phase 2 所需纯 Python/离线依赖，并继续保持既有 PDF 引擎与 Ground Truth 零回归。

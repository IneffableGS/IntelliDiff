# CIVS 多格式内容对比平台——Phase 0–1 独立事实审计、缺陷收敛与阶段验收报告

> **报告类型**：独立事实审计、全链路契约核验、缺陷修复与正式阶段验收报告
> **审计基准日期**：2026-12-14
> **被审计对象**：Phase 0（基线核验 / ADR / 文档治理）、Phase 1A（统一后端底座与无损 PDF 适配）、Phase 1B（左侧折叠导航与五区工作台）
> **前置对照报告（保留原文不覆盖）**：`docs/proposals/multi-format-platform/PHASE_0_1_IMPLEMENTATION_AND_ACCEPTANCE_REPORT.md`
> **审计原则**：不采信既有报告的 PASS / READY / 零回归 / 无损适配结论；所有结论均以本轮独立读取的实际源码、SHA-256 指纹、跨语言契约复测与命令执行输出为唯一依据；凡受环境限制未实际执行的验证项，一律诚实标为 `BLOCKED` 或 `NOT EXECUTED`，严禁以静态检查代替完整运行验收。

---

## 一、审计执行摘要与三层总体结论

本轮独立审计完整审查了 Phase 0–1 的后端统一平台底座、数据库迁移与 Schema 契约、RBAC/CSRF/上传防护、前端 AppShell/SidebarNav/真实调用链、离线打包脚本与部署手册、可信 PDF 引擎指纹以及核心权威文档。审计共发现并**在本轮直接修复了 3 项 P0 阻断缺陷、4 项 P1 高优缺陷、3 项 P2 文档/打包一致性缺陷**，并指出上一阶段报告中的 **5 处关键失实/偏差描述**。

### 三层总体结论（严格区分代码就绪度、推进准入与生产发布）

| 评估维度 | 本轮裁定 | 核心依据 |
|---|---|---|
| **1. 工程代码就绪度（Code Readiness）** | **PASS（缺陷已收敛）** | 3 项 P0 与 4 项 P1 代码缺陷已全部修复并通过本容器全部可执行检查：`py_compile` 15/15 PASS、Python `unittest` 19/19 PASS（含真实 Engine v3.1 样本、8 类格式多态锚点、MySQL DDL 与 ORM 校验）、Node/TS `npm test` 69/69 PASS、Python vs TS 跨语言协议输出 100% 等价、`tsc --noEmit` 0 错误、Vite 生产构建 PASS；受保护 PDF 引擎 33 个模块与 8 个 Frozen Ground Truth 文件 0 字节改动。 |
| **2. 进入 Phase 2 前置准入（Next-Phase Entry）** | **CONDITIONAL / BLOCKED（待真实宿主补齐 Gate 0 & Gate 1）** | 当前运行环境为缺少 `.git` 与 Python 三方运行时的 AI Studio Linux 沙箱（非 `D:\Print-Platform`）。**必须**先在 `D:\Print-Platform` 真实仓库完成：① Git 血缘与 `engine_version.py` 14 字节差异溯源（Gate 0）；② 真实 `backend/.venv` 全量 `pytest`（含 `test_track_s1_rbac_and_sessions.py` 101 路由矩阵、`test_compare_platform_api.py` 与 `test_schema_migrate_safety.py`）与 SQLite/MySQL Alembic `upgrade/downgrade` 实测（Gate 1）；③ 真实浏览器交互冒烟（Gate 2）。完成上述三项并全部 PASS 后，方可正式启动 Phase 2。 |
| **3. 内网生产发布就绪度（Production Release）** | **BLOCKED（Gate 3 未执行）** | 本沙箱缺少 `offline_wheels/`、`backend/vendor/` 与 `public/fonts/`，且无真实内网 MySQL / Oracle / 青云 S3 / Linux x86_64 目标机与 4C/8G/30s 真实保单性能实测记录；按 `AGENTS.md` 与 `INTRANET_ACCEPTANCE_1.0.0.md` 规定，不得宣称生产发布就绪。 |

### 分门禁核验总表（Gate 0 – Gate 3）

| 门禁 | 目标 | 本轮独立裁定 | 说明 |
|---|---|---|---|
| **Gate 0** | 真实 Git 基线与可信 PDF 引擎核验 | **BLOCKED（环境受限 + `engine_version.py` 14B 差异待 Git 溯源）** | 本容器无 `.git`；`ENGINE_V3_1_RECOVERY_MANIFEST.json` 中 9/10 文件 `CRLF_MATCH`，`backend/app/services/engine_version.py` 存在 14 字节真实内容差异（`5018B` CRLF vs `5033B` manifest），必须回 `D:\Print-Platform` 用 `git diff 1bce595` 核验。 |
| **Gate 1** | 后端底座、协议、迁移与 RBAC 集成 | **PASS WITH KNOWN LIMITATIONS（纯逻辑 PASS；宿主 FastAPI/SQLAlchemy/Alembic `BLOCKED`）** | 已修复 P0-01（RBAC 测试断言 93→101）、P0-02（复核状态 400 崩溃与 `rejected` 丢失）、P0-03（真实 Engine v3.1 `dict bbox` 与 `coverageCompleteness` 丢失及 `unknown` 漏放 `PASS`）及 P1-01/03；纯 Python 19/19 通过，待宿主 `pytest` 与 Alembic 实库闭环。 |
| **Gate 2** | 前端工作台、双协议一致性与 UI 治理 | **PASS WITH KNOWN LIMITATIONS（单测/类型/构建 PASS；真实浏览器 E2E `BLOCKED`）** | 已修复 P1-04（`capabilitiesStatus` 诚实状态、移除硬编码“已就绪”、抽屉 `256px→248px`、`unifiedCompare.ts` 与后端 100% 同步并接入状态栏展示）；69/69 单测 + `tsc` + Vite 构建通过，待 Chromium/Playwright 实机验证。 |
| **Gate 3** | 离线打包、内网联调与 4C/8G/30s 性能 | **BLOCKED（需离线打包机与目标内网服务器）** | 已修复 P1-02（`build_civs_offline_packages.py` 移除失效 `docs/architecture.md` 并补全 `20261214_0008` 迁移清单）与 P2-01（`92→99` wheel 口径与破坏性回滚警示）；实包构建与内网验收待目标环境执行。 |

---

## 二、真实工程环境与 Git 基线核验

### 2.1 运行环境实测事实

| 核验项 | 实测结果 | 与目标宿主 `D:\Print-Platform` 差异 |
|---|---|---|
| 当前工作目录 | `/app/applet`（Linux 容器沙箱） | 非 Windows `D:\Print-Platform` 真实开发仓库 |
| Git 仓库状态 | `git rev-parse --is-inside-work-tree` 失败（不存在 `.git` 目录） | 无法核验分支、HEAD、`git merge-base`、`candidate/engine-v3.1-recovery-win` 或 Commit `1bce595` 祖先关系 |
| Node.js / npm | Node `v22.23.5` / npm `10.9.9`（完整 `node_modules` 可用） | 可直接运行 `npm test`、`tsc --noEmit`、`vite build`、`npx tsx` |
| Python 运行时 | `/usr/bin/python3` (`Python 3.11.2`，仅标准库；无 `backend/.venv`） | 缺失 `fastapi`、`sqlalchemy`、`alembic`、`pymupdf`、`pytest`、`paddleocr`、`rapidocr` |
| 浏览器/E2E 运行时 | 无 `chromium` / `playwright` | 无法执行真实浏览器渲染、点击、键盘 `[` 交互及移动端视口截图 |
| 离线资产目录 | 无 `offline_wheels/`、`backend/vendor/`、`public/fonts/` | 符合 `ai-studio-import` 资产排除规则，但无法在容器内生成离线压缩包 |

### 2.2 对上一阶段报告环境声明的复核

上一阶段报告声明了容器缺少 `.git` 与三方 Python 包，但仍将大量未实测项标为“无损适配 / 零回归 / 就绪”，并在 Gate 0 文件清单中写错了 10 个核心文件名（详见第三节）。本轮明确将 `ENGINE_BASELINE_VERIFIED` 与 Git 收敛状态维持为 **`BLOCKED`**，直至在 `D:\Print-Platform` 执行第十九节所列 Git 核验命令并归档真实输出。

---

## 三、可信 PDF 引擎专项核验（独立 SHA-256 实测）

### 3.1 `ENGINE_V3_1_RECOVERY_MANIFEST.json` 逐文件独立复核

> **重要纠偏**：上一阶段报告 `PHASE_0_1_IMPLEMENTATION_AND_ACCEPTANCE_REPORT.md` 第 2.2 节错误列举了 `pipeline.py`、`text_diff.py`、`tables.py`、`fusion.py`、`visual.py`、`ocr_qr.py`、`semantic.py`、`final_verify.py` 与不存在的 `pdf_compare/engine_version.py`。以下为本轮直接读取 `docs/audit/ENGINE_V3_1_RECOVERY_MANIFEST.json` 并逐文件计算 SHA-256 后的**真实清单**：

| # | Manifest 真实路径 | 磁盘字节 (LF) | 换算 CRLF 字节 | Manifest 记录字节 | 独立核验状态 |
|---|---|---:|---:|---:|---|
| 1 | `backend/app/services/pdf_compare/session.py` | 14,129 | 14,486 | 14,486 | `CRLF_MATCH`（内容 0 字节差异） |
| 2 | `backend/app/services/pdf_compare/extract.py` | 68,483 | 70,252 | 70,252 | `CRLF_MATCH`（内容 0 字节差异） |
| 3 | `backend/app/services/pdf_compare/engine.py` | 96,142 | 98,209 | 98,209 | `CRLF_MATCH`（内容 0 字节差异） |
| 4 | `backend/app/services/pdf_compare/coverage_contract.py` | 11,435 | 11,703 | 11,703 | `CRLF_MATCH`（内容 0 字节差异） |
| 5 | `backend/app/services/pdf_compare/difference_events.py` | 36,410 | 37,256 | 37,256 | `CRLF_MATCH`（内容 0 字节差异） |
| 6 | `backend/app/services/pdf_compare/formula_ir.py` | 10,500 | 10,756 | 10,756 | `CRLF_MATCH`（内容 0 字节差异） |
| 7 | `backend/app/services/pdf_compare/routing.py` | 9,933 | 10,166 | 10,166 | `CRLF_MATCH`（内容 0 字节差异） |
| 8 | `backend/app/services/pdf_compare/semantic_roi_visual.py` | 22,571 | 23,130 | 23,130 | `CRLF_MATCH`（内容 0 字节差异） |
| 9 | `backend/app/services/execution_governance.py` | 105,133 | 107,439 | 107,439 | `CRLF_MATCH`（内容 0 字节差异） |
| 10 | `backend/app/services/engine_version.py` | 4,891 | 5,018 | 5,033 | **`CONTENT_DIFF`（超出 CRLF 外实差 15 字节）** |

### 3.2 `engine_version.py` 差异与受保护资产完整性证据

- `backend/app/services/engine_version.py`：
  - 磁盘 LF SHA-256：`372e95a089610c6462b708918fb3cc354a3cb3a3beb4f2886dffeec23fb65dcb`（4,891 B，128 行）
  - 换算 CRLF SHA-256：`42509ec936ca5649a0c4c4ccbd5d23ec971806f853bfa4a62f295e8094f49084`（5,018 B）
  - Manifest 预期 SHA-256：`2bd554fac853c3b9c86eca9c098f9d884aba42c746407a88d65ae6a8a2478cf3`（5,033 B）
  - 结论：在没有 `.git` 历史的情况下，无法确认这 15 字节是元数据常量变更还是逻辑差异；须在 `D:\Print-Platform` 执行 `git diff 1bce595 -- backend/app/services/engine_version.py` 确认后关闭 Gate 0。
- **本轮全量只读保护验证**：
  - `backend/app/services/pdf_compare/` 全部 33 个 `.py` 文件聚合 LF SHA-256：`6144486b5b4eb3626cef498ce1b540ee2e092724097a84a0f6185c0da4612567`（本轮 0 修改）。
  - `backend/tests/ground_truth/baseline/` 全部 8 个冻结基准文件聚合 SHA-256：`c879161f91e35e155abeed44cfa0cd01ad50157f86218944c504385f181a782e`（本轮 0 修改）。
  - `CLAUDE.md` 存在性：`False`；`.claude/launch.json` 存在性：`True`。

---

## 四、后端统一平台底座与 PDF 引擎适配审计

### 4.1 审计发现的真实 P0 / P1 后端缺陷（上一阶段报告完全漏检）

| 编号 | 级别 | 位置 | 真实缺陷与根因 | 修复结果 |
|---|---|---|---|---|
| **P0-01** | **P0** | `backend/tests/test_track_s1_rbac_and_sessions.py:71` | 测试硬编码 `assert len(discovered) == 93`，但新增 8 个 `/api/v1/compare/*` 路由后 FastAPI 实际挂载路由数为 `101`（`79 + 2 E0 + 5 S1 + 7 L1 + 8 P1A`），导致真实宿主运行 `pytest` 必挂！ | 已更新断言为 `101` 并同步 `rbac_policy.py` 文档注释与 `API_ROUTE_PERMISSION_MATRIX.md`。 |
| **P0-02** | **P0** | `backend/app/services/compare_engines/pdf_engine.py`、`protocol.py`、`service.py` | 统一复核接口 `PATCH /api/v1/compare/tasks/{id}/diffs/{diffId}` 将统一状态（`pending` / `false_positive` / `exempted` / `ignored`）原样透传给 `pdf_compare_store.set_review()`，但后者仅允许 `{"unreviewed", "confirmed", "rejected"}`，导致调用即返回 HTTP 400 崩溃；同时读回 `"rejected"` 时未映射到 `"false_positive"`，静默丢失为 `"pending"`。 | 在 `protocol.py` 新增 `map_unified_review_status_to_pdf()` 与 `_normalize_review_status()`（`rejected -> false_positive`、`unreviewed -> pending`），并在 `pdf_engine.py` 与 `service.py` 完成双向映射、严格参数校验及 `overlay_reviews_on_unified_result()` 无损投影（不修改不可变 `evidences`）。 |
| **P0-03** | **P0** | `backend/app/services/compare_platform/protocol.py` | 真实 Engine v3.1（`pdf_compare/engine.py`）输出的 `oldBBoxPdf`/`newBBoxPdf` 为 `{x0, y0, x1, y1}` 字典，差异键名为 `diffType`/`risk`/`method`/`fieldLabel`/`evidence.reason`，`summary.coverageCompleteness` 为 `coverage-contract-v3.1` 结构化字典（含 `passEligible`、`blockingUninspectedCount`、`unknownScopeCount`）。原 `protocol.py` 仅按 `[x0,y0,x1,y1]` 列表和虚构字段名解析，导致**真实引擎下所有 PDF 坐标被静默丢弃、`coverageCompleteness` 被 `str()`  stringify 成异常字符串永远退化为 `"unknown"`**；且 `validate_unified_result()` 允许 `completeness == "unknown"` 时放行 `PASS`，直接违反 Fail-Closed！原单测之所以通过，是因为其构造了脱离真实引擎的合成测试数据。 | 重写 `_normalize_bbox()` / `_normalize_char_bboxes()` 兼容 dict 与 list；重写 `_extract_coverage_ledger()` 准确解析 `coverage-contract-v3.1` 字典与顶层 `uninspectedRegions`；按真实 Engine v3.1 字段映射差异；在映射与校验两端双重收紧 Fail-Closed（仅当 `status=='succeeded'`、`errorMessage==''`、`isComplete is True`、`completeness=='complete'` 且 `uninspectedRegions==[]` 才允许 `PASS`）。 |
| **P1-03** | **P1** | `backend/app/services/compare_platform/service.py` | ① `list_tasks()` 在循环内逐条查询 `PdfCompareTaskRow` 存在 N+1 查询，且先切片后过滤 `format_family`，并将未归一化的中文 verdict（`"存在异常"`）混入统一列表；② `create_task()` 写 `CompareTaskRow` 失败时未做 `rollback()` 与底层 PDF 子任务异步取消补偿；③ `cancel_task()` 与元数据同步缺少状态机终态守卫；④ 原生任务在非终态无 `unified_result_json` 时无法输出合规信封。 | 改为 `WHERE id IN (...)` 批量查询并下推 `format_family` SQL 过滤 + 统一 verdict 归一化；新增 `create_task` 事务回滚与孤儿任务补偿；接入 `validate_transition()` 终态守卫；补齐非终态信封合成与原生任务复核投影。 |

### 4.2 `compareMode` 诚实性边界审计

审查发现：`PdfCompareEnginePlugin.execute_compare()` 透传 `documentType` 与 `llmEnabled` 给现有 `pdf_compare_store.create_task()`，而当前 `pdf_compare_store.create_task()` 尚未接收单任务级 `compareMode` 参数（底层视觉模式由环境变量/进程配置控制）。本轮已在 `pdf_engine.py` 的 `extraCapabilities.compareModeNote` 明确记录该现状，严禁伪装成“单任务级 compareMode 已生效”。

---

## 五、统一协议 `unified-diff-protocol-v1.0` 与多格式扩展契约审计

### 5.1 协议核心不变量核验

1. **Fail-Closed 完备性**：验证了 `status != 'succeeded'`、`errorMessage != ''`、`passEligible=False`、`blockingUninspectedCount > 0`、`unknownScopeCount > 0`、`uninspectedRegions` 非空、`completeness == 'unknown'` 等全部边界场景均强制阻断 `PASS`，降级为 `INCOMPLETE` 或 `REVIEW_REQUIRED`。
2. **证据不可变与溯源完整性**：每条 `UnifiedDifference` 具备稳定 `diffId`、`Provenance`（`engineId`/`engineVersion`/`detector`/`channel`/`evidenceIds`）、诚实 `UnifiedConfidence`（缺失时 `score=None` + `calibrationStatus="unavailable"`，绝不编造分数）以及不可变 `evidences[]`。复核操作仅更新 `reviewStatus` / `reviewNote` 投影层，不改写原始证据。
3. **无损扩展槽**：`extensions.pdf.payload` 完整保留 Engine v3.1 的 `coreChecks`、`diffCards`、`differenceEvents`、`rawEvidences`、`evidenceRelations`、`pageMatches`、`visualPages`、`layoutHealth`、`aiObservability`、`stageTimingsMs` 等全部特化字段。

### 5.2 八类格式多态锚点契约验证（Phase 2–3 就绪证明）

本轮将 `UnifiedLocation` 在 Python（`protocol.py`）与 TypeScript（`src/types/unifiedCompare.ts`）同步扩展，并在两端单元测试中通过全部 8 类规划格式的序列化/校验契约测试：

| 格式 | `formatFamily` | `locationType` | 关键定位字段 | 阶段归属 |
|---|---|---|---|---|
| PDF | `pdf` | `pdf_bbox` / `pdf_page` | `page`, `targetPage`, `bbox`, `targetBbox`, `charBboxes` | Phase 1（已激活） |
| 纯文本 TXT | `text` | `line_range` | `lineStart`, `lineEnd`, `columnStart`, `columnEnd`, `charStart`, `charEnd` | Phase 2 |
| Markdown | `markdown` | `markdown_node` | `path` (标题/节点路径), `nodeType`, `lineStart`, `lineEnd` | Phase 2 |
| JSON | `structured_data` | `json_path` | `path` (JSONPath `$.a.b[0].c`) | Phase 2 |
| XML | `structured_data` | `xml_xpath` | `path` (XPath), `namespaceUri` | Phase 2 |
| CSV | `structured_data` | `csv_cell` | `rowIndex`, `columnName`, `recordKey` | Phase 2 |
| 图像 | `image` | `pixel_rect` | `bbox` (`[x0,y0,x1,y1]`), `regionLabel` | Phase 3 |
| 源代码 | `code` | `code_ast_node` | `nodeType`, `symbolName`, `path`, `lineStart/End`, `columnStart/End` | Phase 3 |

---

## 六、数据库模型、Alembic 迁移与 Schema 契约审计

1. **单一权威表（ADR-0001）**：`compare_tasks`（`backend/app/models/compare.py`）对 PDF 任务仅保存索引指针（`source_table="pdf_compare_tasks"`, `source_task_id="PC-..."`），并强制 `unified_result_json IS NULL`，避免与 `pdf_compare_tasks` 双写漂移。
2. **Alembic 迁移链完整性**：`backend/alembic/versions/20261214_0008_p1a_unified_compare_tasks.py` 正确声明 `revision = "20261214_0008"`、`down_revision = "20261213_0007"`；`upgrade()` 创建 `compare_tasks` 及 4 个索引，并包含检查表是否已存在的幂等逻辑。
3. **修复 P1-01（`docs/mysql-schema.sql` 缺失建表 DDL）**：上一阶段遗漏了全新 MySQL 安装脚本 `docs/mysql-schema.sql` 中的 `compare_tasks` 表。本轮已补齐完整 `CREATE TABLE IF NOT EXISTS compare_tasks (...)`（含全部 25 列、4 个索引与严格匹配的 `JSON NOT NULL` / `JSON NULL` 约束），并新增自动化测试 `test_mysql_schema_sql_includes_compare_tasks_matching_orm_and_contract` 通过 AST 实时比对 `models/compare.py` + `schema_contract.py` 与 `docs/mysql-schema.sql`。
4. **回滚诚实性界定**：`alembic downgrade 20261213_0007` 会执行 `DROP TABLE compare_tasks`，属于**破坏性操作**（会删除统一任务元数据与未来非 PDF 原生任务），**不是**无损一键回滚；已在 `docs/DEPLOY_OFFLINE_LINUX.md` 明确标注 DBA 备份与审批要求，同时重申 **Oracle 业务源严格只读，绝不执行 CIVS Alembic 迁移**。
5. **未执行项**：因容器无 `sqlalchemy`/`alembic`/MySQL 实例，实库 `alembic upgrade head`、`downgrade -1`、`re-upgrade` 及 `test_schema_migrate_safety.py` 需在宿主执行（见第十九节）。

---

## 七、安全、鉴权、CSRF 与上传防护审计

1. **默认拒绝 RBAC 覆盖率**：`backend/app/services/rbac_policy.py` 当前登记精确 `101` 条去重路由策略（`3` 公开白名单 + `98` 默认拒绝受保护路由），全部 8 个 `/api/v1/compare/*` 端点均已受控：
   - 读类 `GET /capabilities`、`/tasks`、`/tasks/{id}`：`viewer / reviewer / admin` + `report:read` SA；
   - 证据分页 `GET /tasks/{id}/evidences`：`reviewer / admin` + `report:read` SA；
   - 写类 `POST /detect`、`/tasks`、`/cancel`、`PATCH /diffs/{diff_id}`：`reviewer / admin` + `compare:run` SA，Cookie 会话路径全部强制 `requires_csrf=True`。
2. **文件上传与防伪装校验**：
   - `upload_guard.py` 已对 `/api/v1/compare/tasks` 与 `/api/v1/compare/detect` 施加 90 MB 流式总请求体上限；
   - `formats.py` 强制 40 MB 单 PDF 上限、空文件拦截、文件头魔数优先校验（拒绝伪装 `.pdf` 的 PNG/文本与伪装 `.txt` 的 PDF），并诚实拒绝 Phase 2–3 未激活格式；
   - 经代码审查确认：无硬编码密钥、无不安全 HTML 注入、SQL 查询全部采用 ORM 参数化绑定。

---

## 八、前端架构、真实调用链、双协议一致性与 UI/UX 审计

### 8.1 前端真实调用链审计（诚实界定 Phase 1B 边界）

独立审查 `src/App.tsx` 与全部前端组件后确认：
- **已接入新统一 API**：登录态下 `src/App.tsx` 启动时调用 `GET /api/v1/compare/capabilities` 获取平台能力描述符，并驱动侧边栏与状态栏的引擎状态显示。
- **仍沿用既有兼容 API（Phase 1B 保护策略）**：交互式双版 PDF 创建、轮询、取消、复核与单页核对目前仍走既有 `/api/v1/pdf-compare/*` 链路，由 `adaptPdfTaskToUnifiedResult()` 在前端做**仅用于展示的统一协议投影**（驱动 `AppShell` 底栏状态条的统一裁定显示）；后端 `protocol.py` 仍是 `/api/v1/compare/*` 的唯一权威协议生产方。此双轨现状属于 Phase 1B 渐进演进的有意设计，应在 Phase 2 引入非 PDF 引擎时统一切换主任务创建链至 `/api/v1/compare/tasks`。

### 8.2 本轮发现并修复的前端缺陷（P1-04）

1. **移除虚假“已就绪”文案，落地诚实能力状态机**：原 `App.tsx:227-242` 静默吞掉 `401/403`/网络错误，同时 `SidebarNav.tsx:231` 硬编码 `"PDF 引擎 v3.1 已就绪"`。本轮在 `App.tsx` 引入 `capabilitiesStatus`（`'loading' | 'live' | 'fallback_offline' | 'denied'`），区分 `401/403` 权限受限与后端不可达降级，通过 `AppShell` -> `SidebarNav` 动态展示真实状态，并在 `u1DesignGovernance.test.ts` 新增防回归断言。
2. **移动端抽屉宽度与 `DESIGN.md` 对齐**：`SidebarNav.tsx:270` 原为 `w-[256px]`，与 `DESIGN.md:168`（`248px`）不一致；已修正为 `w-[248px]` 并加入治理测试守护。
3. **纠正上一阶段报告桌面侧栏尺寸误写**：核实 `DESIGN.md`、`PRODUCT.md`、`src/index.css`（`--sidebar-w-expanded: 240px; --sidebar-w-collapsed: 64px;`）与 `AppShell.tsx` 注释均为 **`240px / 64px`**；上一阶段报告与开发日志中误写为 `220px / 60px`，本轮已在开发日志纠偏。
4. **修复 `src/types/unifiedCompare.ts` 与后端协议漂移并验证 100% 跨语言等价**：补齐真实 Engine v3.1 `coverageCompleteness` 字典解析、dict/array `bbox` 归一化、`rejected -> false_positive`、`exempted` 保留、严格 Fail-Closed（`unknown` 禁止 `PASS`）及全部 8 类格式 `UnifiedLocation` 字段。本轮实测 Python `map_pdf_task_to_unified_result()` 与 TS `adaptPdfTaskToUnifiedResult()` 对同一份真实 Engine v3.1 JSON 样本产出 100% 一致的 `verdict`、`coverage.completeness`、`bbox`、`reviewStatus` 与 `confidence`。

---

## 九、离线部署包、脚本与运维手册审计

1. **修复 P1-02（`scripts/build_civs_offline_packages.py` 打包脚本断链与迁移清单缺失）**：
   - 原脚本 `DEPLOY_DOCS` 仍引用已在 Phase 0 归档删除的 `docs/architecture.md`，且未同步打包根目录 `ARCHITECTURE.md`；
   - 原脚本 `UPGRADE_MANIFEST.json` 的 `databaseMigrationRequired.alembicRevisions` 仅列到 `20261213_0007`，遗漏 `20261214_0008`；
   - 本轮已全部修复并通过 `py_compile` 校验。
2. **修复 P2-01（`docs/DEPLOY_OFFLINE_LINUX.md` 内部口径冲突与回滚警示）**：
   - 第 109 行误写为 `92 个 .whl`，与全手册其余 4 处及 `OFFLINE_DEPENDENCIES_MANIFEST.json` 的 `99 个 wheel` 冲突，已修正为 `99 个 .whl`；
   - 在第九节增量升级步骤中明确补充 `20261214_0008`、`alembic downgrade` 破坏性删除 `compare_tasks` 的数据保全警告，以及 Oracle 严格只读不跑迁移的约束。
3. **未执行项**：因沙箱不含离线 wheel / Python 归档 / OCR 模型 / 7 套字体，尚未实际产出 `.tar.gz` 并于无外网 Linux x86_64 目标机执行 `./deploy/offline-install.sh` 与 `./deploy/offline-verify.sh`。

---

## 十、核心权威文档与路线图一致性审计

| 文档 | 审计结果 | 本轮动作 |
|---|---|---|
| `PRODUCT.md` | 第 15 行概述列举未来格式顺序易引起 Phase 2/3 阶段混淆 | 已明确修订为 `Phase 2（TXT / Markdown / 结构化数据 JSON·XML·YAML·CSV）与 Phase 3（图片 / 源代码）`，与 `ROADMAP.md`、`formats.py`、`unifiedCompare.ts` 完全对齐 |
| `DESIGN.md` | 与 `src/index.css`、`AppShell.tsx`、`SidebarNav.tsx`（修复 `248px` 后）完全一致 | 无需改文档（以 `DESIGN.md` 为准修正代码） |
| `docs/audit/API_ROUTE_PERMISSION_MATRIX.md` | 仍停留在 `86` 端点（遗漏 7 个 L1 + 8 个 P1A） | 已同步更新为精确 `101` 端点矩阵 |
| `docs/mysql-schema.sql` | 缺失 `compare_tasks` 建表 DDL | 已补齐并与 ORM/Schema Contract 自动测试绑定 |
| `docs/DEPLOY_OFFLINE_LINUX.md` | 存在 `92 vs 99` wheel 数量矛盾及回滚说明不够明确 | 已修正 |
| `AGENTS.md` / `ARCHITECTURE.md` / `README.md` / `ROADMAP.md` | 与当前 Phase 0–1 实施事实一致，无虚构未落地能力 | 复核通过 |

---

## 十一、对上一阶段验收报告失实与偏差清单（独立纠偏记录）

> 原报告 `docs/proposals/multi-format-platform/PHASE_0_1_IMPLEMENTATION_AND_ACCEPTANCE_REPORT.md` 完整保留未删改，以下逐条登记其失实或偏差处，供审计追溯：

1. **第 2.2 节 Engine Manifest 文件名清单错误**：将 10 个真实 manifest 文件误写为 `pipeline.py`、`text_diff.py` 等 9 个非 manifest 文件及不存在的 `pdf_compare/engine_version.py`。
2. **宣称“无损适配 / 零回归 / 后端协议通过”但遗漏 3 项 P0 缺陷**：未发现 `test_track_s1_rbac_and_sessions.py` 93 vs 101 必挂、未发现统一复核接口 400 崩溃、未发现 `protocol.py` 对真实 Engine v3.1 `dict bbox` 与 `coverageCompleteness` 字典的解析失效与 `unknown` 漏放 `PASS`。
3. **宣称桌面左侧导航宽度为 `220px / 60px`**：与实际代码 `src/index.css` 及 `DESIGN.md` 中的 `240px / 64px` 不符。
4. **未检出离线打包脚本与全新建库 SQL 断裂**：未发现 `build_civs_offline_packages.py` 引用已删除 `docs/architecture.md`、未含 `20261214_0008`，以及 `docs/mysql-schema.sql` 缺失 `compare_tasks`。
5. **前端未诚实暴露后端能力探针失败**：侧栏硬编码“PDF 引擎 v3.1 已就绪”，在后端 403 或断连时误导用户。

---

## 十二、全量缺陷收敛台账（P0 / P1 / P2）

| 编号 | 级别 | 模块 | 问题简述 | 状态 | 验证证据 |
|---|---|---|---|---|---|
| P0-01 | P0 | `backend/tests/test_track_s1_rbac_and_sessions.py` | 路由总数断言 93 与实际 101 冲突 | **已修复** | `py_compile` + `len(ROUTE_POLICIES)==101` 实测（宿主 `pytest` 待补跑） |
| P0-02 | P0 | `protocol.py` / `pdf_engine.py` / `service.py` | 统一复核状态未转译致 400 崩溃；`rejected` 读回变 `pending` | **已修复** | `test_review_status_roundtrip_and_immutable_evidence_overlay` PASS + API 集成测试已补全 |
| P0-03 | P0 | `protocol.py` / `unifiedCompare.ts` | 真实 Engine v3.1 `dict bbox` 丢失、`coverageCompleteness` 字典 stringify、`unknown` 漏放 `PASS` | **已修复** | Python 19/19 PASS + TS 69/69 PASS + 跨语言 JSON 等价实测 PASS |
| P1-01 | P1 | `docs/mysql-schema.sql` | 缺少 `compare_tasks` 建表 DDL | **已修复** | `test_mysql_schema_sql_includes_compare_tasks_matching_orm_and_contract` PASS |
| P1-02 | P1 | `scripts/build_civs_offline_packages.py` | 引用失效 `docs/architecture.md`、漏列 `20261214_0008` | **已修复** | `py_compile` PASS（实包构建待打包机） |
| P1-03 | P1 | `backend/app/services/compare_platform/service.py` | `list_tasks` N+1 查询与 verdict 混杂；`create_task` 无孤儿补偿；`cancel_task` 缺少终态守卫 | **已修复** | `py_compile` PASS（实库集成测试待宿主 `pytest`） |
| P1-04 | P1 | `App.tsx` / `SidebarNav.tsx` / `AppShell.tsx` | 硬编码引擎“已就绪”吞掉 403/断连；移动抽屉 `256px` 偏离 `DESIGN.md` `248px` | **已修复** | `u1DesignGovernance.test.ts` + `npm test` 69/69 + `tsc` + Vite 构建 PASS |
| P2-01 | P2 | `docs/DEPLOY_OFFLINE_LINUX.md` | 第 109 行 `92` vs `99` wheel 矛盾；缺少破坏性 `downgrade` 警示 | **已修复** | 文本交叉核验 PASS |
| P2-02 | P2 | `docs/audit/API_ROUTE_PERMISSION_MATRIX.md` | 端点统计仍为 `86`（缺 L1 7 个 + P1A 8 个） | **已修复** | 已同步至 `101` 端点 |
| P2-03 | P2 | `PRODUCT.md` | 第 15 行未来格式列举顺序未显式区分 Phase 2 / Phase 3 | **已修复** | 已与 `ROADMAP.md` & `formats.py` 完全一致 |

---

## 十三、本轮容器内实际执行的自动化验证记录

| # | 验证项目 | 实际执行命令 | 实测结果 | 备注 |
|---|---|---|---|---|
| 1 | 后端 15 个核心与测试 `.py` 语法编译 | `python3 -m py_compile ...` | **PASS**（15/15） | 含 `compare_platform/*`、`pdf_engine.py`、`compare.py`、`20261214_0008`、`build_civs_offline_packages.py` |
| 2 | 统一协议、真实 Engine v3.1 样本、8 格式契约、RBAC、DDL 单元测试 | `python3 -m unittest backend/tests/test_compare_platform_protocol.py -v` | **PASS**（19/19，0.125s） | 零三方依赖，全量实跑 |
| 3 | Python vs TypeScript 跨语言协议一致性对比 | Python `map_pdf_task_to_unified_result` vs `npx tsx` `adaptPdfTaskToUnifiedResult` | **PASS**（字段级 100% 等价） | 同一份真实 Engine v3.1 JSON 样本 |
| 4 | 前端全部单元测试 + 设计治理守护 | `npm test` | **PASS**（69/69，0 失败，4.68s） | 含新增 Engine v3.1 契约、8 格式位置、`248px` 与无硬编码就绪守护 |
| 5 | 前端 TypeScript 严格类型检查 | `tsc --noEmit` (`lint_applet`) | **PASS**（0 错误） | — |
| 6 | 前端生产包构建 | Vite build (`compile_applet`) | **PASS** | — |
| 7 | 受保护资产与治理文件完整性 | Python SHA-256 核验脚本 | **PASS**（0 字节变动；`CLAUDE.md=False`；`.claude/launch.json=True`） | `engine_version.py` 既有 15B 差异仍标记为 Gate 0 待核项 |

---

## 十四、受环境限制未执行验证项清单（诚实边界）

以下验证在当前 AI Studio Linux 沙箱中**未执行**，必须按第十九节指令在真实宿主/内网环境补齐：

1. **Git 仓库血缘核验**：`git status`、`git log`、`git merge-base`、`candidate/engine-v3.1-recovery-win` 与 `1bce595` 源码差异（特别是 `backend/app/services/engine_version.py` 的 15 字节差异）。
2. **后端完整 `pytest` 回归**：`backend/tests/test_compare_platform_api.py`、`backend/tests/test_track_s1_rbac_and_sessions.py`（101 路由 × 5 主体矩阵）、`backend/tests/test_schema_migrate_safety.py` 及既有 PDF 引擎全量回归。
3. **真实数据库迁移验证**：SQLite 与 MySQL 8.0+ 环境下的 `alembic upgrade head`、`alembic downgrade 20261213_0007`（仅测试库）、再次 `upgrade head` 及 `docs/mysql-schema.sql` 全新空库导入验证。
4. **真实浏览器 E2E 与响应式走查**：Chromium / Playwright 验证登录、左侧折叠导航（`240px / 64px`）、`[` 快捷键、`<1024px` 抽屉（`248px`）、专注模式、双 PDF 上传与结果呈现、403/后端断连诚实提示。
5. **离线整包/增量包构建与内网三项验收**：准备机执行 `python3 scripts/build_civs_offline_packages.py`，目标无外网 Linux x86_64 机执行 `offline-install.sh` / `offline-verify.sh`，及真实授权保单 PDF 的 4C / 8GiB / ≤30s 连续三次端到端性能基线验证。

---

## 十五、Phase 2–3 多格式扩展准备度评估

| 评估维度 | 当前就绪度 | 说明 |
|---|---|---|
| 格式注册表与防伪装检测（`formats.py`） | **就绪** | 已预定义 6 个 `FormatFamily`，Phase 2–3 仅需激活魔数/编码检测器并注册新引擎，无需改路由框架 |
| 引擎抽象与路由（`registry.py`） | **就绪** | `CompareEnginePlugin` + `EngineRouter` 支持按 `formatFamily` 路由、参数白名单校验与防重名注册 |
| 统一协议多态锚点（`protocol.py` + `unifiedCompare.ts`） | **就绪** | 已验证全部 8 类格式位置契约（PDF/TXT/Markdown/JSON/XML/CSV/Image/Code） |
| 数据持久化层（`compare_tasks`） | **就绪** | `source_table="compare_tasks"` + `unified_result_json` 原生存储路径已打通，含复核投影层 |
| 前端工作台壳层与视图注册表（`AppShell` + `viewerRegistry.ts`） | **就绪** | 新增格式仅需注册对应 Viewer 组件并由 `/api/v1/compare/capabilities` 动态开启，严禁硬编码伪菜单 |
| **Phase 2 启动前建议补齐项** | **1 项架构待办** | Phase 2 实施首个非 PDF 引擎时，同步将前端交互式创建/查询/复核主链路从 `/api/v1/pdf-compare/*` 切换至 `/api/v1/compare/*`（PDF 扩展详情仍从 `extensions.pdf.payload` 无损读取）。 |

---

## 十六、遗留风险与缓解措施

| 风险 | 影响 | 缓解措施 |
|---|---|---|
| `engine_version.py` 15 字节差异尚未经 Git 溯源 | Gate 0 无法闭环 | 在 `D:\Print-Platform` 执行 `git diff 1bce595 -- backend/app/services/engine_version.py` 确认来源并按需刷新 manifest |
| 前端 PDF 主操作链尚未切至 `/api/v1/compare/tasks` | Phase 1B 期间网页新建 PDF 任务仅入 `pdf_compare_tasks`（虽可被 `/api/v1/compare/tasks` 合并列表读取，但不自动生成 `CMP-*` 行） | Phase 2 统一工作台切换任务入口时一次性收敛，避免 Phase 1B 阶段引入不必要的 PDF 交互回归风险 |
| `pdf_compare_store` 复核表仅存 3 种状态（`unreviewed/confirmed/rejected`） | 通过统一 API 对 PDF 差异写入 `exempted` 或 `ignored` 后，再经 `pdf_compare_tasks` 读取时会归一为 `false_positive` | 已在 `CompareTaskRow.reviews_json` 同步保存原始统一复核状态，并在 `service.py` 读取时优先叠加 `reviews_json` 恢复精确状态（`exempted`/`ignored` 不丢失） |

---

## 十七、架构健康度与工程质量复评

- **分层清晰度**：`compare_platform`（纯协议/格式/注册/状态机/编排）与 `compare_engines/pdf_engine.py`（PDF 薄适配）严格解耦，对 `pdf_compare/*` 保持零侵入。
- **单源事实纪律**：PDF 任务 `compare_tasks.unified_result_json` 恒为 `NULL`；`protocol.py` 为后端唯一协议权威；`schema_contract.py` + `models/compare.py` + `docs/mysql-schema.sql` 通过自动化测试保持一致。
- **零新增外部依赖**：Phase 0–1 完整保持 0 新增 Python 依赖与 0 新增 npm 依赖，不增加离线部署包体积。

---

## 十八、历史治理与规范遵循检查

- 根目录无新增散落临时报告；`docs/proposals/multi-format-platform/PHASE_0_1_IMPLEMENTATION_AND_ACCEPTANCE_REPORT.md` 完整保留未覆盖。
- `CLAUDE.md` 未创建，`.claude/launch.json` 完整保留。
- `AGENTS.md` 中的 Fail-Closed、不可变证据、无伪菜单、禁止 `严禁上线` 术语、禁止大圆角与只读保护约束全部满足。

---

## 十九、真实宿主环境（`D:\Print-Platform` 与离线 Linux 目标机）闭环验收命令清单

### 19.1 Gate 0：在 Windows `D:\Print-Platform` 执行 Git 基线与 `engine_version.py` 溯源

```powershell
cd D:\Print-Platform
git status --short --branch
git log -n 5 --oneline
git branch -a
git merge-base --is-ancestor 1bce595 HEAD; echo "1bce595_is_ancestor=$LASTEXITCODE"
git diff 1bce595 -- backend/app/services/engine_version.py
git diff --stat 1bce595 -- backend/app/services/pdf_compare/ backend/app/services/execution_governance.py
```

### 19.2 Gate 1：在 `backend/.venv` 执行完整后端回归与 Alembic 实库验证

```powershell
cd D:\Print-Platform\backend
.\.venv\Scripts\python.exe -m pytest `
  tests/test_compare_platform_protocol.py `
  tests/test_compare_platform_api.py `
  tests/test_track_s1_rbac_and_sessions.py `
  tests/test_schema_migrate_safety.py -v

# 测试库 Alembic 升降级幂等验证（禁止在生产库直接 downgrade！）
.\.venv\Scripts\alembic.exe current
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\alembic.exe downgrade 20261213_0007
.\.venv\Scripts\alembic.exe upgrade head
```

### 19.3 Gate 2：前端构建与浏览器冒烟

```powershell
cd D:\Print-Platform
npm test
npm run lint
npm run build
# 启动后端与前端后，实机验证：
# 1) /login 登录 -> / 工作台左侧导航 240px / 64px 与 `[` 快捷键折叠
# 2) <1024px 视口移动端抽屉宽度 248px 与 Esc 关闭
# 3) 双版 PDF 上传、差异定位、复核状态保存、底栏统一裁定显示
# 4) 断开后端或模拟 403 时，侧栏与状态栏诚实提示“未连通 / 受权限限制”，不再虚假显示“已就绪”
```

### 19.4 Gate 3：离线打包机与目标 Linux x86_64 服务器验收

```bash
# 准备机（含完整 backend/vendor/wheels 99 个 whl、Python 3.11.18、OCR 模型、public/fonts）
python3 scripts/build_civs_offline_packages.py

# 目标离线 Linux 服务器
sha256sum -c civs-1.0.0-linux-x86_64-offline-full.tar.gz.sha256
./deploy/offline-install.sh
./deploy/offline-verify.sh http://127.0.0.1:8011
# 按 docs/INTRANET_ACCEPTANCE_1.0.0.md 完成 MySQL/Oracle/青云 S3 与 4C/8G/30s 连续三次性能验收并留存仓外证据
```

---

## 二十、最终签署与签收条件

- **本轮独立审计结论**：Phase 0–1 的全部已发现代码、契约、打包脚本与文档缺陷（3 P0 / 4 P1 / 3 P2）已在源码层彻底收敛并通过容器内全量自动化验证；**代码工程就绪度为 PASS**。
- **正式进入 Phase 2 的硬性签收条件**：在 `D:\Print-Platform` 完成第 19.1–19.3 节命令且全部 PASS、明确 `engine_version.py` 15 字节差异归属并完成真实浏览器冒烟后，即可正式启动 Phase 2（纯文本 TXT、Markdown 与结构化数据 JSON/XML/YAML/CSV 引擎接入）。
- **生产发布硬性签收条件**：另须完成第 19.4 节离线整包/增量包实测与内网 4C/8G/30s 真实样本验收。

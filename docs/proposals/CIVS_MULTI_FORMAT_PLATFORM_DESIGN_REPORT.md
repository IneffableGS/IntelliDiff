# CIVS 多格式内容对比与差异验证平台：架构演进、UI/UX 重构及文档治理专项设计报告

> **文档状态**：`[目标设计草案 / 专项评审交付物]`（本阶段仅完成事实审计、架构与 UI/UX 设计及文档治理草案，**未修改任何业务源码、引擎算法、数据库表结构、依赖配置或生产脚本**）
> **设计基线**：基于当前工作区实际代码状态（`engine-v3.1-recovery-rc1`，`coverage-contract-v3.1`，`diff-event-ir-v1.0`）与最新审计报告（日期 `2026-12-14`）
> **状态标签约定**：全文严格区分以下 6 类信息标签，杜绝将未评审方案表述为已落地能力：
> - `[已验证现状]`：通过直接核查工作区源码、配置、测试、离线清单与既有审计报告确认的客观事实；
> - `[当前生效约束]`：当前仓库 `AGENTS.md`、`DESIGN.md`、验收门禁及离线部署规范中已生效的硬性边界；
> - `[已确认设计原则]`：本次专项设计确立的架构演进原则与兼容保护策略；
> - `[目标设计草案]`：建议的新架构、协议、引擎、UI/UX 与文档治理方案，须经团队评审批准后分阶段实施；
> - `[未来规划]`：明确预留架构扩展位但本阶段不提前实现的能力；
> - `[待确认环境项]`：受限于当前容器无 `.git` 及无内网真实宿主机/数据库/外部服务环境而尚未实测核验的事项。

---

## 目录

1. [现有系统全量事实审计](#1-现有系统全量事实审计)
2. [当前系统问题及技术债务分析](#2-当前系统问题及技术债务分析)
3. [产品重新定位及功能规划](#3-产品重新定位及功能规划)
4. [目标系统架构及核心技术设计](#4-目标系统架构及核心技术设计)
5. [各专业对比引擎技术方案](#5-各专业对比引擎技术方案)
6. [统一差异结果、证据及判定协议](#6-统一差异结果证据及判定协议)
7. [前端信息架构及 UI/UX 设计](#7-前端信息架构及-uiux-设计)
8. [核心页面低保真原型（ASCII 线框图）](#8-核心页面低保真原型ascii-线框图)
9. [技术选型及开源项目横向评估](#9-技术选型及开源项目横向评估)
10. [新旧架构、功能及模块映射关系](#10-新旧架构功能及模块映射关系)
11. [推荐项目目录结构](#11-推荐项目目录结构)
12. [安全、性能及资源治理方案](#12-安全性能及资源治理方案)
13. [公司内网离线部署适配方案](#13-公司内网离线部署适配方案)
14. [核心项目文档审计及修订方案](#14-核心项目文档审计及修订方案)
15. [CLAUDE.md 内容迁移、删除及兼容性核验报告](#15-claudemd-内容迁移删除及兼容性核验报告)
16. [核心文档职责边界、权威来源及引用关系](#16-核心文档职责边界权威来源及引用关系)
17. [分阶段实施路线及可并行工作线](#17-分阶段实施路线及可并行工作线)
18. [测试、验收及回滚方案](#18-测试验收及回滚方案)
19. [风险、技术局限及待决策事项](#19-风险技术局限及待决策事项)
20. [总体结论及下一步实施建议](#20-总体结论及下一步实施建议)

---

## 1. 现有系统全量事实审计

本节所有结论均基于当前工作区实际源码、配置文件、数据模型、脚本与审计记录的直接核验，不依赖过期文档转述。

### 1.1 Git 状态、引擎基线与可信验收边界

| 核验维度 | 事实证据与核验结果 | 标签 |
|---|---|---|
| 当前工作区 Git 仓库状态 | 工作区根目录不存在 `.git` 目录，`git status` 返回 `fatal: not a git repository`，无法在当前容器内直接读取本地分支名与 `HEAD` 提交哈希 | `[待确认环境项]` |
| 代码所处引擎版本 | `backend/app/services/engine_version.py` 明确定义：`DEFAULT_ENGINE_BASELINE = "engine-v3.1-recovery-rc1"`、`COVERAGE_CONTRACT_VERSION = "coverage-contract-v3.1"`、`IR_SCHEMA_VERSION = "diff-event-ir-v1.0"` | `[已验证现状]` |
| 审计报告记录的基线状态 | `docs/audit/FINAL_CANDIDATE_RELEASE_AUDIT.md` 与 `docs/audit/ENGINE_V3_1_RECOVERY_ACCEPTANCE_REPORT.md`（2026-12-14）记载：`main` 分支提交 `39e4595`（447/447 后端测试、63/63 前端测试、93 个 OpenAPI 端点）；独立引擎恢复分支 `candidate/engine-v3.1-recovery-win`（`1bce595`，477 passed / 0 failed / 4 skipped，29/29 `test_v31_*`） | `[已验证现状]` |
| 既有发布门禁结论 | `SOFTWARE_IMPLEMENTATION_COMPLETE=YES`、`INTEGRATION_VERIFIED=YES`、`ENGINE_BASELINE_VERIFIED=BLOCKED`（待审批 RC1 替换原基线）、`ENVIRONMENT_ACCEPTANCE_VERIFIED=NO`（内网 MySQL / Oracle / S3 / Linux x86_64 原生 pytest / V1-V3 尚未实测）、`PRODUCTION_READY=NO` | `[已验证现状]` |
| 本次演进保护边界 | 严禁破坏 `engine-v3.1-recovery-rc1` 五层单向依赖、Fail-Closed 判定优先级、四层差异表达协议、10 通道 `InspectionLedger`、`native_roi_fast` 门控、Matrix-Only AI 边界、子进程/每槽位隔离机制、Windows RapidOCR arena/RSS 回收、以及 `backend/tests/ground_truth/baseline/` 冻结基线 | `[当前生效约束]` |

### 1.2 代码规模与目录全量盘点

`[已验证现状]` 当前仓库采用前后端分离单体仓结构（React SPA + FastAPI），实际规模远超旧版 `ARCHITECTURE.md` 中的历史记录：

| 子系统/模块 | 实际路径 | 规模统计 | 关键事实 |
|---|---|---|---|
| PDF 对比引擎 | `backend/app/services/pdf_compare/` | **33 个 `.py` 文件，28,541 LOC** | 最大模块：`ocr_qr.py` (2,867)、`graphics.py` (2,828)、`visual.py` (2,574)、`tables.py` (2,519)、`engine.py` (2,067)、`objects.py` (1,913)、`extract.py` (1,769)、`match.py` (1,748)、`reflow.py` (1,322)、`text_diff.py` (1,226) |
| 文档业务策略 | `backend/app/services/doc_policies/` | **7 个 `.py` 文件，2,833 LOC** | `PolicyContractPolicy` (1,780)、`ProductManualPolicy` (739)、`GenericDocPolicy` (65)、`base.py`、`detector.py`、`registry.py` |
| 后端平台与治理服务 | `backend/app/services/*.py` | 30+ 服务模块 | `execution_governance.py` (2,307)、`pdf_compare_store.py` (1,456)、`final_verdict.py` (737)、`batch_runner.py`、`batch_pipeline.py`、`batch_worker.py`、`model_scene.py`、`upload_guard.py`、`crypto_aead.py`、`notification_outbox.py`、`lifecycle_governance.py`、`ai_observability_store.py` |
| 后端 API 路由 | `backend/app/api/v1/*.py` | 11 个路由模块（审计记录 93 端点） | `health`、`auth`、`pdf`、`pdf_compare`、`records`、`batch`、`analytics`、`workbench_settings`、`governance`、`roadmap` 等 |
| ORM 数据模型与迁移 | `backend/app/models/*.py` + `backend/alembic/versions/` | **19 张表，7 个 Alembic 迁移**（`0001`→`0007`） | 默认 MySQL (`utf8mb4`)，`database_auto_migrate=False`，本地/测试兼容 SQLite WAL |
| 前端组件与主壳 | `src/` | **29 个组件 17,728 LOC + `App.tsx` 2,109 LOC + `index.css` 3,552 LOC** | React 19.3 + TypeScript 7 + Vite 8.3 + Tailwind 4.3；无前端路由库、无全局状态库 |
| 离线打包与部署脚本 | `scripts/` + `deploy/` | `build_civs_offline_packages.py` + `offline-nohup.sh` + `nginx.conf` | Linux x86_64 离线清单含 99 个 wheel (408.7 MB) + 独立 Python 3.11.18 (49.2 MB) + `libgomp.so.1` + 10 个 PP-OCRv4 模型文件 (18.1 MB) |

### 1.3 PDF 对比引擎核心架构与实际调用链

`[已验证现状]` 现有 `pdf_compare` 引擎已完成 v3.0 五层架构化与 v3.1 恢复契约升级，是整个平台最核心、最成熟的资产：

```text
[客户端 POST /api/v1/pdf-compare/tasks]
   │  StreamingUploadLimitMiddleware (ASGI 字节限流 90MB) + RbacCsrfMiddleware
   ▼
[pdf_compare.py] 校验 %PDF magic、页数上限(300页)、BoundedTaskQueueGuard(max_in_flight=16)
   │  写入 pdf_compare_tasks (pending) + 临时目录持久化
   ▼
[pdf_compare_store.py] 按 COMPARE_USE_SUBPROCESS / COMPARE_WORKER_REUSE 派发至 spawn 独立子进程
   │  受 execution_governance.py + win_job_governance.py (Win32 Job / Linux resource + RSS 2048MB / 480s 超时) 约束
   ▼
[PdfComparisonEngine (engine.py)] 严格五层单向依赖执行：
   ├── L5 Runtime      : session.py (_PDFIUM_LOCK 串行)、feature_flags.py、routing.py (FULL/ADAPTIVE/CORE_FIELDS + fp_v2 短路)
   ├── L4 Native Detect: extract.py、normalize.py、layout.py、ocr_qr.py (RapidOCR/PaddleOCR + QR)、
   │                     graphics.py (/SMask 透明合成/印章/复选框)、objects.py (纯 Python SM2/SM3 验签)、
   │                     visual.py (native_roi_fast 门控 + 96DPI 回退)、semantic_roi_visual.py、formula_ir.py
   ├── L3 Logical IR   : chrome_stripper.py、logical_doc.py、logical_flow.py、vector_table.py、
   │                     tables.py、match.py、anchors.py、reflow.py、layout_health.py
   ├── L2 Verdict      : evidence.py (不可变 DetectionEvidence)、fusion.py (严禁静默删除)、
   │                     difference_events.py (F1-F4 根因融合)、coverage_contract.py (10通道 InspectionLedger)、
   │                     verdict_contract.py (FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS)、
   │                     doc_policies/* (policy_contract / product_manual / generic_doc)、semantic.py
   └── L1 Presentation : char_bbox.py (字符级高亮)、diff_cards.py (5级 noiseTier)、llm_triage.py (只读降噪/解释)
   ▼
[final_verdict.py] evaluate_final_verdict() 统一合并核心字段核验与文档比对结论 -> 写入 DB + 证据裁剪落盘
```

**已验证的核心高价值能力（必须 100% 保护与复用）**：
1. **四层差异表达协议**：`DetectionEvidence`（不可变底层检测证据，分页拉取）→ `AtomicDifference`（向后兼容扁平 `diffs[]`）→ `DifferenceEvent`（F1-F4 确定性根因事件，防过度合并与 1:1 唯一性守卫）→ `DiffCard`（前端消费卡片 + 5 级 `noiseTier`）。
2. **10 通道覆盖率账本 (`coverage-contract-v3.1`)**：`text / tables / vectors / stamps / images / qr / visual / ocr / objects / integrity`，明确规定加权覆盖率仅为可观测遥测指标，**严禁用高覆盖分数掩盖未检区域或解析失败**。
3. **Fail-Closed 判定权威 (`final_verdict.py`)**：单一判定函数输出 `coreFieldVerdict`、`documentVerdict`、`finalVerdict`、`alertLevel`（`FAIL/INCOMPLETE -> P1`、`REVIEW_REQUIRED -> P2`、`PASS -> NONE`）。
4. **局部图像/OCR 与视觉配准能力**：`visual.py` 中已具备 SSIM、ORB/ECC 配准、连通域定位、`native_roi_fast` 门控；`ocr_qr.py` 具备 RapidOCR（默认 4 核 CPU）/ PaddleOCR 双引擎、Windows CPU arena hook、QR 解码；`graphics.py` 具备 `/SMask` 透明通道合成与印章/矢量分析——这些能力均可经轻量抽离服务于新建的图片对比引擎。

### 1.4 保险业务专项验证与多源核验现状

`[已验证现状]` 系统当前同时承载通用文档比对与保险行业深度核验能力：
- **电子保单 (`policy_contract`, 1,780 LOC)**：覆盖保单号、投保人/被保险人、保额/保费、险种计划、`RiderSchedule` 附约表、等待期/责任免除、印章/二维码/数字签名等核心字段结构化提取与双版核对。
- **产品说明书 (`product_manual`, 739 LOC)**：支持上下标、折行条款、跨页段落与续表对齐，屏蔽 `metadata` 和 `page_geometry` 噪音，保留关键费率/条款/数字变化。
- **批量多源核验 (`batch_runner.py` / `batch_pipeline.py` / `batch_worker.py`)**：支持 `qingcloud_oracle`（默认）、`qingcloud_mysql`、`legacy_s3_local` 三类数据源；支持人工 `[start, end)` 半开时间窗（含 `day` 与 `year_month_hour` 目录布局）；源 PDF 严格只读不移动；具备分布式租约锁、每槽位独立单进程池、事务型 SMTP 邮件 Outbox（可选附带后端源 JSON `batch-report-{jobId}.json`）。
- **Matrix-Only AI 边界 (`model_scene.py` / `final_verify.py`)**：仅基于后端权威核心字段矩阵进行只读辅助复核，保留敏感字段脱敏与保单身份校验，严禁 AI 将 `OLD_PLATFORM_DIFF` 或双方均空的 `BOTH_DIFF` 覆写为 `PASS`/`PENDING_RETEST`；页面 OCR 始终本地执行。

### 1.5 前后端与 PDF 的耦合审计

| 层面 | 具体耦合点（实际代码位置） | 复用性 / 解耦评估 |
|---|---|---|
| **上传与校验层** | `backend/app/services/upload_guard.py`（`read_bounded_pdf_upload` 强校验 `%PDF` magic）；`backend/app/api/v1/pdf_compare.py`（`old_pdf`/`new_pdf` 字段名、`MAX_BYTES=40MB`、`_check_pdf_page_limit`） | **中度耦合**：ASGI 字节限流中间件与 64KB 流式分块读写可直接复用；需扩展为按格式注册的 `FormatSniffer + UploadValidator` |
| **任务与持久化层** | `pdf_compare_tasks` 表、`PdfCompareTaskRow`、`pdf_compare_store.py`（`PC-XXXXXXXX` 任务 ID、固定 `old_pdf_path`/`new_pdf_path`、`documentType` 仅含 4 个 PDF 策略） | **重度耦合**：需保留 `/api/v1/pdf-compare/*` 兼容路由，新增格式无关的 `compare_tasks`（或双轨统一任务表）与通用产物描述 `ArtifactDescriptor` |
| **验收台账层** | `verification_records` 表混用通用字段（`document_type`/`document_key`）与保险/PDF 专用字段（`old_pdf_file_name`、`old_pdf_page_count`、`xml_file_name`、`policy_no`、`prt_no`、`applicant_name`） | **中度耦合**：保留既有列向后兼容保险验收台账，新增 `artifact_format`、`engine_id`、`domain_payload_json` 支持多格式台账归档 |
| **策略插件层** | `BaseDocumentPolicy` 方法签名强依赖 PDF 对象（`old_doc`, `new_doc`, `old_page_texts`） | **轻中度耦合**：策略注册表思想已成熟，需拆分为「对比引擎层 (`CompareEnginePlugin`)」与「业务域验证插件层 (`DomainVerificationPlugin`)」 |
| **进程与资源治理层** | `execution_governance.py`、`win_job_governance.py`、`task_lease.py`、`BoundedTaskQueueGuard` | **高度可复用**：已天然与 PDF 业务解耦，只需将任务负载抽象为通用 `EngineExecutionRequest` |
| **安全与审计层** | `RbacCsrfMiddleware`、Cookie+CSRF、`ServiceAccount`、AES-256-GCM、`audit_logs`、`legal_holds`、`file_cleanup_audits`、`ai_invocation_logs`、`notification_outbox` | **高度可复用**：可直接作为多格式统一平台底座，无需重写 |
| **前端架构层** | `src/App.tsx` (2,109 LOC) 与 `src/types/pdfCompare.ts` (542 LOC) 将 PDF 对比状态、核心矩阵、双栏 PDF 查看器、五页签顶栏深度耦合 | **重度耦合**：需要重构前端信息架构、状态边界与查看器插件化，但 Cut-Glass 视觉令牌与双栏 PDF 查看器核心组件可平滑迁移 |

### 1.6 现有测试、Ground Truth 与离线部署机制审计

`[已验证现状]`
- **测试体系**：后端含完整单元测试、契约测试与 `test_v31_*` 回归套件（477 passed）；前端含 63 项测试，其中 `src/utils/u1DesignGovernance.test.ts` 对视觉规范实施自动化门禁（禁止 `严禁上线` 文案、禁止 `rounded-xl/2xl/3xl`、禁止面板圆角 `>0`、禁止内联 `borderRadius > 4px`）。
- **Ground Truth**：`backend/tests/ground_truth/baseline/` 为冻结基线，严禁修改；`blind_test` 严禁用于调参；真实保单样本（`oldContracts`）严格只读且禁止入库 Git。
- **离线部署体系**：`scripts/build_civs_offline_packages.py` 生成 Linux x86_64 全量包（`civs-1.0.0-linux-x86_64-offline-full.tar.gz`）与增量包（`-upgrade.tar.gz`），严格剔除 Docker/Compose、Windows wheels、`.env`、`.data`、真实 PDF 与外网 CDN；同时支持 `systemd`（需 root）与非 root `deploy/offline-nohup.sh`。浏览器端 `public/pdfjs/` 与 `public/tesseract/` 全量静态自托管，零外网依赖。

---

## 2. 当前系统问题及技术债务分析

基于全量源码与文档审计，将当前系统存在的问题按严重程度归类为 **6 大类技术债务**，明确标注哪些必须在演进中治理、哪些暂不触碰：

### 2.1 架构扩展性瓶颈（P0 — 多格式演进阻塞项）
1. **PDF 硬编码贯穿任务入口与数据模型**：上传接口强制校验 `%PDF` 与 PDF 页数；任务表 `pdf_compare_tasks` 缺乏 `format_family`、`engine_id`、`adapter_version`、`anchor_type` 抽象；导致接入图片/文本/Markdown/代码/结构化数据时，如果不先抽象任务与结果契约，将被迫复制粘贴多套平行路由与表结构。
2. **文档类型策略与格式对比引擎混层**：`doc_policies/` 承担了“文档格式解析 + 保险字段抽取 + 差异降噪规则 + 判定策略”四重职责。在多格式平台中，**“格式对比引擎”（如 PDF/JSON/Code）**与**“行业业务核验插件”（如保单核验/产品说明书核验）**必须正交分层。
3. **历史 XML 遗留死代码未清理**：`backend/app/services/batch_xml.py`、`src/utils/diffEngine.ts`、`src/components/XmlInspectorModal.tsx`、`src/data/sampleXml.ts` 仍残留旧版“承保 XML 三方比对”代码，且 `package.json` 与 `metadata.json` 描述仍沿用旧文案，易误导后续结构化 XML 对比模块的开发。

### 2.2 前端信息架构与代码可维护性债务（P0）
1. **巨石型状态与组件膨胀**：`src/App.tsx` 高达 2,109 LOC，承担手工 `pushState` 路由、全局鉴权、单文件对比全流程、JSON/AI 面板状态与验收提交；`BatchJobsPanel.tsx` (2,454 LOC)、`VerificationRecordsPanel.tsx` (2,284 LOC)、`WorkbenchSettingsPanel.tsx` (1,901 LOC)、`RealPdfDualViewer.tsx` (1,615 LOC)、`src/index.css` (3,552 LOC) 均存在严重单体膨胀，难以扩展 6 类格式专业查看器。
2. **顶栏 + 1280px 居中纵向滚动布局不适配专业多格式工作台**：当前固定 3 列顶栏仅有 5 个主入口，且主体内容受限于 `max-w-[1280px]` 纵向堆叠（上传 → KPI → PDF 双栏 → 核心矩阵 → JSON/AI/v3.1 面板 → 验收条），在 1440px–2560px 桌面显示器上浪费两侧空间，同时导致“对比视口”与“差异列表/详情/证据/复核”难以同屏联动，且无法自然容纳 6 类格式入口、保险专项与系统诊断导航。
3. **视觉治理与字体部署存在分支差异**：`AGENTS.md` 规定 `ai-studio-import` 分支排除 `public/fonts/`，但 `index.html` 引用 `/fonts/fonts.css`，而 `DESIGN.md` 第 160 行仍残留早期 Google Fonts/jsDelivr 描述（后文已改为自托管），规范自身前后矛盾。

### 2.3 后端单文件过载与并发架构隐患（P1）
1. **超大模块维护风险**：`ocr_qr.py` (2,867 LOC)、`graphics.py` (2,828 LOC)、`visual.py` (2,574 LOC)、`tables.py` (2,519 LOC)、`execution_governance.py` (2,307 LOC)、`engine.py` (2,067 LOC) 均为 2000+ LOC 超大文件。**原则：不为了“拆分而拆分”去重构稳定运行的 PDF 引擎内部算法**，但在抽取供图片引擎复用的图像配准/OCR 基础原语时，应采用“薄封装导出”而非破坏原文件内部逻辑。
2. **同步长任务与轻量多格式任务的隔离粒度不均**：文本、JSON、YAML、小型代码对比通常在 10–300ms 内完成，若强制全部走 PDF 重型 `spawn` OCR 子进程，会带来不必要的冷启动与槽位占用；而大型 PDF、大图 OCR、超大 XML/CSV 仍必须受独立子进程、内存上限与超时强杀保护。需要按引擎资源画像分级调度（`LIGHT_WORKER` vs `HEAVY_ISOLATED_WORKER`）。

### 2.4 数据模型与接口一致性债务（P1）
1. **验收台账表字段语义混杂**：`verification_records` 同时承载通用比对结果与保单强属性字段，未来多格式任务归档时，若不将行业扩展字段收口到结构化扩展表或 JSON 载荷，表宽度将持续膨胀。
2. **前端类型定义与后端契约缺少自动化同步**：`src/types/pdfCompare.ts` (542 LOC) 与 `backend/app/models/pdf_compare.py` 手工维护，多格式演进若不建立基于 JSON Schema / OpenAPI 的统一协议契约，前后端漂移成本将呈指数级上升。

### 2.5 核心文档治理失序（P0 — 本次专项直接治理对象）
1. **双权威架构文档冲突且严重过期**：根目录 `ARCHITECTURE.md`（停留在 `084e0c8`，声称 15 个引擎文件、12 张表，实际为 33 文件、19 表）与 `docs/architecture.md`（更早期，仍写“移动源 PDF 到 `done/failed`”“RapidOCR 未使用”“`X-Operator-Name`”）并存。
2. **大量失效的本地 Windows 绝对路径死链**：`ARCHITECTURE.md` 存在 25+ 处 `file:///d:/Print-Platform/...` 绝对路径链接，`ROADMAP.md` 第 3 行亦存在同类死链。
3. **认证与安全描述与当前代码矛盾**：`PRODUCT.md` 仍描述已废除的 `X-Operator-Name` 和 `ADMIN_ACCESS_TOKEN`，而代码已全面升级为 `HttpOnly Cookie + CSRF + RBAC`。
4. **部署文档存在多处内部矛盾与缺失引用**：`docs/DEPLOY_OFFLINE_LINUX.md` 混用两套离线包文件名（`civs-1.0.0-linux-x86_64-offline-full.tar.gz` vs `print-platform-linux-x86_64-offline.tar.gz`），且保留 Docker Compose 章节却又声明内网不使用 Docker；多个审计文档引用的 4 个文件（`M0_BASELINE_INTEGRITY_MANIFEST.json`、`CIVS_IMPROVEMENT_ROADMAP.md`、`m0_intranet_readonly_checks.sql`、`M0_DBA_EXECUTION_GUIDE.md`）在磁盘上不存在。
5. **根目录报告堆积与日志机制缺失**：14 份阶段性审计报告（`A1_*`~`B3_*`、`TRACK_B_*` 等）散落根目录；`DESIGN.md` 被 300+ 行历史 Change Log 撑至 514 行/95KB；`docs/development-log.md` 尚未建立且 `.gitignore:33` 全局忽略了 `development-log.md`。

### 2.6 运行环境与验证债务（P1 — 需现场补齐）
- `[待确认环境项]` 内网生产/准生产宿主机 CPU/内存规格、Linux 发行版与 glibc 版本、内网 MySQL/Oracle/S3 真实连接、无外网离线包首次安装与 `pytest` 原生实测、大样本真实保单 V1-V3 端到端性能基线（4 核 8 GiB 30 秒目标）均尚未完成现场验收。

---

## 3. 产品重新定位及功能规划

### 3.1 新产品定位与品牌体系 `[目标设计草案]`

- **平台定位**：**CIVS（Content Integrity & Verification System / 瑞智核芯 • 多格式内容对比与差异验证平台）**——面向企业级高精度文档、图像、代码与结构化数据的**统一内容对比、证据追溯、人工复核与行业合规验证平台**。
- **核心价值主张**：
  1. **高精度与 Fail-Closed 可信判定**：不止做“文本 diff 展示”，更强调覆盖率诚实、零静默漏检、不可变证据链与可审计人工复核闭环。
  2. **通用能力底座 + 垂直业务插件**：以“通用多格式内容对比”作为一级能力平台，同时将经过生产级打磨的**保险电子保单核验、保险产品说明书核验、多源跑批核验**沉淀为“行业专项验证”核心模块，**完整保留且持续增强原有保险专业优势，不稀释垂直专业壁垒**。
  3. **内网离线原生就绪**：零外网、零外部云模型强制依赖、零 Docker 强制依赖、可审计可追溯。

### 3.2 六大核心对比能力建设优先级与可行性评估 `[目标设计草案]`

| 对比模块 | 目标格式 | 核心对比维度 | 业务场景与刚需度 | 技术可行性（离线内网） | 建设优先级 |
|---|---|---|---|---|---|
| **PDF 对比** | `.pdf` | 文本、数字、表格、矢量、印章、图片、二维码、数字签名、版式、视觉与核心字段 | **核心存量能力**（保单/说明书/合同/报告） | **已成熟 (`engine-v3.1-recovery-rc1`)**，仅需协议封装，零算法重写 | **P0（保护与封装）** |
| **结构化数据对比** | `.json` / `.xml` / `.yaml` / `.yml` / `.csv` / `.tsv` | 字段路径、键值、类型变更、数组主键对齐、XML 属性/命名空间/XPath、CSV 列对齐与数值容差 | **极高**（保险报文/配置文件/接口契约/对账明细/测试基线） | **极高**（Python 标准库 + `lxml`/`defusedxml`/`PyYAML` 轻量纯离线） | **P1（首批新增）** |
| **文本对比** | `.txt` / `.log` / `.ini` / `.conf` | 编码/BOM/换行检测、字符/词/行/段落级 diff、空白与大小写策略 | **极高**（日志、配置、纯文本条款、批处理输出） | **极高**（标准库/Myers/Patience，零重型依赖，毫秒级） | **P1（首批新增）** |
| **图片对比** | `.png` / `.jpg` / `.jpeg` / `.bmp` / `.tiff` / `.webp` | 元数据/尺寸/色彩空间、对齐配准、像素/SSIM/DeltaE 区域差异、局部连通域标注、可选本地 OCR 文本差异 | **高**（扫描件单页、印章/证件/UI 截图/报表图像核对） | **高**（直接复用现有 `opencv-python-headless`、`Pillow`、`scipy`、`RapidOCR/PaddleOCR`） | **P1（首批新增）** |
| **Markdown 对比** | `.md` / `.markdown` | 源码行/词 diff + CommonMark/GFM AST 结构 diff（标题/表格/代码块/链接）+ 安全离线渲染预览对比 | **中高**（产品文档、接口说明、合规制度、知识库修订） | **高**（`markdown-it-py` + 前端离线安全渲染，无外部资源请求） | **P2（第二批新增）** |
| **代码对比** | `.py` / `.java` / `.js` / `.ts` / `.tsx` / `.sql` | 行/Token diff + 语法树（AST）结构差异（函数签名/类/导入/注释过滤/SQL DDL&DML 语义对比） | **中高**（规则脚本、SQL 迁移/报表脚本、前后端代码评审与合规审计） | **中高**（`tree-sitter` 预编译 Linux x86_64 wheel + Python `ast`/`sqlglot` 降级） | **P2（第二批新增）** |

> **关键自主评估结论**：相较于盲目一次性上线全部 6 种格式，推荐**“P0 封装 PDF 基座 → P1 先落地 文本 + 结构化数据 + 图片（投资回报率最高、零重型新依赖或直接复用现有 CV/OCR 依赖）→ P2 落地 Markdown + 代码（引入轻量 parser / tree-sitter 离线 wheel）”**。这既能在最短周期内让保险/研发/运维用户受益（JSON/XML/CSV 核对 + 图片核对 + 文本核对），又能把离线包增量风险控制在最小。

### 3.3 通用内容对比与保险业务专项验证的关系设计 `[已确认设计原则]`

```text
                         ┌──────────────────────────────────────────────┐
                         │         CIVS 统一内容对比与验证平台           │
                         └──────────────────────┬───────────────────────┘
                 ┌──────────────────────────────┼──────────────────────────────┐
                 ▼                              ▼                              ▼
    ┌────────────────────────┐     ┌────────────────────────┐     ┌────────────────────────┐
    │   通用多格式对比中心    │     │   保险业务专项验证中心  │     │  治理、台账与运行中心   │
    ├────────────────────────┤     ├────────────────────────┤     ├────────────────────────┤
    │ • PDF 通用对比         │     │ • 电子保单专项核验      │     │ • 任务历史与验收台账    │
    │ • 图片对比 (+OCR)      │     │   (核心字段/附约/印章)  │     │ • 差异人工复核工作流    │
    │ • 文本对比 (TXT)       │     │ • 产品说明书专项核验    │     │ • 报告与证据包导出      │
    │ • Markdown 对比        │     │   (费率/条款/续表/公式) │     │ • 忽略规则与审计日志    │
    │ • 代码对比 (AST/SQL)   │     │ • 多源数据核验 & 跑批   │     │ • 引擎管理与运行诊断    │
    │ • 结构化数据对比       │     │   (Oracle/MySQL/S3)    │     │ • 用户权限/服务账号/AI  │
    │   (JSON/XML/YAML/CSV)  │     │ • 定时任务与邮件通知    │     │ • 帮助文档与格式指南    │
    └────────────────────────┘     └────────────────────────┘     └────────────────────────┘
                 └─────────────── 共享同一套底层引擎、证据协议、Fail-Closed 判定 ───────────────┘
```

- **不是“两套系统”，而是“一套底座 + 两种入口视图”**：
  - 保险专项验证复用了 PDF 引擎（及未来的 XML/JSON 结构化数据引擎），在其之上挂载**行业业务验证插件 (`DomainVerificationPlugin`)**、核心字段矩阵、多源拉取适配器、批次调度与合规报表；
  - 通用对比用户无需理解“保单号”“投保单号”“附约表”等业务概念，直接选文件/粘贴内容即可对比；
  - 保险核验用户从左侧导航“保险专项验证”或“多源核验/跑批”进入，直达原有全套高密度专业工作流，**零功能退化、零操作路径拉长**。

### 3.4 十大产品功能模块规划矩阵 `[目标设计草案]`

| 模块 | 目标用户 | 核心场景与功能边界 | 操作主流程 | 优先级 | 核心验收标准 |
|---|---|---|---|---|---|
| 1. 首页与统一工作台 | 全员 | 最近任务速览、拖拽/选择文件快速发起对比、待复核差异提醒、引擎健康摘要（非遥测日志堆砌） | 进站 → 拖入双文件/选模板 → 一键进入对比工作台 | P1 | 首屏无需滚动即可发起对比；3 秒内自动识别格式并推荐引擎 |
| 2. 新建对比任务 | 全员 | 支持“文件上传 / 文本粘贴 / 历史样本复用”；自动嗅探格式与编码；按格式展示差异化策略参数（容差、忽略项、OCR 开关等） | 选基准/目标源 → 自动匹配格式引擎 → 调整策略 → 启动任务 | P1 | 错配格式明确提示；支持单侧/双侧切换；上传前客户端校验大小与格式 |
| 3. 通用内容对比（6大查看器） | 业务/研发/测试/合规 | PDF / 图片 / 文本 / Markdown / 代码 / 结构化数据六大专业结果查看器 + 统一右侧差异导航与证据检查 | 浏览差异卡片 → 点击定位双侧锚点 → 切换视图模式 → 标记复核结论 | P0-P2 | 每类格式均有精准双侧锚点联动；遵循 Fail-Closed 覆盖率展示 |
| 4. 保险业务专项验证 | 保单核验员/合规/质检 | 保留完整电子保单与产品说明书核验：核心字段矩阵、附约表核对、签章/二维码/SM2验签、Matrix-Only AI 辅助复核 | 上传双版保单/说明书 → 自动运行专项策略 → 核查核心矩阵与文档差异 → 提交验收 | P0 | 与 `engine-v3.1-recovery-rc1` 判定结果 100% 等价；旧 API 兼容 |
| 5. 多源数据核验与批量任务 | 运维/核验主管 | Oracle/MySQL/S3 多源对账、手工时间窗 `[start, end)`、定时调度、批次监控、失败重跑、邮件通知（含可选源 JSON 附件） | 选数据源与时间窗 → 预检 → 跑批监控 → 查看批次差异项 → 导出/发送报告 | P0 | 完整保留现有批次隔离、分布式锁、源 PDF 只读与 Outbox 能力 |
| 6. 任务管理与历史记录 | 全员/管理员 | 全格式统一任务列表、多维筛选（格式/业务类型/判定/复核状态/时间）、重试/取消、验收台账与统计分析 | 筛选任务 → 回溯历史对比结果 → 查看审计链路或重新导出 | P1 | 支持跨格式统一检索；既有 `verification_records` 历史数据无缝可读 |
| 7. 差异审查与人工复核 | 核验员/复核员 | 单条差异状态流转（`未复核 / 确认差异 / 误报忽略 / 需升级`）、批注留痕、规则沉淀（加入忽略规则）、最终结论签发 | 逐条审查差异 → 填写复核说明 → 勾选忽略或确认 → 签发人工复核单 | P1 | 全流程记录操作人与时间戳至 `audit_logs`；不修改不可变原始证据 |
| 8. 报告与证据导出 | 核验员/审计员 | 导出统一格式 JSON 证据包、HTML/PDF 离线审阅报告、CSV 差异清单、批次汇总包（含可选源 JSON） | 选导出格式与脱敏级别 → 后端生成签名摘要报告 → 下载归档 | P1 | 导出包包含任务元数据、覆盖率账本、差异事件、锚点证据与复核结论 |
| 9. 系统管理、引擎管理与运行诊断 | 管理员/运维 | 用户与角色权限、服务账号、数据源与 SMTP 配置、AI 策略与调用观测、对比引擎注册状态/版本/资源配额、队列与子进程诊断 | 查看引擎健康与能力清单 → 调整并发/保留策略 → 触发诊断或清理 | P1 | 严格遵守 RBAC；仅展示真实后端运行状态，严禁 Mock 数据 |
| 10. 帮助与使用文档 | 全员 | 内置离线格式支持矩阵、对比模式说明、判定规则解读、快捷键速查与更新日志 | 侧边栏底部进入 → 按格式或场景检索指南 | P2 | 100% 离线可读，无外网跳转依赖 |

### 3.5 未来扩展能力架构预留边界 `[未来规划]`

以下能力**本阶段仅在协议与接口层预留扩展位，不提前实现业务逻辑**：
- **Office 文档对比 (`.docx` / `.xlsx` / `.pptx`)**：通过新增 `FormatAdapter` + `CompareEnginePlugin`（优先纯 Python `python-docx`/`openpyxl`/`python-pptx` 提取结构化 IR，而非强依赖 LibreOffice 重型转 PDF 导致离线包膨胀）。
- **跨格式内容对比（如 PDF vs Word / Markdown vs PDF / XML vs PDF 核心字段）**：依托 `LogicalDocumentIR`（段落、表格、KV 键值对通用中间表示）实现跨格式归一化后再对比。
- **文件夹与目录对比**：抽象 `CompareInput` 支持 `SINGLE_ARTIFACT | ARTIFACT_PAIR | DIRECTORY_MANIFEST`，底层先做路径/哈希树 diff，再按文件对扇出单文件引擎。
- **多版本文档对比 (N-way / Timeline)**：在任务模型中预留 `baseline_artifact_id` + `target_artifact_ids[]`（当前实现限制长度=1，未来扩展 N-way 矩阵对比）。
- **可编排业务规则验证引擎**：在 `DomainVerificationPlugin` 之后预留声明式规则包（如字段断言、数值容差表达式、合规条款必含校验）。
- **AI 语义分析与辅助复核**：统一约束在 L1 只读解释/聚类层（沿用 `ai_observability_store` 记录真实调用与 Token），**严禁绕过确定性引擎改写 `FAIL/INCOMPLETE` 结论**。

---

## 4. 目标系统架构及核心技术设计

### 4.1 架构模式评估与演进原则 `[已确认设计原则]`

采用**“统一对比平台 + 多专业对比引擎 + 可插拔格式适配器 + 行业业务验证插件 + 专业结果查看器”**的渐进式演进架构。结合当前代码现状评估，该模式高度合理，前提是避免“大一统重写”陷阱：

1. **包覆保护而非重写 PDF 引擎**：`backend/app/services/pdf_compare/`（28.5K LOC）与 `doc_policies/` 保持内部稳定，仅通过薄适配层 `PdfCompareEnginePlugin` 接入统一注册表。
2. **双轨兼容平滑迁移**：所有既有 `/api/v1/pdf-compare/*`、`/api/v1/batch/*`、`/api/v1/records/*` 端点及其响应字段保持向后兼容；新增统一多格式入口 `/api/v1/compare/*`，内部共用底层队列、调度、存储、安全与判定基础设施。
3. **两级隔离调度**：根据引擎的资源画像区分**轻量工作池**（纯文本、JSON/XML/YAML/CSV、Markdown、小代码文件，毫秒级响应，受内存与超时保护）与**重型隔离池**（PDF、大尺寸/OCR 图片、超大结构化文件，走现有 `spawn` 子进程 + Win32 Job / Linux cgroup + RSS 回收）。
4. **单向五层依赖不变式推广至全平台**：所有新增格式引擎均须遵守 `L5 Runtime → L4 Native Detection → L3 Normalized/Structural IR → L2 Deterministic Verdict & Coverage → L1 Presentation & Read-Only AI` 单向分层。

### 4.2 总体分层架构图 `[目标设计草案]`

```text
┌──────────────────────────────────────────────────────────────────────────────────────────┐
│                              前端展示层 (React 19 + TS + Vite)                            │
│  ┌──────────────────┐  ┌──────────────────────────────────────────────────────────────┐  │
│  │ 左侧可折叠主导航  │  │               统一工作台壳体 (5-Zone Shell)                   │  │
│  │ • 工作台/新建    │  │  [顶部任务控制条]                                             │  │
│  │ • 通用对比(6类)  │  │  [中区: 查看器注册中心 ViewerRegistry]  [右区: 统一差异检视器] │  │
│  │ • 保险专项核验   │  │   ├─ PdfDualViewer (复用增强)           ├─ 搜索/分类/噪音过滤 │  │
│  │ • 多源跑批       │  │   ├─ ImageDiffViewer (滑块/叠层/热力/OCR)├─ 统一 DiffCard 列表 │  │
│  │ • 台账与历史     │  │   ├─ TextDiffViewer (分栏/行内/折叠)    ├─ 锚点跳转 & 证据面板 │  │
│  │ • 系统与诊断     │  │   ├─ MarkdownDiffViewer (源码/大纲/渲染) ├─ 人工复核 & 批注    │  │
│  │                  │  │   ├─ CodeDiffViewer (分栏/AST结构树)    └─ 覆盖率 & AI观测(折叠)│  │
│  │                  │  │   └─ StructuredDataViewer (树/表/路径)                        │  │
│  └──────────────────┘  └──────────────────────────────────────────────────────────────┘  │
└────────────────────────────────────────────┬─────────────────────────────────────────────┘
                                             │ REST JSON (Cookie + CSRF / Bearer SA)
┌────────────────────────────────────────────▼─────────────────────────────────────────────┐
│                        统一 API 网关与安全中间件层 (FastAPI + ASGI)                        │
│  StreamingUploadLimitMiddleware │ RbacCsrfMiddleware │ RequestId & Audit │ RateLimiter   │
│  ┌────────────────────────────────────┐   ┌───────────────────────────────────────────┐  │
│  │ 新增统一入口 /api/v1/compare/*     │   │ 既有兼容入口 (100% 保留)                   │  │
│  │ • /formats /engines (能力声明)     │   │ • /api/v1/pdf-compare/* (代理到统一核心)   │  │
│  │ • /tasks (创建/查询/取消/重试)     │   │ • /api/v1/batch/* (多源核验与跑批)         │  │
│  │ • /tasks/{id}/evidences (分页证据) │   │ • /api/v1/records/* (验收台账)             │  │
│  │ • /tasks/{id}/review (人工复核)    │   │ • /api/v1/analytics|governance|settings/*  │  │
│  │ • /tasks/{id}/export (报告导出)    │   └───────────────────────────────────────────┘  │
│  └────────────────────────────────────┘                                                  │
└────────────────────────────────────────────┬─────────────────────────────────────────────┘
                                             │
┌────────────────────────────────────────────▼─────────────────────────────────────────────┐
│                            公共对比平台核心层 (Platform Core)                             │
│  ┌──────────────────┐  ┌──────────────────┐  ┌──────────────────┐  ┌──────────────────┐  │
│  │ FormatDetector   │  │ EngineRegistry   │  │ TaskOrchestrator │  │ Verdict & Review │  │
│  │ • Magic/MIME嗅探 │  │ • 引擎发现/注册  │  │ • 统一状态机     │  │ • Fail-Closed    │  │
│  │ • 编码/BOM检测   │  │ • 能力声明校验   │  │ • 租约/取消/去重 │  │ • 10+通道覆盖率  │  │
│  │ • 安全预检(XXE/  │  │ • 策略参数Schema │  │ • 分级调度器:    │  │ • 人工复核闭环   │  │
│  │   炸弹/尺寸限流) │  │ • 格式→引擎路由  │  │   Light / Heavy  │  │ • 报告证据导出   │  │
│  └────────┬─────────┘  └────────┬─────────┘  └────────┬─────────┘  └────────┬─────────┘  │
└───────────┼─────────────────────┼─────────────────────┼─────────────────────┼────────────┘
            │                     ▼                     │                     ▲
┌───────────▼───────────────────────────────────────────▼─────────────────────┴────────────┐
│                    可插拔专业对比引擎层 (CompareEnginePlugin Registry)                     │
│  ┌──────────────┐ ┌──────────────┐ ┌──────────────┐ ┌──────────────┐ ┌────────────────┐  │
│  │ PDF Engine   │ │ Image Engine │ │ Text Engine  │ │ Markdown Eng │ │ Code / Struct  │  │
│  │ (封装 v3.1   │ │ OpenCV/SSIM/ │ │ Myers/Patien │ │ CommonMark + │ │ tree-sitter/AST│  │
│  │ 28.5K LOC)   │ │ DeltaE/OCR   │ │ ce/编码标准化│ │ GFM AST+渲染 │ │ JSON/XML/YAML/ │  │
│  │              │ │ (复用CV/OCR) │ │              │ │              │ │ CSV 语义结构   │  │
│  └──────┬───────┘ └──────────────┘ └──────────────┘ └──────────────┘ └────────────────┘  │
│         │  可选挂载                                                                       │
│  ┌──────▼─────────────────────────────────────────────────────────────────────────────┐  │
│  │ 行业业务验证插件层 (DomainVerificationPlugin): policy_contract │ product_manual │... │  │
│  │ 只读 AI 辅助层 (L1): model_scene.review_matrix() │ llm_triage (严格受护栏约束)       │  │
│  └────────────────────────────────────────────────────────────────────────────────────┘  │
└────────────────────────────────────────────┬─────────────────────────────────────────────┘
                                             │
┌────────────────────────────────────────────▼─────────────────────────────────────────────┐
│                   基础设施与持久化层 (全部复用现有生产级治理底座)                          │
│  execution_governance + win_job_governance │ MySQL/SQLite (Alembic) │ EvidenceStore/FS   │
│  DistributedLock │ NotificationOutbox │ AuditLogs │ LegalHolds │ FileCleanup │ AI Obs    │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```

### 4.3 核心抽象契约与接口设计 `[目标设计草案]`

#### 4.3.1 文件识别、校验与格式适配器 (`FormatAdapter`)

1. **三层安全识别链**：
   - **L1 字节与魔数嗅探**：不信任文件扩展名与客户端 `Content-Type`，读取前 8KB 检查魔数（`%PDF`、PNG/JPEG/BMP/TIFF/WebP header、UTF-8/UTF-16 BOM、二进制空字节比率、XML 声明等）。
   - **L2 结构与安全预检**：
     - 图片：校验分辨率上限与像素总量（防 Decompression Bomb，如 `Pillow.Image.MAX_IMAGE_PIXELS` 硬上限）；
     - XML：强制使用 `defusedxml` / 禁用 `resolve_entities` 与外部 DTD（防 XXE 与 Billion Laughs）；
     - YAML：强制 `yaml.safe_load` + 别名锚点深度/展开比例限制（防 YAML 炸弹）；
     - JSON/CSV：嵌套深度与列/行上限保护；
     - PDF：沿用现有 `%PDF` 校验与 `COMPARE_MAX_PAGES=300` 保护。
   - **L3 文本编码检测**：对文本/Markdown/代码/结构化格式依次探测 BOM → UTF-8 严格解码 → `charset-normalizer`（离线轮子）/ GB18030 / GBK 兜底；若编码不明确或发生替换字符 `U+FFFD`，记录到 `CoverageLedger` 并触发 Fail-Closed 降级提醒（`REVIEW_REQUIRED` / `INCOMPLETE`），绝不静默丢字。

#### 4.3.2 对比引擎注册、发现与能力声明 (`CompareEnginePlugin`)

```python
@dataclass(frozen=True)
class EngineCapability:
    engine_id: str                        # e.g. "pdf_v31", "image_v1", "text_v1", "markdown_v1", "code_v1", "structured_v1"
    engine_version: str                   # e.g. "engine-v3.1-recovery-rc1", "image-v1.0.0"
    format_family: str                    # "pdf" | "image" | "text" | "markdown" | "code" | "structured"
    supported_extensions: tuple[str, ...] # (".json", ".xml", ".yaml", ".yml", ".csv", ".tsv")
    supported_mime_types: tuple[str, ...]
    execution_profile: str                # "LIGHT_INLINE" | "LIGHT_WORKER" | "HEAVY_ISOLATED_SUBPROCESS"
    max_file_bytes: int                   # 格式级文件大小上限
    default_timeout_seconds: int
    supported_modes: tuple[str, ...]      # e.g. ("strict", "semantic", "visual_only", "ast_aware")
    coverage_channels: tuple[str, ...]    # 该引擎声明的覆盖率校验通道
    supports_inline_text_input: bool      # 是否允许直接粘贴文本对比（无需上传文件）
    supports_domain_plugins: tuple[str, ...] # 允许挂载的业务验证插件，如 ("policy_contract", "product_manual")
    options_json_schema: dict[str, Any]   # 动态策略参数 JSON Schema，供前端自动渲染与校验
```

**引擎注册与路由规则**：
- 启动时由 `EngineRegistry` 显式注册（拒绝动态 `importlib` 执行任意外部路径代码，确保内网安全可审计）。
- 路由流程：`双侧 ArtifactDescriptor` → 校验双侧 `format_family` 兼容性（如 `.yml` 与 `.yaml` 允许互通，`.json` 与 `.pdf` 在当前阶段拒绝并提示跨格式能力未开启）→ 按 `requested_engine_id` 或默认策略匹配引擎 → 校验 `options` 是否符合 `options_json_schema`。

#### 4.3.3 统一对比任务状态机与调度分层

```text
[PENDING] ──(校验失败/超限)──► [FAILED (VALIDATION_ERROR)]
    │
    ▼ (获取租约 + 排队通过)
[PREFLIGHT] ──(嗅探/解码/安全预检)──► [RUNNING] ──(取消请求)──► [CANCELLED]
                                          │
                 ┌────────────────────────┼────────────────────────┐
                 ▼ (超时/OOM/崩溃)         ▼ (执行完成)             ▼ (核心通道未检/解析异常)
         [FAILED (ENGINE_ERROR)]    [EVALUATING_VERDICT]     [COMPLETED (INCOMPLETE)]
                                          │
                                          ▼ (Fail-Closed 判定 + 证据落盘)
                                [COMPLETED (PASS / REVIEW_REQUIRED / FAIL / INCOMPLETE)]
```

- **两级执行通道设计**：
  - `HEAVY_ISOLATED_SUBPROCESS`（PDF、图片 OCR/大分辨率图像、大体积 XML/CSV > 10MB）：沿用现有 `spawn` 独立子进程 + 温进程池复用 + `win_job_governance` / Linux 内存与超时强杀。
  - `LIGHT_WORKER`（普通 TXT、Markdown、代码、中小 JSON/XML/YAML/CSV）：采用独立轻量进程池（不含 PyMuPDF/OCR 大内存模型，单进程常驻 RSS < 80MB），保留硬超时（默认 30s）与内存上限，实现百毫秒级响应且不挤占 PDF 槽位。

#### 4.3.4 统一 API 路由规划（双轨兼容） `[目标设计草案]`

| 端点 | 方法 | 职责 | 权限 |
|---|---|---|---|
| `/api/v1/compare/capabilities` | `GET` | 返回已注册引擎清单、支持格式、策略参数 Schema 与运行配额 | 已登录用户 |
| `/api/v1/compare/detect` | `POST` | 预检上传文件或粘贴片段的格式、编码、语言与推荐引擎 | 已登录用户 |
| `/api/v1/compare/tasks` | `POST` | 创建多格式对比任务（支持 `multipart/form-data` 文件上传或 `application/json` 文本粘贴） | `operator+` |
| `/api/v1/compare/tasks` | `GET` | 统一历史任务列表（支持按 `format_family`、`domain_plugin`、`verdict`、`review_status` 分页查询） | 已登录用户 |
| `/api/v1/compare/tasks/{task_id}` | `GET` | 获取任务状态、覆盖率账本、`diffCards[]`、`differenceEvents[]`、判定结论与统计摘要 | 已登录用户 |
| `/api/v1/compare/tasks/{task_id}/evidences` | `GET` | 分页拉取不可变底层 `rawEvidences[]` | 已登录用户 |
| `/api/v1/compare/tasks/{task_id}/artifacts/{side}` | `GET` | 安全获取基准/目标预览内容（PDF 流、图像缩略/差分图、分页文本片段、安全渲染 AST） | 已登录用户 |
| `/api/v1/compare/tasks/{task_id}/cancel` | `POST` | 跨副本协作式/强杀取消任务 | `operator+` |
| `/api/v1/compare/tasks/{task_id}/reviews` | `POST/GET` | 提交或查询单条差异/整体任务的人工复核结论与批注 | `operator+` |
| `/api/v1/compare/tasks/{task_id}/export` | `POST` | 导出 JSON 证据包 / HTML 离线报告 / CSV 差异表 | 已登录用户 |
| `/api/v1/pdf-compare/*` | 全部现有方法 | **100% 保留为向后兼容适配层**，内部读写统一任务核心或保持既有契约，确保保险与批次调用零中断 | 维持原权限矩阵 |

---

## 5. 各专业对比引擎技术方案

所有 6 个专业引擎均严格输出第 6 节定义的**统一四层差异与证据协议**，并声明各自的 `CoverageLedger` 通道与 Fail-Closed 触发条件。

### 5.1 PDF 对比引擎 (`pdf_v31`) — 保护、封装与协议对齐 `[已确认设计原则]`

- **演进策略**：**零重写现有算法**。完整保留 `backend/app/services/pdf_compare/`（33 模块）与 `doc_policies/`（`policy_contract`、`product_manual`、`generic_doc`）。
- **薄封装设计**：新增 `backend/app/services/compare_engines/pdf_engine.py` 实现 `CompareEnginePlugin`：
  - 将现有 10 通道 `InspectionLedger` 直接映射为统一 `CoverageLedger`；
  - 将现有 `rawEvidences` / `diffs` / `differenceEvents` / `diffCards` 转换为统一协议（`anchor.kind = "pdf_bbox"`，保留 `oldCharBBoxes`/`newCharBBoxes`）；
  - 将 `policy_contract` / `product_manual` 注册为 `DomainVerificationPlugin`，挂接在 `pdf_v31` 之后输出 `coreChecks` 与 `finalVerdict`。
- **关键不变量守护**：`use_layout=False`、`_PDFIUM_LOCK`、`native_roi_fast` 门控、SM2/SM3 验签诚实性、Matrix-Only AI 护栏全部保持原状。

### 5.2 图片对比引擎 (`image_v1`) — 复用现有 CV/OCR 资产 `[目标设计草案]`

- **支持格式**：PNG、JPEG、BMP、TIFF（含多帧 TIFF 首页/逐帧检测）、WebP。
- **核心流水线（5 阶段）**：
  1. **元数据与画布预检 (`channel: metadata`)**：解析分辨率、通道数（RGB/RGBA/CMYK/Gray）、位深、DPI、EXIF 方向（自动按 EXIF Orientation 校正后再对比，并记录方向差异）、ICC 色彩配置与 SHA-256（完全一致则零误报快速 `PASS`）。
  2. **几何对齐与透明通道合成 (`channel: geometry`)**：对含 Alpha 通道图像统一在标准白底/棋盘底合成（避免透明区域 RGB 垃圾值误报）；支持三种对齐模式：`exact`（严格像素对齐）、`resize_check`（记录缩放/裁剪比例差异）、`feature_align`（直接复用 `visual.py` 已有 ORB + ECC 仿射配准，校正扫描件轻微平移/旋转）。
  3. **多维度视觉差异检测 (`channel: visual_pixel`, `channel: visual_color`)**：
     - **结构相似度 (SSIM)**：计算全局与局部窗口 SSIM 残差图，对轻微 JPEG 压缩噪点可控降噪（支持预设阈值：`strict` 像素零容忍 / `standard` 抗压缩 / `relaxed` 扫描件容差）；
     - **色彩空间差异 (CIELAB $\Delta E$)**：识别肉眼可见的色偏、印章褪色、高亮色块变化；
     - **连通域聚簇与外接框**：通过形态学闭运算 + 连通域提取生成局部变化 `image_bbox` 列表，计算每块区域占比、平均 $\Delta E$、最小 SSIM，并生成透明热力差分图（`diff_heatmap.png`）与局部裁剪证据图。
  4. **可选本地 OCR 文本层对比 (`channel: ocr_text`)**：默认对“视觉有显著差异区域”或用户显式开启“图文双检”时，调用现有本地 `RapidOCR` / `PaddleOCR` 抽取双侧文字框，经 `text_diff` 比对文字增删改，并将图像区域差异与 OCR 文字差异在 L2 融合为同一 `DifferenceEvent`（例如“印章下方日期从 2026-01-01 变更为 2026-02-01”）。
  5. **Fail-Closed 门禁**：图像损坏/解码失败、多帧 TIFF 超页数上限、像素数超安全阈值、OCR 开启但运行时异常或全低置信度 → 强制 `INCOMPLETE` / `REVIEW_REQUIRED`，严禁返回 `PASS`。

### 5.3 纯文本对比引擎 (`text_v1`) `[目标设计草案]`

- **支持格式**：`.txt`、`.log`、`.ini`、`.conf`、直接粘贴纯文本。
- **核心流水线**：
  1. **编码与行尾诊断 (`channel: encoding`)**：检测编码（UTF-8 / UTF-8-BOM / UTF-16 / GB18030 / GBK / ASCII）、BOM 差异、行尾符（`CRLF` / `LF` / `CR` / 混合行尾）。即使开启“忽略行尾”，也作为 `informational` 信息记录在元数据中，确保可追溯。
  2. **可控归一化层**：支持独立开关——忽略行尾差异、忽略行尾空白、忽略全部空白变化、忽略大小写、忽略空行、Unicode NFC 规范化。**重要护栏**：默认关闭“忽略大小写/全部空白”，且所有归一化规则写入结果审计元数据。
  3. **多粒度对比算法 (`channel: text_lines`, `channel: text_inline`)**：
     - **行级对齐**：优先采用 **Patience Diff / Histogram Diff**（相较标准 Myers 对重复空行、重复分隔线、大段移位更符合人类阅读直觉），对超大文件（>5 万行）采用分块锚点 + Myers 保护内存与耗时；
     - **块移动检测**：识别整段粘贴/上下移动（标记 `MOVED` 而非孤立 `DELETED + ADDED`）；
     - **行内字符/词级精确定位**：对配对修改行，按中文单字/英文单词/数字独立分词（**数字与符号不可拆断**，如 `10,000.50` 作为整体 token），生成精确 `char_range` 内联高亮；
     - **段落级模式**：支持按空行切分自然段，适合公文、条款等自动换行文本。
  4. **Fail-Closed 门禁**：检测到不可解码字节（存在替换符）、文件被截断或包含大量控制字符/疑似二进制文件 → 强制 `INCOMPLETE` / `REVIEW_REQUIRED`。

### 5.4 Markdown 对比引擎 (`markdown_v1`) `[目标设计草案]`

- **支持格式**：`.md`、`.markdown`、`.mdx`（按基础 Markdown 降级处理并声明）。
- **核心设计：三视图联动（源码 + AST 结构 + 安全渲染）**：
  1. **源码层 (`channel: md_source`)**：复用 `text_v1` 行级与行内 diff，完整保留原始语法字符变更。
  2. **文档结构 AST 层 (`channel: md_ast`)**：采用纯 Python 离线库 `markdown-it-py`（含 `mdit-py-plugins` 支持 GFM 表格、任务列表、删除线、脚注、Frontmatter）构建文档语义树：
     - **标题大纲与章节路径匹配**：按标题层级路径（如 `H1: 产品说明 > H2: 费率表`）对齐章节，区分“标题重命名”“章节移动”“正文修改”；
     - **Markdown 表格结构对比**：将 GFM 表格解析为行列矩阵，按表头列对齐 + 单元格级 diff，避免因为一列宽度空格调整触发整张表源码标红；
     - **代码块 / 链接 / 图片 / 任务项**：提取围栏语言与内容、链接 URL vs 链接文本、图片 `alt` vs `src`、`- [ ]` vs `- [x]` 勾选变更；
     - **纯格式噪音分级**：如 `*item` 改 `- item`、强调符 `**` 改 `__`、表格竖线对齐空格变化自动归类为 `noiseTier = "informational"`（不删除，可折叠）。
  3. **渲染预览层 (`channel: md_render`)**：后端输出经严格白名单清洗（`nh3` / DOMPurify 离线净化，**禁止 `<script>`、内联事件、`javascript:`、外部 `http(s)://` 图片/字体自动加载**）的 HTML 结构片段及块级 `data-block-id` 锚点，供前端左右同步滚动预览与视觉差异高亮。

### 5.5 代码对比引擎 (`code_v1`) `[目标设计草案]`

- **支持格式**：Python (`.py`)、Java (`.java`)、JavaScript (`.js`/`.mjs`)、TypeScript (`.ts`/`.tsx`)、SQL (`.sql`)，并预留可扩展语法注册位。
- **核心设计：三层分层对比（源码文本 + 词法 Token + AST 语法结构）**：
  1. **文本与词法层 (`channel: code_text`, `channel: code_tokens`)**：
     - 保留完整行级/字符级源码 diff；
     - 基于词法 Token 流区分**空白/缩进变更、注释变更、纯格式重排**与**可执行代码变更**（归入不同 `noiseTier`，绝不静默丢弃注释或字符串内的变更）。
  2. **AST 结构层 (`channel: code_ast`)**：
     - **通用多语言解析**：采用 `tree-sitter` 及其对应语言预编译离线 wheel（`tree-sitter-python`、`tree-sitter-java`、`tree-sitter-javascript`、`tree-sitter-typescript`、`tree-sitter-sql`）；
     - **零外部依赖/专项增强双保险**：
       - Python 辅以标准库 `ast` 精确提取函数签名、装饰器、默认值、类继承与导入变化；
       - SQL 辅以纯 Python `sqlglot`（无 C 扩展，离线零编译风险）解析 DDL/DML/查询子句（表名、字段列表、`WHERE` 过滤条件、`JOIN` 类型、聚合逻辑、数值/常量变更），这对保险数据核验与报表 SQL 审计价值极高。
     - **符号级匹配**：按 `module > class > method/function` 符号路径对齐，精准识别函数重命名、参数增删、方法移动、访问修饰符变化（如 Java `public` → `private`）、SQL 过滤条件变化，并将大段代码移动与内部修改解耦展示。
  3. **Fail-Closed 门禁**：当源码存在语法错误导致 AST 出现 `ERROR` 节点或解析器不支持该方言时，自动记录未覆盖语法区并将 `code_ast` 通道标记为 `DEGRADED`，回退到文本+Token 对比且强制结论至少为 `REVIEW_REQUIRED`（有差异时为 `FAIL`），绝不假装 AST 比对完整通过。

### 5.6 结构化数据对比引擎 (`structured_v1`) `[目标设计草案]`

- **支持格式**：JSON (`.json`)、XML (`.xml`)、YAML (`.yaml`/`.yml`)、CSV / TSV (`.csv`/`.tsv`)。
- **核心能力矩阵**：

| 子格式 | 解析与安全策略 | 核心结构对比算法 | 关键可配置参数 | 锚点定位格式 |
|---|---|---|---|---|
| **JSON** | 标准库 `json` + 严格重复键检测（`object_pairs_hook` 拦截静默覆盖）+ 递归深度上限 | 递归路径树对齐；严格区分类型变更（`100` vs `"100"`、`null` vs `""`、`true` vs `"true"`）；数组支持三种策略：`index`（按序）、`key_field`（指定主键如 `id`/`policyNo`/`code` 对齐）、`lcs`（结构相似度匹配）；支持大数值精度保持（`Decimal` 模式） | 忽略键顺序（默认开）、数组匹配主键、数值容差、忽略路径列表（JSONPath） | `json_path`（如 `$.riders[code=R01].sumInsured`）+ 源码行号映射 |
| **XML** | `defusedxml` + `lxml.etree`（禁用 DTD/实体/网络访问，强制 `resolve_entities=False, no_network=True`） | Canonical 树比对：严格区分元素标签、命名空间 URI（非仅前缀）、属性字典、文本内容与 `tail` 文本、CDATA、注释/处理指令；支持按子元素特征键（如 `id`/`@code`）匹配同级重复节点 | 忽略属性顺序（默认开）、忽略注释、忽略纯空白缩进、指定同级匹配键、命名空间严格模式 | `xpath`（如 `/Policy/Riders/Rider[@code='R01']/Amount`）+ 源码行号 |
| **YAML** | `ruamel.yaml`（`typ='safe'` 或保留行号的只读加载器）或 `PyYAML` `SafeLoader`；限制别名展开倍率 | 支持多文档流（`---` 分隔，按文档索引对齐）；保留行号用于源码定位；其余结构对比复用 JSON 树引擎（含类型、锚点展开后语义值比对） | 多文档对齐模式、忽略键顺序、类型严格模式、忽略路径 | `json_path` + `doc_index` + 源码行号 |
| **CSV / TSV** | 编码探测 + 分隔符/引号嗅探（支持手工覆盖）；校验每行列数一致性 | 表头列对齐（识别列新增/删除/重排而非整行错位）；行对齐支持三种模式：`row_index`（按行号）、`primary_key`（按一列或多列主键对齐，适合对账明细）、`auto_key`（按唯一候选列提示）；单元格对比支持数值归一化与精度容差、空值等价策略 | 分隔符、是否有表头、主键列、忽略列顺序、数值容差、忽略大小写 | `table_cell`（`row_key / row_index + col_name`）+ 原始行号 |

- **大文件保护与 Fail-Closed**：单文件 JSON/XML/YAML > 20MB 或 CSV > 20 万行自动路由到 `HEAVY_ISOLATED_SUBPROCESS` 或流式分块对比；若存在重复 JSON 键、XML 非法实体、CSV 行列数错乱截断，必须显式写入 `CoverageLedger` 的异常记录，严禁静默跳过。

---

## 6. 统一差异结果、证据及判定协议

本节将现有 PDF v3.1 已经验证成功的四层表达协议与 `coverage-contract-v3.1` **泛化为全平台多格式统一协议 (`unified-diff-protocol-v1.0`)**，确保 PDF 零损失映射，其余 5 类格式开箱即获得同等审级与可追溯能力。

### 6.1 四层递进表达模型 `[目标设计草案]`

```text
Layer 1: DetectionEvidence (不可变底层证据，分页存储/拉取)
   ├── 永不删除、永不覆盖，记录检测器原始输出、坐标/路径、置信度与裁剪资源引用
   ▼ (确定性归一化)
Layer 2: AtomicDifference (原子级差异项，兼容旧版 diffs[])
   ├── 每一条具体变更的标准化原子记录（增/删/改/移/类型变/视觉变/格式变）
   ▼ (确定性根因融合，严禁无边界合并与静默吞并)
Layer 3: DifferenceEvent (根因差异事件，differenceEvents[])
   ├── 将同一变更的多通道证据关联聚合（例如：图片局部视觉差 + OCR 文字差；源码行变 + AST 签名变）
   ▼ (只读呈现与分层降噪)
Layer 4: DiffCard (前端统一消费卡片，diffCards[])
   └── 面向审阅者的可读标题、双侧摘要、5级 noiseTier、跳转锚点、人工复核状态
```

### 6.2 统一锚点协议 (`UnifiedAnchor`) `[目标设计草案]`

不同格式的“定位坐标”通过判别联合类型 (`kind`) 统一建模，前端差异列表无需关心底层细节，只需将 `anchor` 交给对应查看器执行 `scrollToAnchor(anchor)`：

```typescript
export type UnifiedAnchor =
  | {
      kind: 'pdf_bbox';
      page: number;                    // 1-based 页码
      bbox: [number, number, number, number]; // 归一化或 PDF 点坐标 [x0, y0, x1, y1]
      charBBoxes?: Array<[number, number, number, number]>;
      tableCell?: { tableIndex: number; row: number; col: number };
    }
  | {
      kind: 'image_bbox';
      frameIndex: number;              // 0-based（支持多帧 TIFF，普通图为 0）
      bbox: [number, number, number, number]; // 归一化坐标 [x0, y0, x1, y1] in [0, 1]
      pixelBBox?: [number, number, number, number];
      ocrText?: string;
    }
  | {
      kind: 'text_range';
      startLine: number;               // 1-based
      endLine: number;
      startCol?: number;
      endCol?: number;
      inlineSpans?: Array<{ start: number; end: number; op: 'del' | 'ins' | 'eq' }>;
    }
  | {
      kind: 'markdown_node';
      blockId: string;                 // 渲染预览区 DOM data-block-id
      headingPath: string[];           // ["第1章", "1.2 费率说明"]
      nodeType: 'heading' | 'paragraph' | 'table' | 'code' | 'list' | 'link' | 'image';
      sourceRange: { startLine: number; endLine: number };
      tableCell?: { row: number; col: number };
    }
  | {
      kind: 'code_symbol';
      language: string;
      symbolPath: string;              // e.g. "PolicyService.calculatePremium" / "SELECT#2.WHERE"
      astNodeType: string;             // e.g. "function_definition" | "where_clause"
      sourceRange: { startLine: number; endLine: number; startCol: number; endCol: number };
    }
  | {
      kind: 'structured_path';
      subFormat: 'json' | 'xml' | 'yaml' | 'csv';
      path: string;                    // JSONPath / XPath / "row[key=P001].col[premium]"
      docIndex?: number;               // YAML 多文档序号
      rowIndex?: number;               // CSV 行号
      columnName?: string;             // CSV 列名
      sourceRange?: { startLine: number; endLine: number }; // 可选反查源码行号
    };
```

### 6.3 统一差异事件、覆盖率账本与判定契约 `[目标设计草案]`

```typescript
export type VerdictStatus = 'PASS' | 'REVIEW_REQUIRED' | 'INCOMPLETE' | 'FAIL';
export type NoiseTier = 'critical' | 'substantive' | 'review' | 'informational' | 'noise';
export type ReviewDecision = 'pending' | 'confirmed_diff' | 'accepted_ignore' | 'escalated';

export interface UnifiedDiffCard {
  cardId: string;
  eventId: string;
  formatFamily: 'pdf' | 'image' | 'text' | 'markdown' | 'code' | 'structured';
  category: string;                    // 统一主分类: text | structure | table | visual | semantic | metadata | integrity
  changeType: 'added' | 'removed' | 'modified' | 'moved' | 'type_changed' | 'visual_changed' | 'uninspected';
  severity: 'critical' | 'high' | 'medium' | 'low' | 'info';
  noiseTier: NoiseTier;
  title: string;                       // 人类可读摘要（严禁出现双侧皆空且无锚点的幽灵卡片）
  summary: string;
  oldPreview?: string;
  newPreview?: string;
  oldAnchor?: UnifiedAnchor;
  newAnchor?: UnifiedAnchor;
  evidenceIds: string[];               // 反向索引不可变 DetectionEvidence
  evidenceAssetUrls?: { oldCropUrl?: string; newCropUrl?: string; diffOverlayUrl?: string };
  reviewState: {
    decision: ReviewDecision;
    reviewer?: string;
    reviewedAt?: string;
    comment?: string;
  };
}

export interface UnifiedCoverageLedger {
  contractVersion: string;             // "coverage-contract-v3.1" (PDF) / "unified-coverage-v1.0"
  complete: boolean;                   // 仅当全部必填通道 inspected 且无 fail-closed 降级项时为 true
  channels: Record<string, {
    status: 'inspected' | 'skipped_by_policy' | 'degraded' | 'failed' | 'not_applicable';
    inspectedUnits: number;
    totalUnits: number;
    reason?: string;
  }>;
  uninspectedRegions: Array<{
    channel: string;
    reasonCode: string;
    description: string;
    anchor?: UnifiedAnchor;
  }>;
}

export interface UnifiedCompareResult {
  schemaVersion: 'unified-diff-protocol-v1.0';
  taskId: string;
  formatFamily: string;
  engineId: string;
  engineVersion: string;
  baselineArtifact: ArtifactDescriptor;
  targetArtifact: ArtifactDescriptor;
  verdict: {
    documentVerdict: VerdictStatus;
    domainVerdict?: VerdictStatus;     // 保险专项核验等业务插件输出
    finalVerdict: VerdictStatus;       // 严格遵从 FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS
    consistencyLabel: '一致' | '不一致' | '需复核' | '无法判定';
    alertLevel: 'NONE' | 'P2' | 'P1';
    reasons: string[];
  };
  coverage: UnifiedCoverageLedger;
  summary: {
    totalCards: number;
    byNoiseTier: Record<NoiseTier, number>;
    byCategory: Record<string, number>;
    reviewedCount: number;
  };
  diffCards: UnifiedDiffCard[];
  differenceEvents: Record<string, unknown>[];
  domainResult?: {                     // 可选：保险保单/说明书核心字段矩阵等
    pluginId: string;
    coreChecks?: unknown[];
    aiReview?: unknown;
  };
  diagnostics: {
    durationMs: number;
    executionProfile: string;
    optionsSnapshot: Record<string, unknown>;
  };
}
```

**全平台统一的 Fail-Closed 铁律**：
1. 任意格式发生解析错误、编码乱码/替换符、受限跳过（超页数/超行数/超像素）、语法树 ERROR 降级、OCR 异常、安全拦截或通道失败时，**`verdict.finalVerdict` 绝不可为 `PASS`（“一致”）**，必须输出 `INCOMPLETE`（“无法判定”）或 `REVIEW_REQUIRED`（“需复核”），并在 `coverage.uninspectedRegions` 中明示未检范围。
2. 人工复核标记（`accepted_ignore`）仅改变**人工审查态与业务签发状态**，**绝不篡改原始检测结果、原始 `DetectionEvidence` 与覆盖率账本**。
3. 严禁渲染“双侧文本皆空且无任何锚点”的幽灵卡片；纯视觉、空白页或结构变更必须生成明确的人类可读 `title`/`summary`。

---

## 7. 前端信息架构及 UI/UX 设计

### 7.1 设计原则与既有视觉资产继承 `[已确认设计原则]`

结合当前 `DESIGN.md`（Cut-Glass 冷白主画布 + 纯蓝 `#2563eb` 语义主色 + 樱桃红 `#D2042D` 品牌点缀 + `0px` 面板圆角 + `8×8px` 面板角标 + `2px–4px` 控件圆角 + 自托管字体）与 `u1DesignGovernance.test.ts` 自动化门禁，本次 UI/UX 重构采取**“布局框架升维，视觉基因延续”**策略：
- **延续的资产**：冷白/浅灰高对比工作台配色、高清晰度语义状态色（一致绿 / 需复核琥珀 / 不一致红 / 无法判定深灰）、Cut-Glass 锐利边框与角标语言、无冗余装饰动画、纯净一致性判定文案（杜绝“严禁上线·致命”等发布阻断黑话）、默认折叠 JSON 原始结果与 AI 调用观测面板。
- **突破的限制**：
  1. **废除固定 3 列顶部主导航栏，升级为「左侧可折叠导航栏」**：解决主入口从 5 个扩展至“通用多格式对比 + 保险专项核验 + 多源跑批 + 台账 + 诊断”后的顶栏拥挤问题，并彻底释放垂直视口高度；
  2. **废除全页 `max-w-[1280px]` 居中纵向长滚，升级为「全宽自适应五区专业工作台」**：充分利用 1440px–2560px 桌面显示器宽度，对比视口占主屏 65%–72% 宽度，右侧可调宽检视面板占 28%–35%，实现**“左看原文、右审差异、同屏复核、零大幅上下滚动”**；
  3. **组件解耦与真路由/轻量状态管理**：引入轻量路由（如 `react-router` 或结构化路由表 + 懒加载按格式拆分 chunk）与轻量状态管理（如 `zustand`），拆解 2,109 LOC 的 `App.tsx` 与 4 个 1600–2400 LOC 巨石组件。

### 7.2 新信息架构（IA）与左侧可折叠导航设计 `[目标设计草案]`

**左侧导航栏规格**：
- **展开态宽度**：`240px`（展示品牌标识 + 分组标题 + 图标 + 中文名称 + 徽标数量）；
- **收起态宽度**：`64px`（仅图标栏 + Hover 浮层文字提示 + 快捷键提示，在对比查看器全屏专注模式下默认建议一键折叠或支持快捷键 `[` 切换）；
- **中屏/窄屏 (<1024px)**：自动收起为滑出抽屉，保证对比内容区可用。

**导航树结构与路由映射**：

```text
CIVS • 瑞智核芯 (可点击折叠 240px <-> 64px)
├── [工作台]
│   ├── 首页与快速开始            /
│   └── 新建对比任务              /compare/new
├── [通用内容对比]
│   ├── PDF 文档对比              /compare/pdf        (兼容重定向 /workbench)
│   ├── 图片对比                  /compare/image
│   ├── 纯文本对比                /compare/text
│   ├── Markdown 对比             /compare/markdown
│   ├── 代码对比                  /compare/code
│   └── 结构化数据对比            /compare/structured (JSON/XML/YAML/CSV)
├── [保险业务专项]
│   ├── 保单与说明书核验          /insurance/verify   (直达核心字段矩阵+双版核验)
│   └── 多源核验与批量任务        /insurance/batch    (兼容重定向 /batch)
├── [审阅与归档]
│   ├── 任务历史与验收台账        /records            (兼容现有 /records)
│   └── 统计分析                  /analytics
└── [底部固定区]
    ├── 系统设置与引擎诊断        /settings           (兼容现有 /settings)
    ├── 帮助与更新日志            /guides             (兼容现有 /guides /changelog)
    └── 当前登录用户 / 退出登录
```

### 7.3 统一工作台五区布局规范 `[目标设计草案]`

所有 6 类格式的结果查看页共享同一套 **5-Zone 专业工作台壳体 (`CompareWorkbenchShell`)**，仅中间区按 `formatFamily` 动态挂载对应专业查看器：

1. **Zone 1 — 左侧可折叠主导航 (`240px / 64px`)**：全局模块切换，支持专注模式折叠为 `64px` 或隐藏。
2. **Zone 2 — 顶部紧凑任务控制条 (`48px` 高)**：
   - 左侧：任务 ID + 格式徽标 + 基准/目标文件名（可互换）+ 重新配置/新建按钮；
   - 中部：当前查看器专属视图模式切换器（如 PDF `双栏同步/单栏`、图片 `滑块/叠层/差分/OCR`、代码 `分栏/统一/AST`）；
   - 右侧：纯净一致性格局 KPI 徽章（`一致 / 不一致 / 需复核 / 无法判定`）+ 覆盖率摘要指示 + `导出报告` + `JSON/AI 抽屉开关`（默认折叠）。
3. **Zone 3 — 中央自适应对比主视口（弹性 `flex-1`，最小宽度 `640px`）**：
   - 加载 `ViewerRegistry.get(formatFamily)` 对应的专业查看器；
   - 保持内部独立滚动与缩放（如 PDF 保持干净的 `- / +` 缩放按钮，不恢复已退役的“适应宽度”与“高亮差异”开关）。
4. **Zone 4 — 右侧可拖拽调宽差异与复核检视面板（默认 `360px`，支持 `300px–520px` 拖拽调节及一键收起）**：
   - **顶部固定区**（对比完成前即保持可见，延续既有 UX 不变量）：搜索框 + 分类筛选（按格式自适应，PDF 保持 `全部 | 文本 | 表格 | 印章`）+ `noiseTier` 过滤开关；
   - **中区差异卡片列表**：按严重度/位置排序的 `UnifiedDiffCard`，支持键盘 `J / K` 上下跳转，点击即驱动中区双侧同步定位高亮；
   - **底区选中差异详情与复核卡**：展示原始片段/裁剪证据图、覆盖率说明、快捷复核按钮（`确认差异` / `标记忽略` / `升级复核` + 批注框）。
5. **Zone 5 — 底部精简状态条 (`28px` 高)**：
   - 显示当前引擎版本、耗时、双侧编码/分辨率/页数摘要、复核进度（如 `已复核 4/12`）、快捷键提示（严禁堆砌系统调试日志或伪造遥测指标）。

### 7.4 六大格式专业查看器交互规范 `[目标设计草案]`

| 查看器 | 视图模式 | 特色交互与可视化能力 |
|---|---|---|
| **PDF 查看器 (`PdfDualViewer`)** | 双栏同步 / 仅看差异页 | 继承 `RealPdfDualViewer` 核心能力（Canvas 字符级高亮、`- / +` 缩放、页码联动、元素检视）；移除全局外层纵向挤占，将「核心字段矩阵（仅保险模式）」「v3.1 覆盖率/证据抽屉」「JSON/AI 面板」收纳为底部可展开抽屉，默认折叠 |
| **图片查看器 (`ImageDiffViewer`)** | 并排双栏 / 卷帘滑块 (Split Slider) / 透明叠层 (Onion Skin) / 热力差分图 / OCR 文本对照 | 支持滚轮缩放与拖拽平移双侧同步；像素吸管展示双侧 RGB/HEX 与 $\Delta E$；可叠加差异 Bounding Box 与编号；点击右侧 OCR 卡片同步高亮图片红框与文字对照 |
| **文本查看器 (`TextDiffViewer`)** | 左右分栏 / 统一行内 (Unified) / 段落对照 | 支持折叠未变更上下文行（可展开前后 5/20/全部行）；行内词/数字级精细背景高亮；显式标出不可见字符（Tab/空格/CRLF/LF）开关；大文件虚拟滚动 |
| **Markdown 查看器 (`MarkdownDiffViewer`)** | 源码分栏 / 渲染预览双栏 / 源码+渲染联动 | 左侧可切换「文档大纲树」直观标红发生变动的章节；表格差异直接按单元格着色展示；预览区 100% 离线安全 HTML 渲染，外部图片占位提示不自动外联 |
| **代码查看器 (`CodeDiffViewer`)** | 源码分栏 / 统一视图 / AST 符号大纲联动 | 顶部可一键切换“隐藏纯注释/纯格式变动（折叠显示数量）”；左侧轻量「符号大纲树」列出增删改的函数/类/SQL 子句；支持词法高亮（离线语法主题，不引入超重编辑器） |
| **结构化数据查看器 (`StructuredDataViewer`)** | JSON/XML/YAML 树形差异视图 / 原始源码联动 / CSV 表格差异视图 | JSON/XML/YAML：支持按路径搜索、一键折叠一致子树、显式标注类型变化徽标（如 `number → string`）、键重排与值修改视觉区分；CSV：冻结表头与主键列、仅看差异行开关、单元格旧值→新值浮层与数值差额计算 |

---

## 8. 核心页面低保真原型（ASCII 线框图）

### 8.1 首页 / 统一工作台 (`/`)

```text
+--------------------+------------------------------------------------------------------------------+
| [CIVS 瑞智核芯] [<] | 首页与统一工作台                                      [+ 新建对比] [管理员 ▾] |
+--------------------+------------------------------------------------------------------------------+
| > 工作台           |  +------------------------------------------------------------------------+  |
|   * 首页           |  |  快速发起对比 (拖放任意一对支持格式文件至此，自动识别格式与推荐引擎)   |  |
|   * 新建对比任务   |  |  [ 基准文件/内容: 拖放或点击选择 ]  <-->  [ 目标文件/内容: 拖放或点击 ] |  |
|                    |  |  快捷入口: [PDF] [图片] [文本] [Markdown] [代码] [JSON/XML/YAML/CSV]    |  |
| > 通用内容对比     |  +------------------------------------------------------------------------+  |
|   * PDF 对比       |                                                                              |
|   * 图片对比       |  +-- 本周核验概览 (真实统计) ---------------------------------------------+  |
|   * 文本对比       |  | 总任务: 128 | 一致: 94 | 不一致: 21 | 需复核: 11 | 无法判定: 2          |  |
|   * Markdown 对比  |  +------------------------------------------------------------------------+  |
|   * 代码对比       |                                                                              |
|   * 结构化数据     |  +-- 最近任务与待复核队列 ---------------------------- [查看全部台账 ->] -+  |
|                    |  | 任务号      | 格式   | 基准 -> 目标             | 判定     | 复核 | 操作 |  |
| > 保险业务专项     |  | CMP-004921  | PDF    | 保单_old.pdf / new.pdf   | [不一致] | 2/8  | 打开 |  |
|   * 保单/说明书核验|  | CMP-004920  | JSON   | fee_v1.json / v2.json    | [一致]   | 完成 | 打开 |  |
|   * 多源核验/跑批  |  | CMP-004919  | IMAGE  | seal_a.png / seal_b.png  | [需复核] | 0/3  | 打开 |  |
|                    |  | CMP-004918  | SQL    | report_v1.sql / v2.sql   | [不一致] | 1/4  | 打开 |  |
| > 审阅与归档       |  +------------------------------------------------------------------------+  |
|   * 任务与验收台账 |                                                                              |
|   * 统计分析       |  +-- 专项快捷通道 ----------------------+ +-- 引擎就绪摘要 ----------------+ |
| ------------------ |  | [保险电子保单核验] [产品说明书核验]    | | 6/6 引擎已注册 | 队列 0/16     | |
| * 系统设置与诊断   |  | [多源跑批监控 (最近批次: 运行完成)]   | | 重型隔离池: 就绪 | OCR: 本地   | |
| * 帮助与更新日志   |  +--------------------------------------+ +--------------------------------+ |
+--------------------+------------------------------------------------------------------------------+
```

### 8.2 新建对比任务页 (`/compare/new`)

```text
+------+--------------------------------------------------------------------------------------------+
| [C]  | 新建对比任务                                                           [导入历史模板 ▾]   |
+------+--------------------------------------------------------------------------------------------+
|  [>] |  步骤 1: 选择输入方式与内容源                                                              |
|  *   |  (o) 文件上传    ( ) 直接粘贴文本/代码/JSON    ( ) 从历史记录复用                          |
|  *   |  +------------------------------------+   [<->]   +------------------------------------+   |
|  *   |  | 基准文档 / 基准内容 (Baseline)      |           | 目标文档 / 目标内容 (Target)       |   |
|  *   |  |  +------------------------------+  |           |  +------------------------------+  |   |
|  *   |  |  |  [已载入] rate_2025.json     |  |           |  |  [已载入] rate_2026.json     |  |   |
|  *   |  |  |  412 KB | UTF-8 | JSON 有效  |  |           |  |  428 KB | UTF-8 | JSON 有效  |  |   |
|  *   |  |  +------------------------------+  |           |  +------------------------------+  |   |
|  *   |  +------------------------------------+           +------------------------------------+   |
|      |                                                                                            |
|      |  步骤 2: 自动识别结果与引擎策略配置                                                        |
|      |  +--------------------------------------------------------------------------------------+  |
|      |  | 检测格式: [结构化数据 / JSON]   匹配引擎: structured_v1 (轻量隔离池, 预计 <1s)        |  |
|      |  | 业务插件: [无 (通用对比) ▾]   (若为 PDF 可选: 自动识别 | 通用 | 电子保单 | 产品说明书) |  |
|      |  |--------------------------------------------------------------------------------------|  |
|      |  | 策略选项 (按所选引擎 options_json_schema 动态渲染):                                   |  |
|      |  |  [x] 忽略对象键顺序     [x] 严格区分数值与字符串类型     [ ] 开启浮点容差 [0.0001]    |  |
|      |  |  数组对齐策略: (o) 按主键字段 [ code, id ]   ( ) 按索引顺序   ( ) 结构相似度          |  |
|      |  |  忽略路径 (JSONPath): [ $.generatedAt, $.requestId                                ]   |  |
|      |  +--------------------------------------------------------------------------------------+  |
|      |                                                         [清空重置]   [ 开始高精度对比 ]    |
+------+--------------------------------------------------------------------------------------------+
```

### 8.3 PDF 对比工作台 (`/compare/pdf/:taskId`)

```text
+------+--------------------------------------------------------------------------------------------+
| [C]  | CMP-004921 [PDF] 基准_v1.pdf <-> 目标_v2.pdf | [双栏同步] [仅差异页] | [不一致] [导出] [JSON][AI] |
+------+-------------------------------------------------------------+------------------------------+
|  [>] |  页码 [ 3 / 12 ]  [<] [>]   缩放 [ - ] 100% [ + ]           | [搜索差异内容...        ]    |
|  *   |  +---------------------------+ +---------------------------+| [全部][文本][表格][印章]    |
|  *   |  | 基准文档 (第 3 页)         | | 目标文档 (第 3 页)         || 噪音过滤: [关键+实质 ▾]      |
|  *   |  |                           | |                           |+------------------------------+
|  *   |  |  保险金额: [ 500,000元 ]  | |  保险金额: [ 800,000元 ]  || > [关键] 文本/数字变更  P.3  |
|  *   |  |  等待期:   90日           | |  等待期:   90日           ||   500,000元 -> 800,000元     |
|  *   |  |  +------+------+          | |  +------+------+          ||   状态: [待复核]             |
|  *   |  |  | 险种 | 保费 |          | |  | 险种 | 保费 |          ||------------------------------|
|  *   |  |  | 主险 | 4200 |          | |  | 主险 | 5100 |          ||   [实质] 表格单元格变更 P.3  |
|  *   |  |  +------+------+          | |  +------+------+          ||   保费: 4200 -> 5100         |
|  *   |  |            (印章区域)     | |            (印章偏移/缺)  ||------------------------------|
|  *   |  +---------------------------+ +---------------------------+|   [复核] 印章区域差异 P.3  |
|      |  [v] 展开底部抽屉: 覆盖率账本(10/10 已检) | 不可变证据(14)  +------------------------------+
|      |                                                             | 选中详情 & 人工复核          |
|      |                                                             | 证据锚点: P3 [120,210,240,228]|
|      |                                                             | [确认差异] [标记忽略] [升级] |
|      |                                                             | 批注: [                    ] |
+------+-------------------------------------------------------------+------------------------------+
| 引擎: engine-v3.1-recovery-rc1 | 耗时 4.2s | 12页全覆盖 | 复核进度 0/3 | 快捷键: J/K 切换差异     |
+---------------------------------------------------------------------------------------------------+
```

### 8.4 图片对比查看器 (`/compare/image/:taskId`)

```text
+------+--------------------------------------------------------------------------------------------+
| [C]  | CMP-004919 [IMAGE] seal_a.png <-> seal_b.png | [并排][滑块][叠层][热力][OCR] | [需复核] [导出] |
+------+-------------------------------------------------------------+------------------------------+
|  [>] | 缩放 [-][+] 100% | [x] 显示差异框 | [x] OCR 文字框 | 阈值: 标准 | [搜索差异/OCR文字...   ]    |
|  *   | +---------------------------------------------------------+ | [全部][视觉][色彩][OCR][元]  |
|  *   | |         <<< 卷帘滑块模式 (拖动中线对比) >>>              | +------------------------------+
|  *   | |  基准图 (左)               │ 目标图 (右)                 | | > [关键] OCR文字+视觉差 #1 |
|  *   | |                            │                             | |   区域 [0.12,0.44,0.48,0.52] |
|  *   | |   +--------------------+   │   +--------------------+   | |   "2026-01-01"->"2026-02-01" |
|  *   | |   | [1] 2026-01-01     |   │   | [1] 2026-02-01 *   |   | |------------------------------|
|  *   | |   +--------------------+   │   +--------------------+   | |   [实质] 色彩DeltaE偏离 #2 |
|  *   | |                            │                             | |   局部 SSIM=0.81, dE=18.4  |
|  *   | |   (  红章清晰  )        ◄══╬══► (  红章边缘模糊  )       | +------------------------------+
|  *   | |                            │                             | | 局部放大裁剪对照           |
|  *   | +---------------------------------------------------------+ | [旧图裁剪]  vs  [新图裁剪]   |
|      | 元数据: 1920x1080 RGBA -> 1920x1080 RGBA | 像素配准: ECC OK | [确认差异] [忽略] [写批注]   |
+------+-------------------------------------------------------------+------------------------------+
| 引擎: image-v1.0.0 | 耗时 1.1s | 通道: 元数据/几何/视觉/色彩/OCR 全检 | 吸管: RGB(210,4,45) dE=18.4|
+---------------------------------------------------------------------------------------------------+
```

### 8.5 文本与 Markdown 对比查看器 (`/compare/text` & `/compare/markdown`)

```text
-- 文本查看器核心区 --
+--------------------------------------------------------------------+------------------------------+
| [分栏][统一行内] | [x] 折叠相同行 | [ ] 显示空白符 | 编码: UTF-8/LF | [搜索差异行...        ]      |
|  基准 (terms_v1.txt)             | 目标 (terms_v2.txt)              | [全部][修改][新增][删除][移动]|
|  --- 折叠 14 行相同内容 [展开] ---| --- 折叠 14 行相同内容 [展开] ---+------------------------------+
|  18  第三条 保险期间为【一年】。  | 18  第三条 保险期间为【三年】。  | > [关键] L18 数字/条款修改   |
|  19  第四条 犹豫期自签收起15日。  | 19  第四条 犹豫期自签收起15日。  |   "一年" -> "三年"           |
|  20- [删除] 附注：旧版过渡条款    |                                 |   [实质] L20 整行删除        |
|                                  | 20+ [新增] 附注：2026新规生效    |   [信息] 编码 UTF-8 一致     |
+--------------------------------------------------------------------+------------------------------+

-- Markdown 查看器核心区 (三栏联动: 大纲 + 渲染/源码对照 + 右侧差异) --
+------------------+-------------------------------------------------+------------------------------+
| 文档大纲树       | [源码分栏] [安全渲染预览*] [双视图联动]          | [全部][标题][正文][表格][链接]|
| v 1. 产品概述    |  基准渲染 (离线净化)     | 目标渲染 (离线净化)  +------------------------------+
|   * 1.1 投保范围 |  ## 2.1 费率表          | ## 2.1 费率表        | > [关键] 表格单元变更        |
| v 2. 保障责任 [!] |  +------+------+        | +------+------+      |   章节: 2.保障责任 > 2.1费率 |
|   * 2.1 费率表[!]|  | 年龄 | 费率 |        | | 年龄 | 费率 |      |   30岁费率: 1.2% -> 1.35%    |
|   * 2.2 免责条款 |  | 30岁 | 1.2% |        | | 30岁 | 1.35%| [*]  |   [信息] 列表符 * -> - (折叠)|
| > 3. 附录        |  +------+------+        | +------+------+      |   [确认差异] [标记忽略]      |
+------------------+-------------------------------------------------+------------------------------+
```

### 8.6 代码与结构化数据对比查看器 (`/compare/code` & `/compare/structured`)

```text
-- 代码查看器核心区 (AST 符号树 + 源码分栏 + 右侧差异) --
+------------------+-------------------------------------------------+------------------------------+
| AST 符号大纲     | [分栏][统一] | [x] 折叠注释/格式变更(3处) | SQL  | [全部][AST结构][逻辑][格式]  |
| v Query #1 [!]   |  基准 (calc_v1.sql)     | 目标 (calc_v2.sql)   +------------------------------+
|   * SELECT       |  12 SELECT policy_no,   | 12 SELECT policy_no, | > [关键] SQL WHERE 条件变更  |
|   * FROM         |  13        sum_insured  | 13        sum_insured|   节点: Query#1.WHERE        |
|   * WHERE [!]    |  14 FROM t_policy       | 14 FROM t_policy     |   status='A' -> IN('A','P')  |
|   * GROUP BY     |  15 WHERE status = 'A'  | 15 WHERE status IN   |   [信息] 注释修改 3处 (折叠) |
|                  |  16   AND amt > 10000;  | 16   ('A','P')       |   AST 状态: sqlglot 完整解析 |
|                  |                         | 17   AND amt > 10000;|   [确认差异] [标记忽略]      |
+------------------+-------------------------------------------------+------------------------------+

-- 结构化数据查看器核心区 (JSON/XML/YAML 树形视图 & CSV 表格视图) --
+--------------------------------------------------------------------+------------------------------+
| [树形结构*] [源码对照] | 仅看变更 [x] | 类型严格 [x] | 主键: code   | [搜索路径或值...      ]      |
|  路径 / 节点                  | 基准值 (v1)      | 目标值 (v2)      | [全部][值变][类型变][增删]   |
|  v $ (Object)                 |                  |                  +------------------------------+
|    * policyType               | "LIFE"           | "LIFE" (折叠)    | > [关键] 类型+值变更         |
|    v riders [code=R01]        |                  |                  |   $.riders[code=R01].amount  |
|      ! sumInsured [类型变!]   | 500000 (number)  | "500000" (string)|   number -> string           |
|      ! rate                   | 0.012            | 0.015  (+25%)    |   [实质] 数组新增元素        |
|    + riders [code=R03] [新增] | (无)             | {code:"R03",...} |   $.riders[code=R03]         |
+--------------------------------------------------------------------+------------------------------+
| (CSV 模式切换后中区显示: 冻结表头 + 主键列 + 差异行筛选 + 单元格 [旧值 -> 新值 (差额)] 内联展示) |
+---------------------------------------------------------------------------------------------------+
```

### 8.7 保险专项核验、多源跑批、台账与系统诊断页

```text
-- 保险专项核验 (/insurance/verify) --
+------+--------------------------------------------------------------------------------------------+
| [C]  | 保险业务专项核验 | 业务模板: [电子保单核验*] [产品说明书核验] | [不一致] [AI矩阵复核] [提交验收] |
+------+--------------------------------------------------------------------------------------------+
|  [>] |  [顶部核心指标条] 保单号: P2026000188 | 核心字段: 11/12 一致 | 附约表: 1处差异 | 文档: 3处差异  |
|  *   |  +-- 权威核心字段核验矩阵 (支持折叠/全屏) -----------------------------------------------+  |
|      |  | 字段名       | 基准保单值   | 目标保单值   | 系统判定 | AI只读说明(脱敏) | 人工复核   |  |
|      |  | 投保人       | 张**         | 张**         | [一致]   | -                | -          |  |
|      |  | 基本保额     | 500,000.00   | 800,000.00   | [不一致] | 金额增加30万     | [待复核 ▾] |  |
|      |  | 附约计划表   | 2项          | 3项          | [不一致] | 新增附加医疗险   | [待复核 ▾] |  |
|      |  +--------------------------------------------------------------------------------------+  |
|      |  [下方无缝嵌入标准 PDF 双栏工作台 + 右侧差异检视面板 + 底部可折叠 JSON / AI调用观测面板]    |
+------+--------------------------------------------------------------------------------------------+

-- 多源核验与批量任务 (/insurance/batch) & 验收台账 (/records) & 系统诊断 (/settings) --
[多源跑批]: 顶部光源选择(Oracle/MySQL/S3) + 半开时间窗 [start, end) + 定时策略 | 中区批次队列与进度条
           | 下区明细项表格(保单号/双版状态/判定/下钻打开工作台) | 邮件发送抽屉(含可选源JSON附件核验卡)
[任务与验收台账]: 顶部全格式多维筛选栏(格式/业务/判定/复核/时间/关键词) | 统计KPI摘要 | 统一台账表
           | 右侧历史详情抽屉(一键回到对应格式查看器 / 导出审计证据包 / 法律保留 Legal Hold 标识)
[系统设置与运行诊断]: 左侧子分组(账户与RBAC | 服务账号 | 数据源与邮件 | 引擎与配额 | 运行诊断 | AI观测)
           | 引擎管理表展示6大引擎版本号、执行模式、最大文件限制、离线依赖自检状态与实时隔离池槽位
```

---

## 9. 技术选型及开源项目横向评估

**核心约束前提**：Windows 10/11 开发 + **公司内网离线 Linux x86_64 部署**（无外网、无 Docker/K8s、无 CI/CD、支持非 root `nohup`、无外部云模型依赖），优先纯 Python 或提供官方 Linux x86_64 `manylinux` 预编译 wheel 的成熟开源库，严控许可证风险与内存占用。

### 9.1 后端引擎技术选型对比矩阵 `[目标设计草案]`

| 领域 | 推荐选型 | 备选方案对比 | 许可证 | Linux x86_64 离线 wheel | 推荐理由与内网风险控制 |
|---|---|---|---|---|---|
| **PDF 引擎** | **现有 `pdf_compare` (`PyMuPDF` + `pypdfium2` + `RapidOCR/PaddleOCR`)** | `pdfplumber` / `unstructured` / 云 VLM | AGPL-3.0 (PyMuPDF 存量已知) / Apache-2.0 | **已在现有 99 个 wheel 中** | 零重构成本、零新增离线包风险；保留既定许可证合规边界 |
| **图片处理与配准** | **复用现有 `opencv-python-headless` + `Pillow` + `numpy` + `scipy` + `RapidOCR`** | `scikit-image` (体积大、新增依赖多)、`ImageMagick` (需系统二进制) | Apache-2.0 / MIT / BSD | **已在现有 wheel 中（零新增！）** | `SSIM`、`CIELAB DeltaE`、`ORB+ECC` 均可用 `cv2` + `numpy` 高效实现，**新增离线体积 0 MB** |
| **文本对比** | **自研轻量 Patience/Myers（参考 `difflib` + `rapidfuzz` 选配）+ `charset-normalizer`** | `diff-match-patch` (无活跃维护)、`google-diff-match-patch` | MIT | `charset-normalizer` 仅 ~100 KB（纯 Python/轻量 wheel） | 精确控制中英文+数字不可拆断分词、大文件分块保护与内存上限 |
| **Markdown 解析与净化** | **`markdown-it-py` + `mdit-py-plugins` + `nh3`（或纯 Python `bleach`）** | `mistune`、`python-markdown`（表格/行号映射弱） | MIT / Apache-2.0 | 合计 < 2 MB（`nh3` 提供 manylinux wheel，零 C 编译） | `markdown-it-py` 原生提供 `token.map` 精确源码行号映射，是源码↔AST↔渲染三向联动关键 |
| **代码 AST 与 SQL 解析** | **`tree-sitter` (>=0.23) + 5 个语言 wheel（py/java/js/ts/sql）+ Python `ast` + `sqlglot`** | `pygments`（仅词法无 AST）、`javalang`（不支持新 Java 语法）、`antlr4`（维护重） | MIT | 合计约 12–18 MB（均提供官方 `cp311 manylinux` wheel） | `tree-sitter` C 级解析速度（毫秒级）、容错性强（语法错仍可出局部树）；`sqlglot` 纯 Python 深度理解 Oracle/MySQL 方言 |
| **结构化数据 (JSON/XML/YAML/CSV)** | **标准库 `json`/`csv` + `defusedxml` + `lxml` + `ruamel.yaml`** | `deepdiff`（行为隐晦、难以输出精准 XPath/行号锚点）、`PyYAML`（不保留行号） | BSD / MIT | 合计约 5–8 MB（`lxml` 有官方 manylinux wheel） | 自控路径对齐、重复键检测、XXE/炸弹防护、数组主键匹配与精准源码行号反查 |

### 9.2 前端核心库选型对比矩阵 `[目标设计草案]`

| 领域 | 推荐选型 | 备选方案对比 | 打包体量（gzip） | 推荐理由 |
|---|---|---|---|---|
| **路由** | **`react-router` (v7 library mode)** | 保持手工 `pushState`（难以维护嵌套路由与懒加载） | ~18 KB | 支持按格式查看器路由级 `React.lazy` 代码分割，兼容所有旧 URL 重定向 |
| **状态管理** | **`zustand`** | Redux Toolkit（样板重）、继续堆在 `App.tsx` | ~3 KB | 极简、无 Context 重渲染风暴、清晰隔离“认证/导航/任务/当前查看器/复核”五个 Store |
| **文本与代码查看器** | **轻量定制虚拟滚动分栏组件 + `shiki` / `prismjs`（仅打包 5 种离线语言）** 或 **`@codemirror/merge`** | **Monaco Editor**（拒绝：单包 4–8MB + WebWorker 复杂 + 内网冷启动慢） | ~45–90 KB | 体积小、首屏快、与 Cut-Glass 设计语言 100% 融合、完全受控的差异锚点滚动与折叠 |
| **Markdown 安全渲染** | **`marked` 或后端预渲染 + `dompurify`** | `react-markdown`（依赖树较深） | ~15 KB | 严格 XSS 消毒 + 离线禁用外部资源加载，与后端 `data-block-id` 精确对应 |
| **CSV / 树形大列表** | **`@tanstack/react-virtual`** | `ag-grid`（体积大/商业许可限制） | ~5 KB | 支撑 10 万行文本/CSV/大型 JSON 树流畅滚动不卡顿 |

### 9.3 同类优秀开源项目借鉴矩阵 `[目标设计草案]`

| 参考项目 | 核心借鉴点 | 明确不照搬之处 |
|---|---|---|
| **Beyond Compare / Kaleidoscope** | 多格式统一入口、图片滑块/叠层/容差检视、CSV 表头/主键对齐、清晰的三段式对比操作心智 | 桌面原生厚重菜单与多窗口 MDI 模式 |
| **Difftastic (tree-sitter AST diff)** | 基于 AST 忽略纯格式重排、精准匹配语法结构变更 | 仅面向 CLI 终端输出，缺少证据链、覆盖率账本与人工复核 |
| **GitHub / GitLab Diff & Review UI** | 左侧文件/大纲树 + 中间分栏/统一切换 + 可折叠上下文 + 单条差异批注复核流 | 仅围绕 Git Commit，无多格式非文本检视与行业合规矩阵 |
| **JSONDiffPatch / DeepDiff** | 数组主键识别与结构路径表达 | 缺乏 Fail-Closed 覆盖率契约与源码行号反查能力 |

---

## 10. 新旧架构、功能及模块映射关系

### 10.1 后端模块演进映射表

| 现有路径 / 模块 | 当前职责 (`[已验证现状]`) | 目标定位 (`[目标设计草案]`) | 变更策略 |
|---|---|---|---|
| `backend/app/services/pdf_compare/*` (33 files) | PDF 五层对比引擎 v3.1 | `pdf_v31` 核心算法实现（内部不动） | **严格保护（零算法重写）** |
| `backend/app/services/pdf_compare/visual.py`, `ocr_qr.py` | PDF 图像配准/SSIM/OCR | 通过薄公共工具层供 `image_v1` 复用 | **轻量导出接口，不改 PDF 调用逻辑** |
| `backend/app/services/doc_policies/*` (7 files) | `policy_contract` / `product_manual` / `generic_doc` | 演进为 `DomainVerificationPlugin` 首批插件 | **接口薄包装，保留全量保险逻辑** |
| `backend/app/services/final_verdict.py` | 统一 Fail-Closed 权威判定 | 扩展支持多格式 `UnifiedCoverageLedger`，保留 `evaluate_final_verdict` 兼容签名 | **平滑增强** |
| `backend/app/services/pdf_compare_store.py` | PDF 异步任务存取与子进程管理 | 拆分为通用 `compare_task_store.py` + `worker_pool.py`；原模块保留为兼容代理 | **渐进抽取 + 兼容封装** |
| `backend/app/services/upload_guard.py` | ASGI 限流 + PDF 流式校验 | 保留 ASGI 限流；校验层扩展为 `format_sniffer.py` 多格式安全预检 | **向后兼容扩展** |
| `backend/app/services/execution_governance.py`, `win_job_governance.py`, `task_lease.py` | 内存/CPU/进程池/租约治理 | 直接作为统一平台 L5 资源治理基座 | **直接复用** |
| `backend/app/services/batch_*`, `oracle_client.py`, `notification_outbox.py` | 保险多源核验与批量跑批 | 保持独立稳定运行，作为“保险业务专项”后端核心 | **直接复用（零破坏）** |
| `backend/app/services/auth.py`, `audit_logs.py`, `lifecycle_governance.py`, `ai_observability_store.py`, `crypto_aead.py` | 安全、审计、生命周期、AI 观测 | 全平台多格式共用基础设施 | **直接复用** |
| `backend/app/services/batch_xml.py` | 历史 XML 三方比对遗留代码 | 确认无调用后在 Phase 2 归档/移除，避免与 `structured_v1` XML 混淆 | **核验后清理** |
| **新增** `backend/app/services/compare_platform/*` | — | 注册中心、格式嗅探、统一协议模型、两级调度、复核与导出服务 | **新建** |
| **新增** `backend/app/services/compare_engines/*` | — | `pdf_engine` / `image_engine` / `text_engine` / `markdown_engine` / `code_engine` / `structured_engine` | **分阶段新建** |

### 10.2 数据库表演进映射表

| 既有表（19 张，全部保留） | 演进处理方案 |
|---|---|
| `users`, `sessions`, `service_accounts`, `audit_logs`, `distributed_locks`, `notification_outbox`, `ai_invocation_logs`, `legal_holds`, `file_cleanup_audits`, `workbench_settings`, `ignore_rules`, `roadmap_entries` | **保持不变**，全平台多格式直接共用（`ignore_rules` 未来可增量增加 `format_family` 字段） |
| `batch_jobs`, `batch_job_items`, `batch_job_events`, `batch_job_findings`, `qingcloud_pdf_downloads` | **保持不变**，保障保险多源跑批 100% 稳定 |
| `pdf_compare_tasks` | **保留只读/兼容写入**，或与新建的 `compare_tasks` 表通过双写/映射视图平滑过渡 |
| `verification_records` | **增量扩展可选列**（`format_family`、`engine_id`、`compare_task_id`、`domain_payload_json`），原有保单列全部保留 |
| **新增表（Phase 1 起经 Alembic 迁移）** | `compare_tasks`（统一多格式任务）、`compare_artifacts`（双侧产物元数据与哈希）、`compare_diff_reviews`（差异级人工复核与批注留痕） |

### 10.3 前端页面与组件映射表

| 现有组件 / 路由 | 目标组件 / 路由 | 演进策略 |
|---|---|---|
| `src/App.tsx` (2,109 LOC) + `src/workbenchRoutes.ts` | `AppShell`（左侧可折叠导航 + 路由配置）+ 按页面懒加载模块 + 5 个 Zustand Store | **逐步拆解，保留旧 URL 重定向** |
| `DirectoryFloatingPillNav`（顶部 5 页签） | `SidebarNav`（左侧 `240px/64px` 折叠导航） | **替换主导航形态，保留 Cut-Glass 令牌** |
| `RealPdfDualViewer.tsx` (1,615 LOC) | `viewers/pdf/PdfDualViewer.tsx`（拆分为画布/工具栏/高亮子模块，接入 `CompareWorkbenchShell`） | **核心渲染复用，外壳适配五区布局** |
| `ComparisonJsonPanel.tsx`, `AiObservabilityPanel.tsx`, `EngineV31AuditPanel.tsx` | 收纳为统一工作台底部/右侧可折叠观测抽屉，默认折叠 | **直接复用并协议泛化** |
| `BatchJobsPanel.tsx` (2,454 LOC), `VerificationRecordsPanel.tsx` (2,284 LOC), `WorkbenchSettingsPanel.tsx` (1,901 LOC) | 挂载到 `/insurance/batch`、`/records`、`/settings`，在 Phase 3 按子面板拆分瘦身 | **先平滑接入新壳体，再渐进重构** |
| `src/utils/diffEngine.ts`, `XmlInspectorModal.tsx`, `sampleXml.ts` | 历史遗留 XML 代码 | **核验无引用后清理，由 `StructuredDataViewer` 替代** |

---

## 11. 推荐项目目录结构

`[目标设计草案]` 在严格保持现有单体仓前后端顶层目录稳定的前提下，增量演进为清晰、低耦合的多格式平台结构（标注 `[保留]` / `[新增]` / `[归档]`）：

```text
/
├── README.md                          # [修订] 平台统一入口概览与快速导航
├── PRODUCT.md                         # [修订] 产品定位、能力矩阵、验收口径（唯一产品事实源）
├── DESIGN.md                          # [修订] 唯一前端设计规范（精简历史 Change Log，纳入五区与左侧导航）
├── ARCHITECTURE.md                    # [修订] 唯一技术架构权威文档（废止/归档 docs/architecture.md）
├── AGENTS.md                          # [修订] 唯一 AI Coding Agent 工程规范（含多格式引擎与前端约束）
├── ROADMAP.md                         # [修订] 清理死链，与分阶段演进路线对齐
├── docs/
│   ├── development-log.md             # [新增] 持续演进开发与审计日志（仅记真实已完成工作）
│   ├── DEPLOY_OFFLINE_LINUX.md        # [修订] 唯一 Linux 内网离线部署与升级操作手册
│   ├── INTRANET_ACCEPTANCE_1.0.0.md   # [保留] 1.0.0 内网验收检查单
│   ├── OFFLINE_VERIFICATION_REPORT.md # [保留] 离线验证记录
│   ├── adr/                           # [新增] 轻量架构决策记录（ADR-0001 起）
│   ├── audit/                         # [保留] 审计报告、权限矩阵、离线依赖清单
│   ├── archive/                       # [新增] 归档历史阶段报告（原根目录 A1-B3/TRACK_B 等与旧 docs/architecture.md）
│   └── proposals/
│       └── multi-format-platform/     # [当前交付物目录] 专项设计报告与核心文档修订草案
├── backend/
│   ├── pyproject.toml                 # [保留->按阶段增量声明依赖]
│   ├── alembic/versions/              # [保留->后续新增 0008+ 多格式任务与复核表迁移]
│   └── app/
│       ├── api/v1/
│       │   ├── compare.py             # [新增] 统一多格式对比 API (/api/v1/compare/*)
│       │   ├── pdf_compare.py         # [保留] 兼容层，委托至统一核心
│       │   └── ...                    # [保留] auth/batch/records/analytics/governance/settings/health
│       ├── models/
│       │   ├── compare.py             # [新增] compare_tasks / compare_artifacts / compare_diff_reviews
│       │   └── ...                    # [保留] 既有 19 张表模型
│       └── services/
│           ├── compare_platform/      # [新增] 公共平台核心
│           │   ├── protocol.py        # 统一四层结果/锚点/覆盖率/判定契约
│           │   ├── registry.py        # CompareEnginePlugin & DomainVerificationPlugin 注册中心
│           │   ├── format_sniffer.py  # 魔数/编码/安全预检与 FormatAdapter
│           │   ├── orchestrator.py    # 任务编排、Light/Heavy 分级调度、租约与取消
│           │   ├── review_service.py  # 人工复核状态流转与审计留痕
│           │   └── export_service.py  # 离线 JSON/HTML/CSV 证据报告导出
│           ├── compare_engines/       # [新增] 可插拔格式引擎实现
│           │   ├── base.py            # CompareEnginePlugin 抽象基类
│           │   ├── pdf_engine.py      # 薄封装现有 pdf_compare v3.1 (零算法改写)
│           │   ├── image_engine.py    # 图片对比（复用 CV/OCR 基础原语）
│           │   ├── text_engine.py     # 纯文本对比（编码/Patience/行内）
│           │   ├── markdown_engine.py # Markdown 源码+AST+安全渲染对比
│           │   ├── code_engine.py     # 代码 Token+tree-sitter/ast/sqlglot AST 对比
│           │   └── structured_engine.py # JSON/XML/YAML/CSV 语义结构对比
│           ├── pdf_compare/           # [严格保护] 现有 33 模块 v3.1 引擎
│           ├── doc_policies/          # [保护并适配] policy_contract / product_manual / generic_doc
│           ├── execution_governance.py# [复用] 宿主机/Win32 Job/Linux 内存与并发治理
│           └── ...                    # [复用] batch_* / final_verdict / auth / upload_guard / outbox
├── src/
│   ├── app/                           # [新增] 应用壳体与路由
│   │   ├── AppShell.tsx               # 左侧可折叠导航 + 顶栏 + 主视口框架
│   │   ├── SidebarNav.tsx             # 240px <-> 64px 可折叠侧边栏
│   │   └── routes.tsx                 # 懒加载路由定义 + 旧路径兼容重定向
│   ├── stores/                        # [新增] Zustand 轻量状态层（auth/nav/compare/review/ui）
│   ├── types/
│   │   ├── unifiedCompare.ts          # [新增] 与后端统一协议 1:1 对齐的 TS 类型
│   │   └── pdfCompare.ts              # [保留] PDF 兼容类型
│   ├── features/
│   │   ├── home/                      # 首页与统一工作台
│   │   ├── compare/                   # 新建对比 + 统一五区工作台壳体 + 右侧差异复核面板
│   │   ├── viewers/                   # 6大专业查看器插件（按路由懒加载）
│   │   │   ├── registry.ts            # ViewerRegistry
│   │   │   ├── pdf/                   # 封装拆分后的 RealPdfDualViewer
│   │   │   ├── image/                 # ImageDiffViewer（滑块/叠层/热力/OCR）
│   │   │   ├── text/                  # TextDiffViewer
│   │   │   ├── markdown/              # MarkdownDiffViewer
│   │   │   ├── code/                  # CodeDiffViewer
│   │   │   └── structured/            # StructuredDataViewer（JSON/XML/YAML 树 + CSV 表）
│   │   ├── insurance/                 # 保险专项核验 + 多源跑批面板
│   │   ├── records/                   # 统一任务历史、验收台账与统计分析
│   │   └── settings/                  # 系统设置、引擎管理、运行诊断与指南
│   └── styles/                        # [渐进拆分] 将 3,552 LOC index.css 拆分为 tokens/layout/components
├── deploy/                            # [保留并小幅适配] nginx.conf / offline-nohup.sh / systemd
└── scripts/                           # [保留并扩展] build_civs_offline_packages.py
```

---

## 12. 安全、性能及资源治理方案

### 12.1 多格式引入后的新增安全威胁与纵深防护 `[目标设计草案]`

平台沿用 Track S1/S2 已落地的 `RbacCsrfMiddleware`（Cookie+CSRF 默认拒绝）、`ServiceAccount` 细粒度 Scope、AES-256-GCM 凭据加密、SSRF 域名白名单与 4 层上传限流，并针对新增 5 类格式补齐专项防线：

| 威胁向量 | 影响格式 | 强制防护措施（全部 Fail-Closed） |
|---|---|---|
| **XXE / 外部 DTD / Billion Laughs 实体膨胀** | XML | 强制通过 `defusedxml` 预检，且 `lxml.etree.XMLParser` 显式设置 `resolve_entities=False, no_network=True, load_dtd=False, dtd_validation=False, huge_tree=False` |
| **YAML 反序列化任意代码执行 & 锚点炸弹** | YAML | 严禁 `yaml.load` / `UnsafeLoader`；仅允许 `SafeLoader` / `ruamel.yaml(typ='safe')`，解析前限制别名引用次数与展开后节点总数上限 |
| **图片解压缩炸弹 (Decompression Bomb)** | PNG/TIFF/WebP/JPEG | 设置 `Pillow.Image.MAX_IMAGE_PIXELS` 硬上限（默认 40,000,000 像素，约 6300×6300），多帧 TIFF 限制最大帧数（默认 50 帧），读取头信息超限立即拒绝 |
| **Markdown / HTML / SVG 渲染 XSS 与外网信息泄漏** | Markdown / 图片 | 严禁前端 `dangerouslySetInnerHTML` 直接渲染未净化 HTML；后端 `nh3` + 前端 `DOMPurify` 双重白名单清洗；禁用 `<script>` / `<iframe>` / `on*` 事件 / `javascript:`；CSP 与净化器阻止外部 `http(s)://` 图片/样式请求（防内网凭据/IP 探测泄漏） |
| **CSV 公式注入（导出报告场景）** | CSV 导出 | 导出 CSV 差异表时对以 `=`, `+`, `-`, `@`, `\t`, `\r` 开头的单元格实施前置单引号安全转义 |
| **超大文件/深度嵌套 DoS** | JSON/XML/Code/Text | 分格式硬上限（见 12.2 节）+ 递归深度上限（JSON/XML 默认 128 层）+ 进程级超时强杀与内存上限 |
| **临时文件与敏感业务数据残留** | 全格式 | 全部对比产物纳入现有 `file_cleanup.py` 与 `legal_holds` 生命周期治理；AI 只读调用沿用敏感字段脱敏策略 |

### 12.2 分格式资源预算、隔离分级与 SLA 目标 `[目标设计草案]`

结合当前 4 核 8 GiB 主流内网预算与现有 `execution_governance.py` 宿主自适应规则：

| 格式引擎 | 执行通道 | 单文件大小上限 | 结构规模上限 | 单任务超时 | 内存预算 (RSS) | 目标 P95 响应时间（常规样本） |
|---|---|---|---|---|---|---|
| `pdf_v31` | `HEAVY_ISOLATED_SUBPROCESS` | 40 MB（保持现有） | 300 页（保持现有） | 480s（保持现有） | 2,048 MB 回收 | 维持 4 核 8 GiB ≤ 30s 性能目标（真实保单需现场实测） |
| `image_v1` | `HEAVY_ISOLATED_SUBPROCESS`（大图/OCR）或 `LIGHT_WORKER`（<2MP 无 OCR） | 25 MB | 40M 像素 / 50 帧 TIFF | 120s | 1,024 MB | 无 OCR < 1.5s；含局部 OCR < 6s |
| `text_v1` | `LIGHT_WORKER` | 15 MB | 200,000 行（超出自动降级分块并标 `REVIEW_REQUIRED`） | 30s | 256 MB | < 300ms（1 万行内） |
| `markdown_v1` | `LIGHT_WORKER` | 10 MB | 100,000 行 | 30s | 256 MB | < 500ms |
| `code_v1` | `LIGHT_WORKER` | 10 MB | 100,000 行 | 45s | 512 MB | < 800ms（含 tree-sitter/sqlglot AST） |
| `structured_v1` | `LIGHT_WORKER`（≤10MB）/ `HEAVY_ISOLATED_SUBPROCESS`（>10MB） | 30 MB | JSON/XML 50 万节点；CSV 20 万行×200 列 | 60s | 512–1,024 MB | < 600ms（常规报文/1 万行 CSV） |

- **并发隔离保护**：重型池（PDF / 图片 OCR / 超大结构化）与轻量池（Text / Markdown / Code / 中小结构化）采用**独立并发信号量**，避免一次长耗时 PDF 对比阻塞毫秒级 JSON/代码对比，同时也避免大量轻量请求挤占 PDF 内存预算；统一受 `BoundedTaskQueueGuard` HTTP 429 背压保护。
- **Windows 与 Linux 跨平台一致性**：重型池继续复用 `win_job_governance.py`（Win32 Job Object + 真实工作集 RSS 采样 + RapidOCR CPU arena hook）与 Linux `resource`/SIGKILL；轻量池同样强制 `spawn` 启动并按最大任务数（如 `max_tasks=200`）轮换防止 Python 内存碎片累积。

---

## 13. 公司内网离线部署适配方案

### 13.1 内网约束再确认 `[当前生效约束]`

- **硬约束**：目标生产/准生产环境为**纯离线内网 Linux x86_64**，无公网访问、无 Docker / Kubernetes、无 CI/CD 流水线、可能无 `root` 权限（须原生支持普通用户 `deploy/offline-nohup.sh`，同时保留 `systemd` 供有 `root` 环境使用）、无外部云 LLM、无外部前端 CDN。
- **既有离线基线 (`[已验证现状]`)**：当前 `scripts/build_civs_offline_packages.py` + `docs/audit/OFFLINE_DEPENDENCIES_MANIFEST.json` 已构建包含 **99 个 cp311 manylinux wheel (408.7 MB) + 独立 Python 3.11.18 (49.2 MB) + `libgomp.so.1` + 10 个 PP-OCRv4 模型文件 (18.1 MB)** 的离线全量包与增量包体系。

### 13.2 多格式演进对离线包的增量体积与依赖影响评估 `[目标设计草案]`

| 阶段 | 新增后端离线 Python Wheel | 新增系统 `.so` 依赖 | 预估新增压缩体积 | 前端 `dist/` 离线增量 | 风险评级 |
|---|---|---|---|---|---|
| **Phase 1（PDF 封装 + 文本 + 结构化数据）** | `charset-normalizer`, `defusedxml`, `lxml`, `ruamel.yaml` | **0 个**（`lxml` manylinux wheel 自带 libxml2/libxslt） | **~6–9 MB** | `react-router` + `zustand` + `@tanstack/react-virtual`（~30 KB gzip） | **低（极可控）** |
| **Phase 2（图片引擎）** | **0 个新增！**（完全复用现有 `opencv-python-headless`、`Pillow`、`numpy`、`scipy`、`RapidOCR`） | **0 个** | **0 MB** | 纯 Canvas/React 滑块与叠层组件（~15 KB gzip） | **极低** |
| **Phase 3（Markdown + 代码引擎）** | `markdown-it-py`, `mdit-py-plugins`, `nh3`, `sqlglot`, `tree-sitter` + 5 语言 wheel (`py/java/js/ts/sql`) | **0 个**（均采用 `manylinux_2_17_x86_64` 预编译 wheel，严禁目标机现场 `gcc` 编译） | **~15–22 MB** | `dompurify` + 离线语法高亮轻量语言包（~60–90 KB gzip） | **中低（需在构建机预验 glibc 兼容性）** |

> **总增量结论**：全量落地 6 大格式后，离线全量包总增量仅约 **21–31 MB**（相对现有 ~480 MB 仅增加 ~5%–6%），**零新增系统级二进制包（不引入 LibreOffice / ImageMagick / Node.js 运行时到生产机）**，完全满足内网 U 盘/摆渡机单包离线交付标准。

### 13.3 离线打包、交付与平滑升级策略 `[目标设计草案]`

1. **统一离线包命名规范（消除文档冲突）**：
   - 全量包：`civs-<version>-linux-x86_64-offline-full.tar.gz`
   - 增量升级包：`civs-<version>-linux-x86_64-offline-upgrade.tar.gz`
   - 彻底清理 `DEPLOY_OFFLINE_LINUX.md` 中残留的旧名 `print-platform-linux-x86_64-offline.tar.gz` 与无效 Docker Compose 章节。
2. **构建机预处理（有网/镜像机阶段）**：
   - 严格通过 `pip download --only-binary=:all: --platform manylinux_2_17_x86_64 --python-version 311` 拉取全部新增 wheel，禁止任何 `.tar.gz` 源码包混入离线包（确保内网无 `gcc`/`rust` 编译器时 100% 安装成功）；
   - 前端在构建机完成 `npm run build`，所有语法高亮主题、字体（除 `ai-studio-import` 特殊分支规则外）、`pdfjs/`、`tesseract/` 全部打入 `dist/`，构建后自动扫描 `dist/` 确认零 `http(s)://` 外链 CDN；
   - 自动更新 `docs/audit/OFFLINE_DEPENDENCIES_MANIFEST.json` 与 SHA-256 校验清单。
3. **目标内网机安装与零停机/可回滚升级**：
   - **非 root 路径**：解包至 `/opt/civs` 或用户目录 `~/civs` → `./install_offline.sh --no-root`（使用内置独立 Python 3.11.18 创建 venv，绝不污染系统 Python）→ `alembic upgrade head`（仅增量建新表/加可空列，绝不破坏既有 19 张表数据）→ `deploy/offline-nohup.sh restart`；
   - **启动离线自检脚本 (`scripts/offline_selfcheck.py`)**：启动前逐项验证 6 大引擎 import、glibc 符号、`libgomp.so.1`、`RapidOCR` 推理、`tree-sitter` 五语言解析、`lxml` XXE 禁用状态，任一失败立即清晰报错；
   - **回滚**：保留上一版本安装目录软链 `current -> releases/civs-1.x.y`，升级前备份 MySQL schema/关键元数据，因数据库迁移坚持**向前兼容可空列与新增独立表**，发现问题时可直接切回旧目录重启，零数据损坏。

---

## 14. 核心项目文档审计及修订方案

### 14.1 现有全部核心文档逐篇事实审计矩阵 `[已验证现状]`

| 文档路径 | 当前状态与行数 | 核验出的核心问题（基于真实代码对照） | 处置建议 |
|---|---|---|---|
| `README.md` | 155 行 | 仍以“PDF 比对验证系统”为中心；未建立清晰的文档地图与多格式演进入口；部分表述滞后于 `engine-v3.1-recovery-rc1` | 产出 `README.draft.md` 修订草案，评审后同步更新 |
| `PRODUCT.md` | 83 行 | **事实漂移**：仍引用已废除的 `X-Operator-Name` 与 `ADMIN_ACCESS_TOKEN`（Track S1 已全面替换为 Cookie+CSRF+RBAC）；仍写 `engine-v3.0` 而代码已为 `engine-v3.1-recovery-rc1` | 产出 `PRODUCT.draft.md`（覆盖多格式平台定位与保险专项并行体系） |
| `DESIGN.md` | 514 行 / 95 KB | **严重膨胀 + 内部矛盾**：底部堆积 300+ 行历史 Change Log；第 160 行残留 Google Fonts/jsDelivr/ZeoSeven CDN 描述，与后文及 `index.html` 自托管事实冲突；缺少 `EngineV31AuditPanel` 及左侧可折叠导航/五区工作台规范 | 产出 `DESIGN.draft.md`（收敛为纯粹的现行设计规范，将历史记录剥离到 `docs/development-log.md`） |
| `ARCHITECTURE.md` | 223 行 | **严重过期 + 25+ 死链**：主体停留在提交 `084e0c8`，误称 `pdf_compare` 仅 15 文件（实际 33 文件）、数据库 12 表（实际 19 表）、缺少 `scipy`/`Pillow`/SM2/Ground Truth（均已落地）；含 25+ 处 `file:///d:/Print-Platform/...` Windows 本地绝对路径死链 | **本次立即修复 `file:///d:/...` 死链并补充真实基线提示**；产出 `ARCHITECTURE.draft.md` 作为未来唯一架构权威草案 |
| `docs/architecture.md` | 108 行 | **双权威冲突 + 极度过期**：仍写“移动 `ppf/new/` 源 PDF 到 `done/failed`”（已被只读约束推翻）、“RapidOCR 未使用”（现为默认引擎）、“`X-Operator-Name` / `ADMIN_ACCESS_TOKEN`” | **本次添加“已弃用/历史快照，以根目录 ARCHITECTURE.md 为准”醒目标注**；评审后归档至 `docs/archive/` |
| `AGENTS.md` | 58 行 | 质量较高，是当前唯一有效 Coding Agent 规则书；但仅覆盖 PDF 引擎与单格式前端约束，尚未涵盖多格式引擎接入规范、新旧文档权威边界及 ADR 约束 | 产出 `AGENTS.draft.md` 修订草案 |
| `ROADMAP.md` | 143 行 | 第 3 行含 `file:///d:/Print-Platform/...` 死链；部分已完成能力仍停留在旧状态标注 | **本次修复第 3 行绝对路径死链**；评审后与第 17 节分阶段路线同步 |
| `docs/DEPLOY_OFFLINE_LINUX.md` | 880 行 | **命名与架构矛盾 + 断链**：混用 `civs-1.0.0-...` 与 `print-platform-...` 两套离线包名；保留 Docker Compose 章节却又声明内网不用 Docker；引用不存在的 `docs/audit/m0_intranet_readonly_checks.sql` 与 `M0_DBA_EXECUTION_GUIDE.md` | 产出 `DEPLOY_OFFLINE_LINUX.draft.md` 修订草案，统一命名、去除 Docker 干扰、补充多格式离线依赖与非 root 操作 |
| `docs/audit/*` | 多份报告 | `FINAL_CANDIDATE_RELEASE_AUDIT.md` 等引用的 4 个文件（`M0_BASELINE_INTEGRITY_MANIFEST.json`、`CIVS_IMPROVEMENT_ROADMAP.md`、`m0_intranet_readonly_checks.sql`、`M0_DBA_EXECUTION_GUIDE.md`）在磁盘上不存在 | 在审计记录中标明缺失项，后续补齐或移除悬空引用 |
| 根目录 `A1_*`~`B3_*`, `TRACK_B_*`, `PDF_COMPARISON_ARCHITECTURE_REASSESSMENT.md` | 14 份阶段报告 | 堆积在仓库根目录，干扰核心权威文档辨识 | 建议评审通过后统一归档至 `docs/archive/2026-reports/`（本阶段不移动以免破坏既有外部引用） |
| `docs/development-log.md` | **缺失** | 不存在；且 `.gitignore:33` 存在全局规则 `development-log.md`，会阻止 Git 追踪 | **本次新建 `docs/development-log.md`**（仅记录本次已完成的审计与设计工作），并在待决策项中提醒评估移除 `.gitignore:33` |
| `package.json` & `metadata.json` | 配置文件 | 描述字段仍残留旧版“承保 XML 三方比对”文案 | 本阶段禁止修改配置文件，记录在 Phase 1 同步清理清单中 |

### 14.2 本次立即执行的合规文档修正 vs 修订草案边界

- **已产出修订草案（存放于 `docs/proposals/multi-format-platform/drafts/`，不覆盖现行文档）**：`PRODUCT.draft.md`、`DESIGN.draft.md`、`ARCHITECTURE.draft.md`、`AGENTS.draft.md`、`README.draft.md`、`DEPLOY_OFFLINE_LINUX.draft.md`、`ADR_TEMPLATE.md`。
- **本次直接落地的纯事实性修复（不注入未评审目标架构）**：
  1. 修复 `ARCHITECTURE.md` 中 25+ 处 `file:///d:/Print-Platform/...` 本地死链为可移植相对路径，并在顶部补充截至 `engine-v3.1-recovery-rc1` 的精确代码规模事实注记；
  2. 修复 `ROADMAP.md` 第 3 行 `file:///d:/Print-Platform/...` 死链；
  3. 在 `docs/architecture.md` 顶部补充“历史旧版快照，已过期，以根目录 `ARCHITECTURE.md` 及实际源码为准”的防误导警示，解决双权威冲突；
  4. 新建 `docs/development-log.md`，如实记录本次专项审计、架构设计与文档治理进展。

---

## 15. CLAUDE.md 内容迁移、删除及兼容性核验报告

本节基于对整个工作区文件树与全文字符串的实测核验（非推测）：

### 15.1 全量存在性与引用核验结果 `[已验证现状]`

1. **文件存在性核验**：全仓遍历确认，根目录及所有子目录下**均不存在 `CLAUDE.md`**（零命中）。
2. **引用关系核验**：全仓忽略大小写检索 `claude`（排除 `node_modules` / `dist`），共找到 9 处匹配，**其中引用 `CLAUDE.md` 的次数为 0**：

| 匹配文件 | 实际内容性质 | 是否涉及 `CLAUDE.md` 规范冲突 | 处置结论 |
|---|---|---|---|
| `.claude/launch.json` | 本地开发调试启动配置（启动 `npm run dev` 端口 3000，共 12 行） | 否（纯 IDE 工具启动器，不含开发规范） | **保留**（不影响 `AGENTS.md` 唯一权威地位） |
| `.dockerignore:11`、`backend/tests/test_ai_matrix_boundary.py:78` | 打包/扫描排除 `.claude` 目录 | 否 | **保留** |
| `docs/superpowers/plans/2026-11-19-pdf-compare-phases-3-5.md:3` | 历史计划文档首行 `> **For Claude:** REQUIRED SUB-SKILL...` | 否（历史计划归档文件） | 后续随历史文档归档，无需删改 |
| `PDF_COMPARISON_ARCHITECTURE_REASSESSMENT.md:339` | 外部模型横向对比表中提及 `Claude 3.7 / 4` 云 VLM | 否（产品调研名词） | **保留** |
| `A1_WIP_INVENTORY.md`、`A3_IMPLEMENTATION_REPORT.md` | 历史审计报告列出 `.claude/launch.json` 文件名 | 否 | **保留** |

### 15.2 内容迁移、删除结论与 Claude Code 兼容性方案

- **迁移与删除结论**：经核验，`CLAUDE.md` 在当前工作区**已提前清理完毕且无任何遗留规则或悬空引用**；**`AGENTS.md` 当前已是仓库内唯一的 AI Coding Agent 工程规范文件**，无需也不应虚构已不存在的 `CLAUDE.md` 迁移清单。
- **Claude Code / 多 Agent 工具长期兼容性策略 `[目标设计草案]`**：
  - **原则**：仓库内只维护**单一规则正文文件 `AGENTS.md`**，绝不同时手写维护两份内容重叠的 `AGENTS.md` 与 `CLAUDE.md`。
  - **兼容方案**：
    - 常规情况下，团队在 Claude Code / Codex / Cursor / Windsurf 等工具中统一约定以 `AGENTS.md` 为项目规则入口；
    - 若未来内网团队使用严格只自动读取 `CLAUDE.md` 的特定版本 Claude Code 客户端，可选择以下两种无漂移机制之一（二选一，纳入待决策项）：
      - 方案 A（推荐，零重复）：不创建 `CLAUDE.md`，在开发手册与团队全局 Claude 配置中指明“始终先阅读仓库根目录 `AGENTS.md`”；
      - 方案 B（极简指针）：若必须存在入口文件，仅允许一个 3 行只读指针（`@AGENTS.md` 或“本仓库所有规范唯一定义于 `AGENTS.md`，请直接遵循 `AGENTS.md`，禁止在此文件新增规则”），并通过 CI/脚本测试禁止该指针文件超过 5 行。

---

## 16. 核心文档职责边界、权威来源及引用关系

### 16.1 核心文档职责边界与唯一权威来源（Single Source of Truth） `[目标设计草案]`

| 文档 | 定位与唯一权威范围 | 明确禁止写入的内容 | 同步更新触发条件 |
|---|---|---|---|
| `README.md` | **项目总入口**：一句话定位、核心能力速览、本地运行与文档索引地图 | 长篇设计细节、完整 SQL/部署命令、历史审计流水账 | 新增一级能力模块或文档目录变更 |
| `PRODUCT.md` | **产品事实权威**：产品定位、用户角色、六大格式+保险专项功能边界、判定口径与业务验收标准 | 内部模块类名、CSS Token、底层算法细节、未评审设想 | 产品能力上线或业务验收口径变更 |
| `DESIGN.md` | **前端视觉与交互唯一权威**：设计令牌、排版、布局壳体（左侧导航+五区工作台）、组件与六大查看器交互规则 | 300+ 行历史变更流水账（移入 `development-log.md`）、后端架构描述 | 任何前端颜色/字体/间距/布局/组件模式变更（同 PR 同步） |
| `ARCHITECTURE.md` | **系统架构唯一权威**：总体分层、模块职责、数据模型总览、引擎/插件契约、并发隔离与安全边界 | 本地绝对路径、过时历史截图、未批准的纯提案草图 | 新增引擎/表结构/核心服务/安全或隔离架构变更 |
| `AGENTS.md` | **Coding Agent 工程铁律**：Fail-Closed 不变量、禁止触碰基线、多格式引擎契约底线、前端治理门禁与文档同步规则 | 长篇背景介绍、产品营销文案、部署操作步骤 | 新增/变更必须强制遵守的工程不变量 |
| `docs/DEPLOY_OFFLINE_LINUX.md` | **运维部署唯一权威**：Linux 离线打包、安装、非 root / systemd 启停、升级迁移、自检与回滚 | 已废弃的 Docker 方案、多套冲突包名、开发期临时命令 | 依赖清单、打包脚本、环境变量、端口或部署流程变更 |
| `docs/development-log.md` | **客观演进日志**：按日期记录真实已完成的代码、引擎、部署、文档与验收里程碑 | 未落地计划、营销口号、未来愿景 | 每个里程碑/版本/专项工作完成时追加 |
| `docs/adr/ADR-XXXX.md` | **重大架构决策记录**：记录关键取舍的背景、备选方案、结论与后果（不可篡改，变更则新增 superseded ADR） | 日常微小代码改动 | 引入新引擎技术栈、核心协议升级、数据库/安全架构重大变更 |

### 16.2 文档引用拓扑与 ADR 治理必要性评估

```text
                       README.md (总入口索引)
          ┌───────────────┼───────────────┬──────────────────┐
          ▼               ▼               ▼                  ▼
     PRODUCT.md     ARCHITECTURE.md   DESIGN.md    docs/DEPLOY_OFFLINE_LINUX.md
    (做什么/验收)    (怎么做/架构)    (长什么样)       (怎么离线部署)
          │               │               │                  │
          └───────────────┴───────┬───────┴──────────────────┘
                                  ▼
                  AGENTS.md (强制工程与同步约束)
                                  │
           ┌──────────────────────┴──────────────────────┐
           ▼                                             ▼
  docs/adr/ADR-*.md (重大决策)              docs/development-log.md (真实进度)
```

**ADR 引入评估结论**：**强烈建议引入轻量级 `docs/adr/`**（而非重型审批流）。原因：当前系统正从单格式 PDF 工具向多格式验证平台演进，涉及“协议契约设计”“两级隔离池”“AST 解析选型”“旧 API 兼容周期”“前端从顶栏迁移至左侧导航”等长期高影响决策；引入 1 页纸轻量 ADR（模板见 `drafts/ADR_TEMPLATE.md`）可防止新成员或 AI Agent 反复推翻既有技术取舍，同时显著减轻 `ARCHITECTURE.md` 与 `DESIGN.md` 的历史包袱。建议首批沉淀 4 篇 ADR：
- `ADR-0001`：统一多格式四层差异与覆盖率协议（兼容 PDF v3.1）
- `ADR-0002`：轻量与重型双级任务执行隔离调度架构
- `ADR-0003`：前端主导航从顶部栏演进为左侧可折叠五区工作台
- `ADR-0004`：公司内网离线多格式解析库选型（`lxml` / `markdown-it-py` / `tree-sitter` / `sqlglot`）

---

## 17. 分阶段实施路线及可并行工作线

遵循**“先稳基座与协议 → 再上高 ROI 格式与新工作台 → 再扩 Markdown/代码 → 最后收口治理与全量验收”**的渐进路线，确保每个阶段结束系统均处于**可运行、可回滚、保险存量业务零中断**的健康状态。

| 阶段 | 核心目标 | 后端工作线 (Track A) | 前端工作线 (Track B) | 治理与离线工作线 (Track C) | 阶段退出验收门禁 |
|---|---|---|---|---|---|
| **Phase 0：文档对齐与基线冻结**（1 周） | 评审并批准本专项设计与 6 份核心文档草案；冻结 `engine-v3.1-recovery-rc1` 基线决策 | 核验内网 Git 分支状态；清理遗留死代码影响面评估 | 评审五区工作台与左侧导航规范，更新 `u1DesignGovernance` 规则基线 | 正式合入修订后核心文档；归档根目录 14 份旧报告；落地 `docs/adr/` 首批 4 篇 ADR | 团队签署架构与 UI/UX 评审结论；核心文档零死链、零双权威 |
| **Phase 1：统一平台底座 + PDF 封装 + 左侧导航新壳体**（2–3 周） | 打通多格式公共核心，把现有 PDF 与保险业务无损接入新架构，不改 PDF 算法 | 新建 `compare_platform/`（协议/注册表/嗅探/两级调度/复核）、新增 `compare_tasks` 等 3 表迁移、封装 `pdf_engine.py`、开放 `/api/v1/compare/*` 且 100% 兼容 `/api/v1/pdf-compare/*` | 引入 `react-router` + `zustand`；落地 `AppShell`（左侧可折叠导航）+ 五区 `CompareWorkbenchShell`；平滑挂载现有 PDF 查看器、保险核验、跑批、台账与设置页（保留旧路由重定向） | 编写统一协议契约测试；保持 477 项后端既有回归与 `test_v31_*` 100% 通过 | 现有保单/说明书/批次业务全量回归 0 回归；新旧 API 判定结果 100% 一致；PDF 查看器流畅运行于五区布局 |
| **Phase 2：首批高价值多格式引擎（文本 + 结构化数据 + 图片）**（3–4 周） | 上线业务最急需的 TXT / JSON / XML / YAML / CSV / 图片 对比能力与人工复核闭环 | 实现 `text_engine`、`structured_engine`、`image_engine`（复用 `visual.py`/`ocr_qr.py`）；实现统一人工复核与 JSON/HTML/CSV 报告导出 | 实现「新建对比任务页」动态策略表单 + `TextDiffViewer` + `StructuredDataViewer` + `ImageDiffViewer`（滑块/叠层/热力/OCR）+ 右侧统一复核卡 | 拉取 Phase 1–2 新增离线 wheel（~8 MB）；更新离线打包脚本与 `offline_selfcheck.py`；建设首批 3 格式 Golden 样本集 | 3 类新格式单测/安全测试（XXE/YAML炸弹/图炸弹/编码乱码 Fail-Closed）100% 通过；离线包增量 ≤ 10 MB |
| **Phase 3：进阶格式（Markdown + 代码）与巨石组件瘦身**（3–4 周） | 补齐 6 大核心格式，并完成遗留前端巨石组件治理与系统诊断升级 | 实现 `markdown_engine`（`markdown-it-py` + `nh3`）与 `code_engine`（`tree-sitter` 5 语言 + `ast` + `sqlglot`）；清理经核验无引用的历史 `batch_xml.py` | 实现 `MarkdownDiffViewer`（大纲+安全渲染）与 `CodeDiffViewer`（AST 大纲+分栏）；拆分 `BatchJobsPanel`/`VerificationRecordsPanel`/`WorkbenchSettingsPanel` 与 `index.css`；上线引擎管理与运行诊断面板 | 拉取 `tree-sitter`/`sqlglot`/`markdown-it-py` manylinux wheel（~20 MB）；内网全量包与增量包实战演练 | 6 大格式全量达标；XSS/AST 降级 Fail-Closed 验证通过；无巨石单文件继续膨胀 |
| **Phase 4：内网现场验收与性能/稳定收口**（2 周） | 完成公司内网真实 Linux 环境、MySQL/Oracle/S3 与大样本端到端验收 | 执行 Linux 原生 `pytest`、4 核 8 GiB 30s 真实保单连续 3 轮性能基线与并发压测 | 浏览器多分辨率（1366/1440/1920/2560）与长文档虚拟滚动性能验收 | 产出正式 `v2.0` 离线发布包、内网验收签署报告与运维手册定稿 | 所有 Gate A/B/C 验收闭环通过，进入准生产/生产发布 |

**可并行工作线说明**：在 Phase 1 锁死 `unified-diff-protocol-v1.0`（JSON Schema + TypeScript 类型 + Mock Fixture）后，**Track A（各格式后端引擎）**与 **Track B（各格式前端查看器）**以及 **Track C（离线 wheel 校验与 Golden 测试样本建设）**即可完全解耦并行推进，大幅缩短交付周期。

---

## 18. 测试、验收及回滚方案

### 18.1 分层测试矩阵 `[目标设计草案]`

1. **存量保护回归（零容忍门禁）**：
   - 后端全部既有测试（含 `test_v31_*`、RBAC/CSRF、UploadGuard、Batch/Outbox、Matrix-Only AI 边界）**100% 通过**；
   - `backend/tests/ground_truth/baseline/` 冻结基线 **零改动、指标零回退**；
   - 前端 `u1DesignGovernance.test.ts` 与既有 63 项测试全部通过（按批准后的新 `DESIGN.md` 同步门禁规则）。
2. **多格式引擎专项 Golden 测试与对抗测试**：
   - 每种新格式均建立独立 `backend/tests/fixtures/multi_format/<format>/` 样本库，覆盖：完全一致、实质修改、格式/空白噪音、编码异常、语法损坏、超大/超深边界、以及安全对抗样本（XXE、YAML 炸弹、解压炸弹、Markdown XSS/外链注入、CSV 公式注入）；
   - **Fail-Closed 强制契约测试**：验证任一格式发生解析错误、编码替换符、OCR 异常、AST ERROR 节点或超限跳过时，绝不返回 `PASS`。
3. **契约与跨端联调测试**：
   - 自动校验后端输出的 `UnifiedCompareResult` 严格符合 JSON Schema，且 6 类查看器均可消费对应 `UnifiedAnchor` 完成精确定位；
   - 核验新旧 API 双轨一致性（同一对保单经 `/api/v1/pdf-compare/tasks` 与 `/api/v1/compare/tasks` 得到等价的 `finalVerdict` 与 `coreChecks`）。
4. **内网离线环境与性能回归验收**：
   - 在断网 Linux x86_64 虚拟机/宿主机上分别验证 `systemd` 与非 root `offline-nohup.sh` 全量安装、增量升级与 `offline_selfcheck.py`；
   - 性能测试严格遵循 `AGENTS.md` 规定：使用授权哈希真实样本、同一硬件预算、记录提交到终态全链路耗时，连续 ≥ 3 轮验证，禁止缓存终态或缩减覆盖通道。

### 18.2 分层回滚方案 `[目标设计草案]`

| 回滚层级 | 触发条件 | 回滚操作 | 数据安全保障 |
|---|---|---|---|
| **引擎级开关降级** | 某个新格式引擎（如 `code_v1` AST 解析）在内网特定样本上出现异常 | 在系统设置/环境变量禁用该引擎注册位（如 `COMPARE_DISABLED_ENGINES=code_v1`），不影响其他 5 类引擎与保险主业务 | 零停机、秒级生效 |
| **前端路由/工作台回退** | 新工作台壳体在特定内网浏览器版本出现兼容缺陷 | Phase 1 保留旧 `/api/v1/pdf-compare/*` 完整契约；回退前端静态 `dist/` 目录即可恢复旧版界面 | 后端数据与台账完全兼容 |
| **整包版本回滚** | 升级后出现数据库迁移或运行时阻塞故障 | 切回 `current -> releases/<prev_version>` 软链重启服务；所有新表与可空列遵循“只增不删、向后兼容”原则，旧版本代码可安全运行于升级后数据库 | 升级前备份库表，零历史数据丢失 |

---

## 19. 风险、技术局限及待决策事项

### 19.1 主要技术风险与现实局限

1. **PyMuPDF AGPL-3.0 许可证合规边界（存量已知）**：继续以内部自用系统方式部署，不对外分发修改后的闭源衍生品；新增引擎一律选用 MIT/Apache-2.0/BSD 宽松许可证库。
2. **代码 AST 与 SQL 方言覆盖极限**：`tree-sitter` 与 `sqlglot` 对绝大多数标准 Python/Java/JS/TS/Oracle/MySQL 语法精准度极高，但对高度定制化的存储过程、宏模板或语法不完整片段仍可能出现局部解析降级——**对策**：Fail-Closed 透明标注 `DEGRADED` 并保留完整文本/Token 对比，不做“100% 全能静态分析”的虚假承诺。
3. **图片对比对强光照/强透视畸变扫描件的局限**：ORB+ECC 仿射配准擅长处理扫描件轻微平移、旋转与缩放，但对严重折皱、阴影或非刚性形变拍照件仍可能产生较多视觉噪点——**对策**：提供清晰容差预设并结合局部 OCR 文本层对照，引导人工复核。
4. **单机 4 核 8 GiB 硬件下的重型并发天花板**：即便引入两级隔离池，PDF 与大图 OCR 的并发能力仍受物理内存与 CPU 限制——**对策**：维持重型槽位受宿主硬件自动限流 + HTTP 429 背压 + 排队状态透明提示。
5. **内网非 root + 旧 glibc 兼容性风险**：若目标 Linux 宿主机 glibc 低于 `2.17`（极老 CentOS 6 等），部分 `manylinux_2_17` wheel 将无法加载——**对策**：务必在 Phase 0 先核实目标机真实 `ldd --version` 与内核版本。

### 19.2 待确认环境项与待团队决策清单（Decision Register）

#### A. `[待确认环境项]`（需运维/项目团队现场补充）
1. **Git 仓库与分支基线**：当前容器缺少 `.git` 目录，需在实际 Git 仓库核实当前开发基线是否已合入 `candidate/engine-v3.1-recovery-win`（`1bce595`）并解除 `ENGINE_BASELINE_VERIFIED=BLOCKED`。
2. **目标内网 Linux 宿主机规格**：OS 发行版与版本、`glibc` 版本、CPU 核数、可用内存、磁盘空间、是否有 `root` 权限或必须走非 root `nohup`。
3. **目标内网浏览器环境**：内网办公机 Chrome / Edge 最低版本（决定前端 CSS/JS 打包目标与 Canvas/Virtual Scroll 兼容性）。
4. **内网真实 MySQL / Oracle / S3 与 SMTP 联通性**：以及 `FINAL_CANDIDATE_RELEASE_AUDIT.md` 中标注缺失的 4 个审计/DBA 文件是否仍需补齐。
5. **`.gitignore:33` 规则确认**：当前 `.gitignore` 第 33 行全局忽略 `development-log.md`，需确认是否调整为允许追踪 `docs/development-log.md`。

#### B. 待评审业务与架构决策项

| 编号 | 待决策事项 | 推荐选项 | 备选选项 | 影响范围 |
|---|---|---|---|---|
| **DEC-01** | **Phase 1–3 格式上线节奏** | 先封装 PDF，Phase 2 上线「文本 + 结构化数据 + 图片」，Phase 3 上线「Markdown + 代码」 | 6 大格式一次性齐发（周期长、风险集中） | 排期与离线包测试 |
| **DEC-02** | **统一任务表演进策略** | 新建 `compare_tasks` 表 + `/api/v1/pdf-compare/*` 兼容代理（结构最清晰、零污染存量） | 直接在 `pdf_compare_tasks` 上加字段改造（耦合重） | DB 迁移与 API 兼容 |
| **DEC-03** | **代码查看器前端组件路线** | 轻量虚拟滚动分栏 + 离线语法高亮（包体小、完全贴合 Cut-Glass） | 引入 `@codemirror/merge` 或 Monaco（重、样式定制成本高） | 前端体积与体验 |
| **DEC-04** | **左侧导航对旧 `DESIGN.md` 的更新与 `u1DesignGovernance.test.ts` 同步** | 批准 `DESIGN.draft.md` 成为新前端规范，延续 Cut-Glass 令牌并放开五区全宽工作台 | 维持 `max-w-[1280px]` 居中顶栏（无法容纳多格式） | 前端 UI/UX |
| **DEC-05** | **Claude Code 兼容性文件策略** | 保持仓库无 `CLAUDE.md`，统一使用 `AGENTS.md` | 增加 3 行只读 `CLAUDE.md` 指针指向 `AGENTS.md` | Agent 协作规范 |
| **DEC-06** | **根目录 14 份历史报告归档** | 在 Phase 0 统一移入 `docs/archive/2026-reports/` | 保留在根目录不动 | 仓库整洁度 |
| **DEC-07** | **历史遗留 XML 代码（`batch_xml.py` / `XmlInspectorModal.tsx` 等）处理** | 核验零外部引用后在 Phase 2 随 `structured_v1` XML 引擎上线同步移除 | 长期保留不动 | 代码可维护性 |

---

## 20. 总体结论及下一步实施建议

### 20.1 总体结论

1. **现有 CIVS 具备极强的演进底座**：经过深度审计，`engine-v3.1-recovery-rc1` 的五层 PDF 架构、四层不可变证据协议、10 通道 Fail-Closed 覆盖率账本、`final_verdict.py` 权威判定、Track S1/S2 RBAC+Cookie+CSRF+4层上传防护、R1/L1 分布式锁与事务 Outbox、`execution_governance.py` 进程与内存治理，以及成熟的无 Docker Linux 离线打包体系，**已构成了企业级对比平台最难建设的 70% 核心基础设施**。
2. **演进的核心不是推倒重来，而是“抽离公共底座 + 保护 PDF 皇冠明珠 + 升级五区工作台 + 补齐结构化文档治理”**：通过引入 `compare_platform` 注册表与统一四层协议，CIVS 可以仅增加 ~21–31 MB 离线依赖的极小代价，平滑进化为覆盖 **PDF / 图片 / 文本 / Markdown / 代码 / 结构化数据** 的统一高精度内容对比与验证平台，同时 **100% 保护并强化保险电子保单、产品说明书与多源跑批专项能力**。
3. **文档与工程治理已理清基线**：核实 `CLAUDE.md` 已不存在且无残留引用，`AGENTS.md` 已是唯一 Agent 规范；针对 `ARCHITECTURE.md` / `ROADMAP.md` / `docs/architecture.md` 的死链与双权威冲突已完成精准修复与草案沉淀。

### 20.2 立即执行的下一步实施建议（Actionable Next Steps）

1. **召开专项设计评审会（1–2 天）**：团队审阅本报告与 `docs/proposals/multi-format-platform/drafts/` 下的 6 份核心文档修订草案，逐项拍板第 19.2 节的 `DEC-01 ~ DEC-07`，并补齐目标内网 Linux 宿主机与 Git 基线信息。
2. **启动 Phase 0 治理落库（第 1 周）**：批准后将 6 份草案正式升级为现行核心文档，落地 `docs/adr/ADR-0001~0004`，归档旧版 `docs/architecture.md` 与根目录历史阶段报告，并根据决定调整 `.gitignore:33` 使 `docs/development-log.md` 纳入版本控制。
3. **优先交付 Phase 1（第 2–4 周）**：先冻结 `unified-diff-protocol-v1.0` 前后端契约，落地统一对比平台底座、`pdf_v31` 薄封装与「左侧可折叠导航 + 五区工作台」新前端壳体，确保全部既有 477+ 后端测试与 63+ 前端测试绿灯后再开启 Phase 2 新增引擎并行开发。

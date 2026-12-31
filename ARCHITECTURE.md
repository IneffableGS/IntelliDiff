# IntelliDiff（瑞智核芯 • 智核比对）— 当前技术架构（ARCHITECTURE）

> **文档基线**：本正文保留仓库 `HEAD = 084e0c8` 静态架构基线快照；最新产品边界与演进状态请同时参阅 [PRODUCT.md](PRODUCT.md)、[ROADMAP.md](ROADMAP.md) 及 [AGENTS.md](AGENTS.md)。  
> **2026-12-02 ~ 2026-12-09 增量落地摘要（最新引擎 `engine-v3.0`）**：
> - **v2.0 底座封板（2026-12-02）与五大短板补漏（2026-12-06）**：① 全局 DP 对齐、双通道安全配准、不可变 `DifferenceEvidence`、三维可信度与严格 Fail-Closed 四态裁定；② `objects.py` 零渲染 PDF 对象检查及零第三方依赖国密 SM2/SM3 密码学验签、多 `SignerInfo` 与防阴影攻击校验；③ `/SMask` 透明合成、OCR 表格重建、矢量二维码/勾选框/红蓝印章；④ 单文档 `spawn` 子进程隔离、批量按槽位单 Worker 进程池、`coreChecks` 后端单源化、`scipy>=1.11` 显式声明及 `gt-v1.0.0` 三层评测体系。
> - **Engine v3.0 五层轻量化高精度演进（Phase 0–4 已落地，Phase 5 真实生产压测待执行）**：收敛为自底向上单向依赖的五层能力架构（**L5 资源与运行时基础层 → L4 原生 PDF 确定性检测层 → L3 逻辑文档理解层 → L2 确定性风险裁决层 → L1 差异解释与审计层**），新增 `feature_flags.py`、`chrome_stripper.py`、`logical_doc.py`、`logical_flow.py`、`vector_table.py`、`char_bbox.py`、`layout_health.py`、`diff_cards.py`；实现零模型多页高频聚类剥离页眉/页脚/边栏、章节锚点跨页逻辑流、`get_drawings()` 矢量拓扑/斑马纹建表与表头单位强检、矢量印章 150 DPI 局部 ROI、`seqno` 矢量遮挡、双视觉模式（`native_roi_fast` 默认 / `strict_full_raster` 回滚）、按需 `rawdict` 字符级精确框、排版健康度体检（重叠/截断/样式退化）、同句修订卡片（`diffCards[]`）+ 五级低噪分层（`noiseTier`）与受控内网 LLM 语义折叠缓存；80 页合成原生保单基准耗时由 `124.4s` 降至 `16.6s`（-86.7%），全页光栅化由 `480` 次降至 `0` 次，峰值 RSS `164.2 MB`。规划详文见 [2026-12-07-insurance-pdf-diff-engine-v3-plan.md](docs/superpowers/plans/2026-12-07-insurance-pdf-diff-engine-v3-plan.md)。
> - **真实大文档精准降噪、超时根治与异步实时进度（2026-12-07 增量加固）**：① `graphics.py` 对 ≥45% 面积大图与扁平光栅 vs 密集矢量轮廓页延迟至渲染像素空间局部定位并去重堆叠重复 `XRef`，局部图像差异转为可读中文描述；`RealPdfDualViewer.tsx` / `pdfCompareHelpers.ts` 对 >50% 面积或整页技术类差异默认不铺半透明红底（仅选中时细虚线外框）；② `visual.py` 落地全局仿射 + 非白边内容边界对齐、分块模糊 NCC + 字符级子窗口防漏报护栏、灰度 SSIM、下采样 `findTransformECC`（`max_side<=640`），并与 `compare_visual` 共享 96 DPI `registration_cache` 消除重复配准（真实 66p vs 68p 视觉阶段由 `84.70s` 降至 `27.05s`）；③ `ocr_qr.py` 修复 `import paddleocr` 注入 `OMP_NUM_THREADS=1` 节流缺陷并将 200 DPI OCR 页二维码扫描降采样至 150 DPI；④ `pdf_compare_store.py` / `App.tsx` 切换为异步入队（`?async=true`）+ 1.2s 轮询实时进度/OCR 页数 + 切换/卸载自动 `/cancel` 强杀旧子进程，单文档超时与 Nginx 对齐为 `480s / 540s` 并透传真实失败原因（保持 Fail-Closed 语义）。
> - **AI 调用可观测性、批量邮件源 JSON 附件与全页性能深度治理（2026-12-09 增量落地）**：① 补齐全链路真实 AI 调用追踪（`model_scene.py`、`final_verify.py`、`vision.py`、`llm_triage.py`、`semantic.py`、`engine.py`、`GET /api/v1/pdf-compare/ai-invocations`），前端新增默认折叠独立展开的 `ComparisonJsonPanel` 与 `AiObservabilityPanel`；② 批量任务邮件推送新增 `attachSourceJson` 开关、`GET /api/v1/batch/jobs/{job_id}/email-attachment-summary` 与 `POST /api/v1/batch/jobs/{job_id}/email-notifications`，附带后端完整源 JSON 并在发送前强校验 `ready` 状态与任务 ID 一致性；③ 针对本地部署每页耗时过长与超时问题，显式向 `pymupdf.table.find_tables` 传入 `use_layout=False` 消除隐式 ONNX 布局推理、重构矢量线段单次提取与拓扑优先建表、实施有界分块并行视觉比对与 `uint8` 饱和差分、为 `DocumentSession` 补充实例锁及全局 `_PDFIUM_LOCK` 修复 `pypdfium2` 并发崩溃、修复 RapidOCR 误跑 `cls` 模型并启用交互模式按差异落盘热力图（40 页密集表合同 `31.43s → 4.56s`，70 页合同 `8.20s`）。
> - **2026-12-14 当前工作区实测基线注记（`engine-v3.1-recovery-rc1`）**：下文第 1–7 节仍保留早期 `084e0c8` 快照细节（例如旧文称 15 个引擎文件与 12 张表）。截至 `2026-12-14`，实际代码已演进至 `engine-v3.1-recovery-rc1`（`coverage-contract-v3.1`、`diff-event-ir-v1.0`）：`backend/app/services/pdf_compare/` 实际包含 **33 个模块**、`doc_policies/` 包含 7 个模块、ORM 模型与 Alembic（`0001`–`0007`）实际维护 **19 张表**（含 `service_accounts`、`distributed_locks`、`notification_outbox`、`ai_invocation_logs`、`legal_holds`、`file_cleanup_audits`、`qingcloud_pdf_downloads`），认证鉴权已全面升级为默认拒绝型 `RbacCsrfMiddleware` + `HttpOnly Cookie/CSRF` + `ServiceAccount`（废止 `X-Operator-Name` 与 `ADMIN_ACCESS_TOKEN`），并落地 4 层流式上传限流与 `final_verdict.py` 单一权威裁决。最新审计证据请同步参阅 [FINAL_CANDIDATE_RELEASE_AUDIT.md](docs/audit/FINAL_CANDIDATE_RELEASE_AUDIT.md) 与 [ENGINE_V3_1_RECOVERY_ACCEPTANCE_REPORT.md](docs/audit/ENGINE_V3_1_RECOVERY_ACCEPTANCE_REPORT.md)。
> - **2026-12-25 Document AI（PaddleOCR-VL-1.8 / PP-OCRv5）独立适配层合入主干注记（`v1.0.0-docai-off-rc1`，默认强制关闭）**：经 PR #7 正式合入 `backend/app/services/document_ai/`（12 个隔离模块，含配置契约指纹、跨进程状态账本/互斥锁、远端忙碌 Fail-Closed 保护、单并发熔断、结果归一化与持久化调度器）、`backend/app/api/v1/document_ai.py`（8 条 `/api/v1/document-ai/*` 路由，OpenAPI 快照同步至 `118` 路由，纳入 4 角色 RBAC 与双提交 CSRF）、FastAPI 生命周期挂载、`pdf_compare_store.py` 自动触发钩子及前端 `DocumentAiStatusPanel` / `DocumentAiEvidenceDrawer`。**严格保持冻结 `pdf_compare/*`、`execution_governance.py` 及 `ground_truth/baseline/*` 0 字节修改、0 新增数据库表/DDL、默认全关（`DOCUMENT_AI_ENABLED=false`、`MODE=off`、`BATCH_ALLOWED=false`、`AUTO_TRIGGER=false`、`VL_ALLOWED_IN_SYNC=false`，零外调零后台线程）**。Phase 4 智能路由策略与无泄漏评估基准独立封存于 `feat/phase4a-intelligent-verification-eval`（Tag：`phase4-final-eval-20261225`），未进入 `main` 或生产运行目录；`IV-01 ~ IV-07` 内网真机验收继续保持 **`DEFERRED`**，详见 [PADDLEOCR_VL_INTEGRATION.md](docs/PADDLEOCR_VL_INTEGRATION.md)。
> - **2026-12-26 Document AI 性能优化 V2 架构升级注记（已合入 `main`）**：在 `backend/app/services/document_ai/` 独立适配层内新增 `roi_renderer.py`、`router_v2.py`、`strategy/insurance_domain.py`、`persistent_cache.py`、`single_flight.py`、`api_capabilities.py` 与 `budget_telemetry.py`，新增管理员缓存清理路由 `POST /api/v1/document-ai/cache/clear`（OpenAPI 路由 `118 → 119`）。
> - **2026-12-31 `v1.1.0-rc.1` 主干研发收口注记（Strict PDF 严格核验 + P0 双轨页面映射 + Document AI V3.1 + 全格式跨进程取消）**：PR #9 / #10 / #11 已自底向上合入 `main`：① 新增 `strict_policy.py` 与 `strict_visual.py`（6/42 受控授权核心文件修改、36/42 零字节不变），实现容错/严格双策略隔离、独立可扩展文档规范、三层严格位置/字号容差、双模 600 DPI 1-bit `ImageMask` 解耦主链与 P0 严格双轨页面映射（Track A 物理页序 + Track B 内容关联 + 稀有资产锚点 + 确定性有界回退）；② 整合 Document AI V3.1（`profiler.py`、`visual_prescreen.py`、`imagemask_comparator.py`、`coordinate_chain.py`、`evidence_fusion.py` 与 5 条 RBAC 文档画像 API，OpenAPI 路由 `119 → 124`，严格保持默认关闭 `DOCUMENT_AI_ENABLED=false` / `MODE=off` / `MAX_CONCURRENCY=1`）；③ 落地全格式通用取消框架（`compare_platform/cancellation.py` + `StopCompareButton.tsx`，支持协作检查点、跨进程 DB 取消轮询与 `_workerClaimId` Worker Fencing）。当前为发布候选版本（`RELEASE_CANDIDATE_READY=YES`、`PRODUCTION_READY=NO`），详文见 [PDF_STRICT_VERIFICATION_ENGINE_REPORT.md](docs/PDF_STRICT_VERIFICATION_ENGINE_REPORT.md) 与 [DOCUMENT_AI_V3_ARCHITECTURE_AND_BENCHMARK.md](docs/DOCUMENT_AI_V3_ARCHITECTURE_AND_BENCHMARK.md)。
> **阅读约定**：严格区分 **已实现**、**部分实现**、**仅有接口/默认未启用**、**尚未实现** 与 **遗留兼容未启用**，不将规划设计写成既成事实。演进规划见 [ROADMAP.md](ROADMAP.md)，前端视觉规范见 [DESIGN.md](DESIGN.md)。

---

本版 AI 集成以 [Matrix-Only 审计](docs/ai-matrix-audit.md) 为准。应用、内网依赖和真实保单的验收门槛见 [内网验收交接清单](docs/INTRANET_ACCEPTANCE_1.0.0.md)。

## 1. 项目概述

### 1.1 定位与核心目标

`Print-Platform`（「瑞智核芯•电子保单核验工作台」）是一个聚焦**保险电子保单双版本 PDF 对比质检**的单机/内网 Web 工作台。系统面向质检复核人员，对「打印服务商 PDF（`old_pdf`）」与「打印平台 PDF（`new_pdf`）」进行内容、版式、表格、图形、二维码与像素视觉比对，辅助定位缺陷页码与坐标框、固化局部对比截图、管理差异豁免白名单，并将手工上传验证与青云对象存储批量验证统一收敛至验收台账。

### 1.2 主要能力现状矩阵

| 能力域 | 实现状态 | 实际落地边界与代码依据 |
|---|---|---|
| 认证门禁与操作审计 | **已实现** | `/login` 会话登录（`users` / `sessions`）、可选 `ADMIN_ACCESS_TOKEN` 写保护、全量 `audit_logs` 审计 |
| 前端双屏预览与本地 OCR | **已实现** | React + `pdfjs-dist` 双屏渲染、同步滚动、百分比差异高亮框、配准前后热力图切换、纯图页 `Tesseract.js` 与 `jsQR` |
| 后端双 PDF 确定性比对引擎 | **部分实现** | `backend/app/services/pdf_compare/`：单次打开缓存、原生文字/样式/多栏排序、表格重建与跨页拼接、200 DPI 离线 PaddleOCR + `zxing-cpp`、页面匹配、双通道视觉配准（缺独立未配准证据通道）、结构去重（缺不可变原始证据链） |
| 核心 15 字段抽检与 AI/规则终验 | **已实现** | `batch_verify.py` / `pdfReconciler.ts` 提取 15 项保单核心字段；`final_verify.py` 调用内网 `GLM-5.3-Flash`（不可用时降级规则终验 + 硬关键字段护栏） |
| 白名单豁免与证据裁剪固化 | **已实现** | `ignore_rules.py`（字段与页码+归一化区域容差，标记 `exempted` 不删审计行）；`evidence_crop.py` 独立固化局部 WebP/PNG 截图至 `.data/evidence/` |
| 批量对象存储无人值守跑批 | **已实现** | `batch_runner.py` + `batch_worker.py`（`ProcessPoolExecutor` 子进程隔离、超时硬杀、MySQL `GET_LOCK`、跨批 `WAITING_PAIR`/`REPAIRED` 自愈、指纹防重跑、P1/P2/P3 邮件告警） |
| 验收台账与分轨质量看板 | **已实现** | `records.py` + `analytics.py`：软删除回收站、同合同多轮演化对比、带图 ZIP/离线 HTML 导出、`MANUAL` vs `BATCH_S3` 分轨统计 |
| 主引擎逐差异语义复核 | **仅有接口 / 默认未启用** | `semantic.py:run_semantic_verification` 已实现并带数字防幻觉护栏，但 `engine.py` 默认 `enable_semantic_verify=False`，生产主链路未开启 |
| PDF 内部对象与数字签名检查 | **尚未实现** | `extract.py` 仅读取 4 项元数据字段用于展示；批注、AcroForm、链接、附件、OCG 图层、五盒几何及数字签名/国密签章校验均未实现 |
| Ground Truth 标准化评测体系 | **尚未实现** | `test_pdf_compare_metrics.py` 仅含 13 组内存合成小样本；缺少标准化标注规范、独立盲测集与基线回归指标 |
| XML 三方比对 | **遗留兼容未启用** | 仓库保留 `batch_xml.py`、`diffEngine.ts` 及 `xml_*` 兼容字段，当前手工与批量业务链路均已收敛为双 PDF 对比 |

---

## 2. 技术栈

下表同时列出配置文件声明范围与当前本地环境实测版本（数据源于 `package.json`、`backend/pyproject.toml` 与运行时查询）：

| 层级 | 组件 / 依赖 | 声明要求 | 当前环境实测版本 | 实际用途与备注 |
|---|---|---|---|---|
| **前端** | Node.js / TypeScript | `>=22.18.0` / `^7.0.2` | `v24.13.0` / `7.0.2` | 前端工程构建与静态类型检查 |
| | React / Vite / Tailwind CSS | `^19.0.1` / `^8.3.0` / `^4.3.3` | `19.3.1` / `8.3.8` / `4.3.5` | SPA 工作台视图与 CSS `@theme` 切割玻璃样式体系 |
| | `pdfjs-dist` / `tesseract.js` / `jsqr` | `4.10.38` / `^7.0.0` / `^1.4.0` | `4.10.38` / `7.0.0` / `1.4.0` | 浏览器侧 PDF 渲染、CTM 图像位置解析、纯图本地 OCR 与二维码解码 |
| | `lucide-react` / `tsx` | `^0.546.0` / `^4.21.0` | `0.546.0` / `4.23.15` | 图标与 `node:test` 前端单元测试运行 |
| **后端框架** | Python / FastAPI / Uvicorn | `>=3.11` / `>=0.115` / `>=0.32` | `3.11.9` / `0.163.1` / `0.54.0` | REST API 托管与生产态静态资源托管 |
| | SQLAlchemy / Alembic / Pydantic | `>=2.0` / `>=1.14` / `>=2.6` | `2.1.8` / `1.20.1` / `2.14.3` | ORM 映射、连接池与配置校验（`pydantic-settings 2.16.3`） |
| **PDF / CV / OCR** | `pymupdf` | `>=1.24.14,<2` | `1.28.2`（Linux 离线轮子 `1.26.0`） | 核心 PDF 解析、文本/字体/坐标提取、图元提取、页面渲染 |
| | `pdfplumber` / `pypdfium2` | `>=0.11` / 可选 `>=4.30` | `0.11.10` / `5.15.2` | 无线/复杂表格补充提取；`DocumentSession` 可选 `pdfium` 渲染通道 |
| | `opencv-python-headless` / `numpy` | `>=4.8` / `>=1.26` | `5.1.0.95` / `2.4.6` | ORB/SIFT+RANSAC 与 ECC 配准、SSIM、残差连通域、热力图 |
| | `rapidfuzz` / `zxing-cpp` | `>=3.9` / `>=2.2` | `3.14.6` / `3.1.1` | 页面相似度、条款编辑距离、列名模糊匹配与 200 DPI 条码解码 |
| | `scipy` / `Pillow` | **未在 `pyproject.toml` 显式声明** | `1.17.1` / `13.0.0` | `tables.py` 匈牙利算法直接导入 `scipy`；`evidence_crop.py` 直接导入 `PIL` |
| | `paddleocr` / `paddlepaddle` | 可选 `>=2.7,<3` / `>=2.6,<3` | `2.10.0` / `2.6.2` | 离线 CPU 版 PP-OCRv4（模型固化于 `backend/vendor/paddleocr/`） |
| **存储与基础设施** | MySQL / `pymysql` / `cryptography` | `>=1.1` / `>=42` | `1.2.4` / `50.0.2` | 默认主库 MySQL 8.0+（`utf8mb4`）；单测与离线支持 SQLite WAL 回退 |
| | `boto3` / `apscheduler` | 可选 `>=1.34` / `>=3.10` | `1.44.7` / `3.11.3` | 青云 S3 对象存储客户端（支持 `DiskS3Storage` / `FakeS3Storage`）与 Cron 调度 |
| | 私有化 AI 基座（`GLM-5.3-Flash`） | 标准库 `urllib.request` | — | 内网瑞博士场景接口（纯环境变量注入地址、域代码与密钥） |
| | 测试与部署 | `pytest>=8.3` / `httpx>=0.27` | `9.2.0` / `0.28.1` | `start.bat` / `start.ps1` / `start.sh`、`systemd`、Docker Compose |

---

## 3. 整体架构

系统采用**前后端分离、API 进程单机一体化托管**架构：开发期 Vite（`127.0.0.1:3000`）代理 `/api` 至 FastAPI（`127.0.0.1:8011`）；生产单机模式由 FastAPI 托管 `dist/` 静态资源，或通过 Nginx 容器反向代理。

```mermaid
flowchart TD
    subgraph FE["1. 浏览器展示与预检层 (React SPA)"]
        UI["工作台页面: 对比验证 / 批量任务 / 验收台账 / 设置 / 更新日志"]
        PJS["pdfBrowser.ts + pageElements.ts + pdfReconciler.ts (本地预览与15字段初核)"]
    end

    subgraph API["2. API 接入与认证审计层 (FastAPI /api/v1)"]
        AUTH["auth.py + deps.py (Cookie/Bearer 会话 + X-Admin-Token + X-Operator-Name)"]
        ROUTES["router.py: 10组业务路由 + audit_logs.py"]
    end

    subgraph BIZ["3. 业务编排与质量治理层"]
        STORE["pdf_compare_store.py (同步/ThreadPool异步比对任务与取消)"]
        BATCH["batch_scheduler.py -> batch_runner.py -> batch_worker.py (ProcessPoolExecutor) -> batch_pipeline.py"]
        GOV["ignore_rules.py (白名单) + final_verify.py (终验) + evidence_crop.py (截图固化) + alert_notify.py (邮件)"]
    end

    subgraph CORE["4. 双 PDF 确定性比对内核 Engine v3.0 (backend/app/services/pdf_compare/)"]
        ENG["engine.py: compare_pdf_bytes + feature_flags.py (10项回滚开关)"]
        L5["L5 运行时: session.py (单次打开/有界LRU/阶段释放)"]
        L4["L4 原生检测: extract/normalize/graphics(矢量印章ROI+遮挡)/ocr_qr(ROI解码)/objects(SM2/SM3)/visual(双模式)"]
        L3["L3 逻辑理解: chrome_stripper -> logical_doc -> logical_flow + vector_table + layout_health"]
        L2["L2 确定性裁决: evidence + fusion + verdict_contract + doc_policies + semantic"]
        L1["L1 只读解释: char_bbox + diff_cards(五级低噪) + llm_triage(缓存语义折叠)"]
        ENG --> L5 --> L4 --> L3 --> L2 --> L1
    end

    subgraph INFRA["5. 持久化与外部集成层"]
        DB[("MySQL 8.0+ / SQLite\n12张业务表")]
        FS[".data/ (pdf-compare / evidence / batch-tmp / diagnostics)\n只读合约目录 oldContracts/ newContracts/"]
        EXT["青云对象存储 (S3 API) | 内网瑞博士 AI 基座 (GLM-5.3-Flash) | SMTP"]
    end

    UI --> PJS
    UI -->|HTTP /api/v1| AUTH --> ROUTES
    ROUTES --> STORE & BATCH & GOV
    STORE --> ENG
    BATCH -->|"batch_verify.py"| ENG
    BATCH --> GOV
    ENG --> L5
    STORE & BATCH & GOV --> DB & FS
    BATCH --> EXT
    GOV --> EXT
```

---

## 4. 模块划分与职责边界

### 4.1 前端核心模块（`src/`）

- **应用入口与路由**：[App.tsx](src/App.tsx)（全局状态、登录拦截、双 PDF 上传与同步触发后端比对、手工归档编排）、[workbenchRoutes.ts](src/workbenchRoutes.ts)（资源路由映射及 `/analytics`、`/contracts` 兼容别名）。
- **核心业务组件（`src/components/`）**：
  - 对比工作台：[ThreeWayUploadPanel.tsx](src/components/ThreeWayUploadPanel.tsx)、[RealPdfDualViewer.tsx](src/components/RealPdfDualViewer.tsx)（双画布同步缩放/滚动、百分比红框高亮、热力图切换、逐页差异与 4 列核心字段矩阵）、[PageElementsInspector.tsx](src/components/PageElementsInspector.tsx)。
  - 跑批、台账与治理：[BatchJobsPanel.tsx](src/components/BatchJobsPanel.tsx)、[VerificationRecordsPanel.tsx](src/components/VerificationRecordsPanel.tsx)、[AcceptanceAnalyticsSection.tsx](src/components/AcceptanceAnalyticsSection.tsx)、[WorkbenchSettingsPanel.tsx](src/components/WorkbenchSettingsPanel.tsx)、[QuickExemptControl.tsx](src/components/QuickExemptControl.tsx)、[AuditLogsModal.tsx](src/components/AuditLogsModal.tsx)、[RoadmapPanel.tsx](src/components/RoadmapPanel.tsx)。
- **浏览器解析与工具（`src/utils/`, `src/config/`）**：[pdfBrowser.ts](src/utils/pdfBrowser.ts)、[pageElements.ts](src/utils/pageElements.ts)、[pdfImagePlacement.ts](src/utils/pdfImagePlacement.ts)、[pdfReconciler.ts](src/utils/pdfReconciler.ts)、[ignoreRules.ts](src/utils/ignoreRules.ts)、[localOcr.ts](src/utils/localOcr.ts)、[newContractRecognizer.ts](src/config/newContractRecognizer.ts)（已配置为 `'auto'`，优先走矢量提取）。

### 4.2 后端 API 与业务服务（`backend/app/`）

- **API 路由（[router.py](backend/app/api/v1/router.py)）**：聚合 `health`、`auth`（含 `/sessions`）、`analytics`、`records`、`governance`（审计/白名单/证据文件/清理）、`roadmap`、`pdf`（单页 AI 识别/审核/终验）、`pdf_compare`（`/pdf-compare/tasks*`）、`batch`（`/batch/*`）、`workbench_settings`。
- **核心业务服务（`backend/app/services/`）**：
  - 比对任务存储与异步线程池：[pdf_compare_store.py](backend/app/services/pdf_compare_store.py)（`ThreadPoolExecutor(max_workers=2)` 处理 `?async=true`）。
  - 批量任务链路：[batch_scheduler.py](backend/app/services/batch_scheduler.py) → [batch_runner.py](backend/app/services/batch_runner.py)（`ProcessPoolExecutor` + MySQL `GET_LOCK` + 心跳与超时杀进程）→ [batch_worker.py](backend/app/services/batch_worker.py) → [batch_pipeline.py](backend/app/services/batch_pipeline.py) → [batch_verify.py](backend/app/services/batch_verify.py) → [batch_audit.py](backend/app/services/batch_audit.py)。
  - 对象存储与布局：[s3_client.py](backend/app/services/s3_client.py)、[s3_layout.py](backend/app/services/s3_layout.py)。
  - 治理、AI 网关与持久化：[ignore_rules.py](backend/app/services/ignore_rules.py)、[final_verify.py](backend/app/services/final_verify.py)、[vision.py](backend/app/services/vision.py)、[model_scene.py](backend/app/services/model_scene.py)、[evidence_crop.py](backend/app/services/evidence_crop.py)、[records.py](backend/app/services/records.py)、[analytics.py](backend/app/services/analytics.py)、[alert_notify.py](backend/app/services/alert_notify.py)、[file_cleanup.py](backend/app/services/file_cleanup.py)、[schema_migrate.py](backend/app/services/schema_migrate.py)。

### 4.3 双 PDF 比对内核（`backend/app/services/pdf_compare/`，共 15 个文件）

| 模块 | 职责边界 | 关键输入 / 输出 |
|---|---|---|
| [engine.py](backend/app/services/pdf_compare/engine.py) | 主流程编排、覆盖度汇总（`_coverage`）、四态裁定（`_verdict`）与统一报告装配 | `(old_bytes, new_bytes)` → 标准任务结果字典 |
| [session.py](backend/app/services/pdf_compare/session.py) | `DocumentSession` 单次打开管理、跨 DPI 降采样渲染 LRU（16 页）、同 `xref` 图像缓存、旋转与归一化 IoU 工具 | `bytes` → 共享句柄、缓存图像与坐标换算 |
| [extract.py](backend/app/services/pdf_compare/extract.py) | 页面文本块/span 提取、伪粗体去重、可读率乱码检测、混排未覆盖图像率计算、72 DPI `pageVisualHash`、同字节多页快检 | PDF 页面 → 结构化 `pages` 列表 |
| [normalize.py](backend/app/services/pdf_compare/normalize.py) | NFKC 与全半角标点规范化、字体名归一、金额/日期/≥6 位长编号及业务关键词提取 | `str` → 规范化串与关键令牌 |
| [layout.py](backend/app/services/pdf_compare/layout.py) | 递归 XY-Cut 多栏阅读顺序恢复（排除对齐 KV 网格） | 无序 `blocks` → 阅读顺序 `blocks` 与栏数 |
| [ocr_qr.py](backend/app/services/pdf_compare/ocr_qr.py) | 200 DPI 渲染、`zxing-cpp` 条码解码、`_OCR_LOCK` 串行化离线 `PaddleOCR` 补全与表格回流 | 缺字/乱码/混排页 → `ocrBlocks`、`qrCodes`、`qr_diffs` |
| [match.py](backend/app/services/pdf_compare/match.py) | 基于 RapidFuzz 文本与 dHash 视觉特征的多阶段页面配对与 1:2 / 2:1 拆合候选识别 | `old_pages, new_pages` → `pairs` |
| [anchors.py](backend/app/services/pdf_compare/anchors.py) | 提取唯一文本/表格/QR 锚点并求 `LIS` 单调分段位移带 | 匹配页对 → `anchor_bands` |
| [text_diff.py](backend/app/services/pdf_compare/text_diff.py) | 一维编辑距离 DP 条款对齐、位移与多属性样式（字体/字号/颜色/加粗）Diff、拆合页流式 Diff | `pairs` + `blocks` → 文本/样式/结构 `diffs` |
| [tables.py](backend/app/services/pdf_compare/tables.py) | PyMuPDF/`text-grid`/`pdfplumber` 三源建表、跨页续表拼接、列名模糊匹配与年度键/匈牙利行对齐 | `pages` + `pairs` → `table_data` / `layout` `diffs` |
| [graphics.py](backend/app/services/pdf_compare/graphics.py) | 矢量细线膨胀 IoU 匹配（>80 路径退化总数比较）与 128px 缩略图（dHash/MAD/峰值/SSIM）嵌入图比对 | 图元 + `anchor_bands` → `graphic` / `layout` `diffs` |
| [fusion.py](backend/app/services/pdf_compare/fusion.py) | 单侧退化表格词袋降级去重、连续位移聚类与 `collect_explained_boxes` 屏蔽框收集 | `diffs` → 聚类后 `diffs` + `explained_boxes` |
| [visual.py](backend/app/services/pdf_compare/visual.py) | 96 DPI 渲染、ORB/SIFT+RANSAC→ECC 级联配准、屏蔽已解释框后连通域残差检测与前后热力图输出 | 双页图像 + `explained_boxes` → 视觉差异与指标 |
| [semantic.py](backend/app/services/pdf_compare/semantic.py) | 三因子置信度启发式计算（`apply_calibrated_confidence`）与可选 `GLM-5.3-Flash` 差异语义叠加层 | `diffs` → 置信度与 `semanticOverlay` |

### 4.4 数据库与本地存储布局

- **核心业务表（12 张，定义于 [docs/mysql-schema.sql](docs/mysql-schema.sql) 与 ORM 模型）**：`users`、`sessions`、`verification_records`、`pdf_compare_tasks`、`batch_jobs`、`batch_job_items`、`batch_job_events`、`batch_job_findings`、`workbench_settings`、`ignore_rules`、`audit_logs`、`roadmap_entries`。数据库**不存储 PDF 二进制或页面图片**，比对结果以 JSON 字段（`result_json`、`compare_diffs_snapshot`、`checks_snapshot`）持久化。
- **本地目录分层**：`.data/pdf-compare/{task_id}/`（原件与热力图，受默认 7 天 TTL 清理约束）、`.data/evidence/{record_id}/`（缺陷局部截图，严禁纳入 TTL 自动清理）、`.data/batch-tmp/`（跑批临时工作目录）、`.data/diagnostics/`（`doctor.py` 启动诊断报告）；[oldContracts/](oldContracts) 与 `newContracts/` 为本机测试/样本合同目录（不入版本库）。

---

## 5. 数据与业务流程

### 5.1 手工双版本比对与归档链路

1. **浏览器预解析**：用户在对比验证页上传两侧 PDF 后，`pdfBrowser.ts` 解析页面文本与图像放置位置，`pdfReconciler.ts` 提取 15 项核心保单字段生成初核快照；纯图/乱码页按 `newContractRecognizer.ts` 的 `'auto'` 策略走按需 AI 识别或浏览器 Tesseract OCR。
2. **后端全量比对**：`App.tsx` 自动通过 `POST /api/v1/pdf-compare/tasks?async=true` 异步提交双文件，并轮询 `GET /api/v1/pdf-compare/tasks/{task_id}` 获取实时阶段进度（`extract → ocr → align_diff → visual_verify → visual_compare → finalize`），切换文件或卸载时自动调用 `/cancel` 终止旧子进程；`engine.py:compare_pdf_bytes` 在独立 `spawn` 子进程内产出四态结论、`pageMatches`、`diffs`、`coreChecks`、`visualPages` 与 `coverage`。
3. **白名单与台账归档**：前端实时叠加 `ignore_rules` 豁免标记；复核人点击归档时先调用 `POST /api/v1/pdf/final-verifications` 完成终验，再写入 `verification_records` 并触发 `evidence_crop.py` 裁剪缺陷上下文截图。

### 5.2 批量对象存储无人值守跑批链路

1. **触发与互斥**：支持人工触发（`POST /api/v1/batch/jobs`）或 `APScheduler` 每日定时触发；`batch_runner.py` 校验同前缀无活动任务（否则 `409`）并在 MySQL 下获取分布式 `GET_LOCK`。
2. **只读扫描与跨批配对**：扫描青云对象存储 `s3_new_pdf_root`（默认 `pdf/`，自动排除嵌套旧前缀 `pdf/old/`）与旧合同源（`LOCAL_DIR` 默认 `/tmp/pdf` 或 `S3_PREFIX` 默认 `pdf/old/`）。源 PDF **严格原位只读不移动、不删除**；单侧缺件记为 `SKIPPED`（`WAITING_PAIR`），补齐后下轮自动重配标记 `REPAIRED`；双方指纹 `source_fingerprint` 未变且已成功核对的合同自动跳过。
3. **子进程隔离执行与输出**：默认 `batch_executor_mode="process"`，每个合同通过 `batch_worker.py:run_policy_bundle_in_subprocess` 在独立 `ProcessPoolExecutor` 子进程（`spawn`，每 `8` 个任务回收进程，`300s` 超时硬杀）中执行：`compare_pdf_bytes` → `_extract_core_checks` → `apply_ignore_rules` → `final_verify_with_ai` → 落库 `pdf_compare_tasks` / `verification_records` / `batch_job_findings` → `crop_record_evidence` → 仅将 `result.json` / `error.json` 写入青云 `pdf-verify/{yyyy}/{mm}/{dd}/{policyNo}/`，必要时触发 P1/P2/P3 SMTP 告警。

### 5.3 核心比对引擎内部执行序

1. **字节快路分流**：若 `old_bytes` 与 `new_bytes` SHA-256 一致且页数 `>8`，走 `extract_identical_fast()` 并直接生成 1:1 匹配与零差分结论。
2. **提取与 OCR/QR**：`extract_document()` 在共享 `DocumentSession` 内完成逐页文本/矢量/图像提取、XY-Cut 排序与三源建表；随后 `apply_ocr_and_qr()` 对无原生文字、损坏乱码及混排未覆盖大图页执行 200 DPI `PaddleOCR` 与 `zxing-cpp` 条码解码。
3. **页面配对与并行检测**：`match_pages()` 生成 `pairs`；针对确信 `1:1` 页（`text_diff` 额外处理 `split/merge` 候选）依次运行文本/样式 Diff、表格/续表 Diff、图元 Diff 与 QR Diff。
4. **融合与视觉残差**：`fusion.py` 执行结构去重聚类并收集 `explained_boxes` 传给 `compare_visual()`；`visual.py` 在 96 DPI 上完成像素快路或 ORB/SIFT+ECC 配准，屏蔽已解释框后检测残差并回填文本块的 `visualCorroboration`。
5. **评分与裁定**：`apply_calibrated_confidence()` 更新每条差异的 `confidence` 与 `confidenceFactors`，最后 `_coverage()` 与 `_verdict()` 生成覆盖状态与四态裁定。

---

## 6. 关键技术决策

1. **确定性算法为主、内网大模型受控辅助**：主体解析与差异定位由确定性规则、图论匹配与传统 CV 算法承担；私有化 `GLM-5.3-Flash` 仅用于按需单页视觉辅助与终验复核，内置 `_HARD_CRITICAL_FIELDS` 确定性护栏与 `_numbers_grounded` 数值校验，且严禁在源码硬编码地址与凭证。
2. **源合同严格只读与三层数据生命周期分离**：批处理不移动、不重命名、不删除任何源 PDF；数据库只存 JSON 元数据与结论；原件临时副本保留在 `.data/pdf-compare/`（默认 7 天清理），而缺陷局部裁剪图独立固化于 `.data/evidence/`（永不自动清理）。
3. **跑批 `ProcessPoolExecutor` 子进程硬隔离**：因 PyMuPDF、OpenCV 与 CPU 版 PaddleOCR 存在 C++ 内存池长期驻留及极端异常文件挂死风险，采用 `spawn` 子进程池配合 `max_tasks_per_child=8` 与 `os.kill` 超时强杀，确保单份坏合同不拖垮整批任务。
4. **全离线可交付打包**：通过 `offline_wheels/`、`backend/vendor/wheels/` 与 `backend/vendor/paddleocr/` 实现无外网环境下的 Python 依赖与 OCR 模型零下载启动，并通过 `scripts/doctor.py` 输出脱敏启动诊断。
5. **MySQL 主库 + SQLite 敏捷双模**：生产默认面向 MySQL 8.0+，同时保留 `sqlite+pysqlite` 支持本地零依赖调试与秒级内存单测，配合 `ensure_schema()` 幂等启动建表及 `migrate_sqlite_to_mysql.py` 迁移脚本。
6. **Windows 单文档 OCR 内存与运行时边界**：旧版 RapidOCR 的 ONNX Runtime 会话启用 CPU 内存池，构造后恢复库的会话选项工厂。工作进程通过 Windows 原生工作集读数执行 `COMPARE_WORKER_RSS_RECYCLE_MB` 回收。HTTP 终态计时覆盖上传、排队、子进程执行、持久化和结果读取，`stageTimingsMs` 覆盖引擎内部阶段。Job Object 约束的 4 核、8 GiB 验收包含回收和重启开销。

---

## 7. 当前架构问题、技术债与文档偏差

### 7.1 既有文档与实际代码的不一致项（已核实纠偏）

| 文档位置 | 文档旧描述 | 实际代码事实（以代码为准） |
|---|---|---|
| [README.md](README.md#L5-L30)、[mysql-schema.sql](docs/mysql-schema.sql#L11) | 声称默认使用本地 SQLite，未配置 `DATABASE_URL` 时落在 `.data/print_platform.db` | [config.py](backend/app/core/config.py#L8-L20) 默认 `database_url` 已是 MySQL（`mysql+pymysql://root:root@127.0.0.1:3306/print_platform?charset=utf8mb4`） |
| [README.md](README.md#L30)、[docs/archive/2026-reports/architecture-legacy.md](docs/archive/2026-reports/architecture-legacy.md) | 描述新件扫描前缀为 `ppf/new/` 且跑批后移动归档源 PDF 至 `done/failed/` | [config.py](backend/app/core/config.py#L45-L60) 与 [batch_pipeline.py](backend/app/services/batch_pipeline.py#L236-L245) 已改为新件默认 `pdf/`、旧件默认 `/tmp/pdf`（或 `pdf/old/`），**源 PDF 严格只读不移动**，仅写 JSON 至 `pdf-verify/` |
| [PDF_COMPARISON_ARCHITECTURE_REASSESSMENT.md](docs/archive/2026-reports/PDF_COMPARISON_ARCHITECTURE_REASSESSMENT.md) | 正文第 1–5 节仍称存在 `>16` 页快比函数、96 DPI 无锁 OCR、前端强走 `model_scene`、硬编码凭证 | `v1.3–v1.5` 代码已移除快比模式、升级 200 DPI + `_OCR_LOCK`、前端 `newContractRecognizer.ts` 已切回 `'auto'`、`model_scene.py` 已清除硬编码凭证 |
| [README.md](README.md#L3-L133)、[package.json](package.json#L5) | 仍保留承保 XML 三方比对描述 | 实际前后端主流程已收敛为双版本 PDF 核对，不涉及 XML |
| [backend/pyproject.toml](backend/pyproject.toml#L6-L21) | 未列出 `scipy` 与 `Pillow` | [tables.py](backend/app/services/pdf_compare/tables.py#L537) 直接导入 `scipy`，[evidence_crop.py](backend/app/services/evidence_crop.py#L9) 直接导入 `PIL` |

### 7.2 双 PDF 比对核心引擎可靠性缺陷（代码级实证）

1. **页面匹配局部贪心导致错配与拆页丢失（P0-1）**：[match.py](backend/app/services/pdf_compare/match.py#L108-L327) 仅以全页文本相似度做多轮局部贪心匹配；`take_mutual(confident_only=True)` 先于拆合页执行抢占，易将 1:2 拆页误锁为 1:1；线性位置惩罚 `-0.02*|i-j|` 在 60–128 页长保单插页时干扰相似模板页匹配；无文字且低 dHash 页面按 `i == i` 强行确信配对。
2. **图像配准缺乏原始通道保护且存在局部漏检（P0-2）**：[visual.py](backend/app/services/pdf_compare/visual.py#L49-L159,L374-L458) 未建立未配准原始比较独立证据通道，对所有页面默认启用高达 `35%` 平移、`15°` 旋转、`0.85–1.18` 缩放的相似变换；当存在轻微位移或 `page_has_layout_shift=True` 时，第 400 行短路关闭 `localized_high_contrast` 导致小区域篡改漏检；旋转/缩放下屏蔽框与输出 `newBBoxPdf` 缺少仿射正逆矩阵变换。
3. **多源融合原地抑制与巨型屏蔽框掩盖（P0-3）**：[fusion.py](backend/app/services/pdf_compare/fusion.py#L71-L215,L262-L329) 原地改写删除差异，无不可变原始证据模型；`_table_cells_present_on_opposite` 仅凭无序子串包含即可将高危表格缺失降级为 `low` 并删去文本块增删；连续位移聚类的并集大矩形经 `collect_explained_boxes` 传入 `visual.py` 后将整个区域像素涂黑，掩盖框内印章/图形局部变更；[graphics.py](backend/app/services/pdf_compare/graphics.py#L354-L376) 在双侧有表时静默跳过表内矢量路径，且丢失/新增矢量超出 `40` 条即静默截断。
4. **置信度混算与 Fail-Closed 覆盖破口（P0-4）**：[semantic.py](backend/app/services/pdf_compare/semantic.py#L58-L123) 将提取、对齐与视觉印证三维度用 `0.45 / 0.30 / 0.25` 经验权重混算覆写 `confidence` 并标记为校准桶；[engine.py](backend/app/services/pdf_compare/engine.py#L202-L254) 将无字附图页增删排除在实质差异外（降级为 `需复核`），[graphics.py](backend/app/services/pdf_compare/graphics.py#L60-L62) 对双侧解码失败图片直接返回相似，[extract.py](backend/app/services/pdf_compare/extract.py#L351-L357) 中小型未覆盖混排图跳过 OCR 且不计入未覆盖区域。
5. **PDF 内部对象与电子签章盲区（P0-5）**：系统完全缺失批注、AcroForm、超链接、附件、OCG 图层、五盒几何与数字签名校验。对 `oldContracts/`（54、122 页）与 `newContracts/`（56、68、68、122 页）真实样本的只读结构探查证实：全部样本均含 3 次 `%%EOF` 增量更新与 `/BJCA:Annot` + `/BJCA.pkcs7.detached` 国密 SM2 签章且无 `/AcroForm` 字典——PyMuPDF 高层 `get_sigflags()` / `widgets()` 均返回无效或空值，`cryptography.pkcs7` 对国密 OID 报 `UnsupportedAlgorithm`。
6. **标准化 Ground Truth 评估体系缺失（P0-6）**：现有指标测试（[test_pdf_compare_metrics.py](backend/tests/test_pdf_compare_metrics.py)）仅覆盖 13 个 1–2 页内存合成样例，缺少规范标注、防泄漏数据集划分、定位 IoU 及覆盖完整性评估。

### 7.3 外围应用架构技术债

- **字段提取逻辑三处复制**：15 个核心保单字段的正则与归一化逻辑分别在 [batch_verify.py](backend/app/services/batch_verify.py#L20-L586)、[pdfReconciler.ts](src/utils/pdfReconciler.ts) 与 [pageElements.ts](src/utils/pageElements.ts) 中独立维护，存在规则漂移风险。
- **手工比对同步阻塞（已于 2026-12-07 闭环）与归档护栏对齐**：[App.tsx](src/App.tsx) 已切换为 `POST /api/v1/pdf-compare/tasks?async=true` 异步轮询与自动 `/cancel`，配合后端 `480s` 隔离子进程超时、实时进度上报与 Nginx `540s` 对齐彻底消除同步阻塞与僵尸子进程；手工归档已复用后端权威 `coreChecks` 与终验护栏。
- **台账快照白名单剥离扩展字段**：[records.py](backend/app/services/records.py#L130-L176) `_compare_diffs()` 仅保留固定白名单顶层字段并截断前 500 条，未放行的扩展顶层字段（如 `semanticOverlay`）在持久化台账时会被丢弃。
- **遗留代码与协议跟踪**：`batch_xml.py`、`diffEngine.ts` 历史 XML 模块尚未彻底清理；`PyMuPDF` 采用 AGPL-3.0 许可，若未来转向对外商业分发需评估底层协议隔离方案。

---

## 8. Phase 1 多格式统一平台底座与前端应用框架演进（2026-12-14 `[已实现]`）

在不修改 `backend/app/services/pdf_compare/*` 与 `backend/app/services/execution_governance.py` 任何字节（SHA-256 与 `ENGINE_V3_1_RECOVERY_MANIFEST.json` 校验保持不变）的前提下，CIVS 在 Phase 1 落地了统一多格式对比平台底座与左侧可折叠导航应用壳层，关键架构决策详见 [ADR-0001](docs/adr/ADR-0001-unified-diff-protocol-and-task-authority.md) 与 [ADR-0002](docs/adr/ADR-0002-left-sidebar-and-five-zone-shell.md)。

### 8.1 后端统一平台底座（`backend/app/services/compare_platform/` + `compare_engines/`）

- **统一结果协议（`protocol.py` · `unified-diff-protocol-v1.0`）**：定义 `ComparisonResult`、`UnifiedDifference`、`UnifiedLocation`、`UnifiedEvidence`、`UnifiedConfidence`、`ReviewStatus`、`Provenance`、`ComparisonStatus`、`UnifiedCoverageLedger`、`EngineExtension` 及确定性协议校验器；无损映射 PDF `engine-v3.1-recovery-rc1` 结果，严禁捏造未校准置信度并在覆盖不全或运行异常时严格阻断 `PASS`。
- **格式识别与防伪装注册表（`formats.py`）**：严格按 **魔数/内容特征 > 扩展名 > MIME** 识别格式，拦截扩展名伪装与双侧格式不匹配，强制单文件体积上限；当前仅正式注册 `pdf`（Phase 2–3 格式仅作能力规划声明，不注册空壳引擎）。
- **引擎注册表与路由器（`registry.py`）+ 任务状态机（`task_model.py`）+ 编排服务（`service.py`）**：统一引擎能力声明、参数校验、状态流转（`queued / running / succeeded / failed / cancelled`）与归属权控制。
- **PDF 无损薄适配层（`backend/app/services/compare_engines/pdf_engine.py`）**：直接复用既有 `pdf_compare_store`、子进程/租约隔离、`compare_queue_guard` 并发准入与 `final_verdict.py`，零重复执行池与零结果信息丢失。
- **单主表所有权与迁移（`backend/app/models/compare.py` + `20261214_0008_p1a_unified_compare_tasks.py`）**：新增 `compare_tasks` 表；PDF 任务仅写入轻量索引与归属元数据（`source_table="pdf_compare_tasks"`、`source_task_id="PC-..."`、`unified_result_json=NULL`），杜绝大 JSON 双写；未来 Phase 2–3 原生引擎直接以 `compare_tasks` 为主表。
- **统一 API 路由（`backend/app/api/v1/compare.py`）**：提供 `/api/v1/compare/capabilities`、`/detect`、`/tasks`、`/tasks/{task_id}`、`/tasks/{task_id}/evidences`、`/tasks/{task_id}/diffs/{diff_id}`、`/tasks/{task_id}/cancel`，全部注册于默认拒绝型 `rbac_policy.py` 与 `upload_guard.py`（90 MB 流式上传限制），与既有 `/api/v1/pdf-compare/*` 100% 向后兼容。

### 8.2 前端统一壳层、信息架构与查看器注册表（`src/`）

- **左侧非覆盖式可折叠全局导航（`src/components/SidebarNav.tsx` + `src/utils/navPolicy.ts`）+ 五区应用壳层（`src/components/AppShell.tsx`）**：桌面端 `240px / 64px` 非覆盖式同步伸缩（`220ms` 过渡 + `resize` 同步通知）、`localStorage` 持久化分组与折叠态、`[` 侧栏快捷键、`Ctrl+K` 全局命令面板（`CommandPaletteModal.tsx`）、`<1024px` 248px 抽屉、按 RBAC 角色动态过滤导航，并移除大型网站式页脚与标题前装饰性 Icon。
- **前端统一协议、工作台与任务中心（`src/types/unifiedCompare.ts` + `src/utils/viewerRegistry.ts` + `src/utils/compareWorkbenchPrefs.ts`）**：定义前端 `unified-diff-protocol-v1.0` 类型与无损适配器，通过 `ViewerRegistry` 注册全部 6 大正式查看器（`pdf`、`image`、`text`、`markdown`、`structured_data`、`code`）；`MultiFormatWorkbench.tsx` 支持专业路由引擎锁定、免建文件直接粘贴（复用同一 `/api/v1/compare/tasks` 引擎与安全链路）、基准/目标互换、参数记忆与常用模板；新增 `TaskCenterPanel.tsx`（`/tasks`、`/tasks/history`）、`SystemDiagnosticsSection.tsx`（设置内「系统诊断」实时探测）与 `HelpCenterPanel.tsx`（`/help/guide`、`/help/about`），并支持 `/verify/policy` 保单核验直达策略锁定。

---

## 9. Phase 2–3 全量多格式对比引擎与专业前端工作台（2026-12-14 `[已实现·待 Phase 4–5 系统审计]`）

在保持受保护 PDF 引擎目录（`backend/app/services/pdf_compare/*`、`execution_governance.py`、`backend/tests/ground_truth/baseline/*`，42 文件 SHA-256 零字节变更）与既有 `/api/v1/pdf-compare/*` 100% 兼容的前提下，CIVS 在 Phase 2–3 完成全部 5 套原生对比引擎、前后端执行桥接及 5 套专业前端查看器建设：

### 9.1 后端原生多格式对比引擎（`backend/app/services/compare_engines/`）

所有原生引擎继承 `NativeCompareEnginePlugin`（`base_native.py`），统一产出 `unified-diff-protocol-v1.0` 结果并严格遵循 Fail-Closed 原则（解析异常、安全拦截或覆盖不完整时严禁输出 `PASS`），全部基于 Python 3.11 标准库即可独立运行（可选 `PyYAML` / `Pillow` / `OpenCV` 在宿主机存在时自动增强）：

- **纯文本引擎（`text_engine.py` · `text_v1` + `text_common.py`）**：UTF-8 / UTF-8-BOM / GB18030 / GBK / UTF-16 编码与换行符自动探测、Unicode 规范化、`strict / normalized / paragraph` 三模式、词/字符行内 Span 高亮与移动块统计。
- **结构化数据引擎（`structured_engine.py` · `structured_v1`）**：按子格式路由至四套专精内核并拦截跨子格式误比：
  - `json_engine.py`：保留键序与重复键 Fail-Closed 告警、严格区分 `null / "" / 缺失 / 类型变更`、`positional / by_key / unordered` 数组匹配、输出 JSONPath + JSON Pointer。
  - `xml_engine.py`：**强安全防 XXE/DTD/ENTITY 拦截**（遇到即阻断为 `INCOMPLETE`）、命名空间 URI + 属性 + 元素 + 注释 + 移动差异与 XPath 定位。
  - `yaml_engine.py`：**禁用任意对象反序列化标签**（`!!python/` 等）、**别名展开与节点数炸弹上限防护**（`MAX_ALIAS_EXPANSIONS = 256`、`MAX_YAML_NODES = 60000`，同时覆盖块级与流式 `[...]`/`{...}` 别名）、支持多文档 `---` 与零依赖纯 Python YAML 1.2 安全子集解析。
  - `csv_engine.py`：分隔符与编码识别、**严格字符串保真（绝不静默丢弃前导零与小数精度）**、支持位置匹配与单/复合 `primaryKey` 主键对齐及重复主键告警。
- **图像视觉引擎（`image_engine.py` · `image_v1`）**：支持 PNG / JPEG / BMP / TIFF / WebP；前置魔数与尺寸头解析实施**解压炸弹与总像素上限防护（40M px）**；具备 Pillow/OpenCV 增强路径 + **零第三方依赖纯 Python PNG/BMP 像素解码、连通域 BBox 检测与真 RGBA PNG 差异热力图编码**，输出 SSIM/PSNR/MAE/dHash 指标，并在缺少外部解码器且遇到有损/压缩格式时诚实 Fail-Closed 降级。
- **Markdown 引擎（`markdown_engine.py` · `markdown_v1`）**：源码层 + CommonMark/GFM AST 结构层（标题/表格/列表/任务清单/代码块/链接/图片）+ **严格白名单 HTML 净化与 XSS/`javascript:` 拦截渲染层**，清晰区分“仅源码格式差异”与“渲染效果实质差异”。
- **多语言代码引擎（`code_engine.py` · `code_v1`）**：纯静态分析（绝不执行任何上传代码），支持 11+ 语言；Python 启用标准库 `ast` 原生语义对比（函数签名/参数/控制流/逻辑变更），JS/TS/Java/Go/Rust/C/C++/SQL/HTML/CSS/Shell 启用轻量静态结构 + Token 对比，支持忽略注释/忽略空白格式模式，语法错误时诚实降级并标记 `syntaxDegraded`。

### 9.2 单源执行桥接与前端统一工作台

- **单源执行路径（`compare_platform/cli_runner.py` + `server.ts` + `backend/app/api/v1/compare.py`）**：FastAPI 生产服务与 Node 开发预览网关均直接调用同一套 Python `FormatRegistry` + `EngineRouter` + 原生引擎，杜绝双套差异算法漂移；Node 网关使用 `execFile`（无 Shell 拼接）+ 受限 `.data/tmp` 临时文件（`finally` 清理）并复用会话 RBAC/CSRF 鉴权与 `audit_logs`。
- **前端统一工作台与专业查看器（`src/components/MultiFormatWorkbench.tsx` + `src/components/viewers/`）**：
  - 统一接入 `SidebarNav` 6 大格式入口与 `/compare/new`、`/compare/{image,text,markdown,code,structured}` 路由（PDF 路由 `/`、`/compare/pdf` 100% 沿用 `RealPdfDualViewer` 并支持自动移交）。
  - 5 套专业查看器（`TextDiffViewer`、`StructuredDataViewer`、`ImageDiffViewer` [并排/叠加/卷帘/热力图/-+缩放/框选]、`MarkdownDiffViewer` [`<iframe sandbox="" srcDoc={...} />` 零脚本安全渲染]、`CodeDiffViewer` [离线词法高亮 + 符号大纲 + 能力边界徽标]）共用 `UnifiedDiffInspector`（检索/筛选/跳转/复核/JSON 与 Markdown 导出）及内置离线示例加载能力。

---

## 10. Phase 4 全系统质量治理、安全加固与性能优化（2026-12-14 `[已完成·RC 候选]`）

在不触碰 42 个受保护 PDF/治理/基线测试文件的前提下，Phase 4 完成了独立审计、多格式 Ground Truth 评测体系建设、资源守卫与全栈安全/性能收敛（详见 [PHASE_4_AUDIT_AND_RC_ACCEPTANCE_REPORT.md](docs/proposals/multi-format-platform/PHASE_4_AUDIT_AND_RC_ACCEPTANCE_REPORT.md)）：

- **分层解耦与资源预算治理（`compare_platform/resource_guard.py`、`formats.py`、`task_model.py`）**：
  - 新增 `resource_guard.py` 统一执行按 `ResourceProfile` 分级的体积上限、超时上限与并发槽位背压（`LIGHT_INLINE` 20 MiB / 15s / 8 并发，`MEDIUM_WORKER` 40 MiB / 30s / 4 并发，`HEAVY_ISOLATED_SUBPROCESS` 50 MiB / 120s / 2 并发），同步接入 `service.py` 与 `cli_runner.py`，超限返回结构化 `413` / `429` / `504`。
  - 解除 `formats.py` 对 `compare_engines/code_engine.py` 的反向依赖，恢复平台底座 → 引擎层的严格单向依赖；在 `task_model.py` 与 `server.ts` 统一输出 `baselineFileName` / `targetFileName` 字段口径。
- **全格式精度与安全深度加固（48 用例多格式 Ground Truth 达到 100% 准确率/召回率/Fail-Closed）**：
  - `text_engine.py` / `text_common.py`：二进制伪装 Fail-Closed `INCOMPLETE`、严格模式末尾换行与 `"NONE"` 行尾符差异、段落模式空白规范化、行对齐 $O(N)$ 首尾剪枝；
  - `json_engine.py` / `xml_engine.py` / `yaml_engine.py` / `csv_engine.py`：64 位大整数 `Decimal` 精确比较、JSON/XML `128` 层与 YAML `64` 层/`20,000` 节点防 DoS 守卫、XML 全量 `DOCTYPE|ENTITY|ELEMENT|ATTLIST|NOTATION` 拦截与完整子树 SHA-256 + 混合内容 `.tail` 差异检测、YAML 引号感知流式拆分与容差/键序/无序数组选项、CSV 重复表头消歧、参差行溢出检测、重复主键漏检行计入 `uninspected` 与电子表格公式前缀风险检测；
  - `image_engine.py`：PNG IDAT 流式有界解压拦截压缩炸弹、`bytearray` 切片转换 + 同行快路 + 大图步进 SSIM（Large 样本 P50 `912.67ms → 62.75ms`，提速 **14.54×**）与全透明像素视觉等价；
  - `markdown_engine.py`：控制字符剔除白名单 URL 校验、GFM 表格单元格内联安全扫描与 `<script|iframe|svg|math|object|embed|style|form>` + 事件属性预转义阻断、标题层级与代码块语言键区分、$O(N)$ 剪枝（Large P50 `474.13ms → 179.14ms`，提速 **2.65×**）；
  - `code_engine.py`：Python 三引号多行字符串感知注释剔除、AST 默认参数/装饰器/模块级常量与确定性 SHA-256 `bodyDigest`、语法降级强制 `REVIEW_REQUIRED`、`O(T)` 首尾剪枝（Large P50 `874.48ms → 125.75ms`，提速 **6.95×**）。
- **内嵌节点 API 安全对齐（`server.ts`）与前端清理**：补齐全站安全响应头（`X-Content-Type-Options` / `Referrer-Policy` / `X-Frame-Options`）、13 处 RBAC 角色守卫、4 类接口字段白名单（防批量赋值）、并发上限 `4`（`429`）与超时 `504` 处理；清理 6 个零引用历史死组件。




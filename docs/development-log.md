# IntelliDiff（瑞智核芯 • 智核比对）开发与审计日志（Development Log）

> **日志规范**：本文件仅客观记录**已实际完成**的代码变更、审计核验、架构设计交付、测试结果与文档治理动作；严禁将未评审或未实施的规划目标写作已完成事项。
> **Git 追踪状态**：已在 Phase 0 调整 `.gitignore` 放行 `docs/development-log.md`（保留对根目录临时 `development-log.md` 的忽略），确保本开发与审计日志可纳入版本控制。

---

## 2026-12-17（专项二）— 核心字段值渲染修复、台账报告核心矩阵口径收敛与验收台账 MySQL 503 根治

### 一、根因定位
1. **核心字段在台账报告显示为空（`— | —`）**：`final_verdict.py:evaluate_core_field_verdict()` 输出字段键为 `oldValue`/`newValue`，而 `report_export.py:build_batch_ledger_html()` 仅读取 `oldPdfValue`/`newPdfValue`（且旧单测夹具手工写了 `oldPdfValue`），导致生产环境所有批次 HTML 台账报告核心字段基准值/目标值恒显示为 `—`。
2. **台账报告混入非核心信息**：`build_batch_ledger_html()` 及 `GET /api/v1/batch/ledger-reports` 使用全量 `evaluate_final_verdict()` 裁决并渲染了全文档 10 通道覆盖状态（`text=partially_verified, visual=degraded`）、非阻断未检查区域、跨源冲突、全文 200+ 差异计数、全链路 `notes` 及引擎差异卡片，未严格限定于核心核验矩阵。
3. **核验通道完整性分析与批量契约补齐**：`pdf_compare` 引擎在真实 52 页含大量差异的保单上对非 1:1 确信页及配准拒绝低 SSIM 页如实上报 `partially_verified`/`degraded`（符合 Fail-Closed 铁律，严禁降标掩盖）；同时排查发现 `batch_pipeline.py` 归档批量 `VerificationRecordRow` 时漏写了 `v31_contract_json`，导致批量台账缺失 v3.1 覆盖度契约。
4. **验收台账页面报「数据库暂不可用（HTTP 503）」**：定位到四重叠加根因——(a) `verification_records` 缺少 `created_at` / `(deleted_at, created_at)` 索引，MySQL 8.0 对含多 MB JSON 列执行 `ORDER BY created_at DESC` 触发 `errno 1038 (Out of sort memory)`；(b) `GET /api/v1/batch/ledger-reports` N+1 循环加载 `pdf_compare_tasks.result_json` 与 `v31_contract_json` 触发 MySQL 读取超时；(c) `docs/mysql-migration-v2.sql` 与 `docs/mysql-schema.sql` 滞后于 Alembic `0004`–`0008`，且 `ensure_schema()` 漏调 `register_all_models(Base)`、Alembic `0006`/`0007` 非幂等；(d) `batch_pipeline.py:_commit_with_retry()` 未覆盖 MySQL `1205`/`1213` 瞬时锁重试。

### 二、修复与交付
- **`backend/app/services/final_verdict.py`、`backend/app/services/report_export.py`**：双键兼容输出并读取 `oldPdfValue`/`oldValue`、`newPdfValue`/`newValue` 与 `exemptReason`；将批次台账 HTML 报告及含核心矩阵的单笔导出严格限定为核心核验矩阵字段、对比结论与统计口径，彻底移除非核心通道状态与全文差异噪声。
- **`backend/app/services/batch_report.py`、`backend/app/api/v1/batch.py`**：新增 `build_batch_report(..., core_matrix_only=True)` 轻量通道供 `/batch/ledger-reports` 与 `/batch/jobs/{id}/ledger-report` 使用，跳过 `pdf_compare_tasks.result_json` 及延迟加载 `compare_diffs_snapshot`/`v31_contract_json`。
- **`backend/app/services/records.py`、`backend/app/services/analytics.py`、`backend/app/services/batch_pipeline.py`、`backend/app/models/records.py`**：`list_records()` 改为两阶段 ID-first 分页杜绝 MySQL `1038`；`analytics` 延迟加载 `v31_contract_json`；批量归档补齐 `v31_contract_json` 与 MySQL `1205`/`1213` 提交重试；为 `verification_records` 新增 `ix_verification_records_created_at` 与 `ix_verification_records_deleted_created`。
- **`backend/app/services/schema_migrate.py`、`backend/alembic/versions/`、`docs/mysql-schema.sql`、`docs/mysql-migration-v3.sql`、`docs/mysql-migration-v3-rollback.sql`、`deploy/offline-upgrade.sh`、`docs/DEPLOY_OFFLINE_LINUX.md`**：补全 `register_all_models(Base)`，将 Alembic `0006`/`0007` 幂等化，新增 `20261217_0009_ledger_sort_indexes.py` 与适用于内网存量 `ppf` 库的幂等增量升级脚本 `mysql-migration-v3.sql` 及回滚脚本。

---

## 2026-12-17 — 批量任务数据库瞬时 503 修复、80+ 页 PDF OCR 动态超时预算重构、手动跑批全量重跑与离线部署包重建校验

### 一、需求背景与问题清单

1. **内网 Linux 触发批量任务瞬时报错「数据库暂不可用」**：前端点击「立即执行跑批」后弹出 `数据库暂不可用，请稍后重试或联系管理员`，约 3 秒后自动消失且后台任务实际正常执行。
2. **52 页及 80+ 页长文档 OCR 单阶段超时误杀**：52 页合同（双端共 57 页需 OCR）在稳定推进至 `39/57 页`（约 `6.3s/页`、无卡死）时，于 `246.7s > 246s` 被 `stage_timeout` 强杀；生产环境后续将出现超过 80 页的扫描/混排 PDF，亟需系统性治理。
3. **手动「立即执行跑批」全量重跑语义**：用户手动触发指定时间窗口跑批时，应对窗口内全部保单重新执行 PDF 对比，不受历史对比记录、任务状态与指纹去重限制；定时跑批的增量去重与跨批补齐机制保持不变，同时完整保留历次历史记录以便独立查询追溯。
4. **离线部署包复核重建与 Git 远端一致性同步**：复核并重新构建、校验最新 Linux x86_64 全量/增量离线部署包，确保代码、配置、依赖与部署文档一致，并将本地未推送提交同步至 `origin/main` 完成 SHA 与内容一致性核验。

### 二、架构设计、技术改造与问题修复（按主题）

#### 主题 1：批量任务数据库锁竞争与瞬时 503 治理
- **`backend/app/services/batch_audit.py`**：`recover_stale_running_jobs()` 改为两阶段模式——先执行无锁只读查询检查是否存在 `updated_at < cutoff` 的候选项（正常轮询直接返回 `0`，彻底消除 `GET /api/v1/batch/jobs` 在 InnoDB `REPEATABLE READ` 下对活跃 `RUNNING` 任务加 `FOR UPDATE` 排他/间隙锁导致的锁等待或死锁）；仅在确有超时候选时，按主键 `id IN (...)` + `FOR UPDATE SKIP LOCKED`（非 SQLite 方言）定向收口。
- **`backend/app/api/v1/batch.py`**：读接口（`GET /batch/jobs`、`GET /batch/ledger-reports`）通过 `_safe_recover_stale_running_jobs()` 包装机会性清理，遇瞬时锁异常仅告警回滚而不返回 `503`；`POST /batch/jobs` 在 `run_batch()` 已落库并拉起后台线程后，将 `record_audit_log()` 纳入 `_sqlite_write_guard` + `_commit_with_retry` 及容错捕获，避免审计提交瞬时争用把已运行的跑批误报为 `503`。
- **`src/components/BatchJobsPanel.tsx`**：`runBatch()` 乐观合入新建任务并消除 `setSelectedId` effect 与显式 `loadDetail()` 的重复并发请求风暴；`loadDetail()` 在单个子请求瞬时失败时保留已有详情状态避免界面闪烁。

#### 主题 2：80+ 页长文档 OCR 遥测打通与动态超时治理
- **`backend/app/services/execution_governance.py`**：新增 `parse_ocr_progress_counts()`，在 `ProgressStallTracker.observe()` 中统一提取并粘性保留 `ocrPagesTotal` 与 `completedPages`；`ocr` / `ocr_qr` 阶段 `stage_limit` 改为按 `stage_base + max(0, max_pages - 30) * per_extra_page_seconds + scan_pages * per_scan_page_seconds` 动态计算（受 `dyn_task_limit` 约束）；将 `per_scan_page_seconds` 默认值提升至 `8.0s`、`hard_cap` 默认提升至 `2400s`（40 分钟），同时保留 `progress_stall_timeout = 120s` 确保真正卡死进程 2 分钟内快速止损。
- **`backend/app/services/batch_pipeline.py`、`backend/app/services/pdf_compare_store.py`**：在进度快照中显式写入并粘性保留 `ocrPagesTotal` 与 `completedPages`，避免切入 `match`/`visual` 阶段后预算突然回缩。
- **`backend/app/services/batch_runner.py`**：`compute_effective_batch_item_timeout()` 与 `_effective_timeout_for()` 同步计入粘性 `scan_pages * per_scan_page_seconds`；修复 `_format_timeout_diagnostics()` 重复拼接 `单阶段执行超时（单阶段执行超时（...））` 的问题并补充 `OCR页数` 诊断字段。
- **`backend/app/core/config.py`、`.env.example`、`deploy/env.example`、`docs/DEPLOY_OFFLINE_LINUX.md`**：显式暴露并同步长文档超时参数默认值（`BATCH_ITEM_TIMEOUT_PER_SCAN_PAGE_SECONDS=8`、`BATCH_ITEM_TIMEOUT_MAX_SECONDS=2400`、`COMPARE_TIMEOUT_PER_SCAN_PAGE_SECONDS=8`、`COMPARE_TIMEOUT_MAX_SECONDS=2400`）。

#### 主题 3：手动「立即执行跑批」全量重跑与定时增量隔离
- **`src/components/BatchJobsPanel.tsx`、`backend/app/api/v1/batch.py`**：前端「立即执行跑批」请求 `POST /api/v1/batch/jobs` 时显式携带 `force: true` 并更新说明文案；后端 `_batch_run_admitted` 对手动时间窗口触发在未显式传入 `force=false` 时默认启用 `force=True`，定时跑批（`trigger="SCHEDULE"`）及旧版无时间窗口调用维持增量去重语义。
- **`backend/app/services/batch_runner.py`**：在 `qingcloud_local`、`qingcloud_oracle`、`qingcloud_mysql` 与 `legacy_s3_local` 四条管道中，`force=True` 时跳过历史指纹去重且不混入/改写跨批 `WAITING_PAIR` 历史记录；每次执行独立落库新的 `BatchJobRow`、`BatchJobItemRow`、`PdfCompareTaskRow` 与 `VerificationRecordRow`，历史记录完整保留、独立可查。

#### 主题 4：Linux 离线部署包复核重建与远端同步
- **`scripts/build_civs_offline_packages.py`**：在 `UPGRADE_MANIFEST.json` 的 `newEnvVarsToReview` 补充 4 项长文档超时环境变量；复核 `deploy/offline-upgrade.sh` 与 `deploy/offline-rollback.sh` 备份替换清单完全一致。

### 三、测试验证、离线包产物与验收结果

- **后端回归测试**：新增 `backend/tests/test_batch_db_resilience_and_ocr_timeout.py`（8 项端到端与单元回归）；核心治理 4 套件 **26 passed, 0 failed**，扩展批量与可靠性套件（`test_batch_api.py` / `test_batch_pipeline.py` / `test_pdf_compare_and_batch_reliability.py` / `test_batch_time_window_boundaries.py` / `test_vendor_local_pdf_pipeline.py`）**全部通过（0 failed）**。
- **前端检查与构建**：`npx tsc --noEmit` **0 错误**；`npm run build` **PASS**（2.18s）。
- **Linux x86_64 离线部署包（基于干净提交 `2ee0f5d4929f7d82d2e33d998402ec9ba723d3ad`，`dirty=False`）**：
  - 全量包：`dist-offline/idiff-1.0.0-linux-x86_64-offline-full.tar.gz`（`529,680,525` B，1,870 文件，Bundle `1.0.0+04bc55e1c6c7`，SHA-256 `c14c5627af961613381c4fae09f8519ca0c295959fe62a84cd7c3fc9b91084cf`，`.sha256` 校验通过）
  - 增量升级包：`dist-offline/idiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz`（`62,083,334` B，1,760 文件，Bundle `1.0.0+8f92f57a5cd9`，SHA-256 `a44f2d4492dcff7d0c2321dfe0d3631c26c58ae75231662793e14acef61316e0`，`.sha256` 校验通过）
- **Git 提交与远端一致性核验**：`main` 推送 `380d564..2ee0f5d` 至 `origin/main`；`LOCAL_HEAD == ORIGIN_MAIN == ls-remote = 2ee0f5d4929f7d82d2e33d998402ec9ba723d3ad`，`git diff HEAD..origin/main` 为 `0` 行差异。

---

## 2026-12-16 — 对比报告与按批次验收台账重构、隔离子进程与 AI 基座修复、批量 PDF 路径改造及离线包校验

### 一、需求背景与总体架构设计

围绕内网生产联调与验收反馈，本轮在保持单笔双版 PDF 对比引擎（`engine-v3.1-recovery-rc1`）确定性内核与 Fail-Closed 契约不变的前提下，完成五大主题改造：

1. **对比报告与验收台账体系重构**：恢复单笔与批次对比报告中仅限核心对比矩阵字段的「引擎差异与结构化证据」模块；统一展示层结论中文化映射而不改底层状态码；单笔与批次 HTML 报告共享 `DESIGN.md` 零多余圆角视觉规范；以批次为最小单位重构批量任务报告与前端验收台账（支持按单日与日期范围检索、在线预览及导出）。
2. **PDF 隔离子进程启动与资源治理加固**：消除单槽环境后台预热阻塞、子进程无就绪握手与 `GLOBAL_RESOURCE_GOVERNOR` 槽位泄漏引发的 120s 排队超时问题。
3. **AI 基座鉴权与场景契约修复**：完善 HTTP/业务 `401` 令牌过期自动刷新（`autoFlush=True`）、凭证指纹缓存失效与仅携带 `token` Header 的自愈降级；修复 `promptParams` 发送 4 个参数与已发布场景 3 个占位符不匹配引发的 `code=400` 失败。
4. **批量 PDF 获取路径改造（打印商本地只读目录 + 青云新目录）**：打印商 PDF 不再查询 Oracle，改为从可配置的部署服务器本地只读目录 `VENDOR_PDF_DIR`（`10.154.0.73` 默认 `/home/ruiapp/rzpdf/{保单号}.pdf`）读取，原 Oracle 逻辑注释停用保留以便随时恢复；青云打印平台 PDF 扫描根目录更新为 `print-verify/inbound/new-pdf/{yyyy}/{mm}/{dd}/{policyNo}.pdf`。
5. **工程治理与离线部署交付**：同步更新 `DESIGN.md`、`PRODUCT.md`、`AGENTS.md`、`docs/ai-base-scene-prompts.md`、`docs/DEPLOY_OFFLINE_LINUX.md` 与前后端「更新日志」；恢复 `package.json` 并重新构建、全量校验 Linux x86_64 离线全量包与增量升级包。

### 二、技术改造、代码实现与问题修复（按主题）

#### 主题 1：对比报告核心证据、结论中文化、`DESIGN.md` 视觉统一与按批次验收台账
- **`backend/app/services/report_export.py`**：
  - 新增 `filter_core_matrix_diffs`（按核心对比矩阵 `fieldKey` / `fieldLabel` 严格关联并按 ID 去重；当核心矩阵存在时，未标注字段的差异仅关联到存在实际差异的核心字段，彻底排除全一致或正文偶然提及字段名带来的无关噪声）。
  - 新增 `format_check_status_zh`、`format_verdict_zh`、`format_risk_zh`、`format_diff_type_zh`、`format_doc_type_zh`、`format_exec_status_zh`，统一 HTML / Markdown / CSV 与批次报告的中文结论展示（如 `match`/`MATCH` → `一致`、`BOTH_DIFF` → `双端差异`、`PASS` → `一致`、`FAIL` → `不一致`），不修改底层数据与状态码。
  - 抽取 `_SHARED_REPORT_CSS` 统一单笔与批次 HTML 报告样式：主容器/卡片/表格/KPI 发丝网格/差异框/截图框严格 `border-radius: 0`（仅状态徽章 `2px` 微倒角）、四角 `8×8px` 品牌蓝建筑刻度、樱桃红 `#D2042D` 语义色、`≥ 12px` 字号底线、零外网 CDN。
- **`backend/app/services/batch_report.py`**：在批次摘要中补齐互不重叠的 `abnormalPolicies`、`passRate` 与 `totalCoreFieldsDiff` 对齐字段，确保统计口径不重复、不遗漏。
- **`backend/app/api/v1/batch.py`、`backend/app/services/rbac_policy.py`**：新增 `GET /api/v1/batch/ledger-reports`（按批次聚合，支持 `date` 单日、`dateFrom`/`dateTo` 日期范围、`status` 与关键词 `q` 检索）及 `GET /api/v1/batch/jobs/{job_id}/ledger-report?inline=true` 在线预览参数，并登记 RBAC 路由权限。
- **`src/components/BatchLedgerReportsSection.tsx`、`src/components/VerificationRecordsPanel.tsx`、`src/App.tsx`**：验收台账主工作区新增「批量任务报告」主视图，按批次展示保单总数、一致数、差异数、异常数、通过率与核心差异数，支持单日/日期范围检索与 `z-50` 弹窗在线预览/导出 HTML 与 JSON，完整保留单笔「核验明细」与「归档文件」功能。

#### 主题 2：PDF 隔离子进程启动握手与队列槽位防泄漏修复
- **`backend/app/services/pdf_compare_store.py`**：
  - 在 `_warm_compare_worker_loop` 与 `_WarmCompareSlot.ensure_started` 中增加显式就绪握手与 `30s` 启动超时，子进程启动异常时快速失败并清理进程树，不再长期停留在初始化阶段占满槽位。
  - 为 `_WarmComparePool.acquire` 增加超时、取消检测、租约续期及后台预热让出机制（真实对比任务到达时立即中止后台预热释放槽位）；将 `_WARM_POOL.acquire` 纳入 `GLOBAL_RESOURCE_GOVERNOR` 的 `try...finally` 保护，彻底消除 `当前活跃槽位 1/1` 泄漏导致的 120s 排队超时。

#### 主题 3：AI 基座 HTTP 401 令牌刷新/请求头自愈与 `code=400` 场景参数对齐
- **`backend/app/services/model_scene.py`、`docs/ai-base-scene-prompts.md`、`.env.example`、`deploy/env.example`**：
  - 为 Token 缓存增加凭证指纹校验（`.env` 凭证变更自动失效旧 Token）；核验 `scene_call` 返回 HTTP/业务 `401` 时触发 `_ensure_token(..., failed_generation=generation)` 以 `autoFlush=True` 刷新 Token 重试（排除 `token_fetch` 阶段无效循环）。
  - 对齐内网直调场景接口规范（仅需 `token` Header，无需 `appId` Header）：运行时若刷新 Token 后仍因 `appId` Header 报 401 则自动降级为仅带 `token` Header 并记住该凭证偏好，同时将 `.env.example`、`deploy/env.example`、`docs/DEPLOY_OFFLINE_LINUX.md` 与 `UPGRADE_MANIFEST` 推荐值统一为 `MODEL_SEND_APP_ID_HEADER=false`。
  - 修复 `code=400` 场景参数个数不匹配：已发布场景提示词（`backend/app/prompts/scenes/audit.txt`）仅定义 3 个占位符（`{taskType}`、`{title}`、`{articleContent}`），`_matrix_params()` 默认收敛为严格发送这 3 项，不再默认附带历史遗留的 `articleRefineContentLength`（保留可选开关 `MODEL_INCLUDE_CONTENT_LENGTH_PARAM=true` 兼容旧场景），并在 `code=400` 时输出明确参数核对提示。

#### 主题 4：批量 PDF 获取路径改造（打印商本地目录 + 青云打印平台新目录）
- **新增 `backend/app/services/vendor_pdf_loader.py`**：实现 `check_vendor_pdf_dir`、`resolve_vendor_pdf_path`、`lookup_vendor_local_pdf`，按 `{VENDOR_PDF_DIR}/{保单号}.pdf` 严格只读读取打印商 PDF；完整处理并记录目录不存在（`DIR_NOT_FOUND`）、目录/文件读取权限不足（`DIR_PERMISSION_DENIED` / `PERMISSION_DENIED`）、文件不存在（`NOT_FOUND` → 标记 `SKIPPED` + `WAITING_PAIR` 支持补齐后跨批重配）、非法保单号/路径穿越/符号链接逃逸（`INVALID_PATH`）与空文件/坏魔数/超限/损坏文件（`CORRUPTED_PDF`）异常。
- **`backend/app/core/config.py`、`backend/app/services/batch_runner.py`、`backend/app/services/batch_pipeline.py`、`backend/app/api/v1/batch.py`、`src/types/batch.ts`、`src/components/BatchJobsPanel.tsx`**：
  - 新增可配置环境变量 `VENDOR_PDF_DIR`（默认 `/home/ruiapp/rzpdf`），`BATCH_PIPELINE_MODE` 默认切换为 `qingcloud_local`；原 Oracle 查询与下载逻辑注释停用并保留代码以便后续恢复；前端与 `/api/v1/batch/health`、`/connections/check` 支持 `QINGCLOUD_LOCAL` 就绪检测。
- **`backend/app/core/config.py`、`backend/app/services/s3_client.py`、`backend/app/services/batch_runner.py`、`backend/app/api/v1/batch.py`**：
  - 将青云打印平台 PDF 默认扫描根目录由 `ppf/new/` 更新为 `print-verify/inbound/new-pdf/`（匹配 `print-verify/inbound/new-pdf/{yyyy}/{mm}/{dd}/{policyNo}.pdf`），并确保按日扫描始终覆盖 `{root}{yyyy}/{mm}/{dd}/` 路径。

#### 主题 5：文档治理、`package.json` 恢复与 Linux 离线部署包重建
- 同步更新 `DESIGN.md`、`PRODUCT.md`、`AGENTS.md`、`docs/ai-base-scene-prompts.md`、`docs/DEPLOY_OFFLINE_LINUX.md`、`.env.example`、`deploy/env.example`、`scripts/build_civs_offline_packages.py` 以及前后端「更新日志」种子（`src/data/roadmapSeed.ts`、`backend/app/services/roadmap.py`）；重新生成恢复项目根目录 `package.json`。

### 三、测试验证与验收结果

- **对比报告、台账与 RBAC 回归**：`pytest backend/tests/test_batch_ledger_report.py backend/tests/test_track_s1_rbac_and_sessions.py backend/tests/test_track_a1_reliability.py backend/tests/test_track_b_audit_fixes.py backend/tests/test_batch_report.py` 全部通过（**29 passed**）；扩展回归 `batch_report / batch_ledger / report_export / rbac` 通过（**19 passed**）。
- **AI 基座 401/400 与参数一致性测试**：`backend/tests/test_model_scene.py` 新增 `test_scene_call_http_401_auto_falls_back_to_token_only_header` 与 `test_prompt_params_strictly_match_scene_audit_template_placeholders`，全量通过（**38 passed**）。
- **隔离子进程握手验证**：Windows 实机 `spawn` 隔离子进程启动就绪握手与单槽超时释放验证通过。
- **打印商本地目录与青云新路径回归**：新增 `backend/tests/test_vendor_local_pdf_pipeline.py` 并更新 `test_config_batch_settings.py` / `test_qingcloud_oracle_pipeline.py`，全量运行青云 S3 与批量对比回归套件通过（**46 passed**）。
- **前端构建与治理测试**：`npm run typecheck` 通过，`npm test` **72/72** 通过（含 `u1DesignGovernance.test.ts`），`npm run build` 生产构建通过。
- **Linux x86_64 离线部署包最终重建与全量校验**：执行 `python scripts/build_idiff_offline_packages.py` 重建并逐项校验外层 `.sha256`、内层 `SHA256SUMS`、`.sh` LF 行尾与 `0755` 权限、无 `.env/.data/.venv/.pdf/Docker` 泄漏、99 个 Linux wheels + Python 3.11.18 + PP-OCRv4 + `libgomp.so.1`（全量包）、`UPGRADE_MANIFEST.json` 与 `offline-upgrade.sh`/`offline-rollback.sh` 路径一致性，以及最新前后端产物完整性：

| 包 | bundleVersion | 文件数 | 体积 | 归档 SHA-256 |
|---|---|---:|---:|---|
| full | `1.0.0+429d3ef24034` | 1870 | 505.1 MB | `eed6227572f31e7eb44132c099ad266eaabd95e371be575078d4a18599d0bb95` |
| upgrade | `1.0.0+a826445665e5` | 1760 | 59.2 MB | `a84d534aac1afa6979dedb95b6fda65e5765f89ab81d01230bffe8239ea2c82d` |

---

## 2026-12-15 — 离线部署包重建校验：对齐 HEAD `51b670f`、增量清单与升级/回滚脚本

### 一、背景与目标

上一轮 `dist-offline` 产物 `RELEASE.gitCommitSha` 仍为 `c94431d`（且 `dirty=true`），未覆盖后续工作台 UI 收口提交；增量包 `UPGRADE_MANIFEST.replacedPaths` 亦未列出升级脚本实际替换的 `docs` / `.env.example`。本轮按 `docs/DEPLOY_OFFLINE_LINUX.md` 全量重建并校验全量安装、增量升级与回滚路径。

### 二、已完成动作

1. **打包脚本**：`scripts/build_civs_offline_packages.py`（经 `build_idiff_offline_packages.py` 入口）将 `UPGRADE_MANIFEST.replacedPaths` 与 `deploy/offline-upgrade.sh` / `offline-rollback.sh` 对齐，补入 `docs`、`.env.example`。
2. **重建**：`python scripts/build_idiff_offline_packages.py`（含 `npm run build`），产物写入 `dist-offline/`。
3. **文档**：`docs/DEPLOY_OFFLINE_LINUX.md` 明确增量包含 `.env.example`，并要求 `replacedPaths` 与升级/回滚脚本一致。
4. **校验**：外层 `.sha256`、内层 `SHA256SUMS` 全量通过；`gitCommitSha=51b670f…`；99 wheels；无 `.env`/`.data`；升级包不含 wheels/OCR/Python 归档；前端含「高亮显示」与品牌栈、无「跨页重排流」。

### 三、产物指纹（最终包）

| 包 | bundleVersion | 归档 SHA-256 |
|---|---|---|
| full | `1.0.0+970b40d3811b` | `56bf4d4742da86572ec515acd7c4826094c26af481399ccc248e9d62787d31ed` |
| upgrade | `1.0.0+f845a54752d1` | `dc2c87b0983f00b973b661f4ca60ce135a3fa06a673e10e3821bdd539383a0a3` |

> 说明：本轮工作区含未提交的打包/文档修正，故 `RELEASE.dirty=true`；`gitCommitSha` 已对齐 `51b670f5da379491990c161bd4529aa9e8ddcd6e`。内网正式冻结前可先提交修正再于干净检出重打一版。

---

## 2026-12-15 — 三栏 PDF 对比工作台顶栏收口：移除跨页重排流、高亮开关归位、缩放上限与按钮去图标

### 一、需求背景与改造目标

针对双版 PDF 三栏语义对比工作台（`RealPdfDualViewer`）顶栏控件做一轮交互收口，降低视图切换噪音、把画布联动开关统一靠右，并补回可关闭的画布高亮控制：

1. 删除视图态「跨页重排流」，视图模式收敛为「双栏页对照 | 视觉热力图」。
2. 在「同步滚动」旁增加「高亮显示」开关（默认开启，仅双栏对照画布生效）。
3. 画布放大比例上限由 `145%` 提升至 `200%`（下限仍为 `70%`）。
4. 「同步缩放 / 同步滚动 / 高亮显示」三枚开关统一置于顶栏容器最右侧。
5. 「本页核对 / 全部页核对 / 归档至验收台账」去掉装饰性前置图标（加载中仍保留旋转指示）。

### 二、技术改造与代码实现

1. **视图态收敛（`src/components/RealPdfDualViewer.tsx`、`src/utils/viewerRegistry.ts`）**：
   - `viewMode` 类型由 `'side' | 'reflow' | 'heatmap'` 收敛为 `'side' | 'heatmap'`；移除 `renderReflowPane`、`reflowAvailable` / `hasReflowOrMultiPageMatches` 前端引用及相关 lucide 装饰图标导入。
   - `viewerRegistry` 中 PDF 双屏查看器 `supportedModes` 同步去掉 `'reflow'`。
   - 热力图空态文案去掉「切回跨页重排流」引导，仅提示切回「双栏页对照」。
2. **顶栏联动开关与缩放（`RealPdfDualViewer.tsx`、`src/index.css`）**：
   - 新增本地状态 `highlightsOn`（默认 `true`），画布 `highlightsVisible = viewMode === 'side' && highlightsOn`。
   - `setPaneZoom` 钳制范围改为 `Math.max(70, Math.min(200, …))`。
   - 顶栏右侧 `.wb-bench-toolbar-sync`（`margin-left: auto`）并列「同步缩放 / 同步滚动 / 高亮显示」三枚 `GlassSwitch`；`.wb-bench-toolbar` 去掉仅靠 `space-between` 的隐式分栏，改为明确靠右钉住联动开关组。
3. **核对 / 归档按钮去图标**：三枚主操作按钮改为纯文字；「本页核对 / 全部页核对」仅在 loading 时保留 `Loader2` 旋转指示。
4. **规范同步（`DESIGN.md`、`AGENTS.md`）**：
   - `DESIGN.md` 模块 4 与画布缩放契约、Change Log 同步记录：无「跨页重排流」、顶栏右侧三开关、缩放 `70%–200%`、核对/归档无装饰图标；侧栏继续不放「高亮差异」开关。
   - `AGENTS.md` 通用文档 / 侧栏 UX 不变量同步：高亮由工作台顶栏「高亮显示」控制；双屏视图仅 `双栏页对照 | 视觉热力图`。

### 三、变更文件与验证说明

| 路径 | 变更要点 |
|---|---|
| `src/components/RealPdfDualViewer.tsx` | 删 reflow 视图；加高亮开关；缩放上限 200%；三开关靠右；核对/归档去图标 |
| `src/utils/viewerRegistry.ts` | PDF viewer `supportedModes` 去掉 `reflow` |
| `src/index.css` | `.wb-bench-toolbar` / `.wb-bench-toolbar-sync` 靠右布局 |
| `DESIGN.md` | 模块 4、缩放契约与当日 Change Log |
| `AGENTS.md` | 侧栏高亮与视图态不变量 |

本轮为前端工作台顶栏 UI/UX 收口，未改动 `backend/app/services/pdf_compare/*` 冻结引擎、协议或任务表；后端 Ground Truth / 多格式引擎回归未纳入本轮范围。前端以既有类型与设计规范对齐为准，待工作台实机点验：视图切换仅两态、高亮可关可开、缩放可达 200%、三开关靠右、三按钮无装饰图标。

---

## 2026-12-15 — 内网 AI 基座全链路修复与可观测性持久化、工作台 Agent 过程式进度、核心字段矩阵收敛及离线部署包复核重构

### 一、需求背景与改造目标

1. **内网 AI 基座调用失败与监控空白排查修复**：公司内网 Linux 服务器（`/civs`，`deploy/offline-nohup.sh` 启动）部署后，调用公司瑞博士 AI 基座（`http://10.0.131.90`）在场景接口阶段返回 `HTTP 401`，且前端「AI 调用情况」无任何记录、「系统诊断」误判未配置，无法有效定位故障。需端到端审查配置加载、URL 归一化、鉴权请求头大小写、超时上限、异常捕获、数据库持久化及前端诊断展示，确保所有成功、失败及降级调用均可追溯，严禁使用模拟数据或测试桩。
2. **双版文档对比工作台精简与 Agent 过程式实时进度**：
   - 删除画布上方运行中进度文案；工作台元信息条仅保留「文档类型」与「文档标识」；删除顶部状态栏重复展示的「文档标识」。
   - 在右侧「差异清单」区域，比对进行中以类似 AI Agent 的中文过程式时间线动态呈现任务读取、解析、分析、比对与结果生成各阶段的真实执行状态与操作摘要，严禁虚构进度。
   - 切换公司 AI 基座应用标识为 `rizecore-aip`（真实密钥仅保存在本地/服务器 `.env`，绝不入库 Git）。
3. **核心字段对照矩阵收敛与规范落盘**：从核心字段对照矩阵中移除「附加险保障表（`RiderSchedule`）」；完整梳理电子保单（16 项）与产品说明书（10 项）核心字段清单并形成 `docs/core-fields-reference.md`。
4. **Linux 离线部署手册与离线包全面复核重构**：全面核对 `docs/DEPLOY_OFFLINE_LINUX.md`、打包脚本与运维脚本（全量安装、增量升级、版本回滚、`nohup` 与 `/civs → /idiff` 迁移），修正过时项并重新构建、校验全量与增量离线压缩包。

### 二、架构设计与技术改造

1. **AI 基座协议对齐与精确请求头通道（`backend/app/services/model_scene.py`）**：
   - 补齐 `.env` 兜底加载（测试环境自动禁用防污染）、`AI_*` 兼容环境变量别名，以及裸地址 `MODEL_BASE_URL` 自动补全 `/api/domain/call/` 与推导 `MODEL_TOKEN_URL`（`/api/getToken`）。
   - 针对 Python `urllib.request` 会将自定义 HTTP 头自动 Title-Case（导致 `token` → `Token`、`appId` → `Appid` 触发内网网关 `401`）的问题，实现 `_ExactHeaderHTTPConnection` / `_ExactHeaderHTTPSConnection` 保留原始大小写线缆请求头，同时不破坏既有 `_HTTP.open` 测试钩子；新增 `MODEL_SEND_APP_ID_HEADER` 开关与 `MODEL_USER_INFO` 独立 `appId` 支持。
   - 将 AI 场景调用默认超时由 `8s` 提升至 `30s`（环境变量上限 `120s`），并在 `workbench_settings.py` 自动升级历史默认值 `8.0 → 30.0`。
   - 新增 `config_diagnostics()` 与 `diagnose_ai_base()`（含 DNS/TCP/getToken/场景调用分段探针，遇 `HTTP 401` 时自动执行携带与不携带 `appId` 头 A/B 诊断并输出脱敏排障建议）。
2. **AI 调用全链路持久化与实时诊断（`ai_observability_store.py`、`main.py`、`governance.py`、`doctor_diagnose.py`）**：
   - 在 `backend/app/main.py` 显式导入 `app.models.reliability` 确保 `ai_invocation_logs` 等表随 ORM 元数据注册。
   - 在 `ai_observability_store.py` 新增幂等落库 `persist_ai_traces()`（按 `traceId` 去重、带 savepoint 防缺表崩溃）与 `list_persistent_ai_invocations()`，并接入同步/异步 PDF 比对（`pdf_compare_store.py`）、批量流水线（`batch_pipeline.py`）与终验接口（`api/v1/pdf.py`）；`llm_triage.py` 与 `final_verify.py` 在未配置、禁用、跳过、策略冲突等路径均补齐真实事件记录。
   - `GET /api/v1/pdf-compare/ai-invocations` 融合数据库持久化台账与内存环形缓冲，同时返回 `invocations` 与 `items` 字段；新增 `POST /api/v1/governance/ai-probe`（管理员权限，已纳入 `rbac_policy.py`）供「系统设置 → 系统诊断」一键实测连通性与 401 排查；升级 `scripts/doctor_diagnose.py` 的 `--check ai` 分段输出。
3. **工作台精简与真实 Agent 过程式进度（`pdf_compare_store.py`、`RealPdfDualViewer.tsx`、`App.tsx`、`AiObservabilityPanel.tsx`、`SystemDiagnosticsSection.tsx`）**：
   - `pdf_compare_store.py` 的 `_write_progress` 与 `_public` 真实记录按时间顺序推进的 `progress.steps[]`（阶段名称、状态、百分比、耗时 `elapsedMs` 及真实操作明细 `updates[]`）。
   - `RealPdfDualViewer.tsx` 删除画布上方进度文本、将元信息条收敛为仅保留「文档类型 / 文档标识」，并在右侧「差异清单」侧栏实现基于 `progress.steps[]` 的中文 Agent 过程式执行时间线；`App.tsx` 删除顶部状态栏重复的「文档标识」并修复登录态下自动拉取 `invocations ?? items`。
   - `AiObservabilityPanel.tsx` 与 `SystemDiagnosticsSection.tsx` 修复状态计数与配置判断，展示 HTTP 状态码、重试次数、上游错误码、平台 traceId、接口路径、失败阶段与诊断提示，并集成「实测 AI 基座连通性」按钮与持久化调用日志检索表。
4. **核心字段对照矩阵收敛与规范文档（`policy_contract.py`、`ai_matrix.py`、`final_verify.py`、`docs/core-fields-reference.md`）**：
   - 移除电子保单核心字段矩阵中的 `RiderSchedule`（附加险保障表），保单核心字段收敛为 16 项、产品说明书保持 10 项；多附险明细差异继续由正文/表格比对层完整承载。
   - 新建 `docs/core-fields-reference.md`，完整记录电子保单 16 项与产品说明书 10 项核心字段的 `fieldKey`、中文名称、默认关注状态、AI 出站脱敏标记、抽取归一化规则及 Fail-Closed 终验护栏。
5. **Linux 离线部署手册、运维脚本与离线包复核重构（`docs/DEPLOY_OFFLINE_LINUX.md`、`scripts/build_civs_offline_packages.py`、`deploy/offline-upgrade.sh`、`deploy/offline-nohup.sh`）**：
   - 修正部署手册中残留的 `civs` 服务名、`MODEL_APP_ID="aikb"`、`build_offline_bundle.py` 旧脚本名、缺失的 `20261214_0008` 迁移链及不存在的 `m0_intranet_readonly_checks.sql` 引用；补充 `MODEL_APP_ID="rizecore-aip"` / `MODEL_USER_INFO` / `MODEL_SEND_APP_ID_HEADER` / `MODEL_TIMEOUT_SECONDS` 配置示例、目录树中 `offline-nohup.sh` / `offline-upgrade.sh` / `offline-rollback.sh` / `core-fields-reference.md` 说明及 AI 401/超时/无日志排障条目。
   - 打包脚本 `DEPLOY_DOCS` 纳入 `core-fields-reference.md`，`UPGRADE_MANIFEST.json` 纳入新增 AI 环境变量提示；`deploy/offline-nohup.sh` 兼容识别历史 `civs.pid`；`deploy/offline-upgrade.sh` 同步迁移范围提示至 `20261214_0008`。

### 三、测试验证与验收结果

| 验证项 | 命令 / 范围 | 实测结果 |
|---|---|---|
| 后端 AI 基座、可观测性、RBAC、终验与核心矩阵回归 | `pytest`（`test_model_scene.py`、`test_ai_matrix_boundary.py`、`test_llm_triage_failed_trace.py`、`test_vision.py`、`test_track_s1_rbac_and_sessions.py`、`test_track_l1_logging_outbox_and_lifecycle.py`、`test_track_b_audit_fixes.py`、`test_track_b2_product_manual_and_llm.py`、`test_batch_verify.py`、`test_five_gaps_remediation.py`） | **PASS**（首批 66/66 + `RiderSchedule` 移除后 60/60 全部通过） |
| 前端类型检查、单测、设计治理与生产构建 | `npm run check`（`tsc --noEmit` + `tsx --test` + `vite build`） | **PASS**（0 TS 错误，**72/72** 单测通过，`dist/` 构建成功） |
| Linux x86_64 离线全量包 & 增量升级包构建与校验 | `scripts/build_idiff_offline_packages.py --skip-build` + 压缩包完整校验脚本 | **PASS**：全量包 `idiff-1.0.0-linux-x86_64-offline-full.tar.gz`（`1869` 文件 / 99 wheels / Python 3.11.18 / `bundleVersion=1.0.0+dc73e8c3ad01`）与增量包 `idiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz`（`1759` 文件 / `bundleVersion=1.0.0+af019e9a2052`）的 `.sha256`、`SHA256SUMS`、零违禁文件、`.sh` LF+`0755` 及最新源码校验全部通过 |
| 公司内网 Linux 实机 AI 基座（`http://10.0.131.90`，`rizecore-aip`）联调与离线包实机安装验收 | 目标内网服务器 `/civs` 或 `/idiff` | **NOT VERIFIED**（待将新版离线增量包或全量包部署至公司内网 Linux 服务器后执行 `doctor.py diagnose --check ai --env-file .env` 及 Web「实测 AI 基座连通性」现场实测） |

---

## 2026-12-15 — IntelliDiff 信息架构、全局导航、工作台 UI/UX 系统化升级与运行环境问题修复

### 一、需求背景与改造目标

- 基于 IntelliDiff 现有 6 大格式对比引擎（PDF、图片、纯文本、结构化数据 JSON/XML/YAML/CSV、Markdown、代码）与保险电子保单专项核验能力，全面重构信息架构、左侧全局导航与工作台交互，解决分组职责模糊、专业工作台格式选择冗余、标题装饰性图标干扰、大型网站式页脚占屏及跨任务恢复不便等问题。
- 在严格保留既有品牌体系、六字体排版、Cut-Glass 视觉规范、冻结 PDF 引擎与单源任务/协议底座的前提下，提升桌面端复杂比对场景的操作效率、信息密度与长期可扩展性。

### 二、架构与信息架构设计

1. **五组一体化导航与职责分层**：
   - 独立主入口：**＋ 新建对比**（`/compare/new`），统一承接多格式上传、自动格式识别、兼容性校验与直接粘贴比对。
   - **内容对比**：`PDF 对比`（`/`、`/compare/pdf`）、`图片对比`（`/compare/image`）、`文本对比`（`/compare/text`）、`结构化数据`（`/compare/structured`，统一覆盖 JSON/XML/YAML/CSV）、`Markdown 对比`（`/compare/markdown`）、`代码对比`（`/compare/code`）。
   - **业务核验**：`保单核验`（`/verify/policy`，复用现有 PDF 引擎并自动锁定 `policy_contract` 策略）与 `批量核验`（`/batch-jobs`）。
   - **任务中心**：`任务管理`（`/tasks`）、`历史记录`（`/tasks/history`）与保留独立双轨核算、回收站、审计与图文报告导出职责的 `验收台账`（`/verification-records`，兼容 `/analytics` 与 `/contracts`）。
   - **系统管理**：`系统设置`（`/settings`，采用内部标签页收口配置与实时「系统诊断」）。
   - **帮助与文档**：`使用指南`（`/help/guide`）、`实施指南`（`/guides`）、`更新日志`（`/roadmap`）、`关于系统`（`/help/about`）。
2. **RBAC 权限联动与单一事实来源**：
   - 通过 `src/utils/navPolicy.ts` 按 `viewer / reviewer / admin` 角色动态过滤新建入口与菜单分组（非 `admin` 隐藏系统管理，`viewer` 隐藏写入创建入口）。
   - 「任务中心」直接读取统一任务接口 `/api/v1/compare/tasks`，「系统诊断」直接探测 `/api/v1/health`、`/api/v1/compare/capabilities` 与 `/api/v1/pdf/vision-health`，不新增重复任务表、引擎或接口。

### 三、技术改造与代码实现

1. **左侧非覆盖式伸缩导航与五区壳层（`src/workbenchRoutes.ts`、`src/utils/navPolicy.ts`、`src/components/SidebarNav.tsx`、`src/components/AppShell.tsx`、`src/index.css`）**：
   - 桌面端（`≥1024px`）采用非覆盖式 Flex 布局，展开 `240px` / 折叠 `64px`，`220ms cubic-bezier(0.22, 1, 0.36, 1)` 平滑过渡，并在过渡结束后自动派发 `resize` 事件通知画布、图表及查看器重算；折叠态仅展示图标与完整悬停提示；支持分组折叠状态持久化（`localStorage`）、`[` 键快捷切换侧栏与专注模式；窄屏（`<1024px`）保留 `248px` 抽屉导航并优化抽屉头品牌标题字号避免截断。
   - 移除侧边栏底部的引擎状态文案，迁至「系统设置 → 系统诊断」集中展示真实探测状态。
   - 新增全局快速跳转面板 `src/components/CommandPaletteModal.tsx`（`Ctrl+K` / `⌘+K` 触发，支持关键字检索、方向键与回车跳转）。
2. **统一对比工作台与 P0/P1 实用功能（`src/components/MultiFormatWorkbench.tsx`、`src/utils/compareWorkbenchPrefs.ts`）**：
   - 专业格式路由默认锁定对应引擎，移除冗余「格式路由」下拉（仅 `/compare/new` 保留路由选择；结构化数据工作台保留 JSON/XML/YAML/CSV 子格式选择）。
   - 落地 **直接粘贴对比**（覆盖纯文本、JSON/XML/YAML/CSV、Markdown、代码，前端构造标准 `File` 复用同一 `/api/v1/compare/tasks` 引擎、安全守卫与证据协议）、**一键互换基准/目标**、**各格式参数自动记忆**（`intellidiff_compare_params_v1`）、**常用对比模板预设**、**最近对比恢复**与**一键重新比对**。
3. **统一任务中心、系统诊断与帮助中心（`src/components/TaskCenterPanel.tsx`、`src/components/SystemDiagnosticsSection.tsx`、`src/components/HelpCenterPanel.tsx`、`src/components/WorkbenchSettingsPanel.tsx`）**：
   - `TaskCenterPanel.tsx` 承接「任务管理」「历史记录」「待复核与差异」三态切换、格式/状态/关键字筛选，支持一键恢复结果至专业工作台与重新发起对比。
   - `WorkbenchSettingsPanel.tsx` 升级为 7 个内部标签页（全部配置 / 核验字段 / 批量调度 / 忽略白名单 / 告警与推送 / AI 辅助 / 系统诊断），接入 `SystemDiagnosticsSection.tsx` 实时呈现后端 API、6 大格式引擎注册表与 AI 基座只读状态。
   - `HelpCenterPanel.tsx` 提供实用型「使用指南」（三步上手、支持格式表、快捷键）与真实能力清单驱动的「关于系统」。
4. **视觉精简与设计治理固化（`src/App.tsx`、各工作台与面板、`src/utils/u1DesignGovernance.test.ts`）**：
   - 移除工作台页面大型网站式 `DirectoryFooter`，仅保留 `AppShell` 底部紧凑状态栏；移除 `MethodologyGuide` 遗留 `.dir-tray` 嵌套。
   - 全站清除页面主标题、工作台标题及内容区章节标题前的装饰性图标 / `GlassIconBadge`（覆盖 `MultiFormatWorkbench`、`ComparisonJsonPanel`、`AiObservabilityPanel`、`EngineV31AuditPanel`、`AuditLogsModal`、`PageElementsInspector`、`MethodologyGuide` 及 `App.tsx`），并在 `u1DesignGovernance.test.ts` 固化防回归断言。

### 四、问题定位与修复

1. **隔离子进程 PDF 比对报错 `AttributeError: 'DocumentSession' object has no attribute 'telemetry_snapshot'`**：
   - **根因**：项目目录从 `Print-Platform` 重命名为 `IntelliDiff` 后，本地虚拟环境可编辑安装映射文件 `backend/.venv/Lib/site-packages/__editable___print_platform_api_1_0_0_finder.py` 与 `print_platform_api-1.0.0.dist-info/direct_url.json` 仍指向旧路径；当 `multiprocessing.get_context("spawn")` 启动隔离子进程时加载了旧路径的历史 `DocumentSession` 类，触发 Fail-Closed 报错拦截。
   - **修复**：修正 `.venv` 可编辑映射与包元数据路径指向当前仓库 `backend/app`（不改动任何受保护 PDF 引擎源码），热池 `spawn` 子进程实测恢复正常。
2. **浏览器提示 `Setting up fake worker failed: Failed to fetch dynamically imported module: .../pdfjs/pdf.worker.min.mjs`**：
   - **根因**：自动化验证后临时服务停止导致已打开页面拉取 Worker 失败；同时核验确认 `dist/pdfjs/pdf.worker.min.mjs` 产物完整且后端 `main.py` 正确以 `application/javascript` 托管 `/pdfjs/`。
   - **修复**：重启本地服务并完成双 PDF 上传、PDF.js Worker 客户端渲染与后端隔离子进程比对全链路实测。

### 五、测试验证与验收结果

| 验证项 | 实测结果 |
|---|---|
| TypeScript 类型检查 / 前端单测 / 生产构建 | `tsc --noEmit` 0 错误；`npm test` **72/72 PASS**（含 RBAC 过滤、直接粘贴构造、模板预设、无装饰标题 Icon 与无大型 Footer 守卫）；`vite build` **PASS**（1.80s） |
| 实机浏览器 4 视口布局与功能验收（`1920×1080` / `1440×900` / `1280×800` / `768×900`） | 全部 **PASS**：侧栏 `240px ↔ 64px` 非覆盖同步伸缩、0 横向溢出、0 控制台错误、0 失败请求；文本直接粘贴比对（`90 → 180` 检出 `FAIL`）、基准/目标互换、任务中心恢复、保单核验、系统诊断（6 大引擎在线）、帮助页及 `248px` 窄屏抽屉全部通过 |
| 双 PDF 上传与隔离子进程端到端验收（`http://127.0.0.1:18011/`） | **PASS**：`/pdfjs/pdf.worker.min.mjs` 返回 `HTTP 200`、双屏 `<canvas>` 完整渲染无 Worker 报错；异步任务 `PC-71701ED0`（`spawn` 隔离子进程）1.4s 完成，准确输出裁定 `不一致 (FAIL)` 与差异标记 `DIFF-0001`（`90 days` vs `180 days`），无 `telemetry_snapshot` 异常 |
| 核心文档与站内更新日志同步 | 同步更新 `DESIGN.md`、`PRODUCT.md`、`ARCHITECTURE.md`、`AGENTS.md`、`README.md`、`ROADMAP.md`、`docs/development-log.md` 及 `src/data/roadmapSeed.ts` / `backend/app/services/roadmap.py`，受保护冻结文件零改动 |

---

## 2026-12-15 — IntelliDiff 全系统品牌更名与项目重命名

### 一、统一品牌命名规范

- **中文全称**：瑞智核芯 • 智核比对（品牌前缀：`瑞智核芯`；中文简称：`智核比对`）
- **英文全称**：IntelliDiff（英文简称：`IDiff`；英文品牌全称：`RZCore · IntelliDiff`）
- **本地目录与远程仓库**：本地目录由 `D:\Print-Platform` 迁至 `D:\IntelliDiff`，GitHub 远程仓库重命名为 `IneffableGS/IntelliDiff`（完整保留分支、提交历史与远程关联）。

### 二、改造范围与兼容保护

1. **前端与用户可见文案**：统一更新 `index.html`、`metadata.json`、`package.json`、登录页 `LoginPage.tsx`、左侧导航与移动抽屉 `SidebarNav.tsx`、页脚 `DirectoryPrimitives.tsx`、多格式工作台示例 `MultiFormatWorkbench.tsx`、差异报告导出 `UnifiedDiffInspector.tsx`（导出文件前缀 `intellidiff-`）及引擎展示名 `unifiedCompare.ts`，在 `u1DesignGovernance.test.ts` 新增品牌命名规范守卫单测，并清理前端「更新日志」（`RoadmapPanel.tsx` / `RoadmapFileTree.tsx` / `roadmapSeed.ts`）中无工作内容的空日期占位，仅展示有实际工作内容的日期。
2. **后端展示、通知与导出**：统一更新 `main.py` FastAPI 文档标题、`pdf_engine.py` 引擎展示名称、`alert_notify.py` 邮件标题前缀 `[IntelliDiff]` 与系统署名、`report_export.py` HTML 导出报告标题、`prompts/scenes/` 场景提示词、`docs/ai-base-scene-prompts.md` 及 `backend/pyproject.toml` 服务描述，同步更新 `test_alert_email.py` 断言，并修复工作区错名文件 `backend/app/models/compare (1).py` → `compare.py`。
3. **工程脚本与 Linux 离线部署（统一至 `/idiff` 与 `idiff`）**：更新 `start.bat`、`start.ps1`、`start.sh`、`scripts/doctor.py`、`deploy/offline-*.sh`、`deploy/service-port.py`、`deploy/install-oracle-thick.py`、`.env.example`、`deploy/env.example`，新增标准单元 `deploy/idiff.service`（服务名 `idiff.service`、默认部署目录 `/idiff`、PID 文件 `idiff.pid`）与主打包入口 `scripts/build_idiff_offline_packages.py`（兼容保留 `build_intellidiff_offline_packages.py` 与 `build_civs_offline_packages.py` 委托）；离线整包与增量升级包统一命名为 `idiff-1.0.0-linux-x86_64-offline-full.tar.gz` 与 `idiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz`（已清理废弃旧产物）；在 `docs/DEPLOY_OFFLINE_LINUX.md` 全面切换至 `/idiff` 并新增第十二节「现有内网实例从 `/civs` 安全迁移至 `/idiff` 操作方案」；完整保留 `civs_session` / `civs_csrf` Cookie、`civs_svc_` 服务令牌、`civs-aead-v1` 加密上下文、`civs_sidebar_collapsed` 本地存储键与既有环境变量/数据库结构兼容。
4. **文档与冻结资产零改动**：同步更新 `README.md`、`PRODUCT.md`、`DESIGN.md`、`ARCHITECTURE.md`、`AGENTS.md`、`ROADMAP.md`、`docs/DEPLOY_OFFLINE_LINUX.md`、`docs/development-log.md`、`src/data/roadmapSeed.ts` 与 `backend/app/services/roadmap.py`；历史归档、ADR 与过往日志保留原貌；经 SHA-256 逐文件指纹核验，`backend/app/services/pdf_compare/`、`backend/app/services/execution_governance.py` 与 `backend/tests/ground_truth/baseline/` 全部 96 个受保护文件零字节改动。

### 三、实测验证与离线包产物

| 验证项 | 实测结果 |
|---|---|
| TypeScript 类型检查 / 前端单测 / 生产构建 | `tsc --noEmit` 0 错误；`npm test` **70/70 PASS**；`vite build` **PASS**（1.73s） |
| 品牌与契约相关后端测试 / 全量 `pytest` | 品牌相关套件 **21 passed, 3 skipped, 0 failed**；全量 **514 passed, 4 skipped**（9 项为改造前未提交 Phase 1–4 演进在宿主机 `.venv` 的既有差异） |
| 实机浏览器界面核验 (`http://127.0.0.1:8019`) | **5/5 PASS**（登录页、侧边栏、页脚、更新日志、`Swagger /docs`） |
| 受保护 96 文件 SHA-256 校验 | **0 字节改动**；无 `CLAUDE.md`，保留 `.claude/launch.json` |
| 离线全量包 (`05febae`) | `intellidiff-1.0.0-linux-x86_64-offline-full.tar.gz`（529,629,369 B，1,866 文件，SHA-256 `686afbcc...42f39d`） |
| 离线增量包 (`05febae`) | `intellidiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz`（62,033,911 B，1,756 文件，SHA-256 `d32d2d14...ba44`） |
| Git 仓库重命名与远端同步 | 远程仓库重命名为 `IneffableGS/IntelliDiff`，`main` 与 `origin/main` 已同步 |

---

## 2026-12-14 — Phase 4 全系统独立事实审计、准确性评估、性能优化、安全治理与 RC 发布候选建设

### 一、实际完成范围与核心度量

1. **多格式 Ground Truth 基准体系与准确性提升**：
   - 新增版本化多格式 Ground Truth 清单 `backend/tests/ground_truth/multi_format/manifest.json` 与自动化评测套件 `backend/tests/test_multi_format_accuracy_and_security.py`（覆盖全部 8 种非 PDF 格式共 **48 组确定性用例**，涵盖正常语义、边界容错、Fail-Closed 与安全攻击 PoC）。
   - **修复前 vs 修复后实测对比**：通过用例 `29/48 → 48/48`（0 崩溃），Precision `0.8696 → 1.0000`，Recall `0.7692 → 1.0000`，F1 `0.8163 → 1.0000`，FPR `0.2727 → 0.0000`，FNR `0.2308 → 0.0000`，Verdict Agreement `0.7500 → 1.0000`，Coverage Accuracy `0.8958 → 1.0000`，Location Accuracy `0.7692 → 1.0000`，Evidence Completeness `0.7692 → 1.0000`，Fail-Closed Effectiveness `0.5455 → 1.0000`。
2. **全引擎算法缺陷、安全漏洞与架构治理收敛（16 个后端与服务端文件）**：
   - **纯文本（`text_common.py`、`text_engine.py`）**：二进制伪装 Fail-Closed `INCOMPLETE`、严格模式末尾换行与 `"NONE"` 行尾符差异、段落模式空白规范化、行移动检测规范化、$O(N)$ 首尾剪枝与 `413` 体积预算守卫。
   - **结构化数据（`structured_engine.py`、`json_engine.py`、`xml_engine.py`、`yaml_engine.py`、`csv_engine.py`）**：JSON 64 位整数 `Decimal` 精确对比、`MAX_JSON_DEPTH = 128` 与 `by_key` 重复键告警；XML 全量 `DOCTYPE|ENTITY|ELEMENT|ATTLIST|NOTATION` 拦截、完整子树 SHA-256 与混合内容 `.tail` 差异、`MAX_XML_DEPTH = 128`；YAML 引号感知流式解析、PyYAML `_StrictSafeLoader` 与回退解析器统一 `MAX_YAML_DEPTH=64`/`MAX_YAML_NODES=20000` 炸弹守卫、补齐 `ignoreKeyOrder`/`numericTolerance`/`unordered` 选项；CSV 重复表头消歧、参差行溢出列检测、重复主键跳过行记入 `uninspected` 与公式前缀注入检测（`stats.formulaCellCount` + `security/formula_risk`）。
   - **图像视觉（`image_engine.py`）**：PNG IDAT 有界流式解压拦截压缩炸弹（Fail-Closed `INCOMPLETE`）、`bytearray` 切片 RGB/Gray 转 RGBA、同行字节快路、大图步进 SSIM、全透明像素视觉等价与 `strict_pixel` 容器字节差异说明。
   - **Markdown（`markdown_engine.py`）**：剔除控制字符的白名单 URL 校验、GFM 表格单元格内联安全扫描、预转义拦截 `<script|iframe|svg|math|object|embed|style|form>` 与 `on*`/`srcdoc`/`formaction` 属性、标题层级与代码块语言键、真实链接/图片行号与 $O(N)$ 剪枝。
   - **多语言代码（`code_engine.py`、`base_native.py`）**：Python 三引号多行字符串注释剔除、AST 默认参数/装饰器/模块常量捕获与确定性 SHA-256 `bodyDigest`、语法降级强制 `REVIEW_REQUIRED`、`O(T)` Token 首尾剪枝。
   - **平台解耦与资源背压（`resource_guard.py`、`formats.py`、`task_model.py`、`service.py`、`cli_runner.py`、`server.ts`）**：新增 `resource_guard.py` 按 `ResourceProfile` 执行体积/超时/并发槽位控制；解除 `formats.py` 对 `code_engine.py` 的反向依赖；`server.ts` 补齐 3 项安全响应头、13 处 RBAC 角色守卫、4 类接口字段白名单（防批量赋值）、并发上限 `4`（`429`）与 `504` 超时处理。
3. **性能优化实测（`backend/scripts/benchmark_multi_format.py`，5 轮独立计时 + 峰值内存分离测量）**：
   - 图像 Large P50：`912.67ms → 62.75ms`（**14.54×**），Medium P50：`267.71ms → 31.58ms`（**8.48×**）；
   - 代码 Large P50：`874.48ms → 125.75ms`（**6.95×**），Medium P50：`96.76ms → 30.37ms`（**3.19×**）；
   - Markdown Large P50：`474.13ms → 179.14ms`（**2.65×**）；
   - 文本/JSON/YAML/CSV 同步提速 **1.02×–1.94×**，所有 24 组规模组合 P95 均低于 `185ms`、峰值内存低于 `6.9 MiB`。
4. **前端 UI/UX 优化与 6 个零引用死文件清理**：
   - `MultiFormatWorkbench.tsx` 补齐 `REVIEW_REQUIRED` 样式与双槽拖拽上传反馈；`TextDiffViewer.tsx` / `StructuredDataViewer.tsx` / `MarkdownDiffViewer.tsx` / `UnifiedDiffInspector.tsx` 落地差异点击居中滚动、大文件渐进窗口渲染与 CSV 公式风险中性警示条。
   - 删除 6 个经全库检索零引用的历史死文件（`BatchSimulator.tsx`、`ContractViewer.tsx`、`DiagnosticWorkbench.tsx`、`DiffTable.tsx`、`XmlInspectorModal.tsx`、`workspacePanelState.ts`）并同步更新 `DESIGN.md`。
5. **文档同步、更新日志对齐与 20 章节 RC 验收报告**：
   - 同步更新 8 份核心文档（`PRODUCT.md`、`DESIGN.md`、`ARCHITECTURE.md`、`AGENTS.md`、`README.md`、`ROADMAP.md`、`docs/DEPLOY_OFFLINE_LINUX.md`、`docs/development-log.md`），产出 20 章节独立审计与 RC 报告 `docs/proposals/multi-format-platform/PHASE_4_AUDIT_AND_RC_ACCEPTANCE_REPORT.md`，并同步更新前端「更新日志」`src/data/roadmapSeed.ts` 与后端 `backend/app/services/roadmap.py`（补齐 `RM-20261214-01` 至 `RM-20261214-05`，确保前端页面与开发日志一致）。

### 二、本轮实际验证结果

| 验证项 | 命令 / 方式 | 实测结果 |
|---|---|---|
| 后端语法编译与全部单元测试（协议 + 引擎 + 48 用例 Ground Truth & 安全 PoC） | `python3 -m py_compile ...` + `python3 -m unittest ... -v` | **PASS**（43/43 测试、48/48 GT 用例，2.581s，0 崩溃） |
| 依赖安全审计 | `bun audit` | **PASS**（239 包，0 漏洞） |
| 隔离 SQLite DDL / CRUD / 回滚验证 | 内存 SQLite 复现 `compare_tasks`（`20261214_0008`） | **PASS**（`SQLITE_DDL_CRUD_ROLLBACK=OK`） |
| 前端单测与 Cut-Glass 设计治理测试 | `npm test` | **PASS**（69/69，0 失败） |
| 前端 TypeScript 检查与 Vite 生产构建 | `tsc --noEmit` (`lint_applet`) + Vite build (`compile_applet`) | **PASS**（0 错误） |
| 实机运行中 HTTP E2E（含安全头 / 401 / CSRF 403 / 5 格式对比 / 复核 / 防批量赋值） | 实测 `http://localhost:3000/api/v1/*` | **PASS**（全项断言通过并恢复预览存储） |
| 受保护 42 文件（PDF 引擎 + 治理 + Baseline GT）零字节校验 | 42 文件联合哈希与原始时间戳核验 | **PASS**（42 文件 0 字节改动，无 `CLAUDE.md`，保留 `.claude/launch.json`） |

### 三、诚实披露的 Phase 5 宿主机/内网阻塞项

- 因当前容器为无 `.git`、无 `backend/.venv`（无 FastAPI/SQLAlchemy/Pillow/OpenCV/PyYAML/PyMuPDF 轮子）、无 Chromium 与无 `public/fonts`/`backend/vendor/paddleocr` 的受限预览沙箱，**Offline Deployment Readiness**（宿主机离线 `.tar.gz` 组装与目标机安装）与 **Production Release Readiness**（真实 Git 仓库 `D:\Print-Platform` 血缘、宿主 `.venv` 全量 `pytest`、MySQL Alembic 实库升降级与 4C/8G/30s 真实保单内网实测）严格标记为 **`BLOCKED`**，已附完整 Phase 5 可执行命令清单。

---

## 2026-12-14 — Phase 2–3 全量多格式对比引擎与专业前端工作台建设

### 一、实际完成范围

1. **Phase 2A：纯文本与结构化数据对比引擎（`text_v1` + `structured_v1`）**
   - 新增 `backend/app/services/compare_engines/base_native.py`、`text_common.py`、`text_engine.py`、`json_engine.py`、`xml_engine.py`、`yaml_engine.py`、`csv_engine.py`、`structured_engine.py`。
   - **TXT（`text_v1`）**：支持 UTF-8/BOM/GB18030/Latin-1 编码检测、行尾符识别、行级对齐与行内字符级 diff、空白/空行/大小写/行尾符过滤、文件截断与二进制 Fail-Closed 保护。
   - **JSON / XML / YAML / CSV（`structured_v1`）**：覆盖 JSON 路径级递归语义树与数值精度/数组对齐、XML 安全解析（显式拒绝 `<!DOCTYPE`/`<!ENTITY` 防 XXE）、YAML 安全解析（优先 `PyYAML SafeLoader`，无 PyYAML 时走纯 Python 安全子集并内置流式/块级别名展开节点上限 `MAX_YAML_NODES=60000` 防 Billion Laughs 炸弹）、CSV/TSV 表格按表头与主键列对齐。
2. **Phase 2B：图片对比引擎（`image_v1`）**
   - 新增 `backend/app/services/compare_engines/image_engine.py`：支持 PNG/JPEG/BMP/TIFF/WebP 魔数校验与尺寸/模式解析；零依赖纯 Python 原生解码 PNG/BMP，已装 Pillow/OpenCV 时自动启用全格式像素分析；输出像素差异占比、容差掩码、差异包围框与可视化差异高亮图（base64 data URI，严格无外链）；对无法完整像素解码的退化场景严格执行 Fail-Closed（绝不静默返回 `PASS`）。
3. **Phase 3A：Markdown 文档对比引擎（`markdown_v1`）**
   - 新增 `backend/app/services/compare_engines/markdown_engine.py`：同步输出源码行级差异、Markdown 结构区块树（标题/段落/列表/表格/围栏代码块/引用/分隔线）与严格白名单 XSS 清洗后的安全 HTML（过滤 `<script>`、`<iframe>`、`on*` 事件与 `javascript:` / `data:` 危险协议）。
4. **Phase 3B：多语言代码对比引擎（`code_v1`）**
   - 新增 `backend/app/services/compare_engines/code_engine.py`：纯静态只读分析（绝不执行待对比代码），支持 Python 原生 `ast` 符号提取（类/函数/签名/装饰器/导入）以及 Java / TypeScript / JavaScript / SQL / Go / Shell / HTML / CSS / C / C++ 的轻量结构化符号与注释/空白感知对比。
5. **平台统一执行桥接与安全边界**
   - 更新 `backend/app/services/compare_platform/{formats,registry,service}.py` 与 `backend/app/api/v1/compare.py`，新增 `backend/app/services/compare_platform/cli_runner.py` 供 `server.ts`（嵌入节点 API 模式，配合 `multer` 与隔离临时目录 `.data/tmp`）通过 `execFile('python3', ...)` 真实调用 5 个 Python 原生引擎，实现开发与预览环境下 100% 真实引擎端到端运行（非前端 Mock）。
6. **前端 5 套 Cut-Glass 专业查看器与统一工作台**
   - 新增 `src/utils/compareApi.ts`、`src/components/MultiFormatWorkbench.tsx` 以及 `src/components/viewers/{UnifiedDiffInspector,TextDiffViewer,StructuredDataViewer,ImageDiffViewer,MarkdownDiffViewer,CodeDiffViewer}.tsx`。
   - 更新 `src/types/unifiedCompare.ts`、`src/utils/viewerRegistry.ts`、`src/workbenchRoutes.ts`、`src/components/SidebarNav.tsx`、`src/App.tsx`：启用全部 6 个格式路由与查看器（`pdf` / `image` / `text` / `markdown` / `structured_data` / `code`），保留 `RealPdfDualViewer` 与既有 PDF 保险/产品说明书工作台 100% 无损；为所有非 PDF 格式内置纯离线示例生成（含客户端零依赖合法 PNG 生成器）、动态格式参数面板、实时任务历史与统一差异侧栏联动。
7. **测试中发现并即时修复的真实缺陷**
   - 修复 `structured_engine.py` 中 `primaryKey` 为字符串数组（如 `["id"]`）时被 `str()` 拼接为 `"['id']"` 导致主键匹配失效的缺陷。
   - 修复 `yaml_engine.py` 纯 Python 回退解析器未展开流式容器（`[*prev, *prev]`）别名且未计入节点上限的 Billion Laughs 防护漏检，现确定性拦截并返回 `INCOMPLETE`。
   - 修复 `StructuredDataViewer`、`CodeDiffViewer`、`MarkdownDiffViewer` 中 `useMemo` 位于提前 `return` 之后违反 React Hooks 规则的问题。
8. **核心文档同步与交付报告**
   - 同步更新 `PRODUCT.md`、`DESIGN.md`、`ARCHITECTURE.md`、`AGENTS.md`、`ROADMAP.md`、`README.md`、`docs/DEPLOY_OFFLINE_LINUX.md` 与 `docs/development-log.md`，并产出 11 章节交付报告 `docs/proposals/multi-format-platform/PHASE_2_3_IMPLEMENTATION_REPORT.md`。

### 二、本轮容器内实际验证结果

| 验证项 | 命令 / 方式 | 实测结果 |
|---|---|---|
| 后端全部引擎/平台/API 语法编译 | `python3 -m py_compile backend/app/services/compare_engines/*.py backend/app/services/compare_platform/*.py backend/app/api/v1/compare.py` | **PASS**（退出码 0） |
| 后端协议与 Phase 2–3 全引擎单测（含 XXE/YAML 炸弹/XSS/PNG 像素/Python AST/CLI 端到端） | `python3 -m unittest backend/tests/test_compare_platform_protocol.py backend/tests/test_compare_engines_phase2_3.py -v` | **PASS**（40/40，0.434s） |
| 前端单测与 Cut-Glass 设计治理测试 | `npm test` | **PASS**（69/69，0 失败） |
| 前端类型检查与生产构建 | `tsc --noEmit` (`lint_applet`) + Vite build (`compile_applet`) | **PASS**（0 错误） |
| 实机开发服务器 HTTP 联调探针 | `GET /`、`GET /api/v1/health`、`GET /api/v1/auth/bootstrap-status`、未登录 `GET /api/v1/compare/capabilities` | **PASS**（200 / 200 / 200 / 401 默认拒绝 RBAC 生效） |
| 受保护 PDF 引擎、治理模块与 Frozen Ground Truth 0 字节校验 | 42 个受保护文件联合 SHA-256 核对 | **PASS**（`PROTECTED_COUNT=42 MANIFEST_SHA256=35076a272d4befa2cfd288a7bff97aa9aa84f02f8fda9a37d9bab626bc7b9ed2`，0 字节改动） |

### 三、保留的未验证边界（留待 Phase 4–5 集中验收）

- Phase 0–1 既有的生产发布门禁（Gate 0–3：真实 Git 仓库 `D:\Print-Platform` 提交与 `1bce595` 血缘核验、宿主机完整 `backend/.venv` 全量 `pytest` 与 Pillow/OpenCV/PyYAML 实测、Alembic 实库升降级、离线压缩包重构与内网实机/4C8G30s 保单性能验收）**全部如实保留为 `BLOCKED`**，不在本阶段越权放行。

---

## 2026-12-14 — Phase 0–1 独立事实审计、P0/P1 缺陷收敛与跨语言契约核验

### 一、独立审计与缺陷修复摘要

针对 `docs/proposals/multi-format-platform/PHASE_0_1_IMPLEMENTATION_AND_ACCEPTANCE_REPORT.md` 开展不预设信任的源码级独立事实审计，完整保留原报告不覆盖，并产出 20 章节独立审计与验收报告 `docs/proposals/multi-format-platform/PHASE_0_1_INDEPENDENT_AUDIT_AND_ACCEPTANCE_REPORT.md`。本轮共定位并修复 **3 项 P0、4 项 P1、3 项 P2 缺陷**：

1. **P0 缺陷收敛（后端协议、复核闭环与 RBAC 路由矩阵）**：
   - **P0-01**：修复 `backend/tests/test_track_s1_rbac_and_sessions.py` 中硬编码路由总数 `93` 与实际 `101`（`79 + 2 E0 + 5 S1 + 7 L1 + 8 P1A`）的必挂回归，同步更新 `rbac_policy.py` 与 `docs/audit/API_ROUTE_PERMISSION_MATRIX.md`。
   - **P0-02**：修复 `PATCH /api/v1/compare/tasks/{id}/diffs/{diffId}` 将统一复核状态直传 `pdf_compare_store.set_review()` 导致的 HTTP 400 崩溃与 `"rejected"` 读回静默变 `"pending"` 缺陷；在 `protocol.py` / `pdf_engine.py` / `service.py` 补齐双向状态映射、严格入参校验及不改写不可变证据的复核投影。
   - **P0-03**：修复 `protocol.py` 与 `src/types/unifiedCompare.ts` 未按真实 Engine v3.1 输出（`{x0,y0,x1,y1}` 坐标字典、`diffType`/`risk`/`method`/`fieldLabel`/`evidence.reason`、`coverage-contract-v3.1` 结构化 `coverageCompleteness` 字典）解析导致坐标丢失与 `completeness == "unknown"` 漏放 `PASS` 的 Fail-Closed 漏洞；同步将 `UnifiedLocation` 扩展覆盖全部 8 类规划格式（PDF/TXT/Markdown/JSON/XML/CSV/Image/Code）。
2. **P1 缺陷收敛（DDL、打包脚本、服务编排与前端诚实状态）**：
   - **P1-01**：在 `docs/mysql-schema.sql` 补齐 `compare_tasks` 建表 DDL 与索引，并通过 AST 自动化测试与 `models/compare.py`、`schema_contract.py` 绑定一致。
   - **P1-02**：修复 `scripts/build_civs_offline_packages.py` 移除已归档失效的 `docs/architecture.md`、改为打包根目录 `ARCHITECTURE.md` 并在 `UPGRADE_MANIFEST.json` 补全 `20261214_0008` 迁移版本。
   - **P1-03**：优化 `compare_platform/service.py`：消除 `list_tasks()` N+1 查询并统一 verdict 归一化、为 `create_task()` 增加异常回滚与孤儿 PDF 任务异步取消补偿、为 `cancel_task()` 与元数据同步补齐状态机终态守卫。
   - **P1-04**：在 `src/App.tsx` 引入显式 `capabilitiesStatus`（`'loading' | 'live' | 'fallback_offline' | 'denied'`）并透传至 `AppShell` / `SidebarNav`，移除侧栏硬编码“PDF 引擎 v3.1 已就绪”；将移动端抽屉宽度由 `w-[256px]` 对齐至 `DESIGN.md` 的 `w-[248px]`；将 `adaptPdfTaskToUnifiedResult()` 展示投影接入底栏状态条（同时纠偏上一条日志中桌面侧栏宽度 `220px / 60px` 误写，实际规范与代码均为 `240px / 64px`）。
3. **P2 文档口径收敛**：
   - 修正 `docs/DEPLOY_OFFLINE_LINUX.md` 第 109 行 `92 → 99` wheel 口径并补充 `alembic downgrade` 破坏性删除 `compare_tasks` 警告与 Oracle 只读边界；明确 `PRODUCT.md` 第 15 行 Phase 2 与 Phase 3 格式顺序。

### 二、本轮容器内实际验证结果

| 验证项 | 命令 / 方式 | 实测结果 |
|---|---|---|
| 后端 15 个核心与测试文件语法编译 | `python3 -m py_compile ...` | **PASS**（15/15） |
| 后端统一协议 / 真实 Engine v3.1 / 8 格式锚点 / MySQL DDL 单测 | `python3 -m unittest backend/tests/test_compare_platform_protocol.py -v` | **PASS**（19/19，0.125s） |
| Python vs TypeScript 跨语言协议一致性对比 | 同一真实 Engine v3.1 JSON 样本双端对比 | **PASS**（100% 等价） |
| 前端单测与设计治理守护 | `npm test` | **PASS**（69/69，0 失败） |
| 前端类型检查与生产构建 | `tsc --noEmit` (`lint_applet`) + Vite build (`compile_applet`) | **PASS**（0 错误） |
| 受保护 PDF 引擎与 Frozen Ground Truth 校验 | 独立 SHA-256 核验 | **PASS**（33 个 `pdf_compare/*.py` 与 8 个基准文件 0 改动；`ENGINE_V3_1_RECOVERY_MANIFEST.json` 9/10 `CRLF_MATCH`，`engine_version.py` 15B 既有差异维持 Gate 0 `BLOCKED` 待真实 Git 仓库 `git diff 1bce595` 核验） |

### 三、分门禁结论（未执行项严格标记 `BLOCKED`）

- **工程代码就绪度**：**PASS**（P0/P1/P2 已全部收敛）。
- **Gate 0 / Gate 1 / Gate 2 / Gate 3 宿主待补齐项**：因沙箱缺少 `.git`、`backend/.venv`、Chromium 与离线 wheel/字体资源，真实 Git 血缘、`engine_version.py` 15B 溯源、宿主全量 `pytest`、Alembic 实库升降级、浏览器 E2E、离线压缩包构建及 4C/8G/30s 真实保单性能验收维持 **`BLOCKED`**，完整命令清单已写入独立审计报告第十九节。

---

## 2026-12-14 — Phase 0 & Phase 1（Phase 1A 统一后端底座 + Phase 1B 左侧折叠导航与五区工作台）正式实施与验收

### 一、实际完成范围

1. **Phase 0：基线核验、决策收敛、ADR 与文档治理**
   - **可信引擎指纹核验**：针对 `docs/audit/ENGINE_V3_1_RECOVERY_MANIFEST.json` 完成实施前后双次 SHA-256 校验，10 项核心文件中 9 项完全一致（全部 8 个 `backend/app/services/pdf_compare/*.py` 核心模块 + `backend/app/services/execution_governance.py` 零字节改动；仅 `engine_version.py` 存在既有 15 字节 CRLF/元数据差异且保持 `DEFAULT_ENGINE_BASELINE = "engine-v3.1-recovery-rc1"`）。
   - **设计决策与 ADR**：收敛 DEC-01 至 DEC-07，新建 `docs/adr/ADR-0001-unified-diff-protocol-and-task-authority.md` 与 `docs/adr/ADR-0002-left-sidebar-and-five-zone-shell.md`。
   - **历史报告归档与文档权威收敛**：将根目录 16 份历史报告及过期的 `docs/architecture.md`（共 17 份）归档至 `docs/archive/2026-reports/` 并新增 `docs/archive/README.md`；正式修订 `PRODUCT.md`、`DESIGN.md`、`ARCHITECTURE.md`、`AGENTS.md`、`README.md`、`ROADMAP.md` 与 `docs/DEPLOY_OFFLINE_LINUX.md` 共 7 份核心权威文档；未创建 `CLAUDE.md`，保留 `.claude/launch.json`。
2. **Phase 1A：统一对比平台后端底座与无损 PDF 适配（零新增 Python 依赖）**
   - 新增 `backend/app/services/compare_platform/`（`protocol.py`、`formats.py`、`registry.py`、`task_model.py`、`service.py`）：落地 `unified-diff-protocol-v1.0`、Fail-Closed 契约校验、魔数/内容优先的格式识别与伪装拦截、引擎注册/路由机制与显式状态机。
   - 新增 `backend/app/services/compare_engines/pdf_engine.py`：以只读薄封装方式无损复用既有 `pdf_compare_store` 与 `_enrich_task_v31_response`，未修改 `backend/app/services/pdf_compare/*` 或 `execution_governance.py` 的任何字节。
   - 新增 `backend/app/models/compare.py`（`compare_tasks` 单一权威表，PDF 任务 `unified_result_json=NULL` 避免双写）与增量迁移 `backend/alembic/versions/20261214_0008_p1a_unified_compare_tasks.py`（`down_revision = "20261213_0007"`）。
   - 新增 `/api/v1/compare/*` 8 个统一端点（`backend/app/api/v1/compare.py`），并完整接入 `router.py`、`rbac_policy.py`（默认拒绝 RBAC + CSRF + Service Account 作用域）、`upload_guard.py`（90 MB 流式体积限制）、`schema_contract.py` 与 `main.py`；既有 `/api/v1/pdf-compare/*` 保持 100% 兼容。
   - 新增后端协议单元测试 `backend/tests/test_compare_platform_protocol.py` 与 API 集成测试 `backend/tests/test_compare_platform_api.py`。
3. **Phase 1B：前端左侧可折叠导航、五区 AppShell 与前端统一协议（零新增 npm 依赖）**
   - 新增 `src/types/unifiedCompare.ts`、`src/utils/viewerRegistry.ts`、`src/components/SidebarNav.tsx`、`src/components/AppShell.tsx`、`src/utils/unifiedCompare.test.ts`。
   - 改造 `src/App.tsx`、`src/workbenchRoutes.ts`、`src/components/ThreeWayUploadPanel.tsx`、`src/index.css` 与 `src/utils/u1DesignGovernance.test.ts`：落地左侧可折叠全局导航（`220px` / `60px` + 移动端抽屉）、五区 `AppShell`（含专注模式与底栏状态条）、`/compare/new` 与 `/compare/pdf` 路由、前端 `ViewerRegistry`（仅启用真实 PDF 视图器）以及 `/api/v1/compare/capabilities` 能力查询与诚实降级展示；完整保留既有双栏 PDF 对比、核验矩阵、忽略规则、可折叠可观测性面板、批次任务、核验记录、系统设置、审计日志与 Cut-Glass 设计规范。
4. **阶段实施与验收报告**：
   - 产出完整 20 章节交付报告 `docs/proposals/multi-format-platform/PHASE_0_1_IMPLEMENTATION_AND_ACCEPTANCE_REPORT.md`。

### 二、容器内实际验证结果

| 验证项 | 命令 / 方式 | 实际结果 |
|---|---|---|
| 后端 18 个新增/修改 Python 文件语法编译 | `python3 -m py_compile ...` | **PASS**（18/18 通过） |
| 统一协议与格式识别单元测试 | `python3 -m unittest backend/tests/test_compare_platform_protocol.py -v` | **PASS**（16/16 通过，0.503s） |
| 可信 PDF 引擎指纹校验（实施后） | SHA-256 核对 `ENGINE_V3_1_RECOVERY_MANIFEST.json` | **PASS**（9/10 完全一致，8 个 `pdf_compare/*.py` + `execution_governance.py` 0 字节改动） |
| 治理文件校验 | 核验无 `CLAUDE.md`、保留 `.claude/launch.json` | **PASS**（`GOVERNANCE_FILES_OK`） |
| 前端单测与设计治理守护 | `npm test` | **PASS**（67/67 通过，0 失败，2.33s） |
| 前端生产构建 | Vite build (`compile_applet`) | **PASS** |
| 前端 TypeScript 类型检查 | `tsc --noEmit` (`lint_applet`) | **PASS**（0 错误） |

### 三、容器环境未执行项（需在真实 Git 仓库与 Windows/Linux 目标 venv 补跑）

- 当前容器无 `.git` 目录：真实 Git 分支、`candidate/engine-v3.1-recovery-win` / `1bce595` 历史核验及本地 Git 提交需在真实 Git 宿主仓库执行。
- 当前容器 Python 3.11.2 仅含标准库（无 `pytest`/`fastapi`/`sqlalchemy`/`pymupdf`/`alembic`）：`backend/tests/test_compare_platform_api.py`、后端全量 `pytest`、Alembic `upgrade head` / `downgrade -1` 及真实 MySQL/Oracle/青云 S3/4 核 8 GiB 真实保单 PDF 30 秒性能验收需在完整 `backend/.venv` 或离线 Linux 目标环境执行。

---

## 2026-12-14 — 多格式内容对比与差异验证平台专项审计、架构/UIUX 设计与文档治理

### 本次实际完成范围（纯审计、设计与文档治理，零业务源码/引擎/数据库/依赖改动）

1. **全量事实审计**：
   - 核验当前工作区代码基线与 `engine-v3.1-recovery-rc1`（`coverage-contract-v3.1`、`diff-event-ir-v1.0`）一致；确认 `backend/app/services/pdf_compare/` 实际包含 33 个 Python 模块（28,541 LOC）、`doc_policies/` 7 个模块（2,833 LOC）、数据库 19 张 ORM 表与 7 个 Alembic 迁移、前端 29 个组件（17,728 LOC）+ `src/App.tsx`（2,109 LOC）+ `src/index.css`（3,552 LOC）、离线 Linux x86_64 清单含 99 个 wheel（408.7 MB）与独立 Python 3.11.18。
   - 核验当前容器内缺少 `.git` 目录，已将本地 Git 分支/提交实测与内网真实宿主机/数据库/Linux 原生测试明确登记为 `[待确认环境项]`。
2. **产出 20 章节专项设计总报告**：
   - 新增 `docs/proposals/multi-format-platform/CIVS_MULTI_FORMAT_PLATFORM_DESIGN_REPORT.md`，完整涵盖现有系统事实审计、技术债务、产品重定位、目标五段式多格式架构、六大专业引擎方案（PDF 保护封装 / 图片 / 纯文本 / Markdown / 代码 / 结构化数据）、统一四层协议与多态锚点、左侧可折叠导航与五区工作台 UI/UX 设计、核心页面 ASCII 低保真原型、开源选型对比、新旧模块映射、目录结构、安全/性能/资源治理、内网离线部署增量评估、文档治理、分阶段路线、测试回滚与决策清单。
3. **产出核心文档修订草案与 ADR 模板（待评审，不覆盖现行权威文档）**：
   - `docs/proposals/multi-format-platform/drafts/PRODUCT.draft.md`
   - `docs/proposals/multi-format-platform/drafts/DESIGN.draft.md`
   - `docs/proposals/multi-format-platform/drafts/ARCHITECTURE.draft.md`
   - `docs/proposals/multi-format-platform/drafts/AGENTS.draft.md`
   - `docs/proposals/multi-format-platform/drafts/README.draft.md`
   - `docs/proposals/multi-format-platform/drafts/DEPLOY_OFFLINE_LINUX.draft.md`
   - `docs/proposals/multi-format-platform/drafts/ADR_TEMPLATE.md`
4. **`CLAUDE.md` 存在性与引用全仓核验**：
   - 实测确认全仓已不存在 `CLAUDE.md`，且全仓零处引用 `CLAUDE.md`；`AGENTS.md` 当前已是唯一 AI Coding Agent 工程规范文件；`.claude/launch.json` 仅为 12 行本地开发启动器配置，无规则冲突。核验结论与后续兼容策略已写入专项报告第 15 节。
5. **现行文档纯事实性修复（不注入未评审目标架构）**：
   - 修复 `ARCHITECTURE.md` 与 `ROADMAP.md` 中失效的 Windows 本地绝对路径链接（`file:///d:/Print-Platform/...`）为可移植相对路径，并在 `ARCHITECTURE.md` 顶部补充截至 `engine-v3.1-recovery-rc1` 的精确规模事实提示；
   - 在过期副本 `docs/architecture.md` 顶部添加防误导弃用提示，明确以根目录 `ARCHITECTURE.md` 与实际源码为准，消除双权威文档混淆。

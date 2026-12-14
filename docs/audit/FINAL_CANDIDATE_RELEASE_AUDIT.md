# CIVS 最终事实审计与发布候选版本门禁报告（Phase 0 ～ Phase 3）

> **日期**：2026-12-14｜**主发布候选分支**：`main`（`39e4595`，领先 `origin/main` 27 个本地提交，未 Push）
> **独立引擎恢复候选分支**：`candidate/engine-v3.1-recovery-win`（`1bce595`，标识 `engine-v3.1-recovery-candidate-20261214`，未合入 `main`，待审批）
> **架构基准**：`docs/audit/CIVS_IMPROVEMENT_ROADMAP.md` (v2.1.1 / ADR-01～ADR-06)

---

## 一、五项独立门禁状态认定（严格按真实证据独立判定，绝不互相替代）

| 门禁指标 | 认定结果 | 事实依据 |
|---|---|---|
| **`SOFTWARE_IMPLEMENTATION_COMPLETE`** | **`YES`（离线工程实现完成）** | Phase 0（D1/S1/S2+M0-B/E0/O1/P0-Prep）、Phase 1（E1/R1/L1 及真实主路径贯通）、Phase 2（U1/C1/T1）、Phase 3（V1/V2/V3 实测工具链）已 100% 落地 |
| **`INTEGRATION_VERIFIED`** | **`YES`（干净主分支离线全量集成通过）** | 零未提交 WIP 的独立干净 worktree（`main` `39e4595`）上，**零 `resource` 测试桩**后端全量 `pytest` **`447 / 447 passed, 0 failed`**（4 个环境跳过），前端 **`63 / 63 passed`** + Vite 构建 PASS，93 个 `/api/v1/*` 端点 OpenAPI 快照与 5 主体 RBAC 100% 对齐，Outbox 去重 / Legal Hold 四重清理 / 429 队列背压 / 跨副本取消全部通过真实 HTTP 端到端验证 |
| **`ENGINE_BASELINE_VERIFIED`** | **`BLOCKED`（待基线替换审批）** | 原始权威 RC1 `session.py`/`extract.py` 不在本机；已在独立分支 `candidate/engine-v3.1-recovery-win` (`1bce595`) 构建 `engine-v3.1-recovery-candidate-20261214`（零 `resource` 桩原生 Windows 跑通 `test_v31_*` **`29 / 29 passed`**），绝不冒充原始 RC1，等待项目负责人审批是否替换基线 |
| **`ENVIRONMENT_ACCEPTANCE_VERIFIED`** | **`NO`（外部真实环境未验证）** | Gate B（公司内网真实 CIVS MySQL / Oracle / 外部 MySQL）、Docker Desktop Daemon 未启动（未跑 Linux `docker build`）、分离式 MySQL 8.0+ 10k/100k 20 并发压测与真实 30–50 对脱敏 Pilot 盲测尚未执行 |
| **`PRODUCTION_READY`** | **`NO`** | 必须待上述引擎基线审批、Gate B、Linux/Docker 实测、V1/V2/V3 目标机实测及 7 项安全/合规签批全部完成后方可放行 |

---

## 二、本轮最终收敛解决的真实业务调用链与缺陷

1. **R1 / L1 正式业务主路径全面贯通（`b600386`）**：
   - `alert_notify.py` `_dispatch_alert` 正式接入 `notification_outbox`（同事务入队 + 唯一 `idempotency_key` 逻辑去重 + RFC-5322 稳定 `Message-ID` + `deliver_outbox_item` 投递与不确定窗口追踪，彻底消除重复发信）。
   - `file_cleanup.py` 与 `POST /api/v1/system/file-cleanups` 正式接入 `lifecycle_governance` 四重清理准入（强制检查 Legal Hold、DB 引用、活跃任务状态并追加写入 `file_cleanup_audits`）。
   - `main.py` 定时跑批与定时清理正式接入 `acquire_scheduler_lock` 防止多副本重复调度，启动恢复接入 `recover_only_expired_tasks`（不误杀健康副本）与 `recover_interrupted_outbox_deliveries`。
   - `POST /api/v1/batch/jobs` 与 `POST /api/v1/pdf-compare/tasks` 正式接入有界队列 HTTP `429 queue_backpressure` 背压；`batch_cancel` 与 `cancel_compare_task` 同步写入跨副本 `cancel_requested_at`。
   - `deploy/docker-compose.yml` 精确将 `OCR_DET_MAX_SIDE_LEN: ${OCR_DET_MAX_SIDE_LEN:-2000}` 纳入正式可部署提交（零污染工作区其余既有 WIP）。
   - `scripts/doctor.py` 补齐 `alembic`、`cryptography`、`httpx`、`PIL` 核心依赖检测。
2. **U1 / T1 / V3 深度收敛（`8521956`, `0a089cd`, `39e4595`）**：
   - U1 深度守护测试扩展覆盖全仓 `src/` 零「严禁上线」退役文案、零越权 `rounded-xl/2xl/3xl`、零主面板非零圆角与零内联 `borderRadius > 4px`。
   - T1 锁定 93 端点跨端 OpenAPI 契约快照 `backend/tests/snapshots/openapi_v1_contract.json`。
   - V3 `scripts/target_v3_perf_acceptance.py` 新增 `run_live_api_perf_rounds()` 支持对真实 API 直接发起 ≥ 3 轮同哈希 PDF 端到端计时。
   - 按 ADR-01 / ADR-02 / ADR-03 最小化对齐 4 处历史测试契约（废除 `ADMIN_ACCESS_TOKEN` 绕过、SSRF 阻断 `127.0.0.1`、高风险数值/日期差异不可被忽略规则豁免），实现干净 `main` 全仓零失败。

---

## 三、Engine v3.1 独立恢复候选基线替换审批材料（分支 `candidate/engine-v3.1-recovery-win`）

- **候选版本标识**：`engine-v3.1-recovery-candidate-20261214`（Commit `1bce595`，**绝不冒充原始 `engine-v3.1-accuracy-rc1`**；`main` 冻结资产与 `M0_BASELINE_INTEGRITY_MANIFEST.json` 零改动）
- **最小化修复内容**：
  1. `backend/app/services/pdf_compare/session.py`（`14,129 B`, SHA-256 `02535de5fe51fca8739e97af830087590f5eb6981f183f5b7845be539964f52e`）：补齐 `DocumentSession.telemetry_snapshot()`。
  2. `backend/app/services/pdf_compare/extract.py`（`68,483 B`, SHA-256 `0a818c520c5c84c6aa001d8d6b103604325c14042b7d3cb369f9b881948e33de`）：补齐 PyMuPDF `page.get_texttrace()` 文本 Z-order `textZOrderSpans` 采集，恢复 `vector_occlusion` 白框后绘遮挡检出。
  3. `backend/app/services/execution_governance.py`（`105,133 B`, SHA-256 `2139045aaa5223eeb39a3dd820956441e092b8b763f642f88c99ef5c7b8641fc`）：条件导入 `resource` 实现 Windows 原生零桩运行，完整保留 Linux 原生 `/proc`、`SIGKILL` 与 `resource.getrusage` 治理语义。
  4. `backend/app/services/engine_version.py`（`5,033 B`, SHA-256 `2bd554fac853c3b9c86eca9c098f9d884aba42c746407a88d65ae6a8a2478cf3`）：独立标注候选版本标识。
- **零测试桩原生 Windows 实测结果**：全套 `test_v31_phase0～phase4` + `test_v31_convergence_fusion_and_adversarial.py` **`29 / 29 passed`（3.42s）**，100% 证据保留、100% 高风险独立保留、0 误报、0 风险降级。

---

## 四、外部阻塞与最终放行所需人工材料

1. **项目负责人**：二选一决策 —— 提供原始权威 RC1 `session.py`/`extract.py`，或审批以 `candidate/engine-v3.1-recovery-win` (`1bce595`) 替换正式基线并重新封版 Manifest。
2. **内网 DBA（Gate B）**：执行 `docs/audit/m0_intranet_readonly_checks.sql`，回填 `GATE_B_EVIDENCE_AND_APPROVAL_PACKAGE.md`，审批执行 `alembic upgrade 20261116_0002:head --sql`（单一 head `20261213_0007`）。
3. **运维 / Linux 目标机**：在 Linux 或启动 Docker Desktop 后执行前后端 `docker build`、原生 Linux `pytest backend/tests -rs --tb=line -q`、`scripts/intranet_v2_drill.py`、`scripts/target_v3_perf_acceptance.py` 及独立 MySQL 8.0+ `backend/scripts/r1_mysql_benchmark.py`。
4. **业务 / 安全 / 法务**：签批 `GATE_B_EVIDENCE_AND_APPROVAL_PACKAGE.md` 第三节全部 7 项生产参数与 30–50 对脱敏 Pilot 样本授权，完成后执行 `scripts/pilot_v1_evaluator.py --real-authorized`。

# CIVS Phase 1 / Track L1 验收报告（结构化日志 / Notification Outbox / AI 观测持久化 / Legal Hold）

> **日期**：2026-12-13｜**Commit**：`ad0ac9a`, `1858a08`
> **工程实施状态**：**`PASS`（离线隔离全量实现）**｜**正式关闭状态**：**`PASS WITH LIMITATIONS`（生产保留期限与 Legal Hold 审批角色待合规签批，且 `20261213_0007` 实库迁移待 Gate B 放行）**

## 1. 核心实现交付
- **统一单链迁移与模型 (`ad0ac9a`)**：[20261213_0007_l1_outbox_ai_obs_and_legal_hold.py](file:///d:/Print-Platform/backend/alembic/versions/20261213_0007_l1_outbox_ai_obs_and_legal_hold.py)（基于 `20261213_0006`，保持全局单一 head `20261213_0007`），新增 `notification_outbox`、`ai_invocation_logs`、`legal_holds`、`file_cleanup_audits` 四表。
- **全链路请求追踪与脱敏轮转日志 (`1858a08`)**：[request_logging.py](file:///d:/Print-Platform/backend/app/services/request_logging.py) 提供 `RequestIdMiddleware`（已挂载至 `main.py`）、`JsonStructuredFormatter`（自动屏蔽密码/Token/DSN/18 位身份证号）与 `RotatingFileHandler` 追加轮转。
- **事务性 Notification Outbox (`1858a08`)**：[notification_outbox.py](file:///d:/Print-Platform/backend/app/services/notification_outbox.py) 实现业务同事务入队、唯一 `idempotency_key` 逻辑去重、稳定 RFC-5322 `Message-ID`、租约领取、异步 SMTP 投递、指数退避、死信与人工审计重投、以及发送期超时/重启恢复显式标记 `delivery_uncertain_risk=True`（严格区分逻辑去重与外部 SMTP 至少一次语义，绝不阻塞主核验业务）。
- **AI 观测持久化与四重清理准入 (`1858a08`)**：[ai_observability_store.py](file:///d:/Print-Platform/backend/app/services/ai_observability_store.py) 持久化 AI 调用摘要/Token/耗时与查询筛选；[lifecycle_governance.py](file:///d:/Print-Platform/backend/app/services/lifecycle_governance.py) 实现默认 `False` 的 Legal Hold 授权启停与**四重清理准入**（显式保留期满且未配置拒绝删除、无 DB 引用、无 Legal Hold、无运行/归档占用）+ `dry-run` + 追加式清理审计。

## 2. 自动化验证结果
- `test_track_l1_logging_outbox_and_lifecycle.py`：**`3 / 3 passed`**（覆盖 `X-Request-ID` 透传/生成、日志脱敏与轮转、Outbox 去重/超时标记 `delivery_uncertain_risk`/死信/重投/重启恢复、AI 观测持久化、未配置保留期拒绝删除、`dry-run` 与四重清理守卫）。
- **剩余外部依赖**：生产保留天数与 Legal Hold 解锁角色待合规签批（见 `GATE_B_EVIDENCE_AND_APPROVAL_PACKAGE.md` 审批项 #6）。

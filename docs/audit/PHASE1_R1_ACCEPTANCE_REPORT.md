# CIVS Phase 1 / Track R1 验收报告（分布式租约 / Fencing / 队列背压与归档并发）

> **日期**：2026-12-13｜**Commit**：`ad0ac9a`, `b7c7e90`
> **工程实施状态**：**`PASS`（离线隔离全量实现）**｜**正式关闭状态**：**`PASS WITH LIMITATIONS`（分离式 MySQL 8.0+ 双实例 10k/100k 真实压测因 Docker Daemon 未启动且 Gate B 未放行，标记 `NOT VERIFIED`；严禁以 SQLite 替代 MySQL 生产并发验收）**

## 1. 核心实现交付
- **统一单链迁移与模型 (`ad0ac9a`)**：[20261213_0006_r1_lease_fencing_and_indexes.py](file:///d:/Print-Platform/backend/alembic/versions/20261213_0006_r1_lease_fencing_and_indexes.py)（基于 `20261213_0005`），为 `pdf_compare_tasks` 与 `batch_jobs` 追加 `worker_instance_id`、`lease_expires_at`、`heartbeat_at`、`fencing_token`、`cancel_requested_at`、`active_artifact_ref`，新增 `distributed_locks` 表与 `verification_records (document_type, document_key, round_no)` 联合索引。
- **MySQL Lease / Fencing 引擎 (`b7c7e90`)**：[task_lease.py](file:///d:/Print-Platform/backend/app/services/task_lease.py) 实现 `db_utc_now()`（MySQL `UTC_TIMESTAMP(6)`）、原子领取 `claim_task_lease`、严格续租 `renew_task_lease`（过期/取消禁续租）、过期接管 `reclaim_expired_lease`（单调递增 `fencing_token`）、五元组写入守卫 `guarded_finalize_task`、跨副本取消 `request_cross_replica_cancel` & `acknowledge_worker_cancel`、按尝试隔离产物路径 `stage_attempt_artifact_path` & `commit_staged_artifact`、仅回收过期租约防误杀健康副本 `recover_only_expired_tasks` 及多副本调度锁 `acquire_scheduler_lock`。
- **背压、连接池预算与归档 O(1) 并发 (`b7c7e90`)**：[queue_backpressure.py](file:///d:/Print-Platform/backend/app/services/queue_backpressure.py)（`BoundedTaskQueueGuard` HTTP 429 + `compute_replica_pool_budget`）、[deps.py](file:///d:/Print-Platform/backend/app/api/deps.py)（统一复用 `app.state.session_factory`）、[records.py](file:///d:/Print-Platform/backend/app/services/records.py)（彻底消除 `create_record` 全表拉取 ID，`with_for_update()` + 唯一冲突重试保护 `round_no`）。
- **独立 MySQL 8.0+ 压测工具 (`b7c7e90`)**：[r1_mysql_benchmark.py](file:///d:/Print-Platform/backend/scripts/r1_mysql_benchmark.py)（强制隔离库名白名单校验，支持 10k/100k 合成数据与 20 并发双实例争抢测试）。

## 2. 自动化验证结果
- `test_track_r1_lease_fencing_and_concurrency.py` + `test_records.py`：**`4 / 4 passed`**（覆盖 ADR-05 全部 7 类竞争与故障注入场景）。
- Alembic `20261116_0002:head --sql`：**`rc = 0`**，单一 head `20261213_0007`。
- **生产同型 MySQL 8.0+ 10k/100k 压测与双实例验收**：**`NOT VERIFIED`**（待启动独立隔离 MySQL 8.0+ 容器或内网测试库执行 `r1_mysql_benchmark.py`）。

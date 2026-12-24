-- ============================================================================
-- IntelliDiff（瑞智核芯 • 智核比对）MySQL 8.0+ 增量升级脚本（v3 / Alembic 0004 -> 0009）
-- 目标库：ppf（已运行过 mysql-schema.sql 或 mysql-migration-v2.sql 的存量库）
-- ============================================================================
-- 变更范围（幂等 Expand-Only，零 DROP / 零 TRUNCATE / 零数据丢失）：
--   1. verification_records:
--      - 补齐 v31_contract_json (JSON NULL)（Alembic 20261213_0004）
--      - 补齐 ix_verification_records_doc_round (document_type, document_key, round_no)（0006）
--      - 补齐 ix_verification_records_created_at (created_at) 与
--        ix_verification_records_deleted_created (deleted_at, created_at)（20261217_0009），
--        根治 MySQL 8.0 验收台账按 created_at 倒序排序触发 errno 1038 (Out of sort memory)
--   2. batch_jobs / pdf_compare_tasks:
--      - 补齐分布式租约/围栏列（worker_instance_id, lease_expires_at, heartbeat_at,
--        fencing_token, cancel_requested_at, active_artifact_ref）及索引（Alembic 20261213_0006）
--   3. 补齐增量运行表（CREATE TABLE IF NOT EXISTS，不动存量表）：
--      - service_accounts（20261213_0005）
--      - distributed_locks（20261213_0006）
--      - notification_outbox, ai_invocation_logs, legal_holds, file_cleanup_audits（20261213_0007）
--      - compare_tasks（20261214_0008）
--   4. 若库中存在 alembic_version 表，将版本号同步为 20261217_0009。
--
-- 正式升级顺序（严禁跳过备份）：
--   1) 备份：
--      mysqldump --single-transaction --routines --triggers -u <user> -p ppf > backup_ppf_before_v3_$(date +%Y%m%d_%H%M%S).sql
--   2) 若存量库尚未跑过 v2，先执行 docs/mysql-migration-v2.sql（全幂等）；
--   3) 执行本脚本：
--      mysql -h <host> -P 3306 -u <user> -p ppf < docs/mysql-migration-v3.sql
--      （DBeaver：选中 ppf 后「执行 SQL 脚本」Alt+X，连接参数开启 allowMultiQueries=true）
--   4) 升级应用代码并重启服务，运行：
--      backend/.venv/bin/python scripts/doctor.py diagnose --check mysql
--      ./deploy/offline-verify.sh http://127.0.0.1:8011
--
-- 回滚方式：
--   - 仅回滚本脚本新增的空表/索引：执行 docs/mysql-migration-v3-rollback.sql
--   - 完整数据回滚：mysql -h <host> -P 3306 -u <user> -p ppf < backup_ppf_before_v3_<ts>.sql
-- ============================================================================

USE ppf;

SET NAMES utf8mb4;
SET @OLD_SQL_SAFE_UPDATES := @@SQL_SAFE_UPDATES;
SET SQL_SAFE_UPDATES = 0;

-- 0. 前置版本与目标库检查
SET @pp_version := VERSION();
SET @pp_major := CAST(SUBSTRING_INDEX(@pp_version, '.', 1) AS UNSIGNED);
SET @pp_db := DATABASE();

SET @pp_preflight_sql := IF(
  @pp_db IS NULL OR @pp_db <> 'ppf',
  'SIGNAL SQLSTATE ''45000'' SET MESSAGE_TEXT = ''Target database must be ppf. Run USE ppf; first.''',
  'SELECT 1'
);
PREPARE pp_preflight_stmt FROM @pp_preflight_sql;
EXECUTE pp_preflight_stmt;
DEALLOCATE PREPARE pp_preflight_stmt;

SET @pp_preflight_sql := IF(
  @pp_major < 8,
  'SIGNAL SQLSTATE ''45000'' SET MESSAGE_TEXT = ''MySQL 8.0+ required for mysql-migration-v3.''',
  'SELECT 1'
);
PREPARE pp_preflight_stmt FROM @pp_preflight_sql;
EXECUTE pp_preflight_stmt;
DEALLOCATE PREPARE pp_preflight_stmt;

DROP PROCEDURE IF EXISTS pp_v3_add_column_if_missing;
DROP PROCEDURE IF EXISTS pp_v3_add_index_if_missing;

DELIMITER $$

CREATE PROCEDURE pp_v3_add_column_if_missing(
  IN p_table VARCHAR(64),
  IN p_column VARCHAR(64),
  IN p_ddl TEXT
)
BEGIN
  DECLARE v_table_exists INT DEFAULT 0;
  DECLARE v_col_exists INT DEFAULT 0;

  SELECT COUNT(*) INTO v_table_exists
  FROM information_schema.TABLES
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = p_table;

  IF v_table_exists > 0 THEN
    SELECT COUNT(*) INTO v_col_exists
    FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = p_table
      AND COLUMN_NAME = p_column;

    IF v_col_exists = 0 THEN
      SET @ddl = CONCAT('ALTER TABLE `', p_table, '` ADD COLUMN `', p_column, '` ', p_ddl);
      PREPARE stmt FROM @ddl;
      EXECUTE stmt;
      DEALLOCATE PREPARE stmt;
    END IF;
  END IF;
END$$

CREATE PROCEDURE pp_v3_add_index_if_missing(
  IN p_table VARCHAR(64),
  IN p_index VARCHAR(64),
  IN p_cols VARCHAR(255)
)
BEGIN
  DECLARE v_table_exists INT DEFAULT 0;
  DECLARE v_idx_exists INT DEFAULT 0;

  SELECT COUNT(*) INTO v_table_exists
  FROM information_schema.TABLES
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = p_table;

  IF v_table_exists > 0 THEN
    SELECT COUNT(*) INTO v_idx_exists
    FROM information_schema.STATISTICS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = p_table
      AND INDEX_NAME = p_index;

    IF v_idx_exists = 0 THEN
      SET @ddl = CONCAT('CREATE INDEX `', p_index, '` ON `', p_table, '` (', p_cols, ')');
      PREPARE stmt FROM @ddl;
      EXECUTE stmt;
      DEALLOCATE PREPARE stmt;
    END IF;
  END IF;
END$$

DELIMITER ;

-- 1. Alembic 20261213_0004: verification_records.v31_contract_json
CALL pp_v3_add_column_if_missing('verification_records', 'v31_contract_json', 'JSON NULL COMMENT ''Engine v3.1 三层归档契约与覆盖度账本（ADR-04）''');

-- 2. Alembic 20261213_0005: service_accounts
CREATE TABLE IF NOT EXISTS service_accounts (
  id           VARCHAR(32)   NOT NULL,
  name         VARCHAR(80)   NOT NULL,
  token_hash   VARCHAR(128)  NOT NULL,
  scopes       JSON          NOT NULL,
  enabled      TINYINT(1)    NOT NULL DEFAULT 1,
  expires_at   DATETIME(6)   NULL,
  created_by   VARCHAR(200)  NOT NULL DEFAULT 'admin',
  created_at   DATETIME(6)   NOT NULL,
  revoked_at   DATETIME(6)   NULL,
  PRIMARY KEY (id),
  UNIQUE KEY ux_service_accounts_name (name),
  UNIQUE KEY ux_service_accounts_token_hash (token_hash)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='独立服务账号与作用域授权';

-- 3. Alembic 20261213_0006: lease/fencing 列、distributed_locks、轮次索引
CALL pp_v3_add_column_if_missing('pdf_compare_tasks', 'worker_instance_id', 'VARCHAR(128) NULL');
CALL pp_v3_add_column_if_missing('pdf_compare_tasks', 'lease_expires_at', 'DATETIME(6) NULL');
CALL pp_v3_add_column_if_missing('pdf_compare_tasks', 'heartbeat_at', 'DATETIME(6) NULL');
CALL pp_v3_add_column_if_missing('pdf_compare_tasks', 'fencing_token', 'INT NOT NULL DEFAULT 0');
CALL pp_v3_add_column_if_missing('pdf_compare_tasks', 'cancel_requested_at', 'DATETIME(6) NULL');
CALL pp_v3_add_column_if_missing('pdf_compare_tasks', 'active_artifact_ref', 'VARCHAR(512) NULL');
CALL pp_v3_add_index_if_missing('pdf_compare_tasks', 'ix_pdf_compare_tasks_worker_instance_id', 'worker_instance_id');
CALL pp_v3_add_index_if_missing('pdf_compare_tasks', 'ix_pdf_compare_tasks_lease_expires_at', 'lease_expires_at');

CALL pp_v3_add_column_if_missing('batch_jobs', 'worker_instance_id', 'VARCHAR(128) NULL');
CALL pp_v3_add_column_if_missing('batch_jobs', 'lease_expires_at', 'DATETIME(6) NULL');
CALL pp_v3_add_column_if_missing('batch_jobs', 'heartbeat_at', 'DATETIME(6) NULL');
CALL pp_v3_add_column_if_missing('batch_jobs', 'fencing_token', 'INT NOT NULL DEFAULT 0');
CALL pp_v3_add_column_if_missing('batch_jobs', 'cancel_requested_at', 'DATETIME(6) NULL');
CALL pp_v3_add_index_if_missing('batch_jobs', 'ix_batch_jobs_worker_instance_id', 'worker_instance_id');
CALL pp_v3_add_index_if_missing('batch_jobs', 'ix_batch_jobs_lease_expires_at', 'lease_expires_at');

CREATE TABLE IF NOT EXISTS distributed_locks (
  lock_name          VARCHAR(128)  NOT NULL,
  owner_instance_id  VARCHAR(128)  NOT NULL,
  fencing_token      INT           NOT NULL DEFAULT 1,
  lease_expires_at   DATETIME(6)   NOT NULL,
  updated_at         DATETIME(6)   NOT NULL,
  PRIMARY KEY (lock_name),
  KEY ix_distributed_locks_lease_expires_at (lease_expires_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='多副本调度分布式锁';

CALL pp_v3_add_index_if_missing('verification_records', 'ix_verification_records_doc_round', 'document_type, document_key, round_no');

-- 4. Alembic 20261213_0007: notification_outbox, ai_invocation_logs, legal_holds, file_cleanup_audits
CREATE TABLE IF NOT EXISTS notification_outbox (
  id                        VARCHAR(40)   NOT NULL,
  idempotency_key           VARCHAR(160)  NOT NULL,
  event_type                VARCHAR(64)   NOT NULL,
  target_type               VARCHAR(64)   NOT NULL DEFAULT '',
  target_id                 VARCHAR(128)  NOT NULL DEFAULT '',
  message_id                VARCHAR(200)  NOT NULL,
  payload_json              JSON          NOT NULL,
  status                    VARCHAR(32)   NOT NULL DEFAULT 'PENDING',
  attempt_count             INT           NOT NULL DEFAULT 0,
  max_attempts              INT           NOT NULL DEFAULT 5,
  next_retry_at             DATETIME(6)   NULL,
  lease_owner               VARCHAR(128)  NULL,
  lease_expires_at          DATETIME(6)   NULL,
  delivery_uncertain_risk   TINYINT(1)    NOT NULL DEFAULT 0,
  last_error                TEXT          NOT NULL,
  created_by                VARCHAR(200)  NOT NULL DEFAULT 'system',
  created_at                DATETIME(6)   NOT NULL,
  sent_at                   DATETIME(6)   NULL,
  updated_at                DATETIME(6)   NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY ux_notification_outbox_idempotency_key (idempotency_key),
  KEY ix_notification_outbox_event_type (event_type),
  KEY ix_notification_outbox_status_retry (status, next_retry_at),
  KEY ix_notification_outbox_target_id (target_id),
  KEY ix_notification_outbox_created_at (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='异步通知发件箱';

CREATE TABLE IF NOT EXISTS ai_invocation_logs (
  id                 VARCHAR(40)   NOT NULL,
  trace_id           VARCHAR(64)   NOT NULL,
  task_id            VARCHAR(64)   NULL,
  stage              VARCHAR(64)   NOT NULL,
  model              VARCHAR(128)  NOT NULL DEFAULT '',
  status             VARCHAR(32)   NOT NULL,
  elapsed_ms         INT           NOT NULL DEFAULT 0,
  prompt_tokens      INT           NULL,
  completion_tokens  INT           NULL,
  total_tokens       INT           NULL,
  summary_json       JSON          NOT NULL,
  operator           VARCHAR(200)  NOT NULL DEFAULT 'system',
  created_at         DATETIME(6)   NOT NULL,
  PRIMARY KEY (id),
  KEY ix_ai_invocation_logs_trace_id (trace_id),
  KEY ix_ai_invocation_logs_task_id (task_id),
  KEY ix_ai_invocation_logs_stage (stage),
  KEY ix_ai_invocation_logs_status (status),
  KEY ix_ai_invocation_logs_created_at (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='AI 基座调用可观测性台账';

CREATE TABLE IF NOT EXISTS legal_holds (
  id           VARCHAR(40)   NOT NULL,
  target_type  VARCHAR(64)   NOT NULL,
  target_id    VARCHAR(128)  NOT NULL,
  active       TINYINT(1)    NOT NULL DEFAULT 1,
  reason       TEXT          NOT NULL,
  created_by   VARCHAR(200)  NOT NULL,
  released_by  VARCHAR(200)  NULL,
  created_at   DATETIME(6)   NOT NULL,
  released_at  DATETIME(6)   NULL,
  PRIMARY KEY (id),
  KEY ix_legal_holds_target_active (target_type, target_id, active),
  KEY ix_legal_holds_created_at (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='文件与台账法律保全锁';

CREATE TABLE IF NOT EXISTS file_cleanup_audits (
  id                      VARCHAR(40)   NOT NULL,
  dry_run                 TINYINT(1)    NOT NULL DEFAULT 1,
  operator                VARCHAR(200)  NOT NULL,
  category                VARCHAR(64)   NOT NULL DEFAULT 'all',
  retention_days          INT           NULL,
  candidate_count         INT           NOT NULL DEFAULT 0,
  deleted_count           INT           NOT NULL DEFAULT 0,
  blocked_by_hold_count   INT           NOT NULL DEFAULT 0,
  blocked_by_ref_count    INT           NOT NULL DEFAULT 0,
  blocked_by_active_count INT           NOT NULL DEFAULT 0,
  detail_json             JSON          NOT NULL,
  created_at              DATETIME(6)   NOT NULL,
  PRIMARY KEY (id),
  KEY ix_file_cleanup_audits_created_at (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='本地文件清理审计记录';

-- 5. Alembic 20261214_0008: compare_tasks
CREATE TABLE IF NOT EXISTS compare_tasks (
  id                  VARCHAR(40)   NOT NULL,
  source_table        VARCHAR(40)   NOT NULL DEFAULT 'compare_tasks',
  source_task_id      VARCHAR(64)   NOT NULL DEFAULT '',
  format_family       VARCHAR(32)   NOT NULL,
  engine_id           VARCHAR(64)   NOT NULL,
  engine_version      VARCHAR(64)   NOT NULL DEFAULT '',
  compare_mode        VARCHAR(32)   NOT NULL DEFAULT 'standard',
  status              VARCHAR(32)   NOT NULL DEFAULT 'queued',
  verdict             VARCHAR(32)   NOT NULL DEFAULT 'INCOMPLETE',
  baseline_file_name  VARCHAR(300)  NOT NULL DEFAULT '',
  target_file_name    VARCHAR(300)  NOT NULL DEFAULT '',
  baseline_size       INT           NOT NULL DEFAULT 0,
  target_size         INT           NOT NULL DEFAULT 0,
  baseline_sha256     VARCHAR(64)   NOT NULL DEFAULT '',
  target_sha256       VARCHAR(64)   NOT NULL DEFAULT '',
  created_by          VARCHAR(200)  NOT NULL DEFAULT 'system',
  options_json        JSON          NOT NULL,
  unified_result_json JSON          NULL,
  reviews_json        JSON          NOT NULL,
  error_message       TEXT          NOT NULL,
  created_at          DATETIME(6)   NOT NULL,
  updated_at          DATETIME(6)   NOT NULL,
  finished_at         DATETIME(6)   NULL,
  PRIMARY KEY (id),
  KEY ix_compare_tasks_format_family (format_family),
  KEY ix_compare_tasks_status (status),
  KEY ix_compare_tasks_source_ref (source_table, source_task_id),
  KEY ix_compare_tasks_format_status (format_family, status),
  KEY ix_compare_tasks_created_by_at (created_by, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='统一多格式内容对比任务主表（Phase 1A / ADR-0001）';

-- 6. Alembic 20261217_0009: 验收台账排序索引（根治 MySQL 8.0 errno 1038 Out of sort memory）
CALL pp_v3_add_index_if_missing('verification_records', 'ix_verification_records_created_at', 'created_at');
CALL pp_v3_add_index_if_missing('verification_records', 'ix_verification_records_deleted_created', 'deleted_at, created_at');

-- 6b. 2026-12-21 定时调度多时刻支持：扩展 workbench_settings.schedule_time 至 VARCHAR(64) 并更新默认间隔 1440
SET @ws_st_len := (
  SELECT CHARACTER_MAXIMUM_LENGTH
  FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE()
    AND TABLE_NAME = 'workbench_settings'
    AND COLUMN_NAME = 'schedule_time'
  LIMIT 1
);
SET @ws_st_sql := IF(
  @ws_st_len IS NOT NULL AND @ws_st_len < 64,
  'ALTER TABLE workbench_settings MODIFY COLUMN schedule_time VARCHAR(64) NOT NULL DEFAULT ''11:30,16:30'' COMMENT ''每日定时执行时间（支持多时刻 HH:MM,HH:MM）''',
  'SELECT 1'
);
PREPARE stmt_ws_st FROM @ws_st_sql;
EXECUTE stmt_ws_st;
DEALLOCATE PREPARE stmt_ws_st;

SET @ws_si_exists := (
  SELECT COUNT(*)
  FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE()
    AND TABLE_NAME = 'workbench_settings'
    AND COLUMN_NAME = 'schedule_interval_minutes'
);
SET @ws_si_sql := IF(
  @ws_si_exists > 0,
  'ALTER TABLE workbench_settings MODIFY COLUMN schedule_interval_minutes INT NOT NULL DEFAULT 1440 COMMENT ''执行间隔（分钟，1-1440；1440 表示按 schedule_time 每日触发）''',
  'SELECT 1'
);
PREPARE stmt_ws_si FROM @ws_si_sql;
EXECUTE stmt_ws_si;
DEALLOCATE PREPARE stmt_ws_si;

-- 将仍处于旧版默认（每天 08:00 起每小时一次）的配置行平滑升级为每日 11:30、16:30 两次
UPDATE workbench_settings
SET schedule_time = '11:30,16:30',
    schedule_interval_minutes = 1440,
    updated_at = UTC_TIMESTAMP()
WHERE id = 'default'
  AND schedule_time = '08:00'
  AND schedule_interval_minutes = 60;

-- 6c. 2026-12-23 数据库审查：补齐高频排序/清理/过滤索引（幂等，无破坏性操作）
CALL pp_v3_add_index_if_missing('sessions', 'ix_sessions_expires_at', 'expires_at');
CALL pp_v3_add_index_if_missing('pdf_compare_tasks', 'ix_pdf_compare_tasks_created_at', 'created_at');
CALL pp_v3_add_index_if_missing('qingcloud_pdf_downloads', 'ix_qingcloud_pdf_downloads_created_at', 'created_at');
CALL pp_v3_add_index_if_missing('notification_outbox', 'ix_notification_outbox_event_type', 'event_type');
CALL pp_v3_add_index_if_missing('notification_outbox', 'ix_notification_outbox_created_at', 'created_at');
CALL pp_v3_add_index_if_missing('ai_invocation_logs', 'ix_ai_invocation_logs_stage', 'stage');
CALL pp_v3_add_index_if_missing('ai_invocation_logs', 'ix_ai_invocation_logs_status', 'status');
CALL pp_v3_add_index_if_missing('legal_holds', 'ix_legal_holds_created_at', 'created_at');

-- 6d. 2026-12-24 首页聚合查询索引（幂等，消除 batch_jobs/compare_tasks 最新列表排序 filesort）
CALL pp_v3_add_index_if_missing('batch_jobs', 'ix_batch_jobs_updated_at', 'updated_at');
CALL pp_v3_add_index_if_missing('compare_tasks', 'ix_compare_tasks_source_created', 'source_table, created_at');

-- 7. 同步 alembic_version（仅在表为空或处于 20261217_0009 之前时更新，避免覆盖 20261222_0010 / 20261222_0011）
CREATE TABLE IF NOT EXISTS alembic_version (
  version_num VARCHAR(32) NOT NULL,
  PRIMARY KEY (version_num)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO alembic_version (version_num)
SELECT '20261217_0009'
WHERE NOT EXISTS (SELECT 1 FROM alembic_version);

UPDATE alembic_version
SET version_num = '20261217_0009'
WHERE version_num NOT IN ('20261217_0009', '20261222_0010', '20261222_0011');

-- 8. 清理辅助存储过程并恢复 SQL_SAFE_UPDATES
DROP PROCEDURE IF EXISTS pp_v3_add_column_if_missing;
DROP PROCEDURE IF EXISTS pp_v3_add_index_if_missing;
SET SQL_SAFE_UPDATES = @OLD_SQL_SAFE_UPDATES;

SELECT
  DATABASE() AS upgraded_database,
  '20261217_0009' AS alembic_revision,
  'OK' AS migration_v3_status;

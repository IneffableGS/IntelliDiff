-- ============================================================================
-- IntelliDiff（瑞智核芯 • 智核比对）MySQL 8.0+ v3 安全回滚脚本
-- 目标库：ppf
-- ============================================================================
-- 说明：
--   - 仅移除 v3 新增的索引（Alembic 20261217_0009），绝不 DROP 包含业务历史数据的表或列。
--   - 如需将结构完全回退到升级前状态，请优先使用升级前的 mysqldump 备份文件恢复。
-- ============================================================================

USE ppf;

SET NAMES utf8mb4;

DROP PROCEDURE IF EXISTS pp_v3_drop_index_if_exists;

DELIMITER $$

CREATE PROCEDURE pp_v3_drop_index_if_exists(
  IN p_table VARCHAR(64),
  IN p_index VARCHAR(64)
)
BEGIN
  DECLARE v_idx_exists INT DEFAULT 0;

  SELECT COUNT(*) INTO v_idx_exists
  FROM information_schema.STATISTICS
  WHERE TABLE_SCHEMA = DATABASE()
    AND TABLE_NAME = p_table
    AND INDEX_NAME = p_index;

  IF v_idx_exists > 0 THEN
    SET @ddl = CONCAT('DROP INDEX `', p_index, '` ON `', p_table, '`');
    PREPARE stmt FROM @ddl;
    EXECUTE stmt;
    DEALLOCATE PREPARE stmt;
  END IF;
END$$

DELIMITER ;

CALL pp_v3_drop_index_if_exists('verification_records', 'ix_verification_records_deleted_created');
CALL pp_v3_drop_index_if_exists('verification_records', 'ix_verification_records_created_at');

DROP PROCEDURE IF EXISTS pp_v3_drop_index_if_exists;

-- 回退 alembic_version 标记至 20261214_0008（若表存在）
SET @has_alembic := (
  SELECT COUNT(*) FROM information_schema.TABLES
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'alembic_version'
);
SET @sql_rb := IF(
  @has_alembic > 0,
  'UPDATE alembic_version SET version_num = ''20261214_0008'' WHERE version_num = ''20261217_0009''',
  'SELECT 1'
);
PREPARE stmt_rb FROM @sql_rb;
EXECUTE stmt_rb;
DEALLOCATE PREPARE stmt_rb;

SELECT DATABASE() AS rolled_back_database, '20261214_0008' AS alembic_revision, 'OK' AS rollback_status;

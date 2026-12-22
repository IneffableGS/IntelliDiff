-- ============================================================================
-- IntelliDiff MySQL 8.0 Incremental Migration v2.1
-- Purpose:
--   1. Add users.org_name (总公司 / xx分公司) and users.is_active
--   2. Add index ix_users_org_name
--   3. Align 4-role RBAC (admin / reviewer / auditor / viewer)
--   4. Ensure account 'linbowen' is admin in '总公司'
-- Safe to run multiple times (idempotent).
-- ============================================================================

SET @db := DATABASE();

-- 1. Add users.org_name if missing
SET @has_org_name := (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = @db AND TABLE_NAME = 'users' AND COLUMN_NAME = 'org_name'
);
SET @sql := IF(
  @has_org_name = 0,
  "ALTER TABLE users ADD COLUMN org_name VARCHAR(120) NOT NULL DEFAULT '总公司' COMMENT '所属单位（总公司/分公司）'",
  'SELECT 1'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- 2. Add users.is_active if missing
SET @has_is_active := (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = @db AND TABLE_NAME = 'users' AND COLUMN_NAME = 'is_active'
);
SET @sql := IF(
  @has_is_active = 0,
  "ALTER TABLE users ADD COLUMN is_active TINYINT(1) NOT NULL DEFAULT 1 COMMENT '账号启用状态'",
  'SELECT 1'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- 3. Add index ix_users_org_name if missing
SET @has_idx := (
  SELECT COUNT(*) FROM information_schema.STATISTICS
  WHERE TABLE_SCHEMA = @db AND TABLE_NAME = 'users' AND INDEX_NAME = 'ix_users_org_name'
);
SET @sql := IF(
  @has_idx = 0,
  'CREATE INDEX ix_users_org_name ON users (org_name)',
  'SELECT 1'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- 4. Standardize users table & column comments to '账号'
ALTER TABLE users
  MODIFY COLUMN username VARCHAR(80) NOT NULL COMMENT '登录账号',
  MODIFY COLUMN password_hash VARCHAR(200) NOT NULL COMMENT '密码哈希',
  MODIFY COLUMN role VARCHAR(32) NOT NULL DEFAULT 'viewer' COMMENT '角色（admin/reviewer/auditor/viewer）',
  COMMENT = '系统账号（含所属单位与 4 角色 RBAC）';

-- 5. Safe idempotent backfill: never re-escalate an intentionally demoted/disabled account on rerun
UPDATE users
SET org_name = '总公司'
WHERE org_name IS NULL OR org_name = '';

UPDATE users
SET role = 'admin', is_active = 1
WHERE username = 'linbowen'
  AND NOT EXISTS (
    SELECT 1 FROM (SELECT id FROM users WHERE role = 'admin' AND is_active = 1) AS active_admins
  );

-- 6. Sync alembic_version if present (20261217_0009 -> 20261222_0010)
SET @has_alembic := (
  SELECT COUNT(*) FROM information_schema.TABLES
  WHERE TABLE_SCHEMA = @db AND TABLE_NAME = 'alembic_version'
);
SET @sql := IF(
  @has_alembic > 0,
  "UPDATE alembic_version SET version_num = '20261222_0010' WHERE version_num = '20261217_0009'",
  'SELECT 1'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

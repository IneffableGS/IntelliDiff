-- IntelliDiff MySQL 8.0+ 增量迁移脚本（v2.2）：
-- 1. users 表新增必填唯一列 email（绑定邮箱），并绑定 linbowen -> linbowen@ruiinsurance.com
-- 2. 新增 report_push_logs 表，记录对比报告按人员/角色的可选择推送审计流水
-- 适用对象：已部署 v2.1 的存量 MySQL 库（幂等，可重复执行）

-- 1) users.email 列（先带默认值添加，回填后再收紧为无默认 NOT NULL + 唯一索引）
SET @col_email := (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'users' AND COLUMN_NAME = 'email'
);
SET @sql_add_email := IF(
  @col_email = 0,
  "ALTER TABLE users ADD COLUMN email VARCHAR(200) NOT NULL DEFAULT '' COMMENT '绑定邮箱' AFTER username",
  'SELECT 1'
);
PREPARE stmt FROM @sql_add_email; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- 2) 仅回填存量空邮箱账号（不覆盖既有邮箱、角色、所属单位或启停状态）
UPDATE users
SET email = CONCAT(LOWER(username), '@ruiinsurance.com')
WHERE email IS NULL OR email = '';

-- 3) 收紧列注释与表注释
ALTER TABLE users
  MODIFY COLUMN email VARCHAR(200) NOT NULL COMMENT '绑定邮箱',
  COMMENT = '系统账号（含绑定邮箱、所属单位与 4 角色 RBAC）';

-- 4) users.email 唯一索引
SET @idx_email := (
  SELECT COUNT(*) FROM information_schema.STATISTICS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'users' AND INDEX_NAME = 'ux_users_email'
);
SET @sql_add_idx := IF(
  @idx_email = 0,
  'CREATE UNIQUE INDEX ux_users_email ON users (email)',
  'SELECT 1'
);
PREPARE stmt FROM @sql_add_idx; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- 5) 对比报告推送记录表
CREATE TABLE IF NOT EXISTS report_push_logs (
  id                        VARCHAR(40)   NOT NULL COMMENT '推送记录 ID',
  report_type               VARCHAR(32)   NOT NULL COMMENT '报告类型（verification_record/batch_job）',
  report_ids_json           JSON          NOT NULL COMMENT '推送的报告 ID 列表',
  report_titles_json        JSON          NOT NULL COMMENT '推送的报告标题/保单号快照',
  target_roles_json         JSON          NOT NULL COMMENT '选择推送的目标角色列表',
  target_usernames_json     JSON          NOT NULL COMMENT '选择推送的目标账号列表',
  resolved_recipients_json  JSON          NOT NULL COMMENT '解析去重后的实际收件人明细',
  report_format             VARCHAR(24)   NOT NULL DEFAULT 'html' COMMENT '附件格式（html/json/none，兼容旧值 summary）',
  subject                   VARCHAR(300)  NOT NULL DEFAULT '' COMMENT '推送邮件主题',
  note                      TEXT          NOT NULL COMMENT '推送附言',
  status                    VARCHAR(24)   NOT NULL DEFAULT 'SENT' COMMENT '推送状态（SENT/FAILED）',
  error_message             TEXT          NOT NULL COMMENT '失败原因',
  operator                  VARCHAR(120)  NOT NULL COMMENT '推送操作人账号',
  created_at                DATETIME(6)   NOT NULL COMMENT '推送时间',
  PRIMARY KEY (id),
  KEY ix_report_push_logs_report_type (report_type),
  KEY ix_report_push_logs_status (status),
  KEY ix_report_push_logs_operator (operator),
  KEY ix_report_push_logs_created_at (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='对比报告推送记录（支持按人员/角色选择推送）';

-- 6) 同步 alembic_version（仅在表存在且处于 20261217_0009 / 20261222_0010 时更新为 20261222_0011）
SET @has_alembic := (
  SELECT COUNT(*) FROM information_schema.TABLES
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'alembic_version'
);
SET @sql_alembic := IF(
  @has_alembic > 0,
  "UPDATE alembic_version SET version_num = '20261222_0011' WHERE version_num IN ('20261217_0009', '20261222_0010')",
  'SELECT 1'
);
PREPARE stmt FROM @sql_alembic; EXECUTE stmt; DEALLOCATE PREPARE stmt;

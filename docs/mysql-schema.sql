-- Print-Platform MySQL 建表脚本
-- 适用 MySQL 8.0+。库内只存任务、台账和比对结果，不存 PDF 原件。
--
-- 存放约定：
--   青云电子保单 PDF：青云对象存储 {S3_QINGCLOUD_SCAN_ROOT}{mm}/{dd}/ 下所有子文件夹（默认 ppf/new/mm/dd/，只读不移动），
--                     下载缓存落盘至服务器本地，并通过 qingcloud_pdf_downloads 表按对象唯一标识（bucket|key|etag|size）去重。
--   打印商回传 PDF：根据青云 PDF 保单号查询 MySQL pub_email_send.EDOR_URL，下载至服务器本地并以 {保单号}.pdf 命名。
--   批量核对不读取 XML。xml_* 列留给手工台账，批量写入空字符串。
--
-- 应用连接串示例：
--   DATABASE_URL=mysql+pymysql://用户:密码@主机:3306/print_platform?charset=utf8mb4
-- 未设置 DATABASE_URL 时，本地启动仍使用 SQLite（.data/print_platform.db）。

CREATE DATABASE IF NOT EXISTS print_platform
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_unicode_ci;

USE print_platform;

SET NAMES utf8mb4;

-- 验证台账。手工保存与批量跑批都写这张表。
CREATE TABLE IF NOT EXISTS verification_records (
  id                  VARCHAR(32)   NOT NULL,
  created_at          DATETIME(6)   NOT NULL,
  updated_at          DATETIME(6)   NOT NULL,
  policy_no           VARCHAR(200)  NOT NULL COMMENT '保单合同号',
  document_type       VARCHAR(64)   NOT NULL DEFAULT 'policy_contract' COMMENT '文档类型（policy_contract / product_manual / generic_doc）',
  document_key        VARCHAR(255)  NOT NULL DEFAULT '' COMMENT '通用文档主键（保单合同默认同 policy_no）',
  prt_no              VARCHAR(200)  NOT NULL DEFAULT '',
  product_name        VARCHAR(200)  NOT NULL DEFAULT '',
  applicant_name      VARCHAR(200)  NOT NULL DEFAULT '',
  mode                VARCHAR(32)   NOT NULL COMMENT 'THREE_WAY_REAL / OLD_PDF_ONLY / NEW_PDF_ONLY / DEMO_BASELINE',
  xml_file_name       VARCHAR(200)  NOT NULL DEFAULT '' COMMENT '批量留空',
  old_pdf_file_name   VARCHAR(200)  NOT NULL DEFAULT '',
  old_pdf_page_count  INT           NOT NULL DEFAULT 0,
  new_pdf_file_name   VARCHAR(200)  NOT NULL DEFAULT '',
  new_pdf_page_count  INT           NOT NULL DEFAULT 0,
  verdict             VARCHAR(32)   NOT NULL COMMENT 'PASS / FAIL / PENDING_RETEST 等',
  reviewer            VARCHAR(200)  NOT NULL,
  notes               TEXT          NOT NULL,
  source              VARCHAR(32)   NOT NULL DEFAULT 'MANUAL' COMMENT 'MANUAL 或 BATCH_S3',
  batch_item_id       VARCHAR(32)   NULL,
  verify_engine       VARCHAR(32)   NOT NULL DEFAULT 'rule_fallback' COMMENT 'ai_final / rule_fallback / local_ocr_preview',
  deleted_at          DATETIME(6)   NULL COMMENT '软删除时间',
  deleted_by          VARCHAR(200)  NULL COMMENT '软删除操作人',
  round_no            INT           NOT NULL DEFAULT 1 COMMENT '同合同号复测轮次号',
  previous_record_id  VARCHAR(32)   NULL COMMENT '上一轮归档记录 ID',
  compare_task_id     VARCHAR(32)   NULL COMMENT '关联后端比对任务 ID',
  compare_diffs_snapshot JSON       NULL COMMENT '固化引擎差异快照与截图索引',
  stats               JSON          NOT NULL COMMENT '核对计数',
  vision_models_used  JSON          NOT NULL,
  checks_snapshot     JSON          NOT NULL COMMENT '字段核对快照',
  top_diffs_summary   JSON          NOT NULL,
  v31_contract_json   JSON          NULL COMMENT 'Engine v3.1 三层归档契约与覆盖度账本（ADR-04）',
  PRIMARY KEY (id),
  KEY ix_verification_records_created_at (created_at),
  KEY ix_verification_records_policy_no (policy_no),
  KEY ix_verification_records_document_type (document_type),
  KEY ix_verification_records_document_key (document_key),
  KEY ix_verification_records_verdict (verdict),
  KEY ix_verification_records_source (source),
  KEY ix_verification_records_batch_item_id (batch_item_id),
  KEY ix_verification_records_deleted_at (deleted_at),
  KEY ix_verification_records_deleted_created (deleted_at, created_at),
  KEY ix_verification_records_previous_record_id (previous_record_id),
  KEY ix_verification_records_doc_round (document_type, document_key, round_no)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='验证台账';

-- 系统登录账号。工作台默认要求登录；会话落在 sessions。
CREATE TABLE IF NOT EXISTS users (
  id             INT           NOT NULL AUTO_INCREMENT,
  username       VARCHAR(80)   NOT NULL COMMENT '登录账号',
  email          VARCHAR(200)  NOT NULL COMMENT '绑定邮箱',
  password_hash  VARCHAR(200)  NOT NULL COMMENT '密码哈希',
  role           VARCHAR(32)   NOT NULL DEFAULT 'viewer' COMMENT '角色（admin/reviewer/auditor/viewer）',
  org_name       VARCHAR(120)  NOT NULL DEFAULT '总公司' COMMENT '所属单位（总公司/分公司）',
  is_active      TINYINT(1)    NOT NULL DEFAULT 1 COMMENT '账号启用状态',
  PRIMARY KEY (id),
  UNIQUE KEY ix_users_username (username),
  UNIQUE KEY ux_users_email (email),
  KEY ix_users_org_name (org_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='系统账号（含绑定邮箱、所属单位与 4 角色 RBAC）';

CREATE TABLE IF NOT EXISTS sessions (
  token       VARCHAR(80)  NOT NULL,
  user_id     INT          NOT NULL,
  expires_at  DATETIME(6)  NOT NULL,
  PRIMARY KEY (token),
  KEY ix_sessions_user_id (user_id),
  KEY ix_sessions_expires_at (expires_at),
  CONSTRAINT fk_sessions_user_id FOREIGN KEY (user_id) REFERENCES users (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='登录会话';

-- 一次批量跑批。
CREATE TABLE IF NOT EXISTS batch_jobs (
  id                VARCHAR(32)   NOT NULL,
  created_at        DATETIME(6)   NOT NULL,
  updated_at        DATETIME(6)   NOT NULL,
  started_at        DATETIME(6)   NULL,
  finished_at       DATETIME(6)   NULL,
  `trigger`         VARCHAR(32)   NOT NULL COMMENT 'MANUAL 或 SCHEDULE',
  status            VARCHAR(32)   NOT NULL COMMENT 'PENDING / RUNNING / COMPLETED / COMPLETED_WITH_ERRORS / FAILED / CANCELLING / CANCELLED / INTERRUPTED',
  s3_prefix         VARCHAR(512)  NOT NULL DEFAULT '' COMMENT '本次扫描的新合同前缀',
  total_items       INT           NOT NULL DEFAULT 0,
  success_items     INT           NOT NULL DEFAULT 0,
  failed_items      INT           NOT NULL DEFAULT 0,
  error_summary     TEXT          NOT NULL,
  name              VARCHAR(200)  NOT NULL DEFAULT '',
  job_type          VARCHAR(64)   NOT NULL DEFAULT 'CONTRACT_COMPARE',
  actor             VARCHAR(64)   NOT NULL DEFAULT 'system',
  source            VARCHAR(32)   NOT NULL DEFAULT 'QINGCLOUD',
  pending_items     INT           NOT NULL DEFAULT 0,
  running_items     INT           NOT NULL DEFAULT 0,
  skipped_items     INT           NOT NULL DEFAULT 0,
  interrupted_items INT           NOT NULL DEFAULT 0,
  diff_count        INT           NOT NULL DEFAULT 0,
  issue_count       INT           NOT NULL DEFAULT 0,
  progress          INT           NOT NULL DEFAULT 0,
  duration_ms       INT           NOT NULL DEFAULT 0,
  rules_version     VARCHAR(64)   NOT NULL DEFAULT 'batch-audit-2',
  exec_version      VARCHAR(64)   NOT NULL DEFAULT '1.0.0',
  config_json         JSON          NOT NULL,
  idempotency_key     VARCHAR(128)  NULL,
  worker_instance_id  VARCHAR(128)  NULL,
  lease_expires_at    DATETIME(6)   NULL,
  heartbeat_at        DATETIME(6)   NULL,
  fencing_token       INT           NOT NULL DEFAULT 0,
  cancel_requested_at DATETIME(6)   NULL,
  PRIMARY KEY (id),
  UNIQUE KEY ux_batch_jobs_idempotency (idempotency_key),
  KEY ix_batch_jobs_status (status),
  KEY ix_batch_jobs_created_at (created_at),
  KEY ix_batch_jobs_updated_at (updated_at),
  KEY ix_batch_jobs_worker_instance_id (worker_instance_id),
  KEY ix_batch_jobs_lease_expires_at (lease_expires_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='批量任务';

-- 批量任务中的一份合同明细。每次扫描到的每份合同都会建行，缺一侧记为 SKIPPED。
CREATE TABLE IF NOT EXISTS batch_job_items (
  id                      VARCHAR(32)    NOT NULL,
  job_id                  VARCHAR(32)    NOT NULL,
  policy_no               VARCHAR(200)   NOT NULL,
  status                  VARCHAR(32)    NOT NULL COMMENT 'PENDING / RUNNING / SUCCESS / FAILED / SKIPPED / INTERRUPTED',
  s3_uri                  VARCHAR(1024)  NOT NULL DEFAULT '' COMMENT '新合同在对象存储中的工作前缀',
  xml_key                 VARCHAR(1024)  NOT NULL DEFAULT '' COMMENT '批量不使用，留空',
  old_pdf_key             VARCHAR(1024)  NOT NULL DEFAULT '' COMMENT '旧合同对象键或本地旧合同路径',
  new_pdf_key             VARCHAR(1024)  NOT NULL DEFAULT '' COMMENT '新合同对象键或来源标识',
  mode                    VARCHAR(32)    NOT NULL DEFAULT '',
  verification_record_id  VARCHAR(32)    NULL,
  compare_task_id         VARCHAR(32)    NULL,
  error_message           TEXT           NOT NULL,
  created_at              DATETIME(6)    NOT NULL,
  updated_at              DATETIME(6)    NOT NULL,
  finished_at             DATETIME(6)    NULL,
  started_at              DATETIME(6)    NULL,
  duration_ms             INT            NOT NULL DEFAULT 0,
  contract_name           VARCHAR(200)   NOT NULL DEFAULT '',
  contract_version        VARCHAR(120)   NOT NULL DEFAULT '',
  old_pdf_name            VARCHAR(255)   NOT NULL DEFAULT '',
  new_pdf_name            VARCHAR(255)   NOT NULL DEFAULT '',
  old_sha256              VARCHAR(64)    NOT NULL DEFAULT '',
  new_sha256              VARCHAR(64)    NOT NULL DEFAULT '',
  old_page_count          INT            NOT NULL DEFAULT 0,
  new_page_count          INT            NOT NULL DEFAULT 0,
  diff_count              INT            NOT NULL DEFAULT 0,
  issue_count             INT            NOT NULL DEFAULT 0,
  blocker_count           INT            NOT NULL DEFAULT 0,
  major_count             INT            NOT NULL DEFAULT 0,
  minor_count             INT            NOT NULL DEFAULT 0,
  severity                VARCHAR(16)    NOT NULL DEFAULT 'none',
  skip_reason             VARCHAR(64)    NOT NULL DEFAULT '',
  outcome                 VARCHAR(32)    NOT NULL DEFAULT '',
  old_source_kind         VARCHAR(16)    NOT NULL DEFAULT 'LOCAL' COMMENT 'LOCAL 或 S3',
  new_source_kind         VARCHAR(16)    NOT NULL DEFAULT 'S3' COMMENT 'S3 / MYSQL_URL / ORACLE_URL',
  new_pdf_url             VARCHAR(2048)  NOT NULL DEFAULT '' COMMENT 'MySQL pub_email_send.EDOR_URL（或 Oracle）下载地址',
  new_pdf_local_path      VARCHAR(1024)  NOT NULL DEFAULT '' COMMENT '服务器本地保存的打印商回传 PDF 路径（按保单号命名）',
  oracle_match_count      INT            NOT NULL DEFAULT 0 COMMENT 'pub_email_send 命中的记录条数',
  download_attempts       INT            NOT NULL DEFAULT 0 COMMENT '打印商回传 PDF 下载尝试次数',
  download_http_status    INT            NULL COMMENT '打印商回传 PDF 下载最终 HTTP 状态码',
  pairing_state           VARCHAR(32)    NOT NULL DEFAULT 'PAIRED' COMMENT 'PAIRED / WAITING_PAIR / REPAIRED',
  repaired_by_job_id      VARCHAR(32)    NULL COMMENT '后续跨批补齐配对的任务 ID',
  source_fingerprint      VARCHAR(64)    NOT NULL DEFAULT '' COMMENT '双端源文件指纹（用于未变更合同跳过重复比对）',
  qingcloud_object_identity VARCHAR(64)  NOT NULL DEFAULT '' COMMENT '青云对象可靠标识 SHA256(bucket|key|etag|size)',
  qingcloud_local_path    VARCHAR(1024)  NOT NULL DEFAULT '' COMMENT '青云电子保单本地缓存落盘路径',
  qingcloud_reused        INT            NOT NULL DEFAULT 0 COMMENT '是否复用已下载的青云本地缓存（1=复用跳过下载，0=新下载）',
  PRIMARY KEY (id),
  KEY ix_batch_job_items_job_id (job_id),
  KEY ix_batch_job_items_policy_no (policy_no),
  KEY ix_batch_job_items_status (status),
  KEY ix_batch_job_items_record_id (verification_record_id),
  KEY ix_batch_job_items_compare_task_id (compare_task_id),
  KEY ix_batch_job_items_pairing_state (pairing_state),
  KEY ix_batch_job_items_qc_identity (qingcloud_object_identity),
  CONSTRAINT fk_batch_job_items_job_id FOREIGN KEY (job_id) REFERENCES batch_jobs (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='批量任务合同执行明细';

-- 青云对象存储电子保单下载去重与本地缓存台账（通过 bucket|key|etag|size 可靠标识避免重复下载）。
CREATE TABLE IF NOT EXISTS qingcloud_pdf_downloads (
  id                VARCHAR(32)    NOT NULL,
  object_identity   VARCHAR(64)    NOT NULL COMMENT 'SHA256(bucket|object_key|etag|file_size) 对象可靠唯一标识',
  bucket            VARCHAR(128)   NOT NULL DEFAULT '',
  object_key        VARCHAR(1024)  NOT NULL COMMENT '青云对象完整路径（如 ppf/new/12/08/09/8808xxx.pdf）',
  object_key_hash   VARCHAR(64)    NOT NULL COMMENT 'SHA256(object_key) 用于索引定位',
  etag              VARCHAR(128)   NOT NULL DEFAULT '' COMMENT '青云对象 ETag',
  file_size         BIGINT         NOT NULL DEFAULT 0 COMMENT '对象字节大小',
  last_modified     VARCHAR(64)    NOT NULL DEFAULT '' COMMENT '对象最后修改时间 ISO8601',
  file_name         VARCHAR(255)   NOT NULL DEFAULT '' COMMENT '提取的 PDF 文件名',
  policy_no         VARCHAR(200)   NOT NULL COMMENT '提取的保单号/保单标识',
  scan_date         VARCHAR(10)    NOT NULL DEFAULT '' COMMENT '所属业务扫描日期 YYYY-MM-DD',
  local_path        VARCHAR(1024)  NOT NULL DEFAULT '' COMMENT '本地落盘缓存路径',
  sha256            VARCHAR(64)    NOT NULL DEFAULT '' COMMENT '下载后校验的文件内容 SHA256',
  page_count        INT            NOT NULL DEFAULT 0 COMMENT 'PDF 页数',
  status            VARCHAR(32)    NOT NULL DEFAULT 'DOWNLOADED' COMMENT 'DOWNLOADED / FAILED',
  first_job_id      VARCHAR(32)    NULL COMMENT '首次下载所属批量任务 ID',
  last_job_id       VARCHAR(32)    NULL COMMENT '最近一次引用/核对所属批量任务 ID',
  error_message     TEXT           NOT NULL,
  created_at        DATETIME(6)    NOT NULL,
  updated_at        DATETIME(6)    NOT NULL,
  downloaded_at     DATETIME(6)    NULL COMMENT '最近一次成功下载完成时间',
  PRIMARY KEY (id),
  UNIQUE KEY ux_qingcloud_pdf_downloads_identity (object_identity),
  KEY ix_qingcloud_pdf_downloads_key_hash (object_key_hash),
  KEY ix_qingcloud_pdf_downloads_policy_no (policy_no),
  KEY ix_qingcloud_pdf_downloads_scan_date (scan_date),
  KEY ix_qingcloud_pdf_downloads_status (status),
  KEY ix_qingcloud_pdf_downloads_created_at (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='青云电子保单下载去重与本地缓存台账';

-- 批量任务执行事件与日志表。
CREATE TABLE IF NOT EXISTS batch_job_events (
  id       VARCHAR(32)  NOT NULL,
  job_id   VARCHAR(32)  NOT NULL,
  item_id  VARCHAR(32)  NULL,
  at       DATETIME(6)  NOT NULL,
  level    VARCHAR(16)  NOT NULL DEFAULT 'info',
  stage    VARCHAR(32)  NOT NULL,
  message  VARCHAR(500) NOT NULL,
  detail   TEXT         NOT NULL,
  PRIMARY KEY (id),
  KEY ix_batch_job_events_job_id (job_id),
  KEY ix_batch_job_events_item_id (item_id),
  KEY ix_batch_job_events_at (at),
  CONSTRAINT fk_batch_job_events_job_id FOREIGN KEY (job_id) REFERENCES batch_jobs (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='批量任务执行事件日志';

-- 批量任务差异与问题明细表。
CREATE TABLE IF NOT EXISTS batch_job_findings (
  id                      VARCHAR(32)   NOT NULL,
  job_id                  VARCHAR(32)   NOT NULL,
  item_id                 VARCHAR(32)   NOT NULL,
  verification_record_id  VARCHAR(32)   NULL,
  compare_diff_id         VARCHAR(64)   NOT NULL DEFAULT '',
  field_key               VARCHAR(64)   NOT NULL DEFAULT '',
  field_label             VARCHAR(120)  NOT NULL DEFAULT '',
  section                 VARCHAR(120)  NOT NULL DEFAULT '',
  old_value               TEXT          NOT NULL,
  new_value               TEXT          NOT NULL,
  xml_value               TEXT          NOT NULL,
  diff_type               VARCHAR(32)   NOT NULL DEFAULT 'modified',
  severity                VARCHAR(16)   NOT NULL DEFAULT 'major',
  old_page                INT           NULL,
  new_page                INT           NULL,
  position_json           JSON          NOT NULL,
  is_rule_exception       INT           NOT NULL DEFAULT 0,
  needs_review            INT           NOT NULL DEFAULT 1,
  basis                   TEXT          NOT NULL,
  status                  VARCHAR(16)   NOT NULL DEFAULT 'open',
  PRIMARY KEY (id),
  KEY ix_batch_job_findings_job_id (job_id),
  KEY ix_batch_job_findings_item_id (item_id),
  KEY ix_batch_job_findings_severity (severity),
  CONSTRAINT fk_batch_job_findings_job_id FOREIGN KEY (job_id) REFERENCES batch_jobs (id),
  CONSTRAINT fk_batch_job_findings_item_id FOREIGN KEY (item_id) REFERENCES batch_job_items (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='批量任务差异与问题明细';

-- 打印服务商与打印平台 PDF 比对任务。原件在 .data/pdf-compare/{id}/，结果在本表。
CREATE TABLE IF NOT EXISTS pdf_compare_tasks (
  id             VARCHAR(32)    NOT NULL,
  created_at     DATETIME(6)    NOT NULL,
  updated_at     DATETIME(6)    NOT NULL,
  finished_at    DATETIME(6)    NULL,
  status         VARCHAR(32)    NOT NULL,
  verdict        VARCHAR(32)    NOT NULL DEFAULT '无法判定',
  old_file_name  VARCHAR(300)   NOT NULL DEFAULT '',
  new_file_name  VARCHAR(300)   NOT NULL DEFAULT '',
  old_size       INT            NOT NULL DEFAULT 0,
  new_size       INT            NOT NULL DEFAULT 0,
  old_sha256     VARCHAR(64)    NOT NULL DEFAULT '',
  new_sha256     VARCHAR(64)    NOT NULL DEFAULT '',
  old_path       VARCHAR(1024)  NOT NULL DEFAULT '',
  new_path       VARCHAR(1024)  NOT NULL DEFAULT '',
  error_message  TEXT           NOT NULL,
  result_json         JSON           NULL,
  reviews_json        JSON           NOT NULL,
  worker_instance_id  VARCHAR(128)   NULL,
  lease_expires_at    DATETIME(6)    NULL,
  heartbeat_at        DATETIME(6)    NULL,
  fencing_token       INT            NOT NULL DEFAULT 0,
  cancel_requested_at DATETIME(6)    NULL,
  active_artifact_ref VARCHAR(512)   NULL,
  PRIMARY KEY (id),
  KEY ix_pdf_compare_tasks_created_at (created_at),
  KEY ix_pdf_compare_tasks_status (status),
  KEY ix_pdf_compare_tasks_worker_instance_id (worker_instance_id),
  KEY ix_pdf_compare_tasks_lease_expires_at (lease_expires_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='打印服务商与打印平台 PDF 比对任务';

-- Phase 1A 统一多格式比对任务主表（ADR-0001）：PDF 委托任务仅存索引与归属元数据（unified_result_json=NULL），避免大 JSON 双写。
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
  KEY ix_compare_tasks_source_created (source_table, created_at),
  KEY ix_compare_tasks_format_status (format_family, status),
  KEY ix_compare_tasks_created_by_at (created_by, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='统一多格式内容对比任务主表（Phase 1A / ADR-0001）';

-- 工作台设置：关注字段、是否定时、首次执行时间、执行间隔（分钟）、扫描前缀、旧合同源模式、告警与本地原件保留天数。全表一行。
-- 前端设置页不再暴露 TTL；file_retention_days 仍由后端清理任务读取。
CREATE TABLE IF NOT EXISTS workbench_settings (
  id                        VARCHAR(32)   NOT NULL,
  updated_at                DATETIME(6)   NOT NULL,
  focus_fields              JSON          NOT NULL,
  schedule_enabled          TINYINT(1)    NOT NULL DEFAULT 0,
  schedule_time             VARCHAR(64)   NOT NULL DEFAULT '11:30,16:30' COMMENT '每日定时执行时间（支持多时刻 HH:MM,HH:MM）',
  schedule_interval_minutes INT           NOT NULL DEFAULT 1440 COMMENT '执行间隔（分钟，1-1440；1440 表示按 schedule_time 每日触发）',
  scan_prefix               VARCHAR(300)  NOT NULL DEFAULT '' COMMENT '空则按当天扫描青云 ppf/new/mm/dd/',
  old_source_mode     VARCHAR(32)   NOT NULL DEFAULT 'LOCAL_DIR' COMMENT 'LOCAL_DIR 或 S3_PREFIX',
  old_scan_prefix     VARCHAR(300)  NOT NULL DEFAULT '' COMMENT '双端对象存储时旧合同扫描前缀，留空读取环境变量 OLD_S3_PREFIX',
  alerts_json         JSON          NOT NULL,
  llm_assist_json     JSON          NOT NULL COMMENT 'LLM 辅助复核护栏配置',
  file_retention_days INT           NOT NULL DEFAULT 7 COMMENT '本地 PDF 原件 TTL 保留天数，0 表示关闭自动清理',
  PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='工作台设置';

-- 比对容差与差异忽略白名单：支持字段级与页码+归一化区域容差。
CREATE TABLE IF NOT EXISTS ignore_rules (
  id              VARCHAR(32)   NOT NULL,
  name            VARCHAR(200)  NOT NULL,
  rule_type       VARCHAR(32)   NOT NULL COMMENT 'field 或 region',
  template_prefix VARCHAR(120)  NOT NULL DEFAULT '',
  field_key       VARCHAR(120)  NOT NULL DEFAULT '',
  page            INT           NULL,
  x1              DOUBLE        NULL,
  y1              DOUBLE        NULL,
  x2              DOUBLE        NULL,
  y2              DOUBLE        NULL,
  tolerance       DOUBLE        NOT NULL DEFAULT 0,
  enabled         TINYINT(1)    NOT NULL DEFAULT 1,
  reason          VARCHAR(500)  NOT NULL DEFAULT '',
  created_by      VARCHAR(200)  NOT NULL DEFAULT '质检复核员',
  created_at      DATETIME(6)   NOT NULL,
  updated_at      DATETIME(6)   NOT NULL,
  PRIMARY KEY (id),
  KEY ix_ignore_rules_rule_type (rule_type),
  KEY ix_ignore_rules_enabled (enabled)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='比对容差与差异忽略白名单';

-- 操作审计日志：记录台账编辑/软删/恢复/批量导出、跑批启停/续跑、白名单修改、设置修改与本地文件清理。
CREATE TABLE IF NOT EXISTS audit_logs (
  id           VARCHAR(32)   NOT NULL,
  operator     VARCHAR(200)  NOT NULL,
  action       VARCHAR(64)   NOT NULL,
  target_type  VARCHAR(64)   NOT NULL,
  target_id    VARCHAR(200)  NOT NULL,
  detail       JSON          NOT NULL,
  created_at   DATETIME(6)   NOT NULL,
  PRIMARY KEY (id),
  KEY ix_audit_logs_action (action),
  KEY ix_audit_logs_target_id (target_id),
  KEY ix_audit_logs_created_at (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='操作审计日志';

-- 更新日志 / 路线图条目。对应 /api/v1/roadmap-entries 与 RoadmapEntryRow。
CREATE TABLE IF NOT EXISTS roadmap_entries (
  id                     VARCHAR(32)   NOT NULL,
  entry_date             VARCHAR(10)   NOT NULL COMMENT 'YYYY-MM-DD',
  title                  VARCHAR(200)  NOT NULL,
  summary                TEXT          NOT NULL,
  category               VARCHAR(32)   NOT NULL DEFAULT 'feature' COMMENT 'feature / ui / engine / infra / fix',
  status                 VARCHAR(32)   NOT NULL DEFAULT 'done' COMMENT 'done / in_progress / planned',
  module                 VARCHAR(120)  NOT NULL DEFAULT '比对工作台',
  highlights_json        TEXT          NOT NULL COMMENT 'JSON 字符串数组',
  affected_paths_json    TEXT          NOT NULL COMMENT 'JSON 字符串数组',
  author                 VARCHAR(200)  NOT NULL DEFAULT '研发团队',
  created_at             DATETIME(6)   NOT NULL,
  updated_at             DATETIME(6)   NOT NULL,
  PRIMARY KEY (id),
  KEY ix_roadmap_entries_entry_date (entry_date),
  KEY ix_roadmap_entries_category (category),
  KEY ix_roadmap_entries_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='更新日志与路线图条目';

-- 服务账号表（Track S1 / ADR-01）。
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

-- 多副本调度分布式锁（Track R1 / ADR-05）。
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

-- 告警通知发件箱（Track L1）。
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

-- AI 调用可观测性日志（Track L1）。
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

-- 法律保全锁（Track L1）。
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

-- 文件清理审计记录（Track L1）。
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

-- Schema 版本元数据（与 ensure_schema SCHEMA_RELEASE / mysql-migration-v3.sql 对齐；非业务 ORM 表）
CREATE TABLE IF NOT EXISTS pp_schema_meta (
  meta_key    VARCHAR(64)   NOT NULL,
  meta_value  VARCHAR(255)  NOT NULL,
  updated_at  DATETIME(6)   NOT NULL,
  PRIMARY KEY (meta_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='Schema 升级状态与版本标记';

INSERT INTO pp_schema_meta (meta_key, meta_value, updated_at)
VALUES ('schema_release', '2026.12.09.h1', UTC_TIMESTAMP(6))
ON DUPLICATE KEY UPDATE
  meta_value = VALUES(meta_value),
  updated_at = VALUES(updated_at);

-- Alembic 迁移版本基线（仅在表为空时初始化为当前 head 20261222_0011）
CREATE TABLE IF NOT EXISTS alembic_version (
  version_num VARCHAR(32) NOT NULL,
  PRIMARY KEY (version_num)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO alembic_version (version_num)
SELECT '20261222_0011'
WHERE NOT EXISTS (SELECT 1 FROM alembic_version);

-- 对比报告可选择推送记录（支持按人员/角色选择推送）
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

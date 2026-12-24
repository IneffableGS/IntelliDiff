"""Idempotent schema migration for SQLite and MySQL.

Aligned with docs/mysql-migration-v2.sql (SCHEMA_RELEASE). Prefer starting the app
(ensure_schema) after formal SQL migration so both paths converge on the same contract.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from app.models.records import Base
from app.services.schema_contract import UNIQUE_INDEX_PREFLIGHT, register_all_models

logger = logging.getLogger(__name__)

SCHEMA_RELEASE = "2026.12.09.h1"

# (table, column, ddl_fragment_without_ADD_COLUMN)
_SQLITE_COLUMNS: list[tuple[str, str, str]] = [
    ("verification_records", "source", "VARCHAR(32) NOT NULL DEFAULT 'MANUAL'"),
    ("verification_records", "batch_item_id", "VARCHAR(32)"),
    ("verification_records", "verify_engine", "VARCHAR(32) NOT NULL DEFAULT 'rule_fallback'"),
    ("verification_records", "vision_models_used", "JSON NOT NULL DEFAULT '[]'"),
    ("verification_records", "checks_snapshot", "JSON NOT NULL DEFAULT '{}'"),
    ("verification_records", "top_diffs_summary", "JSON NOT NULL DEFAULT '[]'"),
    ("verification_records", "compare_diffs_snapshot", "JSON"),
    ("verification_records", "v31_contract_json", "JSON"),
    ("verification_records", "deleted_at", "DATETIME"),
    ("verification_records", "deleted_by", "VARCHAR(200)"),
    ("verification_records", "round_no", "INTEGER NOT NULL DEFAULT 1"),
    ("verification_records", "previous_record_id", "VARCHAR(32)"),
    ("verification_records", "compare_task_id", "VARCHAR(32)"),
    ("verification_records", "document_type", "VARCHAR(64) NOT NULL DEFAULT 'policy_contract'"),
    ("verification_records", "document_key", "VARCHAR(255) NOT NULL DEFAULT ''"),
    ("batch_job_items", "pairing_state", "VARCHAR(32) NOT NULL DEFAULT 'PAIRED'"),
    ("batch_job_items", "qingcloud_object_identity", "VARCHAR(64) NOT NULL DEFAULT ''"),
    ("batch_job_items", "qingcloud_local_path", "VARCHAR(1024) NOT NULL DEFAULT ''"),
    ("batch_job_items", "qingcloud_reused", "INTEGER NOT NULL DEFAULT 0"),
    ("batch_job_items", "source_fingerprint", "VARCHAR(64) NOT NULL DEFAULT ''"),
    ("batch_jobs", "config_json", "JSON NOT NULL DEFAULT '{}'"),
    ("batch_jobs", "idempotency_key", "VARCHAR(128)"),
    ("workbench_settings", "llm_assist_json", "JSON NOT NULL DEFAULT '{}'"),
    ("workbench_settings", "schedule_interval_minutes", "INTEGER NOT NULL DEFAULT 1440"),
    ("workbench_settings", "old_source_mode", "VARCHAR(32) NOT NULL DEFAULT 'LOCAL_DIR'"),
    ("workbench_settings", "old_scan_prefix", "VARCHAR(300) NOT NULL DEFAULT ''"),
    ("workbench_settings", "file_retention_days", "INTEGER NOT NULL DEFAULT 7"),
    ("users", "email", "VARCHAR(200) NOT NULL DEFAULT ''"),
    ("users", "org_name", "VARCHAR(120) NOT NULL DEFAULT '总公司'"),
    ("users", "is_active", "INTEGER NOT NULL DEFAULT 1"),
]

_MYSQL_COLUMNS: list[tuple[str, str, str]] = [
    ("verification_records", "source", "VARCHAR(32) NOT NULL DEFAULT 'MANUAL'"),
    ("verification_records", "batch_item_id", "VARCHAR(32) NULL"),
    ("verification_records", "verify_engine", "VARCHAR(32) NOT NULL DEFAULT 'rule_fallback'"),
    ("verification_records", "vision_models_used", "JSON NOT NULL"),
    ("verification_records", "checks_snapshot", "JSON NOT NULL"),
    ("verification_records", "top_diffs_summary", "JSON NOT NULL"),
    ("verification_records", "compare_diffs_snapshot", "JSON NULL"),
    ("verification_records", "v31_contract_json", "JSON NULL"),
    ("verification_records", "deleted_at", "DATETIME(6) NULL"),
    ("verification_records", "deleted_by", "VARCHAR(200) NULL"),
    ("verification_records", "round_no", "INT NOT NULL DEFAULT 1"),
    ("verification_records", "previous_record_id", "VARCHAR(32) NULL"),
    ("verification_records", "compare_task_id", "VARCHAR(32) NULL"),
    (
        "verification_records",
        "document_type",
        "VARCHAR(64) NOT NULL DEFAULT 'policy_contract'",
    ),
    ("verification_records", "document_key", "VARCHAR(255) NOT NULL DEFAULT ''"),
    ("batch_job_items", "pairing_state", "VARCHAR(32) NOT NULL DEFAULT 'PAIRED'"),
    ("batch_job_items", "qingcloud_object_identity", "VARCHAR(64) NOT NULL DEFAULT ''"),
    ("batch_job_items", "qingcloud_local_path", "VARCHAR(1024) NOT NULL DEFAULT ''"),
    ("batch_job_items", "qingcloud_reused", "INT NOT NULL DEFAULT 0"),
    ("batch_job_items", "source_fingerprint", "VARCHAR(64) NOT NULL DEFAULT ''"),
    ("batch_jobs", "config_json", "JSON NOT NULL"),
    ("batch_jobs", "idempotency_key", "VARCHAR(128) NULL"),
    ("batch_jobs", "worker_instance_id", "VARCHAR(128) NULL"),
    ("batch_jobs", "lease_expires_at", "DATETIME(6) NULL"),
    ("batch_jobs", "heartbeat_at", "DATETIME(6) NULL"),
    ("batch_jobs", "fencing_token", "INT NOT NULL DEFAULT 0"),
    ("batch_jobs", "cancel_requested_at", "DATETIME(6) NULL"),
    ("pdf_compare_tasks", "worker_instance_id", "VARCHAR(128) NULL"),
    ("pdf_compare_tasks", "lease_expires_at", "DATETIME(6) NULL"),
    ("pdf_compare_tasks", "heartbeat_at", "DATETIME(6) NULL"),
    ("pdf_compare_tasks", "fencing_token", "INT NOT NULL DEFAULT 0"),
    ("pdf_compare_tasks", "cancel_requested_at", "DATETIME(6) NULL"),
    ("pdf_compare_tasks", "active_artifact_ref", "VARCHAR(512) NULL"),
    ("workbench_settings", "llm_assist_json", "JSON NOT NULL"),
    ("workbench_settings", "schedule_interval_minutes", "INT NOT NULL DEFAULT 1440"),
    ("workbench_settings", "old_source_mode", "VARCHAR(32) NOT NULL DEFAULT 'LOCAL_DIR'"),
    ("workbench_settings", "old_scan_prefix", "VARCHAR(300) NOT NULL DEFAULT ''"),
    ("workbench_settings", "file_retention_days", "INT NOT NULL DEFAULT 7"),
    ("users", "email", "VARCHAR(200) NOT NULL DEFAULT ''"),
    ("users", "org_name", "VARCHAR(120) NOT NULL DEFAULT '总公司'"),
    ("users", "is_active", "TINYINT(1) NOT NULL DEFAULT 1"),
]

REQUIRED_INDEXES: tuple[tuple[str, str, str], ...] = (
    ("batch_jobs", "ix_batch_jobs_created_at", "created_at"),
    ("verification_records", "ix_verification_records_created_at", "created_at"),
    ("verification_records", "ix_verification_records_deleted_at", "deleted_at"),
    ("verification_records", "ix_verification_records_deleted_created", "deleted_at, created_at"),
    ("verification_records", "ix_verification_records_previous_record_id", "previous_record_id"),
    ("verification_records", "ix_verification_records_document_type", "document_type"),
    ("verification_records", "ix_verification_records_document_key", "document_key"),
    ("batch_job_items", "ix_batch_job_items_pairing_state", "pairing_state"),
    ("batch_job_items", "ix_batch_job_items_record_id", "verification_record_id"),
    ("batch_job_items", "ix_batch_job_items_qc_identity", "qingcloud_object_identity"),
    ("qingcloud_pdf_downloads", "ix_qingcloud_pdf_downloads_key_hash", "object_key_hash"),
    ("qingcloud_pdf_downloads", "ix_qingcloud_pdf_downloads_policy_no", "policy_no"),
    ("qingcloud_pdf_downloads", "ix_qingcloud_pdf_downloads_scan_date", "scan_date"),
    ("qingcloud_pdf_downloads", "ix_qingcloud_pdf_downloads_status", "status"),
    ("ignore_rules", "ix_ignore_rules_rule_type", "rule_type"),
    ("ignore_rules", "ix_ignore_rules_enabled", "enabled"),
    ("audit_logs", "ix_audit_logs_created_at", "created_at"),
    ("audit_logs", "ix_audit_logs_action", "action"),
    ("roadmap_entries", "ix_roadmap_entries_entry_date", "entry_date"),
    ("users", "ix_users_org_name", "org_name"),
    ("report_push_logs", "ix_report_push_logs_report_type", "report_type"),
    ("report_push_logs", "ix_report_push_logs_status", "status"),
    ("report_push_logs", "ix_report_push_logs_operator", "operator"),
    ("report_push_logs", "ix_report_push_logs_created_at", "created_at"),
    ("sessions", "ix_sessions_expires_at", "expires_at"),
    ("pdf_compare_tasks", "ix_pdf_compare_tasks_created_at", "created_at"),
    ("qingcloud_pdf_downloads", "ix_qingcloud_pdf_downloads_created_at", "created_at"),
    ("notification_outbox", "ix_notification_outbox_event_type", "event_type"),
    ("notification_outbox", "ix_notification_outbox_created_at", "created_at"),
    ("notification_outbox", "ix_notification_outbox_status_retry", "status, next_retry_at"),
    ("ai_invocation_logs", "ix_ai_invocation_logs_status", "status"),
    ("ai_invocation_logs", "ix_ai_invocation_logs_stage", "stage"),
    ("legal_holds", "ix_legal_holds_target_active", "target_type, target_id, active"),
    ("legal_holds", "ix_legal_holds_created_at", "created_at"),
    ("batch_jobs", "ix_batch_jobs_updated_at", "updated_at"),
    ("compare_tasks", "ix_compare_tasks_source_created", "source_table, created_at"),
)

_JSON_BACKFILL_DEFAULTS: tuple[tuple[str, str, str], ...] = (
    ("batch_jobs", "config_json", "{}"),
    ("batch_job_findings", "position_json", "{}"),
    ("workbench_settings", "alerts_json", "{}"),
    ("workbench_settings", "llm_assist_json", "{}"),
    ("verification_records", "vision_models_used", "[]"),
    ("verification_records", "checks_snapshot", "{}"),
    ("verification_records", "top_diffs_summary", "[]"),
)


def _preflight_mysql(conn) -> None:  # noqa: ANN001
    row = conn.execute(text("SELECT VERSION()")).fetchone()
    version = str(row[0]) if row else ""
    major = int(version.split(".", 1)[0]) if version[:1].isdigit() else 0
    if major < 8:
        raise RuntimeError(f"MySQL 8.0+ required for schema migrate, got: {version}")
    db = conn.execute(text("SELECT DATABASE()")).scalar()
    if not db:
        raise RuntimeError("No default database selected; set DATABASE_URL database name first")


def _ensure_schema_meta(conn, dialect: str) -> None:  # noqa: ANN001
    if dialect == "sqlite":
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS pp_schema_meta ("
                "meta_key VARCHAR(64) NOT NULL PRIMARY KEY, "
                "meta_value VARCHAR(255) NOT NULL, "
                "updated_at DATETIME NOT NULL)"
            )
        )
    else:
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS pp_schema_meta ("
                "meta_key VARCHAR(64) NOT NULL, "
                "meta_value VARCHAR(255) NOT NULL, "
                "updated_at DATETIME(6) NOT NULL, "
                "PRIMARY KEY (meta_key)"
                ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
            )
        )
    now = datetime.now(UTC).replace(tzinfo=None)
    existing = conn.execute(
        text("SELECT meta_value FROM pp_schema_meta WHERE meta_key = 'schema_release'")
    ).fetchone()
    if existing is None:
        conn.execute(
            text(
                "INSERT INTO pp_schema_meta (meta_key, meta_value, updated_at) "
                "VALUES ('schema_release', :value, :updated_at)"
            ),
            {"value": SCHEMA_RELEASE, "updated_at": now},
        )
    else:
        conn.execute(
            text(
                "UPDATE pp_schema_meta SET meta_value = :value, updated_at = :updated_at "
                "WHERE meta_key = 'schema_release'"
            ),
            {"value": SCHEMA_RELEASE, "updated_at": now},
        )


def _create_index_if_missing(
    conn,  # noqa: ANN001
    *,
    dialect: str,
    table: str,
    index_name: str,
    column: str,
    unique: bool = False,
) -> None:
    insp = inspect(conn)
    if table not in set(insp.get_table_names()):
        return
    idx_names = {idx["name"] for idx in insp.get_indexes(table)}
    if index_name in idx_names:
        return
    if dialect == "sqlite":
        prefix = "CREATE UNIQUE INDEX IF NOT EXISTS" if unique else "CREATE INDEX IF NOT EXISTS"
        conn.execute(text(f"{prefix} {index_name} ON {table} ({column})"))
        return
    prefix = "CREATE UNIQUE INDEX" if unique else "CREATE INDEX"
    conn.execute(text(f"{prefix} {index_name} ON {table} ({column})"))


def _unique_duplicate_count(conn, table: str, column: str, *, ignore_null_or_blank: bool) -> int:  # noqa: ANN001
    where = f"WHERE {column} IS NOT NULL AND CAST({column} AS CHAR) != ''" if ignore_null_or_blank else ""
    row = conn.execute(
        text(
            f"SELECT COUNT(*) FROM ("
            f"SELECT {column}, COUNT(*) AS cnt FROM {table} {where} "
            f"GROUP BY {column} HAVING COUNT(*) > 1"
            f") dup"
        )
    ).fetchone()
    return int(row[0] or 0) if row else 0


def _ensure_unique_indexes(conn, dialect: str) -> None:  # noqa: ANN001
    for table, index_name, column, ignore_blank in UNIQUE_INDEX_PREFLIGHT:
        insp = inspect(conn)
        tables = set(insp.get_table_names())
        if table not in tables:
            continue
        idx_names = {idx["name"] for idx in insp.get_indexes(table)}
        if index_name in idx_names:
            continue
        dup_groups = _unique_duplicate_count(
            conn, table, column, ignore_null_or_blank=ignore_blank
        )
        if dup_groups > 0:
            raise RuntimeError(
                f"Cannot create unique index {index_name} on {table}({column}): "
                f"found {dup_groups} duplicate key group(s). Clean duplicates first."
            )
        _create_index_if_missing(
            conn,
            dialect=dialect,
            table=table,
            index_name=index_name,
            column=column,
            unique=True,
        )


def _backfill_user_emails(conn, dialect: str) -> None:  # noqa: ANN001
    insp = inspect(conn)
    if "users" not in set(insp.get_table_names()):
        return
    cols = {c["name"] for c in insp.get_columns("users")}
    if "email" not in cols:
        return
    if dialect == "sqlite":
        conn.execute(
            text(
                "UPDATE users SET email = lower(username) || '@ruiinsurance.com' "
                "WHERE email IS NULL OR email = ''"
            )
        )
    else:
        conn.execute(
            text(
                "UPDATE users SET email = CONCAT(LOWER(username), '@ruiinsurance.com') "
                "WHERE email IS NULL OR email = ''"
            )
        )
    _create_index_if_missing(
        conn,
        dialect=dialect,
        table="users",
        index_name="ux_users_email",
        column="email",
        unique=True,
    )


def _backfill_json_defaults(conn) -> None:  # noqa: ANN001
    insp = inspect(conn)
    tables = set(insp.get_table_names())
    for table, column, default in _JSON_BACKFILL_DEFAULTS:
        if table not in tables:
            continue
        cols = {c["name"] for c in insp.get_columns(table)}
        if column not in cols:
            continue
        conn.execute(
            text(f"UPDATE {table} SET {column} = :default WHERE {column} IS NULL"),
            {"default": default},
        )


def _enforce_mysql_json_not_null(conn) -> None:  # noqa: ANN001
    """Tighten JSON columns after backfill so SQL/ORM/SQLite contracts converge."""
    for table, column, default in _JSON_BACKFILL_DEFAULTS:
        insp = inspect(conn)
        if table not in set(insp.get_table_names()):
            continue
        cols = {c["name"]: c for c in insp.get_columns(table)}
        if column not in cols:
            continue
        if cols[column].get("nullable", True):
            conn.execute(
                text(
                    f"ALTER TABLE {table} MODIFY COLUMN {column} JSON NOT NULL "
                    f"COMMENT 'schema_release={SCHEMA_RELEASE} default={default}'"
                )
            )


def _validate_required_columns(conn, dialect: str) -> None:  # noqa: ANN001
    required = (
        ("verification_records", "document_type"),
        ("verification_records", "document_key"),
        ("verification_records", "round_no"),
        ("verification_records", "previous_record_id"),
        ("batch_jobs", "config_json"),
        ("batch_jobs", "idempotency_key"),
        ("batch_job_items", "pairing_state"),
        ("batch_job_items", "qingcloud_object_identity"),
        ("workbench_settings", "llm_assist_json"),
    )
    insp = inspect(conn)
    tables = set(insp.get_table_names())
    missing: list[str] = []
    for table, column in required:
        if table not in tables:
            continue
        cols = {c["name"] for c in insp.get_columns(table)}
        if column not in cols:
            missing.append(f"{table}.{column}")
    if missing:
        raise RuntimeError(f"schema migrate incomplete, missing columns: {', '.join(missing)}")
    if "pp_schema_meta" not in tables:
        raise RuntimeError("schema migrate incomplete: missing pp_schema_meta")
    release = conn.execute(
        text("SELECT meta_value FROM pp_schema_meta WHERE meta_key = 'schema_release'")
    ).scalar()
    if str(release or "") != SCHEMA_RELEASE:
        raise RuntimeError(
            f"schema_release mismatch: expected {SCHEMA_RELEASE}, got {release!r}"
        )
    if dialect == "mysql":
        for table, index_name, column, _ignore in UNIQUE_INDEX_PREFLIGHT:
            if table not in tables:
                continue
            if not any(
                idx.get("unique") and idx.get("column_names") == [column]
                for idx in insp.get_indexes(table)
            ):
                raise RuntimeError(f"schema migrate incomplete, missing unique index: {index_name}")


def validate_deployed_schema(engine: Engine) -> None:
    """Check the runtime schema contract without DDL or data changes."""
    register_all_models(Base)
    with engine.connect() as conn:
        if engine.dialect.name == "mysql":
            _preflight_mysql(conn)
        insp = inspect(conn)
        tables = set(insp.get_table_names())
        missing = []
        for table in Base.metadata.tables.values():
            if table.name not in tables:
                missing.append(table.name)
                continue
            columns = {col["name"] for col in insp.get_columns(table.name)}
            missing.extend(f"{table.name}.{col.name}" for col in table.columns if col.name not in columns)
        if missing:
            raise RuntimeError(f"数据库结构缺少运行所需对象，请联系 DBA：{', '.join(missing[:20])}")
        if engine.dialect.name == "mysql" and "workbench_settings" in tables:
            ws_cols = {col["name"]: col for col in insp.get_columns("workbench_settings")}
            st_col = ws_cols.get("schedule_time")
            st_len = getattr(st_col["type"], "length", None) if st_col else None
            if st_len is not None and st_len < 64:
                logger.warning(
                    "数据库列长度偏小（非阻断，将兼容以单时刻模式运行）：workbench_settings.schedule_time "
                    "当前长度 %s，建议 DBA 扩展至 64（请执行 docs/mysql-migration-v3.sql 的 6b 段或 "
                    "ALTER TABLE workbench_settings MODIFY COLUMN schedule_time VARCHAR(64) NOT NULL DEFAULT '11:30,16:30'）",
                    st_len,
                )
        _validate_required_columns(conn, engine.dialect.name)


def _document_chain_key(document_type: str | None, document_key: str | None, policy_no: str | None) -> str | None:
    """Business chain key: (document_type, document_key); fallback policy_no for legacy rows."""
    dtype = str(document_type or "").strip() or "policy_contract"
    dkey = str(document_key or "").strip()
    if not dkey:
        dkey = str(policy_no or "").strip()
    if not dkey:
        return None
    return f"{dtype}\0{dkey}"


def _backfill_document_identity(conn) -> None:  # noqa: ANN001
    """Idempotently populate document_type and document_key for legacy verification_records rows."""
    conn.execute(
        text(
            "UPDATE verification_records "
            "SET document_type = 'policy_contract' "
            "WHERE document_type IS NULL OR document_type = ''"
        )
    )
    conn.execute(
        text(
            "UPDATE verification_records "
            "SET document_key = policy_no "
            "WHERE (document_key IS NULL OR document_key = '') AND policy_no IS NOT NULL AND policy_no != ''"
        )
    )


def _rewrite_round_chains(conn) -> None:  # noqa: ANN001
    """Always rebuild round_no / previous_record_id by (document_type, document_key)."""
    rows = conn.execute(
        text(
            "SELECT id, policy_no, document_type, document_key, round_no, previous_record_id "
            "FROM verification_records WHERE deleted_at IS NULL "
            "ORDER BY created_at ASC, id ASC"
        )
    ).fetchall()
    by_key: dict[str, list[str]] = {}
    for rid, policy_no, document_type, document_key, _round_no, _prev_id in rows:
        key = _document_chain_key(document_type, document_key, policy_no)
        if not key:
            continue
        by_key.setdefault(key, []).append(str(rid))

    for ids in by_key.values():
        prev_id: str | None = None
        for idx, rid in enumerate(ids, start=1):
            conn.execute(
                text(
                    "UPDATE verification_records "
                    "SET round_no = :round_no, previous_record_id = :prev_id "
                    "WHERE id = :rid"
                ),
                {"round_no": idx, "prev_id": prev_id, "rid": rid},
            )
            prev_id = rid


def _backfill_round_chains(conn) -> None:  # noqa: ANN001
    """Populate / correct round chains for legacy and previously mis-grouped rows."""
    _rewrite_round_chains(conn)


def ensure_schema(engine: Engine) -> None:
    # 导入后所有 ORM 表才注册到 Base.metadata。
    register_all_models(Base)

    Base.metadata.create_all(bind=engine)
    dialect = engine.dialect.name
    specs = _SQLITE_COLUMNS if dialect == "sqlite" else _MYSQL_COLUMNS
    with engine.begin() as conn:
        if dialect == "mysql":
            _preflight_mysql(conn)
        insp = inspect(conn)
        tables = set(insp.get_table_names())
        existing_by_table = {
            table: {col["name"] for col in insp.get_columns(table)}
            for table in tables
        }
        for table, column, ddl in specs:
            if table not in tables:
                continue
            existing = existing_by_table[table]
            if column in existing:
                continue
            sql = f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"
            logger.info("schema migrate: %s", sql)
            conn.execute(text(sql))
            existing.add(column)

        for table, index_name, column in REQUIRED_INDEXES:
            _create_index_if_missing(
                conn,
                dialect=dialect,
                table=table,
                index_name=index_name,
                column=column,
                unique=False,
            )
        _ensure_unique_indexes(conn, dialect)
        _backfill_json_defaults(conn)
        _backfill_user_emails(conn, dialect)
        if dialect == "mysql":
            _enforce_mysql_json_not_null(conn)
            if "workbench_settings" in set(inspect(conn).get_table_names()):
                ws_cols = {c["name"]: c for c in inspect(conn).get_columns("workbench_settings")}
                st_col = ws_cols.get("schedule_time")
                st_len = getattr(st_col["type"], "length", None) if st_col else None
                if st_len is not None and st_len < 64:
                    conn.execute(
                        text(
                            "ALTER TABLE workbench_settings "
                            "MODIFY COLUMN schedule_time VARCHAR(64) NOT NULL DEFAULT '11:30,16:30'"
                        )
                    )
        if "verification_records" in set(inspect(conn).get_table_names()):
            _backfill_document_identity(conn)
            _backfill_round_chains(conn)
        _ensure_schema_meta(conn, dialect)
        _validate_required_columns(conn, dialect)
        logger.info("schema migrate completed: release=%s dialect=%s", SCHEMA_RELEASE, dialect)

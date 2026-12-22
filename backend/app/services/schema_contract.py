"""Canonical schema contracts shared by ensure_schema, SQL docs, and structured diff tests."""

from __future__ import annotations

from typing import Any

from sqlalchemy import inspect
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase

JSON_NOT_NULL_COLUMNS: tuple[tuple[str, str], ...] = (
    ("batch_jobs", "config_json"),
    ("batch_job_findings", "position_json"),
    ("workbench_settings", "alerts_json"),
    ("workbench_settings", "llm_assist_json"),
    ("workbench_settings", "focus_fields"),
    ("pdf_compare_tasks", "reviews_json"),
    ("compare_tasks", "options_json"),
    ("compare_tasks", "reviews_json"),
    ("audit_logs", "detail"),
    ("verification_records", "stats"),
    ("verification_records", "vision_models_used"),
    ("verification_records", "checks_snapshot"),
    ("verification_records", "top_diffs_summary"),
)

JSON_NULLABLE_COLUMNS: tuple[tuple[str, str], ...] = (
    ("verification_records", "compare_diffs_snapshot"),
    ("verification_records", "v31_contract_json"),
    ("pdf_compare_tasks", "result_json"),
    ("compare_tasks", "unified_result_json"),
)

UNIQUE_INDEX_PREFLIGHT: tuple[tuple[str, str, str, bool], ...] = (
    ("batch_jobs", "ux_batch_jobs_idempotency", "idempotency_key", True),
    ("qingcloud_pdf_downloads", "ux_qingcloud_pdf_downloads_identity", "object_identity", False),
)


def _normalize_type_name(raw: str | None) -> str:
    name = (raw or "").upper()
    if (
        "VARCHAR" in name
        or "CHAR" in name
        or name in {"TEXT", "NVARCHAR", "STRING", "UNICODE", "UUID"}
    ):
        return "TEXT"
    if name in {"JSON", "JSONB"}:
        return "JSON"
    if name in {"DATETIME", "TIMESTAMP", "DATETIME_TIMEZONE"}:
        return "DATETIME"
    if name in {"TINYINT", "BOOLEAN", "BOOL"}:
        return "BOOL"
    if name in {"INT", "INTEGER", "BIGINT", "SMALLINT", "BIGINTEGER"}:
        return "BIGINT" if "BIG" in name else "INT"
    if name in {"FLOAT", "DOUBLE", "REAL", "NUMERIC", "DECIMAL"}:
        return "FLOAT"
    return name or "UNKNOWN"


def register_all_models(base: type[DeclarativeBase]) -> None:
    from app.models.audit import AuditLogRow  # noqa: F401
    from app.models.batch import (  # noqa: F401
        BatchJobEventRow,
        BatchJobFindingRow,
        BatchJobItemRow,
        BatchJobRow,
        QingcloudPdfDownloadRow,
    )
    from app.models.compare import CompareTaskRow  # noqa: F401
    from app.models.governance import IgnoreRuleRow  # noqa: F401
    from app.models.identity import ServiceAccountRow, SessionRow, UserRow  # noqa: F401
    from app.models.pdf_compare import PdfCompareTaskRow  # noqa: F401
    from app.models.reliability import (  # noqa: F401
        AiInvocationLogRow,
        DistributedLockRow,
        FileCleanupAuditRow,
        LegalHoldRow,
        NotificationOutboxRow,
        ReportPushLogRow,
    )
    from app.models.roadmap import RoadmapEntryRow  # noqa: F401
    from app.models.workbench_settings import WorkbenchSettingsRow  # noqa: F401

    _ = base


def diff_engine_against_orm(engine: Engine, base: type[DeclarativeBase]) -> list[str]:
    register_all_models(base)
    problems: list[str] = []
    insp = inspect(engine)
    db_tables = set(insp.get_table_names())

    for table_name, table in base.metadata.tables.items():
        if table_name not in db_tables:
            problems.append(f"missing table: {table_name}")
            continue

        db_cols = {c["name"]: c for c in insp.get_columns(table_name)}
        for col in table.columns:
            if col.name not in db_cols:
                problems.append(f"missing column: {table_name}.{col.name}")
                continue
            live = db_cols[col.name]
            if bool(col.nullable) != bool(live.get("nullable", True)):
                problems.append(
                    f"nullability mismatch: {table_name}.{col.name} "
                    f"orm={bool(col.nullable)} db={bool(live.get('nullable', True))}"
                )
            orm_type = _normalize_type_name(type(col.type).__name__)
            live_type = _normalize_type_name(str(live.get("type")))
            if orm_type != live_type and not {orm_type, live_type} <= {"JSON", "TEXT"}:
                if not (orm_type == "BOOL" and live_type == "INT"):
                    problems.append(
                        f"type mismatch: {table_name}.{col.name} orm={orm_type} db={live_type}"
                    )

        db_indexes = insp.get_indexes(table_name)
        db_index_names = {idx["name"] for idx in db_indexes if idx.get("name")}
        for idx in table.indexes:
            if idx.name and idx.name not in db_index_names:
                problems.append(f"missing index: {table_name}.{idx.name}")

        for col in table.columns:
            if not col.unique:
                continue
            matched = any(
                idx.get("unique") and (idx.get("column_names") or []) == [col.name]
                for idx in db_indexes
            ) or any(
                uc.get("column_names") == [col.name]
                for uc in insp.get_unique_constraints(table_name)
            )
            if not matched:
                problems.append(f"missing unique constraint/index: {table_name}.{col.name}")

        db_fks = {
            (
                tuple(fk.get("constrained_columns") or []),
                fk.get("referred_table"),
                tuple(fk.get("referred_columns") or []),
            )
            for fk in insp.get_foreign_keys(table_name)
        }
        for fk in table.foreign_key_constraints:
            constrained = tuple(col.name for col in fk.columns)
            remote_cols = tuple(elem.column.name for elem in fk.elements)
            remote_table = fk.elements[0].column.table.name if fk.elements else None
            if (constrained, remote_table, remote_cols) not in db_fks:
                problems.append(
                    f"missing foreign key: {table_name}.{','.join(constrained)} "
                    f"-> {remote_table}.{','.join(remote_cols)}"
                )

    return problems


def assert_json_nullability_contract(bind: Engine | Any) -> list[str]:
    problems: list[str] = []
    insp = inspect(bind)
    tables = set(insp.get_table_names())
    for table_name, column in JSON_NOT_NULL_COLUMNS:
        if table_name not in tables:
            continue
        cols = {c["name"]: c for c in insp.get_columns(table_name)}
        if column not in cols:
            problems.append(f"missing JSON column: {table_name}.{column}")
            continue
        if cols[column].get("nullable", True):
            problems.append(f"JSON should be NOT NULL: {table_name}.{column}")
    for table_name, column in JSON_NULLABLE_COLUMNS:
        if table_name not in tables:
            continue
        cols = {c["name"]: c for c in insp.get_columns(table_name)}
        if column not in cols:
            problems.append(f"missing JSON column: {table_name}.{column}")
            continue
        if not cols[column].get("nullable", True):
            problems.append(f"JSON should remain NULLABLE: {table_name}.{column}")
    return problems


def parse_mysql_create_nullability(schema_sql: str) -> dict[tuple[str, str], bool]:
    import re

    result: dict[tuple[str, str], bool] = {}
    table_blocks = re.finditer(
        r"CREATE TABLE IF NOT EXISTS\s+(\w+)\s*\((.*?)\)\s*ENGINE=",
        schema_sql,
        flags=re.IGNORECASE | re.DOTALL,
    )
    for match in table_blocks:
        table = match.group(1)
        body = match.group(2)
        for line in body.splitlines():
            raw = line.strip().rstrip(",")
            col_match = re.match(
                r"`?([a-zA-Z_][a-zA-Z0-9_]*)`?\s+[A-Z0-9(),\s]+",
                raw,
                flags=re.IGNORECASE,
            )
            if not col_match:
                continue
            col = col_match.group(1)
            if col.upper() in {"PRIMARY", "UNIQUE", "KEY", "CONSTRAINT", "INDEX", "FOREIGN"}:
                continue
            result[(table, col)] = "NOT NULL" not in raw.upper()
    return result


def summarize_diff(problems: list[str]) -> dict[str, Any]:
    return {"ok": not problems, "problem_count": len(problems), "problems": problems}


BASELINE_13_TABLES: tuple[str, ...] = (
    "users",
    "sessions",
    "verification_records",
    "audit_logs",
    "ignore_rules",
    "roadmap_entries",
    "workbench_settings",
    "pdf_compare_tasks",
    "batch_jobs",
    "batch_job_items",
    "batch_job_findings",
    "batch_job_events",
    "qingcloud_pdf_downloads",
)
VALID_S1_ROLES = frozenset({"viewer", "reviewer", "auditor", "admin"})


def validate_baseline_13_tables_and_role_mapping(engine: Engine) -> dict[str, Any]:
    """Preflight gate before Alembic 20261213_0003 stamp or post-0003 upgrade.

    Explicitly proves the 13 baseline tables exist (preventing 0003 empty anchor from
    masquerading as fresh-DB initialization) and audits legacy users.role values.
    """
    from sqlalchemy import text

    insp = inspect(engine)
    present = set(insp.get_table_names())
    missing_tables = [t for t in BASELINE_13_TABLES if t not in present]
    unmapped_roles: list[dict[str, Any]] = []
    if "users" in present:
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT username, role FROM users")).fetchall()
            for username, role in rows:
                norm = str(role or "").strip().lower()
                if norm not in VALID_S1_ROLES:
                    unmapped_roles.append(
                        {
                            "username": str(username),
                            "currentRole": str(role or ""),
                            "recommendedRole": "viewer",
                        }
                    )
    return {
        "ok": (not missing_tables) and (not unmapped_roles),
        "baselineTableCount": len(BASELINE_13_TABLES),
        "missingTables": missing_tables,
        "unmappedRoles": unmapped_roles,
    }

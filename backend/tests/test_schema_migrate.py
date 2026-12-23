from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.models.records import Base, VerificationRecordRow
from app.services.schema_migrate import ensure_schema


def test_ensure_schema_adds_source_columns_to_legacy_table(tmp_path):
    db = tmp_path / "legacy.db"
    engine = create_engine(f"sqlite+pysqlite:///{db.as_posix()}")
    # Simulate pre-migration table without source/batch_item_id.
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE verification_records (
                  id VARCHAR(32) PRIMARY KEY,
                  created_at DATETIME NOT NULL,
                  updated_at DATETIME NOT NULL,
                  policy_no VARCHAR(200) NOT NULL,
                  prt_no VARCHAR(200) NOT NULL DEFAULT '',
                  product_name VARCHAR(200) NOT NULL DEFAULT '',
                  applicant_name VARCHAR(200) NOT NULL DEFAULT '',
                  mode VARCHAR(32) NOT NULL,
                  xml_file_name VARCHAR(200) NOT NULL DEFAULT '',
                  old_pdf_file_name VARCHAR(200) NOT NULL DEFAULT '',
                  old_pdf_page_count INTEGER NOT NULL DEFAULT 0,
                  new_pdf_file_name VARCHAR(200) NOT NULL DEFAULT '',
                  new_pdf_page_count INTEGER NOT NULL DEFAULT 0,
                  verdict VARCHAR(32) NOT NULL,
                  reviewer VARCHAR(200) NOT NULL,
                  notes TEXT NOT NULL DEFAULT '',
                  stats JSON NOT NULL,
                  vision_models_used JSON NOT NULL,
                  checks_snapshot JSON NOT NULL,
                  top_diffs_summary JSON NOT NULL
                )
                """
            )
        )

    ensure_schema(engine)
    from sqlalchemy import inspect

    cols = {c["name"] for c in inspect(engine).get_columns("verification_records")}
    assert "source" in cols
    assert "batch_item_id" in cols

    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    with Session(engine) as session:
        session.add(
            VerificationRecordRow(
                id="VR-20261118-AAAAAA",
                created_at=now,
                updated_at=now,
                policy_no="PN1",
                mode="THREE_WAY_REAL",
                verdict="PASS",
                reviewer="t",
                source="MANUAL",
                stats={},
                vision_models_used=[],
                checks_snapshot=[],
                top_diffs_summary=[],
            )
        )
        session.commit()
        assert session.get(VerificationRecordRow, "VR-20261118-AAAAAA").source == "MANUAL"


def test_mysql_schema_and_migration_cover_all_orm_columns():
    from pathlib import Path

    from app.models.audit import AuditLogRow  # noqa: F401
    from app.models.batch import (  # noqa: F401
        BatchJobEventRow,
        BatchJobFindingRow,
        BatchJobItemRow,
        BatchJobRow,
        QingcloudPdfDownloadRow,
    )
    from app.models.governance import IgnoreRuleRow  # noqa: F401
    from app.models.identity import SessionRow, UserRow  # noqa: F401
    from app.models.pdf_compare import PdfCompareTaskRow  # noqa: F401
    from app.models.roadmap import RoadmapEntryRow  # noqa: F401
    from app.models.workbench_settings import WorkbenchSettingsRow  # noqa: F401

    root = Path(__file__).resolve().parents[2]
    schema_sql = (root / "docs" / "mysql-schema.sql").read_text(encoding="utf-8")
    migration_sql = (root / "docs" / "mysql-migration-v2.sql").read_text(encoding="utf-8")
    migration_v21_sql = (root / "docs" / "mysql-migration-v2.1-users-org-rbac.sql").read_text(encoding="utf-8")
    migration_v22_sql = (root / "docs" / "mysql-migration-v2.2-users-email-report-push.sql").read_text(encoding="utf-8")
    migration_v3_sql = (root / "docs" / "mysql-migration-v3.sql").read_text(encoding="utf-8")
    combined_migration_sql = "\n".join(
        (migration_sql, migration_v3_sql, migration_v21_sql, migration_v22_sql)
    )
    alembic_expand_sql = "\n".join(
        p.read_text(encoding="utf-8")
        for p in sorted((root / "backend" / "alembic" / "versions").glob("202612*.py"))
    )

    for table_name, table in Base.metadata.tables.items():
        in_baseline = (
            f"CREATE TABLE IF NOT EXISTS {table_name}" in schema_sql
            and f"CREATE TABLE IF NOT EXISTS {table_name}" in combined_migration_sql
        )
        in_alembic = f'"{table_name}"' in alembic_expand_sql or f"'{table_name}'" in alembic_expand_sql
        assert in_baseline or in_alembic, f"table {table_name} missing from baseline SQL and Alembic Expand"
        for col in table.columns:
            col_in_baseline = col.name in schema_sql and col.name in combined_migration_sql
            col_in_alembic = f'"{col.name}"' in alembic_expand_sql or f"'{col.name}'" in alembic_expand_sql
            assert col_in_baseline or col_in_alembic, (
                f"{table_name}.{col.name} missing from baseline SQL and Alembic Expand migrations"
            )
    assert "ix_verification_records_created_at" in schema_sql
    assert "ix_verification_records_deleted_created" in schema_sql
    assert "ix_verification_records_created_at" in migration_v3_sql
    assert "ix_verification_records_deleted_created" in migration_v3_sql



def test_baseline_13_tables_preflight_blocks_empty_db_and_flags_legacy_roles():
    from sqlalchemy import create_engine, text
    from app.services.schema_contract import validate_baseline_13_tables_and_role_mapping

    # 1. Empty DB must FAIL preflight (0003 empty anchor cannot replace baseline init)
    empty_engine = create_engine("sqlite+pysqlite:///:memory:")
    res_empty = validate_baseline_13_tables_and_role_mapping(empty_engine)
    assert res_empty["ok"] is False
    assert len(res_empty["missingTables"]) == 13

    # 2. Initialized DB with unknown legacy role must be flagged with conservative 'viewer' mapping
    engine = create_engine("sqlite+pysqlite:///:memory:")
    ensure_schema(engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (username, email, password_hash, role) "
                "VALUES ('legacy_u', 'legacy_u@ruiinsurance.com', 'h', 'operator')"
            )
        )
    res_role = validate_baseline_13_tables_and_role_mapping(engine)
    assert res_role["missingTables"] == []
    assert res_role["ok"] is False
    assert res_role["unmappedRoles"][0]["username"] == "legacy_u"
    assert res_role["unmappedRoles"][0]["recommendedRole"] == "viewer"


def test_legacy_users_email_backfill_and_unique_index_migration(tmp_path):
    """Verify ensure_schema safely adds email/org_name/is_active, backfills blank emails, and enforces unique email index."""
    from sqlalchemy import inspect

    db = tmp_path / "legacy_users.db"
    engine = create_engine(f"sqlite+pysqlite:///{db.as_posix()}")
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE users ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "username VARCHAR(80) NOT NULL UNIQUE, "
                "password_hash VARCHAR(200) NOT NULL, "
                "role VARCHAR(32) NOT NULL DEFAULT 'viewer')"
            )
        )
        conn.execute(
            text("INSERT INTO users (username, password_hash, role) VALUES ('alice', 'h1', 'reviewer')")
        )
        conn.execute(
            text("INSERT INTO users (username, password_hash, role) VALUES ('bob', 'h2', 'admin')")
        )

    ensure_schema(engine)
    cols = {c["name"] for c in inspect(engine).get_columns("users")}
    assert {"email", "org_name", "is_active"} <= cols
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT username, email, role, org_name, is_active FROM users ORDER BY id")).fetchall()
    assert rows == [
        ("alice", "alice@ruiinsurance.com", "reviewer", "总公司", 1),
        ("bob", "bob@ruiinsurance.com", "admin", "总公司", 1),
    ]
    idx_names = {idx["name"]: idx for idx in inspect(engine).get_indexes("users")}
    assert "ux_users_email" in idx_names and idx_names["ux_users_email"]["unique"]
    assert "ix_users_org_name" in idx_names
    engine.dispose()


def test_validate_deployed_schema_warns_on_short_mysql_schedule_time(monkeypatch, caplog):
    """Legacy MySQL workbench_settings.schedule_time VARCHAR(5) must log a DBA warning instead of blocking startup."""
    import logging
    from contextlib import contextmanager
    from types import SimpleNamespace

    from app.services import schema_migrate as sm

    engine = create_engine("sqlite+pysqlite:///:memory:")
    ensure_schema(engine)

    class _FakeInsp:
        def __init__(self, real):
            self._real = real

        def get_table_names(self):
            return self._real.get_table_names()

        def get_columns(self, table_name):
            cols = self._real.get_columns(table_name)
            if table_name == "workbench_settings":
                out = []
                for c in cols:
                    if c["name"] == "schedule_time":
                        c = dict(c)
                        c["type"] = SimpleNamespace(length=5)
                    out.append(c)
                return out
            return cols

        def get_indexes(self, table_name):
            return self._real.get_indexes(table_name)

    real_engine = engine

    class _FakeDialect:
        name = "mysql"

    class _FakeEngine:
        dialect = _FakeDialect()

        @contextmanager
        def connect(self):
            with real_engine.connect() as conn:
                yield conn

    from sqlalchemy import inspect as _real_inspect

    monkeypatch.setattr(sm, "_preflight_mysql", lambda _conn: None)
    monkeypatch.setattr(sm, "inspect", lambda conn: _FakeInsp(_real_inspect(conn)))

    with caplog.at_level(logging.WARNING, logger="app.services.schema_migrate"):
        sm.validate_deployed_schema(_FakeEngine())  # type: ignore[arg-type]
    assert any("workbench_settings.schedule_time" in rec.message for rec in caplog.records)
    engine.dispose()


def test_ensure_settings_survives_schedule_time_data_error(monkeypatch):
    """If legacy VARCHAR(5) triggers DataError(1406) during auto-upgrade, keep read paths alive."""
    from sqlalchemy.exc import DataError

    from app.core.config import Settings
    from app.models.workbench_settings import WorkbenchSettingsRow
    from app.services.workbench_settings import ensure_settings

    engine = create_engine("sqlite+pysqlite:///:memory:")
    ensure_schema(engine)
    settings = Settings(batch_cron="30 11,16 * * *", batch_schedule_interval_minutes=1440)

    from datetime import datetime, timezone

    with Session(engine) as session:
        session.add(
            WorkbenchSettingsRow(
                id="default",
                updated_at=datetime.now(timezone.utc),
                focus_fields=[],
                schedule_enabled=True,
                schedule_time="08:00",
                schedule_interval_minutes=60,
                scan_prefix="",
                old_source_mode="LOCAL_DIR",
                old_scan_prefix="",
                alerts_json={},
                llm_assist_json={},
                file_retention_days=7,
            )
        )
        session.commit()

    with Session(engine) as session:
        orig_flush = session.flush
        raised = {"done": False}

        def _failing_flush(*args, **kwargs):
            if not raised["done"] and any(
                getattr(obj, "schedule_time", None) == "11:30,16:30" for obj in session.dirty
            ):
                raised["done"] = True
                raise DataError("UPDATE ...", {}, Exception(1406, "Data too long for column 'schedule_time' at row 1"))
            return orig_flush(*args, **kwargs)

        monkeypatch.setattr(session, "flush", _failing_flush)
        row = ensure_settings(session, settings)
        assert row.schedule_time == "08:00"
        assert row.schedule_interval_minutes == 60
        assert raised["done"] is True
    engine.dispose()


def test_mysql_schema_sql_matches_orm_tables_columns_and_indexes():
    """Ensure docs/mysql-schema.sql stays aligned with ORM tables, columns, nullability, and indexes."""
    import re
    from pathlib import Path

    from app.models.records import Base
    from app.services.schema_contract import parse_mysql_create_nullability, register_all_models

    register_all_models(Base)
    sql_text = (Path(__file__).resolve().parents[2] / "docs" / "mysql-schema.sql").read_text(encoding="utf-8")
    sql_nulls = parse_mysql_create_nullability(sql_text)
    blocks = {
        m.group(1): m.group(2)
        for m in re.finditer(
            r"CREATE TABLE IF NOT EXISTS\s+(\w+)\s*\((.*?)\)\s*ENGINE=",
            sql_text,
            flags=re.IGNORECASE | re.DOTALL,
        )
    }

    missing_tables = sorted(set(Base.metadata.tables.keys()) - set(blocks.keys()))
    assert not missing_tables, f"Tables missing from mysql-schema.sql: {missing_tables}"

    missing_cols: list[str] = []
    null_mismatches: list[str] = []
    missing_indexes: list[str] = []
    for tname, table in sorted(Base.metadata.tables.items()):
        body = blocks[tname]
        for col in table.columns:
            key = (tname, col.name)
            if key not in sql_nulls:
                missing_cols.append(f"{tname}.{col.name}")
            elif bool(sql_nulls[key]) != bool(col.nullable):
                null_mismatches.append(f"{tname}.{col.name}: orm={col.nullable} sql={sql_nulls[key]}")
        for idx in table.indexes:
            if idx.name and not re.search(rf"\b{re.escape(idx.name)}\b", body):
                missing_indexes.append(f"{tname}.{idx.name}")

    assert not missing_cols, f"Columns missing from mysql-schema.sql: {missing_cols}"
    assert not null_mismatches, f"Nullability mismatch in mysql-schema.sql: {null_mismatches}"
    assert not missing_indexes, f"Indexes missing from mysql-schema.sql: {missing_indexes}"


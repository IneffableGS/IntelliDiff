#!/usr/bin/env python3
"""将本地 SQLite（.data/print_platform.db）中的历史业务数据幂等迁移至 MySQL 主库。

用法示例：
    backend\\.venv\\Scripts\\python.exe scripts/migrate_sqlite_to_mysql.py
    backend\\.venv\\Scripts\\python.exe scripts/migrate_sqlite_to_mysql.py --dry-run
    backend\\.venv\\Scripts\\python.exe scripts/migrate_sqlite_to_mysql.py --apply --on-conflict skip-existing
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from contextlib import closing
from tempfile import TemporaryDirectory
from pathlib import Path
from typing import Any, Literal

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.orm import Session, make_transient  # noqa: E402

from app.core.config import Settings  # noqa: E402
from app.main import create_engine_from_settings  # noqa: E402
from app.models.audit import AuditLogRow  # noqa: E402
from app.models.batch import (  # noqa: E402
    BatchJobEventRow,
    BatchJobFindingRow,
    BatchJobItemRow,
    BatchJobRow,
    QingcloudPdfDownloadRow,
)
from app.models.governance import IgnoreRuleRow  # noqa: E402
from app.models.identity import SessionRow, UserRow  # noqa: E402
from app.models.pdf_compare import PdfCompareTaskRow  # noqa: E402
from app.models.records import VerificationRecordRow  # noqa: E402
from app.models.roadmap import RoadmapEntryRow  # noqa: E402
from app.models.workbench_settings import WorkbenchSettingsRow  # noqa: E402
from app.services.schema_migrate import ensure_schema, validate_deployed_schema  # noqa: E402

ConflictMode = Literal["skip-existing", "overwrite", "fail-on-conflict"]

MIGRATION_MODELS: list[tuple[str, type[Any]]] = [
    ("users", UserRow),
    ("sessions", SessionRow),
    ("workbench_settings", WorkbenchSettingsRow),
    ("ignore_rules", IgnoreRuleRow),
    ("roadmap_entries", RoadmapEntryRow),
    ("pdf_compare_tasks", PdfCompareTaskRow),
    ("verification_records", VerificationRecordRow),
    ("batch_jobs", BatchJobRow),
    ("batch_job_items", BatchJobItemRow),
    ("batch_job_events", BatchJobEventRow),
    ("batch_job_findings", BatchJobFindingRow),
    ("qingcloud_pdf_downloads", QingcloudPdfDownloadRow),
    ("audit_logs", AuditLogRow),
]


def _mask_url(raw_url: str) -> str:
    try:
        return make_url(raw_url).render_as_string(hide_password=True)
    except Exception:
        return "<invalid-url>"


def _primary_key_names(model_cls: type[Any]) -> list[str]:
    return [col.name for col in model_cls.__table__.primary_key.columns]


def _row_pk_values(row: Any, pk_names: list[str]) -> tuple[Any, ...]:
    return tuple(getattr(row, name) for name in pk_names)


def migrate_sqlite_to_target(
    sqlite_path: Path,
    target_url: str,
    *,
    dry_run: bool = False,
    allow_non_mysql: bool = False,
    on_conflict: ConflictMode | None = None,
) -> dict[str, int] | dict[str, dict[str, int]]:
    """Return source counts by default, or detailed statistics with an explicit conflict policy."""
    if not sqlite_path.is_file():
        raise FileNotFoundError(f"未找到源 SQLite 数据库文件：{sqlite_path}")
    policy = on_conflict or "skip-existing"
    if policy not in {"skip-existing", "overwrite", "fail-on-conflict"}:
        raise ValueError("不支持的迁移冲突策略")
    if not dry_run and not allow_non_mysql and make_url(target_url).get_backend_name() != "mysql":
        raise ValueError("目标 DATABASE_URL 必须为 MySQL")

    src_uri = sqlite_path.resolve().as_uri() + "?mode=ro"
    stats: dict[str, dict[str, int]] = {}
    with closing(sqlite3.connect(src_uri, uri=True)) as source:
        if dry_run:
            source.execute("BEGIN")
            tables = {row[0] for row in source.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            for table_name, _ in MIGRATION_MODELS:
                count = source.execute(f'SELECT COUNT(*) FROM "{table_name}"').fetchone()[0] if table_name in tables else 0
                stats[table_name] = {"source": count, "inserted": 0, "updated": 0, "skipped": 0, "conflicts": 0}
        else:
            with TemporaryDirectory(prefix="ppf-migration-") as temporary:
                snapshot = Path(temporary) / "source.db"
                with closing(sqlite3.connect(snapshot)) as copy:
                    source.backup(copy)
                stats = _copy_snapshot(snapshot, target_url, policy)

    if on_conflict is None:
        return {table: values["source"] for table, values in stats.items()}
    return stats


def _copy_snapshot(
    snapshot: Path, target_url: str, policy: ConflictMode,
) -> dict[str, dict[str, int]]:
    src_engine = create_engine(f"sqlite+pysqlite:///{snapshot.as_posix()}")
    try:
        ensure_schema(src_engine)
        dst_engine = create_engine_from_settings(Settings(database_url=target_url))
        try:
            if dst_engine.dialect.name == "mysql":
                validate_deployed_schema(dst_engine)
            else:
                ensure_schema(dst_engine)
            stats = {}
            with Session(src_engine) as source, Session(dst_engine) as destination, destination.begin():
                for table_name, model_cls in MIGRATION_MODELS:
                    rows = list(source.scalars(select(model_cls)))
                    pk_names = _primary_key_names(model_cls)
                    keys = [getattr(model_cls, name) for name in pk_names]
                    existing_pks = {tuple(r) for r in destination.execute(select(*keys)).all()}
                    values = {"source": len(rows), "inserted": 0, "updated": 0, "skipped": 0, "conflicts": 0}
                    for row in rows:
                        exists = _row_pk_values(row, pk_names) in existing_pks
                        if exists and policy == "skip-existing":
                            values["skipped"] += 1
                            continue
                        if exists and policy == "fail-on-conflict":
                            raise RuntimeError(f"表 {table_name} 存在主键冲突，迁移事务已取消")
                        source.expunge(row)
                        make_transient(row)
                        destination.merge(row)
                        values["updated" if exists else "inserted"] += 1
                    destination.flush()
                    stats[table_name] = values
            return stats
        finally:
            dst_engine.dispose()
    finally:
        src_engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="将本地 SQLite 历史数据幂等迁移至 MySQL 主库")
    parser.add_argument(
        "--sqlite-path",
        default=str(REPO_ROOT / ".data" / "print_platform.db"),
        help="源 SQLite 文件路径（默认 .data/print_platform.db）",
    )
    parser.add_argument(
        "--mysql-url",
        default="",
        help="目标 MySQL URL（留空则读取 .env / Settings().database_url）",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="仅统计源 SQLite，各库均不写入（默认）")
    mode.add_argument("--apply", action="store_true", help="明确执行数据迁移，要求目标库已由 DBA 初始化")
    parser.add_argument(
        "--on-conflict",
        choices=["skip-existing", "overwrite", "fail-on-conflict"],
        default="skip-existing",
        help="主键冲突策略：skip-existing(默认跳过) / overwrite(合并覆盖) / fail-on-conflict(中止)",
    )
    args = parser.parse_args(argv)

    settings = Settings()
    target_url = (args.mysql_url or settings.database_url).strip()
    sqlite_path = Path(args.sqlite_path)

    print(f"源 SQLite：{sqlite_path}")
    print(f"目标主库 ：{_mask_url(target_url)}")
    print(f"冲突策略 ：{args.on_conflict}")
    stats = migrate_sqlite_to_target(
        sqlite_path,
        target_url,
        dry_run=not args.apply,
        on_conflict=args.on_conflict,  # type: ignore[arg-type]
    )
    total_source = sum(v["source"] for v in stats.values())
    mode_label = "迁移完成" if args.apply else "预览统计完成（未写入）"
    print(f"\n{mode_label}，源侧共 {total_source} 行：")
    for table_name, cnt in stats.items():
        print(
            f"  - {table_name:24s}: source={cnt['source']} "
            f"inserted={cnt['inserted']} updated={cnt['updated']} "
            f"skipped={cnt['skipped']} conflicts={cnt['conflicts']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

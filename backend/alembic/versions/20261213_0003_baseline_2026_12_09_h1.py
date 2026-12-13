"""Baseline bridge for historical 2026.12.09.h1 schema (M0 Supplement §3.1-3.3).

Revision ID is strictly 13 chars (`20261213_0003` <= VARCHAR(32)).
Online upgrade enforces a strict 13-table pre-check and refuses to silently
stamp an incomplete legacy database.
"""

from alembic import context, op
from sqlalchemy import inspect

revision = "20261213_0003"
down_revision = "20261116_0002"
branch_labels = None
depends_on = None

REQUIRED_BASELINE_TABLES = (
    "users",
    "sessions",
    "pdf_compare_tasks",
    "verification_records",
    "batch_jobs",
    "batch_job_items",
    "batch_job_findings",
    "batch_job_events",
    "qingcloud_pdf_downloads",
    "ignore_rules",
    "audit_logs",
    "roadmap_entries",
    "workbench_settings",
)


def upgrade() -> None:
    if context.is_offline_mode():
        # Offline --sql export: DBA executes pre-check SQL (M0-A) before stamping 20261213_0003.
        return
    bind = op.get_bind()
    existing = set(inspect(bind).get_table_names())
    missing = [t for t in REQUIRED_BASELINE_TABLES if t not in existing]
    if missing:
        raise RuntimeError(
            f"Alembic 20261213_0003 基线桥接阻断：缺失 {len(missing)} 张基线表（{', '.join(missing)}），"
            "请先完成 2026.12.09.h1 规范基线初始化或全量只读预检，禁止静默跳过！"
        )


def downgrade() -> None:
    # Expand-Contract: baseline bridge is a non-destructive anchor.
    pass

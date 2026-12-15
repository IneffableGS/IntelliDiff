"""Phase 1A Expand migration: unified `compare_tasks` table (ADR-0001).

Revision ID: 20261214_0008
Revises: 20261213_0007
Create Date: 2026-12-14
"""

from __future__ import annotations

from alembic import context, op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "20261214_0008"
down_revision = "20261213_0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not context.is_offline_mode():
        bind = op.get_bind()
        if "compare_tasks" in set(inspect(bind).get_table_names()):
            return
    op.create_table(
        "compare_tasks",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("source_table", sa.String(40), nullable=False, server_default="compare_tasks"),
        sa.Column("source_task_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("format_family", sa.String(32), nullable=False),
        sa.Column("engine_id", sa.String(64), nullable=False),
        sa.Column("engine_version", sa.String(64), nullable=False, server_default=""),
        sa.Column("compare_mode", sa.String(32), nullable=False, server_default="standard"),
        sa.Column("status", sa.String(32), nullable=False, server_default="queued"),
        sa.Column("verdict", sa.String(32), nullable=False, server_default="INCOMPLETE"),
        sa.Column("baseline_file_name", sa.String(300), nullable=False, server_default=""),
        sa.Column("target_file_name", sa.String(300), nullable=False, server_default=""),
        sa.Column("baseline_size", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("target_size", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("baseline_sha256", sa.String(64), nullable=False, server_default=""),
        sa.Column("target_sha256", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(200), nullable=False, server_default="system"),
        sa.Column("options_json", sa.JSON(), nullable=False),
        sa.Column("unified_result_json", sa.JSON(), nullable=True),
        sa.Column("reviews_json", sa.JSON(), nullable=False),
        # MySQL rejects DEFAULT on TEXT/BLOB/JSON (errno 1101); app-side default="" is enough.
        sa.Column("error_message", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_compare_tasks_format_family", "compare_tasks", ["format_family"])
    op.create_index("ix_compare_tasks_status", "compare_tasks", ["status"])
    op.create_index("ix_compare_tasks_source_ref", "compare_tasks", ["source_table", "source_task_id"])
    op.create_index("ix_compare_tasks_format_status", "compare_tasks", ["format_family", "status"])
    op.create_index("ix_compare_tasks_created_by_at", "compare_tasks", ["created_by", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_compare_tasks_created_by_at", table_name="compare_tasks")
    op.drop_index("ix_compare_tasks_format_status", table_name="compare_tasks")
    op.drop_index("ix_compare_tasks_source_ref", table_name="compare_tasks")
    op.drop_index("ix_compare_tasks_status", table_name="compare_tasks")
    op.drop_index("ix_compare_tasks_format_family", table_name="compare_tasks")
    op.drop_table("compare_tasks")

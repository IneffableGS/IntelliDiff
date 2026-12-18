"""L1 Expand migration: notification_outbox, ai_invocation_logs, legal_holds, and file_cleanup_audits.

Revision ID: 20261213_0007
Revises: 20261213_0006
Create Date: 2026-12-13
"""

from __future__ import annotations

from alembic import context, op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "20261213_0007"
down_revision = "20261213_0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    tables = None if context.is_offline_mode() else set(inspect(op.get_bind()).get_table_names())

    if tables is None or "notification_outbox" not in tables:
        op.create_table(
            "notification_outbox",
            sa.Column("id", sa.String(40), primary_key=True),
            sa.Column("idempotency_key", sa.String(160), nullable=False, unique=True),
            sa.Column("event_type", sa.String(64), nullable=False),
            sa.Column("target_type", sa.String(64), nullable=False, server_default=""),
            sa.Column("target_id", sa.String(128), nullable=False, server_default=""),
            sa.Column("message_id", sa.String(200), nullable=False),
            sa.Column("payload_json", sa.JSON(), nullable=False),
            sa.Column("status", sa.String(32), nullable=False, server_default="PENDING"),
            sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="5"),
            sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("lease_owner", sa.String(128), nullable=True),
            sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("delivery_uncertain_risk", sa.Boolean(), nullable=False, server_default=sa.false()),
            # MySQL rejects DEFAULT on TEXT/BLOB/JSON (errno 1101); app-side default="" is enough.
            sa.Column("last_error", sa.Text(), nullable=False),
            sa.Column("created_by", sa.String(200), nullable=False, server_default="system"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_notification_outbox_status_retry", "notification_outbox", ["status", "next_retry_at"])
        op.create_index("ix_notification_outbox_target_id", "notification_outbox", ["target_id"])

    if tables is None or "ai_invocation_logs" not in tables:
        op.create_table(
            "ai_invocation_logs",
            sa.Column("id", sa.String(40), primary_key=True),
            sa.Column("trace_id", sa.String(64), nullable=False),
            sa.Column("task_id", sa.String(64), nullable=True),
            sa.Column("stage", sa.String(64), nullable=False),
            sa.Column("model", sa.String(128), nullable=False, server_default=""),
            sa.Column("status", sa.String(32), nullable=False),
            sa.Column("elapsed_ms", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("prompt_tokens", sa.Integer(), nullable=True),
            sa.Column("completion_tokens", sa.Integer(), nullable=True),
            sa.Column("total_tokens", sa.Integer(), nullable=True),
            sa.Column("summary_json", sa.JSON(), nullable=False),
            sa.Column("operator", sa.String(200), nullable=False, server_default="system"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_ai_invocation_logs_trace_id", "ai_invocation_logs", ["trace_id"])
        op.create_index("ix_ai_invocation_logs_task_id", "ai_invocation_logs", ["task_id"])
        op.create_index("ix_ai_invocation_logs_created_at", "ai_invocation_logs", ["created_at"])

    if tables is None or "legal_holds" not in tables:
        op.create_table(
            "legal_holds",
            sa.Column("id", sa.String(40), primary_key=True),
            sa.Column("target_type", sa.String(64), nullable=False),
            sa.Column("target_id", sa.String(128), nullable=False),
            sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
            # MySQL rejects DEFAULT on TEXT/BLOB/JSON (errno 1101); app-side default="" is enough.
            sa.Column("reason", sa.Text(), nullable=False),
            sa.Column("created_by", sa.String(200), nullable=False),
            sa.Column("released_by", sa.String(200), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_legal_holds_target_active", "legal_holds", ["target_type", "target_id", "active"])

    if tables is None or "file_cleanup_audits" not in tables:
        op.create_table(
            "file_cleanup_audits",
            sa.Column("id", sa.String(40), primary_key=True),
            sa.Column("dry_run", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("operator", sa.String(200), nullable=False),
            sa.Column("category", sa.String(64), nullable=False, server_default="all"),
            sa.Column("retention_days", sa.Integer(), nullable=True),
            sa.Column("candidate_count", sa.Integer(), nullable=False, default=0, server_default="0"),
            sa.Column("deleted_count", sa.Integer(), nullable=False, default=0, server_default="0"),
            sa.Column("blocked_by_hold_count", sa.Integer(), nullable=False, default=0, server_default="0"),
            sa.Column("blocked_by_ref_count", sa.Integer(), nullable=False, default=0, server_default="0"),
            sa.Column("blocked_by_active_count", sa.Integer(), nullable=False, default=0, server_default="0"),
            sa.Column("detail_json", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_file_cleanup_audits_created_at", "file_cleanup_audits", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_file_cleanup_audits_created_at", table_name="file_cleanup_audits")
    op.drop_table("file_cleanup_audits")
    op.drop_index("ix_legal_holds_target_active", table_name="legal_holds")
    op.drop_table("legal_holds")
    op.drop_index("ix_ai_invocation_logs_created_at", table_name="ai_invocation_logs")
    op.drop_index("ix_ai_invocation_logs_task_id", table_name="ai_invocation_logs")
    op.drop_index("ix_ai_invocation_logs_trace_id", table_name="ai_invocation_logs")
    op.drop_table("ai_invocation_logs")
    op.drop_index("ix_notification_outbox_target_id", table_name="notification_outbox")
    op.drop_index("ix_notification_outbox_status_retry", table_name="notification_outbox")
    op.drop_table("notification_outbox")

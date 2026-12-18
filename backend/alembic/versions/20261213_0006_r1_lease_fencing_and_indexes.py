"""R1 Expand migration: distributed lease/fencing columns, distributed_locks table, and verification_records concurrency indexes.

Revision ID: 20261213_0006
Revises: 20261213_0005
Create Date: 2026-12-13
"""

from __future__ import annotations

from alembic import context, op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "20261213_0006"
down_revision = "20261213_0005"
branch_labels = None
depends_on = None


def _add_col_if_missing(table: str, col: sa.Column, existing: set[str] | None) -> None:
    if existing is None or col.name not in existing:
        op.add_column(table, col)


def _create_idx_if_missing(name: str, table: str, cols: list[str], existing: set[str] | None) -> None:
    if existing is None or name not in existing:
        op.create_index(name, table, cols)


def upgrade() -> None:
    offline = context.is_offline_mode()
    insp = None if offline else inspect(op.get_bind())
    tables = set(insp.get_table_names()) if insp is not None else None

    def _cols(t: str) -> set[str] | None:
        if insp is None or tables is None or t not in tables:
            return None
        return {c["name"] for c in insp.get_columns(t)}

    def _idxs(t: str) -> set[str] | None:
        if insp is None or tables is None or t not in tables:
            return None
        return {i["name"] for i in insp.get_indexes(t) if i.get("name")}

    # 1. pdf_compare_tasks distributed lease & fencing columns
    pct_cols = _cols("pdf_compare_tasks")
    pct_idxs = _idxs("pdf_compare_tasks")
    _add_col_if_missing("pdf_compare_tasks", sa.Column("worker_instance_id", sa.String(128), nullable=True), pct_cols)
    _add_col_if_missing("pdf_compare_tasks", sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True), pct_cols)
    _add_col_if_missing("pdf_compare_tasks", sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True), pct_cols)
    _add_col_if_missing(
        "pdf_compare_tasks",
        sa.Column("fencing_token", sa.Integer(), nullable=False, server_default="0"),
        pct_cols,
    )
    _add_col_if_missing("pdf_compare_tasks", sa.Column("cancel_requested_at", sa.DateTime(timezone=True), nullable=True), pct_cols)
    _add_col_if_missing("pdf_compare_tasks", sa.Column("active_artifact_ref", sa.String(512), nullable=True), pct_cols)
    _create_idx_if_missing("ix_pdf_compare_tasks_worker_instance_id", "pdf_compare_tasks", ["worker_instance_id"], pct_idxs)
    _create_idx_if_missing("ix_pdf_compare_tasks_lease_expires_at", "pdf_compare_tasks", ["lease_expires_at"], pct_idxs)

    # 2. batch_jobs distributed lease & fencing columns
    bj_cols = _cols("batch_jobs")
    bj_idxs = _idxs("batch_jobs")
    _add_col_if_missing("batch_jobs", sa.Column("worker_instance_id", sa.String(128), nullable=True), bj_cols)
    _add_col_if_missing("batch_jobs", sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True), bj_cols)
    _add_col_if_missing("batch_jobs", sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True), bj_cols)
    _add_col_if_missing(
        "batch_jobs",
        sa.Column("fencing_token", sa.Integer(), nullable=False, server_default="0"),
        bj_cols,
    )
    _add_col_if_missing("batch_jobs", sa.Column("cancel_requested_at", sa.DateTime(timezone=True), nullable=True), bj_cols)
    _create_idx_if_missing("ix_batch_jobs_worker_instance_id", "batch_jobs", ["worker_instance_id"], bj_idxs)
    _create_idx_if_missing("ix_batch_jobs_lease_expires_at", "batch_jobs", ["lease_expires_at"], bj_idxs)

    # 3. distributed_locks table for multi-replica scheduler deduplication
    if tables is None or "distributed_locks" not in tables:
        op.create_table(
            "distributed_locks",
            sa.Column("lock_name", sa.String(128), primary_key=True),
            sa.Column("owner_instance_id", sa.String(128), nullable=False),
            sa.Column("fencing_token", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_distributed_locks_lease_expires_at", "distributed_locks", ["lease_expires_at"])

    # 4. verification_records composite index for archive pagination & round_no concurrency
    vr_idxs = _idxs("verification_records")
    _create_idx_if_missing(
        "ix_verification_records_doc_round",
        "verification_records",
        ["document_type", "document_key", "round_no"],
        vr_idxs,
    )


def downgrade() -> None:
    op.drop_index("ix_verification_records_doc_round", table_name="verification_records")
    op.drop_index("ix_distributed_locks_lease_expires_at", table_name="distributed_locks")
    op.drop_table("distributed_locks")

    op.drop_index("ix_batch_jobs_lease_expires_at", table_name="batch_jobs")
    op.drop_index("ix_batch_jobs_worker_instance_id", table_name="batch_jobs")
    op.drop_column("batch_jobs", "cancel_requested_at")
    op.drop_column("batch_jobs", "fencing_token")
    op.drop_column("batch_jobs", "heartbeat_at")
    op.drop_column("batch_jobs", "lease_expires_at")
    op.drop_column("batch_jobs", "worker_instance_id")

    op.drop_index("ix_pdf_compare_tasks_lease_expires_at", table_name="pdf_compare_tasks")
    op.drop_index("ix_pdf_compare_tasks_worker_instance_id", table_name="pdf_compare_tasks")
    op.drop_column("pdf_compare_tasks", "active_artifact_ref")
    op.drop_column("pdf_compare_tasks", "cancel_requested_at")
    op.drop_column("pdf_compare_tasks", "fencing_token")
    op.drop_column("pdf_compare_tasks", "heartbeat_at")
    op.drop_column("pdf_compare_tasks", "lease_expires_at")
    op.drop_column("pdf_compare_tasks", "worker_instance_id")

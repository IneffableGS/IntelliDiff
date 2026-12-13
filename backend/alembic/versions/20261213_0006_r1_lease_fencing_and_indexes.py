"""R1 Expand migration: distributed lease/fencing columns, distributed_locks table, and verification_records concurrency indexes.

Revision ID: 20261213_0006
Revises: 20261213_0005
Create Date: 2026-12-13
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20261213_0006"
down_revision = "20261213_0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. pdf_compare_tasks distributed lease & fencing columns
    op.add_column("pdf_compare_tasks", sa.Column("worker_instance_id", sa.String(128), nullable=True))
    op.add_column("pdf_compare_tasks", sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("pdf_compare_tasks", sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "pdf_compare_tasks",
        sa.Column("fencing_token", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("pdf_compare_tasks", sa.Column("cancel_requested_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("pdf_compare_tasks", sa.Column("active_artifact_ref", sa.String(512), nullable=True))
    op.create_index("ix_pdf_compare_tasks_worker_instance_id", "pdf_compare_tasks", ["worker_instance_id"])
    op.create_index("ix_pdf_compare_tasks_lease_expires_at", "pdf_compare_tasks", ["lease_expires_at"])

    # 2. batch_jobs distributed lease & fencing columns
    op.add_column("batch_jobs", sa.Column("worker_instance_id", sa.String(128), nullable=True))
    op.add_column("batch_jobs", sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("batch_jobs", sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "batch_jobs",
        sa.Column("fencing_token", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("batch_jobs", sa.Column("cancel_requested_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_batch_jobs_worker_instance_id", "batch_jobs", ["worker_instance_id"])
    op.create_index("ix_batch_jobs_lease_expires_at", "batch_jobs", ["lease_expires_at"])

    # 3. distributed_locks table for multi-replica scheduler deduplication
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
    op.create_index(
        "ix_verification_records_doc_round",
        "verification_records",
        ["document_type", "document_key", "round_no"],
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

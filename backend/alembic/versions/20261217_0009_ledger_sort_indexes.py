"""Add verification_records sort indexes to prevent MySQL 8.0 errno 1038 (Out of sort memory).

Revision ID: 20261217_0009
Revises: 20261214_0008
Create Date: 2026-12-17
"""

from __future__ import annotations

from alembic import context, op
from sqlalchemy import inspect

revision = "20261217_0009"
down_revision = "20261214_0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    existing: set[str] | None = None
    if not context.is_offline_mode():
        bind = op.get_bind()
        insp = inspect(bind)
        if "verification_records" not in set(insp.get_table_names()):
            return
        existing = {idx["name"] for idx in insp.get_indexes("verification_records") if idx.get("name")}

    if existing is None or "ix_verification_records_created_at" not in existing:
        op.create_index(
            "ix_verification_records_created_at",
            "verification_records",
            ["created_at"],
        )
    if existing is None or "ix_verification_records_deleted_created" not in existing:
        op.create_index(
            "ix_verification_records_deleted_created",
            "verification_records",
            ["deleted_at", "created_at"],
        )


def downgrade() -> None:
    existing: set[str] | None = None
    if not context.is_offline_mode():
        bind = op.get_bind()
        insp = inspect(bind)
        if "verification_records" not in set(insp.get_table_names()):
            return
        existing = {idx["name"] for idx in insp.get_indexes("verification_records") if idx.get("name")}

    if existing is None or "ix_verification_records_deleted_created" in existing:
        op.drop_index("ix_verification_records_deleted_created", table_name="verification_records")
    if existing is None or "ix_verification_records_created_at" in existing:
        op.drop_index("ix_verification_records_created_at", table_name="verification_records")

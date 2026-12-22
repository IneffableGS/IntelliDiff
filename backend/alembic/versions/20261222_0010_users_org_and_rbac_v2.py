"""Add users.org_name, users.is_active and align 4-role RBAC (admin/reviewer/auditor/viewer).

Revision ID: 20261222_0010
Revises: 20261217_0009
Create Date: 2026-12-22
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy import inspect, text

revision = "20261222_0010"
down_revision = "20261217_0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    existing_cols: set[str] | None = None
    existing_idx: set[str] | None = None
    if not context.is_offline_mode():
        bind = op.get_bind()
        insp = inspect(bind)
        if "users" not in set(insp.get_table_names()):
            return
        existing_cols = {c["name"] for c in insp.get_columns("users")}
        existing_idx = {idx["name"] for idx in insp.get_indexes("users") if idx.get("name")}

    if existing_cols is None or "org_name" not in existing_cols:
        op.add_column(
            "users",
            sa.Column(
                "org_name",
                sa.String(length=120),
                nullable=False,
                server_default="总公司",
                comment="所属单位（总公司/分公司）",
            ),
        )
    if existing_cols is None or "is_active" not in existing_cols:
        op.add_column(
            "users",
            sa.Column(
                "is_active",
                sa.Boolean(),
                nullable=False,
                server_default=text("1"),
                comment="账号启用状态",
            ),
        )
    if existing_idx is None or "ix_users_org_name" not in existing_idx:
        op.create_index("ix_users_org_name", "users", ["org_name"])

    if not context.is_offline_mode():
        if op.get_bind().dialect.name == "mysql":
            op.execute(
                text(
                    "ALTER TABLE users "
                    "MODIFY COLUMN username VARCHAR(80) NOT NULL COMMENT '登录账号', "
                    "MODIFY COLUMN password_hash VARCHAR(200) NOT NULL COMMENT '密码哈希', "
                    "MODIFY COLUMN role VARCHAR(32) NOT NULL DEFAULT 'viewer' COMMENT '角色（admin/reviewer/auditor/viewer）', "
                    "COMMENT = '系统账号（含所属单位与 4 角色 RBAC）'"
                )
            )
        # Idempotent backfill only: never re-escalate an intentionally demoted/disabled account on rerun
        op.execute(
            text(
                "UPDATE users SET org_name = '总公司' "
                "WHERE org_name IS NULL OR org_name = ''"
            )
        )
        op.execute(
            text(
                "UPDATE users SET role = 'admin', is_active = 1 "
                "WHERE username = 'linbowen' "
                "AND NOT EXISTS (SELECT 1 FROM (SELECT id FROM users WHERE role = 'admin' AND is_active = 1) AS active_admins)"
            )
        )


def downgrade() -> None:
    existing_cols: set[str] | None = None
    existing_idx: set[str] | None = None
    if not context.is_offline_mode():
        bind = op.get_bind()
        insp = inspect(bind)
        if "users" not in set(insp.get_table_names()):
            return
        existing_cols = {c["name"] for c in insp.get_columns("users")}
        existing_idx = {idx["name"] for idx in insp.get_indexes("users") if idx.get("name")}

    if existing_idx is None or "ix_users_org_name" in existing_idx:
        op.drop_index("ix_users_org_name", table_name="users")
    if existing_cols is None or "is_active" in existing_cols:
        op.drop_column("users", "is_active")
    if existing_cols is None or "org_name" in existing_cols:
        op.drop_column("users", "org_name")

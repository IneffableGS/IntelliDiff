"""Add mandatory unique users.email (linbowen -> linbowen@ruiinsurance.com) and report_push_logs table.

Revision ID: 20261222_0011
Revises: 20261222_0010
Create Date: 2026-12-22
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy import inspect, text

revision = "20261222_0011"
down_revision = "20261222_0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    existing_tables: set[str] | None = None
    existing_user_cols: set[str] | None = None
    existing_user_idx: set[str] | None = None
    dialect_name = "mysql"

    if not context.is_offline_mode():
        bind = op.get_bind()
        dialect_name = bind.dialect.name
        insp = inspect(bind)
        existing_tables = set(insp.get_table_names())
        if "users" in existing_tables:
            existing_user_cols = {c["name"] for c in insp.get_columns("users")}
            existing_user_idx = {idx["name"] for idx in insp.get_indexes("users") if idx.get("name")}

    if existing_tables is None or "users" in existing_tables:
        if existing_user_cols is None or "email" not in existing_user_cols:
            op.add_column(
                "users",
                sa.Column(
                    "email",
                    sa.String(length=200),
                    nullable=False,
                    server_default="",
                    comment="绑定邮箱",
                ),
            )
        if not context.is_offline_mode():
            op.execute(
                text(
                    "UPDATE users SET email = 'linbowen@ruiinsurance.com', role = 'admin', org_name = '总公司', is_active = 1 "
                    "WHERE username = 'linbowen'"
                )
            )
            if dialect_name == "sqlite":
                op.execute(
                    text(
                        "UPDATE users SET email = lower(username) || '@ruiinsurance.com' "
                        "WHERE email IS NULL OR email = ''"
                    )
                )
            else:
                op.execute(
                    text(
                        "UPDATE users SET email = CONCAT(LOWER(username), '@ruiinsurance.com') "
                        "WHERE email IS NULL OR email = ''"
                    )
                )
                op.execute(
                    text(
                        "ALTER TABLE users "
                        "MODIFY COLUMN email VARCHAR(200) NOT NULL COMMENT '绑定邮箱', "
                        "COMMENT = '系统账号（含绑定邮箱、所属单位与 4 角色 RBAC）'"
                    )
                )
        if existing_user_idx is None or "ux_users_email" not in existing_user_idx:
            op.create_index("ux_users_email", "users", ["email"], unique=True)

    if existing_tables is None or "report_push_logs" not in existing_tables:
        op.create_table(
            "report_push_logs",
            sa.Column("id", sa.String(length=40), primary_key=True, comment="推送记录 ID"),
            sa.Column("report_type", sa.String(length=32), nullable=False, comment="报告类型（verification_record/batch_job）"),
            sa.Column("report_ids_json", sa.JSON(), nullable=False, comment="推送的报告 ID 列表"),
            sa.Column("report_titles_json", sa.JSON(), nullable=False, comment="推送的报告标题/保单号快照"),
            sa.Column("target_roles_json", sa.JSON(), nullable=False, comment="选择推送的目标角色列表"),
            sa.Column("target_usernames_json", sa.JSON(), nullable=False, comment="选择推送的目标账号列表"),
            sa.Column("resolved_recipients_json", sa.JSON(), nullable=False, comment="解析去重后的实际收件人明细"),
            sa.Column("report_format", sa.String(length=24), nullable=False, server_default="html", comment="附件格式（html/markdown/json/summary）"),
            sa.Column("subject", sa.String(length=300), nullable=False, server_default="", comment="推送邮件主题"),
            sa.Column("note", sa.Text(), nullable=False, comment="推送附言"),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="SENT", comment="推送状态（SENT/FAILED）"),
            sa.Column("error_message", sa.Text(), nullable=False, comment="失败原因"),
            sa.Column("operator", sa.String(length=120), nullable=False, comment="推送操作人账号"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, comment="推送时间"),
            comment="对比报告推送记录（支持按人员/角色选择推送）",
        )
        op.create_index("ix_report_push_logs_report_type", "report_push_logs", ["report_type"])
        op.create_index("ix_report_push_logs_status", "report_push_logs", ["status"])
        op.create_index("ix_report_push_logs_operator", "report_push_logs", ["operator"])
        op.create_index("ix_report_push_logs_created_at", "report_push_logs", ["created_at"])


def downgrade() -> None:
    existing_tables: set[str] | None = None
    existing_user_cols: set[str] | None = None
    existing_user_idx: set[str] | None = None
    if not context.is_offline_mode():
        bind = op.get_bind()
        insp = inspect(bind)
        existing_tables = set(insp.get_table_names())
        if "users" in existing_tables:
            existing_user_cols = {c["name"] for c in insp.get_columns("users")}
            existing_user_idx = {idx["name"] for idx in insp.get_indexes("users") if idx.get("name")}

    if existing_tables is None or "report_push_logs" in existing_tables:
        op.drop_table("report_push_logs")
    if existing_user_idx is None or "ux_users_email" in existing_user_idx:
        op.drop_index("ux_users_email", table_name="users")
    if existing_user_cols is None or "email" in existing_user_cols:
        op.drop_column("users", "email")

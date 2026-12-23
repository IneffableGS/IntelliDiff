"""Phase 1 (R1 + L1) ORM models: distributed locks, transactional notification outbox, AI observability logs, legal holds, cleanup audits & report push logs."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.records import Base


class DistributedLockRow(Base):
    """R1 distributed scheduler/governance lock with fencing token."""

    __tablename__ = "distributed_locks"

    lock_name: Mapped[str] = mapped_column(String(128), primary_key=True)
    owner_instance_id: Mapped[str] = mapped_column(String(128), nullable=False)
    fencing_token: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    lease_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class NotificationOutboxRow(Base):
    """L1 transactional notification outbox (at-least-once SMTP delivery with idempotency key & stable Message-ID)."""

    __tablename__ = "notification_outbox"
    __table_args__ = (
        Index("ix_notification_outbox_status_retry", "status", "next_retry_at"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False, unique=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    target_type: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    target_id: Mapped[str] = mapped_column(String(128), nullable=False, default="", index=True)
    message_id: Mapped[str] = mapped_column(String(200), nullable=False)
    payload_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lease_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    delivery_uncertain_risk: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(200), nullable=False, default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AiInvocationLogRow(Base):
    """L1 persistent AI observability summary, status, token usage, and stage timing."""

    __tablename__ = "ai_invocation_logs"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    stage: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    model: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    elapsed_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completion_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    summary_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    operator: Mapped[str] = mapped_column(String(200), nullable=False, default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)


class LegalHoldRow(Base):
    """L1 Legal Hold protection records (default off; authorized enable/release with audit)."""

    __tablename__ = "legal_holds"
    __table_args__ = (
        Index("ix_legal_holds_target_active", "target_type", "target_id", "active"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    target_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target_id: Mapped[str] = mapped_column(String(128), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(200), nullable=False)
    released_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FileCleanupAuditRow(Base):
    """L1 append-only file lifecycle cleanup & dry-run audit trail."""

    __tablename__ = "file_cleanup_audits"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    dry_run: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    operator: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False, default="all")
    retention_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    candidate_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    deleted_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    blocked_by_hold_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    blocked_by_ref_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    blocked_by_active_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    detail_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)


class ReportPushLogRow(Base):
    """Selective comparison report push history (push chosen reports to selected users and/or roles)."""

    __tablename__ = "report_push_logs"
    __table_args__ = {"comment": "对比报告推送记录（支持按人员/角色选择推送）"}

    id: Mapped[str] = mapped_column(String(40), primary_key=True, comment="推送记录 ID")
    report_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        index=True,
        comment="报告类型（verification_record/batch_job）",
    )
    report_ids_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list, comment="推送的报告 ID 列表")
    report_titles_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list, comment="推送的报告标题/保单号快照")
    target_roles_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list, comment="选择推送的目标角色列表")
    target_usernames_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list, comment="选择推送的目标账号列表")
    resolved_recipients_json: Mapped[list] = mapped_column(
        JSON,
        nullable=False,
        default=list,
        comment="解析去重后的实际收件人明细",
    )
    report_format: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default="html",
        comment="附件格式（html/json/none，兼容旧值 summary）",
    )
    subject: Mapped[str] = mapped_column(String(300), nullable=False, default="", comment="推送邮件主题")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="", comment="推送附言")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="SENT", index=True, comment="推送状态（SENT/FAILED）")
    error_message: Mapped[str] = mapped_column(Text, nullable=False, default="", comment="失败原因")
    operator: Mapped[str] = mapped_column(String(120), nullable=False, index=True, comment="推送操作人账号")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True, comment="推送时间")

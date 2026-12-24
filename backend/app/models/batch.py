from datetime import datetime

from sqlalchemy import JSON, BigInteger, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.records import Base

RULES_VERSION = "batch-audit-2"
EXEC_VERSION = "1.0.0"


class BatchJobRow(Base):
    __tablename__ = "batch_jobs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    trigger: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    s3_prefix: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    total_items: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    success_items: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_items: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    job_type: Mapped[str] = mapped_column(String(64), nullable=False, default="CONTRACT_COMPARE")
    actor: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="QINGCLOUD")
    pending_items: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    running_items: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped_items: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    interrupted_items: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    diff_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    issue_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rules_version: Mapped[str] = mapped_column(String(64), nullable=False, default=RULES_VERSION)
    exec_version: Mapped[str] = mapped_column(String(64), nullable=False, default=EXEC_VERSION)
    config_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True)
    # Track R1 / ADR-05 distributed lease & fencing columns
    worker_instance_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fencing_token: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BatchJobItemRow(Base):
    __tablename__ = "batch_job_items"
    __table_args__ = (
        Index("ix_batch_job_items_record_id", "verification_record_id"),
        Index("ix_batch_job_items_qc_identity", "qingcloud_object_identity"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("batch_jobs.id"), nullable=False, index=True)
    policy_no: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    s3_uri: Mapped[str] = mapped_column(String(1024), nullable=False, default="")
    xml_key: Mapped[str] = mapped_column(String(1024), nullable=False, default="")
    old_pdf_key: Mapped[str] = mapped_column(String(1024), nullable=False, default="")
    new_pdf_key: Mapped[str] = mapped_column(String(1024), nullable=False, default="")
    mode: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    verification_record_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    compare_task_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    error_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    contract_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    contract_version: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    old_pdf_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    new_pdf_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    old_sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    new_sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    old_page_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    new_page_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    diff_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    issue_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    blocker_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    major_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    minor_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="none")
    skip_reason: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    outcome: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    old_source_kind: Mapped[str] = mapped_column(String(16), nullable=False, default="LOCAL")
    new_source_kind: Mapped[str] = mapped_column(String(16), nullable=False, default="S3")
    new_pdf_url: Mapped[str] = mapped_column(String(2048), nullable=False, default="")
    new_pdf_local_path: Mapped[str] = mapped_column(String(1024), nullable=False, default="")
    oracle_match_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    download_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    download_http_status: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    pairing_state: Mapped[str] = mapped_column(String(32), nullable=False, default="PAIRED", index=True)
    repaired_by_job_id: Mapped[str | None] = mapped_column(String(32), nullable=True, default=None)
    source_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    qingcloud_object_identity: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    qingcloud_local_path: Mapped[str] = mapped_column(String(1024), nullable=False, default="")
    qingcloud_reused: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class QingcloudPdfDownloadRow(Base):
    """青云对象存储电子保单下载去重与本地缓存台账（按对象标识 bucket|key|etag|size 严格去重）。"""

    __tablename__ = "qingcloud_pdf_downloads"
    __table_args__ = (
        Index("ix_qingcloud_pdf_downloads_key_hash", "object_key_hash"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    object_identity: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    bucket: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    object_key: Mapped[str] = mapped_column(String(1024), nullable=False)
    object_key_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    etag: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    last_modified: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    file_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    policy_no: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    scan_date: Mapped[str] = mapped_column(String(10), nullable=False, default="", index=True)
    local_path: Mapped[str] = mapped_column(String(1024), nullable=False, default="")
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    page_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="DOWNLOADED", index=True)
    first_job_id: Mapped[str | None] = mapped_column(String(32), nullable=True, default=None)
    last_job_id: Mapped[str | None] = mapped_column(String(32), nullable=True, default=None)
    error_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    downloaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)


class BatchJobEventRow(Base):
    __tablename__ = "batch_job_events"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("batch_jobs.id"), nullable=False, index=True)
    item_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    level: Mapped[str] = mapped_column(String(16), nullable=False, default="info")
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    message: Mapped[str] = mapped_column(String(500), nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False, default="")


class BatchJobFindingRow(Base):
    __tablename__ = "batch_job_findings"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("batch_jobs.id"), nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(ForeignKey("batch_job_items.id"), nullable=False, index=True)
    verification_record_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    compare_diff_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    field_key: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    field_label: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    section: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    old_value: Mapped[str] = mapped_column(Text, nullable=False, default="")
    new_value: Mapped[str] = mapped_column(Text, nullable=False, default="")
    xml_value: Mapped[str] = mapped_column(Text, nullable=False, default="")
    diff_type: Mapped[str] = mapped_column(String(32), nullable=False, default="modified")
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="major")
    old_page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    new_page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    position_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    is_rule_exception: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    needs_review: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    basis: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")

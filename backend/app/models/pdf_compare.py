from datetime import datetime

from sqlalchemy import JSON, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.records import Base


class PdfCompareTaskRow(Base):
    """基准文档与目标文档双版比对任务。原件落在本地目录，结果 JSON 落在主库。"""

    __tablename__ = "pdf_compare_tasks"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    verdict: Mapped[str] = mapped_column(String(32), nullable=False, default="无法判定")
    old_file_name: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    new_file_name: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    old_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    new_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    old_sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    new_sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    old_path: Mapped[str] = mapped_column(String(1024), nullable=False, default="")
    new_path: Mapped[str] = mapped_column(String(1024), nullable=False, default="")
    error_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    result_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    reviews_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    # Track R1 / ADR-05 distributed lease & fencing columns
    worker_instance_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fencing_token: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    active_artifact_ref: Mapped[str | None] = mapped_column(String(512), nullable=True)

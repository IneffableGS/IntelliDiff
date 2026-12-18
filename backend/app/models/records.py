from datetime import datetime

from sqlalchemy import Index, JSON, DateTime, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class VerificationRecordRow(Base):
    __tablename__ = "verification_records"
    __table_args__ = (
        Index("ix_verification_records_deleted_created", "deleted_at", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    policy_no: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    document_type: Mapped[str] = mapped_column(
        String(64), nullable=False, default="policy_contract", index=True
    )
    document_key: Mapped[str] = mapped_column(
        String(255), nullable=False, default="", index=True
    )
    prt_no: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    product_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    applicant_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    mode: Mapped[str] = mapped_column(String(32), nullable=False)
    xml_file_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    old_pdf_file_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    old_pdf_page_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    new_pdf_file_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    new_pdf_page_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    verdict: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    reviewer: Mapped[str] = mapped_column(String(200), nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="MANUAL")
    batch_item_id: Mapped[str | None] = mapped_column(String(32), nullable=True, default=None)
    verify_engine: Mapped[str] = mapped_column(
        String(32), nullable=False, default="rule_fallback"
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None, index=True
    )
    deleted_by: Mapped[str | None] = mapped_column(String(200), nullable=True, default=None)
    round_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    previous_record_id: Mapped[str | None] = mapped_column(
        String(32), nullable=True, default=None, index=True
    )
    compare_task_id: Mapped[str | None] = mapped_column(String(32), nullable=True, default=None)
    compare_diffs_snapshot: Mapped[list | None] = mapped_column(JSON, nullable=True, default=list)
    stats: Mapped[dict] = mapped_column(JSON, nullable=False)
    vision_models_used: Mapped[list] = mapped_column(JSON, nullable=False)
    checks_snapshot: Mapped[list] = mapped_column(JSON, nullable=False)
    top_diffs_summary: Mapped[list] = mapped_column(JSON, nullable=False)
    v31_contract_json: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=None)

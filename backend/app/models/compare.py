"""Unified Multi-Format Comparison Task ORM Model (`compare_tasks`, ADR-0001).

Single-source-of-truth ownership rule:
- For PDF tasks: `pdf_compare_tasks` remains the sole authoritative table for
  heavy result JSON, review decisions, and execution leases. `compare_tasks`
  stores only lightweight routing/ownership metadata (`source_table="pdf_compare_tasks"`,
  `source_task_id="PC-..."`) with `unified_result_json=NULL` (ZERO dual heavy writes).
- For future native Phase 2-3 engines: `compare_tasks` is the sole authoritative
  table (`source_table="compare_tasks"`, `source_task_id=id`).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.records import Base


class CompareTaskRow(Base):
    """Unified multi-format comparison task registry & native task table."""

    __tablename__ = "compare_tasks"
    __table_args__ = (
        Index("ix_compare_tasks_source_ref", "source_table", "source_task_id"),
        Index("ix_compare_tasks_source_created", "source_table", "created_at"),
        Index("ix_compare_tasks_format_status", "format_family", "status"),
        Index("ix_compare_tasks_created_by_at", "created_by", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    source_table: Mapped[str] = mapped_column(String(40), nullable=False, default="compare_tasks")
    source_task_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    format_family: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    engine_id: Mapped[str] = mapped_column(String(64), nullable=False)
    engine_version: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    compare_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="standard")
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True, default="queued")
    verdict: Mapped[str] = mapped_column(String(32), nullable=False, default="INCOMPLETE")
    baseline_file_name: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    target_file_name: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    baseline_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    target_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    baseline_sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    target_sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(200), nullable=False, default="system")
    options_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    # NULL for delegated PDF tasks (single-source-of-truth in pdf_compare_tasks)
    unified_result_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    reviews_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    error_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.records import Base


class WorkbenchSettingsRow(Base):
    __tablename__ = "workbench_settings"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    focus_fields: Mapped[list] = mapped_column(JSON, nullable=False)
    schedule_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    schedule_time: Mapped[str] = mapped_column(String(64), nullable=False, default="11:30,16:30")
    schedule_interval_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=1440)
    scan_prefix: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    old_source_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="LOCAL_DIR")
    old_scan_prefix: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    alerts_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    llm_assist_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    file_retention_days: Mapped[int] = mapped_column(Integer, nullable=False, default=7)

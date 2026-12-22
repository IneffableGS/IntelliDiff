"""Cross-stack duration consistency tests (pdf_compare_store, batch_report, report_export)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app.services.batch_report import _resolve_duration_ms
from app.services.pdf_compare_store import _compute_task_duration_ms, _iso_utc
from app.services.report_export import _format_duration_ms


def test_report_export_format_duration_matches_frontend_ssot() -> None:
    assert _format_duration_ms(None) == "—"
    assert _format_duration_ms(0) == "—"
    assert _format_duration_ms(-5) == "—"
    assert _format_duration_ms(420) == "420ms"
    assert _format_duration_ms(2_350) == "2.4s"
    assert _format_duration_ms(119_600) == "2m 0s"
    assert _format_duration_ms(125_000) == "2m 5s"
    assert _format_duration_ms(3_792_000) == "1h 3m 12s"


def test_pdf_compare_store_duration_and_utc_iso() -> None:
    t0 = datetime(2026, 12, 23, 1, 0, 0)  # naive UTC as returned by SQLite
    t1 = t0 + timedelta(seconds=12, milliseconds=400)

    assert _iso_utc(t0) == "2026-12-23T01:00:00Z"
    assert _iso_utc(None) is None

    running_row = SimpleNamespace(status="running", created_at=t0, finished_at=None)
    assert _compute_task_duration_ms(running_row) is None

    done_row = SimpleNamespace(status="succeeded", created_at=t0, finished_at=t1)
    assert _compute_task_duration_ms(done_row) == 12_400

    failed_row = SimpleNamespace(status="failed", created_at=t0, finished_at=t1)
    assert _compute_task_duration_ms(failed_row) == 12_400

    cancelled_row = SimpleNamespace(status="cancelled", created_at=t0, finished_at=t1)
    assert _compute_task_duration_ms(cancelled_row) == 12_400


def test_batch_report_resolve_duration_ms_handles_running_and_terminal_fallback() -> None:
    t0 = datetime(2026, 12, 23, 1, 0, 0, tzinfo=timezone.utc)
    t1 = t0 + timedelta(seconds=95)

    assert _resolve_duration_ms(0, t0, None, "RUNNING") == 0
    assert _resolve_duration_ms(5000, t0, None, "PENDING") == 0
    assert _resolve_duration_ms(0, t0, t1, "COMPLETED") == 95_000
    assert _resolve_duration_ms(0, t0, t1, "FAILED") == 95_000
    assert _resolve_duration_ms(0, t0, t1, "CANCELLED") == 95_000
    assert _resolve_duration_ms(88_500, t0, t1, "COMPLETED") == 88_500

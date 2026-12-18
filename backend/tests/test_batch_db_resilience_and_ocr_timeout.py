from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.main import create_app
from app.models.batch import BatchJobRow
from app.services.batch_audit import recover_stale_running_jobs
from app.services.batch_runner import (
    _format_timeout_diagnostics,
    compute_effective_batch_item_timeout,
)
from app.services.execution_governance import (
    GranularTimeoutPolicy,
    ProgressStallTracker,
    build_timeout_policy_from_settings,
    parse_ocr_progress_counts,
)


# ---------------------------------------------------------------------------
# Issue 1: Batch trigger & polling DB lock contention / transient 503 resilience
# ---------------------------------------------------------------------------
def test_recover_stale_running_jobs_is_lock_free_when_no_stale_rows(tmp_path):
    """GET /batch/jobs polls must not issue FOR UPDATE locks when no stale jobs exist."""
    settings = Settings(database_url=f"sqlite+pysqlite:///{tmp_path / 'stale.db'}")
    app = create_app(settings)
    with TestClient(app):
        engine = app.state.engine
        now = datetime.now(timezone.utc)
        with Session(engine) as session:
            session.add(
                BatchJobRow(
                    id="BJ-FRESH-1",
                    created_at=now,
                    updated_at=now,
                    started_at=now,
                    trigger="MANUAL",
                    status="RUNNING",
                    s3_prefix="print-verify/inbound/new-pdf/",
                    total_items=0,
                    success_items=0,
                    failed_items=0,
                    error_summary="",
                )
            )
            session.commit()

        executed_sql: list[str] = []

        @event.listens_for(engine, "before_cursor_execute")
        def _capture_sql(_conn, _cursor, statement, _params, _ctx, _execmany):
            executed_sql.append(str(statement))

        try:
            with Session(engine) as session:
                assert recover_stale_running_jobs(session, stale_minutes=120) == 0
        finally:
            event.remove(engine, "before_cursor_execute", _capture_sql)

        assert len(executed_sql) == 1
        assert "FOR UPDATE" not in executed_sql[0].upper()

        # Stale row is still recovered accurately when updated_at < cutoff.
        with Session(engine) as session:
            row = session.get(BatchJobRow, "BJ-FRESH-1")
            assert row is not None
            row.updated_at = now - timedelta(minutes=180)
            session.commit()

        with Session(engine) as session:
            assert recover_stale_running_jobs(session, stale_minutes=120) == 1
            row = session.get(BatchJobRow, "BJ-FRESH-1")
            assert row is not None
            assert row.status == "INTERRUPTED"


def test_batch_list_endpoint_survives_transient_stale_recovery_db_error(tmp_path, monkeypatch):
    """GET /api/v1/batch/jobs must not return 503 if opportunistic stale-job cleanup hits a transient lock."""
    from app.api.v1 import batch as batch_api

    settings = Settings(database_url=f"sqlite+pysqlite:///{tmp_path / 'list_resilience.db'}")
    app = create_app(settings)

    def _boom(_session, _stale_minutes):
        raise OperationalError("SELECT ... FOR UPDATE", {}, Exception("Lock wait timeout exceeded"))

    monkeypatch.setattr(batch_api, "recover_stale_running_jobs", _boom)

    with TestClient(app) as client:
        resp = client.get("/api/v1/batch/jobs")
        assert resp.status_code == 200
        body = resp.json()
        assert body["data"]["jobs"] == []


def test_post_batch_job_succeeds_even_if_post_spawn_audit_commit_fails(tmp_path, monkeypatch):
    """Once run_batch persists and starts the job, a transient audit-log DB error must not return 503."""
    from app.api.v1 import batch as batch_api

    settings = Settings(database_url=f"sqlite+pysqlite:///{tmp_path / 'post_resilience.db'}")
    app = create_app(settings)

    def _fake_run_batch(session, _storage, _settings, **_kwargs):
        now = datetime.now(timezone.utc)
        job = BatchJobRow(
            id="BJ-RESILIENT-1",
            created_at=now,
            updated_at=now,
            started_at=now,
            trigger="MANUAL",
            status="RUNNING",
            s3_prefix="print-verify/inbound/new-pdf/",
            total_items=0,
            success_items=0,
            failed_items=0,
            error_summary="",
            config_json={},
        )
        session.add(job)
        session.commit()
        return job

    def _boom_audit(*_args, **_kwargs):
        raise OperationalError("INSERT INTO audit_logs", {}, Exception("database is locked"))

    monkeypatch.setattr(batch_api, "run_batch", _fake_run_batch)
    monkeypatch.setattr(batch_api, "record_audit_log", _boom_audit)

    with TestClient(app) as client:
        resp = client.post("/api/v1/batch/jobs", json={"async": True})
        assert resp.status_code == 200
        assert resp.json()["data"]["job"]["id"] == "BJ-RESILIENT-1"


# ---------------------------------------------------------------------------
# Issue 2: OCR stage timeout & dynamic budget for 52-page and 80+ page PDFs
# ---------------------------------------------------------------------------
def test_parse_ocr_progress_counts():
    assert parse_ocr_progress_counts("ocr", "正在执行 OCR 与二维码识别（39/57 页）...") == (39, 57)
    assert parse_ocr_progress_counts("ocr_qr", "正在执行OCR与二维码识别(120/160页)...") == (120, 160)
    assert parse_ocr_progress_counts("visual", "正在执行视觉比对（39/57 页）...") == (0, 0)
    assert parse_ocr_progress_counts("ocr", "无页数消息") == (0, 0)


def test_52_page_57_ocr_page_regression_does_not_hit_stage_timeout():
    """Exact production incident: 52 pages, 57 OCR pages, 246.7s elapsed at 39/57 pages must NOT time out."""
    settings = Settings(database_url="sqlite+pysqlite:///:memory:")
    policy = build_timeout_policy_from_settings(settings, task_kind="batch")

    t0 = 1000.0
    tracker = ProgressStallTracker(started_mono=t0)
    tracker.observe(
        {
            "stage": "ocr",
            "message": "正在执行 OCR 与二维码识别（0/57 页）...",
            "percent": 15,
            "oldPages": 52,
            "newPages": 52,
            "progressSeq": 1,
        },
        now_mono=t0 + 5.0,
    )
    assert tracker.max_pages == 52
    assert tracker.scan_pages == 57

    # Simulate steady progress: 39 pages completed over 246.7s (~6.3s per page)
    tracker.observe(
        {
            "stage": "ocr",
            "message": "正在执行 OCR 与二维码识别（39/57 页）...",
            "percent": 54,
            "oldPages": 52,
            "newPages": 52,
            "progressSeq": 40,
        },
        now_mono=t0 + 251.7,
    )
    assert tracker.last_completed_units == 39
    assert tracker.check_timeout(policy, now_mono=t0 + 251.7) is None

    # Even at 57/57 pages (~365s total in OCR), still well within stage and task budget.
    tracker.observe(
        {
            "stage": "ocr",
            "message": "正在执行 OCR 与二维码识别（57/57 页）...",
            "percent": 72,
            "oldPages": 52,
            "newPages": 52,
            "progressSeq": 58,
        },
        now_mono=t0 + 370.0,
    )
    assert tracker.check_timeout(policy, now_mono=t0 + 370.0) is None


def test_80_plus_page_pdf_scales_budget_and_still_catches_real_stalls():
    """80-page and 100-page PDFs with 160-200 OCR pages get sufficient budget while hung workers still fail fast."""
    settings = Settings(database_url="sqlite+pysqlite:///:memory:")
    policy = build_timeout_policy_from_settings(settings, task_kind="batch")

    assert policy.hard_cap_timeout_seconds >= 2400.0
    assert policy.per_scan_page_seconds >= 8.0

    # 80-page full scanned pair (160 OCR pages): 1050s of steady OCR progress (~6.5s/page) must NOT time out.
    t0 = 2000.0
    tracker = ProgressStallTracker(started_mono=t0)
    tracker.observe(
        {
            "stage": "ocr",
            "message": "正在执行 OCR 与二维码识别（1/160 页）...",
            "percent": 15,
            "oldPages": 80,
            "newPages": 80,
            "progressSeq": 1,
        },
        now_mono=t0 + 6.0,
    )
    tracker.observe(
        {
            "stage": "ocr",
            "message": "正在执行 OCR 与二维码识别（150/160 页）...",
            "percent": 68,
            "oldPages": 80,
            "newPages": 80,
            "progressSeq": 150,
        },
        now_mono=t0 + 1050.0,
    )
    assert tracker.check_timeout(policy, now_mono=t0 + 1050.0) is None

    # Moving to `match` after 1080s of OCR must stay within dynamic budget (sticky scan_pages).
    tracker.observe(
        {
            "stage": "match",
            "message": "正在执行全局页面序列对齐...",
            "percent": 68,
            "oldPages": 80,
            "newPages": 80,
            "progressSeq": 161,
        },
        now_mono=t0 + 1080.0,
    )
    assert tracker.check_timeout(policy, now_mono=t0 + 1080.0) is None

    # Effective batch item timeout also scales with scan_pages for 80+ page PDFs.
    eff = compute_effective_batch_item_timeout(
        settings.batch_item_timeout_seconds,
        max_pages=80,
        per_extra_page_seconds=settings.batch_item_timeout_per_extra_page_seconds,
        max_timeout_seconds=settings.batch_item_timeout_max_seconds,
        scan_pages=160,
        per_scan_page_seconds=settings.batch_item_timeout_per_scan_page_seconds,
    )
    assert eff >= 1800

    # Meanwhile, a truly hung worker with zero progress for >120s is still caught immediately.
    stalled = ProgressStallTracker(started_mono=t0)
    stalled.observe(
        {
            "stage": "ocr",
            "message": "正在执行 OCR 与二维码识别（10/160 页）...",
            "percent": 18,
            "oldPages": 80,
            "newPages": 80,
            "progressSeq": 10,
        },
        now_mono=t0 + 60.0,
    )
    hit = stalled.check_timeout(policy, now_mono=t0 + 185.0)
    assert hit is not None
    assert hit[0] == "progress_stall_timeout"


def test_format_timeout_diagnostics_does_not_duplicate_stage_timeout_prefix():
    headline, _detail = _format_timeout_diagnostics(
        base_timeout=480,
        effective_timeout=702,
        elapsed_sec=705.0,
        progress_snap={
            "stage": "ocr",
            "message": "正在执行 OCR 与二维码识别（39/57 页）...",
            "percent": 54,
            "oldPageCount": 52,
            "newPageCount": 52,
        },
        subprocess_mode=True,
        timeout_kind="stage_timeout",
        timeout_reason="单阶段执行超时（阶段 ocr 耗时 705.0s > 702s，页数=52，OCR页数=57）",
    )
    assert headline.count("单阶段执行超时") == 1
    assert "OCR页数=57" in headline


# ---------------------------------------------------------------------------
# Manual "立即执行跑批" force-rerun vs scheduled incremental dedup
# ---------------------------------------------------------------------------
def test_manual_time_window_batch_forces_full_rerun_while_preserving_history_and_schedule_dedup(
    tmp_path,
):
    """Manual time-window trigger must re-compare all policies without skipping, preserve independent
    historical records, and keep scheduled batch incremental deduplication unchanged."""
    import pymupdf
    from app.models.records import VerificationRecordRow
    from app.services.batch_runner import run_batch
    from app.services.s3_client import DiskS3Storage

    def _make_pdf(text: str) -> bytes:
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text((72, 72), text)
        data = doc.tobytes()
        doc.close()
        return data

    s3_root = tmp_path / "s3"
    vendor_dir = tmp_path / "vendor_pdf"
    vendor_dir.mkdir(parents=True, exist_ok=True)
    storage = DiskS3Storage(root_dir=s3_root, prefix="pdf-verify/")

    old_pdf_bytes = _make_pdf("Policy P2026121701 Amount 10000")
    new_pdf_bytes = _make_pdf("Policy P2026121701 Amount 10000")
    storage.upload_bytes(
        "print-verify/inbound/new-pdf/2026/12/17/P2026121701.pdf",
        old_pdf_bytes,
        "application/pdf",
    )
    (vendor_dir / "P2026121701.pdf").write_bytes(new_pdf_bytes)

    settings = Settings(
        database_url=f"sqlite+pysqlite:///{tmp_path / 'manual_rerun.db'}",
        batch_pipeline_mode="qingcloud_local",
        vendor_pdf_dir=str(vendor_dir),
        s3_qingcloud_scan_root="print-verify/inbound/new-pdf/",
        s3_qingcloud_date_layout="day",
        batch_concurrency=1,
        batch_executor_mode="thread",
    )
    app = create_app(settings)
    app.state.s3_storage = storage

    with TestClient(app) as client:
        # 1st manual trigger with time window
        r1 = client.post(
            "/api/v1/batch/jobs",
            json={
                "async": False,
                "businessDate": "2026-12-17",
                "startTime": "00:00",
                "endTime": "24:00",
            },
        )
        assert r1.status_code == 200, r1.text
        job1 = r1.json()["data"]["job"]
        assert job1["configJson"]["force"] is True
        assert job1["configJson"]["unchangedSkippedCount"] == 0
        assert len(job1["items"]) == 1
        assert job1["items"][0]["status"] == "SUCCESS"
        rec1_id = job1["items"][0]["verificationRecordId"]
        assert rec1_id

        # 2nd manual trigger on identical unchanged files MUST re-run (0 skipped) and create an independent record
        r2 = client.post(
            "/api/v1/batch/jobs",
            json={
                "async": False,
                "force": True,
                "businessDate": "2026-12-17",
                "startTime": "00:00",
                "endTime": "24:00",
            },
        )
        assert r2.status_code == 200, r2.text
        job2 = r2.json()["data"]["job"]
        assert job2["id"] != job1["id"]
        assert job2["configJson"]["force"] is True
        assert job2["configJson"]["unchangedSkippedCount"] == 0
        assert len(job2["items"]) == 1
        assert job2["items"][0]["status"] == "SUCCESS"
        rec2_id = job2["items"][0]["verificationRecordId"]
        assert rec2_id and rec2_id != rec1_id

        # Both historical records remain intact and independently queryable
        with Session(app.state.engine) as session:
            assert session.get(VerificationRecordRow, rec1_id) is not None
            assert session.get(VerificationRecordRow, rec2_id) is not None

            # 3rd run as SCHEDULED batch keeps incremental deduplication unchanged
            sched_job = run_batch(
                session,
                storage,
                settings,
                trigger="SCHEDULE",
                prefix="2026/12/17",
                wait_for_completion=True,
                force=False,
            )
            assert sched_job.config_json["force"] is False
            assert sched_job.config_json["unchangedSkippedCount"] == 1
            assert sched_job.total_items == 0

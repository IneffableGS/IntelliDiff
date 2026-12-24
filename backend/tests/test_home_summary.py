"""Tests for GET /api/v1/home/summary aggregation, RBAC isolation, Beijing timezone,
deduplication parity, cache isolation, and zero sensitive path/secret leakage.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.models.audit import AuditLogRow
from app.models.batch import BatchJobRow
from app.models.compare import CompareTaskRow
from app.models.pdf_compare import PdfCompareTaskRow
from app.models.records import VerificationRecordRow
from app.services.auth import create_user, reset_login_rate_limiter
from app.services.home_summary import reset_home_summary_cache
from app.services.rbac_policy import CSRF_COOKIE_NAME, CSRF_HEADER_NAME

_CST = timezone(timedelta(hours=8))


def _make_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("AUTH_ENFORCE_RBAC", "1")
    reset_login_rate_limiter()
    reset_home_summary_cache()
    db_path = tmp_path / "home_test.db"
    settings = Settings(
        database_url=f"sqlite+pysqlite:///{db_path.as_posix()}",
        bootstrap_admin_username="admin_home",
        bootstrap_admin_password="StrongPassword!2026",
        vendor_pdf_dir="/secret/server/vendor_pdfs",
        batch_schedule_enabled=False,
    )
    return create_app(settings)


def _login(client: TestClient, username: str, password: str) -> str:
    r = client.post(
        "/api/v1/sessions",
        json={"username": username, "password": password},
    )
    assert r.status_code in (200, 201), r.text
    return client.cookies.get(CSRF_COOKIE_NAME) or ""


def _make_record(
    rec_id: str,
    *,
    policy_no: str,
    verdict: str,
    created_at: datetime,
    round_no: int = 1,
    source: str = "MANUAL",
    product_name: str = "瑞众测试产品",
) -> VerificationRecordRow:
    return VerificationRecordRow(
        id=rec_id,
        created_at=created_at,
        updated_at=created_at,
        policy_no=policy_no,
        document_type="policy_contract",
        document_key=policy_no,
        product_name=product_name,
        mode="THREE_WAY_REAL",
        verdict=verdict,
        reviewer="tester",
        source=source,
        round_no=round_no,
        stats={},
        vision_models_used=[],
        checks_snapshot=[],
        top_diffs_summary=[],
    )


def test_home_summary_anonymous_denied_and_seed_consistency(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    app = _make_app(tmp_path, monkeypatch)

    with TestClient(app) as client:
        # Anonymous must be 401
        r_anon = client.get("/api/v1/home/summary")
        assert r_anon.status_code == 401

        now_utc = datetime.now(timezone.utc)
        now_cst = now_utc.astimezone(_CST)
        today_start_utc = datetime(now_cst.year, now_cst.month, now_cst.day, 0, 0, 0, tzinfo=_CST).astimezone(timezone.utc)
        yesterday_late_utc = today_start_utc - timedelta(minutes=2)
        today_early_utc = today_start_utc + timedelta(minutes=2)

        with app.state.session_factory() as s:
            # Create one user per non-admin role
            create_user(s, username="viewer_u", password="Password!1234", role="viewer", email="viewer@ruiinsurance.com")
            create_user(s, username="reviewer_u", password="Password!1234", role="reviewer", email="reviewer@ruiinsurance.com")
            create_user(s, username="auditor_u", password="Password!1234", role="auditor", email="auditor@ruiinsurance.com")

            # Yesterday late record (Beijing time yesterday, MUST NOT count in completedToday)
            s.add(_make_record("VR-20261223-AAAA", policy_no="POL-YEST-1", verdict="PASS", created_at=yesterday_late_utc))

            # Today deduplicated record: POL-TODAY-1 has 2 rounds (round 2 PASS supersedes round 1 REVIEW_REQUIRED)
            s.add(_make_record("VR-20261224-0001", policy_no="POL-TODAY-1", verdict="REVIEW_REQUIRED", created_at=today_early_utc, round_no=1))
            s.add(_make_record("VR-20261224-0002", policy_no="POL-TODAY-1", verdict="PASS", created_at=today_early_utc + timedelta(minutes=5), round_no=2))

            # Today FAIL record (should appear in pendingActions & actionInbox)
            s.add(_make_record("VR-20261224-0003", policy_no="POL-TODAY-2", verdict="FAIL", created_at=today_early_utc + timedelta(minutes=10), round_no=1))

            # Batch jobs: 1 running, 1 failed, 1 completed today
            s.add(
                BatchJobRow(
                    id="BJ-RUN001",
                    created_at=now_utc - timedelta(minutes=3),
                    updated_at=now_utc,
                    started_at=now_utc - timedelta(minutes=2),
                    trigger="MANUAL",
                    status="RUNNING",
                    total_items=10,
                    success_items=4,
                    running_items=1,
                    pending_items=5,
                    progress=40,
                    config_json={},
                )
            )
            s.add(
                BatchJobRow(
                    id="BJ-FAIL01",
                    created_at=now_utc - timedelta(hours=1),
                    updated_at=now_utc - timedelta(minutes=30),
                    started_at=now_utc - timedelta(hours=1),
                    finished_at=now_utc - timedelta(minutes=30),
                    trigger="MANUAL",
                    status="FAILED",
                    total_items=3,
                    failed_items=3,
                    error_summary="连接超时",
                    config_json={},
                )
            )

            # PDF compare task (running) + delegated compare_task stub (MUST NOT double-count!)
            s.add(
                PdfCompareTaskRow(
                    id="PC-11223344",
                    created_at=now_utc - timedelta(seconds=20),
                    updated_at=now_utc,
                    status="RUNNING",
                    verdict="无法判定",
                    old_file_name="base.pdf",
                    new_file_name="target.pdf",
                    old_path="/secret/server/vendor_pdfs/base.pdf",
                    new_path="/secret/server/vendor_pdfs/target.pdf",
                )
            )
            s.add(
                CompareTaskRow(
                    id="CT-DELEG-1",
                    source_table="pdf_compare_tasks",
                    source_task_id="PC-11223344",
                    format_family="pdf",
                    engine_id="pdf_v31",
                    status="running",
                    verdict="INCOMPLETE",
                    created_at=now_utc - timedelta(seconds=20),
                    updated_at=now_utc,
                )
            )
            # Native non-PDF compare task (failed — SHOULD count in exceptionsAndFailures)
            s.add(
                CompareTaskRow(
                    id="CT-TEXT-1",
                    source_table="compare_tasks",
                    source_task_id="CT-TEXT-1",
                    format_family="text",
                    engine_id="text_v1",
                    status="failed",
                    verdict="INCOMPLETE",
                    baseline_file_name="a.txt",
                    target_file_name="b.txt",
                    created_at=now_utc - timedelta(minutes=10),
                    updated_at=now_utc - timedelta(minutes=9),
                    finished_at=now_utc - timedelta(minutes=9),
                    error_message="编码解析失败",
                )
            )
            # Today audit row (MUST ONLY be exposed to auditor & admin)
            s.add(
                AuditLogRow(
                    id="AL-TODAY-1",
                    created_at=today_early_utc,
                    operator="admin_home",
                    action="SAVE_RECORD",
                    target_type="verification_record",
                    target_id="VR-20261224-0002",
                    detail={"note": "test"},
                )
            )
            s.commit()

        # 1. Admin check
        _login(client, "admin_home", "StrongPassword!2026")
        r_admin = client.get("/api/v1/home/summary?refresh=1")
        assert r_admin.status_code == 200, r_admin.text
        admin_data = r_admin.json()["data"]

        assert admin_data["timezone"] == "Asia/Shanghai"
        assert admin_data["capabilities"]["canManageSchedules"] is True
        assert admin_data["capabilities"]["canViewAudit"] is True
        assert admin_data["metrics"]["auditActivityToday"] >= 1
        admin_audit_count = admin_data["metrics"]["auditActivityToday"]

        # Beijing today deduplication: POL-TODAY-1 (2 rows -> 1 dedup PASS) + POL-TODAY-2 (1 FAIL) = 2 dedup, 3 raw
        comp = admin_data["metrics"]["completedToday"]
        assert comp["value"] == 2
        assert comp["breakdown"]["passDocumentsToday"] == 1
        assert comp["breakdown"]["rawExecutionsToday"] == 3

        # Running tasks: 1 batch + 1 PDF (delegated CT-DELEG-1 NOT double-counted!) = 2
        running = admin_data["metrics"]["runningTasks"]
        assert running["value"] == 2
        assert running["breakdown"]["batchJobs"] == 1
        assert running["breakdown"]["compareTasks"] == 1

        # Pending actions: POL-TODAY-2 FAIL (1) + BJ-FAIL01 FAILED (1) + CT-TEXT-1 failed (1) = 3 (matches actionInbox totalCount!)
        pending = admin_data["metrics"]["pendingActions"]
        assert pending["value"] == 3
        assert pending["breakdown"]["reviewRecords"] == 1
        assert pending["breakdown"]["abnormalBatchJobs"] == 1
        assert pending["breakdown"]["failedCompareTasks"] == 1
        assert admin_data["actionInbox"]["totalCount"] == pending["value"]

        # Exceptions: 1 failed batch + 1 failed text compare task = 2
        exc = admin_data["metrics"]["exceptionsAndFailures"]
        assert exc["value"] == 2

        # Zero filesystem path leakage anywhere in serialized response
        raw_text = r_admin.text
        assert "/secret/server/vendor_pdfs" not in raw_text

        # AI optional unconfigured must NOT mark deterministic engine down (overallStatus is healthy/degraded, never error)
        assert admin_data["serviceHealth"]["overallStatus"] != "error"
        engine_svc = next(s for s in admin_data["serviceHealth"]["services"] if s["id"] == "compare_engine")
        assert engine_svc["status"] == "healthy"
        ai_svc = next(s for s in admin_data["serviceHealth"]["services"] if s["id"] == "ai_assist")
        assert ai_svc["optional"] is True
        assert ai_svc["status"] in {"unconfigured", "healthy"}

        # Action inbox sorted by urgency (failed batch first, then FAIL record, then failed compare task)
        assert admin_data["actionInbox"]["items"][0]["entityId"] == "BJ-FAIL01"

        # 2. Viewer RBAC isolation (cache must NOT leak admin fields!)
        csrf = _login(client, "viewer_u", "Password!1234")
        assert csrf
        r_viewer = client.get("/api/v1/home/summary")
        assert r_viewer.status_code == 200
        viewer_data = r_viewer.json()["data"]
        assert viewer_data["capabilities"]["canCreateCompare"] is False
        assert viewer_data["capabilities"]["canViewAudit"] is False
        assert viewer_data["capabilities"]["canManageSchedules"] is False
        assert "auditActivityToday" not in viewer_data["metrics"]
        assert viewer_data["sectionStatus"]["audit"]["status"] == "forbidden"
        # No internal DB dialect leaked to viewer
        eng_svc = next(s for s in viewer_data["serviceHealth"]["services"] if s["id"] == "compare_engine")
        assert "数据库" not in eng_svc["summary"]

        # 3. Auditor RBAC isolation
        _login(client, "auditor_u", "Password!1234")
        r_aud = client.get("/api/v1/home/summary")
        assert r_aud.status_code == 200
        aud_data = r_aud.json()["data"]
        assert aud_data["capabilities"]["canViewAudit"] is True
        assert aud_data["capabilities"]["canCreateCompare"] is False
        assert aud_data["metrics"]["auditActivityToday"] >= admin_audit_count

        # 4. Reviewer RBAC isolation
        _login(client, "reviewer_u", "Password!1234")
        r_rev = client.get("/api/v1/home/summary")
        assert r_rev.status_code == 200
        rev_data = r_rev.json()["data"]
        assert rev_data["capabilities"]["canCreateCompare"] is True
        assert rev_data["capabilities"]["canViewAudit"] is False
        assert "auditActivityToday" not in rev_data["metrics"]

        # Verify CSRF header helper isn't needed on GET
        client.delete("/api/v1/sessions/current", headers={CSRF_HEADER_NAME: client.cookies.get(CSRF_COOKIE_NAME) or ""})


def test_home_summary_cache_isolation_and_singleflight_counters(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from app.services.home_summary import get_home_cache_stats

    app = _make_app(tmp_path, monkeypatch)
    with TestClient(app) as client:
        _login(client, "admin_home", "StrongPassword!2026")
        r1 = client.get("/api/v1/home/summary")
        assert r1.status_code == 200
        s1 = get_home_cache_stats()
        assert s1["misses"] == 1
        assert s1["hits"] == 0

        # Second call hits isolated per-principal cache
        r2 = client.get("/api/v1/home/summary")
        assert r2.status_code == 200
        s2 = get_home_cache_stats()
        assert s2["hits"] == 1

        # Manual refresh bypasses cache
        r3 = client.get("/api/v1/home/summary?refresh=1")
        assert r3.status_code == 200
        s3 = get_home_cache_stats()
        assert s3["misses"] == 2
        assert s3["sharedHealthMisses"] >= 2

        # Different role gets its own cache slot (still shares safe health raw signal)
        with app.state.session_factory() as s:
            create_user(s, username="viewer_c", password="Password!1234", role="viewer", email="viewer.c@ruiinsurance.com")
            s.commit()
        _login(client, "viewer_c", "Password!1234")
        r4 = client.get("/api/v1/home/summary")
        assert r4.status_code == 200
        assert "auditActivityToday" not in r4.json()["data"]["metrics"]
        s4 = get_home_cache_stats()
        assert s4["sharedHealthHits"] >= 1


"""Phase 1 live wiring & Phase 2 / Track T1 tests:
93-route OpenAPI contract snapshot + live HTTP E2E wiring for X-Request-ID, 429 queue backpressure,
cross-replica cancel audit, L1 Outbox/AI-logs/Legal-Hold governance routes.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.models.pdf_compare import PdfCompareTaskRow
from app.services.ai_observability_store import record_ai_invocation_log
from app.services.auth import reset_login_rate_limiter
from app.services.notification_outbox import enqueue_notification
from app.services.queue_backpressure import BoundedTaskQueueGuard
from app.services.rbac_policy import CSRF_COOKIE_NAME, CSRF_HEADER_NAME


def _make_live_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("AUTH_ENFORCE_RBAC", "1")
    reset_login_rate_limiter()
    db_path = tmp_path / "t1_live.db"
    settings = Settings(
        database_url=f"sqlite+pysqlite:///{db_path.as_posix()}",
        bootstrap_admin_username="admin_t1",
        bootstrap_admin_password="StrongPassword!2026",
        batch_schedule_enabled=False,
    )
    return create_app(settings)


def test_t1_openapi_93_routes_and_live_r1_l1_e2e_wiring(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import json

    app = _make_live_app(tmp_path, monkeypatch)
    snap_path = Path(__file__).resolve().parent / "snapshots" / "openapi_v1_contract.json"
    expected = json.loads(snap_path.read_text(encoding="utf-8"))
    schema = app.openapi()
    routes = sorted(
        (m.upper(), p)
        for p, ops in (schema.get("paths") or {}).items()
        if p.startswith("/api/v1/")
        for m in (ops or {})
        if m.upper() in {"GET", "POST", "PUT", "PATCH", "DELETE"}
    )
    assert len(routes) == expected["routeCount"]

    with TestClient(app) as client:
        # 1. Login + X-Request-ID propagation
        r_login = client.post(
            "/api/v1/auth/login",
            headers={"X-Request-ID": "t1-e2e-req-001"},
            json={"username": "admin_t1", "password": "StrongPassword!2026"},
        )
        assert r_login.status_code == 200
        assert r_login.headers.get("x-request-id") == "t1-e2e-req-001"
        csrf = client.cookies.get(CSRF_COOKIE_NAME)
        assert csrf

        # 2. Live R1 bounded queue 429 backpressure on POST /api/v1/pdf-compare/tasks
        app.state.compare_queue_guard = BoundedTaskQueueGuard(max_in_flight=1)
        assert app.state.compare_queue_guard.try_acquire() is True
        try:
            r_429 = client.post(
                "/api/v1/pdf-compare/tasks",
                headers={CSRF_HEADER_NAME: csrf},
                files={
                    "old_pdf": ("old.pdf", b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n%%EOF", "application/pdf"),
                    "new_pdf": ("new.pdf", b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n%%EOF", "application/pdf"),
                },
            )
            assert r_429.status_code == 429
            assert r_429.json()["error"]["code"] == "queue_backpressure"
        finally:
            app.state.compare_queue_guard.release()

        # 3. Live R1 cross-replica cancel on POST /api/v1/pdf-compare/tasks/{id}/cancel
        now = datetime.now(timezone.utc)
        with app.state.session_factory() as s:
            s.add(
                PdfCompareTaskRow(
                    id="PC-ABCDEF12",
                    created_at=now,
                    updated_at=now,
                    status="QUEUED",
                    verdict="无法判定",
                )
            )
            s.commit()
        r_cancel = client.post(
            "/api/v1/pdf-compare/tasks/PC-ABCDEF12/cancel",
            headers={CSRF_HEADER_NAME: csrf},
        )
        assert r_cancel.status_code == 200, r_cancel.text
        assert r_cancel.json()["data"]["leaseCancel"]["outcome"] == "cancelled_immediately"

        # 4. Live L1 Legal Hold create -> list -> release via HTTP API
        r_lh = client.post(
            "/api/v1/governance/legal-holds",
            headers={CSRF_HEADER_NAME: csrf},
            json={"targetType": "record", "targetId": "VR-HOLD-1", "reason": "监管抽检保全"},
        )
        assert r_lh.status_code == 201
        hold_id = r_lh.json()["data"]["id"]
        assert client.get("/api/v1/governance/legal-holds").json()["data"]["items"][0]["id"] == hold_id
        r_rel = client.post(
            f"/api/v1/governance/legal-holds/{hold_id}/release",
            headers={CSRF_HEADER_NAME: csrf},
        )
        assert r_rel.status_code == 200
        assert r_rel.json()["data"]["active"] is False

        # 5. Live L1 Outbox & AI logs governance endpoints
        with app.state.session_factory() as s:
            out_row, _ = enqueue_notification(
                s,
                idempotency_key="live:t1:alert",
                event_type="BATCH_ALERT",
                target_type="batch_job",
                target_id="BJ-LIVE",
                payload={"subject": "test"},
                created_by="admin_t1",
            )
            record_ai_invocation_log(
                s,
                trace_id="TR-LIVE-1",
                task_id="T-LIVE-CANCEL",
                stage="llm_triage",
                model="GLM-5.3-Flash",
                status="succeeded",
                elapsed_ms=210,
                total_tokens=150,
                operator="admin_t1",
            )
            s.commit()
        r_out = client.get("/api/v1/governance/outbox")
        assert r_out.status_code == 200
        assert any(i["id"] == out_row.id for i in r_out.json()["data"]["items"])

        r_rep = client.post(
            f"/api/v1/governance/outbox/{out_row.id}/replay",
            headers={CSRF_HEADER_NAME: csrf},
        )
        assert r_rep.status_code == 200

        r_rec = client.post("/api/v1/governance/outbox/recover", headers={CSRF_HEADER_NAME: csrf})
        assert r_rec.status_code == 200

        r_ai = client.get("/api/v1/governance/ai-logs?taskId=T-LIVE-CANCEL")
        assert r_ai.status_code == 200
        assert r_ai.json()["data"]["total"] == 1


def test_t1_live_business_paths_outbox_dedup_legal_hold_cleanup_and_batch_429(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Verify real business paths (not isolated module mocks):
    1. alert_notify._dispatch_alert writes notification_outbox + stable Message-ID & deduplicates repeat sends.
    2. POST /api/v1/system/file-cleanups honors Legal Hold & records file_cleanup_audits.
    3. POST /api/v1/batch/jobs enforces 429 queue backpressure.
    """
    import os
    from datetime import timedelta

    from sqlalchemy import select
    from app.models.reliability import FileCleanupAuditRow, NotificationOutboxRow
    from app.services import alert_notify
    from app.services.workbench_settings import ensure_settings

    app = _make_live_app(tmp_path, monkeypatch)
    compare_dir = tmp_path / "pdf-compare"
    held_dir = compare_dir / "PC-11112222"
    free_dir = compare_dir / "PC-33334444"
    held_dir.mkdir(parents=True)
    free_dir.mkdir(parents=True)
    (held_dir / "old.pdf").write_bytes(b"%PDF-1.7\nheld")
    (free_dir / "old.pdf").write_bytes(b"%PDF-1.7\nfree")
    old_ts = (datetime.now(timezone.utc) - timedelta(days=30)).timestamp()
    for p in (held_dir / "old.pdf", held_dir, free_dir / "old.pdf", free_dir):
        os.utime(p, (old_ts, old_ts))
    app.state.settings.pdf_compare_dir = str(compare_dir)

    sent_calls: list[dict] = []
    monkeypatch.setattr(alert_notify, "send_smtp_mail", lambda **kw: sent_calls.append(kw))

    with TestClient(app) as client:
        assert client.post(
            "/api/v1/auth/login",
            json={"username": "admin_t1", "password": "StrongPassword!2026"},
        ).status_code == 200
        csrf = client.cookies.get(CSRF_COOKIE_NAME)

        # 1. Real _dispatch_alert -> writes notification_outbox with stable Message-ID & deduplicates 2nd send
        with app.state.session_factory() as s:
            row = ensure_settings(s, app.state.settings)
            cfg = {
                "smtpHost": "smtp.intranet.local",
                "smtpPort": 587,
                "smtpUseTls": True,
                "smtpUsername": "alerts@corp.local",
                "smtpPassword": "pw",
                "recipients": ["ops@corp.local"],
            }
            ok1 = alert_notify._dispatch_alert(
                s, row, cfg, level="P1", category="批量失败", summary="s",
                facts={"k": "v"}, actions=["a"], event="batch_failed", job_id="BJ-LIVE-1", commit=True,
            )
            ok2 = alert_notify._dispatch_alert(
                s, row, cfg, level="P1", category="批量失败", summary="s",
                facts={"k": "v"}, actions=["a"], event="batch_failed", job_id="BJ-LIVE-1", commit=True,
            )
            out_rows = list(s.scalars(select(NotificationOutboxRow)).all())
        assert ok1 is True and ok2 is True
        assert len(sent_calls) == 1, "Duplicate logical alert must be deduplicated via notification_outbox"
        assert sent_calls[0].get("message_id", "").startswith("<civs-")
        assert len(out_rows) == 1 and out_rows[0].status == "SENT"

        # 2. Place Legal Hold on PC-11112222 -> POST /api/v1/system/file-cleanups must protect it & delete PC-33334444
        r_hold = client.post(
            "/api/v1/governance/legal-holds",
            headers={CSRF_HEADER_NAME: csrf},
            json={"targetType": "pdf_compare_task", "targetId": "PC-11112222", "reason": "诉讼保全"},
        )
        assert r_hold.status_code == 201
        r_clean = client.post(
            "/api/v1/system/file-cleanups",
            headers={CSRF_HEADER_NAME: csrf},
            json={"retentionDays": 7, "dryRun": False},
        )
        assert r_clean.status_code == 200
        clean_res = r_clean.json()["data"]["result"]
        assert clean_res["blockedByHold"] == 1
        assert (held_dir / "old.pdf").is_file()
        assert not (free_dir / "old.pdf").is_file()
        with app.state.session_factory() as s:
            audits = list(s.scalars(select(FileCleanupAuditRow)).all())
        assert len(audits) >= 1 and audits[-1].blocked_by_hold_count == 1

        # 3. POST /api/v1/batch/jobs enforces 429 queue backpressure
        app.state.batch_queue_guard = BoundedTaskQueueGuard(max_in_flight=1)
        assert app.state.batch_queue_guard.try_acquire() is True
        try:
            r_b429 = client.post(
                "/api/v1/batch/jobs",
                headers={CSRF_HEADER_NAME: csrf},
                json={},
            )
            assert r_b429.status_code == 429
            assert r_b429.json()["error"]["code"] == "queue_backpressure"
        finally:
            app.state.batch_queue_guard.release()


def test_t1_openapi_v1_contract_snapshot_matches_exactly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Fail-Closed CI gate: any undocumented route addition/removal/method drift fails immediately."""
    import json

    app = _make_live_app(tmp_path, monkeypatch)
    snap_path = Path(__file__).resolve().parent / "snapshots" / "openapi_v1_contract.json"
    expected = json.loads(snap_path.read_text(encoding="utf-8"))
    schema = app.openapi()["paths"]
    actual_paths = {
        p: sorted(m.upper() for m in ops if m.upper() in {"GET", "POST", "PUT", "PATCH", "DELETE"})
        for p, ops in sorted(schema.items())
        if p.startswith("/api/v1/")
    }
    assert actual_paths == expected["paths"]
    assert sum(len(v) for v in actual_paths.values()) == expected["routeCount"]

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
    app = _make_live_app(tmp_path, monkeypatch)
    schema = app.openapi()
    routes = sorted(
        (m.upper(), p)
        for p, ops in (schema.get("paths") or {}).items()
        if p.startswith("/api/v1/")
        for m in (ops or {})
        if m.upper() in {"GET", "POST", "PUT", "PATCH", "DELETE"}
    )
    assert len(routes) == 93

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

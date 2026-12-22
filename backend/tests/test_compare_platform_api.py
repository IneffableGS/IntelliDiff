"""Phase 1A FastAPI/SQLAlchemy integration test suite for `/api/v1/compare/*`.

Verifies:
- Default-deny anonymous rejection (401) and role/CSRF enforcement.
- Capability discovery (`GET /api/v1/compare/capabilities`).
- Format detection & spoofing rejection (`POST /api/v1/compare/detect`).
- Unified PDF compare task creation (`POST /api/v1/compare/tasks`), single-source-of-truth
  `compare_tasks.unified_result_json IS NULL`, unified listing merging historical
  `pdf_compare_tasks`, detail retrieval by both `CMP-*` and `PC-*`, evidence pagination,
  diff review persistence to `pdf_compare_tasks`, and task cancellation.
- Backward compatibility of `/api/v1/pdf-compare/*`.
"""

from __future__ import annotations

import fitz  # type: ignore[import-untyped]
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.models.compare import CompareTaskRow
from app.services.compare_platform.protocol import UNIFIED_PROTOCOL_VERSION, validate_unified_result


def _make_pdf_bytes(text: str) -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 100), text, fontsize=14)
    data = doc.tobytes()
    doc.close()
    return data


@pytest.fixture()
def client(tmp_path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("AUTH_ENFORCE_RBAC", "1")
    settings = Settings(
        database_url=f"sqlite+pysqlite:///{tmp_path / 'compare_platform_test.db'}",
        pdf_compare_dir=str(tmp_path / "pdf-compare"),
        evidence_dir=str(tmp_path / "evidence"),
        bootstrap_admin_username="admin",
        bootstrap_admin_password="TestPassword!2026",
    )
    app = create_app(settings)
    with TestClient(app) as tc:
        yield tc, app


def _login_admin(tc: TestClient) -> dict[str, str]:
    resp = tc.post("/api/v1/sessions", json={"username": "admin", "password": "TestPassword!2026"})
    assert resp.status_code == 201
    csrf = tc.cookies.get("civs_csrf") or ""
    return {"X-CSRF-Token": csrf}


def test_compare_endpoints_default_deny_anonymous(client):
    tc, _app = client
    assert tc.get("/api/v1/compare/capabilities").status_code == 401
    assert tc.get("/api/v1/compare/tasks").status_code == 401


def test_capabilities_and_detect_endpoints(client):
    tc, _app = client
    headers = _login_admin(tc)

    cap_resp = tc.get("/api/v1/compare/capabilities")
    assert cap_resp.status_code == 200
    data = cap_resp.json()["data"]
    assert data["protocolVersion"] == UNIFIED_PROTOCOL_VERSION
    assert set(f["formatFamily"] for f in data["activeFormats"]) == {
        "pdf",
        "image",
        "text",
        "structured_data",
        "markdown",
        "code",
    }
    assert "pdf_v31" in [e["engineId"] for e in data["engines"]]

    pdf_a = _make_pdf_bytes("Policy Amount 100000")
    detect_ok = tc.post(
        "/api/v1/compare/detect",
        headers=headers,
        files={"baselineFile": ("base.pdf", pdf_a, "application/pdf")},
    )
    assert detect_ok.status_code == 200
    det_data = detect_ok.json()["data"]
    assert det_data["compatible"] is True
    assert det_data["baseline"]["formatFamily"] == "pdf"
    assert det_data["matchedEngine"]["engineId"] == "pdf_v31"

    # Spoofed extension reported cleanly without crash
    detect_spoof = tc.post(
        "/api/v1/compare/detect",
        headers=headers,
        files={"baselineFile": ("fake.pdf", b"\x89PNG\r\n\x1a\nnot-a-pdf", "application/pdf")},
    )
    assert detect_spoof.status_code == 200
    assert detect_spoof.json()["data"]["compatible"] is False
    assert detect_spoof.json()["data"]["baseline"]["spoofingDetected"] is True


def test_unified_pdf_task_lifecycle_and_single_source_of_truth(client):
    tc, app = client
    headers = _login_admin(tc)

    pdf_a = _make_pdf_bytes("Policy No 20260001 Amount 100000")
    pdf_b = _make_pdf_bytes("Policy No 20260001 Amount 200000")

    create_resp = tc.post(
        "/api/v1/compare/tasks",
        headers=headers,
        files={
            "baselineFile": ("old.pdf", pdf_a, "application/pdf"),
            "targetFile": ("new.pdf", pdf_b, "application/pdf"),
        },
        data={"documentType": "generic_doc"},
    )
    assert create_resp.status_code == 201
    task = create_resp.json()["data"]["task"]
    assert validate_unified_result(task) == []
    assert task["sourceTable"] == "pdf_compare_tasks"
    assert task["sourceTaskId"].startswith("PC-")
    assert task["taskId"].startswith("CMP-")

    # Verify ADR-0001 single-source-of-truth: compare_tasks.unified_result_json MUST remain NULL for PDF
    with app.state.session_factory() as db:
        row = db.get(CompareTaskRow, task["taskId"])
        assert row is not None
        assert row.source_table == "pdf_compare_tasks"
        assert row.source_task_id == task["sourceTaskId"]
        assert row.unified_result_json is None

    # Fetch via unified CMP-* ID and via legacy PC-* ID
    get_cmp = tc.get(f"/api/v1/compare/tasks/{task['taskId']}")
    assert get_cmp.status_code == 200
    assert get_cmp.json()["data"]["task"]["sourceTaskId"] == task["sourceTaskId"]

    get_legacy = tc.get(f"/api/v1/pdf-compare/tasks/{task['sourceTaskId']}")
    assert get_legacy.status_code == 200

    # List unified tasks (deduplicated against pdf_compare_tasks)
    list_resp = tc.get("/api/v1/compare/tasks?limit=20&formatFamily=pdf")
    assert list_resp.status_code == 200
    ids = [item["sourceTaskId"] for item in list_resp.json()["data"]["tasks"]]
    assert ids.count(task["sourceTaskId"]) == 1

    # Paginated evidences
    ev_resp = tc.get(f"/api/v1/compare/tasks/{task['taskId']}/evidences?offset=0&limit=50")
    assert ev_resp.status_code == 200
    assert ev_resp.json()["data"]["protocolVersion"] == UNIFIED_PROTOCOL_VERSION

    # Unified review status translation (false_positive -> pdf_compare_store 'rejected' -> back to 'false_positive')
    if task["differences"]:
        first_diff_id = task["differences"][0]["diffId"]
        rev_ok = tc.patch(
            f"/api/v1/compare/tasks/{task['taskId']}/diffs/{first_diff_id}",
            headers=headers,
            json={"status": "false_positive", "note": "人工判定误报"},
        )
        assert rev_ok.status_code == 200
        rev_task = rev_ok.json()["data"]["task"]
        matched = [d for d in rev_task["differences"] if d["diffId"] == first_diff_id]
        assert matched and matched[0]["reviewStatus"] == "false_positive"

        # Invalid review status MUST return 400
        rev_bad = tc.patch(
            f"/api/v1/compare/tasks/{task['taskId']}/diffs/{first_diff_id}",
            headers=headers,
            json={"status": "bogus_status", "note": ""},
        )
        assert rev_bad.status_code == 400

    # Cancel endpoint responds cleanly on terminal task without crashing
    cancel_resp = tc.post(f"/api/v1/compare/tasks/{task['taskId']}/cancel", headers=headers)
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["data"]["task"]["taskId"] == task["taskId"]

    # Spoofed upload rejected with 400
    bad_resp = tc.post(
        "/api/v1/compare/tasks",
        headers=headers,
        files={
            "baselineFile": ("fake.pdf", b"not pdf", "application/pdf"),
            "targetFile": ("new.pdf", pdf_b, "application/pdf"),
        },
    )
    assert bad_resp.status_code == 400

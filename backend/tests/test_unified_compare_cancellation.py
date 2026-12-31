"""Comprehensive tests for Universal Multi-Format Task Active Stop & Cancellation (Part IV).

Covers:
1. Platform capabilities (`supportsAsync=True`, `supportsCancel=True`) for ALL 6 engines.
2. Async creation (`?async=true` -> 202) and completion for all native formats (TXT, Image, MD, JSON, XML, YAML, CSV, Code).
3. Pending queue revocation before execution (`future.cancel()`).
4. Cooperative mid-execution cancellation, concurrency slot release, registry cleanup, and
   atomic terminal-state guard preventing late worker results from overwriting `cancelled`.
5. Duplicate cancel idempotency and complete-vs-cancel race safety.
6. PDF cancellation propagation to companion Document AI jobs, temp file cleanup, linked
   `CompareTaskRow` synchronization, and non-interruptible external-call note.
7. Startup restart recovery (`recover_interrupted_unified_compare_tasks`).
8. RBAC + CSRF + task-owner authorization (`viewer` 403, other `reviewer` 403, owner `reviewer` 200, `admin` 200)
   and audit trail recording on both `/api/v1/compare/tasks/{id}/cancel` and `/api/v1/pdf-compare/tasks/{id}/cancel`.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import struct
import threading
import time
import zlib
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.main import create_app
from app.models.audit import AuditLogRow
from app.models.compare import CompareTaskRow
from app.models.pdf_compare import PdfCompareTaskRow
from app.services.auth import reset_login_rate_limiter
from app.services.compare_engines.base_native import (
    NativeCompareEnginePlugin,
    UnifiedCoverageLedger,
    build_artifact_meta,
    build_unified_result,
)
from app.services.compare_platform.cancellation import (
    TASK_CANCELLATION_REGISTRY,
    TaskCancelledError,
    check_cancelled,
)
from app.services.compare_platform.registry import EngineCapability, ResourceProfile
from app.services.compare_platform.resource_guard import acquire_execution_slot
from app.services.compare_platform.service import (
    UnifiedCompareService,
    recover_interrupted_unified_compare_tasks,
)
from app.services.pdf_compare_store import cancel_task_with_detail


def _make_test_png(width: int = 8, height: int = 8, rgb: tuple[int, int, int] = (20, 40, 200)) -> bytes:
    raw = bytearray()
    for _ in range(height):
        raw.append(0)
        for _ in range(width):
            raw.extend((*rgb, 255))

    def _chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(bytes(raw))) + _chunk(b"IEND", b"")


def _make_client(tmp_path: Path) -> tuple[TestClient, object]:
    db_file = tmp_path / "cancel_test.db"
    settings = Settings(
        database_url=f"sqlite+pysqlite:///{db_file.as_posix()}",
        pdf_compare_dir=str(tmp_path / "pdf_compare"),
        evidence_dir=str(tmp_path / "evidence"),
        batch_data_dir=str(tmp_path / "batch"),
        bootstrap_admin_username="admin_test",
        bootstrap_admin_password="AdminPassword!234",
        bootstrap_admin_email="admin_test@ruiinsurance.com",
    )
    app = create_app(settings)
    return TestClient(app), app


def _login(tc: TestClient, username: str, password: str) -> dict[str, str]:
    resp = tc.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    csrf = tc.cookies.get("civs_csrf", "")
    assert csrf
    return {"X-CSRF-Token": csrf}


def _create_user(tc: TestClient, admin_headers: dict[str, str], username: str, password: str, role: str) -> None:
    resp = tc.post(
        "/api/v1/auth/users",
        headers=admin_headers,
        json={
            "username": username,
            "password": password,
            "role": role,
            "displayName": username,
            "email": f"{username}@ruiinsurance.com",
            "orgName": "总公司",
        },
    )
    assert resp.status_code == 201, resp.text


def _wait_terminal(tc: TestClient, task_id: str, timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        r = tc.get(f"/api/v1/compare/tasks/{task_id}")
        assert r.status_code == 200, r.text
        task = r.json()["data"]["task"]
        if task["status"] in {"succeeded", "failed", "cancelled"}:
            return task
        time.sleep(0.05)
    raise AssertionError(f"Task {task_id} did not reach terminal state within {timeout}s")


def test_capabilities_expose_async_and_cancel_for_all_engines(tmp_path: Path) -> None:
    tc, _app = _make_client(tmp_path)
    with tc:
        _login(tc, "admin_test", "AdminPassword!234")
        resp = tc.get("/api/v1/compare/capabilities")
        assert resp.status_code == 200
        engines = {e["engineId"]: e for e in resp.json()["data"]["engines"]}
        for eid in ("pdf_v31", "image_v1", "text_v1", "markdown_v1", "structured_v1", "code_v1"):
            assert eid in engines
            assert engines[eid]["supportsAsync"] is True, f"{eid} must support async"
            assert engines[eid]["supportsCancel"] is True, f"{eid} must support cancel"


def test_async_create_and_complete_across_all_native_formats(tmp_path: Path) -> None:
    tc, _app = _make_client(tmp_path)
    png_a = _make_test_png(rgb=(10, 20, 30))
    png_b = _make_test_png(rgb=(220, 10, 10))
    samples = [
        ("text", "a.txt", b"line1\nline2\n", "b.txt", b"line1\nline2-mod\n", "text/plain"),
        ("markdown", "a.md", b"# Title\nhello\n", "b.md", b"# Title\nworld\n", "text/markdown"),
        ("structured_data", "a.json", b'{"amount": 100}', "b.json", b'{"amount": 200}', "application/json"),
        ("structured_data", "a.xml", b"<root><a>1</a></root>", "b.xml", b"<root><a>2</a></root>", "application/xml"),
        ("structured_data", "a.yaml", b"k: 1\n", "b.yaml", b"k: 2\n", "application/x-yaml"),
        ("structured_data", "a.csv", b"id,val\n001,10\n", "b.csv", b"id,val\n001,20\n", "text/csv"),
        ("code", "a.py", b"def f(x):\n    return x + 1\n", "b.py", b"def f(x):\n    return x + 2\n", "text/x-python"),
        ("image", "a.png", png_a, "b.png", png_b, "image/png"),
    ]
    with tc:
        headers = _login(tc, "admin_test", "AdminPassword!234")
        for expected_family, fn_a, raw_a, fn_b, raw_b, mime in samples:
            resp = tc.post(
                "/api/v1/compare/tasks?async=true",
                headers=headers,
                files={
                    "baselineFile": (fn_a, raw_a, mime),
                    "targetFile": (fn_b, raw_b, mime),
                },
            )
            assert resp.status_code == 202, f"{fn_a}: {resp.text}"
            initial = resp.json()["data"]["task"]
            assert initial["formatFamily"] == expected_family
            assert initial["status"] in {"queued", "running", "succeeded"}

            final = _wait_terminal(tc, initial["taskId"])
            assert final["status"] == "succeeded", f"{fn_a}: {final}"
            assert final["verdict"] == "FAIL"
            assert len(final["differences"]) >= 1

            # Complete-vs-cancel race: cancelling an already-succeeded task stays succeeded
            c_resp = tc.post(f"/api/v1/compare/tasks/{initial['taskId']}/cancel", headers=headers)
            assert c_resp.status_code == 200
            c_data = c_resp.json()["data"]
            assert c_data["leaseCancel"]["outcome"] == "already_terminal"
            assert c_data["task"]["status"] == "succeeded"
            assert len(c_data["task"]["differences"]) >= 1


def test_cooperative_mid_execution_cancel_releases_slot_and_prevents_late_overwrite(tmp_path: Path) -> None:
    tc, app = _make_client(tmp_path)
    started_evt = threading.Event()
    cancelled_inside_engine = threading.Event()

    class _SlowCooperativePlugin(NativeCompareEnginePlugin):
        def capability(self) -> EngineCapability:
            return EngineCapability(
                engineId="text_v1",
                engineVersion="2.0.0-test",
                displayName="Slow Cooperative Text",
                formatFamilies=("text",),
                resourceProfile=ResourceProfile.LIGHT_INLINE.value,
                supportsAsync=True,
                supportsCancel=True,
            )

        def validate_options(self, options=None):
            return {"compareMode": "strict"}

        def execute_native(
            self,
            *,
            baseline_name,
            target_name,
            baseline_bytes,
            target_bytes,
            options=None,
            task_id=None,
            cancel_check=None,
        ):
            started_evt.set()
            for _ in range(200):
                try:
                    check_cancelled(cancel_check, stage="slow_loop")
                except TaskCancelledError:
                    cancelled_inside_engine.set()
                    raise
                time.sleep(0.02)
            return build_unified_result(
                task_id=task_id,
                format_family="text",
                engine_id="text_v1",
                engine_version="2.0.0-test",
                baseline_artifact=build_artifact_meta(baseline_name, baseline_bytes),
                target_artifact=build_artifact_meta(target_name, target_bytes),
                differences=[],
                coverage=UnifiedCoverageLedger(completeness="complete", isComplete=True),
                extension_payload={},
                detector_name="test",
                channel="text",
            )

    with tc:
        headers = _login(tc, "admin_test", "AdminPassword!234")
        from app.services.compare_platform.service import get_unified_compare_service

        svc = get_unified_compare_service()
        orig_plugin = svc.engine_registry.get_by_id("text_v1")
        assert orig_plugin is not None
        slow_plugin = _SlowCooperativePlugin()
        with patch.object(orig_plugin, "execute_native", side_effect=slow_plugin.execute_native):
            resp = tc.post(
                "/api/v1/compare/tasks?async=true",
                headers=headers,
                files={
                    "baselineFile": ("slow_a.txt", b"alpha", "text/plain"),
                    "targetFile": ("slow_b.txt", b"beta", "text/plain"),
                },
            )
            assert resp.status_code == 202
            task_id = resp.json()["data"]["task"]["taskId"]
            assert started_evt.wait(timeout=3.0), "Worker did not start execution"

            # Trigger real backend cancellation while worker is running
            cancel_resp = tc.post(f"/api/v1/compare/tasks/{task_id}/cancel", headers=headers)
            assert cancel_resp.status_code == 200, cancel_resp.text
            c_payload = cancel_resp.json()["data"]
            assert c_payload["task"]["status"] == "cancelled"
            assert c_payload["task"]["verdict"] == "INCOMPLETE"
            assert c_payload["leaseCancel"]["outcome"] in {"cancelled_native", "cancelled_immediately"}

            assert cancelled_inside_engine.wait(timeout=2.0), "Cooperative engine did not observe cancellation"
            time.sleep(0.15)

            # Duplicate cancel is strictly idempotent
            dup_resp = tc.post(f"/api/v1/compare/tasks/{task_id}/cancel", headers=headers)
            assert dup_resp.status_code == 200
            assert dup_resp.json()["data"]["leaseCancel"]["outcome"] == "already_cancelled"

            # DB row remains cancelled and NEVER overwritten with succeeded/differences
            detail = tc.get(f"/api/v1/compare/tasks/{task_id}").json()["data"]["task"]
            assert detail["status"] == "cancelled"
            assert detail["verdict"] == "INCOMPLETE"
            assert detail["differences"] == []

            # Concurrency slot is cleanly released
            with acquire_execution_slot(ResourceProfile.LIGHT_INLINE.value, wait_timeout=0.5):
                pass
            assert TASK_CANCELLATION_REGISTRY.get(task_id) is None


def test_rbac_owner_permission_and_audit_on_cancel(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AUTH_ENFORCE_RBAC", "1")
    reset_login_rate_limiter()
    tc, app = _make_client(tmp_path)
    gate = threading.Event()
    started = threading.Event()

    class _GatedTextPlugin(NativeCompareEnginePlugin):
        def capability(self) -> EngineCapability:
            return EngineCapability(
                engineId="text_v1",
                engineVersion="2.0.0-test",
                displayName="Gated Text",
                formatFamilies=("text",),
                resourceProfile=ResourceProfile.LIGHT_INLINE.value,
                supportsAsync=True,
                supportsCancel=True,
            )

        def validate_options(self, options=None):
            return {"compareMode": "strict"}

        def execute_native(
            self,
            *,
            baseline_name,
            target_name,
            baseline_bytes,
            target_bytes,
            options=None,
            task_id=None,
            cancel_check=None,
        ):
            started.set()
            while not gate.is_set():
                check_cancelled(cancel_check, stage="gated_wait")
                time.sleep(0.02)
            return build_unified_result(
                task_id=task_id,
                format_family="text",
                engine_id="text_v1",
                engine_version="2.0.0-test",
                baseline_artifact=build_artifact_meta(baseline_name, baseline_bytes),
                target_artifact=build_artifact_meta(target_name, target_bytes),
                differences=[],
                coverage=UnifiedCoverageLedger(completeness="complete", isComplete=True),
                extension_payload={},
                detector_name="test",
                channel="text",
            )

    with tc:
        admin_headers = _login(tc, "admin_test", "AdminPassword!234")
        _create_user(tc, admin_headers, "rev_alice", "AlicePass!234", "reviewer")
        _create_user(tc, admin_headers, "rev_bob", "BobPass!2345", "reviewer")
        _create_user(tc, admin_headers, "view_carol", "CarolPass!234", "viewer")

        from app.services.compare_platform.service import get_unified_compare_service

        svc = get_unified_compare_service()
        orig_plugin = svc.engine_registry.get_by_id("text_v1")
        assert orig_plugin is not None
        gated_plugin = _GatedTextPlugin()
        with patch.object(orig_plugin, "execute_native", side_effect=gated_plugin.execute_native):
            try:
                # Alice starts task 1
                alice_headers = _login(tc, "rev_alice", "AlicePass!234")
                r1 = tc.post(
                    "/api/v1/compare/tasks?async=true",
                    headers=alice_headers,
                    files={"baselineFile": ("a.txt", b"1", "text/plain"), "targetFile": ("b.txt", b"2", "text/plain")},
                )
                assert r1.status_code == 202
                tid1 = r1.json()["data"]["task"]["taskId"]
                assert started.wait(timeout=3.0)

                # Carol (viewer) gets 403
                carol_headers = _login(tc, "view_carol", "CarolPass!234")
                r_viewer = tc.post(f"/api/v1/compare/tasks/{tid1}/cancel", headers=carol_headers)
                assert r_viewer.status_code == 403

                # Bob (other reviewer) gets 403 — cannot cancel Alice's task!
                bob_headers = _login(tc, "rev_bob", "BobPass!2345")
                r_bob = tc.post(f"/api/v1/compare/tasks/{tid1}/cancel", headers=bob_headers)
                assert r_bob.status_code == 403
                assert tc.get(f"/api/v1/compare/tasks/{tid1}").json()["data"]["task"]["status"] in {"queued", "running"}

                # Missing CSRF token gets 403
                alice_headers = _login(tc, "rev_alice", "AlicePass!234")
                r_nocsrf = tc.post(f"/api/v1/compare/tasks/{tid1}/cancel")
                assert r_nocsrf.status_code == 403

                # Alice (owner) cancels own task -> 200
                r_alice = tc.post(f"/api/v1/compare/tasks/{tid1}/cancel", headers=alice_headers)
                assert r_alice.status_code == 200
                assert r_alice.json()["data"]["task"]["status"] == "cancelled"

                # Alice starts task 2 -> Admin cancels Alice's task -> 200
                started.clear()
                r2 = tc.post(
                    "/api/v1/compare/tasks?async=true",
                    headers=alice_headers,
                    files={"baselineFile": ("a2.txt", b"1", "text/plain"), "targetFile": ("b2.txt", b"2", "text/plain")},
                )
                assert r2.status_code == 202
                tid2 = r2.json()["data"]["task"]["taskId"]
                assert started.wait(timeout=3.0)

                admin_headers = _login(tc, "admin_test", "AdminPassword!234")
                r_admin = tc.post(f"/api/v1/compare/tasks/{tid2}/cancel", headers=admin_headers)
                assert r_admin.status_code == 200
                assert r_admin.json()["data"]["task"]["status"] == "cancelled"

                # Verify structured audit logs exist for both cancellations
                with Session(app.state.engine) as sess:
                    logs = list(
                        sess.scalars(
                            select(AuditLogRow).where(AuditLogRow.action == "UNIFIED_COMPARE_TASK_CANCELLED")
                        ).all()
                    )
                    logged_pairs = {(l.target_id, l.operator) for l in logs}
                    assert (tid1, "rev_alice") in logged_pairs
                    assert (tid2, "admin_test") in logged_pairs
            finally:
                gate.set()


def test_queued_task_revoked_before_execution_never_invokes_engine(tmp_path: Path) -> None:
    """Cancelling a queued native task revokes its pending Future before worker execution begins."""
    from concurrent.futures import ThreadPoolExecutor

    tc, _app = _make_client(tmp_path)
    blocker_started = threading.Event()
    blocker_release = threading.Event()
    revoked_engine_called = threading.Event()

    def _mock_execute_native(*args, **kwargs):
        if kwargs.get("baseline_name") == "blocker_a.txt":
            blocker_started.set()
            blocker_release.wait(timeout=5.0)
        else:
            revoked_engine_called.set()
        return build_unified_result(
            task_id=kwargs.get("task_id"),
            format_family="text",
            engine_id="text_v1",
            engine_version="2.0.0-test",
            baseline_artifact=build_artifact_meta(kwargs.get("baseline_name", "a"), b"1"),
            target_artifact=build_artifact_meta(kwargs.get("target_name", "b"), b"2"),
            differences=[],
            coverage=UnifiedCoverageLedger(completeness="complete", isComplete=True),
            extension_payload={},
            detector_name="test",
            channel="text",
        )

    single_worker_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="test-single-q")
    with tc:
        headers = _login(tc, "admin_test", "AdminPassword!234")
        from app.services.compare_platform import service as svc_mod

        svc = svc_mod.get_unified_compare_service()
        orig_plugin = svc.engine_registry.get_by_id("text_v1")
        assert orig_plugin is not None
        try:
            with patch.object(svc_mod, "_NATIVE_EXECUTOR", single_worker_pool), patch.object(
                orig_plugin, "execute_native", side_effect=_mock_execute_native
            ):
                # Task 1 occupies the single worker thread
                r1 = tc.post(
                    "/api/v1/compare/tasks?async=true",
                    headers=headers,
                    files={
                        "baselineFile": ("blocker_a.txt", b"1", "text/plain"),
                        "targetFile": ("blocker_b.txt", b"2", "text/plain"),
                    },
                )
                assert r1.status_code == 202
                assert blocker_started.wait(timeout=3.0)

                # Task 2 stays queued behind task 1
                r2 = tc.post(
                    "/api/v1/compare/tasks?async=true",
                    headers=headers,
                    files={
                        "baselineFile": ("queued_a.txt", b"1", "text/plain"),
                        "targetFile": ("queued_b.txt", b"2", "text/plain"),
                    },
                )
                assert r2.status_code == 202
                tid2 = r2.json()["data"]["task"]["taskId"]

                # Cancel task 2 while still queued -> future revoked immediately!
                c2 = tc.post(f"/api/v1/compare/tasks/{tid2}/cancel", headers=headers)
                assert c2.status_code == 200
                c2_data = c2.json()["data"]
                assert c2_data["task"]["status"] == "cancelled"
                assert c2_data["leaseCancel"]["outcome"] == "cancelled_immediately"
                assert c2_data["leaseCancel"]["revokedBeforeStart"] is True

                blocker_release.set()
                _wait_terminal(tc, r1.json()["data"]["task"]["taskId"])
                assert not revoked_engine_called.is_set(), "Revoked queued task must never execute engine"
        finally:
            blocker_release.set()
            single_worker_pool.shutdown(wait=True)


def test_pdf_cancel_propagates_document_ai_cleans_temps_syncs_unified_and_enforces_owner(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AUTH_ENFORCE_RBAC", "1")
    reset_login_rate_limiter()
    tc, app = _make_client(tmp_path)
    with tc:
        admin_headers = _login(tc, "admin_test", "AdminPassword!234")
        _create_user(tc, admin_headers, "pdf_owner", "OwnerPass!234", "reviewer")
        _create_user(tc, admin_headers, "pdf_other", "OtherPass!234", "reviewer")

        task_id = "PC-A1B2C3D4"
        folder = tmp_path / "pdf_compare" / task_id
        folder.mkdir(parents=True, exist_ok=True)
        old_pdf = folder / "old.pdf"
        new_pdf = folder / "new.pdf"
        old_pdf.write_bytes(b"%PDF-1.4\n")
        new_pdf.write_bytes(b"%PDF-1.4\n")
        tmp_prog = folder / "_compare_progress.tmp.json"
        tmp_res = folder / "_compare_result.tmp.json"
        tmp_prog.write_text('{"stage":"visual_compare","percent":40}', encoding="utf-8")
        tmp_res.write_text("{}", encoding="utf-8")

        now = datetime.now(timezone.utc)
        with Session(app.state.engine) as sess:
            sess.add(
                PdfCompareTaskRow(
                    id=task_id,
                    created_at=now,
                    updated_at=now,
                    finished_at=None,
                    status="running",
                    verdict="无法判定",
                    old_file_name="base.pdf",
                    new_file_name="target.pdf",
                    old_size=10,
                    new_size=10,
                    old_sha256="a",
                    new_sha256="b",
                    old_path=str(old_pdf),
                    new_path=str(new_pdf),
                    error_message="",
                    result_json={"id": task_id, "status": "running", "requestedOperator": "pdf_owner"},
                    reviews_json={},
                )
            )
            sess.add(
                CompareTaskRow(
                    id="CMP-PDFSYNC00001",
                    source_table="pdf_compare_tasks",
                    source_task_id=task_id,
                    format_family="pdf",
                    engine_id="pdf_v31",
                    engine_version="engine-v3.1-recovery-rc1",
                    compare_mode="standard",
                    status="running",
                    verdict="INCOMPLETE",
                    baseline_file_name="base.pdf",
                    target_file_name="target.pdf",
                    baseline_size=10,
                    target_size=10,
                    baseline_sha256="a",
                    target_sha256="b",
                    created_by="pdf_owner",
                    options_json={},
                    unified_result_json=None,
                    reviews_json={},
                    error_message="",
                    created_at=now,
                    updated_at=now,
                    finished_at=None,
                )
            )
            sess.commit()

        # Other reviewer gets 403 on direct PDF cancel endpoint
        other_headers = _login(tc, "pdf_other", "OtherPass!234")
        r_denied = tc.post(f"/api/v1/pdf-compare/tasks/{task_id}/cancel", headers=other_headers)
        assert r_denied.status_code == 403

        # Owner cancels -> propagates to Document AI, cleans temp files, syncs CompareTaskRow
        owner_headers = _login(tc, "pdf_owner", "OwnerPass!234")
        with patch(
            "app.services.document_ai.orchestrator.cancel_task_document_ai",
            return_value={"cancelled": True, "status": "CANCEL_REQUESTED", "jobId": "dai-job-1"},
        ) as mock_dai_cancel:
            r_ok = tc.post(f"/api/v1/pdf-compare/tasks/{task_id}/cancel", headers=owner_headers)
            assert r_ok.status_code == 200, r_ok.text
            mock_dai_cancel.assert_called_once()
            data = r_ok.json()["data"]
            assert data["task"]["status"] == "cancelled"
            assert data["task"]["verdict"] == "无法判定"
            assert data["leaseCancel"]["outcome"] == "cancelled_running"
            assert data["leaseCancel"]["tempFilesCleaned"] == 2
            assert data["leaseCancel"]["documentAiCancel"]["status"] == "CANCEL_REQUESTED"
            assert "externalCancelNote" in data["leaseCancel"]

        assert not tmp_prog.exists()
        assert not tmp_res.exists()

        with Session(app.state.engine) as sess:
            linked = sess.get(CompareTaskRow, "CMP-PDFSYNC00001")
            assert linked is not None
            assert linked.status == "cancelled"
            assert linked.verdict == "INCOMPLETE"
            assert linked.finished_at is not None

            audit_rows = list(
                sess.scalars(
                    select(AuditLogRow)
                    .where(AuditLogRow.action == "COMPARE_TASK_CANCELLED")
                    .where(AuditLogRow.target_id == task_id)
                ).all()
            )
            assert len(audit_rows) == 1
            assert audit_rows[0].operator == "pdf_owner"


def test_startup_recovery_marks_orphaned_native_tasks_failed(tmp_path: Path) -> None:
    tc, app = _make_client(tmp_path)
    now = datetime.now(timezone.utc)
    with tc:
        with Session(app.state.engine) as sess:
            for tid, st in (
                ("CMP-ORPHANQ1", "queued"),
                ("CMP-ORPHANR1", "running"),
                ("CMP-KEEPSUC1", "succeeded"),
                ("CMP-KEEPCAN1", "cancelled"),
            ):
                sess.add(
                    CompareTaskRow(
                        id=tid,
                        source_table="compare_tasks",
                        source_task_id=tid,
                        format_family="text",
                        engine_id="text_v1",
                        engine_version="2.0.0",
                        compare_mode="strict",
                        status=st,
                        verdict="PASS" if st == "succeeded" else "INCOMPLETE",
                        baseline_file_name="a.txt",
                        target_file_name="b.txt",
                        baseline_size=1,
                        target_size=1,
                        baseline_sha256="a",
                        target_sha256="b",
                        created_by="admin_test",
                        options_json={},
                        unified_result_json=None,
                        reviews_json={},
                        error_message="",
                        created_at=now,
                        updated_at=now,
                        finished_at=now if st in {"succeeded", "cancelled"} else None,
                    )
                )
            sess.commit()

            recovered = recover_interrupted_unified_compare_tasks(sess)
            assert recovered == 2

            assert sess.get(CompareTaskRow, "CMP-ORPHANQ1").status == "failed"
            assert sess.get(CompareTaskRow, "CMP-ORPHANR1").status == "failed"
            assert sess.get(CompareTaskRow, "CMP-KEEPSUC1").status == "succeeded"
            assert sess.get(CompareTaskRow, "CMP-KEEPCAN1").status == "cancelled"

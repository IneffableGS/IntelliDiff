"""Phase 7 Cross-Process & Security Hardening Tests for Universal Task Cancellation.

Verifies:
1. TRUE cross-process cancellation across two separate OS processes sharing a SQLite WAL DB:
   Process A executes a cooperative native task while Process B cancels it via DB;
   Process A detects cancellation via throttled DB probe, stops early, releases its
   execution slot, and NEVER overwrites the `cancelled` state.
2. Least-privilege RBAC cancel ownership: legacy/unowned tasks reject non-admin `reviewer`
   with `403 forbidden` while allowing `admin` (`200`).
3. Multi-replica-safe startup orphan recovery: `recover_interrupted_unified_compare_tasks`
   with `stale_seconds` recovers ONLY stale tasks and spares live sibling-replica tasks.
4. Strictly task-folder-scoped temp cleanup (rejects non-`PC-XXXXXXXX` directories).
5. Explicit `cancelState` contract (`stopped` / `terminating` / `cancel_requested` / `already_completed`).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import multiprocessing
from pathlib import Path
import time

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.models.records import Base
from app.main import create_app
from app.models.compare import CompareTaskRow
from app.services.compare_platform.cancellation import TaskCancelledError, check_cancelled
from app.services.compare_platform.protocol import (
    UNIFIED_PROTOCOL_VERSION,
    ComparisonResult,
    UnifiedCoverageLedger,
)
from app.services.compare_platform.service import (
    UnifiedCompareService,
    _execute_native_async_task,
    recover_interrupted_unified_compare_tasks,
)
from app.services.pdf_compare_store import _cleanup_task_temp_files


class _SlowCooperativePlugin:
    """Test plugin simulating a long cooperative multi-format comparison."""

    def execute_native(
        self,
        *,
        baseline_name: str,
        target_name: str,
        baseline_bytes: bytes,
        target_bytes: bytes,
        options: dict,
        task_id: str,
        cancel_check=None,
    ) -> ComparisonResult:
        for step in range(200):
            check_cancelled(cancel_check, stage=f"step_{step}")
            time.sleep(0.05)
        return ComparisonResult(
            protocolVersion=UNIFIED_PROTOCOL_VERSION,
            taskId=task_id,
            sourceTable="compare_tasks",
            sourceTaskId=task_id,
            formatFamily="text",
            engineId="text_v1",
            engineVersion="1.0.0",
            status="succeeded",
            verdict="PASS",
            verdictLabel="一致",
            statement="completed",
            baselineArtifact={"name": baseline_name, "size": len(baseline_bytes), "sha256": ""},
            targetArtifact={"name": target_name, "size": len(target_bytes), "sha256": ""},
            summary={"totalDifferences": 0, "severityCounts": {}, "categoryCounts": {}, "coverageCompleteness": "complete"},
            coverage=UnifiedCoverageLedger(completeness="complete", isComplete=True),
            differences=[],
        )


def _worker_process_a(db_url: str, task_id: str, started_flag: Path, done_flag: Path) -> None:
    """OS Process A: executes the async native comparison against shared DB."""
    eng = create_engine(db_url, connect_args={"check_same_thread": False, "timeout": 30})
    started_flag.write_text("started", encoding="utf-8")
    _execute_native_async_task(
        eng,
        task_id,
        _SlowCooperativePlugin(),
        "light_inprocess",
        baseline_name="a.txt",
        target_name="b.txt",
        baseline_bytes=b"hello",
        target_bytes=b"world",
        validated_options={"compareMode": "standard"},
    )
    done_flag.write_text("done", encoding="utf-8")
    eng.dispose()


def test_true_cross_process_cancel_stops_os_process_a_from_process_b(tmp_path: Path) -> None:
    db_path = tmp_path / "shared_cross_proc.db"
    db_url = f"sqlite:///{db_path}"
    eng = create_engine(db_url, connect_args={"check_same_thread": False, "timeout": 30})
    Base.metadata.create_all(eng)
    with eng.connect() as conn:
        conn.execute(text("PRAGMA journal_mode=WAL"))
        conn.commit()

    task_id = "CMP-CROSSPROC001"
    now = datetime.now(timezone.utc)
    factory = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    with factory() as sess:
        sess.add(
            CompareTaskRow(
                id=task_id,
                source_table="compare_tasks",
                source_task_id=task_id,
                format_family="text",
                engine_id="text_v1",
                engine_version="1.0.0",
                compare_mode="standard",
                status="queued",
                verdict="INCOMPLETE",
                baseline_file_name="a.txt",
                target_file_name="b.txt",
                baseline_size=5,
                target_size=5,
                baseline_sha256="aa",
                target_sha256="bb",
                created_by="alice",
                options_json={"compareMode": "standard"},
                unified_result_json=None,
                reviews_json={},
                error_message="",
                created_at=now,
                updated_at=now,
                finished_at=None,
            )
        )
        sess.commit()

    started_flag = tmp_path / "proc_a_started.txt"
    done_flag = tmp_path / "proc_a_done.txt"
    ctx = multiprocessing.get_context("spawn")
    proc_a = ctx.Process(
        target=_worker_process_a,
        args=(db_url, task_id, started_flag, done_flag),
        daemon=True,
    )
    proc_a.start()
    try:
        # Wait until Process A has transitioned the task to running in shared DB
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            with factory() as sess:
                row = sess.get(CompareTaskRow, task_id)
                if row is not None and row.status == "running":
                    break
            time.sleep(0.05)

        with factory() as sess:
            row = sess.get(CompareTaskRow, task_id)
            assert row is not None and row.status == "running"

        # Process B (this test process, completely separate memory space!) cancels via shared DB
        t_cancel = time.monotonic()
        with factory() as sess:
            svc = UnifiedCompareService()
            _res, detail = svc.cancel_task(sess, task_id, operator="alice", reason="cross_proc_stop")
            assert detail["status"] == "cancelled"
            assert detail["crossProcessSignalPersisted"] is True
            assert detail["cancelState"] in {"cancel_requested", "terminating", "stopped"}

        # Process A MUST exit well before the 10-second full loop (200 * 0.05s = 10s)
        proc_a.join(timeout=6.0)
        elapsed_stop = time.monotonic() - t_cancel
        assert not proc_a.is_alive(), "Process A failed to detect cross-process cancel!"
        assert done_flag.is_file()
        assert elapsed_stop < 5.0

        # Final DB state MUST remain cancelled with zero overwritten result
        with factory() as sess:
            row = sess.get(CompareTaskRow, task_id)
            assert row is not None
            assert row.status == "cancelled"
            assert row.verdict == "INCOMPLETE"
            assert row.unified_result_json is None
    finally:
        if proc_a.is_alive():
            proc_a.kill()
            proc_a.join(timeout=2.0)
        eng.dispose()


def _login(client: TestClient, username: str, password: str) -> dict[str, str]:
    r = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    csrf = r.cookies.get("civs_csrf") or ""
    return {"X-CSRF-Token": csrf}


def test_legacy_unowned_task_cancel_is_admin_only_least_privilege(tmp_path: Path) -> None:
    settings = Settings(
        database_url=f"sqlite+pysqlite:///{(tmp_path / 'rbac_legacy.db').as_posix()}",
        pdf_compare_dir=str(tmp_path / "pdf_compare"),
        rbac_enabled=True,
        csrf_enabled=True,
        bootstrap_admin_username="admin_lp",
        bootstrap_admin_password="AdminPassword!234",
        bootstrap_admin_email="admin_lp@ruiinsurance.com",
        compare_use_subprocess=False,
    )
    app = create_app(settings=settings)
    with TestClient(app) as client:
        admin_hdrs = _login(client, "admin_lp", "AdminPassword!234")
        r_u = client.post(
            "/api/v1/auth/users",
            headers=admin_hdrs,
            json={
                "username": "rev_lp",
                "password": "ReviewerPass!234",
                "role": "reviewer",
                "displayName": "rev_lp",
                "email": "rev_lp@ruiinsurance.com",
                "orgName": "总公司",
            },
        )
        assert r_u.status_code in {200, 201}, r_u.text

        # Seed a legacy/unowned queued task directly in DB
        now = datetime.now(timezone.utc)
        legacy_id = "CMP-LEGACY000001"
        with Session(app.state.engine) as sess:
            sess.add(
                CompareTaskRow(
                    id=legacy_id,
                    source_table="compare_tasks",
                    source_task_id=legacy_id,
                    format_family="text",
                    engine_id="text_v1",
                    engine_version="1.0.0",
                    compare_mode="standard",
                    status="running",
                    verdict="INCOMPLETE",
                    baseline_file_name="old.txt",
                    target_file_name="new.txt",
                    baseline_size=4,
                    target_size=4,
                    baseline_sha256="11",
                    target_sha256="22",
                    created_by="",  # Unowned legacy task
                    options_json={},
                    unified_result_json=None,
                    reviews_json={},
                    error_message="",
                    created_at=now,
                    updated_at=now,
                )
            )
            sess.commit()

        # Reviewer MUST get 403 on legacy/unowned task!
        rev_hdrs = _login(client, "rev_lp", "ReviewerPass!234")
        r_deny = client.post(f"/api/v1/compare/tasks/{legacy_id}/cancel", headers=rev_hdrs)
        assert r_deny.status_code == 403

        # Admin MUST succeed (200)
        admin_hdrs = _login(client, "admin_lp", "AdminPassword!234")
        r_allow = client.post(f"/api/v1/compare/tasks/{legacy_id}/cancel", headers=admin_hdrs)
        assert r_allow.status_code == 200
        assert r_allow.json()["data"]["task"]["status"] == "cancelled"


def test_multi_replica_safe_stale_orphan_recovery(tmp_path: Path) -> None:
    eng = create_engine(f"sqlite:///{tmp_path / 'replica.db'}")
    Base.metadata.create_all(eng)
    now = datetime.now(timezone.utc)
    stale_time = now - timedelta(seconds=600)
    fresh_time = now - timedelta(seconds=10)

    with Session(eng) as sess:
        for tid, ts in (("CMP-STALE0000001", stale_time), ("CMP-FRESH0000002", fresh_time)):
            sess.add(
                CompareTaskRow(
                    id=tid,
                    source_table="compare_tasks",
                    source_task_id=tid,
                    format_family="text",
                    engine_id="text_v1",
                    engine_version="1.0.0",
                    compare_mode="standard",
                    status="running",
                    verdict="INCOMPLETE",
                    baseline_file_name="a.txt",
                    target_file_name="b.txt",
                    baseline_size=1,
                    target_size=1,
                    baseline_sha256="a",
                    target_sha256="b",
                    created_by="alice",
                    options_json={},
                    unified_result_json=None,
                    reviews_json={},
                    error_message="",
                    created_at=ts,
                    updated_at=ts,
                )
            )
        sess.commit()

        recovered = recover_interrupted_unified_compare_tasks(sess, stale_seconds=120)
        assert recovered == 1
        assert sess.get(CompareTaskRow, "CMP-STALE0000001").status == "failed"
        assert sess.get(CompareTaskRow, "CMP-FRESH0000002").status == "running"
    eng.dispose()


def test_cleanup_task_temp_files_strictly_scoped_to_task_id(tmp_path: Path) -> None:
    # Arbitrary non-task directory MUST NOT be cleaned
    unsafe_dir = tmp_path / "arbitrary_dir"
    unsafe_dir.mkdir()
    marker = unsafe_dir / "_compare_result.tmp.json"
    marker.write_text("keep", encoding="utf-8")
    assert _cleanup_task_temp_files(unsafe_dir) == 0
    assert marker.is_file()

    # Valid task folder PC-1234ABCD MUST be cleaned
    task_dir = tmp_path / "PC-1234ABCD"
    task_dir.mkdir()
    tmp_res = task_dir / "_compare_result.tmp.json"
    tmp_res.write_text("remove", encoding="utf-8")
    assert _cleanup_task_temp_files(task_dir) == 1
    assert not tmp_res.exists()


def test_stale_heartbeat_worker_fencing_never_overwrites_recovered_task(tmp_path: Path) -> None:
    """If a running worker pauses past the stale-heartbeat window and another replica recovers the task
    as `failed`, the resuming stale worker MUST NOT overwrite the terminal `failed` row with `succeeded`."""
    import threading
    from app.services.compare_engines.base_native import NativeCompareEnginePlugin

    db_file = tmp_path / "fencing.db"
    eng = create_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(eng)
    now = datetime.now(timezone.utc)
    task_id = "CMP-FENCE0000001"
    entered_exec = threading.Event()
    allow_finish = threading.Event()

    class _PausingPlugin(NativeCompareEnginePlugin):
        def capability(self):  # pragma: no cover
            raise NotImplementedError

        def validate_options(self, options=None):
            return dict(options or {})

        def execute_native(self, **kwargs):
            entered_exec.set()
            allow_finish.wait(timeout=5.0)
            return ComparisonResult(
                protocolVersion=UNIFIED_PROTOCOL_VERSION,
                taskId=kwargs.get("task_id") or task_id,
                formatFamily="text",
                engineId="text_v1",
                engineVersion="2.0.0",
                compareMode="strict",
                status="succeeded",
                verdict="PASS",
                summary={},
                differences=[],
                coverage=UnifiedCoverageLedger(),
            )

    with Session(eng) as sess:
        sess.add(
            CompareTaskRow(
                id=task_id,
                source_table="compare_tasks",
                source_task_id=task_id,
                format_family="text",
                engine_id="text_v1",
                engine_version="2.0.0",
                compare_mode="strict",
                status="queued",
                verdict="INCOMPLETE",
                baseline_file_name="a.txt",
                target_file_name="b.txt",
                baseline_size=2,
                target_size=2,
                baseline_sha256="aa",
                target_sha256="bb",
                created_by="alice",
                options_json={},
                unified_result_json=None,
                reviews_json={},
                error_message="",
                created_at=now,
                updated_at=now,
            )
        )
        sess.commit()

    worker = threading.Thread(
        target=_execute_native_async_task,
        args=(eng, task_id, _PausingPlugin(), "light_inline"),
        kwargs={
            "baseline_name": "a.txt",
            "target_name": "b.txt",
            "baseline_bytes": b"aa",
            "target_bytes": b"bb",
            "validated_options": {},
        },
    )
    worker.start()
    assert entered_exec.wait(timeout=5.0)

    # Simulate stale heartbeat -> sibling replica marks task failed
    with Session(eng) as sess:
        row = sess.get(CompareTaskRow, task_id)
        assert row is not None and row.status == "running"
        assert isinstance(row.options_json, dict) and row.options_json.get("_workerClaimId")
        row.updated_at = now - timedelta(seconds=600)
        sess.commit()
        assert recover_interrupted_unified_compare_tasks(sess, stale_seconds=60) == 1

    # Resume paused worker; fencing guard MUST prevent overwriting `failed` with `succeeded`!
    allow_finish.set()
    worker.join(timeout=5.0)

    with Session(eng) as sess:
        final_row = sess.get(CompareTaskRow, task_id)
        assert final_row is not None
        assert final_row.status == "failed"
        assert final_row.verdict == "INCOMPLETE"
        assert final_row.unified_result_json is None
    eng.dispose()


def test_text_compute_line_diff_cooperative_cancel_mid_loop() -> None:
    """`compute_line_diff` cooperatively aborts mid-loop via `cancel_check` on large text inputs."""
    from app.services.compare_engines.text_common import compute_line_diff

    big_a = "\n".join(f"Row {i:05d} baseline clause" for i in range(2000))
    big_b = "\n".join(f"Row {i:05d} target clause" for i in range(2000))
    calls = [0]

    def _cancel_after_three() -> bool:
        calls[0] += 1
        return calls[0] >= 4

    try:
        compute_line_diff(big_a, big_b, cancel_check=_cancel_after_three)
        raise AssertionError("Expected TaskCancelledError mid-diff")
    except TaskCancelledError as exc:
        assert exc.stage.startswith("line_diff")
        assert calls[0] >= 4


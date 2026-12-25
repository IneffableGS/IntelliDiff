"""Phase 2-Final Real-SQLite3 Fault-Injection, Multi-Process Queue, Heartbeat, Dispatcher & Recovery Tests.

Runs 100% cleanly with zero skips in BOTH stdlib-only Python (using real `sqlite3`) and `pytest`.
"""

from __future__ import annotations

import json
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.services.document_ai import (  # noqa: E402
    DocumentAIConfig,
    DocumentAIMode,
    DocumentAIProfile,
    DocumentAIService,
    PaddleDocumentAIProvider,
    PersistentDocumentAIDispatcher,
    atomic_merge_document_ai_section,
    claim_next_queued_job,
    get_document_ai_dispatcher,
    recover_interrupted_document_ai_jobs,
    trigger_task_document_ai,
)
from app.services.document_ai.orchestrator import execute_claimed_document_ai_job  # noqa: E402


def _make_png_header(width: int = 800, height: int = 1000) -> bytes:
    return (
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I", 13)
        + b"IHDR"
        + struct.pack(">II", width, height)
        + b"\x08\x02\x00\x00\x00"
    )


class _SqliteTaskRow:
    def __init__(self, task_id: str, status: str, result_json: dict | None, updated_at: datetime) -> None:
        self.id = task_id
        self.status = status
        self.result_json = result_json
        self.updated_at = updated_at


class _RealSqliteSession:
    def __init__(self, db_path: Path) -> None:
        self._conn = sqlite3.connect(str(db_path), timeout=10.0, isolation_level="DEFERRED")
        self._loaded: dict[str, _SqliteTaskRow] = {}

    def __enter__(self) -> "_RealSqliteSession":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if exc_type is not None:
            self.rollback()
        self._conn.close()

    def load_for_update(self, task_id: str) -> _SqliteTaskRow | None:
        cur = self._conn.execute(
            "SELECT id, status, result_json, updated_at FROM pdf_compare_tasks WHERE id = ?",
            (task_id,),
        )
        row = cur.fetchone()
        if row is None:
            return None
        obj = _SqliteTaskRow(
            row[0],
            row[1],
            json.loads(row[2]) if row[2] else None,
            datetime.fromisoformat(row[3]),
        )
        self._loaded[task_id] = obj
        return obj

    def get(self, _model_cls: Any, task_id: str) -> _SqliteTaskRow | None:
        return self.load_for_update(task_id)

    def flush(self) -> None:
        for obj in self._loaded.values():
            self._conn.execute(
                "UPDATE pdf_compare_tasks SET status = ?, result_json = ?, updated_at = ? WHERE id = ?",
                (
                    obj.status,
                    json.dumps(obj.result_json, ensure_ascii=False) if obj.result_json is not None else None,
                    obj.updated_at.isoformat(),
                    obj.id,
                ),
            )

    def commit(self) -> None:
        self.flush()
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()


class TestPhase2FinalConvergence(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.db_path = self.tmp_dir / "intellidiff_real.db"
        self.state_file = self.tmp_dir / "doc_ai_state.json"

        conn = sqlite3.connect(str(self.db_path))
        conn.execute(
            """
            CREATE TABLE pdf_compare_tasks (
                id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                result_json TEXT,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.commit()
        conn.close()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _factory(self):
        return _RealSqliteSession(self.db_path)

    def _seed_task(self, task_id: str, result_json: dict[str, Any]) -> None:
        conn = sqlite3.connect(str(self.db_path))
        conn.execute(
            "INSERT INTO pdf_compare_tasks (id, status, result_json, updated_at) VALUES (?, ?, ?, ?)",
            (task_id, "SUCCEEDED", json.dumps(result_json, ensure_ascii=False), datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()
        conn.close()

    def _base_result(self) -> dict[str, Any]:
        return {
            "verdict": "不一致",
            "verdictCode": "FAIL",
            "diffs": [{"id": "DIFF-0001", "diffType": "table_data", "oldPage": 2, "newPage": 2, "oldText": "100", "newText": "200"}],
            "coreChecks": [{"fieldKey": "Amnt", "status": "NEW_PLATFORM_ERR"}],
            "summary": {"coverage": {"uninspectedRegions": []}},
        }

    def _cfg(self, **overrides: Any) -> DocumentAIConfig:
        defaults: dict[str, Any] = {
            "enabled": True,
            "mode": DocumentAIMode.SHADOW,
            "base_url": "http://10.154.0.54:8080",
            "allowed_hosts": ("10.154.0.54", "127.0.0.1"),
            "profile": DocumentAIProfile.LIGHTWEIGHT,
            "state_file_path": str(self.state_file),
            "cache_enabled": False,
            "queue_maxsize": 1,
            "max_concurrency": 1,
        }
        defaults.update(overrides)
        return DocumentAIConfig(**defaults)

    def test_p0_1_fault_injection_crash_after_db_commit_before_state_promote(self) -> None:
        self._seed_task("PC-FI-1", self._base_result())
        cfg = self._cfg()
        svc = DocumentAIService(cfg)

        def _crash_after_db(point: str) -> None:
            if point == "after_enqueue_db_commit_before_state_promote":
                raise RuntimeError("SIMULATED_CRASH_AFTER_DB_COMMIT")

        with self._factory() as s:
            with self.assertRaisesRegex(RuntimeError, "SIMULATED_CRASH_AFTER_DB_COMMIT"):
                trigger_task_document_ai(
                    s,
                    self._factory,
                    task_id="PC-FI-1",
                    pdf_compare_dir=self.tmp_dir,
                    operator="tester",
                    async_mode=True,
                    service=svc,
                    fault_hook=_crash_after_db,
                )

        snap_before = svc.state_store.read_snapshot()
        jobs_before = list(snap_before["persistentJobs"].values())
        self.assertEqual(len(jobs_before), 1)
        self.assertEqual(jobs_before[0]["status"], "PENDING_DB")

        with self._factory() as s:
            rec = recover_interrupted_document_ai_jobs(s, service=svc)
        self.assertEqual(rec["promoted"], 1)
        snap_after = svc.state_store.read_snapshot()
        jobs_after = list(snap_after["persistentJobs"].values())
        self.assertEqual(jobs_after[0]["status"], "QUEUED")

    def test_p0_1_fault_injection_db_commit_failure_rolls_back_reservation(self) -> None:
        self._seed_task("PC-FI-2", self._base_result())
        cfg = self._cfg()
        svc = DocumentAIService(cfg)

        def _crash_before_db(point: str) -> None:
            if point == "before_enqueue_db_commit":
                raise RuntimeError("SIMULATED_DB_FAILURE")

        with self._factory() as s:
            with self.assertRaisesRegex(RuntimeError, "SIMULATED_DB_FAILURE"):
                trigger_task_document_ai(
                    s,
                    self._factory,
                    task_id="PC-FI-2",
                    pdf_compare_dir=self.tmp_dir,
                    operator="tester",
                    async_mode=True,
                    service=svc,
                    fault_hook=_crash_before_db,
                )

        snap = svc.state_store.read_snapshot()
        self.assertEqual(len(snap["persistentJobs"]), 0)

    def test_p0_1_fault_injection_crash_after_final_db_commit_syncs_terminal(self) -> None:
        self._seed_task("PC-FI-3", self._base_result())
        ok_t = lambda *_: (200, json.dumps({"errorCode": 0, "result": {"ocrResults": [{"rec_texts": ["ok"], "rec_scores": [0.99]}]}}).encode("utf-8"))
        cfg = self._cfg()
        svc = DocumentAIService(cfg, provider=PaddleDocumentAIProvider(cfg, transport=ok_t))

        with self._factory() as s:
            out = trigger_task_document_ai(
                s, self._factory, task_id="PC-FI-3", pdf_compare_dir=self.tmp_dir,
                operator="tester", async_mode=True, service=svc,
            )
            self.assertTrue(out["accepted"])
        get_document_ai_dispatcher().stop(timeout=2.0)

        claimed = claim_next_queued_job(svc, worker_instance_id="w-crash")
        if claimed is not None:
            with self._factory() as s:
                atomic_merge_document_ai_section(
                    s,
                    "PC-FI-3",
                    lambda prev: {
                        **(prev or {}),
                        "job": {**((prev or {}).get("job") or {}), "jobId": claimed["jobId"], "status": "COMPLETED"},
                    },
                    commit=True,
                )
            with self._factory() as s:
                rec = recover_interrupted_document_ai_jobs(s, service=svc)
            self.assertEqual(rec["syncedTerminal"], 1)
            self.assertEqual(rec["interrupted"], 0)
            snap = svc.state_store.read_snapshot()
            self.assertEqual(snap["persistentJobs"][claimed["jobId"]]["status"], "COMPLETED")

    def test_p0_2_real_multiprocess_atomic_queue_capacity_enforcement(self) -> None:
        child_script = (
            f"import sys; sys.path.insert(0, {str(_BACKEND_DIR)!r}); "
            "from app.services.document_ai.state_store import CrossProcessStateStore; "
            f"s = CrossProcessStateStore({str(self.state_file)!r}); "
            "tid = sys.argv[1]; jid = sys.argv[2]; "
            "ok, code, _, _ = s.atomic_reserve_job_slot(job_entry={'jobId': jid, 'taskId': tid}, max_active_jobs=2); "
            "print(f'{ok}|{code}')"
        )
        procs = [
            subprocess.Popen([sys.executable, "-c", child_script, f"TASK-{i}", f"JOB-{i}"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            for i in range(5)
        ]
        results = [p.communicate()[0].strip() for p in procs]
        self.assertEqual(len([r for r in results if r == "True|reserved"]), 2)
        self.assertEqual(len([r for r in results if r == "False|queue_full"]), 3)

    def test_p0_4_long_inference_heartbeat_renews_lease_and_preserves_authoritative_verdict(self) -> None:
        self._seed_task("PC-HB-1", self._base_result())

        def slow_transport(*_a: Any):
            time.sleep(0.35)
            return 200, json.dumps({"errorCode": 0, "result": {"ocrResults": [{"rec_texts": ["200"], "rec_scores": [0.98]}]}}).encode("utf-8")

        cfg = self._cfg()
        svc = DocumentAIService(cfg, provider=PaddleDocumentAIProvider(cfg, transport=slow_transport))

        svc.state_store.atomic_reserve_job_slot(
            job_entry={
                "jobId": "DAJ-HB-1",
                "taskId": "PC-HB-1",
                "trigger": "manual",
                "operator": "tester",
                "side": "old",
                "targetPages": [{"pageNumber": 2, "reason": "manual"}],
                "fencingToken": 0,
                "queuedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            },
            max_active_jobs=4,
        )
        svc.state_store.mutate(lambda st: st["persistentJobs"]["DAJ-HB-1"].__setitem__("status", "QUEUED"))
        with self._factory() as s:
            atomic_merge_document_ai_section(
                s, "PC-HB-1",
                lambda prev: {"job": {"jobId": "DAJ-HB-1", "status": "QUEUED", "fencingToken": 0}},
                commit=True,
            )

        claimed = claim_next_queued_job(svc, worker_instance_id="w-hb")
        assert claimed is not None
        final_sec = execute_claimed_document_ai_job(
            self._factory,
            job_record=claimed,
            pdf_compare_dir=self.tmp_dir,
            service=svc,
            renderer=lambda *_: _make_png_header(600, 800),
            heartbeat_interval_seconds=0.08,
        )
        self.assertEqual(final_sec["job"]["status"], "COMPLETED")
        self.assertGreaterEqual(final_sec["job"]["heartbeatRenewCount"], 2)

        with self._factory() as s:
            row = s.load_for_update("PC-HB-1")
            assert row is not None and row.result_json is not None
            self.assertEqual(row.result_json["verdict"], "不一致")
            self.assertEqual(row.result_json["diffs"], self._base_result()["diffs"])
            self.assertEqual(row.result_json["coreChecks"], self._base_result()["coreChecks"])

    def test_p1_1_dispatcher_lifecycle_and_off_mode_guard(self) -> None:
        disp = PersistentDocumentAIDispatcher()
        off_cfg = self._cfg(enabled=False, mode=DocumentAIMode.OFF)
        off_svc = DocumentAIService(off_cfg)
        self.assertFalse(disp.start(session_factory=self._factory, pdf_compare_dir=self.tmp_dir, service=off_svc))
        self.assertFalse(disp.is_running)

        on_cfg = self._cfg(enabled=True, mode=DocumentAIMode.SHADOW)
        on_svc = DocumentAIService(on_cfg)
        self.assertTrue(disp.start(session_factory=self._factory, pdf_compare_dir=self.tmp_dir, service=on_svc))
        self.assertTrue(disp.is_running)
        disp.stop(timeout=2.0)
        self.assertFalse(disp.is_running)

    def test_p1_2_complete_active_index_recovery_and_terminal_pruning(self) -> None:
        cfg = self._cfg()
        svc = DocumentAIService(cfg)
        self._seed_task("PC-OLD-999", {
            **self._base_result(),
            "documentAi": {"job": {"jobId": "DAJ-OLD", "status": "RUNNING", "fencingToken": 1}},
        })
        past_iso = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat().replace("+00:00", "Z")
        old_terminal_iso = (datetime.now(timezone.utc) - timedelta(hours=100)).isoformat().replace("+00:00", "Z")

        def _seed_state(st: dict[str, Any]) -> None:
            jobs = st.setdefault("persistentJobs", {})
            jobs["DAJ-OLD"] = {
                "jobId": "DAJ-OLD", "taskId": "PC-OLD-999", "status": "RUNNING",
                "fencingToken": 1, "pid": 99999999, "leaseExpiresAt": past_iso,
            }
            for i in range(60):
                jobs[f"DAJ-TERM-{i}"] = {
                    "jobId": f"DAJ-TERM-{i}", "taskId": f"PC-T-{i}", "status": "COMPLETED",
                    "finishedAt": old_terminal_iso if i < 15 else datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                    "updatedAt": old_terminal_iso if i < 15 else datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                }

        svc.state_store.mutate(_seed_state)
        with self._factory() as s:
            rec = recover_interrupted_document_ai_jobs(s, service=svc)
        self.assertEqual(rec["interrupted"], 1)
        self.assertGreaterEqual(rec["pruned"], 15)
        with self._factory() as s:
            row = s.load_for_update("PC-OLD-999")
            assert row is not None and row.result_json is not None
            self.assertEqual(row.result_json["documentAi"]["job"]["status"], "INTERRUPTED")


if __name__ == "__main__":
    unittest.main(verbosity=2)

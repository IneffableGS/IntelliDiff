"""Phase 2 Final Convergence Test Suite (P0-1..P0-4, P1-1..P1-2, Multi-Process, Fail-Closed, Lease Recovery)."""

from __future__ import annotations

import json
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
    CrossProcessStateStore,
    DocumentAIConfig,
    DocumentAIMode,
    DocumentAIProfile,
    DocumentAIRequest,
    DocumentAIService,
    DocumentAIStatus,
    PaddleDocumentAIProvider,
    PaddleTransportError,
    atomic_merge_document_ai_section,
    claim_next_queued_job,
    compute_contract_fingerprint,
    recover_interrupted_document_ai_jobs,
    trigger_task_document_ai,
)
from app.services.document_ai.security import (  # noqa: E402
    InputValidationError,
    validate_target_url,
)


def _make_png_header(width: int = 800, height: int = 1000) -> bytes:
    return (
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I", 13)
        + b"IHDR"
        + struct.pack(">II", width, height)
        + b"\x08\x02\x00\x00\x00"
    )


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class TestDocumentAIPhase2Final(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.state_file = self.tmp_dir / "doc_ai_state.json"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _cfg(self, **overrides: Any) -> DocumentAIConfig:
        defaults: dict[str, Any] = {
            "enabled": True,
            "mode": DocumentAIMode.SHADOW,
            "base_url": "http://10.154.0.54:8080",
            "allowed_hosts": ("10.154.0.54", "127.0.0.1"),
            "profile": DocumentAIProfile.LIGHTWEIGHT,
            "state_file_path": str(self.state_file),
            "cache_enabled": False,
        }
        defaults.update(overrides)
        return DocumentAIConfig(**defaults)

    def test_p0_1_corrupted_state_file_fails_closed_until_admin_ack(self) -> None:
        cfg = self._cfg()
        svc = DocumentAIService(cfg)
        snap0 = svc.state_store.read_snapshot()
        self.assertFalse(snap0["remoteBusyUncertain"])
        self.assertEqual(snap0["stateIntegrityError"], "")

        self.state_file.write_text("{corrupted_json!!!", encoding="utf-8")
        res = svc.parse_page(DocumentAIRequest(request_id="CORR-1", image_bytes=_make_png_header(), filename="p1.png"))
        self.assertEqual(res.status, DocumentAIStatus.STATE_STORE_ERROR)
        self.assertTrue(res.degraded)
        self.assertIn("JSON 损坏", res.error_message)

        self.state_file.unlink()
        res_miss = svc.parse_page(DocumentAIRequest(request_id="MISS-1", image_bytes=_make_png_header(), filename="p1.png"))
        self.assertEqual(res_miss.status, DocumentAIStatus.STATE_STORE_ERROR)
        self.assertIn("初始化后丢失", res_miss.error_message)

        ack = svc.acknowledge_remote_idle(
            operator="linbowen",
            reason="已在模型机核实无残留推理进程",
            evidence="status.sh STOPPED, ps empty, free 7.0GiB",
        )
        self.assertIn("state_file_missing_after_init", ack["previousIntegrityError"])
        snap_after = svc.state_store.read_snapshot()
        self.assertFalse(snap_after["remoteBusyUncertain"])
        self.assertEqual(snap_after["stateIntegrityError"], "")

    def test_p1_2_unwritable_state_dir_fails_closed_no_tmp_fallback(self) -> None:
        blocker = self.tmp_dir / "not_a_dir"
        blocker.write_text("file", encoding="utf-8")
        bad_state = blocker / "subdir" / "state.json"
        cfg = self._cfg(state_file_path=str(bad_state))
        svc = DocumentAIService(cfg)
        res = svc.parse_page(DocumentAIRequest(request_id="DIR-1", image_bytes=_make_png_header(), filename="p1.png"))
        self.assertEqual(res.status, DocumentAIStatus.STATE_STORE_ERROR)
        self.assertIn("禁止退回临时目录", res.error_message)

    def test_timeout_remote_busy_survives_cb_reset_and_health_200(self) -> None:
        clock = FakeClock(5000.0)
        mode = {"behavior": "timeout"}

        def transport(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
            if method == "GET" and url.endswith("/health"):
                return 200, json.dumps({"errorCode": 0, "errorMsg": "Healthy"}).encode("utf-8")
            if mode["behavior"] == "timeout":
                raise PaddleTransportError("请求超时（30.0s）", is_timeout=True, remote_state_uncertain=True)
            return 200, json.dumps(
                {"errorCode": 0, "result": {"ocrResults": [{"rec_texts": ["ok"], "rec_scores": [0.99]}]}}
            ).encode("utf-8")

        cfg = self._cfg(cb_failure_threshold=1, cb_recovery_seconds=30.0, health_probe_min_interval_seconds=0.0)
        svc = DocumentAIService(cfg, provider=PaddleDocumentAIProvider(cfg, transport=transport), clock=clock, epoch_clock=clock)
        req = DocumentAIRequest(request_id="TO-1", image_bytes=_make_png_header(), filename="p1.png")

        self.assertEqual(svc.parse_page(req).status, DocumentAIStatus.AI_TIMEOUT)
        self.assertTrue(svc.check_health(force_probe=True).healthy)
        reset_res = svc.reset_circuit_breaker()
        self.assertEqual(reset_res["circuitBreaker"]["state"], "closed")
        self.assertTrue(reset_res["remoteBusyUncertain"])

        clock.advance(86400.0)
        mode["behavior"] = "ok"
        self.assertEqual(svc.parse_page(req).status, DocumentAIStatus.SERVER_BUSY)

        svc.acknowledge_remote_idle(
            operator="linbowen",
            reason="已在模型机核实超时任务结束",
            evidence="service.log finished, ps CPU 0%",
        )
        self.assertTrue(svc.parse_page(req).ok)

    def test_real_multiprocess_isolation_and_dead_pid_fail_closed(self) -> None:
        store = CrossProcessStateStore(self.state_file)
        ok, code, _ = store.try_reserve_in_flight(request_id="PARENT-1", profile="lightweight", lease_seconds=60.0)
        self.assertTrue(ok and code == "reserved")

        child_code = (
            f"import sys; sys.path.insert(0, {str(_BACKEND_DIR)!r}); "
            "from app.services.document_ai.state_store import CrossProcessStateStore; "
            f"s = CrossProcessStateStore({str(self.state_file)!r}); "
            "ok, code, _ = s.try_reserve_in_flight(request_id='CHILD-1', profile='lightweight', lease_seconds=60.0); "
            "print(f'{ok}|{code}')"
        )
        proc = subprocess.run([sys.executable, "-c", child_code], capture_output=True, text=True, check=True)
        self.assertEqual(proc.stdout.strip(), "False|busy_in_flight")

        store.release_in_flight(request_id="PARENT-1", mark_remote_busy_uncertain=False)
        proc2 = subprocess.run([sys.executable, "-c", child_code], capture_output=True, text=True, check=True)
        self.assertEqual(proc2.stdout.strip(), "True|reserved")

        store.mutate(lambda st: st.__setitem__("inFlight", {
            "requestId": "DEAD-1", "profile": "lightweight", "pid": 99999999,
            "startedAtEpoch": time.time() - 5, "expiresAtEpoch": time.time() + 300,
        }))
        snap = store.read_snapshot()
        self.assertIsNone(snap["inFlight"])
        self.assertTrue(snap["remoteBusyUncertain"])

    def test_p1_1_real_contract_fingerprint_governs_assist(self) -> None:
        sample_sha = "a" * 64
        rec_id = "INTRANET-ACCEPT-20261225-01"
        fp = compute_contract_fingerprint(
            provider="paddleocr_vl",
            profile="lightweight",
            model_version="paddleocr-vl-1.8-offline",
            sample_sha256=sample_sha,
            verification_record_id=rec_id,
        )
        cfg_no_sample = self._cfg(
            mode=DocumentAIMode.ASSIST,
            contract_verified=True,
            contract_verified_profile="lightweight",
            contract_verified_model_version="paddleocr-vl-1.8-offline",
            contract_verified_record_id=rec_id,
            contract_verified_fingerprint=fp,
        )
        self.assertEqual(cfg_no_sample.effective_mode, DocumentAIMode.SHADOW)

        cfg_full = self._cfg(
            mode=DocumentAIMode.ASSIST,
            contract_verified=True,
            contract_verified_profile="lightweight",
            contract_verified_model_version="paddleocr-vl-1.8-offline",
            contract_verified_sample_sha256=sample_sha,
            contract_verified_record_id=rec_id,
            contract_verified_fingerprint=fp,
        )
        self.assertEqual(cfg_full.effective_mode, DocumentAIMode.ASSIST)

    def test_ssrf_redirect_and_response_cap(self) -> None:
        with self.assertRaises(InputValidationError):
            validate_target_url("http://169.254.169.254/latest/meta-data/")
        with self.assertRaises(InputValidationError):
            validate_target_url("http://10.154.0.99:8080", allowed_hosts=("10.154.0.54",))

        cfg = self._cfg(max_response_bytes=512)
        svc_302 = DocumentAIService(cfg, provider=PaddleDocumentAIProvider(cfg, transport=lambda *_: (302, b"")))
        r_302 = svc_302.parse_page(DocumentAIRequest(request_id="R302", image_bytes=_make_png_header(), filename="p.png"))
        self.assertEqual(r_302.status, DocumentAIStatus.AI_UNAVAILABLE)
        self.assertIn("重定向", r_302.error_message)

        svc_big = DocumentAIService(cfg, provider=PaddleDocumentAIProvider(cfg, transport=lambda *_: (200, b"x" * 1024)))
        r_big = svc_big.parse_page(DocumentAIRequest(request_id="RBIG", image_bytes=_make_png_header(), filename="p.png"))
        self.assertEqual(r_big.status, DocumentAIStatus.AI_UNAVAILABLE)
        self.assertIn("上限", r_big.error_message)

    def test_p0_2_persistent_job_ledger_claim_and_remote_busy_block(self) -> None:
        cfg = self._cfg()
        svc = DocumentAIService(cfg)
        svc.state_store.mutate(
            lambda st: st.setdefault("persistentJobs", {}).__setitem__(
                "DAJ-1",
                {
                    "jobId": "DAJ-1",
                    "taskId": "PC-1",
                    "status": "QUEUED",
                    "fencingToken": 0,
                    "cancelRequested": False,
                    "queuedAt": "2026-12-25T01:00:00Z",
                },
            )
        )
        svc.state_store.mutate(
            lambda st: st.setdefault("persistentJobs", {}).__setitem__(
                "DAJ-2",
                {
                    "jobId": "DAJ-2",
                    "taskId": "PC-2",
                    "status": "QUEUED",
                    "fencingToken": 0,
                    "cancelRequested": False,
                    "queuedAt": "2026-12-25T01:00:01Z",
                },
            )
        )
        c1 = claim_next_queued_job(svc, worker_instance_id="worker-A")
        self.assertIsNotNone(c1)
        assert c1 is not None
        self.assertEqual(c1["jobId"], "DAJ-1")
        self.assertEqual(c1["fencingToken"], 1)
        c2 = claim_next_queued_job(svc, worker_instance_id="worker-B")
        self.assertIsNone(c2)

    def test_p0_2_3_4_persistent_queue_fencing_and_lease_aware_recovery(self) -> None:
        try:
            from sqlalchemy import JSON, Column, DateTime, String, create_engine
            from sqlalchemy.orm import DeclarativeBase, sessionmaker
        except ImportError:
            self.skipTest("sqlalchemy not installed in sandbox")

        class _Base(DeclarativeBase):
            pass

        class _FakePdfTask(_Base):
            __tablename__ = "pdf_compare_tasks"
            id = Column(String(40), primary_key=True)
            status = Column(String(32), default="SUCCEEDED")
            result_json = Column(JSON, nullable=True)
            updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

        db_path = self.tmp_dir / "p2_orch.db"
        engine = create_engine(f"sqlite+pysqlite:///{db_path.as_posix()}", connect_args={"check_same_thread": False})
        try:
            _Base.metadata.create_all(engine)
            factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

            auth_result = {
                "verdict": "不一致",
                "verdictCode": "FAIL",
                "diffs": [{"id": "DIFF-0001", "diffType": "table_data", "oldPage": 2, "newPage": 2, "oldText": "100", "newText": "200"}],
                "coreChecks": [{"fieldKey": "Amnt", "status": "NEW_PLATFORM_ERR"}],
                "summary": {"coverage": {"uninspectedRegions": []}},
            }
            future_iso = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat().replace("+00:00", "Z")
            past_iso = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat().replace("+00:00", "Z")

            with factory() as s:
                s.add(_FakePdfTask(id="PC-ACTIVE", status="SUCCEEDED", result_json={
                    **auth_result,
                    "documentAi": {"job": {"jobId": "DAJ-LIVE", "status": "RUNNING", "fencingToken": 2, "leaseExpiresAt": future_iso}},
                }))
                s.add(_FakePdfTask(id="PC-EXPIRED", status="SUCCEEDED", result_json={
                    **auth_result,
                    "documentAi": {"job": {"jobId": "DAJ-DEAD", "status": "RUNNING", "fencingToken": 1, "leaseExpiresAt": past_iso}},
                }))
                s.add(_FakePdfTask(id="PC-RUN", status="SUCCEEDED", result_json=auth_result))
                s.commit()

            def ok_transport(*_a: Any):
                return 200, json.dumps({"errorCode": 0, "result": {"ocrResults": [{"rec_texts": ["200"], "rec_scores": [0.98]}]}}).encode("utf-8")

            cfg = self._cfg(mode=DocumentAIMode.SHADOW)
            svc = DocumentAIService(cfg, provider=PaddleDocumentAIProvider(cfg, transport=ok_transport))

            with factory() as s:
                rec_stats = recover_interrupted_document_ai_jobs(s, service=svc, model_cls=_FakePdfTask)
                s.commit()
                self.assertEqual(rec_stats["interrupted"], 1)
                self.assertEqual(s.get(_FakePdfTask, "PC-ACTIVE").result_json["documentAi"]["job"]["status"], "RUNNING")
                self.assertEqual(s.get(_FakePdfTask, "PC-EXPIRED").result_json["documentAi"]["job"]["status"], "INTERRUPTED")

            with factory() as s:
                applied_stale, _ = atomic_merge_document_ai_section(
                    s,
                    "PC-ACTIVE",
                    lambda prev: {**(prev or {}), "tampered": True},
                    model_cls=_FakePdfTask,
                    expected_job_id="DAJ-LIVE",
                    expected_fencing_token=1,
                )
                self.assertFalse(applied_stale)

            with factory() as s:
                out = trigger_task_document_ai(
                    s,
                    factory,
                    task_id="PC-RUN",
                    pdf_compare_dir=self.tmp_dir,
                    operator="reviewer_1",
                    trigger="auto",
                    side="both",
                    async_mode=False,
                    service=svc,
                    renderer=lambda *_: _make_png_header(600, 800),
                    model_cls=_FakePdfTask,
                )
            self.assertTrue(out["accepted"])
            self.assertEqual(out["status"], "COMPLETED")

            with factory() as s:
                row = s.get(_FakePdfTask, "PC-RUN")
                self.assertEqual(row.result_json["verdict"], "不一致")
                self.assertEqual(row.result_json["diffs"], auth_result["diffs"])
                self.assertEqual(row.result_json["coreChecks"], auth_result["coreChecks"])
                self.assertEqual(row.result_json["documentAi"]["okCount"], 2)
        finally:
            engine.dispose()

    def test_manual_trigger_cannot_bypass_batch_isolation_via_db_provenance(self) -> None:
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker

        from app.models.records import Base
        from app.models.batch import BatchJobItemRow, BatchJobRow
        from app.models.pdf_compare import PdfCompareTaskRow

        db_path = self.tmp_dir / "batch_iso.db"
        engine = create_engine(f"sqlite+pysqlite:///{db_path.as_posix()}", connect_args={"check_same_thread": False})
        try:
            Base.metadata.create_all(engine)
            factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

            now = datetime.now(timezone.utc)
            with factory() as s:
                s.add(
                    BatchJobRow(
                        id="BJ-ISO-1",
                        status="COMPLETED",
                        trigger="manual",
                        s3_prefix="print-verify/",
                        created_at=now,
                        started_at=now,
                        updated_at=now,
                    )
                )
                s.add(
                    PdfCompareTaskRow(
                        id="PC-BATCH-LINKED",
                        created_at=now,
                        updated_at=now,
                        status="succeeded",
                        verdict="不一致",
                        result_json={
                            "verdict": "不一致",
                            "diffs": [{"id": "D1", "diffType": "table_data", "oldPage": 1, "newPage": 1}],
                        },
                    )
                )
                s.add(
                    BatchJobItemRow(
                        id="BJI-ISO-1",
                        job_id="BJ-ISO-1",
                        policy_no="POL-ISO-001",
                        status="COMPLETED",
                        compare_task_id="PC-BATCH-LINKED",
                        created_at=now,
                        updated_at=now,
                    )
                )
                s.commit()

            called = False

            def fail_if_called(*_a: Any):
                nonlocal called
                called = True
                return 200, b"{}"

            cfg = self._cfg(mode=DocumentAIMode.SHADOW, batch_allowed=False)
            svc = DocumentAIService(cfg, provider=PaddleDocumentAIProvider(cfg, transport=fail_if_called))

            with factory() as s:
                out = trigger_task_document_ai(
                    s,
                    factory,
                    task_id="PC-BATCH-LINKED",
                    pdf_compare_dir=self.tmp_dir,
                    operator="reviewer_1",
                    trigger="manual",
                    pages=[1],
                    side="both",
                    is_batch=False,
                    async_mode=False,
                    service=svc,
                    renderer=lambda *_: _make_png_header(600, 800),
                )
            self.assertFalse(out["accepted"])
            self.assertEqual(out["status"], "batch_blocked")
            self.assertFalse(called)
        finally:
            engine.dispose()


if __name__ == "__main__":
    unittest.main(verbosity=2)

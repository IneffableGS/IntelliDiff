"""Phase 4-Final Integrity, Anti-Leakage, Recorded Replay, Real-Mode HTTP & Provenance Tests."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
_BACKEND_DIR = _REPO_ROOT / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))
if str(_REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "scripts"))

from app.services.document_ai.config import DocumentAIConfig  # noqa: E402
from app.services.document_ai.evaluation import (  # noqa: E402
    ExperimentExecutionMode,
    ProviderConfigurationError,
    RealDocumentAIProviderAdapter,
    RecordedReplayProvider,
    RecordingIntegrityError,
    SimulatedMockProvider,
    compute_file_sha256,
    compute_recording_response_sha256,
    evaluate_evidence_provenance,
    merge_profile_experiment_reports,
    predict_sample_blind,
    run_controlled_ablation_suite,
    score_prediction_against_gt,
)
from app.services.document_ai.protocol import DocumentAIMode, DocumentAIProfile  # noqa: E402
from app.services.document_ai.service import DocumentAIService  # noqa: E402
from benchmarks.document_ai_benchmark.build_benchmark import (  # noqa: E402
    BENCHMARK_ROOT,
    build_benchmark_assets,
)
from import_benchmark_samples import import_external_samples  # noqa: E402


class _MockPaddleHttpServer:
    """Ephemeral in-process local HTTP server for testing RealDocumentAIProviderAdapter end-to-end."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        parent = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, _fmt: str, *_args: Any) -> None:
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(length) if length > 0 else b"{}"
                payload = json.loads(raw.decode("utf-8"))
                parent.calls.append({"path": self.path, "fileLen": len(str(payload.get("file") or ""))})
                if self.path == "/ocr":
                    body = json.dumps(
                        {
                            "errorCode": 0,
                            "result": {
                                "ocrResults": [
                                    {
                                        "prunedResult": {
                                            "rec_texts": [
                                                "SCHEDULE OF BENEFITS",
                                                "SumAssured: 200,000.00 RMB",
                                                "WaitingPeriod: 180 days",
                                            ],
                                            "rec_scores": [0.97, 0.96, 0.95],
                                        }
                                    }
                                ]
                            },
                        }
                    ).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(404)
                self.end_headers()

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.port = self._server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> "_MockPaddleHttpServer":
        self._thread.start()
        return self

    def __exit__(self, *_a: Any) -> None:
        self._server.shutdown()
        self._server.server_close()


class TestPhase4FinalIntegrity(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.pdf_dir = self.tmp_dir / "pdfs"
        build_benchmark_assets(metadata_root=BENCHMARK_ROOT, pdf_out_dir=self.pdf_dir, write_metadata=False)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_p0_4_ground_truth_tampering_never_changes_blind_prediction(self) -> None:
        """Tampering EVERY field in GT must produce byte-for-byte identical predictionSha256 & candidates."""
        sid = "DAI-BM-002"
        old_pdf = self.pdf_dir / sid / "old.pdf"
        new_pdf = self.pdf_dir / sid / "new.pdf"

        def _fake_local_ocr(_pdf: Path, _pno: int) -> list[dict[str, Any]]:
            return [{"text": "SCHEDULE OF BENEFITS", "confidence": 0.72}]

        pred1 = predict_sample_blind(
            sample_id=sid,
            old_pdf=old_pdf,
            new_pdf=new_pdf,
            group_id="B",
            execution_mode=ExperimentExecutionMode.SIMULATED_MOCK,
            local_ocr_fn=_fake_local_ocr,
        )
        pred2 = predict_sample_blind(
            sample_id=sid,
            old_pdf=old_pdf,
            new_pdf=new_pdf,
            group_id="B",
            execution_mode=ExperimentExecutionMode.SIMULATED_MOCK,
            local_ocr_fn=_fake_local_ocr,
        )
        self.assertEqual(pred1["predictionSha256"], pred2["predictionSha256"])
        self.assertTrue(pred1["frozenBeforeGroundTruthScoring"])

        # Score the SAME frozen prediction against original GT vs aggressively tampered GT
        orig_gt = json.loads((BENCHMARK_ROOT / "ground_truth" / f"{sid}.json").read_text(encoding="utf-8"))
        tampered_gt = {
            **orig_gt,
            "expectedDifficultPages": [1],
            "referenceNewText": "COMPLETELY_DIFFERENT_TAMPERED_TEXT",
            "expectedNewFields": {"ContNo": "WRONG_999"},
            "expectedNewNumbers": ["999999"],
            "expectedDiffs": [{"diffId": "FAKE-DIFF", "oldToken": "AAA", "newToken": "BBB"}],
        }
        s_orig = score_prediction_against_gt(pred1, orig_gt)
        s_tamp = score_prediction_against_gt(pred1, tampered_gt)
        # Prediction fingerprint is identical; only scores change!
        self.assertEqual(s_orig["predictionSha256"], s_tamp["predictionSha256"])
        self.assertNotEqual(s_orig["recognitionMetrics"]["cer"], s_tamp["recognitionMetrics"]["cer"])
        self.assertEqual(s_tamp["recognitionMetrics"]["fieldAccuracy"], 0.0)
        self.assertEqual(s_tamp["auxiliaryDiffCandidateMetrics"]["tp"], 0)

    def test_p0_3_real_and_recorded_modes_fail_closed_without_valid_provider(self) -> None:
        with self.assertRaises(ProviderConfigurationError):
            run_controlled_ablation_suite(
                benchmark_dir=BENCHMARK_ROOT,
                pdf_dir=self.pdf_dir,
                execution_mode=ExperimentExecutionMode.REAL_INTRANET_MODEL,
                aux_provider=None,
                groups=("C",),
            )
        with self.assertRaises(ProviderConfigurationError):
            run_controlled_ablation_suite(
                benchmark_dir=BENCHMARK_ROOT,
                pdf_dir=self.pdf_dir,
                execution_mode=ExperimentExecutionMode.REAL_INTRANET_MODEL,
                aux_provider=SimulatedMockProvider(),
                groups=("C",),
            )
        with self.assertRaises(ProviderConfigurationError):
            run_controlled_ablation_suite(
                benchmark_dir=BENCHMARK_ROOT,
                pdf_dir=self.pdf_dir,
                execution_mode=ExperimentExecutionMode.RECORDED_REPLAY,
                aux_provider=None,
                groups=("C",),
            )

    def test_p0_2_recorded_replay_integrity_no_mock_fallback_and_honest_latency(self) -> None:
        rec_dir = self.tmp_dir / "recordings"
        rec_dir.mkdir()
        sid = "DAI-BM-002"
        old_pdf = self.pdf_dir / sid / "old.pdf"
        old_sha = compute_file_sha256(old_pdf)
        raw_resp = {
            "errorCode": 0,
            "result": {"ocrResults": [{"prunedResult": {"rec_texts": ["SumAssured: 100,000.00 RMB"], "rec_scores": [0.96]}}]},
        }
        good_rec = {
            "sampleId": sid,
            "sampleSha256": old_sha,
            "side": "old",
            "pageNo": 2,
            "profile": "lightweight",
            "modelVersion": "pp-ocrv5-offline",
            "contractFingerprint": "abc1234567890def",
            "contractVerified": True,
            "originType": "real_intranet_capture",
            "recordedInferenceMs": 3842.5,
            "capturedAt": "2026-12-25T08:00:00Z",
            "rawResponse": raw_resp,
            "responseSha256": compute_recording_response_sha256(raw_resp),
        }
        rec_path = rec_dir / f"{sid}__old__P2__lightweight.json"
        rec_path.write_text(json.dumps(good_rec, ensure_ascii=False), encoding="utf-8")

        provider = RecordedReplayProvider(
            rec_dir,
            active_profile=DocumentAIProfile.LIGHTWEIGHT,
            expected_model_version="pp-ocrv5-offline",
            expected_contract_fingerprint="abc1234567890def",
        )
        ok_receipt = provider.invoke_page(
            sample_id=sid,
            pdf_path=old_pdf,
            sample_sha256=old_sha,
            page_no=2,
            side="old",
            requested_profile=DocumentAIProfile.LIGHTWEIGHT,
        )
        self.assertTrue(ok_receipt.ok)
        self.assertIsNone(ok_receipt.reported_inference_ms)
        self.assertEqual(ok_receipt.recorded_inference_ms, 3842.5)
        self.assertFalse(ok_receipt.is_real_model)

        # Missing recording MUST NOT fall back to mock!
        miss_receipt = provider.invoke_page(
            sample_id=sid,
            pdf_path=old_pdf,
            sample_sha256=old_sha,
            page_no=1,
            side="old",
            requested_profile=DocumentAIProfile.LIGHTWEIGHT,
        )
        self.assertFalse(miss_receipt.ok)
        self.assertEqual(miss_receipt.status, "recording_missing")

        # Tampered responseSha256 MUST fail closed both directly AND through run_controlled_ablation_suite!
        good_rec["rawResponse"]["result"]["ocrResults"][0]["prunedResult"]["rec_texts"][0] = "TAMPERED"
        rec_path.write_text(json.dumps(good_rec, ensure_ascii=False), encoding="utf-8")
        with self.assertRaises(RecordingIntegrityError):
            provider.invoke_page(
                sample_id=sid,
                pdf_path=old_pdf,
                sample_sha256=old_sha,
                page_no=2,
                side="old",
                requested_profile=DocumentAIProfile.LIGHTWEIGHT,
            )
        mini_reg = self.tmp_dir / "tamper_registry.json"
        full_reg = json.loads((BENCHMARK_ROOT / "registry.json").read_text(encoding="utf-8"))
        mini_reg.write_text(
            json.dumps({**full_reg, "samples": [full_reg["samples"][1]]}, ensure_ascii=False),
            encoding="utf-8",
        )
        with self.assertRaises(RecordingIntegrityError):
            run_controlled_ablation_suite(
                benchmark_dir=BENCHMARK_ROOT,
                pdf_dir=self.pdf_dir,
                execution_mode=ExperimentExecutionMode.RECORDED_REPLAY,
                aux_provider=provider,
                local_ocr_fn=lambda _p, _n: [],
                groups=("C",),
                registry_path=mini_reg,
            )

    def test_p0_1_real_mode_http_chain_provenance_remote_busy_profile_guard_and_checkpoint(self) -> None:
        state_file = self.tmp_dir / "docai_state" / "runtime_state.json"
        with _MockPaddleHttpServer() as srv:
            cfg = DocumentAIConfig(
                enabled=True,
                mode=DocumentAIMode.SHADOW,
                base_url=srv.base_url,
                allowed_hosts=("127.0.0.1",),
                profile=DocumentAIProfile.LIGHTWEIGHT,
                state_file_path=str(state_file),
                cache_enabled=False,
            )
            svc = DocumentAIService(cfg)

            # Loopback blocked by default without explicit E2E opt-in
            adapter_strict = RealDocumentAIProviderAdapter(svc, allow_local_loopback_for_e2e=False)
            with self.assertRaises(ProviderConfigurationError):
                adapter_strict.invoke_page(
                    sample_id="DAI-BM-002",
                    pdf_path=self.pdf_dir / "DAI-BM-002" / "old.pdf",
                    sample_sha256=compute_file_sha256(self.pdf_dir / "DAI-BM-002" / "old.pdf"),
                    page_no=2,
                    side="old",
                    requested_profile=DocumentAIProfile.LIGHTWEIGHT,
                )

            # With explicit local E2E opt-in: runs real HTTP, enforces profile mutual exclusion,
            # AND provenance strictly classifies as LOCAL_HTTP_MOCK_E2E (isRealModelEvidence=False)!
            adapter_e2e = RealDocumentAIProviderAdapter(
                svc,
                allow_local_loopback_for_e2e=True,
                raw_archive_dir=self.tmp_dir / "raw_archive",
            )
            ckpt_path = self.tmp_dir / "checkpoint.json"
            # Run subset registry with 1 sample for fast deterministic E2E
            mini_reg = self.tmp_dir / "mini_registry.json"
            full_reg = json.loads((BENCHMARK_ROOT / "registry.json").read_text(encoding="utf-8"))
            mini_reg.write_text(
                json.dumps({**full_reg, "samples": [full_reg["samples"][1]]}, ensure_ascii=False),
                encoding="utf-8",
            )

            report = run_controlled_ablation_suite(
                benchmark_dir=BENCHMARK_ROOT,
                pdf_dir=self.pdf_dir,
                execution_mode=ExperimentExecutionMode.REAL_INTRANET_MODEL,
                aux_provider=adapter_e2e,
                local_ocr_fn=lambda _p, _n: [],
                groups=("B", "C", "D", "E"),
                checkpoint_path=ckpt_path,
                registry_path=mini_reg,
            )
            self.assertEqual(report["verifiedEvidenceTier"], "LOCAL_HTTP_MOCK_E2E")
            self.assertFalse(report["isRealModelEvidence"])
            self.assertGreater(len(srv.calls), 0)
            # Group D requested VL while active profile is lightweight -> all degraded profile_mismatch!
            self.assertEqual(report["groups"]["D"]["evidenceCoverage"]["failedCallRate"], 1.0)

            # Resuming from checkpoint makes ZERO additional HTTP calls
            calls_before_resume = len(srv.calls)
            report_resumed = run_controlled_ablation_suite(
                benchmark_dir=BENCHMARK_ROOT,
                pdf_dir=self.pdf_dir,
                execution_mode=ExperimentExecutionMode.REAL_INTRANET_MODEL,
                aux_provider=adapter_e2e,
                local_ocr_fn=lambda _p, _n: [],
                groups=("B", "C", "D", "E"),
                checkpoint_path=ckpt_path,
                registry_path=mini_reg,
            )
            self.assertEqual(len(srv.calls), calls_before_resume)
            self.assertEqual(report_resumed["groups"]["E"]["completedSamples"], 1)

            # Remote-busy Fail-Closed protection blocks further calls completely
            svc.state_store.mutate(lambda st: st.__setitem__("remoteBusyUncertain", True))
            busy_receipt = adapter_e2e.invoke_page(
                sample_id="DAI-BM-002",
                pdf_path=self.pdf_dir / "DAI-BM-002" / "old.pdf",
                sample_sha256=compute_file_sha256(self.pdf_dir / "DAI-BM-002" / "old.pdf"),
                page_no=2,
                side="old",
                requested_profile=DocumentAIProfile.LIGHTWEIGHT,
            )
            self.assertFalse(busy_receipt.ok)
            self.assertEqual(busy_receipt.status, "server_busy")
            self.assertEqual(len(srv.calls), calls_before_resume)

            # Cross-profile merger combines reports honestly
            merged = merge_profile_experiment_reports([report])
            self.assertFalse(merged["isRealModelEvidence"])
            self.assertIn("E(lightweight)", merged["groups"])

    def test_external_sample_importer_generates_sha_registry_and_templates(self) -> None:
        out_dir = self.tmp_dir / "ext_import"
        reg = import_external_samples(self.pdf_dir, out_dir, doc_type="policy_contract")
        self.assertEqual(reg["sampleCount"], 8)
        self.assertEqual(reg["createdTemplates"], 8)
        self.assertTrue((out_dir / "registry.json").is_file())
        self.assertTrue((out_dir / "ground_truth" / "DAI-BM-001.json").is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)

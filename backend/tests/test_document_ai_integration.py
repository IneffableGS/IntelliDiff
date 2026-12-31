"""Comprehensive unit, contract, Fail-Closed, security & concurrency tests for Document AI adapter layer.

Designed to run cleanly under both `pytest` and pure Python 3.11 stdlib `python3 -m unittest`
with zero external network calls or GPU/model dependencies.
"""

from __future__ import annotations

import json
import struct
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.services.document_ai import (  # noqa: E402
    DocumentAIConfig,
    DocumentAIMode,
    DocumentAIProfile,
    DocumentAIRequest,
    DocumentAIService,
    DocumentAIStatus,
    PaddleDocumentAIProvider,
    PaddleTransportError,
    select_difficult_pages,
)
from app.services.document_ai.security import redact_document_ai_text  # noqa: E402


def _make_png_header(width: int = 800, height: int = 1000) -> bytes:
    """Create minimal valid PNG header bytes for zero-dep dimension probing."""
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


class TestDocumentAIIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.state_file = Path(self._tmp.name) / "doc_ai_state.json"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _cfg(self, **kwargs: Any) -> DocumentAIConfig:
        kwargs.setdefault("state_file_path", str(self.state_file))
        kwargs.setdefault("allowed_hosts", ("127.0.0.1", "10.154.0.54"))
        return DocumentAIConfig(**kwargs)

    def test_off_mode_makes_zero_external_calls(self) -> None:
        calls: list[str] = []

        def transport(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
            calls.append(url)
            return 200, b"{}"

        cfg = self._cfg(
            enabled=False,
            mode=DocumentAIMode.OFF,
            base_url="http://127.0.0.1:8080",
        )
        svc = DocumentAIService(cfg, provider=PaddleDocumentAIProvider(cfg, transport=transport))
        res = svc.parse_page(
            DocumentAIRequest(
                request_id="REQ-OFF-1",
                image_bytes=_make_png_header(),
                filename="page1.png",
                profile=DocumentAIProfile.LIGHTWEIGHT,
            )
        )
        self.assertEqual(res.status, DocumentAIStatus.DISABLED)
        self.assertFalse(res.degraded)
        self.assertEqual(calls, [])

    def test_pp_ocrv5_lightweight_mock_parse_and_cache_isolation(self) -> None:
        calls: list[tuple[str, dict[str, Any]]] = []

        def transport(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
            payload = json.loads(body.decode("utf-8")) if body else {}
            calls.append((url, payload))
            resp = {
                "errorCode": 0,
                "errorMsg": "Success",
                "result": {
                    "ocrResults": [
                        {
                            "prunedResult": {
                                "rec_texts": ["保单号：202612250001", "基本保险金额：100,000.00元"],
                                "rec_scores": [0.985, 0.962],
                                "rec_boxes": [[40, 80, 320, 104], [40, 120, 360, 144]],
                            }
                        }
                    ]
                },
            }
            return 200, json.dumps(resp).encode("utf-8")

        cfg = self._cfg(
            enabled=True,
            mode=DocumentAIMode.SHADOW,
            base_url="http://10.154.0.54:8080",
            auth_token="SECRET_TOKEN_XYZ",
            profile=DocumentAIProfile.LIGHTWEIGHT,
            cache_enabled=True,
        )
        clock = FakeClock()
        svc = DocumentAIService(cfg, provider=PaddleDocumentAIProvider(cfg, transport=transport), clock=clock)
        img = _make_png_header(600, 800)

        res1 = svc.parse_page(DocumentAIRequest(request_id="R1", image_bytes=img, filename="p1.png"))
        self.assertTrue(res1.ok)
        self.assertFalse(res1.cache_hit)
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0][0].endswith("/ocr"))
        self.assertEqual(len(res1.pages), 1)
        self.assertEqual(len(res1.pages[0].text_blocks), 2)
        self.assertIn("202612250001", res1.pages[0].raw_text)

        res2 = svc.parse_page(DocumentAIRequest(request_id="R2", image_bytes=img, filename="p1.png"))
        self.assertTrue(res2.ok)
        self.assertTrue(res2.cache_hit)
        self.assertEqual(len(calls), 1)

        clock.advance(cfg.cache_ttl_seconds + 5)
        res3 = svc.parse_page(DocumentAIRequest(request_id="R3", image_bytes=img, filename="p1.png"))
        self.assertTrue(res3.ok)
        self.assertFalse(res3.cache_hit)
        self.assertEqual(len(calls), 2)

    def test_vl_layout_parsing_enforces_return_markdown_images_false_and_sync_guard(self) -> None:
        captured: list[dict[str, Any]] = []

        def transport(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
            payload = json.loads(body.decode("utf-8")) if body else {}
            captured.append({"url": url, "payload": payload})
            resp = {
                "errorCode": 0,
                "result": {
                    "layoutParsingResults": [
                        {
                            "markdown": {"text": "# 保险责任\n| 年度 | 现金价值 |\n|---|---|\n| 1 | 5000 |"},
                            "prunedResult": {
                                "parsing_res_list": [
                                    {"block_label": "title", "block_content": "保险责任", "block_bbox": [40, 40, 200, 70], "score": 0.97},
                                    {"block_label": "table", "block_content": "<table><tr><td>1</td><td>5000</td></tr></table>", "block_bbox": [40, 90, 500, 300], "score": 0.94},
                                ]
                            },
                        }
                    ]
                },
            }
            return 200, json.dumps(resp).encode("utf-8")

        cfg = self._cfg(
            enabled=True,
            mode=DocumentAIMode.SHADOW,
            base_url="http://10.154.0.54:8080",
            profile=DocumentAIProfile.VL,
            vl_allowed_in_sync=False,
        )
        svc = DocumentAIService(cfg, provider=PaddleDocumentAIProvider(cfg, transport=transport))
        req = DocumentAIRequest(
            request_id="VL-1",
            image_bytes=_make_png_header(1000, 1400),
            filename="complex_table.png",
            profile=DocumentAIProfile.VL,
        )

        blocked = svc.parse_page(req, is_sync_interactive=True)
        self.assertEqual(blocked.status, DocumentAIStatus.PROFILE_MISMATCH)
        self.assertTrue(blocked.degraded)
        self.assertEqual(len(captured), 0)

        ok_res = svc.parse_page(req, is_sync_interactive=False)
        self.assertTrue(ok_res.ok)
        self.assertEqual(len(captured), 1)
        self.assertTrue(captured[0]["url"].endswith("/layout-parsing"))
        self.assertIs(captured[0]["payload"]["returnMarkdownImages"], False)
        self.assertEqual(len(ok_res.pages[0].tables), 1)
        self.assertEqual(len(ok_res.pages[0].text_blocks), 1)

    def test_batch_isolation_blocks_external_calls_by_default(self) -> None:
        called = False

        def transport(*_a: Any):
            nonlocal called
            called = True
            return 200, b"{}"

        cfg = self._cfg(
            enabled=True,
            mode=DocumentAIMode.SHADOW,
            base_url="http://10.154.0.54:8080",
            batch_allowed=False,
        )
        svc = DocumentAIService(cfg, provider=PaddleDocumentAIProvider(cfg, transport=transport))
        res = svc.parse_page(
            DocumentAIRequest(
                request_id="BATCH-1",
                image_bytes=_make_png_header(),
                filename="batch_p1.png",
                is_batch=True,
            )
        )
        self.assertEqual(res.status, DocumentAIStatus.BATCH_BLOCKED)
        self.assertFalse(called)

    def test_security_rejects_remote_urls_and_oversized_pixels_and_redacts_secrets(self) -> None:
        cfg = self._cfg(
            enabled=True,
            mode=DocumentAIMode.SHADOW,
            base_url="http://10.154.0.54:8080",
            auth_token="SUPER_SECRET_TOKEN_999",
            max_image_pixels=1_000_000,
        )
        svc = DocumentAIService(cfg)

        r_url = svc.parse_page(
            DocumentAIRequest(
                request_id="SEC-1",
                image_bytes=_make_png_header(100, 100),
                filename="page.png",
                remote_url="http://169.254.169.254/latest/meta-data/",
            )
        )
        self.assertEqual(r_url.status, DocumentAIStatus.INPUT_REJECTED)
        self.assertTrue(r_url.degraded)

        r_px = svc.parse_page(
            DocumentAIRequest(
                request_id="SEC-2",
                image_bytes=_make_png_header(2000, 2000),
                filename="huge.png",
            )
        )
        self.assertEqual(r_px.status, DocumentAIStatus.INPUT_REJECTED)

        pub = cfg.to_public_dict()
        self.assertNotIn("SUPER_SECRET_TOKEN_999", json.dumps(pub))
        redacted = redact_document_ai_text(
            "Authorization=SUPER_SECRET_TOKEN_999 ID=110101199001011234 payload=" + ("A" * 160),
            secrets=("SUPER_SECRET_TOKEN_999",),
        )
        self.assertNotIn("SUPER_SECRET_TOKEN_999", redacted)
        self.assertNotIn("19900101", redacted)
        self.assertIn("[BASE64_REDACTED]", redacted)

    def test_partial_pages_timeout_post_timeout_cooldown_and_circuit_breaker(self) -> None:
        clock = FakeClock()
        mode_flag = {"behavior": "partial"}

        def transport(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
            if mode_flag["behavior"] == "partial":
                return 200, json.dumps({"errorCode": 0, "result": {"ocrResults": []}}).encode("utf-8")
            if mode_flag["behavior"] == "timeout":
                raise PaddleTransportError("请求超时（30.0s）", is_timeout=True)
            return 200, json.dumps(
                {"errorCode": 0, "result": {"ocrResults": [{"rec_texts": ["恢复正常"], "rec_scores": [0.99]}]}}
            ).encode("utf-8")

        cfg = self._cfg(
            enabled=True,
            mode=DocumentAIMode.SHADOW,
            base_url="http://10.154.0.54:8080",
            cb_failure_threshold=2,
            cb_recovery_seconds=60.0,
            post_timeout_cooldown_seconds=30.0,
            cache_enabled=False,
        )
        svc = DocumentAIService(cfg, provider=PaddleDocumentAIProvider(cfg, transport=transport), clock=clock, epoch_clock=clock)
        req = DocumentAIRequest(request_id="FC-1", image_bytes=_make_png_header(), filename="p1.png", expected_pages=1)

        r1 = svc.parse_page(req)
        self.assertEqual(r1.status, DocumentAIStatus.AI_PARTIAL)
        self.assertTrue(r1.degraded)

        mode_flag["behavior"] = "timeout"
        r2 = svc.parse_page(req)
        self.assertEqual(r2.status, DocumentAIStatus.AI_TIMEOUT)
        self.assertTrue(r2.degraded)

        # Phase 2 Fail-Closed: timeout marks remoteBusyUncertain=True, blocking before circuit breaker
        r3_busy = svc.parse_page(req)
        self.assertEqual(r3_busy.status, DocumentAIStatus.SERVER_BUSY)

        # Once admin confirms remote host is idle, open circuit breaker still protects until recovery window
        svc.acknowledge_remote_idle(
            operator="admin",
            reason="已确认远端超时推理任务结束",
            evidence="status.sh idle, ps empty",
        )
        r3_cb = svc.parse_page(req)
        self.assertEqual(r3_cb.status, DocumentAIStatus.CIRCUIT_OPEN)

        clock.advance(65.0)
        mode_flag["behavior"] = "ok"
        r4 = svc.parse_page(req)
        self.assertTrue(r4.ok)
        self.assertEqual(svc.get_diagnostics_snapshot()["circuitBreaker"]["state"], "closed")

    def test_single_concurrency_and_bounded_queue_fast_fail(self) -> None:
        started = threading.Event()
        release = threading.Event()

        def slow_transport(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
            started.set()
            release.wait(timeout=3.0)
            return 200, json.dumps(
                {"errorCode": 0, "result": {"ocrResults": [{"rec_texts": ["ok"], "rec_scores": [0.95]}]}}
            ).encode("utf-8")

        cfg = self._cfg(
            enabled=True,
            mode=DocumentAIMode.SHADOW,
            base_url="http://10.154.0.54:8080",
            max_concurrency=1,
            queue_maxsize=0,
            cache_enabled=False,
        )
        svc = DocumentAIService(cfg, provider=PaddleDocumentAIProvider(cfg, transport=slow_transport))
        req = DocumentAIRequest(request_id="CONC-1", image_bytes=_make_png_header(), filename="p1.png")

        res_holder: list[Any] = []
        t = threading.Thread(target=lambda: res_holder.append(svc.parse_page(req)))
        t.start()
        self.assertTrue(started.wait(timeout=2.0))

        r_reject = svc.parse_page(req)
        self.assertEqual(r_reject.status, DocumentAIStatus.QUEUE_FULL)
        self.assertTrue(r_reject.degraded)

        release.set()
        t.join(timeout=3.0)
        self.assertEqual(len(res_holder), 1)
        self.assertTrue(res_holder[0].ok)

    def test_shadow_and_assist_overlay_never_mutates_deterministic_verdict_or_core_checks(self) -> None:
        deterministic = {
            "verdict": "不一致",
            "verdictCode": "FAIL",
            "diffs": [{"id": "DIFF-0001", "diffType": "numeric", "risk": "high", "oldText": "100,000", "newText": "200,000"}],
            "coreChecks": [{"fieldKey": "Amnt", "status": "NEW_PLATFORM_ERR"}],
        }
        cfg = self._cfg(enabled=True, mode=DocumentAIMode.SHADOW, base_url="http://10.154.0.54:8080")
        svc = DocumentAIService(cfg)

        degraded_res = svc.parse_page(
            DocumentAIRequest(
                request_id="OV-1",
                image_bytes=_make_png_header(),
                filename="p1.png",
                remote_url="http://evil.local/x.png",
            )
        )
        merged = svc.apply_document_ai_overlay(deterministic, [degraded_res])
        self.assertEqual(merged["verdict"], "不一致")
        self.assertEqual(merged["verdictCode"], "FAIL")
        self.assertEqual(merged["diffs"], deterministic["diffs"])
        self.assertEqual(merged["coreChecks"], deterministic["coreChecks"])
        self.assertTrue(merged["documentAi"]["applied"])
        self.assertFalse(merged["documentAi"]["verdictMutated"])
        self.assertEqual(merged["documentAi"]["degradedCount"], 1)

    def test_difficult_page_selector_skips_healthy_native_pages(self) -> None:
        pages = [
            {"pageNumber": 1, "textExtractable": True, "garbledNativeText": False, "needsOcr": False, "tables": []},
            {"pageNumber": 2, "textExtractable": False, "needsOcr": True, "tables": []},
            {"pageNumber": 3, "textExtractable": True, "garbledNativeText": True, "tables": []},
            {"pageNumber": 4, "textExtractable": True, "ocrBlocks": [{"confidence": 0.62}], "tables": []},
            {"pageNumber": 5, "textExtractable": True, "tables": [{"id": "t1"}, {"id": "t2"}]},
        ]
        selected = select_difficult_pages(pages, max_pages=3)
        self.assertEqual([s["pageNumber"] for s in selected], [3, 2, 4])

    def test_from_env_safe_defaults_and_health_check(self) -> None:
        default_cfg = DocumentAIConfig.from_env({})
        self.assertFalse(default_cfg.enabled)
        self.assertEqual(default_cfg.effective_mode, DocumentAIMode.OFF)
        self.assertEqual(default_cfg.profile, DocumentAIProfile.LIGHTWEIGHT)
        self.assertEqual(default_cfg.max_concurrency, 1)
        self.assertFalse(default_cfg.batch_allowed)
        self.assertFalse(default_cfg.vl_allowed_in_sync)

        def health_transport(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
            self.assertEqual(method, "GET")
            self.assertTrue(url.endswith("/health"))
            return 200, json.dumps({"errorCode": 0, "errorMsg": "Healthy"}).encode("utf-8")

        cfg = self._cfg(
            enabled=True,
            mode=DocumentAIMode.SHADOW,
            base_url="http://127.0.0.1:8080",
            profile=DocumentAIProfile.LIGHTWEIGHT,
        )
        svc = DocumentAIService(cfg, provider=PaddleDocumentAIProvider(cfg, transport=health_transport))
        h = svc.check_health(force_probe=True)
        self.assertTrue(h.reachable)
        self.assertTrue(h.healthy)
        self.assertEqual(h.status_code, 200)

    def test_remote_404_maps_to_profile_mismatch_fail_closed(self) -> None:
        def transport_404(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
            return 404, b'{"detail":"Not Found"}'

        cfg = self._cfg(
            enabled=True,
            mode=DocumentAIMode.ASSIST,
            base_url="http://127.0.0.1:8080",
            profile=DocumentAIProfile.LIGHTWEIGHT,
        )
        svc = DocumentAIService(cfg, provider=PaddleDocumentAIProvider(cfg, transport=transport_404))
        res = svc.parse_page(DocumentAIRequest(request_id="P404", image_bytes=_make_png_header(), filename="p1.png"))
        self.assertEqual(res.status, DocumentAIStatus.PROFILE_MISMATCH)
        self.assertTrue(res.degraded)


if __name__ == "__main__":
    unittest.main(verbosity=2)

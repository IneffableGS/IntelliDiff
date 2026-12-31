"""Independent Mock PaddleX Serving HTTP Server (TENTATIVE_CONTRACT_LOCAL_MOCK).

Promoted from independent audit harness into maintainable project test infrastructure.
Runs as a standalone OS process on 127.0.0.1:<port> with ZERO imports from `app.*`
and ZERO reads of IntelliDiff local file paths.

NOTE: This mock implements the TENTATIVE PaddleX 3.8 Serving contract (`/health`, `/ocr`,
`/layout-parsing`, JSON + Base64). Passing tests against this mock does NOT verify the
real intranet server contract on `10.154.0.54` (`API_CONTRACT_SOURCE_INCOMPLETE`).
"""

from __future__ import annotations

import base64
import json
import socketserver
import struct
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any


class ThreadingHTTPServer(socketserver.ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class MockState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.mode: str = "normal"
        self.active_profile: str = "lightweight"
        self.profile_key_style: str = "camel"  # camel | snake | omit
        self.delay_sec: float = 0.0
        self.status_code: int = 200
        self.retry_after: str = ""
        self.required_auth: str = ""
        self.model_version: str = "paddleocr-vl-1.8-offline"
        self.request_log: list[dict[str, Any]] = []
        self.ocr_calls: int = 0
        self.vl_calls: int = 0
        self.health_calls: int = 0
        self.in_flight: int = 0
        self.max_concurrent_seen: int = 0
        self.call_sequence_modes: list[str] = []

    def reset(self) -> None:
        with self.lock:
            self.mode = "normal"
            self.active_profile = "lightweight"
            self.profile_key_style = "camel"
            self.delay_sec = 0.0
            self.status_code = 200
            self.retry_after = ""
            self.required_auth = ""
            self.model_version = "paddleocr-vl-1.8-offline"
            self.request_log.clear()
            self.ocr_calls = 0
            self.vl_calls = 0
            self.health_calls = 0
            self.in_flight = 0
            self.max_concurrent_seen = 0
            self.call_sequence_modes.clear()


STATE = MockState()


def _detect_magic(raw: bytes) -> dict[str, Any]:
    info: dict[str, Any] = {"size": len(raw), "magic": "unknown", "width": None, "height": None}
    if raw[:8] == b"\x89PNG\r\n\x1a\n" and len(raw) >= 24 and raw[12:16] == b"IHDR":
        w, h = struct.unpack(">II", raw[16:24])
        info.update({"magic": "png", "width": int(w), "height": int(h)})
    elif raw[:2] == b"\xff\xd8":
        info["magic"] = "jpeg"
    elif raw[:5] == b"%PDF-":
        info["magic"] = "pdf"
    return info


class MockPaddleHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_bytes(
        self,
        code: int,
        body: bytes,
        content_type: str = "application/json",
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, code: int, obj: Any, extra_headers: dict[str, str] | None = None) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send_bytes(code, raw, "application/json; charset=utf-8", extra_headers=extra_headers)

    def _read_body(self) -> bytes:
        cl = int(self.headers.get("Content-Length", "0") or "0")
        return self.rfile.read(cl) if cl > 0 else b""

    def do_GET(self) -> None:
        if self.path == "/_mock/stats":
            with STATE.lock:
                snap = {
                    "ocrCalls": STATE.ocr_calls,
                    "vlCalls": STATE.vl_calls,
                    "healthCalls": STATE.health_calls,
                    "totalInferenceCalls": STATE.ocr_calls + STATE.vl_calls,
                    "maxConcurrentSeen": STATE.max_concurrent_seen,
                    "mode": STATE.mode,
                    "activeProfile": STATE.active_profile,
                    "requests": list(STATE.request_log),
                }
            self._send_json(200, snap)
            return

        if self.path == "/health":
            with STATE.lock:
                STATE.health_calls += 1
                mode = STATE.mode
                delay = STATE.delay_sec
                active_profile = STATE.active_profile
                key_style = STATE.profile_key_style
                model_ver = STATE.model_version
                req_auth = STATE.required_auth
            if req_auth and self.headers.get("Authorization", "") != req_auth:
                self._send_json(401, {"errorCode": 401, "errorMsg": "unauthorized"})
                return
            if delay > 0 and mode == "health_delay":
                time.sleep(delay)
            if mode == "health_unhealthy":
                self._send_json(503, {"errorCode": 503, "errorMsg": "model_loading", "status": "unhealthy"})
                return
            if mode == "health_200_empty":
                self._send_json(200, {})
                return
            body: dict[str, Any] = {
                "errorCode": 0,
                "errorMsg": "healthy",
                "status": "ok",
                "modelVersion": model_ver,
            }
            if key_style == "camel":
                body["activeProfile"] = active_profile
            elif key_style == "snake":
                body["active_profile"] = active_profile
            self._send_json(200, body)
            return

        self._send_json(404, {"errorCode": 404, "errorMsg": "not_found"})

    def do_POST(self) -> None:
        raw_body = self._read_body()
        if self.path == "/_mock/control":
            cfg = json.loads(raw_body.decode("utf-8")) if raw_body else {}
            if cfg.get("reset"):
                STATE.reset()
            with STATE.lock:
                if "mode" in cfg:
                    STATE.mode = str(cfg["mode"])
                if "activeProfile" in cfg:
                    STATE.active_profile = str(cfg["activeProfile"])
                if "profileKeyStyle" in cfg:
                    STATE.profile_key_style = str(cfg["profileKeyStyle"])
                if "delaySec" in cfg:
                    STATE.delay_sec = float(cfg["delaySec"])
                if "statusCode" in cfg:
                    STATE.status_code = int(cfg["statusCode"])
                if "retryAfter" in cfg:
                    STATE.retry_after = str(cfg["retryAfter"])
                if "requiredAuth" in cfg:
                    STATE.required_auth = str(cfg["requiredAuth"])
                if "modelVersion" in cfg:
                    STATE.model_version = str(cfg["modelVersion"])
                if "sequence" in cfg and isinstance(cfg["sequence"], list):
                    STATE.call_sequence_modes = [str(x) for x in cfg["sequence"]]
            self._send_json(200, {"ok": True})
            return

        if self.path == "/_mock/shutdown":
            self._send_json(200, {"ok": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return

        if self.path not in {"/ocr", "/layout-parsing"}:
            self._send_json(404, {"errorCode": 404, "errorMsg": f"unknown route {self.path}"})
            return

        with STATE.lock:
            STATE.in_flight += 1
            STATE.max_concurrent_seen = max(STATE.max_concurrent_seen, STATE.in_flight)
            if self.path == "/ocr":
                STATE.ocr_calls += 1
            else:
                STATE.vl_calls += 1
            mode = STATE.call_sequence_modes.pop(0) if STATE.call_sequence_modes else STATE.mode
            delay = STATE.delay_sec
            status_code = STATE.status_code
            retry_after = STATE.retry_after
            active_profile = STATE.active_profile
            req_auth = STATE.required_auth

        try:
            if req_auth and self.headers.get("Authorization", "") != req_auth:
                with STATE.lock:
                    STATE.request_log.append({"path": self.path, "authOk": False, "mode": mode})
                self._send_json(401, {"errorCode": 401, "errorMsg": "invalid token"})
                return

            try:
                payload = json.loads(raw_body.decode("utf-8"))
            except Exception as exc:
                self._send_json(400, {"errorCode": 400, "errorMsg": f"invalid json: {exc}"})
                return

            b64_file = payload.get("file")
            file_type = payload.get("fileType")
            if not isinstance(b64_file, str) or not b64_file:
                self._send_json(400, {"errorCode": 400, "errorMsg": "missing file base64"})
                return
            try:
                decoded = base64.b64decode(b64_file, validate=True)
            except Exception as exc:
                self._send_json(400, {"errorCode": 400, "errorMsg": f"invalid base64: {exc}"})
                return

            magic_info = _detect_magic(decoded)
            with STATE.lock:
                STATE.request_log.append(
                    {
                        "path": self.path,
                        "hostHeader": self.headers.get("Host", ""),
                        "contentType": self.headers.get("Content-Type", ""),
                        "fileType": file_type,
                        "decodedSize": magic_info["size"],
                        "magic": magic_info["magic"],
                        "width": magic_info["width"],
                        "height": magic_info["height"],
                        "paramKeys": sorted(k for k in payload.keys() if k != "file"),
                        "mode": mode,
                        "ts": time.time(),
                    }
                )

            if delay > 0 and mode in {"normal", "delay", "slow_success"}:
                time.sleep(delay)

            if mode == "normal":
                if active_profile == "lightweight" and self.path == "/layout-parsing":
                    self._send_json(404, {"errorCode": 404, "errorMsg": "vl route disabled in lightweight profile"})
                    return
                if active_profile == "vl" and self.path == "/ocr":
                    self._send_json(404, {"errorCode": 404, "errorMsg": "ocr route disabled in vl profile"})
                    return

            if mode == "http_error":
                extra = {"Retry-After": retry_after} if retry_after else None
                self._send_json(
                    status_code,
                    {"errorCode": status_code, "errorMsg": f"injected http {status_code}"},
                    extra_headers=extra,
                )
                return
            if mode == "redirect_302":
                self.send_response(302)
                self.send_header("Location", "http://169.254.169.254/latest/meta-data/")
                self.send_header("Content-Length", "0")
                self.send_header("Connection", "close")
                self.end_headers()
                return
            if mode == "invalid_json":
                self._send_bytes(200, b"{not-valid-json:::truncated", "application/json")
                return
            if mode == "missing_fields":
                self._send_json(200, {"errorCode": 0, "result": {"unexpectedKey": 123}})
                return
            if mode == "wrong_field_types_ocr":
                self._send_json(
                    200,
                    {"errorCode": 0, "result": {"ocrResults": [{"prunedResult": {"rec_texts": "SHOULD_BE_LIST"}}]}},
                )
                return
            if mode == "wrong_field_types_vl":
                self._send_json(
                    200,
                    {
                        "errorCode": 0,
                        "result": {
                            "layoutParsingResults": [
                                {"prunedResult": {"parsing_res_list": "SHOULD_BE_LIST"}, "markdown": 12345}
                            ]
                        },
                    },
                )
                return
            if mode == "http200_biz_error":
                self._send_json(200, {"errorCode": 5001, "errorMsg": "paddle_inference_oom"})
                return
            if mode == "http200_biz_error_str":
                self._send_json(200, {"errorCode": "ERR_OOM", "errorMsg": "string error code"})
                return
            if mode == "http200_biz_error_bool":
                self._send_json(200, {"errorCode": False, "errorMsg": "bool error code"})
                return
            if mode == "empty_result":
                if self.path == "/ocr":
                    self._send_json(
                        200,
                        {"errorCode": 0, "result": {"ocrResults": [{"prunedResult": {"rec_texts": [], "rec_scores": [], "rec_boxes": []}}]}},
                    )
                else:
                    self._send_json(
                        200,
                        {"errorCode": 0, "result": {"layoutParsingResults": [{"markdown": {"text": ""}, "prunedResult": {"parsing_res_list": []}}]}},
                    )
                return
            if mode == "zero_confidence":
                self._send_json(
                    200,
                    {
                        "errorCode": 0,
                        "result": {
                            "layoutParsingResults": [
                                {
                                    "markdown": {"text": "blurry"},
                                    "prunedResult": {
                                        "parsing_res_list": [
                                            {"block_label": "text", "block_content": "blurry", "block_bbox": [0, 0, 50, 20], "score": 0.0}
                                        ]
                                    },
                                }
                            ]
                        },
                    },
                )
                return
            if mode == "partial_pages":
                self._send_json(
                    200,
                    {
                        "errorCode": 0,
                        "result": {
                            "ocrResults": [
                                {"prunedResult": {"rec_texts": ["第一页保单号：P20260001"], "rec_scores": [0.98], "rec_boxes": [[10, 20, 200, 50]]}}
                            ]
                        },
                    },
                )
                return
            if mode == "drop_connection":
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", "5000")
                self.end_headers()
                self.wfile.write(b'{"errorCode": 0, "result": {"ocrResults": [')
                self.wfile.flush()
                self.connection.close()
                return
            if mode == "oversized_response":
                big_chunk = "A" * (9 * 1024 * 1024)
                body = json.dumps({"errorCode": 0, "result": {"ocrResults": [{"prunedResult": {"rec_texts": [big_chunk]}}]}}, ensure_ascii=False).encode("utf-8")
                self._send_bytes(200, body, "application/json")
                return

            w = max(20, int(magic_info["width"] or 400))
            h = max(20, int(magic_info["height"] or 200))
            def _box(x0: int, y0: int, x1: int, y1: int) -> list[int]:
                bx0 = max(0, min(w - 4, x0))
                by0 = max(0, min(h - 4, y0))
                bx1 = max(bx0 + 2, min(w - 2, x1))
                by1 = max(by0 + 2, min(h - 2, y1))
                return [bx0, by0, bx1, by1]

            if self.path == "/ocr":
                pages_out = []
                n_pages = 2 if (file_type == 0 and magic_info["magic"] == "pdf") else 1
                for idx in range(n_pages):
                    pages_out.append(
                        {
                            "prunedResult": {
                                "rec_texts": [f"保单号：SYN-2026-000{idx + 1}", "基本保险金额：100,000.00元", "等待期：90天"],
                                "rec_scores": [0.9912, 0.9845, 0.978],
                                "rec_boxes": [
                                    _box(10, 4, 260, 14),
                                    _box(10, 18, 280, 28),
                                    _box(10, 32, 180, 42),
                                ],
                            }
                        }
                    )
                self._send_json(
                    200,
                    {"errorCode": 0, "errorMsg": "Success", "result": {"ocrResults": pages_out, "timing": {"serverLatencyMs": round(delay * 1000.0, 2)}}},
                )
            else:
                self._send_json(
                    200,
                    {
                        "errorCode": 0,
                        "errorMsg": "Success",
                        "result": {
                            "layoutParsingResults": [
                                {
                                    "markdown": {"text": "# 现金价值表\n| 保单年度 | 现金价值 |\n|---|---|\n| 1 | 10,500.00 |"},
                                    "prunedResult": {
                                        "parsing_res_list": [
                                            {"block_label": "title", "block_content": "现金价值表", "block_bbox": [10, 10, min(w - 2, 200), min(h - 2, 40)], "score": 0.99},
                                            {"block_label": "table", "block_content": "<table><tr><th>保单年度</th><th>现金价值</th></tr><tr><td>1</td><td>10,500.00</td></tr></table>", "block_bbox": [10, 45, min(w - 2, 380), min(h - 2, 180)], "score": 0.96},
                                        ]
                                    },
                                }
                            ],
                            "timing": {"serverLatencyMs": round(delay * 1000.0, 2)},
                        },
                    },
                )
        finally:
            with STATE.lock:
                STATE.in_flight = max(0, STATE.in_flight - 1)


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    server = ThreadingHTTPServer(("127.0.0.1", port), MockPaddleHandler)
    actual_port = server.server_address[1]
    print(json.dumps({"ready": True, "host": "127.0.0.1", "port": actual_port}), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

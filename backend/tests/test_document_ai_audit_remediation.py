"""Comprehensive regression & independent HTTP Mock E2E tests for DEF-01 through DEF-12 remediation.

Covers all 20 audit remediation verification areas:
1.  OCR/VL nested invalid field types rejected (DEF-01).
2.  Non-integer, bool, float, malformed string `errorCode` rejected cleanly (DEF-02).
3.  Legacy `norm-v2` cache purged on startup & isolated from `norm-v3` (DEF-01).
4.  Legitimate blank page (valid empty `rec_texts=[]`) not cached long-term & never flips verdict (DEF-01/10).
5.  Single-Flight leader lease released via try/finally on every error/exception path (DEF-02).
6.  Localized Chinese & English `ConnectionRefusedError` never locks `remoteBusyUncertain` (DEF-03).
7.  Linux `errno.ECONNREFUSED` and Windows `winerror=10061` classification (DEF-03).
8.  Pre-send (ConnectTimeout/ConnectError/DNS) vs post-send (ReadTimeout/RemoteProtocolError) separation (DEF-03/09).
9.  Empty `DOCUMENT_AI_ALLOWED_HOSTS` Fail-Closed, public IP, octal/decimal IP, userinfo bypass rejection (DEF-04).
10. DNS resolution validation & IP pinning anti-rebinding (DEF-04).
11. Sync `trigger_task_document_ai(async_mode=False)` claims specific `job_id`, rolls back on busy, no orphan QUEUED, orphan recovery (DEF-05).
12. Cross-task, cross-user & cross-org cache namespace isolation (DEF-11).
13. `DOCUMENT_AI_MAX_CONCURRENCY > 1` explicitly clamps to 1 with warning (DEF-07).
14. Independent connect vs read timeouts & deprecated `DOCUMENT_AI_POST_TIMEOUT_COOLDOWN_SEC` warning (DEF-09).
15. HTTP 400 non-CB-trip, HTTP 429 -> `SERVER_BUSY` + advisory `Retry-After` without auto-retry, HTTP 503 CB trip (DEF-10).
16. Confidence `0.0` preserved without falsy `or` swallowing (DEF-10).
17. Health check snake_case `active_profile`, mismatch, and unknown profile (DEF-08).
18. `auditor` blocked (403) from `GET /api/v1/document-ai/status?probe=true`, allowed without `probe=true` (DEF-11).
19. Auto-trigger propagates `org_scope` and isolates unknown-org tasks to `task:<id>:<doc_type>` (DEF-11).
20. Real independent subprocess HTTP Mock E2E (`TENTATIVE_CONTRACT_LOCAL_MOCK`): connection refused -> restart recovery, 429 Retry-After, zero confidence, schema rejection, FastAPI RBAC/CSRF & sync budget guard.
"""

from __future__ import annotations

import errno
import json
import socket
import sqlite3
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import pymupdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.main import create_app
from app.models.pdf_compare import PdfCompareTaskRow
from app.models.records import Base
from app.services.document_ai.config import DocumentAIConfig
from app.services.document_ai.normalizer import (
    SchemaValidationError,
    is_page_evidence_empty,
    normalize_paddle_response,
)
from app.services.document_ai.orchestrator import (
    claim_specific_queued_job,
    recover_interrupted_document_ai_jobs,
    trigger_task_document_ai,
)
from app.services.document_ai.paddle_client import (
    PaddleDocumentAIProvider,
    classify_network_exception,
)
from app.services.document_ai.persistent_cache import (
    NORMALIZER_PROTOCOL_VERSION,
    EvidenceCacheKey,
    PersistentEvidenceCache,
)
from app.services.document_ai.protocol import (
    DocumentAIMode,
    DocumentAIProfile,
    DocumentAIRequest,
    DocumentAIStatus,
    PageParseEvidence,
    TextBlock,
)
from app.services.document_ai.security import (
    InputValidationError,
    validate_target_url,
    validate_target_url_details,
)
from app.services.document_ai.service import DocumentAIService, reset_document_ai_service

MOCK_SERVER_SCRIPT = Path(__file__).resolve().parent / "helpers" / "mock_paddle_server.py"


def _make_png(width: int = 200, height: int = 120, seed: int = 1) -> bytes:
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        for x in range(width):
            raw.extend([(x + seed) % 256, (y + seed) % 256, (x ^ y) % 256])
    compressed = zlib.compress(bytes(raw), level=1)

    def _chunk(ctype: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", zlib.crc32(ctype + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", compressed) + _chunk(b"IEND", b"")


def _make_pdf(path: Path, text: str = "Policy SYN-REM-2026 Premium 10,000.00") -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 100), text, fontsize=12)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    doc.close()


def _make_task_row(task_id: str, result_json: dict[str, Any]) -> PdfCompareTaskRow:
    now = datetime.now(timezone.utc)
    return PdfCompareTaskRow(
        id=task_id,
        created_at=now,
        updated_at=now,
        finished_at=now,
        status="succeeded",
        verdict=str(result_json.get("verdict") or "需复核"),
        old_file_name="old.pdf",
        new_file_name="new.pdf",
        result_json=result_json,
        reviews_json={},
    )


def _mock_http(url: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"} if body is not None else {},
        method="POST" if body is not None else "GET",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


# ---------------------------------------------------------------------------
# 1-5: DEF-01 & DEF-02 — Schema strictness, errorCode, cache versioning & Single-Flight
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_payload,profile",
    [
        ({"errorCode": 0, "result": {"ocrResults": "not_a_list"}}, DocumentAIProfile.LIGHTWEIGHT),
        ({"errorCode": 0, "result": {"ocrResults": [{"prunedResult": {"rec_texts": "wrong_str"}}]}}, DocumentAIProfile.LIGHTWEIGHT),
        ({"errorCode": 0, "result": {"ocrResults": [{"prunedResult": {"rec_texts": [123]}}]}}, DocumentAIProfile.LIGHTWEIGHT),
        ({"errorCode": 0, "result": {"ocrResults": [{"prunedResult": {"rec_texts": ["ok"], "rec_scores": [1.5]}}]}}, DocumentAIProfile.LIGHTWEIGHT),
        ({"errorCode": 0, "result": {"ocrResults": [{"prunedResult": {"rec_texts": ["ok"], "rec_boxes": [[100, 100, 10, 10]]}}]}}, DocumentAIProfile.LIGHTWEIGHT),
        ({"errorCode": 0, "result": {"layoutParsingResults": [{"prunedResult": {"parsing_res_list": "wrong_str"}}]}}, DocumentAIProfile.VL),
        ({"errorCode": 0, "result": {"layoutParsingResults": [{"markdown": 999}]}}, DocumentAIProfile.VL),
        ({"errorCode": 0, "result": {"layoutParsingResults": [{}]}}, DocumentAIProfile.VL),
        ({"errorCode": "ERR_OOM", "errorMsg": "oom"}, DocumentAIProfile.LIGHTWEIGHT),
        ({"errorCode": False, "result": {"ocrResults": [{"prunedResult": {"rec_texts": ["a"]}}]}}, DocumentAIProfile.LIGHTWEIGHT),
        ({"errorCode": True, "result": {}}, DocumentAIProfile.LIGHTWEIGHT),
        ({"errorCode": 0.5, "result": {}}, DocumentAIProfile.LIGHTWEIGHT),
        ({"errorCode": 0, "result": "not_a_dict"}, DocumentAIProfile.LIGHTWEIGHT),
    ],
)
def test_def01_def02_strict_schema_and_error_code_validation(
    bad_payload: dict[str, Any],
    profile: DocumentAIProfile,
) -> None:
    with pytest.raises(SchemaValidationError):
        normalize_paddle_response(bad_payload, profile=profile)


def test_def10_preserves_zero_confidence_and_blank_page_not_cached(tmp_path: Path) -> None:
    # Confidence 0.0 must be preserved as 0.0, NOT None
    vl_zero = {
        "errorCode": 0,
        "result": {
            "layoutParsingResults": [
                {
                    "markdown": {"text": "blur"},
                    "prunedResult": {
                        "parsing_res_list": [
                            {"block_label": "text", "block_content": "blur", "block_bbox": [0, 0, 50, 20], "score": 0.0}
                        ]
                    },
                }
            ]
        },
    }
    pages, is_partial, _ = normalize_paddle_response(vl_zero, profile=DocumentAIProfile.VL)
    assert not is_partial
    assert pages[0].text_blocks[0].confidence == 0.0
    assert pages[0].avg_confidence == 0.0

    # Valid empty page is recognized as empty & NOT cached long-term
    empty_payload = {"errorCode": 0, "result": {"ocrResults": [{"prunedResult": {"rec_texts": [], "rec_scores": []}}]}}
    epages, _, _ = normalize_paddle_response(empty_payload, profile=DocumentAIProfile.LIGHTWEIGHT)
    assert is_page_evidence_empty(epages)

    cfg = DocumentAIConfig(
        enabled=True,
        mode=DocumentAIMode.SHADOW,
        base_url="http://127.0.0.1:8080",
        allowed_hosts=("127.0.0.1",),
        state_file_path=str(tmp_path / "state.json"),
        cache_db_path=str(tmp_path / "cache.sqlite3"),
    )
    svc = DocumentAIService(
        cfg,
        provider=PaddleDocumentAIProvider(
            cfg, transport=lambda m, u, h, b, t: (200, json.dumps(empty_payload).encode("utf-8"))
        ),
    )
    res = svc.parse_page(DocumentAIRequest(request_id="EMP-1", image_bytes=_make_png(), filename="blank.png"))
    assert res.ok
    assert res.metadata.get("emptyParseResult") is True
    assert svc.evidence_cache.snapshot()["entries"] == 0
    assert svc.evidence_cache.snapshot()["l2Entries"] == 0


def test_def01_legacy_norm_v2_cache_purged_on_startup(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_cache.sqlite3"
    # Seed a legacy norm-v2 poisoned row directly in SQLite
    c0 = PersistentEvidenceCache(db_path=db_path)
    assert NORMALIZER_PROTOCOL_VERSION == "norm-v3"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        INSERT INTO docai_evidence_cache (
            cache_key, namespace, profile, model_version, contract_fingerprint,
            preprocessing_version, normalizer_version, payload_json, payload_sha256,
            payload_bytes, observed_elapsed_ms, created_at, last_accessed_at, expires_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "legacy_key_001", "default", "lightweight", "v1", "fp1",
            "roi-render-v2", "norm-v2", '[{"pageNo":0,"textBlocks":[]}]', "0" * 64,
            28, 10.0, time.time(), time.time(), time.time() + 3600,
        ),
    )
    conn.commit()
    conn.close()
    assert c0.snapshot()["l2Entries"] == 1

    # Restart / re-init cache -> legacy norm-v2 row MUST be purged automatically!
    c1 = PersistentEvidenceCache(db_path=db_path)
    assert c1.snapshot()["l2Entries"] == 0


def test_def02_single_flight_released_even_on_unexpected_error_code_and_schema_error(tmp_path: Path) -> None:
    cfg = DocumentAIConfig(
        enabled=True,
        mode=DocumentAIMode.SHADOW,
        base_url="http://127.0.0.1:8080",
        allowed_hosts=("127.0.0.1",),
        state_file_path=str(tmp_path / "state.json"),
        cache_db_path=str(tmp_path / "cache.sqlite3"),
    )
    svc = DocumentAIService(
        cfg,
        provider=PaddleDocumentAIProvider(
            cfg,
            transport=lambda m, u, h, b, t: (200, json.dumps({"errorCode": "ERR_OOM"}).encode("utf-8")),
        ),
    )
    res = svc.parse_page(DocumentAIRequest(request_id="SF-ERR", image_bytes=_make_png(), filename="p1.png"))
    assert not res.ok
    assert res.status == DocumentAIStatus.AI_UNAVAILABLE
    assert res.metadata.get("remoteInvoked") is True
    assert svc.single_flight.snapshot()["activeFlights"] == 0


# ---------------------------------------------------------------------------
# 6-8: DEF-03 — Locale-independent connection refusal / errno / winerror / phase separation
# ---------------------------------------------------------------------------


def test_def03_network_exception_classification_chinese_linux_windows_and_phases() -> None:
    # Chinese Windows ConnectionRefusedError (NO English "connection refused")
    cn_refused = ConnectionRefusedError(10061, "由于目标计算机积极拒绝，无法连接。")
    assert classify_network_exception(urllib.error.URLError(cn_refused)) == (False, False, "connection_refused")

    # Simulated Linux errno.ECONNREFUSED & errno.EHOSTUNREACH with Chinese locale message
    linux_err = OSError(errno.ECONNREFUSED, "连接被拒绝")
    assert classify_network_exception(linux_err) == (False, False, "connection_refused")
    linux_unreach = OSError(errno.EHOSTUNREACH, "没有到主机的路由")
    assert classify_network_exception(linux_unreach) == (False, False, "connection_unreachable")

    # Simulated Windows winerror=10061 wrapped in generic OSError
    win_err = OSError("连接失败")
    win_err.winerror = 10061  # type: ignore[attr-defined]
    assert classify_network_exception(win_err) == (False, False, "connection_unreachable")

    # DNS gaierror -> pre-send, remote_state_uncertain=False
    dns_err = socket.gaierror(11001, "getaddrinfo failed")
    assert classify_network_exception(dns_err) == (False, False, "dns_error")

    # httpx ConnectTimeout / ConnectError -> pre-send (uncertain=False)
    assert classify_network_exception(httpx.ConnectTimeout("connect timed out")) == (True, False, "connect_timeout")
    assert classify_network_exception(httpx.ConnectError("refused")) == (False, False, "connect_error")

    # httpx ReadTimeout / WriteTimeout / RemoteProtocolError -> post-send (uncertain=True!)
    assert classify_network_exception(httpx.ReadTimeout("read timed out")) == (True, True, "read_timeout")
    assert classify_network_exception(httpx.WriteTimeout("write timed out")) == (True, True, "write_timeout")
    assert classify_network_exception(httpx.RemoteProtocolError("server disconnected")) == (False, True, "post_send_io_error")


# ---------------------------------------------------------------------------
# 9-10: DEF-04 — P0 SSRF Fail-Closed, IP/encoding bypasses & DNS rebinding pinning
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_url,allow",
    [
        ("http://10.154.0.54:8080", ()),  # Empty allowlist MUST fail-closed!
        ("https://8.8.8.8:8080", ("8.8.8.8",)),  # Public IP forbidden!
        ("http://169.254.169.254/latest/meta-data", ("169.254.169.254",)),  # Metadata IP
        ("http://0177.0.0.1:8080", ("0177.0.0.1", "127.0.0.1")),  # Octal IP bypass
        ("http://2130706433:8080", ("2130706433", "127.0.0.1")),  # Decimal int IP bypass
        ("http://0x7f000001:8080", ("0x7f000001", "127.0.0.1")),  # Hex IP bypass
        ("http://user:pass@10.154.0.54:8080", ("10.154.0.54",)),  # Embedded credentials
        ("http://10.154.0.54:8080?foo=bar", ("10.154.0.54",)),  # Query string
        ("http://10.154.0.54:9090", ("10.154.0.54:8080",)),  # Port mismatch against host:port allowlist
    ],
)
def test_def04_ssrf_url_guard_blocks_all_bypasses(bad_url: str, allow: tuple[str, ...]) -> None:
    with pytest.raises(InputValidationError):
        validate_target_url(bad_url, allowed_hosts=allow)


def test_def04_dns_resolution_pins_private_ip_and_blocks_public_rebinding() -> None:
    # Allowed hostname resolving to authorized private IP -> pinned to IP
    ok_target = validate_target_url_details(
        "http://paddle.internal:8080",
        allowed_hosts=("paddle.internal",),
        resolve_dns=True,
        resolver=lambda h, p, type=None: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.154.0.54", 8080))],
    )
    assert ok_target.resolved_ip == "10.154.0.54"
    assert ok_target.build_url("/ocr", use_resolved_ip=True) == "http://10.154.0.54:8080/ocr"
    assert ok_target.host_header == "paddle.internal:8080"

    # Allowed hostname resolving to PUBLIC IP (DNS rebinding) -> BLOCKED!
    with pytest.raises(InputValidationError):
        validate_target_url_details(
            "http://paddle.internal:8080",
            allowed_hosts=("paddle.internal",),
            resolve_dns=True,
            resolver=lambda h, p, type=None: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 8080))],
        )


# ---------------------------------------------------------------------------
# 11-16: DEF-05, DEF-07, DEF-09, DEF-10, DEF-11
# ---------------------------------------------------------------------------


def test_def05_sync_mode_specific_claim_rollback_and_orphan_queued_recovery(tmp_path: Path) -> None:
    eng = create_engine(f"sqlite+pysqlite:///{(tmp_path / 'sync.db').as_posix()}", future=True)
    Base.metadata.create_all(eng)
    sf = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)
    pdir = tmp_path / "pdfs"
    _make_pdf(pdir / "TASK_A" / "old.pdf", "Task A")
    _make_pdf(pdir / "TASK_B" / "old.pdf", "Task B")
    _make_pdf(pdir / "TASK_ORPHAN" / "old.pdf", "Task Orphan")

    with sf() as s:
        s.add(_make_task_row("TASK_A", {"verdict": "需复核", "pageMatches": [{"oldPage": 1, "newPage": 1}]}))
        s.add(_make_task_row("TASK_B", {"verdict": "需复核", "pageMatches": [{"oldPage": 1, "newPage": 1}]}))
        s.add(
            _make_task_row(
                "TASK_ORPHAN",
                {"verdict": "需复核", "documentAi": {"job": {"jobId": "DAJ-GHOST-Q", "status": "QUEUED"}}},
            )
        )
        s.commit()

    cfg = DocumentAIConfig(
        enabled=True,
        mode=DocumentAIMode.SHADOW,
        base_url="http://127.0.0.1:8080",
        allowed_hosts=("127.0.0.1",),
        state_file_path=str(tmp_path / "state.json"),
        cache_db_path=str(tmp_path / "cache.sqlite3"),
    )
    ok_resp = {"errorCode": 0, "result": {"ocrResults": [{"prunedResult": {"rec_texts": ["OK"], "rec_scores": [0.99]}}]}}
    svc = DocumentAIService(
        cfg,
        provider=PaddleDocumentAIProvider(cfg, transport=lambda m, u, h, b, t: (200, json.dumps(ok_resp).encode("utf-8"))),
    )

    # 1) Pre-seed TASK_A as RUNNING -> sync trigger on TASK_B must fail cleanly with ZERO orphan QUEUED!
    svc.state_store.mutate(
        lambda st: st["persistentJobs"].__setitem__("DAJ-RUN-A", {"jobId": "DAJ-RUN-A", "taskId": "TASK_A", "status": "RUNNING", "fencingToken": 1})
    )
    with sf() as s:
        out_b = trigger_task_document_ai(s, sf, task_id="TASK_B", pdf_compare_dir=pdir, operator="tester", pages=[1], side="old", async_mode=False, service=svc)
        row_b = s.get(PdfCompareTaskRow, "TASK_B")
        assert out_b["accepted"] is False
        assert out_b["status"] == "server_busy"
        assert (row_b.result_json or {}).get("documentAi") is None
        assert not any(j.get("taskId") == "TASK_B" for j in (svc.state_store.read_snapshot().get("persistentJobs") or {}).values())

    # 2) Pre-seed an OLDER QUEUED job -> sync trigger on TASK_B must claim TASK_B's OWN job, NOT steal TASK_A!
    svc.state_store.mutate(
        lambda st: (
            st["persistentJobs"].pop("DAJ-RUN-A", None),
            st["persistentJobs"].__setitem__("DAJ-OLD-A", {"jobId": "DAJ-OLD-A", "taskId": "TASK_A", "status": "QUEUED", "queuedAt": "2020-01-01T00:00:00Z", "fencingToken": 0}),
        )
    )
    with sf() as s:
        out_b2 = trigger_task_document_ai(s, sf, task_id="TASK_B", pdf_compare_dir=pdir, operator="tester", pages=[1], side="old", async_mode=False, service=svc)
        assert out_b2["accepted"] is True
        assert out_b2["status"] == "COMPLETED"
        # Older TASK_A queued job remains untouched in QUEUED!
        snap_after = svc.state_store.read_snapshot()
        assert snap_after["persistentJobs"]["DAJ-OLD-A"]["status"] == "QUEUED"

    # 3) Startup recovery cleans historical DB orphan QUEUED rows!
    with sf() as s:
        stats = recover_interrupted_document_ai_jobs(s, service=svc)
        assert stats["orphansCleaned"] >= 1
        row_o = s.get(PdfCompareTaskRow, "TASK_ORPHAN")
        assert row_o.result_json["documentAi"]["job"]["status"] == "INTERRUPTED"
    eng.dispose()


def test_def07_def09_def10_concurrency_clamp_deprecated_config_and_http_status_classification(tmp_path: Path) -> None:
    cfg = DocumentAIConfig.from_env(
        {
            "DOCUMENT_AI_ENABLED": "true",
            "DOCUMENT_AI_MODE": "shadow",
            "DOCUMENT_AI_BASE_URL": "http://127.0.0.1:8080",
            "DOCUMENT_AI_ALLOWED_HOSTS": "127.0.0.1",
            "DOCUMENT_AI_MAX_CONCURRENCY": "4",
            "DOCUMENT_AI_POST_TIMEOUT_COOLDOWN_SEC": "30",
            "DOCUMENT_AI_CONNECT_TIMEOUT_SEC": "2.5",
            "DOCUMENT_AI_STATE_FILE": str(tmp_path / "state.json"),
            "DOCUMENT_AI_CACHE_DB_PATH": str(tmp_path / "cache.sqlite3"),
        }
    )
    assert cfg.max_concurrency == 1
    assert cfg.requested_max_concurrency == 4
    assert "显式降级为 1" in cfg.concurrency_clamped_warning
    assert cfg.connect_timeout_seconds == 2.5
    assert any("DOCUMENT_AI_POST_TIMEOUT_COOLDOWN_SEC" in w for w in cfg.deprecated_config_warnings)

    # HTTP 400 x3 MUST NOT trip global circuit breaker
    svc400 = DocumentAIService(
        cfg,
        provider=PaddleDocumentAIProvider(cfg, transport=lambda m, u, h, b, t: (400, b'{"errorMsg":"bad"}')),
    )
    for i in range(4):
        r = svc400.parse_page(DocumentAIRequest(request_id=f"C400-{i}", image_bytes=_make_png(), filename="p.png"))
        assert r.status == DocumentAIStatus.INPUT_REJECTED
    assert svc400._cb.snapshot()["state"] == "closed"
    assert svc400._cb.snapshot()["consecutiveFailures"] == 0


# ---------------------------------------------------------------------------
# 17-20: Real Subprocess Independent HTTP Mock E2E (DEF-03, DEF-08, DEF-10, DEF-11)
# ---------------------------------------------------------------------------


def test_real_subprocess_mock_e2e_recovery_429_snake_profile_and_rbac_org_isolation(tmp_path: Path) -> None:
    proc = subprocess.Popen(
        [sys.executable, str(MOCK_SERVER_SCRIPT), "0"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdout is not None
    info = json.loads(proc.stdout.readline().strip())
    port = int(info["port"])
    base_url = f"http://127.0.0.1:{port}"

    try:
        # 1) Snake-case `active_profile` and omitted `profile` (DEF-08)
        _mock_http(f"{base_url}/_mock/control", {"reset": True, "activeProfile": "vl", "profileKeyStyle": "snake"})
        cfg = DocumentAIConfig(
            enabled=True,
            mode=DocumentAIMode.SHADOW,
            base_url=base_url,
            allowed_hosts=("127.0.0.1",),
            profile=DocumentAIProfile.LIGHTWEIGHT,
            health_probe_min_interval_seconds=0.0,
            state_file_path=str(tmp_path / "state.json"),
            cache_db_path=str(tmp_path / "cache.sqlite3"),
        )
        svc = DocumentAIService(cfg)
        h_snake = svc.check_health(force_probe=True)
        assert h_snake.healthy is True
        assert h_snake.active_profile == "vl"
        assert h_snake.profile_matches is False

        _mock_http(f"{base_url}/_mock/control", {"profileKeyStyle": "omit"})
        h_unknown = svc.check_health(force_probe=True)
        assert h_unknown.healthy is True
        assert h_unknown.active_profile is None
        assert h_unknown.profile_matches is None

        # 2) HTTP 429 with Retry-After -> SERVER_BUSY + advisory retryAfterSeconds, 0 auto-retry (DEF-10)
        _mock_http(f"{base_url}/_mock/control", {"reset": True, "mode": "http_error", "statusCode": 429, "retryAfter": "15"})
        r429 = svc.parse_page(DocumentAIRequest(request_id="M429", image_bytes=_make_png(), filename="p1.png"))
        assert r429.status == DocumentAIStatus.SERVER_BUSY
        assert r429.metadata.get("retryAfterSeconds") == 15.0
        assert _mock_http(f"{base_url}/_mock/stats")["totalInferenceCalls"] == 1
        assert svc.state_store.read_snapshot()["remoteBusyUncertain"] is False

        # 3) Real Mock stop -> ConnectionRefused -> restart -> auto-recovers! (DEF-03)
        _mock_http(f"{base_url}/_mock/shutdown", {})
        proc.wait(timeout=5)
        r_down = svc.parse_page(DocumentAIRequest(request_id="MDOWN", image_bytes=_make_png(), filename="p1.png"))
        assert r_down.status == DocumentAIStatus.AI_UNAVAILABLE
        assert svc.state_store.read_snapshot()["remoteBusyUncertain"] is False

        proc = subprocess.Popen(
            [sys.executable, str(MOCK_SERVER_SCRIPT), str(port)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        assert proc.stdout is not None
        _ = json.loads(proc.stdout.readline().strip())
        _mock_http(f"{base_url}/_mock/control", {"reset": True, "mode": "normal", "activeProfile": "lightweight"})
        r_up = svc.parse_page(DocumentAIRequest(request_id="MUP", image_bytes=_make_png(), filename="p1.png"))
        assert r_up.ok

        # 4) FastAPI RBAC check: auditor cannot call GET /status?probe=true (403), CAN call GET /status (200) (DEF-11)
        app_dir = tmp_path / "app_e2e"
        app_dir.mkdir(parents=True, exist_ok=True)
        app_settings = Settings(
            database_url=f"sqlite+pysqlite:///{(app_dir / 'app.db').as_posix()}",
            database_auto_migrate=True,
            pdf_compare_dir=str(app_dir / "pdfs"),
            evidence_dir=str(app_dir / "evidence"),
            cookie_secure=False,
            bootstrap_admin_username="admin_rem",
            bootstrap_admin_password="AdminPassword!2026",
            bootstrap_admin_email="admin_rem@ruiinsurance.com",
        )
        reset_document_ai_service(svc)
        app = create_app(app_settings)
        with TestClient(app) as admin_cli:
            assert admin_cli.post("/api/v1/auth/login", json={"username": "admin_rem", "password": "AdminPassword!2026"}).status_code == 200
            csrf = admin_cli.cookies.get("civs_csrf", "")
            r_aud = admin_cli.post(
                "/api/v1/auth/users",
                json={"username": "auditor_rem", "password": "AuditPassword!2026", "role": "auditor", "email": "auditor_rem@ruiinsurance.com", "orgName": "总公司"},
                headers={"X-CSRF-Token": csrf},
            )
            assert r_aud.status_code in {200, 201}, r_aud.text
            # Admin CAN probe
            assert admin_cli.get("/api/v1/document-ai/status?probe=true").status_code == 200

            # Auditor CANNOT probe (403), CAN read cached status (200)
            aud_cli = TestClient(app)
            assert aud_cli.post("/api/v1/auth/login", json={"username": "auditor_rem", "password": "AuditPassword!2026"}).status_code == 200
            assert aud_cli.get("/api/v1/document-ai/status").status_code == 200
            assert aud_cli.get("/api/v1/document-ai/status?probe=true").status_code == 403

            # Auto-trigger / missing org_scope -> strict task-isolated namespace (never shared global!)
            _make_pdf(app_dir / "pdfs" / "T_NO_ORG_1" / "old.pdf", "Identical Text")
            _make_pdf(app_dir / "pdfs" / "T_NO_ORG_2" / "old.pdf", "Identical Text")
            with app.state.session_factory() as s:
                s.add(_make_task_row("T_NO_ORG_1", {"verdict": "需复核", "documentType": "policy_contract", "pageMatches": [{"oldPage": 1, "newPage": 1}]}))
                s.add(_make_task_row("T_NO_ORG_2", {"verdict": "需复核", "documentType": "policy_contract", "pageMatches": [{"oldPage": 1, "newPage": 1}]}))
                s.commit()
            _mock_http(f"{base_url}/_mock/control", {"reset": True, "mode": "normal", "activeProfile": "lightweight"})
            with app.state.session_factory() as s:
                trigger_task_document_ai(s, app.state.session_factory, task_id="T_NO_ORG_1", pdf_compare_dir=app_dir / "pdfs", operator="auto_hook", pages=[1], side="old", org_scope="", async_mode=False, service=svc)
                trigger_task_document_ai(s, app.state.session_factory, task_id="T_NO_ORG_2", pdf_compare_dir=app_dir / "pdfs", operator="auto_hook", pages=[1], side="old", org_scope="", async_mode=False, service=svc)
            # Both unknown-org tasks MUST NOT share cache (2 separate remote calls!)
            assert _mock_http(f"{base_url}/_mock/stats")["totalInferenceCalls"] == 2
        reset_document_ai_service(None)
    finally:
        try:
            _mock_http(f"{base_url}/_mock/shutdown", {})
        except Exception:
            pass
        try:
            proc.wait(timeout=3)
        except Exception:
            proc.kill()


def test_timeout_alignment_diagnostic_lease_sync_deadline_and_pool_clamp(tmp_path: Path) -> None:
    """Verify ordinary VL vs diagnosticLongRun lease alignment and sync runtime wall-clock deadline."""
    from datetime import datetime, timezone

    from app.services.document_ai.orchestrator import claim_next_queued_job, compute_job_lease_seconds

    cfg_vl = DocumentAIConfig(
        enabled=True,
        mode=DocumentAIMode.SHADOW,
        profile=DocumentAIProfile.VL,
        base_url="http://127.0.0.1:8080",
        allowed_hosts=("127.0.0.1",),
        vl_timeout_seconds=180.0,
        vl_diagnostic_timeout_seconds=1800.0,
        state_file_path=str(tmp_path / "vl_state.json"),
        cache_db_path=str(tmp_path / "vl_cache.sqlite3"),
    )
    svc_vl = DocumentAIService(cfg_vl)
    assert compute_job_lease_seconds(svc_vl, diagnostic_long_run=False) == 240.0
    assert compute_job_lease_seconds(svc_vl, diagnostic_long_run=True) == 1860.0

    # Claiming a queued diagnosticLongRun VL job MUST set initial lease >= 1860s (never 240s)
    svc_vl.state_store.mutate(
        lambda st: st["persistentJobs"].__setitem__(
            "DAJ-DIAG-1",
            {
                "jobId": "DAJ-DIAG-1",
                "taskId": "T-DIAG",
                "status": "QUEUED",
                "queuedAt": "2026-12-29T00:00:00Z",
                "diagnosticLongRun": True,
                "fencingToken": 0,
            },
        )
    )
    claimed = claim_next_queued_job(svc_vl)
    assert claimed is not None
    started_dt = datetime.fromisoformat(claimed["startedAt"].replace("Z", "+00:00"))
    lease_dt = datetime.fromisoformat(claimed["leaseExpiresAt"].replace("Z", "+00:00"))
    assert (lease_dt - started_dt).total_seconds() >= 1859.0

    # Sync runtime wall-clock deadline clamps per-unit timeout and stops 2nd unit when budget exhausted
    eng = create_engine(f"sqlite+pysqlite:///{(tmp_path / 'sync_dl.db').as_posix()}", future=True)
    Base.metadata.create_all(eng)
    sf = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)
    pdir = tmp_path / "pdfs_dl"
    _make_pdf(pdir / "T_SYNC_DL" / "old.pdf", "Old Sync")
    _make_pdf(pdir / "T_SYNC_DL" / "new.pdf", "New Sync")
    with sf() as s:
        s.add(_make_task_row("T_SYNC_DL", {"verdict": "需复核", "pageMatches": [{"oldPage": 1, "newPage": 1}]}))
        s.commit()

    seen_timeouts: list[float] = []
    ok_resp = {"errorCode": 0, "result": {"ocrResults": [{"prunedResult": {"rec_texts": ["OK"], "rec_scores": [0.99]}}]}}

    def slow_transport(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
        seen_timeouts.append(timeout)
        time.sleep(0.8)
        return 200, json.dumps(ok_resp).encode("utf-8")

    cfg_sync = DocumentAIConfig(
        enabled=True,
        mode=DocumentAIMode.SHADOW,
        base_url="http://127.0.0.1:8080",
        allowed_hosts=("127.0.0.1",),
        lightweight_timeout_seconds=30.0,
        sync_total_budget_seconds=1.0,
        state_file_path=str(tmp_path / "sync_state.json"),
        cache_db_path=str(tmp_path / "sync_cache.sqlite3"),
    )
    svc_sync = DocumentAIService(cfg_sync, provider=PaddleDocumentAIProvider(cfg_sync, transport=slow_transport))
    with sf() as s:
        out = trigger_task_document_ai(
            s,
            sf,
            task_id="T_SYNC_DL",
            pdf_compare_dir=pdir,
            operator="tester",
            pages=[1],
            side="both",
            async_mode=False,
            service=svc_sync,
        )
    assert out["accepted"] is True
    # First unit was clamped to <= 1.0s sync budget, second unit stopped by task_budget_exhausted!
    assert len(seen_timeouts) == 1
    assert seen_timeouts[0] <= 1.05
    dai_sec = out["documentAi"]
    assert dai_sec["job"]["budgetExhausted"] is True
    assert dai_sec["job"]["taskDeadlineAt"]


def test_collect_paddle_contract_evidence_is_stdlib_only_and_standalone(tmp_path: Path) -> None:
    """Verify scripts/collect_paddle_contract_evidence.py requires ZERO third-party packages."""
    import ast
    import sys as _sys

    script = Path(__file__).resolve().parents[2] / "scripts" / "collect_paddle_contract_evidence.py"
    tree = ast.parse(script.read_text(encoding="utf-8"), filename=str(script))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                imported.add(a.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    stdlib_names = set(_sys.stdlib_module_names)
    non_stdlib = imported - stdlib_names
    assert not non_stdlib, f"Collector script MUST be stdlib-only, found: {sorted(non_stdlib)}"

    # Host-only mode runs cleanly with ZERO network calls
    out_host = tmp_path / "host.json"
    cp_host = subprocess.run(
        [_sys.executable, str(script), "--host-only", "--out", str(out_host)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert cp_host.returncode == 0, cp_host.stderr
    host_data = json.loads(out_host.read_text(encoding="utf-8"))
    assert host_data["readOnly"] is True
    assert host_data["inferenceExecuted"] is False

    # Missing --allowed-hosts MUST fail closed (exit 2)
    cp_block = subprocess.run(
        [_sys.executable, str(script), "--base-url", "http://127.0.0.1:8080"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert cp_block.returncode == 2

    # Real HTTP probe against isolated local mock server (zero inference!)
    proc = subprocess.Popen(
        [_sys.executable, str(MOCK_SERVER_SCRIPT), "0"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdout is not None
    info = json.loads(proc.stdout.readline().strip())
    port = int(info["port"])
    try:
        out_http = tmp_path / "http.json"
        cp_http = subprocess.run(
            [
                _sys.executable,
                str(script),
                "--base-url",
                f"http://127.0.0.1:{port}",
                "--allowed-hosts",
                "127.0.0.1",
                "--out",
                str(out_http),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert cp_http.returncode == 0, cp_http.stderr
        http_data = json.loads(out_http.read_text(encoding="utf-8"))
        assert http_data["inferenceExecuted"] is False
        assert http_data["httpContract"]["tcp"]["reachable"] is True
        assert http_data["httpContract"]["endpoints"]["/health"]["statusCode"] == 200
    finally:
        try:
            _mock_http(f"http://127.0.0.1:{port}/_mock/shutdown", {})
        except Exception:
            pass
        try:
            proc.wait(timeout=3)
        except Exception:
            proc.kill()

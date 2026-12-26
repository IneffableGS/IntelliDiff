"""Unit & governance regression tests for Document AI V2 intranet acceptance CLI,
CPU diagnostic script, and offline deployment Effective-OFF safety gates.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pymupdf

from app.services.document_ai.paddle_client import PaddleTransportError
from app.services.document_ai.state_store import CrossProcessStateStore

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CLI_PATH = _REPO_ROOT / "scripts" / "verify_document_ai_intranet.py"
_SPEC = importlib.util.spec_from_file_location("verify_document_ai_intranet", _CLI_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_CLI = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_CLI)


def _make_sample_pdf(path: Path) -> Path:
    doc = pymupdf.open()
    page = doc.new_page(width=595.0, height=842.0)
    page.insert_text((72, 120), "Policy No: 800012345678  Premium: 100,000.00", fontsize=12)
    doc.save(str(path))
    doc.close()
    return path


def _make_mock_transport(
    calls: list[dict[str, Any]],
    *,
    fail_on_call_idx: int | None = None,
    timeout_on_call_idx: int | None = None,
):
    inference_idx = [0]

    def _transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        calls.append({"method": method, "url": url, "timeout": timeout})
        if method == "GET" and url.endswith("/health"):
            return 200, json.dumps({"status": "ok", "active_profile": "lightweight"}).encode("utf-8")

        inference_idx[0] += 1
        idx = inference_idx[0]
        if timeout_on_call_idx is not None and idx == timeout_on_call_idx:
            raise PaddleTransportError(
                "simulated remote timeout",
                is_timeout=True,
                remote_state_uncertain=True,
            )
        if fail_on_call_idx is not None and idx == fail_on_call_idx:
            return 500, json.dumps({"errorCode": 500, "errorMsg": "simulated server 500"}).encode("utf-8")

        if url.endswith("/layout-parsing"):
            payload = {
                "errorCode": 0,
                "result": {
                    "layoutParsingResults": [
                        {
                            "markdown": {"text": "Premium: 100,000.00"},
                            "prunedResult": {
                                "parsing_res_list": [
                                    {"block_content": "Premium: 100,000.00", "block_bbox": [10, 10, 200, 40]}
                                ],
                                "table_res_list": [],
                            },
                        }
                    ]
                },
            }
        else:
            payload = {
                "errorCode": 0,
                "result": {
                    "ocrResults": [
                        {
                            "prunedResult": {
                                "rec_texts": ["Premium: 100,000.00"],
                                "rec_scores": [0.99],
                                "rec_boxes": [[10, 10, 200, 40]],
                            }
                        }
                    ]
                },
            }
        return 200, json.dumps(payload).encode("utf-8")

    return _transport


def test_cli_verdict_aggregation_fails_when_roi_fails_even_if_primary_passes(tmp_path: Path) -> None:
    """Req 1: Partial failure in ROI (or DPI/dual/soak/cache) MUST make overall verdict FAIL & suppress contractBinding."""
    pdf = _make_sample_pdf(tmp_path / "sample.pdf")
    state_file = tmp_path / "state.json"
    calls: list[dict[str, Any]] = []
    # Call 1 = primary full-page PASS, Call 2 = ROI #1 returns HTTP 500 FAIL
    code, report = _CLI.run_cli(
        [
            "--stage", "roi-compare",
            "--state-file", str(state_file),
            "--base-url", "http://127.0.0.1:8080",
            "--allowed-hosts", "127.0.0.1",
            "--profile", "lightweight",
            "--pdf", str(pdf),
            "--page", "1",
            "--roi-bbox", "60,100,320,150",
        ],
        transport_factory=lambda _cfg: _make_mock_transport(calls, fail_on_call_idx=2),
    )
    assert code == 1
    assert report["verdict"]["overallStatus"] == "FAIL"
    assert "roiAreaComparisons" in report["verdict"]["failedChecks"]
    assert report["verdict"]["checkResults"]["primaryRuns"]["status"] == "PASS"
    assert report["verdict"]["checkResults"]["roiAreaComparisons"]["status"] == "FAIL"
    assert report["contractBinding"] is None


def test_cli_halts_immediately_fail_closed_on_timeout_and_blocks_subsequent_stages(tmp_path: Path) -> None:
    """Req 2: Timeout sets remoteBusyUncertain and IMMEDIATELY halts ALL remaining calls (ROI/DPI/cache/soak)."""
    pdf = _make_sample_pdf(tmp_path / "sample.pdf")
    state_file = tmp_path / "state.json"
    calls: list[dict[str, Any]] = []
    # Call 1 times out -> MUST NOT send Run #2, ROI, DPI, cache, or soak!
    code, report = _CLI.run_cli(
        [
            "--stage", "custom",
            "--state-file", str(state_file),
            "--base-url", "http://127.0.0.1:8080",
            "--allowed-hosts", "127.0.0.1",
            "--profile", "lightweight",
            "--pdf", str(pdf),
            "--page", "1",
            "--repeat", "2",
            "--roi-bbox", "60,100,320,150",
            "--dpi-sweep", "150,200",
            "--verify-cache-lifecycle",
            "--soak-runs", "3",
        ],
        transport_factory=lambda _cfg: _make_mock_transport(calls, timeout_on_call_idx=1),
    )
    inference_calls = [c for c in calls if c["method"] == "POST"]
    assert code == 1
    assert len(inference_calls) == 1
    assert report["aborted"] is True
    assert report["remoteBusyUncertain"] is True
    assert report["roiAreaComparisons"] == []
    assert report["dpiSweep"] == []
    assert report["cacheLifecycleCheck"] is None
    assert report["soakRuns"] == []
    assert report["verdict"]["overallStatus"] == "FAIL"
    assert report["contractBinding"] is None

    # A second CLI invocation sharing the SAME state_file MUST refuse pre-flight with 0 POST calls!
    calls2: list[dict[str, Any]] = []
    code2, report2 = _CLI.run_cli(
        [
            "--stage", "ocr-smoke",
            "--state-file", str(state_file),
            "--base-url", "http://127.0.0.1:8080",
            "--allowed-hosts", "127.0.0.1",
            "--profile", "lightweight",
            "--pdf", str(pdf),
        ],
        transport_factory=lambda _cfg: _make_mock_transport(calls2),
    )
    assert code2 == 2
    assert [c for c in calls2 if c["method"] == "POST"] == []
    assert report2["aborted"] is True
    assert report2["abortedStage"] == "pre_flight_state_guard"
    # Confirm shared state file actually holds remoteBusyUncertain=True
    assert CrossProcessStateStore(state_file).read_snapshot()["remoteBusyUncertain"] is True


def test_cli_dry_run_vl_guard_and_staged_evidence_classification(tmp_path: Path) -> None:
    """Req 5 & 7: Dry-run makes 0 calls; VL >2 calls blocked without confirm; cache/resilience tag provenance honestly."""
    pdf = _make_sample_pdf(tmp_path / "sample.pdf")
    calls: list[dict[str, Any]] = []

    # 1. --dry-run makes 0 network calls and previews exact planned calls & stop conditions
    code_dry, rep_dry = _CLI.run_cli(
        [
            "--stage", "roi-compare",
            "--base-url", "http://10.154.0.54:8080",
            "--profile", "vl",
            "--pdf", str(pdf),
            "--roi-bbox", "60,100,320,150",
            "--roi-bbox", "40,80,500,300",
            "--dry-run",
        ],
        transport_factory=lambda _cfg: _make_mock_transport(calls),
    )
    assert code_dry == 0
    assert calls == []
    assert rep_dry["executionPlan"]["plannedRemoteModelCalls"] == 3
    assert len(rep_dry["executionPlan"]["stopConditions"]) >= 4

    # 2. Without --dry-run and without --confirm-long-vl-batch, VL > 2 calls MUST be blocked pre-flight!
    code_blk, rep_blk = _CLI.run_cli(
        [
            "--stage", "roi-compare",
            "--base-url", "http://127.0.0.1:8080",
            "--profile", "vl",
            "--pdf", str(pdf),
            "--roi-bbox", "60,100,320,150",
            "--roi-bbox", "40,80,500,300",
        ],
        transport_factory=lambda _cfg: _make_mock_transport(calls),
    )
    assert code_blk == 2
    assert calls == []
    assert rep_blk["abortedStage"] == "pre_flight_vl_guard"

    # 3. --stage resilience-sim --skip-health: 0 real remote calls, SIMULATED_FAULT_INJECTION, no contractBinding
    code_res, rep_res = _CLI.run_cli(
        [
            "--stage", "resilience-sim",
            "--skip-health",
            "--base-url", "http://127.0.0.1:8080",
            "--profile", "lightweight",
            "--pdf", str(pdf),
        ],
        transport_factory=lambda _cfg: _make_mock_transport(calls),
    )
    assert code_res == 0
    assert calls == []
    assert rep_res["verdict"]["overallStatus"] == "PASS"
    assert rep_res["resilienceCheck"]["evidenceClass"] == "SIMULATED_FAULT_INJECTION"
    assert rep_res["contractBinding"] is None

    # 4. --stage cache-lifecycle: exactly 1 cold POST + 2 local hits, labeled NEW_SERVICE_INSTANCE_RELOAD
    code_cache, rep_cache = _CLI.run_cli(
        [
            "--stage", "cache-lifecycle",
            "--state-file", str(tmp_path / "cache_state.json"),
            "--base-url", "http://127.0.0.1:8080",
            "--allowed-hosts", "127.0.0.1",
            "--profile", "lightweight",
            "--pdf", str(pdf),
        ],
        transport_factory=lambda _cfg: _make_mock_transport(calls),
    )
    assert code_cache == 0
    assert len([c for c in calls if c["method"] == "POST"]) == 1
    assert rep_cache["cacheLifecycleCheck"]["evidenceClass"] == "NEW_SERVICE_INSTANCE_RELOAD"
    assert rep_cache["cacheLifecycleCheck"]["warmL1"]["cacheTier"].lower() == "l1"
    assert rep_cache["cacheLifecycleCheck"]["warmL1"]["reboundPageNo"] == 2
    assert rep_cache["cacheLifecycleCheck"]["restartL2"]["cacheTier"].lower() == "l2"
    assert rep_cache["cacheLifecycleCheck"]["restartL2"]["reboundPageNo"] == 5
    assert rep_cache["verdict"]["overallStatus"] == "PASS"
    assert rep_cache["contractBinding"] is not None


def test_cli_verdict_aggregation_fails_on_dpi_dual_soak_and_optional_probe_failures(tmp_path: Path) -> None:
    """Req 1: Failures in DPI sweep, missing dual PDF, soak runs, or optional param probes MUST fail verdict."""
    pdf = _make_sample_pdf(tmp_path / "sample.pdf")

    # 1. DPI sweep failure (2nd DPI returns 500)
    calls1: list[dict[str, Any]] = []
    code1, rep1 = _CLI.run_cli(
        [
            "--stage", "roi-compare",
            "--skip-full-page-baseline",
            "--state-file", str(tmp_path / "s1.json"),
            "--base-url", "http://127.0.0.1:8080",
            "--allowed-hosts", "127.0.0.1",
            "--profile", "lightweight",
            "--pdf", str(pdf),
            "--roi-bbox", "60,100,320,150",
            "--dpi-sweep", "150,200",
        ],
        transport_factory=lambda _cfg: _make_mock_transport(calls1, fail_on_call_idx=3),
    )
    assert code1 == 1
    assert rep1["verdict"]["overallStatus"] == "FAIL"
    assert "dpiSweep" in rep1["verdict"]["failedChecks"]
    assert rep1["contractBinding"] is None

    # 2. Soak run failure (2nd of 2 iterations fails)
    calls2: list[dict[str, Any]] = []
    code2, rep2 = _CLI.run_cli(
        [
            "--stage", "soak",
            "--state-file", str(tmp_path / "s2.json"),
            "--base-url", "http://127.0.0.1:8080",
            "--allowed-hosts", "127.0.0.1",
            "--profile", "lightweight",
            "--pdf", str(pdf),
            "--soak-runs", "2",
        ],
        transport_factory=lambda _cfg: _make_mock_transport(calls2, fail_on_call_idx=2),
    )
    assert code2 == 1
    assert rep2["verdict"]["overallStatus"] == "FAIL"
    assert "soakRuns" in rep2["verdict"]["failedChecks"]
    assert rep2["contractBinding"] is None

    # 3. Optional param probe failure on VL (share single mock server counter across svc & probe_svc)
    calls3: list[dict[str, Any]] = []
    shared_transport3 = _make_mock_transport(calls3, fail_on_call_idx=2)
    code3, rep3 = _CLI.run_cli(
        [
            "--stage", "roi-compare",
            "--skip-full-page-baseline",
            "--state-file", str(tmp_path / "s3.json"),
            "--base-url", "http://127.0.0.1:8080",
            "--allowed-hosts", "127.0.0.1",
            "--profile", "vl",
            "--pdf", str(pdf),
            "--roi-bbox", "60,100,320,150",
            "--probe-optional-params",
        ],
        transport_factory=lambda _cfg: shared_transport3,
    )
    assert code3 == 1
    assert rep3["verdict"]["overallStatus"] == "FAIL"
    assert "optionalParamProbes" in rep3["verdict"]["failedChecks"]
    assert rep3["contractBinding"] is None


def test_cpu_diag_script_and_offline_deploy_safety_gate_contracts() -> None:
    """Req 3, 4, 6: Verify CPU diag Python/cgroup/sampling/redaction & deploy Effective-OFF safety gates."""
    diag_sh = (_REPO_ROOT / "scripts" / "profile_paddle_cpu_bottleneck.sh").read_text(encoding="utf-8")
    # Priority 1 must be current/.venv/bin/python
    assert '"${PADDLE_DIR}/current/.venv/bin/python"' in diag_sh
    # Actual per-PID cgroup & cpuset inspection (not just root cgroup)
    assert "inspect_pid_cgroup" in diag_sh
    assert "cpuset.cpus" in diag_sh
    # Instantaneous vs cumulative CPU sampling & strict secret redaction
    assert "INSTANTANEOUS interval CPU%" in diag_sh
    assert "CUMULATIVE CPU%" in diag_sh
    assert "TOKEN|SECRET|PASS|KEY|AUTH|COOKIE|CRED|DSN|URL|BEARER" in diag_sh
    assert "NOT Layer 3 operator-level profiling" in diag_sh

    upg_sh = (_REPO_ROOT / "deploy" / "offline-upgrade.sh").read_text(encoding="utf-8")
    assert "--enforce-docai-off" in upg_sh
    assert "DOCAI-SAFETY-GATE" in upg_sh
    assert "umask 077" in upg_sh

    ver_sh = (_REPO_ROOT / "deploy" / "offline-verify.sh").read_text(encoding="utf-8")
    assert "Document AI Effective-OFF gate" in ver_sh
    assert "ALLOW_DOCAI_ENABLED" in ver_sh
    assert "/proc/{pid}/environ" in ver_sh

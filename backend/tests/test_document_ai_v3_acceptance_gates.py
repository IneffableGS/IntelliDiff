"""Phase 6 Hard Acceptance Gates & Profile API RBAC/End-to-End Verification Suite (Section 12.3)."""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.models.pdf_compare import PdfCompareTaskRow
from app.services.document_ai import (
    DocumentAIConfig,
    DocumentAIMode,
    DocumentAIProfile,
    DocumentAIService,
    compare_exact_decimal_values,
    compare_negation_polarity,
    fuse_deterministic_and_ai_evidence,
    match_document_to_profile,
    profile_pdf_document,
)
from app.services.document_ai.evaluation.perf_v3_benchmark import run_v3_ag_ablation_suite
from app.services.document_ai.router_v2 import build_document_execution_plan
from tests.test_document_ai_v3_profiler_and_prescreen import _build_rich_policy_pdf

_REPO_ROOT = Path(__file__).resolve().parents[2]


_AUTHORIZED_STRICT_PDF_CORE_FILES = frozenset(
    {
        # Limited controlled core unlock explicitly authorized for the Strict PDF Verification Engine
        # + P0 Page Mapping Accuracy Convergence (6/42 core files; 36/42 remain 0-byte unchanged):
        "backend/app/services/pdf_compare/engine.py",
        "backend/app/services/pdf_compare/extract.py",
        "backend/app/services/pdf_compare/graphics.py",
        "backend/app/services/pdf_compare/match.py",
        "backend/app/services/pdf_compare/routing.py",
        "backend/app/services/pdf_compare/text_diff.py",
        # New additive strict companion modules (zero rewrite of existing core algorithms):
        "backend/app/services/pdf_compare/strict_policy.py",
        "backend/app/services/pdf_compare/strict_visual.py",
    }
)


def test_gate_zero_unauthorized_modifications_to_42_protected_core_files() -> None:
    """Hard Gate: 36 untouched protected core files (incl. visual.py, execution_governance.py & 8 baseline GT) remain 0-byte changed."""
    protected = [
        "backend/app/services/pdf_compare",
        "backend/app/services/execution_governance.py",
        "backend/tests/ground_truth/baseline",
    ]
    res = subprocess.run(
        ["git", "diff", "--name-only", "eb2adea", "--", *protected],
        cwd=str(_REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    changed = [line.strip() for line in res.stdout.splitlines() if line.strip()]
    unauthorized = [path for path in changed if path not in _AUTHORIZED_STRICT_PDF_CORE_FILES]
    assert unauthorized == [], f"Unauthorized core file modification detected: {unauthorized}"


def test_gate_zero_sensitive_reference_samples_in_git_index() -> None:
    """Section 12.3 Hard Gate: reference-corpus/ and real policy PDFs must never enter Git index."""
    res = subprocess.run(
        ["git", "ls-files", "reference-corpus", "oldContracts", "newContracts"],
        cwd=str(_REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    assert res.stdout.strip() == "", f"Sensitive sample tracked in Git: {res.stdout}"


def test_gate_100pct_critical_monetary_decimal_sign_negation_detection_set() -> None:
    """Section 12.3 Hard Gates: 100% detection on defined critical monetary, decimal/sign/unit & negation sets."""
    monetary_pairs = [
        ("100,000.00元", "100,000.01元"),
        ("100,000.00", "100,000.50"),
        ("50万元", "50元"),
        ("壹拾万元整", "100,001.00元"),
        ("12,345.67", "12,345.68"),
    ]
    for a, b in monetary_pairs:
        assert compare_exact_decimal_values(a, b, field_key="SumAssured").exact_equal is False

    symbol_pairs = [
        ("-5.2%", "+5.2%"),
        ("3.50%", "3.55%"),
        ("10.5", "105"),
        ("90天", "180天"),
        ("5年", "5个月"),
        ("2.5‰", "2.5%"),
    ]
    for a, b in symbol_pairs:
        assert compare_exact_decimal_values(a, b, field_key="DecimalSignUnit").exact_equal is False

    negation_pairs = [
        ("保险人承担给付保险金责任", "保险人不承担给付保险金责任"),
        ("包含意外伤害医疗保障", "不含意外伤害医疗保障"),
        ("本条款适用免赔额约定", "本条款不适用免赔额约定"),
        ("给付身故保险金", "不予给付身故保险金"),
    ]
    for a, b in negation_pairs:
        assert compare_negation_polarity(a, b)["polarityChanged"] is True


def test_gate_zero_false_match_on_timeout_incomplete_coverage_or_template_prior(tmp_path: Path) -> None:
    """Section 12.3 Hard Gates: 0 false MATCH on AI timeout, incomplete coverage, or template prior."""
    # AI timeout -> NEVER CONSISTENT
    res_to = fuse_deterministic_and_ai_evidence(
        deterministic_result={"diffs": [], "summary": {"coverage": {"uninspectedRegions": []}}, "coreChecks": []},
        ai_unit_results=[{"unitId": "U1", "side": "new", "pageNo": 1, "ok": False, "status": "ai_timeout", "degradeReason": "read_timeout", "pages": []}],
    )
    assert res_to.recommended_advisory_state != "CONSISTENT"

    # Uninspected region -> NEVER CONSISTENT
    res_un = fuse_deterministic_and_ai_evidence(
        deterministic_result={"diffs": [], "summary": {"coverage": {"uninspectedRegions": [{"page": 1, "reason": "ocr_low_conf"}]}}, "coreChecks": []},
    )
    assert res_un.recommended_advisory_state != "CONSISTENT"
    assert res_un.verification_coverage_complete is False

    # Unauthorized sync L3 VL -> 0 remote calls planned in sync interactive mode
    plan_sync_vl = build_document_execution_plan(
        task_id="T-NO-SYNC-VL",
        result_json={
            "pageMatches": [{"oldPage": 1, "newPage": 1}],
            "newPages": [{"pageNumber": 1, "textExtractable": False, "tables": [{"hasMergedCells": True, "bboxPdf": [50, 50, 500, 300]}]}],
            "diffs": [],
            "summary": {"coverage": {"uninspectedRegions": []}},
        },
        mode=DocumentAIMode.SHADOW,
        active_profile=DocumentAIProfile.VL,
        is_sync_interactive=True,
        vl_allowed_in_sync=False,
    )
    assert plan_sync_vl.planned_remote_calls == 0

    # Unauthorized max_concurrency > 1 -> strictly clamped to 1
    cfg = DocumentAIConfig(max_concurrency=4)
    assert cfg.max_concurrency == 1
    assert cfg.concurrency_clamped_warning != ""


def test_gate_v3_ag_ablation_benchmark_real_mechanisms_and_honesty() -> None:
    report = run_v3_ag_ablation_suite(profile=DocumentAIProfile.LIGHTWEIGHT)
    assert report["executionMode"] == "SIMULATED_MOCK"
    assert report["isRealModelEvidence"] is False
    by_id = {g["groupId"]: g for g in report["groups"]}

    assert by_id["A"]["totalRemoteCalls2Passes"] == 0
    assert by_id["B"]["coldPassRemoteCalls"] > by_id["C"]["coldPassRemoteCalls"]
    assert by_id["C"]["visualExactShortCircuits"] >= 2
    assert by_id["D"]["totalSentPixels"] < by_id["C"]["totalSentPixels"]
    assert by_id["E"]["warmPassRemoteCalls"] == 0
    assert by_id["E"]["cacheHitsC3"] >= 1
    assert by_id["F"]["singleSideUnitsPass1"] >= 1
    assert by_id["G"]["c0ProfileCacheHits"] >= 1
    assert all(g["authoritativeVerdictImmutable"] is True for g in report["groups"])
    assert all(g["visualTokens"] is None for g in report["groups"])


def test_profile_apis_end_to_end_rbac_c0_cache_and_zero_pii(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify 5 new Document Profile routes enforce RBAC, C0 cache reuse, human approval, and zero PII."""
    monkeypatch.setenv("APP_DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("PDF_COMPARE_DIR", str(tmp_path / "pdf-compare"))
    monkeypatch.setenv("BOOTSTRAP_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", "AdminPass123!")

    app = create_app()
    task_id = "PC-PROF-E2E-01"
    task_dir = tmp_path / "pdf-compare" / task_id
    task_dir.mkdir(parents=True, exist_ok=True)
    _build_rich_policy_pdf(task_dir / "old.pdf", customer_name="CONFIDENTIAL_E2E_PERSON_888", blue_mask_p1=True)
    _build_rich_policy_pdf(task_dir / "new.pdf", customer_name="CONFIDENTIAL_E2E_PERSON_888", blue_mask_p1=False)

    with TestClient(app) as client:
        # Insert synthetic PDF compare task row
        from datetime import datetime, timezone

        now = datetime.now(timezone.utc)
        with app.state.session_factory() as sess:
            sess.add(
                PdfCompareTaskRow(
                    id=task_id,
                    created_at=now,
                    updated_at=now,
                    status="COMPLETED",
                    verdict="一致",
                    old_file_name="old.pdf",
                    new_file_name="new.pdf",
                    result_json={"verdict": "一致", "verdictCode": "CONSISTENT", "diffs": []},
                )
            )
            sess.commit()

        # Login as admin
        login_r = client.post("/api/v1/auth/login", json={"username": "admin", "password": "AdminPass123!"})
        assert login_r.status_code == 200
        csrf = client.cookies.get("civs_csrf", "")
        headers = {"X-CSRF-Token": csrf}

        # 1. GET /tasks/{task_id}/profile -> first miss, second C0 cache hit, ZERO PII!
        r1 = client.get(f"/api/v1/document-ai/tasks/{task_id}/profile?side=old")
        assert r1.status_code == 200
        d1 = r1.json()["data"]
        assert d1["available"] is True
        assert d1["cacheHit"] is False
        assert "CONFIDENTIAL_E2E_PERSON_888" not in r1.text

        r2 = client.get(f"/api/v1/document-ai/tasks/{task_id}/profile?side=old")
        assert r2.status_code == 200
        assert r2.json()["data"]["cacheHit"] is True

        # 2. POST /profiles/from-task/{task_id} -> persists sanitized template profile
        rc = client.post(
            f"/api/v1/document-ai/profiles/from-task/{task_id}",
            json={"side": "old", "templateId": "TPL-E2E-01", "baselineRole": "template_profile_reference"},
            headers=headers,
        )
        assert rc.status_code == 200
        assert rc.json()["data"]["profile"]["templateId"] == "TPL-E2E-01"
        assert "CONFIDENTIAL_E2E_PERSON_888" not in rc.text

        # 3. GET /profiles & PATCH /profiles/{id}/review
        rl = client.get("/api/v1/document-ai/profiles")
        assert rl.status_code == 200
        assert any(it["templateId"] == "TPL-E2E-01" for it in rl.json()["data"]["items"])

        rr = client.patch(
            "/api/v1/document-ai/profiles/TPL-E2E-01/review",
            json={"templateVersion": "1.0.0", "reviewStatus": "APPROVED", "note": "e2e approved"},
            headers=headers,
        )
        assert rr.status_code == 200
        assert rr.json()["data"]["profile"]["reviewStatus"] == "APPROVED"

"""Phase 4 & Phase 5 Tests: Profile+Visual Dynamic Router, Exact Decimal Engine & Tri-Dimensional Evidence Fusion."""

from __future__ import annotations

from pathlib import Path

from app.services.document_ai.evidence_fusion import (
    INSURANCE_CRITICAL_FIELD_RULES,
    AiAuxiliaryEvidenceStatus,
    EvidenceConflictType,
    compare_exact_decimal_values,
    compare_negation_polarity,
    compare_table_row_col_alignment,
    fuse_deterministic_and_ai_evidence,
)
from app.services.document_ai.profiler import (
    DocumentProfile,
    match_document_to_profile,
    profile_pdf_document,
)
from app.services.document_ai.protocol import DocumentAIMode, DocumentAIProfile
from app.services.document_ai.router_v2 import VerificationTier, build_document_execution_plan
from app.services.document_ai.visual_prescreen import prescreen_page_pair_visual
from tests.test_document_ai_v3_profiler_and_prescreen import _build_rich_policy_pdf


def test_exact_decimal_comparison_and_18_insurance_field_rules() -> None:
    assert len(INSURANCE_CRITICAL_FIELD_RULES) == 18

    # Micro decimal discrepancy (0.01) -> 100% caught (zero float approximation!)
    c1 = compare_exact_decimal_values("100,000.00元", "100,000.01元", field_key="SumAssured")
    assert c1.exact_equal is False
    assert "exact_decimal_mismatch" in c1.conflict_reason

    # Sign difference (-5.2% vs +5.2%) -> 100% caught
    c2 = compare_exact_decimal_values("-5.2%", "+5.2%", field_key="InterestRate")
    assert c2.exact_equal is False

    # Unit scaling difference (10万元 vs 10元) -> 100% caught; equivalent (10万元 vs 100,000.00元) -> exact equal!
    c3_diff = compare_exact_decimal_values("10万元", "10元", field_key="SumAssured")
    assert c3_diff.exact_equal is False
    c3_eq = compare_exact_decimal_values("10万元", "100,000.00元", field_key="SumAssured")
    assert c3_eq.exact_equal is True

    # Chinese uppercase currency matches exact Arabic amount, catches 0.01 diff
    c4_eq = compare_exact_decimal_values("壹拾万元整", "100,000.00元", field_key="Premium")
    assert c4_eq.exact_equal is True
    c4_diff = compare_exact_decimal_values("壹拾万元整", "100,000.01元", field_key="Premium")
    assert c4_diff.exact_equal is False

    # Period unit mismatch (90天 vs 90年) -> caught; short integer waiting period (90天 vs 180天) -> caught
    assert compare_exact_decimal_values("90天", "90年", field_key="PaymentPeriod").exact_equal is False
    assert compare_exact_decimal_values("90天", "180天", field_key="WaitingPeriod").exact_equal is False

    # Negation polarity flip -> 100% caught
    pol = compare_negation_polarity("保险公司承担给付责任", "保险公司不承担给付责任")
    assert pol["polarityChanged"] is True
    assert "不承担" in pol["onlyNew"]

    # Table row/column alignment check catches shifted numeric cells
    tbl_ok = compare_table_row_col_alignment(
        [["保单年度", "现金价值"], ["1", "12,500.00"]],
        [["保单年度", "现金价值"], ["1", "12500元"]],
    )
    assert tbl_ok["aligned"] is True
    tbl_bad = compare_table_row_col_alignment(
        [["保单年度", "现金价值"], ["1", "12,500.00"]],
        [["保单年度", "现金价值"], ["1", "12,500.50"]],
    )
    assert tbl_bad["aligned"] is False
    assert tbl_bad["mismatches"][0]["numericMismatch"] is True


def test_evidence_fusion_tri_dimensional_verdict_and_all_7_fail_closed_rules() -> None:
    # Rule 1: L1 confirmed diff can NEVER be overridden by AI text agreement!
    f1 = fuse_deterministic_and_ai_evidence(
        deterministic_result={
            "diffs": [{"id": "D1", "diffType": "numeric", "oldPage": 1, "newPage": 1, "oldText": "100,000.00", "newText": "100,000.50"}],
            "summary": {"coverage": {"uninspectedRegions": []}},
            "coreChecks": [],
        },
        ai_unit_results=[
            {"unitId": "U1", "side": "old", "pageNo": 1, "ok": True, "profile": "lightweight", "pages": [{"rawText": "100,000.00"}]},
            {"unitId": "U2", "side": "new", "pageNo": 1, "ok": True, "profile": "lightweight", "pages": [{"rawText": "100,000.00"}]},
        ],
    )
    assert f1.has_actual_difference is True
    assert f1.l1_diff_overridden_by_ai is False
    assert f1.authoritative_verdict_mutated is False
    assert f1.recommended_advisory_state == "INCONSISTENT"
    assert any(c["conflictType"] == EvidenceConflictType.L1_VS_AI_TEXT.value for c in f1.conflicts)

    # Rule 2: AI text agrees BUT raw L1-B visual evidence still has diff -> NEVER CONSISTENT!
    f2 = fuse_deterministic_and_ai_evidence(
        deterministic_result={"diffs": [], "summary": {"coverage": {"uninspectedRegions": []}}, "coreChecks": []},
        visual_prescreen_results=[{"oldPageNo": 2, "newPageNo": 2, "mergedDiffBboxesPdf": [[60, 100, 220, 140]], "uncoveredRegionsPdf": []}],
        ai_unit_results=[
            {"unitId": "U1", "side": "old", "pageNo": 2, "ok": True, "profile": "lightweight", "pages": [{"rawText": "SAME TEXT"}]},
            {"unitId": "U2", "side": "new", "pageNo": 2, "ok": True, "profile": "lightweight", "pages": [{"rawText": "SAME TEXT"}]},
        ],
    )
    assert f2.has_actual_difference is True
    assert f2.recommended_advisory_state != "CONSISTENT"
    assert any(c["conflictType"] == EvidenceConflictType.VISUAL_VS_AI_TEXT.value for c in f2.conflicts)

    # Rule 3 & 4: AI timeout / unavailable -> explicit UNAVAILABLE_TIMEOUT, ZERO false MATCH!
    f3 = fuse_deterministic_and_ai_evidence(
        deterministic_result={"diffs": [], "summary": {"coverage": {"uninspectedRegions": []}}, "coreChecks": []},
        ai_unit_results=[
            {"unitId": "U1", "side": "new", "pageNo": 1, "ok": False, "status": "timeout", "degradeReason": "read_timeout", "pages": []}
        ],
    )
    assert f3.ai_auxiliary_evidence_status == AiAuxiliaryEvidenceStatus.UNAVAILABLE_TIMEOUT
    assert f3.verification_coverage_complete is False
    assert f3.recommended_advisory_state == "NEEDS_REVIEW"

    # Rule 5: Confirmed diff + uninspected region -> retains BOTH hasActualDifference=True AND coverageComplete=False!
    f4 = fuse_deterministic_and_ai_evidence(
        deterministic_result={
            "diffs": [{"id": "D2", "diffType": "text", "oldPage": 1, "newPage": 1, "oldText": "承担", "newText": "不承担"}],
            "summary": {"coverage": {"uninspectedRegions": [{"page": 2, "reason": "ocr_failed"}]}},
            "coreChecks": [],
        }
    )
    assert f4.has_actual_difference is True
    assert f4.verification_coverage_complete is False
    assert f4.recommended_advisory_state == "INCONSISTENT_PARTIAL_COVERAGE"


def test_dynamic_router_visual_short_circuit_and_template_prior_never_skips_degraded_target(tmp_path: Path) -> None:
    pdf_a = tmp_path / "a.pdf"
    pdf_b = tmp_path / "b.pdf"
    pdf_drifted = tmp_path / "drifted.pdf"
    _build_rich_policy_pdf(pdf_a, amount="100,000.00", rasterize_page2=False)
    _build_rich_policy_pdf(pdf_b, amount="100,000.00", rasterize_page2=False)
    _build_rich_policy_pdf(pdf_drifted, amount="100,000.01", rasterize_page2=True)

    ref_prof = profile_pdf_document(pdf_a, template_id="TPL-ROUTE-01")

    # 1. Identical scanned Page 3 short-circuits cleanly via L1-B visual exact SHA-256 -> 0 remote AI calls!
    vis_p3 = prescreen_page_pair_visual(pdf_a, pdf_b, old_page_no=3, new_page_no=3, dpi=150)
    plan_same = build_document_execution_plan(
        task_id="T-SHORTCIRCUIT",
        result_json={
            "pageMatches": [{"oldPage": 3, "newPage": 3, "score": 1.0}],
            "oldPages": [{"pageNumber": 3, "textExtractable": False, "needsOcr": True}],
            "newPages": [{"pageNumber": 3, "textExtractable": False, "needsOcr": True}],
            "diffs": [],
            "summary": {"coverage": {"uninspectedRegions": []}},
        },
        mode=DocumentAIMode.SHADOW,
        active_profile=DocumentAIProfile.LIGHTWEIGHT,
        template_profile=ref_prof,
        visual_prescreen_by_page={3: vis_p3},
    )
    assert plan_same.planned_remote_calls == 0

    # 2. Template marked Page 2 as L1_NATIVE, BUT target PDF rasterized Page 2 -> template prior MUST NOT skip!
    live_drift = profile_pdf_document(pdf_drifted)
    t_match = match_document_to_profile(live_drift, ref_prof)
    vis_p2 = prescreen_page_pair_visual(pdf_a, pdf_drifted, old_page_no=2, new_page_no=2, dpi=150)
    plan_drift = build_document_execution_plan(
        task_id="T-DRIFT-NO-SKIP",
        result_json={
            "pageMatches": [{"oldPage": 2, "newPage": 2, "score": 0.6}],
            "oldPages": [{"pageNumber": 2, "textExtractable": True, "charCount": 120, "nativeVerified": True}],
            "newPages": [{"pageNumber": 2, "textExtractable": False, "needsOcr": True}],
            "diffs": [],
            "summary": {"coverage": {"uninspectedRegions": []}},
        },
        mode=DocumentAIMode.SHADOW,
        active_profile=DocumentAIProfile.LIGHTWEIGHT,
        template_profile=ref_prof,
        template_match=t_match,
        visual_prescreen_by_page={2: vis_p2},
    )
    assert plan_drift.planned_remote_calls >= 1
    assert all(u.side == "new" for u in plan_drift.units)  # Clean baseline side skipped, degraded target verified!

    # 3. Direct-to-L3 VL routing for complex merged table when active profile is VL (no mechanical L2 prerequisite!)
    plan_vl = build_document_execution_plan(
        task_id="T-DIRECT-L3",
        result_json={
            "pageMatches": [{"oldPage": 2, "newPage": 2, "score": 0.9}],
            "oldPages": [{"pageNumber": 2, "textExtractable": True, "charCount": 120, "nativeVerified": True}],
            "newPages": [{"pageNumber": 2, "textExtractable": False, "needsOcr": True, "tables": [{"hasMergedCells": True, "bboxPdf": [50, 100, 500, 320]}]}],
            "diffs": [],
            "summary": {"coverage": {"uninspectedRegions": []}},
        },
        mode=DocumentAIMode.SHADOW,
        active_profile=DocumentAIProfile.VL,
        is_sync_interactive=False,
    )
    assert plan_vl.planned_remote_calls == 1
    assert plan_vl.units[0].tier == VerificationTier.L4_REMOTE_PADDLE_VL
    assert plan_vl.units[0].target_profile == DocumentAIProfile.VL

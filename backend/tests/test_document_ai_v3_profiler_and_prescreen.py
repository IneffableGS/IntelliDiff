"""Phase 0 & Phase 1 Tests: Reference Document Profiler, Template Drift, L0 Preflight & L1-B Visual Prescreen."""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pymupdf
import pytest

from app.services.document_ai.profiler import (
    DocumentProfile,
    DocumentProfileStore,
    match_document_to_profile,
    profile_pdf_document,
    render_profile_route_report_html,
)
from app.services.document_ai.visual_prescreen import (
    choose_visual_prescreen_dpi,
    extract_or_render_page_visual,
    prescreen_page_pair_visual,
    run_l0_document_preflight,
    safe_register_page_pair,
)


def _make_sample_png(width: int, height: int, *, text: str = "", bg=(255, 255, 255), red_circle: bool = False, blue_rect: tuple[int, int, int, int] | None = None) -> bytes:
    img = np.full((height, width, 3), bg, dtype=np.uint8)
    if text:
        cv2.putText(img, text, (40, height // 2), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (20, 20, 20), 2, cv2.LINE_AA)
    if red_circle:
        cv2.circle(img, (width - 90, height - 90), 36, (20, 20, 215), 4)
    if blue_rect is not None:
        x0, y0, x1, y1 = blue_rect
        cv2.rectangle(img, (x0, y0), (x1, y1), (220, 60, 20), -1)  # BGR blue
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return buf.tobytes()


def _build_rich_policy_pdf(path: Path, *, customer_name: str = "ZHANG_SAN_SECRET", amount: str = "100,000.00", rasterize_page2: bool = False, blue_mask_p1: bool = False) -> None:
    doc = pymupdf.open()
    try:
        # Shared stationery background image reused on multiple pages
        bg_png = _make_sample_png(595, 842, bg=(252, 253, 255))

        # Page 1: Native policy contract page with stationery bg + key business fields + red seal + optional blue mask
        p1 = doc.new_page(width=595, height=842)
        p1.insert_image(pymupdf.Rect(0, 0, 595, 842), stream=bg_png)
        p1.insert_text((60, 90), "PolicyNo: 88081234567890", fontsize=12)
        p1.insert_text((60, 120), f"Applicant: {customer_name}", fontsize=12)
        p1.insert_text((60, 150), f"SumAssured: {amount} RMB WaitingPeriod: 90 days", fontsize=12)
        p1.insert_text((60, 180), "Exclusions: not covered under illegal acts", fontsize=11)
        # Draw a red official seal circle
        p1.draw_circle(pymupdf.Point(480, 720), 34, color=(0.85, 0.1, 0.1), width=3.5)
        if blue_mask_p1:
            p1.draw_rect(pymupdf.Rect(110, 106, 290, 128), color=(0.05, 0.2, 0.85), fill=(0.05, 0.2, 0.85))

        # Page 2: Either native bordered table (reusing bg) OR rasterized scanned page (for drift test)
        p2 = doc.new_page(width=595, height=842)
        if rasterize_page2:
            scan_png = _make_sample_png(1240, 1754, text=f"SCANNED PREMIUM {amount}")
            p2.insert_image(pymupdf.Rect(0, 0, 595, 842), stream=scan_png)
        else:
            p2.insert_image(pymupdf.Rect(0, 0, 595, 842), stream=bg_png)
            # Draw simple 4x3 bordered grid table
            x_cols = [60, 180, 320, 480]
            y_rows = [100, 130, 160, 190, 220]
            for x in x_cols:
                p2.draw_line((x, y_rows[0]), (x, y_rows[-1]), color=(0, 0, 0), width=1.0)
            for y in y_rows:
                p2.draw_line((x_cols[0], y), (x_cols[-1], y), color=(0, 0, 0), width=1.0)
            p2.insert_text((70, 120), "Year", fontsize=10)
            p2.insert_text((190, 120), "CashValue", fontsize=10)
            p2.insert_text((330, 120), "Surrender", fontsize=10)
            for ri in range(1, 4):
                p2.insert_text((70, y_rows[ri] + 18), f"{ri}", fontsize=10)
                p2.insert_text((190, y_rows[ri] + 18), f"{ri * 12500}.00", fontsize=10)
                p2.insert_text((330, y_rows[ri] + 18), f"{ri * 11000}.00", fontsize=10)

        # Page 3: Pure scanned cover/clause image page (safe direct XObject candidate!)
        p3 = doc.new_page(width=595, height=842)
        clause_png = _make_sample_png(1240, 1754, text="CLAUSE PAGE STANDARD TERMS")
        p3.insert_image(pymupdf.Rect(0, 0, 595, 842), stream=clause_png)

        doc.save(str(path))
    finally:
        doc.close()


def test_profiler_zero_pii_and_accurate_region_classification(tmp_path: Path) -> None:
    pdf_path = tmp_path / "ref_policy.pdf"
    _build_rich_policy_pdf(pdf_path, customer_name="SUPER_SECRET_CLIENT_NAME_999", blue_mask_p1=True)

    profile = profile_pdf_document(pdf_path, baseline_role="template_profile_reference", template_id="TPL-TEST-01")
    prof_dict = profile.to_dict()
    serialized = json.dumps(prof_dict, ensure_ascii=False)
    html_report = render_profile_route_report_html(profile)

    # Privacy hard invariant: ZERO raw customer name or policy number in JSON or HTML report!
    assert "SUPER_SECRET_CLIENT_NAME_999" not in serialized
    assert "88081234567890" not in serialized
    assert "SUPER_SECRET_CLIENT_NAME_999" not in html_report
    assert "88081234567890" not in html_report

    assert profile.page_count == 3
    assert profile.integrity_status == "VALID"
    assert profile.baseline_role == "template_profile_reference"
    # V3.1 Section 3.2: human blue-paint redaction is NOT a product feature; generic opaque occlusion IS detected!
    assert profile.redaction_mask_pages == []
    assert profile.template_reuse_potential["isHeuristic"] is True
    assert profile.template_reuse_potential["metricKind"] == "HEURISTIC_STRUCTURAL_INDEX"

    # Page 1: generic opaque vector-over-text occlusion flagged as hidden_or_anomalous_text (NOT blue-mask feature!)
    p1 = profile.pages[0]
    assert p1.visual_signals["blueRedactionMaskDetected"] is False
    assert p1.visual_signals["occludedTextDetected"] is True
    assert p1.visual_signals["occludedTextCount"] >= 1
    assert p1.visual_signals["redSealDetected"] is True
    assert not any(r.region_type == "redaction_mask_overlay" for r in p1.regions)
    assert any(r.region_type == "hidden_or_anomalous_text" for r in p1.regions)
    assert any(r.region_type == "seal_or_stamp" and r.recommended_route == "L1_VISUAL" for r in p1.regions)

    # Page 2: native table with healthy text routes to L1_NATIVE
    p2 = profile.pages[1]
    assert p2.table_summary["tableCount"] >= 1
    assert any(r.region_type in {"simple_table", "complex_table", "merged_cell_table"} and r.recommended_route == "L1_NATIVE" for r in p2.regions)

    # Page 3: pure scanned image page -> scanned_image + safeDirectExtract=True + L2_OCR
    p3 = profile.pages[2]
    assert p3.page_category == "scanned_image"
    assert p3.xobject_summary["safeDirectExtractCount"] == 1
    assert any(r.region_type == "scanned_text" and r.recommended_route == "L2_OCR" for r in p3.regions)

    # Roundtrip from_dict + DocumentProfileStore persistence & human review override
    store = DocumentProfileStore(tmp_path / "profiles")
    saved = store.save(profile)
    assert saved.is_file()
    loaded = DocumentProfile.from_dict(store.load_dict("TPL-TEST-01", "1.0.0"))
    assert loaded.template_id == "TPL-TEST-01"
    assert len(loaded.pages) == 3

    first_region_id = p1.regions[0].region_id
    updated = store.update_review_status(
        "TPL-TEST-01",
        "1.0.0",
        review_status="APPROVED",
        reviewer="admin",
        note="verified",
        region_route_overrides={first_region_id: "L1_VISUAL"},
    )
    assert updated["reviewStatus"] == "APPROVED"
    assert any(r["regionId"] == first_region_id and r["recommendedRoute"] == "L1_VISUAL" and r["generationBasis"] == "HUMAN_REVIEWED_OVERRIDE" for r in updated["pages"][0]["regions"])

    # Path traversal blocked
    with pytest.raises(ValueError):
        store.load_dict("../evil", "1.0.0")


def test_template_matching_and_drift_fallback_never_skips_target_visual_check(tmp_path: Path) -> None:
    ref_pdf = tmp_path / "ref.pdf"
    same_struct_diff_data = tmp_path / "policy_b.pdf"
    drifted_pdf = tmp_path / "drifted.pdf"

    _build_rich_policy_pdf(ref_pdf, customer_name="ALICE", amount="100,000.00", rasterize_page2=False)
    _build_rich_policy_pdf(same_struct_diff_data, customer_name="BOB", amount="250,000.50", rasterize_page2=False)
    _build_rich_policy_pdf(drifted_pdf, customer_name="CAROL", amount="100,000.00", rasterize_page2=True)

    ref_prof = profile_pdf_document(ref_pdf, template_id="TPL-POL-A")
    live_same = profile_pdf_document(same_struct_diff_data)
    live_drift = profile_pdf_document(drifted_pdf)

    # Same template, different business values -> MATCHED, yet visualCheckRequiredOnTarget MUST remain True!
    m_ok = match_document_to_profile(live_same, ref_prof)
    assert m_ok.match_status == "MATCHED"
    assert m_ok.fallback_to_dynamic is False
    assert m_ok.visual_check_required_on_target is True

    # Page 2 degraded from native table to scanned image -> DRIFT_DETECTED & page 2 falls back to dynamic!
    m_drift = match_document_to_profile(live_drift, ref_prof)
    assert m_drift.match_status in {"DRIFT_DETECTED", "MISMATCH_FALLBACK_DYNAMIC"}
    assert m_drift.visual_check_required_on_target is True
    p2_sig = next(s for s in m_drift.page_signals if s.live_page_no == 2)
    assert "native_text_degraded_or_rasterized" in p2_sig.drift_flags
    assert p2_sig.fallback_to_dynamic is True


def test_xobject_safe_extract_vs_visible_render_and_visual_prescreen(tmp_path: Path) -> None:
    pdf_a = tmp_path / "a.pdf"
    pdf_b = tmp_path / "b.pdf"
    _build_rich_policy_pdf(pdf_a, amount="100,000.00")
    _build_rich_policy_pdf(pdf_b, amount="100,000.01")

    # Page 3 is single unoverlapped XObject -> SAFE_DIRECT_XOBJECT allowed
    ext_p3 = extract_or_render_page_visual(pdf_a, 3, dpi=150)
    assert ext_p3.extraction_mode == "SAFE_DIRECT_XOBJECT"

    # Page 1 has native text + drawings over background XObject -> MUST render visible page!
    ext_p1 = extract_or_render_page_visual(pdf_a, 1, dpi=150)
    assert ext_p1.extraction_mode == "RENDERED_VISIBLE_PAGE"
    assert "native_text_overlay_present" in ext_p1.unsafe_direct_extract_reasons

    # Page 3 identical across A and B -> exact pixel SHA-256 match, ZERO AI escalation!
    vis_p3 = prescreen_page_pair_visual(pdf_a, pdf_b, old_page_no=3, new_page_no=3, dpi=150)
    assert vis_p3.exact_page_pixel_match is True
    assert vis_p3.ai_escalation_needed is False
    assert vis_p3.dhash_used_as_sole_criterion is False
    assert vis_p3.low_res_sufficient_for_final is False

    # Page 1 differs by 0.01 in SumAssured -> visual prescreen detects exact localized diff box!
    vis_p1 = prescreen_page_pair_visual(pdf_a, pdf_b, old_page_no=1, new_page_no=1, dpi=150)
    assert vis_p1.exact_page_pixel_match is False
    assert vis_p1.ai_escalation_needed is True
    assert len(vis_p1.merged_diff_bboxes_pdf) >= 1
    assert vis_p1.exact_identical_tiles > vis_p1.total_tiles * 0.70

    # L0 preflight on identical file vs different file
    l0_same, _, _ = run_l0_document_preflight(pdf_a, pdf_a, render_dpi=120)
    assert l0_same.identical_file_bytes is True
    assert l0_same.fast_path_eligible is True

    l0_diff, _, _ = run_l0_document_preflight(pdf_a, pdf_b, render_dpi=120)
    assert l0_diff.identical_file_bytes is False
    assert l0_diff.fast_path_eligible is False


def test_safe_registration_preserves_pre_post_and_blocks_excessive_shift() -> None:
    base = np.full((400, 300, 3), 255, dtype=np.uint8)
    cv2.putText(base, "SUM 100,000.00", (30, 120), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 2)
    cv2.rectangle(base, (25, 80), (260, 150), (0, 0, 0), 2)
    cv2.putText(base, "DATE 2026-01-01", (30, 260), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 2)

    # Small translation shift (+6px, +4px) -> safely aligned with non-overlap strips preserved
    mat_small = np.array([[1.0, 0.0, 6.0], [0.0, 1.0, 4.0]], dtype=np.float32)
    shifted_small = cv2.warpAffine(base, mat_small, (300, 400), borderValue=(255, 255, 255))
    _, reg_small = safe_register_page_pair(base, shifted_small, page_w_pt=300.0, page_h_pt=400.0)
    assert reg_small.applied is True
    assert reg_small.pre_registration_diff_ratio > reg_small.post_registration_diff_ratio
    assert reg_small.position_shift_detected is True
    assert len(reg_small.non_overlap_regions_pdf) >= 1

    # Huge shift (+60px, +40px) -> exceeds max_shift_px (25px) -> MUST refuse forced warp!
    mat_big = np.array([[1.0, 0.0, 60.0], [0.0, 1.0, 40.0]], dtype=np.float32)
    shifted_big = cv2.warpAffine(base, mat_big, (300, 400), borderValue=(255, 255, 255))
    _, reg_big = safe_register_page_pair(base, shifted_big, page_w_pt=300.0, page_h_pt=400.0, max_shift_px=25.0)
    assert reg_big.applied is False
    assert reg_big.post_registration_diff_ratio == reg_big.pre_registration_diff_ratio


def test_adaptive_dpi_tiers_and_pixel_budget_guard() -> None:
    d_match = choose_visual_prescreen_dpi(purpose="page_match", width_pt=595, height_pt=842)
    assert 96 <= d_match.dpi <= 150
    assert d_match.low_res_sufficient_for_final is False

    d_pre = choose_visual_prescreen_dpi(purpose="visual_prescreen", width_pt=595, height_pt=842)
    assert 150 <= d_pre.dpi <= 200

    # Small ROI fine numeric field -> 300-400 DPI!
    d_fine = choose_visual_prescreen_dpi(
        purpose="fine_numeric", width_pt=180, height_pt=45, has_small_digits_or_decimal=True, max_pixels=4_000_000
    )
    assert 300 <= d_fine.dpi <= 400
    assert d_fine.capped_by_pixel_budget is False

    # Huge full-page at 400 DPI capped cleanly by pixel budget
    d_cap = choose_visual_prescreen_dpi(
        purpose="fine_numeric", width_pt=709, height_pt=499, has_small_digits_or_decimal=True, max_pixels=2_000_000
    )
    assert d_cap.capped_by_pixel_budget is True
    assert d_cap.estimated_pixels <= 2_100_000

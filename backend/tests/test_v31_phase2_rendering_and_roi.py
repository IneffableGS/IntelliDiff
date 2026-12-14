"""Engine v3.1 Phase 2 targeted tests: Rendering-aware graphics & Semantic ROI Visual Comparison."""

from __future__ import annotations

from pathlib import Path

import pymupdf

from app.services.pdf_compare.engine import compare_pdf_bytes
from app.services.pdf_compare.extract import extract_document
from app.services.pdf_compare.graphics import diff_graphics_with_audit
from app.services.pdf_compare.semantic_roi_visual import run_semantic_roi_visual_audit
from app.services.pdf_compare.session import DocumentSession
from tests.diff_eval_v31.evaluator import check_coverage_overclaims


def _make_pdf_bytes(builder) -> bytes:
    doc = pymupdf.open()
    builder(doc)
    raw = doc.tobytes()
    doc.close()
    return raw


def test_phase2_white_box_occlusion_over_text_detected_on_1to1_and_reflow() -> None:
    """AUD-P0-01: White fill AFTER text (zOrder > text) must be detected as occlusion; white fill BEFORE text stays benign."""

    def _build_base(doc: pymupdf.Document) -> None:
        pg = doc.new_page(width=595, height=842)
        # Draw white background BEFORE text (harmless table/cell fill)
        pg.draw_rect(pymupdf.Rect(50, 80, 260, 120), color=None, fill=(1, 1, 1))
        pg.insert_text(pymupdf.Point(60, 105), "Sum Insured: 100,000 RMB", fontsize=12)
        pg.insert_text(pymupdf.Point(60, 145), "Waiting Period: 90 Days Standard Clause", fontsize=12)

    def _build_occluded(doc: pymupdf.Document) -> None:
        pg = doc.new_page(width=595, height=842)
        pg.draw_rect(pymupdf.Rect(50, 80, 260, 120), color=None, fill=(1, 1, 1))
        pg.insert_text(pymupdf.Point(60, 105), "Sum Insured: 100,000 RMB", fontsize=12)
        pg.insert_text(pymupdf.Point(60, 145), "Waiting Period: 90 Days Standard Clause", fontsize=12)
        # Draw opaque white rectangle AFTER text -> visually erases "100,000" while keeping text layer intact!
        pg.draw_rect(pymupdf.Rect(130, 90, 215, 112), color=None, fill=(1, 1, 1))

    base_b = _make_pdf_bytes(_build_base)
    occ_b = _make_pdf_bytes(_build_occluded)

    # 1) Same base vs base: white background BEFORE text produces ZERO occlusion diffs
    res_same = compare_pdf_bytes(base_b, base_b, task_id="P2-OCC-SAME", old_name="a.pdf", new_name="b.pdf")
    assert not any((d.get("evidence") or {}).get("kind") == "vector_occlusion" for d in res_same["diffs"])

    # 2) Base vs occluded (1:1): MUST detect vector_occlusion high-risk diff!
    res_1to1 = compare_pdf_bytes(base_b, occ_b, task_id="P2-OCC-1TO1", old_name="a.pdf", new_name="b.pdf")
    occ_diffs = [d for d in res_1to1["diffs"] if (d.get("evidence") or {}).get("kind") == "vector_occlusion"]
    assert occ_diffs, f"Expected vector_occlusion diff on 1:1, got: {[d.get('evidence') for d in res_1to1['diffs']]}"
    assert any(d.get("risk") == "high" for d in occ_diffs)

    # 3) Cross-orientation reflow (2 landscape pages -> 1 portrait page) with white occlusion on target
    def _build_landscape_2p(doc: pymupdf.Document) -> None:
        p1 = doc.new_page(width=842, height=595)
        for i in range(6):
            p1.insert_text(pymupdf.Point(60, 80 + i * 32), f"Clause {i+1}: Standard insurance benefit statement line {i+1}.", fontsize=11)
        p1.insert_text(pymupdf.Point(60, 300), "Sum Insured: 100,000 RMB", fontsize=12)
        p2 = doc.new_page(width=842, height=595)
        for i in range(6):
            p2.insert_text(pymupdf.Point(60, 80 + i * 32), f"Exclusion {i+1}: Standard policy exclusion statement item {i+1}.", fontsize=11)

    def _build_portrait_1p_occluded(doc: pymupdf.Document) -> None:
        p1 = doc.new_page(width=595, height=842)
        for i in range(6):
            p1.insert_text(pymupdf.Point(50, 70 + i * 26), f"Clause {i+1}: Standard insurance benefit statement line {i+1}.", fontsize=11)
        p1.insert_text(pymupdf.Point(50, 240), "Sum Insured: 100,000 RMB", fontsize=12)
        # Occlude "100,000" AFTER text on reflow portrait page!
        p1.draw_rect(pymupdf.Rect(120, 226, 205, 248), color=None, fill=(1, 1, 1))
        for i in range(6):
            p1.insert_text(pymupdf.Point(50, 300 + i * 26), f"Exclusion {i+1}: Standard policy exclusion statement item {i+1}.", fontsize=11)

    old_l2 = _make_pdf_bytes(_build_landscape_2p)
    new_p1 = _make_pdf_bytes(_build_portrait_1p_occluded)
    res_reflow = compare_pdf_bytes(old_l2, new_p1, task_id="P2-OCC-REFLOW", old_name="old.pdf", new_name="new.pdf")
    occ_reflow = [d for d in res_reflow["diffs"] if (d.get("evidence") or {}).get("kind") == "vector_occlusion"]
    assert occ_reflow, f"Expected vector_occlusion on reflow page! diffs={[(d.get('diffType'), (d.get('evidence') or {}).get('kind')) for d in res_reflow['diffs']]}"


def test_phase2_reflow_checkbox_concentric_stamp_and_vector_style_changes() -> None:
    """AUD-P0-02: Reflow groups must detect checkbox flips, concentric stamp inner changes, line width/dash/opacity changes, and small symbols."""

    def _build_old_2p(doc: pymupdf.Document) -> None:
        p1 = doc.new_page(width=842, height=595)
        for i in range(5):
            p1.insert_text(pymupdf.Point(60, 60 + i * 24), f"Section A clause {i+1}: policyholder coverage terms and conditions.", fontsize=11)
        # Checked vector checkbox next to "Auto Renew"
        p1.draw_rect(pymupdf.Rect(60, 200, 72, 212), color=(0, 0, 0), width=1.0)
        p1.draw_line(pymupdf.Point(62, 206), pymupdf.Point(65, 210), color=(0, 0, 0), width=1.2)
        p1.draw_line(pymupdf.Point(65, 210), pymupdf.Point(70, 202), color=(0, 0, 0), width=1.2)
        p1.insert_text(pymupdf.Point(80, 210), "Auto Renew Policy Option", fontsize=11)
        # Solid blue accent line (width 1.0)
        p1.draw_line(pymupdf.Point(60, 250), pymupdf.Point(220, 250), color=(0.1, 0.3, 0.8), width=1.0)
        # Small non-decorative green triangle/circle symbol (6pt)
        p1.draw_circle(pymupdf.Point(240, 250), 3.0, color=(0.1, 0.6, 0.2), fill=(0.1, 0.6, 0.2))

        p2 = doc.new_page(width=842, height=595)
        for i in range(5):
            p2.insert_text(pymupdf.Point(60, 60 + i * 24), f"Section B clause {i+1}: claim settlement and beneficiary rules.", fontsize=11)
        # Red concentric stamp with inner filled circle
        p2.draw_circle(pymupdf.Point(200, 260), 36, color=(0.85, 0.1, 0.1), width=2.0)
        p2.draw_circle(pymupdf.Point(200, 260), 12, color=(0.85, 0.1, 0.1), fill=(0.85, 0.1, 0.1))

    def _build_new_1p(doc: pymupdf.Document) -> None:
        p1 = doc.new_page(width=595, height=842)
        for i in range(5):
            p1.insert_text(pymupdf.Point(50, 60 + i * 22), f"Section A clause {i+1}: policyholder coverage terms and conditions.", fontsize=11)
        # UNCHECKED vector checkbox next to "Auto Renew"
        p1.draw_rect(pymupdf.Rect(50, 190, 62, 202), color=(0, 0, 0), width=1.0)
        p1.insert_text(pymupdf.Point(70, 200), "Auto Renew Policy Option", fontsize=11)
        # Dashed thick blue accent line (width 3.5, dashes)
        p1.draw_line(pymupdf.Point(50, 235), pymupdf.Point(210, 235), color=(0.1, 0.3, 0.8), width=3.5, dashes="[4 2] 0")
        # Small 6pt green symbol REMOVED!
        for i in range(5):
            p1.insert_text(pymupdf.Point(50, 280 + i * 22), f"Section B clause {i+1}: claim settlement and beneficiary rules.", fontsize=11)
        # Red concentric stamp: SAME outer circle radius 36, but inner filled circle REMOVED (changed inner structure)!
        p1.draw_circle(pymupdf.Point(200, 460), 36, color=(0.85, 0.1, 0.1), width=2.0)

    old_b = _make_pdf_bytes(_build_old_2p)
    new_b = _make_pdf_bytes(_build_new_1p)

    with DocumentSession(old_b) as osess, DocumentSession(new_b) as nsess:
        old_doc = extract_document(old_b, session=osess)
        new_doc = extract_document(new_b, session=nsess)
        pairs = [{"relation": "merge_candidate", "oldPages": [1, 2], "newPages": [1], "oldPage": 1, "newPage": 1, "confident": False}]
        diffs, audit = diff_graphics_with_audit(
            old_doc["pages"],
            new_doc["pages"],
            pairs,
            old_session=osess,
            new_session=nsess,
        )
        kinds = {(d.get("evidence") or {}).get("kind") for d in diffs}
        assert "checkbox_state_changed" in kinds, f"Missing reflow checkbox diff! kinds={kinds}"
        assert any(k in kinds for k in {"stamp_content_changed", "stamp_missing", "stamp_added"}), (
            f"Missing concentric stamp inner-change diff! kinds={kinds}"
        )
        assert any(k in kinds for k in {"missing_drawing", "added_drawing", "drawing_attr"}), (
            f"Missing line-style / small-symbol drawing diff! kinds={kinds}"
        )


def test_phase2_short_shaded_keyword_and_tall_warning_box_detected() -> None:
    """AUD-P1-02: Short high-risk shaded keywords (<8 chars) and tall multi-line shaded boxes (>72pt) must be detected."""

    def _build_old(doc: pymupdf.Document) -> None:
        pg = doc.new_page(width=595, height=842)
        # Short shaded keyword "不承担" (3 chars, ~40pt wide)
        pg.draw_rect(pymupdf.Rect(58, 86, 108, 104), color=None, fill=(0.85, 0.85, 0.85))
        pg.insert_text(pymupdf.Point(60, 100), "NO PAY", fontsize=11)
        # Tall shaded warning box (height=110pt > 72pt)
        pg.draw_rect(pymupdf.Rect(55, 160, 480, 270), color=None, fill=(0.90, 0.90, 0.90))
        for i in range(5):
            pg.insert_text(pymupdf.Point(65, 180 + i * 18), f"Risk Warning Line {i+1}: Policy surrender loss applies.", fontsize=10)

    def _build_new(doc: pymupdf.Document) -> None:
        pg = doc.new_page(width=595, height=842)
        # Both shadings removed while text remains identical
        pg.insert_text(pymupdf.Point(60, 100), "NO PAY", fontsize=11)
        for i in range(5):
            pg.insert_text(pymupdf.Point(65, 180 + i * 18), f"Risk Warning Line {i+1}: Policy surrender loss applies.", fontsize=10)

    old_b = _make_pdf_bytes(_build_old)
    new_b = _make_pdf_bytes(_build_new)
    res = compare_pdf_bytes(old_b, new_b, task_id="P2-SHADING", old_name="old.pdf", new_name="new.pdf")
    shading_diffs = [d for d in res["diffs"] if (d.get("evidence") or {}).get("kind") == "text_shading_removed"]
    assert len(shading_diffs) >= 2, f"Expected >=2 shading removed diffs (short + tall box), got: {shading_diffs}"


def test_phase2_semantic_roi_visual_cross_orientation_and_budget_cap() -> None:
    """Semantic ROI Visual detects local visual edits across orientation mismatch and respects budget cap honestly."""

    def _build_landscape(doc: pymupdf.Document) -> None:
        p = doc.new_page(width=842, height=595)
        p.insert_text(pymupdf.Point(60, 70), "Product Benefit Table Demonstration", fontsize=12)
        # Red stamp at top-right
        p.draw_circle(pymupdf.Point(700, 120), 32, color=(0.85, 0.1, 0.1), width=2.0)
        p.draw_line(pymupdf.Point(685, 120), pymupdf.Point(715, 120), color=(0.85, 0.1, 0.1), width=2.5)

    def _build_portrait(doc: pymupdf.Document) -> None:
        p = doc.new_page(width=595, height=842)
        p.insert_text(pymupdf.Point(60, 70), "Product Benefit Table Demonstration", fontsize=12)
        # Red stamp with altered inner cross -> vertical bar instead of horizontal bar!
        p.draw_circle(pymupdf.Point(450, 140), 32, color=(0.85, 0.1, 0.1), width=2.0)
        p.draw_line(pymupdf.Point(450, 105), pymupdf.Point(450, 135), color=(0.85, 0.1, 0.1), width=2.5)

    old_b = _make_pdf_bytes(_build_landscape)
    new_b = _make_pdf_bytes(_build_portrait)
    with DocumentSession(old_b) as osess, DocumentSession(new_b) as nsess:
        old_doc = extract_document(old_b, session=osess)
        new_doc = extract_document(new_b, session=nsess)
        pairs = [{"relation": "one_to_one", "oldPage": 1, "newPage": 1, "oldPages": [1], "newPages": [1], "confident": True}]
        roi_diffs, roi_report = run_semantic_roi_visual_audit(
            old_doc["pages"],
            new_doc["pages"],
            pairs,
            old_session=osess,
            new_session=nsess,
            max_rois_per_doc=10,
        )
        assert roi_report["executedCount"] >= 1, f"Expected Semantic ROI execution, got: {roi_report}"
        assert roi_diffs, f"Expected Semantic ROI visual diff on altered stamp inner bar, report={roi_report}"
        assert all((d.get("evidence") or {}).get("kind") == "semantic_roi_visual_diff" for d in roi_diffs)

        # Budget cap = 0 must skip cleanly and report uninspected overflow honestly
        _, capped_report = run_semantic_roi_visual_audit(
            old_doc["pages"],
            new_doc["pages"],
            pairs,
            old_session=osess,
            new_session=nsess,
            max_rois_per_doc=0,
        )
        assert capped_report["executedCount"] == 0
        assert capped_report["skippedBudgetCount"] >= 1


def test_phase2_real_product_manual_semantic_roi_and_zero_overclaims() -> None:
    p1 = Path("public/assets/aistudio/111108-______45473536.pdf")
    p2 = Path("public/assets/aistudio/111108-________________25715fba.pdf")
    if not p1.exists() or not p2.exists():
        return
    res = compare_pdf_bytes(
        p1.read_bytes(),
        p2.read_bytes(),
        task_id="P2-REAL-ROI",
        old_name=p1.name,
        new_name=p2.name,
        document_type="product_manual",
    )
    overclaims = check_coverage_overclaims(res)
    assert overclaims == [], f"Coverage overclaims on real manual: {overclaims}"
    comp = res["summary"]["coverageCompleteness"]
    # Visual on cross-orientation reflow manual must NEVER claim full-page verified!
    assert comp["channels"]["visual"]["status"] != "verified"
    # Semantic ROI report should be surfaced in summary
    roi_summary = res["summary"].get("semanticRoiVisual") or {}
    assert roi_summary.get("executedCount", 0) >= 1, f"Expected Semantic ROI execution on real manual: {roi_summary}"

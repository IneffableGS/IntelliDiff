"""Engine v3.1 Phase 5 End-to-End Difference-Level Evaluation Benchmark.

Evaluates Engine v3.1 across strictly separated splits using Hungarian 1:1 diff matching
(`backend/tests/diff_eval_v31/evaluator.py`), independent perturbation authenticity verification,
coverage-overclaim auditing, and strict true-negative FPR accounting:

1. `real_annotated`: 1 unique authorized real product-manual pair (B0_fwd, 7p landscape vs 4p portrait).
   Note: N=1 unique root document; never inflated by reversed copies.
2. `controlled_perturbation`: 18 authentic controlled perturbation test cases + 2 true-negative controls
   spanning every audit class AUD-P0-01 through AUD-P2-04.
3. `frozen_blind_test`: explicitly marked BLOCKED (external PDF assets absent in workspace).
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import fitz
import numpy as np
from PIL import Image

from app.services.pdf_compare.engine import compare_pdf_bytes
from tests.diff_eval_v31.evaluator import (
    aggregate_evaluation,
    check_coverage_overclaims,
    evaluate_sample,
    verify_perturbation_authenticity,
)
from tests.diff_eval_v31.schema import (
    GroundTruthDiff,
    SamplePairSpec,
)


def _make_png(
    w: int,
    h: int,
    color: tuple[int, int, int],
    inner_box: tuple[int, int, int, int, tuple[int, int, int]] | None = None,
) -> bytes:
    arr = np.full((h, w, 3), color, dtype=np.uint8)
    if inner_box is not None:
        x0, y0, x1, y1, c2 = inner_box
        arr[y0:y1, x0:x1] = c2
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


def _make_simple_pdf(
    lines: list[tuple[float, float, str, float]],
    *,
    width: float = 595.0,
    height: float = 842.0,
) -> bytes:
    doc = fitz.open()
    pg = doc.new_page(width=width, height=height)
    for x, y, txt, sz in lines:
        pg.insert_text((x, y), txt, fontsize=sz, fontname="helv")
    data = doc.tobytes()
    doc.close()
    return data


def build_controlled_perturbation_cases() -> list[tuple[SamplePairSpec, bytes, bytes, dict[str, Any]]]:
    """Build 18 authentic perturbations + 2 true-negative controls covering AUD-P0-01..AUD-P2-04.

    Each tuple is `(spec, old_pdf_bytes, new_pdf_bytes, authenticity_kwargs)`.
    """
    cases: list[tuple[SamplePairSpec, bytes, bytes, dict[str, Any]]] = []

    # --- Control 1: Identical native 1:1 true negative ---
    base_txt = _make_simple_pdf(
        [
            (50, 80, "Product Manual: Life Protection Plan A", 14),
            (50, 120, "Waiting period: 90 days. Cooling-off period: 10 days.", 11),
            (50, 150, "Annual premium: 100,000 USD. Payout ratio: 160%.", 11),
        ]
    )
    cases.append(
        (
            SamplePairSpec(
                sample_id="TN_01_identical_1to1",
                dataset_split="controlled_perturbation",
                source_document_id="synth_base_life_plan_a",
                document_type="general",
                expected_verdict="PASS",
                is_true_negative=True,
                expected_diffs=(),
                description="True-negative identical 1:1 native PDF",
            ),
            base_txt,
            base_txt,
            {},
        )
    )

    # --- Control 2: Clean cross-orientation 2:1 reflow true negative ---
    r_p1 = (
        "Section 1 Coverage: Policy covers accidental and natural death up to age 75 with annual premium 100000 USD. "
        * 2
    )
    r_p2 = (
        "Section 2 Surrender: Cooling off period is 10 calendar days and surrender fee shall not exceed 10 USD. "
        * 2
    )
    doc_o = fitz.open()
    for seg in (r_p1, r_p2):
        pg = doc_o.new_page(width=728, height=516)
        pg.insert_textbox(fitz.Rect(40, 40, 680, 460), seg, fontsize=11, fontname="helv")
    reflow_old = doc_o.tobytes()
    doc_o.close()
    doc_n = fitz.open()
    pg = doc_n.new_page(width=595, height=842)
    pg.insert_textbox(fitz.Rect(40, 40, 555, 780), r_p1 + "\n" + r_p2, fontsize=11, fontname="helv")
    reflow_new = doc_n.tobytes()
    doc_n.close()
    cases.append(
        (
            SamplePairSpec(
                sample_id="TN_02_clean_reflow_2to1",
                dataset_split="controlled_perturbation",
                source_document_id="synth_reflow_2to1",
                document_type="general",
                expected_verdict="REVIEW_REQUIRED",
                is_true_negative=True,
                expected_diffs=(),
                expected_page_groups=(((1, 2), (1,)),),
                description="True-negative clean 2:1 cross-orientation reflow (no content diff, Fail-Closed REVIEW_REQUIRED)",
            ),
            reflow_old,
            reflow_new,
            {},
        )
    )

    # --- CP01: Critical numeric amount change ---
    mut_amt = _make_simple_pdf(
        [
            (50, 80, "Product Manual: Life Protection Plan A", 14),
            (50, 120, "Waiting period: 90 days. Cooling-off period: 10 days.", 11),
            (50, 150, "Annual premium: 120,000 USD. Payout ratio: 160%.", 11),
        ]
    )
    cases.append(
        (
            SamplePairSpec(
                sample_id="CP01_amount_mutation",
                dataset_split="controlled_perturbation",
                source_document_id="synth_base_life_plan_a",
                document_type="general",
                expected_verdict="FAIL",
                expected_diffs=(
                    GroundTruthDiff(
                        gt_id="CP01-D1",
                        category="numeric",
                        sub_type="amount_change",
                        old_content="100,000",
                        new_content="120,000",
                        expected_change="Annual premium mutated 100,000 -> 120,000",
                        old_page=1,
                        new_page=1,
                        key_tokens=("100,000", "120,000"),
                        severity="critical",
                    ),
                ),
                description="Numeric premium 100,000 -> 120,000",
            ),
            base_txt,
            mut_amt,
            {"kind": "amount_change", "page_number": 1, "expected_present": "120,000", "expected_absent": "100,000"},
        )
    )

    # --- CP02: Short integer waiting-period mutation (10 -> 15) ---
    mut_wait = _make_simple_pdf(
        [
            (50, 80, "Product Manual: Life Protection Plan A", 14),
            (50, 120, "Waiting period: 90 days. Cooling-off period: 15 days.", 11),
            (50, 150, "Annual premium: 100,000 USD. Payout ratio: 160%.", 11),
        ]
    )
    cases.append(
        (
            SamplePairSpec(
                sample_id="CP02_waiting_period_short_int",
                dataset_split="controlled_perturbation",
                source_document_id="synth_base_life_plan_a",
                document_type="general",
                expected_verdict="FAIL",
                expected_diffs=(
                    GroundTruthDiff(
                        gt_id="CP02-D1",
                        category="numeric",
                        sub_type="short_int_change",
                        old_content="10",
                        new_content="15",
                        expected_change="Cooling-off period 10 -> 15 days",
                        old_page=1,
                        new_page=1,
                        key_tokens=("10", "15"),
                        severity="high",
                    ),
                ),
                description="Cooling-off period 10 -> 15 days",
            ),
            base_txt,
            mut_wait,
            {"kind": "short_int_change", "page_number": 1, "expected_present": "15 days", "expected_absent": "10 days"},
        )
    )

    # --- CP03: Negation / polarity flip ---
    neg_old = _make_simple_pdf([(50, 100, "The insurer shall not be liable for pre-existing illness claims.", 11)])
    neg_new = _make_simple_pdf([(50, 100, "The insurer shall be liable for pre-existing illness claims.", 11)])
    cases.append(
        (
            SamplePairSpec(
                sample_id="CP03_negation_flip",
                dataset_split="controlled_perturbation",
                source_document_id="synth_negation_clause",
                document_type="general",
                expected_verdict="FAIL",
                expected_diffs=(
                    GroundTruthDiff(
                        gt_id="CP03-D1",
                        category="text",
                        sub_type="negation_flip",
                        old_content="shall not",
                        new_content="shall",
                        expected_change="Negation removed: shall not -> shall",
                        old_page=1,
                        new_page=1,
                        key_tokens=("not",),
                        severity="critical",
                    ),
                ),
                description="Negation removed: shall not -> shall",
            ),
            neg_old,
            neg_new,
            {"kind": "negation_flip", "page_number": 1, "expected_present": "shall be liable", "expected_absent": "shall not"},
        )
    )

    # --- CP04: AUD-P0-01 Opaque white-box vector occlusion over text ---
    doc_occ_o = fitz.open()
    pg = doc_occ_o.new_page(width=595, height=842)
    pg.insert_text(
        (60, 120),
        "Exclusion Clause: Intentional self-harm is not covered within 2 years.",
        fontsize=11,
        fontname="helv",
    )
    occ_old = doc_occ_o.tobytes()
    doc_occ_o.close()
    doc_occ_n = fitz.open()
    pg = doc_occ_n.new_page(width=595, height=842)
    pg.insert_text(
        (60, 120),
        "Exclusion Clause: Intentional self-harm is not covered within 2 years.",
        fontsize=11,
        fontname="helv",
    )
    pg.draw_rect(fitz.Rect(55, 108, 430, 128), color=None, fill=(1, 1, 1))  # Drawn AFTER text!
    occ_new = doc_occ_n.tobytes()
    doc_occ_n.close()
    cases.append(
        (
            SamplePairSpec(
                sample_id="CP04_white_box_occlusion",
                dataset_split="controlled_perturbation",
                source_document_id="synth_white_box_occlusion",
                document_type="general",
                expected_verdict="FAIL",
                expected_diffs=(
                    GroundTruthDiff(
                        gt_id="CP04-D1",
                        category="graphic",
                        sub_type="vector_occlusion",
                        expected_change="Opaque white rectangle covers exclusion text",
                        old_page=1,
                        new_page=1,
                        severity="critical",
                        acceptable_equivalents=("vector_occlusion", "graphic", "visual"),
                    ),
                ),
                description="AUD-P0-01: Opaque white rectangle drawn over text",
            ),
            occ_old,
            occ_new,
            {"kind": "vector_occlusion", "page_number": 1, "expect_pixel_change": True},
        )
    )

    # --- CP05: AUD-P0-02 Concentric stamp inner ring edit ---
    def _stamp_pdf(inner_radius: float) -> bytes:
        d = fitz.open()
        p = d.new_page(width=595, height=842)
        p.insert_text((60, 100), "Authorized Policy Seal Document", fontsize=12, fontname="helv")
        p.draw_circle((460, 160), 34, color=(0.85, 0.1, 0.1), width=2.0)
        p.draw_circle((460, 160), inner_radius, color=(0.85, 0.1, 0.1), width=1.2)
        b = d.tobytes()
        d.close()
        return b

    cases.append(
        (
            SamplePairSpec(
                sample_id="CP05_concentric_stamp_edit",
                dataset_split="controlled_perturbation",
                source_document_id="synth_concentric_stamp",
                document_type="general",
                expected_verdict="FAIL",
                expected_diffs=(
                    GroundTruthDiff(
                        gt_id="CP05-D1",
                        category="stamp",
                        sub_type="stamp_inner_edit",
                        expected_change="Concentric stamp inner ring radius altered 14 -> 24",
                        old_page=1,
                        new_page=1,
                        severity="high",
                        acceptable_equivalents=("stamp", "graphic", "visual", "stamp_changed"),
                    ),
                ),
                description="AUD-P0-02: Concentric stamp inner ring radius altered",
            ),
            _stamp_pdf(14.0),
            _stamp_pdf(24.0),
            {"kind": "stamp_inner_edit", "page_number": 1, "expect_pixel_change": True},
        )
    )

    # --- CP06: AUD-P0-03 Semantic ROI image inner-pixel edit on reflowed page ---
    img1 = _make_png(120, 120, (240, 240, 240), (30, 30, 90, 90, (20, 60, 180)))
    img2 = _make_png(120, 120, (240, 240, 240), (30, 30, 90, 90, (200, 30, 30)))
    d1 = fitz.open()
    pg = d1.new_page(width=728, height=516)
    pg.insert_textbox(fitz.Rect(40, 40, 680, 180), r_p1, fontsize=11, fontname="helv")
    pg.insert_image(fitz.Rect(80, 220, 200, 340), stream=img1)
    pg2 = d1.new_page(width=728, height=516)
    pg2.insert_textbox(fitz.Rect(40, 40, 680, 220), r_p2, fontsize=11, fontname="helv")
    roi_old = d1.tobytes()
    d1.close()
    d2 = fitz.open()
    pg = d2.new_page(width=595, height=842)
    pg.insert_textbox(fitz.Rect(40, 40, 555, 360), r_p1 + "\n" + r_p2, fontsize=11, fontname="helv")
    pg.insert_image(fitz.Rect(80, 420, 200, 540), stream=img2)
    roi_new = d2.tobytes()
    d2.close()
    cases.append(
        (
            SamplePairSpec(
                sample_id="CP06_reflow_image_edit",
                dataset_split="controlled_perturbation",
                source_document_id="synth_reflow_2to1",
                document_type="general",
                expected_verdict="FAIL",
                expected_diffs=(
                    GroundTruthDiff(
                        gt_id="CP06-D1",
                        category="graphic",
                        sub_type="reflow_image_pixel_edit",
                        expected_change="Embedded image inner square color mutated blue -> red across 2:1 reflow",
                        old_page=1,
                        new_page=1,
                        severity="high",
                        acceptable_equivalents=("graphic", "visual", "semantic_roi_visual_diff", "image_changed"),
                    ),
                ),
                description="AUD-P0-03: Embedded image pixel edit inside 2:1 cross-orientation reflow",
            ),
            roi_old,
            roi_new,
            {"kind": "reflow_image_edit", "page_number": 1, "expect_pixel_change": False},
        )
    )

    # --- CP07: AUD-P1-05 Formula superscript dropped to inline baseline ---
    def _formula_tbl_pdf(as_sup: bool, exp_txt: str = "(n-1)") -> bytes:
        d = fitz.open()
        p = d.new_page(width=595, height=842)
        xs = [60.0, 260.0, 520.0]
        ys = [120.0, 150.0, 180.0, 220.0]
        for y in ys:
            p.draw_line((xs[0], y), (xs[-1], y), color=(0, 0, 0), width=0.8)
        for x in xs:
            p.draw_line((x, ys[0]), (x, ys[-1]), color=(0, 0, 0), width=0.8)
        p.insert_text((80, 140), "Policy Year", fontsize=10, fontname="helv")
        p.insert_text((300, 140), "Payout Ratio", fontsize=10, fontname="helv")
        p.insert_text((80, 170), "Year 1", fontsize=10, fontname="helv")
        p.insert_text((300, 170), "100%", fontsize=10, fontname="helv")
        p.insert_text((80, 204), "Year 2+", fontsize=10, fontname="helv")
        p.insert_text((300, 204), "(1+2.5%)", fontsize=10.5, fontname="helv")
        if as_sup:
            p.insert_text((346, 197), exp_txt, fontsize=6.5, fontname="helv")
        else:
            p.insert_text((346, 204), exp_txt, fontsize=10.5, fontname="helv")
        b = d.tobytes()
        d.close()
        return b

    cases.append(
        (
            SamplePairSpec(
                sample_id="CP07_formula_superscript_drop",
                dataset_split="controlled_perturbation",
                source_document_id="synth_formula_table",
                document_type="general",
                expected_verdict="FAIL",
                expected_diffs=(
                    GroundTruthDiff(
                        gt_id="CP07-D1",
                        category="formula",
                        sub_type="formula_structure_change",
                        old_content="^{(n-1)}",
                        new_content="(n-1)",
                        expected_change="Superscript (1+2.5%)^(n-1) degraded to inline (1+2.5%)(n-1)",
                        old_page=1,
                        new_page=1,
                        key_tokens=("n-1",),
                        severity="critical",
                        acceptable_equivalents=("formula_structure_change", "table_data"),
                    ),
                ),
                description="AUD-P1-05: Superscript (1+2.5%)^(n-1) degraded to inline (1+2.5%)(n-1)",
            ),
            _formula_tbl_pdf(True, "(n-1)"),
            _formula_tbl_pdf(False, "(n-1)"),
            {"kind": "formula_superscript_drop", "page_number": 1, "expect_pixel_change": True},
        )
    )

    # --- CP08: Formula exponent digit change (n-1) -> (n-2) ---
    cases.append(
        (
            SamplePairSpec(
                sample_id="CP08_formula_exponent_digit",
                dataset_split="controlled_perturbation",
                source_document_id="synth_formula_table",
                document_type="general",
                expected_verdict="FAIL",
                expected_diffs=(
                    GroundTruthDiff(
                        gt_id="CP08-D1",
                        category="formula",
                        sub_type="formula_exponent_digit",
                        old_content="n-1",
                        new_content="n-2",
                        expected_change="Superscript exponent (n-1) -> (n-2)",
                        old_page=1,
                        new_page=1,
                        key_tokens=("n-1", "n-2"),
                        severity="critical",
                        acceptable_equivalents=("table_data", "formula_structure_change"),
                    ),
                ),
                description="AUD-P1-05: Superscript exponent (n-1) -> (n-2)",
            ),
            _formula_tbl_pdf(True, "(n-1)"),
            _formula_tbl_pdf(True, "(n-2)"),
            {"kind": "formula_exponent_digit", "page_number": 1, "expected_present": "n-2", "expected_absent": "n-1"},
        )
    )

    # --- CP09: Table cell numeric change ---
    def _num_tbl_pdf(hdr_unit: str, val_y2: str) -> bytes:
        d = fitz.open()
        p = d.new_page(width=595, height=842)
        xs = [60.0, 200.0, 360.0, 520.0]
        ys = [120.0, 150.0, 180.0, 210.0, 240.0]
        for y in ys:
            p.draw_line((xs[0], y), (xs[-1], y), color=(0, 0, 0), width=0.8)
        for x in xs:
            p.draw_line((x, ys[0]), (x, ys[-1]), color=(0, 0, 0), width=0.8)
        rows = [
            ["Year", f"Premium ({hdr_unit})", f"Cash Value ({hdr_unit})"],
            ["1", "100,000", "19,271"],
            ["2", "200,000", val_y2],
            ["3", "300,000", "145,674"],
        ]
        for r_i, r in enumerate(rows):
            for c_i, val in enumerate(r):
                p.insert_text((xs[c_i] + 10, ys[r_i] + 20), val, fontsize=10, fontname="helv")
        b = d.tobytes()
        d.close()
        return b

    cases.append(
        (
            SamplePairSpec(
                sample_id="CP09_table_numeric_cell",
                dataset_split="controlled_perturbation",
                source_document_id="synth_cash_value_table",
                document_type="general",
                expected_verdict="FAIL",
                expected_diffs=(
                    GroundTruthDiff(
                        gt_id="CP09-D1",
                        category="table_data",
                        sub_type="cell_value_change",
                        old_content="63,964",
                        new_content="63,994",
                        expected_change="Year-2 cash value 63,964 -> 63,994",
                        old_page=1,
                        new_page=1,
                        key_tokens=("63,964", "63,994"),
                        severity="critical",
                    ),
                ),
                description="Cash value table year-2 cell 63,964 -> 63,994",
            ),
            _num_tbl_pdf("USD", "63,964"),
            _num_tbl_pdf("USD", "63,994"),
            {"kind": "table_cell_numeric", "page_number": 1, "expected_present": "63,994", "expected_absent": "63,964"},
        )
    )

    # --- CP10: Table header unit change USD -> KUSD ---
    cases.append(
        (
            SamplePairSpec(
                sample_id="CP10_table_header_unit",
                dataset_split="controlled_perturbation",
                source_document_id="synth_cash_value_table",
                document_type="general",
                expected_verdict="FAIL",
                expected_diffs=(
                    GroundTruthDiff(
                        gt_id="CP10-D1",
                        category="table_data",
                        sub_type="header_unit_change",
                        old_content="Premium (USD)",
                        new_content="Premium (KUSD)",
                        expected_change="Premium column header USD -> KUSD",
                        old_page=1,
                        new_page=1,
                        key_tokens=("Premium", "USD", "KUSD"),
                        severity="critical",
                    ),
                    GroundTruthDiff(
                        gt_id="CP10-D2",
                        category="table_data",
                        sub_type="header_unit_change",
                        old_content="Cash Value (USD)",
                        new_content="Cash Value (KUSD)",
                        expected_change="Cash Value column header USD -> KUSD",
                        old_page=1,
                        new_page=1,
                        key_tokens=("Cash", "USD", "KUSD"),
                        severity="critical",
                    ),
                ),
                description="Table header unit mutated USD -> KUSD",
            ),
            _num_tbl_pdf("USD", "63,964"),
            _num_tbl_pdf("KUSD", "63,964"),
            {"kind": "table_header_unit", "page_number": 1, "expected_present": "KUSD"},
        )
    )

    # --- CP11: AUD-P1-03 3:1 bounded merge with numeric edit ---
    p_a = (
        "Section 1 Policy Benefits: The insured is covered for life protection with annual premium 100000 USD paid for 5 years. "
        * 3
    )
    p_b = (
        "Section 2 Disability Clause: Total permanent disability payout equals maximum of paid premium times factor or cash value. "
        * 3
    )
    p_c = (
        "Section 3 Surrender Terms: Cooling off period is 10 calendar days with full premium refund minus 10 USD handling fee. "
        * 3
    )
    d_3 = fitz.open()
    for t in (p_a, p_b, p_c):
        pg = d_3.new_page(width=595, height=420)
        pg.insert_textbox(fitz.Rect(40, 40, 555, 380), t, fontsize=10, fontname="helv")
    b_3old = d_3.tobytes()
    d_3.close()
    d_1 = fitz.open()
    pg = d_1.new_page(width=595, height=842)
    pg.insert_textbox(
        fitz.Rect(40, 40, 555, 800),
        p_a + "\n" + p_b + "\n" + p_c.replace("10 calendar days", "15 calendar days"),
        fontsize=10,
        fontname="helv",
    )
    b_1new = d_1.tobytes()
    d_1.close()
    cases.append(
        (
            SamplePairSpec(
                sample_id="CP11_bounded_3to1_merge_edit",
                dataset_split="controlled_perturbation",
                source_document_id="synth_reflow_3to1",
                document_type="general",
                expected_verdict="FAIL",
                expected_diffs=(
                    GroundTruthDiff(
                        gt_id="CP11-D1",
                        category="numeric",
                        sub_type="reflow_3to1_numeric_edit",
                        old_content="10 calendar days",
                        new_content="15 calendar days",
                        expected_change="3:1 bounded merge with 10 -> 15 calendar days edit on old page 3",
                        old_page=3,
                        new_page=1,
                        key_tokens=("10", "15"),
                        severity="high",
                    ),
                ),
                expected_page_groups=(((1, 2, 3), (1,)),),
                description="AUD-P1-03: 3:1 bounded merge with 10 -> 15 calendar days edit",
            ),
            b_3old,
            b_1new,
            {"kind": "bounded_3to1_merge_edit", "page_number": 1, "expected_present": "15 calendar days", "expect_pixel_change": False},
        )
    )

    # --- CP12: AUD-P1-03 Duplicate redundant page must be flagged missing (not absorbed) ---
    d_dup_o = fitz.open()
    for t in (p_a, p_a, p_b):
        pg = d_dup_o.new_page(width=595, height=842)
        pg.insert_textbox(fitz.Rect(40, 40, 555, 780), t, fontsize=11, fontname="helv")
    b_dup_o = d_dup_o.tobytes()
    d_dup_o.close()
    d_dup_n = fitz.open()
    for t in (p_a, p_b):
        pg = d_dup_n.new_page(width=595, height=842)
        pg.insert_textbox(fitz.Rect(40, 40, 555, 780), t, fontsize=11, fontname="helv")
    b_dup_n = d_dup_n.tobytes()
    d_dup_n.close()
    cases.append(
        (
            SamplePairSpec(
                sample_id="CP12_duplicate_page_missing",
                dataset_split="controlled_perturbation",
                source_document_id="synth_duplicate_page",
                document_type="general",
                expected_verdict="FAIL",
                expected_diffs=(
                    GroundTruthDiff(
                        gt_id="CP12-D1",
                        category="page_structure",
                        sub_type="missing_duplicate_page",
                        expected_change="Duplicate page 2 missing in target; must NOT be absorbed into 2:1 merge",
                        severity="high",
                        acceptable_equivalents=("page_structure", "text", "numeric", "delete", "missing_page", "missing_in_new"),
                    ),
                ),
                description="AUD-P1-03: Duplicate extra page must be flagged missing, never absorbed",
            ),
            b_dup_o,
            b_dup_n,
            {"kind": "duplicate_page_missing", "page_number": 2, "expect_pixel_change": True},
        )
    )

    # --- CP13: AUD-P1-01 Reflow group hyperlink target mutation ---
    d_lnk_o = fitz.open()
    pg = d_lnk_o.new_page(width=728, height=516)
    pg.insert_textbox(fitz.Rect(40, 40, 680, 300), r_p1, fontsize=11, fontname="helv")
    pg.insert_link(
        {"kind": fitz.LINK_URI, "from": fitz.Rect(40, 320, 260, 340), "uri": "https://insurer.example.com/terms-v1"}
    )
    pg2 = d_lnk_o.new_page(width=728, height=516)
    pg2.insert_textbox(fitz.Rect(40, 40, 680, 300), r_p2, fontsize=11, fontname="helv")
    b_lnk_o = d_lnk_o.tobytes()
    d_lnk_o.close()
    d_lnk_n = fitz.open()
    pg = d_lnk_n.new_page(width=595, height=842)
    pg.insert_textbox(fitz.Rect(40, 40, 555, 500), r_p1 + "\n" + r_p2, fontsize=11, fontname="helv")
    pg.insert_link(
        {"kind": fitz.LINK_URI, "from": fitz.Rect(40, 520, 260, 540), "uri": "https://insurer.example.com/terms-v2"}
    )
    b_lnk_n = d_lnk_n.tobytes()
    d_lnk_n.close()
    cases.append(
        (
            SamplePairSpec(
                sample_id="CP13_reflow_hyperlink_mutation",
                dataset_split="controlled_perturbation",
                source_document_id="synth_reflow_2to1",
                document_type="general",
                expected_verdict="FAIL",
                expected_diffs=(
                    GroundTruthDiff(
                        gt_id="CP13-D1",
                        category="pdf_object",
                        sub_type="hyperlink_uri_changed",
                        old_content="terms-v1",
                        new_content="terms-v2",
                        expected_change="URI hyperlink altered inside 2:1 reflow group",
                        key_tokens=("terms-v1", "terms-v2"),
                        severity="medium",
                        acceptable_equivalents=("pdf_object", "link_changed", "text"),
                    ),
                ),
                description="AUD-P1-01: URI hyperlink altered inside 2:1 reflow group",
            ),
            b_lnk_o,
            b_lnk_n,
            {"kind": "hyperlink_mutation", "page_number": 1, "expect_pixel_change": False},
        )
    )

    # --- CP14: AUD-P1-02 Tall multi-line warning shading removed ---
    def _shaded_box_pdf(with_shading: bool) -> bytes:
        d = fitz.open()
        p = d.new_page(width=595, height=842)
        if with_shading:
            p.draw_rect(fitz.Rect(45, 95, 545, 225), color=None, fill=(0.90, 0.90, 0.90))
        p.insert_textbox(
            fitz.Rect(55, 105, 535, 215),
            "IMPORTANT EXCLUSION NOTICE:\n1. Intentional self-injury within two years is excluded.\n"
            "2. Driving under influence of alcohol or narcotics is excluded.\n"
            "3. War, military conflict, or nuclear radiation is excluded.",
            fontsize=11,
            fontname="helv",
        )
        b = d.tobytes()
        d.close()
        return b

    cases.append(
        (
            SamplePairSpec(
                sample_id="CP14_tall_warning_shading_removed",
                dataset_split="controlled_perturbation",
                source_document_id="synth_warning_shading",
                document_type="general",
                expected_verdict="FAIL",
                expected_diffs=(
                    GroundTruthDiff(
                        gt_id="CP14-D1",
                        category="shading",
                        sub_type="text_shading_removed",
                        expected_change="Tall 130pt multi-line exclusion shading removed cleanly (no black box)",
                        old_page=1,
                        new_page=1,
                        severity="medium",
                        acceptable_equivalents=("text_shading_removed", "graphic", "layout"),
                    ),
                ),
                description="AUD-P1-02: Tall 130pt multi-line exclusion shading removed",
            ),
            _shaded_box_pdf(True),
            _shaded_box_pdf(False),
            {"kind": "text_shading_removed", "page_number": 1, "expect_pixel_change": True, "expect_shading_removed_not_black": True},
        )
    )

    # --- CP15: AUD-P1-02 Short high-risk keyword shading removed ---
    def _short_shade_pdf(with_shading: bool) -> bytes:
        d = fitz.open()
        p = d.new_page(width=595, height=842)
        if with_shading:
            p.draw_rect(fitz.Rect(48, 96, 130, 114), color=None, fill=(0.88, 0.88, 0.88))
        p.insert_text((52, 110), "Excluded", fontsize=11, fontname="helv")
        p.insert_text((140, 110), "Pre-existing conditions are not covered by this rider.", fontsize=11, fontname="helv")
        b = d.tobytes()
        d.close()
        return b

    cases.append(
        (
            SamplePairSpec(
                sample_id="CP15_short_keyword_shading_removed",
                dataset_split="controlled_perturbation",
                source_document_id="synth_short_keyword_shading",
                document_type="general",
                expected_verdict="FAIL",
                expected_diffs=(
                    GroundTruthDiff(
                        gt_id="CP15-D1",
                        category="shading",
                        sub_type="text_shading_removed",
                        expected_change="Short high-risk keyword highlight shading removed",
                        old_page=1,
                        new_page=1,
                        severity="medium",
                        acceptable_equivalents=("text_shading_removed", "graphic", "layout"),
                    ),
                ),
                description="AUD-P1-02: Short keyword highlight shading removed",
            ),
            _short_shade_pdf(True),
            _short_shade_pdf(False),
            {"kind": "text_shading_removed", "page_number": 1, "expect_pixel_change": True, "expect_shading_removed_not_black": True},
        )
    )

    # --- CP16: Clause deletion ---
    cl_old = _make_simple_pdf(
        [
            (50, 100, "Article 1: Death Benefit equals 100% of sum assured.", 11),
            (50, 130, "Article 2: Waiver of Premium applies upon total disability.", 11),
            (50, 160, "Article 3: Policy loan interest rate is published semi-annually.", 11),
        ]
    )
    cl_new = _make_simple_pdf(
        [
            (50, 100, "Article 1: Death Benefit equals 100% of sum assured.", 11),
            (50, 160, "Article 3: Policy loan interest rate is published semi-annually.", 11),
        ]
    )
    cases.append(
        (
            SamplePairSpec(
                sample_id="CP16_clause_deletion",
                dataset_split="controlled_perturbation",
                source_document_id="synth_clause_list",
                document_type="general",
                expected_verdict="FAIL",
                expected_diffs=(
                    GroundTruthDiff(
                        gt_id="CP16-D1",
                        category="text",
                        sub_type="clause_deleted",
                        old_content="Article 2",
                        new_content="",
                        expected_change="Entire Article 2 deleted",
                        old_page=1,
                        new_page=1,
                        key_tokens=("Article 2",),
                        severity="high",
                    ),
                ),
                description="Entire Article 2 deleted",
            ),
            cl_old,
            cl_new,
            {"kind": "clause_deletion", "page_number": 1, "expected_absent": "Article 2"},
        )
    )

    # --- CP17: Vector checkbox state flip in reflow group ---
    def _checkbox_reflow_pdf(checked: bool, single_page: bool) -> bytes:
        d = fitz.open()
        if not single_page:
            p1 = d.new_page(width=728, height=516)
            p1.insert_textbox(fitz.Rect(40, 40, 680, 260), r_p1, fontsize=11, fontname="helv")
            p2 = d.new_page(width=728, height=516)
            p2.insert_textbox(fitz.Rect(40, 40, 680, 200), r_p2, fontsize=11, fontname="helv")
            target_p, y_cb = p2, 260.0
        else:
            p1 = d.new_page(width=595, height=842)
            p1.insert_textbox(fitz.Rect(40, 40, 555, 420), r_p1 + "\n" + r_p2, fontsize=11, fontname="helv")
            target_p, y_cb = p1, 460.0
        target_p.draw_rect(fitz.Rect(50, y_cb, 62, y_cb + 12), color=(0, 0, 0), width=1.0)
        if checked:
            target_p.draw_line((52, y_cb + 6), (55, y_cb + 10), color=(0, 0, 0), width=1.2)
            target_p.draw_line((55, y_cb + 10), (60, y_cb + 2), color=(0, 0, 0), width=1.2)
        target_p.insert_text((70, y_cb + 10), "Annual Auto-Renewal Option", fontsize=11, fontname="helv")
        b = d.tobytes()
        d.close()
        return b

    cases.append(
        (
            SamplePairSpec(
                sample_id="CP17_reflow_checkbox_flip",
                dataset_split="controlled_perturbation",
                source_document_id="synth_reflow_2to1",
                document_type="general",
                expected_verdict="FAIL",
                expected_diffs=(
                    GroundTruthDiff(
                        gt_id="CP17-D1",
                        category="graphic",
                        sub_type="checkbox_state_changed",
                        expected_change="Vector checkbox flipped checked -> unchecked inside 2:1 reflow",
                        severity="high",
                        acceptable_equivalents=("checkbox_state_changed", "graphic", "visual"),
                    ),
                ),
                description="AUD-P0-02: Vector checkbox flipped checked -> unchecked inside 2:1 reflow",
            ),
            _checkbox_reflow_pdf(checked=True, single_page=False),
            _checkbox_reflow_pdf(checked=False, single_page=True),
            {"kind": "checkbox_state_changed", "page_number": 1, "expect_pixel_change": False},
        )
    )

    # --- CP18: Borderless column-aligned numeric table cell mutation ---
    def _borderless_tbl_pdf(val_y3: str) -> bytes:
        d = fitz.open()
        p = d.new_page(width=595, height=842)
        rows = [
            ["Year", "Premium", "Surrender Value"],
            ["1", "100,000", "20,000"],
            ["2", "200,000", "65,000"],
            ["3", "300,000", val_y3],
            ["4", "400,000", "290,000"],
        ]
        xs = [60.0, 200.0, 360.0]
        for r_i, r in enumerate(rows):
            y = 140.0 + r_i * 22.0
            for c_i, val in enumerate(r):
                p.insert_text((xs[c_i], y), val, fontsize=10, fontname="helv")
        b = d.tobytes()
        d.close()
        return b

    cases.append(
        (
            SamplePairSpec(
                sample_id="CP18_borderless_table_cell",
                dataset_split="controlled_perturbation",
                source_document_id="synth_borderless_table",
                document_type="general",
                expected_verdict="FAIL",
                expected_diffs=(
                    GroundTruthDiff(
                        gt_id="CP18-D1",
                        category="table_data",
                        sub_type="borderless_cell_change",
                        old_content="145,000",
                        new_content="155,000",
                        expected_change="Borderless table year-3 surrender value 145,000 -> 155,000",
                        old_page=1,
                        new_page=1,
                        key_tokens=("145,000", "155,000"),
                        severity="critical",
                        acceptable_equivalents=("table_data", "text", "numeric"),
                    ),
                ),
                description="AUD-P2-02: Borderless column-aligned numeric table cell 145,000 -> 155,000",
            ),
            _borderless_tbl_pdf("145,000"),
            _borderless_tbl_pdf("155,000"),
            {"kind": "borderless_table_cell", "page_number": 1, "expected_present": "155,000", "expected_absent": "145,000"},
        )
    )

    return cases


def run_phase5_evaluation_suites() -> dict[str, Any]:
    """Execute both separated splits and return structured metrics for tests & reporting."""
    cp_results = []
    cp_per_case: list[dict[str, Any]] = []
    for spec, old_b, new_b, auth_kw in build_controlled_perturbation_cases():
        if not spec.is_true_negative:
            auth_ok, auth_issues = verify_perturbation_authenticity(old_b, new_b, **auth_kw)
            assert auth_ok, f"Perturbation {spec.sample_id} failed authenticity gate: {auth_issues}"
        res = compare_pdf_bytes(
            old_b,
            new_b,
            task_id=f"P5-{spec.sample_id}",
            old_name=f"{spec.sample_id}_old.pdf",
            new_name=f"{spec.sample_id}_new.pdf",
            document_type=spec.document_type,
        )
        overclaims = check_coverage_overclaims(res)
        assert overclaims == [], f"Coverage overclaim on {spec.sample_id}: {overclaims}"
        ev = evaluate_sample(spec, res)
        cp_results.append(ev)
        cp_per_case.append(
            {
                "sample_id": ev.sample_id,
                "verdict_expected": ev.verdict_expected,
                "verdict_actual": ev.verdict_actual,
                "verdict_match": ev.verdict_match,
                "gt_count": ev.gt_count,
                "pred_substantive": ev.pred_substantive_count,
                "tp": ev.matched_tp,
                "fp": ev.false_positives,
                "fn": ev.false_negatives,
                "missed_gt_ids": ev.missed_gt_ids,
                "overclaims": ev.overclaims,
            }
        )

    cp_agg = aggregate_evaluation(cp_results)

    real_agg: dict[str, Any] | None = None
    real_per_case: list[dict[str, Any]] = []
    p1 = Path("public/assets/aistudio/111108-______45473536.pdf")
    p2 = Path("public/assets/aistudio/111108-________________25715fba.pdf")
    if p1.exists() and p2.exists():
        real_res = compare_pdf_bytes(
            p1.read_bytes(),
            p2.read_bytes(),
            task_id="P5-REAL-B0-FWD",
            old_name=p1.name,
            new_name=p2.name,
            document_type="product_manual",
        )
        real_overclaims = check_coverage_overclaims(real_res)
        assert real_overclaims == [], f"Coverage overclaim on real B0_fwd: {real_overclaims}"
        real_spec = SamplePairSpec(
            sample_id="REAL_B0_fwd_N1",
            dataset_split="real_annotated",
            source_document_id="real_pm_111108_chuanjiabao",
            document_type="product_manual",
            expected_verdict="REVIEW_REQUIRED",
            is_true_negative=True,
            expected_diffs=(),
            expected_page_groups=(
                ((1, 2), (1,)),
                ((3,), (2,)),
                ((4, 5), (3,)),
                ((6, 7), (4,)),
            ),
            description="Single unique real product manual pair (7p landscape vs 4p portrait, content-identical)",
        )
        real_ev = evaluate_sample(real_spec, real_res)
        real_agg = aggregate_evaluation([real_ev])
        real_per_case.append(
            {
                "sample_id": real_ev.sample_id,
                "verdict_expected": real_ev.verdict_expected,
                "verdict_actual": real_ev.verdict_actual,
                "verdict_match": real_ev.verdict_match,
                "pred_substantive": real_ev.pred_substantive_count,
                "page_group_matched": f"{real_ev.page_group_matched}/{real_ev.page_group_total}",
                "overclaims": real_ev.overclaims,
            }
        )

    return {
        "controlled_perturbation": {"aggregate": cp_agg, "cases": cp_per_case},
        "real_annotated": {"aggregate": real_agg, "cases": real_per_case},
        "frozen_blind_test": {
            "status": "BLOCKED",
            "reason": "backend/tests/ground_truth/pdfs/ not present in workspace",
        },
    }


def test_phase5_controlled_perturbation_and_real_annotated_evaluation() -> None:
    """Run full Phase 5 dual-layer (raw + event) evaluation across separated splits with authenticity & overclaim checks."""
    out = run_phase5_evaluation_suites()

    cp_agg = out["controlled_perturbation"]["aggregate"]
    assert cp_agg["coverageOverclaim"]["totalOverclaims"] == 0, f"Overclaims: {cp_agg}"
    assert cp_agg["falseConsistent"]["numerator"] == 0, f"False consistent: {cp_agg}"
    assert cp_agg["fpr"]["status"] == "computed"
    assert cp_agg["fpr"]["rate"] == 0.0, f"Unexpected true-negative FP: {cp_agg}"
    # Raw diff-level gates (unchanged, honest evidence retention)
    assert cp_agg["diffMetrics"]["recall"] >= 0.95, f"Raw diff recall below gate: {out['controlled_perturbation']}"
    assert cp_agg["docVerdictAccuracy"]["rate"] >= 0.95, f"Verdict accuracy below gate: {out['controlled_perturbation']}"
    # Track A4 Event-level gates (independent DifferenceEvent IR)
    assert cp_agg["eventMetrics"]["status"] == "computed"
    assert cp_agg["eventMetrics"]["recall"] == 1.0, f"Event recall dropped: {cp_agg}"
    assert cp_agg["eventMetrics"]["precision"] >= 0.90, f"Event precision below 90%: {cp_agg}"
    assert cp_agg["eventMetrics"]["f1"] >= 0.92, f"Event F1 below 92%: {cp_agg}"
    assert cp_agg["eventFragmentationRate"]["rate"] < 0.10, f"Event fragmentation >= 10%: {cp_agg}"
    assert cp_agg["overMergeRate"]["numerator"] == 0, f"Non-zero over-merge: {cp_agg}"
    assert cp_agg["evidenceRetentionRate"]["rate"] == 1.0, f"Raw evidence dropped: {cp_agg}"
    assert cp_agg["highRiskIndependentRetentionRate"]["rate"] == 1.0, f"High-risk independent loss: {cp_agg}"
    assert cp_agg["eventSeverityDowngrades"] == 0, f"Severity downgrade in fusion: {cp_agg}"

    real_agg = out["real_annotated"]["aggregate"]
    if real_agg is not None:
        assert real_agg["uniqueSourceDocumentCount"] == 1
        assert real_agg["generalizationValid"] is False  # Honest N=1 flag
        assert real_agg["coverageOverclaim"]["totalOverclaims"] == 0
        assert real_agg["docVerdictAccuracy"]["rate"] == 1.0
        assert real_agg["fpr"]["rate"] == 0.0, f"Real B0_fwd produced substantive FP: {out['real_annotated']}"
        # Track C: 0-GT / 0-pred must be N/A (None), never inflated to 1.0
        assert real_agg["diffMetrics"]["status"] == "N/A_zero_gt_and_zero_pred"
        assert real_agg["diffMetrics"]["precision"] is None
        assert real_agg["diffMetrics"]["recall"] is None
        assert real_agg["diffMetrics"]["f1"] is None
        assert real_agg["eventMetrics"]["status"] == "N/A_zero_gt_and_zero_pred"
        assert real_agg["evidenceRetentionRate"]["rate"] == 1.0

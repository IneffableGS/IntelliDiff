"""Engine v3.1 Convergence Track A3 & A4: Independent Adversarial Anti-Over-Merge & Event Fusion Suite.

Strictly independent from the original 20 `controlled_perturbation` cases. Tests all 9 Track A3
anti-over-merge & multi-channel fusion scenarios using both end-to-end real PDFs and direct
`EvidenceLedger` conflict injection:
  1. Multi-amount + date + waiting-period edits packed tightly in the same paragraph/region (3 independent events).
  2. Two adjacent spatially close distinct semantic changes (stamp edit + nearby numeric edit -> 2 independent events).
  3. Two distinct embedded images edited on the same page (2 independent image events, zero cross-image merge).
  4. Two distinct table cells edited in adjacent rows (2 independent table events, zero over-merge).
  5. Unrelated cross-domain hyperlink delete + add inside reflow (2 independent events, NOT paired).
  6. Ambiguous 2-to-2 hyperlink pairing tie (refuses forced merge, records `unresolvedConflicts` & `needsReview=True`).
  7. Contradictory `CONFLICTS_WITH` evidence in `EvidenceLedger` (refuses merge, preserves conflict & `needsReview=True`).
  8. Visual blob overlapping 2 distinct primary diffs (refuses to glue the 2 primaries together!).
  9. Severity monotonicity (`medium` + `high` -> `high`), 100% evidence retention, and zero impact on coverage/Fail-Closed.
"""

from __future__ import annotations

import io
from typing import Any

import numpy as np
import pymupdf
from PIL import Image

from app.services.pdf_compare.difference_events import build_difference_events
from app.services.pdf_compare.engine import compare_pdf_bytes
from app.services.pdf_compare.evidence import EvidenceLedger, EvidenceRelation
from tests.diff_eval_v31.evaluator import (
    aggregate_evaluation,
    check_coverage_overclaims,
    evaluate_sample,
)
from tests.diff_eval_v31.schema import GroundTruthDiff, SamplePairSpec


def _make_png(w: int, h: int, bg: tuple[int, int, int], box: tuple[int, int, int, int, tuple[int, int, int]]) -> bytes:
    arr = np.full((h, w, 3), bg, dtype=np.uint8)
    x0, y0, x1, y1, col = box
    arr[y0:y1, x0:x1] = col
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


def build_independent_adversarial_cases() -> list[tuple[SamplePairSpec, bytes, bytes]]:
    """Build 7 independent end-to-end adversarial PDF pairs testing anti-over-merge & generalization."""
    cases: list[tuple[SamplePairSpec, bytes, bytes]] = []

    # --- ADV01: 3 tightly packed independent high-risk changes (amount, date, waiting period) ---
    def _tight_three_pdf(amt: str, dt: str, wait: str) -> bytes:
        d = pymupdf.open()
        p = d.new_page(width=595, height=842)
        p.insert_text((50, 100), f"1. Sum Assured: {amt} USD payable upon maturity.", fontsize=10.5, fontname="helv")
        p.insert_text((50, 118), f"2. Effective Date: {dt} from policy issuance.", fontsize=10.5, fontname="helv")
        p.insert_text((50, 136), f"3. Waiting Period: {wait} days for illness coverage.", fontsize=10.5, fontname="helv")
        b = d.tobytes()
        d.close()
        return b

    cases.append(
        (
            SamplePairSpec(
                sample_id="ADV01_tight_three_independent_high_risk",
                dataset_split="controlled_perturbation",
                source_document_id="adv_tight_three_clauses",
                document_type="general",
                expected_verdict="FAIL",
                expected_diffs=(
                    GroundTruthDiff(
                        gt_id="ADV01-D1",
                        category="numeric",
                        sub_type="amount_change",
                        old_content="100,000",
                        new_content="250,000",
                        old_page=1,
                        new_page=1,
                        key_tokens=("100,000", "250,000"),
                        severity="critical",
                    ),
                    GroundTruthDiff(
                        gt_id="ADV01-D2",
                        category="numeric",
                        sub_type="date_change",
                        old_content="2026-01-01",
                        new_content="2027-06-15",
                        old_page=1,
                        new_page=1,
                        key_tokens=("2026-01-01", "2027-06-15"),
                        severity="critical",
                    ),
                    GroundTruthDiff(
                        gt_id="ADV01-D3",
                        category="numeric",
                        sub_type="waiting_period_change",
                        old_content="90",
                        new_content="180",
                        old_page=1,
                        new_page=1,
                        key_tokens=("90", "180"),
                        severity="high",
                    ),
                ),
                description="Three tightly packed independent high-risk changes (18pt vertical spacing) must NEVER merge",
            ),
            _tight_three_pdf("100,000", "2026-01-01", "90"),
            _tight_three_pdf("250,000", "2027-06-15", "180"),
        )
    )

    # --- ADV02: Spatially close distinct semantic changes (red stamp edit + adjacent premium edit) ---
    def _stamp_plus_numeric_pdf(inner_r: float, prem: str) -> bytes:
        d = pymupdf.open()
        p = d.new_page(width=595, height=842)
        p.insert_text((50, 140), f"Authorized Annual Premium: {prem} USD.", fontsize=11, fontname="helv")
        p.draw_circle((340, 140), 30, color=(0.85, 0.1, 0.1), width=2.0)
        p.draw_circle((340, 140), inner_r, color=(0.85, 0.1, 0.1), width=1.2)
        b = d.tobytes()
        d.close()
        return b

    cases.append(
        (
            SamplePairSpec(
                sample_id="ADV02_close_stamp_and_numeric",
                dataset_split="controlled_perturbation",
                source_document_id="adv_stamp_plus_numeric",
                document_type="general",
                expected_verdict="FAIL",
                expected_diffs=(
                    GroundTruthDiff(
                        gt_id="ADV02-D1",
                        category="numeric",
                        sub_type="amount_change",
                        old_content="50,000",
                        new_content="75,000",
                        old_page=1,
                        new_page=1,
                        key_tokens=("50,000", "75,000"),
                        severity="critical",
                    ),
                    GroundTruthDiff(
                        gt_id="ADV02-D2",
                        category="stamp",
                        sub_type="stamp_inner_edit",
                        old_page=1,
                        new_page=1,
                        severity="high",
                        acceptable_equivalents=("stamp", "stamp_change", "stamp_changed", "graphic"),
                    ),
                ),
                description="Spatially adjacent stamp edit and numeric edit must stay 2 independent events",
            ),
            _stamp_plus_numeric_pdf(12.0, "50,000"),
            _stamp_plus_numeric_pdf(22.0, "75,000"),
        )
    )

    # --- ADV03: Two distinct embedded images edited on the same page ---
    img_a1 = _make_png(100, 100, (240, 240, 240), (20, 20, 80, 80, (20, 80, 200)))
    img_a2 = _make_png(100, 100, (240, 240, 240), (20, 20, 80, 80, (200, 40, 40)))
    img_b1 = _make_png(100, 100, (235, 245, 235), (25, 25, 75, 75, (30, 150, 60)))
    img_b2 = _make_png(100, 100, (235, 245, 235), (25, 25, 75, 75, (180, 120, 20)))

    def _two_imgs_pdf(im1: bytes, im2: bytes) -> bytes:
        d = pymupdf.open()
        p = d.new_page(width=595, height=842)
        p.insert_text((50, 60), "Product Illustration Exhibits A and B", fontsize=12, fontname="helv")
        p.insert_image(pymupdf.Rect(60, 100, 160, 200), stream=im1)
        p.insert_image(pymupdf.Rect(260, 100, 360, 200), stream=im2)
        b = d.tobytes()
        d.close()
        return b

    cases.append(
        (
            SamplePairSpec(
                sample_id="ADV03_two_distinct_images_edited",
                dataset_split="controlled_perturbation",
                source_document_id="adv_two_images",
                document_type="general",
                expected_verdict="FAIL",
                expected_diffs=(
                    GroundTruthDiff(
                        gt_id="ADV03-D1",
                        category="graphic",
                        sub_type="image_changed",
                        old_page=1,
                        new_page=1,
                        old_bbox=(60.0, 100.0, 160.0, 200.0),
                        new_bbox=(60.0, 100.0, 160.0, 200.0),
                        severity="high",
                        acceptable_equivalents=("image_change", "image_changed", "graphic", "visual"),
                    ),
                    GroundTruthDiff(
                        gt_id="ADV03-D2",
                        category="graphic",
                        sub_type="image_changed",
                        old_page=1,
                        new_page=1,
                        old_bbox=(260.0, 100.0, 360.0, 200.0),
                        new_bbox=(260.0, 100.0, 360.0, 200.0),
                        severity="high",
                        acceptable_equivalents=("image_change", "image_changed", "graphic", "visual"),
                    ),
                ),
                description="Two distinct edited images on the same page must remain 2 separate events",
            ),
            _two_imgs_pdf(img_a1, img_b1),
            _two_imgs_pdf(img_a2, img_b2),
        )
    )

    # --- ADV04: Two adjacent table cells edited in consecutive rows ---
    def _two_cell_tbl(v1: str, v2: str) -> bytes:
        d = pymupdf.open()
        p = d.new_page(width=595, height=842)
        xs = [60.0, 200.0, 360.0, 520.0]
        ys = [120.0, 150.0, 180.0, 210.0, 240.0]
        for y in ys:
            p.draw_line((xs[0], y), (xs[-1], y), color=(0, 0, 0), width=0.8)
        for x in xs:
            p.draw_line((x, ys[0]), (x, ys[-1]), color=(0, 0, 0), width=0.8)
        rows = [
            ["Year", "Premium", "Cash Value"],
            ["1", "100,000", v1],
            ["2", "200,000", v2],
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
                sample_id="ADV04_two_adjacent_table_cells",
                dataset_split="controlled_perturbation",
                source_document_id="adv_two_table_cells",
                document_type="general",
                expected_verdict="FAIL",
                expected_diffs=(
                    GroundTruthDiff(
                        gt_id="ADV04-D1",
                        category="table_data",
                        sub_type="cell_change",
                        old_content="19,271",
                        new_content="19,500",
                        old_page=1,
                        new_page=1,
                        key_tokens=("19,271", "19,500"),
                        severity="critical",
                    ),
                    GroundTruthDiff(
                        gt_id="ADV04-D2",
                        category="table_data",
                        sub_type="cell_change",
                        old_content="63,964",
                        new_content="64,200",
                        old_page=1,
                        new_page=1,
                        key_tokens=("63,964", "64,200"),
                        severity="critical",
                    ),
                ),
                description="Two edited cells in adjacent table rows must remain 2 independent events",
            ),
            _two_cell_tbl("19,271", "63,964"),
            _two_cell_tbl("19,500", "64,200"),
        )
    )

    # --- ADV05: Unrelated cross-domain hyperlink delete + add inside 2:1 reflow ---
    seg1 = "Article A Coverage Scope: Policy pays 100000 USD on accidental death during active policy term. " * 2
    seg2 = "Article B Disclosure: Official policy disclosures and claim procedures are available online. " * 2
    d_o = pymupdf.open()
    p1 = d_o.new_page(width=728, height=516)
    p1.insert_textbox(pymupdf.Rect(40, 40, 680, 260), seg1, fontsize=11, fontname="helv")
    p1.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(40, 290, 260, 310), "uri": "https://insurer-alpha.example.com/claims"})
    p2 = d_o.new_page(width=728, height=516)
    p2.insert_textbox(pymupdf.Rect(40, 40, 680, 260), seg2, fontsize=11, fontname="helv")
    adv5_old = d_o.tobytes()
    d_o.close()
    d_n = pymupdf.open()
    pn = d_n.new_page(width=595, height=842)
    pn.insert_textbox(pymupdf.Rect(40, 40, 555, 420), seg1 + "\n" + seg2, fontsize=11, fontname="helv")
    pn.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(40, 460, 260, 480), "uri": "https://external-vendor.example.org/promo"})
    adv5_new = d_n.tobytes()
    d_n.close()

    cases.append(
        (
            SamplePairSpec(
                sample_id="ADV05_unrelated_domain_links_no_merge",
                dataset_split="controlled_perturbation",
                source_document_id="adv_unrelated_links",
                document_type="general",
                expected_verdict="FAIL",
                expected_diffs=(
                    GroundTruthDiff(
                        gt_id="ADV05-D1",
                        category="pdf_object",
                        sub_type="hyperlink_deleted",
                        old_content="insurer-alpha.example.com/claims",
                        key_tokens=("insurer-alpha.example.com",),
                        severity="high",
                        acceptable_equivalents=("pdf_object", "hyperlink", "hyperlink_change", "pdf_object_change"),
                    ),
                    GroundTruthDiff(
                        gt_id="ADV05-D2",
                        category="pdf_object",
                        sub_type="hyperlink_added",
                        new_content="external-vendor.example.org/promo",
                        key_tokens=("external-vendor.example.org",),
                        severity="high",
                        acceptable_equivalents=("pdf_object", "hyperlink", "hyperlink_change", "pdf_object_change"),
                    ),
                ),
                description="Reflow delete+add links on DIFFERENT domains must NOT be merged into 1 mutation event",
            ),
            adv5_old,
            adv5_new,
        )
    )

    # --- ADV06: White-box occlusion + separate text clause edit on the SAME page ---
    d_o6 = pymupdf.open()
    p = d_o6.new_page(width=595, height=842)
    p.insert_text((60, 120), "Exclusion 1: Self-harm within 2 years is not covered.", fontsize=11, fontname="helv")
    p.insert_text((60, 220), "Surrender Fee: Maximum handling fee is 10 USD.", fontsize=11, fontname="helv")
    adv6_old = d_o6.tobytes()
    d_o6.close()
    d_n6 = pymupdf.open()
    p = d_n6.new_page(width=595, height=842)
    p.insert_text((60, 120), "Exclusion 1: Self-harm within 2 years is not covered.", fontsize=11, fontname="helv")
    p.draw_rect(pymupdf.Rect(55, 108, 380, 128), color=None, fill=(1, 1, 1))
    p.insert_text((60, 220), "Surrender Fee: Maximum handling fee is 25 USD.", fontsize=11, fontname="helv")
    adv6_new = d_n6.tobytes()
    d_n6.close()

    cases.append(
        (
            SamplePairSpec(
                sample_id="ADV06_occlusion_plus_separate_numeric",
                dataset_split="controlled_perturbation",
                source_document_id="adv_occlusion_and_numeric",
                document_type="general",
                expected_verdict="FAIL",
                expected_diffs=(
                    GroundTruthDiff(
                        gt_id="ADV06-D1",
                        category="graphic",
                        sub_type="vector_occlusion",
                        old_page=1,
                        new_page=1,
                        severity="critical",
                        acceptable_equivalents=("vector_occlusion", "graphic", "visual"),
                    ),
                    GroundTruthDiff(
                        gt_id="ADV06-D2",
                        category="numeric",
                        sub_type="fee_change",
                        old_content="10",
                        new_content="25",
                        old_page=1,
                        new_page=1,
                        key_tokens=("10", "25"),
                        severity="high",
                    ),
                ),
                description="Occlusion (fused with its visual residual) + separate numeric edit must yield exactly 2 events",
            ),
            adv6_old,
            adv6_new,
        )
    )

    # --- ADV07: Clean identical multi-element true negative (table + stamp + text + hyperlink) ---
    d_tn = pymupdf.open()
    p = d_tn.new_page(width=595, height=842)
    p.insert_text((50, 70), "Multi-Element Product Contract Control Document", fontsize=13, fontname="helv")
    p.insert_text((50, 100), "Annual Premium: 100,000 USD. Effective Date: 2026-01-01.", fontsize=11, fontname="helv")
    p.draw_circle((460, 150), 30, color=(0.85, 0.1, 0.1), width=2.0)
    p.draw_circle((460, 150), 15, color=(0.85, 0.1, 0.1), width=1.2)
    p.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(50, 130, 250, 150), "uri": "https://insurer.example.com/control"})
    adv7_b = d_tn.tobytes()
    d_tn.close()
    cases.append(
        (
            SamplePairSpec(
                sample_id="ADV07_tn_multi_element_control",
                dataset_split="controlled_perturbation",
                source_document_id="adv_multi_element_control",
                document_type="general",
                expected_verdict="PASS",
                is_true_negative=True,
                expected_diffs=(),
                description="Multi-element true-negative control (zero diffs, zero events)",
            ),
            adv7_b,
            adv7_b,
        )
    )

    return cases


def test_track_a3_adversarial_end_to_end_anti_over_merge() -> None:
    """Run all 7 independent adversarial PDF pairs and assert zero over-merge & 100% high-risk retention."""
    results = []
    for spec, old_b, new_b in build_independent_adversarial_cases():
        res = compare_pdf_bytes(
            old_b,
            new_b,
            task_id=f"ADV-{spec.sample_id}",
            old_name="old.pdf",
            new_name="new.pdf",
            document_type=spec.document_type,
        )
        assert check_coverage_overclaims(res) == [], f"Overclaim on {spec.sample_id}"
        ev = evaluate_sample(spec, res)
        results.append(ev)
        assert ev.over_merged_gt_count == 0, f"Over-merge detected on {spec.sample_id}: {ev}"
        assert ev.event_severity_downgrades == 0, f"Severity downgrade on {spec.sample_id}"
        assert ev.raw_evidence_retained == ev.raw_evidence_total, f"Evidence dropped on {spec.sample_id}"

    agg = aggregate_evaluation(results)
    assert agg["overMergeRate"]["numerator"] == 0, f"Non-zero over-merge: {agg}"
    assert agg["highRiskIndependentRetentionRate"]["rate"] == 1.0, f"High-risk independent loss: {agg}"
    assert agg["evidenceRetentionRate"]["rate"] == 1.0, f"Evidence loss: {agg}"
    assert agg["eventMetrics"]["precision"] >= 0.90, f"Adversarial event precision below 90%: {agg}"
    assert agg["eventMetrics"]["recall"] == 1.0, f"Adversarial event recall below 100%: {agg}"
    assert agg["eventMetrics"]["f1"] >= 0.92, f"Adversarial event F1 below 92%: {agg}"
    assert agg["eventFragmentationRate"]["rate"] < 0.10, f"Adversarial event frag >= 10%: {agg}"
    assert agg["fpr"]["rate"] == 0.0, f"Adversarial TN FPR != 0: {agg}"


def test_track_a3_contradictory_evidence_and_ambiguous_visual_guard() -> None:
    """Verify unit-level anti-over-merge invariants:
    1. Contradictory `CONFLICTS_WITH` ledger edges refuse fusion & set `needsReview=True`.
    2. A large visual residual overlapping 2 distinct primary diffs NEVER glues those 2 primaries together.
    3. Ambiguous 2-to-2 hyperlink tie refuses forced merge & records `unresolvedConflicts`.
    4. Fused event severity is strictly >= max(constituent risks).
    """
    # Case 1: Shared visual blob overlapping 2 distinct numeric diffs -> MUST stay 3 separate events (never glue D1+D2)
    ledger1 = EvidenceLedger()
    diffs_shared_vis: list[dict[str, Any]] = [
        {
            "id": "DIFF-0001",
            "diffType": "numeric",
            "risk": "high",
            "noiseTier": "critical",
            "needsReview": True,
            "oldPage": 1,
            "newPage": 1,
            "oldBBoxPdf": {"x0": 50.0, "y0": 100.0, "x1": 220.0, "y1": 115.0},
            "newBBoxPdf": {"x0": 50.0, "y0": 100.0, "x1": 220.0, "y1": 115.0},
            "oldText": "100,000",
            "newText": "120,000",
            "evidence": {"kind": "replace"},
        },
        {
            "id": "DIFF-0002",
            "diffType": "numeric",
            "risk": "high",
            "noiseTier": "critical",
            "needsReview": True,
            "oldPage": 1,
            "newPage": 1,
            "oldBBoxPdf": {"x0": 50.0, "y0": 118.0, "x1": 220.0, "y1": 133.0},
            "newBBoxPdf": {"x0": 50.0, "y0": 118.0, "x1": 220.0, "y1": 133.0},
            "oldText": "2026-01-01",
            "newText": "2027-01-01",
            "evidence": {"kind": "replace"},
        },
        {
            "id": "DIFF-0003",
            "diffType": "graphic",
            "risk": "high",
            "noiseTier": "critical",
            "needsReview": True,
            "oldPage": 1,
            "newPage": 1,
            "oldBBoxPdf": {"x0": 48.0, "y0": 98.0, "x1": 222.0, "y1": 135.0},
            "newBBoxPdf": {"x0": 48.0, "y0": 98.0, "x1": 222.0, "y1": 135.0},
            "oldText": "SSIM",
            "newText": "diff",
            "evidence": {"kind": "visual_content"},
        },
    ]
    ledger1.record(diffs_shared_vis)
    evts1 = build_difference_events(diffs_shared_vis, ledger=ledger1)
    assert diffs_shared_vis[0]["eventId"] != diffs_shared_vis[1]["eventId"], "Shared visual blob glued two independent amounts!"
    assert len(evts1) == 3

    # Case 2: Contradictory CONFLICTS_WITH edge refuses fusion & preserves conflict
    ledger2 = EvidenceLedger()
    diffs_conflict: list[dict[str, Any]] = [
        {
            "id": "DIFF-0001",
            "diffType": "graphic",
            "risk": "medium",
            "noiseTier": "substantive",
            "needsReview": False,
            "oldPage": 1,
            "newPage": 1,
            "oldBBoxPdf": {"x0": 50.0, "y0": 100.0, "x1": 150.0, "y1": 120.0},
            "newBBoxPdf": None,
            "oldText": "底纹标注",
            "newText": "无底纹标注",
            "evidence": {"kind": "text_shading_removed"},
        },
        {
            "id": "DIFF-0002",
            "diffType": "graphic",
            "risk": "high",
            "noiseTier": "critical",
            "needsReview": True,
            "oldPage": 1,
            "newPage": 1,
            "oldBBoxPdf": {"x0": 50.0, "y0": 100.0, "x1": 150.0, "y1": 120.0},
            "newBBoxPdf": {"x0": 50.0, "y0": 100.0, "x1": 150.0, "y1": 120.0},
            "oldText": "SSIM",
            "newText": "residual",
            "evidence": {"kind": "visual_content"},
        },
    ]
    eids2 = ledger2.record(diffs_conflict)
    ledger2.add_edge(eids2[0], eids2[1], EvidenceRelation.CONFLICTS_WITH, reason="synthetic_detector_contradiction")
    evts2 = build_difference_events(diffs_conflict, ledger=ledger2)
    assert len(evts2) == 2, "Contradictory evidences must NOT silently merge!"
    assert all(e["needsReview"] is True for e in evts2)
    assert all(len(e["unresolvedConflicts"]) >= 1 for e in evts2)

    # Case 3: Ambiguous 2-to-2 hyperlink pairing tie refuses forced merge
    ledger3 = EvidenceLedger()
    diffs_ambig_links: list[dict[str, Any]] = [
        {
            "id": "DIFF-0001",
            "diffType": "pdf_object",
            "risk": "high",
            "noiseTier": "critical",
            "needsReview": True,
            "oldPage": 1,
            "newPage": None,
            "oldBBoxPdf": {"x0": 40.0, "y0": 100.0, "x1": 200.0, "y1": 120.0},
            "newBBoxPdf": None,
            "oldText": "https://insurer.example.com/doc/a1",
            "newText": "",
            "evidence": {"kind": "hyperlink", "change": "deleted", "oldUri": "https://insurer.example.com/doc/a1"},
        },
        {
            "id": "DIFF-0002",
            "diffType": "pdf_object",
            "risk": "high",
            "noiseTier": "critical",
            "needsReview": True,
            "oldPage": 1,
            "newPage": None,
            "oldBBoxPdf": {"x0": 40.0, "y0": 140.0, "x1": 200.0, "y1": 160.0},
            "newBBoxPdf": None,
            "oldText": "https://insurer.example.com/doc/b1",
            "newText": "",
            "evidence": {"kind": "hyperlink", "change": "deleted", "oldUri": "https://insurer.example.com/doc/b1"},
        },
        {
            "id": "DIFF-0003",
            "diffType": "pdf_object",
            "risk": "high",
            "noiseTier": "critical",
            "needsReview": True,
            "oldPage": None,
            "newPage": 1,
            "oldBBoxPdf": None,
            "newBBoxPdf": {"x0": 40.0, "y0": 200.0, "x1": 200.0, "y1": 220.0},
            "oldText": "",
            "newText": "https://insurer.example.com/doc/c2",
            "evidence": {"kind": "hyperlink", "change": "added", "newUri": "https://insurer.example.com/doc/c2"},
        },
        {
            "id": "DIFF-0004",
            "diffType": "pdf_object",
            "risk": "high",
            "noiseTier": "critical",
            "needsReview": True,
            "oldPage": None,
            "newPage": 1,
            "oldBBoxPdf": None,
            "newBBoxPdf": {"x0": 40.0, "y0": 240.0, "x1": 200.0, "y1": 260.0},
            "oldText": "",
            "newText": "https://insurer.example.com/doc/d2",
            "evidence": {"kind": "hyperlink", "change": "added", "newUri": "https://insurer.example.com/doc/d2"},
        },
    ]
    ledger3.record(diffs_ambig_links)
    evts3 = build_difference_events(
        diffs_ambig_links,
        pairs=[{"oldPages": [1], "newPages": [1], "oldPage": 1, "newPage": 1, "relation": "merge_candidate"}],
        ledger=ledger3,
    )
    assert len(evts3) == 4, f"Ambiguous 2-to-2 tie must refuse forced merge, got {len(evts3)}"
    assert any(e["unresolvedConflicts"] for e in evts3)

    # Case 4: Severity monotonicity: medium shading + high visual -> fused event MUST have risk='high'
    ledger4 = EvidenceLedger()
    diffs_sev: list[dict[str, Any]] = [
        {
            "id": "DIFF-0001",
            "diffType": "graphic",
            "risk": "medium",
            "noiseTier": "substantive",
            "needsReview": True,
            "oldPage": 1,
            "newPage": 1,
            "oldBBoxPdf": {"x0": 48.0, "y0": 96.0, "x1": 130.0, "y1": 114.0},
            "newBBoxPdf": None,
            "oldText": "底纹标注: Excluded",
            "newText": "无底纹标注",
            "evidence": {"kind": "text_shading_removed"},
        },
        {
            "id": "DIFF-0002",
            "diffType": "graphic",
            "risk": "high",
            "noiseTier": "critical",
            "needsReview": True,
            "oldPage": 1,
            "newPage": 1,
            "oldBBoxPdf": {"x0": 48.7, "y0": 96.7, "x1": 130.4, "y1": 114.7},
            "newBBoxPdf": {"x0": 48.7, "y0": 96.7, "x1": 130.4, "y1": 114.7},
            "oldText": "SSIM",
            "newText": "diff",
            "evidence": {"kind": "visual_content"},
        },
    ]
    ledger4.record(diffs_sev)
    evts4 = build_difference_events(diffs_sev, ledger=ledger4)
    assert len(evts4) == 1
    assert evts4[0]["risk"] == "high"
    assert evts4[0]["severity"] == "critical"
    assert len(evts4[0]["evidenceRefs"]) == 2
    assert set(evts4[0]["channels"]) == {"graphics", "visual"}


def test_track_b_coverage_contract_recomputability_and_honesty(monkeypatch) -> None:
    """Track B: Verify 100% mathematical recomputability, honest objects/ROI receipts, coreChecks, and strict_full_raster boundary."""
    from pathlib import Path
    from app.services.pdf_compare.coverage_contract import CHANNEL_WEIGHTS, CONTENT_CHANNELS, PIXEL_CHANNELS

    p1 = Path("public/assets/aistudio/111108-______45473536.pdf")
    p2 = Path("public/assets/aistudio/111108-________________25715fba.pdf")
    if not (p1.exists() and p2.exists()):
        return

    b1, b2 = p1.read_bytes(), p2.read_bytes()
    res = compare_pdf_bytes(
        b1,
        b2,
        task_id="TB-CONTRACT-AUDIT",
        old_name=p1.name,
        new_name=p2.name,
        document_type="product_manual",
        include_core_checks=True,
    )
    assert check_coverage_overclaims(res) == []
    cc = res["summary"]["coverageCompleteness"]
    assert cc["passEligible"] is False
    assert res["standardVerdict"] == "REVIEW_REQUIRED"

    # 1. Exact formula recomputability across all 10 channels (excluding not_applicable from weighted ratios)
    w_num = w_den = c_num = c_den = p_num = p_den = 0.0
    tot_u = full_u = part_u = unin_u = 0
    for ch, rec in cc["channels"].items():
        assert rec["totalUnits"] == (
            rec["verifiedUnits"] + rec["partialUnits"] + rec["roiVerifiedUnits"] + rec["uninspectedUnits"]
        ), f"Unit conservation violated on {ch}: {rec}"
        if rec["contractOutcome"] != "not_applicable":
            w = CHANNEL_WEIGHTS[ch]
            r = float(rec["coverageRatio"])
            w_num += w * r
            w_den += w
            if ch in CONTENT_CHANNELS:
                c_num += w * r
                c_den += w
            if ch in PIXEL_CHANNELS:
                p_num += w * r
                p_den += w
        tot_u += rec["totalUnits"]
        if not rec["missingCapabilities"]:
            full_u += rec["verifiedUnits"]
            part_u += rec["partialUnits"] + rec["roiVerifiedUnits"]
        else:
            part_u += rec["verifiedUnits"] + rec["partialUnits"] + rec["roiVerifiedUnits"]
        unin_u += rec["uninspectedUnits"]

    assert round(w_num / w_den, 4) == cc["overallRatio"]
    assert round(c_num / c_den, 4) == cc["contentCoverageRatio"]
    assert round(p_num / p_den, 4) == cc["pixelCoverageRatio"]
    assert round(full_u / tot_u, 4) == cc["fullVerifiedRatio"]
    assert round(part_u / tot_u, 4) == cc["partialVerifiedRatio"]
    assert round(unin_u / tot_u, 4) == cc["uninspectedRatio"]
    assert abs(cc["fullVerifiedRatio"] + cc["partialVerifiedRatio"] + cc["uninspectedRatio"] - 1.0) <= 1e-3

    # 2. Objects channel accurately separates 1:1 full (2) vs reflow partial (9) vs skipped (0) while keeping partially_verified
    obj_ch = cc["channels"]["objects"]
    assert obj_ch["status"] == "partially_verified"
    assert obj_ch["totalUnits"] == 11
    assert obj_ch["verifiedUnits"] == 2
    assert obj_ch["partialUnits"] == 9
    assert obj_ch["notExecutedUnits"] == 0
    assert "reflow_five_box_page_geometry" in obj_ch["missingCapabilities"]
    assert obj_ch["coverageRatio"] == 0.5455

    # 3. Aspect-mismatched table ROIs emit explicit non-blocking receipts
    roi_mismatch_receipts = [
        r for r in cc["uninspectedRegions"] if r.get("reason") == "semantic_roi_table_geometry_mismatch"
    ]
    assert len(roi_mismatch_receipts) == int(res["summary"]["semanticRoiVisual"]["skippedAspectMismatchCount"]) == 2

    # 4. ProductManualPolicy coreChecks on content-identical B0_fwd: 9 MATCH + 1 honest XML_ONLY (VersionOrFiling)
    checks_by_key = {c["fieldKey"]: c for c in (res.get("coreChecks") or [])}
    assert checks_by_key["BenefitScope"]["status"] == "MATCH"
    assert checks_by_key["PayoutFormula"]["status"] == "MATCH"
    assert checks_by_key["Exclusions"]["status"] == "MATCH"
    assert checks_by_key["BenefitTableSummary"]["status"] == "MATCH"
    assert checks_by_key["VersionOrFiling"]["status"] == "XML_ONLY"  # Honest both-absent, never false MATCH

    # 5. strict_full_raster does NOT claim full-page visual verified on cross-orientation/reflow pages
    monkeypatch.setenv("PDF_COMPARE_VISUAL_MODE", "strict_full_raster")
    res_strict = compare_pdf_bytes(
        b1, b2, task_id="TB-STRICT-AUDIT", old_name=p1.name, new_name=p2.name, document_type="product_manual"
    )
    vis_strict = res_strict["summary"]["coverageCompleteness"]["channels"]["visual"]
    assert vis_strict["status"] == "partially_verified"
    assert vis_strict["verifiedUnits"] == 0
    assert vis_strict["roiVerifiedUnits"] == 1
    assert res_strict["standardVerdict"] == "REVIEW_REQUIRED"


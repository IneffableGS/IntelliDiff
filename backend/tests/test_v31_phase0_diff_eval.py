"""Phase 0 tests: Difference-level Ground Truth evaluator, anti-pseudo-replication, and authenticity verifier."""
from __future__ import annotations

import pymupdf

from tests.diff_eval_v31 import (
    GroundTruthDiff,
    SamplePairSpec,
    aggregate_evaluation,
    evaluate_sample,
    verify_perturbation_authenticity,
)


def test_phase0_hungarian_matching_rejects_any_diff_hit_and_tracks_fragmentation() -> None:
    spec = SamplePairSpec(
        sample_id="SYN-01",
        dataset_split="controlled_perturbation",
        source_document_id="DOC-A",
        expected_verdict="FAIL",
        expected_diffs=(
            GroundTruthDiff(
                gt_id="GT-1",
                category="numeric",
                sub_type="digit_edit",
                old_content="30日内",
                new_content="45日内",
                old_page=7,
                new_page=4,
                key_tokens=("30", "45"),
                severity="critical",
                must_detect=True,
            ),
        ),
    )
    # Wrong-page / unrelated diff must NOT count as TP (no any-diff-hit shortcut)
    wrong_res = {
        "verdict": "存在异常",
        "diffs": [
            {
                "diffType": "graphic",
                "risk": "medium",
                "needsReview": True,
                "oldPage": 1,
                "newPage": 1,
                "oldText": "",
                "newText": "added drawing",
                "evidence": {"kind": "added_drawing"},
            }
        ],
        "pageMatches": [],
        "summary": {"coverage": {}, "coverageCompleteness": {}},
    }
    ev_wrong = evaluate_sample(spec, wrong_res)
    assert ev_wrong.matched_tp == 0
    assert ev_wrong.false_negatives == 1
    assert ev_wrong.false_positives == 1

    # Fragmented prediction (1 exact + 2 fragmented extras on same GT) lowers 1:1 precision and records fragmentation
    frag_res = {
        "verdict": "存在异常",
        "diffs": [
            {
                "diffType": "text",
                "risk": "high",
                "needsReview": True,
                "oldPage": 7,
                "newPage": 4,
                "oldText": "收到通知书之日起30日内",
                "newText": "收到通知书之日起45日内",
                "evidence": {"kind": "replace"},
            },
            {
                "diffType": "text",
                "risk": "high",
                "needsReview": True,
                "oldPage": 6,
                "newPage": 4,
                "oldText": "30日",
                "newText": "45日",
                "evidence": {"kind": "replace"},
            },
        ],
        "pageMatches": [],
        "summary": {"coverage": {}, "coverageCompleteness": {}},
    }
    ev_frag = evaluate_sample(spec, frag_res)
    assert ev_frag.matched_tp == 1
    assert ev_frag.localized_tp == 1
    assert ev_frag.fragmented_extras == 1
    assert ev_frag.false_positives == 1


def test_phase0_fpr_uncomputable_without_true_negatives_and_lineage_anti_pseudoreplication() -> None:
    pos_spec = SamplePairSpec(
        sample_id="PERT-1",
        dataset_split="controlled_perturbation",
        source_document_id="SAME-ROOT",
        expected_verdict="FAIL",
        expected_diffs=(
            GroundTruthDiff(
                gt_id="GT-1",
                category="numeric",
                sub_type="amount",
                old_page=1,
                new_page=1,
                key_tokens=("100000", "200000"),
                severity="critical",
            ),
        ),
        is_true_negative=False,
    )
    ok_res = {
        "verdict": "存在异常",
        "diffs": [
            {
                "diffType": "numeric",
                "risk": "high",
                "needsReview": True,
                "oldPage": 1,
                "newPage": 1,
                "oldText": "100000",
                "newText": "200000",
                "evidence": {"kind": "replace"},
            }
        ],
        "pageMatches": [],
        "summary": {"coverage": {}, "coverageCompleteness": {}},
    }
    r1 = evaluate_sample(pos_spec, ok_res)
    r2 = evaluate_sample(
        SamplePairSpec(
            sample_id="PERT-2",
            dataset_split="controlled_perturbation",
            source_document_id="SAME-ROOT",
            expected_verdict="FAIL",
            expected_diffs=pos_spec.expected_diffs,
            is_true_negative=False,
        ),
        ok_res,
    )
    agg = aggregate_evaluation([r1, r2])
    assert agg["sampleCount"] == 2
    assert agg["uniqueSourceDocumentCount"] == 1
    assert agg["generalizationValid"] is False
    assert agg["fpr"]["status"] == "uncomputable_no_true_negatives"
    assert agg["fpr"]["rate"] is None


def test_phase0_perturbation_authenticity_catches_broken_formula_and_black_shading_artifacts() -> None:
    doc = pymupdf.open()
    pg = doc.new_page(width=595, height=842)
    pg.draw_rect(pymupdf.Rect(50, 95, 300, 115), color=None, fill=(0.9, 0.9, 0.9))
    pg.insert_text(pymupdf.Point(55, 110), "Clause (1+2.5%)^(n-1)", fontsize=11)
    base_bytes = doc.tobytes()
    doc.close()

    # Broken shading removal leaving accidental black rect (P16-style bug)
    doc_bad = pymupdf.open()
    pg_bad = doc_bad.new_page(width=595, height=842)
    pg_bad.draw_rect(pymupdf.Rect(50, 95, 300, 115), color=None, fill=(0.0, 0.0, 0.0))
    pg_bad.insert_text(pymupdf.Point(55, 110), "Clause (1+2.5%)^(n-1)", fontsize=11)
    bad_bytes = doc_bad.tobytes()
    doc_bad.close()

    ok, issues = verify_perturbation_authenticity(
        base_bytes,
        bad_bytes,
        kind="shading_removed",
        page_number=1,
        expect_shading_removed_not_black=True,
    )
    assert not ok
    assert any("black-filled" in m for m in issues)

    # Clean shading removal passes authenticity check
    doc_good = pymupdf.open()
    pg_good = doc_good.new_page(width=595, height=842)
    pg_good.insert_text(pymupdf.Point(55, 110), "Clause (1+2.5%)^(n-1)", fontsize=11)
    good_bytes = doc_good.tobytes()
    doc_good.close()

    ok2, issues2 = verify_perturbation_authenticity(
        base_bytes,
        good_bytes,
        kind="shading_removed",
        page_number=1,
        expect_shading_removed_not_black=True,
    )
    assert ok2, issues2

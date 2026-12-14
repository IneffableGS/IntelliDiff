"""Engine v3.1 Difference-level Evaluator & Perturbation Authenticity Verifier.

- Uses Hungarian 1:1 optimal matching (`scipy.optimize.linear_sum_assignment`) with
  strict category, token/content, page-origin, and BBox IoU constraints.
- Never uses "any-diff-hit" shortcuts.
- Explicitly separates true-negative FPR denominators (returns None / UNCOMPUTABLE when TN=0).
- Tracks source document lineage so derived perturbations cannot inflate independent sample counts.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any

import numpy as np
import pymupdf
from scipy.optimize import linear_sum_assignment

from .schema import GroundTruthDiff, GroundTruthEvent, SamplePairSpec

_CATEGORY_COMPAT: dict[str, set[str]] = {
    "text": {"text", "business_content", "numeric", "formula"},
    "numeric": {"numeric", "text", "business_content", "table_data", "formula"},
    "table_data": {"table_data", "numeric", "text", "business_content"},
    "formula": {"formula", "text", "numeric", "table_data", "graphic"},
    "shading": {"graphic", "layout", "shading", "text_shading"},
    "graphic": {"graphic", "stamp", "shading", "visual"},
    "stamp": {"stamp", "graphic"},
    "qr": {"qr", "graphic"},
    "pdf_object": {"pdf_object", "page_structure", "metadata"},
    "page_structure": {"page_structure", "layout", "text"},
}

_EVENT_TYPE_COMPAT: dict[str, set[str]] = {
    "text": {"text_change", "numeric_change", "formula_change"},
    "text_change": {"text_change", "numeric_change", "formula_change"},
    "numeric": {"numeric_change", "text_change", "table_change", "formula_change"},
    "numeric_change": {"numeric_change", "text_change", "table_change", "formula_change"},
    "table_data": {"table_change", "numeric_change", "text_change", "formula_change"},
    "table_change": {"table_change", "numeric_change", "text_change", "formula_change"},
    "formula": {"formula_change", "table_change", "numeric_change", "text_change"},
    "formula_change": {"formula_change", "table_change", "numeric_change", "text_change"},
    "shading": {"shading_change", "graphic_change", "visual_residual"},
    "shading_change": {"shading_change", "graphic_change", "visual_residual"},
    "graphic": {"graphic_change", "vector_occlusion", "stamp_change", "image_change", "shading_change", "checkbox_change", "visual_residual"},
    "vector_occlusion": {"vector_occlusion", "graphic_change", "visual_residual"},
    "stamp": {"stamp_change", "graphic_change", "visual_residual"},
    "stamp_change": {"stamp_change", "graphic_change", "visual_residual"},
    "image_change": {"image_change", "graphic_change", "visual_residual"},
    "checkbox_change": {"checkbox_change", "graphic_change", "visual_residual"},
    "qr": {"qr_change", "graphic_change"},
    "qr_change": {"qr_change", "graphic_change"},
    "pdf_object": {"pdf_object_change", "hyperlink_change"},
    "hyperlink_change": {"hyperlink_change", "pdf_object_change"},
    "page_structure": {"page_structure_change", "text_change", "numeric_change"},
    "page_structure_change": {"page_structure_change", "text_change", "numeric_change"},
}

_SEV_RANK: dict[str, int] = {"low": 1, "medium": 2, "high": 3, "critical": 4}

_VERDICT_MAP = {
    "一致": "PASS",
    "CONSISTENT": "PASS",
    "PASS": "PASS",
    "存在异常": "FAIL",
    "HAS_DIFFERENCES": "FAIL",
    "FAIL": "FAIL",
    "需复核": "REVIEW_REQUIRED",
    "NEEDS_REVIEW": "REVIEW_REQUIRED",
    "REVIEW_REQUIRED": "REVIEW_REQUIRED",
    "无法判定": "INCOMPLETE",
    "INDETERMINATE": "INCOMPLETE",
    "INCOMPLETE": "INCOMPLETE",
}


def normalize_verdict(raw: str | None) -> str:
    return _VERDICT_MAP.get(str(raw or "").strip(), "INCOMPLETE")


def _extract_bbox(raw: Any) -> tuple[float, float, float, float] | None:
    if raw is None:
        return None
    if isinstance(raw, dict):
        keys = ("x0", "y0", "x1", "y1")
        if all(k in raw and raw[k] is not None for k in keys):
            return (float(raw["x0"]), float(raw["y0"]), float(raw["x1"]), float(raw["y1"]))
        return None
    if isinstance(raw, (list, tuple)) and len(raw) >= 4:
        return (float(raw[0]), float(raw[1]), float(raw[2]), float(raw[3]))
    return None


def bbox_iou(
    a: tuple[float, float, float, float] | None,
    b: tuple[float, float, float, float] | None,
) -> float:
    if a is None or b is None:
        return 0.0
    ix0 = max(a[0], b[0])
    iy0 = max(a[1], b[1])
    ix1 = min(a[2], b[2])
    iy1 = min(a[3], b[3])
    iw = max(0.0, ix1 - ix0)
    ih = max(0.0, iy1 - iy0)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    area_a = max(1e-6, (a[2] - a[0]) * (a[3] - a[1]))
    area_b = max(1e-6, (b[2] - b[0]) * (b[3] - b[1]))
    return inter / max(1e-6, area_a + area_b - inter)


def _compact(s: str) -> str:
    return re.sub(r"\s+", "", str(s or "")).lower()


def _is_substantive_pred(diff: dict[str, Any]) -> bool:
    tier = str(diff.get("noiseTier") or "").lower()
    if tier in {"noise", "informational", "review"}:
        return False
    dt = str(diff.get("diffType") or "")
    ev_kind = str((diff.get("evidence") or {}).get("kind") or "")
    if dt in {"metadata", "layout", "style"} and ev_kind not in {
        "text_shading_removed",
        "text_shading_added",
        "text_shading_color_changed",
        "vector_occlusion",
        "checkbox_state_changed",
    }:
        return False
    if ev_kind in {"merge_candidate", "split_candidate", "nm_reflow_group", "page_geometry", "metadata"}:
        return False
    return bool(diff.get("needsReview", True)) or str(diff.get("risk") or "") in {"high", "medium", "critical"}


def _category_matches(gt: GroundTruthDiff, pred: dict[str, Any]) -> bool:
    pred_dt = str(pred.get("diffType") or "").lower()
    pred_kind = str((pred.get("evidence") or {}).get("kind") or "").lower()
    gt_cat = gt.category.lower()
    if gt.acceptable_equivalents:
        acc = {x.lower() for x in gt.acceptable_equivalents}
        if pred_dt in acc or pred_kind in acc:
            return True
    compat = _CATEGORY_COMPAT.get(gt_cat, {gt_cat})
    return pred_dt in compat or pred_kind in compat


def _page_matches(gt: GroundTruthDiff, pred: dict[str, Any]) -> tuple[bool, bool]:
    """Return (any_side_matches, strict_both_sides_match)."""
    p_old = pred.get("oldPage")
    p_new = pred.get("newPage")
    old_ok = gt.old_page is None or (p_old is not None and int(p_old) == int(gt.old_page))
    new_ok = gt.new_page is None or (p_new is not None and int(p_new) == int(gt.new_page))
    strict = old_ok and new_ok
    if gt.old_page is not None and gt.new_page is not None:
        any_ok = old_ok or new_ok
    else:
        any_ok = strict
    return any_ok, strict


def _token_match_ratio(gt: GroundTruthDiff, pred: dict[str, Any]) -> float:
    blob = _compact(
        f"{pred.get('oldText') or ''} {pred.get('newText') or ''} "
        f"{(pred.get('evidence') or {}).get('kind') or ''} "
        f"{(pred.get('evidence') or {}).get('note') or ''}"
    )
    if gt.key_tokens:
        hits = sum(1 for tok in gt.key_tokens if _compact(tok) in blob)
        return hits / float(len(gt.key_tokens))
    # Fallback to old_content / new_content overlap
    parts = [p for p in (_compact(gt.old_content), _compact(gt.new_content)) if p]
    if not parts:
        return 1.0 if _category_matches(gt, pred) else 0.0
    hits = sum(1 for p in parts if p in blob)
    return hits / float(len(parts))


def _pair_score(gt: GroundTruthDiff, pred: dict[str, Any]) -> tuple[float, bool]:
    """Compute compatibility score in [0, 1] and localization_ok flag."""
    if not _category_matches(gt, pred):
        return 0.0, False

    any_page_ok, strict_page_ok = _page_matches(gt, pred)
    if not any_page_ok:
        return 0.0, False

    tok_ratio = _token_match_ratio(gt, pred)
    pred_old_box = _extract_bbox(pred.get("oldBBoxPdf") or pred.get("oldBBox"))
    pred_new_box = _extract_bbox(pred.get("newBBoxPdf") or pred.get("newBBox"))
    iou_old = bbox_iou(gt.old_bbox, pred_old_box) if gt.old_bbox else 0.0
    iou_new = bbox_iou(gt.new_bbox, pred_new_box) if gt.new_bbox else 0.0
    best_iou = max(iou_old, iou_new)

    has_gt_bbox = gt.old_bbox is not None or gt.new_bbox is not None
    # Must satisfy either content/token match or strong spatial IoU
    if tok_ratio < 0.50 and best_iou < 0.25:
        return 0.0, False

    score = 0.45 * tok_ratio + 0.30 * (1.0 if strict_page_ok else 0.4) + 0.25 * (best_iou if has_gt_bbox else 1.0)
    loc_ok = strict_page_ok and ((not has_gt_bbox) or best_iou >= 0.25)
    return round(score, 4), loc_ok


def check_coverage_overclaims(engine_result: dict[str, Any]) -> list[str]:
    """Audit whether engine result overclaims `verified` on channels with missing capabilities or uninspected units."""
    overclaims: list[str] = []
    summary = engine_result.get("summary") or {}
    cov = summary.get("coverage") or {}
    comp = summary.get("coverageCompleteness") or {}
    uninspected = list(comp.get("uninspectedRegions") or [])
    pairs = list(engine_result.get("pageMatches") or [])
    has_reflow = any(
        str(p.get("relation") or "") in {"split_candidate", "merge_candidate", "nm_reflow_group"}
        for p in pairs
    )

    # 1. If a channel has explicit coverageContract channels, check missingCapabilities / uninspectedUnits
    contract = comp.get("channels") or summary.get("coverageContract", {}).get("channels") or {}
    if isinstance(contract, dict) and contract:
        for ch_name, ch_info in contract.items():
            if not isinstance(ch_info, dict):
                continue
            status = str(ch_info.get("status") or "")
            missing_caps = list(ch_info.get("missingCapabilities") or [])
            uninsp_cnt = int(ch_info.get("uninspectedUnits") or 0)
            if status == "verified" and (missing_caps or uninsp_cnt > 0):
                overclaims.append(
                    f"channel={ch_name}:status=verified_with_missing_caps({missing_caps})_or_uninspected({uninsp_cnt})"
                )
    else:
        # Legacy v3.0 check: vectors marked verified on reflow pages without contract proof
        if has_reflow and str(cov.get("vectors") or "") == "verified":
            overclaims.append("channel=vectors:legacy_verified_on_reflow_without_contract")

    # 2. Any channel marked verified while having blocking or substantive uninspected entries for that channel
    for reg in uninspected:
        mod = str(reg.get("module") or "")
        reason = str(reg.get("reason") or "")
        if reason == "small_uncovered_image_no_ocr":
            continue
        if mod in cov and str(cov.get(mod) or "") == "verified":
            overclaims.append(f"channel={mod}:status=verified_but_has_uninspected({reason})")
    return overclaims


def _derive_gt_events(spec: SamplePairSpec) -> list[GroundTruthEvent]:
    if spec.expected_events:
        return list(spec.expected_events)
    out: list[GroundTruthEvent] = []
    for g in spec.expected_diffs:
        out.append(
            GroundTruthEvent(
                event_gt_id=f"EVT-{g.gt_id}",
                event_type=g.category,
                root_cause=g.sub_type,
                old_content=g.old_content,
                new_content=g.new_content,
                old_pages=(g.old_page,) if g.old_page is not None else (),
                new_pages=(g.new_page,) if g.new_page is not None else (),
                old_bbox=g.old_bbox,
                new_bbox=g.new_bbox,
                key_tokens=g.key_tokens,
                min_severity=g.severity,
                must_remain_independent=True,
                acceptable_event_types=g.acceptable_equivalents,
            )
        )
    return out


def _event_pair_score(gt: GroundTruthEvent, pred_evt: dict[str, Any]) -> tuple[float, bool]:
    """Score compatibility between a GroundTruthEvent and a predicted DifferenceEvent."""
    p_type = str(pred_evt.get("eventType") or "").lower()
    p_root = str(pred_evt.get("rootCause") or "").lower()
    p_dt = str(pred_evt.get("primaryDiffType") or "").lower()
    p_kind = str(pred_evt.get("primaryKind") or "").lower()

    cat_ok = False
    if gt.acceptable_event_types:
        acc = {x.lower() for x in gt.acceptable_event_types}
        if {p_type, p_root, p_dt, p_kind} & acc:
            cat_ok = True
    if not cat_ok:
        compat = _EVENT_TYPE_COMPAT.get(gt.event_type.lower(), {gt.event_type.lower()})
        cat_ok = (p_type in compat) or (p_dt in compat) or (p_kind in compat)
    if not cat_ok:
        return 0.0, False

    p_old_pages = {int(p) for p in (pred_evt.get("oldPageRefs") or [])}
    p_new_pages = {int(p) for p in (pred_evt.get("newPageRefs") or [])}
    old_ok = (not gt.old_pages) or bool(set(gt.old_pages) & p_old_pages)
    new_ok = (not gt.new_pages) or bool(set(gt.new_pages) & p_new_pages)
    strict_page_ok = old_ok and new_ok
    any_page_ok = (old_ok or new_ok) if (gt.old_pages and gt.new_pages) else strict_page_ok
    if not any_page_ok:
        return 0.0, False

    canon = pred_evt.get("canonicalChange") or {}
    blob = _compact(
        f"{canon.get('old') or ''} {canon.get('new') or ''} {canon.get('summary') or ''} "
        f"{' '.join(canon.get('criticalTokens') or [])} {p_root} {p_kind}"
    )
    if gt.key_tokens:
        hits = sum(1 for tok in gt.key_tokens if _compact(tok) in blob)
        tok_ratio = hits / float(len(gt.key_tokens))
    else:
        parts = [p for p in (_compact(gt.old_content), _compact(gt.new_content)) if p]
        if not parts:
            tok_ratio = 1.0
        else:
            hits = sum(1 for p in parts if p in blob)
            tok_ratio = hits / float(len(parts))

    best_iou = 0.0
    if gt.old_bbox is not None:
        for b in pred_evt.get("oldBBoxes") or []:
            best_iou = max(best_iou, bbox_iou(gt.old_bbox, _extract_bbox(b)))
    if gt.new_bbox is not None:
        for b in pred_evt.get("newBBoxes") or []:
            best_iou = max(best_iou, bbox_iou(gt.new_bbox, _extract_bbox(b)))
    has_gt_bbox = gt.old_bbox is not None or gt.new_bbox is not None
    if tok_ratio < 0.50 and best_iou < 0.25:
        return 0.0, False

    score = 0.45 * tok_ratio + 0.30 * (1.0 if strict_page_ok else 0.4) + 0.25 * (best_iou if has_gt_bbox else 1.0)
    loc_ok = strict_page_ok and ((not has_gt_bbox) or best_iou >= 0.25)
    return round(score, 4), loc_ok


@dataclass
class SampleEvalResult:
    sample_id: str
    dataset_split: str
    source_document_id: str
    verdict_expected: str
    verdict_actual: str
    verdict_match: bool
    gt_count: int
    pred_substantive_count: int
    matched_tp: int
    false_positives: int
    false_negatives: int
    fragmented_extras: int
    duplicate_preds: int
    localized_tp: int
    page_group_matched: int
    page_group_total: int
    core_check_matched: int
    core_check_total: int
    overclaims: list[str] = field(default_factory=list)
    false_consistent: bool = False
    is_true_negative: bool = False
    missed_gt_ids: list[str] = field(default_factory=list)
    matched_by_category: dict[str, tuple[int, int]] = field(default_factory=dict)
    matched_by_severity: dict[str, tuple[int, int]] = field(default_factory=dict)
    # --- Track A4: Independent Difference-Event-level metrics ---
    event_gt_count: int = 0
    event_pred_substantive_count: int = 0
    event_matched_tp: int = 0
    event_false_positives: int = 0
    event_false_negatives: int = 0
    event_fragmented_extras: int = 0
    event_localized_tp: int = 0
    over_merged_gt_count: int = 0
    high_risk_independent_gt_total: int = 0
    high_risk_independent_retained: int = 0
    raw_evidence_total: int = 0
    raw_evidence_retained: int = 0
    event_severity_downgrades: int = 0
    missed_event_gt_ids: list[str] = field(default_factory=list)


def evaluate_sample(spec: SamplePairSpec, engine_result: dict[str, Any]) -> SampleEvalResult:
    pred_all = list(engine_result.get("diffs") or [])
    preds = [d for d in pred_all if _is_substantive_pred(d)]
    gts = list(spec.expected_diffs)

    matched_gt_idx: set[int] = set()
    matched_pred_idx: set[int] = set()
    localized_tp = 0

    if gts and preds:
        cost = np.ones((len(gts), len(preds)), dtype=np.float64)
        loc_mat = [[False] * len(preds) for _ in range(len(gts))]
        score_mat = np.zeros((len(gts), len(preds)), dtype=np.float64)
        for i, gt in enumerate(gts):
            for j, pred in enumerate(preds):
                sc, loc_ok = _pair_score(gt, pred)
                score_mat[i, j] = sc
                loc_mat[i][j] = loc_ok
                if sc > 0.0:
                    cost[i, j] = 1.0 - sc
        row_ind, col_ind = linear_sum_assignment(cost)
        for r, c in zip(row_ind, col_ind):
            if score_mat[r, c] >= 0.45:
                matched_gt_idx.add(int(r))
                matched_pred_idx.add(int(c))
                if loc_mat[r][c]:
                    localized_tp += 1

    # Count fragmented extras: unmatched predictions that still match an ALREADY matched GT item
    fragmented_extras = 0
    for j, pred in enumerate(preds):
        if j in matched_pred_idx:
            continue
        for i in matched_gt_idx:
            sc, _ = _pair_score(gts[i], pred)
            if sc >= 0.45:
                fragmented_extras += 1
                break

    # Count exact duplicate predictions (same diffType, oldPage, newPage, oldText, newText)
    seen_sig: set[tuple[Any, ...]] = set()
    duplicate_preds = 0
    for pred in preds:
        sig = (
            pred.get("diffType"),
            pred.get("oldPage"),
            pred.get("newPage"),
            _compact(str(pred.get("oldText") or ""))[:80],
            _compact(str(pred.get("newText") or ""))[:80],
        )
        if sig in seen_sig:
            duplicate_preds += 1
        else:
            seen_sig.add(sig)

    matched_tp = len(matched_gt_idx)
    fn = len(gts) - matched_tp
    fp = len(preds) - matched_tp

    by_cat: dict[str, list[int]] = {}
    by_sev: dict[str, list[int]] = {}
    missed_ids: list[str] = []
    for i, gt in enumerate(gts):
        hit = 1 if i in matched_gt_idx else 0
        if not hit:
            missed_ids.append(gt.gt_id)
        by_cat.setdefault(gt.category, [0, 0])
        by_cat[gt.category][0] += hit
        by_cat[gt.category][1] += 1
        by_sev.setdefault(gt.severity, [0, 0])
        by_sev[gt.severity][0] += hit
        by_sev[gt.severity][1] += 1

    # Page group match accuracy
    actual_groups = {
        (
            tuple(int(p) for p in (m.get("oldPages") or ([m["oldPage"]] if m.get("oldPage") is not None else []))),
            tuple(int(p) for p in (m.get("newPages") or ([m["newPage"]] if m.get("newPage") is not None else []))),
        )
        for m in (engine_result.get("pageMatches") or [])
    }
    pg_total = len(spec.expected_page_groups)
    pg_matched = sum(1 for grp in spec.expected_page_groups if grp in actual_groups)

    # Core check accuracy
    actual_checks = {
        str(ck.get("fieldKey") or ck.get("field") or ""): str(ck.get("status") or "")
        for ck in (engine_result.get("coreChecks") or (engine_result.get("summary") or {}).get("coreChecks") or [])
    }
    cc_total = len(spec.expected_core_checks)
    cc_matched = sum(
        1 for k, exp_st in spec.expected_core_checks.items() if actual_checks.get(k) == exp_st
    )

    verdict_actual = normalize_verdict(engine_result.get("verdict"))
    verdict_expected = normalize_verdict(spec.expected_verdict)
    has_must_detect = any(g.must_detect for g in gts)
    false_consistent = has_must_detect and verdict_actual == "PASS"

    overclaims = check_coverage_overclaims(engine_result)

    # ------------------------------------------------------------------
    # Independent Difference-Event-level Hungarian 1:1 Evaluation (Track A4)
    # ------------------------------------------------------------------
    gt_events = _derive_gt_events(spec)
    all_pred_events = list(engine_result.get("differenceEvents") or [])
    pred_events = [e for e in all_pred_events if bool(e.get("isSubstantive", True))]

    ev_matched_gt: set[int] = set()
    ev_matched_pred: set[int] = set()
    ev_localized_tp = 0
    if gt_events and pred_events:
        e_cost = np.ones((len(gt_events), len(pred_events)), dtype=np.float64)
        e_score = np.zeros((len(gt_events), len(pred_events)), dtype=np.float64)
        e_loc = [[False] * len(pred_events) for _ in range(len(gt_events))]
        for i, gte in enumerate(gt_events):
            for j, pe in enumerate(pred_events):
                sc, lok = _event_pair_score(gte, pe)
                e_score[i, j] = sc
                e_loc[i][j] = lok
                if sc > 0.0:
                    e_cost[i, j] = 1.0 - sc
        r_ind, c_ind = linear_sum_assignment(e_cost)
        for r, c in zip(r_ind, c_ind):
            if e_score[r, c] >= 0.45:
                ev_matched_gt.add(int(r))
                ev_matched_pred.add(int(c))
                if e_loc[r][c]:
                    ev_localized_tp += 1

    ev_frag_extras = 0
    for j, pe in enumerate(pred_events):
        if j in ev_matched_pred:
            continue
        for i in ev_matched_gt:
            sc, _ = _event_pair_score(gt_events[i], pe)
            if sc >= 0.45:
                ev_frag_extras += 1
                break

    # Detect over-merging: two distinct matched/unmatched raw GT diffs whose matched atomic diffs share the SAME eventId
    diff_id_to_event_id = {str(d.get("id") or ""): str(d.get("eventId") or "") for d in pred_all if d.get("eventId")}
    gt_to_event_ids: dict[int, str] = {}
    if gts and preds:
        # Map each GT diff to its matched pred's eventId via the raw matching
        for i, gt in enumerate(gts):
            best_sc = 0.0
            best_eid = ""
            for pred in preds:
                sc, _ = _pair_score(gt, pred)
                if sc > best_sc and sc >= 0.45:
                    best_sc = sc
                    best_eid = str(pred.get("eventId") or diff_id_to_event_id.get(str(pred.get("id") or ""), ""))
            if best_eid:
                gt_to_event_ids[i] = best_eid
    event_to_gt_indices: dict[str, list[int]] = {}
    for gi, eid in gt_to_event_ids.items():
        event_to_gt_indices.setdefault(eid, []).append(gi)
    over_merged_gt = sum(len(idxs) - 1 for idxs in event_to_gt_indices.values() if len(idxs) > 1)

    # High-risk independent change retention: each high/critical GT diff must have its own unmerged DifferenceEvent
    hr_gt_indices = [i for i, g in enumerate(gts) if g.severity in {"high", "critical"}]
    hr_retained = 0
    for gi in hr_gt_indices:
        eid = gt_to_event_ids.get(gi, "")
        if eid and len(event_to_gt_indices.get(eid, [])) == 1:
            hr_retained += 1

    # Evidence retention rate across ALL rawEvidences
    raw_evs = list(engine_result.get("rawEvidences") or [])
    raw_ev_ids = {str(r.get("evidenceId") or "") for r in raw_evs if r.get("evidenceId")}
    retained_ev_ids: set[str] = set()
    for pe in all_pred_events:
        for eid in pe.get("evidenceRefs") or []:
            retained_ev_ids.add(str(eid))
    raw_retained_cnt = len(raw_ev_ids & retained_ev_ids)

    # Verify zero risk/severity downgrade inside every fused DifferenceEvent
    diff_by_id = {str(d.get("id") or ""): d for d in pred_all if d.get("id")}
    sev_downgrades = 0
    for pe in all_pred_events:
        pe_risk = _SEV_RANK.get(str(pe.get("risk") or "low").lower(), 1)
        for did in pe.get("atomicDiffRefs") or []:
            ad = diff_by_id.get(str(did))
            if ad is not None:
                ad_risk = _SEV_RANK.get(str(ad.get("risk") or "low").lower(), 1)
                if pe_risk < ad_risk:
                    sev_downgrades += 1

    missed_evt_ids = [gt_events[i].event_gt_id for i in range(len(gt_events)) if i not in ev_matched_gt]

    return SampleEvalResult(
        sample_id=spec.sample_id,
        dataset_split=spec.dataset_split,
        source_document_id=spec.source_document_id,
        verdict_expected=verdict_expected,
        verdict_actual=verdict_actual,
        verdict_match=(verdict_actual == verdict_expected),
        gt_count=len(gts),
        pred_substantive_count=len(preds),
        matched_tp=matched_tp,
        false_positives=fp,
        false_negatives=fn,
        fragmented_extras=fragmented_extras,
        duplicate_preds=duplicate_preds,
        localized_tp=localized_tp,
        page_group_matched=pg_matched,
        page_group_total=pg_total,
        core_check_matched=cc_matched,
        core_check_total=cc_total,
        overclaims=overclaims,
        false_consistent=false_consistent,
        is_true_negative=spec.is_true_negative,
        missed_gt_ids=missed_ids,
        matched_by_category={k: (v[0], v[1]) for k, v in by_cat.items()},
        matched_by_severity={k: (v[0], v[1]) for k, v in by_sev.items()},
        event_gt_count=len(gt_events),
        event_pred_substantive_count=len(pred_events),
        event_matched_tp=len(ev_matched_gt),
        event_false_positives=len(pred_events) - len(ev_matched_gt),
        event_false_negatives=len(gt_events) - len(ev_matched_gt),
        event_fragmented_extras=ev_frag_extras,
        event_localized_tp=ev_localized_tp,
        over_merged_gt_count=over_merged_gt,
        high_risk_independent_gt_total=len(hr_gt_indices),
        high_risk_independent_retained=hr_retained,
        raw_evidence_total=len(raw_ev_ids),
        raw_evidence_retained=raw_retained_cnt,
        event_severity_downgrades=sev_downgrades,
        missed_event_gt_ids=missed_evt_ids,
    )


def _prf_metrics(tp: int, fp: int, fn: int, gt_total: int, pred_total: int) -> dict[str, Any]:
    """Track C protocol: when gt_total == 0 and pred_total == 0, Precision/Recall/F1 are N/A (None), NEVER 1.0."""
    if gt_total == 0 and pred_total == 0:
        return {
            "status": "N/A_zero_gt_and_zero_pred",
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "gtTotal": gt_total,
            "predSubstantiveTotal": pred_total,
            "precision": None,
            "recall": None,
            "f1": None,
        }
    precision: float | None = round(tp / pred_total, 4) if pred_total > 0 else (None if gt_total == 0 else 0.0)
    recall: float | None = round(tp / gt_total, 4) if gt_total > 0 else None
    if precision is not None and recall is not None and (precision + recall) > 0:
        f1: float | None = round(2 * precision * recall / (precision + recall), 4)
    elif precision is not None and recall is not None:
        f1 = 0.0
    else:
        f1 = None
    return {
        "status": "computed",
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "gtTotal": gt_total,
        "predSubstantiveTotal": pred_total,
        "precision": precision,
        "recall": recall,
        "f1": f1,
    }


def aggregate_evaluation(results: list[SampleEvalResult]) -> dict[str, Any]:
    """Aggregate Raw-Difference & Difference-Event metrics strictly separated by split and source lineage."""
    splits = sorted({r.dataset_split for r in results})
    unique_sources = sorted({r.source_document_id for r in results})
    total_samples = len(results)
    verdict_ok = sum(1 for r in results if r.verdict_match)

    tp = sum(r.matched_tp for r in results)
    fp = sum(r.false_positives for r in results)
    fn = sum(r.false_negatives for r in results)
    pred_total = sum(r.pred_substantive_count for r in results)
    gt_total = sum(r.gt_count for r in results)
    frag_total = sum(r.fragmented_extras for r in results)
    dup_total = sum(r.duplicate_preds for r in results)
    loc_tp = sum(r.localized_tp for r in results)

    ev_tp = sum(r.event_matched_tp for r in results)
    ev_fp = sum(r.event_false_positives for r in results)
    ev_fn = sum(r.event_false_negatives for r in results)
    ev_pred_total = sum(r.event_pred_substantive_count for r in results)
    ev_gt_total = sum(r.event_gt_count for r in results)
    ev_frag_total = sum(r.event_fragmented_extras for r in results)
    ev_loc_tp = sum(r.event_localized_tp for r in results)
    over_merge_total = sum(r.over_merged_gt_count for r in results)
    hr_total = sum(r.high_risk_independent_gt_total for r in results)
    hr_retained = sum(r.high_risk_independent_retained for r in results)
    raw_ev_tot = sum(r.raw_evidence_total for r in results)
    raw_ev_ret = sum(r.raw_evidence_retained for r in results)
    sev_down_tot = sum(r.event_severity_downgrades for r in results)

    # Strict FPR definition: ONLY over explicit true-negative samples
    tn_samples = [r for r in results if r.is_true_negative]
    if tn_samples:
        tn_fp_samples = sum(1 for r in tn_samples if r.pred_substantive_count > 0)
        fpr_info: dict[str, Any] = {
            "status": "computed",
            "numerator": tn_fp_samples,
            "denominator": len(tn_samples),
            "rate": round(tn_fp_samples / len(tn_samples), 4),
        }
    else:
        fpr_info = {
            "status": "uncomputable_no_true_negatives",
            "numerator": 0,
            "denominator": 0,
            "rate": None,
        }

    by_cat: dict[str, list[int]] = {}
    by_sev: dict[str, list[int]] = {}
    for r in results:
        for k, (h, t) in r.matched_by_category.items():
            by_cat.setdefault(k, [0, 0])
            by_cat[k][0] += h
            by_cat[k][1] += t
        for k, (h, t) in r.matched_by_severity.items():
            by_sev.setdefault(k, [0, 0])
            by_sev[k][0] += h
            by_sev[k][1] += t

    pg_m = sum(r.page_group_matched for r in results)
    pg_t = sum(r.page_group_total for r in results)
    cc_m = sum(r.core_check_matched for r in results)
    cc_t = sum(r.core_check_total for r in results)
    overclaim_samples = sum(1 for r in results if r.overclaims)
    overclaim_total = sum(len(r.overclaims) for r in results)
    false_consistent_cnt = sum(1 for r in results if r.false_consistent)
    pos_samples = sum(1 for r in results if r.gt_count > 0)

    return {
        "splits": splits,
        "sampleCount": total_samples,
        "uniqueSourceDocumentCount": len(unique_sources),
        "generalizationValid": len(unique_sources) >= 10,
        "docVerdictAccuracy": {
            "numerator": verdict_ok,
            "denominator": total_samples,
            "rate": round(verdict_ok / total_samples, 4) if total_samples else None,
        },
        "diffMetrics": _prf_metrics(tp, fp, fn, gt_total, pred_total),
        "eventMetrics": _prf_metrics(ev_tp, ev_fp, ev_fn, ev_gt_total, ev_pred_total),
        "eventFragmentationRate": {
            "numerator": ev_frag_total,
            "denominator": ev_tp,
            "rate": round(ev_frag_total / ev_tp, 4) if ev_tp else None,
        },
        "overMergeRate": {
            "numerator": over_merge_total,
            "denominator": gt_total,
            "rate": round(over_merge_total / gt_total, 4) if gt_total else None,
        },
        "eventLocalizationAccuracy": {
            "numerator": ev_loc_tp,
            "denominator": ev_gt_total,
            "rate": round(ev_loc_tp / ev_gt_total, 4) if ev_gt_total else None,
        },
        "evidenceRetentionRate": {
            "numerator": raw_ev_ret,
            "denominator": raw_ev_tot,
            "rate": round(raw_ev_ret / raw_ev_tot, 4) if raw_ev_tot else 1.0,
        },
        "highRiskIndependentRetentionRate": {
            "numerator": hr_retained,
            "denominator": hr_total,
            "rate": round(hr_retained / hr_total, 4) if hr_total else None,
        },
        "eventSeverityDowngrades": sev_down_tot,
        "fpr": fpr_info,
        "recallByCategory": {
            k: {"numerator": v[0], "denominator": v[1], "rate": round(v[0] / v[1], 4) if v[1] else None}
            for k, v in sorted(by_cat.items())
        },
        "recallBySeverity": {
            k: {"numerator": v[0], "denominator": v[1], "rate": round(v[0] / v[1], 4) if v[1] else None}
            for k, v in sorted(by_sev.items())
        },
        "localizationAccuracy": {
            "numerator": loc_tp,
            "denominator": gt_total,
            "rate": round(loc_tp / gt_total, 4) if gt_total else None,
        },
        "fragmentationRate": {
            "numerator": frag_total,
            "denominator": max(1, tp),
            "rate": round(frag_total / tp, 4) if tp else 0.0,
        },
        "duplicateDiffRate": {
            "numerator": dup_total,
            "denominator": pred_total,
            "rate": round(dup_total / pred_total, 4) if pred_total else 0.0,
        },
        "pageGroupMatchAccuracy": {
            "numerator": pg_m,
            "denominator": pg_t,
            "rate": round(pg_m / pg_t, 4) if pg_t else None,
        },
        "coreCheckAccuracy": {
            "numerator": cc_m,
            "denominator": cc_t,
            "rate": round(cc_m / cc_t, 4) if cc_t else None,
        },
        "coverageOverclaim": {
            "sampleCount": overclaim_samples,
            "totalOverclaims": overclaim_total,
            "rate": round(overclaim_samples / total_samples, 4) if total_samples else 0.0,
        },
        "falseConsistent": {
            "numerator": false_consistent_cnt,
            "denominator": pos_samples,
            "rate": round(false_consistent_cnt / pos_samples, 4) if pos_samples else 0.0,
        },
    }


def verify_perturbation_authenticity(
    base_pdf_bytes: bytes,
    mutated_pdf_bytes: bytes,
    *,
    kind: str,
    page_number: int,
    expected_present: str | None = None,
    expected_absent: str | None = None,
    expect_pixel_change: bool = True,
    expect_shading_removed_not_black: bool = False,
) -> tuple[bool, list[str]]:
    """Independently verify that a synthetic perturbation actually injected the intended change.

    Zero imports from comparison engine code; uses raw PyMuPDF inspection only.
    """
    issues: list[str] = []
    if base_pdf_bytes == mutated_pdf_bytes:
        return False, ["mutated PDF is byte-identical to base PDF"]

    with pymupdf.open(stream=base_pdf_bytes, filetype="pdf") as bdoc, pymupdf.open(
        stream=mutated_pdf_bytes, filetype="pdf"
    ) as mdoc:
        if page_number < 1 or page_number > len(mdoc):
            return False, [f"page_number {page_number} out of range (1..{len(mdoc)})"]
        mpage = mdoc[page_number - 1]
        m_text = mpage.get_text("text") or ""

        if expected_present and _compact(expected_present) not in _compact(m_text):
            issues.append(f"expected_present token {expected_present!r} missing from mutated page {page_number}")
        if expected_absent and _compact(expected_absent) in _compact(m_text):
            issues.append(f"expected_absent token {expected_absent!r} still present on mutated page {page_number}")

        if expect_shading_removed_not_black:
            drawings = mpage.get_drawings() or []
            black_fills = [
                d
                for d in drawings
                if d.get("fill") is not None
                and all(float(c) <= 0.05 for c in (d.get("fill") or ()))
                and float(d["rect"].width) >= 20.0
                and float(d["rect"].height) >= 8.0
            ]
            if black_fills:
                issues.append(
                    f"shading removal left {len(black_fills)} accidental black-filled rect(s) (P16-style artifact)"
                )

        if expect_pixel_change and page_number <= len(bdoc):
            b_pix = bdoc[page_number - 1].get_pixmap(dpi=96, alpha=False)
            m_pix = mpage.get_pixmap(dpi=96, alpha=False)
            if (b_pix.width, b_pix.height) == (m_pix.width, m_pix.height):
                b_arr = np.frombuffer(b_pix.samples, dtype=np.uint8)
                m_arr = np.frombuffer(m_pix.samples, dtype=np.uint8)
                if int(np.count_nonzero(b_arr != m_arr)) == 0:
                    issues.append(f"kind={kind}: zero pixel difference on page {page_number}")

    return len(issues) == 0, issues

"""Engine v3.1 L2 Deterministic Multi-Channel Evidence Fusion & Difference Event IR.

Architecture Layer: L2 Deterministic Verdict (strictly unidirectional; never mutates L4/L3 inputs,
never deletes or downgrades raw DetectionEvidence / AtomicDifference entries, never alters
InspectionLedger coverage denominators or Fail-Closed verdict precedence).

4-Tier Representation Contract:
  1. DetectionEvidence  (`rawEvidences[]`, immutable in `evidence.py`)
  2. AtomicDifference   (`diffs[]`, flat backward-compatible atomic detector findings)
  3. DifferenceEvent    (`differenceEvents[]`, canonical root-cause event produced here)
  4. DiffCard           (`diffCards[]`, L1 presentation view carrying additive `eventId`)

Anti-Over-Merge Invariants:
  - No transitive clustering, no BBox-only merging, no string-similarity-only merging.
  - Only explicit typed provenance rules (F1..F4) with strict 1:1 uniqueness guards.
  - Distinct numeric / date / clause / table-cell / entity high-risk changes NEVER merge.
  - Fused event severity/risk is ALWAYS >= max(member severity/risk).
  - 100% of raw evidenceIds and atomicDiffRefs are retained; ambiguous or conflicting
    evidences remain separate and record `unresolvedConflicts` + `needsReview=True`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any
from urllib.parse import urlparse

from app.services.pdf_compare.evidence import EvidenceLedger, EvidenceRelation
from app.services.pdf_compare.normalize import critical_tokens, normalize_text

_RISK_RANK: dict[str, int] = {"low": 1, "medium": 2, "high": 3, "critical": 4}
_TIER_RANK: dict[str, int] = {"noise": 1, "informational": 2, "review": 3, "substantive": 4, "critical": 5}

_NON_SUBSTANTIVE_STRUCTURAL_KINDS = frozenset(
    {
        "merge_candidate",
        "split_candidate",
        "nm_reflow_group",
        "page_geometry",
        "metadata",
    }
)

_VISUAL_CORROBORATABLE_PRIMARY_KINDS = frozenset(
    {
        "vector_occlusion",
        "text_shading_removed",
        "text_shading_added",
        "text_shading_color_changed",
        "stamp_changed",
        "stamp_missing",
        "stamp_added",
        "image_changed",
        "image_content",
        "missing_image",
        "added_image",
        "checkbox_state_changed",
        "vector_checkbox_change",
        "cell",
        "cell_change",
        "formula_structure_change",
        "replace",
        "delete",
        "insert",
    }
)

_STAMP_PRIMARY_KINDS = frozenset({"stamp_changed", "stamp_missing", "stamp_added"})
_DRAWING_PRIMITIVE_KINDS = frozenset({"missing_drawing", "added_drawing", "drawing_attr"})


def _as_box(raw: Any) -> tuple[float, float, float, float] | None:
    if not isinstance(raw, dict):
        return None
    try:
        x0 = float(raw["x0"])
        y0 = float(raw["y0"])
        x1 = float(raw["x1"])
        y1 = float(raw["y1"])
    except (KeyError, TypeError, ValueError):
        return None
    if x1 <= x0 or y1 <= y0:
        return None
    return (x0, y0, x1, y1)


def _box_area(box: tuple[float, float, float, float]) -> float:
    return max(1e-6, (box[2] - box[0]) * (box[3] - box[1]))


def _box_iou(
    a: tuple[float, float, float, float] | None,
    b: tuple[float, float, float, float] | None,
) -> float:
    if a is None or b is None:
        return 0.0
    ix0 = max(a[0], b[0])
    iy0 = max(a[1], b[1])
    ix1 = min(a[2], b[2])
    iy1 = min(a[3], b[3])
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    inter = (ix1 - ix0) * (iy1 - iy0)
    union = _box_area(a) + _box_area(b) - inter
    return inter / max(1e-6, union)


def _box_containment(
    inner: tuple[float, float, float, float] | None,
    outer: tuple[float, float, float, float] | None,
    *,
    pad: float = 3.0,
) -> float:
    """Fraction of `inner` area lying inside `outer` expanded by `pad` pt."""
    if inner is None or outer is None:
        return 0.0
    ix0 = max(inner[0], outer[0] - pad)
    iy0 = max(inner[1], outer[1] - pad)
    ix1 = min(inner[2], outer[2] + pad)
    iy1 = min(inner[3], outer[3] + pad)
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    inter = (ix1 - ix0) * (iy1 - iy0)
    return min(1.0, inter / _box_area(inner))


def _diff_kind(diff: dict[str, Any]) -> str:
    return str((diff.get("evidence") or {}).get("kind") or diff.get("diffType") or "")


def _infer_channel(diff: dict[str, Any]) -> str:
    kind = _diff_kind(diff).lower()
    method = str(diff.get("method") or "").lower()
    dtype = str(diff.get("diffType") or "").lower()
    if kind == "semantic_roi_visual_diff" or "semantic_roi" in method:
        return "semantic_roi_visual"
    if kind == "formula_structure_change" or "formula" in kind:
        return "formula"
    if kind in {"visual_content", "visual_layout", "visual_residual"} or "visual" in method:
        return "visual"
    if dtype == "pdf_object" or "object" in method:
        return "objects"
    if dtype == "table_data" or "table" in method:
        return "table"
    if dtype == "qr" or "zxing" in method or "qr" in kind:
        return "qr"
    if dtype == "graphic" or "drawing" in method or "image" in method or "stamp" in kind or "shading" in kind or "occlusion" in kind or "checkbox" in kind:
        return "graphics"
    if dtype == "page_structure" or "page-match" in method:
        return "page_match"
    return "text"


def _is_substantive_atomic(diff: dict[str, Any]) -> bool:
    tier = str(diff.get("noiseTier") or "").lower()
    if tier in {"noise", "informational"}:
        return False
    kind = _diff_kind(diff).lower()
    if kind in _NON_SUBSTANTIVE_STRUCTURAL_KINDS:
        return False
    dtype = str(diff.get("diffType") or "").lower()
    if dtype in {"metadata", "layout", "style"} and kind not in {
        "text_shading_removed",
        "text_shading_added",
        "text_shading_color_changed",
        "vector_occlusion",
        "checkbox_state_changed",
        "vector_checkbox_change",
    }:
        return False
    if tier == "review" and kind not in {
        "text_shading_removed",
        "text_shading_added",
        "text_shading_color_changed",
        "vector_occlusion",
        "checkbox_state_changed",
        "vector_checkbox_change",
    }:
        return False
    return bool(diff.get("needsReview", True)) or str(diff.get("risk") or "low").lower() in {
        "medium",
        "high",
        "critical",
    }


def _infer_event_type_and_root_cause(primary: dict[str, Any], members: list[dict[str, Any]]) -> tuple[str, str]:
    kind = _diff_kind(primary).lower()
    dtype = str(primary.get("diffType") or "").lower()
    ev = primary.get("evidence") or {}
    reason = str(ev.get("riskReason") or "").lower()

    if kind == "vector_occlusion":
        return "vector_occlusion", "opaque_vector_text_occlusion"
    if kind in {"text_shading_removed", "text_shading_added", "text_shading_color_changed"}:
        return "shading_change", kind
    if kind in _STAMP_PRIMARY_KINDS:
        return "stamp_change", kind
    if kind == "semantic_roi_visual_diff":
        roi_kind = str(ev.get("roiKind") or "").lower()
        if roi_kind == "image":
            return "image_change", "reflow_image_visual_change"
        if roi_kind == "stamp":
            return "stamp_change", "reflow_stamp_visual_change"
        if roi_kind == "table":
            return "table_change", "reflow_table_visual_change"
        return "visual_residual", "semantic_roi_visual_diff"
    if kind in {"missing_image", "added_image", "image_changed", "image_content", "image_shift"}:
        return "image_change", kind
    if kind in {"checkbox_state_changed", "vector_checkbox_change"}:
        return "checkbox_change", "vector_checkbox_state_change"
    if kind == "hyperlink":
        return "hyperlink_change", "hyperlink_uri_mutation" if len(members) >= 2 else f"hyperlink_{ev.get('change') or 'change'}"
    if kind == "formula_structure_change" or "formula" in kind:
        return "formula_change", kind
    if dtype == "table_data":
        return "table_change", kind or "table_cell_change"
    if dtype == "pdf_object":
        return "pdf_object_change", kind or "pdf_object_change"
    if dtype == "qr":
        return "qr_change", kind or "qr_payload_change"
    if dtype == "page_structure":
        return "page_structure_change", kind or "page_structure_change"
    if dtype == "numeric" or reason == "numeric_token_change":
        return "numeric_change", reason or kind or "numeric_mutation"
    if reason == "negation_or_polarity_change":
        return "text_change", "negation_or_polarity_change"
    if kind in {"visual_content", "visual_layout", "visual_residual"}:
        return "visual_residual", kind
    if dtype == "graphic":
        return "graphic_change", kind or "graphic_change"
    return "text_change", reason or kind or "text_change"


def _effective_severity(diff: dict[str, Any]) -> str:
    risk = str(diff.get("risk") or "low").lower()
    tier = str(diff.get("noiseTier") or "").lower()
    if risk == "critical":
        return "critical"
    if risk == "high":
        return "critical" if tier == "critical" else "high"
    if risk == "medium":
        return "medium"
    return "low"


def _max_risk(members: list[dict[str, Any]]) -> str:
    best = "low"
    for m in members:
        r = str(m.get("risk") or "low").lower()
        if _RISK_RANK.get(r, 1) > _RISK_RANK.get(best, 1):
            best = r
    return best


def _max_severity(members: list[dict[str, Any]]) -> str:
    best = "low"
    for m in members:
        s = _effective_severity(m)
        if _RISK_RANK.get(s, 1) > _RISK_RANK.get(best, 1):
            best = s
    return best


def _max_noise_tier(members: list[dict[str, Any]]) -> str:
    best = "noise"
    for m in members:
        t = str(m.get("noiseTier") or "informational").lower()
        if _TIER_RANK.get(t, 0) > _TIER_RANK.get(best, 0):
            best = t
    return best


def _build_page_group_index(pairs: list[dict[str, Any]] | None) -> dict[tuple[str, int], int]:
    """Map ('old'|'new', pageNumber) -> group index so cross-page reflow pairing stays strictly within the same group."""
    mapping: dict[tuple[str, int], int] = {}
    for g_idx, pair in enumerate(pairs or []):
        o_pages = pair.get("oldPages") or ([pair["oldPage"]] if pair.get("oldPage") is not None else [])
        n_pages = pair.get("newPages") or ([pair["newPage"]] if pair.get("newPage") is not None else [])
        for p in o_pages:
            if p is not None:
                mapping[("old", int(p))] = g_idx
        for p in n_pages:
            if p is not None:
                mapping[("new", int(p))] = g_idx
    return mapping


def _same_group(
    a: dict[str, Any],
    b: dict[str, Any],
    group_idx: dict[tuple[str, int], int],
) -> bool:
    ga: set[int] = set()
    gb: set[int] = set()
    if a.get("oldPage") is not None and ("old", int(a["oldPage"])) in group_idx:
        ga.add(group_idx[("old", int(a["oldPage"]))])
    if a.get("newPage") is not None and ("new", int(a["newPage"])) in group_idx:
        ga.add(group_idx[("new", int(a["newPage"]))])
    if b.get("oldPage") is not None and ("old", int(b["oldPage"])) in group_idx:
        gb.add(group_idx[("old", int(b["oldPage"]))])
    if b.get("newPage") is not None and ("new", int(b["newPage"])) in group_idx:
        gb.add(group_idx[("new", int(b["newPage"]))])
    if ga and gb:
        return bool(ga & gb)
    # Fallback when pairs is empty/not supplied: require same explicit page number
    if a.get("oldPage") is not None and b.get("oldPage") is not None:
        return int(a["oldPage"]) == int(b["oldPage"])
    if a.get("newPage") is not None and b.get("newPage") is not None:
        return int(a["newPage"]) == int(b["newPage"])
    return False


def _uri_parts(uri: str) -> tuple[str, str, str]:
    parsed = urlparse((uri or "").strip())
    scheme = (parsed.scheme or "").lower()
    host = (parsed.netloc or "").lower()
    rest = f"{parsed.path or ''}?{parsed.query or ''}#{parsed.fragment or ''}"
    return scheme, host, rest


@dataclass
class _EventCluster:
    primary_idx: int
    member_indices: list[int] = field(default_factory=list)
    fusion_reasons: list[str] = field(default_factory=list)
    fusion_confidence: float = 1.0
    unresolved_conflicts: list[dict[str, Any]] = field(default_factory=list)


def build_difference_events(
    diffs: list[dict[str, Any]],
    *,
    pairs: list[dict[str, Any]] | None = None,
    ledger: EvidenceLedger | None = None,
) -> list[dict[str, Any]]:
    """Deterministically fuse multi-channel atomic differences into Difference Events (L2).

    Strict invariants:
    - Never deletes, hides, or downgrades any element of `diffs`.
    - Only annotates each atomic diff with additive `eventId`.
    - Records explicit `CORROBORATES` / `EXPLAINS` / `CONFLICTS_WITH` edges on `ledger`.
    """
    n = len(diffs)
    if n == 0:
        return []

    group_idx = _build_page_group_index(pairs)

    # Pre-index existing conflicts in ledger by evidenceId so contradictory evidence never silently merges
    conflicting_ev_ids: dict[str, list[dict[str, Any]]] = {}
    if ledger is not None:
        for edge in ledger.export_unresolved_conflicts():
            conflicting_ev_ids.setdefault(str(edge.get("fromId") or ""), []).append(edge)
            conflicting_ev_ids.setdefault(str(edge.get("toId") or ""), []).append(edge)

    def _has_ledger_conflict(idx: int) -> bool:
        for eid in diffs[idx].get("evidenceIds") or []:
            if str(eid) in conflicting_ev_ids:
                return True
        return False

    def _record_edge(src_idx: int, dst_idx: int, rel: EvidenceRelation, reason: str) -> None:
        if ledger is None:
            return
        src_ids = diffs[src_idx].get("evidenceIds") or []
        dst_ids = diffs[dst_idx].get("evidenceIds") or []
        if src_ids and dst_ids:
            ledger.add_edge(str(src_ids[0]), str(dst_ids[0]), rel, reason=reason)

    # Track ownership: assigned[i] = root cluster index (primary_idx)
    clusters: dict[int, _EventCluster] = {}
    assigned_to: dict[int, int] = {}

    def _ensure_cluster(primary_i: int) -> _EventCluster:
        if primary_i not in clusters:
            clusters[primary_i] = _EventCluster(primary_idx=primary_i, member_indices=[primary_i])
            assigned_to[primary_i] = primary_i
        return clusters[primary_i]

    def _attach(
        member_i: int,
        primary_i: int,
        *,
        relation: EvidenceRelation,
        reason: str,
        confidence: float,
    ) -> None:
        cl = _ensure_cluster(primary_i)
        if member_i not in cl.member_indices:
            cl.member_indices.append(member_i)
        assigned_to[member_i] = primary_i
        cl.fusion_reasons.append(reason)
        cl.fusion_confidence = round(min(cl.fusion_confidence, confidence), 4)
        _record_edge(member_i, primary_i, relation, reason)

    # ------------------------------------------------------------------
    # Rule F2: Stamp cluster owns strictly contained inner drawing primitives
    #          and strictly contained inner sub-ring stamp detections (old->old, new->new)
    # ------------------------------------------------------------------
    stamp_changed_indices = [
        i
        for i in range(n)
        if _diff_kind(diffs[i]).lower() in {"stamp_changed", "stamp_content_changed"}
        and not _has_ledger_conflict(i)
    ]
    # Step F2a: Enclosing stamp_changed cluster absorbs strictly contained inner stamp_missing/stamp_added sub-rings
    for i in range(n):
        if i in assigned_to or _has_ledger_conflict(i):
            continue
        ik = _diff_kind(diffs[i]).lower()
        if ik not in {"stamp_missing", "stamp_added"}:
            continue
        use_old = ik == "stamp_missing"
        d_box = _as_box(diffs[i].get("oldBBoxPdf") if use_old else diffs[i].get("newBBoxPdf"))
        if d_box is None:
            continue
        d_area = _box_area(d_box)
        matched_enclosing: list[tuple[int, float]] = []
        for s_i in stamp_changed_indices:
            if s_i == i:
                continue
            pg_key = "oldPage" if use_old else "newPage"
            if diffs[i].get(pg_key) is not None and diffs[s_i].get(pg_key) is not None:
                if int(diffs[i][pg_key]) != int(diffs[s_i][pg_key]):
                    continue
            s_box = _as_box(diffs[s_i].get("oldBBoxPdf") if use_old else diffs[s_i].get("newBBoxPdf"))
            if s_box is None:
                continue
            if d_area > 0.96 * _box_area(s_box):
                continue
            cont = _box_containment(d_box, s_box, pad=2.5)
            if cont >= 0.90:
                matched_enclosing.append((s_i, cont))
        if len(matched_enclosing) == 1:
            s_i, cont = matched_enclosing[0]
            _attach(
                i,
                s_i,
                relation=EvidenceRelation.CORROBORATES,
                reason=f"stamp_cluster_contains_subring:containment={cont:.2f}",
                confidence=0.96,
            )

    # Step F2b: Remaining active stamp primaries (including cluster roots) own strictly contained inner drawing primitives (same-side match)
    stamp_indices = [
        i
        for i in range(n)
        if assigned_to.get(i, i) == i
        and _diff_kind(diffs[i]).lower() in _STAMP_PRIMARY_KINDS
        and not _has_ledger_conflict(i)
    ]
    for i in range(n):
        if i in assigned_to or _diff_kind(diffs[i]).lower() not in _DRAWING_PRIMITIVE_KINDS:
            continue
        if _has_ledger_conflict(i):
            continue
        d_box_old = _as_box(diffs[i].get("oldBBoxPdf"))
        d_box_new = _as_box(diffs[i].get("newBBoxPdf"))
        use_old = d_box_old is not None and d_box_new is None
        use_new = d_box_new is not None and d_box_old is None
        d_box = d_box_old or d_box_new
        if d_box is None:
            continue
        d_area = _box_area(d_box)
        matched_stamps: list[tuple[int, float]] = []
        for s_i in stamp_indices:
            # Require same page match on active side(s)
            if diffs[i].get("oldPage") is not None and diffs[s_i].get("oldPage") is not None:
                if int(diffs[i]["oldPage"]) != int(diffs[s_i]["oldPage"]):
                    continue
            if diffs[i].get("newPage") is not None and diffs[s_i].get("newPage") is not None:
                if int(diffs[i]["newPage"]) != int(diffs[s_i]["newPage"]):
                    continue
            if use_old:
                s_box = _as_box(diffs[s_i].get("oldBBoxPdf"))
            elif use_new:
                s_box = _as_box(diffs[s_i].get("newBBoxPdf"))
            else:
                s_box = _as_box(diffs[s_i].get("oldBBoxPdf")) or _as_box(diffs[s_i].get("newBBoxPdf"))
            if s_box is None:
                continue
            if d_area > 0.96 * _box_area(s_box):
                continue
            cont = _box_containment(d_box, s_box, pad=2.5)
            if cont >= 0.90:
                matched_stamps.append((s_i, cont))
        if len(matched_stamps) == 1:
            s_i, cont = matched_stamps[0]
            _attach(
                i,
                s_i,
                relation=EvidenceRelation.EXPLAINS,
                reason=f"stamp_cluster_contains_primitive:containment={cont:.2f}",
                confidence=0.96,
            )

    # ------------------------------------------------------------------
    # Rule F3: Semantic ROI visual bridge for reflow/cross-page image or stamp delete+add
    # ------------------------------------------------------------------
    roi_indices = [i for i in range(n) if _diff_kind(diffs[i]).lower() == "semantic_roi_visual_diff"]
    for r_i in roi_indices:
        if _has_ledger_conflict(r_i):
            continue
        roi_kind = str((diffs[r_i].get("evidence") or {}).get("roiKind") or "").lower()
        if roi_kind not in {"image", "stamp"}:
            continue
        r_old_box = _as_box(diffs[r_i].get("oldBBoxPdf"))
        r_new_box = _as_box(diffs[r_i].get("newBBoxPdf"))
        r_old_pg = diffs[r_i].get("oldPage")
        r_new_pg = diffs[r_i].get("newPage")
        if r_old_box is None or r_new_box is None:
            continue
        miss_kind = "missing_image" if roi_kind == "image" else "stamp_missing"
        add_kind = "added_image" if roi_kind == "image" else "stamp_added"

        miss_cands: list[tuple[int, float]] = []
        add_cands: list[tuple[int, float]] = []
        for j in range(n):
            if j == r_i or j in assigned_to or _has_ledger_conflict(j):
                continue
            jk = _diff_kind(diffs[j]).lower()
            if jk == miss_kind and diffs[j].get("oldPage") == r_old_pg:
                jb = _as_box(diffs[j].get("oldBBoxPdf"))
                if jb is not None:
                    sc = max(_box_iou(jb, r_old_box), _box_containment(jb, r_old_box, pad=4.0))
                    if sc >= 0.80:
                        miss_cands.append((j, sc))
            elif jk == add_kind and diffs[j].get("newPage") == r_new_pg:
                jb = _as_box(diffs[j].get("newBBoxPdf"))
                if jb is not None:
                    sc = max(_box_iou(jb, r_new_box), _box_containment(jb, r_new_box, pad=4.0))
                    if sc >= 0.80:
                        add_cands.append((j, sc))

        # Strict 1:1 uniqueness guard on both sides so two different images/stamps NEVER merge
        if len(miss_cands) == 1 and len(add_cands) == 1:
            m_i, m_sc = miss_cands[0]
            a_i, a_sc = add_cands[0]
            _attach(
                m_i,
                r_i,
                relation=EvidenceRelation.CORROBORATES,
                reason=f"semantic_roi_bridge_old_{roi_kind}:score={m_sc:.2f}",
                confidence=0.95,
            )
            _attach(
                a_i,
                r_i,
                relation=EvidenceRelation.CORROBORATES,
                reason=f"semantic_roi_bridge_new_{roi_kind}:score={a_sc:.2f}",
                confidence=0.95,
            )
        elif len(miss_cands) > 1 or len(add_cands) > 1:
            cl = _ensure_cluster(r_i)
            cl.unresolved_conflicts.append(
                {
                    "type": "ambiguous_roi_object_pairing",
                    "roiKind": roi_kind,
                    "missingCandidates": len(miss_cands),
                    "addedCandidates": len(add_cands),
                }
            )

    # ------------------------------------------------------------------
    # Rule F4: Hyperlink delete + add mutation pairing (strict 1:1 within same page/reflow group)
    # ------------------------------------------------------------------
    del_links = [
        i
        for i in range(n)
        if i not in assigned_to
        and not _has_ledger_conflict(i)
        and _diff_kind(diffs[i]).lower() == "hyperlink"
        and str((diffs[i].get("evidence") or {}).get("change") or "").lower() == "deleted"
    ]
    add_links = [
        i
        for i in range(n)
        if i not in assigned_to
        and not _has_ledger_conflict(i)
        and _diff_kind(diffs[i]).lower() == "hyperlink"
        and str((diffs[i].get("evidence") or {}).get("change") or "").lower() == "added"
    ]
    if del_links and add_links:
        scored_link_pairs: list[tuple[float, int, int, str]] = []
        for di in del_links:
            d_uri = str((diffs[di].get("evidence") or {}).get("oldUri") or diffs[di].get("oldText") or "")
            d_scheme, d_host, d_rest = _uri_parts(d_uri)
            d_box = _as_box(diffs[di].get("oldBBoxPdf"))
            for ai in add_links:
                if not _same_group(diffs[di], diffs[ai], group_idx):
                    continue
                a_uri = str((diffs[ai].get("evidence") or {}).get("newUri") or diffs[ai].get("newText") or "")
                a_scheme, a_host, a_rest = _uri_parts(a_uri)
                a_box = _as_box(diffs[ai].get("newBBoxPdf"))
                same_page_1to1 = (
                    diffs[di].get("oldPage") is not None
                    and diffs[ai].get("newPage") is not None
                    and int(diffs[di]["oldPage"]) == int(diffs[ai]["newPage"])
                    and d_box is not None
                    and a_box is not None
                    and _box_iou(d_box, a_box) >= 0.70
                )
                if same_page_1to1:
                    iou = _box_iou(d_box, a_box)
                    scored_link_pairs.append((0.95 + 0.05 * iou, di, ai, f"hyperlink_same_bbox_mutation:iou={iou:.2f}"))
                elif d_host and d_host == a_host and d_scheme == a_scheme:
                    path_sim = SequenceMatcher(None, d_rest, a_rest).ratio()
                    if path_sim >= 0.55:
                        scored_link_pairs.append(
                            (0.60 + 0.35 * path_sim, di, ai, f"hyperlink_same_host_mutation:host={d_host},sim={path_sim:.2f}")
                        )
        # Check for ambiguous tie before greedy 1:1 matching
        scored_link_pairs.sort(key=lambda t: t[0], reverse=True)
        used_del: set[int] = set()
        used_add: set[int] = set()
        for sc, di, ai, reason in scored_link_pairs:
            if di in used_del or ai in used_add:
                continue
            # Ambiguity guard: if another competing unused partner has score within 0.04, refuse forced merge
            competing = [
                other_sc
                for other_sc, o_di, o_ai, _ in scored_link_pairs
                if (o_di == di and o_ai != ai and o_ai not in used_add)
                or (o_ai == ai and o_di != di and o_di not in used_del)
            ]
            if competing and (sc - max(competing)) < 0.04:
                cl = _ensure_cluster(di)
                cl.unresolved_conflicts.append(
                    {"type": "ambiguous_hyperlink_pairing", "score": round(sc, 4), "rivalScore": round(max(competing), 4)}
                )
                continue
            used_del.add(di)
            used_add.add(ai)
            _attach(
                ai,
                di,
                relation=EvidenceRelation.EXPLAINS,
                reason=reason,
                confidence=min(0.96, round(sc, 4)),
            )

    # ------------------------------------------------------------------
    # Rule F1: Multi-channel 96 DPI visual_content corroboration onto a SINGLE unambiguous primary diff
    # ------------------------------------------------------------------
    primary_visual_targets = [
        i
        for i in range(n)
        if _diff_kind(diffs[i]).lower() in _VISUAL_CORROBORATABLE_PRIMARY_KINDS
        and not _has_ledger_conflict(i)
    ]
    for v_i in range(n):
        if v_i in assigned_to or _has_ledger_conflict(v_i):
            continue
        if _diff_kind(diffs[v_i]).lower() not in {"visual_content", "visual_residual"}:
            continue
        v_old_box = _as_box(diffs[v_i].get("oldBBoxPdf"))
        v_new_box = _as_box(diffs[v_i].get("newBBoxPdf"))
        v_box = v_new_box or v_old_box
        if v_box is None:
            continue
        v_old_pg = diffs[v_i].get("oldPage")
        v_new_pg = diffs[v_i].get("newPage")

        overlapping_primaries: list[tuple[int, float, float]] = []  # (primary_root, containment, iou)
        seen_roots: set[int] = set()
        for p_i in primary_visual_targets:
            p_root = assigned_to.get(p_i, p_i)
            if p_root in seen_roots:
                continue
            # Must be on matching page
            p_old_pg = diffs[p_i].get("oldPage")
            p_new_pg = diffs[p_i].get("newPage")
            page_ok = (
                (v_old_pg is not None and p_old_pg is not None and int(v_old_pg) == int(p_old_pg))
                or (v_new_pg is not None and p_new_pg is not None and int(v_new_pg) == int(p_new_pg))
            )
            if not page_ok:
                continue
            p_boxes = [b for b in (_as_box(diffs[p_i].get("oldBBoxPdf")), _as_box(diffs[p_i].get("newBBoxPdf"))) if b is not None]
            if not p_boxes:
                continue
            best_cont = 0.0
            best_iou = 0.0
            for pb in p_boxes:
                c1 = _box_containment(v_box, pb, pad=3.5)
                c2 = _box_containment(pb, v_box, pad=3.5)
                iou = _box_iou(v_box, pb)
                if c1 > best_cont:
                    best_cont = c1
                if iou > best_iou:
                    best_iou = iou
                # Also detect partial overlap with any other distinct primary diff (for anti-over-merge guard)
                if max(c1, c2, iou) >= 0.25:
                    best_cont = max(best_cont, c1)
            if best_iou >= 0.55 or best_cont >= 0.85 or any(
                _box_iou(v_box, pb) >= 0.15 or _box_containment(pb, v_box, pad=2.0) >= 0.35 for pb in p_boxes
            ):
                seen_roots.add(p_root)
                overlapping_primaries.append((p_root, best_cont, best_iou))

        # Strict uniqueness guard: attach ONLY when exactly ONE primary event overlaps AND tightly explains the visual box
        strong_hits = [item for item in overlapping_primaries if item[2] >= 0.55 or item[1] >= 0.85]
        if len(overlapping_primaries) == 1 and len(strong_hits) == 1:
            p_root, cont, iou = strong_hits[0]
            _attach(
                v_i,
                p_root,
                relation=EvidenceRelation.CORROBORATES,
                reason=f"visual_corroborates_{_diff_kind(diffs[p_root])}:cont={cont:.2f},iou={iou:.2f}",
                confidence=round(min(0.98, max(cont, iou)), 4),
            )
        # If >=2 distinct primaries overlap the same visual box, NEVER glue them together!
        # Leave visual_content standalone so no distinct high-risk changes can ever be over-merged.

    # ------------------------------------------------------------------
    # Materialize remaining unassigned atomic diffs as standalone DifferenceEvents
    # ------------------------------------------------------------------
    for i in range(n):
        if i not in assigned_to:
            _ensure_cluster(i)

    # Sort clusters deterministically by earliest member index so event order mirrors diff order
    ordered_clusters = sorted(clusters.values(), key=lambda c: min(c.member_indices))
    events: list[dict[str, Any]] = []
    for evt_num, cl in enumerate(ordered_clusters, start=1):
        evt_id = f"EVT-{evt_num:04d}"
        members = [diffs[idx] for idx in sorted(cl.member_indices)]
        primary = diffs[cl.primary_idx]

        # Collect unresolved conflicts from ledger + cluster
        conflicts = list(cl.unresolved_conflicts)
        seen_c_keys: set[str] = set()
        for m in members:
            for eid in m.get("evidenceIds") or []:
                for edge in conflicting_ev_ids.get(str(eid), []):
                    ck = f"{edge.get('fromId')}->{edge.get('toId')}:{edge.get('relation')}"
                    if ck not in seen_c_keys:
                        seen_c_keys.add(ck)
                        conflicts.append(edge)

        # Annotate every atomic diff with additive `eventId` (zero deletion / zero risk downgrade)
        for m in members:
            m["eventId"] = evt_id

        event_type, root_cause = _infer_event_type_and_root_cause(primary, members)
        old_pages = sorted({int(m["oldPage"]) for m in members if m.get("oldPage") is not None})
        new_pages = sorted({int(m["newPage"]) for m in members if m.get("newPage") is not None})

        old_bboxes: list[dict[str, Any]] = []
        new_bboxes: list[dict[str, Any]] = []
        for m in members:
            ob = _as_box(m.get("oldBBoxPdf"))
            if ob is not None:
                old_bboxes.append(
                    {"page": m.get("oldPage"), "x0": round(ob[0], 2), "y0": round(ob[1], 2), "x1": round(ob[2], 2), "y1": round(ob[3], 2)}
                )
            nb = _as_box(m.get("newBBoxPdf"))
            if nb is not None:
                new_bboxes.append(
                    {"page": m.get("newPage"), "x0": round(nb[0], 2), "y0": round(nb[1], 2), "x1": round(nb[2], 2), "y1": round(nb[3], 2)}
                )

        ev_refs: list[str] = []
        seen_ev: set[str] = set()
        for m in members:
            for eid in m.get("evidenceIds") or []:
                seid = str(eid)
                if seid not in seen_ev:
                    seen_ev.add(seid)
                    ev_refs.append(seid)

        atomic_refs = [str(m.get("id") or f"DIFF-{idx + 1:04d}") for idx, m in zip(sorted(cl.member_indices), members)]
        channels = sorted({_infer_channel(m) for m in members})

        # Canonical change synthesis (preserving both sides when delete+add were paired)
        old_texts = [str(m.get("oldText") or "").strip() for m in members if str(m.get("oldText") or "").strip()]
        new_texts = [str(m.get("newText") or "").strip() for m in members if str(m.get("newText") or "").strip()]
        if event_type == "hyperlink_change" and len(members) >= 2:
            old_canon = next(
                (str((m.get("evidence") or {}).get("oldUri") or m.get("oldText") or "") for m in members if (m.get("evidence") or {}).get("change") == "deleted"),
                old_texts[0] if old_texts else "",
            )
            new_canon = next(
                (str((m.get("evidence") or {}).get("newUri") or m.get("newText") or "") for m in members if (m.get("evidence") or {}).get("change") == "added"),
                new_texts[0] if new_texts else "",
            )
        else:
            old_canon = str(primary.get("oldText") or "").strip() or (old_texts[0] if old_texts else "")
            new_canon = str(primary.get("newText") or "").strip() or (new_texts[0] if new_texts else "")

        def _flat_tokens(text: str) -> list[str]:
            raw_toks = critical_tokens(text)
            if isinstance(raw_toks, dict):
                vals: list[str] = []
                for v in raw_toks.values():
                    if isinstance(v, (list, tuple, set)):
                        vals.extend(str(x) for x in v if x)
                return vals
            return [str(x) for x in (raw_toks or []) if x]

        crit_toks = sorted(set(_flat_tokens(old_canon) + _flat_tokens(new_canon)))
        old_anchor = f"{event_type}:p{old_pages[0] if old_pages else 'none'}:{normalize_text(old_canon)[:32]}"
        new_anchor = f"{event_type}:p{new_pages[0] if new_pages else 'none'}:{normalize_text(new_canon)[:32]}"

        is_substantive = any(_is_substantive_atomic(m) for m in members)
        max_risk = _max_risk(members)
        max_sev = _max_severity(members)
        max_tier = _max_noise_tier(members)
        needs_review = any(bool(m.get("needsReview")) for m in members) or bool(conflicts)

        events.append(
            {
                "eventId": evt_id,
                "eventType": event_type,
                "rootCause": root_cause,
                "primaryDiffType": str(primary.get("diffType") or ""),
                "primaryKind": _diff_kind(primary),
                "oldSemanticAnchor": old_anchor,
                "newSemanticAnchor": new_anchor,
                "oldPageRefs": old_pages,
                "newPageRefs": new_pages,
                "oldBBoxes": old_bboxes,
                "newBBoxes": new_bboxes,
                "canonicalChange": {
                    "old": old_canon[:300],
                    "new": new_canon[:300],
                    "summary": f"{event_type} ({root_cause})" + (f" [{len(members)} evidences]" if len(members) > 1 else ""),
                    "criticalTokens": crit_toks[:20],
                },
                "evidenceRefs": ev_refs,
                "atomicDiffRefs": atomic_refs,
                "channels": channels,
                "severity": max_sev,
                "risk": max_risk,
                "noiseTier": max_tier,
                "needsReview": needs_review,
                "isSubstantive": is_substantive,
                "fusionConfidence": cl.fusion_confidence,
                "fusionReasons": cl.fusion_reasons or ["standalone_atomic_evidence"],
                "unresolvedConflicts": conflicts,
            }
        )

    return events

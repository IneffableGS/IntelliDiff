"""Sentence-level Diff Cards (`diffCards[]`) & 5-tier Noise Stratification (`noiseTier`).

Purely additive view built on top of the flat `diffs[]` contract so `ignore_rules.py`,
`records.py`, and `gt-v1.0.0` remain 100% backward-compatible.
"""

from __future__ import annotations

import difflib
from typing import Any

from app.services.pdf_compare.normalize import strip_invisible_nonchars

_CRITICAL_KINDS = frozenset(
    {
        "header_change",
        "text_overlap_accident",
        "text_clipping_overflow",
        "stamp_missing",
        "stamp_added",
        "stamp_changed",
        "digital_signature",
        "font_encoding_cmap",
    }
)
_NOISE_REASONS = frozenset(
    {
        "page_number_footer",
        "margin_sidebar_chrome",
        "benign_font_family_mapping",
    }
)


def classify_noise_tier(diff: dict[str, Any]) -> str:
    """Assign deterministic 5-tier noise classification without altering `risk` or `verdict`."""
    ev = diff.get("evidence") or {}
    dtype = str(diff.get("diffType") or "")
    risk = str(diff.get("risk") or "low")
    kind = str(ev.get("kind") or "")
    reason = str(ev.get("riskReason") or ev.get("styleDegradation") or "")

    if risk == "high" and (
        dtype in {"numeric", "table_data", "qr", "graphic", "pdf_object"}
        or kind in _CRITICAL_KINDS
        or reason in {"negation_or_polarity_change", "checkbox_selection_change", "insurer_entity_change", "quoted_title_change", "emphasis_color_lost", "emphasis_bold_lost"}
    ):
        return "critical"
    if risk == "low" and (reason in _NOISE_REASONS or (dtype == "technical" and ev.get("informational"))):
        return "noise"
    if risk == "low" and bool(ev.get("informational")):
        return "informational"
    if risk == "high":
        return "substantive"
    if dtype == "page_structure" and kind in {"split_candidate", "merge_candidate", "nm_reflow_group"} and bool(ev.get("reflowVerified")):
        return "review"
    if dtype in {"business_content", "text", "table_data", "page_structure", "graphic", "pdf_object"} and risk == "medium":
        return "substantive"
    if bool(diff.get("needsReview")):
        return "review"
    return "informational"


def build_inline_ops(old_text: str, new_text: str) -> list[dict[str, str]]:
    """Produce Draftable/Word-style red-delete / green-insert inline operations for a card."""
    o = strip_invisible_nonchars(old_text or "")
    n = strip_invisible_nonchars(new_text or "")
    if not o and not n:
        return []
    if not o:
        return [{"op": "insert", "text": n}]
    if not n:
        return [{"op": "delete", "text": o}]
    sm = difflib.SequenceMatcher(None, o, n, autojunk=False)
    ops: list[dict[str, str]] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            ops.append({"op": "equal", "text": o[i1:i2]})
        elif tag == "delete":
            ops.append({"op": "delete", "text": o[i1:i2]})
        elif tag == "insert":
            ops.append({"op": "insert", "text": n[j1:j2]})
        elif tag == "replace":
            ops.append({"op": "delete", "text": o[i1:i2]})
            ops.append({"op": "insert", "text": n[j1:j2]})
    return ops


def build_diff_cards_and_tiers(diffs: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Tag each diff with `noiseTier` and `cardId`, returning grouped additive `diffCards[]` and breakdown."""
    breakdown: dict[str, int] = {
        "critical": 0,
        "substantive": 0,
        "review": 0,
        "informational": 0,
        "noise": 0,
    }
    tier_rank = {"critical": 5, "substantive": 4, "review": 3, "informational": 2, "noise": 1}

    # Group co-located same-page text/style diffs on the same clause into one unified revision card
    groups: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    group_order: list[tuple[Any, ...]] = []

    for diff in diffs:
        tier = classify_noise_tier(diff)
        diff["noiseTier"] = tier
        breakdown[tier] = breakdown.get(tier, 0) + 1

        dtype = str(diff.get("diffType") or "")
        if dtype in {"text", "numeric", "business_content", "technical"} and (diff.get("oldBBoxPdf") or diff.get("newBBoxPdf")):
            ref_box = diff.get("oldBBoxPdf") or diff.get("newBBoxPdf") or {}
            gkey: tuple[Any, ...] = (
                "clause",
                diff.get("oldPage"),
                diff.get("newPage"),
                round(float(ref_box.get("x0") or 0.0) / 4.0),
                round(float(ref_box.get("y0") or 0.0) / 4.0),
                round(float(ref_box.get("y1") or 0.0) / 4.0),
            )
        else:
            gkey = ("single", diff.get("id"))

        if gkey not in groups:
            groups[gkey] = []
            group_order.append(gkey)
        groups[gkey].append(diff)

    cards: list[dict[str, Any]] = []
    for idx, gkey in enumerate(group_order, start=1):
        members = groups[gkey]
        card_id = f"CARD-{idx:04d}"
        primary = max(members, key=lambda d: tier_rank.get(str(d.get("noiseTier") or "noise"), 0))
        for m in members:
            m["cardId"] = card_id
        card: dict[str, Any] = {
            "cardId": card_id,
            "diffIds": [str(m.get("id") or "") for m in members],
            "primaryDiffId": str(primary.get("id") or ""),
            "diffType": primary.get("diffType"),
            "risk": primary.get("risk"),
            "noiseTier": primary.get("noiseTier"),
            "needsReview": any(bool(m.get("needsReview")) for m in members),
            "oldPage": primary.get("oldPage"),
            "newPage": primary.get("newPage"),
            "oldText": primary.get("oldText") or "",
            "newText": primary.get("newText") or "",
            "oldBBox": primary.get("oldBBox"),
            "newBBox": primary.get("newBBox"),
            "oldCharBBoxes": primary.get("oldCharBBoxes") or [],
            "newCharBBoxes": primary.get("newCharBBoxes") or [],
            "inlineOps": build_inline_ops(str(primary.get("oldText") or ""), str(primary.get("newText") or "")),
            "memberCount": len(members),
        }
        cards.append(card)
    return cards, breakdown

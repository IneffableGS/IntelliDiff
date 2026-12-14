"""Deterministic print-template Layout Health Inspector (Phase 3 - Module D).

Zero-model, zero-rasterization geometry checks directly on PyMuPDF native coordinates, clip rects,
and font attributes:
1. Text Overlap / Collision (`text_overlap_accident`): excludes pseudo-bold, superscripts, and minor
   line-leading touch via core glyph-body rects.
2. Text Clipping / Cell or Margin Overflow (`text_clipping_overflow`): detects spans overflowing
   parent table cell bounds, page CropBox/MediaBox margins, or hard PDF clip rects.
3. Key Style Degradation (`emphasis_color_lost` / `emphasis_bold_lost` / `font_size_jump`):
   distinguishes benign cross-engine equivalent font-family swaps (low-noise) from high-risk loss
   of red risk warnings, exclusion-clause bolding, or sudden font-size jumps.
"""

from __future__ import annotations

import re
from typing import Any

from app.services.pdf_compare.normalize import font_key
from app.services.pdf_compare.text_diff import _make

# Cross-engine equivalent CJK / Latin font families (normal print-platform font mapping -> noise)
_FONT_FAMILY_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("song", ("simsun", "nsimsun", "stsong", "songtisc", "songti", "fzbss", "fzss", "notoserifsc", "sourcehanserif")),
    ("hei", ("simhei", "microsoftyahei", "msyh", "pingfangsc", "pingfang", "heiti", "notosanssc", "sourcehansans", "dengxian", "fzht")),
    ("kai", ("kaiti", "stkaiti", "simkai", "fzkai", "kaitisc")),
    ("fangsong", ("fangsong", "stfangsong", "fangsonggb2312", "fzfs")),
    ("sans_latin", ("arial", "helvetica", "helv", "calibri", "liberationSans", "dejavusans")),
    ("serif_latin", ("times", "timesnewroman", "georgia", "cambria", "liberationserif")),
)

_EXCLUSION_EMPHASIS_RE = re.compile(
    r"(?:责任免除|免除责任|不承担|重要提示|特别提示|风险提示|投保提示|特别约定|犹豫期|等待期|免责)"
)


def canonical_font_family(font_name: str) -> str:
    fk = font_key(font_name or "")
    if not fk:
        return ""
    for family, aliases in _FONT_FAMILY_GROUPS:
        if any(alias.lower() in fk for alias in aliases):
            return family
    return fk


def are_equivalent_font_families(old_fonts: list[str], new_fonts: list[str]) -> bool:
    if not old_fonts or not new_fonts:
        return False
    old_fams = {canonical_font_family(f) for f in old_fonts if f}
    new_fams = {canonical_font_family(f) for f in new_fonts if f}
    return bool(old_fams) and old_fams == new_fams


def _is_emphasis_red_hex(color_hex: str) -> bool:
    if not isinstance(color_hex, str) or len(color_hex) != 7 or not color_hex.startswith("#"):
        return False
    try:
        r = int(color_hex[1:3], 16)
        g = int(color_hex[3:5], 16)
        b = int(color_hex[5:7], 16)
        return (r - max(g, b)) >= 60
    except ValueError:
        return False


def _core_body_rect(bbox: list[float]) -> tuple[float, float, float, float]:
    """Shrink top/bottom by 18% to represent actual glyph body rather than loose ascender/descender box."""
    x0, y0, x1, y1 = float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])
    h = max(0.0, y1 - y0)
    pad = 0.18 * h
    return (x0, y0 + pad, x1, max(y0 + pad, y1 - pad))


def inspect_page_layout_health(page: dict[str, Any]) -> list[dict[str, Any]]:
    """Run deterministic single-page layout health checks (overlap & margin/cell overflow)."""
    findings: list[dict[str, Any]] = []
    pno = int(page.get("pageNumber") or 0)
    pw = float(page.get("width") or 0.0)
    ph = float(page.get("height") or 0.0)
    if pw <= 0 or ph <= 0:
        return findings

    # Precompute span geometry tuples once to avoid repeated dict/float/strip/rect math in pair loops
    # Tuple layout: (x0, y0, x1, y1, cx0, cy0, cx1, cy1, core_area, char_w, txt, flags, size, bkey, y_mid)
    span_recs: list[tuple[float, float, float, float, float, float, float, float, float, float, str, int, float, int, float]] = []
    buckets: dict[int, list[int]] = {}
    for blk in page.get("blocks") or []:
        if blk.get("isChrome"):
            continue
        for sp in blk.get("spans") or []:
            txt = str(sp.get("text") or "").strip()
            bb = sp.get("bbox")
            if not txt or not bb or len(bb) < 4:
                continue
            x0, y0, x1, y1 = float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3])
            w = x1 - x0
            h = y1 - y0
            if w <= 0.5 or h <= 0.5:
                continue
            pad = 0.18 * h
            cy0 = y0 + pad
            cy1 = max(cy0, y1 - pad)
            core_area = max(0.1, w * (cy1 - cy0))
            char_w = max(2.0, w / max(1, len(txt)))
            flags = int(sp.get("flags") or 0)
            size = float(sp.get("size") or 0.0)
            y_mid = (y0 + y1) * 0.5
            bkey = int(y_mid // 10.0)
            idx = len(span_recs)
            span_recs.append((x0, y0, x1, y1, x0, cy0, x1, cy1, core_area, char_w, txt, flags, size, bkey, y_mid))
            buckets.setdefault(bkey, []).append(idx)

    # 1. Text Overlap / Collision detection (O(S) row-bucketed)
    seen_pairs: set[tuple[int, int]] = set()
    for idx, rec_a in enumerate(span_recs):
        ax0, ay0, ax1, ay1, acx0, acy0, acx1, acy1, area_a, char_w_a, txt_a, flags_a, sa, bkey, _ym = rec_a
        if flags_a & 1:  # superscript
            continue

        for dk in (-1, 0, 1):
            for j in buckets.get(bkey + dk) or ():
                if j <= idx:
                    continue
                pair_k = (idx, j)
                if pair_k in seen_pairs:
                    continue
                seen_pairs.add(pair_k)
                bx0, by0, bx1, by1, bcx0, bcy0, bcx1, bcy1, area_b, char_w_b, txt_b, flags_b, sb, _bk2, _ym2 = span_recs[j]
                if flags_b & 1:
                    continue
                # Fast X-interval reject before string/size checks
                ox = (ax1 if ax1 < bx1 else bx1) - (ax0 if ax0 > bx0 else bx0)
                if ox <= 0.0:
                    continue
                oy = (acy1 if acy1 < bcy1 else bcy1) - (acy0 if acy0 > bcy0 else bcy0)
                if oy <= 0.0:
                    continue
                # Exclude legitimate pseudo-bold residual (identical text at <=2.5pt offset)
                if txt_a == txt_b and abs(ax0 - bx0) <= 2.5 and abs(ay0 - by0) <= 2.5:
                    continue
                # Exclude tiny sub/superscript size differential
                if sa > 0.0 and sb > 0.0 and (min(sa, sb) / max(sa, sb)) < 0.65:
                    continue

                overlap_ratio = (ox * oy) / (area_a if area_a < area_b else area_b)
                min_char_w = char_w_a if char_w_a < char_w_b else char_w_b
                if overlap_ratio >= 0.22 and ox >= 0.45 * min_char_w:
                    ubox = [
                        round(ax0 if ax0 < bx0 else bx0, 2),
                        round(ay0 if ay0 < by0 else by0, 2),
                        round(ax1 if ax1 > bx1 else bx1, 2),
                        round(ay1 if ay1 > by1 else by1, 2),
                    ]
                    findings.append(
                        {
                            "kind": "text_overlap_accident",
                            "page": pno,
                            "bbox": ubox,
                            "text": f"{txt_a[:40]} ⟪重叠⟫ {txt_b[:40]}",
                            "overlapRatio": round(overlap_ratio, 3),
                        }
                    )

    # 2. Page Margin / CropBox Overflow & Table Cell Overflow detection (Y-bucketed cells)
    table_indices: list[tuple[float, float, float, float, dict[int, list[tuple[float, float, float, float]]]]] = []
    for tbl in page.get("tables") or []:
        tbox = tbl.get("bbox")
        if not tbox or len(tbox) < 4:
            continue
        cell_buckets: dict[int, list[tuple[float, float, float, float]]] = {}
        for rboxes in tbl.get("cellBoxes") or []:
            for cbox in rboxes or []:
                if not cbox or len(cbox) < 4:
                    continue
                cx0, cy0, cx1, cy1 = float(cbox[0]), float(cbox[1]), float(cbox[2]), float(cbox[3])
                rec_c = (cx0, cy0, cx1, cy1)
                k0 = int((cy0 - 1.0) // 16.0)
                k1 = int((cy1 + 1.0) // 16.0)
                for ck in range(k0, k1 + 1):
                    cell_buckets.setdefault(ck, []).append(rec_c)
        if cell_buckets:
            table_indices.append((float(tbox[0]), float(tbox[1]), float(tbox[2]), float(tbox[3]), cell_buckets))

    for rec in span_recs:
        x0, y0, x1, y1, _cx0, _cy0, _cx1, _cy1, _ca, _cw, txt, _fl, _sz, _bk, y_mid = rec
        # Page edge hard overflow
        if x0 < -1.0 or x1 > pw + 1.0 or y0 < -1.0 or y1 > ph + 1.0:
            findings.append(
                {
                    "kind": "text_clipping_overflow",
                    "subkind": "page_edge_overflow",
                    "page": pno,
                    "bbox": [round(max(0.0, x0), 2), round(max(0.0, y0), 2), round(min(pw, x1), 2), round(min(ph, y1), 2)],
                    "text": txt[:60],
                    "overflowPt": round(max(0.0 - x0, x1 - pw, 0.0 - y0, y1 - ph), 2),
                }
            )
            continue

        if not table_indices:
            continue
        ckey = int(y_mid // 16.0)
        span_w = max(1.0, x1 - x0)
        # Table cell right-edge overflow (text starts inside a cell but protrudes >4.5pt past cell right edge)
        for tx0, ty0, tx1, ty1, cell_buckets in table_indices:
            if not (tx0 - 2.0 <= x0 <= tx1 + 2.0 and ty0 - 2.0 <= y_mid <= ty1 + 2.0):
                continue
            for cx0, cy0, cx1, cy1 in cell_buckets.get(ckey) or ():
                if (
                    cx0 - 1.0 <= x0 <= cx1 - 2.0
                    and cy0 - 1.0 <= y_mid <= cy1 + 1.0
                    and x1 > cx1 + 4.5
                    and (x1 - cx1) / span_w >= 0.15
                ):
                    findings.append(
                        {
                            "kind": "text_clipping_overflow",
                            "subkind": "cell_overflow",
                            "page": pno,
                            "bbox": [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)],
                            "text": txt[:60],
                            "overflowPt": round(x1 - cx1, 2),
                        }
                    )
                    break

    return findings


def run_layout_health_audit(
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
    existing_diffs: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Run paired layout-health audit & refine technical style diffs (cross-engine font family normalization)."""
    old_map = {int(p["pageNumber"]): p for p in old_pages}
    new_map = {int(p["pageNumber"]): p for p in new_pages}

    old_findings_by_page: dict[int, list[dict[str, Any]]] = {}
    new_findings_by_page: dict[int, list[dict[str, Any]]] = {}
    for p in old_pages:
        fs = inspect_page_layout_health(p)
        if fs:
            old_findings_by_page[int(p["pageNumber"])] = fs
    for p in new_pages:
        fs = inspect_page_layout_health(p)
        if fs:
            new_findings_by_page[int(p["pageNumber"])] = fs

    new_diffs: list[dict[str, Any]] = []
    # Emit high-risk layout-health diffs only for NEW accidents introduced on the new print platform
    paired_new_to_olds: dict[int, list[int]] = {}
    for pair in pairs:
        o_pnos = [int(p) for p in (pair.get("oldPages") or ([pair["oldPage"]] if pair.get("oldPage") is not None else []))]
        n_pnos = [int(p) for p in (pair.get("newPages") or ([pair["newPage"]] if pair.get("newPage") is not None else []))]
        for np_i in n_pnos:
            existing = paired_new_to_olds.setdefault(np_i, [])
            for op_i in o_pnos:
                if op_i not in existing:
                    existing.append(op_i)

    for npno, nfs in new_findings_by_page.items():
        old_pnos = paired_new_to_olds.get(npno) or []
        opno = old_pnos[0] if old_pnos else None
        old_sigs = {
            (f["kind"], f["text"][:20])
            for op_i in old_pnos
            for f in (old_findings_by_page.get(op_i) or [])
        }
        new_pg = new_map[npno]
        new_size = (float(new_pg["width"]), float(new_pg["height"]))
        old_size = (float(old_map[opno]["width"]), float(old_map[opno]["height"])) if opno and opno in old_map else None
        for f in nfs:
            sig = (f["kind"], f["text"][:20])
            is_preexisting = sig in old_sigs
            risk = "low" if is_preexisting else "high"
            new_diffs.append(
                _make(
                    "layout",
                    risk,
                    0.92,
                    not is_preexisting,
                    opno,
                    npno,
                    "原模板排版正常" if not is_preexisting else f["text"],
                    f["text"],
                    None,
                    f["bbox"],
                    old_size,
                    new_size,
                    "pymupdf-layout-health",
                    {
                        "kind": f["kind"],
                        "subkind": f.get("subkind") or f["kind"],
                        "informational": is_preexisting,
                        "overlapRatio": f.get("overlapRatio"),
                        "overflowPt": f.get("overflowPt"),
                        "preexistingOnOld": is_preexisting,
                    },
                )
            )

    # Upgrade/refine style diffs in existing_diffs:
    # - Equivalent cross-engine font family swap (no color/bold/size jump) -> informational/noise
    # - Red emphasis warning lost or exclusion-clause bold lost -> upgrade to high risk
    for diff in existing_diffs:
        if diff.get("diffType") != "technical":
            continue
        ev = diff.get("evidence") or {}
        if ev.get("kind") not in {"font", "color"}:
            continue
        old_colors = list(ev.get("oldColors") or [])
        new_colors = list(ev.get("newColors") or [])
        old_bold = bool(ev.get("oldBold"))
        new_bold = bool(ev.get("newBold"))
        old_sz = float(ev.get("oldSize") or 0.0)
        new_sz = float(ev.get("newSize") or 0.0)
        sz_jump = abs(old_sz - new_sz) >= 2.0 or (max(old_sz, new_sz) > 0 and abs(old_sz - new_sz) / max(old_sz, new_sz) >= 0.20)
        txt = f"{diff.get('oldText') or ''} {diff.get('newText') or ''}"

        old_red = any(_is_emphasis_red_hex(c) for c in old_colors)
        new_red = any(_is_emphasis_red_hex(c) for c in new_colors)
        if old_red != new_red:
            diff["risk"] = "medium"
            diff["needsReview"] = True
            ev["styleDegradation"] = "emphasis_color_lost" if (old_red and not new_red) else "emphasis_color_added"
            continue

        if old_bold and not new_bold and _EXCLUSION_EMPHASIS_RE.search(txt):
            diff["risk"] = "high"
            diff["needsReview"] = True
            ev["styleDegradation"] = "emphasis_bold_lost"
            continue

        if sz_jump:
            diff["risk"] = "medium"
            diff["needsReview"] = True
            ev["styleDegradation"] = "font_size_jump"
            continue

        if (
            old_colors == new_colors
            and old_bold == new_bold
            and abs(old_sz - new_sz) < 1.2
            and are_equivalent_font_families([str(ev.get("oldFont") or "")], [str(ev.get("newFont") or "")])
        ):
            diff["risk"] = "low"
            diff["needsReview"] = False
            ev["informational"] = True
            ev["styleDegradation"] = "benign_font_family_mapping"

    summary = {
        "oldCount": sum(len(v) for v in old_findings_by_page.values()),
        "newCount": sum(len(v) for v in new_findings_by_page.values()),
        "newAccidentsCount": sum(1 for d in new_diffs if d["risk"] == "high"),
        "findings": [f for fs in new_findings_by_page.values() for f in fs][:100],
    }
    return new_diffs, summary

"""Engine v3.1 L3 LogicalDocument IR: Deterministic span-geometry Formula IR parser.

Parses table cell and inline mathematical expressions directly from PDF span geometry
(font size, vertical baseline shift, horizontal adjacency, and optional inner horizontal
fraction bars) with zero ML/OCR models.

Key guarantees:
1. Distinguishes `(1+2.5%)^{(n-1)}` (superscript power) from `(1+2.5%)(n-1)` (inline multiplication).
2. Distinguishes `(1+2.5%)^{(n-1)}` from `(1+2.5%)^{(n-2)}`.
3. Distinguishes subscript `A_{1}` from baseline `A1`.
4. Recognizes vertical fraction bars `FRAC(numerator, denominator)`.
5. Flags complex multi-tier 2D math (e.g. summation/integral limits `∑`, `∫`, `∏`, `√`) with
   `complexMath=True, needsReview=True` instead of silently guessing.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

_COMPLEX_2D_MATH_RE = re.compile(r"[∑∏∫∬∮√∛∜]")
_MATH_TOKEN_RE = re.compile(r"[+\-×÷=≠≤≥<>%^()]|\d+(?:\.\d+)?%")
_PAREN_TRANSLATE = str.maketrans({"（": "(", "）": ")", "－": "-", "＋": "+", "％": "%"})


def _norm_formula_piece(text: str) -> str:
    t = unicodedata.normalize("NFKC", str(text or "")).translate(_PAREN_TRANSLATE)
    return re.sub(r"\s+", "", t)


def _span_size(sp: dict[str, Any]) -> float:
    sz = float(sp.get("size") or 0.0)
    if sz > 0.0:
        return sz
    bb = sp.get("bbox")
    if bb and len(bb) >= 4:
        return max(1.0, float(bb[3]) - float(bb[1]))
    return 10.0


def _cluster_visual_lines(spans: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ordered = sorted(
        [sp for sp in spans if sp.get("bbox") and len(sp["bbox"]) >= 4 and str(sp.get("text") or "").strip()],
        key=lambda s: ((float(s["bbox"][1]) + float(s["bbox"][3])) * 0.5, float(s["bbox"][0])),
    )
    lines: list[dict[str, Any]] = []
    for sp in ordered:
        y0, y1 = float(sp["bbox"][1]), float(sp["bbox"][3])
        h = max(1.0, y1 - y0)
        cy = (y0 + y1) * 0.5
        best_ln = None
        for ln in lines:
            ov = min(y1, ln["y1"]) - max(y0, ln["y0"])
            max_h = max(h, ln["h"])
            if ov > 0.0 or abs(cy - ln["cy"]) <= 0.55 * max_h:
                best_ln = ln
                break
        if best_ln is not None:
            best_ln["spans"].append(sp)
            if h >= best_ln["h"]:
                best_ln["y0"] = min(best_ln["y0"], y0)
                best_ln["y1"] = max(best_ln["y1"], y1)
                best_ln["h"] = h
                best_ln["cy"] = cy
        else:
            lines.append({"y0": y0, "y1": y1, "h": h, "cy": cy, "spans": [sp]})
    lines.sort(key=lambda ln: ln["cy"])
    for ln in lines:
        ln["spans"].sort(key=lambda s: float(s["bbox"][0]))
    return lines


def _format_line_with_scripts(line_spans: list[dict[str, Any]]) -> tuple[str, list[str]]:
    """Build canonical string for one visual line, tagging raised superscripts `^{...}` and lowered subscripts `_{...}`.

    Handles CJK full-width parenthesis kerning (negative x-overlap up to -0.75 * base_sz) and
    coalesces split consecutive superscript/subscript spans (e.g. `'（' + 'n-1' + '）'` -> `'^{(n-1)}'`).
    """
    if not line_spans:
        return "", []
    ops: list[str] = []
    # Anchor baseline from the tallest / largest-font primary span on the line
    primary = max(line_spans, key=lambda s: (_span_size(s), float(s["bbox"][3]) - float(s["bbox"][1])))
    base_sz = _span_size(primary)
    base_y0, base_y1 = float(primary["bbox"][1]), float(primary["bbox"][3])
    base_h = max(1.0, base_y1 - base_y0)
    base_cy = (base_y0 + base_y1) * 0.5

    # Emit tagged tokens (kind, text) where kind in {"base", "sup", "sub"}, then coalesce adjacent sup/sub runs
    tokens: list[tuple[str, str]] = []
    prev_x1: float | None = None
    for idx, sp in enumerate(line_spans):
        raw = _norm_formula_piece(str(sp.get("text") or ""))
        if not raw:
            continue
        bb = sp["bbox"]
        sx0, sy0, sx1, sy1 = float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3])
        sh = max(1.0, sy1 - sy0)
        scy = (sy0 + sy1) * 0.5
        ssz = _span_size(sp)
        smaller = (ssz <= 0.86 * base_sz) or (sh <= 0.82 * base_h)
        min_neg_gap = -max(3.5, 0.75 * base_sz)
        max_pos_gap = max(12.0, 1.3 * base_sz)
        adjacent = prev_x1 is not None and (min_neg_gap <= (sx0 - prev_x1) <= max_pos_gap)

        if idx > 0 and smaller and adjacent:
            # Superscript: center & bottom noticeably raised above primary baseline
            if scy <= base_cy - 0.16 * base_h and sy1 <= base_y1 - 0.14 * base_h:
                if tokens and tokens[-1][0] == "sup":
                    tokens[-1] = ("sup", tokens[-1][1] + raw)
                else:
                    tokens.append(("sup", raw))
                if "superscript" not in ops:
                    ops.append("superscript")
                prev_x1 = max(prev_x1 or sx1, sx1)
                continue
            # Subscript: center & top noticeably lowered below primary baseline
            if scy >= base_cy + 0.16 * base_h and sy0 >= base_y0 + 0.14 * base_h:
                if tokens and tokens[-1][0] == "sub":
                    tokens[-1] = ("sub", tokens[-1][1] + raw)
                else:
                    tokens.append(("sub", raw))
                if "subscript" not in ops:
                    ops.append("subscript")
                prev_x1 = max(prev_x1 or sx1, sx1)
                continue

        tokens.append(("base", raw))
        # Update running baseline if another full-size span appears
        if not smaller and sh >= 0.85 * base_h:
            base_sz = max(base_sz, ssz)
            base_y0 = min(base_y0, sy0)
            base_y1 = max(base_y1, sy1)
            base_h = max(1.0, base_y1 - base_y0)
            base_cy = (base_y0 + base_y1) * 0.5
        prev_x1 = sx1

    parts: list[str] = []
    for kind, txt in tokens:
        if kind == "sup":
            parts.append(f"^{{{txt}}}")
        elif kind == "sub":
            parts.append(f"_{{{txt}}}")
        else:
            parts.append(txt)
    return "".join(parts), ops


def parse_cell_formula_ir(
    spans: list[dict[str, Any]],
    *,
    horizontal_rules: list[tuple[float, float, float]] | None = None,
) -> dict[str, Any]:
    """Deterministically build a Formula IR summary from a cell's text spans and inner horizontal rules."""
    valid_spans = [
        sp for sp in (spans or []) if sp.get("bbox") and len(sp["bbox"]) >= 4 and str(sp.get("text") or "").strip()
    ]
    if not valid_spans:
        return {
            "hasFormula": False,
            "canonical": "",
            "plainText": "",
            "operators": [],
            "complexMath": False,
            "needsReview": False,
            "confidence": 1.0,
        }

    lines = _cluster_visual_lines(valid_spans)
    plain_text = "".join(_norm_formula_piece(str(sp.get("text") or "")) for ln in lines for sp in ln["spans"])
    all_raw_text = "".join(str(sp.get("text") or "") for sp in valid_spans)

    # Detect complex 2D mathematical notation (summation/integral/radical limits across vertical tiers)
    has_2d_symbol = bool(_COMPLEX_2D_MATH_RE.search(all_raw_text))
    if has_2d_symbol and len(lines) >= 2:
        return {
            "hasFormula": True,
            "canonical": plain_text,
            "plainText": plain_text,
            "operators": ["complex_2d"],
            "complexMath": True,
            "needsReview": True,
            "confidence": 0.45,
        }

    # Check for vertical fraction bar (numerator line above horizontal rule above denominator line)
    rules = list(horizontal_rules or [])
    if rules and len(lines) >= 2:
        for hy, hx0, hx1 in rules:
            if hx1 - hx0 < 10.0:
                continue
            num_lines = [
                ln
                for ln in lines
                if ln["y1"] <= hy + 2.5
                and (hy - ln["y1"]) <= 18.0
                and any(hx0 - 6.0 <= (float(s["bbox"][0]) + float(s["bbox"][2])) * 0.5 <= hx1 + 6.0 for s in ln["spans"])
            ]
            den_lines = [
                ln
                for ln in lines
                if ln["y0"] >= hy - 2.5
                and (ln["y0"] - hy) <= 18.0
                and any(hx0 - 6.0 <= (float(s["bbox"][0]) + float(s["bbox"][2])) * 0.5 <= hx1 + 6.0 for s in ln["spans"])
            ]
            if num_lines and den_lines:
                # 3+ stacked tiers around a fraction bar -> complex nested 2D math -> needsReview
                if len(num_lines) > 1 or len(den_lines) > 1:
                    return {
                        "hasFormula": True,
                        "canonical": plain_text,
                        "plainText": plain_text,
                        "operators": ["fraction", "complex_2d"],
                        "complexMath": True,
                        "needsReview": True,
                        "confidence": 0.50,
                    }
                num_str, num_ops = _format_line_with_scripts(num_lines[0]["spans"])
                den_str, den_ops = _format_line_with_scripts(den_lines[0]["spans"])
                ops = ["fraction"]
                for o in num_ops + den_ops:
                    if o not in ops:
                        ops.append(o)
                return {
                    "hasFormula": True,
                    "canonical": f"FRAC({num_str},{den_str})",
                    "plainText": plain_text,
                    "operators": ops,
                    "complexMath": False,
                    "needsReview": False,
                    "confidence": 0.94,
                }

    # Standard single- or multi-line span-geometry script parsing
    line_canonicals: list[str] = []
    all_ops: list[str] = []
    for ln in lines:
        c_str, l_ops = _format_line_with_scripts(ln["spans"])
        if c_str:
            line_canonicals.append(c_str)
        for o in l_ops:
            if o not in all_ops:
                all_ops.append(o)

    canonical = "\n".join(line_canonicals) if len(line_canonicals) > 1 else (line_canonicals[0] if line_canonicals else "")
    has_structural_formula = bool(all_ops)
    return {
        "hasFormula": has_structural_formula,
        "canonical": canonical,
        "plainText": plain_text,
        "operators": all_ops,
        "complexMath": False,
        "needsReview": False,
        "confidence": 0.96 if has_structural_formula else 1.0,
    }

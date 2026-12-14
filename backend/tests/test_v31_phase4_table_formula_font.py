"""Engine v3.1 Phase 4 targeted tests: Structured Logical Table IR, Formula IR & Font-Aware PUA Normalization.

Covers:
- AUD-P1-05 & AUD-P2-02:
  1. 2-column zebra-striped table with wide prose cells (X-aligned columns) must NOT be falsely rejected as prose.
  2. Borderless unshaded column-aligned numeric table discovery.
  3. LogicalTable IR metadata enrichment (headerPaths, columnDataTypes, columnUnits, extractionConfidence).
  4. Formula IR (`formula_ir.py`): superscript power `(1+2.5%)^{n-1}` vs inline `(1+2.5%)(n-1)` vs `(1+2.5%)^{n-2}`,
     subscript `A_{1}` vs `A1`, fraction bar `FRAC(A,B)`, and complex 2D math flagging `needsReview=True`.
  5. End-to-end table comparison catching superscript-dropped-to-baseline formula mutation inside a PDF table!
- AUD-P1-07:
  6. Font-aware PUA normalization: Wingdings `\uf0d8` maps to `➢`; custom embedded business font
     `CustomEmbeddedBizFont-Subset` preserves `\uf0d8` intact without silent bullet rewrite and records
     explicit unmapped-custom-font audit trail.
"""

from __future__ import annotations

import fitz

from app.services.pdf_compare.engine import compare_pdf_bytes
from app.services.pdf_compare.formula_ir import parse_cell_formula_ir
from app.services.pdf_compare.normalize import normalize_pua_text
from app.services.pdf_compare.tables import build_logical_tables
from app.services.pdf_compare.vector_table import (
    _extract_borderless_aligned_tables,
    _extract_zebra_band_tables,
)


def test_phase4_formula_ir_distinguishes_power_vs_inline_subscript_and_fraction() -> None:
    """AUD-P1-05: Deterministic Formula IR distinguishes superscript power, inline multiplication,
    subscript, fraction bar, and flags complex 2D math for review.
    """
    # 1. Superscript power: (1+2.5%)^(n-1)
    sup_spans = [
        {"text": "(1+2.5%)", "bbox": [100.0, 100.0, 148.0, 112.0], "size": 10.5},
        {"text": "(n-1)", "bbox": [148.5, 96.0, 170.0, 104.0], "size": 7.0},
    ]
    # 2. Inline baseline multiplication: (1+2.5%)(n-1) — SAME plain text, DIFFERENT math!
    inline_spans = [
        {"text": "(1+2.5%)", "bbox": [100.0, 100.0, 148.0, 112.0], "size": 10.5},
        {"text": "(n-1)", "bbox": [148.5, 100.0, 175.0, 112.0], "size": 10.5},
    ]
    # 3. Changed exponent: (1+2.5%)^(n-2)
    sup_mutated = [
        {"text": "(1+2.5%)", "bbox": [100.0, 100.0, 148.0, 112.0], "size": 10.5},
        {"text": "(n-2)", "bbox": [148.5, 96.0, 170.0, 104.0], "size": 7.0},
    ]

    ir_sup = parse_cell_formula_ir(sup_spans)
    ir_inline = parse_cell_formula_ir(inline_spans)
    ir_mut = parse_cell_formula_ir(sup_mutated)

    assert ir_sup["hasFormula"] is True
    assert "superscript" in ir_sup["operators"]
    assert "^{" in ir_sup["canonical"]
    assert ir_sup["canonical"] != ir_inline["canonical"], (
        f"Power vs inline multiplication must have distinct canonical IR: {ir_sup} vs {ir_inline}"
    )
    assert ir_sup["canonical"] != ir_mut["canonical"]

    # 4. Subscript A_1 vs baseline A1
    sub_spans = [
        {"text": "A", "bbox": [100.0, 100.0, 109.0, 112.0], "size": 10.5},
        {"text": "1", "bbox": [109.2, 105.5, 114.0, 114.0], "size": 7.0},
    ]
    base_spans = [
        {"text": "A", "bbox": [100.0, 100.0, 109.0, 112.0], "size": 10.5},
        {"text": "1", "bbox": [109.2, 100.0, 116.0, 112.0], "size": 10.5},
    ]
    ir_sub = parse_cell_formula_ir(sub_spans)
    ir_base = parse_cell_formula_ir(base_spans)
    assert "subscript" in ir_sub["operators"]
    assert ir_sub["canonical"] != ir_base["canonical"]

    # 5. Fraction bar: numerator above horizontal rule above denominator
    frac_spans = [
        {"text": "基本保额", "bbox": [110.0, 88.0, 150.0, 99.0], "size": 9.5},
        {"text": "保单年度", "bbox": [110.0, 104.0, 150.0, 115.0], "size": 9.5},
    ]
    ir_frac = parse_cell_formula_ir(frac_spans, horizontal_rules=[(101.5, 105.0, 155.0)])
    assert ir_frac["hasFormula"] is True
    assert "fraction" in ir_frac["operators"]
    assert "FRAC(" in ir_frac["canonical"]

    # 6. Complex 2D integral/summation flags needsReview instead of silent guessing
    complex_spans = [
        {"text": "∑", "bbox": [100.0, 96.0, 112.0, 114.0], "size": 14.0},
        {"text": "n", "bbox": [102.0, 86.0, 109.0, 94.0], "size": 7.0},
        {"text": "i=1", "bbox": [100.0, 115.0, 113.0, 123.0], "size": 7.0},
        {"text": "CF_i", "bbox": [114.0, 99.0, 134.0, 111.0], "size": 10.5},
    ]
    ir_complex = parse_cell_formula_ir(complex_spans)
    assert ir_complex["complexMath"] is True
    assert ir_complex["needsReview"] is True


def test_phase4_pdf_table_catches_superscript_dropped_to_baseline() -> None:
    """AUD-P1-05: End-to-end PDF comparison MUST detect when `(1+2.5%)^(n-1)` inside a table cell
    loses its superscript geometry and degrades to inline `(1+2.5%)(n-1)`.
    """
    def _build_formula_table_pdf(as_superscript: bool) -> bytes:
        doc = fitz.open()
        pg = doc.new_page(width=595, height=842)
        # Draw 2-col x 3-row bordered table
        xs = [60.0, 260.0, 520.0]
        ys = [120.0, 150.0, 180.0, 220.0]
        for y in ys:
            pg.draw_line((xs[0], y), (xs[-1], y), color=(0, 0, 0), width=0.8)
        for x in xs:
            pg.draw_line((x, ys[0]), (x, ys[-1]), color=(0, 0, 0), width=0.8)
        pg.insert_text((80, 140), "Policy Year", fontsize=10, fontname="helv")
        pg.insert_text((300, 140), "Payout Ratio", fontsize=10, fontname="helv")
        pg.insert_text((80, 170), "Year 1", fontsize=10, fontname="helv")
        pg.insert_text((300, 170), "100%", fontsize=10, fontname="helv")
        pg.insert_text((80, 204), "Year 2+", fontsize=10, fontname="helv")
        pg.insert_text((300, 204), "(1+2.5%)", fontsize=10.5, fontname="helv")
        if as_superscript:
            pg.insert_text((346, 197), "(n-1)", fontsize=6.5, fontname="helv")
        else:
            pg.insert_text((346, 204), "(n-1)", fontsize=10.5, fontname="helv")
        data = doc.tobytes()
        doc.close()
        return data

    old_pdf = _build_formula_table_pdf(as_superscript=True)
    new_pdf = _build_formula_table_pdf(as_superscript=False)

    res = compare_pdf_bytes(
        old_pdf,
        new_pdf,
        task_id="v31-phase4-formula-drop",
        old_name="formula_sup.pdf",
        new_name="formula_inline.pdf",
        document_type="general",
    )
    table_diffs = [d for d in res["diffs"] if d.get("diffType") == "table_data"]
    assert any(
        (d.get("evidence") or {}).get("kind") == "formula_structure_change"
        or "^{" in str(d.get("oldText") or "")
        for d in table_diffs
    ), f"Expected formula_structure_change table diff when superscript drops to baseline, got: {res['diffs']}"
    assert res["verdict"] != "一致"


def test_phase4_wide_two_column_zebra_table_not_rejected_as_prose() -> None:
    """AUD-P1-05 / AUD-P2-02: Genuine 2-column zebra-striped table with wide narrative descriptions
    in column 2 (strictly X-aligned across rows) MUST be extracted rather than rejected as prose.
    """
    fill_bands = [
        {"bbox": [40.0, 100.0 + i * 28.0, 550.0, 124.0 + i * 28.0], "fill": (0.94, 0.94, 0.94)}
        for i in range(4)
    ]
    rows_data = [
        ("保障项目", "给付标准与详细条款说明"),
        ("身故保险金", "若被保险人身故，本公司按已交保险费与现金价值较大者给付身故保险金，同时合同终止。"),
        ("全残保险金", "若被保险人全残，本公司按已交保险费与现金价值较大者给付全残保险金，同时合同终止。"),
        ("犹豫期退保", "自您签收本合同之日起十日内提出解除合同的，扣除不超过十元工本费后退还全部保费。"),
    ]
    all_spans = []
    for idx, (col0, col1) in enumerate(rows_data):
        y0 = 104.0 + idx * 28.0
        y1 = y0 + 14.0
        all_spans.append({"text": col0, "bbox": [46.0, y0, 130.0, y1], "size": 10.0})
        all_spans.append({"text": col1, "bbox": [155.0, y0, 540.0, y1], "size": 10.0})

    tables = _extract_zebra_band_tables(fill_bands, all_spans, [])
    assert len(tables) == 1, f"Expected wide 2-column zebra table to be preserved, got: {tables}"
    assert len(tables[0]["rows"]) == 3
    assert len(tables[0]["header"]) == 2


def test_phase4_borderless_column_aligned_table_discovery_and_logical_ir() -> None:
    """AUD-P2-02: Unshaded borderless column-aligned numeric table is discovered cleanly, and
    `build_logical_tables` populates headerPaths, columnDataTypes, columnUnits, and extractionConfidence.
    """
    rows_data = [
        ("保单年度", "基本保额(元)", "给付比例(%)"),
        ("1", "100,000", "100%"),
        ("2", "102,500", "102.5%"),
        ("3", "105,063", "105.06%"),
        ("4", "107,689", "107.69%"),
    ]
    all_spans = []
    col_xs = [(60.0, 120.0), (200.0, 290.0), (380.0, 460.0)]
    for r_idx, row in enumerate(rows_data):
        y0 = 120.0 + r_idx * 20.0
        y1 = y0 + 12.0
        for c_idx, val in enumerate(row):
            x0, x1 = col_xs[c_idx]
            all_spans.append({"text": val, "bbox": [x0, y0, x1, y1], "size": 10.0})

    tables = _extract_borderless_aligned_tables(all_spans, existing_tables=[])
    assert len(tables) == 1, f"Expected 1 borderless aligned table, got: {tables}"
    tbl = tables[0]
    assert tbl["source"] == "borderless-aligned"
    assert len(tbl["rows"]) == 4

    logical = build_logical_tables(
        [{"pageNumber": 1, "width": 595.0, "height": 842.0, "tables": [tbl], "blocks": []}]
    )
    assert len(logical) == 1
    lt = logical[0]
    assert lt["headerPaths"] == [["保单年度"], ["基本保额(元)"], ["给付比例(%)"]]
    assert lt["columnDataTypes"] == ["year", "amount", "percent"]
    assert lt["columnUnits"] == ["", "元", "%"]
    assert 0.5 <= float(lt["extractionConfidence"]) <= 1.0


def test_phase4_font_aware_pua_normalization_blocks_custom_embedded_font() -> None:
    """AUD-P1-07: Known Wingdings PUA bullet maps cleanly, whereas custom embedded business fonts
    MUST NOT silently rewrite PUA codepoints into decorative bullets.
    """
    # 1. Explicit Wingdings symbol font -> mapped cleanly
    mapped_txt, mapped_audit = normalize_pua_text("\uf0d8 投保范围：0周岁至75周岁", fonts=["BCDFEE+Wingdings"])
    assert mapped_txt.startswith("➢"), f"Wingdings bullet should map to ➢: {mapped_txt}"
    assert len(mapped_audit) == 1
    assert mapped_audit[0]["codepoint"] == "U+F0D8"
    assert mapped_audit[0]["mapped"] == "➢"

    # 2. Custom embedded non-symbol font -> MUST preserve raw PUA codepoint untouched!
    custom_raw = "\uf0d8 关键产品代码A01"
    custom_txt, custom_audit = normalize_pua_text(custom_raw, fonts=["XYZABC+CustomEmbeddedBizFont-Subset"])
    assert custom_txt == custom_raw, (
        f"Custom embedded font PUA glyph must NOT be silently rewritten into bullet: {custom_txt!r}"
    )
    assert any(item.get("status") == "unmapped_custom_font" for item in custom_audit), (
        f"Expected explicit unmapped_custom_font audit warning, got: {custom_audit}"
    )

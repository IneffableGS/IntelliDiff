"""P0 Page Mapping Accuracy & Dual-Track Ground Truth Test Suite (19 Scenarios).

Validates the root-cause fix for unnecessary "页码映射置信度不足，需人工复核" warnings
without lowering accuracy, hiding genuine ambiguities, or invoking remote AI/LLMs:
- Non-background body asset digests (incl. 600 DPI 1-bit `/ImageMask` streams)
- Shared stationery background exclusion from page visual hashing & thumbnails
- Bounded deterministic disambiguation fallback (F1 ImageMask XOR, F2 equal-multiplicity duplicates,
  F3 Strict Mode Dual-Track Track A physical order + Track B content association)
- Zero false pairings and zero unnecessary manual review on all normal Ground Truth scenarios
- Strict Fail-Closed preservation on genuine ambiguities, unequal duplicates, damaged/unreadable
  pages, and unmatchable unrelated pages.
"""

from __future__ import annotations

import io
import os
import zlib
from typing import Any

import numpy as np
from PIL import Image
import pymupdf
import pytest

from app.services.pdf_compare.engine import compare_pdf_bytes
from app.services.pdf_compare.extract import extract_document, refresh_page_features
from app.services.pdf_compare.match import match_pages

B5_LANDSCAPE = (708.66, 498.90)


def _make_stationery_png_bytes() -> bytes:
    """Create a realistic shared stationery background (subtle frame + watermark bar)."""
    arr = np.full((240, 340, 3), 252, dtype=np.uint8)
    arr[0:10, :, :] = (235, 240, 246)
    arr[-10:, :, :] = (235, 240, 246)
    arr[:, 0:8, :] = (235, 240, 246)
    arr[:, -8:, :] = (235, 240, 246)
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


def _make_clause_1bit_mask(clause_idx: int, *, w_px: int = 1200, h_px: int = 848, dot_edit: bool = False) -> bytes:
    """Build a deterministic unique 1-bit rasterized clause pattern (each page visually & bit-wise distinct)."""
    arr = np.zeros((h_px, w_px), dtype=np.uint8)
    # Deterministic clause-specific barcode-like text rows so every clause page has unique content
    seed_bits = (clause_idx + 1) * 2654435761
    for line_no in range(18):
        y0 = 70 + line_no * 38
        row_hash = (seed_bits ^ ((line_no + 3) * 2246822519)) & 0xFFFFFFFF
        x_start = 80 + (row_hash % 40)
        x_end = w_px - 80 - ((row_hash >> 8) % 240)
        arr[y0 : y0 + 10, x_start:x_end] = 1
        # Cut unique word gaps based on clause_idx
        for g in range(5):
            gx = x_start + 50 + ((row_hash >> (g * 4)) & 0x3F) * 12
            if gx + 20 < x_end:
                arr[y0 : y0 + 10, gx : gx + 18] = 0
    # Add large unique geometric clause emblem in top-left body so even 72 DPI dHash differentiates pages
    block_y = 60 + ((clause_idx * 37) % 520)
    block_x = 80 + ((clause_idx * 91) % 720)
    arr[block_y : block_y + 42, block_x : block_x + 120] = 1
    if dot_edit:
        arr[420:426, 600:606] = 1  # Tiny 6x6 px decimal point mutation
    packed = np.packbits(arr, axis=1, bitorder="big").tobytes()
    return zlib.compress(packed)


def _attach_1bit_mask_page(
    doc: pymupdf.Document,
    *,
    clause_idx: int,
    bg_xref: int | None = None,
    header_text: str = "",
    w_px: int = 1200,
    h_px: int = 848,
    dot_edit: bool = False,
    mask_shift_x: float = 0.0,
) -> None:
    pw, ph = B5_LANDSCAPE
    pg = doc.new_page(width=pw, height=ph)
    comp = _make_clause_1bit_mask(clause_idx, w_px=w_px, h_px=h_px, dot_edit=dot_edit)
    ix = doc.get_new_xref()
    doc.update_object(
        ix,
        f"<< /Type /XObject /Subtype /Image /Width {w_px} /Height {h_px} "
        f"/BitsPerComponent 1 /ImageMask true /Decode [1 0] /Filter /FlateDecode /Length {len(comp)} >>",
    )
    doc.update_stream(ix, comp, compress=False)

    xobjs = [f"/ImBody {ix} 0 R"]
    ops = []
    if bg_xref is not None:
        xobjs.append(f"/ImBg {bg_xref} 0 R")
        ops.append(f"q {pw:.2f} 0 0 {ph:.2f} 0 0 cm /ImBg Do Q")
    # Body mask occupies 78% of page area
    bw, bh = pw - 60.0, ph - 80.0
    bx, by = 30.0 + mask_shift_x, 40.0
    ops.append(f"q 0 0 0 rg {bw:.2f} 0 0 {bh:.2f} {bx:.2f} {by:.2f} cm /ImBody Do Q")

    doc.xref_set_key(pg.xref, "Resources", f"<< /XObject << {' '.join(xobjs)} >> >>")
    content = ("\n".join(ops) + "\n").encode("ascii")
    cx = doc.get_new_xref()
    doc.update_object(cx, f"<< /Length {len(content)} >>")
    doc.update_stream(cx, content)
    doc.xref_set_key(pg.xref, "Contents", f"{cx} 0 R")
    if header_text:
        pg.insert_text(pymupdf.Point(40, 26), header_text, fontsize=8.5)


def _create_shared_bg_xref(doc: pymupdf.Document) -> int:
    """Insert one shared stationery background image into doc and return its xref."""
    # Insert onto a scratch page to let PyMuPDF build valid XObject stream, then delete scratch page
    png = _make_stationery_png_bytes()
    tmp_pg = doc.new_page(width=B5_LANDSCAPE[0], height=B5_LANDSCAPE[1])
    tmp_pg.insert_image(tmp_pg.rect, stream=png)
    imgs = tmp_pg.get_images(full=True)
    bg_xref = int(imgs[0][0])
    doc.delete_page(tmp_pg.number)
    return bg_xref


def _build_48p_synthetic_policy(
    *,
    customer_name: str = "ZHANG SAN",
    sum_insured: str = "500,000.00",
    clause_dot_page_offset: int | None = None,
    clause_header_prefix: str = "Policy Contract Clause",
    re_serialize_salt: str = "",
) -> bytes:
    """Build a realistic 48-page B5 policy matching real contract anatomy:
    - 9 native pages with shared stationery background
    - 34 high-res 1-bit `/ImageMask` clause pages with shared stationery + short header
    - 5 scanned/RGB image pages
    Zero PII — 100% synthetic.
    """
    doc = pymupdf.open()
    pw, ph = B5_LANDSCAPE
    bg_xref = _create_shared_bg_xref(doc)
    try:
        # 9 Native pages
        for p in range(9):
            pg = doc.new_page(width=pw, height=ph)
            # Attach shared background XObject behind native text
            doc.xref_set_key(pg.xref, "Resources", f"<< /XObject << /ImBg {bg_xref} 0 R >> >>")
            bg_cmd = f"q {pw:.2f} 0 0 {ph:.2f} 0 0 cm /ImBg Do Q\n".encode("ascii")
            cx = doc.get_new_xref()
            doc.update_object(cx, f"<< /Length {len(bg_cmd)} >>")
            doc.update_stream(cx, bg_cmd)
            doc.xref_set_key(pg.xref, "Contents", f"{cx} 0 R")
            pg.insert_text(pymupdf.Point(48, 56), f"PERSONAL INSURANCE CONTRACT - SECTION N{p + 1:02d}", fontsize=12.0)
            pg.insert_text(pymupdf.Point(48, 86), f"PolicyNo: POL2026990001 | Page {p + 1} of 48", fontsize=10.0)
            pg.insert_text(pymupdf.Point(48, 114), f"Insured Name: {customer_name} | UniqueAnchor-N{p + 1:02d}-K{900 + p}", fontsize=10.0)
            pg.insert_text(pymupdf.Point(48, 142), f"Sum Insured: {sum_insured} CNY | Waiting Period: 180 Days", fontsize=10.0)
            pg.insert_text(pymupdf.Point(48, 174), f"Standard Coverage Specification Paragraph {p + 1}: Benefits payable per Schedule {p + 1}.", fontsize=9.5)

        # 34 Rasterized 1-bit ImageMask clause pages with shared stationery & short headers
        for c_idx in range(34):
            _attach_1bit_mask_page(
                doc,
                clause_idx=c_idx,
                bg_xref=bg_xref,
                header_text=f"{clause_header_prefix} P.{10 + c_idx}",
                dot_edit=(clause_dot_page_offset == c_idx),
            )

        # 5 Scanned/image-only pages (distinct colored graphic patterns)
        for s_idx in range(5):
            pg = doc.new_page(width=pw, height=ph)
            arr = np.full((320, 460, 3), 248, dtype=np.uint8)
            arr[30 + s_idx * 45 : 90 + s_idx * 45, 40 + s_idx * 55 : 220 + s_idx * 40] = (
                40 + s_idx * 35,
                80 + s_idx * 25,
                160 - s_idx * 20,
            )
            arr[200 : 230, 50 : 400 - s_idx * 30] = (30, 30, 30)
            buf = io.BytesIO()
            Image.fromarray(arr).save(buf, format="PNG")
            pg.insert_image(pymupdf.Rect(30, 30, pw - 30, ph - 30), stream=buf.getvalue())

        if re_serialize_salt:
            doc.set_metadata({"title": f"Policy {re_serialize_salt}", "producer": "SyntheticReserializer"})
        return doc.tobytes()
    finally:
        doc.close()


def _make_simple_native_pdf(page_texts: list[str], *, page_size=B5_LANDSCAPE) -> bytes:
    doc = pymupdf.open()
    pw, ph = page_size
    try:
        for txt in page_texts:
            pg = doc.new_page(width=pw, height=ph)
            for idx, line in enumerate(txt.splitlines()):
                pg.insert_text(pymupdf.Point(48, 64 + idx * 20), line, fontsize=10.5)
        return doc.tobytes()
    finally:
        doc.close()


def _make_scanned_copy_of_page(pdf_bytes: bytes, page_index: int) -> bytes:
    """Replace one native page in pdf_bytes with a 150 DPI scanned image of the exact same page."""
    src = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    dst = pymupdf.open()
    try:
        for idx in range(src.page_count):
            if idx == page_index:
                sp = src[idx]
                pix = sp.get_pixmap(matrix=pymupdf.Matrix(150.0 / 72.0, 150.0 / 72.0), alpha=False)
                dp = dst.new_page(width=sp.rect.width, height=sp.rect.height)
                dp.insert_image(dp.rect, stream=pix.tobytes("png"))
            else:
                dst.insert_pdf(src, from_page=idx, to_page=idx)
        return dst.tobytes()
    finally:
        src.close()
        dst.close()


# ---------------------------------------------------------------------------
# 19 Ground Truth Scenarios (Section 4.9) + Quantitative Accuracy Metrics
# ---------------------------------------------------------------------------


def test_gt_s01_s02_s03_s04_s07_s19_48page_b5_policy_zero_false_uncertain() -> None:
    """S01, S02, S03, S04, S07, S19: 48-page B5 policy (9 native + 34 ImageMask clauses + 5 scanned + shared bg)
    achieves 48/48 exact page mapping, 0 mispairings, 0 unnecessary manual review, with AI completely disabled."""
    os.environ["DOCUMENT_AI_ENABLED"] = "false"
    os.environ["DOCUMENT_AI_MODE"] = "off"

    # S01a: Byte-identical 48p B5 policy -> 48/48 confirmed, 0 uncertain, PASS
    pdf_base = _build_48p_synthetic_policy()
    res_ident = compare_pdf_bytes(
        pdf_base, pdf_base, task_id="PM-S01A", old_name="base48.pdf", new_name="base48.pdf",
        verification_mode="strict", document_profile="insurance_policy_b5_landscape", llm_enabled=False,
    )
    pm_ident = res_ident["summary"]["pageMappingSummary"]
    assert res_ident["standardVerdict"] == "PASS"
    assert pm_ident["ambiguousCount"] == 0
    assert pm_ident["confirmedCount"] == 48

    # S01b: Re-serialized non-byte-identical 48p B5 policy (forces FULL page matching over all 48 pages
    # including 34 ImageMask clauses + shared stationery background!) -> 48/48 mapped, 0 uncertain!
    pdf_reserial = _build_48p_synthetic_policy(re_serialize_salt="reserialized-v2")
    assert pdf_base != pdf_reserial
    res_full = compare_pdf_bytes(
        pdf_base, pdf_reserial, task_id="PM-S01B", old_name="base48.pdf", new_name="copy48.pdf",
        verification_mode="strict", document_profile="insurance_policy_b5_landscape", llm_enabled=False,
    )
    pm_full = res_full["summary"]["pageMappingSummary"]
    assert pm_full["ambiguousCount"] == 0, f"Unexpected uncertain pages: {pm_full['uncertainDetails']}"
    assert pm_full["unreadableCount"] == 0
    assert pm_full["addedCount"] == 0 and pm_full["missingCount"] == 0
    assert len(res_full["pageMatches"]) == 48
    for idx, pair in enumerate(res_full["pageMatches"], start=1):
        assert pair["relation"] == "one_to_one" and pair["confident"] is True
        assert pair["oldPage"] == idx and pair["newPage"] == idx

    # S02 + S07: Same 48p template with customer fields modified on native pages AND a 6x6 px decimal dot
    # mutated on rasterized clause page #25 (c_idx=15) -> 48/48 exact mapping, 0 uncertain, ALL diffs caught!
    pdf_mut = _build_48p_synthetic_policy(
        customer_name="LI SI",
        sum_insured="800,000.00",
        clause_dot_page_offset=15,
    )
    res_mut_strict = compare_pdf_bytes(
        pdf_base, pdf_mut, task_id="PM-S02-S07-S", old_name="base48.pdf", new_name="mut48.pdf",
        verification_mode="strict", document_profile="insurance_policy_b5_landscape", llm_enabled=False,
    )
    pm_mut = res_mut_strict["summary"]["pageMappingSummary"]
    assert pm_mut["ambiguousCount"] == 0, f"Unexpected uncertain pages: {pm_mut['uncertainDetails']}"
    assert len(res_mut_strict["pageMatches"]) == 48
    for idx, pair in enumerate(res_mut_strict["pageMatches"], start=1):
        assert pair["oldPage"] == idx and pair["newPage"] == idx and pair["confident"] is True
    assert res_mut_strict["standardVerdict"] == "FAIL"
    assert any(d.get("oldPage") == 25 and d.get("method") == "strict-imagemask-600dpi" for d in res_mut_strict["diffs"])

    # Also verify S07 + S19 in tolerant mode: 0 uncertain AND 6x6 px ImageMask dot caught via content safety net!
    res_mut_tol = compare_pdf_bytes(
        pdf_base, pdf_mut, task_id="PM-S07-T", old_name="base48.pdf", new_name="mut48.pdf",
        verification_mode="tolerant", llm_enabled=False,
    )
    assert res_mut_tol["summary"]["pageMappingSummary"]["ambiguousCount"] == 0
    assert any(
        d.get("oldPage") == 25
        and d.get("method") in {"tolerant-imagemask-safety", "opencv-visual", "visual-diff", "pymupdf-visual"}
        for d in res_mut_tol["diffs"]
    )
    assert res_mut_tol["aiObservability"]["executed"] is False


def test_gt_s05_s06_single_page_amount_and_text_edit() -> None:
    """S05 & S06: Single-page amount or text edit keeps 100% page mapping accuracy and retains real diffs."""
    pages_old = [
        f"Insurance Clause Page {i + 1}\nPolicyNo: POL-8800-{i + 1}\nAnnual Premium: 100,000.00 CNY\nStandard legal coverage section {i + 1}."
        for i in range(6)
    ]
    pages_new = list(pages_old)
    pages_new[2] = pages_new[2].replace("100,000.00", "100,000.50")
    pages_new[4] = pages_new[4].replace("Standard legal coverage", "Modified special exclusion")

    res = compare_pdf_bytes(
        _make_simple_native_pdf(pages_old),
        _make_simple_native_pdf(pages_new),
        task_id="PM-S05-S06",
        old_name="old.pdf",
        new_name="new.pdf",
        verification_mode="strict",
        llm_enabled=False,
    )
    assert res["summary"]["pageMappingSummary"]["ambiguousCount"] == 0
    assert [(p["oldPage"], p["newPage"]) for p in res["pageMatches"]] == [(i, i) for i in range(1, 7)]
    assert res["standardVerdict"] == "FAIL"
    assert any(d.get("oldPage") == 3 for d in res["diffs"])
    assert any(d.get("oldPage") == 5 for d in res["diffs"])


def test_gt_s08_s09_insert_and_delete_page() -> None:
    """S08 & S09: Inserting or deleting 1 page detects added/missing and accurately maps shifted subsequent pages."""
    pages_base = [
        f"Article {i + 1}: Distinct insurance terms block Alpha-{i + 1}00 with reference ID REF-{i + 1:04d} and payout schedule."
        for i in range(6)
    ]
    pages_ins = pages_base[:3] + ["INSERTED SPECIAL RIDER ENDORSEMENT PAGE EXTRA-9999 WITH NEW PROVISIONS."] + pages_base[3:]
    pages_del = pages_base[:2] + pages_base[3:]

    res_ins = compare_pdf_bytes(
        _make_simple_native_pdf(pages_base),
        _make_simple_native_pdf(pages_ins),
        task_id="PM-S08", old_name="old.pdf", new_name="ins.pdf",
        verification_mode="strict", llm_enabled=False,
    )
    assert res_ins["summary"]["pageMappingSummary"]["ambiguousCount"] == 0
    assert any(p["relation"] == "added" and p["newPage"] == 4 for p in res_ins["pageMatches"])
    assert any(p["relation"] == "one_to_one" and p["oldPage"] == 4 and p["newPage"] == 5 for p in res_ins["pageMatches"])

    res_del = compare_pdf_bytes(
        _make_simple_native_pdf(pages_base),
        _make_simple_native_pdf(pages_del),
        task_id="PM-S09", old_name="old.pdf", new_name="del.pdf",
        verification_mode="strict", llm_enabled=False,
    )
    assert res_del["summary"]["pageMappingSummary"]["ambiguousCount"] == 0
    assert any(p["relation"] == "missing" and p["oldPage"] == 3 for p in res_del["pageMatches"])
    assert any(p["relation"] == "one_to_one" and p["oldPage"] == 4 and p["newPage"] == 3 for p in res_del["pageMatches"])


def test_gt_s10_s11_adjacent_swap_and_large_reorder() -> None:
    """S10 & S11: Adjacent swap and large-range reorder detect content association AND report page order change."""
    pages_base = [
        f"Chapter {i + 1:02d} Title UniqueCode-CH{i + 1:02d}99\nDetailed contractual obligation text unique to chapter {i + 1} with code K{i + 1:03d}."
        for i in range(18)
    ]
    # S10: Swap adjacent pages 5 & 6 (0-indexed 4 & 5)
    pages_swap = list(pages_base)
    pages_swap[4], pages_swap[5] = pages_swap[5], pages_swap[4]
    res_swap = compare_pdf_bytes(
        _make_simple_native_pdf(pages_base),
        _make_simple_native_pdf(pages_swap),
        task_id="PM-S10", old_name="old.pdf", new_name="swap.pdf",
        verification_mode="strict", llm_enabled=False,
    )
    assert res_swap["summary"]["pageMappingSummary"]["ambiguousCount"] == 0
    assert any(p.get("reordered") or (p["oldPage"] != p["newPage"] and p["relation"] == "one_to_one") for p in res_swap["pageMatches"])
    assert any(d["diffType"] == "page_structure" for d in res_swap["diffs"])

    # S11: Large reorder beyond diagonal band (move page 2 -> position 16)
    pages_big = [pages_base[0]] + pages_base[2:16] + [pages_base[1]] + pages_base[16:]
    res_big = compare_pdf_bytes(
        _make_simple_native_pdf(pages_base),
        _make_simple_native_pdf(pages_big),
        task_id="PM-S11", old_name="old.pdf", new_name="big.pdf",
        verification_mode="strict", llm_enabled=False,
    )
    assert res_big["summary"]["pageMappingSummary"]["ambiguousCount"] == 0
    assert any(p["oldPage"] == 2 and p["newPage"] == 16 and p["confident"] for p in res_big["pageMatches"])
    assert any(d["diffType"] == "page_structure" for d in res_big["diffs"])


def test_gt_s12_duplicate_pages_equal_vs_ambiguous() -> None:
    """S12: Equal-multiplicity identical duplicates resolve cleanly (F2); unequal duplicates stay Fail-Closed uncertain."""
    dup_body = "Common Legal Notice: All insured parties acknowledge statutory disclosure terms and privacy notice."
    # Equal multiplicity (2 identical pages on both sides, non-byte-identical PDFs via metadata)
    old_eq = _make_simple_native_pdf(["Cover Page Unique-A100", dup_body, dup_body, "Back Cover Unique-Z900"])
    doc_n = pymupdf.open(stream=old_eq, filetype="pdf")
    doc_n.set_metadata({"title": "Reserialized"})
    new_eq = doc_n.tobytes()
    doc_n.close()
    res_eq = compare_pdf_bytes(
        old_eq, new_eq, task_id="PM-S12-EQ", old_name="old.pdf", new_name="new.pdf",
        verification_mode="strict", llm_enabled=False,
    )
    assert res_eq["summary"]["pageMappingSummary"]["ambiguousCount"] == 0
    assert [(p["oldPage"], p["newPage"]) for p in res_eq["pageMatches"]] == [(1, 1), (2, 2), (3, 3), (4, 4)]

    # Unequal multiplicity / ambiguous duplicate (1 edited old vs 2 identical new) -> MUST stay uncertain!
    old_amb = _make_simple_native_pdf(["Cover Page Unique-A100", dup_body + " Extra old wording for score 0.8.", "Back Cover Unique-Z900"])
    new_amb = _make_simple_native_pdf(["Cover Page Unique-A100", dup_body, dup_body, "Back Cover Unique-Z900"])
    res_amb = compare_pdf_bytes(
        old_amb, new_amb, task_id="PM-S12-AMB", old_name="old.pdf", new_name="new.pdf",
        verification_mode="tolerant", llm_enabled=False,
    )
    assert res_amb["summary"]["pageMappingSummary"]["ambiguousCount"] >= 1
    unc = [d for d in res_amb["diffs"] if (d.get("evidence") or {}).get("kind") == "uncertain"]
    assert unc and unc[0]["evidence"].get("topCandidates")


def test_gt_s13_native_page_degraded_to_scanned_image() -> None:
    """S13: Native text page converted to scanned image aligns via cross-representation visual mapping."""
    pages = [
        "Cover Page Unique-A1001\nPolicy Contract Summary",
        "SECTION TWO: BENEFIT SCHEDULE\nSum Insured: 500,000.00 CNY\nWaiting Period: 90 Days\nCoverage Term: 20 Years",
        "Back Cover Unique-Z9009\nCustomer Service Hotline",
    ]
    old_pdf = _make_simple_native_pdf(pages)
    new_pdf = _make_scanned_copy_of_page(old_pdf, 1)  # Page 2 becomes scanned image

    old_doc = extract_document(old_pdf)
    new_doc = extract_document(new_pdf)
    od = pymupdf.open(stream=old_pdf, filetype="pdf")
    nd = pymupdf.open(stream=new_pdf, filetype="pdf")
    try:
        pairs = match_pages(old_doc["pages"], new_doc["pages"], strict_mode=True, old_doc_handle=od, new_doc_handle=nd)
    finally:
        od.close()
        nd.close()
    p2 = [p for p in pairs if p.get("oldPage") == 2 and p.get("newPage") == 2]
    assert p2 and p2[0]["relation"] == "one_to_one" and p2[0]["confident"] is True


def test_gt_s14_s15_header_change_and_image_position_shift() -> None:
    """S14 & S15: Header/page-no change and shifted embedded image retain real diffs without breaking mapping."""
    # S14: Header/page-no change on clause page
    old_h = _build_48p_synthetic_policy(clause_header_prefix="Policy Header V1")
    new_h = _build_48p_synthetic_policy(clause_header_prefix="Policy Header V2")
    res_h = compare_pdf_bytes(
        old_h, new_h, task_id="PM-S14", old_name="old.pdf", new_name="new.pdf",
        verification_mode="strict", llm_enabled=False,
    )
    assert res_h["summary"]["pageMappingSummary"]["ambiguousCount"] == 0
    assert len(res_h["pageMatches"]) == 48
    assert res_h["standardVerdict"] == "FAIL"

    # S15: Same 1-bit ImageMask drawn shifted by +6 pt in X
    def _build_shift(dx: float) -> bytes:
        doc = pymupdf.open()
        try:
            _attach_1bit_mask_page(doc, clause_idx=7, header_text="Clause Shift Test", mask_shift_x=dx)
            return doc.tobytes()
        finally:
            doc.close()

    res_s = compare_pdf_bytes(
        _build_shift(0.0), _build_shift(6.0), task_id="PM-S15", old_name="old.pdf", new_name="new.pdf",
        verification_mode="strict", llm_enabled=False,
    )
    assert res_s["summary"]["pageMappingSummary"]["ambiguousCount"] == 0
    assert res_s["standardVerdict"] == "FAIL"


def test_gt_s16_s17_s18_template_drift_damaged_page_and_unmatchable_page() -> None:
    """S16, S17, S18: Template drift falls back safely; damaged page -> unreadable; unrelated page -> never force-paired."""
    # S16: Template version drift (heading/layout revised, body content kept)
    old_t = _make_simple_native_pdf([
        "Template V1 Header\nPolicyNo: 8808123456\nThe insurer agrees to pay death benefit of 500,000 CNY per Article 3.",
    ])
    new_t = _make_simple_native_pdf([
        "Template V2 Modernized Header Banner\nPolicyNo: 8808123456\nThe insurer agrees to pay death benefit of 500,000 CNY per Article 3.",
    ])
    res_t = compare_pdf_bytes(
        old_t, new_t, task_id="PM-S16", old_name="v1.pdf", new_name="v2.pdf",
        verification_mode="strict", llm_enabled=False,
    )
    assert res_t["summary"]["pageMappingSummary"]["ambiguousCount"] == 0
    assert res_t["pageMatches"][0]["oldPage"] == 1 and res_t["pageMatches"][0]["newPage"] == 1

    # S17: Severely damaged/unreadable page (synthetic page dict with parse error) -> explicit unreadable!
    def _mk_dict(pno: int, text: str, *, err: str = "") -> dict[str, Any]:
        p: dict[str, Any] = {
            "pageNumber": pno, "width": 708.66, "height": 498.90, "rotation": 0,
            "normText": text, "rawText": text, "textExtractable": bool(text),
            "charCount": len(text), "imageCount": 0, "drawingCount": 0,
            "images": [], "tables": [], "blocks": [], "error": err,
        }
        refresh_page_features(p)
        return p

    old_dmg = [_mk_dict(1, "Cover Unique-A100"), _mk_dict(2, "", err="第 2 页内容流损坏无法解析")]
    new_dmg = [_mk_dict(1, "Cover Unique-A100"), _mk_dict(2, "", err="第 2 页内容流损坏无法解析")]
    pairs_dmg = match_pages(old_dmg, new_dmg, strict_mode=True)
    p2_dmg = [p for p in pairs_dmg if p.get("oldPage") == 2]
    assert p2_dmg and p2_dmg[0]["relation"] == "unreadable" and p2_dmg[0]["mappingStatus"] == "unreadable"

    # S18: Unmatchable completely unrelated pages -> missing + added (never blindly force-paired!)
    old_unm = [_mk_dict(1, "Cover Unique-A100"), _mk_dict(2, "Totally unrelated maritime shipping manifest XYZ-991122.")]
    new_unm = [_mk_dict(1, "Cover Unique-A100"), _mk_dict(2, "Completely different culinary recipe instructions ABC-445566.")]
    pairs_unm = match_pages(old_unm, new_unm, strict_mode=True)
    assert any(p["relation"] == "missing" and p["oldPage"] == 2 for p in pairs_unm)
    assert any(p["relation"] == "added" and p["newPage"] == 2 for p in pairs_unm)

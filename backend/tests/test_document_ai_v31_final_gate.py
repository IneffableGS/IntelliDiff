"""Final R&D Gate Adversarial Verification Suite for Document AI V3.1.

Tightly scoped high-value regression tests covering the 7 final-gate tracks:
- Track 2 (GATE-V31-02): Visual short-circuit safety (sub-pixel dot at low DPI -> 240 DPI confirm,
  low-contrast tiny text, thin colored lines, registration shift & non-overlap, hidden text vs image conflict).
- Track 3 (GATE-V31-01): 600 DPI 1-bit ImageMask 12 adversarial cases (nested q/Q fill/clip/ExtGState,
  Form XObject, draw z-order swap, Decode/polarity, CTM, CropBox, background change, strip boundary & tail rows).
- Track 5: Business L1/L2/L3 <-> Internal L0-L5 tier mapping & routing cost budgets.
- Track 6 (GATE-V31-03): Intranet acceptance tool safety (`--probe-use-layout-false` guard, offline import audit).
- Track 7: Late-response fencing token isolation (stale job cannot pollute subsequent task).
"""

from __future__ import annotations

import ast
import io
import json
import sys
import zlib
from pathlib import Path

import cv2
import numpy as np
import pymupdf
import pytest

from app.services.document_ai.imagemask_comparator import compare_imagemask_page_pair
from app.services.document_ai.orchestrator import atomic_merge_document_ai_section
from app.services.document_ai.protocol import DocumentAIMode, DocumentAIProfile
from app.services.document_ai.router_v2 import (
    BUSINESS_TO_INTERNAL_TIER_MAP,
    INTERNAL_TO_BUSINESS_TIER_MAP,
    VerificationTier,
    build_document_execution_plan,
)
from app.services.document_ai.visual_prescreen import prescreen_page_pair_visual

REPO_ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# Helpers for adversarial ImageMask PDF construction (zero real PII)
# ---------------------------------------------------------------------------

def _build_1bit_mask_bytes(width: int, height: int, *, black_rects: list[tuple[int, int, int, int]], invert_bits: bool = False) -> bytes:
    """Create packed 1-bit bitmap where default PDF `/Decode [0 1]` paints bit 0 as ink."""
    row_bytes = (width + 7) // 8
    # Default: all 1s = background (white), 0s = painted ink
    img = np.ones((height, width), dtype=np.uint8)
    for x0, y0, x1, y1 in black_rects:
        img[max(0, y0) : min(height, y1), max(0, x0) : min(width, x1)] = 0
    if invert_bits:
        img = 1 - img
    packed = np.packbits(img, axis=1, bitorder="big")
    assert packed.shape == (height, row_bytes)
    return packed.tobytes()


def _create_adv_imagemask_pdf(
    path: Path,
    *,
    width_pt: float = 595.0,
    height_pt: float = 420.0,
    mask_w: int = 515,  # non-multiple of 8 to test tail-bit masking!
    mask_h: int = 524,  # 2*256 + 12 rows to test strip boundary (255/256) and tail (<256)!
    black_rects: list[tuple[int, int, int, int]] | None = None,
    invert_bits: bool = False,
    decode_str: str = "0 1",
    mask_ctm: str = "595 0 0 420 0 0",
    paint_prefix: bytes = b"0 0 0 rg\n",
    outer_prefix: bytes = b"",
    use_nested_q: bool = False,
    with_bg: bool = True,
    bg_color_rgb: tuple[int, int, int] = (248, 245, 240),
    swap_bg_over_mask: bool = False,
    with_extgstate: bool = False,
    extgstate_in_outer: bool = False,
    with_clip: bool = False,
    clip_op: bytes = b"0 0 300 300 re W n\n",
    clip_in_outer: bool = False,
    cropbox: tuple[float, float, float, float] | None = None,
    with_form_xobject: bool = False,
    overlay_text: str = "",
    overlay_vector_rect: tuple[float, float, float, float] | None = None,
) -> Path:
    doc = pymupdf.open()
    page = doc.new_page(width=width_pt, height=height_pt)
    if cropbox is not None:
        page.set_cropbox(pymupdf.Rect(*cropbox))

    raw_mask = _build_1bit_mask_bytes(
        mask_w,
        mask_h,
        black_rects=black_rects or [(40, 40, 120, 60)],
        invert_bits=invert_bits,
    )
    mx = doc.get_new_xref()
    doc.update_object(
        mx,
        f"<< /Type /XObject /Subtype /Image /Width {mask_w} /Height {mask_h} "
        f"/BitsPerComponent 1 /ImageMask true /Decode [{decode_str}] >>",
    )
    doc.update_stream(mx, raw_mask, compress=True)

    xobj_entries = [f"/ImMask {mx} 0 R"]
    extgs_res = ""

    if with_bg:
        bg_arr = np.full((64, 64, 3), bg_color_rgb, dtype=np.uint8)
        bgx = doc.get_new_xref()
        doc.update_object(
            bgx,
            "<< /Type /XObject /Subtype /Image /Width 64 /Height 64 "
            "/BitsPerComponent 8 /ColorSpace /DeviceRGB >>",
        )
        doc.update_stream(bgx, bg_arr.tobytes(), compress=True)
        xobj_entries.append(f"/ImBg {bgx} 0 R")

    if with_extgstate:
        gsx = doc.get_new_xref()
        doc.update_object(gsx, "<< /Type /ExtGState /ca 0.65 /CA 0.65 >>")
        extgs_res = f" /ExtGState << /GS1 {gsx} 0 R >>"

    if with_form_xobject:
        fx = doc.get_new_xref()
        doc.update_object(
            fx,
            "<< /Type /XObject /Subtype /Form /BBox [0 0 100 100] /Resources << >> >>",
        )
        doc.update_stream(fx, b"q 0.9 0 0 rg 10 10 20 20 re f Q\n", compress=True)
        xobj_entries.append(f"/Fm1 {fx} 0 R")

    bg_draw = f"q {width_pt:.1f} 0 0 {height_pt:.1f} 0 0 cm /ImBg Do Q\n".encode("ascii") if with_bg else b""
    gs_cmd = b"/GS1 gs\n" if with_extgstate else b""
    clip_cmd = clip_op if with_clip else b""

    inner_mask = b""
    if not extgstate_in_outer:
        inner_mask += gs_cmd
    if not clip_in_outer:
        inner_mask += clip_cmd
    if use_nested_q:
        mask_draw = (
            b"q\n"
            + outer_prefix
            + (gs_cmd if extgstate_in_outer else b"")
            + (clip_cmd if clip_in_outer else b"")
            + b"q\n"
            + (paint_prefix if not outer_prefix else b"")
            + f"{mask_ctm} cm /ImMask Do\n".encode("ascii")
            + b"Q\nQ\n"
        )
    else:
        mask_draw = (
            b"q\n"
            + outer_prefix
            + inner_mask
            + paint_prefix
            + f"{mask_ctm} cm /ImMask Do\n".encode("ascii")
            + b"Q\n"
        )

    stream = bytearray()
    if swap_bg_over_mask:
        stream.extend(mask_draw)
        stream.extend(bg_draw)
    else:
        stream.extend(bg_draw)
        stream.extend(mask_draw)

    if with_form_xobject:
        stream.extend(b"q /Fm1 Do Q\n")

    if overlay_vector_rect is not None:
        vx0, vy0, vx1, vy1 = overlay_vector_rect
        stream.extend(
            f"q 0.9 0.2 0.2 rg {vx0:.1f} {vy0:.1f} {vx1 - vx0:.1f} {vy1 - vy0:.1f} re f Q\n".encode("ascii")
        )

    font_res = ""
    if overlay_text:
        fx_font = doc.get_new_xref()
        doc.update_object(fx_font, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
        font_res = f" /Font << /F1 {fx_font} 0 R >>"
        safe_txt = overlay_text.replace("(", "\\(").replace(")", "\\)")
        stream.extend(f"BT /F1 10 Tf 20 15 Td ({safe_txt}) Tj ET\n".encode("latin1"))

    cx = doc.get_new_xref()
    doc.update_object(cx, "<< >>")
    doc.update_stream(cx, bytes(stream), compress=True)
    doc.xref_set_key(page.xref, "Contents", f"{cx} 0 R")
    doc.xref_set_key(
        page.xref,
        "Resources",
        f"<< /XObject << {' '.join(xobj_entries)} >>{extgs_res}{font_res} >>",
    )
    doc.save(str(path))
    doc.close()
    return path


# ---------------------------------------------------------------------------
# Track 3 (GATE-V31-01): 12 Adversarial ImageMask Equivalence Cases
# ---------------------------------------------------------------------------

def test_gate_v31_01_imagemask_12_adversarial_cases(tmp_path: Path) -> None:
    base = _create_adv_imagemask_pdf(tmp_path / "base.pdf")

    # Case 1: Same mask stream, different paint fill color inherited across nested `q`
    c1_red_nested = _create_adv_imagemask_pdf(
        tmp_path / "c1_red_nested.pdf",
        outer_prefix=b"0.85 0.05 0.05 rg\n",
        use_nested_q=True,
    )
    r1 = compare_imagemask_page_pair(base, c1_red_nested, old_page_no=1, new_page_no=1)
    assert r1.fallback_to_visible_render is True
    assert "imagemask_paint_color_or_state_changed" in r1.fallback_reasons

    # Case 2: Same compressed stream, different /Decode [1 0] -> MUST NOT Stage-0 match; catches full-page inversion!
    c2_dec = _create_adv_imagemask_pdf(tmp_path / "c2_dec.pdf", decode_str="1 0")
    r2 = compare_imagemask_page_pair(base, c2_dec, old_page_no=1, new_page_no=1)
    assert r2.eligible is True and r2.exact_match is False and r2.comparison_mode == "NATIVE_1BIT_BITMAP_DIFF"
    # Non-binary /Decode [0.2 0.8] -> Fail-Closed fallback
    c2_nonbin = _create_adv_imagemask_pdf(tmp_path / "c2_nonbin.pdf", decode_str="0.2 0.8")
    r2b = compare_imagemask_page_pair(base, c2_nonbin, old_page_no=1, new_page_no=1)
    assert r2b.fallback_to_visible_render is True

    # Case 3: True polarity equivalence (inverted bits + /Decode [1 0] paints exact same ink -> BITMAP_EXACT)
    c3_equiv = _create_adv_imagemask_pdf(tmp_path / "c3_equiv.pdf", invert_bits=True, decode_str="1 0")
    r3 = compare_imagemask_page_pair(base, c3_equiv, old_page_no=1, new_page_no=1)
    assert r3.eligible is True and r3.exact_match is True and r3.comparison_mode == "NATIVE_1BIT_BITMAP_EXACT"

    # Case 4: Different CTM (shifted placement)
    c4_ctm = _create_adv_imagemask_pdf(tmp_path / "c4_ctm.pdf", mask_ctm="595 0 0 420 6 0")
    r4 = compare_imagemask_page_pair(base, c4_ctm, old_page_no=1, new_page_no=1)
    assert r4.fallback_to_visible_render is True

    # Case 5: Clipping path in outer `q` AND non-`W n` (`W f`) clipping
    c5_outer_clip = _create_adv_imagemask_pdf(
        tmp_path / "c5_clip_outer.pdf",
        use_nested_q=True,
        with_clip=True,
        clip_in_outer=True,
        clip_op=b"0 0 250 250 re W n\n",
    )
    r5 = compare_imagemask_page_pair(base, c5_outer_clip, old_page_no=1, new_page_no=1)
    assert r5.fallback_to_visible_render is True
    assert any("clipping_path" in x for x in r5.fallback_reasons)

    c5_wf = _create_adv_imagemask_pdf(
        tmp_path / "c5_clip_wf.pdf",
        with_clip=True,
        clip_op=b"0 0 250 250 re W f\n",
    )
    r5b = compare_imagemask_page_pair(base, c5_wf, old_page_no=1, new_page_no=1)
    assert r5b.fallback_to_visible_render is True

    # Case 6: CropBox change
    c6_crop = _create_adv_imagemask_pdf(tmp_path / "c6_crop.pdf", cropbox=(15, 15, 580, 405))
    r6 = compare_imagemask_page_pair(base, c6_crop, old_page_no=1, new_page_no=1)
    assert r6.fallback_to_visible_render is True and "cropbox_mismatch" in r6.fallback_reasons

    # Case 7: Form XObject nesting -> Fail-Closed fallback
    c7_form = _create_adv_imagemask_pdf(tmp_path / "c7_form.pdf", with_form_xobject=True)
    r7 = compare_imagemask_page_pair(base, c7_form, old_page_no=1, new_page_no=1)
    assert r7.fallback_to_visible_render is True
    assert any("form_xobject_present" in x for x in r7.fallback_reasons)

    # Case 8: Transparent ExtGState inherited from outer `q` -> Fail-Closed fallback
    c8_gs = _create_adv_imagemask_pdf(
        tmp_path / "c8_gs.pdf",
        use_nested_q=True,
        with_extgstate=True,
        extgstate_in_outer=True,
    )
    r8 = compare_imagemask_page_pair(base, c8_gs, old_page_no=1, new_page_no=1)
    assert r8.fallback_to_visible_render is True
    assert any("extgstate" in x for x in r8.fallback_reasons)

    # Case 9: Native text diff reported explicitly + opaque vector overlap triggers fallback
    c9_txt = _create_adv_imagemask_pdf(tmp_path / "c9_txt.pdf", overlay_text="Page 2 of 48")
    r9a = compare_imagemask_page_pair(base, c9_txt, old_page_no=1, new_page_no=1)
    assert r9a.exact_match is False and (r9a.fallback_to_visible_render or len(r9a.native_overlay_diff_bboxes_pdf) >= 1)

    c9_vec = _create_adv_imagemask_pdf(tmp_path / "c9_vec.pdf", overlay_vector_rect=(80, 80, 220, 140))
    r9b = compare_imagemask_page_pair(base, c9_vec, old_page_no=1, new_page_no=1)
    assert r9b.fallback_to_visible_render is True

    # Case 10: Image draw order (z-order) swapped so opaque background covers ImageMask -> MUST fallback!
    c10_zorder = _create_adv_imagemask_pdf(tmp_path / "c10_zorder.pdf", swap_bg_over_mask=True)
    r10 = compare_imagemask_page_pair(base, c10_zorder, old_page_no=1, new_page_no=1)
    assert r10.fallback_to_visible_render is True
    assert any("background_drawn_over_imagemask" in x or "draw_order" in x for x in r10.fallback_reasons)

    # Case 11: Page stationery background XObject changed -> MUST fallback!
    c11_bg = _create_adv_imagemask_pdf(tmp_path / "c11_bg.pdf", bg_color_rgb=(210, 225, 240))
    r11 = compare_imagemask_page_pair(base, c11_bg, old_page_no=1, new_page_no=1)
    assert r11.fallback_to_visible_render is True

    # Case 12: Identical stationery + tiny changes right on strip boundary (row 255-257) AND final tail (<256 rows, row 520)
    c12_boundary_and_tail = _create_adv_imagemask_pdf(
        tmp_path / "c12_tail.pdf",
        black_rects=[(40, 40, 120, 60), (200, 255, 204, 258), (508, 519, 514, 523)],
    )
    r12 = compare_imagemask_page_pair(base, c12_boundary_and_tail, old_page_no=1, new_page_no=1)
    assert r12.eligible is True and r12.exact_match is False and r12.comparison_mode == "NATIVE_1BIT_BITMAP_DIFF"
    assert len(r12.diff_bboxes_pdf) == 2
    # Verify coordinates are NOT y-inverted: strip boundary (~row 256/524 -> y ~ 205pt), tail (~row 520/524 -> y ~ 417pt)
    ys = sorted(b[1] for b in r12.diff_bboxes_pdf)
    assert 195.0 <= ys[0] <= 215.0
    assert 410.0 <= ys[1] <= 420.0


# ---------------------------------------------------------------------------
# Track 2 (GATE-V31-02): Visual Short-Circuit Adversarial Safety
# ---------------------------------------------------------------------------

def _make_vector_pdf(path: Path, *, draw_fn) -> Path:
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=300)
    draw_fn(page)
    doc.save(str(path))
    doc.close()
    return path


def test_gate_v31_02_visual_short_circuit_adversarial_safety(tmp_path: Path) -> None:
    # 1. Tiny sub-pixel dot / hairline that may soften at low DPI -> caught by 240 DPI confirmation
    p_base = _make_vector_pdf(
        tmp_path / "v_base.pdf",
        draw_fn=lambda pg: pg.insert_text((40, 80), "Amount 100000 00", fontsize=11),
    )
    p_dot = _make_vector_pdf(
        tmp_path / "v_dot.pdf",
        draw_fn=lambda pg: (
            pg.insert_text((40, 80), "Amount 100000 00", fontsize=11),
            pg.draw_rect(pymupdf.Rect(114.0, 79.0, 114.45, 79.45), color=(0, 0, 0), fill=(0, 0, 0)),
        ),
    )
    vr_dot = prescreen_page_pair_visual(p_base, p_dot, old_page_no=1, new_page_no=1, dpi=150, allow_imagemask_fast_path=False)
    assert vr_dot.exact_page_pixel_match is False
    assert vr_dot.ai_escalation_needed is True
    assert len(vr_dot.merged_diff_bboxes_pdf) >= 1

    # 2. Low-contrast tiny gray text (delta ~12-18) & thin colored line change
    p_lc_old = _make_vector_pdf(
        tmp_path / "lc_old.pdf",
        draw_fn=lambda pg: pg.insert_text((40, 100), "Rate 5.0%", fontsize=8, color=(0.90, 0.90, 0.90)),
    )
    p_lc_new = _make_vector_pdf(
        tmp_path / "lc_new.pdf",
        draw_fn=lambda pg: pg.insert_text((40, 100), "Rate 0.5%", fontsize=8, color=(0.90, 0.90, 0.90)),
    )
    vr_lc = prescreen_page_pair_visual(p_lc_old, p_lc_new, old_page_no=1, new_page_no=1, dpi=150, allow_imagemask_fast_path=False)
    assert vr_lc.ai_escalation_needed is True and len(vr_lc.merged_diff_bboxes_pdf) >= 1

    p_line_old = _make_vector_pdf(
        tmp_path / "ln_old.pdf",
        draw_fn=lambda pg: pg.draw_line((40, 140), (200, 140), color=(0.1, 0.3, 0.8), width=0.5),
    )
    p_line_new = _make_vector_pdf(
        tmp_path / "ln_new.pdf",
        draw_fn=lambda pg: pg.draw_line((40, 140), (200, 140), color=(0.8, 0.1, 0.1), width=0.5),
    )
    vr_ln = prescreen_page_pair_visual(p_line_old, p_line_new, old_page_no=1, new_page_no=1, dpi=150, allow_imagemask_fast_path=False)
    assert vr_ln.ai_escalation_needed is True and len(vr_ln.merged_diff_bboxes_pdf) >= 1

    # 3. Low-res exact match without >=200 DPI confirmation MUST NOT short-circuit in router_v2!
    vr_low_only = prescreen_page_pair_visual(
        p_base,
        p_base,
        old_page_no=1,
        new_page_no=1,
        dpi=120,
        allow_imagemask_fast_path=False,
        confirm_low_res_match_dpi=0,
    )
    assert vr_low_only.evidence_coverage_boundary == "LOW_RES_RENDER_PIXEL_EXACT_PRESCREEN_ONLY"
    assert vr_low_only.ai_escalation_needed is True
    assert vr_low_only.low_res_sufficient_for_final is False
    plan_low = build_document_execution_plan(
        task_id="T-LOWRES",
        result_json={
            "pageMatches": [{"oldPage": 1, "newPage": 1}],
            "oldPages": [{"pageNumber": 1, "textExtractable": False, "needsOcr": True}],
            "newPages": [{"pageNumber": 1, "textExtractable": False, "needsOcr": True}],
            "diffs": [],
        },
        mode=DocumentAIMode.SHADOW,
        active_profile=DocumentAIProfile.LIGHTWEIGHT,
        visual_prescreen_by_page={1: vr_low_only},
    )
    assert plan_low.planned_remote_calls >= 1  # Refused to short-circuit on <200 DPI!

    # 4. Hidden/healthy matching native text conflicting with visible image change -> MUST escalate!
    p_conflict_old = _make_vector_pdf(
        tmp_path / "conf_old.pdf",
        draw_fn=lambda pg: (
            pg.insert_text((40, 80), "Sum Insured 100,000.00", fontsize=11),
            pg.draw_rect(pymupdf.Rect(220, 60, 260, 90), color=(0.1, 0.1, 0.1), fill=(0.1, 0.1, 0.1)),
        ),
    )
    p_conflict_new = _make_vector_pdf(
        tmp_path / "conf_new.pdf",
        draw_fn=lambda pg: (
            pg.insert_text((40, 80), "Sum Insured 100,000.00", fontsize=11),
            pg.draw_rect(pymupdf.Rect(220, 60, 260, 90), color=(0.85, 0.05, 0.05), fill=(0.85, 0.05, 0.05)),
        ),
    )
    vr_conf = prescreen_page_pair_visual(p_conflict_old, p_conflict_new, old_page_no=1, new_page_no=1, dpi=150, allow_imagemask_fast_path=False)
    assert vr_conf.ai_escalation_needed is True
    plan_conf = build_document_execution_plan(
        task_id="T-CONFLICT",
        result_json={
            "pageMatches": [{"oldPage": 1, "newPage": 1}],
            "oldPages": [{"pageNumber": 1, "textExtractable": True, "charCount": 200, "nativeVerified": True}],
            "newPages": [{"pageNumber": 1, "textExtractable": True, "charCount": 200, "nativeVerified": True}],
            "diffs": [],  # Native text extracted identically on both sides!
        },
        mode=DocumentAIMode.SHADOW,
        active_profile=DocumentAIProfile.LIGHTWEIGHT,
        visual_prescreen_by_page={1: vr_conf},
    )
    assert plan_conf.planned_remote_calls >= 1


# ---------------------------------------------------------------------------
# Track 5: Explicit Business <-> Internal Tier Mapping & Cost Budgets
# ---------------------------------------------------------------------------

def test_gate_v31_tier_mapping_and_l3_budget_enforcement() -> None:
    # Every internal VerificationTier enum value has an explicit business tier mapping
    for tier in VerificationTier:
        assert tier.value in INTERNAL_TO_BUSINESS_TIER_MAP
    assert "L3_VL_CANDIDATE" in BUSINESS_TO_INTERNAL_TIER_MAP
    assert VerificationTier.L4_REMOTE_PADDLE_VL.value in BUSINESS_TO_INTERNAL_TIER_MAP["L3_VL_CANDIDATE"]

    # L3 budget enforcement: 3 complex pages with max_calls_per_task=1 truncates cleanly to manual review
    plan_vl = build_document_execution_plan(
        task_id="T-VL-BUDGET",
        result_json={
            "pageMatches": [{"oldPage": i, "newPage": i} for i in (1, 2, 3)],
            "oldPages": [{"pageNumber": i, "textExtractable": True, "charCount": 200, "nativeVerified": True} for i in (1, 2, 3)],
            "newPages": [{"pageNumber": i, "textExtractable": False, "needsOcr": True, "tables": [{"hasMergedCells": True}]} for i in (1, 2, 3)],
            "diffs": [],
        },
        mode=DocumentAIMode.SHADOW,
        active_profile=DocumentAIProfile.VL,
        max_pages_per_task=3,
        max_calls_per_task=1,
        is_sync_interactive=False,
    )
    assert plan_vl.planned_remote_calls == 1
    assert plan_vl.budget_truncated is True
    assert len(plan_vl.manual_review_units) >= 2


# ---------------------------------------------------------------------------
# Track 6 (GATE-V31-03): Intranet Tools Safety & Offline Bundle Import Parity
# ---------------------------------------------------------------------------

def test_gate_v31_03_intranet_tools_guardrails_and_offline_imports(tmp_path: Path) -> None:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    try:
        import collect_paddle_contract_evidence as cpe
    finally:
        if str(REPO_ROOT / "scripts") in sys.path:
            sys.path.remove(str(REPO_ROOT / "scripts"))

    # 1. --probe-use-layout-false MUST NOT run inside zero-inference read-only mode
    rc_readonly_mix = cpe.main([
        "--base-url", "http://127.0.0.1:8080",
        "--allowed-hosts", "127.0.0.1",
        "--probe-use-layout-false",
    ])
    assert rc_readonly_mix == 2

    # 2. --probe-use-layout-false MUST reject /ocr route
    dummy_png = tmp_path / "dummy.png"
    dummy_png.write_bytes(b"\x89PNG\r\n\x1a\n")
    rc_wrong_route = cpe.main([
        "--base-url", "http://127.0.0.1:8080",
        "--allowed-hosts", "127.0.0.1",
        "--with-sample-inference",
        "--sample-image", str(dummy_png),
        "--inference-route", "/ocr",
        "--probe-use-layout-false",
    ])
    assert rc_wrong_route == 2

    # 3. Missing --allowed-hosts MUST Fail-Closed (exit 2)
    rc_no_allow = cpe.main(["--base-url", "http://127.0.0.1:8080"])
    assert rc_no_allow == 2

    # 4. --host-only succeeds cleanly with 0 network calls
    out_host = tmp_path / "host.json"
    rc_host = cpe.main(["--host-only", "--out", str(out_host)])
    assert rc_host == 0
    payload = json.loads(out_host.read_text(encoding="utf-8"))
    assert payload["readOnly"] is True and payload["inferenceExecuted"] is False

    # 5. Verify ALL RUNTIME_SCRIPTS in build_civs_offline_packages.py have ZERO imports from RUNTIME_EXCLUDED_APP_SUBPATHS
    pkg_script = (REPO_ROOT / "scripts" / "build_civs_offline_packages.py").read_text(encoding="utf-8")
    tree_pkg = ast.parse(pkg_script)
    runtime_scripts: list[str] = []
    for node in tree_pkg.body:
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "RUNTIME_SCRIPTS":
                    runtime_scripts = list(ast.literal_eval(node.value))
    assert "verify_document_ai_intranet.py" in runtime_scripts
    assert "collect_paddle_contract_evidence.py" in runtime_scripts
    assert "profile_reference_pdf.py" in runtime_scripts
    assert "benchmark_document_ai_v3.py" not in runtime_scripts  # Dev-only research CLI stays excluded!

    for name in runtime_scripts:
        if not name.endswith(".py"):
            continue
        p = REPO_ROOT / "scripts" / name
        assert p.is_file(), f"Missing runtime script: {name}"
        t = ast.parse(p.read_text(encoding="utf-8"))
        for n in ast.walk(t):
            if isinstance(n, ast.ImportFrom) and n.module:
                assert "document_ai.evaluation" not in n.module, f"{name} illegally imports excluded evaluation/"
            elif isinstance(n, ast.Import):
                for a in n.names:
                    assert "document_ai.evaluation" not in a.name, f"{name} illegally imports excluded evaluation/"


# ---------------------------------------------------------------------------
# Track 7: Late Model Response Fencing Isolation
# ---------------------------------------------------------------------------

def test_gate_v31_late_response_fencing_cannot_pollute_newer_task(tmp_path: Path) -> None:
    class _FakeRow:
        def __init__(self, result_json: dict):
            self.id = "TASK-FENCE"
            self.result_json = result_json
            self.updated_at = None

    class _FakeSession:
        def __init__(self, row: _FakeRow):
            self.row = row
            self.committed = 0
            self.rolled_back = 0

        def load_for_update(self, _tid: str):
            return self.row

        def flush(self):
            pass

        def commit(self):
            self.committed += 1

        def rollback(self):
            self.rolled_back += 1

    # Newer job DAJ-NEW (fencingToken=2) is already persisted
    row = _FakeRow(
        {
            "verdict": "不一致",
            "verdictCode": "HAS_DIFFERENCES",
            "diffs": [{"id": "d1"}],
            "coreChecks": [],
            "documentAi": {
                "job": {"jobId": "DAJ-NEW", "fencingToken": 2, "status": "COMPLETED"},
                "results": [{"unitId": "U-NEW", "ok": True}],
            },
        }
    )
    sess = _FakeSession(row)
    lock_p = tmp_path / "fence.lock"

    # Stale worker from DAJ-OLD (fencingToken=1) arrives late -> MUST BE REJECTED without mutating newer job!
    applied, _ = atomic_merge_document_ai_section(
        sess,
        "TASK-FENCE",
        lambda _prev: {"job": {"jobId": "DAJ-OLD", "fencingToken": 1, "status": "COMPLETED"}, "results": [{"unitId": "STALE"}]},
        lock_file_path=lock_p,
        expected_job_id="DAJ-OLD",
        expected_fencing_token=1,
        commit=True,
    )
    assert applied is False
    assert row.result_json["documentAi"]["job"]["jobId"] == "DAJ-NEW"
    assert row.result_json["documentAi"]["results"][0]["unitId"] == "U-NEW"

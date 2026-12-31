"""High-Precision Low-Resource 600 DPI 1-Bit ImageMask Comparator (Phase 1, Section 5.3).

Designed specifically for real Chinese insurance policy PDFs where standard insurance clauses
(e.g., 34 of 48 pages in REF-POLICY-001) are encoded as 600 DPI 1-bit `/ImageMask true`
XObjects (~6066x4291 px) composited over a shared stationery background XObject plus minimal
native header/footer chrome.

Layered execution path (Section 5.3):
  1. Object & paint-semantics fingerprint (dimensions, `/ImageMask`, `/Decode`, `/SMask`,
     `/ColorSpace`, placement CTM, `CropBox`, paint fill color, `ExtGState`, clipping).
  2. Visible-semantics equivalence verification across BOTH pages:
     - Non-mask background XObjects (shared stationery) must match in placement, CTM,
       colorspace, SMask, and raw stream SHA-256.
     - Native text spans & vector drawings must have no opaque occlusion over the mask and
       must either match identically or be explicitly reported as non-mask overlay diffs.
     - If equivalence CANNOT be proven (changed stationery background, different paint color,
       SMask/alpha, clipping/CTM divergence, opaque vector occlusion, multiple conflicting
       masks), Fail-Closed immediately to `FALLBACK_VISIBLE_RENDER`.
  3. Native 1-bit binary comparison:
     - Stage 0 (zero decode): identical raw compressed stream + identical paint/filter/decode
       metadata -> bit-exact match at native 600 DPI (~1ms, <0.2 MB RAM).
     - Stage 1 (packed 1-bit row-block XOR, zero RGB expansion): compares 256-row strips
       directly on packed 1-bit bytes (~3.25 MB vs 78 MB RGB -> ~24x less memory!), normalizes
       `/Decode [1 0]` polarity, masks trailing padding bits, and maps changed clusters back
       to exact PDF point bboxes for targeted L2 OCR / L3 VL ROI extraction.

NEVER concludes full-page consistency from ImageMask bytes alone without verifying background
XObjects, paint semantics, geometry, and overlapping text/vector layers.
"""

from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from app.services.document_ai.profiler import _bbox_area, _bbox_intersection_area, _merge_rects, _round_bbox

_DECODE_RE = re.compile(r"/Decode\s*\[\s*([0-9.\-+]+)\s+([0-9.\-+]+)\s*\]")
_FILTER_RE = re.compile(r"/Filter\s*(\[[^\]]+\]|/[A-Za-z0-9]+)")
_DECODE_PARMS_RE = re.compile(r"/DecodeParms\s*(<<[^>]*>>|\[[^\]]+\]|\d+\s+\d+\s+R)")

# Graphics state operators in PDF content streams that affect painted appearance
_STREAM_OP_RE = re.compile(
    rb"(?:"
    rb"(?P<push>(?:^|[\s\[\]<>()/%])q(?=$|[\s\[\]<>()/%]))|"
    rb"(?P<pop>(?:^|[\s\[\]<>()/%])Q(?=$|[\s\[\]<>()/%]))|"
    rb"(?P<do>/([A-Za-z0-9._+-]+)\s+Do(?=$|[\s\[\]<>()/%]))|"
    rb"(?P<gs>/([A-Za-z0-9._+-]+)\s+gs(?=$|[\s\[\]<>()/%]))|"
    rb"(?P<cs>/([A-Za-z0-9._+-]+)\s+cs(?=$|[\s\[\]<>()/%]))|"
    rb"(?P<fill>(?:[0-9.\-+]+(?:\s+[0-9.\-+]+){0,3})\s+(?:rg|g|k|scn?)(?=$|[\s\[\]<>()/%]))|"
    rb"(?P<clip>(?:^|[\s\[\]<>()/%])W\*?(?=$|[\s\[\]<>()/%]))|"
    rb"(?P<bt>(?:^|[\s\[\]<>()/%])BT(?=$|[\s\[\]<>()/%]))|"
    rb"(?P<path>(?:^|[\s\[\]<>()/%])(?:f\*?|F|S|s|B\*?|b\*?)(?=$|[\s\[\]<>()/%]))"
    rb")"
)
_DO_RE = re.compile(rb"/([A-Za-z0-9._+-]+)\s+Do\b")
_FILL_COLOR_RE = re.compile(
    rb"(?:([0-9.\-+]+)\s+([0-9.\-+]+)\s+([0-9.\-+]+)\s+rg|"
    rb"([0-9.\-+]+)\s+g|"
    rb"([0-9.\-+]+)\s+([0-9.\-+]+)\s+([0-9.\-+]+)\s+([0-9.\-+]+)\s+k|"
    rb"([0-9.\-+]+(?:\s+[0-9.\-+]+)*)\s+scn?)\b"
)
_GS_RE = re.compile(rb"/([A-Za-z0-9._+-]+)\s+gs\b")
_CLIP_RE = re.compile(rb"(?:^|\s)(W\*?)\s+(?:n|f\*?|F|S|s|B\*?|b\*?)\b")


@dataclass(frozen=True)
class ImageMaskObjectSpec:
    xref: int
    name: str
    width_px: int
    height_px: int
    bpc: int
    bbox_pdf: tuple[float, float, float, float]
    transform: tuple[float, ...]
    decode: tuple[float, float]
    filter_spec: str
    decode_parms_spec: str
    raw_stream_sha256: str
    paint_state_fingerprint: str
    has_smask: bool
    has_clipping_before_do: bool
    has_extgstate_before_do: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "xref": self.xref,
            "name": self.name,
            "widthPx": self.width_px,
            "heightPx": self.height_px,
            "bpc": self.bpc,
            "bboxPdf": _round_bbox(self.bbox_pdf),
            "decode": [self.decode[0], self.decode[1]],
            "filter": self.filter_spec,
            "rawStreamSha256": self.raw_stream_sha256[:16],
            "paintStateFingerprint": self.paint_state_fingerprint[:16],
            "hasSmask": self.has_smask,
        }


@dataclass(frozen=True)
class BackgroundXObjectSpec:
    xref: int
    name: str
    width_px: int
    height_px: int
    bpc: int
    colorspace: str
    bbox_pdf: tuple[float, float, float, float]
    transform: tuple[float, ...]
    decode: tuple[float, ...]
    filter_spec: str
    decode_parms_spec: str
    paint_state_fingerprint: str
    has_smask: bool
    has_clipping_before_do: bool
    has_extgstate_before_do: bool
    raw_stream_sha256: str


@dataclass(frozen=True)
class ImageMaskComparisonResult:
    eligible: bool
    fallback_to_visible_render: bool
    fallback_reasons: tuple[str, ...]
    comparison_mode: str  # NATIVE_1BIT_STREAM_EXACT | NATIVE_1BIT_BITMAP_EXACT | NATIVE_1BIT_BITMAP_DIFF | FALLBACK_VISIBLE_RENDER
    exact_match: bool
    native_resolution_dpi: float
    masks_compared: int
    shared_backgrounds_reused: int
    changed_pixel_strips: int
    diff_bboxes_pdf: list[tuple[float, float, float, float]]
    native_overlay_diff_bboxes_pdf: list[tuple[float, float, float, float]]
    page_width_pt: float
    page_height_pt: float
    old_mask_fingerprints: list[dict[str, Any]]
    new_mask_fingerprints: list[dict[str, Any]]
    elapsed_ms: float
    estimated_rgb_bytes_avoided: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "eligible": self.eligible,
            "fallbackToVisibleRender": self.fallback_to_visible_render,
            "fallbackReasons": list(self.fallback_reasons),
            "comparisonMode": self.comparison_mode,
            "exactMatch": self.exact_match,
            "nativeResolutionDpi": round(self.native_resolution_dpi, 1),
            "masksCompared": self.masks_compared,
            "sharedBackgroundsReused": self.shared_backgrounds_reused,
            "changedPixelStrips": self.changed_pixel_strips,
            "diffBboxesPdf": [_round_bbox(b) for b in self.diff_bboxes_pdf],
            "nativeOverlayDiffBboxesPdf": [_round_bbox(b) for b in self.native_overlay_diff_bboxes_pdf],
            "pageWidthPt": round(self.page_width_pt, 2),
            "pageHeightPt": round(self.page_height_pt, 2),
            "oldMaskFingerprints": list(self.old_mask_fingerprints),
            "newMaskFingerprints": list(self.new_mask_fingerprints),
            "elapsedMs": round(self.elapsed_ms, 2),
            "estimatedRgbBytesAvoided": self.estimated_rgb_bytes_avoided,
        }


def _strip_pdf_comments_and_strings(raw: bytes) -> bytes:
    """Replace PDF comments (`%...`) and literal strings (`(...)`) with spaces so operator scanning never false-matches."""
    out = bytearray(len(raw))
    i = 0
    n = len(raw)
    paren_depth = 0
    while i < n:
        ch = raw[i]
        if paren_depth > 0:
            if ch == 0x5C and i + 1 < n:  # backslash escape inside (...)
                out[i] = 0x20
                out[i + 1] = 0x20
                i += 2
                continue
            if ch == 0x28:  # (
                paren_depth += 1
            elif ch == 0x29:  # )
                paren_depth -= 1
            out[i] = 0x20
            i += 1
            continue
        if ch == 0x25:  # % comment until newline
            while i < n and raw[i] not in (0x0A, 0x0D):
                out[i] = 0x20
                i += 1
            continue
        if ch == 0x28:  # ( start literal string
            paren_depth = 1
            out[i] = 0x20
            i += 1
            continue
        out[i] = ch
        i += 1
    return bytes(out)


def _extract_paint_states_and_draw_order(
    page: Any,
) -> tuple[dict[str, tuple[str, bool, bool]], list[str], list[str]]:
    """Full-stream `q`/`Q` graphics-state stack walker capturing inherited fill/clip/ExtGState and exact draw order.

    Fixes GATE-V31-01:
    - Preserves outer `q` fill colors (`rg`/`g`/`k`/`sc`/`scn`/`cs`), clipping (`W`/`W*`),
      and `ExtGState` (`/GS gs`) across nested `q ... /Im Do Q` blocks (no 2KB truncation).
    - Records exact XObject `Do` order and coarse `DO`/`TEXT`/`PATH` layer z-order sequence.
    """
    try:
        raw_stream = page.read_contents() or b""
    except Exception:
        return {}, [], []
    if not raw_stream:
        return {}, [], []

    cleaned = _strip_pdf_comments_and_strings(raw_stream)
    stack: list[dict[str, Any]] = [
        {"fill": "default_black", "cs": "default", "gs": [], "clip": False}
    ]
    states: dict[str, tuple[str, bool, bool]] = {}
    do_order: list[str] = []
    layer_events: list[str] = []

    for m in _STREAM_OP_RE.finditer(cleaned):
        if m.group("push"):
            top = stack[-1]
            stack.append(
                {
                    "fill": top["fill"],
                    "cs": top["cs"],
                    "gs": list(top["gs"]),
                    "clip": bool(top["clip"]),
                }
            )
        elif m.group("pop"):
            if len(stack) > 1:
                stack.pop()
        elif m.group("cs"):
            cs_tok = m.group("cs").decode("latin1", errors="ignore").strip()
            stack[-1]["cs"] = cs_tok
        elif m.group("fill"):
            f_tok = re.sub(r"\s+", " ", m.group("fill").decode("latin1", errors="ignore").strip())
            stack[-1]["fill"] = f_tok
        elif m.group("gs"):
            gs_tok = m.group("gs").decode("latin1", errors="ignore").strip()
            stack[-1]["gs"].append(gs_tok)
        elif m.group("clip"):
            stack[-1]["clip"] = True
        elif m.group("bt"):
            if not layer_events or layer_events[-1] != "TEXT":
                layer_events.append("TEXT")
        elif m.group("path"):
            if not layer_events or layer_events[-1] != "PATH":
                layer_events.append("PATH")
        elif m.group("do"):
            do_raw = m.group("do").decode("latin1", errors="ignore").strip()
            xname = do_raw.split()[0].lstrip("/")
            top = stack[-1]
            has_gs = bool(top["gs"])
            has_clip = bool(top["clip"])
            fp = hashlib.sha256(
                f"cs={top['cs']}|fill={top['fill']}|gs={','.join(top['gs'])}|clip={int(has_clip)}".encode("utf-8")
            ).hexdigest()
            if xname in states:
                prev_fp, prev_clip, prev_gs = states[xname]
                comb = hashlib.sha256(f"{prev_fp}|{fp}".encode("ascii")).hexdigest()
                states[xname] = (comb, prev_clip or has_clip, prev_gs or has_gs)
            else:
                states[xname] = (fp, has_clip, has_gs)
            do_order.append(xname)
            layer_events.append(f"DO:{xname}")

    return states, do_order, layer_events


def _extract_paint_states_by_xobject_name(page: Any) -> dict[str, tuple[str, bool, bool]]:
    """Backward-compatible helper delegating to full-stream `q`/`Q` stack walker."""
    states, _do_order, _layers = _extract_paint_states_and_draw_order(page)
    return states


def _inspect_page_layers(
    doc: Any,
    page: Any,
) -> tuple[
    list[ImageMaskObjectSpec],
    list[BackgroundXObjectSpec],
    list[tuple[str, tuple[float, float, float, float], str]],
    list[tuple[tuple[float, float, float, float], str]],
    list[str],
    list[str],
]:
    """Extract 1-bit ImageMask specs, background XObjects, native text spans, drawings, draw order, and unsafe cues."""
    import pymupdf

    unsafe: list[str] = []

    # GATE-V31-01 Case #7: Nested Form XObjects cannot be proven equivalent without recursive stream evaluation -> Fail-Closed!
    try:
        form_xobjs = list(page.get_xobjects() or [])
        if form_xobjs:
            unsafe.append(f"form_xobject_present:{len(form_xobjs)}")
    except Exception:
        unsafe.append("unreadable_form_xobjects")

    # Annotations or page transparency /Group may alter visible appearance -> Fail-Closed!
    try:
        annots = list(page.annots() or [])
        if annots:
            unsafe.append(f"page_annotations_present:{len(annots)}")
    except Exception:
        unsafe.append("unreadable_page_annots")
    try:
        page_obj_str = doc.xref_object(page.xref, compressed=False)
        if "/Group" in page_obj_str:
            unsafe.append("page_transparency_group_present")
    except Exception:
        pass

    # Map xref -> XObject resource name from page.get_images(full=True)
    name_by_xref: dict[int, str] = {}
    smask_by_xref: dict[int, bool] = {}
    for im in page.get_images(full=True) or []:
        ixref = int(im[0])
        if len(im) > 1 and im[1]:
            smask_by_xref[ixref] = True
        if len(im) > 7 and im[7]:
            name_by_xref[ixref] = str(im[7])

    paint_states, do_order, layer_events = _extract_paint_states_and_draw_order(page)

    masks: list[ImageMaskObjectSpec] = []
    bgs: list[BackgroundXObjectSpec] = []
    mask_names: set[str] = set()
    bg_by_name: dict[str, BackgroundXObjectSpec] = {}
    mask_by_name: dict[str, ImageMaskObjectSpec] = {}

    for info in page.get_image_info(xrefs=True) or []:
        xref = int(info.get("xref") or 0)
        bb_raw = info.get("bbox")
        if not bb_raw or len(bb_raw) != 4:
            continue
        bb = (float(bb_raw[0]), float(bb_raw[1]), float(bb_raw[2]), float(bb_raw[3]))
        if (bb[2] - bb[0]) < 1.0 or (bb[3] - bb[1]) < 1.0:
            continue
        w_px = int(info.get("width") or 0)
        h_px = int(info.get("height") or 0)
        bpc = int(info.get("bpc") or 0)
        cs = str(info.get("cs-name") or info.get("colorspace") or "None")
        tf_raw = info.get("transform") or ()
        tf = tuple(round(float(v), 3) for v in tf_raw) if isinstance(tf_raw, (list, tuple)) else ()

        if xref <= 0:
            unsafe.append("inline_image_without_xref")
            continue

        try:
            obj_str = doc.xref_object(xref, compressed=False)
        except Exception:
            unsafe.append(f"unreadable_xobject_dict_{xref}")
            continue

        is_img_mask = "/ImageMask true" in obj_str
        has_smask = bool(smask_by_xref.get(xref, False) or "/SMask" in obj_str or "/Mask" in obj_str)
        try:
            raw_bytes = doc.xref_stream_raw(xref) or b""
            raw_sha = hashlib.sha256(raw_bytes).hexdigest()
        except Exception:
            raw_sha = ""
            unsafe.append(f"unreadable_raw_stream_{xref}")

        m_flt = _FILTER_RE.search(obj_str)
        flt_spec = re.sub(r"\s+", " ", m_flt.group(1)).strip() if m_flt else "NONE"
        m_dp = _DECODE_PARMS_RE.search(obj_str)
        dp_spec = re.sub(r"\s+", " ", m_dp.group(1)).strip() if m_dp else ""
        xname = name_by_xref.get(xref, "")
        p_fp, has_clip, has_gs = paint_states.get(xname, ("unknown_paint_state", False, False))

        if is_img_mask:
            if bpc != 1:
                unsafe.append(f"imagemask_non_1bit_bpc_{bpc}")
            m_dec = _DECODE_RE.search(obj_str)
            decode = (float(m_dec.group(1)), float(m_dec.group(2))) if m_dec else (0.0, 1.0)
            if decode not in {(0.0, 1.0), (1.0, 0.0)}:
                unsafe.append(f"imagemask_non_binary_decode_{decode}")

            if p_fp == "unknown_paint_state":
                unsafe.append(f"unmapped_paint_state_{xref}")
            if has_smask:
                unsafe.append(f"imagemask_with_smask_{xref}")
            if has_gs:
                unsafe.append(f"imagemask_with_extgstate_{xref}")
            if has_clip:
                unsafe.append(f"imagemask_with_clipping_path_{xref}")

            # Reject rotated/skewed/flipped CTM on mask
            if len(tf) >= 4 and (abs(tf[1]) > 1e-3 or abs(tf[2]) > 1e-3 or tf[0] < 0 or tf[3] < 0):
                unsafe.append(f"imagemask_non_axis_aligned_ctm_{xref}")

            spec_m = ImageMaskObjectSpec(
                xref=xref,
                name=xname,
                width_px=w_px,
                height_px=h_px,
                bpc=bpc,
                bbox_pdf=bb,
                transform=tf,
                decode=decode,
                filter_spec=flt_spec,
                decode_parms_spec=dp_spec,
                raw_stream_sha256=raw_sha,
                paint_state_fingerprint=p_fp,
                has_smask=has_smask,
                has_clipping_before_do=has_clip,
                has_extgstate_before_do=has_gs,
            )
            masks.append(spec_m)
            if xname:
                mask_names.add(xname)
                mask_by_name[xname] = spec_m
        else:
            dec_all = re.search(r"/Decode\s*\[([^\]]+)\]", obj_str)
            bg_decode = tuple(float(tok) for tok in re.findall(r"[0-9.\-+]+", dec_all.group(1))) if dec_all else ()
            if has_gs:
                unsafe.append(f"background_with_extgstate_{xref}")
            if has_clip:
                unsafe.append(f"background_with_clipping_path_{xref}")
            spec_b = BackgroundXObjectSpec(
                xref=xref,
                name=xname,
                width_px=w_px,
                height_px=h_px,
                bpc=bpc,
                colorspace=cs,
                bbox_pdf=bb,
                transform=tf,
                decode=bg_decode,
                filter_spec=flt_spec,
                decode_parms_spec=dp_spec,
                paint_state_fingerprint=p_fp,
                has_smask=has_smask,
                has_clipping_before_do=has_clip,
                has_extgstate_before_do=has_gs,
                raw_stream_sha256=raw_sha,
            )
            bgs.append(spec_b)
            if xname:
                bg_by_name[xname] = spec_b

    # GATE-V31-01 Case #10: Verify no opaque background XObject overlapping a mask is drawn AFTER that mask!
    seen_masks_in_order: list[ImageMaskObjectSpec] = []
    for xname in do_order:
        if xname in mask_by_name:
            seen_masks_in_order.append(mask_by_name[xname])
        elif xname in bg_by_name and seen_masks_in_order:
            bg_spec = bg_by_name[xname]
            for prev_m in seen_masks_in_order:
                if _bbox_intersection_area(bg_spec.bbox_pdf, prev_m.bbox_pdf) > 25.0:
                    unsafe.append("background_drawn_over_imagemask")

    # Canonical z-order signature (independent of arbitrary XObject resource names!)
    canonical_layer_sig: list[str] = []
    for ev in layer_events:
        if ev.startswith("DO:"):
            xn = ev[3:]
            if xn in mask_by_name:
                mk = mask_by_name[xn]
                canonical_layer_sig.append(f"MASK:{_round_bbox(mk.bbox_pdf)}")
            elif xn in bg_by_name:
                bg = bg_by_name[xn]
                canonical_layer_sig.append(f"BG:{_round_bbox(bg.bbox_pdf)}")
            else:
                canonical_layer_sig.append(f"UNKNOWN_DO:{xn}")
                unsafe.append(f"unknown_do_operator_{xn}")
        else:
            canonical_layer_sig.append(ev)

    # Native text spans (strip TEXT_PRESERVE_IMAGES so 26MP masks are NEVER decoded!)
    text_flags = (
        getattr(pymupdf, "TEXT_PRESERVE_WHITESPACE", 2)
        | getattr(pymupdf, "TEXT_PRESERVE_LIGATURES", 1)
    )
    tdict = page.get_text("dict", flags=text_flags) or {}
    text_items: list[tuple[str, tuple[float, float, float, float], str]] = []
    for blk in tdict.get("blocks") or []:
        if int(blk.get("type", 0)) != 0:
            continue
        for ln in blk.get("lines") or []:
            for sp in ln.get("spans") or []:
                txt = str(sp.get("text") or "")
                sbb = sp.get("bbox")
                if not txt.strip() or not sbb or len(sbb) != 4:
                    continue
                bb_t = (round(float(sbb[0]), 1), round(float(sbb[1]), 1), round(float(sbb[2]), 1), round(float(sbb[3]), 1))
                style_fp = f"{sp.get('font')}|{round(float(sp.get('size') or 0.0), 1)}|{int(sp.get('color') or 0)}"
                text_items.append((txt, bb_t, style_fp))

    # Vector drawings (check for opaque fills covering mask regions!)
    draw_items: list[tuple[tuple[float, float, float, float], str]] = []
    for dr in page.get_drawings() or []:
        r = dr.get("rect")
        if r is None:
            continue
        dbb = (round(float(r.x0), 1), round(float(r.y0), 1), round(float(r.x1), 1), round(float(r.y1), 1))
        fill = dr.get("fill")
        stroke = dr.get("color")
        opacity = dr.get("fill_opacity", 1.0)
        sig = f"f={fill}|s={stroke}|op={opacity}|n={len(dr.get('items') or [])}"
        draw_items.append((dbb, sig))
        if fill is not None:
            # Check if an opaque vector fill covers a significant portion of a mask
            for mk in masks:
                inter = _bbox_intersection_area(dbb, mk.bbox_pdf)
                if inter > 25.0 and inter < 0.98 * max(1.0, _bbox_area(mk.bbox_pdf)):
                    unsafe.append("opaque_vector_overlaps_imagemask")

    # Sort deterministically by placement bbox
    masks.sort(key=lambda m: (round(m.bbox_pdf[1], 1), round(m.bbox_pdf[0], 1), -m.width_px * m.height_px))
    bgs.sort(key=lambda b: (round(b.bbox_pdf[1], 1), round(b.bbox_pdf[0], 1), b.width_px, b.height_px))
    text_items.sort()
    draw_items.sort()
    return masks, bgs, text_items, draw_items, canonical_layer_sig, list(dict.fromkeys(unsafe))


def _decode_1bit_packed_rows(doc: Any, spec: ImageMaskObjectSpec) -> np.ndarray | None:
    """Decode a 1-bit ImageMask into exact packed uint8 rows `(H, (W+7)//8)` with normalized polarity.

    Polarity is normalized so `1` bit = painted foreground ink, `0` bit = transparent background:
    - PDF `/Decode [0 1]` (default): sample bit `0` is painted -> invert (`^ 0xFF`) so `1` = ink.
    - PDF `/Decode [1 0]`: sample bit `1` is painted -> keep as-is so `1` = ink.
    Trailing unused bits in the final byte of every row are zero-masked.
    """
    import pymupdf

    w, h = spec.width_px, spec.height_px
    row_bytes = (w + 7) // 8
    expected_len = h * row_bytes
    if w <= 0 or h <= 0 or expected_len <= 0:
        return None

    arr: np.ndarray | None = None
    # Fast zero-RGB path for FlateDecode / raw streams: direct PyMuPDF `xref_stream`!
    if "FlateDecode" in spec.filter_spec or spec.filter_spec == "NONE":
        try:
            raw = doc.xref_stream(spec.xref)
            if raw is not None and len(raw) == expected_len:
                arr = np.frombuffer(raw, dtype=np.uint8).reshape(h, row_bytes)
        except Exception:
            arr = None

    # Fallback for CCITTFaxDecode / JBIG2Decode: single-channel Pixmap (1 byte/px -> packbits in chunks)
    if arr is None:
        try:
            pix = pymupdf.Pixmap(doc, spec.xref)
            if pix.width == w and pix.height == h and pix.n == 1:
                gray = np.frombuffer(pix.samples, dtype=np.uint8).reshape(h, w)
                # Pack into 1-bit strips to keep peak RAM bounded!
                packed = np.empty((h, row_bytes), dtype=np.uint8)
                for y0 in range(0, h, 256):
                    y1 = min(h, y0 + 256)
                    bits = (gray[y0:y1] > 127).astype(np.uint8)
                    packed[y0:y1] = np.packbits(bits, axis=1, bitorder="big")
                arr = packed
                # Note: MuPDF Pixmap already applies Decode into 0..255 brightness; mark directly
                tail_bits = w % 8
                if tail_bits:
                    tail_mask = np.uint8((0xFF << (8 - tail_bits)) & 0xFF)
                    arr[:, -1] &= tail_mask
                return arr
        except Exception:
            return None

    if arr is None:
        return None

    # Normalize PDF Decode polarity when reading raw stream bytes
    invert_for_ink = spec.decode[0] < spec.decode[1]  # [0, 1] -> bit 0 is painted
    tail_bits = w % 8
    tail_mask = np.uint8((0xFF << (8 - tail_bits)) & 0xFF) if tail_bits else np.uint8(0xFF)

    if invert_for_ink or tail_bits:
        out = np.empty_like(arr)
        for y0 in range(0, h, 256):
            y1 = min(h, y0 + 256)
            strip = np.bitwise_xor(arr[y0:y1], np.uint8(0xFF)) if invert_for_ink else arr[y0:y1].copy()
            if tail_bits:
                strip[:, -1] &= tail_mask
            out[y0:y1] = strip
        return out
    return arr


def _compare_1bit_packed_arrays_to_pdf_boxes(
    arr_a: np.ndarray,
    arr_b: np.ndarray,
    *,
    width_px: int,
    height_px: int,
    bbox_pdf: tuple[float, float, float, float],
    strip_rows: int = 256,
    col_bucket_bytes: int = 16,
) -> tuple[int, list[tuple[float, float, float, float]]]:
    """Compare two packed 1-bit arrays in 256-row strips (zero full-frame XOR buffer!) -> PDF bboxes."""
    if arr_a.shape != arr_b.shape:
        return 1, [bbox_pdf]

    bw = max(1e-6, bbox_pdf[2] - bbox_pdf[0])
    bh = max(1e-6, bbox_pdf[3] - bbox_pdf[1])
    sx = bw / float(max(1, width_px))
    sy = bh / float(max(1, height_px))

    changed_strips = 0
    boxes: list[tuple[float, float, float, float]] = []
    n_rows, n_bytes = arr_a.shape

    for y0 in range(0, n_rows, strip_rows):
        y1 = min(n_rows, y0 + strip_rows)
        xor_strip = np.bitwise_xor(arr_a[y0:y1], arr_b[y0:y1])
        if not np.any(xor_strip):
            continue
        changed_strips += 1
        # Split horizontally into column buckets so two separated edits on the same row band stay localized!
        for bx0 in range(0, n_bytes, col_bucket_bytes):
            bx1 = min(n_bytes, bx0 + col_bucket_bytes)
            sub = xor_strip[:, bx0:bx1]
            if not np.any(sub):
                continue
            ys, xs = np.nonzero(sub)
            px_y0 = y0 + int(ys.min())
            px_y1 = y0 + int(ys.max()) + 1
            px_x0 = (bx0 + int(xs.min())) * 8
            px_x1 = min(width_px, (bx0 + int(xs.max()) + 1) * 8)
            boxes.append(
                (
                    bbox_pdf[0] + px_x0 * sx,
                    bbox_pdf[1] + px_y0 * sy,
                    bbox_pdf[0] + px_x1 * sx,
                    bbox_pdf[1] + px_y1 * sy,
                )
            )
    return changed_strips, _merge_rects(boxes, gap=10.0)


def compare_imagemask_page_pair(
    old_pdf: str | Path,
    new_pdf: str | Path,
    *,
    old_page_no: int,
    new_page_no: int,
    min_mask_coverage: float = 0.45,
) -> ImageMaskComparisonResult:
    """Compare two PDF pages using native 1-bit ImageMask fast path ONLY when visible equivalence holds.

    Fail-Closed: returns `eligible=False, fallback_to_visible_render=True` with explicit reasons
    whenever full visible-semantics equivalence cannot be mathematically established.
    """
    import pymupdf

    t0 = time.monotonic()
    d_old = pymupdf.open(str(old_pdf))
    d_new = pymupdf.open(str(new_pdf))
    try:
        o_idx, n_idx = int(old_page_no) - 1, int(new_page_no) - 1
        if o_idx < 0 or o_idx >= d_old.page_count or n_idx < 0 or n_idx >= d_new.page_count:
            raise ValueError(f"页码越界：old={old_page_no}/{d_old.page_count}, new={new_page_no}/{d_new.page_count}")
        p_old = d_old.load_page(o_idx)
        p_new = d_new.load_page(n_idx)

        r_o, r_n = p_old.rect, p_new.rect
        pw, ph = float(r_o.width), float(r_o.height)
        page_area = max(1.0, pw * ph)

        def _fallback(reasons: list[str], old_m: list[ImageMaskObjectSpec] | None = None, new_m: list[ImageMaskObjectSpec] | None = None) -> ImageMaskComparisonResult:
            return ImageMaskComparisonResult(
                eligible=False,
                fallback_to_visible_render=True,
                fallback_reasons=tuple(dict.fromkeys(reasons)),
                comparison_mode="FALLBACK_VISIBLE_RENDER",
                exact_match=False,
                native_resolution_dpi=0.0,
                masks_compared=0,
                shared_backgrounds_reused=0,
                changed_pixel_strips=0,
                diff_bboxes_pdf=[],
                native_overlay_diff_bboxes_pdf=[],
                page_width_pt=pw,
                page_height_pt=ph,
                old_mask_fingerprints=[m.to_dict() for m in (old_m or [])],
                new_mask_fingerprints=[m.to_dict() for m in (new_m or [])],
                elapsed_ms=(time.monotonic() - t0) * 1000.0,
                estimated_rgb_bytes_avoided=0,
            )

        # 1. Geometry, CropBox & rotation equivalence
        geom_reasons: list[str] = []
        if abs(r_o.width - r_n.width) > 0.5 or abs(r_o.height - r_n.height) > 0.5:
            geom_reasons.append("page_size_mismatch")
        if int(p_old.rotation or 0) != int(p_new.rotation or 0):
            geom_reasons.append("page_rotation_mismatch")
        if int(p_old.rotation or 0) != 0:
            geom_reasons.append("non_zero_page_rotation")
        cb_o, cb_n = p_old.cropbox, p_new.cropbox
        if any(abs(a - b) > 0.5 for a, b in zip((cb_o.x0, cb_o.y0, cb_o.x1, cb_o.y1), (cb_n.x0, cb_n.y0, cb_n.x1, cb_n.y1))):
            geom_reasons.append("cropbox_mismatch")
        if geom_reasons:
            return _fallback(geom_reasons)

        old_masks, old_bgs, old_texts, old_draws, old_layer_sig, old_unsafe = _inspect_page_layers(d_old, p_old)
        new_masks, new_bgs, new_texts, new_draws, new_layer_sig, new_unsafe = _inspect_page_layers(d_new, p_new)

        reasons: list[str] = []
        reasons.extend(f"old:{r}" for r in old_unsafe)
        reasons.extend(f"new:{r}" for r in new_unsafe)

        if not old_masks or not new_masks:
            reasons.append("no_1bit_imagemask_on_page")
            return _fallback(reasons, old_masks, new_masks)
        if len(old_masks) != len(new_masks):
            reasons.append(f"imagemask_count_mismatch:{len(old_masks)}!={len(new_masks)}")
            return _fallback(reasons, old_masks, new_masks)

        # Require at least one major 1-bit body mask (e.g. 600 DPI rasterized clauses)
        max_cov = max(_bbox_area(m.bbox_pdf) / page_area for m in old_masks)
        if max_cov < min_mask_coverage:
            reasons.append(f"imagemask_coverage_below_threshold:{max_cov:.2f}")
            return _fallback(reasons, old_masks, new_masks)

        # GATE-V31-01 Case #10: Verify identical layer/image draw order (z-order) across pages
        if old_layer_sig != new_layer_sig:
            reasons.append("layer_or_xobject_draw_order_changed_require_visible_render")
            return _fallback(reasons, old_masks, new_masks)

        # 2. Verify non-mask background XObjects (shared stationery) are bit-exact identical
        if len(old_bgs) != len(new_bgs):
            reasons.append(f"background_xobject_count_mismatch:{len(old_bgs)}!={len(new_bgs)}")
            return _fallback(reasons, old_masks, new_masks)
        for bo, bn in zip(old_bgs, new_bgs):
            if (
                bo.raw_stream_sha256 != bn.raw_stream_sha256
                or not bo.raw_stream_sha256
                or bo.colorspace != bn.colorspace
                or bo.bpc != bn.bpc
                or bo.decode != bn.decode
                or bo.filter_spec != bn.filter_spec
                or bo.decode_parms_spec != bn.decode_parms_spec
                or bo.paint_state_fingerprint != bn.paint_state_fingerprint
                or bo.has_smask != bn.has_smask
                or bo.has_clipping_before_do != bn.has_clipping_before_do
                or bo.has_extgstate_before_do != bn.has_extgstate_before_do
                or bo.transform != bn.transform
                or any(abs(bo.bbox_pdf[k] - bn.bbox_pdf[k]) > 0.5 for k in range(4))
            ):
                reasons.append("background_xobject_changed_require_visible_render")
                return _fallback(reasons, old_masks, new_masks)

        # 3. Verify vector drawings & native text overlays (must not hide differences!)
        if old_draws != new_draws:
            reasons.append("vector_drawings_changed_require_visible_render")
            return _fallback(reasons, old_masks, new_masks)

        native_diff_boxes: list[tuple[float, float, float, float]] = []
        if old_texts != new_texts:
            # Record every differing native text span bbox explicitly (e.g., page number chrome or header diff!)
            set_o, set_n = set(old_texts), set(new_texts)
            for _txt, bb, _sty in (set_o - set_n) | (set_n - set_o):
                native_diff_boxes.append(bb)
            native_diff_boxes = _merge_rects(native_diff_boxes, gap=6.0)

        # 4. Verify each 1-bit mask pair's placement, dimensions & paint semantics
        for mo, mn in zip(old_masks, new_masks):
            if mo.width_px != mn.width_px or mo.height_px != mn.height_px:
                reasons.append(f"imagemask_dimensions_mismatch:{mo.width_px}x{mo.height_px}!={mn.width_px}x{mn.height_px}")
            if any(abs(mo.bbox_pdf[k] - mn.bbox_pdf[k]) > 0.5 for k in range(4)):
                reasons.append("imagemask_placement_bbox_shifted")
            if mo.transform != mn.transform:
                reasons.append("imagemask_ctm_mismatch")
            if mo.paint_state_fingerprint != mn.paint_state_fingerprint:
                reasons.append("imagemask_paint_color_or_state_changed")

        if reasons:
            return _fallback(reasons, old_masks, new_masks)

        # 5. Execute native 1-bit comparison (Stage 0 stream fast-path -> Stage 1 packed 1-bit strip XOR)
        all_mask_diffs: list[tuple[float, float, float, float]] = []
        total_changed_strips = 0
        rgb_bytes_avoided = 0
        stream_all_identical = True
        native_dpis: list[float] = []

        for mo, mn in zip(old_masks, new_masks):
            rgb_bytes_avoided += int(mo.width_px) * int(mo.height_px) * 3 * 2
            bw = max(1.0, mo.bbox_pdf[2] - mo.bbox_pdf[0])
            bh = max(1.0, mo.bbox_pdf[3] - mo.bbox_pdf[1])
            native_dpis.append(min(mo.width_px / (bw / 72.0), mo.height_px / (bh / 72.0)))

            # Stage 0: Bit-exact compressed stream + identical Filter/DecodeParms/Decode -> ZERO decompression!
            if (
                mo.raw_stream_sha256
                and mo.raw_stream_sha256 == mn.raw_stream_sha256
                and mo.filter_spec == mn.filter_spec
                and mo.decode_parms_spec == mn.decode_parms_spec
                and mo.decode == mn.decode
            ):
                continue

            stream_all_identical = False
            arr_o = _decode_1bit_packed_rows(d_old, mo)
            arr_n = _decode_1bit_packed_rows(d_new, mn)
            if arr_o is None or arr_n is None:
                return _fallback(["imagemask_1bit_decode_unsupported_fallback"], old_masks, new_masks)

            c_strips, m_boxes = _compare_1bit_packed_arrays_to_pdf_boxes(
                arr_o,
                arr_n,
                width_px=mo.width_px,
                height_px=mo.height_px,
                bbox_pdf=mo.bbox_pdf,
            )
            total_changed_strips += c_strips
            all_mask_diffs.extend(m_boxes)

        merged_mask_diffs = _merge_rects(all_mask_diffs, gap=10.0)
        combined_diffs = _merge_rects(merged_mask_diffs + native_diff_boxes, gap=10.0)
        exact_page_match = (len(combined_diffs) == 0)

        if exact_page_match and stream_all_identical:
            comp_mode = "NATIVE_1BIT_STREAM_EXACT"
        elif exact_page_match:
            comp_mode = "NATIVE_1BIT_BITMAP_EXACT"
        else:
            comp_mode = "NATIVE_1BIT_BITMAP_DIFF"

        return ImageMaskComparisonResult(
            eligible=True,
            fallback_to_visible_render=False,
            fallback_reasons=(),
            comparison_mode=comp_mode,
            exact_match=exact_page_match,
            native_resolution_dpi=min(native_dpis) if native_dpis else 0.0,
            masks_compared=len(old_masks),
            shared_backgrounds_reused=len(old_bgs),
            changed_pixel_strips=total_changed_strips,
            diff_bboxes_pdf=combined_diffs,
            native_overlay_diff_bboxes_pdf=native_diff_boxes,
            page_width_pt=pw,
            page_height_pt=ph,
            old_mask_fingerprints=[m.to_dict() for m in old_masks],
            new_mask_fingerprints=[m.to_dict() for m in new_masks],
            elapsed_ms=(time.monotonic() - t0) * 1000.0,
            estimated_rgb_bytes_avoided=rgb_bytes_avoided,
        )
    finally:
        d_old.close()
        d_new.close()

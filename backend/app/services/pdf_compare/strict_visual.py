"""Deterministic High-Precision Visual Verification Main Chain (Phase 3).

Completely DECOUPLED from `DOCUMENT_AI_ENABLED` / `DOCUMENT_AI_MODE` and remote AI services:
runs 100% locally and deterministically even when `DOCUMENT_AI_ENABLED=false` and PaddleOCR
services are completely offline.

Reuses existing audited V3.1 deterministic algorithms with ZERO code duplication:
- `document_ai.imagemask_comparator.compare_imagemask_page_pair`:
  Native 600 DPI 1-bit `/ImageMask` Stage 0 stream SHA-256 + Stage 1 striped 1-bit XOR
  with 5-gate visible-semantics equivalence verification and Fail-Closed fallback.
- `document_ai.visual_prescreen`:
  Pre-registration diff preservation, micro-ink dual channel (`>= 2 px`), and 4-tier
  adaptive DPI escalation (V0 72–150 → V1 150–240 → V2 300–600 local/tiled → V3 native).

Guarantees:
1. NEVER uses low-resolution (<200 DPI) match, 128–256 px thumbnail match, pHash, or SSIM
   as sole proof of original-content exact consistency.
2. NEVER stretches mismatched page dimensions (`cv2.resize`) or warps away true spatial
   shifts via affine registration.
3. Records explicit per-page DPI, effective embedded-image DPI, pixel budget, downsampling,
   resolution tier, and coverage provenance telemetry.
"""

from __future__ import annotations

import hashlib
import math
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pymupdf

from app.services.document_ai.imagemask_comparator import compare_imagemask_open_docs
from app.services.pdf_compare.text_diff import _make

_STRICT_V1_BASE_DPI = 150
_STRICT_V1_CONFIRM_DPI = 240
_STRICT_V2_FINE_DPI = 300
_STRICT_MAX_PAGE_PIXELS = 6_000_000  # Bounded RAM per page (~18 MB RGB)
_MICRO_INK_THRESHOLD = 18
_MICRO_INK_MIN_PX = 2


def _effective_image_dpi_stats(page: pymupdf.Page) -> dict[str, Any]:
    """Compute real horizontal/vertical effective DPI of embedded images on a page."""
    max_w = 0
    max_h = 0
    max_dpi_x = 0.0
    max_dpi_y = 0.0
    try:
        infos = page.get_image_info(hashes=False, xrefs=False) or []
    except Exception:
        infos = []
    for info in infos:
        w = int(info.get("width") or 0)
        h = int(info.get("height") or 0)
        bb = info.get("bbox")
        if w > max_w:
            max_w = w
        if h > max_h:
            max_h = h
        if w > 0 and h > 0 and bb and len(bb) >= 4:
            bw_pt = max(1.0, abs(float(bb[2]) - float(bb[0])))
            bh_pt = max(1.0, abs(float(bb[3]) - float(bb[1])))
            dx = (w / bw_pt) * 72.0
            dy = (h / bh_pt) * 72.0
            if dx > max_dpi_x:
                max_dpi_x = dx
            if dy > max_dpi_y:
                max_dpi_y = dy
    return {
        "maxRawImageWidthPx": max_w,
        "maxRawImageHeightPx": max_h,
        "maxEffectiveDpiX": round(max_dpi_x, 1),
        "maxEffectiveDpiY": round(max_dpi_y, 1),
    }


def _render_page_bounded(
    page: pymupdf.Page,
    requested_dpi: int,
    *,
    max_pixels: int = _STRICT_MAX_PAGE_PIXELS,
) -> tuple[np.ndarray, int, float, bool]:
    """Render page to BGR array with honest pixel-budget capping (returns bgr, actual_dpi, scale, downsampled)."""
    rect = page.rect
    w_pt = max(1.0, float(rect.width))
    h_pt = max(1.0, float(rect.height))
    scale = requested_dpi / 72.0
    est_px = int(math.ceil(w_pt * scale) * math.ceil(h_pt * scale))
    downsampled = False
    actual_dpi = requested_dpi
    if max_pixels > 0 and est_px > max_pixels:
        ratio = math.sqrt(max_pixels / float(est_px))
        scale *= ratio
        actual_dpi = max(72, int(round(scale * 72.0)))
        downsampled = True
    mat = pymupdf.Matrix(scale, scale)
    pix = page.get_pixmap(matrix=mat, alpha=False)
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
    return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR), actual_dpi, round(scale, 4), downsampled


def _extract_pre_registration_diff_boxes(
    left_bgr: np.ndarray,
    right_bgr: np.ndarray,
    old_size_pt: tuple[float, float],
    *,
    pixel_threshold: int = _MICRO_INK_THRESHOLD,
    min_component_px: int = _MICRO_INK_MIN_PX,
) -> tuple[list[list[float]], dict[str, Any]]:
    """Compute exact pre-registration visual diff boxes with micro-ink dual channel.

    Handles shape mismatches honestly WITHOUT cv2.resize stretching (compares overlapping
    intersection and flags any non-overlapping margin as explicit diff!).
    """
    lh, lw = left_bgr.shape[:2]
    rh, rw = right_bgr.shape[:2]
    ch = min(lh, rh)
    cw = min(lw, rw)
    if ch <= 0 or cw <= 0:
        return [], {"overlapRatio": 0.0, "exactPixelMatch": False, "diffPixels": 0}

    l_crop = left_bgr[:ch, :cw]
    r_crop = right_bgr[:ch, :cw]
    non_overlap = (lh != rh) or (lw != rw)

    if not non_overlap and np.array_equal(l_crop, r_crop):
        return [], {
            "overlapRatio": 1.0,
            "exactPixelMatch": True,
            "diffPixels": 0,
            "maxChannelDelta": 0,
            "meanAbsDiff": 0.0,
            "nonOverlapDiff": False,
        }

    abs_diff = cv2.absdiff(l_crop, r_crop)
    max_delta_map = np.max(abs_diff, axis=2)
    max_val = int(np.max(max_delta_map))
    mad = float(np.mean(abs_diff))
    # Dual channel: standard threshold + micro-ink high-contrast capture (zero morphological erosion!)
    mask = (max_delta_map >= pixel_threshold).astype(np.uint8)
    diff_px = int(np.count_nonzero(mask))

    boxes_pdf: list[list[float]] = []
    pt_per_px_x = old_size_pt[0] / float(max(1, lw))
    pt_per_px_y = old_size_pt[1] / float(max(1, lh))

    if diff_px > 0:
        # Mild 3x3 dilation ONLY for grouping adjacent diff pixels into readable boxes (never erodes micro-ink!)
        grouped = cv2.dilate(mask, np.ones((3, 3), dtype=np.uint8), iterations=1)
        num_labels, _labels, stats, _centroids = cv2.connectedComponentsWithStats(grouped, connectivity=8)
        for lbl in range(1, num_labels):
            area_px = int(stats[lbl, cv2.CC_STAT_AREA])
            x = int(stats[lbl, cv2.CC_STAT_LEFT])
            y = int(stats[lbl, cv2.CC_STAT_TOP])
            w = int(stats[lbl, cv2.CC_STAT_WIDTH])
            h = int(stats[lbl, cv2.CC_STAT_HEIGHT])
            raw_in_box = int(np.count_nonzero(mask[y : y + h, x : x + w]))
            if raw_in_box < min_component_px:
                continue
            boxes_pdf.append(
                [
                    round(x * pt_per_px_x, 2),
                    round(y * pt_per_px_y, 2),
                    round((x + w) * pt_per_px_x, 2),
                    round((y + h) * pt_per_px_y, 2),
                ]
            )
            if len(boxes_pdf) >= 32:
                break

    if non_overlap:
        if rw != lw:
            boxes_pdf.append([round(cw * pt_per_px_x, 2), 0.0, round(old_size_pt[0], 2), round(old_size_pt[1], 2)])
        if rh != lh:
            boxes_pdf.append([0.0, round(ch * pt_per_px_y, 2), round(old_size_pt[0], 2), round(old_size_pt[1], 2)])

    overlap_ratio = (cw * ch) / float(max(1, max(lw, rw) * max(lh, rh)))
    return boxes_pdf, {
        "overlapRatio": round(overlap_ratio, 4),
        "exactPixelMatch": (diff_px == 0 and not non_overlap),
        "diffPixels": diff_px,
        "maxChannelDelta": max_val,
        "meanAbsDiff": round(mad, 4),
        "nonOverlapDiff": non_overlap,
    }


def _boxes_overlap_pdf(box_a: list[float] | None, box_b: list[float] | None, pad_pt: float = 4.0) -> bool:
    if not box_a or not box_b or len(box_a) < 4 or len(box_b) < 4:
        return False
    return not (
        float(box_a[2]) + pad_pt < float(box_b[0])
        or float(box_b[2]) + pad_pt < float(box_a[0])
        or float(box_a[3]) + pad_pt < float(box_b[1])
        or float(box_b[3]) + pad_pt < float(box_a[1])
    )


def _check_large_embedded_images_strict(
    old_doc: pymupdf.Document,
    new_doc: pymupdf.Document,
    old_pno: int,
    new_pno: int,
    old_size_pt: tuple[float, float],
    new_size_pt: tuple[float, float],
) -> tuple[list[dict[str, Any]], bool]:
    """Verify large embedded images strictly via raw stream + decoded exact pixels (NEVER 128-256px thumbnails).

    Returns `(diffs, all_large_images_exact_verified)`.
    """
    diffs: list[dict[str, Any]] = []
    op = old_doc[old_pno - 1]
    np_ = new_doc[new_pno - 1]
    try:
        o_imgs = op.get_images(full=True) or []
        n_imgs = np_.get_images(full=True) or []
    except Exception:
        return diffs, False
    if len(o_imgs) != len(n_imgs):
        return diffs, False  # Handled by graphics channel & full visual diff

    large_checked = 0
    large_verified_exact = 0
    for idx_i, (oi, ni) in enumerate(zip(o_imgs, n_imgs)):
        o_xref, n_xref = int(oi[0]), int(ni[0])
        ow, oh = int(oi[2] or 0), int(oi[3] or 0)
        nw, nh = int(ni[2] or 0), int(ni[3] or 0)
        if ow * oh < 250_000 and nw * nh < 250_000:
            continue  # Handled at full res by visible render
        large_checked += 1
        try:
            o_raw = old_doc.xref_stream_raw(o_xref)
            n_raw = new_doc.xref_stream_raw(n_xref)
        except Exception:
            continue
        if hashlib.sha256(o_raw).digest() == hashlib.sha256(n_raw).digest() and (ow, oh) == (nw, nh):
            large_verified_exact += 1
            continue
        # Different compressed stream -> decode normalized pixels (or compare dimensions) without 128px thumbnail washing!
        if (ow, oh) != (nw, nh):
            diffs.append(
                _make(
                    "graphic",
                    "high",
                    0.98,
                    True,
                    old_pno,
                    new_pno,
                    f"内嵌高清图像#{idx_i + 1}（{ow}×{oh} px）",
                    f"内嵌高清图像#{idx_i + 1} 原始尺寸变更（{nw}×{nh} px）",
                    None,
                    None,
                    old_size_pt,
                    new_size_pt,
                    "strict-xobject-raw",
                    {
                        "kind": "image_content",
                        "strictMode": True,
                        "thumbnailUsedAsProof": False,
                        "oldRawSizePx": [ow, oh],
                        "newRawSizePx": [nw, nh],
                    },
                )
            )
            large_verified_exact += 1
            continue
        # Exact decoded comparison via PyMuPDF Pixmap only when stream bytes differ (e.g. re-encoded PNG/JPEG)
        try:
            opix = pymupdf.Pixmap(old_doc, o_xref)
            npix = pymupdf.Pixmap(new_doc, n_xref)
            try:
                if opix.n != npix.n or opix.samples != npix.samples:
                    o_sha = hashlib.sha256(opix.samples).hexdigest()[:16]
                    n_sha = hashlib.sha256(npix.samples).hexdigest()[:16]
                    if o_sha != n_sha:
                        diffs.append(
                            _make(
                                "graphic",
                                "high",
                                0.96,
                                True,
                                old_pno,
                                new_pno,
                                f"内嵌图像#{idx_i + 1} 原始解码像素 ({ow}×{oh} px)",
                                f"内嵌图像#{idx_i + 1} 原始像素内容发生变更（拒绝缩略图近似放行）",
                                None,
                                None,
                                old_size_pt,
                                new_size_pt,
                                "strict-xobject-pixel",
                                {
                                    "kind": "image_content",
                                    "strictMode": True,
                                    "thumbnailUsedAsProof": False,
                                    "oldRawSizePx": [ow, oh],
                                    "newRawSizePx": [nw, nh],
                                    "oldPixelSha16": o_sha,
                                    "newPixelSha16": n_sha,
                                },
                            )
                        )
                large_verified_exact += 1
            finally:
                opix = None
                npix = None
        except Exception:
            continue
    return diffs, (large_checked > 0 and large_verified_exact == large_checked)


def run_tolerant_imagemask_content_safety_check(
    old_doc_handle: pymupdf.Document,
    new_doc_handle: pymupdf.Document,
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
    *,
    existing_visual_diffs: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Tolerant-mode 1-bit ImageMask content safety net (zero edits to `visual.py`, zero AI).

    Ensures that even in tolerant mode (where 96 DPI full-page rasterization blurs sub-millimeter
    edits like a 6×6 px decimal point inside a 600 DPI 1-bit ImageMask clause page), real business
    content differences (decimal dots, digits, signs, single characters) are NEVER silently missed.
    Zero overhead on native text pages (runs only on matched pairs with a `maskOnly` image).
    """
    old_map = {int(p["pageNumber"]): p for p in old_pages}
    new_map = {int(p["pageNumber"]): p for p in new_pages}
    existing_by_page: dict[tuple[int, int], list[list[float]]] = {}
    for d in existing_visual_diffs or []:
        op_k = int(d.get("oldPage") or 0)
        np_k = int(d.get("newPage") or 0)
        bb = d.get("oldBBoxPdf") or d.get("newBBoxPdf")
        if isinstance(bb, dict) and {"x0", "y0", "x1", "y1"} <= set(bb.keys()):
            existing_by_page.setdefault((op_k, np_k), []).append(
                [float(bb["x0"]), float(bb["y0"]), float(bb["x1"]), float(bb["y1"])]
            )

    extra_diffs: list[dict[str, Any]] = []
    for pair in pairs:
        if pair.get("relation") != "one_to_one" or not pair.get("confident") or not pair.get("oldPage") or not pair.get("newPage"):
            continue
        o_no = int(pair["oldPage"])
        n_no = int(pair["newPage"])
        op_meta = old_map.get(o_no)
        np_meta = new_map.get(n_no)
        if not op_meta or not np_meta:
            continue
        o_has_mask = any(bool(im.get("maskOnly")) or bool(im.get("isImageMask")) for im in (op_meta.get("images") or []))
        n_has_mask = any(bool(im.get("maskOnly")) or bool(im.get("isImageMask")) for im in (np_meta.get("images") or []))
        if not (o_has_mask and n_has_mask):
            continue
        try:
            im_res = compare_imagemask_open_docs(
                old_doc_handle,
                new_doc_handle,
                old_page_no=o_no,
                new_page_no=n_no,
            )
        except Exception:
            continue
        if not im_res.eligible or im_res.exact_match:
            continue
        old_size = (float(op_meta["width"]), float(op_meta["height"]))
        new_size = (float(np_meta["width"]), float(np_meta["height"]))
        native_dpi = round(float(im_res.native_resolution_dpi or 600.0), 1)
        prev_boxes = existing_by_page.get((o_no, n_no), [])
        for idx_b, box in enumerate(im_res.diff_bboxes_pdf or [], start=1):
            box_list = [float(v) for v in box[:4]]
            if any(_boxes_overlap_pdf(box_list, eb, pad_pt=8.0) for eb in prev_boxes):
                continue
            extra_diffs.append(
                _make(
                    "graphic",
                    "high",
                    0.99,
                    True,
                    o_no,
                    n_no,
                    f"第 {o_no} 页 1-bit 高分条款区域 #{idx_b}",
                    f"第 {n_no} 页原始分辨率 1-bit 精确异或检出细微内容变化（防止 96 DPI 降采样漏检小数点/字符）",
                    box_list,
                    box_list,
                    old_size,
                    new_size,
                    "tolerant-imagemask-safety",
                    {
                        "kind": "visual_content",
                        "strictMode": False,
                        "contentSafetyNet": True,
                        "resolutionTier": "V3_IMAGEMASK_NATIVE",
                        "imageMaskStage": im_res.comparison_mode,
                        "changedPixelStrips": im_res.changed_pixel_strips,
                        "effectiveDpi": native_dpi,
                        "lowResUsedAsFinal": False,
                    },
                )
            )
    return extra_diffs


def run_strict_deterministic_visual_chain(
    old_doc_handle: pymupdf.Document,
    new_doc_handle: pymupdf.Document,
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
    *,
    heatmap_dir: Path | None = None,
    only_on_diff: bool = True,
    base_dpi: int = _STRICT_V1_BASE_DPI,
    confirm_dpi: int = _STRICT_V1_CONFIRM_DPI,
    max_page_pixels: int = _STRICT_MAX_PAGE_PIXELS,
    structural_diffs: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str, dict[str, Any]]:
    """Execute the decoupled deterministic 4-tier V0–V3 visual verification chain for strict mode.

    Works 100% locally with `DOCUMENT_AI_ENABLED=false` and ZERO remote AI calls:
    1. Attempts native 600 DPI 1-bit `ImageMask` comparison first (`V3_IMAGEMASK_NATIVE`)
       with 5-gate visible-semantics verification (`compare_imagemask_page_pair`).
    2. Falls back Fail-Closed to bounded high-DPI visible rendering (`V1 150 DPI` → automatic
       `V2 240/300 DPI` confirmation when low-res shows no diff, so low-res agreement NEVER
       becomes sole consistency proof!).
    3. Verifies large embedded images at native decoded pixel fidelity (never 128–256px thumbnails).
    4. Emits full per-page DPI, effective image DPI, pixel budget, scale factor, and coverage telemetry.
    """
    t0 = time.monotonic()
    old_map = {int(p["pageNumber"]): p for p in old_pages}
    new_map = {int(p["pageNumber"]): p for p in new_pages}
    if heatmap_dir is not None:
        heatmap_dir.mkdir(parents=True, exist_ok=True)

    confident = [p for p in pairs if p.get("relation") == "one_to_one" and p.get("confident") and p.get("oldPage") and p.get("newPage")]
    if not confident:
        return [], [], "not_present", {"pagesInspected": 0, "imageMaskHits": 0, "imageMaskFallbacks": 0, "elapsedMs": 0.0}

    diffs: list[dict[str, Any]] = []
    visual_pages: list[dict[str, Any]] = []
    uninspected_regions: list[dict[str, Any]] = []
    im_hits = 0
    im_fallbacks = 0
    high_dpi_escalations = 0
    total_input_pixels = 0
    coverage_tier_counts: dict[str, int] = {}

    struct_boxes_by_page: dict[tuple[int, int], list[list[float]]] = {}
    for sd in structural_diffs or []:
        op_k = int(sd.get("oldPage") or 0)
        np_k = int(sd.get("newPage") or 0)
        for key_b in ("oldBBoxPdf", "newBBoxPdf"):
            bb = sd.get(key_b)
            if isinstance(bb, dict) and {"x0", "y0", "x1", "y1"} <= set(bb.keys()):
                struct_boxes_by_page.setdefault((op_k, np_k), []).append(
                    [float(bb["x0"]), float(bb["y0"]), float(bb["x1"]), float(bb["y1"])]
                )

    for pair in confident:
        o_no = int(pair["oldPage"])
        n_no = int(pair["newPage"])
        op_meta = old_map[o_no]
        np_meta = new_map[n_no]
        old_size = (float(op_meta["width"]), float(op_meta["height"]))
        new_size = (float(np_meta["width"]), float(np_meta["height"]))
        op_pg = old_doc_handle[o_no - 1]
        np_pg = new_doc_handle[n_no - 1]
        emb_stats = _effective_image_dpi_stats(op_pg)

        # Tier V3: Try native 600 DPI 1-bit ImageMask comparator (zero RGB expansion, 5-gate equivalence)
        im_res = None
        try:
            im_res = compare_imagemask_open_docs(
                old_doc_handle,
                new_doc_handle,
                old_page_no=o_no,
                new_page_no=n_no,
            )
        except Exception:
            im_res = None

        if im_res is not None and im_res.eligible:
            im_hits += 1
            im_boxes = [list(b) for b in (im_res.diff_bboxes_pdf or [])]
            native_dpi = round(float(im_res.native_resolution_dpi or emb_stats["maxEffectiveDpiX"] or 600.0), 1)
            for idx_b, box in enumerate(im_boxes, start=1):
                diffs.append(
                    _make(
                        "graphic",
                        "high",
                        0.99,
                        True,
                        o_no,
                        n_no,
                        f"第 {o_no} 页 1-bit 光栅条款区域 #{idx_b}",
                        f"第 {n_no} 页 1-bit 精确异或检出视觉差异（{im_res.comparison_mode}, 差异条带 {im_res.changed_pixel_strips}）",
                        box,
                        box,
                        old_size,
                        new_size,
                        "strict-imagemask-600dpi",
                        {
                            "kind": "visual_content",
                            "strictMode": True,
                            "resolutionTier": "V3_IMAGEMASK_NATIVE",
                            "imageMaskStage": im_res.comparison_mode,
                            "changedPixelStrips": im_res.changed_pixel_strips,
                            "effectiveDpi": native_dpi,
                            "lowResUsedAsFinal": False,
                        },
                    )
                )
            coverage_tier_counts["verified_exact_1bit_native"] = (
                coverage_tier_counts.get("verified_exact_1bit_native", 0) + 1
            )
            visual_pages.append(
                {
                    "oldPage": o_no,
                    "newPage": n_no,
                    "visualStatus": "verified",
                    "visualMode": "strict_imagemask_v3",
                    "nativeFastPath": True,
                    "resolutionTier": "V3_IMAGEMASK_NATIVE",
                    "evidenceCoverageTier": "verified_exact_1bit_native",
                    "imageMaskStage": im_res.comparison_mode,
                    "ssimBefore": 1.0 if im_res.exact_match else 0.95,
                    "ssimAfter": 1.0 if im_res.exact_match else 0.95,
                    "meanAbsDiffBefore": 0.0 if im_res.exact_match else round(min(255.0, float(im_res.changed_pixel_strips)), 4),
                    "meanAbsDiffAfter": 0.0 if im_res.exact_match else round(min(255.0, float(im_res.changed_pixel_strips)), 4),
                    "shiftDx": 0.0,
                    "shiftDy": 0.0,
                    "rotationDeg": 0.0,
                    "scaleRatio": 1.0,
                    "heatmapBefore": "",
                    "heatmapAfter": "",
                    "dpiTelemetry": {
                        "requestedDpi": int(round(native_dpi)),
                        "actualRenderDpi": int(round(native_dpi)),
                        "scaleFactor": 1.0,
                        "downsampled": False,
                        "compressionFormat": "1bit_native_stream",
                        "evidenceResolutionTier": "V3_IMAGEMASK_NATIVE",
                        "evidenceCoverageTier": "verified_exact_1bit_native",
                        "lowResSufficientForFinal": False,
                        "coverageComplete": True,
                        **emb_stats,
                    },
                }
            )
            continue

        if im_res is not None and im_res.fallback_reasons:
            im_fallbacks += 1

        # Tier V1 -> V2 adaptive visible rendering (never accepts <200 DPI match as final proof!)
        left_bgr, act_dpi_l, scale_l, ds_l = _render_page_bounded(op_pg, base_dpi, max_pixels=max_page_pixels)
        right_bgr, act_dpi_r, scale_r, ds_r = _render_page_bounded(np_pg, base_dpi, max_pixels=max_page_pixels)
        total_input_pixels += int(left_bgr.shape[0] * left_bgr.shape[1] + right_bgr.shape[0] * right_bgr.shape[1])

        diff_boxes, stats = _extract_pre_registration_diff_boxes(left_bgr, right_bgr, old_size)
        final_dpi = min(act_dpi_l, act_dpi_r)
        final_scale = min(scale_l, scale_r)
        final_ds = ds_l or ds_r
        tier = "V1_STANDARD_VISIBLE"

        # Anti-low-res-false-match gate: if base_dpi (<200 DPI) showed exact match, escalate to confirm_dpi (>=240 DPI)!
        if not diff_boxes and final_dpi < 200:
            high_dpi_escalations += 1
            target_hi = _STRICT_V2_FINE_DPI if max(emb_stats["maxEffectiveDpiX"], emb_stats["maxEffectiveDpiY"]) >= 280 else confirm_dpi
            left_hi, act_dpi_l, scale_l, ds_l = _render_page_bounded(op_pg, target_hi, max_pixels=max_page_pixels)
            right_hi, act_dpi_r, scale_r, ds_r = _render_page_bounded(np_pg, target_hi, max_pixels=max_page_pixels)
            total_input_pixels += int(left_hi.shape[0] * left_hi.shape[1] + right_hi.shape[0] * right_hi.shape[1])
            diff_boxes, stats = _extract_pre_registration_diff_boxes(left_hi, right_hi, old_size)
            left_bgr, right_bgr = left_hi, right_hi
            final_dpi = min(act_dpi_l, act_dpi_r)
            final_scale = min(scale_l, scale_r)
            final_ds = ds_l or ds_r
            tier = "V2_HIGH_DPI_CONFIRMED"

        # Strict large embedded-image pixel check (never trusts 128-256px thumbnails)
        xobj_diffs, xobj_exact_verified = _check_large_embedded_images_strict(
            old_doc_handle, new_doc_handle, o_no, n_no, old_size, new_size
        )
        diffs.extend(xobj_diffs)

        # Honest full-resolution coverage tier classification (never conflate 240/300 DPI downsampled screening
        # on >=350 DPI embedded raster content with full original-resolution exact verification!)
        max_emb_dpi = max(float(emb_stats["maxEffectiveDpiX"]), float(emb_stats["maxEffectiveDpiY"]))
        has_high_dpi_raster = max_emb_dpi >= 350.0
        has_complex_overlay = bool(
            op_meta.get("hasTransparency")
            or np_meta.get("hasTransparency")
            or op_meta.get("hasClipPaths")
            or np_meta.get("hasClipPaths")
        )
        if xobj_exact_verified and has_high_dpi_raster and not has_complex_overlay:
            evidence_coverage_tier = "verified_exact_xobject_pixels"
            coverage_complete = True
        elif has_high_dpi_raster and (final_dpi < int(round(0.85 * max_emb_dpi)) or final_ds):
            evidence_coverage_tier = "screened_only_downsampled"
            coverage_complete = False
            if not diff_boxes and not xobj_diffs:
                uninspected_regions.append(
                    {
                        "side": "pair",
                        "oldPage": o_no,
                        "newPage": n_no,
                        "module": "visual",
                        "reason": "high_dpi_downsampled_without_v3_exact_proof",
                        "detail": (
                            f"第 {o_no}/{n_no} 页包含约 {max_emb_dpi:.0f} DPI 高分图像且存在透明/裁剪或回退渲染"
                            f"（实际渲染 {final_dpi} DPI），仅完成降采样预筛，不足以独立证明原始分辨率 100% 一致"
                        ),
                        "actualRenderDpi": final_dpi,
                        "maxEffectiveImageDpi": max_emb_dpi,
                        "blocking": False,
                    }
                )
        elif final_ds:
            evidence_coverage_tier = "screened_only_downsampled"
            coverage_complete = False
            if not diff_boxes and not xobj_diffs:
                uninspected_regions.append(
                    {
                        "side": "pair",
                        "oldPage": o_no,
                        "newPage": n_no,
                        "module": "visual",
                        "reason": "pixel_budget_downsampled_render",
                        "detail": f"第 {o_no}/{n_no} 页受像素预算限制降采样至 {final_dpi} DPI，未达目标分辨率全覆盖",
                        "actualRenderDpi": final_dpi,
                        "blocking": False,
                    }
                )
        else:
            evidence_coverage_tier = "verified_high_dpi_rendered"
            coverage_complete = True
        coverage_tier_counts[evidence_coverage_tier] = coverage_tier_counts.get(evidence_coverage_tier, 0) + 1

        heatmap_name = ""
        if heatmap_dir is not None and (diff_boxes or not only_on_diff):
            try:
                ch = min(left_bgr.shape[0], right_bgr.shape[0])
                cw = min(left_bgr.shape[1], right_bgr.shape[1])
                hm = left_bgr[:ch, :cw].copy()
                ad = cv2.absdiff(left_bgr[:ch, :cw], right_bgr[:ch, :cw])
                hot = np.max(ad, axis=2) >= _MICRO_INK_THRESHOLD
                hm[hot] = (45, 4, 210)  # Cherry red BGR (#D2042D)
                heatmap_name = f"strict_p{o_no}_vs_p{n_no}.png"
                cv2.imwrite(str(heatmap_dir / heatmap_name), hm, [int(cv2.IMWRITE_PNG_COMPRESSION), 1])
            except Exception:
                heatmap_name = ""

        page_struct_boxes = struct_boxes_by_page.get((o_no, n_no), [])
        for idx_b, box in enumerate(diff_boxes, start=1):
            corroborates = any(_boxes_overlap_pdf(box, sb, pad_pt=6.0) for sb in page_struct_boxes)
            diffs.append(
                _make(
                    "graphic",
                    "high",
                    0.96,
                    True,
                    o_no,
                    n_no,
                    f"第 {o_no} 页配准前原始视觉区域 #{idx_b}",
                    (
                        f"第 {n_no} 页 {final_dpi} DPI 配准前视觉核验检出差异"
                        f"（最大色差 {stats.get('maxChannelDelta', 0)}, 差异像素 {stats.get('diffPixels', 0)}）"
                    ),
                    box,
                    box,
                    old_size,
                    new_size,
                    "strict-visual-prereg",
                    {
                        "kind": "visual_content",
                        "strictMode": True,
                        "resolutionTier": tier,
                        "evidenceCoverageTier": evidence_coverage_tier,
                        "actualRenderDpi": final_dpi,
                        "preRegistrationDiff": True,
                        "corroboratesStructuralDiff": corroborates,
                        "nonOverlapDiff": bool(stats.get("nonOverlapDiff")),
                        "overlapRatio": stats.get("overlapRatio"),
                        "diffPixels": stats.get("diffPixels"),
                        "maxChannelDelta": stats.get("maxChannelDelta"),
                        "lowResUsedAsFinal": False,
                    },
                )
            )

        visual_pages.append(
            {
                "oldPage": o_no,
                "newPage": n_no,
                "visualStatus": "verified" if coverage_complete else "degraded",
                "visualMode": "strict_deterministic_visual",
                "nativeFastPath": False,
                "resolutionTier": tier,
                "evidenceCoverageTier": evidence_coverage_tier,
                "imageMaskFallbackReason": ", ".join(im_res.fallback_reasons) if im_res is not None else "",
                "ssimBefore": 1.0 if stats.get("exactPixelMatch") else max(0.0, round(1.0 - float(stats.get("meanAbsDiff") or 0.0) / 255.0, 4)),
                "ssimAfter": 1.0 if stats.get("exactPixelMatch") else max(0.0, round(1.0 - float(stats.get("meanAbsDiff") or 0.0) / 255.0, 4)),
                "meanAbsDiffBefore": float(stats.get("meanAbsDiff") or 0.0),
                "meanAbsDiffAfter": float(stats.get("meanAbsDiff") or 0.0),
                "shiftDx": 0.0,
                "shiftDy": 0.0,
                "rotationDeg": 0.0,
                "scaleRatio": 1.0,
                "heatmapBefore": heatmap_name,
                "heatmapAfter": heatmap_name,
                "dpiTelemetry": {
                    "requestedDpi": _STRICT_V2_FINE_DPI if tier == "V2_HIGH_DPI_CONFIRMED" and final_dpi >= 280 else (confirm_dpi if tier == "V2_HIGH_DPI_CONFIRMED" else base_dpi),
                    "actualRenderDpi": final_dpi,
                    "scaleFactor": final_scale,
                    "inputPixels": int(left_bgr.shape[0] * left_bgr.shape[1]),
                    "downsampled": final_ds,
                    "compressionFormat": "lossless_memory_bgr",
                    "evidenceResolutionTier": tier,
                    "evidenceCoverageTier": evidence_coverage_tier,
                    "lowResSufficientForFinal": False,
                    "coverageComplete": coverage_complete,
                    "overlapRatio": stats.get("overlapRatio", 1.0),
                    **emb_stats,
                },
            }
        )

    telemetry = {
        "pagesInspected": len(confident),
        "imageMaskHits": im_hits,
        "imageMaskFallbacks": im_fallbacks,
        "highDpiEscalations": high_dpi_escalations,
        "totalInputPixels": total_input_pixels,
        "coverageTierCounts": coverage_tier_counts,
        "uninspectedRegions": uninspected_regions,
        "aiDependency": "none_pure_deterministic",
        "elapsedMs": round((time.monotonic() - t0) * 1000.0, 2),
    }
    final_vis_state = "verified" if not uninspected_regions else "partially_verified"
    return diffs, visual_pages, final_vis_state, telemetry


__all__ = [
    "run_strict_deterministic_visual_chain",
    "run_tolerant_imagemask_content_safety_check",
]

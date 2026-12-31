"""L0 Document Preflight & L1-B Adaptive Deterministic Visual Pre-Screening (Phase 1).

Zero modifications to frozen `backend/app/services/pdf_compare/*`.

Core guarantees:
1. L0 fast preflight: file SHA-256, integrity/encryption check, page count/order/geometry
   verification, template matching with drift detection, and resource estimation.
   - Same-file SHA-256 fast path only applies when document integrity passes and full evidence
     scope is satisfied; different file SHA-256 NEVER implies business difference by itself.
2. Safe XObject direct extraction vs visible rendering:
   - Directly extracts an embedded XObject ONLY when proven equivalent to actual visible page
     content (single unmasked, unclipped, unrotated, unoverlapped image).
   - Otherwise renders visible pixels via PyMuPDF (handling `/SMask`, `/ImageMask`, CTM,
     clipping, and overlapping text/vectors/stamps).
3. Multi-resolution adaptive rendering policy:
   - 96-150 DPI: page candidate matching
   - 150-200 DPI: visual pre-screening
   - 200-300 DPI: standard visual & OCR verification
   - 300-400 DPI: fine decimal/small-digit/difficult fields (strictly bounded by pixel budget)
   - Low-res agreement NEVER serves as final consistency verdict (`lowResMatchSufficientForFinal=False`).
4. Safe image registration:
   - Rigid translation-only alignment (strictly bounded shift, zero perspective/non-rigid warp).
   - Preserves pre-registration diff, post-registration diff, transform matrix, registration
     confidence, original position shift, valid overlap area, and non-overlap uncovered areas.
5. Block-level exact SHA-256 + perceptual dHash candidate screening:
   - Exact tile SHA-256 proves pixel-identical tiles (huge win on 600 DPI rasterized clause pages).
   - Perceptual dHash / visual similarity is strictly screening-only and NEVER the sole
     consistency criterion for insurance fields.
"""

from __future__ import annotations

import hashlib
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from app.services.document_ai.imagemask_comparator import (
    ImageMaskComparisonResult,
    compare_imagemask_page_pair,
)
from app.services.document_ai.profiler import (
    DocumentProfile,
    TemplateMatchResult,
    _analyze_page_xobjects,
    _merge_rects,
    _round_bbox,
    _sha256_file,
    match_document_to_profile,
    profile_pdf_document,
)


# Adaptive DPI tiers (initial experimental parameters per Section 5.4, gated by pixel budget)
DPI_TIER_RANGES: dict[str, tuple[int, int, int]] = {
    "page_match": (96, 120, 150),
    "visual_prescreen": (150, 165, 200),
    "standard_ocr": (200, 240, 300),
    "fine_numeric": (300, 360, 400),
}


@dataclass(frozen=True)
class VisualDpiChoice:
    purpose: str
    dpi: int
    estimated_pixels: int
    capped_by_pixel_budget: bool
    low_res_sufficient_for_final: bool = False  # Always False for <200 DPI!
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "purpose": self.purpose,
            "dpi": self.dpi,
            "estimatedPixels": self.estimated_pixels,
            "cappedByPixelBudget": self.capped_by_pixel_budget,
            "lowResSufficientForFinal": self.low_res_sufficient_for_final,
            "reason": self.reason,
        }


def choose_visual_prescreen_dpi(
    *,
    purpose: str,
    width_pt: float,
    height_pt: float,
    has_small_digits_or_decimal: bool = False,
    max_pixels: int = 4_000_000,
    requested_dpi: int | None = None,
) -> VisualDpiChoice:
    """Select adaptive DPI within bounded tier ranges while enforcing pixel budgets."""
    lo, default_dpi, hi = DPI_TIER_RANGES.get(purpose, DPI_TIER_RANGES["visual_prescreen"])
    target = int(requested_dpi) if requested_dpi is not None else default_dpi
    if has_small_digits_or_decimal and purpose in {"standard_ocr", "fine_numeric"}:
        target = max(target, 300 if purpose == "standard_ocr" else 360)
    target = max(lo, min(hi, target))

    scale = float(target) / 72.0
    est_px = int(round(max(1.0, width_pt * scale) * max(1.0, height_pt * scale)))
    capped = False
    reason = f"{purpose}_{target}dpi"
    if est_px > max_pixels and est_px > 0:
        shrink = (float(max_pixels) / float(est_px)) ** 0.5
        target = max(72, int(target * shrink * 0.96))
        scale = float(target) / 72.0
        est_px = int(round(max(1.0, width_pt * scale) * max(1.0, height_pt * scale)))
        capped = True
        reason = f"{reason}_capped_to_{target}dpi"

    return VisualDpiChoice(
        purpose=purpose,
        dpi=target,
        estimated_pixels=est_px,
        capped_by_pixel_budget=capped,
        low_res_sufficient_for_final=False,
        reason=reason,
    )


@dataclass(frozen=True)
class PageVisualExtract:
    rgb: np.ndarray
    page_no: int
    width_pt: float
    height_pt: float
    width_px: int
    height_px: int
    dpi: int
    extraction_mode: str  # SAFE_DIRECT_XOBJECT | RENDERED_VISIBLE_PAGE
    unsafe_direct_extract_reasons: tuple[str, ...]
    pixel_sha256: str
    extract_ms: float

    def to_metadata_dict(self) -> dict[str, Any]:
        return {
            "pageNo": self.page_no,
            "widthPt": round(self.width_pt, 2),
            "heightPt": round(self.height_pt, 2),
            "widthPx": self.width_px,
            "heightPx": self.height_px,
            "dpi": self.dpi,
            "extractionMode": self.extraction_mode,
            "unsafeDirectExtractReasons": list(self.unsafe_direct_extract_reasons),
            "pixelSha256": self.pixel_sha256,
            "extractMs": round(self.extract_ms, 2),
        }


def extract_or_render_page_visual(
    pdf_path: str | Path,
    page_no: int,
    *,
    dpi: int = 150,
    max_pixels: int = 4_000_000,
    allow_safe_direct_xobject: bool = True,
) -> PageVisualExtract:
    """Safely extract raw XObject image when provably equivalent to visible page, else render visible pixels.

    NEVER substitutes raw XObject extraction when `/SMask`, `/ImageMask`, CTM rotation/skew,
    clipping, or overlapping text/drawings/images are present.
    """
    import pymupdf

    t0 = time.monotonic()
    path = Path(pdf_path)
    doc = pymupdf.open(str(path))
    try:
        idx = int(page_no) - 1
        if idx < 0 or idx >= doc.page_count:
            raise ValueError(f"页码越界：page={page_no}, total={doc.page_count}")
        page = doc.load_page(idx)
        p_rect = page.rect
        pw, ph = float(p_rect.width), float(p_rect.height)

        text_flags = getattr(pymupdf, "TEXT_PRESERVE_WHITESPACE", 2)
        tdict = page.get_text("dict", flags=text_flags) or {}
        text_boxes = [
            tuple(float(v) for v in blk["bbox"])
            for blk in (tdict.get("blocks") or [])
            if int(blk.get("type", 0)) == 0 and blk.get("bbox") and len(blk["bbox"]) == 4
        ]
        draw_boxes = [
            (float(d["rect"].x0), float(d["rect"].y0), float(d["rect"].x1), float(d["rect"].y1))
            for d in (page.get_drawings() or [])
            if d.get("rect") is not None
        ]
        xobjects, _xsum = _analyze_page_xobjects(
            doc, page, text_bboxes=text_boxes, drawing_bboxes=draw_boxes
        )

        unsafe_reasons: list[str] = []
        rgb: np.ndarray | None = None
        mode = "RENDERED_VISIBLE_PAGE"
        effective_dpi = int(dpi)

        # Direct XObject extraction allowed ONLY when page has 1 full-coverage safe XObject,
        # zero overlapping text/drawings, zero rotation/masks/clipping, and within pixel budget.
        if (
            allow_safe_direct_xobject
            and len(xobjects) == 1
            and not text_boxes
            and not draw_boxes
            and xobjects[0].safe_direct_extract
            and xobjects[0].page_coverage_ratio >= 0.96
            and xobjects[0].xref > 0
        ):
            xo = xobjects[0]
            try:
                raw_info = doc.extract_image(xo.xref)
                raw_bytes = raw_info.get("image") if isinstance(raw_info, dict) else None
                if raw_bytes:
                    arr = np.frombuffer(raw_bytes, dtype=np.uint8)
                    decoded = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                    if decoded is not None and decoded.size > 0:
                        rgb_raw = cv2.cvtColor(decoded, cv2.COLOR_BGR2RGB)
                        if (rgb_raw.shape[0] * rgb_raw.shape[1]) > max_pixels:
                            shrink = (float(max_pixels) / float(rgb_raw.shape[0] * rgb_raw.shape[1])) ** 0.5
                            nw = max(16, int(rgb_raw.shape[1] * shrink))
                            nh = max(16, int(rgb_raw.shape[0] * shrink))
                            rgb = cv2.resize(rgb_raw, (nw, nh), interpolation=cv2.INTER_AREA)
                            effective_dpi = int(round(min(xo.effective_dpi_x, xo.effective_dpi_y) * shrink))
                        else:
                            rgb = rgb_raw
                            effective_dpi = int(round(min(xo.effective_dpi_x, xo.effective_dpi_y)))
                        mode = "SAFE_DIRECT_XOBJECT"
            except Exception:
                unsafe_reasons.append("direct_xobject_decode_fallback_render")
        else:
            if not allow_safe_direct_xobject:
                unsafe_reasons.append("direct_extract_disabled_by_policy")
            elif len(xobjects) != 1:
                unsafe_reasons.append(f"xobject_count_{len(xobjects)}_not_single_fullpage")
            if text_boxes:
                unsafe_reasons.append("native_text_overlay_present")
            if draw_boxes:
                unsafe_reasons.append("vector_drawings_present")
            for xo in xobjects:
                unsafe_reasons.extend(xo.unsafe_reasons)

        if rgb is None:
            dpi_choice = choose_visual_prescreen_dpi(
                purpose="visual_prescreen",
                width_pt=pw,
                height_pt=ph,
                max_pixels=max_pixels,
                requested_dpi=dpi,
            )
            effective_dpi = dpi_choice.dpi
            scale = float(effective_dpi) / 72.0
            pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
            rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n).copy()
            if pix.n == 4:
                rgb = rgb[:, :, :3]
            elif pix.n == 1:
                rgb = np.repeat(rgb, 3, axis=2)

        px_sha = hashlib.sha256(
            rgb.tobytes() + f"|{rgb.shape[1]}x{rgb.shape[0]}".encode("utf-8")
        ).hexdigest()
        return PageVisualExtract(
            rgb=rgb,
            page_no=page_no,
            width_pt=pw,
            height_pt=ph,
            width_px=int(rgb.shape[1]),
            height_px=int(rgb.shape[0]),
            dpi=effective_dpi,
            extraction_mode=mode,
            unsafe_direct_extract_reasons=tuple(dict.fromkeys(unsafe_reasons)),
            pixel_sha256=px_sha,
            extract_ms=(time.monotonic() - t0) * 1000.0,
        )
    finally:
        doc.close()


def _compute_dhash_hex(gray_tile: np.ndarray, hash_size: int = 8) -> str:
    small = cv2.resize(gray_tile, (hash_size + 1, hash_size), interpolation=cv2.INTER_AREA)
    diff = small[:, 1:] > small[:, :-1]
    bits = diff.ravel()
    val = 0
    for b in bits:
        val = (val << 1) | int(bool(b))
    hex_len = (hash_size * hash_size) // 4
    return f"{val:0{hex_len}x}"


def _dhash_hamming(h1: str, h2: str) -> int:
    return (int(h1, 16) ^ int(h2, 16)).bit_count()


def _compute_tile_ssim(gray_a: np.ndarray, gray_b: np.ndarray) -> float:
    """Lightweight global/tile SSIM strictly for auxiliary screening (NEVER sole consistency criterion)."""
    a = gray_a.astype(np.float64)
    b = gray_b.astype(np.float64)
    if a.size == 0 or a.shape != b.shape:
        return 0.0
    c1 = (0.01 * 255.0) ** 2
    c2 = (0.03 * 255.0) ** 2
    mu_a = float(a.mean())
    mu_b = float(b.mean())
    var_a = float(((a - mu_a) ** 2).mean())
    var_b = float(((b - mu_b) ** 2).mean())
    cov_ab = float(((a - mu_a) * (b - mu_b)).mean())
    denom = (mu_a * mu_a + mu_b * mu_b + c1) * (var_a + var_b + c2)
    if denom <= 0.0:
        return 1.0
    val = ((2.0 * mu_a * mu_b + c1) * (2.0 * cov_ab + c2)) / denom
    return max(-1.0, min(1.0, float(val)))


def _extract_diff_boxes_pdf(
    rgb_a: np.ndarray,
    rgb_b: np.ndarray,
    *,
    page_w_pt: float,
    page_h_pt: float,
    pixel_threshold: int = 8,
    high_contrast_threshold: int = 20,
    min_area_px: int = 6,
    min_micro_ink_px: int = 1,
) -> tuple[float, list[tuple[float, float, float, float]]]:
    """Extract visual diff bounding boxes with dual-channel sensitivity (subtle color + micro-ink decimal/sign).

    Hard safety invariant (AUD-V31-03 + GATE-V31-02):
    - Subtle channel (`diff_max >= pixel_threshold=8`, `min_area_px=6`): catches low-contrast tiny text,
      colored thin lines, shading, and transparency changes.
    - High-contrast micro-ink channel (`diff_max >= high_contrast_threshold=20`, `min_micro_ink_px=1`):
      catches even 1-pixel decimal points (`.`), commas (`,`), minus signs (`-`), and hairline digit edits
      without ever being silently dropped by morphological dilation or area thresholds.
    """
    if rgb_a.shape != rgb_b.shape:
        rgb_b = cv2.resize(rgb_b, (rgb_a.shape[1], rgb_a.shape[0]), interpolation=cv2.INTER_AREA)
    diff_abs = cv2.absdiff(rgb_a, rgb_b)
    diff_max = diff_abs.max(axis=2)
    subtle_mask = (diff_max >= pixel_threshold).astype(np.uint8) * 255
    micro_ink_mask = (diff_max >= high_contrast_threshold).astype(np.uint8) * 255
    changed_ratio = float(np.count_nonzero(subtle_mask)) / max(1.0, float(subtle_mask.size))
    if changed_ratio == 0.0:
        return 0.0, []

    img_h, img_w = subtle_mask.shape[:2]
    sx = page_w_pt / float(max(1, img_w))
    sy = page_h_pt / float(max(1, img_h))
    boxes: list[tuple[float, float, float, float]] = []

    # Channel 1: Regular connected diff regions (color/opacity/vector/text)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (7, 5))
    dilated = cv2.dilate(subtle_mask, kernel, iterations=1)
    num_labels, _labels, stats, _centroids = cv2.connectedComponentsWithStats(dilated, connectivity=8)
    for i in range(1, num_labels):
        x = int(stats[i, cv2.CC_STAT_LEFT])
        y = int(stats[i, cv2.CC_STAT_TOP])
        w = int(stats[i, cv2.CC_STAT_WIDTH])
        h = int(stats[i, cv2.CC_STAT_HEIGHT])
        area = int(stats[i, cv2.CC_STAT_AREA])
        if area < min_area_px:
            # Check raw high-contrast ink pixels inside this component (never drop a decimal point!)
            sub_ink = int(np.count_nonzero(micro_ink_mask[y : y + h, x : x + w]))
            if sub_ink < min_micro_ink_px:
                continue
        boxes.append((x * sx, y * sy, (x + w) * sx, (y + h) * sy))

    # Channel 2: Direct un-dilated micro-ink safeguard (guarantees 0 silent drops for >=2px high-contrast ink diffs)
    if not boxes and int(np.count_nonzero(micro_ink_mask)) >= min_micro_ink_px:
        ys, xs = np.nonzero(micro_ink_mask)
        x0 = max(0, int(xs.min()) - 4)
        y0 = max(0, int(ys.min()) - 4)
        x1 = min(img_w, int(xs.max()) + 5)
        y1 = min(img_h, int(ys.max()) + 5)
        boxes.append((x0 * sx, y0 * sy, x1 * sx, y1 * sy))

    return changed_ratio, _merge_rects(boxes, gap=10.0)


@dataclass(frozen=True)
class SafeRegistrationResult:
    applied: bool
    pre_registration_diff_ratio: float
    post_registration_diff_ratio: float
    pre_registration_diff_boxes_pdf: list[tuple[float, float, float, float]]
    post_registration_diff_boxes_pdf: list[tuple[float, float, float, float]]
    transform_matrix_2x3: list[list[float]]
    registration_confidence: float
    original_shift_px: tuple[float, float]
    original_shift_pt: tuple[float, float]
    valid_overlap_rect_pdf: tuple[float, float, float, float]
    non_overlap_regions_pdf: list[tuple[float, float, float, float]]
    position_shift_detected: bool
    registration_note: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "applied": self.applied,
            "preRegistrationDiffRatio": round(self.pre_registration_diff_ratio, 6),
            "postRegistrationDiffRatio": round(self.post_registration_diff_ratio, 6),
            "preRegistrationDiffBoxesPdf": [_round_bbox(b) for b in self.pre_registration_diff_boxes_pdf],
            "postRegistrationDiffBoxesPdf": [_round_bbox(b) for b in self.post_registration_diff_boxes_pdf],
            "transformMatrix2x3": [[round(v, 4) for v in row] for row in self.transform_matrix_2x3],
            "registrationConfidence": round(self.registration_confidence, 4),
            "originalShiftPx": [round(self.original_shift_px[0], 2), round(self.original_shift_px[1], 2)],
            "originalShiftPt": [round(self.original_shift_pt[0], 2), round(self.original_shift_pt[1], 2)],
            "validOverlapRectPdf": _round_bbox(self.valid_overlap_rect_pdf),
            "nonOverlapRegionsPdf": [_round_bbox(b) for b in self.non_overlap_regions_pdf],
            "positionShiftDetected": self.position_shift_detected,
            "registrationNote": self.registration_note,
        }


def safe_register_page_pair(
    rgb_old: np.ndarray,
    rgb_new: np.ndarray,
    *,
    page_w_pt: float,
    page_h_pt: float,
    max_shift_px: float = 25.0,
    min_confidence: float = 0.25,
) -> tuple[np.ndarray, SafeRegistrationResult]:
    """Bounded rigid translation-only registration preserving pre/post diff and non-overlap zones.

    NEVER applies perspective or non-rigid warping that could suppress real business diffs.
    """
    if rgb_old.shape != rgb_new.shape:
        rgb_new = cv2.resize(rgb_new, (rgb_old.shape[1], rgb_old.shape[0]), interpolation=cv2.INTER_AREA)

    img_h, img_w = rgb_old.shape[:2]
    sx = page_w_pt / float(max(1, img_w))
    sy = page_h_pt / float(max(1, img_h))

    pre_ratio, pre_boxes = _extract_diff_boxes_pdf(
        rgb_old, rgb_new, page_w_pt=page_w_pt, page_h_pt=page_h_pt
    )
    identity = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]
    full_rect = (0.0, 0.0, page_w_pt, page_h_pt)

    if pre_ratio == 0.0:
        return rgb_new, SafeRegistrationResult(
            applied=False,
            pre_registration_diff_ratio=0.0,
            post_registration_diff_ratio=0.0,
            pre_registration_diff_boxes_pdf=[],
            post_registration_diff_boxes_pdf=[],
            transform_matrix_2x3=identity,
            registration_confidence=1.0,
            original_shift_px=(0.0, 0.0),
            original_shift_pt=(0.0, 0.0),
            valid_overlap_rect_pdf=full_rect,
            non_overlap_regions_pdf=[],
            position_shift_detected=False,
            registration_note="像素完全一致，无需配准",
        )

    gray_old = cv2.cvtColor(rgb_old, cv2.COLOR_RGB2GRAY).astype(np.float32)
    gray_new = cv2.cvtColor(rgb_new, cv2.COLOR_RGB2GRAY).astype(np.float32)

    # Phase correlation on inverted ink images gives clean translation shift (dx, dy)
    inv_old = 255.0 - gray_old
    inv_new = 255.0 - gray_new
    (dx, dy), response = cv2.phaseCorrelate(inv_new, inv_old)
    dx_f, dy_f = float(dx), float(dy)
    conf = max(0.0, min(1.0, float(response)))
    shift_mag = math.hypot(dx_f, dy_f)
    shift_pt = (dx_f * sx, dy_f * sy)

    if shift_mag < 0.75 or shift_mag > max_shift_px or conf < min_confidence:
        note = (
            f"检测到超界位移 ({dx_f:.1f}px, {dy_f:.1f}px) 超过安全上限 {max_shift_px}px，拒绝强制配准以保留真实位置差异"
            if shift_mag > max_shift_px
            else (
                "位移小于 0.75px，保持原位比对"
                if shift_mag < 0.75
                else f"配准置信度较低 ({conf:.2f} < {min_confidence:.2f})，保守不应用配准"
            )
        )
        return rgb_new, SafeRegistrationResult(
            applied=False,
            pre_registration_diff_ratio=pre_ratio,
            post_registration_diff_ratio=pre_ratio,
            pre_registration_diff_boxes_pdf=pre_boxes,
            post_registration_diff_boxes_pdf=pre_boxes,
            transform_matrix_2x3=identity,
            registration_confidence=conf,
            original_shift_px=(dx_f, dy_f),
            original_shift_pt=shift_pt,
            valid_overlap_rect_pdf=full_rect,
            non_overlap_regions_pdf=[],
            position_shift_detected=(shift_mag >= 1.5),
            registration_note=note,
        )

    mat = np.array([[1.0, 0.0, dx_f], [0.0, 1.0, dy_f]], dtype=np.float32)
    warped = cv2.warpAffine(
        rgb_new,
        mat,
        (img_w, img_h),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(255, 255, 255),
    )

    # Compute valid overlap box and explicit non-overlap strips
    ox0 = max(0, int(math.ceil(max(0.0, dx_f))))
    oy0 = max(0, int(math.ceil(max(0.0, dy_f))))
    ox1 = min(img_w, int(math.floor(img_w + min(0.0, dx_f))))
    oy1 = min(img_h, int(math.floor(img_h + min(0.0, dy_f))))
    overlap_pdf = (ox0 * sx, oy0 * sy, ox1 * sx, oy1 * sy)

    non_overlap: list[tuple[float, float, float, float]] = []
    if ox0 > 1:
        non_overlap.append((0.0, 0.0, ox0 * sx, page_h_pt))
    if ox1 < img_w - 1:
        non_overlap.append((ox1 * sx, 0.0, page_w_pt, page_h_pt))
    if oy0 > 1:
        non_overlap.append((0.0, 0.0, page_w_pt, oy0 * sy))
    if oy1 < img_h - 1:
        non_overlap.append((0.0, oy1 * sy, page_w_pt, page_h_pt))

    if ox1 > ox0 + 8 and oy1 > oy0 + 8:
        post_ratio_sub, post_boxes_sub = _extract_diff_boxes_pdf(
            rgb_old[oy0:oy1, ox0:ox1],
            warped[oy0:oy1, ox0:ox1],
            page_w_pt=(ox1 - ox0) * sx,
            page_h_pt=(oy1 - oy0) * sy,
        )
        post_boxes = [
            (b[0] + ox0 * sx, b[1] + oy0 * sy, b[2] + ox0 * sx, b[3] + oy0 * sy)
            for b in post_boxes_sub
        ]
    else:
        post_ratio_sub, post_boxes = pre_ratio, pre_boxes

    # Only adopt rigid translation if it genuinely reduces global misalignment noise;
    # ALWAYS retain pre-registration metrics & original shift!
    adopted = post_ratio_sub < pre_ratio * 0.85
    final_img = warped if adopted else rgb_new
    return final_img, SafeRegistrationResult(
        applied=adopted,
        pre_registration_diff_ratio=pre_ratio,
        post_registration_diff_ratio=post_ratio_sub if adopted else pre_ratio,
        pre_registration_diff_boxes_pdf=pre_boxes,
        post_registration_diff_boxes_pdf=post_boxes if adopted else pre_boxes,
        transform_matrix_2x3=mat.tolist() if adopted else identity,
        registration_confidence=conf,
        original_shift_px=(dx_f, dy_f),
        original_shift_pt=shift_pt,
        valid_overlap_rect_pdf=overlap_pdf if adopted else full_rect,
        non_overlap_regions_pdf=non_overlap if adopted else [],
        position_shift_detected=(shift_mag >= 1.5),
        registration_note=(
            f"已应用刚体平移配准 ({dx_f:.1f}px, {dy_f:.1f}px)，同步保留配准前后差异与非重叠区域"
            if adopted
            else "刚体平移未显著降低差异，保持配准前原始差异证据"
        ),
    )


@dataclass(frozen=True)
class VisualPrescreenPageResult:
    old_page_no: int
    new_page_no: int
    dpi: int
    old_extract_meta: dict[str, Any]
    new_extract_meta: dict[str, Any]
    exact_page_pixel_match: bool
    total_tiles: int
    exact_identical_tiles: int
    dhash_candidate_tiles: int
    changed_tiles_bboxes_pdf: list[tuple[float, float, float, float]]
    registration: SafeRegistrationResult
    merged_diff_bboxes_pdf: list[tuple[float, float, float, float]]
    visual_coverage_ratio: float
    uncovered_regions_pdf: list[tuple[float, float, float, float]]
    ai_escalation_needed: bool
    ai_escalation_reason: str
    dhash_used_as_sole_criterion: bool = False  # Always False (Section 5.5 invariant)
    ssim_used_as_sole_criterion: bool = False  # Always False (Section 5.5 invariant)
    low_res_sufficient_for_final: bool = False  # Always False for <200 DPI (Section 5.4 invariant)
    comparison_mode: str = "VISIBLE_RGB_RENDER"  # NATIVE_1BIT_STREAM_EXACT | NATIVE_1BIT_BITMAP_EXACT | NATIVE_1BIT_BITMAP_DIFF | VISIBLE_RGB_RENDER
    evidence_coverage_boundary: str = "LOW_RES_PRESCREEN_ONLY"
    min_tile_ssim: float | None = None
    imagemask_detail: dict[str, Any] | None = None
    elapsed_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "oldPageNo": self.old_page_no,
            "newPageNo": self.new_page_no,
            "dpi": self.dpi,
            "comparisonMode": self.comparison_mode,
            "evidenceCoverageBoundary": self.evidence_coverage_boundary,
            "oldExtract": self.old_extract_meta,
            "newExtract": self.new_extract_meta,
            "exactPagePixelMatch": self.exact_page_pixel_match,
            "totalTiles": self.total_tiles,
            "exactIdenticalTiles": self.exact_identical_tiles,
            "identicalTileRatio": round(self.exact_identical_tiles / max(1, self.total_tiles), 4),
            "dhashCandidateTiles": self.dhash_candidate_tiles,
            "minTileSsim": round(self.min_tile_ssim, 4) if self.min_tile_ssim is not None else None,
            "changedTilesBboxesPdf": [_round_bbox(b) for b in self.changed_tiles_bboxes_pdf],
            "registration": self.registration.to_dict(),
            "mergedDiffBboxesPdf": [_round_bbox(b) for b in self.merged_diff_bboxes_pdf],
            "visualCoverageRatio": round(self.visual_coverage_ratio, 4),
            "uncoveredRegionsPdf": [_round_bbox(b) for b in self.uncovered_regions_pdf],
            "aiEscalationNeeded": self.ai_escalation_needed,
            "aiEscalationReason": self.ai_escalation_reason,
            "dhashUsedAsSoleCriterion": self.dhash_used_as_sole_criterion,
            "ssimUsedAsSoleCriterion": self.ssim_used_as_sole_criterion,
            "lowResSufficientForFinal": self.low_res_sufficient_for_final,
            "imagemaskDetail": self.imagemask_detail,
            "elapsedMs": round(self.elapsed_ms, 2),
        }


def prescreen_page_pair_visual(
    old_pdf: str | Path,
    new_pdf: str | Path,
    *,
    old_page_no: int,
    new_page_no: int,
    dpi: int = 150,
    tile_cols: int = 6,
    tile_rows: int = 8,
    max_pixels: int = 4_000_000,
    allow_safe_direct_xobject: bool = True,
    allow_imagemask_fast_path: bool = True,
    confirm_low_res_match_dpi: int = 240,
) -> VisualPrescreenPageResult:
    """Run L1-B deterministic visual pre-screening across a baseline/target PDF page pair.

    Combines:
    - 600 DPI 1-bit ImageMask native binary comparator (when visible-semantics equivalence holds,
      avoiding full-page RGB expansion while preserving native 600 DPI single-pixel precision!);
    - Safe XObject extraction or visible page rendering;
    - Exact page pixel SHA-256 short-circuit (with honest low-res boundary tagging);
    - Bounded rigid translation registration preserving pre/post diff & non-overlap regions;
    - Exact tile-level SHA-256 + auxiliary perceptual dHash/SSIM candidate screening +
      dual-channel pixel diff clustering (protecting single decimal points and fine color shifts).
    """
    t0 = time.monotonic()
    total_tiles = max(1, tile_cols * tile_rows)
    im_detail: dict[str, Any] | None = None

    # Fast high-precision 1-bit ImageMask track (Section 5.3)
    if allow_imagemask_fast_path:
        try:
            im_res: ImageMaskComparisonResult = compare_imagemask_page_pair(
                old_pdf,
                new_pdf,
                old_page_no=old_page_no,
                new_page_no=new_page_no,
            )
            im_detail = im_res.to_dict()
            if im_res.eligible and not im_res.fallback_to_visible_render:
                pw, ph = im_res.page_width_pt, im_res.page_height_pt
                nat_dpi = int(round(im_res.native_resolution_dpi)) or dpi
                reg_im = SafeRegistrationResult(
                    applied=False,
                    pre_registration_diff_ratio=0.0 if im_res.exact_match else 0.01,
                    post_registration_diff_ratio=0.0 if im_res.exact_match else 0.01,
                    pre_registration_diff_boxes_pdf=list(im_res.diff_bboxes_pdf),
                    post_registration_diff_boxes_pdf=list(im_res.diff_bboxes_pdf),
                    transform_matrix_2x3=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
                    registration_confidence=1.0,
                    original_shift_px=(0.0, 0.0),
                    original_shift_pt=(0.0, 0.0),
                    valid_overlap_rect_pdf=(0.0, 0.0, pw, ph),
                    non_overlap_regions_pdf=[],
                    position_shift_detected=False,
                    registration_note="原生 1-bit ImageMask 精确配准对齐（零整页 RGB 解码）",
                )
                exact = im_res.exact_match
                est_identical_tiles = total_tiles if exact else max(0, total_tiles - max(1, len(im_res.diff_bboxes_pdf)))
                meta_stub = {
                    "pageNo": old_page_no,
                    "widthPt": round(pw, 2),
                    "heightPt": round(ph, 2),
                    "dpi": nat_dpi,
                    "extractionMode": im_res.comparison_mode,
                    "unsafeDirectExtractReasons": [],
                    "extractMs": round(im_res.elapsed_ms, 2),
                }
                return VisualPrescreenPageResult(
                    old_page_no=old_page_no,
                    new_page_no=new_page_no,
                    dpi=nat_dpi,
                    old_extract_meta=meta_stub,
                    new_extract_meta={**meta_stub, "pageNo": new_page_no},
                    exact_page_pixel_match=exact,
                    total_tiles=total_tiles,
                    exact_identical_tiles=est_identical_tiles,
                    dhash_candidate_tiles=0,
                    changed_tiles_bboxes_pdf=list(im_res.diff_bboxes_pdf),
                    registration=reg_im,
                    merged_diff_bboxes_pdf=list(im_res.diff_bboxes_pdf),
                    visual_coverage_ratio=1.0,
                    uncovered_regions_pdf=[],
                    ai_escalation_needed=not exact,
                    ai_escalation_reason=(
                        f"原生 {nat_dpi} DPI 1-bit ImageMask 及共享信笺背景/绘制语义完全一致（{im_res.comparison_mode}），零像素差异，无需调用外部模型"
                        if exact
                        else f"原生 {nat_dpi} DPI 1-bit ImageMask 精确定位到 {len(im_res.diff_bboxes_pdf)} 处二值差异区域（避免整页 RGB 渲染），仅对差异 ROI 按需触发识别"
                    ),
                    comparison_mode=im_res.comparison_mode,
                    evidence_coverage_boundary=(
                        "NATIVE_1BIT_FULL_RES_EXACT" if exact else "NATIVE_1BIT_LOCALIZED_DIFF"
                    ),
                    min_tile_ssim=1.0 if exact else None,
                    imagemask_detail=im_detail,
                    low_res_sufficient_for_final=False,
                    elapsed_ms=(time.monotonic() - t0) * 1000.0,
                )
        except Exception:
            im_detail = {"eligible": False, "fallbackToVisibleRender": True, "fallbackReasons": ["imagemask_probe_error"]}

    ext_old = extract_or_render_page_visual(
        old_pdf, old_page_no, dpi=dpi, max_pixels=max_pixels, allow_safe_direct_xobject=allow_safe_direct_xobject
    )
    ext_new = extract_or_render_page_visual(
        new_pdf, new_page_no, dpi=dpi, max_pixels=max_pixels, allow_safe_direct_xobject=allow_safe_direct_xobject
    )

    page_w = ext_old.width_pt
    page_h = ext_old.height_pt

    # Exact rendered pixel hash match (GATE-V31-02: NEVER trust <200 DPI rendered match alone!)
    if ext_old.pixel_sha256 == ext_new.pixel_sha256 and abs(ext_old.width_pt - ext_new.width_pt) <= 1.0 and abs(ext_old.height_pt - ext_new.height_pt) <= 1.0:
        is_native_xobj = (
            ext_old.extraction_mode == "SAFE_DIRECT_XOBJECT"
            and ext_new.extraction_mode == "SAFE_DIRECT_XOBJECT"
        )
        # If matched only at low rendered DPI (<200), auto-upgrade to confirmation DPI (default 240 DPI)
        # so sub-pixel decimal dots or hairline strokes that vanished at 150 DPI are caught immediately!
        if (
            not is_native_xobj
            and ext_old.dpi < 200
            and confirm_low_res_match_dpi >= 200
        ):
            ext_old_hi = extract_or_render_page_visual(
                old_pdf,
                old_page_no,
                dpi=confirm_low_res_match_dpi,
                max_pixels=max(max_pixels, 6_000_000),
                allow_safe_direct_xobject=False,
            )
            ext_new_hi = extract_or_render_page_visual(
                new_pdf,
                new_page_no,
                dpi=confirm_low_res_match_dpi,
                max_pixels=max(max_pixels, 6_000_000),
                allow_safe_direct_xobject=False,
            )
            ext_old, ext_new = ext_old_hi, ext_new_hi

    if ext_old.pixel_sha256 == ext_new.pixel_sha256 and abs(ext_old.width_pt - ext_new.width_pt) <= 1.0 and abs(ext_old.height_pt - ext_new.height_pt) <= 1.0:
        is_native_xobj = (
            ext_old.extraction_mode == "SAFE_DIRECT_XOBJECT"
            and ext_new.extraction_mode == "SAFE_DIRECT_XOBJECT"
        )
        reg_identity = SafeRegistrationResult(
            applied=False,
            pre_registration_diff_ratio=0.0,
            post_registration_diff_ratio=0.0,
            pre_registration_diff_boxes_pdf=[],
            post_registration_diff_boxes_pdf=[],
            transform_matrix_2x3=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
            registration_confidence=1.0,
            original_shift_px=(0.0, 0.0),
            original_shift_pt=(0.0, 0.0),
            valid_overlap_rect_pdf=(0.0, 0.0, page_w, page_h),
            non_overlap_regions_pdf=[],
            position_shift_detected=False,
            registration_note=f"可见页面在 {ext_old.dpi} DPI 下像素 SHA-256 完全一致，零像素差异",
        )
        if is_native_xobj:
            cov_boundary = "NATIVE_XOBJECT_FULL_RES_EXACT"
            low_res_only = False
        elif ext_old.dpi >= 200:
            cov_boundary = "HIGH_RES_RENDER_PIXEL_EXACT"
            low_res_only = False
        else:
            cov_boundary = "LOW_RES_RENDER_PIXEL_EXACT_PRESCREEN_ONLY"
            low_res_only = True
        return VisualPrescreenPageResult(
            old_page_no=old_page_no,
            new_page_no=new_page_no,
            dpi=ext_old.dpi,
            old_extract_meta=ext_old.to_metadata_dict(),
            new_extract_meta=ext_new.to_metadata_dict(),
            exact_page_pixel_match=True,
            total_tiles=total_tiles,
            exact_identical_tiles=total_tiles,
            dhash_candidate_tiles=0,
            changed_tiles_bboxes_pdf=[],
            registration=reg_identity,
            merged_diff_bboxes_pdf=[],
            visual_coverage_ratio=1.0,
            uncovered_regions_pdf=[],
            ai_escalation_needed=low_res_only,
            ai_escalation_reason=(
                f"仅在低分辨率（{ext_old.dpi} DPI < 200 DPI）下像素一致，证据不足以独立短接，需高分辨或下游复核（证据边界：{cov_boundary}）"
                if low_res_only
                else f"可见页面在 {ext_old.dpi} DPI 下像素 SHA-256 完全一致，零像素差异（证据边界：{cov_boundary}）"
            ),
            comparison_mode="VISIBLE_RGB_RENDER",
            evidence_coverage_boundary=cov_boundary,
            min_tile_ssim=1.0,
            imagemask_detail=im_detail,
            low_res_sufficient_for_final=False,
            elapsed_ms=(time.monotonic() - t0) * 1000.0,
        )

    aligned_new, reg_res = safe_register_page_pair(
        ext_old.rgb, ext_new.rgb, page_w_pt=page_w, page_h_pt=page_h
    )
    rgb_a = ext_old.rgb
    rgb_b = aligned_new
    if rgb_a.shape != rgb_b.shape:
        rgb_b = cv2.resize(rgb_b, (rgb_a.shape[1], rgb_a.shape[0]), interpolation=cv2.INTER_AREA)

    img_h, img_w = rgb_a.shape[:2]
    gray_a = cv2.cvtColor(rgb_a, cv2.COLOR_RGB2GRAY)
    gray_b = cv2.cvtColor(rgb_b, cv2.COLOR_RGB2GRAY)
    sx = page_w / float(max(1, img_w))
    sy = page_h / float(max(1, img_h))

    exact_tiles = 0
    dhash_candidates = 0
    ssim_vals: list[float] = []
    changed_tile_boxes: list[tuple[float, float, float, float]] = []

    for r in range(tile_rows):
        y0 = int(round(r * img_h / tile_rows))
        y1 = int(round((r + 1) * img_h / tile_rows))
        for c in range(tile_cols):
            x0 = int(round(c * img_w / tile_cols))
            x1 = int(round((c + 1) * img_w / tile_cols))
            if x1 <= x0 or y1 <= y0:
                continue
            ta = rgb_a[y0:y1, x0:x1]
            tb = rgb_b[y0:y1, x0:x1]
            if hashlib.sha256(ta.tobytes()).digest() == hashlib.sha256(tb.tobytes()).digest():
                exact_tiles += 1
                ssim_vals.append(1.0)
                continue
            ga_t, gb_t = gray_a[y0:y1, x0:x1], gray_b[y0:y1, x0:x1]
            # Perceptual dHash & SSIM strictly as auxiliary screeners; ALWAYS confirm via pixel diff!
            dh_dist = _dhash_hamming(_compute_dhash_hex(ga_t), _compute_dhash_hex(gb_t))
            ssim_vals.append(_compute_tile_ssim(ga_t, gb_t))
            tile_max_diff = int(cv2.absdiff(ta, tb).max())
            if dh_dist >= 2:
                dhash_candidates += 1
            if tile_max_diff >= 8:
                changed_tile_boxes.append((x0 * sx, y0 * sy, x1 * sx, y1 * sy))

    # Merge exact pixel-diff boxes (from post-registration) + fallback to changed tiles if residual ink exists
    diff_boxes = list(reg_res.post_registration_diff_boxes_pdf)
    if not diff_boxes and changed_tile_boxes:
        diff_boxes = _merge_rects(changed_tile_boxes, gap=6.0)

    overlap_area = max(
        0.0,
        (reg_res.valid_overlap_rect_pdf[2] - reg_res.valid_overlap_rect_pdf[0])
        * (reg_res.valid_overlap_rect_pdf[3] - reg_res.valid_overlap_rect_pdf[1]),
    )
    page_area = max(1.0, page_w * page_h)
    cov_ratio = min(1.0, overlap_area / page_area)

    ai_needed = bool(diff_boxes or reg_res.non_overlap_regions_pdf)
    if not ai_needed and reg_res.position_shift_detected and reg_res.pre_registration_diff_ratio > 0:
        # Registration absorbed a global shift — never pretend shift did not happen!
        ai_needed = True
        diff_boxes = list(reg_res.pre_registration_diff_boxes_pdf)

    cov_boundary = (
        "REGISTRATION_SHIFT_WITH_NON_OVERLAP"
        if reg_res.non_overlap_regions_pdf
        else ("LOCALIZED_VISUAL_DIFF" if diff_boxes else "VISIBLE_PRESCREEN_CLEAN_WITH_TOLERANCE")
    )
    if not ai_needed:
        reason = "分块与像素差异均未检出可见变更，保持确定性核验覆盖"
    elif reg_res.non_overlap_regions_pdf:
        reason = f"检出 {len(diff_boxes)} 处视觉差异区域及 {len(reg_res.non_overlap_regions_pdf)} 处配准非重叠区，仅对差异/未重叠区域触发按需复核"
    else:
        reason = f"检出 {len(diff_boxes)} 处局部视觉差异区域（{exact_tiles}/{total_tiles} 分块像素精确一致），可收敛至语义 ROI"

    return VisualPrescreenPageResult(
        old_page_no=old_page_no,
        new_page_no=new_page_no,
        dpi=ext_old.dpi,
        old_extract_meta=ext_old.to_metadata_dict(),
        new_extract_meta=ext_new.to_metadata_dict(),
        exact_page_pixel_match=False,
        total_tiles=total_tiles,
        exact_identical_tiles=exact_tiles,
        dhash_candidate_tiles=dhash_candidates,
        changed_tiles_bboxes_pdf=changed_tile_boxes,
        registration=reg_res,
        merged_diff_bboxes_pdf=_merge_rects(diff_boxes, gap=10.0),
        visual_coverage_ratio=cov_ratio,
        uncovered_regions_pdf=list(reg_res.non_overlap_regions_pdf),
        ai_escalation_needed=ai_needed,
        ai_escalation_reason=reason,
        comparison_mode="VISIBLE_RGB_RENDER",
        evidence_coverage_boundary=cov_boundary,
        min_tile_ssim=min(ssim_vals) if ssim_vals else None,
        imagemask_detail=im_detail,
        low_res_sufficient_for_final=False,
        elapsed_ms=(time.monotonic() - t0) * 1000.0,
    )


@dataclass(frozen=True)
class L0PreflightReport:
    old_sha256: str
    new_sha256: str
    identical_file_bytes: bool
    fast_path_eligible: bool
    fast_path_reason: str
    old_integrity: str
    new_integrity: str
    old_page_count: int
    new_page_count: int
    page_count_delta: int
    old_text_health_score: float
    new_text_health_score: float
    old_template_match: TemplateMatchResult | None
    new_template_match: TemplateMatchResult | None
    estimated_ai_candidate_pages: list[int]
    visual_prescreen_required_pages: list[int]
    elapsed_ms: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "oldSha256": self.old_sha256,
            "newSha256": self.new_sha256,
            "identicalFileBytes": self.identical_file_bytes,
            "fastPathEligible": self.fast_path_eligible,
            "fastPathReason": self.fast_path_reason,
            "oldIntegrity": self.old_integrity,
            "newIntegrity": self.new_integrity,
            "oldPageCount": self.old_page_count,
            "newPageCount": self.new_page_count,
            "pageCountDelta": self.page_count_delta,
            "oldTextHealthScore": round(self.old_text_health_score, 4),
            "newTextHealthScore": round(self.new_text_health_score, 4),
            "oldTemplateMatch": self.old_template_match.to_dict() if self.old_template_match else None,
            "newTemplateMatch": self.new_template_match.to_dict() if self.new_template_match else None,
            "estimatedAiCandidatePages": list(self.estimated_ai_candidate_pages),
            "visualPrescreenRequiredPages": list(self.visual_prescreen_required_pages),
            "elapsedMs": round(self.elapsed_ms, 2),
        }


def run_l0_document_preflight(
    old_pdf: str | Path,
    new_pdf: str | Path,
    *,
    template_profile: DocumentProfile | None = None,
    render_dpi: int = 120,
    max_pages: int | None = None,
) -> tuple[L0PreflightReport, DocumentProfile, DocumentProfile]:
    """Execute L0 preflight across baseline & target PDFs with independent health & template checks.

    Guarantees:
    - Identical SHA-256 fast path is ONLY eligible when file integrity is VALID (not encrypted/corrupted).
    - Different SHA-256 NEVER asserts a business diff.
    - Both source & target PDFs are independently checked for text health & template drift.
    """
    t0 = time.monotonic()
    old_p, new_p = Path(old_pdf), Path(new_pdf)
    old_sha = _sha256_file(old_p)
    new_sha = _sha256_file(new_p)
    same_bytes = old_sha == new_sha

    old_prof = profile_pdf_document(old_p, render_dpi=render_dpi, max_pages=max_pages)
    if same_bytes:
        new_prof = old_prof
    else:
        new_prof = profile_pdf_document(new_p, render_dpi=render_dpi, max_pages=max_pages)

    old_match = match_document_to_profile(old_prof, template_profile) if template_profile is not None else None
    new_match = match_document_to_profile(new_prof, template_profile) if template_profile is not None else None

    fast_eligible = same_bytes and old_prof.integrity_status == "VALID" and not old_prof.is_encrypted
    if fast_eligible:
        fast_reason = "基准与目标文件 SHA-256 完全一致且文档完整性校验通过，满足零 AI 快速路径条件（仍保留完整结构画像证据）"
    elif same_bytes:
        fast_reason = f"文件哈希一致但完整性异常（{old_prof.integrity_status}），按 Fail-Closed 禁止快速放行"
    else:
        fast_reason = "文件哈希不同（不直接等同于业务差异），进入 L1-A/L1-B 确定性双轨核验"

    ai_candidates: list[int] = []
    vis_required: list[int] = []
    if not fast_eligible:
        max_n = max(len(old_prof.pages), len(new_prof.pages))
        for i in range(max_n):
            pno = i + 1
            opg = old_prof.pages[i] if i < len(old_prof.pages) else None
            npg = new_prof.pages[i] if i < len(new_prof.pages) else None
            # Every page requires visual check on target unless same-file fast path applies!
            vis_required.append(pno)
            if opg is None or npg is None:
                ai_candidates.append(pno)
                continue
            if (
                opg.recommended_page_route in {"L2_OCR", "L3_VL_CANDIDATE", "MANUAL_REVIEW"}
                or npg.recommended_page_route in {"L2_OCR", "L3_VL_CANDIDATE", "MANUAL_REVIEW"}
                or opg.page_content_fingerprint != npg.page_content_fingerprint
            ):
                if opg.text_layer_health["score"] < 0.85 or npg.text_layer_health["score"] < 0.85:
                    ai_candidates.append(pno)

    report = L0PreflightReport(
        old_sha256=old_sha,
        new_sha256=new_sha,
        identical_file_bytes=same_bytes,
        fast_path_eligible=fast_eligible,
        fast_path_reason=fast_reason,
        old_integrity=old_prof.integrity_status,
        new_integrity=new_prof.integrity_status,
        old_page_count=old_prof.page_count,
        new_page_count=new_prof.page_count,
        page_count_delta=new_prof.page_count - old_prof.page_count,
        old_text_health_score=old_prof.document_text_health_score,
        new_text_health_score=new_prof.document_text_health_score,
        old_template_match=old_match,
        new_template_match=new_match,
        estimated_ai_candidate_pages=sorted(dict.fromkeys(ai_candidates)),
        visual_prescreen_required_pages=vis_required,
        elapsed_ms=(time.monotonic() - t0) * 1000.0,
    )
    return report, old_prof, new_prof

"""Precision PDF ROI Candidate Generation, Adaptive Resolution Rendering & Inverse Coordinate Mapping (P0-1 & P1-1).

Key invariants:
- Reuses deterministic engine evidence (`diffs`, `summary.coverage.uninspectedRegions`, `pages`, `coreChecks`)
  without touching frozen `backend/app/services/pdf_compare/*`.
- Never fabricates ROIs when coordinates or evidence are missing; falls back explicitly to full-page
  or manual-review degradation with clear `coverageScope`.
- Preserves insurance business semantics: expands KV context (label + value + unit/sign/decimal) and
  keeps table headers/row labels/cells intact; never produces truncated crops of cross-page tables.
- Content-aware adaptive DPI protects decimal points, thousands separators, digits 0-9, +/-, %, units,
  dates, and small-font clauses; lossless PNG only (never lossy JPEG).
- Handles PDF CropBox/MediaBox, page rotation, bounds clamping, pixel/payload caps, and exact inverse
  mapping from ROI image pixels back to original PDF page coordinates.
"""

from __future__ import annotations

import copy
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from app.services.document_ai.coordinate_chain import CoordinateTransformChain
from app.services.document_ai.protocol import DocumentAIProfile, PageParseEvidence, TableBlock, TextBlock
from app.services.document_ai.strategy.insurance_domain import (
    HIGH_RISK_INSURANCE_FIELDS,
    has_sensitive_numeric_or_clause_signal,
)

PREPROCESSING_VERSION = "roi-render-v2"
RENDER_POLICY_VERSION = "adaptive-dpi-png-v2"

# Standard A4 size fallback in PDF points (used only for planning when PDF page dims not yet opened).
DEFAULT_PAGE_WIDTH_PT = 595.28
DEFAULT_PAGE_HEIGHT_PT = 841.89


class RoiLevel(str, Enum):
    """Five-level semantic ROI granularity (Phase 2, Section 6.1)."""

    R1_CHAR_NUM = "R1_CHAR_NUM"  # Complete character group, number, monetary amount, decimal/unit
    R2_LINE_FIELD = "R2_LINE_FIELD"  # Complete text line & business KV field (label + value + unit)
    R3_PARAGRAPH_ROW = "R3_PARAGRAPH_ROW"  # Paragraph, table row/col, or cell group
    R4_FULL_TABLE_BLOCK = "R4_FULL_TABLE_BLOCK"  # Complete table or semantic structural block
    R5_FULL_PAGE_CROSS = "R5_FULL_PAGE_CROSS"  # Full page & cross-page context


def classify_roi_level(candidate: "RoiCandidate") -> RoiLevel:
    if candidate.bbox_pdf is None or candidate.cannot_safely_crop or candidate.coverage_scope == "full_page":
        return RoiLevel.R5_FULL_PAGE_CROSS
    if candidate.preserve_table_context or candidate.kind == "complex_table" or candidate.coverage_scope == "table_region":
        return RoiLevel.R4_FULL_TABLE_BLOCK
    x0, y0, x1, y1 = candidate.bbox_pdf
    w, h = max(0.0, x1 - x0), max(0.0, y1 - y0)
    if candidate.preserve_kv_context or candidate.kind in {"numeric_diff", "core_field"} or candidate.coverage_scope == "expanded_context":
        return RoiLevel.R2_LINE_FIELD
    if candidate.coverage_scope == "single_line" and h <= 30.0 and w <= 180.0:
        return RoiLevel.R1_CHAR_NUM
    if h <= 36.0:
        return RoiLevel.R2_LINE_FIELD
    return RoiLevel.R3_PARAGRAPH_ROW


@dataclass(frozen=True)
class RoiCandidate:
    side: str  # "old" | "new"
    page_no: int
    bbox_pdf: tuple[float, float, float, float] | None  # [x0, y0, x1, y1] in PDF page coords; None => full_page
    kind: str  # text_diff | numeric_diff | ocr_low_conf | uninspected | cmap_garbled | scanned_image | complex_table | core_field | unmatched_layout | full_page
    priority: int
    reasons: tuple[str, ...] = ()
    coverage_scope: str = "roi"  # roi | table_region | single_line | plain_text_block | expanded_context | full_page
    preserve_kv_context: bool = False
    preserve_table_context: bool = False
    cannot_safely_crop: bool = False
    has_small_font_or_dense_digits: bool = False
    diff_ids: tuple[str, ...] = ()
    semantic_tags: tuple[str, ...] = ()
    roi_level: str = ""  # R1_CHAR_NUM .. R5_FULL_PAGE_CROSS (auto-inferred if empty)

    @property
    def resolved_roi_level(self) -> RoiLevel:
        if self.roi_level:
            try:
                return RoiLevel(self.roi_level)
            except ValueError:
                pass
        return classify_roi_level(self)

    @property
    def area_pt2(self) -> float:
        if self.bbox_pdf is None:
            return 0.0
        x0, y0, x1, y1 = self.bbox_pdf
        return max(0.0, x1 - x0) * max(0.0, y1 - y0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "side": self.side,
            "pageNo": self.page_no,
            "bboxPdf": [round(v, 2) for v in self.bbox_pdf] if self.bbox_pdf is not None else None,
            "kind": self.kind,
            "priority": self.priority,
            "reasons": list(self.reasons),
            "coverageScope": self.coverage_scope,
            "roiLevel": self.resolved_roi_level.value,
            "preserveKvContext": self.preserve_kv_context,
            "preserveTableContext": self.preserve_table_context,
            "cannotSafelyCrop": self.cannot_safely_crop,
            "hasSmallFontOrDenseDigits": self.has_small_font_or_dense_digits,
            "diffIds": list(self.diff_ids),
            "semanticTags": list(self.semantic_tags),
        }


@dataclass(frozen=True)
class AdaptiveDpiDecision:
    dpi: int
    reason: str
    estimated_pixels: int
    capped_by_budget: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "dpi": self.dpi,
            "reason": self.reason,
            "estimatedPixels": self.estimated_pixels,
            "cappedByBudget": self.capped_by_budget,
        }


@dataclass(frozen=True)
class RenderedRegion:
    image_bytes: bytes
    mime_type: str
    width_px: int
    height_px: int
    dpi: int
    dpi_reason: str
    pdf_crop_rect: tuple[float, float, float, float]  # [x0, y0, x1, y1] in visual (rotated/cropbox) PDF coords
    page_rect: tuple[float, float, float, float]  # [x0, y0, x1, y1] of page.rect
    cropbox_rect: tuple[float, float, float, float]
    mediabox_rect: tuple[float, float, float, float]
    rotation: int
    scale_x: float
    scale_y: float
    coverage_scope: str
    is_full_page: bool
    pixel_count: int
    full_page_pixel_estimate: int
    pixel_reduction_ratio: float
    render_ms: float
    preprocessing_version: str = PREPROCESSING_VERSION
    render_policy_version: str = RENDER_POLICY_VERSION
    extraction_mode: str = "RENDERED_VISIBLE_PAGE"  # RENDERED_VISIBLE_PAGE | SAFE_DIRECT_XOBJECT
    pad_left_px: float = 0.0
    pad_top_px: float = 0.0
    pad_right_px: float = 0.0
    pad_bottom_px: float = 0.0
    affine_2x3: tuple[tuple[float, float, float], tuple[float, float, float]] | None = None
    xobject_ctm: tuple[float, float, float, float, float, float] | None = None
    non_linear_transform_applied: bool = False
    non_linear_reason: str = ""

    @property
    def coordinate_chain(self) -> CoordinateTransformChain:
        return CoordinateTransformChain(
            page_rect=self.page_rect,
            cropbox_rect=self.cropbox_rect,
            mediabox_rect=self.mediabox_rect,
            rotation=self.rotation,
            pdf_crop_rect=self.pdf_crop_rect,
            scale_x=self.scale_x,
            scale_y=self.scale_y,
            pad_left_px=self.pad_left_px,
            pad_top_px=self.pad_top_px,
            pad_right_px=self.pad_right_px,
            pad_bottom_px=self.pad_bottom_px,
            affine_2x3=self.affine_2x3,
            xobject_ctm=self.xobject_ctm,
            non_linear_transform_applied=self.non_linear_transform_applied,
            non_linear_reason=self.non_linear_reason,
        )

    def to_metadata_dict(self) -> dict[str, Any]:
        chain = self.coordinate_chain
        return {
            "widthPx": self.width_px,
            "heightPx": self.height_px,
            "dpi": self.dpi,
            "dpiReason": self.dpi_reason,
            "extractionMode": self.extraction_mode,
            "coordinateSpace": "pdf_points_top_left_v1",
            "pdfCropRect": [round(v, 2) for v in self.pdf_crop_rect],
            "pageRect": [round(v, 2) for v in self.page_rect],
            "cropboxRect": [round(v, 2) for v in self.cropbox_rect],
            "mediaboxRect": [round(v, 2) for v in self.mediabox_rect],
            "rotation": self.rotation,
            "scaleX": round(self.scale_x, 5),
            "scaleY": round(self.scale_y, 5),
            "coverageScope": self.coverage_scope,
            "isFullPage": self.is_full_page,
            "pixelCount": self.pixel_count,
            "fullPagePixelEstimate": self.full_page_pixel_estimate,
            "pixelReductionRatio": round(self.pixel_reduction_ratio, 4),
            "renderMs": round(self.render_ms, 2),
            "preprocessingVersion": self.preprocessing_version,
            "renderPolicyVersion": self.render_policy_version,
            "mappingReversible": chain.is_reversible,
            "mappingStatus": chain.mapping_status,
            "coordinateChain": chain.to_dict(),
        }


@dataclass(frozen=True)
class RoiPlan:
    side: str
    page_no: int
    mode: str  # "roi" | "full_page" | "skip_no_evidence"
    regions: list[RoiCandidate] = field(default_factory=list)
    estimated_roi_cost_ms: float = 0.0
    estimated_full_page_cost_ms: float = 0.0
    roi_area_ratio: float = 1.0
    decision_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "side": self.side,
            "pageNo": self.page_no,
            "mode": self.mode,
            "regionCount": len(self.regions),
            "regions": [r.to_dict() for r in self.regions],
            "estimatedRoiCostMs": round(self.estimated_roi_cost_ms, 1),
            "estimatedFullPageCostMs": round(self.estimated_full_page_cost_ms, 1),
            "roiAreaRatio": round(self.roi_area_ratio, 4),
            "decisionReason": self.decision_reason,
        }


def _parse_bbox(raw: Any) -> tuple[float, float, float, float] | None:
    if isinstance(raw, (list, tuple)) and len(raw) == 4:
        try:
            x0, y0, x1, y1 = float(raw[0]), float(raw[1]), float(raw[2]), float(raw[3])
            if x1 > x0 and y1 > y0 and all(v == v for v in (x0, y0, x1, y1)):
                return (x0, y0, x1, y1)
        except (TypeError, ValueError):
            return None
    if isinstance(raw, dict):
        try:
            x0 = float(raw.get("x0", raw.get("left")))
            y0 = float(raw.get("y0", raw.get("top")))
            x1 = float(raw.get("x1", raw.get("right")))
            y1 = float(raw.get("y1", raw.get("bottom")))
            if x1 > x0 and y1 > y0:
                return (x0, y0, x1, y1)
        except (TypeError, ValueError):
            return None
    return None


def _clamp_bbox(
    bbox: tuple[float, float, float, float],
    page_rect: tuple[float, float, float, float],
    *,
    min_side_pt: float = 8.0,
) -> tuple[float, float, float, float] | None:
    px0, py0, px1, py1 = page_rect
    x0 = max(px0, min(px1, float(bbox[0])))
    y0 = max(py0, min(py1, float(bbox[1])))
    x1 = max(px0, min(px1, float(bbox[2])))
    y1 = max(py0, min(py1, float(bbox[3])))
    if (x1 - x0) < min_side_pt:
        cx = (x0 + x1) * 0.5
        x0 = max(px0, cx - min_side_pt * 0.5)
        x1 = min(px1, cx + min_side_pt * 0.5)
    if (y1 - y0) < min_side_pt:
        cy = (y0 + y1) * 0.5
        y0 = max(py0, cy - min_side_pt * 0.5)
        y1 = min(py1, cy + min_side_pt * 0.5)
    if x1 <= x0 or y1 <= y0:
        return None
    return (round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2))


def expand_roi_with_context(
    candidate: RoiCandidate,
    *,
    page_rect: tuple[float, float, float, float] | None = None,
) -> RoiCandidate:
    """Dynamically expand ROI margins based on recognition target & insurance semantic integrity."""
    if candidate.bbox_pdf is None or candidate.cannot_safely_crop:
        return candidate
    x0, y0, x1, y1 = candidate.bbox_pdf
    w = x1 - x0
    h = y1 - y0

    if candidate.preserve_table_context or candidate.kind == "complex_table":
        # Preserve table header above, row labels left, trailing columns right, and continuation below
        pad_left = max(36.0, w * 0.08)
        pad_right = max(36.0, w * 0.08)
        pad_top = max(48.0, h * 0.15)
        pad_bottom = max(28.0, h * 0.10)
        scope = "table_region"
    elif candidate.preserve_kv_context or candidate.kind in {"numeric_diff", "core_field"}:
        # Preserve field label to the left, units/currency/symbols to the right, and adjacent wrapped line
        pad_left = max(120.0, w * 0.35)
        pad_right = max(64.0, w * 0.20)
        pad_top = max(22.0, h * 0.45)
        pad_bottom = max(22.0, h * 0.45)
        scope = "expanded_context"
    elif candidate.kind in {"ocr_low_conf", "cmap_garbled", "uninspected", "scanned_image"}:
        pad_left = max(32.0, w * 0.10)
        pad_right = max(32.0, w * 0.10)
        pad_top = max(20.0, h * 0.25)
        pad_bottom = max(20.0, h * 0.25)
        scope = candidate.coverage_scope if candidate.coverage_scope != "roi" else "roi"
    else:
        pad_left = max(28.0, w * 0.12)
        pad_right = max(28.0, w * 0.12)
        pad_top = max(16.0, h * 0.30)
        pad_bottom = max(16.0, h * 0.30)
        scope = "single_line" if (h <= 26.0 and w <= 420.0 and not candidate.preserve_kv_context) else "roi"

    expanded = (max(0.0, x0 - pad_left), max(0.0, y0 - pad_top), x1 + pad_right, y1 + pad_bottom)
    if page_rect is not None:
        clamped = _clamp_bbox(expanded, page_rect)
        if clamped is None:
            return candidate
    else:
        clamped = (round(expanded[0], 2), round(expanded[1], 2), round(expanded[2], 2), round(expanded[3], 2))
    return RoiCandidate(
        side=candidate.side,
        page_no=candidate.page_no,
        bbox_pdf=clamped,
        kind=candidate.kind,
        priority=candidate.priority,
        reasons=candidate.reasons,
        coverage_scope=scope,
        preserve_kv_context=candidate.preserve_kv_context,
        preserve_table_context=candidate.preserve_table_context,
        cannot_safely_crop=candidate.cannot_safely_crop,
        has_small_font_or_dense_digits=candidate.has_small_font_or_dense_digits,
        diff_ids=candidate.diff_ids,
        semantic_tags=candidate.semantic_tags,
    )


def _boxes_should_merge(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
    *,
    gap_pt: float = 18.0,
    same_line_horiz_gap_pt: float = 64.0,
) -> bool:
    if not (
        a[2] + gap_pt < b[0]
        or b[2] + gap_pt < a[0]
        or a[3] + gap_pt < b[1]
        or b[3] + gap_pt < a[1]
    ):
        return True
    # Merge adjacent diffs on the SAME horizontal text line band so one line never splits into 2 model calls
    y_overlap = min(a[3], b[3]) - max(a[1], b[1])
    min_h = max(1.0, min(a[3] - a[1], b[3] - b[1]))
    if y_overlap >= 0.40 * min_h:
        h_gap = max(b[0] - a[2], a[0] - b[2], 0.0)
        if h_gap <= same_line_horiz_gap_pt:
            return True
    return False


def merge_roi_candidates(
    candidates: list[RoiCandidate],
    *,
    gap_pt: float = 18.0,
) -> list[RoiCandidate]:
    """Iteratively merge overlapping or adjacent ROI candidates on the same `(side, page_no)`."""
    if len(candidates) <= 1:
        return list(candidates)

    # Full-page or unsafe-to-crop items supersede small crops on the same page
    if any(c.bbox_pdf is None or c.cannot_safely_crop for c in candidates):
        top = max(candidates, key=lambda c: c.priority)
        all_reasons = tuple(dict.fromkeys(r for c in candidates for r in c.reasons))
        all_diffs = tuple(dict.fromkeys(d for c in candidates for d in c.diff_ids))
        all_tags = tuple(dict.fromkeys(t for c in candidates for t in c.semantic_tags))
        return [
            RoiCandidate(
                side=top.side,
                page_no=top.page_no,
                bbox_pdf=None,
                kind=top.kind,
                priority=top.priority,
                reasons=all_reasons,
                coverage_scope="full_page",
                preserve_kv_context=any(c.preserve_kv_context for c in candidates),
                preserve_table_context=any(c.preserve_table_context for c in candidates),
                cannot_safely_crop=any(c.cannot_safely_crop for c in candidates),
                has_small_font_or_dense_digits=any(c.has_small_font_or_dense_digits for c in candidates),
                diff_ids=all_diffs,
                semantic_tags=all_tags,
            )
        ]

    working = list(candidates)
    merged_any = True
    while merged_any:
        merged_any = False
        next_list: list[RoiCandidate] = []
        used = [False] * len(working)
        for i in range(len(working)):
            if used[i]:
                continue
            cur = working[i]
            used[i] = True
            for j in range(i + 1, len(working)):
                if used[j]:
                    continue
                other = working[j]
                if cur.bbox_pdf is not None and other.bbox_pdf is not None and _boxes_should_merge(
                    cur.bbox_pdf, other.bbox_pdf, gap_pt=gap_pt
                ):
                    used[j] = True
                    merged_any = True
                    union_box = (
                        min(cur.bbox_pdf[0], other.bbox_pdf[0]),
                        min(cur.bbox_pdf[1], other.bbox_pdf[1]),
                        max(cur.bbox_pdf[2], other.bbox_pdf[2]),
                        max(cur.bbox_pdf[3], other.bbox_pdf[3]),
                    )
                    is_table = cur.preserve_table_context or other.preserve_table_context or cur.kind == "complex_table" or other.kind == "complex_table"
                    is_kv = cur.preserve_kv_context or other.preserve_kv_context
                    scope = "table_region" if is_table else ("expanded_context" if is_kv else "roi")
                    cur = RoiCandidate(
                        side=cur.side,
                        page_no=cur.page_no,
                        bbox_pdf=union_box,
                        kind=cur.kind if cur.priority >= other.priority else other.kind,
                        priority=max(cur.priority, other.priority),
                        reasons=tuple(dict.fromkeys(cur.reasons + other.reasons)),
                        coverage_scope=scope,
                        preserve_kv_context=is_kv,
                        preserve_table_context=is_table,
                        cannot_safely_crop=cur.cannot_safely_crop or other.cannot_safely_crop,
                        has_small_font_or_dense_digits=(
                            cur.has_small_font_or_dense_digits or other.has_small_font_or_dense_digits
                        ),
                        diff_ids=tuple(dict.fromkeys(cur.diff_ids + other.diff_ids)),
                        semantic_tags=tuple(dict.fromkeys(cur.semantic_tags + other.semantic_tags)),
                    )
            next_list.append(cur)
        working = next_list

    working.sort(key=lambda c: (-c.priority, c.bbox_pdf[1] if c.bbox_pdf else 0.0, c.bbox_pdf[0] if c.bbox_pdf else 0.0))
    return working


def extract_roi_candidates_from_result(
    result_json: dict[str, Any],
    *,
    page_no: int,
    side: str,
    page_rect: tuple[float, float, float, float] | None = None,
    low_ocr_conf_threshold: float = 0.82,
) -> list[RoiCandidate]:
    """Generate grounded ROI candidates for `(side, page_no)` strictly from deterministic evidence.

    Never fabricates ROIs without coordinates or deterministic findings.
    """
    candidates: list[RoiCandidate] = []
    side_key = "old" if side == "old" else "new"
    page_field = "oldPage" if side_key == "old" else "newPage"
    bbox_field = "oldBBoxPdf" if side_key == "old" else "newBBoxPdf"
    alt_bbox_field = "oldBbox" if side_key == "old" else "newBbox"
    text_field = "oldText" if side_key == "old" else "newText"

    # 1. Diffs on this side & page
    for idx, diff in enumerate(result_json.get("diffs") or []):
        if not isinstance(diff, dict):
            continue
        dp = diff.get(page_field)
        if dp is None:
            continue
        try:
            if int(dp) != int(page_no):
                continue
        except (TypeError, ValueError):
            continue

        diff_type = str(diff.get("diffType") or diff.get("category") or "text").strip().lower()
        diff_id = str(diff.get("id") or f"diff-{idx}")
        ev = diff.get("evidence") if isinstance(diff.get("evidence"), dict) else {}
        text_val = str(diff.get(text_field) or "")
        other_text = str(diff.get("newText" if side_key == "old" else "oldText") or "")
        combined_text = f"{text_val} {other_text}".strip()

        bbox = _parse_bbox(diff.get(bbox_field) or diff.get(alt_bbox_field) or diff.get("bboxPdf") or diff.get("bbox"))
        sensitive_num = has_sensitive_numeric_or_clause_signal(combined_text) or diff_type in {"numeric", "amount", "date"}
        is_table = "table" in diff_type or bool(diff.get("tableId"))
        is_cmap = diff_type == "font_encoding_cmap"
        has_ocr = bool(ev.get("hasOcrSource") or ev.get("ocrConfidence") is not None)
        low_conf = ev.get("ocrConfidence") is not None and float(ev.get("ocrConfidence")) < low_ocr_conf_threshold

        if is_cmap:
            kind, prio = "cmap_garbled", 98
        elif is_table:
            kind, prio = "complex_table", 92
        elif sensitive_num:
            kind, prio = "numeric_diff", 90
        elif low_conf or has_ocr:
            kind, prio = "ocr_low_conf", 85
        elif diff_type in {"graphic", "image", "stamp", "qr"}:
            kind, prio = "scanned_image", 80
        else:
            kind, prio = "text_diff", 70

        if bbox is not None and page_rect is not None:
            bbox = _clamp_bbox(bbox, page_rect)

        cannot_crop = bool(
            is_table and (bool(diff.get("crossPageContinuation")) or bool(diff.get("boundaryUncertain")))
        )
        cand = RoiCandidate(
            side=side_key,
            page_no=page_no,
            bbox_pdf=None if cannot_crop else bbox,
            kind=kind,
            priority=prio,
            reasons=(f"diff:{diff_type}",),
            coverage_scope="full_page" if (bbox is None or cannot_crop) else ("table_region" if is_table else "roi"),
            preserve_kv_context=sensitive_num,
            preserve_table_context=is_table,
            cannot_safely_crop=cannot_crop,
            has_small_font_or_dense_digits=sensitive_num or is_table,
            diff_ids=(diff_id,),
            semantic_tags=tuple(t for t in (("numeric" if sensitive_num else ""), ("table" if is_table else ""), ("cmap" if is_cmap else "")) if t),
        )
        candidates.append(expand_roi_with_context(cand, page_rect=page_rect))

    # 2. Uninspected regions from coverage summary
    summary = result_json.get("summary") if isinstance(result_json.get("summary"), dict) else {}
    coverage = summary.get("coverage") if isinstance(summary.get("coverage"), dict) else {}
    for reg in coverage.get("uninspectedRegions") or []:
        if not isinstance(reg, dict):
            continue
        reg_side = str(reg.get("side") or "").strip().lower()
        if reg_side in {"old", "new"} and reg_side != side_key:
            continue
        reg_pages: list[int] = []
        for k in (page_field, "page", "pageNumber"):
            if reg.get(k) is not None:
                try:
                    reg_pages.append(int(reg[k]))
                except (TypeError, ValueError):
                    pass
        if page_no not in reg_pages:
            continue
        reason = str(reg.get("reason") or "uninspected_region")
        bbox = _parse_bbox(reg.get("bboxPdf") or reg.get("bbox") or reg.get(bbox_field))
        if bbox is not None and page_rect is not None:
            bbox = _clamp_bbox(bbox, page_rect)
        is_cmap = "cmap" in reason.lower() or "garbled" in reason.lower()
        cand = RoiCandidate(
            side=side_key,
            page_no=page_no,
            bbox_pdf=bbox,
            kind="cmap_garbled" if is_cmap else "uninspected",
            priority=100,
            reasons=(f"uninspected:{reason}",),
            coverage_scope="full_page" if bbox is None else "roi",
            preserve_kv_context=True,
            cannot_safely_crop=(bbox is None),
            has_small_font_or_dense_digits=True,
            semantic_tags=("uninspected",),
        )
        candidates.append(expand_roi_with_context(cand, page_rect=page_rect))

    # 3. Core-field anomalies (policy_contract / product_manual)
    for chk in result_json.get("coreChecks") or []:
        if not isinstance(chk, dict):
            continue
        status = str(chk.get("status") or chk.get("verdict") or "").strip().upper()
        if status in {"PASS", "MATCH", "CONSISTENT", "OK", ""}:
            continue
        field_key = str(chk.get("fieldKey") or chk.get("field") or chk.get("name") or "")
        chk_page = chk.get(page_field) or chk.get("page") or chk.get("pageNo")
        if chk_page is None:
            continue
        try:
            if int(chk_page) != int(page_no):
                continue
        except (TypeError, ValueError):
            continue
        bbox = _parse_bbox(chk.get(bbox_field) or chk.get("bboxPdf") or chk.get("bbox"))
        if bbox is not None and page_rect is not None:
            bbox = _clamp_bbox(bbox, page_rect)
        is_table = "table" in field_key.lower() or field_key in {"CashValueTable", "BenefitTableSummary"}
        cand = RoiCandidate(
            side=side_key,
            page_no=page_no,
            bbox_pdf=bbox,
            kind="complex_table" if is_table else "core_field",
            priority=96 if field_key in HIGH_RISK_INSURANCE_FIELDS else 88,
            reasons=(f"core_field:{field_key}:{status}",),
            coverage_scope="full_page" if bbox is None else ("table_region" if is_table else "expanded_context"),
            preserve_kv_context=not is_table,
            preserve_table_context=is_table,
            cannot_safely_crop=(bbox is None),
            has_small_font_or_dense_digits=True,
            semantic_tags=("core_field", field_key) if field_key else ("core_field",),
        )
        candidates.append(expand_roi_with_context(cand, page_rect=page_rect))

    # 4. Page-level telemetry (`pages[]`) — low-confidence OCR blocks, tables, CMap/scan anomalies
    pages_list = result_json.get(f"{side_key}Pages") or result_json.get("pages") or []
    for pg in pages_list:
        if not isinstance(pg, dict):
            continue
        try:
            if int(pg.get("pageNumber") or pg.get("pageNo") or 0) != int(page_no):
                continue
        except (TypeError, ValueError):
            continue

        if pg.get("garbledNativeText"):
            candidates.append(
                RoiCandidate(
                    side=side_key,
                    page_no=page_no,
                    bbox_pdf=None,
                    kind="cmap_garbled",
                    priority=100,
                    reasons=("page_garbled_cmap",),
                    coverage_scope="full_page",
                    cannot_safely_crop=True,
                    has_small_font_or_dense_digits=True,
                    semantic_tags=("cmap",),
                )
            )
        if pg.get("ocrError") or pg.get("needsOcr") or not pg.get("textExtractable", True):
            ocr_blocks = pg.get("ocrBlocks") or []
            added_block = False
            for blk in ocr_blocks:
                if not isinstance(blk, dict):
                    continue
                conf = blk.get("confidence", blk.get("score"))
                if conf is not None and float(conf) >= low_ocr_conf_threshold:
                    continue
                bb = _parse_bbox(blk.get("bboxPdf") or blk.get("bbox"))
                if bb is not None and page_rect is not None:
                    bb = _clamp_bbox(bb, page_rect)
                if bb is not None:
                    added_block = True
                    cand = RoiCandidate(
                        side=side_key,
                        page_no=page_no,
                        bbox_pdf=bb,
                        kind="ocr_low_conf",
                        priority=86,
                        reasons=(f"ocr_block_low_conf:{float(conf):.2f}" if conf is not None else "ocr_block_uncertain",),
                        coverage_scope="roi",
                        preserve_kv_context=has_sensitive_numeric_or_clause_signal(str(blk.get("text") or "")),
                        has_small_font_or_dense_digits=True,
                        semantic_tags=("ocr_low_conf",),
                    )
                    candidates.append(expand_roi_with_context(cand, page_rect=page_rect))
            if not added_block:
                candidates.append(
                    RoiCandidate(
                        side=side_key,
                        page_no=page_no,
                        bbox_pdf=None,
                        kind="scanned_image" if not pg.get("ocrError") else "ocr_low_conf",
                        priority=90 if pg.get("ocrError") else 78,
                        reasons=("local_ocr_error" if pg.get("ocrError") else "scanned_page_full",),
                        coverage_scope="full_page",
                        cannot_safely_crop=True,
                        has_small_font_or_dense_digits=True,
                        semantic_tags=("scanned",),
                    )
                )

        if pg.get("crossPageTableContinuation") or pg.get("singleRowTableRegions"):
            candidates.append(
                RoiCandidate(
                    side=side_key,
                    page_no=page_no,
                    bbox_pdf=None,
                    kind="complex_table",
                    priority=94,
                    reasons=("cross_page_table_continuation_unsafe_crop",),
                    coverage_scope="full_page",
                    preserve_table_context=True,
                    cannot_safely_crop=True,
                    has_small_font_or_dense_digits=True,
                    semantic_tags=("cross_page_table",),
                )
            )
        else:
            for tbl in pg.get("tables") or []:
                if not isinstance(tbl, dict):
                    continue
                if not (tbl.get("boundaryUncertain") or tbl.get("hasMergedCells") or tbl.get("mergedCells") or pg.get("tableError")):
                    continue
                bb = _parse_bbox(tbl.get("bboxPdf") or tbl.get("bbox"))
                if bb is not None and page_rect is not None:
                    bb = _clamp_bbox(bb, page_rect)
                cand = RoiCandidate(
                    side=side_key,
                    page_no=page_no,
                    bbox_pdf=bb,
                    kind="complex_table",
                    priority=92,
                    reasons=("complex_table_region",),
                    coverage_scope="table_region" if bb is not None else "full_page",
                    preserve_table_context=True,
                    cannot_safely_crop=(bb is None),
                    has_small_font_or_dense_digits=True,
                    semantic_tags=("table",),
                )
                candidates.append(expand_roi_with_context(cand, page_rect=page_rect))

    return candidates


def plan_page_rois(
    candidates: list[RoiCandidate],
    *,
    side: str,
    page_no: int,
    profile: DocumentAIProfile,
    page_rect: tuple[float, float, float, float] = (0.0, 0.0, DEFAULT_PAGE_WIDTH_PT, DEFAULT_PAGE_HEIGHT_PT),
    max_rois_per_page: int = 4,
    max_roi_area_ratio: float = 0.65,
    merge_gap_pt: float = 18.0,
    base_full_page_cost_ms: float | None = None,
    per_request_overhead_ms: float | None = None,
    cached_roi_count: int = 0,
    force_full_page: bool = False,
) -> RoiPlan:
    """Cost-aware decision comparing merged ROI crops vs single full-page invocation."""
    if not candidates:
        return RoiPlan(
            side=side,
            page_no=page_no,
            mode="skip_no_evidence",
            regions=[],
            decision_reason="无有效区域坐标或困难页证据，拒绝盲目生成 ROI",
        )

    page_area = max(1.0, (page_rect[2] - page_rect[0]) * (page_rect[3] - page_rect[1]))
    # Conservative default latency priors (explicitly NOT claimed as real P50/P95).
    if base_full_page_cost_ms is None:
        full_cost = 60_000.0 if profile == DocumentAIProfile.VL else 5_000.0
    else:
        full_cost = max(100.0, float(base_full_page_cost_ms))

    if per_request_overhead_ms is None:
        req_overhead = 6_000.0 if profile == DocumentAIProfile.VL else 450.0
    else:
        req_overhead = max(50.0, float(per_request_overhead_ms))

    merged = merge_roi_candidates(candidates, gap_pt=merge_gap_pt)
    if force_full_page or any(c.bbox_pdf is None or c.cannot_safely_crop for c in merged):
        full_cand = RoiCandidate(
            side=side,
            page_no=page_no,
            bbox_pdf=None,
            kind=merged[0].kind,
            priority=max(c.priority for c in merged),
            reasons=tuple(dict.fromkeys(r for c in merged for r in c.reasons)),
            coverage_scope="full_page",
            preserve_kv_context=any(c.preserve_kv_context for c in merged),
            preserve_table_context=any(c.preserve_table_context for c in merged),
            cannot_safely_crop=any(c.cannot_safely_crop for c in merged),
            has_small_font_or_dense_digits=any(c.has_small_font_or_dense_digits for c in merged),
            diff_ids=tuple(dict.fromkeys(d for c in merged for d in c.diff_ids)),
            semantic_tags=tuple(dict.fromkeys(t for c in merged for t in c.semantic_tags)),
        )
        return RoiPlan(
            side=side,
            page_no=page_no,
            mode="full_page",
            regions=[full_cand],
            estimated_roi_cost_ms=full_cost,
            estimated_full_page_cost_ms=full_cost,
            roi_area_ratio=1.0,
            decision_reason="强制整页模式或存在跨页续表/无锚定整页异常，无法安全裁剪，采用整页辅助识别",
        )

    total_roi_area = sum(c.area_pt2 for c in merged)
    area_ratio = min(1.0, total_roi_area / page_area)

    # Estimate cost per ROI: fixed request overhead + area-scaled visual/autoregressive cost
    roi_costs: list[float] = []
    for idx, cand in enumerate(merged):
        frac = max(0.05, min(1.0, cand.area_pt2 / page_area))
        complexity_mult = 1.25 if cand.preserve_table_context else 1.0
        # Cached ROIs avoid model inference cost
        if idx < cached_roi_count:
            roi_costs.append(15.0)
        else:
            variable_cost = (full_cost - req_overhead) * (frac ** 0.85) * complexity_mult
            roi_costs.append(req_overhead + max(100.0, variable_cost))
    est_roi_total = sum(roi_costs)

    if len(merged) > max(1, int(max_rois_per_page)):
        # Too many fragmented ROIs -> prefer single full-page call to avoid repeated model overhead
        full_cand = _collapse_to_full_page(merged, side=side, page_no=page_no)
        return RoiPlan(
            side=side,
            page_no=page_no,
            mode="full_page",
            regions=[full_cand],
            estimated_roi_cost_ms=est_roi_total,
            estimated_full_page_cost_ms=full_cost,
            roi_area_ratio=area_ratio,
            decision_reason=f"合并后 ROI 数量（{len(merged)}）超过单页上限（{max_rois_per_page}），改为单次整页解析以避免多请求固定开销膨胀",
        )

    if area_ratio > max_roi_area_ratio:
        full_cand = _collapse_to_full_page(merged, side=side, page_no=page_no)
        return RoiPlan(
            side=side,
            page_no=page_no,
            mode="full_page",
            regions=[full_cand],
            estimated_roi_cost_ms=est_roi_total,
            estimated_full_page_cost_ms=full_cost,
            roi_area_ratio=area_ratio,
            decision_reason=f"ROI 总面积占比 {area_ratio:.1%} 超过阈值 {max_roi_area_ratio:.0%}，整页单次调用更具性价比且上下文更完整",
        )

    if est_roi_total >= full_cost * 0.92:
        full_cand = _collapse_to_full_page(merged, side=side, page_no=page_no)
        return RoiPlan(
            side=side,
            page_no=page_no,
            mode="full_page",
            regions=[full_cand],
            estimated_roi_cost_ms=est_roi_total,
            estimated_full_page_cost_ms=full_cost,
            roi_area_ratio=area_ratio,
            decision_reason=f"多区域预计总成本 ({est_roi_total:.0f}ms) 未显著低于整页 ({full_cost:.0f}ms)，选择整页识别",
        )

    return RoiPlan(
        side=side,
        page_no=page_no,
        mode="roi",
        regions=merged,
        estimated_roi_cost_ms=est_roi_total,
        estimated_full_page_cost_ms=full_cost,
        roi_area_ratio=area_ratio,
        decision_reason=f"选择 {len(merged)} 个合并 ROI（面积占比 {area_ratio:.1%}），预计成本 {est_roi_total:.0f}ms < 整页 {full_cost:.0f}ms",
    )


def _collapse_to_full_page(candidates: list[RoiCandidate], *, side: str, page_no: int) -> RoiCandidate:
    return RoiCandidate(
        side=side,
        page_no=page_no,
        bbox_pdf=None,
        kind=candidates[0].kind,
        priority=max(c.priority for c in candidates),
        reasons=tuple(dict.fromkeys(r for c in candidates for r in c.reasons)),
        coverage_scope="full_page",
        preserve_kv_context=any(c.preserve_kv_context for c in candidates),
        preserve_table_context=any(c.preserve_table_context for c in candidates),
        cannot_safely_crop=any(c.cannot_safely_crop for c in candidates),
        has_small_font_or_dense_digits=any(c.has_small_font_or_dense_digits for c in candidates),
        diff_ids=tuple(dict.fromkeys(d for c in candidates for d in c.diff_ids)),
        semantic_tags=tuple(dict.fromkeys(t for c in candidates for t in c.semantic_tags)),
    )


def choose_adaptive_dpi(
    *,
    width_pt: float,
    height_pt: float,
    is_full_page: bool,
    has_small_font_or_dense_digits: bool = False,
    is_table: bool = False,
    is_low_quality_scan: bool = False,
    base_dpi: int = 150,
    min_dpi: int = 150,
    max_dpi: int = 220,
    max_image_pixels: int = 4_000_000,
    fine_numeric_boost: bool = False,
) -> AdaptiveDpiDecision:
    """Content-aware DPI selection protecting decimal points, digits, signs, units & table lines.

    Never drops below `min_dpi` (default 150) unless strictly required by `max_image_pixels`.
    When `fine_numeric_boost=True` on compact local numeric ROIs, elevates to 300-360 DPI
    strictly gated by `max_image_pixels`.
    """
    eff_max_dpi = max(max_dpi, 360) if (fine_numeric_boost and not is_full_page) else max_dpi
    target_dpi = max(min_dpi, int(base_dpi))
    reason = "standard_baseline_150dpi"

    if not is_full_page:
        # Local ROIs have much smaller pixel footprint: elevate clarity for critical digits/tables/scans!
        if fine_numeric_boost and has_small_font_or_dense_digits and (width_pt * height_pt) <= 85_000.0:
            target_dpi = min(eff_max_dpi, max(target_dpi, 320))
            reason = "roi_fine_numeric_decimal_320dpi"
        elif has_small_font_or_dense_digits and is_table:
            target_dpi = min(eff_max_dpi, max(target_dpi, 200))
            reason = "roi_table_dense_digits_200dpi"
        elif has_small_font_or_dense_digits:
            target_dpi = min(eff_max_dpi, max(target_dpi, 200))
            reason = "roi_critical_numeric_clarity_200dpi"
        elif is_low_quality_scan:
            target_dpi = min(eff_max_dpi, max(target_dpi, 180))
            reason = "roi_degraded_scan_180dpi"
        else:
            target_dpi = min(eff_max_dpi, max(target_dpi, 165))
            reason = "roi_standard_clarity_165dpi"
    else:
        if is_low_quality_scan or (has_small_font_or_dense_digits and is_table):
            target_dpi = min(eff_max_dpi, max(target_dpi, 165))
            reason = "full_page_high_detail_165dpi"

    scale = float(target_dpi) / 72.0
    est_pixels = int(round((max(1.0, width_pt) * scale) * (max(1.0, height_pt) * scale)))
    capped = False
    if est_pixels > max_image_pixels and est_pixels > 0:
        shrink = (float(max_image_pixels) / float(est_pixels)) ** 0.5
        target_dpi = max(72, int(target_dpi * shrink * 0.96))
        scale = float(target_dpi) / 72.0
        est_pixels = int(round((max(1.0, width_pt) * scale) * (max(1.0, height_pt) * scale)))
        capped = True
        reason = f"{reason}_capped_by_pixel_budget"

    return AdaptiveDpiDecision(
        dpi=target_dpi,
        reason=reason,
        estimated_pixels=est_pixels,
        capped_by_budget=capped,
    )


def render_pdf_region_png(
    pdf_path: Path,
    page_no: int,
    *,
    roi_bbox_pdf: tuple[float, float, float, float] | None = None,
    coverage_scope: str = "full_page",
    base_dpi: int = 150,
    adaptive_dpi: bool = True,
    has_small_font_or_dense_digits: bool = False,
    fine_numeric_boost: bool = False,
    is_table: bool = False,
    is_low_quality_scan: bool = False,
    max_pixels: int = 4_000_000,
    max_payload_bytes: int = 8 * 1024 * 1024,
    pad_px: int = 0,
    allow_safe_direct_xobject: bool = False,
    affine_2x3: tuple[tuple[float, float, float], tuple[float, float, float]] | None = None,
    non_linear_transform_applied: bool = False,
    non_linear_reason: str = "",
) -> RenderedRegion:
    """Render a full PDF page or exact PDF-coordinate ROI clip to lossless PNG.

    Properly accounts for CropBox, MediaBox, page rotation, coordinate clamping,
    safe direct XObject crop extraction (when proven visible-equivalent), optional
    padding, fine numeric 300-360 DPI boost (strictly gated by pixel budgets),
    payload size caps, and complete 7-stage inverse coordinate chain metadata.
    """
    import pymupdf

    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF 文件不存在：{pdf_path.name}")

    t0 = time.monotonic()
    doc = pymupdf.open(str(pdf_path))
    try:
        idx = int(page_no) - 1
        if idx < 0 or idx >= doc.page_count:
            raise ValueError(f"页码越界：page={page_no}, total={doc.page_count}")
        page = doc.load_page(idx)

        # PyMuPDF `page.rect` is already in visual coordinates (accounting for CropBox & rotation).
        p_rect = page.rect
        page_tuple = (float(p_rect.x0), float(p_rect.y0), float(p_rect.x1), float(p_rect.y1))
        cb = page.cropbox
        crop_tuple = (float(cb.x0), float(cb.y0), float(cb.x1), float(cb.y1))
        mb = page.mediabox
        media_tuple = (float(mb.x0), float(mb.y0), float(mb.x1), float(mb.y1))
        rotation = int(page.rotation or 0)

        is_full_page = roi_bbox_pdf is None
        if roi_bbox_pdf is not None:
            clamped = _clamp_bbox(roi_bbox_pdf, page_tuple, min_side_pt=8.0)
            if clamped is None:
                raise ValueError(f"非法 ROI 坐标：{roi_bbox_pdf}（页面边界：{page_tuple}）")
            clip_tuple = clamped
            clip_rect = pymupdf.Rect(*clip_tuple)
        else:
            clip_tuple = page_tuple
            clip_rect = p_rect

        clip_w_pt = max(1.0, clip_tuple[2] - clip_tuple[0])
        clip_h_pt = max(1.0, clip_tuple[3] - clip_tuple[1])
        pad_i = max(0, min(64, int(pad_px)))

        # Auto-enable fine numeric 320 DPI clarity boost ONLY on compact single-line R1 numeric ROIs
        # (regular expanded_context KV ROIs stay at crisp 200 DPI to prevent pixel bloat)
        eff_fine_boost = bool(
            fine_numeric_boost
            or (
                adaptive_dpi
                and not is_full_page
                and has_small_font_or_dense_digits
                and not is_table
                and coverage_scope == "single_line"
                and clip_h_pt <= 48.0
                and (clip_w_pt * clip_h_pt) <= 22_000.0
            )
        )

        extraction_mode = "RENDERED_VISIBLE_PAGE"
        xobj_ctm: tuple[float, float, float, float, float, float] | None = None
        png_bytes = b""
        width_px = 0
        height_px = 0
        cur_dpi = int(base_dpi)
        dpi_reason = f"fixed_{cur_dpi}dpi"
        raw_crop_w_px = 0
        raw_crop_h_px = 0

        # Optional safe direct XObject extraction (ONLY when proven visible-equivalent: 1 full-page unmasked/unrotated/unoverlapped image)
        if allow_safe_direct_xobject and rotation == 0:
            try:
                from app.services.document_ai.profiler import _analyze_page_xobjects
                import cv2
                import numpy as np

                t_flags = getattr(pymupdf, "TEXT_PRESERVE_WHITESPACE", 2)
                tdict = page.get_text("dict", flags=t_flags) or {}
                tboxes = [
                    tuple(float(v) for v in blk["bbox"])
                    for blk in (tdict.get("blocks") or [])
                    if int(blk.get("type", 0)) == 0 and blk.get("bbox") and len(blk["bbox"]) == 4
                ]
                dboxes = [
                    (float(d["rect"].x0), float(d["rect"].y0), float(d["rect"].x1), float(d["rect"].y1))
                    for d in (page.get_drawings() or [])
                    if d.get("rect") is not None
                ]
                xobjs, _ = _analyze_page_xobjects(doc, page, text_bboxes=tboxes, drawing_bboxes=dboxes)
                if (
                    len(xobjs) == 1
                    and not tboxes
                    and not dboxes
                    and xobjs[0].safe_direct_extract
                    and xobjs[0].page_coverage_ratio >= 0.96
                    and xobjs[0].xref > 0
                ):
                    xo = xobjs[0]
                    raw_info = doc.extract_image(xo.xref)
                    raw_bytes = raw_info.get("image") if isinstance(raw_info, dict) else None
                    if raw_bytes:
                        dec = cv2.imdecode(np.frombuffer(raw_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
                        if dec is not None and dec.size > 0:
                            ih, iw = dec.shape[:2]
                            sx_im = float(iw) / max(1.0, p_rect.width)
                            sy_im = float(ih) / max(1.0, p_rect.height)
                            cx0_px = max(0, min(iw - 1, int(round((clip_tuple[0] - page_tuple[0]) * sx_im))))
                            cy0_px = max(0, min(ih - 1, int(round((clip_tuple[1] - page_tuple[1]) * sy_im))))
                            cx1_px = max(cx0_px + 1, min(iw, int(round((clip_tuple[2] - page_tuple[0]) * sx_im))))
                            cy1_px = max(cy0_px + 1, min(ih, int(round((clip_tuple[3] - page_tuple[1]) * sy_im))))
                            crop_bgr = dec[cy0_px:cy1_px, cx0_px:cx1_px]
                            if (crop_bgr.shape[0] * crop_bgr.shape[1]) > max_pixels:
                                shrink = (float(max_pixels) / float(crop_bgr.shape[0] * crop_bgr.shape[1])) ** 0.5
                                nw = max(16, int(crop_bgr.shape[1] * shrink))
                                nh = max(16, int(crop_bgr.shape[0] * shrink))
                                crop_bgr = cv2.resize(crop_bgr, (nw, nh), interpolation=cv2.INTER_AREA)
                            raw_crop_h_px, raw_crop_w_px = crop_bgr.shape[:2]
                            if pad_i > 0:
                                crop_bgr = cv2.copyMakeBorder(
                                    crop_bgr, pad_i, pad_i, pad_i, pad_i, cv2.BORDER_CONSTANT, value=(255, 255, 255)
                                )
                            ok_enc, enc_buf = cv2.imencode(".png", crop_bgr)
                            if ok_enc and len(enc_buf) <= max_payload_bytes:
                                png_bytes = enc_buf.tobytes()
                                height_px, width_px = crop_bgr.shape[:2]
                                cur_dpi = max(72, int(round((raw_crop_w_px / clip_w_pt) * 72.0)))
                                dpi_reason = f"safe_direct_xobject_{cur_dpi}dpi"
                                extraction_mode = "SAFE_DIRECT_XOBJECT"
                                xobj_ctm = (p_rect.width, 0.0, 0.0, p_rect.height, page_tuple[0], page_tuple[1])
            except Exception:
                png_bytes = b""

        if not png_bytes:
            if adaptive_dpi:
                dpi_dec = choose_adaptive_dpi(
                    width_pt=clip_w_pt,
                    height_pt=clip_h_pt,
                    is_full_page=is_full_page,
                    has_small_font_or_dense_digits=has_small_font_or_dense_digits,
                    is_table=is_table,
                    is_low_quality_scan=is_low_quality_scan,
                    base_dpi=base_dpi,
                    max_image_pixels=max_pixels,
                    fine_numeric_boost=eff_fine_boost,
                )
                dpi = dpi_dec.dpi
                dpi_reason = dpi_dec.reason
            else:
                scale_raw = max(0.5, float(base_dpi) / 72.0)
                est = (clip_w_pt * scale_raw) * (clip_h_pt * scale_raw)
                if est > max_pixels and est > 0:
                    shrink = (float(max_pixels) / float(est)) ** 0.5
                    dpi = max(72, int(base_dpi * shrink * 0.96))
                    dpi_reason = "fixed_dpi_capped_by_pixels"
                else:
                    dpi = int(base_dpi)
                    dpi_reason = f"fixed_{dpi}dpi"

            # Render lossless PNG; if payload exceeds max_payload_bytes, step down DPI conservatively
            cur_dpi = dpi
            for _attempt in range(4):
                scale = max(0.4, float(cur_dpi) / 72.0)
                pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip_rect, alpha=False)
                raw_crop_w_px = int(pix.width)
                raw_crop_h_px = int(pix.height)
                if pad_i > 0:
                    import cv2
                    import numpy as np

                    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
                    if pix.n == 1:
                        arr = np.repeat(arr, 3, axis=2)
                    elif pix.n == 4:
                        arr = arr[:, :, :3]
                    padded = cv2.copyMakeBorder(
                        cv2.cvtColor(arr, cv2.COLOR_RGB2BGR),
                        pad_i,
                        pad_i,
                        pad_i,
                        pad_i,
                        cv2.BORDER_CONSTANT,
                        value=(255, 255, 255),
                    )
                    ok_e, buf = cv2.imencode(".png", padded)
                    assert ok_e
                    png_bytes = buf.tobytes()
                    height_px, width_px = padded.shape[:2]
                else:
                    png_bytes = pix.tobytes("png")
                    width_px = raw_crop_w_px
                    height_px = raw_crop_h_px
                if len(png_bytes) <= max_payload_bytes and (width_px * height_px) <= max_pixels:
                    break
                cur_dpi = max(72, int(cur_dpi * 0.8))
                dpi_reason = f"{dpi_reason}_payload_capped"

        scale_x = float(raw_crop_w_px or width_px) / clip_w_pt
        scale_y = float(raw_crop_h_px or height_px) / clip_h_pt
        pixel_count = width_px * height_px
        full_scale = float(base_dpi) / 72.0
        full_page_est = max(1, int(round((p_rect.width * full_scale) * (p_rect.height * full_scale))))
        reduction = max(0.0, 1.0 - (float(pixel_count) / float(full_page_est)))
        render_ms = (time.monotonic() - t0) * 1000.0

        return RenderedRegion(
            image_bytes=png_bytes,
            mime_type="image/png",
            width_px=width_px,
            height_px=height_px,
            dpi=cur_dpi,
            dpi_reason=dpi_reason,
            pdf_crop_rect=clip_tuple,
            page_rect=page_tuple,
            cropbox_rect=crop_tuple,
            mediabox_rect=media_tuple,
            rotation=rotation,
            scale_x=scale_x,
            scale_y=scale_y,
            coverage_scope="full_page" if is_full_page else coverage_scope,
            is_full_page=is_full_page,
            pixel_count=pixel_count,
            full_page_pixel_estimate=full_page_est,
            pixel_reduction_ratio=reduction,
            render_ms=render_ms,
            extraction_mode=extraction_mode,
            pad_left_px=float(pad_i),
            pad_top_px=float(pad_i),
            pad_right_px=float(pad_i),
            pad_bottom_px=float(pad_i),
            affine_2x3=affine_2x3,
            xobject_ctm=xobj_ctm,
            non_linear_transform_applied=non_linear_transform_applied,
            non_linear_reason=non_linear_reason,
        )
    finally:
        doc.close()


def map_pixel_bbox_to_pdf(
    pixel_bbox: list[float] | None,
    region: RenderedRegion,
) -> list[float] | None:
    """Inverse-map a `[x0, y0, x1, y1]` pixel bbox in the cropped image back to PDF page coordinates."""
    if not pixel_bbox or len(pixel_bbox) != 4:
        return None
    res = region.coordinate_chain.map_model_bbox_to_pdf(pixel_bbox)
    return res.visual_pdf_bbox if res.ok else None


def map_pixel_polygon_to_pdf(
    polygon: list[list[float]] | None,
    region: RenderedRegion,
) -> list[list[float]] | None:
    if not polygon:
        return None
    res = region.coordinate_chain.map_model_polygon_to_pdf(polygon)
    return res.visual_pdf_polygon if res.ok else None


def extract_roi_candidates_from_visual_diff(
    visual_diff_boxes_pdf: list[tuple[float, float, float, float]],
    *,
    side: str,
    page_no: int,
    page_profile_regions: list[dict[str, Any]] | None = None,
    page_rect: tuple[float, float, float, float] | None = None,
) -> list[RoiCandidate]:
    """Build semantic 5-level ROI candidates from L1-B visual prescreen diff bboxes.

    Snaps visual diff boxes to intersecting semantic regions from a Reference PageProfile
    (e.g., full table header/row/column boundary or key business KV field) so amounts,
    decimal points, units, negative signs, %, or headers are NEVER truncated.
    """
    candidates: list[RoiCandidate] = []
    regions = page_profile_regions or []

    for idx, dbox in enumerate(visual_diff_boxes_pdf):
        if len(dbox) != 4 or dbox[2] <= dbox[0] or dbox[3] <= dbox[1]:
            continue
        snapped = (float(dbox[0]), float(dbox[1]), float(dbox[2]), float(dbox[3]))
        preserve_table = False
        preserve_kv = True
        cannot_crop = False
        kind = "scanned_image"
        prio = 86
        tags: list[str] = ["visual_prescreen_diff"]
        reasons: list[str] = [f"visual_diff_roi_{idx + 1}"]

        for reg in regions:
            rbb = _parse_bbox(reg.get("bboxPdf"))
            if rbb is None:
                continue
            ix0 = max(snapped[0], rbb[0])
            iy0 = max(snapped[1], rbb[1])
            ix1 = min(snapped[2], rbb[2])
            iy1 = min(snapped[3], rbb[3])
            if ix1 <= ix0 or iy1 <= iy0:
                continue
            rtype = str(reg.get("regionType") or "")
            if rtype == "cross_page_table":
                cannot_crop = True
                preserve_table = True
                kind = "complex_table"
                prio = 96
                tags.append("cross_page_table")
                reasons.append("snapped_cross_page_table_full_page")
                break
            if rtype in {"simple_table", "complex_table", "merged_cell_table"}:
                snapped = (
                    min(snapped[0], rbb[0]),
                    min(snapped[1], rbb[1]),
                    max(snapped[2], rbb[2]),
                    max(snapped[3], rbb[3]),
                )
                preserve_table = True
                kind = "complex_table"
                prio = 94
                tags.append(rtype)
                reasons.append(f"snapped_to_{rtype}")
            elif rtype == "key_business_field":
                snapped = (
                    min(snapped[0], rbb[0]),
                    min(snapped[1], rbb[1]),
                    max(snapped[2], rbb[2]),
                    max(snapped[3], rbb[3]),
                )
                preserve_kv = True
                kind = "core_field"
                prio = 92
                tags.append("key_business_field")
                reasons.append("snapped_to_key_business_field")

        cand = RoiCandidate(
            side=side,
            page_no=page_no,
            bbox_pdf=None if cannot_crop else snapped,
            kind=kind,
            priority=prio,
            reasons=tuple(dict.fromkeys(reasons)),
            coverage_scope="full_page" if cannot_crop else ("table_region" if preserve_table else "expanded_context"),
            preserve_kv_context=preserve_kv,
            preserve_table_context=preserve_table,
            cannot_safely_crop=cannot_crop,
            has_small_font_or_dense_digits=True,
            semantic_tags=tuple(dict.fromkeys(tags)),
        )
        candidates.append(expand_roi_with_context(cand, page_rect=page_rect))
    return candidates


def build_comparable_roi_pair(
    old_candidates: list[RoiCandidate],
    new_candidates: list[RoiCandidate],
    *,
    position_shift_pt: tuple[float, float] = (0.0, 0.0),
) -> tuple[list[RoiCandidate], list[RoiCandidate]]:
    """Ensure baseline & target maintain comparable semantic ROI scope without erasing real position shift.

    When target shifted by `(dx, dy)`, never copies baseline's unshifted bbox verbatim onto target;
    translates counterpart fallback ONLY by the measured rigid shift and preserves original boxes.
    """
    if old_candidates and new_candidates:
        return list(old_candidates), list(new_candidates)
    dx, dy = float(position_shift_pt[0]), float(position_shift_pt[1])
    if old_candidates and not new_candidates:
        mirrored: list[RoiCandidate] = []
        for c in old_candidates:
            shifted_bb = (
                (max(0.0, c.bbox_pdf[0] + dx), max(0.0, c.bbox_pdf[1] + dy), max(8.0, c.bbox_pdf[2] + dx), max(8.0, c.bbox_pdf[3] + dy))
                if c.bbox_pdf is not None
                else None
            )
            mirrored.append(
                RoiCandidate(
                    side="new",
                    page_no=c.page_no,
                    bbox_pdf=shifted_bb,
                    kind=c.kind,
                    priority=c.priority,
                    reasons=c.reasons + ("counterpart_semantic_scope_shifted",),
                    coverage_scope=c.coverage_scope,
                    preserve_kv_context=c.preserve_kv_context,
                    preserve_table_context=c.preserve_table_context,
                    cannot_safely_crop=c.cannot_safely_crop,
                    has_small_font_or_dense_digits=c.has_small_font_or_dense_digits,
                    diff_ids=c.diff_ids,
                    semantic_tags=c.semantic_tags,
                    roi_level=c.resolved_roi_level.value,
                )
            )
        return list(old_candidates), mirrored
    if new_candidates and not old_candidates:
        mirrored = []
        for c in new_candidates:
            shifted_bb = (
                (max(0.0, c.bbox_pdf[0] - dx), max(0.0, c.bbox_pdf[1] - dy), max(8.0, c.bbox_pdf[2] - dx), max(8.0, c.bbox_pdf[3] - dy))
                if c.bbox_pdf is not None
                else None
            )
            mirrored.append(
                RoiCandidate(
                    side="old",
                    page_no=c.page_no,
                    bbox_pdf=shifted_bb,
                    kind=c.kind,
                    priority=c.priority,
                    reasons=c.reasons + ("counterpart_semantic_scope_shifted",),
                    coverage_scope=c.coverage_scope,
                    preserve_kv_context=c.preserve_kv_context,
                    preserve_table_context=c.preserve_table_context,
                    cannot_safely_crop=c.cannot_safely_crop,
                    has_small_font_or_dense_digits=c.has_small_font_or_dense_digits,
                    diff_ids=c.diff_ids,
                    semantic_tags=c.semantic_tags,
                    roi_level=c.resolved_roi_level.value,
                )
            )
        return mirrored, list(new_candidates)
    return [], []


def map_region_evidence_to_pdf_coords(
    pages: list[PageParseEvidence],
    *,
    region: RenderedRegion,
    target_page_no: int,
) -> list[PageParseEvidence]:
    """Rebind parsed evidence page number and inverse-map all bboxes/polygons to PDF page space."""
    mapped_pages: list[PageParseEvidence] = []
    for pg in pages:
        new_blocks = [
            TextBlock(
                text=b.text,
                page_no=target_page_no,
                bbox=map_pixel_bbox_to_pdf(b.bbox, region) if b.bbox is not None else None,
                polygon=map_pixel_polygon_to_pdf(b.polygon, region) if b.polygon is not None else None,
                confidence=b.confidence,
                block_type=b.block_type,
                reading_order=b.reading_order,
                source=b.source,
            )
            for b in pg.text_blocks
        ]
        new_tables = [
            TableBlock(
                page_no=target_page_no,
                html=t.html,
                markdown=t.markdown,
                rows=copy.deepcopy(t.rows),
                bbox=map_pixel_bbox_to_pdf(t.bbox, region) if t.bbox is not None else None,
                confidence=t.confidence,
                source=t.source,
            )
            for t in pg.tables
        ]
        new_elements: list[dict[str, Any]] = []
        for el in pg.layout_elements:
            if not isinstance(el, dict):
                continue
            cloned = dict(el)
            raw_bb = cloned.get("bbox")
            if isinstance(raw_bb, list) and len(raw_bb) == 4:
                cloned["roiPixelBbox"] = list(raw_bb)
                cloned["bbox"] = map_pixel_bbox_to_pdf(raw_bb, region)
            cloned["coverageScope"] = region.coverage_scope
            new_elements.append(cloned)

        mapped_pages.append(
            PageParseEvidence(
                page_no=target_page_no,
                text_blocks=new_blocks,
                tables=new_tables,
                markdown=pg.markdown,
                raw_text=pg.raw_text,
                avg_confidence=pg.avg_confidence,
                layout_elements=new_elements,
            )
        )
    return mapped_pages

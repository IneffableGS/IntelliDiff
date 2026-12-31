"""Reference Document Profiler, XObject Safety Analyzer & Template Drift Detector (Phase 0/1).

Design & privacy invariants:
- Pure deterministic local analysis using PyMuPDF (`find_tables(..., use_layout=False)`),
  NumPy, and OpenCV. Zero external network calls and zero full-page neural models.
- ZERO PII persistence: NEVER persists raw extracted text strings, customer names, IDs,
  bank accounts, policy numbers, monetary values, or raw page screenshots inside profiles
  or HTML route reports. Section classification uses strictly a fixed public insurance
  structural-label allowlist.
- Two explicit baseline roles:
  1. `authoritative_reference`: authoritative version reference for a specific business document.
  2. `template_profile_reference`: structural & routing prior ONLY — never supplies dynamic
     business field constants for other policies.
- Fail-Closed template drift guardrail: a template profile NEVER authorizes skipping visual
  verification on the target document; template mismatch or drift automatically falls back
  to generic dynamic analysis.
"""

from __future__ import annotations

import hashlib
import html
import inspect
import json
import math
import os
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np

PROFILE_SCHEMA_VERSION = "doc-profile-v1.0"
DEFAULT_RENDER_DPI = 150

# Fixed allowlist of generic public insurance document structural labels (NO dynamic values!).
_PUBLIC_SECTION_ALLOWLIST: tuple[tuple[str, str], ...] = (
    ("cover_policy", "电子保险单"),
    ("personal_contract", "个人保险合同"),
    ("policy_info", "保险单信息"),
    ("insured_plan", "投保险种"),
    ("important_notice", "重要提示"),
    ("risk_notice", "风险提示"),
    ("application_notice", "人身保险投保提示书"),
    ("application_notice_short", "投保提示"),
    ("benefit_scope", "保险责任"),
    ("exclusions", "责任免除"),
    ("cash_value_table", "现金价值表"),
    ("cash_value_generic", "现金价值"),
    ("benefit_illustration", "利益演示"),
    ("sum_assured_label", "基本保险金额"),
    ("premium_label", "保险费"),
    ("beneficiary_section", "受益人"),
    ("policy_clauses", "保险条款"),
    ("toc_section", "目录"),
    ("receipt_section", "回执"),
    ("authorization_section", "授权书"),
    ("declaration_section", "投保人声明"),
    ("endorsement_section", "批注"),
    ("schedule_table", "附表"),
    ("waiting_period_label", "等待期"),
    ("cooling_off_label", "犹豫期"),
    ("payment_period_label", "交费期间"),
    ("insurance_period_label", "保险期间"),
    ("effective_date_label", "生效日期"),
    ("bank_account_label", "银行账号"),
    ("applicant_label", "投保人"),
    ("insured_label", "被保险人"),
    ("seal_label", "签章"),
)

_HIGH_RISK_SECTION_TAGS: frozenset[str] = frozenset(
    {
        "personal_contract",
        "policy_info",
        "insured_plan",
        "benefit_scope",
        "exclusions",
        "cash_value_table",
        "cash_value_generic",
        "benefit_illustration",
        "sum_assured_label",
        "premium_label",
        "beneficiary_section",
        "waiting_period_label",
        "cooling_off_label",
        "payment_period_label",
        "insurance_period_label",
        "effective_date_label",
        "bank_account_label",
    }
)

_KEY_FIELD_LABEL_RE = re.compile(
    r"保单号|合同号|投保单号|投保险种|基本保险金额|保险金额|首期保险费|保险费合计|保险费|"
    r"生效日期|交费期间|交费方式|保险期间|等待期|犹豫期|现金价值|利益演示|责任免除|保险责任|"
    r"投保人|被保险人|受益人|证件号码|身份证|银行账号|给付比例|年利率"
)
_NEGATION_RE = re.compile(r"不承担|免除|除外|不含|不适用|不得|不予|无权|不给付|非因")
_DIGIT_TOKEN_RE = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")
_REPLACEMENT_RE = re.compile(r"[\ufffd]")
_PUA_RE = re.compile(r"[\ue000-\uf8ff]")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")

_FIND_TABLES_SUPPORTS_USE_LAYOUT: bool | None = None


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _sha256_canonical(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _safe_find_tables(page: Any) -> list[Any]:
    """Call PyMuPDF `page.find_tables` while enforcing `use_layout=False` (AGENTS.md #7)."""
    global _FIND_TABLES_SUPPORTS_USE_LAYOUT
    fn = getattr(page, "find_tables", None)
    if fn is None:
        return []
    if _FIND_TABLES_SUPPORTS_USE_LAYOUT is None:
        try:
            sig = inspect.signature(fn)
            _FIND_TABLES_SUPPORTS_USE_LAYOUT = "use_layout" in sig.parameters
        except (TypeError, ValueError):
            _FIND_TABLES_SUPPORTS_USE_LAYOUT = False
    try:
        finder = fn(use_layout=False) if _FIND_TABLES_SUPPORTS_USE_LAYOUT else fn()
        return list(getattr(finder, "tables", None) or [])
    except Exception:
        return []


def _bbox_area(b: tuple[float, float, float, float]) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def _bbox_intersection_area(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> float:
    ix0 = max(a[0], b[0])
    iy0 = max(a[1], b[1])
    ix1 = min(a[2], b[2])
    iy1 = min(a[3], b[3])
    return max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)


def _bbox_iou(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> float:
    inter = _bbox_intersection_area(a, b)
    if inter <= 0.0:
        return 0.0
    union = _bbox_area(a) + _bbox_area(b) - inter
    return inter / union if union > 0.0 else 0.0


def _bbox_to_polygon(b: tuple[float, float, float, float]) -> list[list[float]]:
    x0, y0, x1, y1 = (round(v, 2) for v in b)
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _round_bbox(b: tuple[float, float, float, float]) -> list[float]:
    return [round(float(v), 2) for v in b]


def _merge_rects(
    rects: list[tuple[float, float, float, float]],
    *,
    gap: float = 8.0,
) -> list[tuple[float, float, float, float]]:
    if len(rects) <= 1:
        return list(rects)
    working = list(rects)
    changed = True
    while changed:
        changed = False
        used = [False] * len(working)
        out: list[tuple[float, float, float, float]] = []
        for i, cur in enumerate(working):
            if used[i]:
                continue
            used[i] = True
            for j in range(i + 1, len(working)):
                if used[j]:
                    continue
                other = working[j]
                if not (
                    cur[2] + gap < other[0]
                    or other[2] + gap < cur[0]
                    or cur[3] + gap < other[1]
                    or other[3] + gap < cur[1]
                ):
                    used[j] = True
                    changed = True
                    cur = (
                        min(cur[0], other[0]),
                        min(cur[1], other[1]),
                        max(cur[2], other[2]),
                        max(cur[3], other[3]),
                    )
            out.append(cur)
        working = out
    working.sort(key=lambda r: (r[1], r[0]))
    return working


def _strip_font_subset_prefix(name: str) -> str:
    s = str(name or "").strip()
    if len(s) > 7 and s[6] == "+" and s[:6].isupper() and s[:6].isalpha():
        return s[7:]
    return s


@dataclass(frozen=True)
class XObjectAnalysis:
    xref: int
    width_px: int
    height_px: int
    bbox_pdf: tuple[float, float, float, float]
    effective_dpi_x: float
    effective_dpi_y: float
    colorspace: str
    bpc: int
    has_smask: bool
    has_image_mask: bool
    has_non_trivial_transform: bool
    is_clipped_by_page: bool
    overlapped_by_content: bool
    page_coverage_ratio: float
    safe_direct_extract: bool
    unsafe_reasons: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "xref": self.xref,
            "widthPx": self.width_px,
            "heightPx": self.height_px,
            "bboxPdf": _round_bbox(self.bbox_pdf),
            "effectiveDpiX": round(self.effective_dpi_x, 1),
            "effectiveDpiY": round(self.effective_dpi_y, 1),
            "colorspace": self.colorspace,
            "bpc": self.bpc,
            "hasSmask": self.has_smask,
            "hasImageMask": self.has_image_mask,
            "hasNonTrivialTransform": self.has_non_trivial_transform,
            "isClippedByPage": self.is_clipped_by_page,
            "overlappedByContent": self.overlapped_by_content,
            "pageCoverageRatio": round(self.page_coverage_ratio, 4),
            "safeDirectExtract": self.safe_direct_extract,
            "unsafeReasons": list(self.unsafe_reasons),
        }


@dataclass(frozen=True)
class RegionProfile:
    region_id: str
    page_no: int
    bbox_pdf: tuple[float, float, float, float]
    region_type: str
    text_health_score: float
    image_quality_score: float
    structural_complexity: str  # LOW | MEDIUM | HIGH
    business_risk_level: str  # CRITICAL | HIGH | MEDIUM | LOW
    recommended_route: str  # L1_NATIVE | L1_VISUAL | L2_OCR | L3_VL_CANDIDATE | MANUAL_REVIEW
    fallback_route: str
    route_reasons: tuple[str, ...]
    route_confidence: float
    applicability_conditions: tuple[str, ...]
    runtime_verification_requirements: tuple[str, ...]
    profile_version: str = PROFILE_SCHEMA_VERSION
    generation_basis: str = "DETERMINISTIC_PARSER"
    metrics: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "regionId": self.region_id,
            "pageNo": self.page_no,
            "bboxPdf": _round_bbox(self.bbox_pdf),
            "polygonPdf": _bbox_to_polygon(self.bbox_pdf),
            "regionType": self.region_type,
            "textHealthScore": round(self.text_health_score, 4),
            "imageQualityScore": round(self.image_quality_score, 4),
            "structuralComplexity": self.structural_complexity,
            "businessRiskLevel": self.business_risk_level,
            "recommendedRoute": self.recommended_route,
            "fallbackRoute": self.fallback_route,
            "routeReasons": list(self.route_reasons),
            "routeConfidence": round(self.route_confidence, 4),
            "applicabilityConditions": list(self.applicability_conditions),
            "runtimeVerificationRequirements": list(self.runtime_verification_requirements),
            "profileVersion": self.profile_version,
            "generationBasis": self.generation_basis,
            "metrics": dict(self.metrics),
        }


@dataclass(frozen=True)
class PageProfile:
    page_no: int
    width_pt: float
    height_pt: float
    rotation: int
    media_box: tuple[float, float, float, float]
    crop_box: tuple[float, float, float, float]
    has_crop_box_offset: bool
    page_content_fingerprint: str
    structural_fingerprint: str
    page_category: str  # native_healthy | hybrid_mixed | scanned_image | outlined_vector | anomalous_text | blank
    public_section_tags: tuple[str, ...]
    text_layer_health: dict[str, Any]
    font_summary: dict[str, Any]
    xobject_summary: dict[str, Any]
    vector_summary: dict[str, Any]
    table_summary: dict[str, Any]
    visual_signals: dict[str, Any]
    regions: list[RegionProfile]
    recommended_page_route: str
    route_distribution: dict[str, int]
    profiling_timings_ms: dict[str, float]

    def to_dict(self) -> dict[str, Any]:
        return {
            "pageNo": self.page_no,
            "widthPt": round(self.width_pt, 2),
            "heightPt": round(self.height_pt, 2),
            "rotation": self.rotation,
            "mediaBox": _round_bbox(self.media_box),
            "cropBox": _round_bbox(self.crop_box),
            "hasCropBoxOffset": self.has_crop_box_offset,
            "pageContentFingerprint": self.page_content_fingerprint,
            "structuralFingerprint": self.structural_fingerprint,
            "pageCategory": self.page_category,
            "publicSectionTags": list(self.public_section_tags),
            "textLayerHealth": dict(self.text_layer_health),
            "fontSummary": dict(self.font_summary),
            "xobjectSummary": dict(self.xobject_summary),
            "vectorSummary": dict(self.vector_summary),
            "tableSummary": dict(self.table_summary),
            "visualSignals": dict(self.visual_signals),
            "recommendedPageRoute": self.recommended_page_route,
            "routeDistribution": dict(self.route_distribution),
            "regionCount": len(self.regions),
            "regions": [r.to_dict() for r in self.regions],
            "profilingTimingsMs": {k: round(v, 2) for k, v in self.profiling_timings_ms.items()},
        }


@dataclass(frozen=True)
class DocumentProfile:
    profile_version: str
    generated_at: str
    baseline_role: str  # authoritative_reference | template_profile_reference
    template_id: str
    template_version: str
    product_type: str  # policy_contract | product_manual | generic_pdf
    document_sha256: str
    file_size_bytes: int
    pdf_version: str
    page_count: int
    page_order_hash: str
    integrity_status: str  # VALID | ENCRYPTED | CORRUPTED | REPAIRED_XREF
    is_encrypted: bool
    permissions: int
    page_size_distribution: dict[str, int]
    rotation_distribution: dict[str, int]
    media_crop_anomalies: list[int]
    document_text_health_score: float
    page_category_distribution: dict[str, int]
    route_distribution: dict[str, int]
    font_inventory_summary: dict[str, Any]
    xobject_inventory_summary: dict[str, Any]
    vector_inventory_summary: dict[str, Any]
    table_inventory_summary: dict[str, Any]
    high_risk_pages: list[int]
    redaction_mask_pages: list[int]
    resource_difficulty_profile: dict[str, Any]
    template_reuse_potential: dict[str, Any]
    pages: list[PageProfile]
    review_status: str = "DRAFT"  # DRAFT | REVIEWED | APPROVED | SUPERSEDED
    privacy_notice: str = "SANITIZED_STRUCTURAL_PROFILE_ONLY_NO_RAW_PII_OR_DYNAMIC_FIELD_VALUES"

    def to_dict(self) -> dict[str, Any]:
        return {
            "profileVersion": self.profile_version,
            "generatedAt": self.generated_at,
            "baselineRole": self.baseline_role,
            "templateId": self.template_id,
            "templateVersion": self.template_version,
            "productType": self.product_type,
            "documentSha256": self.document_sha256,
            "fileSizeBytes": self.file_size_bytes,
            "pdfVersion": self.pdf_version,
            "pageCount": self.page_count,
            "pageOrderHash": self.page_order_hash,
            "integrityStatus": self.integrity_status,
            "isEncrypted": self.is_encrypted,
            "permissions": self.permissions,
            "pageSizeDistribution": dict(self.page_size_distribution),
            "rotationDistribution": dict(self.rotation_distribution),
            "mediaCropAnomalies": list(self.media_crop_anomalies),
            "documentTextHealthScore": round(self.document_text_health_score, 4),
            "pageCategoryDistribution": dict(self.page_category_distribution),
            "routeDistribution": dict(self.route_distribution),
            "fontInventorySummary": dict(self.font_inventory_summary),
            "xobjectInventorySummary": dict(self.xobject_inventory_summary),
            "vectorInventorySummary": dict(self.vector_inventory_summary),
            "tableInventorySummary": dict(self.table_inventory_summary),
            "highRiskPages": list(self.high_risk_pages),
            "redactionMaskPages": list(self.redaction_mask_pages),
            "resourceDifficultyProfile": dict(self.resource_difficulty_profile),
            "templateReusePotential": dict(self.template_reuse_potential),
            "reviewStatus": self.review_status,
            "privacyNotice": self.privacy_notice,
            "pages": [p.to_dict() for p in self.pages],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DocumentProfile":
        pages: list[PageProfile] = []
        for p in data.get("pages") or []:
            regs: list[RegionProfile] = []
            for r in p.get("regions") or []:
                bb = r.get("bboxPdf") or [0.0, 0.0, 0.0, 0.0]
                regs.append(
                    RegionProfile(
                        region_id=str(r.get("regionId") or ""),
                        page_no=int(r.get("pageNo") or p.get("pageNo") or 1),
                        bbox_pdf=(float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3])),
                        region_type=str(r.get("regionType") or "unknown_or_unreliable"),
                        text_health_score=float(r.get("textHealthScore") or 0.0),
                        image_quality_score=float(r.get("imageQualityScore") or 0.0),
                        structural_complexity=str(r.get("structuralComplexity") or "MEDIUM"),
                        business_risk_level=str(r.get("businessRiskLevel") or "MEDIUM"),
                        recommended_route=str(r.get("recommendedRoute") or "L1_NATIVE"),
                        fallback_route=str(r.get("fallbackRoute") or "MANUAL_REVIEW"),
                        route_reasons=tuple(str(x) for x in (r.get("routeReasons") or [])),
                        route_confidence=float(r.get("routeConfidence") or 0.0),
                        applicability_conditions=tuple(str(x) for x in (r.get("applicabilityConditions") or [])),
                        runtime_verification_requirements=tuple(
                            str(x) for x in (r.get("runtimeVerificationRequirements") or [])
                        ),
                        profile_version=str(r.get("profileVersion") or PROFILE_SCHEMA_VERSION),
                        generation_basis=str(r.get("generationBasis") or "DETERMINISTIC_PARSER"),
                        metrics=dict(r.get("metrics") or {}),
                    )
                )
            mb = p.get("mediaBox") or [0.0, 0.0, float(p.get("widthPt") or 0.0), float(p.get("heightPt") or 0.0)]
            cb = p.get("cropBox") or mb
            pages.append(
                PageProfile(
                    page_no=int(p.get("pageNo") or 1),
                    width_pt=float(p.get("widthPt") or 0.0),
                    height_pt=float(p.get("heightPt") or 0.0),
                    rotation=int(p.get("rotation") or 0),
                    media_box=(float(mb[0]), float(mb[1]), float(mb[2]), float(mb[3])),
                    crop_box=(float(cb[0]), float(cb[1]), float(cb[2]), float(cb[3])),
                    has_crop_box_offset=bool(p.get("hasCropBoxOffset", False)),
                    page_content_fingerprint=str(p.get("pageContentFingerprint") or ""),
                    structural_fingerprint=str(p.get("structuralFingerprint") or ""),
                    page_category=str(p.get("pageCategory") or "hybrid_mixed"),
                    public_section_tags=tuple(str(x) for x in (p.get("publicSectionTags") or [])),
                    text_layer_health=dict(p.get("textLayerHealth") or {}),
                    font_summary=dict(p.get("fontSummary") or {}),
                    xobject_summary=dict(p.get("xobjectSummary") or {}),
                    vector_summary=dict(p.get("vectorSummary") or {}),
                    table_summary=dict(p.get("tableSummary") or {}),
                    visual_signals=dict(p.get("visualSignals") or {}),
                    regions=regs,
                    recommended_page_route=str(p.get("recommendedPageRoute") or "L1_NATIVE"),
                    route_distribution=dict(p.get("routeDistribution") or {}),
                    profiling_timings_ms=dict(p.get("profilingTimingsMs") or {}),
                )
            )
        return cls(
            profile_version=str(data.get("profileVersion") or PROFILE_SCHEMA_VERSION),
            generated_at=str(data.get("generatedAt") or ""),
            baseline_role=str(data.get("baselineRole") or "template_profile_reference"),
            template_id=str(data.get("templateId") or ""),
            template_version=str(data.get("templateVersion") or "1.0.0"),
            product_type=str(data.get("productType") or "generic_pdf"),
            document_sha256=str(data.get("documentSha256") or ""),
            file_size_bytes=int(data.get("fileSizeBytes") or 0),
            pdf_version=str(data.get("pdfVersion") or "PDF"),
            page_count=int(data.get("pageCount") or len(pages)),
            page_order_hash=str(data.get("pageOrderHash") or ""),
            integrity_status=str(data.get("integrityStatus") or "VALID"),
            is_encrypted=bool(data.get("isEncrypted", False)),
            permissions=int(data.get("permissions") or 0),
            page_size_distribution=dict(data.get("pageSizeDistribution") or {}),
            rotation_distribution=dict(data.get("rotationDistribution") or {}),
            media_crop_anomalies=[int(x) for x in (data.get("mediaCropAnomalies") or [])],
            document_text_health_score=float(data.get("documentTextHealthScore") or 0.0),
            page_category_distribution=dict(data.get("pageCategoryDistribution") or {}),
            route_distribution=dict(data.get("routeDistribution") or {}),
            font_inventory_summary=dict(data.get("fontInventorySummary") or {}),
            xobject_inventory_summary=dict(data.get("xobjectInventorySummary") or {}),
            vector_inventory_summary=dict(data.get("vectorInventorySummary") or {}),
            table_inventory_summary=dict(data.get("tableInventorySummary") or {}),
            high_risk_pages=[int(x) for x in (data.get("highRiskPages") or [])],
            redaction_mask_pages=[int(x) for x in (data.get("redactionMaskPages") or [])],
            resource_difficulty_profile=dict(data.get("resourceDifficultyProfile") or {}),
            template_reuse_potential=dict(data.get("templateReusePotential") or {}),
            pages=pages,
            review_status=str(data.get("reviewStatus") or "DRAFT"),
            privacy_notice=str(
                data.get("privacyNotice")
                or "SANITIZED_STRUCTURAL_PROFILE_ONLY_NO_RAW_PII_OR_DYNAMIC_FIELD_VALUES"
            ),
        )


def _detect_color_blobs_pdf(
    rgb: np.ndarray,
    *,
    page_w_pt: float,
    page_h_pt: float,
    mask: np.ndarray,
    min_area_px: int = 120,
    max_area_ratio: float = 0.35,
    dilate_kernel: int = 7,
) -> list[tuple[float, float, float, float]]:
    img_h, img_w = rgb.shape[:2]
    if img_h <= 0 or img_w <= 0:
        return []
    total_px = float(img_h * img_w)
    u8 = (mask.astype(np.uint8)) * 255
    if int(u8.sum()) == 0:
        return []
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (dilate_kernel, dilate_kernel))
    closed = cv2.morphologyEx(u8, cv2.MORPH_CLOSE, kernel)
    num_labels, _labels, stats, _centroids = cv2.connectedComponentsWithStats(closed, connectivity=8)
    sx = page_w_pt / float(img_w)
    sy = page_h_pt / float(img_h)
    boxes: list[tuple[float, float, float, float]] = []
    for idx in range(1, num_labels):
        x, y, w, h, area = (
            int(stats[idx, cv2.CC_STAT_LEFT]),
            int(stats[idx, cv2.CC_STAT_TOP]),
            int(stats[idx, cv2.CC_STAT_WIDTH]),
            int(stats[idx, cv2.CC_STAT_HEIGHT]),
            int(stats[idx, cv2.CC_STAT_AREA]),
        )
        if area < min_area_px:
            continue
        if (float(w * h) / total_px) > max_area_ratio:
            continue
        boxes.append((x * sx, y * sy, (x + w) * sx, (y + h) * sy))
    return _merge_rects(boxes, gap=6.0)


def _compute_image_quality(gray: np.ndarray) -> dict[str, Any]:
    if gray.size == 0:
        return {"score": 0.0, "laplacianVar": 0.0, "contrast": 0.0, "nonWhiteRatio": 0.0, "entropy": 0.0}
    lap_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    non_white_mask = gray < 235
    non_white = float(np.mean(non_white_mask))
    if int(non_white_mask.sum()) >= 32:
        # Measure real ink-to-paper contrast rather than 5th percentile (which is white on sparse pages!)
        fg_p10 = float(np.percentile(gray[non_white_mask], 10))
        bg_p90 = float(np.percentile(gray, 95))
        contrast = max(0.0, bg_p90 - fg_p10)
        # Measure sharpness on ink-neighborhood if page is sparse
        lap_img = np.abs(cv2.Laplacian(gray, cv2.CV_64F))
        fg_sharp = float(np.mean(lap_img[non_white_mask])) * 12.0
        eff_lap = max(lap_var, fg_sharp)
    else:
        p5, p95 = np.percentile(gray, [5, 95])
        contrast = float(p95 - p5)
        eff_lap = lap_var
    hist = cv2.calcHist([gray], [0], None, [64], [0, 256]).ravel()
    prob = hist / max(1.0, float(hist.sum()))
    prob = prob[prob > 0]
    entropy = float(-np.sum(prob * np.log2(prob)))
    sharp_s = min(1.0, math.log1p(max(0.0, eff_lap)) / math.log1p(400.0))
    contrast_s = min(1.0, contrast / 160.0)
    score = 0.55 * sharp_s + 0.45 * contrast_s
    return {
        "score": round(score, 4),
        "laplacianVar": round(lap_var, 2),
        "contrast": round(contrast, 2),
        "nonWhiteRatio": round(non_white, 4),
        "entropy": round(entropy, 3),
    }


def _analyze_page_fonts(doc: Any, page: Any) -> dict[str, Any]:
    raw_fonts = page.get_fonts(full=True) or []
    families: list[str] = []
    missing_tounicode = 0
    non_embedded = 0
    type3_count = 0
    identity_h_count = 0
    seen_xrefs: set[int] = set()
    for f in raw_fonts:
        # tuple: (xref, ext, ftype, basefont, name, encoding, referencer)
        xref = int(f[0]) if len(f) > 0 and f[0] else 0
        ext = str(f[1] or "").strip()
        ftype = str(f[2] or "").strip()
        basefont = _strip_font_subset_prefix(str(f[3] or ""))
        encoding = str(f[5] or "").strip()
        if basefont:
            families.append(basefont)
        if xref in seen_xrefs and xref > 0:
            continue
        if xref > 0:
            seen_xrefs.add(xref)
        if not ext or ext == "n/a":
            non_embedded += 1
        if "type3" in ftype.lower():
            type3_count += 1
        if "identity" in encoding.lower():
            identity_h_count += 1
        if xref > 0:
            try:
                obj_str = doc.xref_object(xref, compressed=False)
                has_tounicode = "/ToUnicode" in obj_str
                is_standard_win = any(
                    tok in obj_str for tok in ("/WinAnsiEncoding", "/MacRomanEncoding", "/StandardEncoding")
                )
                if not has_tounicode and not is_standard_win:
                    missing_tounicode += 1
            except Exception:
                pass
    unique_families = sorted(dict.fromkeys(families))
    return {
        "fontCount": len(raw_fonts),
        "uniqueFamilyCount": len(unique_families),
        "families": unique_families[:24],
        "missingToUnicodeCount": missing_tounicode,
        "nonEmbeddedCount": non_embedded,
        "type3Count": type3_count,
        "identityHCount": identity_h_count,
    }


def _analyze_page_xobjects(
    doc: Any,
    page: Any,
    *,
    text_bboxes: list[tuple[float, float, float, float]],
    drawing_bboxes: list[tuple[float, float, float, float]],
) -> tuple[list[XObjectAnalysis], dict[str, Any]]:
    page_rect = page.rect
    page_box = (float(page_rect.x0), float(page_rect.y0), float(page_rect.x1), float(page_rect.y1))
    page_area = max(1.0, _bbox_area(page_box))
    page_rotation = int(page.rotation or 0)

    smask_by_xref: dict[int, bool] = {}
    img_mask_by_xref: dict[int, bool] = {}
    for im in page.get_images(full=True) or []:
        # (xref, smask, width, height, bpc, colorspace, alt_cs, name, filter, referencer)
        ixref = int(im[0])
        smask_xref = int(im[1]) if len(im) > 1 and im[1] else 0
        smask_by_xref[ixref] = smask_xref > 0
        try:
            obj_str = doc.xref_object(ixref, compressed=False)
            if "/SMask" in obj_str or "/Mask" in obj_str:
                smask_by_xref[ixref] = True
            if "/ImageMask true" in obj_str:
                img_mask_by_xref[ixref] = True
        except Exception:
            pass

    infos = page.get_image_info(xrefs=True) or []
    analyses: list[XObjectAnalysis] = []
    placed_boxes: list[tuple[float, float, float, float]] = []

    for info in infos:
        bb_raw = info.get("bbox")
        if not bb_raw or len(bb_raw) != 4:
            continue
        bb = (float(bb_raw[0]), float(bb_raw[1]), float(bb_raw[2]), float(bb_raw[3]))
        bw = max(0.0, bb[2] - bb[0])
        bh = max(0.0, bb[3] - bb[1])
        if bw < 1.0 or bh < 1.0:
            continue
        placed_boxes.append(bb)

    for idx, info in enumerate(infos):
        bb_raw = info.get("bbox")
        if not bb_raw or len(bb_raw) != 4:
            continue
        bb = (float(bb_raw[0]), float(bb_raw[1]), float(bb_raw[2]), float(bb_raw[3]))
        bw = max(0.0, bb[2] - bb[0])
        bh = max(0.0, bb[3] - bb[1])
        if bw < 1.0 or bh < 1.0:
            continue

        xref = int(info.get("xref") or 0)
        w_px = int(info.get("width") or 0)
        h_px = int(info.get("height") or 0)
        eff_dpi_x = (float(w_px) / (bw / 72.0)) if bw > 0 else 0.0
        eff_dpi_y = (float(h_px) / (bh / 72.0)) if bh > 0 else 0.0
        cs = str(info.get("cs-name") or info.get("colorspace") or "unknown")
        bpc = int(info.get("bpc") or 0)
        has_smask = bool(smask_by_xref.get(xref, False) or info.get("smask"))
        has_img_mask = bool(img_mask_by_xref.get(xref, False))

        # Check transform matrix (a, b, c, d, e, f) for rotation/skew/flip
        transform = info.get("transform")
        non_trivial_transform = page_rotation != 0
        if isinstance(transform, (list, tuple)) and len(transform) >= 4:
            a, b_val, c_val, d_val = (float(transform[k]) for k in range(4))
            if abs(b_val) > 1e-3 or abs(c_val) > 1e-3 or a < 0 or d_val < 0:
                non_trivial_transform = True

        clipped = (
            bb[0] < page_box[0] - 1.0
            or bb[1] < page_box[1] - 1.0
            or bb[2] > page_box[2] + 1.0
            or bb[3] > page_box[3] + 1.0
        )

        # Check whether text, vector drawings, or other images overlap this XObject
        overlapped = False
        area_bb = max(1.0, _bbox_area(bb))
        for tb in text_bboxes:
            if _bbox_intersection_area(bb, tb) > 4.0:
                overlapped = True
                break
        if not overlapped:
            for db in drawing_bboxes:
                inter = _bbox_intersection_area(bb, db)
                if inter > 12.0 and (inter / area_bb) < 0.98:
                    overlapped = True
                    break
        if not overlapped:
            for j, ob in enumerate(placed_boxes):
                if j != idx and _bbox_intersection_area(bb, ob) > 16.0:
                    overlapped = True
                    break

        unsafe_reasons: list[str] = []
        if has_smask:
            unsafe_reasons.append("has_smask_alpha")
        if has_img_mask:
            unsafe_reasons.append("has_image_mask")
        if non_trivial_transform:
            unsafe_reasons.append("non_trivial_ctm_or_rotation")
        if clipped:
            unsafe_reasons.append("clipped_by_page_bounds")
        if overlapped:
            unsafe_reasons.append("overlapped_by_visible_content")
        if xref <= 0:
            unsafe_reasons.append("inline_or_missing_xref")

        cov = min(1.0, _bbox_intersection_area(bb, page_box) / page_area)
        analyses.append(
            XObjectAnalysis(
                xref=xref,
                width_px=w_px,
                height_px=h_px,
                bbox_pdf=bb,
                effective_dpi_x=eff_dpi_x,
                effective_dpi_y=eff_dpi_y,
                colorspace=cs,
                bpc=bpc,
                has_smask=has_smask,
                has_image_mask=has_img_mask,
                has_non_trivial_transform=non_trivial_transform,
                is_clipped_by_page=clipped,
                overlapped_by_content=overlapped,
                page_coverage_ratio=cov,
                safe_direct_extract=(len(unsafe_reasons) == 0),
                unsafe_reasons=tuple(unsafe_reasons),
            )
        )

    eff_dpis = [min(a.effective_dpi_x, a.effective_dpi_y) for a in analyses if a.effective_dpi_x > 0 and a.effective_dpi_y > 0]
    summary = {
        "imageCount": len(analyses),
        "fullPageImageCount": sum(1 for a in analyses if a.page_coverage_ratio >= 0.70),
        "largeImageCount": sum(1 for a in analyses if a.page_coverage_ratio >= 0.25),
        "smaskImageCount": sum(1 for a in analyses if a.has_smask),
        "transformedImageCount": sum(1 for a in analyses if a.has_non_trivial_transform),
        "safeDirectExtractCount": sum(1 for a in analyses if a.safe_direct_extract),
        "renderRequiredCount": sum(1 for a in analyses if not a.safe_direct_extract),
        "totalCoverageRatio": round(min(1.0, sum(a.page_coverage_ratio for a in analyses)), 4),
        "minEffectiveDpi": round(min(eff_dpis), 1) if eff_dpis else None,
        "maxEffectiveDpi": round(max(eff_dpis), 1) if eff_dpis else None,
        "items": [a.to_dict() for a in analyses[:20]],
    }
    return analyses, summary


def _analyze_dense_vector_clusters(
    drawings: list[dict[str, Any]],
    *,
    page_w: float,
    page_h: float,
    table_bboxes: list[tuple[float, float, float, float]],
    text_bboxes: list[tuple[float, float, float, float]],
) -> tuple[list[tuple[float, float, float, float]], dict[str, Any]]:
    """Detect dense non-table vector clusters (potential outlined/curved text or vector stamps)."""
    line_count = 0
    rect_count = 0
    curve_count = 0
    vector_over_text = 0
    vector_over_text_boxes: list[tuple[float, float, float, float]] = []
    red_vector_boxes: list[tuple[float, float, float, float]] = []
    non_table_curve_rects: list[tuple[float, float, float, float]] = []
    drawing_bboxes: list[tuple[float, float, float, float]] = []

    for dr in drawings:
        r = dr.get("rect")
        if r is None:
            continue
        bb = (float(r.x0), float(r.y0), float(r.x1), float(r.y1))
        bw, bh = bb[2] - bb[0], bb[3] - bb[1]
        if bw <= 0.1 and bh <= 0.1:
            continue
        drawing_bboxes.append(bb)

        items = dr.get("items") or []
        has_curve = False
        for it in items:
            op = it[0] if it else ""
            if op == "l":
                line_count += 1
            elif op == "re":
                rect_count += 1
            elif op in {"c", "qu"}:
                curve_count += 1
                has_curve = True

        fill = dr.get("fill")
        stroke = dr.get("color")
        for col in (fill, stroke):
            if isinstance(col, (list, tuple)) and len(col) == 3:
                rc, gc, bc = float(col[0]), float(col[1]), float(col[2])
                if rc >= 0.55 and (rc - gc) >= 0.25 and (rc - bc) >= 0.25 and bw >= 18.0 and bh >= 18.0:
                    if (bw * bh) < (page_w * page_h * 0.25):
                        red_vector_boxes.append(bb)

        # Generic color-agnostic opaque vector-over-text occlusion detection (covers hidden/occluded text layer)
        fill_opacity = float(dr.get("fill_opacity") if dr.get("fill_opacity") is not None else 1.0)
        is_non_white_fill = True
        if isinstance(fill, (list, tuple)) and len(fill) == 3:
            is_non_white_fill = not (float(fill[0]) >= 0.96 and float(fill[1]) >= 0.96 and float(fill[2]) >= 0.96)
        if fill is not None and fill_opacity >= 0.45 and is_non_white_fill and bw >= 8.0 and bh >= 6.0 and (bw * bh) < (page_w * page_h * 0.20):
            for tb in text_bboxes[:160]:
                if _bbox_intersection_area(bb, tb) > 0.35 * max(1.0, _bbox_area(tb)):
                    vector_over_text += 1
                    vector_over_text_boxes.append(bb)
                    break

        in_table = any(_bbox_intersection_area(bb, tbb) > 0.5 * max(1.0, _bbox_area(bb)) for tbb in table_bboxes)
        if not in_table and has_curve and bw <= page_w * 0.35 and bh <= page_h * 0.15:
            non_table_curve_rects.append(bb)

    # Spatial bucketing to find dense curve clusters (outlined text / vector logos)
    cell_w, cell_h = 36.0, 24.0
    buckets: dict[tuple[int, int], list[tuple[float, float, float, float]]] = {}
    for bb in non_table_curve_rects:
        cx = int(((bb[0] + bb[2]) * 0.5) // cell_w)
        cy = int(((bb[1] + bb[3]) * 0.5) // cell_h)
        buckets.setdefault((cx, cy), []).append(bb)

    dense_rects: list[tuple[float, float, float, float]] = []
    for _cell, items in buckets.items():
        if len(items) >= 8:
            dense_rects.append(
                (
                    min(b[0] for b in items),
                    min(b[1] for b in items),
                    max(b[2] for b in items),
                    max(b[3] for b in items),
                )
            )
    merged_dense = _merge_rects(dense_rects, gap=14.0)
    merged_occl = _merge_rects(vector_over_text_boxes, gap=6.0)
    summary = {
        "drawingCount": len(drawings),
        "lineCount": line_count,
        "rectCount": rect_count,
        "curveCount": curve_count,
        "denseNonTableVectorClusters": len(merged_dense),
        "vectorOverTextCount": vector_over_text,
        "vectorOverTextBboxes": [_round_bbox(b) for b in merged_occl[:16]],
        "redVectorSealCandidateCount": len(_merge_rects(red_vector_boxes, gap=8.0)),
        "redVectorBboxes": [_round_bbox(b) for b in _merge_rects(red_vector_boxes, gap=8.0)[:10]],
        "_drawingBboxes": drawing_bboxes,
        "_occludedTextBboxes": merged_occl,
    }
    return merged_dense, summary


def profile_pdf_document(
    pdf_path: str | Path,
    *,
    baseline_role: str = "template_profile_reference",
    template_id: str = "",
    template_version: str = "1.0.0",
    render_dpi: int = DEFAULT_RENDER_DPI,
    max_pages: int | None = None,
) -> DocumentProfile:
    """Deterministically profile a PDF document across document, page, and region levels.

    Privacy guarantee: NEVER retains or emits raw customer text or dynamic field values.
    """
    import pymupdf

    path = Path(pdf_path)
    if not path.is_file():
        raise FileNotFoundError(f"PDF 文件不存在：{path.name}")

    role = baseline_role if baseline_role in {"authoritative_reference", "template_profile_reference"} else "template_profile_reference"
    doc_sha256 = _sha256_file(path)
    file_size = path.stat().st_size

    doc = pymupdf.open(str(path))
    try:
        is_encrypted = bool(doc.is_encrypted)
        permissions = int(getattr(doc, "permissions", 0) or 0)
        is_repaired = bool(getattr(doc, "is_repaired", False))
        metadata = doc.metadata or {}
        pdf_version = str(metadata.get("format") or "PDF").strip()

        if is_encrypted and not doc.authenticate(""):
            integrity_status = "ENCRYPTED"
        elif is_repaired:
            integrity_status = "REPAIRED_XREF"
        else:
            integrity_status = "VALID"

        total_pages = int(doc.page_count)
        inspect_limit = min(total_pages, int(max_pages)) if max_pages else total_pages

        # Pass 0: Count cross-page XObject xref reuse to distinguish decorative stationery backgrounds
        # from page-unique scanned body images.
        xref_page_usage: Counter[int] = Counter()
        for pre_idx in range(inspect_limit):
            pre_page = doc.load_page(pre_idx)
            seen_on_page = {int(im[0]) for im in (pre_page.get_images(full=False) or []) if im and int(im[0]) > 0}
            for rx in seen_on_page:
                xref_page_usage[rx] += 1

        # Pass 1: Extract structural signals per page
        page_profiles: list[PageProfile] = []
        raw_page_table_meta: list[list[dict[str, Any]]] = []
        all_section_tags: set[str] = set()
        all_font_families: set[str] = set()
        total_missing_tounicode = 0
        total_non_embedded = 0
        total_type3 = 0

        size_counter: Counter[str] = Counter()
        rot_counter: Counter[str] = Counter()
        cat_counter: Counter[str] = Counter()
        route_counter: Counter[str] = Counter()
        media_crop_anomalies: list[int] = []
        high_risk_pages: list[int] = []
        redaction_mask_pages: list[int] = []
        page_order_tokens: list[str] = []

        total_xobjects = 0
        total_safe_xobjects = 0
        total_smask_xobjects = 0
        total_drawings = 0
        total_tables = 0
        total_merged_tables = 0
        total_extract_ms = 0.0
        total_table_ms = 0.0
        total_render_ms = 0.0
        total_visual_ms = 0.0

        for idx in range(inspect_limit):
            page_no = idx + 1
            t_page0 = time.monotonic()
            page = doc.load_page(idx)

            p_rect = page.rect
            pw, ph = float(p_rect.width), float(p_rect.height)
            mb = page.mediabox
            cb = page.cropbox
            media_box = (float(mb.x0), float(mb.y0), float(mb.x1), float(mb.y1))
            crop_box = (float(cb.x0), float(cb.y0), float(cb.x1), float(cb.y1))
            rotation = int(page.rotation or 0)
            has_crop_offset = any(abs(crop_box[k] - media_box[k]) > 1.0 for k in range(4))
            if has_crop_offset:
                media_crop_anomalies.append(page_no)

            size_key = f"{round(pw)}x{round(ph)}"
            size_counter[size_key] += 1
            rot_counter[str(rotation)] += 1

            # --- 1. Native Text & Font Extraction ---
            t_ext0 = time.monotonic()
            font_summary = _analyze_page_fonts(doc, page)
            all_font_families.update(font_summary["families"])
            total_missing_tounicode += font_summary["missingToUnicodeCount"]
            total_non_embedded += font_summary["nonEmbeddedCount"]
            total_type3 += font_summary["type3Count"]

            # Strip TEXT_PRESERVE_IMAGES so PyMuPDF never decompresses 26MP embedded bitmaps during text profiling!
            text_flags = (
                getattr(pymupdf, "TEXT_PRESERVE_WHITESPACE", 2)
                | getattr(pymupdf, "TEXT_PRESERVE_LIGATURES", 1)
                | getattr(pymupdf, "TEXT_DEHYPHENATE", 16)
            )
            text_dict = page.get_text("dict", flags=text_flags) or {}
            blocks = text_dict.get("blocks") or []

            char_count = 0
            line_count = 0
            span_count = 0
            cjk_count = 0
            digit_count = 0
            ascii_alpha = 0
            punct_count = 0
            replacement_count = 0
            pua_count = 0
            ctrl_count = 0
            small_font_chars = 0
            tiny_font_chars = 0
            invisible_spans = 0
            duplicate_overlap_lines = 0
            font_sizes: list[float] = []
            text_bboxes: list[tuple[float, float, float, float]] = []
            key_field_bboxes: list[tuple[float, float, float, float]] = []
            anomalous_text_bboxes: list[tuple[float, float, float, float]] = []
            negation_clause_count = 0
            key_field_hit_count = 0
            numeric_token_count = 0
            matched_section_tags: list[str] = []
            line_boxes_seen: list[tuple[float, float, float, float]] = []

            page_text_for_allowlist_parts: list[str] = []
            text_block_records: list[dict[str, Any]] = []

            for blk in blocks:
                if int(blk.get("type", 0)) != 0:
                    continue
                b_raw = blk.get("bbox")
                if not b_raw or len(b_raw) != 4:
                    continue
                bbb = (float(b_raw[0]), float(b_raw[1]), float(b_raw[2]), float(b_raw[3]))
                if bbb[2] <= bbb[0] or bbb[3] <= bbb[1]:
                    continue
                text_bboxes.append(bbb)
                blk_chars = 0
                blk_digits = 0
                blk_garbled = 0
                blk_small = 0
                blk_invisible = 0
                blk_has_key = False
                blk_has_neg = False
                blk_lines = 0

                for ln in blk.get("lines") or []:
                    line_count += 1
                    blk_lines += 1
                    lbb_raw = ln.get("bbox")
                    if lbb_raw and len(lbb_raw) == 4:
                        lbb = (float(lbb_raw[0]), float(lbb_raw[1]), float(lbb_raw[2]), float(lbb_raw[3]))
                        for prev_lbb in line_boxes_seen[-20:]:
                            if _bbox_iou(lbb, prev_lbb) >= 0.85:
                                duplicate_overlap_lines += 1
                                break
                        line_boxes_seen.append(lbb)
                    line_text_parts: list[str] = []
                    for sp in ln.get("spans") or []:
                        span_count += 1
                        txt = str(sp.get("text") or "")
                        if not txt:
                            continue
                        line_text_parts.append(txt)
                        n_ch = len(txt.strip())
                        fsize = float(sp.get("size") or 0.0)
                        color_int = int(sp.get("color") or 0)
                        if fsize > 0:
                            font_sizes.append(fsize)
                        if fsize <= 0.5 or color_int == 0xFFFFFF:
                            invisible_spans += 1
                            blk_invisible += 1
                        if fsize > 0 and fsize < 7.0:
                            small_font_chars += n_ch
                            blk_small += n_ch
                        if fsize > 0 and fsize < 5.0:
                            tiny_font_chars += n_ch

                        char_count += n_ch
                        blk_chars += n_ch
                        cjk_n = len(_CJK_RE.findall(txt))
                        dig_n = sum(1 for c in txt if c.isdigit())
                        alp_n = sum(1 for c in txt if c.isascii() and c.isalpha())
                        rep_n = len(_REPLACEMENT_RE.findall(txt))
                        pua_n = len(_PUA_RE.findall(txt))
                        ctl_n = len(_CTRL_RE.findall(txt))
                        cjk_count += cjk_n
                        digit_count += dig_n
                        blk_digits += dig_n
                        ascii_alpha += alp_n
                        punct_count += max(0, n_ch - cjk_n - dig_n - alp_n)
                        replacement_count += rep_n
                        pua_count += pua_n
                        ctrl_count += ctl_n
                        blk_garbled += rep_n + pua_n + ctl_n

                    line_str = "".join(line_text_parts)
                    if line_str.strip():
                        page_text_for_allowlist_parts.append(line_str)
                        numeric_token_count += len(_DIGIT_TOKEN_RE.findall(line_str))
                        if _KEY_FIELD_LABEL_RE.search(line_str):
                            blk_has_key = True
                            key_field_hit_count += 1
                        if _NEGATION_RE.search(line_str):
                            blk_has_neg = True
                            negation_clause_count += 1

                if blk_garbled > 0 or blk_invisible > 0:
                    anomalous_text_bboxes.append(bbb)
                if blk_has_key or blk_has_neg:
                    key_field_bboxes.append(bbb)
                text_block_records.append(
                    {
                        "bbox": bbb,
                        "chars": blk_chars,
                        "digits": blk_digits,
                        "garbled": blk_garbled,
                        "smallChars": blk_small,
                        "invisibleSpans": blk_invisible,
                        "hasKeyField": blk_has_key,
                        "hasNegation": blk_has_neg,
                        "lines": blk_lines,
                    }
                )

            # Match public structural section tags ONLY (discard raw text immediately!)
            joined_local = "\n".join(page_text_for_allowlist_parts)
            for tag_key, label_zh in _PUBLIC_SECTION_ALLOWLIST:
                if label_zh in joined_local:
                    matched_section_tags.append(tag_key)
                    all_section_tags.add(tag_key)
            del joined_local
            del page_text_for_allowlist_parts

            # Compute native text health score [0, 1]
            garble_ratio = float(replacement_count + pua_count + ctrl_count) / max(1.0, float(char_count))
            small_ratio = float(small_font_chars) / max(1.0, float(char_count))
            tiny_ratio = float(tiny_font_chars) / max(1.0, float(char_count))
            if char_count == 0:
                text_health_score = 0.0
                text_health_grade = "EMPTY_OR_SCANNED"
            else:
                th = 1.0
                if garble_ratio > 0.0:
                    th -= min(0.85, 0.35 + garble_ratio * 4.0)
                if font_summary["missingToUnicodeCount"] > 0:
                    th -= min(0.45, 0.15 * font_summary["missingToUnicodeCount"])
                if font_summary["type3Count"] > 0:
                    th -= 0.25
                if invisible_spans > 0:
                    th -= min(0.25, 0.04 * invisible_spans)
                if duplicate_overlap_lines >= 3:
                    th -= 0.15
                if tiny_ratio >= 0.15:
                    th -= 0.10
                text_health_score = max(0.0, min(1.0, th))
                if garble_ratio >= 0.02 or text_health_score < 0.45:
                    text_health_grade = "GARBLED"
                elif text_health_score < 0.80:
                    text_health_grade = "DEGRADED"
                else:
                    text_health_grade = "HEALTHY"

            text_layer_health = {
                "score": round(text_health_score, 4),
                "grade": text_health_grade,
                "charCount": char_count,
                "lineCount": line_count,
                "spanCount": span_count,
                "cjkCharCount": cjk_count,
                "digitCharCount": digit_count,
                "asciiAlphaCount": ascii_alpha,
                "punctSymbolCount": punct_count,
                "numericTokenCount": numeric_token_count,
                "keyFieldLabelHits": key_field_hit_count,
                "negationClauseHits": negation_clause_count,
                "replacementCharCount": replacement_count,
                "puaCharCount": pua_count,
                "controlCharCount": ctrl_count,
                "minFontSizePt": round(min(font_sizes), 2) if font_sizes else None,
                "medianFontSizePt": round(float(np.median(font_sizes)), 2) if font_sizes else None,
                "smallFontCharRatio": round(small_ratio, 4),
                "tinyFontCharRatio": round(tiny_ratio, 4),
                "invisibleTextSpans": invisible_spans,
                "duplicateOverlapLines": duplicate_overlap_lines,
            }
            extract_ms = (time.monotonic() - t_ext0) * 1000.0
            total_extract_ms += extract_ms

            # --- 2. Table Detection (`use_layout=False`) ---
            t_tbl0 = time.monotonic()
            tables_raw = _safe_find_tables(page)
            table_entries: list[dict[str, Any]] = []
            table_bboxes: list[tuple[float, float, float, float]] = []
            for t_idx, tbl in enumerate(tables_raw):
                tb = getattr(tbl, "bbox", None)
                if not tb or len(tb) != 4:
                    continue
                tbb = (float(tb[0]), float(tb[1]), float(tb[2]), float(tb[3]))
                rows_n = int(getattr(tbl, "row_count", 0) or 0)
                cols_n = int(getattr(tbl, "col_count", 0) or 0)
                extracted = []
                try:
                    extracted = tbl.extract() or []
                except Exception:
                    extracted = []
                if not rows_n and extracted:
                    rows_n = len(extracted)
                if not cols_n and extracted:
                    cols_n = max((len(r) for r in extracted if isinstance(r, list)), default=0)
                total_cells = max(1, rows_n * cols_n)
                none_cells = 0
                numeric_cells = 0
                non_empty_cells = 0
                for row in extracted:
                    if not isinstance(row, list):
                        continue
                    for cell in row:
                        if cell is None:
                            none_cells += 1
                        else:
                            cs = str(cell).strip()
                            if cs:
                                non_empty_cells += 1
                                if _DIGIT_TOKEN_RE.search(cs):
                                    numeric_cells += 1
                merged_ratio = float(none_cells) / float(total_cells)
                has_merged = merged_ratio >= 0.08 or none_cells >= 2
                numeric_density = float(numeric_cells) / max(1.0, float(non_empty_cells))
                is_complex = has_merged or cols_n >= 6 or rows_n >= 15
                touches_top = tbb[1] <= ph * 0.14
                touches_bottom = tbb[3] >= ph * 0.84
                table_bboxes.append(tbb)
                table_entries.append(
                    {
                        "tableIndex": t_idx,
                        "bbox": tbb,
                        "rows": rows_n,
                        "cols": cols_n,
                        "noneCells": none_cells,
                        "mergedCellRatio": round(merged_ratio, 4),
                        "hasMergedCells": has_merged,
                        "numericDensity": round(numeric_density, 4),
                        "isComplex": is_complex,
                        "touchesTop": touches_top,
                        "touchesBottom": touches_bottom,
                    }
                )
            raw_page_table_meta.append(table_entries)
            total_tables += len(table_entries)
            total_merged_tables += sum(1 for te in table_entries if te["hasMergedCells"])
            table_ms = (time.monotonic() - t_tbl0) * 1000.0
            total_table_ms += table_ms

            # --- 3. Drawings & XObjects ---
            drawings = page.get_drawings() or []
            dense_vec_clusters, vector_summary_raw = _analyze_dense_vector_clusters(
                drawings,
                page_w=pw,
                page_h=ph,
                table_bboxes=table_bboxes,
                text_bboxes=text_bboxes,
            )
            drawing_bboxes = vector_summary_raw.pop("_drawingBboxes", [])
            occluded_text_bboxes: list[tuple[float, float, float, float]] = list(
                vector_summary_raw.pop("_occludedTextBboxes", []) or []
            )
            if occluded_text_bboxes:
                anomalous_text_bboxes.extend(occluded_text_bboxes)
            total_drawings += vector_summary_raw["drawingCount"]

            xobjects, xobject_summary = _analyze_page_xobjects(
                doc,
                page,
                text_bboxes=text_bboxes,
                drawing_bboxes=drawing_bboxes,
            )
            # Annotate reusable stationery background XObjects vs page-unique body raster XObjects
            stationery_bg_xrefs = {
                xo.xref
                for xo in xobjects
                if xo.xref > 0
                and xo.page_coverage_ratio >= 0.70
                and not xo.has_image_mask
                and (xref_page_usage.get(xo.xref, 0) >= 2 or char_count >= 50)
            }
            unique_body_scan_xobjects = [
                xo
                for xo in xobjects
                if xo.page_coverage_ratio >= 0.55 and xo.xref not in stationery_bg_xrefs
            ]
            xobject_summary["stationeryBackgroundCount"] = len(stationery_bg_xrefs)
            xobject_summary["uniqueBodyScanImageCount"] = len(unique_body_scan_xobjects)
            xobject_summary["hasHighResImageMaskBody"] = any(
                xo.has_image_mask and xo.page_coverage_ratio >= 0.55 for xo in xobjects
            )
            total_xobjects += xobject_summary["imageCount"]
            total_safe_xobjects += xobject_summary["safeDirectExtractCount"]
            total_smask_xobjects += xobject_summary["smaskImageCount"]

            # --- 4. 150 DPI Deterministic Visual Pre-Screen (Stamps, Quality, Generic Occlusion, Uncovered Ink) ---
            t_ren0 = time.monotonic()
            scale = float(render_dpi) / 72.0
            pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
            rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
            if pix.n == 4:
                rgb = rgb[:, :, :3]
            elif pix.n == 1:
                rgb = np.repeat(rgb, 3, axis=2)
            render_ms = (time.monotonic() - t_ren0) * 1000.0
            total_render_ms += render_ms

            t_vis0 = time.monotonic()
            gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
            img_quality = _compute_image_quality(gray)

            r_ch = rgb[:, :, 0].astype(np.int16)
            g_ch = rgb[:, :, 1].astype(np.int16)
            b_ch = rgb[:, :, 2].astype(np.int16)

            # Red official insurance seals/stamps
            red_mask = (r_ch >= 140) & ((r_ch - g_ch) >= 45) & ((r_ch - b_ch) >= 45)
            red_seal_boxes = _detect_color_blobs_pdf(
                rgb, page_w_pt=pw, page_h_pt=ph, mask=red_mask, min_area_px=220, max_area_ratio=0.18
            )

            # Detect uncovered visual ink outside native text/tables/xobjects/seals/occlusions
            img_h, img_w = gray.shape[:2]
            covered_mask = np.zeros((img_h, img_w), dtype=np.uint8)
            sx_px = float(img_w) / max(1.0, pw)
            sy_px = float(img_h) / max(1.0, ph)
            for box in text_bboxes + table_bboxes + [x.bbox_pdf for x in xobjects] + red_seal_boxes + occluded_text_bboxes:
                x0i = max(0, min(img_w, int(math.floor(box[0] * sx_px)) - 2))
                y0i = max(0, min(img_h, int(math.floor(box[1] * sy_px)) - 2))
                x1i = max(0, min(img_w, int(math.ceil(box[2] * sx_px)) + 2))
                y1i = max(0, min(img_h, int(math.ceil(box[3] * sy_px)) + 2))
                if x1i > x0i and y1i > y0i:
                    covered_mask[y0i:y1i, x0i:x1i] = 255
            ink_mask = gray < 215
            total_ink_px = int(ink_mask.sum())
            uncovered_ink_mask = ink_mask & (covered_mask == 0)
            uncovered_ink_ratio = float(uncovered_ink_mask.sum()) / max(1.0, float(total_ink_px))
            visual_ms = (time.monotonic() - t_vis0) * 1000.0
            total_visual_ms += visual_ms

            visual_signals = {
                "renderDpi": render_dpi,
                "imageQuality": img_quality,
                "redSealDetected": len(red_seal_boxes) > 0,
                "redSealCount": len(red_seal_boxes),
                "redSealBboxes": [_round_bbox(b) for b in red_seal_boxes[:10]],
                "occludedTextDetected": len(occluded_text_bboxes) > 0,
                "occludedTextCount": len(occluded_text_bboxes),
                "occludedTextBboxes": [_round_bbox(b) for b in occluded_text_bboxes[:16]],
                # Backward-compatible zero fields (V3.1: human privacy blue paint is NOT a product feature)
                "blueRedactionMaskDetected": False,
                "blueRedactionMaskCount": 0,
                "blueRedactionMaskBboxes": [],
                "textUnderBlueMaskCount": 0,
                "uncoveredInkRatio": round(uncovered_ink_ratio, 4),
            }

            # --- 5. Page Category Classification ---
            has_unique_body_scan = len(unique_body_scan_xobjects) > 0
            has_highres_mask_body = bool(xobject_summary.get("hasHighResImageMaskBody"))
            has_stationery_bg_only = (
                len(stationery_bg_xrefs) > 0
                and not has_unique_body_scan
                and not has_highres_mask_body
            )
            has_large_non_bg_img = any(
                xo.page_coverage_ratio >= 0.25 and xo.xref not in stationery_bg_xrefs for xo in xobjects
            )

            # Detect borderless dense-numeric tables (e.g. Chinese Cash Value tables without vertical cell borders)
            digit_char_ratio = float(digit_count) / max(1.0, float(char_count))
            borderless_numeric_table_bbox: tuple[float, float, float, float] | None = None
            if (
                not table_entries
                and text_health_grade == "HEALTHY"
                and char_count >= 120
                and digit_char_ratio >= 0.45
                and (vector_summary_raw["drawingCount"] >= 4 or "cash_value_table" in matched_section_tags or "cash_value_generic" in matched_section_tags or "benefit_illustration" in matched_section_tags)
                and text_bboxes
            ):
                numeric_heavy_boxes = [
                    rec["bbox"]
                    for rec in text_block_records
                    if rec["digits"] >= 8 and (float(rec["digits"]) / max(1.0, float(rec["chars"]))) >= 0.35
                ]
                if numeric_heavy_boxes:
                    borderless_numeric_table_bbox = (
                        min(b[0] for b in numeric_heavy_boxes),
                        min(b[1] for b in numeric_heavy_boxes),
                        max(b[2] for b in numeric_heavy_boxes),
                        max(b[3] for b in numeric_heavy_boxes),
                    )

            if char_count == 0 and total_ink_px < 200:
                page_category = "blank"
            elif char_count == 0 and (has_unique_body_scan or xobject_summary["totalCoverageRatio"] >= 0.35):
                page_category = "scanned_image"
            elif (char_count <= 35 and (has_highres_mask_body or has_unique_body_scan)):
                # Rasterized body image/ImageMask with only native page number/header-footer!
                page_category = "raster_body_native_chrome"
            elif char_count < 20 and len(dense_vec_clusters) > 0:
                page_category = "outlined_vector"
            elif text_health_grade == "GARBLED":
                page_category = "anomalous_text"
            elif has_unique_body_scan or has_large_non_bg_img or text_health_grade == "DEGRADED" or len(dense_vec_clusters) > 0:
                page_category = "hybrid_mixed"
            elif has_stationery_bg_only:
                page_category = "native_with_stationery_bg"
            else:
                page_category = "native_healthy"
            cat_counter[page_category] += 1

            # --- 6. Build Region-Level Profiles ---
            regions: list[RegionProfile] = []
            reg_seq = 0
            page_is_high_risk = bool(set(matched_section_tags) & _HIGH_RISK_SECTION_TAGS) or negation_clause_count > 0

            def _next_rid(prefix: str) -> str:
                nonlocal reg_seq
                reg_seq += 1
                return f"P{page_no:02d}-{prefix}-{reg_seq:02d}"

            # 6a. Red official seals/stamps -> L1_VISUAL (note: V3.1 removed human blue-paint mask specialization)
            for sb in red_seal_boxes:
                regions.append(
                    RegionProfile(
                        region_id=_next_rid("SEAL"),
                        page_no=page_no,
                        bbox_pdf=sb,
                        region_type="seal_or_stamp",
                        text_health_score=text_health_score,
                        image_quality_score=img_quality["score"],
                        structural_complexity="LOW",
                        business_risk_level="HIGH",
                        recommended_route="L1_VISUAL",
                        fallback_route="MANUAL_REVIEW",
                        route_reasons=("red_seal_color_and_geometry_check",),
                        route_confidence=0.92,
                        applicability_conditions=("seal_position_color_size_shape_in_l1_visual",),
                        runtime_verification_requirements=("mandatory_l1_visual_pixel_and_color_check",),
                    )
                )

            # 6c. Tables -> simple_table (L1_NATIVE) vs merged_cell_table/complex_table (L1_NATIVE + L3_VL_CANDIDATE if degraded/scanned)
            for te in table_entries:
                tbb = te["bbox"]
                in_scan = (has_unique_body_scan or has_highres_mask_body) or text_health_score < 0.75
                if te["hasMergedCells"]:
                    rtype = "merged_cell_table"
                    complexity = "HIGH"
                elif te["isComplex"]:
                    rtype = "complex_table"
                    complexity = "HIGH"
                else:
                    rtype = "simple_table"
                    complexity = "MEDIUM" if te["cols"] >= 4 else "LOW"

                risk = "CRITICAL" if (te["numericDensity"] >= 0.30 or "cash_value_table" in matched_section_tags or "benefit_illustration" in matched_section_tags) else "HIGH"
                if in_scan and (te["hasMergedCells"] or te["isComplex"]):
                    route = "L3_VL_CANDIDATE"
                    fallback = "MANUAL_REVIEW"
                    reasons = ("degraded_or_scanned_complex_merged_table",)
                    conf = 0.84
                elif in_scan:
                    route = "L2_OCR"
                    fallback = "L3_VL_CANDIDATE"
                    reasons = ("scanned_or_degraded_simple_table_ocr",)
                    conf = 0.85
                elif te["hasMergedCells"] and text_health_score < 0.90:
                    route = "L3_VL_CANDIDATE"
                    fallback = "L1_NATIVE"
                    reasons = ("merged_cell_table_with_partial_native_health",)
                    conf = 0.80
                else:
                    route = "L1_NATIVE"
                    fallback = "L3_VL_CANDIDATE" if te["isComplex"] else "L2_OCR"
                    reasons = ("healthy_native_vector_table_structure",)
                    conf = 0.93

                regions.append(
                    RegionProfile(
                        region_id=_next_rid("TBL"),
                        page_no=page_no,
                        bbox_pdf=tbb,
                        region_type=rtype,
                        text_health_score=text_health_score,
                        image_quality_score=img_quality["score"],
                        structural_complexity=complexity,
                        business_risk_level=risk,
                        recommended_route=route,
                        fallback_route=fallback,
                        route_reasons=reasons,
                        route_confidence=conf,
                        applicability_conditions=("target_page_text_health_ge_0_85_for_l1", "preserve_table_header_and_row_context"),
                        runtime_verification_requirements=(
                            "mandatory_target_visual_prescreen",
                            "exact_decimal_numeric_verification",
                        ),
                        metrics={
                            "rows": te["rows"],
                            "cols": te["cols"],
                            "mergedCellRatio": te["mergedCellRatio"],
                            "numericDensity": te["numericDensity"],
                            "touchesTop": te["touchesTop"],
                            "touchesBottom": te["touchesBottom"],
                        },
                    )
                )

            # 6c-2. Borderless dense-numeric table (e.g. Cash Value Table without vertical lines)
            if borderless_numeric_table_bbox is not None:
                table_bboxes.append(borderless_numeric_table_bbox)
                regions.append(
                    RegionProfile(
                        region_id=_next_rid("BTBL"),
                        page_no=page_no,
                        bbox_pdf=borderless_numeric_table_bbox,
                        region_type="complex_table",
                        text_health_score=text_health_score,
                        image_quality_score=img_quality["score"],
                        structural_complexity="HIGH",
                        business_risk_level="CRITICAL",
                        recommended_route="L1_NATIVE",
                        fallback_route="L3_VL_CANDIDATE",
                        route_reasons=("borderless_dense_numeric_table_healthy_native",),
                        route_confidence=0.90,
                        applicability_conditions=(
                            "target_text_health_ge_0_85_and_column_alignment_preserved",
                            "escalate_to_l3_vl_if_scanned_or_row_col_misaligned",
                        ),
                        runtime_verification_requirements=(
                            "exact_decimal_numeric_verification",
                            "preserve_table_header_and_column_alignment",
                            "mandatory_target_visual_prescreen",
                        ),
                        metrics={
                            "borderlessNumericTable": True,
                            "digitCharRatio": round(digit_char_ratio, 4),
                            "digitCharCount": digit_count,
                        },
                    )
                )

            # 6d. Dense non-table vector clusters -> outlined_text or vector_graphic
            for dvb in dense_vec_clusters:
                aspect = (dvb[2] - dvb[0]) / max(1.0, dvb[3] - dvb[1])
                likely_outlined_text = aspect >= 2.2 and (dvb[3] - dvb[1]) <= 65.0
                if likely_outlined_text:
                    regions.append(
                        RegionProfile(
                            region_id=_next_rid("OUTL"),
                            page_no=page_no,
                            bbox_pdf=dvb,
                            region_type="outlined_text",
                            text_health_score=0.0,
                            image_quality_score=img_quality["score"],
                            structural_complexity="MEDIUM",
                            business_risk_level="HIGH" if page_is_high_risk else "MEDIUM",
                            recommended_route="L2_OCR",
                            fallback_route="L3_VL_CANDIDATE",
                            route_reasons=("dense_curved_vector_paths_likely_outlined_text",),
                            route_confidence=0.78,
                            applicability_conditions=("no_native_text_backing_for_vector_glyphs",),
                            runtime_verification_requirements=("render_visible_region_200dpi_minimum",),
                        )
                    )
                else:
                    regions.append(
                        RegionProfile(
                            region_id=_next_rid("VEC"),
                            page_no=page_no,
                            bbox_pdf=dvb,
                            region_type="vector_graphic",
                            text_health_score=text_health_score,
                            image_quality_score=img_quality["score"],
                            structural_complexity="LOW",
                            business_risk_level="MEDIUM",
                            recommended_route="L1_VISUAL",
                            fallback_route="L2_OCR",
                            route_reasons=("dense_non_table_vector_graphic_or_logo",),
                            route_confidence=0.82,
                            applicability_conditions=("compare_rendered_visual_and_vector_paths",),
                            runtime_verification_requirements=("mandatory_l1_visual_prescreen",),
                        )
                    )

            # 6e. Embedded XObject Images -> stationery background (L1_VISUAL), scanned_text (L2_OCR/L3), or image_or_chart
            for xo in xobjects:
                # Skip tiny decorative lines/icons < 14pt
                if (xo.bbox_pdf[2] - xo.bbox_pdf[0]) < 14.0 or (xo.bbox_pdf[3] - xo.bbox_pdf[1]) < 14.0:
                    continue
                # Skip if already fully covered by red seal
                if any(_bbox_iou(xo.bbox_pdf, sb) > 0.65 for sb in red_seal_boxes):
                    continue
                min_eff_dpi = min(xo.effective_dpi_x, xo.effective_dpi_y)
                if xo.xref in stationery_bg_xrefs:
                    # Reusable decorative stationery background layer: L1_VISUAL hash/pixel check only (zero AI!)
                    regions.append(
                        RegionProfile(
                            region_id=_next_rid("BG"),
                            page_no=page_no,
                            bbox_pdf=xo.bbox_pdf,
                            region_type="image_or_chart",
                            text_health_score=text_health_score,
                            image_quality_score=img_quality["score"],
                            structural_complexity="LOW",
                            business_risk_level="LOW",
                            recommended_route="L1_VISUAL",
                            fallback_route="L1_VISUAL",
                            route_reasons=("reusable_stationery_background_xobject",),
                            route_confidence=0.95,
                            applicability_conditions=("visual_hash_and_pixel_prescreen_only",),
                            runtime_verification_requirements=("l1_visual_prescreen_on_template_bg",),
                            metrics={
                                "isStationeryBackground": True,
                                "xrefPageUsage": xref_page_usage.get(xo.xref, 1),
                                "safeDirectExtract": xo.safe_direct_extract,
                                "minEffectiveDpi": round(min_eff_dpi, 1),
                            },
                        )
                    )
                elif xo.page_coverage_ratio >= 0.55 and (char_count < 40 or xo.has_image_mask):
                    # Full/major scanned or 1-bit rasterized body image (e.g. 600 DPI ImageMask clause pages!)
                    is_low_q = min_eff_dpi < 130.0 or img_quality["score"] < 0.45
                    is_raster_clause_mask = xo.has_image_mask and min_eff_dpi >= 250.0
                    regions.append(
                        RegionProfile(
                            region_id=_next_rid("SCAN"),
                            page_no=page_no,
                            bbox_pdf=xo.bbox_pdf,
                            region_type="scanned_text",
                            text_health_score=0.0,
                            image_quality_score=img_quality["score"],
                            structural_complexity="HIGH" if is_low_q else "MEDIUM",
                            business_risk_level="CRITICAL" if page_is_high_risk else "HIGH",
                            recommended_route="L3_VL_CANDIDATE" if is_low_q else "L2_OCR",
                            fallback_route="MANUAL_REVIEW" if is_low_q else "L3_VL_CANDIDATE",
                            route_reasons=(
                                "highres_bitmap_clause_imagemask_l1_visual_first_then_l2_roi"
                                if is_raster_clause_mask
                                else "scanned_image_without_native_text_layer",
                                "low_effective_dpi" if is_low_q else "standard_scan_ocr_on_diff_roi_only",
                            ),
                            route_confidence=0.91 if is_raster_clause_mask else 0.88,
                            applicability_conditions=(
                                "l1_visual_block_hash_prescreen_first_skip_ai_when_identical",
                                "render_visible_region_respecting_imagemask_compositing",
                            ),
                            runtime_verification_requirements=(
                                "mandatory_l1_visual_diff_prescreen",
                                "only_invoke_ai_on_visual_diff_or_unverified_roi",
                            ),
                            metrics={
                                "isHighResImageMaskBody": is_raster_clause_mask,
                                "safeDirectExtract": xo.safe_direct_extract,
                                "unsafeReasons": list(xo.unsafe_reasons),
                                "minEffectiveDpi": round(min_eff_dpi, 1),
                                "coverageRatio": round(xo.page_coverage_ratio, 4),
                            },
                        )
                    )
                else:
                    # Embedded figure, chart, barcode, QR, logo, or partial image
                    has_embedded_text_risk = xo.page_coverage_ratio >= 0.08 and not xo.overlapped_by_content
                    regions.append(
                        RegionProfile(
                            region_id=_next_rid("IMG"),
                            page_no=page_no,
                            bbox_pdf=xo.bbox_pdf,
                            region_type="image_or_chart",
                            text_health_score=text_health_score,
                            image_quality_score=img_quality["score"],
                            structural_complexity="MEDIUM" if has_embedded_text_risk else "LOW",
                            business_risk_level="HIGH" if has_embedded_text_risk else "MEDIUM",
                            recommended_route="L2_OCR" if (has_embedded_text_risk and char_count < 80) else "L1_VISUAL",
                            fallback_route="L2_OCR",
                            route_reasons=(
                                "embedded_xobject_visual_and_hash_verification",
                                "safe_direct_extract_eligible" if xo.safe_direct_extract else "render_visible_required",
                            ),
                            route_confidence=0.86,
                            applicability_conditions=("escalate_to_l2_if_visual_diff_contains_text",),
                            runtime_verification_requirements=("mandatory_l1_visual_check",),
                            metrics={
                                "safeDirectExtract": xo.safe_direct_extract,
                                "unsafeReasons": list(xo.unsafe_reasons),
                                "minEffectiveDpi": round(min_eff_dpi, 1),
                            },
                        )
                    )

            # 6f. Anomalous / Hidden text blocks -> hidden_or_anomalous_text
            if anomalous_text_bboxes:
                for abb in _merge_rects(anomalous_text_bboxes, gap=10.0):
                    regions.append(
                        RegionProfile(
                            region_id=_next_rid("ANOM"),
                            page_no=page_no,
                            bbox_pdf=abb,
                            region_type="hidden_or_anomalous_text",
                            text_health_score=min(0.4, text_health_score),
                            image_quality_score=img_quality["score"],
                            structural_complexity="HIGH",
                            business_risk_level="CRITICAL",
                            recommended_route="L2_OCR",
                            fallback_route="L3_VL_CANDIDATE",
                            route_reasons=("garbled_pua_replacement_or_invisible_text_detected",),
                            route_confidence=0.90,
                            applicability_conditions=("do_not_trust_native_text_alone",),
                            runtime_verification_requirements=("fail_closed_if_ocr_unavailable", "mandatory_visual_cross_check"),
                        )
                    )

            # 6g. Key business field regions (outside tables) -> key_business_field
            non_table_key_boxes = [
                kb for kb in key_field_bboxes
                if not any(_bbox_intersection_area(kb, tbb) > 0.6 * max(1.0, _bbox_area(kb)) for tbb in table_bboxes)
            ]
            for kbb in _merge_rects(non_table_key_boxes, gap=12.0):
                if text_health_grade == "HEALTHY":
                    kroute, kfb, kreasons, kconf = "L1_NATIVE", "L2_OCR", ("healthy_native_key_business_field",), 0.94
                elif text_health_grade == "DEGRADED":
                    kroute, kfb, kreasons, kconf = "L2_OCR", "L3_VL_CANDIDATE", ("degraded_text_layer_on_key_field",), 0.85
                else:
                    kroute, kfb, kreasons, kconf = "L2_OCR", "MANUAL_REVIEW", ("unreliable_text_layer_on_key_field",), 0.82
                regions.append(
                    RegionProfile(
                        region_id=_next_rid("KEY"),
                        page_no=page_no,
                        bbox_pdf=kbb,
                        region_type="key_business_field",
                        text_health_score=text_health_score,
                        image_quality_score=img_quality["score"],
                        structural_complexity="LOW" if text_health_grade == "HEALTHY" else "MEDIUM",
                        business_risk_level="CRITICAL",
                        recommended_route=kroute,
                        fallback_route=kfb,
                        route_reasons=kreasons,
                        route_confidence=kconf,
                        applicability_conditions=("target_text_health_must_be_verified_independently", "no_dynamic_value_cached_as_template"),
                        runtime_verification_requirements=(
                            "exact_decimal_and_negation_guardrail",
                            "mandatory_target_visual_prescreen",
                        ),
                    )
                )

            # 6h. Remaining healthy native text blocks (outside tables & key boxes) -> native_text
            already_covered = table_bboxes + non_table_key_boxes + anomalous_text_bboxes
            remaining_text_boxes = [
                tb for tb in text_bboxes
                if not any(_bbox_intersection_area(tb, cb) > 0.65 * max(1.0, _bbox_area(tb)) for cb in already_covered)
            ]
            for ntbb in _merge_rects(remaining_text_boxes, gap=16.0):
                if text_health_grade == "HEALTHY":
                    nroute, nfb, nreasons = "L1_NATIVE", "L2_OCR", ("healthy_native_text_block",)
                else:
                    nroute, nfb, nreasons = "L2_OCR", "L3_VL_CANDIDATE", ("degraded_or_garbled_text_block",)
                regions.append(
                    RegionProfile(
                        region_id=_next_rid("TXT"),
                        page_no=page_no,
                        bbox_pdf=ntbb,
                        region_type="native_text",
                        text_health_score=text_health_score,
                        image_quality_score=img_quality["score"],
                        structural_complexity="LOW",
                        business_risk_level="HIGH" if page_is_high_risk else "MEDIUM",
                        recommended_route=nroute,
                        fallback_route=nfb,
                        route_reasons=nreasons,
                        route_confidence=0.92 if nroute == "L1_NATIVE" else 0.80,
                        applicability_conditions=("target_native_text_health_ge_0_85",),
                        runtime_verification_requirements=("mandatory_target_visual_prescreen",),
                    )
                )

            # 6i. Significant uncovered visual ink -> unknown_or_unreliable (Fail-Closed!)
            if uncovered_ink_ratio >= 0.15 and page_category != "blank":
                regions.append(
                    RegionProfile(
                        region_id=_next_rid("UNK"),
                        page_no=page_no,
                        bbox_pdf=(0.0, 0.0, pw, ph),
                        region_type="unknown_or_unreliable",
                        text_health_score=text_health_score,
                        image_quality_score=img_quality["score"],
                        structural_complexity="HIGH",
                        business_risk_level="HIGH",
                        recommended_route="MANUAL_REVIEW" if uncovered_ink_ratio >= 0.35 else "L2_OCR",
                        fallback_route="MANUAL_REVIEW",
                        route_reasons=(f"uncovered_visual_ink_ratio_{uncovered_ink_ratio:.2f}",),
                        route_confidence=0.60,
                        applicability_conditions=("fail_closed_unmodeled_visual_content",),
                        runtime_verification_requirements=("mandatory_full_page_visual_inspection",),
                        metrics={"uncoveredInkRatio": round(uncovered_ink_ratio, 4)},
                    )
                )

            # Compute page route summary
            page_route_dist: Counter[str] = Counter(r.recommended_route for r in regions)
            for k, v in page_route_dist.items():
                route_counter[k] += v

            if "L3_VL_CANDIDATE" in page_route_dist:
                rec_page_route = "L3_VL_CANDIDATE"
            elif "L2_OCR" in page_route_dist:
                rec_page_route = "L2_OCR"
            elif "MANUAL_REVIEW" in page_route_dist and len(page_route_dist) == 1:
                rec_page_route = "MANUAL_REVIEW"
            elif "L1_VISUAL" in page_route_dist and "L1_NATIVE" not in page_route_dist:
                rec_page_route = "L1_VISUAL"
            else:
                rec_page_route = "L1_NATIVE"

            if page_is_high_risk or any(r.business_risk_level == "CRITICAL" for r in regions):
                high_risk_pages.append(page_no)

            # Structural fingerprint (strictly independent of dynamic customer field values!)
            struct_payload = {
                "size": size_key,
                "rot": rotation,
                "cat": page_category,
                "tags": sorted(matched_section_tags),
                "tableShapes": [[t["rows"], t["cols"]] for t in table_entries],
                "imgCount": xobject_summary["imageCount"],
                "fontCount": font_summary["uniqueFamilyCount"],
            }
            struct_fp = _sha256_canonical(struct_payload)[:16]
            # Page content fingerprint (hashes rendered 150 DPI pixel digest + geometry + native char count)
            content_fp = hashlib.sha256(
                rgb.tobytes()[:65536] + f"|{pw:.1f}x{ph:.1f}|{char_count}|{len(table_entries)}|{len(xobjects)}".encode("utf-8")
            ).hexdigest()[:16]
            page_order_tokens.append(f"{page_no}:{struct_fp}")

            table_summary = {
                "tableCount": len(table_entries),
                "maxRows": max((t["rows"] for t in table_entries), default=0),
                "maxCols": max((t["cols"] for t in table_entries), default=0),
                "mergedCellTableCount": sum(1 for t in table_entries if t["hasMergedCells"]),
                "complexTableCount": sum(1 for t in table_entries if t["isComplex"]),
                "denseNumericTableCount": sum(1 for t in table_entries if t["numericDensity"] >= 0.30),
                "crossPageContinuationCue": False,  # Backfilled in Pass 2
                "tables": [
                    {
                        "tableIndex": t["tableIndex"],
                        "bboxPdf": _round_bbox(t["bbox"]),
                        "rows": t["rows"],
                        "cols": t["cols"],
                        "hasMergedCells": t["hasMergedCells"],
                        "mergedCellRatio": t["mergedCellRatio"],
                        "numericDensity": t["numericDensity"],
                        "isComplex": t["isComplex"],
                    }
                    for t in table_entries
                ],
            }

            total_page_ms = (time.monotonic() - t_page0) * 1000.0
            page_profiles.append(
                PageProfile(
                    page_no=page_no,
                    width_pt=pw,
                    height_pt=ph,
                    rotation=rotation,
                    media_box=media_box,
                    crop_box=crop_box,
                    has_crop_box_offset=has_crop_offset,
                    page_content_fingerprint=content_fp,
                    structural_fingerprint=struct_fp,
                    page_category=page_category,
                    public_section_tags=tuple(sorted(matched_section_tags)),
                    text_layer_health=text_layer_health,
                    font_summary=font_summary,
                    xobject_summary=xobject_summary,
                    vector_summary=vector_summary_raw,
                    table_summary=table_summary,
                    visual_signals=visual_signals,
                    regions=regions,
                    recommended_page_route=rec_page_route,
                    route_distribution=dict(page_route_dist),
                    profiling_timings_ms={
                        "extractMs": extract_ms,
                        "tableMs": table_ms,
                        "renderMs": render_ms,
                        "visualMs": visual_ms,
                        "totalMs": total_page_ms,
                    },
                )
            )

        # Pass 2: Cross-page continuation table detection across consecutive pages
        cross_page_table_pairs = 0
        updated_pages: list[PageProfile] = list(page_profiles)
        for i in range(len(raw_page_table_meta) - 1):
            cur_tables = raw_page_table_meta[i]
            nxt_tables = raw_page_table_meta[i + 1]
            bot_tables = [t for t in cur_tables if t["touchesBottom"]]
            top_tables = [t for t in nxt_tables if t["touchesTop"]]
            matched_cross = False
            for bt in bot_tables:
                for tt in top_tables:
                    if bt["cols"] >= 2 and abs(bt["cols"] - tt["cols"]) <= 1:
                        matched_cross = True
                        break
                if matched_cross:
                    break
            if matched_cross:
                cross_page_table_pairs += 1
                for pg_idx in (i, i + 1):
                    pg = updated_pages[pg_idx]
                    tsum = dict(pg.table_summary)
                    tsum["crossPageContinuationCue"] = True
                    new_regs: list[RegionProfile] = []
                    for r in pg.regions:
                        if r.region_type in {"simple_table", "complex_table", "merged_cell_table"}:
                            new_regs.append(
                                RegionProfile(
                                    region_id=r.region_id,
                                    page_no=r.page_no,
                                    bbox_pdf=r.bbox_pdf,
                                    region_type="cross_page_table",
                                    text_health_score=r.text_health_score,
                                    image_quality_score=r.image_quality_score,
                                    structural_complexity="HIGH",
                                    business_risk_level="CRITICAL",
                                    recommended_route=(
                                        "L3_VL_CANDIDATE"
                                        if r.text_health_score < 0.85 or r.region_type == "merged_cell_table"
                                        else r.recommended_route
                                    ),
                                    fallback_route="L3_VL_CANDIDATE",
                                    route_reasons=tuple(dict.fromkeys(r.route_reasons + ("cross_page_table_continuation",))),
                                    route_confidence=r.route_confidence,
                                    applicability_conditions=tuple(
                                        dict.fromkeys(r.applicability_conditions + ("never_crop_cross_page_table_in_isolation",))
                                    ),
                                    runtime_verification_requirements=tuple(
                                        dict.fromkeys(r.runtime_verification_requirements + ("preserve_cross_page_header_lineage",))
                                    ),
                                    metrics={**r.metrics, "crossPageContinuation": True},
                                )
                            )
                        else:
                            new_regs.append(r)
                    new_dist = dict(Counter(r.recommended_route for r in new_regs))
                    updated_pages[pg_idx] = PageProfile(
                        page_no=pg.page_no,
                        width_pt=pg.width_pt,
                        height_pt=pg.height_pt,
                        rotation=pg.rotation,
                        media_box=pg.media_box,
                        crop_box=pg.crop_box,
                        has_crop_box_offset=pg.has_crop_box_offset,
                        page_content_fingerprint=pg.page_content_fingerprint,
                        structural_fingerprint=pg.structural_fingerprint,
                        page_category=pg.page_category,
                        public_section_tags=pg.public_section_tags,
                        text_layer_health=pg.text_layer_health,
                        font_summary=pg.font_summary,
                        xobject_summary=pg.xobject_summary,
                        vector_summary=pg.vector_summary,
                        table_summary=tsum,
                        visual_signals=pg.visual_signals,
                        regions=new_regs,
                        recommended_page_route="L3_VL_CANDIDATE" if "L3_VL_CANDIDATE" in new_dist else pg.recommended_page_route,
                        route_distribution=new_dist,
                        profiling_timings_ms=pg.profiling_timings_ms,
                    )

        # Recompute global route distribution after Pass 2
        final_route_counter: Counter[str] = Counter()
        for pg in updated_pages:
            final_route_counter.update(pg.route_distribution)

        # Infer productType strictly from allowlisted public structural tags
        if any(t in all_section_tags for t in ("personal_contract", "cover_policy", "policy_info", "insured_plan")):
            product_type = "policy_contract"
        elif any(t in all_section_tags for t in ("benefit_illustration", "risk_notice")) and "policy_info" not in all_section_tags:
            product_type = "product_manual"
        else:
            product_type = "generic_pdf"

        doc_health_scores = [p.text_layer_health["score"] for p in updated_pages if p.page_category != "blank"]
        doc_text_health = sum(doc_health_scores) / len(doc_health_scores) if doc_health_scores else 0.0
        page_order_hash = _sha256_canonical(page_order_tokens)[:16]
        resolved_tpl_id = template_id.strip() or f"TPL-{product_type.upper()}-{page_order_hash[:8].upper()}"

        l1_regions = final_route_counter.get("L1_NATIVE", 0) + final_route_counter.get("L1_VISUAL", 0)
        l2_regions = final_route_counter.get("L2_OCR", 0)
        l3_regions = final_route_counter.get("L3_VL_CANDIDATE", 0)
        total_regions = max(1, sum(final_route_counter.values()))

        # Template reuse potential assessment (accounts for uniform layout + native pages + reusable standard clause pages)
        reusable_pages = (
            cat_counter.get("native_healthy", 0)
            + cat_counter.get("native_with_stationery_bg", 0)
            + cat_counter.get("raster_body_native_chrome", 0)
        )
        reusable_ratio = float(reusable_pages) / max(1.0, float(len(updated_pages)))
        uniform_geom = 1.0 if len(size_counter) <= 2 else 0.25
        reuse_score = min(1.0, 0.50 * reusable_ratio + 0.30 * (float(l1_regions) / float(total_regions)) + 0.20 * uniform_geom)
        reuse_grade = "HIGH" if reuse_score >= 0.72 else ("MEDIUM" if reuse_score >= 0.45 else "LOW")

        resource_profile = {
            "totalProfilingMs": round(total_extract_ms + total_table_ms + total_render_ms + total_visual_ms, 2),
            "extractMs": round(total_extract_ms, 2),
            "tableMs": round(total_table_ms, 2),
            "render150DpiMs": round(total_render_ms, 2),
            "visualPrescreenMs": round(total_visual_ms, 2),
            "avgPageMs": round((total_extract_ms + total_table_ms + total_render_ms + total_visual_ms) / max(1, len(updated_pages)), 2),
            "l1CoverageRatio": round(float(l1_regions) / float(total_regions), 4),
            "l2CandidateRatio": round(float(l2_regions) / float(total_regions), 4),
            "l3CandidateRatio": round(float(l3_regions) / float(total_regions), 4),
            "estimatedDifficulty": "HIGH" if l3_regions >= 3 or doc_text_health < 0.6 else ("MEDIUM" if (l2_regions + l3_regions) > 0 else "LOW"),
        }

        return DocumentProfile(
            profile_version=PROFILE_SCHEMA_VERSION,
            generated_at=_utc_now_iso(),
            baseline_role=role,
            template_id=resolved_tpl_id,
            template_version=template_version,
            product_type=product_type,
            document_sha256=doc_sha256,
            file_size_bytes=file_size,
            pdf_version=pdf_version,
            page_count=total_pages,
            page_order_hash=page_order_hash,
            integrity_status=integrity_status,
            is_encrypted=is_encrypted,
            permissions=permissions,
            page_size_distribution=dict(size_counter),
            rotation_distribution=dict(rot_counter),
            media_crop_anomalies=media_crop_anomalies,
            document_text_health_score=doc_text_health,
            page_category_distribution=dict(cat_counter),
            route_distribution=dict(final_route_counter),
            font_inventory_summary={
                "uniqueFamilies": sorted(all_font_families)[:40],
                "uniqueFamilyCount": len(all_font_families),
                "totalMissingToUnicode": total_missing_tounicode,
                "totalNonEmbedded": total_non_embedded,
                "totalType3": total_type3,
            },
            xobject_inventory_summary={
                "totalImages": total_xobjects,
                "safeDirectExtractImages": total_safe_xobjects,
                "renderRequiredImages": total_xobjects - total_safe_xobjects,
                "smaskImages": total_smask_xobjects,
            },
            vector_inventory_summary={
                "totalDrawings": total_drawings,
            },
            table_inventory_summary={
                "totalTables": total_tables,
                "mergedCellTables": total_merged_tables,
                "crossPageTablePairs": cross_page_table_pairs,
            },
            high_risk_pages=sorted(dict.fromkeys(high_risk_pages)),
            redaction_mask_pages=sorted(dict.fromkeys(redaction_mask_pages)),
            resource_difficulty_profile=resource_profile,
            template_reuse_potential={
                "score": round(reuse_score, 4),
                "grade": reuse_grade,
                "isHeuristic": True,
                "metricKind": "HEURISTIC_STRUCTURAL_INDEX",
                "formulaWeights": {
                    "reusablePageRatio": 0.50,
                    "l1RegionRatio": 0.30,
                    "geometryUniformity": 0.20,
                },
                "notes": (
                    "启发式结构复用指数（非实测复用成功率或识别准确率）：模板画像仅提供页面结构与识别路径先验，"
                    "严禁复用任何动态保单业务字段值；实测目标文档仍须独立执行文本健康度核查与确定性视觉预筛。"
                ),
            },
            pages=updated_pages,
        )
    finally:
        doc.close()


@dataclass(frozen=True)
class PageDriftSignal:
    live_page_no: int
    template_page_no: int | None
    similarity: float
    drift_flags: tuple[str, ...]
    fallback_to_dynamic: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "livePageNo": self.live_page_no,
            "templatePageNo": self.template_page_no,
            "similarity": round(self.similarity, 4),
            "driftFlags": list(self.drift_flags),
            "fallbackToDynamic": self.fallback_to_dynamic,
        }


@dataclass(frozen=True)
class TemplateMatchResult:
    template_id: str
    template_version: str
    match_status: str  # MATCHED | DRIFT_DETECTED | MISMATCH_FALLBACK_DYNAMIC
    match_score: float
    fallback_to_dynamic: bool
    visual_check_required_on_target: bool  # Always True per Section 4.6 invariant!
    page_count_delta: int
    document_drift_flags: tuple[str, ...]
    page_signals: list[PageDriftSignal]
    rationale: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "templateId": self.template_id,
            "templateVersion": self.template_version,
            "matchStatus": self.match_status,
            "matchScore": round(self.match_score, 4),
            "fallbackToDynamic": self.fallback_to_dynamic,
            "visualCheckRequiredOnTarget": self.visual_check_required_on_target,
            "pageCountDelta": self.page_count_delta,
            "documentDriftFlags": list(self.document_drift_flags),
            "pageSignals": [p.to_dict() for p in self.page_signals],
            "rationale": self.rationale,
        }


def _page_structural_similarity(live_pg: PageProfile, tpl_pg: PageProfile) -> tuple[float, list[str]]:
    flags: list[str] = []
    score = 0.0

    # 1. Geometry & rotation (0.20)
    dw = abs(live_pg.width_pt - tpl_pg.width_pt) / max(1.0, tpl_pg.width_pt)
    dh = abs(live_pg.height_pt - tpl_pg.height_pt) / max(1.0, tpl_pg.height_pt)
    if dw <= 0.03 and dh <= 0.03 and live_pg.rotation == tpl_pg.rotation:
        score += 0.20
    else:
        flags.append("geometry_or_rotation_drift")
        score += max(0.0, 0.20 - (dw + dh))

    # 2. Page category & text layer health parity (0.25)
    th_live = float(live_pg.text_layer_health.get("score") or 0.0)
    th_tpl = float(tpl_pg.text_layer_health.get("score") or 0.0)
    same_category = live_pg.page_category == tpl_pg.page_category
    if th_tpl >= 0.80 and th_live < 0.65:
        flags.append("native_text_degraded_or_rasterized")
    elif not same_category:
        flags.append(f"page_category_changed:{tpl_pg.page_category}->{live_pg.page_category}")
    else:
        score += 0.25 if abs(th_live - th_tpl) <= 0.20 else 0.14

    # 3. Embedded image / stationery coverage parity (0.15)
    img_live = float(live_pg.xobject_summary.get("totalCoverageRatio") or 0.0)
    img_tpl = float(tpl_pg.xobject_summary.get("totalCoverageRatio") or 0.0)
    img_diff = abs(img_live - img_tpl)
    if img_diff >= 0.30:
        flags.append("image_coverage_replaced_or_shifted")
    score += 0.15 * max(0.0, 1.0 - (img_diff / 0.50))

    # 4. Public section tags & table skeleton (0.25)
    s_live = set(live_pg.public_section_tags)
    s_tpl = set(tpl_pg.public_section_tags)
    if s_live or s_tpl:
        jacc = len(s_live & s_tpl) / max(1, len(s_live | s_tpl))
        score += 0.15 * jacc
        if jacc < 0.50:
            flags.append("section_structure_drift")
    elif same_category:
        # Empty tag agreement is ONLY weak supporting evidence when page category also matches
        score += 0.10

    t_live = int(live_pg.table_summary.get("tableCount") or 0)
    t_tpl = int(tpl_pg.table_summary.get("tableCount") or 0)
    if t_live > 0 or t_tpl > 0:
        if t_live == t_tpl:
            score += 0.10
        else:
            flags.append("table_structure_changed")
            score += 0.04 if min(t_live, t_tpl) > 0 else 0.0
    elif same_category:
        score += 0.08

    # 5. Font family & vector-drawing skeleton parity (0.15)
    f_live = set(live_pg.font_summary.get("families") or [])
    f_tpl = set(tpl_pg.font_summary.get("families") or [])
    if f_live or f_tpl:
        score += 0.08 * (len(f_live & f_tpl) / max(1, len(f_live | f_tpl)))
    elif same_category:
        score += 0.08

    d_live = int(live_pg.vector_summary.get("drawingCount") or 0)
    d_tpl = int(tpl_pg.vector_summary.get("drawingCount") or 0)
    if (d_live == 0 and d_tpl == 0) or (d_live > 0 and d_tpl > 0):
        score += 0.07

    if int(live_pg.font_summary.get("missingToUnicodeCount") or 0) > int(tpl_pg.font_summary.get("missingToUnicodeCount") or 0):
        flags.append("cmap_or_font_encoding_degraded")

    if float(live_pg.visual_signals.get("uncoveredInkRatio") or 0.0) >= 0.20:
        flags.append("unknown_new_visual_region")

    return min(1.0, score), flags


def match_document_to_profile(
    live_profile: DocumentProfile,
    template_profile: DocumentProfile,
    *,
    match_threshold: float = 0.72,
    unmatched_floor: float = 0.48,
) -> TemplateMatchResult:
    """Match a live document profile against a reference template prior with strict drift detection.

    Uses a dummy-augmented Hungarian assignment `(n_live, n_tpl + n_live)` so unmatched or
    foreign pages cleanly stay `template_page_no=None` instead of forcing semantically wrong
    pairings merely to minimize global assignment cost (Section 6.3).
    NEVER authorizes skipping target-side visual prescreening (`visual_check_required_on_target=True`).
    """
    doc_flags: list[str] = []
    delta = live_profile.page_count - template_profile.page_count
    if delta > 0:
        doc_flags.append(f"pages_inserted:+{delta}")
    elif delta < 0:
        doc_flags.append(f"pages_deleted:{delta}")
    if live_profile.product_type != template_profile.product_type:
        doc_flags.append(f"product_type_mismatch:{template_profile.product_type}->{live_profile.product_type}")

    n_live = len(live_profile.pages)
    n_tpl = len(template_profile.pages)
    pair_sim: dict[tuple[int, int], tuple[float, list[str]]] = {}
    assigned_tpl_idx: dict[int, int] = {}

    if n_live > 0 and n_tpl > 0:
        from scipy.optimize import linear_sum_assignment

        # Augment with `n_live` explicit unmatched dummy columns at fixed threshold cost `-unmatched_floor`.
        # Any live page whose best match scores below `unmatched_floor` cleanly maps to its dummy slot!
        cost_mat = np.full((n_live, n_tpl + n_live), 1e6, dtype=np.float64)
        for i in range(n_live):
            cost_mat[i, n_tpl + i] = -float(unmatched_floor)

        for i, live_pg in enumerate(live_profile.pages):
            for j, tpl_pg in enumerate(template_profile.pages):
                sim, flg = _page_structural_similarity(live_pg, tpl_pg)
                pair_sim[(i, j)] = (sim, flg)
                # Exact content fingerprint tie-break (distinguishes identical static 600 DPI clause pages!)
                exact_fp_bonus = (
                    0.12
                    if (
                        live_pg.page_content_fingerprint
                        and live_pg.page_content_fingerprint == tpl_pg.page_content_fingerprint
                    )
                    else 0.0
                )
                # Gentle positional affinity favors preserving index order among otherwise identical pages
                pos_dist = abs(live_pg.page_no - tpl_pg.page_no) / float(max(n_live, n_tpl, 1))
                pos_bonus = 0.06 * max(0.0, 1.0 - pos_dist)

                # Allow degraded same-index match ONLY when product type aligns AND native->raster degradation occurred
                is_valid_degraded_same_index = (
                    tpl_pg.page_no == live_pg.page_no
                    and live_profile.product_type == template_profile.product_type
                    and "native_text_degraded_or_rasterized" in flg
                    and "geometry_or_rotation_drift" not in flg
                    and sim >= 0.20
                )
                eff_score = sim + exact_fp_bonus + pos_bonus
                if is_valid_degraded_same_index:
                    eff_score = max(eff_score, unmatched_floor + 0.02)
                cost_mat[i, j] = -eff_score

        row_ind, col_ind = linear_sum_assignment(cost_mat)
        for r_i, c_j in zip(row_ind, col_ind):
            if int(c_j) < n_tpl:
                assigned_tpl_idx[int(r_i)] = int(c_j)

    page_signals: list[PageDriftSignal] = []
    prev_tpl_page = 0
    reordered = False
    matched_tpl_pages: set[int] = set()

    for i, live_pg in enumerate(live_profile.pages):
        j = assigned_tpl_idx.get(i)
        if j is not None:
            tpl_pg = template_profile.pages[j]
            raw_sim, best_flags = pair_sim[(i, j)]
            best_flags = list(best_flags)
            is_valid_degraded_same = (
                tpl_pg.page_no == live_pg.page_no
                and live_profile.product_type == template_profile.product_type
                and "native_text_degraded_or_rasterized" in best_flags
                and "geometry_or_rotation_drift" not in best_flags
                and raw_sim >= 0.20
            )
            if raw_sim >= unmatched_floor or is_valid_degraded_same:
                matched_tpl_pages.add(tpl_pg.page_no)
                if tpl_pg.page_no < prev_tpl_page:
                    reordered = True
                    best_flags.append("page_reordered")
                elif tpl_pg.page_no != live_pg.page_no:
                    best_flags.append("page_index_shifted")
                prev_tpl_page = max(prev_tpl_page, tpl_pg.page_no)
                pg_fallback = bool(
                    raw_sim < match_threshold
                    or "native_text_degraded_or_rasterized" in best_flags
                    or "cmap_or_font_encoding_degraded" in best_flags
                    or "unknown_new_visual_region" in best_flags
                )
                page_signals.append(
                    PageDriftSignal(
                        live_page_no=live_pg.page_no,
                        template_page_no=tpl_pg.page_no,
                        similarity=raw_sim,
                        drift_flags=tuple(dict.fromkeys(best_flags)),
                        fallback_to_dynamic=pg_fallback,
                    )
                )
                continue
        page_signals.append(
            PageDriftSignal(
                live_page_no=live_pg.page_no,
                template_page_no=None,
                similarity=0.0,
                drift_flags=("unmatched_new_or_unknown_page",),
                fallback_to_dynamic=True,
            )
        )

    if reordered:
        doc_flags.append("page_order_reordered")
    missing_tpl_pages = [p.page_no for p in template_profile.pages if p.page_no not in matched_tpl_pages]
    if missing_tpl_pages:
        doc_flags.append(f"unmatched_template_pages:{len(missing_tpl_pages)}")

    avg_sim = sum(s.similarity for s in page_signals) / max(1, len(page_signals))
    any_critical_drift = any(
        "native_text_degraded_or_rasterized" in s.drift_flags or "cmap_or_font_encoding_degraded" in s.drift_flags
        for s in page_signals
    )
    unmatched_pages = sum(1 for s in page_signals if s.template_page_no is None)

    if (
        avg_sim < match_threshold
        or unmatched_pages > max(1, int(live_profile.page_count * 0.25))
        or (live_profile.product_type != template_profile.product_type and avg_sim < 0.85)
    ):
        status = "MISMATCH_FALLBACK_DYNAMIC"
        fallback = True
        rationale = f"模板平均结构相似度 {avg_sim:.2f} 低于阈值 {match_threshold:.2f}、产品类型不匹配或存在大量未匹配页（{unmatched_pages} 页），自动回退至通用动态核验路径"
    elif doc_flags or any_critical_drift or any(s.fallback_to_dynamic for s in page_signals):
        status = "DRIFT_DETECTED"
        fallback = False
        rationale = f"模板整体匹配（相似度 {avg_sim:.2f}），但存在局部漂移或文本健康度下降，漂移页自动回退至动态核验并保持目标文档视觉检查"
    else:
        status = "MATCHED"
        fallback = False
        rationale = f"模板结构匹配（相似度 {avg_sim:.2f}），允许采用画像路径先验；仍对源/目标文档独立执行健康检查与视觉预筛"

    return TemplateMatchResult(
        template_id=template_profile.template_id,
        template_version=template_profile.template_version,
        match_status=status,
        match_score=avg_sim,
        fallback_to_dynamic=fallback,
        visual_check_required_on_target=True,
        page_count_delta=delta,
        document_drift_flags=tuple(dict.fromkeys(doc_flags)),
        page_signals=page_signals,
        rationale=rationale,
    )


def render_profile_route_report_html(profile: DocumentProfile) -> str:
    """Render a self-contained, zero-CDN, DESIGN.md-aligned visual wireframe route report (ZERO PII)."""
    route_colors = {
        "L1_NATIVE": ("#0F766E", "#CCFBF1"),
        "L1_VISUAL": ("#1D4ED8", "#DBEAFE"),
        "L2_OCR": ("#B45309", "#FEF3C7"),
        "L3_VL_CANDIDATE": ("#D2042D", "#FFE4E6"),
        "MANUAL_REVIEW": ("#6D28D9", "#EDE9FE"),
    }

    page_cards: list[str] = []
    for pg in profile.pages:
        svg_w = 220.0
        scale = svg_w / max(1.0, pg.width_pt)
        svg_h = max(120.0, pg.height_pt * scale)
        rects_svg: list[str] = []
        for r in pg.regions:
            stroke, fill = route_colors.get(r.recommended_route, ("#52525B", "#F4F4F5"))
            x0, y0, x1, y1 = r.bbox_pdf
            rx, ry = x0 * scale, y0 * scale
            rw, rh = max(2.0, (x1 - x0) * scale), max(2.0, (y1 - y0) * scale)
            title = html.escape(f"{r.region_id} | {r.region_type} | {r.recommended_route} ({r.business_risk_level})")
            rects_svg.append(
                f'<rect x="{rx:.1f}" y="{ry:.1f}" width="{rw:.1f}" height="{rh:.1f}" '
                f'fill="{fill}" fill-opacity="0.45" stroke="{stroke}" stroke-width="1.2">'
                f"<title>{title}</title></rect>"
            )
        tags_str = ", ".join(pg.public_section_tags) if pg.public_section_tags else "—"
        page_cards.append(
            f"""
            <div class="page-card">
              <div class="page-head">
                <strong>第 {pg.page_no} 页</strong>
                <span class="badge">{html.escape(pg.page_category)}</span>
                <span class="badge route-{html.escape(pg.recommended_page_route)}">{html.escape(pg.recommended_page_route)}</span>
              </div>
              <div class="page-body">
                <svg width="{svg_w:.0f}" height="{svg_h:.0f}" viewBox="0 0 {svg_w:.0f} {svg_h:.0f}" class="wireframe">
                  <rect x="0" y="0" width="{svg_w:.0f}" height="{svg_h:.0f}" fill="#FFFFFF" stroke="#D4D4D8" stroke-width="1"/>
                  {''.join(rects_svg)}
                </svg>
                <div class="meta-col">
                  <div>尺寸：{pg.width_pt:.0f}×{pg.height_pt:.0f} pt · 旋转 {pg.rotation}°</div>
                  <div>文本健康度：{pg.text_layer_health['score']:.2f}（{html.escape(str(pg.text_layer_health['grade']))}）· {pg.text_layer_health['charCount']} 字</div>
                  <div>表格：{pg.table_summary['tableCount']} · XObject 图像：{pg.xobject_summary['imageCount']}（安全直提 {pg.xobject_summary['safeDirectExtractCount']}）</div>
                  <div>红章：{pg.visual_signals['redSealCount']} · 矢量遮挡：{pg.visual_signals.get('occludedTextCount', 0)}</div>
                  <div>结构标签：{html.escape(tags_str)}</div>
                  <div>耗时：{pg.profiling_timings_ms['totalMs']:.1f} ms（提取 {pg.profiling_timings_ms['extractMs']:.1f} / 表格 {pg.profiling_timings_ms['tableMs']:.1f} / 渲染 {pg.profiling_timings_ms['renderMs']:.1f}）</div>
                </div>
              </div>
            </div>
            """
        )

    region_rows: list[str] = []
    for pg in profile.pages:
        for r in pg.regions:
            region_rows.append(
                f"<tr>"
                f"<td class='mono'>{html.escape(r.region_id)}</td>"
                f"<td>P{r.page_no}</td>"
                f"<td>{html.escape(r.region_type)}</td>"
                f"<td class='mono'>{html.escape(str(_round_bbox(r.bbox_pdf)))}</td>"
                f"<td>{r.text_health_score:.2f}</td>"
                f"<td>{html.escape(r.business_risk_level)}</td>"
                f"<td><span class='badge route-{html.escape(r.recommended_route)}'>{html.escape(r.recommended_route)}</span></td>"
                f"<td>{html.escape(r.fallback_route)}</td>"
                f"<td>{html.escape(', '.join(r.route_reasons))}</td>"
                f"</tr>"
            )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<title>IntelliDiff 基准文档画像与路由报告 · {html.escape(profile.template_id)}</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif; margin: 0; padding: 24px; background: #F8F9FA; color: #18181B; font-size: 13px; }}
  h1, h2 {{ margin: 0 0 12px; font-weight: 600; }}
  h1 {{ font-size: 18px; border-left: 3px solid #D2042D; padding-left: 10px; }}
  h2 {{ font-size: 15px; margin-top: 24px; border-bottom: 1px solid #E4E4E7; padding-bottom: 6px; }}
  .kpi-grid {{ display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); border: 1px solid #E4E4E7; background: #FFFFFF; margin-bottom: 18px; }}
  .kpi-cell {{ padding: 12px 14px; border-right: 1px solid #E4E4E7; }}
  .kpi-cell:last-child {{ border-right: none; }}
  .kpi-label {{ font-size: 12px; color: #71717A; margin-bottom: 4px; }}
  .kpi-val {{ font-size: 16px; font-weight: 600; font-variant-numeric: tabular-nums; }}
  .notice {{ background: #FFF1F2; border: 1px solid #FECDD3; color: #9F1239; padding: 10px 12px; margin-bottom: 16px; font-size: 12px; }}
  .pages-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(460px, 1fr)); gap: 14px; }}
  .page-card {{ background: #FFFFFF; border: 1px solid #E4E4E7; padding: 12px; }}
  .page-head {{ display: flex; gap: 8px; align-items: center; margin-bottom: 10px; border-bottom: 1px solid #F4F4F5; padding-bottom: 6px; }}
  .page-body {{ display: flex; gap: 12px; align-items: flex-start; }}
  .wireframe {{ flex-shrink: 0; background: #FFFFFF; }}
  .meta-col {{ display: flex; flex-direction: column; gap: 5px; font-size: 12px; color: #3F3F46; }}
  .badge {{ display: inline-block; padding: 2px 6px; border-radius: 2px; font-size: 12px; font-weight: 500; background: #F4F4F5; color: #27272A; }}
  .route-L1_NATIVE {{ background: #CCFBF1; color: #0F766E; }}
  .route-L1_VISUAL {{ background: #DBEAFE; color: #1D4ED8; }}
  .route-L2_OCR {{ background: #FEF3C7; color: #B45309; }}
  .route-L3_VL_CANDIDATE {{ background: #FFE4E6; color: #D2042D; }}
  .route-MANUAL_REVIEW {{ background: #EDE9FE; color: #6D28D9; }}
  table {{ width: 100%; border-collapse: collapse; background: #FFFFFF; border: 1px solid #E4E4E7; font-size: 12px; }}
  th, td {{ padding: 8px 10px; border-bottom: 1px solid #E4E4E7; text-align: left; vertical-align: top; }}
  th {{ background: #FAFAFA; font-weight: 600; color: #3F3F46; }}
  .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }}
</style>
</head>
<body>
  <h1>瑞智核芯 · 智核比对（IntelliDiff）基准文档画像与区域路由矩阵</h1>
  <div class="notice">
    脱敏与隐私声明：本报告仅包含确定性几何/字体/表格/视觉结构画像与识别路径先验，不包含任何客户正文、保单动态字段值或原始页面截图；模板画像仅作路径先验，实测核验严禁跳过目标文档检查。
  </div>
  <div class="kpi-grid">
    <div class="kpi-cell"><div class="kpi-label">模板 ID / 角色</div><div class="kpi-val mono">{html.escape(profile.template_id)}</div><div class="kpi-label">{html.escape(profile.baseline_role)} · {html.escape(profile.product_type)}</div></div>
    <div class="kpi-cell"><div class="kpi-label">文档 SHA-256（前16位）</div><div class="kpi-val mono">{html.escape(profile.document_sha256[:16])}</div><div class="kpi-label">{profile.page_count} 页 · {profile.file_size_bytes / 1024:.1f} KB · {html.escape(profile.integrity_status)}</div></div>
    <div class="kpi-cell"><div class="kpi-label">文本层健康度</div><div class="kpi-val">{profile.document_text_health_score:.2f}</div><div class="kpi-label">缺失 ToUnicode: {profile.font_inventory_summary['totalMissingToUnicode']} · 跨页续表: {profile.table_inventory_summary['crossPageTablePairs']}</div></div>
    <div class="kpi-cell"><div class="kpi-label">L1 / L2 / L3 区域分布</div><div class="kpi-val">{profile.route_distribution.get('L1_NATIVE',0)+profile.route_distribution.get('L1_VISUAL',0)} / {profile.route_distribution.get('L2_OCR',0)} / {profile.route_distribution.get('L3_VL_CANDIDATE',0)}</div><div class="kpi-label">人工复核区域: {profile.route_distribution.get('MANUAL_REVIEW',0)}</div></div>
    <div class="kpi-cell"><div class="kpi-label">模板复用潜力 / 剖析耗时</div><div class="kpi-val">{html.escape(str(profile.template_reuse_potential['grade']))} ({profile.template_reuse_potential['score']:.2f})</div><div class="kpi-label">总耗时 {profile.resource_difficulty_profile['totalProfilingMs']:.0f} ms</div></div>
  </div>
  <h2>一、逐页结构与区域识别路径线框图</h2>
  <div class="pages-grid">{''.join(page_cards)}</div>
  <h2>二、区域级 L1 / L2 / L3 推荐路由明细矩阵</h2>
  <table>
    <thead><tr><th>区域 ID</th><th>页码</th><th>区域类型</th><th>PDF 坐标框</th><th>文本健康度</th><th>业务风险</th><th>推荐路径</th><th>回退路径</th><th>路由依据</th></tr></thead>
    <tbody>{''.join(region_rows)}</tbody>
  </table>
</body>
</html>
"""


class DocumentProfileStore:
    """File-backed versioned store for sanitized DocumentProfiles with safe path validation."""

    _SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,80}$")

    def __init__(self, base_dir: str | Path) -> None:
        self._dir = Path(base_dir)
        self._dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self._dir, 0o700)
        except OSError:
            pass

    @property
    def base_dir(self) -> Path:
        return self._dir

    def _profile_path(self, template_id: str, template_version: str = "1.0.0") -> Path:
        tid = template_id.strip()
        ver = template_version.strip() or "1.0.0"
        if not self._SAFE_ID_RE.match(tid) or not self._SAFE_ID_RE.match(ver):
            raise ValueError("非法的 templateId 或 templateVersion 格式")
        candidate = (self._dir / f"{tid}__{ver}.profile.json").resolve()
        if candidate.parent != self._dir.resolve():
            raise ValueError("非法路径遍历")
        return candidate

    def save(self, profile: DocumentProfile) -> Path:
        target = self._profile_path(profile.template_id, profile.template_version)
        payload = json.dumps(profile.to_dict(), ensure_ascii=False, indent=2)
        tmp = target.with_suffix(".tmp")
        tmp.write_text(payload, encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, target)
        return target

    def list_profiles(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for path in sorted(self._dir.glob("*.profile.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                items.append(
                    {
                        "templateId": data.get("templateId"),
                        "templateVersion": data.get("templateVersion"),
                        "baselineRole": data.get("baselineRole"),
                        "productType": data.get("productType"),
                        "documentSha256": str(data.get("documentSha256") or "")[:16],
                        "pageCount": data.get("pageCount"),
                        "documentTextHealthScore": data.get("documentTextHealthScore"),
                        "routeDistribution": data.get("routeDistribution") or {},
                        "reviewStatus": data.get("reviewStatus") or "DRAFT",
                        "generatedAt": data.get("generatedAt"),
                    }
                )
            except Exception:
                continue
        return items

    def load_dict(self, template_id: str, template_version: str = "1.0.0") -> dict[str, Any] | None:
        target = self._profile_path(template_id, template_version)
        if not target.is_file():
            return None
        return json.loads(target.read_text(encoding="utf-8"))

    def update_review_status(
        self,
        template_id: str,
        template_version: str,
        *,
        review_status: str,
        reviewer: str,
        note: str = "",
        region_route_overrides: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        if review_status not in {"DRAFT", "REVIEWED", "APPROVED", "SUPERSEDED"}:
            raise ValueError("reviewStatus 必须为 DRAFT / REVIEWED / APPROVED / SUPERSEDED")
        data = self.load_dict(template_id, template_version)
        if data is None:
            raise FileNotFoundError(f"未找到文档画像：{template_id}@{template_version}")
        data["reviewStatus"] = review_status
        data["reviewedBy"] = reviewer
        data["reviewedAt"] = _utc_now_iso()
        if note.strip():
            data["reviewNote"] = note.strip()[:500]
        allowed_routes = {"L1_NATIVE", "L1_VISUAL", "L2_OCR", "L3_VL_CANDIDATE", "MANUAL_REVIEW"}
        if region_route_overrides:
            route_counter: Counter[str] = Counter()
            for pg in data.get("pages") or []:
                pg_counter: Counter[str] = Counter()
                for reg in pg.get("regions") or []:
                    rid = str(reg.get("regionId") or "")
                    if rid in region_route_overrides:
                        new_route = str(region_route_overrides[rid]).strip()
                        if new_route not in allowed_routes:
                            raise ValueError(f"非法路由目标：{new_route}")
                        reg["recommendedRoute"] = new_route
                        reg["generationBasis"] = "HUMAN_REVIEWED_OVERRIDE"
                    pg_counter[str(reg.get("recommendedRoute") or "L1_NATIVE")] += 1
                pg["routeDistribution"] = dict(pg_counter)
                route_counter.update(pg_counter)
            data["routeDistribution"] = dict(route_counter)
        target = self._profile_path(template_id, template_version)
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, target)
        return data

"""Multi-Tier L0-L5 Cost-Aware Engine Router & Real Page-Aligned Left/Right Planner (P0-2 & P0-3).

Hierarchy:
- L0_CACHE_REUSE: Exact content-addressed evidence reuse (SHA-256 + full cache identity).
- L1_DETERMINISTIC_ENGINE: Native PyMuPDF vector text/table engine (zero remote cost).
- L2_LOCAL_OCR: Local RapidOCR / PP-OCRv4 (already high-confidence, no conflict).
- L3_REMOTE_PP_OCRV5: Remote lightweight `/ocr` (scanned text, CMap anomalies, low-conf OCR, numeric check).
- L4_REMOTE_PADDLE_VL: Remote `vl` `/layout-parsing` (complex/merged/uncertain tables, multi-column layout).
- L5_MANUAL_REVIEW: Safe Fail-Closed human review degradation when profile mismatches, budget is
  exhausted, cropping is unsafe, or remote service is unavailable.

Strict invariants:
- NEVER mutates deterministic verdicts, diffs, or coreChecks.
- NEVER automatically switches remote model profile between `lightweight` and `vl`.
- NEVER unconditionally escalates ordinary OCR tasks to VL.
- NEVER assumes `oldPage == newPage` when `pageMatches` or diffs show insertion, deletion, shift, or reorder.
- NEVER skips critical numeric/amount/decimal/sign/percentage/date/clause regions due to visual similarity.
- Explicitly labels cost estimation uncertainty (`conservative_prior` vs `low_sample` vs `calibrated`);
  never fabricates universal P50/P95 from 2 observed samples.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from app.services.document_ai.profiler import DocumentProfile, TemplateMatchResult
from app.services.document_ai.protocol import DocumentAIMode, DocumentAIProfile
from app.services.document_ai.roi_renderer import (
    DEFAULT_PAGE_HEIGHT_PT,
    DEFAULT_PAGE_WIDTH_PT,
    RoiCandidate,
    RoiPlan,
    build_comparable_roi_pair,
    extract_roi_candidates_from_result,
    extract_roi_candidates_from_visual_diff,
    plan_page_rois,
)
from app.services.document_ai.strategy.insurance_domain import (
    INSURANCE_CRITICAL_KEYWORDS_RE,
    has_sensitive_numeric_or_clause_signal,
)
from app.services.document_ai.visual_prescreen import VisualPrescreenPageResult

_REPLACEMENT_CHAR_RE = re.compile(r"[\ufffd\x00-\x08\x0b\x0c\x0e-\x1f]")
_PUA_RE = re.compile(r"[\ue000-\uf8ff]")


class VerificationTier(str, Enum):
    L0_CACHE_REUSE = "L0_CACHE_REUSE"
    L1_DETERMINISTIC_ENGINE = "L1_DETERMINISTIC_ENGINE"
    L2_LOCAL_OCR = "L2_LOCAL_OCR"
    L3_REMOTE_PP_OCRV5 = "L3_REMOTE_PP_OCRV5"
    L4_REMOTE_PADDLE_VL = "L4_REMOTE_PADDLE_VL"
    L5_MANUAL_REVIEW = "L5_MANUAL_REVIEW"


# Explicit 1:1 mapping between Business Routing Tiers (L1/L2/L3/MANUAL_REVIEW in specs & profiler)
# and Internal Technical Execution Tiers (`VerificationTier` L0-L5 in router_v2.py):
BUSINESS_TO_INTERNAL_TIER_MAP: dict[str, tuple[str, ...]] = {
    "L0_CACHE": (VerificationTier.L0_CACHE_REUSE.value,),
    "L1_NATIVE_OR_VISUAL": (VerificationTier.L1_DETERMINISTIC_ENGINE.value, VerificationTier.L2_LOCAL_OCR.value),
    "L2_OCR": (VerificationTier.L3_REMOTE_PP_OCRV5.value,),
    "L3_VL_CANDIDATE": (VerificationTier.L4_REMOTE_PADDLE_VL.value,),
    "MANUAL_REVIEW": (VerificationTier.L5_MANUAL_REVIEW.value,),
}

INTERNAL_TO_BUSINESS_TIER_MAP: dict[str, str] = {
    VerificationTier.L0_CACHE_REUSE.value: "L0_CACHE",
    VerificationTier.L1_DETERMINISTIC_ENGINE.value: "L1_DETERMINISTIC",
    VerificationTier.L2_LOCAL_OCR.value: "L1_LOCAL_OCR",
    VerificationTier.L3_REMOTE_PP_OCRV5.value: "L2_OCR",
    VerificationTier.L4_REMOTE_PADDLE_VL.value: "L3_VL",
    VerificationTier.L5_MANUAL_REVIEW.value: "MANUAL_REVIEW",
}


@dataclass(frozen=True)
class CostEstimate:
    """Conservative, uncertainty-aware cost estimate for a planned recognition unit."""

    profile: str
    scope: str
    estimated_ms_low: float
    estimated_ms_mid: float
    estimated_ms_high: float
    estimation_confidence: str  # conservative_prior | low_sample | calibrated
    sample_count: int = 0
    uncertainty_note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile": self.profile,
            "scope": self.scope,
            "estimatedMsLow": round(self.estimated_ms_low, 1),
            "estimatedMsMid": round(self.estimated_ms_mid, 1),
            "estimatedMsHigh": round(self.estimated_ms_high, 1),
            "estimationConfidence": self.estimation_confidence,
            "sampleCount": self.sample_count,
            "uncertaintyNote": self.uncertainty_note,
        }


# Conservative prior ranges (ms) reflecting pure-CPU offline hosting.
# Real intranet samples observed on 10.154.0.54 (8C16G, no swap, single-threaded VL dynamic graph):
#   - 512x256 single-line VL image: 52,120 ms
#   - 1524x1368 complex document VL image: ~1,560,000 ms (26 min)
# Those 2 observations prove high variance by visual complexity and are NOT universal P50/P95.
_CONSERVATIVE_PRIORS_MS: dict[tuple[str, str], tuple[float, float, float]] = {
    ("lightweight", "roi"): (1_500.0, 4_000.0, 12_000.0),
    ("lightweight", "full_page"): (3_000.0, 8_000.0, 25_000.0),
    ("vl", "roi"): (30_000.0, 90_000.0, 300_000.0),
    ("vl", "full_page"): (120_000.0, 480_000.0, 1_800_000.0),
}


def estimate_unit_cost(
    *,
    profile: DocumentAIProfile,
    is_full_page: bool,
    area_ratio: float = 1.0,
    historical_samples_ms: list[float] | None = None,
) -> CostEstimate:
    scope = "full_page" if is_full_page else "roi"
    lo, mid, hi = _CONSERVATIVE_PRIORS_MS[(profile.value, scope)]
    if not is_full_page:
        scale = max(0.35, min(1.0, float(area_ratio) ** 0.5))
        lo *= scale
        mid *= scale
        hi *= scale

    samples = [float(x) for x in (historical_samples_ms or []) if float(x) > 0]
    n = len(samples)
    if n == 0:
        return CostEstimate(
            profile=profile.value,
            scope=scope,
            estimated_ms_low=lo,
            estimated_ms_mid=mid,
            estimated_ms_high=hi,
            estimation_confidence="conservative_prior",
            sample_count=0,
            uncertainty_note="暂无本环境实测样本，采用保守区间估算（非真实 P50/P95）",
        )
    samples_sorted = sorted(samples)
    obs_med = samples_sorted[n // 2]
    if n < 5:
        # Blend prior with limited samples and keep uncertainty explicit
        w = n / 6.0
        blended_mid = (1.0 - w) * mid + w * obs_med
        return CostEstimate(
            profile=profile.value,
            scope=scope,
            estimated_ms_low=min(lo, samples_sorted[0]),
            estimated_ms_mid=blended_mid,
            estimated_ms_high=max(hi, samples_sorted[-1]),
            estimation_confidence="low_sample",
            sample_count=n,
            uncertainty_note=f"仅积累 {n} 条样本（<5），耗时预测存在显著不确定性，不作为 P50/P95 结论",
        )
    p25 = samples_sorted[max(0, int(n * 0.25))]
    p90 = samples_sorted[min(n - 1, int(n * 0.90))]
    return CostEstimate(
        profile=profile.value,
        scope=scope,
        estimated_ms_low=p25,
        estimated_ms_mid=obs_med,
        estimated_ms_high=p90,
        estimation_confidence="calibrated",
        sample_count=n,
        uncertainty_note=f"基于最近 {n} 条实测样本区间估计",
    )


@dataclass(frozen=True)
class AlignedPagePair:
    old_page: int | None
    new_page: int | None
    alignment_type: str  # matched | shifted | reordered | inserted | deleted | cross_page
    confidence: float | None = None
    source: str = "pageMatches"

    def to_dict(self) -> dict[str, Any]:
        return {
            "oldPage": self.old_page,
            "newPage": self.new_page,
            "alignmentType": self.alignment_type,
            "confidence": self.confidence,
            "source": self.source,
        }


def extract_page_alignments(result_json: dict[str, Any]) -> list[AlignedPagePair]:
    """Extract true page alignment pairs from deterministic result_json.

    Handles 1:1, 1:N, N:1, inserted pages (`oldPage=None`), deleted pages (`newPage=None`),
    shifted pages (`oldPage != newPage`), and reordered pages.
    """
    pairs: list[AlignedPagePair] = []
    seen: set[tuple[int | None, int | None]] = set()

    raw_matches = (
        result_json.get("pageMatches")
        or result_json.get("pageAlignments")
        or (result_json.get("summary") or {}).get("pageMatches")
        or []
    )
    if isinstance(raw_matches, list) and raw_matches:
        prev_new = 0
        for item in raw_matches:
            if not isinstance(item, dict):
                continue
            old_list = item.get("oldPages")
            new_list = item.get("newPages")
            if isinstance(old_list, list) or isinstance(new_list, list):
                o_pages = [int(p) for p in (old_list or []) if int(p) > 0]
                n_pages = [int(p) for p in (new_list or []) if int(p) > 0]
                if not o_pages and n_pages:
                    for np in n_pages:
                        key = (None, np)
                        if key not in seen:
                            seen.add(key)
                            pairs.append(AlignedPagePair(None, np, "inserted", item.get("score")))
                elif o_pages and not n_pages:
                    for op in o_pages:
                        key = (op, None)
                        if key not in seen:
                            seen.add(key)
                            pairs.append(AlignedPagePair(op, None, "deleted", item.get("score")))
                else:
                    align_kind = "cross_page" if (len(o_pages) > 1 or len(n_pages) > 1) else "matched"
                    for op in o_pages:
                        for np in n_pages:
                            key = (op, np)
                            if key not in seen:
                                seen.add(key)
                                ak = align_kind
                                if ak == "matched" and op != np:
                                    ak = "reordered" if np < prev_new else "shifted"
                                prev_new = max(prev_new, np)
                                pairs.append(AlignedPagePair(op, np, ak, item.get("score")))
                continue

            op_raw = item.get("oldPage")
            np_raw = item.get("newPage")
            op = int(op_raw) if op_raw is not None and int(op_raw) > 0 else None
            np = int(np_raw) if np_raw is not None and int(np_raw) > 0 else None
            if op is None and np is None:
                continue
            key = (op, np)
            if key in seen:
                continue
            seen.add(key)
            if op is None:
                ak = "inserted"
            elif np is None:
                ak = "deleted"
            elif op == np:
                ak = "matched"
            else:
                ak = "reordered" if np < prev_new else "shifted"
            if np is not None:
                prev_new = max(prev_new, np)
            pairs.append(AlignedPagePair(op, np, ak, item.get("score")))

    # Supplement from diffs (`oldPage`, `newPage`) when explicit `pageMatches` is absent or incomplete
    if not pairs:
        for diff in result_json.get("diffs") or []:
            if not isinstance(diff, dict):
                continue
            op_raw = diff.get("oldPage")
            np_raw = diff.get("newPage")
            op = int(op_raw) if op_raw is not None and int(op_raw) > 0 else None
            np = int(np_raw) if np_raw is not None and int(np_raw) > 0 else None
            if op is None and np is None:
                continue
            key = (op, np)
            if key in seen:
                continue
            seen.add(key)
            if op is None:
                ak = "inserted"
            elif np is None:
                ak = "deleted"
            elif op == np:
                ak = "matched"
            else:
                ak = "shifted"
            pairs.append(AlignedPagePair(op, np, ak, None, source="diffs_inferred"))

    # Also capture any uninspectedRegions whose page is NOT already represented in `pageMatches`/`diffs`
    covered_old = {p.old_page for p in pairs if p.old_page is not None}
    covered_new = {p.new_page for p in pairs if p.new_page is not None}
    summary = result_json.get("summary") if isinstance(result_json.get("summary"), dict) else {}
    coverage = summary.get("coverage") if isinstance(summary.get("coverage"), dict) else {}
    for reg in coverage.get("uninspectedRegions") or []:
        if not isinstance(reg, dict):
            continue
        op_raw = reg.get("oldPage")
        np_raw = reg.get("newPage")
        p_raw = reg.get("page") or reg.get("pageNumber")
        reg_side = str(reg.get("side") or "").strip().lower()
        op = int(op_raw) if op_raw is not None and int(op_raw) > 0 else (int(p_raw) if p_raw and reg_side in {"", "old", "both"} else None)
        np = int(np_raw) if np_raw is not None and int(np_raw) > 0 else (int(p_raw) if p_raw and reg_side in {"", "new", "both"} else None)
        if op is None and np is None:
            continue
        # Do NOT create a duplicate fake inserted/deleted pair if the page is already aligned
        if (op is None or op in covered_old) and (np is None or np in covered_new):
            continue
        key = (op, np)
        if key not in seen:
            seen.add(key)
            if op is not None:
                covered_old.add(op)
            if np is not None:
                covered_new.add(np)
            ak = "inserted" if op is None else ("deleted" if np is None else ("matched" if op == np else "shifted"))
            pairs.append(AlignedPagePair(op, np, ak, None, source="uninspected_region"))

    if not pairs:
        for pg in result_json.get("pages") or []:
            if not isinstance(pg, dict):
                continue
            pno = int(pg.get("pageNumber") or pg.get("pageNo") or 0)
            if pno <= 0:
                continue
            key = (pno, pno)
            if key not in seen:
                seen.add(key)
                pairs.append(AlignedPagePair(pno, pno, "matched", None, source="pages_fallback"))

    return pairs


@dataclass(frozen=True)
class SideEvidenceProfile:
    side: str
    page_no: int
    native_quality: float  # 0.0 .. 1.0
    difficulty_score: float  # 0.0 .. 100.0
    has_explicit_native_evidence: bool
    has_cmap_anomaly: bool
    is_scanned_or_low_ocr: bool
    has_complex_table_or_layout: bool
    has_uninspected_region: bool
    has_critical_numeric_or_core_diff: bool
    ideal_tier: VerificationTier
    reasons: tuple[str, ...] = ()

    @property
    def is_clean_native(self) -> bool:
        # AUD-V2-02 Fail-Closed: NEVER trust a side as clean native unless positive page-level
        # native evidence was explicitly observed (`has_explicit_native_evidence == True`).
        return (
            self.has_explicit_native_evidence
            and self.native_quality >= 0.85
            and not self.has_cmap_anomaly
            and not self.is_scanned_or_low_ocr
            and not self.has_uninspected_region
            and not self.has_complex_table_or_layout
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "side": self.side,
            "pageNo": self.page_no,
            "nativeQuality": round(self.native_quality, 4),
            "difficultyScore": round(self.difficulty_score, 2),
            "hasExplicitNativeEvidence": self.has_explicit_native_evidence,
            "isCleanNative": self.is_clean_native,
            "hasCmapAnomaly": self.has_cmap_anomaly,
            "isScannedOrLowOcr": self.is_scanned_or_low_ocr,
            "hasComplexTableOrLayout": self.has_complex_table_or_layout,
            "hasUninspectedRegion": self.has_uninspected_region,
            "hasCriticalNumericOrCoreDiff": self.has_critical_numeric_or_core_diff,
            "idealTier": self.ideal_tier.value,
            "reasons": list(self.reasons),
        }


def _find_page_meta(result_json: dict[str, Any], side: str, page_no: int) -> dict[str, Any]:
    for key in (f"{side}Pages", "pages"):
        plist = result_json.get(key)
        if isinstance(plist, list):
            for pg in plist:
                if isinstance(pg, dict) and int(pg.get("pageNumber") or pg.get("pageNo") or 0) == int(page_no):
                    return pg
    return {}


def assess_side_evidence(
    result_json: dict[str, Any],
    *,
    side: str,
    page_no: int,
    low_ocr_conf_threshold: float = 0.82,
) -> SideEvidenceProfile:
    """Assess deterministic evidence quality & difficulty independently for one `(side, page_no)`."""
    page_meta = _find_page_meta(result_json, side, page_no)
    reasons: list[str] = []
    score = 0.0

    # 1. Native text quality (AUD-V2-02: require explicit positive evidence to claim clean native!)
    native_quality = 0.0
    has_explicit_native_evidence = False
    if page_meta:
        if not bool(page_meta.get("textExtractable", True)):
            native_quality = 0.0
            reasons.append("non_extractable_native_text")
        else:
            txt = str(page_meta.get("text") or page_meta.get("rawText") or "")
            char_count = int(page_meta.get("charCount") or len(txt))
            if char_count > 0 or bool(page_meta.get("nativeVerified")):
                has_explicit_native_evidence = True
                native_quality = 1.0
            else:
                native_quality = 0.5
                reasons.append("unverified_empty_page_meta")
            if page_meta.get("garbledNativeText"):
                native_quality -= 0.75
                reasons.append("garbled_cmap")
            if txt:
                if _REPLACEMENT_CHAR_RE.search(txt):
                    native_quality -= 0.45
                    reasons.append("replacement_chars")
                if _PUA_RE.search(txt):
                    native_quality -= 0.40
                    reasons.append("pua_glyphs")
            if float(page_meta.get("uncoveredImageRatio") or 0.0) >= 0.25:
                native_quality -= 0.45
                reasons.append("uncovered_image_region")
    else:
        reasons.append("missing_side_page_metadata_fail_closed")
    native_quality = max(0.0, min(1.0, native_quality))

    # Side-specific diffs
    page_field = "oldPage" if side == "old" else "newPage"
    side_diffs = [
        d for d in (result_json.get("diffs") or [])
        if isinstance(d, dict) and d.get(page_field) is not None and int(d[page_field]) == int(page_no)
    ]

    # Side-specific uninspected regions
    summary = result_json.get("summary") if isinstance(result_json.get("summary"), dict) else {}
    coverage = summary.get("coverage") if isinstance(summary.get("coverage"), dict) else {}
    side_uninspected = []
    for reg in coverage.get("uninspectedRegions") or []:
        if not isinstance(reg, dict):
            continue
        rside = str(reg.get("side") or "").strip().lower()
        if rside in {"old", "new"} and rside != side:
            continue
        pvals = [reg.get(page_field), reg.get("page"), reg.get("pageNumber")]
        if any(v is not None and int(v) == int(page_no) for v in pvals):
            side_uninspected.append(reg)

    has_cmap = bool(
        page_meta.get("garbledNativeText")
        or any(str(d.get("diffType") or "") == "font_encoding_cmap" for d in side_diffs)
        or any("cmap" in str(r.get("reason") or "").lower() or "garbled" in str(r.get("reason") or "").lower() for r in side_uninspected)
    )
    if has_cmap:
        score += 45.0
        reasons.append("cmap_anomaly")

    needs_ocr = bool(page_meta.get("needsOcr") or (page_meta and not page_meta.get("textExtractable", True)))
    ocr_error = bool(page_meta.get("ocrError"))
    ocr_blocks = page_meta.get("ocrBlocks") or []
    confs = [
        float(b.get("confidence", b.get("score")))
        for b in ocr_blocks
        if isinstance(b, dict) and (b.get("confidence") is not None or b.get("score") is not None)
    ]
    low_ocr_conf = bool(confs and (sum(confs) / len(confs)) < low_ocr_conf_threshold)
    page_explicitly_clean_native = bool(
        page_meta
        and bool(page_meta.get("textExtractable", True))
        and not page_meta.get("garbledNativeText")
        and not page_meta.get("needsOcr")
        and not page_meta.get("ocrError")
        and not page_meta.get("needsHybridOcr")
        and not low_ocr_conf
        and float(page_meta.get("uncoveredImageRatio") or 0.0) < 0.25
    )
    diff_has_ocr = (
        False
        if page_explicitly_clean_native
        else any(
            isinstance(d.get("evidence"), dict)
            and (
                d["evidence"].get("hasOcrSource")
                or (
                    d["evidence"].get("ocrConfidence") is not None
                    and float(d["evidence"]["ocrConfidence"]) < low_ocr_conf_threshold
                )
            )
            for d in side_diffs
        )
    )
    is_scanned_or_low_ocr = bool(needs_ocr or ocr_error or low_ocr_conf or diff_has_ocr or page_meta.get("needsHybridOcr"))
    if ocr_error:
        score += 40.0
        reasons.append("local_ocr_error")
    elif needs_ocr:
        score += 34.0
        reasons.append("scanned_page")
    elif low_ocr_conf or diff_has_ocr:
        score += 26.0
        reasons.append("low_ocr_confidence")

    if side_uninspected:
        score += 32.0
        reasons.append("uninspected_region")

    tables = page_meta.get("tables") or []
    table_complex = bool(
        page_meta.get("tableError")
        or page_meta.get("crossPageTableContinuation")
        or page_meta.get("singleRowTableRegions")
        or any(isinstance(t, dict) and (t.get("boundaryUncertain") or t.get("hasMergedCells") or t.get("mergedCells")) for t in tables)
        or any("table" in str(d.get("diffType") or "").lower() for d in side_diffs)
    )
    layout_complex = bool(
        int(page_meta.get("columnCount") or 1) >= 2
        or page_meta.get("multiColumn")
        or page_meta.get("vectorOcclusion")
        or int(page_meta.get("drawingCount") or 0) >= 250
    )
    has_complex_table_or_layout = bool(table_complex or layout_complex)
    if table_complex:
        score += 30.0
        reasons.append("complex_table")
    if layout_complex:
        score += 20.0
        reasons.append("abnormal_layout")

    # Critical numeric/insurance/core-field diff sensitivity
    has_critical_diff = False
    for d in side_diffs:
        txt_all = f"{d.get('oldText') or ''} {d.get('newText') or ''}"
        if has_sensitive_numeric_or_clause_signal(txt_all) or str(d.get("diffType") or "").lower() in {"numeric", "amount", "date"}:
            has_critical_diff = True
            break
    if not has_critical_diff:
        for chk in result_json.get("coreChecks") or []:
            if not isinstance(chk, dict):
                continue
            st = str(chk.get("status") or chk.get("verdict") or "").strip().upper()
            if st in {"PASS", "MATCH", "CONSISTENT", "OK", ""}:
                continue
            cp = chk.get(page_field) or chk.get("page") or chk.get("pageNo")
            if cp is not None and int(cp) == int(page_no):
                has_critical_diff = True
                break
    if has_critical_diff:
        # Critical numeric/core diff amplifies urgency ONLY if page is not purely clean native
        # OR when an OCR/table/uninspected signal coexists.
        if is_scanned_or_low_ocr or has_cmap or has_complex_table_or_layout or side_uninspected:
            score += 20.0
            reasons.append("critical_insurance_numeric_or_core_diff")
        else:
            # Clean native text with a deterministic text diff: deterministic engine already found it cleanly!
            reasons.append("deterministic_clean_native_diff")

    score = min(100.0, score)

    # Choose ideal tier across L1..L4
    if score < 20.0 and not has_cmap and not side_uninspected and not has_complex_table_or_layout:
        if is_scanned_or_low_ocr and not low_ocr_conf and not ocr_error:
            ideal = VerificationTier.L2_LOCAL_OCR
        else:
            ideal = VerificationTier.L1_DETERMINISTIC_ENGINE
    elif has_complex_table_or_layout and (table_complex or layout_complex):
        ideal = VerificationTier.L4_REMOTE_PADDLE_VL
    elif has_cmap or is_scanned_or_low_ocr or side_uninspected:
        ideal = VerificationTier.L3_REMOTE_PP_OCRV5
    else:
        ideal = VerificationTier.L1_DETERMINISTIC_ENGINE

    return SideEvidenceProfile(
        side=side,
        page_no=page_no,
        native_quality=native_quality,
        difficulty_score=score,
        has_explicit_native_evidence=has_explicit_native_evidence,
        has_cmap_anomaly=has_cmap,
        is_scanned_or_low_ocr=is_scanned_or_low_ocr,
        has_complex_table_or_layout=has_complex_table_or_layout,
        has_uninspected_region=bool(side_uninspected),
        has_critical_numeric_or_core_diff=has_critical_diff,
        ideal_tier=ideal,
        reasons=tuple(dict.fromkeys(reasons)),
    )


@dataclass(frozen=True)
class ExecutionUnit:
    unit_id: str
    side: str  # "old" | "new"
    doc_role: str  # "baseline" | "target"
    page_no: int
    counterpart_page_no: int | None
    alignment_type: str
    tier: VerificationTier
    ideal_tier: VerificationTier
    invoke_remote: bool
    target_profile: DocumentAIProfile | None
    roi_candidate: RoiCandidate
    cost_estimate: CostEstimate | None = None
    single_side_selected: bool = False
    single_side_reason: str = ""
    decision_reason: str = ""
    requires_manual_review: bool = False
    route_source: str = "DYNAMIC_RULES"  # DYNAMIC_RULES | TEMPLATE_PRIOR_WITH_LIVE_VERIFY | VISUAL_PRESCREEN_DIFF | TEMPLATE_DRIFT_FALLBACK
    fallback_condition: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "unitId": self.unit_id,
            "side": self.side,
            "docRole": self.doc_role,
            "pageNo": self.page_no,
            "counterpartPageNo": self.counterpart_page_no,
            "alignmentType": self.alignment_type,
            "tier": self.tier.value,
            "idealTier": self.ideal_tier.value,
            "invokeRemote": self.invoke_remote,
            "targetProfile": self.target_profile.value if self.target_profile else None,
            "roi": self.roi_candidate.to_dict(),
            "costEstimate": self.cost_estimate.to_dict() if self.cost_estimate else None,
            "singleSideSelected": self.single_side_selected,
            "singleSideReason": self.single_side_reason,
            "decisionReason": self.decision_reason,
            "requiresManualReview": self.requires_manual_review,
            "routeSource": self.route_source,
            "fallbackCondition": self.fallback_condition,
        }


@dataclass(frozen=True)
class DocumentExecutionPlan:
    task_id: str
    mode: DocumentAIMode
    active_profile: DocumentAIProfile
    alignments: list[AlignedPagePair]
    units: list[ExecutionUnit]
    skipped_units: list[ExecutionUnit]
    manual_review_units: list[ExecutionUnit]
    roi_plans: list[RoiPlan]
    planned_naive_full_dual_calls: int
    planned_remote_calls: int
    single_side_calls: int
    dual_side_calls: int
    roi_calls: int
    full_page_calls: int
    estimated_total_cost_ms: float
    budget_truncated: bool = False
    budget_note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "taskId": self.task_id,
            "mode": self.mode.value,
            "activeProfile": self.active_profile.value,
            "alignmentCount": len(self.alignments),
            "alignments": [a.to_dict() for a in self.alignments],
            "plannedNaiveFullDualCalls": self.planned_naive_full_dual_calls,
            "plannedRemoteCalls": self.planned_remote_calls,
            "singleSideCalls": self.single_side_calls,
            "dualSideCalls": self.dual_side_calls,
            "roiCalls": self.roi_calls,
            "fullPageCalls": self.full_page_calls,
            "estimatedTotalCostMs": round(self.estimated_total_cost_ms, 1),
            "budgetTruncated": self.budget_truncated,
            "budgetNote": self.budget_note,
            "units": [u.to_dict() for u in self.units],
            "skippedUnitsCount": len(self.skipped_units),
            "manualReviewUnits": [u.to_dict() for u in self.manual_review_units],
            "roiPlans": [p.to_dict() for p in self.roi_plans],
        }


def make_deterministic_unit_id(
    *,
    task_id: str,
    side: str,
    page_no: int,
    bbox_pdf: tuple[float, float, float, float] | None,
    coverage_scope: str,
) -> str:
    payload = {
        "taskId": task_id,
        "side": side,
        "pageNo": int(page_no),
        "bbox": [round(v, 1) for v in bbox_pdf] if bbox_pdf is not None else None,
        "scope": coverage_scope,
    }
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()[:10].upper()
    return f"U-{side[:1].upper()}P{page_no}-{digest}"


def _resolve_tier_against_active_profile(
    *,
    ideal_tier: VerificationTier,
    active_profile: DocumentAIProfile,
    mode: DocumentAIMode,
    allow_vl_escalation_for_ocr: bool = False,
    vl_allowed_in_sync: bool = False,
    is_sync_interactive: bool = False,
) -> tuple[VerificationTier, DocumentAIProfile | None, bool, bool, str]:
    """Map ideal tier against mutually exclusive active remote profile (NEVER switches remote profile).

    Returns `(final_tier, remote_profile, invoke_remote, requires_manual_review, reason)`.
    """
    if mode == DocumentAIMode.OFF:
        return VerificationTier.L1_DETERMINISTIC_ENGINE, None, False, False, "Document AI 处于 OFF 模式"

    if ideal_tier in {VerificationTier.L1_DETERMINISTIC_ENGINE, VerificationTier.L2_LOCAL_OCR}:
        return ideal_tier, None, False, False, "确定性引擎或本地 OCR 证据已充分，无需远端模型调用"

    if ideal_tier == VerificationTier.L3_REMOTE_PP_OCRV5:
        if active_profile == DocumentAIProfile.LIGHTWEIGHT:
            return (
                VerificationTier.L3_REMOTE_PP_OCRV5,
                DocumentAIProfile.LIGHTWEIGHT,
                True,
                False,
                "命中远端 PP-OCRv5 轻量档位",
            )
        # Active remote is VL: NEVER unconditionally escalate ordinary OCR to VL!
        if allow_vl_escalation_for_ocr:
            if is_sync_interactive and not vl_allowed_in_sync:
                return (
                    VerificationTier.L5_MANUAL_REVIEW,
                    None,
                    False,
                    True,
                    "远端当前为 VL 档位且禁止同步调用；禁止自动切换档位，已降级人工复核",
                )
            return (
                VerificationTier.L4_REMOTE_PADDLE_VL,
                DocumentAIProfile.VL,
                True,
                False,
                "严重 CMap/未覆盖异常且已授权使用当前 VL 档位",
            )
        return (
            VerificationTier.L5_MANUAL_REVIEW,
            None,
            False,
            True,
            "目标任务仅需轻量 OCR（PP-OCRv5），但远端运行档位为 VL；禁止无条件升级至 VL 或切换档位，已安全降级人工复核",
        )

    if ideal_tier == VerificationTier.L4_REMOTE_PADDLE_VL:
        if active_profile == DocumentAIProfile.VL:
            if is_sync_interactive and not vl_allowed_in_sync:
                return (
                    VerificationTier.L5_MANUAL_REVIEW,
                    None,
                    False,
                    True,
                    "复杂表格/版面需 VL 异步解析，同步路径禁止阻塞，已转人工复核或异步队列",
                )
            return (
                VerificationTier.L4_REMOTE_PADDLE_VL,
                DocumentAIProfile.VL,
                True,
                False,
                "复杂表格/多栏异常命中远端 PaddleOCR-VL-1.8 档位",
            )
        # Active remote is lightweight: degrade cleanly — lightweight can still extract text in tables OR escalate manual review
        return (
            VerificationTier.L3_REMOTE_PP_OCRV5,
            DocumentAIProfile.LIGHTWEIGHT,
            True,
            True,
            "理想引擎为 VL（复杂表格/版面），但远端当前档位为 PP-OCRv5；禁止自动切换档位，已降级轻量文本核对并标注需人工复核表格结构",
        )

    return VerificationTier.L5_MANUAL_REVIEW, None, False, True, "默认 Fail-Closed 转人工复核"


def build_document_execution_plan(
    *,
    task_id: str,
    result_json: dict[str, Any],
    mode: DocumentAIMode,
    active_profile: DocumentAIProfile,
    requested_pages: list[int] | None = None,
    requested_side: str = "both",  # "both" | "old" | "new" | "auto"
    strategy: str = "auto",  # "auto" | "roi" | "full_page"
    max_pages_per_task: int = 3,
    max_calls_per_task: int = 6,
    max_rois_per_page: int = 4,
    max_roi_area_ratio: float = 0.65,
    max_extra_budget_ms: float | None = None,
    low_ocr_conf_threshold: float = 0.82,
    is_sync_interactive: bool = False,
    vl_allowed_in_sync: bool = False,
    perf_opt_enabled: bool = True,
    single_side_enabled: bool | None = None,
    historical_latency_by_key: dict[tuple[str, str], list[float]] | None = None,
    template_profile: DocumentProfile | None = None,
    template_match: TemplateMatchResult | None = None,
    visual_prescreen_by_page: dict[int, VisualPrescreenPageResult] | None = None,
) -> DocumentExecutionPlan:
    """Build a complete, page-aligned, left/right-aware, profile+visual-informed ROI execution plan.

    When `perf_opt_enabled=False`, cleanly falls back to V1 full-page dual-side selection
    while preserving all safety boundaries.
    Template priors NEVER suppress live target text-health degradation, visual diffs, or
    uninspected regions.
    """
    alignments = extract_page_alignments(result_json)
    vis_map = visual_prescreen_by_page or {}
    tpl_page_by_no = {p.page_no: p for p in template_profile.pages} if template_profile is not None else {}
    tpl_signal_by_live = (
        {s.live_page_no: s for s in template_match.page_signals}
        if template_match is not None
        else {}
    )
    tpl_global_fallback = bool(template_match is not None and template_match.fallback_to_dynamic)

    # If user explicitly requested specific pages, build alignment-aware pairs for those pages
    if requested_pages:
        req_set = list(dict.fromkeys(int(p) for p in requested_pages if int(p) > 0))[: max(1, max_pages_per_task)]
        matched_pairs: list[AlignedPagePair] = []
        used_keys: set[tuple[int | None, int | None]] = set()
        for rp in req_set:
            found_any = False
            for al in alignments:
                if al.old_page == rp or al.new_page == rp:
                    k = (al.old_page, al.new_page)
                    if k not in used_keys:
                        used_keys.add(k)
                        matched_pairs.append(al)
                        found_any = True
            if not found_any:
                k = (rp, rp)
                if k not in used_keys:
                    used_keys.add(k)
                    matched_pairs.append(AlignedPagePair(rp, rp, "matched", None, source="manual_selected"))
        candidate_pairs = matched_pairs
    else:
        candidate_pairs = list(alignments)

    force_full_page = (not perf_opt_enabled) or (strategy == "full_page")
    eff_single_side = bool(perf_opt_enabled) if single_side_enabled is None else bool(single_side_enabled)
    hist = historical_latency_by_key or {}

    planned_units: list[ExecutionUnit] = []
    skipped_units: list[ExecutionUnit] = []
    manual_units: list[ExecutionUnit] = []
    roi_plans: list[RoiPlan] = []
    naive_dual_calls = 0

    # Score aligned pairs so we pick top `max_pages_per_task` pairs first
    scored_pairs: list[tuple[float, AlignedPagePair, SideEvidenceProfile | None, SideEvidenceProfile | None]] = []
    for al in candidate_pairs:
        old_prof = (
            assess_side_evidence(result_json, side="old", page_no=al.old_page, low_ocr_conf_threshold=low_ocr_conf_threshold)
            if al.old_page is not None
            else None
        )
        new_prof = (
            assess_side_evidence(result_json, side="new", page_no=al.new_page, low_ocr_conf_threshold=low_ocr_conf_threshold)
            if al.new_page is not None
            else None
        )
        pair_score = max(
            old_prof.difficulty_score if old_prof else 0.0,
            new_prof.difficulty_score if new_prof else 0.0,
        )
        if requested_pages:
            pair_score = max(pair_score, 50.0)
        if pair_score > 0.0 or requested_pages or (
            vis_map.get(al.new_page if al.new_page is not None else al.old_page) is not None
            and getattr(vis_map.get(al.new_page if al.new_page is not None else al.old_page), "ai_escalation_needed", False)
        ):
            eff_score = pair_score if pair_score > 0.0 else 45.0
            scored_pairs.append((eff_score, al, old_prof, new_prof))

    scored_pairs.sort(
        key=lambda item: (
            -item[0],
            item[1].old_page if item[1].old_page is not None else 999999,
            item[1].new_page if item[1].new_page is not None else 999999,
        )
    )
    selected_pairs = scored_pairs[: max(0, max_pages_per_task)]

    single_side_calls = 0
    dual_side_calls = 0

    for _pscore, al, old_prof, new_prof in selected_pairs:
        # Count what naive dual-side full-page V1 would have issued
        if requested_side == "both":
            naive_dual_calls += (1 if al.old_page else 0) + (1 if al.new_page else 0)
        else:
            naive_dual_calls += 1

        # Phase 4 / V3.1 + GATE-V31-02 Visual Prescreen Exact-Match Short-Circuit:
        # Short-circuit ONLY when L1-B visual prescreen proved FULL/HIGH-RESOLUTION exact match
        # (`NATIVE_1BIT_FULL_RES_EXACT`, `NATIVE_XOBJECT_FULL_RES_EXACT`, or `HIGH_RES_RENDER_PIXEL_EXACT >= 200 DPI`)
        # AND zero AI escalation AND zero critical/complex/cmap/uninspected deterministic flags remain.
        # NEVER short-circuit solely on `LOW_RES_RENDER_PIXEL_EXACT_PRESCREEN_ONLY`!
        vp_key = al.new_page if al.new_page is not None else al.old_page
        vis_res = vis_map.get(vp_key) if vp_key is not None else None
        vis_boundary = getattr(vis_res, "evidence_coverage_boundary", "LOW_RES_PRESCREEN_ONLY") if vis_res is not None else ""
        high_res_exact = vis_boundary in {
            "NATIVE_1BIT_FULL_RES_EXACT",
            "NATIVE_XOBJECT_FULL_RES_EXACT",
            "HIGH_RES_RENDER_PIXEL_EXACT",
        }
        has_any_critical_diff = bool(
            (old_prof is not None and old_prof.has_critical_numeric_or_core_diff)
            or (new_prof is not None and new_prof.has_critical_numeric_or_core_diff)
        )
        has_any_complex_table = bool(
            (old_prof is not None and old_prof.has_complex_table_or_layout)
            or (new_prof is not None and new_prof.has_complex_table_or_layout)
        )
        if (
            perf_opt_enabled
            and not requested_pages
            and vis_res is not None
            and vis_res.exact_page_pixel_match
            and not vis_res.ai_escalation_needed
            and high_res_exact
            and not has_any_critical_diff
            and not has_any_complex_table
            and (old_prof is None or not old_prof.has_cmap_anomaly)
            and (new_prof is None or not new_prof.has_cmap_anomaly)
            and (old_prof is None or not old_prof.has_uninspected_region)
            and (new_prof is None or not new_prof.has_uninspected_region)
        ):
            reason_v = (
                f"L1-B 确定性视觉预筛完全一致（{vis_boundary}），零像素差异且无异常未检区域，无需调用外部模型"
            )
            if old_prof is not None and al.old_page is not None:
                skipped_units.append(_make_skipped_unit(task_id, "old", al.old_page, al.new_page, al.alignment_type, old_prof, reason_v))
            if new_prof is not None and al.new_page is not None:
                skipped_units.append(_make_skipped_unit(task_id, "new", al.new_page, al.old_page, al.alignment_type, new_prof, reason_v))
            continue

        # Determine which side(s) need remote AI (P0-3)
        sides_plan: list[tuple[str, int, int | None, SideEvidenceProfile, bool, str]] = []
        if requested_side == "old" and al.old_page is not None and old_prof is not None:
            sides_plan.append(("old", al.old_page, al.new_page, old_prof, True, "用户显式指定仅基准文档"))
        elif requested_side == "new" and al.new_page is not None and new_prof is not None:
            sides_plan.append(("new", al.new_page, al.old_page, new_prof, True, "用户显式指定仅目标文档"))
        else:
            # Both/auto: check single-side sufficiency ONLY when `eff_single_side=True`!
            old_needed = old_prof is not None and (
                (not eff_single_side)
                or (not old_prof.is_clean_native)
                or (bool(requested_pages) and (new_prof is None or new_prof.is_clean_native))
            )
            new_needed = new_prof is not None and (
                (not eff_single_side)
                or (not new_prof.is_clean_native)
                or (bool(requested_pages) and (old_prof is None or old_prof.is_clean_native))
            )
            # Safety guard: if critical numeric/core diff exists and BOTH sides are non-clean, keep dual-side!
            if (
                old_prof is not None
                and new_prof is not None
                and (old_prof.has_critical_numeric_or_core_diff or new_prof.has_critical_numeric_or_core_diff)
                and not (old_prof.is_clean_native and new_prof.is_clean_native)
            ):
                if not old_prof.is_clean_native:
                    old_needed = True
                if not new_prof.is_clean_native:
                    new_needed = True

            # GATE-V31-02: Hidden-text / visual-vs-native conflict guard!
            # Only when NEITHER side would otherwise be verified (`not old_needed and not new_needed`,
            # i.e. BOTH sides looked `is_clean_native` in text extraction), if L1-B visual prescreen
            # detected visible pixel differences or uncovered non-overlap zones AND deterministic `diffs[]`
            # reported ZERO differences on this page pair, escalate instead of silently skipping!
            page_has_det_diff = any(
                isinstance(d, dict)
                and (
                    (al.old_page is not None and d.get("oldPage") is not None and int(d["oldPage"]) == int(al.old_page))
                    or (al.new_page is not None and d.get("newPage") is not None and int(d["newPage"]) == int(al.new_page))
                )
                for d in (result_json.get("diffs") or [])
            )
            unexplained_visual_conflict = bool(
                (not old_needed and not new_needed)
                and vis_res is not None
                and vis_res.ai_escalation_needed
                and (vis_res.merged_diff_bboxes_pdf or vis_res.uncovered_regions_pdf)
                and not page_has_det_diff
            )
            if unexplained_visual_conflict:
                if new_prof is not None:
                    new_needed = True
                if old_prof is not None:
                    old_needed = True

            if old_needed and new_needed and old_prof is not None and new_prof is not None:
                dual_reason = (
                    "L1-B 视觉预筛检出可见像素差异但原生文本层未报告差异（疑似隐藏文本或图文冲突），强制升级双侧视觉核验"
                    if unexplained_visual_conflict
                    else "双侧均存在证据不确定性或关键差异，保留双侧核验"
                )
                sides_plan.append(("old", al.old_page, al.new_page, old_prof, False, dual_reason))  # type: ignore[arg-type]
                sides_plan.append(("new", al.new_page, al.old_page, new_prof, False, dual_reason))  # type: ignore[arg-type]
            elif old_needed and old_prof is not None and al.old_page is not None:
                reason = (
                    "目标文档已具备完整原生确定性证据，仅对基准文档缺失/困难侧补充辅助推理（确定性核验仍覆盖双侧）"
                    if new_prof is not None
                    else "基准文档独有页（目标文档已删除），仅执行单侧识别"
                )
                sides_plan.append(("old", al.old_page, al.new_page, old_prof, True, reason))
                if new_prof is not None and al.new_page is not None:
                    skipped_units.append(_make_skipped_unit(task_id, "new", al.new_page, al.old_page, al.alignment_type, new_prof, reason))
            elif new_needed and new_prof is not None and al.new_page is not None:
                reason = (
                    "基准文档已具备完整原生确定性证据，仅对目标文档缺失/困难侧补充辅助推理（确定性核验仍覆盖双侧）"
                    if old_prof is not None
                    else "目标文档新增插页，仅执行单侧识别"
                )
                sides_plan.append(("new", al.new_page, al.old_page, new_prof, True, reason))
                if old_prof is not None and al.old_page is not None:
                    skipped_units.append(_make_skipped_unit(task_id, "old", al.old_page, al.new_page, al.alignment_type, old_prof, reason))
            else:
                if old_prof is not None and al.old_page is not None:
                    skipped_units.append(
                        _make_skipped_unit(task_id, "old", al.old_page, al.new_page, al.alignment_type, old_prof, "双侧原生确定性证据充足，L1 确定性引擎已覆盖")
                    )
                if new_prof is not None and al.new_page is not None:
                    skipped_units.append(
                        _make_skipped_unit(task_id, "new", al.new_page, al.old_page, al.alignment_type, new_prof, "双侧原生确定性证据充足，L1 确定性引擎已覆盖")
                    )

        # Pre-compute grounded ROI candidates per planned side so dual-side shifted pages
        # maintain comparable semantic ROI scope via `build_comparable_roi_pair` without erasing real shift!
        per_side_cands: dict[str, tuple[list[RoiCandidate], str, Any]] = {}
        for s_name, pno, _cpno, s_prof, _is_single_side, _side_reason in sides_plan:
            tpl_sig = tpl_signal_by_live.get(pno)
            tpl_pg = (
                tpl_page_by_no.get(tpl_sig.template_page_no)
                if (tpl_sig is not None and tpl_sig.template_page_no is not None and not tpl_global_fallback and not tpl_sig.fallback_to_dynamic)
                else (tpl_page_by_no.get(pno) if (template_profile is not None and template_match is None) else None)
            )
            route_src = "DYNAMIC_RULES"
            if tpl_global_fallback or (tpl_sig is not None and tpl_sig.fallback_to_dynamic):
                route_src = "TEMPLATE_DRIFT_FALLBACK"
            elif tpl_pg is not None:
                route_src = "TEMPLATE_PRIOR_WITH_LIVE_VERIFY"

            cands = extract_roi_candidates_from_result(
                result_json,
                page_no=pno,
                side=s_name,
                page_rect=None,
                low_ocr_conf_threshold=low_ocr_conf_threshold,
            )
            # Inject L1-B visual prescreen diff boxes when deterministic diffs lack anchored bboxes
            # (scanned/image/rasterized pages) OR when native 600 DPI 1-bit ImageMask located exact diffs!
            # Avoid duplicating ROIs when deterministic `pdf_compare` already anchored grounded diff bboxes.
            has_grounded_det_bbox = any(c.bbox_pdf is not None for c in cands)
            is_native_1bit_diff = bool(
                vis_res is not None and getattr(vis_res, "comparison_mode", "").startswith("NATIVE_1BIT_")
            )
            if vis_res is not None and vis_res.merged_diff_bboxes_pdf and (not has_grounded_det_bbox or is_native_1bit_diff):
                tpl_regs = [r.to_dict() for r in tpl_pg.regions] if tpl_pg is not None else None
                vis_cands = extract_roi_candidates_from_visual_diff(
                    vis_res.merged_diff_bboxes_pdf,
                    side=s_name,
                    page_no=pno,
                    page_profile_regions=tpl_regs,
                    page_rect=None,
                )
                if vis_cands:
                    if (
                        not vis_res.uncovered_regions_pdf
                        and vis_res.exact_identical_tiles >= (vis_res.total_tiles * 0.5)
                        and not s_prof.has_cmap_anomaly
                    ):
                        cands = [
                            c for c in cands
                            if not (
                                c.bbox_pdf is None
                                and c.kind in {"scanned_image", "core_field", "ocr_low_conf"}
                                and "cross_page_table" not in c.semantic_tags
                                and "cmap" not in c.semantic_tags
                            )
                        ]
                    cands.extend(vis_cands)
                    if tpl_pg is not None and any(
                        t in c.semantic_tags for c in vis_cands for t in ("complex_table", "merged_cell_table", "cross_page_table", "key_business_field")
                    ):
                        route_src = "TEMPLATE_PRIOR_WITH_LIVE_VERIFY"
                    else:
                        route_src = "VISUAL_PRESCREEN_DIFF"
            per_side_cands[s_name] = (cands, route_src, tpl_pg)

        if "old" in per_side_cands and "new" in per_side_cands:
            shift_pt = vis_res.registration.original_shift_pt if vis_res is not None else (0.0, 0.0)
            old_c, new_c = build_comparable_roi_pair(
                per_side_cands["old"][0],
                per_side_cands["new"][0],
                position_shift_pt=shift_pt,
            )
            per_side_cands["old"] = (old_c, per_side_cands["old"][1], per_side_cands["old"][2])
            per_side_cands["new"] = (new_c, per_side_cands["new"][1], per_side_cands["new"][2])

        for s_name, pno, cpno, s_prof, is_single_side, side_reason in sides_plan:
            cands, route_src, tpl_pg = per_side_cands[s_name]
            fb_cond = "remote_unavailable_or_profile_mismatch->L5_MANUAL_REVIEW"

            allow_vl_for_severe = bool(s_prof.has_cmap_anomaly or s_prof.has_uninspected_region)
            ideal_tier = s_prof.ideal_tier
            # Template prior safely UPGRADES complex/merged/cross-page tables directly to L3 VL
            # (whether detected via page route OR via snapped template table region on a visual diff!),
            # without mechanical L2 first — and NEVER downgrades or skips a live degraded/diffed region!
            snapped_complex_table = any(
                c.preserve_table_context and any(t in c.semantic_tags for t in ("complex_table", "merged_cell_table", "cross_page_table"))
                for c in cands
            )
            if (
                (tpl_pg is not None and tpl_pg.recommended_page_route == "L3_VL_CANDIDATE")
                or snapped_complex_table
            ):
                if s_prof.has_complex_table_or_layout or s_prof.is_scanned_or_low_ocr or (vis_res is not None and vis_res.ai_escalation_needed):
                    ideal_tier = VerificationTier.L4_REMOTE_PADDLE_VL
                    fb_cond = "if_active_profile_lightweight_degrade_to_L3_text_plus_manual_review"
            if (
                requested_pages
                or not perf_opt_enabled
                or not eff_single_side
                or not s_prof.has_explicit_native_evidence
                or (route_src == "VISUAL_PRESCREEN_DIFF" and vis_res is not None and vis_res.ai_escalation_needed)
            ) and ideal_tier in {
                VerificationTier.L1_DETERMINISTIC_ENGINE,
                VerificationTier.L2_LOCAL_OCR,
            }:
                ideal_tier = (
                    VerificationTier.L4_REMOTE_PADDLE_VL
                    if active_profile == DocumentAIProfile.VL
                    else VerificationTier.L3_REMOTE_PP_OCRV5
                )

            final_tier, remote_prof, invoke_remote, needs_manual, tier_reason = _resolve_tier_against_active_profile(
                ideal_tier=ideal_tier,
                active_profile=active_profile,
                mode=mode,
                allow_vl_escalation_for_ocr=allow_vl_for_severe,
                vl_allowed_in_sync=vl_allowed_in_sync,
                is_sync_interactive=is_sync_interactive,
            )

            if not cands:
                # Manual page request or page-level anomaly without bbox -> explicit full-page candidate
                cands = [
                    RoiCandidate(
                        side=s_name,
                        page_no=pno,
                        bbox_pdf=None,
                        kind="full_page",
                        priority=int(round(s_prof.difficulty_score)) or 50,
                        reasons=s_prof.reasons or ("manual_full_page",),
                        coverage_scope="full_page",
                        cannot_safely_crop=True,
                        has_small_font_or_dense_digits=s_prof.has_critical_numeric_or_core_diff,
                    )
                ]

            rplan = plan_page_rois(
                cands,
                side=s_name,
                page_no=pno,
                profile=remote_prof or active_profile,
                max_rois_per_page=max_rois_per_page,
                max_roi_area_ratio=max_roi_area_ratio,
                force_full_page=force_full_page,
            )
            roi_plans.append(rplan)

            for roi_cand in rplan.regions:
                uid = make_deterministic_unit_id(
                    task_id=task_id,
                    side=s_name,
                    page_no=pno,
                    bbox_pdf=roi_cand.bbox_pdf,
                    coverage_scope=roi_cand.coverage_scope,
                )
                is_full = roi_cand.bbox_pdf is None or roi_cand.coverage_scope == "full_page"
                cost_est = (
                    estimate_unit_cost(
                        profile=remote_prof,
                        is_full_page=is_full,
                        area_ratio=1.0 if is_full else rplan.roi_area_ratio,
                        historical_samples_ms=hist.get((remote_prof.value, "full_page" if is_full else "roi")),
                    )
                    if remote_prof is not None
                    else None
                )
                unit = ExecutionUnit(
                    unit_id=uid,
                    side=s_name,
                    doc_role="baseline" if s_name == "old" else "target",
                    page_no=pno,
                    counterpart_page_no=cpno,
                    alignment_type=al.alignment_type,
                    tier=final_tier,
                    ideal_tier=ideal_tier,
                    invoke_remote=invoke_remote,
                    target_profile=remote_prof,
                    roi_candidate=roi_cand,
                    cost_estimate=cost_est,
                    single_side_selected=is_single_side,
                    single_side_reason=side_reason,
                    decision_reason=f"{tier_reason}；{rplan.decision_reason}",
                    requires_manual_review=needs_manual,
                    route_source=route_src,
                    fallback_condition=fb_cond,
                )
                if invoke_remote:
                    planned_units.append(unit)
                elif needs_manual:
                    manual_units.append(unit)
                else:
                    skipped_units.append(unit)

    # Sort planned units by model-profile affinity first (prevents per-ROI model thrashing),
    # then priority descending and page order, then apply task call & cost budgets.
    planned_units.sort(
        key=lambda u: (
            0 if u.target_profile == active_profile else 1,
            u.target_profile.value if u.target_profile else "",
            -u.roi_candidate.priority,
            u.page_no,
            0 if u.side == "old" else 1,
        )
    )

    final_units: list[ExecutionUnit] = []
    budget_truncated = False
    budget_notes: list[str] = []
    acc_cost_ms = 0.0

    for u in planned_units:
        u_cost = u.cost_estimate.estimated_ms_mid if u.cost_estimate else 0.0
        if len(final_units) >= max(0, int(max_calls_per_task)):
            budget_truncated = True
            budget_notes.append(f"达到单任务最大调用次数上限（{max_calls_per_task}）")
            manual_units.append(
                ExecutionUnit(
                    unit_id=u.unit_id,
                    side=u.side,
                    doc_role=u.doc_role,
                    page_no=u.page_no,
                    counterpart_page_no=u.counterpart_page_no,
                    alignment_type=u.alignment_type,
                    tier=VerificationTier.L5_MANUAL_REVIEW,
                    ideal_tier=u.ideal_tier,
                    invoke_remote=False,
                    target_profile=None,
                    roi_candidate=u.roi_candidate,
                    cost_estimate=u.cost_estimate,
                    single_side_selected=u.single_side_selected,
                    single_side_reason=u.single_side_reason,
                    decision_reason=f"超出单任务调用次数预算（{max_calls_per_task}），已停止后续远端调用并转人工复核",
                    requires_manual_review=True,
                )
            )
            continue
        if max_extra_budget_ms is not None and max_extra_budget_ms > 0 and final_units and (acc_cost_ms + u_cost) > max_extra_budget_ms:
            budget_truncated = True
            budget_notes.append(f"达到单任务预计推理预算上限（{max_extra_budget_ms:.0f}ms）")
            manual_units.append(
                ExecutionUnit(
                    unit_id=u.unit_id,
                    side=u.side,
                    doc_role=u.doc_role,
                    page_no=u.page_no,
                    counterpart_page_no=u.counterpart_page_no,
                    alignment_type=u.alignment_type,
                    tier=VerificationTier.L5_MANUAL_REVIEW,
                    ideal_tier=u.ideal_tier,
                    invoke_remote=False,
                    target_profile=None,
                    roi_candidate=u.roi_candidate,
                    cost_estimate=u.cost_estimate,
                    single_side_selected=u.single_side_selected,
                    single_side_reason=u.single_side_reason,
                    decision_reason=f"超出单任务推理耗时预算（{max_extra_budget_ms:.0f}ms），已安全降级人工复核",
                    requires_manual_review=True,
                )
            )
            continue
        final_units.append(u)
        acc_cost_ms += u_cost

    for u in final_units:
        if u.single_side_selected:
            single_side_calls += 1
        else:
            dual_side_calls += 1

    roi_calls = sum(1 for u in final_units if u.roi_candidate.bbox_pdf is not None and u.roi_candidate.coverage_scope != "full_page")
    full_page_calls = len(final_units) - roi_calls

    return DocumentExecutionPlan(
        task_id=task_id,
        mode=mode,
        active_profile=active_profile,
        alignments=alignments,
        units=final_units,
        skipped_units=skipped_units,
        manual_review_units=manual_units,
        roi_plans=roi_plans,
        planned_naive_full_dual_calls=naive_dual_calls,
        planned_remote_calls=len(final_units),
        single_side_calls=single_side_calls,
        dual_side_calls=dual_side_calls,
        roi_calls=roi_calls,
        full_page_calls=full_page_calls,
        estimated_total_cost_ms=acc_cost_ms,
        budget_truncated=budget_truncated,
        budget_note="；".join(dict.fromkeys(budget_notes)),
    )


def _make_skipped_unit(
    task_id: str,
    side: str,
    page_no: int,
    counterpart_page_no: int | None,
    alignment_type: str,
    prof: SideEvidenceProfile,
    reason: str,
) -> ExecutionUnit:
    cand = RoiCandidate(
        side=side,
        page_no=page_no,
        bbox_pdf=None,
        kind="full_page",
        priority=int(round(prof.difficulty_score)),
        reasons=prof.reasons,
        coverage_scope="full_page",
    )
    return ExecutionUnit(
        unit_id=make_deterministic_unit_id(
            task_id=task_id,
            side=side,
            page_no=page_no,
            bbox_pdf=None,
            coverage_scope="full_page",
        ),
        side=side,
        doc_role="baseline" if side == "old" else "target",
        page_no=page_no,
        counterpart_page_no=counterpart_page_no,
        alignment_type=alignment_type,
        tier=VerificationTier.L1_DETERMINISTIC_ENGINE if prof.is_clean_native else VerificationTier.L2_LOCAL_OCR,
        ideal_tier=prof.ideal_tier,
        invoke_remote=False,
        target_profile=None,
        roi_candidate=cand,
        single_side_selected=False,
        decision_reason=reason,
        requires_manual_review=False,
    )

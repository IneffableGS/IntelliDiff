"""Intelligent Difficult-Page Assessment & Cost-Aware Multi-Engine Routing (Phase 4A).

Strict invariants:
- Read-only routing decision layer; zero modifications to frozen `pdf_compare/*`.
- Strictly respects mutually exclusive remote profiles (`lightweight` vs `vl`):
  NEVER attempts to switch remote model profiles automatically.
- Strictly enforces single-concurrency budget, `DOCUMENT_AI_BATCH_ALLOWED=false` batch
  isolation, and Fail-Closed fallback to deterministic + local OCR when remote AI is
  OFF, unavailable, profile-mismatched, or budget-exhausted.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from app.services.document_ai.protocol import DocumentAIMode, DocumentAIProfile


class EngineTier(str, Enum):
    NATIVE_PDF = "native_pdf"
    LOCAL_OCR = "local_ocr"
    PADDLE_PP_OCRV5 = "paddle_pp_ocrv5"
    PADDLE_VL_1_8 = "paddleocr_vl_1_8"


# Canonical scenario applicability matrix (machine-readable SSOT aligned with Phase 4A docs).
ENGINE_SCENARIO_MATRIX: tuple[dict[str, Any], ...] = (
    {
        "scenarioId": "clean_native_vector",
        "label": "健康原生矢量文本页（保单正文/常规条款）",
        "primaryEngine": EngineTier.NATIVE_PDF.value,
        "fallbackEngine": EngineTier.NATIVE_PDF.value,
        "recommendedRemote": None,
        "expectedGain": "none",
        "costTier": "minimal",
        "rationale": "PyMuPDF 矢量文本与确定性差异检测已具备接近 100% 字符保真，调用外部模型无额外收益且增加延迟。",
    },
    {
        "scenarioId": "standard_scanned_text",
        "label": "常规扫描页 / 纯图文本页（清晰印刷体）",
        "primaryEngine": EngineTier.LOCAL_OCR.value,
        "fallbackEngine": EngineTier.LOCAL_OCR.value,
        "recommendedRemote": EngineTier.PADDLE_PP_OCRV5.value,
        "expectedGain": "medium",
        "costTier": "low_to_medium",
        "rationale": "本地 RapidOCR/PP-OCRv4 已可覆盖多数清晰扫描件；当本地置信度低或存在关键数字差异时，PP-OCRv5 轻量档位具备高性价比交叉复核价值。",
    },
    {
        "scenarioId": "cmap_garbled_or_pua",
        "label": "CMap / ToUnicode 乱码、字符替换符或 PUA 异常页",
        "primaryEngine": EngineTier.LOCAL_OCR.value,
        "fallbackEngine": EngineTier.LOCAL_OCR.value,
        "recommendedRemote": EngineTier.PADDLE_PP_OCRV5.value,
        "expectedGain": "high",
        "costTier": "medium",
        "rationale": "原生文本层编码损坏不可信，需以视觉识别作为交叉证据；PP-OCRv5 适合行级文本核对，复杂版面叠加时可升级至 VL。",
    },
    {
        "scenarioId": "low_confidence_or_degraded_scan",
        "label": "低置信度 OCR / 模糊低对比度 / 倾斜扫描页",
        "primaryEngine": EngineTier.LOCAL_OCR.value,
        "fallbackEngine": EngineTier.LOCAL_OCR.value,
        "recommendedRemote": EngineTier.PADDLE_PP_OCRV5.value,
        "expectedGain": "high",
        "costTier": "medium",
        "rationale": "本地 OCR 置信度低于阈值或报错时，远端 PP-OCRv5（或 VL）可提供独立双源交叉校验并提示人工复核。",
    },
    {
        "scenarioId": "complex_insurance_table",
        "label": "复杂表格（现金价值表 / 利益演示表 / 合并单元格 / 跨页续表）",
        "primaryEngine": EngineTier.NATIVE_PDF.value,
        "fallbackEngine": EngineTier.LOCAL_OCR.value,
        "recommendedRemote": EngineTier.PADDLE_VL_1_8.value,
        "expectedGain": "high_if_uncertain",
        "costTier": "high",
        "rationale": "矢量表格健康时原生拓扑建表已足够精确；当出现边界不确定、表格抽取报错或扫描件复杂表格时，PaddleOCR-VL-1.8 的版面/HTML 表格解析才具备显著增量收益（仅限异步单并发）。",
    },
    {
        "scenarioId": "multi_column_or_abnormal_layout",
        "label": "多栏排版、图文混排、竖排侧栏或密集矢量遮挡页",
        "primaryEngine": EngineTier.NATIVE_PDF.value,
        "fallbackEngine": EngineTier.LOCAL_OCR.value,
        "recommendedRemote": EngineTier.PADDLE_VL_1_8.value,
        "expectedGain": "medium_to_high",
        "costTier": "high",
        "rationale": "存在阅读顺序错乱、多栏串行或大面积未覆盖图片区域时，VL 版面理解可用于阅读顺序与区域归属辅助核验。",
    },
)


def get_engine_scenario_matrix() -> list[dict[str, Any]]:
    return [dict(item) for item in ENGINE_SCENARIO_MATRIX]


_REPLACEMENT_CHAR_RE = re.compile(r"[\ufffd\x00-\x08\x0b\x0c\x0e-\x1f]")
_PUA_RE = re.compile(r"[\ue000-\uf8ff]")
_CJK_OR_ALNUM_RE = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]")
_INSURANCE_CRITICAL_KEYWORDS_RE = re.compile(
    r"保单号|合同号|基本保险金额|保险金额|首期保险费|现金价值|利益演示|责任免除|"
    r"保险责任|生效日期|交费期间|保险期间|等待期|犹豫期|受益人|给付比例|"
    r"SumAssured|CashValue|WaitingPeriod|FirstPremium|Exclusions|Schedule\s+of\s+Benefits|Benefit\s+Illustration",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RoutingBudget:
    """Resource and latency constraints reflecting 4C8G pure-CPU offline hosting."""

    max_ai_pages_per_doc: int = 3
    max_extra_latency_ms: float = 90_000.0
    estimated_pp_ocrv5_ms_per_page: float = 4_500.0
    estimated_vl_ms_per_page: float = 45_000.0
    min_score_for_lightweight: float = 35.0
    min_score_for_vl: float = 55.0
    min_roi_ratio: float = 0.5  # expected_gain_score / normalized_cost_units


@dataclass(frozen=True)
class RoutingPolicyConfig:
    """Explicit runtime governance snapshot passed to the router."""

    document_ai_mode: DocumentAIMode = DocumentAIMode.OFF
    active_remote_profile: DocumentAIProfile = DocumentAIProfile.LIGHTWEIGHT
    remote_healthy: bool = False
    remote_busy_uncertain: bool = False
    circuit_open: bool = False
    is_batch: bool = False
    batch_allowed: bool = False
    vl_allowed_in_sync: bool = False
    is_sync_interactive: bool = False
    low_ocr_conf_threshold: float = 0.82
    budget: RoutingBudget = field(default_factory=RoutingBudget)


@dataclass(frozen=True)
class PageDifficultyAssessment:
    """Transparent multi-factor difficulty & quality breakdown for a single PDF page."""

    page_number: int
    native_text_quality: float  # 0.0 (unusable/missing) .. 1.0 (clean native)
    difficulty_score: float  # 0.0 .. 100.0
    priority_tier: str  # P0_CRITICAL | P1_HIGH | P2_MODERATE | P3_CLEAN
    factors: dict[str, float]
    reasons: list[str]
    ideal_engine: EngineTier
    has_insurance_critical_content: bool
    has_complex_table_or_layout: bool
    cmap_anomaly: bool
    scanned_or_low_ocr: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "pageNumber": self.page_number,
            "nativeTextQuality": round(self.native_text_quality, 4),
            "difficultyScore": round(self.difficulty_score, 2),
            "priorityTier": self.priority_tier,
            "factors": {k: round(v, 2) for k, v in self.factors.items()},
            "reasons": list(self.reasons),
            "idealEngine": self.ideal_engine.value,
            "hasInsuranceCriticalContent": self.has_insurance_critical_content,
            "hasComplexTableOrLayout": self.has_complex_table_or_layout,
            "cmapAnomaly": self.cmap_anomaly,
            "scannedOrLowOcr": self.scanned_or_low_ocr,
        }


@dataclass(frozen=True)
class PageRouteDecision:
    """Final executable routing decision for one page under active constraints."""

    page_number: int
    assessment: PageDifficultyAssessment
    selected_engine: EngineTier
    invoke_remote_ai: bool
    remote_profile: DocumentAIProfile | None
    estimated_latency_ms: float
    expected_gain_score: float
    roi_ratio: float
    degraded_from: EngineTier | None = None
    decision_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "pageNumber": self.page_number,
            "selectedEngine": self.selected_engine.value,
            "invokeRemoteAi": self.invoke_remote_ai,
            "remoteProfile": self.remote_profile.value if self.remote_profile else None,
            "estimatedLatencyMs": round(self.estimated_latency_ms, 1),
            "expectedGainScore": round(self.expected_gain_score, 2),
            "roiRatio": round(self.roi_ratio, 3),
            "degradedFrom": self.degraded_from.value if self.degraded_from else None,
            "decisionReason": self.decision_reason,
            "assessment": self.assessment.to_dict(),
        }


def _evaluate_native_text_quality(page: dict[str, Any]) -> tuple[float, list[str]]:
    """Score native PDF text usability in [0.0, 1.0] without mutating inputs."""
    reasons: list[str] = []
    if not bool(page.get("textExtractable", True)):
        reasons.append("non_extractable_native_text")
        return 0.0, reasons

    text = str(page.get("text") or page.get("rawText") or "")
    char_count = int(page.get("charCount") or len(text))
    if char_count <= 0:
        reasons.append("empty_native_text")
        return 0.0, reasons

    score = 1.0
    if bool(page.get("garbledNativeText")):
        score -= 0.75
        reasons.append("garbled_cmap_flag")

    if text:
        n = max(1, len(text))
        rep_hits = len(_REPLACEMENT_CHAR_RE.findall(text))
        pua_hits = len(_PUA_RE.findall(text))
        meaningful_hits = len(_CJK_OR_ALNUM_RE.findall(text))
        if rep_hits > 0:
            ratio = rep_hits / n
            score -= min(0.65, 0.25 + ratio * 2.5)
            reasons.append("replacement_or_control_chars")
        if pua_hits > 0:
            ratio = pua_hits / n
            score -= min(0.50, 0.20 + ratio * 2.0)
            reasons.append("pua_glyphs_present")
        if n >= 20 and (meaningful_hits / n) < 0.25:
            score -= 0.30
            reasons.append("low_meaningful_char_ratio")

    if page.get("puaNormalizations"):
        score -= 0.25
        reasons.append("pua_normalization_triggered")

    if char_count < 20 and (int(page.get("imageCount") or 0) > 0 or float(page.get("uncoveredImageRatio") or 0.0) > 0.15):
        score -= 0.55
        reasons.append("sparse_text_with_images")

    return max(0.0, min(1.0, score)), reasons


def assess_page_difficulty(
    page: dict[str, Any],
    *,
    diffs_on_page: list[dict[str, Any]] | None = None,
    uninspected_on_page: list[dict[str, Any]] | None = None,
    low_ocr_conf_threshold: float = 0.82,
) -> PageDifficultyAssessment:
    """Compute a transparent multi-factor difficulty profile for a single PDF page."""
    pno = int(page.get("pageNumber") or 0)
    factors: dict[str, float] = {}
    reasons: list[str] = []

    native_quality, text_reasons = _evaluate_native_text_quality(page)
    reasons.extend(text_reasons)

    # 1. CMap / ToUnicode anomalies (highest priority: native layer actively misleading)
    cmap_anomaly = bool(
        page.get("garbledNativeText")
        or "replacement_or_control_chars" in text_reasons
        or "pua_glyphs_present" in text_reasons
        or any(str(d.get("diffType") or "") == "font_encoding_cmap" for d in (diffs_on_page or []))
    )
    if cmap_anomaly:
        factors["cmap_anomaly"] = 45.0
        reasons.append("cmap_or_tounicode_anomaly")

    # 2. Scanned / image-only / hybrid / OCR failure / low OCR confidence
    needs_ocr = bool(page.get("needsOcr") or not page.get("textExtractable", True))
    needs_hybrid = bool(page.get("needsHybridOcr"))
    ocr_error = bool(page.get("ocrError"))
    uncovered_ratio = float(page.get("uncoveredImageRatio") or 0.0)

    ocr_blocks = page.get("ocrBlocks") or []
    confs = [
        float(b.get("confidence", b.get("score")))
        for b in ocr_blocks
        if isinstance(b, dict) and (b.get("confidence") is not None or b.get("score") is not None)
    ]
    avg_ocr_conf = (sum(confs) / len(confs)) if confs else None
    low_ocr_conf = avg_ocr_conf is not None and avg_ocr_conf < low_ocr_conf_threshold

    scanned_or_low_ocr = bool(needs_ocr or needs_hybrid or ocr_error or low_ocr_conf or uncovered_ratio >= 0.25)
    if ocr_error:
        factors["local_ocr_error"] = 40.0
        reasons.append("local_ocr_error")
    elif needs_ocr:
        factors["scanned_page"] = 38.0 if uncovered_ratio >= 0.50 else 32.0
        reasons.append("scanned_or_image_only_page")
    elif needs_hybrid or uncovered_ratio >= 0.25:
        factors["hybrid_image_region"] = 24.0
        reasons.append("hybrid_or_uncovered_image_region")

    if low_ocr_conf and avg_ocr_conf is not None:
        gap = max(0.0, low_ocr_conf_threshold - avg_ocr_conf)
        factors["low_ocr_confidence"] = min(30.0, 18.0 + gap * 45.0)
        reasons.append(f"low_ocr_conf:{avg_ocr_conf:.2f}")

    # 3. Complex tables, cross-page continuation, multi-column & abnormal layout
    tables = page.get("tables") or []
    table_error = bool(page.get("tableError"))
    table_uncertain = any(bool(t.get("boundaryUncertain")) for t in tables if isinstance(t, dict))
    has_merged_cells = any(bool(t.get("hasMergedCells") or t.get("mergedCells")) for t in tables if isinstance(t, dict))
    cross_page_table = bool(page.get("singleRowTableRegions") or page.get("crossPageTableContinuation"))
    column_count = int(page.get("columnCount") or 1)
    multi_column = column_count >= 2 or bool(page.get("multiColumn"))
    dense_vectors = int(page.get("drawingCount") or 0) >= 250 or bool(page.get("vectorOcclusion"))
    layout_health_issues = len(page.get("layoutHealthIssues") or [])

    complex_table_score = 0.0
    if table_error:
        complex_table_score += 28.0
        reasons.append("table_extraction_error")
    if table_uncertain or has_merged_cells:
        complex_table_score += 22.0
        reasons.append("complex_or_uncertain_table")
    elif len(tables) >= 2:
        complex_table_score += 14.0
        reasons.append("multi_table_page")
    if cross_page_table:
        complex_table_score += 14.0
        reasons.append("cross_page_table_continuation")
    if complex_table_score > 0:
        factors["complex_table"] = min(35.0, complex_table_score)

    layout_score = 0.0
    if multi_column:
        layout_score += 16.0
        reasons.append("multi_column_layout")
    if dense_vectors:
        layout_score += 12.0
        reasons.append("dense_vector_or_occlusion")
    if layout_health_issues > 0:
        layout_score += min(15.0, layout_health_issues * 5.0)
        reasons.append("layout_health_anomaly")
    if layout_score > 0:
        factors["abnormal_layout"] = min(28.0, layout_score)

    has_complex_table_or_layout = bool(
        table_error or table_uncertain or has_merged_cells or cross_page_table or multi_column or dense_vectors
    )

    # 4. Uninspected regions & substantive diff amplification
    if uninspected_on_page:
        factors["uninspected_region"] = 30.0
        reasons.append("uninspected_coverage_gap")

    has_substantive_diff = False
    has_table_or_numeric_diff = False
    for d in diffs_on_page or []:
        if not isinstance(d, dict):
            continue
        dtype = str(d.get("diffType") or "")
        if dtype in {"table_data", "numeric", "business_content", "text"}:
            has_substantive_diff = True
        if dtype in {"table_data", "numeric"} or bool((d.get("evidence") or {}).get("hasOcrSource")):
            has_table_or_numeric_diff = True

    if has_table_or_numeric_diff and (scanned_or_low_ocr or has_complex_table_or_layout or cmap_anomaly):
        factors["high_value_diff_corroboration"] = 18.0
        reasons.append("numeric_or_table_diff_on_difficult_page")
    elif has_substantive_diff and (scanned_or_low_ocr or cmap_anomaly):
        factors["diff_corroboration"] = 10.0
        reasons.append("diff_on_non_native_page")

    # 5. Insurance critical content bonus (only amplifies already non-trivial pages)
    ocr_joined = " ".join(str(b.get("text") or "") for b in ocr_blocks if isinstance(b, dict))
    page_text = f"{page.get('text') or page.get('rawText') or ''} {ocr_joined}"
    has_insurance_critical = bool(
        page.get("hasInsuranceCriticalContent") or _INSURANCE_CRITICAL_KEYWORDS_RE.search(page_text)
    )
    if has_insurance_critical and sum(factors.values()) >= 20.0:
        factors["insurance_critical_domain"] = 10.0
        reasons.append("insurance_critical_section")

    raw_total = sum(factors.values())
    difficulty_score = max(0.0, min(100.0, raw_total))

    if difficulty_score >= 70.0:
        priority_tier = "P0_CRITICAL"
    elif difficulty_score >= 45.0:
        priority_tier = "P1_HIGH"
    elif difficulty_score >= 25.0:
        priority_tier = "P2_MODERATE"
    else:
        priority_tier = "P3_CLEAN"

    # Ideal engine selection (prior to runtime profile/availability/budget gating)
    if difficulty_score < 20.0 and native_quality >= 0.85 and not scanned_or_low_ocr and not has_complex_table_or_layout:
        ideal_engine = EngineTier.NATIVE_PDF
    elif has_complex_table_or_layout and (
        table_error or table_uncertain or has_merged_cells or multi_column or scanned_or_low_ocr
    ):
        ideal_engine = EngineTier.PADDLE_VL_1_8
    elif cmap_anomaly or ocr_error or low_ocr_conf or (needs_ocr and difficulty_score >= 35.0):
        ideal_engine = EngineTier.PADDLE_PP_OCRV5
    elif scanned_or_low_ocr:
        ideal_engine = EngineTier.LOCAL_OCR
    else:
        ideal_engine = EngineTier.NATIVE_PDF

    dedup_reasons = list(dict.fromkeys(reasons))
    return PageDifficultyAssessment(
        page_number=pno,
        native_text_quality=native_quality,
        difficulty_score=difficulty_score,
        priority_tier=priority_tier,
        factors=factors,
        reasons=dedup_reasons,
        ideal_engine=ideal_engine,
        has_insurance_critical_content=has_insurance_critical,
        has_complex_table_or_layout=has_complex_table_or_layout,
        cmap_anomaly=cmap_anomaly,
        scanned_or_low_ocr=scanned_or_low_ocr,
    )


def plan_document_routing(
    pages: list[dict[str, Any]],
    *,
    policy: RoutingPolicyConfig,
    diffs: list[dict[str, Any]] | None = None,
    uninspected_regions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Produce a cost-aware, Fail-Closed per-page routing plan for a PDF document.

    Never switches remote profiles automatically; degrades safely to local OCR / native
    when remote AI is OFF, unhealthy, profile-mismatched, batch-blocked, or over budget.
    """
    diffs_by_page: dict[int, list[dict[str, Any]]] = {}
    for d in diffs or []:
        if not isinstance(d, dict):
            continue
        for k in ("oldPage", "newPage", "page"):
            pno = int(d.get(k) or 0)
            if pno > 0:
                diffs_by_page.setdefault(pno, []).append(d)

    uninspected_by_page: dict[int, list[dict[str, Any]]] = {}
    for r in uninspected_regions or []:
        if not isinstance(r, dict):
            continue
        pno = int(r.get("page") or r.get("oldPage") or r.get("newPage") or 0)
        if pno > 0:
            uninspected_by_page.setdefault(pno, []).append(r)

    assessments = [
        assess_page_difficulty(
            p,
            diffs_on_page=diffs_by_page.get(int(p.get("pageNumber") or 0), []),
            uninspected_on_page=uninspected_by_page.get(int(p.get("pageNumber") or 0), []),
            low_ocr_conf_threshold=policy.low_ocr_conf_threshold,
        )
        for p in pages
        if int(p.get("pageNumber") or 0) > 0
    ]

    # Sort candidates by descending difficulty score, then ascending page number for deterministic budget allocation
    ranked = sorted(assessments, key=lambda a: (-a.difficulty_score, a.page_number))

    remote_globally_blocked_reason = ""
    if policy.document_ai_mode == DocumentAIMode.OFF:
        remote_globally_blocked_reason = "document_ai_off"
    elif policy.is_batch and not policy.batch_allowed:
        remote_globally_blocked_reason = "batch_isolation_blocked"
    elif policy.remote_busy_uncertain:
        remote_globally_blocked_reason = "remote_busy_fail_closed"
    elif policy.circuit_open:
        remote_globally_blocked_reason = "circuit_breaker_open"
    elif not policy.remote_healthy:
        remote_globally_blocked_reason = "remote_unhealthy_or_unreachable"

    budget = policy.budget
    remaining_pages = max(0, int(budget.max_ai_pages_per_doc))
    remaining_latency_ms = max(0.0, float(budget.max_extra_latency_ms))
    decisions_by_page: dict[int, PageRouteDecision] = {}

    for a in ranked:
        local_fallback = EngineTier.LOCAL_OCR if (a.scanned_or_low_ocr or a.cmap_anomaly) else EngineTier.NATIVE_PDF

        if a.ideal_engine in {EngineTier.NATIVE_PDF, EngineTier.LOCAL_OCR}:
            decisions_by_page[a.page_number] = PageRouteDecision(
                page_number=a.page_number,
                assessment=a,
                selected_engine=a.ideal_engine,
                invoke_remote_ai=False,
                remote_profile=None,
                estimated_latency_ms=0.0,
                expected_gain_score=0.0,
                roi_ratio=0.0,
                decision_reason="local_engine_sufficient",
            )
            continue

        # Remote candidate page
        desired_profile = (
            DocumentAIProfile.VL if a.ideal_engine == EngineTier.PADDLE_VL_1_8 else DocumentAIProfile.LIGHTWEIGHT
        )

        if remote_globally_blocked_reason:
            decisions_by_page[a.page_number] = PageRouteDecision(
                page_number=a.page_number,
                assessment=a,
                selected_engine=local_fallback,
                invoke_remote_ai=False,
                remote_profile=None,
                estimated_latency_ms=0.0,
                expected_gain_score=a.difficulty_score,
                roi_ratio=0.0,
                degraded_from=a.ideal_engine,
                decision_reason=f"degraded:{remote_globally_blocked_reason}",
            )
            continue

        # Strict mutual-exclusion profile rule: never auto-switch remote profile!
        active_profile = policy.active_remote_profile
        target_engine: EngineTier | None = None
        target_profile: DocumentAIProfile | None = None
        degraded_from: EngineTier | None = None
        note = ""

        if desired_profile == active_profile:
            target_engine = a.ideal_engine
            target_profile = active_profile
        elif desired_profile == DocumentAIProfile.VL and active_profile == DocumentAIProfile.LIGHTWEIGHT:
            # Safe downgrade: use active lightweight PP-OCRv5 for text corroboration if still high-value
            if a.difficulty_score >= budget.min_score_for_lightweight and (a.scanned_or_low_ocr or a.cmap_anomaly):
                target_engine = EngineTier.PADDLE_PP_OCRV5
                target_profile = DocumentAIProfile.LIGHTWEIGHT
                degraded_from = EngineTier.PADDLE_VL_1_8
                note = "profile_mismatch_downgraded_vl_to_active_lightweight"
            else:
                decisions_by_page[a.page_number] = PageRouteDecision(
                    page_number=a.page_number,
                    assessment=a,
                    selected_engine=local_fallback,
                    invoke_remote_ai=False,
                    remote_profile=None,
                    estimated_latency_ms=0.0,
                    expected_gain_score=a.difficulty_score,
                    roi_ratio=0.0,
                    degraded_from=a.ideal_engine,
                    decision_reason="degraded:profile_mismatch_requires_vl_active_is_lightweight",
                )
                continue
        else:
            # Desired lightweight, but active remote profile is heavy VL -> only escalate if high difficulty & async
            if a.difficulty_score >= budget.min_score_for_vl and (not policy.is_sync_interactive or policy.vl_allowed_in_sync):
                target_engine = EngineTier.PADDLE_VL_1_8
                target_profile = DocumentAIProfile.VL
                note = "using_active_vl_for_high_difficulty_page"
            else:
                decisions_by_page[a.page_number] = PageRouteDecision(
                    page_number=a.page_number,
                    assessment=a,
                    selected_engine=local_fallback,
                    invoke_remote_ai=False,
                    remote_profile=None,
                    estimated_latency_ms=0.0,
                    expected_gain_score=a.difficulty_score,
                    roi_ratio=0.0,
                    degraded_from=a.ideal_engine,
                    decision_reason="degraded:profile_mismatch_active_vl_too_costly_for_page",
                )
                continue

        # Sync guard for VL
        if target_profile == DocumentAIProfile.VL and policy.is_sync_interactive and not policy.vl_allowed_in_sync:
            decisions_by_page[a.page_number] = PageRouteDecision(
                page_number=a.page_number,
                assessment=a,
                selected_engine=local_fallback,
                invoke_remote_ai=False,
                remote_profile=None,
                estimated_latency_ms=0.0,
                expected_gain_score=a.difficulty_score,
                roi_ratio=0.0,
                degraded_from=target_engine,
                decision_reason="degraded:vl_blocked_in_sync_interactive",
            )
            continue

        # Cost-benefit & budget gate
        min_score = budget.min_score_for_vl if target_profile == DocumentAIProfile.VL else budget.min_score_for_lightweight
        est_ms = (
            budget.estimated_vl_ms_per_page
            if target_profile == DocumentAIProfile.VL
            else budget.estimated_pp_ocrv5_ms_per_page
        )
        # Normalized cost units: lightweight ~= 10, VL ~= 80 (reflecting 4C8G pure CPU cost)
        cost_units = 80.0 if target_profile == DocumentAIProfile.VL else 10.0
        roi = a.difficulty_score / cost_units

        if a.difficulty_score < min_score or roi < budget.min_roi_ratio:
            decisions_by_page[a.page_number] = PageRouteDecision(
                page_number=a.page_number,
                assessment=a,
                selected_engine=local_fallback,
                invoke_remote_ai=False,
                remote_profile=None,
                estimated_latency_ms=0.0,
                expected_gain_score=a.difficulty_score,
                roi_ratio=roi,
                degraded_from=target_engine,
                decision_reason="skipped:below_cost_benefit_threshold",
            )
            continue

        if remaining_pages <= 0 or est_ms > remaining_latency_ms:
            decisions_by_page[a.page_number] = PageRouteDecision(
                page_number=a.page_number,
                assessment=a,
                selected_engine=local_fallback,
                invoke_remote_ai=False,
                remote_profile=None,
                estimated_latency_ms=0.0,
                expected_gain_score=a.difficulty_score,
                roi_ratio=roi,
                degraded_from=target_engine,
                decision_reason="degraded:resource_or_latency_budget_exhausted",
            )
            continue

        remaining_pages -= 1
        remaining_latency_ms -= est_ms
        decisions_by_page[a.page_number] = PageRouteDecision(
            page_number=a.page_number,
            assessment=a,
            selected_engine=target_engine,
            invoke_remote_ai=True,
            remote_profile=target_profile,
            estimated_latency_ms=est_ms,
            expected_gain_score=a.difficulty_score,
            roi_ratio=roi,
            degraded_from=degraded_from,
            decision_reason=note or "routed_to_remote_document_ai",
        )

    ordered_decisions = [decisions_by_page[pno] for pno in sorted(decisions_by_page)]
    remote_selected = [d for d in ordered_decisions if d.invoke_remote_ai]
    return {
        "totalPages": len(ordered_decisions),
        "remoteSelectedPages": [d.page_number for d in remote_selected],
        "remoteSelectedCount": len(remote_selected),
        "estimatedExtraLatencyMs": round(sum(d.estimated_latency_ms for d in remote_selected), 1),
        "remoteGloballyBlockedReason": remote_globally_blocked_reason or None,
        "activeRemoteProfile": policy.active_remote_profile.value,
        "documentAiMode": policy.document_ai_mode.value,
        "decisions": [d.to_dict() for d in ordered_decisions],
    }

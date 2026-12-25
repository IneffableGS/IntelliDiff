"""Multi-Engine Read-Only Evidence Alignment, Cross-Verification & Credibility Engine (Phase 4A).

Strict authority & isolation invariants:
- Pure read-only advisory analysis across `native_pdf`, `local_ocr`, `paddle_pp_ocrv5`,
  and `paddleocr_vl_1_8`.
- NEVER mutates deterministic `verdict`, `verdictCode`, `diffs`, or `coreChecks`.
- NEVER auto-dismisses deterministic differences or promotes degraded AI output to consistent.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from enum import Enum
from typing import Any

from app.services.document_ai.strategy.insurance_domain import (
    compare_critical_numeric_tokens,
    extract_critical_numeric_tokens,
)


class EngineSource(str, Enum):
    NATIVE_PDF = "native_pdf"
    LOCAL_OCR = "local_ocr"
    PADDLE_PP_OCRV5 = "paddle_pp_ocrv5"
    PADDLE_VL_1_8 = "paddleocr_vl_1_8"


class CrossVerificationStatus(str, Enum):
    AGREED = "AGREED"
    CONFLICTED = "CONFLICTED"
    MISSING = "MISSING"
    UNCERTAIN = "UNCERTAIN"


class ReviewPriority(str, Enum):
    P0_IMMEDIATE = "P0_IMMEDIATE"
    P1_HIGH = "P1_HIGH"
    P2_STANDARD = "P2_STANDARD"
    P3_LOW = "P3_LOW"


@dataclass(frozen=True)
class NormalizedEvidenceUnit:
    """Standardized evidence unit across native PDF, local OCR, PP-OCRv5, and PaddleOCR-VL-1.8."""

    unit_id: str
    source: EngineSource
    unit_kind: str  # text | table_cell | table
    page_no: int
    text: str
    bbox: list[float] | None = None  # [x0, y0, x1, y1]
    confidence: float | None = None
    numeric_tokens: tuple[str, ...] = ()
    row_index: int | None = None
    col_index: int | None = None
    garbled_or_degraded: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "unitId": self.unit_id,
            "source": self.source.value,
            "unitKind": self.unit_kind,
            "pageNo": self.page_no,
            "text": self.text,
            "bbox": self.bbox,
            "confidence": self.confidence,
            "numericTokens": list(self.numeric_tokens),
            "rowIndex": self.row_index,
            "colIndex": self.col_index,
            "garbledOrDegraded": self.garbled_or_degraded,
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True)
class AlignedEvidenceItem:
    page_no: int
    unit_kind: str
    status: CrossVerificationStatus
    baseline_unit: NormalizedEvidenceUnit | None
    auxiliary_unit: NormalizedEvidenceUnit | None
    text_similarity: float
    bbox_iou: float | None
    numeric_conflict: bool
    numeric_only_baseline: list[str]
    numeric_only_auxiliary: list[str]
    credibility_score: float
    review_priority: ReviewPriority
    risk_flags: list[str]
    rationale: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "pageNo": self.page_no,
            "unitKind": self.unit_kind,
            "status": self.status.value,
            "baseline": self.baseline_unit.to_dict() if self.baseline_unit else None,
            "auxiliary": self.auxiliary_unit.to_dict() if self.auxiliary_unit else None,
            "textSimilarity": round(self.text_similarity, 4),
            "bboxIou": round(self.bbox_iou, 4) if self.bbox_iou is not None else None,
            "numericConflict": self.numeric_conflict,
            "numericOnlyBaseline": list(self.numeric_only_baseline),
            "numericOnlyAuxiliary": list(self.numeric_only_auxiliary),
            "credibilityScore": round(self.credibility_score, 4),
            "reviewPriority": self.review_priority.value,
            "riskFlags": list(self.risk_flags),
            "rationale": self.rationale,
        }


@dataclass(frozen=True)
class CrossVerificationReport:
    page_no: int
    baseline_sources: list[str]
    auxiliary_sources: list[str]
    summary_counts: dict[str, int]
    overall_review_priority: ReviewPriority
    credibility_by_source: dict[str, float]
    risk_alerts: list[dict[str, Any]]
    items: list[AlignedEvidenceItem]
    authoritative_verdict_mutated: bool = False
    authoritative_diffs_mutated: bool = False
    authoritative_core_checks_mutated: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "pageNo": self.page_no,
            "baselineSources": list(self.baseline_sources),
            "auxiliarySources": list(self.auxiliary_sources),
            "summaryCounts": dict(self.summary_counts),
            "overallReviewPriority": self.overall_review_priority.value,
            "credibilityBySource": {k: round(v, 4) for k, v in self.credibility_by_source.items()},
            "riskAlerts": list(self.risk_alerts),
            "items": [it.to_dict() for it in self.items],
            "authoritativeVerdictMutated": self.authoritative_verdict_mutated,
            "authoritativeDiffsMutated": self.authoritative_diffs_mutated,
            "authoritativeCoreChecksMutated": self.authoritative_core_checks_mutated,
        }


_WS_RE = re.compile(r"\s+")
_HTML_TR_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.IGNORECASE | re.DOTALL)
_HTML_CELL_RE = re.compile(r"<t[hd][^>]*>(.*?)</t[hd]>", re.IGNORECASE | re.DOTALL)
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _clean_text(raw: str) -> str:
    return _WS_RE.sub(" ", str(raw or "").strip())


def _normalize_bbox(raw: Any) -> list[float] | None:
    if isinstance(raw, (list, tuple)) and len(raw) == 4:
        try:
            x0, y0, x1, y1 = (float(v) for v in raw)
            return [round(min(x0, x1), 2), round(min(y0, y1), 2), round(max(x0, x1), 2), round(max(y0, y1), 2)]
        except (TypeError, ValueError):
            return None
    if isinstance(raw, dict):
        keys = ("x0", "y0", "x1", "y1")
        if all(k in raw for k in keys):
            return _normalize_bbox([raw["x0"], raw["y0"], raw["x1"], raw["y1"]])
    return None


def _compute_bbox_iou(a: list[float] | None, b: list[float] | None) -> float | None:
    if a is None or b is None:
        return None
    ix0 = max(a[0], b[0])
    iy0 = max(a[1], b[1])
    ix1 = min(a[2], b[2])
    iy1 = min(a[3], b[3])
    iw = max(0.0, ix1 - ix0)
    ih = max(0.0, iy1 - iy0)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    area_a = max(0.0, (a[2] - a[0]) * (a[3] - a[1]))
    area_b = max(0.0, (b[2] - b[0]) * (b[3] - b[1]))
    union = area_a + area_b - inter
    return (inter / union) if union > 0.0 else 0.0


def _parse_table_rows(table_obj: dict[str, Any]) -> list[list[str]]:
    rows = table_obj.get("rows")
    if isinstance(rows, list) and rows:
        out: list[list[str]] = []
        for r in rows:
            if isinstance(r, list):
                out.append([_clean_text(str(c or "")) for c in r])
        if out:
            return out

    html = str(table_obj.get("html") or "")
    if html and "<tr" in html.lower():
        parsed_rows: list[list[str]] = []
        for tr_match in _HTML_TR_RE.finditer(html):
            cells = [_clean_text(_HTML_TAG_RE.sub("", c.group(1))) for c in _HTML_CELL_RE.finditer(tr_match.group(1))]
            if cells:
                parsed_rows.append(cells)
        if parsed_rows:
            return parsed_rows

    md = str(table_obj.get("markdown") or "")
    if md and "|" in md:
        parsed_md: list[list[str]] = []
        for line in md.splitlines():
            s = line.strip()
            if not s or "|" not in s:
                continue
            parts = [_clean_text(p) for p in s.strip("|").split("|")]
            if parts and all(re.fullmatch(r"[:\-\s]+", p or "-") for p in parts):
                continue
            if parts:
                parsed_md.append(parts)
        if parsed_md:
            return parsed_md
    return []


def normalize_deterministic_page_evidence(page: dict[str, Any]) -> list[NormalizedEvidenceUnit]:
    """Normalize deterministic page dict (native PDF text, local OCR blocks, tables) into canonical units."""
    pno = int(page.get("pageNumber") or 1)
    garbled = bool(page.get("garbledNativeText"))
    units: list[NormalizedEvidenceUnit] = []

    # 1. Native blocks or lines
    native_blocks = page.get("blocks") or page.get("lines") or []
    if isinstance(native_blocks, list) and native_blocks:
        for idx, blk in enumerate(native_blocks):
            if not isinstance(blk, dict):
                continue
            txt = _clean_text(str(blk.get("text") or ""))
            if not txt:
                continue
            units.append(
                NormalizedEvidenceUnit(
                    unit_id=f"native-P{pno}-B{idx}",
                    source=EngineSource.NATIVE_PDF,
                    unit_kind="text",
                    page_no=pno,
                    text=txt,
                    bbox=_normalize_bbox(blk.get("bbox")),
                    confidence=0.35 if garbled else 0.99,
                    numeric_tokens=tuple(extract_critical_numeric_tokens(txt)),
                    garbled_or_degraded=garbled,
                )
            )
    else:
        raw_txt = str(page.get("text") or page.get("rawText") or "")
        for idx, raw_line in enumerate(raw_txt.splitlines()):
            txt = _clean_text(raw_line)
            if not txt:
                continue
            units.append(
                NormalizedEvidenceUnit(
                    unit_id=f"native-P{pno}-L{idx}",
                    source=EngineSource.NATIVE_PDF,
                    unit_kind="text",
                    page_no=pno,
                    text=txt,
                    bbox=None,
                    confidence=0.35 if garbled else 0.99,
                    numeric_tokens=tuple(extract_critical_numeric_tokens(txt)),
                    garbled_or_degraded=garbled,
                )
            )

    # 2. Local OCR blocks
    ocr_err = bool(page.get("ocrError"))
    for idx, oblk in enumerate(page.get("ocrBlocks") or []):
        if not isinstance(oblk, dict):
            continue
        txt = _clean_text(str(oblk.get("text") or ""))
        if not txt:
            continue
        raw_conf = oblk.get("confidence", oblk.get("score"))
        conf = float(raw_conf) if raw_conf is not None else 0.75
        units.append(
            NormalizedEvidenceUnit(
                unit_id=f"local-ocr-P{pno}-B{idx}",
                source=EngineSource.LOCAL_OCR,
                unit_kind="text",
                page_no=pno,
                text=txt,
                bbox=_normalize_bbox(oblk.get("bbox")),
                confidence=round(conf, 4),
                numeric_tokens=tuple(extract_critical_numeric_tokens(txt)),
                garbled_or_degraded=(ocr_err or conf < 0.70),
            )
        )

    # 3. Tables (expanded to cell units for exact cell-level cross-verification)
    for t_idx, tbl in enumerate(page.get("tables") or []):
        if not isinstance(tbl, dict):
            continue
        rows = _parse_table_rows(tbl)
        uncertain = bool(tbl.get("boundaryUncertain") or page.get("tableError"))
        tbl_bbox = _normalize_bbox(tbl.get("bbox"))
        for r_idx, row in enumerate(rows):
            for c_idx, cell in enumerate(row):
                if not cell:
                    continue
                units.append(
                    NormalizedEvidenceUnit(
                        unit_id=f"native-P{pno}-T{t_idx}-R{r_idx}C{c_idx}",
                        source=EngineSource.NATIVE_PDF,
                        unit_kind="table_cell",
                        page_no=pno,
                        text=cell,
                        bbox=tbl_bbox,
                        confidence=0.60 if uncertain else 0.95,
                        numeric_tokens=tuple(extract_critical_numeric_tokens(cell)),
                        row_index=r_idx,
                        col_index=c_idx,
                        garbled_or_degraded=uncertain,
                        metadata={"tableIndex": t_idx},
                    )
                )

    return units


def normalize_document_ai_evidence(
    doc_ai_result: dict[str, Any],
    *,
    default_page_no: int = 1,
) -> list[NormalizedEvidenceUnit]:
    """Normalize a DocumentAIResult dict (`to_dict()` or DB overlay entry) into canonical units."""
    profile = str(doc_ai_result.get("profile") or "lightweight").strip().lower()
    src = EngineSource.PADDLE_VL_1_8 if profile == "vl" else EngineSource.PADDLE_PP_OCRV5
    degraded = bool(doc_ai_result.get("degraded")) or not bool(doc_ai_result.get("ok", True))
    units: list[NormalizedEvidenceUnit] = []

    for pg in doc_ai_result.get("pages") or []:
        if not isinstance(pg, dict):
            continue
        pno = int(pg.get("pageNo") or default_page_no)
        for idx, blk in enumerate(pg.get("textBlocks") or []):
            if not isinstance(blk, dict):
                continue
            txt = _clean_text(str(blk.get("text") or ""))
            if not txt:
                continue
            raw_conf = blk.get("confidence")
            conf = float(raw_conf) if raw_conf is not None else (0.85 if not degraded else 0.50)
            units.append(
                NormalizedEvidenceUnit(
                    unit_id=f"{src.value}-P{pno}-B{idx}",
                    source=src,
                    unit_kind="text",
                    page_no=pno,
                    text=txt,
                    bbox=_normalize_bbox(blk.get("bbox")),
                    confidence=round(conf, 4),
                    numeric_tokens=tuple(extract_critical_numeric_tokens(txt)),
                    garbled_or_degraded=(degraded or conf < 0.70),
                    metadata={"blockType": blk.get("blockType") or "text"},
                )
            )
        for t_idx, tbl in enumerate(pg.get("tables") or []):
            if not isinstance(tbl, dict):
                continue
            rows = _parse_table_rows(tbl)
            raw_conf = tbl.get("confidence")
            conf = float(raw_conf) if raw_conf is not None else (0.88 if not degraded else 0.50)
            tbl_bbox = _normalize_bbox(tbl.get("bbox"))
            for r_idx, row in enumerate(rows):
                for c_idx, cell in enumerate(row):
                    if not cell:
                        continue
                    units.append(
                        NormalizedEvidenceUnit(
                            unit_id=f"{src.value}-P{pno}-T{t_idx}-R{r_idx}C{c_idx}",
                            source=src,
                            unit_kind="table_cell",
                            page_no=pno,
                            text=cell,
                            bbox=tbl_bbox,
                            confidence=round(conf, 4),
                            numeric_tokens=tuple(extract_critical_numeric_tokens(cell)),
                            row_index=r_idx,
                            col_index=c_idx,
                            garbled_or_degraded=degraded,
                            metadata={"tableIndex": t_idx},
                        )
                    )
    return units


def _pair_score(a: NormalizedEvidenceUnit, b: NormalizedEvidenceUnit) -> tuple[float, float, float | None]:
    if a.unit_kind != b.unit_kind:
        return -1.0, 0.0, None
    sim = SequenceMatcher(None, a.text.lower(), b.text.lower()).ratio()
    iou = _compute_bbox_iou(a.bbox, b.bbox)
    if a.unit_kind == "table_cell":
        if a.row_index is not None and b.row_index is not None and a.col_index is not None and b.col_index is not None:
            if a.row_index == b.row_index and a.col_index == b.col_index:
                return 0.65 + 0.35 * sim, sim, iou
            return -1.0, sim, iou
    if iou is not None and iou > 0.0:
        return 0.55 * iou + 0.45 * sim, sim, iou
    return sim, sim, iou


def _source_credibility(units: list[NormalizedEvidenceUnit]) -> dict[str, float]:
    buckets: dict[str, list[float]] = {}
    for u in units:
        base = u.confidence if u.confidence is not None else 0.75
        if u.garbled_or_degraded:
            base = min(base, 0.45)
        buckets.setdefault(u.source.value, []).append(base)
    return {src: (sum(vals) / len(vals)) for src, vals in buckets.items() if vals}


def cross_verify_page_evidence(
    *,
    page_no: int,
    baseline_units: list[NormalizedEvidenceUnit],
    auxiliary_units: list[NormalizedEvidenceUnit],
    ai_degraded: bool = False,
    ai_degrade_reason: str = "",
) -> CrossVerificationReport:
    """Align & cross-verify baseline (native/local OCR) units against auxiliary (Paddle) units.

    Read-only advisory analysis: classifies each aligned pair into AGREED / CONFLICTED /
    MISSING / UNCERTAIN, detects numeric/table conflicts & potential missed-diff risks,
    and ranks human review priority without ever mutating deterministic verdicts.
    """
    matched_aux: set[int] = set()
    items: list[AlignedEvidenceItem] = []
    risk_alerts: list[dict[str, Any]] = []

    if ai_degraded:
        risk_alerts.append(
            {
                "code": "ai_degraded_fallback",
                "severity": "warning",
                "pageNo": page_no,
                "message": f"辅助模型存在降级（{ai_degrade_reason or 'degraded'}），仅保留确定性引擎结果并建议人工抽检。",
            }
        )

    for b_unit in baseline_units:
        best_idx = -1
        best_score = -1.0
        best_sim = 0.0
        best_iou: float | None = None
        for idx, a_unit in enumerate(auxiliary_units):
            if idx in matched_aux:
                continue
            sc, sim, iou = _pair_score(b_unit, a_unit)
            if sc > best_score:
                best_score = sc
                best_sim = sim
                best_iou = iou
                best_idx = idx

        min_match_threshold = 0.50 if b_unit.unit_kind == "table_cell" else 0.38
        if best_idx >= 0 and best_score >= min_match_threshold:
            matched_aux.add(best_idx)
            a_unit = auxiliary_units[best_idx]
            num_diff = compare_critical_numeric_tokens(b_unit.text, a_unit.text)
            risk_flags: list[str] = []

            if b_unit.garbled_or_degraded and b_unit.source == EngineSource.NATIVE_PDF:
                risk_flags.append("cmap_corrupted_native_text")
            if a_unit.garbled_or_degraded or (a_unit.confidence is not None and a_unit.confidence < 0.72):
                risk_flags.append("low_auxiliary_confidence")
            if b_unit.confidence is not None and b_unit.confidence < 0.72:
                risk_flags.append("low_baseline_confidence")
            if num_diff.has_conflict:
                risk_flags.append("critical_numeric_conflict")
                if b_unit.unit_kind == "table_cell":
                    risk_flags.append("table_cell_numeric_mismatch")

            if num_diff.has_conflict:
                status = CrossVerificationStatus.CONFLICTED
                priority = ReviewPriority.P0_IMMEDIATE
                rationale = (
                    f"基线({b_unit.source.value})与辅助({a_unit.source.value})存在关键数字/单位冲突："
                    f"{num_diff.only_in_source_a} vs {num_diff.only_in_source_b}"
                )
            elif best_sim >= 0.92 and not b_unit.garbled_or_degraded and not a_unit.garbled_or_degraded:
                status = CrossVerificationStatus.AGREED
                priority = ReviewPriority.P3_LOW
                rationale = "多引擎文本与关键数字一致，交叉印证可信度高。"
            elif b_unit.garbled_or_degraded or a_unit.garbled_or_degraded or ai_degraded:
                status = CrossVerificationStatus.UNCERTAIN
                priority = ReviewPriority.P1_HIGH
                rationale = "存在原生乱码或低置信度/降级识别信号，判定为不确定并建议人工复核。"
            elif best_sim < 0.78:
                status = CrossVerificationStatus.CONFLICTED
                priority = ReviewPriority.P1_HIGH if b_unit.unit_kind == "table_cell" else ReviewPriority.P2_STANDARD
                rationale = f"基线与辅助文本存在明显分歧（相似度 {best_sim:.2f}），建议核对原件。"
            else:
                status = CrossVerificationStatus.UNCERTAIN
                priority = ReviewPriority.P2_STANDARD
                rationale = f"文本存在轻微差异（相似度 {best_sim:.2f}），保留人工复核提示。"

            base_conf = b_unit.confidence if b_unit.confidence is not None else 0.80
            aux_conf = a_unit.confidence if a_unit.confidence is not None else 0.80
            credibility = (
                min(1.0, (base_conf + aux_conf) / 2.0 + (0.05 if status == CrossVerificationStatus.AGREED else -0.15))
                if not (b_unit.garbled_or_degraded or a_unit.garbled_or_degraded)
                else min(base_conf, aux_conf, 0.55)
            )
            credibility = max(0.0, min(1.0, credibility))

            items.append(
                AlignedEvidenceItem(
                    page_no=page_no,
                    unit_kind=b_unit.unit_kind,
                    status=status,
                    baseline_unit=b_unit,
                    auxiliary_unit=a_unit,
                    text_similarity=best_sim,
                    bbox_iou=best_iou,
                    numeric_conflict=num_diff.has_conflict,
                    numeric_only_baseline=num_diff.only_in_source_a,
                    numeric_only_auxiliary=num_diff.only_in_source_b,
                    credibility_score=credibility,
                    review_priority=priority,
                    risk_flags=risk_flags,
                    rationale=rationale,
                )
            )
            if num_diff.has_conflict:
                risk_alerts.append(
                    {
                        "code": "potential_missed_or_conflicting_numeric_diff",
                        "severity": "high",
                        "pageNo": page_no,
                        "unitKind": b_unit.unit_kind,
                        "baselineText": b_unit.text[:160],
                        "auxiliaryText": a_unit.text[:160],
                        "message": rationale,
                    }
                )
        else:
            # Present in baseline but missing in auxiliary
            status = CrossVerificationStatus.UNCERTAIN if ai_degraded else CrossVerificationStatus.MISSING
            priority = ReviewPriority.P1_HIGH if b_unit.numeric_tokens else ReviewPriority.P2_STANDARD
            items.append(
                AlignedEvidenceItem(
                    page_no=page_no,
                    unit_kind=b_unit.unit_kind,
                    status=status,
                    baseline_unit=b_unit,
                    auxiliary_unit=None,
                    text_similarity=0.0,
                    bbox_iou=None,
                    numeric_conflict=False,
                    numeric_only_baseline=list(b_unit.numeric_tokens),
                    numeric_only_auxiliary=[],
                    credibility_score=0.50 if not b_unit.garbled_or_degraded else 0.30,
                    review_priority=priority,
                    risk_flags=["missing_in_auxiliary"],
                    rationale="基线检出内容在辅助模型输出中未对齐（可能为辅助漏检或版面裁切）。",
                )
            )

    # Units present ONLY in auxiliary (potential missed detection in baseline / scanned text recovery!)
    for idx, a_unit in enumerate(auxiliary_units):
        if idx in matched_aux:
            continue
        has_nums = bool(a_unit.numeric_tokens)
        priority = ReviewPriority.P0_IMMEDIATE if has_nums else ReviewPriority.P1_HIGH
        risk_flags = ["auxiliary_only_evidence", "potential_baseline_omission"]
        if has_nums:
            risk_flags.append("auxiliary_only_numeric_content")
        rationale = "辅助模型检出但基线未覆盖的内容（可能存在扫描/乱码/复杂表格潜在漏检风险），建议优先人工复核。"
        items.append(
            AlignedEvidenceItem(
                page_no=page_no,
                unit_kind=a_unit.unit_kind,
                status=CrossVerificationStatus.MISSING,
                baseline_unit=None,
                auxiliary_unit=a_unit,
                text_similarity=0.0,
                bbox_iou=None,
                numeric_conflict=has_nums,
                numeric_only_baseline=[],
                numeric_only_auxiliary=list(a_unit.numeric_tokens),
                credibility_score=round(a_unit.confidence or 0.70, 4),
                review_priority=priority,
                risk_flags=risk_flags,
                rationale=rationale,
            )
        )
        risk_alerts.append(
            {
                "code": "potential_baseline_omission",
                "severity": "high" if has_nums else "medium",
                "pageNo": page_no,
                "unitKind": a_unit.unit_kind,
                "auxiliaryText": a_unit.text[:160],
                "message": rationale,
            }
        )

    counts = {st.value: 0 for st in CrossVerificationStatus}
    for it in items:
        counts[it.status.value] += 1

    priority_rank = {
        ReviewPriority.P0_IMMEDIATE: 0,
        ReviewPriority.P1_HIGH: 1,
        ReviewPriority.P2_STANDARD: 2,
        ReviewPriority.P3_LOW: 3,
    }
    overall_priority = (
        min((it.review_priority for it in items), key=lambda p: priority_rank[p])
        if items
        else (ReviewPriority.P1_HIGH if ai_degraded else ReviewPriority.P3_LOW)
    )

    return CrossVerificationReport(
        page_no=page_no,
        baseline_sources=sorted({u.source.value for u in baseline_units}),
        auxiliary_sources=sorted({u.source.value for u in auxiliary_units}),
        summary_counts=counts,
        overall_review_priority=overall_priority,
        credibility_by_source=_source_credibility([*baseline_units, *auxiliary_units]),
        risk_alerts=risk_alerts,
        items=items,
        authoritative_verdict_mutated=False,
        authoritative_diffs_mutated=False,
        authoritative_core_checks_mutated=False,
    )

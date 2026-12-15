"""Unified Multi-Format Comparison Result Protocol (`unified-diff-protocol-v1.0`).

Pure-Python implementation with zero third-party runtime dependencies.
Enforces ADR-0001 invariants:
- Explicit protocolVersion (`unified-diff-protocol-v1.0`).
- Stable difference IDs & explicit Provenance on every UnifiedDifference.
- Honest UnifiedConfidence (never fabricates numeric scores when absent).
- Fail-Closed guard: `PASS` is forbidden whenever coverage is incomplete,
  task failed, or critical parse/runtime errors occurred.
- Lossless PDF v3.1 mapping (`map_pdf_task_to_unified_result`) preserving all
  PDF-specific fields (`coreChecks`, `pageMatches`, `visualPages`, `diffCards`,
  `differenceEvents`, `rawEvidences`, `evidenceRelations`, `layoutHealth`,
  `aiObservability`, `stageTimingsMs`, `buildIdentity`, etc.) under
  `extensions.pdf`.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any

UNIFIED_PROTOCOL_VERSION = "unified-diff-protocol-v1.0"

_ALLOWED_VERDICTS = frozenset({"PASS", "FAIL", "REVIEW_REQUIRED", "INCOMPLETE"})
_ALLOWED_SEVERITIES = frozenset({"critical", "high", "medium", "low", "info"})
_ALLOWED_REVIEW_STATUSES = frozenset({"pending", "confirmed", "exempted", "false_positive", "ignored"})
_ALLOWED_CONFIDENCE_CALIBRATION = frozenset({"calibrated", "heuristic_uncalibrated", "not_applicable", "unavailable"})


class ComparisonStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ReviewStatus(str, Enum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    EXEMPTED = "exempted"
    FALSE_POSITIVE = "false_positive"
    IGNORED = "ignored"


@dataclass(frozen=True)
class Provenance:
    """Origin trace for a task or individual difference."""

    engineId: str
    engineVersion: str
    detector: str
    channel: str = "unknown"
    ruleId: str | None = None
    evidenceIds: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class UnifiedLocation:
    """Format-agnostic polymorphic location descriptor supporting all planned formats.

    Supported `locationType` values:
    - PDF: `pdf_bbox`, `pdf_page`
    - Plain Text: `line_range` (`lineStart`, `lineEnd`, `columnStart`, `columnEnd`, `charStart`, `charEnd`)
    - Image: `pixel_rect` (`bbox`: `[x, y, w, h]` or `[x0, y0, x1, y1]`)
    - Markdown: `markdown_node` (`path` heading path, `nodeType`, `lineStart`, `lineEnd`)
    - Code: `code_ast_node` (`nodeType`, `symbolName`, `path`, `lineStart`, `lineEnd`, `columnStart`, `columnEnd`)
    - JSON: `json_path` (`path`)
    - XML: `xml_xpath` (`path`, `namespaceUri`)
    - CSV: `csv_cell` (`rowIndex`, `columnName`, `recordKey`, `columnStart`)
    - Fallback: `document`
    """

    side: str  # "baseline" | "target" | "both"
    locationType: str
    page: int | None = None
    targetPage: int | None = None
    bbox: list[float] | None = None
    targetBbox: list[float] | None = None
    charBboxes: list[list[float]] | None = None
    targetCharBboxes: list[list[float]] | None = None
    lineStart: int | None = None
    lineEnd: int | None = None
    columnStart: int | None = None
    columnEnd: int | None = None
    charStart: int | None = None
    charEnd: int | None = None
    path: str | None = None
    nodeType: str | None = None
    symbolName: str | None = None
    namespaceUri: str | None = None
    rowIndex: int | None = None
    columnName: str | None = None
    recordKey: str | None = None
    regionLabel: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v is not None}


@dataclass(frozen=True)
class UnifiedEvidence:
    """Immutable evidence reference backing a difference."""

    evidenceId: str
    evidenceType: str  # "text_snippet" | "bbox_ref" | "heatmap_ref" | "raw_evidence" | "object_ref" | "metric"
    detector: str
    summary: str = ""
    baselineSnippet: str | None = None
    targetSnippet: str | None = None
    artifactRef: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v is not None}


@dataclass(frozen=True)
class UnifiedConfidence:
    """Honest, decoupled confidence descriptor; never fabricates missing scores."""

    score: float | None = None
    calibrationStatus: str = "unavailable"  # calibrated | heuristic_uncalibrated | not_applicable | unavailable
    detectionScore: float | None = None
    alignmentScore: float | None = None
    visualCorroboration: str | None = None
    factors: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v is not None}


@dataclass(frozen=True)
class UnifiedDifference:
    """Canonical difference record shared across all comparison engines."""

    diffId: str
    category: str
    changeType: str
    severity: str
    title: str
    description: str
    baselineValue: str
    targetValue: str
    location: UnifiedLocation
    provenance: Provenance
    confidence: UnifiedConfidence
    reviewStatus: str = ReviewStatus.PENDING.value
    reviewNote: str = ""
    noiseTier: str | None = None
    evidences: list[UnifiedEvidence] = field(default_factory=list)
    extension: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "diffId": self.diffId,
            "category": self.category,
            "changeType": self.changeType,
            "severity": self.severity,
            "title": self.title,
            "description": self.description,
            "baselineValue": self.baselineValue,
            "targetValue": self.targetValue,
            "location": self.location.to_dict(),
            "provenance": self.provenance.to_dict(),
            "confidence": self.confidence.to_dict(),
            "reviewStatus": self.reviewStatus,
            "reviewNote": self.reviewNote,
            "evidences": [e.to_dict() for e in self.evidences],
        }
        if self.noiseTier is not None:
            data["noiseTier"] = self.noiseTier
        if self.extension:
            data["extension"] = self.extension
        return data


@dataclass(frozen=True)
class UnifiedCoverageLedger:
    """Fail-Closed coverage accounting ledger."""

    completeness: str  # "complete" | "partial" | "incomplete" | "unknown"
    isComplete: bool
    inspectedUnits: int | None = None
    totalUnits: int | None = None
    uninspectedRegions: list[dict[str, Any]] = field(default_factory=list)
    channels: dict[str, Any] = field(default_factory=dict)
    limitations: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class EngineExtension:
    """Explicit namespaced format-specific payload (e.g., `pdf`)."""

    formatFamily: str
    schemaVersion: str
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ComparisonResult:
    """Top-level `unified-diff-protocol-v1.0` comparison result envelope."""

    protocolVersion: str
    taskId: str
    sourceTable: str
    sourceTaskId: str
    formatFamily: str
    engineId: str
    engineVersion: str
    status: str
    verdict: str
    verdictLabel: str
    statement: str
    baselineArtifact: dict[str, Any]
    targetArtifact: dict[str, Any]
    summary: dict[str, Any]
    coverage: UnifiedCoverageLedger
    differences: list[UnifiedDifference] = field(default_factory=list)
    reviews: dict[str, Any] = field(default_factory=dict)
    provenance: Provenance | None = None
    extensions: dict[str, Any] = field(default_factory=dict)
    createdAt: str | None = None
    updatedAt: str | None = None
    finishedAt: str | None = None
    errorMessage: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "protocolVersion": self.protocolVersion,
            "taskId": self.taskId,
            "sourceTable": self.sourceTable,
            "sourceTaskId": self.sourceTaskId,
            "formatFamily": self.formatFamily,
            "engineId": self.engineId,
            "engineVersion": self.engineVersion,
            "status": self.status,
            "verdict": self.verdict,
            "verdictLabel": self.verdictLabel,
            "statement": self.statement,
            "baselineArtifact": self.baselineArtifact,
            "targetArtifact": self.targetArtifact,
            "summary": self.summary,
            "coverage": self.coverage.to_dict(),
            "differences": [d.to_dict() for d in self.differences],
            "reviews": self.reviews,
            "provenance": self.provenance.to_dict() if self.provenance else None,
            "extensions": self.extensions,
            "createdAt": self.createdAt,
            "updatedAt": self.updatedAt,
            "finishedAt": self.finishedAt,
            "errorMessage": self.errorMessage,
        }


def _normalize_severity(raw: Any) -> str:
    val = str(raw or "").strip().lower()
    if val in _ALLOWED_SEVERITIES:
        return val
    if val in {"fatal", "blocker", "error"}:
        return "critical"
    if val in {"major", "warning", "warn"}:
        return "high"
    if val in {"minor"}:
        return "low"
    return "medium"


def _normalize_review_status(raw: Any) -> str:
    val = str(raw or "").strip().lower()
    if val in _ALLOWED_REVIEW_STATUSES:
        return val
    if val in {"unreviewed", "open", "todo"}:
        return ReviewStatus.PENDING.value
    if val in {"approved", "accepted", "real"}:
        return ReviewStatus.CONFIRMED.value
    if val in {"rejected", "dismissed"}:
        return ReviewStatus.FALSE_POSITIVE.value
    if val in {"waived", "whitelisted"}:
        return ReviewStatus.EXEMPTED.value
    return ReviewStatus.PENDING.value


def map_unified_review_status_to_pdf(raw: Any) -> tuple[str, str]:
    """Validate a review status and return `(canonical_unified_status, pdf_store_status)`.

    `pdf_compare_store.set_review()` only accepts `{"unreviewed", "confirmed", "rejected"}`.
    Translating here prevents HTTP 400 crashes on unified review endpoints while keeping
    canonical unified status fidelity in `compare_tasks.reviews_json`.
    """
    val = str(raw or "").strip().lower()
    if val in {"pending", "unreviewed"}:
        return ReviewStatus.PENDING.value, "unreviewed"
    if val == "confirmed":
        return ReviewStatus.CONFIRMED.value, "confirmed"
    if val in {"false_positive", "rejected"}:
        return ReviewStatus.FALSE_POSITIVE.value, "rejected"
    if val == "exempted":
        return ReviewStatus.EXEMPTED.value, "rejected"
    if val == "ignored":
        return ReviewStatus.IGNORED.value, "rejected"
    raise ValueError(
        "复核状态无效，必须为 pending / confirmed / exempted / false_positive / ignored（或兼容值 unreviewed / rejected）"
    )


def normalize_verdict(raw_final: Any, raw_standard: Any = None, raw_zh: Any = None, *, task_status: str = "succeeded") -> tuple[str, str]:
    status_norm = str(task_status or "").strip().lower()
    if status_norm in {"failed", "error"}:
        return "INCOMPLETE", "无法判定"
    if status_norm in {"queued", "running", "pending"}:
        return "INCOMPLETE", "比对中"
    if status_norm in {"cancelled", "canceled"}:
        return "INCOMPLETE", "已取消"

    for candidate in (raw_final, raw_standard, raw_zh):
        text = str(candidate or "").strip()
        if not text:
            continue
        upper = text.upper()
        if upper in {"PASS", "CONSISTENT"} or text == "一致":
            return "PASS", "一致"
        if upper in {"FAIL", "HAS_DIFFERENCES", "INCONSISTENT"} or text in {"不一致", "存在差异", "存在异常"}:
            return "FAIL", "不一致"
        if upper in {"REVIEW_REQUIRED", "NEEDS_REVIEW"} or text in {"需复核", "待复核"}:
            return "REVIEW_REQUIRED", "需复核"
        if upper in {"INCOMPLETE", "INDETERMINATE"} or text == "无法判定":
            return "INCOMPLETE", "无法判定"
    return "INCOMPLETE", "无法判定"


_normalize_verdict = normalize_verdict


def _normalize_bbox(raw: Any) -> list[float] | None:
    """Normalize PDF bbox from either `[x0, y0, x1, y1]` or Engine v3.1 `{x0, y0, x1, y1}` / `{x, y, w, h}`."""
    if isinstance(raw, (list, tuple)) and len(raw) == 4:
        nums = [_safe_float(v) for v in raw]
        if all(v is not None for v in nums):
            return [float(v) for v in nums if v is not None]
        return None
    if isinstance(raw, dict):
        if all(k in raw for k in ("x0", "y0", "x1", "y1")):
            nums = [_safe_float(raw.get(k)) for k in ("x0", "y0", "x1", "y1")]
            if all(v is not None for v in nums):
                return [float(v) for v in nums if v is not None]
        if all(k in raw for k in ("x", "y", "w", "h")):
            nums = [_safe_float(raw.get(k)) for k in ("x", "y", "w", "h")]
            if all(v is not None for v in nums):
                return [float(v) for v in nums if v is not None]
    return None


def _normalize_char_bboxes(raw: Any) -> list[list[float]] | None:
    if not isinstance(raw, list) or not raw:
        return None
    out: list[list[float]] = []
    for item in raw:
        box = _normalize_bbox(item)
        if box is not None:
            out.append(box)
    return out or None


def _extract_coverage_ledger(pdf_task: dict[str, Any]) -> UnifiedCoverageLedger:
    summary = pdf_task.get("summary") if isinstance(pdf_task.get("summary"), dict) else {}
    raw_cov = summary.get("coverage") if isinstance(summary.get("coverage"), dict) else {}
    raw_cov_comp = summary.get("coverageCompleteness")
    cov_comp_dict = raw_cov_comp if isinstance(raw_cov_comp, dict) else {}

    uninspected: list[dict[str, Any]] = []
    for candidate in (
        cov_comp_dict.get("uninspectedRegions"),
        raw_cov.get("uninspectedRegions"),
        summary.get("uninspectedRegions"),
        pdf_task.get("uninspectedRegions"),
    ):
        if isinstance(candidate, list) and candidate:
            uninspected = [dict(r) if isinstance(r, dict) else {"raw": r} for r in candidate]
            break

    status_norm = _normalize_task_status_str(pdf_task.get("status"))
    blocking_count = int(cov_comp_dict.get("blockingUninspectedCount") or 0) if cov_comp_dict else 0
    unknown_scope_count = int(cov_comp_dict.get("unknownScopeCount") or 0) if cov_comp_dict else 0

    if status_norm in {"queued", "running", "failed", "cancelled"}:
        completeness = "incomplete"
        is_complete = False
    elif cov_comp_dict:
        # Authoritative Engine v3.1 `coverage-contract-v3.1` ledger object
        pass_eligible = cov_comp_dict.get("passEligible")
        uninsp_total = int(cov_comp_dict.get("uninspectedTotalCount") or len(uninspected))
        partial_ratio = _safe_float(cov_comp_dict.get("partialVerifiedRatio")) or 0.0
        if pass_eligible is True and not uninspected and uninsp_total == 0 and blocking_count == 0 and unknown_scope_count == 0:
            completeness = "complete"
            is_complete = True
        elif blocking_count > 0 or uninsp_total > 0 or bool(uninspected):
            completeness = "incomplete"
            is_complete = False
        elif pass_eligible is False or partial_ratio > 0.0 or unknown_scope_count > 0:
            completeness = "partial"
            is_complete = False
        else:
            completeness = "unknown"
            is_complete = False
    else:
        raw_completeness = str(
            (raw_cov_comp if isinstance(raw_cov_comp, str) else "")
            or raw_cov.get("completeness")
            or raw_cov.get("status")
            or ""
        ).strip().lower()
        if raw_completeness in {"complete", "full", "ok", "100%", "1.0"} and not uninspected:
            completeness = "complete"
            is_complete = True
        elif raw_completeness in {"partial", "degraded"}:
            completeness = "partial"
            is_complete = False
        elif raw_completeness in {"incomplete", "failed", "error"} or uninspected:
            completeness = "incomplete"
            is_complete = False
        elif raw_cov.get("complete") is True and not uninspected:
            completeness = "complete"
            is_complete = True
        elif raw_cov.get("complete") is False:
            completeness = "incomplete"
            is_complete = False
        else:
            # Honest Fail-Closed fallback: unknown unless explicitly verified complete
            completeness = "unknown"
            is_complete = False

    limitations = list(pdf_task.get("limitations") or []) if isinstance(pdf_task.get("limitations"), list) else []
    page_matches = pdf_task.get("pageMatches") if isinstance(pdf_task.get("pageMatches"), list) else []
    total_pages = (
        raw_cov.get("totalPages")
        or summary.get("totalPages")
        or summary.get("oldPageCount")
        or (len(page_matches) if page_matches else None)
    )
    inspected_pages = raw_cov.get("inspectedPages") or summary.get("inspectedPages") or summary.get("matchedPages")

    channels_out = dict(raw_cov)
    if cov_comp_dict:
        channels_out.setdefault("contractVersion", cov_comp_dict.get("contractVersion"))
        if isinstance(cov_comp_dict.get("channels"), dict):
            channels_out["ledgerChannels"] = cov_comp_dict["channels"]
        if isinstance(cov_comp_dict.get("byModule"), dict):
            channels_out["byModule"] = cov_comp_dict["byModule"]

    return UnifiedCoverageLedger(
        completeness=completeness,
        isComplete=is_complete,
        inspectedUnits=int(inspected_pages) if isinstance(inspected_pages, int) else None,
        totalUnits=int(total_pages) if isinstance(total_pages, int) else None,
        uninspectedRegions=uninspected,
        channels=channels_out,
        limitations=[str(x) for x in limitations],
    )


def _normalize_task_status_str(raw: Any) -> str:
    val = str(raw or "").strip().lower()
    if val in {"completed", "done", "success", "succeeded"}:
        return ComparisonStatus.SUCCEEDED.value
    if val in {"running", "in_progress", "processing"}:
        return ComparisonStatus.RUNNING.value
    if val in {"queued", "pending"}:
        return ComparisonStatus.QUEUED.value
    if val in {"cancelled", "canceled"}:
        return ComparisonStatus.CANCELLED.value
    if val in {"failed", "error", "timeout"}:
        return ComparisonStatus.FAILED.value
    return ComparisonStatus.QUEUED.value


def _safe_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def overlay_reviews_on_unified_result(
    result_dict: dict[str, Any],
    reviews_json: dict[str, Any] | None,
) -> dict[str, Any]:
    """Return a non-mutating copy of a unified result with human review decisions overlaid.

    Raw evidences remain strictly immutable; only `reviews` and `differences[].reviewStatus` /
    `reviewNote` reflect operator review state.
    """
    out = dict(result_dict)
    merged_reviews = dict(out.get("reviews") or {}) if isinstance(out.get("reviews"), dict) else {}
    if isinstance(reviews_json, dict):
        for did, entry in reviews_json.items():
            if isinstance(entry, dict):
                merged_reviews[str(did)] = {
                    **entry,
                    "status": _normalize_review_status(entry.get("status")),
                }
    out["reviews"] = merged_reviews
    diffs = out.get("differences")
    if isinstance(diffs, list):
        next_diffs: list[Any] = []
        for item in diffs:
            if not isinstance(item, dict):
                next_diffs.append(item)
                continue
            did = str(item.get("diffId") or "")
            rev = merged_reviews.get(did)
            if isinstance(rev, dict):
                next_diffs.append(
                    {
                        **item,
                        "reviewStatus": _normalize_review_status(rev.get("status")),
                        "reviewNote": str(rev.get("note") or ""),
                    }
                )
            else:
                next_diffs.append(dict(item))
        out["differences"] = next_diffs
    return out


def map_pdf_task_to_unified_result(
    pdf_task: dict[str, Any],
    *,
    unified_task_id: str | None = None,
    review_overrides: dict[str, Any] | None = None,
) -> ComparisonResult:
    """Losslessly map an enriched `pdf_compare_tasks` dict into `unified-diff-protocol-v1.0`."""
    source_task_id = str(pdf_task.get("id") or "")
    task_id = unified_task_id or source_task_id
    engine_version = str(pdf_task.get("engineVersion") or "engine-v3.1-recovery-rc1")
    engine_id = "pdf_v31"
    status = _normalize_task_status_str(pdf_task.get("status"))

    verdict, verdict_label = normalize_verdict(
        pdf_task.get("finalVerdict"),
        pdf_task.get("standardVerdict"),
        pdf_task.get("verdict"),
        task_status=status,
    )
    coverage = _extract_coverage_ledger(pdf_task)

    # Strict Fail-Closed guardrail: PASS is forbidden unless succeeded, error-free, and coverage is explicitly complete
    error_message = str(pdf_task.get("errorMessage") or pdf_task.get("error") or "")
    if verdict == "PASS" and (
        status != ComparisonStatus.SUCCEEDED.value
        or bool(error_message.strip())
        or not coverage.isComplete
        or coverage.completeness != "complete"
        or bool(coverage.uninspectedRegions)
    ):
        verdict = (
            "INCOMPLETE"
            if (error_message.strip() or status != ComparisonStatus.SUCCEEDED.value or coverage.completeness == "incomplete")
            else "REVIEW_REQUIRED"
        )
        verdict_label = "无法判定" if verdict == "INCOMPLETE" else "需复核"

    raw_reviews = dict(pdf_task.get("reviews") or {}) if isinstance(pdf_task.get("reviews"), dict) else {}
    effective_reviews: dict[str, Any] = {}
    for did, entry in raw_reviews.items():
        if isinstance(entry, dict):
            pdf_raw_status = str(entry.get("status") or "")
            canonical = _normalize_review_status(pdf_raw_status)
            # If compare_tasks recorded a finer-grained unified status (exempted/ignored/false_positive)
            # that maps to the SAME underlying pdf_store_status and same/newer timestamp, preserve it.
            override = review_overrides.get(did) if isinstance(review_overrides, dict) else None
            if isinstance(override, dict):
                ov_status = str(override.get("status") or "")
                try:
                    ov_canonical, ov_pdf = map_unified_review_status_to_pdf(ov_status)
                    if ov_pdf == pdf_raw_status and str(override.get("updatedAt") or "") >= str(entry.get("updatedAt") or ""):
                        canonical = ov_canonical
                except ValueError:
                    pass
            effective_reviews[str(did)] = {
                "status": canonical,
                "pdfStatus": pdf_raw_status,
                "note": str(entry.get("note") or ""),
                "updatedAt": entry.get("updatedAt"),
            }

    raw_diffs = list(pdf_task.get("diffs") or []) if isinstance(pdf_task.get("diffs"), list) else []

    unified_diffs: list[UnifiedDifference] = []
    for idx, item in enumerate(raw_diffs):
        if not isinstance(item, dict):
            continue
        diff_id = str(item.get("id") or item.get("diffId") or f"pdf-diff-{idx + 1}")
        old_page = item.get("oldPage")
        new_page = item.get("newPage")
        old_bbox = _normalize_bbox(item.get("oldBBoxPdf") or item.get("oldBbox") or item.get("oldBBox"))
        new_bbox = _normalize_bbox(item.get("newBBoxPdf") or item.get("newBbox") or item.get("newBBox"))
        old_char_bboxes = _normalize_char_bboxes(item.get("oldCharBBoxesPdf") or item.get("oldCharBBoxes"))
        new_char_bboxes = _normalize_char_bboxes(item.get("newCharBBoxesPdf") or item.get("newCharBBoxes"))
        has_bbox = bool(old_bbox or new_bbox)
        side = "both" if (old_page is not None and new_page is not None) else ("baseline" if old_page is not None else "target")

        location = UnifiedLocation(
            side=side,
            locationType="pdf_bbox" if has_bbox else ("pdf_page" if (old_page or new_page) else "document"),
            page=int(old_page) if isinstance(old_page, int) else None,
            targetPage=int(new_page) if isinstance(new_page, int) else None,
            bbox=old_bbox,
            targetBbox=new_bbox,
            charBboxes=old_char_bboxes,
            targetCharBboxes=new_char_bboxes,
            regionLabel=str(item.get("region") or item.get("section") or item.get("fieldLabel") or "") or None,
        )

        # Read real Engine v3.1 fields first (`diffType`, `method`, `risk`, `fieldLabel`, `evidence`)
        # while maintaining compatibility with generic fields (`category`, `source`, `severity`, `title`).
        category = str(item.get("diffType") or item.get("category") or "text")
        change_type = str(item.get("changeType") or item.get("type") or item.get("method") or "modified")
        detector = str(item.get("source") or item.get("detector") or item.get("method") or item.get("channel") or "pdf_v31")
        channel = str(item.get("channel") or item.get("diffType") or item.get("category") or "pdf")
        evidence_ids = [str(e) for e in (item.get("evidenceIds") or [])] if isinstance(item.get("evidenceIds"), list) else []
        provenance = Provenance(
            engineId=engine_id,
            engineVersion=engine_version,
            detector=detector,
            channel=channel,
            ruleId=str(item.get("ruleId")) if item.get("ruleId") else None,
            evidenceIds=evidence_ids,
        )

        raw_conf = _safe_float(item.get("confidence"))
        calib = str(item.get("calibrationStatus") or "").strip().lower()
        if calib not in _ALLOWED_CONFIDENCE_CALIBRATION:
            calib = "heuristic_uncalibrated" if raw_conf is not None else "unavailable"
        conf_factors = item.get("confidenceFactors") if isinstance(item.get("confidenceFactors"), dict) else {}
        confidence = UnifiedConfidence(
            score=raw_conf,
            calibrationStatus=calib,
            detectionScore=_safe_float(conf_factors.get("detection") if conf_factors else None),
            alignmentScore=_safe_float(conf_factors.get("alignment") if conf_factors else None),
            visualCorroboration=str(item.get("visualCorroboration")) if item.get("visualCorroboration") is not None else None,
            factors=dict(conf_factors),
        )

        review_entry = effective_reviews.get(diff_id) if isinstance(effective_reviews.get(diff_id), dict) else {}
        review_status = _normalize_review_status(review_entry.get("status") or item.get("reviewStatus"))
        review_note = str(review_entry.get("note") or "")

        old_text = str(item.get("oldText") or "")
        new_text = str(item.get("newText") or "")
        evidence_obj = item.get("evidence") if isinstance(item.get("evidence"), dict) else {}
        desc = str(item.get("description") or evidence_obj.get("reason") or item.get("reason") or "")
        title = str(item.get("title") or item.get("fieldLabel") or item.get("diffType") or item.get("category") or "差异项")

        evidences: list[UnifiedEvidence] = []
        if evidence_ids:
            for ev_id in evidence_ids:
                evidences.append(
                    UnifiedEvidence(
                        evidenceId=ev_id,
                        evidenceType="raw_evidence",
                        detector=detector,
                        summary=desc or title,
                        baselineSnippet=old_text or None,
                        targetSnippet=new_text or None,
                        metadata=dict(evidence_obj) if evidence_obj else {},
                    )
                )
        else:
            evidences.append(
                UnifiedEvidence(
                    evidenceId=f"ev-{diff_id}",
                    evidenceType="bbox_ref" if has_bbox else "text_snippet",
                    detector=detector,
                    summary=desc or title,
                    baselineSnippet=old_text or None,
                    targetSnippet=new_text or None,
                    metadata=dict(evidence_obj) if evidence_obj else {},
                )
            )

        # Preserve any PDF-specific extra fields without loss
        known_keys = {
            "id",
            "diffId",
            "category",
            "diffType",
            "type",
            "changeType",
            "method",
            "severity",
            "risk",
            "title",
            "fieldLabel",
            "description",
            "oldText",
            "newText",
            "oldPage",
            "newPage",
            "oldBBoxPdf",
            "newBBoxPdf",
            "oldCharBBoxes",
            "newCharBBoxes",
            "oldCharBBoxesPdf",
            "newCharBBoxesPdf",
            "confidence",
            "calibrationStatus",
            "confidenceFactors",
            "visualCorroboration",
            "evidenceIds",
            "noiseTier",
        }
        pdf_diff_ext = {k: v for k, v in item.items() if k not in known_keys}

        unified_diffs.append(
            UnifiedDifference(
                diffId=diff_id,
                category=category,
                changeType=change_type,
                severity=_normalize_severity(item.get("severity") or item.get("risk")),
                title=title,
                description=desc,
                baselineValue=old_text,
                targetValue=new_text,
                location=location,
                provenance=provenance,
                confidence=confidence,
                reviewStatus=review_status,
                reviewNote=review_note,
                noiseTier=str(item.get("noiseTier")) if item.get("noiseTier") is not None else None,
                evidences=evidences,
                extension=pdf_diff_ext,
            )
        )

    severity_counts = {"critical": 0, "high": 0, "medium": 0, "low": 0, "info": 0}
    category_counts: dict[str, int] = {}
    for d in unified_diffs:
        severity_counts[d.severity] = severity_counts.get(d.severity, 0) + 1
        category_counts[d.category] = category_counts.get(d.category, 0) + 1

    raw_summary = dict(pdf_task.get("summary") or {}) if isinstance(pdf_task.get("summary"), dict) else {}
    unified_summary = {
        "totalDifferences": len(unified_diffs),
        "severityCounts": severity_counts,
        "categoryCounts": category_counts,
        "coverageCompleteness": coverage.completeness,
        "documentType": pdf_task.get("documentType"),
        "coreFieldVerdict": pdf_task.get("coreFieldVerdict"),
        "documentVerdict": pdf_task.get("documentVerdict"),
        "finalVerdict": verdict,
        "finalVerdictLabel": pdf_task.get("finalVerdictLabel") or verdict_label,
        "alertLevel": pdf_task.get("alertLevel"),
        "stageTimingsMs": pdf_task.get("stageTimingsMs"),
        "rawSummary": raw_summary,
    }

    # Preserve ALL PDF-specific rich structures losslessly under extensions.pdf
    pdf_extension = EngineExtension(
        formatFamily="pdf",
        schemaVersion=str(pdf_task.get("coverageContractVersion") or "coverage-contract-v3.1"),
        payload={
            "documentType": pdf_task.get("documentType"),
            "policyInfo": pdf_task.get("policyInfo"),
            "documentIdentity": pdf_task.get("documentIdentity"),
            "verdict": pdf_task.get("verdict"),
            "standardVerdict": pdf_task.get("standardVerdict"),
            "coreFieldVerdict": pdf_task.get("coreFieldVerdict"),
            "documentVerdict": pdf_task.get("documentVerdict"),
            "finalVerdict": pdf_task.get("finalVerdict") or verdict,
            "finalVerdictLabel": pdf_task.get("finalVerdictLabel") or verdict_label,
            "alertLevel": pdf_task.get("alertLevel"),
            "coverageContractVersion": pdf_task.get("coverageContractVersion"),
            "irSchemaVersion": pdf_task.get("irSchemaVersion"),
            "buildIdentity": pdf_task.get("buildIdentity"),
            "preflight": pdf_task.get("preflight") or {},
            "pageMatches": pdf_task.get("pageMatches") or [],
            "diffs": raw_diffs,
            "diffCards": pdf_task.get("diffCards") or [],
            "differenceEvents": pdf_task.get("differenceEvents") or [],
            "differenceEventsTotalCount": pdf_task.get("differenceEventsTotalCount"),
            "rawEvidences": pdf_task.get("rawEvidences") or [],
            "rawEvidencesCount": pdf_task.get("rawEvidencesCount"),
            "rawEvidencesTruncated": pdf_task.get("rawEvidencesTruncated"),
            "evidenceRelations": pdf_task.get("evidenceRelations") or [],
            "evidenceRelationsCount": pdf_task.get("evidenceRelationsCount"),
            "evidenceRelationsTruncated": pdf_task.get("evidenceRelationsTruncated"),
            "layoutHealth": pdf_task.get("layoutHealth"),
            "unresolvedConflicts": pdf_task.get("unresolvedConflicts") or [],
            "coreChecks": pdf_task.get("coreChecks") or [],
            "visualPages": pdf_task.get("visualPages") or [],
            "llmAssist": pdf_task.get("llmAssist"),
            "aiObservability": pdf_task.get("aiObservability"),
            "stageTimingsMs": pdf_task.get("stageTimingsMs"),
            "progress": pdf_task.get("progress"),
            "limitations": pdf_task.get("limitations") or [],
        },
    )

    old_file = dict(pdf_task.get("oldFile") or {}) if isinstance(pdf_task.get("oldFile"), dict) else {}
    new_file = dict(pdf_task.get("newFile") or {}) if isinstance(pdf_task.get("newFile"), dict) else {}

    return ComparisonResult(
        protocolVersion=UNIFIED_PROTOCOL_VERSION,
        taskId=task_id,
        sourceTable="pdf_compare_tasks",
        sourceTaskId=source_task_id,
        formatFamily="pdf",
        engineId=engine_id,
        engineVersion=engine_version,
        status=status,
        verdict=verdict,
        verdictLabel=verdict_label,
        statement=str(pdf_task.get("statement") or ""),
        baselineArtifact=old_file,
        targetArtifact=new_file,
        summary=unified_summary,
        coverage=coverage,
        differences=unified_diffs,
        reviews=effective_reviews,
        provenance=Provenance(
            engineId=engine_id,
            engineVersion=engine_version,
            detector="pdf_compare_adapter",
            channel="pdf",
        ),
        extensions={"pdf": pdf_extension.to_dict()},
        createdAt=pdf_task.get("createdAt"),
        updatedAt=pdf_task.get("updatedAt"),
        finishedAt=pdf_task.get("finishedAt"),
        errorMessage=error_message,
    )


def validate_unified_result(payload: dict[str, Any]) -> list[str]:
    """Deterministically validate a serialized `unified-diff-protocol-v1.0` dictionary.

    Returns an empty list when valid; otherwise returns human-readable violation strings.
    """
    errors: list[str] = []
    if not isinstance(payload, dict):
        return ["payload must be a dict"]

    if payload.get("protocolVersion") != UNIFIED_PROTOCOL_VERSION:
        errors.append(f"protocolVersion must be {UNIFIED_PROTOCOL_VERSION!r}")

    for req_str in ("taskId", "formatFamily", "engineId", "engineVersion", "status", "verdict"):
        if not str(payload.get(req_str) or "").strip():
            errors.append(f"missing required non-empty field: {req_str}")

    status = str(payload.get("status") or "")
    valid_statuses = {s.value for s in ComparisonStatus}
    if status and status not in valid_statuses:
        errors.append(f"invalid status: {status!r}")

    verdict = str(payload.get("verdict") or "")
    if verdict and verdict not in _ALLOWED_VERDICTS:
        errors.append(f"invalid verdict: {verdict!r}")

    coverage = payload.get("coverage")
    if not isinstance(coverage, dict):
        errors.append("coverage must be an object")
    else:
        completeness = str(coverage.get("completeness") or "")
        is_complete = coverage.get("isComplete")
        uninspected = coverage.get("uninspectedRegions")
        if verdict == "PASS":
            if status != ComparisonStatus.SUCCEEDED.value:
                errors.append("fail-closed violation: verdict PASS requires status succeeded")
            if completeness != "complete" or is_complete is not True:
                errors.append(
                    f"fail-closed violation: verdict PASS requires complete coverage (got completeness={completeness!r}, isComplete={is_complete!r})"
                )
            if isinstance(uninspected, list) and len(uninspected) > 0:
                errors.append("fail-closed violation: verdict PASS forbidden when uninspectedRegions is non-empty")
            if str(payload.get("errorMessage") or "").strip():
                errors.append("fail-closed violation: verdict PASS forbidden when errorMessage is non-empty")

    diffs = payload.get("differences")
    if not isinstance(diffs, list):
        errors.append("differences must be a list")
    else:
        seen_ids: set[str] = set()
        for idx, d in enumerate(diffs):
            if not isinstance(d, dict):
                errors.append(f"differences[{idx}] must be an object")
                continue
            did = str(d.get("diffId") or "").strip()
            if not did:
                errors.append(f"differences[{idx}].diffId is required")
            elif did in seen_ids:
                errors.append(f"duplicate diffId: {did!r}")
            else:
                seen_ids.add(did)

            sev = str(d.get("severity") or "")
            if sev not in _ALLOWED_SEVERITIES:
                errors.append(f"differences[{idx}].severity invalid: {sev!r}")

            rev_status = str(d.get("reviewStatus") or "pending")
            if rev_status not in _ALLOWED_REVIEW_STATUSES:
                errors.append(f"differences[{idx}].reviewStatus invalid: {rev_status!r}")

            prov = d.get("provenance")
            if not isinstance(prov, dict) or not str(prov.get("engineId") or "").strip() or not str(prov.get("detector") or "").strip():
                errors.append(f"differences[{idx}].provenance must include engineId and detector")

            conf = d.get("confidence")
            if not isinstance(conf, dict):
                errors.append(f"differences[{idx}].confidence must be an object")
            else:
                calib = str(conf.get("calibrationStatus") or "")
                if calib not in _ALLOWED_CONFIDENCE_CALIBRATION:
                    errors.append(f"differences[{idx}].confidence.calibrationStatus invalid: {calib!r}")
                score = conf.get("score")
                if score is not None:
                    if isinstance(score, bool) or not isinstance(score, (int, float)) or not (0.0 <= float(score) <= 1.0):
                        errors.append(f"differences[{idx}].confidence.score out of range [0, 1]: {score!r}")

    return errors

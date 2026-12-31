"""Shared base helpers and Fail-Closed envelope builders for native Phase 2-3 engines.

All native engines (`text_v1`, `structured_v1`, `image_v1`, `markdown_v1`, `code_v1`)
produce canonical `unified-diff-protocol-v1.0` `ComparisonResult` payloads with:
- Deterministic diff IDs & immutable `Provenance`.
- Honest `UnifiedConfidence` (`not_applicable` for exact deterministic diffs,
  `heuristic_uncalibrated` for heuristic visual/alignment metrics).
- Strict Fail-Closed verdict computation (never returns `PASS` if coverage is
  not complete, parse/security errors occurred, or uninspected regions exist).
"""

from __future__ import annotations

import hashlib
from abc import abstractmethod
from datetime import datetime, timezone
from typing import Any, Callable
from uuid import uuid4

from app.services.compare_platform.protocol import (
    UNIFIED_PROTOCOL_VERSION,
    ComparisonResult,
    ComparisonStatus,
    EngineExtension,
    Provenance,
    UnifiedConfidence,
    UnifiedCoverageLedger,
    UnifiedDifference,
    UnifiedEvidence,
    UnifiedLocation,
)
from app.services.compare_platform.registry import CompareEnginePlugin


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_diff_id(prefix: str, index: int, seed: str = "") -> str:
    digest = hashlib.sha1(f"{prefix}:{index}:{seed}".encode("utf-8", errors="ignore")).hexdigest()[:8]
    return f"{prefix}-{index:04d}-{digest}"


def build_artifact_meta(
    name: str,
    data: bytes,
    *,
    mime: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "name": name,
        "size": len(data),
        "sha256": sha256_hex(data),
    }
    if mime:
        meta["mimeType"] = mime
    if extra:
        meta.update(extra)
    return meta


def compute_verdict_fail_closed(
    differences: list[UnifiedDifference],
    coverage: UnifiedCoverageLedger,
    *,
    has_blocking_error: bool = False,
    requires_review: bool = False,
    force_review: bool = False,
    error_message: str = "",
) -> tuple[str, str, str]:
    """Deterministically compute `(verdict, verdictLabel, statement)` with Fail-Closed guards.

    Rules:
    1. Blocking runtime/security/unreadable error -> `INCOMPLETE` ("无法判定")
    2. Explicit degraded-parser review escalation (`force_review=True`) -> `REVIEW_REQUIRED` ("需复核")
    3. Substantive differences found -> `FAIL` ("不一致")
    4. Coverage incomplete or `requires_review=True` -> `REVIEW_REQUIRED` ("需复核") or `INCOMPLETE` ("无法判定")
    5. Only when 0 substantive diffs, no error, and `coverage.isComplete and coverage.completeness == "complete"` -> `PASS` ("一致")
    """
    substantive = [d for d in differences if d.noiseTier != "ignorable" and d.severity in {"critical", "high", "medium", "low"}]
    info_only = [d for d in differences if d not in substantive]

    if has_blocking_error or error_message.strip():
        return (
            "INCOMPLETE",
            "无法判定",
            error_message.strip() or "存在解析、安全或运行时阻断错误，无法给出一致判定，请人工核查。",
        )

    if force_review:
        return (
            "REVIEW_REQUIRED",
            "需复核",
            f"语法或结构解析已降级（覆盖度：{coverage.completeness}），检测到 {len(substantive)} 项差异，按 Fail-Closed 原则需人工复核。",
        )

    if not coverage.isComplete or coverage.completeness != "complete" or bool(coverage.uninspectedRegions):
        if substantive:
            return (
                "FAIL",
                "不一致",
                f"检测到 {len(substantive)} 项差异，且存在未完整覆盖区域（覆盖度：{coverage.completeness}），请结合未检区域复核。",
            )
        if coverage.completeness == "incomplete":
            return (
                "INCOMPLETE",
                "无法判定",
                "部分内容未能完成解析或比对（存在未检区域），按 Fail-Closed 原则不可判定为一致。",
            )
        return (
            "REVIEW_REQUIRED",
            "需复核",
            "未发现明确差异，但覆盖度不完整或存在需人工确认的降级项，请人工复核。",
        )

    if substantive:
        return (
            "FAIL",
            "不一致",
            f"检测到 {len(substantive)} 项实质性差异"
            + (f"（另有 {len(info_only)} 项提示信息）" if info_only else "")
            + "。",
        )

    if requires_review:
        return (
            "REVIEW_REQUIRED",
            "需复核",
            "检测到需人工复核的结构/元信息或告警项，请核查后确认。",
        )

    if info_only:
        return (
            "PASS",
            "一致",
            f"核心内容完全一致（另有 {len(info_only)} 项非实质性提示信息）。",
        )

    return ("PASS", "一致", "基准文档与目标文档内容完全一致，全量覆盖已验证。")


def build_unified_result(
    *,
    task_id: str | None = None,
    format_family: str,
    engine_id: str,
    engine_version: str,
    baseline_artifact: dict[str, Any],
    target_artifact: dict[str, Any],
    differences: list[UnifiedDifference],
    coverage: UnifiedCoverageLedger,
    extension_payload: dict[str, Any],
    extension_schema_version: str = "1.0",
    detector_name: str,
    channel: str,
    has_blocking_error: bool = False,
    requires_review: bool = False,
    force_review: bool = False,
    error_message: str = "",
    extra_summary: dict[str, Any] | None = None,
    elapsed_ms: int | None = None,
) -> ComparisonResult:
    """Assemble a validated `ComparisonResult` envelope for any native engine."""
    tid = task_id or f"CMP-{uuid4().hex[:12].upper()}"
    now = utc_now_iso()

    verdict, verdict_label, statement = compute_verdict_fail_closed(
        differences,
        coverage,
        has_blocking_error=has_blocking_error,
        requires_review=requires_review,
        force_review=force_review,
        error_message=error_message,
    )

    severity_counts = {"critical": 0, "high": 0, "medium": 0, "low": 0, "info": 0}
    category_counts: dict[str, int] = {}
    for d in differences:
        severity_counts[d.severity] = severity_counts.get(d.severity, 0) + 1
        category_counts[d.category] = category_counts.get(d.category, 0) + 1

    summary: dict[str, Any] = {
        "totalDifferences": len(differences),
        "severityCounts": severity_counts,
        "categoryCounts": category_counts,
        "coverageCompleteness": coverage.completeness,
        "finalVerdict": verdict,
        "finalVerdictLabel": verdict_label,
    }
    if elapsed_ms is not None:
        summary["elapsedMs"] = elapsed_ms
    if extra_summary:
        summary.update(extra_summary)

    ext = EngineExtension(
        formatFamily=format_family,
        schemaVersion=extension_schema_version,
        payload=extension_payload,
    )

    return ComparisonResult(
        protocolVersion=UNIFIED_PROTOCOL_VERSION,
        taskId=tid,
        sourceTable="compare_tasks",
        sourceTaskId=tid,
        formatFamily=format_family,
        engineId=engine_id,
        engineVersion=engine_version,
        status=ComparisonStatus.SUCCEEDED.value,
        verdict=verdict,
        verdictLabel=verdict_label,
        statement=statement,
        baselineArtifact=baseline_artifact,
        targetArtifact=target_artifact,
        summary=summary,
        coverage=coverage,
        differences=differences,
        reviews={},
        provenance=Provenance(
            engineId=engine_id,
            engineVersion=engine_version,
            detector=detector_name,
            channel=channel,
        ),
        extensions={format_family: ext.to_dict()},
        createdAt=now,
        updatedAt=now,
        finishedAt=now,
        errorMessage=error_message,
    )


def deterministic_confidence() -> UnifiedConfidence:
    """Exact deterministic comparison confidence (honest `not_applicable` calibration)."""
    return UnifiedConfidence(
        score=1.0,
        calibrationStatus="not_applicable",
        factors={"deterministic": True},
    )


def heuristic_confidence(score: float, factors: dict[str, Any] | None = None) -> UnifiedConfidence:
    """Honest uncalibrated heuristic confidence for visual/fuzzy alignment."""
    clamped = max(0.0, min(1.0, float(score)))
    return UnifiedConfidence(
        score=round(clamped, 4),
        calibrationStatus="heuristic_uncalibrated",
        factors=factors or {},
    )


class NativeCompareEnginePlugin(CompareEnginePlugin):
    """Base plugin class for native Phase 2-3 format comparison engines."""

    @abstractmethod
    def execute_native(
        self,
        *,
        baseline_name: str,
        target_name: str,
        baseline_bytes: bytes,
        target_bytes: bytes,
        options: dict[str, Any] | None = None,
        task_id: str | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> ComparisonResult:
        """Execute comparison directly on raw bytes and return a `ComparisonResult`."""


__all__ = [
    "NativeCompareEnginePlugin",
    "UnifiedConfidence",
    "UnifiedCoverageLedger",
    "UnifiedDifference",
    "UnifiedEvidence",
    "UnifiedLocation",
    "Provenance",
    "build_artifact_meta",
    "build_unified_result",
    "compute_verdict_fail_closed",
    "deterministic_confidence",
    "heuristic_confidence",
    "make_diff_id",
    "sha256_hex",
    "utc_now_iso",
]

"""Full-Pipeline Stage Telemetry, Cost Attribution & Honest Latency Calibration (P1-3 & Section 13).

Strict honesty invariants:
- Explicitly separates 6 timing domains: single inference latency, user interactive wait,
  total task extra time, queue/single-flight wait, client request timeout, and remote execution state.
- Records server-side internal telemetry (`serverTelemetry`) ONLY when the remote API response
  actually supplies it — NEVER estimates or fabricates Paddle operator timings from client clocks.
- Never fabricates P50/P95/P99 when sample count < 5; explicitly emits `uncertaintyNote`.
- Never writes sensitive policy text, policy numbers, raw images, or auth credentials into logs.
"""

from __future__ import annotations

import threading
from collections import deque
from dataclasses import dataclass, field
from typing import Any


@dataclass
class UnitStageTelemetry:
    unit_id: str
    side: str
    page_no: int
    coverage_scope: str
    profile: str
    tier: str
    cache_tier: str = "none"  # none | l1 | l2
    coalesced: bool = False
    single_side: bool = False
    ok: bool = False
    degraded: bool = False
    degrade_reason: str = ""
    remote_execution_state: str = "not_invoked"  # not_invoked | completed | uncertain_after_timeout | failed_known

    # Stage breakdown (ms)
    pdf_render_ms: float = 0.0
    cache_lookup_ms: float = 0.0
    single_flight_wait_ms: float = 0.0
    queue_wait_ms: float = 0.0
    request_build_ms: float = 0.0
    network_api_ms: float = 0.0
    response_process_ms: float = 0.0
    evidence_persist_ms: float = 0.0
    total_unit_ms: float = 0.0

    # Input size / pixel attribution
    image_bytes_len: int = 0
    input_pixels_sent: int = 0
    input_pixels_full_page_est: int = 0
    dpi: int = 150
    client_timeout_sec: float = 0.0
    useful_evidence_blocks: int = 0

    # Server-provided telemetry ONLY (never fabricated by client)
    server_telemetry: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        reduction = (
            max(0.0, 1.0 - (float(self.input_pixels_sent) / float(self.input_pixels_full_page_est)))
            if self.input_pixels_full_page_est > 0 and self.input_pixels_sent > 0
            else 0.0
        )
        return {
            "unitId": self.unit_id,
            "side": self.side,
            "pageNo": self.page_no,
            "coverageScope": self.coverage_scope,
            "profile": self.profile,
            "tier": self.tier,
            "cacheTier": self.cache_tier,
            "coalesced": self.coalesced,
            "singleSide": self.single_side,
            "ok": self.ok,
            "degraded": self.degraded,
            "degradeReason": self.degrade_reason,
            "remoteExecutionState": self.remote_execution_state,
            "stagesMs": {
                "pdfRenderMs": round(self.pdf_render_ms, 2),
                "cacheLookupMs": round(self.cache_lookup_ms, 2),
                "singleFlightWaitMs": round(self.single_flight_wait_ms, 2),
                "queueWaitMs": round(self.queue_wait_ms, 2),
                "requestBuildMs": round(self.request_build_ms, 2),
                "networkApiMs": round(self.network_api_ms, 2),
                "responseProcessMs": round(self.response_process_ms, 2),
                "evidencePersistMs": round(self.evidence_persist_ms, 2),
                "totalUnitMs": round(self.total_unit_ms, 2),
            },
            "payload": {
                "imageBytes": self.image_bytes_len,
                "inputPixelsSent": self.input_pixels_sent,
                "inputPixelsFullPageEst": self.input_pixels_full_page_est,
                "pixelReductionPct": round(reduction * 100.0, 2),
                "dpi": self.dpi,
                "clientTimeoutSec": round(self.client_timeout_sec, 1),
            },
            "usefulEvidenceBlocks": self.useful_evidence_blocks,
            "serverTelemetry": self.server_telemetry,
        }


def extract_server_telemetry_if_present(raw_response: dict[str, Any] | None) -> dict[str, Any] | None:
    """Extract ONLY real server-supplied telemetry fields from Paddle response (never fabricates)."""
    if not isinstance(raw_response, dict):
        return None
    found: dict[str, Any] = {}
    for container in (raw_response, raw_response.get("result") if isinstance(raw_response.get("result"), dict) else {}):
        if not isinstance(container, dict):
            continue
        for k in ("timing", "timings", "usage", "tokenUsage", "latencyMs", "serverLatencyMs", "inferenceMs"):
            val = container.get(k)
            if val is not None:
                found[k] = val
    return found or None


@dataclass
class JobTelemetrySummary:
    task_id: str
    job_id: str
    candidate_generation_ms: float = 0.0
    routing_ms: float = 0.0
    deterministic_baseline_ms: float | None = None
    user_interactive_wait_ms: float = 0.0  # 0.0 for async background execution
    task_extra_elapsed_ms: float = 0.0
    planned_naive_calls: int = 0
    planned_calls: int = 0
    actual_remote_calls: int = 0
    full_page_calls: int = 0
    roi_calls: int = 0
    single_side_calls: int = 0
    dual_side_calls: int = 0
    cache_hits: int = 0
    l1_cache_hits: int = 0
    l2_cache_hits: int = 0
    single_flight_coalesced: int = 0
    checkpoint_resumed_units: int = 0
    degraded_units: int = 0
    manual_review_units: int = 0
    uncovered_region_ratio: float = 0.0
    units: list[UnitStageTelemetry] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        total_sent_px = sum(u.input_pixels_sent for u in self.units)
        total_full_px = sum(u.input_pixels_full_page_est for u in self.units)
        px_red_pct = (
            round(max(0.0, 1.0 - (float(total_sent_px) / float(total_full_px))) * 100.0, 2)
            if total_full_px > 0 and total_sent_px > 0
            else 0.0
        )
        total_units = len(self.units)
        cache_hit_rate = round((self.cache_hits / float(total_units)) * 100.0, 2) if total_units > 0 else 0.0
        dedup_saved = self.cache_hits + self.single_flight_coalesced + self.checkpoint_resumed_units
        dedup_denom = total_units + self.checkpoint_resumed_units
        dedup_rate = round((dedup_saved / float(dedup_denom)) * 100.0, 2) if dedup_denom > 0 else 0.0
        degraded_rate = round((self.degraded_units / float(total_units)) * 100.0, 2) if total_units > 0 else 0.0

        roi_ratio = round((self.roi_calls / float(max(1, self.planned_calls))) * 100.0, 2) if self.planned_calls > 0 else 0.0
        full_ratio = round((self.full_page_calls / float(max(1, self.planned_calls))) * 100.0, 2) if self.planned_calls > 0 else 0.0
        single_side_ratio = (
            round((self.single_side_calls / float(max(1, self.single_side_calls + self.dual_side_calls))) * 100.0, 2)
            if (self.single_side_calls + self.dual_side_calls) > 0
            else 0.0
        )

        return {
            "taskId": self.task_id,
            "jobId": self.job_id,
            "timingSeparation": {
                "userInteractiveWaitMs": round(self.user_interactive_wait_ms, 2),
                "deterministicBaselineMs": round(self.deterministic_baseline_ms, 2)
                if self.deterministic_baseline_ms is not None
                else None,
                "taskExtraElapsedMs": round(self.task_extra_elapsed_ms, 2),
                "queueAndSingleFlightWaitMs": round(
                    sum(u.queue_wait_ms + u.single_flight_wait_ms for u in self.units), 2
                ),
                "totalRemoteNetworkApiMs": round(sum(u.network_api_ms for u in self.units), 2),
            },
            "stagesMs": {
                "candidateGenerationMs": round(self.candidate_generation_ms, 2),
                "routingMs": round(self.routing_ms, 2),
                "pdfRenderMs": round(sum(u.pdf_render_ms for u in self.units), 2),
                "cacheLookupMs": round(sum(u.cache_lookup_ms for u in self.units), 2),
                "singleFlightWaitMs": round(sum(u.single_flight_wait_ms for u in self.units), 2),
                "queueWaitMs": round(sum(u.queue_wait_ms for u in self.units), 2),
                "requestBuildMs": round(sum(u.request_build_ms for u in self.units), 2),
                "networkApiMs": round(sum(u.network_api_ms for u in self.units), 2),
                "responseProcessMs": round(sum(u.response_process_ms for u in self.units), 2),
                "evidencePersistMs": round(sum(u.evidence_persist_ms for u in self.units), 2),
            },
            "costAttribution": {
                "plannedNaiveCalls": self.planned_naive_calls,
                "plannedCalls": self.planned_calls,
                "actualRemoteCalls": self.actual_remote_calls,
                "fullPageCalls": self.full_page_calls,
                "roiCalls": self.roi_calls,
                "fullPageCallPct": full_ratio,
                "roiCallPct": roi_ratio,
                "singleSideCalls": self.single_side_calls,
                "dualSideCalls": self.dual_side_calls,
                "singleSideCallPct": single_side_ratio,
                "cacheHits": self.cache_hits,
                "l1CacheHits": self.l1_cache_hits,
                "l2CacheHits": self.l2_cache_hits,
                "singleFlightCoalesced": self.single_flight_coalesced,
                "checkpointResumedUnits": self.checkpoint_resumed_units,
                "dedupEliminationRatePct": dedup_rate,
                "cacheHitRatePct": cache_hit_rate,
                "inputPixelsOriginal": total_full_px,
                "inputPixelsSent": total_sent_px,
                "inputPixelReductionPct": px_red_pct,
                "usefulEvidenceBlocks": sum(u.useful_evidence_blocks for u in self.units),
                "uncoveredRegionRatio": round(self.uncovered_region_ratio, 4),
                "degradedUnits": self.degraded_units,
                "degradedCallRatePct": degraded_rate,
                "manualReviewUnits": self.manual_review_units,
            },
            "units": [u.to_dict() for u in self.units],
        }


class GlobalTelemetryRegistry:
    """Thread-safe aggregate stage telemetry & honest historical latency calibration."""

    def __init__(self, *, max_samples_per_bucket: int = 100) -> None:
        self._lock = threading.Lock()
        self._max_samples = max(10, int(max_samples_per_bucket))
        self._latency_buckets: dict[tuple[str, str], deque[float]] = {}
        self._totals: dict[str, float] = {
            "plannedNaiveCalls": 0,
            "plannedCalls": 0,
            "actualRemoteCalls": 0,
            "roiCalls": 0,
            "fullPageCalls": 0,
            "singleSideCalls": 0,
            "dualSideCalls": 0,
            "cacheHits": 0,
            "singleFlightCoalesced": 0,
            "checkpointResumedUnits": 0,
            "inputPixelsOriginal": 0,
            "inputPixelsSent": 0,
            "degradedUnits": 0,
            "usefulEvidenceBlocks": 0,
        }
        self._recent_jobs: deque[dict[str, Any]] = deque(maxlen=30)

    def record_remote_latency(self, *, profile: str, is_full_page: bool, elapsed_ms: float) -> None:
        if elapsed_ms <= 0:
            return
        bucket_key = (profile.strip().lower(), "full_page" if is_full_page else "roi")
        with self._lock:
            dq = self._latency_buckets.get(bucket_key)
            if dq is None:
                dq = deque(maxlen=self._max_samples)
                self._latency_buckets[bucket_key] = dq
            dq.append(float(elapsed_ms))

    def get_historical_samples(self) -> dict[tuple[str, str], list[float]]:
        with self._lock:
            return {k: list(v) for k, v in self._latency_buckets.items()}

    def record_job_summary(self, summary: JobTelemetrySummary) -> None:
        d = summary.to_dict()
        ca = d["costAttribution"]
        with self._lock:
            for k in self._totals:
                self._totals[k] += float(ca.get(k) or 0)
            self._recent_jobs.appendleft(
                {
                    "taskId": summary.task_id,
                    "jobId": summary.job_id,
                    "plannedCalls": ca["plannedCalls"],
                    "actualRemoteCalls": ca["actualRemoteCalls"],
                    "cacheHits": ca["cacheHits"],
                    "singleFlightCoalesced": ca["singleFlightCoalesced"],
                    "roiCallPct": ca["roiCallPct"],
                    "inputPixelReductionPct": ca["inputPixelReductionPct"],
                    "taskExtraElapsedMs": d["timingSeparation"]["taskExtraElapsedMs"],
                }
            )

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            buckets_out: dict[str, dict[str, Any]] = {}
            for (prof, scope), dq in self._latency_buckets.items():
                arr = sorted(dq)
                n = len(arr)
                key = f"{prof}:{scope}"
                if n < 5:
                    buckets_out[key] = {
                        "sampleCount": n,
                        "minMs": round(arr[0], 2) if n else None,
                        "maxMs": round(arr[-1], 2) if n else None,
                        "avgMs": round(sum(arr) / n, 2) if n else None,
                        "p50Ms": None,
                        "p95Ms": None,
                        "uncertaintyNote": f"样本量不足（n={n}<5），不输出 P50/P95 以避免误导",
                    }
                else:
                    buckets_out[key] = {
                        "sampleCount": n,
                        "minMs": round(arr[0], 2),
                        "maxMs": round(arr[-1], 2),
                        "avgMs": round(sum(arr) / n, 2),
                        "p50Ms": round(arr[n // 2], 2),
                        "p95Ms": round(arr[min(n - 1, int(n * 0.95))], 2),
                        "uncertaintyNote": f"基于 {n} 条实测样本统计",
                    }

            orig_px = self._totals["inputPixelsOriginal"]
            sent_px = self._totals["inputPixelsSent"]
            px_red = round(max(0.0, 1.0 - (sent_px / orig_px)) * 100.0, 2) if orig_px > 0 and sent_px > 0 else 0.0
            planned = self._totals["plannedCalls"]
            actual = self._totals["actualRemoteCalls"]
            call_red = round(max(0.0, 1.0 - (actual / planned)) * 100.0, 2) if planned > 0 else 0.0

            return {
                "totals": {
                    **{k: int(v) for k, v in self._totals.items()},
                    "inputPixelReductionPct": px_red,
                    "remoteCallReductionFromPlannedPct": call_red,
                },
                "latencyCalibrationByBucket": buckets_out,
                "recentJobs": list(self._recent_jobs)[:15],
            }

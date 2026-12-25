"""Document AI Service facade, difficult-page selector, observability ring buffer & Fail-Closed overlay.

Guarantees:
1. OFF mode executes ZERO external network calls.
2. SHADOW mode records advisory evidence without altering deterministic `verdict`, `diffs`, or `coreChecks`.
3. ASSIST mode enriches difficult/low-confidence regions and cross-validates OCR/core fields,
   but is strictly prohibited from downgrading FAIL -> PASS, deleting deterministic diffs,
   or treating AI_TIMEOUT / AI_UNAVAILABLE / AI_PARTIAL as consistent.
4. Batch verification jobs are blocked by default (`DOCUMENT_AI_BATCH_ALLOWED=false`) so
   4C8G pure-CPU inference never starves scheduled batch verification.
"""

from __future__ import annotations

import copy
import hashlib
import logging
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from typing import Any, Callable

from app.services.document_ai.cache import DocumentAICache
from app.services.document_ai.circuit_breaker import CircuitBreaker
from app.services.document_ai.config import DocumentAIConfig
from app.services.document_ai.limiter import LimiterRejection, SingleFlightConcurrencyLimiter
from app.services.document_ai.normalizer import SchemaValidationError, normalize_paddle_response
from app.services.document_ai.paddle_client import PaddleDocumentAIProvider, PaddleTransportError
from app.services.document_ai.protocol import (
    DEGRADED_STATUSES,
    DocumentAIHealth,
    DocumentAIMode,
    DocumentAIProfile,
    DocumentAIProvider,
    DocumentAIRequest,
    DocumentAIResult,
    DocumentAIStatus,
)
from app.services.document_ai.security import (
    InputValidationError,
    redact_document_ai_text,
    validate_document_ai_input,
)

logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def select_difficult_pages(
    pages: list[dict[str, Any]],
    *,
    max_pages: int = 3,
    low_ocr_conf_threshold: float = 0.82,
) -> list[dict[str, Any]]:
    """Select candidate pages that benefit from external Document AI (never blindly all pages)."""
    if max_pages <= 0 or not pages:
        return []

    scored: list[tuple[int, int, str]] = []
    for p in pages:
        pno = int(p.get("pageNumber") or 0)
        if pno <= 0:
            continue
        reasons: list[str] = []
        priority = 0
        if p.get("garbledNativeText"):
            priority += 100
            reasons.append("garbled_cmap")
        if p.get("ocrError"):
            priority += 90
            reasons.append("local_ocr_error")
        if p.get("needsOcr") or not p.get("textExtractable", True):
            priority += 70
            reasons.append("scanned_page")
        if p.get("needsHybridOcr"):
            priority += 50
            reasons.append("hybrid_ocr_region")

        ocr_blocks = p.get("ocrBlocks") or []
        if ocr_blocks:
            confs = [
                float(b.get("confidence", b.get("score")))
                for b in ocr_blocks
                if isinstance(b, dict) and (b.get("confidence") is not None or b.get("score") is not None)
            ]
            if confs and (sum(confs) / len(confs)) < low_ocr_conf_threshold:
                priority += 60
                reasons.append("low_local_ocr_confidence")

        tables = p.get("tables") or []
        if len(tables) >= 2:
            priority += 30
            reasons.append("multi_table_layout")

        if priority > 0:
            scored.append((priority, pno, ",".join(reasons)))

    scored.sort(key=lambda item: (-item[0], item[1]))
    return [
        {"pageNumber": pno, "priority": prio, "reason": reason}
        for prio, pno, reason in scored[:max_pages]
    ]


class DocumentAIService:
    """Thread-safe orchestrator for Document AI calls, caching, circuit-breaking & telemetry."""

    def __init__(
        self,
        config: DocumentAIConfig | None = None,
        *,
        provider: DocumentAIProvider | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._config = config or DocumentAIConfig.from_env()
        self._clock = clock or time.monotonic
        self._provider: DocumentAIProvider = provider or PaddleDocumentAIProvider(self._config)
        self._cb = CircuitBreaker(
            failure_threshold=self._config.cb_failure_threshold,
            recovery_seconds=self._config.cb_recovery_seconds,
            clock=self._clock,
        )
        self._limiter = SingleFlightConcurrencyLimiter(
            max_concurrency=self._config.max_concurrency,
            queue_maxsize=self._config.queue_maxsize,
            queue_timeout_seconds=self._config.queue_timeout_seconds,
            post_timeout_cooldown_seconds=self._config.post_timeout_cooldown_seconds,
            lock_file_path=self._config.lock_file_path,
            clock=self._clock,
        )
        self._cache = DocumentAICache(
            max_entries=self._config.cache_max_entries,
            ttl_seconds=self._config.cache_ttl_seconds,
            clock=self._clock,
        )

        self._metrics_lock = threading.Lock()
        self._total_calls = 0
        self._success_calls = 0
        self._failed_calls = 0
        self._degrade_reasons: dict[str, int] = {}
        self._latencies_ms: deque[float] = deque(maxlen=200)
        self._recent_traces: deque[dict[str, Any]] = deque(maxlen=50)
        self._last_health: DocumentAIHealth | None = None
        self._last_health_mono: float = 0.0

    @property
    def config(self) -> DocumentAIConfig:
        return self._config

    def _record_metrics(self, result: DocumentAIResult, *, task_id: str | None = None) -> None:
        with self._metrics_lock:
            self._total_calls += 1
            if result.ok:
                self._success_calls += 1
            elif result.status != DocumentAIStatus.DISABLED:
                self._failed_calls += 1
                key = result.status.value
                self._degrade_reasons[key] = self._degrade_reasons.get(key, 0) + 1
            if result.elapsed_ms > 0:
                self._latencies_ms.append(float(result.elapsed_ms))
            self._recent_traces.appendleft(
                {
                    "requestId": result.request_id,
                    "taskId": task_id,
                    "provider": result.provider,
                    "profile": result.profile,
                    "mode": result.mode.value,
                    "status": result.status.value,
                    "ok": result.ok,
                    "cacheHit": result.cache_hit,
                    "degraded": result.degraded,
                    "degradeReason": result.degrade_reason,
                    "elapsedMs": round(result.elapsed_ms, 2),
                    "receivedPages": result.received_pages,
                    "expectedPages": result.expected_pages,
                    "at": _utc_now_iso(),
                }
            )

    def check_health(self, *, force_probe: bool = False, cache_ttl_seconds: float = 15.0) -> DocumentAIHealth:
        now_mono = self._clock()
        if (
            not force_probe
            and self._last_health is not None
            and (now_mono - self._last_health_mono) < cache_ttl_seconds
        ):
            return self._last_health

        if not self._config.enabled and not force_probe:
            health = DocumentAIHealth(
                reachable=False,
                healthy=False,
                provider=self._provider.provider_name,
                endpoint_configured=self._config.configured,
                expected_profile=self._config.profile.value,
                model_version=self._config.model_version,
                error="DOCUMENT_AI_ENABLED=false（已关闭）",
                checked_at=_utc_now_iso(),
            )
            self._last_health = health
            self._last_health_mono = now_mono
            return health

        health = self._provider.health_check(timeout_seconds=self._config.health_timeout_seconds)
        self._last_health = health
        self._last_health_mono = now_mono
        return health

    def reset_circuit_breaker(self) -> dict[str, Any]:
        self._cb.reset()
        self._limiter.clear_busy_cooldown()
        return self._cb.snapshot()

    def parse_page(
        self,
        request: DocumentAIRequest,
        *,
        is_sync_interactive: bool = True,
    ) -> DocumentAIResult:
        mode = self._config.effective_mode
        req_id = request.request_id or f"DAI-{uuid.uuid4().hex[:10].upper()}"
        cfg_hash = self._config.config_hash
        content_sha = hashlib.sha256(request.image_bytes).hexdigest() if request.image_bytes else ""

        def _make_degraded(
            status: DocumentAIStatus,
            reason: str,
            *,
            elapsed_ms: float = 0.0,
            pages: list[Any] | None = None,
        ) -> DocumentAIResult:
            safe_reason = redact_document_ai_text(
                reason,
                secrets=(self._config.auth_token,),
                max_chars=300,
            )
            res = DocumentAIResult(
                status=status,
                mode=mode,
                provider=self._provider.provider_name,
                profile=request.profile.value,
                request_id=req_id,
                pages=pages or [],
                expected_pages=request.expected_pages,
                received_pages=len(pages or []),
                model_version=self._config.model_version,
                content_sha256=content_sha,
                config_hash=cfg_hash,
                elapsed_ms=elapsed_ms,
                cache_hit=False,
                degraded=(status in DEGRADED_STATUSES),
                degrade_reason=status.value if status in DEGRADED_STATUSES else "",
                error_message=safe_reason,
                contract_verified=False,
            )
            self._record_metrics(res, task_id=request.task_id)
            return res

        if mode == DocumentAIMode.OFF:
            return _make_degraded(DocumentAIStatus.DISABLED, "Document AI 未启用（DOCUMENT_AI_ENABLED=false）")

        if request.is_batch and not self._config.batch_allowed:
            return _make_degraded(
                DocumentAIStatus.BATCH_BLOCKED,
                "批量核验默认禁止调用外部 Document AI，已保持原有确定性引擎链路",
            )

        if request.profile == DocumentAIProfile.VL and is_sync_interactive and not self._config.vl_allowed_in_sync:
            return _make_degraded(
                DocumentAIStatus.PROFILE_MISMATCH,
                "PaddleOCR-VL-1.8 尚未通过性能验收，禁止在常规同步对比链路中调用，仅允许异步/Shadow 困难页调用",
            )

        if request.profile != self._config.profile:
            return _make_degraded(
                DocumentAIStatus.PROFILE_MISMATCH,
                f"请求档位 {request.profile.value} 与当前配置的远端运行档位 {self._config.profile.value} 不一致；禁止自动切换远端服务，已安全降级",
            )

        try:
            validate_document_ai_input(
                image_bytes=request.image_bytes,
                filename=request.filename,
                remote_url=request.remote_url,
                max_payload_bytes=self._config.max_payload_bytes,
                max_image_pixels=self._config.max_image_pixels,
            )
        except InputValidationError as exc:
            return _make_degraded(DocumentAIStatus.INPUT_REJECTED, str(exc))

        if self._config.cache_enabled and content_sha:
            cached_pages = self._cache.get(
                content_sha256=content_sha,
                profile=request.profile.value,
                model_version=self._config.model_version,
                config_hash=cfg_hash,
            )
            if cached_pages is not None:
                res = DocumentAIResult(
                    status=DocumentAIStatus.OK,
                    mode=mode,
                    provider=self._provider.provider_name,
                    profile=request.profile.value,
                    request_id=req_id,
                    pages=cached_pages,
                    expected_pages=request.expected_pages,
                    received_pages=len(cached_pages),
                    model_version=self._config.model_version,
                    content_sha256=content_sha,
                    config_hash=cfg_hash,
                    elapsed_ms=0.0,
                    cache_hit=True,
                    degraded=False,
                    contract_verified=False,
                )
                self._record_metrics(res, task_id=request.task_id)
                return res

        allowed, cb_state = self._cb.allow_request()
        if not allowed:
            return _make_degraded(
                DocumentAIStatus.CIRCUIT_OPEN,
                f"Document AI 熔断器处于 {cb_state} 状态，已快速降级至确定性引擎",
            )

        t0 = self._clock()
        try:
            with self._limiter.acquire():
                inf_timeout = self._config.inference_timeout_for(request.profile)
                raw_response = self._provider.parse_page(request, timeout_seconds=inf_timeout)
        except LimiterRejection as exc:
            elapsed_ms = (self._clock() - t0) * 1000.0
            status_map = {
                "queue_full": DocumentAIStatus.QUEUE_FULL,
                "queue_timeout": DocumentAIStatus.AI_TIMEOUT,
                "server_busy": DocumentAIStatus.SERVER_BUSY,
            }
            return _make_degraded(
                status_map.get(exc.code, DocumentAIStatus.QUEUE_FULL),
                exc.message,
                elapsed_ms=elapsed_ms,
            )
        except PaddleTransportError as exc:
            elapsed_ms = (self._clock() - t0) * 1000.0
            if exc.is_timeout:
                self._limiter.mark_client_timeout()
                self._cb.record_failure(f"timeout:{exc}")
                return _make_degraded(DocumentAIStatus.AI_TIMEOUT, str(exc), elapsed_ms=elapsed_ms)
            if exc.status_code == 404:
                self._cb.record_failure(f"profile_mismatch_404:{exc}")
                return _make_degraded(DocumentAIStatus.PROFILE_MISMATCH, str(exc), elapsed_ms=elapsed_ms)
            self._cb.record_failure(str(exc))
            return _make_degraded(DocumentAIStatus.AI_UNAVAILABLE, str(exc), elapsed_ms=elapsed_ms)
        except Exception as exc:  # noqa: BLE001
            elapsed_ms = (self._clock() - t0) * 1000.0
            self._cb.record_failure(f"{type(exc).__name__}:{exc}")
            return _make_degraded(
                DocumentAIStatus.AI_UNAVAILABLE,
                f"调用异常（{type(exc).__name__}）：{exc}",
                elapsed_ms=elapsed_ms,
            )

        elapsed_ms = (self._clock() - t0) * 1000.0

        try:
            pages, is_partial, partial_reason = normalize_paddle_response(
                raw_response,
                profile=request.profile,
                base_page_no=request.page_no,
                expected_pages=request.expected_pages,
            )
        except SchemaValidationError as exc:
            self._cb.record_failure(f"schema:{exc}")
            return _make_degraded(DocumentAIStatus.AI_UNAVAILABLE, str(exc), elapsed_ms=elapsed_ms)

        if is_partial:
            self._cb.record_failure(f"partial:{partial_reason}")
            return _make_degraded(
                DocumentAIStatus.AI_PARTIAL,
                partial_reason,
                elapsed_ms=elapsed_ms,
                pages=pages,
            )

        self._cb.record_success()
        if self._config.cache_enabled and content_sha:
            self._cache.put(
                content_sha256=content_sha,
                profile=request.profile.value,
                model_version=self._config.model_version,
                config_hash=cfg_hash,
                pages=pages,
            )

        res = DocumentAIResult(
            status=DocumentAIStatus.OK,
            mode=mode,
            provider=self._provider.provider_name,
            profile=request.profile.value,
            request_id=req_id,
            pages=pages,
            expected_pages=request.expected_pages,
            received_pages=len(pages),
            model_version=self._config.model_version,
            content_sha256=content_sha,
            config_hash=cfg_hash,
            elapsed_ms=elapsed_ms,
            cache_hit=False,
            degraded=False,
            contract_verified=False,
        )
        self._record_metrics(res, task_id=request.task_id)
        return res

    def apply_document_ai_overlay(
        self,
        deterministic_result: dict[str, Any],
        ai_results: list[DocumentAIResult],
    ) -> dict[str, Any]:
        mode = self._config.effective_mode
        out = copy.deepcopy(deterministic_result)
        if mode == DocumentAIMode.OFF or not ai_results:
            out["documentAi"] = {
                "enabled": False,
                "mode": mode.value,
                "applied": False,
                "authoritativeSource": "deterministic_engine",
                "results": [],
            }
            return out

        degraded_items = [r for r in ai_results if r.degraded]
        ok_items = [r for r in ai_results if r.ok]

        advisory_notes: list[str] = []
        if degraded_items:
            reasons = sorted({r.status.value for r in degraded_items})
            advisory_notes.append(
                f"外部文档解析存在 {len(degraded_items)} 页降级（{', '.join(reasons)}），已自动回退至确定性引擎，未将降级页判为一致。"
            )
        if mode == DocumentAIMode.SHADOW:
            advisory_notes.append("当前为 SHADOW 影子模式：仅留存结构化辅助证据，不改变权威核验结论。")
        elif mode == DocumentAIMode.ASSIST:
            advisory_notes.append("当前为 ASSIST 辅助复核模式：仅补充困难区域证据，确定性差异与核心字段护栏保持权威不可覆写。")

        out["documentAi"] = {
            "enabled": True,
            "mode": mode.value,
            "applied": True,
            "authoritativeSource": "deterministic_engine",
            "verdictMutated": False,
            "diffsMutated": False,
            "coreChecksMutated": False,
            "okCount": len(ok_items),
            "degradedCount": len(degraded_items),
            "advisoryNotes": advisory_notes,
            "results": [r.to_dict() for r in ai_results],
        }
        return out

    def get_observability_snapshot(self) -> dict[str, Any]:
        with self._metrics_lock:
            lats = sorted(self._latencies_ms)
            p50 = round(lats[len(lats) // 2], 2) if lats else None
            p95 = round(lats[min(len(lats) - 1, int(len(lats) * 0.95))], 2) if lats else None
            avg = round(sum(lats) / len(lats), 2) if lats else None
            effective_attempts = self._success_calls + self._failed_calls
            success_rate = (
                round((self._success_calls / effective_attempts) * 100.0, 2)
                if effective_attempts > 0
                else None
            )
            return {
                "totalCalls": self._total_calls,
                "successCalls": self._success_calls,
                "failedCalls": self._failed_calls,
                "successRatePct": success_rate,
                "latencyMs": {"avg": avg, "p50": p50, "p95": p95},
                "degradeReasons": dict(self._degrade_reasons),
                "cache": self._cache.snapshot(),
                "recentTraces": list(self._recent_traces)[:20],
            }

    def get_diagnostics_snapshot(self, *, force_health_probe: bool = False) -> dict[str, Any]:
        health = self.check_health(force_probe=force_health_probe)
        return {
            "config": self._config.to_public_dict(),
            "health": health.to_dict(),
            "circuitBreaker": self._cb.snapshot(),
            "limiter": self._limiter.snapshot(),
            "cache": self._cache.snapshot(),
            "observability": self.get_observability_snapshot(),
            "generatedAt": _utc_now_iso(),
        }


_DEFAULT_LOCK = threading.Lock()
_DEFAULT_SERVICE: DocumentAIService | None = None


def get_document_ai_service() -> DocumentAIService:
    global _DEFAULT_SERVICE
    with _DEFAULT_LOCK:
        if _DEFAULT_SERVICE is None:
            _DEFAULT_SERVICE = DocumentAIService()
        return _DEFAULT_SERVICE


def reset_document_ai_service(service: DocumentAIService | None = None) -> None:
    global _DEFAULT_SERVICE
    with _DEFAULT_LOCK:
        _DEFAULT_SERVICE = service

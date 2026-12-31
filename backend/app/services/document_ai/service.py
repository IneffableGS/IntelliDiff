"""Document AI Service facade, difficult-page selector, observability & Fail-Closed overlay."""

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

from app.services.document_ai.api_capabilities import (
    API_CAPABILITIES_VERSION,
    build_validated_request_params,
    compute_semantic_params_hash,
    get_capability_matrix_snapshot,
)
from app.services.document_ai.budget_telemetry import (
    GlobalTelemetryRegistry,
    extract_server_telemetry_if_present,
)
from app.services.document_ai.circuit_breaker import CircuitBreaker
from app.services.document_ai.config import DocumentAIConfig
from app.services.document_ai.limiter import LimiterRejection, SingleFlightConcurrencyLimiter
from app.services.document_ai.normalizer import (
    SchemaValidationError,
    is_page_evidence_empty,
    normalize_paddle_response,
)
from app.services.document_ai.paddle_client import PaddleDocumentAIProvider, PaddleTransportError
from app.services.document_ai.persistent_cache import (
    NORMALIZER_PROTOCOL_VERSION,
    EvidenceCacheKey,
    PersistentEvidenceCache,
    compute_normalized_pixel_fingerprint,
)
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
from app.services.document_ai.single_flight import CrossProcessSingleFlight
from app.services.document_ai.state_store import CrossProcessStateStore

logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def select_difficult_pages(
    pages: list[dict[str, Any]],
    *,
    max_pages: int = 3,
    low_ocr_conf_threshold: float = 0.82,
) -> list[dict[str, Any]]:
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
    def __init__(
        self,
        config: DocumentAIConfig | None = None,
        *,
        provider: DocumentAIProvider | None = None,
        state_store: CrossProcessStateStore | None = None,
        clock: Callable[[], float] | None = None,
        epoch_clock: Callable[[], float] | None = None,
    ) -> None:
        self._config = config or DocumentAIConfig.from_env()
        self._clock = clock or time.monotonic
        self._epoch_clock = epoch_clock or time.time
        self._state_store = state_store or CrossProcessStateStore(
            self._config.resolved_state_file_path,
            epoch_clock=self._epoch_clock,
        )
        self._provider: DocumentAIProvider = provider or PaddleDocumentAIProvider(self._config)
        self._cb = CircuitBreaker(
            state_store=self._state_store,
            failure_threshold=self._config.cb_failure_threshold,
            recovery_seconds=self._config.cb_recovery_seconds,
            epoch_clock=self._epoch_clock,
        )
        self._limiter = SingleFlightConcurrencyLimiter(
            state_store=self._state_store,
            max_concurrency=self._config.max_concurrency,
            queue_maxsize=self._config.queue_maxsize,
            queue_timeout_seconds=self._config.queue_timeout_seconds,
            clock=self._clock,
        )
        cache_db = (
            self._config.cache_db_path.strip()
            if self._config.cache_db_path.strip()
            else (
                str(self._state_store.state_path.with_name("evidence_cache.sqlite3"))
                if self._config.persistent_cache_enabled
                else None
            )
        )
        self._cache = PersistentEvidenceCache(
            db_path=cache_db,
            l1_max_entries=self._config.cache_max_entries,
            l2_max_entries=self._config.cache_l2_max_entries,
            max_disk_bytes=self._config.cache_max_disk_mb * 1024 * 1024,
            ttl_seconds=self._config.cache_ttl_seconds,
            epoch_clock=epoch_clock or clock or time.time,
            mono_clock=self._clock,
        )
        self._single_flight = CrossProcessSingleFlight(
            state_store=self._state_store,
            epoch_clock=self._epoch_clock,
            mono_clock=self._clock,
        )
        self._telemetry = GlobalTelemetryRegistry()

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

    @property
    def state_store(self) -> CrossProcessStateStore:
        return self._state_store

    @property
    def evidence_cache(self) -> PersistentEvidenceCache:
        return self._cache

    @property
    def single_flight(self) -> CrossProcessSingleFlight:
        return self._single_flight

    @property
    def telemetry(self) -> GlobalTelemetryRegistry:
        return self._telemetry

    def clear_evidence_cache(self) -> dict[str, Any]:
        removed = self._cache.clear()
        return {"removedEntries": removed, "cache": self._cache.snapshot()}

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

        if force_probe:
            allowed_probe, wait_rem = self._state_store.try_claim_health_probe_slot(
                min_interval_seconds=self._config.health_probe_min_interval_seconds,
            )
            if not allowed_probe and self._last_health is not None:
                return self._last_health
            if not allowed_probe:
                return DocumentAIHealth(
                    reachable=False,
                    healthy=False,
                    provider=self._provider.provider_name,
                    endpoint_configured=self._config.configured,
                    expected_profile=self._config.profile.value,
                    model_version=self._config.model_version,
                    error=f"实时探活触发频率限制，请在 {wait_rem}s 后重试",
                    checked_at=_utc_now_iso(),
                )

        health = self._provider.health_check(timeout_seconds=self._config.health_timeout_seconds)
        self._last_health = health
        self._last_health_mono = now_mono
        return health

    def reset_circuit_breaker(self) -> dict[str, Any]:
        res = self._cb.reset()
        return {
            "circuitBreaker": self._cb.snapshot(),
            "remoteBusyUncertain": bool(res.get("remoteBusyUncertain")),
            "remoteBusyReason": str(res.get("remoteBusyReason") or ""),
            "stateIntegrityError": str(res.get("stateIntegrityError") or ""),
        }

    def acknowledge_remote_idle(
        self,
        *,
        operator: str,
        reason: str,
        evidence: str,
        task_id: str = "",
    ) -> dict[str, Any]:
        clean_op = str(operator or "").strip()
        clean_reason = str(reason or "").strip()
        clean_evidence = str(evidence or "").strip()
        if not clean_op:
            raise ValueError("缺少管理员操作人标识")
        if len(clean_reason) < 6:
            raise ValueError("请填写至少 6 个字符的空闲确认原因")
        if len(clean_evidence) < 8:
            raise ValueError("请提供至少 8 个字符的远端空闲核验依据（如 status.sh / 日志 / ps 输出摘要）")
        return self._state_store.acknowledge_remote_idle(
            operator=clean_op,
            reason=clean_reason,
            evidence=clean_evidence,
            task_id=str(task_id or "").strip(),
        )

    def parse_page(
        self,
        request: DocumentAIRequest,
        *,
        is_sync_interactive: bool = True,
        timeout_override_seconds: float | None = None,
    ) -> DocumentAIResult:
        mode = self._config.effective_mode
        contract_ok, contract_reason = self._config.contract_verification_status()
        req_id = request.request_id or f"DAI-{uuid.uuid4().hex[:10].upper()}"
        cfg_hash = self._config.config_hash
        content_sha = hashlib.sha256(request.image_bytes).hexdigest() if request.image_bytes else ""

        def _make_degraded(
            status: DocumentAIStatus,
            reason: str,
            *,
            elapsed_ms: float = 0.0,
            pages: list[Any] | None = None,
            remote_invoked: bool = False,
            remote_state: str = "not_invoked",
            extra_metadata: dict[str, Any] | None = None,
        ) -> DocumentAIResult:
            safe_reason = redact_document_ai_text(
                reason,
                secrets=(self._config.auth_token,),
                max_chars=300,
            )
            meta = {
                "contractReason": contract_reason,
                "remoteInvoked": remote_invoked,
                "remoteExecutionState": remote_state,
            }
            if extra_metadata:
                meta.update(extra_metadata)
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
                contract_verified=contract_ok,
                metadata=meta,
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

        try:
            validated_params = build_validated_request_params(
                profile=request.profile,
                coverage_scope=request.coverage_scope,
                verified_optional_params=self._config.verified_optional_params,
                requested_overrides=request.optional_param_overrides,
                allow_skip_layout_on_single_element=self._config.allow_skip_layout_on_single_element,
            )
        except ValueError as exc:
            return _make_degraded(DocumentAIStatus.INPUT_REJECTED, str(exc))

        sem_hash = compute_semantic_params_hash(profile=request.profile, params=validated_params)
        norm_pix_sha, input_dims, color_space = compute_normalized_pixel_fingerprint(request.image_bytes)
        extra_ctx_hash = hashlib.sha256(
            f"ep={request.expected_pages}|scope={request.coverage_scope}|mime={request.mime_type}".encode("utf-8")
        ).hexdigest()[:16]
        cache_key = EvidenceCacheKey(
            input_sha256=content_sha,
            provider=self._provider.provider_name,
            profile=request.profile.value,
            model_version=self._config.model_version,
            contract_fingerprint=self._config.expected_contract_fingerprint,
            request_type=request.coverage_scope or "full_page",
            semantic_params_hash=sem_hash,
            preprocessing_version=request.preprocessing_version,
            render_policy_version=request.render_policy_version,
            normalizer_version=NORMALIZER_PROTOCOL_VERSION,
            namespace=request.namespace or "default",
            normalized_pixel_sha256=norm_pix_sha,
            input_dimensions=input_dims,
            color_space=color_space,
            model_weight_fingerprint=self._config.model_weight_fingerprint or self._config.model_version,
            layout_model_fingerprint=self._config.layout_model_fingerprint or (
                f"layout:{API_CAPABILITIES_VERSION}" if request.profile == DocumentAIProfile.VL else "none"
            ),
            pipeline_fingerprint=f"paddlex-v2:{self._provider.provider_name}:{request.profile.value}:{API_CAPABILITIES_VERSION}",
            output_schema_version=NORMALIZER_PROTOCOL_VERSION,
            extra_context_hash=extra_ctx_hash,
        )

        stage_timings: dict[str, float] = {
            "cacheLookupMs": 0.0,
            "singleFlightWaitMs": 0.0,
            "queueWaitMs": 0.0,
            "requestBuildMs": 0.0,
            "networkApiMs": 0.0,
            "responseProcessMs": 0.0,
        }

        if self._config.cache_enabled and content_sha:
            lookup = self._cache.get(cache_key, target_page_no=request.page_no)
            stage_timings["cacheLookupMs"] = round(lookup.lookup_ms, 2)
            if lookup.hit and lookup.pages is not None:
                res = DocumentAIResult(
                    status=DocumentAIStatus.OK,
                    mode=mode,
                    provider=self._provider.provider_name,
                    profile=request.profile.value,
                    request_id=req_id,
                    pages=lookup.pages,
                    expected_pages=request.expected_pages,
                    received_pages=len(lookup.pages),
                    model_version=self._config.model_version,
                    content_sha256=content_sha,
                    config_hash=cfg_hash,
                    elapsed_ms=lookup.lookup_ms,
                    cache_hit=True,
                    cache_tier=lookup.tier,
                    coalesced=False,
                    degraded=False,
                    contract_verified=contract_ok,
                    stage_timings_ms=stage_timings,
                    metadata={
                        "contractReason": contract_reason,
                        "cacheKeyDigest": cache_key.digest[:16],
                        "coverageScope": request.coverage_scope,
                        "remoteExecutionState": "not_invoked",
                    },
                )
                self._record_metrics(res, task_id=request.task_id)
                return res

        snap = self._state_store.read_snapshot()
        if snap.get("stateIntegrityError"):
            return _make_degraded(
                DocumentAIStatus.STATE_STORE_ERROR,
                str(snap.get("stateIntegrityError")),
            )
        if snap.get("remoteBusyUncertain"):
            return _make_degraded(
                DocumentAIStatus.SERVER_BUSY,
                f"远端模型服务处于忙碌未确认状态（Fail-Closed）：{snap.get('remoteBusyReason') or '前次超时/中断未确认完成'}",
            )

        inf_timeout = self._config.inference_timeout_for(
            request.profile,
            diagnostic_long_run=bool(request.diagnostic_long_run),
        )
        if timeout_override_seconds is not None and timeout_override_seconds > 0:
            inf_timeout = min(inf_timeout, max(0.5, float(timeout_override_seconds)))

        # Cross-task & cross-process Single-Flight coalescing (P0-5)
        sf_claim = None
        if self._config.single_flight_enabled and self._config.cache_enabled and content_sha:
            sf_claim = self._single_flight.claim_or_join(
                cache_key=cache_key.digest,
                request_id=req_id,
                lease_seconds=max(60.0, inf_timeout + 60.0),
            )
            if sf_claim.role == "blocked":
                st = (
                    DocumentAIStatus.STATE_STORE_ERROR
                    if sf_claim.block_code == "state_store_error"
                    else DocumentAIStatus.SERVER_BUSY
                )
                return _make_degraded(st, sf_claim.block_message)
            if sf_claim.role == "waiter":
                wait_budget = max(inf_timeout, self._config.single_flight_wait_timeout_seconds)
                outcome = self._single_flight.wait_for_leader(
                    claim=sf_claim,
                    timeout_seconds=wait_budget,
                    cancel_check=request.cancel_check,
                )
                stage_timings["singleFlightWaitMs"] = round(outcome.waited_ms, 2)
                if outcome.status == "completed":
                    lookup2 = self._cache.get(cache_key, target_page_no=request.page_no)
                    stage_timings["cacheLookupMs"] = round(stage_timings["cacheLookupMs"] + lookup2.lookup_ms, 2)
                    if lookup2.hit and lookup2.pages is not None:
                        res = DocumentAIResult(
                            status=DocumentAIStatus.OK,
                            mode=mode,
                            provider=self._provider.provider_name,
                            profile=request.profile.value,
                            request_id=req_id,
                            pages=lookup2.pages,
                            expected_pages=request.expected_pages,
                            received_pages=len(lookup2.pages),
                            model_version=self._config.model_version,
                            content_sha256=content_sha,
                            config_hash=cfg_hash,
                            elapsed_ms=outcome.waited_ms,
                            cache_hit=True,
                            cache_tier=lookup2.tier,
                            coalesced=True,
                            degraded=False,
                            contract_verified=contract_ok,
                            stage_timings_ms=stage_timings,
                            metadata={
                                "contractReason": contract_reason,
                                "coalescedWithRequestId": sf_claim.leader_request_id,
                                "cacheKeyDigest": cache_key.digest[:16],
                                "coverageScope": request.coverage_scope,
                                "remoteExecutionState": "not_invoked",
                            },
                        )
                        self._record_metrics(res, task_id=request.task_id)
                        return res
                    return _make_degraded(
                        DocumentAIStatus.AI_UNAVAILABLE,
                        "在途共享推理已完成但缓存未命中，已安全降级（未重复提交）",
                        elapsed_ms=outcome.waited_ms,
                    )
                if outcome.status == "failed_uncertain":
                    return _make_degraded(
                        DocumentAIStatus.SERVER_BUSY,
                        outcome.error_message,
                        elapsed_ms=outcome.waited_ms,
                    )
                if outcome.status == "wait_timeout":
                    return _make_degraded(
                        DocumentAIStatus.AI_TIMEOUT,
                        outcome.error_message,
                        elapsed_ms=outcome.waited_ms,
                    )
                return _make_degraded(
                    DocumentAIStatus.AI_UNAVAILABLE,
                    outcome.error_message or f"在途共享推理未成功（{outcome.status}）",
                    elapsed_ms=outcome.waited_ms,
                )

        leader_finished = False

        def _finish_sf(succeeded: bool, *, remote_uncertain: bool = False, err: str = "") -> None:
            nonlocal leader_finished
            if sf_claim is not None and sf_claim.role == "leader" and not leader_finished:
                leader_finished = True
                self._single_flight.finish_leader(
                    cache_key=sf_claim.cache_key,
                    flight_id=sf_claim.flight_id,
                    succeeded=succeeded,
                    remote_uncertain=remote_uncertain,
                    error_message=err,
                )

        # DEF-02: Guaranteed Single-Flight leader lease release on EVERY return or exception path
        try:
            allowed, cb_state = self._cb.allow_request()
            if not allowed:
                _finish_sf(False, err=f"circuit_{cb_state}")
                return _make_degraded(
                    DocumentAIStatus.CIRCUIT_OPEN,
                    f"Document AI 熔断器处于 {cb_state} 状态，已快速降级至确定性引擎",
                )

            t0 = self._clock()
            t_net_start = t0
            remote_invoked = False
            try:
                with self._limiter.acquire(
                    request_id=req_id,
                    profile=request.profile.value,
                    inference_timeout_seconds=inf_timeout,
                ):
                    t_net_start = self._clock()
                    stage_timings["queueWaitMs"] = round(max(0.0, (t_net_start - t0) * 1000.0), 2)
                    remote_invoked = True
                    try:
                        raw_response = self._provider.parse_page(request, timeout_seconds=inf_timeout)
                    except PaddleTransportError as exc:
                        if exc.remote_state_uncertain:
                            self._limiter.mark_remote_busy_uncertain(
                                request_id=req_id,
                                reason=str(exc),
                            )
                        raise
                    t_net_end = self._clock()
                    total_call_ms = max(0.0, (t_net_end - t_net_start) * 1000.0)
                    build_ms = float(getattr(self._provider, "last_request_build_ms", 0.0) or 0.0)
                    stage_timings["requestBuildMs"] = round(min(total_call_ms, build_ms), 2)
                    stage_timings["networkApiMs"] = round(max(0.0, total_call_ms - stage_timings["requestBuildMs"]), 2)
            except LimiterRejection as exc:
                elapsed_ms = (self._clock() - t0) * 1000.0
                _finish_sf(False, remote_uncertain=(exc.code == "server_busy"), err=exc.message)
                status_map = {
                    "queue_full": DocumentAIStatus.QUEUE_FULL,
                    "queue_timeout": DocumentAIStatus.AI_TIMEOUT,
                    "server_busy": DocumentAIStatus.SERVER_BUSY,
                    "state_store_error": DocumentAIStatus.STATE_STORE_ERROR,
                }
                return _make_degraded(
                    status_map.get(exc.code, DocumentAIStatus.QUEUE_FULL),
                    exc.message,
                    elapsed_ms=elapsed_ms,
                    remote_invoked=False,
                    remote_state="not_invoked",
                )
            except PaddleTransportError as exc:
                elapsed_ms = (self._clock() - t0) * 1000.0
                _finish_sf(False, remote_uncertain=exc.remote_state_uncertain, err=str(exc))
                phase = getattr(exc, "error_phase", "unknown")
                extra_meta: dict[str, Any] = {"errorPhase": phase}
                if exc.status_code is not None:
                    extra_meta["httpStatusCode"] = exc.status_code
                if exc.retry_after_seconds is not None:
                    extra_meta["retryAfterSeconds"] = exc.retry_after_seconds
                rem_st = "uncertain_after_timeout" if exc.remote_state_uncertain else "failed_known"
                # Pre-send URL validation errors did not actually invoke remote HTTP
                actually_invoked = remote_invoked and phase != "url_validation"
                if exc.is_timeout:
                    self._cb.record_failure(f"timeout:{exc}")
                    return _make_degraded(
                        DocumentAIStatus.AI_TIMEOUT,
                        str(exc),
                        elapsed_ms=elapsed_ms,
                        remote_invoked=actually_invoked,
                        remote_state=rem_st,
                        extra_metadata=extra_meta,
                    )
                if exc.status_code == 404:
                    self._cb.record_failure(f"profile_mismatch_404:{exc}")
                    return _make_degraded(
                        DocumentAIStatus.PROFILE_MISMATCH,
                        str(exc),
                        elapsed_ms=elapsed_ms,
                        remote_invoked=actually_invoked,
                        remote_state=rem_st,
                        extra_metadata=extra_meta,
                    )
                # DEF-10: HTTP 429 is remote rate-limit / server busy (advisory Retry-After only, NO auto-retry)
                if exc.status_code == 429:
                    return _make_degraded(
                        DocumentAIStatus.SERVER_BUSY,
                        str(exc),
                        elapsed_ms=elapsed_ms,
                        remote_invoked=actually_invoked,
                        remote_state=rem_st,
                        extra_metadata=extra_meta,
                    )
                # DEF-10: Per-request client errors (HTTP 400/422) MUST NOT trip the global circuit breaker
                if exc.status_code in {400, 422}:
                    return _make_degraded(
                        DocumentAIStatus.INPUT_REJECTED,
                        str(exc),
                        elapsed_ms=elapsed_ms,
                        remote_invoked=actually_invoked,
                        remote_state=rem_st,
                        extra_metadata=extra_meta,
                    )
                self._cb.record_failure(str(exc))
                return _make_degraded(
                    DocumentAIStatus.AI_UNAVAILABLE,
                    str(exc),
                    elapsed_ms=elapsed_ms,
                    remote_invoked=actually_invoked,
                    remote_state=rem_st,
                    extra_metadata=extra_meta,
                )
            except Exception as exc:  # noqa: BLE001
                elapsed_ms = (self._clock() - t0) * 1000.0
                _finish_sf(False, remote_uncertain=False, err=f"{type(exc).__name__}:{exc}")
                self._cb.record_failure(f"{type(exc).__name__}:{exc}")
                return _make_degraded(
                    DocumentAIStatus.AI_UNAVAILABLE,
                    f"调用异常（{type(exc).__name__}）：{exc}",
                    elapsed_ms=elapsed_ms,
                    remote_invoked=remote_invoked,
                    remote_state="failed_known",
                )

            t_proc_start = self._clock()
            server_telemetry = extract_server_telemetry_if_present(raw_response)

            try:
                pages, is_partial, partial_reason = normalize_paddle_response(
                    raw_response,
                    profile=request.profile,
                    base_page_no=request.page_no,
                    expected_pages=request.expected_pages,
                )
            except (SchemaValidationError, ValueError, TypeError) as exc:
                # DEF-01, DEF-02, DEF-10: Controlled degradation with accurate remote_invoked=True telemetry
                elapsed_ms = (self._clock() - t0) * 1000.0
                _finish_sf(False, err=str(exc))
                self._cb.record_failure(f"schema:{exc}")
                return _make_degraded(
                    DocumentAIStatus.AI_UNAVAILABLE,
                    str(exc),
                    elapsed_ms=elapsed_ms,
                    remote_invoked=True,
                    remote_state="completed",
                    extra_metadata={"errorPhase": "response_schema_validation"},
                )

            stage_timings["responseProcessMs"] = round(max(0.0, (self._clock() - t_proc_start) * 1000.0), 2)
            elapsed_ms = (self._clock() - t0) * 1000.0

            if is_partial:
                # NEVER cache partial/truncated outputs!
                _finish_sf(False, err=partial_reason)
                self._cb.record_failure(f"partial:{partial_reason}")
                return _make_degraded(
                    DocumentAIStatus.AI_PARTIAL,
                    partial_reason,
                    elapsed_ms=elapsed_ms,
                    pages=pages,
                    remote_invoked=True,
                    remote_state="completed",
                )

            empty_parse = is_page_evidence_empty(pages)
            self._cb.record_success()
            self._telemetry.record_remote_latency(
                profile=request.profile.value,
                is_full_page=(request.coverage_scope == "full_page"),
                elapsed_ms=stage_timings["networkApiMs"] or elapsed_ms,
            )
            # DEF-01 & DEF-10: Never persist empty parse evidence into long-term L1/L2 cache
            if self._config.cache_enabled and content_sha and not empty_parse:
                self._cache.put(
                    cache_key,
                    pages=pages,
                    observed_elapsed_ms=stage_timings["networkApiMs"] or elapsed_ms,
                    is_complete_and_valid=True,
                )
            # Wake any waiting single-flight tasks AFTER L2 cache is durably populated!
            _finish_sf(True)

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
                cache_tier="none",
                coalesced=False,
                degraded=False,
                contract_verified=contract_ok,
                stage_timings_ms=stage_timings,
                server_telemetry=server_telemetry,
                metadata={
                    "contractReason": contract_reason,
                    "cacheKeyDigest": cache_key.digest[:16],
                    "coverageScope": request.coverage_scope,
                    "remoteInvoked": True,
                    "remoteExecutionState": "completed",
                    "emptyParseResult": empty_parse,
                    "cacheSkippedReason": "empty_parse_evidence_not_cached" if empty_parse else "",
                },
            )
            self._record_metrics(res, task_id=request.task_id)
            return res
        finally:
            if not leader_finished:
                _finish_sf(False, remote_uncertain=False, err="aborted_unexpectedly")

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
                "singleFlight": self._single_flight.snapshot(),
                "telemetry": self._telemetry.snapshot(),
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
            "singleFlight": self._single_flight.snapshot(),
            "apiCapabilities": get_capability_matrix_snapshot(self._config.verified_optional_params),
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

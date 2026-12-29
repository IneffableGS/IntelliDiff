#!/usr/bin/env python3
"""Zero-dependency Intranet Acceptance, Real Performance Attribution & Resource Profiler CLI
for IntelliDiff × PaddleOCR-VL-1.8 / PP-OCRv5.

Key Reliability & Governance Guarantees:
1. Unified Verdict Aggregation (`evaluate_acceptance_verdict`):
   - Every enabled check (health, primary runs, ROI, DPI, dual-side, cache lifecycle,
     synthetic resilience, soak runs, optional parameter probes) is aggregated into the
     final PASS/FAIL verdict and process exit code. Partial failures or Fail-Closed aborts
     NEVER report overall PASS or emit contract bindings.
2. Unified Cross-Process Concurrency & Fail-Closed Governance:
   - ALL real model calls go through `DocumentAIService` backed by `CrossProcessStateStore`
     (concurrency=1 lock, circuit breaker, `remoteBusyUncertain` Fail-Closed guard).
   - If ANY request times out, encounters `server_busy`/`remoteBusyUncertain`, or leaves
     remote execution state uncertain, ALL subsequent model calls halt IMMEDIATELY.
3. Staged Execution, Planned Call Preview & Long-VL Guardrail:
   - Supports independent stages (`health`, `ocr-smoke`, `vl-single`, `roi-compare`,
     `cache-lifecycle`, `resilience-sim`, `soak`, and backward-compatible `custom`),
     `--dry-run` call-count preview, and a guard blocking >2 VL calls unless explicitly
     confirmed with `--confirm-long-vl-batch`.
4. Strict Evidence Provenance Taxonomy:
   - Explicitly separates `REAL_INTRANET_MODEL`, `LOCAL_LOOPBACK_TEST`,
     `SIMULATED_FAULT_INJECTION`, and `NEW_SERVICE_INSTANCE_RELOAD` (fresh Python service
     instance reading L2 SQLite — NOT a real OS process restart, NOT real MySQL concurrency,
     and NOT a substitute for `IV-V2-01`..`IV-V2-05` human-GT end-to-end acceptance).
5. Statistical Honesty:
   - Never fabricates P50/P95 when sample count < 5.
   - Never converts pixel reduction ratio directly into predicted latency reduction.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BACKEND_DIR = _REPO_ROOT / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.services.document_ai import (  # noqa: E402
    DocumentAIConfig,
    DocumentAIMode,
    DocumentAIProfile,
    DocumentAIRequest,
    DocumentAIService,
    DocumentAIStatus,
    PaddleDocumentAIProvider,
    compute_contract_fingerprint,
)
from app.services.document_ai.budget_telemetry import extract_server_telemetry_if_present  # noqa: E402
from app.services.document_ai.roi_renderer import (  # noqa: E402
    map_region_evidence_to_pdf_coords,
    render_pdf_region_png,
)
from app.services.document_ai.state_store import CrossProcessStateStore  # noqa: E402

STAGE_CHOICES = (
    "custom",
    "health",
    "ocr-smoke",
    "vl-single",
    "roi-compare",
    "cache-lifecycle",
    "resilience-sim",
    "soak",
)

HALT_STATUSES = frozenset(
    {
        DocumentAIStatus.AI_TIMEOUT.value,
        DocumentAIStatus.SERVER_BUSY.value,
        DocumentAIStatus.STATE_STORE_ERROR.value,
        DocumentAIStatus.CIRCUIT_OPEN.value,
        DocumentAIStatus.PROFILE_MISMATCH.value,
    }
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _read_text_safe(path: str) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return None


def collect_host_resource_snapshot() -> dict[str, Any]:
    """Collect cross-platform process + Linux `/proc` & cgroup v1/v2 resource metrics (zero extra deps)."""
    snap: dict[str, Any] = {
        "capturedAt": _utc_now_iso(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "logicalCpus": os.cpu_count(),
        "pid": os.getpid(),
        "pythonThreads": threading.active_count(),
        "processCpuTimeMs": round(time.process_time() * 1000.0, 2),
        "cpuAffinity": None,
        "processMemory": {},
        "hostMeminfoKiB": {},
        "cgroup": {},
        "note": "客户端本机资源快照（若模型服务部署于远端 10.154.0.54，模型机资源请配合 profile_paddle_cpu_bottleneck.sh 采集）",
    }

    if hasattr(os, "sched_getaffinity"):
        try:
            snap["cpuAffinity"] = sorted(os.sched_getaffinity(0))
        except OSError:
            pass

    if os.name == "posix":
        status_txt = _read_text_safe("/proc/self/status") or ""
        for line in status_txt.splitlines():
            for key in ("VmRSS:", "VmHWM:", "VmSwap:", "Threads:"):
                if line.startswith(key):
                    snap["processMemory"][key.rstrip(":")] = line.split(":", 1)[1].strip()

        meminfo = _read_text_safe("/proc/meminfo") or ""
        for line in meminfo.splitlines():
            for key in ("MemTotal:", "MemAvailable:", "SwapTotal:", "SwapFree:"):
                if line.startswith(key):
                    parts = line.split(":", 1)[1].strip().split()
                    if parts and parts[0].isdigit():
                        snap["hostMeminfoKiB"][key.rstrip(":")] = int(parts[0])

        cg_paths = {
            "v1_memory_limit_bytes": "/sys/fs/cgroup/memory/memory.limit_in_bytes",
            "v1_memory_usage_bytes": "/sys/fs/cgroup/memory/memory.usage_in_bytes",
            "v1_memory_max_usage_bytes": "/sys/fs/cgroup/memory/memory.max_usage_in_bytes",
            "v1_memory_failcnt": "/sys/fs/cgroup/memory/memory.failcnt",
            "v1_cpu_cfs_quota_us": "/sys/fs/cgroup/cpu/cpu.cfs_quota_us",
            "v1_cpu_cfs_period_us": "/sys/fs/cgroup/cpu/cpu.cfs_period_us",
            "v1_cpu_stat": "/sys/fs/cgroup/cpu/cpu.stat",
            "v2_memory_max": "/sys/fs/cgroup/memory.max",
            "v2_memory_current": "/sys/fs/cgroup/memory.current",
            "v2_memory_peak": "/sys/fs/cgroup/memory.peak",
            "v2_cpu_max": "/sys/fs/cgroup/cpu.max",
        }
        for label, p in cg_paths.items():
            val = _read_text_safe(p)
            if val is not None:
                snap["cgroup"][label] = val
    else:
        snap["cgroup"]["note"] = "linux_cgroup_unavailable_on_non_posix_host"

    return snap


def summarize_latencies_honest(values_ms: list[float]) -> dict[str, Any]:
    clean = sorted(float(v) for v in values_ms if float(v) >= 0.0)
    n = len(clean)
    if n == 0:
        return {
            "sampleCount": 0,
            "minMs": None,
            "maxMs": None,
            "avgMs": None,
            "p50Ms": None,
            "p95Ms": None,
            "uncertaintyNote": "无有效样本",
        }
    if n < 5:
        return {
            "sampleCount": n,
            "minMs": round(clean[0], 2),
            "maxMs": round(clean[-1], 2),
            "avgMs": round(sum(clean) / n, 2),
            "p50Ms": None,
            "p95Ms": None,
            "uncertaintyNote": f"样本量不足 (n={n} < 5)，禁止虚构 P50/P95；仅汇报原始观测值与最小/最大/均值",
        }
    return {
        "sampleCount": n,
        "minMs": round(clean[0], 2),
        "maxMs": round(clean[-1], 2),
        "avgMs": round(sum(clean) / n, 2),
        "p50Ms": round(clean[n // 2], 2),
        "p95Ms": round(clean[min(n - 1, int(n * 0.95))], 2),
        "uncertaintyNote": f"基于 {n} 次实测观测统计",
    }


def _parse_bbox_arg(raw: str) -> tuple[float, float, float, float]:
    parts = [float(x.strip()) for x in raw.split(",") if x.strip()]
    if len(parts) != 4:
        raise ValueError(f"ROI bbox 必须为 4 个逗号分隔数字 x0,y0,x1,y1，收到：{raw}")
    return (parts[0], parts[1], parts[2], parts[3])


def _parse_dpi_sweep(raw: str) -> list[int]:
    if not raw or not raw.strip():
        return []
    out: list[int] = []
    for tok in raw.split(","):
        s = tok.strip()
        if not s:
            continue
        if not s.isdigit() or int(s) < 72 or int(s) > 600:
            raise ValueError(f"非法 DPI 值：{s}（允许范围 72..600）")
        out.append(int(s))
    return out


def resolve_stage_plan(args: argparse.Namespace) -> dict[str, Any]:
    """Validate stage options and compute exact planned remote call counts & Fail-Closed stop conditions."""
    stage = str(getattr(args, "stage", "custom") or "custom").strip().lower()
    prof = str(getattr(args, "profile", "lightweight") or "lightweight").strip().lower()
    has_sample = bool(getattr(args, "image", "") or getattr(args, "pdf", ""))
    has_pdf = bool(getattr(args, "pdf", ""))
    has_dual = bool(getattr(args, "dual_pdf", ""))
    roi_list = list(getattr(args, "roi_bbox", []) or [])
    dpi_vals = _parse_dpi_sweep(str(getattr(args, "dpi_sweep", "") or ""))
    repeat = max(1, int(getattr(args, "repeat", 1) or 1))
    soak_runs = max(0, int(getattr(args, "soak_runs", 0) or 0))
    verify_cache = bool(getattr(args, "verify_cache_lifecycle", False))
    verify_resilience = bool(getattr(args, "verify_resilience", False))
    probe_opt = bool(getattr(args, "probe_optional_params", False))
    skip_full = bool(getattr(args, "skip_full_page_baseline", False))

    run_health = True
    primary_calls = 0
    roi_calls = 0
    dpi_calls = 0
    dual_calls = 0
    cache_cold_calls = 0
    cache_local_hits = 0
    synthetic_resilience_probes = 0
    planned_soak_calls = 0
    optional_probe_calls = 0

    if stage == "health":
        pass
    elif stage == "ocr-smoke":
        if prof != "lightweight":
            raise ValueError("--stage ocr-smoke 仅适用于 --profile lightweight（禁止误触 VL 档位）")
        if not has_sample:
            raise ValueError("--stage ocr-smoke 需要提供 --image 或 --pdf")
        primary_calls = repeat
    elif stage == "vl-single":
        if prof != "vl":
            raise ValueError("--stage vl-single 仅适用于 --profile vl")
        if not has_sample:
            raise ValueError("--stage vl-single 需要提供 --image 或 --pdf")
        if repeat != 1 or roi_list or dpi_vals or has_dual or soak_runs > 0 or verify_cache:
            raise ValueError(
                "--stage vl-single 严格限定为单次 VL 推理（禁止同时附加 --repeat>1 / --roi-bbox / --dpi-sweep / --dual-pdf / --soak-runs / --verify-cache-lifecycle）"
            )
        primary_calls = 1
    elif stage == "roi-compare":
        if not has_pdf:
            raise ValueError("--stage roi-compare 需要提供 --pdf")
        if not roi_list:
            raise ValueError("--stage roi-compare 至少需要提供一个 --roi-bbox x0,y0,x1,y1")
        primary_calls = 0 if skip_full else 1
        roi_calls = len(roi_list)
        dpi_calls = len(dpi_vals)
        dual_calls = 1 if has_dual else 0
        if probe_opt and prof == "vl":
            optional_probe_calls = 1
    elif stage == "cache-lifecycle":
        if not has_sample:
            raise ValueError("--stage cache-lifecycle 需要提供 --image 或 --pdf")
        verify_cache = True
        cache_cold_calls = 1
        cache_local_hits = 2
    elif stage == "resilience-sim":
        if not has_sample:
            raise ValueError("--stage resilience-sim 需要提供 --image 或 --pdf（仅本地构造输入字节，0 次真实远端推理）")
        verify_resilience = True
        synthetic_resilience_probes = 1
        run_health = not bool(getattr(args, "skip_health", False))
    elif stage == "soak":
        if not has_sample:
            raise ValueError("--stage soak 需要提供 --image 或 --pdf")
        if soak_runs < 1:
            raise ValueError("--stage soak 需要指定 --soak-runs >= 1")
        planned_soak_calls = soak_runs
    else:
        # custom (backward-compatible multi-flag mode)
        if has_sample:
            primary_calls = 0 if skip_full else repeat
            if has_pdf and roi_list:
                roi_calls = len(roi_list)
            if has_pdf and dpi_vals:
                dpi_calls = len(dpi_vals)
            if has_pdf and has_dual:
                dual_calls = 1
            if verify_cache:
                cache_cold_calls = 1
                cache_local_hits = 2
            if verify_resilience:
                synthetic_resilience_probes = 1
            if soak_runs > 0:
                planned_soak_calls = soak_runs
            if probe_opt and prof == "vl":
                optional_probe_calls = 1

    total_remote = (
        primary_calls
        + roi_calls
        + dpi_calls
        + dual_calls
        + cache_cold_calls
        + planned_soak_calls
        + optional_probe_calls
    )
    stop_conditions = [
        "1. GET /health 不可达、HTTP 非 200 或远端档位不健康 -> 立即终止（0 次推理）",
        "2. 执行前若共享 CrossProcessStateStore 已处于 remoteBusyUncertain=true 或 stateIntegrityError -> Fail-Closed 立即拒绝",
        "3. 任意单次推理返回 ai_timeout / server_busy / state_store_error / circuit_open / profile_mismatch 或 remoteExecutionState=uncertain -> 立即停止全部后续 ROI/DPI/缓存/长稳/参数探测请求",
        "4. profile=vl 且计划远端推理调用总数 > 2 时，未显式传入 --confirm-long-vl-batch -> 启动前拦截，避免单条命令触发多小时长耗时队列",
    ]
    return {
        "stage": stage,
        "profile": prof,
        "plannedHealthProbes": 1 if run_health else 0,
        "plannedRemoteModelCalls": total_remote,
        "plannedRemoteBreakdown": {
            "primaryRuns": primary_calls,
            "roiComparisons": roi_calls,
            "dpiSweep": dpi_calls,
            "dualSide": dual_calls,
            "cacheLifecycleColdCall": cache_cold_calls,
            "soakRuns": planned_soak_calls,
            "optionalParamProbes": optional_probe_calls,
        },
        "plannedLocalCacheLookups": cache_local_hits,
        "plannedSyntheticFaultProbes": synthetic_resilience_probes,
        "enabledFlags": {
            "health": run_health,
            "primaryRuns": primary_calls > 0,
            "roiComparisons": roi_calls > 0,
            "dpiSweep": dpi_calls > 0,
            "dualSide": dual_calls > 0,
            "cacheLifecycle": cache_cold_calls > 0,
            "resilienceSim": synthetic_resilience_probes > 0,
            "soakRuns": planned_soak_calls > 0,
            "optionalParamProbes": bool(probe_opt and (stage in {"custom", "roi-compare"})),
        },
        "stopConditions": stop_conditions,
    }


def _check_fail_closed_halt(rec: dict[str, Any], state_store: CrossProcessStateStore) -> tuple[bool, str]:
    """Return (should_halt, reason) whenever remote execution state is uncertain or busy/timed out."""
    snap = state_store.read_snapshot()
    if snap.get("stateIntegrityError"):
        return True, f"state_store_integrity_error: {snap.get('stateIntegrityError')}"
    if snap.get("remoteBusyUncertain"):
        return True, f"remoteBusyUncertain=true ({snap.get('remoteBusyReason') or '前次请求超时或远端状态未确认'})"
    st = str(rec.get("status") or "").strip().lower()
    if st in HALT_STATUSES:
        return True, f"status={st} ({rec.get('error') or '治理门禁触发中止'})"
    if str(rec.get("remoteExecutionState") or "").strip().lower() == "uncertain":
        return True, f"remoteExecutionState=uncertain ({rec.get('error') or '远端执行状态未知'})"
    return False, ""


def _run_governed_call(
    *,
    service: DocumentAIService,
    prof: DocumentAIProfile,
    img_bytes: bytes,
    filename: str,
    page_no: int,
    expected_pages: int,
    request_id: str,
    coverage_scope: str = "full_page",
    rendered_region: Any = None,
    optional_param_overrides: dict[str, Any] | None = None,
    diagnostic_long_run: bool = False,
) -> dict[str, Any]:
    """Execute one model call through `DocumentAIService` (enforcing concurrency=1, CB & Fail-Closed)."""
    t0 = time.monotonic()
    res = service.parse_page(
        DocumentAIRequest(
            request_id=request_id,
            image_bytes=img_bytes,
            filename=filename,
            page_no=page_no,
            expected_pages=expected_pages,
            profile=prof,
            coverage_scope=coverage_scope,
            optional_param_overrides=dict(optional_param_overrides or {}),
            diagnostic_long_run=diagnostic_long_run,
        ),
        is_sync_interactive=False,
    )
    pages = list(res.pages or [])
    t_map0 = time.monotonic()
    if rendered_region is not None and pages and res.ok:
        pages = map_region_evidence_to_pdf_coords(pages, region=rendered_region, target_page_no=page_no)
    coord_map_ms = (time.monotonic() - t_map0) * 1000.0
    total_ms = (time.monotonic() - t0) * 1000.0
    st_ms = dict(res.stage_timings_ms or {})
    meta = dict(res.metadata or {})
    return {
        "requestId": request_id,
        "status": res.status.value,
        "ok": bool(res.ok),
        "degraded": bool(res.degraded),
        "degradeReason": res.degrade_reason,
        "remoteInvoked": bool(meta.get("remoteInvoked", False)),
        "remoteExecutionState": str(meta.get("remoteExecutionState") or "unknown"),
        "cacheHit": bool(res.cache_hit),
        "cacheTier": res.cache_tier,
        "coverageScope": coverage_scope,
        "payloadBytes": len(img_bytes),
        "renderMs": round(rendered_region.render_ms, 2) if rendered_region is not None else 0.0,
        "queueWaitMs": round(float(st_ms.get("queueWaitMs", 0.0) or 0.0), 2),
        "requestBuildMs": round(float(st_ms.get("requestBuildMs", 0.0) or 0.0), 2),
        "networkAndServerMs": round(float(st_ms.get("networkApiMs", 0.0) or 0.0), 2),
        "normalizeAndMapMs": round(float(st_ms.get("responseProcessMs", 0.0) or 0.0) + coord_map_ms, 2),
        "elapsedMs": round(total_ms, 2),
        "receivedPages": len(pages),
        "textBlocks": sum(len(p.text_blocks) for p in pages),
        "tables": sum(len(p.tables) for p in pages),
        "rawTextCharCount": sum(len(p.raw_text or "") for p in pages),
        "partialReason": str(meta.get("partialReason") or "") if res.status == DocumentAIStatus.AI_PARTIAL else "",
        "error": res.error_message or "",
        "serverTelemetry": meta.get("serverTelemetry") if isinstance(meta.get("serverTelemetry"), dict) else None,
    }


def evaluate_acceptance_verdict(report: dict[str, Any]) -> dict[str, Any]:
    """Aggregate EVERY enabled check into one honest PASS/FAIL verdict. Never masks partial failures."""
    plan = report.get("executionPlan") or {}
    enabled = plan.get("enabledFlags") or {}
    planned_bd = plan.get("plannedRemoteBreakdown") or {}
    exec_mode = str(report.get("executionMode") or "LOCAL_LOOPBACK_TEST")
    model_ev_class = "REAL_INTRANET_MODEL_RESPONSE" if exec_mode == "REAL_INTRANET_MODEL" else "LOCAL_LOOPBACK_RESPONSE"

    checks: dict[str, dict[str, Any]] = {}
    failed_checks: list[str] = []

    def _add(name: str, *, is_enabled: bool, status: str, total: int, failed: int, ev_class: str, detail: str = "") -> None:
        checks[name] = {
            "enabled": is_enabled,
            "status": status,
            "totalCount": total,
            "failedCount": failed,
            "evidenceClass": ev_class,
            "detail": detail,
        }
        if is_enabled and status in {"FAIL", "ABORTED"}:
            failed_checks.append(name)

    # 1. Health
    if enabled.get("health"):
        h = report.get("health")
        h_ok = bool(isinstance(h, dict) and h.get("healthy"))
        _add(
            "health",
            is_enabled=True,
            status="PASS" if h_ok else "FAIL",
            total=1,
            failed=0 if h_ok else 1,
            ev_class=model_ev_class,
            detail="" if h_ok else str((h or {}).get("error") or "health check failed"),
        )

    # 2. Primary full-page / image runs
    exp_primary = int(planned_bd.get("primaryRuns", 0) or 0)
    if enabled.get("primaryRuns") or exp_primary > 0:
        runs = list(report.get("runs") or [])
        ok_cnt = sum(1 for r in runs if r.get("ok"))
        fail_cnt = max(0, max(exp_primary, len(runs)) - ok_cnt)
        st = "PASS" if (len(runs) == exp_primary and fail_cnt == 0) else ("ABORTED" if report.get("aborted") and len(runs) < exp_primary else "FAIL")
        _add(
            "primaryRuns",
            is_enabled=True,
            status=st,
            total=max(exp_primary, len(runs)),
            failed=fail_cnt,
            ev_class=model_ev_class,
            detail=f"ok={ok_cnt}/{max(exp_primary, len(runs))}",
        )

    # 3. ROI area comparisons
    exp_roi = int(planned_bd.get("roiComparisons", 0) or 0)
    if enabled.get("roiComparisons") or exp_roi > 0:
        rois = list(report.get("roiAreaComparisons") or [])
        ok_cnt = sum(1 for e in rois if (e.get("run") or {}).get("ok"))
        fail_cnt = max(0, max(exp_roi, len(rois)) - ok_cnt)
        st = "PASS" if (len(rois) == exp_roi and fail_cnt == 0) else ("ABORTED" if report.get("aborted") and len(rois) < exp_roi else "FAIL")
        _add(
            "roiAreaComparisons",
            is_enabled=True,
            status=st,
            total=max(exp_roi, len(rois)),
            failed=fail_cnt,
            ev_class=model_ev_class,
            detail=f"ok={ok_cnt}/{max(exp_roi, len(rois))}",
        )

    # 4. DPI sweep
    exp_dpi = int(planned_bd.get("dpiSweep", 0) or 0)
    if enabled.get("dpiSweep") or exp_dpi > 0:
        dpis = list(report.get("dpiSweep") or [])
        ok_cnt = sum(1 for e in dpis if (e.get("run") or {}).get("ok"))
        fail_cnt = max(0, max(exp_dpi, len(dpis)) - ok_cnt)
        st = "PASS" if (len(dpis) == exp_dpi and fail_cnt == 0) else ("ABORTED" if report.get("aborted") and len(dpis) < exp_dpi else "FAIL")
        _add(
            "dpiSweep",
            is_enabled=True,
            status=st,
            total=max(exp_dpi, len(dpis)),
            failed=fail_cnt,
            ev_class=model_ev_class,
            detail=f"ok={ok_cnt}/{max(exp_dpi, len(dpis))}",
        )

    # 5. Dual-side vs single-side
    if enabled.get("dualSide"):
        dual = report.get("dualVsSingleComparison")
        dual_ok = bool(isinstance(dual, dict) and (dual.get("secondSideRun") or {}).get("ok"))
        st = "PASS" if dual_ok else ("ABORTED" if report.get("aborted") and dual is None else "FAIL")
        _add(
            "dualVsSingleComparison",
            is_enabled=True,
            status=st,
            total=1,
            failed=0 if dual_ok else 1,
            ev_class=model_ev_class,
            detail="" if dual_ok else str((dual or {}).get("error") or ((dual or {}).get("secondSideRun") or {}).get("error") or "dual-side check failed or skipped"),
        )

    # 6. Cache lifecycle (Cold -> Warm L1 -> New Service Instance L2 reload)
    if enabled.get("cacheLifecycle"):
        cl = report.get("cacheLifecycleCheck")
        cl_ok = False
        cl_detail = ""
        if isinstance(cl, dict):
            cold = cl.get("cold") or {}
            l1 = cl.get("warmL1") or {}
            l2 = cl.get("restartL2") or {}
            cl_ok = bool(
                cold.get("ok")
                and not cold.get("cacheHit")
                and l1.get("ok")
                and l1.get("cacheHit")
                and str(l1.get("cacheTier") or "").lower() == "l1"
                and l1.get("reboundPageNo") == 2
                and l2.get("ok")
                and l2.get("cacheHit")
                and str(l2.get("cacheTier") or "").lower() == "l2"
                and l2.get("reboundPageNo") == 5
            )
            if not cl_ok:
                cl_detail = f"cold.ok={cold.get('ok')}, l1={l1.get('cacheTier')}/{l1.get('cacheHit')}/p{l1.get('reboundPageNo')}, l2={l2.get('cacheTier')}/{l2.get('cacheHit')}/p{l2.get('reboundPageNo')}"
        else:
            cl_detail = "未执行（可能因前置 Fail-Closed 中止）"
        st = "PASS" if cl_ok else ("ABORTED" if report.get("aborted") and cl is None else "FAIL")
        _add(
            "cacheLifecycleCheck",
            is_enabled=True,
            status=st,
            total=3,
            failed=0 if cl_ok else 1,
            ev_class="NEW_SERVICE_INSTANCE_RELOAD",
            detail=cl_detail or "cold->L1->new_service_instance_L2 全部命中且页码重绑定正确（不等同于真实 OS 进程重启）",
        )

    # 7. Isolated synthetic resilience check
    if enabled.get("resilienceSim"):
        rc = report.get("resilienceCheck")
        rc_ok = bool(isinstance(rc, dict) and rc.get("passed"))
        _add(
            "resilienceCheck",
            is_enabled=True,
            status="PASS" if rc_ok else "FAIL",
            total=1,
            failed=0 if rc_ok else 1,
            ev_class="SIMULATED_FAULT_INJECTION",
            detail="隔离模拟超时->remoteBusyUncertain->ack-idle（不等同于真实远端超时或真实进程崩溃重启）" if rc_ok else "isolated resilience check failed",
        )

    # 8. Sustained soak runs
    exp_soak = int(planned_bd.get("soakRuns", 0) or 0)
    if enabled.get("soakRuns") or exp_soak > 0:
        soaks = list(report.get("soakRuns") or [])
        ok_cnt = sum(1 for e in soaks if (e.get("run") or {}).get("ok"))
        fail_cnt = max(0, max(exp_soak, len(soaks)) - ok_cnt)
        st = "PASS" if (len(soaks) == exp_soak and fail_cnt == 0) else ("ABORTED" if report.get("aborted") and len(soaks) < exp_soak else "FAIL")
        _add(
            "soakRuns",
            is_enabled=True,
            status=st,
            total=max(exp_soak, len(soaks)),
            failed=fail_cnt,
            ev_class=model_ev_class,
            detail=f"ok={ok_cnt}/{max(exp_soak, len(soaks))}",
        )

    # 9. Optional parameter probes
    if enabled.get("optionalParamProbes"):
        probes = list(report.get("optionalParamProbes") or [])
        if str(report.get("profile") or "") != "vl":
            _add(
                "optionalParamProbes",
                is_enabled=True,
                status="SKIPPED",
                total=0,
                failed=0,
                ev_class="NOT_APPLICABLE",
                detail="--probe-optional-params 仅适用于 VL 档位，当前 lightweight 跳过",
            )
        else:
            ok_cnt = sum(1 for p in probes if (p.get("result") or {}).get("ok"))
            exp_p = max(1, len(probes))
            fail_cnt = max(0, exp_p - ok_cnt)
            st = "PASS" if (len(probes) >= 1 and fail_cnt == 0) else ("ABORTED" if report.get("aborted") and not probes else "FAIL")
            _add(
                "optionalParamProbes",
                is_enabled=True,
                status=st,
                total=exp_p,
                failed=fail_cnt,
                ev_class=model_ev_class,
                detail=f"ok={ok_cnt}/{exp_p}",
            )

    overall_pass = (not bool(report.get("aborted"))) and (len(failed_checks) == 0) and (len(checks) > 0)
    return {
        "overallStatus": "PASS" if overall_pass else "FAIL",
        "aborted": bool(report.get("aborted")),
        "abortedStage": report.get("abortedStage") or "",
        "abortedReason": report.get("abortedReason") or "",
        "failedChecks": failed_checks,
        "checkResults": checks,
        "evidenceScopeNotice": {
            "thisRunCovers": sorted({c["evidenceClass"] for c in checks.values() if c["enabled"]}),
            "cannotSubstituteFor": [
                "IV-V2-01..IV-V2-05 完整内网实机验收与业务签字",
                "真实操作系统进程重启（systemctl restart idiff.service）与持久化状态恢复",
                "真实 MySQL 8.0 并发事务（FOR UPDATE）与断电续跑验收",
                "18 场景真实脱敏保单人工双盲 Ground Truth 准确性验收",
            ],
        },
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="IntelliDiff Document AI Intranet Acceptance, Staged Verification & Governance CLI"
    )
    parser.add_argument("--base-url", required=True, help="Remote Paddle base URL (e.g. http://10.154.0.54:8080)")
    parser.add_argument(
        "--stage",
        choices=STAGE_CHOICES,
        default="custom",
        help="Independent executable stage to avoid accidental long multi-call runs (default: custom)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print planned call count & stop conditions with 0 network calls")
    parser.add_argument(
        "--confirm-long-vl-batch",
        action="store_true",
        help="Explicitly confirm when profile=vl and planned remote calls > 2",
    )
    parser.add_argument(
        "--state-file",
        default="",
        help="Path to shared CrossProcessStateStore JSON (defaults to DOCUMENT_AI_STATE_FILE or isolated temp state file)",
    )
    parser.add_argument("--allowed-hosts", default="", help="Comma-separated allowed hosts (optional)")
    parser.add_argument("--profile", choices=("lightweight", "vl"), default="lightweight")
    parser.add_argument("--model-version", default="paddleocr-vl-1.8-offline")
    parser.add_argument("--auth-token", default="", help="Bearer/gateway auth token (optional)")
    parser.add_argument("--auth-header", default="Authorization")
    parser.add_argument("--ca-bundle", default="")
    parser.add_argument("--insecure", action="store_true", help="Disable TLS cert verification (intranet test only)")
    parser.add_argument(
        "--allow-loopback-real",
        action="store_true",
        help="Set ONLY when executing directly on 10.154.0.54 against 127.0.0.1:8080",
    )
    parser.add_argument("--image", default="", help="Path to authorized test image PNG/JPG")
    parser.add_argument("--pdf", default="", help="Path to authorized baseline PDF for full-page vs ROI/DPI benchmark")
    parser.add_argument("--dual-pdf", default="", help="Optional second (target) PDF path for single-side vs dual-side comparison")
    parser.add_argument("--page", type=int, default=1, help="1-indexed PDF page number when --pdf is set")
    parser.add_argument("--roi-bbox", action="append", default=[], help="PDF ROI bbox x0,y0,x1,y1 (repeatable for area sweep)")
    parser.add_argument("--skip-full-page-baseline", action="store_true", help="In roi-compare/custom, skip full-page baseline call")
    parser.add_argument("--dpi-sweep", default="", help="Comma-separated DPI values to sweep on --pdf (e.g. 150,180,200)")
    parser.add_argument(
        "--verify-cache-lifecycle",
        action="store_true",
        help="Verify cold -> L1 warm -> NEW_SERVICE_INSTANCE_RELOAD L2 SQLite hit (NOT real OS restart)",
    )
    parser.add_argument(
        "--verify-resilience",
        action="store_true",
        help="Verify isolated SIMULATED_FAULT_INJECTION timeout->remoteBusyUncertain->ack-idle (0 real remote calls)",
    )
    parser.add_argument("--skip-health", action="store_true", help="Allowed only with --stage resilience-sim")
    parser.add_argument("--soak-runs", type=int, default=0, help="Sustained sequential run count with per-run resource sampling")
    parser.add_argument(
        "--probe-optional-params",
        action="store_true",
        help="Opt-in safe probe of PaddleX 3.8 optional params (VL only, e.g. useLayoutDetection=false)",
    )
    parser.add_argument("--expected-pages", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=30.0, help="Inference timeout in seconds (e.g. 1800 for VL complex pages)")
    parser.add_argument("--repeat", type=int, default=1, help="Number of sequential primary runs")
    parser.add_argument("--record-id", default="", help="Acceptance record ID (e.g. INTRANET-V2-20261226-01)")
    parser.add_argument("--out", default="", help="Optional JSON report output path")
    return parser


def run_cli(
    argv: list[str] | None = None,
    *,
    transport_factory: Callable[[DocumentAIConfig], Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        plan = resolve_stage_plan(args)
    except ValueError as exc:
        print(f"[FAIL] 参数或阶段校验失败：{exc}", file=sys.stderr)
        return 2, {"error": str(exc), "overallStatus": "FAIL"}

    prof = DocumentAIProfile.VL if args.profile == "vl" else DocumentAIProfile.LIGHTWEIGHT
    allowed = tuple(h.strip().lower() for h in args.allowed_hosts.split(",") if h.strip())
    parsed_host = (urlparse(args.base_url).hostname or "").strip().lower()
    is_loopback = parsed_host in {"127.0.0.1", "localhost", "::1"}
    exec_mode = "REAL_INTRANET_MODEL" if (not is_loopback or args.allow_loopback_real) else "LOCAL_LOOPBACK_TEST"

    explicit_state_file = (args.state_file or os.environ.get("DOCUMENT_AI_STATE_FILE", "")).strip()
    temp_state_dir: tempfile.TemporaryDirectory[str] | None = None
    if explicit_state_file:
        state_file_path = explicit_state_file
        shared_state = True
    else:
        temp_state_dir = tempfile.TemporaryDirectory(prefix="docai_intranet_cli_state_")
        state_file_path = str(Path(temp_state_dir.name) / "cli_runtime_state.json")
        shared_state = False

    print("==================== Planned Execution Preview ====================")
    print(json.dumps(plan, ensure_ascii=False, indent=2))
    print(f"State Store: {state_file_path} (shared={shared_state})")
    print("===================================================================")

    report: dict[str, Any] = {
        "executionMode": exec_mode,
        "provenanceNote": (
            "直连非回环内网地址或已声明本机实机运行（--allow-loopback-real）"
            if exec_mode == "REAL_INTRANET_MODEL"
            else "目标为本地回环地址且未传 --allow-loopback-real，按 LOCAL_LOOPBACK_TEST 标注，不可作为真实内网验收结论"
        ),
        "honestyGuardrails": {
            "neverConvertPixelReductionDirectlyToLatency": True,
            "minSamplesForPercentiles": 5,
            "unifiedGovernanceEnforced": True,
            "failClosedHaltOnTimeoutOrUncertain": True,
        },
        "governance": {
            "stateFilePath": state_file_path,
            "sharedStateStore": shared_state,
            "maxConcurrency": 1,
        },
        "executionPlan": plan,
        "checkedAt": _utc_now_iso(),
        "baseUrl": args.base_url.rstrip("/"),
        "profile": prof.value,
        "modelVersion": args.model_version,
        "aborted": False,
        "abortedStage": "",
        "abortedReason": "",
        "remoteBusyUncertain": False,
        "resourceBefore": collect_host_resource_snapshot(),
        "resourceAfter": None,
        "health": None,
        "runs": [],
        "latencySummary": None,
        "roiAreaComparisons": [],
        "dpiSweep": [],
        "dualVsSingleComparison": None,
        "cacheLifecycleCheck": None,
        "resilienceCheck": None,
        "soakRuns": [],
        "optionalParamProbes": [],
        "verdict": None,
        "contractBinding": None,
    }

    def _finalize(code: int) -> tuple[int, dict[str, Any]]:
        report["resourceAfter"] = collect_host_resource_snapshot()
        if report["verdict"] is None:
            report["verdict"] = evaluate_acceptance_verdict(report)
        if args.out:
            out_p = Path(args.out)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"Report saved to {out_p}")
        if temp_state_dir is not None:
            temp_state_dir.cleanup()
        return code, report

    if args.dry_run:
        report["dryRun"] = True
        print("[DRY-RUN] 0 network calls executed.")
        return _finalize(0)

    if prof == DocumentAIProfile.VL and plan["plannedRemoteModelCalls"] > 2 and not args.confirm_long_vl_batch:
        msg = (
            f"VL 档位计划触发 {plan['plannedRemoteModelCalls']} 次远端推理（单次复杂页可能耗时约 26 分钟）。"
            "已按安全门禁阻断！请改用分阶段执行（--stage vl-single / --stage roi-compare），或确认维护窗口后加 --confirm-long-vl-batch。"
        )
        print(f"[BLOCKED] {msg}", file=sys.stderr)
        report["aborted"] = True
        report["abortedStage"] = "pre_flight_vl_guard"
        report["abortedReason"] = msg
        return _finalize(2)

    cfg = DocumentAIConfig(
        enabled=True,
        mode=DocumentAIMode.SHADOW,
        base_url=args.base_url.rstrip("/"),
        allowed_hosts=allowed,
        auth_token=args.auth_token,
        auth_header=args.auth_header,
        profile=prof,
        model_version=args.model_version,
        verify_ssl=(not args.insecure),
        ca_bundle=args.ca_bundle,
        lightweight_timeout_seconds=args.timeout,
        vl_timeout_seconds=args.timeout,
        vl_diagnostic_timeout_seconds=max(args.timeout, 1800.0),
        max_concurrency=1,
        state_file_path=state_file_path,
        cache_enabled=False,
        persistent_cache_enabled=False,
        single_flight_enabled=False,
    )
    state_store = CrossProcessStateStore(cfg.resolved_state_file_path)
    provider = (
        PaddleDocumentAIProvider(cfg, transport=transport_factory(cfg))
        if transport_factory is not None
        else PaddleDocumentAIProvider(cfg)
    )
    # Measurement service enforces concurrency=1, circuit breaker & remoteBusyUncertain Fail-Closed
    svc = DocumentAIService(cfg, provider=provider, state_store=state_store)

    enabled = plan["enabledFlags"]
    planned_bd = plan["plannedRemoteBreakdown"]

    def _trigger_halt(stage_name: str, reason: str) -> None:
        report["aborted"] = True
        report["abortedStage"] = stage_name
        report["abortedReason"] = reason
        snap = state_store.read_snapshot()
        report["remoteBusyUncertain"] = bool(snap.get("remoteBusyUncertain"))
        print(
            f"[HALT][FAIL-CLOSED] stage={stage_name}: {reason}\n"
            "  已立即停止所有后续模型请求！请先在 10.154.0.54 核实无残留推理后再决定是否人工解除 remoteBusyUncertain。",
            file=sys.stderr,
        )

    # Step 1: Health probe
    if enabled["health"]:
        print(f"[1/6] Probing GET {cfg.base_url}/health ({exec_mode}) ...")
        health = provider.health_check(timeout_seconds=10.0)
        report["health"] = health.to_dict()
        print(json.dumps(report["health"], ensure_ascii=False, indent=2))
        if not health.healthy:
            print("[FAIL] Remote /health is not healthy.", file=sys.stderr)
            return _finalize(2)

    if plan["plannedRemoteModelCalls"] == 0 and plan["plannedSyntheticFaultProbes"] == 0:
        report["verdict"] = evaluate_acceptance_verdict(report)
        print(f"[OK] Stage '{plan['stage']}' finished with status={report['verdict']['overallStatus']}.")
        return _finalize(0 if report["verdict"]["overallStatus"] == "PASS" else 1)

    # Pre-flight Fail-Closed check BEFORE sending any remote inference
    if plan["plannedRemoteModelCalls"] > 0:
        pre_snap = state_store.read_snapshot()
        if pre_snap.get("stateIntegrityError") or pre_snap.get("remoteBusyUncertain"):
            _trigger_halt(
                "pre_flight_state_guard",
                str(pre_snap.get("stateIntegrityError") or pre_snap.get("remoteBusyReason") or "remoteBusyUncertain=true"),
            )
            return _finalize(2)

    # Load / render base sample
    rendered_full = None
    if args.image:
        img_path = Path(args.image)
        if not img_path.is_file():
            print(f"[FAIL] Image not found: {img_path}", file=sys.stderr)
            report["aborted"] = True
            report["abortedStage"] = "input_load"
            report["abortedReason"] = f"Image not found: {img_path}"
            return _finalize(2)
        img_bytes = img_path.read_bytes()
        sample_name = img_path.name
    else:
        pdf_path = Path(args.pdf)
        if not pdf_path.is_file():
            print(f"[FAIL] PDF not found: {pdf_path}", file=sys.stderr)
            report["aborted"] = True
            report["abortedStage"] = "input_load"
            report["abortedReason"] = f"PDF not found: {pdf_path}"
            return _finalize(2)
        rendered_full = render_pdf_region_png(pdf_path, args.page, roi_bbox_pdf=None, base_dpi=150, adaptive_dpi=False)
        img_bytes = rendered_full.image_bytes
        sample_name = f"{pdf_path.name}_p{args.page}_full.png"

    sample_sha = hashlib.sha256(img_bytes).hexdigest()

    # Step 2: Primary full-page / image runs
    full_latencies: list[float] = []
    if planned_bd["primaryRuns"] > 0 and not report["aborted"]:
        for run_idx in range(1, planned_bd["primaryRuns"] + 1):
            print(f"[2/6] Primary Run #{run_idx}/{planned_bd['primaryRuns']}: {prof.value} (timeout={args.timeout}s) ...")
            rec = _run_governed_call(
                service=svc,
                prof=prof,
                img_bytes=img_bytes,
                filename=sample_name,
                page_no=args.page if args.pdf else 1,
                expected_pages=args.expected_pages,
                request_id=f"VERIFY-{run_idx}",
                coverage_scope="full_page",
                rendered_region=rendered_full,
                diagnostic_long_run=(prof == DocumentAIProfile.VL and args.timeout > 180.0),
            )
            rec["run"] = run_idx
            report["runs"].append(rec)
            print(json.dumps(rec, ensure_ascii=False, indent=2))
            if rec.get("ok"):
                full_latencies.append(float(rec["elapsedMs"]))
            halt, reason = _check_fail_closed_halt(rec, state_store)
            if halt:
                _trigger_halt(f"primary_run_{run_idx}", reason)
                break
        report["latencySummary"] = summarize_latencies_honest(full_latencies)

    # Step 3: ROI area sweep comparisons on the SAME PDF sample
    if planned_bd["roiComparisons"] > 0 and not report["aborted"]:
        print(f"[3/6] Running {len(args.roi_bbox)} ROI area comparison(s) on {args.pdf} P{args.page} ...")
        for idx, raw_box in enumerate(args.roi_bbox, start=1):
            bbox_t = _parse_bbox_arg(raw_box)
            roi_reg = render_pdf_region_png(
                Path(args.pdf),
                args.page,
                roi_bbox_pdf=bbox_t,
                coverage_scope="roi",
                base_dpi=150,
                adaptive_dpi=True,
                has_small_font_or_dense_digits=True,
            )
            roi_rec = _run_governed_call(
                service=svc,
                prof=prof,
                img_bytes=roi_reg.image_bytes,
                filename=f"roi_{idx}_p{args.page}.png",
                page_no=args.page,
                expected_pages=1,
                request_id=f"VERIFY-ROI-{idx}",
                coverage_scope="roi",
                rendered_region=roi_reg,
                diagnostic_long_run=(prof == DocumentAIProfile.VL and args.timeout > 180.0),
            )
            entry: dict[str, Any] = {
                "roiIndex": idx,
                "roiBboxPdf": list(bbox_t),
                "render": roi_reg.to_metadata_dict(),
                "run": roi_rec,
            }
            if full_latencies and roi_rec.get("ok") and full_latencies[0] > 0:
                entry["observedLatencyRatioVsFullRun1"] = round(float(roi_rec["elapsedMs"]) / full_latencies[0], 4)
            report["roiAreaComparisons"].append(entry)
            halt, reason = _check_fail_closed_halt(roi_rec, state_store)
            if halt:
                _trigger_halt(f"roi_compare_{idx}", reason)
                break

    # Step 4: DPI sweep on the SAME PDF
    if planned_bd["dpiSweep"] > 0 and not report["aborted"]:
        dpi_vals = _parse_dpi_sweep(args.dpi_sweep)
        target_box = _parse_bbox_arg(args.roi_bbox[0]) if args.roi_bbox else None
        print(f"[4/6] Running DPI sweep {dpi_vals} ...")
        for dpi_v in dpi_vals:
            d_reg = render_pdf_region_png(
                Path(args.pdf),
                args.page,
                roi_bbox_pdf=target_box,
                coverage_scope="roi" if target_box else "full_page",
                base_dpi=dpi_v,
                adaptive_dpi=False,
            )
            d_rec = _run_governed_call(
                service=svc,
                prof=prof,
                img_bytes=d_reg.image_bytes,
                filename=f"dpi_{dpi_v}_p{args.page}.png",
                page_no=args.page,
                expected_pages=1,
                request_id=f"VERIFY-DPI-{dpi_v}",
                coverage_scope="roi" if target_box else "full_page",
                rendered_region=d_reg,
                diagnostic_long_run=(prof == DocumentAIProfile.VL and args.timeout > 180.0),
            )
            report["dpiSweep"].append({"dpi": dpi_v, "render": d_reg.to_metadata_dict(), "run": d_rec})
            halt, reason = _check_fail_closed_halt(d_rec, state_store)
            if halt:
                _trigger_halt(f"dpi_sweep_{dpi_v}", reason)
                break

    # Step 4b: Dual-side vs single-side comparison
    if planned_bd["dualSide"] > 0 and not report["aborted"]:
        dual_path = Path(args.dual_pdf)
        if not dual_path.is_file():
            report["dualVsSingleComparison"] = {
                "fileFound": False,
                "error": f"dual PDF not found: {dual_path}",
            }
        else:
            target_box = _parse_bbox_arg(args.roi_bbox[0]) if args.roi_bbox else None
            r2 = render_pdf_region_png(dual_path, args.page, roi_bbox_pdf=target_box, base_dpi=150, adaptive_dpi=True)
            rec2 = _run_governed_call(
                service=svc,
                prof=prof,
                img_bytes=r2.image_bytes,
                filename=f"dual_new_p{args.page}.png",
                page_no=args.page,
                expected_pages=1,
                request_id="VERIFY-DUAL-NEW",
                coverage_scope="roi" if target_box else "full_page",
                rendered_region=r2,
                diagnostic_long_run=(prof == DocumentAIProfile.VL and args.timeout > 180.0),
            )
            side1_ms = (
                report["roiAreaComparisons"][0]["run"]["elapsedMs"]
                if report["roiAreaComparisons"] and report["roiAreaComparisons"][0]["run"].get("ok")
                else (full_latencies[0] if full_latencies else 0.0)
            )
            report["dualVsSingleComparison"] = {
                "fileFound": True,
                "singleSideMs": round(float(side1_ms), 2),
                "secondSideRun": rec2,
                "dualSideTotalMs": round(float(side1_ms) + float(rec2.get("elapsedMs") or 0.0), 2),
            }
            halt, reason = _check_fail_closed_halt(rec2, state_store)
            if halt:
                _trigger_halt("dual_side", reason)

    # Step 5: Cold -> Warm L1 -> New Service Instance L2 Persistent Cache Lifecycle (shares state_store!)
    if enabled["cacheLifecycle"] and not report["aborted"]:
        print("[5/6] Verifying L1/L2 persistent cache lifecycle (cold -> L1 warm -> NEW_SERVICE_INSTANCE_RELOAD L2) ...")
        with tempfile.TemporaryDirectory(prefix="docai_cache_verify_") as cdir:
            cache_db = str(Path(cdir) / "evidence_cache.sqlite3")
            c_cfg = DocumentAIConfig(
                enabled=True,
                mode=DocumentAIMode.SHADOW,
                base_url=cfg.base_url,
                allowed_hosts=cfg.allowed_hosts,
                auth_token=cfg.auth_token,
                auth_header=cfg.auth_header,
                profile=prof,
                model_version=cfg.model_version,
                verify_ssl=cfg.verify_ssl,
                ca_bundle=cfg.ca_bundle,
                lightweight_timeout_seconds=args.timeout,
                vl_timeout_seconds=args.timeout,
                vl_diagnostic_timeout_seconds=max(args.timeout, 1800.0),
                max_concurrency=1,
                state_file_path=state_file_path,
                cache_db_path=cache_db,
                cache_enabled=True,
                persistent_cache_enabled=True,
            )
            c_prov = (
                PaddleDocumentAIProvider(c_cfg, transport=transport_factory(c_cfg))
                if transport_factory is not None
                else PaddleDocumentAIProvider(c_cfg)
            )
            svc1 = DocumentAIService(c_cfg, provider=c_prov, state_store=state_store)
            r_cold = svc1.parse_page(
                DocumentAIRequest(
                    request_id="CACHE-COLD",
                    image_bytes=img_bytes,
                    filename=sample_name,
                    page_no=1,
                    profile=prof,
                    diagnostic_long_run=(prof == DocumentAIProfile.VL and args.timeout > 180.0),
                ),
                is_sync_interactive=False,
            )
            cold_meta = dict(r_cold.metadata or {})
            cold_dict = {
                "ok": r_cold.ok,
                "status": r_cold.status.value,
                "cacheHit": r_cold.cache_hit,
                "remoteExecutionState": str(cold_meta.get("remoteExecutionState") or ""),
                "elapsedMs": round(r_cold.elapsed_ms, 2),
                "error": r_cold.error_message or "",
            }
            halt, reason = _check_fail_closed_halt(cold_dict, state_store)
            if halt:
                report["cacheLifecycleCheck"] = {
                    "evidenceClass": "NEW_SERVICE_INSTANCE_RELOAD",
                    "cold": cold_dict,
                    "warmL1": {"ok": False, "skippedDueToAbort": True},
                    "restartL2": {"ok": False, "skippedDueToAbort": True},
                }
                _trigger_halt("cache_lifecycle_cold", reason)
            else:
                r_l1 = svc1.parse_page(
                    DocumentAIRequest(request_id="CACHE-L1", image_bytes=img_bytes, filename=sample_name, page_no=2, profile=prof),
                    is_sync_interactive=False,
                )
                # Fresh DocumentAIService instance simulates L2 SQLite reload in-process (NOT a real OS process restart)
                svc2 = DocumentAIService(c_cfg, provider=c_prov, state_store=state_store)
                r_l2 = svc2.parse_page(
                    DocumentAIRequest(request_id="CACHE-L2", image_bytes=img_bytes, filename=sample_name, page_no=5, profile=prof),
                    is_sync_interactive=False,
                )
                report["cacheLifecycleCheck"] = {
                    "evidenceClass": "NEW_SERVICE_INSTANCE_RELOAD",
                    "scopeNote": "同进程新建 DocumentAIService 实例读取 L2 SQLite WAL，不可替代真实 systemctl restart 进程重启验收",
                    "cold": cold_dict,
                    "warmL1": {
                        "ok": r_l1.ok,
                        "status": r_l1.status.value,
                        "cacheHit": r_l1.cache_hit,
                        "cacheTier": r_l1.cache_tier,
                        "elapsedMs": round(r_l1.elapsed_ms, 2),
                        "reboundPageNo": r_l1.pages[0].page_no if r_l1.pages else None,
                    },
                    "restartL2": {
                        "ok": r_l2.ok,
                        "status": r_l2.status.value,
                        "cacheHit": r_l2.cache_hit,
                        "cacheTier": r_l2.cache_tier,
                        "elapsedMs": round(r_l2.elapsed_ms, 2),
                        "reboundPageNo": r_l2.pages[0].page_no if r_l2.pages else None,
                    },
                }

    # Step 5b: Isolated synthetic resilience probe (0 real network calls, isolated temp state file)
    if enabled["resilienceSim"] and not report["aborted"]:
        print("[5b/6] Verifying isolated SIMULATED_FAULT_INJECTION timeout->remoteBusyUncertain->ack-idle (0 real calls) ...")
        from app.services.document_ai.paddle_client import PaddleTransportError as _PTE

        with tempfile.TemporaryDirectory(prefix="docai_resilience_verify_") as rdir:
            def _sim_timeout(_m, _u, _h, _b, _t):
                raise _PTE("isolated resilience timeout probe", is_timeout=True, remote_state_uncertain=True)

            sim_host = (urlparse(cfg.base_url).hostname or "127.0.0.1").strip().lower()
            r_cfg = DocumentAIConfig(
                enabled=True,
                mode=DocumentAIMode.SHADOW,
                base_url=cfg.base_url,
                allowed_hosts=cfg.allowed_hosts or (sim_host,),
                profile=prof,
                state_file_path=str(Path(rdir) / "isolated_resilience_state.json"),
                cache_enabled=False,
            )
            r_svc = DocumentAIService(r_cfg, provider=PaddleDocumentAIProvider(r_cfg, transport=_sim_timeout))
            res_to = r_svc.parse_page(
                DocumentAIRequest(request_id="RES-TO-1", image_bytes=img_bytes, filename=sample_name, profile=prof),
                is_sync_interactive=False,
            )
            res_blk = r_svc.parse_page(
                DocumentAIRequest(request_id="RES-BLK-2", image_bytes=img_bytes, filename=sample_name, profile=prof),
                is_sync_interactive=False,
            )
            cb_res = r_svc.reset_circuit_breaker()
            ack_rec = r_svc.acknowledge_remote_idle(
                operator="resilience_cli",
                reason="isolated self-test cleanup",
                evidence="synthetic isolated state file verification",
            )
            snap_after_ack = r_svc.state_store.read_snapshot()
            report["resilienceCheck"] = {
                "evidenceClass": "SIMULATED_FAULT_INJECTION",
                "scopeNote": "隔离临时状态文件内的模拟超时注入验证（0 次真实远端模型调用），不可替代真实网络超时与真实服务重启验收",
                "timeoutStatus": res_to.status.value,
                "blockedAfterTimeoutStatus": res_blk.status.value,
                "remoteBusyPreservedAfterCbReset": bool(cb_res.get("remoteBusyUncertain")),
                "clearedAfterAdminAckIdle": not bool(snap_after_ack.get("remoteBusyUncertain")),
                "ackRecordedAt": ack_rec.get("ackedAt"),
                "passed": bool(
                    res_to.status.value == "ai_timeout"
                    and res_blk.status.value == "server_busy"
                    and cb_res.get("remoteBusyUncertain")
                    and not snap_after_ack.get("remoteBusyUncertain")
                ),
            }

    # Step 5c: Sustained soak runs (governed + Fail-Closed halt)
    if planned_bd["soakRuns"] > 0 and not report["aborted"]:
        print(f"[5c/6] Running {planned_bd['soakRuns']} sustained sequential soak runs ...")
        for s_idx in range(1, planned_bd["soakRuns"] + 1):
            s_rec = _run_governed_call(
                service=svc,
                prof=prof,
                img_bytes=img_bytes,
                filename=sample_name,
                page_no=args.page if args.pdf else 1,
                expected_pages=args.expected_pages,
                request_id=f"SOAK-{s_idx}",
                coverage_scope="full_page",
                rendered_region=rendered_full,
                diagnostic_long_run=(prof == DocumentAIProfile.VL and args.timeout > 180.0),
            )
            report["soakRuns"].append(
                {
                    "iteration": s_idx,
                    "run": s_rec,
                    "resourceSnapshot": collect_host_resource_snapshot(),
                }
            )
            halt, reason = _check_fail_closed_halt(s_rec, state_store)
            if halt:
                _trigger_halt(f"soak_run_{s_idx}", reason)
                break

    # Step 6: Optional PaddleX 3.8 capability probe (governed, shares state_store)
    if enabled["optionalParamProbes"] and prof == DocumentAIProfile.VL and not report["aborted"]:
        print("[6/6] Probing optional PaddleX 3.8 param (useLayoutDetection=false on single_line) ...")
        probe_cfg = DocumentAIConfig(
            enabled=True,
            mode=DocumentAIMode.SHADOW,
            base_url=cfg.base_url,
            allowed_hosts=cfg.allowed_hosts,
            auth_token=cfg.auth_token,
            auth_header=cfg.auth_header,
            profile=prof,
            model_version=cfg.model_version,
            verify_ssl=cfg.verify_ssl,
            ca_bundle=cfg.ca_bundle,
            lightweight_timeout_seconds=args.timeout,
            vl_timeout_seconds=args.timeout,
            vl_diagnostic_timeout_seconds=max(args.timeout, 1800.0),
            max_concurrency=1,
            state_file_path=state_file_path,
            cache_enabled=False,
            persistent_cache_enabled=False,
            verified_optional_params=("useLayoutDetection",),
            allow_skip_layout_on_single_element=True,
        )
        probe_prov = (
            PaddleDocumentAIProvider(probe_cfg, transport=transport_factory(probe_cfg))
            if transport_factory is not None
            else PaddleDocumentAIProvider(probe_cfg)
        )
        probe_svc = DocumentAIService(probe_cfg, provider=probe_prov, state_store=state_store)
        probe_rec = _run_governed_call(
            service=probe_svc,
            prof=prof,
            img_bytes=img_bytes,
            filename="probe_single_line.png",
            page_no=1,
            expected_pages=1,
            request_id="PROBE-NO-LAYOUT",
            coverage_scope="single_line",
            optional_param_overrides={"useLayoutDetection": False},
            diagnostic_long_run=(args.timeout > 180.0),
        )
        report["optionalParamProbes"].append({"param": "useLayoutDetection=false", "result": probe_rec})
        halt, reason = _check_fail_closed_halt(probe_rec, state_store)
        if halt:
            _trigger_halt("optional_param_probe", reason)

    verdict = evaluate_acceptance_verdict(report)
    report["verdict"] = verdict
    overall_pass = verdict["overallStatus"] == "PASS"

    print("\n==================== Acceptance Verdict Summary ====================")
    print(json.dumps(verdict, ensure_ascii=False, indent=2))
    print("====================================================================")

    # Emit contract binding ONLY when ALL enabled checks passed AND at least one real inference succeeded!
    has_real_inference_pass = any(
        (verdict["checkResults"].get(k) or {}).get("status") == "PASS"
        for k in ("primaryRuns", "roiAreaComparisons", "dpiSweep", "soakRuns", "cacheLifecycleCheck")
    )
    if overall_pass and has_real_inference_pass:
        rec_id = args.record_id.strip() or f"INTRANET-V2-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}"
        fp = compute_contract_fingerprint(
            provider=cfg.provider,
            profile=prof.value,
            model_version=cfg.model_version,
            sample_sha256=sample_sha,
            verification_record_id=rec_id,
        )
        verified_at = _utc_now_iso()
        report["contractBinding"] = {
            "DOCUMENT_AI_CONTRACT_VERIFIED": "true",
            "DOCUMENT_AI_CONTRACT_VERIFIED_PROFILE": prof.value,
            "DOCUMENT_AI_CONTRACT_VERIFIED_MODEL_VERSION": cfg.model_version,
            "DOCUMENT_AI_CONTRACT_VERIFIED_SAMPLE_SHA256": sample_sha,
            "DOCUMENT_AI_CONTRACT_VERIFIED_RECORD_ID": rec_id,
            "DOCUMENT_AI_CONTRACT_VERIFIED_FINGERPRINT": fp,
            "DOCUMENT_AI_CONTRACT_VERIFIED_AT": verified_at,
        }
        print("\n[OK] All enabled checks PASSED. Env bindings for /idiff/.env (keep DOCUMENT_AI_ENABLED=false until sign-off):")
        for k, v in report["contractBinding"].items():
            print(f"{k}={v}")
    elif not overall_pass:
        print(f"\n[FAIL] Overall verdict is FAIL (failedChecks={verdict['failedChecks']}). Contract binding NOT emitted.", file=sys.stderr)

    return _finalize(0 if overall_pass else 1)


def main() -> int:
    code, _ = run_cli()
    return code


if __name__ == "__main__":
    raise SystemExit(main())

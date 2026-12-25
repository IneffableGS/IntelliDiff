#!/usr/bin/env python3
"""Zero-dependency Intranet Acceptance, Real Performance Attribution & Resource Profiler CLI
for IntelliDiff × PaddleOCR-VL-1.8 / PP-OCRv5.

Capabilities:
1. Remote `/health` reachability, latency, and active profile check (never switches remote profile).
2. Auth header & SSRF allowlist verification (blocks 3xx redirects).
3. Real stage-level timing breakdown: render, base64/request build, network+server API,
   response normalization & inverse coordinate mapping, and end-to-end wall clock.
4. Controlled comparisons on the SAME authorized real sample:
   - Full-page vs single/multiple ROI crops (`--roi-bbox`, repeatable for area sweep).
   - Multi-DPI comparison (`--dpi-sweep 150,180,200`) with zero assumed pixel->latency conversion.
   - Single-side vs dual-side total latency (`--dual-pdf`).
   - Cold vs warm L1/L2 persistent cache & simulated restart reload (`--verify-cache-lifecycle`).
   - Opt-in PaddleX 3.8 optional parameter probe (`--probe-optional-params`).
5. Local OS & Linux cgroup v1/v2 resource collector: RSS, peak RSS, Swap, CPU time, threads,
   CPU affinity (`sched_getaffinity`), `/proc/meminfo`, and cgroup memory/CPU quotas & failcnt.
6. Strict honesty guards:
   - Distinguishes `REAL_INTRANET_MODEL` vs `LOCAL_LOOPBACK_TEST` unless `--allow-loopback-real`.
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
from typing import Any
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
    PaddleDocumentAIProvider,
    compute_contract_fingerprint,
)
from app.services.document_ai.budget_telemetry import extract_server_telemetry_if_present  # noqa: E402
from app.services.document_ai.normalizer import normalize_paddle_response  # noqa: E402
from app.services.document_ai.roi_renderer import (  # noqa: E402
    map_region_evidence_to_pdf_coords,
    render_pdf_region_png,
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

        # cgroup v1 & v2 inspection (read-only)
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


def _run_single_timed_call(
    *,
    provider: PaddleDocumentAIProvider,
    prof: DocumentAIProfile,
    img_bytes: bytes,
    filename: str,
    page_no: int,
    expected_pages: int,
    timeout: float,
    request_id: str,
    coverage_scope: str = "full_page",
    rendered_region: Any = None,
) -> dict[str, Any]:
    t0 = time.monotonic()
    try:
        raw = provider.parse_page(
            DocumentAIRequest(
                request_id=request_id,
                image_bytes=img_bytes,
                filename=filename,
                page_no=page_no,
                expected_pages=expected_pages,
                profile=prof,
                coverage_scope=coverage_scope,
            ),
            timeout_seconds=timeout,
        )
        t_after_api = time.monotonic()
        build_ms = float(getattr(provider, "last_request_build_ms", 0.0) or 0.0)
        api_total_ms = (t_after_api - t0) * 1000.0
        network_plus_server_ms = max(0.0, api_total_ms - build_ms)

        t_norm0 = time.monotonic()
        pages, is_partial, partial_reason = normalize_paddle_response(
            raw,
            profile=prof,
            base_page_no=page_no,
            expected_pages=expected_pages,
        )
        if rendered_region is not None and pages:
            pages = map_region_evidence_to_pdf_coords(pages, region=rendered_region, target_page_no=page_no)
        norm_ms = (time.monotonic() - t_norm0) * 1000.0
        total_ms = (time.monotonic() - t0) * 1000.0

        return {
            "requestId": request_id,
            "ok": not is_partial,
            "coverageScope": coverage_scope,
            "payloadBytes": len(img_bytes),
            "renderMs": round(rendered_region.render_ms, 2) if rendered_region is not None else 0.0,
            "requestBuildMs": round(build_ms, 2),
            "networkAndServerMs": round(network_plus_server_ms, 2),
            "normalizeAndMapMs": round(norm_ms, 2),
            "elapsedMs": round(total_ms, 2),
            "receivedPages": len(pages),
            "textBlocks": sum(len(p.text_blocks) for p in pages),
            "tables": sum(len(p.tables) for p in pages),
            "rawTextCharCount": sum(len(p.raw_text or "") for p in pages),
            "partialReason": partial_reason,
            "serverTelemetry": extract_server_telemetry_if_present(raw),
        }
    except Exception as exc:  # noqa: BLE001
        elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
        return {
            "requestId": request_id,
            "ok": False,
            "coverageScope": coverage_scope,
            "payloadBytes": len(img_bytes),
            "elapsedMs": elapsed_ms,
            "error": str(exc),
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="IntelliDiff Document AI Intranet Acceptance & Performance Attribution CLI")
    parser.add_argument("--base-url", required=True, help="Remote Paddle base URL (e.g. http://10.154.0.54:8080)")
    parser.add_argument("--allowed-hosts", default="", help="Comma-separated allowed hosts (optional)")
    parser.add_argument("--profile", choices=("lightweight", "vl"), default="lightweight")
    parser.add_argument("--model-version", default="paddleocr-vl-1.8-offline")
    parser.add_argument("--auth-token", default="", help="Bearer/gateway auth token (optional)")
    parser.add_argument("--auth-header", default="Authorization")
    parser.add_argument("--ca-bundle", default="")
    parser.add_argument("--insecure", action="store_true", help="Disable TLS cert verification (intranet test only)")
    parser.add_argument("--allow-loopback-real", action="store_true", help="Set ONLY when executing directly on 10.154.0.54 against 127.0.0.1:8080")
    parser.add_argument("--image", default="", help="Path to authorized test image PNG/JPG")
    parser.add_argument("--pdf", default="", help="Path to authorized baseline PDF for full-page vs ROI/DPI benchmark")
    parser.add_argument("--dual-pdf", default="", help="Optional second (target) PDF path for single-side vs dual-side comparison")
    parser.add_argument("--page", type=int, default=1, help="1-indexed PDF page number when --pdf is set")
    parser.add_argument("--roi-bbox", action="append", default=[], help="PDF ROI bbox x0,y0,x1,y1 (repeatable for area sweep)")
    parser.add_argument("--dpi-sweep", default="", help="Comma-separated DPI values to sweep on --pdf (e.g. 150,180,200)")
    parser.add_argument("--verify-cache-lifecycle", action="store_true", help="Verify L1/L2 persistent cache cold -> warm -> simulated restart hit")
    parser.add_argument(
        "--verify-resilience",
        action="store_true",
        help="Verify isolated timeout->remoteBusyUncertain->ack-idle & cancel/restart recovery on target host (zero prod mutation)",
    )
    parser.add_argument(
        "--soak-runs",
        type=int,
        default=0,
        help="Optional sustained sequential run count with per-run host RSS/Swap/cgroup drift sampling",
    )
    parser.add_argument(
        "--probe-optional-params",
        action="store_true",
        help="Opt-in safe probe of PaddleX 3.8 optional params (e.g. useLayoutDetection on single-line ROI)",
    )
    parser.add_argument("--expected-pages", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=30.0, help="Inference timeout in seconds (use 1800 for VL complex pages)")
    parser.add_argument("--repeat", type=int, default=1, help="Number of sequential runs (e.g. 2 for cold+warm timing)")
    parser.add_argument("--record-id", default="", help="Acceptance record ID (e.g. INTRANET-V2-20261226-01)")
    parser.add_argument("--out", default="", help="Optional JSON report output path")
    args = parser.parse_args()

    prof = DocumentAIProfile.VL if args.profile == "vl" else DocumentAIProfile.LIGHTWEIGHT
    allowed = tuple(h.strip().lower() for h in args.allowed_hosts.split(",") if h.strip())
    parsed_host = (urlparse(args.base_url).hostname or "").strip().lower()
    is_loopback = parsed_host in {"127.0.0.1", "localhost", "::1"}
    exec_mode = "REAL_INTRANET_MODEL" if (not is_loopback or args.allow_loopback_real) else "LOCAL_LOOPBACK_TEST"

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
    )
    provider = PaddleDocumentAIProvider(cfg)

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
        },
        "checkedAt": _utc_now_iso(),
        "baseUrl": cfg.base_url,
        "profile": prof.value,
        "modelVersion": cfg.model_version,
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
        "contractBinding": None,
    }

    print(f"[1/5] Probing GET {cfg.base_url}/health ({exec_mode}) ...")
    health = provider.health_check(timeout_seconds=10.0)
    report["health"] = health.to_dict()
    print(json.dumps(report["health"], ensure_ascii=False, indent=2))
    if not health.healthy:
        print("[FAIL] Remote /health is not healthy.", file=sys.stderr)
        report["resourceAfter"] = collect_host_resource_snapshot()
        if args.out:
            Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return 2

    if not args.image and not args.pdf:
        print("[OK] Health check passed (no --image or --pdf provided).")
        report["resourceAfter"] = collect_host_resource_snapshot()
        if args.out:
            Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return 0

    rendered_full = None
    if args.image:
        img_path = Path(args.image)
        if not img_path.is_file():
            print(f"[FAIL] Image not found: {img_path}", file=sys.stderr)
            return 2
        img_bytes = img_path.read_bytes()
        sample_name = img_path.name
    else:
        pdf_path = Path(args.pdf)
        if not pdf_path.is_file():
            print(f"[FAIL] PDF not found: {pdf_path}", file=sys.stderr)
            return 2
        rendered_full = render_pdf_region_png(pdf_path, args.page, roi_bbox_pdf=None, base_dpi=150, adaptive_dpi=False)
        img_bytes = rendered_full.image_bytes
        sample_name = f"{pdf_path.name}_p{args.page}_full.png"

    sample_sha = hashlib.sha256(img_bytes).hexdigest()

    # 2. Primary full-page / image runs
    all_ok = True
    full_latencies: list[float] = []
    for run_idx in range(1, max(1, args.repeat) + 1):
        print(f"[2/5] Run #{run_idx}: POST {'/ocr' if prof == DocumentAIProfile.LIGHTWEIGHT else '/layout-parsing'} (timeout={args.timeout}s) ...")
        rec = _run_single_timed_call(
            provider=provider,
            prof=prof,
            img_bytes=img_bytes,
            filename=sample_name,
            page_no=args.page if args.pdf else 1,
            expected_pages=args.expected_pages,
            timeout=args.timeout,
            request_id=f"VERIFY-{run_idx}",
            coverage_scope="full_page",
            rendered_region=rendered_full,
        )
        rec["run"] = run_idx
        report["runs"].append(rec)
        print(json.dumps(rec, ensure_ascii=False, indent=2))
        if rec.get("ok"):
            full_latencies.append(float(rec["elapsedMs"]))
        else:
            all_ok = False
    report["latencySummary"] = summarize_latencies_honest(full_latencies)

    # 3. ROI area sweep comparisons on the SAME PDF sample
    if args.pdf and args.roi_bbox:
        print(f"[3/5] Running {len(args.roi_bbox)} ROI area comparison(s) on {args.pdf} P{args.page} ...")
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
            roi_rec = _run_single_timed_call(
                provider=provider,
                prof=prof,
                img_bytes=roi_reg.image_bytes,
                filename=f"roi_{idx}_p{args.page}.png",
                page_no=args.page,
                expected_pages=1,
                timeout=args.timeout,
                request_id=f"VERIFY-ROI-{idx}",
                coverage_scope="roi",
                rendered_region=roi_reg,
            )
            entry = {
                "roiIndex": idx,
                "roiBboxPdf": list(bbox_t),
                "render": roi_reg.to_metadata_dict(),
                "run": roi_rec,
            }
            if full_latencies and roi_rec.get("ok") and full_latencies[0] > 0:
                entry["observedLatencyRatioVsFullRun1"] = round(float(roi_rec["elapsedMs"]) / full_latencies[0], 4)
            report["roiAreaComparisons"].append(entry)

    # 4. DPI sweep on the SAME PDF (full page or first ROI)
    if args.pdf and args.dpi_sweep:
        dpi_vals = [int(d.strip()) for d in args.dpi_sweep.split(",") if d.strip().isdigit()]
        target_box = _parse_bbox_arg(args.roi_bbox[0]) if args.roi_bbox else None
        print(f"[4/5] Running DPI sweep {dpi_vals} ...")
        for dpi_v in dpi_vals:
            d_reg = render_pdf_region_png(
                Path(args.pdf),
                args.page,
                roi_bbox_pdf=target_box,
                coverage_scope="roi" if target_box else "full_page",
                base_dpi=dpi_v,
                adaptive_dpi=False,
            )
            d_rec = _run_single_timed_call(
                provider=provider,
                prof=prof,
                img_bytes=d_reg.image_bytes,
                filename=f"dpi_{dpi_v}_p{args.page}.png",
                page_no=args.page,
                expected_pages=1,
                timeout=args.timeout,
                request_id=f"VERIFY-DPI-{dpi_v}",
                coverage_scope="roi" if target_box else "full_page",
                rendered_region=d_reg,
            )
            report["dpiSweep"].append({"dpi": dpi_v, "render": d_reg.to_metadata_dict(), "run": d_rec})

    # Optional dual-side vs single-side comparison
    if args.pdf and args.dual_pdf:
        dual_path = Path(args.dual_pdf)
        if dual_path.is_file():
            target_box = _parse_bbox_arg(args.roi_bbox[0]) if args.roi_bbox else None
            r2 = render_pdf_region_png(dual_path, args.page, roi_bbox_pdf=target_box, base_dpi=150, adaptive_dpi=True)
            rec2 = _run_single_timed_call(
                provider=provider,
                prof=prof,
                img_bytes=r2.image_bytes,
                filename=f"dual_new_p{args.page}.png",
                page_no=args.page,
                expected_pages=1,
                timeout=args.timeout,
                request_id="VERIFY-DUAL-NEW",
                coverage_scope="roi" if target_box else "full_page",
                rendered_region=r2,
            )
            side1_ms = (
                report["roiAreaComparisons"][0]["run"]["elapsedMs"]
                if report["roiAreaComparisons"] and report["roiAreaComparisons"][0]["run"].get("ok")
                else (full_latencies[0] if full_latencies else 0.0)
            )
            report["dualVsSingleComparison"] = {
                "singleSideMs": round(float(side1_ms), 2),
                "secondSideRun": rec2,
                "dualSideTotalMs": round(float(side1_ms) + float(rec2.get("elapsedMs") or 0.0), 2),
            }

    # 5. Cold -> Warm L1 -> Simulated Restart L2 Persistent Cache Lifecycle Verification
    if args.verify_cache_lifecycle:
        print("[5/5] Verifying L1/L2 persistent cache lifecycle (cold -> L1 warm -> restart L2 hit) ...")
        with tempfile.TemporaryDirectory(prefix="docai_cache_verify_") as cdir:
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
                state_file_path=str(Path(cdir) / "state.json"),
                cache_enabled=True,
                persistent_cache_enabled=True,
            )
            svc1 = DocumentAIService(c_cfg)
            req_cold = DocumentAIRequest(request_id="CACHE-COLD", image_bytes=img_bytes, filename=sample_name, page_no=1, profile=prof)
            r_cold = svc1.parse_page(req_cold, is_sync_interactive=False)
            r_l1 = svc1.parse_page(DocumentAIRequest(request_id="CACHE-L1", image_bytes=img_bytes, filename=sample_name, page_no=2, profile=prof), is_sync_interactive=False)
            # Fresh DocumentAIService instance simulates process restart reading L2 SQLite WAL
            svc2 = DocumentAIService(c_cfg)
            r_l2 = svc2.parse_page(DocumentAIRequest(request_id="CACHE-L2", image_bytes=img_bytes, filename=sample_name, page_no=5, profile=prof), is_sync_interactive=False)
            report["cacheLifecycleCheck"] = {
                "cold": {"ok": r_cold.ok, "cacheHit": r_cold.cache_hit, "elapsedMs": round(r_cold.elapsed_ms, 2)},
                "warmL1": {"ok": r_l1.ok, "cacheHit": r_l1.cache_hit, "cacheTier": r_l1.cache_tier, "elapsedMs": round(r_l1.elapsed_ms, 2), "reboundPageNo": r_l1.pages[0].page_no if r_l1.pages else None},
                "restartL2": {"ok": r_l2.ok, "cacheHit": r_l2.cache_hit, "cacheTier": r_l2.cache_tier, "elapsedMs": round(r_l2.elapsed_ms, 2), "reboundPageNo": r_l2.pages[0].page_no if r_l2.pages else None},
            }

    # Optional isolated resilience check (timeout Fail-Closed -> ack-idle -> recovery, zero production impact)
    if args.verify_resilience:
        print("[5b/5] Verifying isolated timeout/remoteBusyUncertain/ack-idle resilience on target host ...")
        from app.services.document_ai.paddle_client import PaddleTransportError as _PTE

        with tempfile.TemporaryDirectory(prefix="docai_resilience_verify_") as rdir:
            def _sim_timeout(_m, _u, _h, _b, _t):
                raise _PTE("isolated resilience timeout probe", is_timeout=True, remote_state_uncertain=True)

            r_cfg = DocumentAIConfig(
                enabled=True,
                mode=DocumentAIMode.SHADOW,
                base_url=cfg.base_url,
                allowed_hosts=cfg.allowed_hosts,
                profile=prof,
                state_file_path=str(Path(rdir) / "state.json"),
                cache_enabled=False,
            )
            r_svc = DocumentAIService(r_cfg, provider=PaddleDocumentAIProvider(r_cfg, transport=_sim_timeout))
            res_to = r_svc.parse_page(DocumentAIRequest(request_id="RES-TO-1", image_bytes=img_bytes, filename=sample_name, profile=prof), is_sync_interactive=False)
            res_blk = r_svc.parse_page(DocumentAIRequest(request_id="RES-BLK-2", image_bytes=img_bytes, filename=sample_name, profile=prof), is_sync_interactive=False)
            # Resetting CB alone MUST NOT clear remoteBusyUncertain
            cb_res = r_svc.reset_circuit_breaker()
            ack_rec = r_svc.acknowledge_remote_idle(
                operator="resilience_cli",
                reason="isolated self-test cleanup",
                evidence="synthetic isolated state file verification",
            )
            snap_after_ack = r_svc.state_store.read_snapshot()
            report["resilienceCheck"] = {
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

    # Optional sustained soak runs with per-run host resource drift capture
    if args.soak_runs > 0:
        print(f"[5c/5] Running {args.soak_runs} sustained sequential soak runs ...")
        for s_idx in range(1, args.soak_runs + 1):
            s_rec = _run_single_timed_call(
                provider=provider,
                prof=prof,
                img_bytes=img_bytes,
                filename=sample_name,
                page_no=args.page if args.pdf else 1,
                expected_pages=args.expected_pages,
                timeout=args.timeout,
                request_id=f"SOAK-{s_idx}",
                coverage_scope="full_page",
                rendered_region=rendered_full,
            )
            report["soakRuns"].append(
                {
                    "iteration": s_idx,
                    "run": s_rec,
                    "resourceSnapshot": collect_host_resource_snapshot(),
                }
            )

    # Optional PaddleX 3.8 capability probe (explicitly opt-in, never mutates remote config)
    if args.probe_optional_params and prof == DocumentAIProfile.VL:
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
            verified_optional_params=("useLayoutDetection",),
            allow_skip_layout_on_single_element=True,
        )
        probe_provider = PaddleDocumentAIProvider(probe_cfg)
        probe_rec = _run_single_timed_call(
            provider=probe_provider,
            prof=prof,
            img_bytes=img_bytes,
            filename="probe_single_line.png",
            page_no=1,
            expected_pages=1,
            timeout=args.timeout,
            request_id="PROBE-NO-LAYOUT",
            coverage_scope="single_line",
        )
        report["optionalParamProbes"].append({"param": "useLayoutDetection=false", "result": probe_rec})

    if all_ok:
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
        print("\n[OK] Contract verification PASSED. Env bindings for /idiff/.env (keep DOCUMENT_AI_ENABLED=false until sign-off):")
        for k, v in report["contractBinding"].items():
            print(f"{k}={v}")

    report["resourceAfter"] = collect_host_resource_snapshot()
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Report saved to {out_p}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Reproducible Local Benchmark: Strict PDF Verification (Groups A–G) & Real Cancellation Overhead.

Measures real wall time (P50/P95), Python `tracemalloc` peak memory, OS process RSS peak,
ImageMask hit/fallback rates, AND real measured cancellation overhead (%) + cancel-to-stop latency
on synthetic zero-PII documents.

Honesty contract:
- Explicitly tags environment as `LOCAL_WINDOWS_SYNTHETIC` (NOT Kylin V10 real-model intranet data).
- All real PaddleOCR-VL-1.8 / PP-OCRv5 intranet metrics remain `null / DEFERRED`.
"""

from __future__ import annotations

import gc
import io
import json
import os
from pathlib import Path
import platform
import statistics
import sys
import threading
import time
import tracemalloc
import zlib

# Allow running directly from repo root or scripts/
REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import numpy as np
from PIL import Image
import pymupdf

from app.services.compare_engines.image_engine import ImageCompareEnginePlugin
from app.services.compare_engines.text_engine import TextCompareEnginePlugin
from app.services.compare_platform.cancellation import TaskCancellationToken, TaskCancelledError
from app.services.pdf_compare.engine import compare_pdf_bytes
from app.services.pdf_compare_store import _current_rss_mb

B5_LANDSCAPE = (708.66, 498.90)


def _build_synthetic_policy_pair(*, pages_native: int = 4, pages_imagemask: int = 6, with_diff: bool = True) -> tuple[bytes, bytes]:
    """Build a synthetic 10-page B5 policy pair combining native pages + 600 DPI 1-bit ImageMask clause pages."""
    def _build(mutate: bool) -> bytes:
        doc = pymupdf.open()
        pw, ph = B5_LANDSCAPE
        try:
            for p in range(pages_native):
                pg = doc.new_page(width=pw, height=ph)
                dx = 4.0 if (mutate and with_diff and p == 1) else 0.0
                pg.insert_text(pymupdf.Point(60 + dx, 70), f"Policy Contract Page {p + 1} — PolicyNo: POL2026000{p}", fontsize=11.0)
                pg.insert_text(pymupdf.Point(60, 100), "Annual Premium: 100,000.00 CNY | Sum Insured: 500,000.00 CNY", fontsize=10.5)
                pg.draw_line(pymupdf.Point(60, 104), pymupdf.Point(360, 104), width=0.8)

            # High-res 1-bit ImageMask pages (2400x1696 ~ 244 DPI scaled synthetic clause)
            w_px, h_px = 2400, 1696
            arr = np.zeros((h_px, w_px), dtype=np.uint8)
            for r in range(120, h_px - 120, 64):
                arr[r : r + 14, 140 : w_px - 140] = 1
            for p in range(pages_imagemask):
                page_arr = arr.copy()
                if mutate and with_diff and p == pages_imagemask - 1:
                    page_arr[500:506, 700:706] = 1  # Tiny 6x6 px decimal dot diff
                packed = np.packbits(page_arr, axis=1, bitorder="big").tobytes()
                comp = zlib.compress(packed)
                pg = doc.new_page(width=pw, height=ph)
                ix = doc.get_new_xref()
                doc.update_object(
                    ix,
                    f"<< /Type /XObject /Subtype /Image /Width {w_px} /Height {h_px} "
                    f"/BitsPerComponent 1 /ImageMask true /Decode [1 0] /Filter /FlateDecode /Length {len(comp)} >>",
                )
                doc.update_stream(ix, comp, compress=False)
                doc.xref_set_key(pg.xref, "Resources", f"<< /XObject << /Im1 {ix} 0 R >> >>")
                content = f"q 0 0 0 rg {pw:.2f} 0 0 {ph:.2f} 0 0 cm /Im1 Do Q\n".encode("ascii")
                cx = doc.get_new_xref()
                doc.update_object(cx, f"<< /Length {len(content)} >>")
                doc.update_stream(cx, content)
                doc.xref_set_key(pg.xref, "Contents", f"{cx} 0 R")
            return doc.tobytes()
        finally:
            doc.close()

    return _build(False), _build(True)


def _measure_group(name: str, fn, *, repeats: int = 3) -> dict:
    times_ms: list[float] = []
    py_peaks_mb: list[float] = []
    rss_before_list: list[float] = []
    rss_after_list: list[float] = []
    last_res = None
    for _ in range(repeats):
        gc.collect()
        rss_before = _current_rss_mb()
        tracemalloc.start()
        t0 = time.perf_counter()
        last_res = fn()
        dt_ms = (time.perf_counter() - t0) * 1000.0
        _cur, peak_b = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        rss_after = _current_rss_mb()
        times_ms.append(dt_ms)
        py_peaks_mb.append(peak_b / (1024.0 * 1024.0))
        rss_before_list.append(rss_before)
        rss_after_list.append(rss_after)

    times_sorted = sorted(times_ms)
    p50 = statistics.median(times_sorted)
    p95 = times_sorted[min(len(times_sorted) - 1, int(round(0.95 * (len(times_sorted) - 1))))]
    tel = (last_res or {}).get("visualPrecisionTelemetry") if isinstance(last_res, dict) else {}
    return {
        "group": name,
        "repeats": repeats,
        "wallMsP50": round(p50, 2),
        "wallMsP95": round(p95, 2),
        "pythonTracemallocPeakMb": round(max(py_peaks_mb), 2),
        "processRssPeakMb": round(max(rss_after_list), 2),
        "processRssDeltaMb": round(max(0.0, max(rss_after_list) - min(rss_before_list)), 2),
        "verdict": (last_res or {}).get("standardVerdict") if isinstance(last_res, dict) else None,
        "diffCount": len((last_res or {}).get("diffs") or []) if isinstance(last_res, dict) else None,
        "imageMaskHits": (tel or {}).get("imageMaskHits"),
        "imageMaskFallbacks": (tel or {}).get("imageMaskFallbacks"),
        "highDpiEscalations": (tel or {}).get("highDpiEscalations"),
    }


def _benchmark_cancellation_overhead() -> dict:
    """Measure real overhead of cooperative cancel_check on text_v1 & image_v1 + cancel-to-stop latency."""
    # 1. Text engine overhead (10,000 lines, 5 repeats)
    text_a = ("\n".join(f"Line {i:05d}: policy clause amount {i * 10}.00 CNY" for i in range(10000))).encode("utf-8")
    text_b = ("\n".join(f"Line {i:05d}: policy clause amount {i * 10 + (1 if i % 500 == 0 else 0)}.00 CNY" for i in range(10000))).encode("utf-8")
    txt_plugin = TextCompareEnginePlugin()
    opts_txt = txt_plugin.validate_options({})

    no_chk_times: list[float] = []
    with_chk_times: list[float] = []
    tok = TaskCancellationToken("BENCH-TXT")
    for _ in range(5):
        t0 = time.perf_counter()
        txt_plugin.execute_native(
            baseline_name="a.txt", target_name="b.txt", baseline_bytes=text_a, target_bytes=text_b,
            options=opts_txt, task_id="BENCH-1", cancel_check=None,
        )
        no_chk_times.append((time.perf_counter() - t0) * 1000.0)

        t1 = time.perf_counter()
        txt_plugin.execute_native(
            baseline_name="a.txt", target_name="b.txt", baseline_bytes=text_a, target_bytes=text_b,
            options=opts_txt, task_id="BENCH-2", cancel_check=tok.is_cancelled,
        )
        with_chk_times.append((time.perf_counter() - t1) * 1000.0)

    txt_base_p50 = statistics.median(no_chk_times)
    txt_chk_p50 = statistics.median(with_chk_times)
    txt_overhead_pct = round(((txt_chk_p50 - txt_base_p50) / max(0.01, txt_base_p50)) * 100.0, 2)

    # 2. Image engine overhead (1024x1024 PNG, 5 repeats)
    arr1 = np.full((1024, 1024, 3), 240, dtype=np.uint8)
    arr2 = arr1.copy()
    arr2[500:520, 500:520] = (210, 4, 45)
    b1, b2 = io.BytesIO(), io.BytesIO()
    Image.fromarray(arr1).save(b1, format="PNG")
    Image.fromarray(arr2).save(b2, format="PNG")
    img_a, img_b = b1.getvalue(), b2.getvalue()
    img_plugin = ImageCompareEnginePlugin()
    opts_img = img_plugin.validate_options({})

    img_no_chk: list[float] = []
    img_with_chk: list[float] = []
    tok_img = TaskCancellationToken("BENCH-IMG")
    for _ in range(5):
        t0 = time.perf_counter()
        img_plugin.execute_native(
            baseline_name="a.png", target_name="b.png", baseline_bytes=img_a, target_bytes=img_b,
            options=opts_img, task_id="BENCH-I1", cancel_check=None,
        )
        img_no_chk.append((time.perf_counter() - t0) * 1000.0)

        t1 = time.perf_counter()
        img_plugin.execute_native(
            baseline_name="a.png", target_name="b.png", baseline_bytes=img_a, target_bytes=img_b,
            options=opts_img, task_id="BENCH-I2", cancel_check=tok_img.is_cancelled,
        )
        img_with_chk.append((time.perf_counter() - t1) * 1000.0)

    img_base_p50 = statistics.median(img_no_chk)
    img_chk_p50 = statistics.median(img_with_chk)
    img_overhead_pct = round(((img_chk_p50 - img_base_p50) / max(0.01, img_base_p50)) * 100.0, 2)

    # 3. Cancel-to-stop latency measurement
    tok_stop = TaskCancellationToken("BENCH-STOP")
    stopped_at = [0.0]
    cancel_at = [0.0]

    def _run_and_cancel() -> None:
        try:
            for _ in range(10000):
                tok_stop.check_cancelled("bench_loop")
                time.sleep(0.001)
        except TaskCancelledError:
            stopped_at[0] = time.perf_counter()

    th = threading.Thread(target=_run_and_cancel)
    th.start()
    time.sleep(0.02)
    cancel_at[0] = time.perf_counter()
    tok_stop.cancel(reason="bench_stop", operator="bench")
    th.join(timeout=2.0)
    cancel_latency_ms = round(max(0.0, (stopped_at[0] - cancel_at[0]) * 1000.0), 3)

    return {
        "textEngine10kLines": {
            "withoutCancelCheckP50Ms": round(txt_base_p50, 2),
            "withCancelCheckP50Ms": round(txt_chk_p50, 2),
            "measuredOverheadPct": txt_overhead_pct,
        },
        "imageEngine1024px": {
            "withoutCancelCheckP50Ms": round(img_base_p50, 2),
            "withCancelCheckP50Ms": round(img_chk_p50, 2),
            "measuredOverheadPct": img_overhead_pct,
        },
        "cooperativeCancelToStopLatencyMs": cancel_latency_ms,
    }


def main() -> None:
    os.environ["DOCUMENT_AI_ENABLED"] = "false"
    os.environ["DOCUMENT_AI_MODE"] = "off"

    old_mut, new_mut = _build_synthetic_policy_pair(pages_native=4, pages_imagemask=6, with_diff=True)
    old_same, _ = _build_synthetic_policy_pair(pages_native=4, pages_imagemask=6, with_diff=False)

    groups = [
        _measure_group(
            "A_tolerant_existing_diff",
            lambda: compare_pdf_bytes(old_mut, new_mut, task_id="BM-A", old_name="a.pdf", new_name="b.pdf", verification_mode="tolerant", llm_enabled=False),
        ),
        _measure_group(
            "B_strict_b5_diff_with_imagemask_and_adaptive_dpi",
            lambda: compare_pdf_bytes(old_mut, new_mut, task_id="BM-B", old_name="a.pdf", new_name="b.pdf", verification_mode="strict", document_profile="insurance_policy_b5_landscape", llm_enabled=False),
        ),
        _measure_group(
            "C_strict_identical_bytes_b5_spec_fastpath",
            lambda: compare_pdf_bytes(old_same, old_same, task_id="BM-C", old_name="a.pdf", new_name="a.pdf", verification_mode="strict", document_profile="insurance_policy_b5_landscape", llm_enabled=False),
        ),
        _measure_group(
            "D_strict_generic_none_profile_diff",
            lambda: compare_pdf_bytes(old_mut, new_mut, task_id="BM-D", old_name="a.pdf", new_name="b.pdf", verification_mode="strict", document_profile="none", llm_enabled=False),
        ),
    ]

    cancel_bench = _benchmark_cancellation_overhead()

    report = {
        "environmentTag": "LOCAL_WINDOWS_SYNTHETIC",
        "platform": platform.platform(),
        "python": platform.python_version(),
        "documentAiEnabled": False,
        "syntheticCorpus": {"pagesTotal": 10, "nativePages": 4, "imageMaskPages": 6, "size": "ISO B5 Landscape (708.66x498.90 pt)"},
        "pdfStrictGroups": groups,
        "cancellationBenchmark": cancel_bench,
        "deferredRealIntranetMetrics": {
            "paddleOcrVlRealLatencyMs": None,
            "ppOcrV5RealLatencyMs": None,
            "kylin4c8gCgroupPeakMb": None,
            "kylin4c8gSwapMb": None,
            "status": "DEFERRED_REAL_INTRANET",
        },
    }

    out_path = REPO_ROOT / "docs" / "benchmarks" / "strict_pdf_and_cancel_local_windows.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

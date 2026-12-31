"""Reproducible Local Benchmark: 1p / 10p / 48p Strict PDF & Page Mapping + Interleaved A/B Cancel Overhead.

Measures real wall time (P50/P95), page-mapping latency & accuracy (`confirmed`, `fallbackConfirmed`,
`ambiguousCount`), Python `tracemalloc` peak memory, OS process RSS peak, ImageMask hit/fallback rates,
raw vs distinct event counts, AND interleaved 20-run A/B cancellation overhead (%) + cancel-to-stop latency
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


def _make_stationery_png() -> bytes:
    arr = np.full((240, 340, 3), 252, dtype=np.uint8)
    arr[0:10, :, :] = (235, 240, 246)
    arr[-10:, :, :] = (235, 240, 246)
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


def _build_synthetic_policy_pair(
    *,
    pages_native: int = 4,
    pages_imagemask: int = 6,
    pages_scanned: int = 0,
    with_diff: bool = True,
    w_px: int = 2400,
    h_px: int = 1696,
    with_shared_bg: bool = True,
) -> tuple[bytes, bytes]:
    """Build a realistic synthetic B5 policy pair with unique 1-bit ImageMask clauses + shared stationery bg."""
    stationery = _make_stationery_png()

    def _build(mutate: bool) -> bytes:
        doc = pymupdf.open()
        pw, ph = B5_LANDSCAPE
        bg_xref: int | None = None
        if with_shared_bg and (pages_native + pages_imagemask) >= 4:
            tmp_pg = doc.new_page(width=pw, height=ph)
            tmp_pg.insert_image(tmp_pg.rect, stream=stationery)
            bg_xref = int(tmp_pg.get_images(full=True)[0][0])
            doc.delete_page(tmp_pg.number)
        try:
            for p in range(pages_native):
                pg = doc.new_page(width=pw, height=ph)
                if bg_xref is not None:
                    doc.xref_set_key(pg.xref, "Resources", f"<< /XObject << /ImBg {bg_xref} 0 R >> >>")
                    bg_cmd = f"q {pw:.2f} 0 0 {ph:.2f} 0 0 cm /ImBg Do Q\n".encode("ascii")
                    cx = doc.get_new_xref()
                    doc.update_object(cx, f"<< /Length {len(bg_cmd)} >>")
                    doc.update_stream(cx, bg_cmd)
                    doc.xref_set_key(pg.xref, "Contents", f"{cx} 0 R")
                dx = 4.0 if (mutate and with_diff and p == min(1, pages_native - 1)) else 0.0
                pg.insert_text(pymupdf.Point(60 + dx, 70), f"Policy Contract Page {p + 1} — PolicyNo: POL2026000{p}", fontsize=11.0)
                pg.insert_text(pymupdf.Point(60, 100), "Annual Premium: 100,000.00 CNY | Sum Insured: 500,000.00 CNY", fontsize=10.5)
                pg.draw_line(pymupdf.Point(60, 104), pymupdf.Point(360, 104), width=0.8)

            base_arr = np.zeros((h_px, w_px), dtype=np.uint8)
            for r in range(120, h_px - 120, 64):
                base_arr[r : r + 14, 140 : w_px - 140] = 1
            for p in range(pages_imagemask):
                page_arr = base_arr.copy()
                # Make each clause page uniquely identifiable (like real insurance clauses!)
                by = 120 + ((p * 41) % max(60, h_px - 260))
                bx = 160 + ((p * 97) % max(100, w_px - 360))
                page_arr[by : by + 48, bx : bx + 160] = 1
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
                xobjs = [f"/Im1 {ix} 0 R"]
                ops = []
                if bg_xref is not None:
                    xobjs.append(f"/ImBg {bg_xref} 0 R")
                    ops.append(f"q {pw:.2f} 0 0 {ph:.2f} 0 0 cm /ImBg Do Q")
                ops.append(f"q 0 0 0 rg {pw:.2f} 0 0 {ph:.2f} 0 0 cm /Im1 Do Q")
                doc.xref_set_key(pg.xref, "Resources", f"<< /XObject << {' '.join(xobjs)} >> >>")
                content = ("\n".join(ops) + "\n").encode("ascii")
                cx = doc.get_new_xref()
                doc.update_object(cx, f"<< /Length {len(content)} >>")
                doc.update_stream(cx, content)
                doc.xref_set_key(pg.xref, "Contents", f"{cx} 0 R")
                if pages_imagemask >= 4:
                    pg.insert_text(pymupdf.Point(40, 24), f"Insurance Clause Header P.{pages_native + p + 1}", fontsize=8.5)

            for s in range(pages_scanned):
                pg = doc.new_page(width=pw, height=ph)
                s_arr = np.full((320, 460, 3), 248, dtype=np.uint8)
                s_arr[30 + s * 40 : 90 + s * 40, 50 + s * 45 : 260 + s * 30] = (40 + s * 30, 90, 150)
                buf = io.BytesIO()
                Image.fromarray(s_arr).save(buf, format="PNG")
                pg.insert_image(pymupdf.Rect(30, 30, pw - 30, ph - 30), stream=buf.getvalue())

            return doc.tobytes()
        finally:
            doc.close()

    return _build(False), _build(True)


def _measure_group(name: str, fn, *, repeats: int = 3) -> dict:
    times_ms: list[float] = []
    match_ms_list: list[float] = []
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
        st = (last_res or {}).get("stageTimingsMs") if isinstance(last_res, dict) else {}
        match_ms_list.append(float((st or {}).get("matchMs") or 0.0))
        py_peaks_mb.append(peak_b / (1024.0 * 1024.0))
        rss_before_list.append(rss_before)
        rss_after_list.append(rss_after)

    times_sorted = sorted(times_ms)
    p50 = statistics.median(times_sorted)
    p95 = times_sorted[min(len(times_sorted) - 1, int(round(0.95 * (len(times_sorted) - 1))))]
    tel = (last_res or {}).get("visualPrecisionTelemetry") if isinstance(last_res, dict) else {}
    summary = (last_res or {}).get("summary") if isinstance(last_res, dict) else {}
    pm = (summary or {}).get("pageMappingSummary") or {}
    return {
        "group": name,
        "repeats": repeats,
        "wallMsP50": round(p50, 2),
        "wallMsP95": round(p95, 2),
        "matchMsP50": round(statistics.median(match_ms_list), 2),
        "pythonTracemallocPeakMb": round(max(py_peaks_mb), 2),
        "processRssPeakMb": round(max(rss_after_list), 2),
        "processRssDeltaMb": round(max(0.0, max(rss_after_list) - min(rss_before_list)), 2),
        "verdict": (last_res or {}).get("standardVerdict") if isinstance(last_res, dict) else None,
        "rawDiffCount": (summary or {}).get("rawDiffCount"),
        "distinctEventCount": (summary or {}).get("distinctEventCount"),
        "pageMappingConfirmed": pm.get("confirmedCount"),
        "pageMappingFallbackConfirmed": pm.get("fallbackConfirmedCount"),
        "pageMappingAmbiguous": pm.get("ambiguousCount"),
        "imageMaskHits": (tel or {}).get("imageMaskHits"),
        "imageMaskFallbacks": (tel or {}).get("imageMaskFallbacks"),
        "highDpiEscalations": (tel or {}).get("highDpiEscalations"),
    }


def _benchmark_cancellation_overhead() -> dict:
    """Measure real overhead of cooperative cancel_check via interleaved 20-run A/B pairs (after warm-up)."""
    text_a = ("\n".join(f"Line {i:05d}: policy clause amount {i * 10}.00 CNY" for i in range(10000))).encode("utf-8")
    text_b = ("\n".join(f"Line {i:05d}: policy clause amount {i * 10 + (1 if i % 500 == 0 else 0)}.00 CNY" for i in range(10000))).encode("utf-8")
    txt_plugin = TextCompareEnginePlugin()
    opts_txt = txt_plugin.validate_options({})
    tok = TaskCancellationToken("BENCH-TXT")

    # Warm-up
    for _ in range(2):
        txt_plugin.execute_native(
            baseline_name="a.txt", target_name="b.txt", baseline_bytes=text_a, target_bytes=text_b,
            options=opts_txt, task_id="WARM-1", cancel_check=None,
        )
        txt_plugin.execute_native(
            baseline_name="a.txt", target_name="b.txt", baseline_bytes=text_a, target_bytes=text_b,
            options=opts_txt, task_id="WARM-2", cancel_check=tok.is_cancelled,
        )

    no_chk_times: list[float] = []
    with_chk_times: list[float] = []
    for run_idx in range(20):
        # Alternate A/B vs B/A order to cancel monotonic CPU/thermal drift
        if run_idx % 2 == 0:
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
        else:
            t1 = time.perf_counter()
            txt_plugin.execute_native(
                baseline_name="a.txt", target_name="b.txt", baseline_bytes=text_a, target_bytes=text_b,
                options=opts_txt, task_id="BENCH-2", cancel_check=tok.is_cancelled,
            )
            with_chk_times.append((time.perf_counter() - t1) * 1000.0)
            t0 = time.perf_counter()
            txt_plugin.execute_native(
                baseline_name="a.txt", target_name="b.txt", baseline_bytes=text_a, target_bytes=text_b,
                options=opts_txt, task_id="BENCH-1", cancel_check=None,
            )
            no_chk_times.append((time.perf_counter() - t0) * 1000.0)

    txt_base_p50 = statistics.median(no_chk_times)
    txt_chk_p50 = statistics.median(with_chk_times)
    txt_overhead_pct = round(((txt_chk_p50 - txt_base_p50) / max(0.01, txt_base_p50)) * 100.0, 2)

    # 2. Image engine overhead (1024x1024 PNG, interleaved 10 runs after warm-up)
    arr1 = np.full((1024, 1024, 3), 240, dtype=np.uint8)
    arr2 = arr1.copy()
    arr2[500:520, 500:520] = (210, 4, 45)
    b1, b2 = io.BytesIO(), io.BytesIO()
    Image.fromarray(arr1).save(b1, format="PNG")
    Image.fromarray(arr2).save(b2, format="PNG")
    img_a, img_b = b1.getvalue(), b2.getvalue()
    img_plugin = ImageCompareEnginePlugin()
    opts_img = img_plugin.validate_options({})
    tok_img = TaskCancellationToken("BENCH-IMG")

    img_plugin.execute_native(
        baseline_name="a.png", target_name="b.png", baseline_bytes=img_a, target_bytes=img_b,
        options=opts_img, task_id="WARM-I", cancel_check=None,
    )
    img_no_chk: list[float] = []
    img_with_chk: list[float] = []
    for run_idx in range(10):
        if run_idx % 2 == 0:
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
        else:
            t1 = time.perf_counter()
            img_plugin.execute_native(
                baseline_name="a.png", target_name="b.png", baseline_bytes=img_a, target_bytes=img_b,
                options=opts_img, task_id="BENCH-I2", cancel_check=tok_img.is_cancelled,
            )
            img_with_chk.append((time.perf_counter() - t1) * 1000.0)
            t0 = time.perf_counter()
            img_plugin.execute_native(
                baseline_name="a.png", target_name="b.png", baseline_bytes=img_a, target_bytes=img_b,
                options=opts_img, task_id="BENCH-I1", cancel_check=None,
            )
            img_no_chk.append((time.perf_counter() - t0) * 1000.0)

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
        "methodology": "interleaved_AB_BA_after_warmup",
        "textEngine10kLines": {
            "runs": 20,
            "withoutCancelCheckP50Ms": round(txt_base_p50, 2),
            "withCancelCheckP50Ms": round(txt_chk_p50, 2),
            "measuredOverheadPct": txt_overhead_pct,
        },
        "imageEngine1024px": {
            "runs": 10,
            "withoutCancelCheckP50Ms": round(img_base_p50, 2),
            "withCancelCheckP50Ms": round(img_chk_p50, 2),
            "measuredOverheadPct": img_overhead_pct,
        },
        "cooperativeCancelToStopLatencyMs": cancel_latency_ms,
    }


def main() -> None:
    os.environ["DOCUMENT_AI_ENABLED"] = "false"
    os.environ["DOCUMENT_AI_MODE"] = "off"

    # 1-page, 10-page, and realistic 48-page synthetic B5 policies
    old_1p, new_1p = _build_synthetic_policy_pair(pages_native=1, pages_imagemask=0, with_diff=True, with_shared_bg=False)
    old_10p, new_10p = _build_synthetic_policy_pair(pages_native=4, pages_imagemask=6, with_diff=True)
    old_10p_same, _ = _build_synthetic_policy_pair(pages_native=4, pages_imagemask=6, with_diff=False)
    old_48p, new_48p = _build_synthetic_policy_pair(
        pages_native=9, pages_imagemask=34, pages_scanned=5, with_diff=True, w_px=1800, h_px=1272
    )

    groups = [
        _measure_group(
            "S1_1p_strict_b5_diff",
            lambda: compare_pdf_bytes(old_1p, new_1p, task_id="BM-1P", old_name="a1.pdf", new_name="b1.pdf", verification_mode="strict", document_profile="insurance_policy_b5_landscape", llm_enabled=False),
            repeats=3,
        ),
        _measure_group(
            "A_10p_tolerant_content_safety_diff",
            lambda: compare_pdf_bytes(old_10p, new_10p, task_id="BM-A", old_name="a10.pdf", new_name="b10.pdf", verification_mode="tolerant", llm_enabled=False),
            repeats=3,
        ),
        _measure_group(
            "B_10p_strict_b5_imagemask_and_adaptive_dpi",
            lambda: compare_pdf_bytes(old_10p, new_10p, task_id="BM-B", old_name="a10.pdf", new_name="b10.pdf", verification_mode="strict", document_profile="insurance_policy_b5_landscape", llm_enabled=False),
            repeats=3,
        ),
        _measure_group(
            "C_10p_strict_identical_bytes_b5_spec_fastpath",
            lambda: compare_pdf_bytes(old_10p_same, old_10p_same, task_id="BM-C", old_name="a10.pdf", new_name="a10.pdf", verification_mode="strict", document_profile="insurance_policy_b5_landscape", llm_enabled=False),
            repeats=3,
        ),
        _measure_group(
            "D_48p_tolerant_b5_full_policy_diff",
            lambda: compare_pdf_bytes(old_48p, new_48p, task_id="BM-48T", old_name="a48.pdf", new_name="b48.pdf", verification_mode="tolerant", llm_enabled=False),
            repeats=2,
        ),
        _measure_group(
            "E_48p_strict_b5_full_policy_diff",
            lambda: compare_pdf_bytes(old_48p, new_48p, task_id="BM-48S", old_name="a48.pdf", new_name="b48.pdf", verification_mode="strict", document_profile="insurance_policy_b5_landscape", llm_enabled=False),
            repeats=2,
        ),
    ]

    cancel_bench = _benchmark_cancellation_overhead()

    report = {
        "environmentTag": "LOCAL_WINDOWS_SYNTHETIC",
        "platform": platform.platform(),
        "python": platform.python_version(),
        "documentAiEnabled": False,
        "syntheticCorpora": {
            "1p": {"pagesTotal": 1, "nativePages": 1},
            "10p": {"pagesTotal": 10, "nativePages": 4, "imageMaskPages": 6, "size": "ISO B5 Landscape (708.66x498.90 pt)"},
            "48p": {"pagesTotal": 48, "nativePages": 9, "imageMaskPages": 34, "scannedPages": 5, "sharedStationeryBg": True, "size": "ISO B5 Landscape (708.66x498.90 pt)"},
        },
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

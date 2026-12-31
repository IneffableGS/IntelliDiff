"""Controlled A-G Isolated Ablation, 600 DPI ImageMask & Precision Inference Benchmark (Phase 7, V3.1).

Strict honesty & provenance separation:
- `executionMode = "SIMULATED_MOCK"`, `isRealModelEvidence = False`.
- Measures REAL deterministic profiling, 600 DPI 1-bit ImageMask native binary comparison,
  L1-B visual pre-screening, 5-level semantic ROI cropping, unified C0-C4 SQLite WAL cache
  cold/warm reuse, single-side selection, single-flight coalescing, and Reference Document
  Profile prior (table-header boundary snapping + direct-to-L3 complex table routing).
- NEVER fabricates real intranet Paddle model latency, visual/output token counts, cgroup
  peak RSS, or Swap rates (all explicitly `null` in SIMULATED_MOCK mode).
- NEVER converts pixel reduction ratio directly into predicted real VLM latency speedup!

Strictly Isolated Ablation Groups (AUD-V31-09 fixed):
  - Baseline A: Current IntelliDiff deterministic engine (`DOCUMENT_AI_ENABLED=false`)
  - Baseline B: Whole-page dual-side cold (`use_vis=F, use_roi=F, use_cache=F, single_side=F, profile=F`)
  - Candidate C: + Deterministic L1-B visual prescreen & 600 DPI 1-bit ImageMask (`use_vis=T`)
  - Candidate D: + 5-Level Semantic ROI & adaptive DPI (`use_roi=T`, still dual-side & cold)
  - Candidate E: + Unified C0-C4 Content-Addressed Cache (`use_cache=T`, still dual-side)
  - Candidate F: + Single-Side Native-Sufficient Routing & Single-Flight (`single_side=T`)
  - Candidate G: + Reference Document Profile Prior (`use_profile=T`: table header snapping,
                   direct-to-L3 complex table routing, C0 reuse, mandatory live target check)
"""

from __future__ import annotations

import hashlib
import tempfile
import time
import tracemalloc
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pymupdf

from app.services.document_ai.config import DocumentAIConfig
from app.services.document_ai.imagemask_comparator import compare_imagemask_page_pair
from app.services.document_ai.persistent_cache import CacheTier, TieredArtifactKey
from app.services.document_ai.profiler import (
    PROFILE_SCHEMA_VERSION,
    match_document_to_profile,
    profile_pdf_document,
)
from app.services.document_ai.protocol import (
    DocumentAIHealth,
    DocumentAIMode,
    DocumentAIProfile,
    DocumentAIProvider,
    DocumentAIRequest,
)
from app.services.document_ai.roi_renderer import render_pdf_region_png
from app.services.document_ai.router_v2 import VerificationTier, build_document_execution_plan
from app.services.document_ai.security import probe_image_dimensions
from app.services.document_ai.service import DocumentAIService
from app.services.document_ai.visual_prescreen import (
    extract_or_render_page_visual,
    prescreen_page_pair_visual,
)


def _png_canvas(w: int, h: int, lines: list[tuple[int, int, str]], *, border: bool = False) -> bytes:
    img = np.full((h, w, 3), 255, dtype=np.uint8)
    if border:
        cv2.rectangle(img, (20, 20), (w - 20, h - 20), (180, 195, 220), 2)
    for x, y, txt in lines:
        cv2.putText(img, txt, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 0.72, (15, 15, 15), 2, cv2.LINE_AA)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return buf.tobytes()


def build_synthetic_600dpi_imagemask_pdf(
    out_path: Path,
    *,
    bits_1bit: np.ndarray,
    width_px: int = 6066,
    height_px: int = 4291,
    footer_text: str = "12 / 48",
    decode_pair: tuple[int, int] = (1, 0),
    paint_rgb: tuple[float, float, float] = (0.0, 0.0, 0.0),
    bg_seed_val: int = 248,
) -> None:
    """Create a real 600 DPI 1-bit `/ImageMask true` PDF matching REF-POLICY-001 clause pages."""
    doc = pymupdf.open()
    try:
        page = doc.new_page(width=708.65, height=498.90)
        bg = np.full((208, 295, 3), bg_seed_val, dtype=np.uint8)
        bg[0:6, :, :] = [210, 220, 235]
        bg_pix = pymupdf.Pixmap(pymupdf.csRGB, 295, 208, bg.tobytes(), False)
        page.insert_image(page.rect, pixmap=bg_pix)
        if footer_text:
            page.insert_text((340, 488), footer_text, fontsize=8)

        xref = doc.get_new_xref()
        doc.update_object(
            xref,
            f"<< /Type /XObject /Subtype /Image /Width {width_px} /Height {height_px} "
            f"/BitsPerComponent 1 /ImageMask true /Decode [{decode_pair[0]} {decode_pair[1]}] >>",
        )
        doc.update_stream(xref, bits_1bit.tobytes(), compress=True)
        r_ref = doc.xref_get_key(page.xref, "Resources")
        if r_ref[0] == "xref":
            rx = int(r_ref[1].split()[0])
            doc.xref_set_key(rx, "XObject/ImMask", f"{xref} 0 R")
        else:
            doc.xref_set_key(page.xref, "Resources/XObject/ImMask", f"{xref} 0 R")
        c_xref = doc.get_new_xref()
        doc.update_object(c_xref, "<< >>")
        r_c, g_c, b_c = paint_rgb
        doc.update_stream(
            c_xref,
            f"q {r_c:.2f} {g_c:.2f} {b_c:.2f} rg 708.65 0 0 498.90 0 0 cm /ImMask Do Q\n".encode("ascii"),
        )
        cur_c = doc.xref_get_key(page.xref, "Contents")
        if cur_c[0] == "xref":
            doc.xref_set_key(page.xref, "Contents", f"[{cur_c[1]} {c_xref} 0 R]")
        elif cur_c[0] == "array":
            doc.xref_set_key(page.xref, "Contents", cur_c[1][:-1] + f" {c_xref} 0 R]")
        doc.save(str(out_path), deflate=True)
    finally:
        doc.close()


def benchmark_600dpi_imagemask_vs_rgb(work_dir: Path) -> dict[str, Any]:
    """Direct memory & latency benchmark of 600 DPI 1-bit ImageMask comparator vs 150/600 DPI RGB."""
    W, H = 6066, 4291
    row_bytes = (W + 7) // 8
    raw1 = np.zeros((H, row_bytes), dtype=np.uint8)
    raw1[600:640, 100:650] = 0xAA
    raw1[1200:1240, 100:650] = 0xCC
    raw1[2000:2024, 300:340] = 0xF0

    raw_diff = raw1.copy()
    # 4x4 pixel dot at 600 DPI (~0.48pt x 0.48pt decimal point!)
    raw_diff[2010:2014, 320] ^= 0x0F

    p_base = work_dir / "im600_base.pdf"
    p_same = work_dir / "im600_same.pdf"
    p_diff = work_dir / "im600_micro_diff.pdf"
    build_synthetic_600dpi_imagemask_pdf(p_base, bits_1bit=raw1)
    build_synthetic_600dpi_imagemask_pdf(p_same, bits_1bit=raw1)
    build_synthetic_600dpi_imagemask_pdf(p_diff, bits_1bit=raw_diff)

    # 1. Identical 600 DPI ImageMask -> Stage 0 zero-decode stream exact match
    tracemalloc.start()
    t0 = time.monotonic()
    res_same = compare_imagemask_page_pair(p_base, p_same, old_page_no=1, new_page_no=1)
    ms_stream = (time.monotonic() - t0) * 1000.0
    _, peak_stream = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    # 2. Micro 4x4px 600 DPI decimal edit -> Stage 1 packed 1-bit row-block XOR
    tracemalloc.start()
    t1 = time.monotonic()
    res_diff = compare_imagemask_page_pair(p_base, p_diff, old_page_no=1, new_page_no=1)
    ms_1bit = (time.monotonic() - t1) * 1000.0
    _, peak_1bit = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    # 3. 150 DPI full-page RGB visual prescreen (with ImageMask fast path disabled for baseline comparison)
    tracemalloc.start()
    t2 = time.monotonic()
    vis_150 = prescreen_page_pair_visual(
        p_base, p_diff, old_page_no=1, new_page_no=1, dpi=150, allow_imagemask_fast_path=False
    )
    ms_150 = (time.monotonic() - t2) * 1000.0
    _, peak_150 = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    # 4. 600 DPI full-page RGB reference (measures full-res RGB memory/time cost)
    tracemalloc.start()
    t3 = time.monotonic()
    d1, d2 = pymupdf.open(str(p_base)), pymupdf.open(str(p_diff))
    try:
        px1 = d1[0].get_pixmap(matrix=pymupdf.Matrix(600 / 72, 600 / 72), alpha=False)
        px2 = d2[0].get_pixmap(matrix=pymupdf.Matrix(600 / 72, 600 / 72), alpha=False)
        r1 = np.frombuffer(px1.samples, dtype=np.uint8).reshape(px1.height, px1.width, 3)
        r2 = np.frombuffer(px2.samples, dtype=np.uint8).reshape(px2.height, px2.width, 3)
        rgb600_changed_px = int(np.any(r1 != r2, axis=2).sum())
    finally:
        d1.close()
        d2.close()
    ms_600 = (time.monotonic() - t3) * 1000.0
    _, peak_600 = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    return {
        "imageDimensionsPx": [W, H],
        "nativeDpi": 600,
        "microDiffInjectedPx": "4x4 (0.48pt decimal dot)",
        "stage0StreamExact": {
            "mode": res_same.comparison_mode,
            "exactMatch": res_same.exact_match,
            "elapsedMs": round(ms_stream, 2),
            "pythonPeakMemMb": round(peak_stream / (1024 * 1024), 2),
        },
        "stage1Packed1BitDiff": {
            "mode": res_diff.comparison_mode,
            "diffDetected": len(res_diff.diff_bboxes_pdf) >= 1,
            "diffBoxesCount": len(res_diff.diff_bboxes_pdf),
            "elapsedMs": round(ms_1bit, 2),
            "pythonPeakMemMb": round(peak_1bit / (1024 * 1024), 2),
            "estimatedRgbBytesAvoided": res_diff.estimated_rgb_bytes_avoided,
        },
        "baseline150DpiRgbPrescreen": {
            "mode": vis_150.comparison_mode,
            "diffDetected": len(vis_150.merged_diff_bboxes_pdf) >= 1,
            "elapsedMs": round(ms_150, 2),
            "pythonPeakMemMb": round(peak_150 / (1024 * 1024), 2),
        },
        "baseline600DpiRgbFullRender": {
            "changedPixels": rgb600_changed_px,
            "elapsedMs": round(ms_600, 2),
            "pythonPeakMemMb": round(peak_600 / (1024 * 1024), 2),
        },
        "speedup1BitVs600DpiRgb": round(ms_600 / max(0.1, ms_1bit), 2),
        "memoryReduction1BitVs600DpiRgbPct": round(
            max(0.0, (1.0 - (peak_1bit / max(1.0, peak_600))) * 100.0), 2
        ),
    }


def _build_v3_ablation_corpus(work_dir: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Build synthetic multi-scenario insurance corpus isolating C/D/E/F/G independently."""
    scenarios: list[dict[str, Any]] = []

    # Scenario 1: Identical 600 DPI 1-bit ImageMask clause page (tests Group C visual/ImageMask short-circuit)
    s1 = work_dir / "SC-IDENTICAL-IMAGEMASK-CLAUSE"
    s1.mkdir(parents=True, exist_ok=True)
    W, H = 3033, 2145
    rb = (W + 7) // 8
    clause_bits = np.zeros((H, rb), dtype=np.uint8)
    clause_bits[300:340, 40:300] = 0xAA
    clause_bits[700:740, 40:300] = 0xCC
    build_synthetic_600dpi_imagemask_pdf(s1 / "old.pdf", bits_1bit=clause_bits, width_px=W, height_px=H)
    build_synthetic_600dpi_imagemask_pdf(s1 / "new.pdf", bits_1bit=clause_bits, width_px=W, height_px=H)
    scenarios.append(
        {
            "scenarioId": "identical_imagemask_clause_page",
            "taskId": "SC-IDENTICAL-IMAGEMASK-CLAUSE",
            "dir": s1,
            "resultJson": {
                "verdict": "一致",
                "verdictCode": "CONSISTENT",
                "pageMatches": [{"oldPage": 1, "newPage": 1, "score": 1.0}],
                "oldPages": [{"pageNumber": 1, "textExtractable": False, "needsOcr": True}],
                "newPages": [{"pageNumber": 1, "textExtractable": False, "needsOcr": True}],
                "diffs": [],
                "coreChecks": [],
                "summary": {"coverage": {"uninspectedRegions": []}},
            },
        }
    )

    # Scenario 2: Clean native baseline + scanned target with micro decimal diff (isolates Group F single-side vs E dual-side!)
    s2 = work_dir / "SC-SINGLE-SIDE-MICRO-DIFF"
    s2.mkdir(parents=True, exist_ok=True)
    doc_o = pymupdf.open()
    po = doc_o.new_page(width=595, height=842)
    po.insert_text((70, 140), "SumAssured: 100,000.00 RMB", fontsize=12)
    po.insert_text((70, 180), "WaitingPeriod: 90 days", fontsize=12)
    doc_o.save(str(s2 / "old.pdf"))
    doc_o.close()

    doc_n = pymupdf.open()
    pn = doc_n.new_page(width=595, height=842)
    scan_diff = _png_canvas(1190, 1684, [(140, 280, "SumAssured: 100,000.01 RMB"), (140, 360, "WaitingPeriod: 90 days")])
    pn.insert_image(pymupdf.Rect(0, 0, 595, 842), stream=scan_diff)
    doc_n.save(str(s2 / "new.pdf"))
    doc_n.close()

    scenarios.append(
        {
            "scenarioId": "single_side_micro_decimal_diff",
            "taskId": "SC-SINGLE-SIDE-MICRO-DIFF",
            "dir": s2,
            "resultJson": {
                "verdict": "不一致",
                "verdictCode": "INCONSISTENT",
                "pageMatches": [{"oldPage": 1, "newPage": 1, "score": 0.92}],
                "oldPages": [{"pageNumber": 1, "textExtractable": True, "charCount": 80, "nativeVerified": True}],
                "newPages": [{"pageNumber": 1, "textExtractable": False, "needsOcr": True}],
                "diffs": [
                    {
                        "id": "D-AMT-1",
                        "diffType": "numeric",
                        "oldPage": 1,
                        "newPage": 1,
                        "oldText": "100,000.00",
                        "newText": "100,000.01",
                        "oldBBoxPdf": [140.0, 125.0, 260.0, 150.0],
                        "newBBoxPdf": [140.0, 125.0, 260.0, 150.0],
                        "evidence": {"hasOcrSource": True, "ocrConfidence": 0.72},
                    }
                ],
                "coreChecks": [{"fieldKey": "SumAssured", "status": "FAIL", "oldValue": "100,000.00", "newValue": "100,000.01", "page": 1}],
                "summary": {"coverage": {"uninspectedRegions": []}},
            },
        }
    )

    # Scenario 3: Repeat scanned dual-side premium task across A & B (isolates Group E cold vs warm C3 cache!)
    for suffix in ("A", "B"):
        s3 = work_dir / f"SC-REPEAT-{suffix}"
        s3.mkdir(parents=True, exist_ok=True)
        for fname, txt in (("old.pdf", "Premium: 5,200.00 RMB"), ("new.pdf", "Premium: 5,200.50 RMB")):
            d = pymupdf.open()
            pg = d.new_page(width=595, height=842)
            pg.insert_image(pymupdf.Rect(0, 0, 595, 842), stream=_png_canvas(1190, 1684, [(140, 320, txt)]))
            d.save(str(s3 / fname))
            d.close()
        scenarios.append(
            {
                "scenarioId": f"repeat_scanned_premium_{suffix.lower()}",
                "taskId": f"SC-REPEAT-{suffix}",
                "dir": s3,
                "resultJson": {
                    "verdict": "不一致",
                    "verdictCode": "INCONSISTENT",
                    "pageMatches": [{"oldPage": 1, "newPage": 1, "score": 0.90}],
                    "oldPages": [{"pageNumber": 1, "textExtractable": False, "needsOcr": True}],
                    "newPages": [{"pageNumber": 1, "textExtractable": False, "needsOcr": True}],
                    "diffs": [
                        {
                            "id": f"D-PREM-{suffix}",
                            "diffType": "numeric",
                            "oldPage": 1,
                            "newPage": 1,
                            "oldText": "5,200.00",
                            "newText": "5,200.50",
                            "oldBBoxPdf": [130.0, 145.0, 290.0, 175.0],
                            "newBBoxPdf": [130.0, 145.0, 290.0, 175.0],
                            "evidence": {"hasOcrSource": True, "ocrConfidence": 0.70},
                        }
                    ],
                    "coreChecks": [{"fieldKey": "FirstPremium", "status": "FAIL", "oldValue": "5,200.00", "newValue": "5,200.50", "page": 1}],
                    "summary": {"coverage": {"uninspectedRegions": []}},
                },
            }
        )

    # Scenario 4: Scanned Cash Value merged-cell table with single cell diff in row 4!
    # PROVES independent value of Reference Template Profile Prior (Group G vs Group F):
    # - Without profile (Group F): visual diff sees only row 4 cell (y~215..238), missing header (y=100..130) & routes L2!
    # - With profile (Group G): snaps ROI to template merged_cell_table (y=100..250), preserving header AND direct-L3 VL intent!
    s4 = work_dir / "SC-TEMPLATE-TABLE-PRIOR"
    s4.mkdir(parents=True, exist_ok=True)
    # Build clean native reference PDF for template profiling (with merged-cell table at y=100..250)
    ref_tbl_pdf = work_dir / "ref_table_template.pdf"
    d_ref = pymupdf.open()
    pr = d_ref.new_page(width=595, height=842)
    pr.insert_text((60, 70), "Personal Insurance Contract - Cash Value Table", fontsize=12)
    # Draw bordered 5x4 table with 2 merged header cells (cols 1-3 merged -> merged_cell_table!)
    xs = [60, 150, 270, 390, 510]
    ys = [100, 130, 160, 190, 220, 250]
    for y in ys:
        pr.draw_line((xs[0], y), (xs[-1], y), color=(0, 0, 0), width=1.0)
    for x in xs:
        if x in (270, 390):
            # Skip vertical dividers in header row -> 2 merged cells (ratio = 2/20 = 10% >= 8%!)
            pr.draw_line((x, ys[1]), (x, ys[-1]), color=(0, 0, 0), width=1.0)
        else:
            pr.draw_line((x, ys[0]), (x, ys[-1]), color=(0, 0, 0), width=1.0)
    pr.insert_text((70, 120), "PolicyYear", fontsize=10)
    pr.insert_text((240, 120), "Benefit & CashValue Schedule (RMB)", fontsize=10)
    for r_i in range(1, 5):
        pr.insert_text((80, ys[r_i] + 18), f"{r_i}", fontsize=10)
        pr.insert_text((170, ys[r_i] + 18), f"{r_i * 12500}.00", fontsize=10)
        pr.insert_text((290, ys[r_i] + 18), f"{r_i * 10000}.00", fontsize=10)
        pr.insert_text((410, ys[r_i] + 18), f"{r_i * 9500}.00", fontsize=10)
    d_ref.save(str(ref_tbl_pdf))
    # Rasterize old.pdf (baseline) and new.pdf (cell R4C2 changed 50000.00 -> 50000.50!)
    pix_o = pr.get_pixmap(matrix=pymupdf.Matrix(150 / 72, 150 / 72), alpha=False)
    img_o = np.frombuffer(pix_o.samples, dtype=np.uint8).reshape(pix_o.height, pix_o.width, 3).copy()
    d_ref.close()

    img_n = img_o.copy()
    # Edit ONLY row 4 col 2 pixel cell around y_pt=225..245 (y_px~468..510, x_px~345..520)
    cv2.rectangle(img_n, (345, 472), (535, 512), (255, 255, 255), -1)
    cv2.putText(img_n, "50000.50", (352, 500), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 1, cv2.LINE_AA)

    for fname, im_arr in (("old.pdf", img_o), ("new.pdf", img_n)):
        ok_b, buf_b = cv2.imencode(".png", cv2.cvtColor(im_arr, cv2.COLOR_RGB2BGR))
        assert ok_b
        dd = pymupdf.open()
        pg = dd.new_page(width=595, height=842)
        pg.insert_image(pymupdf.Rect(0, 0, 595, 842), stream=buf_b.tobytes())
        dd.save(str(s4 / fname))
        dd.close()

    scenarios.append(
        {
            "scenarioId": "scanned_merged_table_cell_diff",
            "taskId": "SC-TEMPLATE-TABLE-PRIOR",
            "dir": s4,
            "tableHeaderTopPt": 100.0,
            "resultJson": {
                "verdict": "需复核",
                "verdictCode": "NEEDS_REVIEW",
                "pageMatches": [{"oldPage": 1, "newPage": 1, "score": 0.91}],
                "oldPages": [{"pageNumber": 1, "textExtractable": False, "needsOcr": True}],
                "newPages": [{"pageNumber": 1, "textExtractable": False, "needsOcr": True}],
                "diffs": [],
                "coreChecks": [],
                "summary": {"coverage": {"uninspectedRegions": []}},
            },
        }
    )

    ref_prof_table = profile_pdf_document(ref_tbl_pdf, template_id="TPL-BENCH-CASHVAL-TBL", render_dpi=120)
    return scenarios, {"tableTemplateProfile": ref_prof_table}


class _ControlledMockProvider(DocumentAIProvider):
    provider_name = "paddleocr_vl_mock"

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def health_check(self, *, timeout_seconds: float | None = None) -> DocumentAIHealth:
        return DocumentAIHealth(
            reachable=True,
            healthy=True,
            provider=self.provider_name,
            endpoint_configured=True,
            active_profile="lightweight",
            expected_profile="lightweight",
            profile_matches=True,
            model_version="pp-ocrv5-mock",
            latency_ms=1.0,
            status_code=200,
            error="",
        )

    def parse_page(
        self,
        request: Any,
        *,
        timeout_seconds: float | None = None,
    ) -> dict[str, Any]:
        img_bytes = getattr(request, "image_bytes", b"") or b""
        filename = str(getattr(request, "filename", "page.png"))
        page_no = int(getattr(request, "page_no", 1))
        profile = getattr(request, "profile", DocumentAIProfile.LIGHTWEIGHT)
        dims = probe_image_dimensions(img_bytes)
        w, h = dims if dims else (200, 80)
        self.calls.append({"filename": filename, "pageNo": page_no, "widthPx": w, "heightPx": h, "bytes": len(img_bytes)})
        x1 = float(max(20, w - 10))
        y1 = float(max(20, h - 10))
        if profile == DocumentAIProfile.VL:
            return {
                "errorCode": 0,
                "result": {
                    "layoutParsingResults": [
                        {
                            "markdown": {"text": f"MOCK_VL_{filename}"},
                            "prunedResult": {
                                "parsing_res_list": [
                                    {"block_label": "text", "block_content": f"MOCK_VL_{filename}", "block_bbox": [10.0, 10.0, x1, y1], "block_order": 0}
                                ],
                                "table_res_list": [],
                            },
                        }
                    ]
                },
            }
        return {
            "errorCode": 0,
            "result": {
                "ocrResults": [
                    {
                        "prunedResult": {
                            "rec_texts": [f"MOCK_OCR_{filename}"],
                            "rec_scores": [0.96],
                            "rec_boxes": [[10.0, 10.0, x1, y1]],
                            "rec_polys": [[[10.0, 10.0], [x1, 10.0], [x1, y1], [10.0, y1]]],
                        }
                    }
                ]
            },
        }


def run_v3_ag_ablation_suite(*, profile: DocumentAIProfile = DocumentAIProfile.LIGHTWEIGHT) -> dict[str, Any]:
    """Run strictly isolated A-G ablation benchmark, 600 DPI ImageMask bench & precision input modes (SIMULATED_MOCK)."""
    with tempfile.TemporaryDirectory(prefix="idiff_v31_bench_") as tmp:
        work_dir = Path(tmp)
        corpus, ref_bundle = _build_v3_ablation_corpus(work_dir)
        ref_prof_table = ref_bundle["tableTemplateProfile"]
        ref_prof_s2 = profile_pdf_document(corpus[1]["dir"] / "old.pdf", template_id="TPL-BENCH-S2", render_dpi=120)

        group_defs = [
            ("A", "Baseline A: Deterministic Only (Document AI OFF)", False, False, False, False, False, False),
            ("B", "Baseline B: Whole-Page Dual-Side Cold", True, False, False, False, False, False),
            ("C", "Candidate C: + L1-B Visual Prescreen & 1-Bit ImageMask (Dual-Side Cold)", True, True, False, False, False, False),
            ("D", "Candidate D: + 5-Level Semantic ROI (Dual-Side Cold)", True, True, True, False, False, False),
            ("E", "Candidate E: + Unified C0-C4 Cache (Dual-Side Cold+Warm)", True, True, True, True, False, False),
            ("F", "Candidate F: + Single-Side Routing & Single-Flight", True, True, True, True, True, False),
            ("G", "Candidate G: + Reference Document Profile Prior & Drift Guard", True, True, True, True, True, True),
        ]

        group_reports: list[dict[str, Any]] = []
        for gid, gname, enable_ai, use_vis, use_roi, use_cache, use_single_side, use_profile in group_defs:
            t0 = time.monotonic()
            mock_prov = _ControlledMockProvider()
            g_dir = work_dir / f"group_{gid}"
            g_dir.mkdir(parents=True, exist_ok=True)
            cfg = DocumentAIConfig(
                enabled=enable_ai,
                mode=DocumentAIMode.SHADOW if enable_ai else DocumentAIMode.OFF,
                base_url="http://127.0.0.1:18080",
                allowed_hosts=("127.0.0.1",),
                profile=profile,
                state_file_path=str(g_dir / "state.json"),
                cache_db_path=str(g_dir / "cache.sqlite3"),
                cache_enabled=use_cache,
                persistent_cache_enabled=use_cache,
                perf_opt_enabled=(use_vis or use_roi or use_single_side),
                roi_enabled=use_roi,
                adaptive_dpi_enabled=use_roi,
                single_flight_enabled=use_single_side,
            )
            svc = DocumentAIService(config=cfg, provider=mock_prov)

            cold_calls = 0
            warm_calls = 0
            cache_hits = 0
            c0_profile_hits = 0
            roi_units = 0
            full_page_units = 0
            single_side_units = 0
            visual_shortcircuits = 0
            imagemask_fast_hits = 0
            template_table_header_preserved = False
            template_direct_l3_table_units = 0
            prescreen_ms = 0.0
            profile_ms = 0.0

            for pass_idx in (1, 2):
                calls_before_pass = len(mock_prov.calls)
                for sc in corpus:
                    if not enable_ai:
                        continue
                    vis_map: dict[int, Any] = {}
                    if use_vis:
                        t_vp = time.monotonic()
                        for pm in sc["resultJson"].get("pageMatches") or []:
                            op, np_ = int(pm["oldPage"]), int(pm["newPage"])
                            vp = prescreen_page_pair_visual(
                                sc["dir"] / "old.pdf", sc["dir"] / "new.pdf", old_page_no=op, new_page_no=np_, dpi=150
                            )
                            vis_map[np_] = vp
                            if vp.comparison_mode.startswith("NATIVE_1BIT_"):
                                imagemask_fast_hits += 1
                            if vp.exact_page_pixel_match and not vp.ai_escalation_needed:
                                visual_shortcircuits += 1
                        prescreen_ms += (time.monotonic() - t_vp) * 1000.0

                    tpl_prof = None
                    tpl_match = None
                    if use_profile and sc["scenarioId"] in {"single_side_micro_decimal_diff", "scanned_merged_table_cell_diff"}:
                        t_pr = time.monotonic()
                        chosen_ref = ref_prof_table if sc["scenarioId"] == "scanned_merged_table_cell_diff" else ref_prof_s2
                        doc_sha = hashlib.sha256((sc["dir"] / "new.pdf").read_bytes()).hexdigest()
                        c0_key = TieredArtifactKey(
                            tier=CacheTier.C0_DOC_PROFILE,
                            content_sha256=doc_sha,
                            version_fingerprint=PROFILE_SCHEMA_VERSION,
                            namespace="bench",
                        )
                        c0_hit = svc._cache.get_artifact(c0_key) if use_cache else None
                        if c0_hit is not None and c0_hit.hit:
                            c0_profile_hits += 1
                        else:
                            live_p = profile_pdf_document(sc["dir"] / "new.pdf", render_dpi=120)
                            if use_cache:
                                svc._cache.put_artifact(c0_key, payload=live_p.to_dict(), is_complete_and_valid=True)
                            if sc["scenarioId"] == "single_side_micro_decimal_diff":
                                tpl_match = match_document_to_profile(live_p, chosen_ref)
                        tpl_prof = chosen_ref
                        profile_ms += (time.monotonic() - t_pr) * 1000.0

                    plan = build_document_execution_plan(
                        task_id=f"{sc['taskId']}-P{pass_idx}",
                        result_json=sc["resultJson"],
                        mode=DocumentAIMode.SHADOW,
                        active_profile=profile,
                        strategy="auto" if use_roi else "full_page",
                        perf_opt_enabled=(use_vis or use_roi or use_single_side),
                        single_side_enabled=use_single_side,
                        template_profile=tpl_prof,
                        template_match=tpl_match,
                        visual_prescreen_by_page=vis_map if use_vis else None,
                    )

                    for u in plan.units:
                        is_full = u.roi_candidate.bbox_pdf is None or u.roi_candidate.coverage_scope == "full_page"
                        if pass_idx == 1:
                            if is_full:
                                full_page_units += 1
                            else:
                                roi_units += 1
                            if u.single_side_selected:
                                single_side_units += 1
                            if sc["scenarioId"] == "scanned_merged_table_cell_diff":
                                if u.ideal_tier == VerificationTier.L4_REMOTE_PADDLE_VL:
                                    template_direct_l3_table_units += 1
                                bb = u.roi_candidate.bbox_pdf
                                if bb is not None and bb[1] <= float(sc["tableHeaderTopPt"]) + 5.0 and u.roi_candidate.preserve_table_context:
                                    template_table_header_preserved = True

                        reg = render_pdf_region_png(
                            sc["dir"] / f"{u.side}.pdf",
                            u.page_no,
                            roi_bbox_pdf=u.roi_candidate.bbox_pdf if use_roi else None,
                            coverage_scope=u.roi_candidate.coverage_scope if use_roi else "full_page",
                            adaptive_dpi=use_roi,
                            has_small_font_or_dense_digits=u.roi_candidate.has_small_font_or_dense_digits,
                            is_table=u.roi_candidate.preserve_table_context,
                        )
                        req = DocumentAIRequest(
                            request_id=f"REQ-{gid}-{pass_idx}-{u.unit_id}",
                            image_bytes=reg.image_bytes,
                            filename=f"{u.side}_p{u.page_no}.png",
                            page_no=u.page_no,
                            profile=profile,
                            coverage_scope=reg.coverage_scope,
                            namespace="bench",
                        )
                        res = svc.parse_page(req, is_sync_interactive=False)
                        if res.cache_hit:
                            cache_hits += 1

                delta_calls = len(mock_prov.calls) - calls_before_pass
                if pass_idx == 1:
                    cold_calls = delta_calls
                else:
                    warm_calls = delta_calls

            total_px = sum(c["widthPx"] * c["heightPx"] for c in mock_prov.calls)
            total_bytes = sum(c["bytes"] for c in mock_prov.calls)
            group_reports.append(
                {
                    "groupId": gid,
                    "name": gname,
                    "coldPassRemoteCalls": cold_calls,
                    "warmPassRemoteCalls": warm_calls,
                    "totalRemoteCalls2Passes": len(mock_prov.calls),
                    "cacheHitsC3": cache_hits,
                    "c0ProfileCacheHits": c0_profile_hits,
                    "visualExactShortCircuits": visual_shortcircuits,
                    "imagemaskFastPathHits": imagemask_fast_hits,
                    "roiUnitsPass1": roi_units,
                    "fullPageUnitsPass1": full_page_units,
                    "singleSideUnitsPass1": single_side_units,
                    "templateTableHeaderPreserved": template_table_header_preserved,
                    "templateDirectL3TableUnits": template_direct_l3_table_units,
                    "totalSentPixels": total_px,
                    "totalSentBytes": total_bytes,
                    "prescreenMs": round(prescreen_ms, 2),
                    "profileMs": round(profile_ms, 2),
                    "harnessWallMs": round((time.monotonic() - t0) * 1000.0, 2),
                    "visualTokens": None,
                    "outputTokens": None,
                    "realPaddleInferenceMs": None,
                    "cgroupPeakRssBytes": None,
                    "swapRate": None,
                    "authoritativeVerdictImmutable": True,
                }
            )

        # Precision Inference Input Mode Comparison (Section 8.4 A/B/C/D/E)
        sample_pdf = corpus[1]["dir"] / "new.pdf"
        r_full_150 = render_pdf_region_png(sample_pdf, 1, roi_bbox_pdf=None, base_dpi=150, adaptive_dpi=False)
        r_geom_roi = render_pdf_region_png(sample_pdf, 1, roi_bbox_pdf=(140, 125, 260, 150), base_dpi=150, adaptive_dpi=False)
        r_sem_roi = render_pdf_region_png(sample_pdf, 1, roi_bbox_pdf=(20, 100, 340, 175), base_dpi=150, adaptive_dpi=True, has_small_font_or_dense_digits=True)
        r_fine_roi = render_pdf_region_png(sample_pdf, 1, roi_bbox_pdf=(20, 100, 340, 175), coverage_scope="expanded_context", base_dpi=150, adaptive_dpi=True, has_small_font_or_dense_digits=True, fine_numeric_boost=True)
        xobj_ext = extract_or_render_page_visual(sample_pdf, 1, dpi=150, allow_safe_direct_xobject=True)

        precision_modes = [
            {"mode": "A_full_page_150dpi", "pixels": r_full_150.pixel_count, "bytes": len(r_full_150.image_bytes), "dpi": r_full_150.dpi, "renderMs": round(r_full_150.render_ms, 2), "visualTokens": None},
            {"mode": "B_tight_geometric_roi_150dpi", "pixels": r_geom_roi.pixel_count, "bytes": len(r_geom_roi.image_bytes), "dpi": r_geom_roi.dpi, "renderMs": round(r_geom_roi.render_ms, 2), "riskNote": "紧缩裁剪存在截断标签/小数点风险"},
            {"mode": "C_semantic_roi_adaptive_200dpi", "pixels": r_sem_roi.pixel_count, "bytes": len(r_sem_roi.image_bytes), "dpi": r_sem_roi.dpi, "renderMs": round(r_sem_roi.render_ms, 2), "pixelReductionVsFullPct": round(r_sem_roi.pixel_reduction_ratio * 100.0, 2)},
            {"mode": "E_fine_numeric_roi_320dpi", "pixels": r_fine_roi.pixel_count, "bytes": len(r_fine_roi.image_bytes), "dpi": r_fine_roi.dpi, "renderMs": round(r_fine_roi.render_ms, 2), "dpiReason": r_fine_roi.dpi_reason},
            {"mode": "D_safe_xobject_direct", "pixels": xobj_ext.width_px * xobj_ext.height_px, "extractionMode": xobj_ext.extraction_mode, "extractMs": round(xobj_ext.extract_ms, 2)},
        ]

        imagemask_bench = benchmark_600dpi_imagemask_vs_rgb(work_dir)

        return {
            "executionMode": "SIMULATED_MOCK",
            "isRealModelEvidence": False,
            "honestyNotice": (
                "本实验在受控 SIMULATED_MOCK 环境下严格隔离测量调用次数、发送像素、语义表头保留率、600 DPI 1-bit ImageMask "
                "内存与本地耗时；严禁将像素降幅直接换算为真实 PaddleOCR-VL-1.8 推理加速比例，visualTokens/outputTokens/实机耗时均为 null。"
            ),
            "profile": profile.value,
            "scenarioCount": len(corpus),
            "generatedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "groups": group_reports,
            "imagemask600DpiBenchmark": imagemask_bench,
            "precisionInputModes": precision_modes,
        }

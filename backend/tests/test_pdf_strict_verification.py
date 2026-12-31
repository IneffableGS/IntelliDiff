"""Dual-Mode PDF Strict Verification Ground Truth & Adversarial Test Suite (Phases 1–6 & 8).

Covers 24+ synthetic zero-PII adversarial PDF pairs verifying BOTH:
- `tolerant` mode (100% backward compatibility with historical cross-print-platform rules)
- `strict` mode (zero silent layout/font/geometry/page-count/raw-format/thumbnail filtering,
  independent extensible DocumentSpecProfile registry, decoupled 600 DPI 1-bit ImageMask
  & high-DPI visible verification with `DOCUMENT_AI_ENABLED=false`).
"""

from __future__ import annotations

import io
import os
from pathlib import Path
import zlib

import numpy as np
from PIL import Image
import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.services.batch_audit import findings_from_checks
from app.services.final_verdict import evaluate_final_verdict
from app.services.pdf_compare.engine import compare_pdf_bytes
from app.services.pdf_compare.strict_policy import (
    DOCUMENT_SPEC_PROFILES,
    build_strategy_fingerprint,
    list_document_spec_profiles,
    resolve_document_spec_profile,
)

# Standard dimensions in PDF points
B5_LANDSCAPE = (708.66, 498.90)  # ISO B5 250x176 mm
A4_PORTRAIT = (595.28, 841.89)   # ISO A4 210x297 mm


def _make_pdf(
    pages_spec: list[dict],
) -> bytes:
    """Create a clean synthetic PDF in memory from declarative page specs."""
    doc = pymupdf.open()
    try:
        for spec in pages_spec:
            w, h = spec.get("size", B5_LANDSCAPE)
            page = doc.new_page(width=w, height=h)
            if spec.get("rotation"):
                page.set_rotation(int(spec["rotation"]))
            if spec.get("cropbox"):
                page.set_cropbox(pymupdf.Rect(*spec["cropbox"]))
            if spec.get("user_unit"):
                doc.xref_set_key(page.xref, "UserUnit", str(float(spec["user_unit"])))
            for txt in spec.get("texts") or []:
                page.insert_text(
                    pymupdf.Point(float(txt["x"]), float(txt["y"])),
                    str(txt["text"]),
                    fontsize=float(txt.get("size", 11.0)),
                    fontname=str(txt.get("font", "helv")),
                    color=tuple(txt.get("color", (0, 0, 0))),
                )
            for line in spec.get("lines") or []:
                page.draw_line(
                    pymupdf.Point(float(line["x0"]), float(line["y0"])),
                    pymupdf.Point(float(line["x1"]), float(line["y1"])),
                    color=tuple(line.get("color", (0, 0, 0))),
                    width=float(line.get("width", 1.0)),
                    dashes=line.get("dashes"),
                )
            for rect in spec.get("rects") or []:
                page.draw_rect(
                    pymupdf.Rect(*rect["bbox"]),
                    color=tuple(rect.get("color", (0, 0, 0))),
                    fill=rect.get("fill"),
                    width=float(rect.get("width", 1.0)),
                )
            for img_spec in spec.get("images") or []:
                page.insert_image(
                    pymupdf.Rect(*img_spec["bbox"]),
                    stream=img_spec["bytes"],
                )
        return doc.tobytes()
    finally:
        doc.close()


def _make_1bit_imagemask_pdf(
    *,
    width_px: int = 1200,
    height_px: int = 848,
    dot_pos: tuple[int, int] | None = None,
    dot_size: int = 4,
    page_size: tuple[float, float] = B5_LANDSCAPE,
) -> bytes:
    """Create a realistic 1-bit `/ImageMask true` FlateDecode PDF page (like 600 DPI clauses)."""
    arr = np.zeros((height_px, width_px), dtype=np.uint8)
    # Draw synthetic text-like horizontal ink strokes
    for row in range(120, 680, 48):
        arr[row : row + 10, 120 : width_px - 120] = 1
    if dot_pos is not None:
        dx, dy = dot_pos
        arr[dy : dy + dot_size, dx : dx + dot_size] = 1

    # Pack 1-bit big-endian (ImageMask: 1 = paint with fill color, 0 = transparent)
    packed = np.packbits(arr, axis=1, bitorder="big").tobytes()
    compressed = zlib.compress(packed)

    doc = pymupdf.open()
    try:
        pw, ph = page_size
        page = doc.new_page(width=pw, height=ph)
        img_xref = doc.get_new_xref()
        doc.update_object(
            img_xref,
            f"<< /Type /XObject /Subtype /Image /Width {width_px} /Height {height_px} "
            f"/BitsPerComponent 1 /ImageMask true /Decode [1 0] /Filter /FlateDecode "
            f"/Length {len(compressed)} >>",
        )
        doc.update_stream(img_xref, compressed, compress=False)
        # Register /XObject /Im1 directly on page Resources
        doc.xref_set_key(page.xref, "Resources", f"<< /XObject << /Im1 {img_xref} 0 R >> >>")
        content = f"q 0 0 0 rg {pw:.2f} 0 0 {ph:.2f} 0 0 cm /Im1 Do Q\n".encode("ascii")
        cont_xref = doc.get_new_xref()
        doc.update_object(cont_xref, f"<< /Length {len(content)} >>")
        doc.update_stream(cont_xref, content)
        doc.xref_set_key(page.xref, "Contents", f"{cont_xref} 0 R")
        return doc.tobytes()
    finally:
        doc.close()


def _make_large_png(width: int = 800, height: int = 800, *, dot: tuple[int, int] | None = None) -> bytes:
    arr = np.full((height, width, 3), 245, dtype=np.uint8)
    arr[40:60, 40:width - 40] = (30, 50, 90)
    arr[200:220, 40:width - 40] = (60, 60, 60)
    if dot is not None:
        dx, dy = dot
        arr[dy : dy + 8, dx : dx + 8] = (210, 4, 45)
    buf = io.BytesIO()
    Image.fromarray(arr, mode="RGB").save(buf, format="PNG")
    return buf.getvalue()


def _compare(old_bytes: bytes, new_bytes: bytes, *, mode: str = "strict", profile: str = "none") -> dict:
    return compare_pdf_bytes(
        old_bytes,
        new_bytes,
        task_id="TEST-STRICT-001",
        old_name="baseline.pdf",
        new_name="target.pdf",
        verification_mode=mode,
        document_profile=profile,
        llm_enabled=False,
    )


# ---------------------------------------------------------------------------
# Phase 1: Dual Strategy & Independent Document Specification Registry
# ---------------------------------------------------------------------------


def test_document_spec_registry_not_hardcoded_to_b5() -> None:
    profiles = {p["profileId"]: p for p in list_document_spec_profiles()}
    assert {"none", "insurance_policy_b5_landscape", "a4_portrait", "a4_landscape", "product_manual", "policy_endorsement"} <= set(profiles)
    b5 = resolve_document_spec_profile("insurance_policy_b5_landscape")
    assert b5.nominal_width_mm == 250.0 and b5.nominal_height_mm == 176.0
    assert b5.expected_orientation == "landscape"
    assert resolve_document_spec_profile("a4_portrait").expected_orientation == "portrait"
    assert resolve_document_spec_profile("none").nominal_width_mm is None

    # Strategy fingerprint strictly isolates tolerant vs strict caches
    fp_tol = build_strategy_fingerprint("tolerant", "none")
    fp_str_none = build_strategy_fingerprint("strict", "none")
    fp_str_b5 = build_strategy_fingerprint("strict", "insurance_policy_b5_landscape")
    assert fp_tol != fp_str_none
    assert fp_str_none != fp_str_b5


def test_strict_identical_b5_policy_passes_and_a4_fails_b5_spec_only() -> None:
    b5_pdf = _make_pdf([{"size": B5_LANDSCAPE, "texts": [{"x": 60, "y": 80, "text": "Policy No: POL-2026-0001"}]}])
    a4_pdf = _make_pdf([{"size": A4_PORTRAIT, "texts": [{"x": 60, "y": 80, "text": "Policy No: POL-2026-0001"}]}])

    res_b5_ok = _compare(b5_pdf, b5_pdf, mode="strict", profile="insurance_policy_b5_landscape")
    assert res_b5_ok["standardVerdict"] == "PASS"
    assert res_b5_ok["verificationMode"] == "strict"
    assert res_b5_ok["documentProfile"] == "insurance_policy_b5_landscape"
    assert res_b5_ok["documentSpecReport"]["compliant"] is True

    # Identical A4 PDFs checked against B5 spec -> MUST emit document_spec_mismatch & FAIL
    res_a4_vs_b5 = _compare(a4_pdf, a4_pdf, mode="strict", profile="insurance_policy_b5_landscape")
    assert res_a4_vs_b5["standardVerdict"] == "FAIL"
    assert res_a4_vs_b5["documentSpecReport"]["compliant"] is False
    assert any((d.get("evidence") or {}).get("subKind") == "document_spec_mismatch" for d in res_a4_vs_b5["diffs"])

    # Same A4 PDFs checked against A4 portrait spec or generic strict ('none') -> PASS
    assert _compare(a4_pdf, a4_pdf, mode="strict", profile="a4_portrait")["standardVerdict"] == "PASS"
    assert _compare(a4_pdf, a4_pdf, mode="strict", profile="none")["standardVerdict"] == "PASS"


def test_strict_spec_violation_does_not_halt_content_inspection() -> None:
    old_a4 = _make_pdf([{"size": A4_PORTRAIT, "texts": [{"x": 60, "y": 80, "text": "Sum Insured: 100,000.00"}]}])
    new_a4 = _make_pdf([{"size": A4_PORTRAIT, "texts": [{"x": 60, "y": 80, "text": "Sum Insured: 200,000.00"}]}])
    res = _compare(old_a4, new_a4, mode="strict", profile="insurance_policy_b5_landscape")
    assert res["standardVerdict"] == "FAIL"
    kinds = {(d.get("evidence") or {}).get("subKind") or (d.get("evidence") or {}).get("kind") for d in res["diffs"]}
    assert "document_spec_mismatch" in kinds
    assert any(d["diffType"] in {"numeric", "text", "business_content"} for d in res["diffs"])


def test_strict_geometry_cropbox_rotation_and_userunit() -> None:
    base = _make_pdf([{"size": B5_LANDSCAPE, "texts": [{"x": 70, "y": 100, "text": "Contract Section 1"}]}])
    rot_pdf = _make_pdf([{"size": B5_LANDSCAPE, "rotation": 90, "texts": [{"x": 70, "y": 100, "text": "Contract Section 1"}]}])
    crop_pdf = _make_pdf([{"size": B5_LANDSCAPE, "cropbox": (10, 10, 690, 480), "texts": [{"x": 70, "y": 100, "text": "Contract Section 1"}]}])
    uu_pdf = _make_pdf([{"size": B5_LANDSCAPE, "user_unit": 1.2, "texts": [{"x": 70, "y": 100, "text": "Contract Section 1"}]}])

    for mutated in (rot_pdf, crop_pdf, uu_pdf):
        res = _compare(base, mutated, mode="strict", profile="none")
        assert res["standardVerdict"] == "FAIL"
        assert res["documentSpecReport"]["geometryMismatchPages"] >= 1
        assert any((d.get("evidence") or {}).get("kind") == "page_geometry" for d in res["diffs"])


# ---------------------------------------------------------------------------
# Phase 2: Page Structure (Zero Tolerance), Position Shifts, Fonts, Raw Format & Footers
# ---------------------------------------------------------------------------


def test_strict_zero_page_count_tolerance_add_delete_and_reorder() -> None:
    p1 = {"size": B5_LANDSCAPE, "texts": [{"x": 60, "y": 80, "text": "Clause Alpha 100001"}]}
    p2 = {"size": B5_LANDSCAPE, "texts": [{"x": 60, "y": 80, "text": "Clause Beta 200002"}]}
    p3 = {"size": B5_LANDSCAPE, "texts": [{"x": 60, "y": 80, "text": "Clause Gamma 300003"}]}

    two_pages = _make_pdf([p1, p2])
    one_page = _make_pdf([p1])
    three_pages = _make_pdf([p1, p2, p3])
    swapped = _make_pdf([p2, p1])

    res_del = _compare(two_pages, one_page, mode="strict")
    assert res_del["standardVerdict"] == "FAIL"
    assert res_del["summary"]["pageCountIntegrity"]["status"] == "shortage"
    assert res_del["summary"]["pageCountIntegrity"]["tolerancePages"] == 0

    res_add = _compare(two_pages, three_pages, mode="strict")
    assert res_add["standardVerdict"] == "FAIL"
    assert res_add["summary"]["pageCountIntegrity"]["status"] == "extra_pages"

    res_swap = _compare(two_pages, swapped, mode="strict")
    assert res_swap["standardVerdict"] == "FAIL"
    assert any((d.get("evidence") or {}).get("kind") == "reordered" for d in res_swap["diffs"])


def test_dual_mode_position_shift_hidden_in_tolerant_caught_in_strict() -> None:
    old_pdf = _make_pdf([{"size": B5_LANDSCAPE, "texts": [{"x": 60, "y": 100, "text": "Policy Term: 20 Years"}]}])
    new_pdf = _make_pdf([{"size": B5_LANDSCAPE, "texts": [{"x": 65, "y": 100, "text": "Policy Term: 20 Years"}]}])

    res_strict = _compare(old_pdf, new_pdf, mode="strict")
    assert res_strict["standardVerdict"] == "FAIL"
    assert any(
        d["diffType"] == "layout" and (d.get("evidence") or {}).get("kind") in {"position", "global_margin_shift"}
        for d in res_strict["diffs"]
    )

    res_tol = _compare(old_pdf, new_pdf, mode="tolerant")
    assert not any(
        d["diffType"] == "layout" and (d.get("evidence") or {}).get("kind") == "position"
        for d in res_tol["diffs"]
    )


def test_dual_mode_font_size_bold_italic_color_caught_in_strict() -> None:
    base = _make_pdf([{"size": B5_LANDSCAPE, "texts": [{"x": 60, "y": 100, "text": "Annual Premium 5000", "font": "helv", "size": 11.0, "color": (0, 0, 0)}]}])
    size_05 = _make_pdf([{"size": B5_LANDSCAPE, "texts": [{"x": 60, "y": 100, "text": "Annual Premium 5000", "font": "helv", "size": 11.5, "color": (0, 0, 0)}]}])
    font_chg = _make_pdf([{"size": B5_LANDSCAPE, "texts": [{"x": 60, "y": 100, "text": "Annual Premium 5000", "font": "tiro", "size": 11.0, "color": (0, 0, 0)}]}])
    italic_chg = _make_pdf([{"size": B5_LANDSCAPE, "texts": [{"x": 60, "y": 100, "text": "Annual Premium 5000", "font": "heit", "size": 11.0, "color": (0, 0, 0)}]}])
    color_chg = _make_pdf([{"size": B5_LANDSCAPE, "texts": [{"x": 60, "y": 100, "text": "Annual Premium 5000", "font": "helv", "size": 11.0, "color": (0.82, 0.02, 0.18)}]}])

    for mutated in (size_05, font_chg, italic_chg, color_chg):
        res_s = _compare(base, mutated, mode="strict")
        assert res_s["standardVerdict"] == "FAIL"
        assert any(d["diffType"] in {"technical", "graphic"} for d in res_s["diffs"])

    # Tolerant mode keeps hiding pure 0.5pt font size / family style change from technical diffs
    res_t_size = _compare(base, size_05, mode="tolerant")
    assert not any(d["diffType"] == "technical" and (d.get("evidence") or {}).get("kind") == "font" for d in res_t_size["diffs"])


def test_strict_vector_underline_and_strikethrough_detection() -> None:
    base = _make_pdf([{"size": B5_LANDSCAPE, "texts": [{"x": 60, "y": 120, "text": "Important Exclusion Clause", "size": 12.0}]}])
    with_underline = _make_pdf([{
        "size": B5_LANDSCAPE,
        "texts": [{"x": 60, "y": 120, "text": "Important Exclusion Clause", "size": 12.0}],
        "lines": [{"x0": 60, "y0": 122.0, "x1": 205, "y1": 122.0, "width": 0.8}],
    }])
    with_strike = _make_pdf([{
        "size": B5_LANDSCAPE,
        "texts": [{"x": 60, "y": 120, "text": "Important Exclusion Clause", "size": 12.0}],
        "lines": [{"x0": 60, "y0": 115.5, "x1": 205, "y1": 115.5, "width": 0.8}],
    }])

    res_u = _compare(base, with_underline, mode="strict")
    assert res_u["standardVerdict"] == "FAIL"
    assert any((d.get("evidence") or {}).get("subKind") == "underline" for d in res_u["diffs"])

    res_st = _compare(base, with_strike, mode="strict")
    assert res_st["standardVerdict"] == "FAIL"
    assert any((d.get("evidence") or {}).get("subKind") == "strikethrough" for d in res_st["diffs"])


def test_strict_layout_leading_indent_and_raw_formatting_and_footer() -> None:
    # Leading / vertical line gap change
    old_lead = _make_pdf([{
        "size": B5_LANDSCAPE,
        "texts": [
            {"x": 60, "y": 100, "text": "Line One Clause Content"},
            {"x": 60, "y": 116, "text": "Line Two Clause Content"},
        ],
    }])
    new_lead = _make_pdf([{
        "size": B5_LANDSCAPE,
        "texts": [
            {"x": 60, "y": 100, "text": "Line One Clause Content"},
            {"x": 60, "y": 126, "text": "Line Two Clause Content"},
        ],
    }])
    res_lead = _compare(old_lead, new_lead, mode="strict")
    assert res_lead["standardVerdict"] == "FAIL"
    assert any(d["diffType"] == "layout" for d in res_lead["diffs"])

    # Raw formatting & punctuation difference (normalized identical)
    old_fmt = _make_pdf([{"size": B5_LANDSCAPE, "texts": [{"x": 60, "y": 100, "text": "Amount: 100,000.00"}]}])
    new_fmt = _make_pdf([{"size": B5_LANDSCAPE, "texts": [{"x": 60, "y": 100, "text": "Amount:  100,000.00"}]}])
    res_fmt = _compare(old_fmt, new_fmt, mode="strict")
    assert res_fmt["standardVerdict"] == "FAIL"
    assert any((d.get("evidence") or {}).get("kind") in {"whitespace", "formatting"} or d["diffType"] == "graphic" for d in res_fmt["diffs"])

    # Fixed page-number footer change MUST fail in strict mode
    old_ftr = _make_pdf([{
        "size": B5_LANDSCAPE,
        "texts": [
            {"x": 60, "y": 100, "text": "Body Contract Clause"},
            {"x": 320, "y": 480, "text": "Page 1 / 48", "size": 9.0},
        ],
    }])
    new_ftr = _make_pdf([{
        "size": B5_LANDSCAPE,
        "texts": [
            {"x": 60, "y": 100, "text": "Body Contract Clause"},
            {"x": 320, "y": 480, "text": "Page 2 / 48", "size": 9.0},
        ],
    }])
    res_ftr = _compare(old_ftr, new_ftr, mode="strict")
    assert res_ftr["standardVerdict"] == "FAIL"


# ---------------------------------------------------------------------------
# Phase 3: Decoupled 600 DPI 1-bit ImageMask & Large Raster Exact Pixel Verification
# ---------------------------------------------------------------------------


def test_strict_imagemask_600dpi_decoupled_from_document_ai_off(monkeypatch) -> None:
    monkeypatch.setenv("DOCUMENT_AI_ENABLED", "false")
    monkeypatch.setenv("DOCUMENT_AI_MODE", "off")

    im_base = _make_1bit_imagemask_pdf(dot_pos=None)
    im_same = _make_1bit_imagemask_pdf(dot_pos=None)
    im_dot = _make_1bit_imagemask_pdf(dot_pos=(420, 310), dot_size=4)

    # Identical (different PDF bytes if re-saved or same -> test Stage 1 micro dot!)
    res_same = _compare(im_base, im_same, mode="strict")
    assert res_same["standardVerdict"] == "PASS"

    # Tiny 4x4 px decimal-point ink dot inside 1200x848 1-bit ImageMask MUST be caught!
    res_dot = _compare(im_base, im_dot, mode="strict")
    assert res_dot["standardVerdict"] == "FAIL"
    tel = res_dot.get("visualPrecisionTelemetry") or {}
    assert tel.get("aiDependency") == "none_pure_deterministic"
    assert tel.get("imageMaskHits", 0) >= 1
    assert any(
        d.get("method") == "strict-imagemask-600dpi"
        and (d.get("evidence") or {}).get("resolutionTier") == "V3_IMAGEMASK_NATIVE"
        and d.get("oldBBoxPdf") is not None
        for d in res_dot["diffs"]
    )


def test_strict_large_embedded_image_rejects_thumbnail_shortcut() -> None:
    img_a = _make_large_png(800, 800, dot=None)
    img_b = _make_large_png(800, 800, dot=(410, 410))
    pdf_a = _make_pdf([{"size": B5_LANDSCAPE, "images": [{"bbox": (60, 40, 420, 400), "bytes": img_a}]}])
    pdf_b = _make_pdf([{"size": B5_LANDSCAPE, "images": [{"bbox": (60, 40, 420, 400), "bytes": img_b}]}])

    res = _compare(pdf_a, pdf_b, mode="strict")
    assert res["standardVerdict"] == "FAIL"
    assert any(
        d.get("diffType") == "graphic"
        and (d.get("evidence") or {}).get("strictMode") is True
        for d in res["diffs"]
    )
    # Verify honest DPI telemetry is attached to visualPages
    vp = res["visualPages"][0]
    assert vp["dpiTelemetry"]["lowResSufficientForFinal"] is False
    assert vp["dpiTelemetry"]["actualRenderDpi"] >= 150


# ---------------------------------------------------------------------------
# Phase 5–6: Final Verdict, Batch Audit & API Propagation
# ---------------------------------------------------------------------------


def test_final_verdict_and_batch_audit_preserve_strict_layout_diffs() -> None:
    strict_layout_diff = {
        "id": "DIFF-0001",
        "diffType": "layout",
        "risk": "medium",
        "confidence": 0.95,
        "needsReview": True,
        "oldPage": 1,
        "newPage": 1,
        "oldText": "Policy Clause A",
        "newText": "Policy Clause A",
        "method": "pymupdf-text-block",
        "evidence": {"kind": "position", "dx": 4.2, "dy": 0.0, "strictMode": True},
    }
    tol_layout_diff = {**strict_layout_diff, "evidence": {"kind": "position", "dx": 4.2, "dy": 0.0}}

    # Strict verdict MUST NOT drop strict layout diff
    v_strict = evaluate_final_verdict(
        compare_result={"verificationMode": "strict", "diffs": [strict_layout_diff]},
        compare_diffs=[strict_layout_diff],
        engine_verdict="FAIL",
    )
    assert v_strict["documentVerdict"] == "FAIL"
    assert v_strict["finalVerdict"] == "FAIL"

    # Batch findings MUST preserve strict layout diff when strict_mode=True, and skip in tolerant mode
    strict_findings = findings_from_checks([], [strict_layout_diff], strict_mode=True)
    assert len(strict_findings) == 1
    assert strict_findings[0]["severity"] in {"major", "blocker"}

    tol_findings = findings_from_checks([], [tol_layout_diff], strict_mode=False)
    assert len(tol_findings) == 0


def test_api_manual_pdf_and_unified_compare_propagate_strict_mode(tmp_path: Path) -> None:
    old_pdf = _make_pdf([{"size": B5_LANDSCAPE, "texts": [{"x": 60, "y": 100, "text": "Contract A 1000"}]}])
    new_pdf = _make_pdf([{"size": B5_LANDSCAPE, "texts": [{"x": 66, "y": 100, "text": "Contract A 1000"}]}])

    settings = Settings(
        database_url=f"sqlite+pysqlite:///{(tmp_path / 'strict_api.db').as_posix()}",
        pdf_compare_dir=str(tmp_path / "pdf_compare"),
        rbac_enabled=False,
        csrf_enabled=False,
        compare_use_subprocess=False,
    )
    app = create_app(settings=settings)
    with TestClient(app) as client:
        # 1. Direct PDF compare API with strict mode + ISO B5 profile
        r_pdf = client.post(
            "/api/v1/pdf-compare/tasks",
            files={
                "old_pdf": ("base.pdf", old_pdf, "application/pdf"),
                "new_pdf": ("target.pdf", new_pdf, "application/pdf"),
            },
            data={
                "documentType": "policy_contract",
                "verificationMode": "strict",
                "documentProfile": "insurance_policy_b5_landscape",
                "llmEnabled": "false",
            },
        )
        assert r_pdf.status_code == 201, r_pdf.text
        task_pdf = r_pdf.json()["data"]["task"]
        assert task_pdf["verificationMode"] == "strict"
        assert task_pdf["documentProfile"] == "insurance_policy_b5_landscape"
        assert task_pdf["standardVerdict"] == "FAIL"
        assert task_pdf["documentSpecReport"]["compliant"] is True

        # 2. Unified compare API with compareMode=strict
        r_uni = client.post(
            "/api/v1/compare/tasks",
            files={
                "baselineFile": ("base.pdf", old_pdf, "application/pdf"),
                "targetFile": ("target.pdf", new_pdf, "application/pdf"),
            },
            data={
                "compareMode": "strict",
                "options": '{"documentProfile":"insurance_policy_b5_landscape","llmEnabled":false}',
            },
        )
        assert r_uni.status_code == 201, r_uni.text
        uni_task = r_uni.json()["data"]["task"]
        assert uni_task["verdict"] == "FAIL"

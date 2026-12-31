"""Adaptive computation routing & explicit CompareMode control (Phase 3).

Provides:
- Explicit `CompareMode` enum (`FULL_COMPARE`, `ADAPTIVE_COMPARE`, `CORE_FIELDS_COMPARE`)
  strictly separated from `batch_report.py`'s `core_fields_only` report format.
- Safe Fail-Closed page-level identity short-circuiting for `ADAPTIVE_COMPARE`:
  only skips redundant per-page text/table/graphics/visual passes when a confident 1:1
  healthy native pair has an identical SHA-256 `contentFingerprint` and zero object/OCR/image/CMap risk.
- Opt-in `CORE_FIELDS_COMPARE` candidate page selection that explicitly records every
  skipped page in `uninspectedRegions` so Fail-Closed never emits full-document `CONSISTENT`.
- PII-free page classification and routing telemetry summaries.
"""

from __future__ import annotations

from enum import Enum
import os
import re
from typing import Any


class CompareMode(str, Enum):
    FULL_COMPARE = "FULL_COMPARE"
    ADAPTIVE_COMPARE = "ADAPTIVE_COMPARE"
    CORE_FIELDS_COMPARE = "CORE_FIELDS_COMPARE"


class VerificationMode(str, Enum):
    """Dual PDF verification strategy isolated from CompareMode execution budgets."""

    TOLERANT = "tolerant"
    STRICT = "strict"


def normalize_verification_mode(
    raw: str | VerificationMode | None = None,
    *,
    compare_mode: str | CompareMode | None = None,
) -> VerificationMode:
    if isinstance(raw, VerificationMode):
        return raw
    candidate = (raw if raw is not None else os.environ.get("PDF_VERIFICATION_MODE") or "").strip().lower()
    if candidate in {"strict", "strict_pdf", "strict_contract", "print_quality"}:
        return VerificationMode.STRICT
    if candidate in {"tolerant", "default", "compatible", "legacy"}:
        return VerificationMode.TOLERANT
    # Also accept compare_mode="strict" if passed by callers using unified config
    if isinstance(compare_mode, str) and compare_mode.strip().lower() == "strict":
        return VerificationMode.STRICT
    return VerificationMode.TOLERANT


_CORE_POLICY_KEYWORDS_RE = re.compile(
    r"保单号|合同号|印刷号|投保单号|投保人|被保险人|险种|主险|附加险|保险金额|基本保额|"
    r"保险费|期交保费|首期保费|交费方式|交费年期|交费期间|缴费年期|保险期间|生效日|"
    r"受益人|银行账号|账户|特别约定|现金价值|签章|保险人|保险单"
)
_CORE_MANUAL_KEYWORDS_RE = re.compile(
    r"产品名称|产品说明书|保险责任|责任免除|犹豫期|等待期|交费方式|保险期间|投保年龄|"
    r"保单利益|利益演示|现金价值|风险提示|条款|免责|宽限期|复效|退保"
)


def normalize_compare_mode(raw: str | CompareMode | None = None) -> CompareMode:
    if isinstance(raw, CompareMode):
        return raw
    candidate = (raw if raw is not None else os.environ.get("PDF_COMPARE_MODE") or "").strip().upper()
    if candidate == CompareMode.ADAPTIVE_COMPARE.value:
        return CompareMode.ADAPTIVE_COMPARE
    if candidate == CompareMode.CORE_FIELDS_COMPARE.value:
        return CompareMode.CORE_FIELDS_COMPARE
    return CompareMode.FULL_COMPARE


def classify_document_pages(pages: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize page types across a document without emitting any page text or PII."""
    counts = {
        "native_text": 0,
        "scanned_image": 0,
        "hybrid_mixed": 0,
        "blank_or_minimal": 0,
    }
    for page in pages or []:
        pcls = str(page.get("pageClass") or "").strip()
        if pcls not in counts:
            if page.get("garbledNativeText"):
                pcls = "scanned_image"
            elif not page.get("textExtractable"):
                pcls = "scanned_image" if (page.get("imageCount") or page.get("drawingCount")) else "blank_or_minimal"
            elif page.get("needsHybridOcr"):
                pcls = "hybrid_mixed"
            else:
                pcls = "native_text"
        counts[pcls] += 1
    total = len(pages or [])
    return {
        "totalPages": total,
        "counts": counts,
        "nativeRatio": round(counts["native_text"] / float(total), 4) if total else 0.0,
        "ocrCandidatePages": counts["scanned_image"] + counts["hybrid_mixed"],
    }


REQUIRED_FINGERPRINT_VERSION = "fp_v2"


def can_short_circuit_identical_page_pair(
    old_page: dict[str, Any],
    new_page: dict[str, Any],
    *,
    object_risk_old_pages: set[int] | None = None,
    object_risk_new_pages: set[int] | None = None,
) -> tuple[bool, str]:
    """Strict Fail-Closed gate for `ADAPTIVE_COMPARE` identical-page short-circuiting.

    Returns `(True, "identical_healthy_native_fingerprint")` ONLY when both pages carry an
    identical versioned `fp_v2:` SHA-256 content fingerprint, matching geometry/rotation,
    zero transparency/clipping/nested-XObject/SMask/PUA risk, zero OCR/CMap/image/table
    uncertainty, and zero PDF object differences on either page.
    """
    fp_old = str(old_page.get("contentFingerprint") or "").strip()
    fp_new = str(new_page.get("contentFingerprint") or "").strip()
    if not fp_old or not fp_new:
        return False, "missing_fingerprint"
    prefix = f"{REQUIRED_FINGERPRINT_VERSION}:"
    if not fp_old.startswith(prefix) or not fp_new.startswith(prefix):
        return False, "fingerprint_version_mismatch"
    if fp_old != fp_new:
        return False, "fingerprint_differs"

    old_no = int(old_page.get("pageNumber") or 0)
    new_no = int(new_page.get("pageNumber") or 0)
    if object_risk_old_pages and old_no in object_risk_old_pages:
        return False, "pdf_object_diff_on_old_page"
    if object_risk_new_pages and new_no in object_risk_new_pages:
        return False, "pdf_object_diff_on_new_page"

    ow = float(old_page.get("width") or 0.0)
    oh = float(old_page.get("height") or 0.0)
    nw = float(new_page.get("width") or 0.0)
    nh = float(new_page.get("height") or 0.0)
    if abs(ow - nw) > 0.5 or abs(oh - nh) > 0.5:
        return False, "geometry_mismatch"
    if int(old_page.get("rotation") or 0) != int(new_page.get("rotation") or 0):
        return False, "rotation_mismatch"

    for page in (old_page, new_page):
        if not bool(page.get("textExtractable")):
            return False, "non_extractable_text"
        if int(page.get("charCount") or 0) < 20:
            return False, "low_char_count"
        if bool(page.get("garbledNativeText")):
            return False, "garbled_native_text"
        if page.get("error") or page.get("tableError") or page.get("ocrError") or page.get("qrError"):
            return False, "page_error_present"
        if page.get("ocrBlocks") or bool(page.get("needsHybridOcr")):
            return False, "ocr_or_hybrid_page"
        if bool(page.get("hasTransparency")):
            return False, "transparency_present"
        if bool(page.get("hasClipPaths")):
            return False, "clip_path_present"
        if int(page.get("xobjectCount") or 0) > 0:
            return False, "nested_xobject_present"
        if page.get("puaNormalizations"):
            return False, "pua_normalization_present"
        if page.get("singleRowTableRegions"):
            return False, "single_row_continuation_present"
        if float(page.get("uncoveredImageRatio") or 0.0) >= 0.05:
            return False, "uncovered_image_ratio"
        if page.get("uncoveredImageBoxes") or page.get("smallUncoveredImageBoxes"):
            return False, "uncovered_image_boxes"
        if page.get("deferredLargeImageAudits") or page.get("uninspectedImageRegions"):
            return False, "deferred_or_uninspected_image"
        for img in page.get("images") or []:
            if bool(img.get("maskOnly")) or bool(img.get("decodeFailed")) or int(img.get("smask") or 0) > 0:
                return False, "image_mask_or_decode_risk"
        if page.get("qrCodes"):
            return False, "qr_present_requires_verify"
        if any(bool(t.get("boundaryUncertain")) for t in (page.get("tables") or [])):
            return False, "table_boundary_uncertain"

    return True, "identical_healthy_native_fingerprint"


def select_core_fields_candidate_pages(
    pages: list[dict[str, Any]],
    *,
    policy_id: str,
) -> set[int]:
    """Select candidate page numbers for opt-in `CORE_FIELDS_COMPARE` mode.

    Always includes the first 3 pages, the last 2 pages, any page with tables on the
    first 6 pages, and any page whose extracted text contains core field keywords.
    """
    total = len(pages or [])
    if total <= 6:
        return {int(p["pageNumber"]) for p in (pages or [])}
    kw_re = _CORE_MANUAL_KEYWORDS_RE if policy_id == "product_manual" else _CORE_POLICY_KEYWORDS_RE
    selected: set[int] = set()
    for idx, page in enumerate(pages):
        pno = int(page["pageNumber"])
        if idx < 3 or idx >= total - 2:
            selected.add(pno)
            continue
        if idx < 6 and page.get("tables"):
            selected.add(pno)
            continue
        if page.get("garbledNativeText") or not page.get("textExtractable"):
            # Unextracted pages near the front might hold scanned cover/schedule data
            if idx < 5:
                selected.add(pno)
            continue
        txt = str(page.get("rawText") or page.get("normText") or "")
        if kw_re.search(txt):
            selected.add(pno)
    return selected


def summarize_visual_routing(visual_pages: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate visual fast-path hit rate and fallback reasons without PII."""
    total = len(visual_pages or [])
    fast_hits = 0
    adaptive_skips = 0
    full_raster = 0
    skipped_mode = 0
    fallback_reasons: dict[str, int] = {}
    for vp in visual_pages or []:
        vst = str(vp.get("visualStatus") or "")
        vmode = str(vp.get("visualMode") or "")
        reason = str(vp.get("fastPathReason") or "").strip()
        if vp.get("identicalBytes"):
            fast_hits += 1
            continue
        if vmode == "adaptive_fingerprint_short_circuit":
            adaptive_skips += 1
            fast_hits += 1
            continue
        if vp.get("nativeFastPath"):
            fast_hits += 1
            continue
        if vst == "skipped_by_mode":
            skipped_mode += 1
            rkey = str(vp.get("skippedReason") or reason or "skipped_by_mode")
            fallback_reasons[rkey] = fallback_reasons.get(rkey, 0) + 1
            continue
        full_raster += 1
        rkey = reason or "full_raster"
        fallback_reasons[rkey] = fallback_reasons.get(rkey, 0) + 1

    return {
        "totalPairs": total,
        "fastPathPages": fast_hits,
        "adaptiveShortCircuitPages": adaptive_skips,
        "fullRasterPages": full_raster,
        "skippedByModePages": skipped_mode,
        "fastPathHitRate": round(fast_hits / float(total), 4) if total else 0.0,
        "fallbackReasonCounts": fallback_reasons,
    }

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import time
from typing import Any

from app.services.doc_policies import (
    DocumentIdentity,
    PolicyDiffContext,
    resolve_policy,
)
from app.services.pdf_compare.char_bbox import attach_char_level_bboxes
from app.services.pdf_compare.diff_cards import build_diff_cards_and_tiers
from app.services.pdf_compare.difference_events import build_difference_events
from app.services.pdf_compare.evidence import EvidenceLedger
from app.services.pdf_compare.extract import (
    PdfReadError,
    extract_document,
    extract_identical_fast,
    failed_document,
    preflight_view,
)
from app.services.pdf_compare.feature_flags import resolve_feature_flags
from app.services.pdf_compare.fusion import (
    collect_explained_boxes,
    dedupe_and_cluster_structural_diffs,
)
from app.services.pdf_compare.coverage_contract import (
    ChannelReceipt,
    InspectionLedger,
    deduplicate_uninspected_regions,
)
from app.services.pdf_compare.graphics import diff_graphics, diff_graphics_with_audit
from app.services.pdf_compare.semantic_roi_visual import run_semantic_roi_visual_audit
from app.services.pdf_compare.layout_health import run_layout_health_audit
from app.services.pdf_compare.llm_triage import DEFAULT_LLM_ASSIST_CONFIG, run_batch_llm_assist
from app.services.pdf_compare.match import match_pages
from app.services.pdf_compare.normalize import normalize_pua_text
from app.services.pdf_compare.objects import inspect_pdf_objects
from app.services.execution_governance import collect_process_metrics, detect_host_resources
from app.services.pdf_compare.ocr_qr import (
    apply_ocr_and_qr,
    diff_qr_pages,
    diff_qr_pages_with_audit,
    evaluate_qr_coverage,
    get_ocr_runtime_info,
)
from app.services.pdf_compare.routing import (
    CompareMode,
    VerificationMode,
    can_short_circuit_identical_page_pair,
    classify_document_pages,
    normalize_compare_mode,
    normalize_verification_mode,
    select_core_fields_candidate_pages,
    summarize_visual_routing,
)
from app.services.pdf_compare.strict_policy import (
    build_strategy_fingerprint,
    inspect_document_spec_and_geometry,
    inspect_strict_typography_and_layout,
    resolve_document_spec_profile,
)
from app.services.pdf_compare.strict_visual import (
    run_strict_deterministic_visual_chain,
    run_tolerant_imagemask_content_safety_check,
)
from app.services.pdf_compare.semantic import (
    apply_calibrated_confidence,
    build_summary_reliability_scores,
    refine_semantic_diffs,
    run_semantic_verification,
)
from app.services.pdf_compare.session import DocumentSession
from app.services.pdf_compare.tables import (
    collect_table_coverage,
    diff_tables,
    diff_tables_with_audit,
)
from app.services.pdf_compare.text_diff import diff_matched_pages
from app.services.pdf_compare.verdict_contract import (
    STANDARD_TO_ENGINE,
    is_coverage_complete_for_pass,
    normalize_coverage_state,
    resolve_standard_verdict,
    to_standard_verdict,
)
from app.services.pdf_compare.visual import compare_visual, verify_ocr_diffs_visually

LIMITATIONS = [
    "表格按线条、文字坐标或 pdfplumber 重建。带保单年度的表按年度对齐，不按视觉行序硬比。",
    "矢量按对象或稠密区域比较；嵌入图片按感知哈希与局部像素相似度比较，避免跨生成器重压缩误报。",
    "视觉比较保留配准前与配准后的 SSIM/像素差和热力图；并屏蔽紧致已解释元素以消除重复告警。",
    "OCR（PaddleOCR，200 DPI + 字缝切分定形批处理）用于无原生文字页、ToUnicode 乱码/全点号占位页及图文混排未覆盖图像区域。",
    "二维码用 zxing-cpp 解码比较；PDF 内部对象与签章按语义归一化与 ByteRange/CMS/国密分层校验。",
]

_CONTENT_TYPES = {"business_content", "text", "numeric", "table_data", "graphic", "qr"}
_VERDICT_CODE_MAP = {
    "一致": "CONSISTENT",
    "存在异常": "HAS_DIFFERENCES",
    "需复核": "NEEDS_REVIEW",
    "无法判定": "INDETERMINATE",
}


def _load(
    data: bytes,
    session: DocumentSession | None = None,
    *,
    fast_identical: bool = False,
    include_page_texts: bool = False,
    page_progress_callback: Any = None,
) -> dict[str, Any]:
    try:
        if fast_identical:
            active = session or DocumentSession(data)
            page_count = active.doc.page_count
            if page_count > 8:
                return extract_identical_fast(
                    data,
                    session=active,
                    include_page_texts=include_page_texts,
                )
        return extract_document(data, session=session, page_progress_callback=page_progress_callback)
    except PdfReadError as exc:
        return failed_document(data, str(exc))


def _blank(page: dict[str, Any]) -> bool:
    return (
        not page.get("textExtractable")
        and not page.get("garbledNativeText")
        and not page.get("imageCount")
        and not page.get("drawingCount")
    )


def _table_coverage(
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
    notes: list[str],
    *,
    verified_old_tables: set[tuple[int, int]] | None = None,
    verified_new_tables: set[tuple[int, int]] | None = None,
) -> str:
    state, _uninspected, table_notes = collect_table_coverage(
        old_pages,
        new_pages,
        pairs,
        verified_old_tables=verified_old_tables,
        verified_new_tables=verified_new_tables,
    )
    notes.extend(table_notes)
    return state


def _asset_coverage(
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
    key: str,
    count_key: str,
    label: str,
    notes: list[str],
) -> str:
    inspected_old: set[int] = set()
    inspected_new: set[int] = set()
    for pair in pairs:
        rel = str(pair.get("relation") or "")
        if rel == "one_to_one" and pair.get("confident"):
            if pair.get("oldPage"):
                inspected_old.add(int(pair["oldPage"]))
            if pair.get("newPage"):
                inspected_new.add(int(pair["newPage"]))
        elif rel in {"split_candidate", "merge_candidate", "nm_reflow_group"}:
            old_pnos = [int(p) for p in (pair.get("oldPages") or ([pair["oldPage"]] if pair.get("oldPage") is not None else []))]
            new_pnos = [int(p) for p in (pair.get("newPages") or ([pair["newPage"]] if pair.get("newPage") is not None else []))]
            if old_pnos and new_pnos:
                inspected_old.update(old_pnos)
                inspected_new.update(new_pnos)
    tagged = [(page, inspected_old) for page in old_pages] + [(page, inspected_new) for page in new_pages]
    present = [(page, inspected) for page, inspected in tagged if page.get(count_key)]
    if not present:
        return "not_present"
    uncovered = [page for page, inspected in present if int(page["pageNumber"]) not in inspected]
    if uncovered:
        notes.append(f"有{label}没有落在确信配对页面上")
        return "skipped_by_mode" if len(uncovered) == len(present) else "partially_verified"
    return "verified"


def _coverage(
    old_doc: dict[str, Any],
    new_doc: dict[str, Any],
    pairs: list[dict[str, Any]],
    *,
    visual_state: str,
    ocr_state: str,
    qr_state: str,
    objects_state: str = "not_present",
    integrity_state: str = "not_present",
    identical_bytes: bool = False,
    verified_old_tables: set[tuple[int, int]] | None = None,
    verified_new_tables: set[tuple[int, int]] | None = None,
    reflow_audits: list[dict[str, Any]] | None = None,
    graphics_audit: dict[str, Any] | None = None,
) -> dict[str, Any]:
    pages = list(old_doc.get("pages") or []) + list(new_doc.get("pages") or [])
    notes: list[str] = []
    unrecovered_garbled = (
        False
        if identical_bytes
        else any(page.get("garbledNativeText") and not page.get("textExtractable") for page in pages)
    )
    asset_covered_without_text = bool(
        visual_state == "verified"
        and ocr_state in {"verified", "not_needed"}
    )
    verified_reflow_old: set[int] = set()
    verified_reflow_new: set[int] = set()
    for w_audit in reflow_audits or []:
        if w_audit.get("reflowVerified"):
            verified_reflow_old.update(int(p) for p in (w_audit.get("oldPages") or []))
            verified_reflow_new.update(int(p) for p in (w_audit.get("newPages") or []))

    def _pair_text_unverified(pair: dict[str, Any]) -> bool:
        rel = str(pair.get("relation") or "uncertain")
        if rel == "one_to_one" and pair.get("confident") and not pair.get("needsReview"):
            return False
        if rel in {"split_candidate", "merge_candidate", "nm_reflow_group"}:
            o_pnos = [int(p) for p in (pair.get("oldPages") or ([pair["oldPage"]] if pair.get("oldPage") is not None else []))]
            n_pnos = [int(p) for p in (pair.get("newPages") or ([pair["newPage"]] if pair.get("newPage") is not None else []))]
            if (
                o_pnos
                and n_pnos
                and all(p in verified_reflow_old for p in o_pnos)
                and all(p in verified_reflow_new for p in n_pnos)
            ):
                return False
        return True

    has_verified_reflow_split_merge = any(
        str(pair.get("relation") or "") in {"split_candidate", "merge_candidate", "nm_reflow_group"} and not _pair_text_unverified(pair)
        for pair in pairs
    )

    if not old_doc.get("ok") or not new_doc.get("ok"):
        notes.append(old_doc.get("error") or new_doc.get("error") or "预检失败")
        text_state = "failed"
    elif identical_bytes and not any(page.get("error") for page in pages):
        text_state = "verified" if any(page.get("textExtractable") for page in pages) else "not_needed"
    elif unrecovered_garbled:
        notes.append("存在字体编码损坏(ToUnicode 异常)且未经 OCR 补全的页面")
        text_state = "failed" if not any(page.get("textExtractable") for page in pages) else "partially_verified"
    elif any(page.get("error") for page in pages):
        notes.append("至少一页原生解析失败")
        text_state = "degraded"
    elif any(_pair_text_unverified(pair) for pair in pairs):
        notes.append("存在未确信配对的页面，这些页面没有做逐块文字判定")
        text_state = "partially_verified"
    elif pages and all(
        page.get("textExtractable")
        or _blank(page)
        or (asset_covered_without_text and not page.get("garbledNativeText") and (page.get("imageCount") or page.get("drawingCount")))
        for page in pages
    ):
        text_state = "verified" if any(page.get("textExtractable") for page in pages) else "not_needed"
        if has_verified_reflow_split_merge:
            notes.append("存在跨页重排（拆分/合并）页面，已完成跨页连续文本流核对（版式差异仍保留复核项）")
    elif not any(page.get("textExtractable") for page in pages):
        if pages and all(
            _blank(page) or page.get("imageCount") or page.get("drawingCount") for page in pages
        ):
            text_state = "not_needed"
            notes.append("页面没有原生文字，改用图片、矢量和视觉比较")
        else:
            text_state = "failed"
            notes.append("两侧都没有提取到可用文字")
    elif any(page.get("textExtractable") for page in pages):
        text_state = "partially_verified"
        notes.append("部分页面没有可提取的原生或 OCR 文字")
    else:
        text_state = "failed"
        notes.append("两侧都没有提取到可用文字")

    table_state = (
        ("verified" if any(p.get("tables") for p in pages) else "not_present")
        if identical_bytes and old_doc.get("ok")
        else _table_coverage(
            old_doc.get("pages") or [],
            new_doc.get("pages") or [],
            pairs,
            notes,
            verified_old_tables=verified_old_tables,
            verified_new_tables=verified_new_tables,
        )
    )
    ga = graphics_audit or {}
    vector_state = (
        ("verified" if any(p.get("drawingCount") for p in pages) else "not_present")
        if identical_bytes and old_doc.get("ok")
        else _asset_coverage(old_doc.get("pages") or [], new_doc.get("pages") or [], pairs, "drawings", "drawingCount", "矢量", notes)
    )
    if not identical_bytes and vector_state == "verified" and ga.get("missingVectorCapabilities"):
        vector_state = "partially_verified"
        notes.append(f"跨页重排页矢量核验未覆盖全部子能力：{','.join(ga['missingVectorCapabilities'])}")

    image_state = (
        ("verified" if any(p.get("imageCount") for p in pages) else "not_present")
        if identical_bytes and old_doc.get("ok")
        else _asset_coverage(old_doc.get("pages") or [], new_doc.get("pages") or [], pairs, "images", "imageCount", "图片", notes)
    )
    if not identical_bytes and image_state == "verified" and ga.get("missingImageCapabilities"):
        image_state = "partially_verified"

    if identical_bytes and old_doc.get("ok"):
        stamp_state = "verified" if ga.get("stampsPresent") else "not_present"
    elif not ga.get("stampsPresent"):
        stamp_state = "not_present"
    else:
        st_old_need = set(ga.get("stampPresentOldPages") or [])
        st_new_need = set(ga.get("stampPresentNewPages") or [])
        st_old_done = set(ga.get("stampInspectedOldPages") or [])
        st_new_done = set(ga.get("stampInspectedNewPages") or [])
        if (st_old_need - st_old_done) or (st_new_need - st_new_done):
            stamp_state = "partially_verified" if (st_old_need & st_old_done) or (st_new_need & st_new_done) else "skipped_by_mode"
        elif ga.get("missingStampCapabilities"):
            stamp_state = "partially_verified"
            notes.append(f"印章核验缺少跨页子能力：{','.join(ga['missingStampCapabilities'])}")
        else:
            stamp_state = "verified"

    if (
        not identical_bytes
        and any(not page.get("textExtractable") and (page.get("imageCount") or page.get("drawingCount")) for page in pages)
    ):
        if ocr_state not in {"verified", "not_needed"}:
            notes.append("无原生文字但含图片或矢量的页面，OCR 覆盖不足")
    if integrity_state == "partial_gm":
        notes.append("包含国密 SM2/SM3 电子签章：已完成 ByteRange 边界与签后增量校验，密码学验签标注为 UNSUPPORTED_GM_ALGORITHM")
    elif integrity_state == "failed":
        notes.append("数字签章 ByteRange 边界或密码学完整性校验未通过")
    if visual_state in {"skipped_by_mode", "degraded", "partially_verified", "failed"}:
        notes.append(f"视觉比对覆盖状态：{visual_state}")
    if objects_state in {"skipped_by_mode", "partially_verified", "failed"}:
        notes.append(f"PDF 对象页级比对覆盖状态：{objects_state}")
    if qr_state in {"skipped_by_mode", "partially_verified", "failed", "degraded"}:
        notes.append(f"二维码页级比对覆盖状态：{qr_state}")
    return {
        "text": normalize_coverage_state(text_state),
        "tables": normalize_coverage_state(table_state),
        "vectors": normalize_coverage_state(vector_state),
        "stamps": normalize_coverage_state(stamp_state),
        "images": normalize_coverage_state(image_state),
        "visual": normalize_coverage_state(visual_state),
        "ocr": normalize_coverage_state(ocr_state),
        "qr": normalize_coverage_state(qr_state),
        "objects": normalize_coverage_state(objects_state),
        "integrity": integrity_state,
        "notes": notes,
    }


def _collect_uninspected_regions(
    old_doc: dict[str, Any],
    new_doc: dict[str, Any],
    pairs: list[dict[str, Any]],
    visual_state: str,
    *,
    identical_bytes: bool = False,
    visual_pages: list[dict[str, Any]] | None = None,
    pdf_objects_summary: dict[str, Any] | None = None,
    qr_uninspected: list[dict[str, Any]] | None = None,
    table_uninspected: list[dict[str, Any]] | None = None,
    reflow_audits: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    regions: list[dict[str, Any]] = []
    if identical_bytes:
        return regions
    verified_reflow_old: set[int] = set()
    verified_reflow_new: set[int] = set()
    for w_audit in reflow_audits or []:
        if w_audit.get("reflowVerified"):
            verified_reflow_old.update(int(p) for p in (w_audit.get("oldPages") or []))
            verified_reflow_new.update(int(p) for p in (w_audit.get("newPages") or []))
    for side, doc in (("old", old_doc), ("new", new_doc)):
        for page in doc.get("pages") or []:
            pno = int(page["pageNumber"])
            if page.get("garbledNativeText") and not page.get("textExtractable"):
                regions.append(
                    {"side": side, "page": pno, "module": "text", "reason": "garbled_cmap_without_ocr", "blocking": True}
                )
            if page.get("ocrError"):
                regions.append(
                    {"side": side, "page": pno, "module": "ocr", "reason": f"ocr_error:{page['ocrError']}", "blocking": True}
                )
            for item in page.get("uninspectedImageRegions") or []:
                mask_only = bool(item.get("maskOnly"))
                regions.append(
                    {
                        "side": side,
                        "page": pno,
                        "module": "images",
                        "bbox": item.get("bbox"),
                        "reason": item.get("reason") or "undecodable_image_pair",
                        "blocking": (not mask_only) and (visual_state != "verified"),
                    }
                )
            for box in page.get("smallUncoveredImageBoxes") or []:
                regions.append(
                    {
                        "side": side,
                        "page": pno,
                        "module": "images",
                        "bbox": box,
                        "reason": "small_uncovered_image_no_ocr",
                        "blocking": False,
                    }
                )
    for pair in pairs:
        rel = str(pair.get("relation") or "uncertain")
        conf = bool(pair.get("confident"))
        if rel in {"uncertain", "unreadable"} or (rel == "one_to_one" and not conf):
            o_pg = pair.get("oldPage")
            n_pg = pair.get("newPage")
            covered_by_verified_reflow = (
                rel == "uncertain"
                and o_pg is not None
                and n_pg is not None
                and int(o_pg) in verified_reflow_old
                and int(n_pg) in verified_reflow_new
            )
            regions.append(
                {
                    "side": "pair",
                    "oldPage": o_pg,
                    "newPage": n_pg,
                    "module": "alignment",
                    "reason": f"page_alignment_{rel}",
                    "blocking": not covered_by_verified_reflow,
                }
            )
            regions.append(
                {
                    "side": "pair",
                    "oldPage": pair.get("oldPage"),
                    "newPage": pair.get("newPage"),
                    "module": "visual",
                    "reason": f"visual_skipped_on_{rel}",
                    "blocking": False,
                }
            )
        elif rel in {"split_candidate", "merge_candidate", "nm_reflow_group"}:
            regions.append(
                {
                    "side": "pair",
                    "oldPage": pair.get("oldPage"),
                    "newPage": pair.get("newPage"),
                    "oldPages": pair.get("oldPages") or [],
                    "newPages": pair.get("newPages") or [],
                    "module": "alignment",
                    "reason": f"page_alignment_{rel}",
                    "blocking": False,
                }
            )
            regions.append(
                {
                    "side": "pair",
                    "oldPage": pair.get("oldPage"),
                    "newPage": pair.get("newPage"),
                    "oldPages": pair.get("oldPages") or [],
                    "newPages": pair.get("newPages") or [],
                    "module": "visual",
                    "reason": f"visual_skipped_on_{rel}",
                    "blocking": False,
                }
            )

    for vp in visual_pages or []:
        vst = str(vp.get("visualStatus") or "")
        if vst in {"skipped_by_mode", "degraded", "failed"} or vp.get("error"):
            regions.append(
                {
                    "side": "pair",
                    "oldPage": vp.get("oldPage"),
                    "newPage": vp.get("newPage"),
                    "module": "visual",
                    "reason": str(vp.get("skippedReason") or vp.get("degradedReason") or vp.get("error") or f"visual_{vst}"),
                    "blocking": vst == "failed" or bool(vp.get("error")),
                }
            )

    for item in table_uninspected or []:
        regions.append(item)
    for item in (pdf_objects_summary or {}).get("uninspectedPages") or []:
        regions.append(item)
    for item in qr_uninspected or []:
        regions.append(item)
    return regions


def _substantive(diff: dict[str, Any], *, strict_mode: bool = False) -> bool:
    ev = diff.get("evidence") or {}
    kind = ev.get("kind")
    if kind == "undecodable_image_pair":
        return False
    if not strict_mode and diff.get("risk") == "low" and bool(ev.get("informational")):
        return False
    if diff["diffType"] in _CONTENT_TYPES:
        return True
    if strict_mode and diff["diffType"] in {"layout", "technical"}:
        return True
    if diff["diffType"] == "pdf_object":
        return kind in {
            "acroform_field",
            "hyperlink",
            "attachment",
            "ocg_layer",
            "digital_signature",
            "font_encoding_cmap",
        } or diff.get("risk") in {"high", "medium"}
    if diff["diffType"] != "page_structure":
        return False
    if kind in {"reordered", "page_count_shortage", "extra_pages"}:
        return True
    if strict_mode and kind in {"missing", "added", "split_candidate", "merge_candidate", "nm_reflow_group"}:
        return True
    if kind in {"missing", "added"}:
        # P0-4 Fail-Closed：删除或新增纯图页/矢量页与文字页一样属于实质差异
        return (
            int(ev.get("charCount") or 0) > 0
            or int(ev.get("imageCount") or 0) > 0
            or int(ev.get("drawingCount") or 0) > 0
        )
    return False


def _page_covered(page: dict[str, Any], coverage: dict[str, Any], ocr_state: str, *, identical_bytes: bool = False) -> bool:
    if identical_bytes and not page.get("error"):
        return True
    if page.get("garbledNativeText") and not page.get("textExtractable"):
        return False
    if page.get("textExtractable") or _blank(page):
        return True
    if page.get("imageCount") and coverage["images"] == "verified":
        return True
    if page.get("drawingCount") and coverage["vectors"] == "verified":
        return True
    if ocr_state == "verified":
        return True
    return False


LAYOUT_REFLOW_PAGE_TOLERANCE = 2

_LAYOUT_SHIFT_KINDS = frozenset(
    {
        "position",
        "visual_shift",
        "global_margin_shift",
        "anchor_band_shift",
        "image_shift",
        "table_pagination_shift",
    }
)

_FORMAT_DIFF_KINDS = frozenset(
    {
        "font",
        "color",
        "style",
        "formatting",
        "whitespace",
        "page_geometry",
    }
)

_NON_DIFF_LAYOUT_FORMAT_KINDS = _LAYOUT_SHIFT_KINDS | _FORMAT_DIFF_KINDS


def is_layout_shift_diff(diff: dict[str, Any]) -> bool:
    """Return True when a diff represents pure layout shift or font/format styling change.

    Neither pure layout/coordinate shift nor font/color/size formatting changes are treated
    as business differences. Content differences and pdf_object integrity/encoding issues
    (such as font_encoding_cmap) are strictly preserved.
    """
    if not isinstance(diff, dict):
        return False
    dtype = str(diff.get("diffType") or "").strip().lower()
    if dtype not in {"layout", "technical"}:
        return False
    ev = diff.get("evidence") if isinstance(diff.get("evidence"), dict) else {}
    if str(ev.get("subKind") or "").strip().lower() == "document_spec_mismatch":
        return False
    kind = str(ev.get("kind") or "").strip().lower()
    return kind in _NON_DIFF_LAYOUT_FORMAT_KINDS


def evaluate_page_count_integrity(
    old_page_count: int,
    new_page_count: int,
    *,
    reflow_windows: int = 0,
    strict_mode: bool = False,
) -> dict[str, Any]:
    """Evaluate target PDF page-count completeness against baseline PDF.

    In `strict_mode=True`, zero-page-count tolerance is enforced: ANY missing or extra
    page is flagged as a severe structural difference.
    In `tolerant` mode (default):
    - Missing >= 3 pages (old - new > 2): severe page-count shortage ("shortage").
    - Missing 1-2 pages (1 <= old - new <= 2) caused by layout reflow: tolerated ("tolerant_reflow").
    - Missing 1-2 pages without detected reflow: flagged for per-page check ("check_missing_pages").
    - Equal pages: "ok".
    - Extra pages in target: "extra_pages".
    """
    old_n = max(0, int(old_page_count or 0))
    new_n = max(0, int(new_page_count or 0))
    missing_delta = old_n - new_n
    if strict_mode:
        if missing_delta > 0:
            return {
                "status": "shortage",
                "oldPageCount": old_n,
                "newPageCount": new_n,
                "delta": -missing_delta,
                "missingCount": missing_delta,
                "tolerancePages": 0,
                "isSevereDiff": True,
                "note": f"严格核验模式：目标文档比基准文档少 {missing_delta} 页（零容差），判定为页数缺失差异。",
            }
        if missing_delta < 0:
            return {
                "status": "extra_pages",
                "oldPageCount": old_n,
                "newPageCount": new_n,
                "delta": -missing_delta,
                "missingCount": 0,
                "tolerancePages": 0,
                "isSevereDiff": True,
                "note": f"严格核验模式：目标文档比基准文档多 {-missing_delta} 页（零容差），判定为页数新增差异。",
            }
        return {
            "status": "ok",
            "oldPageCount": old_n,
            "newPageCount": new_n,
            "delta": 0,
            "missingCount": 0,
            "tolerancePages": 0,
            "isSevereDiff": False,
            "note": f"严格核验模式：页数完整一致（均为 {old_n} 页）。",
        }
    if missing_delta > LAYOUT_REFLOW_PAGE_TOLERANCE:
        return {
            "status": "shortage",
            "oldPageCount": old_n,
            "newPageCount": new_n,
            "delta": -missing_delta,
            "missingCount": missing_delta,
            "tolerancePages": LAYOUT_REFLOW_PAGE_TOLERANCE,
            "isSevereDiff": True,
            "note": (
                f"目标文档比基准文档少 {missing_delta} 页，超出排版重排容差（1-{LAYOUT_REFLOW_PAGE_TOLERANCE} 页），"
                "判定为严重缺页差异。"
            ),
        }
    if 1 <= missing_delta <= LAYOUT_REFLOW_PAGE_TOLERANCE:
        if reflow_windows > 0:
            return {
                "status": "tolerant_reflow",
                "oldPageCount": old_n,
                "newPageCount": new_n,
                "delta": -missing_delta,
                "missingCount": missing_delta,
                "tolerancePages": LAYOUT_REFLOW_PAGE_TOLERANCE,
                "isSevereDiff": False,
                "note": (
                    f"目标文档因排版重排少 {missing_delta} 页，在容差（1-{LAYOUT_REFLOW_PAGE_TOLERANCE} 页）内，"
                    "不计为页数差异。"
                ),
            }
        return {
            "status": "check_missing_pages",
            "oldPageCount": old_n,
            "newPageCount": new_n,
            "delta": -missing_delta,
            "missingCount": missing_delta,
            "tolerancePages": LAYOUT_REFLOW_PAGE_TOLERANCE,
            "isSevereDiff": False,
            "note": (
                f"目标文档少 {missing_delta} 页，处于排版容差（1-{LAYOUT_REFLOW_PAGE_TOLERANCE} 页）范围内；"
                "将结合逐页内容匹配结果确认是否存在实质漏页。"
            ),
        }
    if missing_delta == 0:
        return {
            "status": "ok",
            "oldPageCount": old_n,
            "newPageCount": new_n,
            "delta": 0,
            "missingCount": 0,
            "tolerancePages": LAYOUT_REFLOW_PAGE_TOLERANCE,
            "isSevereDiff": False,
            "note": f"页数完整一致（均为 {old_n} 页）。",
        }
    return {
        "status": "extra_pages",
        "oldPageCount": old_n,
        "newPageCount": new_n,
        "delta": -missing_delta,
        "missingCount": 0,
        "tolerancePages": LAYOUT_REFLOW_PAGE_TOLERANCE,
        "isSevereDiff": False,
        "note": f"目标文档比基准文档多 {-missing_delta} 页（基准 {old_n} 页 / 目标 {new_n} 页）。",
    }


def _evaluate_verdict(
    diffs: list[dict[str, Any]],
    coverage: dict[str, Any],
    old_doc: dict[str, Any],
    new_doc: dict[str, Any],
    *,
    unresolved_conflicts: list[dict[str, Any]] | None = None,
    uninspected_regions: list[dict[str, Any]] | None = None,
    identical_bytes: bool = False,
    strict_mode: bool = False,
) -> tuple[str, str, list[str]]:
    pages = list(old_doc.get("pages") or []) + list(new_doc.get("pages") or [])
    uncovered = any(not _page_covered(page, coverage, coverage["ocr"], identical_bytes=identical_bytes) for page in pages)
    blocking_uninspected = [r for r in (uninspected_regions or []) if r.get("blocking")]
    reasons: list[str] = []

    has_substantive_fail = any(_substantive(diff, strict_mode=strict_mode) for diff in diffs) or coverage.get("integrity") == "failed"
    is_incomplete = (
        not old_doc.get("ok")
        or not new_doc.get("ok")
        or coverage.get("text") == "failed"
        or coverage.get("objects") == "failed"
        or coverage.get("tables") == "failed"
        or coverage.get("visual") == "failed"
        or coverage.get("ocr") == "failed"
        or coverage.get("qr") == "failed"
        or any(page.get("error") for page in pages)
        or uncovered
        or bool(blocking_uninspected)
    )
    needs_review = (
        bool(unresolved_conflicts)
        or not is_coverage_complete_for_pass(coverage, uninspected_regions)
        or any(diff.get("needsReview") for diff in diffs)
    )

    std = resolve_standard_verdict(
        has_confirmed_fail=has_substantive_fail,
        is_incomplete=is_incomplete,
        needs_review=needs_review,
    )
    verdict_cn, verdict_code = STANDARD_TO_ENGINE[std]

    if std == "FAIL":
        if any(diff.get("diffType") == "pdf_object" and _substantive(diff, strict_mode=strict_mode) for diff in diffs):
            reasons.append("检出 PDF 内部对象（表单/超链接/附件/图层/字体编码/签章）实质差异")
        if any(diff.get("diffType") in _CONTENT_TYPES and _substantive(diff, strict_mode=strict_mode) for diff in diffs):
            reasons.append("检出内容/数值/表格/图形或二维码实质差异")
        if strict_mode and any(diff.get("diffType") in {"layout", "technical"} for diff in diffs):
            reasons.append("严格核验模式检出版式布局、字体样式、空间位置、规格几何或原始显示格式差异")
        if any(
            diff.get("diffType") == "page_structure"
            and str((diff.get("evidence") or {}).get("kind") or "") == "page_count_shortage"
            for diff in diffs
        ):
            reasons.append(
                "严格核验模式页数完整性校验未通过（零容差）"
                if strict_mode
                else "目标文档页数完整性校验未通过（缺页超出排版容差 1–2 页，属严重差异）"
            )
        if any(diff.get("diffType") == "page_structure" and _substantive(diff, strict_mode=strict_mode) for diff in diffs):
            reasons.append("检出实质页面增删（含纯图页）或页序重排差异")
        if coverage.get("integrity") == "failed":
            reasons.append("数字签章 ByteRange 或完整性校验未通过")
        if is_incomplete or needs_review:
            reasons.append("同时存在未完整核验区域或局部覆盖降级，已按 FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS 优先判为存在异常")
        return verdict_cn, verdict_code, reasons

    if std == "INCOMPLETE":
        if not old_doc.get("ok") or not new_doc.get("ok"):
            reasons.append("PDF 预检解析失败")
        if coverage.get("text") == "failed":
            reasons.append("文本提取覆盖失败（含未经 OCR 恢复的乱码层）")
        if coverage.get("objects") == "failed":
            reasons.append("PDF 内部对象检查失败")
        if coverage.get("tables") == "failed":
            reasons.append("表格提取失败")
        if coverage.get("visual") == "failed" or coverage.get("ocr") == "failed":
            reasons.append("视觉渲染或 OCR 检查失败")
        if uncovered or blocking_uninspected:
            reasons.append("存在未覆盖页面、未确认配对页或阻断性未核验区域")
        return verdict_cn, verdict_code, reasons

    if std == "REVIEW_REQUIRED":
        if unresolved_conflicts:
            reasons.append(f"存在 {len(unresolved_conflicts)} 处跨源证据冲突或未决争议")
        if any(diff.get("needsReview") for diff in diffs):
            reasons.append("存在版式/字体/元信息/结构或非确定性配对复核项")
        if not is_coverage_complete_for_pass(coverage, uninspected_regions):
            reasons.append("部分模块覆盖度未达 verified 或存在未检页面/区域，Fail-Closed 拒绝判为一致")
        return verdict_cn, verdict_code, reasons

    reasons.append("全部内容、视觉与 PDF 内部对象核对范围内未检出实质或复核差异")
    if coverage.get("integrity") == "partial_gm":
        reasons.append("包含国密 SM2/SM3 签章：已完成 ByteRange 完整性校验，密码学验签状态标注为 UNSUPPORTED_GM_ALGORITHM")
    return verdict_cn, verdict_code, reasons


def _verdict(
    diffs: list[dict[str, Any]],
    coverage: dict[str, Any],
    old_doc: dict[str, Any],
    new_doc: dict[str, Any],
) -> str:
    verdict_cn, _code, _reasons = _evaluate_verdict(diffs, coverage, old_doc, new_doc)
    return verdict_cn


def _statement(verdict: str, coverage: dict[str, Any], diffs: list[dict[str, Any]]) -> str:
    kinds = {diff["diffType"] for diff in diffs}
    if verdict == "一致":
        return "在已核对的文本、表格、矢量、图片和视觉范围内，确信配对页面没有实质差异。该结论只覆盖上述范围。"
    if verdict == "存在异常":
        labels = []
        if kinds & {"text", "business_content", "numeric"}:
            labels.append("文字/数值")
        if "table_data" in kinds:
            labels.append("表格数据")
        if "graphic" in kinds:
            labels.append("图形/视觉")
        if "qr" in kinds:
            labels.append("二维码")
        if "page_structure" in kinds:
            labels.append("页面结构")
        found = "、".join(labels) if labels else "内容"
        return f"发现明确的{found}差异。差异条目保留原始证据和坐标。"
    if verdict == "需复核":
        return "发现版式偏移、字体变化或覆盖尚不完整的项目。这些差异需要人工复核，机器结论不是一致。"
    return "解析失败、页面无法确信配对，或检测覆盖不足。不能把本次结果当作两份 PDF 一致。"


def _build_ai_observability(
    *,
    ai_calls: list[dict[str, Any]],
    llm_assist: dict[str, Any] | None,
    coverage: dict[str, Any],
    ocr_state: str,
    visual_state: str,
    visual_pages: list[dict[str, Any]],
    verdict: str,
    verdict_code: str,
    verdict_reasons: list[str],
    diff_count: int,
    stage_timings_ms: dict[str, float],
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
) -> dict[str, Any]:
    from app.services import model_scene

    status_info = model_scene.status()
    configured_flag = bool(status_info.get("configured"))
    model_id = str(status_info.get("model") or "GLM-5.3-Flash")
    now_iso = datetime.now(timezone.utc).isoformat()

    # Deduplicate captured traces by traceId while preserving order
    seen_ids: set[str] = set()
    ordered_calls: list[dict[str, Any]] = []
    for rec in ai_calls:
        if not isinstance(rec, dict):
            continue
        tid = str(rec.get("traceId") or "")
        if tid and tid in seen_ids:
            continue
        if tid:
            seen_ids.add(tid)
        ordered_calls.append(rec)

    executed_calls = [
        c
        for c in ordered_calls
        if int(c.get("requestAttempts") or 0) > 0
    ]
    succeeded_calls = [c for c in ordered_calls if c.get("status") == "succeeded"]
    failed_calls = [c for c in executed_calls if c.get("status") in {"failed", "timeout"}]

    # Traditional OCR telemetry (strictly distinguished from AI base)
    ocr_pages_count = sum(
        1 for p in (old_pages + new_pages) if p.get("ocrBlocks") or p.get("ocrEngine")
    )
    ocr_engines = sorted(
        {
            str(p.get("ocrEngine") or "").strip()
            for p in (old_pages + new_pages)
            if str(p.get("ocrEngine") or "").strip()
        }
    )
    traditional_ocr_used = ocr_pages_count > 0 or ocr_state in {"verified", "partial", "completed"}
    traditional_ocr_label = (
        " / ".join(ocr_engines)
        if ocr_engines
        else (os.environ.get("OCR_ENGINE_PREFERENCE") or "paddleocr").strip()
    )

    native_fast_pages = sum(1 for vp in visual_pages if vp.get("nativeFastPath"))
    full_raster_pages = sum(
        1
        for vp in visual_pages
        if not vp.get("nativeFastPath") and not vp.get("identicalBytes") and vp.get("visualStatus") != "skipped_by_mode"
    )

    # Token usage aggregation (never fabricate)
    supported_tokens = [
        c.get("tokenUsage")
        for c in executed_calls
        if isinstance(c.get("tokenUsage"), dict) and c["tokenUsage"].get("supported")
    ]
    if supported_tokens:
        prompt_sum = sum(int(u.get("promptTokens") or 0) for u in supported_tokens)
        completion_sum = sum(int(u.get("completionTokens") or 0) for u in supported_tokens)
        total_sum = sum(int(u.get("totalTokens") or 0) for u in supported_tokens)
        token_summary = {
            "supported": True,
            "promptTokens": prompt_sum,
            "completionTokens": completion_sum,
            "totalTokens": total_sum,
            "note": "",
        }
    else:
        token_summary = {
            "supported": False,
            "promptTokens": None,
            "completionTokens": None,
            "totalTokens": None,
            "note": (
                "本次任务未发起远程 AI 模型请求"
                if not executed_calls
                else "当前 AI 基座接口响应未返回 Token 统计字段"
            ),
        }

    total_ai_elapsed_ms = round(
        sum(float(c.get("elapsedMs") or 0.0) for c in executed_calls),
        2,
    )

    timeline: list[dict[str, Any]] = [
        {
            "id": "tl-deterministic-parse",
            "timestamp": now_iso,
            "stage": "deterministic_compare",
            "stageLabel": "确定性解析与结构化比对",
            "role": "deterministic_engine",
            "engine": "deterministic_rules",
            "verdict": verdict,
            "summary": (
                f"完成 PDF 文本/表格/矢量/对象与视觉比对，共检出差异 {diff_count} 项"
                f"（原生快速通道 {native_fast_pages} 页，全页栅格视觉 {full_raster_pages} 页，耗时 {stage_timings_ms.get('totalMs', 0):.0f} ms）"
            ),
            "adopted": True,
            "adoptionReason": "确定性比对引擎结果作为系统唯一权威依据",
            "traceId": "",
        }
    ]
    if traditional_ocr_used:
        timeline.append(
            {
                "id": "tl-traditional-ocr",
                "timestamp": now_iso,
                "stage": "traditional_ocr",
                "stageLabel": "传统 OCR / 二维码识别",
                "role": "traditional_ocr",
                "engine": traditional_ocr_label,
                "verdict": ocr_state,
                "summary": f"本地传统 OCR（{traditional_ocr_label}）处理 {ocr_pages_count} 页（非 AI 大模型调用，耗时 {stage_timings_ms.get('ocrQrMs', 0):.0f} ms）",
                "adopted": True,
                "adoptionReason": "扫描页/乱码页/图文混排区域由本地传统 OCR 提供文本层证据",
                "traceId": "",
            }
        )

    for call_rec in ordered_calls:
        st = str(call_rec.get("status") or "")
        role = "ai_suggestion" if st == "succeeded" else "ai_lifecycle"
        summary_txt = (
            str(call_rec.get("verdictConclusion") or call_rec.get("recognitionResult") or call_rec.get("outputSummary") or "")
            or str(call_rec.get("errorMessage") or call_rec.get("adoptionReason") or st)
        )
        timeline.append(
            {
                "id": f"tl-call-{call_rec.get('traceId')}",
                "timestamp": str(call_rec.get("finishedAt") or call_rec.get("startedAt") or now_iso),
                "stage": str(call_rec.get("stage") or "ai_call"),
                "stageLabel": str(call_rec.get("stageLabel") or "AI 基座调用"),
                "role": role,
                "engine": "ai_base",
                "model": str(call_rec.get("model") or model_id),
                "verdict": st,
                "summary": summary_txt[:240],
                "adopted": call_rec.get("adopted"),
                "adoptionReason": str(call_rec.get("adoptionReason") or ""),
                "traceId": str(call_rec.get("traceId") or ""),
            }
        )

    conflicts_cnt = len((llm_assist or {}).get("conflicts") or []) if isinstance(llm_assist, dict) else 0
    sys_reason = (
        "确定性引擎输出主裁决（Batch LLM 仅为只读辅助分析，且已驳回 AI 冲突建议）"
        if conflicts_cnt > 0
        else (
            "确定性引擎输出主裁决（AI 辅助结论仅用于摘要聚类与只读注释，不覆盖主结论）"
            if succeeded_calls
            else "本次比对未依赖远程 AI 模型，由确定性引擎直接输出主裁决"
        )
    )
    timeline.append(
        {
            "id": "tl-system-final-verdict",
            "timestamp": now_iso,
            "stage": "system_verdict",
            "stageLabel": "系统最终裁决",
            "role": "system_verdict",
            "engine": "deterministic_rules",
            "verdict": verdict,
            "verdictCode": verdict_code,
            "summary": "；".join(verdict_reasons[:3]) if verdict_reasons else f"系统最终结论：{verdict}",
            "adopted": True,
            "adoptionReason": sys_reason,
            "traceId": "",
        }
    )

    adopted_count = sum(1 for c in ordered_calls if c.get("adopted") is True)
    rejected_count = sum(1 for c in ordered_calls if c.get("adopted") is False)
    readonly_count = sum(
        1 for c in ordered_calls if c.get("status") == "succeeded" and c.get("adopted") is None
    )
    skipped_or_degraded = sum(
        1 for c in ordered_calls if c.get("status") in {"skipped", "degraded_unconfigured", "failed", "timeout"}
    )

    return {
        "configured": configured_flag,
        "executed": len(executed_calls) > 0,
        "succeededCount": len(succeeded_calls),
        "failedCount": len(failed_calls),
        "totalCallsRecorded": len(ordered_calls),
        "totalElapsedMs": total_ai_elapsed_ms,
        "provider": "AI 基座平台",
        "model": model_id,
        "processingEngines": {
            "aiBaseUsed": len(succeeded_calls) > 0,
            "aiBaseAttempted": len(executed_calls) > 0,
            "traditionalOcrUsed": traditional_ocr_used,
            "traditionalOcrEngine": traditional_ocr_label if traditional_ocr_used else "none",
            "traditionalOcrPages": ocr_pages_count,
            "ruleEngineUsed": True,
            "visualEngineUsed": visual_state not in {"not_present", "skipped_by_mode"},
            "visualAuditMode": resolve_feature_flags().visual_mode,
            "nativeFastPathPages": native_fast_pages,
            "fullRasterPages": full_raster_pages,
        },
        "tokenSummary": token_summary,
        "adoptionSummary": {
            "adoptedCount": adopted_count,
            "rejectedOrOverriddenCount": rejected_count,
            "readOnlySuggestionCount": readonly_count,
            "skippedOrDegradedCount": skipped_or_degraded,
        },
        "calls": ordered_calls,
        "timeline": timeline,
    }


def compare_pdf_bytes(
    old_bytes: bytes,
    new_bytes: bytes,
    *,
    task_id: str,
    old_name: str,
    new_name: str,
    heatmap_dir: str | Path | None = None,
    save_heatmaps_only_on_diff: bool = False,
    render_backend: str = "pymupdf",
    enable_semantic_verify: bool = False,
    semantic_verifier: Any = None,
    include_page_texts: bool = False,
    document_type: str | None = None,
    include_core_checks: bool = False,
    llm_assist_config: dict[str, Any] | None = None,
    llm_enabled: bool | None = None,
    llm_client: Any = None,
    progress_callback: Any = None,
    compare_mode: str | None = None,
    verification_mode: str | None = None,
    document_profile: str | None = None,
) -> dict[str, Any]:
    from app.services import model_scene

    t_total_start = time.monotonic()
    stage_timings_ms: dict[str, float] = {}
    active_verification_mode = normalize_verification_mode(verification_mode, compare_mode=compare_mode)
    is_strict = active_verification_mode == VerificationMode.STRICT
    active_doc_profile = resolve_document_spec_profile(document_profile)
    strategy_fp = build_strategy_fingerprint(active_verification_mode.value, active_doc_profile.profile_id)
    active_compare_mode = normalize_compare_mode(compare_mode)
    if is_strict and active_compare_mode == CompareMode.ADAPTIVE_COMPARE:
        active_compare_mode = CompareMode.FULL_COMPARE
    document_spec_report: dict[str, Any] | None = None
    visual_precision_telemetry: dict[str, Any] | None = None

    def _report_progress(stage: str, message: str, percent: int) -> None:
        if progress_callback is None:
            return
        try:
            progress_callback(stage, message, percent)
        except Exception:
            pass

    _report_progress("extract", "正在解析两份 PDF 文档结构与文本层...", 5)
    t_extract = time.monotonic()
    with ExitStack() as stack:
        identical_bytes = (
            bool(old_bytes)
            and len(old_bytes) == len(new_bytes)
            and hashlib.sha256(old_bytes).digest() == hashlib.sha256(new_bytes).digest()
        )
        old_session = stack.enter_context(DocumentSession(old_bytes, render_backend=render_backend))
        if identical_bytes:
            new_session = old_session
            old_doc = _load(
                old_bytes,
                session=old_session,
                fast_identical=True,
                include_page_texts=include_page_texts,
            )
            new_doc = old_doc
        else:
            new_session = stack.enter_context(DocumentSession(new_bytes, render_backend=render_backend))
            import threading as _threading

            _ext_lock = _threading.Lock()
            _ext_state = {"old_done": 0, "old_tot": 0, "new_done": 0, "new_tot": 0}

            def _make_ext_cb(side_key: str):
                def _cb(done: int, total: int) -> None:
                    with _ext_lock:
                        _ext_state[f"{side_key}_done"] = max(0, int(done))
                        _ext_state[f"{side_key}_tot"] = max(1, int(total))
                        sum_done = _ext_state["old_done"] + _ext_state["new_done"]
                        sum_tot = max(1, _ext_state["old_tot"] + _ext_state["new_tot"])
                    pct = 5 + int(round(15.0 * min(1.0, sum_done / float(sum_tot))))
                    _report_progress("extract", f"正在解析两份 PDF 页面结构 ({sum_done}/{sum_tot})...", pct)

                return _cb

            # Parallelize old/new document extraction across 2 threads unless worker thread budget is 1
            raw_worker_threads = (os.environ.get("PDF_COMPARE_WORKER_THREADS") or "").strip()
            extract_budget = (
                max(1, int(raw_worker_threads))
                if raw_worker_threads.isdigit() and int(raw_worker_threads) >= 1
                else max(1, os.cpu_count() or 1)
            )
            if extract_budget >= 2:
                with ThreadPoolExecutor(max_workers=2, thread_name_prefix="pdf-extract") as pool:
                    fut_old = pool.submit(_load, old_bytes, old_session, page_progress_callback=_make_ext_cb("old"))
                    fut_new = pool.submit(_load, new_bytes, new_session, page_progress_callback=_make_ext_cb("new"))
                    old_doc = fut_old.result()
                    new_doc = fut_new.result()
            else:
                old_doc = _load(old_bytes, session=old_session, page_progress_callback=_make_ext_cb("old"))
                new_doc = _load(new_bytes, session=new_session, page_progress_callback=_make_ext_cb("new"))
        stage_timings_ms["extractMs"] = round((time.monotonic() - t_extract) * 1000.0, 2)
        empty_view = {
            "ok": False,
            "error": "预检失败",
            "sha256": "",
            "size": 0,
            "pageCount": 0,
            "pdfVersion": "",
            "metadata": {},
            "nativeTextPages": 0,
            "imageCount": 0,
            "drawingCount": 0,
            "fonts": [],
            "pages": [],
        }
        old_view = preflight_view(old_doc) if old_doc.get("ok") else {**empty_view, "error": old_doc.get("error") or "预检失败", "sha256": old_doc.get("sha256") or "", "size": old_doc.get("size") or 0}
        new_view = preflight_view(new_doc) if new_doc.get("ok") else {**empty_view, "error": new_doc.get("error") or "预检失败", "sha256": new_doc.get("sha256") or "", "size": new_doc.get("size") or 0}

        active_policy, policy_info = resolve_policy(
            document_type,
            old_doc,
            new_doc,
            old_name,
            new_name,
        )
        doc_identity = (
            active_policy.extract_document_identity(old_doc, new_doc, old_name, new_name)
            if (old_doc.get("ok") and new_doc.get("ok"))
            else DocumentIdentity(document_type=active_policy.policy_id, document_key="")
        )
        policy_context = PolicyDiffContext(
            old_doc=old_doc,
            new_doc=new_doc,
            identity=doc_identity,
        )

        pairs: list[dict[str, Any]] = []
        diffs: list[dict[str, Any]] = []
        visual_pages: list[dict[str, Any]] = []
        visual_state = "not_present"
        ocr_state = "not_run"
        qr_state = "not_implemented"
        objects_state = "not_present"
        integrity_state = "not_present"
        pdf_objects_summary: dict[str, Any] = {}
        qr_diffs: list[dict[str, Any]] = []
        ledger = EvidenceLedger()
        feature_flags = resolve_feature_flags()
        layout_health: dict[str, Any] | None = None

        qr_uninspected: list[dict[str, Any]] = []
        table_uninspected: list[dict[str, Any]] = []
        mode_uninspected: list[dict[str, Any]] = []
        verified_old_tables: set[tuple[int, int]] | None = None
        verified_new_tables: set[tuple[int, int]] | None = None
        table_audit: dict[str, Any] = {}
        graphics_audit: dict[str, Any] = {}
        qr_audit: dict[str, Any] = {}
        semantic_roi_report: dict[str, Any] = {
            "eligiblePairs": 0,
            "candidateCount": 0,
            "executedCount": 0,
            "diffCount": 0,
            "skippedBudgetCount": 0,
            "skippedAspectMismatchCount": 0,
            "failedCount": 0,
            "totalMegapixels": 0.0,
            "elapsedMs": 0.0,
            "roiVerifiedPairs": [],
            "uninspectedRegions": [],
        }
        reflow_audits: list[dict[str, Any]] = []
        captured_ai_calls: list[dict[str, Any]] = []
        short_circuit_pairs: list[dict[str, Any]] = []
        mode_skipped_pairs: list[dict[str, Any]] = []
        active_pairs: list[dict[str, Any]] = []
        fast_path_audit: dict[str, Any] | None = None

        if old_doc.get("ok") and new_doc.get("ok"):
            identical = identical_bytes
            if identical:
                ocr_state = "not_needed"
                qr_state = "verified"
                for page in old_doc["pages"]:
                    page.setdefault("ocrBlocks", [])
                    page.setdefault("qrCodes", [])
                pairs = [
                    {
                        "relation": "one_to_one",
                        "oldPages": [int(p["pageNumber"])],
                        "newPages": [int(p["pageNumber"])],
                        "oldPage": int(p["pageNumber"]),
                        "newPage": int(p["pageNumber"]),
                        "score": 1.0,
                        "confident": True,
                        "needsReview": False,
                        "reason": "两份 PDF 字节完全一致，按页序一对一对应",
                        "mappingStatus": "confirmed",
                        "mappingTrack": "track_a_identical_bytes",
                    }
                    for p in old_doc["pages"]
                ]
                active_pairs = list(pairs)
                diffs = []

                t_obj = time.monotonic()
                obj_diffs, objects_state, integrity_state, pdf_objects_summary = inspect_pdf_objects(
                    old_bytes,
                    new_bytes,
                    old_doc,
                    new_doc,
                    pairs,
                    old_session=old_session,
                    new_session=new_session,
                    identical_bytes=True,
                )
                # 同一文件字节级相同：图形和视觉差分为零，仍保留对象/签章自检与文档规范核验结果
                visual_diffs, visual_pages, visual_state = [], [], "verified"
                semantic_roi_report: dict[str, Any] = {
                    "eligiblePairs": 0,
                    "candidateCount": 0,
                    "executedCount": 0,
                    "diffCount": 0,
                    "skippedBudgetCount": 0,
                    "skippedAspectMismatchCount": 0,
                    "failedCount": 0,
                    "totalMegapixels": 0.0,
                    "elapsedMs": 0.0,
                    "roiVerifiedPairs": [],
                    "uninspectedRegions": [],
                }
                diffs.extend(obj_diffs)
                if is_strict or active_doc_profile.profile_id != "none":
                    spec_diffs, document_spec_report = inspect_document_spec_and_geometry(
                        old_doc["pages"],
                        new_doc["pages"],
                        pairs,
                        profile=active_doc_profile,
                    )
                    diffs.extend(spec_diffs)
                fast_path_audit = {
                    "fileByteIdentical": True,
                    "specChecked": bool(document_spec_report is not None),
                    "specCompliant": (
                        bool(document_spec_report.get("compliant", True))
                        if isinstance(document_spec_report, dict)
                        else True
                    ),
                    "integrityStatus": integrity_state,
                    "objectsStatus": objects_state,
                }
                if diffs:
                    ledger.record(diffs)
                confident = [
                    pair for pair in pairs if pair["relation"] == "one_to_one" and pair.get("confident")
                ]
                visual_pages = [
                    {
                        "oldPage": int(pair["oldPage"]),
                        "newPage": int(pair["newPage"]),
                        "ssimBefore": 1.0,
                        "ssimAfter": 1.0,
                        "meanAbsDiffBefore": 0.0,
                        "meanAbsDiffAfter": 0.0,
                        "shiftDx": 0.0,
                        "shiftDy": 0.0,
                        "heatmapBefore": "",
                        "heatmapAfter": "",
                        "identicalBytes": True,
                    }
                    for pair in confident
                ]
                stage_timings_ms["objectsAndGraphicsMs"] = round((time.monotonic() - t_obj) * 1000.0, 2)
            else:
                _report_progress("ocr_qr", "正在执行扫描/混排页 OCR 与二维码检测...", 22)
                t_ocr = time.monotonic()
                pre_pairs: list[dict[str, Any]] | None = None
                if (
                    resolve_feature_flags().skip_unchanged_hybrid_ocr
                    and any(p.get("needsHybridOcr") and p.get("textExtractable") for p in old_doc["pages"])
                    and any(p.get("needsHybridOcr") and p.get("textExtractable") for p in new_doc["pages"])
                ):
                    pre_pairs = match_pages(
                        old_doc["pages"],
                        new_doc["pages"],
                        strict_mode=is_strict,
                        old_doc_handle=old_session.doc,
                        new_doc_handle=new_session.doc,
                    )
                _, ocr_state, _ = apply_ocr_and_qr(
                    old_bytes,
                    new_bytes,
                    old_doc["pages"],
                    new_doc["pages"],
                    old_session=old_session,
                    new_session=new_session,
                    progress_callback=progress_callback,
                    pre_pairs=pre_pairs,
                    policy_id=active_policy.policy_id,
                )
                stage_timings_ms["ocrQrMs"] = round((time.monotonic() - t_ocr) * 1000.0, 2)
                _report_progress("match", "正在执行全局页面序列对齐...", 68)
                t_match = time.monotonic()
                pairs = (
                    pre_pairs
                    if (pre_pairs is not None and ocr_state == "not_needed")
                    else match_pages(
                        old_doc["pages"],
                        new_doc["pages"],
                        strict_mode=is_strict,
                        old_doc_handle=old_session.doc,
                        new_doc_handle=new_session.doc,
                    )
                )
                stage_timings_ms["matchMs"] = round((time.monotonic() - t_match) * 1000.0, 2)

                # PDF 内部对象与数字签章始终全量核验（并在自适应路由前提供页级对象风险集合）
                t_obj = time.monotonic()
                obj_diffs, objects_state, integrity_state, pdf_objects_summary = inspect_pdf_objects(
                    old_bytes,
                    new_bytes,
                    old_doc,
                    new_doc,
                    pairs,
                    old_session=old_session,
                    new_session=new_session,
                    identical_bytes=False,
                )
                obj_risk_old = {int(d["oldPage"]) for d in obj_diffs if d.get("oldPage")}
                obj_risk_new = {int(d["newPage"]) for d in obj_diffs if d.get("newPage")}

                old_by_no = {int(p["pageNumber"]): p for p in old_doc["pages"]}
                new_by_no = {int(p["pageNumber"]): p for p in new_doc["pages"]}
                short_circuit_blocked_reasons: dict[str, int] = {}
                if active_compare_mode == CompareMode.ADAPTIVE_COMPARE:
                    # 预检每对页是否满足严格 fp_v2 一致指纹短路条件；邻页有非1:1/重排/续排/非短路表页时不短路以保护跨页续排与续表拼接
                    prelim_sc: list[bool] = []
                    prelim_structural_break: list[bool] = []
                    for pair in pairs:
                        is_clean_1to1 = (
                            pair["relation"] == "one_to_one"
                            and bool(pair.get("confident"))
                            and not bool(pair.get("reordered"))
                            and not bool(pair.get("reflowSpillover"))
                            and pair.get("oldPage") is not None
                            and pair.get("newPage") is not None
                        )
                        is_true_structural_break = (
                            pair["relation"] != "one_to_one"
                            or not bool(pair.get("confident"))
                            or bool(pair.get("reflowSpillover"))
                            or (bool(pair.get("reordered")) and pair.get("oldPage") != pair.get("newPage"))
                        )
                        prelim_structural_break.append(is_true_structural_break)
                        if is_clean_1to1:
                            op_obj = old_by_no[int(pair["oldPage"])]
                            np_obj = new_by_no[int(pair["newPage"])]
                            sc_ok, sc_reason = can_short_circuit_identical_page_pair(
                                op_obj,
                                np_obj,
                                object_risk_old_pages=obj_risk_old,
                                object_risk_new_pages=obj_risk_new,
                            )
                            if not sc_ok:
                                short_circuit_blocked_reasons[sc_reason] = short_circuit_blocked_reasons.get(sc_reason, 0) + 1
                            prelim_sc.append(sc_ok)
                        else:
                            short_circuit_blocked_reasons["non_confident_or_structural_pair"] = (
                                short_circuit_blocked_reasons.get("non_confident_or_structural_pair", 0) + 1
                            )
                            prelim_sc.append(False)
                    for idx_p, pair in enumerate(pairs):
                        sc_ok = prelim_sc[idx_p]
                        if sc_ok:
                            op_obj = old_by_no[int(pair["oldPage"])]
                            np_obj = new_by_no[int(pair["newPage"])]
                            prev_break = idx_p > 0 and prelim_structural_break[idx_p - 1]
                            next_break = idx_p + 1 < len(pairs) and prelim_structural_break[idx_p + 1]
                            if prev_break or next_break:
                                sc_ok = False
                                short_circuit_blocked_reasons["adjacent_reflow_or_structural_pair"] = (
                                    short_circuit_blocked_reasons.get("adjacent_reflow_or_structural_pair", 0) + 1
                                )
                            elif op_obj.get("tables") or np_obj.get("tables"):
                                prev_not_sc = idx_p > 0 and not prelim_sc[idx_p - 1]
                                next_not_sc = idx_p + 1 < len(pairs) and not prelim_sc[idx_p + 1]
                                if prev_not_sc or next_not_sc:
                                    sc_ok = False
                                    short_circuit_blocked_reasons["adjacent_table_continuation_guard"] = (
                                        short_circuit_blocked_reasons.get("adjacent_table_continuation_guard", 0) + 1
                                    )
                        if sc_ok:
                            short_circuit_pairs.append(pair)
                        else:
                            active_pairs.append(pair)
                elif active_compare_mode == CompareMode.CORE_FIELDS_COMPARE:
                    cand_old = select_core_fields_candidate_pages(old_doc["pages"], policy_id=active_policy.policy_id)
                    cand_new = select_core_fields_candidate_pages(new_doc["pages"], policy_id=active_policy.policy_id)
                    for pair in pairs:
                        if pair["relation"] == "one_to_one" and pair.get("confident"):
                            op_no = int(pair["oldPage"]) if pair.get("oldPage") is not None else -1
                            np_no = int(pair["newPage"]) if pair.get("newPage") is not None else -1
                            if op_no in cand_old or np_no in cand_new or op_no in obj_risk_old or np_no in obj_risk_new:
                                active_pairs.append(pair)
                            else:
                                mode_skipped_pairs.append(pair)
                                mode_uninspected.append(
                                    {
                                        "side": "pair",
                                        "oldPage": pair.get("oldPage"),
                                        "newPage": pair.get("newPage"),
                                        "module": "compare_mode",
                                        "reason": "skipped_by_core_fields_compare_mode",
                                        "blocking": False,
                                    }
                                )
                        else:
                            active_pairs.append(pair)
                else:
                    active_pairs = list(pairs)

                _report_progress("align_diff", "正在执行表格与条款结构化差异分析...", 75)
                t_struct = time.monotonic()
                qr_diffs, qr_audit = diff_qr_pages_with_audit(old_doc["pages"], new_doc["pages"], active_pairs)
                qr_state, qr_uninspected = evaluate_qr_coverage(
                    old_doc["pages"],
                    new_doc["pages"],
                    active_pairs + short_circuit_pairs,
                    verified_reflow_old_pages=qr_audit.get("verifiedReflowOldPages"),
                    verified_reflow_new_pages=qr_audit.get("verifiedReflowNewPages"),
                )
                table_diffs, table_audit = diff_tables_with_audit(old_doc["pages"], new_doc["pages"], active_pairs)
                verified_old_tables = set(table_audit.get("verifiedOldTables") or set())
                verified_new_tables = set(table_audit.get("verifiedNewTables") or set())
                # 自适应一致指纹短路页上若存在完全相同的表格，显式记入已核验表集合以保持表覆盖统计准确
                for sc_pair in short_circuit_pairs:
                    op_no = int(sc_pair["oldPage"])
                    np_no = int(sc_pair["newPage"])
                    for t_idx in range(len(old_by_no[op_no].get("tables") or [])):
                        verified_old_tables.add((op_no, t_idx))
                    for t_idx in range(len(new_by_no[np_no].get("tables") or [])):
                        verified_new_tables.add((np_no, t_idx))
                _, table_uninspected, _ = collect_table_coverage(
                    old_doc["pages"],
                    new_doc["pages"],
                    pairs,
                    verified_old_tables=verified_old_tables,
                    verified_new_tables=verified_new_tables,
                )
                diffs = diff_matched_pages(
                    old_doc["pages"],
                    new_doc["pages"],
                    active_pairs,
                    verified_old_table_boxes=table_audit.get("verifiedOldBoxes"),
                    verified_new_table_boxes=table_audit.get("verifiedNewBoxes"),
                    matched_table_pairs=table_audit.get("matchedPairs"),
                    reflow_audit_out=reflow_audits,
                    all_pairs=pairs,
                    strict_mode=is_strict,
                )
                diffs.extend(table_diffs)
                stage_timings_ms["tablesAndTextMs"] = round((time.monotonic() - t_struct) * 1000.0, 2)

                t_gfx = time.monotonic()
                gfx_diffs, graphics_audit = diff_graphics_with_audit(
                    old_doc["pages"],
                    new_doc["pages"],
                    active_pairs,
                    old_session=old_session,
                    new_session=new_session,
                    strict_mode=is_strict,
                )
                diffs.extend(gfx_diffs)
                diffs.extend(qr_diffs)
                diffs.extend(obj_diffs)
                if is_strict:
                    spec_diffs, document_spec_report = inspect_document_spec_and_geometry(
                        old_doc["pages"],
                        new_doc["pages"],
                        pairs,
                        profile=active_doc_profile,
                    )
                    typo_diffs = inspect_strict_typography_and_layout(
                        old_doc["pages"],
                        new_doc["pages"],
                        active_pairs,
                    )
                    diffs.extend(spec_diffs)
                    diffs.extend(typo_diffs)
                ledger.record(diffs)
                if feature_flags.layout_health:
                    layout_old_pages = (
                        [old_by_no[int(p["oldPage"])] for p in active_pairs if p.get("oldPage") in old_by_no]
                        if (short_circuit_pairs or mode_skipped_pairs)
                        else old_doc["pages"]
                    )
                    layout_new_pages = (
                        [new_by_no[int(p["newPage"])] for p in active_pairs if p.get("newPage") in new_by_no]
                        if (short_circuit_pairs or mode_skipped_pairs)
                        else new_doc["pages"]
                    )
                    layout_diffs, layout_health = run_layout_health_audit(
                        layout_old_pages, layout_new_pages, active_pairs, diffs
                    )
                    ledger.record(layout_diffs)
                    diffs.extend(layout_diffs)
                diffs = dedupe_and_cluster_structural_diffs(
                    diffs,
                    old_pages=old_doc["pages"],
                    new_pages=new_doc["pages"],
                    ledger=ledger,
                )
                if is_strict:
                    # Guard against fusion.py tolerant benign_font_family_mapping downgrade in strict mode
                    for d in diffs:
                        ev_d = d.get("evidence") if isinstance(d.get("evidence"), dict) else {}
                        if ev_d.get("strictMode") and ev_d.get("toleranceLayer") in {
                            "major_typography_change",
                            "major_business_shift",
                        }:
                            if d.get("risk") == "low":
                                d["risk"] = "medium"
                            if ev_d.get("informational"):
                                ev_d["informational"] = False
                            d["needsReview"] = True
                stage_timings_ms["objectsAndGraphicsMs"] = round(
                    ((t_struct - t_obj) + (time.monotonic() - t_gfx)) * 1000.0,
                    2,
                )
                _report_progress("visual_verify", "正在执行 OCR 像素级视觉复核...", 84)
                t_vverify = time.monotonic()
                visual_reg_cache: dict[tuple[int, int], dict[str, Any]] = {}
                diffs = verify_ocr_diffs_visually(
                    diffs,
                    old_doc["pages"],
                    new_doc["pages"],
                    active_pairs,
                    old_session=old_session,
                    new_session=new_session,
                    registration_cache=visual_reg_cache,
                )
                stage_timings_ms["visualVerifyMs"] = round((time.monotonic() - t_vverify) * 1000.0, 2)
                explained = collect_explained_boxes(diffs)
                heat_path = Path(heatmap_dir) if heatmap_dir else None
                _report_progress(
                    "visual_compare",
                    "正在执行严格全分辨率确定性视觉与 ImageMask 核验..." if is_strict else "正在执行全页配准与局部视觉比对...",
                    91,
                )
                t_vcomp = time.monotonic()
                if is_strict:
                    visual_diffs, active_visual_pages, visual_state, visual_precision_telemetry = (
                        run_strict_deterministic_visual_chain(
                            old_session.doc,
                            new_session.doc,
                            old_doc["pages"],
                            new_doc["pages"],
                            active_pairs,
                            heatmap_dir=heat_path,
                            only_on_diff=save_heatmaps_only_on_diff,
                            structural_diffs=diffs,
                        )
                    )
                else:
                    visual_diffs, active_visual_pages, visual_state = compare_visual(
                        old_bytes,
                        new_bytes,
                        old_doc["pages"],
                        new_doc["pages"],
                        active_pairs,
                        heat_path,
                        explained_boxes=explained,
                        only_on_diff=save_heatmaps_only_on_diff,
                        old_session=old_session,
                        new_session=new_session,
                        structural_diffs=diffs,
                        registration_cache=visual_reg_cache,
                    )
                    # Tolerant content safety net: 1-bit ImageMask native XOR check prevents
                    # 96 DPI downsampling from missing decimal dots / single-char edits on 600 DPI clauses.
                    im_safety_diffs = run_tolerant_imagemask_content_safety_check(
                        old_session.doc,
                        new_session.doc,
                        old_doc["pages"],
                        new_doc["pages"],
                        active_pairs,
                        existing_visual_diffs=visual_diffs,
                    )
                    if im_safety_diffs:
                        visual_diffs = list(visual_diffs) + im_safety_diffs
                visual_pages = list(active_visual_pages)
                for sc_pair in short_circuit_pairs:
                    visual_pages.append(
                        {
                            "oldPage": int(sc_pair["oldPage"]),
                            "newPage": int(sc_pair["newPage"]),
                            "visualStatus": "verified",
                            "visualMode": "adaptive_fingerprint_short_circuit",
                            "nativeFastPath": True,
                            "fastPathReason": "identical_healthy_native_fingerprint",
                            "degradedReason": "",
                            "ssimBefore": 1.0,
                            "ssimAfter": 1.0,
                            "meanAbsDiffBefore": 0.0,
                            "meanAbsDiffAfter": 0.0,
                            "shiftDx": 0.0,
                            "shiftDy": 0.0,
                            "rotationDeg": 0.0,
                            "scaleRatio": 1.0,
                            "heatmapBefore": "",
                            "heatmapAfter": "",
                        }
                    )
                for sk_pair in mode_skipped_pairs:
                    visual_pages.append(
                        {
                            "oldPage": sk_pair.get("oldPage"),
                            "newPage": sk_pair.get("newPage"),
                            "visualStatus": "skipped_by_mode",
                            "visualMode": active_compare_mode.value,
                            "nativeFastPath": False,
                            "skippedReason": "skipped_by_core_fields_compare_mode",
                            "fastPathReason": "skipped_by_core_fields_compare_mode",
                            "degradedReason": "",
                            "ssimBefore": None,
                            "ssimAfter": None,
                            "meanAbsDiffBefore": None,
                            "meanAbsDiffAfter": None,
                            "shiftDx": 0.0,
                            "shiftDy": 0.0,
                            "rotationDeg": 0.0,
                            "scaleRatio": 1.0,
                            "heatmapBefore": "",
                            "heatmapAfter": "",
                        }
                    )
                visual_pages.sort(key=lambda vp: (int(vp.get("oldPage") or 0), int(vp.get("newPage") or 0)))
                if short_circuit_pairs and visual_state == "not_present":
                    visual_state = "verified"
                if mode_skipped_pairs:
                    visual_state = "partially_verified" if any(vp.get("visualStatus") == "verified" for vp in visual_pages) else "skipped_by_mode"
                stage_timings_ms["visualCompareMs"] = round((time.monotonic() - t_vcomp) * 1000.0, 2)
                ledger.record(visual_diffs, source_hint="visual")
                diffs.extend(visual_diffs)

                # Phase 2: Semantic ROI Visual Comparison on non-full-verified pairs (cross-orientation / reflow)
                semantic_roi_report = {
                    "eligiblePairs": 0,
                    "candidateCount": 0,
                    "executedCount": 0,
                    "diffCount": 0,
                    "skippedBudgetCount": 0,
                    "skippedAspectMismatchCount": 0,
                    "failedCount": 0,
                    "totalMegapixels": 0.0,
                    "elapsedMs": 0.0,
                    "roiVerifiedPairs": [],
                    "uninspectedRegions": [],
                }
                if visual_state != "verified" and active_pairs:
                    t_roi = time.monotonic()
                    roi_diffs, semantic_roi_report = run_semantic_roi_visual_audit(
                        old_doc["pages"],
                        new_doc["pages"],
                        active_pairs,
                        old_session=old_session,
                        new_session=new_session,
                        visual_pages=visual_pages,
                    )
                    # Deduplicate stamp/image ROI diffs already reported by graphics channel on same pages
                    existing_gfx_keys = {
                        (int(d.get("oldPage") or 0), int(d.get("newPage") or 0), str((d.get("evidence") or {}).get("kind") or ""))
                        for d in gfx_diffs
                    }
                    kept_roi_diffs = []
                    for rd in roi_diffs:
                        rk = str((rd.get("evidence") or {}).get("roiKind") or "")
                        op_k = int(rd.get("oldPage") or 0)
                        np_k = int(rd.get("newPage") or 0)
                        if rk == "stamp" and (op_k, np_k, "stamp_content_changed") in existing_gfx_keys:
                            continue
                        if rk == "image" and (op_k, np_k, "image_content") in existing_gfx_keys:
                            continue
                        kept_roi_diffs.append(rd)
                    if kept_roi_diffs:
                        ledger.record(kept_roi_diffs, source_hint="visual")
                        diffs.extend(kept_roi_diffs)
                    stage_timings_ms["semanticRoiVisualMs"] = round((time.monotonic() - t_roi) * 1000.0, 2)

            _report_progress("finalize", "正在生成核验结论与核心字段对照...", 96)
            t_fin = time.monotonic()
            if not is_strict:
                diffs = refine_semantic_diffs(diffs, old_doc["pages"], new_doc["pages"])
            apply_calibrated_confidence(diffs, old_doc["pages"], new_doc["pages"], pairs)
            if enable_semantic_verify or semantic_verifier is not None:
                with model_scene.capture_ai_traces() as sem_traces:
                    run_semantic_verification(diffs, verifier=semantic_verifier)
                captured_ai_calls.extend(sem_traces)
            if not is_strict:
                for diff in diffs:
                    adjusted = active_policy.adjust_diff_risk(diff, policy_context)
                    if adjusted:
                        diff.update(adjusted)
            stage_timings_ms["finalizeAndPolicyMs"] = round((time.monotonic() - t_fin) * 1000.0, 2)

        for index, diff in enumerate(diffs, start=1):
            diff["id"] = f"DIFF-{index:04d}"
        if feature_flags.char_bbox:
            attach_char_level_bboxes(
                diffs, old_doc["pages"], new_doc["pages"], old_session=old_session, new_session=new_session,
            )
        diff_cards, noise_tiers = build_diff_cards_and_tiers(diffs)
        t_evt = time.monotonic()
        difference_events = build_difference_events(diffs, pairs=pairs, ledger=ledger)
        stage_timings_ms["evidenceFusionMs"] = round((time.monotonic() - t_evt) * 1000.0, 2)
        diff_id_to_event = {str(d.get("id") or ""): str(d.get("eventId") or "") for d in diffs if d.get("eventId")}
        for card in diff_cards:
            p_evt = diff_id_to_event.get(str(card.get("primaryDiffId") or ""))
            if p_evt:
                card["eventId"] = p_evt
            card["eventIds"] = sorted(
                {diff_id_to_event[did] for did in (card.get("diffIds") or []) if did in diff_id_to_event}
            )

        coverage = _coverage(
            old_doc,
            new_doc,
            pairs,
            visual_state=visual_state,
            ocr_state=ocr_state,
            qr_state=qr_state,
            objects_state=objects_state,
            integrity_state=integrity_state,
            identical_bytes=identical_bytes,
            verified_old_tables=verified_old_tables,
            verified_new_tables=verified_new_tables,
            reflow_audits=reflow_audits,
            graphics_audit=graphics_audit,
        )
        if mode_skipped_pairs:
            if coverage.get("text") == "verified":
                coverage["text"] = "partially_verified"
            coverage["notes"].append(
                f"CORE_FIELDS_COMPARE 模式跳过了 {len(mode_skipped_pairs)} 对非核心候选页（Fail-Closed 拒绝判为整本一致）"
            )
        uninspected_regions = _collect_uninspected_regions(
            old_doc,
            new_doc,
            pairs,
            visual_state,
            identical_bytes=identical_bytes,
            visual_pages=visual_pages,
            pdf_objects_summary=pdf_objects_summary,
            qr_uninspected=qr_uninspected,
            table_uninspected=table_uninspected,
            reflow_audits=reflow_audits,
        )
        if mode_uninspected:
            uninspected_regions.extend(mode_uninspected)
        for roi_un in semantic_roi_report.get("uninspectedRegions") or []:
            uninspected_regions.append(roi_un)
        if isinstance(visual_precision_telemetry, dict):
            for vis_un in visual_precision_telemetry.get("uninspectedRegions") or []:
                uninspected_regions.append(vis_un)
        uninspected_regions = deduplicate_uninspected_regions(uninspected_regions)
        # 容错模式下剔除纯版式位移与字体格式变化；严格核验模式完整保留全部差异
        if not is_strict:
            diffs = [d for d in diffs if not is_layout_shift_diff(d)]

        # 页数完整性检查：严格模式零容差；容错模式少 3 页及以上必判严重缺页，排版重排少 1–2 页容忍
        page_count_integrity = evaluate_page_count_integrity(
            int(old_doc.get("pageCount") or 0),
            int(new_doc.get("pageCount") or 0),
            reflow_windows=len(reflow_audits),
            strict_mode=is_strict,
        )
        if not is_strict and page_count_integrity["status"] == "tolerant_reflow":
            diffs = [
                d
                for d in diffs
                if not (
                    str(d.get("diffType") or "").strip().lower() == "page_structure"
                    and str((d.get("evidence") or {}).get("kind") or "").strip().lower() == "missing"
                )
            ]
        elif page_count_integrity["status"] == "shortage":
            has_shortage_diff = any(
                str(d.get("diffType") or "").strip().lower() == "page_structure"
                and str((d.get("evidence") or {}).get("kind") or "").strip().lower() == "page_count_shortage"
                for d in diffs
            )
            if not has_shortage_diff:
                old_cnt = page_count_integrity["oldPageCount"]
                new_cnt = page_count_integrity["newPageCount"]
                miss_cnt = page_count_integrity["missingCount"]
                diffs.append(
                    {
                        "id": f"page-shortage-{old_cnt}-to-{new_cnt}",
                        "diffType": "page_structure",
                        "risk": "high",
                        "confidence": 1.0,
                        "needsReview": True,
                        "oldPage": None,
                        "newPage": None,
                        "oldText": f"基准文档共 {old_cnt} 页",
                        "newText": f"目标文档共 {new_cnt} 页（缺 {miss_cnt} 页）",
                        "oldBBox": None,
                        "newBBox": None,
                        "method": "page-count-integrity",
                        "evidence": {
                            "kind": "page_count_shortage",
                            "strictMode": is_strict,
                            "oldPageCount": old_cnt,
                            "newPageCount": new_cnt,
                            "missingCount": miss_cnt,
                            "tolerancePages": 0 if is_strict else LAYOUT_REFLOW_PAGE_TOLERANCE,
                            "note": page_count_integrity["note"],
                        },
                    }
                )
        elif is_strict and page_count_integrity["status"] == "extra_pages":
            has_extra_diff = any(
                str(d.get("diffType") or "").strip().lower() == "page_structure"
                and str((d.get("evidence") or {}).get("kind") or "").strip().lower() in {"added", "extra_pages"}
                for d in diffs
            )
            if not has_extra_diff:
                old_cnt = page_count_integrity["oldPageCount"]
                new_cnt = page_count_integrity["newPageCount"]
                diffs.append(
                    {
                        "id": f"page-extra-{old_cnt}-to-{new_cnt}",
                        "diffType": "page_structure",
                        "risk": "high",
                        "confidence": 1.0,
                        "needsReview": True,
                        "oldPage": None,
                        "newPage": None,
                        "oldText": f"基准文档共 {old_cnt} 页",
                        "newText": f"目标文档共 {new_cnt} 页（多 {new_cnt - old_cnt} 页）",
                        "oldBBox": None,
                        "newBBox": None,
                        "method": "page-count-integrity",
                        "evidence": {
                            "kind": "extra_pages",
                            "strictMode": True,
                            "oldPageCount": old_cnt,
                            "newPageCount": new_cnt,
                            "extraCount": new_cnt - old_cnt,
                            "tolerancePages": 0,
                            "note": page_count_integrity["note"],
                        },
                    }
                )

        unresolved_conflicts = ledger.export_unresolved_conflicts()
        verdict, verdict_code, verdict_reasons = _evaluate_verdict(
            diffs,
            coverage,
            old_doc,
            new_doc,
            unresolved_conflicts=unresolved_conflicts,
            uninspected_regions=uninspected_regions,
            identical_bytes=identical_bytes and bool(old_doc.get("ok")),
            strict_mode=is_strict,
        )
        standard_verdict = to_standard_verdict(verdict_code)

        # Build Engine v3.1 10-channel InspectionLedger from real execution receipts
        insp_ledger = InspectionLedger()
        all_pages_list = list(old_doc.get("pages") or []) + list(new_doc.get("pages") or [])
        total_pages_n = len(all_pages_list)

        def _count_channel_diffs(dtypes: set[str]) -> int:
            return sum(1 for d in diffs if str(d.get("diffType") or "") in dtypes and _substantive(d, strict_mode=is_strict))

        # text
        t_st = coverage["text"]
        t_rec = ChannelReceipt(channel="text", legacy_hint=t_st)
        if t_st == "not_needed":
            t_rec.not_applicable_confirmed = True
        elif t_st == "failed":
            t_rec.total_units = max(1, total_pages_n)
            t_rec.failed_units = t_rec.total_units
        elif t_st == "verified":
            t_rec.total_units = max(1, total_pages_n)
            t_diffs_n = _count_channel_diffs({"text", "business_content", "numeric"})
            t_rec.verified_diff_units = min(t_rec.total_units, t_diffs_n)
            t_rec.verified_consistent_units = max(0, t_rec.total_units - t_rec.verified_diff_units)
        else:
            t_un = sum(1 for r in uninspected_regions if r.get("module") in {"text", "alignment"})
            t_rec.total_units = max(1, total_pages_n)
            t_rec.not_executed_units = min(t_rec.total_units, max(1, t_un))
            t_rec.verified_consistent_units = max(0, t_rec.total_units - t_rec.not_executed_units)
        insp_ledger.set_receipt(t_rec)

        # tables
        tb_st = coverage["tables"]
        tb_rec = ChannelReceipt(channel="tables", legacy_hint=tb_st)
        total_tbl_units = sum(len(p.get("tables") or []) for p in all_pages_list)
        if tb_st == "not_present":
            tb_rec.not_applicable_confirmed = True
        elif tb_st == "failed":
            tb_rec.total_units = max(1, len(table_uninspected))
            tb_rec.failed_units = tb_rec.total_units
        else:
            tb_rec.total_units = max(1, total_tbl_units)
            tb_un = len(table_uninspected)
            tb_rec.not_executed_units = min(tb_rec.total_units, tb_un)
            done_tb = max(0, tb_rec.total_units - tb_rec.not_executed_units)
            tb_diff_n = _count_channel_diffs({"table_data"})
            tb_rec.verified_diff_units = min(done_tb, tb_diff_n)
            tb_rec.verified_consistent_units = max(0, done_tb - tb_rec.verified_diff_units)
        insp_ledger.set_receipt(tb_rec)

        # vectors
        v_st = coverage["vectors"]
        v_pages_n = sum(1 for p in all_pages_list if p.get("drawingCount"))
        v_rec = ChannelReceipt(
            channel="vectors",
            legacy_hint=v_st,
            missing_capabilities=list(graphics_audit.get("missingVectorCapabilities") or []),
        )
        if v_st == "not_present":
            v_rec.not_applicable_confirmed = True
        else:
            v_rec.total_units = max(1, v_pages_n)
            if v_st == "verified" and not v_rec.missing_capabilities:
                v_rec.verified_consistent_units = v_rec.total_units
            elif v_st == "skipped_by_mode":
                v_rec.not_executed_units = v_rec.total_units
            else:
                v_rec.partial_units = v_rec.total_units
        insp_ledger.set_receipt(v_rec)

        # stamps
        st_st = coverage["stamps"]
        st_pages_n = len(graphics_audit.get("stampPresentOldPages") or []) + len(graphics_audit.get("stampPresentNewPages") or [])
        st_rec = ChannelReceipt(
            channel="stamps",
            legacy_hint=st_st,
            missing_capabilities=list(graphics_audit.get("missingStampCapabilities") or []),
        )
        if st_st == "not_present":
            st_rec.not_applicable_confirmed = True
        else:
            st_rec.total_units = max(1, st_pages_n)
            if st_st == "verified" and not st_rec.missing_capabilities:
                st_rec.verified_consistent_units = st_rec.total_units
            elif st_st == "skipped_by_mode":
                st_rec.not_executed_units = st_rec.total_units
            else:
                st_rec.partial_units = st_rec.total_units
        insp_ledger.set_receipt(st_rec)

        # images
        im_st = coverage["images"]
        im_pages_n = sum(1 for p in all_pages_list if p.get("imageCount"))
        im_rec = ChannelReceipt(
            channel="images",
            legacy_hint=im_st,
            missing_capabilities=list(graphics_audit.get("missingImageCapabilities") or []),
        )
        if im_st == "not_present":
            im_rec.not_applicable_confirmed = True
        else:
            im_rec.total_units = max(1, im_pages_n)
            if im_st == "verified" and not im_rec.missing_capabilities:
                im_rec.verified_consistent_units = im_rec.total_units
            elif im_st == "skipped_by_mode":
                im_rec.not_executed_units = im_rec.total_units
            else:
                im_rec.partial_units = im_rec.total_units
        insp_ledger.set_receipt(im_rec)

        # qr
        q_st = coverage["qr"]
        q_rec = ChannelReceipt(channel="qr", legacy_hint=q_st)
        if q_st == "failed":
            q_rec.total_units = max(1, len(qr_uninspected))
            q_rec.failed_units = q_rec.total_units
        elif q_st == "verified":
            q_rec.total_units = max(1, len(pairs))
            q_diff_n = _count_channel_diffs({"qr"})
            q_rec.verified_diff_units = min(q_rec.total_units, q_diff_n)
            q_rec.verified_consistent_units = max(0, q_rec.total_units - q_rec.verified_diff_units)
        elif q_st == "skipped_by_mode":
            q_rec.total_units = max(1, len(qr_uninspected))
            q_rec.not_executed_units = q_rec.total_units
        else:
            q_rec.total_units = max(1, len(pairs))
            q_full = min(q_rec.total_units, int(qr_audit.get("comparedPairs") or 0))
            q_partial = min(max(0, q_rec.total_units - q_full), int(qr_audit.get("comparedReflowGroups") or 0))
            q_rec.verified_consistent_units = q_full
            q_rec.partial_units = q_partial
            q_rec.not_executed_units = max(0, q_rec.total_units - q_full - q_partial)
            if q_partial > 0:
                q_rec.missing_capabilities.append("reflow_1to1_qr_spatial_layout")
        insp_ledger.set_receipt(q_rec)

        # visual (distinguishes full-page verified vs local ROI verified vs skipped)
        vis_st = coverage["visual"]
        vis_rec = ChannelReceipt(channel="visual", legacy_hint=vis_st)
        vis_total_pairs = max(1, len(pairs))
        vis_full = sum(1 for vp in visual_pages if str(vp.get("visualStatus") or "") == "verified")
        vis_roi_pages = sum(1 for vp in visual_pages if str(vp.get("visualStatus") or "") == "roi_verified")
        vis_roi_sem = len(semantic_roi_report.get("roiVerifiedPairs") or [])
        vis_roi = max(vis_roi_pages, vis_roi_sem)
        vis_failed = sum(1 for vp in visual_pages if str(vp.get("visualStatus") or "") == "failed" or vp.get("error"))
        vis_degraded = sum(1 for vp in visual_pages if str(vp.get("visualStatus") or "") == "degraded")
        if vis_st == "not_present":
            vis_rec.not_applicable_confirmed = True
        else:
            vis_rec.total_units = vis_total_pairs
            vis_rec.verified_consistent_units = min(vis_total_pairs, vis_full)
            vis_rec.roi_verified_units = min(max(0, vis_total_pairs - vis_rec.verified_consistent_units), vis_roi)
            vis_rec.failed_units = min(vis_total_pairs, vis_failed)
            vis_rec.partial_units = min(
                max(0, vis_total_pairs - vis_rec.verified_consistent_units - vis_rec.roi_verified_units - vis_rec.failed_units),
                vis_degraded,
            )
            vis_rec.not_executed_units = max(
                0,
                vis_total_pairs - vis_rec.verified_consistent_units - vis_rec.roi_verified_units - vis_rec.failed_units - vis_rec.partial_units,
            )
            if vis_roi > 0 and vis_full < vis_total_pairs:
                vis_rec.missing_capabilities.append("full_page_visual_alignment_on_reflow_or_cross_orientation")
        insp_ledger.set_receipt(vis_rec)

        # ocr
        ocr_st = coverage["ocr"]
        ocr_rec = ChannelReceipt(channel="ocr", legacy_hint=ocr_st)
        if ocr_st == "not_needed":
            ocr_rec.not_applicable_confirmed = True
        elif ocr_st == "failed":
            ocr_rec.total_units = max(1, sum(1 for p in all_pages_list if p.get("ocrError")))
            ocr_rec.failed_units = ocr_rec.total_units
        elif ocr_st == "verified":
            ocr_rec.total_units = max(1, sum(1 for p in all_pages_list if p.get("ocrBlocks") or not p.get("textExtractable")))
            ocr_rec.verified_consistent_units = ocr_rec.total_units
        else:
            ocr_rec.total_units = max(1, total_pages_n)
            ocr_rec.partial_units = ocr_rec.total_units
        insp_ledger.set_receipt(ocr_rec)

        # objects
        obj_st = coverage["objects"]
        obj_uninsp_list = list((pdf_objects_summary or {}).get("uninspectedPages") or [])
        obj_reflow_n = int((pdf_objects_summary or {}).get("reflowGroupCount") or 0)
        obj_rec = ChannelReceipt(
            channel="objects",
            legacy_hint=obj_st,
            missing_capabilities=(["reflow_five_box_page_geometry"] if obj_reflow_n > 0 else []),
        )
        if obj_st == "not_present":
            obj_rec.not_applicable_confirmed = True
        elif obj_st == "failed":
            obj_rec.total_units = max(1, total_pages_n)
            obj_rec.failed_units = obj_rec.total_units
        elif obj_st == "verified" and not obj_rec.missing_capabilities:
            obj_rec.total_units = max(1, total_pages_n)
            obj_rec.verified_consistent_units = obj_rec.total_units
        else:
            obj_rec.total_units = max(1, total_pages_n)
            obj_partial_pages = sum(
                1 for r in obj_uninsp_list if str(r.get("reason") or "").startswith("objects_group_content_only_on_")
            )
            obj_skipped_pages = sum(
                1 for r in obj_uninsp_list if not str(r.get("reason") or "").startswith("objects_group_content_only_on_")
            )
            obj_rec.not_executed_units = min(obj_rec.total_units, obj_skipped_pages)
            rem_after_skip = max(0, obj_rec.total_units - obj_rec.not_executed_units)
            obj_rec.partial_units = min(rem_after_skip, obj_partial_pages)
            obj_full_pages = max(0, rem_after_skip - obj_rec.partial_units)
            obj_diff_n = _count_channel_diffs({"pdf_object"})
            obj_rec.verified_diff_units = min(obj_full_pages, obj_diff_n)
            obj_rec.verified_consistent_units = max(0, obj_full_pages - obj_rec.verified_diff_units)
        insp_ledger.set_receipt(obj_rec)

        # integrity
        int_st = coverage["integrity"]
        int_rec = ChannelReceipt(channel="integrity", legacy_hint=int_st)
        if int_st == "not_present":
            int_rec.not_applicable_confirmed = True
        elif int_st == "failed":
            int_rec.total_units = 1
            int_rec.failed_units = 1
        elif int_st == "partial_gm":
            int_rec.total_units = 1
            int_rec.partial_units = 1
            int_rec.missing_capabilities = ["gm_ca_chain_pki_verification"]
        else:
            int_rec.total_units = 1
            int_rec.verified_consistent_units = 1
        insp_ledger.set_receipt(int_rec)

        pass_eligible = is_coverage_complete_for_pass(coverage, uninspected_regions)
        det_summary, align_summary, cov_summary = build_summary_reliability_scores(
            diffs,
            old_doc.get("pages") or [],
            new_doc.get("pages") or [],
            pairs,
            coverage,
            uninspected_regions=uninspected_regions,
            inspection_ledger=insp_ledger,
            pass_eligible=pass_eligible,
        )
        matched = sum(1 for pair in pairs if pair["relation"] == "one_to_one" and pair.get("confident"))
        added = sum(1 for pair in pairs if pair["relation"] == "added")
        missing = sum(1 for pair in pairs if pair["relation"] == "missing")
        split_merge = sum(1 for pair in pairs if pair["relation"] in {"split_candidate", "merge_candidate", "nm_reflow_group"})
        high_risk = sum(1 for diff in diffs if diff["risk"] == "high")
        review_count = sum(1 for diff in diffs if diff.get("needsReview"))

        # Structured Page Mapping Summary for transparent API/UI diagnostics
        fallback_tracks: dict[str, int] = {}
        uncertain_details: list[dict[str, Any]] = []
        pm_confirmed = 0
        pm_fallback = 0
        pm_reordered = 0
        pm_ambiguous = 0
        pm_unreadable = 0
        for pair in pairs:
            m_st = str(pair.get("mappingStatus") or "")
            m_tr = str(pair.get("mappingTrack") or "track_b_content")
            if m_st == "confirmed_via_fallback":
                pm_fallback += 1
                fallback_tracks[m_tr] = fallback_tracks.get(m_tr, 0) + 1
            elif m_st == "page_reordered" or pair.get("reordered"):
                pm_reordered += 1
            elif m_st == "ambiguous_manual_review" or pair.get("relation") == "uncertain":
                pm_ambiguous += 1
                uncertain_details.append(
                    {
                        "oldPages": pair.get("oldPages") or [],
                        "newPages": pair.get("newPages") or [],
                        "score": pair.get("score"),
                        "mappingStatus": m_st or "ambiguous_manual_review",
                        "fallbackAttempted": pair.get("fallbackAttempted") or "",
                        "reason": pair.get("reason") or "",
                        "topCandidates": list(pair.get("topCandidates") or [])[:4],
                    }
                )
            elif m_st == "unreadable" or pair.get("relation") == "unreadable":
                pm_unreadable += 1
                uncertain_details.append(
                    {
                        "oldPages": pair.get("oldPages") or [],
                        "newPages": pair.get("newPages") or [],
                        "score": pair.get("score"),
                        "mappingStatus": "unreadable",
                        "fallbackAttempted": pair.get("fallbackAttempted") or "",
                        "reason": pair.get("reason") or "",
                        "topCandidates": list(pair.get("topCandidates") or [])[:4],
                    }
                )
            elif pair.get("relation") == "one_to_one" and pair.get("confident"):
                pm_confirmed += 1
        page_mapping_summary = {
            "totalPairs": len(pairs),
            "confirmedCount": pm_confirmed,
            "fallbackConfirmedCount": pm_fallback,
            "reorderedCount": pm_reordered,
            "addedCount": added,
            "missingCount": missing,
            "splitMergeCount": split_merge,
            "ambiguousCount": pm_ambiguous,
            "unreadableCount": pm_unreadable,
            "fallbackTracks": fallback_tracks,
            "uncertainDetails": uncertain_details[:20],
        }

        old_pua_mappings = [
            {**entry, "page": int(page["pageNumber"])}
            for page in (old_doc.get("pages") or [])
            for entry in (page.get("puaNormalizations") or [])
        ]
        new_pua_mappings = [
            {**entry, "page": int(page["pageNumber"])}
            for page in (new_doc.get("pages") or [])
            for entry in (page.get("puaNormalizations") or [])
        ]
        old_pua_count = sum(int(entry.get("count") or 0) for entry in old_pua_mappings)
        new_pua_count = sum(int(entry.get("count") or 0) for entry in new_pua_mappings)
        pua_summary = {
            "totalCount": old_pua_count + new_pua_count,
            "oldCount": old_pua_count,
            "newCount": new_pua_count,
            "oldMappings": old_pua_mappings,
            "newMappings": new_pua_mappings,
        }

        logical_tables_summary = {
            "logicalMode": bool(table_audit.get("logicalMode")),
            "oldLogicalCount": int(table_audit.get("oldLogicalCount") or 0),
            "newLogicalCount": int(table_audit.get("newLogicalCount") or 0),
            "matchedLogicalCount": int(table_audit.get("matchedLogicalCount") or 0),
            "stitchedLogicalCount": int(table_audit.get("stitchedLogicalCount") or 0),
            "matchedPairs": list(table_audit.get("matchedPairs") or []),
        }
        global_reflow_summary = {
            "windowCount": len(reflow_audits),
            "windows": reflow_audits,
        }

        core_checks: list[dict[str, Any]] = []
        core_checks_meta: dict[str, str] = {}
        if include_core_checks and old_doc.get("ok") and new_doc.get("ok"):
            old_line_pages = [
                (
                    int(p["pageNumber"]),
                    normalize_pua_text(
                        str(p.get("lineText") or p.get("rawText") or ""),
                        fonts=p.get("fonts"),
                    )[0],
                )
                for p in (old_doc.get("pages") or [])
            ]
            new_line_pages = [
                (
                    int(p["pageNumber"]),
                    normalize_pua_text(
                        str(p.get("lineText") or p.get("rawText") or ""),
                        fonts=p.get("fonts"),
                    )[0],
                )
                for p in (new_doc.get("pages") or [])
            ]
            core_checks, core_checks_meta = active_policy.extract_structured_checks(
                old_line_pages,
                new_line_pages,
                policy_no=doc_identity.policy_no,
                allow_both_absent_match=is_coverage_complete_for_pass(coverage, uninspected_regions) and verdict != "无法判定",
                logical_tables=list(table_audit.get("matchedPairs") or []),
            )

        llm_assist: dict[str, Any] | None = None
        t_llm = time.monotonic()
        _report_progress("llm_assist", "正在调用 AI 基座进行兜底核对...", 98)
        try:
            with model_scene.capture_ai_traces() as llm_traces:
                llm_assist = run_batch_llm_assist(
                    diffs,
                    policy_id=active_policy.policy_id,
                    core_checks=core_checks,
                    config=llm_assist_config or DEFAULT_LLM_ASSIST_CONFIG,
                    task_override=llm_enabled,
                    client=llm_client,
                )
            captured_ai_calls.extend(llm_traces)
        except Exception as exc:  # noqa: BLE001
            llm_assist = {
                "enabled": True,
                "status": "degraded_error",
                "fallbackReason": f"LLM 辅助分析异常降级（{type(exc).__name__}），确定性比对结果完整保留",
                "clusters": [],
                "summary": "",
                "diffNotes": {},
                "suggestions": [],
                "extractedCheckCandidates": [],
                "conflicts": [],
                "aiCalls": [],
            }
        stage_timings_ms["llmAssistMs"] = round((time.monotonic() - t_llm) * 1000.0, 2)
        stage_timings_ms["totalMs"] = round((time.monotonic() - t_total_start) * 1000.0, 2)

        ai_observability = _build_ai_observability(
            ai_calls=captured_ai_calls,
            llm_assist=llm_assist,
            coverage=coverage,
            ocr_state=ocr_state,
            visual_state=visual_state,
            visual_pages=visual_pages,
            verdict=verdict,
            verdict_code=verdict_code,
            verdict_reasons=verdict_reasons,
            diff_count=len(diffs),
            stage_timings_ms=stage_timings_ms,
            old_pages=old_doc.get("pages") or [],
            new_pages=new_doc.get("pages") or [],
        )
        visual_routing_summary = summarize_visual_routing(visual_pages)
        host_res = detect_host_resources()
        performance_summary = {
            "compareMode": active_compare_mode.value,
            "stageTimingsMs": dict(stage_timings_ms),
            "sessions": {
                "old": old_session.telemetry_snapshot(),
                "new": (
                    {"sharedWithOld": True}
                    if new_session is old_session
                    else new_session.telemetry_snapshot()
                ),
            },
            "pageClassification": {
                "old": classify_document_pages(old_doc.get("pages") or []),
                "new": classify_document_pages(new_doc.get("pages") or []),
            },
            "ocrRuntime": get_ocr_runtime_info(),
            "visualRouting": visual_routing_summary,
            "adaptiveRouting": {
                "mode": active_compare_mode.value,
                "fingerprintVersion": "fp_v2",
                "shortCircuitedPairs": len(short_circuit_pairs),
                "modeSkippedPairs": len(mode_skipped_pairs),
                "activePairs": len(active_pairs),
                "totalPairs": len(pairs),
                "shortCircuitBlockedReasons": dict(short_circuit_blocked_reasons) if not identical_bytes and old_doc.get("ok") and new_doc.get("ok") else {},
            },
            "processMetrics": collect_process_metrics(),
            "hostResources": host_res.to_dict(),
        }
        visual_audit_summary = {
            "mode": resolve_feature_flags().visual_mode,
            "nativeRoiVerifiedPages": ai_observability["processingEngines"]["nativeFastPathPages"],
            "fullRasterPages": ai_observability["processingEngines"]["fullRasterPages"],
            "fastPathHitRate": visual_routing_summary["fastPathHitRate"],
            "fallbackReasonCounts": visual_routing_summary["fallbackReasonCounts"],
        }

        result: dict[str, Any] = {
            "id": task_id,
            "engineVersion": "engine-v3.0-perf",
            "compareMode": active_compare_mode.value,
            "verificationMode": active_verification_mode.value,
            "documentProfile": active_doc_profile.profile_id,
            "strategyVersion": strategy_fp,
            "visualAuditMode": "strict_deterministic_v0_v3" if is_strict else visual_audit_summary["mode"],
            "documentType": active_policy.policy_id,
            "policyInfo": policy_info.to_dict(),
            "documentIdentity": doc_identity.to_dict(),
            "status": "succeeded",
            "verdict": verdict,
            "verdictCode": verdict_code,
            "standardVerdict": standard_verdict,
            "verdictReasons": verdict_reasons,
            "statement": _statement(verdict, coverage, diffs),
            "oldFile": {
                "name": old_name,
                "size": len(old_bytes),
                "sha256": old_view["sha256"],
                "pageCount": old_view["pageCount"],
                "pdfVersion": old_view["pdfVersion"],
            },
            "newFile": {
                "name": new_name,
                "size": len(new_bytes),
                "sha256": new_view["sha256"],
                "pageCount": new_view["pageCount"],
                "pdfVersion": new_view["pdfVersion"],
            },
            "summary": {
                "oldPageCount": old_view["pageCount"],
                "newPageCount": new_view["pageCount"],
                "matchedPages": matched,
                "addedPages": added,
                "missingPages": missing,
                "splitMergeCandidates": split_merge,
                "diffCount": len(diffs),
                "rawDiffCount": len(diffs),
                "eventCount": len(difference_events),
                "distinctEventCount": len(difference_events),
                "substantiveEventCount": sum(1 for e in difference_events if e.get("isSubstantive")),
                "highRiskCount": high_risk,
                "reviewCount": review_count,
                "pageMappingSummary": page_mapping_summary,
                "noiseTiers": noise_tiers,
                "coverage": coverage,
                "detectionConfidence": det_summary,
                "alignmentConfidence": align_summary,
                "coverageCompleteness": cov_summary,
                "puaNormalizations": pua_summary,
                "logicalTables": logical_tables_summary,
                "globalReflow": global_reflow_summary,
                "pageCountIntegrity": page_count_integrity,
                "verificationMode": active_verification_mode.value,
                "documentProfile": active_doc_profile.profile_id,
                "strategyVersion": strategy_fp,
                "visualAudit": visual_audit_summary,
                "semanticRoiVisual": {
                    k: v for k, v in semantic_roi_report.items() if k != "uninspectedRegions"
                },
                "policy": policy_info.to_dict(),
                "comparisonScopes": {
                    "contentAndVisual": {
                        "text": coverage["text"],
                        "tables": coverage["tables"],
                        "vectors": coverage["vectors"],
                        "images": coverage["images"],
                        "visual": coverage["visual"],
                        "ocr": coverage["ocr"],
                        "qr": coverage["qr"],
                    },
                    "pdfObjectAndIntegrity": {
                        "objects": objects_state,
                        "integrity": integrity_state,
                    },
                },
            },
            "pageMatches": pairs,
            "diffs": diffs,
            "differenceEvents": difference_events,
            "diffCards": diff_cards,
            "rawEvidences": ledger.export_raw_evidences(),
            "evidenceRelations": ledger.export_edges(),
            "unresolvedConflicts": unresolved_conflicts,
            "pdfObjects": pdf_objects_summary,
            "visualPages": visual_pages,
            "preflight": {"old": old_view, "new": new_view},
            "aiObservability": ai_observability,
            "stageTimingsMs": stage_timings_ms,
            "performance": performance_summary,
            "limitations": list(LIMITATIONS),
            "error": "",
        }
        if layout_health is not None:
            result["layoutHealth"] = layout_health
        if document_spec_report is not None:
            result["documentSpecReport"] = document_spec_report
            result["summary"]["documentSpecReport"] = document_spec_report
        if fast_path_audit is not None:
            result["summary"]["fastPathAudit"] = fast_path_audit
        if visual_precision_telemetry is not None:
            vis_tel_clean = {k: v for k, v in visual_precision_telemetry.items() if k != "uninspectedRegions"}
            vis_tel_clean["uninspectedRegionsCount"] = len(visual_precision_telemetry.get("uninspectedRegions") or [])
            result["visualPrecisionTelemetry"] = vis_tel_clean
            result["summary"]["visualPrecisionTelemetry"] = vis_tel_clean
        if include_core_checks:
            result["coreChecks"] = core_checks
            if core_checks_meta:
                result["coreChecksMeta"] = core_checks_meta
        if llm_assist is not None:
            result["llmAssist"] = llm_assist
            result["summary"]["llmAssist"] = {
                "enabled": llm_assist.get("enabled"),
                "status": llm_assist.get("status"),
                "model": llm_assist.get("model"),
                "elapsedMs": llm_assist.get("elapsedMs"),
                "fallbackReason": llm_assist.get("fallbackReason") or "",
            }
        if include_page_texts:
            result["_pageLineTexts"] = {
                "old": [
                    (int(p["pageNumber"]), str(p.get("lineText") or p.get("rawText") or ""))
                    for p in old_doc.get("pages") or []
                ],
                "new": [
                    (int(p["pageNumber"]), str(p.get("lineText") or p.get("rawText") or ""))
                    for p in new_doc.get("pages") or []
                ],
            }
        return result

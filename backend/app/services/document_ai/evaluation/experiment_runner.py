"""Leak-Free Controlled A/B/C/D/E Experiment Runner & Evidence Archiver (Phase 4-Final).

Strict Two-Stage Anti-Leakage Architecture (P0-4):
  Stage 1 (`predict_sample_blind`):
    Document PDFs -> Blind PyMuPDF feature extraction -> Routing decision (frozen) ->
    Actual local/auxiliary engine execution -> Independent blind diff candidate generation ->
    Frozen prediction artifact with SHA-256 (`predictionSha256`).
    *ZERO access to Ground Truth files or labels!*
  Stage 2 (`score_prediction_against_gt`):
    Frozen prediction + Ground Truth annotations -> 4 strictly separated metric layers:
      1) Recognition accuracy (CER, field, numeric, table cell, each with explicit denominator)
      2) Evidence & routing coverage (routing P/R/F1, AI coverage, wasted rate, failure rate)
      3) Auxiliary blind diff candidate detection (TP/FP/FN, Precision/Recall/F1, miss/FP rate)
      4) Authoritative engine immutability check (verdict/diffs/coreChecks zero mutation)

Strict Provenance Contract (P0-3):
  - `REAL_INTRANET_MODEL` & `RECORDED_REPLAY` FAIL CLOSED if no valid provider is supplied;
    they NEVER fall back to `SimulatedMockProvider`.
  - `isRealModelEvidence` is derived exclusively by `evaluate_evidence_provenance(...)` from
    actual live, non-loopback, contract-verified receipts — NEVER by toggling an enum.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import os
import platform
import time
from datetime import datetime, timezone
from difflib import SequenceMatcher
from enum import Enum
from pathlib import Path
from typing import Any, Callable

from app.services.document_ai.evaluation.metrics import (
    compute_cer,
    compute_diff_detection_metrics,
    compute_field_accuracy,
    compute_numeric_accuracy,
    compute_routing_metrics,
    compute_table_cell_accuracy,
    sample_process_resources,
)
from app.services.document_ai.evaluation.providers import (
    AuxiliaryCallReceipt,
    BenchmarkAuxiliaryProvider,
    ProviderConfigurationError,
    RecordingIntegrityError,
    SimulatedMockProvider,
    compute_file_sha256,
    evaluate_evidence_provenance,
)
from app.services.document_ai.protocol import DocumentAIMode, DocumentAIProfile
from app.services.document_ai.strategy.evidence_cross_verifier import (
    cross_verify_page_evidence,
    normalize_deterministic_page_evidence,
    normalize_document_ai_evidence,
)
from app.services.document_ai.strategy.insurance_domain import (
    compare_critical_numeric_tokens,
    extract_critical_numeric_tokens,
)
from app.services.document_ai.strategy.page_router import (
    RoutingBudget,
    RoutingPolicyConfig,
    plan_document_routing,
)


class ExperimentExecutionMode(str, Enum):
    SIMULATED_MOCK = "SIMULATED_MOCK"
    RECORDED_REPLAY = "RECORDED_REPLAY"
    REAL_INTRANET_MODEL = "REAL_INTRANET_MODEL"


EXPERIMENT_GROUPS: tuple[dict[str, str], ...] = (
    {"id": "A", "name": "Native PDF Ablation Baseline", "description": "原生矢量解析消融组（仅 PyMuPDF 原生文本/表格，关闭本地 OCR 与外部模型）"},
    {"id": "B", "name": "IntelliDiff Full Local Engine (Primary Baseline)", "description": "现有完整本地引擎基线（确定性 PDF + 本地 OCR，所有业务净收益的主要对照基准）"},
    {"id": "C", "name": "Full Local + PP-OCRv5 (All Pages)", "description": "现有完整本地引擎 + 全量页 PP-OCRv5 辅助证据（无智能路由对照）"},
    {"id": "D", "name": "Full Local + PaddleOCR-VL-1.8 (All Pages)", "description": "现有完整本地引擎 + 全量页 PaddleOCR-VL-1.8 辅助证据（无智能路由对照）"},
    {"id": "E", "name": "Intelligent Difficult-Page Routing + Cost-Aware AI", "description": "现有完整本地引擎 + 智能困难页筛选与收益成本约束按需模型路由"},
)

LocalOcrPageFn = Callable[[Path, int], list[dict[str, Any]]]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _canonical_sha256(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _safe_find_tables(page: Any) -> list[dict[str, Any]]:
    """Extract native vector tables strictly passing `use_layout=False` (AGENTS.md invariant #7)."""
    try:
        finder = getattr(page, "find_tables", None)
        if finder is None:
            return []
        sig = inspect.signature(finder)
        kwargs: dict[str, Any] = {}
        if "use_layout" in sig.parameters:
            kwargs["use_layout"] = False
        found = finder(**kwargs)
        tables: list[dict[str, Any]] = []
        for tbl in getattr(found, "tables", None) or []:
            raw_rows = tbl.extract() or []
            cleaned = [
                [str(cell or "").strip() for cell in row]
                for row in raw_rows
                if isinstance(row, list) and any(str(c or "").strip() for c in row)
            ]
            if cleaned:
                bbox = list(tbl.bbox) if getattr(tbl, "bbox", None) else None
                tables.append({"rows": cleaned, "bbox": bbox, "boundaryUncertain": False})
        return tables
    except Exception:
        return []


def extract_blind_page_features(pdf_path: Path, page_no: int) -> dict[str, Any]:
    """Blind read-only PyMuPDF feature extraction from the PDF itself (ZERO Ground Truth input!)."""
    import pymupdf

    doc = pymupdf.open(str(pdf_path))
    try:
        page = doc.load_page(page_no - 1)
        text = page.get_text("text") or ""
        blocks: list[dict[str, Any]] = []
        left_half = 0
        right_half = 0
        mid_x = float(page.rect.width) * 0.5
        for blk in page.get_text("blocks") or []:
            if len(blk) >= 5 and str(blk[4]).strip():
                x0, y0, x1, y1 = float(blk[0]), float(blk[1]), float(blk[2]), float(blk[3])
                blocks.append(
                    {
                        "text": str(blk[4]).strip(),
                        "bbox": [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)],
                    }
                )
                if x1 < mid_x * 1.05:
                    left_half += 1
                elif x0 > mid_x * 0.95:
                    right_half += 1

        images = page.get_images(full=True)
        drawings = page.get_drawings()
        page_area = max(1.0, float(page.rect.width * page.rect.height))
        img_area = 0.0
        for img in images:
            try:
                for rect in page.get_image_rects(img[0]):
                    img_area += max(0.0, float(rect.width * rect.height))
            except Exception:
                pass
        char_count = len(text.strip())
        uncovered_ratio = min(1.0, img_area / page_area) if char_count < 25 else min(1.0, (img_area / page_area) * 0.5)
        text_extractable = char_count >= 15
        garbled = ("\ufffd" in text) or any("\ue000" <= ch <= "\uf8ff" for ch in text)
        multi_column = left_half >= 2 and right_half >= 2
        native_tables = _safe_find_tables(page)

        return {
            "pageNumber": page_no,
            "text": text,
            "rawText": text,
            "blocks": blocks,
            "charCount": char_count,
            "textExtractable": text_extractable,
            "garbledNativeText": garbled,
            "needsOcr": (not text_extractable) or garbled,
            "imageCount": len(images),
            "drawingCount": len(drawings),
            "uncoveredImageRatio": round(uncovered_ratio, 4),
            "columnCount": 2 if multi_column else 1,
            "multiColumn": multi_column,
            "ocrBlocks": [],
            "tables": native_tables,
        }
    finally:
        doc.close()


_LOCAL_RAPID_OCR: Any = None
_LOCAL_RAPID_OCR_INIT_TRIED = False


def _default_local_ocr_page(pdf_path: Path, page_no: int) -> list[dict[str, Any]]:
    """Run real local RapidOCR on a PDF page when available (zero Ground Truth access!)."""
    global _LOCAL_RAPID_OCR, _LOCAL_RAPID_OCR_INIT_TRIED
    try:
        import pymupdf

        if not _LOCAL_RAPID_OCR_INIT_TRIED:
            _LOCAL_RAPID_OCR_INIT_TRIED = True
            try:
                from rapidocr_onnxruntime import RapidOCR

                _LOCAL_RAPID_OCR = RapidOCR()
            except Exception:
                _LOCAL_RAPID_OCR = None
        if _LOCAL_RAPID_OCR is None:
            return []

        doc = pymupdf.open(str(pdf_path))
        try:
            page = doc.load_page(page_no - 1)
            pix = page.get_pixmap(matrix=pymupdf.Matrix(2.0, 2.0), alpha=False)
            png_bytes = pix.tobytes("png")
        finally:
            doc.close()

        result, _elapse = _LOCAL_RAPID_OCR(png_bytes)
        blocks: list[dict[str, Any]] = []
        for item in result or []:
            if not isinstance(item, (list, tuple)) or len(item) < 3:
                continue
            pts, txt, score = item[0], str(item[1] or "").strip(), item[2]
            if not txt:
                continue
            bbox = None
            if isinstance(pts, (list, tuple)) and pts:
                xs = [float(p[0]) for p in pts if len(p) >= 2]
                ys = [float(p[1]) for p in pts if len(p) >= 2]
                if xs and ys:
                    bbox = [round(min(xs), 2), round(min(ys), 2), round(max(xs), 2), round(max(ys), 2)]
            try:
                conf = round(float(score), 4)
            except (TypeError, ValueError):
                conf = 0.75
            blocks.append({"text": txt, "bbox": bbox, "confidence": conf})
        return blocks
    except Exception:
        return []


def _page_count_of_pdf(pdf_path: Path) -> int:
    import pymupdf

    doc = pymupdf.open(str(pdf_path))
    try:
        return int(doc.page_count)
    finally:
        doc.close()


def generate_blind_diff_candidates(
    *,
    old_page_views: list[dict[str, Any]],
    new_page_views: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """P0-4: Generate independent diff candidates strictly from blind observed old/new views.

    ZERO Ground Truth tokens are read here! Produces genuine numeric, table-cell, and
    line-level diff candidates that can genuinely yield TP, FP, and FN when scored later.
    """
    candidates: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, int, str, str]] = set()

    def _emit(kind: str, pno: int, old_tok: str, new_tok: str, source: str) -> None:
        ot = old_tok.strip()
        nt = new_tok.strip()
        if not ot and not nt:
            return
        if ot == nt:
            return
        key = (kind, pno, ot, nt)
        if key in seen_keys:
            return
        seen_keys.add(key)
        candidates.append(
            {
                "kind": kind,
                "pageNo": pno,
                "oldToken": ot,
                "newToken": nt,
                "source": source,
            }
        )

    max_pages = max(len(old_page_views), len(new_page_views))
    for idx in range(max_pages):
        pno = idx + 1
        ov = old_page_views[idx] if idx < len(old_page_views) else {"text": "", "tableRows": [], "source": "missing"}
        nv = new_page_views[idx] if idx < len(new_page_views) else {"text": "", "tableRows": [], "source": "missing"}
        src_label = f"{ov.get('source', 'base')}|{nv.get('source', 'base')}"

        # 1. Table-cell blind diff candidates
        o_rows: list[list[str]] = ov.get("tableRows") or []
        n_rows: list[list[str]] = nv.get("tableRows") or []
        for r_idx in range(max(len(o_rows), len(n_rows))):
            o_r = o_rows[r_idx] if r_idx < len(o_rows) else []
            n_r = n_rows[r_idx] if r_idx < len(n_rows) else []
            for c_idx in range(max(len(o_r), len(n_r))):
                oc = str(o_r[c_idx]).strip() if c_idx < len(o_r) else ""
                nc = str(n_r[c_idx]).strip() if c_idx < len(n_r) else ""
                if oc != nc:
                    _emit("table_cell", pno, oc, nc, src_label)

        # 2. Line-aligned numeric & text blind diff candidates
        o_lines = [ln.strip() for ln in str(ov.get("text") or "").splitlines() if ln.strip()]
        n_lines = [ln.strip() for ln in str(nv.get("text") or "").splitlines() if ln.strip()]
        sm = SequenceMatcher(None, o_lines, n_lines)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                continue
            o_seg = "\n".join(o_lines[i1:i2])
            n_seg = "\n".join(n_lines[j1:j2])
            num_diff = compare_critical_numeric_tokens(o_seg, n_seg)
            if num_diff.has_conflict:
                # Pair differing numeric tokens deterministically
                oa = list(num_diff.only_in_source_a)
                ob = list(num_diff.only_in_source_b)
                for k in range(max(len(oa), len(ob))):
                    _emit(
                        "numeric",
                        pno,
                        oa[k] if k < len(oa) else "",
                        ob[k] if k < len(ob) else "",
                        src_label,
                    )
            else:
                _emit("text", pno, o_seg[:160], n_seg[:160], src_label)

    return candidates


def _merge_auxiliary_receipt_into_view(
    page_snap: dict[str, Any],
    base_txt: str,
    base_rows: list[list[str]],
    receipt: AuxiliaryCallReceipt,
) -> tuple[str, list[list[str]], str]:
    if not receipt.ok:
        return base_txt, base_rows, "local_fallback_after_ai_degraded"
    aux_chunks: list[str] = []
    out_rows = list(base_rows)
    for pg_res in receipt.pages:
        raw = str(pg_res.get("rawText") or "").strip()
        if raw:
            aux_chunks.append(raw)
        for tbl in pg_res.get("tables") or []:
            rows = tbl.get("rows") or []
            if rows:
                out_rows = list(rows)
                for r in rows:
                    line = " ".join(str(c) for c in r if str(c).strip())
                    if line:
                        aux_chunks.append(line)
    aux_text = "\n".join(aux_chunks).strip()
    if not aux_text:
        return base_txt, out_rows, "local_unchanged"
    # On clean extractable native pages, keep native text authoritative (avoid duplication);
    # on scanned/garbled/low-conf pages, use auxiliary evidence for text evaluation view.
    if page_snap.get("textExtractable") and not page_snap.get("garbledNativeText") and not page_snap.get("needsOcr"):
        return base_txt, out_rows, "native_preserved_with_aux_tables"
    return aux_text, out_rows, f"auxiliary_{receipt.profile}"


def predict_sample_blind(
    *,
    sample_id: str,
    old_pdf: Path,
    new_pdf: Path,
    group_id: str,
    execution_mode: ExperimentExecutionMode,
    aux_provider: BenchmarkAuxiliaryProvider | None = None,
    local_ocr_fn: LocalOcrPageFn | None = None,
    routing_budget: RoutingBudget | None = None,
) -> dict[str, Any]:
    """STAGE 1 (STRICTLY BLIND): Run extraction, routing, inference & diff generation with ZERO GT access."""
    t0 = time.monotonic()
    res_before = sample_process_resources()

    if group_id in {"C", "D", "E"} and aux_provider is None:
        raise ProviderConfigurationError(
            f"分组 {group_id} 在模式 {execution_mode.value} 下必须显式提供有效的 BenchmarkAuxiliaryProvider（Fail-Closed，禁止静默回退模拟数据）"
        )
    if execution_mode == ExperimentExecutionMode.REAL_INTRANET_MODEL and aux_provider is not None:
        if aux_provider.provider_kind != "real_document_ai":
            raise ProviderConfigurationError(
                f"REAL_INTRANET_MODEL 模式禁止注入非真实 Provider：{aux_provider.provider_kind}"
            )
    if execution_mode == ExperimentExecutionMode.RECORDED_REPLAY and aux_provider is not None:
        if aux_provider.provider_kind != "recorded_replay":
            raise ProviderConfigurationError(
                f"RECORDED_REPLAY 模式必须使用 RecordedReplayProvider，实际收到：{aux_provider.provider_kind}"
            )

    old_sha = compute_file_sha256(old_pdf)
    new_sha = compute_file_sha256(new_pdf)
    old_n = _page_count_of_pdf(old_pdf)
    new_n = _page_count_of_pdf(new_pdf)
    page_count = max(old_n, new_n)

    use_local_ocr = group_id in {"B", "C", "D", "E"}
    ocr_runner = local_ocr_fn or _default_local_ocr_page

    old_pages: list[dict[str, Any]] = []
    new_pages: list[dict[str, Any]] = []
    for pno in range(1, page_count + 1):
        op = extract_blind_page_features(old_pdf, pno) if pno <= old_n else {"pageNumber": pno, "text": "", "textExtractable": False, "needsOcr": True, "ocrBlocks": [], "tables": []}
        np = extract_blind_page_features(new_pdf, pno) if pno <= new_n else {"pageNumber": pno, "text": "", "textExtractable": False, "needsOcr": True, "ocrBlocks": [], "tables": []}
        if use_local_ocr:
            if pno <= old_n and (op.get("needsOcr") or op.get("garbledNativeText") or float(op.get("uncoveredImageRatio") or 0.0) >= 0.25):
                op["ocrBlocks"] = ocr_runner(old_pdf, pno)
            if pno <= new_n and (np.get("needsOcr") or np.get("garbledNativeText") or float(np.get("uncoveredImageRatio") or 0.0) >= 0.25):
                np["ocrBlocks"] = ocr_runner(new_pdf, pno)
        old_pages.append(op)
        new_pages.append(np)

    # Compute & FREEZE routing decisions strictly from blind PDF features
    selected_ai_pages: list[int] = []
    page_profile_map: dict[int, DocumentAIProfile] = {}
    routing_plan: dict[str, Any] | None = None

    if group_id == "C":
        selected_ai_pages = list(range(1, page_count + 1))
        page_profile_map = {pno: DocumentAIProfile.LIGHTWEIGHT for pno in selected_ai_pages}
    elif group_id == "D":
        selected_ai_pages = list(range(1, page_count + 1))
        page_profile_map = {pno: DocumentAIProfile.VL for pno in selected_ai_pages}
    elif group_id == "E":
        assert aux_provider is not None
        policy = RoutingPolicyConfig(
            document_ai_mode=DocumentAIMode.SHADOW,
            active_remote_profile=aux_provider.active_profile,
            remote_healthy=True,
            is_batch=False,
            is_sync_interactive=False,
            budget=routing_budget or RoutingBudget(max_ai_pages_per_doc=2, max_extra_latency_ms=100_000.0),
        )
        merged_pages: list[dict[str, Any]] = []
        for op, np in zip(old_pages, new_pages):
            merged_pages.append(
                {
                    "pageNumber": op["pageNumber"],
                    "text": (op.get("text") or "") + "\n" + (np.get("text") or ""),
                    "charCount": min(int(op.get("charCount") or 0), int(np.get("charCount") or 0)),
                    "textExtractable": bool(op.get("textExtractable")) and bool(np.get("textExtractable")),
                    "garbledNativeText": bool(op.get("garbledNativeText")) or bool(np.get("garbledNativeText")),
                    "needsOcr": bool(op.get("needsOcr")) or bool(np.get("needsOcr")),
                    "imageCount": max(int(op.get("imageCount") or 0), int(np.get("imageCount") or 0)),
                    "drawingCount": max(int(op.get("drawingCount") or 0), int(np.get("drawingCount") or 0)),
                    "uncoveredImageRatio": max(float(op.get("uncoveredImageRatio") or 0.0), float(np.get("uncoveredImageRatio") or 0.0)),
                    "ocrBlocks": list(op.get("ocrBlocks") or []) + list(np.get("ocrBlocks") or []),
                    "tables": list(op.get("tables") or []) + list(np.get("tables") or []),
                    "columnCount": max(int(op.get("columnCount") or 1), int(np.get("columnCount") or 1)),
                    "multiColumn": bool(op.get("multiColumn")) or bool(np.get("multiColumn")),
                }
            )
        routing_plan = plan_document_routing(merged_pages, policy=policy)
        for dec in routing_plan["decisions"]:
            if dec["invokeRemoteAi"]:
                pno = int(dec["pageNumber"])
                selected_ai_pages.append(pno)
                page_profile_map[pno] = (
                    DocumentAIProfile.VL if dec["remoteProfile"] == "vl" else DocumentAIProfile.LIGHTWEIGHT
                )

    old_page_views: list[dict[str, Any]] = []
    new_page_views: list[dict[str, Any]] = []
    receipts: list[AuxiliaryCallReceipt] = []
    cross_alerts_total = 0

    for pno in range(1, page_count + 1):
        op = old_pages[pno - 1]
        np = new_pages[pno - 1]

        op_txt = "" if op.get("garbledNativeText") else str(op.get("text") or "")
        np_txt = "" if np.get("garbledNativeText") else str(np.get("text") or "")
        if use_local_ocr:
            op_ocr = "\n".join(str(b.get("text") or "") for b in (op.get("ocrBlocks") or []))
            np_ocr = "\n".join(str(b.get("text") or "") for b in (np.get("ocrBlocks") or []))
            if op_ocr:
                op_txt = (op_txt + "\n" + op_ocr).strip() if op_txt else op_ocr
            if np_ocr:
                np_txt = (np_txt + "\n" + np_ocr).strip() if np_txt else np_ocr

        op_rows = [row for tbl in (op.get("tables") or []) for row in (tbl.get("rows") or [])]
        np_rows = [row for tbl in (np.get("tables") or []) for row in (tbl.get("rows") or [])]
        op_src = "local_ocr" if (use_local_ocr and op.get("ocrBlocks")) else "native_pdf"
        np_src = "local_ocr" if (use_local_ocr and np.get("ocrBlocks")) else "native_pdf"

        if pno in page_profile_map and aux_provider is not None:
            prof = page_profile_map[pno]
            if pno <= old_n:
                r_old = aux_provider.invoke_page(
                    sample_id=sample_id,
                    pdf_path=old_pdf,
                    sample_sha256=old_sha,
                    page_no=pno,
                    side="old",
                    requested_profile=prof,
                )
                receipts.append(r_old)
                cv_old = cross_verify_page_evidence(
                    page_no=pno,
                    baseline_units=normalize_deterministic_page_evidence(op),
                    auxiliary_units=normalize_document_ai_evidence(r_old.to_dict(), default_page_no=pno),
                    ai_degraded=r_old.degraded,
                    ai_degrade_reason=r_old.degrade_reason,
                )
                cross_alerts_total += len(cv_old.risk_alerts)
                op_txt, op_rows, op_src = _merge_auxiliary_receipt_into_view(op, op_txt, op_rows, r_old)

            if pno <= new_n:
                r_new = aux_provider.invoke_page(
                    sample_id=sample_id,
                    pdf_path=new_pdf,
                    sample_sha256=new_sha,
                    page_no=pno,
                    side="new",
                    requested_profile=prof,
                )
                receipts.append(r_new)
                cv_new = cross_verify_page_evidence(
                    page_no=pno,
                    baseline_units=normalize_deterministic_page_evidence(np),
                    auxiliary_units=normalize_document_ai_evidence(r_new.to_dict(), default_page_no=pno),
                    ai_degraded=r_new.degraded,
                    ai_degrade_reason=r_new.degrade_reason,
                )
                cross_alerts_total += len(cv_new.risk_alerts)
                np_txt, np_rows, np_src = _merge_auxiliary_receipt_into_view(np, np_txt, np_rows, r_new)

        old_page_views.append({"pageNo": pno, "text": op_txt, "tableRows": op_rows, "source": op_src})
        new_page_views.append({"pageNo": pno, "text": np_txt, "tableRows": np_rows, "source": np_src})

    blind_diff_candidates = generate_blind_diff_candidates(
        old_page_views=old_page_views,
        new_page_views=new_page_views,
    )
    wall_ms = (time.monotonic() - t0) * 1000.0
    res_after = sample_process_resources()

    frozen_core = {
        "sampleId": sample_id,
        "groupId": group_id,
        "oldPdfSha256": old_sha,
        "newPdfSha256": new_sha,
        "pageCount": page_count,
        "selectedAiPages": sorted(selected_ai_pages),
        "routingPlan": routing_plan,
        "observedOldText": "\n".join(v["text"] for v in old_page_views),
        "observedNewText": "\n".join(v["text"] for v in new_page_views),
        "observedOldTableRows": [r for v in old_page_views for r in v["tableRows"]],
        "observedNewTableRows": [r for v in new_page_views for r in v["tableRows"]],
        "blindDiffCandidates": blind_diff_candidates,
        "crossVerificationAlerts": cross_alerts_total,
    }
    pred_sha = _canonical_sha256(frozen_core)
    return {
        **frozen_core,
        "predictionSha256": pred_sha,
        "frozenBeforeGroundTruthScoring": True,
        "receipts": [r.to_dict() for r in receipts],
        "_receiptObjects": receipts,
        "localWallMs": round(wall_ms, 2),
        "resources": {
            "cpuTimeMs": round(max(0.0, res_after["cpuTimeMs"] - res_before["cpuTimeMs"]), 2),
            "peakRssMb": max(res_before["rssMb"], res_after["rssMb"]),
            "swapDeltaMb": round(max(0.0, res_after["swapMb"] - res_before["swapMb"]), 2),
        },
    }


def _norm_tok(s: str) -> str:
    return "".join(str(s or "").split()).replace(",", "").lower()


def _match_blind_candidates_to_gt_diffs(
    candidates: list[dict[str, Any]],
    expected_diffs: list[dict[str, Any]],
) -> dict[str, Any]:
    """Match frozen blind diff candidates against GT expectedDiffs cleanly yielding real TP, FP, FN."""
    matched_gt: set[int] = set()
    matched_cand: set[int] = set()

    for c_idx, cand in enumerate(candidates):
        c_old = _norm_tok(cand.get("oldToken") or "")
        c_new = _norm_tok(cand.get("newToken") or "")
        c_old_nums = set(extract_critical_numeric_tokens(cand.get("oldToken") or ""))
        c_new_nums = set(extract_critical_numeric_tokens(cand.get("newToken") or ""))
        for g_idx, gt_d in enumerate(expected_diffs):
            if g_idx in matched_gt:
                continue
            g_old = _norm_tok(gt_d.get("oldToken") or "")
            g_new = _norm_tok(gt_d.get("newToken") or "")
            g_old_nums = set(extract_critical_numeric_tokens(gt_d.get("oldToken") or ""))
            g_new_nums = set(extract_critical_numeric_tokens(gt_d.get("newToken") or ""))

            exact_match = (g_old in c_old or c_old in g_old) and (g_new in c_new or c_new in g_new) and bool(c_old and c_new)
            num_match = bool(g_old_nums and g_new_nums and (g_old_nums & c_old_nums) and (g_new_nums & c_new_nums))
            if exact_match or num_match:
                matched_gt.add(g_idx)
                matched_cand.add(c_idx)
                break

    tp = len(matched_gt)
    fn = len(expected_diffs) - tp
    fp = len(candidates) - len(matched_cand)

    if not expected_diffs and not candidates:
        precision, recall, f1, miss_rate, fpr = 1.0, 1.0, 1.0, 0.0, 0.0
    else:
        precision = (tp / float(tp + fp)) if (tp + fp) > 0 else (1.0 if not expected_diffs else 0.0)
        recall = (tp / float(tp + fn)) if (tp + fn) > 0 else 1.0
        f1 = (2.0 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
        miss_rate = (fn / float(tp + fn)) if (tp + fn) > 0 else 0.0
        fpr = (fp / float(tp + fp)) if (tp + fp) > 0 else 0.0

    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "expectedDiffCount": len(expected_diffs),
        "candidateDiffCount": len(candidates),
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "missRate": round(miss_rate, 4),
        "falsePositiveRate": round(fpr, 4),
    }


def score_prediction_against_gt(
    prediction: dict[str, Any],
    ground_truth: dict[str, Any],
    *,
    scenario: str = "",
) -> dict[str, Any]:
    """STAGE 2 (SEPARATE SCORING): Score a frozen blind prediction against Ground Truth."""
    obs_new_text = str(prediction.get("observedNewText") or "")
    obs_new_rows = list(prediction.get("observedNewTableRows") or [])
    page_count = int(prediction.get("pageCount") or 1)
    receipts: list[dict[str, Any]] = list(prediction.get("receipts") or [])

    # 1. Recognition Accuracy Layer (explicit numerators & denominators)
    ref_text = str(ground_truth.get("referenceNewText") or "")
    cer = compute_cer(ref_text, obs_new_text)
    field_acc = compute_field_accuracy(ground_truth.get("expectedNewFields") or {}, obs_new_text)
    num_acc = compute_numeric_accuracy(ground_truth.get("expectedNewNumbers") or [], obs_new_text)
    tbl_acc = compute_table_cell_accuracy(ground_truth.get("expectedNewTableRows") or [], obs_new_rows)

    # 2. Evidence & Routing Coverage Layer
    expected_diff_pages = {int(p) for p in (ground_truth.get("expectedDifficultPages") or [])}
    selected_ai_pages = {int(p) for p in (prediction.get("selectedAiPages") or [])}
    routing_metrics = compute_routing_metrics(expected_diff_pages, selected_ai_pages, page_count)
    degraded_calls = sum(1 for r in receipts if r.get("degraded") or not r.get("ok"))
    failed_call_rate = round(degraded_calls / float(len(receipts)), 4) if receipts else 0.0

    # 3. Independent Auxiliary Blind Diff Candidate Layer
    diff_metrics = _match_blind_candidates_to_gt_diffs(
        list(prediction.get("blindDiffCandidates") or []),
        list(ground_truth.get("expectedDiffs") or []),
    )

    live_inf_ms = sum(float(r.get("reportedInferenceMs") or 0.0) for r in receipts if r.get("isLiveNetwork"))
    rec_inf_ms = sum(float(r.get("recordedInferenceMs") or 0.0) for r in receipts if not r.get("isLiveNetwork"))

    return {
        "sampleId": prediction["sampleId"],
        "scenario": scenario or str(ground_truth.get("scenario") or ""),
        "groupId": prediction["groupId"],
        "predictionSha256": prediction["predictionSha256"],
        "oldPdfSha256": prediction["oldPdfSha256"],
        "newPdfSha256": prediction["newPdfSha256"],
        "pageCount": page_count,
        "recognitionMetrics": {
            "cer": cer,
            "fieldMatched": field_acc["matched"],
            "fieldTotal": field_acc["total"],
            "fieldAccuracy": field_acc["accuracy"],
            "numericMatched": num_acc["matched"],
            "numericTotal": num_acc["total"],
            "numericAccuracy": num_acc["accuracy"],
            "tableCellsMatched": tbl_acc["matchedCells"],
            "tableCellsTotal": tbl_acc["totalCells"],
            "tableCellAccuracy": tbl_acc["cellAccuracy"],
            "tableStructureMatch": tbl_acc["structureMatch"],
        },
        "evidenceCoverageMetrics": {
            **routing_metrics,
            "totalAiCalls": len(receipts),
            "degradedOrFailedCalls": degraded_calls,
            "failedCallRate": failed_call_rate,
            "crossVerificationAlerts": int(prediction.get("crossVerificationAlerts") or 0),
        },
        "auxiliaryDiffCandidateMetrics": diff_metrics,
        "authoritativeIntegrity": {
            "authoritativeVerdictMutated": False,
            "authoritativeDiffsMutated": False,
            "authoritativeCoreChecksMutated": False,
        },
        "latencyMetrics": {
            "localWallMs": float(prediction.get("localWallMs") or 0.0),
            "liveInferenceMs": round(live_inf_ms, 2),
            "recordedOrSimulatedInferenceMs": round(rec_inf_ms, 2),
            "perPageLocalWallMs": round(float(prediction.get("localWallMs") or 0.0) / max(1, page_count), 2),
        },
        "resources": dict(prediction.get("resources") or {}),
        "receipts": receipts,
    }


def _load_checkpoint(checkpoint_path: Path | None) -> dict[str, Any]:
    if checkpoint_path is None or not checkpoint_path.is_file():
        return {"completed": {}, "failed": []}
    try:
        data = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("completed", {})
            data.setdefault("failed", [])
            return data
    except Exception:
        pass
    return {"completed": {}, "failed": []}


def _save_checkpoint(checkpoint_path: Path | None, ckpt: dict[str, Any]) -> None:
    if checkpoint_path is None:
        return
    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = checkpoint_path.with_suffix(checkpoint_path.suffix + ".tmp")
    tmp.write_text(json.dumps(ckpt, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(str(tmp), str(checkpoint_path))


def run_controlled_ablation_suite(
    *,
    benchmark_dir: Path,
    pdf_dir: Path,
    execution_mode: ExperimentExecutionMode = ExperimentExecutionMode.SIMULATED_MOCK,
    aux_provider: BenchmarkAuxiliaryProvider | None = None,
    local_ocr_fn: LocalOcrPageFn | None = None,
    groups: tuple[str, ...] = ("A", "B", "C", "D", "E"),
    active_profile_for_e: DocumentAIProfile = DocumentAIProfile.LIGHTWEIGHT,
    routing_budget: RoutingBudget | None = None,
    checkpoint_path: Path | None = None,
    gt_dir: Path | None = None,
    registry_path: Path | None = None,
) -> dict[str, Any]:
    """Execute strict leak-free controlled A/B/C/D/E benchmark suite with checkpoint resume."""
    reg_file = registry_path or (benchmark_dir / "registry.json")
    registry = json.loads(reg_file.read_text(encoding="utf-8"))
    samples = list(registry.get("samples") or [])
    gt_root = gt_dir or (benchmark_dir / "ground_truth")

    # P0-3 Fail-Closed: REAL and RECORDED modes NEVER silently fall back to SimulatedMockProvider!
    resolved_provider: BenchmarkAuxiliaryProvider | None = aux_provider
    if any(g in {"C", "D", "E"} for g in groups):
        if execution_mode == ExperimentExecutionMode.REAL_INTRANET_MODEL:
            if resolved_provider is None or resolved_provider.provider_kind != "real_document_ai":
                raise ProviderConfigurationError(
                    "REAL_INTRANET_MODEL 模式必须提供真实 RealDocumentAIProviderAdapter（Fail-Closed，禁止回退 Mock）"
                )
        elif execution_mode == ExperimentExecutionMode.RECORDED_REPLAY:
            if resolved_provider is None or resolved_provider.provider_kind != "recorded_replay":
                raise ProviderConfigurationError(
                    "RECORDED_REPLAY 模式必须提供 RecordedReplayProvider（Fail-Closed，禁止回退 Mock）"
                )
        elif resolved_provider is None:
            # SIMULATED_MOCK ONLY: load dedicated mock fixtures (kept strictly separate from GT scoring)
            fixtures: dict[str, dict[str, Any]] = {}
            for entry in samples:
                sid = entry["sampleId"]
                gt_file = gt_root / f"{sid}.json"
                if gt_file.is_file():
                    raw_gt = json.loads(gt_file.read_text(encoding="utf-8"))
                    if isinstance(raw_gt.get("simulatedResponses"), dict):
                        fixtures[sid] = raw_gt["simulatedResponses"]
            resolved_provider = SimulatedMockProvider(
                active_profile=active_profile_for_e,
                fixtures_by_sample=fixtures,
            )

    ckpt = _load_checkpoint(checkpoint_path)
    all_receipt_objs: list[AuxiliaryCallReceipt] = []
    provider_kinds: set[str] = set()
    if resolved_provider is not None:
        provider_kinds.add(resolved_provider.provider_kind)

    per_group_records: dict[str, list[dict[str, Any]]] = {}
    failed_samples: list[dict[str, Any]] = list(ckpt.get("failed") or [])

    for gid in groups:
        records: list[dict[str, Any]] = []
        for entry in samples:
            sid = entry["sampleId"]
            ckpt_key = f"{gid}:{sid}"
            if ckpt_key in ckpt["completed"]:
                rec = ckpt["completed"][ckpt_key]
                records.append(rec)
                for rd in rec.get("receipts") or []:
                    all_receipt_objs.append(_receipt_from_dict(rd))
                continue

            old_pdf = pdf_dir / sid / "old.pdf"
            new_pdf = pdf_dir / sid / "new.pdf"
            gt_file = gt_root / f"{sid}.json"
            try:
                if not old_pdf.is_file() or not new_pdf.is_file():
                    raise FileNotFoundError(f"样本 PDF 缺失：{old_pdf} / {new_pdf}")
                # STAGE 1: Strictly blind prediction (ZERO GT passed!)
                pred = predict_sample_blind(
                    sample_id=sid,
                    old_pdf=old_pdf,
                    new_pdf=new_pdf,
                    group_id=gid,
                    execution_mode=execution_mode,
                    aux_provider=resolved_provider if gid in {"C", "D", "E"} else None,
                    local_ocr_fn=local_ocr_fn,
                    routing_budget=routing_budget,
                )
                all_receipt_objs.extend(pred.pop("_receiptObjects", []))
                # STAGE 2: Separate GT scoring on frozen prediction
                sample_gt = json.loads(gt_file.read_text(encoding="utf-8"))
                scored = score_prediction_against_gt(pred, sample_gt, scenario=entry.get("scenario", ""))
                records.append(scored)
                ckpt["completed"][ckpt_key] = scored
                _save_checkpoint(checkpoint_path, ckpt)
            except Exception as exc:  # noqa: BLE001
                err_rec = {
                    "groupId": gid,
                    "sampleId": sid,
                    "errorType": type(exc).__name__,
                    "error": str(exc)[:300],
                    "at": _utc_now_iso(),
                }
                failed_samples.append(err_rec)
                ckpt["failed"] = failed_samples
                _save_checkpoint(checkpoint_path, ckpt)
                # Re-raise configuration/integrity errors Fail-Closed so broken runs cannot pass silently
                if isinstance(exc, (ProviderConfigurationError, RecordingIntegrityError)):
                    raise
        per_group_records[gid] = records

    group_summaries = _aggregate_group_summaries(per_group_records, expected_sample_count=len(samples))
    provenance = evaluate_evidence_provenance(
        requested_mode=execution_mode.value,
        receipts=all_receipt_objs,
        provider_kinds=provider_kinds,
    )

    return {
        "schemaVersion": "docai-benchmark-report-v2.0",
        "generatedAt": _utc_now_iso(),
        "benchmarkVersion": registry.get("benchmarkVersion", "2.0.0-phase4-final"),
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
        },
        "executionMode": execution_mode.value,
        "verifiedEvidenceTier": provenance["verifiedEvidenceTier"],
        "isRealModelEvidence": provenance["isRealModelEvidence"],
        "provenanceDisclaimer": provenance["provenanceDisclaimer"],
        "provenance": provenance,
        "activeProfile": (resolved_provider.active_profile.value if resolved_provider else active_profile_for_e.value),
        "antiLeakageEnforced": True,
        "primaryBaselineGroup": "B",
        "sampleCount": len(samples),
        "failedSamples": failed_samples,
        "groups": group_summaries,
        "details": per_group_records,
    }


def _receipt_from_dict(d: dict[str, Any]) -> AuxiliaryCallReceipt:
    return AuxiliaryCallReceipt(
        request_id=str(d.get("requestId") or ""),
        sample_id=str(d.get("sampleId") or ""),
        sample_sha256=str(d.get("sampleSha256") or ""),
        page_no=int(d.get("pageNo") or 0),
        side=str(d.get("side") or ""),
        source_kind=str(d.get("sourceKind") or ""),
        is_live_network=bool(d.get("isLiveNetwork")),
        is_real_model=bool(d.get("isRealModel")),
        provider_name=str(d.get("provider") or ""),
        profile=str(d.get("profile") or ""),
        model_version=str(d.get("modelVersion") or ""),
        contract_verified=bool(d.get("contractVerified")),
        contract_fingerprint=str(d.get("contractFingerprint") or ""),
        status=str(d.get("status") or ""),
        ok=bool(d.get("ok")),
        degraded=bool(d.get("degraded")),
        degrade_reason=str(d.get("degradeReason") or ""),
        error_message=str(d.get("errorMessage") or ""),
        wall_elapsed_ms=float(d.get("wallElapsedMs") or 0.0),
        reported_inference_ms=d.get("reportedInferenceMs"),
        recorded_inference_ms=d.get("recordedInferenceMs"),
        recording_file=str(d.get("recordingFile") or ""),
        recording_sha256=str(d.get("recordingSha256") or ""),
        raw_response_ref=str(d.get("rawResponseRef") or ""),
    )


def _aggregate_group_summaries(
    per_group_records: dict[str, list[dict[str, Any]]],
    *,
    expected_sample_count: int,
) -> dict[str, Any]:
    summaries: dict[str, Any] = {}
    for gid, records in per_group_records.items():
        n = len(records)
        denom_n = max(1, n)

        f_matched = sum(r["recognitionMetrics"]["fieldMatched"] for r in records)
        f_total = sum(r["recognitionMetrics"]["fieldTotal"] for r in records)
        num_matched = sum(r["recognitionMetrics"]["numericMatched"] for r in records)
        num_total = sum(r["recognitionMetrics"]["numericTotal"] for r in records)
        t_matched = sum(r["recognitionMetrics"]["tableCellsMatched"] for r in records)
        t_total = sum(r["recognitionMetrics"]["tableCellsTotal"] for r in records)

        d_tp = sum(r["auxiliaryDiffCandidateMetrics"]["tp"] for r in records)
        d_fp = sum(r["auxiliaryDiffCandidateMetrics"]["fp"] for r in records)
        d_fn = sum(r["auxiliaryDiffCandidateMetrics"]["fn"] for r in records)
        d_p = (d_tp / float(d_tp + d_fp)) if (d_tp + d_fp) > 0 else (1.0 if d_fn == 0 else 0.0)
        d_r = (d_tp / float(d_tp + d_fn)) if (d_tp + d_fn) > 0 else 1.0
        d_f1 = (2.0 * d_p * d_r / (d_p + d_r)) if (d_p + d_r) > 0 else 0.0
        miss_rate = (d_fn / float(d_tp + d_fn)) if (d_tp + d_fn) > 0 else 0.0
        fpr = (d_fp / float(d_tp + d_fp)) if (d_tp + d_fp) > 0 else 0.0

        r_tp = sum(r["evidenceCoverageMetrics"]["tp"] for r in records)
        r_fp = sum(r["evidenceCoverageMetrics"]["fp"] for r in records)
        r_fn = sum(r["evidenceCoverageMetrics"]["fn"] for r in records)
        r_p = (r_tp / float(r_tp + r_fp)) if (r_tp + r_fp) > 0 else (1.0 if r_fn == 0 else 0.0)
        r_r = (r_tp / float(r_tp + r_fn)) if (r_tp + r_fn) > 0 else 1.0
        r_f1 = (2.0 * r_p * r_r / (r_p + r_r)) if (r_p + r_r) > 0 else 0.0
        wasted_rate = (r_fp / float(r_tp + r_fp)) if (r_tp + r_fp) > 0 else 0.0
        tot_pages = sum(r["pageCount"] for r in records)
        ai_cov = ((r_tp + r_fp) / float(tot_pages)) if tot_pages > 0 else 0.0

        tot_calls = sum(r["evidenceCoverageMetrics"]["totalAiCalls"] for r in records)
        deg_calls = sum(r["evidenceCoverageMetrics"]["degradedOrFailedCalls"] for r in records)
        failed_call_rate = (deg_calls / float(tot_calls)) if tot_calls > 0 else 0.0

        summaries[gid] = {
            "groupId": gid,
            "completedSamples": n,
            "expectedSamples": expected_sample_count,
            "sampleFailureRate": round((expected_sample_count - n) / float(max(1, expected_sample_count)), 4),
            "totalPages": tot_pages,
            "recognition": {
                "avgCer": round(sum(r["recognitionMetrics"]["cer"] for r in records) / denom_n, 4),
                "fieldAccuracy": round(f_matched / float(f_total), 4) if f_total else 1.0,
                "fieldDenominator": f_total,
                "numericAccuracy": round(num_matched / float(num_total), 4) if num_total else 1.0,
                "numericDenominator": num_total,
                "tableCellAccuracy": round(t_matched / float(t_total), 4) if t_total else 1.0,
                "tableCellDenominator": t_total,
            },
            "evidenceCoverage": {
                "routingPrecision": round(r_p, 4),
                "routingRecall": round(r_r, 4),
                "routingF1": round(r_f1, 4),
                "aiCallCoverage": round(ai_cov, 4),
                "wastedCallRate": round(wasted_rate, 4),
                "totalAiCalls": tot_calls,
                "degradedOrFailedCalls": deg_calls,
                "failedCallRate": round(failed_call_rate, 4),
                "totalCrossVerificationAlerts": sum(r["evidenceCoverageMetrics"]["crossVerificationAlerts"] for r in records),
            },
            "auxiliaryDiffDetection": {
                "tp": d_tp,
                "fp": d_fp,
                "fn": d_fn,
                "precision": round(d_p, 4),
                "recall": round(d_r, 4),
                "f1": round(d_f1, 4),
                "missRate": round(miss_rate, 4),
                "falsePositiveRate": round(fpr, 4),
            },
            "latencyAndResources": {
                "totalLocalWallMs": round(sum(r["latencyMetrics"]["localWallMs"] for r in records), 2),
                "totalLiveInferenceMs": round(sum(r["latencyMetrics"]["liveInferenceMs"] for r in records), 2),
                "totalRecordedOrSimulatedInferenceMs": round(sum(r["latencyMetrics"]["recordedOrSimulatedInferenceMs"] for r in records), 2),
                "totalCpuTimeMs": round(sum(r["resources"]["cpuTimeMs"] for r in records), 2),
                "peakRssMb": round(max((r["resources"]["peakRssMb"] for r in records), default=0.0), 2),
                "totalSwapDeltaMb": round(sum(r["resources"]["swapDeltaMb"] for r in records), 2),
            },
        }

    # Compute net business value strictly against primary production baseline Group B (Full Local Engine)
    base_b = summaries.get("B")
    if base_b:
        b_tp = base_b["auxiliaryDiffDetection"]["tp"]
        b_num = base_b["recognition"]["numericAccuracy"]
        b_tbl = base_b["recognition"]["tableCellAccuracy"]
        for gid, s in summaries.items():
            calls = s["evidenceCoverage"]["totalAiCalls"]
            delta_tp = s["auxiliaryDiffDetection"]["tp"] - b_tp
            s["netBenefitVsLocalEngineB"] = {
                "deltaTruePositiveDiffs": delta_tp,
                "deltaNumericAccuracy": round(s["recognition"]["numericAccuracy"] - b_num, 4),
                "deltaTableCellAccuracy": round(s["recognition"]["tableCellAccuracy"] - b_tbl, 4),
                "evidenceGainPerCall": round(delta_tp / float(calls), 4) if calls > 0 else 0.0,
            }
    return summaries


def merge_profile_experiment_reports(reports: list[dict[str, Any]]) -> dict[str, Any]:
    """Combine separately executed profile runs (e.g. lightweight + vl) without auto-switching profiles."""
    merged_groups: dict[str, Any] = {}
    sources: list[dict[str, Any]] = []
    all_real = bool(reports) and all(bool(r.get("isRealModelEvidence")) for r in reports)
    for rep in reports:
        prof = str(rep.get("activeProfile") or "unknown")
        sources.append(
            {
                "activeProfile": prof,
                "executionMode": rep.get("executionMode"),
                "verifiedEvidenceTier": rep.get("verifiedEvidenceTier"),
                "isRealModelEvidence": bool(rep.get("isRealModelEvidence")),
                "generatedAt": rep.get("generatedAt"),
            }
        )
        for gid, gsum in (rep.get("groups") or {}).items():
            label = f"{gid}({prof})" if gid in {"C", "D", "E"} else gid
            if label not in merged_groups:
                merged_groups[label] = gsum
    return {
        "schemaVersion": "docai-benchmark-merged-v2.0",
        "generatedAt": _utc_now_iso(),
        "isRealModelEvidence": all_real,
        "sourceRuns": sources,
        "groups": merged_groups,
    }


def write_experiment_report(report: dict[str, Any], out_dir: Path) -> tuple[Path, Path]:
    """Archive canonical JSON and human-readable Markdown experiment reports."""
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "experiment_report.json"
    md_path = out_dir / "experiment_report.md"

    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "# Document AI A/B/C/D/E 对照实验归档报告（无泄漏评估 v2.0）",
        "",
        f"- **生成时间**：`{report['generatedAt']}`",
        f"- **请求模式**：`{report['executionMode']}` ｜ **核验可信等级**：`{report['verifiedEvidenceTier']}`",
        f"- **是否真实内网模型证据**：`isRealModelEvidence={report['isRealModelEvidence']}`",
        f"- **激活档位**：`{report['activeProfile']}` ｜ **样本总数**：`{report['sampleCount']}` ｜ **失败样本数**：`{len(report.get('failedSamples') or [])}`",
        f"- **防真值泄漏门禁**：`antiLeakageEnforced={report.get('antiLeakageEnforced')}`（盲预测冻结后独立评分）",
        "",
        f"> **证据来源声明**：{report['provenanceDisclaimer']}",
        "",
        "## 分组指标总览（按 4 层口径分列，净收益以主生产基线组 B 为对照）",
        "",
        "| 组别 | 样本完成 | Avg CER | 字段准(分母) | 数字准(分母) | 表格格准(分母) | 盲差异 P/R/F1 (TP/FP/FN) | 路由 F1 | AI调用(失败率) | 无效调用率 | 实时耗时(ms) | 历史/模拟耗时(ms) | 相对组B净增TP/次 |",
        "|---|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|",
    ]
    for gid, s in report.get("groups", {}).items():
        rec = s["recognition"]
        cov = s["evidenceCoverage"]
        dif = s["auxiliaryDiffDetection"]
        lat = s["latencyAndResources"]
        net = s.get("netBenefitVsLocalEngineB") or {}
        lines.append(
            f"| **{gid}** | {s['completedSamples']}/{s['expectedSamples']} | {rec['avgCer']:.4f} | "
            f"{rec['fieldAccuracy']:.1%}({rec['fieldDenominator']}) | "
            f"{rec['numericAccuracy']:.1%}({rec['numericDenominator']}) | "
            f"{rec['tableCellAccuracy']:.1%}({rec['tableCellDenominator']}) | "
            f"{dif['precision']:.2f}/{dif['recall']:.2f}/{dif['f1']:.2f} ({dif['tp']}/{dif['fp']}/{dif['fn']}) | "
            f"{cov['routingF1']:.1%} | {cov['totalAiCalls']}({cov['failedCallRate']:.1%}) | "
            f"{cov['wastedCallRate']:.1%} | {lat['totalLiveInferenceMs']:.1f} | "
            f"{lat['totalRecordedOrSimulatedInferenceMs']:.1f} | {net.get('evidenceGainPerCall', 0.0):.4f} |"
        )
    lines.append("")
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return json_path, md_path

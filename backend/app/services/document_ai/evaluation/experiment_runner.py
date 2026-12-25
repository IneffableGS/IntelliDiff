"""Controlled A/B/C/D/E Experiment Runner & Evidence Archiver for Document AI Benchmark (Phase 4A).

Experiment Groups:
- A: Deterministic PDF engine baseline (native PDF extraction only, no OCR/AI).
- B: Deterministic engine + Existing Local OCR.
- C: Full local engine + PP-OCRv5 auxiliary evidence (all candidate pages, lightweight profile).
- D: Full local engine + PaddleOCR-VL-1.8 auxiliary evidence (all candidate pages, vl profile).
- E: Intelligent Difficult-Page Routing + Cost-Aware On-Demand Model Strategy.

Strict Honesty & Provenance Contract:
- Every run explicitly records `executionMode` (`SIMULATED_MOCK`, `RECORDED_REPLAY`,
  or `REAL_INTRANET_MODEL`) and `isRealModelEvidence` (`False` for mock/simulated).
- Simulated outputs include a mandatory disclaimer forbidding citation as real model
  accuracy, latency, or business ROI proof.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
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
from app.services.document_ai.protocol import DocumentAIMode, DocumentAIProfile
from app.services.document_ai.strategy.evidence_cross_verifier import (
    cross_verify_page_evidence,
    normalize_deterministic_page_evidence,
    normalize_document_ai_evidence,
)
from app.services.document_ai.strategy.page_router import (
    EngineTier,
    RoutingBudget,
    RoutingPolicyConfig,
    plan_document_routing,
)


class ExperimentExecutionMode(str, Enum):
    SIMULATED_MOCK = "SIMULATED_MOCK"
    RECORDED_REPLAY = "RECORDED_REPLAY"
    REAL_INTRANET_MODEL = "REAL_INTRANET_MODEL"


EXPERIMENT_GROUPS: tuple[dict[str, str], ...] = (
    {"id": "A", "name": "Deterministic Native Baseline", "description": "现有确定性引擎基线（纯原生矢量解析，不含 OCR 与远端模型）"},
    {"id": "B", "name": "Deterministic + Local OCR", "description": "确定性引擎 + 现有本地 OCR（当前生产基线能力）"},
    {"id": "C", "name": "Full Local + PP-OCRv5 (All Pages)", "description": "现有完整引擎 + 全量页 PP-OCRv5 辅助证据（无智能路由对照）"},
    {"id": "D", "name": "Full Local + PaddleOCR-VL-1.8 (All Pages)", "description": "现有完整引擎 + 全量页 PaddleOCR-VL-1.8 辅助证据（无智能路由对照）"},
    {"id": "E", "name": "Intelligent Routing + Cost-Aware On-Demand AI", "description": "智能困难页筛选 + 收益成本约束按需模型调用策略"},
)

AuxiliaryProviderFn = Callable[[dict[str, Any], int, str, DocumentAIProfile], dict[str, Any]]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _extract_native_page_snapshot(pdf_path: Path, page_no: int) -> dict[str, Any]:
    """Read-only PyMuPDF page signal extraction (zero modification to frozen pdf_compare/)."""
    import pymupdf

    doc = pymupdf.open(str(pdf_path))
    try:
        page = doc.load_page(page_no - 1)
        text = page.get_text("text") or ""
        blocks = []
        for blk in page.get_text("blocks") or []:
            if len(blk) >= 5 and str(blk[4]).strip():
                blocks.append(
                    {
                        "text": str(blk[4]).strip(),
                        "bbox": [round(float(blk[0]), 2), round(float(blk[1]), 2), round(float(blk[2]), 2), round(float(blk[3]), 2)],
                    }
                )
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
        uncovered_ratio = min(1.0, img_area / page_area) if len(text.strip()) < 25 else min(1.0, (img_area / page_area) * 0.5)
        text_extractable = len(text.strip()) >= 15
        garbled = ("\ufffd" in text) or any("\ue000" <= ch <= "\uf8ff" for ch in text)
        return {
            "pageNumber": page_no,
            "text": text,
            "rawText": text,
            "blocks": blocks,
            "charCount": len(text.strip()),
            "textExtractable": text_extractable,
            "garbledNativeText": garbled,
            "needsOcr": (not text_extractable) or garbled,
            "imageCount": len(images),
            "drawingCount": len(drawings),
            "uncoveredImageRatio": round(uncovered_ratio, 4),
            "ocrBlocks": [],
            "tables": [],
        }
    finally:
        doc.close()


def _default_simulated_auxiliary_provider(
    sample_gt: dict[str, Any],
    page_no: int,
    side: str,
    profile: DocumentAIProfile,
) -> dict[str, Any]:
    """Deterministic simulated provider for pipeline verification ONLY (never real model evidence!)."""
    sim_profiles = sample_gt.get("simulatedResponses") or {}
    prof_key = "vl" if profile == DocumentAIProfile.VL else "lightweight"
    side_map = (sim_profiles.get(prof_key) or {}).get(side) or {}
    pg_payload = side_map.get(str(page_no)) or {}

    text_lines = list(pg_payload.get("lines") or [])
    tables = list(pg_payload.get("tables") or [])
    simulated_ms = float(pg_payload.get("simulatedLatencyMs") or (4200.0 if profile == DocumentAIProfile.LIGHTWEIGHT else 38000.0))

    blocks = [
        {
            "text": line,
            "pageNo": page_no,
            "bbox": [40.0, 40.0 + idx * 28.0, 520.0, 64.0 + idx * 28.0],
            "confidence": float(pg_payload.get("confidence") or (0.96 if profile == DocumentAIProfile.VL else 0.93)),
            "blockType": "text",
            "source": "paddleocr_vl_1_8" if profile == DocumentAIProfile.VL else "paddle_pp_ocrv5",
        }
        for idx, line in enumerate(text_lines)
    ]
    table_objs = [
        {
            "pageNo": page_no,
            "rows": tbl.get("rows") or [],
            "markdown": tbl.get("markdown") or "",
            "html": tbl.get("html") or "",
            "confidence": float(tbl.get("confidence") or 0.95),
            "source": "paddleocr_vl_1_8" if profile == DocumentAIProfile.VL else "paddle_pp_ocrv5",
        }
        for tbl in tables
    ]
    return {
        "status": "ok",
        "ok": True,
        "degraded": False,
        "profile": prof_key,
        "provider": "simulated_mock_paddle",
        "elapsedMs": simulated_ms,
        "isSimulated": True,
        "pages": [
            {
                "pageNo": page_no,
                "textBlocks": blocks,
                "tables": table_objs,
                "rawText": "\n".join(text_lines),
                "avgConfidence": float(pg_payload.get("confidence") or 0.94),
            }
        ],
    }


def _enrich_page_with_gt_signals(
    page_snap: dict[str, Any],
    sample_gt: dict[str, Any],
    *,
    side: str,
    include_local_ocr: bool,
) -> dict[str, Any]:
    """Attach ground-truth layout signals (tables/columns) and optional local OCR blocks cleanly."""
    pno = int(page_snap["pageNumber"])
    enriched = dict(page_snap)
    meta = ((sample_gt.get("pageSignals") or {}).get(side) or {}).get(str(pno)) or {}
    for k in (
        "columnCount",
        "multiColumn",
        "crossPageTableContinuation",
        "hasInsuranceCriticalContent",
        "tableError",
        "ocrError",
        "layoutHealthIssues",
    ):
        if k in meta:
            enriched[k] = meta[k]
    if meta.get("nativeTables"):
        enriched["tables"] = list(meta["nativeTables"])
    if include_local_ocr and meta.get("localOcrBlocks"):
        enriched["ocrBlocks"] = list(meta["localOcrBlocks"])
        if meta.get("localOcrTables") and not enriched.get("tables"):
            enriched["tables"] = list(meta["localOcrTables"])
    return enriched


def _collect_detected_diff_keys(
    sample_gt: dict[str, Any],
    old_text: str,
    new_text: str,
    old_rows: list[list[str]],
    new_rows: list[list[str]],
) -> set[str]:
    """Evaluate which ground-truth diff assertions are demonstrably surfaced by the observed texts/tables."""
    detected: set[str] = set()
    flat_old = old_text + "\n" + "\n".join(" ".join(r) for r in old_rows)
    flat_new = new_text + "\n" + "\n".join(" ".join(r) for r in new_rows)
    for diff_spec in sample_gt.get("expectedDiffs") or []:
        did = str(diff_spec.get("diffId") or "")
        old_tok = str(diff_spec.get("oldToken") or "")
        new_tok = str(diff_spec.get("newToken") or "")
        if not did:
            continue
        old_seen = (old_tok in flat_old) if old_tok else True
        new_seen = (new_tok in flat_new) if new_tok else True
        # A diff is detected if BOTH differing tokens are captured on their respective sides
        # and they are distinct (not washed away or blanked out)
        if old_seen and new_seen and (old_tok != new_tok):
            detected.add(did)
    return detected


def _evaluate_group_on_sample(
    *,
    group_id: str,
    sample_entry: dict[str, Any],
    sample_gt: dict[str, Any],
    old_pdf: Path,
    new_pdf: Path,
    aux_provider: AuxiliaryProviderFn,
    active_profile_for_e: DocumentAIProfile = DocumentAIProfile.VL,
) -> dict[str, Any]:
    t0 = time.monotonic()
    res_before = sample_process_resources()

    include_local_ocr = group_id in {"B", "C", "D", "E"}
    page_count = int(sample_gt.get("pageCount") or 1)

    old_pages: list[dict[str, Any]] = []
    new_pages: list[dict[str, Any]] = []
    for pno in range(1, page_count + 1):
        old_pages.append(
            _enrich_page_with_gt_signals(
                _extract_native_page_snapshot(old_pdf, pno),
                sample_gt,
                side="old",
                include_local_ocr=include_local_ocr,
            )
        )
        new_pages.append(
            _enrich_page_with_gt_signals(
                _extract_native_page_snapshot(new_pdf, pno),
                sample_gt,
                side="new",
                include_local_ocr=include_local_ocr,
            )
        )

    # Determine which pages invoke auxiliary AI under each group
    ai_calls = 0
    selected_ai_pages: set[int] = set()
    page_profile_map: dict[int, DocumentAIProfile] = {}
    routing_plan: dict[str, Any] | None = None

    if group_id == "C":
        for pno in range(1, page_count + 1):
            selected_ai_pages.add(pno)
            page_profile_map[pno] = DocumentAIProfile.LIGHTWEIGHT
    elif group_id == "D":
        for pno in range(1, page_count + 1):
            selected_ai_pages.add(pno)
            page_profile_map[pno] = DocumentAIProfile.VL
    elif group_id == "E":
        policy = RoutingPolicyConfig(
            document_ai_mode=DocumentAIMode.SHADOW,
            active_remote_profile=active_profile_for_e,
            remote_healthy=True,
            is_batch=False,
            is_sync_interactive=False,
            budget=RoutingBudget(max_ai_pages_per_doc=2, max_extra_latency_ms=100_000.0),
        )
        # Combine worst-case signals across old/new per page for routing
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
                    "ocrError": bool(op.get("ocrError")) or bool(np.get("ocrError")),
                    "tableError": bool(op.get("tableError")) or bool(np.get("tableError")),
                    "uncoveredImageRatio": max(float(op.get("uncoveredImageRatio") or 0.0), float(np.get("uncoveredImageRatio") or 0.0)),
                    "ocrBlocks": list(op.get("ocrBlocks") or []) + list(np.get("ocrBlocks") or []),
                    "tables": list(op.get("tables") or []) + list(np.get("tables") or []),
                    "columnCount": max(int(op.get("columnCount") or 1), int(np.get("columnCount") or 1)),
                    "multiColumn": bool(op.get("multiColumn")) or bool(np.get("multiColumn")),
                    "crossPageTableContinuation": bool(op.get("crossPageTableContinuation")) or bool(np.get("crossPageTableContinuation")),
                    "hasInsuranceCriticalContent": bool(op.get("hasInsuranceCriticalContent")) or bool(np.get("hasInsuranceCriticalContent")),
                }
            )
        routing_plan = plan_document_routing(merged_pages, policy=policy)
        for dec in routing_plan["decisions"]:
            if dec["invokeRemoteAi"]:
                pno = int(dec["pageNumber"])
                selected_ai_pages.add(pno)
                page_profile_map[pno] = (
                    DocumentAIProfile.VL if dec["remoteProfile"] == "vl" else DocumentAIProfile.LIGHTWEIGHT
                )

    # Assemble observed texts, tables & cross-verification insights
    old_text_parts: list[str] = []
    new_text_parts: list[str] = []
    old_table_rows: list[list[str]] = []
    new_table_rows: list[list[str]] = []
    cross_alerts_total = 0
    simulated_extra_latency_ms = 0.0

    for pno in range(1, page_count + 1):
        op = old_pages[pno - 1]
        np = new_pages[pno - 1]

        # Base deterministic text (native + optional local OCR)
        op_base_txt = ("" if op.get("garbledNativeText") else str(op.get("text") or ""))
        np_base_txt = ("" if np.get("garbledNativeText") else str(np.get("text") or ""))
        if include_local_ocr:
            op_ocr_txt = "\n".join(str(b.get("text") or "") for b in (op.get("ocrBlocks") or []))
            np_ocr_txt = "\n".join(str(b.get("text") or "") for b in (np.get("ocrBlocks") or []))
            op_base_txt = (op_base_txt + "\n" + op_ocr_txt).strip()
            np_base_txt = (np_base_txt + "\n" + np_ocr_txt).strip()

        op_rows = [row for tbl in (op.get("tables") or []) for row in (tbl.get("rows") or [])]
        np_rows = [row for tbl in (np.get("tables") or []) for row in (tbl.get("rows") or [])]

        if pno in selected_ai_pages:
            prof = page_profile_map[pno]
            aux_old = aux_provider(sample_gt, pno, "old", prof)
            aux_new = aux_provider(sample_gt, pno, "new", prof)
            ai_calls += 2
            simulated_extra_latency_ms += float(aux_old.get("elapsedMs") or 0.0) + float(aux_new.get("elapsedMs") or 0.0)

            # Cross-verify read-only evidence on both sides
            cv_old = cross_verify_page_evidence(
                page_no=pno,
                baseline_units=normalize_deterministic_page_evidence(op),
                auxiliary_units=normalize_document_ai_evidence(aux_old, default_page_no=pno),
                ai_degraded=bool(aux_old.get("degraded")),
            )
            cv_new = cross_verify_page_evidence(
                page_no=pno,
                baseline_units=normalize_deterministic_page_evidence(np),
                auxiliary_units=normalize_document_ai_evidence(aux_new, default_page_no=pno),
                ai_degraded=bool(aux_new.get("degraded")),
            )
            cross_alerts_total += len(cv_old.risk_alerts) + len(cv_new.risk_alerts)

            def _merge_aux_into_eval_view(
                page_snap: dict[str, Any],
                base_txt: str,
                base_rows: list[list[str]],
                aux_res: dict[str, Any],
            ) -> tuple[str, list[list[str]]]:
                aux_txt_chunks: list[str] = []
                out_rows = list(base_rows)
                for pg_res in aux_res.get("pages") or []:
                    raw = str(pg_res.get("rawText") or "").strip()
                    if raw:
                        aux_txt_chunks.append(raw)
                    for tbl in pg_res.get("tables") or []:
                        if tbl.get("rows"):
                            out_rows = list(tbl["rows"])
                            # Include cell text in text view when table cells carry the page's data
                            cell_lines = [" ".join(str(c) for c in r if str(c).strip()) for r in tbl["rows"]]
                            aux_txt_chunks.extend(line for line in cell_lines if line)
                aux_combined = "\n".join(aux_txt_chunks).strip()
                if not aux_combined:
                    return base_txt, out_rows
                # On healthy native pages, avoid duplicating identical text; on scanned/garbled/low-conf pages,
                # auxiliary output supersedes degraded/incomplete local extraction for evaluation scoring.
                if page_snap.get("textExtractable") and not page_snap.get("garbledNativeText") and not page_snap.get("tableError"):
                    return base_txt, out_rows
                return aux_combined, out_rows

            op_base_txt, op_rows = _merge_aux_into_eval_view(op, op_base_txt, op_rows, aux_old)
            np_base_txt, np_rows = _merge_aux_into_eval_view(np, np_base_txt, np_rows, aux_new)

        old_text_parts.append(op_base_txt)
        new_text_parts.append(np_base_txt)
        old_table_rows.extend(op_rows)
        new_table_rows.extend(np_rows)

    full_old_text = "\n".join(old_text_parts)
    full_new_text = "\n".join(new_text_parts)

    ref_new_text = str(sample_gt.get("referenceNewText") or "")
    cer = compute_cer(ref_new_text, full_new_text)
    field_acc = compute_field_accuracy(sample_gt.get("expectedNewFields") or {}, full_new_text)
    num_acc = compute_numeric_accuracy(sample_gt.get("expectedNewNumbers") or [], full_new_text)
    tbl_acc = compute_table_cell_accuracy(sample_gt.get("expectedNewTableRows") or [], new_table_rows)

    expected_diff_ids = {str(d.get("diffId")) for d in (sample_gt.get("expectedDiffs") or []) if d.get("diffId")}
    detected_diff_ids = _collect_detected_diff_keys(sample_gt, full_old_text, full_new_text, old_table_rows, new_table_rows)
    diff_metrics = compute_diff_detection_metrics(expected_diff_ids, detected_diff_ids)

    expected_diff_pages = {int(p) for p in (sample_gt.get("expectedDifficultPages") or [])}
    routing_metrics = compute_routing_metrics(expected_diff_pages, selected_ai_pages, page_count)

    wall_ms = (time.monotonic() - t0) * 1000.0
    res_after = sample_process_resources()

    return {
        "sampleId": sample_entry["sampleId"],
        "scenario": sample_entry["scenario"],
        "groupId": group_id,
        "pageCount": page_count,
        "cer": cer,
        "fieldAccuracy": field_acc["accuracy"],
        "numericAccuracy": num_acc["accuracy"],
        "tableCellAccuracy": tbl_acc["cellAccuracy"],
        "diffDetection": diff_metrics,
        "routing": routing_metrics,
        "aiCalls": ai_calls,
        "crossVerificationAlerts": cross_alerts_total,
        "localWallMs": round(wall_ms, 2),
        "simulatedExtraLatencyMs": round(simulated_extra_latency_ms, 2),
        "perPageLatencyMs": round((wall_ms + simulated_extra_latency_ms) / max(1, page_count), 2),
        "resources": {
            "cpuTimeMs": round(max(0.0, res_after["cpuTimeMs"] - res_before["cpuTimeMs"]), 2),
            "peakRssMb": max(res_before["rssMb"], res_after["rssMb"]),
            "swapDeltaMb": round(max(0.0, res_after["swapMb"] - res_before["swapMb"]), 2),
        },
        "routingPlan": routing_plan,
    }


def run_controlled_ablation_suite(
    *,
    benchmark_dir: Path,
    pdf_dir: Path,
    execution_mode: ExperimentExecutionMode = ExperimentExecutionMode.SIMULATED_MOCK,
    aux_provider: AuxiliaryProviderFn | None = None,
    groups: tuple[str, ...] = ("A", "B", "C", "D", "E"),
    active_profile_for_e: DocumentAIProfile = DocumentAIProfile.VL,
) -> dict[str, Any]:
    """Run controlled A/B/C/D/E evaluation across all registered benchmark samples."""
    registry = json.loads((benchmark_dir / "registry.json").read_text(encoding="utf-8"))
    samples = list(registry.get("samples") or [])
    provider = aux_provider or _default_simulated_auxiliary_provider
    is_real_model = execution_mode == ExperimentExecutionMode.REAL_INTRANET_MODEL

    group_summaries: dict[str, Any] = {}
    per_group_records: dict[str, list[dict[str, Any]]] = {}

    for gid in groups:
        records: list[dict[str, Any]] = []
        for entry in samples:
            sid = entry["sampleId"]
            gt_path = benchmark_dir / "ground_truth" / f"{sid}.json"
            sample_gt = json.loads(gt_path.read_text(encoding="utf-8"))
            old_pdf = pdf_dir / sid / "old.pdf"
            new_pdf = pdf_dir / sid / "new.pdf"
            records.append(
                _evaluate_group_on_sample(
                    group_id=gid,
                    sample_entry=entry,
                    sample_gt=sample_gt,
                    old_pdf=old_pdf,
                    new_pdf=new_pdf,
                    aux_provider=provider,
                    active_profile_for_e=active_profile_for_e,
                )
            )
        per_group_records[gid] = records

        n = max(1, len(records))
        tot_tp = sum(r["diffDetection"]["tp"] for r in records)
        tot_fp = sum(r["diffDetection"]["fp"] for r in records)
        tot_fn = sum(r["diffDetection"]["fn"] for r in records)
        micro_p = (tot_tp / float(tot_tp + tot_fp)) if (tot_tp + tot_fp) > 0 else 1.0
        micro_r = (tot_tp / float(tot_tp + tot_fn)) if (tot_tp + tot_fn) > 0 else 1.0
        micro_f1 = (2.0 * micro_p * micro_r / (micro_p + micro_r)) if (micro_p + micro_r) > 0 else 0.0
        miss_rate = (tot_fn / float(tot_tp + tot_fn)) if (tot_tp + tot_fn) > 0 else 0.0
        fpr = (tot_fp / float(tot_tp + tot_fp)) if (tot_tp + tot_fp) > 0 else 0.0

        total_ai_calls = sum(r["aiCalls"] for r in records)
        total_pages = sum(r["pageCount"] for r in records)
        r_tp = sum(r["routing"]["tp"] for r in records)
        r_fp = sum(r["routing"]["fp"] for r in records)
        r_fn = sum(r["routing"]["fn"] for r in records)
        r_prec = (r_tp / float(r_tp + r_fp)) if (r_tp + r_fp) > 0 else (1.0 if r_fn == 0 else 0.0)
        r_rec = (r_tp / float(r_tp + r_fn)) if (r_tp + r_fn) > 0 else 1.0
        r_f1 = (2.0 * r_prec * r_rec / (r_prec + r_rec)) if (r_prec + r_rec) > 0 else 0.0
        wasted_call_rate = (r_fp / float(r_tp + r_fp)) if (r_tp + r_fp) > 0 else 0.0
        ai_coverage = ((r_tp + r_fp) / float(total_pages)) if total_pages > 0 else 0.0

        group_summaries[gid] = {
            "groupId": gid,
            "sampleCount": len(records),
            "avgCer": round(sum(r["cer"] for r in records) / n, 4),
            "avgFieldAccuracy": round(sum(r["fieldAccuracy"] for r in records) / n, 4),
            "avgNumericAccuracy": round(sum(r["numericAccuracy"] for r in records) / n, 4),
            "avgTableCellAccuracy": round(sum(r["tableCellAccuracy"] for r in records) / n, 4),
            "diffMicroPrecision": round(micro_p, 4),
            "diffMicroRecall": round(micro_r, 4),
            "diffMicroF1": round(micro_f1, 4),
            "missRate": round(miss_rate, 4),
            "falsePositiveRate": round(fpr, 4),
            "routingPrecision": round(r_prec, 4),
            "routingRecall": round(r_rec, 4),
            "routingF1": round(r_f1, 4),
            "aiCallCoverage": round(ai_coverage, 4),
            "wastedCallRate": round(wasted_call_rate, 4),
            "totalAiCalls": total_ai_calls,
            "avgPerPageLatencyMs": round(sum(r["perPageLatencyMs"] for r in records) / n, 2),
            "totalExtraLatencyMs": round(sum(r["simulatedExtraLatencyMs"] for r in records), 2),
            "totalCpuTimeMs": round(sum(r["resources"]["cpuTimeMs"] for r in records), 2),
            "peakRssMb": round(max((r["resources"]["peakRssMb"] for r in records), default=0.0), 2),
            "totalSwapDeltaMb": round(sum(r["resources"]["swapDeltaMb"] for r in records), 2),
            "totalCrossVerificationAlerts": sum(r["crossVerificationAlerts"] for r in records),
        }

    # Compute effective evidence gain per AI call relative to Group B (existing local OCR baseline)
    base_b = group_summaries.get("B")
    if base_b:
        base_b_tp = sum(r["diffDetection"]["tp"] for r in per_group_records.get("B", []))
        for gid, summary in group_summaries.items():
            g_tp = sum(r["diffDetection"]["tp"] for r in per_group_records.get(gid, []))
            delta_tp = g_tp - base_b_tp
            calls = int(summary["totalAiCalls"])
            summary["deltaTruePositiveDiffsVsB"] = delta_tp
            summary["evidenceGainPerCall"] = round(delta_tp / float(calls), 4) if calls > 0 else 0.0
            summary["e2eOverheadMsVsB"] = round(
                float(summary["totalExtraLatencyMs"]) - float(base_b["totalExtraLatencyMs"]), 2
            )

    disclaimer = (
        "【模拟/预录制演练声明】本次运行使用合成样本与 Mock/预录制响应验证评估流程与策略逻辑，"
        "严格禁止将本报告中的准确率、耗时或收益数字作为真实内网 PaddleOCR-VL-1.8 / PP-OCRv5 模型的生产性能或业务收益依据。"
        if not is_real_model
        else "本次运行连接了真实内网模型服务，结果归属对应样本与验收批次。"
    )

    return {
        "schemaVersion": "docai-benchmark-report-v1.0",
        "generatedAt": _utc_now_iso(),
        "benchmarkVersion": registry.get("benchmarkVersion", "1.0.0"),
        "executionMode": execution_mode.value,
        "isRealModelEvidence": is_real_model,
        "provenanceDisclaimer": disclaimer,
        "activeProfileForGroupE": active_profile_for_e.value,
        "sampleCount": len(samples),
        "groups": group_summaries,
        "details": per_group_records,
    }


def write_experiment_report(report: dict[str, Any], out_dir: Path) -> tuple[Path, Path]:
    """Archive both canonical JSON and human-readable Markdown experiment reports."""
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "experiment_report.json"
    md_path = out_dir / "experiment_report.md"

    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "# Document AI A/B/C/D/E 对照实验归档报告",
        "",
        f"- **生成时间**：`{report['generatedAt']}`",
        f"- **执行模式**：`{report['executionMode']}`（`isRealModelEvidence={report['isRealModelEvidence']}`）",
        f"- **样本总数**：`{report['sampleCount']}`",
        "",
        f"> **证据边界声明**：{report['provenanceDisclaimer']}",
        "",
        "## 分组指标总览",
        "",
        "| 组别 | Avg CER | 字段准确率 | 数字准确率 | 表格格准 | 差异 Recall | 漏检率 | 路由 F1 | AI 调用数 | 无效调用率 | 额外耗时(ms) | 单次调用有效增量 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for gid, s in report.get("groups", {}).items():
        lines.append(
            f"| **{gid}** | {s['avgCer']:.4f} | {s['avgFieldAccuracy']:.2%} | {s['avgNumericAccuracy']:.2%} | "
            f"{s['avgTableCellAccuracy']:.2%} | {s['diffMicroRecall']:.2%} | {s['missRate']:.2%} | "
            f"{s['routingF1']:.2%} | {s['totalAiCalls']} | {s['wastedCallRate']:.2%} | "
            f"{s['totalExtraLatencyMs']:.1f} | {s.get('evidenceGainPerCall', 0.0):.4f} |"
        )
    lines.append("")
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return json_path, md_path

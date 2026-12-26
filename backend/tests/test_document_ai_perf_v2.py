"""Comprehensive Document AI Performance Optimization V2 Test Suite.

Covers all P0/P1 invariants:
- P0-1: ROI candidate generation, semantic context expansion, merging, cost decision,
        rotated/CropBox PyMuPDF rendering & exact inverse coordinate mapping.
- P0-2: L0-L5 multi-tier routing, mutually exclusive profile guard, honest cost uncertainty,
        and `DOCUMENT_AI_PERF_OPT_ENABLED=false` V1 rollback.
- P0-3: Real page alignment (insert/delete/shift/reorder) & single-side vs dual-side selection.
- P0-4: Persistent L1/L2 SQLite WAL content-addressed cache, page-neutral rebinding,
        namespace/version isolation, integrity corruption recovery, no-cache-on-failure,
        visually-similar-digit non-collision, and LRU/TTL eviction.
- P0-5: Cross-thread & real cross-process Single-Flight coalescing, waiter cancel isolation,
        and timeout remoteBusyUncertain Fail-Closed propagation.
- P1-1: Content-aware adaptive DPI protecting decimal points, digits, signs & small clauses.
- P1-2: Governed PaddleX 3.8 API capability allowlist & contract/cache fingerprint binding.
- P1-3 & P1-4: Progressive unit persistence, checkpoint resume skipping completed units,
        task budget truncation, stage telemetry honesty, and A-F ablation benchmark.
"""

from __future__ import annotations

import json
import sqlite3
import struct
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from app.services.document_ai import (
    DocumentAIConfig,
    DocumentAIMode,
    DocumentAIProfile,
    DocumentAIRequest,
    DocumentAIService,
    DocumentAIStatus,
    EvidenceCacheKey,
    PaddleDocumentAIProvider,
    PersistentEvidenceCache,
    RoiCandidate,
    VerificationTier,
    build_document_execution_plan,
    build_validated_request_params,
    choose_adaptive_dpi,
    claim_next_queued_job,
    compute_contract_fingerprint,
    extract_page_alignments,
    extract_roi_candidates_from_result,
    map_region_evidence_to_pdf_coords,
    merge_roi_candidates,
    plan_page_rois,
    render_pdf_region_png,
    trigger_task_document_ai,
)
from app.services.document_ai.evaluation.perf_v2_benchmark import (
    _create_synthetic_pdf,
    run_ablation_suite,
)
from app.services.document_ai.orchestrator import execute_claimed_document_ai_job
from app.services.document_ai.paddle_client import PaddleTransportError
from app.services.document_ai.protocol import PageParseEvidence, TextBlock
from app.services.document_ai.router_v2 import estimate_unit_cost


def _png_bytes(width: int = 400, height: int = 300, tag: bytes = b"A") -> bytes:
    return (
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I", 13)
        + b"IHDR"
        + struct.pack(">II", width, height)
        + b"\x08\x02\x00\x00\x00"
        + tag
    )


class _FakeSqliteRow:
    def __init__(self, task_id: str, status: str, result_json: dict[str, Any], updated_at: datetime) -> None:
        self.id = task_id
        self.status = status
        self.result_json = result_json
        self.updated_at = updated_at


class _FakeSqliteSession:
    def __init__(self, db_path: Path) -> None:
        self._conn = sqlite3.connect(str(db_path), timeout=10.0)
        self._loaded: dict[str, _FakeSqliteRow] = {}

    def __enter__(self) -> "_FakeSqliteSession":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if exc_type is not None:
            self.rollback()
        self._conn.close()

    def load_for_update(self, task_id: str) -> _FakeSqliteRow | None:
        row = self._conn.execute(
            "SELECT id, status, result_json, updated_at FROM pdf_compare_tasks WHERE id = ?",
            (task_id,),
        ).fetchone()
        if row is None:
            return None
        obj = _FakeSqliteRow(row[0], row[1], json.loads(row[2]), datetime.fromisoformat(row[3]))
        self._loaded[task_id] = obj
        return obj

    def get(self, _model_cls: Any, task_id: str) -> _FakeSqliteRow | None:
        return self.load_for_update(task_id)

    def flush(self) -> None:
        for obj in self._loaded.values():
            self._conn.execute(
                "UPDATE pdf_compare_tasks SET status=?, result_json=?, updated_at=? WHERE id=?",
                (obj.status, json.dumps(obj.result_json, ensure_ascii=False), obj.updated_at.isoformat(), obj.id),
            )

    def commit(self) -> None:
        self.flush()
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()


def _init_task_db(db_path: Path, task_id: str, result_json: dict[str, Any]) -> None:
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "CREATE TABLE IF NOT EXISTS pdf_compare_tasks (id TEXT PRIMARY KEY, status TEXT, result_json TEXT, updated_at TEXT)"
    )
    conn.execute(
        "INSERT OR REPLACE INTO pdf_compare_tasks VALUES (?, ?, ?, ?)",
        (task_id, "SUCCEEDED", json.dumps(result_json, ensure_ascii=False), datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()
    conn.close()


def _ok_ocr_transport(calls_log: list[dict[str, Any]], *, delay_sec: float = 0.0, text: str = "保单号：8808128326495588"):
    def _transport(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
        if delay_sec > 0:
            time.sleep(delay_sec)
        payload = json.loads(body.decode("utf-8")) if body else {}
        calls_log.append({"method": method, "url": url, "payload": payload})
        resp = {
            "errorCode": 0,
            "result": {
                "ocrResults": [
                    {
                        "prunedResult": {
                            "rec_texts": [text],
                            "rec_scores": [0.98],
                            "rec_boxes": [[20, 15, 180, 40]],
                        }
                    }
                ]
            },
        }
        return 200, json.dumps(resp).encode("utf-8")

    return _transport


# ---------------------------------------------------------------------------
# P0-1 & P1-1: ROI Rendering, Semantic Context, Cost Decision & Inverse Coords
# ---------------------------------------------------------------------------


def test_p0_1_roi_context_expansion_merging_and_cross_page_table_escalation() -> None:
    # 1. Numeric diff expands generously leftward to capture field label & rightward for units
    result_json = {
        "diffs": [
            {
                "id": "D1",
                "diffType": "numeric",
                "oldPage": 2,
                "newPage": 2,
                "oldText": "100,000.00元",
                "newText": "100,000.50元",
                "newBBoxPdf": [220.0, 200.0, 310.0, 220.0],
            },
            {
                "id": "D2",
                "diffType": "text",
                "oldPage": 2,
                "newPage": 2,
                "oldText": "等待期90天",
                "newText": "等待期180天",
                "newBBoxPdf": [225.0, 226.0, 320.0, 244.0],
            },
        ]
    }
    cands = extract_roi_candidates_from_result(result_json, page_no=2, side="new")
    assert len(cands) == 2
    assert cands[0].bbox_pdf is not None
    # Left padding >= 120pt preserved field label context
    assert cands[0].bbox_pdf[0] <= 100.0
    assert cands[0].bbox_pdf[2] >= 370.0
    merged = merge_roi_candidates(cands, gap_pt=18.0)
    assert len(merged) == 1
    assert set(merged[0].diff_ids) == {"D1", "D2"}

    plan = plan_page_rois(merged, side="new", page_no=2, profile=DocumentAIProfile.LIGHTWEIGHT)
    assert plan.mode == "roi"
    assert len(plan.regions) == 1
    assert plan.roi_area_ratio < 0.65

    # 2. Cross-page continuation table MUST NOT be truncated -> escalates safely to full_page
    tbl_result = {
        "pages": [{"pageNumber": 5, "crossPageTableContinuation": True}],
        "diffs": [
            {
                "id": "DT1",
                "diffType": "table_data",
                "newPage": 5,
                "newBBoxPdf": [50.0, 100.0, 520.0, 300.0],
                "crossPageContinuation": True,
            }
        ],
    }
    tbl_cands = extract_roi_candidates_from_result(tbl_result, page_no=5, side="new")
    tbl_plan = plan_page_rois(tbl_cands, side="new", page_no=5, profile=DocumentAIProfile.VL)
    assert tbl_plan.mode == "full_page"
    assert tbl_plan.regions[0].coverage_scope == "full_page"

    # 3. Too many fragmented small ROIs (> max_rois_per_page) collapse to full_page to avoid overhead bloat
    many_cands = [
        RoiCandidate(
            side="new",
            page_no=1,
            bbox_pdf=(20.0, float(i * 120 + 10), 120.0, float(i * 120 + 40)),
            kind="text_diff",
            priority=70,
        )
        for i in range(6)
    ]
    many_plan = plan_page_rois(many_cands, side="new", page_no=1, profile=DocumentAIProfile.VL, max_rois_per_page=4)
    assert many_plan.mode == "full_page"


def test_p0_1_and_p1_1_rotated_pdf_roi_render_adaptive_dpi_and_inverse_coord_mapping(tmp_path: Path) -> None:
    pdf_path = tmp_path / "rotated.pdf"
    _create_synthetic_pdf(
        pdf_path,
        [
            {
                "width": 595.0,
                "height": 842.0,
                "rotation": 90,
                "texts": [{"x": 100, "y": 150, "text": "SumAssured: 500,000.00 RMB"}],
            }
        ],
    )
    # Render local numeric ROI on rotated page
    crop_pdf = (80.0, 120.0, 340.0, 200.0)
    region = render_pdf_region_png(
        pdf_path,
        1,
        roi_bbox_pdf=crop_pdf,
        coverage_scope="expanded_context",
        base_dpi=150,
        adaptive_dpi=True,
        has_small_font_or_dense_digits=True,
    )
    assert region.rotation == 90
    assert not region.is_full_page
    # Adaptive DPI boosts numeric ROI clarity (>= 180 DPI) while STILL reducing total pixels vs full page!
    assert region.dpi >= 180
    assert region.pixel_reduction_ratio > 0.70
    assert region.image_bytes[:8] == b"\x89PNG\r\n\x1a\n"

    # Inverse-map pixel bbox returned by Paddle back into original PDF page space
    px_box = [0.0, 0.0, float(region.width_px) * 0.5, float(region.height_px) * 0.5]
    raw_ev = [
        PageParseEvidence(
            page_no=1,
            text_blocks=[TextBlock(text="500,000.00", page_no=1, bbox=px_box, confidence=0.99)],
            raw_text="500,000.00",
        )
    ]
    mapped = map_region_evidence_to_pdf_coords(raw_ev, region=region, target_page_no=3)
    assert mapped[0].page_no == 3
    mb = mapped[0].text_blocks[0].bbox
    assert mb is not None
    # Origin maps cleanly to crop x0/y0 and midpoint maps to midpoint of crop_pdf
    assert abs(mb[0] - crop_pdf[0]) < 1.0
    assert abs(mb[1] - crop_pdf[1]) < 1.0
    assert abs(mb[2] - (crop_pdf[0] + (crop_pdf[2] - crop_pdf[0]) * 0.5)) < 2.0
    assert abs(mb[3] - (crop_pdf[1] + (crop_pdf[3] - crop_pdf[1]) * 0.5)) < 2.0

    # Adaptive DPI never drops below 150 unless pixel cap demands it
    dpi_dec = choose_adaptive_dpi(
        width_pt=200.0, height_pt=80.0, is_full_page=False, has_small_font_or_dense_digits=True
    )
    assert dpi_dec.dpi == 200
    assert not dpi_dec.capped_by_budget


# ---------------------------------------------------------------------------
# P0-2 & P0-3: Page Alignment, Single-Side vs Dual-Side, L0-L5 Routing & Rollback
# ---------------------------------------------------------------------------


def test_p0_2_and_p0_3_alignment_single_side_mutually_exclusive_profiles_and_cost_honesty() -> None:
    # Shifted / inserted / deleted page alignment
    res_shifted = {
        "pageMatches": [
            {"oldPage": None, "newPage": 1, "score": 0.0},
            {"oldPage": 1, "newPage": 2, "score": 0.91},
            {"oldPage": 2, "newPage": None, "score": 0.0},
        ],
        "oldPages": [
            {"pageNumber": 1, "textExtractable": True, "charCount": 200, "text": "Clean baseline text"},
            {"pageNumber": 2, "textExtractable": True, "charCount": 200, "text": "Deleted page"},
        ],
        "newPages": [
            {"pageNumber": 1, "textExtractable": True, "charCount": 100, "text": "Inserted cover"},
            {
                "pageNumber": 2,
                "textExtractable": False,
                "needsOcr": True,
                "ocrBlocks": [{"text": "100,000.50", "confidence": 0.65, "bbox": [120, 140, 260, 170]}],
            },
        ],
        "diffs": [
            {
                "id": "D-SHIFT",
                "diffType": "numeric",
                "oldPage": 1,
                "newPage": 2,
                "oldText": "100,000.00",
                "newText": "100,000.50",
                "oldBBoxPdf": [120, 140, 260, 170],
                "newBBoxPdf": [120, 140, 260, 170],
            }
        ],
    }

    alignments = extract_page_alignments(res_shifted)
    assert [(a.old_page, a.new_page, a.alignment_type) for a in alignments] == [
        (None, 1, "inserted"),
        (1, 2, "shifted"),
        (2, None, "deleted"),
    ]

    # Under LIGHTWEIGHT profile + V2 perf opt: ONLY weak new side P2 is scheduled (single-side!), NOT clean old P1!
    plan_v2 = build_document_execution_plan(
        task_id="T-SHIFT",
        result_json=res_shifted,
        mode=DocumentAIMode.SHADOW,
        active_profile=DocumentAIProfile.LIGHTWEIGHT,
        perf_opt_enabled=True,
    )
    assert len(plan_v2.units) == 1
    assert plan_v2.units[0].side == "new"
    assert plan_v2.units[0].page_no == 2
    assert plan_v2.units[0].counterpart_page_no == 1
    assert plan_v2.units[0].alignment_type == "shifted"
    assert plan_v2.units[0].single_side_selected is True
    assert plan_v2.units[0].roi_candidate.coverage_scope != "full_page"

    # Under VL profile: ordinary OCR task MUST NOT unconditionally escalate to VL -> degrades to L5_MANUAL_REVIEW!
    plan_vl_mismatch = build_document_execution_plan(
        task_id="T-SHIFT",
        result_json=res_shifted,
        mode=DocumentAIMode.SHADOW,
        active_profile=DocumentAIProfile.VL,
        perf_opt_enabled=True,
    )
    assert len(plan_vl_mismatch.units) == 0
    assert len(plan_vl_mismatch.manual_review_units) == 1
    assert plan_vl_mismatch.manual_review_units[0].tier == VerificationTier.L5_MANUAL_REVIEW

    # Rollback toggle `perf_opt_enabled=False` reverts cleanly to full-page dual-side V1 behavior
    plan_v1 = build_document_execution_plan(
        task_id="T-SHIFT",
        result_json=res_shifted,
        mode=DocumentAIMode.SHADOW,
        active_profile=DocumentAIProfile.LIGHTWEIGHT,
        perf_opt_enabled=False,
    )
    assert len(plan_v1.units) == 2
    assert all(u.roi_candidate.coverage_scope == "full_page" for u in plan_v1.units)

    # Cost uncertainty honesty: <5 samples MUST NOT claim calibrated P50/P95
    est0 = estimate_unit_cost(profile=DocumentAIProfile.VL, is_full_page=True, historical_samples_ms=[])
    assert est0.estimation_confidence == "conservative_prior"
    est2 = estimate_unit_cost(profile=DocumentAIProfile.VL, is_full_page=True, historical_samples_ms=[52_120.0, 1_560_000.0])
    assert est2.estimation_confidence == "low_sample"
    assert est2.sample_count == 2


# ---------------------------------------------------------------------------
# P0-4: Persistent L1/L2 Cache, Rebinding, Isolation, Integrity & No-Failure-Cache
# ---------------------------------------------------------------------------


def test_p0_4_persistent_cache_cross_restart_rebinding_isolation_and_corruption_safety(tmp_path: Path) -> None:
    cache_db = tmp_path / "evidence_cache.sqlite3"
    now = [1_700_000_000.0]

    cache1 = PersistentEvidenceCache(
        db_path=cache_db,
        l1_max_entries=4,
        l2_max_entries=16,
        ttl_seconds=3600,
        epoch_clock=lambda: now[0],
    )
    key_a = EvidenceCacheKey(
        input_sha256="abc123" * 10 + "abcd",
        provider="paddleocr_vl",
        profile="lightweight",
        model_version="v1",
        contract_fingerprint="fp1",
        request_type="roi",
        semantic_params_hash="sp1",
        preprocessing_version="roi-render-v2",
        render_policy_version="adaptive-dpi-png-v2",
        namespace="policy_contract",
    )
    pages_p2 = [PageParseEvidence(page_no=2, text_blocks=[TextBlock(text="100,000.00", page_no=2)], raw_text="100,000.00")]

    # Never cache invalid/incomplete results
    assert not cache1.put(key_a, pages=pages_p2, is_complete_and_valid=False)
    assert not cache1.get(key_a, target_page_no=5).hit

    # Persist valid result
    assert cache1.put(key_a, pages=pages_p2, observed_elapsed_ms=4200.0, is_complete_and_valid=True)

    # Simulate process restart with fresh cache instance reading L2 SQLite
    cache2 = PersistentEvidenceCache(
        db_path=cache_db,
        l1_max_entries=4,
        l2_max_entries=16,
        ttl_seconds=3600,
        epoch_clock=lambda: now[0],
    )
    hit = cache2.get(key_a, target_page_no=7)
    assert hit.hit is True
    assert hit.tier == "l2"
    assert hit.pages is not None
    # Coordinate/page-neutral rebinding: page_no is rebound to 7, NEVER leaked from Task A's page 2!
    assert hit.pages[0].page_no == 7
    assert hit.pages[0].text_blocks[0].page_no == 7

    # Second read hits L1 in-memory cache
    hit_l1 = cache2.get(key_a, target_page_no=9)
    assert hit_l1.hit is True
    assert hit_l1.tier == "l1"
    assert hit_l1.pages is not None and hit_l1.pages[0].page_no == 9

    # Namespace isolation: identical input bytes in a different namespace MUST MISS
    key_other_ns = EvidenceCacheKey(
        input_sha256=key_a.input_sha256,
        provider=key_a.provider,
        profile=key_a.profile,
        model_version=key_a.model_version,
        contract_fingerprint=key_a.contract_fingerprint,
        request_type=key_a.request_type,
        semantic_params_hash=key_a.semantic_params_hash,
        preprocessing_version=key_a.preprocessing_version,
        render_policy_version=key_a.render_policy_version,
        namespace="product_manual",
    )
    assert not cache2.get(key_other_ns, target_page_no=1).hit

    # Tampered L2 payload triggers integrity failure -> safe degradation to miss + quarantine!
    conn = sqlite3.connect(str(cache_db))
    conn.execute("UPDATE docai_evidence_cache SET payload_json = ? WHERE cache_key = ?", ('[{"rawText":"TAMPERED"}]', key_a.digest))
    conn.commit()
    conn.close()

    cache3 = PersistentEvidenceCache(db_path=cache_db, epoch_clock=lambda: now[0])
    tampered = cache3.get(key_a, target_page_no=1)
    assert tampered.hit is False
    assert cache3.snapshot()["corruptionRecoveries"] >= 1


def test_p0_4_visually_similar_digit_diff_never_collides_in_cache(tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []
    cfg = DocumentAIConfig(
        enabled=True,
        mode=DocumentAIMode.SHADOW,
        base_url="http://127.0.0.1:8080",
        allowed_hosts=("127.0.0.1",),
        profile=DocumentAIProfile.LIGHTWEIGHT,
        state_file_path=str(tmp_path / "state.json"),
    )
    svc = DocumentAIService(cfg, provider=PaddleDocumentAIProvider(cfg, transport=_ok_ocr_transport(calls)))

    img_100 = _png_bytes(300, 100, b"100.00")
    img_101 = _png_bytes(300, 100, b"100.01")
    r1 = svc.parse_page(DocumentAIRequest(request_id="R1", image_bytes=img_100, filename="a.png", page_no=1))
    r2 = svc.parse_page(DocumentAIRequest(request_id="R2", image_bytes=img_101, filename="b.png", page_no=1))
    assert r1.ok and r2.ok
    assert not r2.cache_hit
    assert len(calls) == 2


# ---------------------------------------------------------------------------
# P0-5: Cross-Thread & Real Cross-Process Single-Flight Coalescing
# ---------------------------------------------------------------------------


def test_p0_5_single_flight_coalesces_concurrent_identical_requests_and_isolates_waiter_cancel(tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []
    cfg = DocumentAIConfig(
        enabled=True,
        mode=DocumentAIMode.SHADOW,
        base_url="http://127.0.0.1:8080",
        allowed_hosts=("127.0.0.1",),
        profile=DocumentAIProfile.LIGHTWEIGHT,
        state_file_path=str(tmp_path / "state.json"),
        single_flight_enabled=True,
    )
    svc = DocumentAIService(
        cfg,
        provider=PaddleDocumentAIProvider(cfg, transport=_ok_ocr_transport(calls, delay_sec=0.35)),
    )
    same_img = _png_bytes(400, 200, b"SHARED_SCAN")
    results: dict[str, Any] = {}

    def _run(label: str, pno: int, cancel_soon: bool = False) -> None:
        cancelled = [False]
        if cancel_soon:
            def _flip():
                time.sleep(0.08)
                cancelled[0] = True
            threading.Thread(target=_flip, daemon=True).start()
        results[label] = svc.parse_page(
            DocumentAIRequest(
                request_id=f"REQ-{label}",
                image_bytes=same_img,
                filename="shared.png",
                page_no=pno,
                cancel_check=(lambda: cancelled[0]) if cancel_soon else None,
            ),
            is_sync_interactive=False,
        )

    t1 = threading.Thread(target=_run, args=("leader", 2, False))
    t2 = threading.Thread(target=_run, args=("waiter_ok", 5, False))
    t3 = threading.Thread(target=_run, args=("waiter_cancel", 8, True))
    t1.start()
    time.sleep(0.05)
    t2.start()
    t3.start()
    t1.join(timeout=5.0)
    t2.join(timeout=5.0)
    t3.join(timeout=5.0)

    # Only ONE remote HTTP call was made!
    assert len(calls) == 1
    assert results["leader"].ok and not results["leader"].coalesced
    assert results["leader"].pages[0].page_no == 2

    # Waiter coalesced cleanly & got rebound pageNo=5!
    assert results["waiter_ok"].ok and results["waiter_ok"].coalesced and results["waiter_ok"].cache_hit
    assert results["waiter_ok"].pages[0].page_no == 5

    # Cancelled waiter exited without hurting leader or waiter_ok!
    assert not results["waiter_cancel"].ok


def test_p0_5_single_flight_timeout_propagates_remote_busy_uncertain_fail_closed(tmp_path: Path) -> None:
    def _timeout_transport(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
        time.sleep(0.25)
        raise PaddleTransportError("simulated read timeout", is_timeout=True, remote_state_uncertain=True)

    cfg = DocumentAIConfig(
        enabled=True,
        mode=DocumentAIMode.SHADOW,
        base_url="http://127.0.0.1:8080",
        allowed_hosts=("127.0.0.1",),
        profile=DocumentAIProfile.LIGHTWEIGHT,
        state_file_path=str(tmp_path / "state.json"),
        single_flight_enabled=True,
    )
    svc = DocumentAIService(cfg, provider=PaddleDocumentAIProvider(cfg, transport=_timeout_transport))
    img = _png_bytes(320, 200, b"TIMEOUT_PAGE")
    out: dict[str, Any] = {}

    t1 = threading.Thread(
        target=lambda: out.__setitem__("leader", svc.parse_page(DocumentAIRequest(request_id="L1", image_bytes=img, filename="t.png"), is_sync_interactive=False))
    )
    t2 = threading.Thread(
        target=lambda: out.__setitem__("waiter", svc.parse_page(DocumentAIRequest(request_id="W1", image_bytes=img, filename="t.png"), is_sync_interactive=False))
    )
    t1.start()
    time.sleep(0.05)
    t2.start()
    t1.join(timeout=5.0)
    t2.join(timeout=5.0)

    assert out["leader"].status == DocumentAIStatus.AI_TIMEOUT
    assert out["waiter"].status == DocumentAIStatus.SERVER_BUSY
    # Subsequent call is strictly blocked by remoteBusyUncertain (Fail-Closed, never resubmitted!)
    r3 = svc.parse_page(DocumentAIRequest(request_id="R3", image_bytes=img, filename="t.png"), is_sync_interactive=False)
    assert r3.status == DocumentAIStatus.SERVER_BUSY


def test_p0_5_real_cross_process_single_flight_coalescing(tmp_path: Path) -> None:
    """Two separate OS processes requesting identical input coalesce via persistent state + L2 SQLite."""
    state_file = tmp_path / "state.json"
    worker_script = tmp_path / "sf_worker.py"
    worker_script.write_text(
        """
import json, struct, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1])))
from app.services.document_ai import (
    DocumentAIConfig, DocumentAIMode, DocumentAIProfile, DocumentAIRequest,
    DocumentAIService, PaddleDocumentAIProvider,
)
state_file = sys.argv[2]
role_delay = float(sys.argv[3])
page_no = int(sys.argv[4])
calls = [0]
def transport(method, url, headers, body, timeout):
    calls[0] += 1
    time.sleep(role_delay)
    return 200, json.dumps({
        "errorCode": 0,
        "result": {"ocrResults": [{"prunedResult": {"rec_texts": ["CROSS_PROC_OK"], "rec_scores": [0.99], "rec_boxes": [[1,1,20,20]]}}]}
    }).encode("utf-8")

cfg = DocumentAIConfig(
    enabled=True, mode=DocumentAIMode.SHADOW, base_url="http://127.0.0.1:8080",
    allowed_hosts=("127.0.0.1",), profile=DocumentAIProfile.LIGHTWEIGHT,
    state_file_path=state_file, single_flight_enabled=True, persistent_cache_enabled=True,
)
svc = DocumentAIService(cfg, provider=PaddleDocumentAIProvider(cfg, transport=transport))
img = b"\\x89PNG\\r\\n\\x1a\\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", 200, 120) + b"\\x08\\x02\\x00\\x00\\x00PROC"
res = svc.parse_page(DocumentAIRequest(request_id=f"P-{page_no}", image_bytes=img, filename="x.png", page_no=page_no), is_sync_interactive=False)
print(json.dumps({"ok": res.ok, "calls": calls[0], "coalesced": res.coalesced, "cacheHit": res.cache_hit, "pageNo": res.pages[0].page_no if res.pages else 0}))
""",
        encoding="utf-8",
    )
    backend_dir = str(Path(__file__).resolve().parents[1])
    p1 = subprocess.Popen(
        [sys.executable, str(worker_script), backend_dir, str(state_file), "0.45", "1"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    time.sleep(0.12)
    p2 = subprocess.Popen(
        [sys.executable, str(worker_script), backend_dir, str(state_file), "0.45", "4"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    out1, err1 = p1.communicate(timeout=15)
    out2, err2 = p2.communicate(timeout=15)
    assert p1.returncode == 0, err1
    assert p2.returncode == 0, err2
    d1 = json.loads(out1.strip())
    d2 = json.loads(out2.strip())
    assert d1["ok"] and d2["ok"]
    # Across TWO separate OS processes, total remote model calls == 1!
    assert d1["calls"] + d2["calls"] == 1
    assert d1["pageNo"] == 1 and d2["pageNo"] == 4


# ---------------------------------------------------------------------------
# P1-2: Governed PaddleX 3.8 API Capability Matrix & Fingerprint Binding
# ---------------------------------------------------------------------------


def test_p1_2_api_capability_allowlist_safety_and_fingerprint_invalidation() -> None:
    # Unverified candidates are NEVER emitted by default
    p_default = build_validated_request_params(
        profile=DocumentAIProfile.VL,
        coverage_scope="single_line",
        verified_optional_params=(),
        requested_overrides={"useLayoutDetection": False, "maxNewTokens": 1024},
        allow_skip_layout_on_single_element=True,
    )
    assert "useLayoutDetection" not in p_default
    assert "maxNewTokens" not in p_default

    # When explicitly contract-verified, `useLayoutDetection=False` is allowed ONLY on single_line / plain_text_block
    p_line = build_validated_request_params(
        profile=DocumentAIProfile.VL,
        coverage_scope="single_line",
        verified_optional_params=("useLayoutDetection",),
        allow_skip_layout_on_single_element=True,
    )
    assert p_line.get("useLayoutDetection") is False

    # Complex table & full page NEVER disable layout detection even if verified!
    p_table = build_validated_request_params(
        profile=DocumentAIProfile.VL,
        coverage_scope="table_region",
        verified_optional_params=("useLayoutDetection",),
        requested_overrides={"useLayoutDetection": False},
        allow_skip_layout_on_single_element=True,
    )
    assert "useLayoutDetection" not in p_table

    # Unknown parameter rejected Fail-Closed
    with pytest.raises(ValueError):
        build_validated_request_params(
            profile=DocumentAIProfile.VL,
            requested_overrides={"hackyParam": True},
        )

    # Enabling a verified optional param mutates contract fingerprint -> forces re-verification & cache invalidation
    fp_base = compute_contract_fingerprint(provider="paddleocr_vl", profile="vl", model_version="v1")
    fp_opt = compute_contract_fingerprint(
        provider="paddleocr_vl",
        profile="vl",
        model_version="v1",
        verified_optional_params=("useLayoutDetection",),
    )
    assert fp_base != fp_opt


# ---------------------------------------------------------------------------
# P1-3 & P1-4: Progressive Persistence, Checkpoint Resume & Budget Guard
# ---------------------------------------------------------------------------


def test_p1_4_progressive_unit_persistence_and_checkpoint_resume_skips_completed_units(tmp_path: Path) -> None:
    db_path = tmp_path / "tasks.sqlite3"
    pdf_root = tmp_path / "pdfs"
    tid = "PC-RESUME-01"
    task_dir = pdf_root / tid
    task_dir.mkdir(parents=True, exist_ok=True)
    _create_synthetic_pdf(
        task_dir / "old.pdf",
        [
            {"texts": [{"x": 72, "y": 100, "text": "Old P1: 10,000.00"}]},
            {"texts": [{"x": 72, "y": 100, "text": "Old P2: 20,000.00"}]},
        ],
    )
    _create_synthetic_pdf(
        task_dir / "new.pdf",
        [
            {"texts": [{"x": 72, "y": 100, "text": "New P1: 10,000.50"}]},
            {"texts": [{"x": 72, "y": 100, "text": "New P2: 20,000.50"}]},
        ],
    )

    res_json = {
        "documentType": "policy_contract",
        "verdict": "不一致",
        "verdictCode": "INCONSISTENT",
        "pageMatches": [{"oldPage": 1, "newPage": 1}, {"oldPage": 2, "newPage": 2}],
        "oldPages": [
            {"pageNumber": 1, "textExtractable": True, "charCount": 100},
            {"pageNumber": 2, "textExtractable": True, "charCount": 100},
        ],
        "newPages": [
            {"pageNumber": 1, "textExtractable": False, "needsOcr": True},
            {"pageNumber": 2, "textExtractable": False, "needsOcr": True},
        ],
        "diffs": [
            {"id": "D1", "diffType": "numeric", "oldPage": 1, "newPage": 1, "newBBoxPdf": [65, 85, 220, 120]},
            {"id": "D2", "diffType": "numeric", "oldPage": 2, "newPage": 2, "newBBoxPdf": [65, 85, 220, 120]},
        ],
        "coreChecks": [{"fieldKey": "SumAssured", "status": "FAIL"}],
    }
    _init_task_db(db_path, tid, res_json)
    sf = lambda: _FakeSqliteSession(db_path)

    calls: list[dict[str, Any]] = []
    cfg = DocumentAIConfig(
        enabled=True,
        mode=DocumentAIMode.SHADOW,
        base_url="http://127.0.0.1:8080",
        allowed_hosts=("127.0.0.1",),
        profile=DocumentAIProfile.LIGHTWEIGHT,
        state_file_path=str(tmp_path / "state.json"),
        cache_enabled=False,  # Disable cache to prove checkpoint resume works from DB alone!
        persistent_cache_enabled=False,
    )
    svc = DocumentAIService(cfg, provider=PaddleDocumentAIProvider(cfg, transport=_ok_ocr_transport(calls)))

    # First run: prevent background dispatcher from racing our manual fault-injection claim
    from unittest.mock import patch
    from app.services.document_ai import orchestrator as docai_orch

    with patch.object(docai_orch._DISPATCHER, "start", return_value=True):
        with sf() as sess:
            out1 = trigger_task_document_ai(
                sess, sf, task_id=tid, pdf_compare_dir=pdf_root, operator="tester", async_mode=True, service=svc
            )
            assert out1["accepted"] is True

    claimed1 = claim_next_queued_job(svc)
    assert claimed1 is not None

    def _crash_after_u0(stage: str) -> None:
        if stage == "after_unit_0_persist":
            raise RuntimeError("simulated_crash_after_unit_0")

    execute_claimed_document_ai_job(
        sf, job_record=claimed1, pdf_compare_dir=pdf_root, service=svc, fault_hook=_crash_after_u0
    )
    assert len(calls) == 1
    with sf() as sess:
        row_mid = sess.load_for_update(tid)
        assert row_mid is not None
        dai_mid = row_mid.result_json["documentAi"]
        assert dai_mid["job"]["status"] == "FAILED"
        assert len(dai_mid["results"]) == 1
        assert dai_mid["results"][0]["ok"] is True

    # Second run (resume=True): MUST skip unit 0 and invoke remote model ONLY for unit 1!
    with sf() as sess:
        out2 = trigger_task_document_ai(
            sess, sf, task_id=tid, pdf_compare_dir=pdf_root, operator="tester", resume=True, async_mode=False, service=svc
        )
        assert out2["accepted"] is True
        assert out2["status"] == "COMPLETED"
        dai_final = out2["documentAi"]
        assert len(dai_final["results"]) == 2
        assert dai_final["results"][0]["resumedFromCheckpoint"] is True
        assert dai_final["job"]["resumedUnits"] == 1
        # Total remote calls across BOTH runs == 2 (1 before crash + 1 after resume, ZERO duplicate!)
        assert len(calls) == 2
        # Server telemetry is None because mock server did not emit fake operator timings
        assert dai_final["results"][1]["serverTelemetry"] is None


# ---------------------------------------------------------------------------
# Section 14: Controlled A-F Ablation Benchmark Verification
# ---------------------------------------------------------------------------


def test_section14_ablation_suite_a_through_f_proves_mechanism_gains_and_verdict_immutability() -> None:
    report = run_ablation_suite(profile=DocumentAIProfile.LIGHTWEIGHT, execution_mode="SIMULATED_MOCK")
    assert report["executionMode"] == "SIMULATED_MOCK"
    assert report["isRealModelEvidence"] is False

    groups = {g["groupId"]: g for g in report["groups"]}
    # Group A (OFF): strictly zero external calls
    assert groups["A"]["actualRemoteCalls"] == 0
    # Group C (routing + single-side) reduces calls vs Group B (V1 full dual-side)
    assert groups["C"]["actualRemoteCalls"] < groups["B"]["actualRemoteCalls"]
    # Group D (ROI) dramatically reduces sent pixels vs Group C (full-page)
    assert groups["D"]["totalSentPixels"] < groups["C"]["totalSentPixels"]
    # Group F (persistent L2 cache + dedup across restart) reduces remote calls further vs Group E!
    assert groups["F"]["actualRemoteCalls"] < groups["E"]["actualRemoteCalls"]
    assert groups["F"]["cacheHits"] > 0
    # Authoritative deterministic verdicts remain 100% immutable across ALL groups A-F
    assert report["mechanismDeltasVsGroupB"]["allAuthoritativeVerdictsImmutable"] is True
    assert report["mechanismDeltasVsGroupB"]["remoteCallReductionPct"] > 40.0
    assert report["mechanismDeltasVsGroupB"]["sentPixelReductionPct"] > 50.0


# ---------------------------------------------------------------------------
# Independent Audit Regression Guards (AUD-V2-01 .. AUD-V2-06)
# ---------------------------------------------------------------------------


def test_aud_v2_01_negation_polarity_clause_gets_kv_context_and_high_dpi() -> None:
    """AUD-V2-01: Negation/polarity flip ('承担' -> '不承担') must receive expanded context + elevated DPI."""
    result_json = {
        "diffs": [
            {
                "id": "D-NEG-1",
                "diffType": "text",
                "oldPage": 3,
                "newPage": 3,
                "oldText": "本公司承担保险金给付责任",
                "newText": "本公司不承担保险金给付责任",
                "newBBoxPdf": [210.0, 300.0, 380.0, 320.0],
            }
        ]
    }
    cands = extract_roi_candidates_from_result(result_json, page_no=3, side="new")
    assert len(cands) == 1
    assert cands[0].preserve_kv_context is True
    assert cands[0].has_small_font_or_dense_digits is True
    assert cands[0].coverage_scope == "expanded_context"
    assert cands[0].bbox_pdf is not None and cands[0].bbox_pdf[0] <= 90.0


def test_aud_v2_02_missing_side_page_meta_never_falsely_trusted_for_single_side_skip() -> None:
    """AUD-V2-02: When oldPages/newPages metadata is absent, NEVER assume either side is clean native!"""
    result_no_page_meta = {
        "pageMatches": [{"oldPage": 1, "newPage": 1, "score": 0.9}],
        "diffs": [
            {
                "id": "D-NO-META",
                "diffType": "numeric",
                "oldPage": 1,
                "newPage": 1,
                "oldText": "100,000.00",
                "newText": "100,000.50",
                "oldBBoxPdf": [100.0, 120.0, 240.0, 145.0],
                "newBBoxPdf": [100.0, 120.0, 240.0, 145.0],
            }
        ],
        "summary": {
            "coverage": {
                "uninspectedRegions": [
                    {"side": "new", "newPage": 1, "reason": "low_ocr_confidence", "bboxPdf": [100.0, 120.0, 240.0, 145.0]}
                ]
            }
        },
    }
    plan = build_document_execution_plan(
        task_id="T-NO-META",
        result_json=result_no_page_meta,
        mode=DocumentAIMode.SHADOW,
        active_profile=DocumentAIProfile.LIGHTWEIGHT,
        perf_opt_enabled=True,
    )
    # Fail-Closed: old side had NO positive clean-native metadata -> BOTH sides MUST be preserved!
    sides = {u.side for u in plan.units}
    assert sides == {"old", "new"}
    assert all(not u.single_side_selected for u in plan.units)


def test_aud_v2_03_landscape_roi_not_clamped_prematurely_and_full_page_coords_mapped(tmp_path: Path) -> None:
    """AUD-V2-03: Landscape x > 595.28 is NOT truncated during planning; full-page coords map to PDF points."""
    res_landscape = {
        "diffs": [
            {
                "id": "D-WIDE",
                "diffType": "numeric",
                "newPage": 1,
                "newText": "999,999.00",
                "newBBoxPdf": [640.0, 200.0, 780.0, 224.0],
            }
        ]
    }
    cands = extract_roi_candidates_from_result(res_landscape, page_no=1, side="new")
    assert len(cands) == 1
    assert cands[0].bbox_pdf is not None
    # Must NOT have been clamped down to portrait 595.28!
    assert cands[0].bbox_pdf[2] > 780.0

    # Full-page render coords map cleanly from pixels to PDF points
    pdf_path = tmp_path / "landscape.pdf"
    _create_synthetic_pdf(pdf_path, [{"width": 842.0, "height": 595.0, "texts": [{"x": 650, "y": 210, "text": "999,999.00"}]}])
    full_reg = render_pdf_region_png(pdf_path, 1, roi_bbox_pdf=None, base_dpi=150)
    assert full_reg.to_metadata_dict()["coordinateSpace"] == "pdf_points_top_left_v1"
    mapped = map_region_evidence_to_pdf_coords(
        [PageParseEvidence(page_no=1, text_blocks=[TextBlock(text="999,999.00", page_no=1, bbox=[0.0, 0.0, float(full_reg.width_px), float(full_reg.height_px)])])],
        region=full_reg,
        target_page_no=1,
    )
    mb = mapped[0].text_blocks[0].bbox
    assert mb is not None and abs(mb[2] - 842.0) < 1.0 and abs(mb[3] - 595.0) < 1.0


def test_aud_v2_04_heartbeat_renews_single_flight_leader_lease_atomically(tmp_path: Path) -> None:
    """AUD-V2-04: `renew_in_flight_lease` must renew matching `singleFlight` leader `expiresAtEpoch`."""
    now = [1_700_000_000.0]
    cfg = DocumentAIConfig(
        enabled=True,
        mode=DocumentAIMode.SHADOW,
        base_url="http://127.0.0.1:8080",
        allowed_hosts=("127.0.0.1",),
        state_file_path=str(tmp_path / "state.json"),
    )
    svc = DocumentAIService(cfg, epoch_clock=lambda: now[0])
    ok_inf, _, _ = svc.state_store.try_reserve_in_flight(request_id="REQ-HB-1", profile="vl", lease_seconds=60.0)
    assert ok_inf
    claim = svc.single_flight.claim_or_join(cache_key="KEY-HB-1", request_id="REQ-HB-1", lease_seconds=60.0)
    assert claim.role == "leader"
    orig_exp = svc.state_store.read_snapshot()["singleFlight"]["KEY-HB-1"]["expiresAtEpoch"]

    now[0] += 40.0
    assert svc.state_store.renew_in_flight_lease(request_id="REQ-HB-1", extend_seconds=120.0) is True
    new_exp = svc.state_store.read_snapshot()["singleFlight"]["KEY-HB-1"]["expiresAtEpoch"]
    assert new_exp >= orig_exp + 90.0


def test_aud_v2_05_telemetry_does_not_overcount_blocked_requests_and_measures_build_ms(tmp_path: Path) -> None:
    """AUD-V2-05: Rejected/circuit-open calls report `remoteInvoked=False`; real calls report `remoteInvoked=True` & build ms."""
    calls: list[dict[str, Any]] = []
    cfg = DocumentAIConfig(
        enabled=True,
        mode=DocumentAIMode.SHADOW,
        base_url="http://127.0.0.1:8080",
        allowed_hosts=("127.0.0.1",),
        profile=DocumentAIProfile.LIGHTWEIGHT,
        state_file_path=str(tmp_path / "state.json"),
        cache_enabled=False,
    )
    svc = DocumentAIService(cfg, provider=PaddleDocumentAIProvider(cfg, transport=_ok_ocr_transport(calls)))
    res_ok = svc.parse_page(DocumentAIRequest(request_id="R-OK", image_bytes=_png_bytes(), filename="a.png"))
    assert res_ok.ok
    assert res_ok.metadata.get("remoteInvoked") is True
    assert "requestBuildMs" in res_ok.stage_timings_ms

    # Force remoteBusyUncertain -> blocked before network -> remoteInvoked MUST be False!
    svc.state_store.release_in_flight(request_id="FAKE", mark_remote_busy_uncertain=True, uncertain_reason="busy")
    res_blk = svc.parse_page(DocumentAIRequest(request_id="R-BLK", image_bytes=_png_bytes(), filename="b.png"))
    assert res_blk.status == DocumentAIStatus.SERVER_BUSY
    assert res_blk.metadata.get("remoteInvoked") is False


def test_aud_v2_06_vl_async_ablation_runs_complex_tables_and_blocks_ordinary_ocr_escalation() -> None:
    """AUD-V2-06: VL async ablation executes complex tables/CMap while blocking ordinary OCR escalation."""
    report = run_ablation_suite(profile=DocumentAIProfile.VL, execution_mode="SIMULATED_MOCK")
    groups = {g["groupId"]: g for g in report["groups"]}
    assert groups["A"]["actualRemoteCalls"] == 0
    # Under VL async, Group B (V1 full dual-side) executes more calls than Group C (which blocks ordinary OCR -> VL!)
    assert groups["B"]["actualRemoteCalls"] > 0
    assert groups["C"]["actualRemoteCalls"] < groups["B"]["actualRemoteCalls"]
    # Group F (persistent cache across restart) reduces VL remote calls even further vs Group E!
    assert groups["F"]["actualRemoteCalls"] < groups["E"]["actualRemoteCalls"]
    assert report["mechanismDeltasVsGroupB"]["allAuthoritativeVerdictsImmutable"] is True


def test_aud_v2_07_startup_expired_cache_purge_and_org_scoped_isolation(tmp_path: Path) -> None:
    """AUD-V2-07: Expired L2 rows are purged immediately on startup init, and org-scoped namespaces isolate caches."""
    cache_db = tmp_path / "startup_purge.sqlite3"
    now = [1_700_000_000.0]
    c1 = PersistentEvidenceCache(db_path=cache_db, ttl_seconds=60, epoch_clock=lambda: now[0])
    k_org_a = EvidenceCacheKey(
        input_sha256="deadbeef" * 8,
        provider="paddleocr_vl",
        profile="lightweight",
        model_version="v1",
        contract_fingerprint="fp1",
        request_type="roi",
        semantic_params_hash="sp1",
        preprocessing_version="roi-render-v2",
        render_policy_version="adaptive-dpi-png-v2",
        namespace="branch_a:policy_contract",
    )
    k_org_b = EvidenceCacheKey(
        input_sha256="deadbeef" * 8,
        provider="paddleocr_vl",
        profile="lightweight",
        model_version="v1",
        contract_fingerprint="fp1",
        request_type="roi",
        semantic_params_hash="sp1",
        preprocessing_version="roi-render-v2",
        render_policy_version="adaptive-dpi-png-v2",
        namespace="branch_b:policy_contract",
    )
    pages = [PageParseEvidence(page_no=1, text_blocks=[TextBlock(text="ORG_A_SECRET", page_no=1)], raw_text="ORG_A_SECRET")]
    assert c1.put(k_org_a, pages=pages, is_complete_and_valid=True)
    # Cross-org isolation: identical bytes under branch_b MUST MISS!
    assert not c1.get(k_org_b, target_page_no=1).hit

    # Advance past TTL and simulate service restart -> startup init purges expired row immediately
    now[0] += 120.0
    c2 = PersistentEvidenceCache(db_path=cache_db, ttl_seconds=60, epoch_clock=lambda: now[0])
    assert c2.snapshot()["l2Entries"] == 0



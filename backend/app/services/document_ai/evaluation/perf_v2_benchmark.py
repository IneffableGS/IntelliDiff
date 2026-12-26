"""Controlled A-F Performance & Accuracy Ablation Benchmark Runner for Document AI V2.

Strictly separates provenance:
  - `SIMULATED_MOCK`: Controlled HTTP mock / synthetic PDFs for mechanism verification only.
  - `RECORDED_REPLAY`: Replayed real recorded payloads from authorized intranet runs.
  - `REAL_INTRANET_MODEL`: Live real intranet Paddle server (never faked locally!).

Groups (aligned with Section 14):
  - Group A: Deterministic full engine, Document AI OFF (safety & baseline latency).
  - Group B: Pre-V2 `main` strategy (difficult pages, full-page 150 DPI, dual-side, L1-only).
  - Group C: Precision L0-L5 routing + real page alignment + single-side selection (full-page).
  - Group D: Group C + ROI local cropping, adaptive margins, inverse coord mapping & cost decision.
  - Group E: Group D + adaptive resolution & cost budget governance.
  - Group F: Group E + L1/L2 persistent cache, cross-task Single-Flight & checkpoint resume.
"""

from __future__ import annotations

import copy
import hashlib
import json
import sqlite3
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.services.document_ai.config import DocumentAIConfig
from app.services.document_ai.orchestrator import (
    claim_next_queued_job,
    execute_claimed_document_ai_job,
    trigger_task_document_ai,
)
from app.services.document_ai.paddle_client import PaddleDocumentAIProvider
from app.services.document_ai.protocol import DocumentAIMode, DocumentAIProfile
from app.services.document_ai.security import probe_image_dimensions
from app.services.document_ai.service import DocumentAIService

GROUPS: tuple[dict[str, str], ...] = (
    {"id": "A", "name": "Deterministic Only (Document AI OFF)", "description": "现有确定性完整引擎，Document AI OFF（零外部调用安全基线）"},
    {"id": "B", "name": "Pre-V2 Main Baseline", "description": "改造前 main 策略（困难页、整页 150 DPI、双侧调用、仅进程内缓存）"},
    {"id": "C", "name": "L0-L5 Routing + Page Alignment + Single-Side", "description": "精准多级路由 + 真实页面匹配 + 左右侧单/双侧按需选择"},
    {"id": "D", "name": "C + ROI Local Recognition & Cost Decision", "description": "C 组 + ROI 局部裁剪、上下文扩展、坐标反映射及整页/ROI 成本决策"},
    {"id": "E", "name": "D + Adaptive Resolution & Budget Guard", "description": "D 组 + 内容感知自适应 DPI 与成本预算治理"},
    {"id": "F", "name": "E + Persistent Cache + Single-Flight + Checkpoint", "description": "E 组 + L1/L2 持久化内容寻址缓存、跨任务在途合并及断点续跑"},
)


class _BenchTaskRow:
    def __init__(self, task_id: str, status: str, result_json: dict[str, Any], updated_at: datetime) -> None:
        self.id = task_id
        self.status = status
        self.result_json = result_json
        self.updated_at = updated_at


class _BenchSqliteSession:
    def __init__(self, db_path: Path) -> None:
        self._conn = sqlite3.connect(str(db_path), timeout=10.0)
        self._loaded: dict[str, _BenchTaskRow] = {}

    def __enter__(self) -> "_BenchSqliteSession":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if exc_type is not None:
            self.rollback()
        self._conn.close()

    def load_for_update(self, task_id: str) -> _BenchTaskRow | None:
        row = self._conn.execute(
            "SELECT id, status, result_json, updated_at FROM pdf_compare_tasks WHERE id = ?",
            (task_id,),
        ).fetchone()
        if row is None:
            return None
        obj = _BenchTaskRow(row[0], row[1], json.loads(row[2]), datetime.fromisoformat(row[3]))
        self._loaded[task_id] = obj
        return obj

    def get(self, _model_cls: Any, task_id: str) -> _BenchTaskRow | None:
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


def _create_synthetic_pdf(path: Path, page_specs: list[dict[str, Any]]) -> None:
    """Create real multi-page PyMuPDF PDFs covering text, amounts, tables, rotation & scans."""
    import pymupdf

    doc = pymupdf.open()
    try:
        for spec in page_specs:
            w = float(spec.get("width", 595.0))
            h = float(spec.get("height", 842.0))
            page = doc.new_page(width=w, height=h)
            for item in spec.get("texts") or []:
                x, y, txt = float(item["x"]), float(item["y"]), str(item["text"])
                page.insert_text((x, y), txt, fontsize=float(item.get("size", 11)))
            for rect_spec in spec.get("rects") or []:
                r = pymupdf.Rect(*rect_spec)
                page.draw_rect(r, color=(0.2, 0.2, 0.2), width=0.8)
            rot = int(spec.get("rotation", 0))
            if rot in {90, 180, 270}:
                page.set_rotation(rot)
        doc.save(str(path))
    finally:
        doc.close()


def build_synthetic_benchmark_corpus(work_dir: Path) -> list[dict[str, Any]]:
    """Build deterministic multi-scenario corpus covering key Section 14 scenarios."""
    corpus: list[dict[str, Any]] = []

    # Scenario 1: Clean native healthy PDF (zero difficult pages)
    s1_dir = work_dir / "TASK-CLEAN-NATIVE"
    s1_dir.mkdir(parents=True, exist_ok=True)
    p_clean = [{"texts": [{"x": 72, "y": 100, "text": "PolicyNo: 8808128326495588 SumAssured: 100,000.00 RMB"}]}]
    _create_synthetic_pdf(s1_dir / "old.pdf", p_clean)
    _create_synthetic_pdf(s1_dir / "new.pdf", p_clean)
    corpus.append(
        {
            "scenarioId": "clean_native_pdf",
            "taskId": "TASK-CLEAN-NATIVE",
            "resultJson": {
                "documentType": "policy_contract",
                "verdict": "一致",
                "verdictCode": "CONSISTENT",
                "pageMatches": [{"oldPage": 1, "newPage": 1, "score": 1.0}],
                "pages": [{"pageNumber": 1, "textExtractable": True, "charCount": 80, "text": "PolicyNo 8808128326495588"}],
                "diffs": [],
                "coreChecks": [{"fieldKey": "SumAssured", "status": "PASS", "page": 1}],
                "summary": {"coverage": {"uninspectedRegions": []}},
            },
        }
    )

    # Scenario 2: Single-side scanned/low-OCR numeric amount & decimal diff (old is clean native, new is scanned!)
    s2_dir = work_dir / "TASK-SINGLE-SIDE-NUMERIC"
    s2_dir.mkdir(parents=True, exist_ok=True)
    _create_synthetic_pdf(
        s2_dir / "old.pdf",
        [{"texts": [{"x": 72, "y": 140, "text": "SumAssured: 100,000.00 RMB WaitingPeriod: 90 days"}]}],
    )
    _create_synthetic_pdf(
        s2_dir / "new.pdf",
        [{"texts": [{"x": 72, "y": 140, "text": "SumAssured: 100,000.50 RMB WaitingPeriod: 180 days"}]}],
    )
    corpus.append(
        {
            "scenarioId": "single_side_numeric_decimal_roi",
            "taskId": "TASK-SINGLE-SIDE-NUMERIC",
            "resultJson": {
                "documentType": "policy_contract",
                "verdict": "不一致",
                "verdictCode": "INCONSISTENT",
                "pageMatches": [{"oldPage": 1, "newPage": 1, "score": 0.92}],
                "oldPages": [{"pageNumber": 1, "textExtractable": True, "charCount": 120, "text": "SumAssured: 100,000.00"}],
                "newPages": [
                    {
                        "pageNumber": 1,
                        "textExtractable": False,
                        "needsOcr": True,
                        "ocrBlocks": [{"text": "100,000.50", "confidence": 0.71, "bbox": [160, 125, 280, 152]}],
                    }
                ],
                "diffs": [
                    {
                        "id": "D-NUM-1",
                        "diffType": "numeric",
                        "oldPage": 1,
                        "newPage": 1,
                        "oldText": "100,000.00",
                        "newText": "100,000.50",
                        "oldBBoxPdf": [160, 125, 280, 152],
                        "newBBoxPdf": [160, 125, 280, 152],
                        "evidence": {"hasOcrSource": True, "ocrConfidence": 0.71},
                    }
                ],
                "coreChecks": [{"fieldKey": "SumAssured", "status": "FAIL", "oldPage": 1, "newPage": 1, "newBBoxPdf": [160, 125, 280, 152]}],
                "summary": {"coverage": {"uninspectedRegions": []}},
            },
        }
    )

    # Scenario 3: Page insertion/shift alignment (old P1 -> new P2, new P1 inserted cover) + rotated page
    s3_dir = work_dir / "TASK-SHIFTED-ROTATED"
    s3_dir.mkdir(parents=True, exist_ok=True)
    _create_synthetic_pdf(
        s3_dir / "old.pdf",
        [{"texts": [{"x": 80, "y": 200, "text": "Rate: -5.2% Premium: 12,500 RMB"}], "rotation": 90}],
    )
    _create_synthetic_pdf(
        s3_dir / "new.pdf",
        [
            {"texts": [{"x": 72, "y": 100, "text": "Inserted Cover Page"}]},
            {"texts": [{"x": 80, "y": 200, "text": "Rate: +5.2% Premium: 12,500 RMB"}], "rotation": 90},
        ],
    )
    corpus.append(
        {
            "scenarioId": "shifted_reordered_rotated_percent",
            "taskId": "TASK-SHIFTED-ROTATED",
            "resultJson": {
                "documentType": "policy_contract",
                "verdict": "需复核",
                "verdictCode": "NEEDS_REVIEW",
                "pageMatches": [
                    {"oldPage": None, "newPage": 1, "score": 0.0},
                    {"oldPage": 1, "newPage": 2, "score": 0.88},
                ],
                "oldPages": [{"pageNumber": 1, "textExtractable": False, "needsOcr": True, "ocrBlocks": [{"text": "-5.2%", "confidence": 0.68, "bbox": [75, 185, 220, 215]}]}],
                "newPages": [
                    {"pageNumber": 1, "textExtractable": True, "charCount": 40, "text": "Inserted Cover"},
                    {"pageNumber": 2, "textExtractable": False, "needsOcr": True, "ocrBlocks": [{"text": "+5.2%", "confidence": 0.69, "bbox": [75, 185, 220, 215]}]},
                ],
                "diffs": [
                    {
                        "id": "D-PCT-1",
                        "diffType": "numeric",
                        "oldPage": 1,
                        "newPage": 2,
                        "oldText": "-5.2%",
                        "newText": "+5.2%",
                        "oldBBoxPdf": [75, 185, 220, 215],
                        "newBBoxPdf": [75, 185, 220, 215],
                        "evidence": {"hasOcrSource": True, "ocrConfidence": 0.68},
                    }
                ],
                "coreChecks": [],
                "summary": {"coverage": {"uninspectedRegions": []}},
            },
        }
    )

    # Scenario 4: Cross-page continuation / complex table (must escalate safely to full page, NOT truncate!)
    s4_dir = work_dir / "TASK-COMPLEX-TABLE"
    s4_dir.mkdir(parents=True, exist_ok=True)
    tbl_page = [
        {
            "texts": [
                {"x": 60, "y": 100, "text": "CashValue Table Year 1: 1,200 | Year 2: 2,850"},
                {"x": 60, "y": 130, "text": "Year 3: 4,900 | Year 4: 7,120"},
            ],
            "rects": [(50, 85, 520, 220)],
        }
    ]
    _create_synthetic_pdf(s4_dir / "old.pdf", tbl_page)
    _create_synthetic_pdf(s4_dir / "new.pdf", tbl_page)
    corpus.append(
        {
            "scenarioId": "cross_page_complex_table",
            "taskId": "TASK-COMPLEX-TABLE",
            "resultJson": {
                "documentType": "product_manual",
                "verdict": "需复核",
                "verdictCode": "NEEDS_REVIEW",
                "pageMatches": [{"oldPage": 1, "newPage": 1, "score": 0.99}],
                "pages": [
                    {
                        "pageNumber": 1,
                        "textExtractable": True,
                        "crossPageTableContinuation": True,
                        "tables": [{"bbox": [50, 85, 520, 220], "hasMergedCells": True, "boundaryUncertain": True}],
                    }
                ],
                "diffs": [
                    {
                        "id": "D-TBL-1",
                        "diffType": "table_data",
                        "oldPage": 1,
                        "newPage": 1,
                        "oldBBoxPdf": [50, 85, 520, 220],
                        "newBBoxPdf": [50, 85, 520, 220],
                        "crossPageContinuation": True,
                    }
                ],
                "coreChecks": [],
                "summary": {"coverage": {"uninspectedRegions": []}},
            },
        }
    )

    # Scenario 5: Repeated identical scanned region across Task 5A and Task 5B (tests L2 persistent cache + dedup!)
    s5_dir = work_dir / "TASK-REPEAT-A"
    s5_dir.mkdir(parents=True, exist_ok=True)
    dup_page = [{"texts": [{"x": 72, "y": 300, "text": "CMap Garbled Clause Region 88001"}]}]
    _create_synthetic_pdf(s5_dir / "old.pdf", dup_page)
    _create_synthetic_pdf(s5_dir / "new.pdf", dup_page)
    s5b_dir = work_dir / "TASK-REPEAT-B"
    s5b_dir.mkdir(parents=True, exist_ok=True)
    _create_synthetic_pdf(s5b_dir / "old.pdf", dup_page)
    _create_synthetic_pdf(s5b_dir / "new.pdf", dup_page)

    for tid in ("TASK-REPEAT-A", "TASK-REPEAT-B"):
        corpus.append(
            {
                "scenarioId": f"repeat_identical_{tid.lower()}",
                "taskId": tid,
                "resultJson": {
                    "documentType": "policy_contract",
                    "verdict": "需复核",
                    "verdictCode": "NEEDS_REVIEW",
                    "pageMatches": [{"oldPage": 1, "newPage": 1, "score": 1.0}],
                    "pages": [{"pageNumber": 1, "textExtractable": True, "garbledNativeText": False}],
                    "diffs": [
                        {
                            "id": f"D-CMAP-{tid}",
                            "diffType": "font_encoding_cmap",
                            "oldPage": 1,
                            "newPage": 1,
                            "oldBBoxPdf": [65, 285, 320, 320],
                            "newBBoxPdf": [65, 285, 320, 320],
                        }
                    ],
                    "coreChecks": [],
                    "summary": {"coverage": {"uninspectedRegions": []}},
                },
            }
        )

    return corpus


def run_ablation_suite(
    *,
    profile: DocumentAIProfile = DocumentAIProfile.LIGHTWEIGHT,
    execution_mode: str = "SIMULATED_MOCK",
) -> dict[str, Any]:
    """Execute Groups A through F on identical multi-scenario corpus and return honest structured metrics."""
    if execution_mode != "SIMULATED_MOCK":
        raise ValueError(
            f"本地离线运行器仅支持 SIMULATED_MOCK；{execution_mode} 必须通过内网真实环境脚本执行，禁止伪造真实模型数据"
        )

    with tempfile.TemporaryDirectory(prefix="docai_v2_bench_") as tmp_str:
        root = Path(tmp_str)
        pdf_root = root / "pdfs"
        pdf_root.mkdir(parents=True, exist_ok=True)
        corpus = build_synthetic_benchmark_corpus(pdf_root)

        group_reports: list[dict[str, Any]] = []

        for grp in GROUPS:
            gid = grp["id"]
            g_dir = root / f"group_{gid}"
            g_dir.mkdir(parents=True, exist_ok=True)
            db_path = g_dir / "bench.sqlite3"
            conn = sqlite3.connect(str(db_path))
            conn.execute(
                "CREATE TABLE pdf_compare_tasks (id TEXT PRIMARY KEY, status TEXT, result_json TEXT, updated_at TEXT)"
            )
            for item in corpus:
                conn.execute(
                    "INSERT INTO pdf_compare_tasks VALUES (?, ?, ?, ?)",
                    (
                        item["taskId"],
                        "SUCCEEDED",
                        json.dumps(item["resultJson"], ensure_ascii=False),
                        datetime.now(timezone.utc).isoformat(),
                    ),
                )
            conn.commit()
            conn.close()

            remote_calls = 0
            total_sent_pixels = 0
            total_sent_bytes = 0

            def _mock_transport(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
                nonlocal remote_calls, total_sent_pixels, total_sent_bytes
                remote_calls += 1
                payload = json.loads(body.decode("utf-8")) if body else {}
                import base64

                raw_img = base64.b64decode(payload.get("file") or "")
                total_sent_bytes += len(raw_img)
                dims = probe_image_dimensions(raw_img)
                if dims:
                    total_sent_pixels += dims[0] * dims[1]
                if profile == DocumentAIProfile.LIGHTWEIGHT:
                    resp = {
                        "errorCode": 0,
                        "result": {
                            "ocrResults": [
                                {
                                    "prunedResult": {
                                        "rec_texts": ["Mock Verified Content 100,000.00"],
                                        "rec_scores": [0.97],
                                        "rec_boxes": [[10, 10, 200, 34]],
                                    }
                                }
                            ]
                        },
                    }
                else:
                    resp = {
                        "errorCode": 0,
                        "result": {
                            "layoutParsingResults": [
                                {
                                    "markdown": {"text": "| Year | CashValue |\n|---|---|\n| 1 | 1,200 |"},
                                    "prunedResult": {
                                        "parsing_res_list": [
                                            {"block_label": "table", "block_content": "<table><tr><td>1,200</td></tr></table>", "block_bbox": [10, 10, 220, 90], "score": 0.96}
                                        ]
                                    },
                                }
                            ]
                        },
                    }
                return 200, json.dumps(resp).encode("utf-8")

            # Configure each ablation group faithfully
            if gid == "A":
                cfg = DocumentAIConfig(
                    enabled=False,
                    mode=DocumentAIMode.OFF,
                    state_file_path=str(g_dir / "state.json"),
                )
            elif gid == "B":
                # Pre-V2 main baseline: perf_opt_enabled=False, full-page, dual-side, L1-only
                cfg = DocumentAIConfig(
                    enabled=True,
                    mode=DocumentAIMode.SHADOW,
                    base_url="http://127.0.0.1:8080",
                    allowed_hosts=("127.0.0.1",),
                    profile=profile,
                    state_file_path=str(g_dir / "state.json"),
                    perf_opt_enabled=False,
                    roi_enabled=False,
                    adaptive_dpi_enabled=False,
                    persistent_cache_enabled=False,
                    single_flight_enabled=False,
                    cache_enabled=False,  # Cold/process-restart baseline per task
                )
            elif gid == "C":
                # Routing + real alignment + single-side (still full-page, no persistent cache)
                cfg = DocumentAIConfig(
                    enabled=True,
                    mode=DocumentAIMode.SHADOW,
                    base_url="http://127.0.0.1:8080",
                    allowed_hosts=("127.0.0.1",),
                    profile=profile,
                    state_file_path=str(g_dir / "state.json"),
                    perf_opt_enabled=True,
                    roi_enabled=False,
                    adaptive_dpi_enabled=False,
                    persistent_cache_enabled=False,
                    single_flight_enabled=False,
                    cache_enabled=False,
                )
            elif gid == "D":
                # C + ROI local cropping (fixed 150 DPI, no persistent cache)
                cfg = DocumentAIConfig(
                    enabled=True,
                    mode=DocumentAIMode.SHADOW,
                    base_url="http://127.0.0.1:8080",
                    allowed_hosts=("127.0.0.1",),
                    profile=profile,
                    state_file_path=str(g_dir / "state.json"),
                    perf_opt_enabled=True,
                    roi_enabled=True,
                    adaptive_dpi_enabled=False,
                    persistent_cache_enabled=False,
                    single_flight_enabled=False,
                    cache_enabled=False,
                )
            elif gid == "E":
                # D + adaptive DPI & budget guard (no persistent cache)
                cfg = DocumentAIConfig(
                    enabled=True,
                    mode=DocumentAIMode.SHADOW,
                    base_url="http://127.0.0.1:8080",
                    allowed_hosts=("127.0.0.1",),
                    profile=profile,
                    state_file_path=str(g_dir / "state.json"),
                    perf_opt_enabled=True,
                    roi_enabled=True,
                    adaptive_dpi_enabled=True,
                    max_calls_per_task=4,
                    persistent_cache_enabled=False,
                    single_flight_enabled=False,
                    cache_enabled=False,
                )
            else:
                # Group F: Full V2 (ROI + adaptive DPI + L1/L2 persistent cache + Single-Flight + checkpoint)
                cfg = DocumentAIConfig(
                    enabled=True,
                    mode=DocumentAIMode.SHADOW,
                    base_url="http://127.0.0.1:8080",
                    allowed_hosts=("127.0.0.1",),
                    profile=profile,
                    state_file_path=str(g_dir / "state.json"),
                    perf_opt_enabled=True,
                    roi_enabled=True,
                    adaptive_dpi_enabled=True,
                    max_calls_per_task=4,
                    persistent_cache_enabled=True,
                    single_flight_enabled=True,
                    cache_enabled=True,
                )

            svc = DocumentAIService(cfg, provider=PaddleDocumentAIProvider(cfg, transport=_mock_transport))
            sf = lambda _p=db_path: _BenchSqliteSession(_p)

            t0 = time.monotonic()
            verdict_immutable = True
            cache_hits_total = 0
            roi_units_total = 0
            full_page_units_total = 0
            single_side_units_total = 0

            for item in corpus:
                tid = item["taskId"]
                orig_verdict = copy.deepcopy(item["resultJson"]["verdict"])
                orig_diffs = copy.deepcopy(item["resultJson"]["diffs"])
                orig_core = copy.deepcopy(item["resultJson"]["coreChecks"])

                # For Group F, simulate cold restart between TASK-REPEAT-A and TASK-REPEAT-B (fresh service, same L2 DB!)
                if gid == "F" and tid == "TASK-REPEAT-B":
                    svc = DocumentAIService(cfg, provider=PaddleDocumentAIProvider(cfg, transport=_mock_transport))

                # Execute through real async queue path so VL async routing is benchmarked cleanly too (AUD-V2-06)
                from unittest.mock import patch
                from app.services.document_ai import orchestrator as _orch

                with patch.object(_orch._DISPATCHER, "start", return_value=True):
                    with sf() as sess:
                        out = trigger_task_document_ai(
                            sess,
                            sf,
                            task_id=tid,
                            pdf_compare_dir=pdf_root,
                            operator="bench",
                            trigger="manual",
                            side="both",
                            async_mode=True,
                            service=svc,
                        )
                if out.get("accepted"):
                    claimed = claim_next_queued_job(svc)
                    if claimed is not None:
                        execute_claimed_document_ai_job(
                            sf,
                            job_record=claimed,
                            pdf_compare_dir=pdf_root,
                            service=svc,
                        )

                # Verify authoritative deterministic fields remain 100% untouched
                with sf() as sess:
                    row = sess.load_for_update(tid)
                    assert row is not None
                    if (
                        row.result_json.get("verdict") != orig_verdict
                        or row.result_json.get("diffs") != orig_diffs
                        or row.result_json.get("coreChecks") != orig_core
                    ):
                        verdict_immutable = False
                    dai = row.result_json.get("documentAi") or {}
                    tel = (dai.get("telemetry") or {}).get("costAttribution") or {}
                    cache_hits_total += int(tel.get("cacheHits") or 0)
                    roi_units_total += int(tel.get("roiCalls") or 0)
                    full_page_units_total += int(tel.get("fullPageCalls") or 0)
                    single_side_units_total += int(tel.get("singleSideCalls") or 0)

            elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
            group_reports.append(
                {
                    "groupId": gid,
                    "name": grp["name"],
                    "description": grp["description"],
                    "actualRemoteCalls": remote_calls,
                    "cacheHits": cache_hits_total,
                    "roiUnits": roi_units_total,
                    "fullPageUnits": full_page_units_total,
                    "singleSideUnits": single_side_units_total,
                    "totalSentPixels": total_sent_pixels,
                    "totalSentBytes": total_sent_bytes,
                    "mockHarnessWallMs": elapsed_ms,
                    "authoritativeVerdictImmutable": verdict_immutable,
                }
            )

        # Compute honest deltas relative to Group B (Pre-V2 main baseline)
        b_rep = next(r for r in group_reports if r["groupId"] == "B")
        f_rep = next(r for r in group_reports if r["groupId"] == "F")
        b_calls = max(1, b_rep["actualRemoteCalls"])
        b_px = max(1, b_rep["totalSentPixels"])

        return {
            "executionMode": execution_mode,
            "isRealModelEvidence": False,
            "honestyDisclaimer": (
                "本基准在本地受控 HTTP Mock + PyMuPDF 合成语料上运行，仅验证调用次数缩减、ROI 像素缩减、"
                "单侧选择、持久化 L2 缓存复用及确定性裁决不可变性等机制正确性；不代表真实内网 Paddle 推理耗时或准确率。"
            ),
            "profile": profile.value,
            "scenarioCount": len(corpus),
            "scenarios": [c["scenarioId"] for c in corpus],
            "generatedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "groups": group_reports,
            "mechanismDeltasVsGroupB": {
                "groupBRemoteCalls": b_rep["actualRemoteCalls"],
                "groupFRemoteCalls": f_rep["actualRemoteCalls"],
                "remoteCallReductionPct": round((1.0 - f_rep["actualRemoteCalls"] / float(b_calls)) * 100.0, 2),
                "groupBSentPixels": b_rep["totalSentPixels"],
                "groupFSentPixels": f_rep["totalSentPixels"],
                "sentPixelReductionPct": round((1.0 - f_rep["totalSentPixels"] / float(b_px)) * 100.0, 2),
                "groupARemoteCallsZero": next(r for r in group_reports if r["groupId"] == "A")["actualRemoteCalls"] == 0,
                "allAuthoritativeVerdictsImmutable": all(r["authoritativeVerdictImmutable"] for r in group_reports),
            },
        }

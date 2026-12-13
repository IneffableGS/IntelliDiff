"""Track A1 可靠性止血与覆盖度诚实化独立回归套件（engine-v2.0-a1）。"""

from __future__ import annotations

import io
import zipfile

import cv2
from fastapi.testclient import TestClient
import numpy as np
import pymupdf
import pytest
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.main import create_app, create_engine_from_settings
from app.models.audit import AuditLogRow
from app.models.batch import BatchJobFindingRow, BatchJobItemRow, BatchJobRow
from app.models.pdf_compare import PdfCompareTaskRow
from app.services.batch_audit import _map_compare_severity, findings_from_checks
from app.services.batch_verify import build_verification_payload_from_files
from app.services.pdf_compare.engine import _evaluate_verdict, compare_pdf_bytes
from app.services.pdf_compare.semantic import apply_calibrated_confidence, build_summary_reliability_scores
from app.services.pdf_compare.tables import _as_table, collect_table_coverage
from app.services.pdf_compare.text_diff import diff_matched_pages
from app.services.pdf_compare.verdict_contract import (
    is_coverage_complete_for_pass,
    resolve_standard_verdict,
    verdict_rank,
)
from app.services.pdf_compare.visual import _register_with_audit, compare_visual
from app.services.report_export import build_export_html, build_export_markdown, build_export_zip
from app.services.schema_migrate import ensure_schema


def _build_pdf_with_pages(specs: list[dict]) -> bytes:
    doc = pymupdf.open()
    for spec in specs:
        w, h = spec.get("size", (595.0, 842.0))
        page = doc.new_page(width=w, height=h)
        for text, x, y, size in spec.get("texts", []):
            page.insert_text(pymupdf.Point(x, y), text, fontname="helv", fontsize=size)
        for line in spec.get("lines", []):
            x0, y0, x1, y1, width = line
            page.draw_line(pymupdf.Point(x0, y0), pymupdf.Point(x1, y1), color=(0, 0, 0), width=width)
        for rect in spec.get("rects", []):
            r, fill, stroke, width = rect
            page.draw_rect(pymupdf.Rect(*r), fill=fill, color=stroke, width=width)
        for circle in spec.get("circles", []):
            cx, cy, rad, color, fill, width = circle
            page.draw_circle(pymupdf.Point(cx, cy), rad, color=color, fill=fill, width=width)
    raw = doc.tobytes(deflate=True)
    doc.close()
    return raw


# ---------------------------------------------------------------------------
# 1. 非 1:1 页面存在未核验表格时，不得输出 verified 覆盖状态或一致结论
# ---------------------------------------------------------------------------
def test_a1_1_non_one_to_one_table_never_reports_verified_and_blocks_pass() -> None:
    old_pages = [
        {
            "pageNumber": 1,
            "width": 595.0,
            "height": 842.0,
            "textExtractable": True,
            "tables": [
                {
                    "bbox": [50.0, 120.0, 520.0, 300.0],
                    "header": ["Year", "Amount"],
                    "rows": [["1", "10000"], ["2", "20000"]],
                }
            ],
        }
    ]
    new_pages = [
        {"pageNumber": 1, "width": 595.0, "height": 842.0, "textExtractable": True, "tables": []},
        {"pageNumber": 2, "width": 595.0, "height": 842.0, "textExtractable": True, "tables": []},
    ]
    pairs = [
        {
            "relation": "split_candidate",
            "oldPages": [1],
            "newPages": [1, 2],
            "oldPage": 1,
            "newPage": 1,
            "score": 0.62,
            "confident": False,
            "needsReview": True,
            "reason": "split_1_to_2",
        }
    ]
    table_state, uninspected, _notes = collect_table_coverage(old_pages, new_pages, pairs)
    assert table_state == "skipped_by_mode"
    assert table_state != "verified"
    assert len(uninspected) == 1
    assert uninspected[0]["page"] == 1
    assert uninspected[0]["module"] == "tables"
    assert "split_candidate" in uninspected[0]["reason"]


# ---------------------------------------------------------------------------
# 2. 表格 bbox 不得吞掉表尾附注正文（无论是 1:1 还是拆分页），附注修改必须检出
# ---------------------------------------------------------------------------
def test_a1_1_trailing_footnote_stripped_from_table_and_detected_on_split_and_1to1() -> None:
    # 2a) 验证 _as_table 剥离表尾 "注：2. ..." 并收缩 bottom bbox，不覆盖附注区
    rows = [
        ["保单年度", "基本保额", "现金价值"],
        ["1", "100,000", "5,000"],
        ["注：2. 详见《华夏传家宝终身寿险条款》。", None, None],
    ]
    cell_boxes = [
        [[50, 100, 180, 130], [180, 100, 340, 130], [340, 100, 500, 130]],
        [[50, 130, 180, 160], [180, 130, 340, 160], [340, 130, 500, 160]],
        [[50, 160, 500, 210], None, None],
    ]
    tbl = _as_table(rows, [50.0, 100.0, 500.0, 220.0], cell_boxes, "pymupdf-lines")
    assert tbl is not None
    assert len(tbl["rows"]) == 1
    assert tbl["bbox"][3] <= 160.0

    # 2b) 验证 split_candidate 页内即使表格曾覆盖某文本区域，也不再双盲扣除表内/表下正文
    old_pages = [
        {
            "pageNumber": 4,
            "width": 595.0,
            "height": 842.0,
            "rawText": "",
            "tables": [{"bbox": [40.0, 100.0, 550.0, 540.0], "header": ["A", "B"], "rows": [["1", "2"]]}],
            "blocks": [
                {
                    "text": "注：2. 详见《华夏传家宝（瑞众一号版）终身寿险条款》。",
                    "norm": "注2详见华夏传家宝瑞众一号版终身寿险条款",
                    "bbox": [50.0, 490.0, 520.0, 520.0],
                    "clauses": [
                        {
                            "text": "注：2. 详见《华夏传家宝（瑞众一号版）终身寿险条款》。",
                            "norm": "注2详见华夏传家宝瑞众一号版终身寿险条款",
                            "bbox": [50.0, 490.0, 520.0, 520.0],
                        }
                    ],
                }
            ],
        }
    ]
    new_pages = [
        {
            "pageNumber": 6,
            "width": 728.0,
            "height": 516.0,
            "rawText": "",
            "tables": [],
            "blocks": [],
        },
        {
            "pageNumber": 7,
            "width": 728.0,
            "height": 516.0,
            "rawText": "",
            "tables": [{"bbox": [40.0, 40.0, 680.0, 155.0], "header": ["A", "B"], "rows": [["1", "2"]]}],
            "blocks": [
                {
                    "text": "注：2. 详见《瑞众传家宝（瑞众一号版）终身寿险条款》。",
                    "norm": "注2详见瑞众传家宝瑞众一号版终身寿险条款",
                    "bbox": [50.0, 120.0, 650.0, 145.0],
                    "clauses": [
                        {
                            "text": "注：2. 详见《瑞众传家宝（瑞众一号版）终身寿险条款》。",
                            "norm": "注2详见瑞众传家宝瑞众一号版终身寿险条款",
                            "bbox": [50.0, 120.0, 650.0, 145.0],
                        }
                    ],
                }
            ],
        },
    ]
    pairs = [
        {
            "relation": "split_candidate",
            "oldPages": [4],
            "newPages": [6, 7],
            "oldPage": 4,
            "newPage": 6,
            "score": 0.60,
            "confident": False,
            "needsReview": True,
            "reason": "split_test",
        }
    ]
    diffs = diff_matched_pages(old_pages, new_pages, pairs)
    assert any("华夏" in d["oldText"] and "瑞众" in d["newText"] for d in diffs)


# ---------------------------------------------------------------------------
# 3. 跨方向页面（竖版 A4 vs 横版 B5）严禁非等比拉伸与产生虚假视觉差异
# ---------------------------------------------------------------------------
def test_a1_2_cross_orientation_pages_blocked_by_geometry_gate() -> None:
    old_b = _build_pdf_with_pages(
        [{"size": (595.32, 841.92), "texts": [("Same Insurance Clause Body", 72, 120, 12)]}]
    )
    new_b = _build_pdf_with_pages(
        [{"size": (728.50, 515.91), "texts": [("Same Insurance Clause Body", 72, 120, 12)]}]
    )
    old_pages = [{"pageNumber": 1, "width": 595.32, "height": 841.92, "textExtractable": True}]
    new_pages = [{"pageNumber": 1, "width": 728.50, "height": 515.91, "textExtractable": True}]
    pairs = [{"relation": "one_to_one", "oldPage": 1, "newPage": 1, "oldPages": [1], "newPages": [1], "confident": True}]

    v_diffs, v_pages, v_state = compare_visual(old_b, new_b, old_pages, new_pages, pairs, None)
    assert v_diffs == []
    assert v_state == "skipped_by_mode"
    assert v_state != "verified"
    assert len(v_pages) == 1
    assert v_pages[0]["visualStatus"] == "skipped_by_mode"
    assert v_pages[0]["skippedReason"] == "orientation_mismatch"
    assert v_pages[0]["registrationAudit"]["accepted"] is False


# ---------------------------------------------------------------------------
# 4 & 5. ECC 零内点不得被接受；配准失败必须输出诚实降级状态并进入未检区域
# ---------------------------------------------------------------------------
def test_a1_2_ecc_zero_inliers_rejected_and_registration_failure_marks_degraded() -> None:
    # 构造特征极少（低纹理）且全局大幅平移导致 RANSAC 零内点的扫描图像：
    # 即使纯色边界略有偏移可使 ECC 数值收敛，也严禁在 inlierRatio==0 时接受变换。
    left = np.full((320, 240, 3), 255, dtype=np.uint8)
    cv2.rectangle(left, (30, 40), (210, 90), (0, 0, 0), 2)
    right = np.full((320, 240, 3), 255, dtype=np.uint8)
    cv2.rectangle(right, (55, 85), (225, 135), (0, 0, 0), 2)

    aligned, _mat, dx, dy, rot, _sc, audit = _register_with_audit(left, right, policy="conservative")
    assert audit["accepted"] is False
    assert (audit.get("inlierRatio") or 0.0) == 0.0
    assert audit["fallbackReason"] != ""
    assert dx == 0.0 and dy == 0.0 and rot == 0.0
    assert aligned.shape == left.shape

    # 将上面两张纯图转成扫描 PDF，验证端到端视觉模块诚实输出 degraded（绝非 verified）并进入 uninspectedRegions
    def _arr_to_pdf(arr: np.ndarray) -> bytes:
        doc = pymupdf.open()
        p = doc.new_page(width=595, height=842)
        h, w = arr.shape[:2]
        rgb = cv2.cvtColor(arr, cv2.COLOR_BGR2RGB)
        p.insert_image(pymupdf.Rect(0, 0, 595, 842), pixmap=pymupdf.Pixmap(pymupdf.csRGB, w, h, rgb.tobytes(), False))
        b = doc.tobytes()
        doc.close()
        return b

    old_b = _arr_to_pdf(left)
    new_b = _arr_to_pdf(right)
    old_pages = [{"pageNumber": 1, "width": 595.0, "height": 842.0, "textExtractable": False, "ocrBlocks": [{"text": "a"}]}]
    new_pages = [{"pageNumber": 1, "width": 595.0, "height": 842.0, "textExtractable": False, "ocrBlocks": [{"text": "a"}]}]
    pairs = [{"relation": "one_to_one", "oldPage": 1, "newPage": 1, "oldPages": [1], "newPages": [1], "confident": True}]
    _vd, vp, vst = compare_visual(old_b, new_b, old_pages, new_pages, pairs, None)
    assert vst == "degraded"
    assert vp[0]["visualStatus"] == "degraded"


# ---------------------------------------------------------------------------
# 6 & 7. 拆分页的 visual / objects / qr 不得谎报 verified；置信度索引与分数诚实化
# ---------------------------------------------------------------------------
def test_a1_4_split_pages_honest_coverage_and_confidence_alignment_indexing() -> None:
    # 构造 1 页变 2 页拆分页场景（第 1 页末尾一段溢出至第 2 页）
    p1_lines = [("Insurance Coverage Clause Header Section One Standard Provision", 72, 100 + i * 24, 11) for i in range(18)]
    old_b = _build_pdf_with_pages([{"texts": p1_lines}])
    new_b = _build_pdf_with_pages(
        [
            {"texts": p1_lines[:10]},
            {"texts": p1_lines[10:] + [("Added Extra Overflow Sentence On Split Second Page", 72, 420, 11)]},
        ]
    )
    res = compare_pdf_bytes(old_b, new_b, task_id="PC-A1SPLIT", old_name="old.pdf", new_name="new.pdf")
    cov = res["summary"]["coverage"]
    cov_comp = res["summary"]["coverageCompleteness"]

    for mod in ("visual", "objects", "qr"):
        assert cov[mod] != "verified", f"{mod} must not claim verified when split pages skipped!"
    modules_in_uninspected = {r.get("module") for r in cov_comp["uninspectedRegions"]}
    assert {"visual", "objects", "qr", "alignment"} <= modules_in_uninspected

    # 校验 split 第 2 目标页 (1 -> 2) 不再因为 pair_info_map 索引缺失而错赋 pageConfident=True
    split_diffs = [d for d in res["diffs"] if d.get("oldPage") == 1 and d.get("newPage") == 2 and d.get("diffType") != "page_structure"]
    assert split_diffs
    for d in split_diffs:
        ac = d["alignmentConfidence"]
        assert ac["pageConfident"] is False
        assert ac["regionAligned"] is False
        assert ac["pageRelation"] == "split_candidate"
        assert ac["pageMatchScore"] <= 0.55

    # 直接单元测试 apply_calibrated_confidence 覆盖混合 1:1 + split_candidate 场景
    diffs = [{"oldPage": 1, "newPage": 2, "diffType": "text", "risk": "medium", "method": "pymupdf-text-block", "evidence": {}}]
    pairs = [{"relation": "split_candidate", "oldPages": [1], "newPages": [1, 2], "oldPage": 1, "newPage": 1, "score": 0.89, "confident": False, "reason": "split_1_to_2"}]
    pages_o = [{"pageNumber": 1}]
    pages_n = [{"pageNumber": 1}, {"pageNumber": 2}]
    apply_calibrated_confidence(diffs, pages_o, pages_n, pairs)
    assert diffs[0]["alignmentConfidence"]["pageConfident"] is False
    assert diffs[0]["alignmentConfidence"]["pageMatchScore"] <= 0.55
    _det, align_sum, _cov = build_summary_reliability_scores(diffs, pages_o, pages_n, pairs, cov)
    assert align_sum["score"] <= 0.55
    assert align_sum["confidentPageRatio"] == 0.0


# ---------------------------------------------------------------------------
# 8. pdf_object 和 graphic 高风险差异必须进入批量核验 FAIL 与批量审计 blocker
# ---------------------------------------------------------------------------
def test_a1_5_pdf_object_and_graphic_high_risk_trigger_batch_fail_and_blocker(tmp_path, monkeypatch) -> None:
    assert _map_compare_severity("pdf_object", "high") == "blocker"
    assert _map_compare_severity("graphic", "high") == "blocker"

    findings = findings_from_checks(
        checks=[],
        compare_diffs=[
            {
                "id": "DIFF-OBJ-1",
                "diffType": "pdf_object",
                "risk": "high",
                "confidence": 0.96,
                "needsReview": True,
                "oldPage": None,
                "newPage": None,
                "oldText": "attachment v1",
                "newText": "attachment tampered",
                "method": "pymupdf-object-attachment",
                "evidence": {"kind": "attachment"},
            },
            {
                "id": "DIFF-GFX-1",
                "diffType": "graphic",
                "risk": "high",
                "confidence": 0.90,
                "needsReview": True,
                "oldPage": 1,
                "newPage": 1,
                "oldText": "red seal",
                "newText": "",
                "method": "pymupdf-drawing",
                "evidence": {"kind": "missing_drawing"},
            },
        ],
    )
    by_id = {f["compareDiffId"]: f for f in findings}
    assert by_id["DIFF-OBJ-1"]["severity"] == "blocker"
    assert by_id["DIFF-OBJ-1"]["isRuleException"] is True
    assert by_id["DIFF-GFX-1"]["severity"] == "blocker"
    assert by_id["DIFF-GFX-1"]["isRuleException"] is True

    # 验证 batch_verify 对纯 pdf_object / graphic 高风险（即使文本与15核心字段完全一致）必须判 FAIL
    old_p = tmp_path / "old.pdf"
    new_p = tmp_path / "new.pdf"
    raw_pdf = _build_pdf_with_pages([{"texts": [("PolicyNo: POL123456", 72, 100, 11)]}])
    old_p.write_bytes(raw_pdf)
    new_p.write_bytes(raw_pdf)

    monkeypatch.setattr(
        "app.services.batch_verify.compare_pdf_bytes",
        lambda *a, **kw: {
            "id": "PC-BATCHOBJ",
            "verdict": "存在异常",
            "verdictCode": "HAS_DIFFERENCES",
            "statement": "检出附件篡改",
            "oldFile": {"pdfVersion": "1.7"},
            "newFile": {"pdfVersion": "1.7"},
            "preflight": {"old": {"ok": True, "pageCount": 1}, "new": {"ok": True, "pageCount": 1}},
            "summary": {
                "coverage": {
                    "text": "verified",
                    "tables": "not_present",
                    "images": "not_present",
                    "vectors": "not_present",
                    "visual": "verified",
                    "ocr": "not_needed",
                    "qr": "verified",
                    "objects": "verified",
                    "integrity": "verified",
                },
                "coverageCompleteness": {"uninspectedRegions": []},
            },
            "diffs": [
                {
                    "id": "DIFF-0001",
                    "diffType": "pdf_object",
                    "risk": "high",
                    "confidence": 0.98,
                    "needsReview": True,
                    "oldPage": None,
                    "newPage": None,
                    "oldText": "",
                    "newText": "payload.bin",
                    "method": "pymupdf-object-attachment",
                    "evidence": {"kind": "attachment", "change": "added"},
                }
            ],
            "_pageLineTexts": {"old": [(1, "PolicyNo: POL123456")], "new": [(1, "PolicyNo: POL123456")]},
        },
    )
    monkeypatch.setattr("app.services.model_scene.configured", lambda: False)
    payload = build_verification_payload_from_files(
        policy_no="POL123456",
        old_pdf_path=old_p,
        new_pdf_path=new_p,
        batch_item_id="BI-001",
    )
    assert payload["verdict"] == "FAIL"
    assert payload["standardVerdict"] == "FAIL"


# ---------------------------------------------------------------------------
# 9. 文档级差异（无局部截图路径）必须完整保留在 HTML / Markdown / ZIP 离线导出中
# ---------------------------------------------------------------------------
def test_a1_5_document_level_diffs_preserved_in_html_markdown_and_zip_exports(tmp_path) -> None:
    settings = Settings(evidence_dir=str(tmp_path / "evidence"))
    records = [
        {
            "id": "VR-20261202-ABCD01",
            "policyNo": "POL_DOC_LEVEL",
            "roundNo": 1,
            "previousRecordId": None,
            "verdict": "FAIL",
            "verifyEngine": "rule_fallback",
            "source": "MANUAL",
            "reviewer": "审计员",
            "createdAt": "2026-12-02T12:00:00Z",
            "notes": "文档级对象校验异常",
            "stats": {"matchedCount": 1, "diffCount": 4, "blockerCount": 3, "exemptedCount": 0},
            "checksSnapshot": [],
            "compareDiffsSnapshot": [
                {
                    "id": "DIFF-SIG",
                    "diffType": "pdf_object",
                    "risk": "high",
                    "oldPage": None,
                    "newPage": None,
                    "fieldLabel": "数字签章异常",
                    "oldText": "RSA Valid",
                    "newText": "POST_SIG_MODIFIED",
                    "method": "pymupdf-object-signature",
                    "evidence": {"kind": "digital_signature", "postSigModified": True},
                },
                {
                    "id": "DIFF-ATT",
                    "diffType": "pdf_object",
                    "risk": "high",
                    "oldPage": None,
                    "newPage": None,
                    "oldText": "",
                    "newText": "hidden_script.js (deadbeef)",
                    "method": "pymupdf-object-attachment",
                    "evidence": {"kind": "attachment", "attachmentName": "hidden_script.js"},
                },
                {
                    "id": "DIFF-MISS-PAGE",
                    "diffType": "page_structure",
                    "risk": "high",
                    "oldPage": 5,
                    "newPage": None,
                    "oldText": "缺失第 5 页条款",
                    "newText": "",
                    "method": "pymupdf-page-match",
                    "evidence": {"kind": "missing"},
                },
                {
                    "id": "DIFF-GEOM",
                    "diffType": "page_structure",
                    "risk": "medium",
                    "oldPage": 1,
                    "newPage": 1,
                    "oldText": "595x842",
                    "newText": "728x516",
                    "method": "pymupdf-object-geometry",
                    "evidence": {"kind": "page_geometry", "boxChanges": {"mediabox": {}}},
                },
            ],
        }
    ]
    html_text = build_export_html(settings, records).decode("utf-8")
    md_text = build_export_markdown(records).decode("utf-8")
    zip_bytes = build_export_zip(settings, records)

    for marker in ("POST_SIG_MODIFIED", "hidden_script.js", "缺失第 5 页条款", "728x516"):
        assert marker in html_text
        assert marker in md_text

    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        names = set(zf.namelist())
        assert {"index.html", "verification_records.csv", "compare_diffs.csv"} <= names
        diff_csv = zf.read("compare_diffs.csv").decode("utf-8")
        for marker in ("DIFF-SIG", "DIFF-ATT", "DIFF-MISS-PAGE", "DIFF-GEOM"):
            assert marker in diff_csv


# ---------------------------------------------------------------------------
# 10. 客户端不得绕过后端引擎权威裁定写入 PASS（POST / PATCH + 伪造 exempted）
# ---------------------------------------------------------------------------
def test_a1_6_client_cannot_bypass_backend_verdict_floor_or_forge_exemptions(tmp_path) -> None:
    db_path = tmp_path / "guardrail.db"
    settings = Settings(database_url=f"sqlite+pysqlite:///{db_path.as_posix()}")
    app = create_app(settings)

    with TestClient(app) as client:
        # 往库里写入一个后端引擎已裁定 FAIL 的比对任务
        SessionLocal = sessionmaker(bind=app.state.engine, autoflush=False, autocommit=False)
        from datetime import datetime, timezone

        with SessionLocal() as sess:
            now = datetime.now(timezone.utc)
            sess.add(
                PdfCompareTaskRow(
                    id="PC-FAIL0001",
                    created_at=now,
                    updated_at=now,
                    finished_at=now,
                    status="succeeded",
                    verdict="存在异常",
                    old_file_name="old.pdf",
                    new_file_name="new.pdf",
                    old_size=100,
                    new_size=100,
                    old_sha256="a",
                    new_sha256="b",
                    old_path="",
                    new_path="",
                    error_message="",
                    result_json={
                        "id": "PC-FAIL0001",
                        "verdict": "存在异常",
                        "verdictCode": "HAS_DIFFERENCES",
                        "standardVerdict": "FAIL",
                        "summary": {
                            "coverage": {
                                "text": "verified",
                                "tables": "not_present",
                                "vectors": "not_present",
                                "images": "not_present",
                                "visual": "verified",
                                "ocr": "not_needed",
                                "qr": "verified",
                                "objects": "verified",
                                "integrity": "verified",
                            },
                            "coverageCompleteness": {"uninspectedRegions": []},
                        },
                        "diffs": [
                            {
                                "id": "DIFF-0001",
                                "diffType": "numeric",
                                "risk": "high",
                                "needsReview": True,
                                "oldPage": 1,
                                "newPage": 1,
                                "oldText": "保额 100000",
                                "newText": "保额 200000",
                                "method": "pymupdf-text-block",
                                "evidence": {"kind": "replace"},
                            }
                        ],
                    },
                    reviews_json={},
                )
            )
            sess.commit()

        # 10a) 客户端试图绕过引擎结果直接 POST verdict="PASS"（甚至伪造 exempted=True），必须 409 拦截
        forged_payload = {
            "policyNo": "POL_BYPASS_01",
            "verdict": "PASS",
            "mode": "THREE_WAY_REAL",
            "reviewer": "测试员",
            "compareTaskId": "PC-FAIL0001",
            "compareDiffsSnapshot": [
                {
                    "id": "DIFF-0001",
                    "diffType": "numeric",
                    "risk": "high",
                    "oldPage": 1,
                    "newPage": 1,
                    "oldText": "保额 100000",
                    "newText": "保额 200000",
                    "exempted": True,
                }
            ],
            "checksSnapshot": [],
            "stats": {"blockerCount": 0, "diffCount": 0},
        }
        blocked = client.post("/api/v1/verification-records", json=forged_payload)
        assert blocked.status_code == 409
        assert blocked.json()["error"]["code"] == "verdict_guardrail_violation"

        # 验证拦截已写入审计日志
        with SessionLocal() as sess:
            logs = sess.query(AuditLogRow).filter(AuditLogRow.action == "VERDICT_GUARDRAIL_BLOCKED").all()
            assert len(logs) == 1

        # 10b) 正确按 FAIL 归档可以成功，但随后 PATCH 强行改为 PASS 仍必须被 409 拦截
        ok_post = client.post("/api/v1/verification-records", json={**forged_payload, "verdict": "FAIL"})
        assert ok_post.status_code == 201
        rid = ok_post.json()["data"]["record"]["id"]

        blocked_patch = client.patch(f"/api/v1/verification-records/{rid}", json={"verdict": "PASS"})
        assert blocked_patch.status_code == 409
        assert blocked_patch.json()["error"]["code"] == "verdict_guardrail_violation"

        # 10c) ADR-03 硬守卫：禁止通过 2 字符/高风险金额字段（保额）配置忽略规则将 FAIL 降级为 PASS
        rule_resp = client.post(
            "/api/v1/ignore-rules",
            json={"ruleType": "field", "fieldKey": "保额", "reason": "经精算批准已同步更正"},
        )
        assert rule_resp.status_code == 400
        assert rule_resp.json()["error"]["code"] == "hard_guard_violation"
        still_blocked = client.patch(f"/api/v1/verification-records/{rid}", json={"verdict": "PASS"})
        assert still_blocked.status_code == 409
        assert still_blocked.json()["error"]["code"] == "verdict_guardrail_violation"


# ---------------------------------------------------------------------------
# 11. Word 细长填充矩形表框不得误报，但真实填充红章/彩色警示框/图形变化必须检出
# ---------------------------------------------------------------------------
def test_a1_3_word_filled_table_borders_filtered_while_real_filled_graphics_detected() -> None:
    # 构造一页含 Word 风格填充矩形（0.48pt 黑色填充框绘制表格网格）的 PDF
    word_rects = [
        # 横框线 3 条 (h=0.48pt) + 竖框线 3 条 (w=0.48pt)
        ((60, 120, 500, 120.48), (0.0, 0.0, 0.0), None, 0.0),
        ((60, 160, 500, 160.48), (0.0, 0.0, 0.0), None, 0.0),
        ((60, 200, 500, 200.48), (0.0, 0.0, 0.0), None, 0.0),
        ((60, 120, 60.48, 200), (0.0, 0.0, 0.0), None, 0.0),
        ((260, 120, 260.48, 200), (0.0, 0.0, 0.0), None, 0.0),
        ((500, 120, 500.48, 200), (0.0, 0.0, 0.0), None, 0.0),
    ]
    cell_texts = [
        ("Item", 70, 145, 11),
        ("Value", 270, 145, 11),
        ("Benefit A", 70, 185, 11),
        ("100,000", 270, 185, 11),
    ]

    # 11a) 相同表格（一侧 Word 填充表框被检测到、但微调/仅 Word 填充格式重导出）不能把表框报成 missing_drawing
    old_border_pdf = _build_pdf_with_pages([{"texts": cell_texts, "rects": word_rects}])
    # 右侧使用标准 draw_line 描边同等位置表框，内容 100% 一致
    stroke_lines = [
        (60, 120, 500, 120, 0.5),
        (60, 160, 500, 160, 0.5),
        (60, 200, 500, 200, 0.5),
        (60, 120, 60, 200, 0.5),
        (260, 120, 260, 200, 0.5),
        (500, 120, 500, 200, 0.5),
    ]
    new_stroke_pdf = _build_pdf_with_pages([{"texts": cell_texts, "lines": stroke_lines}])
    res_borders = compare_pdf_bytes(
        old_border_pdf,
        new_stroke_pdf,
        task_id="PC-WORDBRD",
        old_name="word.pdf",
        new_name="stroke.pdf",
    )
    drawing_diffs = [d for d in res_borders["diffs"] if d.get("method") == "pymupdf-drawing"]
    assert drawing_diffs == []

    # 11b) 在表内或页面上增加真实彩色风险提示框（填色矩形）与红色印章（填充圆），必须 100% 检出，严禁被误过滤
    real_gfx_pdf = _build_pdf_with_pages(
        [
            {
                "texts": cell_texts,
                "rects": word_rects + [((60, 260, 320, 296), (0.95, 0.25, 0.20), None, 0.0)],
                "circles": [(430, 180, 18, (0.85, 0.1, 0.1), (0.95, 0.2, 0.2), 1.5)],
            }
        ]
    )
    res_real_gfx = compare_pdf_bytes(
        old_border_pdf,
        real_gfx_pdf,
        task_id="PC-REALGFX",
        old_name="base.pdf",
        new_name="with_gfx.pdf",
    )
    assert res_real_gfx["verdict"] == "存在异常"
    assert res_real_gfx["standardVerdict"] == "FAIL"
    assert any(d["diffType"] == "graphic" for d in res_real_gfx["diffs"])


# ---------------------------------------------------------------------------
# 12. 统一四态裁定组合与优先级测试：FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS
# ---------------------------------------------------------------------------
def test_a1_unified_four_state_verdict_precedence_and_combinations() -> None:
    assert verdict_rank("FAIL") > verdict_rank("INCOMPLETE") > verdict_rank("REVIEW_REQUIRED") > verdict_rank("PASS")
    assert resolve_standard_verdict(has_confirmed_fail=True, is_incomplete=True, needs_review=True) == "FAIL"
    assert resolve_standard_verdict(has_confirmed_fail=False, is_incomplete=True, needs_review=True) == "INCOMPLETE"
    assert resolve_standard_verdict(has_confirmed_fail=False, is_incomplete=False, needs_review=True) == "REVIEW_REQUIRED"
    assert resolve_standard_verdict(has_confirmed_fail=False, is_incomplete=False, needs_review=False) == "PASS"

    # 测试 engine._evaluate_verdict 即使存在未检/失败页，只要已确认高风险差异仍优先判为 存在异常 (FAIL)
    ok_doc = {"ok": True, "pages": [{"pageNumber": 1, "textExtractable": True, "garbledNativeText": False, "imageCount": 0, "drawingCount": 0}]}
    clean_cov = {
        "text": "verified",
        "tables": "not_present",
        "vectors": "not_present",
        "images": "not_present",
        "visual": "verified",
        "ocr": "not_needed",
        "qr": "verified",
        "objects": "verified",
        "integrity": "verified",
    }
    # FAIL + INCOMPLETE -> FAIL (存在异常)
    v_fail, code_fail, _ = _evaluate_verdict(
        [{"diffType": "numeric", "risk": "high", "needsReview": True, "evidence": {"kind": "replace"}}],
        {**clean_cov, "visual": "failed"},
        ok_doc,
        ok_doc,
        uninspected_regions=[{"side": "pair", "module": "visual", "reason": "render_failed", "blocking": True}],
    )
    assert (v_fail, code_fail) == ("存在异常", "HAS_DIFFERENCES")

    # 无差异 + INCOMPLETE (blocking region) -> 无法判定 (INDETERMINATE)
    v_inc, code_inc, _ = _evaluate_verdict(
        [],
        clean_cov,
        ok_doc,
        ok_doc,
        uninspected_regions=[{"side": "pair", "module": "alignment", "reason": "page_alignment_uncertain", "blocking": True}],
    )
    assert (v_inc, code_inc) == ("无法判定", "INDETERMINATE")

    # 无差异 + 非 blocking 未检区域 (如 split_candidate qr/tables skipped) -> 需复核 (REVIEW_REQUIRED), 严禁 PASS
    assert not is_coverage_complete_for_pass(clean_cov, [{"side": "old", "page": 1, "module": "qr", "reason": "qr_skipped", "blocking": False}])
    v_rev, code_rev, _ = _evaluate_verdict(
        [],
        clean_cov,
        ok_doc,
        ok_doc,
        uninspected_regions=[{"side": "old", "page": 1, "module": "qr", "reason": "qr_skipped_on_split_candidate", "blocking": False}],
    )
    assert (v_rev, code_rev) == ("需复核", "NEEDS_REVIEW")

    # 全模块完成 + 零差异 -> 一致 (CONSISTENT)
    v_ok, code_ok, _ = _evaluate_verdict([], clean_cov, ok_doc, ok_doc, uninspected_regions=[])
    assert (v_ok, code_ok) == ("一致", "CONSISTENT")

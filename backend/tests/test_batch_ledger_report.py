"""Tests for unified per-batch comparison reports, core-matrix-only evidence, Chinese conclusions, and ledger API."""

from __future__ import annotations

from datetime import datetime, timezone
import re

from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.main import create_app
from app.models.batch import BatchJobItemRow, BatchJobRow
from app.models.records import VerificationRecordRow
from app.services.report_export import (
    build_batch_ledger_html,
    build_export_html,
    build_export_markdown,
    filter_core_matrix_diffs,
    format_check_status_zh,
    format_verdict_zh,
)


def test_core_matrix_diff_filter_keeps_only_core_related_and_deduplicates() -> None:
    checks = [
        {"fieldKey": "ContNo", "fieldLabel": "保单号", "oldPdfValue": "POL-001", "newPdfValue": "POL-001", "status": "MATCH"},
        {"fieldKey": "Amnt", "fieldLabel": "基本保额", "oldPdfValue": "100000", "newPdfValue": "200000", "status": "BOTH_DIFF", "oldPage": 1, "newPage": 1},
    ]
    diffs = [
        {"id": "D-CORE-KEY", "fieldKey": "Amnt", "diffType": "text", "risk": "high", "oldPage": 1, "newPage": 1, "oldText": "100000", "newText": "200000"},
        {"id": "D-CORE-KEY", "fieldKey": "Amnt", "diffType": "text", "risk": "high", "oldPage": 1, "newPage": 1, "oldText": "100000", "newText": "200000"},
        {"id": "D-CORE-TEXT", "diffType": "text", "risk": "high", "oldPage": 1, "newPage": 1, "oldText": "基本保额：100000元", "newText": "基本保额：200000元"},
        {"id": "D-MATCHED-FIELD-PROSE", "diffType": "text", "risk": "low", "oldPage": 5, "newPage": 5, "oldText": "请妥善保管保单号及条款", "newText": "请妥善保管保单号与条款"},
        {"id": "D-NON-CORE-KEY", "fieldKey": "FooterNote", "fieldLabel": "页脚备注", "diffType": "text", "risk": "low", "oldText": "v1", "newText": "v2"},
        {"id": "D-NOISE", "diffType": "text", "risk": "low", "oldText": "RAW_NOISE", "newText": "RAW_NOISE_2"},
        {"id": "D-META", "diffType": "metadata", "risk": "low", "oldText": "Producer A", "newText": "Producer B"},
    ]
    filtered = filter_core_matrix_diffs(diffs, checks, allow_unfiltered_when_no_matrix=False)
    ids = [d["id"] for d in filtered]
    assert ids == ["D-CORE-KEY", "D-CORE-TEXT"]
    assert filtered[0]["fieldLabel"] == "基本保额"
    assert filtered[1]["fieldLabel"] == "基本保额"

    # When ALL core matrix fields match, untagged body-text diffs must be excluded completely
    all_match_checks = [
        {"fieldKey": "ContNo", "fieldLabel": "保单号", "oldPdfValue": "POL-001", "newPdfValue": "POL-001", "status": "MATCH"},
    ]
    assert filter_core_matrix_diffs(
        [{"id": "D-PROSE", "diffType": "text", "oldText": "保单号说明旧", "newText": "保单号说明新"}],
        all_match_checks,
        allow_unfiltered_when_no_matrix=False,
    ) == []


def test_chinese_conclusion_mapping_preserves_underlying_data() -> None:
    assert format_check_status_zh("match") == "一致"
    assert format_check_status_zh("MATCH") == "一致"
    assert format_check_status_zh("BOTH_DIFF") == "双端差异"
    assert format_check_status_zh("OLD_PLATFORM_DIFF") == "基准差异"
    assert format_check_status_zh("NEW_PLATFORM_ERR") == "目标异常"
    assert format_check_status_zh("OLD_MATCH_XML_ONLY") == "基准一致"
    assert format_check_status_zh("NEW_MATCH_XML_ONLY") == "目标一致"
    assert format_check_status_zh("BOTH_DIFF", exempted=True) == "已豁免"

    assert format_verdict_zh("PASS") == "一致"
    assert format_verdict_zh("FAIL") == "不一致"
    assert format_verdict_zh("REVIEW_REQUIRED") == "需复核"
    assert format_verdict_zh("INCOMPLETE") == "无法判定"
    assert format_verdict_zh("PENDING_RETEST") == "待复测"


def test_batch_ledger_html_restores_core_matrix_evidence_and_matches_design_spec(tmp_path) -> None:
    settings = Settings(database_url=f"sqlite+pysqlite:///{(tmp_path / 'r.db').as_posix()}")
    report = {
        "job": {
            "id": "BJ-20261215-001",
            "name": "每日核心保单批量验收",
            "status": "COMPLETED_WITH_ERRORS",
            "trigger": "SCHEDULED",
            "startedAt": "2026-12-15T01:00:00Z",
            "finishedAt": "2026-12-15T01:02:30Z",
            "durationMs": 150000,
            "s3Prefix": "pdf/2026/12/15/",
            "rulesVersion": "batch-audit-2",
            "execVersion": "1.0.0",
            "errorSummary": "1 份保单源 PDF 下载超时",
        },
        "summary": {
            "totalPolicies": 3,
            "comparedPolicies": 2,
            "passPolicies": 1,
            "consistentPolicies": 1,
            "failPolicies": 1,
            "inconsistentPolicies": 1,
            "reviewRequiredPolicies": 0,
            "incompletePolicies": 0,
            "abnormalPolicies": 1,
            "failedPolicies": 1,
            "skippedPolicies": 0,
            "interruptedPolicies": 0,
            "totalCoreFieldsChecked": 4,
            "diffCoreFields": 1,
        },
        "policies": [
            {
                "policyNo": "POL-PASS-001",
                "itemId": "BI-1",
                "verificationRecordId": "VR-PASS-1",
                "contractName": "传家宝终身寿险",
                "executionStatus": "SUCCESS",
                "finalVerdict": "PASS",
                "finalVerdictLabel": "一致",
                "coreFieldSummary": {"total": 2, "matched": 2, "diff": 0, "exempted": 0},
                "coreFields": [
                    {"fieldKey": "ContNo", "fieldLabel": "保单号", "oldPdfValue": "POL-PASS-001", "newPdfValue": "POL-PASS-001", "status": "match"},
                    {"fieldKey": "Amnt", "fieldLabel": "基本保额", "oldPdfValue": "100000", "newPdfValue": "100000", "status": "MATCH"},
                ],
                "diffCoreFields": [],
                "verdictReasons": [],
                "oldPageCount": 6,
                "newPageCount": 6,
                "durationMs": 3200,
            },
            {
                "policyNo": "POL-FAIL-002",
                "itemId": "BI-2",
                "verificationRecordId": "VR-FAIL-2",
                "contractName": "鑫享年金保险",
                "executionStatus": "SUCCESS",
                "finalVerdict": "FAIL",
                "finalVerdictLabel": "不一致",
                "coreFieldSummary": {"total": 2, "matched": 1, "diff": 1, "exempted": 0},
                "coreFields": [
                    {"fieldKey": "ContNo", "fieldLabel": "保单号", "oldPdfValue": "POL-FAIL-002", "newPdfValue": "POL-FAIL-002", "status": "MATCH"},
                    {"fieldKey": "Amnt", "fieldLabel": "基本保额", "oldPdfValue": "100000", "newPdfValue": "200000", "status": "BOTH_DIFF"},
                ],
                "diffCoreFields": [
                    {"fieldKey": "Amnt", "fieldLabel": "基本保额", "oldPdfValue": "100000", "newPdfValue": "200000", "status": "BOTH_DIFF"},
                ],
                "verdictReasons": ["核心字段「基本保额」双端不一致"],
                "oldPageCount": 8,
                "newPageCount": 8,
                "durationMs": 4500,
            },
            {
                "policyNo": "POL-ERR-003",
                "itemId": "BI-3",
                "verificationRecordId": None,
                "executionStatus": "FAILED",
                "finalVerdict": "INCOMPLETE",
                "finalVerdictLabel": "执行失败",
                "coreFieldSummary": {"total": 0, "matched": 0, "diff": 0, "exempted": 0},
                "coreFields": [],
                "diffCoreFields": [],
                "errorMessage": "目标 PDF 下载超时 (HTTP 504)",
            },
        ],
    }
    records_by_id = {
        "VR-FAIL-2": {
            "id": "VR-FAIL-2",
            "reviewer": "质检复核员",
            "verifyEngine": "ai_final",
            "roundNo": 2,
            "notes": "已通知打印平台核对保额模板",
            "compareDiffsSnapshot": [
                {
                    "id": "DIFF-CORE-AMNT",
                    "fieldKey": "Amnt",
                    "fieldLabel": "基本保额",
                    "diffType": "text",
                    "risk": "high",
                    "oldPage": 1,
                    "newPage": 1,
                    "oldText": "基本保额 100000",
                    "newText": "基本保额 200000",
                    "evidence": {"kind": "numeric_mismatch"},
                },
                {
                    "id": "DIFF-RAW-1",
                    "diffType": "text",
                    "risk": "low",
                    "oldText": "RAW_NOISE",
                    "newText": "RAW_NOISE_2",
                },
            ],
        }
    }

    html_text = build_batch_ledger_html(settings, report, records_by_id=records_by_id).decode("utf-8")

    # Essential batch & policy information + core matrix values must be present
    for expected in (
        "BJ-20261215-001",
        "每日核心保单批量验收",
        "POL-FAIL-002",
        "POL-PASS-001",
        "POL-ERR-003",
        "基本保额",
        "100000",
        "200000",
        "目标 PDF 下载超时 (HTTP 504)",
        "50.0%",
        "双端差异",
        "一致",
        "执行失败",
    ):
        assert expected in html_text

    # Risk ordering: FAIL policy must appear before PASS policy in overview table
    assert html_text.index("POL-FAIL-002") < html_text.index("POL-PASS-001")

    # Strict core-matrix-only scope: full-document diffs, non-core notes, and channel noise excluded
    assert "RAW_NOISE" not in html_text
    assert "引擎差异与结构化证据" not in html_text
    assert "numeric_mismatch" not in html_text
    assert "已通知打印平台核对保额模板" not in html_text
    assert ">match<" not in html_text
    assert ">MATCH<" not in html_text
    assert ">BOTH_DIFF<" not in html_text

    # DESIGN.md visual compliance: 0px sharp panels, cherry red #D2042D, no external CDN, no large radii
    assert "#D2042D" in html_text
    assert "border-radius:14px" not in html_text
    assert "border-radius:10px" not in html_text
    assert "border-radius:999px" not in html_text
    assert not re.search(r"https?://", html_text)


def test_single_record_export_filters_core_evidence_and_localizes_conclusions(tmp_path) -> None:
    settings = Settings(database_url=f"sqlite+pysqlite:///{(tmp_path / 'b.db').as_posix()}")
    rec = {
        "id": "VR-SINGLE-1",
        "source": "MANUAL",
        "policyNo": "POL-S-1",
        "documentType": "policy_contract",
        "documentKey": "POL-S-1",
        "verdict": "FAIL",
        "reviewer": "复核员",
        "verifyEngine": "rule_fallback",
        "stats": {"matchedCount": 1, "diffCount": 1, "blockerCount": 1, "exemptedCount": 0},
        "checksSnapshot": [
            {"fieldKey": "ContNo", "fieldLabel": "保单号", "oldPdfValue": "POL-S-1", "newPdfValue": "POL-S-1", "status": "match"},
            {"fieldKey": "Amnt", "fieldLabel": "基本保额", "oldPdfValue": "100", "newPdfValue": "200", "status": "BOTH_DIFF"},
        ],
        "compareDiffsSnapshot": [
            {"id": "DIFF-CORE-1", "fieldKey": "Amnt", "fieldLabel": "基本保额", "diffType": "text", "risk": "high", "oldText": "100", "newText": "200"},
            {"id": "DIFF-NOISE-1", "diffType": "text", "risk": "low", "oldText": "NOISE_A", "newText": "NOISE_B"},
        ],
    }
    html_text = build_export_html(settings, [rec]).decode("utf-8")
    md_text = build_export_markdown([rec]).decode("utf-8")

    # Underlying record status is never mutated
    assert rec["checksSnapshot"][0]["status"] == "match"
    assert rec["checksSnapshot"][1]["status"] == "BOTH_DIFF"

    # Strict core-matrix-only scope: core values shown, engine diffs & unrelated noise excluded
    assert "POL-S-1" in html_text
    assert "200" in html_text
    assert "引擎差异与结构化证据" not in html_text
    assert "引擎差异与结构化证据" not in md_text
    assert "NOISE_A" not in html_text
    assert "NOISE_A" not in md_text

    # Chinese conclusions in both HTML & Markdown
    assert ">一致<" in html_text
    assert ">双端差异<" in html_text
    assert ">match<" not in html_text
    assert ">BOTH_DIFF<" not in html_text
    assert "| 一致 |" in md_text
    assert "| 双端差异 |" in md_text

    # Unified DESIGN.md styling (no 14px/999px rounded corners)
    assert "border-radius:14px" not in html_text
    assert "border-radius:999px" not in html_text
    assert "#D2042D" in html_text


def test_batch_ledger_reports_list_and_inline_preview_api(tmp_path) -> None:
    db_path = tmp_path / "api_ledger.db"
    settings = Settings(
        database_url=f"sqlite+pysqlite:///{db_path.as_posix()}",
        bootstrap_admin_username="admin",
        bootstrap_admin_password="TestPassword#2026",
    )
    app = create_app(settings)
    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "TestPassword#2026"},
        )
        assert login.status_code == 200

        SessionLocal = sessionmaker(bind=app.state.engine, autoflush=False, autocommit=False)
        day1 = datetime(2026, 12, 10, 4, 0, 0, tzinfo=timezone.utc)
        day2 = datetime(2026, 12, 15, 4, 0, 0, tzinfo=timezone.utc)
        with SessionLocal() as sess:
            sess.add_all(
                [
                    BatchJobRow(
                        id="BJ-DAY1-001",
                        created_at=day1,
                        updated_at=day1,
                        started_at=day1,
                        finished_at=day1,
                        trigger="MANUAL",
                        status="COMPLETED",
                        name="12月10日批次",
                        total_items=1,
                        success_items=1,
                        failed_items=0,
                    ),
                    BatchJobRow(
                        id="BJ-DAY2-002",
                        created_at=day2,
                        updated_at=day2,
                        started_at=day2,
                        finished_at=day2,
                        trigger="SCHEDULED",
                        status="COMPLETED_WITH_ERRORS",
                        name="12月15日批次",
                        total_items=2,
                        success_items=1,
                        failed_items=1,
                    ),
                ]
            )
            sess.flush()
            sess.add_all(
                [
                    VerificationRecordRow(
                        id="VR-DAY1-1",
                        created_at=day1,
                        updated_at=day1,
                        policy_no="POL-D1-001",
                        document_type="policy_contract",
                        document_key="POL-D1-001",
                        mode="DUAL_PDF",
                        verdict="PASS",
                        reviewer="admin",
                        source="BATCH",
                        batch_item_id="BI-D1-1",
                        verify_engine="rule_fallback",
                        stats={"matchedCount": 1, "diffCount": 0, "blockerCount": 0, "exemptedCount": 0},
                        vision_models_used=[],
                        checks_snapshot=[
                            {"fieldKey": "ContNo", "fieldLabel": "保单号", "oldPdfValue": "POL-D1-001", "newPdfValue": "POL-D1-001", "status": "MATCH"}
                        ],
                        top_diffs_summary=[],
                    ),
                    VerificationRecordRow(
                        id="VR-DAY2-1",
                        created_at=day2,
                        updated_at=day2,
                        policy_no="POL-D2-001",
                        document_type="policy_contract",
                        document_key="POL-D2-001",
                        mode="DUAL_PDF",
                        verdict="FAIL",
                        reviewer="admin",
                        source="BATCH",
                        batch_item_id="BI-D2-1",
                        verify_engine="rule_fallback",
                        stats={"matchedCount": 0, "diffCount": 1, "blockerCount": 1, "exemptedCount": 0},
                        vision_models_used=[],
                        checks_snapshot=[
                            {"fieldKey": "Amnt", "fieldLabel": "基本保额", "oldPdfValue": "100", "newPdfValue": "200", "status": "BOTH_DIFF"}
                        ],
                        compare_diffs_snapshot=[
                            {"id": "DIFF-D2-CORE", "fieldKey": "Amnt", "fieldLabel": "基本保额", "diffType": "text", "risk": "high", "oldText": "100", "newText": "200"},
                            {"id": "DIFF-D2-NOISE", "diffType": "text", "risk": "low", "oldText": "UNRELATED", "newText": "NOISE"},
                        ],
                        top_diffs_summary=[],
                    ),
                ]
            )
            sess.add_all(
                [
                    BatchJobItemRow(
                        id="BI-D1-1",
                        job_id="BJ-DAY1-001",
                        policy_no="POL-D1-001",
                        status="SUCCESS",
                        verification_record_id="VR-DAY1-1",
                        created_at=day1,
                        updated_at=day1,
                    ),
                    BatchJobItemRow(
                        id="BI-D2-1",
                        job_id="BJ-DAY2-002",
                        policy_no="POL-D2-001",
                        status="SUCCESS",
                        verification_record_id="VR-DAY2-1",
                        created_at=day2,
                        updated_at=day2,
                    ),
                    BatchJobItemRow(
                        id="BI-D2-2",
                        job_id="BJ-DAY2-002",
                        policy_no="POL-D2-002",
                        status="FAILED",
                        error_message="下载超时",
                        created_at=day2,
                        updated_at=day2,
                    ),
                ]
            )
            sess.commit()

        # 1. List all batch reports
        all_resp = client.get("/api/v1/batch/ledger-reports")
        assert all_resp.status_code == 200
        all_data = all_resp.json()["data"]
        assert all_data["total"] == 2
        assert [r["jobId"] for r in all_data["reports"]] == ["BJ-DAY2-002", "BJ-DAY1-001"]
        day2_entry = all_data["reports"][0]
        assert day2_entry["summary"]["totalPolicies"] == 2
        assert day2_entry["summary"]["comparedPolicies"] == 1
        assert day2_entry["summary"]["consistentPolicies"] == 0
        assert day2_entry["summary"]["diffPolicies"] == 1
        assert day2_entry["summary"]["abnormalPolicies"] == 1
        assert day2_entry["summary"]["diffCoreFields"] == 1

        # 2. Single-date filter
        d1_resp = client.get("/api/v1/batch/ledger-reports?date=2026-12-10")
        assert d1_resp.status_code == 200
        assert [r["jobId"] for r in d1_resp.json()["data"]["reports"]] == ["BJ-DAY1-001"]

        # 3. Date-range filter
        range_resp = client.get("/api/v1/batch/ledger-reports?dateFrom=2026-12-14&dateTo=2026-12-16")
        assert range_resp.status_code == 200
        assert [r["jobId"] for r in range_resp.json()["data"]["reports"]] == ["BJ-DAY2-002"]

        # 4. Invalid inverted date range returns 400
        bad_resp = client.get("/api/v1/batch/ledger-reports?dateFrom=2026-12-20&dateTo=2026-12-10")
        assert bad_resp.status_code == 400

        # 5. Inline preview vs attachment download (strictly core matrix with real field values)
        inline_resp = client.get("/api/v1/batch/jobs/BJ-DAY2-002/ledger-report?inline=true")
        assert inline_resp.status_code == 200
        assert "inline;" in inline_resp.headers.get("content-disposition", "")
        assert "基本保额" in inline_resp.text
        assert "<td>100</td>" in inline_resp.text
        assert "<td>200</td>" in inline_resp.text
        assert "引擎差异与结构化证据" not in inline_resp.text
        assert "UNRELATED" not in inline_resp.text

        dl_resp = client.get("/api/v1/batch/jobs/BJ-DAY2-002/ledger-report")
        assert dl_resp.status_code == 200
        assert "attachment;" in dl_resp.headers.get("content-disposition", "")
        assert "batch_ledger_report_BJ-DAY2-002.html" in dl_resp.headers.get("content-disposition", "")


def test_build_batch_report_core_matrix_only_renders_real_values_and_excludes_channel_noise(tmp_path) -> None:
    """Regression test for screenshot defects:
    1) Core fields emitted by evaluate_core_field_verdict (oldValue/newValue) must render real values, not '—'.
    2) Full-document channel states (partially_verified/degraded) & 200 prose diffs must NOT leak into ledger report.
    """
    from app.models.pdf_compare import PdfCompareTaskRow
    from app.services.batch_report import build_batch_report

    db_path = tmp_path / "core_matrix_regression.db"
    settings = Settings(
        database_url=f"sqlite+pysqlite:///{db_path.as_posix()}",
        bootstrap_admin_username="admin",
        bootstrap_admin_password="TestPassword#2026",
    )
    app = create_app(settings)
    with TestClient(app):
        SessionLocal = sessionmaker(bind=app.state.engine, autoflush=False, autocommit=False)
        now = datetime(2026, 12, 17, 10, 0, 0, tzinfo=timezone.utc)
        with SessionLocal() as sess:
            sess.add(
                PdfCompareTaskRow(
                    id="PC-NOISE-01",
                    created_at=now,
                    updated_at=now,
                    status="done",
                    verdict="存在异常",
                    error_message="",
                    reviews_json={},
                    result_json={
                        "verdict": "存在异常",
                        "diffs": [
                            {"id": f"D-{i}", "diffType": "text", "risk": "high", "oldText": f"旧{i}", "newText": f"新{i}"}
                            for i in range(10)
                        ],
                        "summary": {
                            "coverage": {
                                "text": "partially_verified",
                                "tables": "partially_verified",
                                "vectors": "partially_verified",
                                "images": "partially_verified",
                                "visual": "degraded",
                            },
                            "coverageCompleteness": {
                                "passEligible": False,
                                "uninspectedRegions": [
                                    {"module": "tables", "side": "old", "page": 3, "reason": "table_unverified", "blocking": False}
                                ],
                            },
                        },
                    },
                )
            )
            sess.add(
                BatchJobRow(
                    id="BJ-20261217-CORE",
                    created_at=now,
                    updated_at=now,
                    started_at=now,
                    finished_at=now,
                    trigger="MANUAL",
                    status="COMPLETED",
                    name="核心矩阵回归测试批次",
                    total_items=1,
                    success_items=1,
                    failed_items=0,
                )
            )
            sess.flush()
            sess.add(
                VerificationRecordRow(
                    id="VR-20261217-CORE01",
                    created_at=now,
                    updated_at=now,
                    policy_no="2026550001012588",
                    document_type="policy_contract",
                    document_key="2026550001012588",
                    mode="THREE_WAY_REAL",
                    verdict="FAIL",
                    reviewer="batch-worker",
                    notes="批量双版本全链路比对（存在异常）：发现明确的文字/数值、表格数据差异",
                    source="BATCH_S3",
                    batch_item_id="BI-CORE-1",
                    verify_engine="rule_fallback",
                    compare_task_id="PC-NOISE-01",
                    stats={"totalChecks": 3, "matchedCount": 3, "diffCount": 10, "blockerCount": 10, "exemptedCount": 0},
                    vision_models_used=[],
                    checks_snapshot=[
                        {"fieldKey": "ContNo", "fieldLabel": "保单合同号", "oldPdfValue": "2026550001012588", "newPdfValue": "2026550001012588", "status": "MATCH"},
                        {"fieldKey": "PrtNo", "fieldLabel": "投保单印刷号", "oldPdfValue": "PRT88990011", "newPdfValue": "PRT88990011", "status": "MATCH"},
                        {"fieldKey": "AppntName", "fieldLabel": "投保人姓名", "oldPdfValue": "张三", "newPdfValue": "张三", "status": "MATCH"},
                    ],
                    compare_diffs_snapshot=[
                        {"id": "D-BODY-1", "diffType": "text", "risk": "high", "oldText": "条款正文旧", "newText": "条款正文新"},
                    ],
                    top_diffs_summary=[],
                )
            )
            sess.add(
                BatchJobItemRow(
                    id="BI-CORE-1",
                    job_id="BJ-20261217-CORE",
                    policy_no="2026550001012588",
                    status="SUCCESS",
                    verification_record_id="VR-20261217-CORE01",
                    compare_task_id="PC-NOISE-01",
                    old_page_count=52,
                    new_page_count=52,
                    created_at=now,
                    updated_at=now,
                )
            )
            sess.commit()

            job = sess.get(BatchJobRow, "BJ-20261217-CORE")
            report = build_batch_report(sess, job, settings=settings, core_matrix_only=True)
            assert report["reportScope"] == "core_matrix_only"
            assert report["summary"]["consistentPolicies"] == 1
            assert report["summary"]["inconsistentPolicies"] == 0
            assert report["summary"]["abnormalPolicies"] == 0
            pol = report["policies"][0]
            assert pol["finalVerdict"] == "PASS"
            assert pol["coreFields"][0]["oldPdfValue"] == "2026550001012588"
            assert pol["coreFields"][0]["newPdfValue"] == "2026550001012588"

            html_text = build_batch_ledger_html(settings, report).decode("utf-8")
            assert "<td>2026550001012588</td>" in html_text
            assert "<td>PRT88990011</td>" in html_text
            assert "<td>张三</td>" in html_text
            assert "partially_verified" not in html_text
            assert "visual=degraded" not in html_text
            assert "非阻断未检查区域" not in html_text
            assert "条款正文旧" not in html_text
            assert "引擎差异与结构化证据" not in html_text


def test_batch_ledger_html_redacted_hides_values_and_shows_page_diff_summaries(tmp_path) -> None:
    settings = Settings(database_url=f"sqlite+pysqlite:///{(tmp_path / 'redacted.db').as_posix()}")
    report = {
        "reportMode": "redacted",
        "redacted": True,
        "job": {
            "id": "BJ-20261220-RED",
            "name": "每日电子保单脱敏批核",
            "status": "COMPLETED",
            "trigger": "MANUAL",
            "startedAt": "2026-12-20T01:00:00Z",
            "finishedAt": "2026-12-20T01:01:00Z",
            "durationMs": 60000,
        },
        "summary": {
            "totalPolicies": 2,
            "comparedPolicies": 2,
            "passPolicies": 1,
            "consistentPolicies": 1,
            "failPolicies": 1,
            "inconsistentPolicies": 1,
            "reviewRequiredPolicies": 0,
            "incompletePolicies": 0,
            "abnormalPolicies": 0,
            "failedPolicies": 0,
            "skippedPolicies": 0,
            "interruptedPolicies": 0,
            "totalCoreFieldsChecked": 4,
            "diffCoreFields": 1,
        },
        "policies": [
            {
                "policyNo": "POL-RED-001",
                "itemId": "BI-R1",
                "verificationRecordId": "VR-R1",
                "contractName": "传家宝终身寿险",
                "executionStatus": "SUCCESS",
                "finalVerdict": "PASS",
                "finalVerdictLabel": "一致",
                "coreFieldSummary": {"total": 2, "matched": 2, "diff": 0, "exempted": 0},
                "coreFields": [
                    {"fieldKey": "ContNo", "fieldLabel": "保单号", "oldValue": "SECRET_VAL_1", "newValue": "SECRET_VAL_1", "consistent": True, "status": "MATCH", "rawStatus": "MATCH", "exempted": False, "oldPage": 1, "newPage": 1},
                    {"fieldKey": "Amnt", "fieldLabel": "基本保额", "oldValue": "999888", "newValue": "999888", "consistent": True, "status": "MATCH", "rawStatus": "MATCH", "exempted": False, "oldPage": 1, "newPage": 1},
                ],
                "diffCoreFields": [],
                "diffPageCount": 0,
                "pageDiffSummaries": [],
                "oldPageCount": 6,
                "newPageCount": 6,
                "durationMs": 1200,
            },
            {
                "policyNo": "POL-RED-002",
                "itemId": "BI-R2",
                "verificationRecordId": "VR-R2",
                "contractName": "鑫享年金保险",
                "executionStatus": "SUCCESS",
                "finalVerdict": "FAIL",
                "finalVerdictLabel": "不一致",
                "coreFieldSummary": {"total": 2, "matched": 1, "diff": 1, "exempted": 0},
                "coreFields": [
                    {"fieldKey": "ContNo", "fieldLabel": "保单号", "oldValue": "SECRET_POL_2", "newValue": "SECRET_POL_2", "consistent": True, "status": "MATCH", "rawStatus": "MATCH", "exempted": False, "oldPage": 1, "newPage": 1},
                    {"fieldKey": "Amnt", "fieldLabel": "基本保额", "oldValue": "123456.78", "newValue": "654321.00", "consistent": False, "status": "BOTH_DIFF", "rawStatus": "BOTH_DIFF", "exempted": False, "oldPage": 2, "newPage": 2},
                ],
                "diffCoreFields": [
                    {"fieldKey": "Amnt", "fieldLabel": "基本保额", "consistent": False, "status": "BOTH_DIFF", "rawStatus": "BOTH_DIFF", "exempted": False, "oldPage": 2, "newPage": 2},
                ],
                "diffPageCount": 2,
                "pageDiffSummaries": [
                    {
                        "pageLabel": "第 2 页",
                        "oldPage": 2,
                        "newPage": 2,
                        "diffCount": 2,
                        "highRiskCount": 1,
                        "categories": ["文字内容差异", "表格结构/单元格差异"],
                        "affectedFields": ["基本保额"],
                        "description": "共 2 处差异（含高风险 1 处）：文字内容差异 1 处、表格结构/单元格差异 1 处；涉及字段：基本保额",
                    },
                    {
                        "pageLabel": "第 5 页",
                        "oldPage": 5,
                        "newPage": 5,
                        "diffCount": 1,
                        "highRiskCount": 0,
                        "categories": ["排版/样式差异"],
                        "affectedFields": [],
                        "description": "共 1 处差异：排版/样式差异 1 处",
                    },
                ],
                "oldPageCount": 8,
                "newPageCount": 8,
                "durationMs": 2400,
            },
        ],
    }

    html = build_batch_ledger_html(settings, report, redacted=True).decode("utf-8")
    assert "脱敏版" in html
    assert "是否一致结论" in html
    assert "差异页说明（共 2 个差异页" in html
    assert "第 2 页" in html
    assert "第 5 页" in html
    assert "文字内容差异" in html
    assert "全文档无差异页" in html
    # Zero raw field values leaked into redacted HTML
    for secret in ("SECRET_VAL_1", "999888", "SECRET_POL_2", "123456.78", "654321.00"):
        assert secret not in html


def test_batch_report_api_redacted_json_and_ledger_html(tmp_path) -> None:
    settings = Settings(database_url=f"sqlite+pysqlite:///{(tmp_path / 'api_red.db').as_posix()}")
    app = create_app(settings)
    with TestClient(app) as client:
        SessionLocal = sessionmaker(bind=app.state.engine, future=True)
        with SessionLocal() as session:
            now = datetime.now(timezone.utc)
            rec = VerificationRecordRow(
                id="VR-RED-1",
                policy_no="POL-API-RED-1",
                product_name="测试人寿保单",
                mode="DUAL_PDF",
                reviewer="系统批量核验",
                verdict="存在异常",
                stats={"totalChecks": 2, "matchedCount": 1, "diffCount": 1, "blockerCount": 1, "exemptedCount": 0},
                vision_models_used=[],
                top_diffs_summary=[],
                checks_snapshot=[
                    {"fieldKey": "ContNo", "fieldLabel": "保单号", "oldPdfValue": "POL-API-RED-1", "newPdfValue": "POL-API-RED-1", "status": "MATCH", "oldPage": 1, "newPage": 1},
                    {"fieldKey": "Prem", "fieldLabel": "保险费", "oldPdfValue": "88888.88", "newPdfValue": "99999.99", "status": "BOTH_DIFF", "oldPage": 3, "newPage": 3},
                ],
                compare_diffs_snapshot=[
                    {"id": "D1", "fieldKey": "Prem", "fieldLabel": "保险费", "diffType": "text", "risk": "high", "oldPage": 3, "newPage": 3, "oldText": "88888.88", "newText": "99999.99"},
                    {"id": "D2", "diffType": "table", "risk": "medium", "oldPage": 6, "newPage": 6, "oldText": "旧表内容", "newText": "新表内容"},
                ],
                created_at=now,
                updated_at=now,
            )
            job = BatchJobRow(
                id="BJ-API-RED-1",
                name="脱敏API测试批次",
                status="COMPLETED",
                trigger="MANUAL",
                actor="tester",
                s3_prefix="pdf/",
                created_at=now,
                updated_at=now,
                started_at=now,
                finished_at=now,
            )
            item = BatchJobItemRow(
                id="BI-API-RED-1",
                job_id=job.id,
                policy_no="POL-API-RED-1",
                status="SUCCESS",
                verification_record_id=rec.id,
                contract_name="测试人寿保单",
                old_page_count=6,
                new_page_count=6,
                created_at=now,
                updated_at=now,
                finished_at=now,
            )
            session.add_all([rec, job])
            session.flush()
            session.add(item)
            session.commit()

        # 1. Redacted JSON endpoint
        resp_json = client.get("/api/v1/batch/jobs/BJ-API-RED-1/report?redacted=true")
        assert resp_json.status_code == 200
        rep = resp_json.json()["data"]["report"]
        assert rep["redacted"] is True
        assert rep["reportMode"] == "redacted"
        pol = rep["policies"][0]
        assert pol["diffPageCount"] == 2
        assert len(pol["pageDiffSummaries"]) == 2
        assert pol["pageDiffSummaries"][0]["pageLabel"] == "第 3 页"
        assert pol["pageDiffSummaries"][1]["pageLabel"] == "第 6 页"
        for cf in pol["coreFields"]:
            assert "oldValue" not in cf
            assert "newValue" not in cf
            assert "oldPdfValue" not in cf
            assert "newPdfValue" not in cf
        raw_dump = resp_json.text
        for leaked in ("88888.88", "99999.99", "旧表内容", "新表内容"):
            assert leaked not in raw_dump

        # 2. Redacted JSON download filename
        resp_dl = client.get("/api/v1/batch/jobs/BJ-API-RED-1/report?download=true&redacted=true")
        assert resp_dl.status_code == 200
        assert "batch-report-BJ-API-RED-1-redacted.json" in resp_dl.headers.get("content-disposition", "")

        # 3. Redacted HTML ledger endpoint
        resp_html = client.get("/api/v1/batch/jobs/BJ-API-RED-1/ledger-report?redacted=true")
        assert resp_html.status_code == 200
        assert "batch_ledger_report_BJ-API-RED-1_redacted.html" in resp_html.headers.get("content-disposition", "")
        html_text = resp_html.text
        assert "脱敏版" in html_text
        assert "第 3 页" in html_text
        assert "第 6 页" in html_text
        for leaked in ("88888.88", "99999.99", "旧表内容", "新表内容"):
            assert leaked not in html_text

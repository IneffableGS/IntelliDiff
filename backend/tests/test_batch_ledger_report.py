"""Tests for unified per-batch acceptance ledger HTML report and batch-record export hygiene."""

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
)


def test_batch_ledger_html_is_single_report_without_engine_evidence_section(tmp_path) -> None:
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
            "incompletePolicies": 1,
            "failedPolicies": 1,
            "skippedPolicies": 0,
            "interruptedPolicies": 0,
            "totalCoreFieldsChecked": 4,
            "totalCoreFieldsDiff": 1,
        },
        "policies": [
            {
                "policyNo": "POL-PASS-001",
                "itemId": "BI-1",
                "verificationRecordId": "VR-PASS-1",
                "contractName": "传家宝终身寿险",
                "executionStatus": "SUCCESS",
                "finalVerdict": "PASS",
                "finalVerdictLabel": "校验通过",
                "coreFieldSummary": {"total": 2, "matched": 2, "diff": 0, "exempted": 0},
                "coreFields": [
                    {"fieldKey": "ContNo", "fieldLabel": "保单号", "oldPdfValue": "POL-PASS-001", "newPdfValue": "POL-PASS-001", "status": "MATCH"},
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
                "finalVerdictLabel": "存在差异",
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
                {"id": "DIFF-RAW-1", "diffType": "text", "oldText": "RAW_NOISE", "newText": "RAW_NOISE_2"}
            ],
        }
    }

    html_text = build_batch_ledger_html(settings, report, records_by_id=records_by_id).decode("utf-8")

    # Essential batch & policy information must be present
    for expected in (
        "BJ-20261215-001",
        "每日核心保单批量验收",
        "POL-FAIL-002",
        "POL-PASS-001",
        "POL-ERR-003",
        "基本保额",
        "200000",
        "已通知打印平台核对保额模板",
        "目标 PDF 下载超时 (HTTP 504)",
        "50.0%",
    ):
        assert expected in html_text

    # Risk ordering: FAIL policy must appear before PASS policy in overview table
    assert html_text.index("POL-FAIL-002") < html_text.index("POL-PASS-001")

    # Strictly NO "引擎差异与结构化证据" or raw engine diff noise or external CDN links
    assert "引擎差异与结构化证据" not in html_text
    assert "结构化证据卡" not in html_text
    assert "RAW_NOISE" not in html_text
    assert not re.search(r"https?://", html_text)


def test_batch_records_export_also_omits_engine_evidence_section(tmp_path) -> None:
    settings = Settings(database_url=f"sqlite+pysqlite:///{(tmp_path / 'b.db').as_posix()}")
    batch_rec = {
        "id": "VR-BATCH-1",
        "source": "BATCH",
        "batchItemId": "BI-100",
        "policyNo": "POL-B-1",
        "documentType": "policy_contract",
        "documentKey": "POL-B-1",
        "verdict": "FAIL",
        "reviewer": "系统批量核验",
        "verifyEngine": "rule_fallback",
        "stats": {"matchedCount": 1, "diffCount": 1, "blockerCount": 0, "exemptedCount": 0},
        "checksSnapshot": [
            {"fieldKey": "Amnt", "fieldLabel": "基本保额", "oldPdfValue": "100", "newPdfValue": "200", "status": "BOTH_DIFF"}
        ],
        "compareDiffsSnapshot": [
            {"id": "DIFF-BATCH-1", "diffType": "text", "oldText": "NOISE_A", "newText": "NOISE_B"}
        ],
    }
    html_text = build_export_html(settings, [batch_rec]).decode("utf-8")
    md_text = build_export_markdown([batch_rec]).decode("utf-8")
    assert "引擎差异与结构化证据" not in html_text
    assert "引擎差异与结构化证据" not in md_text
    assert "NOISE_A" not in html_text
    assert "基本保额" in html_text


def test_batch_ledger_report_api_endpoint_returns_html(tmp_path) -> None:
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
        now = datetime.now(timezone.utc)
        with SessionLocal() as sess:
            sess.add(
                BatchJobRow(
                    id="BJ-API-LEDGER-1",
                    created_at=now,
                    updated_at=now,
                    started_at=now,
                    finished_at=now,
                    trigger="MANUAL",
                    status="COMPLETED",
                    name="接口测试批次",
                    total_items=1,
                    success_items=1,
                    failed_items=0,
                )
            )
            sess.flush()
            sess.add(
                VerificationRecordRow(
                    id="VR-API-1",
                    created_at=now,
                    updated_at=now,
                    policy_no="POL-API-001",
                    document_type="policy_contract",
                    document_key="POL-API-001",
                    mode="DUAL_PDF",
                    verdict="PASS",
                    reviewer="admin",
                    source="BATCH",
                    batch_item_id="BI-API-1",
                    verify_engine="rule_fallback",
                    stats={"matchedCount": 1, "diffCount": 0, "blockerCount": 0, "exemptedCount": 0},
                    vision_models_used=[],
                    checks_snapshot=[
                        {"fieldKey": "ContNo", "fieldLabel": "保单号", "oldPdfValue": "POL-API-001", "newPdfValue": "POL-API-001", "status": "MATCH"}
                    ],
                    top_diffs_summary=[],
                )
            )
            sess.add(
                BatchJobItemRow(
                    id="BI-API-1",
                    job_id="BJ-API-LEDGER-1",
                    policy_no="POL-API-001",
                    status="SUCCESS",
                    verification_record_id="VR-API-1",
                    created_at=now,
                    updated_at=now,
                )
            )
            sess.commit()

        resp = client.get("/api/v1/batch/jobs/BJ-API-LEDGER-1/ledger-report")
        assert resp.status_code == 200
        assert "text/html" in resp.headers.get("content-type", "")
        assert "batch_ledger_report_BJ-API-LEDGER-1.html" in resp.headers.get("content-disposition", "")
        assert "POL-API-001" in resp.text
        assert "引擎差异与结构化证据" not in resp.text

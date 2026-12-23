"""Tests for report push: configured pushEmails, no '临时邮箱' wording, HTML/JSON/none formats,
Beijing Time formatting, Layout A rich HTML email body, and core-matrix-only consistency (except missing pages).
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.models.batch import BatchJobItemRow, BatchJobRow
from app.models.records import VerificationRecordRow
from app.services import report_push as report_push_svc


def _seed_record_and_batch(app) -> tuple[str, str]:
    now = datetime.now(timezone.utc)
    rec_id = "VR-20261223-A1B2C3"
    job_id = "BATCH-20261223-PUSH01"
    with app.state.session_factory() as session:
        session.add(
            VerificationRecordRow(
                id=rec_id,
                created_at=now,
                updated_at=now,
                policy_no="8808128327101488",
                product_name="瑞众福临门（少儿3.0版）年金保险（分红型）",
                applicant_name="陈一",
                mode="PDF_PDF",
                reviewer="linbowen",
                verdict="PASS",
                stats={"diffCount": 0, "blockerCount": 0},
                vision_models_used=[],
                checks_snapshot=[
                    {
                        "fieldKey": "RiskName",
                        "fieldLabel": "主险产品名称",
                        "oldPdfValue": "瑞众福临门（少儿3.0版）年金保险（分红型）",
                        "newPdfValue": "瑞众福临门（少儿3.0版）年金保险（分红型）",
                        "status": "MATCH",
                    }
                ],
                top_diffs_summary=[],
                compare_diffs_snapshot=[],
            )
        )
        session.add(
            BatchJobRow(
                id=job_id,
                name="2026-12-23 午间核验批次",
                trigger="MANUAL",
                status="COMPLETED",
                created_at=now,
                updated_at=now,
                total_items=1,
                success_items=1,
                failed_items=0,
            )
        )
        session.flush()
        session.add(
            BatchJobItemRow(
                id="ITEM-PUSH01",
                job_id=job_id,
                policy_no="8808128327101488",
                status="SUCCESS",
                verification_record_id=rec_id,
                created_at=now,
                updated_at=now,
            )
        )
        session.commit()
    return rec_id, job_id


def test_configured_push_emails_and_formats_for_verification_and_batch(tmp_path, monkeypatch):
    app = create_app(
        Settings(
            database_url=f"sqlite+pysqlite:///{tmp_path / 'push.db'}",
            static_dir=str(tmp_path / "missing-dist"),
            batch_schedule_enabled=False,
        )
    )
    sent_mails: list[dict] = []

    def _fake_send_smtp_mail(**kwargs):
        sent_mails.append(kwargs)

    monkeypatch.setattr(report_push_svc, "send_smtp_mail", _fake_send_smtp_mail)

    with TestClient(app) as client:
        rec_id, job_id = _seed_record_and_batch(app)
        # 1. Save configured pushEmails in workbench settings
        put_res = client.put(
            "/api/v1/workbench-settings",
            json={
                "alerts": {
                    "smtpHost": "smtp.ruiinsurance.com",
                    "smtpPort": 465,
                    "smtpUseTls": True,
                    "smtpUsername": "notify@ruiinsurance.com",
                    "recipients": ["duty@ruiinsurance.com"],
                    "pushEmails": ["qa.team@ruiinsurance.com", "QA.TEAM@ruiinsurance.com", "ops@example.com"],
                }
            },
        )
        assert put_res.status_code == 200
        saved_push = put_res.json()["data"]["settings"]["alerts"]["pushEmails"]
        assert saved_push == ["qa.team@ruiinsurance.com", "ops@example.com"]

        # Invalid pushEmail must be rejected
        bad_put = client.put(
            "/api/v1/workbench-settings",
            json={"alerts": {"pushEmails": ["not-an-email"]}},
        )
        assert bad_put.status_code == 400

        # 2. Recipients endpoint exposes configuredPushEmails
        rec_res = client.get("/api/v1/report-pushes/recipients")
        assert rec_res.status_code == 200
        rec_data = rec_res.json()["data"]
        assert rec_data["configuredPushEmails"] == ["qa.team@ruiinsurance.com", "ops@example.com"]

        # 3. Verification record push: HTML, JSON, none
        for fmt, expected_ext in [("html", ".html"), ("json", ".json"), ("none", None)]:
            sent_mails.clear()
            res = client.post(
                "/api/v1/report-pushes",
                json={
                    "reportType": "verification_record",
                    "reportIds": [rec_id],
                    "pushEmails": ["qa.team@ruiinsurance.com"],
                    "reportFormat": fmt,
                    "note": "请优先复核<核心>字段",
                },
            )
            assert res.status_code == 201, res.text
            data = res.json()["data"]
            assert data["recipientCount"] == 1
            assert data["recipients"][0]["username"] == "推送邮箱"
            assert "临时" not in json.dumps(data, ensure_ascii=False)
            assert len(sent_mails) == 1
            body = sent_mails[0]["body"]
            html_body = sent_mails[0].get("html_body") or ""
            assert "临时" not in body
            assert "<!DOCTYPE html>" in html_body
            assert "瑞智核芯 • 智核比对" in html_body
            assert "单份核验报告推送" in html_body
            assert "请优先复核&lt;核心&gt;字段" in html_body
            assert "<script" not in html_body.lower()
            # Beijing Time YYYY-MM-DD HH:mm (24h), no raw ISO-8601 timestamp
            assert re.search(r"推送时间：\d{4}-\d{2}-\d{2} \d{2}:\d{2}（北京时间）", body)
            assert re.search(r"推送时间：\d{4}-\d{2}-\d{2} \d{2}:\d{2}（北京时间）", html_body)
            assert not re.search(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", body)
            assert not re.search(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", html_body)
            atts = sent_mails[0].get("attachments") or []
            if expected_ext is None:
                assert atts == []
                assert "附件说明" not in html_body
            else:
                assert len(atts) == 1
                assert atts[0]["filename"].endswith(expected_ext)
                assert "附件说明" in html_body
                if expected_ext == ".json":
                    parsed = json.loads(atts[0]["content"].decode("utf-8"))
                    assert parsed["count"] == 1
                    assert parsed["records"][0]["id"] == rec_id
                else:
                    assert b"<html" in atts[0]["content"].lower()

        # 4. Batch job push: HTML, JSON, none
        for fmt, expected_ext in [("html", ".html"), ("json", ".json"), ("none", None)]:
            sent_mails.clear()
            res = client.post(
                "/api/v1/report-pushes",
                json={
                    "reportType": "batch_job",
                    "reportIds": [job_id],
                    "pushEmails": ["ops@example.com"],
                    "reportFormat": fmt,
                },
            )
            assert res.status_code == 201, res.text
            assert len(sent_mails) == 1
            html_body = sent_mails[0].get("html_body") or ""
            assert "批量报告推送" in html_body
            assert "2026-12-23 午间核验批次" in html_body
            atts = sent_mails[0].get("attachments") or []
            if expected_ext is None:
                assert atts == []
            else:
                assert len(atts) == 1
                assert atts[0]["filename"].endswith(expected_ext)
                if expected_ext == ".json":
                    parsed = json.loads(atts[0]["content"].decode("utf-8"))
                    assert parsed["job"]["id"] == job_id
                else:
                    assert b"<html" in atts[0]["content"].lower()


def test_push_email_consistency_core_matrix_only_except_missing_pages(tmp_path, monkeypatch):
    assert report_push_svc.format_beijing_datetime(
        datetime(2026, 12, 23, 3, 24, 59, tzinfo=timezone.utc)
    ) == "2026-12-23 11:24"

    app = create_app(
        Settings(
            database_url=f"sqlite+pysqlite:///{tmp_path / 'push_core.db'}",
            static_dir=str(tmp_path / "missing-dist"),
            batch_schedule_enabled=False,
        )
    )
    sent_mails: list[dict] = []
    monkeypatch.setattr(report_push_svc, "send_smtp_mail", lambda **kw: sent_mails.append(kw))

    now = datetime.now(timezone.utc)
    rec_noncore = "VR-20261223-00AA01"
    rec_missing = "VR-20261223-00BB02"
    job_id = "BATCH-20261223-CORE01"

    with TestClient(app) as client:
        with app.state.session_factory() as session:
            # Policy A: all core matrix fields MATCH, but has non-core page text diff -> push email judges 一致
            session.add(
                VerificationRecordRow(
                    id=rec_noncore,
                    created_at=now,
                    updated_at=now,
                    policy_no="P-NONCORE-OK",
                    product_name="瑞众福临门年金保险",
                    mode="PDF_PDF",
                    reviewer="linbowen",
                    verdict="FAIL",
                    old_pdf_page_count=10,
                    new_pdf_page_count=10,
                    stats={"diffCount": 2, "blockerCount": 1},
                    vision_models_used=[],
                    checks_snapshot=[
                        {
                            "fieldKey": "ContNo",
                            "fieldLabel": "保单号",
                            "oldPdfValue": "P-NONCORE-OK",
                            "newPdfValue": "P-NONCORE-OK",
                            "status": "MATCH",
                        }
                    ],
                    top_diffs_summary=[],
                    compare_diffs_snapshot=[
                        {
                            "id": "D-TXT-1",
                            "diffType": "text",
                            "risk": "high",
                            "oldText": "条款说明旧版",
                            "newText": "条款说明新版",
                        }
                    ],
                )
            )
            # Policy B: all core matrix fields MATCH, but has missing page -> push email judges 不一致（缺页）
            session.add(
                VerificationRecordRow(
                    id=rec_missing,
                    created_at=now,
                    updated_at=now,
                    policy_no="P-MISSING-PAGE",
                    product_name="瑞众福临门年金保险",
                    mode="PDF_PDF",
                    reviewer="linbowen",
                    verdict="FAIL",
                    old_pdf_page_count=12,
                    new_pdf_page_count=8,
                    stats={"diffCount": 1, "blockerCount": 1},
                    vision_models_used=[],
                    checks_snapshot=[
                        {
                            "fieldKey": "ContNo",
                            "fieldLabel": "保单号",
                            "oldPdfValue": "P-MISSING-PAGE",
                            "newPdfValue": "P-MISSING-PAGE",
                            "status": "MATCH",
                        }
                    ],
                    top_diffs_summary=[],
                    compare_diffs_snapshot=[
                        {
                            "id": "D-MISS-1",
                            "diffType": "page_structure",
                            "risk": "high",
                            "evidence": {"kind": "page_count_shortage", "oldPageCount": 12, "newPageCount": 8, "missingCount": 4},
                        }
                    ],
                )
            )
            session.add(
                BatchJobRow(
                    id=job_id,
                    name="核心矩阵口径验证批次",
                    trigger="MANUAL",
                    status="COMPLETED",
                    created_at=now,
                    updated_at=now,
                    total_items=2,
                    success_items=2,
                    failed_items=0,
                )
            )
            session.flush()
            session.add_all(
                [
                    BatchJobItemRow(
                        id="ITEM-NONC01",
                        job_id=job_id,
                        policy_no="P-NONCORE-OK",
                        status="SUCCESS",
                        outcome="FAIL",
                        old_page_count=10,
                        new_page_count=10,
                        verification_record_id=rec_noncore,
                        created_at=now,
                        updated_at=now,
                    ),
                    BatchJobItemRow(
                        id="ITEM-MISS02",
                        job_id=job_id,
                        policy_no="P-MISSING-PAGE",
                        status="SUCCESS",
                        outcome="FAIL",
                        old_page_count=12,
                        new_page_count=8,
                        verification_record_id=rec_missing,
                        created_at=now,
                        updated_at=now,
                    ),
                ]
            )
            session.commit()

        client.put(
            "/api/v1/workbench-settings",
            json={
                "alerts": {
                    "smtpHost": "smtp.ruiinsurance.com",
                    "smtpPort": 465,
                    "smtpUseTls": True,
                    "smtpUsername": "notify@ruiinsurance.com",
                    "pushEmails": ["qa@ruiinsurance.com"],
                }
            },
        )

        # Single verification records push
        res_rec = client.post(
            "/api/v1/report-pushes",
            json={
                "reportType": "verification_record",
                "reportIds": [rec_noncore, rec_missing],
                "pushEmails": ["qa@ruiinsurance.com"],
                "reportFormat": "none",
            },
        )
        assert res_rec.status_code == 201, res_rec.text
        rec_body = sent_mails[-1]["body"]
        rec_html = sent_mails[-1]["html_body"]
        assert "P-NONCORE-OK | 瑞众福临门年金保险 | 结论：一致 | 核心字段差异：0" in rec_body
        assert "P-MISSING-PAGE | 瑞众福临门年金保险 | 结论：不一致（缺页） | 核心字段差异：0 | 存在缺页" in rec_body
        assert "不一致（缺页）" in rec_html
        assert "50.0%" in rec_html

        # Batch job push
        res_batch = client.post(
            "/api/v1/report-pushes",
            json={
                "reportType": "batch_job",
                "reportIds": [job_id],
                "pushEmails": ["qa@ruiinsurance.com"],
                "reportFormat": "none",
            },
        )
        assert res_batch.status_code == 201, res_batch.text
        batch_body = sent_mails[-1]["body"]
        batch_html = sent_mails[-1]["html_body"]
        assert "保单 2 份（已比对 2 / 一致 1 / 非一致 1，通过率 50.0%）" in batch_body
        assert "非一致 1 份" in batch_html
        assert "缺页 1 份" in batch_html

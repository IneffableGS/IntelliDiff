"""Tests for report push: configured pushEmails, no '临时邮箱' wording, and HTML/JSON/none formats."""

from __future__ import annotations

import json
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
                },
            )
            assert res.status_code == 201, res.text
            data = res.json()["data"]
            assert data["recipientCount"] == 1
            assert data["recipients"][0]["username"] == "推送邮箱"
            assert "临时" not in json.dumps(data, ensure_ascii=False)
            assert len(sent_mails) == 1
            assert "临时" not in sent_mails[0]["body"]
            atts = sent_mails[0].get("attachments") or []
            if expected_ext is None:
                assert atts == []
            else:
                assert len(atts) == 1
                assert atts[0]["filename"].endswith(expected_ext)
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

from datetime import datetime, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.models.batch import BatchJobItemRow, BatchJobRow
from app.models.records import VerificationRecordRow
from app.services.alert_notify import notify_batch_job_finished
from app.services.batch_report import (
    REPORT_SCOPE,
    REPORT_VERSION,
    build_batch_report,
    build_single_policy_result_payload,
    evaluate_core_fields,
)


def _client(tmp_path):
    app = create_app(
        Settings(
            database_url=f"sqlite+pysqlite:///{tmp_path / 'batch_report.db'}",
            static_dir=str(tmp_path / "missing-dist"),
            batch_schedule_enabled=False,
        )
    )
    return TestClient(app), app


def _seed_job_with_core_checks(app):
    now = datetime.now(timezone.utc)
    session_factory = app.state.session_factory
    with session_factory() as session:
        job = BatchJobRow(
            id="job_core_report_1",
            created_at=now,
            updated_at=now,
            started_at=now,
            finished_at=now,
            trigger="MANUAL",
            status="COMPLETED",
            s3_prefix="pdf-verify/",
            total_items=2,
            success_items=2,
            failed_items=0,
            name="核心字段口径测试批次",
        )
        session.add(job)
        session.flush()

        # Policy 1: core fields match AND document verdict is PASS -> unified finalVerdict is PASS.
        rec1 = VerificationRecordRow(
            id="rec_core_ok",
            created_at=now,
            updated_at=now,
            policy_no="P_CORE_OK",
            mode="PDF_ONLY",
            verdict="PASS",
            reviewer="batch-system",
            source="BATCH_S3",
            stats={"total": 2, "match": 2, "diff": 0},
            vision_models_used=[],
            checks_snapshot=[
                {
                    "fieldKey": "policy_no",
                    "fieldLabel": "保单号",
                    "oldPdfValue": "P_CORE_OK",
                    "newPdfValue": "P_CORE_OK",
                    "status": "MATCH",
                    "exempted": False,
                },
                {
                    "fieldKey": "total_premium",
                    "fieldLabel": "合计保险费",
                    "oldPdfValue": "5000.00",
                    "newPdfValue": "5000.00",
                    "status": "MATCH",
                    "exempted": False,
                },
            ],
            top_diffs_summary=[],
        )
        # Policy 2: core field total_premium differs -> batch report MUST judge INCONSISTENT.
        rec2 = VerificationRecordRow(
            id="rec_core_diff",
            created_at=now,
            updated_at=now,
            policy_no="P_CORE_DIFF",
            mode="PDF_ONLY",
            verdict="FAIL",
            reviewer="batch-system",
            source="BATCH_S3",
            stats={"total": 2, "match": 1, "diff": 1},
            vision_models_used=[],
            checks_snapshot=[
                {
                    "fieldKey": "policy_no",
                    "fieldLabel": "保单号",
                    "oldPdfValue": "P_CORE_DIFF",
                    "newPdfValue": "P_CORE_DIFF",
                    "status": "MATCH",
                    "exempted": False,
                },
                {
                    "fieldKey": "total_premium",
                    "fieldLabel": "合计保险费",
                    "oldPdfValue": "5000.00",
                    "newPdfValue": "5200.00",
                    "status": "BOTH_DIFF",
                    "exempted": False,
                },
            ],
            top_diffs_summary=[],
        )
        session.add_all([rec1, rec2])
        session.flush()

        item1 = BatchJobItemRow(
            id="item_1",
            job_id=job.id,
            policy_no="P_CORE_OK",
            status="SUCCESS",
            verification_record_id=rec1.id,
            outcome="PASS",
            severity="none",
            diff_count=0,
            issue_count=0,
            created_at=now,
            updated_at=now,
            finished_at=now,
        )
        item2 = BatchJobItemRow(
            id="item_2",
            job_id=job.id,
            policy_no="P_CORE_DIFF",
            status="SUCCESS",
            verification_record_id=rec2.id,
            outcome="FAIL",
            severity="blocker",
            diff_count=1,
            issue_count=1,
            created_at=now,
            updated_at=now,
            finished_at=now,
        )
        session.add_all([item1, item2])
        session.commit()


def test_evaluate_core_fields_and_single_policy_payload():
    checks = [
        {
            "fieldKey": "policy_no",
            "fieldLabel": "保单号",
            "oldPdfValue": "P1",
            "newPdfValue": "P1",
            "status": "MATCH",
        },
        {
            "fieldKey": "effective_date",
            "fieldLabel": "合同生效日",
            "oldPdfValue": "2026-01-01",
            "newPdfValue": "2026年01月01日",
            "status": "BOTH_DIFF",
            "exempted": True,
            "exemptReason": "白名单豁免",
        },
        {
            "fieldKey": "non_focus_footer",
            "fieldLabel": "页脚流水号",
            "oldPdfValue": "A",
            "newPdfValue": "B",
            "status": "BOTH_DIFF",
        },
    ]
    ev = evaluate_core_fields(checks, focus_fields=["policy_no", "effective_date"])
    assert ev["consistent"] is True
    assert ev["verdict"] == "CONSISTENT"
    assert ev["verdictLabel"] == "一致"
    assert ev["coreFieldSummary"] == {"total": 2, "matched": 1, "exempted": 1, "diff": 0}

    payload = build_single_policy_result_payload(
        {"id": "rec1", "policyNo": "P1", "verdict": "FAIL", "checksSnapshot": checks},
        focus_fields=["policy_no", "effective_date"],
    )
    assert payload["verdict"] == "FAIL"  # backward compatible full-page verdict
    assert payload["reportScope"] == REPORT_SCOPE
    assert payload["coreFieldVerdict"] == "PASS"
    assert payload["documentVerdict"] == "FAIL"
    assert payload["finalVerdict"] == "FAIL"
    assert payload["alertLevel"] == "P1"
    assert payload["coreFieldsConsistent"] is True
    assert payload["coreFieldsVerdict"] == "CONSISTENT"
    assert payload["batchReport"]["consistent"] is False
    assert payload["batchReport"]["finalVerdict"] == "FAIL"


def test_batch_report_api_json_and_download(tmp_path):
    client, app = _client(tmp_path)
    with client:
        _seed_job_with_core_checks(app)
        res = client.get("/api/v1/batch/jobs/job_core_report_1/report")
        assert res.status_code == 200
        report = res.json()["data"]["report"]
        assert report["reportVersion"] == REPORT_VERSION
        assert report["reportScope"] == REPORT_SCOPE
        assert report["summary"]["totalPolicies"] == 2
        assert report["summary"]["comparedPolicies"] == 2
        assert report["summary"]["consistentPolicies"] == 1
        assert report["summary"]["inconsistentPolicies"] == 1
        assert report["summary"]["consistencyRate"] == 50.0

        by_policy = {p["policyNo"]: p for p in report["policies"]}
        assert by_policy["P_CORE_OK"]["consistent"] is True
        assert by_policy["P_CORE_OK"]["verdict"] == "CONSISTENT"
        assert by_policy["P_CORE_DIFF"]["consistent"] is False
        assert by_policy["P_CORE_DIFF"]["verdict"] == "INCONSISTENT"
        assert len(by_policy["P_CORE_DIFF"]["diffCoreFields"]) == 1

        dl = client.get("/api/v1/batch/jobs/job_core_report_1/report?download=true")
        assert dl.status_code == 200
        assert "application/json" in dl.headers.get("content-type", "")
        assert "batch-report-job_core_report_1.json" in dl.headers.get("content-disposition", "")


def test_notify_batch_job_finished_uses_unified_final_verdict(tmp_path):
    client, app = _client(tmp_path)
    with client:
        client.put(
            "/api/v1/workbench-settings",
            json={
                "alerts": {
                    "enabled": True,
                    "smtpHost": "smtp.example.com",
                    "smtpPort": 587,
                    "smtpUseTls": True,
                    "smtpUsername": "notify@example.com",
                    "smtpPassword": "p",
                    "recipients": ["ops@example.com"],
                }
            },
        )
        now = datetime.now(timezone.utc)
        with app.state.session_factory() as session:
            job = BatchJobRow(
                id="job_core_ok_only",
                created_at=now,
                updated_at=now,
                started_at=now,
                finished_at=now,
                trigger="MANUAL",
                status="COMPLETED",
                total_items=1,
                success_items=1,
                failed_items=0,
            )
            rec = VerificationRecordRow(
                id="rec_only_ok",
                created_at=now,
                updated_at=now,
                policy_no="P_NONCORE_ONLY",
                mode="PDF_ONLY",
                verdict="FAIL",
                reviewer="batch-system",
                source="BATCH_S3",
                stats={"total": 1, "match": 1, "diff": 0},
                vision_models_used=[],
                checks_snapshot=[
                    {
                        "fieldKey": "policy_no",
                        "fieldLabel": "保单号",
                        "oldPdfValue": "P_NONCORE_ONLY",
                        "newPdfValue": "P_NONCORE_ONLY",
                        "status": "MATCH",
                    }
                ],
                top_diffs_summary=[],
            )
            item = BatchJobItemRow(
                id="item_noncore",
                job_id=job.id,
                policy_no="P_NONCORE_ONLY",
                status="SUCCESS",
                verification_record_id=rec.id,
                outcome="FAIL",
                severity="blocker",  # ADR-03: non-core FAIL must trigger unified FAIL & P1 alert
                created_at=now,
                updated_at=now,
                finished_at=now,
            )
            session.add(job)
            session.flush()
            session.add_all([rec, item])
            session.commit()

            report = build_batch_report(session, job, items=[item])
            assert report["summary"]["consistentPolicies"] == 0
            assert report["summary"]["inconsistentPolicies"] == 1
            assert report["summary"]["failPolicies"] == 1
            assert report["policies"][0]["coreFieldVerdict"] == "PASS"
            assert report["policies"][0]["documentVerdict"] == "FAIL"
            assert report["policies"][0]["finalVerdict"] == "FAIL"
            assert report["policies"][0]["alertLevel"] == "P1"

            with patch("app.services.alert_notify.send_smtp_mail") as mocked_mail:
                notify_batch_job_finished(
                    session,
                    app.state.settings,
                    job,
                    [item],
                    batch_report=report,
                )
                mocked_mail.assert_called_once()
                assert "[P1]" in mocked_mail.call_args.kwargs["subject"]
                assert "P_NONCORE_ONLY" in mocked_mail.call_args.kwargs["body"]

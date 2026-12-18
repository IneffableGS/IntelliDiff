from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.services.s3_client import FakeS3Storage
from tests.test_model_scene import pdf


def test_batch_run_scans_hourly_ppf_paths(tmp_path):
    old_dir = tmp_path / "old-contracts"
    old_dir.mkdir()
    local_old_pdf = old_dir / "PN1.pdf"
    local_old_pdf.write_bytes(pdf("1200", "local"))
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        batch_pipeline_mode="legacy_s3_local",
        batch_tmp_dir=str(tmp_path / "batch-tmp"),
        batch_schedule_enabled=False,
        s3_prefix="pdf-verify/",
        s3_new_pdf_root="ppf/new/",
        old_contract_dir=str(old_dir),
        batch_concurrency=1,
    )
    app = create_app(settings)
    fake = FakeS3Storage(prefix="pdf-verify/")
    fake.put("ppf/new/2026/11/18/09/PN1.pdf", pdf("1200", "local"))
    fake.put("ppf/new/2026/11/18/10/PN2.pdf", b"%PDF-1.4")  # 本地没有同号旧合同
    app.state.s3_storage = fake

    with TestClient(app) as client:
        ran = client.post("/api/v1/batch/run", json={"prefix": "ppf/new/2026/11/18/"})
        assert ran.status_code == 200, ran.text
        job = ran.json()["data"]["job"]
        assert job["status"] == "COMPLETED"
        assert job["totalItems"] == 2
        by_policy = {item["policyNo"]: item for item in job["items"]}
        assert by_policy["PN1"]["status"] == "SUCCESS"
        assert by_policy["PN2"]["status"] == "SKIPPED"
        assert by_policy["PN2"]["skipReason"] == "MISSING_OLD"
        # Source PDFs stay in place; result JSON saved under pdf-verify/
        assert local_old_pdf.is_file()
        assert fake.exists("ppf/new/2026/11/18/09/PN1.pdf")
        assert fake.exists("pdf-verify/2026/11/18/PN1/result.json")
        assert not fake.exists("pdf-verify/2026/11/18/PN1/new-platform.pdf")
        assert fake.exists("ppf/new/2026/11/18/10/PN2.pdf")

        # Incremental run (force=False) with unchanged files skips PN1 automatically (only unpaired PN2 remains)
        ran2 = client.post("/api/v1/batch/run", json={"prefix": "ppf/new/2026/11/18/", "force": False})
        assert ran2.status_code == 200, ran2.text
        job2 = ran2.json()["data"]["job"]
        assert job2["configJson"]["unchangedSkippedCount"] == 1
        assert [it["policyNo"] for it in job2["items"]] == ["PN2"]

        # Updating S3 new PDF triggers re-comparison of PN1 on third run
        fake.put("ppf/new/2026/11/18/09/PN1.pdf", pdf("2400", "local"))
        ran3 = client.post("/api/v1/batch/run", json={"prefix": "ppf/new/2026/11/18/"})
        assert ran3.status_code == 200, ran3.text
        job3 = ran3.json()["data"]["job"]
        assert job3["configJson"]["unchangedSkippedCount"] == 0
        assert {it["policyNo"]: it["status"] for it in job3["items"]} == {
            "PN1": "SUCCESS",
            "PN2": "SKIPPED",
        }

        # Enabling schedule exposes nextScheduledAt and s3VerifyPrefix in /api/v1/batch/health
        client.put("/api/v1/workbench-settings", json={"scheduleEnabled": True, "scheduleTime": "10:00"})
        health = client.get("/api/v1/batch/health").json()["data"]
        assert health["scheduleEnabled"] is True
        assert health["nextScheduledAt"] is not None
        assert health["s3VerifyPrefix"] == "pdf-verify/"


def test_final_verify_endpoint_rules_fallback():
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        batch_schedule_enabled=False,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        res = client.post(
            "/api/v1/pdf/final-verify",
            json={
                "policyNo": "PN1",
                "focusFields": ["ContNo"],
                "checksSnapshot": [
                    {
                        "fieldKey": "ContNo",
                        "fieldLabel": "保单合同号",
                        "xmlValue": "PN1",
                        "oldPdfValue": "PN1",
                        "newPdfValue": "PN1",
                        "status": "MATCH",
                        "note": "",
                    }
                ],
            },
        )
        assert res.status_code == 200
        body = res.json()["data"]["finalVerify"]
        assert body["verdict"] == "PENDING_RETEST"
        assert not body["aiUsed"]
        assert body["focusFields"] == ["ContNo"]


def test_batch_run_returns_503_when_s3_not_configured():
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        batch_schedule_enabled=False,
    )
    app = create_app(settings)
    app.state.s3_storage = FakeS3Storage(configured=False)
    with TestClient(app) as client:
        response = client.post("/api/v1/batch/run", json={})
        assert response.status_code == 503


def test_health_distinguishes_enabled_schedule_from_running_scheduler(monkeypatch):
    from app.services import batch_scheduler

    def fail_start(*args, **kwargs):
        raise RuntimeError("scheduler startup test failure")

    monkeypatch.setattr(batch_scheduler, "apply_schedule", fail_start)
    app = create_app(Settings(batch_schedule_enabled=True, compare_worker_prewarm=False))
    with TestClient(app) as client:
        state = client.get("/api/v1/health").json()["data"]["batchScheduler"]
        assert state["scheduleEnabled"] is True
        assert state["schedulerRunning"] is False
        assert state["nextScheduledAt"] is None
        assert state["lastFailureCode"] == "scheduler_start_failed"
        detail = client.get("/api/v1/batch/health").json()["data"]
        assert detail["nextScheduledAt"] is None


def test_trigger_database_error_has_safe_actionable_response(monkeypatch):
    from sqlalchemy.exc import OperationalError
    from app.api.v1 import batch

    def fail_trigger(*args, **kwargs):
        raise OperationalError("INSERT VALUES ('private-test-value')", None, OSError())

    monkeypatch.setattr(batch, "run_batch", fail_trigger)
    app = create_app(Settings(compare_worker_prewarm=False))
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post("/api/v1/batch/run", json={})
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "batch_persistence_failed"
        assert "private-test-value" not in response.text

"""Regression tests for batch DB resilience: ensure_settings savepoint, two-phase pagination, and SQLAlchemyError diagnostics."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.main import create_app
from app.models.batch import BatchJobItemRow, BatchJobRow
from app.models.workbench_settings import WorkbenchSettingsRow
from app.services.workbench_settings import SETTINGS_ID, ensure_settings


def test_ensure_settings_swallows_opportunistic_upgrade_db_lock_without_503(tmp_path, monkeypatch):
    app = create_app(
        Settings(
            database_url=f"sqlite+pysqlite:///{tmp_path / 'resilience.db'}",
            static_dir=str(tmp_path / "missing-dist"),
            batch_schedule_enabled=False,
        )
    )
    with TestClient(app) as client:
        # Seed legacy untouched row (08:00 / 60m) that triggers opportunistic upgrade in ensure_settings()
        with app.state.session_factory() as s:
            row = s.get(WorkbenchSettingsRow, SETTINGS_ID)
            assert row is not None
            row.schedule_time = "08:00"
            row.schedule_interval_minutes = 60
            s.commit()

        # Simulate transient InnoDB lock wait (errno 1205) during opportunistic flush
        with app.state.session_factory() as s:
            orig_flush = s.flush

            def _boom_flush(*args, **kwargs):
                raise OperationalError(
                    "UPDATE workbench_settings ...",
                    {},
                    Exception(1205, "Lock wait timeout exceeded"),
                )

            monkeypatch.setattr(s, "flush", _boom_flush)
            row = ensure_settings(s, app.state.settings)
            assert row is not None
            assert row.id == SETTINGS_ID
            monkeypatch.setattr(s, "flush", orig_flush)

        # GET /api/v1/batch/health and /api/v1/workbench-settings both stay 200
        assert client.get("/api/v1/batch/health").status_code == 200
        assert client.get("/api/v1/workbench-settings").status_code == 200


def test_batch_two_phase_pagination_and_classified_503_diagnostics(tmp_path, monkeypatch):
    app = create_app(
        Settings(
            database_url=f"sqlite+pysqlite:///{tmp_path / 'batch_page.db'}",
            static_dir=str(tmp_path / "missing-dist"),
            batch_schedule_enabled=False,
        )
    )
    with TestClient(app) as client:
        now = datetime.now(timezone.utc)
        with app.state.session_factory() as s:
            for idx in range(3):
                jid = f"BATCH-TEST-00{idx + 1}"
                s.add(
                    BatchJobRow(
                        id=jid,
                        name=f"测试批次 {idx + 1}",
                        trigger="MANUAL",
                        status="COMPLETED",
                        created_at=now + timedelta(minutes=idx),
                        updated_at=now + timedelta(minutes=idx),
                        duration_ms=(idx + 1) * 1000,
                        total_items=2,
                        success_items=2,
                    )
                )
            s.flush()
            for p_idx in range(2):
                s.add(
                    BatchJobItemRow(
                        id=f"ITEM-TEST-{p_idx + 1}",
                        job_id="BATCH-TEST-003",
                        policy_no=f"88080000000{2 - p_idx}",
                        status="SUCCESS",
                        created_at=now,
                        updated_at=now,
                    )
                )
            s.commit()

        # Verify two-phase pagination preserves exact DESC order on /jobs and /ledger-reports
        res = client.get("/api/v1/batch/jobs?sortBy=createdAt&sortOrder=desc&limit=2&offset=0")
        assert res.status_code == 200
        jobs = res.json()["data"]["jobs"]
        assert [j["id"] for j in jobs] == ["BATCH-TEST-003", "BATCH-TEST-002"]

        items_res = client.get("/api/v1/batch/jobs/BATCH-TEST-003/items?sortBy=policyNo&sortOrder=asc&limit=10")
        assert items_res.status_code == 200
        items = items_res.json()["data"]["items"]
        assert [i["policyNo"] for i in items] == ["880800000001", "880800000002"]

        ledger_res = client.get("/api/v1/batch/ledger-reports?limit=2&offset=0")
        assert ledger_res.status_code == 200
        assert len(ledger_res.json()["data"]["reports"]) == 2

        # Verify global SQLAlchemyError handler classifies MySQL errno 1038 clearly
        from app.api.v1 import batch as batch_api

        def _raise_1038(*_args, **_kwargs):
            raise OperationalError(
                "SELECT ...",
                {},
                Exception(1038, "Out of sort memory, consider increasing server sort buffer size"),
            )

        monkeypatch.setattr(batch_api, "_clamp_limit", _raise_1038)
        err_res = client.get("/api/v1/batch/jobs")
        assert err_res.status_code == 503
        err_body = err_res.json()["error"]
        assert err_body["code"] == "database_unavailable"
        assert "1038" in err_body["message"]
        assert err_body["details"][0]["category"] == "mysql_sort_memory"

        # Verify errno 1406 surfaces the exact column name for instant root-cause triage
        def _raise_1406(*_args, **_kwargs):
            raise OperationalError(
                "UPDATE ...",
                {},
                Exception(1406, "Data too long for column 'schedule_time' at row 1"),
            )

        monkeypatch.setattr(batch_api, "_clamp_limit", _raise_1406)
        err1406 = client.get("/api/v1/batch/jobs")
        assert err1406.status_code == 503
        e1406_body = err1406.json()["error"]
        assert e1406_body["code"] == "database_unavailable"
        assert "schedule_time" in e1406_body["message"]
        assert e1406_body["details"][0]["column"] == "schedule_time"


def test_ensure_settings_skips_auto_upgrade_when_mysql_column_too_short(tmp_path, monkeypatch):
    from app.services import workbench_settings as ws_svc

    app = create_app(
        Settings(
            database_url=f"sqlite+pysqlite:///{tmp_path / 'short_col.db'}",
            static_dir=str(tmp_path / "missing-dist"),
            batch_schedule_enabled=False,
        )
    )
    with TestClient(app) as client:
        with app.state.session_factory() as s:
            row = s.get(WorkbenchSettingsRow, SETTINGS_ID)
            assert row is not None
            row.schedule_time = "08:00"
            row.schedule_interval_minutes = 60
            s.commit()

        monkeypatch.setattr(ws_svc, "_get_schedule_time_column_length", lambda _s: 5)
        with app.state.session_factory() as s:
            row = ensure_settings(s, app.state.settings)
            assert row.schedule_time == "08:00"
            assert row.schedule_interval_minutes == 60
        assert client.get("/api/v1/batch/health").status_code == 200

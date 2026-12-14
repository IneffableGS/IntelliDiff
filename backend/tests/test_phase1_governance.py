from __future__ import annotations

import os
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.main import create_app
from app.models.records import VerificationRecordRow
from app.services.records import to_api
from app.services.schema_migrate import ensure_schema


def _op_header(name: str, token: str = "") -> dict[str, str]:
    headers = {"X-Operator-Name": urllib.parse.quote(name)}
    if token:
        headers["X-Admin-Token"] = token
    return headers


def test_legacy_sqlite_migration_adds_phase1_columns_and_audit_table(tmp_path):
    db = tmp_path / "legacy-phase1.db"
    engine = create_engine(f"sqlite+pysqlite:///{db.as_posix()}")
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE verification_records (
                  id VARCHAR(32) PRIMARY KEY,
                  created_at DATETIME NOT NULL,
                  updated_at DATETIME NOT NULL,
                  policy_no VARCHAR(200) NOT NULL,
                  prt_no VARCHAR(200) NOT NULL DEFAULT '',
                  product_name VARCHAR(200) NOT NULL DEFAULT '',
                  applicant_name VARCHAR(200) NOT NULL DEFAULT '',
                  mode VARCHAR(32) NOT NULL,
                  xml_file_name VARCHAR(200) NOT NULL DEFAULT '',
                  old_pdf_file_name VARCHAR(200) NOT NULL DEFAULT '',
                  old_pdf_page_count INTEGER NOT NULL DEFAULT 0,
                  new_pdf_file_name VARCHAR(200) NOT NULL DEFAULT '',
                  new_pdf_page_count INTEGER NOT NULL DEFAULT 0,
                  verdict VARCHAR(32) NOT NULL,
                  reviewer VARCHAR(200) NOT NULL,
                  notes TEXT NOT NULL DEFAULT '',
                  source VARCHAR(32) NOT NULL DEFAULT 'MANUAL',
                  batch_item_id VARCHAR(32),
                  stats JSON NOT NULL,
                  vision_models_used JSON NOT NULL,
                  checks_snapshot JSON NOT NULL,
                  top_diffs_summary JSON NOT NULL
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE workbench_settings (
                  id VARCHAR(32) PRIMARY KEY,
                  updated_at DATETIME NOT NULL,
                  focus_fields JSON NOT NULL,
                  schedule_enabled BOOLEAN NOT NULL DEFAULT 0,
                  schedule_time VARCHAR(5) NOT NULL DEFAULT '08:00',
                  scan_prefix VARCHAR(300) NOT NULL DEFAULT '',
                  alerts_json TEXT NOT NULL DEFAULT '{}'
                )
                """
            )
        )

    ensure_schema(engine)
    # Idempotent second run should succeed without error
    ensure_schema(engine)

    insp = inspect(engine)
    assert "audit_logs" in set(insp.get_table_names())
    vr_cols = {c["name"] for c in insp.get_columns("verification_records")}
    ws_cols = {c["name"] for c in insp.get_columns("workbench_settings")}
    assert {"verify_engine", "deleted_at", "deleted_by"} <= vr_cols
    assert "file_retention_days" in ws_cols

    now = datetime.now(timezone.utc)
    with Session(engine) as session:
        legacy_row = VerificationRecordRow(
            id="VR-20261124-LEGACY",
            created_at=now,
            updated_at=now,
            policy_no="POL-LEGACY-1",
            mode="THREE_WAY_REAL",
            verdict="PASS",
            reviewer="老系统复核",
            stats={},
            vision_models_used=["AI 基座终验"],
            checks_snapshot=[],
            top_diffs_summary=[],
        )
        session.add(legacy_row)
        session.commit()
        api_obj = to_api(session.get(VerificationRecordRow, "VR-20261124-LEGACY"))
        assert api_obj["verifyEngine"] == "ai_final"
        assert api_obj["deletedAt"] is None


def test_soft_delete_restore_verify_engine_and_audit_logs(tmp_path):
    app = create_app(
        Settings(
            database_url=f"sqlite+pysqlite:///{(tmp_path / 'gov.db').as_posix()}",
            static_dir=str(tmp_path / "missing-dist"),
            batch_schedule_enabled=False,
        )
    )
    with TestClient(app) as client:
        created = client.post(
            "/api/v1/verification-records",
            headers=_op_header("王敏 (17018690)"),
            json={
                "policyNo": "POL-GOV-001",
                "verdict": "PENDING_RETEST",
                "mode": "THREE_WAY_REAL",
                "verifyEngine": "local_ocr_preview",
                "reviewer": "王敏",
                "notes": "纯图片页本地预览",
                "stats": {"totalChecks": 10, "matchedCount": 9, "diffCount": 1},
                "checksSnapshot": [],
                "topDiffsSummary": [],
            },
        )
        assert created.status_code == 201
        rec = created.json()["data"]["record"]
        assert rec["verifyEngine"] == "local_ocr_preview"

        # Soft delete
        deleted = client.delete(
            f"/api/v1/verification-records/{rec['id']}",
            headers=_op_header("李华 (17019999)"),
        )
        assert deleted.status_code == 200
        assert deleted.json()["data"]["record"]["deletedBy"] == "李华 (17019999)"

        # Active listing hides soft-deleted records, trash listing reveals them
        active = client.get("/api/v1/verification-records")
        assert active.status_code == 200
        assert active.json()["data"]["total"] == 0
        assert active.json()["data"]["trashedCount"] == 1

        trash = client.get("/api/v1/verification-records", params={"deleted": "only"})
        assert trash.status_code == 200
        assert trash.json()["data"]["total"] == 1
        assert trash.json()["data"]["records"][0]["id"] == rec["id"]

        # Detail requires includeDeleted=true once deleted
        assert client.get(f"/api/v1/verification-records/{rec['id']}").status_code == 404
        assert (
            client.get(
                f"/api/v1/verification-records/{rec['id']}",
                params={"includeDeleted": "true"},
            ).status_code
            == 200
        )

        # Restore via /api/v1/records/{id}/restore
        restored = client.post(
            f"/api/v1/records/{rec['id']}/restore",
            headers=_op_header("张主管 (17010001)"),
        )
        assert restored.status_code == 200
        assert restored.json()["data"]["restored"] is True
        assert restored.json()["data"]["record"]["deletedAt"] is None

        # Record is back in active list
        after = client.get("/api/v1/verification-records")
        assert after.json()["data"]["total"] == 1
        assert after.json()["data"]["trashedCount"] == 0

        # Export audit event
        exp = client.post(
            "/api/v1/audit-logs/export-event",
            headers=_op_header("王敏 (17018690)"),
            json={"count": 1, "policyNos": ["POL-GOV-001"], "format": "markdown"},
        )
        assert exp.status_code == 200

        # Query audit logs
        logs_res = client.get("/api/v1/audit-logs")
        assert logs_res.status_code == 200
        logs = logs_res.json()["data"]["logs"]
        actions = [entry["action"] for entry in logs]
        assert "ARCHIVE_RECORD" in actions
        assert "SOFT_DELETE_RECORD" in actions
        assert "RESTORE_RECORD" in actions
        assert "EXPORT_RECORDS" in actions
        soft_del_log = next(entry for entry in logs if entry["action"] == "SOFT_DELETE_RECORD")
        assert soft_del_log["operator"] == "李华 (17019999)"
        assert soft_del_log["targetId"] == "POL-GOV-001"


def test_admin_access_token_optional_gate(tmp_path):
    app = create_app(
        Settings(
            database_url=f"sqlite+pysqlite:///{(tmp_path / 'gate.db').as_posix()}",
            static_dir=str(tmp_path / "missing-dist"),
            batch_schedule_enabled=False,
            admin_access_token="secret-ops-2026",
        )
    )
    with TestClient(app) as client:
        status_res = client.get("/api/v1/system/status")
        assert status_res.status_code == 200
        assert status_res.json()["data"]["adminTokenRequired"] is True

        # Reads stay open
        assert client.get("/api/v1/verification-records").status_code == 200
        assert client.get("/api/v1/audit-logs").status_code == 200

        # ADR-01 / Track S1: static ADMIN_ACCESS_TOKEN universal bypass is abolished;
        # writes without authenticated session (even with legacy X-Admin-Token) return 401 unauthenticated.
        blocked = client.post(
            "/api/v1/verification-records",
            headers=_op_header("无口令操作员"),
            json={"policyNo": "PN-1", "verdict": "PASS", "mode": "THREE_WAY_REAL", "reviewer": "a"},
        )
        assert blocked.status_code == 401
        assert blocked.json()["error"]["code"] == "unauthenticated"

        still_blocked = client.post(
            "/api/v1/verification-records",
            headers=_op_header("静态口令绕过尝试", "secret-ops-2026"),
            json={"policyNo": "PN-1", "verdict": "PASS", "mode": "THREE_WAY_REAL", "reviewer": "静态口令绕过尝试"},
        )
        assert still_blocked.status_code == 401
        assert still_blocked.json()["error"]["code"] == "unauthenticated"


def test_ttl_cleanup_deletes_expired_files_and_preserves_db_records(tmp_path):
    compare_dir = tmp_path / "pdf-compare"
    old_dir = tmp_path / "oldContracts"
    tmp_dir = tmp_path / "batch-tmp"

    old_task = compare_dir / "PC-EXPIRED01"
    fresh_task = compare_dir / "PC-FRESH001"
    old_done = old_dir / "done" / "2026" / "11" / "01" / "PN-EXP"
    fresh_done = old_dir / "done" / "2026" / "11" / "24" / "PN-FRESH"
    old_failed = old_dir / "failed" / "2026" / "11" / "01" / "PN-FAIL"

    for p in (old_task, fresh_task, old_done, fresh_done, old_failed, tmp_dir / "BI-OLD"):
        p.mkdir(parents=True, exist_ok=True)

    expired_compare_pdf = old_task / "old.pdf"
    fresh_compare_pdf = fresh_task / "old.pdf"
    expired_old_pdf = old_done / "old-platform.pdf"
    fresh_old_pdf = fresh_done / "old-platform.pdf"
    expired_failed_pdf = old_failed / "old-platform.pdf"
    expired_tmp_pdf = tmp_dir / "BI-OLD" / "new-platform.pdf"

    for f in (
        expired_compare_pdf,
        fresh_compare_pdf,
        expired_old_pdf,
        fresh_old_pdf,
        expired_failed_pdf,
        expired_tmp_pdf,
    ):
        f.write_bytes(b"%PDF-1.4 sample payload bytes")

    stale_ts = (datetime.now(timezone.utc) - timedelta(days=10)).timestamp()
    for stale_path in (
        expired_compare_pdf,
        old_task,
        expired_old_pdf,
        expired_failed_pdf,
        expired_tmp_pdf,
    ):
        os.utime(stale_path, (stale_ts, stale_ts))

    app = create_app(
        Settings(
            database_url=f"sqlite+pysqlite:///{(tmp_path / 'ttl.db').as_posix()}",
            static_dir=str(tmp_path / "missing-dist"),
            pdf_compare_dir=str(compare_dir),
            old_contract_dir=str(old_dir),
            batch_tmp_dir=str(tmp_dir),
            batch_schedule_enabled=False,
            file_retention_days=7,
        )
    )
    with TestClient(app) as client:
        # Persist DB ledger row first
        created = client.post(
            "/api/v1/verification-records",
            headers=_op_header("清理测试员"),
            json={
                "policyNo": "PN-EXP",
                "verdict": "PASS",
                "mode": "THREE_WAY_REAL",
                "reviewer": "清理测试员",
                "oldPdfFileName": "old-platform.pdf",
                "newPdfFileName": "new-platform.pdf",
            },
        )
        assert created.status_code == 201
        record_id = created.json()["data"]["record"]["id"]

        # Trigger manual cleanup (only cleans pdfCompareDir & batchTmpDir; oldContractDir source PDFs are untouched!)
        cleanup = client.post(
            "/api/v1/system/cleanup-files",
            headers=_op_header("清理测试员"),
        )
        assert cleanup.status_code == 200
        result = cleanup.json()["data"]["result"]
        assert result["retentionDays"] == 7
        assert result["deletedFiles"] == 2
        assert result["freedBytes"] > 0

        # Expired compare/tmp files deleted; ALL files under old_dir preserved intact; DB ledger preserved
        assert not expired_compare_pdf.exists()
        assert not old_task.exists()
        assert not expired_tmp_pdf.exists()
        assert expired_old_pdf.exists()
        assert expired_failed_pdf.exists()
        assert fresh_compare_pdf.exists()
        assert fresh_old_pdf.exists()
        assert old_dir.is_dir()

        still_in_db = client.get(f"/api/v1/verification-records/{record_id}")
        assert still_in_db.status_code == 200

        # Setting retention days to 0 disables scheduler & blocks blind cleanup
        off = client.put(
            "/api/v1/workbench-settings",
            headers=_op_header("清理测试员"),
            json={"fileRetentionDays": 0},
        )
        assert off.status_code == 200
        assert off.json()["data"]["settings"]["fileRetentionDays"] == 0
        assert getattr(app.state, "cleanup_scheduler", None) is None

        blocked = client.post("/api/v1/system/cleanup-files")
        assert blocked.status_code == 400

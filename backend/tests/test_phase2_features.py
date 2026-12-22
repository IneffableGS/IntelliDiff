from __future__ import annotations

import io
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pymupdf
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.main import create_app
from app.models.batch import BatchJobItemRow, BatchJobRow
from app.models.records import VerificationRecordRow
from app.services.file_cleanup import cleanup_expired_local_files
from app.services.ignore_rules import apply_ignore_rules, list_ignore_rules
from app.services.s3_client import FakeS3Storage
from app.services.schema_migrate import ensure_schema


def _pdf_bytes(lines: list[str], *, fontname: str = "helv") -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    y = 72
    for line in lines:
        page.insert_text((60, y), line, fontsize=11, fontname=fontname)
        y += 22
    data = doc.tobytes()
    doc.close()
    return data


def _app_settings(tmp_path: Path, **overrides) -> Settings:
    defaults = {
        "database_url": f"sqlite+pysqlite:///{(tmp_path / 'phase2.db').as_posix()}",
        "batch_pipeline_mode": "legacy_s3_local",
        "static_dir": str(tmp_path / "no-dist"),
        "pdf_compare_dir": str(tmp_path / "pdf-compare"),
        "evidence_dir": str(tmp_path / "evidence"),
        "old_contract_dir": str(tmp_path / "old-contracts"),
        "batch_tmp_dir": str(tmp_path / "batch-tmp"),
        "batch_schedule_enabled": False,
        "file_retention_days": 7,
        "batch_concurrency": 1,
        "s3_prefix": "print-verify/",
        "s3_new_pdf_root": "ppf/new/",
        "s3_old_pdf_root": "ppf/old/",
    }
    defaults.update(overrides)
    return Settings(**defaults)


def test_ignore_rules_crud_field_region_and_final_verify(tmp_path):
    app = create_app(_app_settings(tmp_path))
    with TestClient(app) as client:
        # 1. Create field whitelist rule & coordinate region whitelist rule
        r_field = client.post(
            "/api/v1/ignore-rules",
            headers={"X-Operator-Name": "%E5%BC%A0%E5%A4%8D%E6%A0%B8"},
            json={
                "name": "投保单印刷号豁免",
                "ruleType": "field",
                "templatePrefix": "8600",
                "fieldKey": "PrtNo",
                "reason": "打印系统重新分配印刷号",
            },
        )
        assert r_field.status_code == 201, r_field.text
        field_rule = r_field.json()["data"]["item"]

        r_region = client.post(
            "/api/v1/ignore-rules",
            json={
                "name": "页眉时间戳区域",
                "ruleType": "region",
                "page": 1,
                "x1": 0.05,
                "y1": 0.05,
                "x2": 0.60,
                "y2": 0.25,
                "tolerance": 0.20,
                "reason": "页眉流水区域合法变化",
            },
        )
        assert r_region.status_code == 201, r_region.text
        region_rule = r_region.json()["data"]["item"]

        listed = client.get("/api/v1/ignore-rules")
        assert listed.status_code == 200
        assert listed.json()["data"]["total"] == 2

        def compare_task(policy_no: str) -> str:
            old = _pdf_bytes([f"保险合同编号：{policy_no}", "投保单印刷号：PRINT001", "基本保险金额：10000"], fontname="china-s")
            new = _pdf_bytes([f"保险合同编号：{policy_no}", "投保单印刷号：PRINT002", "基本保险金额：10000"], fontname="china-s")
            response = client.post("/api/v1/pdf-compare/tasks", data={"documentType": "policy_contract"},
                                   files={"old_pdf": ("old.pdf", old), "new_pdf": ("new.pdf", new)})
            assert response.status_code == 201, response.text
            return response.json()["data"]["task"]["id"]

        # ADR-03 / Track D1 hard guard: PRINT001 -> PRINT002 contains numeric token change,
        # so ignore rules MUST NOT exempt or downgrade it to PASS (Fail-Closed).
        fv_match = client.post(
            "/api/v1/pdf/final-verify",
            json={
                "compareTaskId": compare_task("860012345678"),
                "focusFields": ["ContNo", "PrtNo"],
            },
        )
        assert fv_match.status_code == 200
        assert fv_match.json()["data"]["finalVerify"]["verdict"] == "FAIL"
        assert fv_match.json()["data"]["finalVerify"]["exemptedCount"] == 0

        # Non-matching prefix "9900..." does NOT exempt -> FAIL
        fv_other = client.post(
            "/api/v1/pdf/final-verify",
            json={
                "compareTaskId": compare_task("990012345678"),
                "focusFields": ["PrtNo"],
            },
        )
        assert fv_other.status_code == 200
        assert fv_other.json()["data"]["finalVerify"]["verdict"] == "FAIL"

        # Verify pure region + visual tolerance math directly
        factory = sessionmaker(bind=app.state.engine, autoflush=False, autocommit=False)
        with factory() as session:
            from app.services.ignore_rules import get_active_ignore_rules

            active_rules = get_active_ignore_rules(session)
            _, diffs_out, cnt = apply_ignore_rules(
                active_rules,
                policy_no="8600999",
                compare_diffs=[
                    {
                        "id": "DIFF-IN-TEXT",
                        "diffType": "text",
                        "risk": "high",
                        "oldPage": 1,
                        "newPage": 1,
                        "oldText": "2026-11-24",
                        "newText": "2026-11-25",
                        "oldBBox": {"x": 15, "y": 10, "w": 15, "h": 4},
                        "newBBox": {"x": 15, "y": 10, "w": 15, "h": 4},
                    },
                    {
                        "id": "DIFF-IN-VIS-OK",
                        "diffType": "graphic",
                        "risk": "medium",
                        "oldPage": 1,
                        "newPage": 1,
                        "oldBBox": {"x": 20, "y": 12, "w": 10, "h": 5},
                        "newBBox": {"x": 20, "y": 12, "w": 10, "h": 5},
                        "evidence": {"ssimAfter": 0.90},  # delta=0.10 <= tol 0.20
                    },
                    {
                        "id": "DIFF-IN-VIS-TOO-BIG",
                        "diffType": "graphic",
                        "risk": "high",
                        "oldPage": 1,
                        "newPage": 1,
                        "oldBBox": {"x": 20, "y": 12, "w": 10, "h": 5},
                        "newBBox": {"x": 20, "y": 12, "w": 10, "h": 5},
                        "evidence": {"ssimAfter": 0.65},  # delta=0.35 > tol 0.20
                    },
                    {
                        "id": "DIFF-OUTSIDE",
                        "diffType": "numeric",
                        "risk": "high",
                        "oldPage": 1,
                        "newPage": 1,
                        "oldText": "10000",
                        "newText": "20000",
                        "oldBBox": {"x": 70, "y": 70, "w": 10, "h": 4},
                        "newBBox": {"x": 70, "y": 70, "w": 10, "h": 4},
                    },
                ],
            )
            # ADR-03 / Track D1: date diff (2026-11-24 -> 2026-11-25) is blocked by hard guard;
            # only within-tolerance medium visual diff (DIFF-IN-VIS-OK) inside region is exempted.
            assert cnt == 1
            by_id = {d["id"]: d for d in diffs_out}
            assert not by_id["DIFF-IN-TEXT"].get("exempted")
            assert by_id["DIFF-IN-VIS-OK"].get("exempted") is True
            assert not by_id["DIFF-IN-VIS-TOO-BIG"].get("exempted")
            assert not by_id["DIFF-OUTSIDE"].get("exempted")

        # Toggle disable + delete + audit logs check
        toggled = client.patch(f"/api/v1/ignore-rules/{field_rule['id']}", json={"enabled": False})
        assert toggled.status_code == 200
        assert toggled.json()["data"]["item"]["enabled"] is False

        deleted = client.delete(f"/api/v1/ignore-rules/{region_rule['id']}")
        assert deleted.status_code == 200

        audits = client.get("/api/v1/audit-logs")
        actions = {row["action"] for row in audits.json()["data"]["logs"]}
        assert {"CREATE_IGNORE_RULE", "UPDATE_IGNORE_RULE", "DELETE_IGNORE_RULE"} <= actions


def test_evidence_crop_survives_ttl_cleanup_and_exports_zip_html(tmp_path):
    settings = _app_settings(tmp_path)
    app = create_app(settings)
    old_pdf = _pdf_bytes(["PolicyNo: POL-EVID-01", "Amnt: 100000.00", "Clause: Normal"])
    new_pdf = _pdf_bytes(["PolicyNo: POL-EVID-01", "Amnt: 200000.00", "Clause: Changed"])

    with TestClient(app) as client:
        cmp_res = client.post(
            "/api/v1/pdf-compare/tasks",
            files={
                "old_pdf": ("old.pdf", old_pdf, "application/pdf"),
                "new_pdf": ("new.pdf", new_pdf, "application/pdf"),
            },
        )
        assert cmp_res.status_code == 201, cmp_res.text
        task = cmp_res.json()["data"]["task"]
        task_id = task["id"]

        arch = client.post(
            "/api/v1/verification-records",
            json={
                "policyNo": "POL-EVID-01",
                "verdict": "FAIL",
                "mode": "THREE_WAY_REAL",
                "oldPdfFileName": "old.pdf",
                "oldPdfPageCount": 1,
                "newPdfFileName": "new.pdf",
                "newPdfPageCount": 1,
                "reviewer": "证据员",
                "compareTaskId": task_id,
                "compareDiffsSnapshot": task["diffs"],
                "checksSnapshot": [
                    {
                        "fieldKey": "Amnt",
                        "fieldLabel": "基本保险金额",
                        "xmlValue": "",
                        "oldPdfValue": "100000.00",
                        "newPdfValue": "200000.00",
                        "status": "NEW_PLATFORM_ERR",
                        "note": "金额变更",
                    }
                ],
                "stats": {"totalChecks": 1, "matchedCount": 0, "diffCount": 1, "blockerCount": 1},
            },
        )
        assert arch.status_code == 201, arch.text
        rec = arch.json()["data"]["record"]
        rec_id = rec["id"]

        crop_rel = rec["checksSnapshot"][0].get("evidenceNewPath")
        assert crop_rel and crop_rel.startswith(f"{rec_id}/")
        assert (Path(settings.evidence_dir) / crop_rel).is_file()

        # Simulate TTL cleanup deleting original pdf-compare task PDFs in the future
        future = datetime.now(timezone.utc) + timedelta(days=30)
        clean_res = cleanup_expired_local_files(settings, retention_days=7, now=future)
        assert clean_res["deletedFiles"] >= 2
        assert not (Path(settings.pdf_compare_dir) / task_id / "old.pdf").exists()

        # Evidence image survives TTL cleanup and serves cleanly
        assert (Path(settings.evidence_dir) / crop_rel).is_file()
        img_res = client.get(f"/api/v1/evidence/{crop_rel}")
        assert img_res.status_code == 200
        assert img_res.headers["content-type"] in {"image/webp", "image/png"}
        assert len(img_res.content) > 100

        # Export ZIP & HTML including evidence crops
        zip_res = client.post("/api/v1/records/export", json={"recordIds": [rec_id], "format": "zip"})
        assert zip_res.status_code == 200
        assert zip_res.headers["content-type"] == "application/zip"
        with zipfile.ZipFile(io.BytesIO(zip_res.content)) as zf:
            names = zf.namelist()
            assert "index.html" in names
            assert "verification_records.csv" in names
            assert any(name.startswith(f"evidence/{rec_id}/") for name in names)

        html_res = client.post("/api/v1/records/export", json={"recordIds": [rec_id], "format": "html"})
        assert html_res.status_code == 200
        html_body = html_res.text
        assert "data:image/" in html_body
        assert "POL-EVID-01" in html_body


def test_multi_round_tracking_and_round_diff_closure(tmp_path):
    app = create_app(_app_settings(tmp_path))
    with TestClient(app) as client:
        # Round 1: FAIL (Amnt + PayYears differing)
        r1 = client.post(
            "/api/v1/verification-records",
            json={
                "policyNo": "POL-RND-01",
                "verdict": "FAIL",
                "mode": "THREE_WAY_REAL",
                "reviewer": "复核员",
                "stats": {"totalChecks": 3, "matchedCount": 1, "diffCount": 2, "blockerCount": 1},
                "checksSnapshot": [
                    {"fieldKey": "ContNo", "fieldLabel": "保单合同号", "xmlValue": "", "oldPdfValue": "POL-RND-01", "newPdfValue": "POL-RND-01", "status": "MATCH", "note": ""},
                    {"fieldKey": "Amnt", "fieldLabel": "基本保险金额", "xmlValue": "", "oldPdfValue": "10000", "newPdfValue": "20000", "status": "NEW_PLATFORM_ERR", "note": ""},
                    {"fieldKey": "PayYears", "fieldLabel": "交费期间", "xmlValue": "", "oldPdfValue": "10年", "newPdfValue": "20年", "status": "NEW_PLATFORM_ERR", "note": ""},
                ],
            },
        ).json()["data"]["record"]
        assert r1["roundNo"] == 1
        assert r1["previousRecordId"] is None

        # Round 2: FAIL (Amnt fixed! PayYears still open, BnfNames new diff)
        r2 = client.post(
            "/api/v1/verification-records",
            json={
                "policyNo": "POL-RND-01",
                "verdict": "FAIL",
                "mode": "THREE_WAY_REAL",
                "reviewer": "复核员",
                "stats": {"totalChecks": 4, "matchedCount": 2, "diffCount": 2, "blockerCount": 0},
                "checksSnapshot": [
                    {"fieldKey": "ContNo", "fieldLabel": "保单合同号", "xmlValue": "", "oldPdfValue": "POL-RND-01", "newPdfValue": "POL-RND-01", "status": "MATCH", "note": ""},
                    {"fieldKey": "Amnt", "fieldLabel": "基本保险金额", "xmlValue": "", "oldPdfValue": "10000", "newPdfValue": "10000", "status": "MATCH", "note": ""},
                    {"fieldKey": "PayYears", "fieldLabel": "交费期间", "xmlValue": "", "oldPdfValue": "10年", "newPdfValue": "20年", "status": "NEW_PLATFORM_ERR", "note": ""},
                    {"fieldKey": "BnfNames", "fieldLabel": "身故受益人", "xmlValue": "", "oldPdfValue": "法定", "newPdfValue": "张三", "status": "NEW_PLATFORM_ERR", "note": ""},
                ],
            },
        ).json()["data"]["record"]
        assert r2["roundNo"] == 2
        assert r2["previousRecordId"] == r1["id"]

        diff2 = client.get(f"/api/v1/verification-records/{r2['id']}/round-diff")
        assert diff2.status_code == 200
        comp = diff2.json()["data"]["comparison"]
        assert comp["previousRoundNo"] == 1
        assert {x["fieldKey"] for x in comp["fixed"]} == {"Amnt"}
        assert {x["fieldKey"] for x in comp["persisting"]} == {"PayYears"}
        assert {x["fieldKey"] for x in comp["new"]} == {"BnfNames"}

        # Round 3: PASS (all fixed)
        r3 = client.post(
            "/api/v1/verification-records",
            json={
                "policyNo": "POL-RND-01",
                "verdict": "PASS",
                "mode": "THREE_WAY_REAL",
                "reviewer": "复核员",
                "stats": {"totalChecks": 4, "matchedCount": 4, "diffCount": 0, "blockerCount": 0},
                "checksSnapshot": [
                    {"fieldKey": "ContNo", "fieldLabel": "保单合同号", "xmlValue": "", "oldPdfValue": "POL-RND-01", "newPdfValue": "POL-RND-01", "status": "MATCH", "note": ""},
                    {"fieldKey": "Amnt", "fieldLabel": "基本保险金额", "xmlValue": "", "oldPdfValue": "10000", "newPdfValue": "10000", "status": "MATCH", "note": ""},
                    {"fieldKey": "PayYears", "fieldLabel": "交费期间", "xmlValue": "", "oldPdfValue": "10年", "newPdfValue": "10年", "status": "MATCH", "note": ""},
                    {"fieldKey": "BnfNames", "fieldLabel": "身故受益人", "xmlValue": "", "oldPdfValue": "法定", "newPdfValue": "法定", "status": "MATCH", "note": ""},
                ],
            },
        ).json()["data"]["record"]
        assert r3["roundNo"] == 3
        assert r3["previousRecordId"] == r2["id"]

        latest_all = client.get("/api/v1/verification-records", params={"latestOnly": "true"}).json()["data"]
        assert latest_all["total"] == 1
        assert latest_all["records"][0]["id"] == r3["id"]

        # Filtering latestOnly + FAIL should return 0 because Round 3 PASSED
        latest_fail = client.get(
            "/api/v1/verification-records",
            params={"latestOnly": "true", "verdict": "FAIL"},
        ).json()["data"]
        assert latest_fail["total"] == 0


def test_batch_dual_s3_and_cross_run_repair_and_resume(tmp_path):
    settings = _app_settings(tmp_path, old_s3_prefix="ppf/old/", s3_prefix="pdf-verify/")
    app = create_app(settings)
    fake = FakeS3Storage(prefix="pdf-verify/")
    app.state.s3_storage = fake

    pdf_a = _pdf_bytes(["PolicyNo: 20261124001", "Amnt: 10000.00"])
    pdf_b = _pdf_bytes(["PolicyNo: 20261124002", "Amnt: 20000.00"])

    with TestClient(app) as client:
        # 1. Switch workbench settings to S3_PREFIX dual-mode
        put_cfg = client.put(
            "/api/v1/workbench-settings",
            json={"oldSourceMode": "S3_PREFIX", "oldScanPrefix": "ppf/old/"},
        )
        assert put_cfg.status_code == 200
        assert put_cfg.json()["data"]["settings"]["oldSourceMode"] == "S3_PREFIX"

        fake.put("ppf/old/2026/11/24/09/20261124001.pdf", pdf_a)
        fake.put("ppf/new/2026/11/24/09/20261124001.pdf", pdf_a)
        fake.put("ppf/new/2026/11/18/10/20261124002.pdf", pdf_b)  # wait: only new exists on 11/18

        # Run batch on 11/18 (incremental mode force=False) -> 20261124002 skipped WAITING_PAIR
        job_wait = client.post(
            "/api/v1/batch/run",
            json={"prefix": "ppf/new/2026/11/18/", "force": False},
        ).json()["data"]["job"]
        assert job_wait["skippedItems"] == 1
        assert job_wait["items"][0]["pairingState"] == "WAITING_PAIR"

        # Now upload old contract for 20261124002 on 11/24 & run batch incrementally (cross-run repair)
        fake.put("ppf/old/2026/11/24/09/20261124002.pdf", pdf_b)
        job_dual = client.post(
            "/api/v1/batch/run",
            json={"prefix": "ppf/new/2026/11/24/", "force": False},
        ).json()["data"]["job"]
        assert job_dual["status"] == "COMPLETED"
        assert job_dual["successItems"] == 2
        by_pol = {i["policyNo"]: i for i in job_dual["items"]}
        assert by_pol["20261124001"]["oldSourceKind"] == "S3"
        assert by_pol["20261124002"]["oldSourceKind"] == "S3"
        # Source PDFs remain untouched on QingCloud; result.json written to pdf-verify/
        assert fake.exists("ppf/old/2026/11/24/09/20261124001.pdf")
        assert fake.exists("ppf/new/2026/11/24/09/20261124001.pdf")
        assert fake.exists("ppf/old/2026/11/24/09/20261124002.pdf")
        assert fake.exists("ppf/new/2026/11/18/10/20261124002.pdf")
        assert fake.exists("pdf-verify/2026/11/24/20261124001/result.json")
        assert fake.exists("pdf-verify/2026/11/18/20261124002/result.json")

        # Historical WAITING_PAIR item marked REPAIRED
        prev_detail = client.get(f"/api/v1/batch/jobs/{job_wait['id']}/items").json()["data"]["items"]
        assert prev_detail[0]["pairingState"] == "REPAIRED"
        assert prev_detail[0]["repairedByJobId"] == job_dual["id"]

        # 2. Switch back to LOCAL_DIR & test /resume skipping SUCCESS items
        client.put("/api/v1/workbench-settings", json={"oldSourceMode": "LOCAL_DIR"})
        old_dir = Path(settings.old_contract_dir)
        old_dir.mkdir(parents=True, exist_ok=True)
        (old_dir / "POL_RESUME_FAIL.pdf").write_bytes(pdf_a)
        fake.put("ppf/new/2026/11/24/11/POL_RESUME_FAIL.pdf", pdf_a)

        now = datetime.now(timezone.utc)
        factory = sessionmaker(bind=app.state.engine, autoflush=False, autocommit=False)
        with factory() as s:
            s.add(
                BatchJobRow(
                    id="BJ-INT-99",
                    created_at=now,
                    updated_at=now,
                    trigger="MANUAL",
                    status="INTERRUPTED",
                    s3_prefix="ppf/new/2026/11/24/",
                    config_json={"datePrefix": "2026/11/24"},
                    total_items=2,
                    success_items=1,
                    interrupted_items=1,
                )
            )
            s.flush()
            s.add(
                BatchJobItemRow(
                    id="BI-OK-1",
                    job_id="BJ-INT-99",
                    policy_no="POL_DONE_SKIP",
                    status="SUCCESS",
                    verification_record_id="VR-20261124-KEEP01",
                    created_at=now,
                    updated_at=now,
                )
            )
            s.add(
                BatchJobItemRow(
                    id="BI-INT-2",
                    job_id="BJ-INT-99",
                    policy_no="POL_RESUME_FAIL",
                    status="INTERRUPTED",
                    s3_uri="inbound://2026/11/24/POL_RESUME_FAIL",
                    old_pdf_key=str((old_dir / "POL_RESUME_FAIL.pdf").resolve()),
                    new_pdf_key="ppf/new/2026/11/24/11/POL_RESUME_FAIL.pdf",
                    old_source_kind="LOCAL",
                    created_at=now,
                    updated_at=now,
                )
            )
            s.commit()

        resumed = client.post("/api/v1/batch/jobs/BJ-INT-99/resume", json={})
        assert resumed.status_code == 200, resumed.text
        rjob = resumed.json()["data"]["job"]
        assert rjob["status"] == "COMPLETED"
        assert rjob["successItems"] == 2
        ritems = {i["policyNo"]: i for i in rjob["items"]}
        assert ritems["POL_DONE_SKIP"]["verificationRecordId"] == "VR-20261124-KEEP01"
        assert ritems["POL_RESUME_FAIL"]["status"] == "SUCCESS"
        assert ritems["POL_RESUME_FAIL"]["verificationRecordId"] is not None


def test_legacy_sqlite_migration_backfills_round_chains(tmp_path):
    db_file = tmp_path / "legacy_stage1.db"
    engine = create_engine(f"sqlite+pysqlite:///{db_file.as_posix()}")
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
                    verify_engine VARCHAR(32) NOT NULL DEFAULT 'rule_fallback',
                    deleted_at DATETIME,
                    deleted_by VARCHAR(200),
                    stats TEXT NOT NULL,
                    vision_models_used TEXT NOT NULL,
                    checks_snapshot TEXT NOT NULL,
                    top_diffs_summary TEXT NOT NULL
                )
                """
            )
        )
        conn.execute(
            text(
                "INSERT INTO verification_records (id, created_at, updated_at, policy_no, mode, verdict, reviewer, stats, vision_models_used, checks_snapshot, top_diffs_summary) "
                "VALUES ('VR-20261120-AAA1', '2026-11-20 08:00:00', '2026-11-20 08:00:00', 'LEGACY-POL-1', 'THREE_WAY_REAL', 'FAIL', 'r1', '{}', '[]', '[]', '[]'), "
                "('VR-20261121-AAA2', '2026-11-21 08:00:00', '2026-11-21 08:00:00', 'LEGACY-POL-1', 'THREE_WAY_REAL', 'PASS', 'r1', '{}', '[]', '[]', '[]')"
            )
        )

    ensure_schema(engine)
    insp = inspect(engine)
    assert "ignore_rules" in insp.get_table_names()
    cols = {c["name"] for c in insp.get_columns("verification_records")}
    assert {"round_no", "previous_record_id", "compare_task_id", "compare_diffs_snapshot"} <= cols

    Session = sessionmaker(bind=engine)
    with Session() as s:
        r1 = s.get(VerificationRecordRow, "VR-20261120-AAA1")
        r2 = s.get(VerificationRecordRow, "VR-20261121-AAA2")
        assert r1 is not None and r1.round_no == 1 and r1.previous_record_id is None
        assert r2 is not None and r2.round_no == 2 and r2.previous_record_id == "VR-20261120-AAA1"
        assert list_ignore_rules(s) == []

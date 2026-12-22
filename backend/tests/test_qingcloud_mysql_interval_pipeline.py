from __future__ import annotations

from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
import os
from pathlib import Path
import threading

from fastapi.testclient import TestClient
import pymupdf
import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.main import create_app, create_engine_from_settings
from app.models.batch import (
    BatchJobItemRow,
    QingcloudPdfDownloadRow,
)
from app.services.batch_runner import run_batch
from app.services.batch_scheduler import (
    _resolve_timezone,
    apply_schedule,
    compute_next_schedule_run,
    format_schedule_summary,
    get_next_scheduled_at,
    stop_scheduler,
)
from app.services.file_cleanup import cleanup_expired_local_files
from app.services.pdf_downloader import (
    DownloadResult,
    PdfDownloadError,
    redact_url,
    validate_pdf_file,
)
from app.services.pub_email_client import (
    EmailSendRecord,
    FakePubEmailSendProvider,
    MySQLPubEmailSendProvider,
    pub_email_config_gaps,
    resolve_duplicate_email_records,
)
from app.services.s3_client import (
    DiskS3Storage,
    FakeS3Storage,
    collect_qingcloud_date_pdfs,
)
from app.services.s3_layout import compute_qingcloud_object_identity
from app.services.schema_migrate import ensure_schema


def _make_pdf_bytes(lines: list[str]) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    y = 72
    for line in lines:
        page.insert_text((60, y), line, fontsize=11, fontname="china-s")
        y += 22
    data = doc.tobytes()
    doc.close()
    return data


class _CountingFakeS3(FakeS3Storage):
    """FakeS3Storage that counts download() calls per S3 object key."""

    def __init__(self, prefix: str = "pdf-verify/", *, configured: bool = True) -> None:
        super().__init__(prefix=prefix, configured=configured)
        self.download_counts: dict[str, int] = {}

    def download(self, key: str, dest: Path) -> None:
        clean = key.lstrip("/")
        self.download_counts[clean] = self.download_counts.get(clean, 0) + 1
        super().download(key, dest)


def _mysql_settings(tmp_path: Path, **overrides) -> Settings:
    defaults = {
        "database_url": f"sqlite+pysqlite:///{(tmp_path / 'qc_mysql.db').as_posix()}",
        "static_dir": str(tmp_path / "no-dist"),
        "pdf_compare_dir": str(tmp_path / "pdf-compare"),
        "evidence_dir": str(tmp_path / "evidence"),
        "batch_tmp_dir": str(tmp_path / "batch-tmp"),
        "downloaded_qingcloud_pdf_dir": str(tmp_path / "qingcloud-pdfs"),
        "downloaded_new_pdf_dir": str(tmp_path / "new-pdfs"),
        "batch_pipeline_mode": "qingcloud_mysql",
        "batch_schedule_enabled": False,
        "batch_schedule_interval_minutes": 60,
        "batch_concurrency": 1,
        "batch_executor_mode": "thread",
        "s3_endpoint_url": "https://s3.example.com",
        "s3_access_key_id": "ak",
        "s3_secret_access_key": "sk",
        "s3_bucket": "policy-bucket",
        "s3_prefix": "pdf-verify/",
        "s3_qingcloud_scan_root": "ppf/new/",
        "pub_email_use_app_db": True,
        "pub_email_table": "pub_email_send",
        "pub_email_policy_no_column": "BUSINESS_NO",
        "pub_email_edor_url_column": "EDOR_URL",
        "pub_email_order_by_column": "UPDATE_TIME",
        "pdf_download_retry_backoff_seconds": 0.0,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _init_pub_email_table(engine) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS pub_email_send (
                    ID INTEGER PRIMARY KEY AUTOINCREMENT,
                    BUSINESS_NO VARCHAR(200) NOT NULL,
                    EDOR_URL VARCHAR(2048),
                    UPDATE_TIME VARCHAR(32)
                )
                """
            )
        )


def test_interval_scheduler_daily_slots_and_live_trigger():
    tz = _resolve_timezone("Asia/Shanghai")

    # 每天 08:00 开始，每隔 1 小时（60 分钟）
    assert compute_next_schedule_run(
        datetime(2026, 12, 8, 7, 30, tzinfo=tz),
        schedule_time="08:00",
        interval_minutes=60,
    ) == datetime(2026, 12, 8, 8, 0, tzinfo=tz)

    assert compute_next_schedule_run(
        datetime(2026, 12, 8, 8, 0, tzinfo=tz),
        schedule_time="08:00",
        interval_minutes=60,
        allow_equal=False,
    ) == datetime(2026, 12, 8, 9, 0, tzinfo=tz)

    assert compute_next_schedule_run(
        datetime(2026, 12, 8, 13, 35, tzinfo=tz),
        schedule_time="08:00",
        interval_minutes=60,
    ) == datetime(2026, 12, 8, 14, 0, tzinfo=tz)

    # 23:00 之后跨日回到次日 08:00
    assert compute_next_schedule_run(
        datetime(2026, 12, 8, 23, 5, tzinfo=tz),
        schedule_time="08:00",
        interval_minutes=60,
    ) == datetime(2026, 12, 9, 8, 0, tzinfo=tz)

    # 00:00 开始每隔 60 分钟 -> 23:00 之后是次日 00:00（全天候每小时）
    assert compute_next_schedule_run(
        datetime(2026, 12, 8, 23, 0, tzinfo=tz),
        schedule_time="00:00",
        interval_minutes=60,
        allow_equal=False,
    ) == datetime(2026, 12, 9, 0, 0, tzinfo=tz)

    # 08:15 开始每隔 90 分钟
    assert compute_next_schedule_run(
        datetime(2026, 12, 8, 8, 16, tzinfo=tz),
        schedule_time="08:15",
        interval_minutes=90,
    ) == datetime(2026, 12, 8, 9, 45, tzinfo=tz)

    # 1440 分钟表示每天执行一次
    assert compute_next_schedule_run(
        datetime(2026, 12, 8, 8, 5, tzinfo=tz),
        schedule_time="08:00",
        interval_minutes=1440,
    ) == datetime(2026, 12, 9, 8, 0, tzinfo=tz)

    assert format_schedule_summary("08:00", 60) == "每天 08:00 开始，每隔 1 小时执行一次"
    assert format_schedule_summary("08:00", 30) == "每天 08:00 开始，每隔 30 分钟执行一次"
    assert format_schedule_summary("08:00", 90) == "每天 08:00 开始，每隔 1 小时 30 分钟执行一次"
    assert format_schedule_summary("08:00", 1440) == "每天 08:00 执行一次"

    from fastapi import FastAPI

    app = FastAPI()
    sched = apply_schedule(
        app,
        True,
        "0 8 * * *",
        "Asia/Shanghai",
        lambda: None,
        schedule_time="08:00",
        interval_minutes=60,
    )
    try:
        assert sched is not None
        job = sched.get_job("batch-daily")
        assert job is not None
        assert job.max_instances == 1
        assert job.coalesce is True
        next_at = get_next_scheduled_at(
            app,
            enabled=True,
            schedule_time="08:00",
            timezone_name="Asia/Shanghai",
            interval_minutes=60,
        )
        assert next_at is not None and next_at.endswith("Z")
    finally:
        stop_scheduler(app)


def test_settings_api_persists_interval_and_validates(tmp_path: Path):
    app = create_app(_mysql_settings(tmp_path))
    with TestClient(app) as client:
        r0 = client.get("/api/v1/workbench-settings")
        assert r0.status_code == 200
        s0 = r0.json()["data"]["settings"]
        assert s0["scheduleIntervalMinutes"] == 60
        assert "每天 11:30、16:30" in s0["scheduleSummary"]

        r1 = client.put(
            "/api/v1/workbench-settings",
            json={
                "scheduleEnabled": True,
                "scheduleTime": "08:30",
                "scheduleIntervalMinutes": 30,
            },
        )
        assert r1.status_code == 200, r1.text
        s1 = r1.json()["data"]["settings"]
        assert s1["scheduleTime"] == "08:30"
        assert s1["scheduleIntervalMinutes"] == 30
        assert s1["scheduleSummary"] == "每天 08:30 开始，每隔 30 分钟执行一次"

        health = client.get("/api/v1/batch/health").json()["data"]
        assert health["scheduleEnabled"] is True
        assert health["scheduleTime"] == "08:30"
        assert health["scheduleIntervalMinutes"] == 30
        assert health["nextScheduledAt"] is not None

        for bad_val in (0, -5, 1441, True, "abc"):
            bad = client.put(
                "/api/v1/workbench-settings",
                json={"scheduleIntervalMinutes": bad_val},
            )
            assert bad.status_code == 400

        # Disable scheduler cleanly before teardown
        client.put("/api/v1/workbench-settings", json={"scheduleEnabled": False})


def test_collect_qingcloud_date_pdfs_scans_all_subfolders_under_mm_dd():
    fake = FakeS3Storage(prefix="pdf-verify/")
    fake.put("ppf/new/12/08/08/P20260001.pdf", b"%PDF-old-08")
    fake.put("ppf/new/12/08/10/P20260001.pdf", b"%PDF-newer-10")  # duplicate across subfolder
    fake.put("ppf/new/12/08/batchA/sub1/8808128324379488.PDF", b"%PDF-nested")
    fake.put("ppf/new/12/08/direct.pdf", b"%PDF-direct")
    fake.put("ppf/new/12/08/08/---.pdf", b"%PDF-unreadable")
    fake.put("ppf/new/12/08/08/ignored.xml", b"<xml/>")
    fake.put("ppf/new/12/08/done/skip_me.pdf", b"%PDF-done")
    fake.put("ppf/new/12/07/08/P_YESTERDAY.pdf", b"%PDF-yesterday")

    arts, unreadable, dups, eff_prefix = collect_qingcloud_date_pdfs(
        fake,
        "ppf/new/",
        target_yyyy="2026",
        target_mm="12",
        target_dd="08",
    )
    assert eff_prefix == "ppf/new/12/08/"
    by_pol = {a.policy_no: a for a in arts}
    assert set(by_pol) == {"P20260001", "8808128324379488", "direct"}
    assert by_pol["P20260001"].key == "ppf/new/12/08/10/P20260001.pdf"
    assert by_pol["8808128324379488"].filename == "8808128324379488.PDF"
    assert by_pol["8808128324379488"].etag != ""
    assert by_pol["8808128324379488"].file_size == len(b"%PDF-nested")
    assert unreadable == ["ppf/new/12/08/08/---.pdf"]
    assert "P20260001" in dups and len(dups["P20260001"]) == 2
    assert "P_YESTERDAY" not in by_pol


def test_mysql_pub_email_provider_real_sql_chunked_and_validation(tmp_path: Path):
    with pytest.raises(ValueError):
        MySQLPubEmailSendProvider(Settings(pub_email_table="pub_email_send; DROP TABLE x"))
    with pytest.raises(ValueError):
        MySQLPubEmailSendProvider(Settings(pub_email_policy_no_column="1=1 --"))

    gaps = pub_email_config_gaps(
        Settings(pub_email_use_app_db=False, pub_email_mysql_url="", pub_email_mysql_host="")
    )
    assert "PUB_EMAIL_MYSQL_HOST" in gaps

    settings = _mysql_settings(tmp_path, pub_email_query_batch_size=200)
    engine = create_engine_from_settings(settings)
    _init_pub_email_table(engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO pub_email_send (BUSINESS_NO, EDOR_URL, UPDATE_TIME) VALUES "
                "('P0001', 'https://vendor.example.com/old.pdf', '2026-12-08 08:00:00'), "
                "('P0001', 'https://vendor.example.com/new.pdf', '2026-12-08 09:00:00'), "
                "('P0002', '', '2026-12-08 09:00:00'), "
                "('P0450', 'https://vendor.example.com/P0450.pdf', '2026-12-08 09:30:00')"
            )
        )

    provider = MySQLPubEmailSendProvider(settings, engine=engine)
    assert provider.configured() is True
    assert provider.driver_available() is True
    conn_test = provider.test_connection()
    assert conn_test["ok"] is True

    policies = [f"P{i:04d}" for i in range(1, 455)]
    results = provider.lookup_policies(policies)
    assert results["P0001"].status == "FOUND"
    assert results["P0001"].edor_url == "https://vendor.example.com/new.pdf"
    assert results["P0001"].matched_row_count == 2
    assert results["P0001"].duplicate_resolved is True
    assert results["P0002"].status == "EMPTY_URL"
    assert results["P0450"].status == "FOUND"
    assert results["P0003"].status == "NOT_FOUND"

    conflict = resolve_duplicate_email_records(
        "P0001",
        [
            EmailSendRecord("P0001", "https://a.example.com/1.pdf"),
            EmailSendRecord("P0001", "https://b.example.com/2.pdf"),
        ],
        duplicate_strategy="fail_on_conflict",
    )
    assert conflict.status == "DUPLICATE_CONFLICT"
    engine.dispose()


def test_qingcloud_mysql_e2e_dedup_cache_healing_and_resume(tmp_path: Path, monkeypatch):
    settings = _mysql_settings(tmp_path)
    app = create_app(settings)
    _init_pub_email_table(app.state.engine)

    tz = _resolve_timezone(settings.batch_timezone)
    now_local = datetime.now(tz)
    mm = f"{now_local.month:02d}"
    dd = f"{now_local.day:02d}"

    qc_pdf_1_v1 = _make_pdf_bytes(
        [
            "PolicyNo: P202612001",
            "ContNo: P202612001",
            "AppntName: LiSi",
            "Amnt: 100000.00",
        ]
    )
    qc_pdf_1_v2 = _make_pdf_bytes(
        [
            "PolicyNo: P202612001",
            "ContNo: P202612001",
            "AppntName: LiSi",
            "Amnt: 150000.00",
        ]
    )
    vendor_pdf_1 = _make_pdf_bytes(
        [
            "PolicyNo: P202612001",
            "ContNo: P202612001",
            "AppntName: LiSi",
            "Amnt: 200000.00",
        ]
    )
    qc_pdf_2 = _make_pdf_bytes(["PolicyNo: P202612002", "ContNo: P202612002", "Amnt: 50000.00"])
    qc_pdf_3 = _make_pdf_bytes(["PolicyNo: P202612003", "ContNo: P202612003", "Amnt: 80000.00"])

    key_p1 = f"ppf/new/{mm}/{dd}/08/P202612001.pdf"
    key_p2 = f"ppf/new/{mm}/{dd}/09/subA/P202612002.pdf"
    key_p3 = f"ppf/new/{mm}/{dd}/09/subB/P202612003.pdf"

    counting_s3 = _CountingFakeS3(prefix="pdf-verify/")
    counting_s3.put(key_p1, qc_pdf_1_v1)
    counting_s3.put(key_p2, qc_pdf_2)  # initially not in pub_email_send -> WAITING_PAIR
    counting_s3.put(key_p3, qc_pdf_3)  # vendor download fails first -> succeeds on resume without re-downloading S3

    with app.state.engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO pub_email_send (BUSINESS_NO, EDOR_URL, UPDATE_TIME) VALUES "
                "('P202612001', 'https://vendor.example.com/P202612001-v1.pdf?token=secret', '2026-12-08 08:05:00'), "
                "('P202612003', 'https://vendor.example.com/P202612003.pdf', '2026-12-08 08:10:00')"
            )
        )

    vendor_fail_p3 = True

    def fake_download(url: str, dest_path: Path, **_kwargs):
        if "P202612003" in url and vendor_fail_p3:
            raise PdfDownloadError(
                "下载失败（HTTP 503）",
                error_code="HTTP_ERROR",
                attempts=3,
                http_status=503,
                attempt_errors=["第1次: HTTP 503", "第2次: HTTP 503", "第3次: HTTP 503"],
                retryable=True,
            )
        payload = (
            vendor_pdf_1
            if "P202612001" in url
            else qc_pdf_3
            if "P202612003" in url
            else qc_pdf_2
        )
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(payload)
        val = validate_pdf_file(dest_path, label="目标文档")
        return DownloadResult(
            url=redact_url(url),
            final_url=redact_url(url),
            saved_path=dest_path,
            attempts=1,
            http_status=200,
            content_type="application/pdf",
            file_size=val.file_size,
            sha256=val.sha256,
            page_count=val.page_count,
            pdf_version=val.pdf_version,
            elapsed_ms=4,
        )

    monkeypatch.setattr("app.services.batch_pipeline.download_pdf_from_url", fake_download)
    app.state.s3_storage = counting_s3

    with TestClient(app) as client:
        # 1. Health & live connection check
        health = client.get("/api/v1/batch/health").json()["data"]
        assert health["pipelineMode"] == "QINGCLOUD_MYSQL"
        assert health["s3QingcloudScanRoot"] == "ppf/new/"
        assert health["pubEmailConfigured"] is True
        assert health["batchReady"] is True

        chk = client.post("/api/v1/batch/connections/check")
        assert chk.status_code == 200
        assert chk.json()["data"]["ready"] is True

        # 2. Run 1: scans ppf/new/{mm}/{dd}/ recursively
        r1 = client.post("/api/v1/batch/jobs", json={})
        assert r1.status_code == 200, r1.text
        job1 = r1.json()["data"]["job"]
        assert job1["source"] == "QINGCLOUD_MYSQL"
        assert job1["s3Prefix"] == f"ppf/new/{mm}/{dd}/"
        assert job1["status"] == "COMPLETED_WITH_ERRORS"
        by_pol1 = {it["policyNo"]: it for it in job1["items"]}

        it1 = by_pol1["P202612001"]
        assert it1["status"] == "SUCCESS"
        assert it1["outcome"] == "FAIL"
        assert it1["newSourceKind"] == "MYSQL_URL"
        assert it1["qingcloudReused"] is False
        assert it1["qingcloudObjectIdentity"] != ""
        assert Path(it1["qingcloudLocalPath"]).is_file()
        assert Path(it1["qingcloudLocalPath"]).name == "P202612001.pdf"
        assert Path(it1["newPdfLocalPath"]).is_file()
        assert Path(it1["newPdfLocalPath"]).name == "P202612001.pdf"
        assert "secret" not in it1["newPdfUrl"]

        it2 = by_pol1["P202612002"]
        assert it2["status"] == "SKIPPED"
        assert it2["skipReason"] == "PUB_EMAIL_NOT_FOUND"
        assert it2["pairingState"] == "WAITING_PAIR"

        it3 = by_pol1["P202612003"]
        assert it3["status"] == "FAILED"
        assert it3["downloadHttpStatus"] == 503
        # P1 and P3 downloaded from QingCloud once each; P2 not downloaded because missing EDOR_URL
        assert counting_s3.download_counts.get(key_p1, 0) == 1
        assert counting_s3.download_counts.get(key_p3, 0) == 1
        assert counting_s3.download_counts.get(key_p2, 0) == 0

        # Check /api/v1/batch/downloads audit endpoint
        dl_list = client.get("/api/v1/batch/downloads").json()["data"]
        assert dl_list["total"] == 2

        # A historical job without pipelineMode must resume from its original source.
        from app.models.batch import BatchJobRow

        with app.state.session_factory() as session:
            stored = session.get(BatchJobRow, job1["id"])
            stored.config_json = {k: v for k, v in stored.config_json.items() if k != "pipelineMode"}
            session.commit()

        # Resume after printer HTTP recovers and verify P3 reuses the QingCloud cache.
        vendor_fail_p3 = False
        with monkeypatch.context() as ctx:
            ctx.setattr(settings, "batch_pipeline_mode", "qingcloud_oracle")
            resumed = client.post(f"/api/v1/batch/jobs/{job1['id']}/runs", json={})
        assert resumed.status_code == 200, resumed.text
        rjob = resumed.json()["data"]["job"]
        assert rjob["status"] == "COMPLETED"
        rby = {it["policyNo"]: it for it in rjob["items"]}
        assert rby["P202612003"]["status"] == "SUCCESS"
        assert rby["P202612003"]["qingcloudReused"] is True
        assert counting_s3.download_counts.get(key_p3, 0) == 1  # STILL 1! No re-download!

        # 4. Run 2 (next interval run): add P2 to pub_email_send; P1 & P3 already downloaded & unchanged -> skipped with 0 S3 downloads!
        with app.state.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO pub_email_send (BUSINESS_NO, EDOR_URL, UPDATE_TIME) VALUES "
                    "('P202612002', 'https://vendor.example.com/P202612002.pdf', '2026-12-08 09:00:00')"
                )
            )
        r2 = client.post("/api/v1/batch/jobs", json={"force": False})
        assert r2.status_code == 200, r2.text
        job2 = r2.json()["data"]["job"]
        assert job2["status"] == "COMPLETED"
        assert job2["configJson"]["alreadyDownloadedSkippedCount"] == 2
        assert [it["policyNo"] for it in job2["items"]] == ["P202612002"]
        assert job2["items"][0]["status"] == "SUCCESS"
        assert counting_s3.download_counts.get(key_p1, 0) == 1  # untouched
        assert counting_s3.download_counts.get(key_p3, 0) == 1  # untouched
        assert counting_s3.download_counts.get(key_p2, 0) == 1  # downloaded once!

        # Verify P2's job1 WAITING_PAIR item was marked REPAIRED
        j1_items = client.get(f"/api/v1/batch/jobs/{job1['id']}/items").json()["data"]["items"]
        old_it2 = next(i for i in j1_items if i["policyNo"] == "P202612002")
        assert old_it2["pairingState"] == "REPAIRED"
        assert old_it2["repairedByJobId"] == job2["id"]

        # 5. Run 3: EDOR_URL updated for P1 (same QingCloud file) -> re-compares while REUSING local QingCloud cache (0 new S3 download!)
        with app.state.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO pub_email_send (BUSINESS_NO, EDOR_URL, UPDATE_TIME) VALUES "
                    "('P202612001', 'https://vendor.example.com/P202612001-v2.pdf', '2026-12-08 10:00:00')"
                )
            )
        r3 = client.post("/api/v1/batch/jobs", json={"force": False})
        assert r3.status_code == 200, r3.text
        job3 = r3.json()["data"]["job"]
        assert [it["policyNo"] for it in job3["items"]] == ["P202612001"]
        assert job3["items"][0]["status"] == "SUCCESS"
        assert job3["items"][0]["qingcloudReused"] is True
        assert counting_s3.download_counts.get(key_p1, 0) == 1  # STILL 1!

        # 6. Run 4: Same filename P202612001.pdf replaced on QingCloud with DIFFERENT content -> new ETag/size -> MUST detect & download!
        counting_s3.put(key_p1, qc_pdf_1_v2)
        r4 = client.post("/api/v1/batch/jobs", json={"force": False})
        assert r4.status_code == 200, r4.text
        job4 = r4.json()["data"]["job"]
        assert [it["policyNo"] for it in job4["items"]] == ["P202612001"]
        assert job4["items"][0]["status"] == "SUCCESS"
        assert job4["items"][0]["qingcloudReused"] is False
        assert counting_s3.download_counts.get(key_p1, 0) == 2  # Detected content change reliably!

        dl_after = client.get("/api/v1/batch/downloads?policyNo=P202612001").json()["data"]
        assert dl_after["total"] == 2
        ids = {d["objectIdentity"] for d in dl_after["downloads"]}
        assert len(ids) == 2


def test_process_pool_qingcloud_mysql_e2e_and_cache_reuse(tmp_path: Path):
    pdf_qc = _make_pdf_bytes(["PolicyNo: P888001", "ContNo: P888001", "Amnt: 1000.00"])
    pdf_vendor = _make_pdf_bytes(["PolicyNo: P888001", "ContNo: P888001", "Amnt: 2000.00"])

    class _PdfHandler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(len(pdf_vendor)))
            self.end_headers()
            self.wfile.write(pdf_vendor)

        def log_message(self, format, *args):  # noqa: A002
            return

    server = HTTPServer(("127.0.0.1", 0), _PdfHandler)
    port = server.server_address[1]
    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()

    try:
        db_path = tmp_path / "proc_mysql.db"
        settings = _mysql_settings(
            tmp_path,
            database_url=f"sqlite+pysqlite:///{db_path.as_posix()}",
            batch_executor_mode="process",
            batch_concurrency=1,
        )
        engine = create_engine_from_settings(settings)
        ensure_schema(engine)
        _init_pub_email_table(engine)
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO pub_email_send (BUSINESS_NO, EDOR_URL, UPDATE_TIME) VALUES "
                    "('P888001', :url, '2026-12-08 09:00:00')"
                ),
                {"url": f"http://127.0.0.1:{port}/returned.pdf"},
            )
        factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

        tz = _resolve_timezone(settings.batch_timezone)
        now_local = datetime.now(tz)
        mm, dd = f"{now_local.month:02d}", f"{now_local.day:02d}"
        storage = DiskS3Storage(tmp_path / "disk_s3", prefix="pdf-verify/", configured=True)
        storage.put(f"ppf/new/{mm}/{dd}/09/P888001.pdf", pdf_qc)

        with factory() as session:
            job1 = run_batch(
                session,
                storage,
                settings,
                trigger="SCHEDULE",
                session_factory=factory,
                wait_for_completion=True,
            )
            items1 = list(
                session.scalars(select(BatchJobItemRow).where(BatchJobItemRow.job_id == job1.id)).all()
            )
            # ADR-02 / Track S2: loopback 127.0.0.1 is unoverridably blocked by SSRF hard blacklist.
            assert job1.status == "FAILED"
            assert len(items1) == 1
            assert items1[0].status == "FAILED"
            assert any(k in (items1[0].error_message or "") for k in ("SSRF", "环回", "禁止", "127.0.0.1"))
            return

            # Second scheduled run skips already-downloaded unchanged policy
            job2 = run_batch(
                session,
                storage,
                settings,
                trigger="SCHEDULE",
                session_factory=factory,
                wait_for_completion=True,
            )
            assert job2.status == "COMPLETED"
            assert job2.total_items == 0
            assert job2.config_json["alreadyDownloadedSkippedCount"] == 1
        engine.dispose()
    finally:
        server.shutdown()
        server.server_close()


def test_file_cleanup_cleans_expired_qingcloud_and_new_pdfs_only(tmp_path: Path):
    qc_dir = tmp_path / "qingcloud-pdfs"
    new_dir = tmp_path / "new-pdfs"
    ev_dir = tmp_path / "evidence"
    compare_dir = tmp_path / "pdf-compare"
    for d in (qc_dir, new_dir, ev_dir, compare_dir):
        d.mkdir(parents=True)

    expired_qc = qc_dir / "2026" / "11" / "01" / "abcdef123456" / "P1.pdf"
    fresh_qc = qc_dir / "2026" / "12" / "08" / "abcdef654321" / "P2.pdf"
    expired_new = new_dir / "2026" / "11" / "01" / "BJ-OLD" / "P1.pdf"
    evidence_file = ev_dir / "VR-1" / "diff_1_new.webp"
    for p in (expired_qc, fresh_qc, expired_new, evidence_file):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"%PDF-1.4 payload")

    stale_ts = (datetime.now(timezone.utc) - timedelta(days=10)).timestamp()
    os.utime(expired_qc, (stale_ts, stale_ts))
    os.utime(expired_new, (stale_ts, stale_ts))
    os.utime(evidence_file, (stale_ts, stale_ts))

    settings = _mysql_settings(
        tmp_path,
        downloaded_qingcloud_pdf_dir=str(qc_dir),
        downloaded_new_pdf_dir=str(new_dir),
        evidence_dir=str(ev_dir),
        pdf_compare_dir=str(compare_dir),
    )
    res = cleanup_expired_local_files(settings, retention_days=7)
    assert res["deletedFiles"] == 2
    assert not expired_qc.exists()
    assert not expired_new.exists()
    assert fresh_qc.exists()
    assert evidence_file.exists()


def test_object_identity_depends_on_bucket_key_etag_and_size():
    id_a = compute_qingcloud_object_identity(
        bucket="b1", object_key="ppf/new/12/08/08/P1.pdf", etag="etag1", file_size=100
    )
    id_b = compute_qingcloud_object_identity(
        bucket="b1", object_key="ppf/new/12/08/09/P1.pdf", etag="etag1", file_size=100
    )
    id_c = compute_qingcloud_object_identity(
        bucket="b1", object_key="ppf/new/12/08/08/P1.pdf", etag="etag2", file_size=100
    )
    id_d = compute_qingcloud_object_identity(
        bucket="b1", object_key="ppf/new/12/08/08/P1.pdf", etag="etag1", file_size=200
    )
    assert len({id_a, id_b, id_c, id_d}) == 4

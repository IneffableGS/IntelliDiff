from __future__ import annotations

from zoneinfo import ZoneInfo
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
import os
from pathlib import Path
import threading

from fastapi.testclient import TestClient
import httpx
import pymupdf
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.main import create_app, create_engine_from_settings
from app.models.batch import BatchJobEventRow, BatchJobFindingRow, BatchJobItemRow, BatchJobRow
from app.models.pdf_compare import PdfCompareTaskRow
from app.models.records import VerificationRecordRow
from app.services.batch_runner import run_batch
from app.services.file_cleanup import cleanup_expired_local_files
from app.services.oracle_client import (
    FakeOraclePolicyProvider,
    OracleDBPolicyProvider,
    OracleEmailSendRecord,
    oracle_config_gaps,
    resolve_duplicate_records,
)
from app.services.pdf_downloader import (
    PdfDownloadError,
    download_pdf_from_url,
    redact_url,
    validate_pdf_file,
)
from app.services.s3_client import DiskS3Storage, FakeS3Storage, collect_old_platform_pdfs
from app.services.s3_layout import extract_policy_no_from_filename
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


def _oracle_settings(tmp_path: Path, **overrides) -> Settings:
    defaults = {
        "database_url": f"sqlite+pysqlite:///{(tmp_path / 'oracle_pipe.db').as_posix()}",
        "static_dir": str(tmp_path / "no-dist"),
        "pdf_compare_dir": str(tmp_path / "pdf-compare"),
        "evidence_dir": str(tmp_path / "evidence"),
        "batch_tmp_dir": str(tmp_path / "batch-tmp"),
        "downloaded_new_pdf_dir": str(tmp_path / "new-pdfs"),
        "batch_pipeline_mode": "qingcloud_oracle",
        "batch_schedule_enabled": False,
        "batch_concurrency": 1,
        "batch_executor_mode": "thread",
        "s3_endpoint_url": "https://s3.example.com",
        "s3_access_key_id": "ak",
        "s3_secret_access_key": "sk",
        "s3_bucket": "policy-bucket",
        "s3_prefix": "pdf-verify/",
        "s3_qingcloud_scan_root": "ppf/new/",
        "s3_old_pdf_root": "pdf/old/",
        "oracle_host": "10.0.15.115",
        "oracle_port": 1521,
        "oracle_service_name": "dev4",
        "oracle_user": "pub_reader",
        "oracle_password": "secret-password",
        "oracle_schema": "PUBDATA",
        "oracle_table": "PUB_EMAIL_SEND",
        "oracle_policy_no_column": "BUSINESS_NO",
        "oracle_edor_url_column": "EDOR_URL",
        "pdf_download_retry_backoff_seconds": 0.0,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def test_extract_policy_no_and_unreadable_filename():
    assert extract_policy_no_from_filename("8808128324379488.pdf") == "8808128324379488"
    assert extract_policy_no_from_filename("P2026155082668088.pdf") == "P2026155082668088"
    assert extract_policy_no_from_filename("policy-2026155082668088-v2.pdf") == "2026155082668088"
    assert extract_policy_no_from_filename("   .pdf") == ""
    assert extract_policy_no_from_filename("---.pdf") == ""


def test_oracle_identifier_validation_and_config_gaps():
    with pytest.raises(ValueError):
        OracleDBPolicyProvider(Settings(oracle_schema="PUBDATA; DROP TABLE X"))
    with pytest.raises(ValueError):
        OracleDBPolicyProvider(Settings(oracle_table="PUB_EMAIL_SEND --"))
    with pytest.raises(ValueError):
        OracleDBPolicyProvider(Settings(oracle_order_by_column="1=1;"))

    gaps = oracle_config_gaps(Settings(oracle_user="", oracle_password=""))
    assert "ORACLE_USER" in gaps
    assert "ORACLE_PASSWORD" in gaps


def test_oracle_chunked_in_query_over_500_policies(monkeypatch):
    settings = Settings(
        oracle_user="u",
        oracle_password="p",
        oracle_query_batch_size=500,
    )
    provider = OracleDBPolicyProvider(settings)
    executed_batches: list[dict] = []

    class _FakeCursor:
        def execute(self, sql, params=None):
            assert "FROM PUBDATA.PUB_EMAIL_SEND" in sql
            assert "WHERE BUSINESS_NO IN (" in sql
            executed_batches.append(dict(params or {}))

        def fetchall(self):
            rows = []
            for v in (executed_batches[-1] or {}).values():
                if v in {"P0001", "P0501"}:
                    rows.append((v, f"https://example.com/{v}.pdf", f"ROW-{v}", None))
            return rows

        def close(self):
            pass

    class _FakeConn:
        def cursor(self):
            return _FakeCursor()

        def close(self):
            pass

    monkeypatch.setattr(provider, "_connect", lambda: _FakeConn())
    policies = [f"P{i:04d}" for i in range(1, 505)]
    results = provider.lookup_policies(policies)
    assert len(executed_batches) == 2
    assert len(executed_batches[0]) == 500
    assert len(executed_batches[1]) == 4
    assert results["P0001"].status == "FOUND"
    assert results["P0501"].status == "FOUND"
    assert results["P0002"].status == "NOT_FOUND"


def test_oracle_duplicate_resolution_strategies():
    recs = [
        OracleEmailSendRecord("POL1", "", row_id="R3"),
        OracleEmailSendRecord("POL1", "https://new.example.com/latest.pdf", row_id="R2"),
        OracleEmailSendRecord("POL1", "https://old.example.com/older.pdf", row_id="R1"),
    ]
    res_latest = resolve_duplicate_records("POL1", recs, duplicate_strategy="latest")
    assert res_latest.status == "FOUND"
    assert res_latest.edor_url == "https://new.example.com/latest.pdf"
    assert res_latest.matched_row_count == 3
    assert res_latest.valid_url_count == 2
    assert res_latest.duplicate_resolved is True
    assert "3 条记录" in res_latest.warning

    res_conflict = resolve_duplicate_records("POL1", recs, duplicate_strategy="fail_on_conflict")
    assert res_conflict.status == "DUPLICATE_CONFLICT"
    assert len(res_conflict.distinct_urls) == 2


@pytest.mark.parametrize(
    ("order_column", "order_values", "expected"),
    [
        ("", (None, None), "DUPLICATE_CONFLICT"),
        ("SENT_AT", (None, None), "DUPLICATE_CONFLICT"),
        ("SENT_AT", (2, 2), "DUPLICATE_CONFLICT"),
        ("SENT_AT", (2, None), "DUPLICATE_CONFLICT"),
        ("SENT_AT", (2, 1), "FOUND"),
    ],
)
def test_oracle_lookup_requires_business_order_to_resolve_conflicting_urls(
    monkeypatch, order_column, order_values, expected
):
    from unittest.mock import MagicMock

    provider = OracleDBPolicyProvider(
        Settings(oracle_password="test", oracle_order_by_column=order_column)
    )
    connection = MagicMock()
    cursor = connection.cursor.return_value
    cursor.fetchall.return_value = [
        ("P001", f"https://example.com/{index}.pdf", f"RID{index}", value)
        for index, value in enumerate(order_values)
    ]
    monkeypatch.setattr(provider, "_connect", lambda: connection)
    monkeypatch.setattr(provider, "driver_available", lambda: True)

    result = provider.lookup_policies(["P001"])["P001"]

    assert result.status == expected
    assert result.edor_url == ("https://example.com/0.pdf" if expected == "FOUND" else "")
    assert cursor.execute.call_args.args[1] == {"p0": "P001"}
    cursor.close.assert_called_once()
    connection.close.assert_called_once()


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("QINGCLOUD_MYSQL", "qingcloud_mysql"),
        ("QINGCLOUD_ORACLE", "qingcloud_oracle"),
        ("QINGCLOUD", "legacy_s3_local"),
    ],
)
def test_resume_uses_historical_source_when_pipeline_mode_missing(source, expected):
    from app.services.batch_runner import _stored_pipeline_mode

    assert _stored_pipeline_mode(BatchJobRow(source=source), {}) == expected


def test_pdf_downloader_retries_validates_and_redacts(tmp_path: Path):
    valid_pdf = _make_pdf_bytes(["PolicyNo: P1001", "Amnt: 10000"])
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ReadTimeout("timeout", request=request)
        if calls == 2:
            return httpx.Response(503, text="busy")
        return httpx.Response(
            200,
            content=valid_pdf,
            headers={"Content-Type": "application/pdf"},
        )

    dest = tmp_path / "new.pdf"
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        res = download_pdf_from_url(
            "https://user:pass@files.example.com/doc.pdf?token=secret123&id=9",
            dest,
            max_retries=3,
            retry_backoff_seconds=0.0,
            client=client,
            sleep_fn=lambda _s: None,
        )
    assert res.attempts == 3
    assert res.http_status == 200
    assert res.page_count == 1
    assert dest.is_file()
    assert "secret123" not in res.url
    assert "pass" not in res.url
    assert redact_url("https://u:p@host/a.pdf?sig=abc&keep=1") == "https://u:***@host/a.pdf?sig=%2A%2A%2A&keep=1"

    # 404 fails fast on attempt 1
    calls_404 = 0

    def handler_404(_req: httpx.Request) -> httpx.Response:
        nonlocal calls_404
        calls_404 += 1
        return httpx.Response(404, text="not found")

    with httpx.Client(transport=httpx.MockTransport(handler_404)) as client:
        with pytest.raises(PdfDownloadError) as exc_404:
            download_pdf_from_url(
                "https://files.example.com/missing.pdf",
                tmp_path / "missing.pdf",
                max_retries=3,
                client=client,
                sleep_fn=lambda _s: None,
            )
    assert calls_404 == 1
    assert exc_404.value.http_status == 404

    # Invalid URL scheme rejected immediately
    with pytest.raises(PdfDownloadError) as exc_scheme:
        download_pdf_from_url("file:///etc/passwd", tmp_path / "bad.pdf")
    assert exc_scheme.value.error_code == "INVALID_URL"

    # HTML error page with HTTP 200 fails validation and leaves no artifact
    html_dest = tmp_path / "html.pdf"
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(
                200,
                content=b"<html><body>Error</body></html>",
                headers={"Content-Type": "text/html"},
            )
        )
    ) as client:
        with pytest.raises(PdfDownloadError) as exc_html:
            download_pdf_from_url(
                "https://files.example.com/err",
                html_dest,
                max_retries=3,
                client=client,
                sleep_fn=lambda _s: None,
            )
    assert exc_html.value.error_code == "NON_PDF_RESPONSE"
    assert not html_dest.exists()

    # Oversized content-length rejected
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(
                200,
                content=b"%PDF-1.4",
                headers={"Content-Length": str(5 * 1024 * 1024)},
            )
        )
    ) as client:
        with pytest.raises(PdfDownloadError) as exc_big:
            download_pdf_from_url(
                "https://files.example.com/big.pdf",
                tmp_path / "big.pdf",
                max_size_mb=1,
                client=client,
                sleep_fn=lambda _s: None,
            )
    assert exc_big.value.error_code == "FILE_TOO_LARGE"


def test_collect_old_platform_pdfs_handles_duplicates_and_unreadable():
    fake = FakeS3Storage(prefix="pdf-verify/")
    fake.put("pdf/old/2026/12/01/P20260001.pdf", b"%PDF-old-1")
    fake.put("pdf/old/2026/12/02/P20260001.pdf", b"%PDF-old-2")
    fake.put("pdf/old/---.pdf", b"%PDF-bad-name")
    fake.put("pdf/old/pdf-verify/2026/12/02/P999/result.json", b"{}")
    fake.put("pdf/old/done/ignored.pdf", b"%PDF-done")

    arts, unreadable, dups = collect_old_platform_pdfs(
        fake,
        "pdf/old/",
        exclude_prefixes=["pdf/old/pdf-verify/"],
    )
    assert [a.policy_no for a in arts] == ["P20260001"]
    assert arts[0].key == "pdf/old/2026/12/02/P20260001.pdf"
    assert unreadable == ["pdf/old/---.pdf"]
    assert "P20260001" in dups and len(dups["P20260001"]) == 2


def test_qingcloud_oracle_e2e_api_healing_and_resume(tmp_path: Path, monkeypatch):
    settings = _oracle_settings(tmp_path)
    app = create_app(settings)

    old_pdf_1 = _make_pdf_bytes(
        [
            "PolicyNo: P202611001",
            "ContNo: P202611001",
            "AppntName: ZhangSan",
            "Amnt: 100000.00",
            "Clause: Standard death benefit applies.",
        ]
    )
    new_pdf_1 = _make_pdf_bytes(
        [
            "PolicyNo: P202611001",
            "ContNo: P202611001",
            "AppntName: ZhangSan",
            "Amnt: 200000.00",
            "Clause: Updated death benefit applies.",
        ]
    )
    old_pdf_2 = _make_pdf_bytes(["PolicyNo: P202611002", "ContNo: P202611002", "Amnt: 50000.00"])
    old_pdf_3 = _make_pdf_bytes(["PolicyNo: P202611003", "ContNo: P202611003", "Amnt: 80000.00"])

    fake_s3 = FakeS3Storage(prefix="pdf-verify/")
    day_prefix = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("ppf/new/%Y/%m/%d/00")
    fake_s3.put(f"{day_prefix}/a/P202611001.pdf", old_pdf_1)
    fake_s3.put(f"{day_prefix}/b/P202611001.pdf", old_pdf_1)  # duplicate in S3
    fake_s3.put(f"{day_prefix}/P202611002.pdf", old_pdf_2)  # initially missing in Oracle -> WAITING_PAIR
    fake_s3.put(f"{day_prefix}/P202611003.pdf", old_pdf_3)  # download fails first, succeeds on resume

    fake_oracle = FakeOraclePolicyProvider()
    fake_oracle.add_record("P202611001", "https://edor.example.com/old-url.pdf", row_id="R1")
    fake_oracle.add_record(
        "P202611001",
        "https://edor.example.com/P202611001.pdf?token=topsecret",
        row_id="R2",
    )
    fake_oracle.add_record("P202611003", "https://edor.example.com/P202611003.pdf", row_id="R3")

    download_fail_p3 = True
    target_downloads: list[str] = []

    def fake_download(url: str, dest_path: Path, **_kwargs):
        target_downloads.append(url)
        if "P202611003" in url and download_fail_p3:
            raise PdfDownloadError(
                "下载失败（HTTP 503）",
                error_code="HTTP_ERROR",
                attempts=3,
                http_status=503,
                attempt_errors=["第1次: HTTP 503", "第2次: HTTP 503", "第3次: HTTP 503"],
                retryable=True,
            )
        payload = new_pdf_1 if "P202611001" in url else old_pdf_3 if "P202611003" in url else old_pdf_2
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(payload)
        val = validate_pdf_file(dest_path, label="新平台 PDF")
        from app.services.pdf_downloader import DownloadResult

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
            elapsed_ms=5,
        )

    monkeypatch.setattr("app.services.batch_pipeline.download_pdf_from_url", fake_download)

    app.state.s3_storage = fake_s3
    app.state.oracle_provider = fake_oracle

    with TestClient(app) as client:
        # Health & live connection check
        health = client.get("/api/v1/batch/health").json()["data"]
        assert health["pipelineMode"] == "QINGCLOUD_ORACLE"
        assert health["oracleConfigured"] is True
        assert health["oracleDriverAvailable"] is True
        assert health["batchReady"] is True

        conn_chk = client.post("/api/v1/batch/connections/check")
        assert conn_chk.status_code == 200
        assert conn_chk.json()["data"]["ready"] is True

        # Run 1
        r1 = client.post("/api/v1/batch/jobs", json={})
        assert r1.status_code == 200, r1.text
        job1 = r1.json()["data"]["job"]
        assert job1["source"] == "QINGCLOUD_ORACLE"
        assert job1["status"] == "COMPLETED_WITH_ERRORS"
        by_pol1 = {it["policyNo"]: it for it in job1["items"]}

        it1 = by_pol1["P202611001"]
        assert it1["status"] == "SUCCESS"
        assert it1["outcome"] == "FAIL"
        assert it1["diffCount"] > 0
        assert it1["oldSourceKind"] == "S3"
        assert it1["newSourceKind"] == "ORACLE_URL"
        assert it1["oracleMatchCount"] == 2
        assert it1["downloadAttempts"] == 1
        assert it1["downloadHttpStatus"] == 200
        assert "topsecret" not in it1["newPdfUrl"]
        assert Path(it1["newPdfLocalPath"]).is_file()
        assert fake_s3.exists(f"{day_prefix}/b/P202611001.pdf")  # old PDF untouched
        result_day = "/".join(day_prefix.split("/")[2:5])
        assert fake_s3.exists(f"pdf-verify/{result_day}/P202611001/result.json")

        it2 = by_pol1["P202611002"]
        assert it2["status"] == "SKIPPED"
        assert it2["skipReason"] == "ORACLE_NOT_FOUND"
        assert it2["pairingState"] == "WAITING_PAIR"

        it3 = by_pol1["P202611003"]
        assert it3["status"] == "FAILED"
        assert it3["downloadAttempts"] == 3
        assert it3["downloadHttpStatus"] == 503

        # Item detail & events
        detail1 = client.get(f"/api/v1/batch/items/{it1['id']}").json()["data"]
        assert detail1["verificationRecord"]["source"] == "BATCH_S3"
        assert detail1["compareTask"] is not None
        stages1 = {ev["stage"] for ev in detail1["events"]}
        assert {"item", "oracle", "download", "compare"} <= stages1

        # Resume job1 after fixing P202611003 download -> P202611001 skipped (SUCCESS), P202611003 succeeds
        download_fail_p3 = False
        resumed = client.post(f"/api/v1/batch/jobs/{job1['id']}/runs", json={})
        assert resumed.status_code == 200, resumed.text
        rjob = resumed.json()["data"]["job"]
        assert rjob["status"] == "COMPLETED"
        rby = {it["policyNo"]: it for it in rjob["items"]}
        assert rby["P202611003"]["status"] == "SUCCESS"
        assert rby["P202611003"]["outcome"] == "PASS"

        # Now add P202611002 in Oracle -> Run 2 skips unchanged P202611001 & P202611003, heals P202611002
        fake_oracle.add_record("P202611002", "https://edor.example.com/P202611002.pdf")
        target_downloads.clear()
        r2 = client.post("/api/v1/batch/jobs", json={"force": False})
        assert r2.status_code == 200, r2.text
        job2 = r2.json()["data"]["job"]
        assert job2["status"] == "COMPLETED"
        assert job2["configJson"]["unchangedSkippedCount"] == 2
        assert fake_oracle.lookup_calls[-1] == ["P202611001", "P202611002", "P202611003"]
        assert target_downloads == ["https://edor.example.com/P202611002.pdf"]
        assert [it["policyNo"] for it in job2["items"]] == ["P202611002"]
        assert job2["items"][0]["status"] == "SUCCESS"

        # Check job1 item P202611002 was marked REPAIRED
        j1_items = client.get(f"/api/v1/batch/jobs/{job1['id']}/items").json()["data"]["items"]
        old_it2 = next(i for i in j1_items if i["policyNo"] == "P202611002")
        assert old_it2["pairingState"] == "REPAIRED"
        assert old_it2["repairedByJobId"] == job2["id"]

        # Targeted policyNos + force=True re-runs P202611001 even though unchanged
        r3 = client.post(
            "/api/v1/batch/jobs",
            json={"policyNos": ["P202611001"], "force": True},
        )
        assert r3.status_code == 200, r3.text
        job3 = r3.json()["data"]["job"]
        assert job3["totalItems"] == 1
        assert job3["items"][0]["policyNo"] == "P202611001"
        assert job3["items"][0]["status"] == "SUCCESS"

        # A replacement under the same QingCloud key, or a new Oracle row at the
        # same URL, must invalidate the exact previously verified pair.
        fake_s3.put(f"{day_prefix}/b/P202611001.pdf", new_pdf_1)
        fake_oracle.add_record("P202611003", "https://edor.example.com/P202611003.pdf", row_id="R4")
        target_downloads.clear()
        r4 = client.post("/api/v1/batch/jobs", json={"force": False})
        assert r4.status_code == 200, r4.text
        job4 = r4.json()["data"]["job"]
        assert job4["configJson"]["unchangedSkippedCount"] == 1
        assert {it["policyNo"]: it["status"] for it in job4["items"]} == {
            "P202611001": "SUCCESS", "P202611003": "SUCCESS",
        }
        assert len(target_downloads) == 2


def test_batch_run_returns_503_when_oracle_not_configured(tmp_path: Path):
    settings = _oracle_settings(tmp_path, oracle_user="", oracle_password="")
    app = create_app(settings)
    app.state.s3_storage = FakeS3Storage(prefix="pdf-verify/", configured=True)
    with TestClient(app) as client:
        res = client.post("/api/v1/batch/jobs", json={})
        assert res.status_code == 503
        assert res.json()["error"]["code"] == "oracle_not_configured"


def test_oracle_thin_version_error_is_persisted_in_batch_summary(tmp_path, monkeypatch):
    oracledb = pytest.importorskip("oracledb")
    settings = _oracle_settings(tmp_path, oracle_client_mode="thin")
    engine = create_engine_from_settings(settings)
    ensure_schema(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    storage = FakeS3Storage(prefix="pdf-verify/", configured=True)
    prefix = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("ppf/new/%Y/%m/%d/")
    storage.put(f"{prefix}00/P777001.pdf", _make_pdf_bytes(["PolicyNo: P777001"]))

    def connect(**kwargs):
        raise oracledb.OperationalError("DPY-6005: test-connection-id\nDPY-3010: unsupported")

    monkeypatch.setattr(oracledb, "connect", connect)
    monkeypatch.setattr(oracledb, "is_thin_mode", lambda: True)

    try:
        with factory() as session:
            job = run_batch(
                session, storage, settings, trigger="MANUAL", prefix=prefix,
                session_factory=factory, wait_for_completion=True,
            )
            job_id = job.id
        with factory() as session:
            failed_job = session.get(BatchJobRow, job_id)
            assert failed_job.status == "FAILED"
            assert "DPY-3010" in failed_job.error_summary
            assert "ORACLE_CLIENT_MODE=thick" in failed_job.error_summary
            assert "test-connection-id" not in failed_job.error_summary
    finally:
        engine.dispose()


def test_process_pool_worker_downloads_via_http_and_compares(tmp_path: Path):
    pdf_old = _make_pdf_bytes(["PolicyNo: P777001", "ContNo: P777001", "Amnt: 1000.00"])
    pdf_new = _make_pdf_bytes(["PolicyNo: P777001", "ContNo: P777001", "Amnt: 2000.00"])

    class _PdfHandler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(len(pdf_new)))
            self.end_headers()
            self.wfile.write(pdf_new)

        def log_message(self, format, *args):  # noqa: A002
            return

    server = HTTPServer(("127.0.0.1", 0), _PdfHandler)
    port = server.server_address[1]
    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()

    try:
        db_path = tmp_path / "proc_oracle.db"
        settings = _oracle_settings(
            tmp_path,
            database_url=f"sqlite+pysqlite:///{db_path.as_posix()}",
            batch_executor_mode="process",
            batch_concurrency=1,
        )
        engine = create_engine_from_settings(settings)
        ensure_schema(engine)
        factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

        storage = DiskS3Storage(tmp_path / "disk_s3", prefix="pdf-verify/", configured=True)
        day_prefix = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("ppf/new/%Y/%m/%d/00")
        storage.put(f"{day_prefix}/P777001.pdf", pdf_old)

        oracle = FakeOraclePolicyProvider()
        oracle.add_record("P777001", f"http://127.0.0.1:{port}/P777001.pdf")

        with factory() as session:
            job = run_batch(
                session,
                storage,
                settings,
                trigger="MANUAL",
                session_factory=factory,
                oracle_provider=oracle,
                wait_for_completion=True,
            )
            items = list(
                session.scalars(select(BatchJobItemRow).where(BatchJobItemRow.job_id == job.id)).all()
            )
            # ADR-02 / Track S2: loopback 127.0.0.1 is unoverridably blocked by SSRF hard blacklist
            # inside the spawned worker process (never weakened for tests).
            assert job.status == "FAILED"
            assert len(items) == 1
            assert items[0].status == "FAILED"
            assert any(k in (items[0].error_message or "") for k in ("SSRF", "环回", "禁止", "127.0.0.1"))
        engine.dispose()
    finally:
        server.shutdown()
        server.server_close()


def test_file_cleanup_cleans_expired_downloaded_new_pdfs_only(tmp_path: Path):
    new_dir = tmp_path / "new-pdfs"
    ev_dir = tmp_path / "evidence"
    compare_dir = tmp_path / "pdf-compare"
    new_dir.mkdir(parents=True)
    ev_dir.mkdir(parents=True)
    compare_dir.mkdir(parents=True)

    expired_new = new_dir / "2026" / "11" / "01" / "BJ-OLD" / "P1.pdf"
    fresh_new = new_dir / "2026" / "12" / "03" / "BJ-NEW" / "P2.pdf"
    evidence_file = ev_dir / "VR-1" / "diff_1_new.webp"
    for p in (expired_new, fresh_new, evidence_file):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"%PDF-1.4 payload")

    stale_ts = (datetime.now(timezone.utc) - timedelta(days=10)).timestamp()
    os.utime(expired_new, (stale_ts, stale_ts))
    os.utime(evidence_file, (stale_ts, stale_ts))

    settings = _oracle_settings(
        tmp_path,
        downloaded_new_pdf_dir=str(new_dir),
        evidence_dir=str(ev_dir),
        pdf_compare_dir=str(compare_dir),
    )
    res = cleanup_expired_local_files(settings, retention_days=7)
    assert res["deletedFiles"] == 1
    assert not expired_new.exists()
    assert fresh_new.exists()
    assert evidence_file.exists()

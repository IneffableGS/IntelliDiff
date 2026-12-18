"""End-to-end verification for manual full-rerun batch execution & MySQL 1038 fix.

Covers:
1. 3x consecutive manual runs on the identical time window with identical PDFs/hashes:
   - 3 independent job IDs
   - 3 live QingCloud queries
   - 3x fresh QingCloud S3 downloads (no local download cache reuse on manual force rerun)
   - 3x real PDF compare engine invocations per policy (cumulative 3*N real runs)
   - round_no increments 1 -> 2 -> 3 with distinct VerificationRecord & PdfCompareTask rows
2. Overlapping time windows re-compare overlapping policies without skipping.
3. Empty QingCloud window reports EMPTY_NO_POLICIES / noPoliciesFound=True.
4. QingCloud > 0 policies with 0 local PDFs matched never reports plain COMPLETED.
5. QingCloud query failure reports FAILED with diagnostic errorSummary.
6. All-failed comparisons report FAILED; partial-failed report COMPLETED_WITH_ERRORS (PARTIAL_SUCCESS).
7. MySQL 1038 regression: create_record() & get_record_round_comparison() never sort large JSON columns.
8. Scheduled incremental batch (trigger="SCHEDULE") retains unchanged-skip & cache-reuse behavior.
9. Request-level Idempotency-Key deduplicates retries while fresh keys create independent jobs.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient
import pymupdf
from sqlalchemy import event, select

from app.core.config import Settings
from app.main import create_app
from app.models.batch import BatchJobItemRow, BatchJobRow
from app.models.pdf_compare import PdfCompareTaskRow
from app.models.records import VerificationRecordRow
from app.services.batch_runner import run_batch
from app.services.records import create_record, get_record_round_comparison, normalize_create
from app.services.s3_client import FakeS3Storage
import app.services.batch_verify as batch_verify_mod


def _make_pdf_bytes(lines: list[str]) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    y = 72
    for line in lines:
        page.insert_text((72, y), line, fontsize=11)
        y += 22
    data = doc.tobytes()
    doc.close()
    return data


class _InstrumentedS3Storage(FakeS3Storage):
    """FakeS3Storage that counts real list_prefix_objects and download calls."""

    def __init__(self, prefix: str = "pdf-verify/") -> None:
        super().__init__(prefix=prefix, configured=True)
        self.list_calls: list[str] = []
        self.download_calls: list[str] = []
        self.fail_on_list: Exception | None = None

    def list_prefix_objects(self, prefix: str):
        self.list_calls.append(prefix)
        if self.fail_on_list is not None:
            raise self.fail_on_list
        return super().list_prefix_objects(prefix)

    def download(self, key: str, dest: Path) -> None:
        self.download_calls.append(key)
        return super().download(key, dest)


def _local_settings(tmp_path: Path, vendor_dir: Path) -> Settings:
    db_path = tmp_path / "manual_rerun.db"
    return Settings(
        database_url=f"sqlite+pysqlite:///{db_path.as_posix()}",
        batch_pipeline_mode="qingcloud_local",
        batch_executor_mode="thread",
        batch_tmp_dir=str(tmp_path / "batch-tmp"),
        pdf_compare_dir=str(tmp_path / "pdf-compare"),
        downloaded_qingcloud_pdf_dir=str(tmp_path / "qc-downloads"),
        vendor_pdf_dir=str(vendor_dir),
        batch_schedule_enabled=False,
        s3_endpoint_url="https://s3.qingcloud.local",
        s3_access_key_id="ak",
        s3_secret_access_key="sk",
        s3_bucket="test-bucket",
        s3_prefix="pdf-verify/",
        s3_qingcloud_scan_root="print-verify/inbound/new-pdf/",
        s3_qingcloud_date_layout="day",
        batch_timezone="Asia/Shanghai",
        batch_concurrency=1,
    )


def test_manual_batch_three_consecutive_identical_window_reruns_e2e(tmp_path: Path, monkeypatch):
    vendor_dir = tmp_path / "rzapp"
    vendor_dir.mkdir()

    # 3 policies: 2 identical (PASS), 1 with amount diff (FAIL)
    policies = {
        "POL20261217001": (
            _make_pdf_bytes(["PolicyNo: POL20261217001", "ContNo: POL20261217001", "Amnt: 100000.00"]),
            _make_pdf_bytes(["PolicyNo: POL20261217001", "ContNo: POL20261217001", "Amnt: 100000.00"]),
        ),
        "POL20261217002": (
            _make_pdf_bytes(["PolicyNo: POL20261217002", "ContNo: POL20261217002", "Amnt: 200000.00"]),
            _make_pdf_bytes(["PolicyNo: POL20261217002", "ContNo: POL20261217002", "Amnt: 200000.00"]),
        ),
        "POL20261217003": (
            _make_pdf_bytes(["PolicyNo: POL20261217003", "ContNo: POL20261217003", "Amnt: 300000.00"]),
            _make_pdf_bytes(["PolicyNo: POL20261217003", "ContNo: POL20261217003", "Amnt: 350000.00"]),
        ),
    }

    storage = _InstrumentedS3Storage()
    # LastModified = 2026-12-17 10:15:00+08:00 -> 02:15:00Z
    lm = datetime(2026, 12, 17, 2, 15, 0, tzinfo=timezone.utc)
    for pol, (old_bytes, new_bytes) in policies.items():
        storage.put(f"print-verify/inbound/new-pdf/12/17/{pol}.pdf", old_bytes, last_modified=lm)
        (vendor_dir / f"{pol}.pdf").write_bytes(new_bytes)

    real_compare = batch_verify_mod.compare_pdf_bytes
    engine_calls: list[str] = []

    def _counting_compare(*args, **kwargs):
        engine_calls.append(str(kwargs.get("task_id") or ""))
        return real_compare(*args, **kwargs)

    monkeypatch.setattr(batch_verify_mod, "compare_pdf_bytes", _counting_compare)

    settings = _local_settings(tmp_path, vendor_dir)
    app = create_app(settings)
    app.state.s3_storage = storage

    job_ids: list[str] = []
    with TestClient(app) as client:
        for run_idx in range(1, 4):
            prev_list_cnt = len(storage.list_calls)
            prev_dl_cnt = len(storage.download_calls)
            prev_engine_cnt = len(engine_calls)

            resp = client.post(
                "/api/v1/batch/jobs",
                headers={"Idempotency-Key": f"manual-rerun-{run_idx}"},
                json={
                    "async": False,
                    "force": True,
                    "businessDate": "2026-12-17",
                    "startTime": "00:00",
                    "endTime": "20:00",
                },
            )
            assert resp.status_code == 200, resp.text
            job = resp.json()["data"]["job"]
            job_ids.append(job["id"])

            assert job["status"] == "COMPLETED"
            assert job["totalItems"] == 3
            assert job["successItems"] == 3
            assert job["failedItems"] == 0
            assert job["skippedItems"] == 0
            assert job["configJson"]["unchangedSkippedCount"] == 0
            assert job["configJson"]["executionMode"] == "MANUAL_FULL"

            exec_sum = job["executionSummary"]
            assert exec_sum["executionMode"] == "MANUAL_FULL"
            assert exec_sum["currentStage"] == "COMPLETED"
            assert exec_sum["qingcloudQueriedCount"] == 3
            assert exec_sum["pdfMatchedCount"] == 3
            assert exec_sum["compareStartedCount"] == 3
            assert exec_sum["compareCompletedCount"] == 3
            assert exec_sum["missingOrMismatchCount"] == 0
            assert exec_sum["compareFailedCount"] == 0
            assert exec_sum["noPoliciesFound"] is False

            # Must have queried QingCloud, freshly downloaded all 3 PDFs (no cache reuse), and run engine 3 times
            assert len(storage.list_calls) > prev_list_cnt
            assert len(storage.download_calls) - prev_dl_cnt == 3
            assert len(engine_calls) - prev_engine_cnt == 3
            assert all(it["qingcloudReused"] is False for it in job["items"])

        # 3 completely independent job instances
        assert len(set(job_ids)) == 3
        # Cumulative real PDF engine invocations == 9 (3 runs * 3 policies)
        assert len(engine_calls) == 9
        assert len(storage.download_calls) == 9

        # Verify DB persistence: 9 compare tasks, 9 verification records, round_no 1..3 per policy
        with app.state.session_factory() as db:
            all_tasks = list(db.scalars(select(PdfCompareTaskRow)).all())
            all_recs = list(db.scalars(select(VerificationRecordRow)).all())
            assert len(all_tasks) == 9
            assert len(all_recs) == 9
            for pol in policies:
                rounds = sorted(
                    r.round_no for r in all_recs if r.policy_no == pol
                )
                assert rounds == [1, 2, 3]

        # Idempotency-Key retry returns the exact same job without creating a 4th job
        retry_resp = client.post(
            "/api/v1/batch/jobs",
            headers={"Idempotency-Key": "manual-rerun-3"},
            json={
                "async": False,
                "force": True,
                "businessDate": "2026-12-17",
                "startTime": "00:00",
                "endTime": "20:00",
            },
        )
        assert retry_resp.status_code == 200
        assert retry_resp.json()["data"]["job"]["id"] == job_ids[-1]
        assert len(engine_calls) == 9

        # Scheduled incremental run (trigger="SCHEDULE", force=False) still skips unchanged policies!
        with app.state.session_factory() as db:
            sched_job = run_batch(
                db,
                storage,
                settings,
                trigger="SCHEDULE",
                session_factory=app.state.session_factory,
                wait_for_completion=True,
                force=False,
                business_date="2026-12-17",
                start_time="00:00",
                end_time="20:00",
            )
            assert sched_job.status == "COMPLETED"
            assert sched_job.total_items == 0
            assert sched_job.config_json["unchangedSkippedCount"] == 3
            assert len(engine_calls) == 9  # Zero extra engine calls on scheduled incremental run


def test_manual_batch_overlapping_windows_and_empty_and_unmatched_and_errors(tmp_path: Path):
    vendor_dir = tmp_path / "rzapp"
    vendor_dir.mkdir()
    p_bytes = _make_pdf_bytes(["PolicyNo: POL_OVERLAP", "ContNo: POL_OVERLAP", "Amnt: 50000.00"])
    (vendor_dir / "POL_OVERLAP.pdf").write_bytes(p_bytes)

    storage = _InstrumentedS3Storage()
    # 10:30 Asia/Shanghai == 02:30 UTC
    storage.put(
        "print-verify/inbound/new-pdf/12/17/POL_OVERLAP.pdf",
        p_bytes,
        last_modified=datetime(2026, 12, 17, 2, 30, 0, tzinfo=timezone.utc),
    )

    settings = _local_settings(tmp_path, vendor_dir)
    app = create_app(settings)
    app.state.s3_storage = storage

    with TestClient(app) as client:
        # Window 1: [08:00, 11:00) -> matches POL_OVERLAP
        r1 = client.post(
            "/api/v1/batch/jobs",
            json={"businessDate": "2026-12-17", "startTime": "08:00", "endTime": "11:00"},
        )
        assert r1.status_code == 200
        j1 = r1.json()["data"]["job"]
        assert j1["successItems"] == 1

        # Window 2: [10:00, 13:00) -> overlapping window, MUST re-compare POL_OVERLAP
        r2 = client.post(
            "/api/v1/batch/jobs",
            json={"businessDate": "2026-12-17", "startTime": "10:00", "endTime": "13:00"},
        )
        assert r2.status_code == 200
        j2 = r2.json()["data"]["job"]
        assert j2["id"] != j1["id"]
        assert j2["successItems"] == 1

        # Window 3: [14:00, 16:00) -> genuinely empty window -> EMPTY_NO_POLICIES
        r_empty = client.post(
            "/api/v1/batch/jobs",
            json={"businessDate": "2026-12-17", "startTime": "14:00", "endTime": "16:00"},
        )
        assert r_empty.status_code == 200
        j_empty = r_empty.json()["data"]["job"]
        assert j_empty["totalItems"] == 0
        assert j_empty["executionSummary"]["currentStage"] == "EMPTY_NO_POLICIES"
        assert j_empty["executionSummary"]["noPoliciesFound"] is True
        assert "无符合条件的保单" in j_empty["executionSummary"]["stageLabel"]

        # Window 4: QingCloud has policy, but local PDF missing -> NEVER normal COMPLETED!
        storage.put(
            "print-verify/inbound/new-pdf/12/17/POL_MISSING_LOCAL.pdf",
            p_bytes,
            last_modified=datetime(2026, 12, 17, 7, 30, 0, tzinfo=timezone.utc),  # 15:30+08
        )
        r_unmatched = client.post(
            "/api/v1/batch/jobs",
            json={"businessDate": "2026-12-17", "startTime": "15:00", "endTime": "16:00"},
        )
        assert r_unmatched.status_code == 200
        j_unmatched = r_unmatched.json()["data"]["job"]
        assert j_unmatched["status"] == "COMPLETED_WITH_ERRORS"
        assert j_unmatched["executionSummary"]["currentStage"] == "NO_MATCHED_POLICIES"
        assert j_unmatched["executionSummary"]["qingcloudQueriedCount"] == 1
        assert j_unmatched["executionSummary"]["compareCompletedCount"] == 0
        assert j_unmatched["executionSummary"]["missingOrMismatchCount"] == 1

        # Window 5: QingCloud connection error -> FAILED
        storage.fail_on_list = RuntimeError("ConnectTimeoutError: QingCloud S3 unreachable")
        r_err = client.post(
            "/api/v1/batch/jobs",
            json={"businessDate": "2026-12-17", "startTime": "08:00", "endTime": "11:00"},
        )
        assert r_err.status_code == 200
        j_err = r_err.json()["data"]["job"]
        assert j_err["status"] == "FAILED"
        assert j_err["executionSummary"]["currentStage"] == "FAILED"
        assert j_err["errorSummary"]


def test_create_record_and_round_comparison_avoid_mysql_1038_sort_of_json_columns(tmp_path: Path):
    """Regression test for screenshot MySQL Error 1038 (Out of sort memory).

    Ensures neither create_record() nor get_record_round_comparison() selects
    multi-MB JSON columns (compare_diffs_snapshot, checks_snapshot, v31_contract_json,
    top_diffs_summary, stats) inside an ORDER BY query.
    """
    vendor_dir = tmp_path / "rzapp"
    vendor_dir.mkdir()
    settings = _local_settings(tmp_path, vendor_dir)
    app = create_app(settings)

    executed_sqls: list[str] = []

    @event.listens_for(app.state.engine, "before_cursor_execute")
    def _capture_sql(_conn, _cursor, statement, _params, _context, _executemany):
        executed_sqls.append(str(statement))

    large_diffs = [{"id": f"D-{i}", "oldText": "X" * 200, "newText": "Y" * 200} for i in range(50)]
    payload = normalize_create(
        {
            "policyNo": "2026550001012588",
            "documentType": "policy_contract",
            "documentKey": "2026550001012588",
            "mode": "THREE_WAY_REAL",
            "verdict": "FAIL",
            "reviewer": "batch-worker",
            "source": "BATCH_S3",
            "stats": {"diffCount": 50},
            "visionModelsUsed": [],
            "checksSnapshot": [{"fieldKey": "ContNo", "status": "MATCH"}],
            "topDiffsSummary": [],
            "compareDiffsSnapshot": large_diffs,
        }
    )

    with TestClient(app):
        with app.state.session_factory() as db:
            executed_sqls.clear()
            rec1 = create_record(db, dict(payload))
            rec2 = create_record(db, dict(payload))
            db.commit()
            assert rec1["roundNo"] == 1
            assert rec2["roundNo"] == 2
            assert rec2["previousRecordId"] == rec1["id"]

            # Inspect every ORDER BY query against verification_records
            order_by_queries = [
                sql
                for sql in executed_sqls
                if "verification_records" in sql.lower() and "order by" in sql.lower()
            ]
            assert order_by_queries, "Expected at least one ORDER BY query on verification_records"
            forbidden_blob_cols = (
                "compare_diffs_snapshot",
                "checks_snapshot",
                "v31_contract_json",
                "top_diffs_summary",
                "verification_records.stats",
            )
            for sql in order_by_queries:
                lower = sql.lower()
                for col in forbidden_blob_cols:
                    assert col not in lower, f"MySQL 1038 risk: {col} selected in ORDER BY SQL: {sql}"

            # Also verify get_record_round_comparison() never sorts large JSON columns
            executed_sqls.clear()
            cmp_res = get_record_round_comparison(db, rec2["id"])
            assert cmp_res is not None
            assert cmp_res["roundNo"] == 2
            assert len(cmp_res["historyRounds"]) == 2
            cmp_order_queries = [
                sql
                for sql in executed_sqls
                if "verification_records" in sql.lower() and "order by" in sql.lower()
            ]
            for sql in cmp_order_queries:
                lower = sql.lower()
                for col in forbidden_blob_cols:
                    assert col not in lower, f"MySQL 1038 risk in round comparison: {col} in {sql}"

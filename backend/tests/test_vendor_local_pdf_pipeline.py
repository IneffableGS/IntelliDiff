"""Tests for local print-vendor PDF acquisition (VENDOR_PDF_DIR/{policyNo}.pdf) and exception handling."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient
import pymupdf
import pytest

from app.core.config import Settings
from app.main import create_app
from app.services.s3_client import FakeS3Storage
from app.services.vendor_pdf_loader import (
    check_vendor_pdf_dir,
    lookup_vendor_local_pdf,
    resolve_vendor_pdf_path,
    VendorPdfError,
)


def _make_pdf_bytes(text: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 100), text, fontsize=12)
    data = doc.tobytes()
    doc.close()
    return data


def test_vendor_pdf_loader_error_scenarios(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. Missing directory
    missing_dir = tmp_path / "does_not_exist"
    st = check_vendor_pdf_dir(str(missing_dir))
    assert st.ok is False and st.code == "DIR_NOT_FOUND"
    res_dir = lookup_vendor_local_pdf(str(missing_dir), "POL001")
    assert res_dir.status == "DIR_NOT_FOUND"

    # 2. Valid directory
    vdir = tmp_path / "rzpdf"
    vdir.mkdir()
    assert check_vendor_pdf_dir(str(vdir)).ok is True

    # 3. Illegal path / traversal policy numbers
    for bad_pol in ("", "../secret", "a/b", "a\\b", "POL\x001", "POL 001"):
        with pytest.raises(VendorPdfError) as exc_info:
            resolve_vendor_pdf_path(str(vdir), bad_pol)
        assert exc_info.value.code == "INVALID_PATH"
        res_bad = lookup_vendor_local_pdf(str(vdir), bad_pol)
        assert res_bad.status == "INVALID_PATH"

    # 4. File not found
    res_missing = lookup_vendor_local_pdf(str(vdir), "POL_MISSING_001")
    assert res_missing.status == "NOT_FOUND"

    # 5. Empty file (0 bytes) -> CORRUPTED_PDF
    (vdir / "POL_EMPTY.pdf").write_bytes(b"")
    res_empty = lookup_vendor_local_pdf(str(vdir), "POL_EMPTY")
    assert res_empty.status == "CORRUPTED_PDF"

    # 6. Non-PDF magic bytes -> CORRUPTED_PDF
    (vdir / "POL_BAD_MAGIC.pdf").write_bytes(b"NOT_A_PDF_HEADER_DATA")
    res_magic = lookup_vendor_local_pdf(str(vdir), "POL_BAD_MAGIC")
    assert res_magic.status == "CORRUPTED_PDF"

    # 7. Corrupted PDF body with valid %PDF- header -> CORRUPTED_PDF
    (vdir / "POL_CORRUPT.pdf").write_bytes(b"%PDF-1.4\nthis is truncated garbage")
    res_corrupt = lookup_vendor_local_pdf(str(vdir), "POL_CORRUPT", validate_content=True)
    assert res_corrupt.status == "CORRUPTED_PDF"

    # 8. Permission denied (simulated via Path.open)
    valid_bytes = _make_pdf_bytes("Policy POL_PERM")
    perm_file = vdir / "POL_PERM.pdf"
    perm_file.write_bytes(valid_bytes)

    orig_open = Path.open

    def _deny_perm(self: Path, *args, **kwargs):
        if self.name == "POL_PERM.pdf":
            raise PermissionError("Permission denied: POL_PERM.pdf")
        return orig_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", _deny_perm)
    res_perm = lookup_vendor_local_pdf(str(vdir), "POL_PERM")
    assert res_perm.status == "PERMISSION_DENIED"
    monkeypatch.setattr(Path, "open", orig_open)

    # 9. Valid PDF -> OK
    ok_file = vdir / "POL_OK_001.pdf"
    ok_file.write_bytes(_make_pdf_bytes("Policy POL_OK_001 Amount 100000"))
    res_ok = lookup_vendor_local_pdf(str(vdir), "POL_OK_001", validate_content=True)
    assert res_ok.status == "OK"
    assert res_ok.path == ok_file.resolve()
    assert res_ok.page_count == 1
    assert res_ok.file_size > 0
    assert len(res_ok.sha256) == 64


def test_qingcloud_local_batch_e2e_without_oracle(tmp_path: Path) -> None:
    """Default qingcloud_local mode reads QingCloud S3 (print platform) + VENDOR_PDF_DIR (vendor) with zero Oracle dependency."""
    vendor_dir = tmp_path / "rzpdf"
    vendor_dir.mkdir()
    pdf_a = _make_pdf_bytes("ContNo POL10001 Amnt 100000")
    pdf_b_bad = b"CORRUPT_CONTENT"
    (vendor_dir / "POL10001.pdf").write_bytes(pdf_a)
    (vendor_dir / "POL10003.pdf").write_bytes(pdf_b_bad)
    # POL10002 is intentionally absent -> SKIPPED + WAITING_PAIR

    today = datetime.now(timezone.utc).astimezone()
    date_path = today.strftime("%Y/%m/%d")
    storage = FakeS3Storage()
    storage.put(f"print-verify/inbound/new-pdf/{date_path}/POL10001.pdf", pdf_a)
    storage.put(f"print-verify/inbound/new-pdf/{date_path}/POL10002.pdf", pdf_a)
    storage.put(f"print-verify/inbound/new-pdf/{date_path}/POL10003.pdf", pdf_a)

    settings = Settings(
        database_url=f"sqlite+pysqlite:///{(tmp_path / 'local_batch.db').as_posix()}",
        batch_pipeline_mode="qingcloud_local",
        vendor_pdf_dir=str(vendor_dir),
        batch_executor_mode="thread",
        compare_use_subprocess=False,
        downloaded_qingcloud_pdf_dir=str(tmp_path / "qc-cache"),
        downloaded_new_pdf_dir=str(tmp_path / "new-cache"),
        pdf_compare_dir=str(tmp_path / "compare"),
        evidence_dir=str(tmp_path / "evidence"),
        bootstrap_admin_username="admin",
        bootstrap_admin_password="TestPassword#2026",
    )
    app = create_app(settings)
    app.state.s3_storage = storage

    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "TestPassword#2026"},
        )
        assert login.status_code == 200
        csrf = client.cookies.get("civs_csrf", "")
        headers = {"X-CSRF-Token": csrf}

        # 1. Health check reports QINGCLOUD_LOCAL ready without Oracle
        health = client.get("/api/v1/batch/health").json()["data"]
        assert health["pipelineMode"] == "QINGCLOUD_LOCAL"
        assert health["vendorPdfDirReady"] is True
        assert health["batchReady"] is True

        # 2. Trigger batch job (sync)
        run_resp = client.post(
            "/api/v1/batch/jobs",
            json={"async": False},
            headers=headers,
        )
        assert run_resp.status_code == 200, run_resp.text
        job = run_resp.json()["data"]["job"]
        assert job["source"] == "QINGCLOUD_LOCAL"
        items_by_pol = {it["policyNo"]: it for it in job["items"]}
        assert items_by_pol["POL10001"]["status"] == "SUCCESS"
        assert items_by_pol["POL10001"]["newSourceKind"] == "LOCAL_VENDOR"
        assert items_by_pol["POL10002"]["status"] == "SKIPPED"
        assert items_by_pol["POL10002"]["skipReason"] == "VENDOR_PDF_NOT_FOUND"
        assert items_by_pol["POL10002"]["pairingState"] == "WAITING_PAIR"
        assert items_by_pol["POL10003"]["status"] == "FAILED"

        # Source file in vendor_dir must remain untouched (read-only guarantee)
        assert (vendor_dir / "POL10001.pdf").is_file()

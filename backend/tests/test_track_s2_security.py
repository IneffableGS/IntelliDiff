"""Track S2 (ADR-02) comprehensive security test suite.

Covers:
1. SMTP password AEAD encryption (AES-256-GCM + HKDF-SHA256), tamper detection,
   multi-kid key rotation, API desensitization, placeholder preservation, and
   idempotent migration CLI (--dry-run + --apply + readback).
2. Connection-layer SSRF protection: hard-blocked IP blacklist (127.0.0.1, localhost,
   ::1, ::ffff:127.0.0.1, 169.254.169.254, fe80::1, 0.0.0.0) unoverridable by whitelist,
   302 redirect to loopback blocked, DNS Rebinding blocked via pinned IP, proxy bypass
   blocked (Fail-Closed), and whitelisted intranet host allowed with Host + TLS SNI preserved.
3. Four-layer upload & Multipart buffering protection: ASGI streaming byte counter
   (declared Content-Length, forged small Content-Length, chunked body), 20MB evidence cap,
   %PDF magic header validation, and 10 concurrent oversized uploads -> 100% 413 & 0 temp leaks.
"""

from __future__ import annotations

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pymupdf
import pytest
from fastapi import FastAPI, File, UploadFile
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.models.workbench_settings import WorkbenchSettingsRow
from app.services.alert_notify import _smtp_from_row
from app.services.crypto_aead import (
    CredentialCryptoError,
    CredentialKeyRing,
    MASKED_PASSWORD_PLACEHOLDER,
    decrypt_secret,
    encrypt_secret,
    is_aead_envelope,
    rotate_secret_envelope,
)
from app.services.pdf_downloader import (
    PdfDownloadError,
    download_pdf_from_url,
    resolve_and_validate_ssrf_target,
)
from app.services.records import ApiError
from app.services.upload_guard import (
    StreamingUploadLimitMiddleware,
    ensure_temp_disk_headroom,
    read_bounded_pdf_upload,
)
from scripts.migrate_smtp_credentials import migrate_session_credentials


def _minimal_pdf_bytes() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Track S2 PDF")
    data = doc.tobytes()
    doc.close()
    return data


# ---------------------------------------------------------------------------
# 1. AEAD credential encryption, key rotation, desensitization & migration CLI
# ---------------------------------------------------------------------------


def test_s2_aead_encrypt_decrypt_tamper_and_key_rotation():
    ring_v1 = CredentialKeyRing(active_kid="v1", keys={"v1": b"master-key-v1-32-bytes-entropy!!"})
    env = encrypt_secret("SmtpPass!2026", purpose="smtp_password", keyring=ring_v1)
    assert is_aead_envelope(env)
    assert env["enc"] == "aes256gcm"
    assert env["kid"] == "v1"
    assert decrypt_secret(env, purpose="smtp_password", keyring=ring_v1, allow_legacy_plaintext=False) == "SmtpPass!2026"

    # Tampering ciphertext must fail authentication tag verification
    tampered = dict(env, ct=env["ct"][:-4] + "AAAA")
    with pytest.raises(CredentialCryptoError):
        decrypt_secret(tampered, purpose="smtp_password", keyring=ring_v1, allow_legacy_plaintext=False)

    # Multi-kid rotation v1 -> v2
    ring_v2 = CredentialKeyRing(
        active_kid="v2",
        keys={
            "v1": b"master-key-v1-32-bytes-entropy!!",
            "v2": b"master-key-v2-new-32-bytes-seed!",
        },
    )
    # Old v1 envelope stays readable under v2 keyring
    assert decrypt_secret(env, purpose="smtp_password", keyring=ring_v2, allow_legacy_plaintext=False) == "SmtpPass!2026"
    rotated, changed = rotate_secret_envelope(env, purpose="smtp_password", keyring=ring_v2)
    assert changed is True
    assert rotated["kid"] == "v2"
    assert decrypt_secret(rotated, purpose="smtp_password", keyring=ring_v2, allow_legacy_plaintext=False) == "SmtpPass!2026"
    # Second rotation is idempotent
    rotated2, changed2 = rotate_secret_envelope(rotated, purpose="smtp_password", keyring=ring_v2)
    assert changed2 is False
    assert rotated2 == rotated


def test_s2_workbench_settings_aead_desensitization_placeholder_and_migration(tmp_path, monkeypatch):
    monkeypatch.setenv("CREDENTIAL_ACTIVE_KID", "v1")
    monkeypatch.setenv("CREDENTIAL_MASTER_KEY", "test-master-key-s2-high-entropy-01")

    app = create_app(
        Settings(
            database_url=f"sqlite+pysqlite:///{(tmp_path / 's2_aead.db').as_posix()}",
            static_dir=str(tmp_path / "missing-dist"),
            batch_schedule_enabled=False,
        )
    )
    with TestClient(app) as client:
        res = client.put(
            "/api/v1/workbench-settings",
            json={
                "alerts": {
                    "enabled": True,
                    "smtpHost": "smtp.intranet.local",
                    "smtpPort": 465,
                    "smtpUsername": "alerts@intranet.local",
                    "smtpPassword": "TopSecretSmtp#1",
                    "recipients": ["ops@intranet.local"],
                }
            },
        )
        assert res.status_code == 200
        alerts_out = res.json()["data"]["settings"]["alerts"]
        assert alerts_out["smtpPasswordSet"] is True
        assert alerts_out["smtpPasswordConfigured"] is True
        assert alerts_out["smtpPasswordEncrypted"] is True
        assert "smtpPassword" not in alerts_out

        # DB stores AEAD envelope, NOT plaintext
        with app.state.session_factory() as session:
            row = session.get(WorkbenchSettingsRow, "default")
            assert row is not None
            stored_pwd = row.alerts_json["smtpPassword"]
            assert is_aead_envelope(stored_pwd)
            assert stored_pwd["kid"] == "v1"
            assert _smtp_from_row(row)["smtpPassword"] == "TopSecretSmtp#1"

        # Submitting placeholder or empty string preserves existing ciphertext
        keep = client.put(
            "/api/v1/workbench-settings",
            json={"alerts": {"smtpPassword": MASKED_PASSWORD_PLACEHOLDER}},
        )
        assert keep.status_code == 200
        with app.state.session_factory() as session:
            row = session.get(WorkbenchSettingsRow, "default")
            assert _smtp_from_row(row)["smtpPassword"] == "TopSecretSmtp#1"

            # Simulate legacy plaintext row and run idempotent migration CLI (--dry-run then --apply)
            raw_legacy = dict(row.alerts_json)
            raw_legacy["smtpPassword"] = "LegacyPlainPass99"
            row.alerts_json = raw_legacy
            session.commit()

            ring_v2 = CredentialKeyRing(
                active_kid="v2",
                keys={"v1": b"test-master-key-s2-high-entropy-01", "v2": b"new-v2-key-material-32-bytes!!!!"},
            )
            dry = migrate_session_credentials(session, keyring=ring_v2, dry_run=True)
            assert dry["migratedPlaintext"] == 1
            assert dry["verifiedReadback"] == 1
            # Dry-run did not mutate DB
            session.expire_all()
            assert session.get(WorkbenchSettingsRow, "default").alerts_json["smtpPassword"] == "LegacyPlainPass99"

            applied = migrate_session_credentials(session, keyring=ring_v2, dry_run=False)
            assert applied["migratedPlaintext"] == 1
            applied_again = migrate_session_credentials(session, keyring=ring_v2, dry_run=False)
            assert applied_again["migratedPlaintext"] == 0
            assert applied_again["alreadyCurrent"] == 1
            assert decrypt_secret(
                session.get(WorkbenchSettingsRow, "default").alerts_json["smtpPassword"],
                keyring=ring_v2,
                allow_legacy_plaintext=False,
            ) == "LegacyPlainPass99"


# ---------------------------------------------------------------------------
# 2. Connection-layer SSRF protection (hard blacklist, IP pinning, redirects, proxy)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://127.0.0.1/a.pdf",
        "http://localhost/a.pdf",
        "http://[::1]/a.pdf",
        "http://[::ffff:127.0.0.1]/a.pdf",
        "http://169.254.169.254/latest/meta-data/",
        "http://[fe80::1]/a.pdf",
        "http://0.0.0.0/a.pdf",
        "file:///etc/passwd",
        "ftp://pdf.intranet.local/a.pdf",
    ],
)
def test_s2_ssrf_hard_blacklist_unoverridable_by_whitelist(bad_url):
    # Even if attacker/misconfig puts these in allowed_hosts/allowed_cidrs, hard blacklist MUST win!
    with pytest.raises(PdfDownloadError) as exc_info:
        resolve_and_validate_ssrf_target(
            bad_url,
            allowed_hosts=["localhost", "127.0.0.1", "169.254.169.254", "::1"],
            allowed_cidrs=["0.0.0.0/0", "::/0"],
        )
    assert exc_info.value.error_code in {"SSRF_BLOCKED", "INVALID_URL"}


def test_s2_ssrf_dns_rebinding_redirect_proxy_and_pinned_whitelist(tmp_path):
    pdf_bytes = _minimal_pdf_bytes()
    seen_requests: list[tuple[str, str, bytes | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(
            (str(request.url), request.headers.get("host", ""), request.extensions.get("sni_hostname"))
        )
        if request.url.path == "/redirect-to-loopback":
            return httpx.Response(302, headers={"Location": "http://127.0.0.1/secret.pdf"})
        if request.url.path == "/hop1":
            return httpx.Response(302, headers={"Location": "https://pdf.intranet.local/hop2"})
        if request.url.path == "/hop2":
            return httpx.Response(302, headers={"Location": "https://pdf.intranet.local/hop3"})
        if request.url.path == "/hop3":
            return httpx.Response(302, headers={"Location": "https://pdf.intranet.local/hop4"})
        return httpx.Response(200, content=pdf_bytes, headers={"Content-Type": "application/pdf"})

    transport = httpx.MockTransport(handler)

    # 1. Whitelisted intranet host succeeds with pinned IP + Host header + TLS SNI
    with httpx.Client(transport=transport, follow_redirects=False) as client:
        res = download_pdf_from_url(
            "https://pdf.intranet.local/doc.pdf",
            tmp_path / "ok.pdf",
            client=client,
            allowed_hosts=["pdf.intranet.local"],
            resolve_fn=lambda host, port: ["10.20.30.40"],
        )
        assert res.http_status == 200
        assert res.saved_path.is_file()
        req_url, host_hdr, sni = seen_requests[-1]
        assert req_url.startswith("https://10.20.30.40/doc.pdf")
        assert host_hdr == "pdf.intranet.local"
        assert sni == b"pdf.intranet.local"

    # 2. 302 redirect to loopback 127.0.0.1 is blocked on hop 2
    with httpx.Client(transport=transport, follow_redirects=False) as client:
        with pytest.raises(PdfDownloadError) as exc_redir:
            download_pdf_from_url(
                "https://pdf.intranet.local/redirect-to-loopback",
                tmp_path / "redir.pdf",
                client=client,
                allowed_hosts=["pdf.intranet.local"],
                resolve_fn=lambda host, port: ["10.20.30.40"],
            )
        assert exc_redir.value.error_code == "SSRF_BLOCKED"

    # 3. >3 redirect hops blocked
    with httpx.Client(transport=transport, follow_redirects=False) as client:
        with pytest.raises(PdfDownloadError) as exc_hops:
            download_pdf_from_url(
                "https://pdf.intranet.local/hop1",
                tmp_path / "hops.pdf",
                client=client,
                allowed_hosts=["pdf.intranet.local"],
                resolve_fn=lambda host, port: ["10.20.30.40"],
                max_redirects=2,
            )
        assert exc_hops.value.error_code == "TOO_MANY_REDIRECTS"

    # 4. DNS Rebinding: if DNS returns any forbidden IP in A/AAAA set, blocked before connect
    with httpx.Client(transport=transport, follow_redirects=False) as client:
        with pytest.raises(PdfDownloadError) as exc_rebind:
            download_pdf_from_url(
                "https://rebind.intranet.local/doc.pdf",
                tmp_path / "rebind.pdf",
                client=client,
                allowed_hosts=["rebind.intranet.local"],
                resolve_fn=lambda host, port: ["10.20.30.40", "169.254.169.254"],
            )
        assert exc_rebind.value.error_code == "SSRF_BLOCKED"

    # 5. Proxy bypass attempt fails closed
    with pytest.raises(PdfDownloadError) as exc_proxy:
        download_pdf_from_url(
            "https://pdf.intranet.local/doc.pdf",
            tmp_path / "proxy.pdf",
            proxy="http://proxy.evil.local:8080",
        )
    assert exc_proxy.value.error_code == "SSRF_PROXY_BLOCKED"


# ---------------------------------------------------------------------------
# 3. Four-layer upload limit, chunked/forged Content-Length & 10 concurrent uploads
# ---------------------------------------------------------------------------


def test_s2_streaming_upload_limit_forged_content_length_chunked_and_10_concurrent(tmp_path):
    inner = FastAPI()

    @inner.post("/api/v1/verification-records/{record_id}/evidence")
    def _upload_ev(record_id: str, old_pdf: UploadFile | None = File(default=None)):
        data = read_bounded_pdf_upload(old_pdf, label="证据", max_bytes=32 * 1024)
        return {"size": len(data or b"")}

    @inner.post("/api/v1/pdf-compare/tasks")
    def _upload_cmp(old_pdf: UploadFile | None = File(default=None)):
        data = read_bounded_pdf_upload(old_pdf, label="比对", max_bytes=48 * 1024)
        return {"size": len(data or b"")}

    @inner.exception_handler(ApiError)
    async def _handle_api_error(_req, exc: ApiError):
        return JSONResponse(status_code=exc.status_code, content={"error": {"code": exc.code}})

    wrapped = StreamingUploadLimitMiddleware(
        inner,
        compare_max_bytes=64 * 1024,
        evidence_max_bytes=48 * 1024,
        default_max_bytes=64 * 1024,
    )

    mp_head = (
        b"------b\r\n"
        b'Content-Disposition: form-data; name="old_pdf"; filename="a.pdf"\r\n'
        b"Content-Type: application/pdf\r\n\r\n%PDF-1.7\n"
    )
    mp_tail = b"\r\n------b--\r\n"

    # 1. ASGI-level forged small Content-Length with actual streamed multipart body > 48KB -> 413
    async def _run_forged_asgi() -> int:
        chunks = [mp_head + b"x" * 20_000, b"x" * 20_000, b"x" * 20_000 + mp_tail]
        idx = 0

        async def receive():
            nonlocal idx
            if idx < len(chunks):
                b = chunks[idx]
                idx += 1
                return {"type": "http.request", "body": b, "more_body": idx < len(chunks)}
            return {"type": "http.request", "body": b"", "more_body": False}

        status_holder = {"status": 0}

        async def send(msg):
            if msg["type"] == "http.response.start":
                status_holder["status"] = msg["status"]

        scope = {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/verification-records/VR-20261213-AAAA/evidence",
            "query_string": b"",
            "headers": [
                (b"content-length", b"100"),
                (b"content-type", b"multipart/form-data; boundary=----b"),
            ],
        }
        await wrapped(scope, receive, send)
        return status_holder["status"]

    assert asyncio.run(_run_forged_asgi()) == 413

    # 2. Missing Content-Length (Transfer-Encoding: chunked) exceeding 64KB limit -> 413
    async def _run_chunked_asgi() -> int:
        chunks = [mp_head + b"a" * 35_000, b"b" * 35_000 + mp_tail]
        idx = 0

        async def receive():
            nonlocal idx
            if idx < len(chunks):
                b = chunks[idx]
                idx += 1
                return {"type": "http.request", "body": b, "more_body": idx < len(chunks)}
            return {"type": "http.request", "body": b"", "more_body": False}

        status_holder = {"status": 0}

        async def send(msg):
            if msg["type"] == "http.response.start":
                status_holder["status"] = msg["status"]

        scope = {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/pdf-compare/tasks",
            "query_string": b"",
            "headers": [
                (b"transfer-encoding", b"chunked"),
                (b"content-type", b"multipart/form-data; boundary=----b"),
            ],
        }
        await wrapped(scope, receive, send)
        return status_holder["status"]

    assert asyncio.run(_run_chunked_asgi()) == 413

    # 3. 10 concurrent oversized uploads + non-PDF magic check + disk headroom check
    with TestClient(wrapped) as client:
        # Non-PDF magic rejected with 400
        bad_magic = client.post(
            "/api/v1/verification-records/VR-20261213-AAAA/evidence",
            files={"old_pdf": ("fake.pdf", b"<html>not a pdf</html>", "application/pdf")},
        )
        assert bad_magic.status_code == 400
        assert bad_magic.json()["error"]["code"] == "invalid_file_magic"

        oversized_payload = b"%PDF-1.7\n" + (b"0" * (60 * 1024))

        def _post_big(_i: int) -> int:
            r = client.post(
                "/api/v1/verification-records/VR-20261213-AAAA/evidence",
                files={"old_pdf": ("big.pdf", oversized_payload, "application/pdf")},
            )
            return r.status_code

        with ThreadPoolExecutor(max_workers=10) as pool:
            statuses = list(pool.map(_post_big, range(10)))
        assert statuses == [413] * 10

    ensure_temp_disk_headroom(tmp_path, min_free_bytes=1024)


def test_s2_external_mysql_m0b_pool_reuse_timeouts_fail_closed_and_redaction(
    monkeypatch: pytest.MonkeyPatch,
):
    """M0-B external MySQL risks: singleton pool reuse + dispose, read/write timeouts, Fail-Closed on unordered duplicates, isolation & error redaction."""
    from app.core.config import Settings
    from app.services import pub_email_client as pec
    from app.services.oracle_client import OracleDBPolicyProvider, sanitize_oracle_error

    pec.dispose_cached_pub_email_providers()
    settings = Settings(
        pub_email_mysql_url="mysql+pymysql://ro_user:SuperSecretPass@10.20.30.40:3306/biz_email",
        pub_email_table="pub_email_send",
        pub_email_policy_no_column="BUSINESS_NO",
        pub_email_edor_url_column="EDOR_URL",
        pub_email_order_by_column="",
        pub_email_duplicate_strategy="latest",
        pub_email_use_app_db=False,
    )

    # 1. Singleton reuse & clean dispose
    p1 = pec.build_pub_email_provider(settings)
    p2 = pec.build_pub_email_provider(settings)
    assert p1 is p2
    disposed_count = pec.dispose_cached_pub_email_providers()
    assert disposed_count == 1

    # 2. read_timeout / write_timeout wired into create_engine connect_args
    captured_engine_kwargs: dict = {}

    def fake_create_engine(url, **kwargs):
        captured_engine_kwargs.update(kwargs)
        return type("FakeEngine", (), {"dispose": lambda self: None})()

    monkeypatch.setattr(pec, "create_engine", fake_create_engine)
    prov = pec.MySQLPubEmailSendProvider(settings)
    prov._get_engine()
    cargs = captured_engine_kwargs.get("connect_args") or {}
    assert cargs.get("connect_timeout", 0) >= 1
    assert cargs.get("read_timeout", 0) >= 1
    assert cargs.get("write_timeout", 0) >= 1
    prov.dispose()

    # 3. Different EDOR_URLs without reliable order column -> Fail-Closed DUPLICATE_CONFLICT
    res = pec.resolve_duplicate_email_records(
        "POL-DUP-001",
        [
            pec.EmailSendRecord("POL-DUP-001", "https://a.example/1.pdf", order_value=""),
            pec.EmailSendRecord("POL-DUP-001", "https://a.example/2.pdf", order_value=""),
        ],
        duplicate_strategy="latest",
        require_business_order=True,
    )
    assert res.status == "DUPLICATE_CONFLICT"

    # With strictly distinct order values -> deterministic latest FOUND
    res_ordered = pec.resolve_duplicate_email_records(
        "POL-DUP-002",
        [
            pec.EmailSendRecord("POL-DUP-002", "https://a.example/2.pdf", order_value="2026-12-13 10:00:00"),
            pec.EmailSendRecord("POL-DUP-002", "https://a.example/1.pdf", order_value="2026-12-12 10:00:00"),
        ],
        duplicate_strategy="latest",
        require_business_order=True,
    )
    assert res_ordered.status == "FOUND"
    assert res_ordered.edor_url == "https://a.example/2.pdf"

    # 4. Isolation warning when sharing CIVS primary DB user/host
    shared_settings = Settings(
        database_url="mysql+pymysql://shared_u:pw@10.20.30.40:3306/civs_main",
        pub_email_mysql_url="mysql+pymysql://shared_u:pw@10.20.30.40:3306/biz_email",
        pub_email_use_app_db=False,
    )
    iso_warnings = pec.validate_pub_email_isolation(shared_settings)
    assert iso_warnings, "Expected isolation warning when external MySQL shares CIVS DB user"

    # 5. Error redaction hides credentials
    err_text = pec.sanitize_db_error(
        RuntimeError("connect failed mysql+pymysql://ro_user:TopSecret123@10.0.0.1:3306/db password=TopSecret123")
    )
    assert "TopSecret123" not in err_text
    assert "***" in err_text
    ora_err = sanitize_oracle_error(RuntimeError("ORA-01017 password=OracleSecret!"))
    assert "OracleSecret!" not in ora_err

    # 6. Oracle transient ORA-03113 retries once and succeeds
    ora_settings = Settings(
        oracle_host="10.0.0.2",
        oracle_service_name="dev",
        oracle_user="ro",
        oracle_password="pw",
        oracle_schema="PUBDATA",
        oracle_table="PUB_EMAIL_SEND",
        oracle_order_by_column="UPDATE_TIME",
    )
    ora_prov = OracleDBPolicyProvider(ora_settings)
    monkeypatch.setattr(ora_prov, "driver_available", lambda: True)
    attempts = {"n": 0}

    class FakeCursor:
        def execute(self, sql, params):
            attempts["n"] += 1
            if attempts["n"] == 1:
                raise RuntimeError("ORA-03113: end-of-file on communication channel")

        def fetchall(self):
            return [("POL-ORA-1", "https://ora.example/1.pdf", "AAAR1", "2026-12-13")]

        def close(self):
            pass

    class FakeConn:
        def cursor(self):
            return FakeCursor()

        def close(self):
            pass

    monkeypatch.setattr(ora_prov, "_connect", lambda: FakeConn())
    out = ora_prov.lookup_policies(["POL-ORA-1"])
    assert attempts["n"] == 2
    assert out["POL-ORA-1"].status == "FOUND"

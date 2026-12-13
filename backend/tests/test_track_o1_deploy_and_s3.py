"""Track O1 tests: Dockerfile non-root, nginx tiered timeouts & proxy headers, entrypoint read-only guard, Pillow dep & S3 proxy/TLS."""

from __future__ import annotations

import os
import sys
import types
from pathlib import Path

import pytest

from app.core.config import Settings
from app.services.s3_client import BotoS3Storage

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_o1_dockerfiles_non_root_and_lockfile_build():
    fe = (REPO_ROOT / "deploy" / "Dockerfile.frontend").read_text(encoding="utf-8")
    assert "package-lock.json" in fe
    assert "npm ci" in fe
    assert "npm run build" in fe

    be = (REPO_ROOT / "deploy" / "Dockerfile.backend").read_text(encoding="utf-8")
    assert "useradd -r -g civs" in be
    assert "USER civs" in be
    assert "chown -R civs:civs /app" in be


def test_o1_nginx_tiered_timeouts_and_forwarded_headers():
    conf = (REPO_ROOT / "deploy" / "nginx.conf").read_text(encoding="utf-8")
    active_lines = "\n".join(l for l in conf.splitlines() if not l.lstrip().startswith("#"))
    assert "client_max_body_size 100m;" in active_lines
    # Long-running compare/batch/export routes aligned to Roadmap v2.1.1 (900s), while standard /api/ stays 60s
    assert "proxy_read_timeout 900s;" in active_lines
    assert "proxy_read_timeout 60s;" in active_lines
    assert active_lines.count("proxy_read_timeout 900s;") == 1
    assert active_lines.count("proxy_read_timeout 60s;") == 1
    # Required reverse-proxy headers for S1 HTTPS cookie Secure & real client IP
    for hdr in ("X-Real-IP", "X-Forwarded-For", "X-Forwarded-Proto", "X-Forwarded-Host"):
        assert hdr in active_lines, f"Missing proxy header {hdr} in deploy/nginx.conf"


def test_o1_compose_ocr_det_max_side_len_restored_to_2000():
    compose = (REPO_ROOT / "deploy" / "docker-compose.yml").read_text(encoding="utf-8")
    assert "OCR_DET_MAX_SIDE_LEN: ${OCR_DET_MAX_SIDE_LEN:-2000}" in compose
    assert "OCR_DET_MAX_SIDE_LEN:-1600" not in compose


def test_o1_entrypoint_forbids_implicit_stamp_and_auto_upgrade():
    """M0-DEF-01: entrypoint must never run alembic stamp head or alembic upgrade head."""
    script = (REPO_ROOT / "deploy" / "docker-entrypoint.sh").read_text(encoding="utf-8")
    active_lines = "\n".join(l for l in script.splitlines() if not l.lstrip().startswith("#"))
    assert "alembic stamp head" not in active_lines
    assert "alembic upgrade head" not in active_lines
    assert "alembic_version" in active_lines
    assert "FAIL-CLOSED" in active_lines


def test_o1_pyproject_declares_pillow_and_security_deps():
    toml_text = (REPO_ROOT / "backend" / "pyproject.toml").read_text(encoding="utf-8")
    assert "Pillow>=" in toml_text
    assert "cryptography>=" in toml_text
    assert "httpx>=" in toml_text


def test_o1_s3_client_bypass_proxy_and_verify_ssl_effective(monkeypatch: pytest.MonkeyPatch):
    captured: list[dict] = []

    class FakeConfig:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    fake_botocore = types.ModuleType("botocore")
    fake_botocore_config = types.ModuleType("botocore.config")
    fake_botocore_config.Config = FakeConfig
    fake_boto3 = types.ModuleType("boto3")

    def fake_client(**kwargs):
        captured.append(kwargs)
        return object()

    fake_boto3.client = fake_client
    monkeypatch.setitem(sys.modules, "botocore", fake_botocore)
    monkeypatch.setitem(sys.modules, "botocore.config", fake_botocore_config)
    monkeypatch.setitem(sys.modules, "boto3", fake_boto3)
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)

    # 1. S3_BYPASS_PROXY=True + S3_VERIFY_SSL=False
    s1 = Settings(
        s3_endpoint_url="https://s3.intranet.local:9000",
        s3_access_key_id="ak",
        s3_secret_access_key="sk",
        s3_bucket="civs-bucket",
        s3_bypass_proxy=True,
        s3_verify_ssl=False,
        s3_ca_bundle="",
    )
    BotoS3Storage(s1)._get_client()
    assert len(captured) == 1
    assert captured[0]["verify"] is False
    assert captured[0]["config"].kwargs.get("proxies") == {}
    assert "s3.intranet.local" in (os.environ.get("NO_PROXY") or "")

    # 2. S3_CA_BUNDLE overrides S3_VERIFY_SSL
    s2 = Settings(
        s3_endpoint_url="https://s3.intranet.local:9000",
        s3_access_key_id="ak",
        s3_secret_access_key="sk",
        s3_bucket="civs-bucket",
        s3_bypass_proxy=False,
        s3_verify_ssl=False,
        s3_ca_bundle="/etc/ssl/certs/corp-ca.pem",
    )
    BotoS3Storage(s2)._get_client()
    assert len(captured) == 2
    assert captured[1]["verify"] == "/etc/ssl/certs/corp-ca.pem"
    assert "proxies" not in captured[1]["config"].kwargs

    # 3. Default S3_VERIFY_SSL=True with empty CA bundle -> verify=True
    s3 = Settings(
        s3_endpoint_url="https://s3.intranet.local:9000",
        s3_access_key_id="ak",
        s3_secret_access_key="sk",
        s3_bucket="civs-bucket",
        s3_bypass_proxy=False,
        s3_verify_ssl=True,
        s3_ca_bundle="",
    )
    BotoS3Storage(s3)._get_client()
    assert captured[2]["verify"] is True

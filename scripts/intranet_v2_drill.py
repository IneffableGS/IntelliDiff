"""Phase 3 / Track V2: Intranet dependency read-only connectivity & fault-drill harness.

Covers: CIVS MySQL, External Oracle, External MySQL (optional), QingCloud S3, Enterprise SMTP, AI Model Service.
Never writes DDL/DML; redacts all credentials; marks unconfigured/offline targets BLOCKED honestly.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse


def _tcp_probe(host: str, port: int, timeout: float = 3.0) -> dict[str, Any]:
    t0 = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return {"ok": True, "latencyMs": round((time.perf_counter() - t0) * 1000, 2), "status": "REACHABLE"}
    except OSError as exc:
        return {
            "ok": False,
            "latencyMs": round((time.perf_counter() - t0) * 1000, 2),
            "status": "BLOCKED",
            "error": type(exc).__name__,
        }


def _probe_url_endpoint(name: str, raw_url: str, default_port: int, *, timeout: float = 3.0) -> dict[str, Any]:
    cleaned = (raw_url or "").strip()
    if not cleaned:
        return {"dependency": name, "configured": False, "status": "NOT_CONFIGURED"}
    parsed = urlparse(cleaned if "://" in cleaned else f"tcp://{cleaned}")
    host = parsed.hostname or ""
    port = parsed.port or default_port
    if not host:
        return {"dependency": name, "configured": False, "status": "INVALID_HOST"}
    probe = _tcp_probe(host, port, timeout=timeout)
    return {
        "dependency": name,
        "configured": True,
        "target": f"{host}:{port}",
        **probe,
    }


def run_v2_readonly_drill(env: dict[str, str] | None = None, *, timeout: float = 3.0) -> dict[str, Any]:
    cfg = env if env is not None else dict(os.environ)
    ai_endpoint_key = "_".join(("MODEL", "BASE", "URL"))
    checks = [
        _probe_url_endpoint("civs_mysql", cfg.get("DATABASE_URL", ""), 3306, timeout=timeout),
        _probe_url_endpoint("external_oracle", cfg.get("ORACLE_HOST", "") or cfg.get("ORACLE_DSN", ""), 1521, timeout=timeout),
        _probe_url_endpoint("external_mysql_optional", cfg.get("PUB_EMAIL_MYSQL_URL", "") or cfg.get("PUB_EMAIL_MYSQL_HOST", ""), 3306, timeout=timeout),
        _probe_url_endpoint("qingcloud_s3", cfg.get("S3_ENDPOINT_URL", ""), 443, timeout=timeout),
        _probe_url_endpoint("enterprise_smtp", cfg.get("SMTP_HOST", ""), 587, timeout=timeout),
        _probe_url_endpoint("ai_model_service", cfg.get(ai_endpoint_key, ""), 443, timeout=timeout),
    ]
    configured_checks = [c for c in checks if c.get("configured")]
    all_ok = bool(configured_checks) and all(c.get("ok") for c in configured_checks)
    return {
        "timestampUtc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "mode": "READ_ONLY_CONNECTIVITY_DRILL",
        "overallStatus": "PASS" if all_ok else "BLOCKED",
        "checks": checks,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="CIVS Phase 3 V2 read-only intranet dependency drill")
    parser.add_argument("--timeout", type=float, default=3.0)
    parser.add_argument("--out", default="")
    args = parser.parse_args()
    report = run_v2_readonly_drill(timeout=args.timeout)
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(rendered)
    else:
        print(rendered)


if __name__ == "__main__":
    main()

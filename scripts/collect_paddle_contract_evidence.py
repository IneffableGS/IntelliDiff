#!/usr/bin/env python3
"""Read-Only PaddleOCR-VL-1.8 / PP-OCRv5 Contract & Host Evidence Collector.

Purpose (API_CONTRACT_SOURCE_INCOMPLETE remediation):
  Collects authoritative, sanitized evidence on the authorized intranet model host
  (`10.154.0.54`) or from the IntelliDiff host (`10.154.0.73`) so the real Paddle API
  contract, listening address/port, hardware spec (4C8G vs 8C16G), and schema can be
  verified BEFORE enabling Document AI integration.

Strict Safety Invariants:
  - 100% READ-ONLY: never restarts services, edits configs, installs packages, or mutates files.
  - ZERO INFERENCE BY DEFAULT: only runs low-cost host/listen/OpenAPI/health probes unless
    `--with-sample-inference` AND `--sample-image` are explicitly supplied by an operator.
  - ZERO CREDENTIAL LEAKAGE: redacts tokens/passwords/secrets and never prints Authorization headers.
  - NEVER CONNECTS TO UNAUTHORIZED TARGETS: requires explicit `--base-url` + `--allowed-hosts`
    (or `--host-only` for local OS/process inspection without HTTP).
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import platform
import re
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

_SECRET_RE = re.compile(
    r"(?i)(authorization|bearer|token|secret|password|passwd|api[_-]?key)\s*[:=]\s*([^\s,;'\"\}]+)"
)
_ENV_ALLOWLIST = frozenset(
    {
        "ACTIVE_PROFILE",
        "PADDLE_PDX_CPU_NUM_THREADS",
        "OMP_NUM_THREADS",
        "MKL_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "FLAGS_use_mkldnn",
        "CPU_THREADS",
        "HOST",
        "PORT",
        "LANG",
        "LC_ALL",
    }
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _redact(text: str, max_chars: int = 800) -> str:
    out = _SECRET_RE.sub(r"\1=***", str(text or ""))
    return out[:max_chars] + ("..." if len(out) > max_chars else "")


def _run_readonly_cmd(cmd: list[str], timeout: float = 5.0) -> dict[str, Any]:
    try:
        cp = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return {
            "cmd": " ".join(cmd),
            "exitCode": cp.returncode,
            "stdout": _redact(cp.stdout.strip(), 2000),
            "stderr": _redact(cp.stderr.strip(), 500),
        }
    except Exception as exc:  # noqa: BLE001
        return {"cmd": " ".join(cmd), "error": f"{type(exc).__name__}: {exc}"}


def collect_local_host_facts(port: int = 8080) -> dict[str, Any]:
    facts: dict[str, Any] = {
        "capturedAt": _utc_now_iso(),
        "hostname": socket.gethostname(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "pythonVersion": platform.python_version(),
        "logicalCpus": os.cpu_count(),
        "safeEnvVars": {k: os.environ[k] for k in sorted(_ENV_ALLOWLIST) if k in os.environ},
        "linuxDetails": {},
        "installedPaddleVersions": {},
    }
    for pkg in ("paddlepaddle", "paddle", "paddlex", "paddleocr", "fastapi", "uvicorn"):
        try:
            import importlib.metadata as md

            facts["installedPaddleVersions"][pkg] = md.version(pkg)
        except Exception:
            pass

    if os.name == "posix":
        for label, path in (
            ("meminfo", "/proc/meminfo"),
            ("v1_mem_limit", "/sys/fs/cgroup/memory/memory.limit_in_bytes"),
            ("v1_mem_max", "/sys/fs/cgroup/memory/memory.max_usage_in_bytes"),
            ("v1_mem_failcnt", "/sys/fs/cgroup/memory/memory.failcnt"),
            ("v1_cpu_quota", "/sys/fs/cgroup/cpu/cpu.cfs_quota_us"),
            ("v1_cpu_period", "/sys/fs/cgroup/cpu/cpu.cfs_period_us"),
            ("v2_mem_max", "/sys/fs/cgroup/memory.max"),
            ("v2_cpu_max", "/sys/fs/cgroup/cpu.max"),
        ):
            p = Path(path)
            if p.is_file():
                try:
                    raw = p.read_text(encoding="utf-8", errors="replace").strip()
                    facts["linuxDetails"][label] = raw[:1200] if label == "meminfo" else raw
                except OSError:
                    pass
        facts["linuxDetails"]["ssListenPort"] = _run_readonly_cmd(["ss", "-ltnp", f"sport = :{port}"])
        facts["linuxDetails"]["freeMem"] = _run_readonly_cmd(["free", "-h"])
        facts["linuxDetails"]["swapon"] = _run_readonly_cmd(["swapon", "--show"])
    return facts


def probe_tcp(host: str, port: int, timeout: float = 5.0) -> dict[str, Any]:
    t0 = time.monotonic()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return {
                "host": host,
                "port": port,
                "reachable": True,
                "latencyMs": round((time.monotonic() - t0) * 1000.0, 2),
                "error": "",
            }
    except OSError as exc:
        return {
            "host": host,
            "port": port,
            "reachable": False,
            "latencyMs": round((time.monotonic() - t0) * 1000.0, 2),
            "errno": getattr(exc, "errno", None),
            "winerror": getattr(exc, "winerror", None),
            "error": f"{type(exc).__name__}: {exc}",
        }


def _summarize_json_shape(obj: Any, depth: int = 0) -> Any:
    """Produce a redacted structural summary (keys, types, lengths) without leaking raw text."""
    if depth >= 4:
        return type(obj).__name__
    if isinstance(obj, dict):
        return {str(k): _summarize_json_shape(v, depth + 1) for k, v in list(obj.items())[:30]}
    if isinstance(obj, list):
        return {
            "type": "list",
            "len": len(obj),
            "firstItemShape": _summarize_json_shape(obj[0], depth + 1) if obj else None,
        }
    if isinstance(obj, str):
        return f"str(len={len(obj)})"
    return f"{type(obj).__name__}({obj!r})" if isinstance(obj, (int, float, bool)) or obj is None else type(obj).__name__


def probe_http_contract(
    *,
    base_url: str,
    allowed_hosts: list[str],
    auth_token: str = "",
    auth_header: str = "Authorization",
    verify_ssl: bool = True,
    timeout: float = 10.0,
    with_sample_inference: bool = False,
    sample_image: str = "",
    inference_route: str = "/ocr",
    inference_timeout: float = 60.0,
) -> dict[str, Any]:
    parsed = urlsplit(base_url.strip().rstrip("/"))
    host = (parsed.hostname or "").strip().lower()
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    allow_set = {h.strip().lower() for h in allowed_hosts if h.strip()}
    if not allow_set or (host not in allow_set and f"{host}:{port}" not in allow_set):
        raise ValueError(f"目标主机 {host}:{port} 不在 --allowed-hosts 白名单中，已拒绝探测（Fail-Closed）")

    headers: dict[str, str] = {"Accept": "application/json"}
    if auth_token.strip():
        val = auth_token.strip()
        if auth_header.lower() == "authorization" and not val.lower().startswith("bearer "):
            val = f"Bearer {val}"
        headers[auth_header] = val

    out: dict[str, Any] = {
        "baseUrl": base_url.rstrip("/"),
        "tcp": probe_tcp(host, port, timeout=min(timeout, 5.0)),
        "endpoints": {},
        "sampleInference": {"executed": False, "note": "默认只读不执行模型推理；需显式传入 --with-sample-inference --sample-image"},
    }

    with httpx.Client(
        verify=verify_ssl,
        follow_redirects=False,
        trust_env=False,
        timeout=httpx.Timeout(connect=5.0, read=timeout, write=10.0, pool=5.0),
    ) as client:
        for ep in ("/health", "/openapi.json", "/docs"):
            t0 = time.monotonic()
            try:
                r = client.get(f"{base_url.rstrip('/')}{ep}", headers=headers)
                entry: dict[str, Any] = {
                    "statusCode": r.status_code,
                    "contentType": r.headers.get("content-type", ""),
                    "latencyMs": round((time.monotonic() - t0) * 1000.0, 2),
                }
                if "json" in entry["contentType"].lower() or ep in {"/health", "/openapi.json"}:
                    try:
                        j = r.json()
                        if ep == "/openapi.json" and isinstance(j, dict):
                            entry["openapiVersion"] = j.get("openapi")
                            entry["info"] = j.get("info")
                            entry["paths"] = sorted((j.get("paths") or {}).keys())
                            entry["schemaKeys"] = sorted(((j.get("components") or {}).get("schemas") or {}).keys())
                        else:
                            entry["json"] = j
                            entry["shape"] = _summarize_json_shape(j)
                    except Exception:
                        entry["bodyPreview"] = _redact(r.text, 300)
                else:
                    entry["bodyLength"] = len(r.content)
                out["endpoints"][ep] = entry
            except Exception as exc:  # noqa: BLE001
                out["endpoints"][ep] = {"error": f"{type(exc).__name__}: {exc}"}

        if with_sample_inference:
            if not sample_image or not Path(sample_image).is_file():
                raise ValueError("--with-sample-inference 需要提供有效的 --sample-image 脱敏样本文件")
            raw_bytes = Path(sample_image).read_bytes()
            b64 = base64.b64encode(raw_bytes).decode("ascii")
            ft = 0 if sample_image.lower().endswith(".pdf") else 1
            req_payload = {
                "file": b64,
                "fileType": ft,
                "useDocOrientationClassify": False,
                "useDocUnwarping": False,
            }
            if inference_route == "/ocr":
                req_payload["useTextlineOrientation"] = False
            else:
                req_payload["returnMarkdownImages"] = False

            t0 = time.monotonic()
            try:
                r = client.post(
                    f"{base_url.rstrip('/')}/{inference_route.lstrip('/')}",
                    headers={**headers, "Content-Type": "application/json"},
                    json=req_payload,
                    timeout=httpx.Timeout(connect=5.0, read=inference_timeout, write=30.0, pool=5.0),
                )
                inf_res: dict[str, Any] = {
                    "executed": True,
                    "route": inference_route,
                    "statusCode": r.status_code,
                    "contentType": r.headers.get("content-type", ""),
                    "latencyMs": round((time.monotonic() - t0) * 1000.0, 2),
                    "responseBytes": len(r.content),
                }
                try:
                    j = r.json()
                    inf_res["errorCode"] = j.get("errorCode") if isinstance(j, dict) else None
                    inf_res["errorMsg"] = j.get("errorMsg") if isinstance(j, dict) else None
                    inf_res["responseShape"] = _summarize_json_shape(j)
                except Exception:
                    inf_res["bodyPreview"] = _redact(r.text, 300)
                out["sampleInference"] = inf_res
            except Exception as exc:  # noqa: BLE001
                out["sampleInference"] = {
                    "executed": True,
                    "route": inference_route,
                    "error": f"{type(exc).__name__}: {exc}",
                }
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-Only PaddleOCR-VL-1.8 / PP-OCRv5 Contract & Host Evidence Collector"
    )
    parser.add_argument("--host-only", action="store_true", help="Collect local host/CPU/memory/port facts only (0 HTTP)")
    parser.add_argument("--port", type=int, default=8080, help="Expected local listening port when using --host-only")
    parser.add_argument("--base-url", default="", help="Target Paddle API base URL (e.g. http://10.154.0.54:8080)")
    parser.add_argument("--allowed-hosts", default="", help="REQUIRED comma-separated allowlisted hosts (Fail-Closed)")
    parser.add_argument("--auth-token", default="", help="Optional auth token (never printed to report)")
    parser.add_argument("--auth-header", default="Authorization")
    parser.add_argument("--insecure", action="store_true", help="Disable TLS verification (intranet test only)")
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--with-sample-inference", action="store_true", help="Opt-in single synthetic sample POST probe")
    parser.add_argument("--sample-image", default="", help="Path to authorized desensitized sample PNG/PDF")
    parser.add_argument("--inference-route", default="/ocr", choices=("/ocr", "/layout-parsing"))
    parser.add_argument("--inference-timeout", type=float, default=60.0)
    parser.add_argument("--out", default="", help="Optional JSON output path")
    args = parser.parse_args(argv)

    report: dict[str, Any] = {
        "schemaVersion": "paddle-contract-evidence-v1",
        "collectedAt": _utc_now_iso(),
        "readOnly": True,
        "hostFacts": collect_local_host_facts(port=args.port),
    }

    if not args.host_only:
        if not args.base_url.strip():
            print("错误：非 --host-only 模式必须指定 --base-url 与 --allowed-hosts", file=sys.stderr)
            return 2
        allowed = [h.strip() for h in args.allowed_hosts.split(",") if h.strip()]
        try:
            report["httpContract"] = probe_http_contract(
                base_url=args.base_url,
                allowed_hosts=allowed,
                auth_token=args.auth_token,
                auth_header=args.auth_header,
                verify_ssl=(not args.insecure),
                timeout=args.timeout,
                with_sample_inference=args.with_sample_inference,
                sample_image=args.sample_image,
                inference_route=args.inference_route,
                inference_timeout=args.inference_timeout,
            )
        except ValueError as exc:
            print(f"[BLOCKED] {exc}", file=sys.stderr)
            return 2

    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

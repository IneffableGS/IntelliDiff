#!/usr/bin/env python3
"""Standalone Read-Only PaddleOCR-VL-1.8 / PP-OCRv5 Contract & Host Evidence Collector.

Standalone Portability Guarantees:
  - Python >= 3.8 standard library ONLY (ZERO third-party pip packages required; does NOT import
    httpx, requests, pydantic, or IntelliDiff app.* modules).
  - Can run directly on the Paddle model server OR on the IntelliDiff server WITHOUT upgrading
    existing services or modifying any config files.

Strict Safety Invariants:
  - 100% READ-ONLY: never restarts services, edits configs, installs packages, or mutates business data.
  - ZERO INFERENCE BY DEFAULT: only runs low-cost host/listen/OpenAPI/health probes unless
    `--with-sample-inference` AND `--sample-image` are explicitly supplied by an operator.
  - ZERO CREDENTIAL LEAKAGE: redacts tokens/passwords/secrets and never prints Authorization headers.
  - FAIL-CLOSED TARGETING: requires explicit `--base-url` + `--allowed-hosts` (or `--host-only`
    for local OS/process inspection without outbound HTTP). Bypasses system proxies and blocks 3xx redirects.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import platform
import re
import socket
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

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
        "FLAGS_enable_ir_optim",
        "CPU_THREADS",
        "HOST",
        "PORT",
        "LANG",
        "LC_ALL",
    }
)
_MAX_HTTP_RESPONSE_BYTES = 4 * 1024 * 1024


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        return None


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _redact(text: str, max_chars: int = 2000) -> str:
    out = _SECRET_RE.sub(r"\1=***", str(text or ""))
    return out[:max_chars] + ("..." if len(out) > max_chars else "")


def _run_readonly_cmd(cmd: list[str], timeout: float = 5.0) -> dict[str, Any]:
    try:
        cp = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return {
            "cmd": " ".join(cmd),
            "exitCode": cp.returncode,
            "stdout": _redact(cp.stdout.strip(), 3000),
            "stderr": _redact(cp.stderr.strip(), 500),
        }
    except Exception as exc:  # noqa: BLE001
        return {"cmd": " ".join(cmd), "error": f"{type(exc).__name__}: {exc}"}


def _discover_paddle_processes() -> dict[str, Any]:
    if os.name != "posix":
        return {"note": "non-posix host; process scan skipped"}
    raw = _run_readonly_cmd(["ps", "-eo", "pid,user,pcpu,pmem,rss,etime,args"])
    if raw.get("exitCode") != 0:
        return raw
    matched = []
    for line in str(raw.get("stdout") or "").splitlines():
        low = line.lower()
        if any(k in low for k in ("paddle", "paddlex", "uvicorn", "gunicorn", "fastapi", "serving")):
            if "collect_paddle_contract_evidence.py" in low:
                continue
            matched.append(_redact(line, 400))
    return {"matchedCount": len(matched), "processes": matched[:40]}


def collect_local_host_facts(port: int | None = None) -> dict[str, Any]:
    facts: dict[str, Any] = {
        "capturedAt": _utc_now_iso(),
        "hostname": socket.gethostname(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "pythonVersion": platform.python_version(),
        "pythonExecutable": sys.executable,
        "logicalCpus": os.cpu_count(),
        "safeEnvVars": {k: os.environ[k] for k in sorted(_ENV_ALLOWLIST) if k in os.environ},
        "linuxDetails": {},
        "installedPaddleVersions": {},
    }
    try:
        import importlib.metadata as md  # Python >= 3.8 stdlib

        for pkg in ("paddlepaddle", "paddle", "paddlex", "paddleocr", "fastapi", "uvicorn", "httpx"):
            try:
                facts["installedPaddleVersions"][pkg] = md.version(pkg)
            except Exception:
                pass
    except Exception:
        facts["installedPaddleVersions"]["_note"] = "importlib.metadata unavailable (Python < 3.8)"

    if os.name == "posix":
        for label, path in (
            ("os_release", "/etc/os-release"),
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
                    facts["linuxDetails"][label] = raw[:1200] if label in {"meminfo", "os_release"} else raw
                except OSError:
                    pass
        facts["linuxDetails"]["lscpu"] = _run_readonly_cmd(["lscpu"])
        facts["linuxDetails"]["freeMem"] = _run_readonly_cmd(["free", "-h"])
        facts["linuxDetails"]["swapon"] = _run_readonly_cmd(["swapon", "--show"])
        facts["linuxDetails"]["ssListenAll"] = _run_readonly_cmd(["ss", "-ltnp"])
        if port is not None and port > 0:
            facts["linuxDetails"]["ssListenTargetPort"] = _run_readonly_cmd(["ss", "-ltnp", f"sport = :{port}"])
        facts["linuxDetails"]["paddleProcesses"] = _discover_paddle_processes()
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
    if depth >= 5:
        return type(obj).__name__
    if isinstance(obj, dict):
        return {str(k): _summarize_json_shape(v, depth + 1) for k, v in list(obj.items())[:35]}
    if isinstance(obj, list):
        return {
            "type": "list",
            "len": len(obj),
            "firstItemShape": _summarize_json_shape(obj[0], depth + 1) if obj else None,
        }
    if isinstance(obj, str):
        return f"str(len={len(obj)})"
    return f"{type(obj).__name__}({obj!r})" if isinstance(obj, (int, float, bool)) or obj is None else type(obj).__name__


def _build_ssl_context(verify_ssl: bool) -> ssl.SSLContext:
    if verify_ssl:
        return ssl.create_default_context()
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _stdlib_http_request(
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    body: bytes | None,
    timeout: float,
    verify_ssl: bool,
    max_bytes: int = _MAX_HTTP_RESPONSE_BYTES,
) -> tuple[int, dict[str, str], bytes]:
    handlers: list[Any] = [
        urllib.request.ProxyHandler({}),  # Explicitly bypass system HTTP(S) proxies
        _NoRedirectHandler(),             # Explicitly block 3xx redirects
    ]
    if url.lower().startswith("https://"):
        handlers.append(urllib.request.HTTPSHandler(context=_build_ssl_context(verify_ssl)))
    opener = urllib.request.build_opener(*handlers)
    req = urllib.request.Request(url=url, data=body, headers=headers, method=method)

    def _read_bounded(resp_obj: Any) -> bytes:
        chunks = bytearray()
        while True:
            part = resp_obj.read(65536)
            if not part:
                break
            chunks.extend(part)
            if len(chunks) > max_bytes:
                raise ValueError(f"response_too_large (>{max_bytes} B)")
        return bytes(chunks)

    try:
        with opener.open(req, timeout=timeout) as resp:
            status = int(resp.getcode() or 0)
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            return status, resp_headers, _read_bounded(resp)
    except urllib.error.HTTPError as err:
        status = int(err.code)
        resp_headers = {k.lower(): v for k, v in err.headers.items()} if err.headers else {}
        try:
            raw = _read_bounded(err)
        except Exception:
            raw = b""
        return status, resp_headers, raw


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
    probe_use_layout_false: bool = False,
) -> dict[str, Any]:
    parsed = urlsplit(base_url.strip().rstrip("/"))
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError(f"无效的 --base-url：{base_url!r}（仅允许 http/https）")
    host = parsed.hostname.strip().lower()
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
        "sampleInference": {
            "executed": False,
            "note": "默认只读不执行模型推理；需显式传入 --with-sample-inference --sample-image",
        },
    }

    for ep in ("/health", "/openapi.json", "/docs"):
        t0 = time.monotonic()
        try:
            status_code, resp_hdrs, raw_bytes = _stdlib_http_request(
                "GET",
                f"{base_url.rstrip('/')}{ep}",
                headers=headers,
                body=None,
                timeout=timeout,
                verify_ssl=verify_ssl,
            )
            entry: dict[str, Any] = {
                "statusCode": status_code,
                "contentType": resp_hdrs.get("content-type", ""),
                "latencyMs": round((time.monotonic() - t0) * 1000.0, 2),
                "serverHeader": resp_hdrs.get("server", ""),
            }
            if 300 <= status_code < 400:
                entry["redirectBlocked"] = True
                entry["locationHeader"] = _redact(resp_hdrs.get("location", ""), 200)
            elif "json" in entry["contentType"].lower() or ep in {"/health", "/openapi.json"}:
                try:
                    j = json.loads(raw_bytes.decode("utf-8", errors="replace"))
                    if ep == "/openapi.json" and isinstance(j, dict):
                        entry["openapiVersion"] = j.get("openapi")
                        entry["info"] = j.get("info")
                        entry["paths"] = sorted((j.get("paths") or {}).keys())
                        entry["schemaKeys"] = sorted(((j.get("components") or {}).get("schemas") or {}).keys())
                        # Capture concise method + content-type summary per path without dumping huge bodies
                        path_summary: dict[str, Any] = {}
                        for p_name, p_item in (j.get("paths") or {}).items():
                            if not isinstance(p_item, dict):
                                continue
                            methods_info: dict[str, Any] = {}
                            for m_name, m_spec in p_item.items():
                                if not isinstance(m_spec, dict):
                                    continue
                                rb = m_spec.get("requestBody") or {}
                                content_types = sorted((rb.get("content") or {}).keys()) if isinstance(rb, dict) else []
                                methods_info[m_name.upper()] = {"requestContentTypes": content_types}
                            path_summary[str(p_name)] = methods_info
                        entry["pathMethodSummary"] = path_summary
                    else:
                        entry["json"] = j
                        entry["shape"] = _summarize_json_shape(j)
                except Exception:
                    entry["bodyPreview"] = _redact(raw_bytes.decode("utf-8", errors="replace"), 300)
            else:
                entry["bodyLength"] = len(raw_bytes)
            out["endpoints"][ep] = entry
        except Exception as exc:  # noqa: BLE001
            out["endpoints"][ep] = {"error": f"{type(exc).__name__}: {exc}"}

    if probe_use_layout_false:
        if not with_sample_inference:
            raise ValueError(
                "--probe-use-layout-false 属于真实推理探测，严禁混入零推理只读取证流程；必须同时显式传入 --with-sample-inference --sample-image 与 --inference-route /layout-parsing"
            )
        if inference_route.strip() != "/layout-parsing":
            raise ValueError(
                f"--probe-use-layout-false 仅适用于 --inference-route /layout-parsing，当前为 {inference_route!r}（Fail-Closed）"
            )

    if with_sample_inference:
        if not sample_image or not Path(sample_image).is_file():
            raise ValueError("--with-sample-inference 需要提供有效的 --sample-image 脱敏样本文件")
        raw_bytes = Path(sample_image).read_bytes()
        b64 = base64.b64encode(raw_bytes).decode("ascii")
        ft = 0 if sample_image.lower().endswith(".pdf") else 1
        req_payload: dict[str, Any] = {
            "file": b64,
            "fileType": ft,
            "useDocOrientationClassify": False,
            "useDocUnwarping": False,
        }
        if inference_route == "/ocr":
            req_payload["useTextlineOrientation"] = False
        else:
            req_payload["returnMarkdownImages"] = False
            if probe_use_layout_false:
                req_payload["useLayoutDetection"] = False

        body_bytes = json.dumps(req_payload, ensure_ascii=False).encode("utf-8")
        post_headers = dict(headers)
        post_headers["Content-Type"] = "application/json"

        t0 = time.monotonic()
        try:
            status_code, resp_hdrs, resp_bytes = _stdlib_http_request(
                "POST",
                f"{base_url.rstrip('/')}/{inference_route.lstrip('/')}",
                headers=post_headers,
                body=body_bytes,
                timeout=inference_timeout,
                verify_ssl=verify_ssl,
            )
            inf_res: dict[str, Any] = {
                "executed": True,
                "route": inference_route,
                "requestContentType": "application/json",
                "requestParamKeys": sorted(req_payload.keys()),
                "fileType": ft,
                "statusCode": status_code,
                "responseContentType": resp_hdrs.get("content-type", ""),
                "latencyMs": round((time.monotonic() - t0) * 1000.0, 2),
                "responseBytes": len(resp_bytes),
            }
            try:
                j = json.loads(resp_bytes.decode("utf-8", errors="replace"))
                inf_res["errorCode"] = j.get("errorCode") if isinstance(j, dict) else None
                inf_res["errorCodeType"] = type(j.get("errorCode")).__name__ if isinstance(j, dict) else None
                inf_res["redactedSchemaShape"] = _summarize_json_shape(j)
            except Exception:
                inf_res["bodyPreview"] = _redact(resp_bytes.decode("utf-8", errors="replace"), 400)
            out["sampleInference"] = inf_res
        except Exception as exc:  # noqa: BLE001
            out["sampleInference"] = {
                "executed": True,
                "route": inference_route,
                "latencyMs": round((time.monotonic() - t0) * 1000.0, 2),
                "error": f"{type(exc).__name__}: {exc}",
            }

    return out


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read-only standalone PaddleOCR-VL-1.8 / PP-OCRv5 API contract & host evidence collector (Python >= 3.8 stdlib only)."
    )
    parser.add_argument("--base-url", default="", help="Target Paddle API base URL (e.g. http://<PADDLE_IP>:<PORT>)")
    parser.add_argument("--allowed-hosts", default="", help="Comma-separated authorized host/host:port allowlist (required for HTTP probes)")
    parser.add_argument("--host-only", action="store_true", help="Collect local OS/CPU/RAM/Swap/cgroup/listen facts only (no HTTP requests)")
    parser.add_argument("--port", type=int, default=0, help="Optional expected Paddle listen port for filtered ss check (0 = list all listening ports only)")
    parser.add_argument("--auth-token", default="", help="Optional API token (NEVER written to output)")
    parser.add_argument("--auth-header", default="Authorization", help="Optional auth header name")
    parser.add_argument("--insecure", action="store_true", help="Disable TLS verification for self-signed intranet HTTPS")
    parser.add_argument("--timeout", type=float, default=10.0, help="Read-only HTTP probe timeout seconds")
    parser.add_argument(
        "--with-sample-inference",
        action="store_true",
        help="Explicitly opt into ONE redacted sample inference call (requires --sample-image)",
    )
    parser.add_argument("--sample-image", default="", help="Path to sanitized non-sensitive sample PNG/PDF")
    parser.add_argument("--inference-route", default="/ocr", help="Inference endpoint path (/ocr or /layout-parsing)")
    parser.add_argument("--inference-timeout", type=float, default=60.0, help="Timeout for opt-in sample inference")
    parser.add_argument(
        "--probe-use-layout-false",
        action="store_true",
        help="Opt-in T1 contract check: include useLayoutDetection=false on /layout-parsing sample call",
    )
    parser.add_argument("--out", default="", help="Optional path to write JSON evidence report (mode 0600 on POSIX)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    report: dict[str, Any] = {
        "tool": "collect_paddle_contract_evidence",
        "version": "1.1-stdlib-standalone",
        "capturedAt": _utc_now_iso(),
        "readOnly": True,
        "inferenceExecuted": False,
        "hostFacts": collect_local_host_facts(port=(args.port if args.port > 0 else None)),
    }

    if not args.host_only:
        if not args.base_url.strip():
            print("ERROR: must provide --base-url + --allowed-hosts, or pass --host-only", file=sys.stderr)
            return 2
        allowed = [h.strip() for h in args.allowed_hosts.split(",") if h.strip()]
        try:
            http_res = probe_http_contract(
                base_url=args.base_url,
                allowed_hosts=allowed,
                auth_token=args.auth_token,
                auth_header=args.auth_header,
                verify_ssl=not args.insecure,
                timeout=args.timeout,
                with_sample_inference=args.with_sample_inference,
                sample_image=args.sample_image,
                inference_route=args.inference_route,
                inference_timeout=args.inference_timeout,
                probe_use_layout_false=args.probe_use_layout_false,
            )
        except ValueError as exc:
            print(f"BLOCKED: {exc}", file=sys.stderr)
            return 2
        report["httpContract"] = http_res
        report["inferenceExecuted"] = bool((http_res.get("sampleInference") or {}).get("executed"))

    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text + "\n", encoding="utf-8")
        if os.name == "posix":
            try:
                os.chmod(out_path, 0o600)
            except OSError:
                pass
        print(f"[OK] Contract evidence saved to {out_path}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Read-only offline deployment probes. Only fixed text and aggregates reach the report."""

from __future__ import annotations

import argparse
import ctypes
import importlib
import json
import logging
import os
import platform
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo


GROUPS = ("local", "service", "ai", "qingcloud", "oracle", "mysql", "policy")
VERDICTS = ("PASS", "FAIL", "REVIEW_REQUIRED", "INCOMPLETE")
POLICY_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}")


class ProbeError(RuntimeError):
    """A fixed diagnostic message which is safe to put in a report."""


class Report:
    failed = False

    def emit(self, status, stage, detail):
        self.failed |= status == "FAIL"
        print(f"{status} {stage} {detail}", flush=True)

    def check(self, stage, operation):
        try:
            detail = operation()
        except ProbeError as exc:
            self.emit("FAIL", stage, str(exc))
            return False
        except Exception:
            self.emit("FAIL", stage, "operation failed")
            return False
        self.emit("PASS", stage, detail or "OK")
        return True


def _load_settings(env_file):
    from app.core.config import Settings

    return Settings(_env_file=env_file)


def _ai(report, root, env_file):
    from dotenv import dotenv_values

    from app.services import model_scene
    from app.services.ai_matrix import MatrixInput, MatrixRow

    files = [env_file] if env_file else [root / ".env", root / "backend" / ".env"]
    added = set()
    try:
        for path in files:
            if not path.is_file():
                continue
            for name, value in dotenv_values(path, encoding="utf-8-sig", interpolate=False).items():
                if (name.startswith("MODEL_") or name.startswith("AI_")) and value is not None and name not in os.environ:
                    os.environ[name] = value
                    added.add(name)
        try:
            config = model_scene.audit_configuration()
        except model_scene.ModelSceneError as exc:
            report.emit("FAIL", "ai.config", f"{exc.error_code} ({exc})")
            if exc.diagnostic_hint:
                report.emit("SKIP", "ai.hint", exc.diagnostic_hint)
            return
        diag = model_scene.config_diagnostics()
        report.emit(
            "PASS",
            "ai.scene",
            f"text audit domain={diag['domainCode']} version={config['version']} "
            f"tokenUrl={diag['resolvedTokenUrl']} callUrl={diag['resolvedCallUrl']} "
            f"sendAppIdHeader={diag['sendAppIdHeader']}",
        )
        token_target, token_port = _http_target(diag["resolvedTokenUrl"])
        _network(report, "ai", token_target.hostname, token_port, min(5, int(diag["timeoutSeconds"] or 30)), tls=token_target.scheme == "https")
        matrix = MatrixInput("policy_contract", (MatrixRow("Amnt", "100.00", "200.00", "NEW_PLATFORM_ERR"),))
        oversized = MatrixInput("policy_contract", (
            MatrixRow("Amnt", "预算" * int(config["maxChars"]), "200.00", "NEW_PLATFORM_ERR"),
        ))
        try:
            model_scene.matrix_prompt(oversized, "0" * 24, 1, int(config["maxChars"]))
        except model_scene.ModelSceneError as exc:
            if exc.error_code != "input_budget_exceeded":
                report.emit("FAIL", "ai.input-budget", exc.error_code)
                return
        else:
            report.emit("FAIL", "ai.input-budget", "oversized matrix was accepted")
            return
        report.emit("PASS", "ai.input-budget", f"local chars={config['maxChars']} utf8Bytes={config['maxUtf8Bytes']}; oversized prompt rejected")
        model_scene.clear_token_cache()
        with model_scene.capture_ai_traces() as traces:
            try:
                model_scene.review_matrix(matrix, stage="matrix_review", max_retries=0)
            except model_scene.ModelSceneError as exc:
                scene_attempted = bool(traces and traces[-1].get("requestAttempts"))
                token_meta = dict(model_scene.config_diagnostics().get("lastTokenMeta") or {})
                token_ok = bool(token_meta.get("fetchedAt"))
                if token_ok:
                    report.emit(
                        "PASS",
                        "ai.token",
                        f"HTTP {token_meta.get('httpStatus', 200)} returnedAppId={token_meta.get('returnedAppId') or '-'} "
                        f"ttl={token_meta.get('ttl')} traceId={token_meta.get('traceId') or '-'}",
                    )
                else:
                    report.emit(
                        "FAIL",
                        "ai.token",
                        f"{exc.error_code} http={exc.http_status} code={exc.upstream_code or '-'} traceId={exc.upstream_trace_id or '-'}",
                    )
                authenticated = scene_attempted and not exc.auth_expired and exc.error_code not in {"token_rejected", "missing_token"}
                report.emit(
                    "PASS" if authenticated else "FAIL",
                    "ai.auth",
                    "Token obtained" if authenticated else f"{exc.error_code} stage={exc.failure_stage or '-'} http={exc.http_status} code={exc.upstream_code or '-'}",
                )
                report.emit(
                    "FAIL" if scene_attempted else "SKIP",
                    "ai.contract",
                    f"{exc.error_code} ({exc})",
                )
                if exc.http_status == 401 and token_ok and diag["sendAppIdHeader"]:
                    ab_diag = model_scene.diagnose_ai_base(include_live_probe=True)
                    ab_scene = next((s for s in (ab_diag.get("steps") or []) if s.get("id") == "scene"), None)
                    if ab_scene and ab_scene.get("hint"):
                        report.emit("FAIL", "ai.hint", str(ab_scene["hint"]))
                elif exc.diagnostic_hint:
                    report.emit("FAIL", "ai.hint", exc.diagnostic_hint)
                return
        token_meta = dict(model_scene.config_diagnostics().get("lastTokenMeta") or {})
        report.emit(
            "PASS",
            "ai.token",
            f"HTTP {token_meta.get('httpStatus', 200)} returnedAppId={token_meta.get('returnedAppId') or '-'} "
            f"ttl={token_meta.get('ttl')} traceId={token_meta.get('traceId') or '-'}",
        )
        report.emit("PASS", "ai.auth", "Token obtained and accepted")
        report.emit("PASS", "ai.contract", "synthetic matrix response matched matrixRef, fields and statuses")
    finally:
        model_scene.clear_token_cache()
        for name in added:
            os.environ.pop(name, None)


def _module_import(name):
    # Capture native initialization messages too. Dependency probes do not start the app.
    outcome = subprocess.run(
        [sys.executable, "-B", "-c", "import importlib, sys; importlib.import_module(sys.argv[1])", name],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20, check=False,
    )
    if outcome.returncode:
        raise ProbeError("import failed")


def _local(report, root, settings, core_imports):
    system = platform.system()
    report.emit("PASS" if system == "Linux" else "FAIL", "local.platform", f"{system} {platform.machine()}")
    report.emit("PASS" if sys.version_info >= (3, 11) else "FAIL", "local.python", platform.python_version())
    for name in (*core_imports, "httpx", "boto3", "oracledb", "apscheduler", "pypdfium2", "multipart", "zxingcpp"):
        report.check(f"local.import.{name}", lambda: _module_import(name))

    def check_gomp():
        try:
            ctypes.CDLL("libgomp.so.1")
        except OSError:
            ctypes.CDLL(str(root / "backend" / "vendor" / "syslibs" / platform.machine() / "libgomp.so.1"))

    if system == "Linux":
        report.check("local.libgomp", check_gomp)
    else:
        report.emit("SKIP", "local.libgomp", "Linux only")
    report.check("local.disk", lambda: f"availableMiB={shutil.disk_usage(root).free // 2**20}")
    if settings is None:
        return
    from app.services.oracle_client import oracle_config_gaps
    from app.services.s3_client import s3_config_gaps

    gaps = s3_config_gaps(settings) + oracle_config_gaps(settings)
    if gaps:
        report.emit("SKIP", "local.integration-config", "missing fields: " + ",".join(gaps))
    else:
        report.emit("PASS", "local.integration-config", "QingCloud and Oracle inputs present")
    report.emit("PASS" if (Path(settings.static_dir) / "index.html").is_file() else "SKIP",
                "local.frontend", "checked configured static build")
    preference = settings.ocr_engine_preference.strip().lower()
    if preference in {"rapidocr", "onnx", "onnxruntime"}:
        report.check("local.ocr", lambda: _module_import("rapidocr_onnxruntime"))
    else:
        report.check("local.ocr", lambda: _module_import("paddle"))
        report.check("local.ocr.models", lambda: _check_paddle_models(root))


def _check_paddle_models(root):
    vendor = root / "backend" / "vendor" / "paddleocr"
    if any(not any((vendor / kind).glob("**/inference.pdmodel")) for kind in ("det", "rec")):
        raise ProbeError("offline PaddleOCR detection or recognition model missing")
    return "offline detection and recognition models found"


def _network(report, stage, host, port, timeout, *, tls=False, ca_file=None):
    if not host:
        for layer in ("dns", "tcp", "tls"):
            report.emit("SKIP", f"{stage}.{layer}", "network address unavailable")
        return

    def resolve():
        addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        return f"addresses={len({item[4][0] for item in addresses})}"

    if not report.check(f"{stage}.dns", resolve):
        report.emit("SKIP", f"{stage}.tcp", "DNS failed")
        report.emit("SKIP", f"{stage}.tls", "DNS failed")
        return
    with_port = f"port={port}"

    def connect():
        with socket.create_connection((host, port), timeout=timeout):
            return with_port

    tcp_ok = report.check(f"{stage}.tcp", connect)
    if not tls or not tcp_ok:
        report.emit("SKIP", f"{stage}.tls", "no standalone TLS probe" if not tls else "TCP failed")
        return

    def handshake():
        context = ssl.create_default_context(cafile=ca_file or None)
        with socket.create_connection((host, port), timeout=timeout) as connection:
            with context.wrap_socket(connection, server_hostname=host):
                return "peer certificate verified"

    report.check(f"{stage}.tls", handshake)


def _http_target(url):
    target = urlsplit(url)
    if target.scheme not in ("http", "https") or not target.hostname or target.username or target.password:
        raise ProbeError("invalid HTTP(S) address")
    return target, target.port or (443 if target.scheme == "https" else 80)


def _service(report, settings, api_url):
    import httpx

    if not api_url:
        host = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(settings.host, settings.host)
        api_url = f"http://{'[' + host + ']' if ':' in host else host}:{settings.port}"
    try:
        origin, port = _http_target(api_url)
        if origin.query or origin.fragment or origin.path not in ("", "/"):
            raise ValueError
    except (ProbeError, ValueError):
        report.emit("FAIL", "service.config", "API URL must be an HTTP(S) origin")
        return
    _network(report, "service", origin.hostname, port, 5, tls=origin.scheme == "https")
    scheduler = None

    def probe():
        nonlocal scheduler
        with httpx.Client(timeout=5, trust_env=False) as client:
            with client.stream("GET", api_url.rstrip("/") + "/api/v1/health") as response:
                if response.status_code != 200:
                    raise ProbeError(f"HTTP {response.status_code}")
                payload = bytearray()
                for chunk in response.iter_bytes(chunk_size=4096):
                    payload.extend(chunk)
                    if len(payload) > 65536:
                        raise ProbeError("health response too large")
        data = json.loads(payload)["data"]
        if data.get("ok") is not True:
            raise ProbeError("health response did not report ready")
        scheduler = data.get("batchScheduler")
        return "HTTP 200; API and application database ready"

    service_ok = report.check("service.application", probe)
    if not service_ok:
        report.emit("SKIP", "service.scheduler", "health probe failed")
    elif not isinstance(scheduler, dict) or type(scheduler.get("scheduleEnabled")) is not bool:
        report.emit("SKIP", "service.scheduler", "installed API does not report scheduler status")
    elif not scheduler["scheduleEnabled"]:
        report.emit("SKIP", "service.scheduler", "disabled")
    elif scheduler.get("schedulerRunning") is True:
        report.emit("PASS", "service.scheduler", "enabled and running")
    else:
        report.emit("FAIL", "service.scheduler", "enabled but no running schedule")


def _scan(storage, settings, scan_date, explicit_prefix):
    from app.services.s3_client import collect_qingcloud_date_pdfs

    now = datetime.now(ZoneInfo(settings.batch_timezone))
    target = scan_date or now.date()
    return collect_qingcloud_date_pdfs(
        storage, settings.s3_qingcloud_scan_root,
        target_yyyy=target.strftime("%Y"), target_mm=target.strftime("%m"), target_dd=target.strftime("%d"),
        explicit_prefix=explicit_prefix, exclude_prefixes=[settings.s3_prefix],
        cutoff=now, date_layout=settings.s3_qingcloud_date_layout,
    )


def _download_s3(storage, settings, artifact, destination):
    from app.services.pdf_downloader import validate_pdf_file

    limit = max(1, settings.pdf_download_max_size_mb) * 1024**2
    if not 0 < artifact.file_size <= limit:
        raise ProbeError("listed PDF size is invalid or exceeds the configured download limit")
    storage.download(artifact.key, destination)
    return validate_pdf_file(destination, max_size_bytes=limit)


def _qingcloud(report, storage, settings, args, scan):
    from app.services.s3_client import normalize_s3_endpoint_url, s3_config_gaps

    endpoint = normalize_s3_endpoint_url(settings.s3_endpoint_url)
    if endpoint:
        try:
            target, port = _http_target(endpoint)
        except (ValueError, ProbeError):
            report.emit("FAIL", "qingcloud.config", "invalid endpoint")
            return
        _network(report, "qingcloud", target.hostname, port, settings.s3_connect_timeout_seconds,
                 tls=target.scheme == "https", ca_file=settings.s3_ca_bundle)
    gaps = s3_config_gaps(settings)
    if gaps:
        report.emit("FAIL", "qingcloud.config", "missing fields: " + ",".join(gaps))
        report.emit("SKIP", "qingcloud.signed-list", "missing configuration")
        report.emit("SKIP", "qingcloud.discovery", "missing configuration")
        report.emit("SKIP", "qingcloud.pdf", "missing configuration")
        return

    def signed_list():
        if not storage.test_connection(args.s3_prefix or settings.s3_qingcloud_scan_root).get("ok"):
            raise ProbeError("signed list request failed; check credentials and ListBucket permission")
        return "signed list request accepted"

    def discovery():
        artifacts, rejected, duplicates, _ = scan()
        return f"namedPDFs={len(artifacts)} unmatchedNames={len(rejected)} duplicatePolicies={len(duplicates)}"

    if not report.check("qingcloud.signed-list", signed_list):
        report.emit("SKIP", "qingcloud.discovery", "signed list failed")
        report.emit("SKIP", "qingcloud.pdf", "signed list failed")
        return
    discovered = report.check("qingcloud.discovery", discovery)
    if not args.download_sample or not discovered:
        report.emit("SKIP", "qingcloud.pdf", "sample download not requested" if discovered else "discovery failed")
        return

    def sample():
        artifacts, *_ = scan()
        cap = max(1, settings.pdf_download_max_size_mb) * 1024**2
        candidates = [item for item in artifacts if 0 < item.file_size <= cap]
        if not candidates:
            raise ProbeError("no eligible PDF sample in the requested scope")
        with tempfile.TemporaryDirectory(prefix="doctor-") as directory:
            result = _download_s3(storage, settings, min(candidates, key=lambda item: item.file_size),
                                  Path(directory) / "sample.pdf")
            return f"valid PDF; pages={result.page_count} bytes={result.file_size}"

    report.check("qingcloud.pdf", sample)


def _lookup(provider, policy_no):
    from app.services.pdf_downloader import validate_http_url

    result = provider.lookup_policies([policy_no]).get(policy_no)
    if result is None or result.status == "NOT_FOUND":
        raise ProbeError("bound policy query returned no row")
    if result.status == "EMPTY_URL":
        raise ProbeError("bound policy query returned an empty EDOR_URL")
    if result.status == "DUPLICATE_CONFLICT":
        raise ProbeError("bound policy query returned conflicting EDOR_URL values")
    if result.status != "FOUND":
        raise ProbeError("bound policy query did not resolve a pair")
    url = validate_http_url(result.edor_url)
    _http_target(url)
    return result


def _oracle(report, provider, settings, policy_no, lookup):
    import oracledb

    from app.services.oracle_client import OracleClientModeError, resolve_oracle_dsn

    def target():
        params = oracledb.ConnectParams()
        params.parse_connect_string(resolve_oracle_dsn(settings))
        return params

    try:
        params = target()
        if not isinstance(params.host, str):
            raise ValueError
        _network(report, "oracle", params.host, params.port, settings.oracle_connect_timeout_seconds,
                 tls=params.protocol == "tcps")
    except Exception:
        _network(report, "oracle", None, None, 5)
    if not provider.configured() or not provider.driver_available():
        report.emit("FAIL", "oracle.config", "Oracle credentials, target or driver missing")
        report.emit("SKIP", "oracle.login", "missing prerequisites")
        report.emit("SKIP", "oracle.table", "missing prerequisites")
        report.emit("SKIP", "oracle.policy", "missing prerequisites")
        report.emit("SKIP", "oracle.url", "missing prerequisites")
        return

    def login():
        try:
            with closing(provider._connect()) as connection, closing(connection.cursor()) as cursor:
                cursor.execute("SELECT 1 FROM DUAL")
                cursor.fetchone()
                mode = "thin" if connection.thin else "thick"
        except OracleClientModeError as exc:
            raise ProbeError(str(exc)) from exc
        return f"read-only SELECT succeeded (mode={mode})"

    def table():
        with closing(provider._connect()) as connection, closing(connection.cursor()) as cursor:
            cursor.execute(provider._build_lookup_sql(["policy"]), {"policy": None})
            cursor.fetchone()
        return "configured table and columns accessible; bound query accepted"

    login_ok = report.check("oracle.login", login)
    if not login_ok:
        report.emit("SKIP", "oracle.table", "login failed")
    table_ok = login_ok and report.check("oracle.table", table)
    if not policy_no or not table_ok:
        reason = "policy file not supplied" if table_ok else "table probe failed"
        report.emit("SKIP", "oracle.policy", reason)
        report.emit("SKIP", "oracle.url", reason)
        return

    def bound_query():
        result = lookup()
        return f"resolved URL; matchedRows={result.matched_row_count}"

    if not report.check("oracle.policy", bound_query):
        report.emit("SKIP", "oracle.url", "policy lookup failed")
        return
    _url_reachability(report, lookup().edor_url, settings)


def _url_reachability(report, url, settings):
    import httpx

    target, port = _http_target(url)
    _network(report, "oracle.url", target.hostname, port, settings.pdf_download_timeout_seconds,
             tls=target.scheme == "https")

    def fetch_headers():
        with httpx.Client(timeout=settings.pdf_download_timeout_seconds, follow_redirects=True,
                          verify=settings.pdf_download_verify_ssl) as client:
            with client.stream("GET", url, headers={"Range": "bytes=0-0"}) as response:
                if response.status_code not in (200, 206):
                    raise ProbeError(f"HTTP {response.status_code}")
                return f"HTTP {response.status_code} headers received"

    report.check("oracle.url", fetch_headers)


def _mysql(report, settings):
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url
    from sqlalchemy.pool import NullPool

    try:
        url = make_url(settings.database_url)
        if url.get_backend_name() != "mysql":
            raise ValueError
    except Exception:
        report.emit("FAIL", "mysql.config", "DATABASE_URL must select MySQL")
        return
    _network(report, "mysql", None if url.query.get("unix_socket") else url.host or "localhost",
             url.port or 3306, settings.database_connect_timeout_seconds)
    engine = create_engine(
        url, poolclass=NullPool, connect_args={
            "connect_timeout": settings.database_connect_timeout_seconds,
            "read_timeout": settings.database_io_timeout_seconds,
            "write_timeout": settings.database_io_timeout_seconds,
        },
    )
    try:
        def login():
            with engine.connect() as connection:
                connection.execute(text("SELECT 1")).scalar_one()
            return "read-only SELECT succeeded"

        def schema():
            from app.services.schema_migrate import validate_deployed_schema

            validate_deployed_schema(engine)
            return "deployed schema compatible"

        if report.check("mysql.login", login):
            report.check("mysql.schema", schema)
        else:
            report.emit("SKIP", "mysql.schema", "login failed")
    finally:
        engine.dispose()


def _policy(report, storage, settings, policy_no, scan, lookup):
    from app.services.pdf_downloader import download_pdf_from_url

    def find_artifact():
        artifacts, *_ = scan()
        return next((item for item in artifacts if item.policy_no == policy_no), None)

    artifact = None

    def name():
        nonlocal artifact
        artifact = find_artifact()
        if artifact is None:
            raise ProbeError("no matching QingCloud PDF with a valid policy filename")
        return "QingCloud PDF matched the production filename parser"

    if not report.check("policy.name", name):
        report.emit("SKIP", "policy.pair", "name lookup failed")
        report.emit("SKIP", "policy.compare", "name lookup failed")
        return
    if not report.check("policy.pair", lambda: f"bound Oracle match; matchedRows={lookup().matched_row_count}"):
        report.emit("SKIP", "policy.compare", "pair lookup failed")
        return
    with tempfile.TemporaryDirectory(prefix="doctor-") as directory:
        workspace = Path(directory)
        baseline = workspace / "baseline.pdf"
        target = workspace / "target.pdf"

        def download_baseline():
            result = _download_s3(storage, settings, artifact, baseline)
            return f"valid baseline PDF; pages={result.page_count}"

        def download_target():
            download_pdf_from_url(
                lookup().edor_url, target, timeout_seconds=settings.pdf_download_timeout_seconds,
                max_retries=settings.pdf_download_max_retries, retry_backoff_seconds=settings.pdf_download_retry_backoff_seconds,
                max_size_mb=settings.pdf_download_max_size_mb, verify_ssl=settings.pdf_download_verify_ssl,
            )
            return "valid target PDF"

        old_ok = report.check("policy.baseline", download_baseline)
        new_ok = report.check("policy.target", download_target)
        if not old_ok or not new_ok:
            report.emit("SKIP", "policy.compare", "PDF download or validation failed")
            return
        report.check("policy.compare", lambda: _compare(workspace, settings))


def _compare(workspace, settings):
    child_env = os.environ.copy()
    child_env["OCR_ENGINE_PREFERENCE"] = settings.ocr_engine_preference
    for name in settings.__class__.model_fields:
        if name.startswith("pdf_compare_") and isinstance(value := getattr(settings, name), (bool, str)):
            child_env[name.upper()] = str(value).lower() if isinstance(value, bool) else value
    try:
        outcome = subprocess.run(
            [sys.executable, "-B", str(Path(__file__).resolve()), str(workspace), str(settings.compare_max_pages)],
            env=child_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=max(1, settings.compare_task_timeout_seconds), check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ProbeError("local comparison timed out") from exc
    if outcome.returncode:
        raise ProbeError("local comparison failed or the PDF page limit was exceeded")
    summary = json.loads((workspace / "summary.json").read_text(encoding="utf-8"))
    verdict, old_pages, new_pages, diffs = summary
    if verdict not in VERDICTS or any(type(value) is not int for value in (old_pages, new_pages, diffs)):
        raise ProbeError("invalid local comparison result")
    detail = f"verdict={verdict} oldPages={old_pages} newPages={new_pages} differences={diffs}"
    if verdict == "INCOMPLETE":
        raise ProbeError(detail)
    return detail


def _compare_child(workspace, max_pages):
    from app.services.pdf_downloader import validate_pdf_file
    from app.services.pdf_compare.engine import compare_pdf_bytes

    paths = [workspace / "baseline.pdf", workspace / "target.pdf"]
    if max_pages > 0 and any(validate_pdf_file(path).page_count > max_pages for path in paths):
        return 1
    result = compare_pdf_bytes(
        paths[0].read_bytes(), paths[1].read_bytes(),
        task_id="offline-doctor", old_name="baseline.pdf", new_name="target.pdf",
        document_type="policy_contract", include_core_checks=True, llm_enabled=False,
    )
    summary = result["summary"]
    if result.get("status") != "succeeded" or result.get("standardVerdict") not in VERDICTS:
        return 1
    (workspace / "summary.json").write_text(json.dumps([
        result["standardVerdict"], summary["oldPageCount"], summary["newPageCount"], summary["diffCount"],
    ]), encoding="utf-8")
    return 0


def _add_backend_path(root):
    backend = root / "backend" if (root / "backend" / "app").is_dir() else root
    sys.path.insert(0, str(backend))


def run(args: argparse.Namespace, *, core_imports: tuple[str, ...]) -> int:
    from functools import cache

    source_root = Path(__file__).resolve().parent
    root = (args.root or (source_root.parent if source_root.name == "scripts" else source_root)).resolve()
    selection = set(GROUPS[:-1] if args.all else args.check or ("local",))
    if args.all and args.policy_file:
        selection.add("policy")
    if "policy" in selection and not args.policy_file:
        args.diagnose_parser.error("--check policy requires --policy-file")
    if args.policy_file and not selection & {"oracle", "policy"}:
        args.diagnose_parser.error("--policy-file requires --check oracle, --check policy, or --all")
    if args.download_sample and "qingcloud" not in selection:
        args.diagnose_parser.error("--download-sample requires --check qingcloud or --all")
    try:
        scan_date = date.fromisoformat(args.date) if args.date else None
    except ValueError:
        args.diagnose_parser.error("--date must be YYYY-MM-DD")
    report = Report()
    policy_no = None
    if args.policy_file:
        try:
            with args.policy_file.open(encoding="utf-8-sig") as stream:
                policy_no = stream.read(4096).strip()
            if not POLICY_ID.fullmatch(policy_no):
                raise ValueError
        except (ValueError, OSError):
            report.emit("FAIL", "policy.input", "could not read one valid policy number from the supplied file")
            return 1

    _add_backend_path(root)
    log_level = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        settings = None

        def config():
            nonlocal settings
            if args.env_file and not args.env_file.is_file():
                raise ProbeError("specified environment file is unavailable")
            settings = _load_settings(args.env_file or root / ".env")
            return "settings parsed; values withheld"

        report.check("config", config)

        @cache
        def storage():
            from app.services.s3_client import build_s3_storage

            return build_s3_storage(settings)

        @cache
        def provider():
            from app.services.oracle_client import build_oracle_provider

            return build_oracle_provider(settings)

        @cache
        def scan():
            return _scan(storage(), settings, scan_date, args.s3_prefix)

        @cache
        def lookup():
            return _lookup(provider(), policy_no)

        operations = {
            "local": lambda: _local(report, root, settings, core_imports),
            "service": lambda: _service(report, settings, args.api_url),
            "ai": lambda: _ai(report, root, args.env_file),
            "qingcloud": lambda: _qingcloud(report, storage(), settings, args, scan),
            "oracle": lambda: _oracle(report, provider(), settings, policy_no, lookup),
            "mysql": lambda: _mysql(report, settings),
            "policy": lambda: _policy(report, storage(), settings, policy_no, scan, lookup),
        }
        for group in GROUPS:
            if group not in selection:
                report.emit("SKIP", group, "not selected")
            elif settings is None and group != "local":
                report.emit("SKIP", group, "settings unavailable")
            else:
                try:
                    operations[group]()
                except Exception:
                    report.emit("FAIL", group, "unable to run check")
    finally:
        logging.disable(log_level)
    return int(report.failed)


if __name__ == "__main__":
    _source = Path(__file__).resolve().parent
    _add_backend_path(_source.parent if _source.name == "scripts" else _source)
    raise SystemExit(_compare_child(Path(sys.argv[1]), int(sys.argv[2])))

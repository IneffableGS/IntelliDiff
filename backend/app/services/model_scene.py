"""Single HTTP boundary for AI base authentication and core matrix audit."""

from __future__ import annotations

from collections import deque
from contextlib import contextmanager
import contextvars
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import http.client
from http.client import HTTPException
import json
import math
import logging
import multiprocessing
from multiprocessing.managers import BaseManager
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from typing import Any, Iterator, Literal

from app.prompts import render
from app.services.ai_matrix import MatrixInput, PRIVATE_POLICY_FIELDS

_REPO_ROOT = Path(__file__).resolve().parents[3]
_DOTENV_CACHE_LOCK = threading.Lock()
_DOTENV_CACHE_SIG: tuple[tuple[str, int], ...] | None = None
_DOTENV_CACHE_VALUES: dict[str, str] = {}
_ENV_ALIASES: dict[str, tuple[str, ...]] = {
    "MODEL_BASE_URL": ("AI_BASE_URL",),
    "MODEL_CLIENT_KEY": ("AI_CLIENT_KEY",),
    "MODEL_CLIENT_SEC": ("AI_CLIENT_SEC",),
    "MODEL_APP_ID": ("AI_APP_ID",),
    "MODEL_DOMAIN": ("AI_DOMAIN_CODE",),
    "MODEL_VERSION": ("AI_DOMAIN_VERSION",),
    "MODEL_TIMEOUT_MS": ("AI_TIMEOUT_SECONDS",),
}
_LAST_TOKEN_META: dict[str, Any] = {}

SceneTask = Literal["recognize", "audit"]

logger = logging.getLogger(__name__)

_TOKEN: str | None = None
_TOKEN_EXPIRES_AT: float | None = None
_TOKEN_CRED_SIG: str = ""
_AUTO_OMIT_APP_ID_SIG: str = ""
_TOKEN_LOCK = threading.Lock()
_TOKEN_GENERATION = 0
_REQUEST_SLOTS = threading.BoundedSemaphore(2)
_RATE_LOCK = threading.Lock()
_NEXT_REQUEST_AT = 0.0
_RATE_INTERVAL_SECONDS = 0.2
_CIRCUIT_FAILURES = 0
_CIRCUIT_OPEN_UNTIL = 0.0
_CIRCUIT_COOLDOWN_SECONDS = 30
_MAX_RESPONSE_BYTES = 512 * 1024
_GATEWAY_LOCK = threading.Lock()
_gateway_server = None
_worker_gateway: tuple[tuple[str, int], bytes] | None = None
_DEFAULT_TOKEN_TTL_SECONDS = 86400
# 平台侧历史默认约 9999；可用 MODEL_ARTICLE_LIMIT 提高（建议 12000–32000）
_DEFAULT_CONTENT_LIMIT = 16000
_MIN_CONTENT_LIMIT = 4000
_MAX_CONTENT_LIMIT = 48000

_TASK_ENV = {
    "audit": ("MODEL_DOMAIN_AUDIT", "MODEL_VERSION_AUDIT"),
}

_TASK_LABEL = {
    "recognize": "页图识别",
    "audit": "文本裁定",
}

_STAGE_LABELS = {
    "matrix_review": "核心矩阵 AI 复核",
    "diff_triage": "差异语义分诊",
    "fallback_extract": "缺失核心字段补抽",
    "semantic_verify": "单条语义核验",
    "page_recognize": "页图视觉识别",
    "page_audit": "逐页AI语义核对",
    "final_verify": "终验AI裁决",
    "ai_probe": "AI基座连通性诊断",
    "model_scene_call": "AI基座通用调用",
}

_TRACE_BUFFER_VAR: contextvars.ContextVar[list[dict[str, Any]] | None] = contextvars.ContextVar(
    "model_scene_trace_buffer",
    default=None,
)
_HTTP_ATTEMPTS: contextvars.ContextVar[int] = contextvars.ContextVar("ai_http_attempts", default=0)
_RECENT_LOCK = threading.Lock()
_RECENT_INVOCATIONS: deque[dict[str, Any]] = deque(maxlen=500)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_trace_id() -> str:
    return f"ai-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{secrets.token_hex(4)}"


def _stage_label(stage: str, task: str) -> str:
    if stage in _STAGE_LABELS:
        return _STAGE_LABELS[stage]
    return _TASK_LABEL.get(task, stage or "AI基座调用")


def _extract_token_usage(payload: dict[str, Any]) -> dict[str, Any]:
    """Parse token usage honestly from response payload; never fabricate counts."""
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    usage = None
    for candidate in (data.get("usage"), payload.get("usage"), data.get("tokenUsage"), payload.get("tokenUsage")):
        if isinstance(candidate, dict):
            usage = candidate
            break
    if not isinstance(usage, dict):
        return {
            "promptTokens": None,
            "completionTokens": None,
            "totalTokens": None,
            "supported": False,
            "note": "当前模型平台接口未返回 Token 用量统计",
        }

    def _pick_int(*keys: str) -> int | None:
        for key in keys:
            val = usage.get(key)
            if type(val) is int and val >= 0:
                return val
            if type(val) is float and val >= 0 and val.is_integer():
                return int(val)
            if isinstance(val, str) and re.fullmatch(r"[0-9]{1,18}", val.strip()):
                return int(val.strip())
        return None

    prompt_tokens = _pick_int("prompt_tokens", "promptTokens", "input_tokens", "inputTokens")
    completion_tokens = _pick_int("completion_tokens", "completionTokens", "output_tokens", "outputTokens")
    total_tokens = _pick_int("total_tokens", "totalTokens")
    if total_tokens is None and prompt_tokens is not None and completion_tokens is not None:
        total_tokens = prompt_tokens + completion_tokens
    supported = any(v is not None for v in (prompt_tokens, completion_tokens, total_tokens))
    return {
        "promptTokens": prompt_tokens,
        "completionTokens": completion_tokens,
        "totalTokens": total_tokens,
        "supported": supported,
        "note": "" if supported else "模型平台返回 usage 对象但未包含有效计数字段",
    }


def _extract_request_id(payload: dict[str, Any]) -> str:
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    for container in (payload, data):
        for key in ("requestId", "request_id", "traceId", "trace_id", "callId", "id"):
            val = container.get(key)
            if isinstance(val, str) and re.fullmatch(r"[a-zA-Z0-9_.:-]{1,120}", val.strip()):
                return _redact(val.strip())
    return ""


def _record_trace(record: dict[str, Any]) -> dict[str, Any]:
    buf = _TRACE_BUFFER_VAR.get()
    if buf is not None:
        buf.append(record)
    with _RECENT_LOCK:
        _RECENT_INVOCATIONS.append(dict(record))
    return record


def record_ai_event(
    *,
    stage: str,
    scene_task: SceneTask = "audit",
    status: str,
    input_summary: str = "",
    output_summary: str = "",
    recognition_result: str = "",
    verdict_conclusion: str = "",
    error_code: str = "",
    error_message: str = "",
    elapsed_ms: float = 0.0,
    adopted: bool | None = None,
    adoption_reason: str = "",
    prompt_hash: str = "",
    model: str | None = None,
    request_id: str = "",
    http_status: int | None = None,
    token_usage: dict[str, Any] | None = None,
    retry_count: int = 0,
    request_attempts: int = 0,
    failure_stage: str = "",
    upstream_code: str = "",
    endpoint_path: str = "",
    diagnostic_hint: str = "",
) -> dict[str, Any]:
    """Record an AI lifecycle event (HTTP call, degraded_unconfigured, skipped, failed, timeout)."""
    now = _utc_now_iso()
    scene = scene_config(scene_task) if scene_task in _TASK_ENV else {"domain": "", "version": ""}
    record = {
        "traceId": _new_trace_id(),
        "requestId": request_id,
        "stage": stage or "model_scene_call",
        "stageLabel": _stage_label(stage, scene_task),
        "sceneTask": scene_task,
        "provider": "AI 基座平台",
        "model": model if model is not None else model_name(),
        "domainCode": scene.get("domain") or "",
        "sceneVersion": scene.get("version") or "",
        "startedAt": now,
        "finishedAt": now,
        "elapsedMs": round(max(0.0, float(elapsed_ms)), 2),
        "httpStatus": http_status,
        "status": status,
        "retryCount": retry_count,
        "requestAttempts": request_attempts,
        "failureStage": failure_stage[:64],
        "upstreamCode": str(upstream_code or "")[:64],
        "endpointPath": str(endpoint_path or "")[:160],
        "diagnosticHint": _redact(diagnostic_hint)[:320],
        "tokenUsage": token_usage or {
            "promptTokens": None,
            "completionTokens": None,
            "totalTokens": None,
            "supported": False,
            "note": "本次未发起远程场景请求" if not request_attempts else "当前模型平台接口未返回 Token 用量统计",
        },
        "inputSummary": _redact(input_summary)[:240],
        "outputSummary": _redact(output_summary)[:320],
        "recognitionResult": recognition_result[:240],
        "verdictConclusion": verdict_conclusion[:240],
        "errorCode": error_code[:64],
        "errorMessage": _redact(error_message)[:320],
        "promptHash": prompt_hash[:64],
        "adopted": adopted,
        "adoptionReason": adoption_reason[:240],
    }
    log_level = logging.INFO if status == "succeeded" else (logging.WARNING if status in {"skipped", "degraded_unconfigured"} else logging.ERROR)
    logger.log(
        log_level,
        "ai_invocation traceId=%s stage=%s status=%s domain=%s http=%s attempts=%s retries=%s elapsedMs=%.1f errorCode=%s failureStage=%s upstreamCode=%s requestId=%s",
        record["traceId"],
        record["stage"],
        record["status"],
        record["domainCode"] or "-",
        record["httpStatus"] if record["httpStatus"] is not None else "-",
        record["requestAttempts"],
        record["retryCount"],
        record["elapsedMs"],
        record["errorCode"] or "-",
        record["failureStage"] or "-",
        record["upstreamCode"] or "-",
        record["requestId"] or "-",
    )
    return _record_trace(record)


@contextmanager
def capture_ai_traces() -> Iterator[list[dict[str, Any]]]:
    """Capture all AI invocation traces emitted within the current execution context."""
    parent = _TRACE_BUFFER_VAR.get()
    local_buf: list[dict[str, Any]] = []
    token = _TRACE_BUFFER_VAR.set(local_buf)
    try:
        yield local_buf
    finally:
        _TRACE_BUFFER_VAR.reset(token)
        if parent is not None and local_buf:
            parent.extend(local_buf)


def list_recent_ai_invocations(
    *,
    limit: int = 100,
    stage: str | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    safe_limit = max(1, min(500, int(limit or 100)))
    with _RECENT_LOCK:
        items = list(_RECENT_INVOCATIONS)
    items.reverse()
    if stage:
        items = [it for it in items if it.get("stage") == stage]
    if status:
        items = [it for it in items if it.get("status") == status]
    return items[:safe_limit]


class ModelSceneError(RuntimeError):
    def __init__(
        self,
        message: str,
        http_status: int | None = None,
        retryable: bool = False,
        auth_expired: bool = False,
        error_code: str = "",
        *,
        failure_stage: str = "",
        upstream_code: str = "",
        upstream_trace_id: str = "",
        endpoint_path: str = "",
        diagnostic_hint: str = "",
        response_meta: dict[str, Any] | None = None,
    ):
        super().__init__(message)
        self.http_status = http_status
        self.retryable = retryable
        self.auth_expired = auth_expired or http_status in {401, 403}
        self.error_code = error_code or (f"http_{http_status}" if http_status else "model_scene_error")
        self.failure_stage = failure_stage
        self.upstream_code = str(upstream_code or "")
        self.upstream_trace_id = str(upstream_trace_id or "")
        self.endpoint_path = str(endpoint_path or "")
        self.diagnostic_hint = str(diagnostic_hint or "")
        self.response_meta = dict(response_meta or {})


def clear_token_cache() -> None:
    global _TOKEN, _TOKEN_EXPIRES_AT, _TOKEN_CRED_SIG, _AUTO_OMIT_APP_ID_SIG
    with _TOKEN_LOCK:
        _TOKEN = None
        _TOKEN_EXPIRES_AT = None
        _TOKEN_CRED_SIG = ""
        _AUTO_OMIT_APP_ID_SIG = ""
        _LAST_TOKEN_META.clear()


def _credential_signature() -> str:
    raw = "|".join(
        (
            _resolved_token_url(),
            _env("MODEL_CLIENT_KEY"),
            _env("MODEL_CLIENT_SEC"),
            _env("MODEL_APP_ID"),
        )
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


# 仅保留非敏感默认参数。内网基座地址与凭证必须通过环境变量 / .env 注入，禁止硬编码在源码中。
_BUILTIN = {
    "MODEL_VERSION": "1.0",
    "MODEL_NAME": "GLM-5.3-Flash",
}


def _parse_dotenv_lines(raw_text: str) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for raw_line in raw_text.splitlines():
        line = raw_line.rstrip("\r").strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        eq = line.find("=")
        if eq <= 0:
            continue
        key = line[:eq].strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            continue
        val = line[eq + 1 :].strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in {"'", '"'}:
            val = val[1:-1]
        parsed[key] = val.strip()
    return parsed


def _load_dotenv_fallback() -> dict[str, str]:
    """Read .env / backend/.env as fallback outside pytest so uvicorn/systemd without start.sh still finds MODEL_*."""
    global _DOTENV_CACHE_SIG, _DOTENV_CACHE_VALUES
    if "pytest" in sys.modules:
        return {}
    candidates = (_REPO_ROOT / ".env", _REPO_ROOT / "backend" / ".env")
    sig_items: list[tuple[str, int]] = []
    for path in candidates:
        try:
            st = path.stat()
            sig_items.append((str(path), int(st.st_mtime_ns)))
        except OSError:
            sig_items.append((str(path), -1))
    sig = tuple(sig_items)
    with _DOTENV_CACHE_LOCK:
        if _DOTENV_CACHE_SIG == sig:
            return _DOTENV_CACHE_VALUES
        merged: dict[str, str] = {}
        for path in candidates:
            if not path.is_file():
                continue
            try:
                text = path.read_text(encoding="utf-8-sig")
            except OSError:
                continue
            for k, v in _parse_dotenv_lines(text).items():
                if v and k not in merged:
                    merged[k] = v
        _DOTENV_CACHE_SIG = sig
        _DOTENV_CACHE_VALUES = merged
        return merged


def _raw_env(name: str) -> str:
    direct = os.environ.get(name, "").strip()
    if direct:
        return direct
    for alias in _ENV_ALIASES.get(name, ()):
        alt = os.environ.get(alias, "").strip()
        if alt:
            return alt
    if "pytest" not in sys.modules:
        dotenv_map = _load_dotenv_fallback()
        val = dotenv_map.get(name, "").strip()
        if val:
            return val
        for alias in _ENV_ALIASES.get(name, ()):
            alt = dotenv_map.get(alias, "").strip()
            if alt:
                return alt
    return ""


def builtin_disabled() -> bool:
    return _raw_env("MODEL_DISABLE_BUILTIN").lower() in {"1", "true", "yes"}


def _env(name: str) -> str:
    value = _raw_env(name)
    if value:
        return value
    if builtin_disabled():
        return ""
    return _BUILTIN.get(name, "")


def _send_app_id_header() -> bool:
    raw = _raw_env("MODEL_SEND_APP_ID_HEADER").lower()
    if raw in {"0", "false", "no", "off"}:
        return False
    if raw in {"1", "true", "yes", "on"}:
        if _AUTO_OMIT_APP_ID_SIG and _AUTO_OMIT_APP_ID_SIG == _credential_signature():
            return False
        return True
    if _AUTO_OMIT_APP_ID_SIG and _AUTO_OMIT_APP_ID_SIG == _credential_signature():
        return False
    return True


def _resolved_call_base_url() -> str:
    """Normalize MODEL_BASE_URL: accepts both bare origin http://host and .../api/domain/call/."""
    raw = _env("MODEL_BASE_URL")
    if not raw:
        return ""
    try:
        parsed = urlsplit(raw)
    except ValueError:
        return raw
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return raw
    if parsed.path in {"", "/"}:
        return f"{parsed.scheme}://{parsed.netloc}/api/domain/call/"
    return raw if raw.endswith("/") else raw + "/"


def _resolved_token_url() -> str:
    """Resolve MODEL_TOKEN_URL; auto-derive {origin}/api/getToken when only MODEL_BASE_URL is configured."""
    explicit = _env("MODEL_TOKEN_URL")
    if explicit:
        return explicit
    raw_base = _env("MODEL_BASE_URL")
    if not raw_base:
        return ""
    try:
        parsed = urlsplit(raw_base)
    except ValueError:
        return ""
    if parsed.scheme in {"http", "https"} and parsed.hostname:
        return f"{parsed.scheme}://{parsed.netloc}/api/getToken"
    return ""


def missing_config_keys() -> list[str]:
    missing: list[str] = []
    if not _resolved_call_base_url():
        missing.append("MODEL_BASE_URL")
    if not _resolved_token_url():
        missing.append("MODEL_TOKEN_URL")
    for key in ("MODEL_APP_ID", "MODEL_CLIENT_KEY", "MODEL_CLIENT_SEC"):
        if not _env(key):
            missing.append(key)
    scene = scene_config("audit")
    if not scene["domain"]:
        missing.append("MODEL_DOMAIN_AUDIT|MODEL_DOMAIN")
    if not scene["version"]:
        missing.append("MODEL_VERSION_AUDIT|MODEL_VERSION")
    return missing


def configured() -> bool:
    """凭证与入口齐全，且文本裁定场景已配置。"""
    return len(missing_config_keys()) == 0


def _content_limit() -> int:
    raw = _raw_env("MODEL_ARTICLE_LIMIT")
    if not raw:
        return _DEFAULT_CONTENT_LIMIT
    try:
        value = int(raw)
    except ValueError:
        return _DEFAULT_CONTENT_LIMIT
    return max(_MIN_CONTENT_LIMIT, min(_MAX_CONTENT_LIMIT, value))


def model_name() -> str:
    return _env("MODEL_NAME") or "GLM-5.3-Flash"


def platform_label() -> str:
    return model_name()


def scene_config(task: SceneTask) -> dict[str, str]:
    if task == "recognize":
        return {"task": task, "label": _TASK_LABEL[task], "domain": "", "version": "", "domainEnv": "", "versionEnv": ""}
    domain_key, version_key = _TASK_ENV[task]
    domain = _env(domain_key) or _env("MODEL_DOMAIN")
    version = _env(version_key) or _env("MODEL_VERSION")
    return {
        "task": task,
        "label": _TASK_LABEL[task],
        "domain": domain,
        "version": version,
        "domainEnv": domain_key if _env(domain_key) else "MODEL_DOMAIN",
        "versionEnv": version_key if _env(version_key) else "MODEL_VERSION",
    }


def _safe_endpoint_display(url: str) -> str:
    if not url:
        return ""
    try:
        parsed = urlsplit(url)
        if parsed.scheme in {"http", "https"} and parsed.hostname:
            host = f"{parsed.hostname}:{parsed.port}" if parsed.port else parsed.hostname
            return f"{parsed.scheme}://{host}{parsed.path}"
    except ValueError:
        pass
    return ""


def config_diagnostics() -> dict[str, Any]:
    """Return safe, redacted configuration and runtime state for health & troubleshooting."""
    scene = scene_config("audit")
    call_base = _resolved_call_base_url()
    token_url = _resolved_token_url()
    missing = missing_config_keys()
    invalid_reason = ""
    if not missing:
        try:
            audit_configuration()
        except ModelSceneError as exc:
            invalid_reason = str(exc)
    now_mono = time.monotonic()
    with _RATE_LOCK:
        circuit_remaining = max(0.0, _CIRCUIT_OPEN_UNTIL - now_mono)
        circuit_failures = int(_CIRCUIT_FAILURES)
    with _TOKEN_LOCK:
        token_cached = bool(_TOKEN and (_TOKEN_EXPIRES_AT is None or now_mono < _TOKEN_EXPIRES_AT))
        token_expires_in = (
            max(0, int(_TOKEN_EXPIRES_AT - now_mono))
            if token_cached and _TOKEN_EXPIRES_AT is not None
            else None
        )
        token_meta = dict(_LAST_TOKEN_META)
    return {
        "configured": not missing and not invalid_reason,
        "missingKeys": missing,
        "invalidReason": invalid_reason,
        "resolvedBaseUrl": _safe_endpoint_display(call_base),
        "resolvedTokenUrl": _safe_endpoint_display(token_url),
        "resolvedCallUrl": _safe_endpoint_display(_call_url(scene["domain"])) if call_base and scene["domain"] else "",
        "domainCode": scene["domain"],
        "sceneVersion": scene["version"],
        "appId": _env("MODEL_APP_ID"),
        "sendAppIdHeader": _send_app_id_header(),
        "timeoutSeconds": _timeout_seconds(),
        "articleLimit": _content_limit(),
        "circuitOpen": circuit_remaining > 0.0,
        "circuitRemainingSeconds": round(circuit_remaining, 1),
        "circuitFailures": circuit_failures,
        "tokenCached": token_cached,
        "tokenExpiresInSeconds": token_expires_in,
        "lastTokenMeta": token_meta,
    }


def status() -> dict[str, Any]:
    scenes = {task: scene_config(task) for task in ("recognize", "audit")}
    diag = config_diagnostics()
    return {
        "configured": diag["configured"],
        "model": model_name(),
        "domain": _env("MODEL_DOMAIN"),
        "version": _env("MODEL_VERSION"),
        "name": "AI 基座平台",
        "scenes": scenes,
        "imageEnabled": False,
        "missingKeys": diag["missingKeys"],
        "invalidReason": diag["invalidReason"],
        "resolvedBaseUrl": diag["resolvedBaseUrl"],
        "resolvedTokenUrl": diag["resolvedTokenUrl"],
        "resolvedCallUrl": diag["resolvedCallUrl"],
        "sendAppIdHeader": diag["sendAppIdHeader"],
        "timeoutSeconds": diag["timeoutSeconds"],
        "circuitOpen": diag["circuitOpen"],
        "circuitRemainingSeconds": diag["circuitRemainingSeconds"],
        "tokenCached": diag["tokenCached"],
    }


def _timeout_seconds() -> int:
    """MODEL_TIMEOUT_MS / VISION_TIMEOUT_MS：毫秒；过小值按最小值 5s，避免误写成 500 变成 0s。"""
    raw = _raw_env("MODEL_TIMEOUT_MS") or _raw_env("VISION_TIMEOUT_MS")
    try:
        milliseconds = int(raw) if raw else 30000
    except ValueError:
        milliseconds = 30000
    if milliseconds < 1000:
        # 兼容误把「秒」写进 *_MS：小于 1000 时按秒解释
        seconds = max(5, min(120, milliseconds if milliseconds > 0 else 30))
        return seconds
    return max(5, min(120, milliseconds // 1000))


def _redact(text: str) -> str:
    for name in ("MODEL_CLIENT_SEC", "MODEL_CLIENT_KEY"):
        secret = _env(name)
        if len(secret) > 3:
            text = text.replace(secret, "***")
    if _TOKEN and len(_TOKEN) > 3:
        text = text.replace(_TOKEN, "***")
    return text[:320]


def _user_info(app_id: str) -> dict[str, Any]:
    raw = _env("MODEL_USER_INFO")
    if not raw:
        return {
            "userId": 1,
            "appId": app_id,
            "businessId": 1,
            "orgId": 1,
            "channelId": 1,
        }
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ModelSceneError(
            "MODEL_USER_INFO 不是合法 JSON",
            error_code="invalid_user_info",
            failure_stage="config",
            diagnostic_hint="请检查 .env 中 MODEL_USER_INFO 是否为合法 JSON 对象",
        ) from exc
    if (
        not isinstance(parsed, dict)
        or set(parsed) != {"userId", "appId", "businessId", "orgId", "channelId"}
        or not isinstance(parsed.get("appId"), str)
        or not parsed["appId"].strip()
        or any(type(parsed[k]) is not int or parsed[k] < 1 for k in parsed if k != "appId")
    ):
        raise ModelSceneError(
            "MODEL_USER_INFO 的身份字段无效",
            error_code="invalid_user_info",
            failure_stage="config",
            diagnostic_hint="MODEL_USER_INFO 须包含 userId/businessId/orgId/channelId（正整数）及非空 appId 字符串",
        )
    return parsed


def _call_url(domain: str) -> str:
    base = _resolved_call_base_url()
    if not base.endswith("/"):
        base += "/"
    return base + domain.lstrip("/")


def audit_configuration() -> dict[str, str | int]:
    """Validate local text-scene configuration before transmitting credentials."""
    missing = missing_config_keys()
    if missing:
        raise ModelSceneError(
            f"AI 基座文本场景未配置（缺少：{', '.join(missing)}）",
            error_code="unconfigured",
            failure_stage="config",
            diagnostic_hint=f"请在 .env 中补齐 {', '.join(missing)} 并重启服务",
        )
    scene = scene_config("audit")
    call_base = _resolved_call_base_url()
    token_url = _resolved_token_url()
    try:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", scene["domain"]):
            raise ValueError("invalid domainCode")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", scene["version"]):
            raise ValueError("invalid version")
        for raw in (call_base, token_url):
            url = urlsplit(raw)
            if url.scheme not in {"http", "https"} or not url.hostname or url.username is not None or url.query or url.fragment:
                raise ValueError("invalid URL")
            _ = url.port
    except ValueError as exc:
        raise ModelSceneError(
            "AI 基座地址、场景编号或版本无效",
            error_code="invalid_scene_config",
            failure_stage="config",
            diagnostic_hint="请检查 MODEL_BASE_URL / MODEL_TOKEN_URL 是否为合法 HTTP(S) 地址，以及 MODEL_DOMAIN_AUDIT / MODEL_VERSION 格式",
        ) from exc
    _user_info(_env("MODEL_APP_ID"))
    limit = _content_limit()
    return {"version": scene["version"], "maxChars": limit, "maxUtf8Bytes": limit * 3}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_EXACT_WIRE_HEADERS = {
    "token": "token",
    "appid": "appId",
}


class _ExactHeaderHTTPConnection(http.client.HTTPConnection):
    def putheader(self, header: str, *values: Any) -> None:
        mapped = _EXACT_WIRE_HEADERS.get(str(header).lower(), header)
        return super().putheader(mapped, *values)


class _ExactHeaderHTTPSConnection(http.client.HTTPSConnection):
    def putheader(self, header: str, *values: Any) -> None:
        mapped = _EXACT_WIRE_HEADERS.get(str(header).lower(), header)
        return super().putheader(mapped, *values)


class _ExactHeaderHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req: urllib.request.Request) -> Any:
        return self.do_open(_ExactHeaderHTTPConnection, req)


class _ExactHeaderHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req: urllib.request.Request) -> Any:
        return self.do_open(_ExactHeaderHTTPSConnection, req, context=self._context)


_HTTP = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    _NoRedirect(),
    _ExactHeaderHTTPHandler(),
    _ExactHeaderHTTPSHandler(),
)


def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ModelSceneError("AI 基座请求超出时间预算", error_code="timeout")
    return remaining


def _reserve_request(deadline: float) -> None:
    global _NEXT_REQUEST_AT
    while True:
        with _RATE_LOCK:
            now = time.monotonic()
            if now < _CIRCUIT_OPEN_UNTIL:
                raise ModelSceneError("AI 基座暂时熔断", error_code="circuit_open")
            delay = _NEXT_REQUEST_AT - now
            if delay <= 0:
                _remaining(deadline)
                _NEXT_REQUEST_AT = now + _RATE_INTERVAL_SECONDS
                return
        if delay >= _remaining(deadline):
            raise ModelSceneError("AI 基座限流等待超出时间预算", error_code="rate_limited")
        time.sleep(delay)


def _record_transport_outcome(error: ModelSceneError | None, attempts: int) -> None:
    global _CIRCUIT_FAILURES, _CIRCUIT_OPEN_UNTIL
    with _RATE_LOCK:
        if error is None:
            _CIRCUIT_FAILURES = 0
            _CIRCUIT_OPEN_UNTIL = 0.0
        elif error.http_status != 429 and (error.retryable or (attempts and error.error_code == "timeout")):
            _CIRCUIT_FAILURES += 1
            if _CIRCUIT_FAILURES >= 3:
                _CIRCUIT_OPEN_UNTIL = time.monotonic() + _CIRCUIT_COOLDOWN_SECONDS
                _CIRCUIT_FAILURES = 0


def _parse_safe_error_body(raw_bytes: bytes, *, allow_message: bool) -> tuple[str, str, str]:
    """Extract safe upstream code, traceId, and optional redacted auth message from error JSON."""
    if not raw_bytes:
        return "", "", ""
    try:
        parsed = json.loads(raw_bytes.decode("utf-8", errors="replace"))
    except (ValueError, RecursionError):
        return "", "", ""
    if not isinstance(parsed, dict):
        return "", "", ""
    raw_code = parsed.get("code")
    upstream_code = (
        str(raw_code).strip()[:32]
        if isinstance(raw_code, (int, str)) and not isinstance(raw_code, bool) and str(raw_code).strip()
        else ""
    )
    upstream_trace = _extract_request_id(parsed)
    safe_msg = ""
    if allow_message:
        raw_msg = parsed.get("message") or parsed.get("msg") or parsed.get("error")
        if isinstance(raw_msg, str) and raw_msg.strip():
            safe_msg = _redact(re.sub(r"\s+", " ", raw_msg.strip()))[:140]
    return upstream_code, upstream_trace, safe_msg


def _post_json(
    *,
    deadline: float,
    matrix: MatrixInput | None = None,
    token: str | None = None,
    matrix_ref: str | None = None,
    send_app_id_header: bool | None = None,
) -> tuple[dict[str, Any], int]:
    """Build the only two allowed envelopes immediately before serializing each attempt."""
    app_id = _env("MODEL_APP_ID")
    is_token_call = matrix is None and token is None and matrix_ref is None
    if is_token_call:
        url = _resolved_token_url()
        body = {"clientKey": _env("MODEL_CLIENT_KEY"), "clientSec": _env("MODEL_CLIENT_SEC"), "autoFlush": True}
        headers: dict[str, str] = {}
        stage_name = "token_fetch"
    elif type(matrix) is MatrixInput and token and matrix_ref:
        scene = scene_config("audit")
        url = _call_url(scene["domain"])
        body = {
            "domainCode": scene["domain"], "version": scene["version"] or "1.0",
            "promptParams": _matrix_params(matrix, matrix_ref), "userInfo": _user_info(app_id),
        }
        use_app_id_hdr = _send_app_id_header() if send_app_id_header is None else bool(send_app_id_header)
        headers = {"token": token, **({"appId": app_id} if use_app_id_hdr and app_id else {})}
        stage_name = "scene_call"
    else:
        raise ModelSceneError("仅允许核心矩阵文本进入 AI 基座", error_code="matrix_required", failure_stage="config")

    endpoint_path = urlsplit(url).path or "/"
    _reserve_request(deadline)
    try:
        request = urllib.request.Request(
            url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", **headers}, method="POST",
        )
        timeout = _remaining(deadline)
        if matrix is not None:
            _HTTP_ATTEMPTS.set(_HTTP_ATTEMPTS.get() + 1)
        with _HTTP.open(request, timeout=timeout) as response:
            http_status = response.status
            chunks = bytearray()
            while len(chunks) <= _MAX_RESPONSE_BYTES:
                _remaining(deadline)
                chunk = response.read1(min(65536, _MAX_RESPONSE_BYTES + 1 - len(chunks)))
                if not chunk:
                    break
                chunks.extend(chunk)
            raw = bytes(chunks)
        _remaining(deadline)
    except urllib.error.HTTPError as exc:
        status_code = exc.code
        if status_code == 429:
            global _NEXT_REQUEST_AT
            retry_after = (exc.headers.get("Retry-After") or "").strip() if exc.headers else ""
            try:
                delay = max(1, min(120, int(retry_after)))
            except ValueError:
                delay = 1
            with _RATE_LOCK:
                _NEXT_REQUEST_AT = max(_NEXT_REQUEST_AT, time.monotonic() + delay)
        err_bytes = b""
        try:
            err_bytes = exc.read(4096) or b""
        except Exception:
            err_bytes = b""
        finally:
            exc.close()
        allow_msg = is_token_call or status_code in {401, 403, 404, 405}
        up_code, up_trace, up_msg = _parse_safe_error_body(err_bytes, allow_message=allow_msg)
        parts = [f"AI 基座 HTTP {status_code}（{endpoint_path}）"]
        if up_code:
            parts.append(f"code={up_code}")
        if up_trace:
            parts.append(f"traceId={up_trace}")
        if up_msg:
            parts.append(up_msg)
        hint = ""
        if status_code in {401, 403}:
            if is_token_call:
                hint = "getToken 鉴权被拒：请核对 MODEL_CLIENT_KEY / MODEL_CLIENT_SEC 及外部系统账号状态"
            else:
                hint = (
                    f"已获取 Token 但调用场景 {endpoint_path} 返回 HTTP {status_code}："
                    "请检查(1)「外部系统管理」中该账号是否已关联授权此场景资源；"
                    "(2) 场景是否已上线；(3) 网关是否拒绝额外 appId Header（可尝试 MODEL_SEND_APP_ID_HEADER=false）"
                )
        elif status_code == 404:
            hint = f"接口路径 {endpoint_path} 不存在：请核对 MODEL_BASE_URL 与场景编号 domainCode"
        raise ModelSceneError(
            " · ".join(parts),
            status_code,
            retryable=(status_code == 429 or status_code >= 500),
            failure_stage=stage_name,
            upstream_code=up_code,
            upstream_trace_id=up_trace,
            endpoint_path=endpoint_path,
            diagnostic_hint=hint,
            response_meta={"requestId": up_trace, "httpStatus": status_code},
        ) from exc
    except TimeoutError as exc:
        raise ModelSceneError(
            f"AI 基座请求超时（{endpoint_path}）",
            error_code="timeout",
            failure_stage=stage_name,
            endpoint_path=endpoint_path,
            diagnostic_hint="请检查内网延迟或适当提高 MODEL_TIMEOUT_MS / 系统设置中的 AI 单次超时（秒）",
        ) from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            raise ModelSceneError(
                f"AI 基座请求超时（{endpoint_path}）",
                error_code="timeout",
                failure_stage=stage_name,
                endpoint_path=endpoint_path,
                diagnostic_hint="TCP/读取超时，请检查内网连通性或调大超时配置",
            ) from exc
        reason_type = type(exc.reason).__name__ if exc.reason is not None else "URLError"
        raise ModelSceneError(
            f"AI 基座网络连接失败（{reason_type}，{endpoint_path}）",
            retryable=True,
            error_code="network_error",
            failure_stage=stage_name,
            endpoint_path=endpoint_path,
            diagnostic_hint=f"请检查部署机到 {urlsplit(url).netloc} 的路由、防火墙策略及 DNS/端口连通性",
        ) from exc
    except HTTPException as exc:
        raise ModelSceneError(
            f"AI 基座 HTTP 响应不完整（{type(exc).__name__}，{endpoint_path}）",
            retryable=True,
            error_code="transport_error",
            failure_stage=stage_name,
            endpoint_path=endpoint_path,
        ) from exc
    except (ValueError, OSError) as exc:
        raise ModelSceneError(
            f"AI 基座传输失败（{type(exc).__name__}，{endpoint_path}）",
            error_code="transport_error",
            failure_stage=stage_name,
            endpoint_path=endpoint_path,
        ) from exc
    try:
        if len(raw) > _MAX_RESPONSE_BYTES:
            raise ModelSceneError(
                "AI 基座响应超出大小限制",
                http_status,
                error_code="response_too_large",
                failure_stage="response_parse",
                endpoint_path=endpoint_path,
            )
        payload = json.loads(raw, object_pairs_hook=_unique_json_object)
    except (ValueError, RecursionError) as exc:
        raise ModelSceneError(
            f"AI 基座返回无效 JSON（HTTP {http_status}，{endpoint_path}）",
            http_status,
            error_code="invalid_json",
            failure_stage="response_parse",
            endpoint_path=endpoint_path,
            diagnostic_hint="网关或上游返回了非 JSON 报文（如 HTML 报错页/网关拦截页），请核对 URL 路径与内网网关策略",
        ) from exc
    if not isinstance(payload, dict):
        raise ModelSceneError(
            "AI 基座返回的不是 JSON 对象",
            http_status,
            error_code="invalid_json",
            failure_stage="response_parse",
            endpoint_path=endpoint_path,
        )
    return payload, http_status


def _compute_expires_at(data: dict[str, Any]) -> float:
    """Compute monotonic deadline with a proactive refresh safety buffer."""
    ttl_seconds = float(_DEFAULT_TOKEN_TTL_SECONDS)
    for key in ("ttl", "expiresIn", "expires_in", "expire"):
        raw = data.get(key)
        if type(raw) not in (str, int, float):
            continue
        try:
            parsed = float(raw)
        except (ValueError, OverflowError):
            continue
        if math.isfinite(parsed) and parsed > 0:
            ttl_seconds = parsed
            break
    buffer_seconds = (
        min(1800.0, max(60.0, ttl_seconds * 0.1))
        if ttl_seconds > 120.0
        else max(0.0, ttl_seconds * 0.2)
    )
    return time.monotonic() + max(1.0, ttl_seconds - buffer_seconds)


def _fetch_token(deadline: float) -> str:
    global _TOKEN, _TOKEN_EXPIRES_AT, _TOKEN_GENERATION
    token_path = urlsplit(_resolved_token_url()).path or "/api/getToken"
    payload, status_code = _post_json(deadline=deadline)
    code = payload.get("code")
    req_id = _extract_request_id(payload)
    if code not in (1, "1", None) or isinstance(code, bool):
        raw_msg = payload.get("message") or payload.get("msg") or ""
        safe_msg = _redact(str(raw_msg).strip())[:120] if isinstance(raw_msg, str) and raw_msg.strip() else ""
        detail = f"AI 基座获取 Token 失败（code={code}" + (f", traceId={req_id}" if req_id else "") + "）"
        if safe_msg:
            detail += f"：{safe_msg}"
        raise ModelSceneError(
            detail,
            status_code,
            error_code="token_rejected",
            failure_stage="token_fetch",
            upstream_code=str(code),
            upstream_trace_id=req_id,
            endpoint_path=token_path,
            diagnostic_hint="请核对 MODEL_CLIENT_KEY / MODEL_CLIENT_SEC 是否正确，以及外部系统账号是否启用",
            response_meta={"requestId": req_id, "httpStatus": status_code},
        )
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    token = data.get("token")
    if not isinstance(token, str) or not re.fullmatch(r"[!-~]{1,8192}", token.strip()):
        raise ModelSceneError(
            "模型平台未返回 data.token",
            status_code,
            True,
            error_code="missing_token",
            failure_stage="token_fetch",
            upstream_code=str(code or ""),
            upstream_trace_id=req_id,
            endpoint_path=token_path,
            diagnostic_hint="getToken 响应中缺少有效 data.token 字段",
            response_meta={"requestId": req_id, "httpStatus": status_code},
        )
    _TOKEN = token.strip()
    _TOKEN_EXPIRES_AT = _compute_expires_at(data)
    _TOKEN_GENERATION += 1
    returned_app_id = str(data.get("appId") or "").strip()
    _LAST_TOKEN_META.clear()
    _LAST_TOKEN_META.update(
        {
            "fetchedAt": _utc_now_iso(),
            "httpStatus": status_code,
            "traceId": req_id,
            "returnedAppId": returned_app_id,
            "ttl": data.get("ttl"),
        }
    )
    logger.info(
        "ai_token_fetched http=%s traceId=%s returnedAppId=%s ttl=%s generation=%s",
        status_code,
        req_id or "-",
        returned_app_id or "-",
        data.get("ttl"),
        _TOKEN_GENERATION,
    )
    return _TOKEN


def _token_usable() -> bool:
    if not _TOKEN:
        return False
    if _TOKEN_EXPIRES_AT is None:
        return True
    return time.monotonic() < _TOKEN_EXPIRES_AT


def _ensure_token(deadline: float, failed_generation: int | None = None) -> tuple[str, int]:
    global _TOKEN, _TOKEN_EXPIRES_AT, _TOKEN_CRED_SIG, _AUTO_OMIT_APP_ID_SIG
    if not _TOKEN_LOCK.acquire(timeout=_remaining(deadline)):
        raise ModelSceneError("等待 AI Token 超时", error_code="timeout")
    try:
        cred_sig = _credential_signature()
        if _TOKEN_CRED_SIG and _TOKEN_CRED_SIG != cred_sig:
            _TOKEN = None
            _TOKEN_EXPIRES_AT = None
            _AUTO_OMIT_APP_ID_SIG = ""
        if failed_generation == _TOKEN_GENERATION:
            _TOKEN = None
            _TOKEN_EXPIRES_AT = None
        if _token_usable() and _TOKEN is not None:
            return _TOKEN, _TOKEN_GENERATION
        tok = _fetch_token(deadline)
        _TOKEN_CRED_SIG = cred_sig
        return tok, _TOKEN_GENERATION
    finally:
        _TOKEN_LOCK.release()


def _is_auth_error_payload(code: Any, message: str) -> bool:
    if code in (401, 403, "401", "403", -401):
        return True
    lowered = message.lower()
    if "token" in lowered and any(
        kw in lowered for kw in ("过期", "无效", "失效", "expired", "invalid")
    ):
        return True
    return any(kw in message for kw in ("鉴权失败", "未登录", "登录已过期", "认证失败"))


def complete(*args: Any, **kwargs: Any) -> str:
    """Reject legacy free-form calls, including page images."""
    raise ModelSceneError("仅允许核心矩阵文本进入 AI 基座", error_code="matrix_required")


def _include_content_length_param() -> bool:
    """Default to False so promptParams strictly matches the 3 placeholders in scenes/audit.txt.

    Legacy 4-placeholder scenes that declare {articleRefineContentLength} can opt in via
    MODEL_INCLUDE_CONTENT_LENGTH_PARAM=true.
    """
    return _raw_env("MODEL_INCLUDE_CONTENT_LENGTH_PARAM").lower() in {"1", "true", "yes", "on"}


def _matrix_params(matrix: MatrixInput, matrix_ref: str) -> list[dict[str, str]]:
    try:
        matrix.validate()
    except (ValueError, TypeError) as exc:
        raise ModelSceneError("AI 核心矩阵输入校验失败", error_code="invalid_matrix") from exc
    if not re.fullmatch(r"[a-f0-9]{24}", matrix_ref):
        raise ModelSceneError("核心矩阵请求关联无效", error_code="invalid_matrix_ref")
    payload = _matrix_payload(matrix) | {"matrixRef": matrix_ref}
    prompt = render("final_verify", payload=json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    article = prompt.body
    if len(article) > _content_limit() or len(article.encode("utf-8")) > _content_limit() * 3:
        raise ModelSceneError("核心矩阵提示词超出模型输入预算", error_code="input_budget_exceeded")
    params = [
        {"key": "taskType", "value": "audit"},
        {"key": "title", "value": prompt.title},
        {"key": "articleContent", "value": article},
    ]
    if _include_content_length_param():
        output_limit = _env("MODEL_CONTENT_LENGTH") or "8000"
        if not output_limit.isascii() or not output_limit.isdecimal() or len(output_limit) > 5 or not 0 < int(output_limit) <= 32000:
            raise ModelSceneError("AI 基座输出预算配置无效", error_code="invalid_output_budget")
        params.append({"key": "articleRefineContentLength", "value": output_limit})
    return params


def _matrix_payload(matrix: MatrixInput) -> dict[str, Any]:
    checks = []
    for row in matrix.rows:
        exported = asdict(row)
        if matrix.document_type == "policy_contract" and row.fieldKey in PRIVATE_POLICY_FIELDS:
            exported["oldPdfValue"] = "[已脱敏 A]" if row.oldPdfValue else ""
            exported["newPdfValue"] = (
                ("[已脱敏 A]" if not row.oldPdfValue or row.oldPdfValue == row.newPdfValue else "[已脱敏 B]")
                if row.newPdfValue else ""
            )
        checks.append(exported)
    return {"documentType": matrix.document_type, "checks": checks}


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON keys")
    return result


def matrix_prompt(matrix: MatrixInput, matrix_ref: str, max_rows: int, max_chars: int) -> tuple[str, str]:
    params = _matrix_params(matrix, matrix_ref)
    title, article = params[1]["value"], params[2]["value"]
    if len(matrix.rows) > max_rows or len(article) > max_chars:
        raise ModelSceneError("核心矩阵超出任务输入预算", error_code="input_budget_exceeded")
    return title, article


def _validate_output(content: Any, matrix: MatrixInput, matrix_ref: str) -> dict[str, Any]:
    reason_tag = "invalid_structure"
    try:
        if not isinstance(content, str) or not content.strip():
            reason_tag = "empty_content"
            raise ValueError(reason_tag)
        text = content.strip()
        if text.startswith("```"):
            fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.I | re.S)
            if not fenced:
                reason_tag = "invalid_markdown_fence"
                raise ValueError(reason_tag)
            text = fenced[1]
        reason_tag = "invalid_json_content"
        result = json.loads(text, object_pairs_hook=_unique_json_object)
        if isinstance(result, dict) and "verdict" not in result and isinstance(result.get("articleRefineContent"), str):
            result = json.loads(result["articleRefineContent"], object_pairs_hook=_unique_json_object)
        if not isinstance(result, dict) or set(result) != {"matrixRef", "verdict", "summary", "fieldFindings"}:
            reason_tag = "unexpected_top_keys"
            raise ValueError(reason_tag)
        if result["matrixRef"] != matrix_ref:
            reason_tag = "matrix_ref_mismatch"
            raise ValueError(reason_tag)
        if result["verdict"] not in ("PASS", "FAIL", "PENDING_RETEST"):
            reason_tag = "invalid_verdict_enum"
            raise ValueError(reason_tag)
        if not isinstance(result["summary"], str) or not result["summary"].strip():
            reason_tag = "empty_summary"
            raise ValueError(reason_tag)
        expected = {row.fieldKey: row.status for row in matrix.rows}
        findings = result["fieldFindings"]
        if not isinstance(findings, list) or len(findings) != len(expected):
            reason_tag = "field_count_mismatch"
            raise ValueError(reason_tag)
        for finding in findings:
            if not isinstance(finding, dict) or set(finding) != {"fieldKey", "result", "note"}:
                reason_tag = "invalid_field_item_keys"
                raise ValueError(reason_tag)
            field = finding["fieldKey"]
            if not isinstance(field, str) or field not in expected or finding["result"] != expected.pop(field):
                reason_tag = "field_key_or_status_mismatch"
                raise ValueError(reason_tag)
            if not isinstance(finding["note"], str):
                reason_tag = "invalid_field_note"
                raise ValueError(reason_tag)
        return result
    except (ValueError, RecursionError) as exc:
        raise ModelSceneError(
            f"AI 返回的字段、状态或请求关联校验失败（{reason_tag}）",
            error_code="invalid_scene_response",
            failure_stage="schema_validation",
            diagnostic_hint=f"模型返回内容未通过契约校验（{reason_tag}），请核对已发布场景提示词是否与 docs/ai-base-scene-prompts.md 一致",
        ) from exc


def _invoke(
    token: str,
    matrix: MatrixInput,
    matrix_ref: str,
    deadline: float,
    *,
    send_app_id_header: bool | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    scene = scene_config("audit")
    endpoint_path = urlsplit(_call_url(scene["domain"])).path or "/"
    payload, http_status = _post_json(
        deadline=deadline,
        matrix=matrix,
        matrix_ref=matrix_ref,
        token=token,
        send_app_id_header=send_app_id_header,
    )
    code = payload.get("code")
    req_id = _extract_request_id(payload)
    if code not in (1, "1") or isinstance(code, bool):
        message = payload.get("message")
        auth_expired = _is_auth_error_payload(code, message if isinstance(message, str) else "")
        up_code = str(code) if not isinstance(code, bool) and code is not None else ""
        # Keep non-auth business error message free of untrusted upstream text (which may echo document content).
        base_msg = "AI 基座场景鉴权失效" if auth_expired else "AI 基座场景业务失败"
        meta_parts = []
        if up_code:
            meta_parts.append(f"code={up_code}")
        if req_id:
            meta_parts.append(f"traceId={req_id}")
        full_msg = f"{base_msg}（{'，'.join(meta_parts)}）" if meta_parts else base_msg
        hint = (
            "平台业务层返回鉴权失效：请检查 Token 有效性及外部系统账号是否已关联授权该场景"
            if auth_expired
            else (
                "平台返回业务参数错误 code=400：请核对已发布场景提示词中的变量个数与名称（默认仅传 taskType / title / articleContent 3 项；若旧场景含 {articleRefineContentLength} 可设 MODEL_INCLUDE_CONTENT_LENGTH_PARAM=true）"
                if up_code == "400"
                else f"平台返回非成功业务码 code={up_code or 'unknown'}：请核对场景上线状态、版本号及 promptParams 变量定义"
            )
        )
        raise ModelSceneError(
            full_msg,
            http_status,
            auth_expired=auth_expired,
            error_code="auth_expired" if auth_expired else "scene_rejected",
            failure_stage="scene_call",
            upstream_code=up_code,
            upstream_trace_id=req_id,
            endpoint_path=endpoint_path,
            diagnostic_hint=hint,
            response_meta={"requestId": req_id, "httpStatus": http_status},
        )
    data = payload.get("data")
    content = data.get("content") if isinstance(data, dict) else None
    try:
        result = _validate_output(content, matrix, matrix_ref)
    except ModelSceneError as exc:
        exc.http_status = http_status
        exc.endpoint_path = endpoint_path
        exc.upstream_trace_id = req_id
        exc.response_meta = {
            "requestId": req_id,
            "httpStatus": http_status,
            "tokenUsage": _extract_token_usage(payload),
        }
        raise
    return result, {
        "requestId": req_id,
        "httpStatus": http_status,
        "endpointPath": endpoint_path,
        "tokenUsage": _extract_token_usage(payload),
    }


def review_matrix(
    matrix: MatrixInput, *, stage: Literal["matrix_review", "final_verify"],
    timeout_seconds: float | None = None, max_retries: int = 1,
    max_rows: int = 50, max_chars: int = _MAX_CONTENT_LIMIT,
) -> dict[str, Any]:
    """Run the same contract and request budget for every business entry."""
    if stage not in ("matrix_review", "final_verify") or type(matrix) is not MatrixInput:
        raise ModelSceneError("仅允许核心矩阵文本进入 AI 基座", error_code="matrix_required")
    if _worker_gateway is not None:
        return _call_gateway(matrix, stage, timeout_seconds, max_retries, max_rows, max_chars)
    if multiprocessing.parent_process() is not None:
        raise ModelSceneError("AI 请求未接入所属 API 进程", error_code="gateway_unavailable")
    return _review_locally(matrix, stage, timeout_seconds, max_retries, max_rows, max_chars)


class _Gateway:
    def review(self, matrix: MatrixInput, stage: str, deadline: float, max_retries: int,
               max_rows: int, max_chars: int) -> tuple:
        result = None
        error = None
        with capture_ai_traces() as traces:
            try:
                if stage not in ("matrix_review", "final_verify") or type(matrix) is not MatrixInput:
                    raise ModelSceneError("仅允许核心矩阵文本进入 AI 基座", error_code="matrix_required")
                result = _review_locally(matrix, stage, _remaining(deadline), max_retries, max_rows, max_chars)
            except ModelSceneError as exc:
                error = (
                    str(exc),
                    exc.http_status,
                    False,
                    exc.auth_expired,
                    exc.error_code,
                    exc.failure_stage,
                    exc.upstream_code,
                    exc.upstream_trace_id,
                    exc.endpoint_path,
                    exc.diagnostic_hint,
                )
        return result, error, traces


_gateway = _Gateway()


class _GatewayManager(BaseManager):
    pass


_GatewayManager.register("gateway", callable=lambda: _gateway, exposed=("review",))


def gateway_for_worker() -> tuple[tuple[str, int], bytes] | None:
    """Use the API process's HTTP state while keeping PDF workers killable."""
    global _gateway_server
    with _GATEWAY_LOCK:
        if _gateway_server is None:
            authkey = secrets.token_bytes(32)
            server = _GatewayManager(address=("127.0.0.1", 0), authkey=authkey).get_server()
            # Run the manager server in this process so workers and API handlers use the same token and limiters.
            threading.Thread(target=server.serve_forever, name="ai-matrix-gateway", daemon=True).start()
            _gateway_server = (server.address, authkey)
        return _gateway_server


def use_worker_gateway(connection: tuple[tuple[str, int], bytes] | None) -> None:
    global _worker_gateway
    _worker_gateway = connection


def _call_gateway(matrix: MatrixInput, stage: str, timeout_seconds: float | None, max_retries: int,
                  max_rows: int, max_chars: int) -> dict[str, Any]:
    assert _worker_gateway is not None
    address, authkey = _worker_gateway
    deadline = time.monotonic() + min(float(_timeout_seconds()), timeout_seconds or float("inf"))
    try:
        manager = _GatewayManager(address=address, authkey=authkey)
        manager.connect()
        result, error, traces = manager.gateway().review(matrix, stage, deadline, max_retries, max_rows, max_chars)
    except (EOFError, OSError, multiprocessing.AuthenticationError) as exc:
        raise ModelSceneError(
            "AI 网关连接失败",
            error_code="gateway_unavailable",
            failure_stage="gateway",
            diagnostic_hint="子进程无法连接父 API 进程回环 AI 网关，请检查服务进程状态",
        ) from exc
    buffer = _TRACE_BUFFER_VAR.get()
    if buffer is not None:
        buffer.extend(traces)
    if error:
        if len(error) >= 10:
            raise ModelSceneError(
                error[0],
                error[1],
                error[2],
                error[3],
                error[4],
                failure_stage=error[5],
                upstream_code=error[6],
                upstream_trace_id=error[7],
                endpoint_path=error[8],
                diagnostic_hint=error[9],
            )
        raise ModelSceneError(*error)
    return result


def _review_locally(
    matrix: MatrixInput, stage: str, timeout_seconds: float | None, max_retries: int,
    max_rows: int, max_chars: int, *, send_app_id_header: bool | None = None,
) -> dict[str, Any]:
    global _AUTO_OMIT_APP_ID_SIG
    started = time.monotonic()
    deadline = started + min(float(_timeout_seconds()), timeout_seconds or float("inf"))
    retry_count = 0
    transient_retries = 0
    refreshed = False
    header_fallback_tried = False
    effective_send_app_id = send_app_id_header
    trace_status = "failed"
    meta: dict[str, Any] = {}
    error: ModelSceneError | None = None
    result: dict[str, Any] = {}
    prompt_hash = ""
    acquired = False
    attempts_token = _HTTP_ATTEMPTS.set(0)
    try:
        audit_configuration()
        matrix_ref = secrets.token_hex(12)
        _, article = matrix_prompt(matrix, matrix_ref, max_rows, max_chars)
        prompt_hash = hashlib.sha256(article.encode("utf-8")).hexdigest()[:16]
        if not _REQUEST_SLOTS.acquire(timeout=_remaining(deadline)):
            raise ModelSceneError("等待 AI 基座并发槽超时", error_code="timeout", failure_stage="rate_limit")
        acquired = True
        token, generation = _ensure_token(deadline)
        while True:
            try:
                result, meta = _invoke(
                    token,
                    matrix,
                    matrix_ref,
                    deadline,
                    send_app_id_header=effective_send_app_id,
                )
                if header_fallback_tried and effective_send_app_id is False:
                    with _TOKEN_LOCK:
                        _AUTO_OMIT_APP_ID_SIG = _credential_signature()
                    logger.info("ai_scene_401_header_fallback_succeeded omitAppIdHeader=true")
                trace_status = "succeeded"
                return result
            except ModelSceneError as exc:
                if exc.auth_expired and exc.failure_stage != "token_fetch" and not refreshed:
                    logger.warning(
                        "ai_auth_expired_refresh stage=%s http=%s code=%s traceId=%s",
                        stage,
                        exc.http_status,
                        exc.upstream_code or "-",
                        exc.upstream_trace_id or "-",
                    )
                    refreshed = True
                    retry_count += 1
                    token, generation = _ensure_token(deadline, failed_generation=generation)
                elif (
                    stage != "ai_probe"
                    and exc.http_status == 401
                    and exc.failure_stage == "scene_call"
                    and not header_fallback_tried
                    and (_send_app_id_header() if effective_send_app_id is None else bool(effective_send_app_id))
                ):
                    logger.warning(
                        "ai_scene_401_retry_without_app_id_header stage=%s code=%s traceId=%s",
                        stage,
                        exc.upstream_code or "-",
                        exc.upstream_trace_id or "-",
                    )
                    header_fallback_tried = True
                    effective_send_app_id = False
                    retry_count += 1
                elif not exc.auth_expired and exc.retryable and transient_retries < min(2, max(0, max_retries)):
                    logger.warning(
                        "ai_transient_retry stage=%s attempt=%s http=%s errorCode=%s",
                        stage,
                        transient_retries + 1,
                        exc.http_status,
                        exc.error_code,
                    )
                    transient_retries += 1
                    retry_count += 1
                    token, generation = _ensure_token(deadline)
                else:
                    if header_fallback_tried and exc.http_status == 401:
                        scene = scene_config("audit")
                        ret_app = str(_LAST_TOKEN_META.get("returnedAppId") or "").strip()
                        cfg_app = _env("MODEL_APP_ID")
                        mismatch = (
                            f"（注意：getToken 返回 appId={ret_app} 与 MODEL_APP_ID={cfg_app} 不一致）"
                            if ret_app and ret_app != cfg_app
                            else ""
                        )
                        exc.diagnostic_hint = (
                            f"已自动刷新 Token 并分别验证「token+appId」与「仅 token」请求头均返回 HTTP 401，"
                            f"说明问题在 AI 基座平台权限侧：请管理员在「外部系统管理」核对账号 appId={cfg_app} "
                            f"是否已关联授权场景 {scene['domain']} 且场景已上线{mismatch}"
                        )
                    raise
    except ModelSceneError as exc:
        error = exc
        meta = getattr(exc, "response_meta", {}) or {}
        trace_status = "timeout" if exc.error_code == "timeout" else "failed"
        raise
    finally:
        attempts = _HTTP_ATTEMPTS.get()
        _HTTP_ATTEMPTS.reset(attempts_token)
        if acquired:
            if error is not None or trace_status == "succeeded":
                _record_transport_outcome(error, attempts)
            _REQUEST_SLOTS.release()
        record_ai_event(
            stage=stage,
            status=trace_status,
            input_summary=f"核心矩阵 {len(matrix.rows) if isinstance(matrix.rows, tuple) else 0} 项",
            output_summary=str(result.get("summary") or "") if trace_status == "succeeded" else "",
            elapsed_ms=(time.monotonic() - started) * 1000,
            error_code=error.error_code if error else "",
            error_message=str(error) if error else "",
            prompt_hash=prompt_hash,
            verdict_conclusion=str(result.get("verdict") or ""),
            adopted=False,
            adoption_reason="AI 仅提供核心字段复核建议",
            request_id=meta.get("requestId") or (error.upstream_trace_id if error else ""),
            http_status=meta.get("httpStatus") if error is None else error.http_status,
            token_usage=meta.get("tokenUsage"),
            retry_count=retry_count,
            request_attempts=attempts,
            failure_stage=error.failure_stage if error else "",
            upstream_code=error.upstream_code if error else "",
            endpoint_path=(error.endpoint_path if error else meta.get("endpointPath", "")),
            diagnostic_hint=error.diagnostic_hint if error else "",
        )


def _probe_tcp_endpoint(url: str, timeout: float = 5.0) -> dict[str, Any]:
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    started = time.monotonic()
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        addresses = sorted({str(item[4][0]) for item in infos})
    except OSError as exc:
        return {
            "ok": False,
            "host": host,
            "port": port,
            "stage": "dns",
            "latencyMs": round((time.monotonic() - started) * 1000, 1),
            "error": f"DNS 解析失败（{type(exc).__name__}）",
        }
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            if parsed.scheme == "https":
                ctx = ssl.create_default_context()
                with ctx.wrap_socket(sock, server_hostname=host):
                    pass
    except OSError as exc:
        return {
            "ok": False,
            "host": host,
            "port": port,
            "addresses": addresses[:4],
            "stage": "tls" if isinstance(exc, ssl.SSLError) else "tcp",
            "latencyMs": round((time.monotonic() - started) * 1000, 1),
            "error": f"网络建连失败（{type(exc).__name__}）",
        }
    return {
        "ok": True,
        "host": host,
        "port": port,
        "addresses": addresses[:4],
        "tls": parsed.scheme == "https",
        "latencyMs": round((time.monotonic() - started) * 1000, 1),
        "error": "",
    }


def diagnose_ai_base(*, include_live_probe: bool = True) -> dict[str, Any]:
    """Run real step-by-step diagnostics (config -> network -> token -> scene) using a synthetic amount row."""
    from app.services.ai_matrix import MatrixRow

    diag = config_diagnostics()
    steps: list[dict[str, Any]] = []
    traces: list[dict[str, Any]] = []

    # Step 1: Configuration
    try:
        cfg_meta = audit_configuration()
        steps.append(
            {
                "id": "config",
                "label": "配置与地址校验",
                "status": "pass",
                "detail": (
                    f"已配齐：domain={diag['domainCode']} version={cfg_meta['version']} "
                    f"tokenUrl={diag['resolvedTokenUrl']} callUrl={diag['resolvedCallUrl']}"
                ),
            }
        )
    except ModelSceneError as exc:
        steps.append(
            {
                "id": "config",
                "label": "配置与地址校验",
                "status": "fail",
                "errorCode": exc.error_code,
                "detail": str(exc),
                "hint": exc.diagnostic_hint,
            }
        )
        ev = record_ai_event(
            stage="ai_probe",
            status="degraded_unconfigured" if exc.error_code == "unconfigured" else "failed",
            input_summary="AI 基座实时诊断（合成金额行）",
            error_code=exc.error_code,
            error_message=str(exc),
            failure_stage="config",
            diagnostic_hint=exc.diagnostic_hint,
            adopted=False,
            adoption_reason="配置未就绪，未发起远程请求",
        )
        traces.append(ev)
        return {"ok": False, "config": diag, "steps": steps, "traces": traces}

    if not include_live_probe:
        return {"ok": True, "config": diag, "steps": steps, "traces": traces}

    # Step 2: Network reachability (DNS + TCP/TLS)
    net_res = _probe_tcp_endpoint(_resolved_token_url(), timeout=min(5.0, float(_timeout_seconds())))
    steps.append(
        {
            "id": "network",
            "label": "内网连通性（DNS/TCP）",
            "status": "pass" if net_res["ok"] else "fail",
            "latencyMs": net_res["latencyMs"],
            "detail": (
                f"已连通 {net_res['host']}:{net_res['port']}（{net_res['latencyMs']} ms）"
                if net_res["ok"]
                else f"{net_res['host']}:{net_res['port']} {net_res['error']}"
            ),
            "hint": "" if net_res["ok"] else "请确认内网路由、安全组/防火墙允许部署机访问 AI 基座端口",
        }
    )
    if not net_res["ok"]:
        ev = record_ai_event(
            stage="ai_probe",
            status="failed",
            input_summary="AI 基座实时诊断（网络连通性探测）",
            elapsed_ms=net_res["latencyMs"],
            error_code="network_error",
            error_message=net_res["error"],
            failure_stage="network",
            endpoint_path=urlsplit(_resolved_token_url()).path or "/api/getToken",
            diagnostic_hint="部署机无法建立 TCP 连接，请排查内网防火墙与路由",
            adopted=False,
            adoption_reason="网络不可达，终止后续鉴权与场景调用",
        )
        traces.append(ev)
        return {"ok": False, "config": diag, "steps": steps, "traces": traces}

    # Step 3: Fresh Token acquisition (POST /api/getToken)
    clear_token_cache()
    t_tok = time.monotonic()
    deadline = t_tok + float(_timeout_seconds())
    try:
        token, _gen = _ensure_token(deadline)
        tok_ms = round((time.monotonic() - t_tok) * 1000, 1)
        meta = dict(_LAST_TOKEN_META)
        ret_app = meta.get("returnedAppId") or ""
        cfg_app = _env("MODEL_APP_ID")
        app_note = f"，返回 appId={ret_app}" + ("（与配置一致）" if ret_app == cfg_app else f"（与 MODEL_APP_ID={cfg_app} 不同）") if ret_app else ""
        steps.append(
            {
                "id": "token",
                "label": "身份认证（POST /api/getToken）",
                "status": "pass",
                "httpStatus": meta.get("httpStatus", 200),
                "traceId": meta.get("traceId", ""),
                "latencyMs": tok_ms,
                "detail": f"Token 获取成功（HTTP {meta.get('httpStatus', 200)}，ttl={meta.get('ttl')}s{app_note}）",
            }
        )
    except ModelSceneError as exc:
        tok_ms = round((time.monotonic() - t_tok) * 1000, 1)
        steps.append(
            {
                "id": "token",
                "label": "身份认证（POST /api/getToken）",
                "status": "fail",
                "httpStatus": exc.http_status,
                "errorCode": exc.error_code,
                "upstreamCode": exc.upstream_code,
                "traceId": exc.upstream_trace_id,
                "latencyMs": tok_ms,
                "detail": str(exc),
                "hint": exc.diagnostic_hint,
            }
        )
        ev = record_ai_event(
            stage="ai_probe",
            status="timeout" if exc.error_code == "timeout" else "failed",
            input_summary="AI 基座实时诊断（getToken 鉴权）",
            elapsed_ms=tok_ms,
            http_status=exc.http_status,
            request_id=exc.upstream_trace_id,
            error_code=exc.error_code,
            error_message=str(exc),
            failure_stage=exc.failure_stage or "token_fetch",
            upstream_code=exc.upstream_code,
            endpoint_path=exc.endpoint_path or (urlsplit(_resolved_token_url()).path or "/api/getToken"),
            diagnostic_hint=exc.diagnostic_hint,
            request_attempts=1,
            adopted=False,
            adoption_reason="getToken 失败，未进入场景调用",
        )
        traces.append(ev)
        return {"ok": False, "config": diag, "steps": steps, "traces": traces}

    # Step 4: Scene invocation & contract check (POST /api/domain/call/{domainCode})
    synthetic = MatrixInput("policy_contract", (MatrixRow("Amnt", "100.00", "200.00", "NEW_PLATFORM_ERR"),))
    t_scene = time.monotonic()
    scene_ok = False
    scene_err: ModelSceneError | None = None
    with capture_ai_traces() as captured:
        try:
            res = _review_locally(synthetic, "ai_probe", float(_timeout_seconds()), 0, 1, _content_limit())
            scene_ok = True
            scene_ms = round((time.monotonic() - t_scene) * 1000, 1)
            last = captured[-1] if captured else {}
            steps.append(
                {
                    "id": "scene",
                    "label": "场景调用与响应契约校验",
                    "status": "pass",
                    "httpStatus": last.get("httpStatus", 200),
                    "traceId": last.get("requestId", ""),
                    "latencyMs": scene_ms,
                    "detail": f"场景调用成功（verdict={res.get('verdict')}，matrixRef 与字段状态回显校验通过）",
                }
            )
        except ModelSceneError as exc:
            scene_err = exc
            scene_ms = round((time.monotonic() - t_scene) * 1000, 1)
            hint = exc.diagnostic_hint
            # If token succeeded but scene returned HTTP 401 with appId header enabled, probe token-only header once to isolate cause.
            header_ab_note = ""
            if exc.http_status == 401 and _send_app_id_header():
                try:
                    _invoke(token, synthetic, secrets.token_hex(12), time.monotonic() + min(15.0, float(_timeout_seconds())), send_app_id_header=False)
                    header_ab_note = "【关键发现】去掉额外 appId Header（仅保留 token Header）后调用成功！请在 .env 设置 MODEL_SEND_APP_ID_HEADER=false 并重启服务。"
                except ModelSceneError as ab_exc:
                    if ab_exc.http_status == 401:
                        header_ab_note = (
                            "【已交叉验证】仅带 token Header（不含 appId Header）依然返回 HTTP 401，"
                            f"说明问题在平台权限侧：请管理员在「外部系统管理」核对账号 appId={_env('MODEL_APP_ID')} "
                            f"是否已关联授权场景 {diag['domainCode']}。"
                        )
                    else:
                        header_ab_note = f"【关键发现】仅带 token Header 后不再返回 401（变为 {ab_exc.error_code}），建议在 .env 设置 MODEL_SEND_APP_ID_HEADER=false。"
            if header_ab_note:
                hint = f"{header_ab_note} {hint}".strip()
                if captured:
                    captured[-1]["diagnosticHint"] = _redact(hint)[:320]
            steps.append(
                {
                    "id": "scene",
                    "label": "场景调用与响应契约校验",
                    "status": "fail",
                    "httpStatus": exc.http_status,
                    "errorCode": exc.error_code,
                    "upstreamCode": exc.upstream_code,
                    "traceId": exc.upstream_trace_id,
                    "latencyMs": scene_ms,
                    "detail": str(exc),
                    "hint": hint,
                }
            )
    traces.extend(captured)
    return {
        "ok": scene_ok and scene_err is None,
        "config": config_diagnostics(),
        "steps": steps,
        "traces": traces,
    }

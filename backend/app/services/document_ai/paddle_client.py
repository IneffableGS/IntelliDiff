"""Hardened HTTP client adapter for PaddleOCR-VL-1.8 & PP-OCRv5 offline REST API.

Reliability & Security guarantees (DEF-03, DEF-04, DEF-08, DEF-09, DEF-10):
- Uses `httpx.Client` (already in core dependencies & offline wheelhouse) with separate
  connect/read/write/pool timeouts, bounded connection pooling, `follow_redirects=False`,
  `trust_env=False` (when `bypass_proxy=True`), and bounded streaming response reads.
- Pins validated resolved IP with explicit `Host` header + TLS `sni_hostname` to eliminate
  DNS Rebinding TOCTOU gaps (DEF-04).
- Classifies connection errors using exception types, `errno`, `winerror`, and nested exception
  chains (never English-only substrings) to accurately separate pre-send connection failures
  (`remote_state_uncertain=False`) from post-send/read uncertainties (`remote_state_uncertain=True`).
"""

from __future__ import annotations

import base64
import errno
import json
import socket
import ssl
import threading
import time
import urllib.error
from datetime import datetime, timezone
from typing import Any, Callable, Iterable

import httpx

from app.services.document_ai.api_capabilities import build_validated_request_params
from app.services.document_ai.config import DocumentAIConfig
from app.services.document_ai.protocol import (
    DocumentAIHealth,
    DocumentAIProfile,
    DocumentAIRequest,
)
from app.services.document_ai.security import (
    InputValidationError,
    ValidatedTargetUrl,
    redact_document_ai_text,
    validate_target_url_details,
)

HttpTransport = Callable[[str, str, dict[str, str], bytes | None, float], tuple[int, bytes]]

_NEVER_REACHED_ERRNOS: frozenset[int] = frozenset(
    code
    for code in (
        getattr(errno, "ECONNREFUSED", None),
        getattr(errno, "EHOSTUNREACH", None),
        getattr(errno, "ENETUNREACH", None),
        getattr(errno, "EADDRNOTAVAIL", None),
        getattr(errno, "EHOSTDOWN", None),
    )
    if code is not None
)

# Windows Winsock error codes proving TCP connection was never established:
# 10051 WSAENETUNREACH, 10061 WSAECONNREFUSED, 10064 WSAEHOSTDOWN, 10065 WSAEHOSTUNREACH,
# 11001 WSAHOST_NOT_FOUND, 11002 WSATRY_AGAIN, 11004 WSANO_DATA
_NEVER_REACHED_WINERRORS: frozenset[int] = frozenset({10051, 10061, 10064, 10065, 11001, 11002, 11004})


class PaddleTransportError(RuntimeError):
    """Normalized transport/HTTP error carrying timeout, phase, Retry-After & remote-state metadata."""

    def __init__(
        self,
        message: str,
        *,
        is_timeout: bool = False,
        remote_state_uncertain: bool | None = None,
        status_code: int | None = None,
        error_phase: str = "unknown",
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(message)
        self.is_timeout = is_timeout
        if remote_state_uncertain is None:
            self.remote_state_uncertain = bool(is_timeout)
        else:
            self.remote_state_uncertain = bool(remote_state_uncertain)
        self.status_code = status_code
        self.error_phase = error_phase
        self.retry_after_seconds = retry_after_seconds


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _iter_exception_chain(exc: BaseException) -> Iterable[BaseException]:
    seen: set[int] = set()
    stack: list[BaseException] = [exc]
    while stack:
        cur = stack.pop()
        if id(cur) in seen:
            continue
        seen.add(id(cur))
        yield cur
        for attr in ("__cause__", "__context__", "reason"):
            nxt = getattr(cur, attr, None)
            if isinstance(nxt, BaseException) and id(nxt) not in seen:
                stack.append(nxt)


def classify_network_exception(exc: BaseException) -> tuple[bool, bool, str]:
    """Locale-independent network error classifier (DEF-03).

    Returns `(is_timeout, remote_state_uncertain, error_phase)`.
    - Pre-send errors (ConnectError, ConnectTimeout, PoolTimeout, ConnectionRefusedError,
      socket.gaierror, ECONNREFUSED/EHOSTUNREACH/ENETUNREACH, Winsock 10061/11001):
      `remote_state_uncertain = False` (proven request never reached remote model inference).
    - Post-send / uncertain errors (ReadTimeout, WriteTimeout, RemoteProtocolError,
      ConnectionResetError, BrokenPipeError, ReadError, WriteError):
      `remote_state_uncertain = True` (conservative Fail-Closed protection).
    """
    if isinstance(exc, httpx.ConnectTimeout):
        return True, False, "connect_timeout"
    if isinstance(exc, httpx.PoolTimeout):
        return True, False, "pool_timeout"
    if isinstance(exc, httpx.ConnectError):
        return False, False, "connect_error"
    if isinstance(exc, httpx.ReadTimeout):
        return True, True, "read_timeout"
    if isinstance(exc, httpx.WriteTimeout):
        return True, True, "write_timeout"
    if isinstance(exc, (httpx.RemoteProtocolError, httpx.ReadError, httpx.WriteError)):
        return False, True, "post_send_io_error"

    chain = list(_iter_exception_chain(exc))
    for item in chain:
        if isinstance(item, socket.gaierror):
            return False, False, "dns_error"
        if isinstance(item, ConnectionRefusedError):
            return False, False, "connection_refused"
        err_no = getattr(item, "errno", None)
        win_err = getattr(item, "winerror", None)
        if err_no in _NEVER_REACHED_ERRNOS or win_err in _NEVER_REACHED_WINERRORS:
            return False, False, "connection_unreachable"

    is_timeout = any(
        isinstance(item, (TimeoutError, socket.timeout, httpx.TimeoutException))
        for item in chain
    )
    if is_timeout:
        return True, True, "timeout"
    if isinstance(exc, urllib.error.URLError):
        return False, True, "url_error"
    return False, True, "io_error"


def _parse_retry_after(raw: str | None) -> float | None:
    if not raw:
        return None
    cleaned = str(raw).strip()
    if cleaned.isdigit():
        val = float(int(cleaned))
        return max(0.0, min(3600.0, val))
    return None


def _build_ssl_verify(*, verify_ssl: bool, ca_bundle: str) -> bool | ssl.SSLContext:
    if not verify_ssl:
        return False
    if ca_bundle:
        return ssl.create_default_context(cafile=ca_bundle)
    return True


def _httpx_request(
    client: httpx.Client,
    method: str,
    target: ValidatedTargetUrl,
    path: str,
    headers: dict[str, str],
    body: bytes | None,
    *,
    connect_timeout: float,
    read_timeout: float,
    write_timeout: float,
    pool_timeout: float,
    max_response_bytes: int,
) -> tuple[int, bytes, dict[str, str]]:
    url = target.build_url(path, use_resolved_ip=bool(target.resolved_ip))
    req_headers = dict(headers)
    if target.resolved_ip and target.resolved_ip != target.host:
        req_headers["Host"] = target.host_header

    extensions: dict[str, Any] = {}
    if target.scheme == "https" and target.resolved_ip and target.resolved_ip != target.host:
        extensions["sni_hostname"] = target.host

    timeout = httpx.Timeout(
        connect=max(0.1, min(float(connect_timeout), float(read_timeout))),
        read=max(0.1, float(read_timeout)),
        write=max(0.1, min(float(write_timeout), float(read_timeout))),
        pool=max(0.1, min(float(pool_timeout), float(read_timeout))),
    )

    try:
        with client.stream(
            method=method,
            url=url,
            headers=req_headers,
            content=body,
            timeout=timeout,
            extensions=extensions or None,
        ) as resp:
            status = int(resp.status_code)
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            if 300 <= status < 400:
                raise PaddleTransportError(
                    f"拦截非法 HTTP {status} 重定向（禁止重定向，防止 SSRF 绕过白名单）",
                    status_code=status,
                    remote_state_uncertain=False,
                    error_phase="redirect_blocked",
                )
            buf = bytearray()
            for chunk in resp.iter_bytes():
                if not chunk:
                    continue
                buf.extend(chunk)
                if len(buf) > max_response_bytes:
                    raise PaddleTransportError(
                        f"远端响应体积超过上限（>{max_response_bytes} B），已截断拒绝解析",
                        status_code=status,
                        remote_state_uncertain=False,
                        error_phase="response_too_large",
                    )
            return status, bytes(buf), resp_headers
    except PaddleTransportError:
        raise
    except Exception as exc:  # noqa: BLE001
        is_to, uncertain, phase = classify_network_exception(exc)
        if phase == "connect_timeout":
            msg = f"建立 TCP 连接超时（{timeout.connect:.1f}s），请求尚未发送至远端模型服务"
        elif is_to and uncertain:
            msg = f"请求读取/传输超时（{read_timeout:.1f}s），远端可能仍在推理"
        elif not uncertain:
            msg = f"连接远端服务失败（{phase}，请求未到达模型）：{exc}"
        else:
            msg = f"网络通信异常（{phase}，远端状态未确认）：{exc}"
        raise PaddleTransportError(
            msg,
            is_timeout=is_to,
            remote_state_uncertain=uncertain,
            error_phase=phase,
        ) from exc


class PaddleDocumentAIProvider:
    """Adapter implementing `DocumentAIProvider` for offline PaddleX Serving."""

    provider_name = "paddleocr_vl"

    def __init__(
        self,
        config: DocumentAIConfig,
        *,
        transport: HttpTransport | None = None,
        dns_resolver: Callable[..., list[Any]] | None = None,
    ) -> None:
        self._config = config
        self._transport = transport
        self._dns_resolver = dns_resolver
        self.last_request_build_ms: float = 0.0
        self._client_lock = threading.Lock()
        self._http_client: httpx.Client | None = None

    def _get_http_client(self) -> httpx.Client:
        with self._client_lock:
            if self._http_client is None or self._http_client.is_closed:
                verify = _build_ssl_verify(
                    verify_ssl=self._config.verify_ssl,
                    ca_bundle=self._config.ca_bundle,
                )
                self._http_client = httpx.Client(
                    verify=verify,
                    follow_redirects=False,
                    trust_env=(not self._config.bypass_proxy),
                    limits=httpx.Limits(max_connections=4, max_keepalive_connections=2),
                )
            return self._http_client

    def close(self) -> None:
        with self._client_lock:
            if self._http_client is not None and not self._http_client.is_closed:
                try:
                    self._http_client.close()
                except Exception:
                    pass
                self._http_client = None

    def __del__(self) -> None:
        self.close()

    def _headers(self, *, has_json_body: bool = False) -> dict[str, str]:
        headers: dict[str, str] = {"Accept": "application/json"}
        if has_json_body:
            headers["Content-Type"] = "application/json"
        token = self._config.auth_token.strip()
        if token:
            header_name = self._config.auth_header or "Authorization"
            if header_name.lower() == "authorization" and not token.lower().startswith("bearer "):
                headers[header_name] = f"Bearer {token}"
            else:
                headers[header_name] = token
        return headers

    def _call(
        self,
        method: str,
        path: str,
        *,
        payload: dict[str, Any] | None,
        timeout: float,
    ) -> tuple[int, bytes, dict[str, str]]:
        try:
            target = validate_target_url_details(
                self._config.base_url,
                allowed_hosts=self._config.allowed_hosts,
                resolve_dns=(self._transport is None),
                resolver=self._dns_resolver,
            )
        except InputValidationError as exc:
            raise PaddleTransportError(
                str(exc),
                remote_state_uncertain=False,
                error_phase="url_validation",
            ) from exc
        except OSError as exc:
            is_to, uncertain, phase = classify_network_exception(exc)
            raise PaddleTransportError(
                f"目标地址解析失败（{phase}，请求未发出）：{exc}",
                is_timeout=is_to,
                remote_state_uncertain=uncertain,
                error_phase=phase,
            ) from exc

        body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        headers = self._headers(has_json_body=payload is not None)
        if self._transport is not None:
            url = target.build_url(path, use_resolved_ip=False)
            try:
                status_code, raw_bytes = self._transport(method, url, headers, body, timeout)
            except PaddleTransportError:
                raise
            except Exception as exc:  # noqa: BLE001
                is_to, uncertain, phase = classify_network_exception(exc)
                raise PaddleTransportError(
                    f"网络请求失败（{phase}）：{exc}",
                    is_timeout=is_to,
                    remote_state_uncertain=uncertain,
                    error_phase=phase,
                ) from exc
            if 300 <= int(status_code) < 400:
                raise PaddleTransportError(
                    f"拦截非法 HTTP {status_code} 重定向（SSRF 防护）",
                    status_code=int(status_code),
                    remote_state_uncertain=False,
                    error_phase="redirect_blocked",
                )
            if len(raw_bytes) > self._config.max_response_bytes:
                raise PaddleTransportError(
                    f"远端响应体积 {len(raw_bytes)} B 超过上限 {self._config.max_response_bytes} B",
                    remote_state_uncertain=False,
                    error_phase="response_too_large",
                )
            return int(status_code), raw_bytes, {}

        client = self._get_http_client()
        return _httpx_request(
            client,
            method,
            target,
            path,
            headers,
            body,
            connect_timeout=self._config.connect_timeout_seconds,
            read_timeout=timeout,
            write_timeout=self._config.write_timeout_seconds,
            pool_timeout=self._config.pool_timeout_seconds,
            max_response_bytes=self._config.max_response_bytes,
        )

    def health_check(self, *, timeout_seconds: float | None = None) -> DocumentAIHealth:
        checked_at = _utc_now_iso()
        expected = self._config.profile.value
        if not self._config.configured:
            return DocumentAIHealth(
                reachable=False,
                healthy=False,
                provider=self.provider_name,
                endpoint_configured=False,
                expected_profile=expected,
                model_version=self._config.model_version,
                error="DOCUMENT_AI_BASE_URL 未配置",
                checked_at=checked_at,
            )

        timeout = timeout_seconds if timeout_seconds is not None else self._config.health_timeout_seconds
        t0 = time.monotonic()
        try:
            status_code, raw_bytes, _resp_hdrs = self._call("GET", "/health", payload=None, timeout=timeout)
            latency_ms = round((time.monotonic() - t0) * 1000.0, 2)
        except PaddleTransportError as exc:
            latency_ms = round((time.monotonic() - t0) * 1000.0, 2)
            return DocumentAIHealth(
                reachable=False,
                healthy=False,
                provider=self.provider_name,
                endpoint_configured=True,
                expected_profile=expected,
                model_version=self._config.model_version,
                latency_ms=latency_ms,
                error=redact_document_ai_text(str(exc), secrets=(self._config.auth_token,)),
                checked_at=checked_at,
            )

        parsed: dict[str, Any] = {}
        try:
            obj = json.loads(raw_bytes.decode("utf-8", errors="replace"))
            if isinstance(obj, dict):
                parsed = obj
        except Exception:
            parsed = {}

        is_healthy = status_code == 200 and (
            (parsed.get("errorCode") == 0 and not isinstance(parsed.get("errorCode"), bool))
            or str(parsed.get("errorMsg") or "").strip().lower() == "healthy"
            or str(parsed.get("status") or "").strip().lower() in {"ok", "healthy"}
        )

        # DEF-08: Support both camelCase (`activeProfile`) and snake_case (`active_profile`);
        # never default to matching when profile is absent/unrecognized.
        detected_profile: str | None = None
        for key in ("activeProfile", "active_profile", "profile", "pipeline"):
            val = parsed.get(key)
            if isinstance(val, str) and val.strip():
                low = val.strip().lower()
                if "vl" in low or "layout" in low:
                    detected_profile = DocumentAIProfile.VL.value
                elif "light" in low or "ocr" in low:
                    detected_profile = DocumentAIProfile.LIGHTWEIGHT.value
                break

        profile_matches: bool | None = (
            (detected_profile == expected) if detected_profile is not None else None
        )
        return DocumentAIHealth(
            reachable=True,
            healthy=is_healthy,
            provider=self.provider_name,
            endpoint_configured=True,
            active_profile=detected_profile,
            expected_profile=expected,
            profile_matches=profile_matches,
            model_version=str(parsed.get("modelVersion") or parsed.get("model_version") or self._config.model_version),
            latency_ms=latency_ms,
            status_code=status_code,
            error="" if is_healthy else f"HTTP {status_code}: {redact_document_ai_text(raw_bytes.decode('utf-8', errors='replace'), secrets=(self._config.auth_token,), max_chars=200)}",
            checked_at=checked_at,
        )

    def build_request_payload(self, request: DocumentAIRequest) -> tuple[str, dict[str, Any]]:
        b64 = base64.b64encode(request.image_bytes).decode("ascii")
        file_type = 0 if request.mime_type.lower() == "application/pdf" else 1
        params = build_validated_request_params(
            profile=request.profile,
            coverage_scope=request.coverage_scope,
            verified_optional_params=self._config.verified_optional_params,
            requested_overrides=request.optional_param_overrides,
            allow_skip_layout_on_single_element=self._config.allow_skip_layout_on_single_element,
        )
        route = "/ocr" if request.profile == DocumentAIProfile.LIGHTWEIGHT else "/layout-parsing"
        payload: dict[str, Any] = {"file": b64, "fileType": file_type, **params}
        return route, payload

    def parse_page(
        self,
        request: DocumentAIRequest,
        *,
        timeout_seconds: float,
    ) -> dict[str, Any]:
        t_b0 = time.monotonic()
        route, payload = self.build_request_payload(request)
        self.last_request_build_ms = round(max(0.0, (time.monotonic() - t_b0) * 1000.0), 3)
        status_code, raw_bytes, resp_headers = self._call("POST", route, payload=payload, timeout=timeout_seconds)
        if status_code == 404:
            raise PaddleTransportError(
                f"远端路由 {route} 返回 404（可能与当前远端 ACTIVE_PROFILE 不匹配）",
                status_code=404,
                remote_state_uncertain=False,
                error_phase="http_404",
            )
        if status_code == 429:
            retry_after = _parse_retry_after(resp_headers.get("retry-after"))
            preview = redact_document_ai_text(
                raw_bytes.decode("utf-8", errors="replace"),
                secrets=(self._config.auth_token,),
                max_chars=200,
            )
            raise PaddleTransportError(
                f"远端模型服务限流/繁忙（HTTP 429）：{preview}",
                status_code=429,
                remote_state_uncertain=False,
                error_phase="http_429_rate_limited",
                retry_after_seconds=retry_after,
            )
        if status_code >= 400:
            preview = redact_document_ai_text(
                raw_bytes.decode("utf-8", errors="replace"),
                secrets=(self._config.auth_token,),
                max_chars=200,
            )
            raise PaddleTransportError(
                f"远端文档解析返回 HTTP {status_code}: {preview}",
                status_code=status_code,
                remote_state_uncertain=False,
                error_phase=f"http_{status_code}",
            )
        try:
            obj = json.loads(raw_bytes.decode("utf-8"))
        except Exception as exc:
            raise PaddleTransportError(
                f"远端响应非合法 JSON：{exc}",
                status_code=status_code,
                remote_state_uncertain=False,
                error_phase="invalid_json",
            ) from exc
        if not isinstance(obj, dict):
            raise PaddleTransportError(
                "远端响应顶层不是 JSON 对象",
                status_code=status_code,
                remote_state_uncertain=False,
                error_phase="invalid_json_root",
            )
        return obj

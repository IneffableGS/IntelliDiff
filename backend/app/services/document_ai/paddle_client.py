"""Hardened HTTP client adapter for PaddleOCR-VL-1.8 & PP-OCRv5 offline REST API."""

from __future__ import annotations

import base64
import json
import ssl
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable

from app.services.document_ai.api_capabilities import build_validated_request_params
from app.services.document_ai.config import DocumentAIConfig
from app.services.document_ai.protocol import (
    DocumentAIHealth,
    DocumentAIProfile,
    DocumentAIRequest,
)
from app.services.document_ai.security import (
    InputValidationError,
    redact_document_ai_text,
    validate_target_url,
)

HttpTransport = Callable[[str, str, dict[str, str], bytes | None, float], tuple[int, bytes]]


class PaddleTransportError(RuntimeError):
    """Normalized transport/HTTP error carrying timeout, network-uncertain & status metadata."""

    def __init__(
        self,
        message: str,
        *,
        is_timeout: bool = False,
        remote_state_uncertain: bool = False,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.is_timeout = is_timeout
        self.remote_state_uncertain = remote_state_uncertain or is_timeout
        self.status_code = status_code


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Strictly forbid HTTP 3xx redirects to prevent SSRF pivots."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        raise PaddleTransportError(
            f"拦截非法 HTTP {code} 重定向（禁止重定向，防止 SSRF 绕过白名单）",
            status_code=int(code),
            remote_state_uncertain=False,
        )


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _read_bounded(stream: Any, max_bytes: int) -> bytes:
    data = stream.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise PaddleTransportError(
            f"远端响应体积超过上限（>{max_bytes} B），已截断拒绝解析",
            remote_state_uncertain=False,
        )
    return data


def _default_urllib_transport(
    method: str,
    url: str,
    headers: dict[str, str],
    body: bytes | None,
    timeout: float,
    *,
    verify_ssl: bool = True,
    ca_bundle: str = "",
    bypass_proxy: bool = True,
    max_response_bytes: int = 8 * 1024 * 1024,
) -> tuple[int, bytes]:
    req = urllib.request.Request(url=url, data=body, headers=headers, method=method)
    handlers: list[Any] = [_NoRedirectHandler()]
    if bypass_proxy:
        handlers.append(urllib.request.ProxyHandler({}))
    if url.lower().startswith("https://"):
        ctx = ssl.create_default_context(cafile=ca_bundle or None)
        if not verify_ssl:
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        handlers.append(urllib.request.HTTPSHandler(context=ctx))
    opener = urllib.request.build_opener(*handlers)
    try:
        with opener.open(req, timeout=timeout) as resp:
            status = int(resp.status)
            if 300 <= status < 400:
                raise PaddleTransportError(
                    f"拦截非法 HTTP {status} 重定向（SSRF 防护）",
                    status_code=status,
                    remote_state_uncertain=False,
                )
            return status, _read_bounded(resp, max_response_bytes)
    except PaddleTransportError:
        raise
    except urllib.error.HTTPError as exc:
        code = int(exc.code)
        if 300 <= code < 400:
            raise PaddleTransportError(
                f"拦截非法 HTTP {code} 重定向（SSRF 防护）",
                status_code=code,
                remote_state_uncertain=False,
            ) from exc
        err_body = b""
        try:
            err_body = exc.read(min(max_response_bytes, 65_536))
        except Exception:
            pass
        return code, err_body
    except TimeoutError as exc:
        raise PaddleTransportError(
            f"请求超时（{timeout:.1f}s），远端可能仍在推理",
            is_timeout=True,
            remote_state_uncertain=True,
        ) from exc
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        r_low = str(reason).lower()
        is_to = isinstance(reason, TimeoutError) or "timed out" in r_low
        never_reached = any(
            tok in r_low for tok in ("connection refused", "name or service not known", "nodename nor servname", "getaddrinfo")
        )
        raise PaddleTransportError(
            f"网络请求失败：{reason}",
            is_timeout=is_to,
            remote_state_uncertain=(not never_reached),
        ) from exc
    except OSError as exc:
        is_to = "timed out" in str(exc).lower()
        raise PaddleTransportError(
            f"网络 I/O 异常：{exc}",
            is_timeout=is_to,
            remote_state_uncertain=True,
        ) from exc


class PaddleDocumentAIProvider:
    """Adapter implementing `DocumentAIProvider` for offline PaddleX Serving."""

    provider_name = "paddleocr_vl"

    def __init__(
        self,
        config: DocumentAIConfig,
        *,
        transport: HttpTransport | None = None,
    ) -> None:
        self._config = config
        self._transport = transport
        self.last_request_build_ms: float = 0.0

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
    ) -> tuple[int, bytes]:
        try:
            safe_base = validate_target_url(
                self._config.base_url,
                allowed_hosts=self._config.allowed_hosts,
            )
        except InputValidationError as exc:
            raise PaddleTransportError(str(exc), remote_state_uncertain=False) from exc

        url = f"{safe_base}/{path.lstrip('/')}"
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        headers = self._headers(has_json_body=payload is not None)
        if self._transport is not None:
            status_code, raw_bytes = self._transport(method, url, headers, body, timeout)
            if 300 <= int(status_code) < 400:
                raise PaddleTransportError(
                    f"拦截非法 HTTP {status_code} 重定向（SSRF 防护）",
                    status_code=int(status_code),
                    remote_state_uncertain=False,
                )
            if len(raw_bytes) > self._config.max_response_bytes:
                raise PaddleTransportError(
                    f"远端响应体积 {len(raw_bytes)} B 超过上限 {self._config.max_response_bytes} B",
                    remote_state_uncertain=False,
                )
            return int(status_code), raw_bytes

        return _default_urllib_transport(
            method,
            url,
            headers,
            body,
            timeout,
            verify_ssl=self._config.verify_ssl,
            ca_bundle=self._config.ca_bundle,
            bypass_proxy=self._config.bypass_proxy,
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
            status_code, raw_bytes = self._call("GET", "/health", payload=None, timeout=timeout)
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
            parsed.get("errorCode") == 0
            or str(parsed.get("errorMsg") or "").strip().lower() == "healthy"
            or str(parsed.get("status") or "").strip().lower() in {"ok", "healthy"}
        )

        detected_profile: str | None = None
        for key in ("activeProfile", "profile", "pipeline"):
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
            model_version=str(parsed.get("modelVersion") or self._config.model_version),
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
        status_code, raw_bytes = self._call("POST", route, payload=payload, timeout=timeout_seconds)
        if status_code == 404:
            raise PaddleTransportError(
                f"远端路由 {route} 返回 404（可能与当前远端 ACTIVE_PROFILE 不匹配）",
                status_code=404,
                remote_state_uncertain=False,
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
            )
        try:
            obj = json.loads(raw_bytes.decode("utf-8"))
        except Exception as exc:
            raise PaddleTransportError(
                f"远端响应非合法 JSON：{exc}",
                status_code=status_code,
                remote_state_uncertain=False,
            ) from exc
        if not isinstance(obj, dict):
            raise PaddleTransportError(
                "远端响应顶层不是 JSON 对象",
                status_code=status_code,
                remote_state_uncertain=False,
            )
        return obj

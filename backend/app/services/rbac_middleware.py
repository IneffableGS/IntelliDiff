"""ASGI / HTTP middleware enforcing ADR-01 79-endpoint RBAC, Service Account scopes & Cookie CSRF (Track S1)."""

from __future__ import annotations

import json
import os
import secrets
from typing import Any, Callable

from starlette.requests import Request

from app.services.auth import authenticate_request
from app.services.rbac_policy import (
    CSRF_COOKIE_NAME,
    CSRF_HEADER_NAME,
    authorize_principal,
    match_route_policy,
    verify_same_origin,
)


def _json_error(status_code: int, code: str, message: str) -> bytes:
    return json.dumps(
        {"error": {"code": code, "message": message, "details": []}},
        ensure_ascii=False,
    ).encode("utf-8")


async def _send_json_error(send: Callable, status_code: int, code: str, message: str) -> None:
    body = _json_error(status_code, code, message)
    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": [
                (b"content-type", b"application/json; charset=utf-8"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body, "more_body": False})


class RbacCsrfMiddleware:
    """Enforce default-deny auth, 3-tier RBAC, Service Account scopes, and Cookie CSRF across /api/v1/*."""

    def __init__(self, app: Any, *, enforce: bool = True) -> None:
        self.app = app
        self.enforce = enforce

    async def __call__(self, scope: dict[str, Any], receive: Callable, send: Callable) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path") or "")
        if not path.startswith("/api/v1/"):
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method") or "GET").upper()
        if method == "OPTIONS":
            await self.app(scope, receive, send)
            return

        request = Request(scope, receive=receive)
        policy = match_route_policy(method, path)

        # Resolve principal (even on public endpoints if cookies/headers present, without failing)
        session_factory = getattr(request.app.state, "session_factory", None)
        principal: dict[str, Any] | None = None
        if session_factory is not None:
            with session_factory() as db_sess:
                principal = authenticate_request(request, db_sess)

        scope.setdefault("state", {})
        scope["state"]["rbac_enforced"] = bool(self.enforce)
        if principal is not None:
            scope["state"]["principal"] = principal
            scope["state"]["actor_name"] = principal["actorName"]
            scope["state"]["actor_type"] = principal["actorType"]

        if not self.enforce:
            await self.app(scope, receive, send)
            return

        # 1. Exact 3-endpoint public whitelist
        if policy is not None and policy.public:
            await self.app(scope, receive, send)
            return

        # 2. Default-deny unauthenticated requests (401)
        if principal is None:
            await _send_json_error(send, 401, "unauthenticated", "未登录或会话已失效，请先登录")
            return

        # 3. Unknown / unlisted API path -> fail-closed 403
        if policy is None:
            await _send_json_error(send, 403, "forbidden", "未授权的接口访问")
            return

        # 4. Role / Service Account Scope authorization (403)
        if not authorize_principal(policy, principal):
            await _send_json_error(send, 403, "forbidden", "当前身份权限不足，禁止访问该接口")
            return

        # 5. Browser Cookie path CSRF enforcement (double-submit token + Origin/Referer)
        if policy.requires_csrf and principal.get("authMethod") == "cookie":
            csrf_cookie = (request.cookies.get(CSRF_COOKIE_NAME) or "").strip()
            csrf_header = (request.headers.get(CSRF_HEADER_NAME) or "").strip()
            if not csrf_cookie or not csrf_header or not secrets.compare_digest(csrf_cookie, csrf_header):
                await _send_json_error(send, 403, "csrf_failed", "CSRF 校验失败：缺少或无效的 X-CSRF-Token")
                return
            origin = request.headers.get("origin") or request.headers.get("referer")
            host = request.headers.get("host")
            if origin and not verify_same_origin(origin, host):
                await _send_json_error(send, 403, "csrf_origin_mismatch", "CSRF 同源校验失败")
                return

        await self.app(scope, receive, send)


def should_enforce_rbac_by_default() -> bool:
    """Secure-by-default outside pytest; inside pytest enabled when AUTH_ENFORCE_RBAC=1."""
    raw = (os.getenv("AUTH_ENFORCE_RBAC") or "").strip().lower()
    if raw in {"1", "true", "yes"}:
        return True
    if raw in {"0", "false", "no"}:
        return False
    return not bool(os.getenv("PYTEST_CURRENT_TEST"))

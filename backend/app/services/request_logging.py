"""Phase 1 / Track L1 (ADR-06): X-Request-ID middleware, redacted JSON structured logging & file rotation."""

from __future__ import annotations

import contextvars
import json
import logging
import re
import uuid
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Callable

_REQUEST_ID_CTX: contextvars.ContextVar[str] = contextvars.ContextVar("civs_request_id", default="")
_SAFE_REQ_ID_RE = re.compile(r"^[A-Za-z0-9._-]{4,64}$")

_REDACT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)(password|passwd|pwd|secret|token|authorization|api[_-]?key)\s*[:=]\s*([^\s,;'\"]+)"), r"\1=***"),
    (re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://[^:/@\s]+:)([^@\s]+)(@)"), r"\1***\3"),
    # Redact 18-digit mainland China ID numbers
    (re.compile(r"\b(\d{6})\d{8}(\d{3}[\dXx])\b"), r"\1********\2"),
)


def get_current_request_id() -> str:
    return _REQUEST_ID_CTX.get() or ""


def redact_sensitive_text(text: str) -> str:
    out = str(text or "")
    for pat, repl in _REDACT_PATTERNS:
        out = pat.sub(repl, out)
    return out


class JsonStructuredFormatter(logging.Formatter):
    """Emit single-line JSON logs with timestamp, level, logger, requestId, message (redacted) & exception."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "requestId": get_current_request_id() or None,
            "message": redact_sensitive_text(record.getMessage()),
        }
        if record.exc_info:
            payload["exception"] = redact_sensitive_text(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)


def configure_rotating_json_logger(
    logger_name: str,
    log_file: Path,
    *,
    max_bytes: int = 10 * 1024 * 1024,
    backup_count: int = 5,
    level: int = logging.INFO,
) -> logging.Logger:
    """Attach an append-only rotating JSON file handler to the named logger."""
    log_file.parent.mkdir(parents=True, exist_ok=True)
    log = logging.getLogger(logger_name)
    log.setLevel(level)
    handler = RotatingFileHandler(
        filename=str(log_file),
        mode="a",
        maxBytes=max(1024, int(max_bytes)),
        backupCount=max(1, int(backup_count)),
        encoding="utf-8",
    )
    handler.setFormatter(JsonStructuredFormatter())
    log.addHandler(handler)
    return log


class RequestIdMiddleware:
    """ASGI middleware propagating or generating X-Request-ID across request lifecycle & response headers."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Callable, send: Callable) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        incoming = ""
        for k, v in scope.get("headers") or []:
            if k.lower() == b"x-request-id":
                try:
                    cand = v.decode("ascii").strip()
                    if _SAFE_REQ_ID_RE.fullmatch(cand):
                        incoming = cand
                except Exception:
                    pass
                break
        req_id = incoming or uuid.uuid4().hex
        scope.setdefault("state", {})["request_id"] = req_id
        token = _REQUEST_ID_CTX.set(req_id)

        async def send_with_request_id(message: dict[str, Any]) -> None:
            if message.get("type") == "http.response.start":
                headers = list(message.get("headers") or [])
                headers.append((b"x-request-id", req_id.encode("ascii")))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            _REQUEST_ID_CTX.reset(token)

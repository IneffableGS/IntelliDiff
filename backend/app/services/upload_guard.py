"""Four-layer upload size, streaming ASGI byte-count, magic-header & temp-disk guards (ADR-02 / Track S2).

Layer 1: Gateway (deploy/nginx.conf client_max_body_size).
Layer 2: ASGI StreamingUploadLimitMiddleware — counts actual received bytes on the wire,
         catching missing/forged Content-Length and Transfer-Encoding: chunked with 413.
Layer 3: Bounded chunked reader for UploadFile (e.g., 20MB evidence PDF + %PDF magic check).
Layer 4: Isolated temp directory free-space guard & try/finally cleanup.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any, Callable

from fastapi import UploadFile

from app.services.records import ApiError

DEFAULT_EVIDENCE_MAX_BYTES = 20 * 1024 * 1024  # 20 MB
DEFAULT_COMPARE_UPLOAD_MAX_BYTES = 90 * 1024 * 1024  # 2 x 40MB PDFs + multipart overhead
DEFAULT_GENERIC_BODY_MAX_BYTES = 25 * 1024 * 1024
READ_CHUNK_BYTES = 64 * 1024


def ensure_temp_disk_headroom(target_dir: Path, *, min_free_bytes: int = 128 * 1024 * 1024) -> None:
    """Layer 4: Verify temp/upload directory has sufficient free disk space before writing."""
    resolved = Path(target_dir).resolve()
    resolved.mkdir(parents=True, exist_ok=True)
    usage = shutil.disk_usage(resolved)
    if usage.free < min_free_bytes:
        raise ApiError(
            507,
            "insufficient_storage",
            f"临时存储目录剩余空间不足（当前 {usage.free // (1024 * 1024)} MB < 最低要求 {min_free_bytes // (1024 * 1024)} MB）",
        )


def read_bounded_pdf_upload(
    upload: UploadFile | None,
    *,
    label: str = "PDF",
    max_bytes: int = DEFAULT_EVIDENCE_MAX_BYTES,
) -> bytes | None:
    """Layer 3: Stream-read UploadFile in 64KB chunks with hard size cap (413) & %PDF magic check (400)."""
    if upload is None:
        return None
    chunks: list[bytes] = []
    total = 0
    try:
        while True:
            chunk = upload.file.read(READ_CHUNK_BYTES)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ApiError(
                    413,
                    "payload_too_large",
                    f"{label} 文件体积超过上限（最大 {max_bytes // (1024 * 1024)} MB）",
                )
            chunks.append(chunk)
    finally:
        try:
            upload.file.close()
        except Exception:
            pass

    data = b"".join(chunks)
    if not data:
        return b""
    if b"%PDF" not in data[:1024]:
        raise ApiError(
            400,
            "invalid_file_magic",
            f"{label} 文件头校验失败：非有效 %PDF 文件",
        )
    return data


def _route_max_body_bytes(path: str, *, compare_max: int, evidence_max: int, default_max: int) -> int:
    if path.endswith("/evidence"):
        return evidence_max
    if path.startswith("/api/v1/pdf-compare/tasks") or path.startswith("/api/v1/compare/tasks") or path.startswith("/api/v1/compare/detect"):
        return compare_max
    return default_max


class StreamingUploadLimitMiddleware:
    """Layer 2: Pure ASGI streaming byte-counter middleware rejecting >limit requests with 413.

    Enforces limit on BOTH declared Content-Length AND actual streamed body bytes
    (defeating chunked transfer encoding and forged small Content-Length headers).
    """

    def __init__(
        self,
        app: Any,
        *,
        compare_max_bytes: int = DEFAULT_COMPARE_UPLOAD_MAX_BYTES,
        evidence_max_bytes: int = DEFAULT_EVIDENCE_MAX_BYTES + 2 * 1024 * 1024,
        default_max_bytes: int = DEFAULT_GENERIC_BODY_MAX_BYTES,
    ) -> None:
        self.app = app
        self.compare_max_bytes = max(1024, int(compare_max_bytes))
        self.evidence_max_bytes = max(1024, int(evidence_max_bytes))
        self.default_max_bytes = max(1024, int(default_max_bytes))

    async def __call__(self, scope: dict[str, Any], receive: Callable, send: Callable) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method") or "GET").upper()
        if method not in {"POST", "PUT", "PATCH"}:
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path") or "")
        limit = _route_max_body_bytes(
            path,
            compare_max=self.compare_max_bytes,
            evidence_max=self.evidence_max_bytes,
            default_max=self.default_max_bytes,
        )

        # Fast-reject honest large Content-Length before reading body
        for k, v in scope.get("headers") or []:
            if k.lower() == b"content-length":
                try:
                    declared = int(v.decode("ascii").strip())
                except ValueError:
                    declared = -1
                if declared > limit:
                    await self._send_413(send, limit)
                    return

        received_bytes = 0
        exceeded = False

        async def bounded_receive() -> dict[str, Any]:
            nonlocal received_bytes, exceeded
            message = await receive()
            if message.get("type") == "http.request":
                body = message.get("body") or b""
                received_bytes += len(body)
                if received_bytes > limit:
                    exceeded = True
                    raise _BodyLimitExceeded(limit)
            return message

        response_started = False

        async def guarded_send(message: dict[str, Any]) -> None:
            nonlocal response_started
            if exceeded:
                # Suppress inner ServerErrorMiddleware 500 when body limit already tripped.
                return
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, bounded_receive, guarded_send)
        except _BodyLimitExceeded:
            pass

        if exceeded and not response_started:
            await self._send_413(send, limit)

    @staticmethod
    async def _send_413(send: Callable, limit: int) -> None:
        payload = json.dumps(
            {
                "error": {
                    "code": "payload_too_large",
                    "message": f"请求体超过大小上限（{limit} 字节），已流式拦截",
                }
            },
            ensure_ascii=False,
        ).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json; charset=utf-8"),
                    (b"content-length", str(len(payload)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": payload, "more_body": False})


class _BodyLimitExceeded(Exception):
    def __init__(self, limit: int) -> None:
        super().__init__(f"body exceeded {limit}")
        self.limit = limit

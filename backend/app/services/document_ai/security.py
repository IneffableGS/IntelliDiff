"""Input validation, SSRF/URL rejection, zero-dep image pixel bounds & log redaction."""

from __future__ import annotations

import re
import struct
from typing import Iterable

_REMOTE_URL_RE = re.compile(r"^(?:https?|ftp|file|gopher|data)://", re.IGNORECASE)
_BASE64_BLOB_RE = re.compile(r"[A-Za-z0-9+/]{120,}={0,2}")
_ID_CARD_RE = re.compile(r"\b(\d{6})\d{8}(\d{3}[\dXx])\b")
_SECRET_KV_RE = re.compile(
    r"(?i)(authorization|bearer|token|secret|password|passwd|api[_-]?key)\s*[:=]\s*([^\s,;'\"\}]+)"
)


class InputValidationError(ValueError):
    """Raised when an input violates Document AI security or resource bounds."""


def probe_image_dimensions(data: bytes) -> tuple[int, int] | None:
    """Inspect PNG, JPEG, or BMP dimensions from headers without decoding full pixel buffers."""
    if len(data) < 24:
        return None
    if data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        w, h = struct.unpack(">II", data[16:24])
        return int(w), int(h)
    if data[:2] == b"BM" and len(data) >= 26:
        w, h = struct.unpack("<ii", data[18:26])
        return abs(int(w)), abs(int(h))
    if data[:2] == b"\xff\xd8":
        i = 2
        n = len(data)
        while i + 4 < n:
            if data[i] != 0xFF:
                i += 1
                continue
            while i < n and data[i] == 0xFF:
                i += 1
            if i >= n:
                break
            marker = data[i]
            i += 1
            if marker in {0xD8, 0xD9, 0x01} or (0xD0 <= marker <= 0xD7):
                continue
            if i + 2 > n:
                break
            seg_len = struct.unpack(">H", data[i : i + 2])[0]
            if seg_len < 2 or i + seg_len > n:
                break
            if marker in {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}:
                if seg_len >= 7:
                    h, w = struct.unpack(">HH", data[i + 3 : i + 7])
                    return int(w), int(h)
            i += seg_len
    return None


def validate_document_ai_input(
    *,
    image_bytes: bytes,
    filename: str,
    remote_url: str | None = None,
    max_payload_bytes: int = 8 * 1024 * 1024,
    max_image_pixels: int = 4_000_000,
) -> tuple[int, int] | None:
    """Enforce SSRF URL rejection, payload byte cap, and pixel count cap."""
    if remote_url is not None and str(remote_url).strip():
        raise InputValidationError("禁止向文档解析服务传入远程 URL，仅允许本地 Base64 字节传输")
    if _REMOTE_URL_RE.match((filename or "").strip()):
        raise InputValidationError("文件名不得为远程 URL 协议")
    if not image_bytes:
        raise InputValidationError("待解析页面字节为空")
    if len(image_bytes) > max_payload_bytes:
        raise InputValidationError(
            f"单页载荷体积 {len(image_bytes)} B 超出上限 {max_payload_bytes} B"
        )
    dims = probe_image_dimensions(image_bytes)
    if dims is not None:
        w, h = dims
        if w <= 0 or h <= 0:
            raise InputValidationError("图像尺寸无效")
        if w * h > max_image_pixels:
            raise InputValidationError(
                f"单页像素总数 {w}x{h}={w * h} 超出上限 {max_image_pixels}，请先降采样再送审"
            )
    return dims


def redact_document_ai_text(
    text: str,
    *,
    secrets: Iterable[str] = (),
    max_chars: int = 400,
) -> str:
    """Strip auth tokens, Base64 payloads, and China ID numbers before logging or tracing."""
    out = str(text or "")
    for secret in secrets:
        s = str(secret or "")
        if len(s) >= 4:
            out = out.replace(s, "***")
    out = _SECRET_KV_RE.sub(r"\1=***", out)
    out = _BASE64_BLOB_RE.sub("[BASE64_REDACTED]", out)
    out = _ID_CARD_RE.sub(r"\1********\2", out)
    if max_chars >= 0 and len(out) > max_chars:
        return out[:max_chars] + "..."
    return out

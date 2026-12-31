"""Input validation, Fail-Closed SSRF/URL/host-allowlist guards, DNS rebinding pinning & log redaction."""

from __future__ import annotations

import ipaddress
import re
import socket
import struct
from dataclasses import dataclass
from typing import Callable, Iterable
from urllib.parse import urlsplit

_REMOTE_URL_RE = re.compile(r"^(?:https?|ftp|file|gopher|data)://", re.IGNORECASE)
_BASE64_BLOB_RE = re.compile(r"[A-Za-z0-9+/]{120,}={0,2}")
_ID_CARD_RE = re.compile(r"\b(\d{6})\d{8}(\d{3}[\dXx])\b")
_SECRET_KV_RE = re.compile(
    r"(?i)(authorization|bearer|token|secret|password|passwd|api[_-]?key)\s*[:=]\s*([^\s,;'\"\}]+)"
)
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f\\]")
_AMBIGUOUS_NUMERIC_HOST_RE = re.compile(r"^(?:0x[0-9a-f]+|\d+)$", re.IGNORECASE)
_BLOCKED_METADATA_HOSTS = frozenset(
    {
        "169.254.169.254",
        "169.254.170.2",
        "metadata.google.internal",
        "metadata.goog",
        "metadata",
        "0.0.0.0",
        "::",
    }
)


class InputValidationError(ValueError):
    """Raised when an input or target endpoint violates Document AI security or resource bounds."""


@dataclass(frozen=True)
class ValidatedTargetUrl:
    scheme: str
    host: str
    port: int
    base_path: str
    canonical_base_url: str
    host_header: str
    resolved_ip: str | None = None

    def build_url(self, path: str, *, use_resolved_ip: bool = False) -> str:
        rel = "/" + path.lstrip("/")
        prefix = self.base_path.rstrip("/")
        full_path = f"{prefix}{rel}" if prefix else rel
        if not use_resolved_ip or not self.resolved_ip:
            return f"{self.canonical_base_url}{rel}"
        ip_host = f"[{self.resolved_ip}]" if ":" in self.resolved_ip else self.resolved_ip
        default_port = 443 if self.scheme == "https" else 80
        port_part = "" if self.port == default_port else f":{self.port}"
        return f"{self.scheme}://{ip_host}{port_part}{full_path}"


def _is_ambiguous_ipv4_representation(host: str) -> bool:
    """Reject octal/hex/short-form/integer IPv4 bypasses (e.g. 0177.0.0.1, 2130706433, 127.1)."""
    if _AMBIGUOUS_NUMERIC_HOST_RE.match(host):
        return True
    parts = host.split(".")
    if 1 < len(parts) <= 4 and all(
        re.match(r"^(?:0x[0-9a-f]+|\d+)$", p, re.IGNORECASE) for p in parts if p
    ):
        if len(parts) != 4:
            return True
        for p in parts:
            if p.lower().startswith("0x"):
                return True
            if len(p) > 1 and p.startswith("0"):
                return True
    return False


def _validate_ip_address(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address, *, raw_label: str) -> None:
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped
    if str(ip_obj) in _BLOCKED_METADATA_HOSTS:
        raise InputValidationError(f"禁止访问受限/元数据地址：{raw_label}")
    if ip_obj.is_link_local or ip_obj.is_multicast or ip_obj.is_unspecified or ip_obj.is_reserved:
        raise InputValidationError(f"禁止访问链路本地/未指定/组播/保留地址：{raw_label} ({ip_obj})")
    if not (ip_obj.is_private or ip_obj.is_loopback):
        raise InputValidationError(
            f"禁止向公网地址外发文档数据（仅允许授权内网私有地址或显式测试回环）：{raw_label} ({ip_obj})"
        )


def _normalize_allowlist(allowed_hosts: Iterable[str]) -> tuple[set[str], set[tuple[str, int]]]:
    hosts_only: set[str] = set()
    host_ports: set[tuple[str, int]] = set()
    for raw in allowed_hosts:
        item = str(raw or "").strip().lower()
        if not item:
            continue
        if "://" in item or "/" in item or "@" in item or _CONTROL_CHAR_RE.search(item):
            continue
        if item.startswith("["):
            if "]" not in item:
                continue
            h_part, rest = item[1:].split("]", 1)
            h_norm = h_part.strip().lower()
            if rest.startswith(":") and rest[1:].isdigit():
                host_ports.add((h_norm, int(rest[1:])))
            elif not rest:
                hosts_only.add(h_norm)
        elif item.count(":") == 1:
            h_part, p_part = item.rsplit(":", 1)
            if p_part.isdigit():
                host_ports.add((h_part.strip().lower(), int(p_part)))
            else:
                hosts_only.add(item)
        else:
            hosts_only.add(item)
    return hosts_only, host_ports


def validate_target_url_details(
    base_url: str,
    *,
    allowed_hosts: Iterable[str] = (),
    resolve_dns: bool = False,
    resolver: Callable[..., list[Any]] | None = None,
) -> ValidatedTargetUrl:
    """Strictly validate target URL (Fail-Closed on empty allowlist, SSRF/IP/DNS rebinding hardened)."""
    cleaned = str(base_url or "").strip().rstrip("/")
    if not cleaned:
        raise InputValidationError("DOCUMENT_AI_BASE_URL 未配置")
    if _CONTROL_CHAR_RE.search(cleaned):
        raise InputValidationError("DOCUMENT_AI_BASE_URL 包含非法控制字符或反斜杠")

    parsed = urlsplit(cleaned)
    scheme = (parsed.scheme or "").lower()
    if scheme not in {"http", "https"}:
        raise InputValidationError(f"禁止非 HTTP/HTTPS 协议：{scheme or 'empty'}")
    if parsed.username or parsed.password or "@" in (parsed.netloc or ""):
        raise InputValidationError("DOCUMENT_AI_BASE_URL 不得包含内嵌账号密码凭据")
    if parsed.query or parsed.fragment:
        raise InputValidationError("DOCUMENT_AI_BASE_URL 不得包含查询参数或锚点片段")

    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise InputValidationError("DOCUMENT_AI_BASE_URL 缺少有效主机名")
    if _is_ambiguous_ipv4_representation(host):
        raise InputValidationError(f"禁止非标准数字/八进制/十六进制 IP 表示法（SSRF 防护）：{host}")

    try:
        port = parsed.port if parsed.port is not None else (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise InputValidationError(f"DOCUMENT_AI_BASE_URL 端口非法：{exc}") from exc
    if port < 1 or port > 65535:
        raise InputValidationError(f"DOCUMENT_AI_BASE_URL 端口超出范围：{port}")

    if host in _BLOCKED_METADATA_HOSTS:
        raise InputValidationError(f"禁止访问受限/元数据地址：{host}")

    # DEF-04 (P0): Fail-Closed whenever allowed_hosts is empty!
    allow_hosts, allow_host_ports = _normalize_allowlist(allowed_hosts)
    if not allow_hosts and not allow_host_ports:
        raise InputValidationError(
            "DOCUMENT_AI_ALLOWED_HOSTS 未配置，已按 Fail-Closed 拒绝出站请求（SSRF 防护）"
        )

    # Canonicalize literal IP host before allowlist comparison (NEVER catch InputValidationError!)
    literal_ip: ipaddress.IPv4Address | ipaddress.IPv6Address | None = None
    try:
        literal_ip = ipaddress.ip_address(host)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        _validate_ip_address(literal_ip, raw_label=host)
        host_canonical = str(
            literal_ip.ipv4_mapped
            if isinstance(literal_ip, ipaddress.IPv6Address) and literal_ip.ipv4_mapped
            else literal_ip
        )
    else:
        host_canonical = host

    is_authorized = (
        host in allow_hosts
        or host_canonical in allow_hosts
        or (host, port) in allow_host_ports
        or (host_canonical, port) in allow_host_ports
    )
    if not is_authorized:
        raise InputValidationError(
            f"目标地址 {host}:{port} 不在 DOCUMENT_AI_ALLOWED_HOSTS 白名单中，已拦截（SSRF 防护）"
        )

    resolved_ip: str | None = str(literal_ip) if literal_ip is not None else None
    if resolve_dns and literal_ip is None:
        dns_fn = resolver or socket.getaddrinfo
        try:
            infos = dns_fn(host, port, type=socket.SOCK_STREAM)
        except OSError as exc:
            # Propagate OSError/gaierror so transport classifies DNS resolution failure as never_reached
            raise
        if not infos:
            raise socket.gaierror(f"无法解析目标主机：{host}")
        validated_ips: list[str] = []
        for info in infos:
            sockaddr = info[4]
            if not sockaddr:
                continue
            cand_raw = str(sockaddr[0]).split("%", 1)[0]
            cand_ip = ipaddress.ip_address(cand_raw)
            _validate_ip_address(cand_ip, raw_label=host)
            validated_ips.append(str(cand_ip))
        if not validated_ips:
            raise InputValidationError(f"目标主机 {host} 未返回合法内网 IP")
        resolved_ip = validated_ips[0]

    default_port = 443 if scheme == "https" else 80
    host_display = f"[{host}]" if ":" in host else host
    port_suffix = "" if port == default_port else f":{port}"
    host_header = f"{host_display}{port_suffix}"
    base_path = (parsed.path or "").rstrip("/")
    canonical_base = f"{scheme}://{host_header}{base_path}"

    return ValidatedTargetUrl(
        scheme=scheme,
        host=host,
        port=port,
        base_path=base_path,
        canonical_base_url=canonical_base,
        host_header=host_header,
        resolved_ip=resolved_ip,
    )


def validate_target_url(base_url: str, *, allowed_hosts: Iterable[str] = ()) -> str:
    return validate_target_url_details(base_url, allowed_hosts=allowed_hosts, resolve_dns=False).canonical_base_url


def probe_image_dimensions(data: bytes) -> tuple[int, int] | None:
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

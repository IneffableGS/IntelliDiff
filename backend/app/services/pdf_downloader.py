from __future__ import annotations

import hashlib
import ipaddress
import os
import re
import socket
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

import httpx
import pymupdf

_HARD_BLOCKED_NETWORKS = (
    ipaddress.ip_network("127.0.0.0/8"),       # IPv4 loopback
    ipaddress.ip_network("169.254.0.0/16"),    # IPv4 link-local & cloud metadata
    ipaddress.ip_network("0.0.0.0/8"),         # IPv4 unspecified
    ipaddress.ip_network("224.0.0.0/4"),       # IPv4 multicast
    ipaddress.ip_network("240.0.0.0/4"),       # IPv4 reserved
    ipaddress.ip_network("100.64.0.0/10"),     # CGNAT shared
    ipaddress.ip_network("::1/128"),           # IPv6 loopback
    ipaddress.ip_network("::/128"),            # IPv6 unspecified
    ipaddress.ip_network("fe80::/10"),         # IPv6 link-local
    ipaddress.ip_network("ff00::/8"),          # IPv6 multicast
    ipaddress.ip_network("::ffff:127.0.0.0/104"),
    ipaddress.ip_network("::ffff:169.254.0.0/112"),
    ipaddress.ip_network("::ffff:0.0.0.0/104"),
)
_HARD_BLOCKED_HOSTNAMES = frozenset({"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"})
_REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})
MAX_REDIRECT_HOPS = 3


def _parse_csv_list(raw: str | list[str] | tuple[str, ...] | None) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, (list, tuple, set)):
        return [str(x).strip() for x in raw if str(x).strip()]
    return [part.strip() for part in str(raw).split(",") if part.strip()]


def _is_hard_blocked_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    # Unwrap IPv4-mapped IPv6 (e.g. ::ffff:127.0.0.1) so it cannot bypass IPv4 rules.
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        if _is_hard_blocked_ip(ip_obj.ipv4_mapped):
            return True
    if ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_multicast or ip_obj.is_unspecified:
        return True
    return any(ip_obj in net for net in _HARD_BLOCKED_NETWORKS)


def _host_matches_whitelist(host: str, allowed_hosts: list[str]) -> bool:
    h = host.strip().lower().rstrip(".")
    for pattern in allowed_hosts:
        p = pattern.strip().lower().rstrip(".")
        if not p:
            continue
        if p.startswith("*."):
            suffix = p[1:]
            if h.endswith(suffix) and len(h) > len(suffix):
                return True
        elif h == p:
            return True
    return False


def _ip_matches_cidrs(
    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address,
    allowed_cidrs: list[str],
) -> bool:
    for raw in allowed_cidrs:
        try:
            net = ipaddress.ip_network(raw.strip(), strict=False)
        except ValueError:
            continue
        if ip_obj.version == net.version and ip_obj in net:
            return True
    return False


def resolve_and_validate_ssrf_target(
    url: str,
    *,
    allowed_hosts: list[str] | None = None,
    allowed_cidrs: list[str] | None = None,
    resolve_fn: Callable[[str, int], list[str]] | None = None,
) -> tuple[str, str, int, str]:
    """Validate URL against hard-blocked SSRF blacklist & optional whitelist; return (scheme, host, port, pinned_ip).

    Hard blacklist ALWAYS takes precedence over any whitelist (ADR-02).
    """
    cleaned = validate_http_url(url)
    parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise PdfDownloadError("EDOR_URL 缺少主机名", error_code="INVALID_URL", attempts=0, retryable=False)
    if host in _HARD_BLOCKED_HOSTNAMES or host.endswith(".localhost"):
        raise PdfDownloadError(
            f"SSRF 硬黑名单拦截：禁止访问本地主机 {host}",
            error_code="SSRF_BLOCKED",
            attempts=0,
            retryable=False,
        )
    port = parsed.port or (443 if scheme == "https" else 80)

    # Resolve all A/AAAA records
    ips: list[str] = []
    try:
        ip_literal = ipaddress.ip_address(host.strip("[]"))
        ips = [str(ip_literal)]
    except ValueError:
        if resolve_fn is not None:
            ips = list(resolve_fn(host, port))
        else:
            try:
                infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
                ips = list(dict.fromkeys(str(info[4][0]) for info in infos if info and info[4]))
            except socket.gaierror as exc:
                raise PdfDownloadError(
                    f"DNS 解析失败，Fail-Closed 拒绝下载：{host}",
                    error_code="SSRF_DNS_FAILED",
                    attempts=0,
                    retryable=False,
                ) from exc

    if not ips:
        raise PdfDownloadError(
            f"DNS 未返回有效地址，Fail-Closed 拒绝下载：{host}",
            error_code="SSRF_DNS_FAILED",
            attempts=0,
            retryable=False,
        )

    eff_hosts = allowed_hosts if allowed_hosts is not None else _parse_csv_list(os.getenv("PDF_DOWNLOAD_ALLOWED_HOSTS"))
    eff_cidrs = allowed_cidrs if allowed_cidrs is not None else _parse_csv_list(os.getenv("PDF_DOWNLOAD_ALLOWED_CIDRS"))
    whitelist_active = bool(eff_hosts or eff_cidrs)

    verified_ips: list[str] = []
    for raw_ip in ips:
        try:
            ip_obj = ipaddress.ip_address(raw_ip.strip("[]"))
        except ValueError as exc:
            raise PdfDownloadError(
                f"解析到非法 IP 地址：{raw_ip}",
                error_code="SSRF_BLOCKED",
                attempts=0,
                retryable=False,
            ) from exc
        # Hard blacklist CANNOT be overridden by any whitelist!
        if _is_hard_blocked_ip(ip_obj):
            raise PdfDownloadError(
                f"SSRF 硬黑名单拦截：目标 {host} 解析到受禁地址 {ip_obj}",
                error_code="SSRF_BLOCKED",
                attempts=0,
                retryable=False,
            )
        if whitelist_active:
            host_ok = _host_matches_whitelist(host, eff_hosts)
            cidr_ok = _ip_matches_cidrs(ip_obj, eff_cidrs)
            if not (host_ok or cidr_ok):
                raise PdfDownloadError(
                    f"SSRF 白名单拦截：目标 {host} ({ip_obj}) 不在允许列表内",
                    error_code="SSRF_NOT_WHITELISTED",
                    attempts=0,
                    retryable=False,
                )
        verified_ips.append(str(ip_obj))

    return scheme, host, port, verified_ips[0]


def _build_pinned_request_url(original_url: str, pinned_ip: str, port: int, scheme: str) -> tuple[str, str]:
    """Rewrite URL netloc to pinned IP while returning the exact Host header for HTTP/TLS SNI."""
    parsed = urlparse(original_url)
    host = parsed.hostname or ""
    default_port = 443 if scheme == "https" else 80
    host_header = host if port == default_port else f"{host}:{port}"
    ip_host = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
    pinned_netloc = f"{ip_host}:{port}" if port != default_port else ip_host
    pinned_url = urlunparse((scheme, pinned_netloc, parsed.path or "/", parsed.params, parsed.query, ""))
    return pinned_url, host_header

_SENSITIVE_QUERY_KEYS = {
    "token",
    "sig",
    "signature",
    "key",
    "secret",
    "auth",
    "access_key",
    "password",
    "pwd",
    "ak",
    "sk",
    "x-amz-signature",
    "x-amz-credential",
    "x-amz-security-token",
}
_RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}
_NON_PDF_CONTENT_PREFIXES = ("text/html", "application/json", "text/plain", "application/xml", "text/xml")
_SAFE_SEGMENT_RE = re.compile(r"[^A-Za-z0-9._-]+")


class PdfDownloadError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        error_code: str,
        attempts: int = 1,
        http_status: int | None = None,
        attempt_errors: list[str] | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.attempts = attempts
        self.http_status = http_status
        self.attempt_errors = list(attempt_errors or [])
        self.retryable = retryable


@dataclass(frozen=True)
class PdfValidationResult:
    file_size: int
    sha256: str
    page_count: int
    pdf_version: str


@dataclass(frozen=True)
class DownloadResult:
    url: str
    final_url: str
    saved_path: Path
    attempts: int
    http_status: int
    content_type: str
    file_size: int
    sha256: str
    page_count: int
    pdf_version: str
    elapsed_ms: int
    attempt_errors: list[str] = field(default_factory=list)


def redact_url(url: str) -> str:
    """Strip credentials and sensitive query tokens from URLs for safe logs/API responses."""
    raw = (url or "").strip()
    if not raw:
        return ""
    try:
        parsed = urlparse(raw)
    except Exception:
        return raw[:200]
    netloc = parsed.netloc
    if "@" in netloc:
        userinfo, hostpart = netloc.rsplit("@", 1)
        if ":" in userinfo:
            user, _pwd = userinfo.split(":", 1)
            netloc = f"{user}:***@{hostpart}"
        else:
            netloc = f"***@{hostpart}"
    query = parsed.query
    if query:
        redacted_pairs: list[tuple[str, str]] = []
        for k, v in parse_qsl(query, keep_blank_values=True):
            if k.strip().lower() in _SENSITIVE_QUERY_KEYS:
                redacted_pairs.append((k, "***"))
            else:
                redacted_pairs.append((k, v))
        query = urlencode(redacted_pairs)
    return urlunparse((parsed.scheme, netloc, parsed.path, parsed.params, query, ""))


def validate_http_url(url: str) -> str:
    cleaned = (url or "").strip()
    if not cleaned:
        raise PdfDownloadError(
            "EDOR_URL 为空",
            error_code="EMPTY_URL",
            attempts=0,
            retryable=False,
        )
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise PdfDownloadError(
            f"EDOR_URL 协议或域名无效：{redact_url(cleaned)}",
            error_code="INVALID_URL",
            attempts=0,
            retryable=False,
        )
    return cleaned


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_pdf_file(
    path: Path,
    *,
    label: str = "PDF",
    max_size_bytes: int = 0,
) -> PdfValidationResult:
    if not path.is_file():
        raise ValueError(f"{label}校验失败：文件不存在（{path}）")
    size = path.stat().st_size
    if size <= 0:
        raise ValueError(f"{label}校验失败：文件为空（0 字节）")
    if max_size_bytes > 0 and size > max_size_bytes:
        raise ValueError(
            f"{label}校验失败：文件体积 {size} 字节超过上限 {max_size_bytes} 字节"
        )
    with path.open("rb") as handle:
        head = handle.read(1024)
    if b"%PDF" not in head:
        raise ValueError(f"{label}校验失败：文件头不包含 %PDF 标识")
    try:
        doc = pymupdf.open(str(path))
    except Exception as exc:
        raise ValueError(f"{label}校验失败：PDF 结构损坏无法打开（{type(exc).__name__}）") from exc
    try:
        if doc.is_encrypted and not doc.authenticate(""):
            raise ValueError(f"{label}校验失败：PDF 已加密需要密码")
        if doc.page_count < 1:
            raise ValueError(f"{label}校验失败：PDF 页数为 0")
        try:
            doc.load_page(0)
        except Exception as exc:
            raise ValueError(f"{label}校验失败：首页加载失败（{type(exc).__name__}）") from exc
        version = str((doc.metadata or {}).get("format") or "")
        page_count = int(doc.page_count)
    finally:
        doc.close()
    return PdfValidationResult(
        file_size=size,
        sha256=_sha256_file(path),
        page_count=page_count,
        pdf_version=version,
    )


def require_valid_pdf_file(
    path: Path,
    *,
    label: str = "PDF",
    max_size_bytes: int = 0,
) -> PdfValidationResult:
    return validate_pdf_file(path, label=label, max_size_bytes=max_size_bytes)


def _safe_segment(raw: str, *, fallback: str) -> str:
    cleaned = _SAFE_SEGMENT_RE.sub("_", (raw or "").strip()).strip("._")
    if not cleaned or cleaned in {".", ".."}:
        return fallback
    return cleaned[:120]


def build_new_pdf_storage_path(
    base_dir: Path,
    *,
    yyyy: str,
    mm: str,
    dd: str,
    job_id: str,
    policy_no: str,
) -> Path:
    root = Path(base_dir).resolve()
    safe_yyyy = _safe_segment(yyyy, fallback="0000")
    safe_mm = _safe_segment(mm, fallback="00")
    safe_dd = _safe_segment(dd, fallback="00")
    safe_job = _safe_segment(job_id, fallback="job")
    safe_policy = _safe_segment(policy_no, fallback="policy")
    candidate = (root / safe_yyyy / safe_mm / safe_dd / safe_job / f"{safe_policy}.pdf").resolve()
    if not candidate.is_relative_to(root):
        raise ValueError(f"非法的本地存储路径：{candidate}")
    return candidate


def build_qingcloud_pdf_storage_path(
    base_dir: Path,
    *,
    yyyy: str,
    mm: str,
    dd: str,
    object_identity: str,
    policy_no: str,
) -> Path:
    """Build deterministic local cache path for a downloaded QingCloud PDF, named {policy_no}.pdf."""
    root = Path(base_dir).resolve()
    safe_yyyy = _safe_segment(yyyy, fallback="0000")
    safe_mm = _safe_segment(mm, fallback="00")
    safe_dd = _safe_segment(dd, fallback="00")
    safe_id = _safe_segment((object_identity or "")[:12], fallback="obj")
    safe_policy = _safe_segment(policy_no, fallback="policy")
    candidate = (root / safe_yyyy / safe_mm / safe_dd / safe_id / f"{safe_policy}.pdf").resolve()
    if not candidate.is_relative_to(root):
        raise ValueError(f"非法的青云本地缓存路径：{candidate}")
    return candidate


def _is_non_pdf_content_type(content_type: str) -> bool:
    ctype = (content_type or "").split(";", 1)[0].strip().lower()
    return any(ctype.startswith(prefix) for prefix in _NON_PDF_CONTENT_PREFIXES)


def download_pdf_from_url(
    url: str,
    dest_path: Path,
    *,
    timeout_seconds: float = 30.0,
    max_retries: int = 3,
    retry_backoff_seconds: float = 1.0,
    max_size_mb: int = 100,
    verify_ssl: bool = True,
    client: httpx.Client | None = None,
    sleep_fn: Callable[[float], None] | None = None,
    enforce_ssrf: bool = True,
    allowed_hosts: list[str] | None = None,
    allowed_cidrs: list[str] | None = None,
    resolve_fn: Callable[[str, int], list[str]] | None = None,
    max_redirects: int = MAX_REDIRECT_HOPS,
    proxy: str | None = None,
) -> DownloadResult:
    """Download a PDF via HTTP(S) with ADR-02 connection-layer SSRF IP pinning & hop-by-hop redirect validation."""
    validated_url = validate_http_url(url)
    safe_url = redact_url(validated_url)
    if enforce_ssrf and proxy:
        raise PdfDownloadError(
            "SSRF 策略拒绝未经目标 IP 校验的代理绕过通道（Fail-Closed）",
            error_code="SSRF_PROXY_BLOCKED",
            attempts=0,
            retryable=False,
        )
    attempts_limit = max(1, int(max_retries or 1))
    max_size_bytes = max(1, int(max_size_mb or 100)) * 1024 * 1024
    sleeper = sleep_fn or time.sleep
    dest_path = Path(dest_path)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest_path.with_name(f".{dest_path.name}.{os.getpid()}.part")

    attempt_errors: list[str] = []
    last_http_status: int | None = None
    started_all = time.monotonic()

    owns_client = client is None
    active_client = client or httpx.Client(
        timeout=httpx.Timeout(float(timeout_seconds or 30.0)),
        follow_redirects=False,
        verify=verify_ssl,
        trust_env=False,
    )

    try:
        for attempt in range(1, attempts_limit + 1):
            part_path.unlink(missing_ok=True)
            try:
                current_url = validated_url
                hops = 0
                while True:
                    req_url = current_url
                    req_headers: dict[str, str] = {}
                    req_extensions: dict[str, Any] = {}
                    if enforce_ssrf:
                        scheme, orig_host, port, pinned_ip = resolve_and_validate_ssrf_target(
                            current_url,
                            allowed_hosts=allowed_hosts,
                            allowed_cidrs=allowed_cidrs,
                            resolve_fn=resolve_fn,
                        )
                        req_url, host_header = _build_pinned_request_url(current_url, pinned_ip, port, scheme)
                        req_headers["Host"] = host_header
                        if scheme == "https":
                            req_extensions["sni_hostname"] = orig_host.encode("ascii")

                    stream_kwargs: dict[str, Any] = {}
                    if req_headers:
                        stream_kwargs["headers"] = req_headers
                    if req_extensions:
                        stream_kwargs["extensions"] = req_extensions

                    with active_client.stream("GET", req_url, **stream_kwargs) as resp:
                        last_http_status = int(resp.status_code)
                        if last_http_status in _REDIRECT_STATUS_CODES:
                            location = (resp.headers.get("location") or "").strip()
                            if not location:
                                raise PdfDownloadError(
                                    f"重定向缺少 Location 头（HTTP {last_http_status}）",
                                    error_code="INVALID_REDIRECT",
                                    attempts=attempt,
                                    http_status=last_http_status,
                                    retryable=False,
                                )
                            hops += 1
                            if hops > max(0, int(max_redirects)):
                                raise PdfDownloadError(
                                    f"重定向次数超过上限（>{max_redirects} 跳），已阻断",
                                    error_code="TOO_MANY_REDIRECTS",
                                    attempts=attempt,
                                    http_status=last_http_status,
                                    retryable=False,
                                )
                            current_url = validate_http_url(urljoin(current_url, location))
                            continue

                        content_type = str(resp.headers.get("content-type") or "")

                        if last_http_status != 200:
                            retryable = last_http_status in _RETRYABLE_STATUS_CODES
                            msg = f"下载失败（HTTP {last_http_status}）：{safe_url}"
                            attempt_errors.append(f"第{attempt}次: HTTP {last_http_status}")
                            if not retryable or attempt >= attempts_limit:
                                raise PdfDownloadError(
                                    msg,
                                    error_code="HTTP_ERROR",
                                    attempts=attempt,
                                    http_status=last_http_status,
                                    attempt_errors=attempt_errors,
                                    retryable=retryable,
                                )
                            sleeper(max(0.0, float(retry_backoff_seconds)) * (2 ** (attempt - 1)))
                            break

                        content_len_raw = resp.headers.get("content-length")
                        expected_len: int | None = None
                        if content_len_raw and content_len_raw.strip().isdigit():
                            expected_len = int(content_len_raw.strip())
                            if expected_len > max_size_bytes:
                                raise PdfDownloadError(
                                    f"文件大小超限（{expected_len} 字节 > {max_size_bytes} 字节）：{safe_url}",
                                    error_code="FILE_TOO_LARGE",
                                    attempts=attempt,
                                    http_status=last_http_status,
                                    attempt_errors=attempt_errors + [f"第{attempt}次: 文件大小超限"],
                                    retryable=False,
                                )

                        written = 0
                        with part_path.open("wb") as handle:
                            for chunk in resp.iter_bytes(chunk_size=65536):
                                if not chunk:
                                    continue
                                written += len(chunk)
                                if written > max_size_bytes:
                                    raise PdfDownloadError(
                                        f"下载流超过大小上限（>{max_size_bytes} 字节）：{safe_url}",
                                        error_code="FILE_TOO_LARGE",
                                        attempts=attempt,
                                        http_status=last_http_status,
                                        attempt_errors=attempt_errors + [f"第{attempt}次: 流大小超限"],
                                        retryable=False,
                                    )
                                handle.write(chunk)

                        if expected_len is not None and written != expected_len:
                            err_txt = f"第{attempt}次: 传输不完整（预期 {expected_len} 字节，实际 {written} 字节）"
                            attempt_errors.append(err_txt)
                            if attempt >= attempts_limit:
                                raise PdfDownloadError(
                                    f"PDF 下载不完整：{err_txt}",
                                    error_code="TRUNCATED_DOWNLOAD",
                                    attempts=attempt,
                                    http_status=last_http_status,
                                    attempt_errors=attempt_errors,
                                    retryable=True,
                                )
                            sleeper(max(0.0, float(retry_backoff_seconds)) * (2 ** (attempt - 1)))
                            break

                        try:
                            validation = validate_pdf_file(
                                part_path,
                                label="目标文档",
                                max_size_bytes=max_size_bytes,
                            )
                        except ValueError as val_exc:
                            non_pdf_page = _is_non_pdf_content_type(content_type)
                            err_txt = f"第{attempt}次: {val_exc}"
                            attempt_errors.append(err_txt)
                            if non_pdf_page or attempt >= attempts_limit:
                                raise PdfDownloadError(
                                    str(val_exc),
                                    error_code="NON_PDF_RESPONSE" if non_pdf_page else "INVALID_PDF",
                                    attempts=attempt,
                                    http_status=last_http_status,
                                    attempt_errors=attempt_errors,
                                    retryable=not non_pdf_page,
                                ) from val_exc
                            sleeper(max(0.0, float(retry_backoff_seconds)) * (2 ** (attempt - 1)))
                            break

                        os.replace(part_path, dest_path)
                        elapsed_ms = max(0, int((time.monotonic() - started_all) * 1000))
                        return DownloadResult(
                            url=safe_url,
                            final_url=redact_url(current_url),
                            saved_path=dest_path,
                            attempts=attempt,
                            http_status=last_http_status,
                            content_type=content_type,
                            file_size=validation.file_size,
                            sha256=validation.sha256,
                            page_count=validation.page_count,
                            pdf_version=validation.pdf_version,
                            elapsed_ms=elapsed_ms,
                            attempt_errors=attempt_errors,
                        )

            except PdfDownloadError:
                part_path.unlink(missing_ok=True)
                raise
            except (httpx.TimeoutException, httpx.TransportError) as net_exc:
                part_path.unlink(missing_ok=True)
                err_txt = f"第{attempt}次: {type(net_exc).__name__}: {str(net_exc)[:200]}"
                attempt_errors.append(err_txt)
                if attempt >= attempts_limit:
                    raise PdfDownloadError(
                        f"下载目标文档网络异常（已重试 {attempt} 次）：{err_txt}",
                        error_code="NETWORK_ERROR",
                        attempts=attempt,
                        http_status=last_http_status,
                        attempt_errors=attempt_errors,
                        retryable=True,
                    ) from net_exc
                sleeper(max(0.0, float(retry_backoff_seconds)) * (2 ** (attempt - 1)))
    finally:
        part_path.unlink(missing_ok=True)
        if owns_client:
            active_client.close()

    raise PdfDownloadError(
        "下载目标文档失败",
        error_code="DOWNLOAD_FAILED",
        attempts=attempts_limit,
        http_status=last_http_status,
        attempt_errors=attempt_errors,
        retryable=False,
    )

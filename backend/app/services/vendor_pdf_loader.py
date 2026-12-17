"""Read-only local directory loader for print-vendor PDFs ({VENDOR_PDF_DIR}/{policyNo}.pdf).

Replaces the previous Oracle PUBDATA.PUB_EMAIL_SEND.EDOR_URL lookup for print-vendor PDFs
while strictly preserving read-only access to the source directory and handling all
error cases (illegal path / traversal, directory missing/unreadable, file missing,
permission denied, corrupted/invalid PDF) with structured error codes and logging.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
import os
from pathlib import Path
import re

from app.services.pdf_downloader import PdfDownloadError, validate_pdf_file

logger = logging.getLogger(__name__)

# Strict safe filename allowlist for policy numbers (rejects path separators, '..', spaces, NUL, etc.)
_SAFE_POLICY_NO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,179}$")


class VendorPdfError(RuntimeError):
    """Structured error raised when reading or validating a local vendor PDF fails."""

    def __init__(self, code: str, message: str, *, target_path: str = "") -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.target_path = target_path


@dataclass(frozen=True)
class VendorPdfDirStatus:
    ok: bool
    code: str
    directory: str
    message: str = ""


@dataclass(frozen=True)
class VendorPdfLookupResult:
    policy_no: str
    status: str  # "OK" | "NOT_FOUND" | "INVALID_PATH" | "DIR_NOT_FOUND" | "DIR_PERMISSION_DENIED" | "PERMISSION_DENIED" | "CORRUPTED_PDF"
    path: Path | None = None
    file_size: int = 0
    mtime_ns: int = 0
    sha256: str = ""
    page_count: int = 0
    error_message: str = ""


def check_vendor_pdf_dir(vendor_pdf_dir: str) -> VendorPdfDirStatus:
    """Validate that the configured vendor PDF directory exists, is a directory, and is readable."""
    raw = str(vendor_pdf_dir or "").strip()
    if not raw or "\x00" in raw:
        msg = "打印商 PDF 目录（VENDOR_PDF_DIR）未配置或包含非法字符"
        logger.error("vendor_pdf_dir_invalid dir=%r reason=%s", raw, msg)
        return VendorPdfDirStatus(ok=False, code="INVALID_PATH", directory=raw, message=msg)
    root = Path(raw)
    try:
        if not root.exists():
            msg = f"打印商 PDF 本地目录不存在：{raw}"
            logger.warning("vendor_pdf_dir_missing dir=%s", raw)
            return VendorPdfDirStatus(ok=False, code="DIR_NOT_FOUND", directory=raw, message=msg)
        if not root.is_dir():
            msg = f"打印商 PDF 路径不是有效目录：{raw}"
            logger.error("vendor_pdf_dir_not_dir dir=%s", raw)
            return VendorPdfDirStatus(ok=False, code="INVALID_PATH", directory=raw, message=msg)
        # Verify directory listing permission
        with os.scandir(root) as it:
            next(it, None)
    except PermissionError as exc:
        msg = f"打印商 PDF 本地目录读取权限不足：{raw}（{exc}）"
        logger.error("vendor_pdf_dir_permission_denied dir=%s error=%s", raw, exc)
        return VendorPdfDirStatus(ok=False, code="DIR_PERMISSION_DENIED", directory=raw, message=msg)
    except OSError as exc:
        msg = f"打印商 PDF 本地目录不可访问：{raw}（{exc}）"
        logger.error("vendor_pdf_dir_os_error dir=%s error=%s", raw, exc)
        return VendorPdfDirStatus(ok=False, code="DIR_NOT_FOUND", directory=raw, message=msg)
    return VendorPdfDirStatus(ok=True, code="OK", directory=str(root.resolve()), message="")


def resolve_vendor_pdf_path(vendor_pdf_dir: str, policy_no: str) -> Path:
    """Safely resolve `{vendor_pdf_dir}/{policy_no}.pdf` while blocking path traversal and symlink escapes."""
    raw_dir = str(vendor_pdf_dir or "").strip()
    raw_pol = str(policy_no or "").strip()
    if not raw_dir or "\x00" in raw_dir:
        raise VendorPdfError("INVALID_PATH", "打印商 PDF 目录未配置或路径非法")
    if (
        not raw_pol
        or "\x00" in raw_pol
        or "/" in raw_pol
        or "\\" in raw_pol
        or ".." in raw_pol
        or not _SAFE_POLICY_NO_RE.fullmatch(raw_pol)
    ):
        logger.error("vendor_pdf_illegal_policy_no policy_no=%r dir=%s", raw_pol, raw_dir)
        raise VendorPdfError(
            "INVALID_PATH",
            f"保单号包含非法路径字符，已拒绝读取本地文件：{raw_pol!r}",
        )

    root = Path(raw_dir).resolve()
    candidate = root / f"{raw_pol}.pdf"
    try:
        resolved = candidate.resolve()
        resolved.relative_to(root)
    except ValueError as exc:
        logger.error(
            "vendor_pdf_path_escape policy_no=%s dir=%s resolved=%s",
            raw_pol,
            root,
            candidate,
        )
        raise VendorPdfError(
            "INVALID_PATH",
            f"检测到非法路径越界或符号链接逃逸，已拒绝读取：{raw_pol}.pdf",
            target_path=str(candidate),
        ) from exc
    return resolved


def lookup_vendor_local_pdf(
    vendor_pdf_dir: str,
    policy_no: str,
    *,
    max_size_mb: int = 100,
    validate_content: bool = True,
) -> VendorPdfLookupResult:
    """Locate and optionally validate `{vendor_pdf_dir}/{policy_no}.pdf` (strictly read-only)."""
    dir_st = check_vendor_pdf_dir(vendor_pdf_dir)
    if not dir_st.ok:
        return VendorPdfLookupResult(
            policy_no=policy_no,
            status=dir_st.code,
            error_message=dir_st.message,
        )

    try:
        target = resolve_vendor_pdf_path(vendor_pdf_dir, policy_no)
    except VendorPdfError as exc:
        return VendorPdfLookupResult(
            policy_no=policy_no,
            status=exc.code,
            error_message=exc.message,
        )

    try:
        if not target.exists():
            msg = f"打印商本地目录未找到保单 PDF：{target.name}（目录：{dir_st.directory}），保留待配对"
            logger.warning("vendor_pdf_not_found policy_no=%s path=%s", policy_no, target)
            return VendorPdfLookupResult(
                policy_no=policy_no,
                status="NOT_FOUND",
                path=target,
                error_message=msg,
            )
        if not target.is_file():
            msg = f"打印商 PDF 路径不是常规文件：{target}"
            logger.error("vendor_pdf_not_regular_file policy_no=%s path=%s", policy_no, target)
            return VendorPdfLookupResult(
                policy_no=policy_no,
                status="INVALID_PATH",
                path=target,
                error_message=msg,
            )
        st = target.stat()
        # Explicitly verify file readability before handing off
        with target.open("rb") as fh:
            head = fh.read(5)
    except PermissionError as exc:
        msg = f"打印商 PDF 读取权限不足：{target}（{exc}）"
        logger.error("vendor_pdf_permission_denied policy_no=%s path=%s error=%s", policy_no, target, exc)
        return VendorPdfLookupResult(
            policy_no=policy_no,
            status="PERMISSION_DENIED",
            path=target,
            error_message=msg,
        )
    except OSError as exc:
        msg = f"打印商 PDF 读取失败：{target}（{exc}）"
        logger.error("vendor_pdf_os_error policy_no=%s path=%s error=%s", policy_no, target, exc)
        return VendorPdfLookupResult(
            policy_no=policy_no,
            status="CORRUPTED_PDF",
            path=target,
            error_message=msg,
        )

    max_bytes = max(1, int(max_size_mb or 100)) * 1024 * 1024
    if st.st_size <= 0:
        msg = f"打印商 PDF 文件为空（0 字节）：{target.name}"
        logger.error("vendor_pdf_empty policy_no=%s path=%s", policy_no, target)
        return VendorPdfLookupResult(
            policy_no=policy_no,
            status="CORRUPTED_PDF",
            path=target,
            file_size=0,
            mtime_ns=st.st_mtime_ns,
            error_message=msg,
        )
    if st.st_size > max_bytes:
        msg = f"打印商 PDF 超过大小上限（{st.st_size} 字节 > {max_size_mb} MB）：{target.name}"
        logger.error("vendor_pdf_too_large policy_no=%s path=%s size=%s", policy_no, target, st.st_size)
        return VendorPdfLookupResult(
            policy_no=policy_no,
            status="CORRUPTED_PDF",
            path=target,
            file_size=st.st_size,
            mtime_ns=st.st_mtime_ns,
            error_message=msg,
        )
    if not head.startswith(b"%PDF-"):
        msg = f"打印商 PDF 文件头损坏（非有效 %PDF- 格式）：{target.name}"
        logger.error("vendor_pdf_bad_magic policy_no=%s path=%s head=%r", policy_no, target, head)
        return VendorPdfLookupResult(
            policy_no=policy_no,
            status="CORRUPTED_PDF",
            path=target,
            file_size=st.st_size,
            mtime_ns=st.st_mtime_ns,
            error_message=msg,
        )

    if not validate_content:
        return VendorPdfLookupResult(
            policy_no=policy_no,
            status="OK",
            path=target,
            file_size=st.st_size,
            mtime_ns=st.st_mtime_ns,
        )

    try:
        validated = validate_pdf_file(target, label=f"打印商 PDF ({target.name})")
    except (PdfDownloadError, Exception) as exc:
        msg = f"打印商 PDF 文件损坏或无法解析：{target.name}（{exc}）"
        logger.error("vendor_pdf_corrupted policy_no=%s path=%s error=%s", policy_no, target, exc)
        return VendorPdfLookupResult(
            policy_no=policy_no,
            status="CORRUPTED_PDF",
            path=target,
            file_size=st.st_size,
            mtime_ns=st.st_mtime_ns,
            error_message=msg,
        )

    return VendorPdfLookupResult(
        policy_no=policy_no,
        status="OK",
        path=target,
        file_size=validated.file_size,
        mtime_ns=st.st_mtime_ns,
        sha256=validated.sha256,
        page_count=validated.page_count,
    )

"""Read-only local directory loader for print-vendor PDFs under VENDOR_PDF_DIR.

Supports both flat ({VENDOR_PDF_DIR}/{policyNo}.pdf) and nested/dated subdirectory layouts
(e.g. {VENDOR_PDF_DIR}/2026/12/17/{policyNo}.pdf, {VENDOR_PDF_DIR}/12/17/{policyNo}.pdf,
{VENDOR_PDF_DIR}/20261217/{policyNo}.pdf, or arbitrary business subfolders) while strictly
preserving read-only access, blocking path traversal and symlink escapes, preventing
cross-policy substring collisions, and distinguishing directory access errors, recursive
scan errors, policy-number conflicts, missing files, permission errors, and corrupted PDFs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
import os
from pathlib import Path
import re

from app.services.pdf_downloader import PdfDownloadError, validate_pdf_file
from app.services.s3_layout import extract_policy_no_from_filename

logger = logging.getLogger(__name__)

# Strict safe filename allowlist for policy numbers (rejects path separators, '..', spaces, NUL, etc.)
_SAFE_POLICY_NO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,179}$")
_IGNORED_SUBDIRS = {"done", "failed", "work", "tmp", ".git", "__pycache__"}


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
    # Status taxonomy:
    # "OK" | "NOT_FOUND" | "INVALID_PATH" | "DIR_NOT_FOUND" | "DIR_PERMISSION_DENIED"
    # | "SCAN_ERROR" | "MATCH_CONFLICT" | "PERMISSION_DENIED" | "CORRUPTED_PDF"
    status: str
    path: Path | None = None
    file_size: int = 0
    mtime_ns: int = 0
    sha256: str = ""
    page_count: int = 0
    error_message: str = ""


@dataclass
class VendorPdfIndex:
    """Single-pass recursive read-only index of all PDFs under VENDOR_PDF_DIR."""

    root: Path
    directory: str
    scanned_dirs: int = 0
    total_pdf_files: int = 0
    by_exact_stem: dict[str, list[Path]] = field(default_factory=dict)
    by_normalized_policy: dict[str, list[Path]] = field(default_factory=dict)
    unreadable_filenames: list[str] = field(default_factory=list)
    scan_errors: list[tuple[str, str]] = field(default_factory=list)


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


def _validate_policy_no_token(policy_no: str, vendor_pdf_dir: str) -> str:
    raw_pol = str(policy_no or "").strip()
    if (
        not raw_pol
        or "\x00" in raw_pol
        or "/" in raw_pol
        or "\\" in raw_pol
        or ".." in raw_pol
        or not _SAFE_POLICY_NO_RE.fullmatch(raw_pol)
    ):
        logger.error("vendor_pdf_illegal_policy_no policy_no=%r dir=%s", raw_pol, vendor_pdf_dir)
        raise VendorPdfError(
            "INVALID_PATH",
            f"保单号包含非法路径字符，已拒绝读取本地文件：{raw_pol!r}",
        )
    return raw_pol


def resolve_vendor_pdf_path(vendor_pdf_dir: str, policy_no: str) -> Path:
    """Safely resolve `{vendor_pdf_dir}/{policy_no}.pdf` while blocking path traversal and symlink escapes."""
    raw_dir = str(vendor_pdf_dir or "").strip()
    if not raw_dir or "\x00" in raw_dir:
        raise VendorPdfError("INVALID_PATH", "打印商 PDF 目录未配置或路径非法")
    raw_pol = _validate_policy_no_token(policy_no, raw_dir)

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


def scan_vendor_pdf_index(vendor_pdf_dir: str) -> VendorPdfIndex:
    """Recursively scan VENDOR_PDF_DIR once (strictly read-only) and index all PDFs safely."""
    dir_st = check_vendor_pdf_dir(vendor_pdf_dir)
    if not dir_st.ok:
        raise VendorPdfError(dir_st.code, dir_st.message, target_path=dir_st.directory)

    root = Path(dir_st.directory).resolve()
    index = VendorPdfIndex(root=root, directory=str(root))

    def _on_walk_error(exc: OSError) -> None:
        bad_path = str(getattr(exc, "filename", "") or root)
        err_desc = f"{type(exc).__name__}: {exc}"
        index.scan_errors.append((bad_path, err_desc))
        logger.warning("vendor_pdf_walk_error dir=%s error=%s", bad_path, err_desc)

    for cur_dir, dirnames, filenames in os.walk(root, topdown=True, onerror=_on_walk_error, followlinks=False):
        index.scanned_dirs += 1
        # Prune ignored system/archive directories in-place and skip symlink directories
        kept_dirs: list[str] = []
        for dname in dirnames:
            if dname.lower() in _IGNORED_SUBDIRS:
                continue
            dpath = Path(cur_dir) / dname
            if dpath.is_symlink():
                continue
            kept_dirs.append(dname)
        dirnames[:] = sorted(kept_dirs)

        for fname in sorted(filenames):
            if not fname.lower().endswith(".pdf"):
                continue
            fpath = Path(cur_dir) / fname
            try:
                resolved = fpath.resolve()
                resolved.relative_to(root)
            except (OSError, ValueError):
                index.scan_errors.append((str(fpath), "检测到符号链接越界或非法路径，已跳过"))
                continue
            index.total_pdf_files += 1
            stem = fname[:-4].strip()
            if stem:
                index.by_exact_stem.setdefault(stem.lower(), []).append(resolved)
            norm_pol = extract_policy_no_from_filename(fname).strip()
            if norm_pol and _SAFE_POLICY_NO_RE.fullmatch(norm_pol):
                index.by_normalized_policy.setdefault(norm_pol.lower(), []).append(resolved)
            else:
                index.unreadable_filenames.append(str(resolved.relative_to(root)))

    return index


def _dedupe_by_inode(paths: list[Path]) -> list[Path]:
    unique: list[Path] = []
    for cand in paths:
        is_dup = False
        for existing in unique:
            try:
                if os.path.samefile(cand, existing):
                    is_dup = True
                    break
            except OSError:
                if str(cand) == str(existing):
                    is_dup = True
                    break
        if not is_dup:
            unique.append(cand)
    return unique


def _path_matches_target_date(rel_path: Path, target_date: tuple[str, str, str]) -> bool:
    yyyy, mm, dd = target_date
    parent_parts = [p.lower() for p in rel_path.parts[:-1]]
    if not parent_parts:
        return False
    joined = "/".join(parent_parts)
    date_tokens = (
        f"{yyyy}/{mm}/{dd}",
        f"{mm}/{dd}",
        f"{yyyy}-{mm}-{dd}",
        f"{yyyy}{mm}{dd}",
        f"{mm}-{dd}",
        f"{mm}{dd}",
    )
    for tok in date_tokens:
        if joined == tok or joined.endswith(f"/{tok}") or f"/{tok}/" in f"/{joined}/":
            return True
    return False


def _validate_resolved_vendor_file(
    policy_no: str,
    target: Path,
    *,
    max_size_mb: int,
    validate_content: bool,
) -> VendorPdfLookupResult:
    try:
        if not target.exists():
            return VendorPdfLookupResult(
                policy_no=policy_no,
                status="NOT_FOUND",
                path=target,
                error_message=f"打印商本地目录未找到保单 PDF：{target}",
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


def lookup_vendor_local_pdf(
    vendor_pdf_dir: str,
    policy_no: str,
    *,
    max_size_mb: int = 100,
    validate_content: bool = True,
    index: VendorPdfIndex | None = None,
    target_date: tuple[str, str, str] | None = None,
    direct_path: str | Path | None = None,
) -> VendorPdfLookupResult:
    """Locate and optionally validate a vendor PDF under VENDOR_PDF_DIR (strictly read-only).

    Searches flat root and all non-system subdirectories via exact stem match first, then
    normalized policy-number match (never partial substring matching). Distinguishes directory
    access errors, subdirectory scan errors, multi-file match conflicts, missing files,
    permission errors, and corrupted PDFs.
    """
    dir_st = check_vendor_pdf_dir(vendor_pdf_dir)
    if not dir_st.ok:
        return VendorPdfLookupResult(
            policy_no=policy_no,
            status=dir_st.code,
            error_message=dir_st.message,
        )

    try:
        clean_pol = _validate_policy_no_token(policy_no, vendor_pdf_dir)
    except VendorPdfError as exc:
        return VendorPdfLookupResult(
            policy_no=policy_no,
            status=exc.code,
            error_message=exc.message,
        )

    root = Path(dir_st.directory).resolve()

    # When batch_pipeline already received a resolved path from scan stage, validate it safely within root.
    if direct_path:
        try:
            cand = Path(direct_path).resolve()
            cand.relative_to(root)
        except (OSError, ValueError):
            return VendorPdfLookupResult(
                policy_no=clean_pol,
                status="INVALID_PATH",
                error_message=f"打印商 PDF 路径越界，已拒绝读取：{direct_path}",
            )
        if cand.exists():
            return _validate_resolved_vendor_file(
                clean_pol,
                cand,
                max_size_mb=max_size_mb,
                validate_content=validate_content,
            )

    active_index = index
    if active_index is None:
        # Fast path for direct root match when caller did not pre-build a batch index.
        try:
            flat_lower = resolve_vendor_pdf_path(vendor_pdf_dir, clean_pol)
        except VendorPdfError as exc:
            return VendorPdfLookupResult(
                policy_no=clean_pol,
                status=exc.code,
                error_message=exc.message,
            )
        flat_upper = flat_lower.with_name(f"{clean_pol}.PDF")
        flat_hits = [p for p in (flat_lower, flat_upper) if p.exists()]
        flat_hits = _dedupe_by_inode(flat_hits)
        if len(flat_hits) == 1:
            return _validate_resolved_vendor_file(
                clean_pol,
                flat_hits[0],
                max_size_mb=max_size_mb,
                validate_content=validate_content,
            )
        if len(flat_hits) > 1:
            rels = ", ".join(p.name for p in flat_hits)
            return VendorPdfLookupResult(
                policy_no=clean_pol,
                status="MATCH_CONFLICT",
                path=flat_hits[0],
                error_message=f"打印商本地目录存在同名冲突文件（{rels}），为防止跨版本误比对已拒绝执行",
            )
        # Fallback to recursive scan across subdirectories & normalized filenames
        try:
            active_index = scan_vendor_pdf_index(vendor_pdf_dir)
        except VendorPdfError as exc:
            return VendorPdfLookupResult(
                policy_no=clean_pol,
                status=exc.code,
                error_message=exc.message,
            )

    key_lower = clean_pol.lower()
    candidates = _dedupe_by_inode(list(active_index.by_exact_stem.get(key_lower) or []))
    if not candidates:
        candidates = _dedupe_by_inode(list(active_index.by_normalized_policy.get(key_lower) or []))

    if len(candidates) > 1 and target_date is not None:
        date_matched = [
            p for p in candidates if _path_matches_target_date(p.relative_to(active_index.root), target_date)
        ]
        if len(date_matched) == 1:
            candidates = date_matched

    if len(candidates) > 1:
        rel_list = "、".join(str(p.relative_to(active_index.root)) for p in candidates[:5])
        msg = (
            f"打印商本地目录（{active_index.directory}）中保单 {clean_pol} 存在 {len(candidates)} 份同名/同号冲突文件"
            f"（{rel_list}），为防止跨版本误比对已拒绝执行"
        )
        logger.error("vendor_pdf_match_conflict policy_no=%s dir=%s matches=%s", clean_pol, active_index.directory, rel_list)
        return VendorPdfLookupResult(
            policy_no=clean_pol,
            status="MATCH_CONFLICT",
            path=candidates[0],
            error_message=msg,
        )

    if not candidates:
        if active_index.scan_errors:
            sample_errs = "；".join(f"{d} ({e})" for d, e in active_index.scan_errors[:3])
            all_perm = all("PermissionError" in e for _, e in active_index.scan_errors)
            code = "DIR_PERMISSION_DENIED" if all_perm else "SCAN_ERROR"
            msg = (
                f"打印商本地目录（{active_index.directory}）存在 {len(active_index.scan_errors)} 个不可访问子目录"
                f"（{sample_errs}），无法确认保单 {clean_pol} 是否存在，已拒绝误判为文件缺失"
            )
            logger.error("vendor_pdf_scan_error policy_no=%s dir=%s errors=%s", clean_pol, active_index.directory, sample_errs)
            return VendorPdfLookupResult(
                policy_no=clean_pol,
                status=code,
                error_message=msg,
            )
        msg = (
            f"打印商本地目录未找到保单 PDF：{clean_pol}.pdf"
            f"（生效目录：{active_index.directory}，已递归扫描 {active_index.scanned_dirs} 个目录，"
            f"共发现 {active_index.total_pdf_files} 份 PDF），保留待配对"
        )
        logger.warning(
            "vendor_pdf_not_found policy_no=%s dir=%s scanned_dirs=%d total_pdfs=%d",
            clean_pol,
            active_index.directory,
            active_index.scanned_dirs,
            active_index.total_pdf_files,
        )
        return VendorPdfLookupResult(
            policy_no=clean_pol,
            status="NOT_FOUND",
            path=root / f"{clean_pol}.pdf",
            error_message=msg,
        )

    return _validate_resolved_vendor_file(
        clean_pol,
        candidates[0],
        max_size_mb=max_size_mb,
        validate_content=validate_content,
    )

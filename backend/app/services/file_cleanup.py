from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.core.config import Settings

logger = logging.getLogger(__name__)


def _is_safe_child(root: Path, candidate: Path) -> bool:
    if candidate.is_symlink():
        return False
    try:
        resolved_root = root.resolve()
        resolved_candidate = candidate.resolve()
    except OSError:
        return False
    if resolved_candidate == resolved_root:
        return False
    return resolved_candidate.is_relative_to(resolved_root)


def _prune_empty_dirs(root: Path, *, dry_run: bool) -> int:
    if not root.is_dir():
        return 0
    resolved_root = root.resolve()
    removed = 0
    for dirpath, dirnames, filenames in os.walk(root, topdown=False):
        current = Path(dirpath)
        if current.is_symlink():
            continue
        try:
            if current.resolve() == resolved_root:
                continue
            if not current.resolve().is_relative_to(resolved_root):
                continue
        except OSError:
            continue
        if not dirnames and not filenames:
            if not dry_run:
                try:
                    current.rmdir()
                    removed += 1
                except OSError:
                    pass
            else:
                removed += 1
        elif not dry_run:
            # Re-check after children may have been removed in this walk.
            try:
                if not any(current.iterdir()):
                    current.rmdir()
                    removed += 1
            except OSError:
                pass
    return removed


def _dir_latest_mtime(target: Path) -> float:
    latest = target.stat().st_mtime
    for child in target.rglob("*"):
        if child.is_symlink():
            continue
        try:
            mtime = child.stat().st_mtime
            if mtime > latest:
                latest = mtime
        except OSError:
            continue
    return latest


def _delete_tree_safely(root: Path, target: Path, *, dry_run: bool) -> tuple[int, int, int]:
    """Delete files and dirs strictly beneath root; return (files, dirs, freed_bytes)."""
    if not _is_safe_child(root, target) or not target.exists():
        return (0, 0, 0)
    files_deleted = 0
    dirs_deleted = 0
    freed_bytes = 0
    for dirpath, _dirnames, filenames in os.walk(target, topdown=False):
        cur = Path(dirpath)
        if cur.is_symlink() or not _is_safe_child(root, cur):
            continue
        for fname in filenames:
            fpath = cur / fname
            if fpath.is_symlink() or not _is_safe_child(root, fpath):
                continue
            try:
                size = fpath.stat().st_size
                if not dry_run:
                    fpath.unlink()
                files_deleted += 1
                freed_bytes += size
            except OSError:
                logger.warning("cleanup unlink failed: %s", fpath, exc_info=True)
        if not dry_run:
            try:
                cur.rmdir()
                dirs_deleted += 1
            except OSError:
                pass
        else:
            dirs_deleted += 1
    return (files_deleted, dirs_deleted, freed_bytes)


def _clean_directory_files_by_mtime(
    root: Path,
    *,
    cutoff_ts: float,
    dry_run: bool,
    prune_dirs: bool = True,
) -> tuple[int, int, int]:
    if not root.is_dir():
        return (0, 0, 0)
    files_deleted = 0
    freed_bytes = 0
    resolved_root = root.resolve()
    for dirpath, _dirnames, filenames in os.walk(root, topdown=False):
        cur = Path(dirpath)
        if cur.is_symlink():
            continue
        try:
            cur_resolved = cur.resolve()
            if cur_resolved != resolved_root and not cur_resolved.is_relative_to(resolved_root):
                continue
        except OSError:
            continue
        for fname in filenames:
            fpath = cur / fname
            if not _is_safe_child(root, fpath):
                continue
            try:
                st = fpath.stat()
                if st.st_mtime < cutoff_ts:
                    if not dry_run:
                        fpath.unlink()
                    files_deleted += 1
                    freed_bytes += st.st_size
            except OSError:
                logger.warning("cleanup file failed: %s", fpath, exc_info=True)
    dirs_deleted = _prune_empty_dirs(root, dry_run=dry_run) if prune_dirs else 0
    return (files_deleted, dirs_deleted, freed_bytes)


def cleanup_expired_local_files(
    settings: Settings,
    *,
    retention_days: int,
    dry_run: bool = False,
    now: datetime | None = None,
    session: Any | None = None,
    operator: str = "system",
) -> dict[str, Any]:
    """Delete expired local PDF artifacts strictly on disk; database ledger rows remain intact."""
    days = int(retention_days)
    current = now or datetime.now(timezone.utc)
    if days <= 0:
        return {
            "retentionDays": days,
            "skipped": True,
            "dryRun": dry_run,
            "deletedFiles": 0,
            "deletedDirs": 0,
            "freedBytes": 0,
            "cutoffAt": current.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
            "areas": [],
        }

    cutoff_dt = current.astimezone(timezone.utc) - timedelta(days=days)
    cutoff_ts = cutoff_dt.timestamp()
    total_files = 0
    total_dirs = 0
    total_bytes = 0
    areas: list[dict[str, Any]] = []

    blocked_by_hold = 0
    blocked_by_ref = 0
    blocked_by_active = 0

    # 1. 手工/双版本比对原件及热力图目录 (.data/pdf-compare/)
    compare_root = Path(settings.pdf_compare_dir)
    if compare_root.is_dir():
        c_files = 0
        c_dirs = 0
        c_bytes = 0
        for child in list(compare_root.iterdir()):
            if not _is_safe_child(compare_root, child):
                continue
            try:
                if child.is_dir():
                    if _dir_latest_mtime(child) < cutoff_ts:
                        # Track L1 (ADR-06): Four-Gate admission before deleting compare task artifacts
                        if session is not None:
                            from sqlalchemy import select
                            from app.models.pdf_compare import PdfCompareTaskRow
                            from app.models.records import VerificationRecordRow
                            from app.services.lifecycle_governance import is_under_legal_hold

                            task_id = child.name
                            if is_under_legal_hold(session, "pdf_compare_task", task_id):
                                blocked_by_hold += 1
                                continue
                            active_row = session.get(PdfCompareTaskRow, task_id)
                            if active_row is not None and active_row.status in {"QUEUED", "PENDING", "RUNNING"}:
                                blocked_by_active += 1
                                continue
                            ref_rec = session.scalar(
                                select(VerificationRecordRow.id)
                                .where(
                                    VerificationRecordRow.compare_task_id == task_id,
                                    VerificationRecordRow.deleted_at.is_(None),
                                )
                                .limit(1)
                            )
                            if ref_rec is not None:
                                blocked_by_ref += 1
                                continue
                        f, d, b = _delete_tree_safely(compare_root, child, dry_run=dry_run)
                        c_files += f
                        c_dirs += d
                        c_bytes += b
                elif child.is_file() and child.stat().st_mtime < cutoff_ts:
                    size = child.stat().st_size
                    if not dry_run:
                        child.unlink()
                    c_files += 1
                    c_bytes += size
            except OSError:
                logger.warning("cleanup pdf-compare child failed: %s", child, exc_info=True)
        total_files += c_files
        total_dirs += c_dirs
        total_bytes += c_bytes
        areas.append(
            {
                "name": "pdfCompareDir",
                "path": str(compare_root),
                "deletedFiles": c_files,
                "deletedDirs": c_dirs,
                "freedBytes": c_bytes,
            }
        )

    # 2. 注意：严禁清理或修改 settings.old_contract_dir（如 /tmp/pdf），源 PDF 目录由上游管理且只读保留。

    # 3. 批量运行临时工作目录 (batch-tmp/)
    batch_tmp = (
        Path(settings.batch_tmp_dir)
        if settings.batch_tmp_dir
        else Path(settings.pdf_compare_dir).parent / "batch-tmp"
    )
    if batch_tmp.is_dir():
        b_files, b_dirs, b_bytes = _clean_directory_files_by_mtime(
            batch_tmp, cutoff_ts=cutoff_ts, dry_run=dry_run, prune_dirs=True
        )
        total_files += b_files
        total_dirs += b_dirs
        total_bytes += b_bytes
        areas.append(
            {
                "name": "batchTmpDir",
                "path": str(batch_tmp),
                "deletedFiles": b_files,
                "deletedDirs": b_dirs,
                "freedBytes": b_bytes,
            }
        )

    # 4. 从 MySQL pub_email_send / Oracle EDOR_URL 下载落盘的打印商回传 PDF 目录 (.data/new-pdfs/)
    raw_new_dir = getattr(settings, "downloaded_new_pdf_dir", "") or ""
    new_pdf_dir = (
        Path(raw_new_dir)
        if raw_new_dir
        else Path(settings.pdf_compare_dir).parent / "new-pdfs"
    )
    if new_pdf_dir.is_dir():
        n_files, n_dirs, n_bytes = _clean_directory_files_by_mtime(
            new_pdf_dir, cutoff_ts=cutoff_ts, dry_run=dry_run, prune_dirs=True
        )
        total_files += n_files
        total_dirs += n_dirs
        total_bytes += n_bytes
        areas.append(
            {
                "name": "downloadedNewPdfDir",
                "path": str(new_pdf_dir),
                "deletedFiles": n_files,
                "deletedDirs": n_dirs,
                "freedBytes": n_bytes,
            }
        )

    # 5. 从青云对象存储下载缓存的本地 PDF 目录 (.data/qingcloud-pdfs/)；仅清理过期本地文件，严禁删除数据库去重记录
    raw_qc_dir = getattr(settings, "downloaded_qingcloud_pdf_dir", "") or ""
    qc_pdf_dir = (
        Path(raw_qc_dir)
        if raw_qc_dir
        else Path(settings.pdf_compare_dir).parent / "qingcloud-pdfs"
    )
    if qc_pdf_dir.is_dir():
        q_files, q_dirs, q_bytes = _clean_directory_files_by_mtime(
            qc_pdf_dir, cutoff_ts=cutoff_ts, dry_run=dry_run, prune_dirs=True
        )
        total_files += q_files
        total_dirs += q_dirs
        total_bytes += q_bytes
        areas.append(
            {
                "name": "downloadedQingcloudPdfDir",
                "path": str(qc_pdf_dir),
                "deletedFiles": q_files,
                "deletedDirs": q_dirs,
                "freedBytes": q_bytes,
            }
        )

    if session is not None:
        try:
            import secrets
            from app.models.reliability import FileCleanupAuditRow

            session.add(
                FileCleanupAuditRow(
                    id=f"CLN-{secrets.token_hex(6).upper()}",
                    dry_run=bool(dry_run),
                    operator=str(operator or "system")[:200],
                    category="local_files",
                    retention_days=days,
                    candidate_count=total_files + blocked_by_hold + blocked_by_ref + blocked_by_active,
                    deleted_count=0 if dry_run else total_files,
                    blocked_by_hold_count=blocked_by_hold,
                    blocked_by_ref_count=blocked_by_ref,
                    blocked_by_active_count=blocked_by_active,
                    detail_json={"areas": areas, "freedBytes": total_bytes},
                    created_at=current,
                )
            )
            session.flush()
        except Exception:  # noqa: BLE001
            logger.debug("file_cleanup_audits write skipped", exc_info=True)

    return {
        "retentionDays": days,
        "skipped": False,
        "dryRun": dry_run,
        "deletedFiles": total_files,
        "deletedDirs": total_dirs,
        "freedBytes": total_bytes,
        "blockedByHold": blocked_by_hold,
        "blockedByRef": blocked_by_ref,
        "blockedByActive": blocked_by_active,
        "cutoffAt": cutoff_dt.isoformat().replace("+00:00", "Z"),
        "areas": areas,
    }

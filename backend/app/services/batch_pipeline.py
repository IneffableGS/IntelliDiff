from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import threading
import time
import traceback
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.batch import (
    BatchJobFindingRow,
    BatchJobItemRow,
    BatchJobRow,
    QingcloudPdfDownloadRow,
)
from app.models.pdf_compare import PdfCompareTaskRow
from app.services.batch_audit import (
    add_event,
    apply_finding_counts,
    refresh_job_counts,
    transition_item_status,
    write_findings,
)
from app.services.batch_report import build_single_policy_result_payload
from app.services.batch_verify import build_verification_payload_from_files
from app.services.evidence_crop import crop_record_evidence
from app.services.ignore_rules import get_active_ignore_rules
from app.services.pdf_downloader import (
    PdfDownloadError,
    build_new_pdf_storage_path,
    build_qingcloud_pdf_storage_path,
    download_pdf_from_url,
    redact_url,
    require_valid_pdf_file,
    validate_pdf_file,
)
from app.services.records import create_record, normalize_create, update_record_evidence
from app.services.s3_client import S3Storage, is_s3_connectivity_error
from app.services.s3_layout import (
    ARCHIVE_NEW_PDF,
    ARCHIVE_OLD_PDF,
    PolicyBundle,
    build_verify_result_prefix,
)

logger = logging.getLogger(__name__)
_SQLITE_WRITE_LOCK = threading.RLock()


def _is_sqlite(session: Session) -> bool:
    try:
        bind = session.get_bind()
        return bind is not None and bind.dialect.name == "sqlite"
    except Exception:
        return False


@contextmanager
def _sqlite_write_guard(session: Session) -> Iterator[None]:
    """Serialize SQLite write transactions across batch worker threads to prevent DEFERRED->WRITE deadlocks."""
    if _is_sqlite(session):
        with _SQLITE_WRITE_LOCK:
            yield
    else:
        yield


def _commit_with_retry(session: Session, *, max_attempts: int = 6) -> None:
    delay = 0.05
    for attempt in range(max_attempts):
        try:
            with _sqlite_write_guard(session):
                session.commit()
            return
        except OperationalError as exc:
            msg = str(exc).lower()
            is_retryable_lock = (
                "locked" in msg
                or "busy" in msg
                or "deadlock" in msg
                or "lock wait timeout" in msg
                or "(1205," in msg
                or "(1213," in msg
            )
            if is_retryable_lock and attempt + 1 < max_attempts:
                time.sleep(delay)
                delay = min(0.8, delay * 2)
                continue
            raise


def _job_status_fresh(session: Session, job_id: str) -> str:
    """Bypass SQLAlchemy identity-map cache to read committed job status (e.g. CANCELLING)."""
    session.expire_all()
    status = session.scalar(select(BatchJobRow.status).where(BatchJobRow.id == job_id))
    return str(status or "")


def _compute_bundle_fingerprint(
    storage: S3Storage,
    bundle: PolicyBundle,
    local_old_sha256: str,
) -> str:
    new_kind = str(getattr(bundle, "new_source_kind", "S3") or "S3")
    qc_obj_id = str(getattr(bundle, "qingcloud_object_identity", "") or "")
    if new_kind == "MYSQL_URL" and qc_obj_id:
        old_sig = f"QC:{qc_obj_id}"
        new_sig = f"MYSQL:{bundle.policy_no}:{getattr(bundle, 'new_pdf_url', '')}"
        return hashlib.sha256(f"{old_sig}||{new_sig}".encode("utf-8")).hexdigest()

    old_is_s3 = getattr(bundle, "old_source_kind", "LOCAL") == "S3"
    if old_is_s3:
        old_fp = getattr(bundle, "old_fingerprint", "") or qc_obj_id or (
            storage.object_fingerprint(bundle.old_pdf_key)
            if hasattr(storage, "object_fingerprint")
            else ""
        )
        old_sig = f"S3:{bundle.old_pdf_key}:{old_fp}"
    else:
        old_sig = f"LOCAL:{bundle.old_pdf_key}:{local_old_sha256}"
    if new_kind == "ORACLE_URL":
        new_sig = f"ORACLE:{bundle.policy_no}:{getattr(bundle, 'new_pdf_url', '')}"
    elif new_kind == "MYSQL_URL":
        new_sig = f"MYSQL:{bundle.policy_no}:{getattr(bundle, 'new_pdf_url', '')}"
    else:
        new_fp = (
            storage.object_fingerprint(bundle.new_pdf_key)
            if hasattr(storage, "object_fingerprint")
            else ""
        )
        new_sig = f"S3:{bundle.new_pdf_key}:{new_fp}"
    return hashlib.sha256(f"{old_sig}||{new_sig}".encode("utf-8")).hexdigest()


def _upsert_qingcloud_download_record(
    session: Session,
    *,
    job_id: str,
    bundle: PolicyBundle,
    local_path: Path,
    sha256: str,
    page_count: int,
    file_size: int,
) -> None:
    obj_id = str(getattr(bundle, "qingcloud_object_identity", "") or "").strip()
    if not obj_id:
        return
    now = _now()
    s3_key = (
        bundle.new_pdf_key
        if str(getattr(bundle, "new_source_kind", "") or "") == "S3"
        else bundle.old_pdf_key
    )
    key_hash = hashlib.sha256((s3_key or "").encode("utf-8")).hexdigest()
    scan_date = f"{bundle.yyyy}-{bundle.mm}-{bundle.dd}"
    file_name = Path(s3_key).name or f"{bundle.policy_no}.pdf"
    bucket = str(getattr(bundle, "qingcloud_bucket", "") or "")
    etag = str(getattr(bundle, "qingcloud_etag", "") or "")
    last_mod = str(getattr(bundle, "qingcloud_last_modified", "") or "")
    size_val = int(getattr(bundle, "qingcloud_file_size", 0) or file_size or 0)

    def _apply() -> None:
        existing = session.scalar(
            select(QingcloudPdfDownloadRow).where(
                QingcloudPdfDownloadRow.object_identity == obj_id
            )
        )
        if existing is not None:
            existing.local_path = str(local_path)
            existing.sha256 = sha256 or existing.sha256
            existing.page_count = int(page_count or existing.page_count or 0)
            existing.file_size = size_val or existing.file_size
            existing.status = "DOWNLOADED"
            existing.last_job_id = job_id
            existing.error_message = ""
            existing.downloaded_at = existing.downloaded_at or now
            existing.updated_at = now
        else:
            session.add(
                QingcloudPdfDownloadRow(
                    id=f"QD-{secrets.token_hex(4)}",
                    object_identity=obj_id,
                    bucket=bucket[:128],
                    object_key=s3_key[:1024],
                    object_key_hash=key_hash,
                    etag=etag[:128],
                    file_size=size_val,
                    last_modified=last_mod[:64],
                    file_name=file_name[:255],
                    policy_no=bundle.policy_no[:200],
                    scan_date=scan_date[:10],
                    local_path=str(local_path)[:1024],
                    sha256=sha256[:64],
                    page_count=int(page_count or 0),
                    status="DOWNLOADED",
                    first_job_id=job_id,
                    last_job_id=job_id,
                    error_message="",
                    created_at=now,
                    updated_at=now,
                    downloaded_at=now,
                )
            )
        _commit_with_retry(session)

    try:
        with _sqlite_write_guard(session):
            _apply()
    except IntegrityError:
        session.rollback()
        with _sqlite_write_guard(session):
            _apply()


def _download_s3_with_retry(
    storage: S3Storage,
    key: str,
    dest: Path,
    *,
    max_attempts: int = 3,
    backoff_seconds: float = 0.5,
    doc_label: str = "目标文档",
) -> None:
    attempts = max(1, int(max_attempts))
    for attempt in range(1, attempts + 1):
        try:
            storage.download(key, dest)
            return
        except FileNotFoundError:
            raise
        except Exception as exc:  # noqa: BLE001
            if attempt >= attempts:
                raise RuntimeError(f"从青云对象存储拉取{doc_label}失败（已重试 {attempt} 次）：{exc}") from exc
            time.sleep(max(0.0, backoff_seconds) * (2 ** (attempt - 1)))


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _sha256_file(path: Path) -> str:
    if not path.is_file():
        return ""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _tmp_root(settings: Settings) -> Path:
    if settings.batch_tmp_dir:
        return Path(settings.batch_tmp_dir)
    return Path(".data") / "batch-tmp"


_SAFE_PROGRESS_TOKEN_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def batch_item_progress_path(settings: Settings, job_id: str, item_id: str) -> Path:
    safe_job = _SAFE_PROGRESS_TOKEN_RE.sub("_", str(job_id or "job"))[:64]
    safe_item = _SAFE_PROGRESS_TOKEN_RE.sub("_", str(item_id or "item"))[:64]
    return _tmp_root(settings) / "progress" / f"{safe_job}_{safe_item}.json"


def _safe_rss_mb() -> float:
    try:
        from app.services.pdf_compare_store import _current_rss_mb

        return round(float(_current_rss_mb()), 1)
    except Exception:
        return 0.0


def write_batch_item_progress(
    progress_path: Path | None,
    *,
    stage: str,
    message: str,
    percent: int,
    old_page_count: int = 0,
    new_page_count: int = 0,
    elapsed_sec: float | None = None,
    rss_mb: float | None = None,
    progress_seq: int | None = None,
    completed_pages: int | None = None,
    ocr_pages_total: int | None = None,
    proc_metrics: dict[str, Any] | None = None,
    resource_wait_seconds: float | None = None,
    download_ms: float | None = None,
) -> None:
    if progress_path is None:
        return
    try:
        progress_path.parent.mkdir(parents=True, exist_ok=True)
        payload: dict[str, Any] = {
            "stage": str(stage or ""),
            "message": str(message or "")[:240],
            "percent": int(percent),
            "oldPageCount": max(0, int(old_page_count or 0)),
            "newPageCount": max(0, int(new_page_count or 0)),
            "oldPages": max(0, int(old_page_count or 0)),
            "newPages": max(0, int(new_page_count or 0)),
            "updatedAt": _now().isoformat(),
            "pid": os.getpid(),
        }
        if elapsed_sec is not None:
            payload["elapsedSec"] = round(max(0.0, float(elapsed_sec)), 2)
        if rss_mb is not None:
            payload["rssMb"] = round(max(0.0, float(rss_mb)), 1)
        if progress_seq is not None:
            payload["progressSeq"] = max(0, int(progress_seq))
        if completed_pages is not None:
            payload["completedPages"] = max(0, int(completed_pages))
        if ocr_pages_total is not None:
            payload["ocrPagesTotal"] = max(0, int(ocr_pages_total))
        if isinstance(proc_metrics, dict) and proc_metrics:
            payload["procMetrics"] = proc_metrics
        if resource_wait_seconds is not None:
            payload["resourceWaitSeconds"] = round(max(0.0, float(resource_wait_seconds)), 2)
        if download_ms is not None:
            payload["downloadMs"] = round(max(0.0, float(download_ms)), 1)
        tmp_path = progress_path.with_name(f".{progress_path.name}.{os.getpid()}.tmp")
        tmp_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp_path, progress_path)
    except Exception:
        pass


def read_batch_item_progress(progress_path: Path | None) -> dict[str, Any] | None:
    if progress_path is None or not progress_path.is_file():
        return None
    try:
        raw = json.loads(progress_path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else None
    except Exception:
        return None


def cleanup_batch_item_progress(progress_path: Path | None) -> None:
    if progress_path is None:
        return
    try:
        progress_path.unlink(missing_ok=True)
    except Exception:
        pass


def _probe_pdf_page_count(path: Path) -> int:
    try:
        import pymupdf

        if not path.is_file():
            return 0
        doc = pymupdf.open(str(path))
        try:
            return max(0, int(doc.page_count))
        finally:
            doc.close()
    except Exception:
        return 0


def _persist_compare_task(
    session: Session,
    *,
    compare_result: dict,
    old_name: str,
    new_name: str,
    old_size: int,
    new_size: int,
    old_path: str,
    new_path: str,
    old_sha256: str,
    new_sha256: str,
) -> PdfCompareTaskRow:
    task_id = str(compare_result["id"])
    now = _now()
    row = PdfCompareTaskRow(
        id=task_id,
        created_at=now,
        updated_at=now,
        finished_at=now,
        status=str(compare_result.get("status") or "succeeded"),
        verdict=str(compare_result.get("verdict") or "无法判定"),
        old_file_name=(old_name or ARCHIVE_OLD_PDF)[:300],
        new_file_name=(new_name or ARCHIVE_NEW_PDF)[:300],
        old_size=old_size,
        new_size=new_size,
        old_sha256=old_sha256,
        new_sha256=new_sha256,
        old_path=old_path[:1024],
        new_path=new_path[:1024],
        error_message="",
        result_json=compare_result,
        reviews_json={},
    )
    session.add(row)
    session.flush()
    return row


def process_policy_bundle(
    *,
    storage: S3Storage,
    settings: Settings,
    session: Session,
    job_id: str,
    item_id: str,
    bundle: PolicyBundle,
    progress_path: Path | None = None,
    parent_lease_id: str = "",
    lease_file_path: str = "",
) -> str:
    """Process one ready policy bundle. Returns SUCCESS, FAILED, or SKIPPED."""
    t_item_start = time.monotonic()
    observed_old_pages = 0
    observed_new_pages = 0
    observed_ocr_pages_total = 0
    progress_seq = 0
    download_elapsed_ms: float | None = None
    resource_wait_elapsed_sec: float = 0.0

    def _emit_progress(
        stage: str,
        message: str,
        percent: int,
        *,
        include_rss: bool = False,
        resource_wait_sec: float | None = None,
    ) -> None:
        nonlocal progress_seq, resource_wait_elapsed_sec, observed_ocr_pages_total
        progress_seq += 1
        if resource_wait_sec is not None and resource_wait_sec > resource_wait_elapsed_sec:
            resource_wait_elapsed_sec = float(resource_wait_sec)
        proc_metrics = None
        rss_val = None
        if include_rss:
            try:
                from app.services.execution_governance import collect_process_metrics

                proc_metrics = collect_process_metrics()
                rss_val = float(proc_metrics.get("rssMb") or 0.0) or _safe_rss_mb()
            except Exception:
                rss_val = _safe_rss_mb()
        from app.services.execution_governance import parse_ocr_progress_counts

        ocr_done, ocr_total = parse_ocr_progress_counts(stage, message)
        if ocr_total > observed_ocr_pages_total:
            observed_ocr_pages_total = ocr_total
        write_batch_item_progress(
            progress_path,
            stage=stage,
            message=message,
            percent=percent,
            old_page_count=observed_old_pages,
            new_page_count=observed_new_pages,
            elapsed_sec=time.monotonic() - t_item_start,
            rss_mb=rss_val,
            progress_seq=progress_seq,
            completed_pages=ocr_done if ocr_total > 0 else None,
            ocr_pages_total=observed_ocr_pages_total if observed_ocr_pages_total > 0 else None,
            proc_metrics=proc_metrics,
            resource_wait_seconds=resource_wait_elapsed_sec if resource_wait_elapsed_sec > 0 else None,
            download_ms=download_elapsed_ms,
        )

    _emit_progress("init", "准备开始单份合同比对...", 1)
    with _sqlite_write_guard(session):
        item = session.get(BatchJobItemRow, item_id)
        if item is None:
            raise ValueError(f"missing batch item {item_id}")

        live_status = _job_status_fresh(session, job_id)
        item = session.get(BatchJobItemRow, item_id)
        assert item is not None
        if live_status in {"CANCELLING", "CANCELLED"}:
            transition_item_status(item, "SKIPPED")
            item.skip_reason = "CANCELLED"
            item.pairing_state = "PAIRED"
            item.error_message = "任务已取消，该合同未开始"
            item.finished_at = _now()
            item.updated_at = item.finished_at
            add_event(
                session,
                job_id,
                "item",
                f"{bundle.policy_no} 因取消未执行",
                item_id=item_id,
                level="warning",
            )
            refresh_job_counts(session, job_id)
            _commit_with_retry(session)
            return "SKIPPED"

        old_source_kind = str(getattr(bundle, "old_source_kind", "LOCAL") or "LOCAL")
        old_is_s3 = old_source_kind == "S3"
        old_is_local_vendor = old_source_kind == "LOCAL_VENDOR"
        new_source_kind = str(getattr(bundle, "new_source_kind", "S3") or "S3")
        new_is_url = new_source_kind in {"ORACLE_URL", "MYSQL_URL"}
        new_is_local_vendor = new_source_kind == "LOCAL_VENDOR"
        new_is_s3 = new_source_kind == "S3"
        qc_obj_id = str(getattr(bundle, "qingcloud_object_identity", "") or "").strip()
        old_source = Path(bundle.old_pdf_key)
        transition_item_status(item, "RUNNING")
        item.started_at = _now()
        item.updated_at = item.started_at
        item.xml_key = ""
        item.old_source_kind = old_source_kind
        item.new_source_kind = new_source_kind
        item.new_pdf_url = bundle.new_pdf_url[:2048] if new_is_url else ""
        item.oracle_match_count = int(getattr(bundle, "oracle_match_count", 0) or 0)
        item.pairing_state = "PAIRED"
        item.old_pdf_key = bundle.old_pdf_key
        item.new_pdf_key = bundle.new_pdf_key
        if qc_obj_id:
            item.qingcloud_object_identity = qc_obj_id
        # Remove any prior findings if this item is being resumed/re-run.
        session.execute(delete(BatchJobFindingRow).where(BatchJobFindingRow.item_id == item_id))
        add_event(session, job_id, "item", f"{bundle.policy_no} 开始比对", item_id=item_id)
        refresh_job_counts(session, job_id)
        _commit_with_retry(session)

    yyyy, mm, dd = bundle.date_parts
    result_prefix = build_verify_result_prefix(settings.s3_prefix, yyyy, mm, dd, bundle.policy_no)
    work_dir = _tmp_root(settings) / item_id
    work_dir.mkdir(parents=True, exist_ok=True)

    try:
        old_path = work_dir / ARCHIVE_OLD_PDF
        new_path = work_dir / ARCHIVE_NEW_PDF
        # 只读下载/拷贝源 PDF 到临时计算目录，绝不移动或删除 Linux 与青云对象存储原路径下的 PDF
        qc_reused = False
        qc_saved_path: Path | None = None
        if old_is_s3:
            cached_candidate_str = str(getattr(bundle, "qingcloud_local_path", "") or "").strip()
            if qc_obj_id and cached_candidate_str:
                cached_candidate = Path(cached_candidate_str)
                if cached_candidate.is_file():
                    try:
                        cached_val = validate_pdf_file(cached_candidate, label="基准文档")
                        cached_sha = session.scalar(select(QingcloudPdfDownloadRow.sha256).where(
                            QingcloudPdfDownloadRow.object_identity == qc_obj_id
                        ))
                        if cached_val.sha256 != cached_sha:
                            raise ValueError("青云 PDF 缓存校验和不匹配")
                        shutil.copyfile(cached_candidate, old_path)
                        qc_reused = True
                        qc_saved_path = cached_candidate
                        observed_old_pages = max(observed_old_pages, int(cached_val.page_count or 0))
                        _upsert_qingcloud_download_record(
                            session,
                            job_id=job_id,
                            bundle=bundle,
                            local_path=cached_candidate,
                            sha256=cached_val.sha256,
                            page_count=cached_val.page_count,
                            file_size=cached_val.file_size,
                        )
                        with _sqlite_write_guard(session):
                            item = session.get(BatchJobItemRow, item_id)
                            if item is not None:
                                item.qingcloud_object_identity = qc_obj_id
                                item.qingcloud_local_path = str(cached_candidate)
                                item.qingcloud_reused = 1
                                item.updated_at = _now()
                            add_event(
                                session,
                                job_id,
                                "download",
                                f"{bundle.policy_no} 复用青云本地缓存基准文档（0 次 S3 下载，{cached_val.page_count} 页）",
                                item_id=item_id,
                            )
                            _commit_with_retry(session)
                    except (OSError, PdfDownloadError, ValueError):
                        logger.warning("invalid QingCloud PDF cache item=%s, downloading again", item_id)
                        qc_reused = False
                        qc_saved_path = None

            if not qc_reused:
                _download_s3_with_retry(storage, bundle.old_pdf_key, old_path)
                if qc_obj_id:
                    old_val = require_valid_pdf_file(old_path, label="基准文档")
                    observed_old_pages = max(observed_old_pages, int(old_val.page_count or 0))
                    qc_dest = build_qingcloud_pdf_storage_path(
                        Path(settings.downloaded_qingcloud_pdf_dir),
                        yyyy=yyyy,
                        mm=mm,
                        dd=dd,
                        object_identity=qc_obj_id,
                        policy_no=bundle.policy_no,
                    )
                    qc_dest.parent.mkdir(parents=True, exist_ok=True)
                    part_qc = qc_dest.with_name(f".{qc_dest.name}.{os.getpid()}.part")
                    try:
                        shutil.copyfile(old_path, part_qc)
                        os.replace(part_qc, qc_dest)
                    finally:
                        part_qc.unlink(missing_ok=True)
                    qc_saved_path = qc_dest
                    _upsert_qingcloud_download_record(
                        session,
                        job_id=job_id,
                        bundle=bundle,
                        local_path=qc_dest,
                        sha256=old_val.sha256,
                        page_count=old_val.page_count,
                        file_size=old_val.file_size,
                    )
                    with _sqlite_write_guard(session):
                        item = session.get(BatchJobItemRow, item_id)
                        if item is not None:
                            item.qingcloud_object_identity = qc_obj_id
                            item.qingcloud_local_path = str(qc_dest)
                            item.qingcloud_reused = 0
                            item.updated_at = _now()
                        add_event(
                            session,
                            job_id,
                            "download",
                            f"{bundle.policy_no} 已从青云获取并缓存基准文档（{old_val.page_count} 页，{old_val.file_size} 字节）",
                            item_id=item_id,
                        )
                        _commit_with_retry(session)
        elif old_is_local_vendor:
            from app.services.vendor_pdf_loader import VendorPdfError, lookup_vendor_local_pdf

            vendor_res = lookup_vendor_local_pdf(
                settings.vendor_pdf_dir,
                bundle.policy_no,
                max_size_mb=int(getattr(settings, "pdf_download_max_size_mb", 100)),
                validate_content=True,
                target_date=(bundle.yyyy, bundle.mm, bundle.dd),
                direct_path=bundle.old_pdf_key or None,
            )
            if vendor_res.status != "OK" or vendor_res.path is None:
                with _sqlite_write_guard(session):
                    add_event(
                        session,
                        job_id,
                        "vendor_local",
                        f"{bundle.policy_no} 服务器基准文档读取/校验失败（{vendor_res.status}）",
                        item_id=item_id,
                        level="error",
                        detail=f"File: {bundle.policy_no}.pdf\nCode: {vendor_res.status}",
                    )
                    _commit_with_retry(session)
                raise VendorPdfError(vendor_res.status, vendor_res.error_message, target_path=str(vendor_res.path or ""))

            shutil.copyfile(vendor_res.path, old_path)
            observed_old_pages = max(observed_old_pages, int(vendor_res.page_count or 0))
            with _sqlite_write_guard(session):
                item = session.get(BatchJobItemRow, item_id)
                if item is not None:
                    item.old_pdf_key = str(vendor_res.path)
                    item.old_pdf_name = vendor_res.path.name
                    item.updated_at = _now()
                add_event(
                    session,
                    job_id,
                    "vendor_local",
                    f"{bundle.policy_no} 已从服务器读取并校验基准文档（{vendor_res.page_count} 页，{vendor_res.file_size} 字节）",
                    item_id=item_id,
                    detail=f"SHA256: {vendor_res.sha256}",
                )
                _commit_with_retry(session)
        else:
            if not old_source.is_file():
                raise FileNotFoundError(f"本地基准文档不存在：{old_source.name}")
            shutil.copyfile(old_source, old_path)

        if new_is_local_vendor:
            if not qc_obj_id:
                old_val = require_valid_pdf_file(old_path, label="基准文档")
                observed_old_pages = max(observed_old_pages, int(old_val.page_count or 0))
                with _sqlite_write_guard(session):
                    add_event(
                        session,
                        job_id,
                        "download",
                        f"{bundle.policy_no} 已从青云获取基准文档（{old_val.page_count} 页，{old_val.file_size} 字节）",
                        item_id=item_id,
                    )
                    _commit_with_retry(session)

            from app.services.vendor_pdf_loader import VendorPdfError, lookup_vendor_local_pdf

            # [DISABLED - 2026-12-16] 原打印商 PDF 通过 Oracle EDOR_URL HTTP 下载的逻辑已停用（见下方 new_is_url 分支），
            # 现直接从配置的本地目录 VENDOR_PDF_DIR 读取 {保单号}.pdf（严格只读，拷贝至临时目录执行比对）。
            # dl_res = download_pdf_from_url(bundle.new_pdf_url, saved_new_path, ...)
            vendor_res = lookup_vendor_local_pdf(
                settings.vendor_pdf_dir,
                bundle.policy_no,
                max_size_mb=int(getattr(settings, "pdf_download_max_size_mb", 100)),
                validate_content=True,
                target_date=(bundle.yyyy, bundle.mm, bundle.dd),
                direct_path=bundle.new_pdf_key or None,
            )
            if vendor_res.status != "OK" or vendor_res.path is None:
                with _sqlite_write_guard(session):
                    add_event(
                        session,
                        job_id,
                        "vendor_local",
                        f"{bundle.policy_no} 打印商本地 PDF 读取/校验失败（{vendor_res.status}）：{vendor_res.error_message[:220]}",
                        item_id=item_id,
                        level="error",
                        detail=f"Dir: {settings.vendor_pdf_dir}\nFile: {bundle.policy_no}.pdf\nCode: {vendor_res.status}",
                    )
                    _commit_with_retry(session)
                raise VendorPdfError(vendor_res.status, vendor_res.error_message, target_path=str(vendor_res.path or ""))

            shutil.copyfile(vendor_res.path, new_path)
            actual_new_path = new_path
            observed_new_pages = max(observed_new_pages, int(vendor_res.page_count or 0))
            with _sqlite_write_guard(session):
                item = session.get(BatchJobItemRow, item_id)
                if item is not None:
                    item.new_pdf_local_path = str(vendor_res.path)
                    item.new_pdf_key = str(vendor_res.path)
                    item.new_pdf_name = vendor_res.path.name
                    item.updated_at = _now()
                add_event(
                    session,
                    job_id,
                    "vendor_local",
                    f"{bundle.policy_no} 已从本地目录读取并校验打印商 PDF（{vendor_res.page_count} 页，{vendor_res.file_size} 字节）",
                    item_id=item_id,
                    detail=f"Path: {vendor_res.path}\nSHA256: {vendor_res.sha256}",
                )
                _commit_with_retry(session)
        elif new_is_url:
            if not qc_obj_id:
                old_val = require_valid_pdf_file(old_path, label="基准文档")
                observed_old_pages = max(observed_old_pages, int(old_val.page_count or 0))
                with _sqlite_write_guard(session):
                    add_event(
                        session,
                        job_id,
                        "download",
                        f"{bundle.policy_no} 已从青云获取基准文档（{old_val.page_count} 页，{old_val.file_size} 字节）",
                        item_id=item_id,
                    )
                    _commit_with_retry(session)

            saved_new_path = build_new_pdf_storage_path(
                Path(settings.downloaded_new_pdf_dir),
                yyyy=yyyy,
                mm=mm,
                dd=dd,
                job_id=job_id,
                policy_no=bundle.policy_no,
            )
            try:
                dl_res = download_pdf_from_url(
                    bundle.new_pdf_url,
                    saved_new_path,
                    timeout_seconds=float(getattr(settings, "pdf_download_timeout_seconds", 30.0)),
                    max_retries=int(getattr(settings, "pdf_download_max_retries", 3)),
                    retry_backoff_seconds=float(
                        getattr(settings, "pdf_download_retry_backoff_seconds", 1.0)
                    ),
                    max_size_mb=int(getattr(settings, "pdf_download_max_size_mb", 100)),
                    verify_ssl=bool(getattr(settings, "pdf_download_verify_ssl", True)),
                )
            except PdfDownloadError as dl_exc:
                with _sqlite_write_guard(session):
                    item = session.get(BatchJobItemRow, item_id)
                    if item is not None:
                        item.download_attempts = dl_exc.attempts
                        item.download_http_status = dl_exc.http_status
                        item.updated_at = _now()
                    add_event(
                        session,
                        job_id,
                        "download",
                        f"{bundle.policy_no} 目标文档下载/校验失败：{str(dl_exc)[:220]}",
                        item_id=item_id,
                        level="error",
                        detail="\n".join(dl_exc.attempt_errors)
                        + f"\nURL: {redact_url(bundle.new_pdf_url)}",
                    )
                    _commit_with_retry(session)
                raise

            actual_new_path = dl_res.saved_path
            observed_new_pages = max(observed_new_pages, int(dl_res.page_count or 0))
            with _sqlite_write_guard(session):
                item = session.get(BatchJobItemRow, item_id)
                if item is not None:
                    item.download_attempts = dl_res.attempts
                    item.download_http_status = dl_res.http_status
                    item.new_pdf_local_path = str(actual_new_path)
                    item.new_pdf_key = str(actual_new_path)
                    item.new_pdf_name = actual_new_path.name
                    item.updated_at = _now()
                add_event(
                    session,
                    job_id,
                    "download",
                    f"{bundle.policy_no} 目标文档下载并校验成功（HTTP {dl_res.http_status}，尝试 {dl_res.attempts} 次，{dl_res.page_count} 页）",
                    item_id=item_id,
                    detail=f"URL: {dl_res.url}\nSaved: {actual_new_path}\nSHA256: {dl_res.sha256}",
                )
                _commit_with_retry(session)
        else:
            if new_is_s3 and qc_obj_id:
                cached_candidate_str = str(getattr(bundle, "qingcloud_local_path", "") or "").strip()
                if cached_candidate_str:
                    cached_candidate = Path(cached_candidate_str)
                    if cached_candidate.is_file():
                        try:
                            cached_val = validate_pdf_file(cached_candidate, label="目标文档")
                            cached_sha = session.scalar(select(QingcloudPdfDownloadRow.sha256).where(
                                QingcloudPdfDownloadRow.object_identity == qc_obj_id
                            ))
                            if cached_val.sha256 != cached_sha:
                                raise ValueError("青云 PDF 缓存校验和不匹配")
                            shutil.copyfile(cached_candidate, new_path)
                            qc_reused = True
                            qc_saved_path = cached_candidate
                            observed_new_pages = max(observed_new_pages, int(cached_val.page_count or 0))
                            _upsert_qingcloud_download_record(
                                session,
                                job_id=job_id,
                                bundle=bundle,
                                local_path=cached_candidate,
                                sha256=cached_val.sha256,
                                page_count=cached_val.page_count,
                                file_size=cached_val.file_size,
                            )
                            with _sqlite_write_guard(session):
                                item = session.get(BatchJobItemRow, item_id)
                                if item is not None:
                                    item.qingcloud_object_identity = qc_obj_id
                                    item.qingcloud_local_path = str(cached_candidate)
                                    item.new_pdf_local_path = str(cached_candidate)
                                    item.qingcloud_reused = 1
                                    item.updated_at = _now()
                                add_event(
                                    session,
                                    job_id,
                                    "download",
                                    f"{bundle.policy_no} 复用青云本地缓存目标文档（0 次 S3 下载，{cached_val.page_count} 页）",
                                    item_id=item_id,
                                )
                                _commit_with_retry(session)
                        except (OSError, PdfDownloadError, ValueError):
                            logger.warning("invalid QingCloud PDF cache item=%s, downloading again", item_id)
                            qc_reused = False
                            qc_saved_path = None

                if not qc_reused:
                    _download_s3_with_retry(storage, bundle.new_pdf_key, new_path, doc_label="目标文档")
                    new_val = require_valid_pdf_file(new_path, label="目标文档")
                    observed_new_pages = max(observed_new_pages, int(new_val.page_count or 0))
                    qc_dest = build_qingcloud_pdf_storage_path(
                        Path(settings.downloaded_qingcloud_pdf_dir),
                        yyyy=yyyy,
                        mm=mm,
                        dd=dd,
                        object_identity=qc_obj_id,
                        policy_no=bundle.policy_no,
                    )
                    qc_dest.parent.mkdir(parents=True, exist_ok=True)
                    part_qc = qc_dest.with_name(f".{qc_dest.name}.{os.getpid()}.part")
                    try:
                        shutil.copyfile(new_path, part_qc)
                        os.replace(part_qc, qc_dest)
                    finally:
                        part_qc.unlink(missing_ok=True)
                    qc_saved_path = qc_dest
                    _upsert_qingcloud_download_record(
                        session,
                        job_id=job_id,
                        bundle=bundle,
                        local_path=qc_dest,
                        sha256=new_val.sha256,
                        page_count=new_val.page_count,
                        file_size=new_val.file_size,
                    )
                    with _sqlite_write_guard(session):
                        item = session.get(BatchJobItemRow, item_id)
                        if item is not None:
                            item.qingcloud_object_identity = qc_obj_id
                            item.qingcloud_local_path = str(qc_dest)
                            item.new_pdf_local_path = str(qc_dest)
                            item.qingcloud_reused = 0
                            item.updated_at = _now()
                        add_event(
                            session,
                            job_id,
                            "download",
                            f"{bundle.policy_no} 已从青云获取并缓存目标文档（{new_val.page_count} 页，{new_val.file_size} 字节）",
                            item_id=item_id,
                        )
                        _commit_with_retry(session)
            else:
                _download_s3_with_retry(storage, bundle.new_pdf_key, new_path, doc_label="目标文档")
                new_val = require_valid_pdf_file(new_path, label="目标文档")
                observed_new_pages = max(observed_new_pages, int(new_val.page_count or 0))
                with _sqlite_write_guard(session):
                    add_event(
                        session,
                        job_id,
                        "download",
                        f"{bundle.policy_no} 已从青云获取目标文档（{new_val.page_count} 页，{new_val.file_size} 字节）",
                        item_id=item_id,
                    )
                    _commit_with_retry(session)
            actual_new_path = new_path

        if observed_old_pages <= 0:
            observed_old_pages = _probe_pdf_page_count(old_path)
        if observed_new_pages <= 0:
            observed_new_pages = _probe_pdf_page_count(actual_new_path)
        download_elapsed_ms = round((time.monotonic() - t_item_start) * 1000.0, 1)
        probed_total_bytes = (
            (old_path.stat().st_size if old_path.is_file() else 0)
            + (actual_new_path.stat().st_size if actual_new_path.is_file() else 0)
        )
        _emit_progress(
            "compare_start",
            f"下载完成（基准 {observed_old_pages} 页 / 目标 {observed_new_pages} 页），申请重计算资源许可...",
            4,
            include_rss=True,
        )

        # Release DB write lock BEFORE long CPU/PDF comparison.
        with _sqlite_write_guard(session):
            live_status = _job_status_fresh(session, job_id)
            item = session.get(BatchJobItemRow, item_id)
            assert item is not None
            if live_status in {"CANCELLING", "CANCELLED"}:
                transition_item_status(item, "SKIPPED")
                item.skip_reason = "CANCELLED"
                item.pairing_state = "PAIRED"
                item.old_pdf_key = bundle.old_pdf_key
                item.new_pdf_key = str(actual_new_path) if new_is_url else bundle.new_pdf_key
                if observed_old_pages > 0:
                    item.old_page_count = observed_old_pages
                if observed_new_pages > 0:
                    item.new_page_count = observed_new_pages
                item.error_message = "任务已取消，比对未完成"
                item.finished_at = _now()
                item.updated_at = item.finished_at
                if item.started_at is not None:
                    item.duration_ms = max(
                        0, int((_as_utc(item.finished_at) - _as_utc(item.started_at)).total_seconds() * 1000)
                    )
                add_event(
                    session,
                    job_id,
                    "item",
                    f"{bundle.policy_no} 因取消中止比对",
                    item_id=item_id,
                    level="warning",
                )
                refresh_job_counts(session, job_id)
                _commit_with_retry(session)
                return "SKIPPED"
            item.s3_uri = result_prefix
            item.old_pdf_key = bundle.old_pdf_key
            item.new_pdf_key = str(actual_new_path) if new_is_url else bundle.new_pdf_key
            if observed_old_pages > 0:
                item.old_page_count = observed_old_pages
            if observed_new_pages > 0:
                item.new_page_count = observed_new_pages
            old_pdf_name_snap = item.old_pdf_name or Path(bundle.old_pdf_key).name or ARCHIVE_OLD_PDF
            new_pdf_name_snap = (
                actual_new_path.name
                if new_is_url
                else (item.new_pdf_name or Path(bundle.new_pdf_key).name or ARCHIVE_NEW_PDF)
            )
            from app.services.workbench_settings import get_focus_fields, get_llm_assist_config

            focus_fields = get_focus_fields(session, settings)
            llm_assist_cfg = get_llm_assist_config(session, settings)
            active_rules = get_active_ignore_rules(session)
            job_row_cfg = session.get(BatchJobRow, job_id)
            job_cfg_dict = (
                job_row_cfg.config_json
                if (job_row_cfg is not None and isinstance(job_row_cfg.config_json, dict))
                else {}
            )
            batch_verification_mode = str(job_cfg_dict.get("verificationMode") or "").strip() or None
            batch_document_profile = str(job_cfg_dict.get("documentProfile") or "").strip() or None
            if new_is_url or new_is_local_vendor:
                add_event(
                    session,
                    job_id,
                    "compare",
                    f"{bundle.policy_no} 送入 PDF 比对引擎执行差异识别",
                    item_id=item_id,
                )
            _commit_with_retry(session)

        # Two-stage secondary heavy-compute admission gate: strictly enforces maxLargeDocs & memory
        # budget AFTER real page count & byte size are known, BEFORE entering heavy PDF comparison.
        from app.services.execution_governance import GLOBAL_RESOURCE_GOVERNOR, GlobalResourceGovernor

        compute_governor = (
            GlobalResourceGovernor(lease_file_path=lease_file_path)
            if lease_file_path
            else GLOBAL_RESOURCE_GOVERNOR
        )
        max_observed_pages = max(observed_old_pages, observed_new_pages)
        large_doc_threshold = max(20, int(getattr(settings, "compare_large_doc_page_threshold", 60) or 60))
        compute_queue_timeout = float(getattr(settings, "batch_queue_timeout_seconds", 300) or 300)
        requested_slots = int(getattr(settings, "batch_concurrency", 0) or 0)

        def _on_compute_wait(waited_s: float) -> None:
            _emit_progress(
                "resource_wait",
                f"等待重计算资源许可（{max_observed_pages} 页，已等待 {waited_s:.1f}s）...",
                5,
                include_rss=True,
                resource_wait_sec=waited_s,
            )

        compute_permit = compute_governor.acquire_compute_permit(
            parent_lease_id=parent_lease_id or None,
            task_kind="batch",
            requested_max_slots=requested_slots,
            estimated_pages=max_observed_pages,
            total_bytes=probed_total_bytes,
            large_doc_page_threshold=large_doc_threshold,
            queue_timeout_seconds=compute_queue_timeout,
            on_wait_heartbeat=_on_compute_wait,
        )
        resource_wait_ms = float(compute_permit.resource_wait_ms or 0.0)
        if resource_wait_ms > 0:
            resource_wait_elapsed_sec = max(resource_wait_elapsed_sec, resource_wait_ms / 1000.0)

        heatmap_root = Path(settings.pdf_compare_dir) if settings.pdf_compare_dir else None
        t_engine_start = time.monotonic()

        def _compare_progress_cb(stage: str, msg: str, pct: int) -> None:
            compute_governor.renew_lease(compute_permit)
            _emit_progress(stage, msg, pct, include_rss=True)

        try:
            payload = build_verification_payload_from_files(
                policy_no=bundle.policy_no,
                xml_path=None,
                old_pdf_path=old_path,
                new_pdf_path=actual_new_path,
                batch_item_id=item_id,
                focus_fields=focus_fields,
                heatmap_root=heatmap_root,
                ignore_rules=active_rules,
                llm_assist_config=llm_assist_cfg,
                progress_callback=_compare_progress_cb if progress_path is not None else None,
                verification_mode=batch_verification_mode,
                document_profile=batch_document_profile,
            )
        finally:
            compute_governor.release_compute_permit(compute_permit)
        engine_compute_ms = round((time.monotonic() - t_engine_start) * 1000.0, 1)
        if isinstance(payload, dict):
            payload["executionTimings"] = {
                "downloadMs": round(download_elapsed_ms or 0.0, 1),
                "resourceWaitMs": round(resource_wait_ms, 1),
                "engineComputeMs": engine_compute_ms,
                "isLargeDoc": bool(compute_permit.is_large_doc),
            }
        _emit_progress("persist", "比对完成，正在裁剪缺陷截图并写入结果...", 98, include_rss=True)
        compare_result_for_hash = payload.get("compareResult") if isinstance(payload.get("compareResult"), dict) else {}
        old_sha256 = (
            str((compare_result_for_hash.get("oldFile") or {}).get("sha256") or "")
            or (_sha256_file(old_path) if old_path.is_file() else "")
        )
        new_sha256 = (
            str((compare_result_for_hash.get("newFile") or {}).get("sha256") or "")
            or (_sha256_file(actual_new_path) if actual_new_path.is_file() else "")
        )
        old_size = old_path.stat().st_size if old_path.is_file() else 0
        new_size = actual_new_path.stat().st_size if actual_new_path.is_file() else 0
        computed_fp = _compute_bundle_fingerprint(storage, bundle, old_sha256)

        # Phase 1/2 DB lock optimization: create the base verification record first,
        # then release the SQLite write guard BEFORE running CPU/IO-heavy PDF evidence
        # cropping + WebP encoding, then update the record & finalize status cleanly.
        with _sqlite_write_guard(session):
            item = session.get(BatchJobItemRow, item_id)
            assert item is not None
            item.old_sha256 = old_sha256
            item.new_sha256 = new_sha256
            compare_row_id: str | None = None
            compare_result = payload.get("compareResult")
            if isinstance(compare_result, dict) and compare_result.get("id"):
                compare_row = _persist_compare_task(
                    session,
                    compare_result=compare_result,
                    old_name=old_pdf_name_snap,
                    new_name=new_pdf_name_snap,
                    old_size=old_size,
                    new_size=new_size,
                    old_path=str(qc_saved_path) if qc_saved_path is not None else bundle.old_pdf_key,
                    new_path=str(actual_new_path) if new_is_url else bundle.new_pdf_key,
                    old_sha256=old_sha256,
                    new_sha256=new_sha256,
                )
                compare_row_id = compare_row.id
                item.compare_task_id = compare_row_id
            try:
                from app.services.ai_observability_store import persist_ai_traces

                batch_traces: list[dict] = []
                if isinstance(compare_result, dict):
                    obs = compare_result.get("aiObservability")
                    if isinstance(obs, dict) and isinstance(obs.get("calls"), list):
                        batch_traces.extend(c for c in obs["calls"] if isinstance(c, dict))
                    fv = compare_result.get("finalVerify")
                    if isinstance(fv, dict) and isinstance(fv.get("aiCalls"), list):
                        batch_traces.extend(c for c in fv["aiCalls"] if isinstance(c, dict))
                persist_ai_traces(
                    session,
                    batch_traces,
                    task_id=compare_row_id or item_id,
                    operator="batch",
                )
            except Exception:
                pass

            item.mode = payload["mode"]
            item.contract_name = str(
                payload.get("contractName") or payload.get("productName") or old_pdf_name_snap or bundle.policy_no
            )[:200]
            item.contract_version = str(payload.get("contractVersion") or "")[:120]
            item.old_page_count = int(payload.get("oldPdfPageCount") or 0)
            item.new_page_count = int(payload.get("newPdfPageCount") or 0)

            normalized_record = normalize_create(payload)
            if isinstance(compare_result, dict):
                try:
                    from app.services.evidence_store import extract_v31_contract_payload

                    normalized_record["v31_contract_json"] = extract_v31_contract_payload(
                        compare_result,
                        owner_id=str(compare_row_id or item_id),
                        storage_base_dir=Path(settings.pdf_compare_dir),
                    )
                except Exception:
                    logger.warning("extract_v31_contract_payload skipped item=%s", item_id, exc_info=True)
            record = create_record(session, normalized_record)
            record_id = record["id"]
            checks_for_crop = record.get("checksSnapshot")
            diffs_for_crop = record.get("compareDiffsSnapshot")
            _commit_with_retry(session)

        # Render & encode evidence crops OUTSIDE the DB write lock to avoid stalling concurrent writers.
        updated_checks, updated_diffs, _ = crop_record_evidence(
            settings,
            record_id=record_id,
            old_pdf=old_path,
            new_pdf=actual_new_path,
            checks_snapshot=checks_for_crop,
            compare_diffs=diffs_for_crop,
        )

        with _sqlite_write_guard(session):
            updated_rec = update_record_evidence(
                session,
                record_id,
                checks_snapshot=updated_checks,
                compare_diffs_snapshot=updated_diffs,
            )
            if updated_rec is not None:
                record = updated_rec
            item = session.get(BatchJobItemRow, item_id)
            assert item is not None
            item.verification_record_id = record["id"]
            item.outcome = str(record.get("verdict") or "")
            findings = write_findings(
                session,
                job_id=job_id,
                item_id=item_id,
                verification_record_id=record["id"],
                checks=record.get("checksSnapshot"),
                compare_diffs=record.get("compareDiffsSnapshot") or payload.get("compareDiffs"),
                strict_mode=(str(batch_verification_mode or "").lower() == "strict"),
            )
            apply_finding_counts(item, findings)
            item.s3_uri = result_prefix
            item.old_pdf_key = bundle.old_pdf_key
            item.new_pdf_key = str(actual_new_path) if new_is_url else bundle.new_pdf_key
            if qc_saved_path is not None:
                item.qingcloud_local_path = str(qc_saved_path)
            if not getattr(item, "source_fingerprint", ""):
                item.source_fingerprint = computed_fp

            transition_item_status(item, "SUCCESS")
            item.error_message = ""
            item.finished_at = _now()
            item.updated_at = item.finished_at
            if item.started_at is not None:
                item.duration_ms = max(
                    0, int((_as_utc(item.finished_at) - _as_utc(item.started_at)).total_seconds() * 1000)
                )
            add_event(
                session,
                job_id,
                "item",
                f"{bundle.policy_no} 比对完成（{item.outcome or '—'}），差异 {item.diff_count} 条，问题 {item.issue_count} 条",
                item_id=item_id,
            )
            refresh_job_counts(session, job_id)
            _commit_with_retry(session)

        if settings.s3_upload_result_json:
            try:
                result_payload = build_single_policy_result_payload(record, focus_fields=focus_fields)
                result_bytes = json.dumps(result_payload, ensure_ascii=False, indent=2).encode("utf-8")
                storage.upload_bytes(f"{result_prefix}result.json", result_bytes, "application/json")
            except Exception as exc:
                logger.warning("result.json upload warning item=%s", item_id, exc_info=True)
                with _sqlite_write_guard(session):
                    add_event(
                        session, job_id, "finish",
                        f"{bundle.policy_no} 比对已入库，上传 result.json 失败：{str(exc)[:160]}",
                        item_id=item_id, level="warning",
                    )
                    _commit_with_retry(session)
        _emit_progress("done", "单份合同比对与入库已完成", 100, include_rss=True)
        return "SUCCESS"
    except Exception as exc:  # noqa: BLE001 - per-item isolation
        detail_tb = traceback.format_exc()
        try:
            session.rollback()
        except Exception:
            pass
        with _sqlite_write_guard(session):
            item = session.get(BatchJobItemRow, item_id)
            if item is not None and item.status in {"PENDING", "RUNNING"}:
                transition_item_status(item, "FAILED")
                item.s3_uri = result_prefix
                item.old_pdf_key = bundle.old_pdf_key
                item.new_pdf_key = (
                    item.new_pdf_local_path or bundle.new_pdf_key
                )
                item.error_message = str(exc)[:2000]
                item.finished_at = _now()
                item.updated_at = item.finished_at
                if item.started_at is not None:
                    item.duration_ms = max(
                        0, int((_as_utc(item.finished_at) - _as_utc(item.started_at)).total_seconds() * 1000)
                    )
                add_event(
                    session,
                    job_id,
                    "item",
                    f"{bundle.policy_no} 比对失败：{str(exc)[:180]}",
                    item_id=item_id,
                    level="error",
                    detail=detail_tb,
                )
                refresh_job_counts(session, job_id)
                _commit_with_retry(session)
        if bool(getattr(settings, "s3_upload_result_json", True)) and not is_s3_connectivity_error(exc):
            try:
                error_bytes = json.dumps(
                    {
                        "policyNo": bundle.policy_no,
                        "jobId": job_id,
                        "itemId": item_id,
                        "oldPdfKey": bundle.old_pdf_key,
                        "newPdfKey": bundle.new_pdf_key,
                        "newPdfUrl": redact_url(getattr(bundle, "new_pdf_url", "")),
                        "error": str(exc),
                    },
                    ensure_ascii=False,
                    indent=2,
                ).encode("utf-8")
                storage.upload_bytes(f"{result_prefix}error.json", error_bytes, "application/json")
            except Exception:
                pass
        return "FAILED"
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)

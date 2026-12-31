from __future__ import annotations

from collections import deque
from concurrent.futures import (
    FIRST_COMPLETED,
    Future,
    ProcessPoolExecutor,
    ThreadPoolExecutor,
    wait,
)
from concurrent.futures.process import BrokenProcessPool
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
import logging
import multiprocessing
import os
from pathlib import Path
import re
import secrets
import sys
import threading
import time
import traceback
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.models.batch import (
    EXEC_VERSION,
    RULES_VERSION,
    BatchJobItemRow,
    BatchJobRow,
    QingcloudPdfDownloadRow,
)
from app.models.records import VerificationRecordRow
from app.services.batch_audit import (
    add_event,
    build_execution_summary,
    public_status,
    recover_stale_running_jobs,
    refresh_job_counts,
    summarize_counts_only,
    summarize_job,
    transition_item_status,
    transition_job_status,
)
from app.services.batch_pipeline import (
    _commit_with_retry,
    _sqlite_write_guard,
    batch_item_progress_path,
    cleanup_batch_item_progress,
    process_policy_bundle,
    read_batch_item_progress,
)
from app.services.batch_scheduler import _resolve_timezone
from app.services.oracle_client import (
    OraclePolicyLookupResult,
    OraclePolicyProvider,
    build_oracle_provider,
    oracle_target_summary,
)
from app.services.pdf_downloader import PdfDownloadError, redact_url, validate_http_url
from app.services.pub_email_client import (
    PubEmailSendProvider,
    build_pub_email_provider,
    pub_email_target_summary,
)
from app.services.records import ApiError
from app.services.s3_client import (
    BatchTimeWindow,
    BotoS3Storage,
    DiskS3Storage,
    S3Storage,
    classify_s3_error,
    collect_day_artifacts,
    collect_day_old_artifacts,
    collect_qingcloud_date_pdfs,
    is_s3_connectivity_error,
    parse_batch_time_window_from_config,
    resolve_batch_time_window,
    resolve_qingcloud_date_scan_prefix,
)
from app.services.s3_layout import (
    ContractIntake,
    HourlyArtifact,
    LocalOldPdf,
    PolicyBundle,
    _normalize_prefix,
    build_verify_result_prefix,
    compute_qingcloud_object_identity,
    intake_contracts,
    scan_local_old_pdfs,
)
from app.services.workbench_settings import ensure_settings

logger = logging.getLogger(__name__)
_S3_URI_DATE_RE = re.compile(r"(?:^|/)(?P<yyyy>\d{4})/(?P<mm>\d{2})/(?P<dd>\d{2})(?:/|$)")
_BATCH_TRIGGER_LOCK = threading.Lock()
_GLOBAL_BATCH_SLOT_LOCK = threading.Lock()
_GLOBAL_ACTIVE_BATCH_SLOTS = 0
_HEARTBEAT_INTERVAL_SECONDS = 5.0


class _ResumeRescanOutsideLock(Exception):
    """Carry a zero-item rescan out of the process-wide trigger lock."""

    def __init__(self, kwargs: dict[str, Any]) -> None:
        super().__init__("rescan outside trigger lock")
        self.kwargs = kwargs


@contextmanager
def _batch_trigger_guard(session: Session):
    """Hold the MySQL named lock on the same connection across session commits."""
    with _BATCH_TRIGGER_LOCK:
        bind = session.get_bind()
        if bind.dialect.name != "mysql":
            yield
            return
        engine = bind.engine
        lock_name = f"ppf_batch_{hashlib.sha256((engine.url.database or '').encode()).hexdigest()[:32]}"
        with engine.connect() as conn:
            if conn.scalar(text("SELECT GET_LOCK(:name, 3)"), {"name": lock_name}) != 1:
                raise ApiError(409, "batch_already_running", "另一实例正在创建批量任务，请稍后重试")
            try:
                yield
            finally:
                try:
                    conn.execute(text("SELECT RELEASE_LOCK(:name)"), {"name": lock_name})
                except Exception:
                    conn.invalidate()
                    logger.warning("mysql RELEASE_LOCK failed", exc_info=True)


def _build_subprocess_storage_spec(storage: S3Storage) -> dict[str, Any] | None:
    if isinstance(storage, BotoS3Storage):
        return {"kind": "boto"}
    if isinstance(storage, DiskS3Storage):
        return {
            "kind": "disk",
            "root_dir": str(storage.root_dir),
            "prefix": storage.prefix,
            "configured": storage.configured(),
        }
    return None


def _can_use_process_pool(
    settings: Settings,
    storage: S3Storage,
    factory: sessionmaker | None,
) -> bool:
    if factory is None:
        return False
    mode = str(getattr(settings, "batch_executor_mode", "process") or "process").strip().lower()
    if mode != "process":
        return False
    if _build_subprocess_storage_spec(storage) is None:
        return False
    db_url = str(settings.database_url or "")
    if db_url.endswith(":memory:") or "mode=memory" in db_url:
        return False
    # Respect unit tests that monkeypatch process_policy_bundle in-process.
    if getattr(process_policy_bundle, "__module__", "") != "app.services.batch_pipeline":
        return False
    return True


def _batch_host_memory_gib() -> float:
    """Best-effort effective host/cgroup RAM in GiB (cgroup v1/v2, Linux /proc/meminfo, Windows)."""
    try:
        from app.services.execution_governance import detect_host_resources

        return float(detect_host_resources().effective_memory_gib)
    except Exception:
        return 0.0


def resolve_batch_concurrency(
    settings: Settings,
    *,
    cpu_count: int | None = None,
    mem_gib: float | None = None,
) -> int:
    """Resolve effective batch concurrency; 0=auto (<=4 effective cores or <=10GiB defaults to 1 slot)."""
    configured = int(getattr(settings, "batch_concurrency", 0) or 0)
    if configured > 0:
        return max(1, min(8, configured))
    from app.services.execution_governance import (
        HostResourceSnapshot,
        detect_host_resources,
        resolve_dynamic_concurrency,
    )

    res = detect_host_resources()
    if cpu_count is not None or mem_gib is not None:
        eff_cpus = max(1, int(cpu_count)) if cpu_count is not None else res.effective_cpu_slots
        eff_mem = float(mem_gib) if mem_gib is not None else res.effective_memory_gib
        res = HostResourceSnapshot(
            host_cpus=eff_cpus,
            effective_cpus=float(eff_cpus),
            effective_cpu_slots=eff_cpus,
            host_memory_gib=eff_mem,
            effective_memory_gib=eff_mem,
            available_memory_gib=eff_mem if eff_mem > 0 else res.available_memory_gib,
            swap_total_gib=res.swap_total_gib,
            swap_free_gib=res.swap_free_gib,
            cgroup_version=res.cgroup_version,
            cpu_limited_by_cgroup=False,
            memory_limited_by_cgroup=False,
        )
    conc, _reason = resolve_dynamic_concurrency(0, resources=res, max_cap=4)
    return conc


def compute_effective_batch_item_timeout(
    base_timeout_seconds: int,
    *,
    max_pages: int = 0,
    per_extra_page_seconds: float = 3.0,
    max_timeout_seconds: int = 900,
    baseline_pages: int = 50,
    scan_pages: int = 0,
    per_scan_page_seconds: float = 8.0,
) -> int:
    """Compute per-item timeout with elastic extension for long PDFs (>50 pages) and OCR scan pages."""
    base = int(base_timeout_seconds or 0)
    if base <= 0:
        return 0
    pages = max(0, int(max_pages or 0))
    extra_pages = max(0, pages - max(0, int(baseline_pages)))
    rate = max(0.0, float(per_extra_page_seconds or 0.0))
    bonus = int(round(extra_pages * rate)) if (extra_pages > 0 and rate > 0.0) else 0
    scan_cnt = max(0, int(scan_pages or 0))
    scan_rate = max(0.0, float(per_scan_page_seconds or 0.0))
    scan_bonus = int(round(scan_cnt * scan_rate)) if (scan_cnt > 0 and scan_rate > 0.0) else 0
    raw_limit = base + bonus + scan_bonus
    cap = int(max_timeout_seconds or 0)
    if cap > 0:
        return min(max(base, cap), raw_limit)
    return raw_limit


def _resolve_batch_rss_recycle_mb(settings: Settings) -> int:
    raw_batch = int(getattr(settings, "batch_worker_rss_recycle_mb", 0) or 0)
    if raw_batch < 0:
        return 0
    if raw_batch > 0:
        return raw_batch
    return max(0, int(getattr(settings, "compare_worker_rss_recycle_mb", 2048) or 0))


def _format_timeout_diagnostics(
    *,
    base_timeout: int,
    effective_timeout: int,
    elapsed_sec: float,
    progress_snap: dict[str, Any] | None,
    subprocess_mode: bool,
    timeout_kind: str = "task_timeout",
    timeout_reason: str = "",
) -> tuple[str, str]:
    kind_label_map = {
        "worker_startup_timeout": "子进程启动超时",
        "progress_stall_timeout": "无有效进展停滞超时",
        "stage_timeout": "单阶段执行超时",
        "queue_timeout": "任务排队等待超时",
        "task_timeout": "单份合同比对超时",
    }
    kind_label = kind_label_map.get(timeout_kind, "单份合同比对超时")
    if timeout_reason:
        core_reason = (
            timeout_reason
            if timeout_reason.startswith(kind_label)
            else f"{kind_label}（{timeout_reason}）"
        )
        headline = f"{core_reason}，已强制终止隔离工作进程" if subprocess_mode else core_reason
    else:
        headline = (
            f"单份合同比对子进程超时（超过 {effective_timeout} 秒），已强制终止隔离工作进程"
            if subprocess_mode
            else f"单份合同比对超时（超过 {effective_timeout} 秒）"
        )
    if not isinstance(progress_snap, dict) or not progress_snap:
        detail = (
            f"timeoutKind={timeout_kind}\n"
            f"baseTimeoutSeconds={base_timeout}\n"
            f"effectiveTimeoutSeconds={effective_timeout}\n"
            f"elapsedSeconds={elapsed_sec:.1f}\n"
            "lastStage=unknown（子进程尚未写入阶段进度快照，可能仍处于冷启动或下载阶段）"
        )
        return headline, detail

    stage = str(progress_snap.get("stage") or "").strip()
    msg = str(progress_snap.get("message") or "").strip()
    pct = progress_snap.get("percent")
    old_pg = int(progress_snap.get("oldPageCount") or 0)
    new_pg = int(progress_snap.get("newPageCount") or 0)
    rss_mb = progress_snap.get("rssMb")
    updated_at = str(progress_snap.get("updatedAt") or "").strip()
    pid = progress_snap.get("pid")

    suffix_parts: list[str] = []
    if stage or msg:
        stage_tag = f"[{stage}] " if stage else ""
        pct_tag = f"（{int(pct)}%）" if isinstance(pct, (int, float)) and 0 < int(pct) < 100 else ""
        suffix_parts.append(f"最后阶段：{stage_tag}{msg}{pct_tag}".strip())
    if old_pg > 0 or new_pg > 0:
        suffix_parts.append(f"页数：{old_pg}/{new_pg}")
    if suffix_parts:
        headline = f"{headline}；{'，'.join(suffix_parts)}"

    detail_lines = [
        f"timeoutKind={timeout_kind}",
        f"baseTimeoutSeconds={base_timeout}",
        f"effectiveTimeoutSeconds={effective_timeout}",
        f"elapsedSeconds={elapsed_sec:.1f}",
        f"lastStage={stage or 'unknown'}",
        f"lastMessage={msg or '-'}",
        f"percent={pct if pct is not None else '-'}",
        f"pages={old_pg}/{new_pg}",
    ]
    if rss_mb is not None:
        detail_lines.append(f"workerRssMb={rss_mb}")
    if pid is not None:
        detail_lines.append(f"workerPid={pid}")
    if updated_at:
        detail_lines.append(f"lastProgressAt={updated_at}")
    return headline, "\n".join(detail_lines)


def _check_no_overlapping_active_job(
    session: Session,
    settings: Settings,
    *,
    s3_prefix: str,
    exclude_job_id: str | None = None,
    oracle_batch: bool = False,
) -> None:
    """Prevent two concurrent batch jobs from colliding on the same inbound files."""
    recover_stale_running_jobs(session, settings.batch_item_stale_minutes)
    target_norm = _normalize_prefix(s3_prefix or "")
    stmt = select(BatchJobRow).where(BatchJobRow.status.in_(("PENDING", "RUNNING", "CANCELLING")))
    if exclude_job_id:
        stmt = stmt.where(BatchJobRow.id != exclude_job_id)
    for active in session.scalars(stmt).all():
        same_prefix = _normalize_prefix(active.s3_prefix or "") == target_norm
        if same_prefix or (oracle_batch and active.source == "QINGCLOUD_ORACLE"):
            raise ApiError(
                409,
                "batch_already_running",
                f"已有重叠的批量任务正在执行（{active.id}），请等待完成或取消后再触发",
            )


def _fail_bg_job_if_open(session_factory: sessionmaker, job_id: str, exc: Exception) -> None:
    """Ensure a background thread exception never leaves a batch job stuck in RUNNING forever."""
    try:
        with session_factory() as err_session:
            with _sqlite_write_guard(err_session):
                job = err_session.get(BatchJobRow, job_id)
                if job is not None and public_status(job.status) in {"PENDING", "RUNNING", "CANCELLING"}:
                    items = list(
                        err_session.scalars(
                            select(BatchJobItemRow).where(BatchJobItemRow.job_id == job_id)
                        ).all()
                    )
                    now = _now()
                    current = public_status(job.status)
                    open_items = [item for item in items if item.status in {"PENDING", "RUNNING"}]
                    if current == "CANCELLING":
                        for item in open_items:
                            transition_item_status(item, "SKIPPED")
                            item.skip_reason = item.skip_reason or "CANCELLED"
                            item.error_message = item.error_message or f"取消过程中执行器异常：{str(exc)[:300]}"
                            item.finished_at = item.finished_at or now
                            item.updated_at = now
                            if item.started_at is not None and item.finished_at is not None:
                                item.duration_ms = max(
                                    0, int((_as_utc(item.finished_at) - _as_utc(item.started_at)).total_seconds() * 1000)
                                )
                        summarize_counts_only(job, items)
                        transition_job_status(job, "CANCELLED")
                        job.error_summary = job.error_summary or f"后台执行器异常：{str(exc)[:1800]}"
                        job.finished_at = job.finished_at or now
                        job.updated_at = now
                        event_level = "warning"
                        event_message = f"取消过程中执行器异常，任务已取消：{str(exc)[:200]}"
                    elif not open_items:
                        summarize_job(job, items)
                        event_level = "warning"
                        event_message = f"执行器异常，但合同均已结束，已按结果收口：{str(exc)[:200]}"
                    else:
                        for item in open_items:
                            transition_item_status(item, "FAILED")
                            item.error_message = item.error_message or f"后台执行器异常：{str(exc)[:300]}"
                            item.finished_at = now
                            item.updated_at = now
                            if item.started_at is not None:
                                item.duration_ms = max(
                                    0, int((now - _as_utc(item.started_at)).total_seconds() * 1000)
                                )
                        transition_job_status(job, "FAILED")
                        job.error_summary = f"后台执行器异常：{str(exc)[:1800]}"
                        job.finished_at = now
                        job.updated_at = now
                        summarize_counts_only(job, items)
                        event_level = "error"
                        event_message = f"后台执行异常终止：{str(exc)[:200]}"
                    if job.started_at is not None and job.finished_at is not None:
                        job.duration_ms = max(
                            0, int((job.finished_at - _as_utc(job.started_at)).total_seconds() * 1000)
                        )
                    add_event(
                        err_session,
                        job_id,
                        "finish",
                        event_message,
                        level=event_level,
                        detail=traceback.format_exc(),
                    )
                    _commit_with_retry(err_session)
    except Exception:  # noqa: BLE001
        logger.exception("failed to mark crashed background batch job=%s", job_id)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _new_id(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(4)}"


def _resolve_scan_date_prefix(prefix_hint: str | None) -> str | None:
    """Accept ppf/new/2026/11/18[/09]/ or bare 2026/11/18."""
    if not prefix_hint:
        return None
    raw = prefix_hint.strip().strip("/")
    parts = raw.split("/")
    for i in range(len(parts) - 2):
        if (
            len(parts[i]) == 4
            and parts[i].isdigit()
            and len(parts[i + 1]) == 2
            and parts[i + 1].isdigit()
            and len(parts[i + 2]) == 2
            and parts[i + 2].isdigit()
        ):
            return "/".join(parts[i : i + 3])
    return None


def _sha256_file(path: Path) -> str:
    if not path.is_file():
        return ""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _find_by_idempotency(session: Session, key: str | None) -> BatchJobRow | None:
    if not key:
        return None
    return session.scalar(select(BatchJobRow).where(BatchJobRow.idempotency_key == key))


def _resolve_old_source_config(
    session: Session,
    settings: Settings,
) -> tuple[str, str]:
    stored = ensure_settings(session, settings)
    mode = str(getattr(stored, "old_source_mode", "LOCAL_DIR") or "LOCAL_DIR").strip().upper()
    if mode not in {"LOCAL_DIR", "S3_PREFIX"}:
        mode = "LOCAL_DIR"
    s3_root = (
        (getattr(stored, "old_scan_prefix", None) or "").strip()
        or settings.resolved_old_s3_root
    )
    return ("S3" if mode == "S3_PREFIX" else "LOCAL", s3_root)


def _old_source_from_job(
    job: BatchJobRow,
    session: Session,
    settings: Settings,
) -> tuple[str, str]:
    """Prefer the job snapshot so resume keeps the original old-PDF source mode."""
    cfg = job.config_json if isinstance(job.config_json, dict) else {}
    kind = str(cfg.get("oldSourceKind") or "").strip().upper()
    if kind in {"LOCAL", "S3"}:
        root = str(cfg.get("oldS3Root") or "").strip() or settings.resolved_old_s3_root
        return kind, root
    return _resolve_old_source_config(session, settings)


def _old_exists(storage: S3Storage, key: str, source_kind: str) -> bool:
    if not key:
        return False
    if source_kind == "S3":
        return storage.exists(key)
    return Path(key).is_file()


def _merge_waiting_pairs(
    session: Session,
    storage: S3Storage,
    settings: Settings,
    *,
    job_id: str,
    new_artifacts: list[HourlyArtifact],
    local_olds: list[LocalOldPdf],
    s3_olds: list[HourlyArtifact],
    old_source_kind: str,
    old_s3_root: str,
) -> tuple[list[ContractIntake], dict[str, list[BatchJobItemRow]]]:
    """Scan current batch inputs and cross-pair historical SKIPPED(WAITING_PAIR) items."""
    intakes = intake_contracts(
        new_artifacts,
        local_olds,
        s3_olds=s3_olds,
        old_source_kind=old_source_kind,
    )
    by_policy: dict[str, ContractIntake] = {row.policy_no: row for row in intakes}

    waiting_rows = list(
        session.scalars(
            select(BatchJobItemRow)
            .where(BatchJobItemRow.pairing_state == "WAITING_PAIR")
            .order_by(BatchJobItemRow.created_at.desc())
        ).all()
    )
    waiting_by_policy: dict[str, list[BatchJobItemRow]] = {}
    for w in waiting_rows:
        waiting_by_policy.setdefault(w.policy_no, []).append(w)

    # Also inspect any S3 new/old keys directly if date differs for waiting items.
    extra_local_olds: dict[str, LocalOldPdf] = {item.policy_no: item for item in local_olds}
    extra_s3_olds: dict[str, HourlyArtifact] = {item.policy_no: item for item in s3_olds}
    extra_s3_news: dict[str, HourlyArtifact] = {item.policy_no: item for item in new_artifacts}

    repaired_targets: dict[str, list[BatchJobItemRow]] = {}

    for policy_no, hist_items in waiting_by_policy.items():
        cur = by_policy.get(policy_no)
        # If current day scan already paired both sides cleanly, mark older waiting items REPAIRED.
        if cur is not None and not cur.skip_reason:
            repaired_targets[policy_no] = hist_items
            continue

        resolved_new_key = cur.new_pdf_key if (cur and cur.new_pdf_key) else ""
        resolved_new_name = cur.new_name if (cur and cur.new_name) else ""
        resolved_new_fp = cur.new_fingerprint if cur else ""
        resolved_old_key = cur.old_pdf_key if (cur and cur.old_pdf_key) else ""
        resolved_old_name = cur.old_name if (cur and cur.old_name) else ""
        resolved_old_fp = cur.old_fingerprint if cur else ""
        resolved_old_kind = cur.old_source_kind if cur else old_source_kind
        yyyy = cur.yyyy if cur else datetime.now().strftime("%Y")
        mm = cur.mm if cur else datetime.now().strftime("%m")
        dd = cur.dd if cur else datetime.now().strftime("%d")
        hour = cur.hour if cur else "00"

        for hist in hist_items:
            if not resolved_new_key and hist.new_pdf_key and storage.exists(hist.new_pdf_key):
                resolved_new_key = hist.new_pdf_key
                resolved_new_name = hist.new_pdf_name or Path(hist.new_pdf_key).name
                resolved_new_fp = (
                    storage.object_fingerprint(hist.new_pdf_key)
                    if hasattr(storage, "object_fingerprint")
                    else ""
                )
                m = _S3_URI_DATE_RE.search(hist.s3_uri or "")
                if m:
                    yyyy, mm, dd = m.group("yyyy"), m.group("mm"), m.group("dd")
            hist_old_kind = getattr(hist, "old_source_kind", None) or "LOCAL"
            if not resolved_old_key and hist.old_pdf_key and _old_exists(storage, hist.old_pdf_key, hist_old_kind):
                resolved_old_key = hist.old_pdf_key
                resolved_old_name = hist.old_pdf_name or Path(hist.old_pdf_key).name
                resolved_old_kind = hist_old_kind
                if hist_old_kind == "S3" and hasattr(storage, "object_fingerprint"):
                    resolved_old_fp = storage.object_fingerprint(hist.old_pdf_key)

        # Last-chance lookup in current S3 roots without date restriction when one side waited earlier
        if not resolved_new_key and policy_no in extra_s3_news:
            art = extra_s3_news[policy_no]
            resolved_new_key = art.key
            resolved_new_name = art.filename
            resolved_new_fp = art.fingerprint
            yyyy, mm, dd, hour = art.yyyy, art.mm, art.dd, art.hh
        if not resolved_old_key:
            if old_source_kind == "S3":
                if policy_no in extra_s3_olds:
                    art = extra_s3_olds[policy_no]
                    resolved_old_key = art.key
                    resolved_old_name = art.filename
                    resolved_old_fp = art.fingerprint
                    resolved_old_kind = "S3"
            elif policy_no in extra_local_olds:
                lold = extra_local_olds[policy_no]
                resolved_old_key = lold.path
                resolved_old_name = lold.filename
                resolved_old_kind = "LOCAL"
        if not resolved_old_key and old_source_kind == "S3":
            all_olds = collect_day_old_artifacts(storage, old_s3_root, date_prefix=None)
            match_old = next((a for a in all_olds if a.policy_no == policy_no), None)
            if match_old is not None:
                resolved_old_key = match_old.key
                resolved_old_name = match_old.filename
                resolved_old_fp = match_old.fingerprint
                resolved_old_kind = "S3"

        if resolved_new_key and resolved_old_key:
            by_policy[policy_no] = ContractIntake(
                policy_no=policy_no,
                yyyy=yyyy,
                mm=mm,
                dd=dd,
                old_pdf_key=resolved_old_key,
                new_pdf_key=resolved_new_key,
                old_name=resolved_old_name or f"{policy_no}.pdf",
                new_name=resolved_new_name or f"{policy_no}.pdf",
                skip_reason="",
                hour=hour,
                old_source_kind=resolved_old_kind,
                old_fingerprint=resolved_old_fp,
                new_fingerprint=resolved_new_fp,
            )
            repaired_targets[policy_no] = hist_items
            add_event(
                session,
                job_id,
                "scan",
                f"{policy_no} 跨批补齐配对成功，纳入本轮核对",
            )

    merged = [by_policy[k] for k in sorted(by_policy)]
    return merged, repaired_targets


def _touch_job_heartbeat(session_factory: sessionmaker | None, job_id: str) -> None:
    if session_factory is None or not job_id:
        return
    try:
        with session_factory() as hb_session:
            with _sqlite_write_guard(hb_session):
                job = hb_session.get(BatchJobRow, job_id)
                if job is not None and public_status(job.status) in {"PENDING", "RUNNING", "CANCELLING"}:
                    job.updated_at = _now()
                    _commit_with_retry(hb_session)
    except Exception:  # noqa: BLE001
        logger.debug("batch heartbeat touch skipped job=%s", job_id, exc_info=True)


@contextmanager
def _job_heartbeat(session_factory: sessionmaker | None, job_id: str):
    """Refresh updated_at during scan and single-contract execution.

    A one-item batch does not enter the slot-wait loop, so without this thread a
    long compare can be marked stale while its worker is still alive.
    """
    if session_factory is None or not job_id:
        yield
        return
    stop = threading.Event()

    def _loop() -> None:
        while not stop.is_set():
            _touch_job_heartbeat(session_factory, job_id)
            if stop.wait(_HEARTBEAT_INTERVAL_SECONDS):
                return

    thread = threading.Thread(target=_loop, name=f"batch-hb-{job_id}", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=1.0)


def _execute_ready_bundles(
    session: Session,
    storage: S3Storage,
    settings: Settings,
    *,
    job_id: str,
    ready: list[tuple[str, PolicyBundle]],
    session_factory: sessionmaker | None,
) -> BatchJobRow:
    with _job_heartbeat(session_factory, job_id):
        try:
            return _execute_ready_bundles_unguarded(
                session,
                storage,
                settings,
                job_id=job_id,
                ready=ready,
                session_factory=session_factory,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("batch execute failed job=%s", job_id)
            if session_factory is not None:
                _fail_bg_job_if_open(session_factory, job_id, exc)
            try:
                session.rollback()
            except Exception:  # noqa: BLE001
                pass
            session.expire_all()
            job = session.get(BatchJobRow, job_id)
            if job is None:
                raise
            return job


def _execute_ready_bundles_unguarded(
    session: Session,
    storage: S3Storage,
    settings: Settings,
    *,
    job_id: str,
    ready: list[tuple[str, PolicyBundle]],
    session_factory: sessionmaker | None,
) -> BatchJobRow:
    factory = session_factory

    def _job_is_cancelling() -> bool:
        if factory is not None:
            with factory() as probe:
                current = probe.get(BatchJobRow, job_id)
                return current is not None and current.status in {"CANCELLING", "CANCELLED"}
        session.expire_all()
        current = session.get(BatchJobRow, job_id)
        return current is not None and current.status in {"CANCELLING", "CANCELLED"}

    def _skip_cancelled(item_id: str) -> None:
        if factory is not None:
            with factory() as worker:
                with _sqlite_write_guard(worker):
                    row = worker.get(BatchJobItemRow, item_id)
                    if row is not None and row.status == "PENDING":
                        transition_item_status(row, "SKIPPED")
                        row.skip_reason = "CANCELLED"
                        row.pairing_state = "PAIRED"
                        row.error_message = "任务已取消，该合同未开始"
                        row.finished_at = _now()
                        row.updated_at = row.finished_at
                        add_event(
                            worker,
                            job_id,
                            "item",
                            f"{row.policy_no} 因取消未执行",
                            item_id=item_id,
                            level="warning",
                        )
                        refresh_job_counts(worker, job_id)
                        _commit_with_retry(worker)
            return
        with _sqlite_write_guard(session):
            row = session.get(BatchJobItemRow, item_id)
            if row is not None and row.status == "PENDING":
                transition_item_status(row, "SKIPPED")
                row.skip_reason = "CANCELLED"
                row.pairing_state = "PAIRED"
                row.error_message = "任务已取消，该合同未开始"
                row.finished_at = _now()
                row.updated_at = row.finished_at
                add_event(
                    session,
                    job_id,
                    "item",
                    f"{row.policy_no} 因取消未执行",
                    item_id=item_id,
                    level="warning",
                )
                refresh_job_counts(session, job_id)
                _commit_with_retry(session)

    started_ts_map: dict[str, float] = {}
    started_lock = threading.Lock()

    def _touch_heartbeat() -> None:
        if factory is None:
            return
        try:
            with factory() as hb_session:
                with _sqlite_write_guard(hb_session):
                    j = hb_session.get(BatchJobRow, job_id)
                    if j is not None and public_status(j.status) in {"RUNNING", "CANCELLING"}:
                        j.updated_at = _now()
                        _commit_with_retry(hb_session)
        except Exception:  # noqa: BLE001
            logger.debug("batch heartbeat touch skipped job=%s", job_id, exc_info=True)

    native_pipeline = getattr(process_policy_bundle, "__module__", "") == "app.services.batch_pipeline"
    thread_progress_map: dict[str, Path] = {}

    def _run_one(item_id: str, bundle: PolicyBundle) -> str:
        with started_lock:
            started_ts_map[item_id] = time.monotonic()
        if _job_is_cancelling():
            _skip_cancelled(item_id)
            return "SKIPPED"
        p_path = batch_item_progress_path(settings, job_id, item_id) if native_pipeline else None
        if p_path is not None:
            cleanup_batch_item_progress(p_path)
            thread_progress_map[item_id] = p_path
        extra_kw: dict[str, Any] = {"progress_path": p_path} if p_path is not None else {}
        try:
            if factory is None:
                return process_policy_bundle(
                    storage=storage,
                    settings=settings,
                    session=session,
                    job_id=job_id,
                    item_id=item_id,
                    bundle=bundle,
                    **extra_kw,
                )
            with factory() as worker_session:
                status = process_policy_bundle(
                    storage=storage,
                    settings=settings,
                    session=worker_session,
                    job_id=job_id,
                    item_id=item_id,
                    bundle=bundle,
                    **extra_kw,
                )
                _commit_with_retry(worker_session)
                return status
        finally:
            if p_path is not None and item_id in thread_progress_map:
                # Keep progress file until caller collects or times out; cleaned up below for sequential runs.
                pass

    def _mark_unhandled_failure(
        target_session: Session,
        item_id: str,
        bundle: PolicyBundle,
        exc: Exception,
        tb: str,
    ) -> None:
        with _sqlite_write_guard(target_session):
            row = target_session.get(BatchJobItemRow, item_id)
            if row is not None and row.status in {"PENDING", "RUNNING"}:
                transition_item_status(row, "FAILED")
                row.error_message = str(exc)[:2000]
                row.finished_at = _now()
                row.updated_at = row.finished_at
                if row.started_at is not None:
                    row.duration_ms = max(
                        0, int((row.finished_at - _as_utc(row.started_at)).total_seconds() * 1000)
                    )
                add_event(
                    target_session,
                    job_id,
                    "item",
                    f"{bundle.policy_no} 执行异常：{str(exc)[:180]}",
                    item_id=item_id,
                    level="error",
                    detail=tb,
                )
                refresh_job_counts(target_session, job_id)
                _commit_with_retry(target_session)

    item_timeout = int(getattr(settings, "batch_item_timeout_seconds", 480) or 0)
    per_extra_page_sec = float(
        getattr(settings, "batch_item_timeout_per_extra_page_seconds", 3.0) or 0.0
    )
    per_scan_page_sec = float(
        getattr(settings, "batch_item_timeout_per_scan_page_seconds", 8.0) or 0.0
    )
    max_item_timeout = int(getattr(settings, "batch_item_timeout_max_seconds", 2400) or 0)
    effective_concurrency = resolve_batch_concurrency(settings)
    rss_recycle_mb = _resolve_batch_rss_recycle_mb(settings)

    def _effective_timeout_for(
        progress_path: Path | None,
        *,
        observed_max_pages: int = 0,
        observed_scan_pages: int = 0,
    ) -> tuple[int, dict[str, Any] | None]:
        if item_timeout <= 0:
            return 0, None
        from app.services.execution_governance import parse_ocr_progress_counts

        snap = read_batch_item_progress(progress_path)
        max_pages = max(0, int(observed_max_pages or 0))
        scan_pages = max(0, int(observed_scan_pages or 0))
        if isinstance(snap, dict):
            max_pages = max(
                max_pages,
                int(snap.get("oldPageCount") or snap.get("oldPages") or 0),
                int(snap.get("newPageCount") or snap.get("newPages") or 0),
            )
            _done, parsed_total = parse_ocr_progress_counts(
                str(snap.get("stage") or ""),
                str(snap.get("message") or ""),
            )
            scan_pages = max(
                scan_pages,
                int(snap.get("ocrPagesTotal") or snap.get("scanPages") or 0),
                parsed_total,
            )
        return (
            compute_effective_batch_item_timeout(
                item_timeout,
                max_pages=max_pages,
                per_extra_page_seconds=per_extra_page_sec,
                max_timeout_seconds=max_item_timeout,
                scan_pages=scan_pages,
                per_scan_page_seconds=per_scan_page_sec,
            ),
            snap,
        )

    if ready and _can_use_process_pool(settings, storage, factory):
        from app.services import model_scene
        from app.services.batch_worker import run_policy_bundle_in_subprocess
        from app.services.execution_governance import (
            GLOBAL_RESOURCE_GOVERNOR,
            ProgressStallTracker,
            QueueTimeoutError,
            SlotLease,
            build_timeout_policy_from_settings,
            terminate_process_tree,
        )

        assert factory is not None
        storage_spec = _build_subprocess_storage_spec(storage)
        assert storage_spec is not None
        settings_payload = settings.model_dump()
        max_workers = max(1, effective_concurrency)
        max_tasks = max(1, int(getattr(settings, "batch_worker_max_tasks_per_child", 8) or 8))
        mp_ctx = multiprocessing.get_context("spawn")
        timeout_policy = build_timeout_policy_from_settings(settings, task_kind="batch")

        def _make_slot_pool() -> ProcessPoolExecutor:
            return ProcessPoolExecutor(
                max_workers=1,
                mp_context=mp_ctx,
                max_tasks_per_child=max_tasks,
                initializer=model_scene.use_worker_gateway,
                initargs=(model_scene.gateway_for_worker(),),
            )

        def _kill_process_pool(target_pool: ProcessPoolExecutor) -> None:
            procs = list((getattr(target_pool, "_processes", None) or {}).values())
            for proc in procs:
                try:
                    if proc is not None and proc.is_alive():
                        terminate_process_tree(getattr(proc, "pid", None), grace_seconds=0.15)
                        proc.kill()
                except Exception:  # noqa: BLE001
                    pass
            for proc in procs:
                try:
                    if proc is not None:
                        proc.join(timeout=1.0)
                except Exception:  # noqa: BLE001
                    pass
            try:
                target_pool.shutdown(wait=False, cancel_futures=True)
            except Exception:  # noqa: BLE001
                pass

        large_doc_threshold = max(20, int(getattr(settings, "compare_large_doc_page_threshold", 60) or 60))

        def _estimate_bundle_pages(bnd: PolicyBundle) -> int:
            local_p = str(getattr(bnd, "old_local_path", "") or "").strip()
            if not local_p:
                return 0
            try:
                import pymupdf

                if not Path(local_p).is_file():
                    return 0
                doc = pymupdf.open(local_p)
                try:
                    return int(doc.page_count or 0)
                finally:
                    doc.close()
            except Exception:
                return 0

        def _try_acquire_global_lease(limit: int, *, estimated_pages: int = 0) -> SlotLease | None:
            global _GLOBAL_ACTIVE_BATCH_SLOTS
            initial_phase = "fetch" if int(estimated_pages or 0) <= 0 else "compute"
            try:
                lease = GLOBAL_RESOURCE_GOVERNOR.acquire(
                    task_kind="batch",
                    requested_max_slots=limit,
                    estimated_pages=estimated_pages,
                    large_doc_page_threshold=large_doc_threshold,
                    queue_timeout_seconds=0.12,
                    phase=initial_phase,
                )
            except QueueTimeoutError:
                return None
            with _GLOBAL_BATCH_SLOT_LOCK:
                _GLOBAL_ACTIVE_BATCH_SLOTS += 1
            return lease

        def _release_global_lease(lease: SlotLease | None) -> None:
            global _GLOBAL_ACTIVE_BATCH_SLOTS
            GLOBAL_RESOURCE_GOVERNOR.release(lease)
            with _GLOBAL_BATCH_SLOT_LOCK:
                _GLOBAL_ACTIVE_BATCH_SLOTS = max(0, _GLOBAL_ACTIVE_BATCH_SLOTS - 1)

        def _upload_crash_error_json(
            bnd: PolicyBundle,
            err_msg: str,
            *,
            detail: str = "",
            last_progress: dict[str, Any] | None = None,
            timeout_kind: str = "",
        ) -> None:
            result_prefix = build_verify_result_prefix(
                settings.s3_prefix, bnd.yyyy, bnd.mm, bnd.dd, bnd.policy_no
            )
            try:
                err_payload: dict[str, Any] = {
                    "policyNo": bnd.policy_no,
                    "jobId": job_id,
                    "oldPdfKey": bnd.old_pdf_key,
                    "newPdfKey": bnd.new_pdf_key,
                    "error": err_msg,
                }
                if timeout_kind:
                    err_payload["timeoutKind"] = timeout_kind
                if detail:
                    err_payload["detail"] = detail
                if isinstance(last_progress, dict) and last_progress:
                    err_payload["lastProgress"] = last_progress
                error_bytes = json.dumps(
                    err_payload,
                    ensure_ascii=False,
                    indent=2,
                ).encode("utf-8")
                storage.upload_bytes(f"{result_prefix}error.json", error_bytes, "application/json")
            except Exception:  # noqa: BLE001
                logger.debug("crash error.json upload skipped policy=%s", bnd.policy_no, exc_info=True)

        queue: deque[tuple[str, PolicyBundle]] = deque(ready)
        # Per-slot single-worker pools: timeout or crash kills ONLY that slot's PID without disrupting healthy siblings.
        slot_pools: list[ProcessPoolExecutor | None] = [None] * max_workers
        free_slots: deque[int] = deque(range(max_workers))
        in_flight: dict[Future[str], tuple[int, str, PolicyBundle, float, Path, SlotLease | None, ProgressStallTracker]] = {}
        poll_interval = (
            min(2.0, max(0.25, float(item_timeout) / 2.0)) if item_timeout > 0 else 2.0
        )
        last_slot_hb = time.monotonic()
        try:
            while queue or in_flight:
                while queue and free_slots:
                    if _job_is_cancelling():
                        while queue:
                            cancel_id, _ = queue.popleft()
                            _skip_cancelled(cancel_id)
                        break
                    peek_bundle = queue[0][1]
                    lease = _try_acquire_global_lease(
                        max_workers,
                        estimated_pages=_estimate_bundle_pages(peek_bundle),
                    )
                    if lease is None:
                        if not in_flight:
                            time.sleep(0.25)
                            now_slot = time.monotonic()
                            if now_slot - last_slot_hb >= 5.0:
                                _touch_heartbeat()
                                last_slot_hb = now_slot
                            if _job_is_cancelling():
                                while queue:
                                    cancel_id, _ = queue.popleft()
                                    _skip_cancelled(cancel_id)
                        break
                    slot_idx = free_slots.popleft()
                    if slot_pools[slot_idx] is None:
                        slot_pools[slot_idx] = _make_slot_pool()
                    next_id, next_bundle = queue.popleft()
                    prog_path = batch_item_progress_path(settings, job_id, next_id)
                    cleanup_batch_item_progress(prog_path)
                    try:
                        fut = slot_pools[slot_idx].submit(  # type: ignore[union-attr]
                            run_policy_bundle_in_subprocess,
                            settings_payload,
                            storage_spec,
                            job_id,
                            next_id,
                            asdict(next_bundle),
                            str(prog_path),
                            max_workers,
                            lease.lease_id if lease is not None else "",
                            GLOBAL_RESOURCE_GOVERNOR.lease_file_path_str(),
                        )
                    except Exception:
                        cleanup_batch_item_progress(prog_path)
                        _release_global_lease(lease)
                        free_slots.appendleft(slot_idx)
                        queue.appendleft((next_id, next_bundle))
                        raise
                    submit_now = time.monotonic()
                    in_flight[fut] = (
                        slot_idx,
                        next_id,
                        next_bundle,
                        submit_now,
                        prog_path,
                        lease,
                        ProgressStallTracker(started_mono=submit_now),
                    )

                if not in_flight:
                    if queue:
                        continue
                    break

                done, _ = wait(
                    list(in_flight.keys()),
                    timeout=poll_interval,
                    return_when=FIRST_COMPLETED,
                )
                for fut in done:
                    slot_idx, item_id, bundle, _submit_ts, prog_path, lease, _tracker = in_flight.pop(fut)
                    _release_global_lease(lease)
                    done_snap = read_batch_item_progress(prog_path)
                    cleanup_batch_item_progress(prog_path)
                    try:
                        fut.result()
                        if (
                            rss_recycle_mb > 0
                            and slot_pools[slot_idx] is not None
                            and isinstance(done_snap, dict)
                            and float(done_snap.get("rssMb") or 0.0) >= float(rss_recycle_mb)
                        ):
                            logger.info(
                                "recycling batch worker slot=%d rss=%.1fMB >= %dMB",
                                slot_idx,
                                float(done_snap.get("rssMb") or 0.0),
                                rss_recycle_mb,
                            )
                            try:
                                slot_pools[slot_idx].shutdown(wait=True, cancel_futures=False)  # type: ignore[union-attr]
                            except Exception:  # noqa: BLE001
                                _kill_process_pool(slot_pools[slot_idx])  # type: ignore[arg-type]
                            slot_pools[slot_idx] = None
                    except BrokenProcessPool as exc:
                        if slot_pools[slot_idx] is not None:
                            _kill_process_pool(slot_pools[slot_idx])  # type: ignore[arg-type]
                            slot_pools[slot_idx] = None
                        with factory() as err_session:
                            row = err_session.get(BatchJobItemRow, item_id)
                            if row is not None and row.status in {"PENDING", "RUNNING"}:
                                crash_msg = f"隔离工作子进程异常退出：{exc}"
                                _upload_crash_error_json(
                                    bundle, crash_msg, last_progress=done_snap
                                )
                                _mark_unhandled_failure(
                                    err_session,
                                    item_id,
                                    bundle,
                                    RuntimeError(crash_msg),
                                    traceback.format_exc(),
                                )
                    except Exception as exc:  # noqa: BLE001
                        with factory() as err_session:
                            _mark_unhandled_failure(
                                err_session, item_id, bundle, exc, traceback.format_exc()
                            )
                    finally:
                        free_slots.append(slot_idx)

                if in_flight:
                    _touch_heartbeat()

                if item_timeout > 0 and in_flight:
                    now_mono = time.monotonic()
                    expired_futs: list[tuple[Future[str], int, float, dict[str, Any] | None, str, str]] = []
                    for fut, (_sidx, _iid, _bnd, submit_ts, prog_path, lease, tracker) in in_flight.items():
                        elapsed_sec = now_mono - submit_ts
                        if lease is not None:
                            GLOBAL_RESOURCE_GOVERNOR.renew_lease(lease)
                        eff_timeout, snap = _effective_timeout_for(
                            prog_path,
                            observed_max_pages=tracker.max_pages,
                            observed_scan_pages=tracker.scan_pages,
                        )
                        if isinstance(snap, dict):
                            tracker.observe(snap, now_mono=now_mono)
                            if (
                                lease is not None
                                and lease.phase == "compute"
                                and not lease.is_large_doc
                                and tracker.max_pages >= large_doc_threshold
                            ):
                                GLOBAL_RESOURCE_GOVERNOR.upgrade_lease_pages(
                                    lease,
                                    tracker.max_pages,
                                    large_doc_page_threshold=large_doc_threshold,
                                )
                        # Check granular timeouts (startup / progress stall / stage) when base timeout >= 30s
                        granular_hit: tuple[str, str, float] | None = None
                        if item_timeout >= 30:
                            granular_hit = tracker.check_timeout(timeout_policy, now_mono=now_mono)
                        if granular_hit is not None:
                            t_kind, t_reason, t_limit = granular_hit
                            expired_futs.append((fut, int(round(t_limit)), elapsed_sec, snap, t_kind, t_reason))
                        elif eff_timeout > 0 and elapsed_sec > eff_timeout:
                            expired_futs.append((fut, eff_timeout, elapsed_sec, snap, "task_timeout", ""))
                    for fut, eff_timeout, elapsed_sec, snap, t_kind, t_reason in expired_futs:
                        slot_idx, iid, bnd, _submit_ts, prog_path, lease, _tracker = in_flight.pop(fut)
                        _release_global_lease(lease)
                        if slot_pools[slot_idx] is not None:
                            _kill_process_pool(slot_pools[slot_idx])  # type: ignore[arg-type]
                            slot_pools[slot_idx] = None
                        latest_snap = read_batch_item_progress(prog_path) or snap
                        cleanup_batch_item_progress(prog_path)
                        free_slots.append(slot_idx)
                        with factory() as rec_session:
                            row = rec_session.get(BatchJobItemRow, iid)
                            if row is not None and row.status not in {"SUCCESS", "SKIPPED", "FAILED"}:
                                timeout_msg, timeout_detail = _format_timeout_diagnostics(
                                    base_timeout=item_timeout,
                                    effective_timeout=eff_timeout,
                                    elapsed_sec=elapsed_sec,
                                    progress_snap=latest_snap,
                                    subprocess_mode=True,
                                    timeout_kind=t_kind,
                                    timeout_reason=t_reason,
                                )
                                _upload_crash_error_json(
                                    bnd,
                                    timeout_msg,
                                    detail=timeout_detail,
                                    last_progress=latest_snap,
                                    timeout_kind=t_kind,
                                )
                                _mark_unhandled_failure(
                                    rec_session,
                                    iid,
                                    bnd,
                                    TimeoutError(timeout_msg),
                                    timeout_detail,
                                )
        finally:
            had_in_flight = bool(in_flight)
            for fut in list(in_flight.keys()):
                popped = in_flight.pop(fut, None)
                if popped is not None:
                    cleanup_batch_item_progress(popped[4])
                    _release_global_lease(popped[5])
            for idx, sp in enumerate(slot_pools):
                if sp is not None:
                    if had_in_flight:
                        _kill_process_pool(sp)
                    else:
                        try:
                            sp.shutdown(wait=True, cancel_futures=False)
                        except Exception:  # noqa: BLE001
                            _kill_process_pool(sp)
                    slot_pools[idx] = None
    elif factory is None or effective_concurrency <= 1 or len(ready) <= 1:
        for item_id, bundle in ready:
            try:
                _run_one(item_id, bundle)
            except Exception as exc:  # noqa: BLE001
                _mark_unhandled_failure(session, item_id, bundle, exc, traceback.format_exc())
            finally:
                cleanup_batch_item_progress(thread_progress_map.pop(item_id, None))
    else:
        pool = ThreadPoolExecutor(max_workers=effective_concurrency)
        timed_out_any = False
        try:
            future_map = {
                pool.submit(_run_one, item_id, bundle): (item_id, bundle)
                for item_id, bundle in ready
            }
            pending = set(future_map.keys())
            poll_interval = min(5.0, float(item_timeout)) if item_timeout > 0 else 5.0
            while pending:
                done, pending = wait(pending, timeout=poll_interval, return_when=FIRST_COMPLETED)
                for future in done:
                    item_id, bundle = future_map[future]
                    cleanup_batch_item_progress(thread_progress_map.pop(item_id, None))
                    try:
                        future.result()
                    except Exception as exc:  # noqa: BLE001
                        with factory() as err_session:
                            _mark_unhandled_failure(
                                err_session, item_id, bundle, exc, traceback.format_exc()
                            )
                if pending:
                    _touch_heartbeat()
                    if item_timeout > 0:
                        now_mono = time.monotonic()
                        expired: list[tuple[Future[str], int, float, dict[str, Any] | None]] = []
                        for future in list(pending):
                            item_id, bundle = future_map[future]
                            with started_lock:
                                start_t = started_ts_map.get(item_id)
                            if start_t is None:
                                continue
                            elapsed_sec = now_mono - start_t
                            if elapsed_sec <= item_timeout:
                                continue
                            eff_timeout, snap = _effective_timeout_for(thread_progress_map.get(item_id))
                            if eff_timeout > 0 and elapsed_sec > eff_timeout:
                                expired.append((future, eff_timeout, elapsed_sec, snap))
                        for future, eff_timeout, elapsed_sec, snap in expired:
                            pending.discard(future)
                            timed_out_any = True
                            item_id, bundle = future_map[future]
                            p_path = thread_progress_map.pop(item_id, None)
                            latest_snap = read_batch_item_progress(p_path) or snap
                            cleanup_batch_item_progress(p_path)
                            timeout_msg, timeout_detail = _format_timeout_diagnostics(
                                base_timeout=item_timeout,
                                effective_timeout=eff_timeout,
                                elapsed_sec=elapsed_sec,
                                progress_snap=latest_snap,
                                subprocess_mode=False,
                            )
                            with factory() as err_session:
                                _mark_unhandled_failure(
                                    err_session,
                                    item_id,
                                    bundle,
                                    TimeoutError(timeout_msg),
                                    timeout_detail,
                                )
        finally:
            for p_path in list(thread_progress_map.values()):
                cleanup_batch_item_progress(p_path)
            thread_progress_map.clear()
            pool.shutdown(wait=not timed_out_any, cancel_futures=False)

    with _sqlite_write_guard(session):
        session.expire_all()
        job = session.get(BatchJobRow, job_id)
        assert job is not None
        refreshed = list(
            session.scalars(select(BatchJobItemRow).where(BatchJobItemRow.job_id == job.id)).all()
        )
        summarize_job(job, refreshed)
        final_exec_summary = build_execution_summary(job, refreshed)
        job.config_json = {
            **(job.config_json if isinstance(job.config_json, dict) else {}),
            "currentStage": final_exec_summary["currentStage"],
            "consistentCount": final_exec_summary["consistentCount"],
            "diffPolicyCount": final_exec_summary["diffPolicyCount"],
            "compareStartedCount": final_exec_summary["compareStartedCount"],
            "compareFailedCount": final_exec_summary["compareFailedCount"],
            "missingOrMismatchCount": final_exec_summary["missingOrMismatchCount"],
        }
        add_event(
            session,
            job.id,
            "finish",
            f"任务结束：{final_exec_summary['stageLabel']}（{job.status}），青云查询 {final_exec_summary['qingcloudQueriedCount']}，"
            f"成功 {job.success_items}，失败 {job.failed_items}，跳过 {job.skipped_items}",
        )
        batch_report: dict[str, Any] | None = None
        try:
            from app.services.batch_report import build_batch_report, persist_batch_source_json

            batch_report = build_batch_report(session, job, items=refreshed, settings=settings)
            try:
                persist_batch_source_json(job.id, batch_report, settings=settings)
            except Exception:  # noqa: BLE001
                logger.warning("batch report local json persist failed job=%s", job.id, exc_info=True)
            failed_rows = [r for r in refreshed if r.status == "FAILED"]
            all_failed_s3_conn = bool(failed_rows) and len(failed_rows) == len(refreshed) and all(
                is_s3_connectivity_error(RuntimeError(r.error_message or "")) for r in failed_rows
            )
            if (
                bool(getattr(settings, "s3_upload_result_json", True))
                and storage.configured()
                and not all_failed_s3_conn
            ):
                report_prefix = _normalize_prefix(settings.s3_prefix) or "pdf-verify/"
                report_key = f"{report_prefix}jobs/{job.id}/batch-report.json"
                report_bytes = json.dumps(batch_report, ensure_ascii=False, indent=2).encode("utf-8")
                storage.upload_bytes(report_key, report_bytes, "application/json")
        except Exception:  # noqa: BLE001
            logger.warning("batch report json upload skipped job=%s", job.id, exc_info=True)
        try:
            from app.services.alert_notify import notify_batch_job_finished

            notify_batch_job_finished(session, settings, job, refreshed, batch_report=batch_report)
        except Exception:  # noqa: BLE001
            logger.warning("batch alert notify skipped", exc_info=True)
        _commit_with_retry(session)
    return job


def _compute_intake_fingerprint(
    storage: S3Storage,
    intake: ContractIntake,
    *,
    strategy_version: str = "",
) -> tuple[str, str]:
    if intake.old_source_kind == "S3":
        old_fp = intake.old_fingerprint or (
            storage.object_fingerprint(intake.old_pdf_key)
            if hasattr(storage, "object_fingerprint")
            else ""
        )
        old_sig = f"S3:{intake.old_pdf_key}:{old_fp}"
        local_old_sha = ""
    else:
        local_old_sha = _sha256_file(Path(intake.old_pdf_key)) if intake.old_pdf_key else ""
        old_sig = f"LOCAL:{intake.old_pdf_key}:{local_old_sha}"
    new_fp = intake.new_fingerprint or (
        storage.object_fingerprint(intake.new_pdf_key)
        if hasattr(storage, "object_fingerprint")
        else ""
    )
    new_sig = f"S3:{intake.new_pdf_key}:{new_fp}"
    payload_str = (
        f"{old_sig}||{new_sig}||strategy:{strategy_version}"
        if strategy_version.startswith("strict:")
        else f"{old_sig}||{new_sig}"
    )
    digest = hashlib.sha256(payload_str.encode("utf-8")).hexdigest()
    return digest, local_old_sha


def _load_latest_verified_fingerprints(
    session: Session,
    policy_nos: list[str],
) -> dict[str, str]:
    """Return latest SUCCESS source_fingerprint per policy_no whose verification record is not deleted."""
    if not policy_nos:
        return {}
    rows = list(
        session.scalars(
            select(BatchJobItemRow)
            .where(
                BatchJobItemRow.policy_no.in_(policy_nos),
                BatchJobItemRow.status == "SUCCESS",
            )
            .order_by(BatchJobItemRow.created_at.desc(), BatchJobItemRow.id.desc())
        ).all()
    )
    latest_by_policy: dict[str, BatchJobItemRow] = {}
    for row in rows:
        if row.policy_no not in latest_by_policy:
            latest_by_policy[row.policy_no] = row
    rec_ids = [r.verification_record_id for r in latest_by_policy.values() if r.verification_record_id]
    deleted_rec_ids: set[str] = set()
    if rec_ids:
        deleted_rec_ids = set(
            session.scalars(
                select(VerificationRecordRow.id).where(
                    VerificationRecordRow.id.in_(rec_ids),
                    VerificationRecordRow.deleted_at.is_not(None),
                )
            ).all()
        )
    result: dict[str, str] = {}
    for pol, row in latest_by_policy.items():
        if row.verification_record_id and row.verification_record_id in deleted_rec_ids:
            continue
        fp = getattr(row, "source_fingerprint", "") or ""
        if fp:
            result[pol] = fp
    return result


def _pipeline_mode(settings: Settings) -> str:
    mode = str(getattr(settings, "batch_pipeline_mode", "qingcloud_local") or "qingcloud_local").strip().lower()
    if mode in {"qingcloud_local", "qingcloud_mysql", "qingcloud_oracle", "legacy_s3_local"}:
        return mode
    return "qingcloud_local"


def _stored_pipeline_mode(job: BatchJobRow, cfg: dict[str, Any]) -> str:
    configured = str(cfg.get("pipelineMode") or "").strip().lower()
    if configured:
        return configured
    source = str(job.source or "").strip().upper()
    return {
        "QINGCLOUD_LOCAL": "qingcloud_local",
        "QINGCLOUD_MYSQL": "qingcloud_mysql",
        "QINGCLOUD_ORACLE": "qingcloud_oracle",
        "QINGCLOUD": "legacy_s3_local",
    }.get(source, "legacy_s3_local")


def _oracle_scan_date(settings: Settings, prefix: str | None, now_local: datetime) -> str:
    raw = (prefix or "").strip().strip("/")
    root = (settings.s3_qingcloud_scan_root or "print-verify/inbound/new-pdf/").strip("/")
    if not raw or raw == root:
        return now_local.strftime("%Y/%m/%d")
    if raw.startswith(root + "/"):
        raw = raw[len(root) + 1:]
    raw = raw.replace("-", "/")
    if re.fullmatch(r"\d{2}/\d{2}", raw):
        raw = f"{now_local.year}/{raw}"
    try:
        return datetime.strptime(raw, "%Y/%m/%d").strftime("%Y/%m/%d")
    except ValueError as exc:
        raise ApiError(400, "validation_error", "Oracle 批量任务前缀须为扫描根目录或完整日期") from exc


def _oracle_verified_fingerprints(session: Session, policy_nos: list[str]) -> dict[str, str]:
    latest: dict[str, str] = {}
    for offset in range(0, len(policy_nos), 500):
        rows = session.execute(
            select(BatchJobItemRow.policy_no, BatchJobItemRow.source_fingerprint)
            .join(VerificationRecordRow, VerificationRecordRow.id == BatchJobItemRow.verification_record_id)
            .where(
                BatchJobItemRow.policy_no.in_(policy_nos[offset:offset + 500]),
                BatchJobItemRow.status == "SUCCESS",
                BatchJobItemRow.new_source_kind == "ORACLE_URL",
                VerificationRecordRow.deleted_at.is_(None),
            )
            .order_by(BatchJobItemRow.finished_at.desc(), BatchJobItemRow.id.desc())
        )
        for policy_no, fingerprint in rows:
            latest.setdefault(policy_no, fingerprint)
    return latest


def _oracle_pair_fingerprint(
    object_identity: str,
    lookup: OraclePolicyLookupResult,
    url: str,
    *,
    strategy_version: str = "",
) -> str:
    if not object_identity:
        return ""
    metadata = [object_identity, lookup.policy_no, url, lookup.selected_rowid, lookup.selected_order_value]
    if strategy_version.startswith("strict:"):
        metadata.append(f"strategy:{strategy_version}")
    return hashlib.sha256(json.dumps(metadata, ensure_ascii=False).encode("utf-8")).hexdigest()


def _qingcloud_cached_paths(session: Session, object_ids: list[str]) -> dict[str, str]:
    paths: dict[str, str] = {}
    for offset in range(0, len(object_ids), 500):
        paths.update(
            session.execute(
                select(QingcloudPdfDownloadRow.object_identity, QingcloudPdfDownloadRow.local_path)
                .where(QingcloudPdfDownloadRow.object_identity.in_(object_ids[offset:offset + 500]))
            ).all()
        )
    return paths


def _local_vendor_verified_fingerprints(session: Session, policy_nos: list[str]) -> dict[str, str]:
    latest: dict[str, str] = {}
    for offset in range(0, len(policy_nos), 500):
        rows = session.execute(
            select(BatchJobItemRow.policy_no, BatchJobItemRow.source_fingerprint)
            .join(VerificationRecordRow, VerificationRecordRow.id == BatchJobItemRow.verification_record_id)
            .where(
                BatchJobItemRow.policy_no.in_(policy_nos[offset:offset + 500]),
                BatchJobItemRow.status == "SUCCESS",
                BatchJobItemRow.old_source_kind == "LOCAL_VENDOR",
                VerificationRecordRow.deleted_at.is_(None),
            )
            .order_by(BatchJobItemRow.finished_at.desc(), BatchJobItemRow.updated_at.desc())
        ).all()
        for pol, fp in rows:
            if pol not in latest and fp:
                latest[pol] = str(fp)
    return latest


def _local_vendor_pair_fingerprint(
    object_identity: str,
    file_size: int,
    mtime_ns: int,
    *,
    strategy_version: str = "",
) -> str:
    if not object_identity or file_size <= 0:
        return ""
    raw = f"local_vendor|{object_identity}|{file_size}|{mtime_ns}"
    if strategy_version.startswith("strict:"):
        raw = f"{raw}|strategy:{strategy_version}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _run_qingcloud_local_scan(
    session: Session,
    storage: S3Storage,
    settings: Settings,
    *,
    job: BatchJobRow,
    prefix: str | None,
    policy_nos: list[str] | None,
    force: bool,
) -> tuple[list[tuple[str, PolicyBundle]], list[BatchJobItemRow], dict[str, list[BatchJobItemRow]], int, dict[str, Any]]:
    """Scan 打印平台 PDF from QingCloud S3 (unchanged) and pair with local 打印商 PDF under VENDOR_PDF_DIR."""
    from app.services.vendor_pdf_loader import (
        check_vendor_pdf_dir,
        lookup_vendor_local_pdf,
        scan_vendor_pdf_index,
    )

    job_id = job.id
    cfg = job.config_json or {}
    job.config_json = {**cfg, "currentStage": "QUERYING_QINGCLOUD"}
    job.updated_at = _now()
    _commit_with_retry(session)
    scan_root = _normalize_prefix(str(cfg.get("s3QingcloudScanRoot") or settings.s3_qingcloud_scan_root)) or "print-verify/inbound/new-pdf/"
    tz_name = str(cfg.get("batchTimezone") or settings.batch_timezone)
    date_layout = str(cfg.get("s3QingcloudDateLayout") or settings.s3_qingcloud_date_layout)
    time_window = parse_batch_time_window_from_config(cfg, default_tz=tz_name)
    if time_window is not None:
        yyyy, mm, dd = time_window.yyyy, time_window.mm, time_window.dd
        artifacts, unreadable_keys, duplicates_by_policy, eff_prefix = collect_qingcloud_date_pdfs(
            storage,
            scan_root,
            target_yyyy=yyyy,
            target_mm=mm,
            target_dd=dd,
            exclude_prefixes=[settings.s3_prefix] if (settings.s3_prefix or "").strip() else None,
            window_start=time_window.window_start,
            window_end=time_window.window_end,
            date_layout=date_layout,
        )
        job.s3_prefix = eff_prefix
    else:
        cutoff = _as_utc(job.started_at or job.created_at).astimezone(_resolve_timezone(tz_name))
        scan_date = str(cfg.get("datePrefix") or _oracle_scan_date(settings, prefix, cutoff))
        yyyy, mm, dd = scan_date.split("/")
        artifacts, unreadable_keys, duplicates_by_policy, _ = collect_qingcloud_date_pdfs(
            storage,
            scan_root,
            target_yyyy=yyyy,
            target_mm=mm,
            target_dd=dd,
            exclude_prefixes=[settings.s3_prefix] if (settings.s3_prefix or "").strip() else None,
            cutoff=cutoff,
            date_layout=date_layout,
        )
    # 批量任务语义：青云对象存储 PDF 为目标文档（new），服务器本地目录 PDF 为基准文档（old）
    new_by_policy = {art.policy_no: art for art in artifacts}

    dir_status = check_vendor_pdf_dir(settings.vendor_pdf_dir)
    if not dir_status.ok:
        raise RuntimeError(dir_status.message)

    waiting_by_policy: dict[str, list[BatchJobItemRow]] = {}
    if not force:
        for row in session.scalars(select(BatchJobItemRow).where(
            BatchJobItemRow.pairing_state == "WAITING_PAIR",
            (
                (BatchJobItemRow.old_source_kind == "LOCAL_VENDOR")
                | BatchJobItemRow.new_source_kind.in_(("LOCAL_VENDOR", "ORACLE_URL"))
            ),
        )):
            if row.policy_no in new_by_policy:
                waiting_by_policy.setdefault(row.policy_no, []).append(row)

    requested_policies: list[str] = []
    if policy_nos:
        seen_pol: set[str] = set()
        for raw_pol in policy_nos:
            cleaned_pol = str(raw_pol or "").strip()
            if cleaned_pol and cleaned_pol not in seen_pol:
                seen_pol.add(cleaned_pol)
                requested_policies.append(cleaned_pol)

    for pol, dup_list in sorted(duplicates_by_policy.items()):
        if requested_policies and pol not in requested_policies:
            continue
        chosen = dup_list[-1]
        add_event(
            session,
            job_id,
            "scan",
            f"{pol} 在青云存在 {len(dup_list)} 份同名目标文档，已按最新文件选取 {chosen.filename}",
            level="warning",
            detail="\n".join(d.filename for d in dup_list),
        )

    created_items: list[BatchJobItemRow] = []
    ready: list[tuple[str, PolicyBundle]] = []
    repaired_targets: dict[str, list[BatchJobItemRow]] = {}
    created = _now()

    if requested_policies:
        candidate_policies = [pol for pol in requested_policies if pol in new_by_policy]
        missing_new_policies = [pol for pol in requested_policies if pol not in new_by_policy]
    else:
        candidate_policies = sorted(new_by_policy)
        missing_new_policies = []

    latest_verified = {} if force else _local_vendor_verified_fingerprints(session, candidate_policies)
    unchanged_skipped = 0

    # [DISABLED - 2026-12-16] 原打印商 PDF 的 Oracle 查询及获取逻辑已注释停用，不删除相关代码以便后续恢复：
    # oracle_results = (
    #     oracle_provider.lookup_policies(candidate_policies) if candidate_policies else {}
    # )
    job.config_json = {
        **(job.config_json if isinstance(job.config_json, dict) else {}),
        "currentStage": "MATCHING_PDF",
        "qingcloudQueriedCount": len(candidate_policies) + (len(unreadable_keys) if not requested_policies else 0),
    }
    job.updated_at = _now()
    _commit_with_retry(session)
    vendor_index = scan_vendor_pdf_index(settings.vendor_pdf_dir)
    vendor_results = {
        pol: lookup_vendor_local_pdf(
            settings.vendor_pdf_dir,
            pol,
            max_size_mb=int(getattr(settings, "pdf_download_max_size_mb", 100)),
            validate_content=False,
            index=vendor_index,
            target_date=(new_by_policy[pol].yyyy, new_by_policy[pol].mm, new_by_policy[pol].dd),
        )
        for pol in candidate_policies
    }
    found_cnt = sum(1 for r in vendor_results.values() if r.status == "OK")
    missing_cnt = sum(1 for r in vendor_results.values() if r.status == "NOT_FOUND")
    err_cnt = sum(1 for r in vendor_results.values() if r.status not in {"OK", "NOT_FOUND"})

    scan_err_clause = (
        f"，不可访问子目录 {len(vendor_index.scan_errors)} 个"
        if vendor_index.scan_errors
        else ""
    )
    add_event(
        session,
        job_id,
        "vendor_local",
        f"服务器基准文档扫描完成（扫描 {vendor_index.scanned_dirs} 个目录，"
        f"共发现 {vendor_index.total_pdf_files} 份 PDF{scan_err_clause}）：待配对 {len(candidate_policies)} 份，"
        f"命中有效基准 PDF {found_cnt} 份，文件不存在 {missing_cnt} 份，异常（权限/冲突/损坏/检索失败）{err_cnt} 份",
        level="warning" if (vendor_index.scan_errors or err_cnt > 0) else "info",
        detail="",
    )

    if not requested_policies:
        for bad_key in unreadable_keys:
            fname = Path(bad_key).name
            bad_policy = f"UNREADABLE-{hashlib.sha1(bad_key.encode('utf-8')).hexdigest()[:8]}"
            item = BatchJobItemRow(
                id=_new_id("BI"),
                job_id=job_id,
                policy_no=bad_policy,
                status="SKIPPED",
                s3_uri=f"inbound://unreadable/{bad_policy}",
                xml_key="",
                old_pdf_key="",
                new_pdf_key=bad_key,
                contract_name=fname[:200],
                old_pdf_name="",
                new_pdf_name=fname[:255],
                skip_reason="UNREADABLE_NAME",
                pairing_state="PAIRED",
                old_source_kind="LOCAL_VENDOR",
                new_source_kind="S3",
                error_message=f"青云目标文件名无法提取保单号：{fname}",
                created_at=created,
                updated_at=created,
                finished_at=created,
            )
            session.add(item)
            created_items.append(item)
            add_event(
                session,
                job_id,
                "scan",
                f"跳过无法识别保单号的目标文件：{fname}",
                item_id=item.id,
                level="warning",
            )

    for missing_pol in missing_new_policies:
        item = BatchJobItemRow(
            id=_new_id("BI"),
            job_id=job_id,
            policy_no=missing_pol,
            status="SKIPPED",
            s3_uri=f"inbound://{yyyy}/{mm}/{dd}/{missing_pol}",
            xml_key="",
            old_pdf_key="",
            new_pdf_key="",
            contract_name=missing_pol[:200],
            skip_reason="MISSING_NEW",
            pairing_state="WAITING_PAIR",
            old_source_kind="LOCAL_VENDOR",
            new_source_kind="S3",
            error_message=f"青云对象存储中未找到文档 {missing_pol} 的目标文档",
            created_at=created,
            updated_at=created,
            finished_at=created,
        )
        session.add(item)
        created_items.append(item)
        add_event(
            session,
            job_id,
            "scan",
            f"{missing_pol} 跳过：青云未找到目标文档",
            item_id=item.id,
            level="warning",
        )

    object_ids = {
        pol: compute_qingcloud_object_identity(
            bucket=settings.s3_bucket,
            object_key=new_by_policy[pol].key,
            etag=new_by_policy[pol].etag,
            file_size=new_by_policy[pol].file_size,
        )
        for pol in candidate_policies
        if new_by_policy[pol].fingerprint
    }
    # 手动全量跑批（force=True）必须实时从青云拉取 PDF，不得复用历史本地下载缓存
    cached_paths = {} if force else _qingcloud_cached_paths(session, list(object_ids.values()))

    for pol in candidate_policies:
        art = new_by_policy[pol]
        vres = vendor_results[pol]
        result_prefix = build_verify_result_prefix(
            settings.s3_prefix, art.yyyy, art.mm, art.dd, pol
        )

        if vres.status == "NOT_FOUND":
            item = BatchJobItemRow(
                id=_new_id("BI"),
                job_id=job_id,
                policy_no=pol,
                status="SKIPPED",
                s3_uri=f"inbound://{art.yyyy}/{art.mm}/{art.dd}/{pol}",
                xml_key="",
                old_pdf_key="",
                new_pdf_key=art.key,
                contract_name=art.filename[:200] or pol,
                old_pdf_name=f"{pol}.pdf"[:255],
                new_pdf_name=art.filename[:255],
                skip_reason="VENDOR_PDF_NOT_FOUND",
                pairing_state="WAITING_PAIR",
                old_source_kind="LOCAL_VENDOR",
                new_source_kind="S3",
                error_message=f"服务器基准文档不存在：{pol}.pdf",
                created_at=created,
                updated_at=created,
                finished_at=created,
            )
            session.add(item)
            created_items.append(item)
            add_event(
                session,
                job_id,
                "vendor_local",
                f"{pol} 跳过：服务器基准文档不存在",
                item_id=item.id,
                level="warning",
            )
            continue

        if vres.status != "OK" or vres.path is None:
            item = BatchJobItemRow(
                id=_new_id("BI"),
                job_id=job_id,
                policy_no=pol,
                status="FAILED",
                s3_uri=result_prefix,
                xml_key="",
                old_pdf_key=str(vres.path or ""),
                new_pdf_key=art.key,
                contract_name=art.filename[:200] or pol,
                old_pdf_name=f"{pol}.pdf"[:255],
                new_pdf_name=art.filename[:255],
                skip_reason="",
                pairing_state="PAIRED",
                old_source_kind="LOCAL_VENDOR",
                new_source_kind="S3",
                error_message=vres.error_message[:2000],
                created_at=created,
                updated_at=created,
                finished_at=created,
            )
            session.add(item)
            created_items.append(item)
            add_event(
                session,
                job_id,
                "vendor_local",
                f"{pol} 失败（{vres.status}）：服务器基准文档异常",
                item_id=item.id,
                level="error",
            )
            continue

        job_sv = str((job.config_json or {}).get("strategyVersion") or "") if isinstance(job.config_json, dict) else ""
        pair_fp = _local_vendor_pair_fingerprint(
            object_ids.get(pol, ""), vres.file_size, vres.mtime_ns, strategy_version=job_sv
        )
        if not force and pair_fp and pair_fp == latest_verified.get(pol):
            unchanged_skipped += 1
            if pol in waiting_by_policy:
                repaired_targets[pol] = waiting_by_policy[pol]
            continue

        item = BatchJobItemRow(
            id=_new_id("BI"),
            job_id=job_id,
            policy_no=pol,
            status="PENDING",
            s3_uri=result_prefix,
            xml_key="",
            old_pdf_key=str(vres.path),
            new_pdf_key=art.key,
            contract_name=art.filename[:200] or pol,
            old_pdf_name=vres.path.name[:255],
            new_pdf_name=art.filename[:255],
            old_sha256="",
            new_sha256="",
            skip_reason="",
            pairing_state="PAIRED",
            old_source_kind="LOCAL_VENDOR",
            new_source_kind="S3",
            new_pdf_local_path=cached_paths.get(object_ids.get(pol, ""), ""),
            qingcloud_object_identity=object_ids.get(pol, ""),
            source_fingerprint=pair_fp,
            error_message="",
            created_at=created,
            updated_at=created,
        )
        session.add(item)
        created_items.append(item)

        if pol in waiting_by_policy:
            repaired_targets[pol] = waiting_by_policy[pol]
            add_event(
                session,
                job_id,
                "vendor_local",
                f"{pol} 历史待配对记录已在服务器基准目录补齐 {vres.path.name}，纳入本轮核对",
                item_id=item.id,
            )

        ready.append(
            (
                item.id,
                PolicyBundle(
                    yyyy=art.yyyy,
                    mm=art.mm,
                    dd=art.dd,
                    policy_no=pol,
                    old_pdf_key=str(vres.path),
                    new_pdf_key=art.key,
                    xml_key=None,
                    hour=art.hh,
                    old_source_kind="LOCAL_VENDOR",
                    new_source_kind="S3",
                    new_pdf_url="",
                    old_fingerprint="",
                    qingcloud_object_identity=object_ids.get(pol, ""),
                    qingcloud_etag=art.etag,
                    qingcloud_file_size=art.file_size,
                    qingcloud_last_modified=art.last_modified,
                    qingcloud_bucket=settings.s3_bucket,
                    qingcloud_local_path=cached_paths.get(object_ids.get(pol, ""), ""),
                ),
            )
        )

    extra_cfg = {
        "pipelineMode": "qingcloud_local",
        "newS3Root": scan_root,
        "vendorPdfDir": vendor_index.directory,
        "vendorScannedDirs": vendor_index.scanned_dirs,
        "vendorTotalPdfFiles": vendor_index.total_pdf_files,
        "vendorScanErrorCount": len(vendor_index.scan_errors),
        "qingcloudQueriedCount": len(candidate_policies) + (len(unreadable_keys) if not requested_policies else 0),
        "pdfMatchedCount": found_cnt,
        "unchangedSkippedCount": unchanged_skipped,
        "vendorFoundCount": found_cnt,
        "vendorMissingCount": missing_cnt,
        "vendorErrorCount": err_cnt,
    }
    return ready, created_items, repaired_targets, unchanged_skipped, extra_cfg


def _run_qingcloud_oracle_scan(
    session: Session,
    storage: S3Storage,
    oracle_provider: OraclePolicyProvider,
    settings: Settings,
    *,
    job: BatchJobRow,
    prefix: str | None,
    policy_nos: list[str] | None,
    force: bool,
) -> tuple[list[tuple[str, PolicyBundle]], list[BatchJobItemRow], dict[str, list[BatchJobItemRow]], int, dict[str, Any]]:
    job_id = job.id
    cfg = job.config_json or {}
    job.config_json = {**cfg, "currentStage": "QUERYING_QINGCLOUD"}
    job.updated_at = _now()
    _commit_with_retry(session)
    scan_root = _normalize_prefix(str(cfg.get("s3QingcloudScanRoot") or settings.s3_qingcloud_scan_root)) or "print-verify/inbound/new-pdf/"
    tz_name = str(cfg.get("batchTimezone") or settings.batch_timezone)
    date_layout = str(cfg.get("s3QingcloudDateLayout") or settings.s3_qingcloud_date_layout)
    time_window = parse_batch_time_window_from_config(cfg, default_tz=tz_name)
    if time_window is not None:
        yyyy, mm, dd = time_window.yyyy, time_window.mm, time_window.dd
        artifacts, unreadable_keys, duplicates_by_policy, eff_prefix = collect_qingcloud_date_pdfs(
            storage,
            scan_root,
            target_yyyy=yyyy,
            target_mm=mm,
            target_dd=dd,
            exclude_prefixes=[settings.s3_prefix] if (settings.s3_prefix or "").strip() else None,
            window_start=time_window.window_start,
            window_end=time_window.window_end,
            date_layout=date_layout,
        )
        job.s3_prefix = eff_prefix
    else:
        cutoff = _as_utc(job.started_at or job.created_at).astimezone(_resolve_timezone(tz_name))
        scan_date = str(cfg.get("datePrefix") or _oracle_scan_date(settings, prefix, cutoff))
        yyyy, mm, dd = scan_date.split("/")
        artifacts, unreadable_keys, duplicates_by_policy, _ = collect_qingcloud_date_pdfs(
            storage,
            scan_root,
            target_yyyy=yyyy,
            target_mm=mm,
            target_dd=dd,
            exclude_prefixes=[settings.s3_prefix] if (settings.s3_prefix or "").strip() else None,
            cutoff=cutoff,
            date_layout=date_layout,
        )
    old_by_policy = {art.policy_no: art for art in artifacts}

    waiting_by_policy: dict[str, list[BatchJobItemRow]] = {}
    if not force:
        for row in session.scalars(select(BatchJobItemRow).where(
            BatchJobItemRow.pairing_state == "WAITING_PAIR",
            BatchJobItemRow.new_source_kind == "ORACLE_URL",
        )):
            if row.policy_no in old_by_policy:
                waiting_by_policy.setdefault(row.policy_no, []).append(row)

    requested_policies: list[str] = []
    if policy_nos:
        seen_pol: set[str] = set()
        for raw_pol in policy_nos:
            cleaned_pol = str(raw_pol or "").strip()
            if cleaned_pol and cleaned_pol not in seen_pol:
                seen_pol.add(cleaned_pol)
                requested_policies.append(cleaned_pol)

    for pol, dup_list in sorted(duplicates_by_policy.items()):
        if requested_policies and pol not in requested_policies:
            continue
        chosen = dup_list[-1]
        add_event(
            session,
            job_id,
            "scan",
            f"{pol} 在青云存在 {len(dup_list)} 份同名基准文档，已按最新路径选取 {chosen.key}",
            level="warning",
            detail="\n".join(d.key for d in dup_list),
        )

    created_items: list[BatchJobItemRow] = []
    ready: list[tuple[str, PolicyBundle]] = []
    repaired_targets: dict[str, list[BatchJobItemRow]] = {}
    created = _now()

    if requested_policies:
        candidate_policies = [pol for pol in requested_policies if pol in old_by_policy]
        missing_old_policies = [pol for pol in requested_policies if pol not in old_by_policy]
    else:
        candidate_policies = sorted(old_by_policy)
        missing_old_policies = []

    latest_verified = {} if force else _oracle_verified_fingerprints(session, candidate_policies)
    unchanged_skipped = 0

    oracle_results = (
        oracle_provider.lookup_policies(candidate_policies) if candidate_policies else {}
    )
    found_cnt = sum(1 for r in oracle_results.values() if r.status == "FOUND")
    missing_cnt = sum(1 for r in oracle_results.values() if r.status in {"NOT_FOUND", "EMPTY_URL"})
    conflict_cnt = sum(1 for r in oracle_results.values() if r.status == "DUPLICATE_CONFLICT")
    dup_resolved_cnt = sum(1 for r in oracle_results.values() if r.duplicate_resolved)

    add_event(
        session,
        job_id,
        "oracle",
        f"Oracle 查询完成（{oracle_target_summary(settings)}）：待查 {len(candidate_policies)} 份，"
        f"命中有效 EDOR_URL {found_cnt} 份，未查到/空URL {missing_cnt} 份，冲突 {conflict_cnt} 份",
    )

    if not requested_policies:
        for bad_key in unreadable_keys:
            fname = Path(bad_key).name
            bad_policy = f"UNREADABLE-{hashlib.sha1(bad_key.encode('utf-8')).hexdigest()[:8]}"
            item = BatchJobItemRow(
                id=_new_id("BI"),
                job_id=job_id,
                policy_no=bad_policy,
                status="SKIPPED",
                s3_uri=f"inbound://unreadable/{bad_policy}",
                xml_key="",
                old_pdf_key=bad_key,
                new_pdf_key="",
                contract_name=fname[:200],
                old_pdf_name=fname[:255],
                new_pdf_name="",
                skip_reason="UNREADABLE_NAME",
                pairing_state="PAIRED",
                old_source_kind="S3",
                new_source_kind="ORACLE_URL",
                error_message=f"青云文件名无法提取保单号：{bad_key}",
                created_at=created,
                updated_at=created,
                finished_at=created,
            )
            session.add(item)
            created_items.append(item)
            add_event(
                session,
                job_id,
                "scan",
                f"跳过无法识别保单号的文件：{bad_key}",
                item_id=item.id,
                level="warning",
            )

    for missing_pol in missing_old_policies:
        item = BatchJobItemRow(
            id=_new_id("BI"),
            job_id=job_id,
            policy_no=missing_pol,
            status="SKIPPED",
            s3_uri=f"inbound://{scan_date}/{missing_pol}",
            xml_key="",
            old_pdf_key="",
            new_pdf_key="",
            contract_name=missing_pol[:200],
            skip_reason="MISSING_OLD",
            pairing_state="WAITING_PAIR",
            old_source_kind="S3",
            new_source_kind="ORACLE_URL",
            error_message=f"青云对象存储 {scan_root} 中未找到文档 {missing_pol} 的基准文档",
            created_at=created,
            updated_at=created,
            finished_at=created,
        )
        session.add(item)
        created_items.append(item)
        add_event(
            session,
            job_id,
            "scan",
            f"{missing_pol} 跳过：青云未找到基准文档",
            item_id=item.id,
            level="warning",
        )

    object_ids = {
        pol: compute_qingcloud_object_identity(
            bucket=settings.s3_bucket, object_key=old_by_policy[pol].key,
            etag=old_by_policy[pol].etag, file_size=old_by_policy[pol].file_size,
        )
        for pol in candidate_policies if old_by_policy[pol].fingerprint
    }
    cached_paths = {} if force else _qingcloud_cached_paths(session, list(object_ids.values()))

    for pol in candidate_policies:
        art = old_by_policy[pol]
        old_fp = art.fingerprint or (
            storage.object_fingerprint(art.key)
            if hasattr(storage, "object_fingerprint")
            else ""
        )
        res = oracle_results.get(pol)
        result_prefix = build_verify_result_prefix(
            settings.s3_prefix, art.yyyy, art.mm, art.dd, pol
        )

        if res is None or res.status in {"NOT_FOUND", "EMPTY_URL"}:
            skip_reason = "ORACLE_NOT_FOUND" if (res is None or res.status == "NOT_FOUND") else "EMPTY_EDOR_URL"
            err_msg = (
                "Oracle PUBDATA.PUB_EMAIL_SEND 未查到对应保单记录，保留待配对"
                if skip_reason == "ORACLE_NOT_FOUND"
                else (res.warning if res else "Oracle 记录中 EDOR_URL 为空，保留待配对")
            )
            item = BatchJobItemRow(
                id=_new_id("BI"),
                job_id=job_id,
                policy_no=pol,
                status="SKIPPED",
                s3_uri=f"inbound://{art.yyyy}/{art.mm}/{art.dd}/{pol}",
                xml_key="",
                old_pdf_key=art.key,
                new_pdf_key="",
                contract_name=art.filename[:200] or pol,
                old_pdf_name=art.filename[:255],
                new_pdf_name="",
                skip_reason=skip_reason,
                pairing_state="WAITING_PAIR",
                old_source_kind="S3",
                new_source_kind="ORACLE_URL",
                oracle_match_count=res.matched_row_count if res else 0,
                error_message=err_msg,
                created_at=created,
                updated_at=created,
                finished_at=created,
            )
            session.add(item)
            created_items.append(item)
            add_event(
                session,
                job_id,
                "oracle",
                f"{pol} 跳过：{err_msg}",
                item_id=item.id,
                level="warning",
            )
            continue

        if res.status == "DUPLICATE_CONFLICT":
            item = BatchJobItemRow(
                id=_new_id("BI"),
                job_id=job_id,
                policy_no=pol,
                status="FAILED",
                s3_uri=result_prefix,
                xml_key="",
                old_pdf_key=art.key,
                new_pdf_key="",
                contract_name=art.filename[:200] or pol,
                old_pdf_name=art.filename[:255],
                new_pdf_name="",
                skip_reason="",
                pairing_state="PAIRED",
                old_source_kind="S3",
                new_source_kind="ORACLE_URL",
                oracle_match_count=res.matched_row_count,
                error_message=res.warning[:2000],
                created_at=created,
                updated_at=created,
                finished_at=created,
            )
            session.add(item)
            created_items.append(item)
            add_event(
                session,
                job_id,
                "oracle",
                f"{pol} 失败：{res.warning}",
                item_id=item.id,
                level="error",
                detail="\n".join(redact_url(u) for u in res.distinct_urls),
            )
            continue

        try:
            validated_url = validate_http_url(res.edor_url)
        except PdfDownloadError as url_exc:
            item = BatchJobItemRow(
                id=_new_id("BI"),
                job_id=job_id,
                policy_no=pol,
                status="FAILED",
                s3_uri=result_prefix,
                xml_key="",
                old_pdf_key=art.key,
                new_pdf_key="",
                contract_name=art.filename[:200] or pol,
                old_pdf_name=art.filename[:255],
                new_pdf_name="",
                skip_reason="",
                pairing_state="PAIRED",
                old_source_kind="S3",
                new_source_kind="ORACLE_URL",
                new_pdf_url=res.edor_url[:2048],
                oracle_match_count=res.matched_row_count,
                error_message=str(url_exc)[:2000],
                created_at=created,
                updated_at=created,
                finished_at=created,
            )
            session.add(item)
            created_items.append(item)
            add_event(
                session,
                job_id,
                "oracle",
                f"{pol} 失败：{url_exc}",
                item_id=item.id,
                level="error",
            )
            continue

        job_sv = str((job.config_json or {}).get("strategyVersion") or "") if isinstance(job.config_json, dict) else ""
        pair_fp = _oracle_pair_fingerprint(
            object_ids.get(pol, ""), res, validated_url, strategy_version=job_sv
        )
        if not force and pair_fp and pair_fp == latest_verified.get(pol):
            unchanged_skipped += 1
            if pol in waiting_by_policy:
                repaired_targets[pol] = waiting_by_policy[pol]
            continue
        item = BatchJobItemRow(
            id=_new_id("BI"),
            job_id=job_id,
            policy_no=pol,
            status="PENDING",
            s3_uri=result_prefix,
            xml_key="",
            old_pdf_key=art.key,
            new_pdf_key="",
            contract_name=art.filename[:200] or pol,
            old_pdf_name=art.filename[:255],
            new_pdf_name=f"{pol}.pdf"[:255],
            old_sha256="",
            new_sha256="",
            skip_reason="",
            pairing_state="PAIRED",
            old_source_kind="S3",
            new_source_kind="ORACLE_URL",
            new_pdf_url=validated_url[:2048],
            oracle_match_count=res.matched_row_count,
            qingcloud_object_identity=object_ids.get(pol, ""),
            source_fingerprint=pair_fp,
            error_message="",
            created_at=created,
            updated_at=created,
        )
        session.add(item)
        created_items.append(item)

        if res.duplicate_resolved:
            add_event(
                session,
                job_id,
                "oracle",
                f"{pol}：{res.warning}",
                item_id=item.id,
                level="warning",
                detail=f"选中 URL: {redact_url(validated_url)}",
            )

        if pol in waiting_by_policy:
            repaired_targets[pol] = waiting_by_policy[pol]
            add_event(
                session,
                job_id,
                "oracle",
                f"{pol} 历史待配对记录已在 Oracle 补齐 EDOR_URL，纳入本轮核对",
                item_id=item.id,
            )

        ready.append(
            (
                item.id,
                PolicyBundle(
                    yyyy=art.yyyy,
                    mm=art.mm,
                    dd=art.dd,
                    policy_no=pol,
                    old_pdf_key=art.key,
                    new_pdf_key="",
                    xml_key=None,
                    hour=art.hh,
                    old_source_kind="S3",
                    new_source_kind="ORACLE_URL",
                    new_pdf_url=validated_url,
                    oracle_match_count=res.matched_row_count,
                    old_fingerprint=old_fp,
                    qingcloud_object_identity=object_ids.get(pol, ""),
                    qingcloud_etag=art.etag,
                    qingcloud_file_size=art.file_size,
                    qingcloud_last_modified=art.last_modified,
                    qingcloud_bucket=settings.s3_bucket,
                    qingcloud_local_path=cached_paths.get(object_ids.get(pol, ""), ""),
                ),
            )
        )

    extra_cfg = {
        "pipelineMode": "qingcloud_oracle",
        "oldS3Root": scan_root,
        "oracleTarget": oracle_target_summary(settings),
        "qingcloudQueriedCount": len(candidate_policies) + (len(unreadable_keys) if not requested_policies else 0),
        "pdfMatchedCount": found_cnt,
        "unchangedSkippedCount": unchanged_skipped,
        "oracleFoundCount": found_cnt,
        "oracleMissingCount": missing_cnt,
        "oracleDuplicateCount": dup_resolved_cnt,
        "oracleConflictCount": conflict_cnt,
    }
    return ready, created_items, repaired_targets, unchanged_skipped, extra_cfg


def _format_scan_failure_summary(exc: BaseException, settings: Settings) -> tuple[str, str]:
    """Return (error_summary, event_message) with actionable S3 diagnostics when applicable."""
    err_code, diag_msg, is_conn = classify_s3_error(
        exc,
        endpoint=settings.s3_endpoint_url,
        bucket=settings.s3_bucket,
    )
    if is_conn or err_code in {"S3_AUTH_ERROR", "S3_BUCKET_NOT_FOUND"}:
        return diag_msg[:2000], f"青云对象存储访问失败（{err_code}）：{diag_msg[:220]}"
    raw = str(exc or "").strip() or type(exc).__name__
    return raw[:2000], f"扫描或数据源查询失败：{raw[:220]}"


def _run_qingcloud_mysql_scan(
    session: Session,
    storage: S3Storage,
    pub_email_provider: PubEmailSendProvider,
    settings: Settings,
    *,
    job: BatchJobRow,
    prefix: str | None,
    policy_nos: list[str] | None,
    force: bool,
) -> tuple[list[tuple[str, PolicyBundle]], list[BatchJobItemRow], dict[str, list[BatchJobItemRow]], int, dict[str, Any]]:
    job_id = job.id
    cfg = job.config_json if isinstance(job.config_json, dict) else {}
    tz_name = str(cfg.get("batchTimezone") or settings.batch_timezone)
    date_layout = str(cfg.get("s3QingcloudDateLayout") or settings.s3_qingcloud_date_layout)
    tz = _resolve_timezone(tz_name)
    now_local = datetime.now(tz)
    time_window = parse_batch_time_window_from_config(cfg, default_tz=tz_name)
    if time_window is not None:
        target_yyyy, target_mm, target_dd = time_window.yyyy, time_window.mm, time_window.dd
    else:
        target_yyyy = f"{now_local.year:04d}"
        target_mm = f"{now_local.month:02d}"
        target_dd = f"{now_local.day:02d}"
    scan_root = _normalize_prefix(str(cfg.get("s3QingcloudScanRoot") or settings.s3_qingcloud_scan_root)) or "print-verify/inbound/new-pdf/"
    exclude_prefixes = [settings.s3_prefix] if (settings.s3_prefix or "").strip() else None

    artifacts, unreadable_keys, duplicates_by_policy, eff_prefix = collect_qingcloud_date_pdfs(
        storage,
        scan_root,
        target_yyyy=target_yyyy,
        target_mm=target_mm,
        target_dd=target_dd,
        explicit_prefix=None if time_window is not None else prefix,
        exclude_prefixes=exclude_prefixes,
        window_start=time_window.window_start if time_window is not None else None,
        window_end=time_window.window_end if time_window is not None else None,
        date_layout=date_layout,
    )
    job.s3_prefix = eff_prefix
    old_by_policy: dict[str, HourlyArtifact] = {art.policy_no: art for art in artifacts}

    # Load historical WAITING_PAIR items waiting on MySQL pub_email_send repair.
    waiting_rows = (
        []
        if force
        else list(
            session.scalars(
                select(BatchJobItemRow)
                .where(BatchJobItemRow.pairing_state == "WAITING_PAIR")
                .order_by(BatchJobItemRow.created_at.desc())
            ).all()
        )
    )
    waiting_by_policy: dict[str, list[BatchJobItemRow]] = {}
    for w in waiting_rows:
        waiting_by_policy.setdefault(w.policy_no, []).append(w)

    for pol, hist_items in waiting_by_policy.items():
        if pol in old_by_policy:
            continue
        for hist in hist_items:
            if (
                hist.old_pdf_key
                and getattr(hist, "old_source_kind", "S3") == "S3"
                and storage.exists(hist.old_pdf_key)
            ):
                m = _S3_URI_DATE_RE.search(hist.s3_uri or "")
                yyyy = m.group("yyyy") if m else target_yyyy
                mm = m.group("mm") if m else target_mm
                dd = m.group("dd") if m else target_dd
                fp = (
                    storage.object_fingerprint(hist.old_pdf_key)
                    if hasattr(storage, "object_fingerprint")
                    else ""
                )
                etag, size_val = "", 0
                if ":" in fp:
                    etag, size_raw = fp.rsplit(":", 1)
                    size_val = int(size_raw) if size_raw.isdigit() else 0
                old_by_policy[pol] = HourlyArtifact(
                    channel="old-pdf",
                    yyyy=yyyy,
                    mm=mm,
                    dd=dd,
                    hh="00",
                    policy_no=pol,
                    key=hist.old_pdf_key,
                    filename=hist.old_pdf_name or Path(hist.old_pdf_key).name,
                    fingerprint=fp,
                    etag=etag,
                    file_size=size_val,
                )
                break

    requested_policies: list[str] = []
    if policy_nos:
        seen_pol: set[str] = set()
        for raw_pol in policy_nos:
            cleaned_pol = str(raw_pol or "").strip()
            if cleaned_pol and cleaned_pol not in seen_pol:
                seen_pol.add(cleaned_pol)
                requested_policies.append(cleaned_pol)

    for pol, dup_list in sorted(duplicates_by_policy.items()):
        if requested_policies and pol not in requested_policies:
            continue
        chosen = dup_list[-1]
        add_event(
            session,
            job_id,
            "scan",
            f"{pol} 在青云 {eff_prefix} 存在 {len(dup_list)} 份同名基准文档，已按最新路径选取 {chosen.key}",
            level="warning",
            detail="\n".join(d.key for d in dup_list),
        )

    created_items: list[BatchJobItemRow] = []
    ready: list[tuple[str, PolicyBundle]] = []
    repaired_targets: dict[str, list[BatchJobItemRow]] = {}
    created = _now()

    if requested_policies:
        candidate_policies = [pol for pol in requested_policies if pol in old_by_policy]
        missing_old_policies = [pol for pol in requested_policies if pol not in old_by_policy]
    else:
        candidate_policies = sorted(old_by_policy)
        missing_old_policies = []

    obj_id_by_policy: dict[str, str] = {}
    for pol in candidate_policies:
        art = old_by_policy[pol]
        etag = art.etag
        fsize = art.file_size
        if not etag and not fsize and art.fingerprint and ":" in art.fingerprint:
            etag, size_raw = art.fingerprint.rsplit(":", 1)
            fsize = int(size_raw) if size_raw.isdigit() else 0
        obj_id_by_policy[pol] = compute_qingcloud_object_identity(
            bucket=settings.s3_bucket,
            object_key=art.key,
            etag=etag,
            file_size=fsize,
        )

    cached_downloads_by_id: dict[str, QingcloudPdfDownloadRow] = {}
    all_obj_ids = list({oid for oid in obj_id_by_policy.values() if oid})
    if all_obj_ids:
        dl_rows = list(
            session.scalars(
                select(QingcloudPdfDownloadRow).where(
                    QingcloudPdfDownloadRow.object_identity.in_(all_obj_ids)
                )
            ).all()
        )
        for dl_row in dl_rows:
            cached_downloads_by_id[dl_row.object_identity] = dl_row

    email_results = (
        pub_email_provider.lookup_policies(candidate_policies) if candidate_policies else {}
    )
    found_cnt = sum(1 for r in email_results.values() if r.status == "FOUND")
    missing_cnt = sum(1 for r in email_results.values() if r.status in {"NOT_FOUND", "EMPTY_URL"})
    conflict_cnt = sum(1 for r in email_results.values() if r.status == "DUPLICATE_CONFLICT")
    dup_resolved_cnt = sum(1 for r in email_results.values() if r.duplicate_resolved)

    add_event(
        session,
        job_id,
        "mysql",
        f"MySQL pub_email_send 查询完成（{pub_email_target_summary(settings)}）：待查 {len(candidate_policies)} 份，"
        f"命中有效 EDOR_URL {found_cnt} 份，未查到/空URL {missing_cnt} 份，冲突 {conflict_cnt} 份",
    )

    latest_verified_fps = (
        {} if force else _load_latest_verified_fingerprints(session, candidate_policies)
    )
    already_downloaded_skipped = 0

    if not requested_policies:
        for bad_key in unreadable_keys:
            fname = Path(bad_key).name
            bad_policy = f"UNREADABLE-{hashlib.sha1(bad_key.encode('utf-8')).hexdigest()[:8]}"
            item = BatchJobItemRow(
                id=_new_id("BI"),
                job_id=job_id,
                policy_no=bad_policy,
                status="SKIPPED",
                s3_uri=f"inbound://unreadable/{bad_policy}",
                xml_key="",
                old_pdf_key=bad_key,
                new_pdf_key="",
                contract_name=fname[:200],
                old_pdf_name=fname[:255],
                new_pdf_name="",
                skip_reason="UNREADABLE_NAME",
                pairing_state="PAIRED",
                old_source_kind="S3",
                new_source_kind="MYSQL_URL",
                error_message=f"青云文件名无法提取保单号：{bad_key}",
                created_at=created,
                updated_at=created,
                finished_at=created,
            )
            session.add(item)
            created_items.append(item)
            add_event(
                session,
                job_id,
                "scan",
                f"跳过无法识别保单号的文件：{bad_key}",
                item_id=item.id,
                level="warning",
            )

    for missing_pol in missing_old_policies:
        item = BatchJobItemRow(
            id=_new_id("BI"),
            job_id=job_id,
            policy_no=missing_pol,
            status="SKIPPED",
            s3_uri=f"inbound://{target_yyyy}/{target_mm}/{target_dd}/{missing_pol}",
            xml_key="",
            old_pdf_key="",
            new_pdf_key="",
            contract_name=missing_pol[:200],
            skip_reason="MISSING_OLD",
            pairing_state="WAITING_PAIR",
            old_source_kind="S3",
            new_source_kind="MYSQL_URL",
            error_message=f"青云对象存储 {eff_prefix} 中未找到文档 {missing_pol} 的基准文档",
            created_at=created,
            updated_at=created,
            finished_at=created,
        )
        session.add(item)
        created_items.append(item)
        add_event(
            session,
            job_id,
            "scan",
            f"{missing_pol} 跳过：青云未找到基准文档",
            item_id=item.id,
            level="warning",
        )

    for pol in candidate_policies:
        art = old_by_policy[pol]
        obj_id = obj_id_by_policy[pol]
        old_fp = art.fingerprint or (
            storage.object_fingerprint(art.key)
            if hasattr(storage, "object_fingerprint")
            else ""
        )
        res = email_results.get(pol)
        result_prefix = build_verify_result_prefix(
            settings.s3_prefix, art.yyyy, art.mm, art.dd, pol
        )

        if res is None or res.status in {"NOT_FOUND", "EMPTY_URL"}:
            skip_reason = (
                "PUB_EMAIL_NOT_FOUND"
                if (res is None or res.status == "NOT_FOUND")
                else "PUB_EMAIL_EMPTY_URL"
            )
            err_msg = (
                "MySQL pub_email_send 未查到对应保单记录，保留待配对"
                if skip_reason == "PUB_EMAIL_NOT_FOUND"
                else (res.warning if res else "MySQL pub_email_send 记录中 EDOR_URL 为空，保留待配对")
            )
            item = BatchJobItemRow(
                id=_new_id("BI"),
                job_id=job_id,
                policy_no=pol,
                status="SKIPPED",
                s3_uri=f"inbound://{art.yyyy}/{art.mm}/{art.dd}/{pol}",
                xml_key="",
                old_pdf_key=art.key,
                new_pdf_key="",
                contract_name=art.filename[:200] or pol,
                old_pdf_name=art.filename[:255],
                new_pdf_name="",
                skip_reason=skip_reason,
                pairing_state="WAITING_PAIR",
                old_source_kind="S3",
                new_source_kind="MYSQL_URL",
                oracle_match_count=res.matched_row_count if res else 0,
                qingcloud_object_identity=obj_id,
                error_message=err_msg,
                created_at=created,
                updated_at=created,
                finished_at=created,
            )
            session.add(item)
            created_items.append(item)
            add_event(
                session,
                job_id,
                "mysql",
                f"{pol} 跳过：{err_msg}",
                item_id=item.id,
                level="warning",
            )
            continue

        if res.status == "DUPLICATE_CONFLICT":
            item = BatchJobItemRow(
                id=_new_id("BI"),
                job_id=job_id,
                policy_no=pol,
                status="FAILED",
                s3_uri=result_prefix,
                xml_key="",
                old_pdf_key=art.key,
                new_pdf_key="",
                contract_name=art.filename[:200] or pol,
                old_pdf_name=art.filename[:255],
                new_pdf_name="",
                skip_reason="",
                pairing_state="PAIRED",
                old_source_kind="S3",
                new_source_kind="MYSQL_URL",
                oracle_match_count=res.matched_row_count,
                qingcloud_object_identity=obj_id,
                error_message=res.warning[:2000],
                created_at=created,
                updated_at=created,
                finished_at=created,
            )
            session.add(item)
            created_items.append(item)
            add_event(
                session,
                job_id,
                "mysql",
                f"{pol} 失败：{res.warning}",
                item_id=item.id,
                level="error",
                detail="\n".join(redact_url(u) for u in res.distinct_urls),
            )
            continue

        try:
            validated_url = validate_http_url(res.edor_url)
        except PdfDownloadError as url_exc:
            item = BatchJobItemRow(
                id=_new_id("BI"),
                job_id=job_id,
                policy_no=pol,
                status="FAILED",
                s3_uri=result_prefix,
                xml_key="",
                old_pdf_key=art.key,
                new_pdf_key="",
                contract_name=art.filename[:200] or pol,
                old_pdf_name=art.filename[:255],
                new_pdf_name="",
                skip_reason="",
                pairing_state="PAIRED",
                old_source_kind="S3",
                new_source_kind="MYSQL_URL",
                new_pdf_url=res.edor_url[:2048],
                oracle_match_count=res.matched_row_count,
                qingcloud_object_identity=obj_id,
                error_message=str(url_exc)[:2000],
                created_at=created,
                updated_at=created,
                finished_at=created,
            )
            session.add(item)
            created_items.append(item)
            add_event(
                session,
                job_id,
                "mysql",
                f"{pol} 失败：{url_exc}",
                item_id=item.id,
                level="error",
            )
            continue

        pair_fp = hashlib.sha256(
            f"QC:{obj_id}||MYSQL:{pol}:{validated_url}".encode("utf-8")
        ).hexdigest()
        if not force and latest_verified_fps.get(pol) == pair_fp:
            already_downloaded_skipped += 1
            if pol in waiting_by_policy:
                repaired_targets[pol] = waiting_by_policy[pol]
            continue

        cached_row = None if force else cached_downloads_by_id.get(obj_id)
        cached_local_path = ""
        if (
            cached_row is not None
            and cached_row.status == "DOWNLOADED"
            and cached_row.local_path
            and Path(cached_row.local_path).is_file()
        ):
            cached_local_path = cached_row.local_path

        item = BatchJobItemRow(
            id=_new_id("BI"),
            job_id=job_id,
            policy_no=pol,
            status="PENDING",
            s3_uri=result_prefix,
            xml_key="",
            old_pdf_key=art.key,
            new_pdf_key="",
            contract_name=art.filename[:200] or pol,
            old_pdf_name=art.filename[:255],
            new_pdf_name=f"{pol}.pdf"[:255],
            old_sha256="",
            new_sha256="",
            skip_reason="",
            pairing_state="PAIRED",
            old_source_kind="S3",
            new_source_kind="MYSQL_URL",
            new_pdf_url=validated_url[:2048],
            oracle_match_count=res.matched_row_count,
            source_fingerprint=pair_fp,
            qingcloud_object_identity=obj_id,
            qingcloud_local_path=cached_local_path,
            qingcloud_reused=1 if cached_local_path else 0,
            error_message="",
            created_at=created,
            updated_at=created,
        )
        session.add(item)
        created_items.append(item)

        if res.duplicate_resolved:
            add_event(
                session,
                job_id,
                "mysql",
                f"{pol}：{res.warning}",
                item_id=item.id,
                level="warning",
                detail=f"选中 URL: {redact_url(validated_url)}",
            )

        if pol in waiting_by_policy:
            repaired_targets[pol] = waiting_by_policy[pol]
            add_event(
                session,
                job_id,
                "mysql",
                f"{pol} 历史待配对记录已在 MySQL pub_email_send 补齐 EDOR_URL，纳入本轮核对",
                item_id=item.id,
            )

        ready.append(
            (
                item.id,
                PolicyBundle(
                    yyyy=art.yyyy,
                    mm=art.mm,
                    dd=art.dd,
                    policy_no=pol,
                    old_pdf_key=art.key,
                    new_pdf_key="",
                    xml_key=None,
                    hour=art.hh,
                    old_source_kind="S3",
                    new_source_kind="MYSQL_URL",
                    new_pdf_url=validated_url,
                    oracle_match_count=res.matched_row_count,
                    old_fingerprint=old_fp,
                    qingcloud_object_identity=obj_id,
                    qingcloud_etag=art.etag,
                    qingcloud_file_size=art.file_size,
                    qingcloud_last_modified=art.last_modified,
                    qingcloud_bucket=settings.s3_bucket,
                    qingcloud_local_path=cached_local_path,
                ),
            )
        )

    extra_cfg = {
        "pipelineMode": "qingcloud_mysql",
        "s3QingcloudScanRoot": scan_root,
        "effectiveScanPrefix": eff_prefix,
        "pubEmailTarget": pub_email_target_summary(settings),
        "qingcloudQueriedCount": len(candidate_policies) + (len(unreadable_keys) if not requested_policies else 0),
        "pdfMatchedCount": found_cnt,
        "alreadyDownloadedSkippedCount": already_downloaded_skipped,
        "unchangedSkippedCount": already_downloaded_skipped,
        "pubEmailFoundCount": found_cnt,
        "pubEmailMissingCount": missing_cnt,
        "pubEmailDuplicateCount": dup_resolved_cnt,
        "pubEmailConflictCount": conflict_cnt,
    }
    return ready, created_items, repaired_targets, already_downloaded_skipped, extra_cfg


def _mark_scan_stage_failed(
    session: Session,
    settings: Settings,
    job: BatchJobRow,
    exc: BaseException,
) -> BatchJobRow:
    summary, event_msg = _format_scan_failure_summary(exc, settings)
    session.rollback()
    with _sqlite_write_guard(session):
        transition_job_status(job, "FAILED")
        job.error_summary = summary
        job.config_json = {
            **(job.config_json if isinstance(job.config_json, dict) else {}),
            "currentStage": "FAILED",
        }
        finished = _now()
        job.finished_at = finished
        job.updated_at = finished
        job.progress = 0
        if job.started_at is not None:
            job.duration_ms = max(
                0, int((finished - _as_utc(job.started_at)).total_seconds() * 1000)
            )
        add_event(
            session,
            job.id,
            "scan",
            event_msg,
            level="error",
            detail=traceback.format_exc(),
        )
        try:
            from app.services.alert_notify import notify_batch_scan_failed

            notify_batch_scan_failed(session, settings, job)
        except Exception:  # noqa: BLE001
            logger.warning("batch scan alert notify skipped", exc_info=True)
        _commit_with_retry(session)
    return job


def _scan_and_execute_job(
    session: Session,
    storage: S3Storage,
    settings: Settings,
    *,
    job_id: str,
    pipeline_mode: str,
    prefix: str | None,
    date_prefix: str,
    old_source_kind: str,
    old_s3_root: str,
    oracle_provider: OraclePolicyProvider | None,
    pub_email_provider: PubEmailSendProvider | None,
    policy_nos: list[str] | None,
    force: bool,
    session_factory: sessionmaker | None,
) -> BatchJobRow:
    job = session.get(BatchJobRow, job_id)
    if job is None:
        raise ValueError(f"missing batch job {job_id}")

    if pipeline_mode == "qingcloud_mysql":
        active_pub_email = pub_email_provider or build_pub_email_provider(
            settings, engine=session.get_bind()
        )
        try:
            with _job_heartbeat(session_factory, job_id):
                ready, created_items, repaired_targets, skipped_cnt, extra_cfg = (
                    _run_qingcloud_mysql_scan(
                        session,
                        storage,
                        active_pub_email,
                        settings,
                        job=job,
                        prefix=prefix,
                        policy_nos=policy_nos,
                        force=force,
                    )
                )
        except Exception as exc:  # noqa: BLE001
            return _mark_scan_stage_failed(session, settings, job, exc)

        with _sqlite_write_guard(session):
            created = _now()
            for _pol, old_items in repaired_targets.items():
                for hist in old_items:
                    hist.pairing_state = "REPAIRED"
                    hist.repaired_by_job_id = job_id
                    hist.updated_at = created
            job.config_json = {
                **(job.config_json if isinstance(job.config_json, dict) else {}),
                **extra_cfg,
            }
            summarize_counts_only(job, created_items)
            job.updated_at = _now()
            total_scanned = len(created_items) + skipped_cnt
            win_cfg = job.config_json if isinstance(job.config_json, dict) else {}
            win_desc = (
                f"（时间范围 {win_cfg.get('businessDate')} {win_cfg.get('startTime')}-{win_cfg.get('endTime')} "
                f"{win_cfg.get('batchTimezone') or settings.batch_timezone}）"
                if win_cfg.get("businessDate") and win_cfg.get("endTime")
                else ""
            )
            if total_scanned == 0:
                scan_message = f"本次扫描 {job.s3_prefix}{win_desc} 没有可比对的电子保单"
            elif not created_items and skipped_cnt > 0:
                scan_message = (
                    f"扫描完成（青云 {job.s3_prefix}{win_desc} + MySQL pub_email_send），共扫描 {total_scanned} 份，"
                    f"全部未变更且已核对（自动跳过 {skipped_cnt} 份，0 次 S3 下载），无需重复比对"
                )
            else:
                skip_clause = f"，自动跳过未变更已核对 {skipped_cnt} 份" if skipped_cnt > 0 else ""
                scan_message = (
                    f"扫描完成（青云 {job.s3_prefix}{win_desc} + MySQL pub_email_send），共扫描 {total_scanned} 份"
                    f"{skip_clause}，其中 {len(ready)} 份进入比对"
                )
            add_event(session, job_id, "scan", scan_message)
            _commit_with_retry(session)

        return _execute_ready_bundles(
            session,
            storage,
            settings,
            job_id=job_id,
            ready=ready,
            session_factory=session_factory,
        )

    if pipeline_mode == "qingcloud_local":
        try:
            with _job_heartbeat(session_factory, job_id):
                ready, created_items, repaired_targets, unchanged_skipped, extra_cfg = (
                    _run_qingcloud_local_scan(
                        session,
                        storage,
                        settings,
                        job=job,
                        prefix=prefix,
                        policy_nos=policy_nos,
                        force=force,
                    )
                )
        except Exception as exc:  # noqa: BLE001
            return _mark_scan_stage_failed(session, settings, job, exc)

        with _sqlite_write_guard(session):
            created = _now()
            for _pol, old_items in repaired_targets.items():
                for hist in old_items:
                    hist.pairing_state = "REPAIRED"
                    hist.repaired_by_job_id = job_id
                    hist.updated_at = created

            job.config_json = {
                **(job.config_json if isinstance(job.config_json, dict) else {}),
                **extra_cfg,
                "currentStage": "COMPARING" if ready else "QUERYING_QINGCLOUD",
            }
            summarize_counts_only(job, created_items)
            job.updated_at = _now()
            total_scanned = len(created_items) + unchanged_skipped
            win_cfg = job.config_json if isinstance(job.config_json, dict) else {}
            win_desc = (
                f"（时间范围 {win_cfg.get('businessDate')} {win_cfg.get('startTime')}-{win_cfg.get('endTime')} "
                f"{win_cfg.get('batchTimezone') or settings.batch_timezone}）"
                if win_cfg.get("businessDate") and win_cfg.get("endTime")
                else ""
            )
            if total_scanned == 0:
                scan_message = f"本次扫描{win_desc}没有合同"
            elif not created_items and unchanged_skipped > 0:
                scan_message = (
                    f"扫描完成（青云打印平台 PDF{win_desc} + 本地打印商目录），共扫描 {total_scanned} 份，"
                    f"全部未变更且已核对（自动跳过 {unchanged_skipped} 份），无需重复比对"
                )
            else:
                skip_clause = f"，自动跳过未变更已核对 {unchanged_skipped} 份" if unchanged_skipped > 0 else ""
                scan_message = (
                    f"扫描完成（青云打印平台 PDF{win_desc} + 本地打印商目录），共扫描 {total_scanned} 份"
                    f"{skip_clause}，其中 {len(ready)} 份进入比对"
                )
            add_event(session, job_id, "scan", scan_message)
            _commit_with_retry(session)

        return _execute_ready_bundles(
            session,
            storage,
            settings,
            job_id=job_id,
            ready=ready,
            session_factory=session_factory,
        )

    if pipeline_mode == "qingcloud_oracle":
        active_oracle = oracle_provider or build_oracle_provider(settings)
        try:
            with _job_heartbeat(session_factory, job_id):
                ready, created_items, repaired_targets, unchanged_skipped, extra_cfg = (
                    _run_qingcloud_oracle_scan(
                        session,
                        storage,
                        active_oracle,
                        settings,
                        job=job,
                        prefix=prefix,
                        policy_nos=policy_nos,
                        force=force,
                    )
                )
        except Exception as exc:  # noqa: BLE001
            return _mark_scan_stage_failed(session, settings, job, exc)

        with _sqlite_write_guard(session):
            created = _now()
            for _pol, old_items in repaired_targets.items():
                for hist in old_items:
                    hist.pairing_state = "REPAIRED"
                    hist.repaired_by_job_id = job_id
                    hist.updated_at = created

            job.config_json = {
                **(job.config_json if isinstance(job.config_json, dict) else {}),
                **extra_cfg,
                "currentStage": "COMPARING" if ready else "QUERYING_QINGCLOUD",
            }
            summarize_counts_only(job, created_items)
            job.updated_at = _now()
            total_scanned = len(created_items) + unchanged_skipped
            win_cfg = job.config_json if isinstance(job.config_json, dict) else {}
            win_desc = (
                f"（时间范围 {win_cfg.get('businessDate')} {win_cfg.get('startTime')}-{win_cfg.get('endTime')} "
                f"{win_cfg.get('batchTimezone') or settings.batch_timezone}）"
                if win_cfg.get("businessDate") and win_cfg.get("endTime")
                else ""
            )
            if total_scanned == 0:
                scan_message = f"本次扫描{win_desc}没有合同"
            elif not created_items and unchanged_skipped > 0:
                scan_message = (
                    f"扫描完成（青云旧件{win_desc} + Oracle EDOR_URL），共扫描 {total_scanned} 份，"
                    f"全部未变更且已核对（自动跳过 {unchanged_skipped} 份），无需重复比对"
                )
            else:
                skip_clause = f"，自动跳过未变更已核对 {unchanged_skipped} 份" if unchanged_skipped > 0 else ""
                scan_message = (
                    f"扫描完成（青云旧件{win_desc} + Oracle EDOR_URL），共扫描 {total_scanned} 份"
                    f"{skip_clause}，其中 {len(ready)} 份进入下载与比对"
                )
            add_event(session, job_id, "scan", scan_message)
            _commit_with_retry(session)

        return _execute_ready_bundles(
            session,
            storage,
            settings,
            job_id=job_id,
            ready=ready,
            session_factory=session_factory,
        )

    # legacy_s3_local
    try:
        with _job_heartbeat(session_factory, job_id):
            new_artifacts = collect_day_artifacts(
                storage,
                settings,
                date_prefix,
                exclude_prefixes=[old_s3_root] if old_s3_root else None,
            )
            if old_source_kind == "S3":
                s3_olds = collect_day_old_artifacts(storage, old_s3_root, date_prefix)
                local_olds: list[LocalOldPdf] = []
            else:
                local_olds = scan_local_old_pdfs(Path(settings.old_contract_dir))
                s3_olds = []
            if force:
                # 手动强制全量重跑仅针对本次设定范围，不混入跨批待配对历史项，也不改写历史记录状态
                intakes = intake_contracts(
                    new_artifacts,
                    local_olds,
                    s3_olds=s3_olds,
                    old_source_kind=old_source_kind,
                )
                repaired_targets = {}
            else:
                intakes, repaired_targets = _merge_waiting_pairs(
                    session,
                    storage,
                    settings,
                    job_id=job_id,
                    new_artifacts=new_artifacts,
                    local_olds=local_olds,
                    s3_olds=s3_olds,
                    old_source_kind=old_source_kind,
                    old_s3_root=old_s3_root,
                )
    except Exception as exc:  # noqa: BLE001
        return _mark_scan_stage_failed(session, settings, job, exc)

    ready = []
    created_items = []
    created = _now()
    paired_policies = [it.policy_no for it in intakes if not it.skip_reason]
    latest_verified_fps = {} if force else _load_latest_verified_fingerprints(session, paired_policies)
    unchanged_skipped = 0

    with _sqlite_write_guard(session):
        for intake in intakes:
            skipped = bool(intake.skip_reason)
            is_waiting = intake.skip_reason in {"MISSING_NEW", "MISSING_OLD"}
            pair_fp = ""
            local_old_sha = ""
            if not skipped:
                job_sv = str((job.config_json or {}).get("strategyVersion") or "") if isinstance(job.config_json, dict) else ""
                pair_fp, local_old_sha = _compute_intake_fingerprint(storage, intake, strategy_version=job_sv)
                if not force and pair_fp and latest_verified_fps.get(intake.policy_no) == pair_fp:
                    unchanged_skipped += 1
                    continue
            elif intake.old_pdf_key and intake.old_source_kind != "S3":
                local_old_sha = _sha256_file(Path(intake.old_pdf_key))

            item_s3_uri = (
                f"inbound://{intake.yyyy}/{intake.mm}/{intake.dd}/{intake.policy_no}"
                if skipped
                else build_verify_result_prefix(
                    settings.s3_prefix, intake.yyyy, intake.mm, intake.dd, intake.policy_no
                )
            )
            item = BatchJobItemRow(
                id=_new_id("BI"),
                job_id=job_id,
                policy_no=intake.policy_no,
                status="SKIPPED" if skipped else "PENDING",
                s3_uri=item_s3_uri,
                xml_key="",
                old_pdf_key=intake.old_pdf_key,
                new_pdf_key=intake.new_pdf_key,
                contract_name=intake.old_name or intake.new_name or intake.policy_no,
                old_pdf_name=intake.old_name,
                new_pdf_name=intake.new_name,
                old_sha256=local_old_sha,
                new_sha256="",
                skip_reason=intake.skip_reason,
                pairing_state="WAITING_PAIR" if is_waiting else "PAIRED",
                old_source_kind=intake.old_source_kind,
                source_fingerprint=pair_fp,
                error_message=(
                    "缺少新合同，保留待配对"
                    if intake.skip_reason == "MISSING_NEW"
                    else "缺少旧合同，保留待配对"
                    if intake.skip_reason == "MISSING_OLD"
                    else ""
                ),
                created_at=created,
                updated_at=created,
                finished_at=created if skipped else None,
            )
            session.add(item)
            created_items.append(item)
            if skipped:
                add_event(
                    session,
                    job_id,
                    "item",
                    f"{intake.policy_no} 跳过：{item.error_message}",
                    item_id=item.id,
                    level="warning",
                )
            else:
                ready.append(
                    (
                        item.id,
                        PolicyBundle(
                            yyyy=intake.yyyy,
                            mm=intake.mm,
                            dd=intake.dd,
                            policy_no=intake.policy_no,
                            old_pdf_key=intake.old_pdf_key,
                            new_pdf_key=intake.new_pdf_key,
                            xml_key=None,
                            hour=intake.hour,
                            old_source_kind=intake.old_source_kind,
                        ),
                    )
                )

        for _pol, old_items in repaired_targets.items():
            for hist in old_items:
                hist.pairing_state = "REPAIRED"
                hist.repaired_by_job_id = job_id
                hist.updated_at = created

        job.config_json = {
            **(job.config_json if isinstance(job.config_json, dict) else {}),
            "qingcloudQueriedCount": len(intakes),
            "pdfMatchedCount": len(paired_policies),
            "unchangedSkippedCount": unchanged_skipped,
            "currentStage": "COMPARING" if ready else "QUERYING_QINGCLOUD",
        }
        summarize_counts_only(job, created_items)
        job.updated_at = _now()
        if not intakes:
            scan_message = "本次扫描没有合同"
        elif not created_items and unchanged_skipped > 0:
            scan_message = (
                f"扫描完成（旧件来源：{'青云对象存储' if old_source_kind == 'S3' else '本地目录'}），"
                f"共扫描 {len(intakes)} 份，全部未变更且已核对（自动跳过 {unchanged_skipped} 份），无需重复比对"
            )
        else:
            skip_clause = f"，自动跳过未变更已核对 {unchanged_skipped} 份" if unchanged_skipped > 0 else ""
            scan_message = (
                f"扫描完成（旧件来源：{'青云对象存储' if old_source_kind == 'S3' else '本地目录'}），"
                f"共扫描 {len(intakes)} 份{skip_clause}，其中 {len(ready)} 份进入比对"
            )
        add_event(session, job_id, "scan", scan_message)
        _commit_with_retry(session)

    return _execute_ready_bundles(
        session,
        storage,
        settings,
        job_id=job_id,
        ready=ready,
        session_factory=session_factory,
    )


def run_batch(
    session: Session,
    storage: S3Storage,
    settings: Settings,
    *,
    trigger: str,
    prefix: str | None = None,
    session_factory: sessionmaker | None = None,
    actor: str | None = None,
    idempotency_key: str | None = None,
    wait_for_completion: bool = True,
    oracle_provider: OraclePolicyProvider | None = None,
    pub_email_provider: PubEmailSendProvider | None = None,
    policy_nos: list[str] | None = None,
    force: bool = False,
    business_date: str | None = None,
    start_time: str | None = None,
    end_time: str | None = None,
    verification_mode: str | None = None,
    document_profile: str | None = None,
) -> BatchJobRow:
    if not storage.configured():
        raise ApiError(503, "s3_not_configured", "青云对象存储未配置，无法执行批量任务")
    pipeline_mode = _pipeline_mode(settings)
    active_oracle = oracle_provider or build_oracle_provider(settings)
    active_pub_email: PubEmailSendProvider | None = None
    if pipeline_mode == "qingcloud_local":
        from app.services.vendor_pdf_loader import check_vendor_pdf_dir

        vendor_st = check_vendor_pdf_dir(settings.vendor_pdf_dir)
        if not vendor_st.ok:
            raise ApiError(503, "vendor_pdf_dir_unavailable", vendor_st.message)
    elif pipeline_mode == "qingcloud_mysql":
        active_pub_email = pub_email_provider or build_pub_email_provider(
            settings, engine=session.get_bind()
        )
        if not active_pub_email.configured():
            raise ApiError(503, "pub_email_not_configured", "MySQL pub_email_send 数据源未配置完整")
        if not active_pub_email.driver_available():
            raise ApiError(503, "pub_email_driver_missing", "未安装 pymysql 驱动包")
    elif pipeline_mode == "qingcloud_oracle":
        if not active_oracle.configured():
            raise ApiError(503, "oracle_not_configured", "Oracle 数据库未配置，请检查 ORACLE_USER 与 ORACLE_PASSWORD")
        if not active_oracle.driver_available():
            raise ApiError(503, "oracle_driver_missing", "Oracle 驱动包 oracledb 未安装")

    clean_idem = (idempotency_key or "").strip() or None

    time_window: BatchTimeWindow | None = None
    if any(
        val is not None and str(val).strip() != ""
        for val in (business_date, start_time, end_time)
    ):
        try:
            time_window = resolve_batch_time_window(
                business_date,
                start_time,
                end_time,
                tz_name=settings.batch_timezone,
            )
        except ValueError as exc:
            raise ApiError(400, "validation_error", str(exc)) from exc

    tz = _resolve_timezone(settings.batch_timezone)
    now_local = datetime.now(tz)
    if pipeline_mode not in {"qingcloud_oracle", "qingcloud_local"} and not prefix and time_window is None:
        prefix = ensure_settings(session, settings).scan_prefix or None
    if pipeline_mode == "qingcloud_mysql":
        if time_window is not None:
            root = _normalize_prefix(settings.s3_qingcloud_scan_root) or "print-verify/inbound/new-pdf/"
            date_prefix = time_window.scan_date
            target_s3_prefix = (
                f"{root}{time_window.yyyy}/{time_window.mm}/"
                if settings.s3_qingcloud_date_layout == "year_month_hour"
                else f"{root}{time_window.mm}/{time_window.dd}/"
            )
        else:
            target_s3_prefix, _, _, _ = resolve_qingcloud_date_scan_prefix(
                settings.s3_qingcloud_scan_root,
                target_yyyy=f"{now_local.year:04d}",
                target_mm=f"{now_local.month:02d}",
                target_dd=f"{now_local.day:02d}",
                explicit_prefix=prefix,
            )
    elif pipeline_mode in {"qingcloud_oracle", "qingcloud_local"}:
        date_prefix = (
            time_window.scan_date
            if time_window is not None
            else _oracle_scan_date(settings, prefix, now_local)
        )
        root = _normalize_prefix(settings.s3_qingcloud_scan_root) or "print-verify/inbound/new-pdf/"
        directory = date_prefix[:7] if settings.s3_qingcloud_date_layout == "year_month_hour" else date_prefix
        target_s3_prefix = f"{root}{directory}/"
    else:
        if time_window is not None:
            date_prefix = time_window.scan_date
            target_s3_prefix = _normalize_prefix(
                prefix or f"{_normalize_prefix(settings.s3_new_pdf_root)}{date_prefix}/"
            )
        else:
            target_s3_prefix = _normalize_prefix(prefix or settings.s3_new_pdf_root)

    with _batch_trigger_guard(session):
        existing = _find_by_idempotency(session, clean_idem)
        if existing is not None:
            return existing
        _check_no_overlapping_active_job(
            session,
            settings,
            s3_prefix=target_s3_prefix,
            oracle_batch=pipeline_mode in {"qingcloud_oracle", "qingcloud_local"},
        )

        now = _now()
        source = (
            "QINGCLOUD_LOCAL"
            if pipeline_mode == "qingcloud_local"
            else "QINGCLOUD_MYSQL"
            if pipeline_mode == "qingcloud_mysql"
            else "QINGCLOUD_ORACLE"
            if pipeline_mode == "qingcloud_oracle"
            else "QINGCLOUD"
        )
        who = actor or ("scheduler" if trigger == "SCHEDULE" else "manual")
        if time_window is not None:
            date_prefix = time_window.scan_date
        elif pipeline_mode not in {"qingcloud_oracle", "qingcloud_local"}:
            date_prefix = _resolve_scan_date_prefix(prefix) or now_local.strftime("%Y/%m/%d")
        old_source_kind, old_s3_root = _resolve_old_source_config(session, settings)
        if pipeline_mode == "qingcloud_local":
            old_source_kind = "LOCAL_VENDOR"
            old_s3_root = ""
        elif pipeline_mode in {"qingcloud_mysql", "qingcloud_oracle"}:
            old_source_kind = "S3"
            old_s3_root = _normalize_prefix(settings.s3_qingcloud_scan_root) or "print-verify/inbound/new-pdf/"
        from sqlalchemy import or_ as sa_or

        from app.services.batch_naming import build_batch_job_name, next_batch_sequence_no

        base_job_name = build_batch_job_name(
            job_type="CONTRACT_COMPARE",
            trigger=trigger,
            now_local=now_local,
            business_date=time_window.business_date if time_window is not None else "",
            start_time=time_window.start_time if time_window is not None else "",
            end_time=time_window.end_time if time_window is not None else "",
            sequence_no=1,
        )
        existing_same_names = list(
            session.scalars(
                select(BatchJobRow.name).where(
                    sa_or(
                        BatchJobRow.name == base_job_name,
                        BatchJobRow.name.like(f"{base_job_name} #%"),
                    )
                )
            ).all()
        )
        next_seq = next_batch_sequence_no(existing_same_names, base_job_name)
        job_name = build_batch_job_name(
            job_type="CONTRACT_COMPARE",
            trigger=trigger,
            now_local=now_local,
            business_date=time_window.business_date if time_window is not None else "",
            start_time=time_window.start_time if time_window is not None else "",
            end_time=time_window.end_time if time_window is not None else "",
            sequence_no=next_seq,
        )
        from app.services.pdf_compare.routing import normalize_verification_mode
        from app.services.pdf_compare.strict_policy import (
            build_strategy_fingerprint,
            resolve_document_spec_profile,
        )

        resolved_vmode = normalize_verification_mode(verification_mode).value
        resolved_dprof = resolve_document_spec_profile(document_profile).profile_id
        resolved_strategy_fp = build_strategy_fingerprint(resolved_vmode, resolved_dprof)

        job = BatchJobRow(
            id=_new_id("BJ"),
            created_at=now,
            updated_at=now,
            started_at=None,
            trigger=trigger,
            status="PENDING",
            s3_prefix=target_s3_prefix[:512],
            total_items=0,
            success_items=0,
            failed_items=0,
            error_summary="",
            name=job_name[:200],
            job_type="CONTRACT_COMPARE",
            actor=who[:64],
            source=source[:32],
            rules_version=RULES_VERSION,
            exec_version=EXEC_VERSION,
            config_json={
                "pipelineMode": pipeline_mode,
                "verificationMode": resolved_vmode,
                "documentProfile": resolved_dprof,
                "strategyVersion": resolved_strategy_fp,
                "datePrefix": date_prefix,
                "businessDate": time_window.business_date if time_window is not None else "",
                "startTime": time_window.start_time if time_window is not None else "",
                "endTime": time_window.end_time if time_window is not None else "",
                "windowStartIso": time_window.window_start.isoformat() if time_window is not None else "",
                "windowEndIso": time_window.window_end.isoformat() if time_window is not None else "",
                "requestedPrefix": prefix or "",
                "requestedPolicyNos": list(policy_nos) if policy_nos else [],
                "force": bool(force),
                "executionMode": "MANUAL_FULL" if (trigger == "MANUAL" and force) else "SCHEDULE_INCREMENTAL",
                "currentStage": "QUEUED",
                "oldContractDir": settings.old_contract_dir,
                "oldSourceKind": old_source_kind,
                "oldS3Root": old_s3_root if old_source_kind == "S3" else "",
                "s3QingcloudScanRoot": settings.s3_qingcloud_scan_root
                if pipeline_mode in {"qingcloud_local", "qingcloud_mysql", "qingcloud_oracle"}
                else "",
                "s3QingcloudDateLayout": settings.s3_qingcloud_date_layout,
                "batchTimezone": settings.batch_timezone,
                "newRoot": settings.s3_new_pdf_root,
                "oracleTarget": oracle_target_summary(settings)
                if pipeline_mode == "qingcloud_oracle"
                else "",
                "pubEmailTarget": pub_email_target_summary(settings)
                if pipeline_mode == "qingcloud_mysql"
                else "",
            },
            idempotency_key=clean_idem,
        )
        try:
            with _sqlite_write_guard(session):
                session.add(job)
                session.flush()
                add_event(session, job.id, "create", "任务已创建，尚未扫描合同")
                _commit_with_retry(session)
        except IntegrityError:
            session.rollback()
            if clean_idem:
                winner = _find_by_idempotency(session, clean_idem)
                if winner is not None:
                    return winner
            raise

        with _sqlite_write_guard(session):
            transition_job_status(job, "RUNNING")
            job.started_at = _now()
            job.updated_at = job.started_at
            _commit_with_retry(session)

    job_id = job.id
    if not wait_for_completion and session_factory is not None:
        policy_nos_snap = list(policy_nos) if policy_nos else None

        def _bg_scan_and_execute() -> None:
            try:
                with session_factory() as bg_session:
                    _scan_and_execute_job(
                        bg_session,
                        storage,
                        settings,
                        job_id=job_id,
                        pipeline_mode=pipeline_mode,
                        prefix=prefix,
                        date_prefix=date_prefix,
                        old_source_kind=old_source_kind,
                        old_s3_root=old_s3_root,
                        oracle_provider=active_oracle,
                        pub_email_provider=active_pub_email,
                        policy_nos=policy_nos_snap,
                        force=force,
                        session_factory=session_factory,
                    )
            except Exception as exc:  # noqa: BLE001
                logger.exception("background batch scan/execute failed job=%s", job_id)
                _fail_bg_job_if_open(session_factory, job_id, exc)

        threading.Thread(
            target=_bg_scan_and_execute,
            name=f"batch-exec-{job_id}",
            daemon=True,
        ).start()
        session.expire_all()
        return session.get(BatchJobRow, job_id) or job

    return _scan_and_execute_job(
        session,
        storage,
        settings,
        job_id=job_id,
        pipeline_mode=pipeline_mode,
        prefix=prefix,
        date_prefix=date_prefix,
        old_source_kind=old_source_kind,
        old_s3_root=old_s3_root,
        oracle_provider=active_oracle,
        pub_email_provider=active_pub_email,
        policy_nos=policy_nos,
        force=force,
        session_factory=session_factory,
    )


def _date_parts_for_item(item: BatchJobItemRow, job: BatchJobRow) -> tuple[str, str, str]:
    m = _S3_URI_DATE_RE.search(item.s3_uri or "")
    if m:
        return (m.group("yyyy"), m.group("mm"), m.group("dd"))
    cfg = job.config_json if isinstance(job.config_json, dict) else {}
    dp = str(cfg.get("datePrefix") or "").strip("/")
    parts = dp.split("/")
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        return (parts[0], parts[1], parts[2])
    now = datetime.now()
    return (f"{now.year:04d}", f"{now.month:02d}", f"{now.day:02d}")


def _resolve_resume_paths(
    storage: S3Storage,
    settings: Settings,
    job: BatchJobRow,
    item: BatchJobItemRow,
    local_olds_by_policy: dict[str, LocalOldPdf],
    s3_olds_by_policy: dict[str, HourlyArtifact],
    s3_news_by_policy: dict[str, HourlyArtifact],
) -> tuple[str, str, str]:
    """Locate surviving old/new PDFs across original, work/, failed/, or drop dirs."""
    yyyy, mm, dd = _date_parts_for_item(item, job)
    work_key = f"{settings.s3_prefix if settings.s3_prefix.endswith('/') else settings.s3_prefix + '/'}work/{job.id}/{item.policy_no}/"
    failed_key = f"{settings.s3_prefix if settings.s3_prefix.endswith('/') else settings.s3_prefix + '/'}failed/{yyyy}/{mm}/{dd}/{item.policy_no}/"
    old_kind = (getattr(item, "old_source_kind", None) or "LOCAL").upper()

    old_key = ""
    if old_kind == "S3":
        for cand in (
            item.old_pdf_key,
            f"{work_key}old-platform.pdf",
            f"{failed_key}old-platform.pdf",
        ):
            if cand and storage.exists(cand):
                old_key = cand
                break
        if not old_key and item.policy_no in s3_olds_by_policy:
            old_key = s3_olds_by_policy[item.policy_no].key
    else:
        for cand_str in (
            item.old_pdf_key,
            str(Path(settings.old_contract_dir) / "failed" / yyyy / mm / dd / item.policy_no / "old-platform.pdf"),
        ):
            if cand_str and Path(cand_str).is_file():
                old_key = str(Path(cand_str).resolve())
                break
        if not old_key and item.policy_no in local_olds_by_policy:
            old_key = local_olds_by_policy[item.policy_no].path

    new_key = ""
    for cand in (
        item.new_pdf_key,
        f"{work_key}new-platform.pdf",
        f"{failed_key}new-platform.pdf",
    ):
        if cand and storage.exists(cand):
            new_key = cand
            break
    if not new_key and item.policy_no in s3_news_by_policy:
        new_key = s3_news_by_policy[item.policy_no].key

    return old_key, new_key, old_kind


def resume_batch_job(
    session: Session,
    storage: S3Storage,
    settings: Settings,
    *,
    job_id: str,
    session_factory: sessionmaker | None = None,
    actor: str = "manual",
    include_skipped: bool = False,
    wait_for_completion: bool = True,
    oracle_provider: OraclePolicyProvider | None = None,
    pub_email_provider: PubEmailSendProvider | None = None,
) -> BatchJobRow:
    if not storage.configured():
        raise ApiError(503, "s3_not_configured", "青云对象存储未配置，无法执行续跑")
    job = session.get(BatchJobRow, job_id)
    if job is None:
        raise ApiError(404, "not_found", "未找到批量任务")

    # Hold trigger guard across state check, item preparation, AND transition to RUNNING
    # so concurrent resume requests cannot double-execute the same job.
    try:
        with _batch_trigger_guard(session):
            session.expire_all()
            job = session.get(BatchJobRow, job_id)
            if job is None:
                raise ApiError(404, "not_found", "未找到批量任务")
            cur_status = public_status(job.status)
            if cur_status not in {"INTERRUPTED", "FAILED", "COMPLETED_WITH_ERRORS"}:
                raise ApiError(
                    409,
                    "invalid_state",
                    f"当前任务状态为 {cur_status}，仅已中断、失败或包含异常的批次可断点续跑",
                )
            _check_no_overlapping_active_job(
                session, settings, s3_prefix=job.s3_prefix, exclude_job_id=job.id,
                oracle_batch=job.source == "QINGCLOUD_ORACLE"
            )

            items = list(
                session.scalars(
                    select(BatchJobItemRow)
                    .where(BatchJobItemRow.job_id == job_id)
                    .order_by(BatchJobItemRow.policy_no)
                ).all()
            )
            cfg: dict[str, Any] = job.config_json if isinstance(job.config_json, dict) else {}
            job_pipeline_mode = _stored_pipeline_mode(job, cfg)
            now = _now()

            # 0-item scan-failed / interrupted recovery (e.g. S3 connect timeout during initial scan)
            if not items:
                if cur_status not in {"FAILED", "INTERRUPTED"}:
                    raise ApiError(409, "invalid_state", "该批次无合同明细，请直接触发一次新的手动跑批")
                active_pub_email: PubEmailSendProvider | None = None
                active_oracle: OraclePolicyProvider | None = None
                if job_pipeline_mode == "qingcloud_mysql":
                    active_pub_email = pub_email_provider or build_pub_email_provider(
                        settings, engine=session.get_bind()
                    )
                    if not active_pub_email.configured():
                        raise ApiError(503, "pub_email_not_configured", "MySQL pub_email_send 未配置完整，无法执行续跑")
                    if not active_pub_email.driver_available():
                        raise ApiError(503, "pub_email_driver_missing", "未安装 pymysql 驱动包，无法执行续跑")
                elif job_pipeline_mode == "qingcloud_local":
                    from app.services.vendor_pdf_loader import check_vendor_pdf_dir

                    vendor_st = check_vendor_pdf_dir(settings.vendor_pdf_dir)
                    if not vendor_st.ok:
                        raise ApiError(503, "vendor_pdf_dir_unavailable", f"{vendor_st.message}，无法执行续跑")
                elif job_pipeline_mode == "qingcloud_oracle":
                    active_oracle = oracle_provider or build_oracle_provider(settings)
                    if not active_oracle.configured():
                        raise ApiError(503, "oracle_not_configured", "Oracle 数据库未配置完整，无法执行续跑")
                    if not active_oracle.driver_available():
                        raise ApiError(503, "oracle_driver_missing", "Oracle 驱动包 oracledb 未安装，无法执行续跑")

                with _sqlite_write_guard(session):
                    transition_job_status(job, "RUNNING")
                    job.error_summary = ""
                    job.finished_at = None
                    job.started_at = now
                    job.updated_at = now
                    add_event(
                        session,
                        job.id,
                        "recover",
                        f"操作人 {actor} 对扫描阶段异常的空明细批次发起断点续跑，重新扫描 {job.s3_prefix or '默认前缀'} 并执行比对",
                    )
                    _commit_with_retry(session)

                rescan_prefix = str(cfg.get("requestedPrefix", job.s3_prefix) or "").strip() or None
                date_prefix = str(cfg.get("datePrefix") or _now().astimezone().strftime("%Y/%m/%d"))
                old_source_kind, old_s3_root = _old_source_from_job(job, session, settings)
                req_policies_raw = cfg.get("requestedPolicyNos")
                req_policies = (
                    [str(p) for p in req_policies_raw if str(p).strip()]
                    if isinstance(req_policies_raw, list) and req_policies_raw
                    else None
                )
                rescan_force = bool(cfg.get("force", False))
                rescan_mode = job_pipeline_mode

                if not wait_for_completion and session_factory is not None:
                    def _bg_rescan_resume() -> None:
                        try:
                            with session_factory() as bg_session:
                                _scan_and_execute_job(
                                    bg_session,
                                    storage,
                                    settings,
                                    job_id=job_id,
                                    pipeline_mode=rescan_mode,
                                    prefix=rescan_prefix,
                                    date_prefix=date_prefix,
                                    old_source_kind=old_source_kind,
                                    old_s3_root=old_s3_root,
                                    oracle_provider=active_oracle,
                                    pub_email_provider=active_pub_email,
                                    policy_nos=req_policies,
                                    force=rescan_force,
                                    session_factory=session_factory,
                                )
                        except Exception as exc:  # noqa: BLE001
                            logger.exception("background batch rescan resume failed job=%s", job_id)
                            _fail_bg_job_if_open(session_factory, job_id, exc)

                    threading.Thread(
                        target=_bg_rescan_resume,
                        name=f"batch-resume-{job_id}",
                        daemon=True,
                    ).start()
                    session.expire_all()
                    return session.get(BatchJobRow, job_id) or job

                raise _ResumeRescanOutsideLock(
                    {
                        "job_id": job_id,
                        "pipeline_mode": rescan_mode,
                        "prefix": rescan_prefix,
                        "date_prefix": date_prefix,
                        "old_source_kind": old_source_kind,
                        "old_s3_root": old_s3_root,
                        "oracle_provider": active_oracle,
                        "pub_email_provider": active_pub_email,
                        "policy_nos": req_policies,
                        "force": rescan_force,
                        "session_factory": session_factory,
                    }
                )

            retry_statuses = {"FAILED", "INTERRUPTED", "PENDING"}
            if include_skipped:
                retry_statuses.add("SKIPPED")
            targets = [item for item in items if item.status in retry_statuses]
            if not targets:
                raise ApiError(409, "invalid_state", "该批次没有需要重试的失败或中断合同")

            ready: list[tuple[str, PolicyBundle]] = []

            if job_pipeline_mode == "qingcloud_mysql":
                active_pub_email = pub_email_provider or build_pub_email_provider(
                    settings, engine=session.get_bind()
                )
                if not active_pub_email.configured():
                    raise ApiError(503, "pub_email_not_configured", "MySQL pub_email_send 未配置完整，无法执行续跑")
                if not active_pub_email.driver_available():
                    raise ApiError(503, "pub_email_driver_missing", "未安装 pymysql 驱动包，无法执行续跑")

                # Load cached QingCloud downloads by identity so resume reuses local PDFs with 0 S3 downloads.
                target_obj_ids = [
                    getattr(t, "qingcloud_object_identity", "")
                    for t in targets
                    if getattr(t, "qingcloud_object_identity", "")
                ]
                dl_by_id: dict[str, QingcloudPdfDownloadRow] = {}
                if target_obj_ids:
                    for row in session.scalars(
                        select(QingcloudPdfDownloadRow).where(
                            QingcloudPdfDownloadRow.object_identity.in_(target_obj_ids)
                        )
                    ).all():
                        dl_by_id[row.object_identity] = row

                need_s3_scan = any(
                    not (
                        (getattr(t, "qingcloud_local_path", "") and Path(t.qingcloud_local_path).is_file())
                        or (
                            getattr(t, "qingcloud_object_identity", "") in dl_by_id
                            and dl_by_id[t.qingcloud_object_identity].local_path
                            and Path(dl_by_id[t.qingcloud_object_identity].local_path).is_file()
                        )
                        or (t.old_pdf_key and storage.exists(t.old_pdf_key))
                    )
                    for t in targets
                )
                s3_olds_by_policy: dict[str, HourlyArtifact] = {}
                if need_s3_scan:
                    tz_name = str(cfg.get("batchTimezone") or settings.batch_timezone)
                    date_layout = str(cfg.get("s3QingcloudDateLayout") or settings.s3_qingcloud_date_layout)
                    tz = _resolve_timezone(tz_name)
                    scan_root = str(cfg.get("s3QingcloudScanRoot") or settings.s3_qingcloud_scan_root or "print-verify/inbound/new-pdf/")
                    resume_window = parse_batch_time_window_from_config(cfg, default_tz=tz_name)
                    if resume_window is not None:
                        all_olds, _unreadable, _dups, _eff = collect_qingcloud_date_pdfs(
                            storage,
                            scan_root,
                            target_yyyy=resume_window.yyyy,
                            target_mm=resume_window.mm,
                            target_dd=resume_window.dd,
                            exclude_prefixes=[settings.s3_prefix] if (settings.s3_prefix or "").strip() else None,
                            window_start=resume_window.window_start,
                            window_end=resume_window.window_end,
                            date_layout=date_layout,
                        )
                    else:
                        dp = str(cfg.get("datePrefix") or "").strip("/")
                        if re.fullmatch(r"\d{4}/\d{2}/\d{2}", dp):
                            ry, rm, rd = dp.split("/")
                        else:
                            now_local = datetime.now(tz)
                            ry, rm, rd = f"{now_local.year:04d}", f"{now_local.month:02d}", f"{now_local.day:02d}"
                        all_olds, _unreadable, _dups, _eff = collect_qingcloud_date_pdfs(
                            storage,
                            scan_root,
                            target_yyyy=ry,
                            target_mm=rm,
                            target_dd=rd,
                            explicit_prefix=job.s3_prefix or None,
                            exclude_prefixes=[settings.s3_prefix] if (settings.s3_prefix or "").strip() else None,
                            date_layout=date_layout,
                        )
                    s3_olds_by_policy = {x.policy_no: x for x in all_olds}

                email_results = active_pub_email.lookup_policies([t.policy_no for t in targets])

                for item in targets:
                    obj_id = str(getattr(item, "qingcloud_object_identity", "") or "")
                    cached_path = ""
                    if getattr(item, "qingcloud_local_path", "") and Path(item.qingcloud_local_path).is_file():
                        cached_path = item.qingcloud_local_path
                    elif obj_id in dl_by_id and dl_by_id[obj_id].local_path and Path(dl_by_id[obj_id].local_path).is_file():
                        cached_path = dl_by_id[obj_id].local_path

                    old_key = item.old_pdf_key or ""
                    old_fp = ""
                    etag = ""
                    fsize = 0
                    last_mod = ""
                    if cached_path:
                        dl_row = dl_by_id.get(obj_id)
                        if dl_row is not None:
                            old_key = old_key or dl_row.object_key
                            etag = dl_row.etag
                            fsize = int(dl_row.file_size or 0)
                            last_mod = dl_row.last_modified
                    elif old_key and storage.exists(old_key):
                        old_fp = (
                            storage.object_fingerprint(old_key)
                            if hasattr(storage, "object_fingerprint")
                            else ""
                        )
                        if ":" in old_fp:
                            etag, size_raw = old_fp.rsplit(":", 1)
                            fsize = int(size_raw) if size_raw.isdigit() else 0
                    elif item.policy_no in s3_olds_by_policy:
                        old_art = s3_olds_by_policy[item.policy_no]
                        old_key = old_art.key
                        old_fp = old_art.fingerprint
                        etag = old_art.etag
                        fsize = old_art.file_size
                        last_mod = old_art.last_modified
                    else:
                        old_key = ""

                    if not cached_path and not old_key:
                        transition_item_status(item, "FAILED")
                        item.error_message = "续跑定位失败：青云对象存储及本地缓存中均缺少基准文档"
                        item.finished_at = now
                        item.updated_at = now
                        continue

                    if not obj_id and old_key:
                        obj_id = compute_qingcloud_object_identity(
                            bucket=settings.s3_bucket,
                            object_key=old_key,
                            etag=etag,
                            file_size=fsize,
                        )

                    res = email_results.get(item.policy_no)
                    if res is None or res.status in {"NOT_FOUND", "EMPTY_URL"}:
                        transition_item_status(item, "FAILED")
                        item.oracle_match_count = res.matched_row_count if res else 0
                        item.error_message = (
                            "续跑查询 MySQL pub_email_send 仍未查到有效 EDOR_URL"
                            if (res is None or res.status == "NOT_FOUND")
                            else (res.warning or "续跑查询 MySQL pub_email_send EDOR_URL 为空")
                        )
                        item.finished_at = now
                        item.updated_at = now
                        continue
                    if res.status == "DUPLICATE_CONFLICT":
                        transition_item_status(item, "FAILED")
                        item.oracle_match_count = res.matched_row_count
                        item.error_message = res.warning[:2000]
                        item.finished_at = now
                        item.updated_at = now
                        continue
                    try:
                        validated_url = validate_http_url(res.edor_url)
                    except PdfDownloadError as url_exc:
                        transition_item_status(item, "FAILED")
                        item.oracle_match_count = res.matched_row_count
                        item.error_message = str(url_exc)[:2000]
                        item.finished_at = now
                        item.updated_at = now
                        continue

                    yyyy, mm, dd = _date_parts_for_item(item, job)
                    pair_fp = hashlib.sha256(
                        f"QC:{obj_id}||MYSQL:{item.policy_no}:{validated_url}".encode("utf-8")
                    ).hexdigest()
                    transition_item_status(item, "PENDING")
                    item.old_pdf_key = old_key
                    item.new_pdf_key = ""
                    item.old_source_kind = "S3"
                    item.new_source_kind = "MYSQL_URL"
                    item.new_pdf_url = validated_url[:2048]
                    item.new_pdf_local_path = ""
                    item.oracle_match_count = res.matched_row_count
                    item.download_attempts = 0
                    item.download_http_status = None
                    item.qingcloud_object_identity = obj_id
                    item.qingcloud_local_path = cached_path
                    item.qingcloud_reused = 1 if cached_path else 0
                    item.source_fingerprint = pair_fp
                    item.skip_reason = ""
                    item.pairing_state = "PAIRED"
                    item.error_message = ""
                    item.started_at = None
                    item.finished_at = None
                    item.updated_at = now
                    ready.append(
                        (
                            item.id,
                            PolicyBundle(
                                yyyy=yyyy,
                                mm=mm,
                                dd=dd,
                                policy_no=item.policy_no,
                                old_pdf_key=old_key,
                                new_pdf_key="",
                                xml_key=None,
                                hour="00",
                                old_source_kind="S3",
                                new_source_kind="MYSQL_URL",
                                new_pdf_url=validated_url,
                                oracle_match_count=res.matched_row_count,
                                old_fingerprint=old_fp,
                                qingcloud_object_identity=obj_id,
                                qingcloud_etag=etag,
                                qingcloud_file_size=fsize,
                                qingcloud_last_modified=last_mod,
                                qingcloud_bucket=settings.s3_bucket,
                                qingcloud_local_path=cached_path,
                            ),
                        )
                    )
            elif job_pipeline_mode == "qingcloud_local":
                from app.services.vendor_pdf_loader import check_vendor_pdf_dir, lookup_vendor_local_pdf

                vendor_st = check_vendor_pdf_dir(settings.vendor_pdf_dir)
                if not vendor_st.ok:
                    raise ApiError(503, "vendor_pdf_dir_unavailable", f"{vendor_st.message}，无法执行续跑")

                tz_name = str(cfg.get("batchTimezone") or settings.batch_timezone)
                date_layout = str(cfg.get("s3QingcloudDateLayout") or settings.s3_qingcloud_date_layout)
                scan_root = str(cfg.get("s3QingcloudScanRoot") or settings.s3_qingcloud_scan_root)
                resume_window = parse_batch_time_window_from_config(cfg, default_tz=tz_name)
                if resume_window is not None:
                    artifacts, _, _, _ = collect_qingcloud_date_pdfs(
                        storage,
                        scan_root,
                        target_yyyy=resume_window.yyyy,
                        target_mm=resume_window.mm,
                        target_dd=resume_window.dd,
                        exclude_prefixes=[settings.s3_prefix] if (settings.s3_prefix or "").strip() else None,
                        window_start=resume_window.window_start,
                        window_end=resume_window.window_end,
                        date_layout=date_layout,
                    )
                else:
                    cutoff = now.astimezone(_resolve_timezone(tz_name))
                    yyyy, mm, dd = str(cfg.get("datePrefix") or _as_utc(job.created_at).astimezone(cutoff.tzinfo).strftime("%Y/%m/%d")).split("/")
                    artifacts, _, _, _ = collect_qingcloud_date_pdfs(
                        storage,
                        scan_root,
                        target_yyyy=yyyy,
                        target_mm=mm,
                        target_dd=dd,
                        exclude_prefixes=[settings.s3_prefix] if (settings.s3_prefix or "").strip() else None,
                        cutoff=cutoff,
                        date_layout=date_layout,
                    )
                s3_news_by_policy = {artifact.policy_no: artifact for artifact in artifacts}
                for item in targets:
                    art = s3_news_by_policy.get(item.policy_no)
                    new_key = art.key if art is not None else (
                        item.new_pdf_key if item.new_source_kind == "S3" else item.old_pdf_key
                    )
                    if not new_key:
                        continue
                    vres = lookup_vendor_local_pdf(
                        settings.vendor_pdf_dir,
                        item.policy_no,
                        max_size_mb=int(getattr(settings, "pdf_download_max_size_mb", 100)),
                        validate_content=False,
                    )
                    if vres.status != "OK" or vres.path is None:
                        continue
                    obj_id = (
                        compute_qingcloud_object_identity(
                            bucket=settings.s3_bucket,
                            object_key=art.key,
                            etag=art.etag,
                            file_size=art.file_size,
                        )
                        if art is not None and art.fingerprint
                        else (item.qingcloud_object_identity or "")
                    )
                    yyyy = art.yyyy if art is not None else now.strftime("%Y")
                    mm = art.mm if art is not None else now.strftime("%m")
                    dd = art.dd if art is not None else now.strftime("%d")
                    item.status = "PENDING"
                    item.skip_reason = ""
                    item.error_message = ""
                    item.pairing_state = "PAIRED"
                    item.old_source_kind = "LOCAL_VENDOR"
                    item.old_pdf_key = str(vres.path)
                    item.old_pdf_name = vres.path.name[:255]
                    item.new_source_kind = "S3"
                    item.new_pdf_key = new_key
                    item.new_pdf_name = (art.filename if art is not None else Path(new_key).name)[:255]
                    item.updated_at = now
                    ready.append(
                        (
                            item.id,
                            PolicyBundle(
                                yyyy=yyyy,
                                mm=mm,
                                dd=dd,
                                policy_no=item.policy_no,
                                old_pdf_key=str(vres.path),
                                new_pdf_key=new_key,
                                xml_key=None,
                                hour=art.hh if art is not None else None,
                                old_source_kind="LOCAL_VENDOR",
                                new_source_kind="S3",
                                new_pdf_url="",
                                qingcloud_object_identity=obj_id,
                                qingcloud_etag=art.etag if art is not None else "",
                                qingcloud_file_size=art.file_size if art is not None else 0,
                                qingcloud_last_modified=art.last_modified if art is not None else "",
                                qingcloud_bucket=settings.s3_bucket,
                                qingcloud_local_path=item.qingcloud_local_path or "",
                            ),
                        )
                    )
            elif job_pipeline_mode == "qingcloud_oracle":
                active_oracle = oracle_provider or build_oracle_provider(settings)
                if not active_oracle.configured():
                    raise ApiError(503, "oracle_not_configured", "Oracle 数据库未配置完整，无法执行续跑")
                if not active_oracle.driver_available():
                    raise ApiError(503, "oracle_driver_missing", "Oracle 驱动包 oracledb 未安装，无法执行续跑")

                tz_name = str(cfg.get("batchTimezone") or settings.batch_timezone)
                date_layout = str(cfg.get("s3QingcloudDateLayout") or settings.s3_qingcloud_date_layout)
                scan_root = str(cfg.get("s3QingcloudScanRoot") or settings.s3_qingcloud_scan_root)
                resume_window = parse_batch_time_window_from_config(cfg, default_tz=tz_name)
                if resume_window is not None:
                    artifacts, _, _, _ = collect_qingcloud_date_pdfs(
                        storage,
                        scan_root,
                        target_yyyy=resume_window.yyyy,
                        target_mm=resume_window.mm,
                        target_dd=resume_window.dd,
                        exclude_prefixes=[settings.s3_prefix] if (settings.s3_prefix or "").strip() else None,
                        window_start=resume_window.window_start,
                        window_end=resume_window.window_end,
                        date_layout=date_layout,
                    )
                else:
                    cutoff = now.astimezone(_resolve_timezone(tz_name))
                    yyyy, mm, dd = str(cfg.get("datePrefix") or _as_utc(job.created_at).astimezone(cutoff.tzinfo).strftime("%Y/%m/%d")).split("/")
                    artifacts, _, _, _ = collect_qingcloud_date_pdfs(
                        storage,
                        scan_root,
                        target_yyyy=yyyy,
                        target_mm=mm,
                        target_dd=dd,
                        exclude_prefixes=[settings.s3_prefix] if (settings.s3_prefix or "").strip() else None,
                        cutoff=cutoff,
                        date_layout=date_layout,
                    )
                s3_olds_by_policy = {artifact.policy_no: artifact for artifact in artifacts}
                eligible = [
                    item.policy_no for item in targets
                    if item.policy_no in s3_olds_by_policy or (
                        item.old_pdf_key and item.qingcloud_object_identity
                        and item.qingcloud_local_path and Path(item.qingcloud_local_path).is_file()
                    )
                ]
                oracle_results = active_oracle.lookup_policies(eligible) if eligible else {}
                latest_verified = {} if cfg.get("force") else _oracle_verified_fingerprints(session, eligible)
                object_ids = {
                    pol: compute_qingcloud_object_identity(
                        bucket=settings.s3_bucket, object_key=art.key, etag=art.etag, file_size=art.file_size,
                    ) for pol in eligible if (art := s3_olds_by_policy.get(pol)) is not None and art.fingerprint
                }
                cached_paths = _qingcloud_cached_paths(session, list(object_ids.values()))

                for item in targets:
                    artifact = s3_olds_by_policy.get(item.policy_no)
                    old_key = artifact.key if artifact else item.old_pdf_key
                    if item.policy_no not in eligible:
                        transition_item_status(item, "FAILED")
                        item.error_message = "续跑定位失败：青云对象存储中缺少基准文档"
                        item.finished_at = item.updated_at = now
                        continue

                    res = oracle_results.get(item.policy_no)
                    if res is None or res.status in {"NOT_FOUND", "EMPTY_URL"}:
                        transition_item_status(item, "FAILED")
                        item.oracle_match_count = res.matched_row_count if res else 0
                        item.error_message = (
                            "续跑查询 Oracle PUB_EMAIL_SEND 仍未查到有效 EDOR_URL"
                            if (res is None or res.status == "NOT_FOUND")
                            else (res.warning or "续跑查询 Oracle EDOR_URL 为空")
                        )
                        item.finished_at = now
                        item.updated_at = now
                        continue
                    if res.status == "DUPLICATE_CONFLICT":
                        transition_item_status(item, "FAILED")
                        item.oracle_match_count = res.matched_row_count
                        item.error_message = res.warning[:2000]
                        item.finished_at = now
                        item.updated_at = now
                        continue
                    try:
                        validated_url = validate_http_url(res.edor_url)
                    except PdfDownloadError as url_exc:
                        transition_item_status(item, "FAILED")
                        item.oracle_match_count = res.matched_row_count
                        item.error_message = str(url_exc)[:2000]
                        item.finished_at = now
                        item.updated_at = now
                        continue

                    identity = object_ids.get(item.policy_no, "") if artifact else item.qingcloud_object_identity
                    cached_path = cached_paths.get(identity, "") if artifact else item.qingcloud_local_path
                    job_sv = str((job.config_json or {}).get("strategyVersion") or "") if isinstance(job.config_json, dict) else ""
                    fingerprint = _oracle_pair_fingerprint(identity, res, validated_url, strategy_version=job_sv)
                    if fingerprint and fingerprint == latest_verified.get(item.policy_no):
                        if item.status != "SKIPPED":
                            transition_item_status(item, "PENDING")
                            transition_item_status(item, "SKIPPED")
                        item.skip_reason = "UNCHANGED_ALREADY_VERIFIED"
                        item.pairing_state = "REPAIRED"
                        item.error_message = ""
                        item.finished_at = item.updated_at = now
                        continue
                    transition_item_status(item, "PENDING")
                    item.old_pdf_key = old_key
                    item.new_pdf_key = ""
                    item.old_source_kind = "S3"
                    item.new_source_kind = "ORACLE_URL"
                    item.new_pdf_url = validated_url[:2048]
                    item.new_pdf_local_path = ""
                    item.qingcloud_object_identity = identity
                    item.qingcloud_local_path = cached_path
                    item.qingcloud_reused = 0
                    item.source_fingerprint = fingerprint
                    item.oracle_match_count = res.matched_row_count
                    item.download_attempts = 0
                    item.download_http_status = None
                    item.skip_reason = ""
                    item.pairing_state = "PAIRED"
                    item.error_message = ""
                    item.started_at = None
                    item.finished_at = None
                    item.updated_at = now
                    ready.append(
                        (
                            item.id,
                            PolicyBundle(
                                yyyy=yyyy,
                                mm=mm,
                                dd=dd,
                                policy_no=item.policy_no,
                                old_pdf_key=old_key,
                                new_pdf_key="",
                                xml_key=None,
                                hour=artifact.hh if artifact else "00",
                                old_source_kind="S3",
                                new_source_kind="ORACLE_URL",
                                new_pdf_url=validated_url,
                                oracle_match_count=res.matched_row_count,
                                old_fingerprint=artifact.fingerprint if artifact else "",
                                qingcloud_object_identity=identity,
                                qingcloud_etag=artifact.etag if artifact else "",
                                qingcloud_file_size=artifact.file_size if artifact else 0,
                                qingcloud_last_modified=artifact.last_modified if artifact else "",
                                qingcloud_bucket=settings.s3_bucket,
                                qingcloud_local_path=cached_path,
                            ),
                        )
                    )
            else:
                date_prefix = str(cfg.get("datePrefix") or _now().astimezone().strftime("%Y/%m/%d"))
                old_kind_cfg, old_s3_root = _old_source_from_job(job, session, settings)
                local_olds = (
                    {x.policy_no: x for x in scan_local_old_pdfs(Path(settings.old_contract_dir))}
                    if old_kind_cfg != "S3"
                    else {}
                )
                s3_olds = (
                    {x.policy_no: x for x in collect_day_old_artifacts(storage, old_s3_root, date_prefix)}
                    if old_kind_cfg == "S3"
                    else {}
                )
                s3_news = {x.policy_no: x for x in collect_day_artifacts(storage, settings, date_prefix)}

                for item in targets:
                    old_key, new_key, resolved_kind = _resolve_resume_paths(
                        storage,
                        settings,
                        job,
                        item,
                        local_olds,
                        s3_olds,
                        s3_news,
                    )
                    if not old_key or not new_key:
                        transition_item_status(item, "FAILED")
                        item.error_message = "续跑定位失败：缺少旧版或新版 PDF 文件"
                        item.finished_at = now
                        item.updated_at = now
                        continue
                    yyyy, mm, dd = _date_parts_for_item(item, job)
                    transition_item_status(item, "PENDING")
                    item.old_pdf_key = old_key
                    item.new_pdf_key = new_key
                    item.old_source_kind = resolved_kind
                    item.skip_reason = ""
                    item.pairing_state = "PAIRED"
                    item.error_message = ""
                    item.started_at = None
                    item.finished_at = None
                    item.updated_at = now
                    ready.append(
                        (
                            item.id,
                            PolicyBundle(
                                yyyy=yyyy,
                                mm=mm,
                                dd=dd,
                                policy_no=item.policy_no,
                                old_pdf_key=old_key,
                                new_pdf_key=new_key,
                                xml_key=None,
                                hour="00",
                                old_source_kind=resolved_kind,
                            ),
                        )
                    )

            with _sqlite_write_guard(session):
                skipped_ok = sum(1 for item in items if item.status == "SUCCESS")
                transition_job_status(job, "RUNNING")
                job.error_summary = ""
                job.finished_at = None
                job.updated_at = now
                summarize_counts_only(job, items)
                add_event(
                    session,
                    job.id,
                    "recover",
                    f"操作人 {actor} 发起断点续跑：跳过 {skipped_ok} 份已成功合同，重新执行 {len(ready)} 份待恢复合同"
                    + ("（含跳过项）" if include_skipped else ""),
                )
                _commit_with_retry(session)
    except _ResumeRescanOutsideLock as leave:
        return _scan_and_execute_job(session, storage, settings, **leave.kwargs)


    if (
        not wait_for_completion
        and session_factory is not None
        and ready
    ):
        ready_snapshot = list(ready)
        resume_job_id = job.id

        def _bg_resume() -> None:
            try:
                with session_factory() as bg_session:
                    _execute_ready_bundles(
                        bg_session,
                        storage,
                        settings,
                        job_id=resume_job_id,
                        ready=ready_snapshot,
                        session_factory=session_factory,
                    )
            except Exception as exc:  # noqa: BLE001
                logger.exception("background batch resume failed job=%s", resume_job_id)
                _fail_bg_job_if_open(session_factory, resume_job_id, exc)

        threading.Thread(
            target=_bg_resume,
            name=f"batch-resume-{resume_job_id}",
            daemon=True,
        ).start()
        session.expire_all()
        return session.get(BatchJobRow, resume_job_id) or job

    return _execute_ready_bundles(
        session,
        storage,
        settings,
        job_id=job.id,
        ready=ready,
        session_factory=session_factory,
    )


def ensure_tmp_dir(settings: Settings) -> Path:
    root = Path(settings.batch_tmp_dir) if settings.batch_tmp_dir else Path(".data") / "batch-tmp"
    root.mkdir(parents=True, exist_ok=True)
    return root

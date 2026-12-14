"""Isolated child-process entry point for per-contract batch verification."""

from __future__ import annotations

import atexit
from datetime import datetime, timezone
import gc
import os
from pathlib import Path
import time
from typing import Any

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("NUMEXPR_NUM_THREADS", "1")

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.main import create_engine_from_settings
from app.models.batch import BatchJobItemRow, BatchJobRow
from app.services.batch_audit import add_event, refresh_job_counts, transition_item_status
from app.services.batch_pipeline import (
    _commit_with_retry,
    _safe_rss_mb,
    _sqlite_write_guard,
    process_policy_bundle,
    read_batch_item_progress,
    write_batch_item_progress,
)
from app.services.s3_client import BotoS3Storage, DiskS3Storage, S3Storage
from app.services.s3_layout import PolicyBundle


_WORKER_ENGINE_CACHE: dict[tuple[str, int, int, int], Any] = {}

_FEATURE_FLAG_SETTINGS_TO_ENV: tuple[tuple[str, str], ...] = (
    ("pdf_compare_skip_native_dhash", "PDF_COMPARE_SKIP_NATIVE_DHASH"),
    ("pdf_compare_qr_roi_only", "PDF_COMPARE_QR_ROI_ONLY"),
    ("pdf_compare_skip_unchanged_hybrid_ocr", "PDF_COMPARE_SKIP_UNCHANGED_HYBRID_OCR"),
    ("pdf_compare_grayscale_ssim", "PDF_COMPARE_GRAYSCALE_SSIM"),
    ("pdf_compare_logical_flow", "PDF_COMPARE_LOGICAL_FLOW"),
    ("pdf_compare_vector_tsr", "PDF_COMPARE_VECTOR_TSR"),
    ("pdf_compare_visual_mode", "PDF_COMPARE_VISUAL_MODE"),
    ("pdf_compare_char_bbox", "PDF_COMPARE_CHAR_BBOX"),
    ("pdf_compare_layout_health", "PDF_COMPARE_LAYOUT_HEALTH"),
    ("pdf_compare_llm_semantic_fold", "PDF_COMPARE_LLM_SEMANTIC_FOLD"),
    ("batch_worker_rss_recycle_mb", "BATCH_WORKER_RSS_RECYCLE_MB"),
    ("ocr_det_max_side_len", "OCR_DET_MAX_SIDE_LEN"),
    ("pdf_compare_mode", "PDF_COMPARE_MODE"),
)


def _sync_worker_runtime_env(
    compact_settings: dict[str, Any],
    *,
    effective_concurrency: int,
    cpu_count: int | None = None,
) -> dict[str, str]:
    """Propagate OCR/engine settings and enforce non-oversubscribed CPU/BLAS/OpenCV thread budgets."""
    from app.services.execution_governance import (
        HostResourceSnapshot,
        apply_worker_runtime_env,
        compute_worker_thread_budget,
        detect_host_resources,
    )

    applied: dict[str, str] = {}
    res = detect_host_resources()
    if cpu_count is not None:
        cpus = max(1, int(cpu_count))
        res = HostResourceSnapshot(
            host_cpus=cpus,
            effective_cpus=float(cpus),
            effective_cpu_slots=cpus,
            host_memory_gib=res.host_memory_gib,
            effective_memory_gib=res.effective_memory_gib,
            available_memory_gib=res.available_memory_gib,
            swap_total_gib=res.swap_total_gib,
            swap_free_gib=res.swap_free_gib,
            cgroup_version=res.cgroup_version,
            cpu_limited_by_cgroup=False,
            memory_limited_by_cgroup=res.memory_limited_by_cgroup,
        )
    conc = max(1, int(effective_concurrency or 1))
    existing_ocr_raw = (os.environ.get("PADDLE_OCR_CPU_THREADS") or "").strip()
    explicit_ocr = int(existing_ocr_raw) if existing_ocr_raw.isdigit() and int(existing_ocr_raw) >= 1 else None
    budget = compute_worker_thread_budget(conc, resources=res, explicit_ocr_threads=explicit_ocr)

    # 1. Propagate OCR_ENGINE_PREFERENCE from parent Settings (so .env-only configs work in spawn).
    pref = str(compact_settings.get("ocr_engine_preference") or "").strip()
    if pref and not (os.environ.get("OCR_ENGINE_PREFERENCE") or "").strip():
        os.environ["OCR_ENGINE_PREFERENCE"] = pref
        applied["OCR_ENGINE_PREFERENCE"] = pref

    # 2. Propagate Engine v3 feature flags & OCR/mode settings from parent Settings into spawned child env.
    for field_name, env_name in _FEATURE_FLAG_SETTINGS_TO_ENV:
        if field_name not in compact_settings or (os.environ.get(env_name) or "").strip():
            continue
        val = compact_settings[field_name]
        if isinstance(val, bool):
            encoded = "true" if val else "false"
        elif val is not None and str(val).strip() != "":
            encoded = str(val).strip()
        else:
            continue
        os.environ[env_name] = encoded
        applied[env_name] = encoded

    # 3. Apply unified thread budget across OCR, extract, visual, BLAS/OpenMP, and OpenCV.
    thread_env = {
        "PADDLE_OCR_CPU_THREADS": str(budget.ocr_cpu_threads),
        "PDF_COMPARE_WORKER_THREADS": str(budget.visual_worker_threads),
        "PDF_COMPARE_EXTRACT_THREADS": str(budget.pdf_extract_threads),
        "OMP_NUM_THREADS": str(budget.blas_omp_threads),
        "OPENBLAS_NUM_THREADS": str(budget.blas_omp_threads),
        "MKL_NUM_THREADS": str(budget.blas_omp_threads),
        "VECLIB_MAXIMUM_THREADS": str(budget.blas_omp_threads),
        "NUMEXPR_NUM_THREADS": str(budget.blas_omp_threads),
        "OPENCV_FOR_THREADS_NUM": str(budget.opencv_threads),
    }
    # Preserve existing explicit PADDLE_OCR_CPU_THREADS if it doesn't exceed budget in multi-worker mode
    if existing_ocr_raw and existing_ocr_raw.isdigit() and conc == 1 and int(existing_ocr_raw) <= budget.per_worker_cpus:
        thread_env.pop("PADDLE_OCR_CPU_THREADS", None)
    apply_worker_runtime_env(thread_env)
    applied.update(thread_env)
    return applied


def _get_or_create_worker_engine(worker_settings: Settings) -> Any:
    """Reuse SQLAlchemy Engine across contracts handled by the same worker process."""
    key = (
        str(worker_settings.database_url),
        int(worker_settings.database_pool_size),
        int(worker_settings.database_max_overflow),
        int(worker_settings.database_pool_recycle_seconds),
    )
    cached = _WORKER_ENGINE_CACHE.get(key)
    if cached is not None:
        return cached
    eng = create_engine_from_settings(worker_settings)
    _WORKER_ENGINE_CACHE[key] = eng
    return eng


def _dispose_worker_engines() -> None:
    for eng in list(_WORKER_ENGINE_CACHE.values()):
        try:
            eng.dispose()
        except Exception:
            pass
    _WORKER_ENGINE_CACHE.clear()


atexit.register(_dispose_worker_engines)


def _rebuild_storage(settings: Settings, storage_spec: dict[str, Any]) -> S3Storage:
    kind = str(storage_spec.get("kind") or "boto").lower()
    if kind == "disk":
        return DiskS3Storage(
            Path(str(storage_spec["root_dir"])),
            prefix=str(storage_spec.get("prefix") or settings.s3_prefix),
            configured=bool(storage_spec.get("configured", True)),
        )
    return BotoS3Storage(settings)


def run_policy_bundle_in_subprocess(
    settings_data: dict[str, Any],
    storage_spec: dict[str, Any],
    job_id: str,
    item_id: str,
    bundle_data: dict[str, Any],
    progress_path_str: str = "",
    effective_concurrency: int | None = None,
    parent_lease_id: str = "",
    lease_file_path: str = "",
) -> str:
    """Execute one contract comparison inside an isolated OS worker process.

    Each worker uses a compact DB pool (pool_size=2, max_overflow=2) and disposes
    its engine on exit, preventing connection fan-out while isolating C++/OCR/PDF
    memory arenas and enabling hard OS process termination on timeout.
    """
    if lease_file_path:
        os.environ["RESOURCE_GOVERNOR_LEASE_FILE"] = str(lease_file_path)
    compact_settings = dict(settings_data)
    compact_settings["database_pool_size"] = 2
    compact_settings["database_max_overflow"] = 2
    resolved_conc = max(
        1,
        int(effective_concurrency or compact_settings.get("batch_concurrency") or 1),
    )
    _sync_worker_runtime_env(compact_settings, effective_concurrency=resolved_conc)
    worker_settings = Settings(**compact_settings)
    storage = _rebuild_storage(worker_settings, storage_spec)
    bundle = PolicyBundle(**bundle_data)
    progress_path = Path(progress_path_str) if progress_path_str else None

    engine = _get_or_create_worker_engine(worker_settings)
    try:
        with Session(
            engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        ) as worker_session:
            job = worker_session.get(BatchJobRow, job_id)
            if job is not None and job.status in {"CANCELLING", "CANCELLED"}:
                with _sqlite_write_guard(worker_session):
                    row = worker_session.get(BatchJobItemRow, item_id)
                    if row is not None and row.status == "PENDING":
                        now = datetime.now(timezone.utc)
                        transition_item_status(row, "SKIPPED")
                        row.skip_reason = "CANCELLED"
                        row.pairing_state = "PAIRED"
                        row.error_message = "任务已取消，该合同未开始"
                        row.finished_at = now
                        row.updated_at = now
                        add_event(
                            worker_session,
                            job_id,
                            "item",
                            f"{row.policy_no} 因取消未执行",
                            item_id=item_id,
                            level="warning",
                        )
                        refresh_job_counts(worker_session, job_id)
                        _commit_with_retry(worker_session)
                return "SKIPPED"

            # Deterministic hook used only by timeout hard-kill integration tests.
            hang_pol = (os.environ.get("BATCH_TEST_HANG_POLICY") or "").strip()
            if bundle.xml_key == "__SUBPROCESS_HANG_TEST__" or (
                hang_pol and bundle.policy_no == hang_pol
            ):
                with _sqlite_write_guard(worker_session):
                    row = worker_session.get(BatchJobItemRow, item_id)
                    if row is not None and row.status == "PENDING":
                        now = datetime.now(timezone.utc)
                        transition_item_status(row, "RUNNING")
                        row.started_at = now
                        row.updated_at = now
                        _commit_with_retry(worker_session)
                write_batch_item_progress(
                    progress_path,
                    stage="hang_test",
                    message="测试挂起等待中...",
                    percent=10,
                    rss_mb=_safe_rss_mb(),
                )
                time.sleep(60.0)

            status = process_policy_bundle(
                storage=storage,
                settings=worker_settings,
                session=worker_session,
                job_id=job_id,
                item_id=item_id,
                bundle=bundle,
                progress_path=progress_path,
                parent_lease_id=parent_lease_id,
                lease_file_path=lease_file_path,
            )
            _commit_with_retry(worker_session)
            return status
    finally:
        gc.collect()
        if progress_path is not None:
            snap = read_batch_item_progress(progress_path) or {}
            write_batch_item_progress(
                progress_path,
                stage=str(snap.get("stage") or "done"),
                message=str(snap.get("message") or ""),
                percent=int(snap.get("percent") or 100),
                old_page_count=int(snap.get("oldPageCount") or 0),
                new_page_count=int(snap.get("newPageCount") or 0),
                elapsed_sec=snap.get("elapsedSec"),
                rss_mb=_safe_rss_mb(),
            )

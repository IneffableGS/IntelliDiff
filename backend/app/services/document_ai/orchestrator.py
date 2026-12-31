"""Reliable Persistent PDF Compare <-> Document AI Business Orchestrator (Phase 2-Final).

Resolves all Phase 2-Final P0/P1 invariants:
- P0-1: Authoritative DB record (`PdfCompareTaskRow.result_json["documentAi"]`) + Outbox-style
        `PENDING_DB -> QUEUED -> RUNNING -> DB_COMMIT -> STATE_FINALIZE` with full crash reconciliation.
- P0-2: Atomic global queue admission (`state_store.atomic_reserve_job_slot`) under POSIX `fcntl.flock`
        combining Fail-Closed check, global capacity check, per-task dedup, and reservation in ONE lock.
- P0-3: Cross-process lock (`_cross_process_db_merge_lock`) spans the ENTIRE read -> modify -> flush ->
        commit/rollback transaction lifecycle (never releases before commit!).
- P0-4: Dynamic lease (`max(120s, inference_timeout + 60s)`) + background `_JobLeaseHeartbeat` thread
        renewing both `persistentJobs` lease and `inFlight.expiresAtEpoch` during long VL inference.
- P1-1: `PersistentDocumentAIDispatcher` with explicit `start()` / `stop()`, `OFF`-mode no-op,
        per-job exception isolation, graceful shutdown, and startup recovery of queued jobs.
- P1-2: Complete recovery via `persistentJobs` active index (direct primary-key lookup, never misses
        older tasks beyond 100 rows) + bounded terminal job pruning (`max_terminal=50`, `ttl_hours=72`).
"""

from __future__ import annotations

import copy
import hashlib
import logging
import os
import secrets
import socket
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

from app.services.document_ai.budget_telemetry import (
    JobTelemetrySummary,
    UnitStageTelemetry,
)
from app.services.document_ai.evidence_fusion import fuse_deterministic_and_ai_evidence
from app.services.document_ai.persistent_cache import CacheTier, TieredArtifactKey
from app.services.document_ai.profiler import (
    PROFILE_SCHEMA_VERSION,
    DocumentProfile,
    DocumentProfileStore,
    TemplateMatchResult,
    _sha256_file,
    match_document_to_profile,
    profile_pdf_document,
)
from app.services.document_ai.protocol import (
    DocumentAIMode,
    DocumentAIRequest,
    DocumentAIResult,
)
from app.services.document_ai.roi_renderer import (
    PREPROCESSING_VERSION,
    RENDER_POLICY_VERSION,
    RenderedRegion,
    map_region_evidence_to_pdf_coords,
    render_pdf_region_png,
)
from app.services.document_ai.router_v2 import (
    build_document_execution_plan,
    extract_page_alignments,
    make_deterministic_unit_id,
)
from app.services.document_ai.visual_prescreen import (
    SafeRegistrationResult,
    VisualPrescreenPageResult,
    prescreen_page_pair_visual,
)
from app.services.document_ai.service import (
    DocumentAIService,
    get_document_ai_service,
    select_difficult_pages,
)
from app.services.document_ai.state_store import (
    StateStoreFailClosedError,
    _pid_alive,
    acquire_cross_process_file_lock,
    prune_terminal_jobs,
    release_cross_process_file_lock,
)

logger = logging.getLogger(__name__)

_DB_MERGE_THREAD_LOCK = threading.Lock()
_WORKER_INSTANCE_ID = f"{socket.gethostname()}:{os.getpid()}:{secrets.token_hex(3)}"
_TERMINAL_JOB_STATUSES = frozenset({"COMPLETED", "PARTIAL", "DEGRADED", "FAILED", "CANCELLED", "INTERRUPTED"})

PageImageRenderer = Callable[[Path, int, int, int], bytes]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_now_iso() -> str:
    return _utc_now().isoformat().replace("+00:00", "Z")


def _parse_iso_utc(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


@contextmanager
def _cross_process_db_merge_lock(lock_file_path: Path | None) -> Iterator[None]:
    """P0-3: Serialize SQLite multi-process transactions across read -> modify -> commit/rollback."""
    with _DB_MERGE_THREAD_LOCK:
        if lock_file_path is None:
            yield
            return
        lock_file_path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(lock_file_path, "a+b")
        try:
            acquire_cross_process_file_lock(fh)
            yield
        finally:
            release_cross_process_file_lock(fh)
            fh.close()


def render_pdf_page_png(
    pdf_path: Path,
    page_no: int,
    *,
    dpi: int = 150,
    max_pixels: int = 4_000_000,
) -> bytes:
    import pymupdf

    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF 文件不存在：{pdf_path.name}")
    doc = pymupdf.open(str(pdf_path))
    try:
        idx = int(page_no) - 1
        if idx < 0 or idx >= doc.page_count:
            raise ValueError(f"页码越界：page={page_no}, total={doc.page_count}")
        page = doc.load_page(idx)
        scale = max(0.5, float(dpi) / 72.0)
        rect = page.rect
        est_pixels = (rect.width * scale) * (rect.height * scale)
        if est_pixels > max_pixels and est_pixels > 0:
            shrink = (float(max_pixels) / float(est_pixels)) ** 0.5
            scale = max(0.4, scale * shrink * 0.96)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        return pix.tobytes("png")
    finally:
        doc.close()


def _extract_candidate_pages_from_task_result(
    result_json: dict[str, Any],
    *,
    max_pages: int,
) -> list[dict[str, Any]]:
    summary = result_json.get("summary") if isinstance(result_json.get("summary"), dict) else {}
    coverage = summary.get("coverage") if isinstance(summary.get("coverage"), dict) else {}

    candidates: dict[int, tuple[int, str]] = {}
    for region in coverage.get("uninspectedRegions") or []:
        if isinstance(region, dict):
            pno = int(region.get("page") or region.get("oldPage") or region.get("newPage") or 0)
            if pno > 0:
                candidates[pno] = (100, str(region.get("reason") or "uninspected_region"))

    for diff in result_json.get("diffs") or []:
        if not isinstance(diff, dict):
            continue
        pno = int(diff.get("oldPage") or diff.get("newPage") or 0)
        if pno <= 0:
            continue
        ev = diff.get("evidence") if isinstance(diff.get("evidence"), dict) else {}
        if ev.get("hasOcrSource") or diff.get("diffType") in {"table_data", "font_encoding_cmap"}:
            prev_prio = candidates.get(pno, (0, ""))[0]
            if prev_prio < 70:
                candidates[pno] = (70, f"diff_{diff.get('diffType') or 'ocr'}")

    raw_pages = result_json.get("pages")
    if isinstance(raw_pages, list) and raw_pages:
        for item in select_difficult_pages(raw_pages, max_pages=max_pages):
            pno = int(item["pageNumber"])
            if pno not in candidates or item["priority"] > candidates[pno][0]:
                candidates[pno] = (int(item["priority"]), str(item["reason"]))

    ordered = sorted(candidates.items(), key=lambda kv: (-kv[1][0], kv[0]))[: max(0, max_pages)]
    return [{"pageNumber": pno, "priority": prio, "reason": reason} for pno, (prio, reason) in ordered]


def _load_task_row_for_update(session: Any, model_cls: Any, task_id: str) -> Any:
    if hasattr(session, "load_for_update"):
        return session.load_for_update(task_id)
    from sqlalchemy import select

    bind = session.get_bind()
    is_mysql = bind is not None and getattr(bind.dialect, "name", "") == "mysql"
    stmt = select(model_cls).where(model_cls.id == task_id).execution_options(populate_existing=True)
    if is_mysql:
        stmt = stmt.with_for_update()
    return session.scalar(stmt)


def atomic_merge_document_ai_section(
    session: Any,
    task_id: str,
    updater: Callable[[dict[str, Any] | None], dict[str, Any]],
    *,
    model_cls: Any | None = None,
    lock_file_path: Path | None = None,
    expected_job_id: str | None = None,
    expected_fencing_token: int | None = None,
    commit: bool = True,
) -> tuple[bool, dict[str, Any] | None]:
    """P0-3: Lock-covered transactional read-modify-write-commit of `result_json["documentAi"]`."""
    if model_cls is None and not hasattr(session, "load_for_update"):
        from app.models.pdf_compare import PdfCompareTaskRow as model_cls

    with _cross_process_db_merge_lock(lock_file_path):
        try:
            row = _load_task_row_for_update(session, model_cls, task_id)
            if row is None:
                raise LookupError(f"未找到 PDF 对比任务：{task_id}")

            orig_result = row.result_json if isinstance(row.result_json, dict) else {}
            current_dai = orig_result.get("documentAi") if isinstance(orig_result.get("documentAi"), dict) else None

            if expected_job_id is not None or expected_fencing_token is not None:
                cur_job = (current_dai or {}).get("job") if isinstance(current_dai, dict) else None
                if not isinstance(cur_job, dict):
                    if commit:
                        session.rollback()
                    return False, current_dai
                if expected_job_id is not None and str(cur_job.get("jobId") or "") != expected_job_id:
                    if commit:
                        session.rollback()
                    return False, current_dai
                if expected_fencing_token is not None and int(cur_job.get("fencingToken") or 0) != int(expected_fencing_token):
                    if commit:
                        session.rollback()
                    return False, current_dai

            new_result = copy.deepcopy(orig_result)
            auth_verdict = copy.deepcopy(orig_result.get("verdict"))
            auth_verdict_code = copy.deepcopy(orig_result.get("verdictCode"))
            auth_diffs = copy.deepcopy(orig_result.get("diffs"))
            auth_core_checks = copy.deepcopy(orig_result.get("coreChecks"))

            updated_dai = updater(copy.deepcopy(current_dai) if current_dai else None)
            new_result["documentAi"] = updated_dai

            assert new_result.get("verdict") == auth_verdict, "FATAL: Document AI attempted to mutate verdict"
            assert new_result.get("verdictCode") == auth_verdict_code, "FATAL: Document AI attempted to mutate verdictCode"
            assert new_result.get("diffs") == auth_diffs, "FATAL: Document AI attempted to mutate diffs"
            assert new_result.get("coreChecks") == auth_core_checks, "FATAL: Document AI attempted to mutate coreChecks"

            row.result_json = new_result
            row.updated_at = _utc_now()
            session.flush()
            if commit:
                session.commit()
            return True, updated_dai
        except Exception:
            if commit:
                try:
                    session.rollback()
                except Exception:
                    pass
            raise


def _persist_ai_invocation_best_effort(
    session: Any,
    *,
    task_id: str,
    result: DocumentAIResult,
    operator: str,
) -> None:
    try:
        from app.services.ai_observability_store import record_ai_invocation_log

        record_ai_invocation_log(
            session,
            trace_id=result.request_id,
            task_id=task_id,
            stage=f"document_ai_{result.profile}",
            model=f"{result.provider}:{result.model_version}",
            status="succeeded" if result.ok else result.status.value,
            elapsed_ms=int(round(result.elapsed_ms)),
            summary={
                "mode": result.mode.value,
                "profile": result.profile,
                "cacheHit": result.cache_hit,
                "degraded": result.degraded,
                "degradeReason": result.degrade_reason,
                "receivedPages": result.received_pages,
                "expectedPages": result.expected_pages,
                "contractVerified": result.contract_verified,
            },
            operator=operator,
        )
        session.commit()
    except Exception:  # noqa: BLE001
        try:
            session.rollback()
        except Exception:
            pass
        logger.debug("document_ai ai_invocation_log persist skipped", exc_info=True)


def _db_lock_path_for_service(svc: DocumentAIService) -> Path:
    return svc.state_store.state_path.with_suffix(".dbmerge.lock")


def compute_job_lease_seconds(svc: DocumentAIService, *, diagnostic_long_run: bool = False) -> float:
    """P0-4: Dynamic lease strictly exceeding the active profile's inference timeout (including diagnosticLongRun)."""
    inf_timeout = svc.config.inference_timeout_for(
        svc.config.profile,
        diagnostic_long_run=bool(diagnostic_long_run),
    )
    return max(120.0, float(inf_timeout) + 60.0)


class _JobLeaseHeartbeat:
    """P0-4: Dedicated background heartbeat renewing job lease & inFlight lease during long HTTP inference."""

    def __init__(
        self,
        *,
        service: DocumentAIService,
        job_id: str,
        worker_instance_id: str,
        fencing_token: int,
        lease_seconds: float,
        interval_seconds: float | None = None,
    ) -> None:
        self._svc = service
        self._job_id = job_id
        self._worker_id = worker_instance_id
        self._fencing_token = fencing_token
        self._lease_seconds = max(5.0, float(lease_seconds))
        self._interval = (
            max(0.05, float(interval_seconds))
            if interval_seconds is not None
            else min(30.0, max(5.0, self._lease_seconds / 3.0))
        )
        self._stop = threading.Event()
        self._active_request_id: str | None = None
        self._req_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self.renew_count = 0
        self.lost_lease = False

    def set_active_request_id(self, request_id: str | None) -> None:
        with self._req_lock:
            self._active_request_id = request_id

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop,
            name=f"docai-hb-{self._job_id}",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def _loop(self) -> None:
        while not self._stop.wait(timeout=self._interval):
            ok = _renew_job_lease(
                self._svc,
                job_id=self._job_id,
                worker_instance_id=self._worker_id,
                fencing_token=self._fencing_token,
                lease_seconds=self._lease_seconds,
            )
            if ok:
                self.renew_count += 1
            else:
                self.lost_lease = True
                return
            with self._req_lock:
                req_id = self._active_request_id
            if req_id:
                self._svc.state_store.renew_in_flight_lease(
                    request_id=req_id,
                    extend_seconds=self._lease_seconds,
                )


class PersistentDocumentAIDispatcher:
    """P1-1: Governed single-worker persistent dispatcher with explicit start/stop & fault isolation."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop_event = threading.Event()
        self._worker: threading.Thread | None = None
        self._session_factory: Callable[[], Any] | None = None
        self._pdf_compare_dir: Path | None = None
        self._service: DocumentAIService | None = None
        self._renderer: PageImageRenderer | None = None
        self._model_cls: Any | None = None
        self._started = False

    @property
    def is_running(self) -> bool:
        with self._lock:
            return bool(self._started and self._worker is not None and self._worker.is_alive() and not self._stop_event.is_set())

    def start(
        self,
        *,
        session_factory: Callable[[], Any],
        pdf_compare_dir: Path,
        service: DocumentAIService | None = None,
        renderer: PageImageRenderer | None = None,
        model_cls: Any | None = None,
    ) -> bool:
        svc = service or get_document_ai_service()
        if svc.config.effective_mode == DocumentAIMode.OFF:
            return False
        with self._lock:
            self._session_factory = session_factory
            self._pdf_compare_dir = pdf_compare_dir
            self._service = svc
            if renderer is not None:
                self._renderer = renderer
            if model_cls is not None:
                self._model_cls = model_cls
            self._stop_event.clear()
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(
                    target=self._run_loop,
                    name="document-ai-persistent-dispatcher",
                    daemon=True,
                )
                self._worker.start()
            self._started = True
            self._wake.set()
            return True

    def ensure_started(self, **kwargs: Any) -> bool:
        return self.start(**kwargs)

    def stop(self, *, timeout: float = 5.0) -> None:
        with self._lock:
            self._stop_event.set()
            self._wake.set()
            worker = self._worker
            self._started = False
        if worker is not None and worker.is_alive():
            worker.join(timeout=max(0.1, float(timeout)))

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            self._wake.wait(timeout=2.0)
            self._wake.clear()
            if self._stop_event.is_set():
                break
            with self._lock:
                sf = self._session_factory
                pdir = self._pdf_compare_dir
                svc = self._service
                rend = self._renderer
                mcls = self._model_cls
            if sf is None or pdir is None or svc is None:
                continue
            while not self._stop_event.is_set():
                try:
                    claimed = claim_next_queued_job(svc, worker_instance_id=_WORKER_INSTANCE_ID)
                except Exception:  # noqa: BLE001
                    logger.exception("Document AI dispatcher claim error (isolated)")
                    break
                if claimed is None:
                    break
                try:
                    execute_claimed_document_ai_job(
                        sf,
                        job_record=claimed,
                        pdf_compare_dir=pdir,
                        service=svc,
                        renderer=rend,
                        model_cls=mcls,
                    )
                except Exception:  # noqa: BLE001
                    logger.exception("Document AI dispatcher job execution error (isolated)")


_DISPATCHER = PersistentDocumentAIDispatcher()


def get_document_ai_dispatcher() -> PersistentDocumentAIDispatcher:
    return _DISPATCHER


def claim_specific_queued_job(
    svc: DocumentAIService,
    *,
    job_id: str,
    worker_instance_id: str = _WORKER_INSTANCE_ID,
    lease_seconds: float | None = None,
) -> dict[str, Any] | None:
    """DEF-05: Atomically claim ONE specific QUEUED job by `job_id` without stealing other tasks."""
    try:
        def _op(state: dict[str, Any]) -> dict[str, Any] | None:
            if state.get("remoteBusyUncertain") or state.get("stateIntegrityError"):
                return None
            jobs = state.setdefault("persistentJobs", {})
            for j in jobs.values():
                if isinstance(j, dict) and j.get("status") == "RUNNING":
                    return None
            chosen = jobs.get(job_id)
            if not isinstance(chosen, dict) or chosen.get("status") != "QUEUED" or chosen.get("cancelRequested"):
                return None
            effective_lease = (
                lease_seconds
                if lease_seconds is not None
                else compute_job_lease_seconds(svc, diagnostic_long_run=bool(chosen.get("diagnosticLongRun", False)))
            )
            now = _utc_now()
            chosen["status"] = "RUNNING"
            chosen["workerInstanceId"] = worker_instance_id
            chosen["pid"] = os.getpid()
            chosen["fencingToken"] = int(chosen.get("fencingToken") or 0) + 1
            chosen["startedAt"] = now.isoformat().replace("+00:00", "Z")
            chosen["heartbeatAt"] = chosen["startedAt"]
            chosen["leaseExpiresAt"] = (now + timedelta(seconds=effective_lease)).isoformat().replace("+00:00", "Z")
            chosen["updatedAt"] = chosen["startedAt"]
            return copy.deepcopy(chosen)

        return svc.state_store.mutate(_op)
    except StateStoreFailClosedError:
        return None


def _rollback_unclaimed_sync_job(
    session: Any,
    svc: DocumentAIService,
    *,
    task_id: str,
    job_id: str,
    prev_section_snapshot: dict[str, Any] | None,
    model_cls: Any | None = None,
    lock_file: Path | None = None,
) -> None:
    """DEF-05: Remove unclaimed sync job from both state_store and DB so ZERO orphan QUEUED rows remain."""
    try:
        svc.state_store.mutate(
            lambda st: st.get("persistentJobs", {}).pop(job_id, None)
            if (st.get("persistentJobs") or {}).get(job_id, {}).get("status") in {"PENDING_DB", "QUEUED"}
            else None
        )
    except StateStoreFailClosedError:
        pass
    try:
        def _restore(prev: dict[str, Any] | None) -> dict[str, Any]:
            cur_job = (prev or {}).get("job") if isinstance(prev, dict) else None
            if isinstance(cur_job, dict) and str(cur_job.get("jobId") or "") != job_id:
                return prev or {}
            if prev_section_snapshot is not None:
                return copy.deepcopy(prev_section_snapshot)
            return {
                **(prev or {}),
                "job": {
                    **(cur_job or {}),
                    "jobId": job_id,
                    "status": "CANCELLED",
                    "errorMessage": "同步触发未获得执行槽位，已回滚取消（未遗留排队任务）",
                    "updatedAt": _utc_now_iso(),
                    "finishedAt": _utc_now_iso(),
                },
            }

        atomic_merge_document_ai_section(
            session,
            task_id,
            _restore,
            model_cls=model_cls,
            lock_file_path=lock_file,
            commit=True,
        )
    except Exception:  # noqa: BLE001
        logger.debug("rollback_unclaimed_sync_job DB cleanup skipped", exc_info=True)


def claim_next_queued_job(
    svc: DocumentAIService,
    *,
    worker_instance_id: str = _WORKER_INSTANCE_ID,
    lease_seconds: float | None = None,
) -> dict[str, Any] | None:
    try:
        def _op(state: dict[str, Any]) -> dict[str, Any] | None:
            if state.get("remoteBusyUncertain") or state.get("stateIntegrityError"):
                return None
            jobs = state.setdefault("persistentJobs", {})
            for j in jobs.values():
                if isinstance(j, dict) and j.get("status") == "RUNNING":
                    return None
            queued = [
                j for j in jobs.values()
                if isinstance(j, dict) and j.get("status") == "QUEUED" and not j.get("cancelRequested")
            ]
            if not queued:
                return None
            queued.sort(key=lambda item: str(item.get("queuedAt") or ""))
            chosen = queued[0]
            effective_lease = (
                lease_seconds
                if lease_seconds is not None
                else compute_job_lease_seconds(svc, diagnostic_long_run=bool(chosen.get("diagnosticLongRun", False)))
            )
            now = _utc_now()
            chosen["status"] = "RUNNING"
            chosen["workerInstanceId"] = worker_instance_id
            chosen["pid"] = os.getpid()
            chosen["fencingToken"] = int(chosen.get("fencingToken") or 0) + 1
            chosen["startedAt"] = now.isoformat().replace("+00:00", "Z")
            chosen["heartbeatAt"] = chosen["startedAt"]
            chosen["leaseExpiresAt"] = (now + timedelta(seconds=effective_lease)).isoformat().replace("+00:00", "Z")
            chosen["updatedAt"] = chosen["startedAt"]
            return copy.deepcopy(chosen)

        return svc.state_store.mutate(_op)
    except StateStoreFailClosedError:
        return None


def _renew_job_lease(
    svc: DocumentAIService,
    *,
    job_id: str,
    worker_instance_id: str,
    fencing_token: int,
    lease_seconds: float = 120.0,
) -> bool:
    try:
        def _op(state: dict[str, Any]) -> bool:
            job = (state.get("persistentJobs") or {}).get(job_id)
            if not isinstance(job, dict):
                return False
            if (
                job.get("status") != "RUNNING"
                or job.get("workerInstanceId") != worker_instance_id
                or int(job.get("fencingToken") or 0) != int(fencing_token)
                or job.get("cancelRequested")
            ):
                return False
            now = _utc_now()
            job["heartbeatAt"] = now.isoformat().replace("+00:00", "Z")
            job["leaseExpiresAt"] = (now + timedelta(seconds=lease_seconds)).isoformat().replace("+00:00", "Z")
            job["updatedAt"] = job["heartbeatAt"]
            return True

        return bool(svc.state_store.mutate(_op))
    except StateStoreFailClosedError:
        return False


def _finalize_persistent_job(
    svc: DocumentAIService,
    *,
    job_id: str,
    fencing_token: int,
    final_status: str,
    error_message: str = "",
) -> int:
    try:
        def _op(state: dict[str, Any]) -> int:
            jobs = state.setdefault("persistentJobs", {})
            job = jobs.get(job_id)
            if not isinstance(job, dict):
                return 0
            if int(job.get("fencingToken") or 0) != int(fencing_token):
                return 0
            now_iso = _utc_now_iso()
            job["status"] = final_status
            job["errorMessage"] = error_message[:300]
            job["updatedAt"] = now_iso
            job["finishedAt"] = now_iso
            job["leaseExpiresAt"] = None
            return prune_terminal_jobs(state, max_terminal=50, ttl_hours=72.0)

        return int(svc.state_store.mutate(_op) or 0)
    except StateStoreFailClosedError:
        return 0


def _build_legacy_units_from_target_pages(
    *,
    task_id: str,
    target_pages: list[dict[str, Any]],
    side: str,
    trigger: str,
) -> list[dict[str, Any]]:
    """Convert V1 `targetPages` + `side` into unit records for full backward compatibility."""
    sides_to_run = ["old", "new"] if side == "both" else ([side] if side in {"old", "new"} else ["old", "new"])
    units: list[dict[str, Any]] = []
    for page_spec in target_pages:
        pno = int(page_spec["pageNumber"])
        reason = str(page_spec.get("reason") or trigger)
        for s_name in sides_to_run:
            uid = make_deterministic_unit_id(
                task_id=task_id,
                side=s_name,
                page_no=pno,
                bbox_pdf=None,
                coverage_scope="full_page",
            )
            units.append(
                {
                    "unitId": uid,
                    "side": s_name,
                    "docRole": "baseline" if s_name == "old" else "target",
                    "pageNo": pno,
                    "counterpartPageNo": pno,
                    "alignmentType": "matched",
                    "tier": "L3_REMOTE_PP_OCRV5",
                    "coverageScope": "full_page",
                    "bboxPdf": None,
                    "reason": reason,
                    "singleSideSelected": (len(sides_to_run) == 1),
                    "hasSmallFontOrDenseDigits": False,
                    "preserveTableContext": False,
                    "diffIds": [],
                }
            )
    return units


def _rehydrate_visual_prescreen(d: dict[str, Any]) -> VisualPrescreenPageResult:
    reg_d = d.get("registration") if isinstance(d.get("registration"), dict) else {}
    def _to_boxes(raw: Any) -> list[tuple[float, float, float, float]]:
        out: list[tuple[float, float, float, float]] = []
        for b in raw or []:
            if isinstance(b, (list, tuple)) and len(b) == 4:
                out.append((float(b[0]), float(b[1]), float(b[2]), float(b[3])))
        return out

    ov = reg_d.get("validOverlapRectPdf") or [0.0, 0.0, 595.0, 842.0]
    sh_px = reg_d.get("originalShiftPx") or [0.0, 0.0]
    sh_pt = reg_d.get("originalShiftPt") or [0.0, 0.0]
    reg = SafeRegistrationResult(
        applied=bool(reg_d.get("applied", False)),
        pre_registration_diff_ratio=float(reg_d.get("preRegistrationDiffRatio") or 0.0),
        post_registration_diff_ratio=float(reg_d.get("postRegistrationDiffRatio") or 0.0),
        pre_registration_diff_boxes_pdf=_to_boxes(reg_d.get("preRegistrationDiffBoxesPdf")),
        post_registration_diff_boxes_pdf=_to_boxes(reg_d.get("postRegistrationDiffBoxesPdf")),
        transform_matrix_2x3=list(reg_d.get("transformMatrix2x3") or [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]),
        registration_confidence=float(reg_d.get("registrationConfidence") or 0.0),
        original_shift_px=(float(sh_px[0]), float(sh_px[1])),
        original_shift_pt=(float(sh_pt[0]), float(sh_pt[1])),
        valid_overlap_rect_pdf=(float(ov[0]), float(ov[1]), float(ov[2]), float(ov[3])),
        non_overlap_regions_pdf=_to_boxes(reg_d.get("nonOverlapRegionsPdf")),
        position_shift_detected=bool(reg_d.get("positionShiftDetected", False)),
        registration_note=str(reg_d.get("registrationNote") or ""),
    )
    return VisualPrescreenPageResult(
        old_page_no=int(d.get("oldPageNo") or 1),
        new_page_no=int(d.get("newPageNo") or 1),
        dpi=int(d.get("dpi") or 150),
        old_extract_meta=dict(d.get("oldExtract") or {}),
        new_extract_meta=dict(d.get("newExtract") or {}),
        exact_page_pixel_match=bool(d.get("exactPagePixelMatch", False)),
        total_tiles=int(d.get("totalTiles") or 48),
        exact_identical_tiles=int(d.get("exactIdenticalTiles") or 0),
        dhash_candidate_tiles=int(d.get("dhashCandidateTiles") or 0),
        changed_tiles_bboxes_pdf=_to_boxes(d.get("changedTilesBboxesPdf")),
        registration=reg,
        merged_diff_bboxes_pdf=_to_boxes(d.get("mergedDiffBboxesPdf")),
        visual_coverage_ratio=float(d.get("visualCoverageRatio") or 1.0),
        uncovered_regions_pdf=_to_boxes(d.get("uncoveredRegionsPdf")),
        ai_escalation_needed=bool(d.get("aiEscalationNeeded", True)),
        ai_escalation_reason=str(d.get("aiEscalationReason") or ""),
        comparison_mode=str(d.get("comparisonMode") or "VISIBLE_RGB_RENDER"),
        evidence_coverage_boundary=str(d.get("evidenceCoverageBoundary") or "LOW_RES_PRESCREEN_ONLY"),
        min_tile_ssim=float(d["minTileSsim"]) if d.get("minTileSsim") is not None else None,
        imagemask_detail=d.get("imagemaskDetail") if isinstance(d.get("imagemaskDetail"), dict) else None,
        elapsed_ms=float(d.get("elapsedMs") or 0.0),
    )


def _run_live_prescreen_and_template_prior(
    *,
    svc: DocumentAIService,
    task_id: str,
    result_json: dict[str, Any],
    pdf_compare_dir: Path,
    cache_ns: str,
    requested_pages: list[int] | None,
) -> tuple[
    str,
    str,
    dict[int, VisualPrescreenPageResult],
    dict[str, Any] | None,
    DocumentProfile | None,
    TemplateMatchResult | None,
    dict[str, Any] | None,
]:
    """AUD-V31-01: Wire L1-B visual prescreen (incl. 600 DPI ImageMask), C0/C1 cache & approved template prior into live trigger path."""
    cfg = svc.config
    task_dir = Path(pdf_compare_dir) / task_id
    old_pdf = task_dir / "old.pdf"
    new_pdf = task_dir / "new.pdf"
    if not (cfg.perf_opt_enabled and old_pdf.is_file() and new_pdf.is_file()):
        return "", "", {}, None, None, None, None

    try:
        old_sha = _sha256_file(old_pdf)
        new_sha = _sha256_file(new_pdf)
    except OSError:
        return "", "", {}, None, None, None, None

    vis_by_page: dict[int, VisualPrescreenPageResult] = {}
    vis_summary: dict[str, Any] | None = None
    c1_hits = 0
    imagemask_fast_pages = 0
    short_circuit_pages = 0

    if cfg.visual_prescreen_enabled:
        alignments = extract_page_alignments(result_json)
        req_set = {int(p) for p in requested_pages} if requested_pages else None
        limit = max(2, int(cfg.max_pages_per_task) * 2)
        checked = 0
        for al in alignments:
            if al.old_page is None or al.new_page is None:
                continue
            if req_set is not None and al.old_page not in req_set and al.new_page not in req_set:
                continue
            if checked >= limit:
                break
            checked += 1
            pair_digest = hashlib.sha256(
                f"{old_sha}:{new_sha}:{al.old_page}:{al.new_page}:{cfg.base_dpi}".encode("utf-8")
            ).hexdigest()
            c1_key = TieredArtifactKey(
                tier=CacheTier.C1_PAGE_EXTRACT,
                content_sha256=pair_digest,
                version_fingerprint="vis-prescreen-v3.1",
                namespace=cache_ns,
            )
            vp: VisualPrescreenPageResult | None = None
            if cfg.cache_enabled:
                lk = svc._cache.get_artifact(c1_key)
                if lk.hit and isinstance(lk.payload, dict):
                    try:
                        vp = _rehydrate_visual_prescreen(lk.payload)
                        c1_hits += 1
                    except Exception:
                        vp = None
            if vp is None:
                try:
                    vp = prescreen_page_pair_visual(
                        old_pdf,
                        new_pdf,
                        old_page_no=al.old_page,
                        new_page_no=al.new_page,
                        dpi=cfg.base_dpi,
                        max_pixels=cfg.max_image_pixels,
                    )
                    if cfg.cache_enabled:
                        svc._cache.put_artifact(c1_key, payload=vp.to_dict(), is_complete_and_valid=True)
                except Exception:
                    logger.debug("L1-B visual prescreen skipped for %s P%s<->P%s", task_id, al.old_page, al.new_page, exc_info=True)
                    continue
            vis_by_page[al.new_page] = vp
            if vp.comparison_mode.startswith("NATIVE_1BIT_"):
                imagemask_fast_pages += 1
            if vp.exact_page_pixel_match and not vp.ai_escalation_needed:
                short_circuit_pages += 1

        if vis_by_page:
            vis_summary = {
                "pagesScreened": len(vis_by_page),
                "exactMatchShortCircuits": short_circuit_pages,
                "imagemaskFastPages": imagemask_fast_pages,
                "diffPagesDetected": sum(1 for v in vis_by_page.values() if v.merged_diff_bboxes_pdf),
                "c1CacheHits": c1_hits,
            }

    best_tpl: DocumentProfile | None = None
    best_match: TemplateMatchResult | None = None
    tpl_summary: dict[str, Any] | None = None

    if cfg.profile_prior_enabled:
        try:
            prof_dir = Path(pdf_compare_dir).parent / "document_ai" / "profiles"
            if prof_dir.is_dir():
                store = DocumentProfileStore(prof_dir)
                approved_items = [
                    it for it in store.list_profiles()
                    if str(it.get("reviewStatus") or "").upper() == "APPROVED"
                ]
                if approved_items:
                    c0_key = TieredArtifactKey(
                        tier=CacheTier.C0_DOC_PROFILE,
                        content_sha256=new_sha,
                        version_fingerprint=PROFILE_SCHEMA_VERSION,
                        namespace=cache_ns,
                    )
                    live_prof: DocumentProfile | None = None
                    c0_hit = False
                    if cfg.cache_enabled:
                        lk0 = svc._cache.get_artifact(c0_key)
                        if lk0.hit and isinstance(lk0.payload, dict):
                            live_prof = DocumentProfile.from_dict(lk0.payload)
                            c0_hit = True
                    if live_prof is None:
                        live_prof = profile_pdf_document(new_pdf, render_dpi=120)
                        if cfg.cache_enabled:
                            svc._cache.put_artifact(c0_key, payload=live_prof.to_dict(), is_complete_and_valid=True)

                    for item in approved_items[:8]:
                        tid = str(item.get("templateId") or "")
                        tver = str(item.get("templateVersion") or "1.0.0")
                        raw_d = store.load_dict(tid, tver)
                        if not raw_d:
                            continue
                        cand_tpl = DocumentProfile.from_dict(raw_d)
                        m_res = match_document_to_profile(live_prof, cand_tpl)
                        if best_match is None or m_res.match_score > best_match.match_score:
                            best_tpl = cand_tpl
                            best_match = m_res
                    if best_match is not None:
                        tpl_summary = {
                            "templateId": best_match.template_id,
                            "templateVersion": best_match.template_version,
                            "matchStatus": best_match.match_status,
                            "matchScore": round(best_match.match_score, 4),
                            "fallbackToDynamic": best_match.fallback_to_dynamic,
                            "c0CacheHit": c0_hit,
                            "documentDriftFlags": list(best_match.document_drift_flags),
                        }
        except Exception:
            logger.debug("Template profile prior lookup skipped for %s", task_id, exc_info=True)

    return old_sha, new_sha, vis_by_page, vis_summary, best_tpl, best_match, tpl_summary


def execute_claimed_document_ai_job(
    session_factory: Callable[[], Any],
    *,
    job_record: dict[str, Any],
    pdf_compare_dir: Path,
    service: DocumentAIService | None = None,
    renderer: PageImageRenderer | None = None,
    model_cls: Any | None = None,
    heartbeat_interval_seconds: float | None = None,
    fault_hook: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Execute claimed job with P0-1 DB-first finalization, progressive unit checkpoints & V2 ROI/cache/telemetry."""
    svc = service or get_document_ai_service()
    cfg = svc.config
    lock_file = _db_lock_path_for_service(svc)
    task_id = str(job_record["taskId"])
    job_id = str(job_record["jobId"])
    fencing_token = int(job_record["fencingToken"])
    worker_id = str(job_record["workerInstanceId"])
    operator = str(job_record.get("operator") or "system")
    trigger = str(job_record.get("trigger") or "manual")
    side = str(job_record.get("side") or "both")
    target_pages = list(job_record.get("targetPages") or [])
    target_units = list(job_record.get("targetUnits") or [])
    resume_enabled = bool(job_record.get("resume", True))
    diagnostic_long_run = bool(job_record.get("diagnosticLongRun", False))
    sync_deadline_raw = job_record.get("syncDeadlineSeconds")
    sync_deadline_sec = float(sync_deadline_raw) if sync_deadline_raw is not None and float(sync_deadline_raw) > 0 else None
    namespace = str(job_record.get("namespace") or "default")
    plan_meta = dict(job_record.get("planSummary") or {})
    unit_inf_timeout = cfg.inference_timeout_for(cfg.profile, diagnostic_long_run=diagnostic_long_run)
    lease_sec = compute_job_lease_seconds(svc, diagnostic_long_run=diagnostic_long_run)

    if not target_units:
        target_units = _build_legacy_units_from_target_pages(
            task_id=task_id,
            target_pages=target_pages,
            side=side,
            trigger=trigger,
        )

    total_units = len(target_units)
    t_job_start = time.monotonic()
    # Absolute wall-clock task deadline (sync budget < Nginx 60s, explicit extra budget, or bounded ceiling)
    if sync_deadline_sec is not None:
        task_wall_budget_sec = sync_deadline_sec
        hard_deadline_mono: float | None = t_job_start + sync_deadline_sec
    elif cfg.max_task_extra_budget_ms > 0:
        task_wall_budget_sec = cfg.max_task_extra_budget_ms / 1000.0
        hard_deadline_mono = t_job_start + task_wall_budget_sec
    else:
        task_wall_budget_sec = max(
            unit_inf_timeout + 60.0,
            min(
                7200.0,
                max(1, total_units) * (unit_inf_timeout + cfg.connect_timeout_seconds + cfg.write_timeout_seconds) + 60.0,
            ),
        )
        hard_deadline_mono = t_job_start + task_wall_budget_sec
    task_deadline_iso = (_utc_now() + timedelta(seconds=task_wall_budget_sec)).isoformat().replace("+00:00", "Z")

    # Load existing completed results for checkpoint resume (P1-4) while transitioning DB to RUNNING
    prior_completed_by_unit: dict[str, dict[str, Any]] = {}
    with session_factory() as sess:
        def _mark_running(prev: dict[str, Any] | None) -> dict[str, Any]:
            prev_dict = prev or {}
            if resume_enabled:
                for prev_res in prev_dict.get("results") or []:
                    if isinstance(prev_res, dict) and prev_res.get("ok") and prev_res.get("unitId"):
                        prior_completed_by_unit[str(prev_res["unitId"])] = copy.deepcopy(prev_res)
            return {
                **prev_dict,
                "enabled": True,
                "mode": cfg.effective_mode.value,
                "profile": cfg.profile.value,
                "authoritativeSource": "deterministic_engine",
                "verdictMutated": False,
                "diffsMutated": False,
                "coreChecksMutated": False,
                "job": {
                    **(prev_dict.get("job") or {}),
                    "jobId": job_id,
                    "status": "RUNNING",
                    "workerInstanceId": worker_id,
                    "fencingToken": fencing_token,
                    "pid": os.getpid(),
                    "startedAt": job_record.get("startedAt") or _utc_now_iso(),
                    "heartbeatAt": _utc_now_iso(),
                    "leaseExpiresAt": job_record.get("leaseExpiresAt"),
                    "taskDeadlineAt": task_deadline_iso,
                    "diagnosticLongRun": diagnostic_long_run,
                    "effectiveUnitTimeoutSeconds": round(unit_inf_timeout, 2),
                    "totalUnits": total_units,
                    "completedUnits": 0,
                    "resumedUnits": 0,
                    "degradedUnits": 0,
                    "pendingUnits": total_units,
                    "updatedAt": _utc_now_iso(),
                    "finishedAt": None,
                },
            }

        applied, cur_sec = atomic_merge_document_ai_section(
            sess,
            task_id,
            _mark_running,
            model_cls=model_cls,
            lock_file_path=lock_file,
            expected_job_id=job_id,
            commit=True,
        )
        if not applied:
            return cur_sec or {}

    hb = _JobLeaseHeartbeat(
        service=svc,
        job_id=job_id,
        worker_instance_id=worker_id,
        fencing_token=fencing_token,
        lease_seconds=lease_sec,
        interval_seconds=heartbeat_interval_seconds,
    )
    hb.start()

    task_dir = Path(pdf_compare_dir) / task_id
    collected: list[dict[str, Any]] = []
    ok_count = 0
    degraded_count = 0
    resumed_count = 0
    budget_stopped_count = 0
    cancelled = False

    job_telemetry = JobTelemetrySummary(
        task_id=task_id,
        job_id=job_id,
        candidate_generation_ms=float(plan_meta.get("candidateGenerationMs") or 0.0),
        routing_ms=float(plan_meta.get("routingMs") or 0.0),
        user_interactive_wait_ms=0.0,
        planned_naive_calls=int(plan_meta.get("plannedNaiveFullDualCalls") or total_units),
        planned_calls=total_units,
        full_page_calls=int(plan_meta.get("fullPageCalls") or sum(1 for u in target_units if u.get("coverageScope") == "full_page")),
        roi_calls=int(plan_meta.get("roiCalls") or sum(1 for u in target_units if u.get("coverageScope") != "full_page")),
        single_side_calls=int(plan_meta.get("singleSideCalls") or sum(1 for u in target_units if u.get("singleSideSelected"))),
        dual_side_calls=int(plan_meta.get("dualSideCalls") or sum(1 for u in target_units if not u.get("singleSideSelected"))),
        manual_review_units=int(plan_meta.get("manualReviewCount") or 0),
    )

    try:
        for u_idx, unit in enumerate(target_units):
            uid = str(unit["unitId"])
            s_name = str(unit["side"])
            pno = int(unit["pageNo"])
            cpno = unit.get("counterpartPageNo")
            align_type = str(unit.get("alignmentType") or "matched")
            scope = str(unit.get("coverageScope") or "full_page")
            raw_bbox = unit.get("bboxPdf")
            bbox_tuple = tuple(float(v) for v in raw_bbox) if isinstance(raw_bbox, (list, tuple)) and len(raw_bbox) == 4 else None
            reason = str(unit.get("reason") or trigger)
            is_single_side = bool(unit.get("singleSideSelected", False))

            if hb.lost_lease or not _renew_job_lease(
                svc,
                job_id=job_id,
                worker_instance_id=worker_id,
                fencing_token=fencing_token,
                lease_seconds=lease_sec,
            ):
                cancelled = True
                break

            # P1-4 Checkpoint Resume: reuse already-completed unit from DB without re-invoking model!
            if resume_enabled and uid in prior_completed_by_unit:
                reused = copy.deepcopy(prior_completed_by_unit[uid])
                reused["resumedFromCheckpoint"] = True
                collected.append(reused)
                ok_count += 1
                resumed_count += 1
                job_telemetry.checkpoint_resumed_units += 1
                continue

            # Runtime wall-clock deadline enforcement (sync total budget, explicit extra budget, or absolute cap)
            now_mono = time.monotonic()
            remaining_sec = (hard_deadline_mono - now_mono) if hard_deadline_mono is not None else None
            deadline_exceeded = False
            if sync_deadline_sec is not None and remaining_sec is not None and remaining_sec <= 0.5:
                deadline_exceeded = True
            elif (
                sync_deadline_sec is None
                and cfg.max_task_extra_budget_ms > 0
                and u_idx > 0
                and ((now_mono - t_job_start) * 1000.0) >= cfg.max_task_extra_budget_ms
            ):
                deadline_exceeded = True
            elif (
                sync_deadline_sec is None
                and cfg.max_task_extra_budget_ms <= 0
                and u_idx > 0
                and remaining_sec is not None
                and remaining_sec <= 0.5
            ):
                deadline_exceeded = True

            if deadline_exceeded:
                budget_stopped_count += 1
                degraded_count += 1
                collected.append(
                    {
                        "unitId": uid,
                        "requestId": f"BUDGET-{uid}",
                        "side": s_name,
                        "pageNo": pno,
                        "counterpartPageNo": cpno,
                        "alignmentType": align_type,
                        "coverageScope": scope,
                        "reason": reason,
                        "status": "ai_partial",
                        "ok": False,
                        "degraded": True,
                        "degradeReason": "task_budget_exhausted",
                        "errorMessage": f"超出单任务绝对截止时间预算（{task_wall_budget_sec:.1f}s），已停止后续区域调用并保留已完成结果",
                        "pages": [],
                        "elapsedMs": 0.0,
                    }
                )
                continue

            effective_unit_timeout = unit_inf_timeout
            if remaining_sec is not None and (sync_deadline_sec is not None or u_idx > 0):
                effective_unit_timeout = min(unit_inf_timeout, max(0.5, remaining_sec))

            pdf_file = task_dir / f"{s_name}.pdf"
            req_id = f"DAI-{task_id[:12]}-{s_name}-P{pno}-{secrets.token_hex(3).upper()}"
            u_tel = UnitStageTelemetry(
                unit_id=uid,
                side=s_name,
                page_no=pno,
                coverage_scope=scope,
                profile=cfg.profile.value,
                tier=str(unit.get("tier") or ""),
                single_side=is_single_side,
                client_timeout_sec=effective_unit_timeout,
            )
            t_unit_start = time.monotonic()

            rendered_region: RenderedRegion | None = None
            try:
                if renderer is not None:
                    t_r0 = time.monotonic()
                    img_bytes = renderer(pdf_file, pno, cfg.base_dpi, cfg.max_image_pixels)
                    u_tel.pdf_render_ms = (time.monotonic() - t_r0) * 1000.0
                    u_tel.image_bytes_len = len(img_bytes)
                    u_tel.dpi = cfg.base_dpi
                else:
                    rendered_region = render_pdf_region_png(
                        pdf_file,
                        pno,
                        roi_bbox_pdf=bbox_tuple if (cfg.perf_opt_enabled and cfg.roi_enabled) else None,
                        coverage_scope=scope,
                        base_dpi=cfg.base_dpi,
                        adaptive_dpi=bool(cfg.perf_opt_enabled and cfg.adaptive_dpi_enabled),
                        has_small_font_or_dense_digits=bool(unit.get("hasSmallFontOrDenseDigits", False)),
                        fine_numeric_boost=bool(
                            cfg.perf_opt_enabled
                            and cfg.adaptive_dpi_enabled
                            and unit.get("hasSmallFontOrDenseDigits", False)
                            and scope == "single_line"
                        ),
                        is_table=bool(unit.get("preserveTableContext", False)),
                        is_low_quality_scan=("scan" in reason.lower() or "ocr" in reason.lower()),
                        max_pixels=cfg.max_image_pixels,
                        max_payload_bytes=cfg.max_payload_bytes,
                        allow_safe_direct_xobject=bool(cfg.perf_opt_enabled),
                    )
                    img_bytes = rendered_region.image_bytes
                    u_tel.pdf_render_ms = rendered_region.render_ms
                    u_tel.image_bytes_len = len(img_bytes)
                    u_tel.input_pixels_sent = rendered_region.pixel_count
                    u_tel.input_pixels_full_page_est = rendered_region.full_page_pixel_estimate
                    u_tel.dpi = rendered_region.dpi
            except Exception as render_exc:  # noqa: BLE001
                degraded_count += 1
                u_tel.degraded = True
                u_tel.degrade_reason = "render_failed"
                u_tel.total_unit_ms = (time.monotonic() - t_unit_start) * 1000.0
                job_telemetry.degraded_units += 1
                job_telemetry.units.append(u_tel)
                collected.append(
                    {
                        "unitId": uid,
                        "requestId": req_id,
                        "side": s_name,
                        "pageNo": pno,
                        "counterpartPageNo": cpno,
                        "alignmentType": align_type,
                        "coverageScope": scope,
                        "reason": reason,
                        "status": "input_rejected",
                        "ok": False,
                        "degraded": True,
                        "degradeReason": "render_failed",
                        "errorMessage": f"页面区域图像提取失败：{type(render_exc).__name__}: {render_exc}",
                        "pages": [],
                        "elapsedMs": round(u_tel.total_unit_ms, 2),
                    }
                )
                continue

            req = DocumentAIRequest(
                request_id=req_id,
                image_bytes=img_bytes,
                filename=f"{s_name}_page_{pno}_{scope}.png",
                page_no=pno,
                expected_pages=1,
                profile=cfg.profile,
                mime_type="image/png",
                task_id=task_id,
                is_batch=False,
                reason=reason,
                coverage_scope=rendered_region.coverage_scope if rendered_region else scope,
                namespace=namespace,
                preprocessing_version=PREPROCESSING_VERSION,
                render_policy_version=RENDER_POLICY_VERSION,
                diagnostic_long_run=diagnostic_long_run,
                cancel_check=lambda: hb.lost_lease,
            )
            hb.set_active_request_id(req_id)
            try:
                res = svc.parse_page(
                    req,
                    is_sync_interactive=False,
                    timeout_override_seconds=effective_unit_timeout,
                )
            finally:
                hb.set_active_request_id(None)

            # AUD-V2-03: Consistently map BOTH ROI and full-page pixel coordinates to PDF page points
            mapped_pages = res.pages
            if rendered_region is not None and res.pages:
                t_map0 = time.monotonic()
                mapped_pages = map_region_evidence_to_pdf_coords(
                    res.pages,
                    region=rendered_region,
                    target_page_no=pno,
                )
                u_tel.response_process_ms += (time.monotonic() - t_map0) * 1000.0

            entry = res.to_dict()
            entry["pages"] = [p.to_dict() for p in mapped_pages]
            entry["unitId"] = uid
            entry["side"] = s_name
            entry["docRole"] = "baseline" if s_name == "old" else "target"
            entry["pageNo"] = pno
            entry["counterpartPageNo"] = cpno
            entry["alignmentType"] = align_type
            entry["coverageScope"] = rendered_region.coverage_scope if rendered_region else scope
            entry["singleSideSelected"] = is_single_side
            entry["reason"] = reason
            if rendered_region is not None:
                entry["regionRender"] = rendered_region.to_metadata_dict()

            collected.append(entry)
            if res.ok:
                ok_count += 1
            elif res.degraded:
                degraded_count += 1
                job_telemetry.degraded_units += 1

            # Populate stage telemetry
            st_map = res.stage_timings_ms or {}
            u_tel.ok = res.ok
            u_tel.degraded = res.degraded
            u_tel.degrade_reason = res.degrade_reason
            u_tel.cache_tier = res.cache_tier
            u_tel.coalesced = res.coalesced
            u_tel.cache_lookup_ms = float(st_map.get("cacheLookupMs") or 0.0)
            u_tel.single_flight_wait_ms = float(st_map.get("singleFlightWaitMs") or 0.0)
            u_tel.queue_wait_ms = float(st_map.get("queueWaitMs") or 0.0)
            u_tel.request_build_ms = float(st_map.get("requestBuildMs") or 0.0)
            u_tel.network_api_ms = float(st_map.get("networkApiMs") or 0.0)
            u_tel.response_process_ms += float(st_map.get("responseProcessMs") or 0.0)
            u_tel.server_telemetry = res.server_telemetry
            u_tel.remote_execution_state = str((res.metadata or {}).get("remoteExecutionState") or ("not_invoked" if res.cache_hit else "completed"))
            u_tel.useful_evidence_blocks = sum(len(p.text_blocks) + len(p.tables) for p in mapped_pages)

            if res.cache_hit:
                job_telemetry.cache_hits += 1
                if res.cache_tier == "l1":
                    job_telemetry.l1_cache_hits += 1
                elif res.cache_tier == "l2":
                    job_telemetry.l2_cache_hits += 1
                if res.coalesced:
                    job_telemetry.single_flight_coalesced += 1
            elif bool((res.metadata or {}).get("remoteInvoked")):
                job_telemetry.actual_remote_calls += 1

            # Progressive unit persistence (P1-4): immediately checkpoint completed unit to DB
            t_pers0 = time.monotonic()
            with session_factory() as sess:
                _persist_ai_invocation_best_effort(
                    sess,
                    task_id=task_id,
                    result=res,
                    operator=operator,
                )
                if len(target_units) > 1 and u_idx < len(target_units) - 1:
                    completed_now = ok_count + degraded_count
                    atomic_merge_document_ai_section(
                        sess,
                        task_id,
                        lambda prev: {
                            **(prev or {}),
                            "enabled": True,
                            "mode": cfg.effective_mode.value,
                            "profile": cfg.profile.value,
                            "applied": bool(collected),
                            "authoritativeSource": "deterministic_engine",
                            "verdictMutated": False,
                            "diffsMutated": False,
                            "coreChecksMutated": False,
                            "okCount": ok_count,
                            "degradedCount": degraded_count,
                            "results": list(collected),
                            "job": {
                                **((prev or {}).get("job") or {}),
                                "jobId": job_id,
                                "status": "RUNNING",
                                "totalUnits": total_units,
                                "completedUnits": completed_now,
                                "resumedUnits": resumed_count,
                                "degradedUnits": degraded_count,
                                "pendingUnits": max(0, total_units - completed_now),
                                "updatedAt": _utc_now_iso(),
                            },
                        },
                        model_cls=model_cls,
                        lock_file_path=lock_file,
                        expected_job_id=job_id,
                        expected_fencing_token=fencing_token,
                        commit=True,
                    )
            u_tel.evidence_persist_ms = (time.monotonic() - t_pers0) * 1000.0
            u_tel.total_unit_ms = (time.monotonic() - t_unit_start) * 1000.0
            job_telemetry.units.append(u_tel)

            if fault_hook:
                fault_hook(f"after_unit_{u_idx}_persist")

        final_job_status = (
            "CANCELLED"
            if cancelled
            else (
                "COMPLETED"
                if degraded_count == 0 and ok_count > 0
                else ("PARTIAL" if ok_count > 0 and degraded_count > 0 else "DEGRADED")
            )
        )
        advisory_notes: list[str] = []
        if degraded_count > 0:
            advisory_notes.append(
                f"本次外部文档解析存在 {degraded_count} 项降级/异常，已自动回退至确定性对比引擎，未将降级页判定为一致。"
            )
        if budget_stopped_count > 0:
            advisory_notes.append(
                f"因达到单任务耗时预算上限，已停止后续 {budget_stopped_count} 个区域推理并保留已完成证据，建议人工复核剩余区域。"
            )
        if resumed_count > 0:
            advisory_notes.append(f"本次断点续跑复用了 {resumed_count} 个已完成区域，避免重复模型推理。")
        if cfg.effective_mode == DocumentAIMode.SHADOW:
            advisory_notes.append("当前为 SHADOW 影子模式：仅留存辅助证据，不改变权威裁决。")
        elif cfg.effective_mode == DocumentAIMode.ASSIST:
            advisory_notes.append("当前为 ASSIST 辅助复核模式：确定性差异与核心字段护栏保持权威不可覆写。")

        job_telemetry.task_extra_elapsed_ms = (time.monotonic() - t_job_start) * 1000.0
        svc.telemetry.record_job_summary(job_telemetry)
        telemetry_dict = job_telemetry.to_dict()

        # Section 9.2 explicit 5-timeout governance taxonomy
        timeout_taxonomy = {
            "queueTimeoutSeconds": round(cfg.queue_timeout_seconds, 2),
            "connectTimeoutSeconds": round(cfg.connect_timeout_seconds, 2),
            "requestReadTimeoutSeconds": round(unit_inf_timeout, 2),
            "serverExecutionCeilingSeconds": round(
                max(cfg.vl_diagnostic_timeout_seconds if diagnostic_long_run else unit_inf_timeout, unit_inf_timeout),
                2,
            ),
            "e2eTaskDeadlineSeconds": round(task_wall_budget_sec, 2),
        }

        if fault_hook:
            fault_hook("before_final_db_commit")

        with session_factory() as sess:
            # Build read-only deterministic evidence fusion overlay (Section 10.3: tri-dimensional verdict separation)
            row_snap = sess.get(model_cls, task_id) if model_cls is not None else (
                sess.load_for_update(task_id) if hasattr(sess, "load_for_update") else None
            )
            det_res_snap = (
                row_snap.result_json
                if (row_snap is not None and isinstance(getattr(row_snap, "result_json", None), dict))
                else {}
            )
            fusion_overlay = fuse_deterministic_and_ai_evidence(
                deterministic_result=det_res_snap,
                ai_unit_results=collected,
                visual_prescreen_results=list(plan_meta.get("visualPrescreenResults") or []),
                manual_review_units=list(plan_meta.get("manualReviewUnits") or []),
                doc_sha256_old=str(plan_meta.get("docSha256Old") or ""),
                doc_sha256_new=str(plan_meta.get("docSha256New") or ""),
            ).to_dict()

            # AUD-V31-01: Persist ONLY complete, non-degraded read-only fusion evidence into C4 cache
            if (
                cfg.cache_enabled
                and final_job_status == "COMPLETED"
                and plan_meta.get("docSha256Old")
                and plan_meta.get("docSha256New")
            ):
                c4_digest = hashlib.sha256(
                    f"{plan_meta['docSha256Old']}:{plan_meta['docSha256New']}:{cfg.config_hash}".encode("utf-8")
                ).hexdigest()
                svc._cache.put_artifact(
                    TieredArtifactKey(
                        tier=CacheTier.C4_COMPARE_EVIDENCE,
                        content_sha256=c4_digest,
                        version_fingerprint="evidence-fusion-v1.0",
                        namespace=namespace,
                    ),
                    payload=fusion_overlay,
                    is_complete_and_valid=True,
                )

            _applied, final_section = atomic_merge_document_ai_section(
                sess,
                task_id,
                lambda prev: {
                    "enabled": True,
                    "mode": cfg.effective_mode.value,
                    "profile": cfg.profile.value,
                    "applied": True,
                    "authoritativeSource": "deterministic_engine",
                    "verdictMutated": False,
                    "diffsMutated": False,
                    "coreChecksMutated": False,
                    "okCount": ok_count,
                    "degradedCount": degraded_count,
                    "advisoryNotes": advisory_notes,
                    "results": collected,
                    "telemetry": telemetry_dict,
                    "evidenceFusion": fusion_overlay,
                    "visualPrescreenSummary": plan_meta.get("visualPrescreenSummary"),
                    "templateMatchSummary": plan_meta.get("templateMatchSummary"),
                    "job": {
                        **((prev or {}).get("job") or {}),
                        "jobId": job_id,
                        "status": final_job_status,
                        "workerInstanceId": worker_id,
                        "fencingToken": fencing_token,
                        "trigger": trigger,
                        "operator": operator,
                        "requestedPages": [int(p["pageNumber"]) for p in target_pages],
                        "side": side,
                        "totalUnits": total_units,
                        "completedUnits": ok_count + degraded_count,
                        "resumedUnits": resumed_count,
                        "degradedUnits": degraded_count,
                        "pendingUnits": max(0, total_units - (ok_count + degraded_count)),
                        "budgetExhausted": budget_stopped_count > 0,
                        "heartbeatRenewCount": hb.renew_count,
                        "timeoutTaxonomy": timeout_taxonomy,
                        "leaseExpiresAt": None,
                        "updatedAt": _utc_now_iso(),
                        "finishedAt": _utc_now_iso(),
                    },
                },
                model_cls=model_cls,
                lock_file_path=lock_file,
                expected_job_id=job_id,
                expected_fencing_token=fencing_token,
                commit=True,
            )

        if fault_hook:
            fault_hook("after_final_db_commit_before_state_finalize")

        _finalize_persistent_job(svc, job_id=job_id, fencing_token=fencing_token, final_status=final_job_status)
        return final_section or {}
    except Exception as exc:  # noqa: BLE001
        logger.exception("Document AI job %s for task %s failed", job_id, task_id)
        try:
            with session_factory() as sess:
                _applied, failed_section = atomic_merge_document_ai_section(
                    sess,
                    task_id,
                    lambda prev: {
                        **(prev or {}),
                        "enabled": True,
                        "mode": cfg.effective_mode.value,
                        "applied": bool(collected),
                        "authoritativeSource": "deterministic_engine",
                        "verdictMutated": False,
                        "diffsMutated": False,
                        "coreChecksMutated": False,
                        "okCount": ok_count,
                        "degradedCount": degraded_count + 1,
                        "results": collected,
                        "job": {
                            **((prev or {}).get("job") or {}),
                            "jobId": job_id,
                            "status": "FAILED",
                            "fencingToken": fencing_token,
                            "errorMessage": f"{type(exc).__name__}: {exc}"[:300],
                            "leaseExpiresAt": None,
                            "updatedAt": _utc_now_iso(),
                            "finishedAt": _utc_now_iso(),
                        },
                    },
                    model_cls=model_cls,
                    lock_file_path=lock_file,
                    expected_job_id=job_id,
                    expected_fencing_token=fencing_token,
                    commit=True,
                )
        finally:
            _finalize_persistent_job(
                svc,
                job_id=job_id,
                fencing_token=fencing_token,
                final_status="FAILED",
                error_message=f"{type(exc).__name__}: {exc}",
            )
        return failed_section or {}
    finally:
        hb.stop()


def _is_batch_compare_task(session: Any, task_id: str, result_json: dict[str, Any]) -> bool:
    """Authoritative server-side batch provenance check (cannot be bypassed by caller flags)."""
    if bool(result_json.get("requestedIsBatch")) or bool(result_json.get("batchJobId")):
        return True
    src = str(result_json.get("source") or "").strip().lower()
    if src.startswith("batch"):
        return True
    if hasattr(session, "scalar") and not hasattr(session, "load_for_update"):
        try:
            from sqlalchemy import select

            from app.models.batch import BatchJobItemRow

            hit = session.scalar(
                select(BatchJobItemRow.id)
                .where(BatchJobItemRow.compare_task_id == task_id)
                .limit(1)
            )
            if hit is not None:
                return True
        except Exception:
            # Table may not exist in minimal unit-test schemas; fall back cleanly to result_json flags.
            pass
    return False


def trigger_task_document_ai(
    session: Any,
    session_factory: Callable[[], Any],
    *,
    task_id: str,
    pdf_compare_dir: Path,
    operator: str,
    trigger: str = "manual",
    pages: list[int] | None = None,
    side: str = "both",
    strategy: str = "auto",
    resume: bool = True,
    diagnostic_long_run: bool = False,
    org_scope: str = "",
    is_batch: bool = False,
    async_mode: bool = True,
    service: DocumentAIService | None = None,
    renderer: PageImageRenderer | None = None,
    model_cls: Any | None = None,
    fault_hook: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """P0-1 + P0-2 + V2 Plan: Build aligned/ROI execution plan -> reserve PENDING_DB -> DB commit QUEUED -> promote."""
    svc = service or get_document_ai_service()
    cfg = svc.config
    lock_file = _db_lock_path_for_service(svc)

    if cfg.effective_mode == DocumentAIMode.OFF:
        return {
            "accepted": False,
            "status": "disabled",
            "message": "Document AI 当前处于 OFF 状态（DOCUMENT_AI_ENABLED=false），未发起任何外部调用",
        }
    if is_batch and not cfg.batch_allowed:
        return {
            "accepted": False,
            "status": "batch_blocked",
            "message": "批量核验默认禁止触发外部 Document AI，已保持原有确定性链路",
        }

    row_peek = _load_task_row_for_update(session, model_cls, task_id) if hasattr(session, "load_for_update") else (
        session.get(model_cls, task_id) if model_cls is not None else session.get(
            __import__("app.models.pdf_compare", fromlist=["PdfCompareTaskRow"]).PdfCompareTaskRow, task_id
        )
    )
    if row_peek is None:
        raise LookupError(f"未找到 PDF 对比任务：{task_id}")
    res_peek = row_peek.result_json if isinstance(row_peek.result_json, dict) else {}
    if _is_batch_compare_task(session, task_id, res_peek) and not cfg.batch_allowed:
        return {
            "accepted": False,
            "status": "batch_blocked",
            "message": "该任务归属批量核验，默认禁止触发外部 Document AI（防止人工接口绕过批量隔离）",
        }

    t_plan0 = time.monotonic()
    doc_type_ns = str(res_peek.get("documentType") or res_peek.get("docType") or "default").strip().lower() or "default"
    # Strategy-version cache isolation: strict verification NEVER reuses tolerant Document AI caches.
    strategy_ns = str(res_peek.get("strategyVersion") or "").strip().lower()
    if not strategy_ns:
        vmode_peek = str(res_peek.get("verificationMode") or "tolerant").strip().lower()
        dprof_peek = str(res_peek.get("documentProfile") or "none").strip().lower()
        strategy_ns = f"{vmode_peek}:{dprof_peek}"
    # DEF-11: Never fall back to a shared global namespace when org_scope is absent;
    # resolve from caller org_scope -> task requestedOrgScope -> strict task-isolated namespace.
    clean_org = str(org_scope or "").strip().lower() or str(res_peek.get("requestedOrgScope") or "").strip().lower()
    if clean_org:
        cache_ns = f"org:{clean_org}:{doc_type_ns}:{strategy_ns}"
    else:
        cache_ns = f"task:{task_id.strip().lower()}:{doc_type_ns}:{strategy_ns}"
    effective_strategy = "full_page" if (not cfg.perf_opt_enabled or not cfg.roi_enabled) else (strategy or "auto")

    # AUD-V31-01: Run real L1-B visual prescreen (incl. 600 DPI ImageMask), C0/C1 cache & approved template prior
    (
        old_sha,
        new_sha,
        vis_by_page,
        vis_summary,
        tpl_profile,
        tpl_match,
        tpl_summary,
    ) = _run_live_prescreen_and_template_prior(
        svc=svc,
        task_id=task_id,
        result_json=res_peek,
        pdf_compare_dir=pdf_compare_dir,
        cache_ns=cache_ns,
        requested_pages=pages,
    )

    exec_plan = build_document_execution_plan(
        task_id=task_id,
        result_json=res_peek,
        mode=cfg.effective_mode,
        active_profile=cfg.profile,
        requested_pages=pages,
        requested_side=side,
        strategy=effective_strategy,
        max_pages_per_task=cfg.max_pages_per_task,
        max_calls_per_task=cfg.max_calls_per_task,
        max_rois_per_page=cfg.max_rois_per_page,
        max_roi_area_ratio=cfg.max_roi_area_ratio,
        max_extra_budget_ms=cfg.max_task_extra_budget_ms if cfg.max_task_extra_budget_ms > 0 else None,
        is_sync_interactive=not async_mode,
        vl_allowed_in_sync=cfg.vl_allowed_in_sync,
        perf_opt_enabled=cfg.perf_opt_enabled,
        historical_latency_by_key=svc.telemetry.get_historical_samples(),
        template_profile=tpl_profile,
        template_match=tpl_match,
        visual_prescreen_by_page=vis_by_page if vis_by_page else None,
    )
    plan_ms = (time.monotonic() - t_plan0) * 1000.0

    # Persist planned ROI coordinates into C2_REGION_ROI unified cache when present
    if cfg.cache_enabled and old_sha and new_sha and exec_plan.roi_plans:
        c2_digest = hashlib.sha256(f"{old_sha}:{new_sha}:{effective_strategy}:{cfg.profile.value}".encode("utf-8")).hexdigest()
        svc._cache.put_artifact(
            TieredArtifactKey(
                tier=CacheTier.C2_REGION_ROI,
                content_sha256=c2_digest,
                version_fingerprint=PREPROCESSING_VERSION,
                namespace=cache_ns,
            ),
            payload={"roiPlans": [rp.to_dict() for rp in exec_plan.roi_plans]},
            is_complete_and_valid=True,
        )

    if not exec_plan.units:
        # Check if manual-review units were emitted due to profile mismatch/budget
        if exec_plan.manual_review_units:
            return {
                "accepted": False,
                "status": "manual_review_recommended",
                "message": exec_plan.manual_review_units[0].decision_reason,
                "plan": exec_plan.to_dict(),
                "visualPrescreenSummary": vis_summary,
                "templateMatchSummary": tpl_summary,
            }
        if vis_summary and int(vis_summary.get("exactMatchShortCircuits") or 0) > 0:
            return {
                "accepted": False,
                "status": "no_difficult_pages",
                "message": (
                    f"L1-B 确定性视觉预筛确认 {vis_summary['exactMatchShortCircuits']} 页像素完全一致，"
                    "无需发起外部模型调用"
                ),
                "visualPrescreenSummary": vis_summary,
                "templateMatchSummary": tpl_summary,
            }
        return {
            "accepted": False,
            "status": "no_difficult_pages",
            "message": "当前任务无符合条件的困难页或低置信度区域，无需调用外部 Document AI",
            "visualPrescreenSummary": vis_summary,
            "templateMatchSummary": tpl_summary,
        }

    compact_units: list[dict[str, Any]] = []
    for u in exec_plan.units:
        compact_units.append(
            {
                "unitId": u.unit_id,
                "side": u.side,
                "docRole": u.doc_role,
                "pageNo": u.page_no,
                "counterpartPageNo": u.counterpart_page_no,
                "alignmentType": u.alignment_type,
                "tier": u.tier.value,
                "coverageScope": u.roi_candidate.coverage_scope,
                "bboxPdf": list(u.roi_candidate.bbox_pdf) if u.roi_candidate.bbox_pdf is not None else None,
                "reason": ",".join(u.roi_candidate.reasons) or trigger,
                "singleSideSelected": u.single_side_selected,
                "hasSmallFontOrDenseDigits": u.roi_candidate.has_small_font_or_dense_digits,
                "preserveTableContext": u.roi_candidate.preserve_table_context,
                "diffIds": list(u.roi_candidate.diff_ids),
            }
        )

    cleaned_pages = [
        {"pageNumber": pno, "priority": 100, "reason": trigger}
        for pno in dict.fromkeys(int(u["pageNo"]) for u in compact_units)
    ]

    job_id = f"DAJ-{secrets.token_hex(5).upper()}"
    requested_pages = [int(p["pageNumber"]) for p in cleaned_pages]
    max_active = max(1, cfg.queue_maxsize + cfg.max_concurrency)
    compact_manual_units = [
        {
            "unitId": mu.unit_id,
            "side": mu.side,
            "pageNo": mu.page_no,
            "tier": mu.tier.value,
            "decisionReason": mu.decision_reason,
        }
        for mu in exec_plan.manual_review_units
    ]
    compact_vis_results = [v.to_dict() for v in vis_by_page.values()] if vis_by_page else []
    plan_summary = {
        "candidateGenerationMs": round(plan_ms * 0.5, 2),
        "routingMs": round(plan_ms * 0.5, 2),
        "plannedNaiveFullDualCalls": exec_plan.planned_naive_full_dual_calls,
        "plannedRemoteCalls": exec_plan.planned_remote_calls,
        "singleSideCalls": exec_plan.single_side_calls,
        "dualSideCalls": exec_plan.dual_side_calls,
        "roiCalls": exec_plan.roi_calls,
        "fullPageCalls": exec_plan.full_page_calls,
        "manualReviewCount": len(exec_plan.manual_review_units),
        "manualReviewUnits": compact_manual_units,
        "docSha256Old": old_sha,
        "docSha256New": new_sha,
        "visualPrescreenResults": compact_vis_results,
        "visualPrescreenSummary": vis_summary,
        "templateMatchSummary": tpl_summary,
        "budgetTruncated": exec_plan.budget_truncated,
        "budgetNote": exec_plan.budget_note,
    }
    job_entry = {
        "jobId": job_id,
        "taskId": task_id,
        "status": "PENDING_DB",
        "trigger": trigger,
        "operator": operator,
        "side": side,
        "strategy": effective_strategy,
        "resume": bool(resume),
        "diagnosticLongRun": bool(diagnostic_long_run),
        "syncDeadlineSeconds": float(cfg.sync_total_budget_seconds) if not async_mode else None,
        "namespace": cache_ns,
        "targetPages": cleaned_pages,
        "targetUnits": compact_units,
        "planSummary": plan_summary,
        "fencingToken": 0,
        "workerInstanceId": None,
        "cancelRequested": False,
        "queuedAt": _utc_now_iso(),
        "updatedAt": _utc_now_iso(),
    }

    # DEF-05: Pre-admission guard for synchronous execution BEFORE mutating DB or state_store
    if not async_mode:
        if cfg.profile.value == "vl" and not cfg.vl_allowed_in_sync:
            return {
                "accepted": False,
                "status": "sync_not_allowed",
                "message": "PaddleOCR-VL-1.8 禁止在同步接口执行，请改用 async=true 异步队列模式",
            }
        snap_pre = svc.state_store.read_snapshot()
        if snap_pre.get("stateIntegrityError"):
            return {
                "accepted": False,
                "status": "state_store_error",
                "message": str(snap_pre.get("stateIntegrityError")),
            }
        if snap_pre.get("remoteBusyUncertain"):
            return {
                "accepted": False,
                "status": "server_busy",
                "message": f"远端模型服务处于忙碌未确认状态（Fail-Closed）：{snap_pre.get('remoteBusyReason') or '前次超时/中断未确认完成'}",
            }
        if any(
            isinstance(j, dict) and j.get("status") == "RUNNING"
            for j in (snap_pre.get("persistentJobs") or {}).values()
        ):
            return {
                "accepted": False,
                "status": "server_busy",
                "message": "当前已有 Document AI 任务正在执行，同步请求已拒绝（请改用 async=true 排队）",
            }

    ok_res, res_code, res_msg, existing_job = svc.state_store.atomic_reserve_job_slot(
        job_entry=job_entry,
        max_active_jobs=max_active,
    )
    if not ok_res:
        resp: dict[str, Any] = {"accepted": False, "status": res_code, "message": res_msg}
        if existing_job is not None:
            resp["job"] = existing_job
        return resp

    outcome_box: dict[str, Any] = {}
    prev_section_before_enqueue: dict[str, Any] | None = None
    try:
        if fault_hook:
            fault_hook("before_enqueue_db_commit")

        def _atomic_enqueue(prev: dict[str, Any] | None) -> dict[str, Any]:
            nonlocal prev_section_before_enqueue
            prev_section_before_enqueue = copy.deepcopy(prev) if isinstance(prev, dict) else None
            db_job = (prev or {}).get("job") if isinstance(prev, dict) else None
            if isinstance(db_job, dict) and db_job.get("status") in {"QUEUED", "RUNNING"}:
                outcome_box["rejected"] = {
                    "accepted": False,
                    "status": "already_running",
                    "job": db_job,
                    "message": f"该对比任务已有进行中的 Document AI 辅助任务（{db_job.get('jobId')}）",
                }
                return prev or {}
            return {
                **(prev or {}),
                "enabled": True,
                "mode": cfg.effective_mode.value,
                "profile": cfg.profile.value,
                "applied": bool((prev or {}).get("results")),
                "authoritativeSource": "deterministic_engine",
                "verdictMutated": False,
                "diffsMutated": False,
                "coreChecksMutated": False,
                "results": list((prev or {}).get("results") or []),
                "job": {
                    "jobId": job_id,
                    "status": "QUEUED",
                    "fencingToken": 0,
                    "trigger": trigger,
                    "operator": operator,
                    "requestedPages": requested_pages,
                    "side": side,
                    "strategy": effective_strategy,
                    "totalUnits": len(compact_units),
                    "completedUnits": 0,
                    "pendingUnits": len(compact_units),
                    "planSummary": plan_summary,
                    "queuedAt": job_entry["queuedAt"],
                    "updatedAt": _utc_now_iso(),
                    "startedAt": None,
                    "finishedAt": None,
                },
            }

        _applied, queued_section = atomic_merge_document_ai_section(
            session,
            task_id,
            _atomic_enqueue,
            model_cls=model_cls,
            lock_file_path=lock_file,
            commit=True,
        )
        if "rejected" in outcome_box:
            svc.state_store.mutate(lambda st: st.get("persistentJobs", {}).pop(job_id, None))
            return outcome_box["rejected"]
    except Exception:
        try:
            svc.state_store.mutate(lambda st: st.get("persistentJobs", {}).pop(job_id, None))
        except Exception:
            pass
        raise

    if fault_hook:
        fault_hook("after_enqueue_db_commit_before_state_promote")
    svc.state_store.mutate(
        lambda st: st["persistentJobs"][job_id].__setitem__("status", "QUEUED")
        if job_id in st.get("persistentJobs", {})
        else None
    )

    if async_mode:
        _DISPATCHER.start(
            session_factory=session_factory,
            pdf_compare_dir=pdf_compare_dir,
            service=svc,
            renderer=renderer,
            model_cls=model_cls,
        )
        return {
            "accepted": True,
            "status": "QUEUED",
            "job": (queued_section or {}).get("job"),
            "documentAi": queued_section,
        }

    # DEF-05: Claim ONLY this exact `job_id` (never steal older queued tasks); roll back if busy!
    claimed = claim_specific_queued_job(svc, job_id=job_id, worker_instance_id=_WORKER_INSTANCE_ID)
    if claimed is None:
        _rollback_unclaimed_sync_job(
            session,
            svc,
            task_id=task_id,
            job_id=job_id,
            prev_section_snapshot=prev_section_before_enqueue,
            model_cls=model_cls,
            lock_file=lock_file,
        )
        return {
            "accepted": False,
            "status": "server_busy",
            "message": "无法领取全局推理槽位（远端忙碌或已有其他任务执行中），已回滚清理未遗留排队任务",
        }
    final_section = execute_claimed_document_ai_job(
        session_factory,
        job_record=claimed,
        pdf_compare_dir=pdf_compare_dir,
        service=svc,
        renderer=renderer,
        model_cls=model_cls,
    )
    return {
        "accepted": True,
        "status": str((final_section.get("job") or {}).get("status") or "COMPLETED"),
        "job": final_section.get("job"),
        "documentAi": final_section,
    }


def cancel_task_document_ai(
    session: Any,
    *,
    task_id: str,
    service: DocumentAIService | None = None,
    model_cls: Any | None = None,
) -> dict[str, Any]:
    svc = service or get_document_ai_service()
    lock_file = _db_lock_path_for_service(svc)
    cancelled_info: dict[str, Any] = {"cancelled": False, "status": "not_active"}

    def _cancel_op(state: dict[str, Any]) -> None:
        for job in (state.get("persistentJobs") or {}).values():
            if isinstance(job, dict) and job.get("taskId") == task_id and job.get("status") in {"PENDING_DB", "QUEUED", "RUNNING"}:
                job["cancelRequested"] = True
                if job["status"] in {"PENDING_DB", "QUEUED"}:
                    job["status"] = "CANCELLED"
                    job["finishedAt"] = _utc_now_iso()
                    cancelled_info.update({"cancelled": True, "status": "CANCELLED", "jobId": job["jobId"]})
                else:
                    cancelled_info.update({"cancelled": True, "status": "CANCEL_REQUESTED", "jobId": job["jobId"]})
                job["updatedAt"] = _utc_now_iso()

    try:
        svc.state_store.mutate(_cancel_op)
    except StateStoreFailClosedError as exc:
        return {"cancelled": False, "status": "state_store_error", "message": str(exc)}

    if cancelled_info.get("status") == "CANCELLED":
        atomic_merge_document_ai_section(
            session,
            task_id,
            lambda prev: {
                **(prev or {}),
                "job": {
                    **((prev or {}).get("job") or {}),
                    "status": "CANCELLED",
                    "updatedAt": _utc_now_iso(),
                    "finishedAt": _utc_now_iso(),
                },
            },
            model_cls=model_cls,
            lock_file_path=lock_file,
            commit=True,
        )
    return cancelled_info


def recover_interrupted_document_ai_jobs(
    session: Any,
    *,
    service: DocumentAIService | None = None,
    model_cls: Any | None = None,
) -> dict[str, int]:
    """P0-1 + P0-4 + P1-2: Complete, bounded reconciliation via `persistentJobs` active index."""
    svc = service or get_document_ai_service()
    lock_file = _db_lock_path_for_service(svc)
    now = _utc_now()
    snap = svc.state_store.read_snapshot()

    stats = {"promoted": 0, "orphansCleaned": 0, "syncedTerminal": 0, "interrupted": 0, "pruned": 0}
    if snap.get("stateIntegrityError"):
        return stats

    jobs_snapshot = dict(snap.get("persistentJobs") or {})
    for jid, job in jobs_snapshot.items():
        if not isinstance(job, dict):
            continue
        status = str(job.get("status") or "")
        task_id = str(job.get("taskId") or "")
        if status not in {"PENDING_DB", "RUNNING"} or not task_id:
            continue

        try:
            row = _load_task_row_for_update(session, model_cls, task_id) if hasattr(session, "load_for_update") else (
                session.get(model_cls, task_id) if model_cls is not None else session.get(
                    __import__("app.models.pdf_compare", fromlist=["PdfCompareTaskRow"]).PdfCompareTaskRow, task_id
                )
            )
        except Exception:
            row = None

        db_res = row.result_json if (row is not None and isinstance(row.result_json, dict)) else {}
        db_dai = db_res.get("documentAi") if isinstance(db_res.get("documentAi"), dict) else {}
        db_job = db_dai.get("job") if isinstance(db_dai.get("job"), dict) else {}
        db_job_id = str(db_job.get("jobId") or "")
        db_status = str(db_job.get("status") or "")

        if status == "PENDING_DB":
            pid = job.get("reservedByPid")
            if db_job_id == jid and db_status == "QUEUED":
                svc.state_store.mutate(
                    lambda st, _j=jid: st["persistentJobs"][_j].__setitem__("status", "QUEUED")
                    if _j in st.get("persistentJobs", {}) and st["persistentJobs"][_j].get("status") == "PENDING_DB"
                    else None
                )
                stats["promoted"] += 1
            elif not _pid_alive(pid):
                svc.state_store.mutate(lambda st, _j=jid: st.get("persistentJobs", {}).pop(_j, None))
                stats["orphansCleaned"] += 1
            continue

        if db_job_id == jid and db_status in _TERMINAL_JOB_STATUSES:
            stats["pruned"] += _finalize_persistent_job(
                svc,
                job_id=jid,
                fencing_token=int(job.get("fencingToken") or 0),
                final_status=db_status,
            )
            stats["syncedTerminal"] += 1
            continue

        lease_dt = _parse_iso_utc(job.get("leaseExpiresAt"))
        pid = job.get("pid")
        pid_dead = isinstance(pid, int) and not _pid_alive(pid)
        lease_expired = lease_dt is None or lease_dt <= now

        if not pid_dead and not lease_expired:
            continue

        stats["pruned"] += _finalize_persistent_job(
            svc,
            job_id=jid,
            fencing_token=int(job.get("fencingToken") or 0),
            final_status="INTERRUPTED",
            error_message="Worker 异常退出或租约过期导致任务中断；未自动重跑以防远端叠加推理",
        )
        if row is not None and db_job_id == jid:
            atomic_merge_document_ai_section(
                session,
                task_id,
                lambda prev: {
                    **(prev or {}),
                    "job": {
                        **((prev or {}).get("job") or {}),
                        "status": "INTERRUPTED",
                        "errorMessage": "Worker 异常退出或租约过期导致辅助任务中断；请确认远端模型机状态后再决定是否重新触发",
                        "leaseExpiresAt": None,
                        "updatedAt": _utc_now_iso(),
                        "finishedAt": _utc_now_iso(),
                    },
                },
                model_cls=model_cls,
                lock_file_path=lock_file,
                expected_job_id=jid,
                commit=True,
            )
        stats["interrupted"] += 1

    # Also reconcile DB-side orphaned RUNNING jobs absent from `persistentJobs`
    # (e.g. legacy tasks or after state-file recreation / ack-idle), honoring active leases.
    if hasattr(session, "scalars") and not hasattr(session, "load_for_update"):
        try:
            from sqlalchemy import select

            resolved_model = model_cls
            if resolved_model is None:
                from app.models.pdf_compare import PdfCompareTaskRow as resolved_model

            seen_job_ids = set(jobs_snapshot.keys())
            rows = list(session.scalars(select(resolved_model).order_by(resolved_model.updated_at.desc()).limit(200)))
            for db_row in rows:
                db_res = db_row.result_json if isinstance(db_row.result_json, dict) else {}
                db_dai = db_res.get("documentAi") if isinstance(db_res.get("documentAi"), dict) else {}
                db_job = db_dai.get("job") if isinstance(db_dai.get("job"), dict) else {}
                db_jid = str(db_job.get("jobId") or "")
                db_st = str(db_job.get("status") or "")
                # DEF-05: Reconcile BOTH orphaned RUNNING rows and orphaned historical QUEUED rows absent from persistentJobs
                if db_st == "QUEUED" and db_jid and db_jid not in seen_job_ids:
                    applied, _ = atomic_merge_document_ai_section(
                        session,
                        str(db_row.id),
                        lambda prev: {
                            **(prev or {}),
                            "job": {
                                **((prev or {}).get("job") or {}),
                                "status": "INTERRUPTED",
                                "errorMessage": "检测到历史孤儿 QUEUED 辅助任务（不在持久化调度队列中），已自动收敛为 INTERRUPTED",
                                "leaseExpiresAt": None,
                                "updatedAt": _utc_now_iso(),
                                "finishedAt": _utc_now_iso(),
                            },
                        },
                        model_cls=resolved_model,
                        lock_file_path=lock_file,
                        expected_job_id=db_jid,
                        commit=True,
                    )
                    if applied:
                        stats["orphansCleaned"] += 1
                    continue
                if db_st != "RUNNING" or not db_jid or db_jid in seen_job_ids:
                    continue
                lease_dt = _parse_iso_utc(db_job.get("leaseExpiresAt"))
                pid = db_job.get("pid")
                pid_dead = isinstance(pid, int) and not _pid_alive(pid)
                lease_expired = lease_dt is None or lease_dt <= now
                if not pid_dead and not lease_expired:
                    continue
                applied, _ = atomic_merge_document_ai_section(
                    session,
                    str(db_row.id),
                    lambda prev: {
                        **(prev or {}),
                        "job": {
                            **((prev or {}).get("job") or {}),
                            "status": "INTERRUPTED",
                            "errorMessage": "Worker 异常退出或租约过期导致辅助任务中断；请确认远端模型机状态后再决定是否重新触发",
                            "leaseExpiresAt": None,
                            "updatedAt": _utc_now_iso(),
                            "finishedAt": _utc_now_iso(),
                        },
                    },
                    model_cls=resolved_model,
                    lock_file_path=lock_file,
                    expected_job_id=db_jid,
                    commit=True,
                )
                if applied:
                    stats["interrupted"] += 1
        except Exception:
            logger.debug("DB orphan document_ai job scan skipped", exc_info=True)

    try:
        pruned = svc.state_store.mutate(lambda st: prune_terminal_jobs(st, max_terminal=50, ttl_hours=72.0))
        stats["pruned"] += int(pruned or 0)
    except StateStoreFailClosedError:
        pass
    return stats

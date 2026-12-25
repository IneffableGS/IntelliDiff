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
import logging
import os
import secrets
import socket
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

from app.services.document_ai.protocol import (
    DocumentAIMode,
    DocumentAIRequest,
    DocumentAIResult,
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


def compute_job_lease_seconds(svc: DocumentAIService) -> float:
    """P0-4: Dynamic lease strictly exceeding the active profile's inference timeout."""
    inf_timeout = svc.config.inference_timeout_for(svc.config.profile)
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


def claim_next_queued_job(
    svc: DocumentAIService,
    *,
    worker_instance_id: str = _WORKER_INSTANCE_ID,
    lease_seconds: float | None = None,
) -> dict[str, Any] | None:
    effective_lease = lease_seconds if lease_seconds is not None else compute_job_lease_seconds(svc)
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
    """Execute claimed job with P0-1 DB-first finalization & P0-4 background lease heartbeat."""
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
    lease_sec = compute_job_lease_seconds(svc)

    render_fn = renderer or (
        lambda p, pno, d, mp: render_pdf_page_png(p, pno, dpi=d, max_pixels=mp)
    )

    with session_factory() as sess:
        applied, cur_sec = atomic_merge_document_ai_section(
            sess,
            task_id,
            lambda prev: {
                **(prev or {}),
                "enabled": True,
                "mode": cfg.effective_mode.value,
                "profile": cfg.profile.value,
                "authoritativeSource": "deterministic_engine",
                "verdictMutated": False,
                "diffsMutated": False,
                "coreChecksMutated": False,
                "job": {
                    **((prev or {}).get("job") or {}),
                    "jobId": job_id,
                    "status": "RUNNING",
                    "workerInstanceId": worker_id,
                    "fencingToken": fencing_token,
                    "pid": os.getpid(),
                    "startedAt": job_record.get("startedAt") or _utc_now_iso(),
                    "heartbeatAt": _utc_now_iso(),
                    "leaseExpiresAt": job_record.get("leaseExpiresAt"),
                    "updatedAt": _utc_now_iso(),
                    "finishedAt": None,
                },
            },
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
    sides_to_run = ["old", "new"] if side == "both" else ([side] if side in {"old", "new"} else ["old", "new"])

    collected: list[dict[str, Any]] = []
    ok_count = 0
    degraded_count = 0
    cancelled = False

    try:
        for page_spec in target_pages:
            pno = int(page_spec["pageNumber"])
            reason = str(page_spec.get("reason") or trigger)
            for s_name in sides_to_run:
                if hb.lost_lease or not _renew_job_lease(
                    svc,
                    job_id=job_id,
                    worker_instance_id=worker_id,
                    fencing_token=fencing_token,
                    lease_seconds=lease_sec,
                ):
                    cancelled = True
                    break

                pdf_file = task_dir / f"{s_name}.pdf"
                req_id = f"DAI-{task_id[:12]}-{s_name}-P{pno}-{secrets.token_hex(3).upper()}"
                try:
                    img_bytes = render_fn(pdf_file, pno, 150, cfg.max_image_pixels)
                except Exception as render_exc:  # noqa: BLE001
                    degraded_count += 1
                    collected.append(
                        {
                            "requestId": req_id,
                            "side": s_name,
                            "pageNo": pno,
                            "reason": reason,
                            "status": "input_rejected",
                            "ok": False,
                            "degraded": True,
                            "degradeReason": "render_failed",
                            "errorMessage": f"页面图像提取失败：{type(render_exc).__name__}: {render_exc}",
                            "pages": [],
                            "elapsedMs": 0.0,
                        }
                    )
                    continue

                req = DocumentAIRequest(
                    request_id=req_id,
                    image_bytes=img_bytes,
                    filename=f"{s_name}_page_{pno}.png",
                    page_no=pno,
                    expected_pages=1,
                    profile=cfg.profile,
                    mime_type="image/png",
                    task_id=task_id,
                    is_batch=False,
                    reason=reason,
                )
                hb.set_active_request_id(req_id)
                try:
                    res = svc.parse_page(req, is_sync_interactive=False)
                finally:
                    hb.set_active_request_id(None)

                entry = res.to_dict()
                entry["side"] = s_name
                entry["pageNo"] = pno
                entry["reason"] = reason
                collected.append(entry)
                if res.ok:
                    ok_count += 1
                elif res.degraded:
                    degraded_count += 1

                with session_factory() as sess:
                    _persist_ai_invocation_best_effort(
                        sess,
                        task_id=task_id,
                        result=res,
                        operator=operator,
                    )
            if cancelled:
                break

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
        if cfg.effective_mode == DocumentAIMode.SHADOW:
            advisory_notes.append("当前为 SHADOW 影子模式：仅留存辅助证据，不改变权威裁决。")
        elif cfg.effective_mode == DocumentAIMode.ASSIST:
            advisory_notes.append("当前为 ASSIST 辅助复核模式：确定性差异与核心字段护栏保持权威不可覆写。")

        if fault_hook:
            fault_hook("before_final_db_commit")

        with session_factory() as sess:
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
                        "heartbeatRenewCount": hb.renew_count,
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
    is_batch: bool = False,
    async_mode: bool = True,
    service: DocumentAIService | None = None,
    renderer: PageImageRenderer | None = None,
    model_cls: Any | None = None,
    fault_hook: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """P0-1 + P0-2: Atomic reserve PENDING_DB -> DB commit QUEUED -> promote QUEUED (with full rollback)."""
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
    if pages:
        cleaned_pages = [
            {"pageNumber": int(p), "priority": 100, "reason": "manual_selected"}
            for p in dict.fromkeys(int(x) for x in pages if int(x) > 0)
        ][: cfg.max_pages_per_task]
    else:
        cleaned_pages = _extract_candidate_pages_from_task_result(
            res_peek,
            max_pages=cfg.max_pages_per_task,
        )
    if not cleaned_pages:
        return {
            "accepted": False,
            "status": "no_difficult_pages",
            "message": "当前任务无符合条件的困难页或低置信度区域，无需调用外部 Document AI",
        }

    job_id = f"DAJ-{secrets.token_hex(5).upper()}"
    requested_pages = [int(p["pageNumber"]) for p in cleaned_pages]
    max_active = max(1, cfg.queue_maxsize + cfg.max_concurrency)
    job_entry = {
        "jobId": job_id,
        "taskId": task_id,
        "status": "PENDING_DB",
        "trigger": trigger,
        "operator": operator,
        "side": side,
        "targetPages": cleaned_pages,
        "fencingToken": 0,
        "workerInstanceId": None,
        "cancelRequested": False,
        "queuedAt": _utc_now_iso(),
        "updatedAt": _utc_now_iso(),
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
    try:
        if fault_hook:
            fault_hook("before_enqueue_db_commit")

        def _atomic_enqueue(prev: dict[str, Any] | None) -> dict[str, Any]:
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

    claimed = claim_next_queued_job(svc, worker_instance_id=_WORKER_INSTANCE_ID)
    if claimed is None:
        return {
            "accepted": False,
            "status": "server_busy",
            "message": "无法领取全局推理槽位（远端忙碌或已有其他任务执行中）",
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
                if db_job.get("status") != "RUNNING" or not db_jid or db_jid in seen_job_ids:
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

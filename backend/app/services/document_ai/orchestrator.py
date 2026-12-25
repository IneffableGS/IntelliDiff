"""Reliable Persistent PDF Compare <-> Document AI Business Orchestrator (P0-2, P0-3, P0-4)."""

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
from app.services.document_ai.state_store import StateStoreFailClosedError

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
    with _DB_MERGE_THREAD_LOCK:
        if lock_file_path is None:
            yield
            return
        lock_file_path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(lock_file_path, "a+b")
        try:
            if os.name == "posix":
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            yield
        finally:
            if os.name == "posix":
                try:
                    import fcntl

                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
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


def atomic_merge_document_ai_section(
    session: Any,
    task_id: str,
    updater: Callable[[dict[str, Any] | None], dict[str, Any]],
    *,
    model_cls: Any | None = None,
    lock_file_path: Path | None = None,
    expected_job_id: str | None = None,
    expected_fencing_token: int | None = None,
) -> tuple[bool, dict[str, Any] | None]:
    from sqlalchemy import select

    if model_cls is None:
        from app.models.pdf_compare import PdfCompareTaskRow as model_cls

    with _cross_process_db_merge_lock(lock_file_path):
        bind = session.get_bind()
        is_mysql = bind is not None and getattr(bind.dialect, "name", "") == "mysql"
        stmt = select(model_cls).where(model_cls.id == task_id).execution_options(populate_existing=True)
        if is_mysql:
            stmt = stmt.with_for_update()
        row = session.scalar(stmt)
        if row is None:
            raise LookupError(f"未找到 PDF 对比任务：{task_id}")

        orig_result = row.result_json if isinstance(row.result_json, dict) else {}
        current_dai = orig_result.get("documentAi") if isinstance(orig_result.get("documentAi"), dict) else None

        if expected_job_id is not None or expected_fencing_token is not None:
            cur_job = (current_dai or {}).get("job") if isinstance(current_dai, dict) else None
            if not isinstance(cur_job, dict):
                return False, current_dai
            if expected_job_id is not None and str(cur_job.get("jobId") or "") != expected_job_id:
                return False, current_dai
            if expected_fencing_token is not None and int(cur_job.get("fencingToken") or 0) != int(expected_fencing_token):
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
        return True, updated_dai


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
    except Exception:  # noqa: BLE001
        logger.debug("document_ai ai_invocation_log persist skipped", exc_info=True)


def _db_lock_path_for_service(svc: DocumentAIService) -> Path:
    return svc.state_store.state_path.with_suffix(".dbmerge.lock")


class PersistentDocumentAIDispatcher:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._worker: threading.Thread | None = None
        self._session_factory: Callable[[], Any] | None = None
        self._pdf_compare_dir: Path | None = None
        self._service: DocumentAIService | None = None
        self._renderer: PageImageRenderer | None = None
        self._model_cls: Any | None = None

    def ensure_started(
        self,
        *,
        session_factory: Callable[[], Any],
        pdf_compare_dir: Path,
        service: DocumentAIService,
        renderer: PageImageRenderer | None = None,
        model_cls: Any | None = None,
    ) -> None:
        with self._lock:
            self._session_factory = session_factory
            self._pdf_compare_dir = pdf_compare_dir
            self._service = service
            if renderer is not None:
                self._renderer = renderer
            if model_cls is not None:
                self._model_cls = model_cls
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(
                    target=self._run_loop,
                    name="document-ai-persistent-dispatcher",
                    daemon=True,
                )
                self._worker.start()
            self._wake.set()

    def _run_loop(self) -> None:
        while True:
            self._wake.wait(timeout=2.0)
            self._wake.clear()
            with self._lock:
                sf = self._session_factory
                pdir = self._pdf_compare_dir
                svc = self._service
                rend = self._renderer
                mcls = self._model_cls
            if sf is None or pdir is None or svc is None:
                continue
            while True:
                claimed = claim_next_queued_job(svc, worker_instance_id=_WORKER_INSTANCE_ID)
                if claimed is None:
                    break
                execute_claimed_document_ai_job(
                    sf,
                    job_record=claimed,
                    pdf_compare_dir=pdir,
                    service=svc,
                    renderer=rend,
                    model_cls=mcls,
                )


_DISPATCHER = PersistentDocumentAIDispatcher()


def claim_next_queued_job(
    svc: DocumentAIService,
    *,
    worker_instance_id: str = _WORKER_INSTANCE_ID,
    lease_seconds: float = 120.0,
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
            now = _utc_now()
            chosen["status"] = "RUNNING"
            chosen["workerInstanceId"] = worker_instance_id
            chosen["pid"] = os.getpid()
            chosen["fencingToken"] = int(chosen.get("fencingToken") or 0) + 1
            chosen["startedAt"] = now.isoformat().replace("+00:00", "Z")
            chosen["heartbeatAt"] = chosen["startedAt"]
            chosen["leaseExpiresAt"] = (now + timedelta(seconds=lease_seconds)).isoformat().replace("+00:00", "Z")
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
) -> None:
    try:
        def _op(state: dict[str, Any]) -> None:
            jobs = state.setdefault("persistentJobs", {})
            job = jobs.get(job_id)
            if not isinstance(job, dict):
                return
            if int(job.get("fencingToken") or 0) != int(fencing_token):
                return
            now_iso = _utc_now_iso()
            job["status"] = final_status
            job["errorMessage"] = error_message[:300]
            job["updatedAt"] = now_iso
            job["finishedAt"] = now_iso
            job["leaseExpiresAt"] = None
            terminal_ids = [
                jid for jid, rec in jobs.items()
                if isinstance(rec, dict) and rec.get("status") in _TERMINAL_JOB_STATUSES
            ]
            if len(terminal_ids) > 100:
                terminal_ids.sort(key=lambda jid: str(jobs[jid].get("updatedAt") or ""))
                for old_id in terminal_ids[: len(terminal_ids) - 100]:
                    jobs.pop(old_id, None)

        svc.state_store.mutate(_op)
    except StateStoreFailClosedError:
        pass


def execute_claimed_document_ai_job(
    session_factory: Callable[[], Any],
    *,
    job_record: dict[str, Any],
    pdf_compare_dir: Path,
    service: DocumentAIService | None = None,
    renderer: PageImageRenderer | None = None,
    model_cls: Any | None = None,
) -> dict[str, Any]:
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
        )
        sess.commit()
        if not applied:
            return cur_sec or {}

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
                if not _renew_job_lease(
                    svc,
                    job_id=job_id,
                    worker_instance_id=worker_id,
                    fencing_token=fencing_token,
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
                res = svc.parse_page(req, is_sync_interactive=False)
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
                    sess.commit()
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

        _finalize_persistent_job(svc, job_id=job_id, fencing_token=fencing_token, final_status=final_job_status)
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
                        "leaseExpiresAt": None,
                        "updatedAt": _utc_now_iso(),
                        "finishedAt": _utc_now_iso(),
                    },
                },
                model_cls=model_cls,
                lock_file_path=lock_file,
                expected_job_id=job_id,
                expected_fencing_token=fencing_token,
            )
            sess.commit()
            return final_section or {}
    except Exception as exc:  # noqa: BLE001
        logger.exception("Document AI job %s for task %s failed", job_id, task_id)
        _finalize_persistent_job(
            svc,
            job_id=job_id,
            fencing_token=fencing_token,
            final_status="FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
        )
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
            )
            sess.commit()
            return failed_section or {}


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
) -> dict[str, Any]:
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

    snap = svc.state_store.read_snapshot()
    if snap.get("stateIntegrityError"):
        return {
            "accepted": False,
            "status": "state_store_error",
            "message": str(snap["stateIntegrityError"]),
        }
    if snap.get("remoteBusyUncertain"):
        return {
            "accepted": False,
            "status": "server_busy",
            "message": f"远端模型服务处于忙碌未确认状态（Fail-Closed）：{snap.get('remoteBusyReason')}",
        }

    active_jobs = [
        j for j in (snap.get("persistentJobs") or {}).values()
        if isinstance(j, dict) and j.get("status") in {"QUEUED", "RUNNING"}
    ]
    if len(active_jobs) >= max(1, cfg.queue_maxsize + cfg.max_concurrency):
        return {
            "accepted": False,
            "status": "queue_full",
            "message": f"全局 Document AI 持久化队列已满（{len(active_jobs)}/{cfg.queue_maxsize + cfg.max_concurrency}），已快速降级",
        }

    if model_cls is None:
        from app.models.pdf_compare import PdfCompareTaskRow as model_cls
    row_peek = session.get(model_cls, task_id)
    if row_peek is None:
        raise LookupError(f"未找到 PDF 对比任务：{task_id}")
    res_peek = row_peek.result_json if isinstance(row_peek.result_json, dict) else {}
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

    outcome_box: dict[str, Any] = {"requestedPages": [int(p["pageNumber"]) for p in cleaned_pages]}
    job_id = f"DAJ-{secrets.token_hex(5).upper()}"

    def _atomic_enqueue(prev: dict[str, Any] | None) -> dict[str, Any]:
        existing_job = (prev or {}).get("job") if isinstance(prev, dict) else None
        if isinstance(existing_job, dict) and existing_job.get("status") in {"QUEUED", "RUNNING"}:
            outcome_box["rejected"] = {
                "accepted": False,
                "status": "already_running",
                "job": existing_job,
                "message": f"该对比任务已有进行中的 Document AI 辅助任务（{existing_job.get('jobId')}）",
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
                "requestedPages": outcome_box["requestedPages"],
                "side": side,
                "queuedAt": _utc_now_iso(),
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
    )
    if "rejected" in outcome_box:
        session.rollback()
        return outcome_box["rejected"]
    session.commit()

    job_entry = {
        "jobId": job_id,
        "taskId": task_id,
        "status": "QUEUED",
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
    try:
        svc.state_store.mutate(lambda st: st.setdefault("persistentJobs", {}).__setitem__(job_id, job_entry))
    except StateStoreFailClosedError as exc:
        return {"accepted": False, "status": "state_store_error", "message": str(exc)}

    if async_mode:
        _DISPATCHER.ensure_started(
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
            if isinstance(job, dict) and job.get("taskId") == task_id and job.get("status") in {"QUEUED", "RUNNING"}:
                job["cancelRequested"] = True
                if job["status"] == "QUEUED":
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
        )
        session.commit()
    return cancelled_info


def recover_interrupted_document_ai_jobs(
    session: Any,
    *,
    service: DocumentAIService | None = None,
    model_cls: Any | None = None,
    max_scan_rows: int = 100,
) -> int:
    from sqlalchemy import select

    svc = service or get_document_ai_service()
    lock_file = _db_lock_path_for_service(svc)
    now = _utc_now()
    svc.state_store.read_snapshot()

    expired_job_ids: set[str] = set()
    try:
        def _reconcile_jobs(state: dict[str, Any]) -> None:
            for jid, job in (state.get("persistentJobs") or {}).items():
                if not isinstance(job, dict) or job.get("status") != "RUNNING":
                    continue
                lease_dt = _parse_iso_utc(job.get("leaseExpiresAt"))
                if lease_dt is not None and lease_dt <= now:
                    job["status"] = "INTERRUPTED"
                    job["errorMessage"] = "Worker 租约已过期（可能异常退出），已安全标记中断；未自动重跑以防远端叠加推理"
                    job["updatedAt"] = _utc_now_iso()
                    job["finishedAt"] = _utc_now_iso()
                    job["leaseExpiresAt"] = None
                    expired_job_ids.add(str(jid))

        svc.state_store.mutate(_reconcile_jobs)
    except StateStoreFailClosedError:
        pass

    if model_cls is None:
        from app.models.pdf_compare import PdfCompareTaskRow as model_cls

    stmt = (
        select(model_cls)
        .where(model_cls.result_json.is_not(None))
        .order_by(model_cls.updated_at.desc())
        .limit(max(1, int(max_scan_rows)))
    )
    rows = list(session.scalars(stmt).all())
    recovered = 0
    for row in rows:
        res = row.result_json if isinstance(row.result_json, dict) else None
        if not res:
            continue
        dai = res.get("documentAi")
        if not isinstance(dai, dict):
            continue
        job = dai.get("job")
        if not isinstance(job, dict):
            continue
        if job.get("status") != "RUNNING":
            continue
        jid = str(job.get("jobId") or "")
        lease_dt = _parse_iso_utc(job.get("leaseExpiresAt"))
        if lease_dt is not None and lease_dt > now and jid not in expired_job_ids:
            continue
        applied, _ = atomic_merge_document_ai_section(
            session,
            row.id,
            lambda prev: {
                **(prev or {}),
                "job": {
                    **((prev or {}).get("job") or {}),
                    "status": "INTERRUPTED",
                    "errorMessage": "Worker 租约已过期导致辅助任务中断；请确认远端模型机状态后再决定是否重新触发",
                    "leaseExpiresAt": None,
                    "updatedAt": _utc_now_iso(),
                    "finishedAt": _utc_now_iso(),
                },
            },
            model_cls=model_cls,
            lock_file_path=lock_file,
            expected_job_id=jid or None,
        )
        if applied:
            recovered += 1
    if recovered > 0:
        session.flush()
    return recovered

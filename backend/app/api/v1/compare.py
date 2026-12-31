"""Unified Multi-Format Comparison API Routes (`/api/v1/compare/*`, Phase 1A).

Security & Reliability Invariants:
- All endpoints are explicitly registered in `backend/app/services/rbac_policy.py`
  under default-deny `RbacCsrfMiddleware`.
- Upload endpoints (`/api/v1/compare/tasks`, `/api/v1/compare/detect`) are
  bounded by `StreamingUploadLimitMiddleware` (`upload_guard.py`) AND bounded
  per-file reads (`MAX_UPLOAD_READ_BYTES`).
- Shares `request.app.state.compare_queue_guard` with `/api/v1/pdf-compare/tasks`
  so both old and new entrypoints enforce one concurrency admission boundary.
- Records structured audit events via `record_audit_log`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.deps import get_operator, get_session
from app.services.audit_logs import record_audit_log
from app.services.compare_platform.formats import PDF_MAX_FILE_BYTES
from app.services.compare_platform.service import get_unified_compare_service
from app.services.queue_backpressure import BoundedTaskQueueGuard
from app.services.records import ApiError

router = APIRouter(prefix="/compare")

_CHUNK_SIZE = 64 * 1024


def _read_bounded_upload(upload: UploadFile, *, max_bytes: int, label: str) -> bytes:
    total = 0
    chunks: list[bytes] = []
    try:
        while True:
            chunk = upload.file.read(_CHUNK_SIZE)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ApiError(
                    413,
                    "payload_too_large",
                    f"{label} 文件体积超过上限（最大 {max_bytes // (1024 * 1024)} MB）",
                )
            chunks.append(chunk)
    finally:
        try:
            upload.file.close()
        except Exception:
            pass
    return b"".join(chunks)


def _get_shared_compare_guard(request: Request) -> BoundedTaskQueueGuard:
    guard = getattr(request.app.state, "compare_queue_guard", None)
    if guard is None:
        guard = BoundedTaskQueueGuard(max_in_flight=16)
        request.app.state.compare_queue_guard = guard
    return guard


@router.get("/capabilities")
def read_compare_capabilities() -> dict[str, Any]:
    svc = get_unified_compare_service()
    return {"data": svc.get_capabilities()}


@router.post("/detect")
def detect_compare_format(
    baseline_file: UploadFile = File(..., alias="baselineFile"),
    target_file: UploadFile | None = File(default=None, alias="targetFile"),
    format_override: str | None = Form(default=None, alias="formatOverride"),
) -> dict[str, Any]:
    baseline_bytes = _read_bounded_upload(baseline_file, max_bytes=PDF_MAX_FILE_BYTES, label="基准文件")
    target_bytes = (
        _read_bounded_upload(target_file, max_bytes=PDF_MAX_FILE_BYTES, label="目标文件")
        if target_file is not None
        else None
    )
    svc = get_unified_compare_service()
    result = svc.detect_files(
        baseline_bytes=baseline_bytes,
        baseline_name=baseline_file.filename,
        baseline_mime=baseline_file.content_type,
        target_bytes=target_bytes,
        target_name=target_file.filename if target_file is not None else None,
        target_mime=target_file.content_type if target_file is not None else None,
        format_override=format_override,
    )
    return {"data": result}


@router.post("/tasks", status_code=201)
def create_unified_compare_task(
    request: Request,
    baseline_file: UploadFile = File(..., alias="baselineFile"),
    target_file: UploadFile = File(..., alias="targetFile"),
    async_mode: bool = Query(default=False, alias="async"),
    engine_id: str | None = Form(default=None, alias="engineId"),
    compare_mode: str | None = Form(default=None, alias="compareMode"),
    document_type: str | None = Form(default=None, alias="documentType"),
    llm_enabled: str | None = Form(default=None, alias="llmEnabled"),
    verification_mode: str | None = Form(default=None, alias="verificationMode"),
    document_profile: str | None = Form(default=None, alias="documentProfile"),
    format_override: str | None = Form(default=None, alias="formatOverride"),
    options_json: str | None = Form(default=None, alias="optionsJson"),
    session: Session = Depends(get_session),
) -> JSONResponse:
    import json as _json

    baseline_bytes = _read_bounded_upload(baseline_file, max_bytes=PDF_MAX_FILE_BYTES, label="基准文件")
    target_bytes = _read_bounded_upload(target_file, max_bytes=PDF_MAX_FILE_BYTES, label="目标文件")

    options: dict[str, Any] = {}
    if options_json and options_json.strip():
        try:
            parsed_opts = _json.loads(options_json)
            if isinstance(parsed_opts, dict):
                options.update(parsed_opts)
        except Exception as exc:
            raise ApiError(400, "invalid_options_json", f"optionsJson 格式错误：{exc}") from exc
    if compare_mode:
        options["compareMode"] = compare_mode
    if document_type:
        options["documentType"] = document_type
    if llm_enabled is not None and str(llm_enabled).strip():
        options["llmEnabled"] = llm_enabled
    if verification_mode is not None and str(verification_mode).strip():
        options["verificationMode"] = verification_mode
    if document_profile is not None and str(document_profile).strip():
        options["documentProfile"] = document_profile

    operator = get_operator(request)
    guard = _get_shared_compare_guard(request)
    svc = get_unified_compare_service()

    with guard.admit_or_429(label="统一对比任务"):
        result = svc.create_task(
            session,
            db_engine=request.app.state.engine,
            settings=request.app.state.settings,
            baseline_name=baseline_file.filename or "baseline",
            target_name=target_file.filename or "target",
            baseline_bytes=baseline_bytes,
            target_bytes=target_bytes,
            baseline_mime=baseline_file.content_type,
            target_mime=target_file.content_type,
            operator=operator,
            async_mode=async_mode,
            requested_engine_id=engine_id,
            format_override=format_override,
            options=options,
        )
        record_audit_log(
            session,
            operator=operator,
            action="UNIFIED_COMPARE_TASK_CREATED",
            target_type="compare_task",
            target_id=str(result.get("taskId") or ""),
            detail={
                "formatFamily": result.get("formatFamily"),
                "engineId": result.get("engineId"),
                "sourceTaskId": result.get("sourceTaskId"),
                "async": async_mode,
            },
        )
        status_code = 202 if async_mode else 201
        return JSONResponse(status_code=status_code, content={"data": {"task": result}})


@router.get("/tasks")
def list_unified_compare_tasks(
    limit: int = Query(default=20, ge=1, le=100),
    format_family: str | None = Query(default=None, alias="formatFamily"),
    status: str | None = Query(default=None),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    svc = get_unified_compare_service()
    tasks = svc.list_tasks(session, limit=limit, format_family=format_family, status=status)
    return {"data": {"tasks": tasks, "total": len(tasks)}}


@router.get("/tasks/{task_id}")
def read_unified_compare_task(
    task_id: str,
    request: Request,
    include_full_evidence: bool = Query(default=False, alias="includeFullEvidence"),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    svc = get_unified_compare_service()
    base_dir = Path(request.app.state.settings.pdf_compare_dir)
    task = svc.get_task(
        session,
        task_id,
        include_full_evidence=include_full_evidence,
        storage_base_dir=base_dir,
    )
    return {"data": {"task": task}}


@router.get("/tasks/{task_id}/evidences")
def read_unified_compare_evidences(
    task_id: str,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    diff_id: str | None = Query(default=None, alias="diffId"),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    svc = get_unified_compare_service()
    page = svc.list_evidences(session, task_id, offset=offset, limit=limit, diff_id=diff_id)
    return {"data": page}


@router.patch("/tasks/{task_id}/diffs/{diff_id}")
def review_unified_compare_diff(
    task_id: str,
    diff_id: str,
    request: Request,
    body: dict[str, Any] = Body(...),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    svc = get_unified_compare_service()
    status_val = str(body.get("status") or "").strip()
    note_val = str(body.get("note") or "")
    task = svc.review_diff(session, task_id, diff_id, status=status_val, note=note_val)
    record_audit_log(
        session,
        operator=get_operator(request),
        action="UNIFIED_COMPARE_DIFF_REVIEWED",
        target_type="compare_task",
        target_id=task_id,
        detail={"diffId": diff_id, "status": status_val},
    )
    return {"data": {"task": task}}


@router.post("/tasks/{task_id}/cancel")
def cancel_unified_compare_task(
    task_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    from app.services.compare_platform.cancellation import enforce_cancel_permission

    svc = get_unified_compare_service()
    owner = svc.get_task_owner(session, task_id)
    enforce_cancel_permission(request=request, task_owner=owner, task_id=task_id)
    operator = get_operator(request)
    task, lease_cancel = svc.cancel_task(session, task_id, operator=operator)
    record_audit_log(
        session,
        operator=operator,
        action="UNIFIED_COMPARE_TASK_CANCELLED",
        target_type="compare_task",
        target_id=task_id,
        detail={
            "formatFamily": task.get("formatFamily"),
            "previousStatus": lease_cancel.get("previousStatus"),
            "leaseOutcome": lease_cancel.get("outcome"),
            "revokedBeforeStart": lease_cancel.get("revokedBeforeStart"),
            "subprocessTerminated": lease_cancel.get("subprocessTerminated"),
            "documentAiCancel": lease_cancel.get("documentAiCancel"),
        },
    )
    return {"data": {"task": task, "leaseCancel": lease_cancel}}

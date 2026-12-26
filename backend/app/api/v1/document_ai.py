"""Document AI diagnostics, remote-busy governance & PDF task trigger endpoints (`/api/v1/document-ai/*`)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Depends, Query, Request
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import get_operator, get_session, require_admin_access
from app.models.pdf_compare import PdfCompareTaskRow
from app.services.audit_logs import record_audit_log
from app.services.document_ai import (
    cancel_task_document_ai,
    get_document_ai_service,
    trigger_task_document_ai,
)
from app.services.records import ApiError

router = APIRouter(prefix="/document-ai", tags=["document-ai"])


def _session_factory(request: Request):
    factory = getattr(request.app.state, "session_factory", None)
    if factory is None:
        factory = sessionmaker(
            bind=request.app.state.engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )
        request.app.state.session_factory = factory
    return factory


@router.get("/status")
def read_document_ai_status(
    probe: bool = Query(default=False, description="是否执行一次受频率保护的实时 /health 探活"),
) -> dict[str, Any]:
    svc = get_document_ai_service()
    return {"data": svc.get_diagnostics_snapshot(force_health_probe=probe)}


@router.get("/observability")
def read_document_ai_observability() -> dict[str, Any]:
    svc = get_document_ai_service()
    return {"data": svc.get_observability_snapshot()}


@router.post("/health-check", dependencies=[Depends(require_admin_access)])
def run_document_ai_health_check() -> dict[str, Any]:
    svc = get_document_ai_service()
    health = svc.check_health(force_probe=True)
    return {"data": {"health": health.to_dict()}}


@router.post("/circuit-breaker/reset", dependencies=[Depends(require_admin_access)])
def reset_document_ai_circuit_breaker(
    request: Request,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    svc = get_document_ai_service()
    result = svc.reset_circuit_breaker()
    record_audit_log(
        session,
        operator=get_operator(request),
        action="DOCUMENT_AI_CB_RESET",
        target_type="document_ai",
        target_id="circuit_breaker",
        detail={
            "remoteBusyUncertainPreserved": bool(result.get("remoteBusyUncertain")),
        },
    )
    session.commit()
    return {"data": result}


@router.post("/remote-busy/ack-idle", dependencies=[Depends(require_admin_access)])
def acknowledge_document_ai_remote_idle(
    request: Request,
    body: dict[str, Any] = Body(...),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    operator = get_operator(request)
    reason = str(body.get("reason") or "").strip()
    evidence = str(body.get("evidence") or "").strip()
    task_id = str(body.get("taskId") or "").strip()
    svc = get_document_ai_service()
    try:
        ack_record = svc.acknowledge_remote_idle(
            operator=operator,
            reason=reason,
            evidence=evidence,
            task_id=task_id,
        )
    except ValueError as exc:
        raise ApiError(400, "validation_error", str(exc)) from exc
    except RuntimeError as exc:
        raise ApiError(409, "remote_inference_in_flight", str(exc)) from exc

    record_audit_log(
        session,
        operator=operator,
        action="DOCUMENT_AI_REMOTE_IDLE_ACK",
        target_type="document_ai",
        target_id=task_id or "remote_host",
        detail={
            "reason": ack_record["reason"],
            "evidence": ack_record["evidence"],
            "previousRequestId": ack_record.get("previousRequestId") or "",
            "previousIntegrityError": ack_record.get("previousIntegrityError") or "",
            "wasUncertain": ack_record.get("wasUncertain"),
        },
    )
    session.commit()
    return {"data": {"ack": ack_record}}


@router.post("/cache/clear", dependencies=[Depends(require_admin_access)])
def clear_document_ai_cache(
    request: Request,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    svc = get_document_ai_service()
    result = svc.clear_evidence_cache()
    record_audit_log(
        session,
        operator=get_operator(request),
        action="DOCUMENT_AI_CACHE_CLEARED",
        target_type="document_ai",
        target_id="evidence_cache",
        detail={"removedEntries": result.get("removedEntries", 0)},
    )
    session.commit()
    return {"data": result}


@router.get("/tasks/{task_id}")
def read_task_document_ai_result(
    task_id: str,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    row = session.get(PdfCompareTaskRow, task_id)
    if row is None:
        raise ApiError(404, "not_found", f"未找到 PDF 对比任务：{task_id}")
    res = row.result_json if isinstance(row.result_json, dict) else {}
    return {
        "data": {
            "taskId": task_id,
            "taskStatus": row.status,
            "documentAi": res.get("documentAi"),
        }
    }


@router.post("/tasks/{task_id}/run")
def run_task_document_ai(
    task_id: str,
    request: Request,
    body: dict[str, Any] = Body(default_factory=dict),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    operator = get_operator(request)
    raw_pages = body.get("pages")
    pages: list[int] | None = None
    if isinstance(raw_pages, list) and raw_pages:
        try:
            pages = [int(p) for p in raw_pages if int(p) > 0]
        except (TypeError, ValueError) as exc:
            raise ApiError(400, "validation_error", "pages 必须为正整数数组") from exc
    side = str(body.get("side") or "both").strip().lower()
    if side not in {"old", "new", "both", "auto"}:
        raise ApiError(400, "validation_error", "side 必须为 old / new / both / auto")
    strategy = str(body.get("strategy") or "auto").strip().lower()
    if strategy not in {"auto", "roi", "full_page"}:
        raise ApiError(400, "validation_error", "strategy 必须为 auto / roi / full_page")
    resume = bool(body.get("resume", True))
    diagnostic_long_run = bool(body.get("diagnosticLongRun", False))
    principal = getattr(request.state, "auth_principal", None)
    org_scope = str(getattr(principal, "org_name", "") or "").strip()
    if diagnostic_long_run:
        role = str(getattr(principal, "role", "") or "").strip().lower()
        if role != "admin":
            raise ApiError(403, "forbidden", "仅管理员可发起专项长耗时（diagnosticLongRun）诊断任务")
    async_mode = bool(body.get("async", True))
    pdf_compare_dir = Path(getattr(request.app.state.settings, "pdf_compare_dir", ".data/pdf-compare"))

    try:
        outcome = trigger_task_document_ai(
            session,
            _session_factory(request),
            task_id=task_id,
            pdf_compare_dir=pdf_compare_dir,
            operator=operator,
            trigger="manual",
            pages=pages,
            side=side,
            strategy=strategy,
            resume=resume,
            diagnostic_long_run=diagnostic_long_run,
            org_scope=org_scope,
            is_batch=False,
            async_mode=async_mode,
        )
    except LookupError as exc:
        raise ApiError(404, "not_found", str(exc)) from exc

    record_audit_log(
        session,
        operator=operator,
        action="DOCUMENT_AI_TASK_TRIGGERED",
        target_type="pdf_compare_task",
        target_id=task_id,
        detail={
            "accepted": outcome.get("accepted"),
            "status": outcome.get("status"),
            "pages": pages or [],
            "side": side,
            "strategy": strategy,
            "resume": resume,
            "diagnosticLongRun": diagnostic_long_run,
            "async": async_mode,
        },
    )
    session.commit()
    return {"data": outcome}


@router.post("/tasks/{task_id}/cancel")
def cancel_document_ai_task_route(
    task_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    row = session.get(PdfCompareTaskRow, task_id)
    if row is None:
        raise ApiError(404, "not_found", f"未找到 PDF 对比任务：{task_id}")
    outcome = cancel_task_document_ai(session, task_id=task_id)
    record_audit_log(
        session,
        operator=get_operator(request),
        action="DOCUMENT_AI_TASK_CANCELLED",
        target_type="pdf_compare_task",
        target_id=task_id,
        detail=outcome,
    )
    session.commit()
    return {"data": outcome}

"""Document AI diagnostics, remote-busy governance & PDF task trigger endpoints (`/api/v1/document-ai/*`)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Depends, Query, Request
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import get_operator, get_principal_org_scope, get_session, require_admin_access
from app.models.pdf_compare import PdfCompareTaskRow
from app.services.audit_logs import record_audit_log
from app.services.document_ai import (
    CacheTier,
    DocumentProfileStore,
    TieredArtifactKey,
    cancel_task_document_ai,
    get_document_ai_service,
    profile_pdf_document,
    trigger_task_document_ai,
)
from app.services.document_ai.profiler import PROFILE_SCHEMA_VERSION, _sha256_file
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
    request: Request,
    probe: bool = Query(default=False, description="是否执行一次受频率保护的实时 /health 探活（仅管理员）"),
) -> dict[str, Any]:
    if probe:
        # DEF-11: Unify active outbound health probe RBAC with POST /health-check (ADMIN_ONLY)
        require_admin_access(request)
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
    org_scope = get_principal_org_scope(request)
    if diagnostic_long_run:
        require_admin_access(request)
    async_mode = bool(body.get("async", True))
    pdf_compare_dir = Path(getattr(request.app.state.settings, "pdf_compare_dir", ".data/pdf-compare"))

    # DEF-05: Guard synchronous API calls against Nginx 60s proxy_read_timeout & VL blocking
    svc = get_document_ai_service()
    if not async_mode:
        cfg = svc.config
        if cfg.profile.value == "vl" and not cfg.vl_allowed_in_sync:
            return {
                "data": {
                    "accepted": False,
                    "status": "sync_not_allowed",
                    "message": "PaddleOCR-VL-1.8 禁止在同步接口执行，请改用 async=true 异步队列模式",
                }
            }
        est_max_units = len(pages) * (1 if side in {"old", "new"} else 2) if pages else cfg.max_calls_per_task
        est_worst_sec = min(est_max_units, cfg.max_calls_per_task) * cfg.lightweight_timeout_seconds
        if est_worst_sec > cfg.sync_total_budget_seconds:
            return {
                "data": {
                    "accepted": False,
                    "status": "sync_budget_exceeded",
                    "message": (
                        f"同步模式预计最大耗时（{est_worst_sec:.0f}s）超出安全同步预算（{cfg.sync_total_budget_seconds:.0f}s，"
                        "低于网关 60s 超时）；请改用 async=true 异步模式"
                    ),
                }
            }

    factory = _session_factory(request)
    try:
        if not async_mode:
            # Release request-scoped DB transaction/connection before potentially long sync HTTP call
            session.rollback()
            with factory() as trigger_sess:
                outcome = trigger_task_document_ai(
                    trigger_sess,
                    factory,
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
                    async_mode=False,
                )
        else:
            outcome = trigger_task_document_ai(
                session,
                factory,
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
                async_mode=True,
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


def _profile_store_dir(request: Request) -> Path:
    pdf_dir = Path(getattr(request.app.state.settings, "pdf_compare_dir", ".data/pdf-compare"))
    return pdf_dir.parent / "document_ai" / "profiles"


@router.get("/profiles")
def list_document_profiles(request: Request) -> dict[str, Any]:
    store = DocumentProfileStore(_profile_store_dir(request))
    return {"data": {"items": store.list_profiles()}}


@router.get("/profiles/{template_id}")
def get_document_profile(
    template_id: str,
    request: Request,
    version: str = Query(default="1.0.0"),
) -> dict[str, Any]:
    store = DocumentProfileStore(_profile_store_dir(request))
    try:
        prof = store.load_dict(template_id, version)
    except ValueError as exc:
        raise ApiError(400, "validation_error", str(exc)) from exc
    if prof is None:
        raise ApiError(404, "not_found", f"未找到文档画像：{template_id}@{version}")
    return {"data": {"profile": prof}}


@router.post("/profiles/from-task/{task_id}")
def create_profile_from_task(
    task_id: str,
    request: Request,
    body: dict[str, Any] = Body(default_factory=dict),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    row = session.get(PdfCompareTaskRow, task_id)
    if row is None:
        raise ApiError(404, "not_found", f"未找到 PDF 对比任务：{task_id}")
    side = str(body.get("side") or "old").strip().lower()
    if side not in {"old", "new"}:
        raise ApiError(400, "validation_error", "side 必须为 old 或 new")
    role = str(body.get("baselineRole") or "template_profile_reference").strip()
    if role not in {"authoritative_reference", "template_profile_reference"}:
        raise ApiError(400, "validation_error", "baselineRole 必须为 authoritative_reference 或 template_profile_reference")
    tpl_id = str(body.get("templateId") or "").strip()
    tpl_ver = str(body.get("templateVersion") or "1.0.0").strip()
    pdf_dir = Path(getattr(request.app.state.settings, "pdf_compare_dir", ".data/pdf-compare"))
    pdf_file = pdf_dir / task_id / f"{side}.pdf"
    if not pdf_file.is_file():
        raise ApiError(404, "not_found", f"任务 {task_id} 缺少 {side}.pdf 源文件")
    try:
        profile = profile_pdf_document(
            pdf_file,
            baseline_role=role,
            template_id=tpl_id,
            template_version=tpl_ver,
            render_dpi=150,
        )
        store = DocumentProfileStore(_profile_store_dir(request))
        store.save(profile)
    except ValueError as exc:
        raise ApiError(400, "validation_error", str(exc)) from exc
    record_audit_log(
        session,
        operator=get_operator(request),
        action="DOCUMENT_AI_PROFILE_CREATED",
        target_type="document_profile",
        target_id=f"{profile.template_id}@{profile.template_version}",
        detail={"taskId": task_id, "side": side, "baselineRole": role, "pageCount": profile.page_count},
    )
    session.commit()
    return {"data": {"profile": profile.to_dict()}}


@router.patch("/profiles/{template_id}/review")
def review_document_profile(
    template_id: str,
    request: Request,
    body: dict[str, Any] = Body(...),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    operator = get_operator(request)
    version = str(body.get("templateVersion") or "1.0.0").strip()
    review_status = str(body.get("reviewStatus") or "REVIEWED").strip().upper()
    note = str(body.get("note") or "").strip()
    overrides = body.get("regionRouteOverrides")
    if overrides is not None and not isinstance(overrides, dict):
        raise ApiError(400, "validation_error", "regionRouteOverrides 必须为对象映射")
    store = DocumentProfileStore(_profile_store_dir(request))
    try:
        updated = store.update_review_status(
            template_id,
            version,
            review_status=review_status,
            reviewer=operator,
            note=note,
            region_route_overrides=overrides,
        )
    except FileNotFoundError as exc:
        raise ApiError(404, "not_found", str(exc)) from exc
    except ValueError as exc:
        raise ApiError(400, "validation_error", str(exc)) from exc
    record_audit_log(
        session,
        operator=operator,
        action="DOCUMENT_AI_PROFILE_REVIEWED",
        target_type="document_profile",
        target_id=f"{template_id}@{version}",
        detail={"reviewStatus": review_status, "overrideCount": len(overrides or {})},
    )
    session.commit()
    return {"data": {"profile": updated}}


@router.get("/tasks/{task_id}/profile")
def read_task_document_profile(
    task_id: str,
    request: Request,
    side: str = Query(default="old", pattern="^(old|new)$"),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Deterministically profile (or serve from C0 content-addressed cache) a task PDF without calling external AI."""
    row = session.get(PdfCompareTaskRow, task_id)
    if row is None:
        raise ApiError(404, "not_found", f"未找到 PDF 对比任务：{task_id}")
    pdf_dir = Path(getattr(request.app.state.settings, "pdf_compare_dir", ".data/pdf-compare"))
    pdf_file = pdf_dir / task_id / f"{side}.pdf"
    if not pdf_file.is_file():
        return {"data": {"taskId": task_id, "side": side, "available": False, "profile": None, "cacheHit": False}}

    svc = get_document_ai_service()
    org_scope = get_principal_org_scope(request) or f"task:{task_id}"
    doc_sha = _sha256_file(pdf_file)
    c0_key = TieredArtifactKey(
        tier=CacheTier.C0_DOC_PROFILE,
        content_sha256=doc_sha,
        version_fingerprint=PROFILE_SCHEMA_VERSION,
        namespace=org_scope,
    )
    cached = svc._cache.get_artifact(c0_key)
    if cached.hit and cached.payload is not None:
        return {
            "data": {
                "taskId": task_id,
                "side": side,
                "available": True,
                "cacheHit": True,
                "cacheLevel": cached.cache_level,
                "profile": cached.payload,
            }
        }
    profile_dict = profile_pdf_document(pdf_file, render_dpi=120).to_dict()
    svc._cache.put_artifact(c0_key, payload=profile_dict, is_complete_and_valid=True)
    return {
        "data": {
            "taskId": task_id,
            "side": side,
            "available": True,
            "cacheHit": False,
            "cacheLevel": "none",
            "profile": profile_dict,
        }
    }

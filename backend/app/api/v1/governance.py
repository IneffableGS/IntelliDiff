from __future__ import annotations

from fastapi import APIRouter, Body, Depends, Query, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.deps import (
    get_operator,
    get_session,
    require_admin_access,
    require_auditor_or_admin_access,
    require_reviewer_or_admin_access,
)
from app.core.config import Settings
from app.services.audit_logs import list_audit_logs, record_audit_log
from app.services.evidence_crop import resolve_evidence_file
from app.services.file_cleanup import cleanup_expired_local_files
from app.services.ignore_rules import (
    create_ignore_rule,
    delete_ignore_rule,
    list_ignore_rules,
    update_ignore_rule,
)
from app.services.records import ApiError
from app.services.workbench_settings import public_settings

router = APIRouter()


def _settings(request: Request) -> Settings:
    return request.app.state.settings


@router.get("/audit-logs")
def read_audit_logs(
    action: str | None = Query(default=None),
    operator: str | None = Query(default=None, max_length=200),
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_session),
) -> dict:
    logs, total = list_audit_logs(
        session,
        action=action,
        operator=operator,
        query=q,
        limit=limit,
        offset=offset,
    )
    return {"data": {"logs": logs, "total": total, "limit": limit, "offset": offset}}


@router.post("/audit-logs", dependencies=[Depends(require_reviewer_or_admin_access)])
@router.post("/audit-logs/export-event", dependencies=[Depends(require_reviewer_or_admin_access)])
def write_export_audit_event(
    request: Request,
    body: dict = Body(...),
    session: Session = Depends(get_session),
) -> dict:
    operator = get_operator(request)
    raw_policies = body.get("policyNos")
    policy_nos = (
        [str(x).strip()[:200] for x in raw_policies if str(x).strip()][:30]
        if isinstance(raw_policies, list)
        else []
    )
    try:
        count = max(1, int(body.get("count") or len(policy_nos) or 1))
    except (TypeError, ValueError):
        count = max(1, len(policy_nos))
    fmt = str(body.get("format") or "markdown")[:32]
    target_id = ", ".join(policy_nos[:3]) if policy_nos else f"{count} 份"
    if len(policy_nos) > 3:
        target_id = f"{target_id} 等 {count} 份"
    record_audit_log(
        session,
        operator=operator,
        action="EXPORT_RECORDS",
        target_type="verification_record",
        target_id=target_id,
        detail={"count": count, "policyNos": policy_nos, "format": fmt},
    )
    return {"data": {"recorded": True}}


@router.get("/system/status")
def read_system_governance_status(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    settings = _settings(request)
    stored = public_settings(session, settings)
    retention_days = int(stored.get("fileRetentionDays") or 0)
    return {
        "data": {
            "adminTokenRequired": bool((settings.admin_access_token or "").strip()),
            "fileRetentionDays": retention_days,
            "cleanupScheduleEnabled": retention_days > 0,
            "cleanupScheduleCron": "30 3 * * *",
            "lastCleanupResult": getattr(request.app.state, "last_cleanup_result", None),
        }
    }


@router.post("/system/file-cleanups", dependencies=[Depends(require_admin_access)])
@router.post("/system/cleanup-files", dependencies=[Depends(require_admin_access)])
def run_manual_file_cleanup(
    request: Request,
    body: dict | None = Body(default=None),
    session: Session = Depends(get_session),
) -> dict:
    settings = _settings(request)
    payload = body if isinstance(body, dict) else {}
    stored = public_settings(session, settings)
    default_days = int(stored.get("fileRetentionDays") or 0)

    if "retentionDays" in payload and payload.get("retentionDays") is not None:
        raw_days = payload.get("retentionDays")
        if isinstance(raw_days, bool):
            raise ApiError(400, "validation_error", "保留天数须为整数")
        try:
            retention_days = int(raw_days)
        except (TypeError, ValueError) as exc:
            raise ApiError(400, "validation_error", "保留天数须为整数") from exc
        if retention_days < 0 or retention_days > 365:
            raise ApiError(400, "validation_error", "保留天数须在 0–365 之间")
    else:
        retention_days = default_days

    if retention_days <= 0:
        raise ApiError(
            400,
            "validation_error",
            "当前本地保单保留天数为 0（已关闭清理），请先设置大于 0 的保留天数后再执行清理",
        )

    dry_run = bool(payload.get("dryRun", False))
    operator = get_operator(request)
    result = cleanup_expired_local_files(
        settings,
        retention_days=retention_days,
        dry_run=dry_run,
        session=session,
        operator=operator,
    )
    if not dry_run:
        record_audit_log(
            session,
            operator=operator,
            action="CLEANUP_FILES",
            target_type="system_files",
            target_id=f"{retention_days}d",
            detail={
                "retentionDays": retention_days,
                "deletedFiles": result["deletedFiles"],
                "deletedDirs": result["deletedDirs"],
                "freedBytes": result["freedBytes"],
            },
        )
        request.app.state.last_cleanup_result = result
    return {"data": {"result": result}}


@router.get("/ignore-rules")
def read_ignore_rules(
    rule_type: str | None = Query(default=None, alias="ruleType"),
    template_prefix: str | None = Query(default=None, alias="templatePrefix"),
    enabled: bool | None = Query(default=None),
    session: Session = Depends(get_session),
) -> dict:
    items = list_ignore_rules(
        session,
        rule_type=rule_type,
        template_prefix=template_prefix,
        enabled=enabled,
    )
    return {"data": {"items": items, "total": len(items)}}


@router.post("/ignore-rules", status_code=201, dependencies=[Depends(require_admin_access)])
def post_ignore_rule(
    request: Request,
    body: dict = Body(...),
    session: Session = Depends(get_session),
) -> dict:
    operator = get_operator(request)
    created = create_ignore_rule(session, body, created_by=operator)
    record_audit_log(
        session,
        operator=operator,
        action="CREATE_IGNORE_RULE",
        target_type="ignore_rule",
        target_id=created["id"],
        detail={
            "name": created["name"],
            "ruleType": created["ruleType"],
            "templatePrefix": created["templatePrefix"],
            "fieldKey": created["fieldKey"],
            "page": created["page"],
        },
    )
    return {"data": {"item": created}}


@router.patch("/ignore-rules/{rule_id}", dependencies=[Depends(require_admin_access)])
def patch_ignore_rule(
    rule_id: str,
    request: Request,
    body: dict = Body(...),
    session: Session = Depends(get_session),
) -> dict:
    operator = get_operator(request)
    updated = update_ignore_rule(session, rule_id, body)
    if updated is None:
        raise ApiError(404, "not_found", "未找到指定的白名单规则")
    record_audit_log(
        session,
        operator=operator,
        action="UPDATE_IGNORE_RULE",
        target_type="ignore_rule",
        target_id=rule_id,
        detail={"enabled": updated["enabled"], "name": updated["name"]},
    )
    return {"data": {"item": updated}}


@router.delete("/ignore-rules/{rule_id}", dependencies=[Depends(require_admin_access)])
def remove_ignore_rule(
    rule_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    operator = get_operator(request)
    deleted = delete_ignore_rule(session, rule_id)
    if deleted is None:
        raise ApiError(404, "not_found", "未找到指定的白名单规则")
    record_audit_log(
        session,
        operator=operator,
        action="DELETE_IGNORE_RULE",
        target_type="ignore_rule",
        target_id=rule_id,
        detail={"name": deleted["name"], "ruleType": deleted["ruleType"]},
    )
    return {"data": {"deleted": True, "item": deleted}}


@router.get("/evidence/{record_id}/{filename}")
def read_record_evidence_image(
    record_id: str,
    filename: str,
    request: Request,
) -> FileResponse:
    path = resolve_evidence_file(_settings(request), record_id, filename)
    if path is None:
        raise ApiError(404, "not_found", "未找到缺陷局部截图证据")
    media_type = "image/png" if path.suffix.lower() == ".png" else "image/webp"
    return FileResponse(path, media_type=media_type)


# ---------------------------------------------------------------------------
# Phase 1 / Track L1 live governance routes: Outbox, AI Logs & Legal Holds
# ---------------------------------------------------------------------------


@router.get("/governance/outbox", dependencies=[Depends(require_auditor_or_admin_access)])
def read_notification_outbox(
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    session: Session = Depends(get_session),
) -> dict:
    from sqlalchemy import select

    from app.models.reliability import NotificationOutboxRow

    stmt = select(NotificationOutboxRow).order_by(NotificationOutboxRow.created_at.desc()).limit(limit)
    if status and status.strip():
        stmt = stmt.where(NotificationOutboxRow.status == status.strip().upper())
    rows = list(session.scalars(stmt).all())
    return {
        "data": {
            "items": [
                {
                    "id": r.id,
                    "idempotencyKey": r.idempotency_key,
                    "eventType": r.event_type,
                    "targetType": r.target_type,
                    "targetId": r.target_id,
                    "messageId": r.message_id,
                    "status": r.status,
                    "attemptCount": r.attempt_count,
                    "maxAttempts": r.max_attempts,
                    "deliveryUncertainRisk": bool(r.delivery_uncertain_risk),
                    "lastError": r.last_error,
                    "createdAt": r.created_at.isoformat().replace("+00:00", "Z"),
                }
                for r in rows
            ]
        }
    }


@router.post("/governance/outbox/{item_id}/replay", dependencies=[Depends(require_admin_access)])
def replay_outbox_dead_letter_route(
    item_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    from app.services.notification_outbox import replay_dead_letter

    res = replay_dead_letter(session, item_id, operator=get_operator(request))
    if res is None:
        raise ApiError(404, "not_found", "未找到指定 Outbox 通知记录")
    return {"data": res}


@router.post("/governance/outbox/recover", dependencies=[Depends(require_admin_access)])
def recover_outbox_leases_route(session: Session = Depends(get_session)) -> dict:
    from app.services.notification_outbox import recover_interrupted_outbox_deliveries

    recovered = recover_interrupted_outbox_deliveries(session)
    return {"data": {"recoveredCount": recovered}}


@router.get("/governance/ai-logs", dependencies=[Depends(require_auditor_or_admin_access)])
def read_persistent_ai_logs(
    task_id: str | None = Query(default=None, alias="taskId"),
    stage: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_session),
) -> dict:
    from app.services.ai_observability_store import query_ai_invocation_logs

    return {
        "data": query_ai_invocation_logs(
            session, task_id=task_id, stage=stage, status=status, limit=limit, offset=offset
        )
    }


@router.post("/governance/ai-probe", dependencies=[Depends(require_admin_access)])
def probe_ai_base_route(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """Execute a real, safe synthetic-matrix connectivity & auth probe against the configured AI base."""
    from app.services import model_scene
    from app.services.ai_observability_store import persist_ai_traces

    operator = get_operator(request)
    report = model_scene.diagnose_ai_base(include_live_probe=True)
    persisted = persist_ai_traces(session, list(report.get("traces") or []), task_id=None, operator=operator)
    record_audit_log(
        session,
        operator=operator,
        action="AI_BASE_DIAGNOSTIC_PROBE",
        target_type="ai_base",
        target_id=str((report.get("config") or {}).get("domainCode") or "unconfigured"),
        detail={
            "ok": bool(report.get("ok")),
            "stepCount": len(report.get("steps") or []),
            "persistedTraces": persisted,
        },
    )
    return {"data": {**report, "persistedTraces": persisted}}


@router.get("/governance/legal-holds", dependencies=[Depends(require_auditor_or_admin_access)])
def read_legal_holds(
    active_only: bool = Query(default=True, alias="activeOnly"),
    session: Session = Depends(get_session),
) -> dict:
    from sqlalchemy import select

    from app.models.reliability import LegalHoldRow

    stmt = select(LegalHoldRow).order_by(LegalHoldRow.created_at.desc())
    if active_only:
        stmt = stmt.where(LegalHoldRow.active.is_(True))
    rows = list(session.scalars(stmt).all())
    return {
        "data": {
            "items": [
                {
                    "id": r.id,
                    "targetType": r.target_type,
                    "targetId": r.target_id,
                    "active": bool(r.active),
                    "reason": r.reason,
                    "createdBy": r.created_by,
                    "releasedBy": r.released_by,
                    "createdAt": r.created_at.isoformat().replace("+00:00", "Z"),
                }
                for r in rows
            ]
        }
    }


@router.post("/governance/legal-holds", status_code=201, dependencies=[Depends(require_admin_access)])
def create_legal_hold_route(
    request: Request,
    body: dict = Body(...),
    session: Session = Depends(get_session),
) -> dict:
    from app.services.lifecycle_governance import set_legal_hold

    target_type = str(body.get("targetType") or "").strip()
    target_id = str(body.get("targetId") or "").strip()
    reason = str(body.get("reason") or "").strip()
    if not target_type or not target_id:
        raise ApiError(400, "validation_error", "targetType 和 targetId 不能为空")
    return {
        "data": set_legal_hold(
            session,
            target_type=target_type,
            target_id=target_id,
            reason=reason,
            operator=get_operator(request),
        )
    }


@router.post("/governance/legal-holds/{hold_id}/release", dependencies=[Depends(require_admin_access)])
def release_legal_hold_route(
    hold_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    from app.services.lifecycle_governance import release_legal_hold

    res = release_legal_hold(session, hold_id, operator=get_operator(request))
    if res is None:
        raise ApiError(404, "not_found", "未找到指定 Legal Hold 记录")
    return {"data": res}

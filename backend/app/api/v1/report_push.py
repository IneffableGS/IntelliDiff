from fastapi import APIRouter, Body, Depends, Query, Request
from sqlalchemy.orm import Session

from app.api.deps import get_operator, get_session, get_settings
from app.core.config import Settings
from app.services.report_push import (
    list_push_recipients,
    list_report_push_logs,
    push_comparison_reports,
)

router = APIRouter(prefix="/report-pushes")


def _is_admin_principal(request: Request) -> bool:
    principal = getattr(request.state, "principal", None)
    if isinstance(principal, dict):
        return (
            principal.get("actorType") == "user"
            and str(principal.get("role") or "").strip().lower() == "admin"
        )
    return False


@router.get("/recipients")
def get_report_push_recipients(
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict:
    return {
        "data": list_push_recipients(
            session,
            is_admin=_is_admin_principal(request),
            settings=settings,
        )
    }


@router.get("")
def get_report_push_logs(
    report_type: str | None = Query(default=None, alias="reportType"),
    limit: int = Query(default=50, ge=1, le=200),
    session: Session = Depends(get_session),
) -> dict:
    return {"data": {"items": list_report_push_logs(session, report_type=report_type, limit=limit)}}


@router.post("", status_code=201)
def create_report_push(
    request: Request,
    body: dict = Body(...),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict:
    raw_extra = body.get("extraEmails")
    raw_push_emails = body.get("pushEmails")
    result = push_comparison_reports(
        session,
        settings,
        report_type=str(body.get("reportType") or ""),
        report_ids=list(body.get("reportIds") or []),
        target_roles=list(body.get("targetRoles") or []),
        target_usernames=list(body.get("targetUsernames") or []),
        push_emails=list(raw_push_emails) if isinstance(raw_push_emails, list) else None,
        extra_emails=raw_extra,
        is_admin=_is_admin_principal(request),
        report_format=body.get("reportFormat"),
        custom_subject=body.get("subject"),
        note=body.get("note"),
        operator=get_operator(request),
    )
    return {"data": result}

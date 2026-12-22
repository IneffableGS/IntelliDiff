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


@router.get("/recipients")
def get_report_push_recipients(session: Session = Depends(get_session)) -> dict:
    return {"data": list_push_recipients(session)}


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
    result = push_comparison_reports(
        session,
        settings,
        report_type=str(body.get("reportType") or ""),
        report_ids=list(body.get("reportIds") or []),
        target_roles=list(body.get("targetRoles") or []),
        target_usernames=list(body.get("targetUsernames") or []),
        report_format=body.get("reportFormat"),
        custom_subject=body.get("subject"),
        note=body.get("note"),
        operator=get_operator(request),
    )
    return {"data": result}

from fastapi import APIRouter, Body, Depends, Request
from sqlalchemy.orm import Session

from app.api.deps import get_operator, get_session, require_admin_access
from app.core.config import Settings
from app.services.alert_notify import send_test_email
from app.services.audit_logs import record_audit_log
from app.services.workbench_settings import (
    public_settings,
    resolve_effective_schedule_time,
    time_to_cron,
    update_settings,
)

router = APIRouter(prefix="/workbench-settings")


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def _admin_required(settings: Settings) -> bool:
    return bool((getattr(settings, "admin_access_token", "") or "").strip())


@router.get("")
def read_workbench_settings(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    settings = _settings(request)
    full = public_settings(session, settings)
    principal = getattr(request.state, "principal", None)
    is_non_admin_user = (
        isinstance(principal, dict)
        and principal.get("actorType") == "user"
        and principal.get("role") != "admin"
    )
    if is_non_admin_user:
        # Non-admin roles receive only non-sensitive display preferences (SMTP/alerts stripped).
        data_settings = {
            "focusFields": full.get("focusFields", []),
            "scheduleEnabled": full.get("scheduleEnabled", False),
            "llmAssist": full.get("llmAssist", {}),
        }
    else:
        data_settings = full
    return {
        "data": {
            "settings": data_settings,
            "adminTokenRequired": False,
        }
    }


@router.put("", dependencies=[Depends(require_admin_access)])
def write_workbench_settings(
    request: Request,
    session: Session = Depends(get_session),
    body: dict = Body(...),
) -> dict:
    settings = _settings(request)
    payload = body if isinstance(body, dict) else {}
    operator = get_operator(request)
    row = update_settings(session, settings, payload)
    effective_schedule_time = resolve_effective_schedule_time(row)
    record_audit_log(
        session,
        operator=operator,
        action="UPDATE_SETTINGS",
        target_type="workbench_settings",
        target_id="default",
        detail={
            "updatedKeys": sorted(payload.keys()),
            "scheduleEnabled": bool(row.schedule_enabled),
            "scheduleTime": effective_schedule_time,
            "scheduleIntervalMinutes": int(getattr(row, "schedule_interval_minutes", 1440) or 1440),
            "fileRetentionDays": int(getattr(row, "file_retention_days", 7) or 0),
        },
    )
    session.commit()
    apply_batch = getattr(request.app.state, "apply_workbench_schedule", None)
    if callable(apply_batch):
        apply_batch(
            bool(row.schedule_enabled),
            time_to_cron(effective_schedule_time),
            int(getattr(row, "schedule_interval_minutes", 1440) or 1440),
            effective_schedule_time,
        )
    apply_cleanup = getattr(request.app.state, "apply_cleanup_schedule", None)
    if callable(apply_cleanup):
        apply_cleanup(int(getattr(row, "file_retention_days", 7) or 0))
    return {
        "data": {
            "settings": public_settings(session, settings),
            "adminTokenRequired": _admin_required(settings),
        }
    }


@router.post("/email-tests", dependencies=[Depends(require_admin_access)])
@router.post("/test-email", dependencies=[Depends(require_admin_access)])
def test_workbench_alert_email(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    result = send_test_email(session, _settings(request))
    session.commit()
    return {"data": result}

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.api.deps import get_session
from app.api.v1.health import batch_scheduler_state
from app.services.home_summary import build_home_summary

router = APIRouter(prefix="/home", tags=["home"])


@router.get("/summary")
def read_home_summary(
    request: Request,
    refresh: bool = Query(default=False),
    session: Session = Depends(get_session),
) -> dict:
    principal = getattr(request.state, "principal", None)
    payload = build_home_summary(
        session,
        settings=request.app.state.settings,
        scheduler_state=batch_scheduler_state(request),
        principal=principal,
        bypass_cache=refresh,
    )
    return {
        "data": payload,
    }

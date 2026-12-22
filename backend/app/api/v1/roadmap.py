from __future__ import annotations

from fastapi import APIRouter, Body, Depends, Query, Request
from sqlalchemy.orm import Session

from app.api.deps import get_operator, get_session, require_admin_access
from app.services.audit_logs import record_audit_log
from app.services.records import ApiError
from app.services.roadmap_seed_20261219 import ensure_seed_roadmap_entries_20261219
from app.services.roadmap_seed_20261220 import ensure_seed_roadmap_entries_20261220
from app.services.roadmap_seed_20261221 import ensure_seed_roadmap_entries_20261221
from app.services.roadmap_seed_20261222 import ensure_seed_roadmap_entries_20261222
from app.services.roadmap_seed_20261223 import ensure_seed_roadmap_entries_20261223
from app.services.roadmap import (
    create_roadmap_entry,
    delete_roadmap_entry,
    list_roadmap_entries,
    update_roadmap_entry,
)

router = APIRouter()


@router.get("/roadmap-entries")
def read_roadmap_entries(
    status: str | None = Query(default=None),
    category: str | None = Query(default=None),
    module: str | None = Query(default=None),
    q: str | None = Query(default=None, max_length=200),
    session: Session = Depends(get_session),
) -> dict:
    ensure_seed_roadmap_entries_20261219(session)
    ensure_seed_roadmap_entries_20261220(session)
    ensure_seed_roadmap_entries_20261221(session)
    ensure_seed_roadmap_entries_20261222(session)
    ensure_seed_roadmap_entries_20261223(session)
    items = list_roadmap_entries(
        session,
        status=status,
        category=category,
        module=module,
        query=q,
    )
    return {"data": {"items": items, "total": len(items)}}


@router.post("/roadmap-entries", status_code=201, dependencies=[Depends(require_admin_access)])
def post_roadmap_entry(
    request: Request,
    body: dict = Body(...),
    session: Session = Depends(get_session),
) -> dict:
    operator = get_operator(request)
    created = create_roadmap_entry(session, body, author=operator)
    record_audit_log(
        session,
        operator=operator,
        action="CREATE_ROADMAP_ENTRY",
        target_type="roadmap_entry",
        target_id=created["id"],
        detail={
            "entryDate": created["entryDate"],
            "title": created["title"],
            "category": created["category"],
            "status": created["status"],
        },
    )
    return {"data": {"item": created}}


@router.patch("/roadmap-entries/{entry_id}", dependencies=[Depends(require_admin_access)])
def patch_roadmap_entry(
    entry_id: str,
    request: Request,
    body: dict = Body(...),
    session: Session = Depends(get_session),
) -> dict:
    operator = get_operator(request)
    updated = update_roadmap_entry(session, entry_id, body)
    if updated is None:
        raise ApiError(404, "not_found", "未找到指定的开发记录")
    record_audit_log(
        session,
        operator=operator,
        action="UPDATE_ROADMAP_ENTRY",
        target_type="roadmap_entry",
        target_id=entry_id,
        detail={
            "entryDate": updated["entryDate"],
            "title": updated["title"],
            "status": updated["status"],
        },
    )
    return {"data": {"item": updated}}


@router.delete("/roadmap-entries/{entry_id}", dependencies=[Depends(require_admin_access)])
def remove_roadmap_entry(
    entry_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    operator = get_operator(request)
    deleted = delete_roadmap_entry(session, entry_id)
    if deleted is None:
        raise ApiError(404, "not_found", "未找到指定的开发记录")
    record_audit_log(
        session,
        operator=operator,
        action="DELETE_ROADMAP_ENTRY",
        target_type="roadmap_entry",
        target_id=entry_id,
        detail={
            "entryDate": deleted["entryDate"],
            "title": deleted["title"],
        },
    )
    return {"data": {"deleted": True, "item": deleted}}

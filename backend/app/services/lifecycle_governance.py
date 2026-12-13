"""Phase 1 / Track L1 (ADR-06): Legal Hold (default False) & Four-Gate File Lifecycle Cleanup Governance."""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.models.reliability import FileCleanupAuditRow, LegalHoldRow
from app.services.audit_logs import record_audit_log
from app.services.task_lease import db_utc_now


def set_legal_hold(
    session: Session,
    *,
    target_type: str,
    target_id: str,
    reason: str,
    operator: str,
) -> dict[str, Any]:
    now = db_utc_now(session)
    row = LegalHoldRow(
        id=f"LH-{secrets.token_hex(6).upper()}",
        target_type=target_type.strip()[:64],
        target_id=target_id.strip()[:128],
        active=True,
        reason=reason.strip()[:500],
        created_by=operator[:200],
        released_by=None,
        created_at=now,
        released_at=None,
    )
    session.add(row)
    record_audit_log(
        session,
        operator=operator,
        action="LEGAL_HOLD_ENABLED",
        target_type=row.target_type,
        target_id=row.target_id,
        detail={"holdId": row.id, "reason": row.reason},
    )
    session.flush()
    return {
        "id": row.id,
        "targetType": row.target_type,
        "targetId": row.target_id,
        "active": True,
        "reason": row.reason,
        "createdBy": row.created_by,
    }


def release_legal_hold(session: Session, hold_id: str, *, operator: str) -> dict[str, Any] | None:
    row = session.get(LegalHoldRow, hold_id)
    if row is None:
        return None
    now = db_utc_now(session)
    row.active = False
    row.released_by = operator[:200]
    row.released_at = now
    record_audit_log(
        session,
        operator=operator,
        action="LEGAL_HOLD_RELEASED",
        target_type=row.target_type,
        target_id=row.target_id,
        detail={"holdId": row.id},
    )
    session.flush()
    return {"id": row.id, "active": False, "releasedBy": row.released_by}


def is_under_legal_hold(session: Session, target_type: str, target_id: str) -> bool:
    """Default False unless an active LegalHoldRow exists for (target_type, target_id)."""
    found = session.scalar(
        select(LegalHoldRow.id)
        .where(
            and_(
                LegalHoldRow.target_type == target_type.strip(),
                LegalHoldRow.target_id == target_id.strip(),
                LegalHoldRow.active.is_(True),
            )
        )
        .limit(1)
    )
    return found is not None


@dataclass(frozen=True)
class CleanupCandidate:
    path: Path
    target_type: str
    target_id: str
    modified_at: datetime
    referenced_in_db: bool = False
    active_or_archiving: bool = False


def execute_four_gate_cleanup(
    session: Session,
    candidates: list[CleanupCandidate],
    *,
    retention_days: int | None,
    operator: str,
    category: str = "all",
    dry_run: bool = True,
) -> dict[str, Any]:
    """Enforce ADR-06 Four-Gate cleanup admission with append-only audit and dry-run support.

    Gate 1: Explicit approved retention_days configured AND file age >= retention_days (None -> REFUSE all deletions).
    Gate 2: Zero database references (`referenced_in_db == False`).
    Gate 3: Zero active Legal Hold (`is_under_legal_hold == False`).
    Gate 4: Zero running/archiving lock (`active_or_archiving == False`).
    """
    now = db_utc_now(session)
    if retention_days is None or int(retention_days) <= 0:
        audit = FileCleanupAuditRow(
            id=f"CLN-{secrets.token_hex(6).upper()}",
            dry_run=bool(dry_run),
            operator=operator[:200],
            category=category[:64],
            retention_days=retention_days,
            candidate_count=len(candidates),
            deleted_count=0,
            blocked_by_hold_count=0,
            blocked_by_ref_count=0,
            blocked_by_active_count=0,
            detail_json={"status": "blocked_unconfigured_retention", "deletedPaths": []},
            created_at=now,
        )
        session.add(audit)
        session.flush()
        return {
            "auditId": audit.id,
            "dryRun": bool(dry_run),
            "status": "blocked_unconfigured_retention",
            "candidateCount": len(candidates),
            "deletedCount": 0,
            "blockedByHold": 0,
            "blockedByRef": 0,
            "blockedByActive": 0,
        }

    cutoff = now - timedelta(days=int(retention_days))
    deleted_paths: list[str] = []
    blocked_hold = 0
    blocked_ref = 0
    blocked_active = 0
    skipped_not_expired = 0

    for item in candidates:
        mtime = item.modified_at if item.modified_at.tzinfo else item.modified_at.replace(tzinfo=timezone.utc)
        # Gate 1: expiration
        if mtime > cutoff:
            skipped_not_expired += 1
            continue
        # Gate 2: DB reference
        if item.referenced_in_db:
            blocked_ref += 1
            continue
        # Gate 3: Legal Hold
        if is_under_legal_hold(session, item.target_type, item.target_id):
            blocked_hold += 1
            continue
        # Gate 4: active running or archiving
        if item.active_or_archiving:
            blocked_active += 1
            continue

        if not dry_run and item.path.is_file():
            try:
                item.path.unlink()
                deleted_paths.append(str(item.path))
            except OSError:
                continue
        elif dry_run:
            deleted_paths.append(str(item.path))

    audit = FileCleanupAuditRow(
        id=f"CLN-{secrets.token_hex(6).upper()}",
        dry_run=bool(dry_run),
        operator=operator[:200],
        category=category[:64],
        retention_days=int(retention_days),
        candidate_count=len(candidates),
        deleted_count=0 if dry_run else len(deleted_paths),
        blocked_by_hold_count=blocked_hold,
        blocked_by_ref_count=blocked_ref,
        blocked_by_active_count=blocked_active,
        detail_json={
            "status": "dry_run_completed" if dry_run else "cleanup_completed",
            "eligibleCount": len(deleted_paths),
            "skippedNotExpired": skipped_not_expired,
            "deletedPaths": deleted_paths[:100],
        },
        created_at=now,
    )
    session.add(audit)
    record_audit_log(
        session,
        operator=operator,
        action="LIFECYCLE_CLEANUP_DRY_RUN" if dry_run else "LIFECYCLE_CLEANUP_EXECUTED",
        target_type="file_cleanup_audits",
        target_id=audit.id,
        detail={
            "retentionDays": int(retention_days),
            "eligibleCount": len(deleted_paths),
            "deletedCount": audit.deleted_count,
            "blockedByHold": blocked_hold,
            "blockedByRef": blocked_ref,
            "blockedByActive": blocked_active,
        },
    )
    session.flush()
    return {
        "auditId": audit.id,
        "dryRun": bool(dry_run),
        "status": audit.detail_json["status"],
        "candidateCount": len(candidates),
        "eligibleCount": len(deleted_paths),
        "deletedCount": audit.deleted_count,
        "blockedByHold": blocked_hold,
        "blockedByRef": blocked_ref,
        "blockedByActive": blocked_active,
    }

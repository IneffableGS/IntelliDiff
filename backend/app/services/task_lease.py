"""Phase 1 / Track R1 (ADR-05): MySQL-backed distributed task lease, monotonic fencing_token,
five-tuple guarded writes, cross-replica cancellation, attempt-isolated artifacts & scheduler lock.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import and_, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.reliability import DistributedLockRow

TERMINAL_STATUSES = frozenset({"SUCCEEDED", "COMPLETED", "COMPLETED_WITH_ERRORS", "FAILED", "CANCELLED", "INTERRUPTED"})


@dataclass(frozen=True)
class LeaseGrant:
    acquired: bool
    task_id: str
    worker_instance_id: str
    fencing_token: int
    lease_expires_at: datetime | None
    reason: str = ""


def db_utc_now(session: Session) -> datetime:
    """Return authoritative server UTC timestamp (MySQL UTC_TIMESTAMP(6); SQLite UTC fallback for unit tests)."""
    bind = session.get_bind()
    dialect = bind.dialect.name if bind is not None else "sqlite"
    if dialect == "mysql":
        row = session.execute(text("SELECT UTC_TIMESTAMP(6)")).fetchone()
        if row and row[0] is not None:
            dt = row[0]
            if isinstance(dt, datetime):
                return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
            return datetime.fromisoformat(str(dt)).replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc)


def claim_task_lease(
    session: Session,
    model_cls: Any,
    task_id: str,
    *,
    worker_instance_id: str,
    lease_ttl_seconds: int = 60,
    expected_statuses: tuple[str, ...] = ("QUEUED", "PENDING"),
) -> LeaseGrant:
    """Atomically claim a queued/pending task and monotonically increment fencing_token."""
    now = db_utc_now(session)
    expires = now + timedelta(seconds=max(5, int(lease_ttl_seconds)))
    stmt = (
        update(model_cls)
        .where(
            and_(
                model_cls.id == task_id,
                model_cls.status.in_(expected_statuses),
                model_cls.cancel_requested_at.is_(None),
            )
        )
        .values(
            status="RUNNING",
            worker_instance_id=worker_instance_id,
            heartbeat_at=now,
            lease_expires_at=expires,
            fencing_token=model_cls.fencing_token + 1,
            updated_at=now,
        )
    )
    res = session.execute(stmt)
    session.flush()
    if int(res.rowcount or 0) != 1:
        return LeaseGrant(False, task_id, worker_instance_id, 0, None, reason="not_claimable")
    row = session.get(model_cls, task_id)
    token = int(getattr(row, "fencing_token", 0) or 0)
    return LeaseGrant(True, task_id, worker_instance_id, token, expires, reason="claimed")


def renew_task_lease(
    session: Session,
    model_cls: Any,
    task_id: str,
    *,
    worker_instance_id: str,
    fencing_token: int,
    lease_ttl_seconds: int = 60,
) -> bool:
    """Renew an active, non-expired, non-cancelled lease matching exact (worker_instance_id, fencing_token)."""
    now = db_utc_now(session)
    expires = now + timedelta(seconds=max(5, int(lease_ttl_seconds)))
    stmt = (
        update(model_cls)
        .where(
            and_(
                model_cls.id == task_id,
                model_cls.status == "RUNNING",
                model_cls.worker_instance_id == worker_instance_id,
                model_cls.fencing_token == int(fencing_token),
                model_cls.lease_expires_at.is_not(None),
                model_cls.lease_expires_at > now,
                model_cls.cancel_requested_at.is_(None),
            )
        )
        .values(
            heartbeat_at=now,
            lease_expires_at=expires,
            updated_at=now,
        )
    )
    res = session.execute(stmt)
    session.flush()
    return int(res.rowcount or 0) == 1


def reclaim_expired_lease(
    session: Session,
    model_cls: Any,
    task_id: str,
    *,
    new_worker_instance_id: str,
    lease_ttl_seconds: int = 60,
) -> LeaseGrant:
    """Atomically take over an expired RUNNING lease, incrementing fencing_token so stale owner writes fail."""
    now = db_utc_now(session)
    expires = now + timedelta(seconds=max(5, int(lease_ttl_seconds)))
    stmt = (
        update(model_cls)
        .where(
            and_(
                model_cls.id == task_id,
                model_cls.status == "RUNNING",
                model_cls.lease_expires_at.is_not(None),
                model_cls.lease_expires_at <= now,
                model_cls.cancel_requested_at.is_(None),
            )
        )
        .values(
            worker_instance_id=new_worker_instance_id,
            heartbeat_at=now,
            lease_expires_at=expires,
            fencing_token=model_cls.fencing_token + 1,
            updated_at=now,
        )
    )
    res = session.execute(stmt)
    session.flush()
    if int(res.rowcount or 0) != 1:
        return LeaseGrant(False, task_id, new_worker_instance_id, 0, None, reason="not_expired_or_cancelled")
    row = session.get(model_cls, task_id)
    token = int(getattr(row, "fencing_token", 0) or 0)
    return LeaseGrant(True, task_id, new_worker_instance_id, token, expires, reason="reclaimed")


def guarded_finalize_task(
    session: Session,
    model_cls: Any,
    task_id: str,
    *,
    worker_instance_id: str,
    fencing_token: int,
    final_status: str,
    extra_values: dict[str, Any] | None = None,
) -> bool:
    """Five-tuple guarded write: (id, status='RUNNING', worker_instance_id, fencing_token, not expired & not cancelled)."""
    now = db_utc_now(session)
    values: dict[str, Any] = {
        "status": final_status,
        "finished_at": now,
        "updated_at": now,
        "lease_expires_at": None,
    }
    if extra_values:
        values.update(extra_values)
    stmt = (
        update(model_cls)
        .where(
            and_(
                model_cls.id == task_id,
                model_cls.status == "RUNNING",
                model_cls.worker_instance_id == worker_instance_id,
                model_cls.fencing_token == int(fencing_token),
                model_cls.lease_expires_at.is_not(None),
                model_cls.lease_expires_at > now,
                model_cls.cancel_requested_at.is_(None),
            )
        )
        .values(**values)
    )
    res = session.execute(stmt)
    session.flush()
    return int(res.rowcount or 0) == 1


def request_cross_replica_cancel(
    session: Session,
    model_cls: Any,
    task_id: str,
) -> dict[str, Any]:
    """Cross-replica cancel: immediately cancels QUEUED/expired tasks; marks cancel_requested_at for active RUNNING tasks."""
    now = db_utc_now(session)
    # 1. Fast-cancel queued/pending tasks
    res_q = session.execute(
        update(model_cls)
        .where(and_(model_cls.id == task_id, model_cls.status.in_(("QUEUED", "PENDING"))))
        .values(status="CANCELLED", cancel_requested_at=now, finished_at=now, updated_at=now)
    )
    session.flush()
    if int(res_q.rowcount or 0) == 1:
        return {"taskId": task_id, "outcome": "cancelled_immediately", "status": "CANCELLED"}

    # 2. Mark running task as cancel_requested (and finalize immediately if lease already expired)
    res_r = session.execute(
        update(model_cls)
        .where(and_(model_cls.id == task_id, model_cls.status == "RUNNING"))
        .values(cancel_requested_at=now, updated_at=now)
    )
    session.flush()
    if int(res_r.rowcount or 0) == 1:
        # If lease already expired, transition cleanly to CANCELLED
        res_exp = session.execute(
            update(model_cls)
            .where(
                and_(
                    model_cls.id == task_id,
                    model_cls.status == "RUNNING",
                    or_(model_cls.lease_expires_at.is_(None), model_cls.lease_expires_at <= now),
                )
            )
            .values(status="CANCELLED", finished_at=now, updated_at=now)
        )
        session.flush()
        if int(res_exp.rowcount or 0) == 1:
            return {"taskId": task_id, "outcome": "cancelled_expired_running", "status": "CANCELLED"}
        return {"taskId": task_id, "outcome": "cancel_requested", "status": "RUNNING"}

    row = session.get(model_cls, task_id)
    cur_status = str(getattr(row, "status", "UNKNOWN")) if row is not None else "NOT_FOUND"
    return {"taskId": task_id, "outcome": "already_terminal_or_missing", "status": cur_status}


def acknowledge_worker_cancel(
    session: Session,
    model_cls: Any,
    task_id: str,
    *,
    worker_instance_id: str,
    fencing_token: int,
) -> bool:
    """Worker cooperatively transitions a cancel_requested RUNNING task to CANCELLED."""
    now = db_utc_now(session)
    res = session.execute(
        update(model_cls)
        .where(
            and_(
                model_cls.id == task_id,
                model_cls.status == "RUNNING",
                model_cls.worker_instance_id == worker_instance_id,
                model_cls.fencing_token == int(fencing_token),
                model_cls.cancel_requested_at.is_not(None),
            )
        )
        .values(status="CANCELLED", finished_at=now, lease_expires_at=None, updated_at=now)
    )
    session.flush()
    return int(res.rowcount or 0) == 1


def stage_attempt_artifact_path(base_dir: Path, task_id: str, fencing_token: int, filename: str) -> Path:
    """Isolate external files per execution attempt (attempt_<fencing_token>) to prevent stale-worker overwrite."""
    safe_name = Path(filename).name
    target_dir = base_dir / task_id / f"attempt_{int(fencing_token)}"
    target_dir.mkdir(parents=True, exist_ok=True)
    return target_dir / safe_name


def commit_staged_artifact(
    session: Session,
    model_cls: Any,
    task_id: str,
    *,
    worker_instance_id: str,
    fencing_token: int,
    artifact_ref: str,
) -> bool:
    """Only the active lease holder with matching fencing_token may publish the canonical active_artifact_ref."""
    now = db_utc_now(session)
    res = session.execute(
        update(model_cls)
        .where(
            and_(
                model_cls.id == task_id,
                model_cls.status == "RUNNING",
                model_cls.worker_instance_id == worker_instance_id,
                model_cls.fencing_token == int(fencing_token),
                model_cls.lease_expires_at.is_not(None),
                model_cls.lease_expires_at > now,
                model_cls.cancel_requested_at.is_(None),
            )
        )
        .values(active_artifact_ref=artifact_ref[:512], updated_at=now)
    )
    session.flush()
    return int(res.rowcount or 0) == 1


def recover_only_expired_tasks(
    session: Session,
    model_cls: Any,
    *,
    target_status: str = "INTERRUPTED",
) -> int:
    """Startup/background recovery that ONLY marks truly expired leases; never kills healthy sibling replicas."""
    now = db_utc_now(session)
    res = session.execute(
        update(model_cls)
        .where(
            and_(
                model_cls.status == "RUNNING",
                model_cls.lease_expires_at.is_not(None),
                model_cls.lease_expires_at <= now,
            )
        )
        .values(status=target_status, finished_at=now, updated_at=now)
    )
    session.flush()
    return int(res.rowcount or 0)


def acquire_scheduler_lock(
    session: Session,
    lock_name: str,
    *,
    owner_instance_id: str,
    ttl_seconds: int = 60,
) -> tuple[bool, int]:
    """Prevent duplicate cron/scheduler firing across multiple API replicas using distributed_locks."""
    now = db_utc_now(session)
    expires = now + timedelta(seconds=max(5, int(ttl_seconds)))
    existing = session.get(DistributedLockRow, lock_name)
    if existing is None:
        try:
            with session.begin_nested():
                session.add(
                    DistributedLockRow(
                        lock_name=lock_name,
                        owner_instance_id=owner_instance_id,
                        fencing_token=1,
                        lease_expires_at=expires,
                        updated_at=now,
                    )
                )
                session.flush()
            return True, 1
        except IntegrityError:
            pass

    res = session.execute(
        update(DistributedLockRow)
        .where(
            and_(
                DistributedLockRow.lock_name == lock_name,
                or_(
                    DistributedLockRow.owner_instance_id == owner_instance_id,
                    DistributedLockRow.lease_expires_at <= now,
                ),
            )
        )
        .values(
            owner_instance_id=owner_instance_id,
            fencing_token=DistributedLockRow.fencing_token + 1,
            lease_expires_at=expires,
            updated_at=now,
        )
        .execution_options(synchronize_session=False)
    )
    session.flush()
    if int(res.rowcount or 0) == 1:
        session.expire(existing)
        row = session.get(DistributedLockRow, lock_name)
        return True, int(row.fencing_token if row else 0)
    return False, 0

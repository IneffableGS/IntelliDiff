"""Phase 1 / Track L1 (ADR-06): Transactional Notification Outbox with idempotency_key,
stable Message-ID, lease-based async SMTP delivery, exponential backoff, dead-letter replay
& delivery_uncertain_risk tracking (logical event dedup != external SMTP exactly-once).
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.reliability import NotificationOutboxRow
from app.services.audit_logs import record_audit_log
from app.services.task_lease import db_utc_now


def build_stable_message_id(idempotency_key: str, *, domain: str = "civs.local") -> str:
    digest = hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()[:24]
    return f"<civs-{digest}@{domain}>"


def enqueue_notification(
    session: Session,
    *,
    idempotency_key: str,
    event_type: str,
    target_type: str,
    target_id: str,
    payload: dict[str, Any],
    created_by: str = "system",
    max_attempts: int = 5,
) -> tuple[NotificationOutboxRow, bool]:
    """Enqueue notification in the SAME DB transaction as business state (deduplicated by idempotency_key).

    Returns (row, created_new). Never blocks core verification even if SMTP is down.
    """
    cleaned_key = idempotency_key.strip()[:160]
    existing = session.scalar(
        select(NotificationOutboxRow).where(NotificationOutboxRow.idempotency_key == cleaned_key)
    )
    if existing is not None:
        return existing, False

    now = db_utc_now(session)
    row = NotificationOutboxRow(
        id=f"OUT-{secrets.token_hex(6).upper()}",
        idempotency_key=cleaned_key,
        event_type=event_type[:64],
        target_type=target_type[:64],
        target_id=target_id[:128],
        message_id=build_stable_message_id(cleaned_key),
        payload_json=dict(payload or {}),
        status="PENDING",
        attempt_count=0,
        max_attempts=max(1, int(max_attempts)),
        next_retry_at=now,
        lease_owner=None,
        lease_expires_at=None,
        delivery_uncertain_risk=False,
        last_error="",
        created_by=created_by[:200],
        created_at=now,
        sent_at=None,
        updated_at=now,
    )
    try:
        with session.begin_nested():
            session.add(row)
            session.flush()
        return row, True
    except IntegrityError:
        dedup = session.scalar(
            select(NotificationOutboxRow).where(NotificationOutboxRow.idempotency_key == cleaned_key)
        )
        if dedup is None:
            raise
        return dedup, False


def claim_outbox_batch(
    session: Session,
    *,
    worker_id: str,
    limit: int = 10,
    lease_seconds: int = 60,
) -> list[NotificationOutboxRow]:
    """Claim due PENDING/RETRY_WAIT outbox rows with delivery lease."""
    now = db_utc_now(session)
    expires = now + timedelta(seconds=max(5, int(lease_seconds)))
    candidates = list(
        session.scalars(
            select(NotificationOutboxRow)
            .where(
                and_(
                    NotificationOutboxRow.status.in_(("PENDING", "RETRY_WAIT")),
                    or_(
                        NotificationOutboxRow.next_retry_at.is_(None),
                        NotificationOutboxRow.next_retry_at <= now,
                    ),
                )
            )
            .order_by(NotificationOutboxRow.created_at.asc())
            .limit(max(1, int(limit)))
        ).all()
    )
    claimed: list[NotificationOutboxRow] = []
    for cand in candidates:
        res = session.execute(
            update(NotificationOutboxRow)
            .where(
                and_(
                    NotificationOutboxRow.id == cand.id,
                    NotificationOutboxRow.status.in_(("PENDING", "RETRY_WAIT")),
                )
            )
            .values(
                status="SENDING",
                lease_owner=worker_id,
                lease_expires_at=expires,
                attempt_count=NotificationOutboxRow.attempt_count + 1,
                updated_at=now,
            )
            .execution_options(synchronize_session=False)
        )
        if int(res.rowcount or 0) == 1:
            session.expire(cand)
            claimed.append(session.get(NotificationOutboxRow, cand.id))
    session.flush()
    return [c for c in claimed if c is not None]


def deliver_outbox_item(
    session: Session,
    item_id: str,
    *,
    worker_id: str,
    sender_fn: Callable[[NotificationOutboxRow], None],
    base_backoff_seconds: int = 30,
) -> dict[str, Any]:
    """Deliver a claimed outbox item via sender_fn with exponential backoff & dead-letter transition."""
    row = session.get(NotificationOutboxRow, item_id)
    if row is None or row.status != "SENDING" or row.lease_owner != worker_id:
        return {"id": item_id, "delivered": False, "status": row.status if row else "NOT_FOUND"}

    now = db_utc_now(session)
    try:
        sender_fn(row)
    except Exception as exc:  # noqa: BLE001
        err_msg = f"{type(exc).__name__}: {str(exc)}"[:400]
        # Network timeout/drop after DATA may have been accepted by remote SMTP -> delivery_uncertain_risk
        uncertain = any(k in err_msg.lower() for k in ("timeout", "timed out", "connection reset", "broken pipe", "eof"))
        is_dead = int(row.attempt_count) >= int(row.max_attempts)
        new_status = "DEAD_LETTER" if is_dead else "RETRY_WAIT"
        delay = base_backoff_seconds * (2 ** max(0, int(row.attempt_count) - 1))
        next_at = None if is_dead else (now + timedelta(seconds=delay))
        row.status = new_status
        row.last_error = err_msg
        row.delivery_uncertain_risk = bool(row.delivery_uncertain_risk or uncertain)
        row.next_retry_at = next_at
        row.lease_owner = None
        row.lease_expires_at = None
        row.updated_at = now
        session.flush()
        return {
            "id": row.id,
            "delivered": False,
            "status": new_status,
            "attemptCount": row.attempt_count,
            "deliveryUncertainRisk": row.delivery_uncertain_risk,
            "error": err_msg,
        }

    row.status = "SENT"
    row.sent_at = now
    row.last_error = ""
    row.lease_owner = None
    row.lease_expires_at = None
    row.updated_at = now
    session.flush()
    return {"id": row.id, "delivered": True, "status": "SENT", "messageId": row.message_id}


def recover_interrupted_outbox_deliveries(session: Session) -> int:
    """On restart/watchdog: recover expired SENDING leases and explicitly flag delivery_uncertain_risk=True."""
    now = db_utc_now(session)
    res = session.execute(
        update(NotificationOutboxRow)
        .where(
            and_(
                NotificationOutboxRow.status == "SENDING",
                NotificationOutboxRow.lease_expires_at.is_not(None),
                NotificationOutboxRow.lease_expires_at <= now,
            )
        )
        .values(
            status="RETRY_WAIT",
            delivery_uncertain_risk=True,
            lease_owner=None,
            lease_expires_at=None,
            next_retry_at=now,
            last_error="Worker interrupted mid-delivery; marked delivery_uncertain_risk=True",
            updated_at=now,
        )
        .execution_options(synchronize_session=False)
    )
    session.flush()
    session.expire_all()
    return int(res.rowcount or 0)


def replay_dead_letter(session: Session, item_id: str, *, operator: str) -> dict[str, Any] | None:
    """Authorized manual replay of a DEAD_LETTER notification with audit trail."""
    row = session.get(NotificationOutboxRow, item_id)
    if row is None:
        return None
    now = db_utc_now(session)
    row.status = "PENDING"
    row.attempt_count = 0
    row.next_retry_at = now
    row.lease_owner = None
    row.lease_expires_at = None
    row.updated_at = now
    record_audit_log(
        session,
        operator=operator,
        action="OUTBOX_DEAD_LETTER_REPLAY",
        target_type="notification_outbox",
        target_id=row.id,
        detail={"idempotencyKey": row.idempotency_key, "messageId": row.message_id},
    )
    session.flush()
    return {
        "id": row.id,
        "status": row.status,
        "messageId": row.message_id,
        "deliveryUncertainRisk": bool(row.delivery_uncertain_risk),
    }

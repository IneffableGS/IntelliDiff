"""Phase 1 / Track L1 (ADR-06): Persistent AI observability summary, status, token usage & stage timings."""

from __future__ import annotations

import secrets
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.reliability import AiInvocationLogRow
from app.services.task_lease import db_utc_now


def record_ai_invocation_log(
    session: Session,
    *,
    trace_id: str,
    stage: str,
    model: str,
    status: str,
    elapsed_ms: int,
    task_id: str | None = None,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
    total_tokens: int | None = None,
    summary: dict[str, Any] | None = None,
    operator: str = "system",
) -> AiInvocationLogRow:
    row = AiInvocationLogRow(
        id=f"AIO-{secrets.token_hex(6).upper()}",
        trace_id=trace_id[:64],
        task_id=task_id[:64] if task_id else None,
        stage=stage[:64],
        model=model[:128],
        status=status[:32],
        elapsed_ms=max(0, int(elapsed_ms)),
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        summary_json=dict(summary or {}),
        operator=operator[:200],
        created_at=db_utc_now(session),
    )
    session.add(row)
    session.flush()
    return row


def query_ai_invocation_logs(
    session: Session,
    *,
    task_id: str | None = None,
    stage: str | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    stmt = select(AiInvocationLogRow)
    if task_id:
        stmt = stmt.where(AiInvocationLogRow.task_id == task_id.strip())
    if stage:
        stmt = stmt.where(AiInvocationLogRow.stage == stage.strip())
    if status:
        stmt = stmt.where(AiInvocationLogRow.status == status.strip())
    total = int(session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = list(
        session.scalars(
            stmt.order_by(AiInvocationLogRow.created_at.desc())
            .offset(max(0, int(offset)))
            .limit(min(200, max(1, int(limit))))
        ).all()
    )
    return {
        "total": total,
        "items": [
            {
                "id": r.id,
                "traceId": r.trace_id,
                "taskId": r.task_id,
                "stage": r.stage,
                "model": r.model,
                "status": r.status,
                "elapsedMs": r.elapsed_ms,
                "promptTokens": r.prompt_tokens,
                "completionTokens": r.completion_tokens,
                "totalTokens": r.total_tokens,
                "summary": r.summary_json,
                "operator": r.operator,
                "createdAt": r.created_at.isoformat().replace("+00:00", "Z"),
            }
            for r in rows
        ],
    }

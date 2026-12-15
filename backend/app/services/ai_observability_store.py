"""Phase 1 / Track L1 (ADR-06): Persistent AI observability summary, status, token usage & stage timings."""

from __future__ import annotations

import logging
import secrets
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.reliability import AiInvocationLogRow
from app.services.task_lease import db_utc_now

logger = logging.getLogger(__name__)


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


def _safe_opt_int(val: Any) -> int | None:
    if type(val) is int and val >= 0:
        return val
    if type(val) is float and val >= 0 and val.is_integer():
        return int(val)
    return None


def persist_ai_traces(
    session: Session,
    traces: list[dict[str, Any]] | None,
    *,
    task_id: str | None = None,
    operator: str = "system",
) -> int:
    """Persist real AI invocation/degraded/skipped trace records idempotently into ai_invocation_logs."""
    if not traces:
        return 0
    valid = [t for t in traces if isinstance(t, dict)]
    if not valid:
        return 0
    candidate_ids = [str(t.get("traceId") or "").strip()[:64] for t in valid if str(t.get("traceId") or "").strip()]
    existing_ids: set[str] = set()
    try:
        with session.begin_nested():
            if candidate_ids:
                existing_ids = set(
                    session.scalars(
                        select(AiInvocationLogRow.trace_id).where(AiInvocationLogRow.trace_id.in_(candidate_ids))
                    ).all()
                )
            inserted = 0
            seen_batch: set[str] = set()
            for rec in valid:
                tid = str(rec.get("traceId") or "").strip()[:64] or f"ai-{secrets.token_hex(6)}"
                if tid in existing_ids or tid in seen_batch:
                    continue
                seen_batch.add(tid)
                usage = rec.get("tokenUsage") if isinstance(rec.get("tokenUsage"), dict) else {}
                summary_payload = {
                    "stageLabel": str(rec.get("stageLabel") or rec.get("stage") or ""),
                    "sceneTask": str(rec.get("sceneTask") or "audit"),
                    "provider": str(rec.get("provider") or "AI 基座平台"),
                    "domainCode": str(rec.get("domainCode") or ""),
                    "sceneVersion": str(rec.get("sceneVersion") or ""),
                    "requestId": str(rec.get("requestId") or ""),
                    "httpStatus": rec.get("httpStatus"),
                    "retryCount": int(rec.get("retryCount") or 0),
                    "requestAttempts": int(rec.get("requestAttempts") or 0),
                    "failureStage": str(rec.get("failureStage") or ""),
                    "upstreamCode": str(rec.get("upstreamCode") or ""),
                    "endpointPath": str(rec.get("endpointPath") or ""),
                    "diagnosticHint": str(rec.get("diagnosticHint") or ""),
                    "startedAt": str(rec.get("startedAt") or ""),
                    "finishedAt": str(rec.get("finishedAt") or ""),
                    "inputSummary": str(rec.get("inputSummary") or ""),
                    "outputSummary": str(rec.get("outputSummary") or ""),
                    "recognitionResult": str(rec.get("recognitionResult") or ""),
                    "verdictConclusion": str(rec.get("verdictConclusion") or ""),
                    "errorCode": str(rec.get("errorCode") or ""),
                    "errorMessage": str(rec.get("errorMessage") or ""),
                    "promptHash": str(rec.get("promptHash") or ""),
                    "adopted": rec.get("adopted"),
                    "adoptionReason": str(rec.get("adoptionReason") or ""),
                    "tokenUsage": dict(usage),
                }
                record_ai_invocation_log(
                    session,
                    trace_id=tid,
                    task_id=task_id,
                    stage=str(rec.get("stage") or "model_scene_call"),
                    model=str(rec.get("model") or ""),
                    status=str(rec.get("status") or "failed"),
                    elapsed_ms=int(round(float(rec.get("elapsedMs") or 0.0))),
                    prompt_tokens=_safe_opt_int(usage.get("promptTokens")),
                    completion_tokens=_safe_opt_int(usage.get("completionTokens")),
                    total_tokens=_safe_opt_int(usage.get("totalTokens")),
                    summary=summary_payload,
                    operator=operator,
                )
                inserted += 1
            return inserted
    except SQLAlchemyError:
        logger.warning("persist_ai_traces skipped due to database error (check ai_invocation_logs migration)", exc_info=True)
        return 0


def _row_to_invocation_record(row: AiInvocationLogRow) -> dict[str, Any]:
    meta = dict(row.summary_json) if isinstance(row.summary_json, dict) else {}
    created_iso = row.created_at.isoformat().replace("+00:00", "Z")
    usage_raw = meta.get("tokenUsage") if isinstance(meta.get("tokenUsage"), dict) else {}
    supported = bool(
        usage_raw.get("supported")
        or any(v is not None for v in (row.prompt_tokens, row.completion_tokens, row.total_tokens))
    )
    request_attempts = int(meta.get("requestAttempts") or (1 if meta.get("httpStatus") is not None else 0))
    return {
        "id": row.id,
        "traceId": row.trace_id,
        "taskId": row.task_id,
        "requestId": str(meta.get("requestId") or ""),
        "stage": row.stage,
        "stageLabel": str(meta.get("stageLabel") or row.stage),
        "sceneTask": str(meta.get("sceneTask") or "audit"),
        "provider": str(meta.get("provider") or "AI 基座平台"),
        "model": row.model or "GLM-5.3-Flash",
        "domainCode": str(meta.get("domainCode") or ""),
        "sceneVersion": str(meta.get("sceneVersion") or ""),
        "startedAt": str(meta.get("startedAt") or created_iso),
        "finishedAt": str(meta.get("finishedAt") or created_iso),
        "elapsedMs": float(row.elapsed_ms or 0),
        "httpStatus": meta.get("httpStatus"),
        "status": row.status,
        "retryCount": int(meta.get("retryCount") or 0),
        "requestAttempts": request_attempts,
        "failureStage": str(meta.get("failureStage") or ""),
        "upstreamCode": str(meta.get("upstreamCode") or ""),
        "endpointPath": str(meta.get("endpointPath") or ""),
        "diagnosticHint": str(meta.get("diagnosticHint") or ""),
        "tokenUsage": {
            "promptTokens": row.prompt_tokens if row.prompt_tokens is not None else usage_raw.get("promptTokens"),
            "completionTokens": row.completion_tokens if row.completion_tokens is not None else usage_raw.get("completionTokens"),
            "totalTokens": row.total_tokens if row.total_tokens is not None else usage_raw.get("totalTokens"),
            "supported": supported,
            "note": str(
                usage_raw.get("note")
                or (
                    ""
                    if supported
                    else ("本次未发起远程场景请求" if not request_attempts else "当前模型平台接口未返回 Token 用量统计")
                )
            ),
        },
        "inputSummary": str(meta.get("inputSummary") or ""),
        "outputSummary": str(meta.get("outputSummary") or ""),
        "recognitionResult": str(meta.get("recognitionResult") or ""),
        "verdictConclusion": str(meta.get("verdictConclusion") or ""),
        "errorCode": str(meta.get("errorCode") or ""),
        "errorMessage": str(meta.get("errorMessage") or ""),
        "promptHash": str(meta.get("promptHash") or ""),
        "adopted": meta.get("adopted"),
        "adoptionReason": str(meta.get("adoptionReason") or ""),
        "operator": row.operator,
        "persisted": True,
    }


def list_persistent_ai_invocations(
    session: Session,
    *,
    task_id: str | None = None,
    stage: str | None = None,
    status: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    stmt = select(AiInvocationLogRow)
    if task_id:
        stmt = stmt.where(AiInvocationLogRow.task_id == task_id.strip())
    if stage:
        stmt = stmt.where(AiInvocationLogRow.stage == stage.strip())
    if status:
        stmt = stmt.where(AiInvocationLogRow.status == status.strip())
    try:
        rows = list(
            session.scalars(
                stmt.order_by(AiInvocationLogRow.created_at.desc()).limit(min(500, max(1, int(limit or 100))))
            ).all()
        )
    except SQLAlchemyError:
        logger.warning("list_persistent_ai_invocations fallback to empty due to DB error", exc_info=True)
        return []
    return [_row_to_invocation_record(r) for r in rows]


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

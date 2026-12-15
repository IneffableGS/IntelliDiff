"""Unified Comparison Task Lifecycle State Machine & Summary Helpers (Phase 1A).

Pure-Python module enforcing deterministic task state transitions across all
formats and engines while staying aligned with existing `pdf_compare_tasks`
statuses (`queued`, `running`, `completed`/`succeeded`, `failed`, `cancelled`).
"""

from __future__ import annotations

from enum import Enum
from typing import Any


class CompareTaskStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_TASK_STATUSES: frozenset[CompareTaskStatus] = frozenset(
    {
        CompareTaskStatus.SUCCEEDED,
        CompareTaskStatus.FAILED,
        CompareTaskStatus.CANCELLED,
    }
)

LEGAL_TASK_TRANSITIONS: dict[CompareTaskStatus, frozenset[CompareTaskStatus]] = {
    CompareTaskStatus.QUEUED: frozenset(
        {
            CompareTaskStatus.RUNNING,
            CompareTaskStatus.SUCCEEDED,
            CompareTaskStatus.FAILED,
            CompareTaskStatus.CANCELLED,
        }
    ),
    CompareTaskStatus.RUNNING: frozenset(
        {
            CompareTaskStatus.SUCCEEDED,
            CompareTaskStatus.FAILED,
            CompareTaskStatus.CANCELLED,
        }
    ),
    CompareTaskStatus.SUCCEEDED: frozenset(),
    CompareTaskStatus.FAILED: frozenset(),
    CompareTaskStatus.CANCELLED: frozenset(),
}


def normalize_task_status(raw: str | CompareTaskStatus | None) -> CompareTaskStatus:
    if isinstance(raw, CompareTaskStatus):
        return raw
    val = str(raw or "").strip().lower()
    if val in {"completed", "done", "success", "succeeded"}:
        return CompareTaskStatus.SUCCEEDED
    if val in {"running", "in_progress", "processing"}:
        return CompareTaskStatus.RUNNING
    if val in {"cancelled", "canceled"}:
        return CompareTaskStatus.CANCELLED
    if val in {"failed", "error", "timeout"}:
        return CompareTaskStatus.FAILED
    return CompareTaskStatus.QUEUED


def is_terminal_status(status: str | CompareTaskStatus | None) -> bool:
    return normalize_task_status(status) in TERMINAL_TASK_STATUSES


def validate_transition(
    current: str | CompareTaskStatus,
    target: str | CompareTaskStatus,
) -> bool:
    cur = normalize_task_status(current)
    nxt = normalize_task_status(target)
    if cur == nxt:
        return True
    return nxt in LEGAL_TASK_TRANSITIONS[cur]


def build_task_summary(
    *,
    task_id: str,
    source_table: str,
    source_task_id: str,
    format_family: str,
    engine_id: str,
    engine_version: str,
    compare_mode: str,
    status: str,
    verdict: str,
    baseline_name: str,
    target_name: str,
    created_by: str,
    created_at: str | None,
    updated_at: str | None,
    finished_at: str | None,
    error_message: str = "",
) -> dict[str, Any]:
    return {
        "taskId": task_id,
        "sourceTable": source_table,
        "sourceTaskId": source_task_id,
        "formatFamily": format_family,
        "engineId": engine_id,
        "engineVersion": engine_version,
        "compareMode": compare_mode,
        "status": normalize_task_status(status).value,
        "verdict": verdict,
        "baselineName": baseline_name,
        "targetName": target_name,
        "baselineFileName": baseline_name,
        "targetFileName": target_name,
        "createdBy": created_by,
        "createdAt": created_at,
        "updatedAt": updated_at,
        "finishedAt": finished_at,
        "errorMessage": error_message,
    }

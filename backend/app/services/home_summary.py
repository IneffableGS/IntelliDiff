"""Lightweight Home Workspace Aggregation Service (`GET /api/v1/home/summary`).

Design invariants:
- Read-only, zero dedicated DB tables, zero self-HTTP calls, zero heavy JSON column loads.
- Strictly avoids OCR init, PDF engine init, S3 scans, Oracle queries, or live AI HTTP probes.
- All calendar "today" windows follow Beijing Time (`Asia/Shanghai`, UTC+8) half-open `[start, end)`.
- Deduplicates verification records identically to `analytics.py` (`(document_type, document_key or policy_no or id)`).
- Never double-counts delegated PDF tasks between `compare_tasks` and `pdf_compare_tasks`.
- Never leaks server filesystem paths, DSNs, SMTP hosts, secret names, or unauthorized module data.
- Isolates per-section failures via `sectionStatus` so one failing query never renders as `0` or breaks Home.
- In-memory TTL cache is strictly keyed by `(actorType, subject, role, scopes)`.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.audit import AuditLogRow
from app.models.batch import BatchJobRow
from app.models.compare import CompareTaskRow
from app.models.pdf_compare import PdfCompareTaskRow
from app.models.records import VerificationRecordRow
from app.services.batch_scheduler import (
    DEFAULT_SCHEDULE_TIME,
    MAX_INTERVAL_MINUTES,
    compute_next_schedule_run,
    format_schedule_summary,
)
from app.services.compare_platform.registry import get_default_engine_registry
from app.services.oracle_client import oracle_config_gaps
from app.services.s3_client import s3_config_gaps
from app.services.vision import vision_health
from app.services.workbench_settings import _public as public_workbench_settings, ensure_settings

logger = logging.getLogger(__name__)

_CST = timezone(timedelta(hours=8))
_HOME_CACHE_TTL_SECONDS = 8.0
_SHARED_HEALTH_TTL_SECONDS = 15.0
_HOME_CACHE_MAX_ENTRIES = 64
_HOME_CACHE_LOCK = threading.Lock()
_HOME_CACHE: dict[tuple[Any, ...], tuple[float, dict[str, Any]]] = {}
_INFLIGHT_EVENTS: dict[tuple[Any, ...], threading.Event] = {}
_SHARED_HEALTH_CACHE: tuple[float, dict[str, Any]] | None = None
_CACHE_STATS: dict[str, int] = {
    "hits": 0,
    "misses": 0,
    "coalesced": 0,
    "sharedHealthHits": 0,
    "sharedHealthMisses": 0,
}

# Canonical backend statuses
_RUNNING_BATCH_STATUSES = ("RUNNING", "PENDING", "CANCELLING")
_ABNORMAL_BATCH_STATUSES = ("FAILED", "INTERRUPTED")
_COMPLETED_BATCH_STATUSES = ("COMPLETED", "SUCCESS", "COMPLETED_WITH_ERRORS", "PARTIAL")

_RUNNING_COMPARE_STATUSES = ("RUNNING", "QUEUED", "CANCELLING")
_FAILED_COMPARE_STATUSES = ("FAILED", "TIMEOUT")

_ACTIONABLE_VERDICTS = ("FAIL", "REVIEW_REQUIRED", "PENDING_RETEST", "INCOMPLETE")

_VERDICT_LABELS: dict[str, str] = {
    "PASS": "一致",
    "FAIL": "不一致",
    "REVIEW_REQUIRED": "需复核",
    "PENDING_RETEST": "待复测",
    "INCOMPLETE": "无法判定",
    "一致": "一致",
    "不一致": "不一致",
    "需复核": "需复核",
    "无法判定": "无法判定",
}

_BATCH_STATUS_LABELS: dict[str, str] = {
    "PENDING": "排队中",
    "RUNNING": "执行中",
    "CANCELLING": "取消中",
    "COMPLETED": "已完成",
    "COMPLETED_WITH_ERRORS": "部分异常",
    "SUCCESS": "已完成",
    "PARTIAL": "部分异常",
    "FAILED": "执行失败",
    "INTERRUPTED": "已中断",
    "CANCELLED": "已取消",
}

_FORMAT_LABELS: dict[str, str] = {
    "pdf": "PDF",
    "image": "图片",
    "text": "文本",
    "markdown": "Markdown",
    "code": "代码",
    "structured_data": "结构化数据",
}


def reset_home_summary_cache() -> None:
    """Clear in-memory Home summary & shared health caches (used in tests and settings updates)."""
    global _SHARED_HEALTH_CACHE
    with _HOME_CACHE_LOCK:
        _HOME_CACHE.clear()
        _INFLIGHT_EVENTS.clear()
        _SHARED_HEALTH_CACHE = None
        for k in list(_CACHE_STATS.keys()):
            _CACHE_STATS[k] = 0


def get_home_cache_stats() -> dict[str, int]:
    """Return lightweight in-memory cache hit/miss/coalesced counters."""
    with _HOME_CACHE_LOCK:
        return dict(_CACHE_STATS)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _iso_utc(value: datetime | None) -> str | None:
    dt = _as_utc(value)
    if dt is None:
        return None
    return dt.isoformat().replace("+00:00", "Z")


def _beijing_today_window(now_utc: datetime) -> tuple[str, datetime, datetime]:
    now_cst = now_utc.astimezone(_CST)
    start_cst = datetime(now_cst.year, now_cst.month, now_cst.day, 0, 0, 0, tzinfo=_CST)
    end_cst = start_cst + timedelta(days=1)
    return start_cst.strftime("%Y-%m-%d"), start_cst.astimezone(timezone.utc), end_cst.astimezone(timezone.utc)


def _principal_capabilities(principal: dict[str, Any] | None) -> dict[str, Any]:
    if not principal:
        return {
            "actorType": "anonymous",
            "role": "viewer",
            "canCreateCompare": False,
            "canVerifyPolicy": False,
            "canViewReports": False,
            "canViewAudit": False,
            "canManageBatch": False,
            "canManageSchedules": False,
            "canViewDiagnostics": False,
            "canManageUsers": False,
            "canViewSystemDetails": False,
        }
    actor_type = str(principal.get("actorType") or "user")
    role = str(principal.get("role") or "viewer").strip().lower()
    scopes = set(principal.get("scopes") or [])
    if actor_type == "service":
        return {
            "actorType": "service",
            "role": "service",
            "canCreateCompare": "compare:run" in scopes,
            "canVerifyPolicy": "compare:run" in scopes,
            "canViewReports": "report:read" in scopes,
            "canViewAudit": "audit:read" in scopes,
            "canManageBatch": "batch:trigger" in scopes,
            "canManageSchedules": False,
            "canViewDiagnostics": "health:read" in scopes,
            "canManageUsers": False,
            "canViewSystemDetails": "health:read" in scopes,
        }
    return {
        "actorType": "user",
        "role": role,
        "canCreateCompare": role in {"reviewer", "admin"},
        "canVerifyPolicy": role in {"reviewer", "admin"},
        "canViewReports": True,
        "canViewAudit": role in {"auditor", "admin"},
        "canManageBatch": role == "admin",
        "canManageSchedules": role == "admin",
        "canViewDiagnostics": role in {"auditor", "admin"},
        "canManageUsers": role == "admin",
        "canViewSystemDetails": role == "admin",
    }


def _cache_key(principal: dict[str, Any] | None) -> tuple[Any, ...]:
    if not principal:
        return ("anonymous", "", "viewer", ())
    actor_type = str(principal.get("actorType") or "user")
    subject = str(principal.get("username") or principal.get("accountId") or principal.get("name") or "")
    role = str(principal.get("role") or "viewer").strip().lower()
    scopes = tuple(sorted(str(s) for s in (principal.get("scopes") or [])))
    return (actor_type, subject, role, scopes)


def _format_route_for_family(fmt: str) -> str:
    return {
        "pdf": "/compare/pdf",
        "image": "/compare/image",
        "text": "/compare/text",
        "markdown": "/compare/markdown",
        "code": "/compare/code",
        "structured_data": "/compare/structured",
    }.get((fmt or "").strip().lower(), "/compare/new")


def _derive_batch_stage(job: BatchJobRow) -> str:
    st = (job.status or "").upper()
    total = int(job.total_items or 0)
    done = int(job.success_items or 0) + int(job.failed_items or 0) + int(job.skipped_items or 0) + int(job.interrupted_items or 0)
    running = int(job.running_items or 0)
    if st in {"COMPLETED", "SUCCESS"}:
        return "archived"
    if st in {"COMPLETED_WITH_ERRORS", "PARTIAL"}:
        return "verdict"
    if st in {"FAILED", "INTERRUPTED", "CANCELLED"}:
        return "failed"
    if st == "PENDING":
        return "fetch"
    if total == 0:
        return "pair"
    if running > 0 or done < total:
        return "compare"
    return "verdict"


def _compute_authoritative_duration_ms(
    *,
    status: str | None,
    started_at: datetime | None,
    created_at: datetime | None,
    finished_at: datetime | None,
    stored_duration_ms: int | None,
) -> int | None:
    st = (status or "").upper()
    if st in {"PENDING", "QUEUED"}:
        return None
    if st in {"RUNNING", "CANCELLING", "IN_PROGRESS"}:
        return None  # Live ticking happens client-side anchored to startedAt
    if stored_duration_ms is not None and stored_duration_ms > 0:
        return int(stored_duration_ms)
    start_dt = _as_utc(started_at or created_at)
    end_dt = _as_utc(finished_at)
    if start_dt is None or end_dt is None:
        return None
    return max(0, int(round((end_dt - start_dt).total_seconds() * 1000)))


def _summarize_metrics_and_inbox(
    session: Session,
    *,
    today_start_utc: datetime,
    today_end_utc: datetime,
    can_view_audit: bool,
    now_utc: datetime,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any], dict[str, dict[str, Any]]]:
    section_status: dict[str, dict[str, Any]] = {}
    now_iso = _iso_utc(now_utc) or ""

    # 1. Verification records (lightweight column projection ONLY — no JSON snapshots loaded)
    ver_total_today_dedup = 0
    ver_raw_today = 0
    ver_pass_today = 0
    ver_pending_review_dedup = 0
    ver_fail_dedup = 0
    ver_review_req_dedup = 0
    ver_incomplete_dedup = 0
    ver_pending_retest_dedup = 0
    inbox_records: list[dict[str, Any]] = []
    metrics_ver_ok = True

    try:
        rec_rows = session.execute(
            select(
                VerificationRecordRow.id,
                VerificationRecordRow.created_at,
                VerificationRecordRow.updated_at,
                VerificationRecordRow.policy_no,
                VerificationRecordRow.document_type,
                VerificationRecordRow.document_key,
                VerificationRecordRow.product_name,
                VerificationRecordRow.verdict,
                VerificationRecordRow.source,
                VerificationRecordRow.round_no,
            )
            .where(VerificationRecordRow.deleted_at.is_(None))
            .order_by(
                VerificationRecordRow.round_no.desc(),
                VerificationRecordRow.created_at.desc(),
                VerificationRecordRow.id.desc(),
            )
            .limit(1000)
        ).all()

        seen_all: set[tuple[str, str]] = set()
        seen_today: set[tuple[str, str]] = set()
        urgency_rank = {
            "FAIL": 1,
            "REVIEW_REQUIRED": 2,
            "PENDING_RETEST": 3,
            "INCOMPLETE": 4,
        }

        for r in rec_rows:
            doc_type = (r.document_type or "policy_contract").strip() or "policy_contract"
            doc_key = (r.document_key or r.policy_no or r.id).strip()
            dedup_key = (doc_type, doc_key)
            created_utc = _as_utc(r.created_at)
            updated_utc = _as_utc(r.updated_at) or created_utc

            if created_utc is not None and today_start_utc <= created_utc < today_end_utc:
                ver_raw_today += 1
                if dedup_key not in seen_today:
                    seen_today.add(dedup_key)
                    ver_total_today_dedup += 1
                    if r.verdict == "PASS":
                        ver_pass_today += 1

            if dedup_key not in seen_all:
                seen_all.add(dedup_key)
                if r.verdict in _ACTIONABLE_VERDICTS:
                    ver_pending_review_dedup += 1
                    if r.verdict == "FAIL":
                        ver_fail_dedup += 1
                    elif r.verdict == "REVIEW_REQUIRED":
                        ver_review_req_dedup += 1
                    elif r.verdict == "PENDING_RETEST":
                        ver_pending_retest_dedup += 1
                    elif r.verdict == "INCOMPLETE":
                        ver_incomplete_dedup += 1

                    if len(inbox_records) < 40:
                        doc_label = (r.document_key or r.policy_no or r.id).strip()
                        title = r.product_name.strip() if (r.product_name or "").strip() else doc_label
                        inbox_records.append(
                            {
                                "id": f"rec:{r.id}",
                                "kind": "verification_record",
                                "entityId": r.id,
                                "title": title,
                                "subtitle": f"{doc_label} · 第 {int(r.round_no or 1)} 轮 · {'批量核验' if r.source == 'BATCH_S3' else '手工上传'}",
                                "urgency": "high" if r.verdict == "FAIL" else ("medium" if r.verdict in {"REVIEW_REQUIRED", "PENDING_RETEST"} else "low"),
                                "urgencyScore": urgency_rank.get(r.verdict, 5),
                                "status": r.verdict,
                                "statusLabel": _VERDICT_LABELS.get(r.verdict, r.verdict),
                                "occurredAt": _iso_utc(updated_utc),
                                "targetPath": "/verification-records",
                                "filterParams": {"verdict": r.verdict, "recordId": r.id},
                            }
                        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("home summary verification_records query failed: %s", type(exc).__name__)
        session.rollback()
        metrics_ver_ok = False

    # 2. Batch jobs (lightweight count + top recent active/abnormal/completed rows)
    batch_running_count = 0
    batch_failed_count = 0
    batch_interrupted_count = 0
    batch_completed_today = 0
    batch_failed_today = 0
    active_batch_items: list[dict[str, Any]] = []
    recent_batch_items: list[dict[str, Any]] = []
    inbox_batch_items: list[dict[str, Any]] = []
    metrics_batch_ok = True

    try:
        status_counts_rows = session.execute(
            select(func.upper(BatchJobRow.status), func.count(BatchJobRow.id)).group_by(
                func.upper(BatchJobRow.status)
            )
        ).all()
        for st_val, cnt in status_counts_rows:
            st_u = str(st_val or "").upper()
            n = int(cnt or 0)
            if st_u in _RUNNING_BATCH_STATUSES:
                batch_running_count += n
            elif st_u == "FAILED":
                batch_failed_count += n
            elif st_u == "INTERRUPTED":
                batch_interrupted_count += n

        today_batch_rows = session.execute(
            select(func.upper(BatchJobRow.status), func.count(BatchJobRow.id))
            .where(BatchJobRow.created_at >= today_start_utc, BatchJobRow.created_at < today_end_utc)
            .group_by(func.upper(BatchJobRow.status))
        ).all()
        for st_val, cnt in today_batch_rows:
            st_u = str(st_val or "").upper()
            n = int(cnt or 0)
            if st_u in _COMPLETED_BATCH_STATUSES:
                batch_completed_today += n
            elif st_u in _ABNORMAL_BATCH_STATUSES:
                batch_failed_today += n

        recent_jobs = list(
            session.scalars(
                select(BatchJobRow).order_by(BatchJobRow.updated_at.desc(), BatchJobRow.created_at.desc()).limit(24)
            ).all()
        )
        for j in recent_jobs:
            st_u = (j.status or "").upper()
            total = int(j.total_items or 0)
            done = int(j.success_items or 0) + int(j.failed_items or 0) + int(j.skipped_items or 0) + int(j.interrupted_items or 0)
            pct = int(j.progress or 0) if total > 0 else None
            if total > 0 and (pct is None or pct == 0) and done > 0:
                pct = min(100, int(round((done / total) * 100)))
            job_payload = {
                "id": j.id,
                "kind": "batch_job",
                "title": (j.name or "").strip() or f"批量核验批次 {j.id}",
                "status": st_u,
                "statusLabel": _BATCH_STATUS_LABELS.get(st_u, st_u),
                "stage": _derive_batch_stage(j),
                "trigger": j.trigger,
                "totalItems": total,
                "successItems": int(j.success_items or 0),
                "failedItems": int(j.failed_items or 0),
                "skippedItems": int(j.skipped_items or 0),
                "runningItems": int(j.running_items or 0),
                "pendingItems": int(j.pending_items or 0),
                "interruptedItems": int(j.interrupted_items or 0),
                "diffCount": int(j.diff_count or 0),
                "progress": pct,
                "createdAt": _iso_utc(j.created_at),
                "startedAt": _iso_utc(j.started_at),
                "finishedAt": _iso_utc(j.finished_at),
                "updatedAt": _iso_utc(j.updated_at),
                "durationMs": _compute_authoritative_duration_ms(
                    status=st_u,
                    started_at=j.started_at,
                    created_at=j.created_at,
                    finished_at=j.finished_at,
                    stored_duration_ms=j.duration_ms,
                ),
                "errorSummary": (j.error_summary or "").strip()[:180],
                "targetPath": "/tasks/batch",
            }
            if st_u in _RUNNING_BATCH_STATUSES:
                active_batch_items.append(job_payload)
            else:
                if len(recent_batch_items) < 8:
                    recent_batch_items.append(job_payload)
            if st_u in _ABNORMAL_BATCH_STATUSES and len(inbox_batch_items) < 12:
                inbox_batch_items.append(
                    {
                        "id": f"job:{j.id}",
                        "kind": "batch_job",
                        "entityId": j.id,
                        "title": job_payload["title"],
                        "subtitle": job_payload["errorSummary"]
                        or f"共 {total} 份 · 失败 {job_payload['failedItems']} · 中断 {job_payload['interruptedItems']}",
                        "urgency": "high",
                        "urgencyScore": 0 if st_u == "FAILED" else 1,
                        "status": st_u,
                        "statusLabel": _BATCH_STATUS_LABELS.get(st_u, st_u),
                        "occurredAt": _iso_utc(j.finished_at or j.updated_at or j.created_at),
                        "targetPath": "/tasks/batch",
                        "filterParams": {"jobId": j.id, "status": st_u},
                    }
                )
    except Exception as exc:  # noqa: BLE001
        logger.warning("home summary batch_jobs query failed: %s", type(exc).__name__)
        session.rollback()
        metrics_batch_ok = False

    # 3. Single compare tasks (PDF authoritative + non-delegated multi-format tasks; ZERO double counting)
    compare_running_count = 0
    compare_failed_count = 0
    active_compare_items: list[dict[str, Any]] = []
    recent_workspace_items: list[dict[str, Any]] = []
    inbox_compare_items: list[dict[str, Any]] = []
    metrics_compare_ok = True

    try:
        pdf_counts = session.execute(
            select(func.upper(PdfCompareTaskRow.status), func.count(PdfCompareTaskRow.id)).group_by(
                func.upper(PdfCompareTaskRow.status)
            )
        ).all()
        for st_val, cnt in pdf_counts:
            st_u = str(st_val or "").upper()
            n = int(cnt or 0)
            if st_u in _RUNNING_COMPARE_STATUSES:
                compare_running_count += n
            elif st_u in _FAILED_COMPARE_STATUSES:
                compare_failed_count += n

        cmp_counts = session.execute(
            select(func.upper(CompareTaskRow.status), func.count(CompareTaskRow.id))
            .where(CompareTaskRow.source_table == "compare_tasks")
            .group_by(func.upper(CompareTaskRow.status))
        ).all()
        for st_val, cnt in cmp_counts:
            st_u = str(st_val or "").upper()
            n = int(cnt or 0)
            if st_u in _RUNNING_COMPARE_STATUSES:
                compare_running_count += n
            elif st_u in _FAILED_COMPARE_STATUSES:
                compare_failed_count += n

        recent_pdf_tasks = session.execute(
            select(
                PdfCompareTaskRow.id,
                PdfCompareTaskRow.created_at,
                PdfCompareTaskRow.updated_at,
                PdfCompareTaskRow.finished_at,
                PdfCompareTaskRow.status,
                PdfCompareTaskRow.verdict,
                PdfCompareTaskRow.old_file_name,
                PdfCompareTaskRow.new_file_name,
                PdfCompareTaskRow.error_message,
            )
            .order_by(PdfCompareTaskRow.created_at.desc())
            .limit(12)
        ).all()

        recent_mf_tasks = session.execute(
            select(
                CompareTaskRow.id,
                CompareTaskRow.format_family,
                CompareTaskRow.created_at,
                CompareTaskRow.updated_at,
                CompareTaskRow.finished_at,
                CompareTaskRow.status,
                CompareTaskRow.verdict,
                CompareTaskRow.baseline_file_name,
                CompareTaskRow.target_file_name,
                CompareTaskRow.error_message,
            )
            .where(CompareTaskRow.source_table == "compare_tasks")
            .order_by(CompareTaskRow.created_at.desc())
            .limit(12)
        ).all()

        combined_tasks: list[dict[str, Any]] = []
        for t in recent_pdf_tasks:
            st_u = (t.status or "").upper()
            combined_tasks.append(
                {
                    "id": t.id,
                    "kind": "compare_task",
                    "formatFamily": "pdf",
                    "formatLabel": "PDF",
                    "baselineName": t.old_file_name or "基准文档",
                    "targetName": t.new_file_name or "目标文档",
                    "title": f"{t.old_file_name or '基准文档'} × {t.new_file_name or '目标文档'}",
                    "status": st_u,
                    "statusLabel": _BATCH_STATUS_LABELS.get(st_u, "已完成" if st_u == "SUCCEEDED" else st_u),
                    "verdict": t.verdict or "",
                    "verdictLabel": _VERDICT_LABELS.get(t.verdict or "", t.verdict or ""),
                    "createdAt": _iso_utc(t.created_at),
                    "startedAt": _iso_utc(t.created_at),
                    "finishedAt": _iso_utc(t.finished_at),
                    "updatedAt": _iso_utc(t.updated_at),
                    "durationMs": _compute_authoritative_duration_ms(
                        status=st_u,
                        started_at=t.created_at,
                        created_at=t.created_at,
                        finished_at=t.finished_at,
                        stored_duration_ms=None,
                    ),
                    "errorSummary": (t.error_message or "").strip()[:160],
                    "targetPath": "/compare/pdf",
                }
            )
        for t in recent_mf_tasks:
            st_u = (t.status or "").upper()
            fmt = (t.format_family or "text").strip().lower()
            combined_tasks.append(
                {
                    "id": t.id,
                    "kind": "compare_task",
                    "formatFamily": fmt,
                    "formatLabel": _FORMAT_LABELS.get(fmt, fmt),
                    "baselineName": t.baseline_file_name or "基准文件",
                    "targetName": t.target_file_name or "目标文件",
                    "title": f"{t.baseline_file_name or '基准文件'} × {t.target_file_name or '目标文件'}",
                    "status": st_u,
                    "statusLabel": _BATCH_STATUS_LABELS.get(st_u, "已完成" if st_u == "SUCCEEDED" else st_u),
                    "verdict": t.verdict or "",
                    "verdictLabel": _VERDICT_LABELS.get(t.verdict or "", t.verdict or ""),
                    "createdAt": _iso_utc(t.created_at),
                    "startedAt": _iso_utc(t.created_at),
                    "finishedAt": _iso_utc(t.finished_at),
                    "updatedAt": _iso_utc(t.updated_at),
                    "durationMs": _compute_authoritative_duration_ms(
                        status=st_u,
                        started_at=t.created_at,
                        created_at=t.created_at,
                        finished_at=t.finished_at,
                        stored_duration_ms=None,
                    ),
                    "errorSummary": (t.error_message or "").strip()[:160],
                    "targetPath": _format_route_for_family(fmt),
                }
            )

        combined_tasks.sort(key=lambda item: item.get("createdAt") or "", reverse=True)
        for item in combined_tasks:
            st_u = item["status"]
            if st_u in _RUNNING_COMPARE_STATUSES:
                active_compare_items.append(item)
            elif st_u in _FAILED_COMPARE_STATUSES and len(inbox_compare_items) < 8:
                inbox_compare_items.append(
                    {
                        "id": f"task:{item['id']}",
                        "kind": "compare_task",
                        "entityId": item["id"],
                        "title": item["title"],
                        "subtitle": item["errorSummary"] or f"{item['formatLabel']} 对比执行异常",
                        "urgency": "high",
                        "urgencyScore": 1,
                        "status": st_u,
                        "statusLabel": item["statusLabel"],
                        "occurredAt": item["finishedAt"] or item["updatedAt"] or item["createdAt"],
                        "targetPath": item["targetPath"],
                        "filterParams": {"taskId": item["id"], "formatFamily": item["formatFamily"]},
                    }
                )
        recent_workspace_items = combined_tasks[:8]
    except Exception as exc:  # noqa: BLE001
        logger.warning("home summary compare tasks query failed: %s", type(exc).__name__)
        session.rollback()
        metrics_compare_ok = False

    # Optional auditor summary (NEVER leaked to viewer/reviewer)
    audit_summary: dict[str, Any] | None = None
    if can_view_audit:
        try:
            today_audit_count = int(
                session.scalar(
                    select(func.count(AuditLogRow.id)).where(
                        AuditLogRow.created_at >= today_start_utc,
                        AuditLogRow.created_at < today_end_utc,
                    )
                )
                or 0
            )
            audit_summary = {"todayCount": today_audit_count}
            section_status["audit"] = {"status": "ok", "updatedAt": now_iso}
        except Exception as exc:  # noqa: BLE001
            logger.warning("home summary audit count failed: %s", type(exc).__name__)
            session.rollback()
            section_status["audit"] = {"status": "unavailable", "updatedAt": now_iso, "message": "审计计数暂时不可用"}
    else:
        section_status["audit"] = {"status": "forbidden", "updatedAt": now_iso}

    # Combine Action Inbox strictly sorted by urgencyScore ASC, occurredAt DESC
    all_inbox = inbox_batch_items + inbox_records + inbox_compare_items
    all_inbox.sort(key=lambda item: (item["urgencyScore"], -(datetime.fromisoformat((item["occurredAt"] or "1970-01-01T00:00:00Z").replace("Z", "+00:00")).timestamp())))

    total_abnormal = batch_failed_count + batch_interrupted_count + compare_failed_count
    total_pending_actions = ver_pending_review_dedup + batch_failed_count + batch_interrupted_count + compare_failed_count
    total_running = batch_running_count + compare_running_count

    metrics = {
        "pendingActions": {
            "value": total_pending_actions if (metrics_ver_ok and metrics_batch_ok and metrics_compare_ok) else None,
            "available": metrics_ver_ok and metrics_batch_ok and metrics_compare_ok,
            "breakdown": {
                "reviewRecords": ver_pending_review_dedup if metrics_ver_ok else None,
                "failRecords": ver_fail_dedup if metrics_ver_ok else None,
                "reviewRequiredRecords": ver_review_req_dedup if metrics_ver_ok else None,
                "pendingRetestRecords": ver_pending_retest_dedup if metrics_ver_ok else None,
                "incompleteRecords": ver_incomplete_dedup if metrics_ver_ok else None,
                "abnormalBatchJobs": (batch_failed_count + batch_interrupted_count) if metrics_batch_ok else None,
                "failedCompareTasks": compare_failed_count if metrics_compare_ok else None,
            },
            "definition": "去重后未通过核验记录、失败/中断批量作业与失败/超时单次对比任务之和（与待处理事项收件箱口径一致）",
            "targetPath": "/verification-records",
        },
        "runningTasks": {
            "value": total_running if (metrics_batch_ok and metrics_compare_ok) else None,
            "available": metrics_batch_ok and metrics_compare_ok,
            "breakdown": {
                "batchJobs": batch_running_count if metrics_batch_ok else None,
                "compareTasks": compare_running_count if metrics_compare_ok else None,
            },
            "definition": "当前执行中或排队中的批量作业与单次对比任务（已对 PDF 委托任务去重）",
            "targetPath": "/tasks/batch",
        },
        "completedToday": {
            "value": ver_total_today_dedup if metrics_ver_ok else None,
            "available": metrics_ver_ok,
            "breakdown": {
                "dedupDocumentsToday": ver_total_today_dedup if metrics_ver_ok else None,
                "passDocumentsToday": ver_pass_today if metrics_ver_ok else None,
                "rawExecutionsToday": ver_raw_today if metrics_ver_ok else None,
                "batchJobsCompletedToday": batch_completed_today if metrics_batch_ok else None,
            },
            "definition": "北京时间今日内（[00:00, 24:00)）归档核验记录按文档去重计数",
            "targetPath": "/verification-records",
        },
        "exceptionsAndFailures": {
            "value": total_abnormal if (metrics_batch_ok and metrics_compare_ok) else None,
            "available": metrics_batch_ok and metrics_compare_ok,
            "breakdown": {
                "failedBatchJobs": batch_failed_count if metrics_batch_ok else None,
                "interruptedBatchJobs": batch_interrupted_count if metrics_batch_ok else None,
                "failedCompareTasks": compare_failed_count if metrics_compare_ok else None,
                "failedBatchJobsToday": batch_failed_today if metrics_batch_ok else None,
            },
            "definition": "处于失败/中断状态的批量作业与执行失败/超时的单次对比任务",
            "targetPath": "/tasks/batch",
        },
    }
    if audit_summary is not None:
        metrics["auditActivityToday"] = audit_summary["todayCount"]

    section_status["metrics"] = {
        "status": "ok" if (metrics_ver_ok and metrics_batch_ok and metrics_compare_ok) else "degraded",
        "updatedAt": now_iso,
    }
    section_status["actionInbox"] = {
        "status": "ok" if (metrics_ver_ok and metrics_batch_ok and metrics_compare_ok) else "degraded",
        "updatedAt": now_iso,
    }
    section_status["activeOperations"] = {
        "status": "ok" if (metrics_batch_ok and metrics_compare_ok) else "degraded",
        "updatedAt": now_iso,
    }
    section_status["recentWorkspace"] = {
        "status": "ok" if metrics_compare_ok else "unavailable",
        "updatedAt": now_iso,
    }

    action_inbox = {
        "items": all_inbox[:20],
        "totalCount": len(all_inbox),
        "countsByKind": {
            "batch_job": len(inbox_batch_items),
            "verification_record": len(inbox_records),
            "compare_task": len(inbox_compare_items),
        },
    }

    active_operations = {
        "runningBatchJobs": active_batch_items,
        "runningCompareTasks": active_compare_items,
        "recentBatchJobs": recent_batch_items,
        "hasActiveTasks": total_running > 0,
    }

    recent_workspace = {
        "items": recent_workspace_items,
    }

    return metrics, action_inbox, active_operations, recent_workspace, section_status


def _build_scheduled_operations(
    session: Session,
    *,
    settings: Settings,
    scheduler_state: dict[str, Any],
    now_utc: datetime,
) -> tuple[dict[str, Any], dict[str, Any]]:
    now_iso = _iso_utc(now_utc) or ""
    try:
        wb = public_workbench_settings(ensure_settings(session, settings))
        schedule_enabled = bool(wb.get("scheduleEnabled", False))
        schedule_time = str(wb.get("scheduleTime") or DEFAULT_SCHEDULE_TIME)
        interval_minutes = int(wb.get("scheduleIntervalMinutes") or MAX_INTERVAL_MINUTES)
        summary_text = format_schedule_summary(schedule_time, interval_minutes)

        next_iso = scheduler_state.get("nextScheduledAt")
        if not next_iso and schedule_enabled:
            next_dt = compute_next_schedule_run(
                now_utc.astimezone(_CST),
                schedule_time=schedule_time,
                interval_minutes=interval_minutes,
            )
            if next_dt is not None:
                next_iso = _iso_utc(next_dt)

        return (
            {
                "scheduleEnabled": schedule_enabled,
                "schedulerRunning": bool(scheduler_state.get("schedulerRunning", False)),
                "scheduleTime": schedule_time,
                "scheduleIntervalMinutes": interval_minutes,
                "summary": summary_text,
                "nextScheduledAt": next_iso,
                "lastScheduledAt": scheduler_state.get("lastScheduledAt"),
                "lastFailureCode": scheduler_state.get("lastFailureCode"),
            },
            {"status": "ok", "updatedAt": now_iso},
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("home summary scheduled operations failed: %s", type(exc).__name__)
        session.rollback()
        return (
            {
                "scheduleEnabled": False,
                "schedulerRunning": False,
                "summary": "调度状态暂时不可用",
                "nextScheduledAt": None,
                "lastScheduledAt": None,
                "lastFailureCode": None,
            },
            {"status": "unavailable", "updatedAt": now_iso, "message": "调度状态暂时不可用"},
        )


def _build_service_health(
    session: Session,
    *,
    settings: Settings,
    scheduler_state: dict[str, Any],
    scheduled_ops: dict[str, Any],
    can_view_details: bool,
    now_utc: datetime,
    bypass_cache: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Pure lightweight cached/env/SELECT-1 health check (ZERO OCR/PDF/S3/Oracle/AI network probes).

    Uses a 15s shared cache for strictly public-safe raw signals (DB ok/dialect, engine count,
    config booleans, AI circuit breaker), then applies role-scoped display redaction outside the cache.
    """
    global _SHARED_HEALTH_CACHE
    now_iso = _iso_utc(now_utc) or ""
    now_mono = time.monotonic()
    raw: dict[str, Any] | None = None

    if not bypass_cache:
        with _HOME_CACHE_LOCK:
            if _SHARED_HEALTH_CACHE is not None and (now_mono - _SHARED_HEALTH_CACHE[0]) < _SHARED_HEALTH_TTL_SECONDS:
                raw = _SHARED_HEALTH_CACHE[1]
                _CACHE_STATS["sharedHealthHits"] += 1

    if raw is None:
        with _HOME_CACHE_LOCK:
            _CACHE_STATS["sharedHealthMisses"] += 1
        db_ok = False
        dialect_name = ""
        try:
            session.execute(text("SELECT 1"))
            db_ok = True
            bind = session.get_bind()
            if bind is not None:
                dialect_name = str(bind.dialect.name or "")
        except Exception as exc:  # noqa: BLE001
            logger.warning("home health SELECT 1 failed: %s", type(exc).__name__)
            try:
                session.rollback()
            except Exception:  # noqa: BLE001
                pass

        engine_count = 0
        try:
            engine_count = len(get_default_engine_registry().list_capabilities())
        except Exception:  # noqa: BLE001
            engine_count = 0

        s3_ready = len(s3_config_gaps(settings)) == 0
        oracle_ready = len(oracle_config_gaps(settings)) == 0
        vendor_dir_configured = bool((getattr(settings, "vendor_pdf_dir", "") or "").strip())

        try:
            vh = vision_health()
            ai_configured = bool(vh.get("modelPlatformConfigured") or vh.get("configured"))
            ai_circuit_open = bool(vh.get("circuitOpen"))
            ai_circuit_rem = int(round(float(vh.get("circuitRemainingSeconds") or 0)))
            ai_error = False
        except Exception:  # noqa: BLE001
            ai_configured = False
            ai_circuit_open = False
            ai_circuit_rem = 0
            ai_error = True

        raw = {
            "dbOk": db_ok,
            "dialectName": dialect_name,
            "engineCount": engine_count,
            "s3Ready": s3_ready,
            "oracleReady": oracle_ready,
            "vendorDirConfigured": vendor_dir_configured,
            "aiConfigured": ai_configured,
            "aiCircuitOpen": ai_circuit_open,
            "aiCircuitRem": ai_circuit_rem,
            "aiError": ai_error,
            "checkedAt": now_iso,
        }
        with _HOME_CACHE_LOCK:
            _SHARED_HEALTH_CACHE = (now_mono, raw)

    db_ok = bool(raw["dbOk"])
    dialect_name = str(raw["dialectName"] or "")
    engine_count = int(raw["engineCount"] or 0)
    s3_ready = bool(raw["s3Ready"])
    oracle_ready = bool(raw["oracleReady"])
    vendor_dir_configured = bool(raw["vendorDirConfigured"])
    checked_at = str(raw["checkedAt"] or now_iso)
    services: list[dict[str, Any]] = []

    services.append(
        {
            "id": "compare_engine",
            "label": "对比与核验引擎",
            "status": "healthy" if (db_ok and engine_count > 0) else ("degraded" if engine_count > 0 else "error"),
            "statusLabel": "运行正常" if (db_ok and engine_count > 0) else ("局部异常" if engine_count > 0 else "异常"),
            "optional": False,
            "summary": f"已注册 {engine_count} 个对比引擎" + (f" · 数据库 {dialect_name}" if (can_view_details and dialect_name) else ""),
            "checkedAt": checked_at,
        }
    )

    if s3_ready and (oracle_ready or vendor_dir_configured):
        ds_status, ds_label = "healthy", "已配置"
    elif s3_ready or oracle_ready or vendor_dir_configured:
        ds_status, ds_label = "degraded", "部分配置"
    else:
        ds_status, ds_label = "unconfigured", "未配置"

    ds_parts = [
        f"青云对象存储{'已配置' if s3_ready else '未配置'}",
        f"Oracle{'已配置' if oracle_ready else '未配置'}",
    ]
    if vendor_dir_configured:
        ds_parts.append("本地基准源已配置")

    services.append(
        {
            "id": "datasources",
            "label": "业务数据源",
            "status": ds_status,
            "statusLabel": ds_label,
            "optional": True,
            "summary": " · ".join(ds_parts),
            "checkedAt": checked_at,
        }
    )

    if raw["aiError"]:
        ai_status, ai_label, ai_summary = "unknown", "未知", "暂无法读取 AI 辅助配置状态"
    elif not raw["aiConfigured"]:
        ai_status, ai_label, ai_summary = "unconfigured", "未配置", "未配置 AI 基座，确定性核验正常可用"
    elif raw["aiCircuitOpen"]:
        ai_status, ai_label, ai_summary = "degraded", "冷却熔断", f"AI 辅助暂处冷却（剩余约 {int(raw['aiCircuitRem'])}s），确定性核验不受影响"
    else:
        ai_status, ai_label, ai_summary = "healthy", "已就绪", "AI 辅助终验通道已配置（只读辅助）"

    services.append(
        {
            "id": "ai_assist",
            "label": "AI 辅助服务",
            "status": ai_status,
            "statusLabel": ai_label,
            "optional": True,
            "summary": ai_summary,
            "checkedAt": checked_at,
        }
    )

    # 4. Scheduler service
    sched_enabled = bool(scheduled_ops.get("scheduleEnabled", False))
    sched_running = bool(scheduler_state.get("schedulerRunning", False))
    sched_fail = scheduler_state.get("lastFailureCode")
    if sched_fail:
        sch_status, sch_label, sch_summary = "degraded", "存在异常", f"最近调度异常（{sched_fail if can_view_details else '请联系管理员查看诊断'}）"
    elif not sched_enabled:
        sch_status, sch_label, sch_summary = "paused", "已暂停", "定时自动跑批未开启"
    elif sched_running:
        sch_status, sch_label, sch_summary = "healthy", "运行正常", scheduled_ops.get("summary") or "定时调度运行中"
    else:
        sch_status, sch_label, sch_summary = "unknown", "待就绪", "调度计划已启用，等待调度器激活"

    services.append(
        {
            "id": "scheduler",
            "label": "定时调度服务",
            "status": sch_status,
            "statusLabel": sch_label,
            "optional": True,
            "summary": sch_summary,
            "checkedAt": now_iso,
        }
    )

    core_ok = db_ok and engine_count > 0
    any_optional_degraded = any(
        s["status"] in {"error", "degraded"} and s["optional"] for s in services
    )
    if not core_ok:
        overall_status, overall_label = "error", "核心异常"
    elif any_optional_degraded:
        overall_status, overall_label = "degraded", "部分降级"
    else:
        overall_status, overall_label = "healthy", "系统正常"

    return (
        {
            "overallStatus": overall_status,
            "overallLabel": overall_label,
            "services": services,
            "checkedAt": checked_at,
        },
        {"status": "ok" if db_ok else "degraded", "updatedAt": checked_at},
    )


def build_home_summary(
    session: Session,
    *,
    settings: Settings,
    scheduler_state: dict[str, Any],
    principal: dict[str, Any] | None,
    bypass_cache: bool = False,
) -> dict[str, Any]:
    """Assemble the complete, permission-aware Home summary payload with single-flight protection."""
    key = _cache_key(principal)
    now_mono = time.monotonic()

    wait_event: threading.Event | None = None
    is_leader = False

    if not bypass_cache:
        with _HOME_CACHE_LOCK:
            cached = _HOME_CACHE.get(key)
            if cached is not None and (now_mono - cached[0]) < _HOME_CACHE_TTL_SECONDS:
                _CACHE_STATS["hits"] += 1
                return cached[1]
            existing_evt = _INFLIGHT_EVENTS.get(key)
            if existing_evt is not None:
                wait_event = existing_evt
            else:
                evt = threading.Event()
                _INFLIGHT_EVENTS[key] = evt
                is_leader = True
                _CACHE_STATS["misses"] += 1

        if wait_event is not None:
            wait_event.wait(timeout=3.0)
            with _HOME_CACHE_LOCK:
                cached = _HOME_CACHE.get(key)
                if cached is not None and (time.monotonic() - cached[0]) < _HOME_CACHE_TTL_SECONDS:
                    _CACHE_STATS["coalesced"] += 1
                    return cached[1]
    else:
        with _HOME_CACHE_LOCK:
            _CACHE_STATS["misses"] += 1

    try:
        now_utc = datetime.now(timezone.utc)
        today_cst, today_start_utc, today_end_utc = _beijing_today_window(now_utc)
        caps = _principal_capabilities(principal)

        metrics, action_inbox, active_operations, recent_workspace, section_status = (
            _summarize_metrics_and_inbox(
                session,
                today_start_utc=today_start_utc,
                today_end_utc=today_end_utc,
                can_view_audit=bool(caps["canViewAudit"]),
                now_utc=now_utc,
            )
        )

        scheduled_ops, sched_status = _build_scheduled_operations(
            session,
            settings=settings,
            scheduler_state=scheduler_state,
            now_utc=now_utc,
        )
        section_status["scheduledOperations"] = sched_status

        service_health, health_status = _build_service_health(
            session,
            settings=settings,
            scheduler_state=scheduler_state,
            scheduled_ops=scheduled_ops,
            can_view_details=bool(caps["canViewSystemDetails"]),
            now_utc=now_utc,
            bypass_cache=bypass_cache,
        )
        section_status["serviceHealth"] = health_status

        payload: dict[str, Any] = {
            "schemaVersion": "1.0",
            "generatedAt": _iso_utc(now_utc),
            "timezone": "Asia/Shanghai",
            "businessDate": today_cst,
            "cacheTtlSeconds": int(_HOME_CACHE_TTL_SECONDS),
            "capabilities": caps,
            "metrics": metrics,
            "actionInbox": action_inbox,
            "activeOperations": active_operations,
            "recentWorkspace": recent_workspace,
            "scheduledOperations": scheduled_ops,
            "serviceHealth": service_health,
            "sectionStatus": section_status,
        }

        store_mono = time.monotonic()
        with _HOME_CACHE_LOCK:
            # Evict expired entries first before capping capacity
            expired_keys = [
                k for k, (ts, _) in _HOME_CACHE.items() if (store_mono - ts) >= _HOME_CACHE_TTL_SECONDS
            ]
            for ek in expired_keys:
                _HOME_CACHE.pop(ek, None)
            if len(_HOME_CACHE) >= _HOME_CACHE_MAX_ENTRIES:
                oldest_key = min(_HOME_CACHE.items(), key=lambda item: item[1][0])[0]
                _HOME_CACHE.pop(oldest_key, None)
            _HOME_CACHE[key] = (store_mono, payload)

        return payload
    finally:
        if is_leader:
            with _HOME_CACHE_LOCK:
                evt = _INFLIGHT_EVENTS.pop(key, None)
                if evt is not None:
                    evt.set()

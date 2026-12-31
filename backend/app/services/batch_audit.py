from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.batch import BatchJobEventRow, BatchJobFindingRow, BatchJobItemRow, BatchJobRow

_LEGACY_STATUS = {
    "SUCCESS": "COMPLETED",
    "PARTIAL": "COMPLETED_WITH_ERRORS",
}
_BLOCKERS = {"ContNo", "AppntName", "AppntIDNo", "InsuredName", "InsuredIDNo", "Amnt"}
_OPEN_STATUSES = {"PENDING", "RUNNING", "CANCELLING"}

JOB_STATUSES = {
    "PENDING",
    "RUNNING",
    "COMPLETED",
    "COMPLETED_WITH_ERRORS",
    "FAILED",
    "CANCELLING",
    "CANCELLED",
    "INTERRUPTED",
}
ITEM_STATUSES = {
    "PENDING",
    "RUNNING",
    "SUCCESS",
    "FAILED",
    "SKIPPED",
    "INTERRUPTED",
}
JOB_TRANSITIONS: dict[str, set[str]] = {
    "PENDING": {
        "PENDING",
        "RUNNING",
        "CANCELLING",
        "CANCELLED",
        "FAILED",
        "INTERRUPTED",
        "COMPLETED",
        "COMPLETED_WITH_ERRORS",
    },
    "RUNNING": {
        "RUNNING",
        "COMPLETED",
        "COMPLETED_WITH_ERRORS",
        "FAILED",
        "CANCELLING",
        "CANCELLED",
        "INTERRUPTED",
    },
    "CANCELLING": {"CANCELLING", "CANCELLED", "INTERRUPTED"},
    "COMPLETED": {"COMPLETED"},
    "COMPLETED_WITH_ERRORS": {"COMPLETED_WITH_ERRORS", "RUNNING"},
    "FAILED": {"FAILED", "RUNNING"},
    "CANCELLED": {"CANCELLED"},
    "INTERRUPTED": {
        "INTERRUPTED",
        "RUNNING",
        "COMPLETED",
        "COMPLETED_WITH_ERRORS",
        "CANCELLED",
        "FAILED",
    },
}
ITEM_TRANSITIONS: dict[str, set[str]] = {
    "PENDING": {"PENDING", "RUNNING", "SKIPPED", "FAILED", "INTERRUPTED"},
    "RUNNING": {"RUNNING", "SUCCESS", "FAILED", "INTERRUPTED", "SKIPPED"},
    "SUCCESS": {"SUCCESS"},
    "FAILED": {"FAILED", "PENDING", "SKIPPED"},
    "SKIPPED": {"SKIPPED", "PENDING", "FAILED"},
    "INTERRUPTED": {"INTERRUPTED", "PENDING", "SKIPPED", "FAILED"},
}

_SECTION_MAP = {
    "table_data": "保单表格数据",
    "graphic": "印章与图形视觉",
    "qr": "二维码与条码",
    "page_structure": "页面结构与页序",
    "layout": "版式与字体格式",
    "technical": "版式与字体格式",
    "numeric": "正文条款与数值",
    "business_content": "正文条款与数值",
    "text": "正文条款与数值",
    "pdf_object": "PDF 对象与电子签章",
    "acroform": "PDF 对象与电子签章",
    "signature": "PDF 对象与电子签章",
    "integrity": "PDF 对象与电子签章",
    "undetermined": "待确认页面",
}
_MAX_COMPARE_FINDINGS_PER_ITEM = 500


class InvalidStateTransitionError(ValueError):
    """Raised when a job or item status transition violates the lifecycle state machine."""


def public_status(status: str) -> str:
    return _LEGACY_STATUS.get(status or "", status or "")


def stored_statuses(status: str | None) -> list[str] | None:
    if not status:
        return None
    wanted = status.strip()
    aliases = [wanted]
    for old, new in _LEGACY_STATUS.items():
        if new == wanted and old not in aliases:
            aliases.append(old)
    return aliases


def transition_job_status(job: BatchJobRow, target_status: str) -> str:
    if target_status not in JOB_STATUSES:
        raise InvalidStateTransitionError(f"未知任务状态: {target_status}")
    current = public_status(job.status) or "PENDING"
    allowed = JOB_TRANSITIONS.get(current, set())
    if target_status not in allowed:
        raise InvalidStateTransitionError(f"非法任务状态迁移: {current} -> {target_status}")
    job.status = target_status
    return target_status


def transition_item_status(item: BatchJobItemRow, target_status: str) -> str:
    if target_status not in ITEM_STATUSES:
        raise InvalidStateTransitionError(f"未知合同状态: {target_status}")
    current = (item.status or "PENDING").strip()
    allowed = ITEM_TRANSITIONS.get(current, set())
    if target_status not in allowed:
        raise InvalidStateTransitionError(f"非法合同状态迁移: {current} -> {target_status}")
    item.status = target_status
    return target_status


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _new_id(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(4)}"


def add_event(
    session: Session,
    job_id: str,
    stage: str,
    message: str,
    *,
    item_id: str | None = None,
    level: str = "info",
    detail: str = "",
) -> BatchJobEventRow:
    row = BatchJobEventRow(
        id=_new_id("EV"),
        job_id=job_id,
        item_id=item_id,
        at=_now(),
        level=level,
        stage=stage,
        message=message[:500],
        detail=(detail or "")[:8000],
    )
    session.add(row)
    return row


def _map_compare_diff_type(raw_type: str, kind: str, old_text: str, new_text: str) -> str:
    if kind in {"insert", "added", "added_qr"} or (not old_text.strip() and new_text.strip()):
        return "added"
    if kind in {"delete", "missing", "missing_qr"} or (old_text.strip() and not new_text.strip()):
        return "deleted"
    if raw_type in {"layout", "technical"}:
        return "format"
    if raw_type == "page_structure":
        return "structure"
    return "modified"


_CONTENT_DIFF_TYPES = frozenset({"text", "business_content", "numeric", "table_data", "qr"})


def _map_compare_severity(raw_type: str, risk: str) -> str:
    norm_type = (raw_type or "").strip().lower()
    norm_risk = (risk or "").strip().lower()
    if norm_risk == "high":
        if norm_type in {
            "text",
            "numeric",
            "business_content",
            "table_data",
            "qr",
            "page_structure",
            "pdf_object",
            "graphic",
        }:
            return "blocker"
        return "major"
    # 内容不同一定算是严重差异（即使引擎风险分级为 medium/low）
    if norm_type in _CONTENT_DIFF_TYPES:
        return "major"
    if norm_risk == "medium":
        return "major"
    return "minor"


def _compare_diff_label(diff: dict[str, Any], section: str) -> str:
    evidence = diff.get("evidence") if isinstance(diff.get("evidence"), dict) else {}
    year = evidence.get("year")
    column = evidence.get("column")
    kind = str(evidence.get("kind") or "")
    old_page = diff.get("oldPage")
    new_page = diff.get("newPage")
    if year and column:
        return f"表格差异（第{year}年 · {column}）"[:120]
    if year:
        return f"表格差异（第{year}年）"[:120]
    if kind == "digital_signature":
        return f"数字签章异常（旧P.{old_page or '-'} / 新P.{new_page or '-'}）"
    if kind == "attachment":
        return "嵌入附件差异（文档级）"
    if kind == "acroform_field":
        return f"交互表单域差异（旧P.{old_page or '-'} / 新P.{new_page or '-'}）"
    if kind == "hyperlink":
        return f"超链接差异（旧P.{old_page or '-'} / 新P.{new_page or '-'}）"
    if kind == "ocg_layer":
        return "可选图层（OCG）差异（文档级）"
    if kind == "font_encoding_cmap":
        return f"字体编码 CMap 损坏（旧P.{old_page or '-'} / 新P.{new_page or '-'}）"
    if kind == "page_geometry":
        return f"页面几何盒子异动（旧P.{old_page or '-'} / 新P.{new_page or '-'}）"
    if kind == "page_count_shortage":
        old_cnt = evidence.get("oldPageCount")
        new_cnt = evidence.get("newPageCount")
        miss_cnt = evidence.get("missingCount")
        return f"严重缺页（基准 {old_cnt} 页 / 目标 {new_cnt} 页，缺 {miss_cnt} 页）"
    if kind == "missing":
        return f"缺失页面（旧P.{old_page or '-'}）"
    if kind == "added":
        return f"新增页面（新P.{new_page or '-'}）"
    if kind == "reordered":
        return "页面顺序变化"
    if kind == "font":
        return f"字体/字号变化（旧P.{old_page or '-'} / 新P.{new_page or '-'}）"
    if kind in {"position", "visual_shift"}:
        return f"版式位移（旧P.{old_page or '-'} / 新P.{new_page or '-'}）"
    if kind == "visual_content":
        return f"视觉内容差异（旧P.{old_page or '-'} / 新P.{new_page or '-'}）"
    if kind in {"missing_qr", "added_qr"}:
        return f"二维码差异（旧P.{old_page or '-'} / 新P.{new_page or '-'}）"
    return f"{section}差异（旧P.{old_page or '-'} / 新P.{new_page or '-'}）"[:120]


def _compare_diff_basis(diff: dict[str, Any]) -> str:
    evidence = diff.get("evidence") if isinstance(diff.get("evidence"), dict) else {}
    parts = [
        f"引擎方法：{diff.get('method') or 'pdf-compare'}",
        f"置信度：{diff.get('confidence') if diff.get('confidence') is not None else '—'}",
    ]
    if evidence.get("kind"):
        parts.append(f"判定类型：{evidence['kind']}")
    if evidence.get("note"):
        parts.append(str(evidence["note"]))
    elif evidence.get("reason"):
        parts.append(str(evidence["reason"]))
    return "；".join(parts)[:2000]


def findings_from_checks(
    checks: list[dict[str, Any]] | None,
    compare_diffs: list[dict[str, Any]] | None = None,
    *,
    strict_mode: bool = False,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for check in checks or []:
        if not isinstance(check, dict):
            continue
        status = str(check.get("status") or "")
        if status in {"MATCH", "OLD_MATCH_XML_ONLY", "NEW_MATCH_XML_ONLY", "XML_ONLY"}:
            continue
        new_value = str(check.get("newPdfValue") or "")
        old_value = str(check.get("oldPdfValue") or "")
        if "FORMAT" in status:
            diff_type = "format"
        elif not new_value.strip() and old_value.strip():
            diff_type = "missing"
        elif not old_value.strip() and new_value.strip():
            diff_type = "added"
        else:
            diff_type = "modified"
        field_key = str(check.get("fieldKey") or "")
        exempted = bool(check.get("exempted"))
        severity = "blocker" if field_key in _BLOCKERS else "major"
        exempt_name = str(check.get("exemptRuleName") or "白名单")
        exempt_reason = str(check.get("exemptReason") or "")
        rows.append(
            {
                "compareDiffId": "",
                "fieldKey": field_key,
                "fieldLabel": str(check.get("fieldLabel") or field_key),
                "section": "核心保单字段",
                "oldValue": old_value,
                "newValue": new_value,
                "xmlValue": str(check.get("xmlValue") or ""),
                "diffType": diff_type,
                "severity": severity,
                "oldPage": check.get("oldPage") or check.get("page"),
                "newPage": check.get("newPage") or check.get("page"),
                "positionJson": {
                    "source": "core_field_check",
                    "fieldKey": field_key,
                    "status": status,
                    "exempted": exempted,
                    "exemptRuleId": check.get("exemptRuleId"),
                    "exemptRuleName": check.get("exemptRuleName"),
                    "exemptReason": check.get("exemptReason"),
                    "evidenceOldPath": check.get("evidenceOldPath"),
                    "evidenceNewPath": check.get("evidenceNewPath"),
                },
                "isRuleException": not exempted,
                "needsReview": not exempted,
                "basis": (
                    f"[白名单豁免：{exempt_name}] {exempt_reason}"
                    if exempted
                    else str(check.get("note") or status)
                ),
                "status": "exempted" if exempted else "open",
            }
        )

    if compare_diffs:
        from app.services.ignore_rules import _diff_overlaps_check, is_blocking_check

        active_checks = [
            c for c in (checks or []) if isinstance(c, dict) and is_blocking_check(c)
        ]
        rank = {"high": 0, "medium": 1, "low": 2}
        ordered = sorted(
            (d for d in compare_diffs if isinstance(d, dict)),
            key=lambda d: (rank.get(str(d.get("risk") or "low"), 3), str(d.get("id") or "")),
        )
        from app.services.pdf_compare.engine import is_layout_shift_diff

        for diff in ordered[:_MAX_COMPARE_FINDINGS_PER_ITEM]:
            ev_peek = diff.get("evidence") if isinstance(diff.get("evidence"), dict) else {}
            diff_is_strict = strict_mode or bool(ev_peek.get("strictMode"))
            if not diff_is_strict and is_layout_shift_diff(diff):
                continue
            exempted = bool(diff.get("exempted"))
            if not exempted and active_checks and any(_diff_overlaps_check(diff, c) for c in active_checks):
                continue
            raw_type = str(diff.get("diffType") or "text")
            risk = str(diff.get("risk") or "low")
            evidence = ev_peek
            kind = str(evidence.get("kind") or "")
            old_text = str(diff.get("oldText") or "")
            new_text = str(diff.get("newText") or "")
            section = _SECTION_MAP.get(raw_type, "合同正文")
            diff_type = _map_compare_diff_type(raw_type, kind, old_text, new_text)
            severity = _map_compare_severity(raw_type, risk)
            if diff_is_strict and raw_type in {"layout", "technical"} and severity == "minor":
                severity = "blocker" if risk == "high" else "major"
            is_rule_exc = not exempted and (
                raw_type in {"text", "numeric", "business_content", "table_data", "qr", "page_structure", "pdf_object"}
                or (raw_type == "graphic" and risk == "high")
                or (diff_is_strict and raw_type in {"layout", "technical"})
            )
            basis_text = _compare_diff_basis(diff)
            if exempted:
                exempt_name = str(diff.get("exemptRuleName") or "白名单")
                exempt_reason = str(diff.get("exemptReason") or "")
                basis_text = f"[白名单豁免：{exempt_name}] {exempt_reason}；{basis_text}"[:2000]
            rows.append(
                {
                    "compareDiffId": str(diff.get("id") or ""),
                    "fieldKey": str(diff.get("id") or raw_type)[:64],
                    "fieldLabel": _compare_diff_label(diff, section),
                    "section": section,
                    "oldValue": old_text[:2000],
                    "newValue": new_text[:2000],
                    "xmlValue": "",
                    "diffType": diff_type,
                    "severity": severity,
                    "oldPage": diff.get("oldPage"),
                    "newPage": diff.get("newPage"),
                    "positionJson": {
                        "source": "pdf_compare_engine",
                        "engineDiffType": raw_type,
                        "risk": risk,
                        "method": diff.get("method"),
                        "confidence": diff.get("confidence"),
                        "oldBBox": diff.get("oldBBox"),
                        "newBBox": diff.get("newBBox"),
                        "evidence": evidence,
                        "exempted": exempted,
                        "exemptRuleId": diff.get("exemptRuleId"),
                        "exemptRuleName": diff.get("exemptRuleName"),
                        "exemptReason": diff.get("exemptReason"),
                        "evidenceOldPath": diff.get("evidenceOldPath"),
                        "evidenceNewPath": diff.get("evidenceNewPath"),
                    },
                    "isRuleException": is_rule_exc,
                    "needsReview": False if exempted else bool(diff.get("needsReview", True)),
                    "basis": basis_text,
                    "status": "exempted" if exempted else "open",
                }
            )
    return rows


def write_findings(
    session: Session,
    *,
    job_id: str,
    item_id: str,
    verification_record_id: str | None,
    checks: list[dict[str, Any]] | None,
    compare_diffs: list[dict[str, Any]] | None = None,
    strict_mode: bool = False,
) -> list[BatchJobFindingRow]:
    written: list[BatchJobFindingRow] = []
    for finding in findings_from_checks(checks, compare_diffs, strict_mode=strict_mode):
        row = BatchJobFindingRow(
            id=_new_id("FD"),
            job_id=job_id,
            item_id=item_id,
            verification_record_id=verification_record_id,
            compare_diff_id=finding["compareDiffId"],
            field_key=finding["fieldKey"],
            field_label=finding["fieldLabel"],
            section=finding["section"],
            old_value=finding["oldValue"],
            new_value=finding["newValue"],
            xml_value=finding["xmlValue"],
            diff_type=finding["diffType"],
            severity=finding["severity"],
            old_page=finding["oldPage"],
            new_page=finding["newPage"],
            position_json=finding["positionJson"],
            is_rule_exception=1 if finding["isRuleException"] else 0,
            needs_review=1 if finding["needsReview"] else 0,
            basis=finding["basis"],
            status=str(finding.get("status") or "open"),
        )
        session.add(row)
        written.append(row)
    return written


def apply_finding_counts(item: BatchJobItemRow, findings: list[BatchJobFindingRow]) -> None:
    active = [row for row in findings if (row.status or "open") != "exempted"]
    item.diff_count = len(active)
    item.blocker_count = sum(1 for row in active if row.severity == "blocker")
    item.major_count = sum(1 for row in active if row.severity == "major")
    item.minor_count = sum(1 for row in active if row.severity == "minor")
    item.issue_count = item.blocker_count + item.major_count
    if item.blocker_count:
        item.severity = "blocker"
    elif item.major_count:
        item.severity = "major"
    elif item.minor_count:
        item.severity = "minor"
    else:
        item.severity = "none"


def summarize_counts_only(job: BatchJobRow, items: list[BatchJobItemRow]) -> None:
    job.success_items = sum(1 for row in items if row.status == "SUCCESS")
    job.failed_items = sum(1 for row in items if row.status == "FAILED")
    job.skipped_items = sum(1 for row in items if row.status == "SKIPPED")
    job.interrupted_items = sum(1 for row in items if row.status == "INTERRUPTED")
    job.pending_items = sum(1 for row in items if row.status == "PENDING")
    job.running_items = sum(1 for row in items if row.status == "RUNNING")
    job.total_items = len(items)
    job.diff_count = sum(int(row.diff_count or 0) for row in items)
    job.issue_count = sum(int(row.issue_count or 0) for row in items)
    terminal = job.success_items + job.failed_items + job.skipped_items + job.interrupted_items
    job.progress = 100 if not items else int(terminal * 100 / len(items))
    if not job.error_summary:
        first_err = next(
            (row.error_message for row in items if row.status in {"FAILED", "INTERRUPTED"} and row.error_message),
            "",
        )
        if first_err:
            job.error_summary = first_err[:2000]


def refresh_job_counts(session: Session, job_id: str) -> BatchJobRow | None:
    job = session.get(BatchJobRow, job_id)
    if job is None:
        return None
    items = list(session.scalars(select(BatchJobItemRow).where(BatchJobItemRow.job_id == job_id)).all())
    summarize_counts_only(job, items)
    now = _now()
    job.updated_at = now
    if job.started_at is not None and job.finished_at is None:
        job.duration_ms = max(0, int((now - _as_utc(job.started_at)).total_seconds() * 1000))
    return job


def _touch_duration(job: BatchJobRow, now: datetime) -> None:
    job.finished_at = job.finished_at or now
    job.updated_at = now
    if job.started_at is not None:
        job.duration_ms = max(0, int((now - _as_utc(job.started_at)).total_seconds() * 1000))


def _seal_open_items(
    items: list[BatchJobItemRow],
    *,
    target_status: str,
    message: str,
    skip_reason: str = "",
) -> None:
    now = _now()
    for item in items:
        if item.status not in {"PENDING", "RUNNING"}:
            continue
        transition_item_status(item, target_status)
        if target_status == "SKIPPED":
            item.skip_reason = item.skip_reason or skip_reason or "CANCELLED"
        item.error_message = item.error_message or message
        item.finished_at = item.finished_at or now
        item.updated_at = now


def summarize_job(job: BatchJobRow, items: list[BatchJobItemRow]) -> None:
    """Close leftover contracts before publishing a terminal job status.

    Terminal status rules:
    - CANCELLING -> CANCELLED
    - All executed items failed/interrupted (success_items == 0 and failed/interrupted > 0) -> FAILED
    - Partial success (success_items > 0 and failed/interrupted > 0) -> COMPLETED_WITH_ERRORS
    - Queried policies > 0 but 0 compared (all skipped / unmatched) -> COMPLETED_WITH_ERRORS (never silent COMPLETED)
    - Otherwise -> COMPLETED (with executionSummary distinguishing genuine EMPTY_NO_POLICIES)
    """
    now = _now()
    current_pub = public_status(job.status)
    if current_pub in {"COMPLETED", "COMPLETED_WITH_ERRORS", "CANCELLED", "FAILED"}:
        summarize_counts_only(job, items)
        _touch_duration(job, now)
        return
    if current_pub == "CANCELLING":
        _seal_open_items(
            items,
            target_status="SKIPPED",
            message="任务已取消，该合同未完成",
            skip_reason="CANCELLED",
        )
    else:
        _seal_open_items(
            items,
            target_status="FAILED",
            message="批次结束时该合同仍未完成，未记为成功",
        )
    summarize_counts_only(job, items)
    if current_pub == "CANCELLING":
        transition_job_status(job, "CANCELLED")
    elif (job.failed_items or job.interrupted_items) and job.success_items == 0:
        transition_job_status(job, "FAILED")
    elif job.failed_items or job.interrupted_items:
        transition_job_status(job, "COMPLETED_WITH_ERRORS")
    elif job.total_items > 0 and job.success_items == 0 and job.skipped_items > 0:
        transition_job_status(job, "COMPLETED_WITH_ERRORS")
        if not job.error_summary:
            job.error_summary = (
                f"青云查到 {job.total_items} 份保单，但均未匹配到可对比 PDF（跳过 {job.skipped_items} 份，实际对比 0 份）"
            )
    else:
        transition_job_status(job, "COMPLETED")
    _touch_duration(job, now)


_STAGE_LABELS: dict[str, str] = {
    "QUEUED": "等待执行",
    "QUERYING_QINGCLOUD": "正在查询青云",
    "MATCHING_PDF": "正在获取及匹配 PDF",
    "COMPARING": "正在执行 PDF 对比",
    "COMPLETED": "执行成功",
    "PARTIAL_SUCCESS": "部分成功",
    "FAILED": "执行失败",
    "EMPTY_NO_POLICIES": "所选时间范围内无符合条件的保单",
    "NO_MATCHED_POLICIES": "青云有保单但未匹配到可对比 PDF",
    "CANCELLED": "已取消",
    "INTERRUPTED": "已中断",
}

_MISSING_OR_MISMATCH_SKIP_REASONS = {
    "VENDOR_PDF_NOT_FOUND",
    "MISSING_OLD",
    "MISSING_NEW",
    "ORACLE_NOT_FOUND",
    "EMPTY_EDOR_URL",
    "PUB_EMAIL_NOT_FOUND",
    "PUB_EMAIL_EMPTY_URL",
    "UNREADABLE_NAME",
}


def build_execution_summary(
    job: BatchJobRow,
    items: list[BatchJobItemRow] | None = None,
) -> dict[str, Any]:
    """Derive authoritative stage & execution metrics from persisted job + item records."""
    cfg = job.config_json if isinstance(job.config_json, dict) else {}
    pub = public_status(job.status)
    force_flag = bool(cfg.get("force", False))
    exec_mode = str(
        cfg.get("executionMode")
        or ("MANUAL_FULL" if (job.trigger == "MANUAL" and force_flag) else "SCHEDULE_INCREMENTAL")
    )
    unchanged_skipped = int(cfg.get("unchangedSkippedCount") or 0)
    queried_cfg = cfg.get("qingcloudQueriedCount")
    matched_cfg = cfg.get("pdfMatchedCount")

    if items is not None:
        total_items = len(items)
        success_items = sum(1 for it in items if it.status == "SUCCESS")
        failed_items = sum(1 for it in items if it.status == "FAILED")
        skipped_items = sum(1 for it in items if it.status == "SKIPPED")
        interrupted_items = sum(1 for it in items if it.status == "INTERRUPTED")
        running_items = sum(1 for it in items if it.status == "RUNNING")
        pending_items = sum(1 for it in items if it.status == "PENDING")

        consistent_cnt = sum(
            1
            for it in items
            if it.status == "SUCCESS"
            and (str(it.outcome or "").upper() == "PASS")
            and int(it.diff_count or 0) == 0
            and int(it.issue_count or 0) == 0
        )
        diff_policy_cnt = max(0, success_items - consistent_cnt)

        missing_or_mismatch = sum(
            1
            for it in items
            if (it.status == "SKIPPED" and str(it.skip_reason or "") in _MISSING_OR_MISMATCH_SKIP_REASONS)
            or (it.status == "FAILED" and it.started_at is None)
        )
        compare_started = sum(
            1
            for it in items
            if it.status in {"RUNNING", "SUCCESS"}
            or (it.status in {"FAILED", "INTERRUPTED"} and it.started_at is not None)
        )
        compare_failed = sum(
            1
            for it in items
            if it.status == "FAILED" and it.started_at is not None
        )
    else:
        total_items = int(job.total_items or 0)
        success_items = int(job.success_items or 0)
        failed_items = int(job.failed_items or 0)
        skipped_items = int(job.skipped_items or 0)
        interrupted_items = int(job.interrupted_items or 0)
        running_items = int(job.running_items or 0)
        pending_items = int(job.pending_items or 0)
        consistent_cnt = int(cfg.get("consistentCount") or 0)
        diff_policy_cnt = int(cfg.get("diffPolicyCount") or 0)
        if consistent_cnt == 0 and diff_policy_cnt == 0 and success_items > 0:
            consistent_cnt = success_items if int(job.diff_count or 0) == 0 else 0
            diff_policy_cnt = max(0, success_items - consistent_cnt)
        missing_or_mismatch = int(cfg.get("missingOrMismatchCount") or skipped_items)
        compare_started = int(cfg.get("compareStartedCount") or (success_items + failed_items + running_items + interrupted_items))
        compare_failed = int(cfg.get("compareFailedCount") or failed_items)

    qingcloud_queried = (
        int(queried_cfg)
        if isinstance(queried_cfg, (int, float))
        else (total_items + unchanged_skipped)
    )
    pdf_matched = (
        int(matched_cfg)
        if isinstance(matched_cfg, (int, float))
        else max(0, total_items - missing_or_mismatch)
    )
    live_stage = str(cfg.get("currentStage") or "").strip().upper()
    no_policies_found = False

    if pub == "PENDING":
        stage = "QUEUED"
    elif pub == "RUNNING":
        if live_stage in {"QUERYING_QINGCLOUD", "MATCHING_PDF", "COMPARING"}:
            stage = live_stage
        elif running_items > 0 or success_items > 0 or pending_items > 0:
            stage = "COMPARING"
        else:
            stage = "QUERYING_QINGCLOUD"
    elif pub == "CANCELLING":
        stage = "CANCELLED"
    elif pub == "CANCELLED":
        stage = "CANCELLED"
    elif pub == "INTERRUPTED":
        stage = "INTERRUPTED"
    elif pub == "FAILED":
        stage = "FAILED"
    elif pub == "COMPLETED_WITH_ERRORS":
        if qingcloud_queried > 0 and success_items == 0 and failed_items == 0 and skipped_items > 0:
            stage = "NO_MATCHED_POLICIES"
        elif success_items > 0:
            stage = "PARTIAL_SUCCESS"
        else:
            stage = "FAILED"
    else:
        # pub == "COMPLETED"
        if qingcloud_queried == 0 and unchanged_skipped == 0:
            stage = "EMPTY_NO_POLICIES"
            no_policies_found = True
        elif total_items > 0 and success_items == 0 and skipped_items > 0:
            stage = "NO_MATCHED_POLICIES"
        else:
            stage = "COMPLETED"

    return {
        "executionMode": exec_mode,
        "currentStage": stage,
        "stageLabel": _STAGE_LABELS.get(stage, stage),
        "qingcloudQueriedCount": qingcloud_queried,
        "pdfMatchedCount": pdf_matched,
        "compareStartedCount": compare_started,
        "compareCompletedCount": success_items,
        "consistentCount": consistent_cnt,
        "diffPolicyCount": diff_policy_cnt,
        "missingOrMismatchCount": missing_or_mismatch,
        "compareFailedCount": compare_failed,
        "unchangedSkippedCount": unchanged_skipped,
        "noPoliciesFound": no_policies_found,
    }


def _finalize_open_job(
    session: Session,
    job: BatchJobRow,
    items: list[BatchJobItemRow],
    *,
    open_item_message: str,
    job_message: str,
    event_message: str,
) -> None:
    now = _now()
    current = public_status(job.status)
    open_items = [item for item in items if item.status in {"PENDING", "RUNNING"}]
    if current in {"CANCELLING", "CANCELLED"}:
        for item in open_items:
            transition_item_status(item, "SKIPPED")
            item.skip_reason = item.skip_reason or "CANCELLED"
            item.error_message = item.error_message or open_item_message
            item.updated_at = now
            item.finished_at = item.finished_at or now
        summarize_counts_only(job, items)
        transition_job_status(job, "CANCELLED")
        job.error_summary = job.error_summary or job_message
        _touch_duration(job, now)
        add_event(session, job.id, "recover", event_message, level="warning")
        return
    if items and not open_items:
        summarize_job(job, items)
        add_event(
            session,
            job.id,
            "recover",
            f"{event_message}；合同均已结束，已补写最终状态",
            level="warning",
        )
        return
    for item in open_items:
        transition_item_status(item, "INTERRUPTED")
        item.error_message = item.error_message or open_item_message
        item.updated_at = now
        item.finished_at = item.finished_at or now
    transition_job_status(job, "INTERRUPTED")
    job.error_summary = job.error_summary or job_message
    summarize_counts_only(job, items)
    _touch_duration(job, now)
    add_event(session, job.id, "recover", event_message, level="warning")


def recover_interrupted_jobs(session: Session, *, settings: Any | None = None) -> int:
    """Close jobs left open by a process restart.

    Unfinished contracts become INTERRUPTED and are not treated as success.
    A job whose contracts already finished only gets its missing terminal status.
    """
    jobs = list(
        session.scalars(select(BatchJobRow).where(BatchJobRow.status.in_(_OPEN_STATUSES))).all()
    )
    recovered = 0
    for job in jobs:
        items = list(
            session.scalars(select(BatchJobItemRow).where(BatchJobItemRow.job_id == job.id)).all()
        )
        _finalize_open_job(
            session,
            job,
            items,
            open_item_message="服务重启时该合同尚未完成，未自动重跑",
            job_message="服务重启时任务仍在执行，已标为中断，未当作成功",
            event_message="服务重启，未完成的任务已收口",
        )
        recovered += 1
    if recovered:
        interrupted = [job for job in jobs if public_status(job.status) == "INTERRUPTED"]
        if interrupted:
            try:
                from app.core.config import Settings
                from app.services.alert_notify import notify_jobs_interrupted

                notify_jobs_interrupted(session, settings or Settings(), interrupted)
            except Exception:  # noqa: BLE001
                pass
        session.commit()
    return recovered


def recover_stale_running_jobs(session: Session, stale_minutes: int) -> int:
    """Close open jobs that have not updated past stale_minutes.

    Uses a two-phase pattern:
    1. Lock-free read of candidate stale job IDs so frequent GET /batch/jobs polls
       never acquire InnoDB FOR UPDATE next-key/gap locks on active RUNNING jobs.
    2. Only when stale candidates actually exist, lock those specific primary keys
       (with SKIP LOCKED on dialects that support it) and finalize them.
    """
    if stale_minutes <= 0:
        return 0
    now = _now()
    cutoff = now - timedelta(minutes=stale_minutes)
    candidate_ids = list(
        session.scalars(
            select(BatchJobRow.id).where(
                BatchJobRow.status.in_(_OPEN_STATUSES),
                BatchJobRow.updated_at < cutoff,
            )
        ).all()
    )
    if not candidate_ids:
        return 0

    bind = session.get_bind()
    dialect_name = getattr(getattr(bind, "dialect", None), "name", "")
    lock_stmt = (
        select(BatchJobRow)
        .where(
            BatchJobRow.id.in_(candidate_ids),
            BatchJobRow.status.in_(_OPEN_STATUSES),
            BatchJobRow.updated_at < cutoff,
        )
        .execution_options(populate_existing=True)
    )
    if dialect_name != "sqlite":
        lock_stmt = lock_stmt.with_for_update(skip_locked=True)

    jobs = list(session.scalars(lock_stmt).all())
    recovered = 0
    for job in jobs:
        last_touch = _as_utc(job.updated_at or job.created_at)
        if last_touch >= cutoff:
            continue
        items = list(
            session.scalars(select(BatchJobItemRow).where(BatchJobItemRow.job_id == job.id)).all()
        )
        _finalize_open_job(
            session,
            job,
            items,
            open_item_message=f"合同执行超过 {stale_minutes} 分钟未更新，已标记为中断",
            job_message=f"任务超过 {stale_minutes} 分钟未更新，已标记为中断",
            event_message=f"任务超过 {stale_minutes} 分钟未响应，已收口",
        )
        recovered += 1
    if recovered:
        session.commit()
    return recovered

"""Unified final-verdict batch processing report builder (ADR-03 / Track D1).

All batch reports consume the single authoritative `final_verdict.py` engine
with strict precedence: FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS.
Core-field checks and full-document comparison/coverage evidence jointly
determine `coreFieldVerdict`, `documentVerdict`, `finalVerdict`, and `alertLevel`.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from app.core.config import Settings
from app.models.batch import BatchJobFindingRow, BatchJobItemRow, BatchJobRow
from app.models.pdf_compare import PdfCompareTaskRow
from app.models.records import VerificationRecordRow
from app.services.batch_audit import public_status
from app.services.final_verdict import (
    alert_level_for_verdict,
    evaluate_core_field_verdict,
    evaluate_final_verdict,
    legacy_report_verdict,
    verdict_label,
)
from app.services.final_verify import DEFAULT_CORE_FIELDS, parse_core_fields
from app.services.workbench_settings import get_focus_fields

REPORT_VERSION = "1.1"
REPORT_SCOPE = "unified_final_verdict"
REPORT_SCOPE_RULE = (
    "全局统一最终裁决口径（FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS）："
    "核心字段、全文高风险差异与覆盖度完整性共同决定最终裁决与告警等级"
)
CORE_MATRIX_REPORT_SCOPE = "core_matrix_only"
CORE_MATRIX_REPORT_SCOPE_RULE = (
    "台账报告严格限定为核心核验矩阵中定义的字段及其对比结果，"
    "不混入非核心字段、全文差异或其他核验通道结果"
)

_CONSISTENT_CHECK_STATUSES = frozenset(
    {"MATCH", "OLD_MATCH_XML_ONLY", "NEW_MATCH_XML_ONLY", "XML_ONLY"}
)

_EXECUTION_VERDICT_LABELS = {
    "FAILED": "执行失败",
    "INTERRUPTED": "已中断",
    "SKIPPED": "已跳过",
    "PENDING": "排队中",
    "RUNNING": "执行中",
}

ATTACHMENT_MIME_TYPE = "application/json"
ATTACHMENT_CHARSET = "utf-8"
_SAFE_JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_ATTACHMENT_STATUS_LABELS = {
    "ready": "已生成且匹配",
    "missing": "源 JSON 缺失",
    "job_mismatch": "任务 ID 不匹配",
    "error": "附件生成失败",
}


class BatchSourceJsonError(RuntimeError):
    """Raised when batch source JSON is missing, corrupted, or mismatched to job_id."""

    def __init__(self, status: str, job_id: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.job_id = job_id
        self.message = message


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def evaluate_core_fields(
    checks_snapshot: list[dict[str, Any]] | None,
    *,
    focus_fields: list[str] | None = None,
) -> dict[str, Any]:
    """Evaluate core-field consistency via the authoritative final_verdict module."""
    core_eval = evaluate_core_field_verdict(checks_snapshot, focus_fields=focus_fields)
    return {
        "reportScope": REPORT_SCOPE,
        "scopeRule": REPORT_SCOPE_RULE,
        "coreFieldVerdict": core_eval["coreFieldVerdict"],
        "consistent": core_eval["consistent"],
        "verdict": core_eval["verdict"],
        "verdictLabel": core_eval["verdictLabel"],
        "alertLevel": alert_level_for_verdict(core_eval["coreFieldVerdict"]),
        "focusFields": core_eval["focusFields"],
        "coreFieldSummary": core_eval["coreFieldSummary"],
        "coreFields": core_eval["coreFields"],
        "diffCoreFields": core_eval["diffCoreFields"],
    }


def _evaluate_from_core_findings_fallback(
    findings: list[BatchJobFindingRow],
    *,
    focus_fields: list[str],
    item_outcome: str | None = None,
) -> dict[str, Any]:
    """Fallback when VerificationRecordRow is missing: evaluate ALL findings via final_verdict."""
    focus_set = set(focus_fields)
    core_findings = [
        f
        for f in findings
        if (f.section or "") == "核心保单字段"
        or (isinstance(f.position_json, dict) and f.position_json.get("source") == "core_field_check")
    ]
    if focus_set and any((f.field_key or "") in focus_set for f in core_findings):
        core_findings = [f for f in core_findings if (f.field_key or "") in focus_set]

    synthetic_checks: list[dict[str, Any]] = []
    for f in core_findings:
        exempted = (f.status or "open") == "exempted"
        raw_status = str(
            (f.position_json or {}).get("status")
            if isinstance(f.position_json, dict)
            else ""
        ) or "BOTH_DIFF"
        synthetic_checks.append(
            {
                "fieldKey": f.field_key or "",
                "fieldLabel": f.field_label or f.field_key or "",
                "oldPdfValue": f.old_value or "",
                "newPdfValue": f.new_value or "",
                "status": raw_status,
                "exempted": exempted,
                "oldPage": f.old_page,
                "newPage": f.new_page,
                "note": f.basis or "",
            }
        )

    unified = evaluate_final_verdict(
        checks_snapshot=synthetic_checks,
        focus_fields=focus_fields,
        findings=findings,
        record_verdict=item_outcome,
        source_label="批处理明细回退核验",
    )
    core_eval = unified["coreFieldEvaluation"]
    return {
        "reportScope": REPORT_SCOPE,
        "scopeRule": REPORT_SCOPE_RULE,
        "coreFieldVerdict": unified["coreFieldVerdict"],
        "documentVerdict": unified["documentVerdict"],
        "finalVerdict": unified["finalVerdict"],
        "finalVerdictLabel": unified["finalVerdictLabel"],
        "alertLevel": unified["alertLevel"],
        "verdictReasons": unified["reasons"],
        "consistent": unified["consistent"],
        "verdict": unified["legacyVerdict"],
        "verdictLabel": unified["finalVerdictLabel"],
        "focusFields": core_eval["focusFields"],
        "coreFieldSummary": core_eval["coreFieldSummary"],
        "coreFields": core_eval["coreFields"],
        "diffCoreFields": core_eval["diffCoreFields"],
    }


def build_single_policy_result_payload(
    record: dict[str, Any],
    *,
    focus_fields: list[str] | None = None,
    compare_result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Enrich per-policy result.json uploaded to S3 with unified final verdict fields.

    Preserves all existing VerificationRecord keys for backward compatibility while
    adding unified `coreFieldVerdict`, `documentVerdict`, `finalVerdict`, `alertLevel`,
    and the `batchReport` block.
    """
    checks_snapshot = record.get("checksSnapshot") if isinstance(record.get("checksSnapshot"), list) else []
    compare_diffs = (
        record.get("compareDiffsSnapshot")
        if isinstance(record.get("compareDiffsSnapshot"), list)
        else (record.get("compareDiffs") if isinstance(record.get("compareDiffs"), list) else None)
    )
    unified = evaluate_final_verdict(
        checks_snapshot=checks_snapshot,
        focus_fields=focus_fields,
        compare_result=compare_result,
        compare_diffs=compare_diffs,
        record_verdict=str(record.get("verdict") or "") or None,
        source_label="单保单归档结果",
    )
    core_eval = unified["coreFieldEvaluation"]
    enriched = dict(record)
    enriched["reportScope"] = REPORT_SCOPE
    enriched["coreFieldVerdict"] = unified["coreFieldVerdict"]
    enriched["documentVerdict"] = unified["documentVerdict"]
    enriched["finalVerdict"] = unified["finalVerdict"]
    enriched["finalVerdictLabel"] = unified["finalVerdictLabel"]
    enriched["alertLevel"] = unified["alertLevel"]
    enriched["verdictReasons"] = unified["reasons"]
    # Legacy compatibility fields
    enriched["coreFieldsConsistent"] = core_eval["consistent"]
    enriched["coreFieldsVerdict"] = core_eval["verdict"]
    enriched["coreFieldsVerdictLabel"] = core_eval["verdictLabel"]
    enriched["batchReport"] = {
        "reportVersion": REPORT_VERSION,
        "reportScope": REPORT_SCOPE,
        "scopeRule": REPORT_SCOPE_RULE,
        "policyNo": str(record.get("policyNo") or ""),
        "verificationRecordId": str(record.get("id") or ""),
        "coreFieldVerdict": unified["coreFieldVerdict"],
        "documentVerdict": unified["documentVerdict"],
        "finalVerdict": unified["finalVerdict"],
        "finalVerdictLabel": unified["finalVerdictLabel"],
        "alertLevel": unified["alertLevel"],
        "verdictReasons": unified["reasons"],
        "consistent": unified["consistent"],
        "verdict": unified["legacyVerdict"],
        "verdictLabel": unified["finalVerdictLabel"],
        "focusFields": core_eval["focusFields"],
        "coreFieldSummary": core_eval["coreFieldSummary"],
        "coreFields": core_eval["coreFields"],
        "diffCoreFields": core_eval["diffCoreFields"],
    }
    return enriched


def _evaluate_core_matrix_fallback_from_findings(
    findings: list[BatchJobFindingRow],
    *,
    focus_fields: list[str],
) -> dict[str, Any]:
    """Core-matrix-only fallback when VerificationRecordRow is missing."""
    focus_set = set(focus_fields)
    core_findings = [
        f
        for f in findings
        if (f.section or "") == "核心保单字段"
        or (isinstance(f.position_json, dict) and f.position_json.get("source") == "core_field_check")
    ]
    if focus_set and any((f.field_key or "") in focus_set for f in core_findings):
        core_findings = [f for f in core_findings if (f.field_key or "") in focus_set]

    synthetic_checks: list[dict[str, Any]] = []
    for f in core_findings:
        exempted = (f.status or "open") == "exempted"
        raw_status = str(
            (f.position_json or {}).get("status")
            if isinstance(f.position_json, dict)
            else ""
        ) or "BOTH_DIFF"
        synthetic_checks.append(
            {
                "fieldKey": f.field_key or "",
                "fieldLabel": f.field_label or f.field_key or "",
                "oldPdfValue": f.old_value or "",
                "newPdfValue": f.new_value or "",
                "status": raw_status,
                "exempted": exempted,
                "oldPage": f.old_page,
                "newPage": f.new_page,
                "note": f.basis or "",
            }
        )

    core_eval = evaluate_core_field_verdict(
        synthetic_checks,
        focus_fields=focus_fields,
        require_core_checks=True,
    )
    cfv = core_eval["coreFieldVerdict"]
    return {
        "reportScope": CORE_MATRIX_REPORT_SCOPE,
        "scopeRule": CORE_MATRIX_REPORT_SCOPE_RULE,
        "coreFieldVerdict": cfv,
        "documentVerdict": cfv,
        "finalVerdict": cfv,
        "finalVerdictLabel": core_eval["verdictLabel"],
        "alertLevel": alert_level_for_verdict(cfv),
        "verdictReasons": list(core_eval["reasons"]),
        "consistent": core_eval["consistent"],
        "verdict": core_eval["verdict"],
        "verdictLabel": core_eval["verdictLabel"],
        "focusFields": core_eval["focusFields"],
        "coreFieldSummary": core_eval["coreFieldSummary"],
        "coreFields": core_eval["coreFields"],
        "diffCoreFields": core_eval["diffCoreFields"],
    }


def build_batch_report(
    session: Session,
    job: BatchJobRow,
    *,
    items: list[BatchJobItemRow] | None = None,
    settings: Settings | None = None,
    focus_fields: list[str] | None = None,
    core_matrix_only: bool = False,
) -> dict[str, Any]:
    """Build the standardized JSON report for a batch job.

    When `core_matrix_only=True` (used by Acceptance Ledger endpoints and HTML ledger
    reports), output and verdicts are strictly restricted to the core comparison matrix
    and heavy non-core JSON blobs (`pdf_compare_tasks.result_json`,
    `verification_records.compare_diffs_snapshot`, `v31_contract_json`) are never loaded.
    """
    resolved_items = (
        list(items)
        if items is not None
        else list(
            session.scalars(
                select(BatchJobItemRow)
                .where(BatchJobItemRow.job_id == job.id)
                .order_by(BatchJobItemRow.policy_no)
            ).all()
        )
    )

    if focus_fields is not None:
        resolved_focus = parse_core_fields(focus_fields)
    else:
        resolved_focus = get_focus_fields(session, settings or Settings())

    record_ids = [
        item.verification_record_id
        for item in resolved_items
        if item.verification_record_id
    ]
    records_by_id: dict[str, VerificationRecordRow] = {}
    if record_ids:
        rec_stmt = select(VerificationRecordRow).where(VerificationRecordRow.id.in_(record_ids))
        if core_matrix_only:
            rec_stmt = rec_stmt.options(
                defer(VerificationRecordRow.compare_diffs_snapshot),
                defer(VerificationRecordRow.v31_contract_json),
            )
        rec_rows = list(session.scalars(rec_stmt).all())
        records_by_id = {row.id: row for row in rec_rows}

    tasks_by_id: dict[str, PdfCompareTaskRow] = {}
    if not core_matrix_only:
        task_ids = sorted(
            {
                tid
                for tid in (
                    [getattr(item, "compare_task_id", None) for item in resolved_items]
                    + [getattr(rec, "compare_task_id", None) for rec in records_by_id.values()]
                )
                if tid
            }
        )
        if task_ids:
            task_rows = list(
                session.scalars(
                    select(PdfCompareTaskRow).where(PdfCompareTaskRow.id.in_(task_ids))
                ).all()
            )
            tasks_by_id = {row.id: row for row in task_rows}

    if core_matrix_only:
        # Only need findings fallback for SUCCESS items missing a VerificationRecordRow
        fallback_item_ids = [
            item.id
            for item in resolved_items
            if item.status == "SUCCESS" and (item.verification_record_id or "") not in records_by_id
        ]
    else:
        fallback_item_ids = [item.id for item in resolved_items if item.status == "SUCCESS"]

    findings_by_item: dict[str, list[BatchJobFindingRow]] = {}
    if fallback_item_ids:
        finding_rows = list(
            session.scalars(
                select(BatchJobFindingRow).where(
                    BatchJobFindingRow.item_id.in_(fallback_item_ids)
                )
            ).all()
        )
        for row in finding_rows:
            findings_by_item.setdefault(row.item_id, []).append(row)

    policies: list[dict[str, Any]] = []
    consistent_policies = 0
    inconsistent_policies = 0
    pass_policies = 0
    fail_policies = 0
    incomplete_policies = 0
    review_required_policies = 0
    p1_alert_policies = 0
    p2_alert_policies = 0
    failed_policies = 0
    interrupted_policies = 0
    skipped_policies = 0
    pending_policies = 0
    total_core_checked = 0
    total_core_matched = 0
    total_core_exempted = 0
    total_core_diff = 0

    for item in resolved_items:
        exec_status = str(item.status or "PENDING")
        if exec_status == "SUCCESS":
            rec = records_by_id.get(item.verification_record_id or "")
            task_id = getattr(item, "compare_task_id", None) or (
                getattr(rec, "compare_task_id", None) if rec is not None else None
            )
            task_row = tasks_by_id.get(task_id) if task_id else None
            item_findings = findings_by_item.get(item.id, [])

            if core_matrix_only:
                if rec is not None and isinstance(rec.checks_snapshot, list):
                    core_eval = evaluate_core_field_verdict(
                        rec.checks_snapshot,
                        focus_fields=resolved_focus,
                        require_core_checks=True,
                    )
                    cfv = core_eval["coreFieldVerdict"]
                    ev = {
                        "coreFieldVerdict": cfv,
                        "documentVerdict": cfv,
                        "finalVerdict": cfv,
                        "finalVerdictLabel": core_eval["verdictLabel"],
                        "alertLevel": alert_level_for_verdict(cfv),
                        "verdictReasons": list(core_eval["reasons"]),
                        "consistent": core_eval["consistent"],
                        "verdict": core_eval["verdict"],
                        "verdictLabel": core_eval["verdictLabel"],
                        "coreFieldSummary": core_eval["coreFieldSummary"],
                        "coreFields": core_eval["coreFields"],
                        "diffCoreFields": core_eval["diffCoreFields"],
                    }
                else:
                    ev = _evaluate_core_matrix_fallback_from_findings(
                        item_findings,
                        focus_fields=resolved_focus,
                    )
            elif rec is not None and isinstance(rec.checks_snapshot, list):
                compare_result = (
                    task_row.result_json
                    if task_row is not None and isinstance(task_row.result_json, dict)
                    else None
                )
                compare_diffs = (
                    list(rec.compare_diffs_snapshot)
                    if isinstance(getattr(rec, "compare_diffs_snapshot", None), list)
                    and len(getattr(rec, "compare_diffs_snapshot", None) or []) > 0
                    else (
                        list(compare_result.get("diffs") or [])
                        if compare_result is not None
                        else None
                    )
                )
                unified = evaluate_final_verdict(
                    checks_snapshot=rec.checks_snapshot,
                    focus_fields=resolved_focus,
                    compare_result=compare_result,
                    compare_diffs=compare_diffs,
                    engine_verdict=(
                        str(task_row.verdict or "") if task_row is not None and task_row.verdict else None
                    ),
                    task_status=str(task_row.status) if task_row is not None else None,
                    record_verdict=str(rec.verdict) if rec.verdict else None,
                    findings=item_findings or None,
                    source_label=f"保单 {item.policy_no}",
                )
                core_eval = unified["coreFieldEvaluation"]
                ev = {
                    "coreFieldVerdict": unified["coreFieldVerdict"],
                    "documentVerdict": unified["documentVerdict"],
                    "finalVerdict": unified["finalVerdict"],
                    "finalVerdictLabel": unified["finalVerdictLabel"],
                    "alertLevel": unified["alertLevel"],
                    "verdictReasons": unified["reasons"],
                    "consistent": unified["consistent"],
                    "verdict": unified["legacyVerdict"],
                    "verdictLabel": unified["finalVerdictLabel"],
                    "coreFieldSummary": core_eval["coreFieldSummary"],
                    "coreFields": core_eval["coreFields"],
                    "diffCoreFields": core_eval["diffCoreFields"],
                }
            else:
                ev = _evaluate_from_core_findings_fallback(
                    item_findings,
                    focus_fields=resolved_focus,
                    item_outcome=getattr(item, "outcome", None),
                )

            fv = ev["finalVerdict"]
            al = ev["alertLevel"]
            if fv == "PASS":
                pass_policies += 1
                consistent_policies += 1
            elif fv == "FAIL":
                fail_policies += 1
                inconsistent_policies += 1
            elif fv == "INCOMPLETE":
                incomplete_policies += 1
            elif fv == "REVIEW_REQUIRED":
                review_required_policies += 1
            if al == "P1":
                p1_alert_policies += 1
            elif al == "P2":
                p2_alert_policies += 1

            summary_cf = ev["coreFieldSummary"]
            total_core_checked += int(summary_cf["total"])
            total_core_matched += int(summary_cf["matched"])
            total_core_exempted += int(summary_cf["exempted"])
            total_core_diff += int(summary_cf["diff"])

            policies.append(
                {
                    "policyNo": item.policy_no,
                    "itemId": item.id,
                    "verificationRecordId": item.verification_record_id,
                    "compareTaskId": task_id,
                    "contractName": getattr(item, "contract_name", "") or "",
                    "executionStatus": exec_status,
                    "coreFieldVerdict": ev["coreFieldVerdict"],
                    "documentVerdict": ev["documentVerdict"],
                    "finalVerdict": fv,
                    "finalVerdictLabel": ev["finalVerdictLabel"],
                    "alertLevel": al,
                    "verdictReasons": ev["verdictReasons"],
                    "consistent": ev["consistent"],
                    "verdict": ev["verdict"],
                    "verdictLabel": ev["verdictLabel"],
                    "coreFieldSummary": summary_cf,
                    "coreFields": ev["coreFields"],
                    "diffCoreFields": ev["diffCoreFields"],
                    "oldPdfName": item.old_pdf_name or "",
                    "newPdfName": item.new_pdf_name or "",
                    "oldPageCount": int(getattr(item, "old_page_count", 0) or 0),
                    "newPageCount": int(getattr(item, "new_page_count", 0) or 0),
                    "durationMs": int(item.duration_ms or 0),
                    "pairingState": getattr(item, "pairing_state", None) or "PAIRED",
                    "skipReason": item.skip_reason or "",
                    "errorMessage": item.error_message or "",
                }
            )
        else:
            if exec_status == "FAILED":
                failed_policies += 1
                consistent_val: bool | None = False
                non_success_fv: str | None = "INCOMPLETE"
                non_success_al = "P1"
            elif exec_status == "INTERRUPTED":
                interrupted_policies += 1
                consistent_val = False
                non_success_fv = "INCOMPLETE"
                non_success_al = "P1"
            elif exec_status == "SKIPPED":
                skipped_policies += 1
                consistent_val = None
                non_success_fv = None
                non_success_al = "NONE"
            else:
                pending_policies += 1
                consistent_val = None
                non_success_fv = None
                non_success_al = "NONE"

            policies.append(
                {
                    "policyNo": item.policy_no,
                    "itemId": item.id,
                    "verificationRecordId": item.verification_record_id,
                    "compareTaskId": getattr(item, "compare_task_id", None),
                    "contractName": getattr(item, "contract_name", "") or "",
                    "executionStatus": exec_status,
                    "coreFieldVerdict": non_success_fv,
                    "documentVerdict": non_success_fv,
                    "finalVerdict": non_success_fv,
                    "finalVerdictLabel": (
                        verdict_label(non_success_fv)
                        if non_success_fv
                        else _EXECUTION_VERDICT_LABELS.get(exec_status, exec_status)
                    ),
                    "alertLevel": non_success_al,
                    "verdictReasons": [item.error_message] if item.error_message else [],
                    "consistent": consistent_val,
                    "verdict": exec_status,
                    "verdictLabel": _EXECUTION_VERDICT_LABELS.get(exec_status, exec_status),
                    "coreFieldSummary": {
                        "total": 0,
                        "matched": 0,
                        "exempted": 0,
                        "diff": 0,
                    },
                    "coreFields": [],
                    "diffCoreFields": [],
                    "oldPdfName": item.old_pdf_name or "",
                    "newPdfName": item.new_pdf_name or "",
                    "oldPageCount": int(getattr(item, "old_page_count", 0) or 0),
                    "newPageCount": int(getattr(item, "new_page_count", 0) or 0),
                    "durationMs": int(item.duration_ms or 0),
                    "pairingState": getattr(item, "pairing_state", None) or "PAIRED",
                    "skipReason": item.skip_reason or "",
                    "errorMessage": item.error_message or "",
                }
            )

    non_pass_policies = fail_policies + incomplete_policies + review_required_policies
    compared_policies = pass_policies + non_pass_policies
    abnormal_policies = (
        review_required_policies
        + incomplete_policies
        + failed_policies
        + interrupted_policies
    )
    consistency_rate = (
        round((consistent_policies / compared_policies) * 100.0, 2)
        if compared_policies > 0
        else 0.0
    )

    return {
        "reportVersion": REPORT_VERSION,
        "reportScope": CORE_MATRIX_REPORT_SCOPE if core_matrix_only else REPORT_SCOPE,
        "scopeRule": CORE_MATRIX_REPORT_SCOPE_RULE if core_matrix_only else REPORT_SCOPE_RULE,
        "generatedAt": _iso(datetime.now(timezone.utc)),
        "job": {
            "id": job.id,
            "name": job.name or job.id,
            "status": public_status(job.status),
            "trigger": job.trigger,
            "source": job.source or "",
            "actor": job.actor or "",
            "createdAt": _iso(job.created_at),
            "startedAt": _iso(job.started_at),
            "finishedAt": _iso(job.finished_at),
            "durationMs": int(job.duration_ms or 0),
            "rulesVersion": job.rules_version or "",
            "execVersion": getattr(job, "exec_version", "") or "1.0.0",
            "s3Prefix": job.s3_prefix or "",
        },
        "focusFields": resolved_focus,
        "summary": {
            "totalPolicies": len(resolved_items),
            "comparedPolicies": compared_policies,
            "consistentPolicies": consistent_policies,
            "inconsistentPolicies": inconsistent_policies,
            "nonPassPolicies": non_pass_policies,
            "passPolicies": pass_policies,
            "failPolicies": fail_policies,
            "incompletePolicies": incomplete_policies,
            "reviewRequiredPolicies": review_required_policies,
            "abnormalPolicies": abnormal_policies,
            "p1AlertPolicies": p1_alert_policies,
            "p2AlertPolicies": p2_alert_policies,
            "failedPolicies": failed_policies,
            "interruptedPolicies": interrupted_policies,
            "skippedPolicies": skipped_policies,
            "pendingPolicies": pending_policies,
            "consistencyRate": consistency_rate,
            "passRate": consistency_rate,
            "totalCoreFieldsChecked": total_core_checked,
            "matchedCoreFields": total_core_matched,
            "exemptedCoreFields": total_core_exempted,
            "diffCoreFields": total_core_diff,
            "totalCoreFieldsDiff": total_core_diff,
        },
        "policies": policies,
    }


def sanitize_batch_job_id(job_id: str) -> str:
    raw = str(job_id or "").strip()
    if not raw or ".." in raw or "/" in raw or "\\" in raw or not _SAFE_JOB_ID_RE.match(raw):
        cleaned = "".join(ch for ch in raw if ch.isalnum() or ch in {"-", "_"})[:128]
        if not cleaned or ".." in raw or "/" in raw or "\\" in raw:
            raise BatchSourceJsonError("error", raw, f"批量任务 ID 不合法，无法生成安全附件文件名：{raw!r}")
        return cleaned
    return raw


def batch_source_json_filename(job_id: str) -> str:
    safe_id = sanitize_batch_job_id(job_id)
    return f"batch-report-{safe_id}.json"


def batch_source_json_path(settings: Settings, job_id: str) -> Path:
    safe_id = sanitize_batch_job_id(job_id)
    base_dir = (Path(settings.pdf_compare_dir).resolve().parent / "batch_reports").resolve()
    target = (base_dir / f"batch-report-{safe_id}.json").resolve()
    try:
        target.relative_to(base_dir)
    except ValueError as exc:
        raise BatchSourceJsonError("error", job_id, "批量源 JSON 持久化路径越界") from exc
    return target


def validate_batch_source_json_payload(
    payload: Any,
    expected_job_id: str,
    *,
    expected_item_count: int | None = None,
) -> tuple[dict[str, Any], bytes, str, int, int]:
    """Strictly validate full backend source JSON and serialize UTF-8 bytes."""
    if not isinstance(payload, dict) or not payload:
        raise BatchSourceJsonError("missing", expected_job_id, f"批量任务 {expected_job_id} 的源 JSON 缺失或为空")

    job_meta = payload.get("job")
    if not isinstance(job_meta, dict) or not str(job_meta.get("id") or "").strip():
        raise BatchSourceJsonError("missing", expected_job_id, f"批量任务 {expected_job_id} 的源 JSON 缺少任务标识（job.id）")

    actual_job_id = str(job_meta.get("id") or "").strip()
    if actual_job_id != expected_job_id:
        raise BatchSourceJsonError(
            "job_mismatch",
            expected_job_id,
            f"源 JSON 任务 ID（{actual_job_id}）与当前批量任务（{expected_job_id}）不匹配，已阻止附带",
        )

    policies = payload.get("policies")
    summary = payload.get("summary")
    if not isinstance(policies, list) or not isinstance(summary, dict):
        raise BatchSourceJsonError(
            "error",
            expected_job_id,
            f"批量任务 {expected_job_id} 的源 JSON 结构不完整（缺少 policies 或 summary）",
        )

    if expected_item_count is not None and expected_item_count > 0 and len(policies) == 0:
        raise BatchSourceJsonError(
            "missing",
            expected_job_id,
            f"批量任务 {expected_job_id} 应含 {expected_item_count} 项对比任务，但源 JSON policies 为空",
        )

    for entry in policies:
        if isinstance(entry, dict) and entry.get("jobId") and str(entry.get("jobId")) != expected_job_id:
            raise BatchSourceJsonError(
                "job_mismatch",
                expected_job_id,
                f"源 JSON 明细中检测到跨任务记录（{entry.get('jobId')} != {expected_job_id}）",
            )

    try:
        serialized = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)
        raw_bytes = serialized.encode(ATTACHMENT_CHARSET)
        if not raw_bytes:
            raise ValueError("empty json payload")
        # Round-trip UTF-8 JSON parse check to guarantee attachment integrity.
        parsed_back = json.loads(raw_bytes.decode(ATTACHMENT_CHARSET))
        if not isinstance(parsed_back, dict) or str(parsed_back.get("job", {}).get("id") or "") != expected_job_id:
            raise ValueError("round-trip job.id verification failed")
    except BatchSourceJsonError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise BatchSourceJsonError(
            "error",
            expected_job_id,
            f"批量任务 {expected_job_id} 源 JSON 序列化或完整性校验失败：{exc}",
        ) from exc

    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    task_count = len(policies)
    compared_count = int(summary.get("comparedPolicies") or 0)
    return payload, raw_bytes, sha256, task_count, compared_count


def persist_batch_source_json(
    job_id: str,
    payload: dict[str, Any],
    *,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Validate and atomically persist backend full source JSON for a batch job."""
    validated, raw_bytes, sha256, task_count, compared_count = validate_batch_source_json_payload(
        payload, job_id
    )
    filename = batch_source_json_filename(job_id)
    persisted_path = ""
    if settings is not None:
        target = batch_source_json_path(settings, job_id)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = target.with_suffix(".json.tmp")
            tmp_path.write_bytes(raw_bytes)
            os.replace(tmp_path, target)
            persisted_path = str(target)
        except Exception as exc:  # noqa: BLE001
            raise BatchSourceJsonError(
                "error",
                job_id,
                f"持久化批量源 JSON 失败：{exc}",
            ) from exc

    return {
        "jobId": job_id,
        "jobName": str(validated.get("job", {}).get("name") or job_id),
        "jobMatched": True,
        "filename": filename,
        "mimeType": ATTACHMENT_MIME_TYPE,
        "contentType": f"{ATTACHMENT_MIME_TYPE}; charset={ATTACHMENT_CHARSET}",
        "encoding": ATTACHMENT_CHARSET,
        "sizeBytes": len(raw_bytes),
        "sha256": sha256,
        "taskCount": task_count,
        "comparedTaskCount": compared_count,
        "status": "ready",
        "statusLabel": _ATTACHMENT_STATUS_LABELS["ready"],
        "errorMessage": "",
        "generatedAt": str(validated.get("generatedAt") or _iso(datetime.now(timezone.utc))),
        "sourceScope": "backend_full_source",
        "persistedPath": persisted_path,
    }


def prepare_batch_email_json_attachment(
    session: Session,
    job: BatchJobRow,
    *,
    items: list[BatchJobItemRow] | None = None,
    settings: Settings | None = None,
    batch_report: dict[str, Any] | None = None,
    persist: bool = True,
) -> tuple[dict[str, Any], bytes]:
    """Prepare and verify the authoritative backend full source JSON email attachment."""
    expected_items = int(job.total_items or 0)
    if items is not None:
        expected_items = max(expected_items, len(items))

    if batch_report is not None:
        resolved_report = batch_report
    else:
        try:
            resolved_report = build_batch_report(session, job, items=items, settings=settings)
        except BatchSourceJsonError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise BatchSourceJsonError(
                "error",
                job.id,
                f"生成批量任务 {job.id} 的完整源 JSON 失败：{exc}",
            ) from exc

    validated, raw_bytes, sha256, task_count, compared_count = validate_batch_source_json_payload(
        resolved_report,
        job.id,
        expected_item_count=expected_items,
    )
    filename = batch_source_json_filename(job.id)
    if persist and settings is not None:
        persist_batch_source_json(job.id, validated, settings=settings)

    meta = {
        "jobId": job.id,
        "jobName": job.name or job.id,
        "jobMatched": True,
        "filename": filename,
        "mimeType": ATTACHMENT_MIME_TYPE,
        "contentType": f"{ATTACHMENT_MIME_TYPE}; charset={ATTACHMENT_CHARSET}",
        "encoding": ATTACHMENT_CHARSET,
        "sizeBytes": len(raw_bytes),
        "sha256": sha256,
        "taskCount": task_count,
        "comparedTaskCount": compared_count,
        "status": "ready",
        "statusLabel": _ATTACHMENT_STATUS_LABELS["ready"],
        "errorMessage": "",
        "generatedAt": str(validated.get("generatedAt") or _iso(datetime.now(timezone.utc))),
        "sourceScope": "backend_full_source",
    }
    return meta, raw_bytes


def get_batch_email_attachment_summary(
    session: Session,
    job: BatchJobRow,
    *,
    items: list[BatchJobItemRow] | None = None,
    settings: Settings | None = None,
    batch_report: dict[str, Any] | None = None,
    attach_enabled: bool | None = None,
    persist: bool = True,
) -> dict[str, Any]:
    """Return pre-send JSON attachment summary metadata (never throws on broken/missing JSON)."""
    try:
        meta, _ = prepare_batch_email_json_attachment(
            session,
            job,
            items=items,
            settings=settings,
            batch_report=batch_report,
            persist=persist,
        )
    except BatchSourceJsonError as exc:
        try:
            fallback_name = batch_source_json_filename(job.id)
        except BatchSourceJsonError:
            fallback_name = "batch-report.json"
        meta = {
            "jobId": job.id,
            "jobName": job.name or job.id,
            "jobMatched": False,
            "filename": fallback_name,
            "mimeType": ATTACHMENT_MIME_TYPE,
            "contentType": f"{ATTACHMENT_MIME_TYPE}; charset={ATTACHMENT_CHARSET}",
            "encoding": ATTACHMENT_CHARSET,
            "sizeBytes": 0,
            "sha256": "",
            "taskCount": int(job.total_items or 0),
            "comparedTaskCount": 0,
            "status": exc.status,
            "statusLabel": _ATTACHMENT_STATUS_LABELS.get(exc.status, "附件生成失败"),
            "errorMessage": exc.message,
            "generatedAt": _iso(datetime.now(timezone.utc)),
            "sourceScope": "backend_full_source",
        }
    except Exception as exc:  # noqa: BLE001
        meta = {
            "jobId": job.id,
            "jobName": job.name or job.id,
            "jobMatched": False,
            "filename": f"batch-report-{job.id}.json",
            "mimeType": ATTACHMENT_MIME_TYPE,
            "contentType": f"{ATTACHMENT_MIME_TYPE}; charset={ATTACHMENT_CHARSET}",
            "encoding": ATTACHMENT_CHARSET,
            "sizeBytes": 0,
            "sha256": "",
            "taskCount": int(job.total_items or 0),
            "comparedTaskCount": 0,
            "status": "error",
            "statusLabel": _ATTACHMENT_STATUS_LABELS["error"],
            "errorMessage": str(exc),
            "generatedAt": _iso(datetime.now(timezone.utc)),
            "sourceScope": "backend_full_source",
        }

    if attach_enabled is not None:
        meta["attachSourceJsonEnabled"] = bool(attach_enabled)
    return meta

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


def _resolve_duration_ms(
    stored_ms: int | None,
    started_at: datetime | None,
    finished_at: datetime | None,
    status: str | None = None,
) -> int:
    st = str(status or "").strip().upper()
    if st in {"PENDING", "RUNNING", "CANCELLING", "QUEUED"}:
        return 0
    val = int(stored_ms or 0)
    if val > 0:
        return val
    if started_at is not None and finished_at is not None:
        s = started_at if started_at.tzinfo else started_at.replace(tzinfo=timezone.utc)
        e = finished_at if finished_at.tzinfo else finished_at.replace(tzinfo=timezone.utc)
        return max(0, int(round((e - s).total_seconds() * 1000)))
    return 0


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



REDACTED_REPORT_NOTICE = (
    "脱敏版报告：不展示任何保单字段具体数值与原文内容，"
    "仅展示核心字段是否一致的结论及每个差异页的差异说明"
)

_CHECK_STATUS_LABELS_ZH: dict[str, str] = {
    "MATCH": "一致",
    "OLD_MATCH_XML_ONLY": "基准一致",
    "NEW_MATCH_XML_ONLY": "目标一致",
    "XML_ONLY": "一致",
    "BOTH_DIFF": "双端差异",
    "OLD_PLATFORM_DIFF": "基准差异",
    "NEW_PLATFORM_ERR": "目标异常",
    "NEW_PLATFORM_DIFF": "目标差异",
    "DIFF": "不一致",
    "MISSING": "缺失",
    "EXEMPTED": "已豁免",
}

_DIFF_TYPE_LABELS_ZH: dict[str, str] = {
    "text": "文字内容差异",
    "modified": "文字内容差异",
    "replace": "文字内容差异",
    "insert": "新增内容",
    "added": "新增内容",
    "delete": "缺失/删除内容",
    "removed": "缺失/删除内容",
    "table": "表格结构/单元格差异",
    "layout": "排版/样式差异",
    "position": "版面位置差异",
    "style": "字体/样式差异",
    "font": "字体/样式差异",
    "image": "图像/视觉区域差异",
    "visual": "图像/视觉区域差异",
    "seal": "印章/签章差异",
    "stamp": "印章/签章差异",
    "signature": "电子签名/签章差异",
    "qr": "二维码/条码差异",
    "barcode": "二维码/条码差异",
    "header": "页眉差异",
    "footer": "页脚差异",
    "metadata": "文档元数据差异",
    "page_count": "页数差异",
}


def _safe_int_page(val: Any) -> int | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        num = int(val)
        return num if num > 0 else None
    except (TypeError, ValueError):
        return None


def _format_page_label(old_page: int | None, new_page: int | None) -> str:
    if old_page is not None and new_page is not None:
        if old_page == new_page:
            return f"第 {old_page} 页"
        return f"基准第 {old_page} 页 / 目标第 {new_page} 页"
    if old_page is not None:
        return f"基准第 {old_page} 页"
    if new_page is not None:
        return f"目标第 {new_page} 页"
    return "未定位页码"


def _diff_type_label_zh(raw_type: Any) -> str:
    key = str(raw_type or "").strip().lower()
    if not key:
        return "内容差异"
    if key in _DIFF_TYPE_LABELS_ZH:
        return _DIFF_TYPE_LABELS_ZH[key]
    for token, label in _DIFF_TYPE_LABELS_ZH.items():
        if token in key:
            return label
    return "内容差异"


def _is_high_risk_diff(raw_severity: Any) -> bool:
    sev = str(raw_severity or "").strip().lower()
    return sev in {"high", "blocker", "critical", "p1", "severe"}


def _redact_core_field_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """Return a strictly value-free core field consistency entry."""
    exempted = bool(entry.get("exempted"))
    raw_status = str(entry.get("rawStatus") or entry.get("status") or "").strip().upper()
    status = "EXEMPTED" if exempted else (str(entry.get("status") or raw_status or "DIFF").strip().upper())
    consistent = bool(entry.get("consistent")) if "consistent" in entry else (
        exempted or raw_status in _CONSISTENT_CHECK_STATUSES
    )
    status_label = "已豁免" if exempted else _CHECK_STATUS_LABELS_ZH.get(
        raw_status,
        _CHECK_STATUS_LABELS_ZH.get(status, "一致" if consistent else "不一致"),
    )
    return {
        "fieldKey": str(entry.get("fieldKey") or ""),
        "fieldLabel": str(entry.get("fieldLabel") or entry.get("fieldKey") or ""),
        "consistent": consistent,
        "status": status,
        "statusLabel": status_label,
        "rawStatus": raw_status,
        "exempted": exempted,
        "oldPage": _safe_int_page(entry.get("oldPage") if entry.get("oldPage") is not None else entry.get("page")),
        "newPage": _safe_int_page(entry.get("newPage") if entry.get("newPage") is not None else entry.get("page")),
        "note": "已豁免" if exempted else "",
    }


def _build_redacted_page_diff_summaries(
    *,
    compare_diffs: list[dict[str, Any]] | None,
    findings: list[BatchJobFindingRow] | None,
    diff_core_fields: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Aggregate value-free difference descriptions grouped by diff page."""
    buckets: dict[tuple[int | None, int | None], dict[str, Any]] = {}
    seen_keys: set[tuple[int | None, int | None, str, str]] = set()

    def _ensure_bucket(op: int | None, np: int | None) -> dict[str, Any]:
        key = (op, np)
        b = buckets.get(key)
        if b is None:
            b = {
                "oldPage": op,
                "newPage": np,
                "pageLabel": _format_page_label(op, np),
                "diffCount": 0,
                "highRiskCount": 0,
                "categoryCounts": {},
                "affectedFields": [],
                "affectedSections": [],
            }
            buckets[key] = b
        return b

    def _add_entry(
        op: int | None,
        np: int | None,
        *,
        category: str,
        high_risk: bool,
        field_label: str = "",
        section: str = "",
        dedup_tag: str = "",
    ) -> None:
        sig = (op, np, category, dedup_tag or field_label or section)
        if dedup_tag and sig in seen_keys:
            return
        if dedup_tag:
            seen_keys.add(sig)
        b = _ensure_bucket(op, np)
        b["diffCount"] += 1
        if high_risk:
            b["highRiskCount"] += 1
        cat_counts: dict[str, int] = b["categoryCounts"]
        cat_counts[category] = cat_counts.get(category, 0) + 1
        fl = field_label.strip()
        if fl and fl not in b["affectedFields"]:
            b["affectedFields"].append(fl)
        sec = section.strip()
        if sec and sec != "核心保单字段" and sec not in b["affectedSections"]:
            b["affectedSections"].append(sec)

    for idx, diff in enumerate(compare_diffs or []):
        if not isinstance(diff, dict):
            continue
        if bool(diff.get("exempted")) or str(diff.get("status") or "").strip().lower() == "exempted":
            continue
        op = _safe_int_page(diff.get("oldPage") if diff.get("oldPage") is not None else diff.get("page"))
        np = _safe_int_page(diff.get("newPage") if diff.get("newPage") is not None else diff.get("page"))
        cat = _diff_type_label_zh(diff.get("diffType") or diff.get("category") or diff.get("kind") or diff.get("type"))
        high = _is_high_risk_diff(diff.get("risk") or diff.get("severity"))
        fl = str(diff.get("fieldLabel") or diff.get("fieldKey") or "").strip()
        sec = str(diff.get("section") or "").strip()
        did = str(diff.get("id") or f"diff-{idx}")
        _add_entry(op, np, category=cat, high_risk=high, field_label=fl, section=sec, dedup_tag=did)

    if not compare_diffs:
        for idx, f in enumerate(findings or []):
            if str(getattr(f, "status", "") or "").strip().lower() == "exempted":
                continue
            op = _safe_int_page(getattr(f, "old_page", None))
            np = _safe_int_page(getattr(f, "new_page", None))
            cat = _diff_type_label_zh(getattr(f, "diff_type", None))
            high = _is_high_risk_diff(getattr(f, "severity", None))
            fl = str(getattr(f, "field_label", "") or getattr(f, "field_key", "") or "").strip()
            sec = str(getattr(f, "section", "") or "").strip()
            did = str(getattr(f, "compare_diff_id", "") or getattr(f, "id", "") or f"finding-{idx}")
            _add_entry(op, np, category=cat, high_risk=high, field_label=fl, section=sec, dedup_tag=did)

    # Ensure every diff core field is represented on its page (without double-counting same field on same page)
    for cf in diff_core_fields or []:
        if not isinstance(cf, dict) or bool(cf.get("exempted")):
            continue
        op = _safe_int_page(cf.get("oldPage") if cf.get("oldPage") is not None else cf.get("page"))
        np = _safe_int_page(cf.get("newPage") if cf.get("newPage") is not None else cf.get("page"))
        fl = str(cf.get("fieldLabel") or cf.get("fieldKey") or "").strip()
        existing = buckets.get((op, np))
        if existing is not None and fl and fl in existing["affectedFields"]:
            continue
        raw_st = str(cf.get("rawStatus") or cf.get("status") or "").strip().upper()
        cat = "核心字段差异"
        high = raw_st != "OLD_PLATFORM_DIFF"
        _add_entry(
            op,
            np,
            category=cat,
            high_risk=high,
            field_label=fl,
            dedup_tag=f"core:{cf.get('fieldKey') or fl}",
        )

    def _sort_key(item: dict[str, Any]) -> tuple[int, int]:
        op = item["oldPage"]
        np = item["newPage"]
        primary = op if op is not None else (np if np is not None else 999999)
        secondary = np if np is not None else (op if op is not None else 999999)
        return (primary, secondary)

    result: list[dict[str, Any]] = []
    for b in sorted(buckets.values(), key=_sort_key):
        cat_counts: dict[str, int] = b["categoryCounts"]
        sorted_cats = sorted(cat_counts.items(), key=lambda kv: (-kv[1], kv[0]))
        categories = [k for k, _ in sorted_cats]
        cat_desc = "、".join(f"{k} {cnt} 处" for k, cnt in sorted_cats[:4])
        parts = [f"共 {b['diffCount']} 处差异"]
        if b["highRiskCount"] > 0:
            parts[0] += f"（含高风险 {b['highRiskCount']} 处）"
        if cat_desc:
            parts.append(cat_desc)
        if b["affectedFields"]:
            shown = "、".join(b["affectedFields"][:5])
            extra = f" 等 {len(b['affectedFields'])} 项" if len(b["affectedFields"]) > 5 else ""
            parts.append(f"涉及字段：{shown}{extra}")
        elif b["affectedSections"]:
            shown = "、".join(b["affectedSections"][:3])
            parts.append(f"涉及区域：{shown}")
        description = "：".join(parts[:2]) + (f"；{'；'.join(parts[2:])}" if len(parts) > 2 else "")
        result.append(
            {
                "pageLabel": b["pageLabel"],
                "oldPage": b["oldPage"],
                "newPage": b["newPage"],
                "diffCount": b["diffCount"],
                "highRiskCount": b["highRiskCount"],
                "categories": categories,
                "affectedFields": b["affectedFields"],
                "description": description,
            }
        )
    return result


def _sanitize_redacted_verdict_reasons(
    *,
    diff_core_fields: list[dict[str, Any]],
    page_diff_summaries: list[dict[str, Any]],
    final_verdict: str | None,
) -> list[str]:
    reasons: list[str] = []
    if diff_core_fields:
        labels = [
            str(d.get("fieldLabel") or d.get("fieldKey") or "")
            for d in diff_core_fields
            if (d.get("fieldLabel") or d.get("fieldKey"))
        ]
        if labels:
            shown = "、".join(labels[:5])
            extra = f" 等 {len(labels)} 项" if len(labels) > 5 else ""
            reasons.append(f"核心字段不一致：{shown}{extra}（具体数值已脱敏）")
    if page_diff_summaries:
        total_diffs = sum(int(p.get("diffCount") or 0) for p in page_diff_summaries)
        page_labels = "、".join(str(p.get("pageLabel") or "") for p in page_diff_summaries[:6])
        extra = f" 等 {len(page_diff_summaries)} 页" if len(page_diff_summaries) > 6 else ""
        reasons.append(f"共 {len(page_diff_summaries)} 个差异页（{page_labels}{extra}），累计 {total_diffs} 处差异")
    if not reasons and final_verdict and final_verdict != "PASS":
        reasons.append(f"最终裁决为「{verdict_label(final_verdict)}」（数值详情已脱敏）")
    return reasons


def build_batch_report(
    session: Session,
    job: BatchJobRow,
    *,
    items: list[BatchJobItemRow] | None = None,
    settings: Settings | None = None,
    focus_fields: list[str] | None = None,
    core_matrix_only: bool = False,
    redacted: bool = False,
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
        if core_matrix_only and not redacted:
            rec_stmt = rec_stmt.options(
                defer(VerificationRecordRow.compare_diffs_snapshot),
                defer(VerificationRecordRow.v31_contract_json),
            )
        elif core_matrix_only and redacted:
            rec_stmt = rec_stmt.options(
                defer(VerificationRecordRow.v31_contract_json),
            )
        rec_rows = list(session.scalars(rec_stmt).all())
        records_by_id = {row.id: row for row in rec_rows}

    tasks_by_id: dict[str, PdfCompareTaskRow] = {}
    if not core_matrix_only or redacted:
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

    if core_matrix_only and not redacted:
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

            policy_core_fields = ev["coreFields"]
            policy_diff_core_fields = ev["diffCoreFields"]
            policy_verdict_reasons = ev["verdictReasons"]
            page_diff_summaries: list[dict[str, Any]] | None = None
            if redacted:
                compare_result_for_pages = (
                    task_row.result_json
                    if task_row is not None and isinstance(task_row.result_json, dict)
                    else None
                )
                compare_diffs_for_pages = (
                    list(rec.compare_diffs_snapshot)
                    if rec is not None
                    and isinstance(getattr(rec, "compare_diffs_snapshot", None), list)
                    and len(getattr(rec, "compare_diffs_snapshot", None) or []) > 0
                    else (
                        list(compare_result_for_pages.get("diffs") or [])
                        if compare_result_for_pages is not None
                        else None
                    )
                )
                page_diff_summaries = _build_redacted_page_diff_summaries(
                    compare_diffs=compare_diffs_for_pages,
                    findings=item_findings or None,
                    diff_core_fields=policy_diff_core_fields,
                )
                policy_core_fields = [_redact_core_field_entry(cf) for cf in policy_core_fields]
                policy_diff_core_fields = [_redact_core_field_entry(cf) for cf in policy_diff_core_fields]
                policy_verdict_reasons = _sanitize_redacted_verdict_reasons(
                    diff_core_fields=policy_diff_core_fields,
                    page_diff_summaries=page_diff_summaries,
                    final_verdict=fv,
                )

            policy_entry: dict[str, Any] = {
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
                "verdictReasons": policy_verdict_reasons,
                "consistent": ev["consistent"],
                "verdict": ev["verdict"],
                "verdictLabel": ev["verdictLabel"],
                "coreFieldSummary": summary_cf,
                "coreFields": policy_core_fields,
                "diffCoreFields": policy_diff_core_fields,
                "oldPdfName": item.old_pdf_name or "",
                "newPdfName": item.new_pdf_name or "",
                "oldPageCount": int(getattr(item, "old_page_count", 0) or 0),
                "newPageCount": int(getattr(item, "new_page_count", 0) or 0),
                "durationMs": _resolve_duration_ms(item.duration_ms, item.started_at, item.finished_at, item.status),
                "pairingState": getattr(item, "pairing_state", None) or "PAIRED",
                "skipReason": item.skip_reason or "",
                "errorMessage": item.error_message or "",
            }
            if redacted and page_diff_summaries is not None:
                policy_entry["diffPageCount"] = len(page_diff_summaries)
                policy_entry["pageDiffSummaries"] = page_diff_summaries
            policies.append(policy_entry)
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
                    "durationMs": _resolve_duration_ms(item.duration_ms, item.started_at, item.finished_at, item.status),
                    "pairingState": getattr(item, "pairing_state", None) or "PAIRED",
                    "skipReason": item.skip_reason or "",
                    "errorMessage": item.error_message or "",
                    **({"diffPageCount": 0, "pageDiffSummaries": []} if redacted else {}),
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
        "reportMode": "redacted" if redacted else "standard",
        "redacted": bool(redacted),
        **({"redactionNotice": REDACTED_REPORT_NOTICE} if redacted else {}),
        "reportScope": CORE_MATRIX_REPORT_SCOPE if core_matrix_only else REPORT_SCOPE,
        "scopeRule": (
            REDACTED_REPORT_NOTICE
            if redacted
            else (CORE_MATRIX_REPORT_SCOPE_RULE if core_matrix_only else REPORT_SCOPE_RULE)
        ),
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
            "durationMs": _resolve_duration_ms(job.duration_ms, job.started_at, job.finished_at, job.status),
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

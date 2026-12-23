"""Selective comparison report push service: choose specific verification records or batch jobs
and deliver them via SMTP to chosen users and/or RBAC roles (using each user's mandatory bound email).
"""

from __future__ import annotations

import html as _html
import json
import re
import secrets
import smtplib
import socket
import ssl
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.batch import BatchJobFindingRow, BatchJobItemRow, BatchJobRow
from app.models.identity import UserRow
from app.models.records import VerificationRecordRow
from app.models.reliability import ReportPushLogRow
from app.services.alert_notify import (
    _format_smtp_dns_error,
    _smtp_from_row,
    normalize_smtp_host,
    resolve_mail_from,
    send_smtp_mail,
)
from app.services.audit_logs import record_audit_log
from app.services.auth import DEFAULT_ORG_NAME
from app.services.batch_report import build_batch_report
from app.services.final_verdict import evaluate_core_field_verdict
from app.services.notification_outbox import deliver_outbox_item, enqueue_notification
from app.services.rbac_policy import VALID_ROLES
from app.services.records import ApiError, assert_record_id, get_record
from app.services.report_export import build_batch_ledger_html, build_export_html, build_export_markdown
from app.services.workbench_settings import ensure_settings, public_alerts

_DEFAULT_SEND_SMTP_MAIL = send_smtp_mail

ROLE_LABELS_ZH: dict[str, str] = {
    "admin": "管理员 (Admin)",
    "reviewer": "复核员 (Reviewer)",
    "auditor": "审计员 (Auditor)",
    "viewer": "只读用户 (Viewer)",
}

ROLE_ORDER: tuple[str, ...] = ("admin", "reviewer", "auditor", "viewer")

REPORT_FORMAT_LABELS_ZH: dict[str, str] = {
    "html": "HTML 离线对比报告",
    "json": "JSON 标准源数据报告",
    "markdown": "Markdown 对比报告",
    "none": "无附件（仅正文摘要）",
}

ALLOWED_EXTRA_EMAIL_DOMAIN = "@ruiinsurance.com"
_EXTRA_CORP_EMAIL_RE = re.compile(r"^[a-z0-9._%+-]+@ruiinsurance\.com$")
_EXTRA_EMAIL_SPLIT_RE = re.compile(r"[,;，；\s]+")
MAX_EXTRA_EMAILS = 50
_BEIJING_TZ = timezone(timedelta(hours=8))
_PAGE_SHORTAGE_TOLERANCE = 2
_MISSING_PAGE_KEYWORDS = ("严重缺页", "缺失页面", "page_count_shortage")
_PUSH_CONSISTENCY_RULE = "仅以核心矩阵字段为准（所有核心字段一致即判定一致，缺页除外）"


def format_beijing_datetime(dt: datetime | None = None) -> str:
    """Format a datetime in Beijing Time (Asia/Shanghai, UTC+8) as YYYY-MM-DD HH:mm (24-hour)."""
    target = dt if dt is not None else datetime.now(timezone.utc)
    if target.tzinfo is None:
        target = target.replace(tzinfo=timezone.utc)
    return target.astimezone(_BEIJING_TZ).strftime("%Y-%m-%d %H:%M")


def _esc(val: Any) -> str:
    return _html.escape(str(val if val is not None else ""), quote=True)


def _status_badge_html(label: str, tone: str) -> str:
    palette = {
        "pass": ("#166534", "#f0fdf4", "#bbf7d0"),
        "fail": ("#991b1b", "#fef2f2", "#fecaca"),
        "warn": ("#92400e", "#fffbeb", "#fde68a"),
    }
    fg, bg, bd = palette.get(tone, ("#334155", "#f8fafc", "#cbd5e1"))
    return (
        f'<span style="display:inline-block;padding:2px 8px;font-size:12px;line-height:18px;'
        f'font-weight:600;color:{fg};background-color:{bg};border:1px solid {bd};'
        f'white-space:nowrap;">{_esc(label)}</span>'
    )


def build_push_email_html(
    *,
    report_type: str,
    title: str,
    kpi_items: list[tuple[str, str, str]],
    rows: list[dict[str, str]],
    note: str,
    report_format: str,
    attachment_names: list[str],
    target_scope: str,
    recipient_count: int,
    operator: str,
    pushed_at_bj: str,
) -> str:
    """Render Layout A HTML email body (table-based, 640px centered, 100% inline CSS, offline-safe)."""
    type_badge = "单份核验报告推送" if report_type == "verification_record" else "批量报告推送"
    col2_header = "保单号 / 产品名称" if report_type == "verification_record" else "批次名称 / 编号"
    col3_header = "核验结论" if report_type == "verification_record" else "状态 / 一致性"
    section_heading = "包含核验报告明细" if report_type == "verification_record" else "包含批量任务明细"

    kpi_cells: list[str] = []
    col_width = f"{100 // max(1, len(kpi_items))}%"
    for idx_k, (k_label, k_val, k_color) in enumerate(kpi_items):
        border_left = "border-left:1px solid #e2e8f0;" if idx_k > 0 else ""
        kpi_cells.append(
            f'<td width="{col_width}" style="padding:14px 12px;text-align:center;{border_left}'
            f'background-color:#f8fafc;vertical-align:top;">'
            f'<div style="font-size:12px;line-height:18px;color:#64748b;margin-bottom:4px;">{_esc(k_label)}</div>'
            f'<div style="font-size:20px;line-height:26px;font-weight:700;color:{k_color};'
            f'font-variant-numeric:tabular-nums;">{_esc(k_val)}</div>'
            f"</td>"
        )

    table_rows_html: list[str] = []
    for idx_r, row in enumerate(rows, start=1):
        bg = "#ffffff" if idx_r % 2 == 1 else "#f8fafc"
        sub = row.get("sub") or ""
        sub_html = (
            f'<div style="font-size:12px;line-height:18px;color:#64748b;margin-top:2px;">{_esc(sub)}</div>'
            if sub
            else ""
        )
        badge_html = _status_badge_html(row.get("badge") or "—", row.get("tone") or "neutral")
        table_rows_html.append(
            f'<tr style="background-color:{bg};">'
            f'<td style="padding:10px 8px;border-bottom:1px solid #e2e8f0;font-size:12px;'
            f'color:#64748b;text-align:center;vertical-align:top;font-variant-numeric:tabular-nums;">{idx_r}</td>'
            f'<td style="padding:10px 10px;border-bottom:1px solid #e2e8f0;font-size:13px;'
            f'color:#0f172a;vertical-align:top;word-break:break-all;">'
            f'<div style="font-weight:600;line-height:19px;">{_esc(row.get("name") or "—")}</div>{sub_html}'
            f"</td>"
            f'<td style="padding:10px 8px;border-bottom:1px solid #e2e8f0;vertical-align:top;">{badge_html}</td>'
            f'<td style="padding:10px 10px;border-bottom:1px solid #e2e8f0;font-size:12px;'
            f'line-height:18px;color:#334155;vertical-align:top;">{_esc(row.get("detail") or "—")}</td>'
            f"</tr>"
        )

    note_block = ""
    if note:
        safe_note = _esc(note).replace("\n", "<br/>")
        note_block = (
            '<tr><td style="padding:0 24px 16px 24px;">'
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            'style="border-collapse:collapse;background-color:#eff6ff;border:1px solid #bfdbfe;">'
            '<tr><td style="padding:12px 14px;font-size:13px;line-height:20px;color:#1e3a8a;">'
            f'<strong style="color:#1d4ed8;">推送附言：</strong>{safe_note}'
            "</td></tr></table></td></tr>"
        )

    attachment_block = ""
    if attachment_names:
        fmt_label = REPORT_FORMAT_LABELS_ZH.get(report_format, report_format)
        files_str = "、".join(attachment_names)
        attachment_block = (
            '<tr><td style="padding:0 24px 16px 24px;">'
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            'style="border-collapse:collapse;background-color:#f8fafc;border:1px solid #e2e8f0;">'
            '<tr><td style="padding:10px 14px;font-size:12px;line-height:18px;color:#475569;">'
            f'<strong style="color:#0f172a;">附件说明：</strong>已随信附带 {_esc(fmt_label)}（{_esc(files_str)}）'
            "</td></tr></table></td></tr>"
        )

    font_stack = "Inter,'PingFang SC','Microsoft YaHei','Helvetica Neue',Arial,sans-serif"
    return (
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"/>'
        '<meta name="viewport" content="width=device-width,initial-scale=1.0"/>'
        f"<title>{_esc(title)}</title></head>"
        f'<body style="margin:0;padding:0;background-color:#f1f5f9;font-family:{font_stack};color:#0f172a;">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="border-collapse:collapse;background-color:#f1f5f9;">'
        '<tr><td align="center" style="padding:24px 12px;">'
        '<table role="presentation" width="640" cellpadding="0" cellspacing="0" '
        'style="border-collapse:collapse;width:640px;max-width:100%;background-color:#ffffff;'
        'border:1px solid #cbd5e1;">'
        # Top 3px brand blue bar
        '<tr><td style="height:3px;line-height:3px;font-size:0;background-color:#2563eb;">&nbsp;</td></tr>'
        # Brand header
        '<tr><td style="padding:18px 24px;border-bottom:1px solid #e2e8f0;">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;">'
        "<tr>"
        '<td style="vertical-align:middle;">'
        '<span style="font-size:16px;font-weight:700;color:#0f172a;letter-spacing:0.02em;">瑞智核芯 • 智核比对</span>'
        '<span style="font-size:12px;color:#64748b;margin-left:8px;">IntelliDiff</span>'
        "</td>"
        '<td align="right" style="vertical-align:middle;">'
        '<span style="display:inline-block;padding:3px 10px;font-size:12px;line-height:18px;'
        'font-weight:600;color:#1d4ed8;background-color:#eff6ff;border:1px solid #bfdbfe;">'
        f"{_esc(type_badge)}</span>"
        "</td>"
        "</tr></table></td></tr>"
        # Title & consistency rule
        '<tr><td style="padding:20px 24px 14px 24px;">'
        f'<div style="font-size:18px;line-height:26px;font-weight:700;color:#0f172a;">{_esc(title)}</div>'
        f'<div style="font-size:12px;line-height:18px;color:#64748b;margin-top:6px;">判定口径：{_esc(_PUSH_CONSISTENCY_RULE)}</div>'
        "</td></tr>"
        # 4-col KPI strip
        '<tr><td style="padding:0 24px 20px 24px;">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="border-collapse:collapse;border:1px solid #cbd5e1;">'
        f"<tr>{''.join(kpi_cells)}</tr>"
        "</table></td></tr>"
        # Detail table
        '<tr><td style="padding:0 24px 18px 24px;">'
        f'<div style="font-size:13px;font-weight:700;color:#0f172a;margin-bottom:8px;">{_esc(section_heading)}</div>'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="border-collapse:collapse;border:1px solid #cbd5e1;">'
        '<thead><tr style="background-color:#f1f5f9;">'
        '<th width="36" style="padding:8px;border-bottom:1px solid #cbd5e1;font-size:12px;font-weight:600;color:#475569;text-align:center;">#</th>'
        f'<th style="padding:8px 10px;border-bottom:1px solid #cbd5e1;font-size:12px;font-weight:600;color:#475569;text-align:left;">{_esc(col2_header)}</th>'
        f'<th width="120" style="padding:8px;border-bottom:1px solid #cbd5e1;font-size:12px;font-weight:600;color:#475569;text-align:left;">{_esc(col3_header)}</th>'
        '<th width="180" style="padding:8px 10px;border-bottom:1px solid #cbd5e1;font-size:12px;font-weight:600;color:#475569;text-align:left;">差异与说明</th>'
        "</tr></thead>"
        f"<tbody>{''.join(table_rows_html)}</tbody>"
        "</table></td></tr>"
        f"{note_block}"
        f"{attachment_block}"
        # Footer
        '<tr><td style="padding:14px 24px 18px 24px;background-color:#f8fafc;border-top:1px solid #e2e8f0;'
        'font-size:12px;line-height:20px;color:#64748b;">'
        f'<div>推送范围：{_esc(target_scope)}（共 {recipient_count} 人）</div>'
        f'<div>推送操作人：{_esc(operator)} &nbsp;·&nbsp; 推送时间：{_esc(pushed_at_bj)}（北京时间）</div>'
        "</td></tr>"
        "</table></td></tr></table></body></html>"
    )


def _send_report_push_smtp(
    *,
    host: str,
    port: int,
    use_tls: bool,
    username: str,
    password: str,
    mail_from: str,
    recipients: list[str],
    subject: str,
    body: str,
    html_body: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
    message_id: str | None = None,
) -> None:
    """Send multipart/alternative (text + HTML) report push email; delegates if send_smtp_mail is monkeypatched."""
    if send_smtp_mail is not _DEFAULT_SEND_SMTP_MAIL:
        kwargs: dict[str, Any] = {
            "host": host,
            "port": port,
            "use_tls": use_tls,
            "username": username,
            "password": password,
            "mail_from": mail_from,
            "recipients": recipients,
            "subject": subject,
            "body": body,
        }
        if html_body:
            kwargs["html_body"] = html_body
        if message_id:
            kwargs["message_id"] = message_id
        if attachments:
            kwargs["attachments"] = attachments
        send_smtp_mail(**kwargs)
        return

    cleaned_host = normalize_smtp_host(host)
    if not cleaned_host:
        raise ApiError(400, "validation_error", "请填写 SMTP 主机")
    if not recipients:
        raise ApiError(400, "validation_error", "请至少添加一个收件人")
    resolved_from = resolve_mail_from(username=username, mail_from=mail_from)

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = resolved_from
    message["To"] = ", ".join(recipients)
    if message_id:
        message["Message-ID"] = message_id
    message.set_content(body)
    if html_body:
        message.add_alternative(html_body, subtype="html")

    for att in attachments or []:
        content = att.get("content")
        if content is None:
            continue
        if isinstance(content, str):
            content_bytes = content.encode(str(att.get("charset") or "utf-8"))
        else:
            content_bytes = bytes(content)
        message.add_attachment(
            content_bytes,
            maintype=str(att.get("maintype") or "application"),
            subtype=str(att.get("subtype") or "octet-stream"),
            filename=str(att.get("filename") or "attachment.bin"),
        )

    raw = message.as_bytes()
    context = ssl.create_default_context()
    try:
        if port == 465:
            with smtplib.SMTP_SSL(cleaned_host, port, context=context, timeout=30) as server:
                if username:
                    server.login(username, password)
                server.sendmail(resolved_from, recipients, raw)
            return

        with smtplib.SMTP(cleaned_host, port, timeout=30) as server:
            if use_tls:
                server.starttls(context=context)
            if username:
                server.login(username, password)
            server.sendmail(resolved_from, recipients, raw)
    except socket.gaierror as exc:
        raise _format_smtp_dns_error(cleaned_host, port, exc) from exc


def _has_page_count_shortage(old_page_count: Any, new_page_count: Any) -> bool:
    try:
        old_n = int(old_page_count or 0)
        new_n = int(new_page_count or 0)
    except (TypeError, ValueError):
        return False
    return old_n > 0 and new_n > 0 and (old_n - new_n) > _PAGE_SHORTAGE_TOLERANCE


def _is_missing_page_diff(item: dict[str, Any]) -> bool:
    if not isinstance(item, dict) or bool(item.get("exempted")):
        return False
    status = str(item.get("status") or "").strip().lower()
    if status == "exempted":
        return False

    dtype = str(item.get("diffType") or item.get("diff_type") or "").strip().lower()
    ev = item.get("evidence") if isinstance(item.get("evidence"), dict) else {}
    kind = str(ev.get("kind") or "").strip().lower()
    if dtype == "page_structure" and kind in {"page_count_shortage", "missing"}:
        return True

    pos = (
        item.get("positionJson")
        if isinstance(item.get("positionJson"), dict)
        else (item.get("position_json") if isinstance(item.get("position_json"), dict) else {})
    )
    pos_dtype = str(pos.get("engineDiffType") or pos.get("diffType") or "").strip().lower()
    pos_ev = pos.get("evidence") if isinstance(pos.get("evidence"), dict) else {}
    pos_kind = str(pos_ev.get("kind") or pos.get("kind") or "").strip().lower()
    if pos_dtype == "page_structure" and pos_kind in {"page_count_shortage", "missing"}:
        return True

    text_blob = " ".join(
        str(item.get(k) or "")
        for k in ("fieldLabel", "field_label", "label", "summary", "title", "reason", "basis")
    )
    return any(kw in text_blob for kw in _MISSING_PAGE_KEYWORDS)


def _record_has_missing_page(rec: dict[str, Any]) -> bool:
    if _has_page_count_shortage(rec.get("oldPdfPageCount"), rec.get("newPdfPageCount")):
        return True
    for key in ("compareDiffsSnapshot", "compareDiffs", "topDiffsSummary"):
        diffs = rec.get(key)
        if isinstance(diffs, list) and any(
            _is_missing_page_diff(d) for d in diffs if isinstance(d, dict)
        ):
            return True
    return False


def evaluate_push_record_consistency(rec: dict[str, Any]) -> dict[str, Any]:
    """Evaluate consistency for report push emails: core matrix fields only, except missing pages."""
    checks = rec.get("checksSnapshot") if isinstance(rec.get("checksSnapshot"), list) else []
    has_missing_page = _record_has_missing_page(rec)

    if checks:
        core_eval = evaluate_core_field_verdict(checks)
        core_consistent = bool(core_eval["consistent"])
        core_summary = core_eval.get("coreFieldSummary") or {}
        core_diff_count = int(core_summary.get("diff") or 0)
        core_total = int(core_summary.get("total") or 0)
    else:
        raw_verdict = str(rec.get("verdict") or "").strip().upper()
        core_consistent = raw_verdict in {"PASS", "CONSISTENT"}
        stats = rec.get("stats") if isinstance(rec.get("stats"), dict) else {}
        core_diff_count = 0 if core_consistent else int(stats.get("diffCount") or 0)
        core_total = 0

    is_consistent = bool(core_consistent and not has_missing_page)
    if is_consistent:
        label = "一致"
    elif core_consistent and has_missing_page:
        label = "不一致（缺页）"
    else:
        label = "不一致"

    return {
        "consistent": is_consistent,
        "label": label,
        "coreConsistent": core_consistent,
        "hasMissingPage": has_missing_page,
        "coreDiffCount": core_diff_count,
        "coreTotal": core_total,
    }


def _policy_has_missing_page(
    policy: dict[str, Any],
    *,
    findings: list[BatchJobFindingRow] | None = None,
    record_row: VerificationRecordRow | None = None,
) -> bool:
    if _has_page_count_shortage(policy.get("oldPageCount"), policy.get("newPageCount")):
        return True
    for reason in policy.get("verdictReasons") or []:
        r_txt = str(reason or "")
        if any(kw in r_txt for kw in _MISSING_PAGE_KEYWORDS) or "缺页" in r_txt:
            return True
    for f in findings or []:
        f_dict = {
            "status": getattr(f, "status", "open"),
            "fieldLabel": getattr(f, "field_label", ""),
            "basis": getattr(f, "basis", ""),
            "positionJson": getattr(f, "position_json", None),
        }
        if _is_missing_page_diff(f_dict):
            return True
    if record_row is not None:
        if _has_page_count_shortage(
            getattr(record_row, "old_pdf_page_count", 0),
            getattr(record_row, "new_pdf_page_count", 0),
        ):
            return True
        diffs = getattr(record_row, "compare_diffs_snapshot", None)
        if isinstance(diffs, list) and any(
            _is_missing_page_diff(d) for d in diffs if isinstance(d, dict)
        ):
            return True
    return False


def validate_extra_emails(raw_emails: list[str] | str | None) -> list[str]:
    """Validate optional ad-hoc corporate push emails strictly restricted to @ruiinsurance.com."""
    if raw_emails is None:
        return []
    tokens: list[str] = []
    if isinstance(raw_emails, str):
        tokens = [tok for tok in _EXTRA_EMAIL_SPLIT_RE.split(raw_emails.strip()) if tok]
    elif isinstance(raw_emails, list):
        for item in raw_emails:
            if not isinstance(item, str):
                raise ApiError(400, "validation_error", "推送邮箱列表项必须为字符串")
            tokens.extend(tok for tok in _EXTRA_EMAIL_SPLIT_RE.split(item.strip()) if tok)
    else:
        raise ApiError(400, "validation_error", "推送邮箱必须为邮箱数组或字符串")

    if not tokens:
        return []

    cleaned: list[str] = []
    seen: set[str] = set()
    invalid: list[str] = []
    for raw in tokens:
        em = raw.strip().lower()
        if not em:
            continue
        if len(em) > 200 or not _EXTRA_CORP_EMAIL_RE.fullmatch(em):
            invalid.append(raw.strip()[:80])
            continue
        if em not in seen:
            seen.add(em)
            cleaned.append(em)

    if invalid:
        raise ApiError(
            400,
            "validation_error",
            f"仅支持企业邮箱（{ALLOWED_EXTRA_EMAIL_DOMAIN}）推送，以下邮箱无效或非企业域名：{', '.join(invalid[:10])}",
        )
    if len(cleaned) > MAX_EXTRA_EMAILS:
        raise ApiError(
            400,
            "validation_error",
            f"单次最多填写 {MAX_EXTRA_EMAILS} 个企业推送邮箱",
        )
    return cleaned


def _get_configured_push_emails(session: Session, settings: Settings | None = None) -> list[str]:
    if settings is None:
        return []
    row = ensure_settings(session, settings)
    alerts = public_alerts(row)
    raw = alerts.get("pushEmails") or []
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw:
        em = str(item or "").strip().lower()
        if em and em not in seen:
            seen.add(em)
            cleaned.append(em)
    return cleaned

VERDICT_LABELS_ZH: dict[str, str] = {
    "PASS": "通过",
    "REVIEW_REQUIRED": "需人工复核",
    "INCOMPLETE": "核验不完整",
    "FAIL": "不一致",
}


def _iso_utc(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def serialize_push_log(row: ReportPushLogRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "reportType": row.report_type,
        "reportIds": list(row.report_ids_json or []),
        "reportTitles": list(row.report_titles_json or []),
        "targetRoles": list(row.target_roles_json or []),
        "targetUsernames": list(row.target_usernames_json or []),
        "resolvedRecipients": list(row.resolved_recipients_json or []),
        "reportFormat": row.report_format,
        "subject": row.subject,
        "note": row.note,
        "status": row.status,
        "errorMessage": row.error_message,
        "operator": row.operator,
        "createdAt": _iso_utc(row.created_at),
    }


def list_push_recipients(
    session: Session,
    *,
    is_admin: bool = False,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """List active users with bound emails, configured push emails, and per-role summary counts."""
    rows = list(
        session.scalars(
            select(UserRow)
            .where(UserRow.is_active.is_(True))
            .order_by(UserRow.role.asc(), UserRow.username.asc())
        ).all()
    )
    users: list[dict[str, Any]] = []
    role_buckets: dict[str, list[dict[str, Any]]] = {r: [] for r in ROLE_ORDER}
    for u in rows:
        email = (getattr(u, "email", "") or "").strip().lower()
        if not email:
            continue
        item = {
            "username": u.username,
            "email": email,
            "role": u.role,
            "roleLabel": ROLE_LABELS_ZH.get(u.role, u.role),
            "orgName": (u.org_name or "").strip() or DEFAULT_ORG_NAME,
        }
        users.append(item)
        if u.role in role_buckets:
            role_buckets[u.role].append(item)

    roles = [
        {
            "role": r,
            "label": ROLE_LABELS_ZH.get(r, r),
            "count": len(role_buckets[r]),
            "usernames": [x["username"] for x in role_buckets[r]],
        }
        for r in ROLE_ORDER
    ]
    configured_push_emails = _get_configured_push_emails(session, settings)
    return {
        "users": users,
        "roles": roles,
        "configuredPushEmails": configured_push_emails,
        "totalActiveUsers": len(users),
        "canUseExtraEmails": bool(is_admin),
        "allowedExtraEmailDomain": ALLOWED_EXTRA_EMAIL_DOMAIN,
    }


def resolve_target_recipients(
    session: Session,
    *,
    target_roles: list[str] | None = None,
    target_usernames: list[str] | None = None,
    push_emails: list[str] | None = None,
    extra_emails: list[str] | str | None = None,
    configured_push_emails: list[str] | None = None,
    is_admin: bool = False,
) -> tuple[list[str], list[str], list[str], list[dict[str, Any]]]:
    """Resolve union of selected roles, selected usernames, configured push emails, and (admin-only) @ruiinsurance.com push emails."""
    clean_roles: list[str] = []
    for raw_r in target_roles or []:
        r = str(raw_r or "").strip().lower()
        if not r:
            continue
        if r not in VALID_ROLES:
            raise ApiError(400, "validation_error", f"不支持的目标角色：{r}")
        if r not in clean_roles:
            clean_roles.append(r)

    clean_usernames: list[str] = []
    for raw_u in target_usernames or []:
        u = str(raw_u or "").strip()
        if u and u not in clean_usernames:
            clean_usernames.append(u)

    configured_set = {str(x or "").strip().lower() for x in (configured_push_emails or []) if str(x or "").strip()}
    selected_configured_emails: list[str] = []
    unconfigured_push_emails: list[str] = []
    for raw_pe in push_emails or []:
        em = str(raw_pe or "").strip().lower()
        if not em:
            continue
        if em in configured_set:
            if em not in selected_configured_emails:
                selected_configured_emails.append(em)
        else:
            unconfigured_push_emails.append(em)

    if unconfigured_push_emails and not is_admin:
        raise ApiError(
            403,
            "forbidden",
            "所选推送邮箱未在系统配置中登记，仅限管理员手动补充企业推送邮箱",
        )

    has_raw_extra = bool(
        (isinstance(extra_emails, str) and extra_emails.strip())
        or (isinstance(extra_emails, list) and any(str(x or "").strip() for x in extra_emails))
    )
    if has_raw_extra and not is_admin:
        raise ApiError(403, "forbidden", "仅限管理员可手动补充企业推送邮箱")
    clean_extra_emails = validate_extra_emails(extra_emails) if is_admin else []
    if unconfigured_push_emails and is_admin:
        for em in validate_extra_emails(unconfigured_push_emails):
            if em not in clean_extra_emails:
                clean_extra_emails.append(em)

    all_push_emails = list(dict.fromkeys([*selected_configured_emails, *clean_extra_emails]))

    if not clean_roles and not clean_usernames and not all_push_emails:
        raise ApiError(400, "validation_error", "请至少选择一位接收人员、一个接收角色或一个推送邮箱")

    rows = list(
        session.scalars(
            select(UserRow)
            .where(UserRow.is_active.is_(True))
            .order_by(UserRow.id.asc())
        ).all()
    )
    role_set = set(clean_roles)
    user_set = set(clean_usernames)

    resolved: list[dict[str, Any]] = []
    seen_emails: set[str] = set()
    for row in rows:
        matched_by_role = row.role in role_set
        matched_by_user = row.username in user_set
        if not (matched_by_role or matched_by_user):
            continue
        email = (getattr(row, "email", "") or "").strip().lower()
        if not email or email in seen_emails:
            continue
        seen_emails.add(email)
        resolved.append(
            {
                "username": row.username,
                "email": email,
                "role": row.role,
                "orgName": (row.org_name or "").strip() or DEFAULT_ORG_NAME,
                "matchedBy": (
                    "both"
                    if (matched_by_role and matched_by_user)
                    else ("role" if matched_by_role else "user")
                ),
            }
        )

    for em in selected_configured_emails:
        if em in seen_emails:
            continue
        seen_emails.add(em)
        resolved.append(
            {
                "username": "推送邮箱",
                "email": em,
                "role": "push_email",
                "orgName": "已配置推送邮箱",
                "matchedBy": "configured_push_email",
            }
        )

    for em in clean_extra_emails:
        if em in seen_emails:
            continue
        seen_emails.add(em)
        resolved.append(
            {
                "username": "推送邮箱",
                "email": em,
                "role": "push_email",
                "orgName": "指定推送邮箱",
                "matchedBy": "extra_email",
            }
        )

    if not resolved:
        raise ApiError(
            400,
            "validation_error",
            "所选角色、人员或推送邮箱下暂无有效收件地址",
        )
    return clean_roles, clean_usernames, all_push_emails, resolved


def _build_verification_reports_payload(
    session: Session,
    settings: Settings,
    *,
    report_ids: list[str],
    report_format: str,
) -> tuple[list[str], list[str], str, str, list[dict[str, Any]], dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for raw_id in report_ids[:50]:
        rid = str(raw_id or "").strip()
        if not rid:
            continue
        assert_record_id(rid)
        rec = get_record(session, rid, include_deleted=False)
        if rec is not None:
            records.append(rec)
    if not records:
        raise ApiError(404, "not_found", "未找到可推送的核验对比报告")

    resolved_ids = [str(r["id"]) for r in records]
    evaluated = [evaluate_push_record_consistency(r) for r in records]
    titles = [
        f"{r.get('policyNo') or r.get('documentKey') or r['id']}（{ev['label']}）"
        for r, ev in zip(records, evaluated)
    ]
    default_subject = (
        f"[IntelliDiff] 对比报告推送：{records[0].get('policyNo') or records[0].get('documentKey') or records[0]['id']}"
        if len(records) == 1
        else f"[IntelliDiff] 对比报告汇总推送（共 {len(records)} 份核验报告）"
    )
    html_title = (
        f"核验对比报告：{records[0].get('policyNo') or records[0].get('documentKey') or records[0]['id']}"
        if len(records) == 1
        else f"核验对比报告汇总（共 {len(records)} 份）"
    )

    lines = [
        "【系统】瑞智核芯 • 智核比对（IntelliDiff）",
        f"【类型】单份核验对比报告推送（共 {len(records)} 份）",
        f"【口径】{_PUSH_CONSISTENCY_RULE}",
        "",
        "包含报告清单：",
    ]
    html_rows: list[dict[str, str]] = []
    consistent_cnt = 0
    inconsistent_cnt = 0

    for idx, (rec, ev) in enumerate(zip(records, evaluated), start=1):
        key_label = str(rec.get("policyNo") or rec.get("documentKey") or rec["id"])
        prod = str(rec.get("productName") or "")
        missing_note = " | 存在缺页" if ev["hasMissingPage"] else ""
        if ev["consistent"]:
            consistent_cnt += 1
        else:
            inconsistent_cnt += 1
        lines.append(
            f"{idx}. {key_label}"
            + (f" | {prod}" if prod else "")
            + f" | 结论：{ev['label']} | 核心字段差异：{ev['coreDiffCount']}{missing_note}"
        )
        detail_bits = [f"核心字段差异 {ev['coreDiffCount']}"]
        if ev["hasMissingPage"]:
            detail_bits.append("存在缺页")
        html_rows.append(
            {
                "name": key_label,
                "sub": prod,
                "badge": ev["label"],
                "tone": "pass" if ev["consistent"] else "fail",
                "detail": " · ".join(detail_bits),
            }
        )

    total_cnt = len(records)
    pass_rate = (consistent_cnt / total_cnt * 100.0) if total_cnt > 0 else 0.0
    html_meta: dict[str, Any] = {
        "title": html_title,
        "kpiItems": [
            ("报告总数", str(total_cnt), "#0f172a"),
            ("一致", str(consistent_cnt), "#166534"),
            ("不一致", str(inconsistent_cnt), "#991b1b" if inconsistent_cnt > 0 else "#0f172a"),
            ("一致率", f"{pass_rate:.1f}%", "#1d4ed8"),
        ],
        "rows": html_rows,
    }

    attachments: list[dict[str, Any]] = []
    if report_format == "html":
        html_bytes = build_export_html(settings, records)
        attachments.append(
            {
                "filename": f"intellidiff_comparison_report_{len(records)}.html",
                "content": html_bytes,
                "maintype": "text",
                "subtype": "html",
                "charset": "utf-8",
            }
        )
    elif report_format == "json":
        json_payload = {
            "reportType": "verification_record",
            "count": len(records),
            "exportedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "records": records,
        }
        attachments.append(
            {
                "filename": f"intellidiff_comparison_report_{len(records)}.json",
                "content": json.dumps(json_payload, ensure_ascii=False, indent=2).encode("utf-8"),
                "maintype": "application",
                "subtype": "json",
                "charset": "utf-8",
            }
        )
    elif report_format == "markdown":
        md_bytes = build_export_markdown(records)
        attachments.append(
            {
                "filename": f"intellidiff_comparison_report_{len(records)}.md",
                "content": md_bytes,
                "maintype": "text",
                "subtype": "markdown",
                "charset": "utf-8",
            }
        )

    return resolved_ids, titles, default_subject, "\n".join(lines), attachments, html_meta


def _build_batch_reports_payload(
    session: Session,
    settings: Settings,
    *,
    report_ids: list[str],
    report_format: str,
) -> tuple[list[str], list[str], str, str, list[dict[str, Any]], dict[str, Any]]:
    jobs: list[BatchJobRow] = []
    for raw_id in report_ids[:20]:
        jid = str(raw_id or "").strip()
        if not jid:
            continue
        job = session.get(BatchJobRow, jid)
        if job is not None:
            jobs.append(job)
    if not jobs:
        raise ApiError(404, "not_found", "未找到可推送的批量任务对比报告")

    resolved_ids = [j.id for j in jobs]
    titles: list[str] = []
    lines = [
        "【系统】瑞智核芯 • 智核比对（IntelliDiff）",
        f"【类型】批量任务对比报告推送（共 {len(jobs)} 个批次）",
        f"【口径】{_PUSH_CONSISTENCY_RULE}",
        "",
        "包含批次清单：",
    ]
    attachments: list[dict[str, Any]] = []
    html_rows: list[dict[str, str]] = []
    agg_compared = 0
    agg_consistent = 0
    agg_inconsistent = 0

    for idx, job in enumerate(jobs, start=1):
        items = list(
            session.scalars(
                select(BatchJobItemRow)
                .where(BatchJobItemRow.job_id == job.id)
                .order_by(BatchJobItemRow.policy_no)
            ).all()
        )
        report = build_batch_report(session, job, items=items, settings=settings)
        summary = report.get("summary") if isinstance(report.get("summary"), dict) else {}
        policies = [p for p in (report.get("policies") or []) if isinstance(p, dict)]

        item_ids = [item.id for item in items if item.status == "SUCCESS"]
        findings_by_item: dict[str, list[BatchJobFindingRow]] = {}
        if item_ids:
            for frow in session.scalars(
                select(BatchJobFindingRow).where(BatchJobFindingRow.item_id.in_(item_ids))
            ).all():
                findings_by_item.setdefault(frow.item_id, []).append(frow)

        rec_ids = [
            str(p.get("verificationRecordId") or "")
            for p in policies
            if p.get("verificationRecordId")
        ]
        rec_rows_by_id: dict[str, VerificationRecordRow] = {}
        if rec_ids:
            for rrow in session.scalars(
                select(VerificationRecordRow).where(VerificationRecordRow.id.in_(rec_ids))
            ).all():
                rec_rows_by_id[rrow.id] = rrow

        total_pol = int(summary.get("totalPolicies") or len(items))
        compared_pol = 0
        consistent_pol = 0
        inconsistent_pol = 0
        missing_page_pol = 0
        for pol in policies:
            if str(pol.get("executionStatus") or "").strip().upper() != "SUCCESS":
                continue
            compared_pol += 1
            core_v = str(pol.get("coreFieldVerdict") or "").strip().upper()
            core_diff = int((pol.get("coreFieldSummary") or {}).get("diff") or 0)
            core_consistent = (core_v == "PASS") if core_v else (core_diff == 0)
            missing_page = _policy_has_missing_page(
                pol,
                findings=findings_by_item.get(str(pol.get("itemId") or ""), []),
                record_row=rec_rows_by_id.get(str(pol.get("verificationRecordId") or "")),
            )
            if missing_page:
                missing_page_pol += 1
            if core_consistent and not missing_page:
                consistent_pol += 1
            else:
                inconsistent_pol += 1

        agg_compared += compared_pol
        agg_consistent += consistent_pol
        agg_inconsistent += inconsistent_pol

        pass_rate = (consistent_pol / compared_pol * 100.0) if compared_pol > 0 else 0.0
        label = (job.name or job.id).strip()
        titles.append(f"{label}（{job.id}）")
        lines.append(
            f"{idx}. {label} ({job.id}) | 状态：{job.status} | "
            f"保单 {total_pol} 份（已比对 {compared_pol} / 一致 {consistent_pol} / 非一致 {inconsistent_pol}，通过率 {pass_rate:.1f}%）"
        )
        if compared_pol == 0:
            row_badge, row_tone = str(job.status or "待处理"), "warn"
        elif inconsistent_pol == 0:
            row_badge, row_tone = "全部一致", "pass"
        else:
            row_badge, row_tone = f"非一致 {inconsistent_pol} 份", "fail"
        detail_text = f"共 {total_pol} 份 · 已比对 {compared_pol} / 一致 {consistent_pol}（{pass_rate:.1f}%）"
        if missing_page_pol > 0:
            detail_text += f" · 缺页 {missing_page_pol} 份"
        html_rows.append(
            {
                "name": label,
                "sub": f"{job.id} · 状态：{job.status}",
                "badge": row_badge,
                "tone": row_tone,
                "detail": detail_text,
            }
        )

        if report_format == "json":
            safe_id = "".join(ch for ch in job.id if ch.isalnum() or ch in {"-", "_"}) or "batch"
            attachments.append(
                {
                    "filename": f"batch-report-{safe_id}.json",
                    "content": json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8"),
                    "maintype": "application",
                    "subtype": "json",
                    "charset": "utf-8",
                }
            )
        elif report_format == "html":
            from sqlalchemy.orm import defer

            from app.services.records import _resolved_verify_engine

            safe_id = "".join(ch for ch in job.id if ch.isalnum() or ch in {"-", "_"}) or "batch"
            ledger_report = build_batch_report(
                session,
                job,
                items=items,
                settings=settings,
                core_matrix_only=True,
            )
            ledger_rec_ids = [
                str(p.get("verificationRecordId") or "")
                for p in (ledger_report.get("policies") or [])
                if isinstance(p, dict) and p.get("verificationRecordId")
            ]
            records_by_id: dict[str, dict[str, Any]] = {}
            if ledger_rec_ids:
                rec_rows = list(
                    session.scalars(
                        select(VerificationRecordRow)
                        .where(VerificationRecordRow.id.in_(ledger_rec_ids))
                        .options(
                            defer(VerificationRecordRow.compare_diffs_snapshot),
                            defer(VerificationRecordRow.v31_contract_json),
                        )
                    ).all()
                )
                for rrow in rec_rows:
                    records_by_id[rrow.id] = {
                        "id": rrow.id,
                        "reviewer": rrow.reviewer,
                        "verifyEngine": _resolved_verify_engine(rrow),
                        "roundNo": int(getattr(rrow, "round_no", None) or 1),
                        "checksSnapshot": list(rrow.checks_snapshot or []),
                    }
            html_bytes = build_batch_ledger_html(
                settings,
                ledger_report,
                records_by_id=records_by_id,
            )
            attachments.append(
                {
                    "filename": f"batch-report-{safe_id}.html",
                    "content": html_bytes,
                    "maintype": "text",
                    "subtype": "html",
                    "charset": "utf-8",
                }
            )

    default_subject = (
        f"[IntelliDiff] 批量对比报告推送：{jobs[0].name or jobs[0].id}"
        if len(jobs) == 1
        else f"[IntelliDiff] 批量对比报告汇总推送（共 {len(jobs)} 个批次）"
    )
    html_title = (
        (jobs[0].name or jobs[0].id).strip()
        if len(jobs) == 1
        else f"批量对比报告汇总（共 {len(jobs)} 个批次）"
    )
    agg_rate = (agg_consistent / agg_compared * 100.0) if agg_compared > 0 else 0.0
    html_meta: dict[str, Any] = {
        "title": html_title,
        "kpiItems": [
            ("已比对", str(agg_compared), "#0f172a"),
            ("一致", str(agg_consistent), "#166534"),
            ("非一致", str(agg_inconsistent), "#991b1b" if agg_inconsistent > 0 else "#0f172a"),
            ("一致率", f"{agg_rate:.1f}%", "#1d4ed8"),
        ],
        "rows": html_rows,
    }
    return resolved_ids, titles, default_subject, "\n".join(lines), attachments, html_meta


def push_comparison_reports(
    session: Session,
    settings: Settings,
    *,
    report_type: str,
    report_ids: list[str],
    target_roles: list[str] | None = None,
    target_usernames: list[str] | None = None,
    push_emails: list[str] | None = None,
    extra_emails: list[str] | str | None = None,
    is_admin: bool = False,
    report_format: str | None = None,
    custom_subject: str | None = None,
    note: str | None = None,
    operator: str = "system",
) -> dict[str, Any]:
    """Selectively push chosen comparison reports via SMTP to chosen users, roles, and/or push emails."""
    rtype = (report_type or "").strip().lower()
    if rtype not in {"verification_record", "batch_job"}:
        raise ApiError(400, "validation_error", "reportType 必须为 verification_record 或 batch_job")
    if not isinstance(report_ids, list) or not [str(x).strip() for x in report_ids if str(x).strip()]:
        raise ApiError(400, "validation_error", "请至少选择一份要推送的对比报告")

    default_fmt = "html"
    fmt = (report_format or default_fmt).strip().lower()
    if fmt == "summary":
        fmt = "none"
    allowed_formats = {"html", "json", "none", "markdown"} if rtype == "verification_record" else {"html", "json", "none"}
    if fmt not in allowed_formats:
        raise ApiError(
            400,
            "validation_error",
            f"当前报告类型不支持格式 {fmt}，可选：html / json / none",
        )

    configured_push_emails = _get_configured_push_emails(session, settings)
    clean_roles, clean_usernames, clean_push_emails, resolved_recipients = resolve_target_recipients(
        session,
        target_roles=target_roles,
        target_usernames=target_usernames,
        push_emails=push_emails,
        extra_emails=extra_emails,
        configured_push_emails=configured_push_emails,
        is_admin=is_admin,
    )

    if rtype == "verification_record":
        resolved_ids, titles, default_subject, body_core, attachments, html_meta = _build_verification_reports_payload(
            session,
            settings,
            report_ids=report_ids,
            report_format=fmt,
        )
    else:
        resolved_ids, titles, default_subject, body_core, attachments, html_meta = _build_batch_reports_payload(
            session,
            settings,
            report_ids=report_ids,
            report_format=fmt,
        )

    subject = (custom_subject or "").strip()[:300] or default_subject[:300]
    clean_note = (note or "").strip()[:1000]
    recipient_emails = [r["email"] for r in resolved_recipients]
    now = datetime.now(timezone.utc)
    pushed_at_bj = format_beijing_datetime(now)

    body_parts = [body_core]
    if clean_note:
        body_parts.extend(["", f"推送附言：{clean_note}"])
    role_names = [ROLE_LABELS_ZH.get(r, r) for r in clean_roles]
    target_desc_bits: list[str] = []
    if role_names:
        target_desc_bits.append("角色：" + "、".join(role_names))
    if clean_usernames:
        target_desc_bits.append("指定账号：" + "、".join(clean_usernames))
    if clean_push_emails:
        target_desc_bits.append("推送邮箱：" + "、".join(clean_push_emails))
    target_scope_str = "；".join(target_desc_bits)
    body_parts.extend(
        [
            "",
            f"推送范围：{target_scope_str}（共 {len(recipient_emails)} 人）",
            f"推送操作人：{operator}",
            f"推送时间：{pushed_at_bj}（北京时间）",
        ]
    )
    body = "\n".join(body_parts)
    html_body = build_push_email_html(
        report_type=rtype,
        title=str(html_meta.get("title") or subject),
        kpi_items=list(html_meta.get("kpiItems") or []),
        rows=list(html_meta.get("rows") or []),
        note=clean_note,
        report_format=fmt,
        attachment_names=[str(a.get("filename") or "") for a in attachments if a.get("filename")],
        target_scope=target_scope_str,
        recipient_count=len(recipient_emails),
        operator=operator,
        pushed_at_bj=pushed_at_bj,
    )

    row = ensure_settings(session, settings)
    cfg = _smtp_from_row(row)

    push_id = f"PUSH-{secrets.token_hex(6).upper()}"
    log_row = ReportPushLogRow(
        id=push_id,
        report_type=rtype,
        report_ids_json=resolved_ids,
        report_titles_json=titles,
        target_roles_json=clean_roles,
        target_usernames_json=clean_usernames,
        resolved_recipients_json=resolved_recipients,
        report_format=fmt,
        subject=subject,
        note=clean_note,
        status="SENT",
        error_message="",
        operator=operator[:120],
        created_at=now,
    )

    outbox_row = None
    stable_message_id: str | None = None
    try:
        outbox_row, _ = enqueue_notification(
            session,
            idempotency_key=f"report_push:{push_id}",
            event_type="report_push",
            target_type=rtype,
            target_id=",".join(resolved_ids)[:128],
            payload={
                "pushId": push_id,
                "reportType": rtype,
                "reportIds": resolved_ids,
                "subject": subject,
                "recipients": recipient_emails,
            },
            created_by=operator,
        )
        stable_message_id = outbox_row.message_id
    except Exception:  # noqa: BLE001
        outbox_row = None

    try:
        mail_kwargs: dict[str, Any] = {
            "host": cfg["smtpHost"],
            "port": cfg["smtpPort"],
            "use_tls": cfg["smtpUseTls"],
            "username": cfg["smtpUsername"],
            "password": cfg["smtpPassword"],
            "mail_from": resolve_mail_from(username=cfg["smtpUsername"]),
            "recipients": recipient_emails,
            "subject": subject,
            "body": body,
            "html_body": html_body,
        }
        if stable_message_id:
            mail_kwargs["message_id"] = stable_message_id
        if attachments:
            mail_kwargs["attachments"] = attachments

        if outbox_row is not None and outbox_row.status in {"PENDING", "RETRY_WAIT"}:
            outbox_row.status = "SENDING"
            outbox_row.lease_owner = "report-push-sync"
            outbox_row.attempt_count = int(outbox_row.attempt_count or 0) + 1
            session.flush()
            captured_error: list[BaseException] = []

            def _send_once(_r: Any) -> None:
                try:
                    _send_report_push_smtp(**mail_kwargs)
                except BaseException as exc:
                    captured_error.append(exc)
                    raise

            res = deliver_outbox_item(
                session,
                outbox_row.id,
                worker_id="report-push-sync",
                sender_fn=_send_once,
            )
            if not res.get("delivered"):
                if captured_error and isinstance(captured_error[0], ApiError):
                    raise captured_error[0]
                raise RuntimeError(str(res.get("error") or "SMTP 推送失败"))
        else:
            _send_report_push_smtp(**mail_kwargs)
    except ApiError as exc:
        log_row.status = "FAILED"
        log_row.error_message = str(exc.message)[:500]
        session.add(log_row)
        record_audit_log(
            session,
            operator=operator,
            action="REPORT_PUSH",
            target_type=rtype,
            target_id=push_id,
            detail={
                "ok": False,
                "reportCount": len(resolved_ids),
                "recipientCount": len(recipient_emails),
                "targetRoles": clean_roles,
                "targetUsernames": clean_usernames,
                "pushEmails": clean_push_emails,
                "error": log_row.error_message,
            },
        )
        session.commit()
        raise
    except Exception as exc:  # noqa: BLE001
        log_row.status = "FAILED"
        log_row.error_message = str(exc)[:500]
        session.add(log_row)
        record_audit_log(
            session,
            operator=operator,
            action="REPORT_PUSH",
            target_type=rtype,
            target_id=push_id,
            detail={
                "ok": False,
                "reportCount": len(resolved_ids),
                "recipientCount": len(recipient_emails),
                "targetRoles": clean_roles,
                "targetUsernames": clean_usernames,
                "pushEmails": clean_push_emails,
                "error": log_row.error_message,
            },
        )
        session.commit()
        raise ApiError(502, "smtp_error", f"对比报告推送失败：{exc}") from exc

    session.add(log_row)
    record_audit_log(
        session,
        operator=operator,
        action="REPORT_PUSH",
        target_type=rtype,
        target_id=push_id,
        detail={
            "ok": True,
            "reportCount": len(resolved_ids),
            "reportIds": resolved_ids[:20],
            "recipientCount": len(recipient_emails),
            "targetRoles": clean_roles,
            "targetUsernames": clean_usernames,
            "pushEmails": clean_push_emails,
            "format": fmt,
            "subject": subject[:200],
        },
    )
    session.flush()
    return {
        "ok": True,
        "pushLog": serialize_push_log(log_row),
        "reportCount": len(resolved_ids),
        "recipientCount": len(recipient_emails),
        "recipients": resolved_recipients,
    }


def list_report_push_logs(
    session: Session,
    *,
    report_type: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    stmt = select(ReportPushLogRow).order_by(ReportPushLogRow.created_at.desc())
    if report_type and report_type.strip().lower() in {"verification_record", "batch_job"}:
        stmt = stmt.where(ReportPushLogRow.report_type == report_type.strip().lower())
    rows = list(session.scalars(stmt.limit(max(1, min(200, int(limit or 50))))).all())
    return [serialize_push_log(r) for r in rows]

"""Selective comparison report push service: choose specific verification records or batch jobs
and deliver them via SMTP to chosen users and/or RBAC roles (using each user's mandatory bound email).
"""

from __future__ import annotations

import json
import secrets
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.batch import BatchJobItemRow, BatchJobRow
from app.models.identity import UserRow
from app.models.reliability import ReportPushLogRow
from app.services.alert_notify import _smtp_from_row, resolve_mail_from, send_smtp_mail
from app.services.audit_logs import record_audit_log
from app.services.auth import DEFAULT_ORG_NAME
from app.services.batch_report import build_batch_report
from app.services.notification_outbox import deliver_outbox_item, enqueue_notification
from app.services.rbac_policy import VALID_ROLES
from app.services.records import ApiError, assert_record_id, get_record
from app.services.report_export import build_export_html, build_export_markdown
from app.services.workbench_settings import ensure_settings

ROLE_LABELS_ZH: dict[str, str] = {
    "admin": "管理员 (Admin)",
    "reviewer": "复核员 (Reviewer)",
    "auditor": "审计员 (Auditor)",
    "viewer": "只读用户 (Viewer)",
}

ROLE_ORDER: tuple[str, ...] = ("admin", "reviewer", "auditor", "viewer")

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


def list_push_recipients(session: Session) -> dict[str, Any]:
    """List active users with bound emails and per-role summary counts for selective report push."""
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
    return {
        "users": users,
        "roles": roles,
        "totalActiveUsers": len(users),
    }


def resolve_target_recipients(
    session: Session,
    *,
    target_roles: list[str] | None = None,
    target_usernames: list[str] | None = None,
) -> tuple[list[str], list[str], list[dict[str, Any]]]:
    """Resolve union of selected roles and selected usernames into deduplicated active recipients."""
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

    if not clean_roles and not clean_usernames:
        raise ApiError(400, "validation_error", "请至少选择一位接收人员或一个接收角色")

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

    if not resolved:
        raise ApiError(
            400,
            "validation_error",
            "所选角色或人员下暂无启用且已绑定有效邮箱的接收账号",
        )
    return clean_roles, clean_usernames, resolved


def _build_verification_reports_payload(
    session: Session,
    settings: Settings,
    *,
    report_ids: list[str],
    report_format: str,
) -> tuple[list[str], list[str], str, str, list[dict[str, Any]]]:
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
    titles = [
        f"{r.get('policyNo') or r.get('documentKey') or r['id']}（{VERDICT_LABELS_ZH.get(str(r.get('verdict') or ''), str(r.get('verdict') or '—'))}）"
        for r in records
    ]
    default_subject = (
        f"[IntelliDiff] 对比报告推送：{records[0].get('policyNo') or records[0].get('documentKey') or records[0]['id']}"
        if len(records) == 1
        else f"[IntelliDiff] 对比报告汇总推送（共 {len(records)} 份核验报告）"
    )

    lines = [
        "【系统】瑞智核芯 • 智核比对（IntelliDiff）",
        f"【类型】单份核验对比报告推送（共 {len(records)} 份）",
        "",
        "包含报告清单：",
    ]
    for idx, rec in enumerate(records, start=1):
        stats = rec.get("stats") if isinstance(rec.get("stats"), dict) else {}
        verdict = str(rec.get("verdict") or "—")
        verdict_zh = VERDICT_LABELS_ZH.get(verdict, verdict)
        key_label = rec.get("policyNo") or rec.get("documentKey") or rec["id"]
        prod = rec.get("productName") or ""
        diff_cnt = int(stats.get("diffCount") or 0)
        blocker_cnt = int(stats.get("blockerCount") or 0)
        lines.append(
            f"{idx}. {key_label}"
            + (f" | {prod}" if prod else "")
            + f" | 结论：{verdict_zh} ({verdict}) | 差异：{diff_cnt}（致命 {blocker_cnt}）"
        )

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

    return resolved_ids, titles, default_subject, "\n".join(lines), attachments


def _build_batch_reports_payload(
    session: Session,
    settings: Settings,
    *,
    report_ids: list[str],
    report_format: str,
) -> tuple[list[str], list[str], str, str, list[dict[str, Any]]]:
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
        "",
        "包含批次清单：",
    ]
    attachments: list[dict[str, Any]] = []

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
        total_pol = int(summary.get("totalPolicies") or len(items))
        compared_pol = int(summary.get("comparedPolicies") or 0)
        consistent_pol = int(summary.get("consistentPolicies") or 0)
        inconsistent_pol = int(summary.get("inconsistentPolicies") or 0)
        pass_rate = (consistent_pol / compared_pol * 100.0) if compared_pol > 0 else 0.0
        label = (job.name or job.id).strip()
        titles.append(f"{label}（{job.id}）")
        lines.append(
            f"{idx}. {label} ({job.id}) | 状态：{job.status} | "
            f"保单 {total_pol} 份（已比对 {compared_pol} / 一致 {consistent_pol} / 非一致 {inconsistent_pol}，通过率 {pass_rate:.1f}%）"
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

    default_subject = (
        f"[IntelliDiff] 批量对比报告推送：{jobs[0].name or jobs[0].id}"
        if len(jobs) == 1
        else f"[IntelliDiff] 批量对比报告汇总推送（共 {len(jobs)} 个批次）"
    )
    return resolved_ids, titles, default_subject, "\n".join(lines), attachments


def push_comparison_reports(
    session: Session,
    settings: Settings,
    *,
    report_type: str,
    report_ids: list[str],
    target_roles: list[str] | None = None,
    target_usernames: list[str] | None = None,
    report_format: str | None = None,
    custom_subject: str | None = None,
    note: str | None = None,
    operator: str = "system",
) -> dict[str, Any]:
    """Selectively push chosen comparison reports via SMTP to chosen users and/or roles."""
    rtype = (report_type or "").strip().lower()
    if rtype not in {"verification_record", "batch_job"}:
        raise ApiError(400, "validation_error", "reportType 必须为 verification_record 或 batch_job")
    if not isinstance(report_ids, list) or not [str(x).strip() for x in report_ids if str(x).strip()]:
        raise ApiError(400, "validation_error", "请至少选择一份要推送的对比报告")

    default_fmt = "html" if rtype == "verification_record" else "json"
    fmt = (report_format or default_fmt).strip().lower()
    allowed_formats = {"html", "markdown", "summary"} if rtype == "verification_record" else {"json", "summary"}
    if fmt not in allowed_formats:
        raise ApiError(
            400,
            "validation_error",
            f"当前报告类型不支持格式 {fmt}，可选：{' / '.join(sorted(allowed_formats))}",
        )

    clean_roles, clean_usernames, resolved_recipients = resolve_target_recipients(
        session,
        target_roles=target_roles,
        target_usernames=target_usernames,
    )

    if rtype == "verification_record":
        resolved_ids, titles, default_subject, body_core, attachments = _build_verification_reports_payload(
            session,
            settings,
            report_ids=report_ids,
            report_format=fmt,
        )
    else:
        resolved_ids, titles, default_subject, body_core, attachments = _build_batch_reports_payload(
            session,
            settings,
            report_ids=report_ids,
            report_format=fmt,
        )

    subject = (custom_subject or "").strip()[:300] or default_subject[:300]
    clean_note = (note or "").strip()[:1000]
    recipient_emails = [r["email"] for r in resolved_recipients]

    body_parts = [body_core]
    if clean_note:
        body_parts.extend(["", f"推送附言：{clean_note}"])
    role_names = [ROLE_LABELS_ZH.get(r, r) for r in clean_roles]
    target_desc_bits: list[str] = []
    if role_names:
        target_desc_bits.append("角色：" + "、".join(role_names))
    if clean_usernames:
        target_desc_bits.append("指定账号：" + "、".join(clean_usernames))
    body_parts.extend(
        [
            "",
            f"推送范围：{'；'.join(target_desc_bits)}（共 {len(recipient_emails)} 人）",
            f"推送操作人：{operator}",
            f"推送时间：{datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')}",
        ]
    )
    body = "\n".join(body_parts)

    row = ensure_settings(session, settings)
    cfg = _smtp_from_row(row)

    push_id = f"PUSH-{secrets.token_hex(6).upper()}"
    now = datetime.now(timezone.utc)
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
            res = deliver_outbox_item(
                session,
                outbox_row.id,
                worker_id="report-push-sync",
                sender_fn=lambda _r: send_smtp_mail(**mail_kwargs),
            )
            if not res.get("delivered"):
                raise RuntimeError(str(res.get("error") or "SMTP 推送失败"))
        else:
            send_smtp_mail(**mail_kwargs)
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

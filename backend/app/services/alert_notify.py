from __future__ import annotations

import logging
import re
import smtplib
import socket
import ssl
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.batch import BatchJobItemRow, BatchJobRow
from app.models.workbench_settings import WorkbenchSettingsRow
from app.services.records import ApiError
from app.services.workbench_settings import (
    DEFAULT_ALERTS,
    ensure_settings,
    public_alerts,
    record_alert_result,
)

logger = logging.getLogger(__name__)

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_INVISIBLE_WS = re.compile(r"[\s\u3000\u200b\u200c\u200d\ufeff]+")


def normalize_smtp_host(raw_host: str | None) -> str:
    """Clean pasted SMTP host strings without altering valid hostnames or IPv4/IPv6 literals."""
    cleaned = _INVISIBLE_WS.sub("", str(raw_host or ""))
    if not cleaned:
        return ""
    if "://" in cleaned:
        parsed = urlsplit(cleaned)
        if parsed.hostname:
            return parsed.hostname
    # Strip trailing path/query if pasted without scheme (e.g. smtp.corp.com/relay)
    cleaned = re.split(r"[/?#]", cleaned, maxsplit=1)[0]
    if cleaned.startswith("["):
        end = cleaned.find("]")
        if end != -1:
            return cleaned[1:end]
    # Strip single trailing :port suffix for plain hostnames/IPv4 (preserve multi-colon IPv6 literals)
    if cleaned.count(":") == 1:
        host_part, port_part = cleaned.rsplit(":", 1)
        if host_part and port_part.isdigit():
            cleaned = host_part
    return cleaned


def _format_smtp_dns_error(host: str, port: int, exc: socket.gaierror) -> ApiError:
    return ApiError(
        502,
        "smtp_dns_error",
        f"无法解析 SMTP 主机「{host}:{port}」（{exc}）。"
        "请前往「系统设置 → 通知与告警」确认 SMTP 主机名或 IP 正确（勿包含协议或端口），"
        "并检查服务器 DNS（/etc/resolv.conf）或 /etc/hosts 解析。",
    )

LEVEL_LABELS = {
    "P1": "紧急",
    "P2": "关注",
    "P3": "恢复",
}

STATE_KEY_SCHEDULE = "schedule_trigger_failed"
STATE_KEY_PAIRING = "pairing_backlog"


def validate_email(value: str) -> str:
    cleaned = (value or "").strip()
    if not cleaned or len(cleaned) > 200 or not _EMAIL.match(cleaned):
        raise ApiError(400, "validation_error", f"邮箱不合法：{value}")
    return cleaned


def resolve_mail_from(*, username: str, mail_from: str = "") -> str:
    """发件人由系统决定：优先 SMTP 账号（须为邮箱），不再要求用户单独填写。"""
    for candidate in (username, mail_from):
        value = (candidate or "").strip()
        if value and _EMAIL.match(value):
            return value
    raise ApiError(400, "validation_error", "SMTP 账号须为可用的发件邮箱")


def _format_attachment_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes / (1024 * 1024):.2f} MB"


def send_smtp_mail(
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
    attachments: list[dict[str, Any]] | None = None,
    message_id: str | None = None,
) -> None:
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

    for att in attachments or []:
        filename = str(att.get("filename") or "").strip()
        if (
            not filename
            or "\r" in filename
            or "\n" in filename
            or "/" in filename
            or "\\" in filename
            or ".." in filename
        ):
            raise ApiError(400, "validation_error", f"附件文件名不合法：{filename!r}")
        content = att.get("content")
        if not isinstance(content, (bytes, bytearray)) or len(content) == 0:
            raise ApiError(400, "validation_error", f"附件内容为空或损坏：{filename}")
        maintype = str(att.get("maintype") or "application").strip() or "application"
        subtype = str(att.get("subtype") or "json").strip() or "json"
        charset = str(att.get("charset") or "utf-8").strip()
        message.add_attachment(
            bytes(content),
            maintype=maintype,
            subtype=subtype,
            filename=filename,
        )
        if charset:
            parts = message.get_payload()
            if isinstance(parts, list) and parts:
                parts[-1].set_param("charset", charset)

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


def build_alert_message(
    *,
    level: str,
    category: str,
    summary: str,
    facts: dict[str, str],
    actions: list[str],
    event: str,
    job_id: str | None = None,
) -> tuple[str, str]:
    level_key = (level or "P1").upper()
    level_label = LEVEL_LABELS.get(level_key, level_key)
    short_job = ""
    if job_id:
        short_job = job_id if len(job_id) <= 24 else f"{job_id[:20]}…"
    subject_bits = [f"[IntelliDiff][{level_key}]", category]
    if short_job:
        subject_bits.append(f"· {short_job}")
    subject = " ".join(subject_bits)

    lines = [
        f"【级别】{level_key} {level_label} | 【类别】{category}",
        "【系统】瑞智核芯 • 智核比对（IntelliDiff）",
        "",
        f"摘要：{summary}",
        "",
        "关键信息",
    ]
    for key, value in facts.items():
        if value is None or value == "":
            continue
        lines.append(f"- {key}：{value}")
    lines.append("")
    lines.append("建议处理")
    for index, action in enumerate(actions, start=1):
        lines.append(f"{index}. {action}")
    lines.append("")
    stamp = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    trace = f"追踪：event={event}"
    if job_id:
        trace += f"；job_id={job_id}"
    trace += f"；occurred_at={stamp}"
    lines.append(trace)
    return subject, "\n".join(lines)


def build_job_alert_message(
    *,
    job_id: str,
    status: str,
    success: int,
    failed: int,
    interrupted: int,
    skipped: int,
    blocker_policies: list[str],
    include_errors: bool,
    include_blockers: bool,
    waiting_pair: int = 0,
    consistent_policies: int | None = None,
    inconsistent_policies: int | None = None,
    incomplete_policies: list[str] | None = None,
    review_policies: list[str] | None = None,
    alert_level: str = "P1",
    attachment_summary: dict[str, Any] | None = None,
) -> tuple[str, str]:
    inc_list = list(incomplete_policies or [])
    rev_list = list(review_policies or [])
    fail_only = [p for p in blocker_policies if p not in set(inc_list)]
    resolved_level = (alert_level or "P1").upper()

    tags: list[str] = []
    if include_errors:
        tags.append("失败/中断")
    if include_blockers and fail_only:
        tags.append("最终裁决不一致")
    if include_blockers and inc_list:
        tags.append("核验不完整(INCOMPLETE)")
    if not tags and rev_list:
        tags.append("需人工复核(REVIEW_REQUIRED)")
    category = "、".join(tags) if tags else "批量任务告警"

    summary_parts: list[str] = []
    if include_errors:
        summary_parts.append("任务结束存在失败或中断合同")
    if include_blockers and fail_only:
        summary_parts.append(f"检出不一致（致命差异）电子保单 {len(fail_only)} 份")
    if include_blockers and inc_list:
        summary_parts.append(f"检出核验不完整（INCOMPLETE）电子保单 {len(inc_list)} 份")
    if rev_list:
        summary_parts.append(f"检出需人工复核（REVIEW_REQUIRED）电子保单 {len(rev_list)} 份")
    summary = "；".join(summary_parts) + "（统一最终裁决口径：FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS）。"

    facts: dict[str, str] = {
        "任务 ID": job_id,
        "状态": status,
        "判定口径": "全局统一最终裁决（FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS）",
        "成功 / 失败 / 中断 / 跳过": f"{success} / {failed} / {interrupted} / {skipped}",
    }
    if consistent_policies is not None or inconsistent_policies is not None:
        facts["最终裁决一致 / 非一致"] = f"{consistent_policies or 0} / {inconsistent_policies or 0}"
    if waiting_pair:
        facts["待配对（WAITING_PAIR）"] = str(waiting_pair)
    if include_blockers and fail_only:
        preview = fail_only[:20]
        listed = "、".join(preview)
        if len(fail_only) > 20:
            listed += f"（另有 {len(fail_only) - 20} 份）"
        facts["不一致保单号（FAIL）"] = listed
    if include_blockers and inc_list:
        preview = inc_list[:20]
        listed = "、".join(preview)
        if len(inc_list) > 20:
            listed += f"（另有 {len(inc_list) - 20} 份）"
        facts["核验不完整保单号（INCOMPLETE）"] = listed
    if rev_list:
        preview = rev_list[:20]
        listed = "、".join(preview)
        if len(rev_list) > 20:
            listed += f"（另有 {len(rev_list) - 20} 份）"
        facts["需复核保单号（REVIEW_REQUIRED）"] = listed
    if isinstance(attachment_summary, dict) and attachment_summary.get("status") == "ready":
        facts["完整源 JSON 附件"] = (
            f"{attachment_summary.get('filename')}（"
            f"{_format_attachment_size(int(attachment_summary.get('sizeBytes') or 0))}，"
            f"含 {int(attachment_summary.get('taskCount') or 0)} 项 PDF 比对任务）"
        )
    actions = [
        "打开工作台「批量任务」查看批量处理报告 JSON 与执行明细",
        "必要时对失败/中断项执行「断点续跑 / 重试失败项」",
    ]
    if include_blockers or rev_list:
        actions.append("核对异常/不完整/待复核保单明细，确认根因或退回上游修复")
    return build_alert_message(
        level=resolved_level,
        category=f"批量告警（{category}）",
        summary=summary,
        facts=facts,
        actions=actions,
        event="batch_job",
        job_id=job_id,
    )


def _smtp_from_row(row: WorkbenchSettingsRow) -> dict[str, Any]:
    raw = row.alerts_json if isinstance(row.alerts_json, dict) else {}
    merged = {**DEFAULT_ALERTS, **raw}
    threshold = merged.get("pairingWaitingThreshold", 10)
    try:
        threshold_int = int(threshold)
    except (TypeError, ValueError):
        threshold_int = 10
    from app.services.crypto_aead import decrypt_secret

    raw_pwd = merged.get("smtpPassword")
    resolved_pwd = decrypt_secret(raw_pwd, purpose="smtp_password") if raw_pwd else ""
    return {
        "enabled": bool(merged.get("enabled")),
        "smtpHost": str(merged.get("smtpHost") or ""),
        "smtpPort": int(merged.get("smtpPort") or 465),
        "smtpUseTls": bool(merged.get("smtpUseTls", True)),
        "smtpUsername": str(merged.get("smtpUsername") or ""),
        "smtpPassword": resolved_pwd,
        "smtpFrom": "",
        "recipients": [str(item) for item in (merged.get("recipients") or []) if str(item).strip()],
        "pairingWaitingThreshold": max(1, min(1000, threshold_int)),
        "attachSourceJson": bool(merged.get("attachSourceJson", False)),
        "events": {
            "batchJobErrors": True,
            "batchBlocker": True,
            "scheduleTriggerFailed": True,
        },
        "alertState": merged.get("alertState") if isinstance(merged.get("alertState"), dict) else {},
    }


def _alert_state(row: WorkbenchSettingsRow) -> dict[str, Any]:
    raw = row.alerts_json if isinstance(row.alerts_json, dict) else {}
    state = raw.get("alertState")
    return dict(state) if isinstance(state, dict) else {}


def _save_alert_state(row: WorkbenchSettingsRow, state: dict[str, Any]) -> None:
    raw = row.alerts_json if isinstance(row.alerts_json, dict) else dict(DEFAULT_ALERTS)
    next_raw = {**DEFAULT_ALERTS, **raw}
    next_raw["alertState"] = state
    row.alerts_json = next_raw


def _job_state_key(job_id: str) -> str:
    return f"job:{job_id}"


def _count_waiting_pair(session: Session) -> int:
    value = session.scalar(
        select(func.count())
        .select_from(BatchJobItemRow)
        .where(BatchJobItemRow.pairing_state == "WAITING_PAIR")
    )
    return int(value or 0)


def _dispatch_alert(
    session: Session,
    row: WorkbenchSettingsRow,
    cfg: dict[str, Any],
    *,
    level: str,
    category: str,
    summary: str,
    facts: dict[str, str],
    actions: list[str],
    event: str,
    job_id: str | None = None,
    commit: bool = False,
    attachments: list[dict[str, Any]] | None = None,
    attachment_meta: dict[str, Any] | None = None,
) -> bool:
    subject, body = build_alert_message(
        level=level,
        category=category,
        summary=summary,
        facts=facts,
        actions=actions,
        event=event,
        job_id=job_id,
    )
    # Track L1 (ADR-06): Transactional Outbox idempotency & stable Message-ID wiring
    outbox_row = None
    stable_message_id: str | None = None
    try:
        from app.services.notification_outbox import (
            claim_outbox_batch,
            deliver_outbox_item,
            enqueue_notification,
        )

        idem_key = f"alert:{event}:{job_id or 'global'}:{level}:{category}"[:160]
        outbox_row, created_new = enqueue_notification(
            session,
            idempotency_key=idem_key,
            event_type=event[:64],
            target_type="batch_job" if job_id else "system_alert",
            target_id=job_id or event,
            payload={
                "level": level,
                "category": category,
                "subject": subject[:300],
                "recipients": list(cfg.get("recipients") or []),
            },
            created_by="system-alert",
        )
        stable_message_id = outbox_row.message_id
        # Prevent duplicate external SMTP send when the exact logical alert event is already SENT
        if not created_new and outbox_row.status == "SENT":
            logger.info("alert deduplicated via notification_outbox idempotency_key=%s", idem_key)
            return True
    except Exception:  # noqa: BLE001
        logger.debug("outbox pre-enqueue skipped", exc_info=True)

    try:
        mail_kwargs: dict[str, Any] = {
            "host": cfg["smtpHost"],
            "port": cfg["smtpPort"],
            "use_tls": cfg["smtpUseTls"],
            "username": cfg["smtpUsername"],
            "password": cfg["smtpPassword"],
            "mail_from": resolve_mail_from(username=cfg["smtpUsername"]),
            "recipients": cfg["recipients"],
            "subject": subject,
            "body": body,
        }
        if stable_message_id:
            mail_kwargs["message_id"] = stable_message_id
        if attachments:
            mail_kwargs["attachments"] = attachments

        if outbox_row is not None and outbox_row.status in {"PENDING", "RETRY_WAIT"}:
            outbox_row.status = "SENDING"
            outbox_row.lease_owner = "sync-dispatch"
            outbox_row.attempt_count = int(outbox_row.attempt_count or 0) + 1
            session.flush()
            res = deliver_outbox_item(
                session,
                outbox_row.id,
                worker_id="sync-dispatch",
                sender_fn=lambda _r: send_smtp_mail(**mail_kwargs),
            )
            if not res.get("delivered"):
                raise RuntimeError(str(res.get("error") or "SMTP outbox delivery failed"))
        else:
            send_smtp_mail(**mail_kwargs)
        record_alert_result(
            session,
            row,
            ok=True,
            message=f"已发送 {level} · {category}"[:500],
            event=event,
            level=level,
            category=category,
            job_id=job_id,
            subject=subject,
            attachment=attachment_meta,
        )
        try:
            from app.services.audit_logs import record_audit_log

            audit_detail: dict[str, Any] = {
                "ok": True,
                "level": level,
                "category": category,
                "event": event,
                "subject": subject[:300],
                "attachedSourceJson": bool(attachments),
            }
            if attachment_meta:
                audit_detail["attachment"] = attachment_meta
            record_audit_log(
                session,
                operator="system-alert",
                action="ALERT_EMAIL",
                target_type="alert",
                target_id=job_id or event,
                detail=audit_detail,
            )
        except Exception:  # noqa: BLE001
            logger.warning("alert audit log skipped", exc_info=True)
        if commit:
            session.commit()
        else:
            session.flush()
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("alert email failed (%s): %s", event, exc)
        try:
            record_alert_result(
                session,
                row,
                ok=False,
                message=str(exc)[:500],
                event=event,
                level=level,
                category=category,
                job_id=job_id,
                subject=subject,
            )
            try:
                from app.services.audit_logs import record_audit_log

                record_audit_log(
                    session,
                    operator="system-alert",
                    action="ALERT_EMAIL",
                    target_type="alert",
                    target_id=job_id or event,
                    detail={
                        "ok": False,
                        "level": level,
                        "category": category,
                        "event": event,
                        "error": str(exc)[:300],
                    },
                )
            except Exception:  # noqa: BLE001
                pass
            if commit:
                session.commit()
            else:
                session.flush()
        except Exception:  # noqa: BLE001
            if commit:
                session.rollback()
        return False


def send_test_email(session: Session, settings: Settings) -> dict:
    row = ensure_settings(session, settings)
    cfg = _smtp_from_row(row)
    try:
        mail_from = resolve_mail_from(username=cfg["smtpUsername"])
        subject, body = build_alert_message(
            level="P3",
            category="告警邮件测试",
            summary="这是一封连通性测试邮件，不代表真实业务告警。",
            facts={
                "自动告警开关": "开启" if cfg["enabled"] else "关闭",
                "待配对积压阈值": str(cfg["pairingWaitingThreshold"]),
                "覆盖场景": "P1 失败/中断/致命/扫描失败/定时未启动；P2 待配对积压；P3 恢复通知",
            },
            actions=[
                "确认收件箱可见本邮件后，在设置页开启「自动告警」",
                "核对 SMTP 与值班收件人名单",
            ],
            event="test",
        )
        send_smtp_mail(
            host=cfg["smtpHost"],
            port=cfg["smtpPort"],
            use_tls=cfg["smtpUseTls"],
            username=cfg["smtpUsername"],
            password=cfg["smtpPassword"],
            mail_from=mail_from,
            recipients=cfg["recipients"],
            subject="[IntelliDiff] 告警邮件测试",
            body=body,
        )
        record_alert_result(
            session,
            row,
            ok=True,
            message="测试邮件已发送",
            event="test",
            level="P3",
            category="告警邮件测试",
            subject=subject,
        )
        try:
            from app.services.audit_logs import record_audit_log

            record_audit_log(
                session,
                operator="system-alert",
                action="ALERT_EMAIL",
                target_type="alert",
                target_id="test",
                detail={"ok": True, "event": "test", "subject": subject[:300]},
            )
        except Exception:  # noqa: BLE001
            pass
        session.flush()
        return {"ok": True, "alerts": public_alerts(row)}
    except ApiError as exc:
        record_alert_result(session, row, ok=False, message=str(exc.message), event="test")
        session.flush()
        raise
    except Exception as exc:  # noqa: BLE001
        record_alert_result(session, row, ok=False, message=str(exc)[:500], event="test")
        session.flush()
        raise ApiError(502, "smtp_error", f"发送失败：{exc}") from exc


def notify_schedule_trigger_failed(session: Session, settings: Settings, reason: str) -> None:
    row = ensure_settings(session, settings)
    cfg = _smtp_from_row(row)
    if not cfg["enabled"] or not cfg["events"]["scheduleTriggerFailed"]:
        return
    sent = _dispatch_alert(
        session,
        row,
        cfg,
        level="P1",
        category="定时批量未能启动",
        summary="定时调度已触发，但批量任务未能启动。",
        facts={"原因": (reason or "未知")[:500]},
        actions=[
            "检查青云对象存储配置（含 S3_BUCKET 等环境变量）",
            "打开工作台「设置」确认定时开关与扫描前缀",
            "对象存储恢复后关注是否收到 P3 恢复通知",
        ],
        event="schedule_trigger_failed",
        commit=True,
    )
    if sent:
        state = _alert_state(row)
        state[STATE_KEY_SCHEDULE] = {
            "level": "P1",
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "reason": (reason or "")[:300],
        }
        _save_alert_state(row, state)
        session.commit()


def notify_schedule_recovered(session: Session, settings: Settings, *, job_id: str | None = None) -> None:
    row = ensure_settings(session, settings)
    cfg = _smtp_from_row(row)
    if not cfg["enabled"]:
        return
    state = _alert_state(row)
    if STATE_KEY_SCHEDULE not in state:
        return
    facts = {"说明": "定时调度已成功发起批量任务"}
    if job_id:
        facts["任务 ID"] = job_id
    sent = _dispatch_alert(
        session,
        row,
        cfg,
        level="P3",
        category="定时批量已恢复",
        summary="先前「定时未能启动」条件已解除，调度已成功开跑。",
        facts=facts,
        actions=["可在「批量任务」确认本轮任务进度与结果"],
        event="schedule_recovered",
        job_id=job_id,
        commit=False,
    )
    if sent:
        state.pop(STATE_KEY_SCHEDULE, None)
        _save_alert_state(row, state)
        session.flush()


def notify_batch_scan_failed(session: Session, settings: Settings, job: BatchJobRow) -> None:
    row = ensure_settings(session, settings)
    cfg = _smtp_from_row(row)
    if not cfg["enabled"]:
        return
    reason = (job.error_summary or "扫描阶段异常")[:500]
    sent = _dispatch_alert(
        session,
        row,
        cfg,
        level="P1",
        category="批量扫描失败",
        summary="批量任务在扫描/配对阶段失败，未能进入合同比对。",
        facts={
            "任务 ID": job.id,
            "状态": str(job.status),
            "触发方式": str(job.trigger or ""),
            "原因": reason,
        },
        actions=[
            "检查对象存储连通性与扫描前缀",
            "检查旧合同本地目录或双端对象存储前缀",
            "打开「批量任务」查看扫描事件明细后重试",
        ],
        event="batch_scan_failed",
        job_id=job.id,
        commit=False,
    )
    if sent:
        state = _alert_state(row)
        state[_job_state_key(job.id)] = {
            "level": "P1",
            "kinds": ["scan_failed"],
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        _save_alert_state(row, state)
        session.flush()


def notify_jobs_interrupted(
    session: Session,
    settings: Settings,
    jobs: list[BatchJobRow],
) -> None:
    if not jobs:
        return
    row = ensure_settings(session, settings)
    cfg = _smtp_from_row(row)
    if not cfg["enabled"]:
        return
    preview = [job.id for job in jobs[:20]]
    listed = "、".join(preview)
    if len(jobs) > 20:
        listed += f"（另有 {len(jobs) - 20} 个）"
    sent = _dispatch_alert(
        session,
        row,
        cfg,
        level="P1",
        category="服务重启导致任务中断",
        summary=f"服务重启时仍有 {len(jobs)} 个批量任务未完成，已标为中断。",
        facts={
            "中断任务数": str(len(jobs)),
            "任务 ID": listed,
        },
        actions=[
            "打开「批量任务」对中断任务执行「断点续跑」",
            "确认续跑完成后关注是否收到 P3 恢复通知",
        ],
        event="batch_interrupted_recover",
        job_id=preview[0] if preview else None,
        commit=False,
    )
    if sent:
        state = _alert_state(row)
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for job in jobs:
            state[_job_state_key(job.id)] = {
                "level": "P1",
                "kinds": ["interrupted"],
                "at": now,
            }
        _save_alert_state(row, state)
        session.flush()


def _maybe_notify_pairing_backlog(
    session: Session,
    row: WorkbenchSettingsRow,
    cfg: dict[str, Any],
    *,
    job: BatchJobRow,
    job_waiting: int,
) -> None:
    threshold = int(cfg["pairingWaitingThreshold"])
    global_waiting = _count_waiting_pair(session)
    state = _alert_state(row)
    open_pairing = state.get(STATE_KEY_PAIRING)

    if global_waiting >= threshold:
        if open_pairing and int(open_pairing.get("count") or 0) >= threshold:
            # 已在告警中，避免每次跑批重复刷屏；仅当数量明显上升时再提醒
            prev = int(open_pairing.get("count") or 0)
            if global_waiting < prev + max(5, threshold // 2):
                return
        sent = _dispatch_alert(
            session,
            row,
            cfg,
            level="P2",
            category="待配对合同积压",
            summary=f"当前待配对合同 {global_waiting} 份，已达到或超过阈值 {threshold}。",
            facts={
                "全局待配对": str(global_waiting),
                "本批待配对": str(job_waiting),
                "积压阈值": str(threshold),
                "关联任务": job.id,
            },
            actions=[
                "核对上游是否已投递对侧 PDF（新合同对象存储 / 旧合同目录）",
                "补齐后手动或定时跑批，系统会跨批补齐并标记已重配",
            ],
            event="pairing_backlog",
            job_id=job.id,
            commit=False,
        )
        if sent:
            state[STATE_KEY_PAIRING] = {
                "level": "P2",
                "count": global_waiting,
                "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            _save_alert_state(row, state)
            session.flush()
        return

    if open_pairing:
        sent = _dispatch_alert(
            session,
            row,
            cfg,
            level="P3",
            category="待配对积压已缓解",
            summary=f"待配对合同已回落到阈值以下（当前 {global_waiting}，阈值 {threshold}）。",
            facts={
                "全局待配对": str(global_waiting),
                "积压阈值": str(threshold),
                "关联任务": job.id,
            },
            actions=["可在「批量任务」确认近期补齐配对情况"],
            event="pairing_backlog_resolved",
            job_id=job.id,
            commit=False,
        )
        if sent:
            state.pop(STATE_KEY_PAIRING, None)
            _save_alert_state(row, state)
            session.flush()


def _record_attachment_failure(
    session: Session,
    row: WorkbenchSettingsRow,
    *,
    job_id: str,
    event: str,
    level: str,
    category: str,
    status: str,
    error_message: str,
    operator: str = "system-alert",
) -> dict[str, Any]:
    err_meta = {
        "jobId": job_id,
        "jobMatched": False,
        "status": status,
        "errorMessage": error_message[:500],
    }
    full_msg = f"源 JSON 附件校验失败，已中止邮件发送（任务 {job_id}）：{error_message}"
    logger.error("batch email aborted: %s", full_msg)
    try:
        record_alert_result(
            session,
            row,
            ok=False,
            message=full_msg[:500],
            event=event,
            level=level,
            category=category,
            job_id=job_id,
            attachment=err_meta,
        )
        try:
            from app.services.audit_logs import record_audit_log

            record_audit_log(
                session,
                operator=operator,
                action="ALERT_EMAIL",
                target_type="alert",
                target_id=job_id,
                detail={
                    "ok": False,
                    "level": level,
                    "category": category,
                    "event": event,
                    "attachedSourceJson": True,
                    "attachmentStatus": status,
                    "attachmentError": error_message[:400],
                },
            )
        except Exception:  # noqa: BLE001
            logger.warning("attachment failure audit log skipped", exc_info=True)
        session.flush()
    except Exception:  # noqa: BLE001
        logger.warning("record attachment failure skipped", exc_info=True)
    return err_meta


def _prepare_verified_json_attachment(
    session: Session,
    job: BatchJobRow,
    *,
    items: list[BatchJobItemRow] | None,
    settings: Settings,
    batch_report: dict[str, Any] | None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    from app.services.batch_report import (
        BatchSourceJsonError,
        prepare_batch_email_json_attachment,
    )

    meta, raw_bytes = prepare_batch_email_json_attachment(
        session,
        job,
        items=items,
        settings=settings,
        batch_report=batch_report,
        persist=True,
    )
    if (
        meta.get("status") != "ready"
        or meta.get("jobMatched") is not True
        or str(meta.get("jobId") or "") != job.id
        or not raw_bytes
    ):
        raise BatchSourceJsonError(
            "error",
            job.id,
            f"源 JSON 附件发送前校验未通过（status={meta.get('status')}，jobMatched={meta.get('jobMatched')}）",
        )
    smtp_attachments = [
        {
            "filename": meta["filename"],
            "content": raw_bytes,
            "maintype": "application",
            "subtype": "json",
            "charset": "utf-8",
        }
    ]
    return meta, smtp_attachments


def notify_batch_job_finished(
    session: Session,
    settings: Settings,
    job: BatchJobRow,
    items: list[BatchJobItemRow],
    *,
    batch_report: dict[str, Any] | None = None,
) -> None:
    row = ensure_settings(session, settings)
    cfg = _smtp_from_row(row)
    if not cfg["enabled"]:
        return

    from app.services.batch_report import BatchSourceJsonError, build_batch_report
    from app.services.final_verdict import alert_level_for_verdict, normalize_verdict

    attach_source_json = bool(cfg.get("attachSourceJson", False))
    report_build_error: Exception | None = None
    if batch_report is not None:
        report = batch_report
    else:
        try:
            report = build_batch_report(session, job, items=items, settings=settings)
        except Exception as exc:  # noqa: BLE001
            report_build_error = exc
            report = {}

    report_summary = report.get("summary") if isinstance(report, dict) and isinstance(report.get("summary"), dict) else {}
    report_policies = report.get("policies") if isinstance(report, dict) and isinstance(report.get("policies"), list) else []

    interrupted = int(getattr(job, "interrupted_items", 0) or 0)
    skipped = int(getattr(job, "skipped_items", 0) or 0)
    failed = int(job.failed_items or 0)
    success = int(job.success_items or 0)
    has_errors = bool(failed or interrupted)

    # 统一消费最终裁决口径（ADR-03）：FAIL 与 INCOMPLETE 触发 P1，REVIEW_REQUIRED 触发 P2，PASS 不告警
    fail_policies: list[str] = []
    incomplete_policies: list[str] = []
    review_policies: list[str] = []
    for p in report_policies:
        if not isinstance(p, dict):
            continue
        pno = str(p.get("policyNo") or "").strip()
        if not pno:
            continue
        exec_st = str(p.get("executionStatus") or "SUCCESS").upper()
        if exec_st in {"SKIPPED", "PENDING", "RUNNING"}:
            continue
        raw_fv = p.get("finalVerdict") if p.get("finalVerdict") is not None else p.get("verdict")
        fv = normalize_verdict(raw_fv)
        al = str(p.get("alertLevel") or alert_level_for_verdict(fv)).upper()
        if fv == "FAIL":
            fail_policies.append(pno)
        elif fv == "INCOMPLETE" or al == "P1":
            incomplete_policies.append(pno)
        elif fv == "REVIEW_REQUIRED" or al == "P2":
            review_policies.append(pno)

    fail_policies = sorted(set(fail_policies))
    incomplete_policies = sorted(set(incomplete_policies))
    review_policies = sorted(set(review_policies))
    blocker_policies = sorted(set(fail_policies) | set(incomplete_policies))

    consistent_count = int(report_summary.get("consistentPolicies") or 0)
    inconsistent_count = int(report_summary.get("inconsistentPolicies") or 0)
    waiting_pair = sum(
        1
        for item in items
        if (getattr(item, "pairing_state", None) or "") == "WAITING_PAIR"
    )
    include_errors = cfg["events"]["batchJobErrors"] and has_errors
    include_blockers = cfg["events"]["batchBlocker"] and bool(blocker_policies)
    include_reviews = cfg["events"]["batchBlocker"] and bool(review_policies)
    state = _alert_state(row)
    job_key = _job_state_key(job.id)

    if include_errors or include_blockers or include_reviews:
        resolved_alert_level = "P1" if (include_errors or include_blockers) else "P2"
        attachment_meta: dict[str, Any] | None = None
        smtp_attachments: list[dict[str, Any]] | None = None
        if attach_source_json:
            if report_build_error is not None:
                _record_attachment_failure(
                    session,
                    row,
                    job_id=job.id,
                    event="batch_job",
                    level=resolved_alert_level,
                    category="批量任务告警",
                    status="error",
                    error_message=f"生成批量源 JSON 失败：{report_build_error}",
                )
                return
            try:
                attachment_meta, smtp_attachments = _prepare_verified_json_attachment(
                    session,
                    job,
                    items=items,
                    settings=settings,
                    batch_report=report,
                )
            except BatchSourceJsonError as exc:
                _record_attachment_failure(
                    session,
                    row,
                    job_id=job.id,
                    event="batch_job",
                    level=resolved_alert_level,
                    category="批量任务告警",
                    status=exc.status,
                    error_message=exc.message,
                )
                return
            except Exception as exc:  # noqa: BLE001
                _record_attachment_failure(
                    session,
                    row,
                    job_id=job.id,
                    event="batch_job",
                    level=resolved_alert_level,
                    category="批量任务告警",
                    status="error",
                    error_message=str(exc),
                )
                return

        subject, body = build_job_alert_message(
            job_id=job.id,
            status=str(job.status),
            success=success,
            failed=failed,
            interrupted=interrupted,
            skipped=skipped,
            blocker_policies=blocker_policies,
            include_errors=include_errors,
            include_blockers=include_blockers,
            waiting_pair=waiting_pair,
            consistent_policies=consistent_count,
            inconsistent_policies=inconsistent_count,
            incomplete_policies=incomplete_policies,
            review_policies=review_policies,
            alert_level=resolved_alert_level,
            attachment_summary=attachment_meta,
        )
        try:
            mail_kwargs: dict[str, Any] = {
                "host": cfg["smtpHost"],
                "port": cfg["smtpPort"],
                "use_tls": cfg["smtpUseTls"],
                "username": cfg["smtpUsername"],
                "password": cfg["smtpPassword"],
                "mail_from": resolve_mail_from(username=cfg["smtpUsername"]),
                "recipients": cfg["recipients"],
                "subject": subject,
                "body": body,
            }
            if smtp_attachments:
                mail_kwargs["attachments"] = smtp_attachments
            send_smtp_mail(**mail_kwargs)
            kinds = []
            if include_errors:
                kinds.append("errors")
            if fail_policies:
                kinds.append("fail")
            if incomplete_policies:
                kinds.append("incomplete")
            if include_blockers:
                kinds.append("blocker")
            if review_policies:
                kinds.append("review_required")
            msg_suffix = (
                f"，已附带完整源 JSON（{attachment_meta['filename']}）"
                if attachment_meta
                else ""
            )
            record_alert_result(
                session,
                row,
                ok=True,
                message=f"已发送批量告警（任务 {job.id}{msg_suffix}）",
                event="batch_job",
                level=resolved_alert_level,
                category="批量任务告警",
                job_id=job.id,
                subject=subject,
                attachment=attachment_meta,
            )
            try:
                from app.services.audit_logs import record_audit_log

                audit_detail: dict[str, Any] = {
                    "ok": True,
                    "level": resolved_alert_level,
                    "event": "batch_job",
                    "subject": subject[:300],
                    "kinds": kinds,
                    "attachedSourceJson": bool(smtp_attachments),
                }
                if attachment_meta:
                    audit_detail["attachment"] = attachment_meta
                record_audit_log(
                    session,
                    operator="system-alert",
                    action="ALERT_EMAIL",
                    target_type="alert",
                    target_id=job.id,
                    detail=audit_detail,
                )
            except Exception:  # noqa: BLE001
                pass
            state[job_key] = {
                "level": resolved_alert_level,
                "kinds": kinds,
                "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            _save_alert_state(row, state)
            session.flush()
        except Exception as exc:  # noqa: BLE001
            logger.warning("batch alert email failed: %s", exc)
            try:
                record_alert_result(
                    session,
                    row,
                    ok=False,
                    message=str(exc)[:500],
                    event="batch_job",
                    level=resolved_alert_level,
                    category="批量任务告警",
                    job_id=job.id,
                    attachment=attachment_meta,
                )
                session.flush()
            except Exception:  # noqa: BLE001
                pass
    elif job_key in state and not has_errors and not blocker_policies and not review_policies:
        # P3：先前对该任务开通过告警，本轮收尾已无失败/中断/核心字段不一致
        attachment_meta = None
        smtp_attachments = None
        if attach_source_json:
            if report_build_error is not None:
                _record_attachment_failure(
                    session,
                    row,
                    job_id=job.id,
                    event="batch_job_resolved",
                    level="P3",
                    category="批量任务已恢复",
                    status="error",
                    error_message=f"生成批量源 JSON 失败：{report_build_error}",
                )
                return
            try:
                attachment_meta, smtp_attachments = _prepare_verified_json_attachment(
                    session,
                    job,
                    items=items,
                    settings=settings,
                    batch_report=report,
                )
            except BatchSourceJsonError as exc:
                _record_attachment_failure(
                    session,
                    row,
                    job_id=job.id,
                    event="batch_job_resolved",
                    level="P3",
                    category="批量任务已恢复",
                    status=exc.status,
                    error_message=exc.message,
                )
                return
            except Exception as exc:  # noqa: BLE001
                _record_attachment_failure(
                    session,
                    row,
                    job_id=job.id,
                    event="batch_job_resolved",
                    level="P3",
                    category="批量任务已恢复",
                    status="error",
                    error_message=str(exc),
                )
                return
        facts = {
            "任务 ID": job.id,
            "状态": str(job.status),
            "判定口径": "仅关注核心字段（核心字段全一致即判定保单一致）",
            "成功 / 失败 / 中断 / 跳过": f"{success} / {failed} / {interrupted} / {skipped}",
            "核心字段一致 / 不一致": f"{consistent_count} / {inconsistent_count}",
        }
        if attachment_meta:
            facts["完整源 JSON 附件"] = (
                f"{attachment_meta['filename']}（"
                f"{_format_attachment_size(int(attachment_meta['sizeBytes']))}，"
                f"含 {int(attachment_meta['taskCount'])} 项 PDF 比对任务）"
            )
        sent = _dispatch_alert(
            session,
            row,
            cfg,
            level="P3",
            category="批量任务已恢复",
            summary="该任务先前告警条件已解除：当前无失败、中断与核心字段不一致保单。",
            facts=facts,
            actions=["可在「批量任务」与「验收台账」复核本轮结果"],
            event="batch_job_resolved",
            job_id=job.id,
            commit=False,
            attachments=smtp_attachments,
            attachment_meta=attachment_meta,
        )
        if sent:
            state = _alert_state(row)
            state.pop(job_key, None)
            _save_alert_state(row, state)
            session.flush()

    _maybe_notify_pairing_backlog(
        session, row, cfg, job=job, job_waiting=waiting_pair
    )

    # 定时开跑成功后，解除「定时未能启动」开告警
    if str(job.trigger or "").upper() == "SCHEDULE":
        notify_schedule_recovered(session, settings, job_id=job.id)


def send_batch_job_email(
    session: Session,
    settings: Settings,
    job: BatchJobRow,
    *,
    include_json_attachment: bool | None = None,
    operator: str = "manual",
    batch_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Send a batch comparison notification email with optional verified full source JSON attachment."""
    from app.services.batch_report import BatchSourceJsonError, build_batch_report

    row = ensure_settings(session, settings)
    cfg = _smtp_from_row(row)
    attach_enabled = (
        bool(cfg.get("attachSourceJson", False))
        if include_json_attachment is None
        else bool(include_json_attachment)
    )
    items = list(
        session.scalars(
            select(BatchJobItemRow)
            .where(BatchJobItemRow.job_id == job.id)
            .order_by(BatchJobItemRow.policy_no)
        ).all()
    )

    attachment_meta: dict[str, Any] | None = None
    smtp_attachments: list[dict[str, Any]] | None = None
    if attach_enabled:
        try:
            attachment_meta, smtp_attachments = _prepare_verified_json_attachment(
                session,
                job,
                items=items,
                settings=settings,
                batch_report=batch_report,
            )
        except BatchSourceJsonError as exc:
            _record_attachment_failure(
                session,
                row,
                job_id=job.id,
                event="batch_job_manual_push",
                level="P1",
                category="批量报告邮件推送",
                status=exc.status,
                error_message=exc.message,
                operator=operator,
            )
            raise ApiError(400, "attachment_not_ready", f"源 JSON 附件校验失败，已阻止发送：{exc.message}") from exc
        except Exception as exc:  # noqa: BLE001
            _record_attachment_failure(
                session,
                row,
                job_id=job.id,
                event="batch_job_manual_push",
                level="P1",
                category="批量报告邮件推送",
                status="error",
                error_message=str(exc),
                operator=operator,
            )
            raise ApiError(400, "attachment_not_ready", f"源 JSON 附件生成失败，已阻止发送：{exc}") from exc

    resolved_report = batch_report if isinstance(batch_report, dict) and batch_report else build_batch_report(
        session, job, items=items, settings=settings
    )
    report_summary = resolved_report.get("summary") if isinstance(resolved_report.get("summary"), dict) else {}
    facts = {
        "任务 ID": job.id,
        "任务名称": job.name or job.id,
        "任务状态": str(job.status),
        "包含 PDF 比对任务数": str(int(report_summary.get("totalPolicies") or len(items))),
        "已比对 / 核心一致 / 不一致": (
            f"{int(report_summary.get('comparedPolicies') or 0)} / "
            f"{int(report_summary.get('consistentPolicies') or 0)} / "
            f"{int(report_summary.get('inconsistentPolicies') or 0)}"
        ),
        "失败 / 中断 / 跳过": (
            f"{int(job.failed_items or 0)} / "
            f"{int(getattr(job, 'interrupted_items', 0) or 0)} / "
            f"{int(getattr(job, 'skipped_items', 0) or 0)}"
        ),
    }
    if attachment_meta:
        facts["完整源 JSON 附件"] = (
            f"{attachment_meta['filename']}（"
            f"{_format_attachment_size(int(attachment_meta['sizeBytes']))}，"
            f"SHA-256 前8位 {str(attachment_meta.get('sha256') or '')[:8]}）"
        )
    has_p1_push = (
        int(report_summary.get("p1AlertPolicies") or 0) > 0
        or int(report_summary.get("failPolicies") or 0) > 0
        or int(report_summary.get("incompletePolicies") or 0) > 0
        or int(job.failed_items or 0) > 0
        or int(getattr(job, "interrupted_items", 0) or 0) > 0
    )
    has_p2_push = int(report_summary.get("p2AlertPolicies") or 0) > 0 or int(
        report_summary.get("reviewRequiredPolicies") or 0
    ) > 0
    push_level = "P1" if has_p1_push else ("P2" if has_p2_push else "P3")
    subject, body = build_alert_message(
        level=push_level,
        category="批量对比结果推送",
        summary=(
            f"批量对比任务 {job.id} 汇总推送"
            + ("（已附带后端完整源 JSON 附件）。" if attachment_meta else "（未开启源 JSON 附件）。")
        ),
        facts=facts,
        actions=["打开工作台「批量任务」查看详细对比记录与源 JSON 报告"],
        event="batch_job_manual_push",
        job_id=job.id,
    )
    try:
        mail_kwargs: dict[str, Any] = {
            "host": cfg["smtpHost"],
            "port": cfg["smtpPort"],
            "use_tls": cfg["smtpUseTls"],
            "username": cfg["smtpUsername"],
            "password": cfg["smtpPassword"],
            "mail_from": resolve_mail_from(username=cfg["smtpUsername"]),
            "recipients": cfg["recipients"],
            "subject": subject,
            "body": body,
        }
        if smtp_attachments:
            mail_kwargs["attachments"] = smtp_attachments
        send_smtp_mail(**mail_kwargs)
        record_alert_result(
            session,
            row,
            ok=True,
            message=(
                f"已推送批量任务邮件（{job.id}，附带 {attachment_meta['filename']}）"
                if attachment_meta
                else f"已推送批量任务邮件（{job.id}，不附带源 JSON）"
            ),
            event="batch_job_manual_push",
            level="P3",
            category="批量对比结果推送",
            job_id=job.id,
            subject=subject,
            attachment=attachment_meta,
        )
        try:
            from app.services.audit_logs import record_audit_log

            audit_detail: dict[str, Any] = {
                "ok": True,
                "event": "batch_job_manual_push",
                "subject": subject[:300],
                "attachedSourceJson": bool(smtp_attachments),
            }
            if attachment_meta:
                audit_detail["attachment"] = attachment_meta
            record_audit_log(
                session,
                operator=operator,
                action="ALERT_EMAIL",
                target_type="alert",
                target_id=job.id,
                detail=audit_detail,
            )
        except Exception:  # noqa: BLE001
            pass
        session.flush()
        return {
            "ok": True,
            "jobId": job.id,
            "attachedSourceJson": bool(smtp_attachments),
            "attachment": attachment_meta,
            "alerts": public_alerts(row),
        }
    except ApiError as exc:
        record_alert_result(
            session,
            row,
            ok=False,
            message=str(exc.message)[:500],
            event="batch_job_manual_push",
            job_id=job.id,
            attachment=attachment_meta,
        )
        session.flush()
        raise
    except Exception as exc:  # noqa: BLE001
        record_alert_result(
            session,
            row,
            ok=False,
            message=str(exc)[:500],
            event="batch_job_manual_push",
            job_id=job.id,
            attachment=attachment_meta,
        )
        session.flush()
        raise ApiError(502, "smtp_error", f"发送失败：{exc}") from exc

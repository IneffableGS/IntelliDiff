from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.exc import DataError, IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

from app.core.config import Settings
from app.models.workbench_settings import WorkbenchSettingsRow
from app.services.batch_scheduler import (
    DEFAULT_SCHEDULE_CRON,
    DEFAULT_SCHEDULE_TIME,
    MAX_INTERVAL_MINUTES,
    MIN_INTERVAL_MINUTES,
    format_schedule_summary,
    normalize_interval_minutes,
    normalize_schedule_time,
    parse_schedule_times,
)
from app.services.crypto_aead import (
    MASKED_PASSWORD_PLACEHOLDER,
    encrypt_secret,
    has_secret_value,
    is_aead_envelope,
    load_keyring_from_env,
)
from app.services.final_verify import DEFAULT_CORE_FIELDS, LEGACY_DEFAULT_CORE_FIELDS
from app.services.pdf_compare.llm_triage import (
    DEFAULT_LLM_ASSIST_CONFIG,
    normalize_llm_assist_config,
)
from app.services.records import ApiError

SETTINGS_ID = "default"
_TIME = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
OLD_SOURCE_MODES = ("LOCAL_DIR", "S3_PREFIX")
ALLOWED_FOCUS_FIELDS = set(DEFAULT_CORE_FIELDS) | {
    "PrtNo",
    "AppntZipCode",
    "InsuredIdTypeValidDate",
    "RelationToAppnt",
    "RiskCode",
    "GetYear",
    "BankName",
}

DEFAULT_ALERTS: dict[str, Any] = {
    "enabled": False,
    "smtpHost": "",
    "smtpPort": 465,
    "smtpUseTls": True,
    "smtpUsername": "",
    "smtpPassword": "",
    "smtpFrom": "",
    "recipients": [],
    "pushEmails": [],
    "pairingWaitingThreshold": 10,
    "attachSourceJson": False,
    "events": {
        "batchJobErrors": True,
        "batchBlocker": True,
        "scheduleTriggerFailed": True,
    },
    "alertState": {},
    "lastResult": None,
}


def cron_to_time(cron: str) -> str:
    parts = (cron or "").split()
    if len(parts) == 5 and parts[0].isdigit():
        minute = int(parts[0])
        hour_tokens = [tok.strip() for tok in parts[1].split(",") if tok.strip()]
        if (
            0 <= minute <= 59
            and hour_tokens
            and all(tok.isdigit() and 0 <= int(tok) <= 23 for tok in hour_tokens)
        ):
            hours = sorted({int(tok) for tok in hour_tokens})
            return ",".join(f"{h:02d}:{minute:02d}" for h in hours)
    return DEFAULT_SCHEDULE_TIME


def time_to_cron(hhmm: str) -> str:
    times = parse_schedule_times(hhmm or "")
    if not times:
        raise ApiError(400, "validation_error", "每天时刻须为 HH:MM，多个时刻用逗号分隔（如 11:30,16:30）")
    minutes = {minute for _, minute in times}
    if len(minutes) == 1:
        minute = times[0][1]
        hours = ",".join(str(hour) for hour, _ in times)
        return f"{minute} {hours} * * *"
    return "; ".join(f"{minute} {hour} * * *" for hour, minute in times)


def _seed_focus(settings: Settings) -> list[str]:
    raw = [part.strip() for part in (settings.batch_core_fields or "").split(",") if part.strip()]
    cleaned = [key for key in raw if key in ALLOWED_FOCUS_FIELDS]
    return cleaned or list(DEFAULT_CORE_FIELDS)


def _alerts_raw(row: WorkbenchSettingsRow) -> dict[str, Any]:
    raw = row.alerts_json if isinstance(getattr(row, "alerts_json", None), dict) else {}
    merged = {**DEFAULT_ALERTS, **(raw or {})}
    events = {**DEFAULT_ALERTS["events"], **(merged.get("events") or {})}
    merged["events"] = events
    if not isinstance(merged.get("recipients"), list):
        merged["recipients"] = []
    if not isinstance(merged.get("pushEmails"), list):
        merged["pushEmails"] = []
    return merged


def public_alerts(row: WorkbenchSettingsRow) -> dict[str, Any]:
    raw = _alerts_raw(row)
    try:
        threshold = int(raw.get("pairingWaitingThreshold") or 10)
    except (TypeError, ValueError):
        threshold = 10
    threshold = max(1, min(1000, threshold))
    raw_pwd = raw.get("smtpPassword")
    pwd_set = has_secret_value(raw_pwd)
    return {
        "enabled": bool(raw.get("enabled")),
        "smtpHost": str(raw.get("smtpHost") or ""),
        "smtpPort": int(raw.get("smtpPort") or 465),
        "smtpUseTls": bool(raw.get("smtpUseTls", True)),
        "smtpUsername": str(raw.get("smtpUsername") or ""),
        "smtpPasswordSet": pwd_set,
        "smtpPasswordConfigured": pwd_set,
        "smtpPasswordEncrypted": is_aead_envelope(raw_pwd),
        "recipients": [str(item) for item in (raw.get("recipients") or []) if str(item).strip()],
        "pushEmails": [str(item) for item in (raw.get("pushEmails") or []) if str(item).strip()],
        "pairingWaitingThreshold": threshold,
        "attachSourceJson": bool(raw.get("attachSourceJson", False)),
        "events": {
            "batchJobErrors": True,
            "batchBlocker": True,
            "scheduleTriggerFailed": True,
        },
        "lastResult": raw.get("lastResult"),
    }


def record_alert_result(
    session: Session,
    row: WorkbenchSettingsRow,
    *,
    ok: bool,
    message: str,
    event: str,
    level: str | None = None,
    category: str | None = None,
    job_id: str | None = None,
    subject: str | None = None,
    attachment: dict[str, Any] | None = None,
) -> None:
    raw = _alerts_raw(row)
    result: dict[str, Any] = {
        "ok": bool(ok),
        "message": (message or "")[:500],
        "event": event,
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    if level:
        result["level"] = str(level)[:8]
    if category:
        result["category"] = str(category)[:120]
    if job_id:
        result["jobId"] = str(job_id)[:200]
    if subject:
        result["subject"] = str(subject)[:300]
    if isinstance(attachment, dict):
        result["attachment"] = attachment
    raw["lastResult"] = result
    # 保留 alertState（若调用方已写入）
    if "alertState" not in raw or not isinstance(raw.get("alertState"), dict):
        raw["alertState"] = {}
    row.alerts_json = raw
    row.updated_at = datetime.now(timezone.utc)
    session.add(row)


def _normalize_alerts_update(existing: dict[str, Any], payload: dict) -> dict[str, Any]:
    next_cfg = {**existing}
    if "enabled" in payload:
        next_cfg["enabled"] = bool(payload.get("enabled"))
    if "smtpHost" in payload:
        from app.services.alert_notify import normalize_smtp_host

        next_cfg["smtpHost"] = normalize_smtp_host(payload.get("smtpHost"))[:200]
    if "smtpPort" in payload:
        try:
            port = int(payload.get("smtpPort"))
        except (TypeError, ValueError) as exc:
            raise ApiError(400, "validation_error", "SMTP 端口须为数字") from exc
        if port < 1 or port > 65535:
            raise ApiError(400, "validation_error", "SMTP 端口不合法")
        next_cfg["smtpPort"] = port
    if "smtpUseTls" in payload:
        next_cfg["smtpUseTls"] = bool(payload.get("smtpUseTls"))
    if "smtpUsername" in payload:
        next_cfg["smtpUsername"] = str(payload.get("smtpUsername") or "").strip()[:200]
    if "smtpPassword" in payload:
        password = str(payload.get("smtpPassword") or "")
        # Empty string or masked placeholder preserves existing stored ciphertext/password
        if password.strip() and password.strip() != MASKED_PASSWORD_PLACEHOLDER:
            clipped = password[:500]
            ring = load_keyring_from_env()
            if ring.has_keys():
                next_cfg["smtpPassword"] = encrypt_secret(clipped, purpose="smtp_password", keyring=ring)
            else:
                next_cfg["smtpPassword"] = clipped
    # 发件人由 SMTP 账号自动决定，忽略客户端传入的 smtpFrom
    next_cfg["smtpFrom"] = ""
    if "recipients" in payload:
        raw_list = payload.get("recipients")
        if not isinstance(raw_list, list):
            raise ApiError(400, "validation_error", "收件人须为数组")
        recipients: list[str] = []
        for item in raw_list:
            value = str(item or "").strip()
            if not value:
                continue
            if len(value) > 200 or not _EMAIL.match(value):
                raise ApiError(400, "validation_error", f"邮箱不合法：{value}")
            if value not in recipients:
                recipients.append(value)
        if len(recipients) > 30:
            raise ApiError(400, "validation_error", "收件人最多 30 个")
        next_cfg["recipients"] = recipients
    if "pushEmails" in payload:
        raw_push_list = payload.get("pushEmails")
        if not isinstance(raw_push_list, list):
            raise ApiError(400, "validation_error", "推送邮箱须为数组")
        push_emails: list[str] = []
        seen_push: set[str] = set()
        for item in raw_push_list:
            value = str(item or "").strip().lower()
            if not value:
                continue
            if len(value) > 200 or not _EMAIL.match(value):
                raise ApiError(400, "validation_error", f"推送邮箱不合法：{item}")
            if value not in seen_push:
                seen_push.add(value)
                push_emails.append(value)
        if len(push_emails) > 50:
            raise ApiError(400, "validation_error", "推送邮箱最多 50 个")
        next_cfg["pushEmails"] = push_emails
    if "pairingWaitingThreshold" in payload:
        try:
            threshold = int(payload.get("pairingWaitingThreshold"))
        except (TypeError, ValueError) as exc:
            raise ApiError(400, "validation_error", "待配对积压阈值须为数字") from exc
        if threshold < 1 or threshold > 1000:
            raise ApiError(400, "validation_error", "待配对积压阈值须在 1–1000")
        next_cfg["pairingWaitingThreshold"] = threshold
    if "attachSourceJson" in payload:
        next_cfg["attachSourceJson"] = bool(payload.get("attachSourceJson"))
    # 重要事件由系统固定识别，不允许关闭
    next_cfg["events"] = dict(DEFAULT_ALERTS["events"])
    if "alertState" not in next_cfg or not isinstance(next_cfg.get("alertState"), dict):
        next_cfg["alertState"] = existing.get("alertState") if isinstance(existing.get("alertState"), dict) else {}
    # 保留零 DDL 多时刻调度覆写（若存在）
    if existing.get("scheduleTimeOverride") and "scheduleTimeOverride" not in next_cfg:
        next_cfg["scheduleTimeOverride"] = existing["scheduleTimeOverride"]
    return next_cfg


def _default_retention_days(settings: Settings) -> int:
    try:
        val = int(getattr(settings, "file_retention_days", 7))
    except (TypeError, ValueError):
        val = 7
    return max(0, min(365, val))


def _retention_days(row: WorkbenchSettingsRow) -> int:
    raw = getattr(row, "file_retention_days", None)
    if raw is None:
        return 7
    try:
        return max(0, min(365, int(raw)))
    except (TypeError, ValueError):
        return 7


def _old_source_mode(row: WorkbenchSettingsRow) -> str:
    mode = str(getattr(row, "old_source_mode", None) or "LOCAL_DIR").strip().upper()
    return mode if mode in OLD_SOURCE_MODES else "LOCAL_DIR"


def public_llm_assist(row: WorkbenchSettingsRow) -> dict[str, Any]:
    raw = row.llm_assist_json if isinstance(getattr(row, "llm_assist_json", None), dict) else {}
    return normalize_llm_assist_config(raw)


def _default_interval_minutes(settings: Settings) -> int:
    raw = getattr(settings, "batch_schedule_interval_minutes", MAX_INTERVAL_MINUTES)
    return normalize_interval_minutes(raw, default=MAX_INTERVAL_MINUTES)


def _interval_minutes(row: WorkbenchSettingsRow) -> int:
    raw = getattr(row, "schedule_interval_minutes", None)
    return normalize_interval_minutes(raw, default=MAX_INTERVAL_MINUTES)


def resolve_effective_schedule_time(row: WorkbenchSettingsRow) -> str:
    """Resolve effective schedule_time, preferring zero-DDL alerts_json.scheduleTimeOverride when present."""
    raw_alerts = row.alerts_json if isinstance(getattr(row, "alerts_json", None), dict) else {}
    override = str(raw_alerts.get("scheduleTimeOverride") or "").strip()
    if override:
        normalized = normalize_schedule_time(override)
        if normalized:
            return normalized
    return str(row.schedule_time or DEFAULT_SCHEDULE_TIME)


def _write_schedule_time_compat(session: Session, row: WorkbenchSettingsRow, canonical: str) -> None:
    """Persist multi-slot schedule_time without DDL when legacy MySQL column length < len(canonical)."""
    normalized = normalize_schedule_time(canonical) or canonical
    st_col_len = _get_schedule_time_column_length(session)
    current_alerts = dict(row.alerts_json) if isinstance(getattr(row, "alerts_json", None), dict) else {}
    if st_col_len is not None and st_col_len < len(normalized):
        first_slot = normalized.split(",", 1)[0].strip()[:st_col_len]
        row.schedule_time = first_slot
        current_alerts["scheduleTimeOverride"] = normalized
        row.alerts_json = current_alerts
        logger.info(
            "workbench_settings.schedule_time column length=%s < %s; persisted full schedule %r "
            "via zero-DDL alerts_json.scheduleTimeOverride (column holds %r)",
            st_col_len,
            len(normalized),
            normalized,
            first_slot,
        )
    else:
        row.schedule_time = normalized
        if "scheduleTimeOverride" in current_alerts:
            current_alerts.pop("scheduleTimeOverride", None)
            row.alerts_json = current_alerts


def _public(row: WorkbenchSettingsRow) -> dict:
    interval = _interval_minutes(row)
    effective_time = resolve_effective_schedule_time(row)
    return {
        "focusFields": list(row.focus_fields or []),
        "scheduleEnabled": bool(row.schedule_enabled),
        "scheduleTime": effective_time,
        "scheduleIntervalMinutes": interval,
        "scheduleSummary": format_schedule_summary(effective_time, interval),
        "scheduleCron": time_to_cron(effective_time),
        "scanPrefix": row.scan_prefix or "",
        "oldSourceMode": _old_source_mode(row),
        "oldScanPrefix": getattr(row, "old_scan_prefix", None) or "",
        "fileRetentionDays": _retention_days(row),
        "alerts": public_alerts(row),
        "llmAssist": public_llm_assist(row),
        "updatedAt": row.updated_at.isoformat(),
    }


_SCHEDULE_TIME_LEN_CACHE: dict[int, int | None] = {}


def _get_schedule_time_column_length(session: Session) -> int | None:
    """Return MySQL workbench_settings.schedule_time VARCHAR length (cached per engine), or None if unknown/non-MySQL."""
    try:
        bind = session.get_bind()
        if bind is None or getattr(getattr(bind, "dialect", None), "name", "") != "mysql":
            return None
        cache_key = id(bind.engine if hasattr(bind, "engine") else bind)
        if cache_key in _SCHEDULE_TIME_LEN_CACHE:
            return _SCHEDULE_TIME_LEN_CACHE[cache_key]
        from sqlalchemy import inspect as sa_inspect

        insp = sa_inspect(bind)
        cols = {c["name"]: c for c in insp.get_columns("workbench_settings")}
        st_col = cols.get("schedule_time")
        st_len = getattr(st_col["type"], "length", None) if st_col else None
        resolved = int(st_len) if isinstance(st_len, int) else None
        if resolved is not None and resolved >= 64:
            # Only permanently cache upgraded length so DBA ALTER TABLE takes effect cleanly on next restart
            _SCHEDULE_TIME_LEN_CACHE[cache_key] = resolved
        return resolved
    except Exception:  # noqa: BLE001
        return None


def ensure_settings(session: Session, settings: Settings) -> WorkbenchSettingsRow:
    row = session.get(WorkbenchSettingsRow, SETTINGS_ID)
    if row is not None:
        stored = [str(item) for item in (row.focus_fields or [])]
        dirty = False
        if stored == list(LEGACY_DEFAULT_CORE_FIELDS):
            row.focus_fields = list(DEFAULT_CORE_FIELDS)
            dirty = True
        if getattr(row, "alerts_json", None) is None:
            row.alerts_json = dict(DEFAULT_ALERTS)
            dirty = True
        if getattr(row, "llm_assist_json", None) is None:
            row.llm_assist_json = dict(DEFAULT_LLM_ASSIST_CONFIG)
            dirty = True
        elif isinstance(row.llm_assist_json, dict) and row.llm_assist_json.get("timeoutSeconds") in (8, 8.0):
            upgraded_llm = dict(row.llm_assist_json)
            upgraded_llm["timeoutSeconds"] = DEFAULT_LLM_ASSIST_CONFIG["timeoutSeconds"]
            row.llm_assist_json = upgraded_llm
            dirty = True
        if getattr(row, "file_retention_days", None) is None:
            row.file_retention_days = _default_retention_days(settings)
            dirty = True
        if getattr(row, "schedule_interval_minutes", None) is None:
            row.schedule_interval_minutes = _default_interval_minutes(settings)
            dirty = True
        prev_schedule_time = row.schedule_time
        prev_interval = getattr(row, "schedule_interval_minutes", None)
        prev_alerts = dict(row.alerts_json) if isinstance(getattr(row, "alerts_json", None), dict) else None
        upgraded_schedule = False
        has_override = bool(
            isinstance(getattr(row, "alerts_json", None), dict)
            and str(row.alerts_json.get("scheduleTimeOverride") or "").strip()
        )
        if (
            row.schedule_time == "08:00"
            and not has_override
            and prev_interval == 60
            and (settings.batch_cron or "").strip() == DEFAULT_SCHEDULE_CRON
            and _default_interval_minutes(settings) == MAX_INTERVAL_MINUTES
        ):
            _write_schedule_time_compat(session, row, DEFAULT_SCHEDULE_TIME)
            row.schedule_interval_minutes = MAX_INTERVAL_MINUTES
            upgraded_schedule = True
            dirty = True
        if not getattr(row, "old_source_mode", None):
            row.old_source_mode = "LOCAL_DIR"
            dirty = True
        if getattr(row, "old_scan_prefix", None) is None:
            row.old_scan_prefix = ""
            dirty = True
        if dirty:
            prev_updated_at = row.updated_at
            row.updated_at = datetime.now(timezone.utc)
            try:
                with session.begin_nested():
                    session.flush()
            except SQLAlchemyError as exc:
                # Defense-in-depth: never let an opportunistic read-path auto-upgrade
                # (e.g. legacy MySQL VARCHAR(5) schedule_time errno 1406, or concurrent
                # InnoDB lock contention 1205/1213 right after redeploy) crash GET endpoints with 503.
                logger.warning(
                    "workbench_settings opportunistic auto-upgrade skipped due to DB error: %s",
                    exc,
                )
                if upgraded_schedule:
                    row.schedule_time = prev_schedule_time
                    row.schedule_interval_minutes = prev_interval
                    if prev_alerts is not None:
                        row.alerts_json = prev_alerts
                row.updated_at = prev_updated_at
                try:
                    session.expire(row)
                except Exception:  # noqa: BLE001
                    pass
        return row
    now = datetime.now(timezone.utc)
    default_old_mode = "S3_PREFIX" if (getattr(settings, "old_s3_prefix", "") or "").strip() else "LOCAL_DIR"
    default_old_prefix = (getattr(settings, "old_s3_prefix", "") or "").strip()
    initial_schedule_time = cron_to_time(settings.batch_cron)
    initial_alerts = dict(DEFAULT_ALERTS)
    st_col_len = _get_schedule_time_column_length(session)
    if st_col_len is not None and st_col_len < len(initial_schedule_time):
        first_slot = initial_schedule_time.split(",", 1)[0].strip()[:st_col_len]
        initial_alerts["scheduleTimeOverride"] = initial_schedule_time
        logger.info(
            "workbench_settings.schedule_time column length=%s < %s; persisting full schedule %r "
            "via zero-DDL alerts_json.scheduleTimeOverride (column holds %r)",
            st_col_len,
            len(initial_schedule_time),
            initial_schedule_time,
            first_slot,
        )
        initial_schedule_time = first_slot
    row = WorkbenchSettingsRow(
        id=SETTINGS_ID,
        updated_at=now,
        focus_fields=_seed_focus(settings),
        schedule_enabled=bool(settings.batch_schedule_enabled),
        schedule_time=initial_schedule_time,
        schedule_interval_minutes=_default_interval_minutes(settings),
        scan_prefix="",
        old_source_mode=default_old_mode,
        old_scan_prefix=default_old_prefix,
        alerts_json=initial_alerts,
        llm_assist_json=dict(DEFAULT_LLM_ASSIST_CONFIG),
        file_retention_days=_default_retention_days(settings),
    )
    try:
        with session.begin_nested():
            session.add(row)
            session.flush()
    except IntegrityError:
        existing = session.get(WorkbenchSettingsRow, SETTINGS_ID)
        if existing is not None:
            return existing
        raise
    return row


def get_llm_assist_config(session: Session, settings: Settings) -> dict[str, Any]:
    row = ensure_settings(session, settings)
    return public_llm_assist(row)


def get_focus_fields(session: Session, settings: Settings) -> list[str]:
    row = ensure_settings(session, settings)
    fields = [str(item).strip() for item in (row.focus_fields or []) if str(item).strip()]
    return fields or list(DEFAULT_CORE_FIELDS)


def update_settings(session: Session, settings: Settings, payload: dict) -> WorkbenchSettingsRow:
    row = ensure_settings(session, settings)
    if "focusFields" in payload:
        raw = payload.get("focusFields")
        if not isinstance(raw, list) or not raw:
            raise ApiError(400, "validation_error", "至少选择一个关注字段")
        fields: list[str] = []
        for item in raw:
            key = str(item).strip()
            if key not in ALLOWED_FOCUS_FIELDS:
                raise ApiError(400, "validation_error", f"未知关注字段：{key}")
            if key not in fields:
                fields.append(key)
        row.focus_fields = fields
    if "scheduleEnabled" in payload:
        row.schedule_enabled = bool(payload.get("scheduleEnabled"))
    if "scheduleTime" in payload:
        value = str(payload.get("scheduleTime") or "")
        time_to_cron(value)
        _write_schedule_time_compat(session, row, normalize_schedule_time(value) or value)
    if "scheduleIntervalMinutes" in payload:
        raw_interval = payload.get("scheduleIntervalMinutes")
        if isinstance(raw_interval, bool):
            raise ApiError(
                400,
                "validation_error",
                f"执行间隔须为 {MIN_INTERVAL_MINUTES}–{MAX_INTERVAL_MINUTES} 的整数（分钟）",
            )
        try:
            interval = int(raw_interval)
        except (TypeError, ValueError) as exc:
            raise ApiError(
                400,
                "validation_error",
                f"执行间隔须为 {MIN_INTERVAL_MINUTES}–{MAX_INTERVAL_MINUTES} 的整数（分钟）",
            ) from exc
        if interval < MIN_INTERVAL_MINUTES or interval > MAX_INTERVAL_MINUTES:
            raise ApiError(
                400,
                "validation_error",
                f"执行间隔须在 {MIN_INTERVAL_MINUTES}–{MAX_INTERVAL_MINUTES} 分钟之间（1440 表示每天仅执行一次）",
            )
        row.schedule_interval_minutes = interval
    if "scanPrefix" in payload:
        prefix = str(payload.get("scanPrefix") or "").strip()
        if len(prefix) > 300 or ".." in prefix:
            raise ApiError(400, "validation_error", "扫描前缀不合法")
        row.scan_prefix = prefix
    if "oldSourceMode" in payload:
        mode = str(payload.get("oldSourceMode") or "").strip().upper()
        if mode not in OLD_SOURCE_MODES:
            raise ApiError(400, "validation_error", "oldSourceMode 必须为 LOCAL_DIR 或 S3_PREFIX")
        row.old_source_mode = mode
    if "oldScanPrefix" in payload:
        old_prefix = str(payload.get("oldScanPrefix") or "").strip()
        if len(old_prefix) > 300 or ".." in old_prefix:
            raise ApiError(400, "validation_error", "旧合同扫描前缀不合法")
        row.old_scan_prefix = old_prefix
    if "fileRetentionDays" in payload:
        raw_days = payload.get("fileRetentionDays")
        if isinstance(raw_days, bool):
            raise ApiError(400, "validation_error", "本地保单原件保留天数须为 0–365 的整数")
        try:
            days = int(raw_days)
        except (TypeError, ValueError) as exc:
            raise ApiError(400, "validation_error", "本地保单原件保留天数须为 0–365 的整数") from exc
        if days < 0 or days > 365:
            raise ApiError(400, "validation_error", "本地保单原件保留天数须在 0–365 之间")
        row.file_retention_days = days
    if "alerts" in payload:
        alerts_payload = payload.get("alerts")
        if not isinstance(alerts_payload, dict):
            raise ApiError(400, "validation_error", "alerts 须为对象")
        row.alerts_json = _normalize_alerts_update(_alerts_raw(row), alerts_payload)
    if "llmAssist" in payload:
        llm_payload = payload.get("llmAssist")
        if not isinstance(llm_payload, dict):
            raise ApiError(400, "validation_error", "llmAssist 须为对象")
        existing_llm = row.llm_assist_json if isinstance(getattr(row, "llm_assist_json", None), dict) else {}
        row.llm_assist_json = normalize_llm_assist_config({**existing_llm, **llm_payload})
    row.updated_at = datetime.now(timezone.utc)
    try:
        with session.begin_nested():
            session.flush()
    except DataError as exc:
        if "schedule_time" in str(exc).lower():
            raise ApiError(
                400,
                "validation_error",
                "当前数据库 workbench_settings.schedule_time 列长度仍为旧版（如 VARCHAR(5)），暂仅支持填写单个时刻（如 11:30）；"
                "如需配置多时刻（如 11:30,16:30），请先联系 DBA 执行 docs/mysql-migration-v3.sql 的 6b 段扩展为 VARCHAR(64)。",
            ) from exc
        raise
    return row


def public_settings(session: Session, settings: Settings) -> dict:
    return _public(ensure_settings(session, settings))

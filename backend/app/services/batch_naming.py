from __future__ import annotations

import re
from datetime import datetime
from typing import Any

# =============================================================================
# IntelliDiff 统一业务命名与自动命名规则（后端权威实现）
# 原则：展示名称与系统内部 ID / 枚举解耦；不修改数据库字段、枚举值与接口协议。
# =============================================================================

SOURCE_LABELS: dict[str, str] = {
    "QINGCLOUD_LOCAL": "对象存储 + 本地打印商",
    "QINGCLOUD_ORACLE": "对象存储 + Oracle",
    "QINGCLOUD_MYSQL": "对象存储 + MySQL",
    "LEGACY_S3_LOCAL": "对象存储 + 本地目录",
    "QINGCLOUD": "对象存储 + 本地目录",
}

TRIGGER_LABELS: dict[str, str] = {
    "MANUAL": "手动触发",
    "SCHEDULE": "定时调度",
    "SCHEDULED": "定时调度",
    "RESUME": "断点续跑",
}

ACTOR_LABELS: dict[str, str] = {
    "scheduler": "系统定时任务",
    "manual": "手动发起",
}

_JOB_TYPE_SCENE_PREFIX: dict[str, tuple[str, str]] = {
    # job_type -> (manual_label, scheduled_label)
    "CONTRACT_COMPARE": ("保单批量核验", "保单定时核验"),
    "PRODUCT_MANUAL_COMPARE": ("产品说明书批量核验", "产品说明书定时核验"),
    "DOCUMENT_COMPARE": ("文档批量比对", "文档定时比对"),
}

_LEGACY_JOB_NAME_RE = re.compile(
    r"^(?:合同比对|合同对比)\s+"
    r"(?P<source>QINGCLOUD_LOCAL|QINGCLOUD_ORACLE|QINGCLOUD_MYSQL|LEGACY_S3_LOCAL|QINGCLOUD)\s+"
    r"(?P<rest>.+?)$"
)

_WINDOW_LABEL_RE = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2})\s*\[\s*(?P<start>\d{2}:\d{2})\s*,\s*(?P<end>\d{2}:\d{2})\s*\)$"
)


def format_batch_source_label(source: str | None) -> str:
    key = str(source or "").strip().upper()
    if not key:
        return "—"
    return SOURCE_LABELS.get(key, key)


def format_batch_trigger_label(trigger: str | None) -> str:
    key = str(trigger or "").strip().upper()
    if not key:
        return "—"
    return TRIGGER_LABELS.get(key, key)


def format_batch_actor_label(actor: str | None) -> str:
    raw = str(actor or "").strip()
    if not raw:
        return "—"
    return ACTOR_LABELS.get(raw.lower(), raw)


def _scene_prefix(job_type: str | None, trigger: str | None) -> str:
    jt = str(job_type or "CONTRACT_COMPARE").strip().upper()
    trig = str(trigger or "MANUAL").strip().upper()
    manual_label, sched_label = _JOB_TYPE_SCENE_PREFIX.get(jt, ("批量核验", "定时核验"))
    return sched_label if trig in {"SCHEDULE", "SCHEDULED"} else manual_label


def _compact_date(date_str: str, *, reference_year: int | None = None) -> str:
    """Convert same-year YYYY-MM-DD to MM-DD; preserve full YYYY-MM-DD across years."""
    s = str(date_str or "").strip()
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        if reference_year is not None and s[:4].isdigit() and int(s[:4]) != reference_year:
            return s
        return s[5:]
    return s


def _format_window_suffix(
    business_date: str,
    start_time: str,
    end_time: str,
    *,
    reference_year: int | None = None,
) -> str:
    md = _compact_date(business_date, reference_year=reference_year)
    st = str(start_time or "").strip()
    et = str(end_time or "").strip()
    if not md:
        return ""
    # Full-day window [00:00, 24:00) needs no redundant time range in display name
    if (not st and not et) or (st == "00:00" and et == "24:00"):
        return md
    if st and et:
        return f"{md} {st}–{et}"
    if st:
        return f"{md} {st}起"
    return md


def next_batch_sequence_no(existing_names: list[str] | tuple[str, ...], base_name: str) -> int:
    """Compute next monotonic sequence number for identical base names.

    Resilient to deleted historical jobs (e.g. if #2 is deleted while #3 exists,
    returns 4 instead of colliding with #3).
    """
    base = str(base_name or "").strip()
    if not base:
        return 1
    max_seq = 0
    prefix = f"{base} #"
    for raw in existing_names:
        name = str(raw or "").strip()
        if name == base:
            max_seq = max(max_seq, 1)
        elif name.startswith(prefix):
            tail = name[len(prefix):].strip()
            if tail.isdigit():
                max_seq = max(max_seq, int(tail))
    return max_seq + 1


def build_batch_job_name(
    *,
    job_type: str = "CONTRACT_COMPARE",
    trigger: str = "MANUAL",
    now_local: datetime | None = None,
    business_date: str = "",
    start_time: str = "",
    end_time: str = "",
    sequence_no: int = 1,
) -> str:
    """Generate a concise, business-readable batch job display name.

    Format:
      - Full-day window:    ``保单批量核验 · 12-18`` (2nd run: ``保单批量核验 · 12-18 #2``)
      - Partial window:     ``保单批量核验 · 12-18 09:00–12:00``
      - No explicit window: ``保单定时核验 · 12-18 08:00``

    Technical identifiers (pipeline source enum, job ID, interval brackets) are
    intentionally excluded from the display name and exposed as independent fields.
    """
    prefix = _scene_prefix(job_type, trigger)
    ref_year = now_local.year if now_local is not None else None
    if business_date:
        suffix = _format_window_suffix(
            business_date,
            start_time,
            end_time,
            reference_year=ref_year,
        )
    elif now_local is not None:
        suffix = now_local.strftime("%m-%d %H:%M")
    else:
        suffix = ""

    base = f"{prefix} · {suffix}" if suffix else prefix
    if sequence_no > 1:
        return f"{base} #{sequence_no}"
    return base


def format_batch_job_display_name(
    raw_name: str | None,
    *,
    trigger: str | None = None,
    job_type: str | None = None,
    fallback_id: str = "",
) -> str:
    """Format both new and legacy historical batch job names for clean display.

    Historical names such as:
      - ``合同比对 QINGCLOUD_LOCAL 2026-12-18 [00:00, 10:00)``
      - ``合同比对 QINGCLOUD_LOCAL 12-18 10:00``
    are normalized losslessly at display time without mutating stored DB records.
    """
    text = str(raw_name or "").strip()
    if not text:
        return fallback_id or "未命名批量任务"

    m = _LEGACY_JOB_NAME_RE.match(text)
    if not m:
        return text

    prefix = _scene_prefix(job_type or "CONTRACT_COMPARE", trigger or "MANUAL")
    rest = m.group("rest").strip()
    wm = _WINDOW_LABEL_RE.match(rest)
    if wm:
        suffix = _format_window_suffix(wm.group("date"), wm.group("start"), wm.group("end"))
        return f"{prefix} · {suffix}" if suffix else prefix

    # Fallback: legacy "MM-DD HH:MM" or other compact timestamp
    return f"{prefix} · {rest}" if rest else prefix


def format_batch_job_summary_dict(entry: dict[str, Any]) -> dict[str, Any]:
    """Attach/normalize human-readable display fields without breaking raw keys."""
    raw_name = str(entry.get("name") or "")
    entry["displayName"] = format_batch_job_display_name(
        raw_name,
        trigger=str(entry.get("trigger") or ""),
        job_type=str(entry.get("jobType") or "CONTRACT_COMPARE"),
        fallback_id=str(entry.get("jobId") or entry.get("id") or ""),
    )
    return entry

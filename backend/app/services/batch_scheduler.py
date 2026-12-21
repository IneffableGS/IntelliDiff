from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Callable

from fastapi import FastAPI

from app.core.config import Settings

logger = logging.getLogger(__name__)

MAX_INTERVAL_MINUTES = 1440
MIN_INTERVAL_MINUTES = 1
DEFAULT_SCHEDULE_TIME = "11:30,16:30"
DEFAULT_SCHEDULE_CRON = "30 11,16 * * *"


def _resolve_timezone(timezone_name: str) -> tzinfo:
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(timezone_name)
    except Exception:  # noqa: BLE001
        return timezone(timedelta(hours=8))


def parse_schedule_time(schedule_time: str) -> tuple[int, int] | None:
    parts = (schedule_time or "").strip().split(":")
    if len(parts) != 2 or not (parts[0].isdigit() and parts[1].isdigit()):
        return None
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return (hour, minute)


def parse_schedule_times(schedule_time: str) -> list[tuple[int, int]]:
    raw = (schedule_time or "").replace("，", ",").strip()
    if not raw:
        return []
    tokens = [tok.strip() for tok in raw.split(",") if tok.strip()]
    if not tokens:
        return []
    parsed_set: set[tuple[int, int]] = set()
    for tok in tokens:
        item = parse_schedule_time(tok)
        if item is None:
            return []
        parsed_set.add(item)
    return sorted(parsed_set)


def normalize_schedule_time(schedule_time: str) -> str | None:
    times = parse_schedule_times(schedule_time)
    if not times:
        return None
    return ",".join(f"{hour:02d}:{minute:02d}" for hour, minute in times)


def normalize_interval_minutes(
    interval_minutes: int | None, *, default: int = MAX_INTERVAL_MINUTES
) -> int:
    if interval_minutes is None:
        return max(MIN_INTERVAL_MINUTES, min(MAX_INTERVAL_MINUTES, int(default)))
    try:
        val = int(interval_minutes)
    except (TypeError, ValueError):
        return max(MIN_INTERVAL_MINUTES, min(MAX_INTERVAL_MINUTES, int(default)))
    if val <= 0:
        return MAX_INTERVAL_MINUTES
    return max(MIN_INTERVAL_MINUTES, min(MAX_INTERVAL_MINUTES, val))


def format_schedule_summary(schedule_time: str, interval_minutes: int | None = None) -> str:
    times = parse_schedule_times(schedule_time)
    if len(times) > 1:
        labels = "、".join(f"{hour:02d}:{minute:02d}" for hour, minute in times)
        return f"每天 {labels} 自动执行（共 {len(times)} 次）"
    hhmm = (
        f"{times[0][0]:02d}:{times[0][1]:02d}"
        if len(times) == 1
        else ((schedule_time or DEFAULT_SCHEDULE_TIME).strip() or DEFAULT_SCHEDULE_TIME)
    )
    mins = normalize_interval_minutes(interval_minutes, default=MAX_INTERVAL_MINUTES)
    if mins >= MAX_INTERVAL_MINUTES:
        return f"每天 {hhmm} 执行一次"
    if mins % 60 == 0:
        hours = mins // 60
        return f"每天 {hhmm} 开始，每隔 {hours} 小时执行一次"
    if mins > 60:
        hours, rem = divmod(mins, 60)
        return f"每天 {hhmm} 开始，每隔 {hours} 小时 {rem} 分钟执行一次"
    return f"每天 {hhmm} 开始，每隔 {mins} 分钟执行一次"


def compute_next_schedule_run(
    now_local: datetime,
    *,
    schedule_time: str,
    interval_minutes: int | None = MAX_INTERVAL_MINUTES,
    allow_equal: bool = False,
) -> datetime | None:
    """Compute the next local fire time for a daily fixed-slot or interval schedule.

    When ``schedule_time`` specifies multiple comma-separated HH:MM slots (e.g.
    ``"11:30,16:30"``), fires at each fixed slot every calendar day in ascending
    order, wrapping to the first slot of the next day after the last slot passes.
    When ``schedule_time`` is a single HH:MM, slots on day D start at D HH:MM and
    advance by ``interval_minutes`` while staying on day D (or once daily when
    ``interval_minutes >= 1440``). Deterministic and invariant across restarts.
    """
    times = parse_schedule_times(schedule_time)
    if not times:
        return None
    tz = now_local.tzinfo or timezone(timedelta(hours=8))

    if len(times) > 1:
        for hour, minute in times:
            slot = datetime(
                now_local.year,
                now_local.month,
                now_local.day,
                hour,
                minute,
                0,
                0,
                tzinfo=tz,
            )
            if slot > now_local or (allow_equal and slot == now_local):
                return slot
        next_day = now_local.date() + timedelta(days=1)
        first_hour, first_minute = times[0]
        return datetime(
            next_day.year,
            next_day.month,
            next_day.day,
            first_hour,
            first_minute,
            0,
            0,
            tzinfo=tz,
        )

    hour, minute = times[0]
    mins = normalize_interval_minutes(interval_minutes, default=MAX_INTERVAL_MINUTES)
    day_start = datetime(
        now_local.year,
        now_local.month,
        now_local.day,
        hour,
        minute,
        0,
        0,
        tzinfo=tz,
    )

    if mins >= MAX_INTERVAL_MINUTES:
        if day_start > now_local or (allow_equal and day_start == now_local):
            return day_start
        next_day = now_local.date() + timedelta(days=1)
        return datetime(
            next_day.year, next_day.month, next_day.day, hour, minute, 0, 0, tzinfo=tz
        )

    if now_local < day_start or (allow_equal and now_local == day_start):
        return day_start

    elapsed_seconds = (now_local - day_start).total_seconds()
    step_seconds = mins * 60
    steps = int(elapsed_seconds // step_seconds)
    if allow_equal and abs(elapsed_seconds - steps * step_seconds) < 1e-6:
        candidate = day_start + timedelta(minutes=steps * mins)
    else:
        candidate = day_start + timedelta(minutes=(steps + 1) * mins)

    if candidate.date() == now_local.date():
        return candidate

    next_day = now_local.date() + timedelta(days=1)
    return datetime(
        next_day.year, next_day.month, next_day.day, hour, minute, 0, 0, tzinfo=tz
    )


def build_daily_interval_trigger(
    schedule_time: str,
    interval_minutes: int | None,
    timezone_name: str,
):
    """Build an APScheduler BaseTrigger implementing daily fixed slots or start time + interval."""
    from apscheduler.triggers.base import BaseTrigger

    canonical = normalize_schedule_time(schedule_time)
    if canonical is None:
        raise ValueError(f"invalid schedule_time (expected HH:MM or HH:MM,HH:MM): {schedule_time}")
    tz = _resolve_timezone(timezone_name)
    mins = normalize_interval_minutes(interval_minutes, default=MAX_INTERVAL_MINUTES)

    class DailyIntervalTrigger(BaseTrigger):
        def __init__(self, start_time: str, step_minutes: int, target_tz: tzinfo) -> None:
            self.start_time = start_time
            self.interval_minutes = step_minutes
            self.timezone = target_tz

        def get_next_fire_time(
            self, previous_fire_time: datetime | None, now: datetime
        ) -> datetime | None:
            ref = now.astimezone(self.timezone)
            if previous_fire_time is not None:
                return compute_next_schedule_run(
                    previous_fire_time.astimezone(self.timezone),
                    schedule_time=self.start_time,
                    interval_minutes=self.interval_minutes,
                    allow_equal=False,
                )
            return compute_next_schedule_run(
                ref,
                schedule_time=self.start_time,
                interval_minutes=self.interval_minutes,
                allow_equal=True,
            )

        def __str__(self) -> str:
            return (
                f"daily_interval[start='{self.start_time}', "
                f"interval_minutes={self.interval_minutes}, tz='{timezone_name}']"
            )

    return DailyIntervalTrigger(canonical, mins, tz)


def get_next_scheduled_at(
    app: FastAPI,
    *,
    enabled: bool,
    schedule_time: str,
    timezone_name: str,
    interval_minutes: int | None = None,
) -> str | None:
    """Report the registered job's next fire time in ISO-8601 UTC."""
    from apscheduler.schedulers.base import STATE_RUNNING

    if not enabled:
        return None
    scheduler = getattr(app.state, "batch_scheduler", None)
    if scheduler is None or scheduler.state != STATE_RUNNING:
        return None
    job = scheduler.get_job("batch-daily")
    next_run = getattr(job, "next_run_time", None)
    if not isinstance(next_run, datetime):
        return None
    return next_run.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def parse_cron(cron: str):
    from apscheduler.triggers.cron import CronTrigger

    parts = cron.split()
    if len(parts) != 5:
        raise ValueError(f"invalid cron (need 5 fields): {cron}")
    minute, hour, day, month, day_of_week = parts
    return CronTrigger(
        minute=minute,
        hour=hour,
        day=day,
        month=month,
        day_of_week=day_of_week,
    )


def _cron_to_hhmm(cron: str) -> str | None:
    parts = (cron or "").split()
    if (
        len(parts) == 5
        and parts[0].isdigit()
        and parts[2] == "*"
        and parts[3] == "*"
        and parts[4] == "*"
    ):
        minute = int(parts[0])
        if not (0 <= minute <= 59):
            return None
        hour_tokens = [tok.strip() for tok in parts[1].split(",") if tok.strip()]
        if not hour_tokens or not all(tok.isdigit() for tok in hour_tokens):
            return None
        hours = sorted({int(tok) for tok in hour_tokens})
        if all(0 <= h <= 23 for h in hours):
            return ",".join(f"{h:02d}:{minute:02d}" for h in hours)
    return None


def apply_schedule(
    app: FastAPI,
    enabled: bool,
    cron: str,
    timezone_name: str,
    run_callable: Callable[[], None],
    *,
    schedule_time: str | None = None,
    interval_minutes: int | None = None,
):
    stop_scheduler(app)
    if not enabled:
        logger.info("batch scheduler disabled")
        return None
    resolved_time = (schedule_time or "").strip() or _cron_to_hhmm(cron)
    return _start(
        app,
        cron=cron,
        timezone_name=timezone_name,
        run_callable=run_callable,
        schedule_time=resolved_time,
        interval_minutes=interval_minutes,
    )


def start_scheduler(app: FastAPI, settings: Settings, run_callable: Callable[[], None]):
    return apply_schedule(
        app,
        bool(settings.batch_schedule_enabled),
        settings.batch_cron,
        settings.batch_timezone,
        run_callable,
        interval_minutes=getattr(settings, "batch_schedule_interval_minutes", MAX_INTERVAL_MINUTES),
    )


def _start(
    app: FastAPI,
    *,
    cron: str,
    timezone_name: str,
    run_callable: Callable[[], None],
    schedule_time: str | None = None,
    interval_minutes: int | None = None,
):
    from apscheduler.schedulers.background import BackgroundScheduler

    tz = _resolve_timezone(timezone_name)
    scheduler = BackgroundScheduler(timezone=tz)
    if schedule_time and parse_schedule_times(schedule_time):
        resolved_interval = normalize_interval_minutes(
            interval_minutes, default=MAX_INTERVAL_MINUTES
        )
        trigger = build_daily_interval_trigger(schedule_time, resolved_interval, timezone_name)
        desc = f"start={schedule_time} interval={resolved_interval}m"
    else:
        trigger = parse_cron(cron)
        desc = f"cron={cron}"

    def _wrapped() -> None:
        app.state.last_scheduled_at = (
            datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        )
        run_callable()

    scheduler.add_job(
        _wrapped,
        trigger=trigger,
        id="batch-daily",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=300,
    )
    scheduler.start()
    app.state.batch_scheduler = scheduler
    logger.info("batch scheduler started %s tz=%s", desc, timezone_name)
    return scheduler


def stop_scheduler(app: FastAPI) -> None:
    scheduler = getattr(app.state, "batch_scheduler", None)
    if scheduler is not None:
        scheduler.shutdown(wait=False)
        app.state.batch_scheduler = None


def apply_cleanup_schedule(
    app: FastAPI,
    retention_days: int,
    timezone_name: str,
    cleanup_callable: Callable[[], None],
    *,
    cron: str = "30 3 * * *",
):
    stop_cleanup_scheduler(app)
    if int(retention_days) <= 0:
        logger.info("ttl file cleanup scheduler disabled (retention_days=%s)", retention_days)
        return None
    try:
        from apscheduler.schedulers.background import BackgroundScheduler
    except ImportError:
        import threading

        stop_event = threading.Event()

        def _fallback_loop() -> None:
            while not stop_event.wait(timeout=86400.0):
                try:
                    cleanup_callable()
                except Exception:
                    logger.exception("scheduled ttl cleanup failed")

        thread = threading.Thread(
            target=_fallback_loop,
            name="ttl-cleanup-fallback",
            daemon=True,
        )
        thread.start()
        app.state.cleanup_scheduler_stop = stop_event
        logger.info("ttl file cleanup fallback loop started retention_days=%s", retention_days)
        return thread

    tz = _resolve_timezone(timezone_name)
    scheduler = BackgroundScheduler(timezone=tz)
    trigger = parse_cron(cron)

    def _wrapped_cleanup() -> None:
        try:
            cleanup_callable()
        except Exception:
            logger.exception("scheduled ttl cleanup failed")

    scheduler.add_job(
        _wrapped_cleanup,
        trigger=trigger,
        id="ttl-cleanup-daily",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()
    app.state.cleanup_scheduler = scheduler
    logger.info(
        "ttl file cleanup scheduler started retention_days=%s cron=%s tz=%s",
        retention_days,
        cron,
        timezone_name,
    )
    return scheduler


def stop_cleanup_scheduler(app: FastAPI) -> None:
    stop_event = getattr(app.state, "cleanup_scheduler_stop", None)
    if stop_event is not None:
        stop_event.set()
        app.state.cleanup_scheduler_stop = None
    scheduler = getattr(app.state, "cleanup_scheduler", None)
    if scheduler is not None:
        scheduler.shutdown(wait=False)
        app.state.cleanup_scheduler = None

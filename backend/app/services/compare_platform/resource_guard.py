"""Resource Profile Governance, Payload Budgets, Filename Sanitization & Bounded Execution.

Centralizes resource governance for all multi-format engines across both FastAPI
(`UnifiedCompareService`) and the stdlib CLI bridge (`cli_runner.py`):
- Enforces per-`ResourceProfile` file-size budgets, timeout limits, and concurrency caps.
- Sanitizes uploaded filenames (strips directory traversal & control chars) before
  persisting or returning metadata.
- Provides a thread-safe bounded semaphore (`try_acquire_slot`) for backpressure
  so concurrent multi-format requests cannot exhaust host CPU or memory.
"""

from __future__ import annotations

import re
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Iterator

from app.services.compare_platform.registry import EngineRouteError, ResourceProfile

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]+")


@dataclass(frozen=True)
class ProfileBudget:
    profile: str
    max_file_bytes: int
    timeout_seconds: float
    max_concurrent: int


PROFILE_BUDGETS: dict[str, ProfileBudget] = {
    ResourceProfile.LIGHT_INLINE.value: ProfileBudget(
        profile=ResourceProfile.LIGHT_INLINE.value,
        max_file_bytes=20 * 1024 * 1024,
        timeout_seconds=15.0,
        max_concurrent=8,
    ),
    ResourceProfile.MEDIUM_WORKER.value: ProfileBudget(
        profile=ResourceProfile.MEDIUM_WORKER.value,
        max_file_bytes=40 * 1024 * 1024,
        timeout_seconds=30.0,
        max_concurrent=4,
    ),
    ResourceProfile.HEAVY_ISOLATED_SUBPROCESS.value: ProfileBudget(
        profile=ResourceProfile.HEAVY_ISOLATED_SUBPROCESS.value,
        max_file_bytes=50 * 1024 * 1024,
        timeout_seconds=120.0,
        max_concurrent=2,
    ),
}

_SEMAPHORES: dict[str, threading.BoundedSemaphore] = {
    key: threading.BoundedSemaphore(budget.max_concurrent)
    for key, budget in PROFILE_BUDGETS.items()
}


def get_profile_budget(resource_profile: str | None) -> ProfileBudget:
    key = str(resource_profile or ResourceProfile.LIGHT_INLINE.value)
    return PROFILE_BUDGETS.get(key, PROFILE_BUDGETS[ResourceProfile.LIGHT_INLINE.value])


def sanitize_filename(raw_name: str | None, fallback: str = "document") -> str:
    """Strip path traversal segments and ASCII control characters from uploaded filenames."""
    if not raw_name:
        return fallback
    cleaned = _CONTROL_CHARS_RE.sub("", str(raw_name)).replace("\\", "/").strip()
    base = PurePosixPath(cleaned).name.strip()
    if not base or base in {".", ".."}:
        return fallback
    return base[:260]


def enforce_payload_budget(
    resource_profile: str,
    baseline_bytes: bytes,
    target_bytes: bytes,
) -> ProfileBudget:
    """Validate input payload sizes against the active ResourceProfile budget."""
    budget = get_profile_budget(resource_profile)
    if len(baseline_bytes) > budget.max_file_bytes or len(target_bytes) > budget.max_file_bytes:
        mb = budget.max_file_bytes // (1024 * 1024)
        raise EngineRouteError(
            "payload_too_large",
            f"文件体积超出当前引擎资源档位上限（{budget.profile}: 最大 {mb} MiB/侧）",
            status_code=413,
        )
    return budget


@contextmanager
def acquire_execution_slot(resource_profile: str, *, wait_timeout: float = 0.25) -> Iterator[ProfileBudget]:
    """Acquire a bounded concurrency slot for the engine's ResourceProfile or fail fast with HTTP 429."""
    budget = get_profile_budget(resource_profile)
    sem = _SEMAPHORES.get(budget.profile)
    if sem is None:
        yield budget
        return
    acquired = sem.acquire(blocking=True, timeout=wait_timeout)
    if not acquired:
        raise EngineRouteError(
            "concurrency_limit_exceeded",
            f"当前对比执行槽位已满（{budget.profile} 并发上限 {budget.max_concurrent}），请稍后重试",
            status_code=429,
        )
    try:
        yield budget
    finally:
        sem.release()

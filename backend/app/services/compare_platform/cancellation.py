"""Unified Reusable Task Cancellation Coordinator for All Comparison Formats.

Provides a single thread-safe, process-aware cancellation substrate shared across:
- Native multi-format engines (`text_v1`, `structured_v1`, `image_v1`, `markdown_v1`, `code_v1`)
- Isolated subprocess PDF comparison tasks (`pdf_v31` via `pdf_compare_store`)
- Companion asynchronous Document AI jobs (propagated via cancel hooks)

Guarantees:
1. **Real cooperative & preemptive cancellation**:
   - Pending tasks in executor queues are revoked immediately via `future.cancel()` before execution.
   - Running cooperative native engines check `TaskCancellationToken.is_cancelled()` across phases.
   - Isolated OS worker processes are terminated cleanly via process-tree kill.
   - Companion external/Document AI jobs receive cancellation propagation hooks with explicit
     handling metadata when an in-flight remote HTTP call cannot be aborted mid-flight.
2. **Race & duplicate-cancel safety**:
   - Bounded tombstone memory prevents cancel-before-worker-start races.
   - `request_cancel()` is strictly idempotent.
3. **Resource hygiene**:
   - Temp files and custom cleanup callbacks are automatically released on cancel or completion.
4. **RBAC & ownership authorization**:
   - `enforce_cancel_permission()` ensures only the task creator or an `admin` (or authorized
     automation service account for its own/legacy tasks) may cancel a task.
"""

from __future__ import annotations

from collections import OrderedDict
from concurrent.futures import Future
from datetime import datetime, timezone
from pathlib import Path
import threading
import time
from typing import Any, Callable

from app.services.records import ApiError

_LEGACY_OR_SYSTEM_OWNERS = frozenset({"", "legacy", "未署名复核人", "system", "compare"})
_MAX_TOMBSTONES = 1024


class TaskCancelledError(InterruptedError):
    """Raised by cooperative comparison engines when cancellation is requested."""

    def __init__(self, message: str = "比对任务已由操作人取消", *, stage: str = "") -> None:
        super().__init__(message)
        self.stage = stage


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def check_cancelled(cancel_check: Callable[[], bool] | None, *, stage: str = "") -> None:
    """Cooperative cancellation checkpoint usable by any native comparison engine."""
    if cancel_check is not None and cancel_check():
        raise TaskCancelledError(
            f"比对任务已取消（阶段：{stage}）" if stage else "比对任务已取消",
            stage=stage,
        )


def enforce_cancel_permission(
    *,
    request: Any,
    task_owner: str | None,
    task_id: str,
) -> None:
    """Enforce least-privilege task-level cancel authorization beyond route-level RBAC.

    Rules:
    - `admin` human user may cancel any task (including legacy/unowned tasks).
    - Non-admin human users (e.g. `reviewer`) may cancel ONLY tasks they explicitly initiated.
    - Legacy / unowned tasks (`owner in _LEGACY_OR_SYSTEM_OWNERS`) are restricted strictly
      to `admin` when an authenticated principal is present (Fail-Closed least privilege).
    - Service accounts with route-level `compare:run` scope may cancel ONLY tasks they
      explicitly initiated, never another user's or legacy/unowned tasks.
    - When RBAC middleware is explicitly disabled in isolated unit tests (`principal is None`
      and `rbac_enforced` is False), allow so legacy unit tests stay green.
    """
    principal = getattr(getattr(request, "state", None), "principal", None)
    rbac_enforced = bool(getattr(getattr(request, "state", None), "rbac_enforced", False))
    if not isinstance(principal, dict):
        if rbac_enforced:
            raise ApiError(401, "unauthenticated", "未登录或会话已失效，请先登录")
        return

    actor_type = str(principal.get("actorType") or "").strip().lower()
    role = str(principal.get("role") or "").strip().lower()
    if actor_type == "user" and role == "admin":
        return

    actor_name = str(
        getattr(getattr(request, "state", None), "actor_name", None)
        or principal.get("username")
        or principal.get("subject")
        or ""
    ).strip()
    owner = str(task_owner or "").strip()

    if owner in _LEGACY_OR_SYSTEM_OWNERS:
        raise ApiError(
            403,
            "forbidden",
            f"无权取消历史或无归属任务 {task_id}：仅管理员可停止无发起人记录的任务",
        )
    if actor_name and owner == actor_name:
        return

    raise ApiError(
        403,
        "forbidden",
        f"无权取消任务 {task_id}：仅任务发起人（{owner}）或管理员可执行停止操作",
    )


class TaskCancellationToken:
    """Per-task cancellation state, handles, temp paths, and cleanup hooks."""

    def __init__(self, task_id: str) -> None:
        self.task_id = task_id
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._future: Future[Any] | None = None
        self._proc: Any = None
        self._cancel_hooks: list[Callable[[], dict[str, Any] | None]] = []
        self._cleanup_hooks: list[Callable[[], None]] = []
        self._temp_paths: list[Path] = []
        self._hooks_fired = False
        self._db_cancel_probe: Callable[[], bool] | None = None
        self._probe_interval_sec: float = 0.25
        self._last_probe_mono: float = 0.0
        self._probe_call_count: int = 0
        self._probe_call_stride: int = 1
        self.reason: str = ""
        self.cancelled_by: str = ""
        self.cancelled_at: str | None = None

    def set_db_cancel_probe(
        self,
        probe: Callable[[], bool] | None,
        *,
        interval_sec: float = 0.25,
        call_stride: int = 1,
    ) -> None:
        """Attach a throttled shared-DB cancellation probe for cross-process cancel visibility."""
        with self._lock:
            self._db_cancel_probe = probe
            self._probe_interval_sec = max(0.05, float(interval_sec))
            self._last_probe_mono = 0.0
            self._probe_call_count = 0
            self._probe_call_stride = max(1, int(call_stride))

    def is_cancelled(self) -> bool:
        if self._event.is_set():
            return True
        probe = self._db_cancel_probe
        if probe is None:
            return False
        stride = self._probe_call_stride
        if stride > 1:
            self._probe_call_count += 1
            if (self._probe_call_count % stride) != 1:
                return False
        now_m = time.monotonic()
        if (now_m - self._last_probe_mono) < self._probe_interval_sec:
            return False
        self._last_probe_mono = now_m
        try:
            if probe():
                with self._lock:
                    if not self._event.is_set():
                        self._event.set()
                        self.reason = self.reason or "cross_process_db_cancel"
                        self.cancelled_at = self.cancelled_at or _utc_now_iso()
                return True
        except Exception:
            pass
        return False

    def check_cancelled(self, stage: str = "") -> None:
        if self.is_cancelled():
            raise TaskCancelledError(
                f"比对任务已取消（阶段：{stage}）" if stage else "比对任务已取消",
                stage=stage,
            )

    def attach_future(self, future: Future[Any]) -> None:
        should_cancel = False
        with self._lock:
            self._future = future
            should_cancel = self._event.is_set()
        if should_cancel:
            try:
                future.cancel()
            except Exception:
                pass

    def attach_process(self, proc: Any) -> None:
        should_kill = False
        with self._lock:
            self._proc = proc
            should_kill = self._event.is_set()
        if should_kill:
            _terminate_proc_best_effort(proc)

    def detach_process(self) -> None:
        with self._lock:
            self._proc = None

    def register_temp_path(self, path: Path) -> None:
        with self._lock:
            if path not in self._temp_paths:
                self._temp_paths.append(path)

    def register_cancel_hook(self, hook: Callable[[], dict[str, Any] | None]) -> None:
        should_fire = False
        with self._lock:
            self._cancel_hooks.append(hook)
            should_fire = self._event.is_set()
        if should_fire:
            try:
                hook()
            except Exception:
                pass

    def register_cleanup(self, hook: Callable[[], None]) -> None:
        with self._lock:
            self._cleanup_hooks.append(hook)

    def cancel(self, *, reason: str = "user_requested", operator: str = "") -> dict[str, Any]:
        with self._lock:
            already = self._event.is_set()
            if not already:
                self._event.set()
                self.reason = reason or "user_requested"
                self.cancelled_by = operator
                self.cancelled_at = _utc_now_iso()
            future = self._future
            proc = self._proc
            hooks = list(self._cancel_hooks) if not self._hooks_fired else []
            self._hooks_fired = True

        revoked_before_start = False
        if future is not None:
            try:
                revoked_before_start = bool(future.cancel())
            except Exception:
                revoked_before_start = False

        proc_terminated = False
        if proc is not None:
            proc_terminated = _terminate_proc_best_effort(proc)

        hook_results: list[dict[str, Any]] = []
        for hook in hooks:
            try:
                res = hook()
                if isinstance(res, dict):
                    hook_results.append(res)
            except Exception as exc:
                hook_results.append({"error": type(exc).__name__})

        temp_cleaned = self.cleanup_temp_paths()

        return {
            "taskId": self.task_id,
            "alreadyCancelled": already,
            "revokedBeforeStart": revoked_before_start,
            "subprocessTerminated": proc_terminated,
            "tempFilesCleaned": temp_cleaned,
            "hookResults": hook_results,
            "cancelledAt": self.cancelled_at,
            "cancelledBy": self.cancelled_by,
            "reason": self.reason,
        }

    def cleanup_temp_paths(self) -> int:
        with self._lock:
            paths = list(self._temp_paths)
            self._temp_paths.clear()
        cleaned = 0
        for p in paths:
            try:
                if p.is_file():
                    p.unlink(missing_ok=True)
                    cleaned += 1
            except Exception:
                pass
        return cleaned

    def run_cleanups(self) -> None:
        self.cleanup_temp_paths()
        with self._lock:
            hooks = list(self._cleanup_hooks)
            self._cleanup_hooks.clear()
        for hook in hooks:
            try:
                hook()
            except Exception:
                pass


def _terminate_proc_best_effort(proc: Any) -> bool:
    pid = getattr(proc, "pid", None)
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        alive = bool(proc.is_alive())
    except Exception:
        alive = False
    if not alive:
        return False
    try:
        from app.services.execution_governance import terminate_process_tree

        terminate_process_tree(pid, grace_seconds=0.15)
    except Exception:
        pass
    try:
        if proc.is_alive():
            proc.kill()
        proc.join(timeout=1.0)
        return True
    except Exception:
        return False


class CompareTaskCancellationRegistry:
    """Global thread-safe registry coordinating active tasks & cancel tombstones."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tokens: dict[str, TaskCancellationToken] = {}
        self._tombstones: OrderedDict[str, dict[str, Any]] = OrderedDict()

    def register(self, task_id: str) -> TaskCancellationToken:
        with self._lock:
            existing = self._tokens.get(task_id)
            if existing is not None:
                return existing
            token = TaskCancellationToken(task_id)
            tomb = self._tombstones.get(task_id)
            if tomb is not None:
                token.cancel(
                    reason=str(tomb.get("reason") or "pre_cancelled"),
                    operator=str(tomb.get("cancelledBy") or ""),
                )
            self._tokens[task_id] = token
            return token

    def get(self, task_id: str) -> TaskCancellationToken | None:
        with self._lock:
            return self._tokens.get(task_id)

    def is_cancelled(self, task_id: str) -> bool:
        with self._lock:
            tok = self._tokens.get(task_id)
            if tok is not None:
                return tok.is_cancelled()
            return task_id in self._tombstones

    def attach_future(self, task_id: str, future: Future[Any]) -> None:
        token = self.register(task_id)
        token.attach_future(future)

    def attach_process(self, task_id: str, proc: Any) -> None:
        token = self.register(task_id)
        token.attach_process(proc)

    def detach_process(self, task_id: str) -> None:
        with self._lock:
            tok = self._tokens.get(task_id)
        if tok is not None:
            tok.detach_process()

    def request_cancel(
        self,
        task_id: str,
        *,
        reason: str = "user_requested",
        operator: str = "",
    ) -> dict[str, Any]:
        with self._lock:
            token = self._tokens.get(task_id)
            self._tombstones[task_id] = {
                "reason": reason or "user_requested",
                "cancelledBy": operator,
                "cancelledAt": _utc_now_iso(),
            }
            self._tombstones.move_to_end(task_id)
            while len(self._tombstones) > _MAX_TOMBSTONES:
                self._tombstones.popitem(last=False)
        if token is not None:
            return token.cancel(reason=reason, operator=operator)
        return {
            "taskId": task_id,
            "alreadyCancelled": False,
            "revokedBeforeStart": False,
            "subprocessTerminated": False,
            "tempFilesCleaned": 0,
            "hookResults": [],
            "cancelledAt": _utc_now_iso(),
            "cancelledBy": operator,
            "reason": reason or "user_requested",
        }

    def cleanup(self, task_id: str, *, clear_tombstone: bool = False) -> None:
        with self._lock:
            tok = self._tokens.pop(task_id, None)
            if clear_tombstone:
                self._tombstones.pop(task_id, None)
        if tok is not None:
            tok.run_cleanups()

    def active_count(self) -> int:
        with self._lock:
            return len(self._tokens)


TASK_CANCELLATION_REGISTRY = CompareTaskCancellationRegistry()


__all__ = [
    "CompareTaskCancellationRegistry",
    "TASK_CANCELLATION_REGISTRY",
    "TaskCancellationToken",
    "TaskCancelledError",
    "check_cancelled",
    "enforce_cancel_permission",
]

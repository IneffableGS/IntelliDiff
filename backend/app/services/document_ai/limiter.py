"""Cross-thread & cross-process single-concurrency limiter with bounded queue & post-timeout guard.

Why this matters on the 4C8G pure-CPU Paddle host:
1. The remote host runs ONE model process at `batch_size=1` under a 6 GiB RAM / 16 GiB memsw cgroup.
2. When a client HTTP request times out, the remote server may STILL be computing;
   submitting another request immediately would stack two inferences and trigger OOM or Swap thrashing.
3. Multiple Uvicorn/ProcessPool workers must coordinate via an optional OS file lock (`fcntl.flock`).
"""

from __future__ import annotations

import os
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator


@dataclass(frozen=True)
class LimiterRejection(Exception):
    code: str
    message: str


class SingleFlightConcurrencyLimiter:
    """Enforces bounded concurrency, bounded waiting queue, optional flock, and post-timeout cooldown."""

    def __init__(
        self,
        *,
        max_concurrency: int = 1,
        queue_maxsize: int = 4,
        queue_timeout_seconds: float = 10.0,
        post_timeout_cooldown_seconds: float = 45.0,
        lock_file_path: str = "",
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._max_concurrency = max(1, int(max_concurrency))
        self._queue_maxsize = max(0, int(queue_maxsize))
        self._queue_timeout_seconds = max(0.05, float(queue_timeout_seconds))
        self._post_timeout_cooldown_seconds = max(0.0, float(post_timeout_cooldown_seconds))
        self._lock_file_path = lock_file_path.strip()
        self._clock = clock or time.monotonic

        self._cond = threading.Condition()
        self._in_flight = 0
        self._waiting = 0
        self._server_busy_until: float = 0.0
        self._rejected_queue_full = 0
        self._rejected_queue_timeout = 0
        self._rejected_server_busy = 0

    def mark_client_timeout(self) -> None:
        if self._post_timeout_cooldown_seconds <= 0:
            return
        with self._cond:
            self._server_busy_until = max(
                self._server_busy_until,
                self._clock() + self._post_timeout_cooldown_seconds,
            )

    def clear_busy_cooldown(self) -> None:
        with self._cond:
            self._server_busy_until = 0.0

    def _acquire_file_lock(self, deadline: float) -> Any:
        if not self._lock_file_path:
            return None
        path = Path(self._lock_file_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(path, "a+b")
        try:
            if os.name == "posix":
                import fcntl

                while True:
                    try:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        return fh
                    except BlockingIOError:
                        if self._clock() >= deadline:
                            fh.close()
                            raise LimiterRejection("queue_timeout", "等待跨进程模型互斥锁超时")
                        time.sleep(0.05)
            return fh
        except Exception:
            try:
                fh.close()
            except Exception:
                pass
            raise

    @staticmethod
    def _release_file_lock(fh: Any) -> None:
        if fh is None:
            return
        try:
            if os.name == "posix":
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except Exception:
            pass
        finally:
            try:
                fh.close()
            except Exception:
                pass

    @contextmanager
    def acquire(self, *, timeout_seconds: float | None = None) -> Iterator[None]:
        wait_budget = self._queue_timeout_seconds if timeout_seconds is None else max(0.01, float(timeout_seconds))
        deadline = self._clock() + wait_budget

        with self._cond:
            now = self._clock()
            if now < self._server_busy_until:
                rem = round(self._server_busy_until - now, 1)
                self._rejected_server_busy += 1
                raise LimiterRejection(
                    "server_busy",
                    f"远端模型服务前次请求超时后仍在冷却窗口（剩余 {rem}s），禁止叠加提交推理请求",
                )

            if self._in_flight >= self._max_concurrency:
                if self._waiting >= self._queue_maxsize:
                    self._rejected_queue_full += 1
                    raise LimiterRejection(
                        "queue_full",
                        f"文档解析等待队列已满（并发={self._max_concurrency}，排队上限={self._queue_maxsize}），已快速降级",
                    )
                self._waiting += 1
                try:
                    while self._in_flight >= self._max_concurrency:
                        rem_wait = deadline - self._clock()
                        if rem_wait <= 0:
                            self._rejected_queue_timeout += 1
                            raise LimiterRejection("queue_timeout", f"等待文档解析并发槽位超过 {wait_budget:.1f}s")
                        self._cond.wait(timeout=min(rem_wait, 0.25))
                        if self._clock() < self._server_busy_until:
                            self._rejected_server_busy += 1
                            raise LimiterRejection("server_busy", "排队期间远端服务进入超时冷却窗口，已快速降级")
                finally:
                    self._waiting -= 1

            self._in_flight += 1

        fh = None
        try:
            fh = self._acquire_file_lock(deadline)
            yield
        finally:
            self._release_file_lock(fh)
            with self._cond:
                self._in_flight = max(0, self._in_flight - 1)
                self._cond.notify_all()

    def snapshot(self) -> dict[str, Any]:
        with self._cond:
            now = self._clock()
            busy_rem = max(0.0, self._server_busy_until - now)
            return {
                "maxConcurrency": self._max_concurrency,
                "inFlight": self._in_flight,
                "queueSize": self._waiting,
                "queueMaxsize": self._queue_maxsize,
                "serverBusyCooldownRemainingSeconds": round(busy_rem, 1),
                "rejectedQueueFull": self._rejected_queue_full,
                "rejectedQueueTimeout": self._rejected_queue_timeout,
                "rejectedServerBusy": self._rejected_server_busy,
                "crossProcessLockConfigured": bool(self._lock_file_path),
            }

"""Global cross-thread & cross-process single-concurrency limiter with persistent remote-busy guard."""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Callable, Iterator

from app.services.document_ai.state_store import CrossProcessStateStore


@dataclass(frozen=True)
class LimiterRejection(Exception):
    code: str
    message: str


class SingleFlightConcurrencyLimiter:
    def __init__(
        self,
        *,
        state_store: CrossProcessStateStore,
        max_concurrency: int = 1,
        queue_maxsize: int = 4,
        queue_timeout_seconds: float = 10.0,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._store = state_store
        self._max_concurrency = max(1, int(max_concurrency))
        self._queue_maxsize = max(0, int(queue_maxsize))
        self._queue_timeout_seconds = max(0.05, float(queue_timeout_seconds))
        self._clock = clock or time.monotonic
        self._local_lock = threading.Lock()
        self._local_waiting = 0

    def mark_remote_busy_uncertain(self, *, request_id: str, reason: str) -> None:
        self._store.release_in_flight(
            request_id=request_id,
            mark_remote_busy_uncertain=True,
            uncertain_reason=reason,
        )

    @contextmanager
    def acquire(
        self,
        *,
        request_id: str,
        profile: str,
        inference_timeout_seconds: float,
        queue_timeout_seconds: float | None = None,
    ) -> Iterator[None]:
        wait_budget = (
            self._queue_timeout_seconds
            if queue_timeout_seconds is None
            else max(0.01, float(queue_timeout_seconds))
        )
        deadline = self._clock() + wait_budget
        lease_ttl = max(30.0, float(inference_timeout_seconds) + 30.0)

        ok, code, msg = self._store.try_reserve_in_flight(
            request_id=request_id,
            profile=profile,
            lease_seconds=lease_ttl,
        )
        if not ok:
            if code in {"server_busy", "state_store_error"}:
                raise LimiterRejection(code, msg)
            with self._local_lock:
                if self._local_waiting >= self._queue_maxsize:
                    self._store.mutate(
                        lambda st: st["queue"].__setitem__(
                            "rejectedQueueFull", int(st["queue"].get("rejectedQueueFull") or 0) + 1
                        )
                    )
                    raise LimiterRejection(
                        "queue_full",
                        f"文档解析等待队列已满（全局并发={self._max_concurrency}，排队上限={self._queue_maxsize}），已快速降级",
                    )
                self._local_waiting += 1
            try:
                while not ok:
                    if self._clock() >= deadline:
                        self._store.mutate(
                            lambda st: st["queue"].__setitem__(
                                "rejectedQueueTimeout", int(st["queue"].get("rejectedQueueTimeout") or 0) + 1
                            )
                        )
                        raise LimiterRejection("queue_timeout", f"等待全局文档解析槽位超过 {wait_budget:.1f}s")
                    time.sleep(0.05)
                    ok, code, msg = self._store.try_reserve_in_flight(
                        request_id=request_id,
                        profile=profile,
                        lease_seconds=lease_ttl,
                    )
                    if not ok and code in {"server_busy", "state_store_error"}:
                        raise LimiterRejection(code, msg)
            finally:
                with self._local_lock:
                    self._local_waiting = max(0, self._local_waiting - 1)

        uncertain_exc: str | None = None
        try:
            yield
        except Exception as exc:
            if getattr(exc, "remote_state_uncertain", False):
                uncertain_exc = str(exc) or type(exc).__name__
            raise
        except BaseException as exc:
            uncertain_exc = f"工作进程收到中断信号（{type(exc).__name__}），远端模型状态未知"
            raise
        finally:
            if uncertain_exc is not None:
                self._store.release_in_flight(
                    request_id=request_id,
                    mark_remote_busy_uncertain=True,
                    uncertain_reason=uncertain_exc,
                )
            else:
                self._store.release_in_flight(request_id=request_id, mark_remote_busy_uncertain=False)

    def snapshot(self) -> dict[str, Any]:
        snap = self._store.read_snapshot()
        q = snap.get("queue") or {}
        in_flight = snap.get("inFlight")
        with self._local_lock:
            waiting = self._local_waiting
        return {
            "maxConcurrency": self._max_concurrency,
            "inFlight": 1 if isinstance(in_flight, dict) else 0,
            "inFlightDetail": in_flight if isinstance(in_flight, dict) else None,
            "queueSize": waiting,
            "queueMaxsize": self._queue_maxsize,
            "remoteBusyUncertain": bool(snap.get("remoteBusyUncertain")),
            "remoteBusyReason": str(snap.get("remoteBusyReason") or ""),
            "remoteBusyRequestId": str(snap.get("remoteBusyRequestId") or ""),
            "remoteBusySince": str(snap.get("remoteBusySince") or ""),
            "stateIntegrityError": str(snap.get("stateIntegrityError") or ""),
            "lastAckIdle": snap.get("lastAckIdle"),
            "rejectedQueueFull": int(q.get("rejectedQueueFull") or 0),
            "rejectedQueueTimeout": int(q.get("rejectedQueueTimeout") or 0),
            "rejectedServerBusy": int(q.get("rejectedServerBusy") or 0),
            "crossProcessLockConfigured": True,
        }

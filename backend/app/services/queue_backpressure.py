"""Phase 1 / Track R1: Bounded task queue with HTTP 429 backpressure & multi-replica DB pool budget."""

from __future__ import annotations

import threading
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Iterator

from app.services.records import ApiError


class BoundedTaskQueueGuard:
    """In-process bounded queue/admission guard that fails fast with HTTP 429 when saturated."""

    def __init__(self, *, max_in_flight: int = 16) -> None:
        self._max_in_flight = max(1, int(max_in_flight))
        self._lock = threading.Lock()
        self._in_flight = 0

    @property
    def in_flight(self) -> int:
        with self._lock:
            return self._in_flight

    @property
    def max_in_flight(self) -> int:
        return self._max_in_flight

    def try_acquire(self) -> bool:
        with self._lock:
            if self._in_flight >= self._max_in_flight:
                return False
            self._in_flight += 1
            return True

    def release(self) -> None:
        with self._lock:
            if self._in_flight > 0:
                self._in_flight -= 1

    @contextmanager
    def admit_or_429(self, *, label: str = "比对任务") -> Iterator[None]:
        if not self.try_acquire():
            raise ApiError(
                429,
                "queue_backpressure",
                f"{label}队列已达上限（{self._max_in_flight}），请稍后重试",
            )
        try:
            yield
        finally:
            self.release()


@dataclass(frozen=True)
class ReplicaPoolBudget:
    max_connections: int
    replica_count: int
    reserved_admin_conns: int
    per_replica_total: int
    pool_size: int
    max_overflow: int
    total_allocated: int


def compute_replica_pool_budget(
    *,
    max_connections: int,
    replica_count: int,
    reserved_admin_conns: int = 20,
    overflow_ratio: float = 0.5,
) -> ReplicaPoolBudget:
    """Compute safe per-replica SQLAlchemy pool_size & max_overflow respecting MySQL max_connections."""
    replicas = max(1, int(replica_count))
    usable = max(replicas * 2, int(max_connections) - max(0, int(reserved_admin_conns)))
    per_replica = max(2, usable // replicas)
    overflow = max(1, int(per_replica * overflow_ratio))
    pool_size = max(1, per_replica - overflow)
    return ReplicaPoolBudget(
        max_connections=int(max_connections),
        replica_count=replicas,
        reserved_admin_conns=int(reserved_admin_conns),
        per_replica_total=pool_size + overflow,
        pool_size=pool_size,
        max_overflow=overflow,
        total_allocated=(pool_size + overflow) * replicas,
    )

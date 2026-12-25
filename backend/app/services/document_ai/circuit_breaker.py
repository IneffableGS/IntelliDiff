"""Thread-safe Circuit Breaker for external Document AI inference services."""

from __future__ import annotations

import threading
import time
from typing import Any, Callable


class CircuitBreaker:
    """Three-state circuit breaker (`closed` -> `open` -> `half_open` -> `closed`)."""

    def __init__(
        self,
        *,
        failure_threshold: int = 3,
        recovery_seconds: float = 120.0,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._failure_threshold = max(1, int(failure_threshold))
        self._recovery_seconds = max(1.0, float(recovery_seconds))
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._state = "closed"
        self._consecutive_failures = 0
        self._opened_at: float | None = None
        self._half_open_probe_in_flight = False
        self._last_failure_reason = ""
        self._trip_count = 0

    def allow_request(self) -> tuple[bool, str]:
        with self._lock:
            now = self._clock()
            if self._state == "closed":
                return True, "closed"
            if self._state == "open":
                assert self._opened_at is not None
                if (now - self._opened_at) >= self._recovery_seconds:
                    self._state = "half_open"
                    self._half_open_probe_in_flight = True
                    return True, "half_open"
                return False, "open"
            if self._half_open_probe_in_flight:
                return False, "half_open_busy"
            self._half_open_probe_in_flight = True
            return True, "half_open"

    def record_success(self) -> None:
        with self._lock:
            self._state = "closed"
            self._consecutive_failures = 0
            self._opened_at = None
            self._half_open_probe_in_flight = False
            self._last_failure_reason = ""

    def record_failure(self, reason: str = "") -> str:
        with self._lock:
            self._consecutive_failures += 1
            self._last_failure_reason = str(reason or "")[:200]
            if self._state == "half_open" or self._consecutive_failures >= self._failure_threshold:
                self._state = "open"
                self._opened_at = self._clock()
                self._half_open_probe_in_flight = False
                self._trip_count += 1
            return self._state

    def reset(self) -> None:
        with self._lock:
            self._state = "closed"
            self._consecutive_failures = 0
            self._opened_at = None
            self._half_open_probe_in_flight = False
            self._last_failure_reason = ""

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            now = self._clock()
            remaining = 0.0
            if self._state == "open" and self._opened_at is not None:
                remaining = max(0.0, self._recovery_seconds - (now - self._opened_at))
            return {
                "state": self._state,
                "consecutiveFailures": self._consecutive_failures,
                "failureThreshold": self._failure_threshold,
                "recoverySeconds": self._recovery_seconds,
                "remainingSeconds": round(remaining, 1),
                "tripCount": self._trip_count,
                "lastFailureReason": self._last_failure_reason,
            }

"""Cross-process shared Circuit Breaker for external Document AI inference services."""

from __future__ import annotations

import time
from typing import Any, Callable

from app.services.document_ai.state_store import CrossProcessStateStore


class CircuitBreaker:
    """Three-state circuit breaker (`closed` -> `open` -> `half_open` -> `closed`) backed by shared state."""

    def __init__(
        self,
        *,
        state_store: CrossProcessStateStore,
        failure_threshold: int = 3,
        recovery_seconds: float = 120.0,
        epoch_clock: Callable[[], float] | None = None,
    ) -> None:
        self._store = state_store
        self._failure_threshold = max(1, int(failure_threshold))
        self._recovery_seconds = max(1.0, float(recovery_seconds))
        self._clock = epoch_clock or time.time

    def allow_request(self) -> tuple[bool, str]:
        def _op(state: dict[str, Any]) -> tuple[bool, str]:
            cb = state["circuitBreaker"]
            cur = str(cb.get("state") or "closed")
            now = self._clock()
            if cur == "closed":
                return True, "closed"
            if cur == "open":
                opened = cb.get("openedAtEpoch")
                if opened is not None and (now - float(opened)) >= self._recovery_seconds:
                    cb["state"] = "half_open"
                    cb["halfOpenProbeInFlight"] = True
                    return True, "half_open"
                return False, "open"
            if cb.get("halfOpenProbeInFlight"):
                return False, "half_open_busy"
            cb["halfOpenProbeInFlight"] = True
            return True, "half_open"

        return self._store.mutate(_op)

    def record_success(self) -> None:
        def _op(state: dict[str, Any]) -> None:
            cb = state["circuitBreaker"]
            cb["state"] = "closed"
            cb["consecutiveFailures"] = 0
            cb["openedAtEpoch"] = None
            cb["halfOpenProbeInFlight"] = False
            cb["lastFailureReason"] = ""

        self._store.mutate(_op)

    def record_failure(self, reason: str = "") -> str:
        def _op(state: dict[str, Any]) -> str:
            cb = state["circuitBreaker"]
            cb["consecutiveFailures"] = int(cb.get("consecutiveFailures") or 0) + 1
            cb["lastFailureReason"] = str(reason or "")[:200]
            if cb.get("state") == "half_open" or cb["consecutiveFailures"] >= self._failure_threshold:
                cb["state"] = "open"
                cb["openedAtEpoch"] = self._clock()
                cb["halfOpenProbeInFlight"] = False
                cb["tripCount"] = int(cb.get("tripCount") or 0) + 1
            return str(cb["state"])

        return self._store.mutate(_op)

    def reset(self) -> dict[str, Any]:
        return self._store.reset_circuit_breaker_only()

    def snapshot(self) -> dict[str, Any]:
        snap = self._store.read_snapshot()
        cb = snap.get("circuitBreaker") or {}
        now = self._clock()
        remaining = 0.0
        if cb.get("state") == "open" and cb.get("openedAtEpoch") is not None:
            remaining = max(0.0, self._recovery_seconds - (now - float(cb["openedAtEpoch"])))
        return {
            "state": str(cb.get("state") or "closed"),
            "consecutiveFailures": int(cb.get("consecutiveFailures") or 0),
            "failureThreshold": self._failure_threshold,
            "recoverySeconds": self._recovery_seconds,
            "remainingSeconds": round(remaining, 1),
            "tripCount": int(cb.get("tripCount") or 0),
            "lastFailureReason": str(cb.get("lastFailureReason") or ""),
        }

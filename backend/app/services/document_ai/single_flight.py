"""Cross-Task & Cross-Process Single-Flight In-Flight Request Coalescing (P0-5).

Strict invariants:
- Keyed by exact `EvidenceCacheKey.digest` (input SHA-256 + profile + model_version +
  contract_fingerprint + semantic_params + preprocessing + namespace).
- Coordinates atomically across processes via `CrossProcessStateStore` (`singleFlight` map
  under POSIX `flock` / Win32 `msvcrt` lock) and within a process via `threading.Event`.
- When Task B requests the exact same in-flight key as Task A:
  - Task B joins as a waiter instead of queueing/submitting a duplicate inference.
  - When Task A succeeds and populates L2 persistent cache, Task B wakes and reads the cached
    result rebound to Task B's own identity (`coalesced=True, cache_hit=True`).
- Cancellation isolation:
  - Cancelling a waiter NEVER aborts the leader or other waiters.
  - Cancelling the leader's caller while active waiters remain does NOT abort the shared HTTP
    inference (`has_active_waiters` check) so shared waiters complete safely.
- Fail-Closed timeout/crash safety:
  - If the leader times out or crashes with uncertain remote state, `remoteBusyUncertain` is
    preserved and waiters fail closed with `SERVER_BUSY`/`AI_TIMEOUT` — NEVER resubmitted!
"""

from __future__ import annotations

import os
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

from app.services.document_ai.state_store import (
    CrossProcessStateStore,
    StateStoreFailClosedError,
    _pid_alive,
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class SingleFlightClaim:
    role: str  # "leader" | "waiter" | "blocked"
    cache_key: str
    flight_id: str = ""
    waiter_id: str = ""
    leader_request_id: str = ""
    block_code: str = ""
    block_message: str = ""


@dataclass(frozen=True)
class SingleFlightWaitOutcome:
    status: str  # "completed" | "failed" | "failed_uncertain" | "wait_timeout" | "cancelled" | "leader_lost"
    waited_ms: float
    error_message: str = ""


class CrossProcessSingleFlight:
    """Atomic cross-process Single-Flight coalescer built on top of `CrossProcessStateStore`."""

    def __init__(
        self,
        *,
        state_store: CrossProcessStateStore,
        epoch_clock: Callable[[], float] | None = None,
        mono_clock: Callable[[], float] | None = None,
    ) -> None:
        self._store = state_store
        self._epoch = epoch_clock or time.time
        self._mono = mono_clock or time.monotonic

        # Fast in-process wakeups keyed by flight_id
        self._local_lock = threading.Lock()
        self._local_events: dict[str, threading.Event] = {}

        # Metrics
        self._leaders_started = 0
        self._waiters_joined = 0
        self._coalesced_success = 0
        self._coalesced_failed = 0
        self._wait_timeouts = 0

    def _get_local_event(self, flight_id: str) -> threading.Event:
        with self._local_lock:
            ev = self._local_events.get(flight_id)
            if ev is None:
                ev = threading.Event()
                self._local_events[flight_id] = ev
            return ev

    def _signal_local_event(self, flight_id: str) -> None:
        with self._local_lock:
            ev = self._local_events.get(flight_id)
            if ev is not None:
                ev.set()

    def _cleanup_local_event(self, flight_id: str) -> None:
        with self._local_lock:
            self._local_events.pop(flight_id, None)

    def _reconcile_stale_entry_unlocked(self, state: dict[str, Any], cache_key: str) -> None:
        sf_map = state.setdefault("singleFlight", {})
        rec = sf_map.get(cache_key)
        if not isinstance(rec, dict):
            return
        if rec.get("status") != "IN_FLIGHT":
            # Prune old completed/failed markers older than 120s
            finished_ep = float(rec.get("finishedAtEpoch") or 0.0)
            if finished_ep > 0 and (self._epoch() - finished_ep) > 120.0:
                sf_map.pop(cache_key, None)
            return

        pid = rec.get("leaderPid")
        expires_ep = float(rec.get("expiresAtEpoch") or 0.0)
        dead_pid = isinstance(pid, int) and not _pid_alive(pid)
        expired = expires_ep > 0.0 and self._epoch() >= expires_ep
        if dead_pid or expired:
            req_id = str(rec.get("leaderRequestId") or "")
            reason = (
                f"Single-Flight 领导进程（PID={pid}, requestId={req_id}）异常退出或租约过期，"
                "远端模型状态未知，已按 Fail-Closed 阻断重复提交"
            )
            rec["status"] = "FAILED_UNCERTAIN"
            rec["errorMessage"] = reason
            rec["finishedAtEpoch"] = self._epoch()
            rec["updatedAt"] = _utc_now_iso()
            state["remoteBusyUncertain"] = True
            state["remoteBusyReason"] = reason[:300]
            state["remoteBusyRequestId"] = req_id
            state["remoteBusySince"] = _utc_now_iso()

    def claim_or_join(
        self,
        *,
        cache_key: str,
        request_id: str,
        lease_seconds: float,
    ) -> SingleFlightClaim:
        """Atomically become the leader for `cache_key`, or join an active identical in-flight call."""
        flight_id = f"SF-{secrets.token_hex(5).upper()}"
        waiter_id = f"W-{os.getpid()}-{secrets.token_hex(4).upper()}"

        try:
            def _op(state: dict[str, Any]) -> SingleFlightClaim:
                if state.get("remoteBusyUncertain"):
                    return SingleFlightClaim(
                        role="blocked",
                        cache_key=cache_key,
                        block_code="server_busy",
                        block_message=str(state.get("remoteBusyReason") or "远端模型服务处于忙碌未确认状态（Fail-Closed）"),
                    )
                self._reconcile_stale_entry_unlocked(state, cache_key)
                if state.get("remoteBusyUncertain"):
                    return SingleFlightClaim(
                        role="blocked",
                        cache_key=cache_key,
                        block_code="server_busy",
                        block_message=str(state.get("remoteBusyReason") or "远端模型服务处于忙碌未确认状态（Fail-Closed）"),
                    )

                sf_map = state.setdefault("singleFlight", {})
                cur = sf_map.get(cache_key)
                if isinstance(cur, dict) and cur.get("status") == "IN_FLIGHT":
                    waiters = list(cur.get("waiters") or [])
                    if waiter_id not in waiters:
                        waiters.append(waiter_id)
                    cur["waiters"] = waiters
                    cur["updatedAt"] = _utc_now_iso()
                    return SingleFlightClaim(
                        role="waiter",
                        cache_key=cache_key,
                        flight_id=str(cur.get("flightId") or ""),
                        waiter_id=waiter_id,
                        leader_request_id=str(cur.get("leaderRequestId") or ""),
                    )

                now_ep = self._epoch()
                sf_map[cache_key] = {
                    "flightId": flight_id,
                    "cacheKey": cache_key,
                    "status": "IN_FLIGHT",
                    "leaderPid": os.getpid(),
                    "leaderThreadId": threading.get_ident(),
                    "leaderRequestId": request_id,
                    "waiters": [],
                    "startedAt": _utc_now_iso(),
                    "startedAtEpoch": now_ep,
                    "expiresAtEpoch": now_ep + max(30.0, float(lease_seconds)),
                    "finishedAtEpoch": None,
                    "errorMessage": "",
                    "updatedAt": _utc_now_iso(),
                }
                return SingleFlightClaim(
                    role="leader",
                    cache_key=cache_key,
                    flight_id=flight_id,
                    leader_request_id=request_id,
                )

            claim = self._store.mutate(_op)
        except StateStoreFailClosedError as exc:
            return SingleFlightClaim(
                role="blocked",
                cache_key=cache_key,
                block_code="state_store_error",
                block_message=str(exc),
            )

        if claim.role == "leader":
            self._get_local_event(claim.flight_id)
            with self._local_lock:
                self._leaders_started += 1
        elif claim.role == "waiter":
            self._get_local_event(claim.flight_id)
            with self._local_lock:
                self._waiters_joined += 1
        return claim

    def renew_leader_lease(self, *, cache_key: str, flight_id: str, extend_seconds: float) -> bool:
        try:
            def _op(state: dict[str, Any]) -> bool:
                rec = (state.get("singleFlight") or {}).get(cache_key)
                if not isinstance(rec, dict):
                    return False
                if rec.get("flightId") != flight_id or rec.get("status") != "IN_FLIGHT":
                    return False
                now_ep = self._epoch()
                rec["expiresAtEpoch"] = max(float(rec.get("expiresAtEpoch") or 0.0), now_ep + max(30.0, float(extend_seconds)))
                rec["updatedAt"] = _utc_now_iso()
                return True

            return bool(self._store.mutate(_op))
        except StateStoreFailClosedError:
            return False

    def has_active_waiters(self, *, cache_key: str, flight_id: str) -> bool:
        snap = self._store.read_snapshot()
        rec = (snap.get("singleFlight") or {}).get(cache_key)
        if not isinstance(rec, dict) or rec.get("flightId") != flight_id:
            return False
        return bool(rec.get("waiters"))

    def finish_leader(
        self,
        *,
        cache_key: str,
        flight_id: str,
        succeeded: bool,
        remote_uncertain: bool = False,
        error_message: str = "",
    ) -> None:
        final_status = "COMPLETED" if succeeded else ("FAILED_UNCERTAIN" if remote_uncertain else "FAILED")
        try:
            def _op(state: dict[str, Any]) -> None:
                rec = (state.get("singleFlight") or {}).get(cache_key)
                if not isinstance(rec, dict) or rec.get("flightId") != flight_id:
                    return
                rec["status"] = final_status
                rec["errorMessage"] = error_message[:300]
                rec["finishedAtEpoch"] = self._epoch()
                rec["updatedAt"] = _utc_now_iso()

            self._store.mutate(_op)
        except StateStoreFailClosedError:
            pass
        finally:
            self._signal_local_event(flight_id)

    def unregister_waiter(self, *, cache_key: str, flight_id: str, waiter_id: str) -> None:
        try:
            def _op(state: dict[str, Any]) -> None:
                rec = (state.get("singleFlight") or {}).get(cache_key)
                if not isinstance(rec, dict) or rec.get("flightId") != flight_id:
                    return
                waiters = [w for w in (rec.get("waiters") or []) if w != waiter_id]
                rec["waiters"] = waiters
                rec["updatedAt"] = _utc_now_iso()

            self._store.mutate(_op)
        except StateStoreFailClosedError:
            pass

    def wait_for_leader(
        self,
        *,
        claim: SingleFlightClaim,
        timeout_seconds: float,
        cancel_check: Callable[[], bool] | None = None,
        poll_interval_seconds: float = 0.05,
    ) -> SingleFlightWaitOutcome:
        """Wait for the active leader of `claim.cache_key` to finish without issuing a duplicate call."""
        t0 = self._mono()
        deadline = t0 + max(0.05, float(timeout_seconds))
        ev = self._get_local_event(claim.flight_id)

        try:
            while True:
                if cancel_check is not None and cancel_check():
                    self.unregister_waiter(
                        cache_key=claim.cache_key,
                        flight_id=claim.flight_id,
                        waiter_id=claim.waiter_id,
                    )
                    return SingleFlightWaitOutcome(
                        status="cancelled",
                        waited_ms=(self._mono() - t0) * 1000.0,
                        error_message="当前等待任务已取消（未影响其他共享该推理的任务）",
                    )

                snap = self._store.read_snapshot()
                rec = (snap.get("singleFlight") or {}).get(claim.cache_key)
                if not isinstance(rec, dict) or rec.get("flightId") != claim.flight_id:
                    return SingleFlightWaitOutcome(
                        status="leader_lost",
                        waited_ms=(self._mono() - t0) * 1000.0,
                        error_message="在途推理状态已失效",
                    )

                st = str(rec.get("status") or "")
                if st == "COMPLETED":
                    with self._local_lock:
                        self._coalesced_success += 1
                    return SingleFlightWaitOutcome(
                        status="completed",
                        waited_ms=(self._mono() - t0) * 1000.0,
                    )
                if st == "FAILED_UNCERTAIN":
                    with self._local_lock:
                        self._coalesced_failed += 1
                    return SingleFlightWaitOutcome(
                        status="failed_uncertain",
                        waited_ms=(self._mono() - t0) * 1000.0,
                        error_message=str(rec.get("errorMessage") or "主推理请求超时或中断，远端状态未知（Fail-Closed）"),
                    )
                if st == "FAILED":
                    with self._local_lock:
                        self._coalesced_failed += 1
                    return SingleFlightWaitOutcome(
                        status="failed",
                        waited_ms=(self._mono() - t0) * 1000.0,
                        error_message=str(rec.get("errorMessage") or "主推理请求失败"),
                    )

                # Check if leader died cross-process
                lpid = rec.get("leaderPid")
                exp_ep = float(rec.get("expiresAtEpoch") or 0.0)
                if (isinstance(lpid, int) and not _pid_alive(lpid)) or (exp_ep > 0 and self._epoch() >= exp_ep):
                    try:
                        self._store.mutate(lambda st_obj: self._reconcile_stale_entry_unlocked(st_obj, claim.cache_key))
                    except StateStoreFailClosedError:
                        pass
                    continue

                rem = deadline - self._mono()
                if rem <= 0:
                    self.unregister_waiter(
                        cache_key=claim.cache_key,
                        flight_id=claim.flight_id,
                        waiter_id=claim.waiter_id,
                    )
                    with self._local_lock:
                        self._wait_timeouts += 1
                    return SingleFlightWaitOutcome(
                        status="wait_timeout",
                        waited_ms=(self._mono() - t0) * 1000.0,
                        error_message=f"等待在途同源推理超过 {timeout_seconds:.1f}s（未重复提交至远端）",
                    )

                ev.wait(timeout=min(poll_interval_seconds, rem))
        finally:
            self.unregister_waiter(
                cache_key=claim.cache_key,
                flight_id=claim.flight_id,
                waiter_id=claim.waiter_id,
            )

    def snapshot(self) -> dict[str, Any]:
        snap = self._store.read_snapshot()
        sf_map = snap.get("singleFlight") if isinstance(snap.get("singleFlight"), dict) else {}
        active_flights = [
            {
                "flightId": rec.get("flightId"),
                "leaderRequestId": rec.get("leaderRequestId"),
                "waiterCount": len(rec.get("waiters") or []),
                "startedAt": rec.get("startedAt"),
            }
            for rec in sf_map.values()
            if isinstance(rec, dict) and rec.get("status") == "IN_FLIGHT"
        ]
        with self._local_lock:
            return {
                "activeFlights": len(active_flights),
                "activeFlightDetails": active_flights,
                "leadersStarted": self._leaders_started,
                "waitersJoined": self._waiters_joined,
                "coalescedSuccess": self._coalesced_success,
                "coalescedFailed": self._coalesced_failed,
                "waitTimeouts": self._wait_timeouts,
            }

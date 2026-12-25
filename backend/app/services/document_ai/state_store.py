"""Atomic cross-process shared state store for Document AI resource & safety governance.

Solves multi-worker / multi-process safety on the 4C8G pure-CPU Paddle host:
- Persists `inFlight` reservation BEFORE dispatching any remote HTTP request.
- Persists `remoteBusyUncertain` across all Uvicorn/ProcessPool workers and restarts.
- Detects dead local worker PIDs that crashed while `inFlight` was active and
  transitions Fail-Closed into `remoteBusyUncertain=True` (because the remote
  Paddle host may still be computing).
- Decouples `circuitBreaker` state from `remoteBusyUncertain`: resetting the
  circuit breaker NEVER clears `remoteBusyUncertain`.
- Atomic JSON writes (`tmp` + `fsync` + `os.replace`) protected by POSIX `fcntl.flock`
  and `0o600` file permissions.
"""

from __future__ import annotations

import json
import os
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _pid_alive(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    if pid == os.getpid():
        return True
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _default_state() -> dict[str, Any]:
    return {
        "schemaVersion": 1,
        "inFlight": None,
        "remoteBusyUncertain": False,
        "remoteBusyReason": "",
        "remoteBusyRequestId": "",
        "remoteBusySince": "",
        "remoteBusyPid": None,
        "lastAckIdle": None,
        "circuitBreaker": {
            "state": "closed",
            "consecutiveFailures": 0,
            "openedAtEpoch": None,
            "halfOpenProbeInFlight": False,
            "tripCount": 0,
            "lastFailureReason": "",
        },
        "queue": {
            "waiting": 0,
            "rejectedQueueFull": 0,
            "rejectedQueueTimeout": 0,
            "rejectedServerBusy": 0,
        },
        "lastHealthProbeEpoch": 0.0,
        "updatedAt": _utc_now_iso(),
    }


class CrossProcessStateStore:
    """Thread-safe and process-safe JSON state store backed by POSIX flock + atomic replace."""

    def __init__(
        self,
        state_path: str | Path,
        *,
        epoch_clock: Callable[[], float] | None = None,
    ) -> None:
        self._state_path = Path(state_path)
        self._lock_path = self._state_path.with_suffix(self._state_path.suffix + ".lock")
        self._thread_lock = threading.RLock()
        self._epoch_clock = epoch_clock or time.time

    @property
    def state_path(self) -> Path:
        return self._state_path

    def _ensure_parent(self) -> None:
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self._state_path.parent, 0o700)
        except OSError:
            pass

    @contextmanager
    def _locked(self) -> Iterator[None]:
        self._ensure_parent()
        with self._thread_lock:
            fh = open(self._lock_path, "a+b")
            try:
                try:
                    os.chmod(self._lock_path, 0o600)
                except OSError:
                    pass
                if os.name == "posix":
                    import fcntl

                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
                yield
            finally:
                if os.name == "posix":
                    try:
                        import fcntl

                        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                    except OSError:
                        pass
                fh.close()

    def _read_unlocked(self) -> dict[str, Any]:
        if not self._state_path.is_file():
            return _default_state()
        try:
            raw = json.loads(self._state_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return _default_state()
            base = _default_state()
            base.update(raw)
            if not isinstance(base.get("circuitBreaker"), dict):
                base["circuitBreaker"] = _default_state()["circuitBreaker"]
            if not isinstance(base.get("queue"), dict):
                base["queue"] = _default_state()["queue"]
            return base
        except Exception:
            return _default_state()

    def _write_unlocked(self, state: dict[str, Any]) -> None:
        state["updatedAt"] = _utc_now_iso()
        tmp_path = self._state_path.with_name(f".{self._state_path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        data = json.dumps(state, ensure_ascii=False, indent=2).encode("utf-8")
        fd = os.open(str(tmp_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(str(tmp_path), str(self._state_path))
        try:
            os.chmod(self._state_path, 0o600)
        except OSError:
            pass

    def _reconcile_crashed_in_flight(self, state: dict[str, Any]) -> bool:
        in_flight = state.get("inFlight")
        if not isinstance(in_flight, dict):
            return False
        pid = in_flight.get("pid")
        now_ep = self._epoch_clock()
        expires_ep = float(in_flight.get("expiresAtEpoch") or 0.0)
        dead_pid = isinstance(pid, int) and not _pid_alive(pid)
        expired = expires_ep > 0.0 and now_ep >= expires_ep
        if dead_pid or expired:
            req_id = str(in_flight.get("requestId") or "")
            reason = (
                f"检测到前次推理工作进程（PID={pid}，requestId={req_id}）异常退出，"
                "远端模型服务可能仍在计算，已自动进入 Fail-Closed 忙碌保护"
                if dead_pid
                else f"前次推理租约已超时（requestId={req_id}），远端状态未知，已进入 Fail-Closed 忙碌保护"
            )
            state["inFlight"] = None
            state["remoteBusyUncertain"] = True
            state["remoteBusyReason"] = reason
            state["remoteBusyRequestId"] = req_id
            state["remoteBusySince"] = _utc_now_iso()
            state["remoteBusyPid"] = pid
            return True
        return False

    def read_snapshot(self) -> dict[str, Any]:
        with self._locked():
            state = self._read_unlocked()
            if self._reconcile_crashed_in_flight(state):
                self._write_unlocked(state)
            return json.loads(json.dumps(state))

    def mutate(self, fn: Callable[[dict[str, Any]], Any]) -> Any:
        with self._locked():
            state = self._read_unlocked()
            self._reconcile_crashed_in_flight(state)
            result = fn(state)
            self._write_unlocked(state)
            return result

    def try_reserve_in_flight(
        self,
        *,
        request_id: str,
        profile: str,
        lease_seconds: float,
    ) -> tuple[bool, str, str]:
        def _op(state: dict[str, Any]) -> tuple[bool, str, str]:
            if state.get("remoteBusyUncertain"):
                reason = str(state.get("remoteBusyReason") or "远端模型服务状态未知")
                state["queue"]["rejectedServerBusy"] = int(state["queue"].get("rejectedServerBusy") or 0) + 1
                return (
                    False,
                    "server_busy",
                    f"远端模型服务处于忙碌未确认状态（Fail-Closed）：{reason}；须由管理员确认模型机空闲后通过 ack-idle 解除",
                )
            cur = state.get("inFlight")
            if isinstance(cur, dict):
                return (
                    False,
                    "busy_in_flight",
                    f"全局推理槽位已被占用（requestId={cur.get('requestId')}，PID={cur.get('pid')}）",
                )
            now_ep = self._epoch_clock()
            state["inFlight"] = {
                "requestId": request_id,
                "profile": profile,
                "pid": os.getpid(),
                "threadId": threading.get_ident(),
                "startedAt": _utc_now_iso(),
                "startedAtEpoch": now_ep,
                "expiresAtEpoch": now_ep + max(10.0, float(lease_seconds)),
            }
            return True, "reserved", ""

        return self.mutate(_op)

    def release_in_flight(
        self,
        *,
        request_id: str,
        mark_remote_busy_uncertain: bool = False,
        uncertain_reason: str = "",
    ) -> None:
        def _op(state: dict[str, Any]) -> None:
            cur = state.get("inFlight")
            if isinstance(cur, dict) and str(cur.get("requestId") or "") == request_id:
                state["inFlight"] = None
            if mark_remote_busy_uncertain:
                state["remoteBusyUncertain"] = True
                state["remoteBusyReason"] = (
                    uncertain_reason or "客户端请求超时或网络中断，远端模型服务可能仍在推理"
                )[:300]
                state["remoteBusyRequestId"] = request_id
                state["remoteBusySince"] = _utc_now_iso()
                state["remoteBusyPid"] = os.getpid()

        self.mutate(_op)

    def acknowledge_remote_idle(
        self,
        *,
        operator: str,
        reason: str,
        evidence: str,
        task_id: str = "",
    ) -> dict[str, Any]:
        def _op(state: dict[str, Any]) -> dict[str, Any]:
            if isinstance(state.get("inFlight"), dict):
                raise RuntimeError("当前仍有活跃推理请求在执行，禁止解除忙碌保护")
            prev = {
                "wasUncertain": bool(state.get("remoteBusyUncertain")),
                "previousReason": str(state.get("remoteBusyReason") or ""),
                "previousRequestId": str(state.get("remoteBusyRequestId") or ""),
            }
            ack_rec = {
                "operator": operator[:120],
                "reason": reason[:300],
                "evidence": evidence[:500],
                "taskId": task_id[:64],
                "ackedAt": _utc_now_iso(),
                **prev,
            }
            state["remoteBusyUncertain"] = False
            state["remoteBusyReason"] = ""
            state["remoteBusyRequestId"] = ""
            state["remoteBusySince"] = ""
            state["remoteBusyPid"] = None
            state["lastAckIdle"] = ack_rec
            return ack_rec

        return self.mutate(_op)

    def reset_circuit_breaker_only(self) -> dict[str, Any]:
        def _op(state: dict[str, Any]) -> dict[str, Any]:
            cb = state["circuitBreaker"]
            cb["state"] = "closed"
            cb["consecutiveFailures"] = 0
            cb["openedAtEpoch"] = None
            cb["halfOpenProbeInFlight"] = False
            cb["lastFailureReason"] = ""
            return {
                "circuitBreaker": dict(cb),
                "remoteBusyUncertain": bool(state.get("remoteBusyUncertain")),
                "remoteBusyReason": str(state.get("remoteBusyReason") or ""),
            }

        return self.mutate(_op)

    def try_claim_health_probe_slot(self, *, min_interval_seconds: float) -> tuple[bool, float]:
        def _op(state: dict[str, Any]) -> tuple[bool, float]:
            now_ep = self._epoch_clock()
            last_ep = float(state.get("lastHealthProbeEpoch") or 0.0)
            wait_rem = (last_ep + min_interval_seconds) - now_ep
            if min_interval_seconds > 0 and wait_rem > 0:
                return False, round(wait_rem, 2)
            state["lastHealthProbeEpoch"] = now_ep
            return True, 0.0

        return self.mutate(_op)

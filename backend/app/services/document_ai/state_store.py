"""Atomic cross-process shared state store with strict Fail-Closed governance,
atomic queue admission (P0-2), long-inference lease heartbeat (P0-4), and bounded pruning (P1-2).
"""

from __future__ import annotations

import ctypes
import json
import os
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

_TERMINAL_JOB_STATUSES = frozenset({"COMPLETED", "PARTIAL", "DEGRADED", "FAILED", "CANCELLED", "INTERRUPTED"})
_ACTIVE_JOB_STATUSES = frozenset({"PENDING_DB", "QUEUED", "RUNNING"})


class StateStoreFailClosedError(RuntimeError):
    """Raised when persistent state cannot be trusted (corrupted, missing-after-init, or unwritable)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_now_iso() -> str:
    return _utc_now().isoformat().replace("+00:00", "Z")


def _parse_iso_utc(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _pid_alive(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if os.name == "nt":
        # On Windows, os.kill(pid, 0) dispatches CTRL_C_EVENT to the console process group!
        # Always query Win32 kernel32 OpenProcess + GetExitCodeProcess instead.
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        ERROR_ACCESS_DENIED = 5
        kernel32 = ctypes.windll.kernel32
        kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        kernel32.GetExitCodeProcess.restype = ctypes.c_int
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_int
        ctypes.set_last_error(0)
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, int(pid))
        if not handle:
            err = ctypes.get_last_error()
            return err == ERROR_ACCESS_DENIED
        try:
            exit_code = ctypes.c_uint32(0)
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return False
            return exit_code.value == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def acquire_cross_process_file_lock(fh: Any, *, timeout_seconds: float = 30.0) -> None:
    """Acquire an exclusive cross-process lock (POSIX fcntl.flock on Linux; Win32 msvcrt on Windows)."""
    if os.name == "posix":
        import fcntl

        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        return
    if os.name == "nt":
        import msvcrt

        fh.seek(0, os.SEEK_END)
        if fh.tell() == 0:
            fh.write(b"\x00")
            fh.flush()
        deadline = time.monotonic() + max(1.0, float(timeout_seconds))
        while True:
            try:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                return
            except OSError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.01)


def release_cross_process_file_lock(fh: Any) -> None:
    """Release an exclusive cross-process lock acquired by acquire_cross_process_file_lock."""
    if os.name == "posix":
        try:
            import fcntl

            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        return
    if os.name == "nt":
        try:
            import msvcrt

            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass


def _default_state() -> dict[str, Any]:
    return {
        "schemaVersion": 3,
        "initialized": True,
        "inFlight": None,
        "remoteBusyUncertain": False,
        "remoteBusyReason": "",
        "remoteBusyRequestId": "",
        "remoteBusySince": "",
        "remoteBusyPid": None,
        "stateIntegrityError": "",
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
        "persistentJobs": {},
        "lastHealthProbeEpoch": 0.0,
        "updatedAt": _utc_now_iso(),
    }


def _fail_closed_snapshot(code: str, reason: str) -> dict[str, Any]:
    st = _default_state()
    st["remoteBusyUncertain"] = True
    st["remoteBusyReason"] = reason[:300]
    st["stateIntegrityError"] = f"{code}: {reason}"[:360]
    return st


def prune_terminal_jobs(
    state: dict[str, Any],
    *,
    max_terminal: int = 50,
    ttl_hours: float = 72.0,
) -> int:
    """P1-2: Enforce bounded terminal job retention by both count and age."""
    jobs = state.get("persistentJobs")
    if not isinstance(jobs, dict):
        return 0
    now = _utc_now()
    cutoff = now - timedelta(hours=max(1.0, float(ttl_hours)))
    removed = 0

    expired_ids: list[str] = []
    terminal_ids: list[str] = []
    for jid, rec in jobs.items():
        if not isinstance(rec, dict):
            expired_ids.append(str(jid))
            continue
        if rec.get("status") in _TERMINAL_JOB_STATUSES:
            ts = _parse_iso_utc(rec.get("finishedAt") or rec.get("updatedAt"))
            if ts is not None and ts < cutoff:
                expired_ids.append(str(jid))
            else:
                terminal_ids.append(str(jid))
    for jid in expired_ids:
        jobs.pop(jid, None)
        removed += 1

    cap = max(1, int(max_terminal))
    if len(terminal_ids) > cap:
        terminal_ids.sort(key=lambda jid: str((jobs.get(jid) or {}).get("updatedAt") or ""))
        for old_id in terminal_ids[: len(terminal_ids) - cap]:
            jobs.pop(old_id, None)
            removed += 1
    return removed


class CrossProcessStateStore:
    """Thread-safe & process-safe JSON state store backed by POSIX flock + atomic replace."""

    def __init__(
        self,
        state_path: str | Path,
        *,
        epoch_clock: Callable[[], float] | None = None,
    ) -> None:
        self._state_path = Path(state_path)
        self._lock_path = self._state_path.with_suffix(self._state_path.suffix + ".lock")
        self._init_marker_path = self._state_path.with_suffix(self._state_path.suffix + ".initialized")
        self._thread_lock = threading.RLock()
        self._epoch_clock = epoch_clock or time.time

    @property
    def state_path(self) -> Path:
        return self._state_path

    def _ensure_parent_strict(self) -> None:
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(self._state_path.parent, 0o700)
            except OSError:
                pass
        except OSError as exc:
            raise StateStoreFailClosedError(
                "state_dir_unavailable",
                f"持久化状态目录不可创建或无权限（{self._state_path.parent}）：{exc}；禁止退回临时目录，已阻断外部推理",
            ) from exc

    @contextmanager
    def _locked(self) -> Iterator[None]:
        self._ensure_parent_strict()
        with self._thread_lock:
            try:
                fh = open(self._lock_path, "a+b")
            except OSError as exc:
                raise StateStoreFailClosedError(
                    "state_lock_unavailable",
                    f"无法打开跨进程状态锁文件（{self._lock_path}）：{exc}",
                ) from exc
            try:
                try:
                    os.chmod(self._lock_path, 0o600)
                except OSError:
                    pass
                acquire_cross_process_file_lock(fh)
                yield
            finally:
                release_cross_process_file_lock(fh)
                fh.close()

    def _touch_init_marker(self) -> None:
        if not self._init_marker_path.exists():
            fd = os.open(str(self._init_marker_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                os.write(fd, f"initialized_at={_utc_now_iso()}\n".encode("utf-8"))
                os.fsync(fd)
            finally:
                os.close(fd)

    def _read_unlocked(self) -> tuple[dict[str, Any], bool]:
        exists = self._state_path.exists()
        marker_exists = self._init_marker_path.exists()

        if not exists:
            if marker_exists:
                return (
                    _fail_closed_snapshot(
                        "state_file_missing_after_init",
                        "持久化状态文件在初始化后丢失，无法确认远端推理是否仍在运行，已 Fail-Closed 阻断新推理（需管理员核实后 ack-idle）",
                    ),
                    False,
                )
            st = _default_state()
            self._touch_init_marker()
            return st, True

        try:
            raw_text = self._state_path.read_text(encoding="utf-8")
        except OSError as exc:
            return (
                _fail_closed_snapshot(
                    "state_file_read_error",
                    f"无法读取持久化状态文件（权限或 I/O 异常）：{exc}；已 Fail-Closed 阻断新推理",
                ),
                False,
            )

        try:
            parsed = json.loads(raw_text)
        except Exception as exc:
            return (
                _fail_closed_snapshot(
                    "state_file_corrupted_json",
                    f"持久化状态文件 JSON 损坏（{type(exc).__name__}），无法确认远端推理状态，已 Fail-Closed 阻断新推理（需管理员核实后 ack-idle）",
                ),
                False,
            )

        if not isinstance(parsed, dict) or not isinstance(parsed.get("circuitBreaker"), dict) or not isinstance(parsed.get("queue"), dict):
            return (
                _fail_closed_snapshot(
                    "state_file_invalid_schema",
                    "持久化状态文件结构损坏（缺少核心字段），无法确认远端推理状态，已 Fail-Closed 阻断新推理",
                ),
                False,
            )

        base = _default_state()
        base.update(parsed)
        if not isinstance(base.get("persistentJobs"), dict):
            base["persistentJobs"] = {}
        self._touch_init_marker()
        return base, False

    def _write_unlocked(self, state: dict[str, Any]) -> None:
        state["updatedAt"] = _utc_now_iso()
        tmp_path = self._state_path.with_name(f".{self._state_path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        data = json.dumps(state, ensure_ascii=False, indent=2).encode("utf-8")
        try:
            fd = os.open(str(tmp_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                os.write(fd, data)
                os.fsync(fd)
            finally:
                os.close(fd)
            for attempt in range(4):
                try:
                    os.replace(str(tmp_path), str(self._state_path))
                    break
                except PermissionError:
                    if os.name != "nt" or attempt >= 3:
                        raise
                    time.sleep(0.015 * (attempt + 1))
            try:
                os.chmod(self._state_path, 0o600)
            except OSError:
                pass
            self._touch_init_marker()
        except OSError as exc:
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError:
                pass
            raise StateStoreFailClosedError(
                "state_file_write_error",
                f"持久化状态文件原子写入失败：{exc}",
            ) from exc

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
        try:
            with self._locked():
                state, needs_persist = self._read_unlocked()
                reconciled = self._reconcile_crashed_in_flight(state)
                if (needs_persist or reconciled) and not state.get("stateIntegrityError"):
                    self._write_unlocked(state)
                return json.loads(json.dumps(state))
        except StateStoreFailClosedError as exc:
            return _fail_closed_snapshot(exc.code, str(exc))

    def mutate(self, fn: Callable[[dict[str, Any]], Any], *, allow_when_corrupted: bool = False) -> Any:
        with self._locked():
            state, _ = self._read_unlocked()
            if state.get("stateIntegrityError") and not allow_when_corrupted:
                raise StateStoreFailClosedError(
                    "state_corrupted_blocked",
                    str(state["stateIntegrityError"]),
                )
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
        try:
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
        except StateStoreFailClosedError as exc:
            return False, "state_store_error", str(exc)

    def renew_in_flight_lease(self, *, request_id: str, extend_seconds: float) -> bool:
        """P0-4 + AUD-V2-04: Extend active `inFlight` AND matching `singleFlight` leader lease atomically."""
        try:
            def _op(state: dict[str, Any]) -> bool:
                cur = state.get("inFlight")
                if not isinstance(cur, dict):
                    return False
                if str(cur.get("requestId") or "") != request_id or cur.get("pid") != os.getpid():
                    return False
                now_ep = self._epoch_clock()
                new_exp = now_ep + max(30.0, float(extend_seconds))
                cur["expiresAtEpoch"] = max(float(cur.get("expiresAtEpoch") or 0.0), new_exp)
                cur["heartbeatAt"] = _utc_now_iso()
                # Also keep any matching Single-Flight leader lease alive so long VL calls never false-expire
                sf_map = state.get("singleFlight")
                if isinstance(sf_map, dict):
                    for rec in sf_map.values():
                        if (
                            isinstance(rec, dict)
                            and rec.get("status") == "IN_FLIGHT"
                            and str(rec.get("leaderRequestId") or "") == request_id
                            and rec.get("leaderPid") == os.getpid()
                        ):
                            rec["expiresAtEpoch"] = max(float(rec.get("expiresAtEpoch") or 0.0), new_exp)
                            rec["updatedAt"] = cur["heartbeatAt"]
                return True

            return bool(self.mutate(_op))
        except StateStoreFailClosedError:
            return False

    def release_in_flight(
        self,
        *,
        request_id: str,
        mark_remote_busy_uncertain: bool = False,
        uncertain_reason: str = "",
    ) -> None:
        try:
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
        except StateStoreFailClosedError:
            pass

    def atomic_reserve_job_slot(
        self,
        *,
        job_entry: dict[str, Any],
        max_active_jobs: int,
    ) -> tuple[bool, str, str, dict[str, Any] | None]:
        """P0-1 + P0-2: Atomically check Fail-Closed state, global capacity & per-task dedup, then reserve PENDING_DB."""
        try:
            def _op(state: dict[str, Any]) -> tuple[bool, str, str, dict[str, Any] | None]:
                if state.get("remoteBusyUncertain"):
                    reason = str(state.get("remoteBusyReason") or "远端模型服务状态未知")
                    state["queue"]["rejectedServerBusy"] = int(state["queue"].get("rejectedServerBusy") or 0) + 1
                    return False, "server_busy", f"远端模型服务处于忙碌未确认状态（Fail-Closed）：{reason}", None

                jobs = state.setdefault("persistentJobs", {})
                task_id = str(job_entry["taskId"])
                active_count = 0
                for existing in jobs.values():
                    if not isinstance(existing, dict):
                        continue
                    if existing.get("status") in _ACTIVE_JOB_STATUSES:
                        active_count += 1
                        if str(existing.get("taskId") or "") == task_id:
                            return (
                                False,
                                "already_running",
                                f"该对比任务已有进行中的 Document AI 辅助任务（{existing.get('jobId')}）",
                                existing,
                            )
                if active_count >= max(1, int(max_active_jobs)):
                    state["queue"]["rejectedQueueFull"] = int(state["queue"].get("rejectedQueueFull") or 0) + 1
                    return (
                        False,
                        "queue_full",
                        f"全局 Document AI 持久化队列已满（{active_count}/{max_active_jobs}），已快速降级",
                        None,
                    )

                reserved = dict(job_entry)
                reserved["status"] = "PENDING_DB"
                reserved["reservedByPid"] = os.getpid()
                reserved["updatedAt"] = _utc_now_iso()
                jobs[str(reserved["jobId"])] = reserved
                return True, "reserved", "", reserved

            return self.mutate(_op)
        except StateStoreFailClosedError as exc:
            return False, "state_store_error", str(exc), None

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
                "previousIntegrityError": str(state.get("stateIntegrityError") or ""),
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
            state["stateIntegrityError"] = ""
            state["lastAckIdle"] = ack_rec
            return ack_rec

        return self.mutate(_op, allow_when_corrupted=True)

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
                "stateIntegrityError": str(state.get("stateIntegrityError") or ""),
            }

        return self.mutate(_op)

    def try_claim_health_probe_slot(self, *, min_interval_seconds: float) -> tuple[bool, float]:
        try:
            def _op(state: dict[str, Any]) -> tuple[bool, float]:
                now_ep = self._epoch_clock()
                last_ep = float(state.get("lastHealthProbeEpoch") or 0.0)
                wait_rem = (last_ep + min_interval_seconds) - now_ep
                if min_interval_seconds > 0 and wait_rem > 0:
                    return False, round(wait_rem, 2)
                state["lastHealthProbeEpoch"] = now_ep
                return True, 0.0

            return self.mutate(_op)
        except StateStoreFailClosedError:
            return True, 0.0

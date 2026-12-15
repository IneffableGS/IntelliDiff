"""Linux port ownership and readiness checks for the offline IntelliDiff (idiff) service."""

import argparse
import ctypes
import errno
import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import ProxyHandler, build_opener


PROC = Path("/proc")
SERVICE_UNITS = {"idiff.service", "civs.service", "print-platform.service", "intellidiff.service"}
ALREADY_RUNNING = 10


def free(host, port):
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
        except OSError as exc:
            if exc.errno != errno.EADDRINUSE:
                raise
            return False
    return True


def listeners(port):
    sockets = {}
    for table in ("tcp", "tcp6"):
        try:
            rows = (PROC / "net" / table).read_text().splitlines()[1:]
        except FileNotFoundError:
            continue
        for row in rows:
            fields = row.split()
            if fields[3] == "0A" and int(fields[1].rsplit(":", 1)[1], 16) == port:
                sockets[f"socket:[{fields[9]}]"] = set()
    if not sockets:
        return sockets
    for process in PROC.iterdir():
        if not process.name.isdecimal():
            continue
        try:
            for fd in (process / "fd").iterdir():
                try:
                    inode = os.readlink(fd)
                except OSError:
                    continue
                if inode in sockets:
                    sockets[inode].add(int(process.name))
        except OSError:
            continue
    return sockets


def unit_of(pid):
    for line in (PROC / str(pid) / "cgroup").read_text().splitlines():
        for part in reversed(line.split(":", 2)[-1].split("/")):
            if part.endswith(".service"):
                return part
    return ""


def is_civs(pid, root, port):
    process = PROC / str(pid)
    python = root / "backend/.venv/bin/python"
    try:
        args = (process / "cmdline").read_bytes().rstrip(b"\0").split(b"\0")
        return (
            len(args) == 10
            and Path(os.fsdecode(args[0])).name == python.name
            and Path(os.fsdecode(args[0])).parent.resolve() == python.parent
            and args[1:4] == [b"-m", b"uvicorn", b"app.main:app"]
            and args[4] == b"--host"
            and args[6:] == [b"--port", str(port).encode(), b"--workers", b"1"]
            and (process / "cwd").resolve(strict=True) == root / "backend"
            and os.path.samefile(process / "exe", python)
        )
    except OSError:
        return False


def identified(root, port, *, pending=False):
    sockets = listeners(port)
    if not sockets or any(not owners for owners in sockets.values()):
        if pending:
            return set()
        raise RuntimeError("无法确认所有监听进程（权限不足、监听已变化或端口正在绑定）")
    pids = set().union(*sockets.values())
    unknown = sorted(pid for pid in pids if not is_civs(pid, root, port))
    if unknown:
        raise RuntimeError(f"监听 PID {unknown} 无法证明属于 {root} 的 IntelliDiff 服务，保留现有进程")
    return pids


def service_properties(unit):
    result = subprocess.run(
        ["systemctl", "show", unit, "-p", "LoadState", "-p", "WorkingDirectory",
         "-p", "ExecStart", "-p", "ActiveState"],
        capture_output=True, text=True, timeout=10,
    )
    return dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)


def verify_unit(unit, root):
    properties = service_properties(unit)
    if (
        properties.get("LoadState") != "loaded"
        or Path(properties.get("WorkingDirectory") or "/").resolve() != root
        or not properties.get("ExecStart", "").startswith(f"{{ path={root}/start.sh ;")
    ):
        raise RuntimeError(f"{unit} 的 WorkingDirectory 或 ExecStart 与 {root} 不符")
    return properties


def _verify_pid_ownership(pid, root, port):
    if (
        not is_civs(pid, root, port)
        or (PROC / str(pid)).stat().st_uid != os.geteuid()
        or unit_of(pid) not in {"", unit_of(os.getpid())}
        or not any(pid in owners for owners in listeners(port).values())
    ):
        raise RuntimeError(f"残留 PID {pid} 归属已改变或运行用户不同")


def terminate(pid, root, port):
    descriptor = None
    try:
        descriptor = os.pidfd_open(pid)
    except ProcessLookupError:
        return
    except AttributeError:
        descriptor = None
    except OSError as exc:
        if exc.errno in (errno.ENOSYS, errno.EOPNOTSUPP):
            # Older Linux kernels (e.g. Kylin V10 / kernel < 5.3) do not implement pidfd_open.
            descriptor = None
        else:
            raise RuntimeError(f"无法安全锁定残留 PID {pid}（需要内核 pidfd）：{exc}") from exc

    if descriptor is not None:
        try:
            _verify_pid_ownership(pid, root, port)
            signal.pidfd_send_signal(descriptor, signal.SIGTERM)
        finally:
            os.close(descriptor)
        return

    _verify_pid_ownership(pid, root, port)
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return


def release(root, host, port, *, keep_healthy=False):
    if free(host, port):
        return 0
    pids = identified(root, port)
    own_unit = unit_of(os.getpid())
    units = {pid: unit_of(pid) for pid in pids}
    if keep_healthy and healthy(host, port):
        if identified(root, port) != pids:
            raise RuntimeError("健康检查期间监听进程已变化")
        print(f"IntelliDiff 已就绪，沿用当前实例（PID {sorted(pids)}）")
        return ALREADY_RUNNING
    managed = {unit for unit in units.values() if unit in SERVICE_UNITS}
    for unit in managed:
        if keep_healthy or unit == own_unit:
            raise RuntimeError(f"端口属于 {unit}，请使用离线服务脚本重启")
        verify_unit(unit, root)
    for pid, unit in units.items():
        if unit not in managed and unit not in {"", own_unit}:
            raise RuntimeError(f"PID {pid} 属于其他 systemd 单元 {unit}")
        if unit not in managed and (PROC / str(pid)).stat().st_uid != os.geteuid():
            raise RuntimeError(f"PID {pid} 的运行用户不同")
    for unit in sorted(managed):
        subprocess.run(["systemctl", "stop", unit], check=True, timeout=95)
    for pid, unit in units.items():
        if unit not in managed:
            try:
                terminate(pid, root, port)
            except ProcessLookupError:
                continue
    deadline = time.monotonic() + 15
    while not free(host, port):
        if time.monotonic() >= deadline:
            raise RuntimeError(f"等待旧实例退出超时，当前监听 PID {sorted(set().union(*listeners(port).values()))}")
        time.sleep(0.2)
    print("旧 IntelliDiff 实例已停止，端口已释放")
    return 0


def healthy(host, port):
    host = "127.0.0.1" if host == "0.0.0.0" else host
    try:
        with build_opener(ProxyHandler({})).open(f"http://{host}:{port}/api/v1/health", timeout=2) as response:
            return response.status == 200 and json.load(response)["data"]["ok"] is True
    except (OSError, ValueError, KeyError, TypeError):
        return False


def wait_ready(root, host, port, target):
    pid = int(target) if target.isdecimal() else None
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if pid is not None:
            try:
                state = (PROC / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()[0]
            except FileNotFoundError:
                state = "Z"
            if state == "Z":
                raise RuntimeError(f"API 进程 PID {pid} 已退出，请查看 server.log")
        if target in SERVICE_UNITS and verify_unit(target, root).get("ActiveState") not in {"active", "activating"}:
            raise RuntimeError(f"{target} 已停止或启动失败，请查看 journalctl -u {target}")
        if not free(host, port):
            pids = identified(root, port, pending=True)
            if pid is not None:
                matches = pids == {pid}
            else:
                matches = not target or all(unit_of(owner) == target for owner in pids)
            if pids and matches and healthy(host, port) and pids == identified(root, port, pending=True):
                print(f"IntelliDiff 健康检查通过（PID {sorted(pids)}）")
                return
        time.sleep(0.25)
    raise RuntimeError("等待已识别的 IntelliDiff 实例通过健康检查超时，请查看 server.log 与服务日志")


def launch(root, host, port, parent):
    # On older kernels without pidfd, prevent new foreground launchers leaving an orphan.
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(1, signal.SIGTERM, 0, 0, 0) != 0:  # PR_SET_PDEATHSIG
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))
    if os.getppid() != int(parent):
        raise RuntimeError("IntelliDiff 启动器已退出")
    python = root / "backend/.venv/bin/python"
    os.chdir(root / "backend")
    os.execv(python, [str(python), "-m", "uvicorn", "app.main:app",
                      "--host", host, "--port", str(port), "--workers", "1"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("prepare", "release", "wait", "validate-unit", "probe", "launch"))
    parser.add_argument("root", type=Path)
    parser.add_argument("host")
    parser.add_argument("port", type=int)
    parser.add_argument("target", nargs="?", default="")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("PORT 必须为 1–65535")
    root = args.root.resolve()
    try:
        if args.action == "wait":
            wait_ready(root, args.host, args.port, args.target)
        elif args.action == "validate-unit":
            verify_unit(args.target, root)
        elif args.action == "probe":
            if not free(args.host, args.port):
                identified(root, args.port)
        elif args.action == "launch":
            launch(root, args.host, args.port, args.target)
        else:
            return release(root, args.host, args.port, keep_healthy=args.action == "prepare")
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"端口 {args.host}:{args.port} 检查失败：{exc}。可运行 ss -ltnp 'sport = :{args.port}'。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

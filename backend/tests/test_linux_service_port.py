import errno
import importlib.util
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest


requires_linux = pytest.mark.skipif(sys.platform != "linux", reason="requires Linux /proc")
HELPER = Path(__file__).resolve().parents[2] / "deploy" / "service-port.py"


@pytest.fixture
def control():
    spec = importlib.util.spec_from_file_location("civs_service_port", HELPER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(root, port, action, target=""):
    return subprocess.run(
        [sys.executable, str(HELPER), action, str(root), "127.0.0.1", str(port), target],
        capture_output=True, text=True, timeout=12,
    )


@pytest.fixture
def installation(tmp_path):
    backend = tmp_path / "backend"
    venv_bin = backend / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    (venv_bin / "python").symlink_to(sys.executable)
    (backend / "uvicorn.py").write_text(
        "import sys\n"
        "from http.server import BaseHTTPRequestHandler, HTTPServer\n"
        "class Handler(BaseHTTPRequestHandler):\n"
        "    def do_GET(self):\n"
        "        self.send_response(200); self.end_headers()\n"
        "        self.wfile.write(b'{\"data\":{\"ok\":true}}')\n"
        "HTTPServer((sys.argv[3], int(sys.argv[5])), Handler).serve_forever()\n",
        encoding="utf-8",
    )
    return tmp_path


@requires_linux
def test_repeated_start_is_noop_and_deploy_reclaims_owned_listener(installation):
    if not hasattr(os, "pidfd_open"):
        pytest.skip("requires pidfd")
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    backend = installation / "backend"
    with subprocess.Popen(
        [str(backend / ".venv/bin/python"), "-m", "uvicorn", "app.main:app",
         "--host", "127.0.0.1", "--port", str(port), "--workers", "1"],
        cwd=backend, stderr=subprocess.DEVNULL,
    ) as process:
        try:
            health = run(installation, port, "wait", str(process.pid))
            assert health.returncode == 0, health.stderr
            duplicate = run(installation, port, "prepare")
            assert duplicate.returncode == 10, duplicate.stderr
            assert process.poll() is None
            takeover = run(installation, port, "release")
            assert takeover.returncode == 0, takeover.stderr
            process.wait(timeout=3)
            assert run(installation, port, "release").returncode == 0
        finally:
            if process.poll() is None:
                process.terminate()


@requires_linux
def test_other_listener_blocks_release_and_is_preserved(installation):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        result = run(installation, port, "release")
        assert result.returncode == 1
        assert str(port) in result.stderr and str(os.getpid()) in result.stderr
        assert listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN) == 1


@requires_linux
def test_abnormal_exit_fails_readiness_and_next_start_can_proceed(installation):
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    with subprocess.Popen([sys.executable, "-c", "raise SystemExit(3)"]) as process:
        process.wait(timeout=3)
        result = run(installation, port, "wait", str(process.pid))
    assert result.returncode == 1
    assert run(installation, port, "prepare").returncode == 0


def test_managed_release_uses_only_verified_unit(control, tmp_path, monkeypatch):
    checked_units = []
    commands = []
    check_free = iter([False, True])
    monkeypatch.setattr(control, "free", lambda host, port: next(check_free))
    monkeypatch.setattr(control, "identified", lambda root, port: {101})
    monkeypatch.setattr(control, "unit_of", lambda pid: "print-platform.service" if pid == 101 else "")
    monkeypatch.setattr(control, "verify_unit", lambda unit, root: checked_units.append((unit, root)))
    monkeypatch.setattr(control.subprocess, "run", lambda command, **kwargs: commands.append(command))

    assert control.release(tmp_path, "127.0.0.1", 8011) == 0
    assert checked_units == [("print-platform.service", tmp_path)]
    assert commands == [["systemctl", "stop", "print-platform.service"]]


def test_unverified_listener_blocks_before_any_stop(control, tmp_path, monkeypatch):
    monkeypatch.setattr(control, "listeners", lambda port: {"socket:[1]": {101}, "socket:[2]": {202}})
    monkeypatch.setattr(control, "is_civs", lambda pid, root, port: pid == 101)
    monkeypatch.setattr(control, "free", lambda host, port: False)

    with pytest.raises(RuntimeError, match="202"):
        control.release(tmp_path, "127.0.0.1", 8011)


def test_no_pidfd_falls_back_to_verified_kill_on_enosys(control, tmp_path, monkeypatch):
    def unsupported(pid):
        raise OSError(errno.ENOSYS, "Function not implemented")

    killed = []
    monkeypatch.setattr(control.os, "pidfd_open", unsupported, raising=False)
    monkeypatch.setattr(control, "_verify_pid_ownership", lambda pid, root, port: None)
    monkeypatch.setattr(control.os, "kill", lambda pid, sig: killed.append((pid, sig)))

    control.terminate(101, tmp_path, 8011)
    assert killed == [(101, control.signal.SIGTERM)]


def test_no_pidfd_blocks_kill_when_ownership_verification_fails(control, tmp_path, monkeypatch):
    def unsupported(pid):
        raise OSError(errno.ENOSYS, "Function not implemented")

    def fail_verify(pid, root, port):
        raise RuntimeError(f"残留 PID {pid} 归属已改变或运行用户不同")

    monkeypatch.setattr(control.os, "pidfd_open", unsupported, raising=False)
    monkeypatch.setattr(control, "_verify_pid_ownership", fail_verify)
    monkeypatch.setattr(control.os, "kill", lambda *_: pytest.fail("unsafe signal"))

    with pytest.raises(RuntimeError, match="归属已改变"):
        control.terminate(101, tmp_path, 8011)


def test_pidfd_unexpected_oserror_fails_without_signalling(control, tmp_path, monkeypatch):
    def denied(pid):
        raise OSError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(control.os, "pidfd_open", denied, raising=False)
    monkeypatch.setattr(control.os, "kill", lambda *_: pytest.fail("unsafe signal"))

    with pytest.raises(RuntimeError, match="需要内核 pidfd"):
        control.terminate(101, tmp_path, 8011)

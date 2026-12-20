#!/usr/bin/env python3
"""启动前环境检测。只使用标准库，以便在虚拟环境创建之前运行。

报告写到 <根目录>/.data/diagnostics/latest.txt，并另存一份带时间戳的副本。
密钥只记录「已填写 / 未填写」，不写入报告。
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

CORE_IMPORTS = (
    "alembic",
    "cryptography",
    "fastapi",
    "httpx",
    "PIL",
    "uvicorn",
    "sqlalchemy",
    "pymysql",
    "pydantic_settings",
    "pymupdf",
    "cv2",
    "numpy",
    "scipy",
    "rapidfuzz",
)
OPTIONAL_IMPORTS = {
    "multipart": "上传 PDF 需要 python-multipart",
    "pdfplumber": "部分表格要靠 pdfplumber 补识别",
    "zxingcpp": "二维码解码不可用",
    "boto3": "未安装 S3 客户端，批量扫描不可用",
    "oracledb": "未安装 Oracle 驱动（默认青云与 Oracle 跑批需要）",
    "apscheduler": "未安装定时调度，批量只能手工触发",
    "pypdfium2": "批量任务无法渲染 PDF 页",
}
# 这些模块缺失只记说明。离线环境不安装、也不下载它们。
INFO_IMPORTS = {
    "paddle": "未安装 PaddlePaddle。扫描页不补文字，服务仍会启动",
    "paddleocr": "未安装 PaddleOCR。扫描页不补文字，且不会联网下载模型",
    "rapidocr_onnxruntime": "RapidOCR 未安装（默认 4 核纯 CPU OCR 路径需要 rapidocr-onnxruntime）",
}
S3_KEYS = (
    "S3_ENDPOINT_URL",
    "S3_ACCESS_KEY_ID",
    "S3_SECRET_ACCESS_KEY",
    "S3_BUCKET",
)
ORACLE_KEYS = (
    "ORACLE_HOST",
    "ORACLE_SERVICE_NAME",
    "ORACLE_USER",
    "ORACLE_PASSWORD",
)
AI_CORE_KEYS = (
    "MODEL_BASE_URL",
    "MODEL_TOKEN_URL",
    "MODEL_VERSION",
    "MODEL_APP_ID",
    "MODEL_CLIENT_KEY",
    "MODEL_CLIENT_SEC",
)
AI_DOMAIN_KEYS = (
    "MODEL_DOMAIN",
    "MODEL_DOMAIN_AUDIT",
)
AI_KEYS = AI_CORE_KEYS + ("MODEL_DOMAIN",)
TRACKED_KEYS = ("DATABASE_URL", "STATIC_DIR") + S3_KEYS + ORACLE_KEYS + AI_KEYS
_SECRET_ASSIGN = re.compile(
    r"(?i)\b([A-Za-z0-9_]*(?:SECRET|PASSWORD|TOKEN|API_KEY|ACCESS_KEY|CLIENT_SEC)[A-Za-z0-9_]*)"
    r"\s*[=:]\s*(\"[^\"]*\"|'[^']*'|\S+)"
)
_URL_USERINFO = re.compile(r"://[^\s/@]+:[^\s/@]+@")
_ENV_LINE = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


@dataclass
class Finding:
    level: str
    message: str


def _now() -> datetime:
    return datetime.now(timezone.utc).astimezone()


def _diag_dir(root: Path) -> Path:
    path = root / ".data" / "diagnostics"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _session_path(root: Path) -> Path:
    return _diag_dir(root) / "session.json"


def _load_session(root: Path) -> dict:
    path = _session_path(root)
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("findings", [])
                data.setdefault("logs", [])
                data.setdefault("secrets", [])
                return data
        except (OSError, json.JSONDecodeError):
            pass
    stamp = _now().strftime("%Y%m%d-%H%M%S")
    return {
        "startedAt": _now().isoformat(timespec="seconds"),
        "stamp": stamp,
        "profile": "standalone",
        "findings": [],
        "logs": [],
        "secrets": [],
        "actions": {"REBUILD_VENV": "0", "NEED_NODE": "1"},
    }


def _save_session(root: Path, session: dict) -> None:
    stored = dict(session)
    stored["secrets"] = []
    _session_path(root).write_text(
        json.dumps(stored, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def parse_env_file(text: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = _ENV_LINE.match(line)
        if not match:
            continue
        value = match.group(2).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        found[match.group(1)] = value
    return found


def collect_secret_values(root: Path) -> list[str]:
    values: list[str] = []
    for path in (root / ".env", root / "backend" / ".env"):
        if not path.is_file():
            continue
        try:
            parsed = parse_env_file(path.read_text(encoding="utf-8"))
        except OSError:
            continue
        for key, value in parsed.items():
            if value and len(value) >= 8 and _looks_sensitive(key):
                values.append(value)
    for key, value in os.environ.items():
        if value and len(value) >= 8 and _looks_sensitive(key):
            values.append(value)
    return values


def _looks_sensitive(key: str) -> bool:
    upper = key.upper()
    markers = ("SECRET", "PASSWORD", "TOKEN", "API_KEY", "ACCESS_KEY", "CLIENT_SEC")
    return any(marker in upper for marker in markers)


def scrub(text: str, secrets: list[str] | None = None) -> str:
    cleaned = _URL_USERINFO.sub("://***@", text)
    cleaned = _SECRET_ASSIGN.sub(lambda match: f"{match.group(1)}=***", cleaned)
    for secret in secrets or []:
        if secret and len(secret) >= 8:
            cleaned = cleaned.replace(secret, "***")
    return cleaned


def _configured_map(root: Path) -> dict[str, bool]:
    state = {key: bool(os.environ.get(key, "").strip()) for key in TRACKED_KEYS}
    for path in (root / ".env", root / "backend" / ".env"):
        if not path.is_file():
            continue
        try:
            parsed = parse_env_file(path.read_text(encoding="utf-8"))
        except OSError:
            continue
        for key, value in parsed.items():
            if key in state and value.strip():
                state[key] = True
    return state


def assess_node(
    node: tuple[int, str] | None,
    *,
    skip_build: bool,
    dist_exists: bool,
    profile: str,
) -> tuple[list[Finding], str]:
    if profile == "api":
        return [], "0"
    if dist_exists and (skip_build or node is None or node[0] < 22):
        findings: list[Finding] = []
        if node is None:
            findings.append(Finding("warning", "未检测到 Node.js，将使用已构建的前端"))
        elif node[0] < 22:
            findings.append(Finding("warning", f"Node.js {node[1]} 低于 22，将使用已构建的前端"))
        return findings, "0"
    if node is None:
        return [Finding("blocker", "未检测到 Node.js 22 或更高，且没有 dist/index.html，无法构建页面")], "1"
    if node[0] < 22:
        return [Finding("blocker", f"需要 Node.js 22 或更高，当前为 {node[1]}")], "1"
    if dist_exists and skip_build:
        return [], "0"
    return [], "1"


def classify_import_lines(lines: list[str]) -> list[Finding]:
    findings: list[Finding] = []
    for raw in lines:
        parts = raw.split()
        if len(parts) < 2 or parts[0] not in {"OK", "FAIL"}:
            continue
        name = parts[1]
        if parts[0] == "OK":
            continue
        reason = parts[2] if len(parts) > 2 else "ImportError"
        if name in CORE_IMPORTS or name == "app.main":
            findings.append(Finding("blocker", f"无法导入 {name}（{reason}），服务起不来"))
        elif name in OPTIONAL_IMPORTS:
            findings.append(Finding("warning", f"{OPTIONAL_IMPORTS[name]}（{reason}）"))
        elif name in INFO_IMPORTS:
            findings.append(Finding("info", f"{INFO_IMPORTS[name]}（{reason}）"))
        else:
            findings.append(Finding("warning", f"可选模块 {name} 导入失败（{reason}）"))
    return findings


def port_blocker(host: str, port: int) -> Finding | None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if sys.platform == "linux":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
    except OSError as exc:
        return Finding("blocker", f"端口 {host}:{port} 不可用：{exc.strerror or exc}")
    finally:
        sock.close()
    return None


def _detect_node() -> tuple[int, str] | None:
    node = shutil.which("node")
    if not node:
        return None
    try:
        result = subprocess.run(
            [node, "-v"],
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    text = (result.stdout or result.stderr or "").strip()
    match = re.search(r"v?(\d+)", text)
    if result.returncode != 0 or not match:
        return None
    return int(match.group(1)), text


def _venv_python(root: Path) -> Path | None:
    candidates = (
        root / "backend" / ".venv" / "bin" / "python",
        root / "backend" / ".venv" / "Scripts" / "python.exe",
    )
    for path in candidates:
        if path.exists():
            return path
    return None


def _venv_should_rebuild(root: Path) -> bool:
    python = _venv_python(root)
    venv_dir = root / "backend" / ".venv"
    if not venv_dir.exists():
        return False
    if python is None:
        return True
    cfg = venv_dir / "pyvenv.cfg"
    if cfg.is_file():
        try:
            for line in cfg.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("home = "):
                    home = Path(line.split("=", 1)[1].strip())
                    if not home.exists():
                        return True
        except OSError:
            return True
    try:
        result = subprocess.run(
            [str(python), "-c", "import sys; print(sys.prefix)"],
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired):
        return True
    return result.returncode != 0 or not (result.stdout or "").strip()


def _libgomp_missing() -> bool:
    if platform.system() != "Linux":
        return False
    try:
        ctypes.CDLL("libgomp.so.1")
    except OSError:
        return True
    return False


def _gib(value: int) -> str:
    return f"{value / (1024 ** 3):.1f} GiB"


def run_pre(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    diag = _diag_dir(root)
    probe = diag / ".write-probe"
    writable = True
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
    except OSError:
        writable = False

    findings: list[Finding] = []
    version = f"{sys.version_info[0]}.{sys.version_info[1]}.{sys.version_info[2]}"
    findings.append(Finding("info", f"系统：{platform.platform()} / {platform.machine()}"))
    findings.append(Finding("info", f"Python：{version} ({sys.executable})"))
    if sys.version_info < (3, 11):
        findings.append(Finding("blocker", f"需要 Python 3.11 或更高，当前为 {version}"))
    elif args.profile == "standalone":
        try:
            import ensurepip  # noqa: F401
            import venv  # noqa: F401
        except Exception as exc:  # noqa: BLE001
            findings.append(Finding("blocker", f"当前 Python 不能创建虚拟环境：{type(exc).__name__}"))

    usage = shutil.disk_usage(root if root.exists() else Path.cwd())
    findings.append(Finding("info", f"磁盘可用：{_gib(usage.free)}"))
    if usage.free < 200 * 1024**2:
        findings.append(Finding("blocker", "可用磁盘不足 200 MiB，日志和数据库写不下"))
    elif usage.free < 1 * 1024**3:
        findings.append(Finding("warning", "可用磁盘不足 1 GiB，数据库和日志可能写不下"))

    if not writable:
        findings.append(Finding("blocker", f"数据目录不可写：{diag}"))
    else:
        findings.append(Finding("info", f"数据目录可写：{root / '.data'}"))

    occupied = port_blocker(args.host, args.port)
    if occupied:
        findings.append(occupied)
    else:
        findings.append(Finding("info", f"端口 {args.host}:{args.port} 空闲"))

    dist_exists = (root / "dist" / "index.html").is_file()
    findings.append(Finding("info", "前端 dist：已构建" if dist_exists else "前端 dist：未构建"))
    node_findings, need_node = assess_node(
        _detect_node(),
        skip_build=bool(args.skip_build),
        dist_exists=dist_exists,
        profile=args.profile,
    )
    findings.extend(node_findings)

    rebuild = "0"
    if args.profile == "standalone":
        if _venv_should_rebuild(root):
            rebuild = "1"
            findings.append(Finding("info", "虚拟环境不可用（常见于从别的机器拷贝），启动时会重建"))
        elif _venv_python(root):
            findings.append(Finding("info", "虚拟环境：可运行"))
        else:
            findings.append(Finding("info", "虚拟环境：尚未创建"))

    if _libgomp_missing():
        bundled_gomp = root / "backend" / "vendor" / "syslibs" / platform.machine() / "libgomp.so.1"
        if bundled_gomp.is_file():
            findings.append(Finding("info", "系统无 libgomp.so.1，将自动使用离线包自带版本（backend/vendor/syslibs）"))
        else:
            findings.append(
                Finding("warning", "系统无 libgomp.so.1 且离线包未携带，PaddleOCR 无法加载，将降级为 RapidOCR 或不可用")
            )
    paddle_root = root / "backend" / "vendor" / "paddleocr" / "det"
    paddle_det = next(paddle_root.glob("**/inference.pdmodel"), None) if paddle_root.is_dir() else None
    wheel_dir = root / "backend" / "vendor" / "wheels"
    wheel_count = len(list(wheel_dir.glob("*.whl"))) if wheel_dir.is_dir() else 0
    if wheel_count:
        findings.append(Finding("info", f"本地安装包：backend/vendor/wheels（{wheel_count} 个）"))
    else:
        findings.append(Finding("info", "本地安装包：backend/vendor/wheels 还没有 wheel"))
    if paddle_det is not None and paddle_det.is_file():
        findings.append(Finding("info", "PaddleOCR 模型：已放在 backend/vendor/paddleocr"))
    else:
        findings.append(Finding("info", "PaddleOCR 模型：未放在 backend/vendor/paddleocr，扫描页不补文字"))

    configured = _configured_map(root)
    for key in TRACKED_KEYS:
        if key == "DATABASE_URL" and not configured.get(key):
            findings.append(Finding("info", "DATABASE_URL：未显式配置，将使用默认 MySQL 地址（10.0.141.83:3306/ppf）"))
        elif key == "STATIC_DIR" and not configured.get(key):
            findings.append(Finding("info", "STATIC_DIR：使用 dist/"))
        else:
            state = "已填写" if configured.get(key) else "未填写"
            findings.append(Finding("info", f"{key}：{state}"))
    if not all(configured.get(key) for key in S3_KEYS):
        missing = [key for key in S3_KEYS if not configured.get(key)]
        findings.append(
            Finding(
                "info",
                "青云对象存储未配齐（" + "、".join(missing) + "）。批量扫描不可用；手工比对不受影响",
            )
        )
    ai_core_ok = all(configured.get(key) for key in AI_CORE_KEYS)
    ai_domain_ok = any(configured.get(key) for key in AI_DOMAIN_KEYS)
    if ai_core_ok and ai_domain_ok:
        findings.append(Finding("info", "AI 基座：已填写，模型 GLM-5.3-Flash"))
    else:
        missing_ai = [key for key in AI_CORE_KEYS if not configured.get(key)]
        if not ai_domain_ok:
            missing_ai.append("MODEL_DOMAIN|MODEL_DOMAIN_AUDIT")
        findings.append(
            Finding(
                "info",
                "AI 基座未配齐（" + "、".join(missing_ai) + "）。AI 识别/终验将降级为本地规则，不影响启动",
            )
        )

    session = {
        "startedAt": _now().isoformat(timespec="seconds"),
        "stamp": _now().strftime("%Y%m%d-%H%M%S"),
        "profile": args.profile,
        "findings": [asdict(item) for item in findings],
        "logs": [],
        "secrets": collect_secret_values(root),
        "actions": {"REBUILD_VENV": rebuild, "NEED_NODE": need_node},
    }
    _write_actions(root, session["actions"])
    return _publish(root, session)


def _write_actions(root: Path, actions: dict[str, str]) -> None:
    lines = [f"{key}={value}" for key, value in actions.items()]
    (_diag_dir(root) / "actions.env").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _publish(root: Path, session: dict) -> int:
    secrets = list(session.get("secrets") or [])
    session["secrets"] = []
    for item in session["findings"]:
        item["message"] = scrub(str(item.get("message") or ""), secrets)
    for item in session["logs"]:
        item["text"] = scrub(str(item.get("text") or ""), secrets)
    _save_session(root, session)
    text = render_report(session)
    diag = _diag_dir(root)
    latest = diag / "latest.txt"
    stamped = diag / f"startup-{session['stamp']}.txt"
    latest.write_text(text, encoding="utf-8")
    stamped.write_text(text, encoding="utf-8")
    blockers = [item for item in session["findings"] if item["level"] == "blocker"]
    warnings = [item for item in session["findings"] if item["level"] == "warning"]
    if blockers:
        print(f"诊断结论：已中止（阻断 {len(blockers)}，警告 {len(warnings)}）")
        for item in blockers:
            print(f"- {item['message']}")
    else:
        print(f"诊断结论：可启动（警告 {len(warnings)}）")
    print(f"报告：{latest}")
    return 1 if blockers else 0


def render_report(session: dict) -> str:
    findings = session.get("findings") or []
    blockers = [item["message"] for item in findings if item["level"] == "blocker"]
    warnings = [item["message"] for item in findings if item["level"] == "warning"]
    infos = [item["message"] for item in findings if item["level"] == "info"]
    conclusion = "已中止" if blockers else "可启动"
    lines = [
        "IntelliDiff（瑞智核芯 • 智核比对）启动诊断",
        f"时间：{session.get('startedAt', '')}",
        f"配置：{session.get('profile', '')}",
        f"结论：{conclusion}",
        f"阻断：{len(blockers)}",
        f"警告：{len(warnings)}",
        "",
        "[阻断]",
    ]
    lines.extend(f"- {item}" for item in blockers)
    if not blockers:
        lines.append("- （无）")
    lines.extend(["", "[警告]"])
    lines.extend(f"- {item}" for item in warnings)
    if not warnings:
        lines.append("- （无）")
    lines.extend(["", "[环境]"])
    lines.extend(f"- {item}" for item in infos)
    if not infos:
        lines.append("- （无）")
    logs = session.get("logs") or []
    if logs:
        lines.extend(["", "[命令输出]"])
        for item in logs:
            lines.append(f"== {item.get('title', '')} 退出码 {item.get('exitCode', '')} ==")
            lines.append(item.get("text") or "")
    lines.append("")
    return "\n".join(lines)


def _tail(text: str, limit: int = 200) -> str:
    rows = text.splitlines()
    if len(rows) <= limit:
        return text
    omitted = len(rows) - limit
    return f"（已省略前 {omitted} 行）\n" + "\n".join(rows[-limit:])


_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


def _read_log_text(path: Path) -> str:
    raw = path.read_bytes()
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        text = raw.decode("utf-16", errors="replace")
    elif raw.startswith(b"\xef\xbb\xbf"):
        text = raw.decode("utf-8-sig", errors="replace")
    else:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("gb18030", errors="replace")
    text = text.replace("\x00", "")
    return _ANSI_ESCAPE_RE.sub("", text)


def run_append(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    session = _load_session(root)
    session["secrets"] = collect_secret_values(root)
    title = args.title or "命令"
    code = int(args.exit_code)
    if code == 0:
        session["findings"].append({"level": "info", "message": f"{title}：完成"})
    else:
        level = "blocker" if args.severity == "blocker" else "warning"
        session["findings"].append({"level": level, "message": f"{title} 失败，退出码 {code}"})
        log_text = ""
        if args.log_file:
            try:
                log_text = _read_log_text(Path(args.log_file))
            except OSError as exc:
                log_text = f"无法读取日志：{type(exc).__name__}"
        session["logs"].append({"title": title, "exitCode": code, "text": _tail(log_text)})
    status = _publish(root, session)
    if args.severity == "blocker" and code != 0:
        return 1
    return status


def _probe_imports(python: str, backend: Path, secrets: list[str]) -> list[str]:
    names = list(CORE_IMPORTS) + list(OPTIONAL_IMPORTS)
    script = (
        "import importlib,sys\n"
        "for name in sys.argv[1:]:\n"
        "    try:\n"
        "        importlib.import_module(name)\n"
        "        print('OK', name)\n"
        "    except Exception as exc:\n"
        "        print('FAIL', name, type(exc).__name__)\n"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(backend) + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        result = subprocess.run(
            [python, "-c", script, *names],
            check=False,
            capture_output=True,
            text=True,
            timeout=180,
            cwd=str(backend),
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return [f"FAIL app.main {type(exc).__name__}"]
    lines = scrub(result.stdout or "", secrets).splitlines()
    smoke = (
        "import sys\n"
        "try:\n"
        "    import app.main\n"
        "    print('OK app.main')\n"
        "except Exception as exc:\n"
        "    print('FAIL app.main', type(exc).__name__)\n"
    )
    try:
        smoked = subprocess.run(
            [python, "-c", smoke],
            check=False,
            capture_output=True,
            text=True,
            timeout=180,
            cwd=str(backend),
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        lines.append(f"FAIL app.main {type(exc).__name__}")
        return lines
    lines.extend(scrub(smoked.stdout or "", secrets).splitlines())
    if smoked.returncode != 0 and not any(line.startswith("FAIL app.main") for line in lines):
        lines.append("FAIL app.main ImportError")
    return lines


def run_post(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    session = _load_session(root)
    secrets = collect_secret_values(root)
    session["secrets"] = secrets
    python = args.python or sys.executable
    backend = root if args.profile == "api" or not (root / "backend").is_dir() else root / "backend"
    session["findings"].extend(
        asdict(item) for item in classify_import_lines(_probe_imports(python, backend, secrets))
    )
    return _publish(root, session)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="检查 IntelliDiff（瑞智核芯 • 智核比对）能否在这台机器启动")
    sub = parser.add_subparsers(dest="command", required=True)

    pre = sub.add_parser("pre")
    pre.add_argument("--root", required=True)
    pre.add_argument("--port", type=int, default=8011)
    pre.add_argument("--host", default="127.0.0.1")
    pre.add_argument("--profile", choices=("standalone", "api"), default="standalone")
    pre.add_argument("--skip-build", action="store_true")
    pre.set_defaults(func=run_pre)

    post = sub.add_parser("post")
    post.add_argument("--root", required=True)
    post.add_argument("--python", default="")
    post.add_argument("--profile", choices=("standalone", "api"), default="standalone")
    post.set_defaults(func=run_post)

    append = sub.add_parser("append")
    append.add_argument("--root", required=True)
    append.add_argument("--title", required=True)
    append.add_argument("--exit-code", type=int, required=True)
    append.add_argument("--severity", choices=("blocker", "warning"), default="warning")
    append.add_argument("--log-file", default="")
    append.set_defaults(func=run_append)

    diagnose = sub.add_parser("diagnose", help="只读检查离线部署及内网依赖")
    diagnose.add_argument("--root", type=Path)
    diagnose.add_argument("--env-file", type=Path)
    selection = diagnose.add_mutually_exclusive_group()
    selection.add_argument("--check", action="append", choices=("local", "service", "ai", "qingcloud", "oracle", "mysql", "policy"))
    selection.add_argument("--all", action="store_true", help="检查本机、服务和内网依赖")
    diagnose.add_argument("--api-url", help="服务地址，例如 http://127.0.0.1:8011")
    diagnose.add_argument("--date", help="扫描日期 YYYY-MM-DD，默认使用批量时区的今天")
    diagnose.add_argument("--s3-prefix", help="覆盖青云发现前缀")
    diagnose.add_argument("--policy-file", type=Path, help="包含单个保单号的本地文件")
    diagnose.add_argument("--download-sample", action="store_true", help="另行下载并校验一份青云 PDF 样本")
    diagnose.set_defaults(func=run_diagnose, diagnose_parser=diagnose)
    return parser


def run_diagnose(args: argparse.Namespace) -> int:
    from doctor_diagnose import run

    return run(args, core_imports=CORE_IMPORTS)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env bash
# 离线部署验证脚本：校验 Python 依赖、健康接口、零外网引用、自托管字体、离线 OCR/PDF 资源
# 以及 Document AI 全来源（.env / systemd unit+drop-in / 运行进程 environ）实际关闭安全门禁。
# 若后续经内网验收签字并获授权开启 Document AI，可显式设置 ALLOW_DOCAI_ENABLED=1 放行门禁。
set -euo pipefail

BASE_URL="${1:-http://127.0.0.1:8011}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VENV_PY="$ROOT/backend/.venv/bin/python"
if [ ! -x "$VENV_PY" ]; then
  VENV_PY="$(command -v python3)"
fi

"$VENV_PY" - "$BASE_URL" "$ROOT" <<'PY'
import os
import re
import shlex
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from urllib.error import HTTPError, URLError

base = sys.argv[1].rstrip("/")
root_dir = Path(sys.argv[2])

def fetch(path: str):
    req = urllib.request.Request(f"{base}{path}")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.status, dict(resp.headers.items()), resp.read()

# 1. 健康检查
health_path = "/api/v1/health"
startup_wait = 120
deadline = time.monotonic() + startup_wait
waiting = False
while True:
    try:
        status, _hdrs, body = fetch(health_path)
        break
    except HTTPError as exc:
        sys.exit(f"[FAIL] {health_path} -> HTTP {exc.code}")
    except URLError as exc:
        if not isinstance(exc.reason, ConnectionRefusedError):
            sys.exit(f"[FAIL] {health_path} -> {exc.reason}")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            sys.exit(
                f"[FAIL] {health_path} -> 等待 {startup_wait} 秒后仍被拒绝连接。"
                "请核对监听地址和端口，并查看 .data/diagnostics/server.log 和服务日志。"
            )
        if not waiting:
            print(f"[WAIT] {health_path} -> 连接被拒绝，等待 API 启动（最多 {startup_wait} 秒）", flush=True)
            waiting = True
        time.sleep(min(2, remaining))
assert status == 200, f"/api/v1/health status={status}"
print(f"[PASS] /api/v1/health -> {status} {body.decode('utf-8', errors='replace')[:120]}")

# 2. 首页零外网 CDN 校验
status, _hdrs, html_bytes = fetch("/")
assert status == 200, f"/ status={status}"
html = html_bytes.decode("utf-8")
ext_urls = re.findall(r"https?://[^\s\"'<>]+", html)
assert not ext_urls, f"index.html contains external URLs: {ext_urls}"
assert "/fonts/fonts.css" in html, "index.html missing /fonts/fonts.css"
print("[PASS] / -> 200 OK, zero external CDN links")

# 3. 字体 CSS 与 7 套字体样本 WOFF2 校验
status, _hdrs, css_bytes = fetch("/fonts/fonts.css")
assert status == 200, f"/fonts/fonts.css status={status}"
css_text = css_bytes.decode("utf-8")
sub_imports = re.findall(r'@import\s+["\']\.\/([^"\']+)["\']', css_text)
assert len(sub_imports) >= 7, f"expected >=7 font imports, got {sub_imports}"

for sub in sub_imports:
    s_status, _s_hdrs, sub_bytes = fetch(f"/fonts/{sub}")
    assert s_status == 200, f"/fonts/{sub} status={s_status}"
    sub_css = sub_bytes.decode("utf-8")
    assert not re.findall(r"url\(['\"\s]*https?://", sub_css), f"external URL in /fonts/{sub}"
    woff2s = re.findall(r"url\(['\"]?\.\/([^'\")]+\.woff2)['\"]?\)", sub_css)
    assert woff2s, f"no woff2 in /fonts/{sub}"
    sub_dir = sub.rsplit("/", 1)[0]
    sample_url = f"/fonts/{sub_dir}/{woff2s[0]}"
    w_status, w_hdrs, w_bytes = fetch(sample_url)
    assert w_status == 200 and len(w_bytes) > 100, f"{sample_url} failed: {w_status}"
    print(f"[PASS] /fonts/{sub} -> 200 ({len(woff2s)} slices, sample={len(w_bytes)}B)")

# 4. PDF.js & Tesseract 离线资源校验
for asset in (
    "/pdfjs/pdf.worker.min.mjs",
    "/tesseract/worker.min.js",
    "/tesseract/core/tesseract-core-simd-lstm.wasm.js",
    "/tesseract/lang-data/chi_sim.traineddata.gz",
    "/tesseract/lang-data/eng.traineddata.gz",
):
    a_status, a_hdrs, a_bytes = fetch(asset)
    assert a_status == 200 and len(a_bytes) > 100, f"{asset} failed: {a_status}"
    print(f"[PASS] {asset} -> 200 ({len(a_bytes)} bytes)")

# 5. Document AI 实际关闭安全门禁校验（覆盖 .env + systemd unit/drop-in + 运行进程 /proc/<pid>/environ）
allow_docai_on = os.environ.get("ALLOW_DOCAI_ENABLED", "").strip().lower() in {"1", "true", "yes"}
SAFE_KEYS = (
    "DOCUMENT_AI_ENABLED",
    "DOCUMENT_AI_MODE",
    "DOCUMENT_AI_BATCH_ALLOWED",
    "DOCUMENT_AI_VL_ALLOWED_IN_SYNC",
    "DOCUMENT_AI_AUTO_TRIGGER_ON_PDF_COMPLETE",
)

def _read_env_file(p: Path) -> dict[str, str]:
    res: dict[str, str] = {}
    if not p.is_file():
        return res
    try:
        for raw in p.read_text(encoding="utf-8", errors="replace").splitlines():
            s = raw.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            k = k.strip()
            if k in SAFE_KEYS:
                res[k] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return res

def _read_systemd_unit(unit: str) -> tuple[dict[str, str], int | None]:
    res: dict[str, str] = {}
    main_pid: int | None = None
    try:
        cp = subprocess.run(
            ["systemctl", "show", unit, "-p", "Environment", "-p", "MainPID"],
            capture_output=True, text=True, timeout=5, check=False,
        )
        if cp.returncode == 0:
            for line in cp.stdout.splitlines():
                if line.startswith("Environment="):
                    val = line.split("=", 1)[1].strip()
                    for tok in shlex.split(val) if val else []:
                        if "=" in tok:
                            k, v = tok.split("=", 1)
                            if k in SAFE_KEYS:
                                res[k] = v
                elif line.startswith("MainPID="):
                    pid_s = line.split("=", 1)[1].strip()
                    if pid_s.isdigit() and int(pid_s) > 0:
                        main_pid = int(pid_s)
    except Exception:
        pass
    return res, main_pid

def _read_proc_environ(pid: int) -> dict[str, str]:
    res: dict[str, str] = {}
    try:
        raw = Path(f"/proc/{pid}/environ").read_bytes()
        for entry in raw.split(b"\x00"):
            if b"=" not in entry:
                continue
            k_b, v_b = entry.split(b"=", 1)
            k = k_b.decode("utf-8", errors="replace")
            if k in SAFE_KEYS:
                res[k] = v_b.decode("utf-8", errors="replace")
    except OSError:
        pass
    return res

all_sources: dict[str, dict[str, str]] = {".env": _read_env_file(root_dir / ".env")}
for u in ("idiff.service", "civs.service"):
    u_env, u_pid = _read_systemd_unit(u)
    if u_env:
        all_sources[f"systemd:{u}"] = u_env
    if u_pid is not None:
        p_env = _read_proc_environ(u_pid)
        if p_env:
            all_sources[f"proc_pid:{u_pid}"] = p_env

violations: list[str] = []
for src_name, vals in all_sources.items():
    if vals.get("DOCUMENT_AI_ENABLED", "").strip().lower() in {"1", "true", "yes", "on"}:
        violations.append(f"{src_name}:DOCUMENT_AI_ENABLED={vals['DOCUMENT_AI_ENABLED']}")
    m = vals.get("DOCUMENT_AI_MODE", "").strip().lower()
    if m and m != "off":
        violations.append(f"{src_name}:DOCUMENT_AI_MODE={m}")
    for bk in ("DOCUMENT_AI_BATCH_ALLOWED", "DOCUMENT_AI_VL_ALLOWED_IN_SYNC", "DOCUMENT_AI_AUTO_TRIGGER_ON_PDF_COMPLETE"):
        if vals.get(bk, "").strip().lower() in {"1", "true", "yes", "on"}:
            violations.append(f"{src_name}:{bk}={vals[bk]}")

if violations and not allow_docai_on:
    sys.exit(
        "[FAIL] Document AI 安全门禁拦截：检测到非关闭配置 -> "
        + ", ".join(violations)
        + "（候选版本默认必须保持 OFF；若已获内网签字授权开启，请显式设置 ALLOW_DOCAI_ENABLED=1 后重跑）"
    )
elif violations and allow_docai_on:
    print(f"[WARN] ALLOW_DOCAI_ENABLED=1 已放行以下非 OFF 配置: {violations}")
else:
    print("[PASS] Document AI Effective-OFF gate -> verified OFF across .env / systemd / live process environ")

print("OFFLINE_VERIFY_ALL_PASSED")
PY

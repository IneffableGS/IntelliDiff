#!/usr/bin/env bash
# Linux 服务器启动：检测环境、离线/在线安装固定依赖、连接 MySQL 主库拉起 API。
# 失败详情在 .data/diagnostics/latest.txt，不包含密钥内容。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

load_env_file() {
  local file="$1"
  [ -f "$file" ] || return 0
  local line key val
  while IFS= read -r line || [ -n "$line" ]; do
    # Windows 编辑的 .env 常带 CRLF；残留 \r 会让引号剥离失败（如 PORT='"8011"\r'）。
    line="${line%$'\r'}"
    line="${line#"${line%%[![:space:]]*}"}"
    line="${line%"${line##*[![:space:]]}"}"
    case "$line" in
      ""|\#*) continue ;;
    esac
    case "$line" in
      export\ *) line="${line#export }" ;;
    esac
    if [[ "$line" =~ ^([A-Za-z_][A-Za-z0-9_]*)[[:space:]]*=[[:space:]]*(.*)$ ]]; then
        key="${BASH_REMATCH[1]}"
        val="${BASH_REMATCH[2]}"
        if [ "${#val}" -ge 2 ]; then
          if [ "${val#\"}" != "$val" ] && [ "${val%\"}" != "$val" ]; then
            val="${val#\"}"
            val="${val%\"}"
          elif [ "${val#\'}" != "$val" ] && [ "${val%\'}" != "$val" ]; then
            val="${val#\'}"
            val="${val%\'}"
          fi
        fi
        if [ -z "${!key+x}" ]; then
          export "$key=$val"
        fi
    fi
  done < "$file"
}

# 先读取 .env（不覆盖命令行显式传入的环境变量），确保 OFFLINE_MODE / SKIP_BUILD / HOST_ADDRESS / PORT 生效。
load_env_file "$ROOT/.env"
load_env_file "$ROOT/backend/.env"

HOST_ADDRESS="${HOST_ADDRESS:-127.0.0.1}"
PORT="${PORT:-8011}"
SKIP_BUILD="${SKIP_BUILD:-0}"
OFFLINE_MODE="${OFFLINE_MODE:-0}"
CHECK_ONLY=0
if [ "${1:-}" = "--check" ]; then
  CHECK_ONLY=1
fi

PYTHON_BIN=""
if [ "${USE_SYSTEM_PYTHON:-0}" != "1" ] && [ -x "$ROOT/vendor/python/bin/python3" ]; then
  PYTHON_BIN="$ROOT/vendor/python/bin/python3"
elif command -v python3 >/dev/null 2>&1; then
  PYTHON_BIN="$(command -v python3)"
else
  echo "未找到 python3，且未发现内置 $ROOT/vendor/python/bin/python3。请安装 Python 3.11+ 或执行 ./deploy/offline-install.sh。"
  exit 1
fi

export PYTHONIOENCODING=utf-8
export PYTHONUTF8=1

doctor() {
  "$PYTHON_BIN" "$ROOT/scripts/doctor.py" "$@"
}

run_and_record() {
  local title="$1"
  local severity="$2"
  shift 2
  local log code
  log="$(mktemp)"
  set +e
  "$@" >"$log" 2>&1
  code=$?
  set -e
  if [ "$code" -ne 0 ]; then
    cat "$log"
  fi
  set +e
  doctor append --root "$ROOT" --title "$title" --exit-code "$code" --severity "$severity" --log-file "$log"
  local recorded=$?
  set -e
  rm -f "$log"
  if [ "$severity" = "blocker" ] && [ "$code" -ne 0 ]; then
    echo "失败：${title}。请把 .data/diagnostics/latest.txt 带回来。"
    exit "$recorded"
  fi
}

port_control() {
  "$PYTHON_BIN" "$ROOT/deploy/service-port.py" "$1" "$ROOT" "$HOST_ADDRESS" "$PORT" "${2:-}"
}

case "${1:-}" in
  --port-probe) port_control probe; exit ;;
  --release-port) port_control release; exit ;;
  --wait-ready) port_control wait "${2:-}"; exit ;;
  --validate-unit) port_control validate-unit "${2:-}"; exit ;;
esac

if [ "$CHECK_ONLY" = "0" ]; then
  mkdir -p "$ROOT/.data/diagnostics"
  exec 9>>"$ROOT/.data/diagnostics/start.lock"
  if ! flock -n 9; then
    if [ -n "${INVOCATION_ID:-}" ]; then
      echo "已有启动流程持有 IntelliDiff 启动锁，请查看 .data/diagnostics/server.log" >&2
      exit 1
    fi
    port_control wait
    exit
  fi
  port_status=0
  if [ -n "${INVOCATION_ID:-}" ]; then
    port_control release || port_status=$?
  else
    port_control prepare || port_status=$?
  fi
  if [ "$port_status" = "10" ] && [ -z "${INVOCATION_ID:-}" ]; then
    exit 0
  fi
  if [ "$port_status" != "0" ]; then
    exit 1
  fi
fi

SKIP_ARGS=()
if [ "$SKIP_BUILD" = "1" ] || [ "$OFFLINE_MODE" = "1" ] || { [ -f "$ROOT/dist/index.html" ] && ! command -v npm >/dev/null 2>&1; }; then
  SKIP_ARGS+=(--skip-build)
fi

doctor pre --root "$ROOT" --port "$PORT" --host "$HOST_ADDRESS" --profile standalone "${SKIP_ARGS[@]}" \
  || { echo "环境检测未通过。请把 .data/diagnostics/latest.txt 带回来。"; exit 1; }

set -a
# shellcheck disable=SC1091
. "$ROOT/.data/diagnostics/actions.env"
set +a

VENV_PY="$ROOT/backend/.venv/bin/python"
if [ "${REBUILD_VENV:-0}" = "1" ] && [ -d "$ROOT/backend/.venv" ]; then
  echo "虚拟环境不可用，正在重建 backend/.venv"
  rm -rf "$ROOT/backend/.venv"
fi
if [ ! -x "$VENV_PY" ]; then
  echo "创建 Python 虚拟环境..."
  (cd "$ROOT/backend" && "$PYTHON_BIN" -m venv .venv)
fi

WHEEL_DIR=""
if compgen -G "$ROOT/backend/vendor/wheels/*.whl" > /dev/null; then
  WHEEL_DIR="$ROOT/backend/vendor/wheels"
elif compgen -G "$ROOT/offline_wheels/*.whl" > /dev/null; then
  WHEEL_DIR="$ROOT/offline_wheels"
fi

EXTRAS="mysql,s3,oracle,batch,pdf"
# OCR 栈（paddlepaddle/paddleocr）由 deploy/install-ocr-offline.sh 按固定清单安装，
# 不走 `ocr` extra（它会强制拉 opencv-python/contrib，离线包不带）。

if "$VENV_PY" -c "import fastapi, uvicorn, sqlalchemy, pymysql, pydantic_settings, pymupdf, cv2, numpy, scipy, rapidfuzz, httpx, boto3, oracledb, apscheduler, pypdfium2, zxingcpp, pdfplumber" >/dev/null 2>&1; then
  echo "后端依赖已在虚拟环境里，跳过安装。"
elif [ -n "$WHEEL_DIR" ]; then
  echo "从本地离线包目录安装后端依赖（${WHEEL_DIR}）..."
  OFF_LOG="$(mktemp)"
  set +e
  (cd "$ROOT/backend" && "$VENV_PY" -m pip install --no-index --no-build-isolation --find-links "$WHEEL_DIR" -e ".[${EXTRAS}]") 2>&1 | tee "$OFF_LOG"
  OFF_CODE=${PIPESTATUS[0]}
  set -e
  doctor append --root "$ROOT" --title "从本地离线包安装" --exit-code "$OFF_CODE" --severity blocker --log-file "$OFF_LOG"
  rm -f "$OFF_LOG"
  if [ "$OFF_CODE" -ne 0 ]; then
    echo "本地离线安装失败。"
    exit 1
  fi
elif [ "$OFFLINE_MODE" = "1" ]; then
  echo "离线模式已启用，但未找到本地 wheel 目录（backend/vendor/wheels 或 offline_wheels）。"
  exit 1
else
  run_and_record "升级 pip" warning "$VENV_PY" -m pip install -U pip
  CORE_LOG="$(mktemp)"
  set +e
  (cd "$ROOT/backend" && "$VENV_PY" -m pip install -e ".[dev,mysql,s3,oracle,batch,pdf]") 2>&1 | tee "$CORE_LOG"
  CORE_CODE=${PIPESTATUS[0]}
  set -e
  doctor append --root "$ROOT" --title "安装后端依赖" --exit-code "$CORE_CODE" --severity blocker --log-file "$CORE_LOG"
  rm -f "$CORE_LOG"
  if [ "$CORE_CODE" -ne 0 ]; then
    echo "安装后端依赖失败。"
    exit 1
  fi
fi

# 离线包自带 OCR 栈：未安装时补装（已装则跳过）。探测前与 ocr_qr.py 保持一致先加载 libgomp.so.1，避免最小化 Linux 每次误判重装；
# 若已配置 OCR_ENGINE_PREFERENCE=rapidocr/onnx/onnxruntime，则直接校验 rapidocr_onnxruntime 与 onnxruntime。
OCR_READY=0
case "$(printf '%s' "${OCR_ENGINE_PREFERENCE:-paddleocr}" | tr '[:upper:]' '[:lower:]')" in
  rapidocr|onnx|onnxruntime)
    if "$VENV_PY" -c "import rapidocr_onnxruntime, onnxruntime" >/dev/null 2>&1; then
      OCR_READY=1
    fi
    ;;
  *)
    if "$VENV_PY" -c "import ctypes, os, platform, sys
try:
    ctypes.CDLL('libgomp.so.1', mode=ctypes.RTLD_GLOBAL)
except OSError:
    p = os.path.join(sys.argv[1], 'backend', 'vendor', 'syslibs', platform.machine() or 'x86_64', 'libgomp.so.1')
    if os.path.isfile(p):
        ctypes.CDLL(p, mode=ctypes.RTLD_GLOBAL)
import paddle, paddleocr" "$ROOT" >/dev/null 2>&1; then
      OCR_READY=1
    fi
    ;;
esac

if [ "$OCR_READY" = "0" ] && [ -n "$WHEEL_DIR" ] && [ -f "$ROOT/deploy/install-ocr-offline.sh" ]; then
  echo "安装 OCR 离线栈 ..."
  bash "$ROOT/deploy/install-ocr-offline.sh" "$VENV_PY" "$WHEEL_DIR" "$ROOT" \
    || echo "警告：OCR 离线栈不可用，扫描件/混合页 OCR 将降级（结论不会为 verified）。详见上方输出。"
fi

if [ "${NEED_NODE:-1}" = "1" ] && [ "$OFFLINE_MODE" != "1" ]; then
  if [ -f "$ROOT/dist/index.html" ] && [ "$SKIP_BUILD" = "1" ]; then
    echo "使用已构建的 dist/ 静态资源，跳过前端构建。"
  elif [ -f "$ROOT/dist/index.html" ] && ! command -v npm >/dev/null 2>&1; then
    echo "未检测到 npm，使用预构建 dist/ 静态资源。"
  else
    if [ ! -d "$ROOT/node_modules" ]; then
      run_and_record "安装前端依赖" blocker npm ci
    fi
    if [ "$SKIP_BUILD" != "1" ] || [ ! -f "$ROOT/dist/index.html" ]; then
      run_and_record "构建前端" blocker npm run build
    fi
  fi
fi

if [ -z "${DATABASE_URL:-}" ]; then
  export DATABASE_URL="mysql+pymysql://root:root@127.0.0.1:3306/print_platform?charset=utf8mb4"
fi
if [ -z "${STATIC_DIR:-}" ]; then
  export STATIC_DIR="${ROOT}/dist"
fi
export BOOTSTRAP_ADMIN_USERNAME="${BOOTSTRAP_ADMIN_USERNAME:-reviewer}"
export BOOTSTRAP_ADMIN_PASSWORD="${BOOTSTRAP_ADMIN_PASSWORD:-reviewer-local}"

doctor post --root "$ROOT" --python "$VENV_PY" --profile standalone \
  || { echo "依赖导入未通过。请把 .data/diagnostics/latest.txt 带回来。"; exit 1; }

if [ "$CHECK_ONLY" = "1" ]; then
  echo "检测完成，未启动服务。"
  exit 0
fi

echo
echo "准备启动："
echo "  打开 http://${HOST_ADDRESS}:${PORT}"
case "$DATABASE_URL" in
  sqlite*) echo "  数据文件 ${DATABASE_URL}" ;;
  *) echo "  数据库：使用已配置的 DATABASE_URL" ;;
esac
echo "  诊断 .data/diagnostics/latest.txt"
echo "  Ctrl+C 停止"
echo

mkdir -p "$ROOT/.data/diagnostics"
: > "$ROOT/.data/diagnostics/server.log"
(
  exec "$PYTHON_BIN" "$ROOT/deploy/service-port.py" launch "$ROOT" "$HOST_ADDRESS" "$PORT" "$$"
) 9>&- > >(tee -a "$ROOT/.data/diagnostics/server.log" 9>&-) 2>&1 &
SERVER_PID=$!
stop_server() {
  if jobs -pr | grep -qx "$SERVER_PID"; then
    kill -TERM "$SERVER_PID" 2>/dev/null || true
  fi
}
trap stop_server TERM INT
READY_CODE=0
port_control wait "$SERVER_PID" || { READY_CODE=$?; stop_server; }
SERVER_CODE=0
wait "$SERVER_PID" || SERVER_CODE=$?
if [ "$READY_CODE" -ne 0 ] && [ "$SERVER_CODE" -eq 0 ]; then
  SERVER_CODE=$READY_CODE
fi
if [ "$SERVER_CODE" -ne 0 ]; then
  doctor append --root "$ROOT" --title "API 进程退出" --exit-code "$SERVER_CODE" --severity blocker \
    --log-file "$ROOT/.data/diagnostics/server.log" || true
  echo "服务退出。请把 .data/diagnostics/latest.txt 带回来。"
  exit "$SERVER_CODE"
fi

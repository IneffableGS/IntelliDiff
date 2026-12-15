#!/usr/bin/env bash
# 非 root / 无 systemd 环境的 Linux 后台运维脚本（基于 nohup + PID 文件）
# 用法：bash deploy/offline-nohup.sh {start|stop|restart|status|logs}
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd -P)"
cd "$ROOT"

ACTION="${1:-status}"
DIAG_DIR="$ROOT/.data/diagnostics"
PID_FILE="$DIAG_DIR/idiff.pid"
LEGACY_PID_FILE="$DIAG_DIR/civs.pid"
LOG_FILE="$DIAG_DIR/nohup.log"
mkdir -p "$DIAG_DIR"

# 读取 HOST_ADDRESS / PORT 供健康探测
HOST_ADDRESS="${HOST_ADDRESS:-127.0.0.1}"
PORT="${PORT:-8011}"
if [ -f "$ROOT/.env" ]; then
  _port="$(grep -E '^[[:space:]]*(export[[:space:]]+)?PORT=' "$ROOT/.env" | tail -n 1 | sed -E 's/^[^=]*=//; s/[\r"'\'']//g' || true)"
  [ -n "$_port" ] && PORT="$_port"
fi

is_running() {
  local pf
  for pf in "$PID_FILE" "$LEGACY_PID_FILE"; do
    if [ -f "$pf" ]; then
      local pid
      pid="$(cat "$pf" 2>/dev/null || true)"
      if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
        if [ "$pf" = "$LEGACY_PID_FILE" ] && [ ! -f "$PID_FILE" ]; then
          mv -f "$LEGACY_PID_FILE" "$PID_FILE" 2>/dev/null || true
        fi
        return 0
      fi
    fi
  done
  return 1
}

do_start() {
  if is_running; then
    echo "IntelliDiff 已在运行（PID=$(cat "$PID_FILE")）。"
    exit 0
  fi
  echo "正在后台启动 IntelliDiff（端口 ${PORT}，日志 ${LOG_FILE}）..."
  nohup env OFFLINE_MODE=1 SKIP_BUILD=1 bash "$ROOT/start.sh" >> "$LOG_FILE" 2>&1 < /dev/null &
  local pid=$!
  echo "$pid" > "$PID_FILE"
  echo "已拉起后台进程 PID=${pid}，正在等待 /api/v1/health 就绪..."
  for _ in $(seq 1 60); do
    if ! kill -0 "$pid" 2>/dev/null; then
      echo "错误：IntelliDiff 进程已提前退出，请检查 $LOG_FILE 与 $DIAG_DIR/latest.txt" >&2
      rm -f "$PID_FILE"
      exit 1
    fi
    if curl -fsS "http://127.0.0.1:${PORT}/api/v1/health" >/dev/null 2>&1; then
      echo "IntelliDiff 启动成功（PID=${pid}，健康检查通过：http://127.0.0.1:${PORT}/api/v1/health）。"
      exit 0
    fi
    sleep 2
  done
  echo "警告：等待 120 秒后健康检查仍未返回 200，请查看 $LOG_FILE 与 $DIAG_DIR/server.log。" >&2
  exit 1
}

do_stop() {
  if ! is_running && [ -f "$LEGACY_PID_FILE" ]; then
    mv -f "$LEGACY_PID_FILE" "$PID_FILE" 2>/dev/null || true
  fi
  if ! is_running; then
    echo "IntelliDiff 当前未运行。"
    rm -f "$PID_FILE" "$LEGACY_PID_FILE"
    bash "$ROOT/start.sh" --release-port >/dev/null 2>&1 || true
    exit 0
  fi
  local pid
  pid="$(cat "$PID_FILE")"
  echo "正在停止 IntelliDiff（PID=${pid}）..."
  kill -TERM "$pid" 2>/dev/null || true
  for _ in $(seq 1 20); do
    if ! kill -0 "$pid" 2>/dev/null; then
      break
    fi
    sleep 1
  done
  if kill -0 "$pid" 2>/dev/null; then
    echo "进程未在 20 秒内退出，发送 SIGKILL..."
    kill -KILL "$pid" 2>/dev/null || true
  fi
  rm -f "$PID_FILE"
  bash "$ROOT/start.sh" --release-port >/dev/null 2>&1 || true
  echo "IntelliDiff 已停止。"
}

do_status() {
  if is_running; then
    local pid
    pid="$(cat "$PID_FILE")"
    echo "RUNNING (PID=${pid}, PORT=${PORT})"
    curl -fsS "http://127.0.0.1:${PORT}/api/v1/health" 2>/dev/null && echo "" || echo "健康检查暂未响应"
    exit 0
  else
    echo "STOPPED"
    exit 3
  fi
}

do_logs() {
  tail -n 100 -f "$LOG_FILE" "$DIAG_DIR/server.log" 2>/dev/null || tail -n 100 "$LOG_FILE"
}

case "$ACTION" in
  start)   do_start ;;
  stop)    do_stop ;;
  restart) do_stop || true; do_start ;;
  status)  do_status ;;
  logs)    do_logs ;;
  *)
    echo "用法：bash deploy/offline-nohup.sh {start|stop|restart|status|logs}" >&2
    exit 2
    ;;
esac

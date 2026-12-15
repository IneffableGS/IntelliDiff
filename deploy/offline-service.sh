#!/usr/bin/env bash
# Manage the single host-installed civs.service. Run as root.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd -P)"
UNIT=civs.service
ACTION="${1:-}"
case "$ACTION" in
  start|restart|deploy) ;;
  *) echo "用法：bash deploy/offline-service.sh {start|restart|deploy}" >&2; exit 2 ;;
esac
if [ "$EUID" -ne 0 ]; then
  echo "请以 root 操作 $UNIT。" >&2
  exit 1
fi
command -v flock >/dev/null
exec 8>>/run/lock/civs-offline-service.lock
flock -w 180 8 || { echo "已有 IntelliDiff 部署或重启正在执行。" >&2; exit 1; }

if [ "$ACTION" = deploy ]; then
  bash "$ROOT/deploy/offline-install.sh" --prepare-runtime 8>&-
fi

run_start() {
  env -u HOST_ADDRESS -u PORT bash "$ROOT/start.sh" "$@"
}

load_state="$(systemctl show "$UNIT" -p LoadState --value || true)"
case "$load_state" in
  loaded)
    run_start --validate-unit "$UNIT"
    ;;
  not-found)
    if [[ ! "$ROOT" =~ ^/[A-Za-z0-9_./-]+$ ]]; then
      echo "无法为这个路径自动注册 systemd 单元：$ROOT" >&2
      exit 1
    fi
    unit_file="/etc/systemd/system/$UNIT"
    if [ -e "$unit_file" ] || [ -L "$unit_file" ]; then
      echo "保留已有的 $unit_file，请检查 systemd 加载状态。" >&2
      exit 1
    fi
    (set -o noclobber; sed "s|/opt/print-platform|$ROOT|g" "$ROOT/deploy/print-platform.service" > "$unit_file")
    systemctl daemon-reload
    run_start --validate-unit "$UNIT"
    ;;
  *)
    echo "无法读取 $UNIT（LoadState=${load_state:-unknown}）。" >&2
    exit 1
    ;;
esac

run_start --port-probe
if [ "$ACTION" = start ] && systemctl is-active --quiet "$UNIT"; then
  run_start --wait-ready "$UNIT"
  exit
fi

systemctl stop "$UNIT"
run_start --release-port
if [ "$ACTION" = deploy ]; then
  mkdir -p "$ROOT/.data/diagnostics"
  (
    flock -w 15 9 || { echo "旧 IntelliDiff 启动流程仍在运行。" >&2; exit 1; }
    bash "$ROOT/deploy/offline-install.sh" 8>&- 9>&-
  ) 9>>"$ROOT/.data/diagnostics/start.lock"
  run_start --release-port
fi

systemctl enable "$UNIT"
if ! systemctl start "$UNIT" || ! run_start --wait-ready "$UNIT"; then
  echo "IntelliDiff 未就绪，请查看 journalctl -u $UNIT -b -n 80 --no-pager 和 $ROOT/.data/diagnostics/server.log。" >&2
  exit 1
fi

#!/usr/bin/env bash
# IntelliDiff（瑞智核芯 • 智核比对）Linux 离线增量升级回滚脚本（仅回滚运行文件，保留 .env 与 .data，默认部署目录 /idiff）
# 用法：cd /idiff && bash deploy/offline-rollback.sh [STAMP]
set -euo pipefail

TARGET_DIR="$(cd "$(dirname "$0")/.." && pwd -P)"
STAMP="${1:-}"
if [ -z "$STAMP" ] && [ -f "$TARGET_DIR/.upgrade_backups/LATEST_STAMP" ]; then
  STAMP="$(cat "$TARGET_DIR/.upgrade_backups/LATEST_STAMP")"
fi
if [ -z "$STAMP" ]; then
  echo "用法：bash deploy/offline-rollback.sh <备份时间戳 STAMP>" >&2
  exit 2
fi

BACKUP_DIR="$TARGET_DIR/.upgrade_backups/$STAMP"
if [ ! -d "$BACKUP_DIR" ]; then
  echo "错误：未找到备份目录：$BACKUP_DIR" >&2
  exit 1
fi

echo "==> 正在从 $BACKUP_DIR 回滚运行文件（不触碰 .env 与 .data）..."
for item in \
  "backend/app" \
  "backend/alembic" \
  "backend/alembic.ini" \
  "backend/pyproject.toml" \
  "dist" \
  "deploy" \
  "scripts" \
  "docs" \
  "start.sh" \
  ".env.example" \
  "BUILD_MANIFEST.json" \
  "UPGRADE_MANIFEST.json"
do
  if [ -e "$BACKUP_DIR/$item" ]; then
    rm -rf "$TARGET_DIR/$item"
    mkdir -p "$TARGET_DIR/$(dirname "$item")"
    cp -a "$BACKUP_DIR/$item" "$TARGET_DIR/$item"
  elif [ "$item" = "UPGRADE_MANIFEST.json" ]; then
    rm -f "$TARGET_DIR/$item"
  fi
done
chmod +x "$TARGET_DIR/start.sh" "$TARGET_DIR"/deploy/*.sh 2>/dev/null || true

echo "==> 文件回滚完成！"
echo "重要提醒：若升级期间已执行过 MySQL 数据库迁移，请先联系 DBA 核对向后兼容性或使用升级前 mysqldump 备份恢复。"
echo "请重启服务并复验："
echo "  - systemd: cd $TARGET_DIR && bash deploy/offline-service.sh restart"
echo "  - nohup  : cd $TARGET_DIR && bash deploy/offline-nohup.sh restart"
echo "  - verify : cd $TARGET_DIR && ./deploy/offline-verify.sh http://127.0.0.1:8011"

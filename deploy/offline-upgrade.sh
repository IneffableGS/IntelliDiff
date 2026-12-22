#!/usr/bin/env bash
# IntelliDiff（瑞智核芯 • 智核比对）Linux 离线增量升级脚本（安全保留 .env、.data、归档、日志、OCR 模型及密钥，默认部署目录 /idiff）
# 用法：在解压后的增量升级包根目录执行：
#   bash deploy/offline-upgrade.sh /idiff
set -euo pipefail

PKG_ROOT="$(cd "$(dirname "$0")/.." && pwd -P)"
TARGET_DIR="${1:-}"
if [ -z "$TARGET_DIR" ]; then
  echo "用法：bash deploy/offline-upgrade.sh <现有部署根目录，例如 /idiff>" >&2
  exit 2
fi
if [ ! -d "$TARGET_DIR" ]; then
  echo "错误：目标目录不存在：$TARGET_DIR" >&2
  exit 1
fi
TARGET_DIR="$(cd "$TARGET_DIR" && pwd -P)"
if [ "$PKG_ROOT" = "$TARGET_DIR" ]; then
  echo "错误：增量升级包解压目录不能与目标部署目录相同（$TARGET_DIR）！请将升级包解压至独立临时目录（如 /tmp/idiff-upgrade）。" >&2
  exit 2
fi

echo "==> [1/6] 校验增量升级包完整性（SHA256SUMS）"
cd "$PKG_ROOT"
if [ -f "$PKG_ROOT/SHA256SUMS" ]; then
  sha256sum --check --strict --quiet SHA256SUMS
fi
if [ -e "$PKG_ROOT/.env" ] || [ -e "$PKG_ROOT/.data" ]; then
  echo "安全拦截：升级包内不应包含 .env 或 .data，已中止！" >&2
  exit 1
fi

STAMP="$(date +%Y%m%d_%H%M%S)"
BACKUP_DIR="$TARGET_DIR/.upgrade_backups/$STAMP"
echo "==> [2/6] 备份目标目录旧版运行文件至 $BACKUP_DIR（保留 .env / .data / vendor / .venv）"
mkdir -p "$BACKUP_DIR"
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
  "DEPLOY_OFFLINE_LINUX.md" \
  "ARCHITECTURE.md" \
  "BUILD_MANIFEST.json" \
  "UPGRADE_MANIFEST.json" \
  "RELEASE.json"
do
  if [ -e "$TARGET_DIR/$item" ]; then
    mkdir -p "$BACKUP_DIR/$(dirname "$item")"
    cp -a "$TARGET_DIR/$item" "$BACKUP_DIR/$item"
  fi
done
echo "$STAMP" > "$TARGET_DIR/.upgrade_backups/LATEST_STAMP"

echo "==> [3/6] 替换增量运行文件（不触碰 .env / .data / backend/.venv / backend/vendor）"
rm -rf "$TARGET_DIR/backend/app" "$TARGET_DIR/backend/alembic" "$TARGET_DIR/dist"
cp -a "$PKG_ROOT/backend/app" "$TARGET_DIR/backend/app"
cp -a "$PKG_ROOT/backend/alembic" "$TARGET_DIR/backend/alembic"
cp -a "$PKG_ROOT/backend/alembic.ini" "$TARGET_DIR/backend/alembic.ini"
cp -a "$PKG_ROOT/backend/pyproject.toml" "$TARGET_DIR/backend/pyproject.toml"
cp -a "$PKG_ROOT/dist" "$TARGET_DIR/dist"
mkdir -p "$TARGET_DIR/deploy" "$TARGET_DIR/scripts" "$TARGET_DIR/docs"
cp -a "$PKG_ROOT/deploy/." "$TARGET_DIR/deploy/"
cp -a "$PKG_ROOT/scripts/." "$TARGET_DIR/scripts/"
cp -a "$PKG_ROOT/docs/." "$TARGET_DIR/docs/"
cp -a "$PKG_ROOT/start.sh" "$TARGET_DIR/start.sh"
cp -a "$PKG_ROOT/.env.example" "$TARGET_DIR/.env.example"
[ -f "$PKG_ROOT/DEPLOY_OFFLINE_LINUX.md" ] && cp -a "$PKG_ROOT/DEPLOY_OFFLINE_LINUX.md" "$TARGET_DIR/DEPLOY_OFFLINE_LINUX.md"
[ -f "$PKG_ROOT/ARCHITECTURE.md" ] && cp -a "$PKG_ROOT/ARCHITECTURE.md" "$TARGET_DIR/ARCHITECTURE.md"
[ -f "$PKG_ROOT/BUILD_MANIFEST.json" ] && cp -a "$PKG_ROOT/BUILD_MANIFEST.json" "$TARGET_DIR/BUILD_MANIFEST.json"
[ -f "$PKG_ROOT/UPGRADE_MANIFEST.json" ] && cp -a "$PKG_ROOT/UPGRADE_MANIFEST.json" "$TARGET_DIR/UPGRADE_MANIFEST.json"
[ -f "$PKG_ROOT/RELEASE.json" ] && cp -a "$PKG_ROOT/RELEASE.json" "$TARGET_DIR/RELEASE.json"
chmod +x "$TARGET_DIR/start.sh" "$TARGET_DIR"/deploy/*.sh 2>/dev/null || true

echo "==> [4/6] 检查增量 Python 依赖（如有新增 wheel）"
VENV_PY="$TARGET_DIR/backend/.venv/bin/python"
if [ -d "$PKG_ROOT/delta_wheels" ] && compgen -G "$PKG_ROOT/delta_wheels/*.whl" >/dev/null; then
  if [ -x "$VENV_PY" ]; then
    "$VENV_PY" -m pip install --no-index --no-compile --no-build-isolation --find-links "$PKG_ROOT/delta_wheels" --find-links "$TARGET_DIR/backend/vendor/wheels" "$PKG_ROOT"/delta_wheels/*.whl
  else
    echo "警告：未找到 $VENV_PY，请先运行 ./deploy/offline-install.sh"
  fi
else
  echo "    本次增量升级无新增 Python wheel，复用现有 backend/.venv。"
fi

echo "==> [5/6] 只读检查配置与依赖导入"
if [ -x "$VENV_PY" ]; then
  "$VENV_PY" -c "import fastapi, uvicorn, sqlalchemy, pymysql, pydantic_settings, pymupdf, cv2, numpy, scipy, rapidfuzz, httpx, boto3, oracledb, apscheduler, pypdfium2, zxingcpp, pdfplumber, alembic, cryptography, PIL, yaml; print('UPGRADE_IMPORT_CHECK_OK')"
fi

echo "==> [6/6] 增量文件升级完成！"
echo "  备份时间戳（回滚用）：$STAMP"
echo "  备份目录：$BACKUP_DIR"
echo ""
echo "重要提醒："
echo "  1. 本脚本不会修改现有 .env、.data/、日志、OCR 模型或执行任何数据库 DDL。"
echo "  2. 如目标环境使用 MySQL 主库，请先由 DBA 备份并按序执行增量脚本："
echo "     - docs/mysql-migration-v3.sql（20261213_0004 → 20261217_0009：v31_contract_json、ai_invocation_logs、compare_tasks、台账排序索引）"
echo "     - docs/mysql-migration-v2.1-users-org-rbac.sql（20261222_0010：users.org_name、users.is_active 与 4 角色 RBAC）"
echo "     - docs/mysql-migration-v2.2-users-email-report-push.sql（20261222_0011：users.email 必填唯一绑定与 report_push_logs 表）"
echo "     （或由 DBA 审批执行 alembic upgrade head，目标版本 20261222_0011），完成后执行 doctor.py diagnose --check mysql。"
echo "  3. 请按现场方式重启服务："
echo "     - systemd: cd $TARGET_DIR && bash deploy/offline-service.sh restart"
echo "     - nohup  : cd $TARGET_DIR && bash deploy/offline-nohup.sh restart"
echo "  4. 启动后执行验收：cd $TARGET_DIR && ./deploy/offline-verify.sh http://127.0.0.1:8011"
echo "  5. 若验收不通过，执行回滚：cd $TARGET_DIR && bash deploy/offline-rollback.sh $STAMP"

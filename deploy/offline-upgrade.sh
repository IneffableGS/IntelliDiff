#!/usr/bin/env bash
# IntelliDiff（瑞智核芯 • 智核比对）Linux 离线增量升级脚本（安全保留 .env、.data、归档、日志、OCR 模型及密钥，默认部署目录 /idiff）
# 用法：在解压后的增量升级包根目录执行：
#   bash deploy/offline-upgrade.sh /idiff
#   bash deploy/offline-upgrade.sh --target /idiff [--enforce-docai-off]
set -euo pipefail
umask 077

PKG_ROOT="$(cd "$(dirname "$0")/.." && pwd -P)"
TARGET_DIR=""
ENFORCE_DOCAI_OFF=0

while [ "$#" -gt 0 ]; do
  case "$1" in
    --target)
      TARGET_DIR="${2:-}"
      shift 2
      ;;
    --enforce-docai-off)
      ENFORCE_DOCAI_OFF=1
      shift
      ;;
    -h|--help)
      echo "用法：bash deploy/offline-upgrade.sh [--target] <现有部署根目录，例如 /idiff> [--enforce-docai-off]"
      exit 0
      ;;
    *)
      if [ -z "$TARGET_DIR" ]; then
        TARGET_DIR="$1"
      else
        echo "错误：多余参数：$1" >&2
        exit 2
      fi
      shift
      ;;
  esac
done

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
echo "==> [2/6] 备份目标目录旧版运行文件至 $BACKUP_DIR（mode 0700，保留 .env / .data / vendor / .venv）"
mkdir -p -m 0700 "$TARGET_DIR/.upgrade_backups" "$BACKUP_DIR"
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
chmod +x "$TARGET_DIR/start.sh" "$TARGET_DIR"/deploy/*.sh "$TARGET_DIR"/scripts/*.sh 2>/dev/null || true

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

echo "==> [5/6] 只读检查配置、依赖导入与 Document AI 实际关闭安全门禁"
if [ -x "$VENV_PY" ]; then
  "$VENV_PY" -c "import fastapi, uvicorn, sqlalchemy, pymysql, pydantic_settings, pymupdf, cv2, numpy, scipy, rapidfuzz, httpx, boto3, oracledb, apscheduler, pypdfium2, zxingcpp, pdfplumber, alembic, cryptography, PIL, yaml; print('UPGRADE_IMPORT_CHECK_OK')"
fi

AUDIT_PY="$VENV_PY"
[ -x "$AUDIT_PY" ] || AUDIT_PY="$(command -v python3 || true)"
if [ -n "$AUDIT_PY" ] && [ -x "$AUDIT_PY" ]; then
  "$AUDIT_PY" - "$TARGET_DIR" "$ENFORCE_DOCAI_OFF" <<'PY'
import os
import shlex
import subprocess
import sys
from pathlib import Path

target_dir = Path(sys.argv[1])
enforce = sys.argv[2] == "1"
SAFE_KEYS = (
    "DOCUMENT_AI_ENABLED",
    "DOCUMENT_AI_MODE",
    "DOCUMENT_AI_BATCH_ALLOWED",
    "DOCUMENT_AI_VL_ALLOWED_IN_SYNC",
    "DOCUMENT_AI_AUTO_TRIGGER_ON_PDF_COMPLETE",
)

def parse_env_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    try:
        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
            s = raw.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            k = k.strip()
            if k in SAFE_KEYS:
                out[k] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out

def parse_systemd_env(unit: str) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        cp = subprocess.run(
            ["systemctl", "show", unit, "-p", "Environment", "--value"],
            capture_output=True, text=True, timeout=5, check=False,
        )
        if cp.returncode == 0 and cp.stdout.strip():
            for tok in shlex.split(cp.stdout.strip()):
                if "=" in tok:
                    k, v = tok.split("=", 1)
                    if k in SAFE_KEYS:
                        out[k] = v
    except Exception:
        pass
    return out

sources: dict[str, dict[str, str]] = {
    ".env": parse_env_file(target_dir / ".env"),
    "systemd:idiff.service": parse_systemd_env("idiff.service"),
    "systemd:civs.service": parse_systemd_env("civs.service"),
    "shell_env": {k: os.environ[k] for k in SAFE_KEYS if k in os.environ},
}

effective: dict[str, str] = {}
for src_name in (".env", "systemd:civs.service", "systemd:idiff.service", "shell_env"):
    for k, v in sources[src_name].items():
        if v != "":
            effective[k] = v

enabled_val = effective.get("DOCUMENT_AI_ENABLED", "false").strip().lower()
mode_val = effective.get("DOCUMENT_AI_MODE", "off").strip().lower()
batch_val = effective.get("DOCUMENT_AI_BATCH_ALLOWED", "false").strip().lower()
vl_sync_val = effective.get("DOCUMENT_AI_VL_ALLOWED_IN_SYNC", "false").strip().lower()
auto_val = effective.get("DOCUMENT_AI_AUTO_TRIGGER_ON_PDF_COMPLETE", "false").strip().lower()

non_off_reasons = []
if enabled_val in {"1", "true", "yes", "on"}:
    non_off_reasons.append(f"DOCUMENT_AI_ENABLED={enabled_val}")
if mode_val not in {"", "off"}:
    non_off_reasons.append(f"DOCUMENT_AI_MODE={mode_val}")
if batch_val in {"1", "true", "yes", "on"}:
    non_off_reasons.append(f"DOCUMENT_AI_BATCH_ALLOWED={batch_val}")
if vl_sync_val in {"1", "true", "yes", "on"}:
    non_off_reasons.append(f"DOCUMENT_AI_VL_ALLOWED_IN_SYNC={vl_sync_val}")
if auto_val in {"1", "true", "yes", "on"}:
    non_off_reasons.append(f"DOCUMENT_AI_AUTO_TRIGGER_ON_PDF_COMPLETE={auto_val}")

if non_off_reasons:
    print("[WARN][DOCAI-SAFETY-GATE] 检测到目标环境存在非关闭态 Document AI 配置：", ", ".join(non_off_reasons), file=sys.stderr)
    for src_name, vals in sources.items():
        if vals:
            print(f"    source={src_name}: {vals}", file=sys.stderr)
    print("    候选版本未获内网实机验收签字前，必须确认 .env 与 systemd Environment 均保持 DOCUMENT_AI_ENABLED=false 与 DOCUMENT_AI_MODE=off。", file=sys.stderr)
    if enforce:
        print("[FAIL][DOCAI-SAFETY-GATE] 已传入 --enforce-docai-off，拒绝在 Document AI 非关闭态继续。", file=sys.stderr)
        sys.exit(3)
else:
    print("[PASS][DOCAI-SAFETY-GATE] 全配置源（.env / systemd / shell）核验通过：Document AI 实际处于关闭状态（OFF）。")
PY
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
echo "  4. 启动后执行验收（自动含 Document AI 实际关闭门禁校验）：cd $TARGET_DIR && ./deploy/offline-verify.sh http://127.0.0.1:8011"
echo "  5. 若验收不通过，执行回滚并复验：cd $TARGET_DIR && bash deploy/offline-rollback.sh $STAMP"

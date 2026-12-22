#!/usr/bin/env bash
# 无网络 Linux 服务器离线安装脚本
# 用法：解压离线部署包后，在项目根目录执行 ./deploy/offline-install.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
if [ "${1:-}" = "--deploy" ]; then
  exec bash "$ROOT/deploy/offline-service.sh" deploy
fi
export PIP_NO_INDEX=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_CONFIG_FILE=/dev/null

if [ -f "$ROOT/SHA256SUMS" ]; then
  sha256sum --check --strict --quiet SHA256SUMS
fi

echo "==> [1/5] 校验离线包目录结构与核心静态资源"
for req in \
  "dist/index.html" \
  "dist/fonts/fonts.css" \
  "dist/pdfjs/pdf.worker.min.mjs" \
  "dist/tesseract/worker.min.js" \
  "dist/tesseract/lang-data/chi_sim.traineddata.gz" \
  "backend/pyproject.toml" \
  "docs/mysql-schema.sql" \
  "docs/mysql-migration-v2.sql" \
  "docs/mysql-migration-v2.1-users-org-rbac.sql" \
  "docs/mysql-migration-v2.2-users-email-report-push.sql" \
  "docs/mysql-migration-v3.sql" \
  "deploy/rapidocr-requirements-linux.txt" \
  "deploy/offline-upgrade.sh" \
  "deploy/offline-rollback.sh" \
  "deploy/offline-service.sh" \
  "deploy/offline-nohup.sh" \
  "scripts/verify_manual_batch_rerun.py"
do
  if [ ! -e "$ROOT/$req" ]; then
    echo "错误：离线包缺少必需文件 $req"
    exit 1
  fi
done

WHEEL_DIR=""
if compgen -G "$ROOT/backend/vendor/wheels/*.whl" > /dev/null; then
  WHEEL_DIR="$ROOT/backend/vendor/wheels"
elif compgen -G "$ROOT/offline_wheels/*.whl" > /dev/null; then
  WHEEL_DIR="$ROOT/offline_wheels"
else
  echo "错误：未找到离线 wheel 目录（backend/vendor/wheels 或 offline_wheels）"
  exit 1
fi
echo "    离线 wheel 目录: $WHEEL_DIR"

echo "==> [2/5] 准备 Python 3.11 运行时"
PY_TAR="$ROOT/vendor/python-3.11.18-linux-x86_64.tar.gz"
if [ ! -f "$PY_TAR" ] && [ -f "$ROOT/offline_wheels/python-3.11.18-linux-x86_64.tar.gz" ]; then
  PY_TAR="$ROOT/offline_wheels/python-3.11.18-linux-x86_64.tar.gz"
fi

PYTHON_BIN=""
if [ "${USE_SYSTEM_PYTHON:-0}" = "1" ] && command -v python3 >/dev/null 2>&1; then
  PYTHON_BIN="$(command -v python3)"
elif [ -x "$ROOT/vendor/python/bin/python3" ]; then
  PYTHON_BIN="$ROOT/vendor/python/bin/python3"
elif [ -f "$PY_TAR" ]; then
  echo "    正在解压内置 Python 3.11.18 到 $ROOT/vendor/python ..."
  mkdir -p "$ROOT/vendor"
  tar -xzf "$PY_TAR" -C "$ROOT/vendor"
  PYTHON_BIN="$ROOT/vendor/python/bin/python3"
elif command -v python3 >/dev/null 2>&1; then
  PYTHON_BIN="$(command -v python3)"
else
  echo "错误：系统无 python3 且未找到内置 Python 归档 $PY_TAR"
  exit 1
fi

"$PYTHON_BIN" -c "import platform, sys; assert sys.version_info[:2] == (3, 11) and platform.system() == 'Linux' and platform.machine() == 'x86_64'" \
  || { echo "错误：此离线包需要 Linux x86_64 和 Python 3.11"; exit 1; }
"$PYTHON_BIN" -c "
import platform, sys
lib, ver = platform.libc_ver()
if lib == 'glibc' and ver:
    parts = tuple(int(x) for x in ver.split('.')[:2])
    if parts < (2, 27):
        sys.stderr.write(f'错误：当前系统 glibc 为 {ver}，低于离线包最低要求 2.27（scipy 依赖 manylinux_2_27）。请使用 Rocky/RHEL 8+、Kylin V10 SP2+、openEuler 20.03+、Ubuntu 18.04+ 或 Debian 10+。\n')
        sys.exit(1)
"
echo "    使用 Python: $("$PYTHON_BIN" --version 2>&1) ($PYTHON_BIN)"
if [ "${1:-}" = "--prepare-runtime" ]; then
  exit 0
fi

echo "==> [3/5] 创建并初始化离线虚拟环境 backend/.venv"
VENV_PY="$ROOT/backend/.venv/bin/python"
if [ "${REBUILD_VENV:-0}" = "1" ] && [ -d "$ROOT/backend/.venv" ]; then
  rm -rf "$ROOT/backend/.venv"
fi
if [ ! -x "$VENV_PY" ]; then
  (cd "$ROOT/backend" && "$PYTHON_BIN" -m venv .venv)
fi

EXTRAS="mysql,s3,oracle,batch,pdf"
if compgen -G "$WHEEL_DIR/pytest*.whl" > /dev/null; then
  EXTRAS="dev,${EXTRAS}"
fi
# 注意：不使用 pyproject 的 `ocr` extra（会强制拉 opencv-python/contrib，离线包不带），
# OCR 栈由 deploy/install-ocr-offline.sh 按固定清单单独安装。

echo "==> [4/5] 离线安装后端依赖（--no-index --no-build-isolation, extras=${EXTRAS}）"
(
  cd "$ROOT/backend"
  "$VENV_PY" -m pip install --no-index --no-compile --find-links "$WHEEL_DIR" 'setuptools>=68' wheel
  "$VENV_PY" -m pip install --no-index --no-compile --no-build-isolation --find-links "$WHEEL_DIR" -e ".[${EXTRAS}]"
)

echo "    安装 PaddleOCR 离线栈并执行 OCR 冒烟测试 ..."
bash "$ROOT/deploy/install-ocr-offline.sh" "$VENV_PY" "$WHEEL_DIR" "$ROOT" \
  || { echo "错误：PaddleOCR 离线栈安装或冒烟测试失败，PDF 扫描件/混合页比对将无法获得 verified 结论。"; exit 1; }

echo "==> [5/5] 初始化环境配置并执行依赖自检"
if [ ! -f "$ROOT/.env" ] && [ -f "$ROOT/.env.example" ]; then
  cp "$ROOT/.env.example" "$ROOT/.env"
  {
    echo ""
    echo "# 离线 Linux 部署默认选项（由 deploy/offline-install.sh 写入，避免启动时触发在线构建或联网安装）"
    echo "OFFLINE_MODE=1"
    echo "SKIP_BUILD=1"
  } >> "$ROOT/.env"
  echo "    已从 .env.example 生成默认 .env 并写入 OFFLINE_MODE=1 / SKIP_BUILD=1（请按实际数据库/对象存储/Oracle 配置修改）"
fi

if [ -f "$ROOT/.data/ocr_runtime.env" ] && [ -f "$ROOT/.env" ]; then
  while IFS= read -r line; do
    [ -z "$line" ] && continue
    key="${line%%=*}"
    if ! grep -qE "^[[:space:]]*(export[[:space:]]+)?${key}=" "$ROOT/.env"; then
      echo "$line" >> "$ROOT/.env"
      echo "    已自动写入 OCR 适配参数至 .env: $line"
    fi
  done < "$ROOT/.data/ocr_runtime.env"
fi

"$VENV_PY" -c "
import fastapi, uvicorn, sqlalchemy, pymysql, pydantic_settings, pymupdf, cv2, numpy, scipy, rapidfuzz, httpx, boto3, oracledb, apscheduler, pypdfium2, zxingcpp, pdfplumber, alembic, cryptography, PIL, yaml
print('ALL_REQUIRED_PYTHON_MODULES_OK')
"
"$PYTHON_BIN" "$ROOT/scripts/doctor.py" post --root "$ROOT" --python "$VENV_PY" --profile standalone

if [ -n "${ORACLE_INSTANT_CLIENT_ZIP:-}" ]; then
  "$VENV_PY" "$ROOT/deploy/install-oracle-thick.py" "$ORACLE_INSTANT_CLIENT_ZIP"
fi

echo
echo "离线安装完成！后续启动方式："
echo "  1. 编辑 $ROOT/.env（配置 DATABASE_URL 等环境变量；如使用 MySQL 主库，请先由 DBA 确认表结构已达 Alembic 20261222_0011，即 docs/mysql-schema.sql 或 v3 → v2.1 → v2.2 迁移）"
echo "  2. 执行 bash deploy/offline-service.sh start（systemd）或 bash deploy/offline-nohup.sh start（非 root）"
echo "  3. 运行 ./deploy/offline-verify.sh http://127.0.0.1:8011 验证服务与字体/离线资源"

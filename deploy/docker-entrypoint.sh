#!/bin/sh
# 容器启动（Track O1 / M0-DEF-01）：
# 1. 执行只读环境诊断。
# 2. 禁止容器启动期隐式执行 `alembic stamp head` 或自动 DDL `alembic upgrade head`。
# 3. 仅做只读 Alembic 版本核验；若版本落后或未初始化，打印 DBA 离线 SQL 迁移指引并 fail-fast。
set -eu
cd /app
python /app/doctor.py pre --profile api --root /app --host 0.0.0.0 --port "${PORT:-8011}"
python /app/doctor.py post --profile api --root /app --python python

if [ -f /app/alembic.ini ] && [ "${CIVS_SKIP_SCHEMA_CHECK:-0}" != "1" ]; then
  if ! python - <<'PY'
import sys
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from app.core.config import Settings
from app.main import create_engine_from_settings

settings = Settings()
engine = create_engine_from_settings(settings)
try:
    if engine.dialect.name == "sqlite":
        sys.exit(0)
    script = ScriptDirectory.from_config(Config("/app/alembic.ini"))
    expected_heads = set(script.get_heads())
    with engine.connect() as conn:
        tables = set(inspect(conn).get_table_names())
        if "alembic_version" not in tables:
            sys.stderr.write(
                "[CIVS-O1] FAIL-CLOSED: alembic_version table missing on MySQL runtime DB.\n"
                "Please have DBA review and apply offline SQL generated via:\n"
                "  alembic upgrade <from_rev>:<to_rev> --sql\n"
            )
            sys.exit(2)
        rows = conn.execute(text("SELECT version_num FROM alembic_version")).fetchall()
        current = {str(r[0]) for r in rows if r and r[0]}
        if not current or not (current & expected_heads):
            sys.stderr.write(
                f"[CIVS-O1] FAIL-CLOSED: DB revision {sorted(current)} does not match expected head {sorted(expected_heads)}.\n"
                "Automatic DDL migration in container entrypoint is disabled (M0-DEF-01).\n"
                "Generate offline SQL for DBA execution: alembic upgrade <current>:head --sql\n"
            )
            sys.exit(2)
finally:
    engine.dispose()
PY
  then
    python /app/doctor.py append --root /app --title "只读 Schema 版本核验" --exit-code 1 --severity blocker || true
    exit 1
  fi
fi

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8011}" --workers 1

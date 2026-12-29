#!/usr/bin/env python3
"""Standalone Intranet Acceptance CLI for Linux POSIX flock / 0700 Permissions & MySQL Concurrency (IV-06).

Runs safely against an isolated temp state directory and an optional TEST MySQL database
(NEVER connect to production!). Validates:
  1. Linux POSIX `fcntl.flock` multi-process atomic queue admission (5 processes, capacity=2).
  2. Persistent state directory `0700` and state file `0600` permission enforcement on POSIX.
  3. Optional real MySQL concurrent `FOR UPDATE` transactional merge & duplicate-submit idempotency.
"""

from __future__ import annotations

import argparse
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BACKEND_DIR = _REPO_ROOT / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.services.document_ai.state_store import CrossProcessStateStore  # noqa: E402


def verify_posix_flock_and_permissions(work_dir: Path) -> dict[str, Any]:
    state_dir = work_dir / "docai_state"
    state_file = state_dir / "runtime_state.json"
    store = CrossProcessStateStore(state_file)
    snap = store.read_snapshot()

    dir_mode = oct(stat.S_IMODE(os.stat(state_dir).st_mode))
    file_mode = oct(stat.S_IMODE(os.stat(state_file).st_mode))
    perms_ok = (dir_mode == "0o700" and file_mode == "0o600") if os.name == "posix" else True

    child_script = (
        f"import sys; sys.path.insert(0, {str(_BACKEND_DIR)!r}); "
        "from app.services.document_ai.state_store import CrossProcessStateStore; "
        f"s = CrossProcessStateStore({str(state_file)!r}); "
        "ok, code, _, _ = s.atomic_reserve_job_slot(job_entry={'jobId': sys.argv[2], 'taskId': sys.argv[1]}, max_active_jobs=2); "
        "print(f'{ok}|{code}')"
    )
    procs = [
        subprocess.Popen([sys.executable, "-c", child_script, f"IV06-TASK-{i}", f"IV06-JOB-{i}"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for i in range(5)
    ]
    outputs = [p.communicate()[0].strip() for p in procs]
    reserved = sum(1 for o in outputs if o == "True|reserved")
    rejected = sum(1 for o in outputs if o == "False|queue_full")

    return {
        "osName": os.name,
        "isPosixLinux": os.name == "posix",
        "dirMode": dir_mode,
        "fileMode": file_mode,
        "permissionsCompliant": perms_ok,
        "multiprocessReserved": reserved,
        "multiprocessRejectedQueueFull": rejected,
        "passed": bool(perms_ok and reserved == 2 and rejected == 3 and not snap.get("stateIntegrityError")),
    }


def _resolve_pdf_compare_model() -> tuple[Any, Any, str]:
    """Use full repo ORM when present; fall back to schema-identical standalone model in extracted kit."""
    try:
        from app.models.pdf_compare import PdfCompareTaskRow
        from app.models.records import Base

        return Base, PdfCompareTaskRow, "app.models.pdf_compare.PdfCompareTaskRow"
    except ModuleNotFoundError:
        from sqlalchemy import JSON, Column, DateTime, Integer, String, Text
        from sqlalchemy.orm import DeclarativeBase

        class _StandaloneBase(DeclarativeBase):
            pass

        class _StandalonePdfCompareTaskRow(_StandaloneBase):
            __tablename__ = "pdf_compare_tasks"

            id = Column(String(32), primary_key=True)
            created_at = Column(DateTime(timezone=True), nullable=False)
            updated_at = Column(DateTime(timezone=True), nullable=False)
            finished_at = Column(DateTime(timezone=True), nullable=True)
            status = Column(String(32), nullable=False)
            verdict = Column(String(32), nullable=False, default="无法判定")
            old_file_name = Column(String(300), nullable=False, default="")
            new_file_name = Column(String(300), nullable=False, default="")
            old_size = Column(Integer, nullable=False, default=0)
            new_size = Column(Integer, nullable=False, default=0)
            old_sha256 = Column(String(64), nullable=False, default="")
            new_sha256 = Column(String(64), nullable=False, default="")
            old_path = Column(String(1024), nullable=False, default="")
            new_path = Column(String(1024), nullable=False, default="")
            error_message = Column(Text, nullable=False, default="")
            result_json = Column(JSON, nullable=True)
            reviews_json = Column(JSON, nullable=False, default=dict)
            worker_instance_id = Column(String(128), nullable=True)
            lease_expires_at = Column(DateTime(timezone=True), nullable=True)
            heartbeat_at = Column(DateTime(timezone=True), nullable=True)
            fencing_token = Column(Integer, nullable=False, default=0)
            cancel_requested_at = Column(DateTime(timezone=True), nullable=True)
            active_artifact_ref = Column(String(512), nullable=True)

        return _StandaloneBase, _StandalonePdfCompareTaskRow, "standalone_pdf_compare_tasks_model"


def verify_mysql_concurrency(mysql_url: str, work_dir: Path) -> dict[str, Any]:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.services.document_ai.orchestrator import atomic_merge_document_ai_section

    if not mysql_url.lower().startswith("mysql"):
        raise ValueError("必须传入测试 MySQL 连接串（mysql+pymysql://...），禁止使用 SQLite 替代 MySQL 验收")

    base_cls, task_model_cls, model_source = _resolve_pdf_compare_model()
    engine = create_engine(mysql_url, pool_pre_ping=True)
    base_cls.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    task_id = f"PC-IV06-{datetime.now(timezone.utc):%H%M%S}"
    now = datetime.now(timezone.utc)
    try:
        with factory() as s:
            s.add(
                task_model_cls(
                    id=task_id,
                    created_at=now,
                    updated_at=now,
                    status="succeeded",
                    verdict="不一致",
                    result_json={"verdict": "不一致", "verdictCode": "FAIL", "diffs": [], "coreChecks": []},
                )
            )
            s.commit()

        errors: list[str] = []
        lock_path = work_dir / "mysql_merge.lock"

        def _worker(idx: int) -> None:
            try:
                with factory() as sess:
                    atomic_merge_document_ai_section(
                        sess,
                        task_id,
                        lambda prev: {
                            **(prev or {}),
                            "counter": int((prev or {}).get("counter") or 0) + 1,
                            "lastWorker": idx,
                        },
                        model_cls=task_model_cls,
                        lock_file_path=lock_path,
                        commit=True,
                    )
            except Exception as exc:  # noqa: BLE001
                errors.append(f"worker-{idx}: {type(exc).__name__}: {exc}")

        threads = [threading.Thread(target=_worker, args=(i,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30.0)

        with factory() as s:
            row = s.get(task_model_cls, task_id)
            counter = int(((row.result_json or {}).get("documentAi") or {}).get("counter") or 0) if row else 0
            verdict_ok = bool(row and (row.result_json or {}).get("verdict") == "不一致")
            if row is not None:
                s.delete(row)
                s.commit()

        return {
            "taskId": task_id,
            "modelSource": model_source,
            "threads": 6,
            "finalCounter": counter,
            "verdictPreserved": verdict_ok,
            "errors": errors,
            "passed": bool(not errors and counter == 6 and verdict_ok),
        }
    finally:
        engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description="IntelliDiff IV-06 Linux POSIX flock & Test MySQL Concurrency Verifier")
    parser.add_argument("--test-mysql-url", default="", help="Optional TEST MySQL URL (NEVER production!)")
    parser.add_argument("--out", default="", help="Optional JSON report path")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="idiff_iv06_") as tmp_str:
        work_dir = Path(tmp_str)
        posix_res = verify_posix_flock_and_permissions(work_dir)
        mysql_res = (
            verify_mysql_concurrency(args.test_mysql_url, work_dir)
            if args.test_mysql_url.strip()
            else {"status": "DEFERRED", "reason": "未提供 --test-mysql-url 测试库连接串"}
        )

    report = {
        "checkedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "posixLockAndPermissions": posix_res,
        "mysqlConcurrency": mysql_res,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.out:
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    ok = bool(posix_res.get("passed")) and (mysql_res.get("status") == "DEFERRED" or bool(mysql_res.get("passed")))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

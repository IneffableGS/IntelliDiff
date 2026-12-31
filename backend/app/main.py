import logging
import mimetypes
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session as OrmSession, sessionmaker
from sqlalchemy.pool import StaticPool
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1.router import router as v1_router
from app.core.config import Settings
from app.models.audit import AuditLogRow  # noqa: F401 - register tables
from app.models.governance import IgnoreRuleRow  # noqa: F401 - register tables
from app.models.identity import SessionRow, UserRow  # noqa: F401 - register tables
from app.models.batch import (  # noqa: F401 - register tables
    BatchJobItemRow,
    BatchJobRow,
    QingcloudPdfDownloadRow,
)
from app.models.compare import CompareTaskRow  # noqa: F401 - register tables
from app.models.pdf_compare import PdfCompareTaskRow  # noqa: F401 - register tables
from app.models.records import Base, VerificationRecordRow  # noqa: F401 - register tables
from app.models.reliability import (  # noqa: F401 - register tables
    AiInvocationLogRow,
    DistributedLockRow,
    FileCleanupAuditRow,
    LegalHoldRow,
    NotificationOutboxRow,
    ReportPushLogRow,
)
from app.models.roadmap import RoadmapEntryRow  # noqa: F401 - register tables
from app.services.auth import ensure_bootstrap_admin
from app.services.records import ApiError
from app.services.schema_migrate import ensure_schema, validate_deployed_schema

logger = logging.getLogger(__name__)


def _ensure_mysql_database_exists(url: str, timeout: int = 5) -> None:
    """Best-effort auto-create target MySQL database with utf8mb4 if missing."""
    if not url.startswith("mysql"):
        return
    try:
        parsed = make_url(url)
        db_name = (parsed.database or "").strip()
        if not db_name or not db_name.replace("_", "").replace("-", "").isalnum():
            return
        server_url = parsed.set(database="information_schema")
        probe_engine = create_engine(
            server_url,
            connect_args={"connect_timeout": timeout, "charset": "utf8mb4"},
        )
        try:
            with probe_engine.begin() as conn:
                conn.execute(
                    text(
                        f"CREATE DATABASE IF NOT EXISTS `{db_name}` "
                        "DEFAULT CHARACTER SET utf8mb4 DEFAULT COLLATE utf8mb4_unicode_ci"
                    )
                )
        finally:
            probe_engine.dispose()
    except Exception:
        logger.debug("mysql database auto-create skipped", exc_info=True)


def create_engine_from_settings(settings: Settings) -> Engine:
    url = settings.database_url
    if url.startswith("sqlite"):
        db_path = url.split("sqlite+pysqlite:///", 1)[-1]
        memory = db_path == ":memory:" or "mode=memory" in db_path
        if db_path and not memory and not db_path.startswith("file:"):
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        engine_kwargs: dict = {
            "connect_args": {"check_same_thread": False, "timeout": 30},
        }
        if memory:
            # 内存库必须用 StaticPool，否则每个连接都是空库。
            engine_kwargs["poolclass"] = StaticPool
        engine = create_engine(url, **engine_kwargs)

        @event.listens_for(engine, "connect")
        def _sqlite_on_connect(dbapi_connection, _connection_record):  # noqa: ANN001
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=30000")
            if not memory:
                cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

        return engine
    if url.startswith("mysql"):
        return create_engine(
            url,
            pool_pre_ping=True,
            pool_size=max(2, int(settings.database_pool_size)),
            max_overflow=max(2, int(settings.database_max_overflow)),
            pool_recycle=max(60, int(settings.database_pool_recycle_seconds)),
            connect_args={
                "connect_timeout": settings.database_connect_timeout_seconds,
                "read_timeout": settings.database_io_timeout_seconds,
                "write_timeout": settings.database_io_timeout_seconds,
                "charset": "utf8mb4",
            },
        )
    return create_engine(
        url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": settings.database_connect_timeout_seconds},
    )


def _register_static_mimetypes() -> None:
    """Ensure modern static MIME types work on minimal Linux hosts without /etc/mime.types."""
    mimetypes.add_type("application/javascript", ".mjs")
    mimetypes.add_type("application/wasm", ".wasm")
    mimetypes.add_type("font/woff2", ".woff2")
    mimetypes.add_type("font/woff", ".woff")
    mimetypes.add_type("font/ttf", ".ttf")
    mimetypes.add_type("font/otf", ".otf")
    mimetypes.add_type("text/css", ".css")


def _mount_frontend(app: FastAPI, static_dir: Path) -> None:
    _register_static_mimetypes()
    for sub in ("assets", "fonts", "pdfjs", "tesseract"):
        sub_dir = static_dir / sub
        if sub_dir.is_dir():
            app.mount(f"/{sub}", StaticFiles(directory=sub_dir), name=sub)
    index_file = static_dir / "index.html"
    if not index_file.is_file():
        return

    @app.get("/")
    async def spa_index() -> FileResponse:
        return FileResponse(index_file)

    @app.get("/{full_path:path}")
    async def spa_fallback(full_path: str) -> FileResponse:
        if full_path.startswith("api/") or full_path in {"docs", "openapi.json", "redoc"}:
            raise StarletteHTTPException(status_code=404, detail="Not Found")
        candidate = (static_dir / full_path).resolve()
        try:
            candidate.relative_to(static_dir.resolve())
        except ValueError as exc:
            raise StarletteHTTPException(status_code=404, detail="Not Found") from exc
        if candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(index_file)


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved = settings or Settings()
    engine = create_engine_from_settings(resolved)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if engine.dialect.name == "mysql" and not resolved.database_auto_migrate:
            validate_deployed_schema(engine)
        else:
            _ensure_mysql_database_exists(
                resolved.database_url, resolved.database_connect_timeout_seconds
            )
            ensure_schema(engine)
        with OrmSession(engine) as session:
            try:
                from app.services.batch_audit import recover_interrupted_jobs, recover_stale_running_jobs
                from app.services.pdf_compare_store import recover_interrupted_compare_tasks

                if engine.dialect.name == "mysql":
                    # Another API instance may own jobs whose heartbeats are still current.
                    recover_stale_running_jobs(session, resolved.batch_item_stale_minutes)
                    from app.models.pdf_compare import PdfCompareTaskRow
                    from app.services.task_lease import recover_only_expired_tasks

                    recover_only_expired_tasks(session, PdfCompareTaskRow)
                else:
                    recover_interrupted_jobs(session, settings=resolved)
                    recover_interrupted_compare_tasks(session)
                from app.services.compare_platform.service import recover_interrupted_unified_compare_tasks

                if engine.dialect.name == "mysql":
                    recover_interrupted_unified_compare_tasks(
                        session,
                        stale_seconds=max(120, int(resolved.batch_item_stale_minutes or 15) * 60),
                    )
                else:
                    recover_interrupted_unified_compare_tasks(session)
                from app.services.notification_outbox import recover_interrupted_outbox_deliveries

                recover_interrupted_outbox_deliveries(session)
                session.commit()
            except Exception:
                session.rollback()
                logger.warning("batch recovery skipped", exc_info=True)
        with OrmSession(engine) as session:
            try:
                boot_event = ensure_bootstrap_admin(
                    session,
                    username=resolved.bootstrap_admin_username,
                    password=resolved.bootstrap_admin_password,
                    email=resolved.bootstrap_admin_email,
                    org_name=resolved.bootstrap_admin_org_name,
                )
                if boot_event is not None:
                    from app.services.audit_logs import record_audit_log

                    record_audit_log(
                        session,
                        operator="system:bootstrap",
                        action=boot_event["action"],
                        target_type="user",
                        target_id=boot_event["username"],
                        detail={"changes": boot_event["changes"]},
                    )
                session.commit()
            except Exception:
                session.rollback()
                logger.warning("bootstrap admin skipped", exc_info=True)
        with OrmSession(engine) as session:
            try:
                from app.services.roadmap import ensure_seed_roadmap_entries

                ensure_seed_roadmap_entries(session)
                session.commit()
            except Exception:
                session.rollback()
                logger.warning("roadmap seed skipped", exc_info=True)

        def _scheduled_run() -> None:
            from app.services.alert_notify import notify_schedule_trigger_failed
            from app.services.batch_runner import run_batch
            from app.services.s3_client import build_s3_storage

            storage = getattr(_app.state, "s3_storage", None) or build_s3_storage(resolved)
            factory = _app.state.session_factory
            with factory() as session:
                from app.services.task_lease import acquire_scheduler_lock

                locked, _tok = acquire_scheduler_lock(
                    session,
                    "scheduled_batch_run",
                    owner_instance_id=f"api-{os.getpid()}",
                    ttl_seconds=55,
                )
                if not locked:
                    logger.info("scheduled batch skipped: another replica holds scheduler lock")
                    return
                session.commit()
                try:
                    job = run_batch(
                        session, storage, resolved, trigger="SCHEDULE",
                        session_factory=factory, actor="scheduler",
                        idempotency_key=f"schedule:{datetime.now(timezone.utc):%Y%m%d%H%M}",
                        oracle_provider=getattr(_app.state, "oracle_provider", None),
                        pub_email_provider=getattr(_app.state, "pub_email_provider", None),
                    )
                    _app.state.last_job_id = job.id
                except Exception as exc:
                    session.rollback()
                    if isinstance(exc, ApiError) and exc.code == "batch_already_running":
                        logger.info("scheduled batch skipped: %s", exc.message)
                        return
                    if isinstance(exc, ApiError):
                        code, message = exc.code, exc.message
                    elif isinstance(exc, SQLAlchemyError):
                        code, message = "batch_persistence_failed", "数据库暂时无法保存跑批任务"
                    else:
                        code, message = "batch_trigger_failed", "批量任务触发失败，请查阅服务日志"
                    _app.state.last_batch_schedule_failure_code = code
                    logger.error("batch trigger failed trigger=SCHEDULE code=%s exception=%s", code, type(exc).__name__)
                    try:
                        notify_schedule_trigger_failed(session, resolved, f"定时批量执行异常：{message}"[:500])
                    except Exception:
                        logger.warning("schedule failure alert skipped", exc_info=True)
                    raise RuntimeError(f"定时批量执行异常（{code}）") from None
                if job.status in {"FAILED", "INTERRUPTED"}:
                    failure = job.config_json if isinstance(job.config_json, dict) else {}
                    _app.state.last_batch_schedule_failure_code = failure.get("lastFailureCode") or "batch_execution_failed"
                    raise RuntimeError(f"定时跑批 {job.id} 结束于 {job.status}，请查阅任务事件")
                _app.state.last_batch_schedule_failure_code = None

        def _apply_schedule(
            enabled: bool,
            cron: str,
            interval_minutes: int | None = None,
            schedule_time: str | None = None,
        ) -> None:
            from app.services.batch_scheduler import apply_schedule

            _app.state.batch_schedule_enabled = enabled
            try:
                apply_schedule(
                    _app, enabled, cron, resolved.batch_timezone, _scheduled_run,
                    schedule_time=schedule_time, interval_minutes=interval_minutes,
                )
            except Exception as exc:
                _app.state.last_batch_schedule_failure_code = "scheduler_start_failed"
                logger.error("batch scheduler setup failed exception=%s", type(exc).__name__)
                raise ApiError(503, "scheduler_start_failed", "定时设置已保存，但调度器未能启动") from None
            if getattr(_app.state, "last_batch_schedule_failure_code", None) == "scheduler_start_failed":
                _app.state.last_batch_schedule_failure_code = None

        _app.state.apply_workbench_schedule = _apply_schedule

        def _scheduled_cleanup() -> None:
            from sqlalchemy.orm import sessionmaker

            from app.services.audit_logs import record_audit_log
            from app.services.file_cleanup import cleanup_expired_local_files
            from app.services.workbench_settings import ensure_settings

            factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
            with factory() as session:
                from app.services.task_lease import acquire_scheduler_lock

                locked, _tok = acquire_scheduler_lock(
                    session,
                    "scheduled_file_cleanup",
                    owner_instance_id=f"api-{os.getpid()}",
                    ttl_seconds=300,
                )
                if not locked:
                    return
                session.commit()
                stored = ensure_settings(session, resolved)
                days = int(getattr(stored, "file_retention_days", 7) or 0)
                if days <= 0:
                    return
                result = cleanup_expired_local_files(
                    resolved,
                    retention_days=days,
                    session=session,
                    operator="scheduler",
                )
                _app.state.last_cleanup_result = result
                if result["deletedFiles"] > 0 or result["deletedDirs"] > 0:
                    record_audit_log(
                        session,
                        operator="scheduler",
                        action="CLEANUP_FILES",
                        target_type="system_files",
                        target_id=f"{days}d",
                        detail={
                            "retentionDays": days,
                            "deletedFiles": result["deletedFiles"],
                            "deletedDirs": result["deletedDirs"],
                            "freedBytes": result["freedBytes"],
                        },
                    )
                    session.commit()

        def _apply_cleanup_schedule(retention_days: int) -> None:
            from app.services.batch_scheduler import apply_cleanup_schedule

            apply_cleanup_schedule(
                _app,
                int(retention_days),
                resolved.batch_timezone,
                _scheduled_cleanup,
            )

        _app.state.apply_cleanup_schedule = _apply_cleanup_schedule
        _app.state.last_cleanup_result = None
        try:
            from app.services.workbench_settings import ensure_settings, time_to_cron

            with OrmSession(engine) as session:
                stored = ensure_settings(session, resolved)
                session.commit()
                enabled = bool(stored.schedule_enabled)
                sched_time = stored.schedule_time
                cron = time_to_cron(sched_time)
                interval_minutes = int(getattr(stored, "schedule_interval_minutes", 1440) or 1440)
                retention_days = int(getattr(stored, "file_retention_days", 7) or 0)
            _apply_schedule(enabled, cron, interval_minutes, sched_time)
            _apply_cleanup_schedule(retention_days)
        except Exception as exc:
            _app.state.last_batch_schedule_failure_code = "scheduler_start_failed"
            logger.warning("batch scheduler not started exception=%s", type(exc).__name__)

        try:
            from app.services.pdf_compare_store import prewarm_compare_worker_async

            prewarm_compare_worker_async(resolved)
        except Exception:
            logger.debug("compare worker prewarm skipped", exc_info=True)

        try:
            from app.services.document_ai import (
                get_document_ai_dispatcher,
                recover_interrupted_document_ai_jobs,
            )

            with OrmSession(engine) as session:
                recover_interrupted_document_ai_jobs(session)
            get_document_ai_dispatcher().start(
                session_factory=_app.state.session_factory,
                pdf_compare_dir=Path(resolved.pdf_compare_dir),
            )
        except Exception:
            logger.warning("document_ai startup recovery/dispatcher skipped", exc_info=True)

        yield

        try:
            from app.services.batch_scheduler import stop_cleanup_scheduler, stop_scheduler

            stop_cleanup_scheduler(_app)
            stop_scheduler(_app)
        except Exception:
            pass
        try:
            from app.services.document_ai import get_document_ai_dispatcher

            get_document_ai_dispatcher().stop(timeout=5.0)
        except Exception:
            logger.debug("document_ai dispatcher stop skipped", exc_info=True)
        try:
            from app.services.pdf_compare_store import shutdown_compare_workers

            shutdown_compare_workers()
        except Exception:
            pass
        engine.dispose()

    app = FastAPI(
        title="瑞智核芯 • 智核比对（IntelliDiff）API",
        version=resolved.service_version,
        docs_url="/docs",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings = resolved
    app.state.engine = engine
    app.state.batch_schedule_enabled = resolved.batch_schedule_enabled
    # 供 API / 测试通过 app.state.session_factory 获取会话（3cd9a4e 测试与后续路由依赖此属性）
    app.state.session_factory = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    from app.services.rbac_middleware import RbacCsrfMiddleware, should_enforce_rbac_by_default
    from app.services.request_logging import RequestIdMiddleware
    from app.services.upload_guard import StreamingUploadLimitMiddleware

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://127.0.0.1:3000",
            "http://localhost:3000",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(RbacCsrfMiddleware, enforce=should_enforce_rbac_by_default())
    app.add_middleware(StreamingUploadLimitMiddleware)
    app.add_middleware(RequestIdMiddleware)
    app.include_router(v1_router, prefix="/api/v1")

    @app.exception_handler(ApiError)
    async def api_error(_request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                }
            },
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": "http_error",
                    "message": str(exc.detail),
                    "details": [],
                }
            },
        )

    def _classify_db_error(exc: SQLAlchemyError) -> tuple[str, list[dict[str, object]]]:
        orig = getattr(exc, "orig", None)
        args = getattr(orig, "args", ()) if orig is not None else ()
        errno: int | None = args[0] if (isinstance(args, tuple) and args and isinstance(args[0], int)) else None
        raw_text = f"{exc} {orig or ''}".lower()
        detail: dict[str, object] = {"exception": type(exc).__name__}
        if errno is not None:
            detail["errno"] = errno
        if errno == 1038 or "out of sort memory" in raw_text:
            detail["category"] = "mysql_sort_memory"
            return "数据库排序缓冲区不足（MySQL errno 1038），请联系管理员检查索引或调大 sort_buffer_size", [detail]
        if errno == 1406 or "data too long for column" in raw_text:
            detail["category"] = "mysql_column_too_short"
            import re as _re

            col_m = _re.search(r"data too long for column ['`\"]?([a-zA-Z0-9_.]+)['`\"]?", raw_text)
            col_name = col_m.group(1) if col_m else ""
            if col_name:
                detail["column"] = col_name
                return (
                    f"数据库字段长度不足（MySQL errno 1406，字段：{col_name}），"
                    "请 DBA 执行最新迁移脚本（如 docs/mysql-migration-v3.sql 6b 段）扩展列宽",
                    [detail],
                )
            return "数据库字段长度不足（MySQL errno 1406），请 DBA 执行最新迁移脚本（如 docs/mysql-migration-v3.sql 6b 段扩列）", [detail]
        if errno in {1146, 1054} or "unknown column" in raw_text or "doesn't exist" in raw_text or "no such column" in raw_text or "no such table" in raw_text:
            detail["category"] = "schema_mismatch"
            return "数据库表结构与当前版本不一致（缺少表或列），请 DBA 执行离线升级包内的最新 SQL 迁移脚本后重试", [detail]
        if errno in {1205, 1213} or "lock wait timeout" in raw_text or "deadlock" in raw_text or "database is locked" in raw_text:
            detail["category"] = "lock_contention"
            return "数据库并发锁等待超时，请稍后 2–3 秒重试（如频繁出现请检查是否有长事务阻塞）", [detail]
        if errno in {2003, 2006, 2013, 1040, 1045} or "gone away" in raw_text or "lost connection" in raw_text or "can't connect" in raw_text:
            detail["category"] = "connection_lost"
            return "数据库连接暂时中断或不可达，请稍后重试并检查 MySQL 网络与账号状态", [detail]
        detail["category"] = "database_error"
        return "数据库暂不可用，请稍后重试或联系管理员（详见服务端 server.log）", [detail]

    @app.exception_handler(SQLAlchemyError)
    async def database_error(_request: Request, exc: SQLAlchemyError) -> JSONResponse:
        orig = getattr(exc, "orig", None)
        logger.error(
            "database request failed path=%s exception=%s orig=%s",
            _request.url.path,
            type(exc).__name__,
            f"{type(orig).__name__}{getattr(orig, 'args', '')}" if orig is not None else "-",
        )
        message, details = _classify_db_error(exc)
        return await api_error(
            _request, ApiError(503, "database_unavailable", message, details=details)
        )

    @app.exception_handler(Exception)
    async def unhandled_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.error("unhandled error: %s", type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "internal_error",
                    "message": "服务内部错误",
                    "details": [],
                }
            },
        )

    static_dir = Path(resolved.static_dir)
    if static_dir.is_dir() and (static_dir / "index.html").is_file():
        _mount_frontend(app, static_dir)

    return app


app = create_app()

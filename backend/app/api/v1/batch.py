from __future__ import annotations

from datetime import datetime, time, timezone
import json
import logging
from pathlib import Path
import time as time_mod

from fastapi import APIRouter, Body, Depends, Header, Query, Request, Response
from sqlalchemy import func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import get_operator, get_session, require_admin_access
from app.core.config import Settings
from app.models.batch import (
    BatchJobEventRow,
    BatchJobFindingRow,
    BatchJobItemRow,
    BatchJobRow,
    QingcloudPdfDownloadRow,
)
from app.services.audit_logs import record_audit_log
from app.services.batch_audit import (
    add_event,
    build_execution_summary,
    public_status,
    recover_stale_running_jobs,
    stored_statuses,
    summarize_counts_only,
    summarize_job,
    transition_item_status,
    transition_job_status,
)
from app.services.batch_pipeline import _commit_with_retry, _sqlite_write_guard
from app.services.batch_report import build_batch_report
from app.services.batch_runner import resolve_batch_concurrency, resume_batch_job, run_batch
from app.services.oracle_client import (
    OraclePolicyProvider,
    build_oracle_provider,
    oracle_config_gaps,
    oracle_driver_available,
    oracle_target_summary,
)
from app.services.pdf_compare_store import get_task as get_compare_task
from app.services.pdf_downloader import redact_url
from app.services.pub_email_client import (
    PubEmailSendProvider,
    build_pub_email_provider,
    pub_email_config_gaps,
    pub_email_target_summary,
)
from app.services.records import ApiError, get_record
from app.services.s3_client import (
    BotoS3Storage,
    S3Storage,
    build_s3_storage,
    classify_s3_error,
    s3_config_gaps,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/batch")


def _safe_recover_stale_running_jobs(session: Session, stale_minutes: int) -> int:
    """Best-effort stale-job recovery on read endpoints; never turn transient lock contention into 503."""
    try:
        return recover_stale_running_jobs(session, stale_minutes)
    except SQLAlchemyError as exc:
        logger.warning("opportunistic recover_stale_running_jobs skipped due to transient DB error: %s", exc)
        try:
            session.rollback()
        except Exception:  # noqa: BLE001
            pass
        return 0


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_s3_storage(request: Request) -> S3Storage:
    storage = getattr(request.app.state, "s3_storage", None)
    if storage is not None:
        return storage
    return build_s3_storage(request.app.state.settings)


def get_oracle_provider(request: Request) -> OraclePolicyProvider:
    provider = getattr(request.app.state, "oracle_provider", None)
    if provider is not None:
        return provider
    return build_oracle_provider(request.app.state.settings)


def get_pub_email_provider(request: Request) -> PubEmailSendProvider:
    provider = getattr(request.app.state, "pub_email_provider", None)
    if provider is not None:
        return provider
    return build_pub_email_provider(
        request.app.state.settings,
        engine=getattr(request.app.state, "engine", None),
    )


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _item_to_api(item: BatchJobItemRow) -> dict:
    return {
        "id": item.id,
        "jobId": item.job_id,
        "policyNo": item.policy_no,
        "status": item.status,
        "s3Uri": item.s3_uri,
        "xmlKey": item.xml_key,
        "oldPdfKey": item.old_pdf_key,
        "newPdfKey": item.new_pdf_key,
        "mode": item.mode,
        "verificationRecordId": item.verification_record_id,
        "compareTaskId": getattr(item, "compare_task_id", None),
        "errorMessage": item.error_message,
        "createdAt": _iso(item.created_at),
        "updatedAt": _iso(item.updated_at),
        "finishedAt": _iso(item.finished_at),
        "startedAt": _iso(item.started_at),
        "durationMs": item.duration_ms or 0,
        "contractName": getattr(item, "contract_name", "") or "",
        "contractVersion": getattr(item, "contract_version", "") or "",
        "oldPdfName": item.old_pdf_name or "",
        "newPdfName": item.new_pdf_name or "",
        "oldSha256": item.old_sha256 or "",
        "newSha256": item.new_sha256 or "",
        "oldPageCount": getattr(item, "old_page_count", 0) or 0,
        "newPageCount": getattr(item, "new_page_count", 0) or 0,
        "diffCount": item.diff_count or 0,
        "issueCount": item.issue_count or 0,
        "blockerCount": getattr(item, "blocker_count", 0) or 0,
        "majorCount": getattr(item, "major_count", 0) or 0,
        "minorCount": getattr(item, "minor_count", 0) or 0,
        "severity": item.severity or "none",
        "skipReason": item.skip_reason or "",
        "outcome": item.outcome or "",
        "oldSourceKind": getattr(item, "old_source_kind", None) or "LOCAL",
        "newSourceKind": getattr(item, "new_source_kind", None) or "S3",
        "newPdfUrl": redact_url(getattr(item, "new_pdf_url", "") or ""),
        "newPdfLocalPath": getattr(item, "new_pdf_local_path", "") or "",
        "oracleMatchCount": int(getattr(item, "oracle_match_count", 0) or 0),
        "downloadAttempts": int(getattr(item, "download_attempts", 0) or 0),
        "downloadHttpStatus": getattr(item, "download_http_status", None),
        "pairingState": getattr(item, "pairing_state", None) or "PAIRED",
        "repairedByJobId": getattr(item, "repaired_by_job_id", None) or None,
        "qingcloudObjectIdentity": getattr(item, "qingcloud_object_identity", "") or "",
        "qingcloudLocalPath": getattr(item, "qingcloud_local_path", "") or "",
        "qingcloudReused": bool(getattr(item, "qingcloud_reused", 0)),
    }


def _job_to_api(job: BatchJobRow, items: list[BatchJobItemRow] | None = None) -> dict:
    payload = {
        "id": job.id,
        "createdAt": _iso(job.created_at),
        "updatedAt": _iso(job.updated_at),
        "startedAt": _iso(job.started_at),
        "finishedAt": _iso(job.finished_at),
        "trigger": job.trigger,
        "s3Prefix": job.s3_prefix,
        "totalItems": job.total_items,
        "successItems": job.success_items,
        "failedItems": job.failed_items,
        "errorSummary": job.error_summary,
        "name": job.name or job.id,
        "jobType": job.job_type or "CONTRACT_COMPARE",
        "actor": job.actor or "",
        "source": job.source or "",
        "pendingItems": job.pending_items or 0,
        "runningItems": job.running_items or 0,
        "skippedItems": job.skipped_items or 0,
        "interruptedItems": job.interrupted_items or 0,
        "diffCount": job.diff_count or 0,
        "issueCount": job.issue_count or 0,
        "progress": job.progress or 0,
        "durationMs": job.duration_ms or 0,
        "rulesVersion": job.rules_version or "",
        "execVersion": getattr(job, "exec_version", "") or "1.0.0",
        "configJson": job.config_json or {},
        "executionSummary": build_execution_summary(job, items),
        "status": public_status(job.status),
    }
    if items is not None:
        payload["items"] = [_item_to_api(item) for item in items]
    return payload


@router.get("/health")
def batch_health(
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    storage: S3Storage = Depends(get_s3_storage),
    oracle_provider: OraclePolicyProvider = Depends(get_oracle_provider),
    pub_email_provider: PubEmailSendProvider = Depends(get_pub_email_provider),
) -> dict:
    from app.services.batch_scheduler import get_next_scheduled_at
    from app.services.s3_layout import _normalize_prefix
    from app.services.vendor_pdf_loader import check_vendor_pdf_dir
    from app.services.workbench_settings import public_settings

    stored = public_settings(session, settings)
    s3_ok = storage.configured()
    s3_gaps = s3_config_gaps(settings)
    pipeline_mode = (
        str(getattr(settings, "batch_pipeline_mode", "qingcloud_local") or "qingcloud_local")
        .strip()
        .upper()
    )
    pub_email_ok = pub_email_provider.configured()
    pub_email_drv_ok = pub_email_provider.driver_available()
    pub_email_gaps = pub_email_config_gaps(settings) if not pub_email_ok else []
    oracle_ok = oracle_provider.configured()
    oracle_drv_ok = oracle_provider.driver_available()
    oracle_gaps = oracle_config_gaps(settings) if not oracle_ok else []
    vendor_dir_status = check_vendor_pdf_dir(settings.vendor_pdf_dir)
    old_mode = str(stored.get("oldSourceMode") or "LOCAL_DIR").strip().upper()
    old_dir = Path(settings.old_contract_dir)
    old_dir_ok = old_mode != "LOCAL_DIR" or (old_dir.exists() and old_dir.is_dir())
    if pipeline_mode == "QINGCLOUD_LOCAL":
        batch_ready = s3_ok and vendor_dir_status.ok
    elif pipeline_mode == "QINGCLOUD_MYSQL":
        batch_ready = s3_ok and pub_email_ok and pub_email_drv_ok
    elif pipeline_mode == "QINGCLOUD_ORACLE":
        batch_ready = s3_ok and oracle_ok and oracle_drv_ok
    else:
        batch_ready = s3_ok and old_dir_ok
    db_dialect = getattr(getattr(request.app.state, "engine", None), "dialect", None)
    dialect_name = getattr(db_dialect, "name", "mysql")
    exec_mode = str(getattr(settings, "batch_executor_mode", "process") or "process").lower()
    interval_minutes = int(
        stored.get("scheduleIntervalMinutes")
        or getattr(settings, "batch_schedule_interval_minutes", 1440)
        or 1440
    )
    next_scheduled_at = get_next_scheduled_at(
        request.app,
        enabled=bool(stored["scheduleEnabled"]),
        schedule_time=str(stored.get("scheduleTime") or "11:30,16:30"),
        timezone_name=settings.batch_timezone,
        interval_minutes=interval_minutes,
    )
    return {
        "data": {
            "pipelineMode": pipeline_mode,
            "s3Configured": s3_ok,
            "s3MissingFields": s3_gaps,
            "s3EndpointConfigured": bool((settings.s3_endpoint_url or "").strip()),
            "s3BucketConfigured": bool((settings.s3_bucket or "").strip()),
            "s3QingcloudScanRoot": _normalize_prefix(settings.s3_qingcloud_scan_root) or "print-verify/inbound/new-pdf/",
            "s3QingcloudDateLayout": str(getattr(settings, "s3_qingcloud_date_layout", "day") or "day"),
            "batchTimezone": str(getattr(settings, "batch_timezone", "Asia/Shanghai") or "Asia/Shanghai"),
            "s3NewPdfRoot": settings.s3_new_pdf_root,
            "s3OldPdfRoot": settings.resolved_old_s3_root,
            "s3VerifyPrefix": _normalize_prefix(settings.s3_prefix) or "pdf-verify/",
            "s3ConnectTimeoutSeconds": float(
                getattr(settings, "s3_connect_timeout_seconds", 10.0) or 10.0
            ),
            "s3ReadTimeoutSeconds": float(
                getattr(settings, "s3_read_timeout_seconds", 30.0) or 30.0
            ),
            "s3MaxAttempts": int(getattr(settings, "s3_max_attempts", 3) or 3),
            "s3BypassProxy": bool(getattr(settings, "s3_bypass_proxy", False)),
            "pubEmailConfigured": pub_email_ok,
            "pubEmailDriverAvailable": pub_email_drv_ok,
            "pubEmailMissingFields": pub_email_gaps,
            "pubEmailTarget": pub_email_target_summary(settings),
            "oracleConfigured": oracle_ok,
            "oracleDriverAvailable": oracle_drv_ok,
            "oracleMissingFields": oracle_gaps,
            "oracleTarget": oracle_target_summary(settings),
            "vendorPdfDir": settings.vendor_pdf_dir,
            "vendorPdfDirReady": vendor_dir_status.ok,
            "vendorPdfDirError": vendor_dir_status.message,
            "downloadedQingcloudPdfDir": settings.downloaded_qingcloud_pdf_dir,
            "downloadedNewPdfDir": settings.downloaded_new_pdf_dir,
            "batchReady": batch_ready,
            "oldContractDirReady": old_dir_ok,
            "databaseDialect": dialect_name,
            "workerMode": "process_pool" if exec_mode == "process" else "thread_pool",
            "concurrency": resolve_batch_concurrency(settings),
            "configuredConcurrency": int(settings.batch_concurrency),
            "itemTimeoutSeconds": int(settings.batch_item_timeout_seconds),
            "itemTimeoutMaxSeconds": int(getattr(settings, "batch_item_timeout_max_seconds", 900)),
            "maxTasksPerChild": int(getattr(settings, "batch_worker_max_tasks_per_child", 8)),
            "scheduleEnabled": stored["scheduleEnabled"],
            "scheduleTime": stored["scheduleTime"],
            "scheduleIntervalMinutes": interval_minutes,
            "scheduleSummary": stored.get("scheduleSummary") or "",
            "nextScheduledAt": next_scheduled_at,
            "cron": stored["scheduleCron"],
            "scanPrefix": stored["scanPrefix"],
            "oldSourceMode": stored.get("oldSourceMode", "LOCAL_DIR"),
            "oldScanPrefix": stored.get("oldScanPrefix") or settings.resolved_old_s3_root,
            "oldContractDir": settings.old_contract_dir,
            "lastScheduledAt": getattr(request.app.state, "last_scheduled_at", None),
            "lastJobId": getattr(request.app.state, "last_job_id", None),
        }
    }


@router.post("/connections/check", dependencies=[Depends(require_admin_access)])
def batch_check_connections(
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    storage: S3Storage = Depends(get_s3_storage),
    oracle_provider: OraclePolicyProvider = Depends(get_oracle_provider),
    pub_email_provider: PubEmailSendProvider = Depends(get_pub_email_provider),
) -> dict:
    operator = get_operator(request)
    pipeline_mode = (
        str(getattr(settings, "batch_pipeline_mode", "qingcloud_local") or "qingcloud_local")
        .strip()
        .lower()
    )
    probe_root = (
        settings.s3_qingcloud_scan_root
        if pipeline_mode in {"qingcloud_local", "qingcloud_mysql", "qingcloud_oracle"}
        else settings.resolved_old_s3_root
    )
    s3_result: dict
    if isinstance(storage, BotoS3Storage):
        s3_result = storage.test_connection(prefix=probe_root)
    elif not storage.configured():
        s3_result = {
            "ok": False,
            "root": probe_root,
            "latencyMs": 0,
            "errorCode": "S3_NOT_CONFIGURED",
            "error": f"青云对象存储配置缺失：{', '.join(s3_config_gaps(settings))}",
        }
    else:
        started = time_mod.monotonic()
        try:
            storage.list_prefix_keys(probe_root)
            s3_result = {
                "ok": True,
                "root": probe_root,
                "latencyMs": max(0, int((time_mod.monotonic() - started) * 1000)),
                "errorCode": "",
                "error": "",
            }
        except Exception as exc:  # noqa: BLE001
            err_code, diag_msg, _ = classify_s3_error(
                exc,
                endpoint=settings.s3_endpoint_url,
                bucket=settings.s3_bucket,
            )
            s3_result = {
                "ok": False,
                "root": probe_root,
                "latencyMs": max(0, int((time_mod.monotonic() - started) * 1000)),
                "errorCode": err_code,
                "error": diag_msg[:500],
            }

    vendor_dir_result = None
    if pipeline_mode == "qingcloud_local":
        from app.services.vendor_pdf_loader import check_vendor_pdf_dir

        pub_email_result = None
        oracle_result = None
        vst = check_vendor_pdf_dir(settings.vendor_pdf_dir)
        vendor_dir_result = {
            "ok": vst.ok,
            "code": vst.code,
            "directory": vst.directory,
            "error": vst.message,
        }
        ready = bool(s3_result["ok"] and vst.ok)
        audit_detail = {
            "pipelineMode": pipeline_mode,
            "s3Ok": bool(s3_result["ok"]),
            "s3ErrorCode": s3_result.get("errorCode", ""),
            "vendorPdfDirOk": vst.ok,
            "vendorPdfDirCode": vst.code,
        }
    elif pipeline_mode == "qingcloud_mysql":
        pub_email_result = pub_email_provider.test_connection()
        oracle_result = None
        ready = bool(s3_result["ok"] and pub_email_result.get("ok"))
        audit_detail = {
            "pipelineMode": pipeline_mode,
            "s3Ok": bool(s3_result["ok"]),
            "s3ErrorCode": s3_result.get("errorCode", ""),
            "pubEmailOk": bool(pub_email_result.get("ok")),
            "pubEmailTarget": pub_email_result.get("target", ""),
        }
    elif pipeline_mode == "qingcloud_oracle":
        pub_email_result = None
        oracle_result = oracle_provider.test_connection()
        ready = bool(s3_result["ok"] and oracle_result.get("ok"))
        audit_detail = {
            "pipelineMode": pipeline_mode,
            "s3Ok": bool(s3_result["ok"]),
            "s3ErrorCode": s3_result.get("errorCode", ""),
            "oracleOk": bool(oracle_result.get("ok")),
            "oracleTarget": oracle_result.get("target", ""),
        }
    else:
        pub_email_result = None
        oracle_result = None
        ready = bool(s3_result["ok"])
        audit_detail = {
            "pipelineMode": pipeline_mode,
            "s3Ok": bool(s3_result["ok"]),
            "s3ErrorCode": s3_result.get("errorCode", ""),
        }

    record_audit_log(
        session,
        operator=operator,
        action="CHECK_CONNECTIONS",
        target_type="batch_connections",
        target_id=pipeline_mode,
        detail=audit_detail,
    )
    session.commit()
    return {
        "data": {
            "pipelineMode": pipeline_mode.upper(),
            "s3": s3_result,
            "pubEmail": pub_email_result,
            "oracle": oracle_result,
            "vendorPdfDir": vendor_dir_result,
            "ready": ready,
        }
    }


@router.post("/jobs", dependencies=[Depends(require_admin_access)])
@router.post("/run", dependencies=[Depends(require_admin_access)])
def batch_run(
    request: Request,
    body: dict | None = Body(default=None),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    storage: S3Storage = Depends(get_s3_storage),
    oracle_provider: OraclePolicyProvider = Depends(get_oracle_provider),
    pub_email_provider: PubEmailSendProvider = Depends(get_pub_email_provider),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict:
    payload = body or {}
    from app.services.queue_backpressure import BoundedTaskQueueGuard

    batch_guard = getattr(request.app.state, "batch_queue_guard", None)
    if batch_guard is None:
        batch_guard = BoundedTaskQueueGuard(max_in_flight=4)
        request.app.state.batch_queue_guard = batch_guard
    if not batch_guard.try_acquire():
        raise ApiError(429, "queue_backpressure", "批量任务并发队列已达上限，请稍后重试")
    try:
        return _batch_run_admitted(
            request=request,
            payload=payload,
            session=session,
            settings=settings,
            storage=storage,
            oracle_provider=oracle_provider,
            pub_email_provider=pub_email_provider,
            idempotency_key=idempotency_key,
        )
    finally:
        batch_guard.release()


def _batch_run_admitted(
    *,
    request: Request,
    payload: dict,
    session: Session,
    settings: Settings,
    storage: S3Storage,
    oracle_provider: OraclePolicyProvider,
    pub_email_provider: PubEmailSendProvider,
    idempotency_key: str | None,
) -> dict:
    prefix = payload.get("prefix") if isinstance(payload, dict) else None
    if prefix is not None and not isinstance(prefix, str):
        raise ApiError(400, "validation_error", "prefix 必须为字符串")
    business_date = payload.get("businessDate") if isinstance(payload, dict) else None
    start_time = payload.get("startTime") if isinstance(payload, dict) else None
    end_time = payload.get("endTime") if isinstance(payload, dict) else None
    for field_name, raw_val in (
        ("businessDate", business_date),
        ("startTime", start_time),
        ("endTime", end_time),
    ):
        if raw_val is not None and not isinstance(raw_val, str):
            raise ApiError(400, "validation_error", f"{field_name} 必须为字符串")
    policy_nos_raw = payload.get("policyNos") if isinstance(payload, dict) else None
    policy_nos: list[str] | None = None
    if policy_nos_raw is not None:
        if not isinstance(policy_nos_raw, list) or not all(
            isinstance(item, str) for item in policy_nos_raw
        ):
            raise ApiError(400, "validation_error", "policyNos 必须为字符串数组")
        if len(policy_nos_raw) > 500:
            raise ApiError(400, "validation_error", "单次指定保单号数量不能超过 500")
        policy_nos = [item.strip() for item in policy_nos_raw if item.strip()]
    has_manual_time_window = any(
        val is not None and str(val).strip() != ""
        for val in (business_date, start_time, end_time)
    )
    if isinstance(payload, dict) and "force" in payload and payload.get("force") is not None:
        force = bool(payload.get("force"))
    else:
        # 手动跑批（「立即执行跑批」）默认全量强制重跑，不受历史对比记录、状态与去重机制限制；
        # 定时跑批（trigger=SCHEDULE）继续保持增量去重语义。
        force = True
    actor_body = payload.get("actor") if isinstance(payload, dict) and isinstance(payload.get("actor"), str) else ""
    operator = get_operator(request, fallback=actor_body.strip() or "manual")
    if idempotency_key is not None and len(idempotency_key) > 128:
        raise ApiError(400, "validation_error", "Idempotency-Key 过长")
    factory = sessionmaker(
        bind=request.app.state.engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    run_async = bool(payload.get("async", False)) if isinstance(payload, dict) else False
    raw_vmode = payload.get("verificationMode") if isinstance(payload, dict) else None
    if raw_vmode is not None:
        if not isinstance(raw_vmode, str) or raw_vmode.strip().lower() not in {"", "tolerant", "strict"}:
            raise ApiError(400, "validation_error", "verificationMode 必须为 tolerant 或 strict")
    raw_dprof = payload.get("documentProfile") if isinstance(payload, dict) else None
    if raw_dprof is not None:
        if not isinstance(raw_dprof, str):
            raise ApiError(400, "validation_error", "documentProfile 必须为字符串")
        if raw_dprof.strip():
            from app.services.pdf_compare.strict_policy import validate_document_spec_profile

            try:
                raw_dprof = validate_document_spec_profile(raw_dprof).profile_id
            except ValueError as exc:
                raise ApiError(400, "validation_error", str(exc)) from exc
    try:
        job = run_batch(
            session,
            storage,
            settings,
            trigger="MANUAL",
            prefix=prefix,
            session_factory=factory,
            actor=operator,
            idempotency_key=(idempotency_key or "").strip() or None,
            wait_for_completion=not run_async,
            oracle_provider=oracle_provider,
            pub_email_provider=pub_email_provider,
            policy_nos=policy_nos,
            force=force,
            business_date=business_date,
            start_time=start_time,
            end_time=end_time,
            verification_mode=(raw_vmode or "").strip().lower() or None,
            document_profile=(raw_dprof or "").strip() or None,
        )
    except SQLAlchemyError as exc:
        orig = getattr(exc, "orig", None)
        logger.error(
            "run_batch persistence failed exception=%s orig=%s",
            type(exc).__name__,
            f"{type(orig).__name__}{getattr(orig, 'args', '')}" if orig is not None else "-",
        )
        raise ApiError(503, "batch_persistence_failed", "数据库暂时无法保存跑批任务，请稍后重试") from exc
    cfg = job.config_json if isinstance(job.config_json, dict) else {}
    # run_batch() has already persisted the job and (when async) spawned the background worker.
    # Commit the audit log under the SQLite write guard + retry, and never turn a transient
    # post-spawn audit DB error into a false 503 while the batch job is already running.
    try:
        with _sqlite_write_guard(session):
            record_audit_log(
                session,
                operator=operator,
                action="TRIGGER_BATCH",
                target_type="batch_job",
                target_id=job.id,
                detail={
                    "trigger": "MANUAL",
                    "status": public_status(job.status),
                    "totalItems": job.total_items,
                    "prefix": prefix or "",
                    "businessDate": cfg.get("businessDate") or "",
                    "startTime": cfg.get("startTime") or "",
                    "endTime": cfg.get("endTime") or "",
                    "batchTimezone": cfg.get("batchTimezone") or settings.batch_timezone,
                },
            )
            _commit_with_retry(session)
    except SQLAlchemyError as exc:
        logger.warning("post-trigger audit log commit failed for job=%s: %s", job.id, exc)
        try:
            session.rollback()
        except Exception:  # noqa: BLE001
            pass
    request.app.state.last_job_id = job.id
    try:
        items = list(
            session.scalars(
                select(BatchJobItemRow)
                .where(BatchJobItemRow.job_id == job.id)
                .order_by(BatchJobItemRow.policy_no)
            ).all()
        )
    except SQLAlchemyError as exc:
        logger.warning("post-trigger item list query failed for job=%s: %s", job.id, exc)
        items = []
    return {"data": {"job": _job_to_api(job, items)}}


def _clamp_limit(limit: int, max_limit: int = 100) -> int:
    return max(1, min(limit, max_limit))


def _parse_date(
    raw: str | None,
    *,
    end_of_day: bool = False,
    tz_name: str | None = None,
) -> datetime | None:
    if not raw or not raw.strip():
        return None
    try:
        parsed = datetime.strptime(raw.strip(), "%Y-%m-%d").date()
    except ValueError as exc:
        raise ApiError(400, "validation_error", f"日期格式须为 YYYY-MM-DD：{raw}") from exc
    tz = timezone.utc
    if tz_name:
        try:
            from zoneinfo import ZoneInfo

            tz = ZoneInfo(tz_name)
        except Exception:
            tz = timezone.utc
    local_dt = datetime.combine(parsed, time.max if end_of_day else time.min, tzinfo=tz)
    return local_dt.astimezone(timezone.utc)


def _business_date_str(job: BatchJobRow, tz_name: str) -> str:
    cfg = job.config_json if isinstance(job.config_json, dict) else {}
    raw_biz = str(cfg.get("businessDate") or "").strip()
    if len(raw_biz) == 10 and raw_biz[4] == "-" and raw_biz[7] == "-":
        return raw_biz
    dt = job.started_at or job.created_at
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    try:
        from zoneinfo import ZoneInfo

        return dt.astimezone(ZoneInfo(tz_name)).strftime("%Y-%m-%d")
    except Exception:
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%d")


@router.get("/jobs")
def batch_jobs(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    status: str | None = Query(default=None),
    job_type: str | None = Query(default=None, alias="jobType"),
    source: str | None = Query(default=None),
    trigger: str | None = Query(default=None),
    date_from: str | None = Query(default=None, alias="dateFrom"),
    date_to: str | None = Query(default=None, alias="dateTo"),
    q: str | None = Query(default=None),
    sort_by: str = Query(default="createdAt", alias="sortBy"),
    sort_order: str = Query(default="desc", alias="sortOrder"),
    limit: int = Query(default=20),
    offset: int = Query(default=0),
) -> dict:
    _safe_recover_stale_running_jobs(session, settings.batch_item_stale_minutes)
    stmt = select(BatchJobRow)
    aliases = stored_statuses(status)
    if aliases:
        stmt = stmt.where(BatchJobRow.status.in_(aliases))
    if job_type and job_type.strip():
        stmt = stmt.where(BatchJobRow.job_type == job_type.strip())
    if source and source.strip():
        stmt = stmt.where(BatchJobRow.source == source.strip())
    if trigger and trigger.strip():
        stmt = stmt.where(BatchJobRow.trigger == trigger.strip())
    start_dt = _parse_date(date_from, end_of_day=False)
    if start_dt is not None:
        stmt = stmt.where(BatchJobRow.created_at >= start_dt)
    end_dt = _parse_date(date_to, end_of_day=True)
    if end_dt is not None:
        stmt = stmt.where(BatchJobRow.created_at <= end_dt)
    if q and q.strip():
        needle = f"%{q.strip()}%"
        matching_job_ids = select(BatchJobItemRow.job_id).where(BatchJobItemRow.policy_no.like(needle))
        stmt = stmt.where(
            or_(
                BatchJobRow.id.like(needle),
                BatchJobRow.name.like(needle),
                BatchJobRow.actor.like(needle),
                BatchJobRow.s3_prefix.like(needle),
                BatchJobRow.error_summary.like(needle),
                BatchJobRow.id.in_(matching_job_ids),
            )
        )
    sort_col_map = {
        "createdAt": BatchJobRow.created_at,
        "durationMs": BatchJobRow.duration_ms,
        "totalItems": BatchJobRow.total_items,
        "diffCount": BatchJobRow.diff_count,
        "issueCount": BatchJobRow.issue_count,
        "progress": BatchJobRow.progress,
    }
    sort_col = sort_col_map.get(sort_by, BatchJobRow.created_at)
    ordered = sort_col.asc() if sort_order.lower() == "asc" else sort_col.desc()
    total = int(session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    clamped = _clamp_limit(limit)
    safe_offset = max(0, offset)
    # Two-phase ID pagination: keep JSON/TEXT columns (config_json, error_summary)
    # out of MySQL's sort buffer to prevent errno 1038 (Out of sort memory).
    id_stmt = (
        stmt.with_only_columns(BatchJobRow.id)
        .order_by(ordered, BatchJobRow.created_at.desc(), BatchJobRow.id.desc())
        .limit(clamped)
        .offset(safe_offset)
    )
    page_ids = list(session.scalars(id_stmt).all())
    if page_ids:
        fetched = list(session.scalars(select(BatchJobRow).where(BatchJobRow.id.in_(page_ids))).all())
        by_id = {row.id: row for row in fetched}
        rows = [by_id[jid] for jid in page_ids if jid in by_id]
    else:
        rows = []
    return {
        "data": {
            "jobs": [_job_to_api(row) for row in rows],
            "total": total,
            "limit": clamped,
            "offset": safe_offset,
        }
    }


@router.get("/jobs/{job_id}")
def batch_job_detail(job_id: str, session: Session = Depends(get_session)) -> dict:
    job = session.get(BatchJobRow, job_id)
    if job is None:
        raise ApiError(404, "not_found", "未找到批量任务")
    items = list(
        session.scalars(
            select(BatchJobItemRow).where(BatchJobItemRow.job_id == job_id)
        ).all()
    )
    items.sort(key=lambda item: item.policy_no or "")
    return {"data": {"job": _job_to_api(job, items)}}


@router.get("/jobs/{job_id}/report")
def batch_job_report(
    job_id: str,
    download: bool = Query(default=False),
    redacted: bool = Query(default=False),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
):
    job = session.get(BatchJobRow, job_id)
    if job is None:
        raise ApiError(404, "not_found", "未找到批量任务")
    report = build_batch_report(session, job, settings=settings, redacted=redacted)
    if download:
        safe_id = "".join(ch for ch in job.id if ch.isalnum() or ch in {"-", "_"}) or "batch"
        suffix = "-redacted" if redacted else ""
        content = json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8")
        return Response(
            content=content,
            media_type="application/json; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="batch-report-{safe_id}{suffix}.json"'
            },
        )
    return {"data": {"report": report}}


@router.get("/ledger-reports")
def batch_ledger_reports(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    date: str | None = Query(default=None),
    date_from: str | None = Query(default=None, alias="dateFrom"),
    date_to: str | None = Query(default=None, alias="dateTo"),
    status: str | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=30),
    offset: int = Query(default=0),
) -> dict:
    """List per-batch comparison reports for the Acceptance Ledger.

    Each batch job corresponds to exactly one unified comparison report with
    authoritative counts derived from `build_batch_report` (zero double-counting).
    Supports single-date (`date`) and date-range (`dateFrom`/`dateTo`) filtering.
    """
    _safe_recover_stale_running_jobs(session, settings.batch_item_stale_minutes)
    tz_name = str(getattr(settings, "batch_timezone", "Asia/Shanghai") or "Asia/Shanghai")

    effective_from = date.strip() if (date and date.strip()) else (date_from.strip() if date_from else None)
    effective_to = date.strip() if (date and date.strip()) else (date_to.strip() if date_to else None)
    start_dt = _parse_date(effective_from, end_of_day=False, tz_name=tz_name)
    end_dt = _parse_date(effective_to, end_of_day=True, tz_name=tz_name)
    if start_dt is not None and end_dt is not None and start_dt > end_dt:
        raise ApiError(400, "validation_error", "开始日期不能晚于结束日期")

    stmt = select(BatchJobRow)
    aliases = stored_statuses(status)
    if aliases:
        stmt = stmt.where(BatchJobRow.status.in_(aliases))
    if start_dt is not None:
        stmt = stmt.where(BatchJobRow.created_at >= start_dt)
    if end_dt is not None:
        stmt = stmt.where(BatchJobRow.created_at <= end_dt)
    if q and q.strip():
        needle = f"%{q.strip()}%"
        matching_job_ids = select(BatchJobItemRow.job_id).where(BatchJobItemRow.policy_no.like(needle))
        stmt = stmt.where(
            or_(
                BatchJobRow.id.like(needle),
                BatchJobRow.name.like(needle),
                BatchJobRow.actor.like(needle),
                BatchJobRow.s3_prefix.like(needle),
                BatchJobRow.error_summary.like(needle),
                BatchJobRow.id.in_(matching_job_ids),
            )
        )

    total = int(session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    clamped = _clamp_limit(limit, 100)
    safe_offset = max(0, offset)
    id_stmt = (
        stmt.with_only_columns(BatchJobRow.id)
        .order_by(BatchJobRow.created_at.desc(), BatchJobRow.id.desc())
        .limit(clamped)
        .offset(safe_offset)
    )
    page_ids = list(session.scalars(id_stmt).all())
    if page_ids:
        fetched = list(session.scalars(select(BatchJobRow).where(BatchJobRow.id.in_(page_ids))).all())
        by_id = {j.id: j for j in fetched}
        jobs = [by_id[jid] for jid in page_ids if jid in by_id]
    else:
        jobs = []

    entries: list[dict] = []
    agg_policies = 0
    agg_compared = 0
    agg_consistent = 0
    agg_diff = 0
    agg_abnormal = 0

    for job in jobs:
        report = build_batch_report(session, job, settings=settings, core_matrix_only=True)
        summary = report.get("summary") or {}
        total_pol = int(summary.get("totalPolicies") or 0)
        compared_pol = int(summary.get("comparedPolicies") or 0)
        consistent_pol = int(summary.get("consistentPolicies") or summary.get("passPolicies") or 0)
        diff_pol = int(summary.get("inconsistentPolicies") or summary.get("failPolicies") or 0)
        abnormal_pol = int(summary.get("abnormalPolicies") or 0)
        skipped_pol = int(summary.get("skippedPolicies") or 0)
        pending_pol = int(summary.get("pendingPolicies") or 0)
        pass_rate = float(summary.get("passRate") if summary.get("passRate") is not None else (summary.get("consistencyRate") or 0.0))

        agg_policies += total_pol
        agg_compared += compared_pol
        agg_consistent += consistent_pol
        agg_diff += diff_pol
        agg_abnormal += abnormal_pol

        entries.append(
            {
                "jobId": job.id,
                "name": job.name or job.id,
                "status": public_status(job.status),
                "trigger": job.trigger,
                "actor": job.actor or "",
                "businessDate": _business_date_str(job, tz_name),
                "createdAt": _iso(job.created_at),
                "startedAt": _iso(job.started_at),
                "finishedAt": _iso(job.finished_at),
                "durationMs": int(job.duration_ms or 0),
                "errorSummary": job.error_summary or "",
                "summary": {
                    "totalPolicies": total_pol,
                    "comparedPolicies": compared_pol,
                    "consistentPolicies": consistent_pol,
                    "diffPolicies": diff_pol,
                    "abnormalPolicies": abnormal_pol,
                    "reviewRequiredPolicies": int(summary.get("reviewRequiredPolicies") or 0),
                    "incompletePolicies": int(summary.get("incompletePolicies") or 0),
                    "failedPolicies": int(summary.get("failedPolicies") or 0),
                    "interruptedPolicies": int(summary.get("interruptedPolicies") or 0),
                    "skippedPolicies": skipped_pol,
                    "pendingPolicies": pending_pol,
                    "passRate": pass_rate,
                    "totalCoreFieldsChecked": int(summary.get("totalCoreFieldsChecked") or 0),
                    "diffCoreFields": int(summary.get("diffCoreFields") or 0),
                },
                "reportUrl": f"/api/v1/batch/jobs/{job.id}/ledger-report",
                "jsonReportUrl": f"/api/v1/batch/jobs/{job.id}/report",
            }
        )

    agg_pass_rate = round((agg_consistent / agg_compared) * 100.0, 2) if agg_compared > 0 else 0.0
    return {
        "data": {
            "reports": entries,
            "total": total,
            "limit": clamped,
            "offset": safe_offset,
            "overview": {
                "batchCount": len(entries),
                "totalPolicies": agg_policies,
                "comparedPolicies": agg_compared,
                "consistentPolicies": agg_consistent,
                "diffPolicies": agg_diff,
                "abnormalPolicies": agg_abnormal,
                "passRate": agg_pass_rate,
            },
        }
    }


@router.get("/jobs/{job_id}/ledger-report")
def batch_job_ledger_report(
    job_id: str,
    request: Request,
    inline: bool = Query(default=False),
    redacted: bool = Query(default=False),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
):
    from sqlalchemy.orm import defer

    from app.models.records import VerificationRecordRow
    from app.services.records import _resolved_verify_engine
    from app.services.report_export import build_batch_ledger_html

    job = session.get(BatchJobRow, job_id)
    if job is None:
        raise ApiError(404, "not_found", "未找到批量任务")
    report = build_batch_report(
        session,
        job,
        settings=settings,
        core_matrix_only=True,
        redacted=redacted,
    )
    record_ids = sorted(
        {
            str(pol.get("verificationRecordId") or "").strip()
            for pol in (report.get("policies") or [])
            if str(pol.get("verificationRecordId") or "").strip()
        }
    )
    records_by_id: dict[str, dict] = {}
    if record_ids:
        rec_rows = list(
            session.scalars(
                select(VerificationRecordRow)
                .where(VerificationRecordRow.id.in_(record_ids))
                .options(
                    defer(VerificationRecordRow.compare_diffs_snapshot),
                    defer(VerificationRecordRow.v31_contract_json),
                )
            ).all()
        )
        for row in rec_rows:
            records_by_id[row.id] = {
                "id": row.id,
                "reviewer": row.reviewer,
                "verifyEngine": _resolved_verify_engine(row),
                "roundNo": int(getattr(row, "round_no", None) or 1),
                "checksSnapshot": list(row.checks_snapshot or []),
            }
    content = build_batch_ledger_html(
        settings,
        report,
        records_by_id=records_by_id,
        redacted=redacted,
    )
    safe_id = "".join(ch for ch in job.id if ch.isalnum() or ch in {"-", "_"}) or "batch"
    suffix = "_redacted" if redacted else ""
    record_audit_log(
        session,
        operator=get_operator(request),
        action="VIEW_BATCH_LEDGER_REPORT" if inline else "EXPORT_BATCH_LEDGER_REPORT",
        target_type="batch_job",
        target_id=job.id,
        detail={
            "policyCount": len(report.get("policies") or []),
            "format": "html",
            "inline": inline,
            "redacted": redacted,
        },
    )
    disposition = "inline" if inline else "attachment"
    return Response(
        content=content,
        media_type="text/html; charset=utf-8",
        headers={
            "Content-Disposition": f'{disposition}; filename="batch_ledger_report_{safe_id}{suffix}.html"'
        },
    )


@router.get("/jobs/{job_id}/email-attachment-summary")
def batch_job_email_attachment_summary(
    job_id: str,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict:
    from app.services.batch_report import get_batch_email_attachment_summary
    from app.services.workbench_settings import ensure_settings, public_alerts

    job = session.get(BatchJobRow, job_id)
    if job is None:
        raise ApiError(404, "not_found", "未找到批量任务")
    row = ensure_settings(session, settings)
    attach_enabled = bool(public_alerts(row).get("attachSourceJson", False))
    summary = get_batch_email_attachment_summary(
        session,
        job,
        settings=settings,
        attach_enabled=attach_enabled,
        persist=True,
    )
    return {"data": {"summary": summary}}


@router.post("/jobs/{job_id}/email-notifications", dependencies=[Depends(require_admin_access)])
def batch_job_send_email_notification(
    job_id: str,
    request: Request,
    payload: dict | None = None,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict:
    from app.services.alert_notify import send_batch_job_email

    job = session.get(BatchJobRow, job_id)
    if job is None:
        raise ApiError(404, "not_found", "未找到批量任务")
    body = payload if isinstance(payload, dict) else {}
    include_json: bool | None = (
        bool(body["attachSourceJson"]) if "attachSourceJson" in body else None
    )
    operator = get_operator(request)
    result = send_batch_job_email(
        session,
        settings,
        job,
        include_json_attachment=include_json,
        operator=operator,
    )
    session.commit()
    return {"data": result}


@router.get("/jobs/{job_id}/items")
def batch_job_items(
    job_id: str,
    session: Session = Depends(get_session),
    status: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    outcome: str | None = Query(default=None),
    issues_only: bool = Query(default=False, alias="issuesOnly"),
    q: str | None = Query(default=None),
    sort_by: str = Query(default="policyNo", alias="sortBy"),
    sort_order: str = Query(default="asc", alias="sortOrder"),
    limit: int = Query(default=50),
    offset: int = Query(default=0),
) -> dict:
    if session.get(BatchJobRow, job_id) is None:
        raise ApiError(404, "not_found", "未找到批量任务")
    stmt = select(BatchJobItemRow).where(BatchJobItemRow.job_id == job_id)
    if status and status.strip():
        stmt = stmt.where(BatchJobItemRow.status == status.strip())
    if severity and severity.strip():
        stmt = stmt.where(BatchJobItemRow.severity == severity.strip())
    if outcome and outcome.strip():
        stmt = stmt.where(BatchJobItemRow.outcome == outcome.strip())
    if issues_only:
        stmt = stmt.where(
            or_(
                BatchJobItemRow.status.in_(["FAILED", "INTERRUPTED", "SKIPPED", "PENDING", "RUNNING"]),
                BatchJobItemRow.outcome == "FAIL",
                BatchJobItemRow.diff_count > 0,
                BatchJobItemRow.issue_count > 0,
                BatchJobItemRow.pairing_state == "WAITING_PAIR",
            )
        )
    if q and q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                BatchJobItemRow.policy_no.like(needle),
                BatchJobItemRow.contract_name.like(needle),
                BatchJobItemRow.old_pdf_name.like(needle),
                BatchJobItemRow.new_pdf_name.like(needle),
                BatchJobItemRow.error_message.like(needle),
            )
        )
    sort_col_map = {
        "policyNo": BatchJobItemRow.policy_no,
        "diffCount": BatchJobItemRow.diff_count,
        "issueCount": BatchJobItemRow.issue_count,
        "durationMs": BatchJobItemRow.duration_ms,
        "status": BatchJobItemRow.status,
        "severity": BatchJobItemRow.severity,
    }
    sort_col = sort_col_map.get(sort_by, BatchJobItemRow.policy_no)
    ordered = sort_col.desc() if sort_order.lower() == "desc" else sort_col.asc()
    total = int(session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    clamped = _clamp_limit(limit)
    safe_offset = max(0, offset)
    # Two-phase ID pagination: avoid MySQL errno 1038 (Out of sort memory) on TEXT/URL columns.
    id_stmt = (
        stmt.with_only_columns(BatchJobItemRow.id)
        .order_by(ordered, BatchJobItemRow.policy_no, BatchJobItemRow.id)
        .limit(clamped)
        .offset(safe_offset)
    )
    page_ids = list(session.scalars(id_stmt).all())
    if page_ids:
        fetched = list(session.scalars(select(BatchJobItemRow).where(BatchJobItemRow.id.in_(page_ids))).all())
        by_id = {item.id: item for item in fetched}
        rows = [by_id[iid] for iid in page_ids if iid in by_id]
    else:
        rows = []
    return {
        "data": {
            "items": [_item_to_api(item) for item in rows],
            "total": total,
            "limit": clamped,
            "offset": safe_offset,
        }
    }


@router.get("/jobs/{job_id}/findings")
def batch_job_findings(
    job_id: str,
    session: Session = Depends(get_session),
    severity: str | None = Query(default=None),
    diff_type: str | None = Query(default=None, alias="diffType"),
    item_id: str | None = Query(default=None, alias="itemId"),
    policy_no: str | None = Query(default=None, alias="policyNo"),
    needs_review: bool | None = Query(default=None, alias="needsReview"),
    q: str | None = Query(default=None),
    limit: int = Query(default=200),
    offset: int = Query(default=0),
) -> dict:
    if session.get(BatchJobRow, job_id) is None:
        raise ApiError(404, "not_found", "未找到批量任务")
    items = list(
        session.scalars(select(BatchJobItemRow).where(BatchJobItemRow.job_id == job_id)).all()
    )
    item_map = {item.id: item for item in items}

    stmt = select(BatchJobFindingRow).where(BatchJobFindingRow.job_id == job_id)
    if severity and severity.strip():
        stmt = stmt.where(BatchJobFindingRow.severity == severity.strip())
    if diff_type and diff_type.strip():
        stmt = stmt.where(BatchJobFindingRow.diff_type == diff_type.strip())
    if item_id and item_id.strip():
        stmt = stmt.where(BatchJobFindingRow.item_id == item_id.strip())
    if policy_no and policy_no.strip():
        matched_ids = [item.id for item in items if policy_no.strip() in item.policy_no]
        if not matched_ids:
            return {"data": {"findings": [], "total": 0}}
        stmt = stmt.where(BatchJobFindingRow.item_id.in_(matched_ids))
    if needs_review is not None:
        stmt = stmt.where(BatchJobFindingRow.needs_review == (1 if needs_review else 0))
    if q and q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                BatchJobFindingRow.field_label.like(needle),
                BatchJobFindingRow.field_key.like(needle),
                BatchJobFindingRow.section.like(needle),
                BatchJobFindingRow.old_value.like(needle),
                BatchJobFindingRow.new_value.like(needle),
                BatchJobFindingRow.basis.like(needle),
            )
        )
    total = int(session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    clamped = _clamp_limit(limit, 500)
    safe_offset = max(0, offset)
    rows = list(session.scalars(stmt.limit(clamped).offset(safe_offset)).all())
    return {
        "data": {
            "findings": [_finding_to_api(row, item_map.get(row.item_id)) for row in rows],
            "total": total,
        }
    }


@router.get("/jobs/{job_id}/events")
def batch_job_events(
    job_id: str,
    session: Session = Depends(get_session),
    level: str | None = Query(default=None),
    stage: str | None = Query(default=None),
    item_id: str | None = Query(default=None, alias="itemId"),
) -> dict:
    if session.get(BatchJobRow, job_id) is None:
        raise ApiError(404, "not_found", "未找到批量任务")
    stmt = select(BatchJobEventRow).where(BatchJobEventRow.job_id == job_id)
    if level and level.strip():
        stmt = stmt.where(BatchJobEventRow.level == level.strip())
    if stage and stage.strip():
        stmt = stmt.where(BatchJobEventRow.stage == stage.strip())
    if item_id and item_id.strip():
        stmt = stmt.where(BatchJobEventRow.item_id == item_id.strip())
    rows = list(session.scalars(stmt.order_by(BatchJobEventRow.at)).all())
    return {"data": {"events": [_event_to_api(row) for row in rows]}}


@router.get("/items/{item_id}")
def batch_item_detail(item_id: str, session: Session = Depends(get_session)) -> dict:
    item = session.get(BatchJobItemRow, item_id)
    if item is None:
        raise ApiError(404, "not_found", "未找到合同明细")
    job = session.get(BatchJobRow, item.job_id)
    findings = list(
        session.scalars(select(BatchJobFindingRow).where(BatchJobFindingRow.item_id == item_id)).all()
    )
    events = list(
        session.scalars(
            select(BatchJobEventRow)
            .where(BatchJobEventRow.item_id == item_id)
            .order_by(BatchJobEventRow.at)
        ).all()
    )
    verification_record = (
        get_record(session, item.verification_record_id)
        if item.verification_record_id
        else None
    )
    compare_task = (
        get_compare_task(session, item.compare_task_id)
        if getattr(item, "compare_task_id", None)
        else None
    )
    return {
        "data": {
            "item": _item_to_api(item),
            "job": _job_to_api(job) if job is not None else None,
            "findings": [_finding_to_api(row, item) for row in findings],
            "events": [_event_to_api(row) for row in events],
            "verificationRecord": verification_record,
            "compareTask": compare_task,
        }
    }


def _build_batch_item_ai_trace(session: Session, item: BatchJobItemRow) -> dict:
    verification_record = (
        get_record(session, item.verification_record_id)
        if item.verification_record_id
        else None
    )
    compare_task_id = getattr(item, "compare_task_id", None) or (
        (verification_record or {}).get("compareTaskId")
    )
    compare_task = get_compare_task(session, compare_task_id) if compare_task_id else None
    llm_assist = (
        compare_task.get("llmAssist")
        if isinstance(compare_task, dict) and isinstance(compare_task.get("llmAssist"), dict)
        else None
    )
    final_verify = (
        compare_task.get("finalVerify")
        if isinstance(compare_task, dict) and isinstance(compare_task.get("finalVerify"), dict)
        else None
    )
    ai_trace: list[dict] = (
        list(compare_task.get("aiTrace") or [])
        if isinstance(compare_task, dict) and isinstance(compare_task.get("aiTrace"), list)
        else []
    )
    if not ai_trace:
        if llm_assist and isinstance(llm_assist.get("aiCalls"), list):
            ai_trace.extend(c for c in llm_assist["aiCalls"] if isinstance(c, dict))
    if final_verify:
        seen = {trace.get("traceId") for trace in ai_trace}
        for trace in final_verify.get("aiCalls") or [final_verify.get("aiTrace")]:
            if isinstance(trace, dict) and trace.get("traceId") not in seen:
                ai_trace.append(trace)
                seen.add(trace.get("traceId"))
    if final_verify is None and isinstance(verification_record, dict):
        verify_engine = str(verification_record.get("verifyEngine") or "rule_fallback")
        final_verify = {
            "verdict": verification_record.get("verdict") or "",
            "summary": str(verification_record.get("notes") or "").strip(),
            "engine": "ai-audit" if verify_engine == "ai_final" else "rules",
            "verifyEngine": verify_engine,
            "aiUsed": verify_engine == "ai_final",
            "fieldFindings": [],
            "legacySnapshot": True,
        }
    return {
        "itemId": item.id,
        "jobId": item.job_id,
        "policyNo": item.policy_no,
        "compareTaskId": compare_task_id,
        "verificationRecordId": item.verification_record_id,
        "verifyEngine": (
            (final_verify or {}).get("verifyEngine")
            or (verification_record or {}).get("verifyEngine")
            or ""
        ),
        "llmAssist": llm_assist,
        "finalVerify": final_verify,
        "aiTrace": ai_trace,
    }


@router.get("/jobs/{job_id}/items/{item_id}/ai-trace")
def batch_job_item_ai_trace(
    job_id: str,
    item_id: str,
    session: Session = Depends(get_session),
) -> dict:
    item = session.get(BatchJobItemRow, item_id)
    if item is None or item.job_id != job_id:
        raise ApiError(404, "not_found", "未找到该批次下的合同明细")
    return {"data": _build_batch_item_ai_trace(session, item)}


@router.get("/items/{item_id}/ai-trace")
def batch_item_ai_trace(
    item_id: str,
    session: Session = Depends(get_session),
) -> dict:
    item = session.get(BatchJobItemRow, item_id)
    if item is None:
        raise ApiError(404, "not_found", "未找到合同明细")
    return {"data": _build_batch_item_ai_trace(session, item)}


@router.post("/jobs/{job_id}/cancellations", dependencies=[Depends(require_admin_access)])
@router.post("/jobs/{job_id}/cancel", dependencies=[Depends(require_admin_access)])
def batch_cancel(job_id: str, request: Request, session: Session = Depends(get_session)) -> dict:
    operator = get_operator(request)
    job = session.get(BatchJobRow, job_id)
    if job is None:
        raise ApiError(404, "not_found", "未找到批量任务")
    if public_status(job.status) not in {"PENDING", "RUNNING", "CANCELLING"}:
        raise ApiError(409, "invalid_state", "任务已结束，不能取消")
    transition_job_status(job, "CANCELLING")
    now = datetime.now(timezone.utc)
    job.cancel_requested_at = now
    items = list(session.scalars(select(BatchJobItemRow).where(BatchJobItemRow.job_id == job_id)).all())
    for item in items:
        if item.status == "PENDING":
            transition_item_status(item, "SKIPPED")
            item.skip_reason = "CANCELLED"
            item.error_message = "任务已取消，该合同未开始"
            item.finished_at = now
            item.updated_at = now
    running = any(item.status == "RUNNING" for item in items)
    if running:
        summarize_counts_only(job, items)
        job.updated_at = now
        add_event(session, job.id, "finish", "已请求取消，等待正在处理的合同结束", level="warning")
    else:
        summarize_job(job, items)
        add_event(session, job.id, "finish", "任务已取消", level="warning")
    record_audit_log(
        session,
        operator=operator,
        action="CANCEL_BATCH",
        target_type="batch_job",
        target_id=job.id,
        detail={"status": public_status(job.status)},
    )
    session.commit()
    return {"data": {"job": _job_to_api(job, items)}}


@router.get("/downloads")
def batch_downloads(
    session: Session = Depends(get_session),
    policy_no: str | None = Query(default=None, alias="policyNo"),
    status: str | None = Query(default=None),
    scan_date: str | None = Query(default=None, alias="scanDate"),
    limit: int = Query(default=50),
    offset: int = Query(default=0),
) -> dict:
    stmt = select(QingcloudPdfDownloadRow)
    if policy_no and policy_no.strip():
        stmt = stmt.where(QingcloudPdfDownloadRow.policy_no == policy_no.strip())
    if status and status.strip():
        stmt = stmt.where(QingcloudPdfDownloadRow.status == status.strip())
    if scan_date and scan_date.strip():
        stmt = stmt.where(QingcloudPdfDownloadRow.scan_date == scan_date.strip())
    total = int(session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    clamped = _clamp_limit(limit, 500)
    safe_offset = max(0, offset)
    rows = list(
        session.scalars(
            stmt.order_by(QingcloudPdfDownloadRow.created_at.desc())
            .limit(clamped)
            .offset(safe_offset)
        ).all()
    )
    return {
        "data": {
            "downloads": [_download_to_api(row) for row in rows],
            "total": total,
            "limit": clamped,
            "offset": safe_offset,
        }
    }


@router.post("/jobs/{job_id}/runs", dependencies=[Depends(require_admin_access)])
@router.post("/jobs/{job_id}/resume", dependencies=[Depends(require_admin_access)])
def batch_resume(
    job_id: str,
    request: Request,
    body: dict | None = Body(default=None),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    storage: S3Storage = Depends(get_s3_storage),
    oracle_provider: OraclePolicyProvider = Depends(get_oracle_provider),
    pub_email_provider: PubEmailSendProvider = Depends(get_pub_email_provider),
) -> dict:
    operator = get_operator(request)
    payload = body if isinstance(body, dict) else {}
    include_skipped = bool(payload.get("includeSkipped", False))
    run_async = bool(payload.get("async", False))
    factory = sessionmaker(
        bind=request.app.state.engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    job = resume_batch_job(
        session,
        storage,
        settings,
        job_id=job_id,
        session_factory=factory,
        actor=operator,
        include_skipped=include_skipped,
        wait_for_completion=not run_async,
        oracle_provider=oracle_provider,
        pub_email_provider=pub_email_provider,
    )
    record_audit_log(
        session,
        operator=operator,
        action="RESUME_BATCH",
        target_type="batch_job",
        target_id=job.id,
        detail={
            "status": public_status(job.status),
            "successItems": job.success_items,
            "failedItems": job.failed_items,
            "includeSkipped": include_skipped,
        },
    )
    items = list(
        session.scalars(
            select(BatchJobItemRow)
            .where(BatchJobItemRow.job_id == job.id)
            .order_by(BatchJobItemRow.policy_no)
        ).all()
    )
    return {"data": {"job": _job_to_api(job, items)}}


def _download_to_api(row: QingcloudPdfDownloadRow) -> dict:
    return {
        "id": row.id,
        "objectIdentity": row.object_identity,
        "bucket": row.bucket,
        "objectKey": row.object_key,
        "objectKeyHash": row.object_key_hash,
        "etag": row.etag,
        "fileSize": int(row.file_size or 0),
        "lastModified": row.last_modified or "",
        "fileName": row.file_name or "",
        "policyNo": row.policy_no,
        "scanDate": row.scan_date or "",
        "localPath": row.local_path or "",
        "sha256": row.sha256 or "",
        "pageCount": int(row.page_count or 0),
        "status": row.status,
        "firstJobId": row.first_job_id,
        "lastJobId": row.last_job_id,
        "errorMessage": row.error_message or "",
        "createdAt": _iso(row.created_at),
        "updatedAt": _iso(row.updated_at),
        "downloadedAt": _iso(row.downloaded_at),
    }


def _finding_to_api(row: BatchJobFindingRow, item: BatchJobItemRow | None = None) -> dict:
    return {
        "id": row.id,
        "jobId": row.job_id,
        "itemId": row.item_id,
        "policyNo": item.policy_no if item is not None else "",
        "contractName": (getattr(item, "contract_name", "") if item is not None else "") or "",
        "verificationRecordId": row.verification_record_id,
        "compareDiffId": getattr(row, "compare_diff_id", "") or "",
        "fieldKey": row.field_key,
        "fieldLabel": row.field_label,
        "section": row.section,
        "oldValue": row.old_value,
        "newValue": row.new_value,
        "xmlValue": row.xml_value,
        "diffType": row.diff_type,
        "severity": row.severity,
        "oldPage": getattr(row, "old_page", None),
        "newPage": getattr(row, "new_page", None),
        "positionJson": getattr(row, "position_json", None) or {},
        "isRuleException": bool(getattr(row, "is_rule_exception", 0)),
        "needsReview": bool(row.needs_review),
        "basis": row.basis,
        "status": row.status,
    }


def _event_to_api(row: BatchJobEventRow) -> dict:
    return {
        "id": row.id,
        "jobId": row.job_id,
        "itemId": row.item_id,
        "at": _iso(row.at),
        "level": row.level,
        "stage": row.stage,
        "message": row.message,
        "detail": row.detail,
    }

"""Unified Multi-Format Comparison Platform Orchestration Service (Phase 1A).

Coordinates:
- Capability discovery (`get_capabilities`).
- Strict magic-first format detection (`detect_uploaded_files`).
- Task creation (`create_unified_task`) delegating PDF execution to
  `PdfCompareEnginePlugin` + recording lightweight routing metadata in
  `compare_tasks` (`unified_result_json=NULL` for PDF — ZERO dual heavy writes).
- Unified task listing (`list_unified_tasks`) merging `compare_tasks` and
  historical `pdf_compare_tasks` without duplicates.
- Unified detail/evidences/review/cancel delegating to authoritative PDF rows
  while supporting both `CMP-...` unified IDs and legacy `PC-...` task IDs.
"""

from __future__ import annotations

import atexit
from concurrent.futures import ThreadPoolExecutor
import hashlib
from datetime import datetime, timedelta, timezone
import time
from typing import Any
from uuid import uuid4

from sqlalchemy import desc, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.models.compare import CompareTaskRow
from app.models.pdf_compare import PdfCompareTaskRow
from app.services.compare_engines.pdf_engine import PdfCompareEnginePlugin
from app.services.compare_platform.cancellation import (
    TASK_CANCELLATION_REGISTRY,
    TaskCancelledError,
)
from app.services.compare_platform.formats import (
    FormatDetectionError,
    FormatRegistry,
    get_default_format_registry,
)
from app.services.compare_platform.protocol import (
    UNIFIED_PROTOCOL_VERSION,
    ComparisonResult,
    UnifiedCoverageLedger,
    map_pdf_task_to_unified_result,
    map_unified_review_status_to_pdf,
    normalize_verdict,
    overlay_reviews_on_unified_result,
)
from app.services.compare_platform.registry import (
    EngineRegistry,
    EngineRouteError,
    EngineRouter,
    get_default_engine_registry,
)
from app.services.compare_platform.resource_guard import (
    acquire_execution_slot,
    enforce_payload_budget,
    sanitize_filename,
)
from app.services.compare_platform.task_model import (
    build_task_summary,
    is_terminal_status,
    normalize_task_status,
    validate_transition,
)
from app.services.records import ApiError


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.isoformat()


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


_NATIVE_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="unified-compare")
atexit.register(lambda: _NATIVE_EXECUTOR.shutdown(wait=False, cancel_futures=True))


def _execute_native_async_task(
    db_engine: Any,
    task_id: str,
    plugin: Any,
    resource_profile: str,
    *,
    baseline_name: str,
    target_name: str,
    baseline_bytes: bytes,
    target_bytes: bytes,
    validated_options: dict[str, Any],
) -> None:
    """Background worker executing a native multi-format comparison with cooperative cancellation."""
    factory = sessionmaker(bind=db_engine, autoflush=False, autocommit=False)
    token = TASK_CANCELLATION_REGISTRY.register(task_id)
    last_hb_mono = [time.monotonic()]
    worker_claim_id = f"CLM-{uuid4().hex[:12]}"

    def _cross_process_db_cancel_probe() -> bool:
        """Check shared DB for cross-process cancel/fencing signals and emit periodic liveness heartbeats."""
        try:
            with factory() as probe_sess:
                row_pair = probe_sess.execute(
                    select(CompareTaskRow.status, CompareTaskRow.options_json).where(CompareTaskRow.id == task_id)
                ).first()
                if row_pair is None:
                    return False
                row_status, row_opts = row_pair[0], row_pair[1]
                st_low = str(row_status or "").strip().lower()
                if st_low in {"cancelled", "failed", "succeeded"}:
                    return True
                # Fencing check: if another recovery/worker superseded our claim token, abort immediately!
                if isinstance(row_opts, dict):
                    cur_claim = row_opts.get("_workerClaimId")
                    if cur_claim and cur_claim != worker_claim_id:
                        return True
                now_m = time.monotonic()
                if (now_m - last_hb_mono[0]) >= 5.0 and st_low == "running":
                    last_hb_mono[0] = now_m
                    probe_sess.execute(
                        update(CompareTaskRow)
                        .where(CompareTaskRow.id == task_id)
                        .where(CompareTaskRow.status == "running")
                        .values(updated_at=_now_utc())
                    )
                    probe_sess.commit()
        except Exception:
            return False
        return False

    token.set_db_cancel_probe(_cross_process_db_cancel_probe, interval_sec=0.25)
    try:
        if token.is_cancelled():
            _finalize_native_cancelled(factory, task_id)
            return

        # Atomically claim queued -> running with unique fencing token; abort if already cancelled/claimed
        claimed_options = {**dict(validated_options or {}), "_workerClaimId": worker_claim_id}
        with factory() as session:
            now = _now_utc()
            res = session.execute(
                update(CompareTaskRow)
                .where(CompareTaskRow.id == task_id)
                .where(CompareTaskRow.status == "queued")
                .values(status="running", options_json=claimed_options, updated_at=now)
            )
            session.commit()
            if int(res.rowcount or 0) != 1:
                return

        if token.is_cancelled():
            _finalize_native_cancelled(factory, task_id)
            return

        with acquire_execution_slot(resource_profile):
            if token.is_cancelled():
                _finalize_native_cancelled(factory, task_id)
                return
            unified_res = plugin.execute_native(
                baseline_name=baseline_name,
                target_name=target_name,
                baseline_bytes=baseline_bytes,
                target_bytes=target_bytes,
                options=validated_options,
                task_id=task_id,
                cancel_check=token.is_cancelled,
            )

        if token.is_cancelled():
            _finalize_native_cancelled(factory, task_id)
            return

        finished = _now_utc()
        result_dict = unified_res.to_dict()
        # Atomic fencing & terminal-state guard: NEVER overwrite a cancelled, recovered/failed,
        # or superseded row even if this worker paused past the stale-heartbeat threshold!
        with factory() as session:
            row = session.get(CompareTaskRow, task_id)
            if row is None or is_terminal_status(row.status) or token.is_cancelled():
                if row is not None and row.status not in {"succeeded", "failed", "cancelled"}:
                    row.status = "cancelled"
                    row.verdict = "INCOMPLETE"
                    row.unified_result_json = None
                    row.error_message = "任务已由操作人主动停止"
                    row.updated_at = finished
                    row.finished_at = row.finished_at or finished
                    session.commit()
                return
            row_opts = row.options_json if isinstance(row.options_json, dict) else {}
            if row_opts.get("_workerClaimId") != worker_claim_id:
                return
            if row.created_at is not None:
                result_dict["createdAt"] = _iso(row.created_at)
            result_dict["updatedAt"] = _iso(finished)
            result_dict["finishedAt"] = _iso(finished)
            res = session.execute(
                update(CompareTaskRow)
                .where(CompareTaskRow.id == task_id)
                .where(CompareTaskRow.status == "running")
                .values(
                    status=unified_res.status,
                    verdict=unified_res.verdict,
                    unified_result_json=result_dict,
                    error_message=unified_res.errorMessage,
                    updated_at=finished,
                    finished_at=finished,
                )
            )
            session.commit()
            if int(res.rowcount or 0) != 1:
                return
    except TaskCancelledError:
        _finalize_native_cancelled(factory, task_id)
    except Exception as exc:
        if token.is_cancelled():
            _finalize_native_cancelled(factory, task_id)
            return
        finished = _now_utc()
        err_msg = (
            exc.message
            if isinstance(exc, (EngineRouteError, ApiError))
            else f"{type(exc).__name__}: {str(exc)[:360]}"
        )
        with factory() as session:
            row = session.get(CompareTaskRow, task_id)
            if row is None or is_terminal_status(row.status) or token.is_cancelled():
                return
            row_opts = row.options_json if isinstance(row.options_json, dict) else {}
            if row_opts.get("_workerClaimId") != worker_claim_id:
                return
            session.execute(
                update(CompareTaskRow)
                .where(CompareTaskRow.id == task_id)
                .where(CompareTaskRow.status == "running")
                .values(
                    status="failed",
                    verdict="INCOMPLETE",
                    error_message=err_msg[:500],
                    updated_at=finished,
                    finished_at=finished,
                )
            )
            session.commit()
    finally:
        TASK_CANCELLATION_REGISTRY.cleanup(task_id)


def _finalize_native_cancelled(factory: Any, task_id: str) -> None:
    now = _now_utc()
    with factory() as session:
        row = session.get(CompareTaskRow, task_id)
        if row is None:
            return
        if row.status in {"succeeded", "failed"}:
            return
        row.status = "cancelled"
        row.verdict = "INCOMPLETE"
        row.unified_result_json = None
        row.error_message = row.error_message or "任务已由操作人主动停止"
        row.updated_at = now
        row.finished_at = row.finished_at or now
        session.commit()


def recover_interrupted_unified_compare_tasks(
    session: Session,
    *,
    stale_seconds: int | None = None,
) -> int:
    """Mark native compare_tasks left queued/running across process restarts as failed.

    When `stale_seconds` is provided (e.g. multi-replica MySQL deployments), only recover
    tasks whose `updated_at` heartbeat is older than `stale_seconds`, avoiding killing
    live tasks running on sibling API replicas.
    """
    stmt = (
        select(CompareTaskRow)
        .where(CompareTaskRow.source_table == "compare_tasks")
        .where(CompareTaskRow.status.in_(("queued", "running")))
    )
    now = _now_utc()
    if stale_seconds is not None and int(stale_seconds) > 0:
        cutoff = now - timedelta(seconds=int(stale_seconds))
        stmt = stmt.where(CompareTaskRow.updated_at < cutoff)
    rows = list(session.scalars(stmt).all())
    if not rows:
        return 0
    for row in rows:
        row.status = "failed"
        row.verdict = "INCOMPLETE"
        row.error_message = row.error_message or "服务重启时任务尚未完成，已标为中断失败"
        row.updated_at = now
        row.finished_at = row.finished_at or now
    session.commit()
    return len(rows)


class UnifiedCompareService:
    """Platform facade orchestrating format detection, engine routing, and task storage."""

    def __init__(
        self,
        *,
        format_registry: FormatRegistry | None = None,
        engine_registry: EngineRegistry | None = None,
    ) -> None:
        self.format_registry = format_registry or get_default_format_registry()
        self.engine_registry = engine_registry or get_default_engine_registry()
        self.router = EngineRouter(self.engine_registry)

    def get_capabilities(self) -> dict[str, Any]:
        return {
            "protocolVersion": UNIFIED_PROTOCOL_VERSION,
            "activeFormats": self.format_registry.list_active(),
            "plannedFormats": self.format_registry.list_planned(),
            "engines": self.engine_registry.list_capabilities(),
        }

    def detect_files(
        self,
        *,
        baseline_bytes: bytes,
        baseline_name: str | None,
        baseline_mime: str | None,
        target_bytes: bytes | None = None,
        target_name: str | None = None,
        target_mime: str | None = None,
        format_override: str | None = None,
    ) -> dict[str, Any]:
        left = self.format_registry.detect_file(
            baseline_bytes,
            filename=baseline_name,
            content_type=baseline_mime,
            strict=False,
            format_override=format_override,
        )
        right = (
            self.format_registry.detect_file(
                target_bytes,
                filename=target_name,
                content_type=target_mime,
                strict=False,
                format_override=format_override,
            )
            if target_bytes is not None
            else None
        )

        compatible = left.supported and (right is None or (right.supported and left.formatFamily == right.formatFamily))
        matched_engine: dict[str, Any] | None = None
        if compatible:
            candidates = self.engine_registry.list_for_format(left.formatFamily)
            if candidates:
                matched_engine = candidates[0].capability().to_dict()

        return {
            "protocolVersion": UNIFIED_PROTOCOL_VERSION,
            "baseline": left.to_dict(),
            "target": right.to_dict() if right is not None else None,
            "compatible": compatible,
            "matchedEngine": matched_engine,
        }

    def create_task(
        self,
        session: Session,
        *,
        db_engine: Any,
        settings: Any,
        baseline_name: str,
        target_name: str,
        baseline_bytes: bytes,
        target_bytes: bytes,
        baseline_mime: str | None,
        target_mime: str | None,
        operator: str,
        async_mode: bool = False,
        requested_engine_id: str | None = None,
        format_override: str | None = None,
        options: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        from app.services.compare_engines.base_native import NativeCompareEnginePlugin

        safe_baseline_name = sanitize_filename(baseline_name, fallback="baseline")
        safe_target_name = sanitize_filename(target_name, fallback="target")

        try:
            left, _right = self.format_registry.detect_pair(
                baseline_bytes,
                target_bytes,
                baseline_name=safe_baseline_name,
                target_name=safe_target_name,
                baseline_mime=baseline_mime,
                target_mime=target_mime,
                strict=True,
                format_override=format_override,
            )
            routed = self.router.route(
                left.formatFamily,
                requested_engine_id=requested_engine_id,
                options=options,
            )
            enforce_payload_budget(routed.capability.resourceProfile, baseline_bytes, target_bytes)
        except (FormatDetectionError, EngineRouteError) as exc:
            raise ApiError(exc.status_code, exc.code, exc.message) from exc

        plugin = routed.engine
        cap = routed.capability
        validated_options = routed.validatedOptions

        # Native Phase 2-3 engines (`text_v1`, `structured_v1`, `image_v1`, `markdown_v1`, `code_v1`)
        if isinstance(plugin, NativeCompareEnginePlugin):
            unified_id = f"CMP-{uuid4().hex[:12].upper()}"
            now = _now_utc()
            if async_mode and db_engine is not None:
                row = CompareTaskRow(
                    id=unified_id,
                    source_table="compare_tasks",
                    source_task_id=unified_id,
                    format_family=left.formatFamily,
                    engine_id=cap.engineId,
                    engine_version=cap.engineVersion,
                    compare_mode=str(validated_options.get("compareMode") or "standard"),
                    status="queued",
                    verdict="INCOMPLETE",
                    baseline_file_name=safe_baseline_name[:300],
                    target_file_name=safe_target_name[:300],
                    baseline_size=len(baseline_bytes),
                    target_size=len(target_bytes),
                    baseline_sha256=_sha256_hex(baseline_bytes),
                    target_sha256=_sha256_hex(target_bytes),
                    created_by=operator[:200],
                    options_json=validated_options,
                    unified_result_json=None,
                    reviews_json={},
                    error_message="",
                    created_at=now,
                    updated_at=now,
                    finished_at=None,
                )
                try:
                    session.add(row)
                    session.commit()
                except Exception as exc:
                    session.rollback()
                    raise ApiError(500, "compare_task_persist_failed", "统一对比任务落库失败") from exc

                TASK_CANCELLATION_REGISTRY.register(unified_id)
                future = _NATIVE_EXECUTOR.submit(
                    _execute_native_async_task,
                    db_engine,
                    unified_id,
                    plugin,
                    cap.resourceProfile,
                    baseline_name=safe_baseline_name,
                    target_name=safe_target_name,
                    baseline_bytes=baseline_bytes,
                    target_bytes=target_bytes,
                    validated_options=validated_options,
                )
                TASK_CANCELLATION_REGISTRY.attach_future(unified_id, future)
                return self._synthesize_non_terminal_native_result(row)

            token = TASK_CANCELLATION_REGISTRY.register(unified_id)
            try:
                with acquire_execution_slot(cap.resourceProfile):
                    unified_res = plugin.execute_native(
                        baseline_name=safe_baseline_name,
                        target_name=safe_target_name,
                        baseline_bytes=baseline_bytes,
                        target_bytes=target_bytes,
                        options=validated_options,
                        task_id=unified_id,
                        cancel_check=token.is_cancelled,
                    )
            except TaskCancelledError:
                row = CompareTaskRow(
                    id=unified_id,
                    source_table="compare_tasks",
                    source_task_id=unified_id,
                    format_family=left.formatFamily,
                    engine_id=cap.engineId,
                    engine_version=cap.engineVersion,
                    compare_mode=str(validated_options.get("compareMode") or "standard"),
                    status="cancelled",
                    verdict="INCOMPLETE",
                    baseline_file_name=safe_baseline_name[:300],
                    target_file_name=safe_target_name[:300],
                    baseline_size=len(baseline_bytes),
                    target_size=len(target_bytes),
                    baseline_sha256=_sha256_hex(baseline_bytes),
                    target_sha256=_sha256_hex(target_bytes),
                    created_by=operator[:200],
                    options_json=validated_options,
                    unified_result_json=None,
                    reviews_json={},
                    error_message="任务已由操作人主动停止",
                    created_at=now,
                    updated_at=now,
                    finished_at=now,
                )
                session.add(row)
                session.commit()
                return self._synthesize_non_terminal_native_result(row)
            except EngineRouteError as exc:
                raise ApiError(exc.status_code, exc.code, exc.message) from exc
            finally:
                TASK_CANCELLATION_REGISTRY.cleanup(unified_id)
            result_dict = unified_res.to_dict()
            row = CompareTaskRow(
                id=unified_id,
                source_table="compare_tasks",
                source_task_id=unified_id,
                format_family=left.formatFamily,
                engine_id=cap.engineId,
                engine_version=cap.engineVersion,
                compare_mode=str(validated_options.get("compareMode") or "standard"),
                status=unified_res.status,
                verdict=unified_res.verdict,
                baseline_file_name=safe_baseline_name[:300],
                target_file_name=safe_target_name[:300],
                baseline_size=len(baseline_bytes),
                target_size=len(target_bytes),
                baseline_sha256=_sha256_hex(baseline_bytes),
                target_sha256=_sha256_hex(target_bytes),
                created_by=operator[:200],
                options_json=validated_options,
                unified_result_json=result_dict,
                reviews_json={},
                error_message=unified_res.errorMessage,
                created_at=now,
                updated_at=now,
                finished_at=now,
            )
            try:
                session.add(row)
                session.commit()
            except Exception as exc:
                session.rollback()
                raise ApiError(500, "compare_task_persist_failed", "统一对比任务落库失败") from exc
            return result_dict

        if not isinstance(plugin, PdfCompareEnginePlugin):
            raise ApiError(501, "engine_not_implemented", f"引擎 {cap.engineId} 尚未接入运行通道")

        # Delegate heavy execution to authoritative PDF store (ZERO duplicate worker pools)
        if async_mode:
            pdf_task = plugin.execute_async(
                session,
                db_engine,
                settings,
                baseline_name=baseline_name,
                target_name=target_name,
                baseline_bytes=baseline_bytes,
                target_bytes=target_bytes,
                options=validated_options,
                operator=operator,
            )
        else:
            pdf_task = plugin.execute_sync(
                session,
                settings,
                baseline_name=baseline_name,
                target_name=target_name,
                baseline_bytes=baseline_bytes,
                target_bytes=target_bytes,
                options=validated_options,
                operator=operator,
            )

        source_task_id = str(pdf_task.get("id") or "")
        unified_id = f"CMP-{uuid4().hex[:12].upper()}"
        now = _now_utc()
        normalized_status = normalize_task_status(pdf_task.get("status")).value
        enriched = plugin.load_enriched_pdf_task(session, source_task_id, include_full_evidence=False) or pdf_task
        unified_res = plugin.to_unified_result(enriched, unified_task_id=unified_id)

        # Single-source-of-truth: keep unified_result_json=NULL & reviews_json={} for PDF tasks
        row = CompareTaskRow(
            id=unified_id,
            source_table="pdf_compare_tasks",
            source_task_id=source_task_id,
            format_family="pdf",
            engine_id=cap.engineId,
            engine_version=cap.engineVersion,
            compare_mode=str(validated_options.get("compareMode") or "standard"),
            status=normalized_status,
            verdict=unified_res.verdict,
            baseline_file_name=baseline_name[:300],
            target_file_name=target_name[:300],
            baseline_size=len(baseline_bytes),
            target_size=len(target_bytes),
            baseline_sha256=_sha256_hex(baseline_bytes),
            target_sha256=_sha256_hex(target_bytes),
            created_by=operator[:200],
            options_json=validated_options,
            unified_result_json=None,
            reviews_json={},
            error_message=str(enriched.get("errorMessage") or ""),
            created_at=now,
            updated_at=now,
            finished_at=now if normalized_status in {"succeeded", "failed", "cancelled"} else None,
        )
        try:
            session.add(row)
            session.commit()
        except Exception as exc:
            session.rollback()
            # Compensate for async runaway orphan if unified metadata insert fails
            if async_mode and source_task_id:
                try:
                    plugin.cancel_task(session, source_task_id)
                except Exception:
                    session.rollback()
            raise ApiError(
                500,
                "compare_task_persist_failed",
                f"统一对比任务元数据落库失败（底层任务 {source_task_id or 'unknown'}）",
            ) from exc

        return unified_res.to_dict()

    def _resolve_task_ref(self, session: Session, task_id: str) -> tuple[CompareTaskRow | None, str | None]:
        """Resolve either a `CMP-...` unified ID or a legacy `PC-...` PDF task ID."""
        cmp_row = session.get(CompareTaskRow, task_id)
        if cmp_row is not None:
            if cmp_row.source_table == "pdf_compare_tasks" and cmp_row.source_task_id:
                return cmp_row, cmp_row.source_task_id
            return cmp_row, None

        # Fallback: direct lookup by legacy pdf_compare_tasks.id (100% backward-compatible)
        pdf_row = session.get(PdfCompareTaskRow, task_id)
        if pdf_row is not None:
            linked = session.execute(
                select(CompareTaskRow)
                .where(CompareTaskRow.source_table == "pdf_compare_tasks")
                .where(CompareTaskRow.source_task_id == task_id)
            ).scalar_one_or_none()
            return linked, task_id
        return None, None

    def _sync_lightweight_metadata(
        self,
        session: Session,
        cmp_row: CompareTaskRow | None,
        unified_dict: dict[str, Any],
    ) -> None:
        if cmp_row is None:
            return
        new_status = normalize_task_status(unified_dict.get("status") or cmp_row.status).value
        new_verdict = str(unified_dict.get("verdict") or cmp_row.verdict)
        new_err = str(unified_dict.get("errorMessage") or "")
        if not validate_transition(cmp_row.status, new_status):
            return
        if cmp_row.status != new_status or cmp_row.verdict != new_verdict or cmp_row.error_message != new_err:
            try:
                cmp_row.status = new_status
                cmp_row.verdict = new_verdict
                cmp_row.error_message = new_err
                cmp_row.updated_at = _now_utc()
                if new_status in {"succeeded", "failed", "cancelled"} and cmp_row.finished_at is None:
                    cmp_row.finished_at = _now_utc()
                session.commit()
            except Exception:
                session.rollback()

    def list_tasks(
        self,
        session: Session,
        *,
        limit: int = 20,
        format_family: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        safe_limit = max(1, min(100, int(limit)))
        fmt_filter = format_family.strip().lower() if format_family else None
        status_filter = normalize_task_status(status).value if status else None

        cmp_stmt = select(CompareTaskRow)
        if fmt_filter:
            cmp_stmt = cmp_stmt.where(CompareTaskRow.format_family == fmt_filter)
        cmp_rows = list(
            session.execute(
                cmp_stmt.order_by(desc(CompareTaskRow.created_at)).limit(safe_limit * 4)
            ).scalars()
        )

        # Single batched lookup for all linked PDF task metadata (eliminates N+1 queries)
        linked_pdf_ids: set[str] = {
            row.source_task_id
            for row in cmp_rows
            if row.source_table == "pdf_compare_tasks" and row.source_task_id
        }
        pdf_meta_map: dict[str, tuple[Any, Any, Any, Any, Any]] = {}
        if linked_pdf_ids:
            meta_rows = session.execute(
                select(
                    PdfCompareTaskRow.id,
                    PdfCompareTaskRow.status,
                    PdfCompareTaskRow.verdict,
                    PdfCompareTaskRow.updated_at,
                    PdfCompareTaskRow.finished_at,
                    PdfCompareTaskRow.error_message,
                ).where(PdfCompareTaskRow.id.in_(linked_pdf_ids))
            ).all()
            for r in meta_rows:
                pdf_meta_map[str(r[0])] = (r[1], r[2], r[3], r[4], r[5])

        items: list[dict[str, Any]] = []
        for row in cmp_rows:
            row_status = normalize_task_status(row.status).value
            row_verdict, _ = normalize_verdict(row.verdict, task_status=row_status)
            if row.source_table == "pdf_compare_tasks" and row.source_task_id:
                pdf_meta = pdf_meta_map.get(row.source_task_id)
                if pdf_meta is not None:
                    row_status = normalize_task_status(pdf_meta[0]).value
                    row_verdict, _ = normalize_verdict(
                        None,
                        None,
                        pdf_meta[1],
                        task_status=row_status,
                    )
                    updated_at = _iso(pdf_meta[2])
                    finished_at = _iso(pdf_meta[3])
                    err_msg = str(pdf_meta[4] or "")
                else:
                    updated_at = _iso(row.updated_at)
                    finished_at = _iso(row.finished_at)
                    err_msg = row.error_message
            else:
                updated_at = _iso(row.updated_at)
                finished_at = _iso(row.finished_at)
                err_msg = row.error_message

            if status_filter and row_status != status_filter:
                continue

            items.append(
                build_task_summary(
                    task_id=row.id,
                    source_table=row.source_table,
                    source_task_id=row.source_task_id or row.id,
                    format_family=row.format_family,
                    engine_id=row.engine_id,
                    engine_version=row.engine_version,
                    compare_mode=row.compare_mode,
                    status=row_status,
                    verdict=row_verdict,
                    baseline_name=row.baseline_file_name,
                    target_name=row.target_file_name,
                    created_by=row.created_by,
                    created_at=_iso(row.created_at),
                    updated_at=updated_at,
                    finished_at=finished_at,
                    error_message=err_msg,
                )
            )

        # Merge historical / legacy pdf_compare_tasks not yet linked in compare_tasks
        if fmt_filter in {None, "pdf"}:
            pdf_plugin = self.engine_registry.get_by_id("pdf_v31")
            default_pdf_ver = (
                pdf_plugin.capability().engineVersion
                if pdf_plugin is not None
                else "engine-v3.1-recovery-rc1"
            )
            pdf_rows = list(
                session.execute(
                    select(PdfCompareTaskRow).order_by(desc(PdfCompareTaskRow.created_at)).limit(safe_limit * 4)
                ).scalars()
            )
            for p in pdf_rows:
                if p.id in linked_pdf_ids:
                    continue
                p_status = normalize_task_status(p.status).value
                if status_filter and p_status != status_filter:
                    continue
                p_verdict, _ = normalize_verdict(None, None, p.verdict, task_status=p_status)
                items.append(
                    build_task_summary(
                        task_id=p.id,
                        source_table="pdf_compare_tasks",
                        source_task_id=p.id,
                        format_family="pdf",
                        engine_id="pdf_v31",
                        engine_version=default_pdf_ver,
                        compare_mode="standard",
                        status=p_status,
                        verdict=p_verdict,
                        baseline_name=p.old_file_name,
                        target_name=p.new_file_name,
                        created_by="legacy",
                        created_at=_iso(p.created_at),
                        updated_at=_iso(p.updated_at),
                        finished_at=_iso(p.finished_at),
                        error_message=p.error_message,
                    )
                )

        items.sort(key=lambda x: str(x.get("createdAt") or ""), reverse=True)
        return items[:safe_limit]

    def _synthesize_non_terminal_native_result(self, cmp_row: CompareTaskRow) -> dict[str, Any]:
        norm_status = normalize_task_status(cmp_row.status).value
        verdict, verdict_label = normalize_verdict(cmp_row.verdict, task_status=norm_status)
        return ComparisonResult(
            protocolVersion=UNIFIED_PROTOCOL_VERSION,
            taskId=cmp_row.id,
            sourceTable=cmp_row.source_table,
            sourceTaskId=cmp_row.source_task_id or cmp_row.id,
            formatFamily=cmp_row.format_family,
            engineId=cmp_row.engine_id,
            engineVersion=cmp_row.engine_version or "unknown",
            status=norm_status,
            verdict=verdict,
            verdictLabel=verdict_label,
            statement=cmp_row.error_message or ("任务已取消" if norm_status == "cancelled" else "任务尚未完成"),
            baselineArtifact={"name": cmp_row.baseline_file_name, "size": cmp_row.baseline_size, "sha256": cmp_row.baseline_sha256},
            targetArtifact={"name": cmp_row.target_file_name, "size": cmp_row.target_size, "sha256": cmp_row.target_sha256},
            summary={"totalDifferences": 0, "severityCounts": {"critical": 0, "high": 0, "medium": 0, "low": 0, "info": 0}, "categoryCounts": {}, "coverageCompleteness": "incomplete"},
            coverage=UnifiedCoverageLedger(completeness="incomplete", isComplete=False),
            differences=[],
            reviews=dict(cmp_row.reviews_json or {}),
            createdAt=_iso(cmp_row.created_at),
            updatedAt=_iso(cmp_row.updated_at),
            finishedAt=_iso(cmp_row.finished_at),
            errorMessage=cmp_row.error_message or "",
        ).to_dict()

    def get_task(
        self,
        session: Session,
        task_id: str,
        *,
        include_full_evidence: bool = False,
        storage_base_dir: Any = None,
    ) -> dict[str, Any]:
        cmp_row, pdf_source_id = self._resolve_task_ref(session, task_id)
        if cmp_row is None and pdf_source_id is None:
            raise ApiError(404, "not_found", "未找到对比任务")

        if pdf_source_id is not None:
            plugin = self.engine_registry.get_by_id("pdf_v31")
            if not isinstance(plugin, PdfCompareEnginePlugin):
                plugin = PdfCompareEnginePlugin()
            enriched = plugin.load_enriched_pdf_task(
                session,
                pdf_source_id,
                include_full_evidence=include_full_evidence,
                storage_base_dir=storage_base_dir,
            )
            if enriched is None:
                raise ApiError(404, "not_found", "未找到底层 PDF 对比任务")
            unified = map_pdf_task_to_unified_result(
                enriched,
                unified_task_id=cmp_row.id if cmp_row is not None else pdf_source_id,
                review_overrides=cmp_row.reviews_json if cmp_row is not None else None,
            ).to_dict()
            self._sync_lightweight_metadata(session, cmp_row, unified)
            return unified

        assert cmp_row is not None
        if isinstance(cmp_row.unified_result_json, dict):
            return overlay_reviews_on_unified_result(cmp_row.unified_result_json, cmp_row.reviews_json)
        return self._synthesize_non_terminal_native_result(cmp_row)

    def list_evidences(
        self,
        session: Session,
        task_id: str,
        *,
        offset: int = 0,
        limit: int = 100,
        diff_id: str | None = None,
    ) -> dict[str, Any]:
        cmp_row, pdf_source_id = self._resolve_task_ref(session, task_id)
        if cmp_row is None and pdf_source_id is None:
            raise ApiError(404, "not_found", "未找到对比任务")

        if pdf_source_id is not None:
            from app.services.evidence_store import paginate_evidence_items
            from app.services.pdf_compare_store import get_task

            raw = get_task(session, pdf_source_id)
            if raw is None:
                raise ApiError(404, "not_found", "未找到底层 PDF 对比任务")
            raw_items = list(raw.get("rawEvidences") or []) if isinstance(raw.get("rawEvidences"), list) else []
            page = paginate_evidence_items(raw_items, offset=offset, limit=limit, event_id=diff_id)
            return {
                "taskId": cmp_row.id if cmp_row is not None else pdf_source_id,
                "sourceTaskId": pdf_source_id,
                "protocolVersion": UNIFIED_PROTOCOL_VERSION,
                **page,
            }

        assert cmp_row is not None
        result = cmp_row.unified_result_json if isinstance(cmp_row.unified_result_json, dict) else {}
        diffs = result.get("differences") if isinstance(result.get("differences"), list) else []
        evidences: list[dict[str, Any]] = []
        for d in diffs:
            if not isinstance(d, dict):
                continue
            if diff_id and d.get("diffId") != diff_id:
                continue
            for ev in d.get("evidences") or []:
                if isinstance(ev, dict):
                    evidences.append({**ev, "diffId": d.get("diffId")})
        sliced = evidences[offset : offset + limit]
        return {
            "taskId": cmp_row.id,
            "sourceTaskId": cmp_row.source_task_id or cmp_row.id,
            "protocolVersion": UNIFIED_PROTOCOL_VERSION,
            "items": sliced,
            "total": len(evidences),
            "offset": offset,
            "limit": limit,
            "truncated": offset + len(sliced) < len(evidences),
        }

    def review_diff(
        self,
        session: Session,
        task_id: str,
        diff_id: str,
        *,
        status: str,
        note: str,
    ) -> dict[str, Any]:
        cmp_row, pdf_source_id = self._resolve_task_ref(session, task_id)
        if cmp_row is None and pdf_source_id is None:
            raise ApiError(404, "not_found", "未找到对比任务")

        try:
            canonical_status, _pdf_status = map_unified_review_status_to_pdf(status)
        except ValueError as exc:
            raise ApiError(400, "validation_error", str(exc)) from exc

        if pdf_source_id is not None:
            plugin = PdfCompareEnginePlugin()
            _updated, canonical, _pdf_mapped = plugin.review_diff(
                session,
                pdf_source_id,
                diff_id,
                status=canonical_status,
                note=note,
            )
            if cmp_row is not None:
                reviews = dict(cmp_row.reviews_json or {})
                reviews[diff_id] = {
                    "status": canonical,
                    "note": (note or "")[:500],
                    "updatedAt": _now_utc().isoformat(),
                }
                cmp_row.reviews_json = reviews
                cmp_row.updated_at = _now_utc()
            session.commit()
            return self.get_task(session, task_id)

        assert cmp_row is not None
        result = cmp_row.unified_result_json if isinstance(cmp_row.unified_result_json, dict) else {}
        diffs = result.get("differences") if isinstance(result.get("differences"), list) else []
        if not any(isinstance(d, dict) and str(d.get("diffId") or "") == diff_id for d in diffs):
            raise ApiError(404, "not_found", "未找到差异条目")
        reviews = dict(cmp_row.reviews_json or {})
        reviews[diff_id] = {
            "status": canonical_status,
            "note": (note or "")[:500],
            "updatedAt": _now_utc().isoformat(),
        }
        cmp_row.reviews_json = reviews
        cmp_row.updated_at = _now_utc()
        session.commit()
        return self.get_task(session, task_id)

    def get_task_owner(self, session: Session, task_id: str) -> str:
        """Resolve authoritative task creator for RBAC ownership enforcement."""
        cmp_row, pdf_source_id = self._resolve_task_ref(session, task_id)
        if cmp_row is not None and str(cmp_row.created_by or "").strip():
            return str(cmp_row.created_by).strip()
        if pdf_source_id is not None:
            from app.services.pdf_compare_store import get_task_owner as get_pdf_owner

            return get_pdf_owner(session, pdf_source_id)
        return ""

    def cancel_task(
        self,
        session: Session,
        task_id: str,
        *,
        operator: str = "",
        reason: str = "user_requested",
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        cmp_row, pdf_source_id = self._resolve_task_ref(session, task_id)
        if cmp_row is None and pdf_source_id is None:
            raise ApiError(404, "not_found", "未找到对比任务")

        if pdf_source_id is not None:
            plugin = PdfCompareEnginePlugin()
            _pdf_task, lease_cancel = plugin.cancel_task(
                session,
                pdf_source_id,
                operator=operator,
                reason=reason,
            )
            unified = self.get_task(session, task_id)
            return unified, lease_cancel

        assert cmp_row is not None
        prev_status = normalize_task_status(cmp_row.status).value
        if is_terminal_status(prev_status):
            outcome = "already_cancelled" if prev_status == "cancelled" else "already_terminal"
            return self.get_task(session, task_id), {
                "taskId": cmp_row.id,
                "outcome": outcome,
                "cancelState": "stopped" if prev_status == "cancelled" else "already_completed",
                "previousStatus": prev_status,
                "status": prev_status,
            }
        if not validate_transition(prev_status, "cancelled"):
            raise ApiError(409, "invalid_state_transition", f"任务当前状态 {cmp_row.status} 不允许取消")

        # Real backend cancellation: revoke queued Future or trigger cooperative token immediately
        reg_detail = TASK_CANCELLATION_REGISTRY.request_cancel(
            cmp_row.id,
            reason=reason,
            operator=operator,
        )
        now = _now_utc()
        # Atomic guard: only transition if still queued/running so a concurrent completion is respected
        res = session.execute(
            update(CompareTaskRow)
            .where(CompareTaskRow.id == cmp_row.id)
            .where(CompareTaskRow.status.in_(("queued", "running")))
            .values(
                status="cancelled",
                verdict="INCOMPLETE",
                unified_result_json=None,
                error_message="任务已由操作人主动停止",
                updated_at=now,
                finished_at=now,
            )
        )
        session.commit()
        session.expire(cmp_row)
        refreshed = session.get(CompareTaskRow, cmp_row.id)
        final_status = normalize_task_status(refreshed.status if refreshed is not None else "cancelled").value
        if int(res.rowcount or 0) != 1 and final_status != "cancelled":
            return self.get_task(session, task_id), {
                "taskId": cmp_row.id,
                "outcome": "already_terminal",
                "cancelState": "already_completed",
                "previousStatus": prev_status,
                "status": final_status,
            }
        outcome = "cancelled_immediately" if prev_status == "queued" else "cancelled_native"
        local_token_present = TASK_CANCELLATION_REGISTRY.get(cmp_row.id) is not None
        cancel_state = (
            "stopped"
            if (prev_status == "queued" or bool(reg_detail.get("revokedBeforeStart")))
            else ("terminating" if local_token_present else "cancel_requested")
        )
        return self.get_task(session, task_id), {
            "taskId": cmp_row.id,
            "outcome": outcome,
            "cancelState": cancel_state,
            "crossProcessSignalPersisted": True,
            "previousStatus": prev_status,
            "status": "cancelled",
            "revokedBeforeStart": bool(reg_detail.get("revokedBeforeStart", False)),
            "tempFilesCleaned": int(reg_detail.get("tempFilesCleaned", 0)),
        }


_DEFAULT_SERVICE: UnifiedCompareService | None = None


def get_unified_compare_service() -> UnifiedCompareService:
    global _DEFAULT_SERVICE
    if _DEFAULT_SERVICE is None:
        _DEFAULT_SERVICE = UnifiedCompareService()
    return _DEFAULT_SERVICE

"""PDF Compare <-> Document AI Business Orchestrator (Zero-Intrusion on Frozen pdf_compare/*)."""

from __future__ import annotations

import copy
import logging
import os
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from app.services.document_ai.protocol import (
    DocumentAIMode,
    DocumentAIRequest,
    DocumentAIResult,
)
from app.services.document_ai.service import (
    DocumentAIService,
    get_document_ai_service,
    select_difficult_pages,
)

logger = logging.getLogger(__name__)
_DB_MERGE_LOCK = threading.Lock()

PageImageRenderer = Callable[[Path, int, int, int], bytes]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def render_pdf_page_png(
    pdf_path: Path,
    page_no: int,
    *,
    dpi: int = 150,
    max_pixels: int = 4_000_000,
) -> bytes:
    import pymupdf

    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF 文件不存在：{pdf_path.name}")
    doc = pymupdf.open(str(pdf_path))
    try:
        idx = int(page_no) - 1
        if idx < 0 or idx >= doc.page_count:
            raise ValueError(f"页码越界：page={page_no}, total={doc.page_count}")
        page = doc.load_page(idx)
        scale = max(0.5, float(dpi) / 72.0)
        rect = page.rect
        est_pixels = (rect.width * scale) * (rect.height * scale)
        if est_pixels > max_pixels and est_pixels > 0:
            shrink = (float(max_pixels) / float(est_pixels)) ** 0.5
            scale = max(0.4, scale * shrink * 0.96)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        return pix.tobytes("png")
    finally:
        doc.close()


def _extract_candidate_pages_from_task_result(
    result_json: dict[str, Any],
    *,
    max_pages: int,
) -> list[dict[str, Any]]:
    summary = result_json.get("summary") if isinstance(result_json.get("summary"), dict) else {}
    coverage = summary.get("coverage") if isinstance(summary.get("coverage"), dict) else {}

    candidates: dict[int, tuple[int, str]] = {}
    for region in coverage.get("uninspectedRegions") or []:
        if isinstance(region, dict):
            pno = int(region.get("page") or region.get("oldPage") or region.get("newPage") or 0)
            if pno > 0:
                candidates[pno] = (100, str(region.get("reason") or "uninspected_region"))

    for diff in result_json.get("diffs") or []:
        if not isinstance(diff, dict):
            continue
        pno = int(diff.get("oldPage") or diff.get("newPage") or 0)
        if pno <= 0:
            continue
        ev = diff.get("evidence") if isinstance(diff.get("evidence"), dict) else {}
        if ev.get("hasOcrSource") or diff.get("diffType") in {"table_data", "font_encoding_cmap"}:
            prev_prio = candidates.get(pno, (0, ""))[0]
            if prev_prio < 70:
                candidates[pno] = (70, f"diff_{diff.get('diffType') or 'ocr'}")

    raw_pages = result_json.get("pages")
    if isinstance(raw_pages, list) and raw_pages:
        for item in select_difficult_pages(raw_pages, max_pages=max_pages):
            pno = int(item["pageNumber"])
            if pno not in candidates or item["priority"] > candidates[pno][0]:
                candidates[pno] = (int(item["priority"]), str(item["reason"]))

    ordered = sorted(candidates.items(), key=lambda kv: (-kv[1][0], kv[0]))[: max(0, max_pages)]
    return [{"pageNumber": pno, "priority": prio, "reason": reason} for pno, (prio, reason) in ordered]


def atomic_merge_document_ai_section(
    session: Any,
    task_id: str,
    updater: Callable[[dict[str, Any] | None], dict[str, Any]],
    *,
    model_cls: Any | None = None,
) -> dict[str, Any]:
    from sqlalchemy import select

    if model_cls is None:
        from app.models.pdf_compare import PdfCompareTaskRow as model_cls

    with _DB_MERGE_LOCK:
        bind = session.get_bind()
        is_mysql = bind is not None and getattr(bind.dialect, "name", "") == "mysql"
        stmt = select(model_cls).where(model_cls.id == task_id)
        if is_mysql:
            stmt = stmt.with_for_update()
        row = session.scalar(stmt)
        if row is None:
            raise LookupError(f"未找到 PDF 对比任务：{task_id}")

        orig_result = row.result_json if isinstance(row.result_json, dict) else {}
        new_result = copy.deepcopy(orig_result)

        auth_verdict = copy.deepcopy(orig_result.get("verdict"))
        auth_verdict_code = copy.deepcopy(orig_result.get("verdictCode"))
        auth_diffs = copy.deepcopy(orig_result.get("diffs"))
        auth_core_checks = copy.deepcopy(orig_result.get("coreChecks"))

        current_dai = new_result.get("documentAi") if isinstance(new_result.get("documentAi"), dict) else None
        updated_dai = updater(copy.deepcopy(current_dai) if current_dai else None)
        new_result["documentAi"] = updated_dai

        assert new_result.get("verdict") == auth_verdict, "FATAL: Document AI attempted to mutate verdict"
        assert new_result.get("verdictCode") == auth_verdict_code, "FATAL: Document AI attempted to mutate verdictCode"
        assert new_result.get("diffs") == auth_diffs, "FATAL: Document AI attempted to mutate diffs"
        assert new_result.get("coreChecks") == auth_core_checks, "FATAL: Document AI attempted to mutate coreChecks"

        row.result_json = new_result
        row.updated_at = datetime.now(timezone.utc)
        session.flush()
        return updated_dai


def _persist_ai_invocation_best_effort(
    session: Any,
    *,
    task_id: str,
    result: DocumentAIResult,
    operator: str,
) -> None:
    try:
        from app.services.ai_observability_store import record_ai_invocation_log

        record_ai_invocation_log(
            session,
            trace_id=result.request_id,
            task_id=task_id,
            stage=f"document_ai_{result.profile}",
            model=f"{result.provider}:{result.model_version}",
            status="succeeded" if result.ok else result.status.value,
            elapsed_ms=int(round(result.elapsed_ms)),
            summary={
                "mode": result.mode.value,
                "profile": result.profile,
                "cacheHit": result.cache_hit,
                "degraded": result.degraded,
                "degradeReason": result.degrade_reason,
                "receivedPages": result.received_pages,
                "expectedPages": result.expected_pages,
                "contractVerified": result.contract_verified,
            },
            operator=operator,
        )
    except Exception:  # noqa: BLE001
        logger.debug("document_ai ai_invocation_log persist skipped", exc_info=True)


def execute_task_document_ai_job(
    session_factory: Callable[[], Any],
    *,
    task_id: str,
    job_id: str,
    target_pages: list[dict[str, Any]],
    side: str,
    pdf_compare_dir: Path,
    operator: str,
    trigger: str,
    service: DocumentAIService | None = None,
    renderer: PageImageRenderer | None = None,
    model_cls: Any | None = None,
) -> dict[str, Any]:
    svc = service or get_document_ai_service()
    cfg = svc.config
    render_fn = renderer or (
        lambda p, pno, d, mp: render_pdf_page_png(p, pno, dpi=d, max_pixels=mp)
    )

    with session_factory() as sess:
        atomic_merge_document_ai_section(
            sess,
            task_id,
            lambda prev: {
                **(prev or {}),
                "enabled": True,
                "mode": cfg.effective_mode.value,
                "profile": cfg.profile.value,
                "authoritativeSource": "deterministic_engine",
                "verdictMutated": False,
                "diffsMutated": False,
                "coreChecksMutated": False,
                "job": {
                    **((prev or {}).get("job") or {}),
                    "jobId": job_id,
                    "status": "RUNNING",
                    "trigger": trigger,
                    "operator": operator,
                    "pid": os.getpid(),
                    "startedAt": _utc_now_iso(),
                    "updatedAt": _utc_now_iso(),
                    "finishedAt": None,
                },
            },
            model_cls=model_cls,
        )
        sess.commit()

    task_dir = Path(pdf_compare_dir) / task_id
    sides_to_run = ["old", "new"] if side == "both" else ([side] if side in {"old", "new"} else ["old", "new"])

    collected: list[dict[str, Any]] = []
    ok_count = 0
    degraded_count = 0

    try:
        for page_spec in target_pages:
            pno = int(page_spec["pageNumber"])
            reason = str(page_spec.get("reason") or trigger)
            for s_name in sides_to_run:
                pdf_file = task_dir / f"{s_name}.pdf"
                req_id = f"DAI-{task_id[:12]}-{s_name}-P{pno}-{secrets.token_hex(3).upper()}"
                try:
                    img_bytes = render_fn(pdf_file, pno, 150, cfg.max_image_pixels)
                except Exception as render_exc:  # noqa: BLE001
                    degraded_count += 1
                    collected.append(
                        {
                            "requestId": req_id,
                            "side": s_name,
                            "pageNo": pno,
                            "reason": reason,
                            "status": "input_rejected",
                            "ok": False,
                            "degraded": True,
                            "degradeReason": "render_failed",
                            "errorMessage": f"页面图像提取失败：{type(render_exc).__name__}: {render_exc}",
                            "pages": [],
                            "elapsedMs": 0.0,
                        }
                    )
                    continue

                req = DocumentAIRequest(
                    request_id=req_id,
                    image_bytes=img_bytes,
                    filename=f"{s_name}_page_{pno}.png",
                    page_no=pno,
                    expected_pages=1,
                    profile=cfg.profile,
                    mime_type="image/png",
                    task_id=task_id,
                    is_batch=False,
                    reason=reason,
                )
                res = svc.parse_page(req, is_sync_interactive=False)
                entry = res.to_dict()
                entry["side"] = s_name
                entry["pageNo"] = pno
                entry["reason"] = reason
                collected.append(entry)
                if res.ok:
                    ok_count += 1
                elif res.degraded:
                    degraded_count += 1

                with session_factory() as sess:
                    _persist_ai_invocation_best_effort(
                        sess,
                        task_id=task_id,
                        result=res,
                        operator=operator,
                    )
                    sess.commit()

        final_job_status = (
            "COMPLETED"
            if degraded_count == 0 and ok_count > 0
            else ("PARTIAL" if ok_count > 0 and degraded_count > 0 else "DEGRADED")
        )
        advisory_notes: list[str] = []
        if degraded_count > 0:
            advisory_notes.append(
                f"本次外部文档解析存在 {degraded_count} 项降级/异常，已自动回退至确定性对比引擎，未将降级页判定为一致。"
            )
        if cfg.effective_mode == DocumentAIMode.SHADOW:
            advisory_notes.append("当前为 SHADOW 影子模式：仅留存辅助证据，不改变权威裁决。")
        elif cfg.effective_mode == DocumentAIMode.ASSIST:
            advisory_notes.append("当前为 ASSIST 辅助复核模式：确定性差异与核心字段护栏保持权威不可覆写。")

        with session_factory() as sess:
            final_section = atomic_merge_document_ai_section(
                sess,
                task_id,
                lambda prev: {
                    "enabled": True,
                    "mode": cfg.effective_mode.value,
                    "profile": cfg.profile.value,
                    "applied": True,
                    "authoritativeSource": "deterministic_engine",
                    "verdictMutated": False,
                    "diffsMutated": False,
                    "coreChecksMutated": False,
                    "okCount": ok_count,
                    "degradedCount": degraded_count,
                    "advisoryNotes": advisory_notes,
                    "results": collected,
                    "job": {
                        **((prev or {}).get("job") or {}),
                        "jobId": job_id,
                        "status": final_job_status,
                        "trigger": trigger,
                        "operator": operator,
                        "requestedPages": [int(p["pageNumber"]) for p in target_pages],
                        "side": side,
                        "updatedAt": _utc_now_iso(),
                        "finishedAt": _utc_now_iso(),
                    },
                },
                model_cls=model_cls,
            )
            sess.commit()
            return final_section
    except Exception as exc:  # noqa: BLE001
        logger.exception("Document AI job %s for task %s failed", job_id, task_id)
        with session_factory() as sess:
            failed_section = atomic_merge_document_ai_section(
                sess,
                task_id,
                lambda prev: {
                    **(prev or {}),
                    "enabled": True,
                    "mode": cfg.effective_mode.value,
                    "applied": bool(collected),
                    "authoritativeSource": "deterministic_engine",
                    "verdictMutated": False,
                    "diffsMutated": False,
                    "coreChecksMutated": False,
                    "okCount": ok_count,
                    "degradedCount": degraded_count + 1,
                    "results": collected,
                    "job": {
                        **((prev or {}).get("job") or {}),
                        "jobId": job_id,
                        "status": "FAILED",
                        "errorMessage": f"{type(exc).__name__}: {exc}"[:300],
                        "updatedAt": _utc_now_iso(),
                        "finishedAt": _utc_now_iso(),
                    },
                },
                model_cls=model_cls,
            )
            sess.commit()
            return failed_section


def trigger_task_document_ai(
    session: Any,
    session_factory: Callable[[], Any],
    *,
    task_id: str,
    pdf_compare_dir: Path,
    operator: str,
    trigger: str = "manual",
    pages: list[int] | None = None,
    side: str = "both",
    is_batch: bool = False,
    async_mode: bool = True,
    service: DocumentAIService | None = None,
    renderer: PageImageRenderer | None = None,
    model_cls: Any | None = None,
) -> dict[str, Any]:
    svc = service or get_document_ai_service()
    cfg = svc.config

    if cfg.effective_mode == DocumentAIMode.OFF:
        return {
            "accepted": False,
            "status": "disabled",
            "message": "Document AI 当前处于 OFF 状态（DOCUMENT_AI_ENABLED=false），未发起任何外部调用",
        }
    if is_batch and not cfg.batch_allowed:
        return {
            "accepted": False,
            "status": "batch_blocked",
            "message": "批量核验默认禁止触发外部 Document AI，已保持原有确定性链路",
        }

    if model_cls is None:
        from app.models.pdf_compare import PdfCompareTaskRow as model_cls

    row = session.get(model_cls, task_id)
    if row is None:
        raise LookupError(f"未找到 PDF 对比任务：{task_id}")

    result_json = row.result_json if isinstance(row.result_json, dict) else {}
    existing_dai = result_json.get("documentAi") if isinstance(result_json.get("documentAi"), dict) else {}
    existing_job = existing_dai.get("job") if isinstance(existing_dai.get("job"), dict) else {}
    if existing_job.get("status") in {"QUEUED", "RUNNING"}:
        return {
            "accepted": False,
            "status": "already_running",
            "job": existing_job,
            "message": f"该对比任务已有进行中的 Document AI 辅助任务（{existing_job.get('jobId')}）",
        }

    if pages:
        cleaned_pages = [
            {"pageNumber": int(p), "priority": 100, "reason": "manual_selected"}
            for p in dict.fromkeys(int(x) for x in pages if int(x) > 0)
        ][: cfg.max_pages_per_task]
    else:
        cleaned_pages = _extract_candidate_pages_from_task_result(
            result_json,
            max_pages=cfg.max_pages_per_task,
        )

    if not cleaned_pages:
        return {
            "accepted": False,
            "status": "no_difficult_pages",
            "message": "当前任务无符合条件的困难页或低置信度区域，无需调用外部 Document AI",
        }

    job_id = f"DAJ-{secrets.token_hex(5).upper()}"
    queued_section = atomic_merge_document_ai_section(
        session,
        task_id,
        lambda prev: {
            **(prev or {}),
            "enabled": True,
            "mode": cfg.effective_mode.value,
            "profile": cfg.profile.value,
            "applied": bool((prev or {}).get("results")),
            "authoritativeSource": "deterministic_engine",
            "verdictMutated": False,
            "diffsMutated": False,
            "coreChecksMutated": False,
            "results": list((prev or {}).get("results") or []),
            "job": {
                "jobId": job_id,
                "status": "QUEUED",
                "trigger": trigger,
                "operator": operator,
                "requestedPages": [int(p["pageNumber"]) for p in cleaned_pages],
                "side": side,
                "queuedAt": _utc_now_iso(),
                "updatedAt": _utc_now_iso(),
                "startedAt": None,
                "finishedAt": None,
            },
        },
        model_cls=model_cls,
    )
    session.commit()

    if async_mode:
        t = threading.Thread(
            target=execute_task_document_ai_job,
            kwargs={
                "session_factory": session_factory,
                "task_id": task_id,
                "job_id": job_id,
                "target_pages": cleaned_pages,
                "side": side,
                "pdf_compare_dir": pdf_compare_dir,
                "operator": operator,
                "trigger": trigger,
                "service": svc,
                "renderer": renderer,
                "model_cls": model_cls,
            },
            name=f"doc-ai-{job_id}",
            daemon=True,
        )
        t.start()
        return {
            "accepted": True,
            "status": "QUEUED",
            "job": queued_section["job"],
            "documentAi": queued_section,
        }

    final_section = execute_task_document_ai_job(
        session_factory,
        task_id=task_id,
        job_id=job_id,
        target_pages=cleaned_pages,
        side=side,
        pdf_compare_dir=pdf_compare_dir,
        operator=operator,
        trigger=trigger,
        service=svc,
        renderer=renderer,
        model_cls=model_cls,
    )
    return {
        "accepted": True,
        "status": str((final_section.get("job") or {}).get("status") or "COMPLETED"),
        "job": final_section.get("job"),
        "documentAi": final_section,
    }


def recover_interrupted_document_ai_jobs(
    session: Any,
    *,
    service: DocumentAIService | None = None,
    model_cls: Any | None = None,
) -> int:
    from sqlalchemy import select

    svc = service or get_document_ai_service()
    svc.state_store.read_snapshot()

    if model_cls is None:
        from app.models.pdf_compare import PdfCompareTaskRow as model_cls

    rows = list(session.scalars(select(model_cls).where(model_cls.result_json.is_not(None))).all())
    recovered = 0
    for row in rows:
        res = row.result_json if isinstance(row.result_json, dict) else None
        if not res:
            continue
        dai = res.get("documentAi")
        if not isinstance(dai, dict):
            continue
        job = dai.get("job")
        if not isinstance(job, dict):
            continue
        if job.get("status") in {"QUEUED", "RUNNING"}:
            atomic_merge_document_ai_section(
                session,
                row.id,
                lambda prev: {
                    **(prev or {}),
                    "job": {
                        **((prev or {}).get("job") or {}),
                        "status": "INTERRUPTED",
                        "errorMessage": "服务重启或 Worker 异常退出导致辅助任务中断，可重新触发或先核验远端模型机状态",
                        "updatedAt": _utc_now_iso(),
                        "finishedAt": _utc_now_iso(),
                    },
                },
                model_cls=model_cls,
            )
            recovered += 1
    if recovered > 0:
        session.flush()
    return recovered

from fastapi import APIRouter, Body, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.orm import Session

from app.api.deps import get_principal_org_scope, get_session
from app.services.engine_version import build_contract_metadata, resolve_build_identity
from app.services.evidence_store import extract_v31_contract_payload, paginate_evidence_items
from app.services.final_verdict import evaluate_final_verdict
from app.services.pdf_compare_store import (
    cancel_task,
    enqueue_task,
    get_heatmap_file,
    get_task,
    list_tasks,
    run_task,
    set_review,
)
from app.services.records import ApiError

router = APIRouter(prefix="/pdf-compare")


def _parse_optional_bool(raw: str | None) -> bool | None:
    if raw is None or not str(raw).strip():
        return None
    norm = str(raw).strip().lower()
    if norm in {"1", "true", "yes", "on"}:
        return True
    if norm in {"0", "false", "no", "off"}:
        return False
    return None


@router.post("/tasks", status_code=201)
def create_compare_task(
    request: Request,
    old_pdf: UploadFile = File(...),
    new_pdf: UploadFile = File(...),
    async_mode: bool = Query(default=False, alias="async"),
    document_type_query: str | None = Query(default=None, alias="documentType"),
    document_type_form: str | None = Form(default=None, alias="documentType"),
    document_type_snake: str | None = Form(default=None, alias="document_type"),
    llm_enabled_query: str | None = Query(default=None, alias="llmEnabled"),
    llm_enabled_form: str | None = Form(default=None, alias="llmEnabled"),
    llm_enabled_snake: str | None = Form(default=None, alias="llm_enabled"),
    verification_mode_query: str | None = Query(default=None, alias="verificationMode"),
    verification_mode_form: str | None = Form(default=None, alias="verificationMode"),
    verification_mode_snake: str | None = Form(default=None, alias="verification_mode"),
    document_profile_query: str | None = Query(default=None, alias="documentProfile"),
    document_profile_form: str | None = Form(default=None, alias="documentProfile"),
    document_profile_snake: str | None = Form(default=None, alias="document_profile"),
    session: Session = Depends(get_session),
) -> JSONResponse:
    old_bytes = old_pdf.file.read()
    new_bytes = new_pdf.file.read()
    resolved_doc_type = (document_type_form or document_type_snake or document_type_query or "").strip() or None
    if resolved_doc_type is not None and resolved_doc_type not in {"auto", "policy_contract", "product_manual", "generic_doc"}:
        raise ApiError(400, "validation_error", "documentType 必须为 auto / policy_contract / product_manual / generic_doc 之一")
    resolved_llm = _parse_optional_bool(llm_enabled_form or llm_enabled_snake or llm_enabled_query)
    resolved_vmode = (verification_mode_form or verification_mode_snake or verification_mode_query or "").strip().lower() or None
    if resolved_vmode is not None and resolved_vmode not in {"tolerant", "strict"}:
        raise ApiError(400, "validation_error", "verificationMode 必须为 tolerant 或 strict")
    resolved_profile = (document_profile_form or document_profile_snake or document_profile_query or "").strip() or None
    if resolved_profile is not None:
        from app.services.pdf_compare.strict_policy import validate_document_spec_profile

        try:
            resolved_profile = validate_document_spec_profile(resolved_profile).profile_id
        except ValueError as exc:
            raise ApiError(400, "validation_error", str(exc)) from exc

    from app.api.deps import get_operator
    from app.services.audit_logs import record_audit_log
    from app.services.queue_backpressure import BoundedTaskQueueGuard

    guard = getattr(request.app.state, "compare_queue_guard", None)
    if guard is None:
        guard = BoundedTaskQueueGuard(max_in_flight=16)
        request.app.state.compare_queue_guard = guard

    org_scope = get_principal_org_scope(request)
    operator = get_operator(request)

    with guard.admit_or_429(label="文档比对任务"):
        if async_mode:
            task = enqueue_task(
                session,
                request.app.state.engine,
                request.app.state.settings,
                old_name=old_pdf.filename or "old.pdf",
                new_name=new_pdf.filename or "new.pdf",
                old_bytes=old_bytes,
                new_bytes=new_bytes,
                document_type=resolved_doc_type,
                llm_enabled=resolved_llm,
                org_scope=org_scope,
                operator=operator,
                verification_mode=resolved_vmode,
                document_profile=resolved_profile,
            )
            record_audit_log(
                session,
                operator=operator,
                action="COMPARE_TASK_CREATED",
                target_type="pdf_compare_task",
                target_id=str(task.get("id") or ""),
                detail={
                    "async": True,
                    "documentType": resolved_doc_type or "auto",
                    "verificationMode": resolved_vmode or "tolerant",
                    "documentProfile": resolved_profile or "none",
                },
            )
            return JSONResponse(status_code=202, content={"data": {"task": task}})
        task = run_task(
            session,
            request.app.state.settings,
            old_name=old_pdf.filename or "old.pdf",
            new_name=new_pdf.filename or "new.pdf",
            old_bytes=old_bytes,
            new_bytes=new_bytes,
            document_type=resolved_doc_type,
            llm_enabled=resolved_llm,
            org_scope=org_scope,
            operator=operator,
            verification_mode=resolved_vmode,
            document_profile=resolved_profile,
        )
        record_audit_log(
            session,
            operator=operator,
            action="COMPARE_TASK_CREATED",
            target_type="pdf_compare_task",
            target_id=str(task.get("id") or ""),
            detail={
                "async": False,
                "documentType": resolved_doc_type or "auto",
                "verificationMode": resolved_vmode or "tolerant",
                "documentProfile": resolved_profile or "none",
            },
        )
        return JSONResponse(status_code=201, content={"data": {"task": task}})


@router.get("/tasks")
def read_compare_tasks(
    limit: int = Query(default=20, ge=1, le=50),
    session: Session = Depends(get_session),
) -> dict:
    return {"data": {"tasks": list_tasks(session, limit)}}


def _enrich_task_v31_response(
    task: dict,
    *,
    include_full_evidence: bool = False,
    storage_base_dir=None,
) -> dict:
    """Attach ADR-04 3-layer contract, D1 unified finalVerdict, and aiObservability.stageTimingsMs."""
    out = dict(task)
    summary = out.get("summary") if isinstance(out.get("summary"), dict) else {}
    build_id = resolve_build_identity()
    contract_meta = build_contract_metadata(summary)

    # Ensure aiObservability.stageTimingsMs is always present when stageTimingsMs exists
    stage_timings = out.get("stageTimingsMs") or (
        (out.get("performance") or {}).get("stageTimingsMs")
        if isinstance(out.get("performance"), dict)
        else None
    )
    if isinstance(stage_timings, dict):
        out["stageTimingsMs"] = stage_timings
        ai_obs = dict(out.get("aiObservability") or {}) if isinstance(out.get("aiObservability"), dict) else {}
        if "stageTimingsMs" not in ai_obs:
            ai_obs["stageTimingsMs"] = stage_timings
            out["aiObservability"] = ai_obs

    # Layer 1: 7 core business fields (plus backward-compatible top-level diffs[])
    diff_events = list(out.get("differenceEvents") or []) if isinstance(out.get("differenceEvents"), list) else []
    diff_cards = list(out.get("diffCards") or []) if isinstance(out.get("diffCards"), list) else []
    raw_evidences = list(out.get("rawEvidences") or []) if isinstance(out.get("rawEvidences"), list) else []
    evidence_relations = (
        list(out.get("evidenceRelations") or []) if isinstance(out.get("evidenceRelations"), list) else []
    )
    layout_health = out.get("layoutHealth") if isinstance(out.get("layoutHealth"), dict) else None
    unresolved_conflicts = (
        list(out.get("unresolvedConflicts") or []) if isinstance(out.get("unresolvedConflicts"), list) else []
    )

    out["differenceEvents"] = diff_events
    out["differenceEventsTotalCount"] = len(diff_events)
    out["differenceEventsTruncated"] = False
    out["diffCards"] = diff_cards
    out["layoutHealth"] = layout_health
    out["unresolvedConflicts"] = unresolved_conflicts
    out["evidenceRelationsCount"] = len(evidence_relations)
    out["rawEvidencesCount"] = len(raw_evidences)

    if include_full_evidence:
        v31_payload = extract_v31_contract_payload(
            out,
            owner_id=str(out.get("id") or "task"),
            storage_base_dir=storage_base_dir,
        )
        out["evidenceRelations"] = evidence_relations
        out["evidenceRelationsRef"] = v31_payload["evidenceRelationsRef"]
        out["rawEvidences"] = raw_evidences
        out["rawEvidencesRef"] = v31_payload["rawEvidencesRef"]
    else:
        rel_page = paginate_evidence_items(evidence_relations, offset=0, limit=50)
        raw_page = paginate_evidence_items(raw_evidences, offset=0, limit=50)
        out["evidenceRelations"] = rel_page["items"]
        out["evidenceRelationsTruncated"] = rel_page["truncated"]
        out["rawEvidences"] = raw_page["items"]
        out["rawEvidencesTruncated"] = raw_page["truncated"]

    # Layer 2: contract metadata
    out["coverageContractVersion"] = contract_meta["coverageContractVersion"]
    out["irSchemaVersion"] = contract_meta["irSchemaVersion"]

    # Layer 3: real build identity (replaces stale hardcoded 'engine-v3.0-perf')
    out["engineVersion"] = build_id["engineVersion"]
    out["buildIdentity"] = build_id

    # D1 unified final verdict alignment
    unified = evaluate_final_verdict(
        checks_snapshot=out.get("coreChecks") if isinstance(out.get("coreChecks"), list) else None,
        compare_result=out,
        compare_diffs=out.get("diffs") if isinstance(out.get("diffs"), list) else None,
        engine_verdict=out.get("standardVerdict") or out.get("verdict"),
        task_status=str(out.get("status") or ""),
        source_label=f"比对任务 {out.get('id') or ''}",
    )
    out["coreFieldVerdict"] = unified["coreFieldVerdict"]
    out["documentVerdict"] = unified["documentVerdict"]
    out["finalVerdict"] = unified["finalVerdict"]
    out["finalVerdictLabel"] = unified["finalVerdictLabel"]
    out["alertLevel"] = unified["alertLevel"]
    return out


@router.get("/tasks/{task_id}")
def read_compare_task(task_id: str, session: Session = Depends(get_session)) -> dict:
    task = get_task(session, task_id)
    if task is None:
        raise ApiError(404, "not_found", "未找到比对任务")
    return {"data": {"task": _enrich_task_v31_response(task, include_full_evidence=False)}}


@router.get("/tasks/{task_id}/raw-evidences")
def read_compare_raw_evidences(
    task_id: str,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    event_id: str | None = Query(default=None, alias="eventId"),
    session: Session = Depends(get_session),
) -> dict:
    task = get_task(session, task_id)
    if task is None:
        raise ApiError(404, "not_found", "未找到比对任务")
    raw_items = list(task.get("rawEvidences") or []) if isinstance(task.get("rawEvidences"), list) else []
    page = paginate_evidence_items(raw_items, offset=offset, limit=limit, event_id=event_id)
    return {"data": {"taskId": task_id, **page}}


@router.get("/tasks/{task_id}/evidence-relations")
def read_compare_evidence_relations(
    task_id: str,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    event_id: str | None = Query(default=None, alias="eventId"),
    session: Session = Depends(get_session),
) -> dict:
    task = get_task(session, task_id)
    if task is None:
        raise ApiError(404, "not_found", "未找到比对任务")
    rel_items = list(task.get("evidenceRelations") or []) if isinstance(task.get("evidenceRelations"), list) else []
    page = paginate_evidence_items(rel_items, offset=offset, limit=limit, event_id=event_id)
    return {"data": {"taskId": task_id, **page}}


@router.get("/tasks/{task_id}/heatmaps/{name}")
def read_compare_heatmap(
    task_id: str,
    name: str,
    request: Request,
    session: Session = Depends(get_session),
) -> FileResponse:
    path = get_heatmap_file(session, request.app.state.settings, task_id, name)
    return FileResponse(path, media_type="image/png")


@router.get("/tasks/{task_id}/report")
def read_compare_report(task_id: str, request: Request, session: Session = Depends(get_session)) -> dict:
    task = get_task(session, task_id)
    if task is None:
        raise ApiError(404, "not_found", "未找到比对任务")
    from pathlib import Path

    base_dir = Path(request.app.state.settings.pdf_compare_dir)
    enriched = _enrich_task_v31_response(task, include_full_evidence=True, storage_base_dir=base_dir)
    summary = enriched.get("summary") or {}
    return {
        "data": {
            "report": {
                "taskId": enriched.get("id"),
                "engineVersion": enriched.get("engineVersion"),
                "buildIdentity": enriched.get("buildIdentity"),
                "coverageContractVersion": enriched.get("coverageContractVersion"),
                "irSchemaVersion": enriched.get("irSchemaVersion"),
                "documentType": enriched.get("documentType"),
                "policyInfo": enriched.get("policyInfo"),
                "documentIdentity": enriched.get("documentIdentity"),
                "status": enriched.get("status"),
                "verdict": enriched.get("verdict"),
                "standardVerdict": enriched.get("standardVerdict"),
                "coreFieldVerdict": enriched.get("coreFieldVerdict"),
                "documentVerdict": enriched.get("documentVerdict"),
                "finalVerdict": enriched.get("finalVerdict"),
                "finalVerdictLabel": enriched.get("finalVerdictLabel"),
                "alertLevel": enriched.get("alertLevel"),
                "statement": enriched.get("statement"),
                "createdAt": enriched.get("createdAt"),
                "finishedAt": enriched.get("finishedAt"),
                "files": {"old": enriched.get("oldFile"), "new": enriched.get("newFile")},
                "preflight": enriched.get("preflight") or {},
                "pageMatches": enriched.get("pageMatches") or [],
                "diffs": enriched.get("diffs") or [],
                "differenceEvents": enriched.get("differenceEvents") or [],
                "diffCards": enriched.get("diffCards") or [],
                "evidenceRelations": enriched.get("evidenceRelations") or [],
                "evidenceRelationsCount": enriched.get("evidenceRelationsCount") or 0,
                "evidenceRelationsRef": enriched.get("evidenceRelationsRef"),
                "rawEvidences": enriched.get("rawEvidences") or [],
                "rawEvidencesCount": enriched.get("rawEvidencesCount") or 0,
                "rawEvidencesRef": enriched.get("rawEvidencesRef"),
                "layoutHealth": enriched.get("layoutHealth"),
                "unresolvedConflicts": enriched.get("unresolvedConflicts") or [],
                "coreChecks": enriched.get("coreChecks") or [],
                "llmAssist": enriched.get("llmAssist"),
                "aiObservability": enriched.get("aiObservability"),
                "stageTimingsMs": enriched.get("stageTimingsMs"),
                "visualPages": enriched.get("visualPages") or [],
                "summary": summary,
                "coverage": summary.get("coverage") or {},
                "coverageCompleteness": summary.get("coverageCompleteness"),
                "reviews": enriched.get("reviews") or {},
                "limitations": enriched.get("limitations") or [],
            }
        }
    }


@router.get("/ai-invocations")
def read_ai_invocations(
    limit: int = Query(default=100, ge=1, le=500),
    task_id: str | None = Query(default=None, alias="taskId"),
    stage: str | None = Query(default=None),
    status: str | None = Query(default=None),
    session: Session = Depends(get_session),
) -> dict:
    from app.services import model_scene
    from app.services.ai_observability_store import list_persistent_ai_invocations

    persisted = list_persistent_ai_invocations(
        session, task_id=task_id, stage=stage, status=status, limit=limit
    )
    mem_items = (
        []
        if task_id
        else model_scene.list_recent_ai_invocations(limit=limit, stage=stage, status=status)
    )
    merged_map: dict[str, dict] = {}
    for rec in persisted:
        tid = str(rec.get("traceId") or "") or f"db-{len(merged_map)}"
        merged_map[tid] = rec
    for rec in mem_items:
        tid = str(rec.get("traceId") or "") or f"mem-{len(merged_map)}"
        if tid not in merged_map:
            merged_map[tid] = rec
    merged = sorted(
        merged_map.values(),
        key=lambda item: str(item.get("finishedAt") or item.get("startedAt") or ""),
        reverse=True,
    )[:limit]
    return {
        "data": {
            "platform": model_scene.status(),
            "invocations": merged,
            "items": merged,
            "total": len(merged),
            "persistedCount": len(persisted),
        }
    }


@router.patch("/tasks/{task_id}/diffs/{diff_id}")
def review_diff(
    task_id: str,
    diff_id: str,
    session: Session = Depends(get_session),
    body: dict = Body(...),
) -> dict:
    task = set_review(
        session,
        task_id,
        diff_id,
        str(body.get("status") or ""),
        str(body.get("note") or ""),
    )
    return {"data": {"task": task}}


@router.post("/tasks/{task_id}/cancellations")
@router.post("/tasks/{task_id}/cancel")
def cancel_compare_task(task_id: str, request: Request, session: Session = Depends(get_session)) -> dict:
    from app.api.deps import get_operator
    from app.services.audit_logs import record_audit_log
    from app.services.compare_platform.cancellation import enforce_cancel_permission
    from app.services.pdf_compare_store import cancel_task_with_detail, get_task_owner

    owner = get_task_owner(session, task_id)
    enforce_cancel_permission(request=request, task_owner=owner, task_id=task_id)
    operator = get_operator(request)
    task, lease_cancel = cancel_task_with_detail(session, task_id, operator=operator)
    record_audit_log(
        session,
        operator=operator,
        action="COMPARE_TASK_CANCELLED",
        target_type="pdf_compare_task",
        target_id=task_id,
        detail={
            "previousStatus": lease_cancel.get("previousStatus"),
            "leaseOutcome": lease_cancel.get("outcome"),
            "revokedBeforeStart": lease_cancel.get("revokedBeforeStart"),
            "subprocessTerminated": lease_cancel.get("subprocessTerminated"),
            "tempFilesCleaned": lease_cancel.get("tempFilesCleaned"),
            "documentAiCancel": lease_cancel.get("documentAiCancel"),
        },
    )
    return {"data": {"task": task, "leaseCancel": lease_cancel}}

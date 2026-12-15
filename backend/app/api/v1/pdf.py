from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.deps import get_session
from app.services.final_verify import final_verify_with_ai
from app.services.ignore_rules import apply_ignore_rules, get_active_ignore_rules
from app.services.pdf_compare_store import get_task
from app.services.records import ApiError, evaluate_archive_verdict_floor
from app.services.workbench_settings import get_llm_assist_config
from app.services.vision import (
    VisionServiceError,
    audit_page,
    one_click_verify_page,
    recognize_batch,
    recognize_page,
    vision_health,
)

router = APIRouter(prefix="/pdf")


def _vision_error(exc: VisionServiceError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": "vision_unavailable" if exc.status_code == 503 else "vision_failed",
                "message": str(exc),
                "details": [],
                "isQuotaExhausted": exc.is_quota_exhausted,
                "attempts": exc.attempts,
            }
        },
    )


@router.get("/vision-health")
def read_vision_health() -> dict:
    return {"data": vision_health()}


@router.post("/page-recognitions")
@router.post("/recognize-page")
def recognize_one(body: dict = Body(...)) -> JSONResponse:
    page_number = body.get("pageNumber")
    image = body.get("imageBase64")
    if not page_number or not image:
        return JSONResponse(
            status_code=400,
            content={"error": {"code": "validation_error", "message": "缺少必要参数 pageNumber 或 imageBase64", "details": []}},
        )
    try:
        result = recognize_page(
            int(page_number),
            str(image),
            body.get("mimeType"),
            str(body.get("vectorTextHint") or ""),
            str(body.get("sectionHint") or ""),
            str(body.get("engine") or "") or None,
        )
    except VisionServiceError as exc:
        return _vision_error(exc)
    return JSONResponse(content={"data": {"result": result}})


@router.post("/page-recognition-batches")
@router.post("/recognize-batch")
def recognize_many(body: dict = Body(...)) -> JSONResponse:
    pages = body.get("pages")
    if not isinstance(pages, list) or not pages:
        return JSONResponse(
            status_code=400,
            content={"error": {"code": "validation_error", "message": "缺少必要参数 pages 列表", "details": []}},
        )
    try:
        payload = recognize_batch(pages)
    except VisionServiceError as exc:
        return _vision_error(exc)
    return JSONResponse(content={"data": payload})


@router.post("/page-comparisons")
@router.post("/compare-page")
def compare_page(body: dict = Body(...)) -> JSONResponse:
    page_number = body.get("pageNumber")
    if not page_number:
        return JSONResponse(
            status_code=400,
            content={"error": {"code": "validation_error", "message": "缺少参数 pageNumber", "details": []}},
        )
    if not body.get("useAiAudit"):
        return JSONResponse(
            content={"data": {"aiAudit": None}},
        )
    try:
        audit = audit_page(
            int(page_number),
            body.get("oldElements") if isinstance(body.get("oldElements"), dict) else None,
            body.get("newElements") if isinstance(body.get("newElements"), dict) else None,
            body.get("xmlSummary") if isinstance(body.get("xmlSummary"), dict) else None,
            str(body.get("engine") or "") or None,
        )
    except VisionServiceError as exc:
        return _vision_error(exc)
    return JSONResponse(content={"data": {"aiAudit": audit}})


@router.post("/page-audits")
@router.post("/one-click-page")
def one_click_page(body: dict = Body(...)) -> JSONResponse:
    """兼容入口：单页识别 + 语义核对，串联 recognize 与 audit。"""
    page_number = body.get("pageNumber")
    old_image = body.get("oldImageBase64")
    new_image = body.get("newImageBase64")
    if not page_number:
        return JSONResponse(
            status_code=400,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "缺少参数 pageNumber",
                    "details": [],
                }
            },
        )
    if not old_image and not new_image:
        return JSONResponse(
            status_code=400,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "缺少 oldImageBase64 或 newImageBase64",
                    "details": [],
                }
            },
        )
    try:
        payload = one_click_verify_page(
            int(page_number),
            str(old_image) if old_image else None,
            str(new_image) if new_image else None,
            body.get("mimeType"),
            body.get("oldElements") if isinstance(body.get("oldElements"), dict) else None,
            body.get("newElements") if isinstance(body.get("newElements"), dict) else None,
            body.get("xmlSummary") if isinstance(body.get("xmlSummary"), dict) else None,
            str(body.get("sectionHint") or ""),
            str(body.get("engine") or "") or None,
        )
    except VisionServiceError as exc:
        return _vision_error(exc)
    return JSONResponse(content={"data": payload})


@router.post("/final-verifications")
@router.post("/final-verify")
def final_verify(
    request: Request,
    body: dict = Body(...),
    session: Session = Depends(get_session),
) -> JSONResponse:
    """核心字段终验：后端矩阵、规则裁决和可选 AI 复核建议。"""
    task_id = body.get("compareTaskId")
    task = None
    if task_id is not None:
        if not isinstance(task_id, str) or not task_id:
            raise ApiError(400, "validation_error", "比对任务编号无效")
        task = get_task(session, task_id)
        if task is None:
            raise ApiError(404, "not_found", "未找到比对任务")
        if task.get("status") != "succeeded":
            raise ApiError(409, "comparison_not_ready", "比对任务尚未完成，核心字段待复核")

    if task is not None:
        identity = task.get("documentIdentity") or {}
        checks = task.get("coreChecks", [])
        policy_no = identity.get("policyNo") or identity.get("documentKey") or ""
        product_name = (task.get("coreChecksMeta") or {}).get("productName") or identity.get("displayTitle") or ""
        old_name = (task.get("oldFile") or {}).get("name") or ""
        new_name = (task.get("newFile") or {}).get("name") or ""
        document_type = task.get("documentType") or "generic_doc"
    else:
        checks = body.get("checksSnapshot")
        if not isinstance(checks, list):
            raise ApiError(400, "validation_error", "缺少 checksSnapshot 数组")
        policy_no = str(body.get("policyNo") or body.get("documentKey") or "")
        product_name = str(body.get("productName") or "")
        old_name = str(body.get("oldPdfFileName") or "")
        new_name = str(body.get("newPdfFileName") or "")
        document_type = str(body.get("documentType") or "policy_contract")

    checks = [dict(c) for c in checks if isinstance(c, dict)]
    for check in checks:
        for key in ("exempted", "exemptRuleId", "exemptRuleName", "exemptReason"):
            check.pop(key, None)
    rules = get_active_ignore_rules(session)
    filtered_checks, _, _ = apply_ignore_rules(
        rules, policy_no=policy_no, product_name=product_name,
        old_name=old_name, new_name=new_name, checks=checks,
    )
    floor = evaluate_archive_verdict_floor(
        session, compare_task_id=task_id, checks_snapshot=checks, compare_diffs_snapshot=None,
        active_ignore_rules=rules, policy_no=policy_no, product_name=product_name,
        old_name=old_name, new_name=new_name,
    )
    focus = body.get("focusFields")
    result = final_verify_with_ai(
        checks_snapshot=filtered_checks,
        focus_fields=[key for key in focus if isinstance(key, str)] if isinstance(focus, list) else None,
        document_type=document_type,
        comparison=task,
        llm_enabled=((task or {}).get("llmAssist") or {}).get("enabled", True),
        llm_assist_config=get_llm_assist_config(session, request.app.state.settings) if task else None,
        confirmed_difference=floor["floorVerdict"] == "FAIL",
    )
    try:
        from app.api.deps import get_operator
        from app.services.ai_observability_store import persist_ai_traces

        persist_ai_traces(
            session,
            list(result.get("aiCalls") or []),
            task_id=task_id if isinstance(task_id, str) and task_id else None,
            operator=get_operator(request),
        )
    except Exception:
        pass
    return JSONResponse(content={"data": {"finalVerify": result}})

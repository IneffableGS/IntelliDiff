from pathlib import Path

from fastapi import APIRouter, Body, Depends, File, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from app.api.deps import (
    get_operator,
    get_session,
    require_admin_access,
    require_reviewer_or_admin_access,
)
from app.core.config import Settings
from app.models.pdf_compare import PdfCompareTaskRow
from app.services.audit_logs import record_audit_log
from app.services.evidence_crop import crop_record_evidence
from app.services.ignore_rules import (
    apply_ignore_rules,
    get_active_ignore_rules,
    summarize_unexempted_diff_counts,
)
from app.services.records import (
    ApiError,
    assert_record_id,
    count_trashed_records,
    create_record,
    evaluate_archive_verdict_floor,
    get_record,
    get_record_round_comparison,
    list_records,
    normalize_create,
    normalize_patch,
    restore_record,
    soft_delete_record,
    update_record,
    update_record_evidence,
)
from app.services.pdf_compare.verdict_contract import verdict_rank
from app.services.report_export import (
    build_export_html,
    build_export_markdown,
    build_export_zip,
)

router = APIRouter(prefix="/verification-records")
restore_alias_router = APIRouter(prefix="/records")


@router.get("")
def list_verification_records(
    verdict: str | None = None,
    q: str | None = Query(default=None, max_length=200),
    deleted: str = Query(default="exclude"),
    latest_only: bool = Query(default=False, alias="latestOnly"),
    policy_no: str | None = Query(default=None, alias="policyNo", max_length=200),
    document_type: str | None = Query(default=None, alias="documentType", max_length=64),
    document_key: str | None = Query(default=None, alias="documentKey", max_length=255),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_session),
) -> dict:
    records, total = list_records(
        session,
        verdict=verdict,
        query=q,
        limit=limit,
        offset=offset,
        deleted=deleted,
        latest_only=latest_only,
        policy_no=policy_no,
        document_type=document_type,
        document_key=document_key,
    )
    return {
        "data": {
            "records": records,
            "total": total,
            "trashedCount": count_trashed_records(session),
        }
    }


@router.get("/{record_id}")
def read_verification_record(
    record_id: str,
    include_deleted: bool = Query(default=False, alias="includeDeleted"),
    session: Session = Depends(get_session),
) -> dict:
    assert_record_id(record_id)
    record = get_record(session, record_id, include_deleted=include_deleted)
    if record is None:
        raise ApiError(404, "not_found", "未找到指定验证记录")
    return {"data": {"record": record}}


@router.get("/{record_id}/round-diff")
def read_record_round_diff(
    record_id: str,
    session: Session = Depends(get_session),
) -> dict:
    assert_record_id(record_id)
    comparison = get_record_round_comparison(session, record_id)
    if comparison is None:
        raise ApiError(404, "not_found", "未找到指定验证记录")
    return {"data": {"comparison": comparison}}


@router.post("", status_code=201, dependencies=[Depends(require_reviewer_or_admin_access)])
def post_verification_record(
    request: Request,
    request_body: dict = Body(...),
    session: Session = Depends(get_session),
) -> JSONResponse:
    normalized = normalize_create(request_body)
    rules = get_active_ignore_rules(session)

    compare_task_id = normalized.get("compare_task_id")
    task_row = session.get(PdfCompareTaskRow, compare_task_id) if compare_task_id else None
    if compare_task_id and task_row is None:
        raise ApiError(400, "validation_error", f"关联的比对任务不存在：{compare_task_id}")

    # Always strip client-forged exemption metadata before server rules or persistence
    from app.services.records import _strip_client_exemptions

    normalized["checks_snapshot"] = _strip_client_exemptions(normalized.get("checks_snapshot"))
    if task_row is not None and isinstance(task_row.result_json, dict):
        # Authoritative server diffs override client-submitted compareDiffsSnapshot
        normalized["compare_diffs_snapshot"] = _strip_client_exemptions(
            list(task_row.result_json.get("diffs") or [])
        )
        from app.services.evidence_store import extract_v31_contract_payload

        normalized["v31_contract_json"] = extract_v31_contract_payload(
            task_row.result_json,
            owner_id=str(task_row.id),
            storage_base_dir=Path(request.app.state.settings.pdf_compare_dir),
        )
        if task_row.result_json.get("documentType") in {"policy_contract", "product_manual", "generic_doc"}:
            normalized["document_type"] = str(task_row.result_json["documentType"])
        doc_ident = task_row.result_json.get("documentIdentity")
        if isinstance(doc_ident, dict) and doc_ident.get("documentKey") and not normalized.get("document_key"):
            normalized["document_key"] = str(doc_ident["documentKey"])[:255]
    else:
        normalized["compare_diffs_snapshot"] = _strip_client_exemptions(
            normalized.get("compare_diffs_snapshot")
        )

    if rules:
        filtered_checks, filtered_diffs, _ = apply_ignore_rules(
            rules,
            policy_no=normalized.get("policy_no") or "",
            product_name=normalized.get("product_name") or "",
            old_name=normalized.get("old_pdf_file_name") or "",
            new_name=normalized.get("new_pdf_file_name") or "",
            checks=normalized.get("checks_snapshot"),
            compare_diffs=normalized.get("compare_diffs_snapshot"),
        )
        normalized["checks_snapshot"] = filtered_checks
        normalized["compare_diffs_snapshot"] = filtered_diffs
        counted = summarize_unexempted_diff_counts(filtered_checks, filtered_diffs)
        stats = dict(normalized.get("stats") or {})
        stats["exemptedCount"] = counted["exemptedCount"]
        if filtered_diffs or counted["exemptedCount"] > 0:
            stats["blockerCount"] = counted["blockerCount"]
            stats["majorCount"] = counted["majorCount"]
            stats["minorCount"] = counted["minorCount"]
            stats["diffCount"] = counted["diffCount"]
        normalized["stats"] = stats

    operator = get_operator(request, fallback=normalized.get("reviewer") or "")
    floor_check = evaluate_archive_verdict_floor(
        session,
        compare_task_id=normalized.get("compare_task_id"),
        checks_snapshot=normalized.get("checks_snapshot"),
        compare_diffs_snapshot=normalized.get("compare_diffs_snapshot"),
        active_ignore_rules=rules,
        policy_no=normalized.get("policy_no") or "",
        product_name=normalized.get("product_name") or "",
        old_name=normalized.get("old_pdf_file_name") or "",
        new_name=normalized.get("new_pdf_file_name") or "",
    )
    if verdict_rank(normalized["verdict"]) < verdict_rank(floor_check["floorVerdict"]):
        record_audit_log(
            session,
            operator=operator,
            action="VERDICT_GUARDRAIL_BLOCKED",
            target_type="verification_record",
            target_id=normalized.get("document_key") or normalized.get("policy_no") or "",
            detail={
                "requestedVerdict": normalized["verdict"],
                "authoritativeFloor": floor_check["floorVerdict"],
                "compareTaskId": normalized.get("compare_task_id"),
                "reasons": floor_check["reasons"],
            },
        )
        session.commit()
        raise ApiError(
            409,
            "verdict_guardrail_violation",
            f"裁定校验未通过：后端权威底线为 {floor_check['floorVerdict']}，禁止客户端降级提交 {normalized['verdict']}",
            floor_check["reasons"],
        )

    record = create_record(session, normalized)

    # Best-effort BBox screenshot cropping from server-stored pdf_compare PDFs
    if task_row is not None:
        settings: Settings = request.app.state.settings
        old_path = Path(task_row.old_path) if task_row.old_path else None
        new_path = Path(task_row.new_path) if task_row.new_path else None
        diffs_src = record.get("compareDiffsSnapshot") or []
        updated_checks, updated_diffs, _ = crop_record_evidence(
            settings,
            record_id=record["id"],
            old_pdf=old_path,
            new_pdf=new_path,
            checks_snapshot=record.get("checksSnapshot"),
            compare_diffs=diffs_src,
        )
        updated = update_record_evidence(
            session,
            record["id"],
            checks_snapshot=updated_checks,
            compare_diffs_snapshot=updated_diffs,
        )
        if updated is not None:
            record = updated

    record_audit_log(
        session,
        operator=operator,
        action="ARCHIVE_RECORD",
        target_type="verification_record",
        target_id=record.get("documentKey") or record["policyNo"],
        detail={
            "recordId": record["id"],
            "roundNo": record.get("roundNo", 1),
            "verdict": record["verdict"],
            "verifyEngine": record["verifyEngine"],
            "source": record["source"],
        },
    )
    return JSONResponse(status_code=201, content={"data": {"record": record}})


@router.patch("/{record_id}", dependencies=[Depends(require_reviewer_or_admin_access)])
def patch_verification_record(
    record_id: str,
    request: Request,
    request_body: dict = Body(...),
    session: Session = Depends(get_session),
) -> dict:
    assert_record_id(record_id)
    normalized = normalize_patch(request_body)
    operator = get_operator(request, fallback=str(normalized.get("reviewer") or ""))
    if "verdict" in normalized:
        existing = get_record(session, record_id, include_deleted=False)
        if existing is None:
            raise ApiError(404, "not_found", "未找到指定验证记录")
        rules = get_active_ignore_rules(session)
        floor_check = evaluate_archive_verdict_floor(
            session,
            compare_task_id=existing.get("compareTaskId"),
            checks_snapshot=existing.get("checksSnapshot"),
            compare_diffs_snapshot=existing.get("compareDiffsSnapshot"),
            active_ignore_rules=rules,
            policy_no=existing.get("policyNo") or "",
            product_name=existing.get("productName") or "",
            old_name=existing.get("oldPdfFileName") or "",
            new_name=existing.get("newPdfFileName") or "",
        )
        if verdict_rank(normalized["verdict"]) < verdict_rank(floor_check["floorVerdict"]):
            record_audit_log(
                session,
                operator=operator,
                action="VERDICT_GUARDRAIL_BLOCKED",
                target_type="verification_record",
                target_id=existing.get("policyNo") or record_id,
                detail={
                    "recordId": record_id,
                    "requestedVerdict": normalized["verdict"],
                    "authoritativeFloor": floor_check["floorVerdict"],
                    "compareTaskId": existing.get("compareTaskId"),
                    "reasons": floor_check["reasons"],
                },
            )
            session.commit()
            raise ApiError(
                409,
                "verdict_guardrail_violation",
                f"裁定校验未通过：后端权威底线为 {floor_check['floorVerdict']}，禁止修改为 {normalized['verdict']}",
                floor_check["reasons"],
            )
    record = update_record(session, record_id, normalized)
    if record is None:
        raise ApiError(404, "not_found", "未找到指定验证记录")
    record_audit_log(
        session,
        operator=operator,
        action="UPDATE_RECORD",
        target_type="verification_record",
        target_id=record["policyNo"],
        detail={
            "recordId": record["id"],
            "verdict": record["verdict"],
            "changedFields": sorted(normalized.keys()),
        },
    )
    return {"data": {"record": record}}


@router.delete("/{record_id}", dependencies=[Depends(require_admin_access)])
def remove_verification_record(
    record_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    assert_record_id(record_id)
    operator = get_operator(request)
    deleted_rec = soft_delete_record(session, record_id, deleted_by=operator)
    if deleted_rec is None:
        raise ApiError(404, "not_found", "未找到指定验证记录")
    record_audit_log(
        session,
        operator=operator,
        action="SOFT_DELETE_RECORD",
        target_type="verification_record",
        target_id=deleted_rec["policyNo"],
        detail={"recordId": record_id, "deletedBy": operator},
    )
    return {"data": {"deleted": True, "record": deleted_rec}}


def _handle_restore(record_id: str, request: Request, session: Session) -> dict:
    assert_record_id(record_id)
    operator = get_operator(request)
    restored = restore_record(session, record_id)
    if restored is None:
        raise ApiError(404, "not_found", "未找到指定验证记录")
    record_audit_log(
        session,
        operator=operator,
        action="RESTORE_RECORD",
        target_type="verification_record",
        target_id=restored["policyNo"],
        detail={"recordId": record_id, "verdict": restored["verdict"]},
    )
    return {"data": {"restored": True, "record": restored}}


@router.post("/{record_id}/restorations", dependencies=[Depends(require_admin_access)])
@router.post("/{record_id}/restore", dependencies=[Depends(require_admin_access)])
def restore_verification_record(
    record_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    return _handle_restore(record_id, request, session)


@router.post("/exports", dependencies=[Depends(require_reviewer_or_admin_access)])
@restore_alias_router.post("/export", dependencies=[Depends(require_admin_access)])
def export_records_bundle(
    request: Request,
    body: dict = Body(...),
    session: Session = Depends(get_session),
) -> Response:
    raw_ids = body.get("recordIds")
    if not isinstance(raw_ids, list) or not raw_ids:
        raise ApiError(400, "validation_error", "recordIds 不能为空")
    fmt = str(body.get("format") or "zip").strip().lower()
    if fmt not in {"zip", "html", "markdown"}:
        raise ApiError(400, "validation_error", "导出格式必须为 zip、html 或 markdown")

    records: list[dict] = []
    for raw_id in raw_ids[:100]:
        rid = str(raw_id or "").strip()
        assert_record_id(rid)
        rec = get_record(session, rid, include_deleted=True)
        if rec is not None:
            records.append(rec)
    if not records:
        raise ApiError(404, "not_found", "未找到可导出的验证记录")

    settings: Settings = request.app.state.settings
    operator = get_operator(request)
    policy_nos = [str(r.get("policyNo") or "") for r in records if r.get("policyNo")]
    target_id = ", ".join(policy_nos[:3]) if policy_nos else f"{len(records)} 份"
    if len(policy_nos) > 3:
        target_id = f"{target_id} 等 {len(records)} 份"
    record_audit_log(
        session,
        operator=operator,
        action="EXPORT_RECORDS",
        target_type="verification_record",
        target_id=target_id,
        detail={"count": len(records), "policyNos": policy_nos[:30], "format": fmt},
    )

    if fmt == "zip":
        content = build_export_zip(settings, records)
        return Response(
            content=content,
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="verification_evidence_{len(records)}.zip"'
            },
        )
    if fmt == "html":
        content = build_export_html(settings, records)
        return Response(
            content=content,
            media_type="text/html; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="verification_report_{len(records)}.html"'
            },
        )
    content = build_export_markdown(records)
    return Response(
        content=content,
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="verification_report_{len(records)}.md"'
        },
    )


@router.post("/{record_id}/evidence", dependencies=[Depends(require_reviewer_or_admin_access)])
@restore_alias_router.post("/{record_id}/evidence", dependencies=[Depends(require_reviewer_or_admin_access)])
def upload_record_evidence(
    record_id: str,
    request: Request,
    old_pdf: UploadFile | None = File(default=None),
    new_pdf: UploadFile | None = File(default=None),
    session: Session = Depends(get_session),
) -> dict:
    assert_record_id(record_id)
    record = get_record(session, record_id, include_deleted=False)
    if record is None:
        raise ApiError(404, "not_found", "未找到指定验证记录")
    from app.services.upload_guard import DEFAULT_EVIDENCE_MAX_BYTES, read_bounded_pdf_upload

    old_bytes = read_bounded_pdf_upload(old_pdf, label="基准证据 PDF", max_bytes=DEFAULT_EVIDENCE_MAX_BYTES)
    new_bytes = read_bounded_pdf_upload(new_pdf, label="目标证据 PDF", max_bytes=DEFAULT_EVIDENCE_MAX_BYTES)
    if not old_bytes and not new_bytes:
        raise ApiError(400, "validation_error", "至少需要提供一侧 PDF 文件")
    settings: Settings = request.app.state.settings
    updated_checks, updated_diffs, crops = crop_record_evidence(
        settings,
        record_id=record_id,
        old_pdf=old_bytes,
        new_pdf=new_bytes,
        checks_snapshot=record.get("checksSnapshot"),
        compare_diffs=record.get("compareDiffsSnapshot"),
    )
    updated = update_record_evidence(
        session,
        record_id,
        checks_snapshot=updated_checks,
        compare_diffs_snapshot=updated_diffs,
    )
    return {"data": {"record": updated or record, "croppedCount": crops}}


@restore_alias_router.post("/{record_id}/restore", dependencies=[Depends(require_admin_access)])
def restore_record_alias(
    record_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    return _handle_restore(record_id, request, session)

import copy
import re
import secrets
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.pdf_compare import PdfCompareTaskRow
from app.models.records import VerificationRecordRow
from app.services.final_verdict import (
    alert_level_for_verdict,
    evaluate_final_verdict,
    normalize_verdict,
)
from app.services.pdf_compare.verdict_contract import verdict_rank

VERDICTS = ("PASS", "FAIL", "REVIEW_REQUIRED", "INCOMPLETE", "PENDING_RETEST")
MODES = ("THREE_WAY_REAL", "OLD_PDF_ONLY", "NEW_PDF_ONLY", "DEMO_BASELINE")
SOURCES = ("MANUAL", "BATCH_S3")
VERIFY_ENGINES = ("ai_final", "rule_fallback", "local_ocr_preview")
DELETED_FILTERS = ("exclude", "only", "all")
STATUSES = (
    "MATCH",
    "OLD_MATCH_XML_ONLY",
    "NEW_MATCH_XML_ONLY",
    "NEW_PLATFORM_ERR",
    "OLD_PLATFORM_DIFF",
    "BOTH_DIFF",
    "XML_ONLY",
)
RECORD_ID = re.compile(r"^VR-\d{8}-[0-9A-F]{4,12}$")

SHORT = 200
NOTES = 4000
SNAPSHOT_ROWS = 500
SNAPSHOT_CELL = 2000
SUMMARY_ITEMS = 50
SUMMARY_ITEM = 1000
MODELS = 20


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str, details: list[str] | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or []


def _clip(value: object, limit: int) -> str:
    if value is None:
        return ""
    return str(value)[:limit]


def _nonneg(value: object) -> int:
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0
    return number if number > 0 else 0


def _string_list(value: object, max_items: int, max_len: int) -> list[str]:
    if not isinstance(value, list):
        return []
    items: list[str] = []
    for entry in value:
        if not isinstance(entry, str) or entry.strip() == "":
            continue
        items.append(entry[:max_len])
        if len(items) >= max_items:
            break
    return items


def _stats(value: object) -> dict[str, int]:
    raw = value if isinstance(value, dict) else {}
    keys = (
        "totalChecks",
        "matchedCount",
        "diffCount",
        "blockerCount",
        "majorCount",
        "minorCount",
        "exemptedCount",
        "recognizedPages",
        "totalPages",
    )
    return {key: _nonneg(raw.get(key)) for key in keys}


def _checks(value: object) -> list[dict]:
    if not isinstance(value, list):
        return []
    rows: list[dict] = []
    for entry in value:
        if not isinstance(entry, dict):
            continue
        status = entry.get("status")
        item: dict = {
            "fieldKey": _clip(entry.get("fieldKey"), SHORT),
            "fieldLabel": _clip(entry.get("fieldLabel"), SHORT),
            "xmlValue": _clip(entry.get("xmlValue"), SNAPSHOT_CELL),
            "oldPdfValue": _clip(entry.get("oldPdfValue"), SNAPSHOT_CELL),
            "newPdfValue": _clip(entry.get("newPdfValue"), SNAPSHOT_CELL),
            "status": status if isinstance(status, str) and status in STATUSES else "XML_ONLY",
            "note": _clip(entry.get("note"), SNAPSHOT_CELL),
        }
        if entry.get("oldPage") is not None:
            item["oldPage"] = _nonneg(entry.get("oldPage"))
        if entry.get("newPage") is not None:
            item["newPage"] = _nonneg(entry.get("newPage"))
        if isinstance(entry.get("oldBBox"), dict):
            item["oldBBox"] = entry["oldBBox"]
        if isinstance(entry.get("newBBox"), dict):
            item["newBBox"] = entry["newBBox"]
        if bool(entry.get("exempted")):
            item["exempted"] = True
            if entry.get("exemptRuleId"):
                item["exemptRuleId"] = _clip(entry.get("exemptRuleId"), 64)
            if entry.get("exemptRuleName"):
                item["exemptRuleName"] = _clip(entry.get("exemptRuleName"), SHORT)
            if entry.get("exemptReason"):
                item["exemptReason"] = _clip(entry.get("exemptReason"), 500)
        if isinstance(entry.get("evidenceOldPath"), str) and entry.get("evidenceOldPath"):
            item["evidenceOldPath"] = _clip(entry["evidenceOldPath"], 300)
        if isinstance(entry.get("evidenceNewPath"), str) and entry.get("evidenceNewPath"):
            item["evidenceNewPath"] = _clip(entry["evidenceNewPath"], 300)
        rows.append(item)
        if len(rows) >= SNAPSHOT_ROWS:
            break
    return rows


def _compare_diffs(value: object) -> list[dict]:
    if not isinstance(value, list):
        return []
    rows: list[dict] = []
    for entry in value:
        if not isinstance(entry, dict):
            continue
        item: dict = {
            "id": _clip(entry.get("id"), 64),
            "diffType": _clip(entry.get("diffType") or "text", 32),
            "risk": _clip(entry.get("risk") or "low", 16),
            "confidence": entry.get("confidence"),
            "needsReview": bool(entry.get("needsReview", True)),
            "oldPage": entry.get("oldPage"),
            "newPage": entry.get("newPage"),
            "fieldKey": _clip(entry.get("fieldKey"), SHORT),
            "fieldLabel": _clip(entry.get("fieldLabel"), SHORT),
            "oldText": _clip(entry.get("oldText"), SNAPSHOT_CELL),
            "newText": _clip(entry.get("newText"), SNAPSHOT_CELL),
            "method": _clip(entry.get("method"), 64),
        }
        if isinstance(entry.get("oldBBox"), dict):
            item["oldBBox"] = entry["oldBBox"]
        if isinstance(entry.get("newBBox"), dict):
            item["newBBox"] = entry["newBBox"]
        if isinstance(entry.get("oldBBoxPdf"), dict):
            item["oldBBoxPdf"] = entry["oldBBoxPdf"]
        if isinstance(entry.get("newBBoxPdf"), dict):
            item["newBBoxPdf"] = entry["newBBoxPdf"]
        if isinstance(entry.get("evidence"), dict):
            item["evidence"] = entry["evidence"]
        if isinstance(entry.get("evidenceIds"), list):
            item["evidenceIds"] = [
                _clip(eid, 64) for eid in entry["evidenceIds"][:24] if isinstance(eid, str) and eid
            ]
        if isinstance(entry.get("detectionConfidence"), dict):
            item["detectionConfidence"] = entry["detectionConfidence"]
        if isinstance(entry.get("alignmentConfidence"), dict):
            item["alignmentConfidence"] = entry["alignmentConfidence"]
        if isinstance(entry.get("semanticOverlay"), dict):
            item["semanticOverlay"] = entry["semanticOverlay"]
        if bool(entry.get("exempted")):
            item["exempted"] = True
            if entry.get("exemptRuleId"):
                item["exemptRuleId"] = _clip(entry.get("exemptRuleId"), 64)
            if entry.get("exemptRuleName"):
                item["exemptRuleName"] = _clip(entry.get("exemptRuleName"), SHORT)
            if entry.get("exemptReason"):
                item["exemptReason"] = _clip(entry.get("exemptReason"), 500)
        if isinstance(entry.get("evidenceOldPath"), str) and entry.get("evidenceOldPath"):
            item["evidenceOldPath"] = _clip(entry.get("evidenceOldPath"), 300)
        if isinstance(entry.get("evidenceNewPath"), str) and entry.get("evidenceNewPath"):
            item["evidenceNewPath"] = _clip(entry.get("evidenceNewPath"), 300)
        rows.append(item)
        if len(rows) >= SNAPSHOT_ROWS:
            break
    return rows


def normalize_create(payload: object) -> dict:
    if not isinstance(payload, dict):
        raise ApiError(400, "validation_error", "请求参数不合法", ["请求体必须为 JSON 对象"])
    errors: list[str] = []
    document_type = _clip(payload.get("documentType") or "policy_contract", 64).strip() or "policy_contract"
    if document_type not in {"policy_contract", "product_manual", "generic_doc"}:
        errors.append("documentType 必须为 policy_contract / product_manual / generic_doc 之一")
    raw_policy_no = _clip(payload.get("policyNo"), SHORT).strip()
    raw_doc_key = _clip(payload.get("documentKey"), 255).strip()
    document_key = raw_doc_key or raw_policy_no
    policy_no = raw_policy_no or (raw_doc_key[:SHORT] if document_type == "policy_contract" else "")
    if not policy_no and not document_key:
        errors.append("policyNo 或 documentKey 不能同时为空")
    verdict = payload.get("verdict")
    if verdict not in VERDICTS:
        errors.append(f"verdict 必须为 {' / '.join(VERDICTS)} 之一")
    mode = payload.get("mode")
    if mode not in MODES:
        errors.append(f"mode 必须为 {' / '.join(MODES)} 之一")
    if errors:
        raise ApiError(400, "validation_error", f"请求参数不合法：{'；'.join(errors)}", errors)
    reviewer = _clip(payload.get("reviewer"), SHORT).strip() or "质检工程师"
    source = payload.get("source", "MANUAL")
    if source not in SOURCES:
        errors.append(f"source 必须为 {' / '.join(SOURCES)} 之一")
        raise ApiError(400, "validation_error", f"请求参数不合法：{'；'.join(errors)}", errors)
    batch_item_id = payload.get("batchItemId")
    if batch_item_id is not None and not isinstance(batch_item_id, str):
        raise ApiError(400, "validation_error", "请求参数不合法", ["batchItemId 必须为字符串"])
    vision_models = _string_list(payload.get("visionModelsUsed"), MODELS, SHORT)
    raw_engine = payload.get("verifyEngine")
    if isinstance(raw_engine, str) and raw_engine.strip():
        verify_engine = raw_engine.strip()
        if verify_engine not in VERIFY_ENGINES:
            raise ApiError(
                400,
                "validation_error",
                f"verifyEngine 必须为 {' / '.join(VERIFY_ENGINES)} 之一",
            )
    else:
        verify_engine = "ai_final" if "AI 基座终验" in vision_models else "rule_fallback"
    return {
        "policy_no": policy_no,
        "document_type": document_type,
        "document_key": document_key,
        "prt_no": _clip(payload.get("prtNo"), SHORT),
        "product_name": _clip(payload.get("productName"), SHORT),
        "applicant_name": _clip(payload.get("applicantName"), SHORT),
        "mode": mode,
        "xml_file_name": _clip(payload.get("xmlFileName"), SHORT),
        "old_pdf_file_name": _clip(payload.get("oldPdfFileName"), SHORT),
        "old_pdf_page_count": _nonneg(payload.get("oldPdfPageCount")),
        "new_pdf_file_name": _clip(payload.get("newPdfFileName"), SHORT),
        "new_pdf_page_count": _nonneg(payload.get("newPdfPageCount")),
        "verdict": verdict,
        "reviewer": reviewer,
        "notes": _clip(payload.get("notes"), NOTES),
        "source": source,
        "batch_item_id": _clip(batch_item_id, 32) if batch_item_id else None,
        "verify_engine": verify_engine,
        "compare_task_id": _clip(payload.get("compareTaskId"), 32) or None,
        "compare_diffs_snapshot": _compare_diffs(
            payload.get("compareDiffsSnapshot")
            if payload.get("compareDiffsSnapshot") is not None
            else payload.get("compareDiffs")
        ),
        "stats": _stats(payload.get("stats")),
        "vision_models_used": vision_models,
        "checks_snapshot": _checks(payload.get("checksSnapshot")),
        "top_diffs_summary": _string_list(payload.get("topDiffsSummary"), SUMMARY_ITEMS, SUMMARY_ITEM),
    }


def normalize_patch(payload: object) -> dict:
    if not isinstance(payload, dict):
        raise ApiError(400, "validation_error", "请求参数不合法", ["请求体必须为 JSON 对象"])
    errors: list[str] = []
    patch: dict = {}
    if "verdict" in payload:
        if payload["verdict"] not in VERDICTS:
            errors.append(f"verdict 必须为 {' / '.join(VERDICTS)} 之一")
        else:
            patch["verdict"] = payload["verdict"]
    if "reviewer" in payload:
        if not isinstance(payload["reviewer"], str):
            errors.append("reviewer 必须为字符串")
        else:
            patch["reviewer"] = payload["reviewer"][:SHORT]
    if "notes" in payload:
        if not isinstance(payload["notes"], str):
            errors.append("notes 必须为字符串")
        else:
            patch["notes"] = payload["notes"][:NOTES]
    if errors:
        raise ApiError(400, "validation_error", f"请求参数不合法：{'；'.join(errors)}", errors)
    if not patch:
        raise ApiError(400, "validation_error", "请求参数不合法", ["至少需要提供 verdict、reviewer 或 notes 之一"])
    return patch


def assert_record_id(record_id: str) -> None:
    if not RECORD_ID.match(record_id):
        raise ApiError(400, "validation_error", "记录编号格式不正确")


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _resolved_verify_engine(row: VerificationRecordRow) -> str:
    stored = getattr(row, "verify_engine", None) or "rule_fallback"
    models = row.vision_models_used or []
    if stored == "rule_fallback" and "AI 基座终验" in models:
        return "ai_final"
    return stored if stored in VERIFY_ENGINES else "rule_fallback"


def to_api(row: VerificationRecordRow) -> dict:
    deleted_at = getattr(row, "deleted_at", None)
    v31 = getattr(row, "v31_contract_json", None)
    has_v31 = isinstance(v31, dict) and bool(v31)
    cov_comp = v31.get("coverageCompleteness") if has_v31 else None
    return {
        "id": row.id,
        "createdAt": _iso(row.created_at),
        "updatedAt": _iso(row.updated_at),
        "policyNo": row.policy_no,
        "documentType": getattr(row, "document_type", None) or "policy_contract",
        "documentKey": getattr(row, "document_key", None) or row.policy_no,
        "prtNo": row.prt_no,
        "productName": row.product_name,
        "applicantName": row.applicant_name,
        "mode": row.mode,
        "xmlFileName": row.xml_file_name,
        "oldPdfFileName": row.old_pdf_file_name,
        "oldPdfPageCount": row.old_pdf_page_count,
        "newPdfFileName": row.new_pdf_file_name,
        "newPdfPageCount": row.new_pdf_page_count,
        "verdict": row.verdict,
        "finalVerdict": normalize_verdict(row.verdict),
        "alertLevel": alert_level_for_verdict(row.verdict),
        "reviewer": row.reviewer,
        "notes": row.notes,
        "source": getattr(row, "source", None) or "MANUAL",
        "batchItemId": getattr(row, "batch_item_id", None),
        "verifyEngine": _resolved_verify_engine(row),
        "deletedAt": _iso(deleted_at),
        "deletedBy": getattr(row, "deleted_by", None) or None,
        "roundNo": int(getattr(row, "round_no", None) or 1),
        "previousRecordId": getattr(row, "previous_record_id", None) or None,
        "compareTaskId": getattr(row, "compare_task_id", None) or None,
        "compareDiffsSnapshot": list(getattr(row, "compare_diffs_snapshot", None) or []),
        "stats": row.stats,
        "visionModelsUsed": row.vision_models_used,
        "checksSnapshot": row.checks_snapshot,
        "topDiffsSummary": row.top_diffs_summary,
        # ADR-04 Engine v3.1 3-layer archival contract (legacy records never fabricate coverage)
        "legacyFallback": not has_v31,
        "coverageStatus": "collected" if cov_comp is not None else "historical_uncollected",
        "differenceEvents": list(v31.get("differenceEvents") or []) if has_v31 else None,
        "diffCards": list(v31.get("diffCards") or []) if has_v31 else None,
        "coverageCompleteness": cov_comp,
        "layoutHealth": v31.get("layoutHealth") if has_v31 else None,
        "unresolvedConflicts": list(v31.get("unresolvedConflicts") or []) if has_v31 else None,
        "evidenceRelations": v31.get("evidenceRelations") if has_v31 else None,
        "evidenceRelationsCount": int(v31.get("evidenceRelationsCount") or 0) if has_v31 else None,
        "evidenceRelationsRef": v31.get("evidenceRelationsRef") if has_v31 else None,
        "rawEvidences": v31.get("rawEvidences") if has_v31 else None,
        "rawEvidencesCount": int(v31.get("rawEvidencesCount") or 0) if has_v31 else None,
        "rawEvidencesRef": v31.get("rawEvidencesRef") if has_v31 else None,
        "coverageContractVersion": v31.get("coverageContractVersion") if has_v31 else None,
        "irSchemaVersion": v31.get("irSchemaVersion") if has_v31 else None,
        "engineVersion": v31.get("engineVersion") if has_v31 else None,
        "buildIdentity": v31.get("buildIdentity") if has_v31 else None,
    }


def _new_id(existing: set[str], now: datetime) -> str:
    date_part = now.astimezone(timezone.utc).strftime("%Y%m%d")
    while True:
        record_id = f"VR-{date_part}-{secrets.token_hex(3).upper()}"
        if record_id not in existing:
            return record_id


def _generate_unique_record_id(session: Session, now: datetime) -> str:
    """O(1) collision-safe record ID generator (eliminates full-table ID scan in create_record, Track R1)."""
    prefix = f"VR-{now:%Y%m%d}-"
    for _ in range(8):
        candidate = f"{prefix}{secrets.token_hex(4).upper()}"
        if session.get(VerificationRecordRow, candidate) is None:
            return candidate
    return f"{prefix}{secrets.token_hex(6).upper()}"


def create_record(session: Session, payload: dict) -> dict:
    from sqlalchemy.exc import IntegrityError

    now = datetime.now(timezone.utc)
    policy_no = str(payload.get("policy_no") or "").strip()
    doc_type = str(payload.get("document_type") or "policy_contract").strip() or "policy_contract"
    doc_key = str(payload.get("document_key") or policy_no).strip()
    if doc_type == "policy_contract":
        chain_cond = (VerificationRecordRow.document_type == "policy_contract") & or_(
            VerificationRecordRow.document_key == doc_key,
            VerificationRecordRow.policy_no == policy_no,
        )
    else:
        chain_cond = (
            (VerificationRecordRow.document_type == doc_type)
            & (VerificationRecordRow.document_key == doc_key)
        )

    bind = session.get_bind()
    is_mysql = bind is not None and bind.dialect.name == "mysql"
    last_err: Exception | None = None
    for _attempt in range(5):
        prev_stmt = (
            select(VerificationRecordRow.id, VerificationRecordRow.round_no)
            .where(
                chain_cond,
                VerificationRecordRow.deleted_at.is_(None),
            )
            .order_by(
                VerificationRecordRow.round_no.desc(),
                VerificationRecordRow.created_at.desc(),
                VerificationRecordRow.id.desc(),
            )
            .limit(1)
        )
        if is_mysql:
            prev_stmt = prev_stmt.with_for_update()
        prev_pair = session.execute(prev_stmt).first()
        round_no = (int(prev_pair[1] or 1) + 1) if prev_pair is not None else 1
        previous_record_id = str(prev_pair[0]) if prev_pair is not None else None
        row = VerificationRecordRow(
            id=_generate_unique_record_id(session, now),
            created_at=now,
            updated_at=now,
            round_no=round_no,
            previous_record_id=previous_record_id,
            **payload,
        )
        try:
            with session.begin_nested():
                session.add(row)
                session.flush()
            return to_api(row)
        except IntegrityError as exc:
            last_err = exc
            continue
    raise ApiError(409, "record_conflict", f"归档并发冲突，请重试（{type(last_err).__name__}）")


def update_record_evidence(
    session: Session,
    record_id: str,
    *,
    checks_snapshot: list[dict],
    compare_diffs_snapshot: list[dict],
) -> dict | None:
    row = session.get(VerificationRecordRow, record_id)
    if row is None:
        return None
    row.checks_snapshot = _checks(checks_snapshot)
    row.compare_diffs_snapshot = _compare_diffs(compare_diffs_snapshot)
    row.updated_at = datetime.now(timezone.utc)
    session.flush()
    return to_api(row)


def count_trashed_records(session: Session) -> int:
    return int(
        session.scalar(
            select(func.count())
            .select_from(VerificationRecordRow)
            .where(VerificationRecordRow.deleted_at.is_not(None))
        )
        or 0
    )


def list_records(
    session: Session,
    *,
    verdict: str | None,
    query: str | None,
    limit: int,
    offset: int,
    deleted: str = "exclude",
    latest_only: bool = False,
    policy_no: str | None = None,
    document_type: str | None = None,
    document_key: str | None = None,
) -> tuple[list[dict], int]:
    if verdict and verdict != "ALL" and verdict not in VERDICTS:
        raise ApiError(400, "validation_error", f"verdict 筛选必须为 ALL 或 {' / '.join(VERDICTS)}")
    if deleted not in DELETED_FILTERS:
        raise ApiError(400, "validation_error", f"deleted 筛选必须为 {' / '.join(DELETED_FILTERS)}")
    stmt = select(VerificationRecordRow)
    if deleted == "exclude":
        stmt = stmt.where(VerificationRecordRow.deleted_at.is_(None))
    elif deleted == "only":
        stmt = stmt.where(VerificationRecordRow.deleted_at.is_not(None))
    if policy_no and policy_no.strip():
        stmt = stmt.where(VerificationRecordRow.policy_no == policy_no.strip())
    if document_type and document_type != "ALL" and document_type.strip():
        stmt = stmt.where(VerificationRecordRow.document_type == document_type.strip())
    if document_key and document_key.strip():
        dk = document_key.strip()
        stmt = stmt.where(or_(VerificationRecordRow.document_key == dk, VerificationRecordRow.policy_no == dk))
    if latest_only:
        scope_stmt = select(
            VerificationRecordRow.id.label("rid"),
            func.row_number()
            .over(
                partition_by=(
                    VerificationRecordRow.document_type,
                    func.coalesce(
                        func.nullif(VerificationRecordRow.document_key, ""),
                        VerificationRecordRow.policy_no,
                    ),
                ),
                order_by=(
                    VerificationRecordRow.round_no.desc(),
                    VerificationRecordRow.created_at.desc(),
                    VerificationRecordRow.id.desc(),
                ),
            )
            .label("rn"),
        )
        if deleted == "exclude":
            scope_stmt = scope_stmt.where(VerificationRecordRow.deleted_at.is_(None))
        elif deleted == "only":
            scope_stmt = scope_stmt.where(VerificationRecordRow.deleted_at.is_not(None))
        if policy_no and policy_no.strip():
            scope_stmt = scope_stmt.where(VerificationRecordRow.policy_no == policy_no.strip())
        if document_type and document_type != "ALL" and document_type.strip():
            scope_stmt = scope_stmt.where(VerificationRecordRow.document_type == document_type.strip())
        if document_key and document_key.strip():
            dk = document_key.strip()
            scope_stmt = scope_stmt.where(
                or_(VerificationRecordRow.document_key == dk, VerificationRecordRow.policy_no == dk)
            )
        ranked = scope_stmt.subquery()
        latest_ids = select(ranked.c.rid).where(ranked.c.rn == 1)
        stmt = stmt.where(VerificationRecordRow.id.in_(latest_ids))
    if verdict and verdict != "ALL":
        stmt = stmt.where(VerificationRecordRow.verdict == verdict)
    if query:
        needle = f"%{query.strip().lower()}%"
        stmt = stmt.where(
            or_(
                VerificationRecordRow.id.ilike(needle),
                VerificationRecordRow.policy_no.ilike(needle),
                VerificationRecordRow.document_key.ilike(needle),
                VerificationRecordRow.document_type.ilike(needle),
                VerificationRecordRow.prt_no.ilike(needle),
                VerificationRecordRow.product_name.ilike(needle),
                VerificationRecordRow.applicant_name.ilike(needle),
                VerificationRecordRow.xml_file_name.ilike(needle),
                VerificationRecordRow.old_pdf_file_name.ilike(needle),
                VerificationRecordRow.new_pdf_file_name.ilike(needle),
                VerificationRecordRow.reviewer.ilike(needle),
                VerificationRecordRow.notes.ilike(needle),
            )
        )
    total = int(session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    # Two-phase ID-first pagination: sorts only compact PK + created_at (never multi-MB JSON
    # columns), eliminating MySQL 8.0 errno 1038 (Out of sort memory) on large ledger rows.
    filtered_ids_subq = stmt.with_only_columns(
        VerificationRecordRow.id,
        VerificationRecordRow.created_at,
    )
    page_ids = list(
        session.scalars(
            filtered_ids_subq.order_by(
                VerificationRecordRow.created_at.desc(),
                VerificationRecordRow.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        ).all()
    )
    if not page_ids:
        return [], total
    rows_by_id = {
        row.id: row
        for row in session.scalars(
            select(VerificationRecordRow).where(VerificationRecordRow.id.in_(page_ids))
        ).all()
    }
    ordered_rows = [rows_by_id[rid] for rid in page_ids if rid in rows_by_id]
    return [to_api(row) for row in ordered_rows], total


def _extract_defect_signatures(
    checks: list[dict] | None,
    compare_diffs: list[dict] | None,
) -> tuple[dict[str, dict], dict[str, dict]]:
    """Return (active_sigs, exempted_sigs) keyed by deterministic defect signature."""
    active: dict[str, dict] = {}
    exempted: dict[str, dict] = {}
    non_blocking = {"MATCH", "OLD_MATCH_XML_ONLY", "NEW_MATCH_XML_ONLY", "XML_ONLY"}
    for chk in checks or []:
        if not isinstance(chk, dict):
            continue
        status = str(chk.get("status") or "")
        if status in non_blocking:
            continue
        fk = str(chk.get("fieldKey") or chk.get("fieldLabel") or "field").strip()
        sig = f"field:{fk}"
        entry = {
            "signature": sig,
            "kind": "field",
            "fieldKey": fk,
            "label": str(chk.get("fieldLabel") or fk),
            "oldValue": str(chk.get("oldPdfValue") or ""),
            "newValue": str(chk.get("newPdfValue") or ""),
            "status": status,
            "exemptRuleName": str(chk.get("exemptRuleName") or ""),
            "exemptReason": str(chk.get("exemptReason") or ""),
        }
        if bool(chk.get("exempted")):
            exempted[sig] = entry
        else:
            active[sig] = entry
    for diff in compare_diffs or []:
        if not isinstance(diff, dict):
            continue
        dtype = str(diff.get("diffType") or "text")
        opage = diff.get("oldPage") or "-"
        npage = diff.get("newPage") or "-"
        otext = str(diff.get("oldText") or "")[:40]
        ntext = str(diff.get("newText") or "")[:40]
        sig = f"diff:{dtype}:{opage}:{npage}:{otext}|{ntext}"
        entry = {
            "signature": sig,
            "kind": "compare_diff",
            "fieldKey": str(diff.get("fieldKey") or diff.get("id") or dtype),
            "label": str(diff.get("fieldLabel") or f"{dtype} (旧P.{opage}/新P.{npage})"),
            "oldValue": otext,
            "newValue": ntext,
            "status": str(diff.get("risk") or "low"),
            "exemptRuleName": str(diff.get("exemptRuleName") or ""),
            "exemptReason": str(diff.get("exemptReason") or ""),
        }
        if bool(diff.get("exempted")):
            exempted[sig] = entry
        else:
            active[sig] = entry
    return active, exempted


def get_record_round_comparison(session: Session, record_id: str) -> dict | None:
    row = session.get(VerificationRecordRow, record_id)
    if row is None or getattr(row, "deleted_at", None) is not None:
        return None
    doc_type = getattr(row, "document_type", None) or "policy_contract"
    doc_key = getattr(row, "document_key", None) or row.policy_no
    if doc_type == "policy_contract":
        chain_cond = (VerificationRecordRow.document_type == "policy_contract") & or_(
            VerificationRecordRow.document_key == doc_key,
            VerificationRecordRow.policy_no == row.policy_no,
        )
    else:
        chain_cond = (
            (VerificationRecordRow.document_type == doc_type)
            & (VerificationRecordRow.document_key == doc_key)
        )
    # Two-phase ID-first sort: avoids MySQL 8.0 errno 1038 (Out of sort memory)
    # when sorting verification_records rows that contain multi-MB JSON snapshots.
    history_meta = list(
        session.execute(
            select(
                VerificationRecordRow.id,
                VerificationRecordRow.round_no,
                VerificationRecordRow.previous_record_id,
                VerificationRecordRow.verdict,
                VerificationRecordRow.source,
                VerificationRecordRow.verify_engine,
                VerificationRecordRow.reviewer,
                VerificationRecordRow.created_at,
                VerificationRecordRow.vision_models_used,
            )
            .where(
                chain_cond,
                VerificationRecordRow.deleted_at.is_(None),
            )
            .order_by(
                VerificationRecordRow.round_no.asc(),
                VerificationRecordRow.created_at.asc(),
                VerificationRecordRow.id.asc(),
            )
        ).all()
    )
    history_ids = [str(m.id) for m in history_meta]
    stats_by_id: dict[str, dict] = {}
    if history_ids:
        for rid, st in session.execute(
            select(VerificationRecordRow.id, VerificationRecordRow.stats).where(
                VerificationRecordRow.id.in_(history_ids)
            )
        ).all():
            stats_by_id[str(rid)] = st if isinstance(st, dict) else {}
    history_rounds = [
        {
            "id": str(m.id),
            "roundNo": int(m.round_no or 1),
            "previousRecordId": m.previous_record_id,
            "verdict": m.verdict,
            "source": m.source or "MANUAL",
            "verifyEngine": (
                str(m.verify_engine).strip()
                if str(m.verify_engine or "").strip()
                else ("vision_model" if (m.vision_models_used or []) else "rule_fallback")
            ),
            "reviewer": m.reviewer,
            "createdAt": _iso(m.created_at),
            "stats": stats_by_id.get(str(m.id), {}),
        }
        for m in history_meta
    ]

    prev_row: VerificationRecordRow | None = None
    prev_id = getattr(row, "previous_record_id", None)
    if prev_id:
        candidate = session.get(VerificationRecordRow, prev_id)
        if candidate is not None and getattr(candidate, "deleted_at", None) is None:
            prev_row = candidate
    if prev_row is None:
        idx = next((i for i, rid in enumerate(history_ids) if rid == row.id), -1)
        if idx > 0:
            prev_row = session.get(VerificationRecordRow, history_ids[idx - 1])

    curr_active, curr_exempted = _extract_defect_signatures(
        row.checks_snapshot, getattr(row, "compare_diffs_snapshot", None)
    )
    if prev_row is None:
        return {
            "recordId": row.id,
            "policyNo": row.policy_no,
            "documentType": doc_type,
            "documentKey": doc_key,
            "roundNo": int(getattr(row, "round_no", None) or 1),
            "previousRecordId": None,
            "previousRoundNo": None,
            "historyRounds": history_rounds,
            "fixed": [],
            "persisting": list(curr_active.values()),
            "new": [],
            "exempted": list(curr_exempted.values()),
        }

    prev_active, _ = _extract_defect_signatures(
        prev_row.checks_snapshot, getattr(prev_row, "compare_diffs_snapshot", None)
    )
    fixed = [
        item
        for sig, item in prev_active.items()
        if sig not in curr_active and sig not in curr_exempted
    ]
    persisting = [item for sig, item in curr_active.items() if sig in prev_active]
    new = [item for sig, item in curr_active.items() if sig not in prev_active]
    return {
        "recordId": row.id,
        "policyNo": row.policy_no,
        "documentType": doc_type,
        "documentKey": doc_key,
        "roundNo": int(getattr(row, "round_no", None) or 1),
        "previousRecordId": prev_row.id,
        "previousRoundNo": int(getattr(prev_row, "round_no", None) or 1),
        "historyRounds": history_rounds,
        "fixed": fixed,
        "persisting": persisting,
        "new": new,
        "exempted": list(curr_exempted.values()),
    }


def get_record(
    session: Session,
    record_id: str,
    *,
    include_deleted: bool = False,
) -> dict | None:
    row = session.get(VerificationRecordRow, record_id)
    if row is None:
        return None
    if not include_deleted and getattr(row, "deleted_at", None) is not None:
        return None
    return to_api(row)


def update_record(session: Session, record_id: str, patch: dict) -> dict | None:
    row = session.get(VerificationRecordRow, record_id)
    if row is None or getattr(row, "deleted_at", None) is not None:
        return None
    for key, value in patch.items():
        setattr(row, key, value)
    row.updated_at = datetime.now(timezone.utc)
    session.flush()
    return to_api(row)


def soft_delete_record(
    session: Session,
    record_id: str,
    *,
    deleted_by: str = "未署名复核人",
) -> dict | None:
    row = session.get(VerificationRecordRow, record_id)
    if row is None or getattr(row, "deleted_at", None) is not None:
        return None
    now = datetime.now(timezone.utc)
    row.deleted_at = now
    row.deleted_by = _clip(deleted_by, SHORT).strip() or "未署名复核人"
    row.updated_at = now
    session.flush()
    return to_api(row)


def restore_record(session: Session, record_id: str) -> dict | None:
    row = session.get(VerificationRecordRow, record_id)
    if row is None:
        return None
    row.deleted_at = None
    row.deleted_by = None
    row.updated_at = datetime.now(timezone.utc)
    session.flush()
    return to_api(row)


def _strip_client_exemptions(entries: list[dict] | None) -> list[dict]:
    cleaned: list[dict] = []
    for raw in entries or []:
        if not isinstance(raw, dict):
            continue
        item = copy.deepcopy(raw)
        for key in ("exempted", "exemptRuleId", "exemptRuleName", "exemptReason"):
            item.pop(key, None)
        cleaned.append(item)
    return cleaned


def evaluate_archive_verdict_floor(
    session: Session,
    *,
    compare_task_id: str | None,
    checks_snapshot: list[dict] | None,
    compare_diffs_snapshot: list[dict] | None,
    active_ignore_rules: list | None,
    policy_no: str,
    product_name: str,
    old_name: str,
    new_name: str,
) -> dict[str, Any]:
    """Compute authoritative minimum verdict floor via the single `final_verdict.py` engine."""
    rules = list(active_ignore_rules or [])
    clean_checks = _strip_client_exemptions(checks_snapshot)
    clean_diffs = _strip_client_exemptions(compare_diffs_snapshot)
    if rules:
        from app.services.ignore_rules import apply_ignore_rules

        clean_checks, clean_diffs, _ = apply_ignore_rules(
            rules,
            policy_no=policy_no,
            product_name=product_name,
            old_name=old_name,
            new_name=new_name,
            checks=clean_checks,
            compare_diffs=clean_diffs,
        )

    task_row = session.get(PdfCompareTaskRow, compare_task_id) if compare_task_id else None
    if task_row is None:
        unified = evaluate_final_verdict(
            checks_snapshot=clean_checks,
            compare_diffs=clean_diffs,
            trust_informational=False,
            source_label="归档差异快照",
        )
    else:
        res = task_row.result_json if isinstance(task_row.result_json, dict) else {}
        task_diffs = _strip_client_exemptions(list(res.get("diffs") or []))
        if rules and task_diffs:
            from app.services.ignore_rules import apply_ignore_rules

            _, task_diffs, _ = apply_ignore_rules(
                rules,
                policy_no=policy_no,
                product_name=product_name,
                old_name=old_name,
                new_name=new_name,
                compare_diffs=task_diffs,
            )
        engine_v = str(task_row.verdict or res.get("verdict") or "无法判定")
        unified = evaluate_final_verdict(
            checks_snapshot=clean_checks,
            compare_result=res,
            compare_diffs=task_diffs,
            engine_verdict=engine_v,
            task_status=str(task_row.status or ""),
            trust_informational=True,
            source_label=f"比对任务 {compare_task_id}",
        )

    return {
        "floorVerdict": unified["finalVerdict"],
        "coreFieldVerdict": unified["coreFieldVerdict"],
        "documentVerdict": unified["documentVerdict"],
        "finalVerdict": unified["finalVerdict"],
        "alertLevel": unified["alertLevel"],
        "reasons": unified["reasons"],
        "blockingDiffCount": unified["blockingDiffCount"],
    }


def delete_record(
    session: Session,
    record_id: str,
    *,
    deleted_by: str = "未署名复核人",
) -> bool:
    return soft_delete_record(session, record_id, deleted_by=deleted_by) is not None

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable

import pymupdf

from app.services.doc_policies.policy_contract import (
    POLICY_CONTRACT_PATTERNS as _CORE_FIELD_PATTERNS,
    canonicalize_policy_field_value as _canonicalize_field_value,
    extract_policy_core_checks,
    extract_policy_field_from_pages as _extract_field_from_pages,
)
from app.services.final_verdict import (
    alert_level_for_verdict,
    combine_verdicts,
    evaluate_final_verdict,
)
from app.services.final_verify import final_verify_with_ai, parse_core_fields
from app.services.ignore_rules import (
    apply_ignore_rules,
    summarize_unexempted_diff_counts,
)
from app.services.pdf_compare.engine import compare_pdf_bytes
from app.services.pdf_compare.llm_triage import DEFAULT_LLM_ASSIST_CONFIG
from app.services.pdf_compare.verdict_contract import verdict_rank
from app.services.pdf_compare_store import new_task_id
from app.services.s3_layout import ARCHIVE_NEW_PDF, ARCHIVE_OLD_PDF

RenderPages = Callable[[Path], list[bytes]]


def resolve_mode(old_pdf: Path | None, new_pdf: Path | None) -> str:
    if old_pdf and new_pdf:
        return "THREE_WAY_REAL"
    if old_pdf:
        return "OLD_PDF_ONLY"
    if new_pdf:
        return "NEW_PDF_ONLY"
    raise ValueError("至少需要一侧 PDF")


def _probe_pdf(data: bytes, label: str) -> tuple[int, str]:
    if not data or b"%PDF" not in data[:1024]:
        raise ValueError(f"PDF 解析失败：{label}文件头不是 %PDF")
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise ValueError(f"PDF 解析失败：{label}无法打开（{type(exc).__name__}）") from exc
    try:
        if doc.is_encrypted and not doc.authenticate(""):
            raise ValueError(f"PDF 解析失败：{label}需要密码")
        if doc.page_count < 1:
            raise ValueError(f"PDF 解析失败：{label}没有页面")
        version = str((doc.metadata or {}).get("format") or "")
        return doc.page_count, version
    finally:
        doc.close()


def _norm(value: str) -> str:
    return re.sub(r"[\s\u00A0]+", "", value or "").strip()


def _extract_pages_text(pdf_bytes: bytes) -> list[tuple[int, str]]:
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    pages_out: list[tuple[int, str]] = []
    try:
        for idx, page in enumerate(doc):
            words = page.get_text("words") or []
            if not words:
                pages_out.append((idx + 1, page.get_text("text") or ""))
                continue
            rot_mat = page.rotation_matrix
            transformed: list[tuple[float, float, str]] = []
            for w in words:
                txt = str(w[4] or "").strip()
                if not txt:
                    continue
                pt = pymupdf.Point(float(w[0]), float(w[1])) * rot_mat
                transformed.append((pt.x, pt.y, txt))
            # Group into horizontal lines (y within 4.5pt)
            transformed.sort(key=lambda item: (item[1], item[0]))
            lines: list[list[tuple[float, float, str]]] = []
            for x, y, txt in transformed:
                if lines and abs(lines[-1][0][1] - y) <= 4.5:
                    lines[-1].append((x, y, txt))
                else:
                    lines.append([(x, y, txt)])
            line_strs: list[str] = []
            for grp in lines:
                grp.sort(key=lambda item: item[0])
                deduped: list[tuple[float, float, str]] = []
                for x, y, txt in grp:
                    # Deduplicate overlapping multi-stroke identical words at nearly the same coordinate
                    x_thresh = 2.0 if len(txt) == 1 else 6.0
                    if any(
                        prev_txt == txt and abs(prev_x - x) <= x_thresh and abs(prev_y - y) <= 3.0
                        for prev_x, prev_y, prev_txt in deduped
                    ):
                        continue
                    deduped.append((x, y, txt))
                joined_line = " ".join(item[2] for item in deduped)
                joined_line = re.sub(
                    r"(?<![0-9A-Za-z*])(?:[0-9Xx*][ \t]+){5,}[0-9Xx*](?![0-9A-Za-z*])",
                    lambda m: re.sub(r"\s+", "", m.group(0)),
                    joined_line,
                )
                joined_line = re.sub(
                    r"(?<![\u4e00-\u9fa5])[\u4e00-\u9fa5](?:[ \t]+[\u4e00-\u9fa5](?![\u4e00-\u9fa5]))+",
                    lambda m: re.sub(r"\s+", "", m.group(0)),
                    joined_line,
                )
                joined_line = re.sub(r"([\u4e00-\u9fa5])\s+([：:])", r"\1\2", joined_line)
                line_strs.append(joined_line)
            pages_out.append((idx + 1, "\n".join(line_strs)))
        return pages_out
    finally:
        doc.close()


def _extract_core_checks(
    *,
    policy_no: str,
    old_bytes: bytes,
    new_bytes: bytes,
    old_pages_override: list[tuple[int, str]] | None = None,
    new_pages_override: list[tuple[int, str]] | None = None,
    allow_both_absent_match: bool = False,
) -> tuple[list[dict[str, Any]], str, str, str]:
    old_pages = old_pages_override if old_pages_override is not None else _extract_pages_text(old_bytes)
    new_pages = new_pages_override if new_pages_override is not None else _extract_pages_text(new_bytes)
    return extract_policy_core_checks(
        policy_no=policy_no,
        old_pages=old_pages,
        new_pages=new_pages,
        allow_both_absent_match=allow_both_absent_match,
    )


def build_verification_payload_from_files(
    *,
    policy_no: str,
    xml_path: Path | None = None,
    old_pdf_path: Path,
    new_pdf_path: Path,
    batch_item_id: str,
    reviewer: str = "batch-worker",
    render_pdf_pages: RenderPages | None = None,
    focus_fields: list[str] | None = None,
    heatmap_root: Path | None = None,
    ignore_rules: list | None = None,
    document_type: str | None = None,
    llm_assist_config: dict[str, Any] | None = None,
    llm_enabled: bool | None = None,
    llm_client: Any = None,
    progress_callback: Callable[[str, str, int], None] | None = None,
    verification_mode: str | None = None,
    document_profile: str | None = None,
) -> dict:
    del xml_path
    mode = resolve_mode(old_pdf_path, new_pdf_path)

    old_bytes = old_pdf_path.read_bytes()
    new_bytes = new_pdf_path.read_bytes()
    stub_mode = render_pdf_pages is not None

    compare_result: dict[str, Any] | None = None
    compare_diffs: list[dict[str, Any]] = []
    cov: dict[str, Any] = {}
    uninspected_regions: list[dict[str, Any]] = []
    standard_verdict = "PASS"
    core_field_verdict = "PASS"
    document_verdict = "PASS"
    doc_type = str(document_type or "policy_contract")
    doc_key = policy_no
    product_name = ""
    applicant_name = ""
    prt_no = ""
    contract_version = ""

    if render_pdf_pages is not None:
        old_pages = render_pdf_pages(old_pdf_path)
        new_pages = render_pdf_pages(new_pdf_path)
        old_page_count = len(old_pages)
        new_page_count = len(new_pages)
        page_count = max(old_page_count, new_page_count, 1)
        has_pages = bool(old_pages or new_pages)
        checks: list[dict[str, Any]] = [
            {
                "fieldKey": "ContNo",
                "fieldLabel": "保单号",
                "xmlValue": "",
                "oldPdfValue": policy_no,
                "newPdfValue": policy_no,
                "status": "MATCH",
                "note": "batch auto",
            }
        ]
        base_verdict = "PENDING_RETEST" if not has_pages else "PASS"
        standard_verdict = "REVIEW_REQUIRED" if not has_pages else "PASS"
        core_field_verdict = "PASS"
        document_verdict = standard_verdict
        notes = (
            "批量：只核对新旧合同 PDF"
            if has_pages
            else "批量：新旧合同已齐套；PDF 页渲染不可用，标记待复测"
        )
    else:
        task_id = new_task_id()
        heatmap_dir = (heatmap_root / task_id / "heatmaps") if heatmap_root else None
        compare_result = compare_pdf_bytes(
            old_bytes,
            new_bytes,
            task_id=task_id,
            old_name=old_pdf_path.name or ARCHIVE_OLD_PDF,
            new_name=new_pdf_path.name or ARCHIVE_NEW_PDF,
            heatmap_dir=heatmap_dir,
            save_heatmaps_only_on_diff=True,
            document_type=document_type,
            include_core_checks=True,
            llm_assist_config=llm_assist_config or DEFAULT_LLM_ASSIST_CONFIG,
            llm_enabled=llm_enabled,
            llm_client=llm_client,
            progress_callback=progress_callback,
            verification_mode=verification_mode,
            document_profile=document_profile,
        )
        preflight = compare_result.get("preflight") or {}
        old_pre = preflight.get("old") or {}
        new_pre = preflight.get("new") or {}
        if not old_pre.get("ok") or not new_pre.get("ok"):
            raise ValueError(
                f"PDF 解析失败：旧版={old_pre.get('error') or 'ok'}；新版={new_pre.get('error') or 'ok'}"
            )
        old_page_count = int(old_pre.get("pageCount") or 0)
        new_page_count = int(new_pre.get("pageCount") or 0)
        page_count = max(old_page_count, new_page_count, 1)
        old_ver = str((compare_result.get("oldFile") or {}).get("pdfVersion") or "-")
        new_ver = str((compare_result.get("newFile") or {}).get("pdfVersion") or "-")
        contract_version = f"old:{old_ver} / new:{new_ver}"

        compare_verdict = str(compare_result.get("verdict") or "无法判定")
        summary_block = compare_result.get("summary") or {}
        cov = summary_block.get("coverage") or {}
        cov_comp = summary_block.get("coverageCompleteness") or {}
        uninspected_regions = list(cov_comp.get("uninspectedRegions") or [])

        doc_type = str(compare_result.get("documentType") or document_type or "policy_contract")
        doc_identity = compare_result.get("documentIdentity") if isinstance(compare_result.get("documentIdentity"), dict) else {}
        raw_doc_key = str(doc_identity.get("documentKey") or "").strip()
        if doc_type == "policy_contract" and policy_no:
            doc_key = policy_no
        elif raw_doc_key and raw_doc_key.lower() not in {
            "old-platform",
            "old-platform.pdf",
            "new-platform",
            "new-platform.pdf",
        }:
            doc_key = raw_doc_key
        else:
            doc_key = policy_no

        checks = [c for c in (compare_result.get("coreChecks") or []) if isinstance(c, dict)]
        meta = compare_result.get("coreChecksMeta") or {}
        product_name = str(meta.get("productName") or doc_identity.get("displayTitle") or "-")
        applicant_name = str(meta.get("applicantName") or "-")
        prt_no = str(meta.get("prtNo") or "-")
        # Release raw PDF buffers promptly to keep peak batch memory bounded.
        old_bytes = b""
        new_bytes = b""
        compare_diffs = list(compare_result.get("diffs") or [])
        if ignore_rules:
            checks, compare_diffs, _ = apply_ignore_rules(
                ignore_rules,
                policy_no=policy_no or doc_key,
                product_name=product_name,
                old_name=old_pdf_path.name or ARCHIVE_OLD_PDF,
                new_name=new_pdf_path.name or ARCHIVE_NEW_PDF,
                checks=checks,
                compare_diffs=compare_diffs,
            )
            compare_result = dict(compare_result)
            compare_result["diffs"] = compare_diffs

        unified_eval = evaluate_final_verdict(
            checks_snapshot=checks,
            focus_fields=focus_fields,
            compare_result=compare_result,
            compare_diffs=compare_diffs,
            engine_verdict=compare_verdict,
            coverage=cov,
            coverage_completeness=cov_comp,
            uninspected_regions=uninspected_regions,
            trust_informational=True,
            source_label="批量全链路比对",
        )
        standard_verdict = unified_eval["finalVerdict"]
        core_field_verdict = unified_eval["coreFieldVerdict"]
        document_verdict = unified_eval["documentVerdict"]
        base_verdict = standard_verdict
        notes = f"批量双版本全链路比对（{compare_verdict}）：{compare_result.get('statement') or ''}".strip()

    if progress_callback is not None:
        try:
            progress_callback("final_verify", "正在执行核心字段与终验裁决...", 97)
        except Exception:
            pass
    focus = parse_core_fields(focus_fields)
    final = final_verify_with_ai(
        checks_snapshot=checks,
        focus_fields=focus,
        document_type=doc_type,
        comparison=compare_result,
        llm_enabled=llm_enabled is not False,
        llm_assist_config=llm_assist_config,
        confirmed_difference=base_verdict == "FAIL",
    )
    if compare_result is not None:
        compare_result["finalVerify"] = final
    final_verdict = base_verdict if stub_mode else str(final.get("verdict") or base_verdict)
    if verdict_rank(final_verdict) < verdict_rank(base_verdict):
        verdict = base_verdict
    else:
        verdict = final_verdict
    resolved_final_verdict = combine_verdicts(standard_verdict, verdict)
    resolved_alert_level = alert_level_for_verdict(resolved_final_verdict)

    engine = str(final.get("engine") or "")
    verify_engine = str(
        final.get("verifyEngine") or ("ai_final" if final.get("aiUsed") else "rule_fallback")
    )
    notes = f"{notes}\n[终验/{engine}] {final.get('summary') or ''}".strip()
    models = ["AI 基座终验"] if final.get("aiUsed") else []

    matched_checks = sum(1 for c in checks if c.get("status") == "MATCH")
    counted = summarize_unexempted_diff_counts(checks, compare_diffs)

    return {
        "policyNo": policy_no,
        "prtNo": prt_no,
        "productName": product_name,
        "applicantName": applicant_name,
        "contractName": product_name,
        "contractVersion": contract_version,
        "mode": mode,
        "xmlFileName": "",
        "oldPdfFileName": old_pdf_path.name or ARCHIVE_OLD_PDF,
        "oldPdfPageCount": old_page_count,
        "newPdfFileName": new_pdf_path.name or ARCHIVE_NEW_PDF,
        "newPdfPageCount": new_page_count,
        "verdict": verdict,
        "standardVerdict": resolved_final_verdict,
        "coreFieldVerdict": core_field_verdict,
        "documentVerdict": document_verdict,
        "finalVerdict": resolved_final_verdict,
        "alertLevel": resolved_alert_level,
        "coverage": cov,
        "uninspectedRegions": uninspected_regions,
        "reviewer": reviewer,
        "notes": notes,
        "source": "BATCH_S3",
        "batchItemId": batch_item_id,
        "verifyEngine": verify_engine,
        "stats": {
            "totalChecks": len(checks),
            "matchedCount": matched_checks,
            "diffCount": counted["diffCount"],
            "blockerCount": counted["blockerCount"],
            "majorCount": counted["majorCount"],
            "minorCount": counted["minorCount"],
            "exemptedCount": counted["exemptedCount"],
            "recognizedPages": old_page_count + new_page_count,
            "totalPages": page_count,
        },
        "visionModelsUsed": models,
        "checksSnapshot": checks,
        "topDiffsSummary": [
            f"[focus] {', '.join(focus)}",
            f"[final] {final.get('summary') or ''}",
            *(
                [f"[compare] 引擎结论={compare_result.get('verdict')}，差异={len(compare_diffs)}"]
                if compare_result
                else []
            ),
        ],
        "compareTaskId": compare_result["id"] if compare_result else None,
        "compareResult": compare_result,
        "compareDiffs": compare_diffs,
        "documentType": doc_type,
        "documentKey": doc_key,
        "llmAssist": (compare_result or {}).get("llmAssist"),
    }

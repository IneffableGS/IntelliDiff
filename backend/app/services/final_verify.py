from __future__ import annotations

from typing import Any

from app.services import model_scene
from app.services.ai_matrix import FIELD_KEYS, STATUSES, MatrixInput, different_policy_numbers
from app.services.pdf_compare.llm_triage import normalize_llm_assist_config
from app.services.pdf_compare.verdict_contract import is_coverage_complete_for_pass, to_standard_verdict

DEFAULT_CORE_FIELDS = [
    "ContNo",
    "PrtNo",
    "AppntName",
    "AppntIDNo",
    "InsuredName",
    "InsuredIDNo",
    "RiskName",
    "Amnt",
    "PayIntv",
    "PayYears",
    "Years",
    "ShiftPremAndPrem",
    "CValiDate",
    "AppntBankAccNo",
    "BnfNames",
]

LEGACY_DEFAULT_CORE_FIELDS = [
    "ContNo",
    "AppntName",
    "AppntIDNo",
    "InsuredName",
    "InsuredIDNo",
    "RiskName",
    "Amnt",
    "PayYears",
    "ShiftPremAndPrem",
    "CValiDate",
]


def parse_core_fields(raw: str | list[str] | None) -> list[str]:
    if raw is None:
        return list(DEFAULT_CORE_FIELDS)
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()] or list(DEFAULT_CORE_FIELDS)
    parts = [p.strip() for p in str(raw).split(",") if p.strip()]
    return parts or list(DEFAULT_CORE_FIELDS)


def _rule_final(checks: list[dict[str, Any]], focus: list[str]) -> dict[str, Any]:
    critical_keys = set().union(*FIELD_KEYS.values())
    focused = [c for c in checks if c.get("fieldKey") in focus or c.get("fieldKey") in critical_keys] or checks
    exempted_count = sum(1 for c in focused if bool(c.get("exempted")))
    active = [c for c in focused if not c.get("exempted")]
    bad = [c for c in active if c.get("status") in {"NEW_PLATFORM_ERR", "BOTH_DIFF", "OLD_PLATFORM_DIFF"}]
    if bad:
        verdict = "FAIL"
        labels = [str(c.get("fieldLabel") or c.get("fieldKey") or "?") for c in bad[:8]]
        summary = f"规则终验：核心字段存在差异（{'、'.join(labels)}）"
    elif not focused or any(c.get("status") != "MATCH" for c in active):
        verdict = "PENDING_RETEST"
        summary = "规则终验：核心字段的双侧验证不完整，待复测"
    else:
        verdict = "PASS"
        summary = f"规则终验：已核对 {len(focused)} 项核心字段，含 {exempted_count} 项已豁免"
    return {
        "verdict": verdict,
        "summary": summary,
        "focusFields": focus,
        "engine": "rules",
        "verifyEngine": "rule_fallback",
        "aiUsed": False,
        "exemptedCount": exempted_count,
        "fieldFindings": [
            {
                "fieldKey": c.get("fieldKey"),
                "fieldLabel": c.get("fieldLabel"),
                "status": "exempted" if bool(c.get("exempted")) else c.get("status"),
                "exempted": bool(c.get("exempted")),
                "note": c.get("note") or "",
            }
            for c in focused
        ],
    }


def _has_complete_matrix(checks: list[dict[str, Any]], document_type: str) -> bool:
    allowed = FIELD_KEYS.get(document_type, frozenset())
    required = allowed
    keys = set()
    for row in checks:
        if not isinstance(row, dict) or not all(
            isinstance(row.get(key), str) for key in ("fieldKey", "oldPdfValue", "newPdfValue", "status")
        ):
            return False
        key = row["fieldKey"]
        if key in keys or key not in allowed or row["status"] not in STATUSES:
            return False
        keys.add(key)
    return bool(required and required <= keys)


def final_verify_with_ai(
    *,
    checks_snapshot: list[dict[str, Any]],
    focus_fields: list[str] | None = None,
    policy_no: str = "",
    document_type: str = "policy_contract",
    document_key: str = "",
    notes: str = "",
    comparison: dict[str, Any] | None = None,
    llm_enabled: bool = True,
    llm_assist_config: dict[str, Any] | None = None,
    confirmed_difference: bool = True,
) -> dict[str, Any]:
    """Accept a validated AI suggestion for display; rules own the final verdict."""
    checks = [c for c in checks_snapshot if isinstance(c, dict)]
    cfg = normalize_llm_assist_config(llm_assist_config)
    llm_enabled = llm_enabled and cfg["enabled"]
    focus = (
        parse_core_fields(focus_fields)
        if document_type == "policy_contract"
        else (focus_fields or [c["fieldKey"] for c in checks if c.get("fieldKey")])
    )
    res = _rule_final(checks, focus)
    summary = (comparison or {}).get("summary") or {}
    coverage = summary.get("coverage") or {}
    regions = (summary.get("coverageCompleteness") or {}).get("uninspectedRegions") or []
    covered = comparison is not None and is_coverage_complete_for_pass(coverage, regions)
    engine_checks = (comparison or {}).get("coreChecks") or []
    engine_verdict = to_standard_verdict((comparison or {}).get("verdictCode") or (comparison or {}).get("verdict"))
    if not covered or engine_verdict in {"INCOMPLETE", "REVIEW_REQUIRED"}:
        if res["verdict"] == "PASS":
            res["verdict"] = "PENDING_RETEST"
            res["summary"] = "未确认后端双侧核验完整，待复测"
    if res["verdict"] == "PASS" and not _has_complete_matrix(engine_checks, document_type):
        res["verdict"] = "PENDING_RETEST"
        res["summary"] = "后端核心矩阵字段缺失或无效，待复测"
    if (confirmed_difference and engine_verdict == "FAIL") or coverage.get("integrity") == "failed":
        res["verdict"] = "FAIL"
        res["summary"] = "规则终验：后端比对已确认实质差异或完整性错误"
    res["uninspectedRegions"] = regions
    exempted_fields = {c.get("fieldKey") for c in checks if c.get("exempted")}
    identity_conflict = document_type == "policy_contract" and any(
        isinstance(c, dict) and c.get("fieldKey") == "ContNo"
        and different_policy_numbers(c.get("oldPdfValue"), c.get("newPdfValue"))
        for c in engine_checks
    )
    if identity_conflict:
        res["verdict"] = "FAIL"
        res["summary"] = "规则终验：基准和目标保单号不同"
    eligible_engine_checks = [
        c for c in engine_checks
        if isinstance(c, dict) and c.get("fieldKey") not in exempted_fields
    ]
    changed = [
        c for c in eligible_engine_checks
        if c.get("status") != "MATCH"
    ]
    matrix_checks = changed if changed else eligible_engine_checks
    doc_type_for_matrix = (comparison or {}).get("documentType") or "generic_doc"
    has_matrix_checks = bool(matrix_checks and doc_type_for_matrix in FIELD_KEYS)
    effective_max_rows = max(cfg["maxBatchSize"], len(FIELD_KEYS.get(doc_type_for_matrix, ())))
    candidate: dict[str, Any] = {}
    reason = "无可供 AI 终验的后端核心矩阵字段"
    ai_error = ""
    with model_scene.capture_ai_traces() as traces:
        if identity_conflict:
            reason = "基准和目标保单号不同，停止发送矩阵"
            model_scene.record_ai_event(
                stage="final_verify",
                status="failed",
                input_summary=f"文档类型 {document_type}，双侧保单号冲突",
                adopted=False,
                adoption_reason=reason,
                error_code="policy_identity_conflict",
                error_message=reason,
                failure_stage="precheck",
            )
        elif comparison is not None and has_matrix_checks and llm_enabled and model_scene.configured():
            try:
                matrix = MatrixInput.from_core_checks(doc_type_for_matrix, matrix_checks)
                candidate = model_scene.review_matrix(
                    matrix, stage="final_verify", timeout_seconds=cfg["timeoutSeconds"],
                    max_retries=cfg["maxRetries"], max_rows=effective_max_rows,
                    max_chars=cfg["tokenBudget"] * 2,
                )
                reason = "AI 建议仅供复核，终验裁决由确定性规则和覆盖记录决定"
            except model_scene.ModelSceneError as exc:
                ai_error = str(exc)
                reason = "AI 终验不可用，采用确定性规则"
                if not traces:
                    model_scene.record_ai_event(
                        stage="final_verify",
                        status="timeout" if exc.error_code == "timeout" else "failed",
                        input_summary=f"核心矩阵 {len(matrix_checks)} 项",
                        adopted=False,
                        adoption_reason=reason,
                        error_code=exc.error_code,
                        error_message=ai_error,
                        http_status=exc.http_status,
                        failure_stage=exc.failure_stage,
                        upstream_code=exc.upstream_code,
                        endpoint_path=exc.endpoint_path,
                        diagnostic_hint=exc.diagnostic_hint,
                    )
        elif comparison is None:
            reason = "旧版快照仅用于本地规则终验"
            model_scene.record_ai_event(
                stage="final_verify",
                status="skipped",
                input_summary=f"旧版快照 {len(checks)} 项",
                adopted=False,
                adoption_reason=reason,
                error_code="legacy_snapshot_local_only",
            )
        elif not llm_enabled:
            reason = "本次任务已关闭核心矩阵 AI 辅助"
            model_scene.record_ai_event(
                stage="final_verify",
                status="skipped",
                input_summary=f"核心矩阵 {len(matrix_checks)} 项",
                adopted=False,
                adoption_reason=reason,
                error_code="disabled_by_setting",
            )
        elif has_matrix_checks and not model_scene.configured():
            missing = model_scene.missing_config_keys()
            reason = (
                f"AI 基座文本场景未配齐（缺少：{', '.join(missing)}），采用确定性规则"
                if missing
                else "AI 基座文本场景未配置，采用确定性规则"
            )
            model_scene.record_ai_event(
                stage="final_verify",
                status="degraded_unconfigured",
                input_summary=f"核心矩阵 {len(matrix_checks)} 项",
                adopted=False,
                adoption_reason=reason,
                error_code="unconfigured",
                error_message=reason,
                failure_stage="config",
                diagnostic_hint=f"请在 .env 补齐 {', '.join(missing)} 并重启服务" if missing else "",
            )
        else:
            reason = (
                f"当前文档类型（{doc_type_for_matrix}）无核心字段矩阵定义"
                if doc_type_for_matrix not in FIELD_KEYS
                else "无可供 AI 终验的后端核心矩阵字段"
            )
            model_scene.record_ai_event(
                stage="final_verify",
                status="skipped",
                input_summary=f"文档类型 {doc_type_for_matrix}，可用核心字段 0 项",
                adopted=False,
                adoption_reason=reason,
                error_code="skipped_no_core_diff",
            )
    last_trace = traces[-1] if traces else None
    if last_trace is not None:
        last_trace["verdictConclusion"] = f"AI 建议={candidate.get('verdict', '无')} / 规则={res['verdict']}"
        last_trace["adoptionReason"] = reason
    timeline = []
    if candidate and last_trace:
        timeline.append({
            "id": f"tl-ai-{last_trace['traceId']}", "timestamp": last_trace["finishedAt"],
            "stage": "final_verify", "stageLabel": "终验 AI 建议", "role": "ai_suggestion",
            "engine": "ai_base", "model": last_trace["model"], "verdict": candidate["verdict"],
            "summary": candidate["summary"], "adopted": False, "adoptionReason": reason,
            "traceId": last_trace["traceId"],
        })
    if last_trace:
        timeline.append({
            "id": f"tl-system-{last_trace['traceId']}", "timestamp": last_trace["finishedAt"],
            "stage": "final_verify", "stageLabel": "终验系统裁决", "role": "system_verdict",
            "engine": "deterministic_rules", "verdict": res["verdict"], "summary": res["summary"],
            "adopted": True, "traceId": last_trace["traceId"],
        })
    res.update({
        "aiSuggestedVerdict": candidate.get("verdict"),
        "systemVerdict": res["verdict"],
        "adopted": False,
        "guardrailOverridden": bool(candidate and candidate["verdict"] != res["verdict"]),
        "adoptionReason": reason,
        "aiUsed": bool(candidate),
        "aiFieldFindings": candidate.get("fieldFindings", []),
        "aiCalls": traces,
        "aiTrace": last_trace,
        "aiTimeline": timeline,
    })
    if ai_error:
        res["aiError"] = ai_error
    if candidate:
        res["modelUsed"] = model_scene.model_name()
    return res

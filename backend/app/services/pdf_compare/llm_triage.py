"""Decision 3 guardrailed Batch LLM assist layer (Deterministic-First + LLM-Augmented)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import time
from datetime import datetime, timezone
from typing import Any, Protocol

from app.services.pdf_compare.normalize import normalize_text

DEFAULT_LLM_ASSIST_CONFIG: dict[str, Any] = {
    "enabled": True,
    "maxBatchSize": 20,
    "maxConcurrency": 2,
    "timeoutSeconds": 30.0,
    "maxRetries": 1,
    "tokenBudget": 6000,
    "allowFallbackExtract": False,
    "allowExternalModel": False,
}

_CANONICAL_KEYS = tuple(DEFAULT_LLM_ASSIST_CONFIG.keys())
def _coerce_bool(val: Any, default: bool) -> bool:
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    if isinstance(val, str):
        norm = val.strip().lower()
        if norm in {"false", "0", "no", "off", ""}:
            return False
        if norm in {"true", "1", "yes", "on"}:
            return True
    return default


class BatchLlmClient(Protocol):
    model_name: str
    model_version: str

    def is_available(self) -> bool:
        ...

    def run_json_task(
        self,
        *,
        title: str,
        prompt_body: str,
        timeout_seconds: float,
    ) -> dict[str, Any]:
        ...


def _env_ai_timeout_cap() -> float:
    raw = (os.environ.get("COMPARE_AI_REQUEST_TIMEOUT_SECONDS") or "").strip()
    if raw:
        try:
            return max(1.0, min(120.0, float(raw)))
        except ValueError:
            pass
    return 60.0


def normalize_llm_assist_config(raw: dict[str, Any] | None) -> dict[str, Any]:
    src = raw if isinstance(raw, dict) else {}
    cfg: dict[str, Any] = {
        k: src.get(k, DEFAULT_LLM_ASSIST_CONFIG[k])
        for k in _CANONICAL_KEYS
    }
    cfg["enabled"] = _coerce_bool(cfg.get("enabled"), True)
    try:
        cfg["maxBatchSize"] = max(1, min(50, int(cfg.get("maxBatchSize") or 20)))
    except (TypeError, ValueError):
        cfg["maxBatchSize"] = 20
    try:
        cfg["maxConcurrency"] = max(1, min(8, int(cfg.get("maxConcurrency") or 2)))
    except (TypeError, ValueError):
        cfg["maxConcurrency"] = 2
    env_cap = _env_ai_timeout_cap()
    try:
        requested_timeout = float(cfg.get("timeoutSeconds") or 30.0)
        cfg["timeoutSeconds"] = max(1.0, min(env_cap if "timeoutSeconds" not in src else 120.0, requested_timeout))
    except (TypeError, ValueError):
        cfg["timeoutSeconds"] = min(30.0, env_cap)
    try:
        cfg["maxRetries"] = max(0, min(3, int(cfg.get("maxRetries") if cfg.get("maxRetries") is not None else 1)))
    except (TypeError, ValueError):
        cfg["maxRetries"] = 1
    try:
        cfg["tokenBudget"] = max(500, min(32000, int(cfg.get("tokenBudget") or 6000)))
    except (TypeError, ValueError):
        cfg["tokenBudget"] = 6000
    cfg["allowFallbackExtract"] = False
    cfg["allowExternalModel"] = False
    return cfg


def run_batch_llm_assist(
    diffs: list[dict[str, Any]],
    *,
    policy_id: str,
    core_checks: list[dict[str, Any]] | None = None,
    config: dict[str, Any] | None = None,
    task_override: bool | None = None,
    client: BatchLlmClient | None = None,
) -> dict[str, Any]:
    """Review changed core fields as a read-only supplement to the detector."""
    from app.services import model_scene
    from app.services.ai_matrix import FIELD_KEYS, MatrixInput, different_policy_numbers

    cfg = normalize_llm_assist_config(config)
    all_rows = [row for row in (core_checks or []) if isinstance(row, dict)]
    non_match_rows = [row for row in all_rows if row.get("status") != "MATCH"]
    selected_rows = non_match_rows if non_match_rows else all_rows
    matrix = MatrixInput.from_core_checks(policy_id, selected_rows)
    effective_max_rows = max(cfg["maxBatchSize"], len(FIELD_KEYS.get(policy_id, ())))
    started = time.monotonic()
    called_at = datetime.now(timezone.utc).isoformat()
    status = "completed"
    reason = ""
    result: dict[str, Any] = {}
    with model_scene.capture_ai_traces() as traces:
        if not cfg["enabled"] or task_override is False:
            status = "disabled_by_setting" if not cfg["enabled"] else "disabled_by_task"
            reason = "已关闭核心矩阵 AI 辅助"
            model_scene.record_ai_event(
                stage="matrix_review",
                status="skipped",
                input_summary=f"文档类型 {policy_id}，共 {len(diffs)} 条差异",
                adopted=False,
                adoption_reason=reason,
                error_code=status,
            )
        elif policy_id == "policy_contract" and any(
            row.get("fieldKey") == "ContNo" and different_policy_numbers(row.get("oldPdfValue"), row.get("newPdfValue"))
            for row in (core_checks or [])
        ):
            status = "degraded_error"
            reason = "基准和目标保单号不同，停止发送矩阵"
            model_scene.record_ai_event(
                stage="matrix_review",
                status="failed",
                input_summary=f"文档类型 {policy_id}，保单号不一致",
                adopted=False,
                adoption_reason=reason,
                error_code="policy_identity_conflict",
                error_message=reason,
                failure_stage="precheck",
            )
        elif not matrix.rows or policy_id not in FIELD_KEYS:
            status = "skipped_no_complex_diffs"
            reason = (
                f"当前文档类型（{policy_id}）无核心字段矩阵定义，未触发矩阵 AI 复核"
                if policy_id not in FIELD_KEYS
                else "当前任务无可供矩阵 AI 复核的核心字段"
            )
            model_scene.record_ai_event(
                stage="matrix_review",
                status="skipped",
                input_summary=f"文档类型 {policy_id}，差异 {len(diffs)} 条，可用核心字段 0 项",
                adopted=False,
                adoption_reason=reason,
                error_code="skipped_no_complex_diffs",
            )
        elif client is None and not model_scene.configured():
            status = "degraded_unconfigured"
            missing = model_scene.missing_config_keys()
            reason = (
                f"AI 基座文本场景未配齐（缺少：{', '.join(missing)}）"
                if missing
                else "AI 基座文本场景未配置"
            )
            model_scene.record_ai_event(
                stage="matrix_review",
                status="degraded_unconfigured",
                input_summary=f"核心矩阵 {len(matrix.rows)} 项",
                adopted=False,
                adoption_reason="AI 基座未配置，降级使用确定性引擎结论",
                error_code="unconfigured",
                error_message=reason,
                failure_stage="config",
                diagnostic_hint=f"请在 .env 补齐 {', '.join(missing)} 并重启服务" if missing else "",
            )
        else:
            try:
                if client is None:
                    result = model_scene.review_matrix(
                        matrix, stage="matrix_review", timeout_seconds=cfg["timeoutSeconds"],
                        max_retries=cfg["maxRetries"], max_rows=effective_max_rows,
                        max_chars=cfg["tokenBudget"] * 2,
                    )
                elif not client.is_available():
                    status = "degraded_unconfigured"
                    reason = "本地测试复核器不可用"
                    model_scene.record_ai_event(
                        stage="matrix_review",
                        status="degraded_unconfigured",
                        input_summary=f"核心矩阵 {len(matrix.rows)} 项",
                        adopted=False,
                        adoption_reason=reason,
                        error_code="unconfigured",
                        error_message=reason,
                    )
                else:
                    matrix_ref = secrets.token_hex(12)
                    title, article = model_scene.matrix_prompt(matrix, matrix_ref, effective_max_rows, cfg["tokenBudget"] * 2)
                    candidate = client.run_json_task(
                        title=title, prompt_body=article,
                        timeout_seconds=cfg["timeoutSeconds"],
                    )
                    result = model_scene._validate_output(json.dumps(candidate), matrix, matrix_ref)
            except (model_scene.ModelSceneError, TimeoutError, ValueError) as exc:
                status = "degraded_timeout" if isinstance(exc, TimeoutError) or getattr(exc, "error_code", "") == "timeout" else "degraded_error"
                reason = str(exc)
                if not traces:
                    model_scene.record_ai_event(
                        stage="matrix_review",
                        status="timeout" if status == "degraded_timeout" else "failed",
                        input_summary=f"核心矩阵 {len(matrix.rows)} 项",
                        adopted=False,
                        adoption_reason="AI 复核失败，沿用确定性比对结果",
                        error_code=getattr(exc, "error_code", "matrix_review_error"),
                        error_message=reason,
                        http_status=getattr(exc, "http_status", None),
                        failure_stage=getattr(exc, "failure_stage", ""),
                        upstream_code=getattr(exc, "upstream_code", ""),
                        endpoint_path=getattr(exc, "endpoint_path", ""),
                        diagnostic_hint=getattr(exc, "diagnostic_hint", ""),
                    )
    return {
        "enabled": cfg["enabled"] and task_override is not False,
        "status": status, "model": model_scene.model_name(), "modelVersion": model_scene.scene_config("audit")["version"],
        "calledAt": called_at, "elapsedMs": round((time.monotonic() - started) * 1000, 2),
        "inputScope": {"diffCountSent": 0, "diffCountTotal": len(diffs), "coreFieldCount": len(matrix.rows) if result else 0},
        "promptHash": traces[-1]["promptHash"] if traces else "",
        "summary": result.get("summary", ""), "coreFieldFindings": result.get("fieldFindings", []),
        "clusters": [], "diffNotes": {}, "suggestions": [], "extractedCheckCandidates": [], "conflicts": [],
        "fallbackReason": reason, "aiCalls": traces,
    }


# Phase 3: Controlled read-only semantic equivalence fold hint with content-hash cache
# ---------------------------------------------------------------------------
_SEMANTIC_FOLD_CACHE: dict[str, dict[str, Any]] = {}
_SEMANTIC_FOLD_CACHE_MAX = 1024
_EQUIVALENT_HINT_RE = re.compile(r"语义等价|表述等价|含义一致|同义|仅格式|无实质差异|equivalent", re.IGNORECASE)


def is_eligible_for_semantic_fold(diff: dict[str, Any]) -> bool:
    """Strict red-line gate: NEVER allow semantic folding on numeric/date/ID/negation/entity/table/graphic/sig diffs."""
    from app.services.pdf_compare.semantic import _has_protected_semantic_change

    if diff.get("diffType") not in {"text", "business_content"}:
        return False
    if diff.get("risk") not in {"medium", "low"}:
        return False
    old_text = str(diff.get("oldText") or "")
    new_text = str(diff.get("newText") or "")
    if not old_text.strip() or not new_text.strip():
        return False
    if _has_protected_semantic_change(old_text, new_text):
        return False
    return True


def annotate_controlled_semantic_hints(
    diffs: list[dict[str, Any]],
    diff_cards: list[dict[str, Any]],
    *,
    llm_assist: dict[str, Any] | None,
    policy_id: str,
) -> None:
    """Attach read-only `llmSemanticHint` onto eligible medium/low non-numeric diffs & cards.

    Strictly read-only: NEVER mutates `risk`, `needsReview`, `diffType`, or deterministic `verdict`.
    """
    if not isinstance(llm_assist, dict) or llm_assist.get("status") != "completed":
        return
    notes = llm_assist.get("diffNotes") if isinstance(llm_assist.get("diffNotes"), dict) else {}
    diff_by_id = {str(d.get("id") or ""): d for d in diffs}

    for d in diffs:
        did = str(d.get("id") or "")
        if not is_eligible_for_semantic_fold(d):
            continue
        cache_key = hashlib.sha256(
            f"{policy_id}|{normalize_text(str(d.get('oldText') or ''))}|{normalize_text(str(d.get('newText') or ''))}".encode("utf-8")
        ).hexdigest()
        cached_val = _SEMANTIC_FOLD_CACHE.get(cache_key)
        if cached_val is not None:
            d["llmSemanticHint"] = {**cached_val, "cached": True}
            continue
        note_text = str(notes.get(did) or "").strip()
        if not note_text:
            continue
        label = "SEMANTIC_EQUIVALENT" if _EQUIVALENT_HINT_RE.search(note_text) else "SUBSTANTIVE"
        hint = {
            "label": label,
            "rationale": note_text[:160],
            "authoritative": False,
            "cached": False,
        }
        if len(_SEMANTIC_FOLD_CACHE) >= _SEMANTIC_FOLD_CACHE_MAX:
            _SEMANTIC_FOLD_CACHE.clear()
        _SEMANTIC_FOLD_CACHE[cache_key] = hint
        d["llmSemanticHint"] = hint

    for card in diff_cards:
        primary = diff_by_id.get(str(card.get("primaryDiffId") or ""))
        if primary and primary.get("llmSemanticHint"):
            card["llmSemanticHint"] = dict(primary["llmSemanticHint"])


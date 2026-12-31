"""Single authoritative final verdict & alert-level engine (ADR-03 / Track D1).

Global precedence (strict, non-overridable):
    FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS

All consumers — batch_report, alert_notify, verification_records archival,
batch_verify, and frontend presentation — must consume `coreFieldVerdict`,
`documentVerdict`, `finalVerdict`, and `alertLevel` from this module.
Unknown, missing, or unverified states never default to PASS.
"""

from __future__ import annotations

from typing import Any

from app.services.final_verify import DEFAULT_CORE_FIELDS, parse_core_fields
from app.services.pdf_compare.verdict_contract import (
    SUBSTANTIVE_DIFF_TYPES,
    VERDICT_PRIORITY,
    is_coverage_complete_for_pass,
    is_substantive_uninspected_region,
    normalize_coverage_state,
    resolve_standard_verdict,
)

STANDARD_VERDICTS = ("PASS", "REVIEW_REQUIRED", "INCOMPLETE", "FAIL")

VERDICT_LABELS: dict[str, str] = {
    "PASS": "一致",
    "FAIL": "不一致",
    "REVIEW_REQUIRED": "需复核",
    "INCOMPLETE": "无法判定",
}

VERDICT_TO_LEGACY_REPORT: dict[str, str] = {
    "PASS": "CONSISTENT",
    "FAIL": "INCONSISTENT",
    "REVIEW_REQUIRED": "REVIEW_REQUIRED",
    "INCOMPLETE": "INCOMPLETE",
}

VERDICT_ALERT_LEVEL: dict[str, str] = {
    "FAIL": "P1",
    "INCOMPLETE": "P1",
    "REVIEW_REQUIRED": "P2",
    "PASS": "NONE",
}

NON_BLOCKING_CHECK_STATUSES = frozenset(
    {"MATCH", "OLD_MATCH_XML_ONLY", "NEW_MATCH_XML_ONLY", "XML_ONLY"}
)
FAIL_CHECK_STATUSES = frozenset({"NEW_PLATFORM_ERR", "BOTH_DIFF", "DIFF"})
REVIEW_CHECK_STATUSES = frozenset({"OLD_PLATFORM_DIFF"})

_LAYOUT_SHIFT_KINDS = frozenset(
    {
        "position",
        "visual_shift",
        "global_margin_shift",
        "anchor_band_shift",
        "image_shift",
        "table_pagination_shift",
        "font",
        "color",
        "style",
        "formatting",
        "whitespace",
        "page_geometry",
    }
)


def _is_layout_shift_diff(diff: dict[str, Any]) -> bool:
    if not isinstance(diff, dict):
        return False
    dtype = str(diff.get("diffType") or "").strip().lower()
    ev = diff.get("evidence") if isinstance(diff.get("evidence"), dict) else {}
    kind = str(ev.get("kind") or "").strip().lower()
    if dtype in {"layout", "technical"} and kind in _LAYOUT_SHIFT_KINDS:
        return True
    pos = diff.get("positionJson") if isinstance(diff.get("positionJson"), dict) else {}
    pos_ev = pos.get("evidence") if isinstance(pos.get("evidence"), dict) else {}
    pos_kind = str(pos_ev.get("kind") or "").strip().lower()
    pos_dtype = str(pos.get("engineDiffType") or "").strip().lower()
    if pos_kind in _LAYOUT_SHIFT_KINDS and pos_dtype in {"layout", "technical"}:
        return True
    section = str(diff.get("section") or "").strip()
    label = str(diff.get("fieldLabel") or "").strip()
    if (
        section == "版式与字体格式"
        or label.startswith("版式位移")
        or label.startswith("版面位置差异")
        or label.startswith("字体/字号变化")
    ):
        return True
    return False


_LOW_RISK_LAYOUT_DIFF_TYPES = frozenset(
    {"layout", "formatting", "style", "metadata", "page_geometry", "whitespace"}
)

_INCOMPLETE_EVIDENCE_KINDS = frozenset(
    {
        "uninspected",
        "uninspected_region",
        "ocr_failed",
        "ocr_error",
        "parse_error",
        "parse_failed",
        "cmap_garbled",
        "garbled_text",
        "uncovered_image",
        "undecodable_image_pair",
        "coverage_incomplete",
    }
)

_HIGH_RISK_OBJECT_KEYWORDS = (
    "signature",
    "digital_signature",
    "pkcs",
    "sm2",
    "cert",
    "stamp",
    "seal",
    "qr",
    "barcode",
    "电子签名",
    "数字签名",
    "签章",
    "印章",
    "公章",
    "二维码",
)

_INCOMPLETE_KEYWORDS = (
    "ocr",
    "cmap",
    "parse",
    "garbled",
    "uninspected",
    "incomplete",
    "indeterminate",
    "乱码",
    "解析失败",
    "未检",
    "未覆盖",
    "无法判定",
)


def normalize_verdict(raw: Any) -> str:
    """Normalize any verdict string to canonical 4-state verdict; unknown/empty -> INCOMPLETE."""
    if raw is None:
        return "INCOMPLETE"
    val = str(raw).strip()
    if not val:
        return "INCOMPLETE"
    upper = val.upper()
    if upper in {"PASS", "CONSISTENT"} or val == "一致":
        return "PASS"
    if upper in {"FAIL", "INCONSISTENT", "HAS_DIFFERENCES"} or val in {"存在异常", "不一致"}:
        return "FAIL"
    if upper in {"REVIEW_REQUIRED", "PENDING_RETEST", "NEEDS_REVIEW"} or val in {"需复核", "待复核", "待复测"}:
        return "REVIEW_REQUIRED"
    if upper in {"INCOMPLETE", "INDETERMINATE", "FAILED", "INTERRUPTED", "CANCELLED", "ERROR"} or val in {
        "无法判定",
        "执行失败",
        "已中断",
    }:
        return "INCOMPLETE"
    # Fail-Closed: never default unknown strings to PASS.
    return "INCOMPLETE"


def verdict_priority(verdict: Any) -> int:
    return VERDICT_PRIORITY[normalize_verdict(verdict)]


def verdict_label(verdict: Any) -> str:
    return VERDICT_LABELS[normalize_verdict(verdict)]


def legacy_report_verdict(verdict: Any) -> str:
    return VERDICT_TO_LEGACY_REPORT[normalize_verdict(verdict)]


def alert_level_for_verdict(verdict: Any) -> str:
    """ADR-03 alert level mapping: FAIL/INCOMPLETE -> P1, REVIEW_REQUIRED -> P2, PASS -> NONE."""
    return VERDICT_ALERT_LEVEL[normalize_verdict(verdict)]


def combine_verdicts(*verdicts: Any) -> str:
    """Combine multiple verdicts with strict precedence: FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS.

    If no verdicts are supplied, Fail-Closed to INCOMPLETE.
    """
    if not verdicts:
        return "INCOMPLETE"
    normalized = [normalize_verdict(v) for v in verdicts]
    return max(normalized, key=lambda v: VERDICT_PRIORITY[v])


def evaluate_core_field_verdict(
    checks_snapshot: list[dict[str, Any]] | None,
    *,
    focus_fields: list[str] | None = None,
    require_core_checks: bool = False,
) -> dict[str, Any]:
    """Evaluate core-field verdict (`coreFieldVerdict`) from checks_snapshot.

    Strict rules:
    - Any unexempted FAIL/BOTH_DIFF/NEW_PLATFORM_ERR/unknown status -> FAIL.
    - Any unexempted OLD_PLATFORM_DIFF -> REVIEW_REQUIRED.
    - Empty checks when `require_core_checks=True` -> INCOMPLETE (never default to PASS).
    - All checks matched or validly exempted -> PASS.
    """
    focus = parse_core_fields(focus_fields) if focus_fields is not None else list(DEFAULT_CORE_FIELDS)
    raw_checks = [c for c in (checks_snapshot or []) if isinstance(c, dict)]

    focus_set = set(focus)
    selected = [c for c in raw_checks if str(c.get("fieldKey") or "") in focus_set]
    if not selected:
        selected = raw_checks

    core_fields: list[dict[str, Any]] = []
    diff_core_fields: list[dict[str, Any]] = []
    reasons: list[str] = []
    matched_count = 0
    exempted_count = 0
    has_fail = False
    has_review = False
    fail_count = 0

    for check in selected:
        field_key = str(check.get("fieldKey") or "")
        field_label = str(check.get("fieldLabel") or field_key)
        status = str(check.get("status") or "").strip()
        exempted = bool(check.get("exempted"))
        is_match = status in NON_BLOCKING_CHECK_STATUSES
        is_consistent = is_match or exempted

        if exempted:
            exempted_count += 1
        elif is_match:
            matched_count += 1
        elif status in REVIEW_CHECK_STATUSES:
            has_review = True
        else:
            # FAIL_CHECK_STATUSES or any unknown/empty non-matching status -> Fail-Closed FAIL.
            has_fail = True
            fail_count += 1

        old_val = str(
            check.get("oldPdfValue")
            if check.get("oldPdfValue") not in (None, "")
            else (check.get("oldValue") or "")
        )
        new_val = str(
            check.get("newPdfValue")
            if check.get("newPdfValue") not in (None, "")
            else (check.get("newValue") or "")
        )
        exempt_reason = str(check.get("exemptReason") or "")
        entry: dict[str, Any] = {
            "fieldKey": field_key,
            "fieldLabel": field_label,
            "oldValue": old_val,
            "newValue": new_val,
            "oldPdfValue": old_val,
            "newPdfValue": new_val,
            "consistent": is_consistent,
            "status": "EXEMPTED" if exempted else ("MATCH" if is_match else (status or "DIFF")),
            "rawStatus": status,
            "exempted": exempted,
            "exemptReason": exempt_reason,
            "oldPage": check.get("oldPage") or check.get("page"),
            "newPage": check.get("newPage") or check.get("page"),
            "note": str(exempt_reason or check.get("note") or ""),
        }
        core_fields.append(entry)
        if not is_consistent:
            diff_core_fields.append(entry)

    is_incomplete = bool(require_core_checks and len(core_fields) == 0)
    if has_fail:
        reasons.append(f"存在 {fail_count} 项未豁免核心字段不一致")
    if is_incomplete:
        reasons.append("缺失核心字段核验结果，无法判定核心字段一致性")
    if has_review:
        reasons.append("存在未豁免老版本核心字段差异待复核")

    core_verdict = resolve_standard_verdict(
        has_confirmed_fail=has_fail,
        is_incomplete=is_incomplete,
        needs_review=has_review,
    )
    consistent = core_verdict == "PASS"
    return {
        "coreFieldVerdict": core_verdict,
        "consistent": consistent,
        "verdict": legacy_report_verdict(core_verdict),
        "verdictLabel": verdict_label(core_verdict),
        "focusFields": focus,
        "coreFieldSummary": {
            "total": len(core_fields),
            "matched": matched_count,
            "exempted": exempted_count,
            "diff": len(diff_core_fields),
        },
        "coreFields": core_fields,
        "diffCoreFields": diff_core_fields,
        "reasons": reasons,
        "blockingCount": fail_count,
    }


def _diff_is_incomplete_signal(diff: dict[str, Any]) -> bool:
    diff_type = str(diff.get("diffType") or "").strip().lower()
    ev = diff.get("evidence") if isinstance(diff.get("evidence"), dict) else {}
    kind = str(ev.get("kind") or "").strip().lower()
    if diff_type in {"uninspected", "coverage_gap", "ocr_error", "parse_error"}:
        return True
    if kind in _INCOMPLETE_EVIDENCE_KINDS:
        return True
    if bool(ev.get("ocrFailed")) or bool(ev.get("parseFailed")) or bool(ev.get("garbled")):
        return True
    return False


def _diff_is_high_risk_substantive(diff: dict[str, Any], *, trust_informational: bool) -> bool:
    diff_type = str(diff.get("diffType") or "").strip()
    risk = str(diff.get("risk") or "").strip().lower()
    ev = diff.get("evidence") if isinstance(diff.get("evidence"), dict) else {}
    kind = str(ev.get("kind") or "").strip().lower()
    informational = bool(ev.get("informational"))

    if trust_informational and kind == "undecodable_image_pair":
        return False
    if trust_informational and risk == "low" and informational:
        return False
    if diff_type in _LOW_RISK_LAYOUT_DIFF_TYPES and risk == "low":
        return False

    if risk == "high" and diff_type in SUBSTANTIVE_DIFF_TYPES:
        return True

    # Non-informational QR payload, electronic signature, stamp, or numeric/table value changes are always FAIL.
    if diff_type in {"qr", "numeric"} and not informational:
        return True
    if diff_type == "table_data" and risk in {"high", "medium", ""} and not informational:
        if risk == "high" or str(diff.get("oldText") or "") != str(diff.get("newText") or ""):
            return True
    if diff_type in {"graphic", "pdf_object"} and not informational:
        blob = " ".join(
            [
                kind,
                str(diff.get("fieldKey") or ""),
                str(diff.get("fieldLabel") or ""),
                str(diff.get("oldText") or ""),
                str(diff.get("newText") or ""),
            ]
        ).lower()
        if any(kw in blob for kw in _HIGH_RISK_OBJECT_KEYWORDS):
            return True

    return False


def _diff_is_substantive_any(diff: dict[str, Any], *, trust_informational: bool) -> bool:
    diff_type = str(diff.get("diffType") or "").strip()
    risk = str(diff.get("risk") or "").strip().lower()
    ev = diff.get("evidence") if isinstance(diff.get("evidence"), dict) else {}
    kind = str(ev.get("kind") or "").strip().lower()
    if diff_type not in SUBSTANTIVE_DIFF_TYPES:
        return False
    if trust_informational and kind == "undecodable_image_pair":
        return False
    if trust_informational and risk == "low" and bool(ev.get("informational")):
        return False
    return True


def _coverage_has_incomplete_signal(
    coverage: dict[str, Any] | None,
    coverage_completeness: dict[str, Any] | None,
    uninspected_regions: list[dict[str, Any]] | None,
) -> tuple[bool, bool, bool, list[str]]:
    """Return (integrity_failed, is_incomplete, needs_review, reasons).

    Strictly aligned with Engine v3.1 (`engine.py:_evaluate_verdict` & `coverage_contract.py`):
    - `integrity == "failed"` -> FAIL (`integrity_failed=True`).
    - Channel `"failed"` OR `blocking=True` uninspected region (or `blockingUninspectedCount > 0`)
      -> INCOMPLETE (`is_incomplete=True`, P1).
    - `passEligible is False` / `partially_verified` / `degraded` / `skipped_by_mode` /
      non-blocking substantive `uninspectedRegions` (without any failed channel or blocking gap,
      e.g. B0_fwd cross-orientation reflow) -> REVIEW_REQUIRED (`needs_review=True`, P2),
      NEVER PASS and NEVER wrongly inflated to INCOMPLETE.
    """
    reasons: list[str] = []
    integrity_failed = False
    is_incomplete = False
    needs_review = False

    cov = coverage if isinstance(coverage, dict) else {}
    cov_comp = coverage_completeness if isinstance(coverage_completeness, dict) else {}
    regions = list(uninspected_regions or [])
    if not regions and isinstance(cov_comp.get("uninspectedRegions"), list):
        regions = [r for r in cov_comp["uninspectedRegions"] if isinstance(r, dict)]

    # Merge channel states from coverageCompleteness.channels if top-level coverage is absent
    effective_cov = dict(cov)
    if not effective_cov and isinstance(cov_comp.get("byModule"), dict):
        effective_cov = dict(cov_comp["byModule"])
    elif not effective_cov and isinstance(cov_comp.get("channels"), dict):
        for ch_name, ch_obj in cov_comp["channels"].items():
            if isinstance(ch_obj, dict) and ch_obj.get("status"):
                effective_cov[ch_name] = ch_obj["status"]

    if normalize_coverage_state(effective_cov.get("integrity")) == "failed":
        integrity_failed = True
        reasons.append("数字签章完整性校验失败")

    failed_channels: list[str] = []
    partial_channels: list[str] = []
    if effective_cov:
        for key in ("text", "tables", "vectors", "images", "visual", "objects", "qr", "ocr", "stamps"):
            if key not in effective_cov:
                continue
            st = normalize_coverage_state(effective_cov.get(key))
            if st == "failed":
                failed_channels.append(key)
            elif st in {"degraded", "partially_verified", "skipped_by_mode", "not_run"}:
                partial_channels.append(f"{key}={st}")

    blocking_regions = [r for r in regions if isinstance(r, dict) and bool(r.get("blocking"))]
    non_blocking_substantive = [
        r
        for r in regions
        if isinstance(r, dict) and not bool(r.get("blocking")) and is_substantive_uninspected_region(r)
    ]
    blocking_count_meta = int(cov_comp.get("blockingUninspectedCount") or 0) if cov_comp else 0

    if failed_channels:
        is_incomplete = True
        reasons.append(f"核验通道执行失败：{', '.join(failed_channels)}")
    if blocking_regions or blocking_count_meta > 0:
        is_incomplete = True
        reasons.append(f"存在 {max(len(blocking_regions), blocking_count_meta)} 处阻断性未检查区域")

    if partial_channels:
        needs_review = True
        reasons.append(f"部分核验通道未达完整 verified：{', '.join(partial_channels)}")
    if non_blocking_substantive:
        needs_review = True
        reasons.append(f"存在 {len(non_blocking_substantive)} 处非阻断未检查区域待复核")

    if cov_comp and cov_comp.get("passEligible") is False:
        if not is_incomplete:
            needs_review = True
            if not any("passEligible" in r or "复核" in r or "未达完整" in r for r in reasons):
                reasons.append("覆盖度契约 passEligible=False，拒绝判为一致，需人工复核")
    elif effective_cov and not is_coverage_complete_for_pass(effective_cov, regions):
        if not is_incomplete:
            needs_review = True
            if not any("覆盖" in r or "未达完整" in r or "未检" in r for r in reasons):
                reasons.append("文档核验覆盖度未达完整 PASS 条件，需人工复核")

    return integrity_failed, is_incomplete, needs_review, reasons


def _inspect_findings(findings: list[Any]) -> tuple[bool, bool, bool, int, list[str]]:
    """Inspect BatchJobFindingRow or dict findings (both core & non-core)."""
    has_fail = False
    is_incomplete = False
    needs_review = False
    blocking = 0
    reasons: list[str] = []

    for f in findings:
        if isinstance(f, dict):
            status = str(f.get("status") or "open").strip().lower()
            severity = str(f.get("severity") or "").strip().lower()
            section = str(f.get("section") or "")
            field_key = str(f.get("fieldKey") or f.get("field_key") or "")
            field_label = str(f.get("fieldLabel") or f.get("field_label") or "")
            basis = str(f.get("basis") or "")
            pos = f.get("positionJson") if isinstance(f.get("positionJson"), dict) else (
                f.get("position_json") if isinstance(f.get("position_json"), dict) else {}
            )
        else:
            status = str(getattr(f, "status", "open") or "open").strip().lower()
            severity = str(getattr(f, "severity", "") or "").strip().lower()
            section = str(getattr(f, "section", "") or "")
            field_key = str(getattr(f, "field_key", "") or "")
            field_label = str(getattr(f, "field_label", "") or "")
            basis = str(getattr(f, "basis", "") or "")
            pos = getattr(f, "position_json", None)
            pos = pos if isinstance(pos, dict) else {}

        if status == "exempted":
            continue

        blob = " ".join([section, field_key, field_label, basis, str(pos.get("diffType") or ""), str(pos.get("kind") or "")]).lower()
        if any(kw in blob for kw in _INCOMPLETE_KEYWORDS):
            is_incomplete = True
            reasons.append(f"发现核验不完整/解析异常记录：{field_label or field_key or section}")
        elif severity in {"blocker", "high", "critical"} or any(kw in blob for kw in _HIGH_RISK_OBJECT_KEYWORDS):
            has_fail = True
            blocking += 1
        elif severity in {"major", "medium", "warning"}:
            needs_review = True
        elif section and section != "版式样式":
            needs_review = True

    if has_fail:
        reasons.append(f"存在 {blocking} 项未豁免高风险差异记录")
    if needs_review and not has_fail:
        reasons.append("存在未豁免中风险差异记录待复核")

    return has_fail, is_incomplete, needs_review, blocking, reasons


def evaluate_document_verdict(
    *,
    compare_result: dict[str, Any] | None = None,
    compare_diffs: list[dict[str, Any]] | None = None,
    engine_verdict: str | None = None,
    task_status: str | None = None,
    execution_status: str | None = None,
    coverage: dict[str, Any] | None = None,
    coverage_completeness: dict[str, Any] | None = None,
    uninspected_regions: list[dict[str, Any]] | None = None,
    record_verdict: str | None = None,
    findings: list[Any] | None = None,
    trust_informational: bool = True,
    source_label: str = "文档比对",
) -> dict[str, Any]:
    """Evaluate document-level verdict (`documentVerdict`) under Fail-Closed rules."""
    has_confirmed_fail = False
    is_incomplete = False
    needs_review = False
    blocking_count = 0
    reasons: list[str] = []

    res = compare_result if isinstance(compare_result, dict) else None
    summary = res.get("summary") if (res and isinstance(res.get("summary"), dict)) else {}

    resolved_cov = coverage if isinstance(coverage, dict) else (
        summary.get("coverage") if isinstance(summary.get("coverage"), dict) else None
    )
    resolved_cov_comp = coverage_completeness if isinstance(coverage_completeness, dict) else (
        summary.get("coverageCompleteness") if isinstance(summary.get("coverageCompleteness"), dict) else None
    )
    resolved_uninspected = uninspected_regions
    if resolved_uninspected is None and isinstance(resolved_cov_comp, dict):
        raw_regions = resolved_cov_comp.get("uninspectedRegions")
        if isinstance(raw_regions, list):
            resolved_uninspected = [r for r in raw_regions if isinstance(r, dict)]

    # 1. Execution / task status & preflight parse failures.
    if task_status is not None and str(task_status).strip().lower() in {"failed", "cancelled", "error"}:
        is_incomplete = True
        reasons.append(f"{source_label}任务执行状态为 {task_status}，未能完成核验")
    if execution_status is not None and str(execution_status).strip().upper() in {"FAILED", "INTERRUPTED"}:
        is_incomplete = True
        reasons.append(f"{source_label}批处理执行状态为 {execution_status}，未能完成核验")

    if res is not None:
        preflight = res.get("preflight")
        if isinstance(preflight, dict):
            for side in ("old", "new"):
                side_pre = preflight.get(side)
                if isinstance(side_pre, dict) and side_pre.get("ok") is False:
                    is_incomplete = True
                    reasons.append(f"{source_label} {side} PDF 解析失败：{side_pre.get('error') or 'unknown'}")

    # 2. Coverage, uninspected regions & unresolved conflicts.
    cov_integrity_fail, cov_incomplete, cov_review, cov_reasons = _coverage_has_incomplete_signal(
        resolved_cov, resolved_cov_comp, resolved_uninspected
    )
    if cov_integrity_fail:
        has_confirmed_fail = True
        blocking_count += 1
    if cov_incomplete:
        is_incomplete = True
    if cov_review:
        needs_review = True
    reasons.extend(cov_reasons)

    if res is not None and isinstance(res.get("unresolvedConflicts"), list) and len(res["unresolvedConflicts"]) > 0:
        needs_review = True
        reasons.append(f"{source_label}存在 {len(res['unresolvedConflicts'])} 处未决跨源证据冲突待复核")

    # 3. Engine verdict signal.
    raw_engine_v = engine_verdict
    if raw_engine_v is None and res is not None:
        raw_engine_v = res.get("standardVerdict") or res.get("verdictCode") or res.get("verdict")
    engine_std = normalize_verdict(raw_engine_v) if raw_engine_v is not None else None
    if engine_std == "INCOMPLETE":
        is_incomplete = True
        reasons.append(f"{source_label}引擎结论为无法判定（{raw_engine_v}）")
    elif engine_std == "REVIEW_REQUIRED":
        needs_review = True
        reasons.append(f"{source_label}引擎结论为需复核（{raw_engine_v}）")

    # 4. Diffs inspection.
    is_strict_mode = (
        str((res or {}).get("verificationMode") or summary.get("verificationMode") or "").strip().lower() == "strict"
    )
    diffs_list: list[dict[str, Any]] | None = None
    if compare_diffs is not None:
        diffs_list = [d for d in compare_diffs if isinstance(d, dict)]
    elif res is not None and isinstance(res.get("diffs"), list):
        diffs_list = [d for d in res["diffs"] if isinstance(d, dict)]
    if not is_strict_mode and diffs_list:
        is_strict_mode = any(
            isinstance(d.get("evidence"), dict) and bool(d["evidence"].get("strictMode"))
            for d in diffs_list
        )

    if diffs_list is not None:
        active_diffs = [
            d
            for d in diffs_list
            if not bool(d.get("exempted")) and (is_strict_mode or not _is_layout_shift_diff(d))
        ]
        incomplete_diffs = [d for d in active_diffs if _diff_is_incomplete_signal(d)]
        high_subst = [
            d
            for d in active_diffs
            if not _diff_is_incomplete_signal(d)
            and (
                _diff_is_high_risk_substantive(d, trust_informational=trust_informational and not is_strict_mode)
                or (is_strict_mode and str(d.get("diffType") or "").strip().lower() in {"layout", "technical"})
            )
        ]
        subst_any = [
            d
            for d in active_diffs
            if not _diff_is_incomplete_signal(d)
            and (
                _diff_is_substantive_any(d, trust_informational=trust_informational and not is_strict_mode)
                or (is_strict_mode and str(d.get("diffType") or "").strip().lower() in {"layout", "technical"})
            )
        ]

        if incomplete_diffs:
            is_incomplete = True
            reasons.append(f"{source_label}检出 {len(incomplete_diffs)} 项未检区域/OCR或解析异常")
        if high_subst:
            has_confirmed_fail = True
            blocking_count += len(high_subst)
            reasons.append(f"{source_label}检出 {len(high_subst)} 项未豁免高风险实质差异")
        elif engine_std == "FAIL" and subst_any:
            has_confirmed_fail = True
            blocking_count += len(subst_any)
            reasons.append(f"{source_label}后端裁定为不一致且仍有 {len(subst_any)} 项未豁免实质差异")
        elif not trust_informational and subst_any:
            needs_review = True
            reasons.append(f"{source_label}存在 {len(subst_any)} 项未豁免实质差异待复核")

        if any(
            bool(d.get("needsReview"))
            and not _diff_is_incomplete_signal(d)
            and not (
                str(d.get("diffType") or "").strip() in _LOW_RISK_LAYOUT_DIFF_TYPES
                and str(d.get("risk") or "").strip().lower() == "low"
                and trust_informational
                and bool((d.get("evidence") or {}).get("informational"))
            )
            for d in active_diffs
        ):
            needs_review = True
            if not any("复核" in r for r in reasons):
                reasons.append(f"{source_label}存在待复核差异项")
    elif engine_std == "FAIL":
        # Engine said FAIL and no diff list was provided to prove exemption -> Fail-Closed FAIL.
        has_confirmed_fail = True
        blocking_count += 1
        reasons.append(f"{source_label}引擎裁定为不一致")

    # 5. Findings fallback (when provided, inspect both core and non-core findings).
    if findings:
        filtered_findings = [
            f
            for f in findings
            if is_strict_mode or not (isinstance(f, dict) and _is_layout_shift_diff(f))
        ]
        f_fail, f_inc, f_rev, f_blk, f_reasons = _inspect_findings(filtered_findings)
        if f_fail:
            has_confirmed_fail = True
            blocking_count += f_blk
        if f_inc:
            is_incomplete = True
        if f_rev:
            needs_review = True
        reasons.extend(f_reasons)

    # 6. Persisted record verdict fallback when no task/engine result or diff list overrides it.
    if record_verdict is not None:
        rec_std = normalize_verdict(record_verdict)
        if rec_std == "FAIL":
            # Only suppress record_verdict=FAIL if we have an explicit diff list AND engine result showing all diffs exempted.
            if diffs_list is None or len(diffs_list) == 0:
                has_confirmed_fail = True
                blocking_count = max(blocking_count, 1)
                reasons.append("归档记录结论为不一致（FAIL）")
        elif rec_std == "INCOMPLETE":
            is_incomplete = True
            reasons.append("归档记录结论为无法判定（INCOMPLETE）")
        elif rec_std == "REVIEW_REQUIRED":
            needs_review = True
            reasons.append("归档记录结论为需复核（REVIEW_REQUIRED）")

    # 7. Fail-Closed when no authoritative document evidence is present at all.
    has_any_signal = any(
        x is not None
        for x in (res, diffs_list, engine_std, resolved_cov, resolved_cov_comp, record_verdict)
    ) or bool(findings)
    if not has_any_signal:
        is_incomplete = True
        reasons.append(f"{source_label}缺少有效核验依据，默认无法判定（Fail-Closed）")

    doc_verdict = resolve_standard_verdict(
        has_confirmed_fail=has_confirmed_fail,
        is_incomplete=is_incomplete,
        needs_review=needs_review,
    )
    return {
        "documentVerdict": doc_verdict,
        "reasons": reasons,
        "blockingDiffCount": blocking_count,
    }


def evaluate_final_verdict(
    *,
    checks_snapshot: list[dict[str, Any]] | None = None,
    focus_fields: list[str] | None = None,
    require_core_checks: bool = False,
    compare_result: dict[str, Any] | None = None,
    compare_diffs: list[dict[str, Any]] | None = None,
    engine_verdict: str | None = None,
    task_status: str | None = None,
    execution_status: str | None = None,
    coverage: dict[str, Any] | None = None,
    coverage_completeness: dict[str, Any] | None = None,
    uninspected_regions: list[dict[str, Any]] | None = None,
    record_verdict: str | None = None,
    findings: list[Any] | None = None,
    trust_informational: bool = True,
    source_label: str = "文档比对",
) -> dict[str, Any]:
    """Single authoritative entrypoint computing coreFieldVerdict, documentVerdict, finalVerdict & alertLevel.

    Strict precedence:
        FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS
    """
    core_eval = evaluate_core_field_verdict(
        checks_snapshot,
        focus_fields=focus_fields,
        require_core_checks=require_core_checks,
    )
    core_verdict = core_eval["coreFieldVerdict"]

    # Determine whether document-level signals exist; if only checks_snapshot was supplied
    # (e.g., manual archive without compare_task_id and with explicit compare_diffs_snapshot=[]),
    # pass compare_diffs explicitly so documentVerdict evaluates it cleanly instead of failing closed on None.
    effective_diffs = compare_diffs
    if (
        effective_diffs is None
        and compare_result is None
        and engine_verdict is None
        and coverage is None
        and coverage_completeness is None
        and record_verdict is None
        and not findings
        and checks_snapshot is not None
        and len([c for c in checks_snapshot if isinstance(c, dict)]) > 0
    ):
        effective_diffs = []

    doc_eval = evaluate_document_verdict(
        compare_result=compare_result,
        compare_diffs=effective_diffs,
        engine_verdict=engine_verdict,
        task_status=task_status,
        execution_status=execution_status,
        coverage=coverage,
        coverage_completeness=coverage_completeness,
        uninspected_regions=uninspected_regions,
        record_verdict=record_verdict,
        findings=findings,
        trust_informational=trust_informational,
        source_label=source_label,
    )
    doc_verdict = doc_eval["documentVerdict"]

    final_verdict = combine_verdicts(core_verdict, doc_verdict)
    alert_level = alert_level_for_verdict(final_verdict)
    reasons = list(dict.fromkeys([*core_eval["reasons"], *doc_eval["reasons"]]))
    blocking_count = int(core_eval["blockingCount"]) + int(doc_eval["blockingDiffCount"])

    return {
        "coreFieldVerdict": core_verdict,
        "documentVerdict": doc_verdict,
        "finalVerdict": final_verdict,
        "finalVerdictLabel": verdict_label(final_verdict),
        "alertLevel": alert_level,
        "consistent": final_verdict == "PASS",
        "legacyVerdict": legacy_report_verdict(final_verdict),
        "reasons": reasons,
        "blockingDiffCount": blocking_count,
        "coreFieldEvaluation": core_eval,
    }

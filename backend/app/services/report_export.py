from __future__ import annotations

import base64
import csv
import html
import io
import zipfile
from datetime import datetime, timezone
from typing import Any

from app.core.config import Settings
from app.services.evidence_crop import resolve_evidence_file

# ---------------------------------------------------------------------------
# Unified Chinese display mappings (presentation only; underlying codes stay intact)
# ---------------------------------------------------------------------------

_VERDICT_TEXT: dict[str, str] = {
    "PASS": "一致",
    "CONSISTENT": "一致",
    "MATCH": "一致",
    "FAIL": "不一致",
    "INCONSISTENT": "不一致",
    "HAS_DIFFERENCES": "不一致",
    "REVIEW_REQUIRED": "需复核",
    "NEEDS_REVIEW": "需复核",
    "INCOMPLETE": "无法判定",
    "INDETERMINATE": "无法判定",
    "PENDING_RETEST": "待复测",
    "FAILED": "执行失败",
    "INTERRUPTED": "已中断",
    "SKIPPED": "已跳过",
    "PENDING": "排队中",
    "RUNNING": "执行中",
}

_CHECK_STATUS_LABELS: dict[str, str] = {
    "MATCH": "一致",
    "CONSISTENT": "一致",
    "PASS": "一致",
    "OLD_MATCH_XML_ONLY": "基准一致",
    "NEW_MATCH_XML_ONLY": "目标一致",
    "XML_ONLY": "仅源数据",
    "BOTH_DIFF": "双端差异",
    "DIFF": "存在差异",
    "INCONSISTENT": "不一致",
    "FAIL": "不一致",
    "OLD_PLATFORM_DIFF": "基准差异",
    "NEW_PLATFORM_ERR": "目标异常",
    "REVIEW_REQUIRED": "需复核",
    "NEEDS_REVIEW": "需复核",
    "INCOMPLETE": "无法判定",
    "INDETERMINATE": "无法判定",
    "PENDING_RETEST": "待复测",
    "EXEMPTED": "已豁免",
    "MISSING": "缺失",
    "ERROR": "异常",
}

_CONSISTENT_CHECK_STATUSES = frozenset(
    {"MATCH", "CONSISTENT", "PASS", "OLD_MATCH_XML_ONLY", "NEW_MATCH_XML_ONLY", "XML_ONLY"}
)

_ENGINE_TEXT: dict[str, str] = {
    "ai_final": "AI 终验",
    "rule_fallback": "规则降级终验",
    "local_ocr_preview": "仅本地 OCR 预览（不作为双版本一致结论）",
}

_BATCH_STATUS_LABELS: dict[str, str] = {
    "COMPLETED": "已完成",
    "COMPLETED_WITH_ERRORS": "完成（含异常）",
    "FAILED": "执行失败",
    "INTERRUPTED": "已中断",
    "CANCELLED": "已取消",
    "RUNNING": "执行中",
    "PENDING": "排队中",
}

_EXEC_STATUS_LABELS: dict[str, str] = {
    "SUCCESS": "已完成",
    "FAILED": "执行失败",
    "INTERRUPTED": "已中断",
    "SKIPPED": "已跳过",
    "PENDING": "排队中",
    "RUNNING": "执行中",
}

_TRIGGER_LABELS: dict[str, str] = {
    "MANUAL": "手动触发",
    "SCHEDULED": "定时调度",
    "RESUME": "断点续跑",
}

_RISK_LABELS: dict[str, str] = {
    "HIGH": "高风险",
    "BLOCKER": "高风险",
    "CRITICAL": "高风险",
    "MEDIUM": "中风险",
    "MAJOR": "中风险",
    "LOW": "低风险",
    "MINOR": "低风险",
    "INFO": "提示",
    "INFORMATIONAL": "提示",
    "NONE": "提示",
}

_DIFF_TYPE_LABELS: dict[str, str] = {
    "text": "文本差异",
    "table": "表格差异",
    "semantic": "语义字段差异",
    "graphic": "图像差异",
    "image": "图像差异",
    "visual": "视觉差异",
    "stamp": "印章差异",
    "seal": "印章差异",
    "qr": "二维码差异",
    "barcode": "条码差异",
    "pdf_object": "PDF 对象差异",
    "page_structure": "页面结构差异",
}

_DOC_TYPE_LABELS: dict[str, str] = {
    "policy_contract": "电子保单",
    "product_manual": "产品说明书",
    "general": "通用文档",
    "generic": "通用文档",
}

_NON_CORE_NOISE_DIFF_TYPES = frozenset(
    {"metadata", "page_geometry", "layout", "formatting", "style", "whitespace", "visual_only"}
)


def format_check_status_zh(status: object, *, exempted: bool = False) -> str:
    """Map any core-field check status code to unified Chinese display text."""
    if exempted:
        return "已豁免"
    raw = str(status or "").strip()
    if not raw:
        return "—"
    upper = raw.upper()
    if upper in _CHECK_STATUS_LABELS:
        return _CHECK_STATUS_LABELS[upper]
    return raw


def format_verdict_zh(
    verdict: object,
    *,
    exec_status: object = None,
    fallback_label: object = None,
) -> str:
    """Map any verdict or execution status code to unified Chinese display text."""
    raw = str(verdict or "").strip()
    if raw:
        upper = raw.upper()
        if upper in _VERDICT_TEXT:
            return _VERDICT_TEXT[upper]
        if raw in {"一致", "不一致", "需复核", "无法判定", "待复测", "执行失败", "已中断", "已跳过", "排队中", "执行中"}:
            return raw
    exec_raw = str(exec_status or "").strip().upper()
    if exec_raw in _EXEC_STATUS_LABELS and exec_raw != "SUCCESS":
        return _EXEC_STATUS_LABELS[exec_raw]
    fb = str(fallback_label or "").strip()
    if fb:
        fb_upper = fb.upper()
        if fb_upper in _VERDICT_TEXT:
            return _VERDICT_TEXT[fb_upper]
        return fb
    return "—"


def format_risk_zh(risk: object, *, exempted: bool = False) -> str:
    if exempted:
        return "已豁免"
    raw = str(risk or "").strip()
    if not raw:
        return "低风险"
    return _RISK_LABELS.get(raw.upper(), raw)


def format_diff_type_zh(diff_type: object) -> str:
    raw = str(diff_type or "").strip()
    if not raw:
        return "文本差异"
    return _DIFF_TYPE_LABELS.get(raw.lower(), raw)


def format_doc_type_zh(doc_type: object) -> str:
    raw = str(doc_type or "").strip()
    if not raw:
        return "电子保单"
    return _DOC_TYPE_LABELS.get(raw.lower(), raw)


def format_exec_status_zh(status: object) -> str:
    raw = str(status or "").strip()
    if not raw:
        return "未知"
    return _EXEC_STATUS_LABELS.get(raw.upper(), raw)


def _normalize_match_text(text: object) -> str:
    return "".join(str(text or "").split()).lower()


def _check_old_val(chk: dict[str, Any]) -> str:
    val = chk.get("oldPdfValue")
    if val is None or str(val) == "":
        val = chk.get("oldValue")
    return "" if val is None else str(val)


def _check_new_val(chk: dict[str, Any]) -> str:
    val = chk.get("newPdfValue")
    if val is None or str(val) == "":
        val = chk.get("newValue")
    return "" if val is None else str(val)


def _check_exempt_reason(chk: dict[str, Any]) -> str:
    reason = str(chk.get("exemptReason") or "").strip()
    if reason:
        return reason
    if bool(chk.get("exempted")):
        return str(chk.get("note") or "").strip()
    return ""


def _evaluate_core_matrix_rows(core_fields: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute core-matrix-only verdict, counts, diff fields, and reasons."""
    matched = 0
    exempted = 0
    diff_rows: list[dict[str, Any]] = []
    has_fail = False
    has_review = False
    for chk in core_fields:
        exempt = bool(chk.get("exempted"))
        raw_st = str(chk.get("rawStatus") or chk.get("status") or "").strip().upper()
        if exempt:
            exempted += 1
        elif raw_st in _CONSISTENT_CHECK_STATUSES:
            matched += 1
        elif raw_st == "OLD_PLATFORM_DIFF":
            has_review = True
            diff_rows.append(chk)
        else:
            has_fail = True
            diff_rows.append(chk)

    if has_fail:
        verdict = "FAIL"
    elif not core_fields:
        verdict = "INCOMPLETE"
    elif has_review:
        verdict = "REVIEW_REQUIRED"
    else:
        verdict = "PASS"

    reasons: list[str] = []
    if has_fail:
        labels = "、".join(
            str(d.get("fieldLabel") or d.get("fieldKey") or "")
            for d in diff_rows[:6]
            if (d.get("fieldLabel") or d.get("fieldKey"))
        )
        suffix = f" 等 {len(diff_rows)} 项" if len(diff_rows) > 6 else ""
        reasons.append(f"核心核验矩阵存在 {len(diff_rows)} 项未豁免不一致：{labels}{suffix}")
    elif has_review:
        labels = "、".join(
            str(d.get("fieldLabel") or d.get("fieldKey") or "")
            for d in diff_rows[:6]
            if (d.get("fieldLabel") or d.get("fieldKey"))
        )
        reasons.append(f"核心核验矩阵存在基准文档字段差异待复核：{labels}")
    elif not core_fields:
        reasons.append("缺失核心核验矩阵字段结果，无法判定一致性")

    return {
        "verdict": verdict,
        "total": len(core_fields),
        "matched": matched,
        "exempted": exempted,
        "diff": len(diff_rows),
        "diffRows": diff_rows,
        "reasons": reasons,
    }


def filter_core_matrix_diffs(
    diffs: list[dict[str, Any]] | None,
    checks: list[dict[str, Any]] | None,
    *,
    allow_unfiltered_when_no_matrix: bool = False,
) -> list[dict[str, Any]]:
    """Filter engine diffs strictly to entries directly related to core comparison matrix fields.

    - Deduplicates by non-empty diff ID so findings are never double-counted.
    - When `checks` (core comparison matrix rows) is non-empty, keeps ONLY diffs that:
      1. Have an explicit `fieldKey` (or `evidence.fieldKey`) present in the core matrix, OR
      2. Have no conflicting `fieldKey` and match a core matrix `fieldLabel` (or `evidence.fieldLabel`), OR
      3. Have no `fieldKey`/`fieldLabel`, are not layout/metadata noise, and directly reference
         a core matrix field label or a differing core field's value (with page consistency if pages exist).
    - When `checks` is empty: returns deduplicated diffs only if `allow_unfiltered_when_no_matrix=True`
      (preserving single-document generic/document-level audits without a core matrix).
    """
    raw_diffs = [d for d in (diffs or []) if isinstance(d, dict)]
    if not raw_diffs:
        return []

    deduped: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for d in raw_diffs:
        did = str(d.get("id") or "").strip()
        if did:
            if did in seen_ids:
                continue
            seen_ids.add(did)
        deduped.append(d)

    core_checks = [c for c in (checks or []) if isinstance(c, dict)]
    if not core_checks:
        return deduped if allow_unfiltered_when_no_matrix else []

    key_to_label: dict[str, str] = {}
    label_to_key: dict[str, str] = {}
    diff_checks: list[dict[str, Any]] = []
    for chk in core_checks:
        fkey = str(chk.get("fieldKey") or "").strip()
        flabel = str(chk.get("fieldLabel") or "").strip()
        if fkey:
            key_to_label[fkey.lower()] = flabel or fkey
        if flabel:
            label_to_key[flabel] = fkey
        exempt = bool(chk.get("exempted"))
        st = str(chk.get("status") or "").strip().upper()
        if (not exempt) and st and st not in _CONSISTENT_CHECK_STATUSES:
            diff_checks.append(chk)

    matched: list[dict[str, Any]] = []
    for d in deduped:
        ev = d.get("evidence") if isinstance(d.get("evidence"), dict) else {}
        d_key = str(d.get("fieldKey") or ev.get("fieldKey") or "").strip()
        d_label = str(d.get("fieldLabel") or ev.get("fieldLabel") or "").strip()

        if d_key:
            if d_key.lower() in key_to_label:
                entry = dict(d)
                if not entry.get("fieldLabel"):
                    entry["fieldLabel"] = key_to_label[d_key.lower()]
                matched.append(entry)
            continue

        if d_label:
            if d_label in label_to_key:
                matched.append(dict(d))
            continue

        # Untagged engine diffs (no fieldKey/fieldLabel) can ONLY be associated with
        # differing core comparison matrix fields; never leak unrelated body prose
        # when all core matrix fields already match.
        if not diff_checks:
            continue

        diff_type = str(d.get("diffType") or "").strip().lower()
        if diff_type in _NON_CORE_NOISE_DIFF_TYPES:
            continue

        old_text_norm = _normalize_match_text(d.get("oldText"))
        new_text_norm = _normalize_match_text(d.get("newText"))
        combined_norm = f"{old_text_norm} {new_text_norm}".strip()
        if not combined_norm:
            continue

        matched_label: str | None = None
        d_old_p = d.get("oldPage")
        d_new_p = d.get("newPage")
        for chk in diff_checks:
            c_old_p = chk.get("oldPage")
            c_new_p = chk.get("newPage")
            if (
                d_old_p is not None
                and c_old_p is not None
                and d_new_p is not None
                and c_new_p is not None
                and d_old_p != c_old_p
                and d_new_p != c_new_p
            ):
                continue
            flabel = str(chk.get("fieldLabel") or "").strip()
            flabel_norm = _normalize_match_text(flabel)
            old_val_norm = _normalize_match_text(_check_old_val(chk))
            new_val_norm = _normalize_match_text(_check_new_val(chk))
            label_hit = len(flabel_norm) >= 2 and flabel_norm in combined_norm
            old_hit = len(old_val_norm) >= 2 and old_val_norm in old_text_norm
            new_hit = len(new_val_norm) >= 2 and new_val_norm in new_text_norm
            if label_hit or old_hit or new_hit:
                matched_label = flabel or str(chk.get("fieldKey") or "")
                break

        if matched_label is not None:
            entry = dict(d)
            if not entry.get("fieldLabel"):
                entry["fieldLabel"] = matched_label
            matched.append(entry)

    return matched


def _escape(value: object) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _safe_csv_cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    text = str(value).replace("\r", " ").replace("\n", " ")
    stripped = text.lstrip(" \t\x0b\x0c")
    if text[:1] in ("=", "+", "-", "@", "\t", "\r") or stripped[:1] in ("=", "+", "-", "@"):
        return f"'{text}"
    return text


def _safe_md_cell(value: object, *, max_len: int | None = None) -> str:
    text = "" if value is None else str(value)
    text = (
        text.replace("\r", " ")
        .replace("\n", " ")
        .replace("|", "/")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
    return text[:max_len] if max_len is not None else text


def _load_evidence_bytes(settings: Settings, rel_path: str | None) -> tuple[str, bytes] | None:
    raw = (rel_path or "").strip().lstrip("/")
    if not raw or "/" not in raw:
        return None
    record_id, filename = raw.split("/", 1)
    file_path = resolve_evidence_file(settings, record_id, filename)
    if file_path is None:
        return None
    try:
        return (filename, file_path.read_bytes())
    except OSError:
        return None


def _render_evidence_img(
    settings: Settings,
    rel_path: str | None,
    *,
    alt: str,
    embed_base64: bool,
    zip_files: dict[str, bytes] | None = None,
) -> str:
    loaded = _load_evidence_bytes(settings, rel_path)
    if loaded is None:
        return '<span class="muted">无局部截图</span>'
    filename, data = loaded
    if embed_base64:
        mime = "image/png" if filename.lower().endswith(".png") else "image/webp"
        b64 = base64.b64encode(data).decode("ascii")
        src = f"data:{mime};base64,{b64}"
    else:
        arc = f"evidence/{rel_path}"
        if zip_files is not None:
            zip_files[arc] = data
        src = arc
    return (
        f'<figure class="crop">'
        f'<figcaption>{_escape(alt)}</figcaption>'
        f'<img src="{_escape(src)}" alt="{_escape(alt)}" />'
        f"</figure>"
    )


def _render_diff_card(
    settings: Settings,
    d: dict[str, Any],
    *,
    embed_base64: bool,
    zip_files: dict[str, bytes] | None = None,
) -> str:
    exempt = bool(d.get("exempted"))
    risk_label = format_risk_zh(d.get("risk"), exempted=exempt)
    risk_upper = str(d.get("risk") or "low").strip().upper()
    badge_cls = "neutral" if exempt else ("fail" if risk_upper in {"HIGH", "BLOCKER", "CRITICAL", "MEDIUM", "MAJOR"} else "brand")
    ev = d.get("evidence") if isinstance(d.get("evidence"), dict) else {}
    ev_kind = str(ev.get("kind") or "")
    old_p = d.get("oldPage")
    new_p = d.get("newPage")
    scope_label = (
        "文档级对象/结构证据"
        if (old_p is None and new_p is None)
        else f"基准 P.{old_p or '-'} / 目标 P.{new_p or '-'}"
    )
    has_crops = bool(d.get("evidenceOldPath") or d.get("evidenceNewPath"))
    if has_crops:
        media_html = (
            "<div class='pair'>"
            + _render_evidence_img(
                settings,
                d.get("evidenceOldPath"),
                alt=f"基准 P.{old_p or '-'}",
                embed_base64=embed_base64,
                zip_files=zip_files,
            )
            + _render_evidence_img(
                settings,
                d.get("evidenceNewPath"),
                alt=f"目标 P.{new_p or '-'}",
                embed_base64=embed_base64,
                zip_files=zip_files,
            )
            + "</div>"
        )
    else:
        detail_parts: list[str] = []
        if ev_kind:
            detail_parts.append(f"证据类型={ev_kind}")
        if d.get("method"):
            detail_parts.append(f"检测方法={d.get('method')}")
        for k in ("reason", "attachmentName", "change", "cryptoStatus", "postSigModified", "changedKeys"):
            if ev.get(k) is not None and ev.get(k) != "":
                detail_parts.append(f"{k}={ev.get(k)}")
        if isinstance(ev.get("boxChanges"), dict) and ev["boxChanges"]:
            detail_parts.append(f"boxChanges={','.join(sorted(ev['boxChanges'].keys()))}")
        media_html = (
            f"<div class='doc-evidence'>"
            f"<strong>结构化证据</strong> · {_escape(scope_label)}"
            f"{(' · ' + _escape('；'.join(detail_parts))) if detail_parts else ''}"
            f"</div>"
        )
    title = str(d.get("fieldLabel") or format_diff_type_zh(d.get("diffType")))
    type_tag = format_diff_type_zh(d.get("diffType"))
    return (
        "<div class='diff-box'>"
        f"<div class='diff-head'>"
        f"<span>{_escape(title)} <span class='sub'>· {_escape(type_tag)} · {_escape(scope_label)}</span></span>"
        f"<span class='badge {badge_cls}'>{_escape(risk_label)}</span>"
        f"</div>"
        "<div class='diff-pair-text'>"
        f"<div><span class='diff-side'>基准</span><span>{_escape(d.get('oldText') or '—')}</span></div>"
        f"<div><span class='diff-side'>目标</span><span>{_escape(d.get('newText') or '—')}</span></div>"
        "</div>"
        f"{media_html}"
        "</div>"
    )


# ---------------------------------------------------------------------------
# Shared DESIGN.md-compliant CSS (Cut-Glass architectural sharp corners, 0px
# radius on panels/cards/tables/grids, 2px micro-chamfer only on badges,
# #2563eb brand blue, #0a7d32 success, #D2042D cherry red warning/danger,
# >=12px readable floor, zero external CDN links).
# ---------------------------------------------------------------------------

_SHARED_REPORT_CSS = (
    "*{box-sizing:border-box}"
    "body{font-family:'Inter','Source Han Sans SC','Noto Sans SC','PingFang SC','Microsoft YaHei','WenQuanYi Micro Hei',system-ui,sans-serif;"
    "background:#f2f7fe;color:#0b1220;margin:0;padding:28px 20px;line-height:1.65;font-size:14px;"
    "-webkit-font-smoothing:antialiased;-moz-osx-font-smoothing:grayscale}"
    ".wrap{max-width:1200px;margin:0 auto}"
    ".card{position:relative;background:#ffffff;border:1px solid #d5e0ef;border-radius:0;padding:24px 28px;margin-bottom:20px}"
    ".card::before,.card::after{content:'';position:absolute;width:8px;height:8px;border-color:rgba(37,99,235,0.45);border-style:solid;pointer-events:none}"
    ".card::before{top:-1px;left:-1px;border-width:1.5px 0 0 1.5px}"
    ".card::after{bottom:-1px;right:-1px;border-width:0 1.5px 1.5px 0}"
    "header.card{padding:24px 28px}"
    ".brand-line{font-size:12.5px;color:#2563eb;font-weight:600;letter-spacing:0.04em;margin-bottom:6px}"
    ".head-row{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;flex-wrap:wrap}"
    "h1,h2,h3{font-family:'Adobe Jenson Pro','EB Garamond','GenWanMin2 TC R','Noto Serif SC','Songti SC','SimSun',Georgia,serif;color:#0b1220;font-weight:600}"
    "h1{margin:0 0 6px;font-size:22px;line-height:1.35;letter-spacing:0.015em}"
    "h2{margin:0 0 14px;font-size:18px;line-height:1.4;letter-spacing:0.012em}"
    "h3{margin:0 0 4px;font-size:16px;line-height:1.45;letter-spacing:0.01em}"
    ".sub,.muted{font-size:12.5px;color:#475569;line-height:1.55}"
    ".mono{font-family:'Geist Mono','JetBrains Mono','Consolas',monospace;font-size:12.5px}"
    ".meta-grid{display:flex;flex-wrap:wrap;gap:8px 24px;margin-top:14px;padding-top:14px;border-top:1px solid #e2e9f3;font-size:13px;color:#334155}"
    ".kpi-grid{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:1px;background:#d5e0ef;border:1px solid #d5e0ef;border-radius:0;margin-bottom:20px}"
    ".kpi-grid.cols-4{grid-template-columns:repeat(4,minmax(0,1fr));margin-bottom:16px}"
    ".kpi-cell{background:#ffffff;padding:16px 18px;border-radius:0}"
    ".kpi-label{font-size:12.5px;color:#475569;margin-bottom:6px}"
    ".kpi-val{font-family:'Inter','Source Han Sans SC','Noto Sans SC',sans-serif;font-size:24px;font-weight:600;color:#0b1220;font-variant-numeric:tabular-nums lining-nums;line-height:1.2;letter-spacing:-0.02em}"
    ".kpi-sub{font-size:12px;color:#475569;margin-top:5px;font-variant-numeric:tabular-nums lining-nums}"
    ".kpi-ok{color:#0a7d32}.kpi-err{color:#D2042D}.kpi-brand{color:#2563eb}"
    ".badge{display:inline-flex;align-items:center;min-height:24px;padding:2px 9px;border-radius:2px;font-size:12px;font-weight:500;border:1px solid #d5e0ef;background:#f1f5fb;color:#334155;white-space:nowrap;line-height:1.4}"
    ".badge.pass{background:#eef8f2;color:#0a7d32;border-color:#c5e4d0}"
    ".badge.fail,.badge.warn{background:#fdf2f4;color:#D2042D;border-color:#f0c4cc}"
    ".badge.brand{background:#eff6ff;color:#1e40af;border-color:#bfdbfe}"
    ".badge.neutral,.badge.exempt{background:#f1f5fb;color:#475569;border-color:#d5e0ef}"
    ".table-wrap{overflow-x:auto;border:1px solid #e2e9f3;border-radius:0}"
    "table{width:100%;border-collapse:collapse;font-size:13.5px;background:#ffffff}"
    "th,td{border-bottom:1px solid #e2e9f3;padding:10px 12px;text-align:left;vertical-align:top;word-break:break-word}"
    "tbody tr:last-child td{border-bottom:none}"
    "th{background:#f1f5fb;color:#334155;font-size:13px;font-weight:600;border-bottom:1px solid #d5e0ef}"
    "tr.row-alert td{background:#fff8f9}"
    "tr.row-diff td{background:#fdf2f4}"
    ".num{font-family:'Inter','Source Han Sans SC','Noto Sans SC',sans-serif;font-variant-numeric:tabular-nums lining-nums;white-space:nowrap}"
    ".num-ok{color:#0a7d32;font-weight:600}.num-err{color:#D2042D;font-weight:600}.num-muted{color:#475569}"
    ".policy-link{color:#2563eb;font-weight:600;text-decoration:none}"
    ".policy-link:hover{text-decoration:underline;color:#1d4ed8}"
    ".note-cell{color:#334155;font-size:13px}"
    ".card-head{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;border-bottom:1px solid #e2e9f3;padding-bottom:12px;margin-bottom:14px}"
    ".card-head-right{display:flex;align-items:center;gap:10px;flex-shrink:0}"
    ".top-link{font-size:12.5px;color:#2563eb;text-decoration:none}"
    ".top-link:hover{text-decoration:underline}"
    ".callout{padding:11px 14px;border:1px solid #e2e9f3;border-radius:0;margin-bottom:14px;font-size:13px}"
    ".callout ul{margin:4px 0 0;padding-left:18px}"
    ".callout-alert{background:#fdf2f4;border-color:#f0c4cc;color:#9f1239}"
    ".callout-note{background:#fbfdff;border-color:#d5e0ef;color:#334155}"
    ".empty-state{padding:14px 16px;background:#fbfdff;border:1px solid #e2e9f3;border-radius:0;color:#475569;font-size:13px}"
    ".section-title{display:flex;justify-content:space-between;align-items:baseline;gap:12px;margin:24px 0 12px;flex-wrap:wrap}"
    ".sub-section-head{display:flex;justify-content:space-between;align-items:baseline;gap:10px;margin:18px 0 10px;padding-top:14px;border-top:1px solid #e2e9f3;flex-wrap:wrap}"
    ".sub-section-head h4{margin:0;font-family:'Adobe Jenson Pro','EB Garamond','GenWanMin2 TC R','Noto Serif SC',serif;font-size:15px;font-weight:600;color:#1e3a8a}"
    ".pair{display:grid;grid-template-columns:repeat(2,minmax(120px,1fr));gap:8px;margin-top:8px}"
    ".crop{margin:0;border:1px solid #d5e0ef;border-radius:0;padding:6px;background:#fbfdff}"
    ".crop figcaption{font-size:12px;color:#475569;margin-bottom:4px}"
    ".crop img{max-width:100%;height:auto;display:block;border-radius:0}"
    ".diff-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(360px,1fr));gap:12px}"
    ".diff-box{border:1px solid #d5e0ef;border-radius:0;padding:12px 14px;background:#fbfdff}"
    ".diff-head{display:flex;justify-content:space-between;align-items:flex-start;gap:8px;font-size:13.5px;font-weight:600;color:#0b1220;margin-bottom:8px}"
    ".diff-pair-text{display:grid;gap:4px;font-size:12.5px;color:#334155;word-break:break-word}"
    ".diff-side{display:inline-block;min-width:36px;color:#475569;font-weight:600;margin-right:6px}"
    ".doc-evidence{margin-top:10px;padding:8px 10px;border-radius:0;background:#f1f5fb;border:1px solid #d5e0ef;font-size:12px;color:#334155}"
    "footer{text-align:center;font-size:12.5px;color:#475569;padding:14px 0 24px}"
    "@media (max-width:960px){.kpi-grid{grid-template-columns:repeat(3,minmax(0,1fr))}.kpi-grid.cols-4{grid-template-columns:repeat(2,minmax(0,1fr))}}"
    "@media (max-width:600px){body{padding:16px 12px}.card{padding:18px 16px}.kpi-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.diff-grid{grid-template-columns:1fr}}"
    "@media print{body{background:#ffffff;padding:0}.card{break-inside:avoid;border-color:#cbd5e1}.top-link{display:none}}"
)


def _verdict_badge_class(verdict: str, exec_status: str = "") -> str:
    v = verdict.strip().upper()
    e = exec_status.strip().upper()
    if v in {"PASS", "CONSISTENT", "MATCH"}:
        return "pass"
    if v in {"FAIL", "INCONSISTENT", "HAS_DIFFERENCES", "INCOMPLETE", "INDETERMINATE", "REVIEW_REQUIRED", "NEEDS_REVIEW", "PENDING_RETEST"} or e in {"FAILED", "INTERRUPTED"}:
        return "fail"
    return "neutral"


def _render_html_report(
    settings: Settings,
    records: list[dict[str, Any]],
    *,
    embed_base64: bool,
    zip_files: dict[str, bytes] | None = None,
) -> str:
    now_str = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    sections: list[str] = []
    for rec in records:
        rid = str(rec.get("id") or "")
        checks_list = [c for c in (rec.get("checksSnapshot") or []) if isinstance(c, dict)]
        matrix_eval = _evaluate_core_matrix_rows(checks_list) if checks_list else None
        verdict = matrix_eval["verdict"] if matrix_eval is not None else str(rec.get("verdict") or "")
        verdict_cls = _verdict_badge_class(verdict)
        verdict_zh = format_verdict_zh(verdict)

        check_rows: list[str] = []
        for chk in checks_list:
            exempt = bool(chk.get("exempted"))
            raw_st = str(chk.get("rawStatus") or chk.get("status") or "").strip().upper()
            is_diff_row = (not exempt) and bool(raw_st) and raw_st not in _CONSISTENT_CHECK_STATUSES
            status_zh = format_check_status_zh(chk.get("rawStatus") or chk.get("status"), exempted=exempt)
            st_cls = "exempt" if exempt else ("fail" if is_diff_row else "pass")
            old_val = _check_old_val(chk)
            new_val = _check_new_val(chk)
            exempt_reason = _check_exempt_reason(chk)
            imgs = ""
            if chk.get("evidenceOldPath") or chk.get("evidenceNewPath"):
                imgs = (
                    '<div class="pair">'
                    + _render_evidence_img(
                        settings,
                        chk.get("evidenceOldPath"),
                        alt="基准局部",
                        embed_base64=embed_base64,
                        zip_files=zip_files,
                    )
                    + _render_evidence_img(
                        settings,
                        chk.get("evidenceNewPath"),
                        alt="目标局部",
                        embed_base64=embed_base64,
                        zip_files=zip_files,
                    )
                    + "</div>"
                )
            check_rows.append(
                f"<tr class='{'row-diff' if is_diff_row else ''}'>"
                f"<td><strong>{_escape(chk.get('fieldLabel') or chk.get('fieldKey'))}</strong>"
                f"<div class='sub mono'>{_escape(chk.get('fieldKey') or '')}</div></td>"
                f"<td>{_escape(old_val or '—')}</td>"
                f"<td>{_escape(new_val or '—')}</td>"
                f"<td><span class='badge {st_cls}'>{_escape(status_zh)}</span>"
                f"{('<div class=sub>' + _escape(exempt_reason) + '</div>') if exempt and exempt_reason else ''}</td>"
                f"<td>{imgs or '<span class=muted>—</span>'}</td>"
                "</tr>"
            )

        doc_type = format_doc_type_zh(rec.get("documentType") or "policy_contract")
        doc_key = str(rec.get("documentKey") or rec.get("policyNo") or "")
        engine_label = _ENGINE_TEXT.get(str(rec.get("verifyEngine") or ""), str(rec.get("verifyEngine") or "确定性规则终验"))
        vmode_raw = str(rec.get("verificationMode") or "").strip().lower()
        strategy_suffix = (
            " ｜ 策略：严格核验"
            if vmode_raw == "strict"
            else (" ｜ 策略：容错兼容" if vmode_raw == "tolerant" else "")
        )

        if matrix_eval is not None:
            total_cnt = matrix_eval["total"]
            matched_cnt = matrix_eval["matched"]
            diff_cnt = matrix_eval["diff"]
            exempt_cnt = matrix_eval["exempted"]
        else:
            stats = rec.get("stats") or {}
            total_cnt = int(stats.get("totalChecks") or 0)
            matched_cnt = int(stats.get("matchedCount") or 0)
            diff_cnt = int(stats.get("diffCount") or 0)
            exempt_cnt = int(stats.get("exemptedCount") or 0)

        matrix_html = (
            "<div class='table-wrap'>"
            "<table><thead><tr>"
            "<th style='width:20%'>核心字段</th>"
            "<th style='width:25%'>基准文档</th>"
            "<th style='width:25%'>目标文档</th>"
            "<th style='width:12%'>结论</th>"
            "<th style='width:18%'>局部现场截图</th>"
            "</tr></thead>"
            f"<tbody>{''.join(check_rows)}</tbody></table></div>"
            if check_rows
            else "<div class='empty-state'>本记录无核心对比矩阵字段条目。</div>"
        )

        diff_section_html = ""
        if not checks_list:
            doc_diffs = filter_core_matrix_diffs(
                rec.get("compareDiffsSnapshot"),
                [],
                allow_unfiltered_when_no_matrix=True,
            )
            diff_cards = [
                _render_diff_card(settings, d, embed_base64=embed_base64, zip_files=zip_files)
                for d in doc_diffs
            ]
            if diff_cards:
                diff_section_html = (
                    "<div class='sub-section-head'>"
                    f"<h4>引擎差异与结构化证据（{len(diff_cards)}）</h4>"
                    "<span class='sub'>文档级结构化差异证据</span></div>"
                    f"<div class='diff-grid'>{''.join(diff_cards)}</div>"
                )

        sections.append(
            f"<section class='card'>"
            f"<div class='card-head'>"
            f"<div><h2>{_escape(doc_key)} · 第 {_escape(rec.get('roundNo') or 1)} 轮</h2>"
            f"<div class='sub'><span class='mono'>{_escape(rid)}</span> ｜ 类型：{_escape(doc_type)}{_escape(strategy_suffix)} ｜ 审核人：{_escape(rec.get('reviewer') or '—')} ｜ 终验：{_escape(engine_label)}</div></div>"
            f"<span class='badge {verdict_cls}'>{_escape(verdict_zh)}</span>"
            f"</div>"
            "<div class='kpi-grid cols-4'>"
            f"<div class='kpi-cell'><div class='kpi-label'>核心字段总数</div><div class='kpi-val'>{total_cnt}</div></div>"
            f"<div class='kpi-cell'><div class='kpi-label'>一致项</div><div class='kpi-val kpi-ok'>{matched_cnt}</div></div>"
            f"<div class='kpi-cell'><div class='kpi-label'>差异项</div><div class='kpi-val {'kpi-err' if diff_cnt > 0 else ''}'>{diff_cnt}</div></div>"
            f"<div class='kpi-cell'><div class='kpi-label'>白名单豁免</div><div class='kpi-val'>{exempt_cnt}</div></div>"
            "</div>"
            f"{matrix_html}"
            f"{diff_section_html}"
            "</section>"
        )

    return (
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'/>"
        "<title>瑞智核芯 • 智核比对 · 双版文档比对验收报告</title>"
        f"<style>{_SHARED_REPORT_CSS}</style></head><body><div class='wrap'>"
        "<header class='card'>"
        "<div class='brand-line'>瑞智核芯 • 智核比对（IntelliDiff）</div>"
        "<h1>双版文档比对验收报告</h1>"
        f"<div class='sub'>导出时间：{_escape(now_str)} ｜ 文档记录数：{len(records)} 份</div>"
        "</header>"
        f"{''.join(sections)}"
        f"<footer>瑞智核芯 • 智核比对（IntelliDiff）· 导出于 {_escape(now_str)}</footer>"
        "</div></body></html>"
    )


def build_export_markdown(records: list[dict[str, Any]]) -> bytes:
    blocks: list[str] = []
    for rec in records:
        checks_list = [c for c in (rec.get("checksSnapshot") or []) if isinstance(c, dict)]
        matrix_eval = _evaluate_core_matrix_rows(checks_list) if checks_list else None
        verdict = matrix_eval["verdict"] if matrix_eval is not None else str(rec.get("verdict") or "")
        engine = _ENGINE_TEXT.get(str(rec.get("verifyEngine")), str(rec.get("verifyEngine") or ""))
        doc_type = format_doc_type_zh(rec.get("documentType") or "policy_contract")
        doc_key = str(rec.get("documentKey") or rec.get("policyNo") or "")
        lines = [
            f"# 核心核验矩阵台账记录 ({_safe_md_cell(rec.get('id'))})",
            "",
            f"- **文档类型**: {_safe_md_cell(doc_type)} | **文档标识**: {_safe_md_cell(doc_key)} | **复测轮次**: 第 {int(rec.get('roundNo') or 1)} 轮",
            f"- **验证时间**: {_safe_md_cell(rec.get('createdAt'))} | **终验引擎**: {_safe_md_cell(engine)}",
            f"- **核心矩阵结论**: {_safe_md_cell(format_verdict_zh(verdict))} | **审核人**: {_safe_md_cell(rec.get('reviewer'))}",
            "",
            "| 核心字段 | 基准文档值 | 目标文档值 | 结论 | 截图索引 |",
            "| --- | --- | --- | --- | --- |",
        ]
        for chk in checks_list:
            status_zh = format_check_status_zh(chk.get("rawStatus") or chk.get("status"), exempted=bool(chk.get("exempted")))
            crops = ", ".join(x for x in (chk.get("evidenceOldPath"), chk.get("evidenceNewPath")) if x) or "-"
            lines.append(
                f"| {_safe_md_cell(chk.get('fieldLabel') or chk.get('fieldKey'))} | {_safe_md_cell(_check_old_val(chk) or '-')} | {_safe_md_cell(_check_new_val(chk) or '-')} | {_safe_md_cell(status_zh)} | {_safe_md_cell(crops)} |"
            )
        if not checks_list:
            doc_diffs = filter_core_matrix_diffs(
                rec.get("compareDiffsSnapshot"),
                [],
                allow_unfiltered_when_no_matrix=True,
            )
            if doc_diffs:
                lines.extend(
                    [
                        "",
                        f"## 引擎差异与结构化证据（{len(doc_diffs)}）",
                        "",
                        "| ID | 字段/类型 | 风险 | 范围/页码 | 基准值 | 目标值 | 证据摘要 |",
                        "| --- | --- | --- | --- | --- | --- | --- |",
                    ]
                )
                for d in doc_diffs:
                    ev = d.get("evidence") if isinstance(d.get("evidence"), dict) else {}
                    old_p = d.get("oldPage")
                    new_p = d.get("newPage")
                    scope = "文档级" if (old_p is None and new_p is None) else f"基准P.{old_p or '-'} / 目标P.{new_p or '-'}"
                    tag = format_risk_zh(d.get("risk"), exempted=bool(d.get("exempted")))
                    crops = ", ".join(x for x in (d.get("evidenceOldPath"), d.get("evidenceNewPath")) if x)
                    ev_summary = f"kind={ev.get('kind') or '-'}" + (f"; {crops}" if crops else "; 结构化证据")
                    o_val = _safe_md_cell(d.get("oldText") or "-", max_len=120)
                    n_val = _safe_md_cell(d.get("newText") or "-", max_len=120)
                    field_or_type = str(d.get("fieldLabel") or format_diff_type_zh(d.get("diffType")))
                    lines.append(
                        f"| {_safe_md_cell(d.get('id') or '-')} | {_safe_md_cell(field_or_type)} | {_safe_md_cell(tag)} | {_safe_md_cell(scope)} | {o_val} | {n_val} | {_safe_md_cell(ev_summary)} |"
                    )
        blocks.append("\n".join(lines))
    return "\n\n---\n\n".join(blocks).encode("utf-8")


def build_export_html(settings: Settings, records: list[dict[str, Any]]) -> bytes:
    return _render_html_report(settings, records, embed_base64=True).encode("utf-8")


def build_export_zip(settings: Settings, records: list[dict[str, Any]]) -> bytes:
    zip_files: dict[str, bytes] = {}
    html_text = _render_html_report(settings, records, embed_base64=False, zip_files=zip_files)

    csv_buf = io.StringIO()
    writer = csv.writer(csv_buf)
    writer.writerow(
        [
            "记录编号",
            "保单合同号",
            "复测轮次",
            "上轮记录编号",
            "验收结论",
            "终验引擎",
            "数据来源",
            "审核人",
            "归档时间",
            "核对项数",
            "一致项",
            "有效差异项",
            "致命差异",
            "白名单豁免项",
            "局部截图数量",
            "审核备注",
            "文档类型",
            "文档身份标识",
        ]
    )
    for rec in records:
        checks_list = [c for c in (rec.get("checksSnapshot") or []) if isinstance(c, dict)]
        matrix_eval = _evaluate_core_matrix_rows(checks_list) if checks_list else None
        stats = rec.get("stats") or {}
        crop_paths = set()
        for entry in checks_list:
            for key in ("evidenceOldPath", "evidenceNewPath"):
                val = entry.get(key)
                if isinstance(val, str) and val:
                    crop_paths.add(val)
        verdict_val = matrix_eval["verdict"] if matrix_eval is not None else rec.get("verdict")
        total_checks = matrix_eval["total"] if matrix_eval is not None else int(stats.get("totalChecks", 0) or 0)
        matched_checks = matrix_eval["matched"] if matrix_eval is not None else int(stats.get("matchedCount", 0) or 0)
        diff_checks = matrix_eval["diff"] if matrix_eval is not None else int(stats.get("diffCount", 0) or 0)
        exempt_checks = matrix_eval["exempted"] if matrix_eval is not None else int(stats.get("exemptedCount", 0) or 0)
        writer.writerow(
            [
                _safe_csv_cell(rec.get("id") or ""),
                _safe_csv_cell(rec.get("policyNo") or ""),
                int(rec.get("roundNo") or 1),
                _safe_csv_cell(rec.get("previousRecordId") or ""),
                _safe_csv_cell(format_verdict_zh(verdict_val)),
                _safe_csv_cell(_ENGINE_TEXT.get(str(rec.get("verifyEngine")), str(rec.get("verifyEngine") or ""))),
                _safe_csv_cell(rec.get("source") or "MANUAL"),
                _safe_csv_cell(rec.get("reviewer") or ""),
                _safe_csv_cell(rec.get("createdAt") or ""),
                total_checks,
                matched_checks,
                diff_checks,
                diff_checks,
                exempt_checks,
                len(crop_paths),
                _safe_csv_cell("" if matrix_eval is not None else (rec.get("notes") or "")),
                _safe_csv_cell(format_doc_type_zh(rec.get("documentType") or "policy_contract")),
                _safe_csv_cell(rec.get("documentKey") or rec.get("policyNo") or ""),
            ]
        )
    csv_bytes = ("\ufeff" + csv_buf.getvalue()).encode("utf-8")

    diff_csv_buf = io.StringIO()
    diff_writer = csv.writer(diff_csv_buf)
    diff_writer.writerow(
        [
            "记录编号",
            "文档类型",
            "文档身份标识",
            "保单合同号",
            "差异ID",
            "差异类型",
            "风险级别",
            "基准页码",
            "目标页码",
            "是否已豁免",
            "方法",
            "证据类型",
            "基准内容",
            "目标内容",
            "截图路径",
        ]
    )
    for rec in records:
        checks_list = [c for c in (rec.get("checksSnapshot") or []) if isinstance(c, dict)]
        if checks_list:
            continue
        rec_doc_type = format_doc_type_zh(rec.get("documentType") or "policy_contract")
        rec_doc_key = rec.get("documentKey") or rec.get("policyNo") or ""
        doc_diffs = filter_core_matrix_diffs(
            rec.get("compareDiffsSnapshot"),
            [],
            allow_unfiltered_when_no_matrix=True,
        )
        for d in doc_diffs:
            ev = d.get("evidence") if isinstance(d.get("evidence"), dict) else {}
            crops = ";".join(x for x in (d.get("evidenceOldPath"), d.get("evidenceNewPath")) if x)
            diff_writer.writerow(
                [
                    _safe_csv_cell(rec.get("id") or ""),
                    _safe_csv_cell(rec_doc_type),
                    _safe_csv_cell(rec_doc_key),
                    _safe_csv_cell(rec.get("policyNo") or ""),
                    _safe_csv_cell(d.get("id") or ""),
                    _safe_csv_cell(format_diff_type_zh(d.get("diffType"))),
                    _safe_csv_cell(format_risk_zh(d.get("risk"), exempted=bool(d.get("exempted")))),
                    _safe_csv_cell(d.get("oldPage") if d.get("oldPage") is not None else "文档级"),
                    _safe_csv_cell(d.get("newPage") if d.get("newPage") is not None else "文档级"),
                    "是" if d.get("exempted") else "否",
                    _safe_csv_cell(d.get("method") or ""),
                    _safe_csv_cell(ev.get("kind") or ""),
                    _safe_csv_cell(str(d.get("oldText") or "")[:400]),
                    _safe_csv_cell(str(d.get("newText") or "")[:400]),
                    _safe_csv_cell(crops),
                ]
            )
    diff_csv_bytes = ("\ufeff" + diff_csv_buf.getvalue()).encode("utf-8")

    matrix_csv_buf = io.StringIO()
    matrix_writer = csv.writer(matrix_csv_buf)
    matrix_writer.writerow(
        [
            "记录编号",
            "文档类型",
            "文档身份标识",
            "保单合同号",
            "核心字段键",
            "核心字段名称",
            "基准文档值",
            "目标文档值",
            "对比结论",
            "是否已豁免",
            "基准页码",
            "目标页码",
            "截图路径",
        ]
    )
    for rec in records:
        rec_doc_type = format_doc_type_zh(rec.get("documentType") or "policy_contract")
        rec_doc_key = rec.get("documentKey") or rec.get("policyNo") or ""
        checks_list = [c for c in (rec.get("checksSnapshot") or []) if isinstance(c, dict)]
        for chk in checks_list:
            exempt = bool(chk.get("exempted"))
            status_zh = format_check_status_zh(chk.get("rawStatus") or chk.get("status"), exempted=exempt)
            crops = ";".join(x for x in (chk.get("evidenceOldPath"), chk.get("evidenceNewPath")) if x)
            matrix_writer.writerow(
                [
                    _safe_csv_cell(rec.get("id") or ""),
                    _safe_csv_cell(rec_doc_type),
                    _safe_csv_cell(rec_doc_key),
                    _safe_csv_cell(rec.get("policyNo") or ""),
                    _safe_csv_cell(chk.get("fieldKey") or ""),
                    _safe_csv_cell(chk.get("fieldLabel") or chk.get("fieldKey") or ""),
                    _safe_csv_cell(_check_old_val(chk)),
                    _safe_csv_cell(_check_new_val(chk)),
                    _safe_csv_cell(status_zh),
                    "是" if exempt else "否",
                    _safe_csv_cell(chk.get("oldPage") if chk.get("oldPage") is not None else ""),
                    _safe_csv_cell(chk.get("newPage") if chk.get("newPage") is not None else ""),
                    _safe_csv_cell(crops),
                ]
            )
    matrix_csv_bytes = ("\ufeff" + matrix_csv_buf.getvalue()).encode("utf-8")

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("index.html", html_text.encode("utf-8"))
        zf.writestr("verification_records.csv", csv_bytes)
        zf.writestr("core_matrix_checks.csv", matrix_csv_bytes)
        zf.writestr("compare_diffs.csv", diff_csv_bytes)
        for arcname, content in sorted(zip_files.items()):
            zf.writestr(arcname, content)
    return out.getvalue()


def _format_duration_ms(ms: object) -> str:
    """Unified duration formatter matching frontend `formatTaskDuration(ms, { live: false })`."""
    try:
        val = float(ms) if ms is not None else -1.0
    except (TypeError, ValueError):
        return "—"
    if val <= 0:
        return "—"
    if val < 1000:
        return f"{round(val)}ms"
    if val < 60_000:
        return f"{val / 1000.0:.1f}s"
    total_sec = round(val / 1000.0)
    hours, rem = divmod(total_sec, 3600)
    mins, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}h {mins}m {secs}s"
    return f"{mins}m {secs}s"


def _format_iso_local(raw: object) -> str:
    text = str(raw or "").strip()
    if not text:
        return "—"
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return text


def _policy_sort_key(policy: dict[str, Any]) -> tuple[int, str]:
    exec_status = str(policy.get("executionStatus") or "").upper()
    fv = str(policy.get("finalVerdict") or "").upper()
    if fv == "FAIL":
        rank = 0
    elif fv == "INCOMPLETE" or exec_status in {"FAILED", "INTERRUPTED"}:
        rank = 1
    elif fv == "REVIEW_REQUIRED":
        rank = 2
    elif exec_status == "SKIPPED":
        rank = 3
    elif exec_status in {"PENDING", "RUNNING"}:
        rank = 4
    else:
        rank = 5
    return (rank, str(policy.get("policyNo") or ""))


def build_batch_ledger_html(
    settings: Settings,
    report: dict[str, Any],
    records_by_id: dict[str, dict[str, Any]] | None = None,
    *,
    redacted: bool = False,
) -> bytes:
    """Render one complete, DESIGN.md-compliant acceptance comparison HTML report per batch job.

    Strictly scoped to the core comparison matrix fields and their verdicts:
    - Overall batch KPIs derived strictly from core comparison matrix verdicts & execution status
    - Risk-ordered policy overview table
    - Per-policy core comparison matrix table (with extracted baseline/target values and unified
      Chinese conclusions), excluding non-core fields, full-document diffs, and other channels.
    """
    del settings
    is_redacted = bool(redacted or report.get("redacted") or str(report.get("reportMode") or "").lower() == "redacted")
    now_str = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    job = report.get("job") if isinstance(report.get("job"), dict) else {}
    raw_policies = [p for p in (report.get("policies") or []) if isinstance(p, dict)]
    rec_map = records_by_id or {}

    job_id = str(job.get("id") or "batch")
    from app.services.batch_naming import format_batch_job_display_name

    job_name = format_batch_job_display_name(
        job.get("name"),
        trigger=str(job.get("trigger") or ""),
        job_type=str(job.get("jobType") or "CONTRACT_COMPARE"),
        fallback_id=f"批量核验任务 {job_id}",
    )
    job_status = str(job.get("status") or "").upper()
    job_status_label = _BATCH_STATUS_LABELS.get(job_status, job_status or "—")
    job_status_cls = (
        "pass"
        if job_status == "COMPLETED"
        else "fail"
        if job_status in {"FAILED", "INTERRUPTED", "COMPLETED_WITH_ERRORS"}
        else "neutral"
    )
    trigger_label = _TRIGGER_LABELS.get(str(job.get("trigger") or "").upper(), str(job.get("trigger") or "—"))

    # Pre-evaluate every policy strictly against its core comparison matrix so sorting, KPIs,
    # overview rows, and detail cards share one single authoritative core-matrix scope.
    prepared: list[tuple[dict[str, Any], dict[str, Any] | None, list[dict[str, Any]], dict[str, Any] | None, str]] = []
    for pol in raw_policies:
        rec_id = str(pol.get("verificationRecordId") or "")
        rec = rec_map.get(rec_id) if rec_id else None
        exec_status = str(pol.get("executionStatus") or "SUCCESS").upper()
        core_fields = [c for c in (pol.get("coreFields") or []) if isinstance(c, dict)]
        if not core_fields and rec and isinstance(rec.get("checksSnapshot"), list):
            core_fields = [c for c in rec["checksSnapshot"] if isinstance(c, dict)]
        if exec_status == "SUCCESS":
            matrix_eval = _evaluate_core_matrix_rows(core_fields)
            core_verdict = matrix_eval["verdict"]
        else:
            matrix_eval = None
            core_verdict = "INCOMPLETE" if exec_status in {"FAILED", "INTERRUPTED"} else ""
        prepared.append((pol, rec, core_fields, matrix_eval, core_verdict))

    def _prepared_sort_key(
        entry: tuple[dict[str, Any], dict[str, Any] | None, list[dict[str, Any]], dict[str, Any] | None, str],
    ) -> tuple[int, str]:
        pol, _rec, _cf, _me, cv = entry
        return _policy_sort_key({"executionStatus": pol.get("executionStatus"), "finalVerdict": cv, "policyNo": pol.get("policyNo")})

    prepared.sort(key=_prepared_sort_key)

    total_policies = len(prepared)
    compared_policies = 0
    pass_policies = 0
    fail_policies = 0
    review_policies = 0
    incomplete_policies = 0
    failed_exec = 0
    skipped_exec = 0
    interrupted_exec = 0
    pending_exec = 0
    core_checked_total = 0
    core_matched_total = 0
    core_diff_total = 0

    overview_rows: list[str] = []
    detail_cards: list[str] = []

    for idx, (pol, rec, core_fields, matrix_eval, core_verdict) in enumerate(prepared, start=1):
        anchor = f"policy-{idx}"
        policy_no = str(pol.get("policyNo") or "—")
        exec_status = str(pol.get("executionStatus") or "SUCCESS").upper()

        if exec_status == "SUCCESS" and matrix_eval is not None:
            compared_policies += 1
            if core_verdict == "PASS":
                pass_policies += 1
            elif core_verdict == "FAIL":
                fail_policies += 1
            elif core_verdict == "REVIEW_REQUIRED":
                review_policies += 1
            else:
                incomplete_policies += 1
            cf_total = matrix_eval["total"]
            cf_matched = matrix_eval["matched"]
            cf_exempt = matrix_eval["exempted"]
            cf_diff = matrix_eval["diff"]
            diff_fields = matrix_eval["diffRows"]
            reasons = matrix_eval["reasons"]
            fv_label = format_verdict_zh(core_verdict)
            badge_cls = _verdict_badge_class(core_verdict, exec_status)
        else:
            if exec_status == "FAILED":
                failed_exec += 1
            elif exec_status == "INTERRUPTED":
                interrupted_exec += 1
            elif exec_status == "SKIPPED":
                skipped_exec += 1
            else:
                pending_exec += 1
            cf_total = 0
            cf_matched = 0
            cf_exempt = 0
            cf_diff = 0
            diff_fields = []
            reasons = []
            fv_label = format_exec_status_zh(exec_status)
            badge_cls = _verdict_badge_class(core_verdict, exec_status)

        core_checked_total += cf_total
        core_matched_total += cf_matched
        core_diff_total += cf_diff

        error_msg = str(pol.get("errorMessage") or "").strip()
        skip_reason = str(pol.get("skipReason") or "").strip()

        if diff_fields:
            brief_labels = "、".join(
                str(d.get("fieldLabel") or d.get("fieldKey") or "")
                for d in diff_fields[:4]
                if (d.get("fieldLabel") or d.get("fieldKey"))
            )
            key_note = f"核心字段差异：{brief_labels}" + (f" 等 {len(diff_fields)} 项" if len(diff_fields) > 4 else "")
        elif exec_status != "SUCCESS" and error_msg:
            key_note = error_msg[:120]
        elif exec_status != "SUCCESS" and skip_reason:
            key_note = f"跳过原因：{skip_reason}"
        elif reasons and core_verdict != "PASS":
            key_note = "；".join(reasons[:2])[:140]
        elif core_verdict == "PASS":
            key_note = "核心核验矩阵全部字段一致"
        else:
            key_note = "—"

        old_pages = int(pol.get("oldPageCount") or 0)
        new_pages = int(pol.get("newPageCount") or 0)
        page_text = f"{old_pages} / {new_pages}" if (old_pages or new_pages) else "—"
        cf_cell = (
            f"<span class='num-ok'>{cf_matched}</span> / "
            f"<span class='{'num-err' if cf_diff > 0 else 'num-muted'}'>{cf_diff}</span>"
            + (f" <span class='sub'>(豁免 {cf_exempt})</span>" if cf_exempt else "")
            if cf_total > 0
            else "<span class='muted'>—</span>"
        )

        overview_rows.append(
            f"<tr class='{'row-alert' if badge_cls == 'fail' else ''}'>"
            f"<td class='num'>{idx}</td>"
            f"<td><a class='policy-link' href='#{anchor}'>{_escape(policy_no)}</a>"
            + (f"<div class='sub'>{_escape(pol.get('contractName'))}</div>" if pol.get("contractName") else "")
            + "</td>"
            f"<td><span class='badge {badge_cls}'>{_escape(fv_label)}</span></td>"
            f"<td class='num'>{cf_cell}</td>"
            f"<td class='num'>{_escape(page_text)}</td>"
            f"<td class='num'>{_escape(_format_duration_ms(pol.get('durationMs')))}</td>"
            f"<td class='note-cell'>{_escape(key_note)}</td>"
            "</tr>"
        )

        rec_id = str(pol.get("verificationRecordId") or "")
        reviewer = str((rec or {}).get("reviewer") or job.get("actor") or "系统批量核验")
        verify_engine_raw = str((rec or {}).get("verifyEngine") or "")
        verify_engine_label = _ENGINE_TEXT.get(verify_engine_raw, verify_engine_raw or "确定性规则终验")
        round_no = int((rec or {}).get("roundNo") or 1)

        meta_bits = [f"序号 #{idx}"]
        if rec_id:
            meta_bits.append(f"台账编号：{rec_id}")
            meta_bits.append(f"第 {round_no} 轮")
        meta_bits.append(f"终验方式：{verify_engine_label}")
        meta_bits.append(f"审核人：{reviewer}")
        if old_pages or new_pages:
            meta_bits.append(f"页数：{old_pages} / {new_pages}")
        if pol.get("durationMs"):
            meta_bits.append(f"耗时：{_format_duration_ms(pol.get('durationMs'))}")

        reason_html = ""
        if exec_status == "SUCCESS" and reasons and core_verdict != "PASS":
            reason_items = "".join(f"<li>{_escape(r)}</li>" for r in reasons[:5])
            reason_html = f"<div class='callout callout-alert'><strong>核心矩阵差异说明</strong><ul>{reason_items}</ul></div>"
        elif exec_status != "SUCCESS" and (error_msg or skip_reason):
            msg = error_msg or f"跳过原因：{skip_reason}"
            reason_html = f"<div class='callout callout-alert'><strong>执行说明</strong><div>{_escape(msg)}</div></div>"

        def _fmt_chk_page(chk_item: dict[str, Any]) -> str:
            op = chk_item.get("oldPage") if chk_item.get("oldPage") is not None else chk_item.get("page")
            np = chk_item.get("newPage") if chk_item.get("newPage") is not None else chk_item.get("page")
            if op and np:
                return f"第 {op} 页" if op == np else f"基准 P{op} / 目标 P{np}"
            if op:
                return f"基准 P{op}"
            if np:
                return f"目标 P{np}"
            return "—"

        if core_fields:
            field_rows: list[str] = []
            for chk in core_fields:
                exempt = bool(chk.get("exempted"))
                raw_st = str(chk.get("rawStatus") or chk.get("status") or "").strip().upper()
                is_diff_row = (not exempt) and bool(raw_st) and raw_st not in _CONSISTENT_CHECK_STATUSES
                st_label = format_check_status_zh(chk.get("rawStatus") or chk.get("status"), exempted=exempt)
                st_cls = "exempt" if exempt else ("fail" if is_diff_row else "pass")
                if is_redacted:
                    field_rows.append(
                        f"<tr class='{'row-diff' if is_diff_row else ''}'>"
                        f"<td><strong>{_escape(chk.get('fieldLabel') or chk.get('fieldKey'))}</strong>"
                        f"<div class='sub mono'>{_escape(chk.get('fieldKey') or '')}</div></td>"
                        f"<td class='num'>{_escape(_fmt_chk_page(chk))}</td>"
                        f"<td><span class='badge {st_cls}'>{_escape(st_label)}</span></td>"
                        "</tr>"
                    )
                else:
                    old_val = _check_old_val(chk)
                    new_val = _check_new_val(chk)
                    exempt_reason = _check_exempt_reason(chk)
                    field_rows.append(
                        f"<tr class='{'row-diff' if is_diff_row else ''}'>"
                        f"<td><strong>{_escape(chk.get('fieldLabel') or chk.get('fieldKey'))}</strong>"
                        f"<div class='sub mono'>{_escape(chk.get('fieldKey') or '')}</div></td>"
                        f"<td>{_escape(old_val or '—')}</td>"
                        f"<td>{_escape(new_val or '—')}</td>"
                        f"<td><span class='badge {st_cls}'>{_escape(st_label)}</span>"
                        + (f"<div class='sub'>{_escape(exempt_reason)}</div>" if exempt and exempt_reason else "")
                        + "</td></tr>"
                    )
            if is_redacted:
                body_html = (
                    "<div class='table-wrap'>"
                    "<table><thead><tr>"
                    "<th style='width:52%'>核心字段</th>"
                    "<th style='width:24%'>所在页码</th>"
                    "<th style='width:24%'>是否一致结论</th>"
                    "</tr></thead>"
                    f"<tbody>{''.join(field_rows)}</tbody></table></div>"
                )
            else:
                body_html = (
                    "<div class='table-wrap'>"
                    "<table><thead><tr>"
                    "<th style='width:22%'>核心字段</th>"
                    "<th style='width:31%'>基准文档</th>"
                    "<th style='width:31%'>目标文档</th>"
                    "<th style='width:16%'>结论</th>"
                    "</tr></thead>"
                    f"<tbody>{''.join(field_rows)}</tbody></table></div>"
                )
        else:
            body_html = (
                "<div class='empty-state'>"
                f"本保单执行状态为 <strong>{_escape(format_exec_status_zh(exec_status))}</strong>，未生成核心字段核对矩阵。"
                "</div>"
            )

        page_diff_html = ""
        if is_redacted and exec_status == "SUCCESS":
            page_summaries = [p for p in (pol.get("pageDiffSummaries") or []) if isinstance(p, dict)]
            if page_summaries:
                p_rows: list[str] = []
                for ps in page_summaries:
                    p_label = str(ps.get("pageLabel") or "未定位页码")
                    p_cnt = int(ps.get("diffCount") or 0)
                    p_high = int(ps.get("highRiskCount") or 0)
                    cats = "、".join(str(c) for c in (ps.get("categories") or []) if c) or "内容差异"
                    aff = "、".join(str(f) for f in (ps.get("affectedFields") or []) if f)
                    desc = str(ps.get("description") or f"共 {p_cnt} 处差异（数值已脱敏）")
                    p_rows.append(
                        f"<tr class='{'row-diff' if p_high > 0 else ''}'>"
                        f"<td class='num'><strong>{_escape(p_label)}</strong></td>"
                        f"<td class='num'>{p_cnt}"
                        + (f" <span class='sub' style='color:#dc2626'>(高风险 {p_high})</span>" if p_high > 0 else "")
                        + "</td>"
                        f"<td>{_escape(cats)}"
                        + (f"<div class='sub'>涉及字段：{_escape(aff)}</div>" if aff else "")
                        + "</td>"
                        f"<td>{_escape(desc)}</td>"
                        "</tr>"
                    )
                page_diff_html = (
                    f"<div style='margin-top:14px'><div class='sub' style='font-weight:600;color:#0f172a;margin-bottom:6px'>"
                    f"差异页说明（共 {len(page_summaries)} 个差异页，具体数值已脱敏）</div>"
                    "<div class='table-wrap'><table><thead><tr>"
                    "<th style='width:18%'>差异页码</th>"
                    "<th style='width:14%'>差异数量</th>"
                    "<th style='width:26%'>差异类型 / 涉及字段</th>"
                    "<th style='width:42%'>差异说明（已脱敏）</th>"
                    "</tr></thead>"
                    f"<tbody>{''.join(p_rows)}</tbody></table></div></div>"
                )
            elif core_verdict == "PASS":
                page_diff_html = (
                    "<div class='sub' style='margin-top:10px;color:#059669'>"
                    "差异页说明：全文档无差异页。</div>"
                )
            else:
                page_diff_html = (
                    "<div class='sub' style='margin-top:10px'>"
                    "差异页说明：未记录逐页定位差异，请参见上方核心字段一致性结论。</div>"
                )

        detail_cards.append(
            f"<article id='{anchor}' class='card policy-card'>"
            f"<div class='card-head'>"
            f"<div>"
            f"<h3>{_escape(policy_no)}"
            + (f" <span class='sub'>· {_escape(pol.get('contractName'))}</span>" if pol.get("contractName") else "")
            + "</h3>"
            f"<div class='sub'>{' ｜ '.join(_escape(b) for b in meta_bits)}</div>"
            f"</div>"
            f"<div class='card-head-right'>"
            f"<span class='badge {badge_cls}'>{_escape(fv_label)}</span>"
            f"<a class='top-link' href='#top'>返回总览</a>"
            f"</div>"
            f"</div>"
            f"{reason_html}{body_html}{page_diff_html}"
            "</article>"
        )

    abnormal_policies = review_policies + incomplete_policies + failed_exec + interrupted_exec
    pass_rate = f"{(pass_policies / compared_policies * 100):.1f}%" if compared_policies > 0 else "—"

    s3_prefix = str(job.get("s3Prefix") or "").strip() or "—"
    error_summary = str(job.get("errorSummary") or "").strip()
    error_banner = (
        f"<div class='callout callout-alert' style='margin-bottom:18px'><strong>批次异常摘要</strong>：{_escape(error_summary)}</div>"
        if error_summary
        else ""
    )

    report_title = (
        f"批量任务脱敏版对比报告 · {job_name}"
        if is_redacted
        else f"批量任务核心核验矩阵台账报告 · {job_name}"
    )
    report_subtitle = (
        "已启用脱敏模式：不展示任何保单字段具体数值与原文内容，仅展示核心字段是否一致的结论及每个差异页的差异说明"
        if is_redacted
        else "严格限定为核心核验矩阵字段及其对比结果，包含批次统计、逐单核心字段对比矩阵与结论"
    )
    redacted_badge = (
        "<span class='badge neutral' style='margin-right:8px;background:#eef2ff;color:#1d4ed8;border-color:#bfdbfe'>脱敏版 · 不含数值</span>"
        if is_redacted
        else ""
    )
    detail_section_title = (
        f"逐单脱敏核验结论与差异页说明（{len(detail_cards)} 份）"
        if is_redacted
        else f"逐单核心核验矩阵明细（{len(detail_cards)} 份）"
    )
    detail_section_sub = (
        "隐藏所有字段数值，仅展示核心字段一致性结论与每个差异页的结构化差异说明"
        if is_redacted
        else "仅展示核心核验矩阵中定义的字段及其对比结果"
    )

    html_doc = (
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'/>"
        f"<title>{_escape(report_title)} · {_escape(job_id)}</title>"
        f"<style>{_SHARED_REPORT_CSS}</style></head><body id='top'><div class='wrap'>"
        "<header class='card'>"
        "<div class='brand-line'>瑞智核芯 • 智核比对（IntelliDiff）</div>"
        "<div class='head-row'>"
        f"<div><h1>{_escape(report_title)}</h1>"
        f"<div class='sub'>{_escape(report_subtitle)}</div></div>"
        f"<div>{redacted_badge}<span class='badge {job_status_cls}'>{_escape(job_status_label)}</span></div>"
        "</div>"
        "<div class='meta-grid'>"
        f"<span>批次编号：<strong class='mono'>{_escape(job_id)}</strong></span>"
        f"<span>触发方式：{_escape(trigger_label)}</span>"
        f"<span>执行时间：{_escape(_format_iso_local(job.get('startedAt')))} ～ {_escape(_format_iso_local(job.get('finishedAt')))}</span>"
        f"<span>总耗时：{_escape(_format_duration_ms(job.get('durationMs')))}</span>"
        f"<span>扫描前缀：<span class='mono'>{_escape(s3_prefix)}</span></span>"
        f"<span>规则/执行版本：<span class='mono'>{_escape(job.get('rulesVersion') or '—')} / {_escape(job.get('execVersion') or '1.0.0')}</span></span>"
        f"<span>导出时间：{_escape(now_str)}</span>"
        "</div>"
        "</header>"
        f"{error_banner}"
        "<section class='kpi-grid' aria-label='批次核心矩阵统计'>"
        f"<div class='kpi-cell'><div class='kpi-label'>保单总数</div><div class='kpi-val'>{total_policies}</div><div class='kpi-sub'>已比对 {compared_policies} 份</div></div>"
        f"<div class='kpi-cell'><div class='kpi-label'>一致数</div><div class='kpi-val kpi-ok'>{pass_policies}</div><div class='kpi-sub'>核心矩阵全部一致</div></div>"
        f"<div class='kpi-cell'><div class='kpi-label'>差异数</div><div class='kpi-val {'kpi-err' if fail_policies > 0 else ''}'>{fail_policies}</div><div class='kpi-sub'>核心字段差异 {core_diff_total} 项</div></div>"
        f"<div class='kpi-cell'><div class='kpi-label'>异常数</div><div class='kpi-val {'kpi-err' if abnormal_policies > 0 else ''}'>{abnormal_policies}</div><div class='kpi-sub'>复核 {review_policies} · 失败/中断 {failed_exec + interrupted_exec}</div></div>"
        f"<div class='kpi-cell'><div class='kpi-label'>通过率</div><div class='kpi-val kpi-brand'>{pass_rate}</div><div class='kpi-sub'>跳过 {skipped_exec} · 进行中 {pending_exec}</div></div>"
        f"<div class='kpi-cell'><div class='kpi-label'>核心字段核对</div><div class='kpi-val {'kpi-err' if core_diff_total > 0 else 'kpi-brand'}'>{core_checked_total}</div><div class='kpi-sub'>一致 {core_matched_total} · 差异 {core_diff_total}</div></div>"
        "</section>"
        "<section class='card'>"
        f"<h2>批次保单核心矩阵总览（共 {len(prepared)} 份，按风险优先级排序）</h2>"
        + (
            "<div class='table-wrap'><table><thead><tr>"
            "<th style='width:5%'>#</th>"
            "<th style='width:20%'>保单号 / 合同</th>"
            "<th style='width:12%'>核心结论</th>"
            "<th style='width:15%'>核心字段（一致/差异）</th>"
            "<th style='width:10%'>页数（基准/目标）</th>"
            "<th style='width:9%'>耗时</th>"
            "<th>核心核验说明</th>"
            "</tr></thead>"
            f"<tbody>{''.join(overview_rows)}</tbody></table></div>"
            if overview_rows
            else "<div class='empty-state'>本批次暂无保单记录。</div>"
        )
        + "</section>"
        f"<div class='section-title'><h2>{_escape(detail_section_title)}</h2>"
        f"<span class='sub'>{_escape(detail_section_sub)}</span></div>"
        + ("".join(detail_cards) if detail_cards else "<div class='card'><div class='empty-state'>暂无逐单明细。</div></div>")
        + f"<footer>瑞智核芯 • 智核比对（IntelliDiff）· 批次 {_escape(job_id)} 核心核验矩阵台账报告 · 导出于 {_escape(now_str)}</footer>"
        "</div></body></html>"
    )
    return html_doc.encode("utf-8")

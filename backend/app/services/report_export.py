from __future__ import annotations

import base64
import csv
import html
import io
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.services.evidence_crop import resolve_evidence_file

_VERDICT_TEXT = {
    "PASS": "校验通过",
    "FAIL": "核验不通过（存在差异）",
    "REVIEW_REQUIRED": "需人工复核",
    "INCOMPLETE": "无法完整核验",
    "PENDING_RETEST": "待复测",
}
_ENGINE_TEXT = {
    "ai_final": "AI 终验",
    "rule_fallback": "规则降级终验",
    "local_ocr_preview": "仅本地 OCR 预览（不作为双版本一致结论）",
}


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
        verdict = str(rec.get("verdict") or "")
        verdict_cls = "pass" if verdict == "PASS" else "fail" if verdict == "FAIL" else "warn"
        stats = rec.get("stats") or {}

        check_rows: list[str] = []
        for chk in rec.get("checksSnapshot") or []:
            if not isinstance(chk, dict):
                continue
            exempt = bool(chk.get("exempted"))
            status = "已豁免" if exempt else str(chk.get("status") or "")
            imgs = ""
            if chk.get("evidenceOldPath") or chk.get("evidenceNewPath"):
                imgs = (
                    '<div class="pair">'
                    + _render_evidence_img(
                        settings,
                        chk.get("evidenceOldPath"),
                        alt="旧版局部",
                        embed_base64=embed_base64,
                        zip_files=zip_files,
                    )
                    + _render_evidence_img(
                        settings,
                        chk.get("evidenceNewPath"),
                        alt="新版局部",
                        embed_base64=embed_base64,
                        zip_files=zip_files,
                    )
                    + "</div>"
                )
            check_rows.append(
                "<tr>"
                f"<td><strong>{_escape(chk.get('fieldLabel'))}</strong><div class='sub'>{_escape(chk.get('fieldKey'))}</div></td>"
                f"<td>{_escape(chk.get('oldPdfValue') or '-')}</td>"
                f"<td>{_escape(chk.get('newPdfValue') or '-')}</td>"
                f"<td><span class='badge {'exempt' if exempt else ''}'>{_escape(status)}</span>"
                f"{('<div class=sub>' + _escape(chk.get('exemptReason')) + '</div>') if exempt and chk.get('exemptReason') else ''}</td>"
                f"<td>{imgs or '<span class=muted>—</span>'}</td>"
                "</tr>"
            )

        is_batch_record = (
            str(rec.get("source") or "").upper() == "BATCH"
            or bool(rec.get("batchItemId"))
        )
        diff_cards: list[str] = []
        for d in ([] if is_batch_record else (rec.get("compareDiffsSnapshot") or [])):
            if not isinstance(d, dict):
                continue
            exempt = bool(d.get("exempted"))
            tag = "已豁免" if exempt else f"风险:{d.get('risk') or 'low'}"
            ev = d.get("evidence") if isinstance(d.get("evidence"), dict) else {}
            ev_kind = str(ev.get("kind") or "")
            old_p = d.get("oldPage")
            new_p = d.get("newPage")
            scope_label = (
                "文档级对象/结构证据"
                if (old_p is None and new_p is None)
                else f"旧P.{old_p or '-'} / 新P.{new_p or '-'}"
            )
            has_crops = bool(d.get("evidenceOldPath") or d.get("evidenceNewPath"))
            if has_crops:
                media_html = (
                    "<div class='pair'>"
                    + _render_evidence_img(
                        settings,
                        d.get("evidenceOldPath"),
                        alt=f"旧 P.{old_p or '-'}",
                        embed_base64=embed_base64,
                        zip_files=zip_files,
                    )
                    + _render_evidence_img(
                        settings,
                        d.get("evidenceNewPath"),
                        alt=f"新 P.{new_p or '-'}",
                        embed_base64=embed_base64,
                        zip_files=zip_files,
                    )
                    + "</div>"
                )
            else:
                detail_parts: list[str] = []
                if ev_kind:
                    detail_parts.append(f"判定={ev_kind}")
                if d.get("method"):
                    detail_parts.append(f"方法={d.get('method')}")
                for k in ("reason", "attachmentName", "change", "cryptoStatus", "postSigModified", "changedKeys"):
                    if ev.get(k) is not None and ev.get(k) != "":
                        detail_parts.append(f"{k}={ev.get(k)}")
                if isinstance(ev.get("boxChanges"), dict) and ev["boxChanges"]:
                    detail_parts.append(f"boxChanges={','.join(sorted(ev['boxChanges'].keys()))}")
                media_html = (
                    f"<div class='doc-evidence'>"
                    f"<strong>结构化证据卡</strong> · {_escape(scope_label)}"
                    f"{(' · ' + _escape('；'.join(detail_parts))) if detail_parts else ''}"
                    f"</div>"
                )
            diff_cards.append(
                "<div class='diff-box'>"
                f"<div class='diff-head'><span>{_escape(d.get('fieldLabel') or d.get('diffType'))} · {_escape(scope_label)}</span>"
                f"<span class='badge {'exempt' if exempt else ''}'>{_escape(tag)}</span></div>"
                f"<div class='diff-text'>旧：{_escape(d.get('oldText') or '—')} ｜ 新：{_escape(d.get('newText') or '—')}</div>"
                f"{media_html}"
                "</div>"
            )

        doc_type = str(rec.get("documentType") or "policy_contract")
        doc_key = str(rec.get("documentKey") or rec.get("policyNo") or "")
        sections.append(
            f"<section class='card'>"
            f"<div class='card-head'>"
            f"<div><h2>{_escape(doc_key)} · 第 {_escape(rec.get('roundNo') or 1)} 轮</h2>"
            f"<div class='sub'>{_escape(rid)} · 类型：{_escape(doc_type)} · 审核人：{_escape(rec.get('reviewer'))} · 终验：{_escape(_ENGINE_TEXT.get(str(rec.get('verifyEngine')), str(rec.get('verifyEngine'))))}</div></div>"
            f"<span class='badge {verdict_cls}'>{_escape(_VERDICT_TEXT.get(verdict, verdict))}</span>"
            f"</div>"
            f"<div class='kpis'>"
            f"<span>一致：{int(stats.get('matchedCount') or 0)}</span>"
            f"<span>有效差异：{int(stats.get('diffCount') or 0)}</span>"
            f"<span>致命：{int(stats.get('blockerCount') or 0)}</span>"
            f"<span>白名单豁免：{int(stats.get('exemptedCount') or 0)}</span>"
            f"</div>"
            f"<table><thead><tr><th>核心字段</th><th>基准文档</th><th>目标文档</th><th>结论</th><th>局部现场截图</th></tr></thead>"
            f"<tbody>{''.join(check_rows)}</tbody></table>"
            + (
                f"<h3>引擎差异与结构化证据 ({len(diff_cards)})</h3><div class='diff-grid'>{''.join(diff_cards)}</div>"
                if diff_cards
                else ""
            )
            + "</section>"
        )

    return (
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'/>"
        "<title>通用文档双版比对验收报告</title>"
        "<style>"
        "body{font-family:'Noto Sans SC','Source Han Sans SC','PingFang SC','Microsoft YaHei','WenQuanYi Micro Hei',system-ui,sans-serif;background:#f1f6fe;color:#0b1220;margin:0;padding:24px;line-height:1.55}"
        ".wrap{max-width:1160px;margin:0 auto}"
        "header{background:#fff;border:1px solid #d5e0ef;border-radius:14px;padding:18px 22px;margin-bottom:18px}"
        "h1{margin:0 0 6px;font-size:20px;color:#0b1220}"
        "h2{margin:0;font-size:17px}"
        "h3{margin:16px 0 10px;font-size:14px;color:#1e3a8a}"
        ".sub,.muted{font-size:12px;color:#475569}"
        ".card{background:#fff;border:1px solid #d5e0ef;border-radius:14px;padding:18px 20px;margin-bottom:16px}"
        ".card-head{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;border-bottom:1px solid #e2e9f3;padding-bottom:10px;margin-bottom:12px}"
        ".kpis{display:flex;flex-wrap:wrap;gap:14px;font-size:13px;background:#fbfdff;border:1px solid #e2e9f3;border-radius:8px;padding:8px 12px;margin-bottom:12px}"
        ".badge{display:inline-block;padding:2px 8px;border-radius:999px;font-size:12px;font-weight:600;background:#eff6ff;color:#1e40af;border:1px solid #bfdbfe}"
        ".badge.pass{background:#eef8f2;color:#0a7d32;border-color:#c5e4d0}"
        ".badge.fail{background:#fdf2f2;color:#c42323;border-color:#f0c8c8}"
        ".badge.warn{background:#fbf6ee;color:#9a3412;border-color:#ead4b4}"
        ".badge.exempt{background:#f1f5fb;color:#475569;border-color:#d5e0ef}"
        "table{width:100%;border-collapse:collapse;font-size:13px}"
        "th,td{border-bottom:1px solid #e2e9f3;padding:8px 10px;text-align:left;vertical-align:top}"
        "th{background:#f1f5fb;font-weight:600}"
        ".pair{display:grid;grid-template-columns:repeat(2,minmax(120px,1fr));gap:8px;margin-top:6px}"
        ".crop{margin:0;border:1px solid #d5e0ef;border-radius:6px;padding:4px;background:#fbfdff}"
        ".crop figcaption{font-size:11px;color:#475569;margin-bottom:4px}"
        ".crop img{max-width:100%;height:auto;display:block;border-radius:4px}"
        ".diff-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(340px,1fr));gap:10px}"
        ".diff-box{border:1px solid #e2e9f3;border-radius:10px;padding:10px;background:#fbfdff}"
        ".diff-head{display:flex;justify-content:space-between;gap:8px;font-size:13px;font-weight:600;margin-bottom:4px}"
        ".diff-text{font-size:12px;color:#334155;word-break:break-all}"
        ".doc-evidence{margin-top:8px;padding:8px 10px;border-radius:6px;background:#f1f5fb;border:1px dashed #cbd5e1;font-size:11.5px;color:#334155}"
        "</style></head><body><div class='wrap'>"
        f"<header><h1>瑞智核芯 • 智核比对（IntelliDiff）双版文档比对证据导出报告</h1>"
        f"<div class='sub'>导出时间：{_escape(now_str)} ｜ 文档记录数：{len(records)} 份</div></header>"
        f"{''.join(sections)}</div></body></html>"
    )


def build_export_markdown(records: list[dict[str, Any]]) -> bytes:
    blocks: list[str] = []
    for rec in records:
        verdict = str(rec.get("verdict") or "")
        engine = _ENGINE_TEXT.get(str(rec.get("verifyEngine")), str(rec.get("verifyEngine") or ""))
        doc_type = str(rec.get("documentType") or "policy_contract")
        doc_key = str(rec.get("documentKey") or rec.get("policyNo") or "")
        lines = [
            f"# 对比验证归档记录 ({_safe_md_cell(rec.get('id'))})",
            "",
            f"- **文档类型**: {_safe_md_cell(doc_type)} | **文档标识**: {_safe_md_cell(doc_key)} | **复测轮次**: 第 {int(rec.get('roundNo') or 1)} 轮",
            f"- **验证时间**: {_safe_md_cell(rec.get('createdAt'))} | **终验引擎**: {_safe_md_cell(engine)}",
            f"- **最终结论**: {_safe_md_cell(_VERDICT_TEXT.get(verdict, verdict))} | **审核人**: {_safe_md_cell(rec.get('reviewer'))}",
            f"- **审核备注**: {_safe_md_cell(rec.get('notes') or '无')}",
            "",
            "| 字段名 | 基准文档值 | 目标文档值 | 比对结论 | 截图索引 |",
            "| --- | --- | --- | --- | --- |",
        ]
        for chk in rec.get("checksSnapshot") or []:
            if not isinstance(chk, dict):
                continue
            status = "已豁免" if chk.get("exempted") else chk.get("status")
            crops = ", ".join(x for x in (chk.get("evidenceOldPath"), chk.get("evidenceNewPath")) if x) or "-"
            lines.append(
                f"| {_safe_md_cell(chk.get('fieldLabel'))} | {_safe_md_cell(chk.get('oldPdfValue') or '-')} | {_safe_md_cell(chk.get('newPdfValue') or '-')} | {_safe_md_cell(status)} | {_safe_md_cell(crops)} |"
            )
        is_batch_record = (
            str(rec.get("source") or "").upper() == "BATCH"
            or bool(rec.get("batchItemId"))
        )
        compare_diffs = (
            []
            if is_batch_record
            else [d for d in (rec.get("compareDiffsSnapshot") or []) if isinstance(d, dict)]
        )
        if compare_diffs:
            lines.extend(
                [
                    "",
                    "## 引擎差异与结构化证据清单",
                    "",
                    "| ID | 类型 | 风险 | 范围/页码 | 旧值 | 新值 | 证据摘要 |",
                    "| --- | --- | --- | --- | --- | --- | --- |",
                ]
            )
            for d in compare_diffs:
                ev = d.get("evidence") if isinstance(d.get("evidence"), dict) else {}
                old_p = d.get("oldPage")
                new_p = d.get("newPage")
                scope = "文档级" if (old_p is None and new_p is None) else f"旧P.{old_p or '-'} / 新P.{new_p or '-'}"
                tag = "已豁免" if d.get("exempted") else str(d.get("risk") or "low")
                crops = ", ".join(x for x in (d.get("evidenceOldPath"), d.get("evidenceNewPath")) if x)
                ev_summary = f"kind={ev.get('kind') or '-'}" + (f"; {crops}" if crops else "; 结构化证据")
                o_val = _safe_md_cell(d.get("oldText") or "-", max_len=120)
                n_val = _safe_md_cell(d.get("newText") or "-", max_len=120)
                lines.append(
                    f"| {_safe_md_cell(d.get('id') or '-')} | {_safe_md_cell(d.get('diffType') or 'text')} | {_safe_md_cell(tag)} | {_safe_md_cell(scope)} | {o_val} | {n_val} | {_safe_md_cell(ev_summary)} |"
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
        stats = rec.get("stats") or {}
        crop_paths = set()
        for entry in [*(rec.get("checksSnapshot") or []), *(rec.get("compareDiffsSnapshot") or [])]:
            if isinstance(entry, dict):
                for key in ("evidenceOldPath", "evidenceNewPath"):
                    val = entry.get(key)
                    if isinstance(val, str) and val:
                        crop_paths.add(val)
        writer.writerow(
            [
                _safe_csv_cell(rec.get("id") or ""),
                _safe_csv_cell(rec.get("policyNo") or ""),
                int(rec.get("roundNo") or 1),
                _safe_csv_cell(rec.get("previousRecordId") or ""),
                _safe_csv_cell(_VERDICT_TEXT.get(str(rec.get("verdict")), str(rec.get("verdict") or ""))),
                _safe_csv_cell(_ENGINE_TEXT.get(str(rec.get("verifyEngine")), str(rec.get("verifyEngine") or ""))),
                _safe_csv_cell(rec.get("source") or "MANUAL"),
                _safe_csv_cell(rec.get("reviewer") or ""),
                _safe_csv_cell(rec.get("createdAt") or ""),
                int(stats.get("totalChecks", 0) or 0),
                int(stats.get("matchedCount", 0) or 0),
                int(stats.get("diffCount", 0) or 0),
                int(stats.get("blockerCount", 0) or 0),
                int(stats.get("exemptedCount", 0) or 0),
                len(crop_paths),
                _safe_csv_cell(rec.get("notes") or ""),
                _safe_csv_cell(rec.get("documentType") or "policy_contract"),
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
            "旧页码",
            "新页码",
            "是否已豁免",
            "方法",
            "证据类型",
            "旧内容",
            "新内容",
            "截图路径",
        ]
    )
    for rec in records:
        rec_doc_type = rec.get("documentType") or "policy_contract"
        rec_doc_key = rec.get("documentKey") or rec.get("policyNo") or ""
        for d in rec.get("compareDiffsSnapshot") or []:
            if not isinstance(d, dict):
                continue
            ev = d.get("evidence") if isinstance(d.get("evidence"), dict) else {}
            crops = ";".join(x for x in (d.get("evidenceOldPath"), d.get("evidenceNewPath")) if x)
            diff_writer.writerow(
                [
                    _safe_csv_cell(rec.get("id") or ""),
                    _safe_csv_cell(rec_doc_type),
                    _safe_csv_cell(rec_doc_key),
                    _safe_csv_cell(rec.get("policyNo") or ""),
                    _safe_csv_cell(d.get("id") or ""),
                    _safe_csv_cell(d.get("diffType") or ""),
                    _safe_csv_cell(d.get("risk") or ""),
                    _safe_csv_cell(d.get("oldPage") if d.get("oldPage") is not None else "DOCUMENT"),
                    _safe_csv_cell(d.get("newPage") if d.get("newPage") is not None else "DOCUMENT"),
                    "Y" if d.get("exempted") else "N",
                    _safe_csv_cell(d.get("method") or ""),
                    _safe_csv_cell(ev.get("kind") or ""),
                    _safe_csv_cell(str(d.get("oldText") or "")[:400]),
                    _safe_csv_cell(str(d.get("newText") or "")[:400]),
                    _safe_csv_cell(crops),
                ]
            )
    diff_csv_bytes = ("\ufeff" + diff_csv_buf.getvalue()).encode("utf-8")

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("index.html", html_text.encode("utf-8"))
        zf.writestr("verification_records.csv", csv_bytes)
        zf.writestr("compare_diffs.csv", diff_csv_bytes)
        for arcname, content in sorted(zip_files.items()):
            zf.writestr(arcname, content)
    return out.getvalue()


_BATCH_STATUS_LABELS = {
    "COMPLETED": "已完成",
    "COMPLETED_WITH_ERRORS": "完成（含异常）",
    "FAILED": "执行失败",
    "INTERRUPTED": "已中断",
    "CANCELLED": "已取消",
    "RUNNING": "执行中",
    "PENDING": "排队中",
}

_CHECK_STATUS_LABELS = {
    "MATCH": "一致",
    "OLD_MATCH_XML_ONLY": "基准一致",
    "NEW_MATCH_XML_ONLY": "目标一致",
    "XML_ONLY": "仅源数据",
    "BOTH_DIFF": "双端差异",
    "OLD_PLATFORM_DIFF": "基准差异",
    "NEW_PLATFORM_ERR": "目标异常",
}

_TRIGGER_LABELS = {
    "MANUAL": "手动触发",
    "SCHEDULED": "定时调度",
    "RESUME": "断点续跑",
}


def _format_duration_ms(ms: object) -> str:
    try:
        val = int(ms or 0)
    except (TypeError, ValueError):
        return "—"
    if val <= 0:
        return "—"
    if val < 1000:
        return f"{val} ms"
    secs = val / 1000.0
    if secs < 60:
        return f"{secs:.1f} s"
    mins = int(secs // 60)
    rem = secs % 60
    return f"{mins}m {rem:.0f}s"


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


def _verdict_badge_class(verdict: str, exec_status: str = "") -> str:
    v = verdict.upper()
    e = exec_status.upper()
    if v == "PASS":
        return "pass"
    if v in {"FAIL", "INCOMPLETE", "REVIEW_REQUIRED"} or e in {"FAILED", "INTERRUPTED"}:
        return "fail"
    return "neutral"


def build_batch_ledger_html(
    settings: Settings,  # noqa: ARG001 - kept for signature parity with other export builders
    report: dict[str, Any],
    records_by_id: dict[str, dict[str, Any]] | None = None,
) -> bytes:
    """Render one clean, print-ready acceptance ledger HTML report for an entire batch job.

    Deliberately omits the verbose '引擎差异与结构化证据' section while preserving all
    essential batch KPIs, risk-ordered policy summary table, core-field verification
    matrices, verdict reasons, reviewer/engine metadata, and failure/skip diagnostics.
    """
    now_str = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    job = report.get("job") if isinstance(report.get("job"), dict) else {}
    summary = report.get("summary") if isinstance(report.get("summary"), dict) else {}
    raw_policies = [p for p in (report.get("policies") or []) if isinstance(p, dict)]
    policies = sorted(raw_policies, key=_policy_sort_key)
    rec_map = records_by_id or {}

    job_id = str(job.get("id") or "batch")
    job_name = str(job.get("name") or f"批量核验任务 {job_id}")
    job_status = str(job.get("status") or "").upper()
    job_status_label = _BATCH_STATUS_LABELS.get(job_status, job_status or "—")
    job_status_cls = "pass" if job_status == "COMPLETED" else "fail" if job_status in {"FAILED", "INTERRUPTED", "COMPLETED_WITH_ERRORS"} else "neutral"
    trigger_label = _TRIGGER_LABELS.get(str(job.get("trigger") or "").upper(), str(job.get("trigger") or "—"))

    total_policies = int(summary.get("totalPolicies") or len(policies))
    compared_policies = int(summary.get("comparedPolicies") or 0)
    pass_policies = int(summary.get("passPolicies") or summary.get("consistentPolicies") or 0)
    fail_policies = int(summary.get("failPolicies") or summary.get("inconsistentPolicies") or 0)
    review_policies = int(summary.get("reviewRequiredPolicies") or 0)
    incomplete_policies = int(summary.get("incompletePolicies") or 0)
    failed_exec = int(summary.get("failedPolicies") or 0)
    skipped_exec = int(summary.get("skippedPolicies") or 0)
    interrupted_exec = int(summary.get("interruptedPolicies") or 0)
    abnormal_exec = failed_exec + skipped_exec + interrupted_exec
    core_diff_total = int(summary.get("totalCoreFieldsDiff") or 0)
    core_checked_total = int(summary.get("totalCoreFieldsChecked") or 0)
    pass_rate = f"{(pass_policies / compared_policies * 100):.1f}%" if compared_policies > 0 else "—"

    overview_rows: list[str] = []
    detail_cards: list[str] = []

    for idx, pol in enumerate(policies, start=1):
        anchor = f"policy-{idx}"
        policy_no = str(pol.get("policyNo") or "—")
        exec_status = str(pol.get("executionStatus") or "").upper()
        fv = str(pol.get("finalVerdict") or "").upper()
        fv_label = str(pol.get("finalVerdictLabel") or _VERDICT_TEXT.get(fv, "") or pol.get("verdictLabel") or exec_status or "—")
        badge_cls = _verdict_badge_class(fv, exec_status)

        rec_id = str(pol.get("verificationRecordId") or "")
        rec = rec_map.get(rec_id) if rec_id else None

        cf_summary = pol.get("coreFieldSummary") if isinstance(pol.get("coreFieldSummary"), dict) else {}
        cf_matched = int(cf_summary.get("matched") or 0)
        cf_diff = int(cf_summary.get("diff") or 0)
        cf_exempt = int(cf_summary.get("exempted") or 0)
        cf_total = int(cf_summary.get("total") or 0)

        diff_fields = [d for d in (pol.get("diffCoreFields") or []) if isinstance(d, dict)]
        reasons = [str(r) for r in (pol.get("verdictReasons") or []) if str(r).strip()]
        error_msg = str(pol.get("errorMessage") or "").strip()
        skip_reason = str(pol.get("skipReason") or "").strip()

        if diff_fields:
            brief_labels = "、".join(
                str(d.get("fieldLabel") or d.get("fieldKey") or "")
                for d in diff_fields[:4]
                if (d.get("fieldLabel") or d.get("fieldKey"))
            )
            key_note = f"核心字段差异：{brief_labels}" + (f" 等 {len(diff_fields)} 项" if len(diff_fields) > 4 else "")
        elif error_msg:
            key_note = error_msg[:120]
        elif skip_reason:
            key_note = f"跳过原因：{skip_reason}"
        elif reasons and fv != "PASS":
            key_note = "；".join(reasons[:2])[:140]
        elif fv == "PASS":
            key_note = "核心字段与双版校验全部一致"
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

        # Build concise detail card for this policy (NO 引擎差异与结构化证据)
        core_fields = [c for c in (pol.get("coreFields") or []) if isinstance(c, dict)]
        if not core_fields and rec and isinstance(rec.get("checksSnapshot"), list):
            core_fields = [c for c in rec["checksSnapshot"] if isinstance(c, dict)]

        reviewer = str((rec or {}).get("reviewer") or job.get("actor") or "系统批量核验")
        verify_engine_raw = str((rec or {}).get("verifyEngine") or "")
        verify_engine_label = _ENGINE_TEXT.get(verify_engine_raw, verify_engine_raw or "确定性规则终验")
        round_no = int((rec or {}).get("roundNo") or 1)
        notes = str((rec or {}).get("notes") or "").strip()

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
        if reasons and fv != "PASS":
            reason_items = "".join(f"<li>{_escape(r)}</li>" for r in reasons[:5])
            reason_html = f"<div class='callout callout-alert'><strong>裁决依据</strong><ul>{reason_items}</ul></div>"
        elif error_msg or skip_reason:
            msg = error_msg or f"跳过原因：{skip_reason}"
            reason_html = f"<div class='callout callout-alert'><strong>执行说明</strong><div>{_escape(msg)}</div></div>"

        notes_html = (
            f"<div class='callout callout-note'><strong>审核备注</strong>：{_escape(notes)}</div>"
            if notes
            else ""
        )

        if core_fields:
            field_rows: list[str] = []
            for chk in core_fields:
                exempt = bool(chk.get("exempted"))
                raw_st = str(chk.get("status") or "").upper()
                is_diff_row = (not exempt) and raw_st not in {"MATCH", "OLD_MATCH_XML_ONLY", "NEW_MATCH_XML_ONLY", "XML_ONLY", ""}
                st_label = "已豁免" if exempt else _CHECK_STATUS_LABELS.get(raw_st, raw_st or "—")
                st_cls = "neutral" if exempt else ("fail" if is_diff_row else "pass")
                exempt_reason = str(chk.get("exemptReason") or "").strip()
                field_rows.append(
                    f"<tr class='{'row-diff' if is_diff_row else ''}'>"
                    f"<td><strong>{_escape(chk.get('fieldLabel') or chk.get('fieldKey'))}</strong>"
                    f"<div class='sub mono'>{_escape(chk.get('fieldKey') or '')}</div></td>"
                    f"<td>{_escape(chk.get('oldPdfValue') or '—')}</td>"
                    f"<td>{_escape(chk.get('newPdfValue') or '—')}</td>"
                    f"<td><span class='badge {st_cls}'>{_escape(st_label)}</span>"
                    + (f"<div class='sub'>{_escape(exempt_reason)}</div>" if exempt and exempt_reason else "")
                    + "</td></tr>"
                )
            body_html = (
                "<div class='table-wrap'>"
                "<table><thead><tr>"
                "<th style='width:22%'>核心字段</th>"
                "<th style='width:31%'>基准文档</th>"
                "<th style='width:31%'>目标文档</th>"
                "<th style='width:16%'>比对结论</th>"
                "</tr></thead>"
                f"<tbody>{''.join(field_rows)}</tbody></table></div>"
            )
        else:
            body_html = (
                "<div class='empty-state'>"
                f"本保单执行状态为 <strong>{_escape(exec_status or '未知')}</strong>，未生成核心字段核对矩阵。"
                "</div>"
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
            f"{reason_html}{notes_html}{body_html}"
            "</article>"
        )

    s3_prefix = str(job.get("s3Prefix") or "").strip() or "—"
    error_summary = str(job.get("errorSummary") or "").strip()
    error_banner = (
        f"<div class='callout callout-alert' style='margin-bottom:18px'><strong>批次异常摘要</strong>：{_escape(error_summary)}</div>"
        if error_summary
        else ""
    )

    html_doc = (
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'/>"
        f"<title>批量任务验收台账报告 · {_escape(job_id)}</title>"
        "<style>"
        "*{box-sizing:border-box}"
        "body{font-family:'Inter','Noto Sans SC','Source Han Sans SC','PingFang SC','Microsoft YaHei',system-ui,sans-serif;"
        "background:#f1f6fe;color:#0b1220;margin:0;padding:28px 20px;line-height:1.6;font-size:14px}"
        ".wrap{max-width:1180px;margin:0 auto}"
        ".card{position:relative;background:#ffffff;border:1px solid #d5e0ef;border-radius:0;padding:20px 24px;margin-bottom:18px}"
        ".card::before,.card::after{content:'';position:absolute;width:8px;height:8px;border-color:#2563eb;border-style:solid;pointer-events:none}"
        ".card::before{top:-1px;left:-1px;border-width:1.5px 0 0 1.5px}"
        ".card::after{bottom:-1px;right:-1px;border-width:0 1.5px 1.5px 0}"
        "header.card{padding:22px 26px}"
        ".brand-line{font-size:12px;color:#2563eb;font-weight:600;letter-spacing:0.04em;margin-bottom:6px}"
        ".head-row{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;flex-wrap:wrap}"
        "h1{margin:0 0 8px;font-size:22px;font-weight:600;color:#0b1220;letter-spacing:0.01em}"
        "h2{margin:0 0 14px;font-size:17px;font-weight:600;color:#0b1220}"
        "h3{margin:0 0 4px;font-size:15.5px;font-weight:600;color:#0b1220}"
        ".sub,.muted{font-size:12.5px;color:#475569}"
        ".mono{font-family:'Geist Mono','JetBrains Mono','Consolas',monospace;font-size:12px}"
        ".meta-grid{display:flex;flex-wrap:wrap;gap:8px 22px;margin-top:12px;padding-top:12px;border-top:1px solid #e2e9f3;font-size:12.5px;color:#334155}"
        ".kpi-grid{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:1px;background:#d5e0ef;border:1px solid #d5e0ef;margin-bottom:18px}"
        ".kpi-cell{background:#ffffff;padding:14px 16px}"
        ".kpi-label{font-size:12px;color:#475569;margin-bottom:6px}"
        ".kpi-val{font-size:22px;font-weight:600;color:#0b1220;font-variant-numeric:tabular-nums;line-height:1.2}"
        ".kpi-sub{font-size:12px;color:#475569;margin-top:4px;font-variant-numeric:tabular-nums}"
        ".kpi-ok{color:#0a7d32}.kpi-err{color:#D2042D}.kpi-brand{color:#2563eb}"
        ".badge{display:inline-block;padding:2px 9px;border-radius:2px;font-size:12px;font-weight:600;border:1px solid transparent;white-space:nowrap}"
        ".badge.pass{background:#eef8f2;color:#0a7d32;border-color:#c5e4d0}"
        ".badge.fail{background:#fdf2f4;color:#D2042D;border-color:#f0c4cc}"
        ".badge.neutral{background:#f1f5fb;color:#475569;border-color:#d5e0ef}"
        ".table-wrap{overflow-x:auto}"
        "table{width:100%;border-collapse:collapse;font-size:13.5px}"
        "th,td{border-bottom:1px solid #e2e9f3;padding:9px 11px;text-align:left;vertical-align:top;word-break:break-word}"
        "th{background:#f1f5fb;color:#334155;font-size:12.5px;font-weight:600;border-bottom:1px solid #d5e0ef}"
        "tr.row-alert td{background:#fff8f9}"
        "tr.row-diff td{background:#fdf2f4}"
        ".num{font-variant-numeric:tabular-nums;white-space:nowrap}"
        ".num-ok{color:#0a7d32;font-weight:600}.num-err{color:#D2042D;font-weight:600}.num-muted{color:#475569}"
        ".policy-link{color:#2563eb;font-weight:600;text-decoration:none}"
        ".policy-link:hover{text-decoration:underline}"
        ".note-cell{color:#334155;font-size:13px}"
        ".card-head{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;border-bottom:1px solid #e2e9f3;padding-bottom:12px;margin-bottom:12px}"
        ".card-head-right{display:flex;align-items:center;gap:10px;flex-shrink:0}"
        ".top-link{font-size:12px;color:#2563eb;text-decoration:none}"
        ".top-link:hover{text-decoration:underline}"
        ".callout{padding:10px 14px;border:1px solid #e2e9f3;margin-bottom:12px;font-size:13px}"
        ".callout ul{margin:4px 0 0;padding-left:18px}"
        ".callout-alert{background:#fdf2f4;border-color:#f0c4cc;color:#9f1239}"
        ".callout-note{background:#fbfdff;border-color:#d5e0ef;color:#334155}"
        ".empty-state{padding:14px 16px;background:#fbfdff;border:1px solid #e2e9f3;color:#475569;font-size:13px}"
        ".section-title{display:flex;justify-content:space-between;align-items:baseline;margin:24px 0 12px}"
        "footer{text-align:center;font-size:12px;color:#475569;padding:12px 0 24px}"
        "@media (max-width:900px){.kpi-grid{grid-template-columns:repeat(3,minmax(0,1fr))}}"
        "@media (max-width:560px){.kpi-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}"
        "@media print{body{background:#fff;padding:0}.card{break-inside:avoid;border-color:#cbd5e1}.top-link{display:none}}"
        "</style></head><body id='top'><div class='wrap'>"
        "<header class='card'>"
        "<div class='brand-line'>瑞智核芯 • 智核比对（IntelliDiff）</div>"
        "<div class='head-row'>"
        f"<div><h1>批量任务验收台账报告 · {_escape(job_name)}</h1>"
        f"<div class='sub'>一个批次统一一份验收报告，聚焦批次裁决总览、核心字段一致性核对与异常清单</div></div>"
        f"<span class='badge {job_status_cls}'>{_escape(job_status_label)}</span>"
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
        "<section class='kpi-grid' aria-label='批次验收核心指标'>"
        f"<div class='kpi-cell'><div class='kpi-label'>合同总数 / 已比对</div><div class='kpi-val'>{total_policies}</div><div class='kpi-sub'>已比对 {compared_policies} 份</div></div>"
        f"<div class='kpi-cell'><div class='kpi-label'>验收通过（PASS）</div><div class='kpi-val kpi-ok'>{pass_policies}</div><div class='kpi-sub'>通过率 {pass_rate}</div></div>"
        f"<div class='kpi-cell'><div class='kpi-label'>核验不通过（FAIL）</div><div class='kpi-val {'kpi-err' if fail_policies > 0 else ''}'>{fail_policies}</div><div class='kpi-sub'>存在实质差异</div></div>"
        f"<div class='kpi-cell'><div class='kpi-label'>待复核 / 无法判定</div><div class='kpi-val {'kpi-err' if (review_policies + incomplete_policies) > 0 else ''}'>{review_policies + incomplete_policies}</div><div class='kpi-sub'>复核 {review_policies} · 无法判定 {incomplete_policies}</div></div>"
        f"<div class='kpi-cell'><div class='kpi-label'>执行失败 / 跳过 / 中断</div><div class='kpi-val {'kpi-err' if abnormal_exec > 0 else ''}'>{abnormal_exec}</div><div class='kpi-sub'>失败 {failed_exec} · 跳过 {skipped_exec} · 中断 {interrupted_exec}</div></div>"
        f"<div class='kpi-cell'><div class='kpi-label'>核心字段差异数</div><div class='kpi-val {'kpi-err' if core_diff_total > 0 else 'kpi-brand'}'>{core_diff_total}</div><div class='kpi-sub'>共核对 {core_checked_total} 项字段</div></div>"
        "</section>"
        "<section class='card'>"
        f"<h2>批次保单验收总览（共 {len(policies)} 份，按风险优先级排序）</h2>"
        + (
            "<div class='table-wrap'><table><thead><tr>"
            "<th style='width:5%'>#</th>"
            "<th style='width:20%'>保单号 / 合同</th>"
            "<th style='width:14%'>最终裁决</th>"
            "<th style='width:14%'>核心字段（一致/差异）</th>"
            "<th style='width:9%'>页数（旧/新）</th>"
            "<th style='width:9%'>耗时</th>"
            "<th>重点说明</th>"
            "</tr></thead>"
            f"<tbody>{''.join(overview_rows)}</tbody></table></div>"
            if overview_rows
            else "<div class='empty-state'>本批次暂无保单记录。</div>"
        )
        + "</section>"
        f"<div class='section-title'><h2>逐单核心字段验收明细（{len(detail_cards)} 份）</h2>"
        "<span class='sub'>仅展示核心字段对照、裁决结论与异常说明</span></div>"
        + ("".join(detail_cards) if detail_cards else "<div class='card'><div class='empty-state'>暂无逐单明细。</div></div>")
        + f"<footer>瑞智核芯 • 智核比对（IntelliDiff）· 批次 {_escape(job_id)} 验收台账报告 · 导出于 {_escape(now_str)}</footer>"
        "</div></body></html>"
    )
    return html_doc.encode("utf-8")

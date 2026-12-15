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

        diff_cards: list[str] = []
        for d in rec.get("compareDiffsSnapshot") or []:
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
        compare_diffs = [d for d in (rec.get("compareDiffsSnapshot") or []) if isinstance(d, dict)]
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

"""Markdown Document Comparison Engine (`markdown_v1`).

Provides three complementary comparison layers clearly separated in output:
1. **Source Diff** (reusing `text_common.py`): exact line & intraline diff with original offsets.
2. **AST / Structural Diff**: headings & hierarchy paths, paragraphs, ordered/unordered/task lists,
   blockquotes, GFM pipe tables (headers & cells), fenced code blocks (language & body),
   links, images, inline code, emphasis/strikethrough, horizontal rules, and moved blocks.
3. **Safe Rendered HTML Diff**: generates XSS-sanitized HTML (all raw HTML escaped, `<script>`/
   `<iframe>`/`on*` neutralized, `javascript:`/`vbscript:`/`data:` URIs blocked, external images
   not auto-loaded by default) and compares rendered visible text to distinguish source-only
   syntax changes (e.g. `*foo*` vs `_foo_`) from actual rendered output changes.
"""

from __future__ import annotations

import difflib
import html
import re
import time
from typing import Any, Callable

from app.services.compare_platform.cancellation import check_cancelled

from app.services.compare_engines.base_native import (
    NativeCompareEnginePlugin,
    Provenance,
    UnifiedCoverageLedger,
    UnifiedDifference,
    UnifiedEvidence,
    UnifiedLocation,
    build_artifact_meta,
    build_unified_result,
    deterministic_confidence,
    make_diff_id,
)
from app.services.compare_engines.text_common import compute_line_diff, decode_text_bytes
from app.services.compare_platform.protocol import ComparisonResult
from app.services.compare_platform.registry import (
    EngineCapability,
    EngineRouteError,
    ResourceProfile,
)

ENGINE_ID = "markdown_v1"
ENGINE_VERSION = "2.0.0"

ALLOWED_COMPARE_MODES = ("comprehensive", "source_only", "structural", "rendered")

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_FENCE_RE = re.compile(r"^(\s*)(```+|~~~+)(.*)$")
_HR_RE = re.compile(r"^\s*(?:[-*_]\s*){3,}$")
_UL_RE = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_OL_RE = re.compile(r"^(\s*)(\d+)\.\s+(.*)$")
_TASK_RE = re.compile(r"^\[( |x|X)\]\s+(.*)$")
_BQ_RE = re.compile(r"^\s*>\s?(.*)$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$")

_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+[\"']([^\"']*)[\"'])?\)")
_LINK_RE = re.compile(r"(?<!!)\[([^\]]+)\]\(([^)\s]+)(?:\s+[\"']([^\"']*)[\"'])?\)")
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_BOLD_RE = re.compile(r"(\*\*|__)(.+?)\1")
_ITALIC_RE = re.compile(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)|(?<!_)_(?!_)(.+?)(?<!_)_(?!_)")
_STRIKE_RE = re.compile(r"~~(.+?)~~")
_SAFE_URL_SCHEME_RE = re.compile(r"^(?:https?://|mailto:|#|/|\./|\.\./)", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<\s*/?\s*([A-Za-z][A-Za-z0-9-]*)[^>]*>", re.IGNORECASE)
_DANGEROUS_HTML_TAGS = frozenset(
    {"script", "iframe", "object", "embed", "style", "form", "svg", "math", "base", "meta", "link", "applet", "frame", "frameset"}
)
_DANGEROUS_ATTR_RE = re.compile(r"\b(?:on[a-z]{2,}|srcdoc|formaction)\s*=", re.IGNORECASE)


def _sanitize_url(url: str) -> tuple[str, bool]:
    # Strip ASCII control characters & whitespace before scheme inspection (defeats java&#x09;script:)
    u = html.unescape(url).strip()
    compact = re.sub(r"[\x00-\x20\x7f]+", "", u)
    if not compact:
        return "#blocked-unsafe-uri", True
    if _SAFE_URL_SCHEME_RE.match(compact):
        return u, False
    # Allow relative paths only when no colon precedes the first slash (no arbitrary scheme)
    first_colon = compact.find(":")
    first_slash = compact.find("/")
    if first_colon == -1 or (first_slash != -1 and first_slash < first_colon):
        return u, False
    return "#blocked-unsafe-uri", True


def _strip_inline_markdown(text: str) -> str:
    """Convert inline markdown to visible rendered plain text."""
    out = _IMAGE_RE.sub(lambda m: m.group(1) or "[image]", text)
    out = _LINK_RE.sub(lambda m: m.group(1), out)
    out = _INLINE_CODE_RE.sub(lambda m: m.group(1), out)
    out = _BOLD_RE.sub(lambda m: m.group(2), out)
    out = _STRIKE_RE.sub(lambda m: m.group(1), out)
    out = _ITALIC_RE.sub(lambda m: m.group(1) or m.group(2) or "", out)
    return re.sub(r"\s+", " ", out).strip()


def _render_inline_safe_html(text: str, *, block_external_images: bool = True) -> tuple[str, int]:
    """Safely render inline Markdown to HTML (all raw HTML sanitized/escaped, XSS/scripts impossible)."""
    blocked_count = 0

    # Replace dangerous raw HTML tags (e.g. <script>, <svg onload=...>, <img onerror=...>) before escaping
    blocked_tokens: list[str] = []

    def _raw_tag_repl(m: re.Match[str]) -> str:
        nonlocal blocked_count
        tag = m.group(1).lower()
        full = m.group(0)
        if tag in _DANGEROUS_HTML_TAGS or _DANGEROUS_ATTR_RE.search(full):
            blocked_count += 1
            blocked_tokens.append(f'<span class="md-blocked-asset">[已拦截危险 HTML 标签: {html.escape(tag)}]</span>')
            return f"\x00BLK{len(blocked_tokens) - 1}\x00"
        return full

    pre_sanitized = _HTML_TAG_RE.sub(_raw_tag_repl, text)
    escaped = html.escape(pre_sanitized, quote=True)

    # Inline code first using placeholder tokens so underscores inside code stay untouched
    code_tokens: list[str] = []

    def _code_repl(m: re.Match[str]) -> str:
        code_tokens.append(f"<code>{m.group(1)}</code>")
        return f"\x00CODE{len(code_tokens) - 1}\x00"

    escaped = _INLINE_CODE_RE.sub(_code_repl, escaped)

    def _img_repl(m: re.Match[str]) -> str:
        nonlocal blocked_count
        alt = m.group(1)
        raw_url = html.unescape(m.group(2))
        safe_url, was_blocked = _sanitize_url(raw_url)
        if was_blocked:
            blocked_count += 1
            return f'<span class="md-blocked-asset">[已拦截危险图像链接: {alt}]</span>'
        if block_external_images and re.match(r"^https?://", safe_url, re.IGNORECASE):
            return f'<span class="md-ext-img" data-src="{html.escape(safe_url, quote=True)}">[外部图片已默认阻止加载: {alt or safe_url}]</span>'
        return f'<span class="md-local-img" data-src="{html.escape(safe_url, quote=True)}">[图片: {alt or safe_url}]</span>'

    def _link_repl(m: re.Match[str]) -> str:
        nonlocal blocked_count
        label = m.group(1)
        raw_url = html.unescape(m.group(2))
        safe_url, was_blocked = _sanitize_url(raw_url)
        if was_blocked:
            blocked_count += 1
            return f'<span class="md-blocked-link">{label} [已拦截不安全链接]</span>'
        return f'<a href="{html.escape(safe_url, quote=True)}" rel="noopener noreferrer" data-md-link="true">{label}</a>'

    escaped = _IMAGE_RE.sub(_img_repl, escaped)
    escaped = _LINK_RE.sub(_link_repl, escaped)
    escaped = _BOLD_RE.sub(r"<strong>\2</strong>", escaped)
    escaped = _STRIKE_RE.sub(r"<del>\1</del>", escaped)
    escaped = _ITALIC_RE.sub(lambda m: f"<em>{m.group(1) or m.group(2)}</em>", escaped)

    for idx, tok in enumerate(code_tokens):
        escaped = escaped.replace(f"\x00CODE{idx}\x00", tok)
    for idx, tok in enumerate(blocked_tokens):
        escaped = escaped.replace(f"\x00BLK{idx}\x00", tok)
    return escaped, blocked_count


def _parse_pipe_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [cell.strip() for cell in s.split("|")]


def parse_markdown_ast(text: str, *, block_external_images: bool = True) -> dict[str, Any]:
    """Parse Markdown into a structured AST with heading hierarchy, inline links/images, and safe HTML."""
    lines = text.splitlines()
    n = len(lines)
    blocks: list[dict[str, Any]] = []
    heading_stack: list[tuple[int, str]] = []
    links: list[dict[str, Any]] = []
    images: list[dict[str, Any]] = []
    unsafe_html_hits: list[dict[str, Any]] = []
    html_parts: list[str] = []
    blocked_xss_count = 0

    def _cur_path() -> str:
        return " > ".join(h[1] for h in heading_stack) or "文档根"

    def _scan_inline(chunk: str, line_no: int) -> None:
        for m in _IMAGE_RE.finditer(chunk):
            images.append({"alt": m.group(1), "src": m.group(2), "line": line_no, "section": _cur_path()})
        for m in _LINK_RE.finditer(chunk):
            links.append({"text": m.group(1), "href": m.group(2), "line": line_no, "section": _cur_path()})
        for m in _HTML_TAG_RE.finditer(chunk):
            tag = m.group(1).lower()
            if tag in _DANGEROUS_HTML_TAGS or _DANGEROUS_ATTR_RE.search(m.group(0)):
                unsafe_html_hits.append({"tag": tag, "line": line_no, "snippet": m.group(0)[:120]})

    i = 0
    while i < n:
        ln = lines[i]
        line_no = i + 1
        if not ln.strip():
            i += 1
            continue

        # 1. Fenced code block
        fm = _FENCE_RE.match(ln)
        if fm:
            fence = fm.group(2)
            lang = fm.group(3).strip().split()[0] if fm.group(3).strip() else ""
            start_line = line_no
            i += 1
            body_lines: list[str] = []
            while i < n and not lines[i].lstrip().startswith(fence[:3]):
                body_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1
            code_text = "\n".join(body_lines)
            blocks.append(
                {
                    "type": "code_block",
                    "language": lang,
                    "text": code_text,
                    "renderedText": code_text,
                    "lineStart": start_line,
                    "lineEnd": i,
                    "sectionPath": _cur_path(),
                }
            )
            html_parts.append(f'<pre data-lang="{html.escape(lang, quote=True)}"><code>{html.escape(code_text)}</code></pre>')
            continue

        # 2. Heading
        hm = _HEADING_RE.match(ln)
        if hm:
            level = len(hm.group(1))
            raw_title = hm.group(2).strip()
            rendered_title = _strip_inline_markdown(raw_title)
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, rendered_title))
            _scan_inline(raw_title, line_no)
            safe_h, b_cnt = _render_inline_safe_html(raw_title, block_external_images=block_external_images)
            blocked_xss_count += b_cnt
            blocks.append(
                {
                    "type": "heading",
                    "level": level,
                    "text": raw_title,
                    "renderedText": rendered_title,
                    "lineStart": line_no,
                    "lineEnd": line_no,
                    "sectionPath": _cur_path(),
                }
            )
            html_parts.append(f"<h{level}>{safe_h}</h{level}>")
            i += 1
            continue

        # 3. Horizontal rule
        if _HR_RE.match(ln):
            blocks.append({"type": "hr", "text": "---", "renderedText": "---", "lineStart": line_no, "lineEnd": line_no, "sectionPath": _cur_path()})
            html_parts.append("<hr />")
            i += 1
            continue

        # 4. GFM Table
        if "|" in ln and i + 1 < n and _TABLE_SEP_RE.match(lines[i + 1]):
            start_line = line_no
            headers = _parse_pipe_row(ln)
            for c in headers:
                _scan_inline(c, start_line)
            i += 2
            rows: list[list[str]] = []
            row_lines: list[int] = []
            while i < n and "|" in lines[i] and lines[i].strip():
                parsed_row = _parse_pipe_row(lines[i])
                rows.append(parsed_row)
                row_lines.append(i + 1)
                for c in parsed_row:
                    _scan_inline(c, i + 1)
                i += 1
            rendered_cells = [" | ".join(_strip_inline_markdown(c) for c in headers)] + [
                " | ".join(_strip_inline_markdown(c) for c in r) for r in rows
            ]
            blocks.append(
                {
                    "type": "table",
                    "headers": headers,
                    "rows": rows,
                    "text": "\n".join(rendered_cells),
                    "renderedText": "\n".join(rendered_cells),
                    "lineStart": start_line,
                    "lineEnd": i,
                    "sectionPath": _cur_path(),
                }
            )
            th_parts: list[str] = []
            for c in headers:
                sh, bc = _render_inline_safe_html(c, block_external_images=block_external_images)
                blocked_xss_count += bc
                th_parts.append(f"<th>{sh}</th>")
            tr_parts: list[str] = []
            for r in rows:
                td_parts: list[str] = []
                for c in r:
                    sh, bc = _render_inline_safe_html(c, block_external_images=block_external_images)
                    blocked_xss_count += bc
                    td_parts.append(f"<td>{sh}</td>")
                tr_parts.append(f"<tr>{''.join(td_parts)}</tr>")
            html_parts.append(f"<table><thead><tr>{''.join(th_parts)}</tr></thead><tbody>{''.join(tr_parts)}</tbody></table>")
            continue

        # 5. Blockquote
        bm = _BQ_RE.match(ln)
        if bm:
            start_line = line_no
            bq_lines: list[str] = []
            while i < n:
                m2 = _BQ_RE.match(lines[i])
                if not m2:
                    break
                bq_lines.append(m2.group(1))
                _scan_inline(m2.group(1), i + 1)
                i += 1
            raw_bq = "\n".join(bq_lines)
            safe_bq, b_cnt = _render_inline_safe_html(raw_bq, block_external_images=block_external_images)
            blocked_xss_count += b_cnt
            blocks.append(
                {
                    "type": "blockquote",
                    "text": raw_bq,
                    "renderedText": _strip_inline_markdown(raw_bq),
                    "lineStart": start_line,
                    "lineEnd": i,
                    "sectionPath": _cur_path(),
                }
            )
            html_parts.append(f"<blockquote>{safe_bq}</blockquote>")
            continue

        # 6. List (unordered / ordered / task)
        um = _UL_RE.match(ln)
        om = _OL_RE.match(ln)
        if um or om:
            start_line = line_no
            ordered = bool(om)
            items: list[dict[str, Any]] = []
            li_html: list[str] = []
            while i < n:
                m_u = _UL_RE.match(lines[i])
                m_o = _OL_RE.match(lines[i])
                if ordered and not m_o:
                    break
                if not ordered and not m_u:
                    break
                item_raw = (m_o.group(3) if m_o else m_u.group(2))  # type: ignore[union-attr]
                _scan_inline(item_raw, i + 1)
                tm = _TASK_RE.match(item_raw)
                checked: bool | None = None
                if tm:
                    checked = tm.group(1).lower() == "x"
                    item_raw = tm.group(2)
                safe_item, b_cnt = _render_inline_safe_html(item_raw, block_external_images=block_external_images)
                blocked_xss_count += b_cnt
                prefix = ("[x] " if checked else "[ ] ") if checked is not None else ""
                items.append({"raw": item_raw, "rendered": prefix + _strip_inline_markdown(item_raw), "checked": checked, "line": i + 1})
                li_html.append(f"<li>{prefix}{safe_item}</li>")
                i += 1
            tag = "ol" if ordered else "ul"
            blocks.append(
                {
                    "type": "task_list" if any(it["checked"] is not None for it in items) else ("ordered_list" if ordered else "unordered_list"),
                    "items": items,
                    "text": "\n".join(it["raw"] for it in items),
                    "renderedText": "\n".join(it["rendered"] for it in items),
                    "lineStart": start_line,
                    "lineEnd": i,
                    "sectionPath": _cur_path(),
                }
            )
            html_parts.append(f"<{tag}>{''.join(li_html)}</{tag}>")
            continue

        # 7. Paragraph
        start_line = line_no
        p_lines: list[str] = []
        while i < n and lines[i].strip():
            if _HEADING_RE.match(lines[i]) or _FENCE_RE.match(lines[i]) or _HR_RE.match(lines[i]) or _UL_RE.match(lines[i]) or _OL_RE.match(lines[i]) or _BQ_RE.match(lines[i]):
                if p_lines:
                    break
            p_lines.append(lines[i])
            _scan_inline(lines[i], i + 1)
            i += 1
        raw_p = "\n".join(p_lines)
        safe_p, b_cnt = _render_inline_safe_html(raw_p, block_external_images=block_external_images)
        blocked_xss_count += b_cnt
        blocks.append(
            {
                "type": "paragraph",
                "text": raw_p,
                "renderedText": _strip_inline_markdown(raw_p),
                "lineStart": start_line,
                "lineEnd": i,
                "sectionPath": _cur_path(),
            }
        )
        html_parts.append(f"<p>{safe_p}</p>")

    return {
        "blocks": blocks,
        "headings": [b for b in blocks if b["type"] == "heading"],
        "links": links,
        "images": images,
        "unsafeHtmlHits": unsafe_html_hits,
        "blockedXssCount": blocked_xss_count + len(unsafe_html_hits),
        "safeHtml": "\n".join(html_parts),
        "renderedText": "\n".join(b["renderedText"] for b in blocks if b["renderedText"]),
    }


class MarkdownCompareEnginePlugin(NativeCompareEnginePlugin):
    """Production Markdown comparison engine (Source + AST Structure + Safe Rendered HTML)."""

    def capability(self) -> EngineCapability:
        return EngineCapability(
            engineId=ENGINE_ID,
            engineVersion=ENGINE_VERSION,
            displayName="Markdown 文档专业对比引擎 (源码 / AST 结构 / 安全渲染)",
            formatFamilies=("markdown",),
            resourceProfile=ResourceProfile.LIGHT_INLINE.value,
            supportsAsync=True,
            supportsCancel=True,
            supportsReview=True,
            supportsVisualOverlay=False,
            supportsCoreFieldMatrix=False,
            allowedCompareModes=ALLOWED_COMPARE_MODES,
            allowedDocumentTypes=("auto", "markdown", "spec", "readme"),
            extraCapabilities={
                "supportsSourceDiff": True,
                "supportsAstDiff": True,
                "supportsSafeRenderedHtml": True,
                "xssSanitized": True,
                "externalImagesBlockedByDefault": True,
            },
        )

    def validate_options(self, options: dict[str, Any] | None = None) -> dict[str, Any]:
        opts = dict(options or {})
        mode = str(opts.get("compareMode") or "comprehensive").strip().lower()
        if mode == "standard":
            mode = "comprehensive"
        if mode not in ALLOWED_COMPARE_MODES:
            raise EngineRouteError(
                "invalid_compare_mode",
                f"Markdown 引擎不支持的比对模式：{mode}（允许：{', '.join(ALLOWED_COMPARE_MODES)}）",
                status_code=400,
            )
        return {
            "compareMode": mode,
            "ignoreFormattingOnly": bool(opts.get("ignoreFormattingOnly", False)),
            "blockExternalImages": bool(opts.get("blockExternalImages", True)),
        }

    def execute_native(
        self,
        *,
        baseline_name: str,
        target_name: str,
        baseline_bytes: bytes,
        target_bytes: bytes,
        options: dict[str, Any] | None = None,
        task_id: str | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> ComparisonResult:
        t0 = time.perf_counter()
        check_cancelled(cancel_check, stage="init")
        opts = self.validate_options(options)
        mode = opts["compareMode"]

        dec_a = decode_text_bytes(baseline_bytes)
        dec_b = decode_text_bytes(target_bytes)
        check_cancelled(cancel_check, stage="decode")

        source_diff = compute_line_diff(dec_a.text, dec_b.text, detect_moves=True)
        check_cancelled(cancel_check, stage="source_diff")
        ast_a = parse_markdown_ast(dec_a.text, block_external_images=opts["blockExternalImages"])
        ast_b = parse_markdown_ast(dec_b.text, block_external_images=opts["blockExternalImages"])
        check_cancelled(cancel_check, stage="ast_parse")

        differences: list[UnifiedDifference] = []
        structural_nodes: list[dict[str, Any]] = []
        uninspected: list[dict[str, Any]] = []
        limitations: list[str] = list(dec_a.warnings) + list(dec_b.warnings)
        seq = 0

        if dec_a.hadDecodeErrors:
            uninspected.append({"side": "baseline", "reason": "encoding_decode_lossy", "detail": "基准 Markdown 存在解码替换字符"})
        if dec_b.hadDecodeErrors:
            uninspected.append({"side": "target", "reason": "encoding_decode_lossy", "detail": "目标 Markdown 存在解码替换字符"})

        def _add_diff(
            *,
            category: str,
            change_type: str,
            severity: str,
            title: str,
            description: str,
            old_val: str,
            new_val: str,
            node_type: str,
            path: str,
            line_start: int | None,
            line_end: int | None,
            side: str = "both",
            detector: str = "markdown_ast_diff",
            noise_tier: str | None = None,
            extra: dict[str, Any] | None = None,
        ) -> None:
            nonlocal seq
            seq += 1
            did = make_diff_id("md", seq, f"{node_type}:{line_start}:{change_type}")
            differences.append(
                UnifiedDifference(
                    diffId=did,
                    category=category,
                    changeType=change_type,
                    severity=severity,
                    title=title,
                    description=description,
                    baselineValue=old_val[:1000],
                    targetValue=new_val[:1000],
                    location=UnifiedLocation(
                        side=side,
                        locationType="markdown_node",
                        path=path,
                        nodeType=node_type,
                        lineStart=line_start,
                        lineEnd=line_end,
                        regionLabel=path,
                    ),
                    provenance=Provenance(engineId=ENGINE_ID, engineVersion=ENGINE_VERSION, detector=detector, channel="markdown"),
                    confidence=deterministic_confidence(),
                    noiseTier=noise_tier,
                    evidences=[
                        UnifiedEvidence(
                            evidenceId=f"ev-{did}",
                            evidenceType="text_snippet",
                            detector=detector,
                            summary=description,
                            baselineSnippet=old_val[:500] or None,
                            targetSnippet=new_val[:500] or None,
                            metadata={"nodeType": node_type, "sectionPath": path, **(extra or {})},
                        )
                    ],
                    extension={"nodeType": node_type, "sectionPath": path, **(extra or {})},
                )
            )

        # Report neutralized XSS/raw script tags transparently
        for side_key, side_label, hits in (("baseline", "基准", ast_a["unsafeHtmlHits"]), ("target", "目标", ast_b["unsafeHtmlHits"])):
            for hit in hits:
                _add_diff(
                    category="security",
                    change_type="sanitized",
                    severity="info",
                    title=f"{side_label} Markdown 含受限 HTML 标签 `<{hit['tag']}>`（渲染已转义净化）",
                    description=f"第 {hit['line']} 行检测到潜在活跃标签 `{hit['snippet']}`，安全渲染预览已完全转义且不执行脚本",
                    old_val=hit["snippet"] if side_key == "baseline" else "",
                    new_val=hit["snippet"] if side_key == "target" else "",
                    node_type="raw_html",
                    path=f"第 {hit['line']} 行",
                    line_start=hit["line"],
                    line_end=hit["line"],
                    side=side_key,
                    detector="markdown_xss_sanitizer",
                    noise_tier="ignorable",
                )

        # Structural AST block alignment (preserving heading level & code block language + O(N) prefix/suffix trim)
        blocks_a = ast_a["blocks"]
        blocks_b = ast_b["blocks"]

        def _block_key(b: dict[str, Any]) -> str:
            if b["type"] == "heading":
                return f"heading:{b.get('level', 1)}:{b['renderedText']}"
            if b["type"] == "code_block":
                return f"code_block:{b.get('language', '')}:{b['renderedText']}"
            return f"{b['type']}:{b['renderedText']}"

        keys_a = [_block_key(b) for b in blocks_a]
        keys_b = [_block_key(b) for b in blocks_b]

        na, nb = len(keys_a), len(keys_b)
        pref = 0
        min_n = min(na, nb)
        while pref < min_n and keys_a[pref] == keys_b[pref]:
            pref += 1
        suff = 0
        rem = min_n - pref
        while suff < rem and keys_a[na - 1 - suff] == keys_b[nb - 1 - suff]:
            suff += 1

        ast_opcodes: list[tuple[str, int, int, int, int]] = []
        if pref > 0:
            ast_opcodes.append(("equal", 0, pref, 0, pref))
        if pref < na - suff or pref < nb - suff:
            sm_ast = difflib.SequenceMatcher(a=keys_a[pref : na - suff], b=keys_b[pref : nb - suff], autojunk=False)
            for tag, i1, i2, j1, j2 in sm_ast.get_opcodes():
                ast_opcodes.append((tag, i1 + pref, i2 + pref, j1 + pref, j2 + pref))
        if suff > 0:
            ast_opcodes.append(("equal", na - suff, na, nb - suff, nb))

        removed_blocks: list[dict[str, Any]] = []
        added_blocks: list[dict[str, Any]] = []

        for tag, i1, i2, j1, j2 in ast_opcodes:
            if tag == "equal":
                for ba, bb in zip(blocks_a[i1:i2], blocks_b[j1:j2]):
                    source_only_change = ba["text"] != bb["text"]
                    structural_nodes.append(
                        {
                            "status": "source_only_changed" if source_only_change else "equal",
                            "nodeType": ba["type"],
                            "sectionPath": bb["sectionPath"],
                            "baselineLine": ba["lineStart"],
                            "targetLine": bb["lineStart"],
                            "baselineText": ba["renderedText"][:200],
                            "targetText": bb["renderedText"][:200],
                        }
                    )
                    if source_only_change and mode in {"comprehensive", "source_only"}:
                        _add_diff(
                            category="source_formatting",
                            change_type="formatting_only",
                            severity="info" if opts["ignoreFormattingOnly"] else "low",
                            title=f"仅源码语法变更（渲染结果一致）：{ba['sectionPath']}",
                            description=f"块类型 `{ba['type']}` 的 Markdown 源码写法有变化，但结构与渲染文本完全一致",
                            old_val=ba["text"],
                            new_val=bb["text"],
                            node_type=ba["type"],
                            path=ba["sectionPath"],
                            line_start=ba["lineStart"],
                            line_end=ba["lineEnd"],
                            detector="markdown_source_vs_render",
                            noise_tier="ignorable" if opts["ignoreFormattingOnly"] else None,
                            extra={"layer": "source_only"},
                        )
            elif tag == "delete":
                removed_blocks.extend(blocks_a[i1:i2])
            elif tag == "insert":
                added_blocks.extend(blocks_b[j1:j2])
            elif tag == "replace":
                a_sl = blocks_a[i1:i2]
                b_sl = blocks_b[j1:j2]
                paired = min(len(a_sl), len(b_sl))
                for k in range(paired):
                    ba = a_sl[k]
                    bb = b_sl[k]
                    structural_nodes.append(
                        {
                            "status": "modified",
                            "nodeType": bb["type"],
                            "sectionPath": bb["sectionPath"],
                            "baselineLine": ba["lineStart"],
                            "targetLine": bb["lineStart"],
                            "baselineText": ba["renderedText"][:200],
                            "targetText": bb["renderedText"][:200],
                        }
                    )
                    cat = "table" if bb["type"] == "table" else ("code_block" if bb["type"] == "code_block" else ("heading" if bb["type"] == "heading" else "structure"))
                    sev = "high" if bb["type"] in {"heading", "table"} else "medium"
                    _add_diff(
                        category=cat,
                        change_type="modified",
                        severity=sev,
                        title=f"Markdown {bb['type']} 变更：{bb['sectionPath']}",
                        description=f"基准 L{ba['lineStart']}–L{ba['lineEnd']} 与目标 L{bb['lineStart']}–L{bb['lineEnd']} 内容不一致",
                        old_val=ba["renderedText"],
                        new_val=bb["renderedText"],
                        node_type=bb["type"],
                        path=bb["sectionPath"],
                        line_start=bb["lineStart"],
                        line_end=bb["lineEnd"],
                        extra={"layer": "structural_and_rendered", "baselineLineStart": ba["lineStart"]},
                    )
                removed_blocks.extend(a_sl[paired:])
                added_blocks.extend(b_sl[paired:])

        # Detect moved blocks among removed & added
        added_by_sig: dict[str, list[dict[str, Any]]] = {}
        for bb in added_blocks:
            sig = f"{bb['type']}:{bb['renderedText'].strip()}"
            added_by_sig.setdefault(sig, []).append(bb)

        moved_added_ids: set[int] = set()
        for ba in removed_blocks:
            sig = f"{ba['type']}:{ba['renderedText'].strip()}"
            cands = added_by_sig.get(sig)
            if cands and len(ba["renderedText"].strip()) >= 4:
                bb = cands.pop(0)
                moved_added_ids.add(id(bb))
                structural_nodes.append(
                    {
                        "status": "moved",
                        "nodeType": ba["type"],
                        "sectionPath": f"{ba['sectionPath']} -> {bb['sectionPath']}",
                        "baselineLine": ba["lineStart"],
                        "targetLine": bb["lineStart"],
                        "baselineText": ba["renderedText"][:200],
                        "targetText": bb["renderedText"][:200],
                    }
                )
                _add_diff(
                    category="move",
                    change_type="moved",
                    severity="low",
                    title=f"内容块移动（{ba['type']}）：L{ba['lineStart']} -> L{bb['lineStart']}",
                    description=f"从章节 `{ba['sectionPath']}` 移动至 `{bb['sectionPath']}`",
                    old_val=ba["renderedText"],
                    new_val=bb["renderedText"],
                    node_type=ba["type"],
                    path=bb["sectionPath"],
                    line_start=bb["lineStart"],
                    line_end=bb["lineEnd"],
                    detector="markdown_move_detector",
                    extra={"layer": "structural", "fromLine": ba["lineStart"], "toLine": bb["lineStart"]},
                )
            else:
                structural_nodes.append(
                    {
                        "status": "removed",
                        "nodeType": ba["type"],
                        "sectionPath": ba["sectionPath"],
                        "baselineLine": ba["lineStart"],
                        "targetLine": None,
                        "baselineText": ba["renderedText"][:200],
                        "targetText": "",
                    }
                )
                _add_diff(
                    category="heading" if ba["type"] == "heading" else ("table" if ba["type"] == "table" else "structure"),
                    change_type="removed",
                    severity="high" if ba["type"] in {"heading", "table"} else "medium",
                    title=f"删除 {ba['type']}：{ba['sectionPath']}",
                    description=f"基准第 {ba['lineStart']}–{ba['lineEnd']} 行块在目标文档中被移除",
                    old_val=ba["renderedText"],
                    new_val="",
                    node_type=ba["type"],
                    path=ba["sectionPath"],
                    line_start=ba["lineStart"],
                    line_end=ba["lineEnd"],
                    side="baseline",
                    extra={"layer": "structural_and_rendered"},
                )

        for bb in added_blocks:
            if id(bb) in moved_added_ids:
                continue
            structural_nodes.append(
                {
                    "status": "added",
                    "nodeType": bb["type"],
                    "sectionPath": bb["sectionPath"],
                    "baselineLine": None,
                    "targetLine": bb["lineStart"],
                    "baselineText": "",
                    "targetText": bb["renderedText"][:200],
                }
            )
            _add_diff(
                category="heading" if bb["type"] == "heading" else ("table" if bb["type"] == "table" else "structure"),
                change_type="added",
                severity="high" if bb["type"] in {"heading", "table"} else "medium",
                title=f"新增 {bb['type']}：{bb['sectionPath']}",
                description=f"目标第 {bb['lineStart']}–{bb['lineEnd']} 行新增块节点",
                old_val="",
                new_val=bb["renderedText"],
                node_type=bb["type"],
                path=bb["sectionPath"],
                line_start=bb["lineStart"],
                line_end=bb["lineEnd"],
                side="target",
                extra={"layer": "structural_and_rendered"},
            )

        # Link URL / Image src drift detection (even when visible text looks unchanged)
        links_a = [(l["text"], l["href"]) for l in ast_a["links"]]
        links_b = [(l["text"], l["href"]) for l in ast_b["links"]]
        if links_a != links_b:
            set_lb = set(links_b)
            set_la = set(links_a)
            only_a = [l for l in ast_a["links"] if (l["text"], l["href"]) not in set_lb]
            only_b = [l for l in ast_b["links"] if (l["text"], l["href"]) not in set_la]
            if only_a or only_b:
                first_line = (only_b[0]["line"] if only_b else only_a[0]["line"])
                last_line = max([l["line"] for l in (only_b or only_a)])
                _add_diff(
                    category="link",
                    change_type="modified",
                    severity="medium",
                    title="超链接目标变化",
                    description=f"链接集合发生变更（移除 {len(only_a)} 处，新增 {len(only_b)} 处）",
                    old_val="\n".join(f"[{l['text']}]({l['href']})" for l in only_a[:10]),
                    new_val="\n".join(f"[{l['text']}]({l['href']})" for l in only_b[:10]),
                    node_type="link",
                    path=(only_b[0]["section"] if only_b else only_a[0]["section"]),
                    line_start=first_line,
                    line_end=last_line,
                    detector="markdown_link_diff",
                    extra={"layer": "structural"},
                )

        imgs_a = [(im["alt"], im["src"]) for im in ast_a["images"]]
        imgs_b = [(im["alt"], im["src"]) for im in ast_b["images"]]
        if imgs_a != imgs_b:
            set_ib = set(imgs_b)
            set_ia = set(imgs_a)
            only_ia = [im for im in ast_a["images"] if (im["alt"], im["src"]) not in set_ib]
            only_ib = [im for im in ast_b["images"] if (im["alt"], im["src"]) not in set_ia]
            first_img_line = (only_ib[0]["line"] if only_ib else (only_ia[0]["line"] if only_ia else 1))
            last_img_line = max([im["line"] for im in (only_ib or only_ia)] or [first_img_line])
            _add_diff(
                category="image_ref",
                change_type="modified",
                severity="medium",
                title="图片引用变更",
                description=f"Markdown 图片引用由 {len(imgs_a)} 处变为 {len(imgs_b)} 处",
                old_val="\n".join(f"![{a}]({s})" for a, s in imgs_a[:10]),
                new_val="\n".join(f"![{a}]({s})" for a, s in imgs_b[:10]),
                node_type="image",
                path=(only_ib[0]["section"] if only_ib else (only_ia[0]["section"] if only_ia else "文档图片引用")),
                line_start=first_img_line,
                line_end=last_img_line,
                detector="markdown_image_diff",
                extra={"layer": "structural"},
            )

        rendered_identical = ast_a["renderedText"] == ast_b["renderedText"]
        source_identical = dec_a.text == dec_b.text

        is_complete = not uninspected
        coverage = UnifiedCoverageLedger(
            completeness="complete" if is_complete else "partial",
            isComplete=is_complete,
            inspectedUnits=max(len(blocks_a), len(blocks_b)),
            totalUnits=max(len(blocks_a), len(blocks_b)),
            uninspectedRegions=uninspected,
            channels={"sourceDiff": "complete", "astStructuralDiff": "complete", "safeHtmlRender": "complete"},
            limitations=limitations,
        )

        elapsed_ms = int((time.perf_counter() - t0) * 1000)

        return build_unified_result(
            task_id=task_id,
            format_family="markdown",
            engine_id=ENGINE_ID,
            engine_version=ENGINE_VERSION,
            baseline_artifact=build_artifact_meta(baseline_name, baseline_bytes, mime="text/markdown", extra={"encoding": dec_a.encoding, "blockCount": len(blocks_a)}),
            target_artifact=build_artifact_meta(target_name, target_bytes, mime="text/markdown", extra={"encoding": dec_b.encoding, "blockCount": len(blocks_b)}),
            differences=differences,
            coverage=coverage,
            extension_payload={
                "compareMode": mode,
                "options": opts,
                "sourceIdentical": source_identical,
                "renderedIdentical": rendered_identical,
                "sourceStats": source_diff["stats"],
                "sourceAlignedRows": source_diff["alignedRows"][:3000],
                "structuralNodes": structural_nodes[:1000],
                "headings": {"baseline": ast_a["headings"], "target": ast_b["headings"]},
                "safeHtml": {"baseline": ast_a["safeHtml"], "target": ast_b["safeHtml"]},
                "sanitization": {
                    "baselineBlockedXss": ast_a["blockedXssCount"],
                    "targetBlockedXss": ast_b["blockedXssCount"],
                    "externalImagesBlocked": opts["blockExternalImages"],
                },
            },
            detector_name="markdown_ast_diff",
            channel="markdown",
            extra_summary={
                "sourceIdentical": source_identical,
                "renderedIdentical": rendered_identical,
                "baselineBlocks": len(blocks_a),
                "targetBlocks": len(blocks_b),
            },
            elapsed_ms=elapsed_ms,
        )

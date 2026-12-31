from __future__ import annotations

import hashlib
import re
import statistics
from typing import Any

import cv2
import pymupdf

from app.services.pdf_compare.feature_flags import resolve_feature_flags
from app.services.pdf_compare.graphics import (
    _dhash_hex,
    enrich_document_graphics,
    extract_drawings,
    extract_images,
    get_page_image_rects_fast,
)
from app.services.pdf_compare.layout import order_blocks_reading
from app.services.pdf_compare.normalize import (
    BUSINESS_KV_LABEL_RE,
    PAGE_FOOTER_RE,
    font_key,
    is_margin_sidebar_text,
    normalize_text,
    normalize_text_with_pua,
    strip_invisible_nonchars,
    summarize_pua_mappings,
)
from app.services.pdf_compare.session import (
    DocumentSession,
    PdfReadError,
    open_document,
    sha256_hex,
    transform_bbox,
)
from app.services.pdf_compare.tables import (
    collect_page_tables,
    collect_page_tables_with_continuations,
    supplement_pdfplumber,
)

_WS_RE = re.compile(r"\s+")
_READABLE_CHAR = re.compile(
    r"[\u4e00-\u9fff0-9A-Za-z，。、；：！？（）()【】《》“”‘’·—\-%/@#.,:;+¥￥]"
)
_MEANINGFUL_CHAR = re.compile(r"[\u4e00-\u9fff0-9A-Za-z]")


def _is_garbled_native_text(raw_text: str, compact_len: int, readable_ratio: float) -> bool:
    """识别 ToUnicode/CMap 损坏导致的符号乱码或全占位点号（'····'）文本。"""
    cleaned = strip_invisible_nonchars(raw_text or "")
    compact = _WS_RE.sub("", cleaned)
    eff_len = len(compact)
    if eff_len == 0:
        return False
    eff_ratio = readable_character_ratio(cleaned) if cleaned != (raw_text or "") else readable_ratio
    if eff_len >= 20 and eff_ratio < 0.65:
        return True
    if eff_len >= 12:
        meaningful_ratio = len(_MEANINGFUL_CHAR.findall(compact)) / float(max(1, eff_len))
        if meaningful_ratio < 0.15:
            return True
    return False

# 关闭 get_text("dict") 内置图像解码，避免每页重复解码全分辨率大图字节后再被丢弃
_TEXT_DICT_FLAGS = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES

_ANCHOR_PATTERNS = (
    re.compile(r"第[一二三四五六七八九十百零0-9]+[条章节部分款]"),
    re.compile(r"附表[一二三四五六七八九十0-9]*"),
    re.compile(r"\b(?:Article|Clause|Section)\s+\d+(?:\.\d+)*\b", re.IGNORECASE),
    re.compile(r"\b\d{8,20}\b"),
    re.compile(r"\b[A-Z]{2,8}[-_]?\d{3,16}\b"),
    re.compile(r"20\d{2}[-/年]\d{1,2}[-/月]\d{1,2}日?"),
    re.compile(r"\b\d{1,3}(?:,\d{3})+\.\d{2}\b"),
    re.compile(r"(?<![.\d])\d+\.\d+(?:\.\d+)+(?![.\d])"),
)
_BIZ_KEYWORD_ANCHOR_RE = re.compile(
    r"(?:现金价值表?|保障利益表?|保险责任|责任免除|保单年度|生存年金|投保提示|批单|特别约定|受益人|等待期)"
)


def readable_character_ratio(value: str) -> float:
    compact = _WS_RE.sub("", strip_invisible_nonchars(value or ""))
    if not compact:
        return 1.0
    good = len(_READABLE_CHAR.findall(compact))
    return good / len(compact)


def _union_bbox(rects: list[tuple[float, float, float, float]]) -> list[float] | None:
    if not rects:
        return None
    x0 = min(r[0] for r in rects)
    y0 = min(r[1] for r in rects)
    x1 = max(r[2] for r in rects)
    y1 = max(r[3] for r in rects)
    return [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)]


def _span_payload(span: dict[str, Any], rot_mat: Any = None) -> dict[str, Any]:
    bbox = span.get("bbox") or (0, 0, 0, 0)
    text = strip_invisible_nonchars(str(span.get("text") or ""))
    return {
        "text": text,
        "bbox": transform_bbox(bbox, rot_mat),
        "font": str(span.get("font") or ""),
        "size": round(float(span.get("size") or 0), 2),
        "color": int(span.get("color") or 0),
        "flags": int(span.get("flags") or 0),
    }


def _collapse_pseudo_bold_spans(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop a second identical stroke offset by <=2.5pt and mark the survivor bold."""
    for blk in blocks:
        spans = list(blk.get("spans") or [])
        if len(spans) < 2:
            continue
        kept: list[dict[str, Any]] = []
        for span in spans:
            text = str(span.get("text") or "")
            bbox = span.get("bbox") or [0.0, 0.0, 0.0, 0.0]
            absorbed = False
            for prev in kept:
                prev_text = str(prev.get("text") or "")
                prev_box = prev.get("bbox") or [0.0, 0.0, 0.0, 0.0]
                if (
                    text.strip()
                    and text.strip() == prev_text.strip()
                    and abs(float(bbox[0]) - float(prev_box[0])) <= 2.5
                    and abs(float(bbox[1]) - float(prev_box[1])) <= 2.5
                ):
                    prev["flags"] = int(prev.get("flags") or 0) | 16
                    prev["bold"] = True
                    absorbed = True
                    break
            if not absorbed:
                kept.append(span)
        if len(kept) != len(spans):
            blk["spans"] = kept
            blk["text"] = "".join(str(span.get("text") or "") for span in kept)
            blk["norm"] = normalize_text(blk["text"])
            blk["bbox"] = _union_bbox([tuple(span["bbox"]) for span in kept if span.get("bbox")]) or blk.get("bbox")
    merged: list[dict[str, Any]] = []
    for blk in blocks:
        text = str(blk.get("text") or "")
        bbox = blk.get("bbox") or [0.0, 0.0, 0.0, 0.0]
        if merged:
            prev = merged[-1]
            prev_box = prev.get("bbox") or [0.0, 0.0, 0.0, 0.0]
            if (
                text.strip()
                and normalize_text(text) == normalize_text(str(prev.get("text") or ""))
                and abs(float(bbox[0]) - float(prev_box[0])) <= 2.5
                and abs(float(bbox[1]) - float(prev_box[1])) <= 2.5
            ):
                spans = prev.get("spans") or []
                if spans:
                    spans[0]["flags"] = int(spans[0].get("flags") or 0) | 16
                continue
        merged.append(blk)
    return merged


def _clauses_from_block(block_text: str, spans: list[dict[str, Any]], block_bbox: list[float]) -> list[dict[str, Any]]:
    """按句读切分，并把字符区间映回 span，保留原始文字、坐标与 PUA 归一化证据。"""
    pieces: list[tuple[int, int, dict[str, Any]]] = []
    cursor = 0
    for span in spans:
        raw = span["text"]
        pieces.append((cursor, cursor + len(raw), span))
        cursor += len(raw)
    if cursor == 0:
        return []

    clauses: list[dict[str, Any]] = []
    start = 0
    for index, char in enumerate(block_text):
        if char in "。！？；;\n" or index == len(block_text) - 1:
            end = index + 1
            raw = block_text[start:end]
            clause_start = start
            start = end
            used = [span for s0, s1, span in pieces if s1 > clause_start and s0 < end]
            non_ws = [span for span in used if span["text"].strip()] or used
            fonts = [span["font"] for span in non_ws if span["font"]]
            norm_val, pua_mappings = normalize_text_with_pua(raw, fonts=fonts)
            if not norm_val:
                continue
            bbox = _union_bbox([tuple(span["bbox"]) for span in used]) or block_bbox
            sizes = [float(span["size"]) for span in non_ws if span["size"]]
            font_keys = sorted({font_key(f) or f.lower() for f in fonts if font_key(f) or f})
            colors = sorted({f"#{int(span.get('color') or 0) & 0xFFFFFF:06x}" for span in non_ws})
            has_bold = any(
                bool(int(span.get("flags") or 0) & 16) or "bold" in str(span.get("font") or "").lower()
                for span in non_ws
            )
            has_italic = any(
                bool(int(span.get("flags") or 0) & 2)
                or any(tok in str(span.get("font") or "").lower() for tok in ("italic", "oblique"))
                for span in non_ws
            )
            entry: dict[str, Any] = {
                "text": raw,
                "norm": norm_val,
                "bbox": bbox,
                "font": fonts[0] if fonts else "",
                "size": sizes[0] if sizes else 0,
                "fontKeys": font_keys,
                "sizeMin": min(sizes) if sizes else 0,
                "sizeMax": max(sizes) if sizes else 0,
                "colors": colors,
                "bold": has_bold,
                "italic": has_italic,
            }
            if pua_mappings:
                entry["puaMappings"] = pua_mappings
            clauses.append(entry)
    return clauses


def _box_covered_by_blocks(image_bbox: list[float], blocks: list[dict[str, Any]]) -> bool:
    cx = (image_bbox[0] + image_bbox[2]) / 2.0
    cy = (image_bbox[1] + image_bbox[3]) / 2.0
    for block in blocks:
        b = block.get("bbox")
        if not b:
            continue
        if b[0] - 4 <= cx <= b[2] + 4 and b[1] - 4 <= cy <= b[3] + 4:
            return True
    return False


def _uncovered_image_stats(
    images: list[dict[str, Any]],
    blocks: list[dict[str, Any]],
    page_width: float,
    page_height: float,
    *,
    repeated_bg_xrefs: set[int] | None = None,
    char_count: int = 0,
) -> tuple[float, float, list[list[float]]]:
    """识别真正未被原生文本覆盖的内容图像，过滤跨页重复模板底图/衬纸，减少冗余整页 OCR。"""
    page_area = max(1.0, page_width * page_height)
    bg_xrefs = repeated_bg_xrefs or set()
    block_centers: list[tuple[float, float]] = []
    for block in blocks:
        b = block.get("bbox")
        if b and len(b) >= 4:
            block_centers.append(((float(b[0]) + float(b[2])) / 2.0, (float(b[1]) + float(b[3])) / 2.0))

    uncovered_area = 0.0
    largest_single = 0.0
    uncovered_boxes: list[list[float]] = []
    for item in images:
        bbox = item.get("bbox")
        if not bbox or len(bbox) < 4:
            continue
        # Soft masks are compositing helpers, never OCR content sources.
        if item.get("maskOnly"):
            continue
        xref = int(item.get("xref") or 0)
        w = max(0.0, float(bbox[2]) - float(bbox[0]))
        h = max(0.0, float(bbox[3]) - float(bbox[1]))
        if w < 12.0 or h < 12.0:
            continue
        area = w * h
        if xref and xref in bg_xrefs:
            # Repeated xrefs are usually letterhead/watermark on text-rich pages.
            # Near-full-page repeated bitmaps on low-text pages are scanned content and must
            # remain OCR candidates (SHA-256 cache will collapse duplicates later).
            if area < 0.70 * page_area or char_count >= 40:
                continue
        if _box_covered_by_blocks(bbox, blocks):
            continue
        covered_ys = [
            cy
            for cx, cy in block_centers
            if float(bbox[0]) - 4.0 <= cx <= float(bbox[2]) + 4.0
            and float(bbox[1]) - 4.0 <= cy <= float(bbox[3]) + 4.0
        ]
        # 整页或近整页底图上已提取到多段原生文字（且纵向跨度覆盖底图），视为带底纹矢量/衬纸页而非缺字扫描页
        if area >= 0.70 * page_area and char_count >= 40 and len(covered_ys) >= 2:
            continue
        if len(covered_ys) >= 2 and (max(covered_ys) - min(covered_ys)) >= 0.30 * h:
            continue

        uncovered_area += area
        uncovered_boxes.append([round(float(bbox[0]), 2), round(float(bbox[1]), 2), round(float(bbox[2]), 2), round(float(bbox[3]), 2)])
        if w >= 100.0 and h >= 80.0 and area > largest_single:
            largest_single = area
    return min(1.0, uncovered_area / page_area), min(1.0, largest_single / page_area), uncovered_boxes


def _uncovered_image_ratio(
    images: list[dict[str, Any]],
    blocks: list[dict[str, Any]],
    page_width: float,
    page_height: float,
) -> float:
    return _uncovered_image_stats(images, blocks, page_width, page_height)[0]


def _normalize_cjk_label_spacing(line: str) -> str:
    """Collapse spaced single-character CJK labels and grid-box digit/mask rows while preserving column gaps."""
    s = re.sub(
        r"(?<![0-9A-Za-z*])(?:[0-9Xx*][ \t]+){5,}[0-9Xx*](?![0-9A-Za-z*])",
        lambda m: re.sub(r"\s+", "", m.group(0)),
        line,
    )
    s = re.sub(
        r"(?<![\u4e00-\u9fa5])[\u4e00-\u9fa5](?:[ \t]+[\u4e00-\u9fa5](?![\u4e00-\u9fa5]))+",
        lambda m: re.sub(r"\s+", "", m.group(0)),
        s,
    )
    return re.sub(r"([\u4e00-\u9fa5])\s+([：:])", r"\1\2", s)


def _build_line_text(blocks: list[dict[str, Any]]) -> str:
    """Construct horizontal reading lines ordered top-to-bottom, left-to-right for field extraction."""
    spans: list[tuple[float, float, str]] = []
    for block in blocks:
        for span in block.get("spans") or []:
            txt = str(span.get("text") or "").strip()
            bbox = span.get("bbox")
            if txt and bbox:
                spans.append((float(bbox[0]), float(bbox[1]), txt))
    if not spans:
        return "\n".join(_normalize_cjk_label_spacing(str(b.get("text") or "")) for b in blocks)
    spans.sort(key=lambda item: (item[1], item[0]))
    lines: list[list[tuple[float, float, str]]] = []
    for x, y, txt in spans:
        if lines and abs(lines[-1][0][1] - y) <= 4.5:
            lines[-1].append((x, y, txt))
        else:
            lines.append([(x, y, txt)])
    out_lines: list[str] = []
    for grp in lines:
        grp.sort(key=lambda item: item[0])
        out_lines.append(_normalize_cjk_label_spacing(" ".join(item[2] for item in grp)))
    return "\n".join(out_lines)


def _extract_ngrams(norm_text: str, n: int = 3, max_count: int = 256) -> list[str]:
    """为全局序列粗匹配生成确定性、覆盖全文的 3-gram 采样列表。"""
    s = norm_text or ""
    if not s:
        return []
    if len(s) < n:
        return [s]
    total = len(s) - n + 1
    step = 1 if total <= max_count else max(1, total // max_count)
    seen: list[str] = []
    seen_set: set[str] = set()
    for idx in range(0, total, step):
        gram = s[idx : idx + n]
        if gram not in seen_set:
            seen_set.add(gram)
            seen.append(gram)
            if len(seen) >= max_count:
                break
    return seen


def _extract_page_anchors(page_data: dict[str, Any]) -> list[str]:
    """提取独立页面锚点（条款号/附表名/长编号/日期/千分位金额/表头签名）。"""
    text = f"{page_data.get('lineText') or ''}\n{page_data.get('rawText') or ''}"
    anchors: list[str] = []
    seen: set[str] = set()

    def _add(tok: str) -> None:
        norm = normalize_text(tok)
        if len(norm) >= 2 and norm not in seen:
            seen.add(norm)
            anchors.append(norm)

    for pat in _ANCHOR_PATTERNS:
        for match in pat.findall(text):
            _add(match)
            if len(anchors) >= 48:
                return anchors
    for kw in _BIZ_KEYWORD_ANCHOR_RE.findall(text):
        _add(kw)
        if len(anchors) >= 48:
            return anchors
    for tbl in page_data.get("tables") or []:
        header = "".join(str(c or "") for c in (tbl.get("header") or []))
        if header:
            _add(f"hdr:{header[:48]}")
            if len(anchors) >= 48:
                return anchors
    return anchors


def build_page_features(page_data: dict[str, Any]) -> dict[str, Any]:
    """构建互不耦合的多维页面特征，供 P0-1 全局序列对齐与不确定性验证使用。"""
    norm_text = str(page_data.get("normText") or "")
    tables = list(page_data.get("tables") or [])
    table_skeleton = [
        {
            "cols": len(tbl.get("header") or []),
            "rows": len(tbl.get("rows") or []),
            "keyColumn": tbl.get("keyColumn"),
            "headerSig": normalize_text("".join(str(c or "") for c in (tbl.get("header") or [])))[:64],
        }
        for tbl in tables
    ]
    w = float(page_data.get("width") or 0.0)
    h = float(page_data.get("height") or 0.0)
    char_count = int(page_data.get("charCount") or 0)
    img_count = int(page_data.get("imageCount") or 0)
    drw_count = int(page_data.get("drawingCount") or 0)
    is_blank = bool(
        not page_data.get("textExtractable")
        and not page_data.get("garbledNativeText")
        and img_count == 0
        and drw_count == 0
    )
    repeated_bg = {int(x) for x in (page_data.get("repeatedBgXrefs") or [])}
    page_area = max(1.0, w * h)
    body_digests: list[str] = []
    bg_digests: list[str] = []
    dominant_body_ratio = 0.0
    has_imagemask = False
    for img in page_data.get("images") or []:
        bbox = img.get("bbox")
        area_ratio = 0.0
        if bbox and len(bbox) >= 4:
            area_ratio = (
                max(0.0, float(bbox[2]) - float(bbox[0]))
                * max(0.0, float(bbox[3]) - float(bbox[1]))
            ) / page_area
        xref = int(img.get("xref") or 0)
        dig = str(img.get("rawStreamSha256") or img.get("sha256") or "")
        if xref and xref in repeated_bg:
            if dig:
                bg_digests.append(dig)
            continue
        if bool(img.get("maskOnly")) or bool(img.get("isImageMask")):
            has_imagemask = True
        if area_ratio >= 0.015:
            if area_ratio > dominant_body_ratio:
                dominant_body_ratio = area_ratio
            if dig:
                body_digests.append(dig)
    chrome_only_text = bool(char_count > 0 and char_count < 48 and dominant_body_ratio >= 0.45)

    return {
        "text": {
            "charCount": char_count,
            "headText": norm_text[:120],
            "ngrams": _extract_ngrams(norm_text),
        },
        "anchors": _extract_page_anchors(page_data),
        "tableSkeleton": table_skeleton,
        "geometry": {
            "width": round(w, 2),
            "height": round(h, 2),
            "aspectRatio": round(w / h, 4) if h > 0 else 0.0,
            "rotation": int(page_data.get("rotation") or 0),
            "columnCount": int(page_data.get("columnCount") or 1),
            "imageCount": img_count,
            "drawingCount": drw_count,
            "isBlank": is_blank,
        },
        "visual": {
            "dhash": str(page_data.get("pageVisualHash") or ""),
        },
        "assets": {
            "bodyDigests": sorted(set(body_digests)),
            "bgDigests": sorted(set(bg_digests)),
            "dominantBodyAreaRatio": round(dominant_body_ratio, 4),
            "hasImageMask": has_imagemask,
            "chromeOnlyText": chrome_only_text,
        },
    }


def refresh_page_features(page_data: dict[str, Any]) -> None:
    """在提取或 OCR 补全后刷新 pageFeatures，保证下游匹配器使用最新完整特征。"""
    page_data["pageFeatures"] = build_page_features(page_data)


def _page_visual_hash(
    page_number: int,
    images: list[dict[str, Any]],
    page_width: float,
    page_height: float,
    session: DocumentSession | None,
    *,
    text_extractable: bool = False,
    repeated_bg_xrefs: set[int] | None = None,
) -> str:
    page_area = max(1.0, page_width * page_height)
    bg_set = repeated_bg_xrefs or set()
    if not text_extractable:
        dominant: list[tuple[float, str]] = []
        for img in images:
            xref = int(img.get("xref") or 0)
            if xref and xref in bg_set:
                continue
            bbox = img.get("bbox")
            dhash = img.get("dhash") or ""
            if not bbox or len(bbox) < 4 or not dhash:
                continue
            area = max(0.0, float(bbox[2]) - float(bbox[0])) * max(0.0, float(bbox[3]) - float(bbox[1]))
            if area / page_area >= 0.35:
                dominant.append((area, str(dhash)))
        if dominant:
            dominant.sort(reverse=True)
            return dominant[0][1]
    if session is None:
        return ""
    try:
        return session.render_dhash(page_number, 72)
    except Exception:
        return ""


_NEW_ITEM_OR_HEADING_RE = re.compile(
    r"^(?:[一二三四五六七八九十百]+[、.．]|[(（][一二三四五六七八九十0-9]+[)）]|\d+[、.．]\s*|【|第[一二三四五六七八九十0-9]+[条章节款项]|注\s*[：:\d]|附\s*注|特别提示|重要提示|[➢➣➤•●▪■❑❖□✓☑✗\uf020-\uf0ff])"
)
_KV_FIELD_LINE_RE = re.compile(r"^\s*[\u4e00-\u9fffA-Za-z0-9（()）]{2,14}\s*[：:]\s*\S")
_SENTENCE_END_CHARS = set("。！？；;：:!?")


def _ends_hard_terminator(text: str) -> bool:
    stripped = (text or "").rstrip()
    if not stripped:
        return True
    last = stripped[-1]
    if last in _SENTENCE_END_CHARS:
        return True
    # Treat standalone bracketed headings like 【投保须知】 as hard terminators,
    # while allowing prose wrapping immediately after inline parentheticals like （不含交费期满日）.
    if last == "】" and stripped.lstrip().startswith("【"):
        return True
    if last == ".":
        # Trailing decimal digits like '100.' rarely happen; treat sentence-ending '.' after letters/CJK as hard end.
        return len(stripped) >= 2 and not stripped[-2].isdigit()
    return False


def _starts_new_structure(text: str) -> bool:
    stripped = (text or "").lstrip()
    if not stripped:
        return True
    return bool(
        _NEW_ITEM_OR_HEADING_RE.match(stripped)
        or BUSINESS_KV_LABEL_RE.match(stripped)
        or _KV_FIELD_LINE_RE.match(stripped)
    )


def _spans_compatible(left_span: dict[str, Any] | None, right_span: dict[str, Any] | None) -> bool:
    if not left_span or not right_span:
        return True
    ls = float(left_span.get("size") or 0.0)
    rs = float(right_span.get("size") or 0.0)
    if ls > 0 and rs > 0 and abs(ls - rs) > 1.2:
        return False
    lc = int(left_span.get("color") or 0) & 0xFFFFFF
    rc = int(right_span.get("color") or 0) & 0xFFFFFF
    if lc != rc:
        return False
    return True


def _compute_adaptive_max_gap(positive_gaps: list[float], font_sizes: list[float]) -> float:
    base_size = statistics.median(font_sizes) if font_sizes else 10.5
    if positive_gaps:
        med_gap = statistics.median(positive_gaps)
        return min(2.4 * base_size, max(1.65 * base_size, 1.35 * med_gap))
    return max(6.0, 0.65 * base_size)


def _should_join_wrapped_lines(
    prev_text: str,
    prev_box: list[float],
    prev_first_x0: float,
    prev_span: dict[str, Any] | None,
    next_text: str,
    next_box: list[float],
    next_span: dict[str, Any] | None,
    *,
    content_right: float | None,
    min_wrap_w: float,
    adaptive_max_gap: float,
) -> bool:
    if content_right is None:
        return False
    prev_w = float(prev_box[2]) - float(prev_box[0])
    if prev_w < min_wrap_w:
        return False
    prev_size = float((prev_span or {}).get("size") or 10.5)
    right_tol = max(3.5 * prev_size, 42.0)
    if float(prev_box[2]) < content_right - right_tol:
        return False
    v_gap = float(next_box[1]) - float(prev_box[3])
    if v_gap < -2.0 or v_gap > adaptive_max_gap:
        return False
    if _ends_hard_terminator(prev_text):
        return False
    if _starts_new_structure(next_text):
        return False
    if not _spans_compatible(prev_span, next_span):
        return False
    nx0 = float(next_box[0])
    px0 = float(prev_box[0])
    dx_last = nx0 - px0
    dx_first = nx0 - float(prev_first_x0)
    x_tol_back = -4.0 * prev_size
    x_tol_fwd = 3.5 * prev_size
    if not ((x_tol_back <= dx_last <= x_tol_fwd) or (x_tol_back <= dx_first <= x_tol_fwd)):
        return False
    return True


def _is_inline_script_pair(
    script_txt: str,
    script_box: list[float],
    script_size: float,
    base_txt: str,
    base_box: list[float],
    base_size: float,
) -> bool:
    """Detect whether a smaller, vertically-shifted short span is an inline superscript/subscript of base."""
    st = (script_txt or "").strip()
    bt = (base_txt or "").strip()
    if not st or not bt or len(st) > 16:
        return False
    if base_size < 6.0 or script_size <= 0.0:
        return False
    if script_size > 0.85 * base_size:
        return False
    sy0, sy1 = float(script_box[1]), float(script_box[3])
    by0, by1 = float(base_box[1]), float(base_box[3])
    if sy0 < by0 - 0.70 * base_size or sy1 > by1 + 0.60 * base_size:
        return False
    sx0, sx1 = float(script_box[0]), float(script_box[2])
    bx0, bx1 = float(base_box[0]), float(base_box[2])
    sw = max(1.0, sx1 - sx0)
    # Must sit horizontally adjacent to (typically immediately right of) the base expression,
    # not stacked directly above the center of a wide unrelated line.
    if sx0 < bx0 - 2.0 or sx0 > bx1 + max(14.0, 1.5 * base_size):
        return False
    x_overlap = max(0.0, min(sx1, bx1) - max(sx0, bx0))
    if x_overlap > 0.6 * sw and sx1 < bx1 - 2.0:
        return False
    return True


def _merge_inline_script_lines(
    kept_lines: list[tuple[str, list[float], list[dict[str, Any]]]],
) -> list[tuple[str, list[float], list[dict[str, Any]]]]:
    """Merge standalone superscript/subscript lines (e.g. `(n-1)` above `(1+3.0%)`) into their base line."""
    if len(kept_lines) < 2:
        return kept_lines

    def _max_size(spans: list[dict[str, Any]]) -> float:
        return max((float(s.get("size") or 0.0) for s in spans if s.get("text", "").strip()), default=0.0)

    def _combine(
        a: tuple[str, list[float], list[dict[str, Any]]],
        b: tuple[str, list[float], list[dict[str, Any]]],
    ) -> tuple[str, list[float], list[dict[str, Any]]]:
        merged_spans = sorted(
            list(a[2]) + list(b[2]),
            key=lambda s: (float(s["bbox"][0]), float(s["bbox"][1])),
        )
        merged_txt = "".join(s["text"] for s in merged_spans)
        merged_box = _union_bbox([tuple(s["bbox"]) for s in merged_spans]) or list(a[1])
        return merged_txt, merged_box, merged_spans

    out: list[tuple[str, list[float], list[dict[str, Any]]]] = []
    idx = 0
    while idx < len(kept_lines):
        cur = kept_lines[idx]
        cur_sz = _max_size(cur[2])
        # Case 1: Superscript emitted right BEFORE its base line (lower y0 in PDF top-down coords)
        if idx + 1 < len(kept_lines):
            nxt = kept_lines[idx + 1]
            nxt_sz = _max_size(nxt[2])
            if _is_inline_script_pair(cur[0], cur[1], cur_sz, nxt[0], nxt[1], nxt_sz):
                out.append(_combine(nxt, cur))
                idx += 2
                continue
        # Case 2: Subscript or trailing superscript emitted right AFTER its base line
        if out:
            prev = out[-1]
            prev_sz = _max_size(prev[2])
            if _is_inline_script_pair(cur[0], cur[1], cur_sz, prev[0], prev[1], prev_sz):
                out[-1] = _combine(prev, cur)
                idx += 1
                continue
        out.append(cur)
        idx += 1
    return out


def _block_visual_lines(
    spans: list[dict[str, Any]],
    fallback_bbox: list[float],
    fallback_text: str,
) -> list[dict[str, Any]]:
    valid = [s for s in spans if s.get("text") and s.get("bbox")]
    if not valid:
        return [{"text": fallback_text, "bbox": list(fallback_bbox), "firstSpan": None, "lastSpan": None}]
    lines: list[list[dict[str, Any]]] = []
    for sp in valid:
        sp_text = sp["text"]
        has_nl = "\n" in sp_text
        if not lines:
            lines.append([sp])
        else:
            prev_sp = lines[-1][-1]
            base_box = _union_bbox([tuple(s["bbox"]) for s in lines[-1]]) or list(lines[-1][0]["bbox"])
            base_sz = max((float(s.get("size") or 0.0) for s in lines[-1]), default=10.0)
            sp_sz = float(sp.get("size") or 0.0)
            same_y = abs(float(sp["bbox"][1]) - float(lines[-1][0]["bbox"][1])) <= 3.5
            is_script = _is_inline_script_pair(
                sp_text,
                list(sp["bbox"]),
                sp_sz,
                "".join(s["text"] for s in lines[-1]),
                base_box,
                base_sz,
            )
            if (same_y or is_script) and not prev_sp["text"].endswith("\n"):
                lines[-1].append(sp)
            else:
                lines.append([sp])
        if has_nl and not sp_text.endswith("\n"):
            # Explicit intra-span newline still marks boundary only for subsequent spans
            pass
    out: list[dict[str, Any]] = []
    for grp in lines:
        non_ws = [s for s in grp if s["text"].strip()] or grp
        lbox = _union_bbox([tuple(s["bbox"]) for s in grp]) or list(fallback_bbox)
        ltxt = "".join(s["text"] for s in grp)
        out.append(
            {
                "text": ltxt,
                "bbox": lbox,
                "firstSpan": non_ws[0] if non_ws else None,
                "lastSpan": non_ws[-1] if non_ws else None,
            }
        )
    return out


def _estimate_gap_from_prepared(
    prepared_blocks: list[tuple[list[float], bool, list[tuple[str, list[float], list[dict[str, Any]]]]]],
) -> float | None:
    """Estimate page-level body line vertical spacing from already-parsed block lines (zero re-parse)."""
    lines_meta: list[tuple[list[float], float]] = []
    sizes: list[float] = []
    for _bbox, _has_raw_bbox, kept_lines in prepared_blocks:
        for _ltxt, lbox, lspans in kept_lines:
            non_ws = [s for s in lspans if s["text"].strip()]
            if not non_ws:
                continue
            sz = max((float(s["size"]) for s in non_ws if s["size"]), default=10.5)
            lines_meta.append((lbox, sz))
            sizes.append(sz)
    if len(lines_meta) < 2:
        return None
    gaps: list[float] = []
    for idx in range(1, len(lines_meta)):
        pbox, psz = lines_meta[idx - 1]
        nbox, nsz = lines_meta[idx]
        if abs(psz - nsz) > 1.5:
            continue
        if (pbox[2] - pbox[0]) < 140.0:
            continue
        x_overlap = min(pbox[2], nbox[2]) - max(pbox[0], nbox[0])
        if x_overlap <= 40.0:
            continue
        vg = float(nbox[1]) - float(pbox[3])
        if 1.0 <= vg <= 2.4 * psz:
            gaps.append(vg)
    if not gaps:
        return None
    return _compute_adaptive_max_gap(gaps, sizes)


def _prepare_raw_block_lines(
    raw_lines: list[dict[str, Any]],
    rot_mat: Any,
    fonts: set[str],
    block_bbox: list[float],
) -> list[tuple[str, list[float], list[dict[str, Any]]]]:
    kept_lines: list[tuple[str, list[float], list[dict[str, Any]]]] = []
    for line in raw_lines:
        last_kept: dict[str, Any] | None = None
        line_spans: list[dict[str, Any]] = []
        for span in line.get("spans") or []:
            payload = _span_payload(span, rot_mat=rot_mat)
            if not payload["text"]:
                continue
            # 消除老打印引擎双描边伪粗体产生的重叠重复文字
            if (
                last_kept is not None
                and payload["text"].strip()
                and payload["text"].strip() == last_kept["text"].strip()
                and abs(payload["bbox"][0] - last_kept["bbox"][0]) <= 2.0
                and abs(payload["bbox"][1] - last_kept["bbox"][1]) <= 2.0
            ):
                continue
            line_spans.append(payload)
            last_kept = payload
            if payload["font"]:
                fonts.add(payload["font"])
        if not line_spans:
            continue
        line_txt = "".join(s["text"] for s in line_spans)
        lbox = _union_bbox([tuple(s["bbox"]) for s in line_spans]) or block_bbox
        kept_lines.append((line_txt, lbox, line_spans))
    return kept_lines


def _estimate_page_line_gap(raw_blocks: list[dict[str, Any]], rot_mat: Any) -> float | None:
    """Estimate page-level double/1.5x/single body line vertical spacing before intra-block line joining."""
    lines_meta: list[tuple[list[float], float]] = []
    sizes: list[float] = []
    for raw in raw_blocks:
        if int(raw.get("type") or 0) != 0:
            continue
        for line in raw.get("lines") or []:
            lspans = [_span_payload(s, rot_mat=rot_mat) for s in (line.get("spans") or [])]
            lspans = [s for s in lspans if s["text"].strip()]
            if not lspans:
                continue
            lbox = _union_bbox([tuple(s["bbox"]) for s in lspans])
            if not lbox:
                continue
            sz = max((float(s["size"]) for s in lspans if s["size"]), default=10.5)
            lines_meta.append((lbox, sz))
            sizes.append(sz)
    if len(lines_meta) < 2:
        return None
    gaps: list[float] = []
    for idx in range(1, len(lines_meta)):
        pbox, psz = lines_meta[idx - 1]
        nbox, nsz = lines_meta[idx]
        if abs(psz - nsz) > 1.5:
            continue
        if (pbox[2] - pbox[0]) < 140.0:
            continue
        x_overlap = min(pbox[2], nbox[2]) - max(pbox[0], nbox[0])
        if x_overlap <= 40.0:
            continue
        vg = float(nbox[1]) - float(pbox[3])
        if 1.0 <= vg <= 2.4 * psz:
            gaps.append(vg)
    if not gaps:
        return None
    return _compute_adaptive_max_gap(gaps, sizes)


def _join_block_lines(
    raw_lines: list[dict[str, Any]],
    rot_mat: Any,
    fonts: set[str],
    block_bbox: list[float],
    *,
    adaptive_max_gap: float | None = None,
    prepared_lines: list[tuple[str, list[float], list[dict[str, Any]]]] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    kept_lines = (
        list(prepared_lines)
        if prepared_lines is not None
        else _prepare_raw_block_lines(raw_lines, rot_mat, fonts, block_bbox)
    )

    if not kept_lines:
        return "", []

    kept_lines = _merge_inline_script_lines(kept_lines)

    block_x0 = float(block_bbox[0])
    block_w = max(0.0, float(block_bbox[2]) - block_x0)
    spans_out: list[dict[str, Any]] = []
    text_parts: list[str] = []
    for idx, (ltxt, lbox, lspans) in enumerate(kept_lines):
        if idx > 0:
            prev_txt, prev_box, prev_spans = kept_lines[idx - 1]
            prev_non_ws = [s for s in prev_spans if s["text"].strip()] or prev_spans
            cur_non_ws = [s for s in lspans if s["text"].strip()] or lspans
            line_size = max([float(s.get("size") or 0) for s in prev_non_ws] or [10.0])
            v_gap = float(lbox[1]) - float(prev_box[3])
            max_gap = max(max(6.0, 0.6 * line_size), float(adaptive_max_gap or 0.0))
            is_wrapped_prose = (
                block_w >= 160.0
                and float(prev_box[2]) >= block_x0 + 0.78 * block_w
                and not _ends_hard_terminator(prev_txt)
                and not _starts_new_structure(ltxt)
                and -2.0 <= v_gap <= max_gap
                and _spans_compatible(prev_non_ws[-1] if prev_non_ws else None, cur_non_ws[0] if cur_non_ws else None)
            )
            if not is_wrapped_prose and spans_out:
                spans_out[-1] = {**spans_out[-1], "text": spans_out[-1]["text"] + "\n"}
                text_parts.append("\n")
            elif is_wrapped_prose and spans_out:
                prev_raw = spans_out[-1]["text"]
                if (
                    prev_raw
                    and ltxt
                    and prev_raw[-1].isascii()
                    and prev_raw[-1].isalnum()
                    and ltxt[0].isascii()
                    and ltxt[0].isalnum()
                ):
                    spans_out[-1] = {**spans_out[-1], "text": prev_raw + " "}
                    text_parts.append(" ")
        text_parts.append(ltxt)
        spans_out.extend(lspans)
    return "".join(text_parts), spans_out


def _block_in_regions(bbox: list[float], regions: list[dict[str, Any]]) -> bool:
    if not bbox or len(bbox) < 4 or not regions:
        return False
    bx0, by0, bx1, by1 = [float(v) for v in bbox[:4]]
    cx = (bx0 + bx1) / 2.0
    cy = (by0 + by1) / 2.0
    area = max(1e-6, (bx1 - bx0) * (by1 - by0))
    for reg in regions:
        rb = reg.get("bbox")
        if not rb or len(rb) < 4:
            continue
        rx0, ry0, rx1, ry1 = [float(v) for v in rb[:4]]
        if rx0 - 3.0 <= cx <= rx1 + 3.0 and ry0 - 3.0 <= cy <= ry1 + 3.0:
            return True
        ix0, iy0 = max(bx0, rx0), max(by0, ry0)
        ix1, iy1 = min(bx1, rx1), min(by1, ry1)
        if ix1 > ix0 and iy1 > iy0 and ((ix1 - ix0) * (iy1 - iy0)) / area >= 0.45:
            return True
    return False


def _detect_garbled_font_regions(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Flag spans whose ToUnicode/CMap output collapsed into replacement characters."""
    regions: list[dict[str, Any]] = []
    for block in blocks or []:
        spans = block.get("spans") or []
        if not spans and block.get("text"):
            spans = [block]
        for span in spans:
            text = str(span.get("text") or "")
            if "\ufffd" not in text:
                continue
            regions.append(
                {
                    "font": str(span.get("font") or ""),
                    "text": text,
                    "bbox": span.get("bbox"),
                    "hasReplacementChar": True,
                }
            )
    return regions


def _is_eligible_prose_block(
    block: dict[str, Any],
    *,
    excluded_regions: list[dict[str, Any]],
    page_height: float,
) -> bool:
    bbox = block.get("bbox") or [0.0, 0.0, 0.0, 0.0]
    if _block_in_regions(bbox, excluded_regions):
        return False
    text = str(block.get("text") or "")
    norm = str(block.get("norm") or "")
    if not norm:
        return False
    if PAGE_FOOTER_RE.fullmatch(norm) or is_margin_sidebar_text(norm):
        return False
    if page_height > 0 and (float(bbox[1]) < 0.05 * page_height or float(bbox[3]) > 0.94 * page_height):
        # Protect running headers and footers from ever merging into body prose
        if len(norm) <= 40:
            return False
    return True


def _merge_two_prose_blocks(prev: dict[str, Any], nxt: dict[str, Any]) -> dict[str, Any]:
    prev_spans = [dict(s) for s in (prev.get("spans") or [])]
    nxt_spans = [dict(s) for s in (nxt.get("spans") or [])]
    prev_text = str(prev.get("text") or "")
    nxt_text = str(nxt.get("text") or "")
    need_space = (
        bool(prev_text)
        and bool(nxt_text)
        and prev_text[-1].isascii()
        and prev_text[-1].isalnum()
        and nxt_text[0].isascii()
        and nxt_text[0].isalnum()
    )
    sep = " " if need_space else ""
    if need_space and prev_spans:
        prev_spans[-1]["text"] = prev_spans[-1]["text"] + " "
    merged_text = prev_text + sep + nxt_text
    merged_spans = prev_spans + nxt_spans
    merged_bbox = _union_bbox([tuple(prev["bbox"]), tuple(nxt["bbox"])]) or list(prev["bbox"])
    all_fonts = [str(s.get("font") or "") for s in merged_spans if s.get("font")]
    merged_norm, pua_mappings = normalize_text_with_pua(merged_text, fonts=all_fonts)
    merged: dict[str, Any] = {
        "text": merged_text,
        "norm": merged_norm,
        "bbox": merged_bbox,
        "spans": merged_spans,
        "clauses": [],
        "mergedSoftWrap": True,
    }
    if pua_mappings:
        merged["puaMappings"] = pua_mappings
    return merged


def _merge_wrapped_prose_blocks(
    blocks: list[dict[str, Any]],
    *,
    tables: list[dict[str, Any]],
    single_row_tables: list[dict[str, Any]],
    page_width: float,
    page_height: float,
) -> list[dict[str, Any]]:
    """Reconstruct soft-wrapped cross-block prose paragraphs using adaptive page spacing & column margins."""
    if len(blocks) < 2:
        return blocks

    excluded = list(tables) + list(single_row_tables)
    annotated: list[tuple[int, dict[str, Any], bool, list[dict[str, Any]]]] = []
    for idx, blk in enumerate(blocks):
        elig = _is_eligible_prose_block(blk, excluded_regions=excluded, page_height=page_height)
        vlines = _block_visual_lines(blk.get("spans") or [], blk.get("bbox") or [0, 0, 0, 0], blk.get("text") or "")
        annotated.append((idx, blk, elig, vlines))

    # Segment eligible prose into monotone vertical column runs so multi-column order switches never merge across columns.
    runs: list[list[int]] = []
    cur_run: list[int] = []
    for pos, (_idx, blk, elig, vlines) in enumerate(annotated):
        if not elig:
            if cur_run:
                runs.append(cur_run)
                cur_run = []
            continue
        if not cur_run:
            cur_run.append(pos)
            continue
        prev_pos = cur_run[-1]
        p_last = annotated[prev_pos][3][-1]["bbox"]
        c_first = vlines[0]["bbox"]
        x_overlap = min(float(p_last[2]), float(c_first[2])) - max(float(p_last[0]), float(c_first[0]))
        if float(c_first[1]) < float(p_last[1]) - 6.0 or x_overlap <= 10.0:
            runs.append(cur_run)
            cur_run = [pos]
        else:
            cur_run.append(pos)
    if cur_run:
        runs.append(cur_run)

    merge_pairs: set[tuple[int, int]] = set()
    for run in runs:
        if len(run) < 2:
            continue
        col_left = min(float(annotated[p][3][0]["bbox"][0]) for p in run)
        col_right = max(float(vl["bbox"][2]) for p in run for vl in annotated[p][3])
        col_span = max(0.0, col_right - col_left)
        min_wrap_w = max(165.0, 0.32 * page_width, 0.58 * col_span)
        wide_rights = [
            float(vl["bbox"][2])
            for p in run
            for vl in annotated[p][3]
            if (float(vl["bbox"][2]) - float(vl["bbox"][0])) >= min_wrap_w
        ]
        if not wide_rights:
            continue
        content_right = max(wide_rights)

        gaps: list[float] = []
        sizes: list[float] = []
        for k in range(1, len(run)):
            p_last_vl = annotated[run[k - 1]][3][-1]
            c_first_vl = annotated[run[k]][3][0]
            psz = float((p_last_vl["lastSpan"] or {}).get("size") or 10.5)
            nsz = float((c_first_vl["firstSpan"] or {}).get("size") or 10.5)
            sizes.extend([psz, nsz])
            vg = float(c_first_vl["bbox"][1]) - float(p_last_vl["bbox"][3])
            if 1.0 <= vg <= 2.4 * max(psz, nsz, 10.0):
                gaps.append(vg)
        adaptive_max_gap = _compute_adaptive_max_gap(gaps, sizes)

        for k in range(1, len(run)):
            p_pos = run[k - 1]
            c_pos = run[k]
            p_vlines = annotated[p_pos][3]
            c_vlines = annotated[c_pos][3]
            p_last = p_vlines[-1]
            p_first = p_vlines[0]
            c_first = c_vlines[0]
            if _should_join_wrapped_lines(
                p_last["text"],
                p_last["bbox"],
                float(p_first["bbox"][0]),
                p_last["lastSpan"],
                c_first["text"],
                c_first["bbox"],
                c_first["firstSpan"],
                content_right=content_right,
                min_wrap_w=min_wrap_w,
                adaptive_max_gap=adaptive_max_gap,
            ):
                merge_pairs.add((p_pos, c_pos))

    if not merge_pairs:
        return blocks

    merged_out: list[dict[str, Any]] = []
    pos = 0
    while pos < len(annotated):
        cur_blk = annotated[pos][1]
        while (pos, pos + 1) in merge_pairs:
            pos += 1
            cur_blk = _merge_two_prose_blocks(cur_blk, annotated[pos][1])
        merged_out.append(cur_blk)
        pos += 1
    return merged_out


def _extract_page_boxes(page: pymupdf.Page, doc: pymupdf.Document | None) -> dict[str, Any]:
    """Extract PDF page box hierarchy (MediaBox/CropBox + optional Trim/Bleed/ArtBox + /UserUnit)."""
    def _rect_list(r: Any) -> list[float] | None:
        if r is None:
            return None
        try:
            return [round(float(r.x0), 2), round(float(r.y0), 2), round(float(r.x1), 2), round(float(r.y1), 2)]
        except Exception:
            return None

    user_unit = 1.0
    explicit_trim = False
    explicit_bleed = False
    explicit_art = False
    if doc is not None:
        try:
            pxref = int(page.xref or 0)
            if pxref > 0:
                uu_type, uu_val = doc.xref_get_key(pxref, "UserUnit")
                if uu_type not in {"null", ""} and uu_val:
                    parsed_uu = float(uu_val)
                    if parsed_uu > 0.0:
                        user_unit = round(parsed_uu, 6)
                explicit_trim = doc.xref_get_key(pxref, "TrimBox")[0] not in {"null", ""}
                explicit_bleed = doc.xref_get_key(pxref, "BleedBox")[0] not in {"null", ""}
                explicit_art = doc.xref_get_key(pxref, "ArtBox")[0] not in {"null", ""}
        except Exception:
            pass
    return {
        "mediabox": _rect_list(getattr(page, "mediabox", None)),
        "cropbox": _rect_list(getattr(page, "cropbox", None)),
        "trimbox": _rect_list(getattr(page, "trimbox", None)) if explicit_trim else None,
        "bleedbox": _rect_list(getattr(page, "bleedbox", None)) if explicit_bleed else None,
        "artbox": _rect_list(getattr(page, "artbox", None)) if explicit_art else None,
        "userUnit": user_unit,
        "effectiveRotation": int(page.rotation or 0) % 360,
    }


def extract_page(
    page: pymupdf.Page,
    page_number: int,
    doc: pymupdf.Document | None = None,
    session: DocumentSession | None = None,
    *,
    repeated_bg_xrefs: set[int] | None = None,
    precomputed_rects: dict[int, list[pymupdf.Rect]] | None = None,
    raw_size_cache: dict[int, int] | None = None,
) -> dict[str, Any]:
    error = ""
    rot_mat = page.rotation_matrix if (int(page.rotation or 0) % 360 != 0) else None
    try:
        text_dict = page.get_text("dict", flags=_TEXT_DICT_FLAGS)
    except Exception as exc:
        text_dict = {"blocks": []}
        error = f"第 {page_number} 页文字提取失败：{type(exc).__name__}"

    drawings: list[dict[str, Any]] = []
    raw_drawings: list[dict[str, Any]] = []
    images: list[dict[str, Any]] = []
    try:
        raw_drawings = page.get_drawings() or []
        drawings = extract_drawings(page, rot_mat=rot_mat, raw_drawings=raw_drawings)
        drawing_count = len(drawings)
    except Exception:
        raw_drawings = []
        drawing_count = 0
        error = error or f"第 {page_number} 页矢量枚举失败"
    try:
        if doc is not None:
            img_cache = session.image_cache if session is not None else None
            images = extract_images(
                page,
                doc,
                rot_mat=rot_mat,
                image_cache=img_cache,
                precomputed_rects=precomputed_rects,
                raw_size_cache=raw_size_cache,
            )
            image_count = len(images)
        else:
            image_count = len(page.get_images(full=True) or [])
    except Exception:
        image_count = 0
        error = error or f"第 {page_number} 页图片枚举失败"

    rect = page.rect
    page_width = round(float(rect.width), 2)
    page_height = round(float(rect.height), 2)
    page_boxes = _extract_page_boxes(page, doc)

    raw_blocks = list(text_dict.get("blocks") or [])
    blocks: list[dict[str, Any]] = []
    fonts: set[str] = set()
    prepared_blocks: list[tuple[list[float], bool, list[tuple[str, list[float], list[dict[str, Any]]]]]] = []
    for raw in raw_blocks:
        if int(raw.get("type") or 0) != 0:
            continue
        raw_bbox = raw.get("bbox")
        block_bbox = transform_bbox(raw_bbox, rot_mat) if raw_bbox else [0.0, 0.0, 0.0, 0.0]
        kept = _prepare_raw_block_lines(raw.get("lines") or [], rot_mat, fonts, block_bbox)
        if kept:
            prepared_blocks.append((block_bbox, bool(raw_bbox), kept))

    page_adaptive_gap = _estimate_gap_from_prepared(prepared_blocks)

    for block_bbox, has_raw_bbox, kept in prepared_blocks:
        text, spans = _join_block_lines(
            [],
            rot_mat,
            fonts,
            block_bbox,
            adaptive_max_gap=page_adaptive_gap,
            prepared_lines=kept,
        )
        block_fonts = [s["font"] for s in spans if s.get("font")]
        block_norm, block_pua = normalize_text_with_pua(text, fonts=block_fonts)
        if not spans or not block_norm:
            continue
        if not has_raw_bbox:
            block_bbox = spans[0]["bbox"]
        blk_entry: dict[str, Any] = {
            "text": text,
            "norm": block_norm,
            "bbox": block_bbox,
            "spans": spans,
            "clauses": [],
        }
        if block_pua:
            blk_entry["puaMappings"] = block_pua
        blocks.append(blk_entry)

    blocks = _collapse_pseudo_bold_spans(blocks)
    blocks, column_count = order_blocks_reading(blocks, page_width, page_height)
    raw_text = "\n".join(block["text"] for block in blocks)
    compact_len = len(_WS_RE.sub("", raw_text))
    readable_ratio = readable_character_ratio(raw_text)
    garbled_native = _is_garbled_native_text(raw_text, compact_len, readable_ratio)

    single_row_tables: list[dict[str, Any]] = []
    pua_normalizations: list[dict[str, Any]] = []
    if garbled_native:
        # 损坏 ToUnicode/CMap 的乱码原生层不可采信，置空后强制交由 PaddleOCR 兜底
        blocks = []
        raw_text = ""
        norm_text = ""
        line_text = ""
        char_count = 0
        text_extractable = False
        column_count = 1
        tables: list[dict[str, Any]] = []
        table_error = ""
    else:
        tables, single_row_tables, table_error = collect_page_tables_with_continuations(
            page,
            blocks,
            rot_mat=rot_mat,
            page_height=page_height,
            drawing_count=drawing_count,
            raw_drawings=raw_drawings,
        )
        blocks = _merge_wrapped_prose_blocks(
            blocks,
            tables=tables,
            single_row_tables=single_row_tables,
            page_width=page_width,
            page_height=page_height,
        )
        page_pua_events: list[dict[str, Any]] = []
        for blk in blocks:
            blk["clauses"] = _clauses_from_block(blk["text"], blk["spans"], blk["bbox"])
            if blk.get("puaMappings"):
                page_pua_events.extend(blk["puaMappings"])
        pua_normalizations = summarize_pua_mappings(page_pua_events)
        raw_text = "\n".join(block["text"] for block in blocks)
        norm_text = "".join(block["norm"] for block in blocks)
        line_text = _build_line_text(blocks) if blocks else ""
        char_count = len(norm_text)
        text_extractable = char_count > 0

    uncovered_ratio, largest_uncovered, uncovered_boxes = _uncovered_image_stats(
        images,
        blocks,
        float(rect.width),
        float(rect.height),
        repeated_bg_xrefs=repeated_bg_xrefs,
        char_count=char_count,
    )
    page_area = max(1.0, float(rect.width) * float(rect.height))
    needs_hybrid_ocr = bool(
        text_extractable
        and uncovered_boxes
        and (
            (uncovered_ratio >= 0.30 and char_count < 120)
            or (uncovered_ratio >= 0.18 and largest_uncovered >= 0.08)
        )
    )
    small_uncovered_boxes = (
        []
        if needs_hybrid_ocr
        else [
            box
            for box in uncovered_boxes
            if (max(0.0, float(box[2]) - float(box[0])) * max(0.0, float(box[3]) - float(box[1]))) / page_area >= 0.015
        ]
    )
    visual_hash = ""
    skip_native_dhash = resolve_feature_flags().skip_native_dhash
    need_visual_hash = (
        (not text_extractable and (image_count > 0 or drawing_count > 0))
        or needs_hybrid_ocr
        or char_count < 80
        or (not skip_native_dhash and (text_extractable or image_count > 0 or drawing_count > 0))
    )
    if need_visual_hash:
        visual_hash = _page_visual_hash(
            page_number,
            images,
            float(rect.width),
            float(rect.height),
            session,
            text_extractable=text_extractable,
            repeated_bg_xrefs=repeated_bg_xrefs,
        )

    has_transparency = any(
        (float(d.get("fillOpacity", 1.0)) < 0.999) or (float(d.get("strokeOpacity", 1.0)) < 0.999)
        for d in drawings
    ) or any(
        bool(im.get("maskOnly")) or int(im.get("smask") or 0) > 0
        for im in images
    )
    has_clip_paths = any(bool(d.get("isClip")) for d in drawings) or any(
        str(rd.get("type") or "") == "clip" or int(rd.get("level") or 0) > 0
        for rd in raw_drawings
    )
    try:
        xobject_count = len(page.get_xobjects() or [])
    except Exception:
        xobject_count = 0
    try:
        raw_content_bytes = page.read_contents() or b""
        raw_content_hash = hashlib.sha256(raw_content_bytes).hexdigest() if raw_content_bytes else ""
    except Exception:
        raw_content_hash = ""

    page_class = classify_extracted_page(
        text_extractable=text_extractable,
        garbled_native=garbled_native,
        char_count=char_count,
        image_count=image_count,
        drawing_count=drawing_count,
        needs_hybrid_ocr=needs_hybrid_ocr,
    )
    text_z_order_spans: list[dict[str, Any]] = []
    try:
        for tr in page.get_texttrace() or []:
            seq = int(tr.get("seqno") or 0)
            bb = tr.get("bbox")
            chars = tr.get("chars") or []
            if not bb or len(bb) < 4 or not chars:
                continue
            pieces: list[str] = []
            cboxes: list[list[float]] = []
            for ch in chars:
                if not isinstance(ch, (list, tuple)) or len(ch) < 4:
                    continue
                uni = int(ch[0])
                if uni <= 0:
                    continue
                try:
                    c_str = chr(uni)
                except ValueError:
                    continue
                cb = ch[3]
                if not cb or len(cb) < 4:
                    continue
                pieces.append(c_str)
                cboxes.append([round(float(cb[0]), 2), round(float(cb[1]), 2), round(float(cb[2]), 2), round(float(cb[3]), 2)])
            txt = "".join(pieces)
            if not txt.strip():
                continue
            text_z_order_spans.append(
                {
                    "seqno": seq,
                    "bbox": [round(float(bb[0]), 2), round(float(bb[1]), 2), round(float(bb[2]), 2), round(float(bb[3]), 2)],
                    "text": txt,
                    "charBoxes": cboxes,
                }
            )
    except Exception:
        text_z_order_spans = []

    page_data = {
        "pageNumber": page_number,
        "width": page_width,
        "height": page_height,
        "rotation": int(page.rotation or 0),
        "pageBoxes": page_boxes,
        "charCount": char_count,
        "imageCount": image_count,
        "drawingCount": drawing_count,
        "drawings": drawings,
        "textZOrderSpans": text_z_order_spans,
        "images": images,
        "fonts": sorted(fonts),
        "columnCount": column_count,
        "textExtractable": text_extractable,
        "garbledNativeText": garbled_native,
        "readableRatio": round(readable_ratio, 4),
        "uncoveredImageRatio": round(uncovered_ratio, 4),
        "uncoveredImageBoxes": uncovered_boxes,
        "smallUncoveredImageBoxes": small_uncovered_boxes,
        "repeatedBgXrefs": sorted(repeated_bg_xrefs) if repeated_bg_xrefs else [],
        "needsHybridOcr": needs_hybrid_ocr,
        "hasTransparency": has_transparency,
        "hasClipPaths": has_clip_paths,
        "xobjectCount": xobject_count,
        "rawContentHash": raw_content_hash,
        "pageClass": page_class,
        "pageVisualHash": visual_hash,
        "error": error,
        "blocks": blocks,
        "tables": tables,
        "singleRowTableRegions": single_row_tables,
        "tableError": table_error,
        "puaNormalizations": pua_normalizations,
        "rawText": raw_text,
        "lineText": line_text,
        "normText": norm_text,
    }
    page_data["contentFingerprintVersion"] = CONTENT_FINGERPRINT_VERSION
    page_data["contentFingerprint"] = compute_page_content_fingerprint(page_data)
    refresh_page_features(page_data)
    return page_data


CONTENT_FINGERPRINT_VERSION = "fp_v2"


def classify_extracted_page(
    *,
    text_extractable: bool,
    garbled_native: bool,
    char_count: int,
    image_count: int,
    drawing_count: int,
    needs_hybrid_ocr: bool,
) -> str:
    """Classify page into native_text / scanned_image / hybrid_mixed / blank_or_minimal."""
    if garbled_native:
        return "scanned_image"
    if not text_extractable:
        if image_count > 0 or drawing_count > 0:
            return "scanned_image"
        return "blank_or_minimal"
    if needs_hybrid_ocr:
        return "hybrid_mixed"
    if char_count < 10 and image_count == 0 and drawing_count == 0:
        return "blank_or_minimal"
    return "native_text"


def _q_half(value: Any) -> int:
    """Quantize PDF point coordinate to 0.5pt grid for deterministic fp_v2 hashing."""
    return int(round(float(value or 0.0) * 2.0))


def compute_page_content_fingerprint(page: dict[str, Any]) -> str:
    """Compute a versioned (`fp_v2:`) SHA-256 fingerprint over raw text, spans, layout, tables, drawings, and images.

    Unlike v1 (which hashed normalized text only), `fp_v2` hashes raw text, per-span raw text &
    coordinates, drawing z-order (`seqno`), opacity, line width, dashes, clip flags, image pixel
    dimensions/SMask/decode flags, table cell raw text & geometry, and XObject/transparency risk flags
    so normalization or styling/overlay changes can never collide silently.
    """
    h = hashlib.sha256()
    h.update(f"ver={CONTENT_FINGERPRINT_VERSION}|".encode("ascii"))
    h.update(
        f"geom:{round(float(page.get('width') or 0.0), 2)}x{round(float(page.get('height') or 0.0), 2)}"
        f":rot={int(page.get('rotation') or 0)}:col={int(page.get('columnCount') or 1)}"
        f":xo={int(page.get('xobjectCount') or 0)}"
        f":tr={int(bool(page.get('hasTransparency')))}:cl={int(bool(page.get('hasClipPaths')))}|".encode("utf-8")
    )
    h.update(b"raw:")
    h.update(str(page.get("rawText") or "").encode("utf-8"))
    h.update(b"|line:")
    h.update(str(page.get("lineText") or "").encode("utf-8"))
    h.update(b"|norm:")
    h.update(str(page.get("normText") or "").encode("utf-8"))
    h.update(b"|blocks:")
    for blk in page.get("blocks") or []:
        bb = blk.get("bbox") or []
        bb_s = (
            f"{_q_half(bb[0])}:{_q_half(bb[1])}:{_q_half(bb[2])}:{_q_half(bb[3])}"
            if len(bb) >= 4
            else ""
        )
        h.update(f"b:{bb_s}:{blk.get('text') or ''}||{blk.get('norm') or ''};".encode("utf-8"))
        for sp in blk.get("spans") or []:
            sb = sp.get("bbox") or []
            sb_s = (
                f"{_q_half(sb[0])}:{_q_half(sb[1])}:{_q_half(sb[2])}:{_q_half(sb[3])}"
                if len(sb) >= 4
                else ""
            )
            h.update(
                f"s:{sb_s}:{sp.get('text') or ''}:{sp.get('color')}:{round(float(sp.get('size') or 0.0), 2)}:"
                f"{int(sp.get('flags') or 0)}:{sp.get('font') or ''};".encode("utf-8")
            )
    h.update(b"|tables:")
    for tbl in page.get("tables") or []:
        tb = tbl.get("bbox") or []
        tb_s = (
            f"{_q_half(tb[0])}:{_q_half(tb[1])}:{_q_half(tb[2])}:{_q_half(tb[3])}"
            if len(tb) >= 4
            else ""
        )
        hdr = "|".join(str(c or "") for c in (tbl.get("header") or []))
        rows_s = "||".join("|".join(str(c or "") for c in r) for r in (tbl.get("rows") or []))
        h.update(f"t:{tb_s}:{int(bool(tbl.get('boundaryUncertain')))}:{hdr}##{rows_s};".encode("utf-8"))
    h.update(b"|images:")
    for img in page.get("images") or []:
        ib = img.get("bbox") or []
        ib_s = (
            f"{_q_half(ib[0])}:{_q_half(ib[1])}:{_q_half(ib[2])}:{_q_half(ib[3])}"
            if len(ib) >= 4
            else ""
        )
        h.update(
            f"i:{img.get('sha256') or ''}:{img.get('dhash') or ''}:"
            f"{int(img.get('width') or 0)}x{int(img.get('height') or 0)}:"
            f"m={int(bool(img.get('maskOnly')))}:df={int(bool(img.get('decodeFailed')))}:"
            f"sm={int(img.get('smask') or 0)}:{ib_s};".encode("utf-8")
        )
    h.update(b"|drawings:")
    drawings = page.get("drawings") or []
    h.update(f"n={len(drawings)};".encode("utf-8"))
    for d in drawings:
        db = d.get("bbox") or []
        db_s = (
            f"{_q_half(db[0])}:{_q_half(db[1])}:{_q_half(db[2])}:{_q_half(db[3])}"
            if len(db) >= 4
            else ""
        )
        h.update(
            f"d:{int(d.get('seqno') or 0)}:{db_s}:{d.get('fill') or ''}:{d.get('stroke') or ''}:"
            f"w={round(float(d.get('width') or 0.0), 3)}:t={d.get('type') or ''}:"
            f"it={int(d.get('items') or 0)}:fo={round(float(d.get('fillOpacity', 1.0)), 3)}:"
            f"so={round(float(d.get('strokeOpacity', 1.0)), 3)}:da={d.get('dashes') or ''}:"
            f"cl={int(bool(d.get('isClip')))};".encode("utf-8")
        )
    h.update(f"|fonts:{','.join(page.get('fonts') or [])}".encode("utf-8"))
    if page.get("puaNormalizations"):
        h.update(f"|pua:{len(page.get('puaNormalizations') or [])}".encode("utf-8"))
    return f"{CONTENT_FINGERPRINT_VERSION}:{h.hexdigest()}"


def _fast_line_text(page: pymupdf.Page) -> str:
    words = page.get_text("words") or []
    if not words:
        return page.get_text("text") or ""
    rot_mat = page.rotation_matrix
    transformed: list[tuple[float, float, str]] = []
    for w in words:
        txt = str(w[4] or "").strip()
        if not txt:
            continue
        pt = pymupdf.Point(float(w[0]), float(w[1])) * rot_mat
        transformed.append((pt.x, pt.y, txt))
    transformed.sort(key=lambda item: (item[1], item[0]))
    lines: list[list[tuple[float, float, str]]] = []
    for x, y, txt in transformed:
        if lines and abs(lines[-1][0][1] - y) <= 4.5:
            lines[-1].append((x, y, txt))
        else:
            lines.append([(x, y, txt)])
    out: list[str] = []
    for grp in lines:
        grp.sort(key=lambda item: item[0])
        deduped: list[tuple[float, float, str]] = []
        for x, y, txt in grp:
            x_thresh = 2.0 if len(txt) == 1 else 6.0
            if any(
                prev_txt == txt and abs(prev_x - x) <= x_thresh and abs(prev_y - y) <= 3.0
                for prev_x, prev_y, prev_txt in deduped
            ):
                continue
            deduped.append((x, y, txt))
        out.append(_normalize_cjk_label_spacing(" ".join(item[2] for item in deduped)))
    return "\n".join(out)


def extract_identical_fast(
    data: bytes,
    *,
    session: DocumentSession | None = None,
    include_page_texts: bool = False,
) -> dict[str, Any]:
    """Lightweight preflight+text extraction for byte-identical multi-page PDFs (skips table/pixmap work)."""
    own_session = session is None
    active_session = session or DocumentSession(data)
    try:
        doc = active_session.doc
        pages: list[dict[str, Any]] = []
        for idx, page in enumerate(doc):
            page_no = idx + 1
            rect = page.rect
            line_text = _fast_line_text(page) if include_page_texts else (page.get_text("text") or "")
            raw_text = line_text
            norm_text = normalize_text(raw_text)
            char_count = len(norm_text)
            compact_len = len(_WS_RE.sub("", raw_text))
            readable_ratio = readable_character_ratio(raw_text)
            garbled_native = _is_garbled_native_text(raw_text, compact_len, readable_ratio)
            try:
                image_count = len(page.get_images(full=True) or [])
            except Exception:
                image_count = 0
            text_ok = (not garbled_native) and char_count > 0
            page_entry = {
                "pageNumber": page_no,
                "width": round(float(rect.width), 2),
                "height": round(float(rect.height), 2),
                "rotation": int(page.rotation or 0),
                "pageBoxes": _extract_page_boxes(page, doc),
                "charCount": 0 if garbled_native else char_count,
                "imageCount": image_count,
                "drawingCount": 0,
                "drawings": [],
                "images": [],
                "fonts": [],
                "columnCount": 1,
                "textExtractable": text_ok,
                "garbledNativeText": garbled_native,
                "readableRatio": round(readable_ratio, 4),
                "uncoveredImageRatio": 0.0,
                "uncoveredImageBoxes": [],
                "repeatedBgXrefs": [],
                "needsHybridOcr": False,
                "pageClass": classify_extracted_page(
                    text_extractable=text_ok,
                    garbled_native=garbled_native,
                    char_count=0 if garbled_native else char_count,
                    image_count=image_count,
                    drawing_count=0,
                    needs_hybrid_ocr=False,
                ),
                "pageVisualHash": "",
                "error": "",
                "blocks": [],
                "tables": [],
                "tableError": "",
                "rawText": "" if garbled_native else raw_text,
                "lineText": "" if garbled_native else line_text,
                "normText": "" if garbled_native else norm_text,
                "ocrBlocks": [],
                "qrCodes": [],
            }
            page_entry["contentFingerprint"] = compute_page_content_fingerprint(page_entry)
            refresh_page_features(page_entry)
            pages.append(page_entry)
        meta = doc.metadata or {}
        version = str(meta.get("format") or "")
        return {
            "ok": True,
            "error": "",
            "sha256": sha256_hex(data),
            "size": len(data),
            "pageCount": doc.page_count,
            "pdfVersion": version,
            "metadata": {
                "format": version,
                "title": str(meta.get("title") or ""),
                "creator": str(meta.get("creator") or ""),
                "producer": str(meta.get("producer") or ""),
            },
            "pages": pages,
        }
    finally:
        if own_session:
            active_session.close()


def _scan_document_image_rects(
    doc: pymupdf.Document,
) -> tuple[set[int], dict[int, dict[int, list[pymupdf.Rect]]], dict[int, int]]:
    """单次轻量扫描整份文档的图像位置，同步完成重复底图 xref 识别与每页边界框缓存。"""
    xref_pages: dict[int, set[int]] = {}
    page_rects_map: dict[int, dict[int, list[pymupdf.Rect]]] = {}
    raw_size_cache: dict[int, int] = {}
    check_bg = doc.page_count >= 4
    for p_idx, page in enumerate(doc):
        _, rects_by_xref = get_page_image_rects_fast(page, doc, raw_size_cache=raw_size_cache)
        page_rects_map[p_idx] = rects_by_xref
        if not check_bg or not rects_by_xref:
            continue
        rect = page.rect
        page_area = max(1.0, float(rect.width) * float(rect.height))
        for xref, rects in rects_by_xref.items():
            if any(
                (max(0.0, float(r.width)) * max(0.0, float(r.height))) / page_area >= 0.25
                for r in rects
            ):
                xref_pages.setdefault(xref, set()).add(p_idx)
    repeated = {xref for xref, pages_set in xref_pages.items() if len(pages_set) >= 3}
    return repeated, page_rects_map, raw_size_cache


def _collect_repeated_bg_xrefs(doc: pymupdf.Document) -> set[int]:
    """在多页文档中识别跨 >=3 页重复且占单页面积 >=25% 的模板背景/水印 xref。"""
    repeated, _, _ = _scan_document_image_rects(doc)
    return repeated


def extract_document(
    data: bytes,
    *,
    session: DocumentSession | None = None,
    page_progress_callback: Any = None,
) -> dict[str, Any]:
    own_session = session is None
    active_session = session or DocumentSession(data)
    try:
        doc = active_session.doc
        total_pages = int(doc.page_count or 0)
        repeated_bg_xrefs, page_rects_map, raw_size_cache = _scan_document_image_rects(doc)
        pages: list[dict[str, Any]] = []
        report_step = max(5, min(12, total_pages // 10 if total_pages >= 20 else 5))
        for index, page in enumerate(doc):
            pages.append(
                extract_page(
                    page,
                    index + 1,
                    doc,
                    session=active_session,
                    repeated_bg_xrefs=repeated_bg_xrefs,
                    precomputed_rects=page_rects_map.get(index),
                    raw_size_cache=raw_size_cache,
                )
            )
            if page_progress_callback is not None and (
                (index + 1) % report_step == 0 or (index + 1) == total_pages
            ):
                try:
                    page_progress_callback(index + 1, total_pages)
                except Exception:
                    pass
        updated_pages = supplement_pdfplumber(data, pages)
        for idx, p in enumerate(pages):
            prev_has_table = idx > 0 and bool(pages[idx - 1].get("tables") or pages[idx - 1].get("singleRowTableRegions"))
            for reg in p.get("singleRowTableRegions") or []:
                reg["precededByTable"] = prev_has_table
            if int(p["pageNumber"]) in updated_pages or not p.get("pageFeatures"):
                refresh_page_features(p)
        enrich_document_graphics(data, pages)
        meta = doc.metadata or {}
        version = str(meta.get("format") or "")
        return {
            "ok": True,
            "error": "",
            "sha256": sha256_hex(data),
            "size": len(data),
            "pageCount": doc.page_count,
            "pdfVersion": version,
            "metadata": {
                "format": version,
                "title": str(meta.get("title") or ""),
                "creator": str(meta.get("creator") or ""),
                "producer": str(meta.get("producer") or ""),
            },
            "pages": pages,
        }
    finally:
        if own_session:
            active_session.close()


def preflight_view(document: dict[str, Any]) -> dict[str, Any]:
    pages = document.get("pages") or []
    font_names = sorted({font_key(name) or name for page in pages for name in page.get("fonts") or []})
    return {
        "ok": True,
        "error": "",
        "sha256": document.get("sha256") or "",
        "size": document.get("size") or 0,
        "pageCount": document.get("pageCount") or 0,
        "pdfVersion": document.get("pdfVersion") or "",
        "metadata": document.get("metadata") or {},
        "nativeTextPages": sum(1 for page in pages if page.get("textExtractable")),
        "imageCount": sum(int(page.get("imageCount") or 0) for page in pages),
        "drawingCount": sum(int(page.get("drawingCount") or 0) for page in pages),
        "fonts": font_names,
        "pages": [
            {
                "pageNumber": page["pageNumber"],
                "width": page["width"],
                "height": page["height"],
                "rotation": page["rotation"],
                "charCount": page["charCount"],
                "imageCount": page["imageCount"],
                "drawingCount": page["drawingCount"],
                "tableCount": len(page.get("tables") or []),
                "tableError": page.get("tableError") or "",
                "columnCount": int(page.get("columnCount") or 1),
                "fonts": [font_key(name) or name for name in page.get("fonts") or []],
                "textExtractable": page["textExtractable"],
                "garbledNativeText": bool(page.get("garbledNativeText")),
                "needsHybridOcr": bool(page.get("needsHybridOcr")),
                "error": page.get("error") or "",
            }
            for page in pages
        ],
    }


def failed_document(data: bytes, reason: str) -> dict[str, Any]:
    return {
        "ok": False,
        "error": reason,
        "sha256": sha256_hex(data) if data else "",
        "size": len(data),
        "pageCount": 0,
        "pdfVersion": "",
        "metadata": {},
        "pages": [],
    }

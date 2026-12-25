"""Response schema validation and normalization for PP-OCRv5 (/ocr) & PaddleOCR-VL-1.8 (/layout-parsing).

Handles both standard PaddleX Serving envelopes (`{"errorCode": 0, "result": {...}}`)
and direct flat dictionaries while strictly enforcing Fail-Closed page-count checks
so truncated or partial outputs are never treated as complete.
"""

from __future__ import annotations

from typing import Any

from app.services.document_ai.protocol import (
    DocumentAIProfile,
    PageParseEvidence,
    TableBlock,
    TextBlock,
)


class SchemaValidationError(ValueError):
    """Raised when a remote Document AI payload violates expected JSON schema."""


def _poly_to_bbox(poly: Any) -> tuple[list[float] | None, list[list[float]] | None]:
    if not isinstance(poly, (list, tuple)) or not poly:
        return None, None
    if len(poly) == 4 and all(isinstance(v, (int, float)) for v in poly):
        return [round(float(v), 2) for v in poly], None
    pts: list[list[float]] = []
    for pt in poly:
        if isinstance(pt, (list, tuple)) and len(pt) >= 2:
            try:
                pts.append([round(float(pt[0]), 2), round(float(pt[1]), 2)])
            except (TypeError, ValueError):
                continue
    if not pts:
        return None, None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return [min(xs), min(ys), max(xs), max(ys)], pts


def _extract_result_envelope(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise SchemaValidationError(f"远端响应不是 JSON 对象：{type(raw).__name__}")
    err_code = raw.get("errorCode")
    if err_code is not None and int(err_code) != 0:
        err_msg = str(raw.get("errorMsg") or raw.get("message") or "unknown_error")[:240]
        raise SchemaValidationError(f"远端模型返回业务错误码 errorCode={err_code}: {err_msg}")
    result = raw.get("result")
    if isinstance(result, dict):
        return result
    return raw


def _parse_ocr_page(page_obj: dict[str, Any], *, page_no: int) -> PageParseEvidence:
    pruned = page_obj.get("prunedResult") if isinstance(page_obj.get("prunedResult"), dict) else page_obj
    rec_texts = pruned.get("rec_texts") if isinstance(pruned.get("rec_texts"), list) else []
    rec_scores = pruned.get("rec_scores") if isinstance(pruned.get("rec_scores"), list) else []
    rec_boxes = pruned.get("rec_boxes") if isinstance(pruned.get("rec_boxes"), list) else []
    rec_polys = pruned.get("rec_polys") if isinstance(pruned.get("rec_polys"), list) else []

    blocks: list[TextBlock] = []
    scores: list[float] = []
    for idx, raw_text in enumerate(rec_texts):
        txt = str(raw_text or "").strip()
        if not txt:
            continue
        score: float | None = None
        if idx < len(rec_scores):
            try:
                score = round(float(rec_scores[idx]), 4)
                scores.append(score)
            except (TypeError, ValueError):
                score = None
        bbox = None
        poly = None
        if idx < len(rec_boxes):
            bbox, _ = _poly_to_bbox(rec_boxes[idx])
        if idx < len(rec_polys):
            poly_bbox, poly = _poly_to_bbox(rec_polys[idx])
            if bbox is None:
                bbox = poly_bbox
        blocks.append(
            TextBlock(
                text=txt,
                page_no=page_no,
                bbox=bbox,
                polygon=poly,
                confidence=score,
                block_type="text",
                reading_order=idx,
                source="paddle_pp_ocrv5",
            )
        )

    raw_text = "\n".join(b.text for b in blocks)
    avg_conf = round(sum(scores) / len(scores), 4) if scores else None
    return PageParseEvidence(
        page_no=page_no,
        text_blocks=blocks,
        tables=[],
        markdown="",
        raw_text=raw_text,
        avg_confidence=avg_conf,
        layout_elements=[],
    )


def _parse_vl_page(page_obj: dict[str, Any], *, page_no: int) -> PageParseEvidence:
    pruned = page_obj.get("prunedResult") if isinstance(page_obj.get("prunedResult"), dict) else page_obj
    md_node = page_obj.get("markdown")
    markdown_text = ""
    if isinstance(md_node, dict):
        markdown_text = str(md_node.get("text") or "")
    elif isinstance(md_node, str):
        markdown_text = md_node

    blocks: list[TextBlock] = []
    tables: list[TableBlock] = []
    layout_elements: list[dict[str, Any]] = []
    scores: list[float] = []

    parsing_res = pruned.get("parsing_res_list")
    if isinstance(parsing_res, list):
        for idx, item in enumerate(parsing_res):
            if not isinstance(item, dict):
                continue
            label = str(item.get("block_label") or item.get("label") or "text").strip().lower()
            content = str(item.get("block_content") or item.get("text") or "").strip()
            bbox, poly = _poly_to_bbox(item.get("block_bbox") or item.get("bbox"))
            conf_raw = item.get("score") or item.get("confidence")
            conf: float | None = None
            if conf_raw is not None:
                try:
                    conf = round(float(conf_raw), 4)
                    scores.append(conf)
                except (TypeError, ValueError):
                    conf = None

            layout_elements.append(
                {
                    "order": idx,
                    "label": label,
                    "bbox": bbox,
                    "confidence": conf,
                    "preview": content[:160],
                }
            )
            if "table" in label:
                tables.append(
                    TableBlock(
                        page_no=page_no,
                        html=content if "<table" in content.lower() else "",
                        markdown="" if "<table" in content.lower() else content,
                        bbox=bbox,
                        confidence=conf,
                        source="paddleocr_vl_1_8",
                    )
                )
            elif content:
                blocks.append(
                    TextBlock(
                        text=content,
                        page_no=page_no,
                        bbox=bbox,
                        polygon=poly,
                        confidence=conf,
                        block_type=label or "text",
                        reading_order=idx,
                        source="paddleocr_vl_1_8",
                    )
                )

    table_res = pruned.get("table_res_list")
    if isinstance(table_res, list) and not tables:
        for t_item in table_res:
            if not isinstance(t_item, dict):
                continue
            bbox, _ = _poly_to_bbox(t_item.get("bbox") or t_item.get("coordinate"))
            html = str(t_item.get("pred_html") or t_item.get("html") or "")
            md = str(t_item.get("markdown") or "")
            tables.append(
                TableBlock(
                    page_no=page_no,
                    html=html,
                    markdown=md,
                    bbox=bbox,
                    source="paddleocr_vl_1_8",
                )
            )

    raw_text = "\n".join(b.text for b in blocks) if blocks else markdown_text
    avg_conf = round(sum(scores) / len(scores), 4) if scores else None
    return PageParseEvidence(
        page_no=page_no,
        text_blocks=blocks,
        tables=tables,
        markdown=markdown_text,
        raw_text=raw_text,
        avg_confidence=avg_conf,
        layout_elements=layout_elements,
    )


def normalize_paddle_response(
    raw: Any,
    *,
    profile: DocumentAIProfile,
    base_page_no: int = 1,
    expected_pages: int = 1,
) -> tuple[list[PageParseEvidence], bool, str]:
    """Normalize PaddleX /ocr or /layout-parsing payload.

    Returns `(pages, is_partial, partial_reason)`.
    """
    result = _extract_result_envelope(raw)
    pages: list[PageParseEvidence] = []

    if profile == DocumentAIProfile.LIGHTWEIGHT:
        ocr_results = result.get("ocrResults")
        if isinstance(ocr_results, list):
            for idx, page_obj in enumerate(ocr_results):
                if isinstance(page_obj, dict):
                    pages.append(_parse_ocr_page(page_obj, page_no=base_page_no + idx))
        elif "rec_texts" in result or "prunedResult" in result:
            pages.append(_parse_ocr_page(result, page_no=base_page_no))
        else:
            raise SchemaValidationError("轻量 OCR 响应缺少 ocrResults / rec_texts 字段")
    else:
        vl_results = result.get("layoutParsingResults")
        if isinstance(vl_results, list):
            for idx, page_obj in enumerate(vl_results):
                if isinstance(page_obj, dict):
                    pages.append(_parse_vl_page(page_obj, page_no=base_page_no + idx))
        elif "parsing_res_list" in result or "markdown" in result or "prunedResult" in result:
            pages.append(_parse_vl_page(result, page_no=base_page_no))
        else:
            raise SchemaValidationError("VL 版面解析响应缺少 layoutParsingResults / parsing_res_list 字段")

    if len(pages) < max(1, int(expected_pages)):
        return (
            pages,
            True,
            f"返回页数不足：预期 {expected_pages} 页，实际收到 {len(pages)} 页（按 Fail-Closed 标记为部分结果）",
        )
    return pages, False, ""

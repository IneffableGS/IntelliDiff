"""Strict response schema validation and normalization for PP-OCRv5 (/ocr) & PaddleOCR-VL-1.8 (/layout-parsing).

Enforces Fail-Closed contract validation:
- Rejects non-integer, boolean, float, or malformed string `errorCode` values (DEF-02).
- Rejects wrong container/nested field types (e.g. non-list `rec_texts` / `parsing_res_list`),
  invalid numeric scores, and invalid bbox shapes instead of silently coercing to empty lists (DEF-01).
- Preserves legitimate `0.0` confidence scores without falsy `or` swallowing (DEF-10).
- Distinguishes schema-valid blank pages (`is_page_evidence_empty`) from corrupted payloads,
  and enforces Fail-Closed page-count checks so partial outputs are never treated as complete.
"""

from __future__ import annotations

import math
import re
from typing import Any

from app.services.document_ai.protocol import (
    DocumentAIProfile,
    PageParseEvidence,
    TableBlock,
    TextBlock,
)

_INT_STR_RE = re.compile(r"^[+-]?\d+$")


class SchemaValidationError(ValueError):
    """Raised when a remote Document AI payload violates expected JSON schema."""


def _parse_finite_float(val: Any, *, field_name: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise SchemaValidationError(f"字段 {field_name} 必须为数值类型，收到 {type(val).__name__}")
    out = float(val)
    if not math.isfinite(out):
        raise SchemaValidationError(f"字段 {field_name} 包含非法非有限数值：{val}")
    return out


def _parse_confidence(val: Any, *, field_name: str) -> float | None:
    if val is None:
        return None
    f = _parse_finite_float(val, field_name=field_name)
    if f < 0.0 or f > 1.0:
        raise SchemaValidationError(f"置信度字段 {field_name}={f} 超出合法区间 [0.0, 1.0]")
    return round(f, 4)


def _poly_to_bbox(
    poly: Any,
    *,
    field_name: str = "bbox",
    strict: bool = True,
) -> tuple[list[float] | None, list[list[float]] | None]:
    if poly is None:
        return None, None
    if not isinstance(poly, (list, tuple)):
        if strict:
            raise SchemaValidationError(f"坐标字段 {field_name} 必须为数组，收到 {type(poly).__name__}")
        return None, None
    if not poly:
        return None, None
    if len(poly) == 4 and all(not isinstance(v, (list, tuple)) for v in poly):
        coords = [_parse_finite_float(v, field_name=field_name) for v in poly]
        x0, y0, x1, y1 = coords
        if x1 < x0 or y1 < y0:
            raise SchemaValidationError(f"坐标框 {field_name} 非法（x1<x0 或 y1<y0）：{coords}")
        return [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)], None
    pts: list[list[float]] = []
    for idx, pt in enumerate(poly):
        if not isinstance(pt, (list, tuple)) or len(pt) < 2:
            if strict:
                raise SchemaValidationError(f"多边形坐标 {field_name}[{idx}] 格式非法")
            continue
        px = _parse_finite_float(pt[0], field_name=f"{field_name}[{idx}][0]")
        py = _parse_finite_float(pt[1], field_name=f"{field_name}[{idx}][1]")
        pts.append([round(px, 2), round(py, 2)])
    if not pts:
        return None, None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return [min(xs), min(ys), max(xs), max(ys)], pts


def _parse_error_code(err_code: Any) -> int:
    """Strictly parse business `errorCode`; reject bools, floats, objects, and non-integer strings (DEF-02)."""
    if isinstance(err_code, bool):
        raise SchemaValidationError(f"远端响应 errorCode 不得为布尔值：{err_code}")
    if isinstance(err_code, int):
        return err_code
    if isinstance(err_code, str):
        stripped = err_code.strip()
        if stripped and _INT_STR_RE.match(stripped):
            return int(stripped, 10)
        raise SchemaValidationError(f"远端响应 errorCode 为非法非整数字符串：{err_code[:80]!r}")
    raise SchemaValidationError(f"远端响应 errorCode 类型非法：{type(err_code).__name__}")


def _extract_result_envelope(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise SchemaValidationError(f"远端响应不是 JSON 对象：{type(raw).__name__}")
    err_code = raw.get("errorCode")
    if err_code is not None:
        code_int = _parse_error_code(err_code)
        if code_int != 0:
            err_msg = str(raw.get("errorMsg") or raw.get("message") or "unknown_error")[:240]
            raise SchemaValidationError(f"远端模型返回业务错误码 errorCode={code_int}: {err_msg}")
    if "result" in raw:
        result = raw.get("result")
        if not isinstance(result, dict):
            raise SchemaValidationError(
                f"远端响应 result 字段必须为 JSON 对象，收到 {type(result).__name__}"
            )
        return result
    return raw


def _parse_ocr_page(page_obj: dict[str, Any], *, page_no: int) -> PageParseEvidence:
    if "prunedResult" in page_obj:
        pruned_raw = page_obj.get("prunedResult")
        if not isinstance(pruned_raw, dict):
            raise SchemaValidationError(
                f"OCR 第 {page_no} 页 prunedResult 必须为对象，收到 {type(pruned_raw).__name__}"
            )
        pruned = pruned_raw
    else:
        pruned = page_obj

    if "rec_texts" not in pruned:
        raise SchemaValidationError(f"OCR 第 {page_no} 页缺少必填字段 rec_texts")
    rec_texts = pruned.get("rec_texts")
    if not isinstance(rec_texts, list):
        raise SchemaValidationError(
            f"OCR 第 {page_no} 页 rec_texts 必须为数组，收到 {type(rec_texts).__name__}"
        )

    rec_scores_raw = pruned.get("rec_scores")
    if rec_scores_raw is not None and not isinstance(rec_scores_raw, list):
        raise SchemaValidationError(
            f"OCR 第 {page_no} 页 rec_scores 必须为数组，收到 {type(rec_scores_raw).__name__}"
        )
    rec_scores: list[Any] = rec_scores_raw if isinstance(rec_scores_raw, list) else []

    rec_boxes_raw = pruned.get("rec_boxes")
    if rec_boxes_raw is not None and not isinstance(rec_boxes_raw, list):
        raise SchemaValidationError(
            f"OCR 第 {page_no} 页 rec_boxes 必须为数组，收到 {type(rec_boxes_raw).__name__}"
        )
    rec_boxes: list[Any] = rec_boxes_raw if isinstance(rec_boxes_raw, list) else []

    rec_polys_raw = pruned.get("rec_polys")
    if rec_polys_raw is not None and not isinstance(rec_polys_raw, list):
        raise SchemaValidationError(
            f"OCR 第 {page_no} 页 rec_polys 必须为数组，收到 {type(rec_polys_raw).__name__}"
        )
    rec_polys: list[Any] = rec_polys_raw if isinstance(rec_polys_raw, list) else []

    blocks: list[TextBlock] = []
    scores: list[float] = []
    for idx, raw_text in enumerate(rec_texts):
        if raw_text is None:
            continue
        if not isinstance(raw_text, str):
            raise SchemaValidationError(
                f"OCR 第 {page_no} 页 rec_texts[{idx}] 必须为字符串，收到 {type(raw_text).__name__}"
            )
        txt = raw_text.strip()
        if not txt:
            continue
        score: float | None = None
        if idx < len(rec_scores):
            score = _parse_confidence(rec_scores[idx], field_name=f"rec_scores[{idx}]")
            if score is not None:
                scores.append(score)
        bbox = None
        poly = None
        if idx < len(rec_boxes) and rec_boxes[idx] is not None:
            bbox, _ = _poly_to_bbox(rec_boxes[idx], field_name=f"rec_boxes[{idx}]")
        if idx < len(rec_polys) and rec_polys[idx] is not None:
            poly_bbox, poly = _poly_to_bbox(rec_polys[idx], field_name=f"rec_polys[{idx}]")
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
    if "prunedResult" in page_obj:
        pruned_raw = page_obj.get("prunedResult")
        if not isinstance(pruned_raw, dict):
            raise SchemaValidationError(
                f"VL 第 {page_no} 页 prunedResult 必须为对象，收到 {type(pruned_raw).__name__}"
            )
        pruned = pruned_raw
    else:
        pruned = page_obj

    has_markdown = "markdown" in page_obj and page_obj.get("markdown") is not None
    has_parsing_res = "parsing_res_list" in pruned and pruned.get("parsing_res_list") is not None
    has_table_res = "table_res_list" in pruned and pruned.get("table_res_list") is not None
    if not (has_markdown or has_parsing_res or has_table_res):
        raise SchemaValidationError(
            f"VL 第 {page_no} 页缺少 parsing_res_list / table_res_list / markdown 字段"
        )

    md_node = page_obj.get("markdown")
    markdown_text = ""
    if md_node is not None:
        if isinstance(md_node, dict):
            md_txt = md_node.get("text")
            if md_txt is not None and not isinstance(md_txt, str):
                raise SchemaValidationError(
                    f"VL 第 {page_no} 页 markdown.text 必须为字符串，收到 {type(md_txt).__name__}"
                )
            markdown_text = str(md_txt or "")
        elif isinstance(md_node, str):
            markdown_text = md_node
        else:
            raise SchemaValidationError(
                f"VL 第 {page_no} 页 markdown 必须为字符串或对象，收到 {type(md_node).__name__}"
            )

    blocks: list[TextBlock] = []
    tables: list[TableBlock] = []
    layout_elements: list[dict[str, Any]] = []
    scores: list[float] = []

    parsing_res = pruned.get("parsing_res_list")
    if parsing_res is not None:
        if not isinstance(parsing_res, list):
            raise SchemaValidationError(
                f"VL 第 {page_no} 页 parsing_res_list 必须为数组，收到 {type(parsing_res).__name__}"
            )
        for idx, item in enumerate(parsing_res):
            if not isinstance(item, dict):
                raise SchemaValidationError(
                    f"VL 第 {page_no} 页 parsing_res_list[{idx}] 必须为对象，收到 {type(item).__name__}"
                )
            raw_label = item.get("block_label") if "block_label" in item and item.get("block_label") is not None else item.get("label")
            if raw_label is not None and not isinstance(raw_label, str):
                raise SchemaValidationError(
                    f"VL 第 {page_no} 页 parsing_res_list[{idx}].block_label 必须为字符串"
                )
            label = str(raw_label or "text").strip().lower()

            raw_content = item.get("block_content") if "block_content" in item and item.get("block_content") is not None else item.get("text")
            if raw_content is not None and not isinstance(raw_content, str):
                raise SchemaValidationError(
                    f"VL 第 {page_no} 页 parsing_res_list[{idx}].block_content 必须为字符串"
                )
            content = str(raw_content or "").strip()

            raw_bbox = item.get("block_bbox") if "block_bbox" in item and item.get("block_bbox") is not None else item.get("bbox")
            bbox, poly = _poly_to_bbox(raw_bbox, field_name=f"parsing_res_list[{idx}].block_bbox")

            # DEF-10: Preserve explicit 0.0 confidence scores (never use `or` which drops 0.0)
            if "score" in item and item["score"] is not None:
                conf_raw = item["score"]
            elif "confidence" in item and item["confidence"] is not None:
                conf_raw = item["confidence"]
            else:
                conf_raw = None
            conf = _parse_confidence(conf_raw, field_name=f"parsing_res_list[{idx}].score")
            if conf is not None:
                scores.append(conf)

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
    if table_res is not None:
        if not isinstance(table_res, list):
            raise SchemaValidationError(
                f"VL 第 {page_no} 页 table_res_list 必须为数组，收到 {type(table_res).__name__}"
            )
        if not tables:
            for t_idx, t_item in enumerate(table_res):
                if not isinstance(t_item, dict):
                    raise SchemaValidationError(
                        f"VL 第 {page_no} 页 table_res_list[{t_idx}] 必须为对象，收到 {type(t_item).__name__}"
                    )
                raw_tbox = t_item.get("bbox") if t_item.get("bbox") is not None else t_item.get("coordinate")
                bbox, _ = _poly_to_bbox(raw_tbox, field_name=f"table_res_list[{t_idx}].bbox")
                html_raw = t_item.get("pred_html") if t_item.get("pred_html") is not None else t_item.get("html")
                md_raw = t_item.get("markdown")
                if html_raw is not None and not isinstance(html_raw, str):
                    raise SchemaValidationError(f"VL 第 {page_no} 页 table_res_list[{t_idx}].html 必须为字符串")
                if md_raw is not None and not isinstance(md_raw, str):
                    raise SchemaValidationError(f"VL 第 {page_no} 页 table_res_list[{t_idx}].markdown 必须为字符串")
                tables.append(
                    TableBlock(
                        page_no=page_no,
                        html=str(html_raw or ""),
                        markdown=str(md_raw or ""),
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


def is_page_evidence_empty(pages: list[PageParseEvidence]) -> bool:
    """Return True if all parsed pages contain zero text blocks, tables, markdown, and layout elements."""
    if not pages:
        return True
    for pg in pages:
        if pg.text_blocks or pg.tables or pg.layout_elements or pg.markdown.strip() or pg.raw_text.strip():
            return False
    return True


def normalize_paddle_response(
    raw: Any,
    *,
    profile: DocumentAIProfile,
    base_page_no: int = 1,
    expected_pages: int = 1,
) -> tuple[list[PageParseEvidence], bool, str]:
    """Normalize PaddleX /ocr or /layout-parsing payload with strict schema validation.

    Returns `(pages, is_partial, partial_reason)`.
    """
    result = _extract_result_envelope(raw)
    pages: list[PageParseEvidence] = []

    if profile == DocumentAIProfile.LIGHTWEIGHT:
        if "ocrResults" in result:
            ocr_results = result.get("ocrResults")
            if not isinstance(ocr_results, list):
                raise SchemaValidationError(
                    f"轻量 OCR 响应 ocrResults 必须为数组，收到 {type(ocr_results).__name__}"
                )
            for idx, page_obj in enumerate(ocr_results):
                if not isinstance(page_obj, dict):
                    raise SchemaValidationError(
                        f"轻量 OCR 响应 ocrResults[{idx}] 必须为对象，收到 {type(page_obj).__name__}"
                    )
                pages.append(_parse_ocr_page(page_obj, page_no=base_page_no + idx))
        elif "rec_texts" in result or "prunedResult" in result:
            pages.append(_parse_ocr_page(result, page_no=base_page_no))
        else:
            raise SchemaValidationError("轻量 OCR 响应缺少 ocrResults / rec_texts 字段")
    else:
        if "layoutParsingResults" in result:
            vl_results = result.get("layoutParsingResults")
            if not isinstance(vl_results, list):
                raise SchemaValidationError(
                    f"VL 版面解析响应 layoutParsingResults 必须为数组，收到 {type(vl_results).__name__}"
                )
            for idx, page_obj in enumerate(vl_results):
                if not isinstance(page_obj, dict):
                    raise SchemaValidationError(
                        f"VL 版面解析响应 layoutParsingResults[{idx}] 必须为对象，收到 {type(page_obj).__name__}"
                    )
                pages.append(_parse_vl_page(page_obj, page_no=base_page_no + idx))
        elif "parsing_res_list" in result or "markdown" in result or "prunedResult" in result or "table_res_list" in result:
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

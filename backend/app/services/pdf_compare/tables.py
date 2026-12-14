from __future__ import annotations

import inspect
import io
import re
from typing import Any

from rapidfuzz import fuzz

from app.services.pdf_compare.feature_flags import resolve_feature_flags
from app.services.pdf_compare.formula_ir import _norm_formula_piece, parse_cell_formula_ir
from app.services.pdf_compare.normalize import normalize_text
from app.services.pdf_compare.session import norm_iou, transform_bbox
from app.services.pdf_compare.text_diff import _make
from app.services.pdf_compare.vector_table import (
    _extract_borderless_aligned_tables,
    extract_page_segments_and_bands,
    extract_vector_topology_tables,
    has_line_table_candidates,
)

_YEAR = re.compile(
    r"^(?:第|保单年度|年度|year)?0*(\d{1,3})(?:年|年度)?$",
    re.IGNORECASE,
)
_AMOUNT = re.compile(r"^-?\d+(?:\.\d+)?$")
_HEADER_HINT = re.compile(
    r"年度|现金|金额|数量|保费|保额|项目|科目|名称|责任|险种|费率|比例|限额|给付|标准|期间|合计|总计|备注|序号|代码|账户|年龄|year|cash|amount|value|item|rate|total|fee|plan|benefit|coverage|insured|policy|\bno\b",
    re.IGNORECASE,
)


def year_key(value: str) -> str | None:
    match = _YEAR.fullmatch(normalize_text(value))
    if not match:
        return None
    number = int(match.group(1))
    if 1 <= number <= 120:
        return str(number)
    return None


def amount_key(value: str) -> str | None:
    text = normalize_text(value).replace(",", "")
    if not _AMOUNT.fullmatch(text):
        return None
    number = float(text)
    rendered = f"{number:.4f}".rstrip("0").rstrip(".")
    return rendered or "0"


def _cells_equal(left: str, right: str) -> bool:
    if normalize_text(left) == normalize_text(right):
        return True
    left_amount = amount_key(left)
    right_amount = amount_key(right)
    return bool(left_amount and right_amount and left_amount == right_amount)


def _bbox_of(rect: Any, rot_mat: Any = None) -> list[float] | None:
    if not rect or len(rect) < 4:
        return None
    if rot_mat is not None:
        return transform_bbox(rect, rot_mat)
    return [round(float(rect[0]), 2), round(float(rect[1]), 2), round(float(rect[2]), 2), round(float(rect[3]), 2)]


def _iou(left: list[float], right: list[float]) -> float:
    return norm_iou(left, right)


def _filled(rows: list[list[str]]) -> int:
    return sum(1 for row in rows for cell in row if normalize_text(cell))


_FOOTNOTE_PREFIX_RE = re.compile(
    r"^(?:注\s*[：:0-9一二三四五六七八九十①-⑩]|附\s*注\s*[：:]?|说明\s*[：:]|备\s*注\s*[：:]|特别提示\s*[：:]?|重要提示\s*[：:]?|提示\s*[：:]|Note\s*[：:])",
    re.IGNORECASE,
)
_FOOTNOTE_LABEL_ONLY_RE = re.compile(
    r"^(?:注|附\s*注|说明|备\s*注|特别提示|重要提示|提示|Note)\s*[：:]?$",
    re.IGNORECASE,
)
_NUMBERED_TAIL_RE = re.compile(r"^\d+[.、．]")


def _is_trailing_footnote_row(cells: list[str], prior_rows: list[list[str]]) -> bool:
    non_empty = [normalize_text(c) for c in cells if normalize_text(c)]
    if not non_empty or len(cells) < 2:
        return False
    unique_norm = set(non_empty)
    raw_cells = [str(c or "").strip() for c in cells if c and str(c).strip()]
    # Collapse PyMuPDF merged-row ghost duplicates where shorter cells are exact substrings of the longest cell.
    longest_norm = max(non_empty, key=len)
    if len(unique_norm) > 1 and all(item in longest_norm for item in unique_norm):
        unique_norm = {longest_norm}
        raw_first = max(raw_cells, key=len) if raw_cells else ""
    else:
        raw_first = raw_cells[0] if raw_cells else ""

    if len(unique_norm) == 1:
        if _FOOTNOTE_PREFIX_RE.match(raw_first):
            return True
        if (
            _NUMBERED_TAIL_RE.match(raw_first)
            and not amount_key(raw_first)
            and not year_key(raw_first)
            and prior_rows
        ):
            recent_prior = [
                next((str(c or "").strip() for c in r if c and str(c).strip()), "")
                for r in prior_rows[-3:]
            ]
            if any(_FOOTNOTE_PREFIX_RE.match(p) or _NUMBERED_TAIL_RE.match(p) for p in recent_prior if p):
                return True
        # Long prose merged across multiple table columns at the bottom (no numeric cell structure)
        if len(raw_first) >= 28 and not amount_key(raw_first) and not year_key(raw_first):
            prior_has_multi_col = any(
                sum(1 for c in row if normalize_text(c)) >= 2
                for row in prior_rows
            )
            if prior_has_multi_col:
                return True
        # Short wrapped tail fragment immediately following a single-cell merged prose footnote row above
        if (
            prior_rows
            and not amount_key(raw_first)
            and not year_key(raw_first)
            and len(normalize_text(raw_first)) <= 28
        ):
            prev_non_empty = [normalize_text(c) for c in prior_rows[-1] if normalize_text(c)]
            if prev_non_empty and len(set(prev_non_empty)) == 1 and len(prev_non_empty[0]) >= 28:
                prev_raw = next((str(c or "").strip() for c in prior_rows[-1] if c and str(c).strip()), "")
                if prev_raw and not amount_key(prev_raw) and not year_key(prev_raw):
                    return True
        return False

    # Split-label footnote row (e.g. col0="注：", col1="1. 上述利益演示仅供参考...")
    if len(raw_cells) == 2 and _FOOTNOTE_LABEL_ONLY_RE.match(raw_cells[0]):
        body = raw_cells[1]
        if not amount_key(body) and not year_key(body):
            return True
    return False


def _trim_table_bottom_and_footnotes(
    kept_rows: list[list[str]],
    kept_boxes: list[list[list[float] | None]],
    bbox: list[float],
    source: str,
) -> tuple[list[list[str]], list[list[list[float] | None]], list[float], bool]:
    out_bbox = [float(v) for v in bbox[:4]] if len(bbox) >= 4 else [0.0, 0.0, 0.0, 0.0]
    rows_out = list(kept_rows)
    boxes_out = list(kept_boxes)
    trimmed_footnote = False
    while len(rows_out) >= 2 and _is_trailing_footnote_row(rows_out[-1], rows_out[:-1]):
        rows_out.pop()
        if len(boxes_out) > len(rows_out):
            boxes_out.pop()
        trimmed_footnote = True

    cell_y1s = [
        float(cell[3])
        for row_box in boxes_out
        for cell in row_box
        if isinstance(cell, list) and len(cell) >= 4
    ]
    boundary_uncertain = False
    if cell_y1s:
        max_cell_y1 = max(cell_y1s)
        if trimmed_footnote or (out_bbox[3] - max_cell_y1 > 8.0):
            out_bbox[3] = round(max_cell_y1, 2)
    elif source.startswith(("pymupdf", "pdfplumber")):
        boundary_uncertain = True

    return rows_out, boxes_out, out_bbox, boundary_uncertain


def _compact_sparse_columns_with_meta(
    header: list[str],
    body: list[list[str]],
    body_boxes: list[list[list[float] | None]],
    body_formulas: list[list[dict[str, Any] | None]] | None = None,
    body_spans_meta: list[list[dict[str, int]]] | None = None,
) -> tuple[
    list[str],
    list[list[str]],
    list[list[list[float] | None]],
    list[list[dict[str, Any] | None]] | None,
    list[list[dict[str, int]]] | None,
]:
    """Collapse PyMuPDF merged-header ghost spacer columns that carry zero body cells."""
    if not body:
        return header, body, body_boxes, body_formulas, body_spans_meta
    width = max(len(row) for row in body)
    if width <= 2:
        return header, body, body_boxes, body_formulas, body_spans_meta

    body_active = [c for c in range(width) if any(normalize_text(row[c]) for row in body if c < len(row))]
    if len(body_active) < 2 or len(body_active) >= width:
        return header, body, body_boxes, body_formulas, body_spans_meta

    active_norm_headers = [normalize_text(header[c]) for c in body_active if c < len(header) and normalize_text(header[c])]

    def _is_ghost_spacer_header(hdr_raw: str) -> bool:
        hn = normalize_text(hdr_raw)
        if not hn:
            return True
        return any(hn == ah or hn in ah or ah.startswith(hn) for ah in active_norm_headers)

    keep_cols: list[int] = []
    for c in range(width):
        if c in body_active:
            keep_cols.append(c)
        elif not _is_ghost_spacer_header(header[c] if c < len(header) else ""):
            # Distinct named column (e.g. '备注') intentionally empty -> preserve!
            keep_cols.append(c)

    if len(keep_cols) >= width or len(keep_cols) < 2:
        return header, body, body_boxes, body_formulas, body_spans_meta

    new_header = [header[c] if c < len(header) else "" for c in keep_cols]
    new_body = [[row[c] if c < len(row) else "" for c in keep_cols] for row in body]
    new_boxes: list[list[list[float] | None]] = []
    for rbox in body_boxes:
        if not rbox:
            new_boxes.append([])
        elif len(rbox) == width:
            new_boxes.append([rbox[c] for c in keep_cols])
        else:
            rlen = len(rbox)
            new_boxes.append([rbox[min(rlen - 1, int(c * rlen / width))] for c in keep_cols])
    new_formulas = (
        [[row[c] if c < len(row) else None for c in keep_cols] for row in body_formulas]
        if body_formulas is not None
        else None
    )
    new_spans_meta = (
        [[row[c] if c < len(row) else {"rowspan": 1, "colspan": 1} for c in keep_cols] for row in body_spans_meta]
        if body_spans_meta is not None
        else None
    )
    return new_header, new_body, new_boxes, new_formulas, new_spans_meta


def _compact_sparse_columns(
    header: list[str],
    body: list[list[str]],
    body_boxes: list[list[list[float] | None]],
) -> tuple[list[str], list[list[str]], list[list[list[float] | None]]]:
    """Backward-compatible 3-tuple sparse column compactor."""
    nh, nb, nbx, _, _ = _compact_sparse_columns_with_meta(header, body, body_boxes)
    return nh, nb, nbx


def _as_table(
    rows: list[list[Any]],
    bbox: list[float],
    cell_boxes: list[list[list[float] | None]],
    source: str,
    *,
    cell_formulas: list[list[dict[str, Any] | None]] | None = None,
    cell_spans_meta: list[list[dict[str, int]]] | None = None,
) -> dict[str, Any] | None:
    raw_rows = [list(r) for r in rows]
    merged_cells = False
    work_boxes = list(cell_boxes)
    work_formulas = [list(r) for r in cell_formulas] if cell_formulas is not None else None
    work_spans_meta = [list(r) for r in cell_spans_meta] if cell_spans_meta is not None else None

    # Multi-row composite headers (e.g. merged category header over sub-headers)
    if len(raw_rows) >= 3:
        r0 = ["" if c is None else str(c).strip() for c in raw_rows[0]]
        r1 = ["" if c is None else str(c).strip() for c in raw_rows[1]]
        width0 = max(len(r0), len(r1))
        r0 += [""] * (width0 - len(r0))
        r1 += [""] * (width0 - len(r1))
        has_span_none = any(c is None or not str(c).strip() for c in raw_rows[0]) or any(
            c is None or not str(c).strip() for c in raw_rows[1]
        )
        h0 = sum(1 for c in r0 if _HEADER_HINT.search(c))
        h1 = sum(1 for c in r1 if _HEADER_HINT.search(c))
        no_data_tokens = not any(year_key(c) or amount_key(c) for c in r0 + r1 if c)
        if has_span_none and h0 >= 1 and h1 >= 1 and no_data_tokens:
            last_h = ""
            filled_r0: list[str] = []
            for c in r0:
                if c:
                    last_h = c
                filled_r0.append(last_h)
            combined = [
                f"{a}/{b}" if a and b and a != b else (a or b)
                for a, b in zip(filled_r0, r1)
            ]
            raw_rows = [combined] + raw_rows[2:]
            if len(work_boxes) >= 2:
                work_boxes = [work_boxes[1]] + work_boxes[2:]
            if work_formulas is not None and len(work_formulas) >= 2:
                work_formulas = [work_formulas[1]] + work_formulas[2:]
            if work_spans_meta is not None and len(work_spans_meta) >= 2:
                work_spans_meta = [work_spans_meta[1]] + work_spans_meta[2:]
            merged_cells = True

    # Vertical row-span forward-fill on column 0 when extractor emitted None inside grouped cells
    if source.startswith(("pymupdf", "pdfplumber")) and len(raw_rows) >= 2:
        for r_idx in range(1, len(raw_rows)):
            row = raw_rows[r_idx]
            if not row:
                continue
            first_raw = row[0]
            first_txt = "" if first_raw is None else str(first_raw).strip()
            has_other_data = any(
                c is not None and normalize_text(str(c))
                for c in row[1:]
            )
            if first_raw is None and has_other_data:
                prev_raw = raw_rows[r_idx - 1][0] if raw_rows[r_idx - 1] else None
                prev_txt = "" if prev_raw is None else str(prev_raw).strip()
                if prev_txt and not amount_key(prev_txt):
                    row[0] = prev_txt
                    merged_cells = True
            elif first_txt == "" and first_raw is None:
                pass

    kept_rows: list[list[str]] = []
    kept_boxes: list[list[list[float] | None]] = []
    kept_formulas: list[list[dict[str, Any] | None]] | None = [] if work_formulas is not None else None
    kept_spans_meta: list[list[dict[str, int]]] | None = [] if work_spans_meta is not None else None
    for index, row in enumerate(raw_rows):
        cells = ["" if cell is None else str(cell).strip() for cell in row]
        if not any(normalize_text(cell) for cell in cells):
            continue
        kept_rows.append(cells)
        if index < len(work_boxes):
            kept_boxes.append(work_boxes[index])
        if kept_formulas is not None and work_formulas is not None and index < len(work_formulas):
            kept_formulas.append(work_formulas[index])
        if kept_spans_meta is not None and work_spans_meta is not None and index < len(work_spans_meta):
            kept_spans_meta.append(work_spans_meta[index])
    pre_trim_len = len(kept_rows)
    kept_rows, kept_boxes, trimmed_bbox, boundary_uncertain = _trim_table_bottom_and_footnotes(
        kept_rows,
        kept_boxes,
        bbox,
        source,
    )
    if len(kept_rows) < pre_trim_len:
        if kept_formulas is not None:
            kept_formulas = kept_formulas[: len(kept_rows)]
        if kept_spans_meta is not None:
            kept_spans_meta = kept_spans_meta[: len(kept_rows)]
    if len(kept_rows) < 2:
        return None
    width = max(len(row) for row in kept_rows)
    if width < 2:
        return None
    kept_rows = [row + [""] * (width - len(row)) for row in kept_rows]
    header, body = _split_header(kept_rows)
    if not body:
        return None
    has_header = bool(header and any(normalize_text(cell) for cell in header))
    body_boxes = kept_boxes[1:] if has_header else kept_boxes
    body_formulas = (kept_formulas[1:] if has_header else kept_formulas) if kept_formulas is not None else None
    body_spans_meta = (kept_spans_meta[1:] if has_header else kept_spans_meta) if kept_spans_meta is not None else None
    header, body, body_boxes, body_formulas, body_spans_meta = _compact_sparse_columns_with_meta(
        header,
        body,
        body_boxes,
        body_formulas,
        body_spans_meta,
    )
    if len(header) < width:
        merged_cells = True
    out_tbl: dict[str, Any] = {
        "bbox": trimmed_bbox,
        "header": header,
        "rows": body,
        "cellBoxes": body_boxes,
        "source": source,
        "keyColumn": _key_column(header, body),
        "hasMergedCells": merged_cells,
        "boundaryUncertain": boundary_uncertain,
    }
    if body_formulas is not None:
        out_tbl["cellFormulas"] = body_formulas
    if body_spans_meta is not None:
        out_tbl["cellSpansMeta"] = body_spans_meta
    return out_tbl


def _split_header(rows: list[list[str]]) -> tuple[list[str], list[list[str]]]:
    first = rows[0]
    hints = sum(1 for cell in first if _HEADER_HINT.search(cell or ""))
    years = sum(1 for cell in first if year_key(cell))
    if hints and years == 0:
        return first, rows[1:]
    return [""] * len(first), rows


def _key_column(header: list[str], rows: list[list[str]]) -> int | None:
    if not rows:
        return None
    # Multi-rider / coverage schedule tables should NEVER be keyed by "交费年期"/"交费期间"/"保险期间"
    # when a coverage-name column ("险种名称") is present.
    has_risk_name_col = any(
        "险种" in normalize_text(h) or "产品名称" in normalize_text(h)
        for h in header
    )
    best_index = None
    best_hits = 0
    for index in range(len(rows[0])):
        label = header[index] if index < len(header) else ""
        label_norm = normalize_text(label).lower()
        is_pay_or_cover_period = any(
            kw in label_norm for kw in ("交费年期", "交费期间", "缴费年期", "缴费期间", "保险期间", "保障期间")
        )
        if not is_pay_or_cover_period and (
            label_norm in {"year", "保单年度", "年度", "保单年度末", "保单年度终了"}
            or ("年度" in label_norm and _HEADER_HINT.search(label))
        ):
            return index
        if has_risk_name_col and is_pay_or_cover_period:
            continue
        hits = sum(1 for row in rows if year_key(row[index] if index < len(row) else ""))
        if hits > best_hits:
            best_hits = hits
            best_index = index
    if best_index is None or best_hits < 2 or best_hits < len(rows) * 0.5:
        return None
    return best_index


def _extract_single_row_continuation(
    rows: list[list[Any]],
    bbox: list[float],
    cell_boxes: list[list[list[float] | None]],
    *,
    source: str,
    page_height: float,
) -> dict[str, Any] | None:
    if source != "pymupdf-lines" or not bbox or len(bbox) < 4:
        return None
    kept_rows: list[list[str]] = []
    kept_boxes: list[list[list[float] | None]] = []
    for index, row in enumerate(rows):
        cells = ["" if cell is None else str(cell).strip() for cell in row]
        if not any(normalize_text(cell) for cell in cells):
            continue
        kept_rows.append(cells)
        if index < len(cell_boxes):
            kept_boxes.append(cell_boxes[index])
    kept_rows, kept_boxes, trimmed_bbox, _ = _trim_table_bottom_and_footnotes(
        kept_rows,
        kept_boxes,
        bbox,
        source,
    )
    if len(kept_rows) != 1:
        return None
    width = len(kept_rows[0])
    if width < 2:
        return None
    non_empty_cells = sum(1 for cell in kept_rows[0] if normalize_text(cell))
    if non_empty_cells < 1:
        return None
    bw = float(trimmed_bbox[2]) - float(trimmed_bbox[0])
    bh = float(trimmed_bbox[3]) - float(trimmed_bbox[1])
    if bw < 80.0 or not (8.0 <= bh <= 96.0):
        return None
    return {
        "bbox": trimmed_bbox,
        "rows": kept_rows,
        "cellBoxes": kept_boxes,
        "cols": width,
        "source": "pymupdf-lines-single-row",
        "nearPageTop": bool(float(trimmed_bbox[1]) <= max(140.0, 0.22 * float(page_height or 842.0))),
    }


_FIND_TABLES_KWARGS_CACHE: dict[type, frozenset[str]] = {}


def _supported_find_tables_kwargs(page: Any) -> frozenset[str]:
    cls = type(page)
    cached = _FIND_TABLES_KWARGS_CACHE.get(cls)
    if cached is not None:
        return cached
    params: set[str] = set()
    try:
        sig = inspect.signature(page.find_tables)
        has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
        params.update(sig.parameters.keys())
        if has_var_kw:
            try:
                import pymupdf.table as _pymupdf_table

                t_sig = inspect.signature(_pymupdf_table.find_tables)
                params.update(t_sig.parameters.keys())
            except Exception:
                pass
    except Exception:
        pass
    frozen = frozenset(params)
    _FIND_TABLES_KWARGS_CACHE[cls] = frozen
    return frozen


def _from_finder(
    page: Any,
    strategy: str,
    rot_mat: Any = None,
    *,
    single_row_out: list[dict[str, Any]] | None = None,
    page_height: float = 842.0,
    raw_drawings: list[dict[str, Any]] | None = None,
    clip: list[float] | None = None,
) -> list[dict[str, Any]]:
    try:
        supported = _supported_find_tables_kwargs(page)
        native_kwargs: dict[str, Any] = {"strategy": strategy}
        # Explicitly disable PyMuPDF 1.27+/2.x ONNX neural layout model (`use_layout=False`)
        # to enforce Engine v3.0 zero-neural-model invariant and eliminate ~250-300ms/page overhead.
        if "use_layout" in supported:
            native_kwargs["use_layout"] = False
        kwargs = dict(native_kwargs)
        if strategy == "lines" and raw_drawings is not None and "paths" in supported:
            kwargs["paths"] = raw_drawings
        if clip is not None and rot_mat is None and "clip" in supported:
            kwargs["clip"] = tuple(clip)
        try:
            found = page.find_tables(**kwargs)
        except TypeError:
            if kwargs == native_kwargs:
                raise
            found = page.find_tables(**native_kwargs)
    except Exception:
        return []
    tables: list[dict[str, Any]] = []
    for table in getattr(found, "tables", None) or []:
        try:
            extracted = table.extract() or []
        except Exception:
            continue
        raw_cells = list(getattr(table, "cells", None) or [])
        table_rows = list(getattr(table, "rows", None) or [])
        width = max((len(row) for row in extracted), default=0)
        boxes: list[list[list[float] | None]] = []
        if width and len(raw_cells) >= len(extracted) * width:
            for row_index in range(len(extracted)):
                boxes.append([_bbox_of(raw_cells[row_index * width + col], rot_mat) for col in range(width)])
        elif len(table_rows) == len(extracted):
            for tbl_row in table_rows:
                r_cells = list(getattr(tbl_row, "cells", None) or [])
                boxes.append([_bbox_of(cell_rect, rot_mat) for cell_rect in r_cells])
        tbl_bbox = _bbox_of(getattr(table, "bbox", None), rot_mat) or [0, 0, 0, 0]
        item = _as_table(
            extracted,
            tbl_bbox,
            boxes,
            f"pymupdf-{strategy}",
        )
        if item and item["bbox"][2] > item["bbox"][0]:
            if strategy == "text" and not _grid_is_data(item):
                continue
            tables.append(item)
        elif item is None and single_row_out is not None and strategy == "lines":
            single_row = _extract_single_row_continuation(
                extracted,
                tbl_bbox,
                boxes,
                source=f"pymupdf-{strategy}",
                page_height=page_height,
            )
            if single_row is not None:
                single_row_out.append(single_row)
    return tables


def _spans(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    spans: list[dict[str, Any]] = []
    for block in blocks:
        for span in block.get("spans") or []:
            text = str(span.get("text") or "").strip()
            bbox = span.get("bbox")
            if text and bbox:
                spans.append({"text": text, "bbox": bbox})
    spans.sort(key=lambda item: (item["bbox"][1], item["bbox"][0]))
    return spans


def _from_blocks(
    blocks: list[dict[str, Any]],
    *,
    precomputed_spans: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """没有表格线时，用同一行上的文字坐标把年度和金额还原成表。"""
    spans = precomputed_spans if precomputed_spans is not None else _spans(blocks)
    if len(spans) < 4:
        return []
    rows: list[list[dict[str, Any]]] = []
    for span in spans:
        if rows and abs(rows[-1][0]["bbox"][1] - span["bbox"][1]) <= 3.5:
            rows[-1].append(span)
        else:
            rows.append([span])
    rows = [sorted(row, key=lambda item: item["bbox"][0]) for row in rows if len(row) >= 2]
    if len(rows) < 2:
        return []
    tables: list[dict[str, Any]] = []
    group: list[list[dict[str, Any]]] = []
    for row in rows:
        if not group:
            group.append(row)
            continue
        prev_bottom = max(cell["bbox"][3] for cell in group[-1])
        cur_top = min(cell["bbox"][1] for cell in row)
        if len(row) == len(group[-1]) and (cur_top - prev_bottom) <= 48.0:
            group.append(row)
            continue
        tables.extend(_grid_group(group))
        group = [row]
    tables.extend(_grid_group(group))
    return tables


def _aligned_grid(rows: list[list[dict[str, Any]]]) -> bool:
    anchors = [cell["bbox"][0] for cell in rows[0]]
    if len(anchors) < 2:
        return False
    for row in rows:
        if len(row) != len(anchors):
            return False
        for cell, anchor in zip(row, anchors):
            if abs(cell["bbox"][0] - anchor) > 12:
                return False
        for previous, cell in zip(row, row[1:]):
            if cell["bbox"][0] - previous["bbox"][2] < 8:
                return False
    return True


def _grid_is_data(table: dict[str, Any]) -> bool:
    headers = table.get("header") or []
    header = " ".join(headers)
    rows = table.get("rows") or []
    if table.get("keyColumn") is not None and _HEADER_HINT.search(header):
        return True
    years = 0
    amounts = 0
    alpha_frags = 0
    non_empty = 0
    for row in rows:
        for cell in row:
            norm = normalize_text(cell)
            if not norm:
                continue
            non_empty += 1
            if norm.isalpha() and len(norm) <= 2:
                alpha_frags += 1
            is_yr = bool(year_key(cell))
            if is_yr:
                years += 1
            # Never double-count small integers (e.g. list numbers 1..5) as both year and amount.
            if amount_key(cell) and (not is_yr or "." in norm or len(norm) >= 4):
                amounts += 1
    if non_empty and alpha_frags / non_empty >= 0.25:
        return False
    if years >= 2 and amounts >= 2:
        return True
    hint_cols = sum(1 for h in headers if _HEADER_HINT.search(h or ""))
    return hint_cols >= 2 and amounts >= 2


def _grid_group(rows: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    if len(rows) < 2 or not _aligned_grid(rows):
        return []
    matrix = [[cell["text"] for cell in row] for row in rows]
    boxes = [[cell["bbox"] for cell in row] for row in rows]
    flat = [box for row in boxes for box in row]
    bbox = [
        min(box[0] for box in flat),
        min(box[1] for box in flat),
        max(box[2] for box in flat),
        max(box[3] for box in flat),
    ]
    item = _as_table(matrix, [round(v, 2) for v in bbox], boxes, "text-grid")
    if not item or not _grid_is_data(item):
        return []
    return [item]


def _same_table_region(left: list[float], right: list[float]) -> bool:
    if _iou(left, right) > 0.5:
        return True
    x0 = max(left[0], right[0])
    y0 = max(left[1], right[1])
    x1 = min(left[2], right[2])
    y1 = min(left[3], right[3])
    inter = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    if inter <= 0:
        return False
    area_left = max(1e-6, (left[2] - left[0]) * (left[3] - left[1]))
    area_right = max(1e-6, (right[2] - right[0]) * (right[3] - right[1]))
    return inter / min(area_left, area_right) >= 0.70


def _merge(found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    for table in sorted(found, key=lambda t: (t.get("source") != "text-grid", _filled_rows(t)), reverse=True):
        if any(_same_table_region(table["bbox"], previous["bbox"]) for previous in kept):
            continue
        kept.append(table)
    kept.sort(key=lambda item: (item["bbox"][1], item["bbox"][0]))
    return kept


def _filled_rows(table: dict[str, Any]) -> int:
    return _filled([table.get("header") or []] + list(table.get("rows") or []))


def _multicolumn_text_clip_rect(
    blocks: list[dict[str, Any]],
    *,
    precomputed_spans: list[dict[str, Any]] | None = None,
) -> list[float] | None:
    """Fast O(S) pre-filter returning the tight bounding box of multi-column candidate rows, or None."""
    spans = precomputed_spans if precomputed_spans is not None else _spans(blocks)
    if len(spans) < 6:
        return None
    rows: list[list[dict[str, Any]]] = []
    for sp in spans:
        y = float(sp["bbox"][1])
        if rows and abs(float(rows[-1][0]["bbox"][1]) - y) <= 4.5:
            rows[-1].append(sp)
        else:
            rows.append([sp])
    multi_rows: list[list[dict[str, Any]]] = []
    for row in rows:
        if len(row) < 2:
            continue
        row.sort(key=lambda s: float(s["bbox"][0]))
        cols = 1
        prev_x1 = float(row[0]["bbox"][2])
        for sp in row[1:]:
            if float(sp["bbox"][0]) - prev_x1 >= 6.0:
                cols += 1
                prev_x1 = float(sp["bbox"][2])
            else:
                prev_x1 = max(prev_x1, float(sp["bbox"][2]))
        if cols >= 2:
            multi_rows.append(row)
    if len(multi_rows) < 3:
        return None
    x0 = min(float(sp["bbox"][0]) for row in multi_rows for sp in row)
    y0 = min(float(sp["bbox"][1]) for row in multi_rows for sp in row)
    x1 = max(float(sp["bbox"][2]) for row in multi_rows for sp in row)
    y1 = max(float(sp["bbox"][3]) for row in multi_rows for sp in row)
    return [max(0.0, x0 - 8.0), max(0.0, y0 - 8.0), x1 + 8.0, y1 + 8.0]


def _has_multicolumn_text_candidates(blocks: list[dict[str, Any]]) -> bool:
    """Fast O(S) pre-filter: only invoke slow PyMuPDF find_tables(strategy='text') when >=3 rows have >=2 separated columns."""
    return _multicolumn_text_clip_rect(blocks) is not None


def _seg_covered_by_tables(
    seg: tuple[float, float, float],
    is_horiz: bool,
    table_boxes: list[list[float]],
    tol: float = 4.0,
) -> bool:
    if not table_boxes:
        return False
    axis, s0, s1 = seg
    if is_horiz:
        for tb in table_boxes:
            if tb[1] - tol <= axis <= tb[3] + tol and s0 >= tb[0] - tol and s1 <= tb[2] + tol:
                return True
    else:
        for tb in table_boxes:
            if tb[0] - tol <= axis <= tb[2] + tol and s0 >= tb[1] - tol and s1 <= tb[3] + tol:
                return True
    return False


def _has_quad_drawings(raw_drawings: list[dict[str, Any]] | None) -> bool:
    if not raw_drawings:
        return False
    for d in raw_drawings:
        for item in d.get("items") or ():
            if item and item[0] == "qu":
                return True
    return False


def collect_page_tables_with_continuations(
    page: Any,
    blocks: list[dict[str, Any]],
    rot_mat: Any = None,
    *,
    page_height: float = 842.0,
    drawing_count: int | None = None,
    raw_drawings: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
    try:
        single_row_regions: list[dict[str, Any]] = []
        flags = resolve_feature_flags()
        found: list[dict[str, Any]] = []

        if drawing_count is None or drawing_count >= 4:
            effective_drawings = raw_drawings
            has_drawing_api = effective_drawings is not None or hasattr(page, "get_drawings")
            if effective_drawings is None and has_drawing_api:
                try:
                    effective_drawings = page.get_drawings() or []
                except Exception:
                    effective_drawings = None

            if effective_drawings is not None:
                h_segs, v_segs, fill_bands = extract_page_segments_and_bands(
                    page,
                    rot_mat=rot_mat,
                    raw_drawings=effective_drawings,
                )
                has_grid_cand, has_single_row_cand = has_line_table_candidates(h_segs, v_segs)
                has_quads = _has_quad_drawings(effective_drawings)

                vec_tables: list[dict[str, Any]] = []
                comp_boxes: list[list[float]] = []
                if flags.vector_tsr and (has_grid_cand or len(fill_bands) >= 3):
                    vec_tables = extract_vector_topology_tables(
                        page,
                        blocks,
                        rot_mat=rot_mat,
                        raw_drawings=effective_drawings,
                        precomputed_segments=(h_segs, v_segs, fill_bands),
                        component_boxes_out=comp_boxes,
                    )

                # Decide whether slow PyMuPDF find_tables(strategy="lines") is still required:
                # 1. Skip entirely if there are no intersecting grid/single-row segments and no quad paths.
                # 2. Skip if vector_table already cleanly extracted every grid component (text conserved,
                #    not boundaryUncertain) and no uncovered grid/single-row segments remain outside them.
                need_lines_finder = False
                if has_quads:
                    need_lines_finder = True
                elif has_grid_cand or has_single_row_cand:
                    clean_vec_boxes = [
                        vt["bbox"]
                        for vt in vec_tables
                        if vt.get("source") == "vector-topology" and not vt.get("boundaryUncertain")
                    ]
                    all_comps_covered = bool(comp_boxes) and all(
                        any(_same_table_region(cb, vb) for vb in clean_vec_boxes)
                        for cb in comp_boxes
                    )
                    if not all_comps_covered:
                        need_lines_finder = True
                    else:
                        rem_h = [s for s in h_segs if not _seg_covered_by_tables(s, True, clean_vec_boxes)]
                        rem_v = [s for s in v_segs if not _seg_covered_by_tables(s, False, clean_vec_boxes)]
                        rem_grid, rem_single = has_line_table_candidates(rem_h, rem_v)
                        if rem_grid or rem_single:
                            need_lines_finder = True

                if need_lines_finder:
                    found = _from_finder(
                        page,
                        "lines",
                        rot_mat=rot_mat,
                        single_row_out=single_row_regions,
                        page_height=page_height,
                        raw_drawings=effective_drawings,
                    )
                for vt in vec_tables:
                    if not any(_same_table_region(vt["bbox"], item["bbox"]) for item in found):
                        found.append(vt)
                    elif vt.get("hasMergedCells"):
                        found = [
                            vt if _same_table_region(vt["bbox"], item["bbox"]) else item
                            for item in found
                        ]
            else:
                # Fallback for mock pages without get_drawings()
                found = _from_finder(
                    page,
                    "lines",
                    rot_mat=rot_mat,
                    single_row_out=single_row_regions,
                    page_height=page_height,
                )
                if flags.vector_tsr:
                    vec_tables = extract_vector_topology_tables(
                        page,
                        blocks,
                        rot_mat=rot_mat,
                        raw_drawings=raw_drawings,
                    )
                    for vt in vec_tables:
                        if not any(_same_table_region(vt["bbox"], item["bbox"]) for item in found):
                            found.append(vt)
                        elif vt.get("hasMergedCells"):
                            found = [
                                vt if _same_table_region(vt["bbox"], item["bbox"]) else item
                                for item in found
                            ]

        page_spans = _spans(blocks)
        for grid in _from_blocks(blocks, precomputed_spans=page_spans):
            if not any(_same_table_region(grid["bbox"], item["bbox"]) for item in found + single_row_regions):
                found.append(grid)
        if flags.vector_tsr and page_spans:
            for bt in _extract_borderless_aligned_tables(page_spans, found + single_row_regions):
                if not any(_same_table_region(bt["bbox"], item["bbox"]) for item in found + single_row_regions):
                    found.append(bt)
        text_blocks = [block for block in blocks if block.get("norm")]
        if not found and len(text_blocks) >= 4:
            clip_rect = _multicolumn_text_clip_rect(blocks, precomputed_spans=page_spans)
            if clip_rect is not None:
                found = _from_finder(page, "text", rot_mat=rot_mat, clip=clip_rect)
        merged = _merge(found)
        if page_spans:
            for tbl in merged:
                if "cellFormulas" not in tbl:
                    _attach_missing_cell_formulas(tbl, page_spans)
        dedup_single = [
            region
            for region in single_row_regions
            if not any(_same_table_region(region["bbox"], tbl["bbox"]) for tbl in merged)
        ]
        return merged, dedup_single, ""
    except Exception as exc:
        return [], [], type(exc).__name__


def _attach_missing_cell_formulas(tbl: dict[str, Any], page_spans: list[dict[str, Any]]) -> None:
    """Populate `cellFormulas` on non-vector-topology tables (e.g. pymupdf-lines) from cell-clipped spans."""
    rows = tbl.get("rows") or []
    cboxes = tbl.get("cellBoxes") or []
    if not rows or not cboxes:
        return
    tbl_bb = tbl.get("bbox")
    if not tbl_bb or len(tbl_bb) < 4:
        return
    local_spans = [
        sp
        for sp in page_spans
        if sp.get("bbox")
        and len(sp["bbox"]) >= 4
        and tbl_bb[0] - 4.0 <= (float(sp["bbox"][0]) + float(sp["bbox"][2])) * 0.5 <= tbl_bb[2] + 4.0
        and tbl_bb[1] - 4.0 <= (float(sp["bbox"][1]) + float(sp["bbox"][3])) * 0.5 <= tbl_bb[3] + 4.0
    ]
    if not local_spans:
        return
    formulas_grid: list[list[dict[str, Any] | None]] = []
    any_formula = False
    for r_idx, row in enumerate(rows):
        row_boxes = cboxes[r_idx] if r_idx < len(cboxes) else []
        row_fms: list[dict[str, Any] | None] = []
        for c_idx in range(len(row)):
            cb = row_boxes[c_idx] if c_idx < len(row_boxes) else None
            if cb and len(cb) >= 4:
                c_sps = [
                    sp
                    for sp in local_spans
                    if float(cb[0]) - 2.0 <= (float(sp["bbox"][0]) + float(sp["bbox"][2])) * 0.5 <= float(cb[2]) + 2.0
                    and float(cb[1]) - 2.0 <= (float(sp["bbox"][1]) + float(sp["bbox"][3])) * 0.5 <= float(cb[3]) + 2.0
                ]
                if len(c_sps) >= 2:
                    f_ir = parse_cell_formula_ir(c_sps)
                    if f_ir.get("hasFormula"):
                        row_fms.append(f_ir)
                        any_formula = True
                        continue
            row_fms.append(None)
        formulas_grid.append(row_fms)
    if any_formula:
        tbl["cellFormulas"] = formulas_grid


def collect_page_tables(page: Any, blocks: list[dict[str, Any]], rot_mat: Any = None) -> tuple[list[dict[str, Any]], str]:
    tables, _single_row, err = collect_page_tables_with_continuations(page, blocks, rot_mat=rot_mat)
    return tables, err


def supplement_pdfplumber(data: bytes, pages: list[dict[str, Any]]) -> set[int]:
    """PyMuPDF 没建出表、但文字像表格时，再用 pdfplumber 补一次。返回实际补充到表的页码集合。"""
    updated_pages: set[int] = set()
    # Low-text / scanned pages never benefit from pdfplumber lattice detection; skip them to
    # avoid re-opening the PDF and paying ~1-2s on 50-120 page pure-image attachments.
    pending = [
        page
        for page in pages
        if not page.get("tables")
        and int(page.get("charCount") or 0) >= 40
        and _looks_tabular(page)
    ]
    if not pending:
        return updated_pages
    try:
        import pdfplumber
    except Exception as exc:
        for page in pending:
            page["tableError"] = page.get("tableError") or type(exc).__name__
        return updated_pages
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            for page in pending:
                index = int(page["pageNumber"]) - 1
                if index < 0 or index >= len(pdf.pages):
                    continue
                extracted = pdf.pages[index].find_tables() or []
                found: list[dict[str, Any]] = []
                for table in extracted:
                    rows = table.extract() or []
                    cell_boxes: list[list[list[float] | None]] = []
                    try:
                        raw_rows = getattr(table, "rows", None) or []
                        for r_obj in raw_rows:
                            r_cells = getattr(r_obj, "cells", None) or []
                            cell_boxes.append(
                                [_bbox_of(c) if c is not None else None for c in r_cells]
                            )
                    except Exception:
                        cell_boxes = []
                    item = _as_table(rows, _bbox_of(table.bbox) or [0, 0, 0, 0], cell_boxes, "pdfplumber")
                    if item and item["bbox"][2] > item["bbox"][0]:
                        found.append(item)
                merged = _merge(found)
                page["tables"] = merged
                if merged:
                    updated_pages.add(int(page["pageNumber"]))
    except Exception as exc:
        for page in pending:
            page["tableError"] = page.get("tableError") or type(exc).__name__
    return updated_pages


def _has_grid_drawings(drawings: list[dict[str, Any]]) -> bool:
    horiz = sum(
        1
        for d in drawings
        if (d["bbox"][2] - d["bbox"][0]) >= 40.0 and (d["bbox"][3] - d["bbox"][1]) <= 3.0
    )
    vert = sum(
        1
        for d in drawings
        if (d["bbox"][3] - d["bbox"][1]) >= 25.0 and (d["bbox"][2] - d["bbox"][0]) <= 3.0
    )
    return horiz >= 3 and vert >= 2


def _looks_tabular(page: dict[str, Any]) -> bool:
    blocks = page.get("blocks") or []
    spans = _spans(blocks)
    # Only count short cell-like numeric spans across >=2 distinct Y rows so narrative prose with numbers never triggers pdfplumber.
    year_ys: set[int] = set()
    amount_ys: set[int] = set()
    years = 0
    amounts = 0
    for span in spans:
        txt = str(span.get("text") or "").strip()
        if not txt or len(txt) > 24:
            continue
        bb = span.get("bbox")
        y_bucket = int(round(float(bb[1]) / 6.0)) if bb and len(bb) >= 4 else 0
        if year_key(txt):
            years += 1
            year_ys.add(y_bucket)
        if amount_key(txt):
            amounts += 1
            amount_ys.add(y_bucket)
    if years >= 2 and amounts >= 2 and len(year_ys) >= 2 and len(amount_ys) >= 2:
        return True
    if _has_grid_drawings(page.get("drawings") or []):
        return True
    if _from_blocks(blocks, precomputed_spans=spans):
        return True
    return False


def _column_name(table: dict[str, Any], index: int) -> str:
    header = table.get("header") or []
    if index < len(header) and normalize_text(header[index]):
        return str(header[index]).strip()
    return f"列{index + 1}"


def _match_columns(left: dict[str, Any], right: dict[str, Any]) -> tuple[list[tuple[int, int]], list[int], list[int], bool]:
    left_headers = [normalize_text(cell) for cell in left.get("header") or []]
    right_headers = [normalize_text(cell) for cell in right.get("header") or []]
    left_count = len(left["rows"][0])
    right_count = len(right["rows"][0])
    usable = any(left_headers) and any(right_headers)
    pairs: list[tuple[int, int]] = []
    if usable:
        used_right: set[int] = set()
        candidates: list[tuple[float, int, int]] = []
        for i, name in enumerate(left_headers):
            if not name:
                continue
            for j, other in enumerate(right_headers):
                if not other:
                    continue
                candidates.append((fuzz.ratio(name, other) / 100.0, i, j))
        for score, i, j in sorted(candidates, reverse=True):
            if score < 0.72 or i in {pair[0] for pair in pairs} or j in used_right:
                continue
            pairs.append((i, j))
            used_right.add(j)
    min_cols = min(left_count, right_count)
    min_header_matches = max(1, (min_cols + 1) // 2) if usable else min_cols
    if len(pairs) < min_header_matches:
        pairs = [(index, index) for index in range(min_cols)]
        order_changed = False
    else:
        paired_l = {pair[0] for pair in pairs}
        paired_r = {pair[1] for pair in pairs}
        rem_l = [idx for idx in range(left_count) if idx not in paired_l]
        rem_r = [idx for idx in range(right_count) if idx not in paired_r]
        # Only positionally pair leftover columns if headers were unnamed on at least one side.
        if rem_l and rem_r and len(rem_l) == len(rem_r):
            for li, rj in zip(rem_l, rem_r):
                if not left_headers[li] or not right_headers[rj]:
                    pairs.append((li, rj))
        ordered_pairs = sorted(pairs, key=lambda item: item[0])
        order_changed = [pair[1] for pair in ordered_pairs] != sorted(pair[1] for pair in ordered_pairs)
    paired_left = {i for i, _j in pairs}
    paired_right = {j for _i, j in pairs}
    return (
        pairs,
        [index for index in range(left_count) if index not in paired_left],
        [index for index in range(right_count) if index not in paired_right],
        order_changed,
    )


def _row_label(table: dict[str, Any], row: list[str], row_index: int) -> str:
    key_at = table.get("keyColumn")
    if key_at is not None and key_at < len(row):
        year = year_key(row[key_at])
        if year:
            return f"第{year}年"
        if normalize_text(row[key_at]):
            return row[key_at].strip()
    return f"第{row_index + 1}行"


def _row_similarity(left_row: list[str], right_row: list[str]) -> float:
    cols = min(len(left_row), len(right_row))
    if cols <= 0:
        return 0.0
    weighted = 0.0
    total_w = 0.0
    for c in range(cols):
        w = 1.5 if c == 0 and cols >= 2 else 1.0
        a = left_row[c]
        b = right_row[c]
        if _cells_equal(a, b):
            sim = 1.0
        else:
            na = normalize_text(a)
            nb = normalize_text(b)
            sim = (0.65 * fuzz.ratio(na, nb) / 100.0) if (na or nb) else 0.0
        weighted += w * sim
        total_w += w
    return weighted / total_w if total_w > 0 else 0.0


def _match_rows(left: dict[str, Any], right: dict[str, Any]) -> tuple[list[tuple[int, int]], list[int], list[int], bool]:
    left_rows = left["rows"]
    right_rows = right["rows"]
    left_keys = [_row_key(left, row, index) for index, row in enumerate(left_rows)]
    right_keys = [_row_key(right, row, index) for index, row in enumerate(right_rows)]
    keyed = (
        bool(left_keys)
        and all(not key.startswith("#") for key in left_keys + right_keys)
        and len(set(left_keys)) == len(left_keys)
        and len(set(right_keys)) == len(right_keys)
    )
    pairs: list[tuple[int, int]] = []
    used_left: set[int] = set()
    used_right: set[int] = set()
    if keyed:
        right_at = {key: index for index, key in enumerate(right_keys)}
        for index, key in enumerate(left_keys):
            found = right_at.get(key)
            if found is None or found in used_right:
                continue
            pairs.append((index, found))
            used_left.add(index)
            used_right.add(found)
    else:
        signatures: dict[str, list[int]] = {}
        for index, row in enumerate(right_rows):
            signatures.setdefault(_signature(row), []).append(index)
        for index, row in enumerate(left_rows):
            bucket = signatures.get(_signature(row)) or []
            if not bucket:
                continue
            found = bucket.pop(0)
            pairs.append((index, found))
            used_left.add(index)
            used_right.add(found)
        rem_l = [index for index in range(len(left_rows)) if index not in used_left]
        rem_r = [index for index in range(len(right_rows)) if index not in used_right]
        if rem_l and rem_r:
            import numpy as np
            from scipy.optimize import linear_sum_assignment

            # Pre-normalize all remaining row cells once before the O(R_l * R_r) matrix loop
            prep_l = [
                [(normalize_text(c), amount_key(c)) for c in left_rows[li]]
                for li in rem_l
            ]
            prep_r = [
                [(normalize_text(c), amount_key(c)) for c in right_rows[rj]]
                for rj in rem_r
            ]
            sim_mat = np.zeros((len(rem_l), len(rem_r)), dtype=np.float64)
            for ri, row_l in enumerate(prep_l):
                len_l = len(row_l)
                for ci, row_r in enumerate(prep_r):
                    cols = len_l if len_l < len(row_r) else len(row_r)
                    if cols <= 0:
                        continue
                    weighted = 0.0
                    total_w = 0.0
                    for c in range(cols):
                        w = 1.5 if (c == 0 and cols >= 2) else 1.0
                        na, ka = row_l[c]
                        nb, kb = row_r[c]
                        if na == nb or (ka is not None and kb is not None and ka == kb):
                            sim = 1.0
                        elif na or nb:
                            sim = 0.65 * fuzz.ratio(na, nb) / 100.0
                        else:
                            sim = 0.0
                        weighted += w * sim
                        total_w += w
                    sim_mat[ri, ci] = weighted / total_w if total_w > 0.0 else 0.0
            row_ind, col_ind = linear_sum_assignment(1.0 - sim_mat)
            for ri, ci in zip(row_ind.tolist(), col_ind.tolist()):
                if sim_mat[ri, ci] >= 0.50:
                    li = rem_l[ri]
                    rj = rem_r[ci]
                    pairs.append((li, rj))
                    used_left.add(li)
                    used_right.add(rj)
            pairs.sort(key=lambda item: item[0])

    paired_left = {i for i, _j in pairs}
    missing = [index for index in range(len(left_rows)) if index not in paired_left]
    added = [index for index in range(len(right_rows)) if index not in used_right]
    order_changed = [right for _left, right in pairs] != sorted(right for _left, right in pairs)
    return pairs, missing, added, order_changed and not missing and not added


def _row_key(table: dict[str, Any], row: list[str], index: int) -> str:
    key_at = table.get("keyColumn")
    if key_at is not None and key_at < len(row):
        year = year_key(row[key_at])
        if year:
            return f"year:{year}"
        text = normalize_text(row[key_at])
        if text:
            return f"key:{text}"
    return f"#{index}"


def _signature(row: list[str]) -> str:
    return "|".join(amount_key(cell) or normalize_text(cell) for cell in row)


def _cell_box(table: dict[str, Any], row_index: int, column_index: int) -> list[float] | None:
    boxes = table.get("cellBoxes") or []
    if row_index < len(boxes) and column_index < len(boxes[row_index]) and boxes[row_index][column_index]:
        return boxes[row_index][column_index]
    return table.get("bbox")


def _table_fingerprint(table: dict[str, Any]) -> str:
    header = "|".join(normalize_text(cell) for cell in table.get("header") or [])
    body = "||".join(_signature(row) for row in table["rows"])
    return f"{header}##{body}"


def _match_table_pair(left: dict[str, Any], right: dict[str, Any]) -> float:
    if _table_fingerprint(left) == _table_fingerprint(right):
        return 1.0
    scores: list[float] = []
    left_name = normalize_text(" ".join(left.get("header") or []))
    right_name = normalize_text(" ".join(right.get("header") or []))
    if left_name and right_name:
        scores.append(fuzz.token_sort_ratio(left_name, right_name) / 100.0)
    left_rows = {_signature(row) for row in left["rows"]}
    right_rows = {_signature(row) for row in right["rows"]}
    if left_rows and right_rows:
        scores.append(len(left_rows & right_rows) / len(left_rows | right_rows))
    left_years = {year_key(row[left["keyColumn"]]) for row in left["rows"] if left.get("keyColumn") is not None}
    right_years = {year_key(row[right["keyColumn"]]) for row in right["rows"] if right.get("keyColumn") is not None}
    left_years.discard(None)
    right_years.discard(None)
    if left_years and right_years:
        scores.append(len(left_years & right_years) / len(left_years | right_years))
    return max(scores) if scores else 0.0


def _tables_continuable(prev_tbl: dict[str, Any], next_tbl: dict[str, Any]) -> bool:
    if not prev_tbl.get("rows") or not next_tbl.get("rows"):
        return False
    if len(prev_tbl["rows"][0]) != len(next_tbl["rows"][0]):
        return False
    h1 = normalize_text(" ".join(prev_tbl.get("header") or []))
    h2 = normalize_text(" ".join(next_tbl.get("header") or []))
    if h1 and h2:
        return (fuzz.ratio(h1, h2) / 100.0) >= 0.85
    if prev_tbl.get("keyColumn") is not None:
        kc = prev_tbl["keyColumn"]
        if next_tbl.get("keyColumn") == kc or any(
            year_key(r[kc]) for r in next_tbl["rows"] if kc < len(r)
        ):
            return True
    return False


def _find_continuation_groups(
    pages_map: dict[int, dict[str, Any]],
    confident_pages: set[int],
) -> list[list[tuple[int, int, dict[str, Any]]]]:
    groups: list[list[tuple[int, int, dict[str, Any]]]] = []
    chain: list[tuple[int, int, dict[str, Any]]] = []
    for p_no in sorted(confident_pages):
        page = pages_map.get(p_no)
        if not page:
            continue
        tbls = list(page.get("tables") or [])
        if not tbls:
            if len(chain) >= 2:
                groups.append(chain)
            chain = []
            continue
        if chain and p_no == chain[-1][0] + 1 and _tables_continuable(chain[-1][2], tbls[0]):
            chain.append((p_no, 0, tbls[0]))
            if len(tbls) > 1:
                if len(chain) >= 2:
                    groups.append(chain)
                chain = [(p_no, len(tbls) - 1, tbls[-1])]
        else:
            if len(chain) >= 2:
                groups.append(chain)
            chain = [(p_no, len(tbls) - 1, tbls[-1])]
    if len(chain) >= 2:
        groups.append(chain)
    return groups


def _stitch_group(
    group: list[tuple[int, int, dict[str, Any]]],
    pages_map: dict[int, dict[str, Any]],
) -> dict[str, Any]:
    first = group[0][2]
    stitched_rows: list[list[str]] = []
    stitched_boxes: list[list[list[float] | None]] = []
    row_pages: list[int] = []
    row_sizes: list[tuple[float, float]] = []
    for p_no, _tid, tbl in group:
        pg = pages_map[p_no]
        pg_size = _page_size(pg)
        boxes = tbl.get("cellBoxes") or []
        for r_idx, row in enumerate(tbl["rows"]):
            stitched_rows.append(list(row))
            if r_idx < len(boxes):
                stitched_boxes.append(list(boxes[r_idx]))
            else:
                stitched_boxes.append([tbl.get("bbox")] * len(row))
            row_pages.append(p_no)
            row_sizes.append(pg_size)
    return {
        "bbox": first["bbox"],
        "header": list(first.get("header") or []),
        "rows": stitched_rows,
        "cellBoxes": stitched_boxes,
        "source": first.get("source") or "stitched",
        "keyColumn": _key_column(list(first.get("header") or []), stitched_rows),
        "hasMergedCells": any(bool(t.get("hasMergedCells")) for _p, _tid, t in group),
        "rowPages": row_pages,
        "rowPageSizes": row_sizes,
    }


def _table_has_preceding_body(page: dict[str, Any], table_bbox: list[float]) -> bool:
    """Return True if non-continuation prose/headings appear above table_bbox on the page."""
    top_y = float(table_bbox[1])
    page_h = float(page.get("height") or 842.0)
    if top_y <= max(145.0, 0.22 * page_h):
        return False
    for blk in page.get("blocks") or []:
        if blk.get("isChrome"):
            continue
        bb = blk.get("bbox")
        if not bb or float(bb[3]) >= top_y - 2.0:
            continue
        if float(bb[1]) < 0.05 * page_h:
            continue
        txt = normalize_text(str(blk.get("text") or ""))
        if not txt or len(txt) < 4:
            continue
        if re.fullmatch(r"(?:续表.*|（?续）?|表\d*续.*)", txt):
            continue
        return True
    return False


def _table_has_following_body(page: dict[str, Any], table_bbox: list[float]) -> bool:
    """Return True if substantive non-footnote prose sits below table_bbox on the page."""
    bot_y = float(table_bbox[3])
    page_h = float(page.get("height") or 842.0)
    for blk in page.get("blocks") or []:
        if blk.get("isChrome"):
            continue
        bb = blk.get("bbox")
        if not bb or float(bb[1]) <= bot_y + 4.0:
            continue
        if float(bb[3]) > 0.93 * page_h:
            continue
        txt = normalize_text(str(blk.get("text") or ""))
        if not txt or len(txt) < 4:
            continue
        raw = str(blk.get("text") or "").strip()
        if re.match(r"^第?\s*\d+\s*页", raw):
            continue
        if re.match(r"^(?:注[：:0-9]|说明[：:]|接下页|续下页|下页续)", txt):
            continue
        return True
    return False


def _can_stitch_fragment(
    prev_page: dict[str, Any],
    prev_lt: dict[str, Any],
    next_page: dict[str, Any],
    frag: dict[str, Any],
    *,
    is_single_row: bool,
) -> bool:
    prev_pno = int(prev_lt["pages"][-1])
    next_pno = int(next_page["pageNumber"])
    if next_pno != prev_pno + 1:
        return False
    if not prev_lt.get("rows") or not frag.get("rows"):
        return False
    prev_cols = len(prev_lt["rows"][0])
    next_cols = len(frag["rows"][0])
    if prev_cols != next_cols or prev_cols < 2:
        return False

    prev_tail_frag = prev_lt["fragments"][-1]
    if _table_has_following_body(prev_page, prev_tail_frag["bbox"]):
        return False

    page_h = float(next_page.get("height") or 842.0)
    top_band = max(160.0, 0.28 * page_h)
    if is_single_row:
        if not frag.get("nearPageTop") and float(frag["bbox"][1]) > top_band:
            return False
        return not _table_has_preceding_body(next_page, frag["bbox"])

    h1 = normalize_text(" ".join(prev_lt.get("header") or []))
    h2 = normalize_text(" ".join(frag.get("header") or []))
    if h1 and h2:
        # Repeated header on continuation page
        return (fuzz.ratio(h1, h2) / 100.0) >= 0.85

    if h1 and not h2:
        # Headless continuation on next page: require no unrelated intervening prose above
        if _table_has_preceding_body(next_page, frag["bbox"]):
            return False
        kc = prev_lt.get("keyColumn")
        if kc is not None and (
            frag.get("keyColumn") == kc
            or any(year_key(r[kc]) for r in frag["rows"] if kc < len(r))
        ):
            return True
        return float(frag["bbox"][1]) <= top_band
    return False


_UNIT_IN_HEADER_RE = re.compile(r"(?:[（(]\s*(万元|亿元|元|%|周岁|年|日|天|次|份|USD|CNY|RMB)\s*[）)]|单位[：:]\s*(万元|亿元|元|%))")
_PERCENT_CELL_RE = re.compile(r"^-?\d+(?:\.\d+)?%$")


def _infer_logical_table_ir_meta(
    header: list[str],
    rows: list[list[str]],
    cell_formulas: list[list[dict[str, Any] | None]],
    source: str,
    boundary_uncertain: bool,
) -> dict[str, Any]:
    """Enrich LogicalTable IR with hierarchical header paths, inferred column types/units, and confidence."""
    width = max(len(header), max((len(r) for r in rows), default=0))
    header_paths: list[list[str]] = []
    col_types: list[str] = []
    col_units: list[str] = []

    for c in range(width):
        h_raw = str(header[c]).strip() if c < len(header) else ""
        parts = [p.strip() for p in h_raw.split("/") if p.strip()]
        header_paths.append(parts if parts else ([h_raw] if h_raw else []))
        u_match = _UNIT_IN_HEADER_RE.search(h_raw)
        col_units.append(next((g for g in u_match.groups() if g), "") if u_match else "")

        col_vals = [str(r[c] or "").strip() for r in rows if c < len(r) and normalize_text(str(r[c] or ""))]
        col_fms = [
            cell_formulas[r_i][c]
            for r_i in range(len(cell_formulas))
            if c < len(cell_formulas[r_i]) and cell_formulas[r_i][c] is not None
        ]
        if col_fms:
            col_types.append("formula")
        elif col_vals:
            n_vals = len(col_vals)
            pct_hits = sum(1 for v in col_vals if _PERCENT_CELL_RE.fullmatch(normalize_text(v)))
            yr_hits = sum(1 for v in col_vals if year_key(v))
            amt_hits = sum(1 for v in col_vals if amount_key(v))
            if pct_hits >= max(1, int(0.5 * n_vals)):
                col_types.append("percent")
            elif ("年度" in h_raw or "year" in h_raw.lower()) and yr_hits >= max(1, int(0.5 * n_vals)):
                col_types.append("year")
            elif amt_hits >= max(1, int(0.5 * n_vals)):
                col_types.append("amount")
            else:
                col_types.append("text")
        else:
            col_types.append("text")

    base_conf = {
        "vector-topology": 0.95,
        "pymupdf-lines": 0.90,
        "vector-zebra": 0.86,
        "borderless-aligned": 0.85,
    }.get(source, 0.82)
    if boundary_uncertain:
        base_conf = min(base_conf, 0.65)
    return {
        "headerPaths": header_paths,
        "columnDataTypes": col_types,
        "columnUnits": col_units,
        "extractionConfidence": round(base_conf, 2),
    }


def build_logical_tables(
    pages: list[dict[str, Any]],
    *,
    allowed_pages: set[int] | None = None,
) -> list[dict[str, Any]]:
    """Build document-level logical tables by stitching repeated-header, headless, and 1-row continuations."""
    pages_by_no = {int(p["pageNumber"]): p for p in pages}
    logical_tables: list[dict[str, Any]] = []

    for page in sorted(pages, key=lambda p: int(p["pageNumber"])):
        pno = int(page["pageNumber"])
        if allowed_pages is not None and pno not in allowed_pages:
            continue
        pg_size = _page_size(page)

        frags: list[tuple[bool, int, dict[str, Any]]] = []
        for idx, sr in enumerate(page.get("singleRowTableRegions") or []):
            frags.append((True, idx, sr))
        for idx, tbl in enumerate(page.get("tables") or []):
            frags.append((False, idx, tbl))
        frags.sort(key=lambda item: (float(item[2]["bbox"][1]), float(item[2]["bbox"][0])))

        for f_pos, (is_sr, tidx, frag) in enumerate(frags):
            rows = [list(r) for r in (frag.get("rows") or [])]
            boxes = list(frag.get("cellBoxes") or [])
            frag_formulas = list(frag.get("cellFormulas") or [])
            width = max((len(r) for r in rows), default=0)
            stitched = False
            if f_pos == 0 and logical_tables:
                prev_lt = logical_tables[-1]
                prev_pg = pages_by_no.get(int(prev_lt["pages"][-1]))
                if prev_pg is not None and _can_stitch_fragment(prev_pg, prev_lt, page, frag, is_single_row=is_sr):
                    target_w = len(prev_lt["header"])
                    for r_idx, row in enumerate(rows):
                        padded_row = row + [""] * (target_w - len(row))
                        prev_lt["rows"].append(padded_row)
                        if r_idx < len(boxes) and boxes[r_idx]:
                            prev_lt["cellBoxes"].append(list(boxes[r_idx]))
                        else:
                            prev_lt["cellBoxes"].append([frag.get("bbox")] * len(padded_row))
                        if r_idx < len(frag_formulas) and frag_formulas[r_idx]:
                            f_row = list(frag_formulas[r_idx])
                            prev_lt["cellFormulas"].append(f_row + [None] * max(0, target_w - len(f_row)))
                        else:
                            prev_lt["cellFormulas"].append([None] * len(padded_row))
                        prev_lt["rowPages"].append(pno)
                        prev_lt["rowPageSizes"].append(pg_size)
                    prev_lt["fragments"].append(
                        {
                            "page": pno,
                            "tableIndex": tidx,
                            "isSingleRow": is_sr,
                            "bbox": list(frag["bbox"]),
                            "rowCount": len(rows),
                            "boundaryUncertain": bool(frag.get("boundaryUncertain")),
                        }
                    )
                    if pno not in prev_lt["pages"]:
                        prev_lt["pages"].append(pno)
                    prev_lt["hasMergedCells"] = bool(prev_lt.get("hasMergedCells") or frag.get("hasMergedCells"))
                    prev_lt["boundaryUncertain"] = bool(prev_lt.get("boundaryUncertain") or frag.get("boundaryUncertain"))
                    prev_lt["keyColumn"] = _key_column(prev_lt["header"], prev_lt["rows"])
                    prev_lt.update(
                        _infer_logical_table_ir_meta(
                            prev_lt["header"],
                            prev_lt["rows"],
                            prev_lt["cellFormulas"],
                            str(prev_lt.get("source") or "pymupdf-lines"),
                            bool(prev_lt.get("boundaryUncertain")),
                        )
                    )
                    stitched = True

            if stitched or is_sr:
                continue

            header = list(frag.get("header") or [""] * width)
            row_boxes: list[list[list[float] | None]] = []
            row_formulas: list[list[dict[str, Any] | None]] = []
            for r_idx, row in enumerate(rows):
                if r_idx < len(boxes) and boxes[r_idx]:
                    row_boxes.append(list(boxes[r_idx]))
                else:
                    row_boxes.append([frag.get("bbox")] * len(row))
                if r_idx < len(frag_formulas) and frag_formulas[r_idx]:
                    f_row = list(frag_formulas[r_idx])
                    row_formulas.append(f_row + [None] * max(0, len(row) - len(f_row)))
                else:
                    row_formulas.append([None] * len(row))
            src = str(frag.get("source") or "pymupdf-lines")
            b_unc = bool(frag.get("boundaryUncertain"))
            ir_meta = _infer_logical_table_ir_meta(header, rows, row_formulas, src, b_unc)
            logical_tables.append(
                {
                    "bbox": list(frag["bbox"]),
                    "header": header,
                    "rows": rows,
                    "cellBoxes": row_boxes,
                    "cellFormulas": row_formulas,
                    "source": src,
                    "keyColumn": _key_column(header, rows),
                    "hasMergedCells": bool(frag.get("hasMergedCells")),
                    "boundaryUncertain": b_unc,
                    "rowPages": [pno] * len(rows),
                    "rowPageSizes": [pg_size] * len(rows),
                    "pages": [pno],
                    "fragments": [
                        {
                            "page": pno,
                            "tableIndex": tidx,
                            "isSingleRow": False,
                            "bbox": list(frag["bbox"]),
                            "rowCount": len(rows),
                            "boundaryUncertain": b_unc,
                        }
                    ],
                    **ir_meta,
                }
            )
    return logical_tables


def diff_tables_with_audit(
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    old_map = {int(page["pageNumber"]): page for page in old_pages}
    new_map = {int(page["pageNumber"]): page for page in new_pages}
    confident_pairs = [
        pair for pair in pairs if pair["relation"] == "one_to_one" and pair.get("confident")
    ]
    pair_old_to_new = {int(p["oldPage"]): int(p["newPage"]) for p in confident_pairs}
    pair_new_to_old = {int(p["newPage"]): int(p["oldPage"]) for p in confident_pairs}

    all_old_logical = build_logical_tables(old_pages)
    all_new_logical = build_logical_tables(new_pages)
    use_logical_mode = (
        any(pair.get("relation") in {"split_candidate", "merge_candidate", "nm_reflow_group"} for pair in pairs)
        or any(page.get("singleRowTableRegions") for page in list(old_pages) + list(new_pages))
        or any(len(lt.get("pages") or []) > 1 for lt in all_old_logical + all_new_logical)
    )

    if use_logical_mode:
        eligible_old: set[int] = set()
        eligible_new: set[int] = set()
        for pair in pairs:
            rel = str(pair.get("relation") or "")
            if (rel == "one_to_one" and pair.get("confident")) or rel in {"split_candidate", "merge_candidate", "nm_reflow_group"}:
                for pno in pair.get("oldPages") or ([pair["oldPage"]] if pair.get("oldPage") is not None else []):
                    eligible_old.add(int(pno))
                for pno in pair.get("newPages") or ([pair["newPage"]] if pair.get("newPage") is not None else []):
                    eligible_new.add(int(pno))

        old_logical = [lt for lt in all_old_logical if set(lt["pages"]) & eligible_old]
        new_logical = [lt for lt in all_new_logical if set(lt["pages"]) & eligible_new]
        diffs: list[dict[str, Any]] = []
        verified_old_tables: set[tuple[int, int]] = set()
        verified_new_tables: set[tuple[int, int]] = set()
        verified_old_boxes: dict[int, list[list[float]]] = {}
        verified_new_boxes: dict[int, list[list[float]]] = {}
        matched_pairs_audit: list[dict[str, Any]] = []
        matched_old_idx: set[int] = set()
        matched_new_idx: set[int] = set()

        if old_logical and new_logical:
            import numpy as np
            from scipy.optimize import linear_sum_assignment

            no, nn = len(old_logical), len(new_logical)
            score_mat = np.full((no, nn), -1.0, dtype=np.float64)
            base_mat = np.zeros((no, nn), dtype=np.float64)
            for i, lt_o in enumerate(old_logical):
                expected_new = {pair_old_to_new[p] for p in lt_o["pages"] if p in pair_old_to_new}
                pos_o = i / float(max(1, no - 1)) if no > 1 else 0.0
                for j, lt_n in enumerate(new_logical):
                    base = _match_table_pair(lt_o, lt_n)
                    base_mat[i, j] = base
                    if base < 0.55:
                        continue
                    bonus = 0.0
                    if expected_new and (set(lt_n["pages"]) & expected_new):
                        bonus += 0.12
                    elif len(old_pages) >= 12 and abs(int(lt_o["pages"][0]) - int(lt_n["pages"][0])) > 6:
                        bonus -= 0.15
                    pos_n = j / float(max(1, nn - 1)) if nn > 1 else 0.0
                    bonus += 0.03 * (1.0 - abs(pos_o - pos_n))
                    score_mat[i, j] = base + bonus

            row_ind, col_ind = linear_sum_assignment(-score_mat)
            for ri, ci in zip(row_ind.tolist(), col_ind.tolist()):
                if base_mat[ri, ci] < 0.55 or score_mat[ri, ci] < 0.45:
                    continue
                matched_old_idx.add(ri)
                matched_new_idx.add(ci)
                lt_o = old_logical[ri]
                lt_n = new_logical[ci]
                o_lead = old_map[int(lt_o["pages"][0])]
                n_lead = new_map[int(lt_n["pages"][0])]
                one_diffs = _diff_one_table(o_lead, n_lead, lt_o, lt_n)
                is_cross = len(lt_o["pages"]) > 1 or len(lt_n["pages"]) > 1 or lt_o["pages"] != lt_n["pages"]
                for d in one_diffs:
                    if is_cross:
                        d.setdefault("evidence", {})["logicalTablePages"] = {
                            "oldPages": list(lt_o["pages"]),
                            "newPages": list(lt_n["pages"]),
                        }
                diffs.extend(one_diffs)

                o_row_counts = [int(f.get("rowCount") or 0) for f in lt_o["fragments"]]
                n_row_counts = [int(f.get("rowCount") or 0) for f in lt_n["fragments"]]
                if (
                    (len(lt_o["fragments"]) > 1 or len(lt_n["fragments"]) > 1)
                    and (len(lt_o["fragments"]) != len(lt_n["fragments"]) or o_row_counts != n_row_counts)
                    and not any(d["diffType"] == "table_data" for d in one_diffs)
                    and all(int(p) in pair_old_to_new for p in lt_o["pages"])
                    and all(int(p) in pair_new_to_old for p in lt_n["pages"])
                ):
                    matched_rows, _m, _a, _ro = _match_rows(lt_o, lt_n)
                    crossed = any(
                        pair_old_to_new.get(int(lt_o["rowPages"][li])) != int(lt_n["rowPages"][ri])
                        for li, ri in matched_rows
                    )
                    if crossed:
                        cont_boxes: list[dict[str, Any]] = []
                        old_by_p = {int(f["page"]): f["bbox"] for f in lt_o["fragments"] if f.get("bbox")}
                        new_by_p = {int(f["page"]): f["bbox"] for f in lt_n["fragments"] if f.get("bbox")}
                        for o_p, o_box in old_by_p.items():
                            n_p = pair_old_to_new.get(o_p)
                            if n_p is None:
                                continue
                            n_box = new_by_p.get(n_p)
                            cont_boxes.append(
                                {
                                    "oldPage": o_p,
                                    "newPage": n_p,
                                    "oldBBoxPdf": {"x0": o_box[0], "y0": o_box[1], "x1": o_box[2], "y1": o_box[3]},
                                    "newBBoxPdf": (
                                        {"x0": n_box[0], "y0": n_box[1], "x1": n_box[2], "y1": n_box[3]}
                                        if n_box
                                        else None
                                    ),
                                }
                            )
                        diffs.append(
                            _make(
                                "layout",
                                "low",
                                0.85,
                                True,
                                int(lt_o["pages"][0]),
                                int(lt_n["pages"][0]),
                                f"跨页续表 {len(lt_o['fragments'])} 页（{o_row_counts} 行）",
                                f"跨页续表 {len(lt_n['fragments'])} 页（{n_row_counts} 行）",
                                lt_o["fragments"][0]["bbox"],
                                lt_n["fragments"][0]["bbox"],
                                _page_size(o_lead),
                                _page_size(n_lead),
                                f"{lt_o['source']}-table",
                                {
                                    "kind": "table_pagination_shift",
                                    "explainedContinuationBoxes": cont_boxes,
                                },
                            )
                        )

                for frag in lt_o["fragments"]:
                    pno = int(frag["page"])
                    if not frag.get("isSingleRow"):
                        verified_old_tables.add((pno, int(frag["tableIndex"])))
                    if not frag.get("boundaryUncertain"):
                        verified_old_boxes.setdefault(pno, []).append(frag["bbox"])
                for frag in lt_n["fragments"]:
                    pno = int(frag["page"])
                    if not frag.get("isSingleRow"):
                        verified_new_tables.add((pno, int(frag["tableIndex"])))
                    if not frag.get("boundaryUncertain"):
                        verified_new_boxes.setdefault(pno, []).append(frag["bbox"])
                matched_pairs_audit.append(
                    {
                        "oldPages": list(lt_o["pages"]),
                        "newPages": list(lt_n["pages"]),
                        "rowsOld": len(lt_o["rows"]),
                        "rowsNew": len(lt_n["rows"]),
                        "cols": len(lt_o["rows"][0]) if lt_o["rows"] else 0,
                        "stitchedOld": len(lt_o["fragments"]) > 1,
                        "stitchedNew": len(lt_n["fragments"]) > 1,
                        "score": round(float(base_mat[ri, ci]), 4),
                        "diffCount": len(one_diffs),
                    }
                )

        # Unmatched logical tables emit missing/added_table and remain OUT of verified_*_tables
        for i, lt_o in enumerate(old_logical):
            if i in matched_old_idx:
                continue
            o_lead = old_map[int(lt_o["pages"][0])]
            n_target_p = pair_old_to_new.get(int(lt_o["pages"][0])) or int(lt_o["pages"][0])
            n_lead = new_map.get(n_target_p) or (new_pages[0] if new_pages else o_lead)
            diffs.append(_table_presence(o_lead, n_lead, lt_o, None, "missing_table"))

        for j, lt_n in enumerate(new_logical):
            if j in matched_new_idx:
                continue
            n_lead = new_map[int(lt_n["pages"][0])]
            o_target_p = pair_new_to_old.get(int(lt_n["pages"][0])) or int(lt_n["pages"][0])
            o_lead = old_map.get(o_target_p) or (old_pages[0] if old_pages else n_lead)
            diffs.append(_table_presence(o_lead, n_lead, None, lt_n, "added_table"))

        audit = {
            "logicalMode": True,
            "oldLogicalCount": len(old_logical),
            "newLogicalCount": len(new_logical),
            "matchedLogicalCount": len(matched_pairs_audit),
            "stitchedLogicalCount": sum(
                1 for item in matched_pairs_audit if item["stitchedOld"] or item["stitchedNew"]
            ),
            "matchedPairs": matched_pairs_audit,
            "verifiedOldTables": verified_old_tables,
            "verifiedNewTables": verified_new_tables,
            "verifiedOldBoxes": verified_old_boxes,
            "verifiedNewBoxes": verified_new_boxes,
        }
        return diffs, audit

    old_groups = _find_continuation_groups(old_map, set(pair_old_to_new.keys()))
    new_groups = _find_continuation_groups(new_map, set(pair_new_to_old.keys()))

    skip_old: set[tuple[int, int]] = set()
    skip_new: set[tuple[int, int]] = set()
    diffs = []
    verified_old_tables = set()
    verified_new_tables = set()
    verified_old_boxes = {}
    verified_new_boxes = {}

    def _run_stitched(o_grp, n_grp) -> None:
        o_stitch = _stitch_group(o_grp, old_map)
        n_stitch = _stitch_group(n_grp, new_map)
        for p_no, tid, tbl in o_grp:
            skip_old.add((p_no, tid))
            verified_old_tables.add((p_no, tid))
            if not tbl.get("boundaryUncertain") and tbl.get("bbox"):
                verified_old_boxes.setdefault(p_no, []).append(tbl["bbox"])
        for p_no, tid, tbl in n_grp:
            skip_new.add((p_no, tid))
            verified_new_tables.add((p_no, tid))
            if not tbl.get("boundaryUncertain") and tbl.get("bbox"):
                verified_new_boxes.setdefault(p_no, []).append(tbl["bbox"])
        o_lead = old_map[o_grp[0][0]]
        n_lead = new_map[n_grp[0][0]]
        stitched_diffs = _diff_one_table(o_lead, n_lead, o_stitch, n_stitch)
        diffs.extend(stitched_diffs)
        matched_rows, _m, _a, _ro = _match_rows(o_stitch, n_stitch)
        crossed = any(
            pair_old_to_new.get(o_stitch["rowPages"][li]) != n_stitch["rowPages"][ri]
            for li, ri in matched_rows
        )
        if crossed and not any(d["diffType"] == "table_data" for d in stitched_diffs):
            cont_boxes: list[dict[str, Any]] = []
            old_by_p = {p_no: tbl["bbox"] for p_no, _tid, tbl in o_grp if tbl.get("bbox")}
            new_by_p = {p_no: tbl["bbox"] for p_no, _tid, tbl in n_grp if tbl.get("bbox")}
            for o_p, o_box in old_by_p.items():
                n_p = pair_old_to_new.get(o_p)
                if n_p is None:
                    continue
                n_box = new_by_p.get(n_p)
                cont_boxes.append(
                    {
                        "oldPage": o_p,
                        "newPage": n_p,
                        "oldBBoxPdf": {"x0": o_box[0], "y0": o_box[1], "x1": o_box[2], "y1": o_box[3]},
                        "newBBoxPdf": (
                            {"x0": n_box[0], "y0": n_box[1], "x1": n_box[2], "y1": n_box[3]}
                            if n_box
                            else None
                        ),
                    }
                )
            diffs.append(
                _make(
                    "layout",
                    "low",
                    0.85,
                    True,
                    o_grp[0][0],
                    n_grp[0][0],
                    f"跨页续表 {len(o_grp)} 页（{[len(t['rows']) for _, _, t in o_grp]} 行）",
                    f"跨页续表 {len(n_grp)} 页（{[len(t['rows']) for _, _, t in n_grp]} 行）",
                    o_grp[0][2]["bbox"],
                    n_grp[0][2]["bbox"],
                    _page_size(o_lead),
                    _page_size(n_lead),
                    f"{o_stitch['source']}-table",
                    {
                        "kind": "table_pagination_shift",
                        "explainedContinuationBoxes": cont_boxes,
                    },
                )
            )

    matched_new_groups: set[int] = set()
    for o_grp in old_groups:
        mapped_new_pages = [pair_old_to_new[p] for p, _, _ in o_grp]
        target_idx = None
        for idx, n_grp in enumerate(new_groups):
            if idx in matched_new_groups:
                continue
            n_pages = {p for p, _, _ in n_grp}
            if set(mapped_new_pages) & n_pages:
                target_idx = idx
                break
        if target_idx is not None:
            n_grp = new_groups[target_idx]
            old_counts = [len(t["rows"]) for _, _, t in o_grp]
            new_counts = [len(t["rows"]) for _, _, t in n_grp]
            if len(o_grp) != len(n_grp) or old_counts != new_counts:
                matched_new_groups.add(target_idx)
                _run_stitched(o_grp, n_grp)

    for idx, n_grp in enumerate(new_groups):
        if idx in matched_new_groups:
            continue
        if any((pair_new_to_old[p], tid) in skip_old for p, tid, _ in n_grp):
            continue
        mapped_old_first = pair_new_to_old.get(n_grp[0][0])
        if mapped_old_first and mapped_old_first in old_map:
            o_tbls = list(old_map[mapped_old_first].get("tables") or [])
            if len(o_tbls) == 1 and _tables_continuable(o_tbls[0], n_grp[0][2]) and sum(len(t["rows"]) for _, _, t in n_grp) >= len(o_tbls[0]["rows"]):
                if (mapped_old_first, 0) not in skip_old:
                    _run_stitched([(mapped_old_first, 0, o_tbls[0])], n_grp)

    for pair in confident_pairs:
        old_no = int(pair["oldPage"])
        new_no = int(pair["newPage"])
        old_page = old_map[old_no]
        new_page = new_map[new_no]
        for tid, tbl in enumerate(old_page.get("tables") or []):
            verified_old_tables.add((old_no, tid))
            if not tbl.get("boundaryUncertain") and tbl.get("bbox"):
                verified_old_boxes.setdefault(old_no, []).append(tbl["bbox"])
        for tid, tbl in enumerate(new_page.get("tables") or []):
            verified_new_tables.add((new_no, tid))
            if not tbl.get("boundaryUncertain") and tbl.get("bbox"):
                verified_new_boxes.setdefault(new_no, []).append(tbl["bbox"])
        sl = {tid for p, tid in skip_old if p == old_no}
        sr = {tid for p, tid in skip_new if p == new_no}
        diffs.extend(_diff_page_tables(old_page, new_page, skip_left=sl, skip_right=sr))

    audit = {
        "logicalMode": False,
        "oldLogicalCount": sum(len(old_map[p].get("tables") or []) for p in pair_old_to_new),
        "newLogicalCount": sum(len(new_map[p].get("tables") or []) for p in pair_new_to_old),
        "matchedLogicalCount": len(verified_old_tables),
        "stitchedLogicalCount": 1 if (skip_old or skip_new) else 0,
        "matchedPairs": [],
        "verifiedOldTables": verified_old_tables,
        "verifiedNewTables": verified_new_tables,
        "verifiedOldBoxes": verified_old_boxes,
        "verifiedNewBoxes": verified_new_boxes,
    }
    return diffs, audit


def diff_tables(
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    diffs, _audit = diff_tables_with_audit(old_pages, new_pages, pairs)
    return diffs


def collect_table_coverage(
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
    *,
    verified_old_tables: set[tuple[int, int]] | None = None,
    verified_new_tables: set[tuple[int, int]] | None = None,
) -> tuple[str, list[dict[str, Any]], list[str]]:
    """Honest A1-1 + A3-2 table coverage accounting: only genuinely diffed/matched tables count as verified."""
    old_rel_by_page: dict[int, tuple[str, bool]] = {}
    new_rel_by_page: dict[int, tuple[str, bool]] = {}
    for pair in pairs:
        rel = str(pair.get("relation") or "uncertain")
        conf = bool(pair.get("confident"))
        for pno in pair.get("oldPages") or ([pair["oldPage"]] if pair.get("oldPage") is not None else []):
            old_rel_by_page[int(pno)] = (rel, conf)
        for pno in pair.get("newPages") or ([pair["newPage"]] if pair.get("newPage") is not None else []):
            new_rel_by_page[int(pno)] = (rel, conf)

    uninspected: list[dict[str, Any]] = []
    notes: list[str] = []
    total_tables = 0
    verified_tables = 0
    skipped_tables = 0
    error_pages = 0

    for side, pages, rel_map, verified_set in (
        ("old", old_pages, old_rel_by_page, verified_old_tables),
        ("new", new_pages, new_rel_by_page, verified_new_tables),
    ):
        for page in pages:
            pno = int(page["pageNumber"])
            tables = list(page.get("tables") or [])
            if page.get("tableError"):
                error_pages += 1
                uninspected.append(
                    {
                        "side": side,
                        "page": pno,
                        "module": "tables",
                        "reason": f"table_extract_error:{page['tableError']}",
                        "blocking": True,
                    }
                )
            if not tables:
                continue
            rel, conf = rel_map.get(pno, ("unpaired", False))
            for tidx, tbl in enumerate(tables):
                total_tables += 1
                is_verified = (rel == "one_to_one" and conf) or (
                    verified_set is not None and (pno, tidx) in verified_set
                )
                if is_verified:
                    verified_tables += 1
                    continue
                skipped_tables += 1
                blocking = rel in {"uncertain", "unreadable", "unpaired"}
                uninspected.append(
                    {
                        "side": side,
                        "page": pno,
                        "module": "tables",
                        "tableIndex": tidx,
                        "rowCount": len(tbl.get("rows") or []),
                        "bbox": tbl.get("bbox"),
                        "reason": f"table_unverified_on_{rel}_page",
                        "blocking": blocking,
                    }
                )

    if total_tables == 0 and error_pages == 0:
        return "not_present", uninspected, notes
    if error_pages > 0 and total_tables == 0:
        notes.append("表格提取失败，不能把表格区域当成已核对")
        return "failed", uninspected, notes
    if error_pages > 0:
        notes.append("部分页面表格提取异常，表格核验降级")
        return "degraded", uninspected, notes
    if skipped_tables > 0:
        notes.append(f"有 {skipped_tables}/{total_tables} 张逻辑表格落在非 1:1 确信配对页面，未完成逐格比对")
        if verified_tables == 0:
            return "skipped_by_mode", uninspected, notes
        return "partially_verified", uninspected, notes
    return "verified", uninspected, notes


def _diff_page_tables(
    old_page: dict[str, Any],
    new_page: dict[str, Any],
    *,
    skip_left: set[int] | None = None,
    skip_right: set[int] | None = None,
) -> list[dict[str, Any]]:
    left_all = list(old_page.get("tables") or [])
    right_all = list(new_page.get("tables") or [])
    sl = skip_left or set()
    sr = skip_right or set()
    left_indexed = [(i, t) for i, t in enumerate(left_all) if i not in sl]
    right_indexed = [(j, t) for j, t in enumerate(right_all) if j not in sr]
    candidates: list[tuple[float, int, int]] = []
    for li, (_, left) in enumerate(left_indexed):
        for rj, (_, right) in enumerate(right_indexed):
            score = _match_table_pair(left, right)
            if score >= 0.55:
                candidates.append((score, li, rj))
    candidates.sort(reverse=True)
    used_left: set[int] = set()
    used_right: set[int] = set()
    diffs: list[dict[str, Any]] = []
    for _score, li, rj in candidates:
        if li in used_left or rj in used_right:
            continue
        used_left.add(li)
        used_right.add(rj)
        diffs.extend(_diff_one_table(old_page, new_page, left_indexed[li][1], right_indexed[rj][1]))
    for li, (_, table) in enumerate(left_indexed):
        if li in used_left:
            continue
        diffs.append(_table_presence(old_page, new_page, table, None, "missing_table"))
    for rj, (_, table) in enumerate(right_indexed):
        if rj in used_right:
            continue
        diffs.append(_table_presence(old_page, new_page, None, table, "added_table"))
    return diffs


def _row_ctx(table: dict[str, Any], row_index: int, fallback_page: dict[str, Any]) -> tuple[int, tuple[float, float]]:
    row_pages = table.get("rowPages")
    row_sizes = table.get("rowPageSizes")
    if row_pages and 0 <= row_index < len(row_pages):
        sz = row_sizes[row_index] if (row_sizes and row_index < len(row_sizes)) else _page_size(fallback_page)
        return int(row_pages[row_index]), sz
    return int(fallback_page["pageNumber"]), _page_size(fallback_page)


def _page_size(page: dict[str, Any]) -> tuple[float, float]:
    return (float(page["width"]), float(page["height"]))


def _table_presence(old_page, new_page, left, right, kind: str) -> dict[str, Any]:
    table = left or right
    text = " | ".join(cell for row in table["rows"][:8] for cell in row if cell).strip()
    if not text:
        text = f"空白表格（{len(table.get('rows') or [])} 行）"
    return _make(
        "table_data",
        "high",
        0.84,
        True,
        old_page["pageNumber"],
        new_page["pageNumber"],
        text if kind == "missing_table" else "",
        text if kind == "added_table" else "",
        table["bbox"] if left else None,
        table["bbox"] if right else None,
        _page_size(old_page),
        _page_size(new_page),
        f"{table['source']}-table",
        {"kind": kind, "source": table["source"], "header": table.get("header") or []},
    )


def _diff_one_table(old_page, new_page, left: dict[str, Any], right: dict[str, Any]) -> list[dict[str, Any]]:
    diffs: list[dict[str, Any]] = []
    method = f"{left['source']}-table"
    columns, missing_cols, added_cols, column_order = _match_columns(left, right)
    rows, missing_rows, added_rows, row_order = _match_rows(left, right)
    old_size = _page_size(old_page)
    new_size = _page_size(new_page)
    key_columns = {left.get("keyColumn"), right.get("keyColumn")}

    for index in missing_cols:
        diffs.append(
            _make(
                "table_data",
                "medium",
                0.8,
                True,
                old_page["pageNumber"],
                new_page["pageNumber"],
                _column_name(left, index),
                "",
                left["bbox"],
                right["bbox"],
                old_size,
                new_size,
                method,
                {"kind": "missing_column", "column": _column_name(left, index), "source": left["source"]},
            )
        )
    for index in added_cols:
        diffs.append(
            _make(
                "table_data",
                "medium",
                0.8,
                True,
                old_page["pageNumber"],
                new_page["pageNumber"],
                "",
                _column_name(right, index),
                left["bbox"],
                right["bbox"],
                old_size,
                new_size,
                method,
                {"kind": "added_column", "column": _column_name(right, index), "source": right["source"]},
            )
        )
    if column_order and not missing_cols and not added_cols:
        diffs.append(
            _make(
                "layout",
                "low",
                0.86,
                True,
                old_page["pageNumber"],
                new_page["pageNumber"],
                " | ".join(_column_name(left, i) for i, _j in sorted(columns)),
                " | ".join(_column_name(right, j) for _i, j in sorted(columns, key=lambda item: item[1])),
                left["bbox"],
                right["bbox"],
                old_size,
                new_size,
                method,
                {"kind": "column_order", "source": left["source"], "note": "列顺序变化。单元格数值另按列名比较。"},
            )
        )

    for index in missing_rows:
        row = left["rows"][index]
        label = _row_label(left, row, index)
        r_page, r_size = _row_ctx(left, index, old_page)
        row_boxes = [_cell_box(left, index, c) for c in range(len(row))]
        row_boxes = [b for b in row_boxes if b and len(b) >= 4]
        row_bbox = (
            [
                min(b[0] for b in row_boxes),
                min(b[1] for b in row_boxes),
                max(b[2] for b in row_boxes),
                max(b[3] for b in row_boxes),
            ]
            if row_boxes
            else _cell_box(left, index, left.get("keyColumn") or 0)
        )
        diffs.append(
            _make(
                "table_data",
                "high",
                0.9,
                True,
                r_page,
                new_page["pageNumber"],
                f"{label}：" + " | ".join(cell for cell in row if cell),
                "",
                row_bbox,
                None,
                r_size,
                new_size,
                method,
                {"kind": "missing_row", "row": label, "year": year_key(row[left["keyColumn"]]) if left.get("keyColumn") is not None else None, "source": left["source"]},
            )
        )
    for index in added_rows:
        row = right["rows"][index]
        label = _row_label(right, row, index)
        r_page, r_size = _row_ctx(right, index, new_page)
        row_boxes = [_cell_box(right, index, c) for c in range(len(row))]
        row_boxes = [b for b in row_boxes if b and len(b) >= 4]
        row_bbox = (
            [
                min(b[0] for b in row_boxes),
                min(b[1] for b in row_boxes),
                max(b[2] for b in row_boxes),
                max(b[3] for b in row_boxes),
            ]
            if row_boxes
            else _cell_box(right, index, right.get("keyColumn") or 0)
        )
        diffs.append(
            _make(
                "table_data",
                "high",
                0.9,
                True,
                old_page["pageNumber"],
                r_page,
                "",
                f"{label}：" + " | ".join(cell for cell in row if cell),
                None,
                row_bbox,
                old_size,
                r_size,
                method,
                {"kind": "added_row", "row": label, "year": year_key(row[right["keyColumn"]]) if right.get("keyColumn") is not None else None, "source": right["source"]},
            )
        )
    if row_order:
        diffs.append(
            _make(
                "layout",
                "low",
                0.84,
                True,
                old_page["pageNumber"],
                new_page["pageNumber"],
                " / ".join(_row_label(left, left["rows"][i], i) for i, _j in rows),
                " / ".join(_row_label(right, right["rows"][j], j) for _i, j in rows),
                left["bbox"],
                right["bbox"],
                old_size,
                new_size,
                method,
                {"kind": "row_order", "source": left["source"], "note": "行顺序变化。年度数据已按保单年度对齐，不按行号硬比。"},
            )
        )

    # P0-1: Always compare paired column headers so header unit/title mutations (e.g. 元 -> 万元) are never silently missed.
    left_headers = list(left.get("header") or [])
    right_headers = list(right.get("header") or [])
    if left_headers and right_headers:
        for left_col, right_col in columns:
            if left_col >= len(left_headers) or right_col >= len(right_headers):
                continue
            lh_raw = str(left_headers[left_col] or "").strip()
            rh_raw = str(right_headers[right_col] or "").strip()
            if not lh_raw and not rh_raw:
                continue
            if _cells_equal(lh_raw, rh_raw):
                continue
            lh_box = left.get("bbox")
            rh_box = right.get("bbox")
            # Narrow header highlight box to top band of table when full bbox is available.
            if lh_box and len(lh_box) >= 4:
                lh_box = [lh_box[0], lh_box[1], lh_box[2], min(lh_box[3], lh_box[1] + 42.0)]
            if rh_box and len(rh_box) >= 4:
                rh_box = [rh_box[0], rh_box[1], rh_box[2], min(rh_box[3], rh_box[1] + 42.0)]
            diffs.append(
                _make(
                    "table_data",
                    "high",
                    0.94,
                    True,
                    old_page["pageNumber"],
                    new_page["pageNumber"],
                    f"表头 / 列{left_col + 1}：{lh_raw}",
                    f"表头 / 列{right_col + 1}：{rh_raw}",
                    lh_box,
                    rh_box,
                    old_size,
                    new_size,
                    method,
                    {
                        "kind": "header_change",
                        "column": lh_raw or rh_raw or f"列{left_col + 1}",
                        "oldRaw": lh_raw,
                        "newRaw": rh_raw,
                        "source": left["source"],
                    },
                )
            )

    def _cell_formula(tbl: dict[str, Any], r_idx: int, c_idx: int) -> dict[str, Any] | None:
        grid = tbl.get("cellFormulas")
        if not grid or r_idx >= len(grid):
            return None
        row_f = grid[r_idx]
        if not row_f or c_idx >= len(row_f):
            return None
        return row_f[c_idx]

    for left_index, right_index in rows:
        o_page, o_size = _row_ctx(left, left_index, old_page)
        n_page, n_size = _row_ctx(right, right_index, new_page)
        for left_col, right_col in columns:
            old_value = left["rows"][left_index][left_col]
            new_value = right["rows"][right_index][right_col]
            old_formula = _cell_formula(left, left_index, left_col)
            new_formula = _cell_formula(right, right_index, right_col)
            if left_col in key_columns and right_col in key_columns and left.get("keyColumn") == left_col:
                # P0-2: Only skip key column when keys actually represent the same year/key;
                # never suppress key-column edits when Hungarian fallback paired different keys.
                old_yk = year_key(old_value)
                new_yk = year_key(new_value)
                if old_yk and new_yk and old_yk == new_yk:
                    continue
                if _cells_equal(old_value, new_value):
                    continue

            # Formula IR structural check (AUD-P1-05): catches superscript power -> inline baseline
            # multiplication degradation, subscript shift, fraction change, or complex 2D math.
            if (old_formula and old_formula.get("complexMath")) or (new_formula and new_formula.get("complexMath")):
                label = _row_label(left, left["rows"][left_index], left_index)
                column = _column_name(left, left_col)
                diffs.append(
                    _make(
                        "undetermined",
                        "high",
                        0.6,
                        True,
                        o_page,
                        n_page,
                        f"{label} / {column}：{old_value}",
                        f"{label} / {column}：{new_value}",
                        _cell_box(left, left_index, left_col),
                        _cell_box(right, right_index, right_col),
                        o_size,
                        n_size,
                        method,
                        {
                            "kind": "complex_formula_needs_review",
                            "row": label,
                            "column": column,
                            "oldFormula": old_formula,
                            "newFormula": new_formula,
                            "source": left["source"],
                        },
                    )
                )
                continue

            if _cells_equal(old_value, new_value):
                if (old_formula and old_formula.get("hasFormula")) or (new_formula and new_formula.get("hasFormula")):
                    old_canon = str((old_formula or {}).get("canonical") or _norm_formula_piece(old_value))
                    new_canon = str((new_formula or {}).get("canonical") or _norm_formula_piece(new_value))
                    if old_canon != new_canon:
                        label = _row_label(left, left["rows"][left_index], left_index)
                        column = _column_name(left, left_col)
                        diffs.append(
                            _make(
                                "table_data",
                                "high",
                                0.95,
                                True,
                                o_page,
                                n_page,
                                f"{label} / {column}：{old_canon}",
                                f"{label} / {column}：{new_canon}",
                                _cell_box(left, left_index, left_col),
                                _cell_box(right, right_index, right_col),
                                o_size,
                                n_size,
                                method,
                                {
                                    "kind": "formula_structure_change",
                                    "row": label,
                                    "column": column,
                                    "oldRaw": old_value,
                                    "newRaw": new_value,
                                    "oldFormulaCanonical": old_canon,
                                    "newFormulaCanonical": new_canon,
                                    "source": left["source"],
                                },
                            )
                        )
                continue
            label = _row_label(left, left["rows"][left_index], left_index)
            column = _column_name(left, left_col)
            year = None
            if left.get("keyColumn") is not None:
                year = year_key(left["rows"][left_index][left["keyColumn"]])
            numeric = amount_key(old_value) or amount_key(new_value)
            ev_payload: dict[str, Any] = {
                "kind": "cell",
                "row": label,
                "column": column,
                "year": year,
                "oldRaw": old_value,
                "newRaw": new_value,
                "source": left["source"],
            }
            if old_formula and old_formula.get("hasFormula"):
                ev_payload["oldFormulaCanonical"] = old_formula.get("canonical")
            if new_formula and new_formula.get("hasFormula"):
                ev_payload["newFormulaCanonical"] = new_formula.get("canonical")
            diffs.append(
                _make(
                    "table_data",
                    "high" if numeric or year or old_formula or new_formula else "medium",
                    0.92,
                    True,
                    o_page,
                    n_page,
                    f"{label} / {column}：{old_value}",
                    f"{label} / {column}：{new_value}",
                    _cell_box(left, left_index, left_col),
                    _cell_box(right, right_index, right_col),
                    o_size,
                    n_size,
                    method,
                    ev_payload,
                )
            )
    return diffs

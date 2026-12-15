"""CSV / TSV Tabular Structured Data Comparison Sub-Engine (`csv_v1` inside `structured_v1`).

Guarantees:
- Encoding detection + delimiter detection (`,`, `\t`, `;`, `|`, or user override).
- Proper RFC 4180 quote/escape/multiline field handling via stdlib `csv.reader`.
- **Strict string fidelity**: NEVER silently coerces strings to numbers (preserves
  leading zeros `"00123"`, decimal precision `"1.20"`, empty `""` vs whitespace `" "`).
- Compares headers/columns (added, removed, reordered), rows (`positional` or
  user-specified single/composite `primaryKey`), duplicate primary keys (Fail-Closed),
  and cell-level diffs with exact `csv_cell` locations (`rowIndex`, `columnName`, `recordKey`).
- Bounded row cap (`MAX_CSV_ROWS = 50000`) with honest `partial` coverage if exceeded.
"""

from __future__ import annotations

import csv
import io
import re
from typing import Any

from app.services.compare_engines.base_native import (
    Provenance,
    UnifiedCoverageLedger,
    UnifiedDifference,
    UnifiedEvidence,
    UnifiedLocation,
    deterministic_confidence,
    make_diff_id,
)
from app.services.compare_engines.text_common import compute_line_diff, decode_text_bytes

MAX_CSV_ROWS = 50000
MAX_PREVIEW_ROWS = 500
CANDIDATE_DELIMITERS = (",", "\t", ";", "|")
_PLAIN_NEGATIVE_NUM_RE = re.compile(r"^-\s*\d+(?:,\d{3})*(?:\.\d+)?%?$")


def _is_formula_injection_cell(val: str) -> bool:
    """Detect spreadsheet formula-injection payloads (DDE / Excel / Calc formulas)."""
    if not val:
        return False
    stripped = val.lstrip(" \t\r\n")
    if not stripped:
        return False
    first = stripped[0]
    if first in {"=", "+", "@"}:
        return True
    if first == "-" and not _PLAIN_NEGATIVE_NUM_RE.fullmatch(stripped):
        return True
    return False


def _disambiguate_headers(raw_headers: list[str]) -> tuple[list[str], list[dict[str, Any]]]:
    """Ensure duplicate CSV column names remain addressable without silent overwrite."""
    seen: dict[str, int] = {}
    unique: list[str] = []
    dups: list[dict[str, Any]] = []
    for idx, col in enumerate(raw_headers):
        cnt = seen.get(col, 0) + 1
        seen[col] = cnt
        if cnt == 1:
            unique.append(col)
        else:
            alias = f"{col}#{cnt}"
            unique.append(alias)
            dups.append({"column": col, "alias": alias, "colIndex": idx + 1})
    return unique, dups


def _detect_delimiter(text: str, explicit: str | None = None) -> str:
    if explicit and explicit in {",", "\t", ";", "|", "\\t"}:
        return "\t" if explicit == "\\t" else explicit
    sample = "\n".join(text.splitlines()[:25])
    if not sample.strip():
        return ","
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|")
        if dialect.delimiter in CANDIDATE_DELIMITERS:
            return dialect.delimiter
    except csv.Error:
        pass
    # Frequency fallback on first non-empty line
    first = next((ln for ln in sample.splitlines() if ln.strip()), "")
    best = max(CANDIDATE_DELIMITERS, key=lambda d: first.count(d))
    return best if first.count(best) > 0 else ","


def _parse_csv_rows(text: str, delimiter: str) -> tuple[list[list[str]], bool, str | None]:
    """Parse CSV preserving verbatim strings and bounded to MAX_CSV_ROWS + 1."""
    rows: list[list[str]] = []
    truncated = False
    try:
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, quotechar='"')
        for idx, row in enumerate(reader):
            if idx > MAX_CSV_ROWS:
                truncated = True
                break
            rows.append(row)
        return rows, truncated, None
    except csv.Error as exc:
        return rows, truncated, f"CSV 解析错误：{exc}"


def compare_csv_bytes(
    *,
    baseline_bytes: bytes,
    target_bytes: bytes,
    options: dict[str, Any],
    engine_id: str,
    engine_version: str,
) -> dict[str, Any]:
    """Compare two CSV/TSV files with header, row, primary-key, and cell-level diffing."""
    dec_a = decode_text_bytes(baseline_bytes)
    dec_b = decode_text_bytes(target_bytes)
    raw_diff = compute_line_diff(dec_a.text, dec_b.text, detect_moves=False)

    explicit_delim = options.get("delimiter")
    delim_a = _detect_delimiter(dec_a.text, explicit_delim)
    delim_b = _detect_delimiter(dec_b.text, explicit_delim)
    has_header = bool(options.get("hasHeader", True))
    ignore_col_order = bool(options.get("ignoreColumnOrder", False))
    trim_cells = bool(options.get("trimWhitespace", False))
    pk_raw = str(options.get("primaryKey") or "").strip()
    primary_keys = [k.strip() for k in pk_raw.split(",") if k.strip()] if pk_raw else []

    rows_a, trunc_a, err_a = _parse_csv_rows(dec_a.text, delim_a)
    rows_b, trunc_b, err_b = _parse_csv_rows(dec_b.text, delim_b)

    differences: list[UnifiedDifference] = []
    uninspected: list[dict[str, Any]] = []
    limitations: list[str] = list(dec_a.warnings) + list(dec_b.warnings)
    seq = 0

    def _add_diff(
        *,
        category: str,
        change_type: str,
        severity: str,
        title: str,
        description: str,
        old_val: str,
        new_val: str,
        row_index: int | None = None,
        column_name: str | None = None,
        record_key: str | None = None,
        side: str = "both",
        detector: str = "csv_cell_diff",
    ) -> None:
        nonlocal seq
        seq += 1
        did = make_diff_id("csv", seq, f"{row_index}:{column_name}:{record_key}:{change_type}")
        differences.append(
            UnifiedDifference(
                diffId=did,
                category=category,
                changeType=change_type,
                severity=severity,
                title=title,
                description=description,
                baselineValue=old_val[:800],
                targetValue=new_val[:800],
                location=UnifiedLocation(
                    side=side,
                    locationType="csv_cell" if (row_index is not None or column_name is not None) else "document",
                    rowIndex=row_index,
                    columnName=column_name,
                    recordKey=record_key,
                    regionLabel=f"行 {row_index or '-'} / 列 {column_name or '-'}" + (f" (PK={record_key})" if record_key else ""),
                ),
                provenance=Provenance(engineId=engine_id, engineVersion=engine_version, detector=detector, channel="structured_data"),
                confidence=deterministic_confidence(),
                evidences=[
                    UnifiedEvidence(
                        evidenceId=f"ev-{did}",
                        evidenceType="object_ref",
                        detector=detector,
                        summary=description,
                        baselineSnippet=old_val[:500] or None,
                        targetSnippet=new_val[:500] or None,
                        metadata={"rowIndex": row_index, "columnName": column_name, "recordKey": record_key},
                    )
                ],
                extension={"rowIndex": row_index, "columnName": column_name, "recordKey": record_key},
            )
        )

    if err_a:
        uninspected.append({"side": "baseline", "reason": "csv_parse_error", "detail": err_a})
        _add_diff(category="syntax", change_type="parse_error", severity="critical", title="基准 CSV 解析失败", description=err_a, old_val=dec_a.text[:300], new_val="", side="baseline", detector="csv_parser")
    if err_b:
        uninspected.append({"side": "target", "reason": "csv_parse_error", "detail": err_b})
        _add_diff(category="syntax", change_type="parse_error", severity="critical", title="目标 CSV 解析失败", description=err_b, old_val="", new_val=dec_b.text[:300], side="target", detector="csv_parser")

    if delim_a != delim_b and not explicit_delim:
        _add_diff(
            category="formatting",
            change_type="modified",
            severity="low",
            title="CSV 分隔符差异",
            description=f"基准分隔符为 {repr(delim_a)}，目标分隔符为 {repr(delim_b)}",
            old_val=repr(delim_a),
            new_val=repr(delim_b),
            detector="csv_delimiter_diff",
        )

    if dec_a.hadDecodeErrors:
        uninspected.append({"side": "baseline", "reason": "encoding_decode_lossy", "detail": "基准 CSV 存在编码替换字符"})
    if dec_b.hadDecodeErrors:
        uninspected.append({"side": "target", "reason": "encoding_decode_lossy", "detail": "目标 CSV 存在编码替换字符"})

    headers_a: list[str] = []
    headers_b: list[str] = []
    data_a: list[list[str]] = []
    data_b: list[list[str]] = []
    preview_rows: list[dict[str, Any]] = []
    dup_pk_detected = False
    dup_header_detected = False
    formula_cells: list[dict[str, Any]] = []

    if not err_a and not err_b:
        if has_header:
            raw_headers_a = rows_a[0] if rows_a else []
            raw_headers_b = rows_b[0] if rows_b else []
            headers_a, dup_hdrs_a = _disambiguate_headers(raw_headers_a)
            headers_b, dup_hdrs_b = _disambiguate_headers(raw_headers_b)
            data_a = rows_a[1:] if len(rows_a) > 1 else []
            data_b = rows_b[1:] if len(rows_b) > 1 else []
            for side_key, side_lbl, dups in (("baseline", "基准", dup_hdrs_a), ("target", "目标", dup_hdrs_b)):
                for d in dups:
                    dup_header_detected = True
                    _add_diff(
                        category="integrity",
                        change_type="duplicate_header",
                        severity="high",
                        title=f"{side_lbl} CSV 存在重复列名：`{d['column']}`",
                        description=f"表头第 {d['colIndex']} 列重复定义 `{d['column']}`（已映射为 `{d['alias']}` 避免覆盖），请复核",
                        old_val=d["column"] if side_key == "baseline" else "",
                        new_val=d["column"] if side_key == "target" else "",
                        row_index=1,
                        column_name=d["alias"],
                        side=side_key,
                        detector="csv_header_integrity",
                    )
        else:
            max_cols_a = max((len(r) for r in rows_a), default=0)
            max_cols_b = max((len(r) for r in rows_b), default=0)
            headers_a = [f"col_{i + 1}" for i in range(max_cols_a)]
            headers_b = [f"col_{i + 1}" for i in range(max_cols_b)]
            data_a = rows_a
            data_b = rows_b

        # Detect ragged rows with extra columns beyond declared header count
        row_base_num = 2 if has_header else 1
        for side_key, side_lbl, d_rows, hdrs in (
            ("baseline", "基准", data_a, headers_a),
            ("target", "目标", data_b, headers_b),
        ):
            expected_cols = len(hdrs)
            for idx_r, r in enumerate(d_rows):
                r_num = idx_r + row_base_num
                if expected_cols > 0 and len(r) > expected_cols:
                    extra_vals = r[expected_cols:]
                    _add_diff(
                        category="structure",
                        change_type="ragged_row",
                        severity="high",
                        title=f"{side_lbl} CSV 第 {r_num} 行存在超出表头的溢出列（+{len(extra_vals)} 列）",
                        description=f"表头声明 {expected_cols} 列，第 {r_num} 行实际包含 {len(r)} 列，溢出内容：{', '.join(extra_vals[:5])}",
                        old_val=" | ".join(extra_vals) if side_key == "baseline" else "",
                        new_val=" | ".join(extra_vals) if side_key == "target" else "",
                        row_index=r_num,
                        column_name=f"_extra_col_{expected_cols + 1}",
                        side=side_key,
                        detector="csv_ragged_row_guard",
                    )
                for c_idx, cell_val in enumerate(r):
                    if _is_formula_injection_cell(cell_val):
                        col_lbl = hdrs[c_idx] if c_idx < len(hdrs) else f"_extra_col_{c_idx + 1}"
                        formula_cells.append({"side": side_key, "row": r_num, "column": col_lbl, "value": cell_val[:120]})

        if formula_cells:
            sample_f = formula_cells[0]
            _add_diff(
                category="security",
                change_type="formula_risk",
                severity="medium",
                title=f"检测到疑似电子表格公式注入内容（共 {len(formula_cells)} 处）",
                description=f"例如 {sample_f['side']} 第 {sample_f['row']} 行列 `{sample_f['column']}` 包含以公式前缀开头的单元格 `{sample_f['value']}`；导出至 Excel/Calc 前请注意转义",
                old_val=sample_f["value"] if sample_f["side"] == "baseline" else "",
                new_val=sample_f["value"] if sample_f["side"] == "target" else "",
                row_index=sample_f["row"],
                column_name=sample_f["column"],
                side=sample_f["side"],
                detector="csv_formula_guard",
            )

        # Header / Column diffs
        set_a = set(headers_a)
        set_b = set(headers_b)
        for col in headers_a:
            if col not in set_b:
                _add_diff(
                    category="schema",
                    change_type="removed",
                    severity="high",
                    title=f"删除列：`{col}`",
                    description=f"目标 CSV 表头中缺失列 `{col}`",
                    old_val=col,
                    new_val="",
                    row_index=1,
                    column_name=col,
                    side="baseline",
                    detector="csv_header_diff",
                )
        for col in headers_b:
            if col not in set_a:
                _add_diff(
                    category="schema",
                    change_type="added",
                    severity="high",
                    title=f"新增列：`{col}`",
                    description=f"目标 CSV 表头中新增列 `{col}`",
                    old_val="",
                    new_val=col,
                    row_index=1,
                    column_name=col,
                    side="target",
                    detector="csv_header_diff",
                )

        common_a = [c for c in headers_a if c in set_b]
        common_b = [c for c in headers_b if c in set_a]
        if not ignore_col_order and common_a != common_b:
            _add_diff(
                category="order",
                change_type="reordered",
                severity="low",
                title="表头列顺序变更",
                description=f"公共列顺序由 {common_a} 变为 {common_b}",
                old_val=", ".join(common_a),
                new_val=", ".join(common_b),
                row_index=1,
                detector="csv_header_diff",
            )

        all_columns = list(headers_a) + [c for c in headers_b if c not in set_a]
        idx_map_a = {c: i for i, c in enumerate(headers_a)}
        idx_map_b = {c: i for i, c in enumerate(headers_b)}

        def _row_to_dict(row: list[str], idx_map: dict[str, int]) -> dict[str, str]:
            out: dict[str, str] = {}
            for col, cidx in idx_map.items():
                val = row[cidx] if cidx < len(row) else ""
                out[col] = val.strip() if trim_cells else val
            return out

        use_pk = bool(primary_keys) and all(pk in idx_map_a and pk in idx_map_b for pk in primary_keys)
        if primary_keys and not use_pk:
            limitations.append(f"指定主键 {primary_keys} 未同时存在于双方表头，已降级为按行号顺序比对")

        if use_pk:
            map_a: dict[str, tuple[int, dict[str, str]]] = {}
            map_b: dict[str, tuple[int, dict[str, str]]] = {}
            for r_idx, row in enumerate(data_a, start=2 if has_header else 1):
                rd = _row_to_dict(row, idx_map_a)
                key = "|".join(rd.get(pk, "") for pk in primary_keys)
                if key in map_a:
                    dup_pk_detected = True
                    uninspected.append({"side": "baseline", "reason": "duplicate_primary_key_skipped", "detail": f"第 {r_idx} 行重复主键 `{key}` 未参与逐列比对"})
                    _add_diff(
                        category="integrity",
                        change_type="duplicate_key",
                        severity="high",
                        title=f"基准 CSV 存在重复主键：{key}",
                        description=f"第 {r_idx} 行主键 `{key}` 重复出现，按主键匹配可能失真",
                        old_val=str(rd),
                        new_val="",
                        row_index=r_idx,
                        record_key=key,
                        side="baseline",
                        detector="csv_pk_guard",
                    )
                else:
                    map_a[key] = (r_idx, rd)
            for r_idx, row in enumerate(data_b, start=2 if has_header else 1):
                rd = _row_to_dict(row, idx_map_b)
                key = "|".join(rd.get(pk, "") for pk in primary_keys)
                if key in map_b:
                    dup_pk_detected = True
                    uninspected.append({"side": "target", "reason": "duplicate_primary_key_skipped", "detail": f"第 {r_idx} 行重复主键 `{key}` 未参与逐列比对"})
                    _add_diff(
                        category="integrity",
                        change_type="duplicate_key",
                        severity="high",
                        title=f"目标 CSV 存在重复主键：{key}",
                        description=f"第 {r_idx} 行主键 `{key}` 重复出现，按主键匹配可能失真",
                        old_val="",
                        new_val=str(rd),
                        row_index=r_idx,
                        record_key=key,
                        side="target",
                        detector="csv_pk_guard",
                    )
                else:
                    map_b[key] = (r_idx, rd)

            all_keys = list(map_a.keys()) + [k for k in map_b if k not in map_a]
            for key in all_keys:
                in_a = key in map_a
                in_b = key in map_b
                if in_a and not in_b:
                    ra_idx, ra_dict = map_a[key]
                    _add_diff(
                        category="row",
                        change_type="removed",
                        severity="medium",
                        title=f"删除数据行（主键={key}）",
                        description=f"基准第 {ra_idx} 行在目标 CSV 中被删除",
                        old_val=" | ".join(f"{c}={ra_dict.get(c, '')}" for c in headers_a),
                        new_val="",
                        row_index=ra_idx,
                        record_key=key,
                        side="baseline",
                    )
                    if len(preview_rows) < MAX_PREVIEW_ROWS:
                        preview_rows.append({"status": "removed", "recordKey": key, "baselineRow": ra_idx, "targetRow": None, "baseline": ra_dict, "target": {}, "changedColumns": list(headers_a)})
                elif in_b and not in_a:
                    rb_idx, rb_dict = map_b[key]
                    _add_diff(
                        category="row",
                        change_type="added",
                        severity="medium",
                        title=f"新增数据行（主键={key}）",
                        description=f"目标第 {rb_idx} 行为新增记录",
                        old_val="",
                        new_val=" | ".join(f"{c}={rb_dict.get(c, '')}" for c in headers_b),
                        row_index=rb_idx,
                        record_key=key,
                        side="target",
                    )
                    if len(preview_rows) < MAX_PREVIEW_ROWS:
                        preview_rows.append({"status": "added", "recordKey": key, "baselineRow": None, "targetRow": rb_idx, "baseline": {}, "target": rb_dict, "changedColumns": list(headers_b)})
                else:
                    ra_idx, ra_dict = map_a[key]
                    rb_idx, rb_dict = map_b[key]
                    changed_cols: list[str] = []
                    for col in common_a:
                        va = ra_dict.get(col, "")
                        vb = rb_dict.get(col, "")
                        if va != vb:
                            changed_cols.append(col)
                            _add_diff(
                                category="cell",
                                change_type="modified",
                                severity="medium",
                                title=f"单元格变更（主键={key}，列 `{col}`）",
                                description=f"基准行 {ra_idx} / 目标行 {rb_idx} 列 `{col}` 由 `{va}` 变为 `{vb}`（严格保留原始字符串精度）",
                                old_val=va,
                                new_val=vb,
                                row_index=rb_idx,
                                column_name=col,
                                record_key=key,
                            )
                    if len(preview_rows) < MAX_PREVIEW_ROWS:
                        preview_rows.append({"status": "modified" if changed_cols else "equal", "recordKey": key, "baselineRow": ra_idx, "targetRow": rb_idx, "baseline": ra_dict, "target": rb_dict, "changedColumns": changed_cols})
        else:
            # Positional row comparison
            max_rows = max(len(data_a), len(data_b))
            row_base = 2 if has_header else 1
            for i in range(max_rows):
                r_num = i + row_base
                if i >= len(data_b):
                    ra_dict = _row_to_dict(data_a[i], idx_map_a)
                    _add_diff(
                        category="row",
                        change_type="removed",
                        severity="medium",
                        title=f"删除第 {r_num} 行",
                        description=f"目标 CSV 缺少第 {r_num} 行",
                        old_val=" | ".join(f"{c}={ra_dict.get(c, '')}" for c in headers_a),
                        new_val="",
                        row_index=r_num,
                        side="baseline",
                    )
                    if len(preview_rows) < MAX_PREVIEW_ROWS:
                        preview_rows.append({"status": "removed", "recordKey": str(r_num), "baselineRow": r_num, "targetRow": None, "baseline": ra_dict, "target": {}, "changedColumns": list(headers_a)})
                elif i >= len(data_a):
                    rb_dict = _row_to_dict(data_b[i], idx_map_b)
                    _add_diff(
                        category="row",
                        change_type="added",
                        severity="medium",
                        title=f"新增第 {r_num} 行",
                        description=f"目标 CSV 新增第 {r_num} 行",
                        old_val="",
                        new_val=" | ".join(f"{c}={rb_dict.get(c, '')}" for c in headers_b),
                        row_index=r_num,
                        side="target",
                    )
                    if len(preview_rows) < MAX_PREVIEW_ROWS:
                        preview_rows.append({"status": "added", "recordKey": str(r_num), "baselineRow": None, "targetRow": r_num, "baseline": {}, "target": rb_dict, "changedColumns": list(headers_b)})
                else:
                    ra_dict = _row_to_dict(data_a[i], idx_map_a)
                    rb_dict = _row_to_dict(data_b[i], idx_map_b)
                    changed_cols = []
                    for col in common_a:
                        va = ra_dict.get(col, "")
                        vb = rb_dict.get(col, "")
                        if va != vb:
                            changed_cols.append(col)
                            _add_diff(
                                category="cell",
                                change_type="modified",
                                severity="medium",
                                title=f"第 {r_num} 行列 `{col}` 变更",
                                description=f"第 {r_num} 行列 `{col}` 由 `{va}` 变为 `{vb}`（严格字符串比对）",
                                old_val=va,
                                new_val=vb,
                                row_index=r_num,
                                column_name=col,
                            )
                    if len(preview_rows) < MAX_PREVIEW_ROWS:
                        preview_rows.append({"status": "modified" if changed_cols else "equal", "recordKey": str(r_num), "baselineRow": r_num, "targetRow": r_num, "baseline": ra_dict, "target": rb_dict, "changedColumns": changed_cols})
    else:
        all_columns = []
        use_pk = False

    if trunc_a or trunc_b:
        limitations.append(f"CSV 行数超过单次比对上限（{MAX_CSV_ROWS} 行），超出部分未比对")
        uninspected.append({"side": "both", "reason": "row_limit_exceeded", "detail": f"超过 {MAX_CSV_ROWS} 行上限"})

    has_error = bool(err_a or err_b)
    completeness = "incomplete" if has_error else ("partial" if (trunc_a or trunc_b or uninspected) else "complete")
    total_rows = max(len(data_a), len(data_b))
    coverage = UnifiedCoverageLedger(
        completeness=completeness,
        isComplete=(completeness == "complete"),
        inspectedUnits=total_rows,
        totalUnits=total_rows,
        uninspectedRegions=uninspected,
        channels={"csvParser": "failed" if has_error else "complete", "matchStrategy": "primary_key" if use_pk else "positional"},
        limitations=limitations,
    )

    return {
        "subformat": "csv",
        "differences": differences,
        "coverage": coverage,
        "hasBlockingError": has_error,
        "requiresReview": dup_pk_detected or dup_header_detected,
        "errorMessage": "; ".join(e for e in (err_a, err_b) if e),
        "extensionPayload": {
            "subformat": "csv",
            "columns": all_columns,
            "baselineColumns": headers_a,
            "targetColumns": headers_b,
            "delimiter": {"baseline": delim_a, "target": delim_b},
            "matchStrategy": "primary_key" if use_pk else "positional",
            "primaryKey": primary_keys,
            "previewRows": preview_rows,
            "previewTruncated": total_rows > MAX_PREVIEW_ROWS,
            "formulaRiskCells": formula_cells[:50],
            "stats": {
                "baselineRows": len(data_a),
                "targetRows": len(data_b),
                "baselineCols": len(headers_a),
                "targetCols": len(headers_b),
                "baselineEncoding": dec_a.encoding,
                "targetEncoding": dec_b.encoding,
                "formulaCellCount": len(formula_cells),
            },
            "rawAlignedRows": raw_diff["alignedRows"][:1500],
        },
    }

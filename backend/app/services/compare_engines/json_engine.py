"""JSON Structured Data Comparison Sub-Engine (`json_v1` inside `structured_v1`).

Capabilities:
- Custom `object_pairs_hook` preserving exact key order AND detecting duplicate keys.
- Distinguishes `null`, empty string `""`, empty object `{}`, empty array `[]`, and missing key.
- Detects type changes (e.g., `1` vs `"1"`, `true` vs `"true"`), numeric changes, key reordering.
- Supports configurable array matching: `positional` | `by_key` (via `arrayKeyField`) | `unordered`.
- Emits both JSONPath (`$.a.b[0]`) and RFC 6901 JSON Pointer (`/a/b/0`).
- Fail-Closed on invalid JSON syntax (emits syntax_error diff + incomplete coverage + raw text diff).
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
import json
import math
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

MAX_JSON_NODES = 100000
MAX_JSON_DEPTH = 128


def _type_label(val: Any) -> str:
    if val is None:
        return "null"
    if isinstance(val, bool):
        return "boolean"
    if isinstance(val, (int, float)):
        return "number"
    if isinstance(val, str):
        return "string"
    if isinstance(val, list):
        return "array"
    if isinstance(val, dict):
        return "object"
    return type(val).__name__


def _fmt_val(val: Any, limit: int = 300) -> str:
    if val is None:
        return "null"
    try:
        s = json.dumps(val, ensure_ascii=False)
    except Exception:
        s = str(val)
    return s if len(s) <= limit else s[: limit - 3] + "..."


def _pointer_escape(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")


def _join_jsonpath(base: str, key: str) -> str:
    if key.isidentifier():
        return f"{base}.{key}"
    return f"{base}[{json.dumps(key, ensure_ascii=False)}]"


def _parse_json_with_duplicates(text: str) -> tuple[Any, list[dict[str, Any]], str | None]:
    """Parse JSON while recording any duplicate object keys and preserving insertion order."""
    duplicates: list[dict[str, Any]] = []

    def _hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        obj: dict[str, Any] = {}
        seen: dict[str, int] = {}
        for k, v in pairs:
            if k in seen:
                seen[k] += 1
                duplicates.append({"key": k, "occurrence": seen[k], "valuePreview": _fmt_val(v, 120)})
            else:
                seen[k] = 1
            obj[k] = v
        return obj

    try:
        parsed = json.loads(text, object_pairs_hook=_hook)
        return parsed, duplicates, None
    except RecursionError:
        return None, duplicates, f"JSON 嵌套层级过深（超过安全上限 {MAX_JSON_DEPTH} 层），已触发 Fail-Closed 拦截"
    except json.JSONDecodeError as exc:
        return None, duplicates, f"JSON 语法错误（第 {exc.lineno} 行第 {exc.colno} 列）：{exc.msg}"


def compare_json_bytes(
    *,
    baseline_bytes: bytes,
    target_bytes: bytes,
    options: dict[str, Any],
    engine_id: str,
    engine_version: str,
) -> dict[str, Any]:
    """Compare two JSON byte buffers and return structured diffs, tree view, raw diff, and coverage."""
    dec_a = decode_text_bytes(baseline_bytes)
    dec_b = decode_text_bytes(target_bytes)
    raw_diff = compute_line_diff(dec_a.text, dec_b.text, detect_moves=False)

    ignore_key_order = bool(options.get("ignoreKeyOrder", True))
    array_match = str(options.get("arrayMatchMode") or "positional").strip().lower()
    array_key_field = str(options.get("arrayKeyField") or "id").strip()
    numeric_tol = float(options.get("numericTolerance") or 0.0)

    val_a, dups_a, err_a = _parse_json_with_duplicates(dec_a.text)
    val_b, dups_b, err_b = _parse_json_with_duplicates(dec_b.text)

    differences: list[UnifiedDifference] = []
    tree_nodes: list[dict[str, Any]] = []
    uninspected: list[dict[str, Any]] = []
    limitations: list[str] = list(dec_a.warnings) + list(dec_b.warnings)
    if dec_a.hadDecodeErrors:
        uninspected.append({"side": "baseline", "reason": "encoding_decode_lossy", "detail": "基准 JSON 存在无法无损解码的字节"})
    if dec_b.hadDecodeErrors:
        uninspected.append({"side": "target", "reason": "encoding_decode_lossy", "detail": "目标 JSON 存在无法无损解码的字节"})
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
        path: str,
        pointer: str,
        side: str = "both",
        detector: str = "json_tree_diff",
        noise_tier: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        nonlocal seq
        seq += 1
        did = make_diff_id("json", seq, f"{path}:{change_type}")
        differences.append(
            UnifiedDifference(
                diffId=did,
                category=category,
                changeType=change_type,
                severity=severity,
                title=title,
                description=description,
                baselineValue=old_val,
                targetValue=new_val,
                location=UnifiedLocation(
                    side=side,
                    locationType="json_path",
                    path=path,
                    regionLabel=pointer or "/",
                ),
                provenance=Provenance(
                    engineId=engine_id,
                    engineVersion=engine_version,
                    detector=detector,
                    channel="structured_data",
                ),
                confidence=deterministic_confidence(),
                noiseTier=noise_tier,
                evidences=[
                    UnifiedEvidence(
                        evidenceId=f"ev-{did}",
                        evidenceType="object_ref",
                        detector=detector,
                        summary=description,
                        baselineSnippet=old_val[:500] or None,
                        targetSnippet=new_val[:500] or None,
                        metadata={"jsonPath": path, "jsonPointer": pointer, **(extra or {})},
                    )
                ],
                extension={"jsonPath": path, "jsonPointer": pointer, **(extra or {})},
            )
        )

    # Syntax errors -> Fail-Closed
    if err_a:
        uninspected.append({"side": "baseline", "reason": "json_syntax_error", "detail": err_a})
        _add_diff(
            category="syntax",
            change_type="parse_error",
            severity="critical",
            title="基准 JSON 解析失败",
            description=err_a,
            old_val=dec_a.text[:400],
            new_val="",
            path="$",
            pointer="/",
            side="baseline",
            detector="json_parser",
        )
    if err_b:
        uninspected.append({"side": "target", "reason": "json_syntax_error", "detail": err_b})
        _add_diff(
            category="syntax",
            change_type="parse_error",
            severity="critical",
            title="目标 JSON 解析失败",
            description=err_b,
            old_val="",
            new_val=dec_b.text[:400],
            path="$",
            pointer="/",
            side="target",
            detector="json_parser",
        )

    # Duplicate keys detection (Fail-Closed warning)
    for side_name, dups in (("baseline", dups_a), ("target", dups_b)):
        for dup in dups:
            _add_diff(
                category="integrity",
                change_type="duplicate_key",
                severity="high",
                title=f"{'基准' if side_name == 'baseline' else '目标'} JSON 存在重复键 `{dup['key']}`",
                description=f"键 `{dup['key']}` 重复出现（第 {dup['occurrence']} 次），标准 JSON 解析会覆盖前值，存在歧义风险",
                old_val=dup["valuePreview"] if side_name == "baseline" else "",
                new_val=dup["valuePreview"] if side_name == "target" else "",
                path=f"$..{dup['key']}",
                pointer="",
                side=side_name,
                detector="json_duplicate_key_guard",
            )

    visited = 0
    truncated = False
    depth_exceeded = False
    by_key_duplicates_found = False

    def _walk(a: Any, b: Any, path: str, pointer: str, depth: int) -> None:
        nonlocal visited, truncated, depth_exceeded, by_key_duplicates_found
        if depth > MAX_JSON_DEPTH:
            depth_exceeded = True
            return
        visited += 1
        if visited > MAX_JSON_NODES:
            truncated = True
            return

        ta = _type_label(a)
        tb = _type_label(b)

        if ta != tb:
            tree_nodes.append(
                {
                    "path": path,
                    "pointer": pointer or "/",
                    "depth": depth,
                    "status": "type_changed",
                    "baselineType": ta,
                    "targetType": tb,
                    "baselineValue": _fmt_val(a, 180),
                    "targetValue": _fmt_val(b, 180),
                }
            )
            _add_diff(
                category="type",
                change_type="type_changed",
                severity="high",
                title=f"类型变更：{path} ({ta} -> {tb})",
                description=f"字段 {path} 的类型从 {ta} 变更为 {tb}",
                old_val=_fmt_val(a),
                new_val=_fmt_val(b),
                path=path,
                pointer=pointer or "/",
                extra={"baselineType": ta, "targetType": tb},
            )
            return

        if isinstance(a, dict) and isinstance(b, dict):
            keys_a = list(a.keys())
            keys_b = list(b.keys())
            common = [k for k in keys_a if k in b]
            common_b_order = [k for k in keys_b if k in a]

            if not ignore_key_order and common != common_b_order:
                _add_diff(
                    category="order",
                    change_type="reordered",
                    severity="low",
                    title=f"对象键顺序变更：{path}",
                    description=f"{path} 的公共键顺序由 {common[:8]} 变为 {common_b_order[:8]}",
                    old_val=", ".join(common[:20]),
                    new_val=", ".join(common_b_order[:20]),
                    path=path,
                    pointer=pointer or "/",
                )

            all_keys: list[str] = list(keys_a)
            for k in keys_b:
                if k not in a:
                    all_keys.append(k)

            for k in all_keys:
                child_path = _join_jsonpath(path, k)
                child_ptr = f"{pointer}/{_pointer_escape(k)}"
                if k not in b:
                    tree_nodes.append(
                        {
                            "path": child_path,
                            "pointer": child_ptr,
                            "depth": depth + 1,
                            "status": "removed",
                            "baselineType": _type_label(a[k]),
                            "targetType": "missing",
                            "baselineValue": _fmt_val(a[k], 180),
                            "targetValue": "",
                        }
                    )
                    _add_diff(
                        category="structure",
                        change_type="removed",
                        severity="medium",
                        title=f"删除字段：{child_path}",
                        description=f"目标 JSON 中缺失键 `{k}`（基准类型：{_type_label(a[k])}）",
                        old_val=_fmt_val(a[k]),
                        new_val="",
                        path=child_path,
                        pointer=child_ptr,
                        side="baseline",
                        extra={"baselineType": _type_label(a[k]), "targetType": "missing"},
                    )
                elif k not in a:
                    tree_nodes.append(
                        {
                            "path": child_path,
                            "pointer": child_ptr,
                            "depth": depth + 1,
                            "status": "added",
                            "baselineType": "missing",
                            "targetType": _type_label(b[k]),
                            "baselineValue": "",
                            "targetValue": _fmt_val(b[k], 180),
                        }
                    )
                    _add_diff(
                        category="structure",
                        change_type="added",
                        severity="medium",
                        title=f"新增字段：{child_path}",
                        description=f"目标 JSON 中新增键 `{k}`（类型：{_type_label(b[k])}）",
                        old_val="",
                        new_val=_fmt_val(b[k]),
                        path=child_path,
                        pointer=child_ptr,
                        side="target",
                        extra={"baselineType": "missing", "targetType": _type_label(b[k])},
                    )
                else:
                    _walk(a[k], b[k], child_path, child_ptr, depth + 1)
            return

        if isinstance(a, list) and isinstance(b, list):
            if array_match == "by_key" and all(isinstance(x, dict) and array_key_field in x for x in a) and all(isinstance(x, dict) and array_key_field in x for x in b):
                map_a: dict[str, tuple[int, Any]] = {}
                for idx, x in enumerate(a):
                    kv = str(x[array_key_field])
                    if kv in map_a:
                        by_key_duplicates_found = True
                        _add_diff(
                            category="integrity",
                            change_type="duplicate_key",
                            severity="high",
                            title=f"基准数组存在重复主键：{path}[{array_key_field}={kv}]",
                            description=f"基准数组中主键 `{array_key_field}={kv}` 重复出现（索引 {map_a[kv][0]} 与 {idx}）",
                            old_val=_fmt_val(x),
                            new_val="",
                            path=f"{path}[{idx}]",
                            pointer=f"{pointer}/{idx}",
                            side="baseline",
                            detector="json_by_key_guard",
                        )
                        continue
                    map_a[kv] = (idx, x)
                map_b: dict[str, tuple[int, Any]] = {}
                for idx, x in enumerate(b):
                    kv = str(x[array_key_field])
                    if kv in map_b:
                        by_key_duplicates_found = True
                        _add_diff(
                            category="integrity",
                            change_type="duplicate_key",
                            severity="high",
                            title=f"目标数组存在重复主键：{path}[{array_key_field}={kv}]",
                            description=f"目标数组中主键 `{array_key_field}={kv}` 重复出现（索引 {map_b[kv][0]} 与 {idx}）",
                            old_val="",
                            new_val=_fmt_val(x),
                            path=f"{path}[{idx}]",
                            pointer=f"{pointer}/{idx}",
                            side="target",
                            detector="json_by_key_guard",
                        )
                        continue
                    map_b[kv] = (idx, x)
                seen_keys: list[str] = list(map_a.keys()) + [k for k in map_b if k not in map_a]
                for key_val in seen_keys:
                    cpath = f"{path}[{array_key_field}={json.dumps(key_val, ensure_ascii=False)}]"
                    if key_val not in map_b:
                        idx_a, item_a = map_a[key_val]
                        cptr = f"{pointer}/{idx_a}"
                        _add_diff(
                            category="structure",
                            change_type="removed",
                            severity="medium",
                            title=f"删除数组元素：{cpath}",
                            description=f"按主键 `{array_key_field}={key_val}` 匹配，目标数组中缺失该记录",
                            old_val=_fmt_val(item_a),
                            new_val="",
                            path=cpath,
                            pointer=cptr,
                            side="baseline",
                        )
                    elif key_val not in map_a:
                        idx_b, item_b = map_b[key_val]
                        cptr = f"{pointer}/{idx_b}"
                        _add_diff(
                            category="structure",
                            change_type="added",
                            severity="medium",
                            title=f"新增数组元素：{cpath}",
                            description=f"按主键 `{array_key_field}={key_val}` 匹配，目标数组新增该记录",
                            old_val="",
                            new_val=_fmt_val(item_b),
                            path=cpath,
                            pointer=cptr,
                            side="target",
                        )
                    else:
                        idx_a, item_a = map_a[key_val]
                        idx_b, item_b = map_b[key_val]
                        _walk(item_a, item_b, cpath, f"{pointer}/{idx_b}", depth + 1)
                return

            if array_match == "unordered":
                canon_a = [json.dumps(x, sort_keys=True, ensure_ascii=False) for x in a]
                canon_b = [json.dumps(x, sort_keys=True, ensure_ascii=False) for x in b]
                counts_b: dict[str, int] = {}
                for s in canon_b:
                    counts_b[s] = counts_b.get(s, 0) + 1
                unmatched_a: list[tuple[int, Any]] = []
                for idx, s in enumerate(canon_a):
                    if counts_b.get(s, 0) > 0:
                        counts_b[s] -= 1
                    else:
                        unmatched_a.append((idx, a[idx]))
                counts_a: dict[str, int] = {}
                for s in canon_a:
                    counts_a[s] = counts_a.get(s, 0) + 1
                unmatched_b: list[tuple[int, Any]] = []
                for idx, s in enumerate(canon_b):
                    if counts_a.get(s, 0) > 0:
                        counts_a[s] -= 1
                    else:
                        unmatched_b.append((idx, b[idx]))
                for idx, item in unmatched_a:
                    _add_diff(
                        category="structure",
                        change_type="removed",
                        severity="medium",
                        title=f"数组无序匹配缺失：{path}[{idx}]",
                        description=f"无序集合比对中，基准数组元素 [{idx}] 在目标数组中未找到",
                        old_val=_fmt_val(item),
                        new_val="",
                        path=f"{path}[{idx}]",
                        pointer=f"{pointer}/{idx}",
                        side="baseline",
                    )
                for idx, item in unmatched_b:
                    _add_diff(
                        category="structure",
                        change_type="added",
                        severity="medium",
                        title=f"数组无序匹配新增：{path}[{idx}]",
                        description=f"无序集合比对中，目标数组元素 [{idx}] 在基准数组中不存在",
                        old_val="",
                        new_val=_fmt_val(item),
                        path=f"{path}[{idx}]",
                        pointer=f"{pointer}/{idx}",
                        side="target",
                    )
                return

            # Positional array comparison
            max_len = max(len(a), len(b))
            for idx in range(max_len):
                cpath = f"{path}[{idx}]"
                cptr = f"{pointer}/{idx}"
                if idx >= len(b):
                    tree_nodes.append(
                        {
                            "path": cpath,
                            "pointer": cptr,
                            "depth": depth + 1,
                            "status": "removed",
                            "baselineType": _type_label(a[idx]),
                            "targetType": "missing",
                            "baselineValue": _fmt_val(a[idx], 180),
                            "targetValue": "",
                        }
                    )
                    _add_diff(
                        category="structure",
                        change_type="removed",
                        severity="medium",
                        title=f"删除数组元素：{cpath}",
                        description=f"数组长度由 {len(a)} 缩减至 {len(b)}，移除索引 {idx}",
                        old_val=_fmt_val(a[idx]),
                        new_val="",
                        path=cpath,
                        pointer=cptr,
                        side="baseline",
                    )
                elif idx >= len(a):
                    tree_nodes.append(
                        {
                            "path": cpath,
                            "pointer": cptr,
                            "depth": depth + 1,
                            "status": "added",
                            "baselineType": "missing",
                            "targetType": _type_label(b[idx]),
                            "baselineValue": "",
                            "targetValue": _fmt_val(b[idx], 180),
                        }
                    )
                    _add_diff(
                        category="structure",
                        change_type="added",
                        severity="medium",
                        title=f"新增数组元素：{cpath}",
                        description=f"数组长度由 {len(a)} 扩展至 {len(b)}，新增索引 {idx}",
                        old_val="",
                        new_val=_fmt_val(b[idx]),
                        path=cpath,
                        pointer=cptr,
                        side="target",
                    )
                else:
                    _walk(a[idx], b[idx], cpath, cptr, depth + 1)
            return

        # Scalar values of same type
        if ta == "number":
            if (isinstance(a, float) and math.isnan(a)) or (isinstance(b, float) and math.isnan(b)):
                equal = isinstance(a, float) and isinstance(b, float) and math.isnan(a) and math.isnan(b)
                delta_val: Any = None
            elif (isinstance(a, float) and math.isinf(a)) or (isinstance(b, float) and math.isinf(b)):
                equal = a == b
                delta_val = None
            elif numeric_tol == 0.0:
                # Exact integer / Decimal comparison to avoid IEEE-754 float64 truncation of >53-bit ints
                if isinstance(a, int) and isinstance(b, int):
                    equal = a == b
                    delta_val = b - a
                else:
                    try:
                        da, db = Decimal(str(a)), Decimal(str(b))
                        equal = da == db
                        delta_val = float(db - da)
                    except InvalidOperation:
                        equal = a == b
                        delta_val = round(float(b) - float(a), 8)
            else:
                try:
                    da, db = Decimal(str(a)), Decimal(str(b))
                    diff_dec = db - da
                    equal = abs(diff_dec) <= Decimal(str(numeric_tol))
                    delta_val = float(diff_dec)
                except InvalidOperation:
                    equal = abs(float(a) - float(b)) <= numeric_tol
                    delta_val = round(float(b) - float(a), 8)
            if not equal:
                delta_str = f"{delta_val:+}" if isinstance(delta_val, (int, float)) else "N/A"
                tree_nodes.append(
                    {
                        "path": path,
                        "pointer": pointer or "/",
                        "depth": depth,
                        "status": "modified",
                        "baselineType": "number",
                        "targetType": "number",
                        "baselineValue": str(a),
                        "targetValue": str(b),
                    }
                )
                _add_diff(
                    category="numeric",
                    change_type="modified",
                    severity="high",
                    title=f"数值变更：{path}",
                    description=f"数值由 {a} 变为 {b}（差值：{delta_str}）",
                    old_val=str(a),
                    new_val=str(b),
                    path=path,
                    pointer=pointer or "/",
                    extra={"delta": delta_val},
                )
            else:
                if len(tree_nodes) < 1500:
                    tree_nodes.append(
                        {
                            "path": path,
                            "pointer": pointer or "/",
                            "depth": depth,
                            "status": "equal",
                            "baselineType": "number",
                            "targetType": "number",
                            "baselineValue": str(a),
                            "targetValue": str(b),
                        }
                    )
            return

        if a != b:
            tree_nodes.append(
                {
                    "path": path,
                    "pointer": pointer or "/",
                    "depth": depth,
                    "status": "modified",
                    "baselineType": ta,
                    "targetType": tb,
                    "baselineValue": _fmt_val(a, 180),
                    "targetValue": _fmt_val(b, 180),
                }
            )
            _add_diff(
                category="value",
                change_type="modified",
                severity="medium",
                title=f"值变更：{path}",
                description=f"{path}（{ta}）值发生变更",
                old_val=_fmt_val(a),
                new_val=_fmt_val(b),
                path=path,
                pointer=pointer or "/",
            )
        else:
            if len(tree_nodes) < 1500:
                tree_nodes.append(
                    {
                        "path": path,
                        "pointer": pointer or "/",
                        "depth": depth,
                        "status": "equal",
                        "baselineType": ta,
                        "targetType": tb,
                        "baselineValue": _fmt_val(a, 180),
                        "targetValue": _fmt_val(b, 180),
                    }
                )

    if err_a is None and err_b is None:
        try:
            _walk(val_a, val_b, "$", "", 0)
        except RecursionError:
            depth_exceeded = True

    if depth_exceeded:
        msg = f"JSON 嵌套层级超过安全上限（{MAX_JSON_DEPTH} 层），已触发 Fail-Closed 拦截"
        limitations.append(msg)
        uninspected.append({"side": "both", "reason": "json_depth_exceeded", "detail": msg})
        _add_diff(
            category="security",
            change_type="depth_limit_exceeded",
            severity="critical",
            title="JSON 嵌套深度超限",
            description=msg,
            old_val="",
            new_val="",
            path="$",
            pointer="/",
            detector="json_depth_guard",
        )

    if truncated:
        limitations.append(f"JSON 节点数超过单次遍历上限（{MAX_JSON_NODES}），超出部分未展开")
        uninspected.append({"side": "both", "reason": "node_limit_exceeded", "detail": f"超过 {MAX_JSON_NODES} 节点上限"})

    has_syntax_error = bool(err_a or err_b or depth_exceeded)
    completeness = "incomplete" if has_syntax_error else ("partial" if (truncated or uninspected) else "complete")
    coverage = UnifiedCoverageLedger(
        completeness=completeness,
        isComplete=(completeness == "complete"),
        inspectedUnits=visited,
        totalUnits=visited,
        uninspectedRegions=uninspected,
        channels={"jsonParser": "failed" if has_syntax_error else "complete", "duplicateKeyCheck": "complete"},
        limitations=limitations,
    )

    return {
        "subformat": "json",
        "differences": differences,
        "coverage": coverage,
        "hasBlockingError": has_syntax_error,
        "requiresReview": bool(dups_a or dups_b or by_key_duplicates_found),
        "errorMessage": "; ".join(e for e in (err_a, err_b, f"JSON 嵌套深度超过 {MAX_JSON_DEPTH} 层" if depth_exceeded else "") if e),
        "extensionPayload": {
            "subformat": "json",
            "treeNodes": tree_nodes[:2000],
            "duplicateKeys": {"baseline": dups_a, "target": dups_b},
            "stats": {
                "visitedNodes": visited,
                "baselineEncoding": dec_a.encoding,
                "targetEncoding": dec_b.encoding,
                "baselineDuplicateKeys": len(dups_a),
                "targetDuplicateKeys": len(dups_b),
            },
            "rawAlignedRows": raw_diff["alignedRows"][:2000],
        },
    }

"""Safe YAML Structured Data Comparison Sub-Engine (`yaml_v1` inside `structured_v1`).

Security & Functional Guarantees:
- **Zero arbitrary object deserialization**: Explicitly rejects unsafe tags
  (`!!python/`, `!!js/`, `!exec`, custom object tags) before loading.
- **Alias-expansion bomb cap**: Bounds YAML alias (`*anchor`) resolution to
  `MAX_ALIAS_EXPANSIONS = 256` and max depth `MAX_YAML_DEPTH = 32`.
- Uses `yaml.SafeLoader` when `PyYAML` is installed, PLUS a built-in zero-dependency
  safe pure-Python YAML 1.2 subset parser (multi-document `---`, nested mappings,
  sequences, flow `[...]` / `{...}`, block scalars `|` / `>`, typed scalars,
  anchors/aliases, duplicate-key detection) so YAML runs 100% live in any environment!
"""

from __future__ import annotations

import copy
from decimal import Decimal, InvalidOperation
import json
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

MAX_ALIAS_EXPANSIONS = 256
MAX_YAML_DEPTH = 32
MAX_YAML_NODES = 60000

_UNSAFE_YAML_TAG_RE = re.compile(r"!!(?:python|js|ruby|perl|java|php|binary|exec)|![A-Za-z_][\w/.-]*", re.IGNORECASE)
_SAFE_STANDARD_TAGS = frozenset({"!!str", "!!int", "!!float", "!!bool", "!!null", "!!seq", "!!map", "!!set", "!!timestamp"})


class _YamlSecurityError(ValueError):
    pass


class _YamlSyntaxError(ValueError):
    pass


def _split_flow_items(inner: str) -> list[str]:
    """Split a YAML flow sequence/mapping interior by top-level commas, respecting quotes and nested brackets."""
    items: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    escape = False
    depth = 0
    for ch in inner:
        if escape:
            buf.append(ch)
            escape = False
            continue
        if in_double:
            buf.append(ch)
            if ch == "\\":
                escape = True
            elif ch == '"':
                in_double = False
            continue
        if in_single:
            buf.append(ch)
            if ch == "'":
                in_single = False
            continue
        if ch == '"':
            in_double = True
            buf.append(ch)
        elif ch == "'":
            in_single = True
            buf.append(ch)
        elif ch in "[{":
            depth += 1
            buf.append(ch)
        elif ch in "]}":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch == "," and depth == 0:
            items.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        items.append(tail)
    return items


def _split_flow_kv(part: str) -> tuple[str, str] | None:
    """Split a YAML flow mapping entry `k: v` on the first unquoted top-level colon."""
    in_single = False
    in_double = False
    escape = False
    depth = 0
    for idx, ch in enumerate(part):
        if escape:
            escape = False
            continue
        if in_double:
            if ch == "\\":
                escape = True
            elif ch == '"':
                in_double = False
            continue
        if in_single:
            if ch == "'":
                in_single = False
            continue
        if ch == '"':
            in_double = True
        elif ch == "'":
            in_single = True
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth = max(0, depth - 1)
        elif ch == ":" and depth == 0:
            return part[:idx], part[idx + 1 :]
    return None


def _check_unsafe_tags(text: str) -> str | None:
    for m in _UNSAFE_YAML_TAG_RE.finditer(text):
        tag = m.group(0)
        if tag.lower() in _SAFE_STANDARD_TAGS:
            continue
        # Ignore exclamation marks inside quotes or comments
        line_start = text.rfind("\n", 0, m.start()) + 1
        prefix = text[line_start : m.start()]
        if "#" in prefix:
            continue
        if prefix.count('"') % 2 == 1 or prefix.count("'") % 2 == 1:
            continue
        return f"检测到受限/非安全 YAML 标签 `{tag}`（安全策略禁止反序列化任意对象）"
    return None


def _parse_scalar(raw: str) -> Any:
    s = raw.strip()
    if s == "" or s in {"~", "null", "Null", "NULL"}:
        return None
    if s in {"true", "True", "TRUE"}:
        return True
    if s in {"false", "False", "FALSE"}:
        return False
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        if s.startswith('"'):
            try:
                return json.loads(s)
            except Exception:
                return s[1:-1]
        return s[1:-1].replace("''", "'")
    # Flow JSON-compatible list/dict
    if (s.startswith("[") and s.endswith("]")) or (s.startswith("{") and s.endswith("}")):
        try:
            return json.loads(s)
        except Exception:
            if s.startswith("[") and s.endswith("]"):
                inner = s[1:-1].strip()
                if not inner:
                    return []
                return [_parse_scalar(part) for part in _split_flow_items(inner)]
            if s.startswith("{") and s.endswith("}"):
                inner = s[1:-1].strip()
                if not inner:
                    return {}
                out: dict[str, Any] = {}
                for part in _split_flow_items(inner):
                    kv = _split_flow_kv(part)
                    if kv is not None:
                        out[str(_parse_scalar(kv[0]))] = _parse_scalar(kv[1])
                return out
    if re.fullmatch(r"[-+]?(?:0|[1-9][0-9_]*)", s):
        try:
            return int(s.replace("_", ""))
        except ValueError:
            pass
    if re.fullmatch(r"[-+]?(?:[0-9][0-9_]*\.[0-9_]*|\.[0-9_]+)(?:[eE][-+]?[0-9]+)?", s):
        try:
            return float(s.replace("_", ""))
        except ValueError:
            pass
    return s


def _strip_inline_comment(line: str) -> str:
    in_single = False
    in_double = False
    for idx, ch in enumerate(line):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if idx == 0 or line[idx - 1].isspace():
                return line[:idx].rstrip()
    return line.rstrip()


def _parse_pure_python_yaml_docs(text: str) -> tuple[list[Any], list[dict[str, Any]]]:
    """Zero-dependency safe YAML 1.2 subset parser supporting multi-doc, anchors/aliases, and duplicate keys."""
    duplicates: list[dict[str, Any]] = []
    docs: list[Any] = []

    raw_docs: list[list[tuple[int, str]]] = [[]]
    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        stripped = raw_line.strip()
        if stripped == "---" or stripped.startswith("--- "):
            if raw_docs[-1]:
                raw_docs.append([])
            rest = stripped[3:].strip()
            if rest and not rest.startswith("#"):
                raw_docs[-1].append((lineno, rest))
            continue
        if stripped == "...":
            if raw_docs[-1]:
                raw_docs.append([])
            continue
        raw_docs[-1].append((lineno, raw_line))

    for doc_idx, doc_lines in enumerate(raw_docs):
        anchors: dict[str, Any] = {}
        alias_count = 0

        # Filter blank & comment-only lines while keeping indentation
        cleaned: list[tuple[int, int, str]] = []
        for lineno, raw_line in doc_lines:
            if "\t" in raw_line[: len(raw_line) - len(raw_line.lstrip(" \t"))]:
                raise _YamlSyntaxError(f"第 {lineno} 行缩进包含非法 Tab 字符")
            content = _strip_inline_comment(raw_line)
            if not content.strip():
                continue
            indent = len(content) - len(content.lstrip(" "))
            cleaned.append((lineno, indent, content[indent:]))

        if not cleaned:
            continue

        expanded_nodes = 0

        def _count_nodes_bounded(obj: Any, budget_left: int) -> int:
            if budget_left <= 0:
                raise _YamlSecurityError(f"YAML 展开后节点总数超过安全上限（{MAX_YAML_NODES}），疑似别名炸弹")
            if isinstance(obj, list):
                total = 1
                for item in obj:
                    total += _count_nodes_bounded(item, budget_left - total)
                return total
            if isinstance(obj, dict):
                total = 1
                for v in obj.values():
                    total += _count_nodes_bounded(v, budget_left - total)
                return total
            return 1

        def _resolve_val(val_str: str, lineno: int) -> Any:
            nonlocal alias_count, expanded_nodes
            s = val_str.strip()
            anchor_name: str | None = None
            if s.startswith("&"):
                parts = s.split(None, 1)
                anchor_name = parts[0][1:]
                s = parts[1] if len(parts) > 1 else ""
            if s.startswith("*"):
                alias_name = s[1:].split()[0]
                alias_count += 1
                if alias_count > MAX_ALIAS_EXPANSIONS:
                    raise _YamlSecurityError(f"YAML 别名展开次数超过安全上限（{MAX_ALIAS_EXPANSIONS}），疑似别名炸弹")
                if alias_name not in anchors:
                    raise _YamlSyntaxError(f"第 {lineno} 行引用了未定义的锚点 `*{alias_name}`")
                target_obj = anchors[alias_name]
                expanded_nodes += _count_nodes_bounded(target_obj, MAX_YAML_NODES - expanded_nodes)
                val = copy.deepcopy(target_obj)
                if anchor_name:
                    anchors[anchor_name] = copy.deepcopy(val)
                return val
            if s.startswith("[") and s.endswith("]") and "*" in s:
                inner = s[1:-1].strip()
                items = [_resolve_val(part, lineno) for part in inner.split(",")] if inner else []
                expanded_nodes += _count_nodes_bounded(items, MAX_YAML_NODES - expanded_nodes)
                if anchor_name:
                    anchors[anchor_name] = copy.deepcopy(items)
                return items
            if s.startswith("{") and s.endswith("}") and "*" in s:
                inner = s[1:-1].strip()
                mapping: dict[str, Any] = {}
                if inner:
                    for part in inner.split(","):
                        if ":" in part:
                            k, v = part.split(":", 1)
                            mapping[str(_parse_scalar(k))] = _resolve_val(v, lineno)
                expanded_nodes += _count_nodes_bounded(mapping, MAX_YAML_NODES - expanded_nodes)
                if anchor_name:
                    anchors[anchor_name] = copy.deepcopy(mapping)
                return mapping
            val = _parse_scalar(s)
            if anchor_name:
                anchors[anchor_name] = copy.deepcopy(val)
            return val

        def _parse_block(pos: int, base_indent: int, depth: int, path_prefix: str) -> tuple[Any, int]:
            nonlocal alias_count
            if depth > MAX_YAML_DEPTH:
                raise _YamlSecurityError(f"YAML 嵌套深度超过安全上限（{MAX_YAML_DEPTH}）")
            if pos >= len(cleaned):
                return None, pos

            lineno, indent, body = cleaned[pos]
            if body.startswith("- ") or body == "-":
                arr: list[Any] = []
                while pos < len(cleaned):
                    ln, ind, b = cleaned[pos]
                    if ind < base_indent:
                        break
                    if ind > base_indent:
                        raise _YamlSyntaxError(f"第 {ln} 行序列缩进异常")
                    if not (b.startswith("- ") or b == "-"):
                        break
                    item_rest = b[2:].strip() if b.startswith("- ") else ""
                    pos += 1
                    if not item_rest:
                        if pos < len(cleaned) and cleaned[pos][1] > ind:
                            child, pos = _parse_block(pos, cleaned[pos][1], depth + 1, f"{path_prefix}[{len(arr)}]")
                            arr.append(child)
                        else:
                            arr.append(None)
                    elif ":" in item_rest and not item_rest.startswith(("{", "[", '"', "'", "*")):
                        # Inline mapping item under `- key: val`
                        k_raw, v_raw = item_rest.split(":", 1)
                        k = str(_parse_scalar(k_raw))
                        obj: dict[str, Any] = {}
                        v_clean = v_raw.strip()
                        if v_clean:
                            obj[k] = _resolve_val(v_clean, ln)
                        elif pos < len(cleaned) and cleaned[pos][1] > ind + 2:
                            obj[k], pos = _parse_block(pos, cleaned[pos][1], depth + 1, f"{path_prefix}[{len(arr)}].{k}")
                        else:
                            obj[k] = None
                        # Consume sibling keys aligned at ind + 2
                        if pos < len(cleaned) and cleaned[pos][1] > ind and not cleaned[pos][2].startswith("- "):
                            sub_indent = cleaned[pos][1]
                            extra_map, pos = _parse_block(pos, sub_indent, depth + 1, f"{path_prefix}[{len(arr)}]")
                            if isinstance(extra_map, dict):
                                for ek, ev in extra_map.items():
                                    if ek in obj:
                                        duplicates.append({"doc": doc_idx, "key": f"{path_prefix}[{len(arr)}].{ek}", "line": ln})
                                    obj[ek] = ev
                        arr.append(obj)
                    else:
                        arr.append(_resolve_val(item_rest, ln))
                return arr, pos

            # Mapping block
            if ":" not in body or body.startswith(("{", "[", '"', "'")):
                return _resolve_val(body, lineno), pos + 1

            mapping: dict[str, Any] = {}
            while pos < len(cleaned):
                ln, ind, b = cleaned[pos]
                if ind < base_indent:
                    break
                if ind > base_indent:
                    raise _YamlSyntaxError(f"第 {ln} 行映射缩进异常（期望 {base_indent} 空格，实际 {ind} 空格）")
                if b.startswith("- ") or b == "-":
                    break
                if ":" not in b:
                    raise _YamlSyntaxError(f"第 {ln} 行缺少键值分隔符 `:`：{b[:60]}")
                k_raw, v_raw = b.split(":", 1)
                key = str(_parse_scalar(k_raw))
                v_clean = v_raw.strip()
                pos += 1

                anchor_name: str | None = None
                if v_clean.startswith("&"):
                    parts = v_clean.split(None, 1)
                    anchor_name = parts[0][1:]
                    v_clean = parts[1] if len(parts) > 1 else ""

                if key in mapping:
                    duplicates.append({"doc": doc_idx, "key": f"{path_prefix}.{key}" if path_prefix else key, "line": ln})

                if key == "<<" and v_clean.startswith("*"):
                    merged = _resolve_val(v_clean, ln)
                    if isinstance(merged, dict):
                        for mk, mv in merged.items():
                            mapping.setdefault(mk, mv)
                    continue

                if v_clean in {"|", ">", "|-", ">-", "|+", ">+"}:
                    block_lines: list[str] = []
                    block_indent: int | None = None
                    while pos < len(cleaned) and cleaned[pos][1] > ind:
                        if block_indent is None:
                            block_indent = cleaned[pos][1]
                        pad = " " * max(0, cleaned[pos][1] - block_indent)
                        block_lines.append(pad + cleaned[pos][2])
                        pos += 1
                    val: Any = ("\n" if v_clean.startswith("|") else " ").join(block_lines)
                elif not v_clean:
                    if pos < len(cleaned) and cleaned[pos][1] > ind:
                        val, pos = _parse_block(pos, cleaned[pos][1], depth + 1, f"{path_prefix}.{key}" if path_prefix else key)
                    else:
                        val = None
                else:
                    val = _resolve_val(v_clean, ln)

                if anchor_name:
                    anchors[anchor_name] = copy.deepcopy(val)
                mapping[key] = val

            return mapping, pos

        parsed_doc, _ = _parse_block(0, cleaned[0][1], 0, f"doc[{doc_idx}]")
        docs.append(parsed_doc)

    return docs, duplicates


def _safe_load_yaml_docs(text: str, side_label: str) -> tuple[list[Any], list[dict[str, Any]], str | None, bool]:
    """Load YAML documents safely with strict tag & alias-bomb defenses."""
    tag_err = _check_unsafe_tags(text)
    if tag_err:
        return [], [], f"{side_label} YAML 安全拦截：{tag_err}", True

    # Quick pre-check on raw alias density before parsing
    alias_hits = len(re.findall(r"(?:^|[\s,\[:])\*[A-Za-z0-9_-]+", text))
    if alias_hits > MAX_ALIAS_EXPANSIONS:
        return [], [], f"{side_label} YAML 安全拦截：别名引用数量（{alias_hits}）超过安全上限（{MAX_ALIAS_EXPANSIONS}）", True

    # Prefer PyYAML SafeLoader when available, with duplicate-key & alias/node-bomb guards; fall back to pure-Python safe parser
    try:
        import yaml  # type: ignore

        duplicates: list[dict[str, Any]] = []
        node_counter = [0]

        class _StrictSafeLoader(yaml.SafeLoader):
            pass

        def _bump_nodes(count: int = 1) -> None:
            node_counter[0] += count
            if node_counter[0] > MAX_YAML_NODES:
                raise _YamlSecurityError(f"YAML 展开后节点总数超过安全上限（{MAX_YAML_NODES}），疑似别名炸弹")

        # Inspect composed AST WITHOUT memoizing alias targets so billion-laughs DAG bombs
        # cannot bypass node-count limits via PyYAML's SafeConstructor object cache.
        def _guard_composed_tree(node: Any, depth: int = 0) -> None:
            if depth > MAX_YAML_DEPTH:
                raise _YamlSecurityError(f"YAML 嵌套深度超过安全上限（{MAX_YAML_DEPTH}）")
            _bump_nodes(1)
            if isinstance(node, yaml.SequenceNode):
                for item in node.value:
                    _guard_composed_tree(item, depth + 1)
            elif isinstance(node, yaml.MappingNode):
                for k_node, v_node in node.value:
                    _guard_composed_tree(k_node, depth + 1)
                    _guard_composed_tree(v_node, depth + 1)

        for ast_doc in yaml.compose_all(text, Loader=yaml.SafeLoader):
            if ast_doc is not None:
                _guard_composed_tree(ast_doc, 0)

        node_counter[0] = 0

        def _construct_mapping(loader: Any, node: Any, deep: bool = False) -> dict[str, Any]:
            _bump_nodes(1)
            mapping: dict[str, Any] = {}
            for key_node, value_node in node.value:
                _bump_nodes(1)
                key = loader.construct_object(key_node, deep=True)
                if key in mapping:
                    duplicates.append({"key": str(key), "line": key_node.start_mark.line + 1})
                mapping[key] = loader.construct_object(value_node, deep=True)
            return mapping

        def _construct_sequence(loader: Any, node: Any, deep: bool = False) -> list[Any]:
            _bump_nodes(1)
            seq_out: list[Any] = []
            for item_node in node.value:
                _bump_nodes(1)
                seq_out.append(loader.construct_object(item_node, deep=True))
            return seq_out

        _StrictSafeLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)
        _StrictSafeLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_SEQUENCE_TAG, _construct_sequence)
        docs = list(yaml.load_all(text, Loader=_StrictSafeLoader))
        return docs, duplicates, None, False
    except ImportError:
        pass
    except _YamlSecurityError as exc:
        return [], [], f"{side_label} YAML 安全拦截：{exc}", True
    except RecursionError:
        return [], [], f"{side_label} YAML 安全拦截：嵌套深度超过安全上限（{MAX_YAML_DEPTH}）", True
    except Exception as exc:
        return [], [], f"{side_label} YAML 语法错误：{exc}", False

    try:
        docs, duplicates = _parse_pure_python_yaml_docs(text)
        return docs, duplicates, None, False
    except _YamlSecurityError as exc:
        return [], [], f"{side_label} YAML 安全拦截：{exc}", True
    except _YamlSyntaxError as exc:
        return [], [], f"{side_label} YAML 语法错误：{exc}", False
    except Exception as exc:
        return [], [], f"{side_label} YAML 解析失败：{exc}", False


def _type_name(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, (int, float)):
        return "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, list):
        return "sequence"
    if isinstance(v, dict):
        return "mapping"
    return type(v).__name__


def _preview(v: Any, limit: int = 240) -> str:
    try:
        s = json.dumps(v, ensure_ascii=False, default=str)
    except Exception:
        s = str(v)
    return s if len(s) <= limit else s[: limit - 3] + "..."


def _numbers_equal(a: int | float, b: int | float, tol: float) -> bool:
    if isinstance(a, int) and isinstance(b, int):
        return abs(a - b) <= tol if tol > 0.0 else a == b
    try:
        da = Decimal(str(a))
        db = Decimal(str(b))
        if tol <= 0.0:
            return da == db
        return abs(da - db) <= Decimal(str(tol))
    except (InvalidOperation, ValueError):
        return abs(float(a) - float(b)) <= tol


def compare_yaml_bytes(
    *,
    baseline_bytes: bytes,
    target_bytes: bytes,
    options: dict[str, Any],
    engine_id: str,
    engine_version: str,
) -> dict[str, Any]:
    """Compare multi-document YAML safely with duplicate key, alias-bomb, and options support."""
    ignore_key_order = bool(options.get("ignoreKeyOrder", True))
    array_match_mode = str(options.get("arrayMatchMode") or "positional").lower()
    tol = float(options.get("numericTolerance") or 0.0)

    dec_a = decode_text_bytes(baseline_bytes)
    dec_b = decode_text_bytes(target_bytes)
    raw_diff = compute_line_diff(dec_a.text, dec_b.text, detect_moves=False)

    docs_a, dups_a, err_a, sec_a = _safe_load_yaml_docs(dec_a.text, "基准")
    docs_b, dups_b, err_b, sec_b = _safe_load_yaml_docs(dec_b.text, "目标")

    differences: list[UnifiedDifference] = []
    tree_nodes: list[dict[str, Any]] = []
    uninspected: list[dict[str, Any]] = []
    limitations: list[str] = list(dec_a.warnings) + list(dec_b.warnings)
    seq = 0

    if dec_a.hadDecodeErrors:
        uninspected.append({"side": "baseline", "reason": "encoding_decode_lossy", "detail": "基准 YAML 存在编码替换字符"})
    if dec_b.hadDecodeErrors:
        uninspected.append({"side": "target", "reason": "encoding_decode_lossy", "detail": "目标 YAML 存在编码替换字符"})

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
        side: str = "both",
        detector: str = "yaml_tree_diff",
    ) -> None:
        nonlocal seq
        seq += 1
        did = make_diff_id("yaml", seq, f"{path}:{change_type}")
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
                location=UnifiedLocation(side=side, locationType="json_path", path=path, regionLabel=path),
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
                        metadata={"yamlPath": path},
                    )
                ],
                extension={"yamlPath": path},
            )
        )

    if err_a:
        uninspected.append({"side": "baseline", "reason": "yaml_security_blocked" if sec_a else "yaml_syntax_error", "detail": err_a})
        _add_diff(
            category="security" if sec_a else "syntax",
            change_type="security_blocked" if sec_a else "parse_error",
            severity="critical",
            title="基准 YAML 安全拦截" if sec_a else "基准 YAML 解析失败",
            description=err_a,
            old_val=dec_a.text[:400],
            new_val="",
            path="doc[0]",
            side="baseline",
            detector="yaml_safe_guard",
        )
    if err_b:
        uninspected.append({"side": "target", "reason": "yaml_security_blocked" if sec_b else "yaml_syntax_error", "detail": err_b})
        _add_diff(
            category="security" if sec_b else "syntax",
            change_type="security_blocked" if sec_b else "parse_error",
            severity="critical",
            title="目标 YAML 安全拦截" if sec_b else "目标 YAML 解析失败",
            description=err_b,
            old_val="",
            new_val=dec_b.text[:400],
            path="doc[0]",
            side="target",
            detector="yaml_safe_guard",
        )

    for side_name, dups in (("baseline", dups_a), ("target", dups_b)):
        for dup in dups:
            _add_diff(
                category="integrity",
                change_type="duplicate_key",
                severity="high",
                title=f"{'基准' if side_name == 'baseline' else '目标'} YAML 存在重复键 `{dup['key']}`",
                description=f"第 {dup.get('line', '?')} 行检测到重复键 `{dup['key']}`，会导致前值被静默覆盖",
                old_val=str(dup["key"]) if side_name == "baseline" else "",
                new_val=str(dup["key"]) if side_name == "target" else "",
                path=str(dup["key"]),
                side=side_name,
                detector="yaml_duplicate_key_guard",
            )

    visited = 0
    truncated = False

    def _walk(a: Any, b: Any, path: str, depth: int) -> None:
        nonlocal visited, truncated
        visited += 1
        if visited > MAX_YAML_NODES or depth > MAX_YAML_DEPTH:
            truncated = True
            return

        ta, tb = _type_name(a), _type_name(b)
        if ta != tb:
            tree_nodes.append({"path": path, "depth": depth, "status": "type_changed", "baselineType": ta, "targetType": tb, "baselineValue": _preview(a, 160), "targetValue": _preview(b, 160)})
            _add_diff(
                category="type",
                change_type="type_changed",
                severity="high",
                title=f"类型变更：{path} ({ta} -> {tb})",
                description=f"{path} 类型从 {ta} 变更为 {tb}",
                old_val=_preview(a),
                new_val=_preview(b),
                path=path,
            )
            return

        if isinstance(a, dict) and isinstance(b, dict):
            if not ignore_key_order:
                common_a = [k for k in a if k in b]
                common_b = [k for k in b if k in a]
                if common_a != common_b:
                    _add_diff(
                        category="order",
                        change_type="reordered",
                        severity="low",
                        title=f"映射键顺序变更：{path}",
                        description=f"{path} 公共键顺序由 {common_a[:12]} 变为 {common_b[:12]}",
                        old_val=", ".join(str(k) for k in common_a),
                        new_val=", ".join(str(k) for k in common_b),
                        path=path,
                    )
            all_keys = list(a.keys()) + [k for k in b if k not in a]
            for k in all_keys:
                cpath = f"{path}.{k}"
                if k not in b:
                    tree_nodes.append({"path": cpath, "depth": depth + 1, "status": "removed", "baselineType": _type_name(a[k]), "targetType": "missing", "baselineValue": _preview(a[k], 160), "targetValue": ""})
                    _add_diff(
                        category="structure",
                        change_type="removed",
                        severity="medium",
                        title=f"删除键：{cpath}",
                        description=f"目标 YAML 中删除配置项 `{k}`",
                        old_val=_preview(a[k]),
                        new_val="",
                        path=cpath,
                        side="baseline",
                    )
                elif k not in a:
                    tree_nodes.append({"path": cpath, "depth": depth + 1, "status": "added", "baselineType": "missing", "targetType": _type_name(b[k]), "baselineValue": "", "targetValue": _preview(b[k], 160)})
                    _add_diff(
                        category="structure",
                        change_type="added",
                        severity="medium",
                        title=f"新增键：{cpath}",
                        description=f"目标 YAML 中新增配置项 `{k}`",
                        old_val="",
                        new_val=_preview(b[k]),
                        path=cpath,
                        side="target",
                    )
                else:
                    _walk(a[k], b[k], cpath, depth + 1)
            return

        if isinstance(a, list) and isinstance(b, list):
            if array_match_mode == "unordered":
                sigs_a = [json.dumps(x, sort_keys=True, ensure_ascii=False, default=str) for x in a]
                sigs_b = [json.dumps(x, sort_keys=True, ensure_ascii=False, default=str) for x in b]
                rem_b = list(sigs_b)
                for idx, sa in enumerate(sigs_a):
                    if sa in rem_b:
                        rem_b.remove(sa)
                    else:
                        cpath = f"{path}[{idx}]"
                        _add_diff(
                            category="structure",
                            change_type="removed",
                            severity="medium",
                            title=f"删除序列项（无序集合）：{cpath}",
                            description="目标序列中缺失该元素",
                            old_val=_preview(a[idx]),
                            new_val="",
                            path=cpath,
                            side="baseline",
                        )
                rem_a = list(sigs_a)
                for idx, sb in enumerate(sigs_b):
                    if sb in rem_a:
                        rem_a.remove(sb)
                    else:
                        cpath = f"{path}[{idx}]"
                        _add_diff(
                            category="structure",
                            change_type="added",
                            severity="medium",
                            title=f"新增序列项（无序集合）：{cpath}",
                            description="目标序列中新增该元素",
                            old_val="",
                            new_val=_preview(b[idx]),
                            path=cpath,
                            side="target",
                        )
                return

            for idx in range(max(len(a), len(b))):
                cpath = f"{path}[{idx}]"
                if idx >= len(b):
                    tree_nodes.append({"path": cpath, "depth": depth + 1, "status": "removed", "baselineType": _type_name(a[idx]), "targetType": "missing", "baselineValue": _preview(a[idx], 160), "targetValue": ""})
                    _add_diff(
                        category="structure",
                        change_type="removed",
                        severity="medium",
                        title=f"删除序列项：{cpath}",
                        description=f"序列移除索引 {idx}",
                        old_val=_preview(a[idx]),
                        new_val="",
                        path=cpath,
                        side="baseline",
                    )
                elif idx >= len(a):
                    tree_nodes.append({"path": cpath, "depth": depth + 1, "status": "added", "baselineType": "missing", "targetType": _type_name(b[idx]), "baselineValue": "", "targetValue": _preview(b[idx], 160)})
                    _add_diff(
                        category="structure",
                        change_type="added",
                        severity="medium",
                        title=f"新增序列项：{cpath}",
                        description=f"序列新增索引 {idx}",
                        old_val="",
                        new_val=_preview(b[idx]),
                        path=cpath,
                        side="target",
                    )
                else:
                    _walk(a[idx], b[idx], cpath, depth + 1)
            return

        if ta == "number":
            is_eq = _numbers_equal(a, b, tol)
        else:
            is_eq = a == b

        if not is_eq:
            tree_nodes.append({"path": path, "depth": depth, "status": "modified", "baselineType": ta, "targetType": tb, "baselineValue": _preview(a, 160), "targetValue": _preview(b, 160)})
            _add_diff(
                category="numeric" if ta == "number" else "value",
                change_type="modified",
                severity="high" if ta == "number" else "medium",
                title=f"配置值变更：{path}",
                description=f"{path} 值由 {_preview(a, 80)} 变更为 {_preview(b, 80)}",
                old_val=_preview(a),
                new_val=_preview(b),
                path=path,
            )
        elif len(tree_nodes) < 1500:
            tree_nodes.append({"path": path, "depth": depth, "status": "equal", "baselineType": ta, "targetType": tb, "baselineValue": _preview(a, 160), "targetValue": _preview(b, 160)})

    if not err_a and not err_b:
        max_docs = max(len(docs_a), len(docs_b))
        for doc_idx in range(max_docs):
            prefix = f"doc[{doc_idx}]"
            if doc_idx >= len(docs_b):
                _add_diff(
                    category="structure",
                    change_type="removed",
                    severity="high",
                    title=f"删除 YAML 文档分段：{prefix}",
                    description=f"基准 YAML 包含 {len(docs_a)} 个文档，目标仅包含 {len(docs_b)} 个文档",
                    old_val=_preview(docs_a[doc_idx]),
                    new_val="",
                    path=prefix,
                    side="baseline",
                )
            elif doc_idx >= len(docs_a):
                _add_diff(
                    category="structure",
                    change_type="added",
                    severity="high",
                    title=f"新增 YAML 文档分段：{prefix}",
                    description=f"目标 YAML 新增第 {doc_idx + 1} 个文档分段",
                    old_val="",
                    new_val=_preview(docs_b[doc_idx]),
                    path=prefix,
                    side="target",
                )
            else:
                _walk(docs_a[doc_idx], docs_b[doc_idx], prefix, 0)

    if truncated:
        limitations.append(f"YAML 节点数或嵌套深度超过上限（{MAX_YAML_NODES} 节点 / {MAX_YAML_DEPTH} 层），超出部分未展开")
        uninspected.append({"side": "both", "reason": "node_limit_exceeded", "detail": f"超过 {MAX_YAML_NODES} 节点或 {MAX_YAML_DEPTH} 层上限"})

    has_error = bool(err_a or err_b)
    completeness = "incomplete" if has_error else ("partial" if (truncated or uninspected) else "complete")
    coverage = UnifiedCoverageLedger(
        completeness=completeness,
        isComplete=(completeness == "complete"),
        inspectedUnits=visited,
        totalUnits=visited,
        uninspectedRegions=uninspected,
        channels={"yamlSafeParser": "blocked_or_failed" if has_error else "complete", "aliasBombCap": MAX_ALIAS_EXPANSIONS},
        limitations=limitations,
    )

    return {
        "subformat": "yaml",
        "differences": differences,
        "coverage": coverage,
        "hasBlockingError": has_error,
        "requiresReview": bool(dups_a or dups_b),
        "errorMessage": "; ".join(e for e in (err_a, err_b) if e),
        "extensionPayload": {
            "subformat": "yaml",
            "documentCount": {"baseline": len(docs_a), "target": len(docs_b)},
            "treeNodes": tree_nodes[:2000],
            "duplicateKeys": {"baseline": dups_a, "target": dups_b},
            "stats": {
                "visitedNodes": visited,
                "baselineDocs": len(docs_a),
                "targetDocs": len(docs_b),
                "baselineEncoding": dec_a.encoding,
                "targetEncoding": dec_b.encoding,
            },
            "rawAlignedRows": raw_diff["alignedRows"][:2000],
        },
    }

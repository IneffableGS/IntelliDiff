"""XML Structured Data Comparison Sub-Engine (`xml_v1` inside `structured_v1`).

Security & Functional Guarantees:
- **Strict XXE & Entity-Expansion Defense**: Pre-parse scanner rejects `<!DOCTYPE`,
  `<!ENTITY`, external `SYSTEM`/`PUBLIC` DTDs before `xml.etree.ElementTree` parses.
  Zero external network access.
- Compares XML declaration (`version`, `encoding`, `standalone`), namespaces,
  elements, attributes, text content, optional comments, and sibling node moves.
- Emits exact XPath locations (`/root/item[2]/@id`) and `namespaceUri`.
- Fail-Closed on syntax or security rejection.
"""

from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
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

_UNSAFE_XML_PATTERN = re.compile(r"<!\s*(DOCTYPE|ENTITY|ELEMENT|ATTLIST|NOTATION)\b", re.IGNORECASE)
_XML_DECL_RE = re.compile(r"^\s*<\?xml\s+([^?>]+)\?>", re.IGNORECASE)
_XML_COMMENT_RE = re.compile(r"<!--(.*?)-->", re.DOTALL)
_ATTR_PAIR_RE = re.compile(r"""(\w+)\s*=\s*["']([^"']*)["']""")
MAX_XML_NODES = 60000
MAX_XML_DEPTH = 128


def _split_tag(tag: str) -> tuple[str, str]:
    """Split Clark-notation `{uri}local` into `(namespace_uri, local_name)`."""
    if tag.startswith("{") and "}" in tag:
        idx = tag.index("}")
        return tag[1:idx], tag[idx + 1 :]
    return "", tag


def _extract_xml_decl(text: str) -> dict[str, str]:
    m = _XML_DECL_RE.match(text)
    if not m:
        return {}
    return {k.lower(): v for k, v in _ATTR_PAIR_RE.findall(m.group(1))}


def _extract_comments(text: str) -> list[str]:
    return [c.strip() for c in _XML_COMMENT_RE.findall(text)]


def _element_signature(elem: ET.Element, *, ignore_whitespace: bool = True, _depth: int = 0) -> str:
    """Full canonical subtree SHA-256 fingerprint so sibling move detection never drops nested diffs."""
    if _depth > MAX_XML_DEPTH:
        raise RecursionError("XML depth limit exceeded")
    ns, local = _split_tag(elem.tag)
    attrs = sorted((k, v) for k, v in elem.attrib.items())
    txt = (elem.text or "").strip() if ignore_whitespace else (elem.text or "")
    tail = (elem.tail or "").strip() if ignore_whitespace else (elem.tail or "")
    child_sigs = [_element_signature(c, ignore_whitespace=ignore_whitespace, _depth=_depth + 1) for c in elem]
    payload = f"{ns}:{local}|{attrs}|{txt}|{tail}|{child_sigs}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _safe_parse_xml(text: str, side_label: str) -> tuple[ET.Element | None, str | None, bool]:
    """Parse XML strictly forbidding DTD/ENTITY/ELEMENT/ATTLIST/NOTATION (XXE/Billion-Laughs defense)."""
    if _UNSAFE_XML_PATTERN.search(text):
        return (
            None,
            f"{side_label} XML 包含禁止的 DTD / ENTITY 声明（安全策略已拦截，防止 XXE 与实体扩展攻击）",
            True,
        )
    try:
        root = ET.fromstring(text)
        return root, None, False
    except RecursionError:
        return None, f"{side_label} XML 嵌套深度超过安全上限（{MAX_XML_DEPTH} 层），已触发 Fail-Closed 拦截", True
    except ET.ParseError as exc:
        return None, f"{side_label} XML 语法错误：{exc}", False


def compare_xml_bytes(
    *,
    baseline_bytes: bytes,
    target_bytes: bytes,
    options: dict[str, Any],
    engine_id: str,
    engine_version: str,
) -> dict[str, Any]:
    """Compare two XML byte payloads with XXE defense and XPath/namespace tracking."""
    dec_a = decode_text_bytes(baseline_bytes)
    dec_b = decode_text_bytes(target_bytes)
    raw_diff = compute_line_diff(dec_a.text, dec_b.text, detect_moves=False)

    ignore_comments = bool(options.get("ignoreComments", False))
    ignore_order = bool(options.get("ignoreOrder", False))
    ignore_whitespace = bool(options.get("ignoreWhitespace", True))

    decl_a = _extract_xml_decl(dec_a.text)
    decl_b = _extract_xml_decl(dec_b.text)
    root_a, err_a, sec_a = _safe_parse_xml(dec_a.text, "基准")
    root_b, err_b, sec_b = _safe_parse_xml(dec_b.text, "目标")

    differences: list[UnifiedDifference] = []
    tree_nodes: list[dict[str, Any]] = []
    uninspected: list[dict[str, Any]] = []
    limitations: list[str] = list(dec_a.warnings) + list(dec_b.warnings)
    if dec_a.hadDecodeErrors:
        uninspected.append({"side": "baseline", "reason": "encoding_decode_lossy", "detail": "基准 XML 存在无法无损解码的字节"})
    if dec_b.hadDecodeErrors:
        uninspected.append({"side": "target", "reason": "encoding_decode_lossy", "detail": "目标 XML 存在无法无损解码的字节"})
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
        xpath: str,
        namespace_uri: str = "",
        side: str = "both",
        detector: str = "xml_tree_diff",
    ) -> None:
        nonlocal seq
        seq += 1
        did = make_diff_id("xml", seq, f"{xpath}:{change_type}")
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
                    locationType="xml_xpath",
                    path=xpath,
                    namespaceUri=namespace_uri or None,
                    regionLabel=xpath,
                ),
                provenance=Provenance(
                    engineId=engine_id,
                    engineVersion=engine_version,
                    detector=detector,
                    channel="structured_data",
                ),
                confidence=deterministic_confidence(),
                evidences=[
                    UnifiedEvidence(
                        evidenceId=f"ev-{did}",
                        evidenceType="object_ref",
                        detector=detector,
                        summary=description,
                        baselineSnippet=old_val[:500] or None,
                        targetSnippet=new_val[:500] or None,
                        metadata={"xpath": xpath, "namespaceUri": namespace_uri or None},
                    )
                ],
                extension={"xpath": xpath, "namespaceUri": namespace_uri or None},
            )
        )

    if err_a:
        uninspected.append({"side": "baseline", "reason": "xml_security_blocked" if sec_a else "xml_syntax_error", "detail": err_a})
        _add_diff(
            category="security" if sec_a else "syntax",
            change_type="security_blocked" if sec_a else "parse_error",
            severity="critical",
            title="基准 XML 安全拦截" if sec_a else "基准 XML 解析失败",
            description=err_a,
            old_val=dec_a.text[:400],
            new_val="",
            xpath="/",
            side="baseline",
            detector="xml_xxe_guard" if sec_a else "xml_parser",
        )
    if err_b:
        uninspected.append({"side": "target", "reason": "xml_security_blocked" if sec_b else "xml_syntax_error", "detail": err_b})
        _add_diff(
            category="security" if sec_b else "syntax",
            change_type="security_blocked" if sec_b else "parse_error",
            severity="critical",
            title="目标 XML 安全拦截" if sec_b else "目标 XML 解析失败",
            description=err_b,
            old_val="",
            new_val=dec_b.text[:400],
            xpath="/",
            side="target",
            detector="xml_xxe_guard" if sec_b else "xml_parser",
        )

    # XML declaration differences
    if not err_a and not err_b and decl_a != decl_b:
        _add_diff(
            category="metadata",
            change_type="modified",
            severity="low",
            title="XML 声明属性差异",
            description=f"XML 声明由 {decl_a or '无'} 变更为 {decl_b or '无'}",
            old_val=str(decl_a or "无声明"),
            new_val=str(decl_b or "无声明"),
            xpath="/?xml",
            detector="xml_decl_diff",
        )

    # Comment differences
    if not err_a and not err_b and not ignore_comments:
        comments_a = _extract_comments(dec_a.text)
        comments_b = _extract_comments(dec_b.text)
        if comments_a != comments_b:
            _add_diff(
                category="comment",
                change_type="modified",
                severity="low",
                title="XML 注释内容差异",
                description=f"注释数量/内容变更（基准 {len(comments_a)} 条 -> 目标 {len(comments_b)} 条）",
                old_val="\n".join(comments_a[:10]),
                new_val="\n".join(comments_b[:10]),
                xpath="//comment()",
                detector="xml_comment_diff",
            )

    visited = 0
    truncated = False
    depth_exceeded = False

    def _norm_text(s: str | None) -> str:
        t = s or ""
        return t.strip() if ignore_whitespace else t

    def _walk(ea: ET.Element, eb: ET.Element, xpath: str, depth: int) -> None:
        nonlocal visited, truncated, depth_exceeded
        if depth > MAX_XML_DEPTH:
            depth_exceeded = True
            return
        visited += 1
        if visited > MAX_XML_NODES:
            truncated = True
            return

        ns_a, local_a = _split_tag(ea.tag)
        ns_b, local_b = _split_tag(eb.tag)

        if local_a != local_b or ns_a != ns_b:
            tree_nodes.append(
                {
                    "path": xpath,
                    "depth": depth,
                    "status": "modified",
                    "baselineValue": f"<{local_a}>" + (f" [{ns_a}]" if ns_a else ""),
                    "targetValue": f"<{local_b}>" + (f" [{ns_b}]" if ns_b else ""),
                    "namespaceUri": ns_b or ns_a,
                }
            )
            _add_diff(
                category="namespace" if (local_a == local_b and ns_a != ns_b) else "structure",
                change_type="modified",
                severity="high",
                title=f"节点命名空间/标签变更：{xpath}",
                description=f"标签由 {ea.tag} 变更为 {eb.tag}",
                old_val=ea.tag,
                new_val=eb.tag,
                xpath=xpath,
                namespace_uri=ns_b or ns_a,
            )
            return

        # Attributes diff
        attrs_a = dict(ea.attrib)
        attrs_b = dict(eb.attrib)
        all_attrs = list(attrs_a.keys()) + [k for k in attrs_b if k not in attrs_a]
        for attr in all_attrs:
            ans, alocal = _split_tag(attr)
            attr_xpath = f"{xpath}/@{alocal}"
            if attr not in attrs_b:
                _add_diff(
                    category="attribute",
                    change_type="removed",
                    severity="medium",
                    title=f"删除属性：{attr_xpath}",
                    description=f"节点 {xpath} 删除属性 `{alocal}`",
                    old_val=attrs_a[attr],
                    new_val="",
                    xpath=attr_xpath,
                    namespace_uri=ans or ns_a,
                    side="baseline",
                )
            elif attr not in attrs_a:
                _add_diff(
                    category="attribute",
                    change_type="added",
                    severity="medium",
                    title=f"新增属性：{attr_xpath}",
                    description=f"节点 {xpath} 新增属性 `{alocal}`",
                    old_val="",
                    new_val=attrs_b[attr],
                    xpath=attr_xpath,
                    namespace_uri=ans or ns_b,
                    side="target",
                )
            elif attrs_a[attr] != attrs_b[attr]:
                _add_diff(
                    category="attribute",
                    change_type="modified",
                    severity="medium",
                    title=f"属性变更：{attr_xpath}",
                    description=f"属性 `{alocal}` 值由 `{attrs_a[attr]}` 变更为 `{attrs_b[attr]}`",
                    old_val=attrs_a[attr],
                    new_val=attrs_b[attr],
                    xpath=attr_xpath,
                    namespace_uri=ans or ns_b,
                )

        # Text diff
        txt_a = _norm_text(ea.text)
        txt_b = _norm_text(eb.text)
        if txt_a != txt_b:
            tree_nodes.append(
                {
                    "path": xpath,
                    "depth": depth,
                    "status": "modified",
                    "baselineValue": txt_a[:180],
                    "targetValue": txt_b[:180],
                    "namespaceUri": ns_a,
                }
            )
            _add_diff(
                category="value",
                change_type="modified",
                severity="medium",
                title=f"节点文本变更：{xpath}",
                description=f"节点 {xpath} 的文本内容发生变更",
                old_val=txt_a,
                new_val=txt_b,
                xpath=xpath,
                namespace_uri=ns_a,
            )
        elif len(tree_nodes) < 1500:
            tree_nodes.append(
                {
                    "path": xpath,
                    "depth": depth,
                    "status": "equal",
                    "baselineValue": txt_a[:120],
                    "targetValue": txt_b[:120],
                    "namespaceUri": ns_a,
                }
            )

        # Child elements comparison (supports order-insensitive & move detection)
        children_a = list(ea)
        children_b = list(eb)
        if ignore_order:
            children_a = sorted(children_a, key=lambda c: _element_signature(c, ignore_whitespace=ignore_whitespace))
            children_b = sorted(children_b, key=lambda c: _element_signature(c, ignore_whitespace=ignore_whitespace))

        # Detect moved siblings ONLY when full canonical subtrees match identically at different positions
        sigs_a = [_element_signature(c, ignore_whitespace=ignore_whitespace) for c in children_a]
        sigs_b = [_element_signature(c, ignore_whitespace=ignore_whitespace) for c in children_b]
        if not ignore_order and len(children_a) == len(children_b) and sigs_a != sigs_b and sorted(sigs_a) == sorted(sigs_b):
            for idx, (ca, cb) in enumerate(zip(children_a, children_b), start=1):
                if sigs_a[idx - 1] != sigs_b[idx - 1]:
                    _, loc_c = _split_tag(ca.tag)
                    cpath = f"{xpath}/{loc_c}[{idx}]"
                    _add_diff(
                        category="move",
                        change_type="moved",
                        severity="low",
                        title=f"子节点顺序移动：{cpath}",
                        description=f"{xpath} 下子节点集合内容相同但位置发生重排（位置 #{idx}）",
                        old_val=ET.tostring(ca, encoding="unicode")[:300],
                        new_val=ET.tostring(cb, encoding="unicode")[:300],
                        xpath=cpath,
                        namespace_uri=_split_tag(ca.tag)[0],
                    )
            return

        # Group by tag occurrence index for clean XPath addressing
        max_c = max(len(children_a), len(children_b))
        tag_counts: dict[str, int] = {}
        for idx in range(max_c):
            ca = children_a[idx] if idx < len(children_a) else None
            cb = children_b[idx] if idx < len(children_b) else None
            ref = ca if ca is not None else cb
            assert ref is not None
            cns, clocal = _split_tag(ref.tag)
            tag_counts[clocal] = tag_counts.get(clocal, 0) + 1
            cxpath = f"{xpath}/{clocal}[{tag_counts[clocal]}]"

            if ca is not None and cb is None:
                tree_nodes.append(
                    {"path": cxpath, "depth": depth + 1, "status": "removed", "baselineValue": ET.tostring(ca, encoding="unicode")[:180], "targetValue": "", "namespaceUri": cns}
                )
                _add_diff(
                    category="structure",
                    change_type="removed",
                    severity="medium",
                    title=f"删除子节点：{cxpath}",
                    description=f"目标 XML 中移除节点 {cxpath}",
                    old_val=ET.tostring(ca, encoding="unicode")[:600],
                    new_val="",
                    xpath=cxpath,
                    namespace_uri=cns,
                    side="baseline",
                )
            elif ca is None and cb is not None:
                tree_nodes.append(
                    {"path": cxpath, "depth": depth + 1, "status": "added", "baselineValue": "", "targetValue": ET.tostring(cb, encoding="unicode")[:180], "namespaceUri": cns}
                )
                _add_diff(
                    category="structure",
                    change_type="added",
                    severity="medium",
                    title=f"新增子节点：{cxpath}",
                    description=f"目标 XML 中新增节点 {cxpath}",
                    old_val="",
                    new_val=ET.tostring(cb, encoding="unicode")[:600],
                    xpath=cxpath,
                    namespace_uri=cns,
                    side="target",
                )
            elif ca is not None and cb is not None:
                _walk(ca, cb, cxpath, depth + 1)
                # Mixed-content tail text after child element (e.g. <p>Pay <b>100</b> USD</p>)
                tail_a = _norm_text(ca.tail)
                tail_b = _norm_text(cb.tail)
                if tail_a != tail_b:
                    tail_xpath = f"{cxpath}/following-sibling::text()[1]"
                    tree_nodes.append(
                        {
                            "path": tail_xpath,
                            "depth": depth + 1,
                            "status": "modified",
                            "baselineValue": tail_a[:180],
                            "targetValue": tail_b[:180],
                            "namespaceUri": cns,
                        }
                    )
                    _add_diff(
                        category="value",
                        change_type="modified",
                        severity="medium",
                        title=f"混合内容尾部文本变更：{cxpath}",
                        description=f"节点 {cxpath} 后的混合文本内容发生变更",
                        old_val=tail_a,
                        new_val=tail_b,
                        xpath=tail_xpath,
                        namespace_uri=cns,
                    )

    if root_a is not None and root_b is not None:
        _, root_local = _split_tag(root_a.tag)
        try:
            _walk(root_a, root_b, f"/{root_local}", 0)
        except RecursionError:
            depth_exceeded = True

    if depth_exceeded:
        msg = f"XML 嵌套深度超过安全上限（{MAX_XML_DEPTH} 层），已触发 Fail-Closed 拦截"
        limitations.append(msg)
        uninspected.append({"side": "both", "reason": "xml_depth_exceeded", "detail": msg})
        _add_diff(
            category="security",
            change_type="depth_limit_exceeded",
            severity="critical",
            title="XML 嵌套深度超限",
            description=msg,
            old_val="",
            new_val="",
            xpath="/",
            detector="xml_depth_guard",
        )

    if truncated:
        limitations.append(f"XML 节点数超过单次遍历上限（{MAX_XML_NODES}），超出部分未展开")
        uninspected.append({"side": "both", "reason": "node_limit_exceeded", "detail": f"超过 {MAX_XML_NODES} 节点上限"})

    has_error = bool(err_a or err_b or depth_exceeded)
    completeness = "incomplete" if has_error else ("partial" if (truncated or uninspected) else "complete")
    coverage = UnifiedCoverageLedger(
        completeness=completeness,
        isComplete=(completeness == "complete"),
        inspectedUnits=visited,
        totalUnits=visited,
        uninspectedRegions=uninspected,
        channels={"xmlParser": "blocked_or_failed" if has_error else "complete", "xxeDefense": "active"},
        limitations=limitations,
    )

    return {
        "subformat": "xml",
        "differences": differences,
        "coverage": coverage,
        "hasBlockingError": has_error,
        "requiresReview": False,
        "errorMessage": "; ".join(e for e in (err_a, err_b, f"XML 嵌套深度超过 {MAX_XML_DEPTH} 层" if depth_exceeded else "") if e),
        "extensionPayload": {
            "subformat": "xml",
            "declaration": {"baseline": decl_a, "target": decl_b},
            "treeNodes": tree_nodes[:2000],
            "stats": {
                "visitedNodes": visited,
                "baselineEncoding": dec_a.encoding,
                "targetEncoding": dec_b.encoding,
                "xxeDefense": "strict_dtd_entity_blocked",
            },
            "rawAlignedRows": raw_diff["alignedRows"][:2000],
        },
    }

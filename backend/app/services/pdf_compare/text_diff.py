from __future__ import annotations

import re
from typing import Any

from rapidfuzz.distance import Levenshtein

from app.services.pdf_compare.normalize import (
    BUSINESS_KV_LABEL_RE,
    INSURER_ENTITY_RE,
    NEGATION_TOKEN_RE,
    SUBSTANTIVE_TERM_RE,
    are_semantically_equivalent_text,
    extract_changed_spans,
    font_key,
    is_page_footer,
    looks_business,
    normalize_checkbox_semantics,
    normalize_text,
    normalize_text_with_pua,
    tokens_differ,
)
from app.services.pdf_compare.reflow import diff_reflow_window, select_reflow_windows


def _pct(bbox: list[float] | None, width: float, height: float) -> dict[str, float] | None:
    if not bbox or width <= 0 or height <= 0:
        return None
    x0, y0, x1, y1 = bbox
    return {
        "x": round(max(0.0, x0 / width * 100), 2),
        "y": round(max(0.0, y0 / height * 100), 2),
        "w": round(max(0.0, (x1 - x0) / width * 100), 2),
        "h": round(max(0.0, (y1 - y0) / height * 100), 2),
    }


def _pdf_box(bbox: list[float] | None) -> dict[str, float] | None:
    if not bbox:
        return None
    return {"x0": bbox[0], "y0": bbox[1], "x1": bbox[2], "y1": bbox[3]}


def _shift(left: list[float] | None, right: list[float] | None) -> tuple[float, float]:
    if not left or not right:
        return (0.0, 0.0)
    return (abs(left[0] - right[0]), abs(left[1] - right[1]))


def _normalized_shift(
    left: list[float] | None,
    right: list[float] | None,
    old_size: tuple[float, float],
    new_size: tuple[float, float],
) -> tuple[float, float]:
    if not left or not right:
        return (0.0, 0.0)
    if (
        old_size[0] > 0
        and new_size[0] > 0
        and old_size[1] > 0
        and new_size[1] > 0
        and (abs(old_size[0] - new_size[0]) > 2.0 or abs(old_size[1] - new_size[1]) > 2.0)
    ):
        dx = abs(left[0] / old_size[0] - right[0] / new_size[0]) * old_size[0]
        dy = abs(left[1] / old_size[1] - right[1] / new_size[1]) * old_size[1]
        return (dx, dy)
    return _shift(left, right)


_QUOTED_TITLE_RE = re.compile(r"《[^》]{2,80}》")
_LIST_PREFIX_RE = re.compile(r"\d{1,2}[.,、)]")


def _span_overlaps_entity_or_title(text_norm: str, start: int, end: int) -> str:
    if not text_norm:
        return ""
    for m in INSURER_ENTITY_RE.finditer(text_norm):
        if m.start() < end and start < m.end():
            return "insurer_entity_change"
    for m in _QUOTED_TITLE_RE.finditer(text_norm):
        if m.start() < end and start < m.end():
            return "quoted_title_change"
    kv = BUSINESS_KV_LABEL_RE.match(text_norm)
    if kv and end > kv.start():
        return "business_kv_change"
    return ""


def _span_overlaps_substantive_term(text_norm: str, start: int, end: int) -> bool:
    if not text_norm:
        return False
    for m in SUBSTANTIVE_TERM_RE.finditer(text_norm):
        if end > start:
            if m.start() < end and start < m.end():
                return True
        elif m.start() < start < m.end():
            return True
    return False


def _classify_with_evidence(
    old_text: str,
    new_text: str,
    *,
    old_fonts: list[str] | set[str] | None = None,
    new_fonts: list[str] | set[str] | None = None,
    old_bbox: list[float] | None = None,
    new_bbox: list[float] | None = None,
    old_page_size: tuple[float, float] | None = None,
    new_page_size: tuple[float, float] | None = None,
    strict_mode: bool = False,
) -> tuple[str, str, dict[str, Any]]:
    old_norm, _ = normalize_text_with_pua(old_text, fonts=old_fonts)
    new_norm, _ = normalize_text_with_pua(new_text, fonts=new_fonts)
    spans = extract_changed_spans(old_text, new_text, old_fonts=old_fonts, new_fonts=new_fonts)
    changed_chars = sum(max(len(s["old"]), len(s["new"])) for s in spans)

    # 1. Pure page-number footer / vertical margin sidebar additions/deletions/updates.
    # In strict mode, fixed regions (header/footer/page number) MUST NOT be downgraded to low noise.
    old_footer = is_page_footer(old_norm, bbox=old_bbox, page_size=old_page_size)
    new_footer = is_page_footer(new_norm, bbox=new_bbox, page_size=new_page_size)
    if (old_footer or new_footer) and (not old_norm or old_footer) and (not new_norm or new_footer):
        if strict_mode:
            return (
                "text",
                "medium",
                {
                    "changedSpans": spans,
                    "changedChars": changed_chars,
                    "riskReason": "strict_fixed_zone_footer_change",
                    "strictMode": True,
                    "rawOld": old_text,
                    "rawNew": new_text,
                },
            )
        return (
            "text",
            "low",
            {"changedSpans": spans, "changedChars": changed_chars, "riskReason": "page_number_footer"},
        )

    # 1b. Semantically identical after checkbox/currency/date/punctuation canonicalization
    # In strict mode, retain raw display formatting difference rather than marking informational.
    sem_eq, sem_reason = are_semantically_equivalent_text(
        old_text, new_text, old_fonts=old_fonts, new_fonts=new_fonts
    )
    if sem_eq:
        if strict_mode:
            return (
                "technical",
                "medium",
                {
                    "kind": "formatting",
                    "changedSpans": spans,
                    "changedChars": changed_chars,
                    "riskReason": sem_reason or "strict_display_format_change",
                    "strictMode": True,
                    "rawOld": old_text,
                    "rawNew": new_text,
                    "normalizedOld": old_norm,
                    "normalizedNew": new_norm,
                },
            )
        return (
            "text",
            "low",
            {
                "changedSpans": spans,
                "changedChars": changed_chars,
                "riskReason": sem_reason or "semantic_equivalent_format",
                "informational": True,
            },
        )

    # 1c. Checkbox selection state change (e.g. Old has checked option 'R银行自动转账', New has no checkmark)
    if old_norm and new_norm:
        old_cb = normalize_checkbox_semantics(old_text, fonts=old_fonts)
        new_cb = normalize_checkbox_semantics(new_text, fonts=new_fonts)
        if ("✓" in old_cb) != ("✓" in new_cb):
            return (
                "business_content",
                "high",
                {"changedSpans": spans, "changedChars": changed_chars, "riskReason": "checkbox_selection_change"},
            )

    # 2a. Pure list-number prefix difference (e.g. "1.瑞众..." vs "瑞众...", "特别约定:1.瑞众..." vs "特别约定:瑞众...")
    # Strictly requires clause/colon start boundary, rejects numeric/unit suffixes, and confirms no other token differs.
    if old_norm and new_norm and len(spans) == 1:
        sp = spans[0]
        added_or_removed = sp["old"] or sp["new"]
        if (not sp["old"] or not sp["new"]) and _LIST_PREFIX_RE.fullmatch(added_or_removed):
            src_str = old_norm if sp["old"] else new_norm
            span_start, span_end = sp["oldSpan"] if sp["old"] else sp["newSpan"]
            prev_ch = src_str[span_start - 1] if span_start > 0 else ""
            next_ch = src_str[span_end] if span_end < len(src_str) else ""
            at_boundary = span_start == 0 or prev_ch in ":;。！？；\n"
            unit_suffix = next_ch in "元万千百亿%年月日天周岁份期倍次"
            if at_boundary and not prev_ch.isdigit() and not next_ch.isdigit() and not unit_suffix:
                if strict_mode:
                    return (
                        "text",
                        "medium",
                        {
                            "changedSpans": spans,
                            "changedChars": changed_chars,
                            "riskReason": "strict_list_prefix_change",
                            "strictMode": True,
                            "rawOld": old_text,
                            "rawNew": new_text,
                        },
                    )
                return (
                    "text",
                    "low",
                    {
                        "changedSpans": spans,
                        "changedChars": changed_chars,
                        "riskReason": "list_prefix_only",
                        "informational": True,
                    },
                )

    # 2b. Numeric/date/ID/amount/short-integer token mutation
    if tokens_differ(old_text, new_text):
        return (
            "numeric",
            "high",
            {"changedSpans": spans, "changedChars": changed_chars, "riskReason": "numeric_token_change"},
        )

    # 3. Inspect ACTUAL changed substrings & their immediate entities instead of the whole sentence.
    substantive_reason = ""
    if not old_norm or not new_norm:
        present = old_norm or new_norm
        if looks_business(present) or INSURER_ENTITY_RE.search(present) or SUBSTANTIVE_TERM_RE.search(present):
            substantive_reason = "substantive_addition_or_deletion"
    else:
        for sp in spans:
            c_old = sp["old"]
            c_new = sp["new"]
            oi1, oi2 = sp["oldSpan"]
            ni1, ni2 = sp["newSpan"]
            if NEGATION_TOKEN_RE.search(c_old) or NEGATION_TOKEN_RE.search(c_new):
                substantive_reason = "negation_or_polarity_change"
                break
            if SUBSTANTIVE_TERM_RE.search(c_old) or SUBSTANTIVE_TERM_RE.search(c_new):
                substantive_reason = "substantive_term_change"
                break
            if _span_overlaps_substantive_term(old_norm, oi1, oi2) or _span_overlaps_substantive_term(new_norm, ni1, ni2):
                substantive_reason = "substantive_phrase_change"
                break
            old_ctx_reason = _span_overlaps_entity_or_title(old_norm, oi1, oi2)
            if old_ctx_reason:
                substantive_reason = old_ctx_reason
                break
            new_ctx_reason = _span_overlaps_entity_or_title(new_norm, ni1, ni2)
            if new_ctx_reason:
                substantive_reason = new_ctx_reason
                break
        if not substantive_reason and changed_chars >= 12 and (looks_business(old_norm) or looks_business(new_norm)):
            substantive_reason = "substantive_business_rewrite"

    if substantive_reason:
        return (
            "business_content",
            "high",
            {"changedSpans": spans, "changedChars": changed_chars, "riskReason": substantive_reason},
        )

    # 4. Length-grade strictly by actual changed_chars, NOT full unchanged clause length.
    if changed_chars >= 24:
        return (
            "text",
            "high",
            {"changedSpans": spans, "changedChars": changed_chars, "riskReason": "major_text_edit"},
        )
    if changed_chars >= 6:
        return (
            "text",
            "medium",
            {"changedSpans": spans, "changedChars": changed_chars, "riskReason": "moderate_text_edit"},
        )
    return (
        "text",
        "low",
        {"changedSpans": spans, "changedChars": changed_chars, "riskReason": "minor_non_substantive_edit"},
    )


def _classify(old_text: str, new_text: str) -> tuple[str, str]:
    diff_type, risk, _ev = _classify_with_evidence(old_text, new_text)
    return diff_type, risk


def _make(
    diff_type: str,
    risk: str,
    confidence: float,
    needs_review: bool,
    old_page: int | None,
    new_page: int | None,
    old_text: str,
    new_text: str,
    old_bbox: list[float] | None,
    new_bbox: list[float] | None,
    old_page_size: tuple[float, float] | None,
    new_page_size: tuple[float, float] | None,
    method: str,
    evidence: dict[str, Any],
) -> dict[str, Any]:
    old_pct = _pct(old_bbox, *(old_page_size or (0, 0)))
    new_pct = _pct(new_bbox, *(new_page_size or (0, 0)))
    return {
        "diffType": diff_type,
        "risk": risk,
        "confidence": round(confidence, 2),
        "needsReview": needs_review,
        "oldPage": old_page,
        "newPage": new_page,
        "oldText": old_text,
        "newText": new_text,
        "oldBBox": old_pct,
        "newBBox": new_pct,
        "oldBBoxPdf": _pdf_box(old_bbox),
        "newBBoxPdf": _pdf_box(new_bbox),
        "method": method,
        "evidence": evidence,
    }


def _page_by_number(pages: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    return {int(page["pageNumber"]): page for page in pages}


def _inside_table(bbox: list[float] | None, tables: list[dict[str, Any]]) -> bool:
    if not bbox or not tables:
        return False
    cx = (bbox[0] + bbox[2]) / 2
    cy = (bbox[1] + bbox[3]) / 2
    for table in tables:
        box = table.get("bbox")
        if not box:
            continue
        if box[0] - 2 <= cx <= box[2] + 2 and box[1] - 2 <= cy <= box[3] + 2:
            return True
    return False


def _units(page: dict[str, Any], *, exclude_tables: bool = True) -> list[dict[str, Any]]:
    tables = [
        t
        for t in (page.get("tables") or [])
        if exclude_tables and not bool(t.get("boundaryUncertain"))
    ]
    units: list[dict[str, Any]] = []
    for block in page.get("blocks") or []:
        block_source = str(block.get("source") or "")
        clauses = block.get("clauses") or []
        if clauses:
            for clause in clauses:
                if block_source and not clause.get("source"):
                    units.append({**clause, "source": block_source})
                else:
                    units.append(clause)
        else:
            units.append(
                {
                    "text": block.get("text") or "",
                    "norm": block.get("norm") or "",
                    "bbox": block.get("bbox"),
                    "font": "",
                    "size": 0,
                    "source": block_source or "native",
                }
            )
    if not tables:
        return [unit for unit in units if unit.get("norm")]
    return [unit for unit in units if unit.get("norm") and not _inside_table(unit.get("bbox"), tables)]


def _extract_unit_fields(unit: Any) -> tuple[str, str, list[float] | None, list[str]]:
    if isinstance(unit, str):
        return unit, normalize_text(unit), None, []
    text = str(unit.get("text") or "")
    norm = str(unit.get("norm") or normalize_text(text))
    bbox = unit.get("bbox")
    fonts: list[str] = []
    if unit.get("font"):
        fonts.append(str(unit["font"]))
    for m in unit.get("puaMappings") or []:
        if m.get("font"):
            fonts.append(str(m["font"]))
    return text, norm, bbox, fonts


def _is_spatially_colocated(
    lb: list[float] | None,
    rb: list[float] | None,
    old_size: tuple[float, float] | None,
    new_size: tuple[float, float] | None,
) -> bool:
    if not lb or not rb or not old_size or not new_size:
        return False
    if old_size[0] <= 0 or old_size[1] <= 0 or new_size[0] <= 0 or new_size[1] <= 0:
        return False
    _dx, dy = _normalized_shift(lb, rb, old_size, new_size)
    if dy > max(14.0, 0.02 * max(old_size[1], new_size[1])):
        return False
    lx0_n = float(lb[0]) / old_size[0]
    lx1_n = float(lb[2]) / old_size[0]
    rx0_n = float(rb[0]) / new_size[0]
    rx1_n = float(rb[2]) / new_size[0]
    x_overlap = min(lx1_n, rx1_n) - max(lx0_n, rx0_n)
    return x_overlap > 0.0 or abs(lx0_n - rx0_n) <= 0.05


def _shared_kv_prefix(left_text: str, right_text: str) -> bool:
    ml = BUSINESS_KV_LABEL_RE.match(left_text or "")
    mr = BUSINESS_KV_LABEL_RE.match(right_text or "")
    if not ml or not mr:
        return False
    return normalize_text(ml.group(0)) == normalize_text(mr.group(0))


def _align(
    old_units: list[Any],
    new_units: list[Any],
    *,
    old_size: tuple[float, float] | None = None,
    new_size: tuple[float, float] | None = None,
    is_one_to_one: bool = False,
) -> list[tuple[str, int, int]]:
    """阅读顺序上的条款对齐，带相似度门控与 1:1 同位兜底。返回 (match|replace|delete|insert, old_index, new_index)。"""
    if not old_units and not new_units:
        return []
    old_meta = [_extract_unit_fields(unit) for unit in old_units]
    new_meta = [_extract_unit_fields(unit) for unit in new_units]
    old_norms = [item[1] for item in old_meta]
    new_norms = [item[1] for item in new_meta]
    old_footers = [is_page_footer(item[0], bbox=item[2], page_size=old_size) for item in old_meta]
    new_footers = [is_page_footer(item[0], bbox=item[2], page_size=new_size) for item in new_meta]

    # 无损裁剪公共精确相同前后缀（norm 完全一致时 match_gain=1.0 严格优于任何拆配）
    n_old = len(old_norms)
    n_new = len(new_norms)
    min_len = min(n_old, n_new)
    prefix = 0
    while prefix < min_len and old_norms[prefix] == new_norms[prefix]:
        prefix += 1
    suffix = 0
    rem_min = min_len - prefix
    while suffix < rem_min and old_norms[n_old - 1 - suffix] == new_norms[n_new - 1 - suffix]:
        suffix += 1

    prefix_ops: list[tuple[str, int, int]] = [("match", k, k) for k in range(prefix)]
    suffix_ops: list[tuple[str, int, int]] = [
        ("match", n_old - suffix + k, n_new - suffix + k) for k in range(suffix)
    ]

    mid_old_end = n_old - suffix
    mid_new_end = n_new - suffix
    mid_old_len = mid_old_end - prefix
    mid_new_len = mid_new_end - prefix

    if mid_old_len == 0 and mid_new_len == 0:
        return prefix_ops + suffix_ops
    if mid_old_len == 0:
        mid_ops = [("insert", -1, prefix + j) for j in range(mid_new_len)]
        return prefix_ops + mid_ops + suffix_ops
    if mid_new_len == 0:
        mid_ops = [("delete", prefix + i, -1) for i in range(mid_old_len)]
        return prefix_ops + mid_ops + suffix_ops

    # 预计算 KV 前缀（从 O(N*M) 内层正则+归一化降至 O(N+M) + O(1) 字符串等值判断）
    old_kv_prefixes = [
        normalize_text(m.group(0)) if (m := BUSINESS_KV_LABEL_RE.match(item[0] or "")) else ""
        for item in old_meta
    ]
    new_kv_prefixes = [
        normalize_text(m.group(0)) if (m := BUSINESS_KV_LABEL_RE.match(item[0] or "")) else ""
        for item in new_meta
    ]

    def _align_slice(o_start: int, o_end: int, n_start: int, n_end: int) -> list[tuple[str, int, int]]:
        sl_o = o_end - o_start
        sl_n = n_end - n_start
        if sl_o == 0 and sl_n == 0:
            return []
        if sl_o == 0:
            return [("insert", -1, n_start + j) for j in range(sl_n)]
        if sl_n == 0:
            return [("delete", o_start + i, -1) for i in range(sl_o)]

        rows = sl_o + 1
        cols = sl_n + 1
        score = [[0.0] * cols for _ in range(rows)]
        back = [[""] * cols for _ in range(rows)]
        for i in range(1, rows):
            score[i][0] = score[i - 1][0] - 0.6
            back[i][0] = "delete"
        for j in range(1, cols):
            score[0][j] = score[0][j - 1] - 0.6
            back[0][j] = "insert"
        for i in range(1, rows):
            oi = o_start + i - 1
            _ltxt, lnorm, lbox, _lf = old_meta[oi]
            l_len = len(lnorm)
            l_footer = old_footers[oi]
            l_kv = old_kv_prefixes[oi]
            prev_row = score[i - 1]
            cur_row = score[i]
            cur_back = back[i]
            for j in range(1, cols):
                nj = n_start + j - 1
                _rtxt, rnorm, rbox, _rf = new_meta[nj]
                if lnorm == rnorm:
                    match_gain = 1.0
                elif l_footer != new_footers[nj]:
                    # 严禁把页脚页码与正文/表格数值强配为 replace（< -1.20 迫使拆为 delete + insert）
                    match_gain = -1.35
                else:
                    r_len = len(rnorm)
                    short_len = l_len if l_len < r_len else r_len
                    long_len = (r_len if l_len < r_len else l_len) or 1
                    len_ratio = long_len / float(short_len or 1)
                    colocated = is_one_to_one and _is_spatially_colocated(lbox, rbox, old_size, new_size)
                    same_kv = bool(l_kv) and l_kv == new_kv_prefixes[nj]
                    if (colocated and len_ratio <= 4.0) or same_kv:
                        dist = Levenshtein.normalized_distance(lnorm, rnorm)
                        sim = 1.0 - dist
                        match_gain = max(-0.40, 0.15 + 0.45 * sim)
                    else:
                        min_sim = 0.45 if short_len < 6 else 0.35
                        if (short_len / float(long_len)) < min_sim:
                            match_gain = -1.35
                        else:
                            dist = Levenshtein.normalized_distance(
                                lnorm, rnorm, score_cutoff=1.0 - min_sim + 1e-6
                            )
                            sim = 1.0 - dist
                            if sim < min_sim:
                                match_gain = -1.35
                            else:
                                match_gain = 0.55 - dist
                diag_sc = prev_row[j - 1] + match_gain
                del_sc = prev_row[j] - 0.6
                ins_sc = cur_row[j - 1] - 0.6
                if diag_sc >= del_sc and diag_sc >= ins_sc:
                    cur_row[j] = diag_sc
                    cur_back[j] = "match" if lnorm == rnorm else "replace"
                elif del_sc >= ins_sc:
                    cur_row[j] = del_sc
                    cur_back[j] = "delete"
                else:
                    cur_row[j] = ins_sc
                    cur_back[j] = "insert"
        out_ops: list[tuple[str, int, int]] = []
        i, j = sl_o, sl_n
        while i > 0 or j > 0:
            op = back[i][j] or ("delete" if i else "insert")
            if op in {"match", "replace"}:
                out_ops.append((op, o_start + i - 1, n_start + j - 1))
                i -= 1
                j -= 1
            elif op == "delete":
                out_ops.append(("delete", o_start + i - 1, -1))
                i -= 1
            else:
                out_ops.append(("insert", -1, n_start + j - 1))
                j -= 1
        out_ops.reverse()
        return out_ops

    # 超大块（>2500 单元对）按单调唯一精确锚点无损分治，避免长条款页 O(N*M) 编辑距离爆炸
    if mid_old_len * mid_new_len > 2500:
        old_counts: dict[str, int] = {}
        new_counts: dict[str, int] = {}
        for oi in range(prefix, mid_old_end):
            nm = old_norms[oi]
            if len(nm) >= 10 and not old_footers[oi]:
                old_counts[nm] = old_counts.get(nm, 0) + 1
        for nj in range(prefix, mid_new_end):
            nm = new_norms[nj]
            if len(nm) >= 10 and not new_footers[nj]:
                new_counts[nm] = new_counts.get(nm, 0) + 1
        new_unique_pos = {
            new_norms[nj]: nj
            for nj in range(prefix, mid_new_end)
            if not new_footers[nj]
            and new_counts.get(new_norms[nj]) == 1
            and old_counts.get(new_norms[nj]) == 1
        }
        raw_anchors = [
            (oi, new_unique_pos[old_norms[oi]])
            for oi in range(prefix, mid_old_end)
            if not old_footers[oi] and old_norms[oi] in new_unique_pos
        ]
        # Patience / LIS on new index to keep strictly monotone exact anchors
        if len(raw_anchors) >= 2:
            import bisect

            tails: list[int] = []
            tail_idx: list[int] = []
            prev_idx = [-1] * len(raw_anchors)
            for k, (_oi, nj) in enumerate(raw_anchors):
                pos = bisect.bisect_left(tails, nj)
                if pos == len(tails):
                    tails.append(nj)
                    tail_idx.append(k)
                else:
                    tails[pos] = nj
                    tail_idx[pos] = k
                if pos > 0:
                    prev_idx[k] = tail_idx[pos - 1]
            lis_anchors: list[tuple[int, int]] = []
            cur_k = tail_idx[-1]
            while cur_k >= 0:
                lis_anchors.append(raw_anchors[cur_k])
                cur_k = prev_idx[cur_k]
            lis_anchors.reverse()

            # 仅当至少存在 2 个单调锚点且确实切分缩小了最大子问题规模时才分段对齐，否则回退全量 _align_slice
            if len(lis_anchors) >= 2:
                max_sub = 0
                prev_o, prev_n = prefix, prefix
                for a_o, a_n in lis_anchors:
                    max_sub = max(max_sub, (a_o - prev_o) * (a_n - prev_n))
                    prev_o, prev_n = a_o + 1, a_n + 1
                max_sub = max(max_sub, (mid_old_end - prev_o) * (mid_new_end - prev_n))
                if max_sub < (mid_old_len * mid_new_len):
                    mid_ops: list[tuple[str, int, int]] = []
                    cur_o, cur_n = prefix, prefix
                    for a_o, a_n in lis_anchors:
                        mid_ops.extend(_align_slice(cur_o, a_o, cur_n, a_n))
                        mid_ops.append(("match", a_o, a_n))
                        cur_o, cur_n = a_o + 1, a_n + 1
                    mid_ops.extend(_align_slice(cur_o, mid_old_end, cur_n, mid_new_end))
                    return prefix_ops + mid_ops + suffix_ops

    mid_ops = _align_slice(prefix, mid_old_end, prefix, mid_new_end)
    return prefix_ops + mid_ops + suffix_ops


def _reconcile_shifted_exact_units(
    ops: list[tuple[str, int, int]],
    old_units: list[dict[str, Any]],
    new_units: list[dict[str, Any]],
    old_size: tuple[float, float],
    new_size: tuple[float, float],
) -> list[tuple[str, int, int]]:
    """当页面存在整体平移导致短数字/短句跨栏排序重排时，扣除中位平移量将精确相同文本重配为 match。"""
    del_idxs = [idx for idx, (op, _i, _j) in enumerate(ops) if op == "delete"]
    ins_idxs = [idx for idx, (op, _i, _j) in enumerate(ops) if op == "insert"]
    if not del_idxs or not ins_idxs:
        return ops

    dxs: list[float] = []
    dys: list[float] = []
    for op, i, j in ops:
        if op == "match":
            lb = old_units[i].get("bbox")
            rb = new_units[j].get("bbox")
            if lb and rb:
                dxs.append((rb[0] + rb[2]) / 2.0 - (lb[0] + lb[2]) / 2.0)
                dys.append((rb[1] + rb[3]) / 2.0 - (lb[1] + lb[3]) / 2.0)
    if not dxs:
        return ops
    dxs.sort()
    dys.sort()
    med_dx = dxs[len(dxs) // 2]
    med_dy = dys[len(dys) // 2]
    dist_limit = max(36.0, 0.06 * max(old_size[0], old_size[1], new_size[0], new_size[1]))

    matched_ins: set[int] = set()
    repaired_pairs: dict[int, tuple[int, int]] = {}
    for d_pos in del_idxs:
        oi = ops[d_pos][1]
        lu = old_units[oi]
        lb = lu.get("bbox")
        ln = lu.get("norm") or ""
        if not ln or not lb:
            continue
        lcx = (lb[0] + lb[2]) / 2.0 + med_dx
        lcy = (lb[1] + lb[3]) / 2.0 + med_dy
        best_pos = -1
        best_dist = dist_limit + 1.0
        for i_pos in ins_idxs:
            if i_pos in matched_ins:
                continue
            nj = ops[i_pos][2]
            ru = new_units[nj]
            if (ru.get("norm") or "") != ln:
                continue
            rb = ru.get("bbox")
            if not rb:
                continue
            rcx = (rb[0] + rb[2]) / 2.0
            rcy = (rb[1] + rb[3]) / 2.0
            dist = abs(rcx - lcx) + abs(rcy - lcy)
            if dist <= dist_limit and dist < best_dist:
                best_dist = dist
                best_pos = i_pos
        if best_pos >= 0:
            matched_ins.add(best_pos)
            repaired_pairs[d_pos] = (oi, ops[best_pos][2])

    if not repaired_pairs:
        return ops
    out: list[tuple[str, int, int]] = []
    for idx, item in enumerate(ops):
        if idx in matched_ins:
            continue
        if idx in repaired_pairs:
            oi, nj = repaired_pairs[idx]
            out.append(("match", oi, nj))
            continue
        out.append(item)
    return out


def _unit_fonts(unit: dict[str, Any] | None) -> list[str]:
    if not unit:
        return []
    out: list[str] = []
    if unit.get("font"):
        out.append(str(unit["font"]))
    for m in unit.get("puaMappings") or []:
        if m.get("font"):
            out.append(str(m["font"]))
    return out


def _build_text_op_diff(
    op_kind: str,
    left: dict[str, Any] | None,
    right: dict[str, Any] | None,
    old_page_no: int | None,
    new_page_no: int | None,
    old_size: tuple[float, float] | None,
    new_size: tuple[float, float] | None,
    method: str,
    *,
    from_split_merge: str = "",
    strict_mode: bool = False,
) -> dict[str, Any]:
    old_text = str((left or {}).get("text") or "")
    new_text = str((right or {}).get("text") or "")
    diff_type, risk, cls_ev = _classify_with_evidence(
        old_text,
        new_text,
        old_fonts=_unit_fonts(left),
        new_fonts=_unit_fonts(right),
        old_bbox=(left or {}).get("bbox"),
        new_bbox=(right or {}).get("bbox"),
        old_page_size=old_size,
        new_page_size=new_size,
        strict_mode=strict_mode,
    )
    ev: dict[str, Any] = {"kind": op_kind, **cls_ev}
    if strict_mode:
        ev["strictMode"] = True
        ev.setdefault("rawOld", old_text)
        ev.setdefault("rawNew", new_text)
    left_is_ocr = bool(left and (left.get("source") == "ocr" or left.get("method") == "paddleocr"))
    right_is_ocr = bool(right and (right.get("source") == "ocr" or right.get("method") == "paddleocr"))
    if left is not None:
        ev["oldNorm"] = left.get("norm") or ""
        ev["oldSource"] = "ocr" if left_is_ocr else "native"
        if left_is_ocr and left.get("score") is not None:
            ev["oldOcrScore"] = round(float(left["score"]), 4)
    if right is not None:
        ev["newNorm"] = right.get("norm") or ""
        ev["newSource"] = "ocr" if right_is_ocr else "native"
        if right_is_ocr and right.get("score") is not None:
            ev["newOcrScore"] = round(float(right["score"]), 4)
    if left_is_ocr or right_is_ocr:
        ev["hasOcrSource"] = True
    if from_split_merge:
        ev["fromSplitMerge"] = from_split_merge
    pua_ev: dict[str, Any] = {}
    if left and left.get("puaMappings"):
        pua_ev["old"] = left["puaMappings"]
    if right and right.get("puaMappings"):
        pua_ev["new"] = right["puaMappings"]
    if pua_ev:
        ev["puaNormalizations"] = pua_ev

    is_replace = op_kind == "replace"
    needs_review = True if (from_split_merge or not is_replace) else (risk == "high")
    confidence = 0.9 if is_replace else 0.88
    return _make(
        diff_type,
        risk,
        confidence,
        needs_review,
        old_page_no,
        new_page_no,
        old_text,
        new_text,
        (left or {}).get("bbox"),
        (right or {}).get("bbox"),
        old_size,
        new_size,
        method,
        ev,
    )


def diff_matched_pages(
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
    *,
    verified_old_table_boxes: dict[int, list[list[float]]] | None = None,
    verified_new_table_boxes: dict[int, list[list[float]]] | None = None,
    matched_table_pairs: list[dict[str, Any]] | None = None,
    reflow_audit_out: list[dict[str, Any]] | None = None,
    all_pairs: list[dict[str, Any]] | None = None,
    strict_mode: bool = False,
) -> list[dict[str, Any]]:
    old_map = _page_by_number(old_pages)
    new_map = _page_by_number(new_pages)
    diffs: list[dict[str, Any]] = []
    method = "pymupdf-text-block"

    reflow_windows = (
        []
        if strict_mode
        else select_reflow_windows(
            old_pages,
            new_pages,
            pairs,
            matched_table_pairs=matched_table_pairs,
        )
    )
    old_to_new_hint: dict[int, int] = {}
    new_to_old_hint: dict[int, int] = {}
    for pair in pairs:
        if pair.get("oldPage") is not None and pair.get("newPage") is not None:
            for opno in pair.get("oldPages") or [pair["oldPage"]]:
                old_to_new_hint.setdefault(int(opno), int(pair["newPage"]))
            for npno in pair.get("newPages") or [pair["newPage"]]:
                new_to_old_hint.setdefault(int(npno), int(pair["oldPage"]))

    covered_pairs: set[int] = set()
    verified_pairs: set[int] = set()
    window_diffs_by_first: dict[int, list[dict[str, Any]]] = {}
    for w in reflow_windows:
        w_diffs, w_audit = diff_reflow_window(
            old_map,
            new_map,
            w,
            verified_old_boxes=verified_old_table_boxes,
            verified_new_boxes=verified_new_table_boxes,
            old_to_new_hint=old_to_new_hint,
            new_to_old_hint=new_to_old_hint,
            method=method,
        )
        if w_audit is None:
            continue
        p_indices = w["pairIndices"]
        covered_pairs.update(p_indices)
        if w_audit.get("reflowVerified"):
            verified_pairs.update(p_indices)
        window_diffs_by_first[p_indices[0]] = w_diffs
        if reflow_audit_out is not None:
            reflow_audit_out.append(w_audit)

    def _format_page_list(pages: list[Any] | None, fallback: Any) -> str:
        nums = sorted({int(p) for p in (pages or []) if p is not None})
        if not nums and fallback is not None:
            nums = [int(fallback)]
        if not nums:
            return ""
        if len(nums) == 1:
            return f"第 {nums[0]} 页"
        if nums == list(range(nums[0], nums[-1] + 1)):
            return f"第 {nums[0]}–{nums[-1]} 页"
        return "第 " + "、".join(str(n) for n in nums) + " 页"

    def _describe_page_match(relation_name: str, pair_item: dict[str, Any]) -> tuple[str, str]:
        old_lbl = _format_page_list(pair_item.get("oldPages"), pair_item.get("oldPage"))
        new_lbl = _format_page_list(pair_item.get("newPages"), pair_item.get("newPage"))
        if relation_name == "split_candidate":
            return (
                f"{old_lbl}（跨页拆分源页）" if old_lbl else "",
                f"{new_lbl}（跨页拆分对应页）" if new_lbl else "",
            )
        if relation_name == "merge_candidate":
            return (
                f"{old_lbl}（跨页合并源页）" if old_lbl else "",
                f"{new_lbl}（跨页合并对应页）" if new_lbl else "",
            )
        if relation_name == "nm_reflow_group":
            return (
                f"{old_lbl}（有界跨页重排源页组）" if old_lbl else "",
                f"{new_lbl}（有界跨页重排对应页组）" if new_lbl else "",
            )
        if relation_name == "unreadable":
            return (
                f"{old_lbl}（页面解析异常或内容不可读，需人工复核）" if old_lbl else "",
                f"{new_lbl}（页面解析异常或内容不可读，需人工复核）" if new_lbl else "",
            )
        cands = pair_item.get("topCandidates") or []
        cand_hint = ""
        if isinstance(cands, list) and cands:
            parts = []
            for c in cands[:3]:
                if isinstance(c, dict) and c.get("newPage") is not None:
                    parts.append(f"P.{c['newPage']}({float(c.get('score') or 0.0):.2f})")
            if parts:
                cand_hint = f"，候选页：{'、'.join(parts)}"
        return (
            f"{old_lbl}（页码映射存在未解歧义，需人工复核{cand_hint}）" if old_lbl else "",
            f"{new_lbl}（页码映射存在未解歧义，需人工复核{cand_hint}）" if new_lbl else "",
        )

    for pair_idx, pair in enumerate(pairs):
        relation = pair["relation"]
        if relation in {"uncertain", "split_candidate", "merge_candidate", "nm_reflow_group", "unreadable"}:
            match_old_text, match_new_text = _describe_page_match(relation, pair)
            diffs.append(
                _make(
                    "undetermined" if relation == "uncertain" else "page_structure",
                    "medium",
                    round(float(pair.get("score") or 0.5), 2),
                    True,
                    pair.get("oldPage"),
                    pair.get("newPage"),
                    match_old_text,
                    match_new_text,
                    None,
                    None,
                    None,
                    None,
                    "pymupdf-page-match",
                    {
                        "kind": relation,
                        "reason": pair["reason"],
                        "oldPages": pair.get("oldPages") or [],
                        "newPages": pair.get("newPages") or [],
                        "score": pair.get("score"),
                        "mappingStatus": pair.get("mappingStatus") or ("unreadable" if relation == "unreadable" else "ambiguous_manual_review"),
                        "mappingTrack": pair.get("mappingTrack") or "track_b_content",
                        "fallbackAttempted": pair.get("fallbackAttempted") or "",
                        "topCandidates": list(pair.get("topCandidates") or [])[:4],
                        "featureScores": pair.get("featureScores") or {},
                        "reflowCovered": pair_idx in covered_pairs,
                        "reflowVerified": pair_idx in verified_pairs,
                    },
                )
            )
        if pair_idx in covered_pairs:
            if pair_idx in window_diffs_by_first:
                diffs.extend(window_diffs_by_first[pair_idx])
            continue
        if relation == "one_to_one" and pair.get("confident"):
            old_page = old_map[pair["oldPage"]]
            new_page = new_map[pair["newPage"]]
            old_size = (float(old_page["width"]), float(old_page["height"]))
            new_size = (float(new_page["width"]), float(new_page["height"]))
            old_units = _units(old_page)
            new_units = _units(new_page)
            aligned_ops = _reconcile_shifted_exact_units(
                _align(old_units, new_units, old_size=old_size, new_size=new_size, is_one_to_one=True),
                old_units,
                new_units,
                old_size,
                new_size,
            )
            for op, i, j in aligned_ops:
                if op == "match":
                    left = old_units[i]
                    right = new_units[j]
                    if strict_mode:
                        from app.services.pdf_compare.strict_policy import check_raw_vs_normalized_diff

                        raw_diff_found, raw_kind, raw_ev = check_raw_vs_normalized_diff(
                            str(left.get("text") or ""),
                            str(right.get("text") or ""),
                        )
                        if raw_diff_found:
                            diffs.append(
                                _make(
                                    "technical",
                                    "medium",
                                    0.96,
                                    True,
                                    old_page["pageNumber"],
                                    new_page["pageNumber"],
                                    str(left.get("text") or ""),
                                    str(right.get("text") or ""),
                                    left.get("bbox"),
                                    right.get("bbox"),
                                    old_size,
                                    new_size,
                                    method,
                                    raw_ev,
                                )
                            )
                        dx, dy = _shift(left.get("bbox"), right.get("bbox"))
                        from app.services.pdf_compare.strict_policy import DEFAULT_STRICT_TOLERANCES

                        limit = DEFAULT_STRICT_TOLERANCES.position_pt
                    else:
                        dx, dy = _normalized_shift(left.get("bbox"), right.get("bbox"), old_size, new_size)
                        limit = max(8.0, 0.015 * max(old_size[1], new_size[1]))
                    if (dx >= limit - 1e-6 or dy >= limit - 1e-6) if strict_mode else (dx > limit or dy > limit):
                        left_is_ocr = bool(left.get("source") == "ocr" or left.get("method") == "paddleocr")
                        right_is_ocr = bool(right.get("source") == "ocr" or right.get("method") == "paddleocr")
                        max_shift = max(dx, dy)
                        pos_ev: dict[str, Any] = {
                            "kind": "position",
                            "dx": round(dx, 3),
                            "dy": round(dy, 3),
                            "oldSource": "ocr" if left_is_ocr else "native",
                            "newSource": "ocr" if right_is_ocr else "native",
                            "note": "配准前的文字坐标。本阶段不做图像配准，位移不会被抹平。",
                        }
                        if strict_mode:
                            from app.services.pdf_compare.strict_policy import DEFAULT_STRICT_TOLERANCES

                            major_pos_pt = DEFAULT_STRICT_TOLERANCES.position_major_pt
                            pos_ev["strictMode"] = True
                            pos_ev["absolutePtShift"] = True
                            pos_ev["detectionThresholdPt"] = limit
                            pos_ev["majorThresholdPt"] = major_pos_pt
                            pos_ev["toleranceLayer"] = (
                                "major_business_shift" if max_shift >= major_pos_pt else "micro_detect_shift"
                            )
                            pos_risk = "medium" if max_shift >= major_pos_pt else "low"
                        else:
                            pos_risk = "medium" if max_shift > 15 else "low"
                        if left_is_ocr or right_is_ocr:
                            pos_ev["hasOcrSource"] = True
                        diffs.append(
                            _make(
                                "layout",
                                pos_risk,
                                0.92 if strict_mode else 0.86,
                                True,
                                old_page["pageNumber"],
                                new_page["pageNumber"],
                                left["text"],
                                right["text"],
                                left.get("bbox"),
                                right.get("bbox"),
                                old_size,
                                new_size,
                                method,
                                pos_ev,
                            )
                        )
                    old_font = font_key(str(left.get("font") or ""))
                    new_font = font_key(str(right.get("font") or ""))
                    old_size_pt = float(left.get("size") or 0)
                    new_size_pt = float(right.get("size") or 0)
                    old_font_keys = left.get("fontKeys") or ([old_font] if old_font else [])
                    new_font_keys = right.get("fontKeys") or ([new_font] if new_font else [])
                    font_changed = bool(old_font_keys and new_font_keys and old_font_keys != new_font_keys)
                    old_min = float(left.get("sizeMin") or old_size_pt)
                    new_min = float(right.get("sizeMin") or new_size_pt)
                    old_max = float(left.get("sizeMax") or old_size_pt)
                    new_max = float(right.get("sizeMax") or new_size_pt)
                    if strict_mode:
                        from app.services.pdf_compare.strict_policy import DEFAULT_STRICT_TOLERANCES

                        size_tol = DEFAULT_STRICT_TOLERANCES.font_size_pt
                        size_major_tol = DEFAULT_STRICT_TOLERANCES.font_size_major_pt
                    else:
                        size_tol = 0.8
                        size_major_tol = 0.8
                    size_delta = (
                        max(abs(old_min - new_min), abs(old_max - new_max), abs(old_size_pt - new_size_pt))
                        if (old_size_pt and new_size_pt)
                        else 0.0
                    )
                    size_changed = bool(old_size_pt and new_size_pt and size_delta >= size_tol - 1e-6)
                    old_colors = list(left.get("colors") or [])
                    new_colors = list(right.get("colors") or [])
                    color_changed = bool(old_colors and new_colors and old_colors != new_colors)
                    bold_changed = bool(
                        old_font_keys and new_font_keys and ("bold" in left or "bold" in right) and bool(left.get("bold")) != bool(right.get("bold"))
                    )
                    italic_changed = bool(
                        strict_mode and ("italic" in left or "italic" in right) and bool(left.get("italic")) != bool(right.get("italic"))
                    )
                    if font_changed or size_changed or color_changed or bold_changed or italic_changed:
                        style_kind = "color" if (color_changed and not font_changed and not size_changed and not bold_changed and not italic_changed) else ("style" if (italic_changed and not font_changed and not size_changed and not color_changed and not bold_changed) else "font")
                        is_emphasis_color = color_changed and any(
                            len(c) == 7 and (int(c[1:3], 16) - max(int(c[3:5], 16), int(c[5:7], 16)) >= 60)
                            for c in old_colors + new_colors
                        )
                        style_ev: dict[str, Any] = {
                            "kind": style_kind,
                            "oldFont": left.get("font") or "",
                            "newFont": right.get("font") or "",
                            "oldSize": old_size_pt,
                            "newSize": new_size_pt,
                            "sizeDeltaPt": round(size_delta, 3),
                            "oldColors": old_colors,
                            "newColors": new_colors,
                            "oldBold": bool(left.get("bold")),
                            "newBold": bool(right.get("bold")),
                        }
                        if strict_mode:
                            style_ev["strictMode"] = True
                            style_ev["oldItalic"] = bool(left.get("italic"))
                            style_ev["newItalic"] = bool(right.get("italic"))
                            style_ev["detectionThresholdPt"] = size_tol
                            style_ev["majorThresholdPt"] = size_major_tol
                            is_major_style = (
                                font_changed
                                or color_changed
                                or bold_changed
                                or italic_changed
                                or size_delta >= size_major_tol - 1e-6
                            )
                            style_ev["toleranceLayer"] = (
                                "major_typography_change" if is_major_style else "micro_font_size_change"
                            )
                            style_risk = "medium" if is_major_style else "low"
                        else:
                            style_risk = "medium" if is_emphasis_color else "low"
                        diffs.append(
                            _make(
                                "technical",
                                style_risk,
                                0.92 if strict_mode else 0.8,
                                True,
                                old_page["pageNumber"],
                                new_page["pageNumber"],
                                left["text"],
                                right["text"],
                                left.get("bbox"),
                                right.get("bbox"),
                                old_size,
                                new_size,
                                method,
                                style_ev,
                            )
                        )
                    continue
                if op == "replace":
                    left = old_units[i]
                    right = new_units[j]
                    if left["norm"] == right["norm"]:
                        continue
                    if not strict_mode:
                        sem_eq, _ = are_semantically_equivalent_text(
                            str(left.get("text") or ""),
                            str(right.get("text") or ""),
                            old_fonts=_unit_fonts(left),
                            new_fonts=_unit_fonts(right),
                        )
                        if sem_eq:
                            continue
                    diffs.append(
                        _build_text_op_diff(
                            "replace",
                            left,
                            right,
                            old_page["pageNumber"],
                            new_page["pageNumber"],
                            old_size,
                            new_size,
                            method,
                            strict_mode=strict_mode,
                        )
                    )
                    continue
                if op == "delete":
                    left = old_units[i]
                    diffs.append(
                        _build_text_op_diff(
                            "delete",
                            left,
                            None,
                            old_page["pageNumber"],
                            new_page["pageNumber"],
                            old_size,
                            new_size,
                            method,
                            strict_mode=strict_mode,
                        )
                    )
                    continue
                right = new_units[j]
                diffs.append(
                    _build_text_op_diff(
                        "insert",
                        None,
                        right,
                        old_page["pageNumber"],
                        new_page["pageNumber"],
                        old_size,
                        new_size,
                        method,
                        strict_mode=strict_mode,
                    )
                )
            continue

        if relation == "missing":
            page = old_map[pair["oldPage"]]
            missing_text = (page.get("rawText") or "").strip()[:2000]
            if not missing_text:
                missing_text = f"第 {page['pageNumber']} 页（空白或纯图像页，候选版缺失该页）"
            diffs.append(
                _make(
                    "page_structure",
                    "high",
                    0.93,
                    True,
                    page["pageNumber"],
                    None,
                    missing_text,
                    "",
                    None,
                    None,
                    (float(page["width"]), float(page["height"])),
                    None,
                    "pymupdf-page-match",
                    {
                        "kind": "missing",
                        "reason": pair["reason"],
                        "charCount": page.get("charCount") or 0,
                        "imageCount": page.get("imageCount") or 0,
                        "drawingCount": page.get("drawingCount") or 0,
                    },
                )
            )
        elif relation == "added":
            page = new_map[pair["newPage"]]
            added_text = (page.get("rawText") or "").strip()[:2000]
            if not added_text:
                added_text = f"第 {page['pageNumber']} 页（空白或纯图像页，基准版无此页）"
            diffs.append(
                _make(
                    "page_structure",
                    "high",
                    0.93,
                    True,
                    None,
                    page["pageNumber"],
                    "",
                    added_text,
                    None,
                    None,
                    None,
                    (float(page["width"]), float(page["height"])),
                    "pymupdf-page-match",
                    {
                        "kind": "added",
                        "reason": pair["reason"],
                        "charCount": page.get("charCount") or 0,
                        "imageCount": page.get("imageCount") or 0,
                        "drawingCount": page.get("drawingCount") or 0,
                    },
                )
            )
        elif relation in {"split_candidate", "merge_candidate", "nm_reflow_group"}:
            # Fallback only when Global Reflow hit _MAX_REFLOW_DP_CELLS cap
            old_stream = [
                (
                    int(p_no),
                    (float(old_map[int(p_no)]["width"]), float(old_map[int(p_no)]["height"])),
                    unit,
                )
                for p_no in (pair.get("oldPages") or [])
                if int(p_no) in old_map
                for unit in _units(old_map[int(p_no)], exclude_tables=False)
            ]
            new_stream = [
                (
                    int(p_no),
                    (float(new_map[int(p_no)]["width"]), float(new_map[int(p_no)]["height"])),
                    unit,
                )
                for p_no in (pair.get("newPages") or [])
                if int(p_no) in new_map
                for unit in _units(new_map[int(p_no)], exclude_tables=False)
            ]
            for op, i, j in _align(
                [item[2] for item in old_stream],
                [item[2] for item in new_stream],
                is_one_to_one=False,
            ):
                if op == "replace":
                    op_no, o_sz, left = old_stream[i]
                    np_no, n_sz, right = new_stream[j]
                    if left["norm"] == right["norm"]:
                        continue
                    sem_eq, _ = are_semantically_equivalent_text(
                        str(left.get("text") or ""),
                        str(right.get("text") or ""),
                        old_fonts=_unit_fonts(left),
                        new_fonts=_unit_fonts(right),
                    )
                    if sem_eq:
                        continue
                    diffs.append(
                        _build_text_op_diff(
                            "replace",
                            left,
                            right,
                            op_no,
                            np_no,
                            o_sz,
                            n_sz,
                            method,
                            from_split_merge=relation,
                        )
                    )
                elif op == "delete":
                    op_no, o_sz, left = old_stream[i]
                    diffs.append(
                        _build_text_op_diff(
                            "delete",
                            left,
                            None,
                            op_no,
                            pair.get("newPage"),
                            o_sz,
                            None,
                            method,
                            from_split_merge=relation,
                        )
                    )
                elif op == "insert":
                    np_no, n_sz, right = new_stream[j]
                    diffs.append(
                        _build_text_op_diff(
                            "insert",
                            None,
                            right,
                            pair.get("oldPage"),
                            np_no,
                            None,
                            n_sz,
                            method,
                            from_split_merge=relation,
                        )
                    )

    order_source_pairs = all_pairs if all_pairs is not None else pairs
    confident = [pair for pair in order_source_pairs if pair["relation"] == "one_to_one" and pair.get("confident")]
    ordered = sorted(confident, key=lambda pair: pair["oldPage"] or 0)
    new_order = [pair["newPage"] for pair in ordered]
    # 插页或删页会改变页码，但保留的对应页仍然递增。只有对应新页不再按旧页顺序递增，才记顺序变化。
    if new_order and new_order != sorted(new_order):
        suffix = " …" if len(ordered) > 12 else ""
        old_seq_text = "基准页序：" + " → ".join(f"P.{pair['oldPage']}" for pair in ordered[:12]) + suffix
        new_seq_text = "候选页序：" + " → ".join(f"P.{pair['newPage']}" for pair in ordered[:12]) + suffix
        diffs.append(
            _make(
                "page_structure",
                "medium",
                0.9,
                True,
                ordered[0]["oldPage"],
                ordered[0]["newPage"],
                old_seq_text,
                new_seq_text,
                None,
                None,
                None,
                None,
                "pymupdf-page-match",
                {
                    "kind": "reordered",
                    "mapping": [
                        {"oldPage": pair["oldPage"], "newPage": pair["newPage"]} for pair in ordered
                    ],
                },
            )
        )
    return diffs

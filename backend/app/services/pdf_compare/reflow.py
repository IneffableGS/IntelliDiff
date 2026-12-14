"""Track A3-1 Global Reflow engine for cross-page paragraphs, content migration, pagination shifts, and clause relocation."""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

from rapidfuzz import fuzz

from app.services.pdf_compare.normalize import (
    BUSINESS_KV_LABEL_RE,
    is_page_footer,
    normalize_text,
    normalize_text_with_pua,
    tokens_differ,
)

_MAX_REFLOW_DP_CELLS = 250_000
_STITCH_STOP_END_CHARS = set("。！？；;：:!?")
_STITCH_NEW_ITEM_RE = re.compile(
    r"^(?:[一二三四五六七八九十百]+[、.．]|[(（][一二三四五六七八九十0-9]+[)）]|\d+[、.．]\s*|【|第[一二三四五六七八九十0-9]+[条章节款项]|注\s*[：:\d]|附\s*注|特别提示|重要提示|[➢➣➤•●▪■❑❖□✓☑✗\uf020-\uf0ff])"
)
_KV_FIELD_START_RE = re.compile(r"^\s*[\u4e00-\u9fffA-Za-z0-9（()）]{2,14}\s*[：:]\s*\S")


def _ends_hard_terminator(text: str) -> bool:
    stripped = (text or "").rstrip()
    if not stripped:
        return True
    last = stripped[-1]
    if last in _STITCH_STOP_END_CHARS:
        return True
    if last == "】" and stripped.lstrip().startswith("【"):
        return True
    if last == ".":
        return len(stripped) >= 2 and not stripped[-2].isdigit()
    return False


def _has_unclosed_quote_or_paren(text: str) -> bool:
    s = text or ""
    return (
        s.count("《") > s.count("》")
        or s.count("“") > s.count("”")
        or s.count("（") > s.count("）")
        or s.count("(") > s.count(")")
    )


def _starts_new_structure(text: str) -> bool:
    stripped = (text or "").lstrip()
    if not stripped:
        return True
    return bool(
        _STITCH_NEW_ITEM_RE.match(stripped)
        or BUSINESS_KV_LABEL_RE.match(stripped)
        or _KV_FIELD_START_RE.match(stripped)
    )


def _inside_boxes(bbox: list[float] | None, boxes: list[list[float]]) -> bool:
    if not bbox or len(bbox) < 4 or not boxes:
        return False
    cx = (float(bbox[0]) + float(bbox[2])) / 2.0
    cy = (float(bbox[1]) + float(bbox[3])) / 2.0
    for box in boxes:
        if len(box) < 4:
            continue
        if float(box[0]) - 2.0 <= cx <= float(box[2]) + 2.0 and float(box[1]) - 2.0 <= cy <= float(box[3]) + 2.0:
            return True
    return False


def _page_aspect_differs(old_page: dict[str, Any], new_page: dict[str, Any]) -> bool:
    ow, oh = float(old_page.get("width") or 0.0), float(old_page.get("height") or 0.0)
    nw, nh = float(new_page.get("width") or 0.0), float(new_page.get("height") or 0.0)
    if ow <= 0 or oh <= 0 or nw <= 0 or nh <= 0:
        return False
    ar_o = ow / oh
    ar_n = nw / nh
    return abs(ar_o - ar_n) / max(ar_o, ar_n) >= 0.20


def _pair_pages(pair: dict[str, Any]) -> tuple[list[int], list[int]]:
    olds = [int(p) for p in (pair.get("oldPages") or ([pair["oldPage"]] if pair.get("oldPage") is not None else []))]
    news = [int(p) for p in (pair.get("newPages") or ([pair["newPage"]] if pair.get("newPage") is not None else []))]
    return olds, news


def _unit_overlap_stats(
    src_page: dict[str, Any],
    target_pages: list[dict[str, Any]],
    *,
    ignore_norms: set[str] | None = None,
) -> tuple[float, int]:
    ignored = ignore_norms or set()
    src_units = [
        u
        for u in _extract_raw_page_units(src_page)
        if len(str(u.get("norm") or "")) >= 8 and str(u.get("norm") or "") not in ignored
    ]
    total_chars = sum(len(str(u["norm"])) for u in src_units)
    if total_chars < 18 or not target_pages:
        return 0.0, 0
    target_units = [
        (str(tu["norm"]), str(tu.get("text") or ""))
        for tp in target_pages
        for tu in _extract_raw_page_units(tp)
        if len(str(tu.get("norm") or "")) >= 8 and str(tu.get("norm") or "") not in ignored
    ]
    if not target_units:
        return 0.0, 0
    target_concat = "".join(tn for tn, _tt in target_units)
    matched_chars = 0
    for u in src_units:
        un = str(u["norm"])
        ut = str(u.get("text") or "")
        if un in target_concat or any(
            tn in un or (not tokens_differ(ut, tt) and fuzz.ratio(un, tn) >= 90)
            for tn, tt in target_units
        ):
            matched_chars += len(un)
    return matched_chars / float(total_chars), matched_chars


def select_reflow_windows(
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
    *,
    matched_table_pairs: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Group split/merge regions, overflow pages, and bridged neighbor pages into Global Reflow windows."""
    if not pairs:
        return []

    old_map = {int(p["pageNumber"]): p for p in old_pages}
    new_map = {int(p["pageNumber"]): p for p in new_pages}
    pair_olds = [_pair_pages(p)[0] for p in pairs]
    pair_news = [_pair_pages(p)[1] for p in pairs]

    old_owner: dict[int, int] = {}
    new_owner: dict[int, int] = {}
    for idx in range(len(pairs)):
        for pno in pair_olds[idx]:
            old_owner[pno] = idx
        for pno in pair_news[idx]:
            new_owner[pno] = idx

    # Build quick lookup of pages connected by cross-page logical table matches
    bridged_old_pages: set[int] = set()
    bridged_new_pages: set[int] = set()
    for mt in matched_table_pairs or []:
        ops = [int(x) for x in (mt.get("oldPages") or [])]
        nps = [int(x) for x in (mt.get("newPages") or [])]
        if len(ops) > 1 or len(nps) > 1 or ops != nps:
            bridged_old_pages.update(ops)
            bridged_new_pages.update(nps)

    # Exclude repeating running headers/footers (appearing on >=3 pages on a side with >=4 pages)
    # so identical page headers (e.g. policy number) never snowball unrelated 1:1 pages into one giant reflow window.
    repeated_norms: set[str] = set()
    for side_pages in (old_pages, new_pages):
        if len(side_pages) < 4:
            continue
        df_map: dict[str, int] = {}
        for pg in side_pages:
            seen_on_page = {
                str(u.get("norm") or "")
                for u in _extract_raw_page_units(pg)
                if len(str(u.get("norm") or "")) >= 8
            }
            for un in seen_on_page:
                df_map[un] = df_map.get(un, 0) + 1
        repeated_norms.update(un for un, cnt in df_map.items() if cnt >= 3)

    # Seed split/merge/N:M reflow candidates first
    in_window = [p.get("relation") in {"split_candidate", "merge_candidate", "nm_reflow_group"} for p in pairs]

    # Seed N:M overflow added/missing pages that share significant prose with neighboring opposite-side pages
    for idx, pair in enumerate(pairs):
        rel = pair.get("relation")
        if rel == "added" and pair_news[idx]:
            np_no = pair_news[idx][0]
            np = new_map.get(np_no)
            if not np:
                continue
            cand_old_idxs: set[int] = set()
            for adj_n in (np_no - 1, np_no + 1):
                owner = new_owner.get(adj_n)
                if owner is not None:
                    cand_old_idxs.add(owner)
                    for o_p in pair_olds[owner]:
                        for step in (-1, 1):
                            if o_p + step in old_owner:
                                cand_old_idxs.add(old_owner[o_p + step])
            cand_old_pages = [old_map[o_p] for ci in cand_old_idxs for o_p in pair_olds[ci] if o_p in old_map]
            ratio, matched = _unit_overlap_stats(np, cand_old_pages, ignore_norms=repeated_norms)
            if ratio >= 0.25 and matched >= 18:
                in_window[idx] = True
                for ci in cand_old_idxs:
                    c_pages = [old_map[o_p] for o_p in pair_olds[ci] if o_p in old_map]
                    if c_pages and _unit_overlap_stats(np, c_pages, ignore_norms=repeated_norms)[1] >= 10:
                        in_window[ci] = True
        elif rel == "missing" and pair_olds[idx]:
            op_no = pair_olds[idx][0]
            op = old_map.get(op_no)
            if not op:
                continue
            cand_new_idxs: set[int] = set()
            for adj_o in (op_no - 1, op_no + 1):
                owner = old_owner.get(adj_o)
                if owner is not None:
                    cand_new_idxs.add(owner)
                    for n_p in pair_news[owner]:
                        for step in (-1, 1):
                            if n_p + step in new_owner:
                                cand_new_idxs.add(new_owner[n_p + step])
            cand_new_pages = [new_map[n_p] for ci in cand_new_idxs for n_p in pair_news[ci] if n_p in new_map]
            ratio, matched = _unit_overlap_stats(op, cand_new_pages, ignore_norms=repeated_norms)
            if ratio >= 0.25 and matched >= 18:
                in_window[idx] = True
                for ci in cand_new_idxs:
                    c_pages = [new_map[n_p] for n_p in pair_news[ci] if n_p in new_map]
                    if c_pages and _unit_overlap_stats(op, c_pages, ignore_norms=repeated_norms)[1] >= 10:
                        in_window[ci] = True

    # Seed reflowSpillover pairs (pagination drift / partial spillover pages) along with overlapping neighbors
    for idx, pair in enumerate(pairs):
        if in_window[idx] or not pair.get("reflowSpillover"):
            continue
        if not (pair_olds[idx] and pair_news[idx]):
            continue
        in_window[idx] = True
        o_pno = pair_olds[idx][0]
        n_pno = pair_news[idx][0]
        op = old_map.get(o_pno)
        np = new_map.get(n_pno)
        for adj_n in (n_pno - 1, n_pno + 1):
            adj_np = new_map.get(adj_n)
            owner = new_owner.get(adj_n)
            if op and adj_np and owner is not None and _unit_overlap_stats(op, [adj_np], ignore_norms=repeated_norms)[1] >= 12:
                in_window[owner] = True
        for adj_o in (o_pno - 1, o_pno + 1):
            adj_op = old_map.get(adj_o)
            owner = old_owner.get(adj_o)
            if np and adj_op and owner is not None and _unit_overlap_stats(np, [adj_op], ignore_norms=repeated_norms)[1] >= 12:
                in_window[owner] = True

    if not any(in_window):
        return []

    # Absorb page-adjacent pairs when cross-orientation reflow, logical table bridging, low confidence, or unit spillover occurs
    changed = True
    while changed:
        changed = False
        active_olds = {p for i, flag in enumerate(in_window) if flag for p in pair_olds[i]}
        active_news = {p for i, flag in enumerate(in_window) if flag for p in pair_news[i]}
        for idx, pair in enumerate(pairs):
            if in_window[idx]:
                continue
            rel = pair.get("relation")
            if rel not in {"one_to_one", "uncertain"}:
                continue
            adj_hit = any(abs(o - ao) <= 1 for o in pair_olds[idx] for ao in active_olds) or any(
                abs(n - an) <= 1 for n in pair_news[idx] for an in active_news
            )
            if not adj_hit:
                continue
            if rel in {"one_to_one", "uncertain"} and pair_olds[idx] and pair_news[idx]:
                o_pno = pair_olds[idx][0]
                n_pno = pair_news[idx][0]
                op = old_map.get(o_pno)
                np = new_map.get(n_pno)
                has_orient = bool(op and np and _page_aspect_differs(op, np))
                has_bridge = (o_pno in bridged_old_pages) or (n_pno in bridged_new_pages)
                low_conf = rel == "one_to_one" and (not pair.get("confident") or bool(pair.get("reflowSpillover")))
                adj_new_pages = [new_map[an] for an in active_news if abs(an - n_pno) <= 1 and an in new_map]
                adj_old_pages = [old_map[ao] for ao in active_olds if abs(ao - o_pno) <= 1 and ao in old_map]
                o_ratio, o_matched = _unit_overlap_stats(op, adj_new_pages, ignore_norms=repeated_norms) if (op and adj_new_pages) else (0.0, 0)
                n_ratio, n_matched = _unit_overlap_stats(np, adj_old_pages, ignore_norms=repeated_norms) if (np and adj_old_pages) else (0.0, 0)
                is_exact_match = rel == "one_to_one" and bool(pair.get("confident")) and float(pair.get("score") or 0.0) >= 0.94
                has_spillover = bool(
                    (o_matched >= (24 if is_exact_match else 14) and (not is_exact_match or o_ratio >= 0.08))
                    or (n_matched >= (24 if is_exact_match else 14) and (not is_exact_match or n_ratio >= 0.08))
                )
                if has_orient or has_bridge or low_conf or has_spillover:
                    in_window[idx] = True
                    changed = True

    # Group active pairs into connected page-contiguous components (handles out-of-order added/missing pairs)
    active_idxs = [i for i, flag in enumerate(in_window) if flag]
    visited: set[int] = set()
    windows: list[dict[str, Any]] = []
    for start in active_idxs:
        if start in visited:
            continue
        comp: list[int] = []
        queue = [start]
        visited.add(start)
        while queue:
            cur = queue.pop(0)
            comp.append(cur)
            for nxt in active_idxs:
                if nxt in visited:
                    continue
                if any(abs(o1 - o2) <= 1 for o1 in pair_olds[cur] for o2 in pair_olds[nxt]) or any(
                    abs(n1 - n2) <= 1 for n1 in pair_news[cur] for n2 in pair_news[nxt]
                ):
                    visited.add(nxt)
                    queue.append(nxt)
        windows.append(_finalize_window(sorted(comp), pairs))
    windows.sort(key=lambda w: (w["oldPages"][0] if w["oldPages"] else 999999, w["newPages"][0] if w["newPages"] else 999999))
    return [w for w in windows if w["oldPages"] and w["newPages"]]


def _finalize_window(pair_indices: list[int], pairs: list[dict[str, Any]]) -> dict[str, Any]:
    old_set: set[int] = set()
    new_set: set[int] = set()
    split_merge_kind: str | None = None
    for idx in pair_indices:
        pair = pairs[idx]
        rel = str(pair.get("relation") or "")
        if rel == "split_candidate" and split_merge_kind is None:
            split_merge_kind = "split_candidate"
        elif rel == "merge_candidate" and split_merge_kind is None:
            split_merge_kind = "merge_candidate"
        elif rel == "nm_reflow_group" and split_merge_kind is None:
            split_merge_kind = "nm_reflow_group"
        for p in pair.get("oldPages") or ([pair["oldPage"]] if pair.get("oldPage") is not None else []):
            old_set.add(int(p))
        for p in pair.get("newPages") or ([pair["newPage"]] if pair.get("newPage") is not None else []):
            new_set.add(int(p))
    return {
        "pairIndices": list(pair_indices),
        "oldPages": sorted(old_set),
        "newPages": sorted(new_set),
        "splitMergeKind": split_merge_kind,
    }


def _extract_raw_page_units(page: dict[str, Any]) -> list[dict[str, Any]]:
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
        elif block.get("norm"):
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
    return [u for u in units if u.get("norm")]


def _can_stitch_same_page_units(
    cur: dict[str, Any],
    nxt: dict[str, Any],
    cur_txt: str,
    cur_norm: str,
    s1: float,
    s2: float,
) -> bool:
    """Strict geometric & structural guard for same-page soft-wrapped prose continuation."""
    if bool(cur.get("bold")) != bool(nxt.get("bold")) and (cur.get("bold") is not None and nxt.get("bold") is not None):
        return False
    cur_box = cur.get("endBBox") or cur.get("bbox")
    nxt_box = nxt.get("bbox")
    if cur_box and nxt_box and len(cur_box) >= 4 and len(nxt_box) >= 4:
        base_sz = max(s1, s2, 10.0)
        v_gap = float(nxt_box[1]) - float(cur_box[3])
        if v_gap < -2.5 or v_gap > max(24.0, 2.4 * base_sz):
            return False
        # Reject side-by-side columns with no horizontal overlap
        if float(cur_box[2]) < float(nxt_box[0]) - 8.0 or float(nxt_box[2]) < float(cur_box[0]) - 8.0:
            return False
        pg_size = cur.get("pageSize")
        page_w = float(pg_size[0]) if isinstance(pg_size, (list, tuple)) and len(pg_size) >= 2 and pg_size[0] else 595.0
        cur_w = float(cur_box[2]) - float(cur_box[0])
        has_open_delim = _has_unclosed_quote_or_paren(cur_txt)
        ends_soft_punct = cur_txt.rstrip().endswith(("，", ",", "、", "：", ":"))
        if cur_w < 0.52 * page_w and not has_open_delim and not ends_soft_punct:
            return False
    return len(cur_norm) >= 12 or _has_unclosed_quote_or_paren(cur_txt)


def _stitch_cross_page_units(
    units: list[dict[str, Any]],
    *,
    opposite_norms: set[str] | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Stitch soft-wrapped sentences split across lines or consecutive page boundaries inside the reflow stream."""
    if len(units) < 2:
        return units, 0
    out: list[dict[str, Any]] = []
    stitches = 0
    idx = 0
    while idx < len(units):
        cur = dict(units[idx])
        while idx + 1 < len(units):
            nxt = units[idx + 1]
            cur_end_page = int(cur.get("endPageNumber") or cur["pageNumber"])
            nxt_page = int(nxt["pageNumber"])
            is_same_page = nxt_page == cur_end_page
            is_next_page = nxt_page == cur_end_page + 1
            if not (is_same_page or is_next_page):
                break
            cur_norm = str(cur.get("norm") or "")
            nxt_norm = str(nxt.get("norm") or "")
            if opposite_norms and (cur_norm in opposite_norms or nxt_norm in opposite_norms):
                break
            cur_txt = str(cur.get("text") or "")
            nxt_txt = str(nxt.get("text") or "")
            if _ends_hard_terminator(cur_txt) or _starts_new_structure(nxt_txt):
                break
            s1 = float(cur.get("size") or 0.0)
            s2 = float(nxt.get("size") or 0.0)
            if s1 > 0 and s2 > 0 and abs(s1 - s2) > 1.2:
                break
            if is_same_page:
                if not _can_stitch_same_page_units(cur, nxt, cur_txt, cur_norm, s1, s2):
                    break
            else:
                if len(cur_norm) < 12 and not _has_unclosed_quote_or_paren(cur_txt):
                    break

            need_space = (
                bool(cur_txt)
                and bool(nxt_txt)
                and cur_txt[-1].isascii()
                and cur_txt[-1].isalnum()
                and nxt_txt[0].isascii()
                and nxt_txt[0].isalnum()
            )
            # Track exact character-offset origin segments so edits localize to the precise source page & bbox
            segments = list(cur.get("segments") or [])
            if not segments:
                segments.append(
                    {
                        "start": 0,
                        "end": len(cur_txt),
                        "pageNumber": int(cur["pageNumber"]),
                        "bbox": cur.get("bbox"),
                        "pageSize": cur.get("pageSize"),
                    }
                )
            sep_len = 1 if need_space else 0
            nxt_start = len(cur_txt) + sep_len
            combined_text = cur_txt + (" " if need_space else "") + nxt_txt
            segments.append(
                {
                    "start": nxt_start,
                    "end": len(combined_text),
                    "pageNumber": int(nxt_page),
                    "bbox": nxt.get("bbox"),
                    "pageSize": nxt.get("pageSize"),
                }
            )
            cur["segments"] = segments
            fonts = []
            if cur.get("font"):
                fonts.append(str(cur["font"]))
            if nxt.get("font"):
                fonts.append(str(nxt["font"]))
            for m in list(cur.get("puaMappings") or []) + list(nxt.get("puaMappings") or []):
                if m.get("font"):
                    fonts.append(str(m["font"]))
            combined_norm, combined_pua = normalize_text_with_pua(combined_text, fonts=fonts)
            cur["text"] = combined_text
            cur["norm"] = combined_norm
            if combined_pua:
                cur["puaMappings"] = combined_pua
            cur["endPageNumber"] = nxt_page
            cur["endBBox"] = nxt.get("bbox")
            pages_list = list(cur.get("pages") or [int(cur["pageNumber"])])
            if nxt_page not in pages_list:
                pages_list.append(nxt_page)
            cur["pages"] = pages_list
            if len(pages_list) > 1:
                cur["crossPageStitched"] = True
            if nxt.get("source") == "ocr" or nxt.get("method") == "paddleocr":
                cur["source"] = "ocr"
                if nxt.get("score") is not None:
                    cur_sc = cur.get("score")
                    cur["score"] = min(float(cur_sc), float(nxt["score"])) if cur_sc is not None else float(nxt["score"])
            stitches += 1
            idx += 1
        out.append(cur)
        idx += 1
    return out, stitches


def _detect_page_column_gutters(page_units: list[dict[str, Any]]) -> list[tuple[float, float]]:
    """Detect persistent vertical column whitespace gutters spanning >= 3 visual rows on a page (AUD-P1-06).

    Prevents `_merge_same_line_units` from concatenating left-column and right-column text across
    tight multi-column gutters (e.g. 10-16pt) while preserving genuine single-row inline merges.
    """
    boxed = [u for u in page_units if u.get("bbox") and len(u["bbox"]) >= 4]
    if len(boxed) < 6:
        return []
    # Cluster units into visual rows by vertical overlap
    rows: list[list[dict[str, Any]]] = []
    for u in sorted(boxed, key=lambda item: (float(item["bbox"][1]), float(item["bbox"][0]))):
        ub = u["bbox"]
        uy0, uy1 = float(ub[1]), float(ub[3])
        uh = max(1.0, uy1 - uy0)
        placed = False
        for row in reversed(rows):
            rb = row[0]["bbox"]
            ry0, ry1 = float(rb[1]), float(rb[3])
            rh = max(1.0, ry1 - ry0)
            ov = min(uy1, ry1) - max(uy0, ry0)
            if ov >= 0.40 * min(uh, rh):
                row.append(u)
                placed = True
                break
        if not placed:
            rows.append([u])

    # Collect horizontal gap intervals between substantial adjacent fragments on each multi-fragment row
    row_gaps: list[tuple[float, float]] = []
    for row in rows:
        if len(row) < 2:
            continue
        row.sort(key=lambda item: float(item["bbox"][0]))
        for idx_r in range(len(row) - 1):
            lb = row[idx_r]["bbox"]
            rb = row[idx_r + 1]["bbox"]
            l_w = float(lb[2]) - float(lb[0])
            r_w = float(rb[2]) - float(rb[0])
            gap = float(rb[0]) - float(lb[2])
            if gap >= 8.0 and l_w >= 24.0 and r_w >= 24.0:
                row_gaps.append((float(lb[2]), float(rb[0])))

    if len(row_gaps) < 3:
        return []

    # Cluster overlapping gap intervals; any vertical river supported by >= 3 rows with width >= 6pt is a gutter
    row_gaps.sort(key=lambda g: (g[0], g[1]))
    gutters: list[tuple[float, float]] = []
    used = [False] * len(row_gaps)
    for i_g, (g_l, g_r) in enumerate(row_gaps):
        if used[i_g]:
            continue
        inter_l, inter_r = g_l, g_r
        members = [i_g]
        for j_g in range(i_g + 1, len(row_gaps)):
            if used[j_g]:
                continue
            cand_l = max(inter_l, row_gaps[j_g][0])
            cand_r = min(inter_r, row_gaps[j_g][1])
            if cand_r - cand_l >= 6.0:
                inter_l, inter_r = cand_l, cand_r
                members.append(j_g)
        if len(members) >= 3 and (inter_r - inter_l) >= 6.0:
            for m_idx in members:
                used[m_idx] = True
            gutters.append((inter_l, inter_r))
    return gutters


def _crosses_column_gutter(box_a: list[float], box_b: list[float], gutters: list[tuple[float, float]]) -> bool:
    if not gutters:
        return False
    left_box, right_box = (box_a, box_b) if float(box_a[0]) <= float(box_b[0]) else (box_b, box_a)
    a_x1 = float(left_box[2])
    b_x0 = float(right_box[0])
    if b_x0 <= a_x1:
        return False
    for g_l, g_r in gutters:
        # Both sides lie on opposite sides of the detected vertical whitespace river
        if a_x1 <= g_r + 2.0 and b_x0 >= g_l - 2.0:
            return True
    return False


def _merge_same_line_units(units: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge horizontally adjacent units on the exact same visual line (e.g. inline bold/edited/superscript spans),
    strictly respecting detected multi-row vertical column gutters (AUD-P1-06).
    """
    if len(units) < 2:
        return units
    # Precompute persistent column gutters per page
    page_units_map: dict[int, list[dict[str, Any]]] = {}
    for u in units:
        page_units_map.setdefault(int(u["pageNumber"]), []).append(u)
    page_gutters: dict[int, list[tuple[float, float]]] = {
        pno: _detect_page_column_gutters(p_units) for pno, p_units in page_units_map.items()
    }

    out: list[dict[str, Any]] = []
    consumed: set[int] = set()
    n = len(units)
    for idx in range(n):
        if idx in consumed:
            continue
        cur = dict(units[idx])
        cur_pno = int(cur["pageNumber"])
        cur_gutters = page_gutters.get(cur_pno) or []
        cur_box = cur.get("bbox")
        if not cur_box or len(cur_box) < 4:
            consumed.add(idx)
            out.append(cur)
            continue
        consumed.add(idx)
        line_group: list[dict[str, Any]] = [cur]
        cy0, cy1 = float(cur_box[1]), float(cur_box[3])
        ch = max(1.0, cy1 - cy0)
        # Scan remaining units on the same page for same-visual-line horizontally adjacent spans
        # (handles incremental PDF edits appended later in the content stream without crossing column gutters).
        changed = True
        while changed:
            changed = False
            for scan in range(idx + 1, n):
                if scan in consumed:
                    continue
                cand = units[scan]
                if int(cand["pageNumber"]) != cur_pno:
                    break
                cbox = cand.get("bbox")
                if not cbox or len(cbox) < 4:
                    continue
                ny0, ny1 = float(cbox[1]), float(cbox[3])
                nh = max(1.0, ny1 - ny0)
                ov = min(cy1, ny1) - max(cy0, ny0)
                same_line = ov >= 0.35 * min(ch, nh) and abs(((cy0 + cy1) * 0.5) - ((ny0 + ny1) * 0.5)) <= 0.55 * max(ch, nh)
                if not same_line:
                    continue
                # Must be horizontally close to at least one existing fragment on this visual line
                # AND must never straddle a detected multi-row vertical column gutter.
                c_sz = float(cand.get("size") or 0.0)
                near_x = False
                for existing in line_group:
                    ebox = existing["bbox"]
                    if _crosses_column_gutter(ebox, cbox, cur_gutters):
                        continue
                    e_sz = max(float(existing.get("size") or 0.0), c_sz, 10.0)
                    max_gap = min(18.0, max(12.0, 1.6 * e_sz))
                    gap_right = float(cbox[0]) - float(ebox[2])
                    gap_left = float(ebox[0]) - float(cbox[2])
                    if (-3.0 <= gap_right <= max_gap) or (-3.0 <= gap_left <= max_gap):
                        near_x = True
                        break
                if not near_x:
                    continue
                line_group.append(dict(cand))
                consumed.add(scan)
                cy0 = min(cy0, ny0)
                cy1 = max(cy1, ny1)
                ch = max(ch, nh)
                changed = True

        if len(line_group) == 1:
            out.append(cur)
            continue

        # Sort left-to-right and merge fragments separated by small inline gaps without crossing column gutters
        line_group.sort(key=lambda u: float(u["bbox"][0]))
        merged_line: list[dict[str, Any]] = [line_group[0]]
        for frag in line_group[1:]:
            prev = merged_line[-1]
            pbox = prev["bbox"]
            fbox = frag["bbox"]
            h_gap = float(fbox[0]) - float(pbox[2])
            p_sz = max(float(prev.get("size") or 0.0), float(frag.get("size") or 0.0), 10.0)
            if (
                not _crosses_column_gutter(pbox, fbox, cur_gutters)
                and -3.0 <= h_gap <= min(18.0, max(12.0, 1.6 * p_sz))
            ):
                ptxt = str(prev.get("text") or "").rstrip("\r\n")
                ftxt = str(frag.get("text") or "").lstrip("\r\n")
                need_sp = (
                    bool(ptxt)
                    and bool(ftxt)
                    and ptxt[-1].isascii()
                    and ptxt[-1].isalnum()
                    and ftxt[0].isascii()
                    and ftxt[0].isalnum()
                    and h_gap > 1.5
                )
                comb_txt = ptxt + (" " if need_sp else "") + ftxt
                fonts = [str(f) for f in (prev.get("font"), frag.get("font")) if f]
                for m in list(prev.get("puaMappings") or []) + list(frag.get("puaMappings") or []):
                    if m.get("font"):
                        fonts.append(str(m["font"]))
                comb_norm, comb_pua = normalize_text_with_pua(comb_txt, fonts=fonts)
                prev["text"] = comb_txt
                prev["norm"] = comb_norm
                if comb_pua:
                    prev["puaMappings"] = comb_pua
                prev["bbox"] = [
                    min(float(pbox[0]), float(fbox[0])),
                    min(float(pbox[1]), float(fbox[1])),
                    max(float(pbox[2]), float(fbox[2])),
                    max(float(pbox[3]), float(fbox[3])),
                ]
            else:
                merged_line.append(frag)
        out.extend(merged_line)
    return out


def build_reflow_stream(
    pages_map: dict[int, dict[str, Any]],
    page_numbers: list[int],
    verified_table_boxes: dict[int, list[list[float]]] | None = None,
    *,
    opposite_norms: set[str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    """Build ordered (body_units, footer_units, cross_page_stitch_count) excluding verified table regions."""
    raw_body: list[dict[str, Any]] = []
    footers: list[dict[str, Any]] = []
    vbox_map = verified_table_boxes or {}

    for pno in sorted(page_numbers):
        page = pages_map.get(int(pno))
        if not page:
            continue
        pg_size = (float(page["width"]), float(page["height"]))
        boxes = vbox_map.get(int(pno)) or []
        for unit in _extract_raw_page_units(page):
            if boxes and _inside_boxes(unit.get("bbox"), boxes):
                continue
            item = {
                **unit,
                "pageNumber": int(pno),
                "pageSize": pg_size,
            }
            if is_page_footer(str(item.get("text") or "")):
                footers.append(item)
            else:
                raw_body.append(item)

    raw_body = _merge_same_line_units(raw_body)
    body, stitches = _stitch_cross_page_units(raw_body, opposite_norms=opposite_norms)
    return body, footers, stitches


def _find_order_inversions(
    matched_del_ins: list[tuple[int, int, int, int, tuple[str, int, int]]],
    ops: list[tuple[str, int, int]],
) -> set[int]:
    """Detect pairs whose relative position against surrounding exact-matched anchors inverted."""
    # Anchor map: old_idx -> new_idx
    anchors = [(oi, nj) for op, oi, nj in ops if op == "match"]
    if not anchors:
        return set()
    inverted_indices: set[int] = set()
    for idx, (_d_pos, oi, _i_pos, nj, _op) in enumerate(matched_del_ins):
        # Look for an anchor where old order and new order disagree wrt (oi, nj)
        for a_oi, a_nj in anchors:
            if (oi < a_oi and nj > a_nj) or (oi > a_oi and nj < a_nj):
                inverted_indices.add(idx)
                break
    return inverted_indices


def _collapse_exact_split_ops(
    ops: list[tuple[str, int, int]],
    old_body: list[dict[str, Any]],
    new_body: list[dict[str, Any]],
) -> list[tuple[str, int, int]]:
    """Collapse contiguous 1-to-N / N-to-1 non-match runs whose concatenated text is strictly identical.

    Handles cross-layout sentence-boundary splits where a narrow page wraps right after a
    sentence period (producing [A, B]) while a wider page wraps mid-sentence (producing [A+B]).
    Requires exact normalized text equality and identical critical tokens (zero false suppression).
    """
    out: list[tuple[str, int, int]] = []
    i = 0
    n = len(ops)
    while i < n:
        if ops[i][0] == "match":
            out.append(ops[i])
            i += 1
            continue
        j = i
        while j < n and ops[j][0] != "match":
            j += 1
        run = ops[i:j]
        k = 0
        m = len(run)
        while k < m:
            matched_len = 0
            for span in (2, 3, 4):
                if k + span > m:
                    break
                sub = run[k : k + span]
                o_idxs = [oi for op, oi, _nj in sub if op in ("delete", "replace") and oi >= 0]
                n_idxs = [nj for op, _oi, nj in sub if op in ("insert", "replace") and nj >= 0]
                if not o_idxs or not n_idxs or (len(o_idxs) == 1 and len(n_idxs) == 1):
                    continue
                if len(o_idxs) != 1 and len(n_idxs) != 1:
                    continue
                old_norm_cat = "".join(str(old_body[oi].get("norm") or "") for oi in o_idxs)
                new_norm_cat = "".join(str(new_body[nj].get("norm") or "") for nj in n_idxs)
                if not old_norm_cat or old_norm_cat != new_norm_cat:
                    continue
                old_txt_cat = "".join(str(old_body[oi].get("text") or "") for oi in o_idxs)
                new_txt_cat = "".join(str(new_body[nj].get("text") or "") for nj in n_idxs)
                if tokens_differ(old_txt_cat, new_txt_cat):
                    continue
                out.append(("match", o_idxs[0], n_idxs[0]))
                matched_len = span
                break
            if matched_len:
                k += matched_len
            else:
                out.append(run[k])
                k += 1
        i = j
    return out


def _combine_unit_slice(body: list[dict[str, Any]], idxs: list[int]) -> dict[str, Any]:
    first = dict(body[idxs[0]])
    if len(idxs) == 1:
        return first
    texts = [str(body[k].get("text") or "").rstrip("\r\n") for k in idxs]
    comb_txt = "".join(texts)
    segments: list[dict[str, Any]] = []
    offset = 0
    for k, seg_txt in zip(idxs, texts):
        u_k = body[k]
        existing_segs = u_k.get("segments")
        if existing_segs:
            for es in existing_segs:
                seg_len = int(es["end"]) - int(es["start"])
                segments.append(
                    {
                        "start": offset + int(es["start"]),
                        "end": offset + int(es["end"]),
                        "pageNumber": int(es["pageNumber"]),
                        "bbox": es.get("bbox"),
                        "pageSize": es.get("pageSize"),
                    }
                )
        else:
            segments.append(
                {
                    "start": offset,
                    "end": offset + len(seg_txt),
                    "pageNumber": int(u_k["pageNumber"]),
                    "bbox": u_k.get("bbox"),
                    "pageSize": u_k.get("pageSize"),
                }
            )
        offset += len(seg_txt)
    first["segments"] = segments
    fonts: list[str] = []
    for k in idxs:
        if body[k].get("font"):
            fonts.append(str(body[k]["font"]))
        for m in body[k].get("puaMappings") or []:
            if m.get("font"):
                fonts.append(str(m["font"]))
    comb_norm, comb_pua = normalize_text_with_pua(comb_txt, fonts=fonts)
    first["text"] = comb_txt
    first["norm"] = comb_norm
    if comb_pua:
        first["puaMappings"] = comb_pua
    same_page_boxes = [
        body[k]["bbox"]
        for k in idxs
        if body[k].get("bbox") and len(body[k]["bbox"]) >= 4 and int(body[k]["pageNumber"]) == int(first["pageNumber"])
    ]
    if same_page_boxes:
        first["bbox"] = [
            min(float(b[0]) for b in same_page_boxes),
            min(float(b[1]) for b in same_page_boxes),
            max(float(b[2]) for b in same_page_boxes),
            max(float(b[3]) for b in same_page_boxes),
        ]
    pages_list = sorted({int(body[k]["pageNumber"]) for k in idxs})
    first["pages"] = pages_list
    first["endPageNumber"] = pages_list[-1]
    if len(pages_list) > 1:
        first["crossPageStitched"] = True
    return first


def _resolve_edited_origin(
    unit: dict[str, Any],
    other_text: str,
) -> tuple[dict[str, Any], int, tuple[float, float]]:
    """Resolve exact source page & bbox for a stitched/combined multi-segment unit based on where
    the character difference actually occurs against `other_text` (AUD-P1-06).
    """
    segments = unit.get("segments")
    if not segments or len(segments) < 2:
        return unit, int(unit["pageNumber"]), unit["pageSize"]
    own_text = str(unit.get("text") or "")
    if not own_text or not other_text:
        return unit, int(unit["pageNumber"]), unit["pageSize"]
    sm = SequenceMatcher(None, own_text, other_text, autojunk=False)
    changed_spans: list[tuple[int, int]] = []
    for tag, i1, i2, _j1, _j2 in sm.get_opcodes():
        if tag != "equal":
            changed_spans.append((i1, max(i2, i1 + 1)))
    if not changed_spans:
        return unit, int(unit["pageNumber"]), unit["pageSize"]
    # Find which segments intersect the edited character spans
    hit_segs: list[dict[str, Any]] = []
    for seg in segments:
        s0, s1 = int(seg["start"]), int(seg["end"])
        for c0, c1 in changed_spans:
            if max(s0, c0) < min(s1, c1) or (c0 == s0 and c0 <= s1):
                hit_segs.append(seg)
                break
    if not hit_segs:
        return unit, int(unit["pageNumber"]), unit["pageSize"]
    # Prefer the specific page owning the edited span; if multiple segments on that same page, union their bboxes
    target_page = int(hit_segs[0]["pageNumber"])
    same_page_hits = [s for s in hit_segs if int(s["pageNumber"]) == target_page]
    boxes = [s["bbox"] for s in same_page_hits if s.get("bbox") and len(s["bbox"]) >= 4]
    resolved_bbox = (
        [
            min(float(b[0]) for b in boxes),
            min(float(b[1]) for b in boxes),
            max(float(b[2]) for b in boxes),
            max(float(b[3]) for b in boxes),
        ]
        if boxes
        else unit.get("bbox")
    )
    resolved_size = same_page_hits[0].get("pageSize") or unit["pageSize"]
    if target_page == int(unit["pageNumber"]) and resolved_bbox == unit.get("bbox"):
        return unit, target_page, resolved_size
    localized = dict(unit)
    localized["pageNumber"] = target_page
    localized["bbox"] = resolved_bbox
    localized["pageSize"] = resolved_size
    return localized, target_page, resolved_size


def _consolidate_edited_split_ops(
    ops: list[tuple[str, int, int]],
    old_body: list[dict[str, Any]],
    new_body: list[dict[str, Any]],
) -> tuple[list[tuple[str, int, int]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Consolidate contiguous 1-to-N / N-to-1 edited non-match runs into one cohesive replace diff.

    Never drops or suppresses any difference: when a single clause is split across 2-4 fragments on
    one side AND edited (e.g. `10 日` -> `15 日` across wrapped lines), combining the fragments into
    one replace op preserves 100% of the edit while eliminating shattered delete/insert fragments.
    """
    old_ext = list(old_body)
    new_ext = list(new_body)
    out: list[tuple[str, int, int]] = []
    i = 0
    n = len(ops)
    while i < n:
        if ops[i][0] == "match":
            out.append(ops[i])
            i += 1
            continue
        j = i
        while j < n and ops[j][0] != "match":
            j += 1
        run = ops[i:j]
        k = 0
        m = len(run)
        while k < m:
            merged_span = 0
            # Try spans 2..4 (preferring smaller exact-clause spans with highest concatenated similarity)
            best_choice: tuple[float, int, list[int], list[int]] | None = None
            for span in (2, 3, 4):
                if k + span > m:
                    break
                sub = run[k : k + span]
                o_idxs = [oi for op, oi, _nj in sub if op in ("delete", "replace") and oi >= 0]
                n_idxs = [nj for op, _oi, nj in sub if op in ("insert", "replace") and nj >= 0]
                if not o_idxs or not n_idxs or (len(o_idxs) == 1 and len(n_idxs) == 1):
                    continue
                if len(o_idxs) > 4 or len(n_idxs) > 4:
                    continue
                o_pages_span = sorted({int(old_body[oi]["pageNumber"]) for oi in o_idxs})
                n_pages_span = sorted({int(new_body[nj]["pageNumber"]) for nj in n_idxs})
                if len(o_pages_span) > 2 or (len(o_pages_span) == 2 and o_pages_span[1] - o_pages_span[0] > 1):
                    continue
                if len(n_pages_span) > 2 or (len(n_pages_span) == 2 and n_pages_span[1] - n_pages_span[0] > 1):
                    continue
                o_cat = "".join(str(old_body[oi].get("norm") or "") for oi in o_idxs)
                n_cat = "".join(str(new_body[nj].get("norm") or "") for nj in n_idxs)
                if not o_cat or not n_cat:
                    continue
                sim = fuzz.ratio(o_cat, n_cat)
                # Ensure concatenating strictly improves similarity over the best individual pair in the run
                indiv_best = max(
                    (
                        fuzz.ratio(str(old_body[oi].get("norm") or ""), str(new_body[nj].get("norm") or ""))
                        for oi in o_idxs
                        for nj in n_idxs
                    ),
                    default=0.0,
                )
                min_frag_len = min(
                    [len(str(old_body[oi].get("norm") or "")) for oi in o_idxs]
                    + [len(str(new_body[nj].get("norm") or "")) for nj in n_idxs]
                )
                min_gain = 1.0 if min_frag_len <= 6 else 4.0
                if sim >= 72.0 and sim >= indiv_best + min_gain:
                    if best_choice is None or sim > best_choice[0]:
                        best_choice = (sim, span, o_idxs, n_idxs)
            if best_choice is not None:
                _sim, span, o_idxs, n_idxs = best_choice
                o_unit = _combine_unit_slice(old_body, o_idxs)
                n_unit = _combine_unit_slice(new_body, n_idxs)
                new_o_idx = len(old_ext)
                old_ext.append(o_unit)
                new_n_idx = len(new_ext)
                new_ext.append(n_unit)
                if o_unit.get("norm") == n_unit.get("norm") and not tokens_differ(
                    str(o_unit.get("text") or ""), str(n_unit.get("text") or "")
                ):
                    out.append(("match", new_o_idx, new_n_idx))
                else:
                    out.append(("replace", new_o_idx, new_n_idx))
                merged_span = span
            if merged_span:
                k += merged_span
            else:
                out.append(run[k])
                k += 1
        i = j
    return out, old_ext, new_ext


def diff_reflow_window(
    old_pages_map: dict[int, dict[str, Any]],
    new_pages_map: dict[int, dict[str, Any]],
    window: dict[str, Any],
    *,
    verified_old_boxes: dict[int, list[list[float]]] | None = None,
    verified_new_boxes: dict[int, list[list[float]]] | None = None,
    old_to_new_hint: dict[int, int] | None = None,
    new_to_old_hint: dict[int, int] | None = None,
    method: str = "pymupdf-text-block",
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Run Global Reflow sequence alignment over a connected multi-page window."""
    from app.services.pdf_compare.text_diff import _align, _build_text_op_diff, _make

    old_raw_norms = {
        str(u.get("norm") or "")
        for pno in window["oldPages"]
        if int(pno) in old_pages_map
        for u in _extract_raw_page_units(old_pages_map[int(pno)])
        if u.get("norm")
    }
    new_raw_norms = {
        str(u.get("norm") or "")
        for pno in window["newPages"]
        if int(pno) in new_pages_map
        for u in _extract_raw_page_units(new_pages_map[int(pno)])
        if u.get("norm")
    }

    old_body, old_footers, old_stitches = build_reflow_stream(
        old_pages_map, window["oldPages"], verified_old_boxes, opposite_norms=new_raw_norms
    )
    new_body, new_footers, new_stitches = build_reflow_stream(
        new_pages_map, window["newPages"], verified_new_boxes, opposite_norms=old_raw_norms
    )
    if len(old_body) * len(new_body) > _MAX_REFLOW_DP_CELLS:
        return [], None

    ops = _align(old_body, new_body, is_one_to_one=False)
    ops = _collapse_exact_split_ops(ops, old_body, new_body)
    ops, old_body, new_body = _consolidate_edited_split_ops(ops, old_body, new_body)

    # Identify exact/near-exact relocated deletes+inserts across page/clause order swaps.
    # For exact matches, pick the nearest relative-position insert rather than greedily binding to the first
    # unused occurrence (which falsely cross-wires repeated form labels like 男/女/是/否 across pages).
    old_norm_counts: dict[str, int] = {}
    for u in old_body:
        k = str(u.get("norm") or "")
        old_norm_counts[k] = old_norm_counts.get(k, 0) + 1
    new_norm_counts: dict[str, int] = {}
    for u in new_body:
        k = str(u.get("norm") or "")
        new_norm_counts[k] = new_norm_counts.get(k, 0) + 1

    old_len_f = float(max(1, len(old_body)))
    new_len_f = float(max(1, len(new_body)))
    del_positions = [idx for idx, (op, _i, _j) in enumerate(ops) if op == "delete"]
    ins_positions = [idx for idx, (op, _i, _j) in enumerate(ops) if op == "insert"]
    used_ins: set[int] = set()
    relocated_pairs: list[tuple[int, int, int, int, tuple[str, int, int]]] = []

    for d_pos in del_positions:
        oi = ops[d_pos][1]
        lu = old_body[oi]
        ln = str(lu.get("norm") or "")
        lt = str(lu.get("text") or "")
        rel_o = oi / old_len_f
        best_i_pos = -1
        best_sim = 0.0
        best_dist = 1e9
        for i_pos in ins_positions:
            if i_pos in used_ins:
                continue
            nj = ops[i_pos][2]
            ru = new_body[nj]
            rn = str(ru.get("norm") or "")
            rt = str(ru.get("text") or "")
            dist = abs(rel_o - (nj / new_len_f))
            if ln == rn:
                if best_sim < 100.0 or dist < best_dist:
                    best_i_pos = i_pos
                    best_sim = 100.0
                    best_dist = dist
                continue
            if best_sim >= 100.0:
                continue
            if min(len(ln), len(rn)) >= 8 and not tokens_differ(lt, rt):
                sim = fuzz.ratio(ln, rn)
                if sim >= 92.0 and (sim > best_sim or (sim == best_sim and dist < best_dist)):
                    best_sim = sim
                    best_i_pos = i_pos
                    best_dist = dist
        if best_i_pos >= 0:
            used_ins.add(best_i_pos)
            nj = ops[best_i_pos][2]
            relocated_pairs.append((d_pos, oi, best_i_pos, nj, ("equal" if best_sim == 100.0 else "near", d_pos, best_i_pos)))

    relocated_del_set = {item[0] for item in relocated_pairs}
    relocated_ins_set = {item[2] for item in relocated_pairs}
    raw_inverted_indices = _find_order_inversions(relocated_pairs, ops)
    # Only flag substantive unique clauses as inverted relocations; short repeated form tokens
    # (e.g. 男/女/是/否/姓名：/其他) naturally repeat across form grids and are not inverted clauses.
    inverted_indices: set[int] = {
        idx
        for idx in raw_inverted_indices
        if len(str(old_body[relocated_pairs[idx][1]].get("norm") or "")) >= 10
        and old_norm_counts.get(str(old_body[relocated_pairs[idx][1]].get("norm") or ""), 0) == 1
        and new_norm_counts.get(str(new_body[relocated_pairs[idx][3]].get("norm") or ""), 0) == 1
    }

    diffs: list[dict[str, Any]] = []
    fallback_old_p = window["oldPages"][0] if window["oldPages"] else None
    fallback_new_p = window["newPages"][0] if window["newPages"] else None
    o2n = old_to_new_hint or {}
    n2o = new_to_old_hint or {}

    split_merge_kind = window.get("splitMergeKind")

    def _enrich_stitched_evidence(d: dict[str, Any], left: dict[str, Any] | None, right: dict[str, Any] | None) -> dict[str, Any]:
        ev = d.setdefault("evidence", {})
        ev["fromGlobalReflow"] = True
        if split_merge_kind:
            ev["fromSplitMerge"] = split_merge_kind
        if left and left.get("crossPageStitched"):
            ev["oldCrossPageStitched"] = {
                "pages": left.get("pages") or [left["pageNumber"]],
                "endBBox": left.get("endBBox"),
            }
        if right and right.get("crossPageStitched"):
            ev["newCrossPageStitched"] = {
                "pages": right.get("pages") or [right["pageNumber"]],
                "endBBox": right.get("endBBox"),
            }
        return d

    for op, i, j in ops:
        if op == "replace":
            left = old_body[i]
            right = new_body[j]
            if left["norm"] == right["norm"]:
                continue
            loc_left, loc_old_p, loc_old_sz = _resolve_edited_origin(left, str(right.get("text") or ""))
            loc_right, loc_new_p, loc_new_sz = _resolve_edited_origin(right, str(left.get("text") or ""))
            d = _build_text_op_diff(
                "replace",
                loc_left,
                loc_right,
                loc_old_p,
                loc_new_p,
                loc_old_sz,
                loc_new_sz,
                method,
            )
            diffs.append(_enrich_stitched_evidence(d, left, right))

    for d_idx, item in enumerate(relocated_pairs):
        _d_pos, oi, _i_pos, nj, _meta = item
        left = old_body[oi]
        right = new_body[nj]
        is_inv = d_idx in inverted_indices
        if left["norm"] != right["norm"]:
            loc_left, loc_old_p, loc_old_sz = _resolve_edited_origin(left, str(right.get("text") or ""))
            loc_right, loc_new_p, loc_new_sz = _resolve_edited_origin(right, str(left.get("text") or ""))
            d = _build_text_op_diff(
                "replace",
                loc_left,
                loc_right,
                loc_old_p,
                loc_new_p,
                loc_old_sz,
                loc_new_sz,
                method,
            )
            if is_inv:
                d.setdefault("evidence", {})["orderInverted"] = True
            diffs.append(_enrich_stitched_evidence(d, left, right))
        elif is_inv:
            diffs.append(
                _make(
                    "layout",
                    "low",
                    0.88,
                    True,
                    left["pageNumber"],
                    right["pageNumber"],
                    left["text"],
                    right["text"],
                    left.get("bbox"),
                    right.get("bbox"),
                    left["pageSize"],
                    right["pageSize"],
                    method,
                    {
                        "kind": "relocated_clause",
                        "orderInverted": True,
                        "fromGlobalReflow": True,
                        "oldNorm": left["norm"],
                        "newNorm": right["norm"],
                    },
                )
            )

    for idx, (op, i, j) in enumerate(ops):
        if op == "delete" and idx not in relocated_del_set:
            left = old_body[i]
            d = _build_text_op_diff(
                "delete",
                left,
                None,
                left["pageNumber"],
                o2n.get(int(left["pageNumber"]), fallback_new_p),
                left["pageSize"],
                None,
                method,
            )
            diffs.append(_enrich_stitched_evidence(d, left, None))
        elif op == "insert" and idx not in relocated_ins_set:
            right = new_body[j]
            d = _build_text_op_diff(
                "insert",
                None,
                right,
                n2o.get(int(right["pageNumber"]), fallback_old_p),
                right["pageNumber"],
                None,
                right["pageSize"],
                method,
            )
            diffs.append(_enrich_stitched_evidence(d, None, right))

    # Align page-number footers independently (never lost, never confused with body prose)
    footer_ops = _align(old_footers, new_footers, is_one_to_one=False)
    for op, i, j in footer_ops:
        if op == "match":
            continue
        if op == "replace":
            left, right = old_footers[i], new_footers[j]
            if left["norm"] == right["norm"]:
                continue
            d = _build_text_op_diff(
                "replace", left, right, left["pageNumber"], right["pageNumber"],
                left["pageSize"], right["pageSize"], method,
            )
            d.setdefault("evidence", {})["fromGlobalReflow"] = True
            diffs.append(d)
        elif op == "delete":
            left = old_footers[i]
            d = _build_text_op_diff(
                "delete", left, None, left["pageNumber"], o2n.get(int(left["pageNumber"]), fallback_new_p),
                left["pageSize"], None, method,
            )
            d.setdefault("evidence", {})["fromGlobalReflow"] = True
            diffs.append(d)
        elif op == "insert":
            right = new_footers[j]
            d = _build_text_op_diff(
                "insert", None, right, n2o.get(int(right["pageNumber"]), fallback_old_p), right["pageNumber"],
                None, right["pageSize"], method,
            )
            d.setdefault("evidence", {})["fromGlobalReflow"] = True
            diffs.append(d)

    matched_body = sum(1 for op, _i, _j in ops if op == "match") + sum(
        1 for idx, _ in enumerate(relocated_pairs) if idx not in inverted_indices
    )
    min_body_units = min(len(old_body), len(new_body))
    match_ratio = matched_body / float(max(1, min_body_units)) if min_body_units > 0 else 0.0
    reflow_verified = bool(min_body_units >= 3 and match_ratio >= 0.70)
    audit = {
        "oldPages": list(window["oldPages"]),
        "newPages": list(window["newPages"]),
        "oldBodyUnits": len(old_body),
        "newBodyUnits": len(new_body),
        "matchedBodyUnits": matched_body,
        "oldCrossPageStitches": old_stitches,
        "newCrossPageStitches": new_stitches,
        "relocatedClauses": len(inverted_indices),
        "diffCount": len(diffs),
        "reflowVerified": reflow_verified,
    }
    return diffs, audit

"""Pure-deterministic native vector table topology normalizer (zero-model TSR).

Extracts tables directly from PyMuPDF `page.get_drawings()` primitives + text spans:
1. Normalizes 1-rect vs 4-segments, thin filled-rect rules, 0-width hairlines, and collinear dashed lines.
2. Computes exact X/Y grid intersections and uses Union-Find on missing interior edges for arbitrary
   column `rowspan` and `colspan`.
3. Builds 1-3 row hierarchical header paths and supports zebra-striped borderless tables.
4. Enforces a Fail-Closed text conservation check (`boundaryUncertain=True` if any text inside table
   bbox was not captured by cells).
"""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from typing import Any

from app.services.pdf_compare.formula_ir import parse_cell_formula_ir
from app.services.pdf_compare.normalize import normalize_text
from app.services.pdf_compare.session import transform_bbox

_AXIS_TOL = 2.0
_DASH_GAP_TOL = 8.0
_MIN_SEG_LEN = 6.0
_MAX_RULE_THICKNESS = 2.2


def _cluster_coords(vals: list[float], tol: float = _AXIS_TOL) -> list[float]:
    if not vals:
        return []
    ordered = sorted(vals)
    clusters: list[list[float]] = [[ordered[0]]]
    for v in ordered[1:]:
        if v - clusters[-1][-1] <= tol:
            clusters[-1].append(v)
        else:
            clusters.append([v])
    return [round(sum(c) / len(c), 2) for c in clusters]


def _merge_collinear(
    segs: list[tuple[float, float, float]],
    *,
    axis_tol: float = _AXIS_TOL,
    gap_tol: float = _DASH_GAP_TOL,
) -> list[tuple[float, float, float]]:
    """Merge collinear / dashed segments `(axis_coord, start, end)`."""
    if not segs:
        return []
    segs_sorted = sorted(segs, key=lambda s: (s[0], s[1]))
    groups: list[list[tuple[float, float, float]]] = [[segs_sorted[0]]]
    for s in segs_sorted[1:]:
        if abs(s[0] - groups[-1][0][0]) <= axis_tol:
            groups[-1].append(s)
        else:
            groups.append([s])

    merged: list[tuple[float, float, float]] = []
    for grp in groups:
        avg_axis = sum(s[0] for s in grp) / len(grp)
        intervals = sorted((min(s[1], s[2]), max(s[1], s[2])) for s in grp)
        cur_s, cur_e = intervals[0]
        for s0, e0 in intervals[1:]:
            if s0 <= cur_e + gap_tol:
                cur_e = max(cur_e, e0)
            else:
                if cur_e - cur_s >= _MIN_SEG_LEN:
                    merged.append((round(avg_axis, 2), round(cur_s, 2), round(cur_e, 2)))
                cur_s, cur_e = s0, e0
        if cur_e - cur_s >= _MIN_SEG_LEN:
            merged.append((round(avg_axis, 2), round(cur_s, 2), round(cur_e, 2)))
    return merged


def _extract_raw_segments_and_bands(
    page: Any,
    rot_mat: Any = None,
    *,
    raw_drawings: list[dict[str, Any]] | None = None,
) -> tuple[list[tuple[float, float, float]], list[tuple[float, float, float]], list[dict[str, Any]]]:
    """Extract horizontal segments (y, x0, x1), vertical segments (x, y0, y1), and shaded fill bands."""
    h_segs: list[tuple[float, float, float]] = []
    v_segs: list[tuple[float, float, float]] = []
    fill_bands: list[dict[str, Any]] = []

    if raw_drawings is None:
        try:
            raw_drawings = page.get_drawings() or []
        except Exception:
            return h_segs, v_segs, fill_bands

    for d in raw_drawings:
        has_stroke = d.get("color") is not None
        fill = d.get("fill")
        has_fill = fill is not None
        items = d.get("items") or []

        for item in items:
            if not item:
                continue
            op = item[0]
            if op == "l" and len(item) >= 3:
                p1, p2 = item[1], item[2]
                bb = transform_bbox([min(p1.x, p2.x), min(p1.y, p2.y), max(p1.x, p2.x), max(p1.y, p2.y)], rot_mat)
                w = bb[2] - bb[0]
                h = bb[3] - bb[1]
                if h <= _MAX_RULE_THICKNESS and w >= _MIN_SEG_LEN:
                    h_segs.append(((bb[1] + bb[3]) * 0.5, bb[0], bb[2]))
                elif w <= _MAX_RULE_THICKNESS and h >= _MIN_SEG_LEN:
                    v_segs.append(((bb[0] + bb[2]) * 0.5, bb[1], bb[3]))
            elif op == "re" and len(item) >= 2:
                r = item[1]
                bb = transform_bbox([r.x0, r.y0, r.x1, r.y1], rot_mat)
                w = bb[2] - bb[0]
                h = bb[3] - bb[1]
                if w < 1.0 and h < 1.0:
                    continue
                # Thin filled or stroked rect -> single line rule
                if h <= _MAX_RULE_THICKNESS and w >= _MIN_SEG_LEN:
                    h_segs.append(((bb[1] + bb[3]) * 0.5, bb[0], bb[2]))
                elif w <= _MAX_RULE_THICKNESS and h >= _MIN_SEG_LEN:
                    v_segs.append(((bb[0] + bb[2]) * 0.5, bb[1], bb[3]))
                else:
                    if has_stroke:
                        # 1 stroked rect -> 4 boundary segments
                        h_segs.append((bb[1], bb[0], bb[2]))
                        h_segs.append((bb[3], bb[0], bb[2]))
                        v_segs.append((bb[0], bb[1], bb[3]))
                        v_segs.append((bb[2], bb[1], bb[3]))
                    if has_fill and w >= 120.0 and 10.0 <= h <= 46.0:
                        fill_bands.append({"bbox": bb, "fill": tuple(round(float(c), 3) for c in fill) if isinstance(fill, (list, tuple)) else ()})

    return _merge_collinear(h_segs), _merge_collinear(v_segs), fill_bands


def extract_page_segments_and_bands(
    page: Any,
    rot_mat: Any = None,
    *,
    raw_drawings: list[dict[str, Any]] | None = None,
) -> tuple[list[tuple[float, float, float]], list[tuple[float, float, float]], list[dict[str, Any]]]:
    """Public single-pass segment & fill-band extractor reused by tables.py and vector_table.py."""
    return _extract_raw_segments_and_bands(page, rot_mat=rot_mat, raw_drawings=raw_drawings)


def _count_distinct_coords(coords: list[float], min_gap: float = 10.0) -> int:
    if not coords:
        return 0
    s = sorted(coords)
    cnt = 1
    last = s[0]
    for c in s[1:]:
        if c - last >= min_gap:
            cnt += 1
            last = c
    return cnt


def has_line_table_candidates(
    h_segs: list[tuple[float, float, float]],
    v_segs: list[tuple[float, float, float]],
    *,
    tol: float = 3.0,
) -> tuple[bool, bool]:
    """Fast O((H+V) log V) pre-check returning (has_grid_candidate, has_single_row_candidate).

    PyMuPDF `find_tables(strategy='lines')` (default snap/intersection tolerance = 3pt) requires
    intersecting horizontal & vertical rules forming enclosed cells (>=2 distinct h-lines and
    >=3 distinct column v-lines >=10pt apart for a 1-row continuation, >=3 distinct h-lines and
    >=3 distinct column v-lines for a >=2x2 bordered table).
    """
    if len(h_segs) < 2 or len(v_segs) < 3:
        return False, False
    v_sorted = sorted(v_segs, key=lambda s: s[0])
    v_xs = [s[0] for s in v_sorted]
    h_hit_ys: list[float] = []
    v_hit_xs: list[float] = []
    for hy, hx0, hx1 in h_segs:
        lo = bisect_left(v_xs, hx0 - tol)
        hi = bisect_right(v_xs, hx1 + tol)
        inter_xs: list[float] = []
        for vi in range(lo, hi):
            vx, vy0, vy1 = v_sorted[vi]
            if vy0 - tol <= hy <= vy1 + tol:
                inter_xs.append(vx)
        if _count_distinct_coords(inter_xs, min_gap=10.0) >= 2:
            h_hit_ys.append(hy)
            v_hit_xs.extend(inter_xs)
    distinct_h = _count_distinct_coords(h_hit_ys, min_gap=6.0)
    distinct_v = _count_distinct_coords(v_hit_xs, min_gap=10.0)
    has_single_row = distinct_h >= 2 and distinct_v >= 3
    has_grid = distinct_h >= 3 and distinct_v >= 3
    return has_grid, has_single_row


def _has_h_edge(
    h_segs: list[tuple[float, float, float]],
    y: float,
    x0: float,
    x1: float,
    *,
    h_ys: list[float] | None = None,
) -> bool:
    span = max(1.0, x1 - x0)
    covered = 0.0
    tol = _AXIS_TOL + 1.0
    if h_ys is not None:
        lo = bisect_left(h_ys, y - tol)
        hi = bisect_right(h_ys, y + tol)
        for idx in range(lo, hi):
            _hy, hx0, hx1 = h_segs[idx]
            ov = min(hx1, x1) - max(hx0, x0)
            if ov > 0:
                covered += ov
        return covered / span >= 0.65
    for hy, hx0, hx1 in h_segs:
        if abs(hy - y) <= tol:
            ov = min(hx1, x1) - max(hx0, x0)
            if ov > 0:
                covered += ov
    return covered / span >= 0.65


def _has_v_edge(
    v_segs: list[tuple[float, float, float]],
    x: float,
    y0: float,
    y1: float,
    *,
    v_xs: list[float] | None = None,
) -> bool:
    span = max(1.0, y1 - y0)
    covered = 0.0
    tol = _AXIS_TOL + 1.0
    if v_xs is not None:
        lo = bisect_left(v_xs, x - tol)
        hi = bisect_right(v_xs, x + tol)
        for idx in range(lo, hi):
            _vx, vy0, vy1 = v_segs[idx]
            ov = min(vy1, y1) - max(vy0, y0)
            if ov > 0:
                covered += ov
        return covered / span >= 0.65
    for vx, vy0, vy1 in v_segs:
        if abs(vx - x) <= tol:
            ov = min(vy1, y1) - max(vy0, y0)
            if ov > 0:
                covered += ov
    return covered / span >= 0.65


def _spans_from_blocks(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for blk in blocks:
        for sp in blk.get("spans") or []:
            txt = str(sp.get("text") or "").strip()
            bb = sp.get("bbox")
            if txt and bb and len(bb) >= 4:
                out.append(sp)
    return out


def _sort_cell_spans_visual_order(sps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Order spans inside a table cell top-to-bottom by visual line, then left-to-right.

    Uses vertical overlap / center-band clustering instead of fixed `round(y0 / 4.0)` quantization
    so superscripts (e.g. `(1+2.5%)^(n-1)`) and subscripts remain on their parent visual line in
    strict left-to-right reading order regardless of sub-point baseline jitter across PDF exporters.
    """
    if len(sps) <= 1:
        return list(sps)
    ordered_y = sorted(sps, key=lambda s: ((float(s["bbox"][1]) + float(s["bbox"][3])) * 0.5, float(s["bbox"][0])))
    lines: list[dict[str, Any]] = []
    for sp in ordered_y:
        y0, y1 = float(sp["bbox"][1]), float(sp["bbox"][3])
        h = max(1.0, y1 - y0)
        cy = (y0 + y1) * 0.5
        best_line = None
        for ln in lines:
            ov = min(y1, ln["y1"]) - max(y0, ln["y0"])
            max_h = max(h, ln["h"])
            # Superscripts/subscripts typically overlap or sit within 0.55x base line height of center
            if ov > 0.0 or abs(cy - ln["cy"]) <= 0.55 * max_h:
                best_line = ln
                break
        if best_line is not None:
            best_line["spans"].append(sp)
            # Track primary (tallest) span bounds so small superscripts don't drift the line band upward
            if h >= best_line["h"]:
                best_line["y0"] = min(best_line["y0"], y0)
                best_line["y1"] = max(best_line["y1"], y1)
                best_line["h"] = h
                best_line["cy"] = cy
        else:
            lines.append({"y0": y0, "y1": y1, "h": h, "cy": cy, "spans": [sp]})
    lines.sort(key=lambda ln: ln["cy"])
    out: list[dict[str, Any]] = []
    for ln in lines:
        ln["spans"].sort(key=lambda s: float(s["bbox"][0]))
        out.extend(ln["spans"])
    return out


def _cluster_grid_components(
    h_segs: list[tuple[float, float, float]],
    v_segs: list[tuple[float, float, float]],
) -> list[tuple[list[tuple[float, float, float]], list[tuple[float, float, float]]]]:
    """Split page segments into connected table bounding components in O((H + V) log V)."""
    if len(h_segs) < 3 or len(v_segs) < 2:
        return []
    n_h = len(h_segs)
    v_sorted = sorted(v_segs, key=lambda s: s[0])
    v_xs = [s[0] for s in v_sorted]
    n_v = len(v_sorted)
    total = n_h + n_v
    parent = list(range(total))

    def _find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def _union(a: int, b: int) -> None:
        ra, rb = _find(a), _find(b)
        if ra != rb:
            parent[ra] = rb

    tol = 4.0
    for hi, (hy, hx0, hx1) in enumerate(h_segs):
        lo = bisect_left(v_xs, hx0 - tol)
        hi_v = bisect_right(v_xs, hx1 + tol)
        for vi in range(lo, hi_v):
            _vx, vy0, vy1 = v_sorted[vi]
            if vy0 - tol <= hy <= vy1 + tol:
                _union(hi, n_h + vi)

    comp_h: dict[int, list[tuple[float, float, float]]] = {}
    comp_v: dict[int, list[tuple[float, float, float]]] = {}
    for hi, seg in enumerate(h_segs):
        comp_h.setdefault(_find(hi), []).append(seg)
    for vi, seg in enumerate(v_sorted):
        comp_v.setdefault(_find(n_h + vi), []).append(seg)

    out: list[tuple[list[tuple[float, float, float]], list[tuple[float, float, float]]]] = []
    for root in sorted(set(comp_h.keys()) & set(comp_v.keys())):
        hs = comp_h[root]
        vs = comp_v[root]
        if len(hs) >= 3 and len(vs) >= 2:
            out.append((hs, vs))
    return out


def _find_band_index(coords: list[float], val: float, count: int, tol: float = 1.5) -> int:
    """Exact first-match band lookup matching `next((i for i in range(count) if coords[i]-tol <= val <= coords[i+1]+tol), -1)`."""
    idx = bisect_right(coords, val + tol) - 1
    start = max(0, idx - 2)
    end = min(count, idx + 2)
    for i in range(start, end):
        if coords[i] - tol <= val <= coords[i + 1] + tol:
            return i
    return -1


def extract_vector_topology_tables(
    page: Any,
    blocks: list[dict[str, Any]],
    rot_mat: Any = None,
    *,
    raw_drawings: list[dict[str, Any]] | None = None,
    precomputed_segments: tuple[
        list[tuple[float, float, float]],
        list[tuple[float, float, float]],
        list[dict[str, Any]],
    ] | None = None,
    component_boxes_out: list[list[float]] | None = None,
) -> list[dict[str, Any]]:
    """Build exact-topology tables from native PDF drawings with Union-Find rowspan/colspan & text conservation."""
    from app.services.pdf_compare.tables import _as_table

    if precomputed_segments is not None:
        h_segs, v_segs, fill_bands = precomputed_segments
    else:
        h_segs, v_segs, fill_bands = _extract_raw_segments_and_bands(
            page,
            rot_mat=rot_mat,
            raw_drawings=raw_drawings,
        )
    all_spans = _spans_from_blocks(blocks)
    if not all_spans:
        return []

    tables_out: list[dict[str, Any]] = []

    # 1. Bordered / dashed / 0-width / 1-rect vector grids
    for hs, vs in _cluster_grid_components(h_segs, v_segs):
        ys = _cluster_coords([s[0] for s in hs])
        xs = _cluster_coords([s[0] for s in vs])
        if len(ys) < 3 or len(xs) < 3:
            continue
        n_rows = len(ys) - 1
        n_cols = len(xs) - 1
        if n_rows < 2 or n_cols < 2 or n_rows > 120 or n_cols > 24:
            continue

        tbl_bbox = [xs[0], ys[0], xs[-1], ys[-1]]
        if component_boxes_out is not None:
            component_boxes_out.append(tbl_bbox)

        # Pre-sort component segments once for O(log S) edge lookups across all cells
        hs_sorted = sorted(hs, key=lambda s: s[0])
        hs_ys = [s[0] for s in hs_sorted]
        vs_sorted = sorted(vs, key=lambda s: s[0])
        vs_xs = [s[0] for s in vs_sorted]

        # Union-Find on atomic grid cells (r, c) for missing interior borders -> exact rowspan/colspan
        parent = list(range(n_rows * n_cols))

        def _uf_find(a: int) -> int:
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        def _uf_union(a: int, b: int) -> None:
            ra, rb = _uf_find(a), _uf_find(b)
            if ra != rb:
                parent[max(ra, rb)] = min(ra, rb)

        for r in range(n_rows):
            y_r = ys[r]
            y_r1 = ys[r + 1]
            row_off = r * n_cols
            for c in range(n_cols):
                idx = row_off + c
                if c + 1 < n_cols and not _has_v_edge(vs_sorted, xs[c + 1], y_r, y_r1, v_xs=vs_xs):
                    _uf_union(idx, row_off + (c + 1))
                if r + 1 < n_rows and not _has_h_edge(hs_sorted, y_r1, xs[c], xs[c + 1], h_ys=hs_ys):
                    _uf_union(idx, row_off + n_cols + c)

        # Compute bounding box for each merged logical cell
        merged_bounds: dict[int, list[int]] = {}
        for r in range(n_rows):
            row_off = r * n_cols
            for c in range(n_cols):
                root = _uf_find(row_off + c)
                if root not in merged_bounds:
                    merged_bounds[root] = [r, c, r, c]
                else:
                    b = merged_bounds[root]
                    if r < b[0]:
                        b[0] = r
                    if c < b[1]:
                        b[1] = c
                    if r > b[2]:
                        b[2] = r
                    if c > b[3]:
                        b[3] = c

        inside_spans = [
            sp
            for sp in all_spans
            if tbl_bbox[0] - 2.0 <= (sp["bbox"][0] + sp["bbox"][2]) * 0.5 <= tbl_bbox[2] + 2.0
            and tbl_bbox[1] - 2.0 <= (sp["bbox"][1] + sp["bbox"][3]) * 0.5 <= tbl_bbox[3] + 2.0
        ]
        if not inside_spans:
            continue

        # Assign spans into their merged logical cells using O(log R + log C) bisect
        cell_spans: dict[int, list[dict[str, Any]]] = {}
        captured_count = 0
        for sp in inside_spans:
            cx = (float(sp["bbox"][0]) + float(sp["bbox"][2])) * 0.5
            cy = (float(sp["bbox"][1]) + float(sp["bbox"][3])) * 0.5
            r_hit = _find_band_index(ys, cy, n_rows)
            c_hit = _find_band_index(xs, cx, n_cols)
            if r_hit >= 0 and c_hit >= 0:
                root = _uf_find(r_hit * n_cols + c_hit)
                cell_spans.setdefault(root, []).append(sp)
                captured_count += 1

        cell_texts: dict[int, str] = {}
        cell_formula_map: dict[int, dict[str, Any] | None] = {}
        for root, sps in cell_spans.items():
            sps_sorted = _sort_cell_spans_visual_order(sps)
            cell_texts[root] = "".join(str(s.get("text") or "").strip() for s in sps_sorted)
            r0, c0, r1, c1 = merged_bounds[root]
            cx0, cy0, cx1, cy1 = xs[c0], ys[r0], xs[c1 + 1], ys[r1 + 1]
            # Collect any interior horizontal rules strictly inside this cell (for fraction bars)
            inner_h = [
                (hy, hx0, hx1)
                for hy, hx0, hx1 in hs_sorted
                if cy0 + 3.0 < hy < cy1 - 3.0 and hx0 >= cx0 - 2.0 and hx1 <= cx1 + 2.0
            ]
            f_ir = parse_cell_formula_ir(sps_sorted, horizontal_rules=inner_h or None)
            cell_formula_map[root] = f_ir if f_ir.get("hasFormula") else None

        # Build canonical dense grid propagating arbitrary-column rowspan/colspan cleanly
        raw_rows: list[list[str | None]] = []
        cell_boxes: list[list[list[float] | None]] = []
        raw_formulas: list[list[dict[str, Any] | None]] = []
        raw_spans_meta: list[list[dict[str, int]]] = []
        has_merged = any((b[2] > b[0] or b[3] > b[1]) for b in merged_bounds.values())
        for r in range(n_rows):
            row_vals: list[str | None] = []
            row_boxes: list[list[float] | None] = []
            row_fms: list[dict[str, Any] | None] = []
            row_meta: list[dict[str, int]] = []
            row_off = r * n_cols
            for c in range(n_cols):
                root = _uf_find(row_off + c)
                r0, c0, r1, c1 = merged_bounds[root]
                txt = cell_texts.get(root, "")
                f_ir = cell_formula_map.get(root)
                # Propagate vertical rowspan text into all spanned body rows (every column, not only col 0!)
                if r == r0 and c == c0:
                    row_vals.append(txt)
                    row_fms.append(f_ir)
                elif r > r0 and c == c0:
                    row_vals.append(txt)
                    row_fms.append(f_ir)
                elif c > c0:
                    # Horizontal colspan: preserve None on first rows so multi-row header folding works,
                    # and empty string on body rows to avoid duplicating amounts horizontally.
                    row_vals.append(None if r <= 2 else "")
                    row_fms.append(None)
                else:
                    row_vals.append("")
                    row_fms.append(None)
                row_boxes.append([xs[c0], ys[r0], xs[c1 + 1], ys[r1 + 1]])
                row_meta.append({"rowspan": r1 - r0 + 1, "colspan": c1 - c0 + 1})
            raw_rows.append(row_vals)
            cell_boxes.append(row_boxes)
            raw_formulas.append(row_fms)
            raw_spans_meta.append(row_meta)

        item = _as_table(
            raw_rows,
            tbl_bbox,
            cell_boxes,
            "vector-topology",
            cell_formulas=raw_formulas,
            cell_spans_meta=raw_spans_meta,
        )
        if item:
            item["hasMergedCells"] = bool(item.get("hasMergedCells") or has_merged)
            # Fail-Closed text conservation check: if any text inside bbox was missed, mark boundaryUncertain
            if captured_count < len(inside_spans):
                item["boundaryUncertain"] = True
            tables_out.append(item)

    # 2. Zebra-striped borderless tables (stacked horizontal fill bands)
    if len(fill_bands) >= 3:
        zb_tables = _extract_zebra_band_tables(fill_bands, all_spans, tables_out)
        tables_out.extend(zb_tables)

    return tables_out


def _extract_zebra_band_tables(
    fill_bands: list[dict[str, Any]],
    all_spans: list[dict[str, Any]],
    existing_tables: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Reconstruct borderless zebra-striped tables from alternating shaded horizontal bands."""
    from app.services.pdf_compare.tables import _as_table, _same_table_region

    bands = sorted(fill_bands, key=lambda b: float(b["bbox"][1]))
    # Group bands with consistent x0/x1 width
    runs: list[list[dict[str, Any]]] = []
    for b in bands:
        bb = b["bbox"]
        placed = False
        for run in runs:
            rbb = run[-1]["bbox"]
            if (
                abs(bb[0] - rbb[0]) <= 8.0
                and abs(bb[2] - rbb[2]) <= 8.0
                and -2.0 <= (bb[1] - rbb[3]) <= 48.0
            ):
                run.append(b)
                placed = True
                break
        if not placed:
            runs.append([b])

    out: list[dict[str, Any]] = []
    for run in runs:
        if len(run) < 3:
            continue
        x0 = min(b["bbox"][0] for b in run)
        x1 = max(b["bbox"][2] for b in run)
        y0 = min(b["bbox"][1] for b in run)
        y1 = max(b["bbox"][3] for b in run)
        tbl_bbox = [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)]
        if any(_same_table_region(tbl_bbox, t["bbox"]) for t in existing_tables):
            continue

        # Collect spans inside [x0, x1] x [y0 - 30, y1] (including an unshaded header row right above band 0)
        cand_spans = [
            sp
            for sp in all_spans
            if x0 - 4.0 <= (sp["bbox"][0] + sp["bbox"][2]) * 0.5 <= x1 + 4.0
            and y0 - 30.0 <= (sp["bbox"][1] + sp["bbox"][3]) * 0.5 <= y1 + 4.0
        ]
        if len(cand_spans) < 6:
            continue

        # Cluster spans into visual rows (4.5pt baseline tolerance)
        visual_rows: list[list[dict[str, Any]]] = []
        for sp in sorted(cand_spans, key=lambda s: (float(s["bbox"][1]), float(s["bbox"][0]))):
            sy = float(sp["bbox"][1])
            if visual_rows and abs(float(visual_rows[-1][0]["bbox"][1]) - sy) <= 4.5:
                visual_rows[-1].append(sp)
            else:
                visual_rows.append([sp])

        if len(visual_rows) < 3:
            continue

        # Discover column X centers via gap-separated span projection (works for left/right/center aligned cols!)
        col_anchors: list[tuple[float, float]] = []
        for row in visual_rows:
            row.sort(key=lambda s: float(s["bbox"][0]))
            for sp in row:
                sx0, sx1 = float(sp["bbox"][0]), float(sp["bbox"][2])
                hit = next((i for i, (ax0, ax1) in enumerate(col_anchors) if min(sx1, ax1) - max(sx0, ax0) >= -4.0), -1)
                if hit >= 0:
                    ax0, ax1 = col_anchors[hit]
                    col_anchors[hit] = (min(ax0, sx0), max(ax1, sx1))
                else:
                    col_anchors.append((sx0, sx1))
        col_anchors.sort(key=lambda a: a[0])
        if len(col_anchors) < 2 or len(col_anchors) > 16:
            continue

        raw_rows: list[list[str]] = []
        cell_boxes: list[list[list[float] | None]] = []
        for row in visual_rows:
            rvals = ["" for _ in col_anchors]
            rboxes: list[list[float] | None] = [None for _ in col_anchors]
            for sp in row:
                cx = (float(sp["bbox"][0]) + float(sp["bbox"][2])) * 0.5
                c_idx = min(range(len(col_anchors)), key=lambda i: abs(cx - (col_anchors[i][0] + col_anchors[i][1]) * 0.5))
                txt = str(sp.get("text") or "").strip()
                rvals[c_idx] = (rvals[c_idx] + " " + txt).strip() if rvals[c_idx] else txt
                sb = list(sp["bbox"])
                if rboxes[c_idx] is None:
                    rboxes[c_idx] = sb
                else:
                    prev = rboxes[c_idx]
                    assert prev is not None
                    rboxes[c_idx] = [min(prev[0], sb[0]), min(prev[1], sb[1]), max(prev[2], sb[2]), max(prev[3], sb[3])]
            if any(normalize_text(v) for v in rvals):
                raw_rows.append(rvals)
                cell_boxes.append(rboxes)

        if len(raw_rows) >= 3:
            # Strict tabular structure validation: reject grey-shaded prose paragraphs where most rows
            # only occupy 1 column or span full-width narrative sentences with an accidental inline gap.
            multi_col_rows = sum(1 for r in raw_rows if sum(1 for v in r if normalize_text(v)) >= 2)
            if multi_col_rows < max(2, int(0.60 * len(raw_rows))):
                continue

            # AUD-P1-05 / AUD-P2-02: Preserve genuine 2-column key-description zebra tables whose
            # left and right columns are strictly X-aligned across >= 3 rows with a clean gutter!
            strict_two_col_aligned = False
            if len(col_anchors) == 2 and len(cell_boxes) >= 3:
                c0_x0 = [float(rb[0][0]) for rb in cell_boxes if rb[0] is not None]
                c0_x1 = [float(rb[0][2]) for rb in cell_boxes if rb[0] is not None]
                c1_x0 = [float(rb[1][0]) for rb in cell_boxes if rb[1] is not None]
                if (
                    len(c0_x0) >= 3
                    and len(c1_x0) >= 3
                    and (max(c0_x0) - min(c0_x0)) <= 12.0
                    and (max(c1_x0) - min(c1_x0)) <= 12.0
                    and (min(c1_x0) - max(c0_x1)) >= 8.0
                ):
                    strict_two_col_aligned = True

            if not strict_two_col_aligned:
                band_w = max(1.0, x1 - x0)
                prose_like_rows = 0
                for row_sps, rvals in zip(visual_rows, raw_rows):
                    joined = "".join(normalize_text(v) for v in rvals)
                    non_empty_cols = sum(1 for v in rvals if normalize_text(v))
                    if non_empty_cols == 1 and len(joined) >= 18:
                        prose_like_rows += 1
                    elif len(joined) >= 24 and any(joined.endswith(ch) for ch in ("。", "；", "：", ";", ":")) and non_empty_cols <= 2:
                        max_col_span = max((float(sp["bbox"][2]) - float(sp["bbox"][0])) for sp in row_sps)
                        if max_col_span >= 0.65 * band_w:
                            prose_like_rows += 1
                if prose_like_rows >= max(2, int(0.50 * len(raw_rows))):
                    continue
            item = _as_table(raw_rows, tbl_bbox, cell_boxes, "vector-zebra")
            if item:
                out.append(item)
    return out


_NUMERIC_CELL_RE = re.compile(r"^-?\d{1,3}(?:,\d{3})*(?:\.\d+)?%?$")


def _extract_borderless_aligned_tables(
    all_spans: list[dict[str, Any]],
    existing_tables: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Conservative unshaded borderless column-aligned numeric table discovery (AUD-P2-02).

    Only promotes a block of spans when ALL strict structural invariants hold:
    - Outside all existing bordered/zebra tables.
    - >= 4 consecutive visual rows with consistent vertical spacing (<= 26pt).
    - >= 3 cleanly separated, X-aligned columns (gutter >= 10pt between adjacent column bounds).
    - >= 75% of rows populate >= 3 columns.
    - At least 1 column is predominantly numeric/percentage/year (>= 60% of body rows),
      ensuring ordinary multi-column prose is NEVER misclassified as a table.
    """
    from app.services.pdf_compare.tables import _as_table, _same_table_region

    if len(all_spans) < 12:
        return []

    def _inside_existing(sp: dict[str, Any]) -> bool:
        bb = sp["bbox"]
        cx = (float(bb[0]) + float(bb[2])) * 0.5
        cy = (float(bb[1]) + float(bb[3])) * 0.5
        for tbl in existing_tables:
            tb = tbl.get("bbox")
            if tb and len(tb) >= 4 and (tb[0] - 3.0 <= cx <= tb[2] + 3.0 and tb[1] - 3.0 <= cy <= tb[3] + 3.0):
                return True
        return False

    free_spans = [sp for sp in all_spans if not _inside_existing(sp)]
    if len(free_spans) < 12:
        return []

    # Group free spans into visual rows
    v_rows: list[list[dict[str, Any]]] = []
    for sp in sorted(free_spans, key=lambda s: (float(s["bbox"][1]), float(s["bbox"][0]))):
        sy = float(sp["bbox"][1])
        if v_rows and abs(float(v_rows[-1][0]["bbox"][1]) - sy) <= 4.5:
            v_rows[-1].append(sp)
        else:
            v_rows.append([sp])

    # Split into vertically contiguous candidate runs of multi-fragment rows (>= 3 spans separated by >= 10pt gaps)
    runs: list[list[list[dict[str, Any]]]] = []
    cur_run: list[list[dict[str, Any]]] = []
    for row in v_rows:
        row.sort(key=lambda s: float(s["bbox"][0]))
        # Count gap-separated cells on this row
        cells_on_row = 1
        for k in range(len(row) - 1):
            if float(row[k + 1]["bbox"][0]) - float(row[k]["bbox"][2]) >= 10.0:
                cells_on_row += 1
        if cells_on_row < 3:
            if len(cur_run) >= 4:
                runs.append(cur_run)
            cur_run = []
            continue
        if cur_run:
            prev_y1 = max(float(s["bbox"][3]) for s in cur_run[-1])
            cur_y0 = min(float(s["bbox"][1]) for s in row)
            if cur_y0 - prev_y1 > 26.0:
                if len(cur_run) >= 4:
                    runs.append(cur_run)
                cur_run = [row]
                continue
        cur_run.append(row)
    if len(cur_run) >= 4:
        runs.append(cur_run)

    out: list[dict[str, Any]] = []
    for run in runs:
        # Discover strictly separated X-column intervals
        col_anchors: list[tuple[float, float]] = []
        for row in run:
            for sp in row:
                sx0, sx1 = float(sp["bbox"][0]), float(sp["bbox"][2])
                hit = next(
                    (i for i, (ax0, ax1) in enumerate(col_anchors) if min(sx1, ax1) - max(sx0, ax0) >= -6.0),
                    -1,
                )
                if hit >= 0:
                    ax0, ax1 = col_anchors[hit]
                    col_anchors[hit] = (min(ax0, sx0), max(ax1, sx1))
                else:
                    col_anchors.append((sx0, sx1))
        col_anchors.sort(key=lambda a: a[0])
        if len(col_anchors) < 3 or len(col_anchors) > 14:
            continue
        # Require clean >= 8pt whitespace gutter between every adjacent column anchor
        if any(col_anchors[c + 1][0] - col_anchors[c][1] < 8.0 for c in range(len(col_anchors) - 1)):
            continue

        raw_rows: list[list[str]] = []
        cell_boxes: list[list[list[float] | None]] = []
        for row in run:
            rvals = ["" for _ in col_anchors]
            rboxes: list[list[float] | None] = [None for _ in col_anchors]
            for sp in row:
                cx = (float(sp["bbox"][0]) + float(sp["bbox"][2])) * 0.5
                c_idx = min(
                    range(len(col_anchors)),
                    key=lambda i: abs(cx - (col_anchors[i][0] + col_anchors[i][1]) * 0.5),
                )
                txt = str(sp.get("text") or "").strip()
                rvals[c_idx] = (rvals[c_idx] + " " + txt).strip() if rvals[c_idx] else txt
                sb = list(sp["bbox"])
                if rboxes[c_idx] is None:
                    rboxes[c_idx] = sb
                else:
                    prev = rboxes[c_idx]
                    assert prev is not None
                    rboxes[c_idx] = [min(prev[0], sb[0]), min(prev[1], sb[1]), max(prev[2], sb[2]), max(prev[3], sb[3])]
            if any(normalize_text(v) for v in rvals):
                raw_rows.append(rvals)
                cell_boxes.append(rboxes)

        if len(raw_rows) < 4:
            continue
        dense_rows = sum(1 for r in raw_rows if sum(1 for v in r if normalize_text(v)) >= 3)
        if dense_rows / float(len(raw_rows)) < 0.75:
            continue
        # Require at least one predominantly numeric/percent/year data column (excluding row 0 header)
        body_part = raw_rows[1:]
        has_numeric_col = False
        for c in range(len(col_anchors)):
            num_hits = sum(
                1
                for r in body_part
                if _NUMERIC_CELL_RE.fullmatch(normalize_text(r[c]))
            )
            if num_hits >= max(2, int(0.60 * len(body_part))):
                has_numeric_col = True
                break
        if not has_numeric_col:
            continue

        x0 = min(float(sp["bbox"][0]) for row in run for sp in row)
        y0 = min(float(sp["bbox"][1]) for row in run for sp in row)
        x1 = max(float(sp["bbox"][2]) for row in run for sp in row)
        y1 = max(float(sp["bbox"][3]) for row in run for sp in row)
        tbl_bbox = [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)]
        if any(_same_table_region(tbl_bbox, t["bbox"]) for t in existing_tables + out):
            continue
        item = _as_table(raw_rows, tbl_bbox, cell_boxes, "borderless-aligned")
        if item:
            item["extractionConfidence"] = 0.85
            out.append(item)
    return out

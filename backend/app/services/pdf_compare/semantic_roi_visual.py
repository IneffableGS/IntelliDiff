"""Engine v3.1 Phase 2 — Semantic ROI Visual Comparison (L4 Native Detection).

Performs targeted local-region (144–150 DPI) pixel comparison on semantically matched ROIs
(stamps, embedded images, tables, callout shadings, and occlusion suspects) across pages where
full-page rasterization cannot align (cross-orientation, cross-paper-size, or reflow groups).

Contract invariants:
- Uses DocumentSession.render_clip() (serialized under _PDFIUM_LOCK when pypdfium2 is active).
- Strict per-document ROI count and megapixel budget; budget/aspect skips are recorded honestly.
- NEVER upgrades full-page visual coverage to `verified`; only contributes `roi_verified` units
  to the Coverage & Evidence Contract ledger.
"""

from __future__ import annotations

import difflib
import re
import time
from typing import Any

import cv2
import numpy as np

from app.services.pdf_compare.normalize import normalize_text
from app.services.pdf_compare.text_diff import _make

_ROI_DPI = 144
_MAX_ROI_SIDE_PX = 640
_MIN_ROI_SIDE_PT = 12.0


def _page_size(page: dict[str, Any]) -> tuple[float, float]:
    return (float(page.get("width") or 0.0), float(page.get("height") or 0.0))


def _is_stamp_red(color: str) -> bool:
    parts = [p for p in str(color or "").split(",") if p]
    if len(parts) < 3:
        return False
    try:
        r, g, b = float(parts[0]), float(parts[1]), float(parts[2])
    except ValueError:
        return False
    return (r - max(g, b)) >= 0.25


def _cluster_red_stamps(page: dict[str, Any]) -> list[dict[str, Any]]:
    """Group concentric/overlapping red stamp drawings on a page into outer stamp ROIs."""
    raw = []
    for item in page.get("drawings") or []:
        if not (_is_stamp_red(str(item.get("stroke") or "")) or _is_stamp_red(str(item.get("fill") or ""))):
            continue
        bb = item.get("bbox")
        if not bb or len(bb) < 4:
            continue
        w = float(bb[2]) - float(bb[0])
        h = float(bb[3]) - float(bb[1])
        if w >= 24.0 and h >= 24.0 and abs(w - h) <= max(w, h) * 0.4:
            raw.append([float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3])])
    if not raw:
        return []
    # Merge concentric / heavily overlapping stamp circles into a single ROI box
    clusters: list[list[float]] = []
    for box in raw:
        cx = (box[0] + box[2]) * 0.5
        cy = (box[1] + box[3]) * 0.5
        merged = False
        for idx, cb in enumerate(clusters):
            ccx = (cb[0] + cb[2]) * 0.5
            ccy = (cb[1] + cb[3]) * 0.5
            rad = max(cb[2] - cb[0], cb[3] - cb[1], box[2] - box[0], box[3] - box[1]) * 0.55
            if abs(cx - ccx) <= rad and abs(cy - ccy) <= rad:
                clusters[idx] = [
                    min(cb[0], box[0]),
                    min(cb[1], box[1]),
                    max(cb[2], box[2]),
                    max(cb[3], box[3]),
                ]
                merged = True
                break
        if not merged:
            clusters.append(list(box))
    return [{"page": page, "bbox": cb, "kind": "stamp"} for cb in clusters]


def _table_text_sig(table: dict[str, Any]) -> str:
    rows = table.get("rows") or []
    parts: list[str] = []
    for r in rows[:4]:
        if isinstance(r, list):
            for c in r[:6]:
                if isinstance(c, dict):
                    parts.append(str(c.get("text") or ""))
                else:
                    parts.append(str(c or ""))
    return re.sub(r"\s+", "", normalize_text("".join(parts)))[:160]


def _pad_bbox(bbox: list[float], page: dict[str, Any], pad: float = 3.0) -> list[float]:
    pw, ph = _page_size(page)
    x0 = max(0.0, float(bbox[0]) - pad)
    y0 = max(0.0, float(bbox[1]) - pad)
    x1 = min(pw if pw > 0 else float(bbox[2]) + pad, float(bbox[2]) + pad)
    y1 = min(ph if ph > 0 else float(bbox[3]) + pad, float(bbox[3]) + pad)
    return [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)]


def _roi_ssim(gray_a: np.ndarray, gray_b: np.ndarray) -> float:
    a = gray_a.astype(np.float64)
    b = gray_b.astype(np.float64)
    c1 = (0.01 * 255.0) ** 2
    c2 = (0.03 * 255.0) ** 2
    mu_a = cv2.GaussianBlur(a, (5, 5), 1.0)
    mu_b = cv2.GaussianBlur(b, (5, 5), 1.0)
    sig_a = cv2.GaussianBlur(a * a, (5, 5), 1.0) - mu_a * mu_a
    sig_b = cv2.GaussianBlur(b * b, (5, 5), 1.0) - mu_b * mu_b
    sig_ab = cv2.GaussianBlur(a * b, (5, 5), 1.0) - mu_a * mu_b
    num = (2.0 * mu_a * mu_b + c1) * (2.0 * sig_ab + c2)
    den = (mu_a * mu_a + mu_b * mu_b + c1) * (sig_a + sig_b + c2)
    return float(np.mean(num / (den + 1e-12)))


def _roi_lab_delta_e_p95(rgb_a: np.ndarray, rgb_b: np.ndarray) -> float:
    lab_a = cv2.cvtColor(rgb_a, cv2.COLOR_RGB2LAB).astype(np.float32)
    lab_b = cv2.cvtColor(rgb_b, cv2.COLOR_RGB2LAB).astype(np.float32)
    # OpenCV 8-bit Lab scaling: L in [0,255] -> *100/255, a/b shifted by 128
    dl = (lab_a[:, :, 0] - lab_b[:, :, 0]) * (100.0 / 255.0)
    da = lab_a[:, :, 1] - lab_b[:, :, 1]
    db = lab_a[:, :, 2] - lab_b[:, :, 2]
    de = np.sqrt(dl * dl + da * da + db * db)
    return float(np.percentile(de, 95))


def _roi_edge_chamfer(gray_a: np.ndarray, gray_b: np.ndarray) -> float:
    edge_a = cv2.Canny(gray_a, 60, 150)
    edge_b = cv2.Canny(gray_b, 60, 150)
    cnt_a = int(np.count_nonzero(edge_a))
    cnt_b = int(np.count_nonzero(edge_b))
    if cnt_a == 0 and cnt_b == 0:
        return 0.0
    if cnt_a == 0 or cnt_b == 0:
        return 10.0
    dt_b = cv2.distanceTransform(255 - edge_b, cv2.DIST_L2, 3)
    dt_a = cv2.distanceTransform(255 - edge_a, cv2.DIST_L2, 3)
    d_ab = float(np.mean(dt_b[edge_a > 0]))
    d_ba = float(np.mean(dt_a[edge_b > 0]))
    return 0.5 * (d_ab + d_ba)


def compare_roi_rgb_pair(
    left_rgb: np.ndarray,
    right_rgb: np.ndarray,
    *,
    roi_kind: str = "generic",
) -> dict[str, Any]:
    """Compare two rendered local ROI RGB images with bounded-shift alignment and multi-metric scoring."""
    if left_rgb.size == 0 or right_rgb.size == 0:
        return {"ok": False, "reason": "empty_roi_render"}
    lh, lw = left_rgb.shape[:2]
    rh, rw = right_rgb.shape[:2]
    if min(lh, lw, rh, rw) < 10:
        return {"ok": False, "reason": "roi_too_small"}

    # Target normalized comparison size (capped to _MAX_ROI_SIDE_PX)
    th = max(16, min(_MAX_ROI_SIDE_PX, int(round((lh + rh) * 0.5))))
    tw = max(16, min(_MAX_ROI_SIDE_PX, int(round((lw + rw) * 0.5))))
    a_img = cv2.resize(left_rgb, (tw, th), interpolation=cv2.INTER_AREA) if (lh != th or lw != tw) else left_rgb
    b_img = cv2.resize(right_rgb, (tw, th), interpolation=cv2.INTER_AREA) if (rh != th or rw != tw) else right_rgb

    a_gray = cv2.cvtColor(a_img, cv2.COLOR_RGB2GRAY)
    b_gray = cv2.cvtColor(b_img, cv2.COLOR_RGB2GRAY)

    # Bounded ±3px shift alignment to absorb sub-pixel font/vector rasterization jitter
    pad = 3
    if th > 2 * pad + 12 and tw > 2 * pad + 12:
        a_inner = a_gray[pad : th - pad, pad : tw - pad]
        if float(np.std(a_inner)) > 1.5 and float(np.std(b_gray)) > 1.5:
            res = cv2.matchTemplate(b_gray, a_inner, cv2.TM_CCOEFF_NORMED)
            _, ncc_val, _, max_loc = cv2.minMaxLoc(res)
            rx, ry = int(max_loc[0]), int(max_loc[1])
            ih, iw = a_inner.shape[:2]
            a_crop = a_img[pad : pad + ih, pad : pad + iw]
            b_crop = b_img[ry : ry + ih, rx : rx + iw]
            ag_crop = a_inner
            bg_crop = b_gray[ry : ry + ih, rx : rx + iw]
            ncc = float(ncc_val)
        else:
            a_crop, b_crop, ag_crop, bg_crop = a_img, b_img, a_gray, b_gray
            ncc = 1.0 if float(np.mean(cv2.absdiff(a_gray, b_gray))) < 2.0 else 0.0
    else:
        a_crop, b_crop, ag_crop, bg_crop = a_img, b_img, a_gray, b_gray
        ncc = 1.0 if float(np.mean(cv2.absdiff(a_gray, b_gray))) < 2.0 else 0.0

    ssim = _roi_ssim(ag_crop, bg_crop)
    delta_e_p95 = _roi_lab_delta_e_p95(a_crop, b_crop)
    edge_chamfer = _roi_edge_chamfer(ag_crop, bg_crop)

    abs_diff = cv2.absdiff(a_crop, b_crop)
    gray_diff = cv2.cvtColor(abs_diff, cv2.COLOR_RGB2GRAY)
    strong_ratio = float(np.count_nonzero(gray_diff >= 28)) / float(max(1, gray_diff.size))
    local_peak = float(np.max(cv2.GaussianBlur(gray_diff.astype(np.float32), (5, 5), 1.0)))

    # Kind-aware calibrated thresholds:
    # - Stamps & images are geometry/pixel-rigid -> stricter visual mismatch thresholds.
    # - Reflowed tables/callouts may change line wrapping or column width slightly across A4 landscape<->portrait ->
    #   require stronger structural/color/edge divergence to avoid false positives on harmless reflow.
    if roi_kind == "stamp":
        is_different = bool(
            ncc < 0.88
            or ssim < 0.88
            or (edge_chamfer > 2.2 and strong_ratio > 0.01)
            or (delta_e_p95 > 18.0 and strong_ratio > 0.015)
        )
    elif roi_kind == "image":
        is_different = bool(
            ncc < 0.90
            or ssim < 0.90
            or (local_peak >= 24.0 and strong_ratio > 0.008)
            or (delta_e_p95 > 16.0 and strong_ratio > 0.01)
        )
    else:
        # Tables / callouts / formulas across orientation/reflow: detect clear visual/graphical corruption
        is_different = bool(
            (ssim < 0.72 and ncc < 0.76 and edge_chamfer > 3.2 and strong_ratio > 0.05)
            or (delta_e_p95 > 26.0 and strong_ratio > 0.08)
        )

    return {
        "ok": True,
        "different": is_different,
        "ssim": round(ssim, 4),
        "ncc": round(ncc, 4),
        "labDeltaEP95": round(delta_e_p95, 2),
        "edgeChamfer": round(edge_chamfer, 3),
        "strongResidualRatio": round(strong_ratio, 5),
        "localPeakDelta": round(local_peak, 2),
        "widthPx": tw,
        "heightPx": th,
    }


def _build_roi_candidates_for_pair(
    old_group: list[dict[str, Any]],
    new_group: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], int, list[dict[str, Any]]]:
    """Deterministically build prioritized semantic ROI pairs and return aspect-mismatch skip receipts."""
    candidates: list[dict[str, Any]] = []
    aspect_skips = 0
    aspect_skip_receipts: list[dict[str, Any]] = []

    def _aspect_compatible(b1: list[float], b2: list[float], max_ratio: float) -> bool:
        w1, h1 = max(1.0, b1[2] - b1[0]), max(1.0, b1[3] - b1[1])
        w2, h2 = max(1.0, b2[2] - b2[0]), max(1.0, b2[3] - b2[1])
        ar1 = w1 / h1
        ar2 = w2 / h2
        return max(ar1 / ar2, ar2 / ar1) <= max_ratio

    # Priority 1: Red stamps (matched by approximate size across group)
    old_stamps = [st for pg in old_group for st in _cluster_red_stamps(pg)]
    new_stamps = [st for pg in new_group for st in _cluster_red_stamps(pg)]
    used_ns: set[int] = set()
    for ost in old_stamps:
        ob = ost["bbox"]
        ow, oh = ob[2] - ob[0], ob[3] - ob[1]
        best_j = None
        best_err = 1e9
        for j, nst in enumerate(new_stamps):
            if j in used_ns:
                continue
            nb = nst["bbox"]
            nw, nh = nb[2] - nb[0], nb[3] - nb[1]
            err = abs(ow - nw) / max(ow, nw, 1.0) + abs(oh - nh) / max(oh, nh, 1.0)
            if err <= 0.5 and err < best_err:
                best_err = err
                best_j = j
        if best_j is not None:
            used_ns.add(best_j)
            candidates.append(
                {
                    "priority": 1,
                    "kind": "stamp",
                    "label": "红色印章局部视觉",
                    "risk": "high",
                    "oldPage": ost["page"],
                    "newPage": new_stamps[best_j]["page"],
                    "oldBBox": _pad_bbox(ob, ost["page"], 4.0),
                    "newBBox": _pad_bbox(new_stamps[best_j]["bbox"], new_stamps[best_j]["page"], 4.0),
                }
            )

    # Priority 2: Embedded non-mask images with different raw bytes (or non-exact hash) matched by size/aspect
    old_imgs = [
        (pg, im)
        for pg in old_group
        for im in (pg.get("images") or [])
        if not im.get("maskOnly") and im.get("bbox")
    ]
    new_imgs = [
        (pg, im)
        for pg in new_group
        for im in (pg.get("images") or [])
        if not im.get("maskOnly") and im.get("bbox")
    ]
    used_ni: set[int] = set()
    for opg, oim in old_imgs:
        ob = oim["bbox"]
        if (ob[2] - ob[0]) < _MIN_ROI_SIDE_PT or (ob[3] - ob[1]) < _MIN_ROI_SIDE_PT:
            continue
        o_sha = str(oim.get("sha256") or "")
        # Exact sha256 match doesn't need extra ROI render unless rendered over drawings
        exact_j = next(
            (j for j, (_npg, nim) in enumerate(new_imgs) if j not in used_ni and o_sha and o_sha == str(nim.get("sha256") or "")),
            None,
        )
        if exact_j is not None:
            used_ni.add(exact_j)
            continue
        for j, (npg, nim) in enumerate(new_imgs):
            if j in used_ni:
                continue
            nb = nim["bbox"]
            if not _aspect_compatible(ob, nb, 1.5):
                continue
            used_ni.add(j)
            candidates.append(
                {
                    "priority": 2,
                    "kind": "image",
                    "label": "嵌入图片局部视觉",
                    "risk": "high",
                    "oldPage": opg,
                    "newPage": npg,
                    "oldBBox": _pad_bbox(ob, opg, 2.0),
                    "newBBox": _pad_bbox(nb, npg, 2.0),
                }
            )
            break

    # Priority 3: Matched tables across reflow / cross-orientation pages
    old_tables = [(pg, tbl) for pg in old_group for tbl in (pg.get("tables") or []) if tbl.get("bbox")]
    new_tables = [(pg, tbl) for pg in new_group for tbl in (pg.get("tables") or []) if tbl.get("bbox")]
    used_nt: set[int] = set()
    for opg, otbl in old_tables:
        ob = otbl["bbox"]
        if (ob[2] - ob[0]) < 40.0 or (ob[3] - ob[1]) < 24.0:
            continue
        osig = _table_text_sig(otbl)
        best_j = None
        best_sim = 0.0
        for j, (_npg, ntbl) in enumerate(new_tables):
            if j in used_nt:
                continue
            nsig = _table_text_sig(ntbl)
            if not osig or not nsig:
                continue
            sim = difflib.SequenceMatcher(None, osig, nsig, autojunk=False).ratio()
            if sim >= 0.65 and sim > best_sim:
                best_sim = sim
                best_j = j
        if best_j is None:
            continue
        npg, ntbl = new_tables[best_j]
        nb = ntbl["bbox"]
        used_nt.add(best_j)
        o_rows = len(otbl.get("rows") or [])
        n_rows = len(ntbl.get("rows") or [])
        if (o_rows != n_rows) or not _aspect_compatible(ob, nb, 1.15):
            aspect_skips += 1
            aspect_skip_receipts.append(
                {
                    "side": "pair",
                    "oldPage": int(opg["pageNumber"]),
                    "newPage": int(npg["pageNumber"]),
                    "module": "visual",
                    "bbox": _pad_bbox(ob, opg, 2.0),
                    "reason": "semantic_roi_table_geometry_mismatch",
                    "blocking": False,
                }
            )
            continue
        candidates.append(
            {
                "priority": 3,
                "kind": "table",
                "label": "表格区域局部视觉",
                "risk": "medium",
                "oldPage": opg,
                "newPage": npg,
                "oldBBox": _pad_bbox(ob, opg, 3.0),
                "newBBox": _pad_bbox(nb, npg, 3.0),
            }
        )

    candidates.sort(key=lambda c: c["priority"])
    return candidates, aspect_skips, aspect_skip_receipts


def run_semantic_roi_visual_audit(
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
    *,
    old_session: Any,
    new_session: Any,
    visual_pages: list[dict[str, Any]] | None = None,
    max_rois_per_doc: int = 24,
    max_total_megapixels: float = 12.0,
    dpi: int = _ROI_DPI,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Run Semantic ROI Visual Comparison on pairs where full-page raster comparison did not verify.

    Returns (roi_diffs, roi_report).
    """
    t0 = time.monotonic()
    old_map = {int(p["pageNumber"]): p for p in old_pages}
    new_map = {int(p["pageNumber"]): p for p in new_pages}

    # Pairs that already completed full-page visual verification don't need redundant ROI renders
    full_verified_1to1: set[tuple[int, int]] = set()
    for vp in visual_pages or []:
        if str(vp.get("visualStatus") or "") == "verified" and vp.get("oldPage") and vp.get("newPage"):
            full_verified_1to1.add((int(vp["oldPage"]), int(vp["newPage"])))

    all_candidates: list[dict[str, Any]] = []
    skipped_aspect = 0
    eligible_pairs = 0
    uninspected_rois: list[dict[str, Any]] = []

    for pair in pairs:
        rel = str(pair.get("relation") or "")
        if rel in {"missing", "added", "unreadable"}:
            continue
        if rel == "one_to_one" and pair.get("oldPage") and pair.get("newPage"):
            op_no, np_no = int(pair["oldPage"]), int(pair["newPage"])
            if (op_no, np_no) in full_verified_1to1:
                continue
            if op_no not in old_map or np_no not in new_map:
                continue
            eligible_pairs += 1
            cands, askips, areceipts = _build_roi_candidates_for_pair([old_map[op_no]], [new_map[np_no]])
            all_candidates.extend(cands)
            skipped_aspect += askips
            uninspected_rois.extend(areceipts)
        elif rel in {"split_candidate", "merge_candidate", "nm_reflow_group"}:
            o_pnos = [int(p) for p in (pair.get("oldPages") or ([pair["oldPage"]] if pair.get("oldPage") is not None else []))]
            n_pnos = [int(p) for p in (pair.get("newPages") or ([pair["newPage"]] if pair.get("newPage") is not None else []))]
            o_grp = [old_map[p] for p in o_pnos if p in old_map]
            n_grp = [new_map[p] for p in n_pnos if p in new_map]
            if not o_grp or not n_grp:
                continue
            eligible_pairs += 1
            cands, askips, areceipts = _build_roi_candidates_for_pair(o_grp, n_grp)
            all_candidates.extend(cands)
            skipped_aspect += askips
            uninspected_rois.extend(areceipts)

    all_candidates.sort(key=lambda c: c["priority"])

    diffs: list[dict[str, Any]] = []
    executed_count = 0
    diff_count = 0
    skipped_budget = 0
    failed_count = 0
    total_pixels = 0
    roi_verified_pairs: set[tuple[int, int]] = set()

    for cand in all_candidates:
        if executed_count >= max_rois_per_doc or (total_pixels / 1_000_000.0) >= max_total_megapixels:
            skipped_budget += 1
            uninspected_rois.append(
                {
                    "side": "pair",
                    "oldPage": int(cand["oldPage"]["pageNumber"]),
                    "newPage": int(cand["newPage"]["pageNumber"]),
                    "module": "visual",
                    "bbox": cand["oldBBox"],
                    "reason": "semantic_roi_budget_cap_reached",
                    "blocking": False,
                }
            )
            continue

        opg = cand["oldPage"]
        npg = cand["newPage"]
        op_no = int(opg["pageNumber"])
        np_no = int(npg["pageNumber"])
        try:
            left_bgr, _ = old_session.render_clip(op_no, cand["oldBBox"], dpi=dpi)
            right_bgr, _ = new_session.render_clip(np_no, cand["newBBox"], dpi=dpi)
            left_rgb = cv2.cvtColor(left_bgr, cv2.COLOR_BGR2RGB) if left_bgr.size else left_bgr
            right_rgb = cv2.cvtColor(right_bgr, cv2.COLOR_BGR2RGB) if right_bgr.size else right_bgr
        except Exception:
            failed_count += 1
            uninspected_rois.append(
                {
                    "side": "pair",
                    "oldPage": op_no,
                    "newPage": np_no,
                    "module": "visual",
                    "bbox": cand["oldBBox"],
                    "reason": "semantic_roi_render_failed",
                    "blocking": False,
                }
            )
            continue

        total_pixels += int(left_rgb.shape[0] * left_rgb.shape[1] + right_rgb.shape[0] * right_rgb.shape[1])
        metrics = compare_roi_rgb_pair(left_rgb, right_rgb, roi_kind=cand["kind"])
        if not metrics.get("ok"):
            failed_count += 1
            continue

        executed_count += 1
        roi_verified_pairs.add((op_no, np_no))
        if metrics.get("different"):
            diff_count += 1
            diffs.append(
                _make(
                    "visual" if cand["kind"] not in {"stamp", "image"} else "graphic",
                    cand["risk"],
                    0.88,
                    True,
                    op_no,
                    np_no,
                    f"{cand['label']}（基准）",
                    f"{cand['label']}存在视觉差异（SSIM={metrics['ssim']}, NCC={metrics['ncc']}, ΔE95={metrics['labDeltaEP95']}）",
                    cand["oldBBox"],
                    cand["newBBox"],
                    _page_size(opg),
                    _page_size(npg),
                    "semantic-roi-visual",
                    {
                        "kind": "semantic_roi_visual_diff",
                        "roiKind": cand["kind"],
                        "ssim": metrics["ssim"],
                        "ncc": metrics["ncc"],
                        "labDeltaEP95": metrics["labDeltaEP95"],
                        "edgeChamfer": metrics["edgeChamfer"],
                        "strongResidualRatio": metrics["strongResidualRatio"],
                        "localPeakDelta": metrics["localPeakDelta"],
                        "dpi": dpi,
                    },
                )
            )

    report = {
        "eligiblePairs": eligible_pairs,
        "candidateCount": len(all_candidates),
        "executedCount": executed_count,
        "diffCount": diff_count,
        "skippedBudgetCount": skipped_budget,
        "skippedAspectMismatchCount": skipped_aspect,
        "failedCount": failed_count,
        "totalMegapixels": round(total_pixels / 1_000_000.0, 3),
        "elapsedMs": round((time.monotonic() - t0) * 1000.0, 2),
        "roiVerifiedPairs": sorted(list(roi_verified_pairs)),
        "uninspectedRegions": uninspected_rois,
    }
    return diffs, report

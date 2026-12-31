from __future__ import annotations

import difflib
import hashlib
import re
from typing import Any

import cv2
import numpy as np
import pymupdf

from app.services.pdf_compare.anchors import compute_page_anchor_bands, lookup_anchor_shift
from app.services.pdf_compare.normalize import normalize_text
from app.services.pdf_compare.session import norm_iou, raw_iou, transform_bbox
from app.services.pdf_compare.text_diff import _make


def _iou(left: list[float], right: list[float]) -> float:
    return raw_iou(left, right)


def _color_key(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return ",".join(f"{float(item):.3f}" for item in value[:4])
    return str(value)


def _dhash_hex(rgb_img: np.ndarray) -> str:
    gray = cv2.cvtColor(rgb_img, cv2.COLOR_RGB2GRAY)
    resized = cv2.resize(gray, (9, 8), interpolation=cv2.INTER_AREA)
    diff = resized[:, 1:] > resized[:, :-1]
    value = 0
    for bit in diff.flatten():
        value = (value << 1) | int(bool(bit))
    return f"{value:016x}"


def _thumb_ssim(left_thumb: np.ndarray, right_thumb: np.ndarray) -> float:
    left_g = cv2.cvtColor(left_thumb, cv2.COLOR_RGB2GRAY).astype(np.float64)
    right_g = cv2.cvtColor(right_thumb, cv2.COLOR_RGB2GRAY).astype(np.float64)
    c1 = (0.01 * 255) ** 2
    c2 = (0.03 * 255) ** 2
    mu_x = cv2.GaussianBlur(left_g, (5, 5), 1.0)
    mu_y = cv2.GaussianBlur(right_g, (5, 5), 1.0)
    sigma_x = cv2.GaussianBlur(left_g * left_g, (5, 5), 1.0) - mu_x * mu_x
    sigma_y = cv2.GaussianBlur(right_g * right_g, (5, 5), 1.0) - mu_y * mu_y
    sigma_xy = cv2.GaussianBlur(left_g * right_g, (5, 5), 1.0) - mu_x * mu_y
    num = (2 * mu_x * mu_y + c1) * (2 * sigma_xy + c2)
    den = (mu_x * mu_x + mu_y * mu_y + c1) * (sigma_x + sigma_y + c2)
    return float(np.mean(num / (den + 1e-12)))


_THUMB_SIZE = 128
# 超过 400 万像素的超大图禁止全分辨率解压为 RGB Pixmap，改用编码字节哈希 + 页面裁剪自适应呈像，消除 GB 级内存暴涨
_LARGE_IMAGE_PIXEL_LIMIT = 4_000_000
_LARGE_IMAGE_MAX_THUMB_PX = 256


def get_page_image_rects_fast(
    page: pymupdf.Page,
    doc: pymupdf.Document,
    raw_size_cache: dict[int, int] | None = None,
) -> tuple[list[tuple[Any, ...]], dict[int, list[pymupdf.Rect]]]:
    """用 O(1) 的 get_image_info(hashes=False, xrefs=False) 批量获取图像边界框，消除 page.get_image_rects 触发的重复流解码。"""
    try:
        images = page.get_images(full=True) or []
    except Exception:
        return [], {}
    if not images:
        return [], {}
    try:
        infos = page.get_image_info(hashes=False, xrefs=False) or []
    except Exception:
        infos = []

    sig_to_xrefs: dict[tuple[int, int, int], list[int]] = {}
    seen_xrefs: set[int] = set()
    for im in images:
        xref = int(im[0])
        if xref in seen_xrefs:
            continue
        seen_xrefs.add(xref)
        sig = (int(im[2] or 0), int(im[3] or 0), int(im[4] or 0))
        sig_to_xrefs.setdefault(sig, []).append(xref)

    rects_by_xref: dict[int, list[pymupdf.Rect]] = {xr: [] for xr in seen_xrefs}
    ambiguous_xrefs: set[int] = set()

    def _raw_len(xr: int) -> int:
        if raw_size_cache is not None and xr in raw_size_cache:
            return raw_size_cache[xr]
        try:
            sz = len(doc.xref_stream_raw(xr))
        except Exception:
            sz = -1
        if raw_size_cache is not None:
            raw_size_cache[xr] = sz
        return sz

    for info in infos:
        bbox = info.get("bbox")
        if not bbox or len(bbox) < 4:
            continue
        sig = (int(info.get("width") or 0), int(info.get("height") or 0), int(info.get("bpc") or 0))
        candidates = sig_to_xrefs.get(sig)
        if not candidates:
            continue
        if len(candidates) == 1:
            rects_by_xref[candidates[0]].append(pymupdf.Rect(bbox))
            continue
        # 同页存在多个同尺寸/同位深 xref 时，优先用原始流长度消歧
        info_size = int(info.get("size") or 0)
        size_matches = [xr for xr in candidates if info_size > 0 and _raw_len(xr) == info_size]
        if len(size_matches) == 1:
            rects_by_xref[size_matches[0]].append(pymupdf.Rect(bbox))
        else:
            ambiguous_xrefs.update(candidates)

    fallback_xrefs = ambiguous_xrefs | {xr for xr in seen_xrefs if not rects_by_xref.get(xr)}
    for xr in fallback_xrefs:
        try:
            rects_by_xref[xr] = list(page.get_image_rects(xr) or [])
        except Exception:
            rects_by_xref[xr] = []

    return list(images), rects_by_xref


def _evaluate_thumb_pair(l_arr: np.ndarray, r_arr: np.ndarray, *, max_mad: float, max_peak: float, max_strong: float, min_ssim: float) -> bool:
    abs_diff = cv2.absdiff(l_arr, r_arr)
    mad = float(np.mean(abs_diff))
    if mad > max_mad:
        return False
    # Guard against localized text/number/stamp changes inside large embedded images
    # that get diluted in global mean/SSIM: inspect blurred local-patch peak delta.
    gray_diff = cv2.cvtColor(abs_diff, cv2.COLOR_RGB2GRAY)
    local_peak = float(np.max(cv2.GaussianBlur(gray_diff.astype(np.float32), (5, 5), 1.0)))
    if local_peak >= max_peak:
        return False
    strong_ratio = float(np.count_nonzero(gray_diff >= 24)) / float(max(1, gray_diff.size))
    if strong_ratio >= max_strong:
        return False
    return _thumb_ssim(l_arr, r_arr) >= min_ssim


def _images_perceptually_similar(
    left_item: dict[str, Any],
    right_item: dict[str, Any],
    *,
    strict_mode: bool = False,
) -> bool:
    l_sha = left_item.get("sha256") or ""
    r_sha = right_item.get("sha256") or ""
    if l_sha and l_sha == r_sha:
        return True
    # Strict mode NEVER trusts 128-256px thumbnail / dHash / SSIM approximation as proof of equality
    if strict_mode:
        return False
    # P0-4 Fail-Closed：两侧均无有效像素哈希时严禁静默判等
    if not l_sha and not r_sha:
        return False
    l_dhash = left_item.get("dhash")
    r_dhash = right_item.get("dhash")
    l_thumb = left_item.get("thumb")
    r_thumb = right_item.get("thumb")
    if not (l_dhash and r_dhash and isinstance(l_thumb, np.ndarray) and isinstance(r_thumb, np.ndarray)):
        return False
    if l_thumb.shape != r_thumb.shape:
        r_thumb = cv2.resize(r_thumb, (l_thumb.shape[1], l_thumb.shape[0]), interpolation=cv2.INTER_AREA)
    hamming = (int(l_dhash, 16) ^ int(r_dhash, 16)).bit_count()
    if hamming > 10:
        return False
    if hamming <= 6 and _evaluate_thumb_pair(
        l_thumb,
        r_thumb,
        max_mad=6.0,
        max_peak=16.0,
        max_strong=0.0015,
        min_ssim=0.96,
    ):
        return True

    # Bounded ±4px shift-tolerant check on the 128x128 thumbnail to absorb 1-3% page margin/crop
    # and JPEG re-compression shifts between print-vendor and print-platform PDFs while still
    # strictly flagging any localized stamp/logo/number/text edit.
    h, w = l_thumb.shape[:2]
    margin = 4
    if h <= 2 * margin + 16 or w <= 2 * margin + 16:
        return False
    l_inner = l_thumb[margin : h - margin, margin : w - margin]
    l_gray = cv2.cvtColor(l_inner, cv2.COLOR_RGB2GRAY)
    r_gray = cv2.cvtColor(r_thumb, cv2.COLOR_RGB2GRAY)
    try:
        res = cv2.matchTemplate(r_gray, l_gray, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
    except Exception:
        return False
    if float(max_val) < 0.94:
        return False
    rx0, ry0 = int(max_loc[0]), int(max_loc[1])
    ih, iw = l_inner.shape[:2]
    r_aligned = r_thumb[ry0 : ry0 + ih, rx0 : rx0 + iw]
    if r_aligned.shape != l_inner.shape:
        return False
    return _evaluate_thumb_pair(
        l_inner,
        r_aligned,
        max_mad=6.5,
        max_peak=18.0,
        max_strong=0.002,
        min_ssim=0.95,
    )


def extract_drawings(
    page: pymupdf.Page,
    rot_mat: pymupdf.Matrix | None = None,
    *,
    raw_drawings: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if raw_drawings is not None:
        drawings = raw_drawings
    else:
        try:
            drawings = page.get_drawings() or []
        except Exception:
            return items
    for drawing in drawings:
        rect = drawing.get("rect")
        if not rect:
            continue
        bbox = transform_bbox((rect.x0, rect.y0, rect.x1, rect.y1), rot_mat)
        if bbox[2] - bbox[0] < 0.5 and bbox[3] - bbox[1] < 0.5:
            continue
        fill_op = drawing.get("fill_opacity")
        stroke_op = drawing.get("stroke_opacity")
        dtype = str(drawing.get("type") or "")
        items.append(
            {
                "bbox": bbox,
                "stroke": _color_key(drawing.get("color")),
                "fill": _color_key(drawing.get("fill")),
                "width": round(float(drawing.get("width") or 0), 3),
                "type": dtype,
                "items": len(drawing.get("items") or []),
                "fillOpacity": round(float(fill_op), 3) if fill_op is not None else 1.0,
                "strokeOpacity": round(float(stroke_op), 3) if stroke_op is not None else 1.0,
                "seqno": int(drawing.get("seqno") or 0),
                "dashes": str(drawing.get("dashes") or ""),
                "isClip": dtype == "clip" or bool(drawing.get("clip")),
            }
        )
    return items


def extract_images(
    page: pymupdf.Page,
    doc: pymupdf.Document,
    rot_mat: pymupdf.Matrix | None = None,
    *,
    image_cache: dict[int, dict[str, Any]] | None = None,
    precomputed_rects: dict[int, list[pymupdf.Rect]] | None = None,
    raw_size_cache: dict[int, int] | None = None,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if precomputed_rects is not None:
        try:
            images = page.get_images(full=True) or []
        except Exception:
            return items
        rects_by_xref = precomputed_rects
    else:
        images, rects_by_xref = get_page_image_rects_fast(page, doc, raw_size_cache=raw_size_cache)
    if not images:
        return items

    for index, info in enumerate(images):
        xref = int(info[0])
        rects = rects_by_xref.get(xref) or []
        if not rects:
            continue
        cached = image_cache.get(xref) if image_cache is not None else None
        if cached is not None:
            digest = cached["sha256"]
            dhash = cached["dhash"]
            thumb = cached["thumb"]
            width = cached["width"]
            height = cached["height"]
            mask_only = bool(cached.get("maskOnly"))
            is_image_mask = bool(cached.get("isImageMask")) or mask_only
            decode_failed = bool(cached.get("decodeFailed"))
            raw_stream_sha = str(cached.get("rawStreamSha256") or "")
            raw_w_cached = int(cached.get("rawWidth") or width or 0)
            raw_h_cached = int(cached.get("rawHeight") or height or 0)
        else:
            raw_w = int(info[2] or 0)
            raw_h = int(info[3] or 0)
            raw_bpc = int(info[4] or 0) if len(info) > 4 else 0
            raw_cs = str(info[5] or "").strip() if len(info) > 5 else ""
            is_image_mask = bool(raw_bpc == 1 and raw_cs == "")
            raw_w_cached = raw_w
            raw_h_cached = raw_h
            raw_stream_sha = ""
            mask_only = False
            decode_failed = False
            if raw_w * raw_h > _LARGE_IMAGE_PIXEL_LIMIT:
                try:
                    raw_bytes = doc.xref_stream_raw(xref) or b""
                    if raw_bytes:
                        if raw_size_cache is not None:
                            raw_size_cache[xref] = len(raw_bytes)
                    else:
                        raw_meta = doc.extract_image(xref)
                        raw_bytes = (raw_meta or {}).get("image") or b""
                    width, height = raw_w, raw_h
                    digest = hashlib.sha256(
                        f"raw:{width}x{height}:".encode("ascii") + raw_bytes
                    ).hexdigest()
                    raw_stream_sha = digest
                    rect0 = rects[0]
                    clip_rect = (rect0 * rot_mat) if rot_mat is not None else pymupdf.Rect(rect0)
                    clip_rect.normalize()
                    clip_rect = clip_rect & page.rect
                    if clip_rect.is_empty or clip_rect.width < 1.0 or clip_rect.height < 1.0:
                        clip_rect = page.rect
                    span_max = max(1.0, float(clip_rect.width), float(clip_rect.height))
                    clip_scale = min(150.0 / 72.0, _LARGE_IMAGE_MAX_THUMB_PX / span_max)
                    clip_pix = page.get_pixmap(
                        clip=clip_rect,
                        matrix=pymupdf.Matrix(clip_scale, clip_scale),
                        alpha=False,
                    )
                    try:
                        rgb = np.frombuffer(clip_pix.samples, dtype=np.uint8).reshape(
                            clip_pix.height, clip_pix.width, 3
                        )
                        thumb = cv2.resize(
                            rgb, (_THUMB_SIZE, _THUMB_SIZE), interpolation=cv2.INTER_AREA
                        ).copy()
                        dhash = _dhash_hex(rgb)
                    finally:
                        clip_pix = None
                except Exception:
                    digest = ""
                    dhash = ""
                    thumb = None
                    width = height = 0
                    decode_failed = True
            else:
                try:
                    pix = pymupdf.Pixmap(doc, xref)
                    if pix.colorspace is None:
                        # 纯图形蒙版无色彩空间，显式标记 maskOnly 交由视觉通道并计入未直接解码区域；
                        # 同时保留 rawStreamSha256 供页面匹配与 1-bit 资产指纹识别（零整页 RGB 展开）
                        pix = None
                        digest = ""
                        dhash = ""
                        thumb = None
                        width = height = 0
                        mask_only = True
                        try:
                            mask_raw = doc.xref_stream_raw(xref) or b""
                            if mask_raw:
                                if raw_size_cache is not None:
                                    raw_size_cache[xref] = len(mask_raw)
                                raw_stream_sha = hashlib.sha256(
                                    f"raw:{raw_w}x{raw_h}:".encode("ascii") + mask_raw
                                ).hexdigest()
                        except Exception:
                            raw_stream_sha = ""
                    else:
                        if pix.alpha:
                            pix = pymupdf.Pixmap(pix, 0)
                        if pix.colorspace is not None and pix.n != 3:
                            pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
                        width, height = pix.width, pix.height
                        samples = pix.samples
                        digest = hashlib.sha256(f"{width}x{height}:".encode("ascii") + samples).hexdigest()
                        raw_stream_sha = digest
                        rgb = np.frombuffer(samples, dtype=np.uint8).reshape(height, width, 3)
                        thumb = cv2.resize(rgb, (_THUMB_SIZE, _THUMB_SIZE), interpolation=cv2.INTER_AREA).copy()
                        dhash = _dhash_hex(rgb)
                        pix = None
                except Exception:
                    digest = ""
                    dhash = ""
                    thumb = None
                    width = height = 0
                    decode_failed = True
            if image_cache is not None:
                image_cache[xref] = {
                    "sha256": digest,
                    "rawStreamSha256": raw_stream_sha,
                    "rawWidth": raw_w_cached,
                    "rawHeight": raw_h_cached,
                    "dhash": dhash,
                    "thumb": thumb,
                    "width": width,
                    "height": height,
                    "maskOnly": mask_only,
                    "isImageMask": is_image_mask or mask_only,
                    "decodeFailed": decode_failed,
                }
        smask_xref = int(info[1] or 0) if len(info) > 1 else 0
        for rect in rects:
            bbox = transform_bbox((rect.x0, rect.y0, rect.x1, rect.y1), rot_mat)
            items.append(
                {
                    "bbox": bbox,
                    "xref": xref,
                    "smask": smask_xref,
                    "sha256": digest,
                    "rawStreamSha256": raw_stream_sha,
                    "rawWidth": raw_w_cached,
                    "rawHeight": raw_h_cached,
                    "dhash": dhash,
                    "thumb": thumb,
                    "width": width,
                    "height": height,
                    "maskOnly": mask_only,
                    "isImageMask": is_image_mask or mask_only,
                    "decodeFailed": decode_failed,
                    "index": index,
                }
            )
    return items


def enrich_document_graphics(data: bytes, pages: list[dict[str, Any]]) -> None:
    pending = [p for p in pages if "drawings" not in p or "images" not in p]
    if not pending:
        return
    doc = pymupdf.open(stream=data, filetype="pdf")
    cache: dict[int, dict[str, Any]] = {}
    raw_size_cache: dict[int, int] = {}
    try:
        for page_data in pending:
            page = doc[int(page_data["pageNumber"]) - 1]
            rot_mat = page.rotation_matrix if (int(page.rotation or 0) % 360 != 0) else None
            drawings = extract_drawings(page, rot_mat=rot_mat)
            images = extract_images(
                page,
                doc,
                rot_mat=rot_mat,
                image_cache=cache,
                raw_size_cache=raw_size_cache,
            )
            page_data["drawings"] = drawings
            page_data["images"] = images
            page_data["drawingCount"] = len(drawings)
            page_data["imageCount"] = len(images)
    finally:
        doc.close()


def _page_size(page: dict[str, Any]) -> tuple[float, float]:
    return (float(page["width"]), float(page["height"]))


def _pad_degenerate_box(bbox: list[float], min_span: float = 3.0) -> list[float]:
    """Ensure 1D hairline horizontal/vertical rules have non-zero area for IoU matching."""
    x0, y0, x1, y1 = float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])
    if x1 - x0 < min_span:
        cx = (x0 + x1) / 2.0
        x0, x1 = cx - min_span / 2.0, cx + min_span / 2.0
    if y1 - y0 < min_span:
        cy = (y0 + y1) / 2.0
        y0, y1 = cy - min_span / 2.0, cy + min_span / 2.0
    return [x0, y0, x1, y1]


def _box_match_score(
    left_box: list[float],
    right_box: list[float],
    old_size: tuple[float, float] | None,
    new_size: tuple[float, float] | None,
) -> float:
    score = norm_iou(left_box, right_box, old_size, new_size)
    if score >= 0.45:
        return score
    # Degenerate 1D lines (0-height/0-width hairlines) have 0 area in raw IoU.
    if (
        (left_box[2] - left_box[0]) < 2.5
        or (left_box[3] - left_box[1]) < 2.5
        or (right_box[2] - right_box[0]) < 2.5
        or (right_box[3] - right_box[1]) < 2.5
    ):
        padded_score = norm_iou(
            _pad_degenerate_box(left_box),
            _pad_degenerate_box(right_box),
            old_size,
            new_size,
        )
        score = max(score, padded_score)
        max_delta = max(
            abs(left_box[0] - right_box[0]),
            abs(left_box[1] - right_box[1]),
            abs(left_box[2] - right_box[2]),
            abs(left_box[3] - right_box[3]),
        )
        if max_delta <= 2.0:
            score = max(score, 0.98 - max_delta * 0.02)
    return score


def _match_by_iou(
    left: list[dict[str, Any]],
    right: list[dict[str, Any]],
    threshold: float = 0.45,
    *,
    old_size: tuple[float, float] | None = None,
    new_size: tuple[float, float] | None = None,
    anchor_bands: list[dict[str, float]] | None = None,
) -> tuple[list[tuple[int, int]], list[int], list[int]]:
    if not left or not right:
        return [], list(range(len(left))), list(range(len(right)))

    has_band_shift = bool(
        anchor_bands and any(abs(b["dy"]) >= 6.0 or abs(b["dx"]) >= 6.0 for b in anchor_bands)
    )
    use_norm = bool(
        old_size
        and new_size
        and old_size[0] > 0
        and old_size[1] > 0
        and new_size[0] > 0
        and new_size[1] > 0
        and (abs(old_size[0] - new_size[0]) > 2.0 or abs(old_size[1] - new_size[1]) > 2.0)
    )
    ow = float(old_size[0]) if use_norm and old_size else 1.0
    oh = float(old_size[1]) if use_norm and old_size else 1.0
    nw = float(new_size[0]) if use_norm and new_size else 1.0
    nh = float(new_size[1]) if use_norm and new_size else 1.0
    # Margin covers 3.0pt degenerate padding (1.5pt each side) + 2.0pt max_delta hairline rule
    pad_lx = 3.6 / ow if use_norm else 3.6
    pad_ly = 3.6 / oh if use_norm else 3.6
    pad_rx = 3.6 / nw if use_norm else 3.6
    pad_ry = 3.6 / nh if use_norm else 3.6

    # Precompute right AABBs once (O(R)) instead of recomputing per pair (O(L*R))
    right_boxes: list[tuple[list[float], float, float, float, float]] = []
    for other in right:
        rb = other["bbox"]
        if use_norm:
            right_boxes.append(
                (rb, rb[0] / nw - pad_rx, rb[1] / nh - pad_ry, rb[2] / nw + pad_rx, rb[3] / nh + pad_ry)
            )
        else:
            right_boxes.append((rb, rb[0] - pad_rx, rb[1] - pad_ry, rb[2] + pad_rx, rb[3] + pad_ry))

    candidates: list[tuple[float, int, int]] = []
    for i, item in enumerate(left):
        l_box = item["bbox"]
        if use_norm:
            lx0, ly0, lx1, ly1 = l_box[0] / ow - pad_lx, l_box[1] / oh - pad_ly, l_box[2] / ow + pad_lx, l_box[3] / oh + pad_ly
        else:
            lx0, ly0, lx1, ly1 = l_box[0] - pad_lx, l_box[1] - pad_ly, l_box[2] + pad_lx, l_box[3] + pad_ly

        shifted_box: list[float] | None = None
        sx0 = sy0 = sx1 = sy1 = 0.0
        if has_band_shift and anchor_bands and old_size:
            cy = (l_box[1] + l_box[3]) / 2.0
            dx, dy = lookup_anchor_shift(anchor_bands, cy, old_size[1])
            if abs(dx) >= 6.0 or abs(dy) >= 6.0:
                shifted_box = [l_box[0] + dx, l_box[1] + dy, l_box[2] + dx, l_box[3] + dy]
                if use_norm:
                    sx0, sy0, sx1, sy1 = (
                        shifted_box[0] / ow - pad_lx,
                        shifted_box[1] / oh - pad_ly,
                        shifted_box[2] / ow + pad_lx,
                        shifted_box[3] / oh + pad_ly,
                    )
                else:
                    sx0, sy0, sx1, sy1 = (
                        shifted_box[0] - pad_lx,
                        shifted_box[1] - pad_ly,
                        shifted_box[2] + pad_lx,
                        shifted_box[3] + pad_ly,
                    )

        for j, (r_box, rx0, ry0, rx1, ry1) in enumerate(right_boxes):
            ov_orig = lx1 >= rx0 and rx1 >= lx0 and ly1 >= ry0 and ry1 >= ly0
            ov_shift = shifted_box is not None and (sx1 >= rx0 and rx1 >= sx0 and sy1 >= ry0 and ry1 >= sy0)
            if not ov_orig and not ov_shift:
                continue
            score = _box_match_score(l_box, r_box, old_size, new_size) if ov_orig else 0.0
            if ov_shift and shifted_box is not None:
                score = max(score, _box_match_score(shifted_box, r_box, old_size, new_size))
            if score >= threshold:
                candidates.append((score, i, j))
    candidates.sort(reverse=True)
    used_left: set[int] = set()
    used_right: set[int] = set()
    pairs: list[tuple[int, int]] = []
    for _score, i, j in candidates:
        if i in used_left or j in used_right:
            continue
        used_left.add(i)
        used_right.add(j)
        pairs.append((i, j))
    missing = [index for index in range(len(left)) if index not in used_left]
    added = [index for index in range(len(right)) if index not in used_right]
    return pairs, missing, added


def _is_stamp_red(color: str) -> bool:
    parts = [piece for piece in str(color or "").split(",") if piece]
    if len(parts) < 3:
        return False
    try:
        red, green, blue = float(parts[0]), float(parts[1]), float(parts[2])
    except ValueError:
        return False
    return (red - max(green, blue)) >= 0.25


def _stamp_cluster(drawings: list[dict[str, Any]]) -> tuple[float, float, float, float] | None:
    marks: list[tuple[float, float, float]] = []
    for item in drawings:
        if not (_is_stamp_red(str(item.get("stroke") or "")) or _is_stamp_red(str(item.get("fill") or ""))):
            continue
        bbox = item.get("bbox") or []
        if len(bbox) < 4:
            continue
        width = float(bbox[2]) - float(bbox[0])
        height = float(bbox[3]) - float(bbox[1])
        if width < 8 or height < 8 or abs(width - height) > max(width, height) * 0.35:
            continue
        marks.append(((float(bbox[0]) + float(bbox[2])) / 2.0, (float(bbox[1]) + float(bbox[3])) / 2.0, min(width, height)))
    if len(marks) < 2:
        return None
    cx = sum(item[0] for item in marks) / len(marks)
    cy = sum(item[1] for item in marks) / len(marks)
    radii = [item[2] for item in marks if abs(item[0] - cx) <= 20 and abs(item[1] - cy) <= 20]
    if len(radii) < 2:
        return None
    return cx, cy, min(radii), max(radii)


def _diff_vector_stamp(old_page: dict[str, Any], new_page: dict[str, Any]) -> dict[str, Any] | None:
    old_mark = _stamp_cluster(list(old_page.get("drawings") or []))
    new_mark = _stamp_cluster(list(new_page.get("drawings") or []))
    if old_mark is None or new_mark is None:
        return None
    if abs(old_mark[0] - new_mark[0]) > 24 or abs(old_mark[1] - new_mark[1]) > 24:
        return None
    if abs(old_mark[2] - new_mark[2]) < 3 and abs(old_mark[3] - new_mark[3]) < 3:
        return None
    old_size = (float(old_page.get("width") or 0), float(old_page.get("height") or 0))
    new_size = (float(new_page.get("width") or 0), float(new_page.get("height") or 0))
    box = [
        old_mark[0] - old_mark[3] / 2.0,
        old_mark[1] - old_mark[3] / 2.0,
        old_mark[0] + old_mark[3] / 2.0,
        old_mark[1] + old_mark[3] / 2.0,
    ]
    return _make(
        "graphic",
        "high",
        0.9,
        True,
        old_page.get("pageNumber"),
        new_page.get("pageNumber"),
        "矢量印章",
        "矢量印章",
        box,
        box,
        old_size,
        new_size,
        "pymupdf-stamp",
        {
            "kind": "stamp_changed",
            "vectorRoiVerified": True,
            "oldInner": round(old_mark[2], 2),
            "newInner": round(new_mark[2], 2),
        },
    )


def _checkbox_squares(drawings: list[dict[str, Any]]) -> list[list[float]]:
    squares: list[list[float]] = []
    for item in drawings:
        if _is_stamp_red(str(item.get("stroke") or "")) or _is_stamp_red(str(item.get("fill") or "")):
            continue
        bbox = item.get("bbox") or []
        if len(bbox) < 4:
            continue
        width = float(bbox[2]) - float(bbox[0])
        height = float(bbox[3]) - float(bbox[1])
        if 8.0 <= min(width, height) and max(width, height) <= 20.0 and abs(width - height) <= 3.0:
            squares.append([float(v) for v in bbox[:4]])
    return squares


def _drawing_inside(outer: list[float], inner: list[float]) -> bool:
    return inner[0] > outer[0] and inner[1] > outer[1] and inner[2] < outer[2] and inner[3] < outer[3]


def _diff_vector_checkboxes(
    old_page: dict[str, Any],
    new_page: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    old_drawings = list(old_page.get("drawings") or [])
    new_drawings = list(new_page.get("drawings") or [])
    old_squares = _checkbox_squares(old_drawings)
    new_squares = _checkbox_squares(new_drawings)
    diffs: list[dict[str, Any]] = []
    old_size = (float(old_page.get("width") or 0), float(old_page.get("height") or 0))
    new_size = (float(new_page.get("width") or 0), float(new_page.get("height") or 0))
    for square in old_squares:
        old_checked = any(_drawing_inside(square, list(item.get("bbox") or [])) for item in old_drawings if item.get("bbox"))
        partner = next((box for box in new_squares if raw_iou(square, box) >= 0.5), None)
        new_checked = False
        if partner is not None:
            new_checked = any(_drawing_inside(partner, list(item.get("bbox") or [])) for item in new_drawings if item.get("bbox"))
        if old_checked == new_checked:
            continue
        diffs.append(
            _make(
                "business_content",
                "high",
                0.9,
                True,
                old_page.get("pageNumber"),
                new_page.get("pageNumber"),
                "勾选" if old_checked else "未勾选",
                "勾选" if new_checked else "未勾选",
                square,
                partner,
                old_size,
                new_size,
                "pymupdf-vector-checkbox",
                {"kind": "vector_checkbox_change"},
            )
        )
    return diffs, [], []


def _red_stamp_drawings(drawings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    stamps: list[dict[str, Any]] = []
    for item in drawings:
        if not (_is_stamp_red(str(item.get("stroke") or "")) or _is_stamp_red(str(item.get("fill") or ""))):
            continue
        bbox = item.get("bbox") or []
        if len(bbox) < 4:
            continue
        width = float(bbox[2]) - float(bbox[0])
        height = float(bbox[3]) - float(bbox[1])
        if width >= 24 and height >= 24 and abs(width - height) <= max(width, height) * 0.35:
            stamps.append(item)
    return stamps


def _diff_page_stamps(old_page: dict[str, Any], new_page: dict[str, Any]) -> list[dict[str, Any]]:
    old_stamps = _red_stamp_drawings(list(old_page.get("drawings") or []))
    new_stamps = _red_stamp_drawings(list(new_page.get("drawings") or []))
    old_size = (float(old_page.get("width") or 0), float(old_page.get("height") or 0))
    new_size = (float(new_page.get("width") or 0), float(new_page.get("height") or 0))
    diffs: list[dict[str, Any]] = []
    used_new: set[int] = set()
    for old_item in old_stamps:
        match = None
        for index, new_item in enumerate(new_stamps):
            if index in used_new:
                continue
            score = max(
                raw_iou(old_item["bbox"], new_item["bbox"]),
                norm_iou(old_item["bbox"], new_item["bbox"], old_size, new_size),
            )
            if score >= 0.3:
                match = index
                break
        if match is None:
            diffs.append(
                _make(
                    "graphic",
                    "high",
                    0.9,
                    True,
                    old_page.get("pageNumber"),
                    new_page.get("pageNumber"),
                    "红色印章",
                    "",
                    old_item["bbox"],
                    None,
                    old_size,
                    new_size,
                    "pymupdf-stamp",
                    {"kind": "stamp_missing", "stampColor": "red"},
                )
            )
        else:
            used_new.add(match)
    for index, new_item in enumerate(new_stamps):
        if index in used_new:
            continue
        diffs.append(
            _make(
                "graphic",
                "high",
                0.9,
                True,
                old_page.get("pageNumber"),
                new_page.get("pageNumber"),
                "",
                "红色印章",
                None,
                new_item["bbox"],
                old_size,
                new_size,
                "pymupdf-stamp",
                {"kind": "stamp_added", "stampColor": "red"},
            )
        )
    return diffs


def _parse_color_channels(color_str: str) -> list[float]:
    raw = str(color_str or "").strip()
    if not raw:
        return []
    try:
        return [float(piece) for piece in raw.split(",") if piece]
    except ValueError:
        return []


def _quantize_color(color_str: str, step: float = 0.05) -> str:
    channels = _parse_color_channels(color_str)
    if not channels:
        return ""
    inv = 1.0 / step
    return ",".join(f"{round(ch * inv) / inv:.2f}" for ch in channels[:3])


def _is_white_or_invisible_fill(item: dict[str, Any]) -> bool:
    """Detect fill-only pure-white or zero-opacity background rectangles (e.g. Word/Acrobat table cell fills)."""
    dtype = str(item.get("type") or "").strip().lower()
    if dtype not in {"", "f", "re"}:
        return False
    stroke_str = str(item.get("stroke") or "").strip()
    stroke_op = float(item.get("strokeOpacity", 1.0))
    if stroke_str and stroke_op > 0.01:
        return False
    fill_op = float(item.get("fillOpacity", 1.0))
    if fill_op <= 0.01:
        return True
    fill_str = str(item.get("fill") or "").strip()
    if not fill_str:
        return True
    channels = _parse_color_channels(fill_str)
    if not channels:
        return False
    return all(ch >= 0.97 for ch in channels[:3])


def _compact_norm(text: str) -> str:
    return re.sub(r"\s+", "", normalize_text(text or ""))


def _detect_page_vector_occlusions(page: dict[str, Any]) -> tuple[list[dict[str, Any]], set[int]]:
    """AUD-P0-01: Detect opaque filled vector shapes drawn AFTER text (seqno > text.seqno) that visually occlude text."""
    drawings = list(page.get("drawings") or [])
    z_spans = list(page.get("textZOrderSpans") or [])
    if not drawings or not z_spans:
        return [], set()

    page_size = _page_size(page)
    occlusions: list[dict[str, Any]] = []
    occluding_indices: set[int] = set()

    for idx, item in enumerate(drawings):
        fill_str = str(item.get("fill") or "").strip()
        fill_op = float(item.get("fillOpacity", 1.0))
        d_seq = int(item.get("seqno") or 0)
        if not fill_str or fill_op < 0.70 or d_seq <= 0:
            continue
        bb = item.get("bbox")
        if not bb or len(bb) < 4:
            continue
        rx0, ry0, rx1, ry1 = float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3])
        if (rx1 - rx0) < 4.0 or (ry1 - ry0) < 4.0:
            continue
        # Ignore full-page background/overlay (> 75% page area) handled by visual channel
        if _box_area_ratio(bb, page_size) >= 0.75:
            continue

        covered_pieces: list[str] = []
        for sp in z_spans:
            t_seq = int(sp.get("seqno") or 0)
            if t_seq >= d_seq:
                continue
            sb = sp.get("bbox")
            if not sb or len(sb) < 4:
                continue
            if sb[2] <= rx0 or sb[0] >= rx1 or sb[3] <= ry0 or sb[1] >= ry1:
                continue
            cboxes = sp.get("charBoxes") or []
            stext = str(sp.get("text") or "")
            if cboxes and len(cboxes) == len(stext):
                hit_chars = []
                for ch, cb in zip(stext, cboxes):
                    if not ch.strip():
                        continue
                    cx = (float(cb[0]) + float(cb[2])) * 0.5
                    cy = (float(cb[1]) + float(cb[3])) * 0.5
                    if rx0 <= cx <= rx1 and ry0 <= cy <= ry1:
                        hit_chars.append(ch)
                if hit_chars:
                    covered_pieces.append("".join(hit_chars))
            else:
                ov_x = max(0.0, min(rx1, float(sb[2])) - max(rx0, float(sb[0])))
                ov_y = max(0.0, min(ry1, float(sb[3])) - max(ry0, float(sb[1])))
                area = max(1.0, (float(sb[2]) - float(sb[0])) * (float(sb[3]) - float(sb[1])))
                if (ov_x * ov_y) / area >= 0.35 and stext.strip():
                    covered_pieces.append(stext.strip())

        occluded_text = "".join(covered_pieces).strip()
        compact = _compact_norm(occluded_text)
        if len(compact) >= 2:
            occluding_indices.add(idx)
            occlusions.append(
                {
                    "pageNumber": int(page["pageNumber"]),
                    "pageSize": page_size,
                    "bbox": [round(rx0, 2), round(ry0, 2), round(rx1, 2), round(ry1, 2)],
                    "text": occluded_text,
                    "compact": compact,
                    "fill": fill_str,
                    "seqno": d_seq,
                }
            )
    return occlusions, occluding_indices


def _diff_group_vector_occlusions(
    old_group: list[dict[str, Any]],
    new_group: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Compare rendering-order text occlusions across 1:1 or reflow groups."""
    old_occs = [occ for pg in old_group for occ in _detect_page_vector_occlusions(pg)[0]]
    new_occs = [occ for pg in new_group for occ in _detect_page_vector_occlusions(pg)[0]]
    if not old_occs and not new_occs:
        return []

    used_new: set[int] = set()
    diffs: list[dict[str, Any]] = []
    default_old = old_group[0]
    default_new = new_group[0]

    for o_occ in old_occs:
        match_j = None
        for j, n_occ in enumerate(new_occs):
            if j in used_new:
                continue
            if o_occ["compact"] == n_occ["compact"] or (
                difflib.SequenceMatcher(None, o_occ["compact"], n_occ["compact"], autojunk=False).ratio() >= 0.85
            ):
                match_j = j
                break
        if match_j is not None:
            used_new.add(match_j)
            continue
        diffs.append(
            _make(
                "graphic",
                "high",
                0.94,
                True,
                o_occ["pageNumber"],
                default_new["pageNumber"],
                f"矢量遮挡文字（基准）：{o_occ['text'][:48]}",
                "无遮挡",
                o_occ["bbox"],
                None,
                o_occ["pageSize"],
                _page_size(default_new),
                "pymupdf-zorder-occlusion",
                {
                    "kind": "vector_occlusion",
                    "side": "old",
                    "occludedText": o_occ["text"],
                    "fill": o_occ["fill"],
                    "seqno": o_occ["seqno"],
                },
            )
        )

    for j, n_occ in enumerate(new_occs):
        if j in used_new:
            continue
        diffs.append(
            _make(
                "graphic",
                "high",
                0.94,
                True,
                default_old["pageNumber"],
                n_occ["pageNumber"],
                "无遮挡",
                f"矢量遮挡文字（候选）：{n_occ['text'][:48]}",
                None,
                n_occ["bbox"],
                _page_size(default_old),
                n_occ["pageSize"],
                "pymupdf-zorder-occlusion",
                {
                    "kind": "vector_occlusion",
                    "side": "new",
                    "occludedText": n_occ["text"],
                    "fill": n_occ["fill"],
                    "seqno": n_occ["seqno"],
                },
            )
        )
    return diffs


def _extract_covered_text(page: dict[str, Any], rect: list[float]) -> str:
    rx0, ry0, rx1, ry1 = float(rect[0]), float(rect[1]), float(rect[2]), float(rect[3])

    # Exact character-level extraction using texttrace charBoxes when available (eliminates proportional slicing drift)
    z_spans = page.get("textZOrderSpans") or []
    if z_spans:
        z_hits: list[tuple[float, float, str]] = []
        for sp in z_spans:
            sb = sp.get("bbox")
            cboxes = sp.get("charBoxes") or []
            stext = str(sp.get("text") or "")
            if not sb or len(sb) < 4 or not stext.strip():
                continue
            if float(sb[2]) < rx0 - 1.5 or float(sb[0]) > rx1 + 1.5 or float(sb[3]) < ry0 - 2.5 or float(sb[1]) > ry1 + 2.5:
                continue
            if cboxes and len(cboxes) == len(stext):
                piece_chars: list[str] = []
                first_x: float | None = None
                first_y: float | None = None
                for ch, cb in zip(stext, cboxes):
                    cx = (float(cb[0]) + float(cb[2])) * 0.5
                    cy = (float(cb[1]) + float(cb[3])) * 0.5
                    if (rx0 - 1.5) <= cx <= (rx1 + 1.5) and (ry0 - 2.5) <= cy <= (ry1 + 2.5):
                        piece_chars.append(ch)
                        if first_x is None:
                            first_x = float(cb[0])
                            first_y = float(cb[1])
                piece = "".join(piece_chars)
                if piece.strip() and first_x is not None and first_y is not None:
                    z_hits.append((first_y, first_x, piece))
        if z_hits:
            z_hits.sort(key=lambda item: (round(item[0] / 4.0), item[1]))
            return "".join(item[2] for item in z_hits)

    hits: list[tuple[float, float, str]] = []
    for blk in page.get("blocks") or []:
        spans = blk.get("spans") or []
        if spans:
            for sp in spans:
                sb = sp.get("bbox")
                txt = str(sp.get("text") or "")
                if not sb or len(sb) < 4 or not txt.strip():
                    continue
                sx0, sy0, sx1, sy1 = float(sb[0]), float(sb[1]), float(sb[2]), float(sb[3])
                sw = max(0.5, sx1 - sx0)
                sh = max(0.5, sy1 - sy0)
                ov_y = min(ry1 + 2.5, sy1) - max(ry0 - 2.5, sy0)
                if ov_y < 0.45 * min(sh, max(1.0, ry1 - ry0)):
                    continue
                ov_x = min(rx1 + 1.5, sx1) - max(rx0 - 1.5, sx0)
                if ov_x <= 0.0:
                    continue
                if ov_x >= 0.82 * sw:
                    hits.append((sy0, sx0, txt))
                elif ov_x >= max(4.0, 0.2 * min(sw, max(1.0, rx1 - rx0))):
                    start_f = max(0.0, min(1.0, (rx0 - 1.5 - sx0) / sw))
                    end_f = max(start_f, min(1.0, (rx1 + 1.5 - sx0) / sw))
                    n = len(txt)
                    i0 = max(0, min(n, int(round(start_f * n))))
                    i1 = max(i0, min(n, int(round(end_f * n))))
                    piece = txt[i0:i1]
                    if piece.strip():
                        hits.append((sy0, max(rx0, sx0), piece))
        else:
            bb = blk.get("bbox")
            txt = str(blk.get("text") or "")
            if not bb or len(bb) < 4 or not txt.strip():
                continue
            bx0, by0, bx1, by1 = float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3])
            ov_y = min(ry1 + 2.5, by1) - max(ry0 - 2.5, by0)
            ov_x = min(rx1 + 1.5, bx1) - max(rx0 - 1.5, bx0)
            if ov_y > 0 and ov_x > 0:
                ba = max(1.0, (bx1 - bx0) * (by1 - by0))
                if (ov_x * ov_y) >= 0.4 * min(ba, max(1.0, (rx1 - rx0) * (ry1 - ry0))):
                    hits.append((by0, bx0, txt))
    if not hits:
        return ""
    hits.sort(key=lambda item: (round(item[0] / 4.0), item[1]))
    return "".join(item[2] for item in hits)


_SHORT_HIGH_RISK_SHADING_RE = re.compile(
    r"(?:\d|%|不承担|免除|除外|免责|等待期|犹豫期|终止|无|否|禁止|NO|NOT|PAY|VOID|LOSS)",
    re.IGNORECASE,
)


def _extract_text_highlight_shadings(
    page: dict[str, Any],
    border_regions: list[dict[str, Any]],
    *,
    occluding_indices: set[int] | None = None,
) -> tuple[list[dict[str, Any]], set[int]]:
    """Identify non-white fill-only text-highlight shading rects (including tall multi-line warning boxes) outside tables."""
    drawings = list(page.get("drawings") or [])
    if not drawings or not (page.get("blocks") or []):
        return [], set()
    page_size = _page_size(page)
    occ_idx = occluding_indices or set()
    shadings: list[dict[str, Any]] = []
    used_indices: set[int] = set()
    for idx, item in enumerate(drawings):
        if idx in occ_idx:
            continue
        dtype = str(item.get("type") or "").strip().lower()
        if dtype not in {"", "f", "re"}:
            continue
        stroke_str = str(item.get("stroke") or "").strip()
        if stroke_str and float(item.get("strokeOpacity", 1.0)) > 0.01:
            continue
        fill_str = str(item.get("fill") or "").strip()
        if not fill_str or float(item.get("fillOpacity", 1.0)) <= 0.01:
            continue
        if _is_white_or_invisible_fill(item) or _is_stamp_red(fill_str):
            continue
        bbox = item.get("bbox")
        if not bbox or len(bbox) < 4:
            continue
        bw = float(bbox[2]) - float(bbox[0])
        bh = float(bbox[3]) - float(bbox[1])
        # AUD-P1-02: Allow tall multi-line shaded warning callout boxes up to 240pt height
        if bw < 8.0 or bh < 6.0 or bh > 240.0:
            continue
        if _box_area_ratio(bbox, page_size) >= 0.45:
            continue
        if _inside_tables(bbox, border_regions):
            continue
        raw_text = _extract_covered_text(page, bbox)
        compact = _compact_norm(raw_text)
        if len(compact) < 2:
            continue
        used_indices.add(idx)
        shadings.append(
            {
                "pageNumber": int(page["pageNumber"]),
                "pageSize": page_size,
                "bbox": [float(v) for v in bbox[:4]],
                "colorKey": _quantize_color(fill_str),
                "rawFill": fill_str,
                "text": raw_text.strip(),
                "compact": compact,
            }
        )
    shadings.sort(key=lambda s: (s["pageNumber"], round(s["bbox"][1] / 4.0), s["bbox"][0]))
    return shadings, used_indices


def _diff_text_highlight_shadings(
    old_group: list[dict[str, Any]],
    new_group: list[dict[str, Any]],
    old_shadings: list[dict[str, Any]],
    new_shadings: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Compare semantic text-highlight shading across 1:1 or split/merge page groups."""
    if not old_shadings and not new_shadings:
        return []
    old_all_compact = _compact_norm(
        "".join(str(b.get("text") or "") for p in old_group for b in (p.get("blocks") or []))
    )
    new_all_compact = _compact_norm(
        "".join(str(b.get("text") or "") for p in new_group for b in (p.get("blocks") or []))
    )

    def _build_color_stream(items: list[dict[str, Any]], color: str) -> tuple[str, list[dict[str, Any]]]:
        filtered = [s for s in items if s["colorKey"] == color]
        parts: list[str] = []
        char_owners: list[dict[str, Any]] = []
        for s in filtered:
            c = s["compact"]
            parts.append(c)
            char_owners.extend([s] * len(c))
        return "".join(parts), char_owners

    def _span_meta(owners: list[dict[str, Any]], i0: int, i1: int) -> tuple[int, tuple[float, float], list[float] | None, bool]:
        slice_owners = owners[i0:i1]
        if not slice_owners:
            return 0, (0.0, 0.0), None, False
        page_counts: dict[int, int] = {}
        unique_owners: dict[int, dict[str, Any]] = {}
        for o in slice_owners:
            pno = int(o["pageNumber"])
            page_counts[pno] = page_counts.get(pno, 0) + 1
            unique_owners[id(o)] = o
        best_page = max(page_counts, key=lambda p: page_counts[p])
        page_boxes = [o["bbox"] for o in slice_owners if int(o["pageNumber"]) == best_page]
        page_size = next(o["pageSize"] for o in slice_owners if int(o["pageNumber"]) == best_page)
        # Standalone short shading box (covers >=75% of an entire shading rect whose text is short)
        standalone_short = len(unique_owners) == 1 and (i1 - i0) >= 0.75 * max(1, len(next(iter(unique_owners.values()))["compact"]))
        return best_page, page_size, _union(page_boxes), standalone_short

    def _exists_on_opposite(seg: str, opposite_text: str) -> bool:
        if not seg or not opposite_text:
            return False
        if seg in opposite_text:
            return True
        if len(seg) >= 10:
            step = max(4, len(seg) // 4)
            hits = sum(1 for k in range(0, len(seg) - 5, step) if seg[k : k + 6] in opposite_text)
            total = max(1, len(range(0, len(seg) - 5, step)))
            if hits / total >= 0.65:
                return True
        return False

    def _is_significant_shading_delta(seg: str, standalone_short: bool) -> bool:
        if len(seg) >= 8:
            return True
        if len(seg) >= 2 and (standalone_short or bool(_SHORT_HIGH_RISK_SHADING_RE.search(seg))):
            return True
        return False

    colors = sorted({s["colorKey"] for s in old_shadings} | {s["colorKey"] for s in new_shadings})
    removed_events: list[dict[str, Any]] = []
    added_events: list[dict[str, Any]] = []
    default_old_page = int(old_group[0]["pageNumber"])
    default_new_page = int(new_group[0]["pageNumber"])
    default_old_size = _page_size(old_group[0])
    default_new_size = _page_size(new_group[0])

    for color in colors:
        o_str, o_owners = _build_color_stream(old_shadings, color)
        n_str, n_owners = _build_color_stream(new_shadings, color)
        if o_str == n_str:
            continue
        matcher = difflib.SequenceMatcher(None, o_str, n_str, autojunk=False)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "equal":
                continue
            if tag in {"delete", "replace"} and (i2 - i1) >= 2:
                seg = o_str[i1:i2]
                pno, psize, bbox, standalone_short = _span_meta(o_owners, i1, i2)
                if _is_significant_shading_delta(seg, standalone_short) and _exists_on_opposite(seg, new_all_compact):
                    removed_events.append(
                        {
                            "color": color,
                            "text": seg,
                            "page": pno or default_old_page,
                            "pageSize": psize if pno else default_old_size,
                            "bbox": bbox,
                        }
                    )
            if tag in {"insert", "replace"} and (j2 - j1) >= 2:
                seg = n_str[j1:j2]
                pno, psize, bbox, standalone_short = _span_meta(n_owners, j1, j2)
                if _is_significant_shading_delta(seg, standalone_short) and _exists_on_opposite(seg, old_all_compact):
                    added_events.append(
                        {
                            "color": color,
                            "text": seg,
                            "page": pno or default_new_page,
                            "pageSize": psize if pno else default_new_size,
                            "bbox": bbox,
                        }
                    )

    diffs: list[dict[str, Any]] = []
    used_added: set[int] = set()
    for rem in removed_events:
        matched_add_idx = None
        for idx, add in enumerate(added_events):
            if idx in used_added or add["color"] == rem["color"]:
                continue
            ratio = difflib.SequenceMatcher(None, rem["text"], add["text"], autojunk=False).ratio()
            if ratio >= 0.72:
                matched_add_idx = idx
                break
        preview = rem["text"][:42] + ("…" if len(rem["text"]) > 42 else "")
        if matched_add_idx is not None:
            used_added.add(matched_add_idx)
            add = added_events[matched_add_idx]
            diffs.append(
                _make(
                    "graphic",
                    "medium",
                    0.86,
                    True,
                    rem["page"],
                    add["page"],
                    f"底纹标注({rem['color']}): {preview}",
                    f"底纹标注({add['color']}): {preview}",
                    rem["bbox"],
                    add["bbox"],
                    rem["pageSize"],
                    add["pageSize"],
                    "pymupdf-text-shading",
                    {
                        "kind": "text_shading_color_changed",
                        "oldColor": rem["color"],
                        "newColor": add["color"],
                        "charCount": len(rem["text"]),
                    },
                )
            )
        else:
            diffs.append(
                _make(
                    "graphic",
                    "medium",
                    0.86,
                    True,
                    rem["page"],
                    default_new_page,
                    f"底纹标注({rem['color']}): {preview}",
                    "无底纹标注",
                    rem["bbox"],
                    None,
                    rem["pageSize"],
                    default_new_size,
                    "pymupdf-text-shading",
                    {
                        "kind": "text_shading_removed",
                        "oldColor": rem["color"],
                        "charCount": len(rem["text"]),
                    },
                )
            )

    for idx, add in enumerate(added_events):
        if idx in used_added:
            continue
        preview = add["text"][:42] + ("…" if len(add["text"]) > 42 else "")
        diffs.append(
            _make(
                "graphic",
                "medium",
                0.86,
                True,
                default_old_page,
                add["page"],
                "无底纹标注",
                f"底纹标注({add['color']}): {preview}",
                None,
                add["bbox"],
                default_old_size,
                add["pageSize"],
                "pymupdf-text-shading",
                {
                    "kind": "text_shading_added",
                    "newColor": add["color"],
                    "charCount": len(add["text"]),
                },
            )
        )
    return diffs


def _diff_group_images(
    old_group: list[dict[str, Any]],
    new_group: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Compare embedded images across split_candidate / merge_candidate page groups."""
    left_entries: list[tuple[dict[str, Any], dict[str, Any]]] = []
    right_entries: list[tuple[dict[str, Any], dict[str, Any]]] = []
    default_old_page = old_group[0]
    default_new_page = new_group[0]

    for page in old_group:
        raw = list(page.get("images") or [])
        for mask_item in raw:
            if mask_item.get("maskOnly"):
                page.setdefault("uninspectedImageRegions", []).append(
                    {
                        "page": page["pageNumber"],
                        "newPage": default_new_page["pageNumber"],
                        "bbox": mask_item.get("bbox"),
                        "maskOnly": True,
                        "reason": "mask_only_image_skipped",
                    }
                )
        for img in _dedupe_stacked_images([item for item in raw if not item.get("maskOnly")]):
            left_entries.append((page, img))

    for page in new_group:
        raw = list(page.get("images") or [])
        for mask_item in raw:
            if mask_item.get("maskOnly"):
                page.setdefault("uninspectedImageRegions", []).append(
                    {
                        "page": default_old_page["pageNumber"],
                        "newPage": page["pageNumber"],
                        "bbox": mask_item.get("bbox"),
                        "maskOnly": True,
                        "reason": "mask_only_image_skipped",
                    }
                )
        for img in _dedupe_stacked_images([item for item in raw if not item.get("maskOnly")]):
            right_entries.append((page, img))

    if not left_entries and not right_entries:
        return []

    used_left: set[int] = set()
    used_right: set[int] = set()
    # Pass 1: exact sha256 match
    for i, (_lp, l_img) in enumerate(left_entries):
        l_sha = str(l_img.get("sha256") or "")
        if not l_sha:
            continue
        for j, (_rp, r_img) in enumerate(right_entries):
            if j in used_right:
                continue
            if l_sha == str(r_img.get("sha256") or ""):
                used_left.add(i)
                used_right.add(j)
                break
    # Pass 2: perceptual similarity match
    for i, (_lp, l_img) in enumerate(left_entries):
        if i in used_left:
            continue
        for j, (_rp, r_img) in enumerate(right_entries):
            if j in used_right:
                continue
            if _images_perceptually_similar(l_img, r_img):
                used_left.add(i)
                used_right.add(j)
                break

    diffs: list[dict[str, Any]] = []
    for i, (lp, l_img) in enumerate(left_entries):
        if i in used_left:
            continue
        if not l_img.get("sha256"):
            lp.setdefault("uninspectedImageRegions", []).append(
                {
                    "page": lp["pageNumber"],
                    "newPage": default_new_page["pageNumber"],
                    "bbox": l_img.get("bbox"),
                    "maskOnly": False,
                    "reason": "undecodable_image_in_reflow_group",
                }
            )
            continue
        diffs.append(
            _make(
                "graphic",
                "high",
                0.88,
                True,
                lp["pageNumber"],
                default_new_page["pageNumber"],
                f"图片 {l_img.get('width')}x{l_img.get('height')}",
                "",
                l_img["bbox"],
                None,
                _page_size(lp),
                _page_size(default_new_page),
                "pymupdf-image",
                {"kind": "missing_image", "sha256": l_img.get("sha256"), "reflowGroup": True},
            )
        )
    for j, (rp, r_img) in enumerate(right_entries):
        if j in used_right:
            continue
        if not r_img.get("sha256"):
            rp.setdefault("uninspectedImageRegions", []).append(
                {
                    "page": default_old_page["pageNumber"],
                    "newPage": rp["pageNumber"],
                    "bbox": r_img.get("bbox"),
                    "maskOnly": False,
                    "reason": "undecodable_image_in_reflow_group",
                }
            )
            continue
        diffs.append(
            _make(
                "graphic",
                "high",
                0.88,
                True,
                default_old_page["pageNumber"],
                rp["pageNumber"],
                "",
                f"图片 {r_img.get('width')}x{r_img.get('height')}",
                None,
                r_img["bbox"],
                _page_size(default_old_page),
                _page_size(rp),
                "pymupdf-image",
                {"kind": "added_image", "sha256": r_img.get("sha256"), "reflowGroup": True},
            )
        )
    return diffs


def _checkbox_anchor_text(page: dict[str, Any], square: list[float]) -> str:
    """Find option label text adjacent to a vector checkbox square (for reflow matching)."""
    sx0, sy0, sx1, sy1 = float(square[0]), float(square[1]), float(square[2]), float(square[3])
    cy = (sy0 + sy1) * 0.5
    candidates: list[tuple[float, str]] = []
    for blk in page.get("blocks") or []:
        spans = blk.get("spans") or []
        if spans:
            for sp in spans:
                sb = sp.get("bbox")
                txt = str(sp.get("text") or "").strip()
                if not sb or len(sb) < 4 or not txt:
                    continue
                scy = (float(sb[1]) + float(sb[3])) * 0.5
                if abs(scy - cy) > 12.0:
                    continue
                dx = float(sb[0]) - sx1
                if -4.0 <= dx <= 220.0:
                    candidates.append((max(0.0, dx), txt))
        else:
            bb = blk.get("bbox")
            txt = str(blk.get("text") or "").strip()
            if not bb or len(bb) < 4 or not txt:
                continue
            bcy = (float(bb[1]) + float(bb[3])) * 0.5
            if abs(bcy - cy) <= 14.0 and float(bb[0]) >= sx1 - 4.0 and float(bb[0]) <= sx1 + 220.0:
                candidates.append((max(0.0, float(bb[0]) - sx1), txt))
    if not candidates:
        return ""
    candidates.sort(key=lambda item: item[0])
    return _compact_norm("".join(item[1] for item in candidates[:3]))[:48]


def _diff_group_vector_checkboxes(
    old_group: list[dict[str, Any]],
    new_group: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], set[int], set[int]]:
    """AUD-P0-02: Compare vector checkbox states across reflow groups using adjacent option text anchors."""

    def _extract_group_boxes(group: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for pg in group:
            drawings = list(pg.get("drawings") or [])
            squares = _checkbox_squares(drawings)
            for sq in squares:
                inner_ids = {
                    id(item)
                    for item in drawings
                    if item.get("bbox") and _drawing_inside(sq, list(item["bbox"]))
                }
                checked = bool(inner_ids)
                anchor = _checkbox_anchor_text(pg, sq)
                out.append(
                    {
                        "page": pg,
                        "bbox": sq,
                        "checked": checked,
                        "anchor": anchor,
                        "innerIds": inner_ids,
                    }
                )
        return out

    old_boxes = _extract_group_boxes(old_group)
    new_boxes = _extract_group_boxes(new_group)
    if not old_boxes and not new_boxes:
        return [], set(), set()

    used_new: set[int] = set()
    diffs: list[dict[str, Any]] = []
    consumed_old_ids: set[int] = set()
    consumed_new_ids: set[int] = set()

    for ob in old_boxes:
        best_j = None
        best_sim = 0.0
        for j, nb in enumerate(new_boxes):
            if j in used_new:
                continue
            if ob["anchor"] and nb["anchor"]:
                sim = difflib.SequenceMatcher(None, ob["anchor"], nb["anchor"], autojunk=False).ratio()
                if sim >= 0.72 and sim > best_sim:
                    best_sim = sim
                    best_j = j
            elif not ob["anchor"] and not nb["anchor"] and len(old_boxes) == 1 and len(new_boxes) == 1:
                best_j = j
                best_sim = 0.75
        if best_j is None:
            continue
        used_new.add(best_j)
        nb = new_boxes[best_j]
        consumed_old_ids.update(ob["innerIds"])
        consumed_new_ids.update(nb["innerIds"])
        if ob["checked"] != nb["checked"]:
            diffs.append(
                _make(
                    "business_content",
                    "high",
                    0.91,
                    True,
                    ob["page"]["pageNumber"],
                    nb["page"]["pageNumber"],
                    f"{'勾选' if ob['checked'] else '未勾选'} {ob['anchor'][:24]}".strip(),
                    f"{'勾选' if nb['checked'] else '未勾选'} {nb['anchor'][:24]}".strip(),
                    ob["bbox"],
                    nb["bbox"],
                    _page_size(ob["page"]),
                    _page_size(nb["page"]),
                    "pymupdf-vector-checkbox",
                    {
                        "kind": "checkbox_state_changed",
                        "oldChecked": ob["checked"],
                        "newChecked": nb["checked"],
                        "anchorText": ob["anchor"],
                        "reflowGroup": True,
                    },
                )
            )
    return diffs, consumed_old_ids, consumed_new_ids


def _cluster_page_stamps(page: dict[str, Any]) -> list[dict[str, Any]]:
    """Cluster concentric/overlapping red stamp drawings on a page into structured stamp units."""
    all_drawings = list(page.get("drawings") or [])
    red_outer = _red_stamp_drawings(all_drawings)
    if not red_outer:
        return []
    clusters: list[dict[str, Any]] = []
    for item in red_outer:
        bb = [float(v) for v in item["bbox"][:4]]
        cx = (bb[0] + bb[2]) * 0.5
        cy = (bb[1] + bb[3]) * 0.5
        w = bb[2] - bb[0]
        h = bb[3] - bb[1]
        merged = None
        for cl in clusters:
            cb = cl["bbox"]
            ccx = (cb[0] + cb[2]) * 0.5
            ccy = (cb[1] + cb[3]) * 0.5
            rad = max(cb[2] - cb[0], cb[3] - cb[1], w, h) * 0.55
            if abs(cx - ccx) <= rad and abs(cy - ccy) <= rad:
                merged = cl
                break
        if merged is None:
            clusters.append(
                {
                    "page": page,
                    "bbox": list(bb),
                    "members": [item],
                    "memberIds": {id(item)},
                }
            )
        else:
            cb = merged["bbox"]
            merged["bbox"] = [min(cb[0], bb[0]), min(cb[1], bb[1]), max(cb[2], bb[2]), max(cb[3], bb[3])]
            merged["members"].append(item)
            merged["memberIds"].add(id(item))

    # Attach smaller inner red vector shapes (inner star, inner ring, inner bar) inside each stamp cluster
    for cl in clusters:
        cb = cl["bbox"]
        inner_sigs: list[tuple[float, float, bool, bool]] = []
        for item in all_drawings:
            if not (_is_stamp_red(str(item.get("stroke") or "")) or _is_stamp_red(str(item.get("fill") or ""))):
                continue
            ib = item.get("bbox")
            if not ib or len(ib) < 4:
                continue
            icx = (float(ib[0]) + float(ib[2])) * 0.5
            icy = (float(ib[1]) + float(ib[3])) * 0.5
            if cb[0] - 2.0 <= icx <= cb[2] + 2.0 and cb[1] - 2.0 <= icy <= cb[3] + 2.0:
                cl["memberIds"].add(id(item))
                iw = round(float(ib[2]) - float(ib[0]), 1)
                ih = round(float(ib[3]) - float(ib[1]), 1)
                inner_sigs.append((iw, ih, bool(item.get("fill")), bool(item.get("stroke"))))
        inner_sigs.sort()
        cl["innerSignature"] = inner_sigs
    return clusters


def _diff_group_stamps(
    old_group: list[dict[str, Any]],
    new_group: list[dict[str, Any]],
    *,
    old_session: Any = None,
    new_session: Any = None,
) -> tuple[list[dict[str, Any]], set[int], set[int]]:
    """AUD-P0-02: Compare clustered red stamps across reflow groups using inner structure + optional 144 DPI clip render."""
    left_clusters = [cl for pg in old_group for cl in _cluster_page_stamps(pg)]
    right_clusters = [cl for pg in new_group for cl in _cluster_page_stamps(pg)]
    left_member_ids: set[int] = set().union(*(cl["memberIds"] for cl in left_clusters)) if left_clusters else set()
    right_member_ids: set[int] = set().union(*(cl["memberIds"] for cl in right_clusters)) if right_clusters else set()
    if not left_clusters and not right_clusters:
        return [], left_member_ids, right_member_ids

    default_old_page = old_group[0]
    default_new_page = new_group[0]
    used_right: set[int] = set()
    diffs: list[dict[str, Any]] = []

    for l_cl in left_clusters:
        lp = l_cl["page"]
        lb = l_cl["bbox"]
        lw, lh = float(lb[2]) - float(lb[0]), float(lb[3]) - float(lb[1])
        match = None
        for idx, r_cl in enumerate(right_clusters):
            if idx in used_right:
                continue
            rb = r_cl["bbox"]
            rw, rh = float(rb[2]) - float(rb[0]), float(rb[3]) - float(rb[1])
            if abs(lw - rw) <= max(6.0, 0.25 * max(lw, rw)) and abs(lh - rh) <= max(6.0, 0.25 * max(lh, rh)):
                match = idx
                break
        if match is None:
            diffs.append(
                _make(
                    "graphic",
                    "high",
                    0.9,
                    True,
                    lp["pageNumber"],
                    default_new_page["pageNumber"],
                    "红色印章",
                    "",
                    lb,
                    None,
                    _page_size(lp),
                    _page_size(default_new_page),
                    "pymupdf-stamp",
                    {"kind": "stamp_missing", "stampColor": "red", "reflowGroup": True},
                )
            )
            continue

        used_right.add(match)
        r_cl = right_clusters[match]
        rp = r_cl["page"]
        rb = r_cl["bbox"]
        # Check concentric inner vector signature (inner stars/rings/bars/fills)
        inner_struct_diff = len(l_cl["innerSignature"]) != len(r_cl["innerSignature"])
        if not inner_struct_diff:
            for (lw_i, lh_i, lf_i, ls_i), (rw_i, rh_i, rf_i, rs_i) in zip(
                l_cl["innerSignature"], r_cl["innerSignature"]
            ):
                if lf_i != rf_i or ls_i != rs_i or abs(lw_i - rw_i) > 3.0 or abs(lh_i - rh_i) > 3.0:
                    inner_struct_diff = True
                    break

        visual_metrics: dict[str, Any] | None = None
        visual_diff = False
        if old_session is not None and new_session is not None:
            try:
                from app.services.pdf_compare.semantic_roi_visual import compare_roi_rgb_pair

                l_pad = [max(0.0, lb[0] - 4.0), max(0.0, lb[1] - 4.0), lb[2] + 4.0, lb[3] + 4.0]
                r_pad = [max(0.0, rb[0] - 4.0), max(0.0, rb[1] - 4.0), rb[2] + 4.0, rb[3] + 4.0]
                l_bgr, _ = old_session.render_clip(int(lp["pageNumber"]), l_pad, dpi=144)
                r_bgr, _ = new_session.render_clip(int(rp["pageNumber"]), r_pad, dpi=144)
                l_rgb = cv2.cvtColor(l_bgr, cv2.COLOR_BGR2RGB) if l_bgr.size else l_bgr
                r_rgb = cv2.cvtColor(r_bgr, cv2.COLOR_BGR2RGB) if r_bgr.size else r_bgr
                visual_metrics = compare_roi_rgb_pair(l_rgb, r_rgb, roi_kind="stamp")
                visual_diff = bool(visual_metrics.get("ok") and visual_metrics.get("different"))
            except Exception:
                visual_metrics = None

        if inner_struct_diff or visual_diff:
            ev: dict[str, Any] = {
                "kind": "stamp_content_changed",
                "stampColor": "red",
                "reflowGroup": True,
                "oldSubShapes": len(l_cl["innerSignature"]),
                "newSubShapes": len(r_cl["innerSignature"]),
                "innerStructDiff": inner_struct_diff,
                "visualRoiDiff": visual_diff,
            }
            if visual_metrics and visual_metrics.get("ok"):
                ev["ssim"] = visual_metrics.get("ssim")
                ev["ncc"] = visual_metrics.get("ncc")
            diffs.append(
                _make(
                    "graphic",
                    "high",
                    0.92,
                    True,
                    lp["pageNumber"],
                    rp["pageNumber"],
                    f"红色印章（{len(l_cl['innerSignature'])} 组成路径）",
                    f"红色印章内容变更（{len(r_cl['innerSignature'])} 组成路径）",
                    lb,
                    rb,
                    _page_size(lp),
                    _page_size(rp),
                    "pymupdf-stamp",
                    ev,
                )
            )

    for idx, r_cl in enumerate(right_clusters):
        if idx in used_right:
            continue
        rp = r_cl["page"]
        diffs.append(
            _make(
                "graphic",
                "high",
                0.9,
                True,
                default_old_page["pageNumber"],
                rp["pageNumber"],
                "",
                "红色印章",
                None,
                r_cl["bbox"],
                _page_size(default_old_page),
                _page_size(rp),
                "pymupdf-stamp",
                {"kind": "stamp_added", "stampColor": "red", "reflowGroup": True},
            )
        )
    return diffs, left_member_ids, right_member_ids


def _filter_page_drawings_for_diff(
    page: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (remaining_drawings, text_highlight_shadings) after stripping table grid lines, harmless white table-cell fills, and text-highlight shadings."""
    raw = list(page.get("drawings") or [])
    if not raw:
        return [], []
    _, occluding_indices = _detect_page_vector_occlusions(page)
    border_regions = list(page.get("tables") or []) + list(page.get("singleRowTableRegions") or [])
    shadings, shading_indices = _extract_text_highlight_shadings(
        page,
        border_regions,
        occluding_indices=occluding_indices,
    )
    thin_idx = _build_thin_segment_grid(raw) if border_regions else None
    remaining: list[dict[str, Any]] = []
    for idx, item in enumerate(raw):
        if idx in shading_indices or idx in occluding_indices:
            continue
        if border_regions and _inside_tables(item["bbox"], border_regions):
            # AUD-P0-01: White fills are only filtered when NOT occluding text (already excluded above if occluding)
            if _is_white_or_invisible_fill(item):
                continue
            if _is_table_grid_line(
                item,
                tables=border_regions,
                all_drawings=raw,
                thin_index=thin_idx,
                item_idx=idx,
            ):
                continue
        elif _is_white_or_invisible_fill(item):
            # Harmless white background drawn BEFORE text (not in occluding_indices) is non-visible background noise
            continue
        remaining.append(item)
    return remaining, shadings


def _diff_group_drawings(
    old_group: list[dict[str, Any]],
    new_group: list[dict[str, Any]],
    old_remaining: list[tuple[dict[str, Any], dict[str, Any]]],
    new_remaining: list[tuple[dict[str, Any], dict[str, Any]]],
) -> list[dict[str, Any]]:
    """AUD-P0-02: Match non-table, non-shading, non-stamp vector drawings across reflow pages with style/dash/opacity/size sensitivity."""
    if not old_remaining and not new_remaining:
        return []
    default_old_page = old_group[0]
    default_new_page = new_group[0]
    if len(old_remaining) > 80 or len(new_remaining) > 80:
        count_delta = abs(len(old_remaining) - len(new_remaining))
        if count_delta <= max(3, int(0.05 * max(len(old_remaining), len(new_remaining), 1))):
            return []
        o_boxes = [item["bbox"] for _p, item in old_remaining if item.get("bbox")]
        n_boxes = [item["bbox"] for _p, item in new_remaining if item.get("bbox")]
        return [
            _make(
                "graphic",
                "medium",
                0.78,
                True,
                default_old_page["pageNumber"],
                default_new_page["pageNumber"],
                f"矢量对象 {len(old_remaining)} 个",
                f"矢量对象 {len(new_remaining)} 个",
                _union(o_boxes),
                _union(n_boxes),
                _page_size(default_old_page),
                _page_size(default_new_page),
                "pymupdf-drawing-dense",
                {
                    "kind": "dense_drawing_mismatch",
                    "oldCount": len(old_remaining),
                    "newCount": len(new_remaining),
                    "reflowGroup": True,
                },
            )
        ]

    used_right: set[int] = set()
    missing_idx: list[int] = []
    style_diffs: list[dict[str, Any]] = []

    for i, (lp, l_item) in enumerate(old_remaining):
        lb = l_item["bbox"]
        lw, lh = float(lb[2]) - float(lb[0]), float(lb[3]) - float(lb[1])
        l_stroke = _quantize_color(str(l_item.get("stroke") or ""))
        l_fill = _quantize_color(str(l_item.get("fill") or ""))
        l_type = str(l_item.get("type") or "")
        l_w = float(l_item.get("width") or 0.0)
        l_dash = str(l_item.get("dashes") or "").strip()
        l_fop = float(l_item.get("fillOpacity", 1.0))
        l_sop = float(l_item.get("strokeOpacity", 1.0))
        l_items = int(l_item.get("items") or 0)

        exact_match = None
        style_match = None
        for j, (_rp, r_item) in enumerate(new_remaining):
            if j in used_right:
                continue
            if str(r_item.get("type") or "") != l_type:
                continue
            if _quantize_color(str(r_item.get("stroke") or "")) != l_stroke:
                continue
            if _quantize_color(str(r_item.get("fill") or "")) != l_fill:
                continue
            rb = r_item["bbox"]
            rw, rh = float(rb[2]) - float(rb[0]), float(rb[3]) - float(rb[1])
            if not (
                abs(lw - rw) <= max(6.0, 0.2 * max(lw, rw))
                and abs(lh - rh) <= max(6.0, 0.2 * max(lh, rh))
            ):
                continue
            r_w = float(r_item.get("width") or 0.0)
            r_dash = str(r_item.get("dashes") or "").strip()
            r_fop = float(r_item.get("fillOpacity", 1.0))
            r_sop = float(r_item.get("strokeOpacity", 1.0))
            r_items = int(r_item.get("items") or 0)
            same_style = (
                abs(l_w - r_w) <= 0.45
                and l_dash == r_dash
                and abs(l_fop - r_fop) <= 0.15
                and abs(l_sop - r_sop) <= 0.15
                and abs(l_items - r_items) <= max(2, int(0.25 * max(l_items, r_items, 1)))
            )
            if same_style:
                exact_match = j
                break
            if style_match is None:
                style_match = j

        if exact_match is not None:
            used_right.add(exact_match)
        elif style_match is not None:
            used_right.add(style_match)
            rp, r_item = new_remaining[style_match]
            changed = []
            if abs(l_w - float(r_item.get("width") or 0.0)) > 0.45:
                changed.append("width")
            if l_dash != str(r_item.get("dashes") or "").strip():
                changed.append("dashes")
            if abs(l_fop - float(r_item.get("fillOpacity", 1.0))) > 0.15 or abs(l_sop - float(r_item.get("strokeOpacity", 1.0))) > 0.15:
                changed.append("opacity")
            if abs(l_items - int(r_item.get("items") or 0)) > max(2, int(0.25 * max(l_items, int(r_item.get("items") or 0), 1))):
                changed.append("geometry")
            style_diffs.append(
                _make(
                    "graphic",
                    "medium",
                    0.85,
                    True,
                    lp["pageNumber"],
                    rp["pageNumber"],
                    f"矢量样式 w={l_w} dash={l_dash or 'solid'} op={l_fop}/{l_sop}",
                    f"矢量样式 w={r_item.get('width')} dash={str(r_item.get('dashes') or '').strip() or 'solid'} op={r_item.get('fillOpacity', 1.0)}/{r_item.get('strokeOpacity', 1.0)}",
                    lb,
                    r_item["bbox"],
                    _page_size(lp),
                    _page_size(rp),
                    "pymupdf-drawing",
                    {"kind": "drawing_attr", "changed": changed, "reflowGroup": True},
                )
            )
        else:
            missing_idx.append(i)

    added_idx = [j for j in range(len(new_remaining)) if j not in used_right]
    diffs: list[dict[str, Any]] = list(style_diffs)
    for i in missing_idx[:40]:
        lp, item = old_remaining[i]
        lb = item["bbox"]
        # AUD-P0-02: Preserve non-decorative small symbols >= 3.0pt (was 8.0pt)
        if max(float(lb[2]) - float(lb[0]), float(lb[3]) - float(lb[1])) < 3.0:
            continue
        diffs.append(
            _make(
                "graphic",
                "medium",
                0.8,
                True,
                lp["pageNumber"],
                default_new_page["pageNumber"],
                f"矢量 {item.get('type') or 'path'} w={item.get('width')}",
                "",
                lb,
                None,
                _page_size(lp),
                _page_size(default_new_page),
                "pymupdf-drawing",
                {
                    "kind": "missing_drawing",
                    "stroke": item.get("stroke"),
                    "fill": item.get("fill"),
                    "width": item.get("width"),
                    "reflowGroup": True,
                },
            )
        )
    for j in added_idx[:40]:
        rp, item = new_remaining[j]
        rb = item["bbox"]
        if max(float(rb[2]) - float(rb[0]), float(rb[3]) - float(rb[1])) < 3.0:
            continue
        diffs.append(
            _make(
                "graphic",
                "medium",
                0.8,
                True,
                default_old_page["pageNumber"],
                rp["pageNumber"],
                "",
                f"矢量 {item.get('type') or 'path'} w={item.get('width')}",
                None,
                rb,
                _page_size(default_old_page),
                _page_size(rp),
                "pymupdf-drawing",
                {
                    "kind": "added_drawing",
                    "stroke": item.get("stroke"),
                    "fill": item.get("fill"),
                    "width": item.get("width"),
                    "reflowGroup": True,
                },
            )
        )
    return diffs


def diff_graphics_with_audit(
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
    *,
    old_session: Any = None,
    new_session: Any = None,
    strict_mode: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Run rendering-aware graphic/vector/stamp/image diffing and return honest capability receipts."""
    old_map = {int(page["pageNumber"]): page for page in old_pages}
    new_map = {int(page["pageNumber"]): page for page in new_pages}
    diffs: list[dict[str, Any]] = []

    reflow_group_count = 0
    stamps_present = False
    stamp_inspected_old: set[int] = set()
    stamp_inspected_new: set[int] = set()
    stamp_present_old: set[int] = set()
    stamp_present_new: set[int] = set()
    missing_vector_caps: list[str] = []
    missing_stamp_caps: list[str] = []
    missing_image_caps: list[str] = []

    for pg in old_pages:
        if _red_stamp_drawings(list(pg.get("drawings") or [])):
            stamps_present = True
            stamp_present_old.add(int(pg["pageNumber"]))
    for pg in new_pages:
        if _red_stamp_drawings(list(pg.get("drawings") or [])):
            stamps_present = True
            stamp_present_new.add(int(pg["pageNumber"]))

    for pair in pairs:
        rel = str(pair.get("relation") or "")
        if rel == "one_to_one" and pair.get("confident"):
            old_page = old_map[pair["oldPage"]]
            new_page = new_map[pair["newPage"]]
            stamp_inspected_old.add(int(pair["oldPage"]))
            stamp_inspected_new.add(int(pair["newPage"]))
            bands = None if strict_mode else compute_page_anchor_bands(old_page, new_page)
            diffs.extend(_diff_group_vector_occlusions([old_page], [new_page]))
            diffs.extend(_diff_page_drawings(old_page, new_page, anchor_bands=bands))
            diffs.extend(_diff_page_images(old_page, new_page, anchor_bands=bands, strict_mode=strict_mode))
            checkbox_diffs, _, _ = _diff_vector_checkboxes(old_page, new_page)
            diffs.extend(checkbox_diffs)
            diffs.extend(_diff_page_stamps(old_page, new_page))
            stamp_diff = _diff_vector_stamp(old_page, new_page)
            if stamp_diff is not None:
                diffs.append(stamp_diff)
        elif rel in {"split_candidate", "merge_candidate", "nm_reflow_group"}:
            old_pnos = [int(p) for p in (pair.get("oldPages") or ([pair["oldPage"]] if pair.get("oldPage") is not None else []))]
            new_pnos = [int(p) for p in (pair.get("newPages") or ([pair["newPage"]] if pair.get("newPage") is not None else []))]
            old_group = [old_map[p] for p in old_pnos if p in old_map]
            new_group = [new_map[p] for p in new_pnos if p in new_map]
            if not old_group or not new_group:
                continue
            reflow_group_count += 1
            stamp_inspected_old.update(old_pnos)
            stamp_inspected_new.update(new_pnos)
            # AUD-P0-01: Rendering-order vector occlusion check on reflow groups
            diffs.extend(_diff_group_vector_occlusions(old_group, new_group))
            diffs.extend(_diff_group_images(old_group, new_group))
            stamp_diffs, old_stamp_ids, new_stamp_ids = _diff_group_stamps(
                old_group,
                new_group,
                old_session=old_session,
                new_session=new_session,
            )
            diffs.extend(stamp_diffs)
            cb_diffs, old_cb_ids, new_cb_ids = _diff_group_vector_checkboxes(old_group, new_group)
            diffs.extend(cb_diffs)

            old_rem: list[tuple[dict[str, Any], dict[str, Any]]] = []
            new_rem: list[tuple[dict[str, Any], dict[str, Any]]] = []
            old_shadings: list[dict[str, Any]] = []
            new_shadings: list[dict[str, Any]] = []
            for pg in old_group:
                rem, sh = _filter_page_drawings_for_diff(pg)
                old_rem.extend(
                    (pg, item)
                    for item in rem
                    if id(item) not in old_stamp_ids and id(item) not in old_cb_ids
                )
                old_shadings.extend(sh)
            for pg in new_group:
                rem, sh = _filter_page_drawings_for_diff(pg)
                new_rem.extend(
                    (pg, item)
                    for item in rem
                    if id(item) not in new_stamp_ids and id(item) not in new_cb_ids
                )
                new_shadings.extend(sh)
            diffs.extend(_diff_text_highlight_shadings(old_group, new_group, old_shadings, new_shadings))
            diffs.extend(_diff_group_drawings(old_group, new_group, old_rem, new_rem))

    if reflow_group_count > 0:
        # Honest Phase 2 receipt: reflow groups now verify z-order occlusions, semantic-anchored
        # checkboxes, style/dash/opacity/small-symbol drawings, and concentric/clip stamps,
        # while 1:1 absolute page-coordinate vector/stamp/image alignment remains N/A across reflow.
        missing_vector_caps.append("reflow_1to1_spatial_vector_layout")
        if stamps_present:
            if old_session is None or new_session is None:
                missing_stamp_caps.append("reflow_stamp_local_clip_render")
            missing_stamp_caps.append("reflow_1to1_stamp_position")
        if any(pg.get("imageCount") for pg in old_pages + new_pages):
            missing_image_caps.append("reflow_image_position_and_crop_alignment")

    audit = {
        "reflowGroupCount": reflow_group_count,
        "stampsPresent": stamps_present,
        "stampPresentOldPages": sorted(stamp_present_old),
        "stampPresentNewPages": sorted(stamp_present_new),
        "stampInspectedOldPages": sorted(stamp_inspected_old),
        "stampInspectedNewPages": sorted(stamp_inspected_new),
        "missingVectorCapabilities": sorted(set(missing_vector_caps)),
        "missingStampCapabilities": sorted(set(missing_stamp_caps)),
        "missingImageCapabilities": sorted(set(missing_image_caps)),
    }
    return diffs, audit


def diff_graphics(
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    diffs, _audit = diff_graphics_with_audit(old_pages, new_pages, pairs)
    return diffs


def _inside_tables(bbox: list[float], tables: list[dict[str, Any]]) -> bool:
    if not tables:
        return False
    cx = (bbox[0] + bbox[2]) / 2.0
    cy = (bbox[1] + bbox[3]) / 2.0
    for table in tables:
        tb = table.get("bbox")
        if not tb or len(tb) < 4:
            continue
        if tb[0] - 3.0 <= cx <= tb[2] + 3.0 and tb[1] - 3.0 <= cy <= tb[3] + 3.0:
            return True
    return False


def _is_achromatic_color(color_str: str, max_chroma: float = 0.15) -> bool:
    raw = str(color_str or "").strip()
    if not raw:
        return True
    try:
        parts = [float(p) for p in raw.split(",") if p]
    except ValueError:
        return False
    if len(parts) >= 3:
        return (max(parts[:3]) - min(parts[:3])) < max_chroma
    return True


def _is_thin_neutral_segment(item: dict[str, Any]) -> bool:
    bbox = item.get("bbox")
    if not bbox or len(bbox) < 4:
        return False
    width = float(item.get("width") or 0.0)
    n_items = int(item.get("items") or 0)
    fill_str = str(item.get("fill") or "").strip()
    stroke_str = str(item.get("stroke") or "").strip()
    if width > 1.8 or n_items > 2:
        return False
    if not fill_str:
        return _is_achromatic_color(stroke_str, 0.25)
    # Word filled-rectangle table border candidate: thin axis-aligned high-aspect-ratio neutral bar
    if not _is_achromatic_color(fill_str, 0.15) or not _is_achromatic_color(stroke_str, 0.15):
        return False
    bw = max(0.0, float(bbox[2]) - float(bbox[0]))
    bh = max(0.0, float(bbox[3]) - float(bbox[1]))
    thickness = min(bw, bh)
    length = max(bw, bh)
    return thickness <= 1.8 and length >= 6.0 and (length / max(thickness, 0.05)) >= 8.0


_GRID_BUCKET_PT = 16.0


def _build_thin_segment_grid(
    all_drawings: list[dict[str, Any]],
) -> tuple[list[tuple[int, float, float, float, float]], dict[int, list[int]]]:
    """Precompute thin neutral segment bboxes and a Y-band spatial index for O(1) neighbor lookup."""
    entries: list[tuple[int, float, float, float, float]] = []
    y_buckets: dict[int, list[int]] = {}
    for idx, item in enumerate(all_drawings):
        if not _is_thin_neutral_segment(item):
            continue
        bb = item.get("bbox")
        if not bb or len(bb) < 4:
            continue
        x0, y0, x1, y1 = float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3])
        entry_idx = len(entries)
        entries.append((idx, x0, y0, x1, y1))
        b0 = int(y0 // _GRID_BUCKET_PT)
        b1 = int(y1 // _GRID_BUCKET_PT)
        # Cap vertical span buckets for tall vertical grid lines
        for b in range(b0, min(b1, b0 + 80) + 1):
            y_buckets.setdefault(b, []).append(entry_idx)
    return entries, y_buckets


def _has_table_grid_context(
    item: dict[str, Any],
    *,
    tables: list[dict[str, Any]],
    all_drawings: list[dict[str, Any]],
    item_idx: int | None = None,
    spatial_grid: tuple[list[tuple[int, float, float, float, float]], dict[int, list[int]]] | None = None,
) -> bool:
    bbox = item.get("bbox")
    if not bbox or len(bbox) < 4:
        return False
    in_table = _inside_tables(bbox, tables)
    # Count neighboring thin neutral segments that form corners/parallel grid lines
    ix0, iy0, ix1, iy1 = float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])
    tol = 6.0
    neighbors = 0
    if spatial_grid is not None:
        entries, y_buckets = spatial_grid
        b0 = int((iy0 - tol) // _GRID_BUCKET_PT)
        b1 = int((iy1 + tol) // _GRID_BUCKET_PT)
        seen_e: set[int] = set()
        for b in range(b0, min(b1, b0 + 80) + 1):
            for e_idx in y_buckets.get(b) or ():
                if e_idx in seen_e:
                    continue
                seen_e.add(e_idx)
                o_idx, ox0, oy0, ox1, oy1 = entries[e_idx]
                if o_idx == item_idx or all_drawings[o_idx] is item:
                    continue
                if (ox1 + tol >= ix0 and ix1 + tol >= ox0) and (oy1 + tol >= iy0 and iy1 + tol >= oy0):
                    neighbors += 1
                    if neighbors >= 2:
                        return True
        return in_table and neighbors >= 1

    for other in all_drawings:
        if other is item:
            continue
        ob = other.get("bbox")
        if not ob or len(ob) < 4:
            continue
        if not _is_thin_neutral_segment(other):
            continue
        ox0, oy0, ox1, oy1 = float(ob[0]), float(ob[1]), float(ob[2]), float(ob[3])
        if (ox1 + tol >= ix0 and ix1 + tol >= ox0) and (oy1 + tol >= iy0 and iy1 + tol >= oy0):
            neighbors += 1
            if neighbors >= 2:
                return True
    return in_table and neighbors >= 1


def _is_table_grid_line(
    item: dict[str, Any],
    *,
    tables: list[dict[str, Any]] | None = None,
    all_drawings: list[dict[str, Any]] | None = None,
    thin_index: tuple[list[tuple[int, float, float, float, float]], dict[int, list[int]]] | None = None,
    item_idx: int = -1,
) -> bool:
    """过滤描边细格线及 Word 细长中性填充矩形表框，完整保留印章、彩色警示框、图文块等有意义矢量图形。"""
    width = float(item.get("width") or 0.0)
    n_items = int(item.get("items") or 0)
    fill_str = str(item.get("fill") or "").strip()
    if width > 1.8 or n_items > 2:
        return False
    if not fill_str:
        stroke_str = str(item.get("stroke") or "").strip()
        return _is_achromatic_color(stroke_str, 0.25)

    # A1-3: Word-exported tables often use thin filled black/gray rectangles (`type='f'`, `h~0.48pt`).
    if str(item.get("type") or "").strip().lower() not in {"", "f", "fs", "re"}:
        return False
    if not _is_thin_neutral_segment(item):
        return False
    if tables is not None or all_drawings is not None or thin_index is not None:
        return _has_table_grid_context(
            item,
            tables=tables or [],
            all_drawings=all_drawings or [],
            spatial_grid=thin_index,
            item_idx=item_idx,
        )
    return True


def _diff_page_drawings(
    old_page: dict[str, Any],
    new_page: dict[str, Any],
    *,
    anchor_bands: list[dict[str, float]] | None = None,
) -> list[dict[str, Any]]:
    # 过滤表内中性细格线、纯白单元格底纹填充、已由专项通道核验的红色印章及正文底纹标注，
    # 完整保留徽标、彩色警示框、粗填充块等真实矢量图形变化。
    left, old_shadings = _filter_page_drawings_for_diff(old_page)
    right, new_shadings = _filter_page_drawings_for_diff(new_page)
    shading_diffs = _diff_text_highlight_shadings([old_page], [new_page], old_shadings, new_shadings)
    if not left and not right:
        return shading_diffs
    # Dense vector pages: region summary instead of thousands of path diffs.
    if len(left) > 80 or len(right) > 80:
        return shading_diffs + _dense_drawing_diff(old_page, new_page, left, right)
    old_size = _page_size(old_page)
    new_size = _page_size(new_page)
    pairs, missing, added = _match_by_iou(
        left,
        right,
        0.4,
        old_size=old_size,
        new_size=new_size,
        anchor_bands=anchor_bands,
    )
    diffs: list[dict[str, Any]] = list(shading_diffs)
    _max_drawing_items = 40
    for index in missing[:_max_drawing_items]:
        item = left[index]
        diffs.append(
            _make(
                "graphic",
                "medium",
                0.8,
                True,
                old_page["pageNumber"],
                new_page["pageNumber"],
                f"矢量 {item.get('type') or 'path'} w={item.get('width')}",
                "",
                item["bbox"],
                None,
                old_size,
                new_size,
                "pymupdf-drawing",
                {"kind": "missing_drawing", "stroke": item.get("stroke"), "fill": item.get("fill"), "width": item.get("width")},
            )
        )
    if len(missing) > _max_drawing_items:
        rest_boxes = [left[idx]["bbox"] for idx in missing[_max_drawing_items:]]
        diffs.append(
            _make(
                "graphic",
                "high",
                0.82,
                True,
                old_page["pageNumber"],
                new_page["pageNumber"],
                f"另有 {len(missing) - _max_drawing_items} 处缺失矢量对象（共 {len(missing)} 处，已截断展示）",
                "",
                _union(rest_boxes),
                None,
                old_size,
                new_size,
                "pymupdf-drawing",
                {
                    "kind": "missing_drawing_truncated",
                    "truncated": True,
                    "shownCount": _max_drawing_items,
                    "totalCount": len(missing),
                    "omittedCount": len(missing) - _max_drawing_items,
                },
            )
        )
    for index in added[:_max_drawing_items]:
        item = right[index]
        diffs.append(
            _make(
                "graphic",
                "medium",
                0.8,
                True,
                old_page["pageNumber"],
                new_page["pageNumber"],
                "",
                f"矢量 {item.get('type') or 'path'} w={item.get('width')}",
                None,
                item["bbox"],
                old_size,
                new_size,
                "pymupdf-drawing",
                {"kind": "added_drawing", "stroke": item.get("stroke"), "fill": item.get("fill"), "width": item.get("width")},
            )
        )
    if len(added) > _max_drawing_items:
        rest_boxes = [right[idx]["bbox"] for idx in added[_max_drawing_items:]]
        diffs.append(
            _make(
                "graphic",
                "high",
                0.82,
                True,
                old_page["pageNumber"],
                new_page["pageNumber"],
                "",
                f"另有 {len(added) - _max_drawing_items} 处新增矢量对象（共 {len(added)} 处，已截断展示）",
                None,
                _union(rest_boxes),
                old_size,
                new_size,
                "pymupdf-drawing",
                {
                    "kind": "added_drawing_truncated",
                    "truncated": True,
                    "shownCount": _max_drawing_items,
                    "totalCount": len(added),
                    "omittedCount": len(added) - _max_drawing_items,
                },
            )
        )
    for i, j in pairs:
        left_item = left[i]
        right_item = right[j]
        changed = []
        if left_item.get("stroke") != right_item.get("stroke"):
            changed.append("stroke")
        if left_item.get("fill") != right_item.get("fill"):
            changed.append("fill")
        if abs(float(left_item.get("width") or 0) - float(right_item.get("width") or 0)) > 0.15:
            changed.append("width")
        if not changed:
            continue
        diffs.append(
            _make(
                "graphic",
                "medium",
                0.86,
                True,
                old_page["pageNumber"],
                new_page["pageNumber"],
                f"stroke={left_item.get('stroke')} fill={left_item.get('fill')} w={left_item.get('width')}",
                f"stroke={right_item.get('stroke')} fill={right_item.get('fill')} w={right_item.get('width')}",
                left_item["bbox"],
                right_item["bbox"],
                old_size,
                new_size,
                "pymupdf-drawing",
                {"kind": "drawing_attr", "changed": changed},
            )
        )
    return diffs


_LARGE_PAGE_IMAGE_RATIO = 0.45


def _box_area_ratio(bbox: list[float] | None, page_size: tuple[float, float]) -> float:
    if not bbox or len(bbox) < 4:
        return 0.0
    pw, ph = float(page_size[0] or 0.0), float(page_size[1] or 0.0)
    if pw <= 0.0 or ph <= 0.0:
        return 0.0
    x0 = max(0.0, min(pw, float(bbox[0])))
    y0 = max(0.0, min(ph, float(bbox[1])))
    x1 = max(0.0, min(pw, float(bbox[2])))
    y1 = max(0.0, min(ph, float(bbox[3])))
    if x1 <= x0 or y1 <= y0:
        return 0.0
    return ((x1 - x0) * (y1 - y0)) / (pw * ph)


def _page_has_large_raster_or_mask(page: dict[str, Any], threshold: float = _LARGE_PAGE_IMAGE_RATIO) -> bool:
    psize = _page_size(page)
    for img in page.get("images") or []:
        if _box_area_ratio(img.get("bbox"), psize) >= threshold:
            return True
    return False


def _dedupe_stacked_images(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse identical stacked XObject references drawn twice at the same bbox (e.g. duplicate bg xref)."""
    if len(items) <= 1:
        return items
    kept: list[dict[str, Any]] = []
    for item in items:
        xref = int(item.get("xref") or 0)
        sha = str(item.get("sha256") or "")
        bbox = item.get("bbox")
        is_dup = False
        if bbox and (xref or sha):
            for prev in kept:
                same_id = (xref and int(prev.get("xref") or 0) == xref) or (sha and str(prev.get("sha256") or "") == sha)
                if same_id and prev.get("bbox") and raw_iou(bbox, prev["bbox"]) >= 0.90:
                    is_dup = True
                    break
        if not is_dup:
            kept.append(item)
    return kept


def _dense_drawing_diff(old_page, new_page, left, right) -> list[dict[str, Any]]:
    left_box = _union([item["bbox"] for item in left])
    right_box = _union([item["bbox"] for item in right])
    count_delta = abs(len(left) - len(right))
    if (
        count_delta <= max(3, int(0.05 * max(len(left), len(right), 1)))
        and norm_iou(left_box or [0, 0, 1, 1], right_box or [0, 0, 1, 1], _page_size(old_page), _page_size(new_page)) >= 0.85
    ):
        return []
    # When one side is a flattened full-page raster (<=2 drawings + >=45% page image) and the other
    # side renders the same page as background image + vector-outlined text/graphics (>80 drawings),
    # defer comparison to rendered page-pixel space instead of emitting a giant dense_drawing_mismatch box.
    left_is_flat_raster = len(left) <= 2 and _page_has_large_raster_or_mask(old_page)
    right_is_flat_raster = len(right) <= 2 and _page_has_large_raster_or_mask(new_page)
    if (left_is_flat_raster and len(right) > 80) or (right_is_flat_raster and len(left) > 80):
        old_page.setdefault("deferredLargeImageAudits", []).append(
            {
                "kind": "raster_vs_vector_layering",
                "oldPage": old_page["pageNumber"],
                "newPage": new_page["pageNumber"],
                "oldDrawingCount": len(left),
                "newDrawingCount": len(right),
            }
        )
        return []
    return [
        _make(
            "graphic",
            "medium",
            0.78,
            True,
            old_page["pageNumber"],
            new_page["pageNumber"],
            f"矢量对象 {len(left)} 个",
            f"矢量对象 {len(right)} 个",
            left_box,
            right_box,
            _page_size(old_page),
            _page_size(new_page),
            "pymupdf-drawing-dense",
            {"kind": "dense_drawing_mismatch", "oldCount": len(left), "newCount": len(right)},
        )
    ]


def _union(boxes: list[list[float]]) -> list[float] | None:
    if not boxes:
        return None
    return [
        min(box[0] for box in boxes),
        min(box[1] for box in boxes),
        max(box[2] for box in boxes),
        max(box[3] for box in boxes),
    ]


def _diff_page_images(
    old_page: dict[str, Any],
    new_page: dict[str, Any],
    *,
    anchor_bands: list[dict[str, float]] | None = None,
    strict_mode: bool = False,
) -> list[dict[str, Any]]:
    raw_left = list(old_page.get("images") or [])
    raw_right = list(new_page.get("images") or [])
    if not raw_left and not raw_right:
        return []
    # PDF stencil/clipping masks (colorspace=None, maskOnly=True, width=0x0) are non-pixel alpha/clip
    # helpers produced by MRC/JBIG2 compressors on one side only; never emit HIGH risk missing/added
    # image diffs for them—record them under uninspectedImageRegions (covered by full-page visual render).
    for mask_item in raw_left:
        if mask_item.get("maskOnly"):
            old_page.setdefault("uninspectedImageRegions", []).append(
                {
                    "page": old_page["pageNumber"],
                    "newPage": new_page["pageNumber"],
                    "bbox": mask_item.get("bbox"),
                    "maskOnly": True,
                    "reason": "mask_only_image_skipped",
                }
            )
    for mask_item in raw_right:
        if mask_item.get("maskOnly"):
            old_page.setdefault("uninspectedImageRegions", []).append(
                {
                    "page": old_page["pageNumber"],
                    "newPage": new_page["pageNumber"],
                    "bbox": mask_item.get("bbox"),
                    "maskOnly": True,
                    "reason": "mask_only_image_skipped",
                }
            )
    left = _dedupe_stacked_images([item for item in raw_left if not item.get("maskOnly")])
    right = _dedupe_stacked_images([item for item in raw_right if not item.get("maskOnly")])
    if not left and not right:
        return []
    old_size = _page_size(old_page)
    new_size = _page_size(new_page)
    old_has_layered_content = (
        _page_has_large_raster_or_mask(old_page)
        or len(old_page.get("drawings") or []) > 20
        or int(old_page.get("charCount") or 0) >= 10
    )
    new_has_layered_content = (
        _page_has_large_raster_or_mask(new_page)
        or len(new_page.get("drawings") or []) > 20
        or int(new_page.get("charCount") or 0) >= 10
    )
    pairs, missing, added = _match_by_iou(
        left,
        right,
        0.35,
        old_size=old_size,
        new_size=new_size,
        anchor_bands=anchor_bands,
    )
    has_band_shift = bool(
        anchor_bands and any(abs(b["dy"]) >= 6.0 or abs(b["dx"]) >= 6.0 for b in anchor_bands)
    )
    diffs: list[dict[str, Any]] = []

    # Pair vertically/anchor-shifted identical-content images instead of emitting missing + added.
    shifted_left: set[int] = set()
    shifted_right: set[int] = set()
    for i in missing:
        l_item = left[i]
        lb = l_item["bbox"]
        for j in added:
            if j in shifted_right:
                continue
            r_item = right[j]
            if not _images_perceptually_similar(l_item, r_item, strict_mode=strict_mode):
                continue
            rb = r_item["bbox"]
            x_overlap = min(lb[2], rb[2]) - max(lb[0], rb[0])
            min_w = max(1.0, min(lb[2] - lb[0], rb[2] - rb[0]))
            if has_band_shift or x_overlap >= 0.4 * min_w:
                shifted_left.add(i)
                shifted_right.add(j)
                diffs.append(
                    _make(
                        "layout",
                        "low",
                        0.86,
                        True,
                        old_page["pageNumber"],
                        new_page["pageNumber"],
                        f"图片 {l_item.get('width')}x{l_item.get('height')}",
                        f"图片位移 dy={round(rb[1] - lb[1], 1)}pt",
                        lb,
                        rb,
                        old_size,
                        new_size,
                        "pymupdf-image",
                        {
                            "kind": "image_shift",
                            "dx": round(rb[0] - lb[0], 2),
                            "dy": round(rb[1] - lb[1], 2),
                        },
                    )
                )
                break

    for index in missing:
        if index in shifted_left:
            continue
        item = left[index]
        # Large background/foreground layer (>=45% page area) when the opposite side also has
        # layered raster/mask/vector/text content: defer to rendered page-pixel visual residual audit
        # instead of painting a full-page red missing_image box.
        if _box_area_ratio(item.get("bbox"), old_size) >= _LARGE_PAGE_IMAGE_RATIO and new_has_layered_content:
            old_page.setdefault("deferredLargeImageAudits", []).append(
                {
                    "kind": "deferred_large_missing_image",
                    "oldPage": old_page["pageNumber"],
                    "newPage": new_page["pageNumber"],
                    "bbox": item.get("bbox"),
                    "oldSha256": item.get("sha256"),
                }
            )
            continue
        diffs.append(
            _make(
                "graphic",
                "high",
                0.88,
                True,
                old_page["pageNumber"],
                new_page["pageNumber"],
                f"图片 {item.get('width')}x{item.get('height')}",
                "",
                item["bbox"],
                None,
                old_size,
                new_size,
                "pymupdf-image",
                {"kind": "missing_image", "sha256": item.get("sha256")},
            )
        )
    for index in added:
        if index in shifted_right:
            continue
        item = right[index]
        if _box_area_ratio(item.get("bbox"), new_size) >= _LARGE_PAGE_IMAGE_RATIO and old_has_layered_content:
            old_page.setdefault("deferredLargeImageAudits", []).append(
                {
                    "kind": "deferred_large_added_image",
                    "oldPage": old_page["pageNumber"],
                    "newPage": new_page["pageNumber"],
                    "bbox": item.get("bbox"),
                    "newSha256": item.get("sha256"),
                }
            )
            continue
        diffs.append(
            _make(
                "graphic",
                "high",
                0.88,
                True,
                old_page["pageNumber"],
                new_page["pageNumber"],
                "",
                f"图片 {item.get('width')}x{item.get('height')}",
                None,
                item["bbox"],
                old_size,
                new_size,
                "pymupdf-image",
                {"kind": "added_image", "sha256": item.get("sha256")},
            )
        )
    for i, j in pairs:
        left_item = left[i]
        right_item = right[j]
        if not left_item.get("sha256") and not right_item.get("sha256"):
            both_mask_only = bool(left_item.get("maskOnly") and right_item.get("maskOnly"))
            old_page.setdefault("uninspectedImageRegions", []).append(
                {
                    "page": old_page["pageNumber"],
                    "newPage": new_page["pageNumber"],
                    "bbox": left_item["bbox"],
                    "maskOnly": both_mask_only,
                    "reason": "mask_only_image_pair" if both_mask_only else "undecodable_image_pair",
                }
            )
            if both_mask_only:
                continue
            diffs.append(
                _make(
                    "graphic",
                    "medium",
                    0.55,
                    True,
                    old_page["pageNumber"],
                    new_page["pageNumber"],
                    "双侧图像流不可解码（未直接校验像素）",
                    "双侧图像流不可解码（未直接校验像素）",
                    left_item["bbox"],
                    right_item["bbox"],
                    old_size,
                    new_size,
                    "pymupdf-image",
                    {
                        "kind": "undecodable_image_pair",
                        "oldXref": left_item.get("xref"),
                        "newXref": right_item.get("xref"),
                    },
                )
            )
            continue
        if _images_perceptually_similar(left_item, right_item, strict_mode=strict_mode):
            if strict_mode:
                lb = left_item.get("bbox")
                rb = right_item.get("bbox")
                if lb and rb and len(lb) >= 4 and len(rb) >= 4:
                    dx_i = abs(float(rb[0]) - float(lb[0]))
                    dy_i = abs(float(rb[1]) - float(lb[1]))
                    dw_i = abs((float(rb[2]) - float(rb[0])) - (float(lb[2]) - float(lb[0])))
                    dh_i = abs((float(rb[3]) - float(rb[1])) - (float(lb[3]) - float(lb[1])))
                    if max(dx_i, dy_i, dw_i, dh_i) > 1.5:
                        diffs.append(
                            _make(
                                "layout",
                                "medium",
                                0.94,
                                True,
                                old_page["pageNumber"],
                                new_page["pageNumber"],
                                f"图片 {left_item.get('width')}x{left_item.get('height')}",
                                f"严格模式图片位置/尺寸变化 dx={round(dx_i, 2)}pt dy={round(dy_i, 2)}pt dw={round(dw_i, 2)}pt dh={round(dh_i, 2)}pt",
                                lb,
                                rb,
                                old_size,
                                new_size,
                                "pymupdf-image",
                                {
                                    "kind": "image_shift",
                                    "strictMode": True,
                                    "dx": round(float(rb[0]) - float(lb[0]), 2),
                                    "dy": round(float(rb[1]) - float(lb[1]), 2),
                                    "dw": round(dw_i, 2),
                                    "dh": round(dh_i, 2),
                                },
                            )
                        )
            continue
        # Large embedded image (>=45% page area: full-page cover, background paper, scan, or
        # flattened vs layered foreground): NEVER emit a full-page red SHA256 diff directly.
        # Defer to rendered page-pixel registration & localized residual localization in visual.py.
        if (
            _box_area_ratio(left_item.get("bbox"), old_size) >= _LARGE_PAGE_IMAGE_RATIO
            or _box_area_ratio(right_item.get("bbox"), new_size) >= _LARGE_PAGE_IMAGE_RATIO
        ):
            old_page.setdefault("deferredLargeImageAudits", []).append(
                {
                    "kind": "deferred_large_image_content",
                    "oldPage": old_page["pageNumber"],
                    "newPage": new_page["pageNumber"],
                    "oldBBox": left_item.get("bbox"),
                    "newBBox": right_item.get("bbox"),
                    "oldSha256": left_item.get("sha256"),
                    "newSha256": right_item.get("sha256"),
                }
            )
            continue
        lw_i, lh_i = int(left_item.get("width") or 0), int(left_item.get("height") or 0)
        rw_i, rh_i = int(right_item.get("width") or 0), int(right_item.get("height") or 0)
        old_label = f"局部图像（{lw_i}×{lh_i}）" if lw_i and lh_i else "局部图像内容（基准）"
        new_label = f"局部图像（{rw_i}×{rh_i}）" if rw_i and rh_i else "局部图像内容（候选）"
        diffs.append(
            _make(
                "graphic",
                "high",
                0.9,
                True,
                old_page["pageNumber"],
                new_page["pageNumber"],
                old_label,
                new_label,
                left_item["bbox"],
                right_item["bbox"],
                old_size,
                new_size,
                "pymupdf-image",
                {
                    "kind": "image_content",
                    "oldSha256": left_item.get("sha256"),
                    "newSha256": right_item.get("sha256"),
                    "oldDhash": left_item.get("dhash"),
                    "newDhash": right_item.get("dhash"),
                },
            )
        )
    return diffs

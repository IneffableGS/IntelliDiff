from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import os
from pathlib import Path
import threading
from typing import Any

import cv2
import numpy as np
import pymupdf

from app.services.pdf_compare.feature_flags import resolve_feature_flags
from app.services.pdf_compare.normalize import NEGATION_TOKEN_RE, tokens_differ
from app.services.pdf_compare.text_diff import _make

RENDER_DPI = 96
OCR_VERIFY_DPI = 150
SSIM_CONTENT = 0.97
MEAN_ABS_CONTENT = 4.0

# ---------------------------------------------------------------------------
# P0-2 可配置分级配准策略与质量审计阈值（含测试与安全依据）
# ---------------------------------------------------------------------------
REGISTRATION_POLICIES = {"auto", "strict", "conservative", "advanced"}
_POLICY_BOUNDS: dict[str, dict[str, float]] = {
    # Conservative：面向扫描/混排页，仅允许小角度刚体平移与极微缩放，防止跨行错配拉扯
    "conservative": {
        "max_shift_ratio": 0.15,
        "max_rot_deg": 8.0,
        "min_scale": 0.98,
        "max_scale": 1.02,
    },
    # Advanced：仅当版式尺度明确存在差异（如跨纸型缩放）或显式指定时放宽尺度与旋转上限，仍禁 Homography
    "advanced": {
        "max_shift_ratio": 0.35,
        "max_rot_deg": 15.0,
        "min_scale": 0.85,
        "max_scale": 1.18,
    },
}
_MIN_INLIERS = 10
# 重复文本行在 ORB+RANSAC 下天然伴随较多跨行重复点，实测真实有效整页配准内点率约 0.22~0.35；
# 结合 >=0.50 四象限空间覆盖门禁与严格 SSIM 增益验证即可有效拦截单象限欺骗配准。
_MIN_INLIER_RATIO = 0.18
_MIN_QUADRANT_COVERAGE = 0.50
_FEATURE_MAX_SIDE_PX = 960
_BORDER_IGNORE_PX = 4
_MAX_ASPECT_RATIO_MISMATCH = 1.15
_MAX_DIM_SCALE_MISMATCH = 1.25


def _check_geometry_compatibility(
    old_size: tuple[float, float],
    new_size: tuple[float, float],
) -> tuple[bool, str, dict[str, Any]]:
    """Gate out cross-orientation or severely mismatched page dimensions before resize/pixel compare."""
    ow = max(1.0, float(old_size[0] or 1.0))
    oh = max(1.0, float(old_size[1] or 1.0))
    nw = max(1.0, float(new_size[0] or 1.0))
    nh = max(1.0, float(new_size[1] or 1.0))

    old_non_square = abs(ow - oh) / max(ow, oh) > 0.05
    new_non_square = abs(nw - nh) / max(nw, nh) > 0.05
    orientation_flip = old_non_square and new_non_square and ((ow > oh) != (nw > nh))

    ar_old = ow / oh
    ar_new = nw / nh
    ar_ratio = max(ar_old / ar_new, ar_new / ar_old)
    w_ratio = max(ow / nw, nw / ow)
    h_ratio = max(oh / nh, nh / oh)

    meta = {
        "oldSize": [round(ow, 2), round(oh, 2)],
        "newSize": [round(nw, 2), round(nh, 2)],
        "orientationFlip": orientation_flip,
        "aspectRatioRatio": round(ar_ratio, 4),
        "widthRatio": round(w_ratio, 4),
        "heightRatio": round(h_ratio, 4),
    }
    if orientation_flip:
        return False, "orientation_mismatch", meta
    if ar_ratio > _MAX_ASPECT_RATIO_MISMATCH:
        return False, f"aspect_ratio_mismatch({ar_ratio:.3f})", meta
    if w_ratio > _MAX_DIM_SCALE_MISMATCH or h_ratio > _MAX_DIM_SCALE_MISMATCH:
        return False, f"dimension_mismatch(w={w_ratio:.3f},h={h_ratio:.3f})", meta
    return True, "", meta


def _render_page(doc: pymupdf.Document, page_number: int, dpi: int = RENDER_DPI) -> np.ndarray:
    page = doc[page_number - 1]
    scale = dpi / 72.0
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
    image = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
    return cv2.cvtColor(image, cv2.COLOR_RGB2BGR)


def _ssim(
    left: np.ndarray,
    right: np.ndarray,
    *,
    gray_left: np.ndarray | None = None,
    gray_right: np.ndarray | None = None,
) -> float:
    if gray_left is not None and gray_right is not None and resolve_feature_flags().grayscale_ssim:
        if gray_left.shape != gray_right.shape:
            gray_right = cv2.resize(
                gray_right, (gray_left.shape[1], gray_left.shape[0]), interpolation=cv2.INTER_AREA
            )
        left_f = gray_left.astype(np.float32)
        right_f = gray_right.astype(np.float32)
    else:
        if left.shape != right.shape:
            right = cv2.resize(right, (left.shape[1], left.shape[0]), interpolation=cv2.INTER_AREA)
        # 灰度 SSIM（默认开启，可通过 PDF_COMPARE_GRAYSCALE_SSIM=false 回滚）：单通道 float32 提速 ~3.5x
        if (
            left.ndim == 3
            and right.ndim == 3
            and hasattr(cv2, "cvtColor")
            and resolve_feature_flags().grayscale_ssim
        ):
            left_f = cv2.cvtColor(left, cv2.COLOR_BGR2GRAY).astype(np.float32)
            right_f = cv2.cvtColor(right, cv2.COLOR_BGR2GRAY).astype(np.float32)
        else:
            left_f = left.astype(np.float32)
            right_f = right.astype(np.float32)
    c1 = np.float32((0.01 * 255) ** 2)
    c2 = np.float32((0.03 * 255) ** 2)
    mu_x = cv2.GaussianBlur(left_f, (11, 11), 1.5)
    mu_y = cv2.GaussianBlur(right_f, (11, 11), 1.5)
    sigma_x = cv2.GaussianBlur(left_f * left_f, (11, 11), 1.5) - mu_x * mu_x
    sigma_y = cv2.GaussianBlur(right_f * right_f, (11, 11), 1.5) - mu_y * mu_y
    sigma_xy = cv2.GaussianBlur(left_f * right_f, (11, 11), 1.5) - mu_x * mu_y
    numerator = (np.float32(2.0) * mu_x * mu_y + c1) * (np.float32(2.0) * sigma_xy + c2)
    denominator = (mu_x * mu_x + mu_y * mu_y + c1) * (sigma_x + sigma_y + c2)
    map_ssim = numerator / (denominator + np.float32(1e-7))
    return float(np.mean(map_ssim))


def _mean_abs(left: np.ndarray, right: np.ndarray) -> float:
    if left.shape != right.shape:
        right = cv2.resize(right, (left.shape[1], left.shape[0]), interpolation=cv2.INTER_AREA)
    return float(np.mean(cv2.absdiff(left, right)))


def _select_registration_policy(
    old_page: dict[str, Any],
    new_page: dict[str, Any],
    requested_policy: str,
) -> str:
    req = (requested_policy or "auto").strip().lower()
    if req in {"strict", "conservative", "advanced"}:
        return req
    ow = max(1.0, float(old_page.get("width") or 1.0))
    oh = max(1.0, float(old_page.get("height") or 1.0))
    nw = max(1.0, float(new_page.get("width") or 1.0))
    nh = max(1.0, float(new_page.get("height") or 1.0))
    if abs(ow - nw) / ow > 0.02 or abs(oh - nh) / oh > 0.02:
        return "advanced"
    is_pure_digital = all(
        bool(p.get("textExtractable"))
        and not bool(p.get("ocrBlocks"))
        and not bool(p.get("garbledNativeText"))
        and float(p.get("uncoveredImageRatio") or 0.0) < 0.25
        for p in (old_page, new_page)
    )
    return "strict" if is_pure_digital else "conservative"


def _quadrant_coverage(points_xy: np.ndarray, width: int, height: int) -> float:
    if len(points_xy) == 0 or width <= 0 or height <= 0:
        return 0.0
    mid_x = width / 2.0
    mid_y = height / 2.0
    quads = {
        (1 if float(pt[0]) >= mid_x else 0, 1 if float(pt[1]) >= mid_y else 0)
        for pt in points_xy
    }
    return round(len(quads) / 4.0, 2)


def _matrix_within_bounds(mat_2x3: np.ndarray, width: int, height: int, policy: str) -> tuple[bool, str]:
    bounds = _POLICY_BOUNDS.get(policy, _POLICY_BOUNDS["conservative"])
    dx = float(mat_2x3[0, 2])
    dy = float(mat_2x3[1, 2])
    a, b = float(mat_2x3[0, 0]), float(mat_2x3[1, 0])
    scale = float(np.hypot(a, b))
    rot_deg = float(abs(np.degrees(np.arctan2(b, a))))
    if not (bounds["min_scale"] <= scale <= bounds["max_scale"]):
        return False, f"scale_out_of_bounds({scale:.3f})"
    if rot_deg > bounds["max_rot_deg"]:
        return False, f"rotation_out_of_bounds({rot_deg:.2f}deg)"
    if abs(dx) > bounds["max_shift_ratio"] * width or abs(dy) > bounds["max_shift_ratio"] * height:
        return False, f"translation_out_of_bounds(dx={dx:.1f},dy={dy:.1f})"
    return True, ""


def _coarse_feature_register(
    gray_left: np.ndarray,
    gray_right: np.ndarray,
    *,
    policy: str,
) -> tuple[np.ndarray | None, dict[str, Any]]:
    """降采样粗配准 + RANSAC 内点率及四象限空间覆盖度审计。"""
    h, w = gray_left.shape[:2]
    max_side = max(h, w)
    ds_scale = min(1.0, _FEATURE_MAX_SIDE_PX / float(max(1, max_side)))
    if ds_scale < 0.99:
        sw, sh = max(32, int(round(w * ds_scale))), max(32, int(round(h * ds_scale)))
        g1 = cv2.resize(gray_left, (sw, sh), interpolation=cv2.INTER_AREA)
        g2 = cv2.resize(gray_right, (sw, sh), interpolation=cv2.INTER_AREA)
    else:
        g1, g2 = gray_left, gray_right
        sw, sh = w, h

    # Lazy detector factories: avoid constructing SIFT when ORB succeeds.
    detector_specs: list[tuple[Any, int]] = []
    if hasattr(cv2, "ORB_create"):
        detector_specs.append((lambda: cv2.ORB_create(nfeatures=800), cv2.NORM_HAMMING))
    if hasattr(cv2, "SIFT_create"):
        detector_specs.append((lambda: cv2.SIFT_create(nfeatures=600), cv2.NORM_L2))

    last_diag: dict[str, Any] = {
        "inlierRatio": None,
        "quadrantCoverage": None,
        "rejectReason": "insufficient_keypoints",
    }
    for make_detector, norm_type in detector_specs:
        try:
            detector = make_detector()
            kp1, des1 = detector.detectAndCompute(g1, None)
            kp2, des2 = detector.detectAndCompute(g2, None)
            if des1 is None or des2 is None or len(kp1) < 12 or len(kp2) < 12:
                continue
            matches = cv2.BFMatcher(norm_type).knnMatch(des2, des1, k=2)
            good = [
                m
                for pair in matches
                if len(pair) == 2
                for m, n in [pair]
                if m.distance < 0.78 * n.distance
            ]
            if len(good) < _MIN_INLIERS:
                last_diag = {"inlierRatio": 0.0, "quadrantCoverage": 0.0, "rejectReason": "too_few_good_matches"}
                continue
            pts_right = np.float32([kp2[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
            pts_left = np.float32([kp1[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
            matrix, inliers = cv2.estimateAffinePartial2D(
                pts_right,
                pts_left,
                method=cv2.RANSAC,
                ransacReprojThreshold=3.0,
            )
            if matrix is None or inliers is None:
                last_diag = {"inlierRatio": 0.0, "quadrantCoverage": 0.0, "rejectReason": "ransac_failed"}
                continue
            inlier_mask = inliers.ravel().astype(bool)
            inlier_count = int(np.sum(inlier_mask))
            inlier_ratio = round(inlier_count / float(len(good)), 3)
            quad_cov = _quadrant_coverage(pts_left.reshape(-1, 2)[inlier_mask], sw, sh)
            if inlier_count < _MIN_INLIERS or inlier_ratio < _MIN_INLIER_RATIO:
                last_diag = {
                    "inlierRatio": inlier_ratio,
                    "quadrantCoverage": quad_cov,
                    "rejectReason": f"low_inlier_ratio({inlier_ratio:.2f})",
                }
                continue
            if quad_cov < _MIN_QUADRANT_COVERAGE:
                last_diag = {
                    "inlierRatio": inlier_ratio,
                    "quadrantCoverage": quad_cov,
                    "rejectReason": f"poor_quadrant_coverage({quad_cov:.2f})",
                }
                continue

            full_mat = matrix.astype(np.float64)
            if ds_scale < 0.99:
                full_mat[0, 2] /= ds_scale
                full_mat[1, 2] /= ds_scale
            ok_bounds, bound_reason = _matrix_within_bounds(full_mat, w, h, policy)
            if not ok_bounds:
                last_diag = {
                    "inlierRatio": inlier_ratio,
                    "quadrantCoverage": quad_cov,
                    "rejectReason": bound_reason,
                }
                continue
            return full_mat, {
                "inlierRatio": inlier_ratio,
                "quadrantCoverage": quad_cov,
                "rejectReason": "",
            }
        except Exception:
            continue
    return None, last_diag


@lru_cache(maxsize=16)
def _hanning_window(w: int, h: int) -> np.ndarray:
    return cv2.createHanningWindow((w, h), cv2.CV_32F)


def _estimate_phase_shift(gray_left: np.ndarray, gray_right: np.ndarray) -> tuple[float, float]:
    """采用降采样 + 缓存 Hanning 窗的 phaseCorrelate 快速估测整页刚体平移（提速 ~6-8x）。"""
    try:
        h, w = gray_left.shape[:2]
        max_side = max(h, w)
        scale = min(1.0, 512.0 / float(max(1, max_side)))
        if scale < 0.99:
            sw = max(32, int(round(w * scale)))
            sh = max(32, int(round(h * scale)))
            gl = cv2.resize(gray_left, (sw, sh), interpolation=cv2.INTER_AREA)
            gr = cv2.resize(gray_right, (sw, sh), interpolation=cv2.INTER_AREA)
        else:
            sw, sh = w, h
            gl, gr = gray_left, gray_right
        win = _hanning_window(sw, sh)
        (dx, dy), response = cv2.phaseCorrelate(gr.astype(np.float32), gl.astype(np.float32), win)
        if response < 0.12 or not (np.isfinite(dx) and np.isfinite(dy)):
            return 0.0, 0.0
        if scale < 0.99:
            dx = float(dx) / scale
            dy = float(dy) / scale
        if abs(dx) > 0.30 * w or abs(dy) > 0.30 * h:
            return 0.0, 0.0
        return float(dx), float(dy)
    except Exception:
        return 0.0, 0.0


def _register_with_audit(
    left: np.ndarray,
    right: np.ndarray,
    *,
    policy: str = "conservative",
    ssim_before: float | None = None,
    gray_left: np.ndarray | None = None,
    gray_right: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, float, float, float, float, dict[str, Any]]:
    """
    分级配准并返回：(对齐图, final_mat(right->left 2x3), dx, dy, rot_deg, scale_ratio, registrationAudit)。
    """
    lh, lw = left.shape[:2]
    rh, rw = right.shape[:2]
    identity_mat = np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype=np.float64)
    geom_ok, geom_reason, geom_meta = _check_geometry_compatibility((float(lw), float(lh)), (float(rw), float(rh)))
    if not geom_ok:
        audit = {
            "policy": "blocked_geometry_mismatch",
            "transformType": "none",
            "transformMatrix": None,
            "inlierRatio": None,
            "quadrantCoverage": None,
            "correlationBefore": None,
            "correlationAfter": None,
            "accepted": False,
            "fallbackReason": geom_reason,
            "geometryCheck": geom_meta,
            "registrationFailed": True,
        }
        return right, identity_mat, 0.0, 0.0, 0.0, 1.0, audit

    resized = left.shape != right.shape
    if resized:
        right = cv2.resize(right, (left.shape[1], left.shape[0]), interpolation=cv2.INTER_AREA)
    h, w = left.shape[:2]
    if gray_left is None or gray_left.shape[:2] != (h, w):
        gray_left = cv2.cvtColor(left, cv2.COLOR_BGR2GRAY)
    if resized or gray_right is None or gray_right.shape[:2] != (h, w):
        gray_right = cv2.cvtColor(right, cv2.COLOR_BGR2GRAY)
    ssim_id = (
        float(ssim_before)
        if ssim_before is not None
        else _ssim(left, right, gray_left=gray_left, gray_right=gray_right)
    )

    if policy == "strict":
        est_dx, est_dy = _estimate_phase_shift(gray_left, gray_right)
        audit = {
            "policy": "strict",
            "transformType": "identity",
            "transformMatrix": [[round(float(v), 5) for v in row] for row in identity_mat.tolist()],
            "inlierRatio": None,
            "quadrantCoverage": None,
            "correlationBefore": round(ssim_id, 4),
            "correlationAfter": round(ssim_id, 4),
            "accepted": False,
            "fallbackReason": "strict_native_digital_policy",
            "estimatedShiftDx": round(est_dx, 2),
            "estimatedShiftDy": round(est_dy, 2),
        }
        return right, identity_mat, 0.0, 0.0, 0.0, 1.0, audit

    coarse_m, coarse_diag = _coarse_feature_register(gray_left, gray_right, policy=policy)
    est_dx, est_dy = _estimate_phase_shift(gray_left, gray_right)
    base_right = right
    base_gray = gray_right
    base_mat = identity_mat.copy()
    best_ssim = ssim_id
    coarse_accepted = False
    fallback_reason = coarse_diag.get("rejectReason") or ""

    if coarse_m is not None:
        warped_coarse = cv2.warpAffine(
            right,
            coarse_m.astype(np.float32),
            (w, h),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE,
        )
        ssim_coarse = _ssim(left, warped_coarse)
        if ssim_coarse > ssim_id + 0.005:
            base_right = warped_coarse
            base_gray = cv2.cvtColor(warped_coarse, cv2.COLOR_BGR2GRAY)
            base_mat = coarse_m.astype(np.float64)
            best_ssim = ssim_coarse
            coarse_accepted = True
        else:
            fallback_reason = fallback_reason or "coarse_no_ssim_gain"

    # A1-2 ECC hard gate: require valid coarse feature support (inlierRatio > min & quadrantCoverage >= min)
    inlier_ratio_val = coarse_diag.get("inlierRatio")
    quad_cov_val = coarse_diag.get("quadrantCoverage")
    feature_quality_ok = (
        inlier_ratio_val is not None
        and float(inlier_ratio_val) > 0.0
        and float(inlier_ratio_val) >= _MIN_INLIER_RATIO
        and quad_cov_val is not None
        and float(quad_cov_val) >= _MIN_QUADRANT_COVERAGE
    )

    criteria = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 20, 1e-3)
    ecc_warp: np.ndarray | None = None
    # 若粗配准已达到极高 SSIM，跳过昂贵的 ECC 迭代；否则在降采样图像上执行 ECC 再按比例回投平移量（提速 ~15x）
    if feature_quality_ok and not (coarse_accepted and best_ssim >= 0.965):
        ecc_max_side = 640
        ecc_scale = min(1.0, ecc_max_side / float(max(1, max(h, w))))
        if ecc_scale < 0.99:
            ew = max(32, int(round(w * ecc_scale)))
            eh = max(32, int(round(h * ecc_scale)))
            ecc_l = cv2.resize(gray_left, (ew, eh), interpolation=cv2.INTER_AREA)
            ecc_r = cv2.resize(base_gray, (ew, eh), interpolation=cv2.INTER_AREA)
        else:
            ecc_l, ecc_r = gray_left, base_gray
        for motion in (cv2.MOTION_EUCLIDEAN, cv2.MOTION_TRANSLATION):
            candidate = np.eye(2, 3, dtype=np.float32)
            try:
                _, candidate = cv2.findTransformECC(
                    ecc_l,
                    ecc_r,
                    candidate,
                    motion,
                    criteria,
                    None,
                    1,
                )
                if ecc_scale < 0.99:
                    candidate[0, 2] = np.float32(float(candidate[0, 2]) / ecc_scale)
                    candidate[1, 2] = np.float32(float(candidate[1, 2]) / ecc_scale)
                ecc_warp = candidate
                break
            except Exception:
                continue
    elif not feature_quality_ok and not fallback_reason:
        fallback_reason = "ecc_rejected_insufficient_inliers"

    final_aligned = base_right
    final_mat = base_mat
    ecc_accepted = False
    if ecc_warp is not None and feature_quality_ok:
        ecc_aligned = cv2.warpAffine(
            base_right,
            ecc_warp,
            (w, h),
            flags=cv2.INTER_LINEAR + cv2.WARP_INVERSE_MAP,
            borderMode=cv2.BORDER_REPLICATE,
        )
        ecc_inv = cv2.invertAffineTransform(ecc_warp.astype(np.float64))
        m_base_3 = np.vstack([base_mat, [0.0, 0.0, 1.0]])
        m_ecc_3 = np.vstack([ecc_inv, [0.0, 0.0, 1.0]])
        comb_mat = (m_ecc_3 @ m_base_3)[:2, :]
        ok_bounds, bound_reason = _matrix_within_bounds(comb_mat, w, h, policy)
        if ok_bounds:
            ssim_ecc = _ssim(left, ecc_aligned)
            if ssim_ecc >= best_ssim + (0.002 if not coarse_accepted else 0.0) and ssim_ecc >= 0.75:
                final_aligned = ecc_aligned
                final_mat = comb_mat
                best_ssim = ssim_ecc
                ecc_accepted = True
        elif not coarse_accepted:
            fallback_reason = fallback_reason or bound_reason

    accepted = coarse_accepted or ecc_accepted
    if not accepted:
        final_aligned = right
        final_mat = identity_mat
        best_ssim = ssim_id
        fallback_reason = fallback_reason or "no_registration_improvement"
    else:
        fallback_reason = ""

    dx = float(final_mat[0, 2])
    dy = float(final_mat[1, 2])
    rot_deg = float(np.degrees(np.arctan2(final_mat[1, 0], final_mat[0, 0])))
    scale_ratio = float(np.hypot(final_mat[0, 0], final_mat[1, 0]))
    if accepted:
        transform_type = (
            "similarity"
            if abs(scale_ratio - 1.0) >= 0.015
            else ("euclidean" if abs(rot_deg) >= 0.1 else "translation")
        )
    else:
        transform_type = "identity"

    audit = {
        "policy": policy,
        "transformType": transform_type,
        "transformMatrix": [[round(float(v), 5) for v in row] for row in final_mat.tolist()],
        "inlierRatio": coarse_diag.get("inlierRatio"),
        "quadrantCoverage": coarse_diag.get("quadrantCoverage"),
        "correlationBefore": round(ssim_id, 4),
        "correlationAfter": round(best_ssim, 4),
        "accepted": accepted,
        "fallbackReason": fallback_reason,
        "estimatedShiftDx": round(est_dx, 2),
        "estimatedShiftDy": round(est_dy, 2),
    }
    return final_aligned, final_mat, dx, dy, rot_deg, scale_ratio, audit


def _register(left: np.ndarray, right: np.ndarray) -> tuple[np.ndarray, float, float, float, float]:
    """保留旧版签名的兼容封装，内部路由至受审计的 conservative 配准。"""
    aligned, _mat, dx, dy, rot_deg, scale_ratio, _audit = _register_with_audit(
        left, right, policy="conservative"
    )
    return aligned, dx, dy, rot_deg, scale_ratio


def _transform_points_affine(pts: np.ndarray, mat_2x3: np.ndarray) -> np.ndarray:
    """将 Nx2 坐标点经 2x3 仿射矩阵变换：p' = mat * [x, y, 1]^T。"""
    ones = np.ones((pts.shape[0], 1), dtype=np.float64)
    hom = np.hstack([pts.astype(np.float64), ones])
    return hom @ mat_2x3.T


def _map_pdf_box_forward(
    box_pdf: list[float],
    src_size: tuple[float, float] | None,
    px_shape: tuple[int, int],
    mat_2x3: np.ndarray,
    dpi: int,
) -> np.ndarray:
    """将新页已解释框 (pdf_pt) 经配准前向矩阵变换为左图像素四边形，消除旋转/缩放掩码偏移。"""
    h, w = px_shape
    px_per_pt = dpi / 72.0
    sx = (w / src_size[0]) if (src_size and src_size[0] > 0) else px_per_pt
    sy = (h / src_size[1]) if (src_size and src_size[1] > 0) else px_per_pt
    x0, y0, x1, y1 = [float(v) for v in box_pdf[:4]]
    corners_px = np.array(
        [
            [x0 * sx, y0 * sy],
            [x1 * sx, y0 * sy],
            [x1 * sx, y1 * sy],
            [x0 * sx, y1 * sy],
        ],
        dtype=np.float64,
    )
    return _transform_points_affine(corners_px, mat_2x3)


def _map_pdf_box_inverse(
    box_left_pdf: list[float],
    old_size: tuple[float, float],
    new_size: tuple[float, float],
    px_shape: tuple[int, int],
    inv_mat_2x3: np.ndarray,
    dpi: int,
) -> list[float]:
    """将左图 (old_pt) 残差框经逆仿射矩阵映射回右图 (new_pt)，精确落回新页物理位置。"""
    h, w = px_shape
    px_per_pt = dpi / 72.0
    sx_old = (w / old_size[0]) if old_size[0] > 0 else px_per_pt
    sy_old = (h / old_size[1]) if old_size[1] > 0 else px_per_pt
    pt_per_px_new_x = (new_size[0] / w) if (new_size[0] > 0 and w > 0) else (72.0 / dpi)
    pt_per_px_new_y = (new_size[1] / h) if (new_size[1] > 0 and h > 0) else (72.0 / dpi)

    x0, y0, x1, y1 = [float(v) for v in box_left_pdf[:4]]
    corners_left_px = np.array(
        [
            [x0 * sx_old, y0 * sy_old],
            [x1 * sx_old, y0 * sy_old],
            [x1 * sx_old, y1 * sy_old],
            [x0 * sx_old, y1 * sy_old],
        ],
        dtype=np.float64,
    )
    corners_right_px = _transform_points_affine(corners_left_px, inv_mat_2x3)
    rx0 = max(0.0, min(new_size[0], float(np.min(corners_right_px[:, 0])) * pt_per_px_new_x))
    ry0 = max(0.0, min(new_size[1], float(np.min(corners_right_px[:, 1])) * pt_per_px_new_y))
    rx1 = max(0.0, min(new_size[0], float(np.max(corners_right_px[:, 0])) * pt_per_px_new_x))
    ry1 = max(0.0, min(new_size[1], float(np.max(corners_right_px[:, 1])) * pt_per_px_new_y))
    if rx1 <= rx0:
        rx1 = min(new_size[0], rx0 + 1.0)
    if ry1 <= ry0:
        ry1 = min(new_size[1], ry0 + 1.0)
    return [round(rx0, 2), round(ry0, 2), round(rx1, 2), round(ry1, 2)]


def _heatmap(left: np.ndarray, right: np.ndarray) -> np.ndarray:
    if left.shape != right.shape:
        right = cv2.resize(right, (left.shape[1], left.shape[0]), interpolation=cv2.INTER_AREA)
    diff = cv2.absdiff(left, right)
    gray = cv2.cvtColor(diff, cv2.COLOR_BGR2GRAY)
    normalized = cv2.normalize(gray, None, 0, 255, cv2.NORM_MINMAX)
    return cv2.applyColorMap(normalized.astype(np.uint8), cv2.COLORMAP_JET)


def _tolerant_absdiff_bgr(left_bgr: np.ndarray, right_bgr: np.ndarray, radius: int = 2) -> np.ndarray:
    """Bidirectional morphological-envelope difference across BGR channels using uint8 saturating ops.

    Mathematically identical to int16 `max(0, a - max_b) + max(0, min_b - a)` (since for any pixel
    value `a`, at most one of `a > max_b` or `a < min_b` can be non-zero, and the result is <= 255),
    while cutting memory in half and running ~3-4x faster in OpenCV SIMD.
    """
    k = 2 * max(1, int(radius)) + 1
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    r_min = cv2.erode(right_bgr, kernel)
    r_max = cv2.dilate(right_bgr, kernel)
    l_min = cv2.erode(left_bgr, kernel)
    l_max = cv2.dilate(left_bgr, kernel)
    d_l2r = cv2.add(cv2.subtract(left_bgr, r_max), cv2.subtract(r_min, left_bgr))
    d_r2l = cv2.add(cv2.subtract(right_bgr, l_max), cv2.subtract(l_min, right_bgr))
    d_both = cv2.max(d_l2r, d_r2l)
    return np.max(d_both, axis=2)


def _residual_bboxes(
    left: np.ndarray,
    aligned: np.ndarray,
    explained_old: list[list[float]],
    explained_new: list[list[float]],
    dpi: int,
    *,
    old_size: tuple[float, float] | None = None,
    new_size: tuple[float, float] | None = None,
    shift_dx: float = 0.0,
    shift_dy: float = 0.0,
    transform_matrix: np.ndarray | None = None,
    ignore_border_px: int = 0,
    unshifted_right: np.ndarray | None = None,
    min_area_px: int = 25,
    pixel_threshold: int = 22,
    use_tolerant_envelope: bool = False,
    envelope_radius: int = 2,
) -> tuple[list[list[float]], float, float]:
    """构建残差二值掩码（剔除抗锯齿微噪与双向精确仿射屏蔽的已解释区域），输出局部残差框。"""
    if use_tolerant_envelope and left.ndim == 3 and aligned.ndim == 3 and left.shape == aligned.shape:
        mask_gray = _tolerant_absdiff_bgr(left, aligned, radius=envelope_radius)
    else:
        mask_gray = cv2.cvtColor(cv2.absdiff(left, aligned), cv2.COLOR_BGR2GRAY)
    if unshifted_right is not None and unshifted_right.shape == left.shape:
        # Strict 模式临时平移校验时，用配准前差异支撑集剔除静止页眉/页脚被全局平移拖拽产生的幽灵边
        before_gray = cv2.cvtColor(cv2.absdiff(left, unshifted_right), cv2.COLOR_BGR2GRAY)
        before_support = cv2.dilate(
            (before_gray > pixel_threshold).astype(np.uint8) * 255,
            np.ones((5, 5), np.uint8),
        )
        mask_gray = cv2.bitwise_and(mask_gray, before_support)
    _, binary = cv2.threshold(mask_gray, pixel_threshold, 255, cv2.THRESH_BINARY)
    opened = cv2.morphologyEx(binary, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))

    h, w = opened.shape
    if ignore_border_px > 0 and h > 2 * ignore_border_px and w > 2 * ignore_border_px:
        opened[:ignore_border_px, :] = 0
        opened[-ignore_border_px:, :] = 0
        opened[:, :ignore_border_px] = 0
        opened[:, -ignore_border_px:] = 0
        mask_gray[:ignore_border_px, :] = 0
        mask_gray[-ignore_border_px:, :] = 0
        mask_gray[:, :ignore_border_px] = 0
        mask_gray[:, -ignore_border_px:] = 0

    px_per_pt = dpi / 72.0
    pad_px = 8
    sx_old = (w / old_size[0]) if (old_size and old_size[0] > 0) else px_per_pt
    sy_old = (h / old_size[1]) if (old_size and old_size[1] > 0) else px_per_pt

    for box in explained_old:
        x0 = max(0, int(box[0] * sx_old) - pad_px)
        y0 = max(0, int(box[1] * sy_old) - pad_px)
        x1 = min(w, int(np.ceil(box[2] * sx_old)) + pad_px)
        y1 = min(h, int(np.ceil(box[3] * sy_old)) + pad_px)
        if x1 > x0 and y1 > y0:
            opened[y0:y1, x0:x1] = 0
            mask_gray[y0:y1, x0:x1] = 0

    mat = (
        transform_matrix
        if transform_matrix is not None
        else np.array([[1.0, 0.0, shift_dx], [0.0, 1.0, shift_dy]], dtype=np.float64)
    )
    for box in explained_new:
        pts = _map_pdf_box_forward(box, new_size, (h, w), mat, dpi)
        # 对仿射变换后的四边形适当外扩 pad_px，确保完整覆盖抗锯齿与重采样边缘
        cx = float(np.mean(pts[:, 0]))
        cy = float(np.mean(pts[:, 1]))
        padded = []
        for px_v, py_v in pts:
            vx = px_v - cx
            vy = py_v - cy
            norm = max(1e-6, float(np.hypot(vx, vy)))
            padded.append([px_v + pad_px * (vx / norm), py_v + pad_px * (vy / norm)])
        poly = np.round(np.array(padded, dtype=np.float64)).astype(np.int32)
        cv2.fillConvexPoly(opened, poly, 0)
        cv2.fillConvexPoly(mask_gray, poly, 0)

    nz_opened = int(np.count_nonzero(opened))
    residual_ratio = float(nz_opened) / float(max(1, opened.size))
    if mask_gray.size and int(np.max(mask_gray)) > 0:
        blurred_peak = float(np.max(cv2.GaussianBlur(mask_gray.astype(np.float32), (9, 9), 2.0)))
    else:
        blurred_peak = 0.0
    if nz_opened == 0:
        return [], 0.0, blurred_peak
    grouped = cv2.morphologyEx(opened, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    num_labels, _labels, stats, _centroids = cv2.connectedComponentsWithStats(grouped, connectivity=8)

    pt_per_px_x = (old_size[0] / w) if (old_size and old_size[0] > 0 and w > 0) else (72.0 / dpi)
    pt_per_px_y = (old_size[1] / h) if (old_size and old_size[1] > 0 and h > 0) else (72.0 / dpi)
    regions: list[tuple[int, list[float]]] = []
    for label in range(1, num_labels):
        x, y, cw, ch, area = [int(v) for v in stats[label]]
        if area < min_area_px:
            continue
        regions.append(
            (
                area,
                [
                    round(x * pt_per_px_x, 2),
                    round(y * pt_per_px_y, 2),
                    round((x + cw) * pt_per_px_x, 2),
                    round((y + ch) * pt_per_px_y, 2),
                ],
            )
        )
    regions.sort(key=lambda item: item[0], reverse=True)
    return [box for _area, box in regions[:8]], residual_ratio, blurred_peak


def _annotate_box_corroboration(
    left: np.ndarray,
    aligned: np.ndarray,
    page_diffs: list[dict[str, Any]],
    dpi: int,
) -> None:
    if not page_diffs:
        return
    abs_gray = cv2.cvtColor(cv2.absdiff(left, aligned), cv2.COLOR_BGR2GRAY)
    h, w = abs_gray.shape
    scale = dpi / 72.0
    for diff in page_diffs:
        if diff.get("method") != "pymupdf-text-block":
            continue
        box_pdf = diff.get("oldBBoxPdf") or diff.get("newBBoxPdf")
        if not isinstance(box_pdf, dict):
            continue
        try:
            x0 = max(0, int(float(box_pdf["x0"]) * scale) - 2)
            y0 = max(0, int(float(box_pdf["y0"]) * scale) - 2)
            x1 = min(w, int(np.ceil(float(box_pdf["x1"]) * scale)) + 2)
            y1 = min(h, int(np.ceil(float(box_pdf["y1"]) * scale)) + 2)
        except (KeyError, TypeError, ValueError):
            continue
        if x1 <= x0 or y1 <= y0:
            continue
        patch = abs_gray[y0:y1, x0:x1]
        ev = diff.setdefault("evidence", {})
        max_delta = int(np.max(patch)) if patch.size else 0
        if max_delta <= 3:
            ev["visualCorroboration"] = 0.4
            ev["hiddenTextLayerCandidate"] = True
        else:
            ev["visualCorroboration"] = 1.0


def _patch_ssim_gray(g1: np.ndarray, g2: np.ndarray) -> float:
    a = g1.astype(np.float32)
    b = g2.astype(np.float32)
    if a.size == 0 or a.shape != b.shape:
        return 0.0
    c1 = (0.01 * 255.0) ** 2
    c2 = (0.03 * 255.0) ** 2
    if min(a.shape[0], a.shape[1]) < 7:
        mu1, mu2 = float(np.mean(a)), float(np.mean(b))
        v1, v2 = float(np.var(a)), float(np.var(b))
        cov = float(np.mean((a - mu1) * (b - mu2)))
        denom = (mu1 * mu1 + mu2 * mu2 + c1) * (v1 + v2 + c2)
        return float(((2 * mu1 * mu2 + c1) * (2 * cov + c2)) / max(denom, 1e-6))
    mu1 = cv2.GaussianBlur(a, (7, 7), 1.5)
    mu2 = cv2.GaussianBlur(b, (7, 7), 1.5)
    s1 = cv2.GaussianBlur(a * a, (7, 7), 1.5) - mu1 * mu1
    s2 = cv2.GaussianBlur(b * b, (7, 7), 1.5) - mu2 * mu2
    s12 = cv2.GaussianBlur(a * b, (7, 7), 1.5) - mu1 * mu2
    num = (2 * mu1 * mu2 + c1) * (2 * s12 + c2)
    den = (mu1 * mu1 + mu2 * mu2 + c1) * (s1 + s2 + c2)
    return float(np.mean(num / np.maximum(den, 1e-6)))


def _negation_tokens_differ(left: str, right: str) -> bool:
    return NEGATION_TOKEN_RE.findall(left or "") != NEGATION_TOKEN_RE.findall(right or "")


def _detect_content_bbox_px(img_bgr: np.ndarray, white_thresh: int = 246) -> tuple[int, int, int, int]:
    h, w = img_bgr.shape[:2]
    if h <= 0 or w <= 0:
        return (0, 0, w, h)
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY) if img_bgr.ndim == 3 else img_bgr
    mask = gray < white_thresh
    ys, xs = np.where(mask)
    if len(xs) < 16 or len(ys) < 16:
        return (0, 0, w, h)
    return (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)


def _align_page_pair_for_ocr(
    left: np.ndarray,
    right: np.ndarray,
    old_size: tuple[float, float],
    new_size: tuple[float, float],
    *,
    policy: str = "advanced",
    cache_out: dict[str, Any] | None = None,
    dpi: int = OCR_VERIFY_DPI,
) -> tuple[np.ndarray, np.ndarray, bool]:
    """Globally align `right` into `left`'s pixel space before OCR patch verification.

    Computes registration once at `RENDER_DPI` (96 DPI) and scales translation to `dpi`
    so `compare_visual()` can reuse the exact same registration without redundant ORB/SIFT/ECC work.
    """
    hl, wl = left.shape[:2]
    identity_mat = np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype=np.float64)
    if right.shape[:2] != (hl, wl):
        right_rs = cv2.resize(right, (wl, hl), interpolation=cv2.INTER_AREA)
    else:
        right_rs = right

    # Pure-Python unit-test shim guard (when real OpenCV warpAffine is absent)
    if not hasattr(cv2, "warpAffine"):
        return right_rs, identity_mat, False

    same_dim = abs(old_size[0] - new_size[0]) <= 2.0 and abs(old_size[1] - new_size[1]) <= 2.0
    if same_dim and np.array_equal(left, right_rs):
        return right_rs, identity_mat, False

    # Downsample to RENDER_DPI (96 DPI) once for fast registration & cross-stage cache sharing
    if dpi > RENDER_DPI and hl > 64 and wl > 64:
        ds = RENDER_DPI / float(dpi)
        w96 = max(32, int(round(wl * ds)))
        h96 = max(32, int(round(hl * ds)))
        left_96 = cv2.resize(left, (w96, h96), interpolation=cv2.INTER_AREA)
        right_96 = cv2.resize(right_rs, (w96, h96), interpolation=cv2.INTER_AREA)
    else:
        w96, h96 = wl, hl
        left_96, right_96 = left, right_rs

    ssim_id = _ssim(left_96, right_96)
    mad_id = _mean_abs(left_96, right_96)
    if same_dim and ssim_id >= 0.992:
        if cache_out is not None:
            cache_out.update(
                {
                    "policy": policy,
                    "shape96": (h96, w96),
                    "mat96": identity_mat.copy(),
                    "dx": 0.0,
                    "dy": 0.0,
                    "rot": 0.0,
                    "scale": 1.0,
                    "ssim_before": ssim_id,
                    "mad_before": mad_id,
                    "ssim_after": ssim_id,
                    "mad_after": mad_id,
                    "audit": {
                        "policy": policy,
                        "transformType": "identity",
                        "transformMatrix": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
                        "inlierRatio": None,
                        "quadrantCoverage": None,
                        "correlationBefore": round(ssim_id, 4),
                        "correlationAfter": round(ssim_id, 4),
                        "accepted": False,
                        "fallbackReason": "high_initial_similarity_skip",
                    },
                }
            )
        return right_rs, identity_mat, False

    best_mat_96 = identity_mat
    best_ssim = ssim_id
    accepted = False

    try:
        aligned_96, mat_adv_96, dx96, dy96, rot96, sc96, audit_adv = _register_with_audit(
            left_96,
            right_96,
            policy=policy,
            ssim_before=ssim_id,
        )
        ssim_after_96 = float(audit_adv.get("correlationAfter") or ssim_id) if audit_adv.get("accepted") else ssim_id
        mad_after_96 = _mean_abs(left_96, aligned_96) if audit_adv.get("accepted") else mad_id
        if cache_out is not None:
            cache_out.update(
                {
                    "policy": policy,
                    "shape96": (h96, w96),
                    "mat96": mat_adv_96.copy(),
                    "dx": dx96,
                    "dy": dy96,
                    "rot": rot96,
                    "scale": sc96,
                    "ssim_before": ssim_id,
                    "mad_before": mad_id,
                    "ssim_after": ssim_after_96,
                    "mad_after": mad_after_96,
                    "audit": audit_adv,
                }
            )
        if audit_adv.get("accepted") and ssim_after_96 > best_ssim:
            best_mat_96 = mat_adv_96
            best_ssim = ssim_after_96
            accepted = True
    except Exception:
        pass

    # Content-bbox margin normalization fallback (on 96 DPI pair; helpful when white margins differ strongly
    # and sparse/low-texture pages fail keypoint quadrant coverage).
    if not accepted:
        try:
            cb_l = _detect_content_bbox_px(left_96)
            cb_r = _detect_content_bbox_px(right_96)
            lw_cb = max(1, cb_l[2] - cb_l[0])
            lh_cb = max(1, cb_l[3] - cb_l[1])
            rw_cb = max(1, cb_r[2] - cb_r[0])
            rh_cb = max(1, cb_r[3] - cb_r[1])
            sx = lw_cb / float(rw_cb)
            sy = lh_cb / float(rh_cb)
            margin_delta = (
                abs(cb_l[0] - cb_r[0]) / float(max(1, w96))
                + abs(cb_l[1] - cb_r[1]) / float(max(1, h96))
                + abs(sx - 1.0)
                + abs(sy - 1.0)
            )
            if margin_delta >= 0.03 and 0.82 <= sx <= 1.22 and 0.82 <= sy <= 1.22:
                tx = float(cb_l[0]) - sx * float(cb_r[0])
                ty = float(cb_l[1]) - sy * float(cb_r[1])
                cb_mat_96 = np.array([[sx, 0.0, tx], [0.0, sy, ty]], dtype=np.float64)
                if abs(tx) <= 0.35 * w96 and abs(ty) <= 0.35 * h96:
                    warped_cb_96 = cv2.warpAffine(
                        right_96,
                        cb_mat_96.astype(np.float32),
                        (w96, h96),
                        flags=cv2.INTER_LINEAR,
                        borderMode=cv2.BORDER_REPLICATE,
                    )
                    ssim_cb = _ssim(left_96, warped_cb_96)
                    if ssim_cb > best_ssim + 0.015:
                        best_mat_96 = cb_mat_96
                        best_ssim = ssim_cb
                        accepted = True
        except Exception:
            pass

    if not accepted:
        return right_rs, identity_mat, False

    best_mat = best_mat_96.copy()
    if w96 != wl or h96 != hl:
        best_mat[0, 2] *= wl / float(max(1, w96))
        best_mat[1, 2] *= hl / float(max(1, h96))
    best_img = cv2.warpAffine(
        right_rs,
        best_mat.astype(np.float32),
        (wl, hl),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )
    return best_img, best_mat, True


def _tol_diff_1px_gray(g1: np.ndarray, g2: np.ndarray) -> np.ndarray:
    """1-pixel morphological-envelope grayscale difference (absorbs 1px raster-vs-vector AA halo)."""
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    a = g1.astype(np.float32)
    b = g2.astype(np.float32)
    a_u8 = np.clip(a, 0, 255).astype(np.uint8)
    b_u8 = np.clip(b, 0, 255).astype(np.uint8)
    b_min = cv2.erode(b_u8, k).astype(np.float32)
    b_max = cv2.dilate(b_u8, k).astype(np.float32)
    a_min = cv2.erode(a_u8, k).astype(np.float32)
    a_max = cv2.dilate(a_u8, k).astype(np.float32)
    d1 = np.maximum(0.0, a - b_max) + np.maximum(0.0, b_min - a)
    d2 = np.maximum(0.0, b - a_max) + np.maximum(0.0, a_min - b)
    return np.maximum(d1, d2)


def _min_subwindow_ncc(
    ga_b: np.ndarray,
    gb_b: np.ndarray,
    *,
    win_w: int,
    step: int,
    fallback: float,
    early_stop_below: float = -2.0,
) -> float:
    """Scan character-scale horizontal windows inside an aligned patch so a single altered digit/char
    inside a wider text line CANNOT hide behind high whole-line correlation."""
    ph, pw = ga_b.shape[:2]
    if pw <= win_w + 4 or ph < 4:
        return fallback
    min_sc = fallback
    for sx in range(0, pw - win_w + 1, max(6, step)):
        sa = ga_b[:, sx : sx + win_w]
        sb = gb_b[:, sx : sx + win_w]
        if float(np.std(sa)) < 6.0 and float(np.std(sb)) < 6.0:
            continue
        sa_f = sa.astype(np.float32) - float(np.mean(sa))
        sb_f = sb.astype(np.float32) - float(np.mean(sb))
        denom = float(np.linalg.norm(sa_f) * np.linalg.norm(sb_f))
        sc = float(np.sum(sa_f * sb_f) / denom) if denom > 1e-5 else 0.0
        if sc < min_sc:
            min_sc = sc
            if min_sc < early_stop_below:
                return min_sc
    return min_sc


def _compare_visual_patch_arrays(
    patch_old_bgr: np.ndarray,
    search_new_bgr: np.ndarray,
    *,
    strict_critical_tokens: bool = False,
) -> tuple[bool, dict[str, float]]:
    """Micro-align patch_old inside search_new and decide whether the rendered pixels are visually identical.
    Returns (is_visually_identical, metrics). Uses strict localized blurred-peak & character-scale
    sub-window NCC guardrails so genuine 1-digit/1-char/1-negation edits are NEVER suppressed while
    OCR hallucinations (RUI vs RUF / RU, JBIG2 vs vector typos) are eliminated.
    """
    if patch_old_bgr.size == 0 or search_new_bgr.size == 0:
        return False, {}
    ph, pw = patch_old_bgr.shape[:2]
    sh, sw = search_new_bgr.shape[:2]
    if ph < 4 or pw < 4 or sh < ph or sw < pw:
        return False, {}

    g_old = cv2.cvtColor(patch_old_bgr, cv2.COLOR_BGR2GRAY) if patch_old_bgr.ndim == 3 else patch_old_bgr
    g_search = cv2.cvtColor(search_new_bgr, cv2.COLOR_BGR2GRAY) if search_new_bgr.ndim == 3 else search_new_bgr

    std_old = float(np.std(g_old))
    if std_old < 1.5:
        # Nearly uniform patch on left; inspect centered crop on right directly.
        cy0 = max(0, (sh - ph) // 2)
        cx0 = max(0, (sw - pw) // 2)
        g_best = g_search[cy0 : cy0 + ph, cx0 : cx0 + pw]
        std_new = float(np.std(g_best))
        diff = np.abs(g_old.astype(np.float32) - g_best.astype(np.float32))
        mad = float(np.mean(diff))
        peak = float(np.max(cv2.GaussianBlur(diff, (3, 3), 0.8))) if min(ph, pw) >= 3 else float(np.max(diff))
        is_same = std_new < 2.5 and mad <= 4.0 and peak <= 10.0
        return is_same, {"ncc": 1.0 if is_same else 0.0, "ssim": 1.0 if is_same else 0.0, "mad": round(mad, 2), "blurredPeak": round(peak, 2)}

    try:
        res = cv2.matchTemplate(g_search, g_old, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
    except Exception:
        return False, {}

    ncc = float(max_val)
    if not np.isfinite(ncc):
        ncc = 0.0
    bx, by = int(max_loc[0]), int(max_loc[1])
    g_best = g_search[by : by + ph, bx : bx + pw]
    if g_best.shape != g_old.shape:
        return False, {}

    # Compensate tiny global exposure/tint offset between PDF compressors (capped to ±12 gray levels)
    # without ever masking localized ink/glyph differences.
    mean_shift = float(np.clip(np.mean(g_best.astype(np.float32)) - np.mean(g_old.astype(np.float32)), -12.0, 12.0))
    g_best_adj = np.clip(g_best.astype(np.float32) - mean_shift, 0.0, 255.0)
    abs_diff = np.abs(g_old.astype(np.float32) - g_best_adj)
    mad = float(np.mean(abs_diff))
    blurred_peak = float(np.max(cv2.GaussianBlur(abs_diff, (3, 3), 0.8))) if min(ph, pw) >= 3 else float(np.max(abs_diff))
    # Only compute 5-blur SSIM when raw_pass is still possible or strict_critical_tokens needs it
    need_ssim = strict_critical_tokens or (ncc >= 0.88 and mad <= 10.0 and blurred_peak <= 24.0)
    ssim = _patch_ssim_gray(g_old, g_best_adj) if need_ssim else max(0.0, ncc)

    raw_pass = (
        (ncc >= 0.95 and ssim >= 0.94 and mad <= 5.0 and blurred_peak <= 14.0)
        if strict_critical_tokens
        else (ncc >= 0.88 and ssim >= 0.85 and mad <= 10.0 and blurred_peak <= 24.0)
    )
    if raw_pass:
        return True, {
            "ncc": round(ncc, 4),
            "blurNcc": round(ncc, 4),
            "subNcc": round(ncc, 4),
            "ssim": round(ssim, 4),
            "mad": round(mad, 2),
            "blurredPeak": round(blurred_peak, 2),
            "tolPeak1px": round(blurred_peak, 2),
        }

    # Cross-renderer contrast/anti-aliasing robust check (requires real OpenCV + NumPy)
    blur_ncc = ncc
    sub_ncc = ncc
    tol_peak_1px = blurred_peak
    has_real_cv = hasattr(cv2, "getStructuringElement") and hasattr(cv2, "erode") and hasattr(np, "linalg")
    if has_real_cv and min(ph, pw) >= 8:
        try:
            ga_b = cv2.GaussianBlur(g_old, (3, 3), 0.7)
            gb_b = cv2.GaussianBlur(g_search, (3, 3), 0.7)
            res_b = cv2.matchTemplate(gb_b, ga_b, cv2.TM_CCOEFF_NORMED)
            _, b_val, _, b_loc = cv2.minMaxLoc(res_b)
            if np.isfinite(b_val):
                blur_ncc = float(b_val)
                min_blur_req = 0.94 if strict_critical_tokens else 0.75
                if blur_ncc >= min_blur_req:
                    bbx, bby = int(b_loc[0]), int(b_loc[1])
                    gb_best_b = gb_b[bby : bby + ph, bbx : bbx + pw]
                    if gb_best_b.shape == ga_b.shape:
                        sub_w = 28 if strict_critical_tokens else 44
                        sub_step = 10 if strict_critical_tokens else 14
                        sub_req = 0.91 if strict_critical_tokens else 0.74
                        sub_ncc = _min_subwindow_ncc(
                            ga_b,
                            gb_best_b,
                            win_w=sub_w,
                            step=sub_step,
                            fallback=blur_ncc,
                            early_stop_below=sub_req,
                        )
                        if strict_critical_tokens and sub_ncc >= 0.91:
                            gb_best_raw = g_search[bby : bby + ph, bbx : bbx + pw]
                            m_shift_b = float(
                                np.clip(
                                    np.mean(gb_best_raw.astype(np.float32)) - np.mean(g_old.astype(np.float32)),
                                    -15.0,
                                    15.0,
                                )
                            )
                            gb_adj_b = np.clip(gb_best_raw.astype(np.float32) - m_shift_b, 0.0, 255.0)
                            td1 = _tol_diff_1px_gray(g_old, gb_adj_b)
                            tol_peak_1px = float(np.max(cv2.GaussianBlur(td1, (3, 3), 0.8)))
        except Exception:
            pass

    metrics = {
        "ncc": round(ncc, 4),
        "blurNcc": round(blur_ncc, 4),
        "subNcc": round(sub_ncc, 4),
        "ssim": round(ssim, 4),
        "mad": round(mad, 2),
        "blurredPeak": round(blurred_peak, 2),
        "tolPeak1px": round(tol_peak_1px, 2),
    }
    if strict_critical_tokens:
        # Cross-renderer strict pass (never passes 15->18 [28px subNcc<0.85], 10000->10001 [0.66],
        # or 不承担->仅承担 [0.69], while passing identical raster-vs-vector / watercolor lines).
        strict_tol_pass = has_real_cv and blur_ncc >= 0.94 and (
            (sub_ncc >= 0.91 and ssim >= 0.70 and tol_peak_1px <= 35.0)
            or (sub_ncc >= 0.93 and ssim >= 0.72 and tol_peak_1px <= 75.0)
        )
        visually_identical = strict_tol_pass
    else:
        # Cross-renderer (JBIG2 bitmap vs vector text, JPEG vs vector outlines) pass:
        # requires BOTH blurred tile NCC >= 0.80 AND every character-scale sub-window NCC >= 0.74.
        cross_renderer_pass = (
            has_real_cv
            and blur_ncc >= 0.80
            and sub_ncc >= 0.74
        )
        visually_identical = cross_renderer_pass
    return visually_identical, metrics


def _compare_visual_region_tiled(
    src_img: np.ndarray,
    tgt_img: np.ndarray,
    box_px: tuple[int, int, int, int],
    *,
    max_shift: int,
    pad: int,
    strict_critical_tokens: bool,
) -> tuple[bool, dict[str, float]]:
    """Verify a local region by decomposing wide/multi-line clauses into overlapping local tiles
    (~110x32px) so slight line-height / kerning drift between OCR scans and vector PDFs is absorbed
    per tile while requiring ALL non-blank tiles to match (strict logical AND)."""
    hl, wl = src_img.shape[:2]
    tx0 = max(0, box_px[0] - pad)
    ty0 = max(0, box_px[1] - pad)
    tx1 = min(wl, box_px[2] + pad)
    ty1 = min(hl, box_px[3] + pad)
    pw = tx1 - tx0
    ph = ty1 - ty0
    if pw < 4 or ph < 4:
        return False, {}

    tile_w = 110
    tile_h = 34
    has_real_cv = hasattr(cv2, "getStructuringElement") and hasattr(np, "linalg")
    if (not has_real_cv) or (pw <= tile_w and ph <= tile_h):
        sx0 = max(0, tx0 - max_shift)
        sy0 = max(0, ty0 - max_shift)
        sx1 = min(wl, tx1 + max_shift)
        sy1 = min(hl, ty1 + max_shift)
        return _compare_visual_patch_arrays(
            src_img[ty0:ty1, tx0:tx1],
            tgt_img[sy0:sy1, sx0:sx1],
            strict_critical_tokens=strict_critical_tokens,
        )

    # First check whole patch fast-path (passes immediately if already tightly aligned)
    sx0 = max(0, tx0 - max_shift)
    sy0 = max(0, ty0 - max_shift)
    sx1 = min(wl, tx1 + max_shift)
    sy1 = min(hl, ty1 + max_shift)
    whole_ok, whole_metrics = _compare_visual_patch_arrays(
        src_img[ty0:ty1, tx0:tx1],
        tgt_img[sy0:sy1, sx0:sx1],
        strict_critical_tokens=strict_critical_tokens,
    )
    if whole_ok:
        return True, whole_metrics

    # Decompose into overlapping single-line/local tiles; ALL active tiles MUST pass.
    worst_ncc = 1.0
    worst_blur_ncc = 1.0
    worst_sub_ncc = 1.0
    worst_ssim = 1.0
    worst_peak = 0.0
    active_tiles = 0
    all_pass = True

    step_y = max(16, tile_h - 6)
    step_x = max(44, tile_w - 16)
    for yy in range(ty0, ty1, step_y):
        yy1 = min(ty1, yy + tile_h)
        if yy1 - yy < 10:
            if yy > ty0:
                continue
            yy1 = min(hl, yy + 10)
        for xx in range(tx0, tx1, step_x):
            xx1 = min(tx1, xx + tile_w)
            if xx1 - xx < 16:
                if xx > tx0:
                    continue
                xx1 = min(wl, xx + 16)
            sub_patch = src_img[yy:yy1, xx:xx1]
            sub_g = cv2.cvtColor(sub_patch, cv2.COLOR_BGR2GRAY) if sub_patch.ndim == 3 else sub_patch
            if float(np.std(sub_g)) < 2.0:
                continue
            active_tiles += 1
            tsx0 = max(0, xx - max_shift)
            tsy0 = max(0, yy - max_shift)
            tsx1 = min(wl, xx1 + max_shift)
            tsy1 = min(hl, yy1 + max_shift)
            ok_t, m_t = _compare_visual_patch_arrays(
                sub_patch,
                tgt_img[tsy0:tsy1, tsx0:tsx1],
                strict_critical_tokens=strict_critical_tokens,
            )
            if m_t:
                worst_ncc = min(worst_ncc, float(m_t.get("ncc", 0.0)))
                worst_blur_ncc = min(worst_blur_ncc, float(m_t.get("blurNcc", 0.0)))
                worst_sub_ncc = min(worst_sub_ncc, float(m_t.get("subNcc", 0.0)))
                worst_ssim = min(worst_ssim, float(m_t.get("ssim", 0.0)))
                worst_peak = max(worst_peak, float(m_t.get("tolPeak1px", m_t.get("blurredPeak", 0.0))))
            if not ok_t:
                all_pass = False
                break
        if not all_pass:
            break

    if active_tiles == 0:
        return whole_ok, whole_metrics
    tiled_metrics = {
        "tiles": active_tiles,
        "ncc": round(worst_ncc, 4),
        "blurNcc": round(worst_blur_ncc, 4),
        "subNcc": round(worst_sub_ncc, 4),
        "ssim": round(worst_ssim, 4),
        "tolPeak1px": round(worst_peak, 2),
    }
    return all_pass, tiled_metrics


def _map_px_box_affine(
    box_px: tuple[int, int, int, int],
    mat_2x3: np.ndarray,
    wl: int,
    hl: int,
) -> tuple[int, int, int, int] | None:
    x0, y0, x1, y1 = box_px
    corners = np.array(
        [[x0, y0, 1.0], [x1, y0, 1.0], [x1, y1, 1.0], [x0, y1, 1.0]],
        dtype=np.float64,
    )
    mapped = corners @ mat_2x3.T
    mx0 = max(0, min(wl - 1, int(round(float(np.min(mapped[:, 0]))))))
    my0 = max(0, min(hl - 1, int(round(float(np.min(mapped[:, 1]))))))
    mx1 = max(mx0 + 1, min(wl, int(round(float(np.max(mapped[:, 0]))))))
    my1 = max(my0 + 1, min(hl, int(round(float(np.max(mapped[:, 1]))))))
    if mx1 - mx0 < 4 or my1 - my0 < 4:
        return None
    return (mx0, my0, mx1, my1)


def _pdf_box_to_px(
    box_pdf: dict[str, Any] | None,
    page_size: tuple[float, float],
    img_w: int,
    img_h: int,
) -> tuple[int, int, int, int] | None:
    if not isinstance(box_pdf, dict) or page_size[0] <= 0 or page_size[1] <= 0:
        return None
    try:
        x0 = float(box_pdf["x0"]) / page_size[0] * img_w
        y0 = float(box_pdf["y0"]) / page_size[1] * img_h
        x1 = float(box_pdf["x1"]) / page_size[0] * img_w
        y1 = float(box_pdf["y1"]) / page_size[1] * img_h
    except (KeyError, TypeError, ValueError):
        return None
    ix0 = max(0, min(img_w - 1, int(round(x0))))
    iy0 = max(0, min(img_h - 1, int(round(y0))))
    ix1 = max(ix0 + 1, min(img_w, int(round(x1))))
    iy1 = max(iy0 + 1, min(img_h, int(round(y1))))
    if ix1 - ix0 < 4 or iy1 - iy0 < 4:
        return None
    return (ix0, iy0, ix1, iy1)


def _is_duplex_top_corner_box(box_px: tuple[int, int, int, int], wl: int, hl: int) -> bool:
    if wl <= 0 or hl <= 0:
        return False
    x0, y0, x1, y1 = box_px
    in_top = (y1 / float(hl)) <= 0.16
    in_corner = (x1 / float(wl)) <= 0.45 or (x0 / float(wl)) >= 0.55
    return in_top and in_corner


def _mirror_box_horiz(box_px: tuple[int, int, int, int], wl: int) -> tuple[int, int, int, int]:
    x0, y0, x1, y1 = box_px
    mx0 = max(0, wl - x1)
    mx1 = min(wl, wl - x0)
    return (mx0, y0, max(mx0 + 4, mx1), y1)


def _match_top_header_multiscale(
    patch_bgr: np.ndarray,
    top_band_bgr: np.ndarray,
    *,
    scales: tuple[float, ...] = (1.0, 0.95, 1.05, 0.90, 1.10),
) -> tuple[bool, dict[str, float]]:
    """Match a top-margin letterhead patch across the full top band with bounded ±10% scale tolerance
    (handles duplex left<->right flips and cross-template letterhead scale differences)."""
    ph, pw = patch_bgr.shape[:2]
    bh, bw = top_band_bgr.shape[:2]
    if ph < 4 or pw < 4 or bh < 6 or bw < 6:
        return False, {}
    best_metrics: dict[str, float] = {}
    best_ncc = -1.0
    for sc in scales:
        tw = max(4, int(round(pw * sc)))
        th = max(4, int(round(ph * sc)))
        if th > bh or tw > bw:
            continue
        tmpl = patch_bgr if abs(sc - 1.0) < 1e-3 else cv2.resize(patch_bgr, (tw, th), interpolation=cv2.INTER_AREA)
        ok, m = _compare_visual_patch_arrays(tmpl, top_band_bgr, strict_critical_tokens=False)
        bncc = float(m.get("blurNcc", m.get("ncc", 0.0)))
        sncc = float(m.get("subNcc", bncc))
        if bncc > best_ncc:
            best_ncc = bncc
            best_metrics = m
        if ok or (bncc >= 0.78 and sncc >= 0.62):
            return True, m
    return False, best_metrics


def _filter_localized_visual_residuals(
    left: np.ndarray,
    aligned: np.ndarray,
    boxes_pdf: list[list[float]],
    old_size: tuple[float, float],
    dpi: int,
    *,
    is_cross_renderer: bool,
    unwarped_right: np.ndarray | None = None,
) -> list[list[float]]:
    """Filter visual residual boxes against localized anti-aliasing/chroma/drift/chrome ghosts
    while strictly preserving genuine painted patches, altered text/numbers, and missing/added stamps."""
    if not boxes_pdf or not is_cross_renderer:
        return boxes_pdf
    has_real_cv = hasattr(cv2, "getStructuringElement") and hasattr(np, "linalg")
    if not has_real_cv:
        return boxes_pdf

    hl, wl = left.shape[:2]
    pw_pt, ph_pt = float(old_size[0] or 1.0), float(old_size[1] or 1.0)
    sx = wl / pw_pt
    sy = hl / ph_pt
    top_band_h = min(hl, max(24, int(round(0.18 * hl))))
    kept: list[list[float]] = []

    for box in boxes_pdf:
        bx0, by0, bx1, by1 = [float(v) for v in box[:4]]
        area_ratio = max(0.0, bx1 - bx0) * max(0.0, by1 - by0) / max(1.0, pw_pt * ph_pt)
        # Never emit giant >=45% page-covering visual residual blobs
        if area_ratio >= 0.45:
            continue
        # Outer 6.5% vertical margin sidebar ribbon chrome (duplex-flipped section tabs)
        if (bx1 / pw_pt <= 0.065 or bx0 / pw_pt >= 0.935) and ((bx1 - bx0) / pw_pt <= 0.065):
            continue

        px0 = max(0, min(wl - 1, int(round(bx0 * sx))))
        py0 = max(0, min(hl - 1, int(round(by0 * sy))))
        px1 = max(px0 + 1, min(wl, int(round(bx1 * sx))))
        py1 = max(py0 + 1, min(hl, int(round(by1 * sy))))
        cw, ch = px1 - px0, py1 - py0
        if cw < 4 or ch < 4:
            continue

        # Local micro-alignment sanity check (±8px at 96 DPI): suppresses tiny JPEG chroma ringing
        # (e.g. gold RUI icon dots on P.2/P.65) and minor line-height/font-width drift on identical text,
        # while genuine stamps/painted patches/glyph edits have low grayscale correlation and are KEPT.
        local_shift = 8 if max(cw, ch) <= 220 else 10
        ok_local, m_local = _compare_visual_region_tiled(
            left,
            aligned,
            (px0, py0, px1, py1),
            max_shift=local_shift,
            pad=3,
            strict_critical_tokens=False,
        )
        if ok_local and float(m_local.get("blurNcc", 0.0)) >= 0.84 and float(m_local.get("subNcc", 0.0)) >= 0.78:
            continue

        # Tiny chromatic icon/bullet JPEG 4:2:0 subsampling noise (e.g. pale gold RUI dots on P.2/P.65):
        # pad the crop before computing the 2px grayscale envelope so 4-6px thin slivers see real neighbors.
        if cw * ch < 550 and min(cw, ch) <= 20:
            if float(m_local.get("blurNcc", 0.0)) >= 0.75:
                continue
            gp = 4
            gy0, gy1 = max(0, py0 - gp), min(hl, py1 + gp)
            gx0, gx1 = max(0, px0 - gp), min(wl, px1 + gp)
            g_l = cv2.cvtColor(left[gy0:gy1, gx0:gx1], cv2.COLOR_BGR2GRAY)
            g_r = cv2.cvtColor(aligned[gy0:gy1, gx0:gx1], cv2.COLOR_BGR2GRAY)
            k5 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
            g_r_min = cv2.erode(g_r, k5).astype(np.float32)
            g_r_max = cv2.dilate(g_r, k5).astype(np.float32)
            g_l_min = cv2.erode(g_l, k5).astype(np.float32)
            g_l_max = cv2.dilate(g_l, k5).astype(np.float32)
            gl_f = g_l.astype(np.float32)
            gr_f = g_r.astype(np.float32)
            gtol_full = np.maximum(
                np.maximum(0.0, gl_f - g_r_max) + np.maximum(0.0, g_r_min - gl_f),
                np.maximum(0.0, gr_f - g_l_max) + np.maximum(0.0, g_l_min - gr_f),
            )
            iy0, iy1 = py0 - gy0, py1 - gy0
            ix0, ix1 = px0 - gx0, px1 - gx0
            gtol = gtol_full[iy0:iy1, ix0:ix1]
            gtol_peak = float(np.max(cv2.GaussianBlur(gtol, (3, 3), 0.8))) if min(gtol.shape[:2]) >= 3 else float(np.max(gtol))
            if gtol_peak <= 28.0:
                continue

        # Top marginal header/letterhead zone (top 16%): check full top band on both aligned and
        # unwarped right images with bounded ±6% scale tolerance.
        if _is_duplex_top_corner_box((px0, py0, px1, py1), wl, hl) and ch < top_band_h:
            matched_hdr = False
            for cand_img in (aligned, unwarped_right):
                if cand_img is None or cand_img.shape[:2] != (hl, wl):
                    continue
                ok_hdr, m_hdr = _match_top_header_multiscale(
                    left[py0:py1, px0:px1],
                    cand_img[0:top_band_h, 0:wl],
                )
                if ok_hdr and float(m_hdr.get("blurNcc", 0.0)) >= 0.80:
                    matched_hdr = True
                    break
            if matched_hdr:
                continue

        kept.append(box)
    return kept


def verify_ocr_diffs_visually(
    diffs: list[dict[str, Any]],
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
    *,
    old_session: Any,
    new_session: Any,
    dpi: int = OCR_VERIFY_DPI,
    suppressed_out: list[dict[str, Any]] | None = None,
    registration_cache: dict[tuple[int, int], dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Visual Pixel Cross-Verification Gate for OCR-involved diffs on 1:1 paired pages.

    1) Globally aligns `right` into `left`'s pixel space via affine/content-bbox registration
       before cropping patches (eliminating white-margin scale & translation failures on P.2/P.55-P.66).
    2) Verifies OCR-involved text/business_content/numeric diffs (including single-sided native
       insert/delete on OCR-backed paired pages) using tiled blurred-NCC + character-scale sub-window
       guardrails so genuine 1-digit/1-negation/1-char edits are NEVER suppressed.
    3) Verifies duplex-flipped top-corner letterhead logos via horizontal mirror check.
    4) Verifies OCR `layout|position` diffs after global page registration to remove white-margin noise.
    Pure native-vs-native text diffs are NEVER modified.
    """
    if not diffs or old_session is None or new_session is None:
        return diffs

    old_map = {int(p["pageNumber"]): p for p in old_pages}
    new_map = {int(p["pageNumber"]): p for p in new_pages}
    confident_pairs: dict[tuple[int, int], tuple[dict[str, Any], dict[str, Any]]] = {}
    for pair in pairs:
        if pair.get("relation") == "one_to_one" and pair.get("confident"):
            op = pair.get("oldPage")
            np_no = pair.get("newPage")
            if op is not None and np_no is not None and int(op) in old_map and int(np_no) in new_map:
                old_p = old_map[int(op)]
                new_p = new_map[int(np_no)]
                old_sz = (float(old_p["width"]), float(old_p["height"]))
                new_sz = (float(new_p["width"]), float(new_p["height"]))
                if _check_geometry_compatibility(old_sz, new_sz)[0]:
                    confident_pairs[(int(op), int(np_no))] = (old_p, new_p)

    if not confident_pairs:
        return diffs

    candidates_by_pair: dict[tuple[int, int], list[int]] = {}
    for idx, diff in enumerate(diffs):
        dtype = str(diff.get("diffType") or "")
        ev = diff.get("evidence") or {}
        kind = str(ev.get("kind") or "")
        is_text_diff = dtype in {"text", "business_content", "numeric"}
        is_pos_diff = dtype == "layout" and kind in {"position", "global_margin_shift", "anchor_band_shift"}
        if not (is_text_diff or is_pos_diff):
            continue
        op = diff.get("oldPage")
        np_no = diff.get("newPage")
        if op is None or np_no is None:
            continue
        key = (int(op), int(np_no))
        if key not in confident_pairs:
            continue
        old_p, new_p = confident_pairs[key]
        old_src = str(ev.get("oldSource") or "")
        new_src = str(ev.get("newSource") or "")
        # Never touch pure native-vs-native text/position diffs.
        if old_src == "native" and new_src == "native":
            continue
        old_has_ocr = bool(old_p.get("ocrBlocks"))
        new_has_ocr = bool(new_p.get("ocrBlocks"))
        is_ocr_diff = (
            bool(ev.get("hasOcrSource"))
            or (old_src == "" and new_src == "native" and old_has_ocr)
            or (new_src == "" and old_src == "native" and new_has_ocr)
            or (not old_src and not new_src and (old_has_ocr or new_has_ocr))
        )
        if not is_ocr_diff:
            continue
        if not (diff.get("oldBBoxPdf") or diff.get("newBBoxPdf")):
            continue
        candidates_by_pair.setdefault(key, []).append(idx)

    if not candidates_by_pair:
        return diffs

    suppressed_indices: set[int] = set()
    old_render_lock = threading.Lock()
    new_render_lock = threading.Lock()
    reg_cache_lock = threading.Lock()

    def _verify_pair(
        item: tuple[tuple[int, int], list[int]],
    ) -> tuple[set[int], list[dict[str, Any]]]:
        (old_no, new_no), idxs = item
        local_suppressed: set[int] = set()
        local_suppressed_records: list[dict[str, Any]] = []
        old_p, new_p = confident_pairs[(old_no, new_no)]
        old_sz = (float(old_p["width"]), float(old_p["height"]))
        new_sz = (float(new_p["width"]), float(new_p["height"]))
        try:
            with old_render_lock:
                left = old_session.render_page(old_no, dpi, cache=False, copy=False)
            with new_render_lock:
                right = new_session.render_page(new_no, dpi, cache=False, copy=False)
        except Exception:
            return local_suppressed, local_suppressed_records
        if left is None or right is None or left.size == 0 or right.size == 0:
            return local_suppressed, local_suppressed_records
        hl, wl = left.shape[:2]
        right_rs = (
            cv2.resize(right, (wl, hl), interpolation=cv2.INTER_AREA)
            if right.shape[:2] != (hl, wl)
            else right
        )
        pair_policy = _select_registration_policy(old_p, new_p, "auto")
        if pair_policy == "strict":
            pair_policy = "conservative"
        pair_cache_entry: dict[str, Any] = {}
        aligned_right, mat_r2l, reg_accepted = _align_page_pair_for_ocr(
            left,
            right_rs,
            old_sz,
            new_sz,
            policy=pair_policy,
            cache_out=pair_cache_entry if registration_cache is not None else None,
            dpi=dpi,
        )
        if registration_cache is not None and pair_cache_entry:
            with reg_cache_lock:
                registration_cache[(old_no, new_no)] = pair_cache_entry
        top_band_h = min(hl, max(32, int(round(0.18 * hl))))

        max_shift = max(12, min(28, int(round(0.025 * min(wl, hl)))))
        pad = 4
        page_area = float(max(1, wl * hl))

        for idx in idxs:
            diff = diffs[idx]
            ev = diff.setdefault("evidence", {})
            old_px = _pdf_box_to_px(diff.get("oldBBoxPdf"), old_sz, wl, hl)
            raw_new_px = _pdf_box_to_px(diff.get("newBBoxPdf"), new_sz, wl, hl)
            mapped_new_px = (
                _map_px_box_affine(raw_new_px, mat_r2l, wl, hl)
                if (raw_new_px is not None and reg_accepted)
                else raw_new_px
            )

            # OCR-involved layout shift diffs (`position` / `global_margin_shift` / `anchor_band_shift`)
            # on pages with accepted global margin/scale registration: if blocks align after registration,
            # suppress redundant white-margin shift noise (visual_shift already captures global page shift).
            if diff.get("diffType") == "layout" and ev.get("kind") in {"position", "global_margin_shift", "anchor_band_shift"}:
                tol_px = max(14.0, 0.016 * max(wl, hl))
                if reg_accepted and ev.get("kind") == "position" and old_px is not None and mapped_new_px is not None:
                    post_dx = abs(old_px[0] - mapped_new_px[0])
                    post_dy = abs(old_px[1] - mapped_new_px[1])
                    if post_dx <= tol_px and post_dy <= tol_px:
                        local_suppressed.add(idx)
                        if suppressed_out is not None:
                            local_suppressed_records.append(
                                {
                                    "oldPage": old_no,
                                    "newPage": new_no,
                                    "oldText": diff.get("oldText") or "",
                                    "newText": diff.get("newText") or "",
                                    "reason": "ocr_position_explained_by_page_registration",
                                    "metrics": {"postDx": round(post_dx, 2), "postDy": round(post_dy, 2)},
                                }
                            )
                elif reg_accepted and ev.get("kind") in {"global_margin_shift", "anchor_band_shift"}:
                    mboxes = ev.get("memberBoxes") or []
                    if mboxes and all(
                        (
                            (ob_p := _pdf_box_to_px(mb.get("oldBBoxPdf"), old_sz, wl, hl)) is not None
                            and (nb_r := _pdf_box_to_px(mb.get("newBBoxPdf"), new_sz, wl, hl)) is not None
                            and (nb_m := _map_px_box_affine(nb_r, mat_r2l, wl, hl)) is not None
                            and abs(ob_p[0] - nb_m[0]) <= tol_px
                            and abs(ob_p[1] - nb_m[1]) <= tol_px
                        )
                        for mb in mboxes
                        if isinstance(mb, dict)
                    ):
                        local_suppressed.add(idx)
                continue

            if old_px is None and mapped_new_px is None:
                continue

            if old_px is not None and mapped_new_px is not None:
                ocx = (old_px[0] + old_px[2]) / 2.0
                ocy = (old_px[1] + old_px[3]) / 2.0
                ncx = (mapped_new_px[0] + mapped_new_px[2]) / 2.0
                ncy = (mapped_new_px[1] + mapped_new_px[3]) / 2.0
                if abs(ocx - ncx) <= 0.12 * wl and abs(ocy - ncy) <= 0.06 * hl:
                    ref_px = (
                        min(old_px[0], mapped_new_px[0]),
                        min(old_px[1], mapped_new_px[1]),
                        max(old_px[2], mapped_new_px[2]),
                        max(old_px[3], mapped_new_px[3]),
                    )
                    src_img, tgt_img = left, aligned_right
                else:
                    ref_px = old_px
                    src_img, tgt_img = left, aligned_right
            elif old_px is not None:
                ref_px = old_px
                src_img, tgt_img = left, aligned_right
            else:
                ref_px = mapped_new_px  # type: ignore[assignment]
                src_img, tgt_img = aligned_right, left

            box_area = float((ref_px[2] - ref_px[0]) * (ref_px[3] - ref_px[1]))
            if box_area > 0.45 * page_area:
                continue

            old_text_s = str(diff.get("oldText") or "")
            new_text_s = str(diff.get("newText") or "")
            strict_tokens = tokens_differ(old_text_s, new_text_s) or _negation_tokens_differ(old_text_s, new_text_s)

            is_same, metrics = _compare_visual_region_tiled(
                src_img,
                tgt_img,
                ref_px,
                max_shift=max_shift,
                pad=pad,
                strict_critical_tokens=strict_tokens,
            )

            # Top marginal letterhead check (top 16% corner, no differing numeric/negation tokens):
            # handles BOTH duplex odd/even corner flips (left <-> right) AND independently-anchored
            # letterhead templates (e.g., body scaled inside white margins while header stays full-bleed).
            if (
                not is_same
                and not strict_tokens
                and _is_duplex_top_corner_box(ref_px, wl, hl)
                and (ref_px[3] - ref_px[1] + 2 * pad) < top_band_h
            ):
                tx0 = max(0, ref_px[0] - pad)
                ty0 = max(0, ref_px[1] - pad)
                tx1 = min(wl, ref_px[2] + pad)
                ty1 = min(hl, ref_px[3] + pad)
                if src_img is left:
                    cand_targets = (aligned_right, right_rs)
                else:
                    # For new-side insert, also try cropping from unwarped right_rs at raw_new_px
                    cand_targets = (left,)
                for cand_t in cand_targets:
                    if cand_t is None or cand_t.shape[:2] != (hl, wl):
                        continue
                    hdr_ok, hdr_metrics = _match_top_header_multiscale(
                        src_img[ty0:ty1, tx0:tx1],
                        cand_t[0:top_band_h, 0:wl],
                    )
                    if hdr_ok:
                        is_same = True
                        metrics = {**hdr_metrics, "topHeaderBandMatched": 1.0}
                        break
                if not is_same and raw_new_px is not None and src_img is aligned_right:
                    rtx0 = max(0, raw_new_px[0] - pad)
                    rty0 = max(0, raw_new_px[1] - pad)
                    rtx1 = min(wl, raw_new_px[2] + pad)
                    rty1 = min(hl, raw_new_px[3] + pad)
                    if (rty1 - rty0) < top_band_h and (rtx1 - rtx0) >= 4:
                        hdr_ok, hdr_metrics = _match_top_header_multiscale(
                            right_rs[rty0:rty1, rtx0:rtx1],
                            left[0:top_band_h, 0:wl],
                        )
                        if hdr_ok:
                            is_same = True
                            metrics = {**hdr_metrics, "topHeaderBandMatched": 1.0}

            if metrics:
                ev["visualPatchMetrics"] = metrics
            if is_same:
                local_suppressed.add(idx)
                if suppressed_out is not None:
                    local_suppressed_records.append(
                        {
                            "oldPage": old_no,
                            "newPage": new_no,
                            "oldText": diff.get("oldText") or "",
                            "newText": diff.get("newText") or "",
                            "reason": "ocr_visual_patch_identical",
                            "metrics": metrics,
                        }
                    )
            else:
                ev["visualPatchVerified"] = True
                ev["visualCorroboration"] = 1.0
        return local_suppressed, local_suppressed_records

    pair_items = list(candidates_by_pair.items())
    max_workers = _resolve_visual_max_workers(len(pair_items))
    if max_workers >= 2:
        chunk_size = max_workers * 2
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            for start in range(0, len(pair_items), chunk_size):
                for loc_sup, loc_recs in pool.map(_verify_pair, pair_items[start : start + chunk_size]):
                    suppressed_indices.update(loc_sup)
                    if suppressed_out is not None and loc_recs:
                        suppressed_out.extend(loc_recs)
    else:
        for item in pair_items:
            loc_sup, loc_recs = _verify_pair(item)
            suppressed_indices.update(loc_sup)
            if suppressed_out is not None and loc_recs:
                suppressed_out.extend(loc_recs)

    if not suppressed_indices:
        return diffs
    return [d for i, d in enumerate(diffs) if i not in suppressed_indices]


_NON_TABLE_DRAWING_LIMIT = 40
_NATIVE_FAST_ESCALATE_TYPES = frozenset(
    {"graphic", "qr", "layout", "visual", "page_structure", "undetermined"}
)


def _is_opaque_nonwhite_fill(fill_str: str) -> bool:
    raw = str(fill_str or "").strip()
    if not raw:
        return False
    try:
        vals = [float(x) for x in raw.split(",") if x.strip()]
    except ValueError:
        return True
    if not vals:
        return False
    # Pure white / near-white background fills (>=0.96 across channels) do not occlude dark text
    return not all(v >= 0.96 for v in vals[:3])


def _has_vector_over_text_occlusion(page: dict[str, Any]) -> bool:
    """Detect opaque non-white vector shapes overlapping native text blocks (e.g. seqno/redaction masks)."""
    if page.get("vectorOcclusion"):
        return True
    blocks = page.get("blocks") or []
    drawings = page.get("drawings") or []
    if not blocks or not drawings:
        return False
    table_boxes = [
        t.get("bbox")
        for t in (list(page.get("tables") or []) + list(page.get("singleRowTableRegions") or []))
        if t.get("bbox") and len(t.get("bbox")) >= 4
    ]
    text_boxes = [
        b.get("bbox")
        for b in blocks
        if b.get("bbox") and len(b.get("bbox")) >= 4 and str(b.get("norm") or "")
    ]
    if not text_boxes:
        return False
    for d in drawings:
        if not _is_opaque_nonwhite_fill(str(d.get("fill") or "")):
            continue
        db = d.get("bbox")
        if not db or len(db) < 4:
            continue
        dw = float(db[2]) - float(db[0])
        dh = float(db[3]) - float(db[1])
        # Skip thin hairlines and table-row shading bands
        if min(dw, dh) <= 2.2 or dw < 4.0 or dh < 4.0:
            continue
        # Ignore full-width table header/zebra shading inside recognized tables
        cx = (float(db[0]) + float(db[2])) * 0.5
        cy = (float(db[1]) + float(db[3])) * 0.5
        if any(
            float(tb[0]) - 2.0 <= cx <= float(tb[2]) + 2.0
            and float(tb[1]) - 2.0 <= cy <= float(tb[3]) + 2.0
            for tb in table_boxes
        ):
            continue
        for tb in text_boxes:
            ix = min(float(db[2]), float(tb[2])) - max(float(db[0]), float(tb[0]))
            iy = min(float(db[3]), float(tb[3])) - max(float(db[1]), float(tb[1]))
            if ix > 2.0 and iy > 2.0:
                t_area = max(1.0, (float(tb[2]) - float(tb[0])) * (float(tb[3]) - float(tb[1])))
                if (ix * iy) / t_area >= 0.15:
                    return True
    return False


def _count_non_table_drawings(page: dict[str, Any]) -> int:
    drawings = page.get("drawings") or []
    if not drawings:
        return 0
    table_boxes = [
        t.get("bbox")
        for t in (list(page.get("tables") or []) + list(page.get("singleRowTableRegions") or []))
        if t.get("bbox") and len(t.get("bbox")) >= 4
    ]
    if not table_boxes:
        return len(drawings)
    count = 0
    for d in drawings:
        db = d.get("bbox")
        if not db or len(db) < 4:
            continue
        cx = (float(db[0]) + float(db[2])) * 0.5
        cy = (float(db[1]) + float(db[3])) * 0.5
        inside = any(
            float(tb[0]) - 3.0 <= cx <= float(tb[2]) + 3.0
            and float(tb[1]) - 3.0 <= cy <= float(tb[3]) + 3.0
            for tb in table_boxes
        )
        if not inside:
            count += 1
            if count > _NON_TABLE_DRAWING_LIMIT:
                return count
    return count


def _resolve_visual_max_workers(item_count: int) -> int:
    """Resolve visual thread pool size honoring per-worker budget when set by batch workers."""
    if item_count <= 1:
        return max(1, item_count)
    raw = (os.environ.get("PDF_COMPARE_WORKER_THREADS") or "").strip()
    if raw.isdigit() and int(raw) >= 1:
        budget = min(4, int(raw))
    else:
        budget = min(4, max(1, os.cpu_count() or 2))
    return max(1, min(budget, item_count))


def _evaluate_healthy_native_pair(
    old_page: dict[str, Any],
    new_page: dict[str, Any],
    pair_diffs: list[dict[str, Any]],
) -> tuple[bool, str]:
    """Fail-Closed predicate for native_roi_fast with explicit diagnostic reason.

    Returns `(True, "healthy_native_page_fast_path")` ONLY when both pages are clean healthy
    native vector pages with no OCR, no garbled fonts, no uncovered/uninspected images,
    no vector-over-text occlusion, no dense non-table vectors, and no graphic/QR/layout diff.
    """
    ow = float(old_page.get("width") or 0.0)
    oh = float(old_page.get("height") or 0.0)
    nw = float(new_page.get("width") or 0.0)
    nh = float(new_page.get("height") or 0.0)
    if abs(ow - nw) > 2.0 or abs(oh - nh) > 2.0:
        return False, "geometry_mismatch"
    if int(old_page.get("rotation") or 0) != int(new_page.get("rotation") or 0):
        return False, "rotation_mismatch"

    for page in (old_page, new_page):
        if not bool(page.get("textExtractable")):
            return False, "non_extractable_text"
        if int(page.get("charCount") or 0) < 20:
            return False, "low_char_count"
        if bool(page.get("garbledNativeText")):
            return False, "garbled_native_text"
        if page.get("error") or page.get("tableError") or page.get("ocrError") or page.get("qrError"):
            return False, "page_extract_error"
        if page.get("ocrBlocks") or bool(page.get("needsHybridOcr")):
            return False, "ocr_or_hybrid_page"
        if float(page.get("uncoveredImageRatio") or 0.0) >= 0.05:
            return False, "uncovered_image_ratio"
        if page.get("uncoveredImageBoxes") or page.get("smallUncoveredImageBoxes"):
            return False, "uncovered_image_boxes"
        if page.get("deferredLargeImageAudits"):
            return False, "deferred_large_image"
        if any(bool(t.get("boundaryUncertain")) for t in (page.get("tables") or [])):
            return False, "table_boundary_uncertain"
        if _count_non_table_drawings(page) > _NON_TABLE_DRAWING_LIMIT:
            return False, "dense_non_table_drawings"
        if _has_vector_over_text_occlusion(page):
            return False, "vector_over_text_occlusion"

    for diff in pair_diffs:
        dtype = str(diff.get("diffType") or "")
        if dtype in _NATIVE_FAST_ESCALATE_TYPES:
            return False, f"structural_diff_{dtype}"
        if dtype == "table_structure" and str(diff.get("risk") or "") == "high":
            return False, "structural_diff_table_structure_high"

    return True, "healthy_native_page_fast_path"


def _is_healthy_native_pair(
    old_page: dict[str, Any],
    new_page: dict[str, Any],
    pair_diffs: list[dict[str, Any]],
) -> bool:
    """Backward-compatible boolean wrapper around `_evaluate_healthy_native_pair`."""
    ok, _reason = _evaluate_healthy_native_pair(old_page, new_page, pair_diffs)
    return ok


def compare_visual(
    old_bytes: bytes,
    new_bytes: bytes,
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
    heatmap_dir: Path | None,
    *,
    explained_boxes: dict[tuple[int, int], tuple[list[list[float]], list[list[float]]]] | None = None,
    only_on_diff: bool = False,
    old_session: Any = None,
    new_session: Any = None,
    structural_diffs: list[dict[str, Any]] | None = None,
    registration_policy: str = "auto",
    registration_cache: dict[tuple[int, int], dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
    """P0-2 安全双通道视觉比对：并行输出 Original（原始位移/缩放）与 Registered（配准残差）证据。
    Engine v3.0: 在 native_roi_fast 模式下，健康原生页对经严格门禁校验后跳过全页 96 DPI 栅格化与特征配准。
    """
    from app.services.pdf_compare.session import DocumentSession

    confident = [pair for pair in pairs if pair["relation"] == "one_to_one" and pair.get("confident")]
    non_one_to_one = [
        pair
        for pair in pairs
        if pair.get("relation") in {"split_candidate", "merge_candidate", "nm_reflow_group", "uncertain", "unreadable"}
    ]
    if not confident:
        return [], [], ("skipped_by_mode" if non_one_to_one else "not_present")
    old_map = {int(page["pageNumber"]): page for page in old_pages}
    new_map = {int(page["pageNumber"]): page for page in new_pages}
    if heatmap_dir is not None:
        heatmap_dir.mkdir(parents=True, exist_ok=True)

    own_old = old_session is None
    own_new = new_session is None
    active_old = old_session or DocumentSession(old_bytes)
    active_new = new_session or DocumentSession(new_bytes)
    try:
        _ = active_old.doc
        _ = active_new.doc
    except Exception:
        if own_old:
            active_old.close()
        if own_new:
            active_new.close()
        return [], [], "failed"

    diffs_by_pair: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for item in structural_diffs or []:
        op = item.get("oldPage")
        np_no = item.get("newPage")
        if op and np_no:
            diffs_by_pair.setdefault((int(op), int(np_no)), []).append(item)

    visual_mode = resolve_feature_flags().visual_mode
    allow_native_fast = (
        visual_mode == "native_roi_fast"
        and structural_diffs is not None
    )

    diffs: list[dict[str, Any]] = []
    summaries: list[dict[str, Any]] = []
    old_render_lock = threading.Lock()
    new_render_lock = threading.Lock()
    png_params = [int(cv2.IMWRITE_PNG_COMPRESSION), 1]

    def _compare_one_pair(pair: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        local_diffs: list[dict[str, Any]] = []
        old_no = int(pair["oldPage"])
        new_no = int(pair["newPage"])
        old_page = old_map[old_no]
        new_page = new_map[new_no]
        old_size = (float(old_page["width"]), float(old_page["height"]))
        new_size = (float(new_page["width"]), float(new_page["height"]))
        geom_ok, geom_reason, geom_meta = _check_geometry_compatibility(old_size, new_size)
        if not geom_ok:
            return (
                {
                    "oldPage": old_no,
                    "newPage": new_no,
                    "visualStatus": "skipped_by_mode",
                    "skippedReason": geom_reason,
                    "ssimBefore": None,
                    "ssimAfter": None,
                    "meanAbsDiffBefore": None,
                    "meanAbsDiffAfter": None,
                    "shiftDx": 0.0,
                    "shiftDy": 0.0,
                    "rotationDeg": 0.0,
                    "scaleRatio": 1.0,
                    "heatmapBefore": "",
                    "heatmapAfter": "",
                    "registrationAudit": {
                        "policy": "blocked_geometry_mismatch",
                        "transformType": "none",
                        "transformMatrix": None,
                        "inlierRatio": None,
                        "quadrantCoverage": None,
                        "correlationBefore": None,
                        "correlationAfter": None,
                        "accepted": False,
                        "fallbackReason": geom_reason,
                        "geometryCheck": geom_meta,
                        "registrationFailed": True,
                    },
                },
                local_diffs,
            )

        pair_diffs = diffs_by_pair.get((old_no, new_no), [])
        fast_path_reason = "visual_mode_full" if not allow_native_fast else ""
        if allow_native_fast:
            fast_ok, fast_path_reason = _evaluate_healthy_native_pair(old_page, new_page, pair_diffs)
            if fast_ok:
                return (
                    {
                        "oldPage": old_no,
                        "newPage": new_no,
                        "visualStatus": "verified",
                        "visualMode": "native_roi_fast",
                        "nativeFastPath": True,
                        "fastPathReason": fast_path_reason,
                        "degradedReason": "",
                        "ssimBefore": None,
                        "ssimAfter": None,
                        "meanAbsDiffBefore": None,
                        "meanAbsDiffAfter": None,
                        "shiftDx": 0.0,
                        "shiftDy": 0.0,
                        "rotationDeg": 0.0,
                        "scaleRatio": 1.0,
                        "heatmapBefore": "",
                        "heatmapAfter": "",
                        "registrationAudit": {
                            "policy": "native_roi_fast",
                            "transformType": "skipped_healthy_native",
                            "transformMatrix": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
                            "inlierRatio": None,
                            "quadrantCoverage": None,
                            "correlationBefore": None,
                            "correlationAfter": None,
                            "accepted": False,
                            "fallbackReason": fast_path_reason,
                        },
                    },
                    local_diffs,
                )

        # 传入 cache=False, copy=False 以防百页长文档反复污染渲染缓存与复制大图矩阵
        try:
            with old_render_lock:
                left = active_old.render_page(old_no, RENDER_DPI, cache=False, copy=False)
            with new_render_lock:
                right = active_new.render_page(new_no, RENDER_DPI, cache=False, copy=False)
        except Exception:
            return (
                {
                    "oldPage": old_no,
                    "newPage": new_no,
                    "visualStatus": "failed",
                    "error": "render_failed",
                },
                local_diffs,
            )

        explained_old, explained_new = (explained_boxes or {}).get((old_no, new_no), ([], []))
        page_policy = _select_registration_policy(old_page, new_page, registration_policy)
        identity_mat = np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype=np.float64)

        fast_identical = False
        if left.shape == right.shape:
            if np.array_equal(left, right):
                fast_identical = True
                mad_before = 0.0
            else:
                abs_quick = cv2.absdiff(left, right)
                mad_before = float(np.mean(abs_quick))
                if mad_before < 0.35 and int(np.max(abs_quick)) < 12:
                    fast_identical = True

        if fast_identical:
            ssim_before = 1.0
            aligned = right
            final_mat = identity_mat
            dx = dy = rotation_deg = 0.0
            scale_ratio = 1.0
            ssim_after = 1.0
            mad_after = mad_before
            audit = {
                "policy": page_policy,
                "transformType": "identity",
                "transformMatrix": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
                "inlierRatio": None,
                "quadrantCoverage": None,
                "correlationBefore": 1.0,
                "correlationAfter": 1.0,
                "accepted": False,
                "fallbackReason": "fast_identical_short_circuit",
            }
            _annotate_box_corroboration(left, aligned, pair_diffs, RENDER_DPI)
            residual_boxes, residual_ratio, peak_residual = [], 0.0, 0.0
            strict_shift_verified = False
            strict_est_dx = strict_est_dy = 0.0
            strict_shifted_ssim = 1.0
        else:
            cached_reg = (registration_cache or {}).get((old_no, new_no))
            can_reuse_reg = (
                isinstance(cached_reg, dict)
                and cached_reg.get("policy") == page_policy
                and isinstance(cached_reg.get("shape96"), tuple)
                and abs(int(cached_reg["shape96"][0]) - left.shape[0]) <= 2
                and abs(int(cached_reg["shape96"][1]) - left.shape[1]) <= 2
                and isinstance(cached_reg.get("audit"), dict)
                and cached_reg.get("mat96") is not None
            )
            strict_shift_verified = False
            strict_est_dx = strict_est_dy = 0.0
            if can_reuse_reg and cached_reg is not None:
                ssim_before = float(cached_reg["ssim_before"])
                mad_before = float(cached_reg["mad_before"])
                strict_shifted_ssim = ssim_before
                audit = dict(cached_reg["audit"])
                ch, cw = int(cached_reg["shape96"][0]), int(cached_reg["shape96"][1])
                final_mat = np.array(cached_reg["mat96"], dtype=np.float64).copy()
                if cw != left.shape[1] or ch != left.shape[0]:
                    final_mat[0, 2] *= left.shape[1] / float(max(1, cw))
                    final_mat[1, 2] *= left.shape[0] / float(max(1, ch))
                dx = float(final_mat[0, 2])
                dy = float(final_mat[1, 2])
                rotation_deg = float(cached_reg.get("rot", 0.0))
                scale_ratio = float(cached_reg.get("scale", 1.0))
                ssim_after = float(cached_reg.get("ssim_after", ssim_before))
                mad_after = float(cached_reg.get("mad_after", mad_before))
                right_rs_96 = (
                    cv2.resize(right, (left.shape[1], left.shape[0]), interpolation=cv2.INTER_AREA)
                    if right.shape[:2] != left.shape[:2]
                    else right
                )
                if audit.get("accepted"):
                    aligned = cv2.warpAffine(
                        right_rs_96,
                        final_mat.astype(np.float32),
                        (left.shape[1], left.shape[0]),
                        flags=cv2.INTER_LINEAR,
                        borderMode=cv2.BORDER_REPLICATE,
                    )
                else:
                    aligned = right_rs_96
            else:
                gray_l = (
                    cv2.cvtColor(left, cv2.COLOR_BGR2GRAY)
                    if (left.ndim == 3 and hasattr(cv2, "cvtColor"))
                    else None
                )
                right_for_gray = (
                    cv2.resize(right, (left.shape[1], left.shape[0]), interpolation=cv2.INTER_AREA)
                    if right.shape != left.shape
                    else right
                )
                gray_r = (
                    cv2.cvtColor(right_for_gray, cv2.COLOR_BGR2GRAY)
                    if (right_for_gray.ndim == 3 and hasattr(cv2, "cvtColor"))
                    else None
                )
                ssim_before = _ssim(left, right_for_gray, gray_left=gray_l, gray_right=gray_r)
                mad_before = _mean_abs(left, right_for_gray)
                strict_shifted_ssim = ssim_before

                # 高相关性像素近一致直接跳过昂贵特征配准，仍执行完整残差局部扫描
                if ssim_before >= 0.992 and left.shape == right.shape:
                    aligned = right
                    final_mat = identity_mat
                    dx = dy = rotation_deg = 0.0
                    scale_ratio = 1.0
                    ssim_after = ssim_before
                    mad_after = mad_before
                    audit = {
                        "policy": page_policy,
                        "transformType": "identity",
                        "transformMatrix": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
                        "inlierRatio": None,
                        "quadrantCoverage": None,
                        "correlationBefore": round(ssim_before, 4),
                        "correlationAfter": round(ssim_before, 4),
                        "accepted": False,
                        "fallbackReason": "high_initial_similarity_skip",
                    }
                else:
                    aligned, final_mat, dx, dy, rotation_deg, scale_ratio, audit = _register_with_audit(
                        left,
                        right,
                        policy=page_policy,
                        ssim_before=ssim_before,
                        gray_left=gray_l,
                        gray_right=gray_r,
                    )
                    ssim_after = float(audit["correlationAfter"]) if audit["accepted"] else ssim_before
                    mad_after = _mean_abs(left, aligned) if audit["accepted"] else mad_before

            # Strict 模式下检查 phaseCorrelate 估测的纯整页平移，保护纯平移不被误报为满屏 graphic，同时不漏平移动作下的局部篡改
            residual_src = aligned
            residual_mat = final_mat
            if page_policy == "strict":
                est_dx = float(audit.get("estimatedShiftDx") or 0.0)
                est_dy = float(audit.get("estimatedShiftDy") or 0.0)
                if abs(est_dx) > 1.5 or abs(est_dy) > 1.5:
                    h_l, w_l = left.shape[:2]
                    t_mat = np.array([[1.0, 0.0, est_dx], [0.0, 1.0, est_dy]], dtype=np.float64)
                    tmp_shifted = cv2.warpAffine(
                        right,
                        t_mat.astype(np.float32),
                        (w_l, h_l),
                        flags=cv2.INTER_LINEAR,
                        borderMode=cv2.BORDER_REPLICATE,
                    )
                    s_shifted = _ssim(left, tmp_shifted)
                    if s_shifted - ssim_before > 0.015 and s_shifted >= 0.96:
                        strict_shift_verified = True
                        strict_est_dx, strict_est_dy = est_dx, est_dy
                        strict_shifted_ssim = s_shifted
                        residual_src = tmp_shifted
                        residual_mat = t_mat

            _annotate_box_corroboration(left, residual_src, pair_diffs, RENDER_DPI)
            same_dims_pre = (
                left.shape == right.shape
                and abs(old_size[0] - new_size[0]) <= 2.0
                and abs(old_size[1] - new_size[1]) <= 2.0
            )
            has_deferred_large_img = bool(old_page.get("deferredLargeImageAudits"))
            use_tol_env = bool(
                (not same_dims_pre)
                or has_deferred_large_img
                or bool(audit["accepted"])
            )
            residual_boxes, residual_ratio, peak_residual = _residual_bboxes(
                left,
                residual_src,
                explained_old,
                explained_new,
                RENDER_DPI,
                old_size=old_size,
                new_size=new_size,
                transform_matrix=residual_mat,
                ignore_border_px=(max(_BORDER_IGNORE_PX, 8) if use_tol_env else (_BORDER_IGNORE_PX if strict_shift_verified else 0)),
                unshifted_right=right if strict_shift_verified else None,
                min_area_px=30 if use_tol_env else 25,
                pixel_threshold=32 if use_tol_env else 22,
                use_tolerant_envelope=use_tol_env,
                envelope_radius=2,
            )
            if use_tol_env and residual_boxes:
                right_for_hdr = (
                    cv2.resize(right, (left.shape[1], left.shape[0]), interpolation=cv2.INTER_AREA)
                    if right.shape[:2] != left.shape[:2]
                    else right
                )
                residual_boxes = _filter_localized_visual_residuals(
                    left,
                    residual_src,
                    residual_boxes,
                    old_size,
                    RENDER_DPI,
                    is_cross_renderer=True,
                    unwarped_right=right_for_hdr,
                )

        # 双通道判定彼此完全独立：Registered 与 Original 互不抑制、并行留证
        metric_triggered = (ssim_after < SSIM_CONTENT or mad_after > MEAN_ABS_CONTENT) and (
            not strict_shift_verified
        )
        if strict_shift_verified:
            metric_triggered = strict_shifted_ssim < SSIM_CONTENT
        same_dimensions = (
            left.shape == right.shape
            and abs(old_size[0] - new_size[0]) <= 2.0
            and abs(old_size[1] - new_size[1]) <= 2.0
        )
        is_shifted_or_warped = bool(audit["accepted"] or strict_shift_verified)
        localized_high_contrast = (
            (same_dimensions or is_shifted_or_warped)
            and bool(residual_boxes)
            and residual_ratio >= (0.00015 if is_shifted_or_warped else 0.00012)
            and peak_residual >= (45.0 if (not same_dimensions or bool(old_page.get("deferredLargeImageAudits"))) else (32.0 if is_shifted_or_warped else 28.0))
        )
        has_registered_visual = (
            (metric_triggered and bool(residual_boxes) and residual_ratio >= 0.0002)
            or localized_high_contrast
        )

        eff_dx = strict_est_dx if strict_shift_verified else dx
        eff_dy = strict_est_dy if strict_shift_verified else dy
        eff_ssim_after = strict_shifted_ssim if strict_shift_verified else ssim_after
        has_original_shift = (
            (
                abs(eff_dx) > 1.5
                or abs(eff_dy) > 1.5
                or abs(rotation_deg) >= 0.35
                or abs(scale_ratio - 1.0) >= 0.015
            )
            and (eff_ssim_after - ssim_before > 0.01)
        ) or (audit["accepted"] and ssim_before < SSIM_CONTENT and ssim_after >= SSIM_CONTENT)

        before_name = f"p{old_no}-{new_no}-before.png"
        after_name = f"p{old_no}-{new_no}-after.png"
        write_heatmaps = heatmap_dir is not None and (
            not only_on_diff
            or has_registered_visual
            or has_original_shift
            or ssim_before < SSIM_CONTENT
            or bool(explained_old or explained_new)
        )
        if write_heatmaps and heatmap_dir is not None:
            cv2.imwrite(str(heatmap_dir / before_name), _heatmap(left, right), png_params)
            cv2.imwrite(str(heatmap_dir / after_name), _heatmap(left, aligned), png_params)

        fb_reason = str(audit.get("fallbackReason") or "")
        est_dx_val = float(audit.get("estimatedShiftDx") or 0.0)
        est_dy_val = float(audit.get("estimatedShiftDy") or 0.0)
        reg_failure_signal = (
            "out_of_bounds" in fb_reason
            or "poor_quadrant_coverage" in fb_reason
            or "low_inlier_ratio" in fb_reason
            or "ransac_failed" in fb_reason
            or "too_few_good_matches" in fb_reason
            or "insufficient_keypoints" in fb_reason
            or "ecc_rejected" in fb_reason
            or "mismatch" in fb_reason
        )
        aligned_without_shift = (
            abs(est_dx_val) <= 2.0
            and abs(est_dy_val) <= 2.0
            and ssim_before >= 0.85
        )
        visual_degraded = (
            (not fast_identical)
            and (page_policy != "strict")
            and (not bool(audit.get("accepted")))
            and (not strict_shift_verified)
            and (
                bool(audit.get("registrationFailed"))
                or (
                    ssim_before < SSIM_CONTENT
                    and not aligned_without_shift
                    and (
                        reg_failure_signal
                        or ssim_before < 0.90
                        or abs(est_dx_val) > 2.0
                        or abs(est_dy_val) > 2.0
                    )
                )
            )
        )
        summary = {
            "oldPage": old_no,
            "newPage": new_no,
            "visualStatus": "degraded" if visual_degraded else "verified",
            "visualMode": visual_mode,
            "nativeFastPath": False,
            "fastPathReason": fast_path_reason,
            "degradedReason": (fb_reason or "registration_failed_low_ssim") if visual_degraded else "",
            "ssimBefore": round(ssim_before, 4),
            "ssimAfter": round(ssim_after, 4),
            "meanAbsDiffBefore": round(mad_before, 3),
            "meanAbsDiffAfter": round(mad_after, 3),
            "shiftDx": round(eff_dx, 2),
            "shiftDy": round(eff_dy, 2),
            "rotationDeg": round(rotation_deg, 3),
            "scaleRatio": round(scale_ratio, 4),
            "heatmapBefore": before_name if write_heatmaps else "",
            "heatmapAfter": after_name if write_heatmaps else "",
            "registrationAudit": audit,
        }

        # Channel 1（Original Channel）：独立输出未配准原始整页偏移/旋转/缩放证据，绝不吞噬或覆盖
        if has_original_shift:
            local_diffs.append(
                _make(
                    "layout",
                    "low",
                    0.82,
                    True,
                    old_no,
                    new_no,
                    f"位移前 SSIM {ssim_before:.3f}",
                    f"配准校验 SSIM {eff_ssim_after:.3f} dx={eff_dx:.1f} dy={eff_dy:.1f} rot={rotation_deg:.2f}° scale={scale_ratio:.3f}",
                    None,
                    None,
                    old_size,
                    new_size,
                    "opencv-visual",
                    {
                        "kind": "visual_shift",
                        "channel": "original",
                        "ssimBefore": summary["ssimBefore"],
                        "ssimAfter": round(eff_ssim_after, 4),
                        "shiftDx": summary["shiftDx"],
                        "shiftDy": summary["shiftDy"],
                        "rotationDeg": summary["rotationDeg"],
                        "scaleRatio": summary["scaleRatio"],
                        "registrationAudit": audit,
                        "heatmapBefore": summary["heatmapBefore"],
                        "heatmapAfter": summary["heatmapAfter"],
                        "note": "Original Channel 保留未配准前的整页位移/旋转/缩放证据，未被配准吞没。",
                    },
                )
            )

        # Channel 2（Registered Channel）：独立输出局部残差内容证据，双向仿射逆映射精确回投 newBBoxPdf
        if has_registered_visual:
            inv_source_mat = residual_mat if strict_shift_verified else final_mat
            inv_mat = cv2.invertAffineTransform(inv_source_mat.astype(np.float64))
            px_shape = left.shape[:2]
            for bbox in residual_boxes:
                new_bbox = _map_pdf_box_inverse(
                    bbox,
                    old_size,
                    new_size,
                    px_shape,
                    inv_mat,
                    RENDER_DPI,
                )
                local_diffs.append(
                    _make(
                        "graphic",
                        "high",
                        0.84,
                        True,
                        old_no,
                        new_no,
                        f"SSIM前 {ssim_before:.3f} / 后 {eff_ssim_after:.3f}",
                        f"平均差前 {mad_before:.1f} / 后 {mad_after:.1f}",
                        bbox,
                        new_bbox,
                        old_size,
                        new_size,
                        "opencv-visual",
                        {
                            "kind": "visual_content",
                            "channel": "registered",
                            "ssimBefore": summary["ssimBefore"],
                            "ssimAfter": summary["ssimAfter"],
                            "meanAbsDiffBefore": summary["meanAbsDiffBefore"],
                            "meanAbsDiffAfter": summary["meanAbsDiffAfter"],
                            "residualRatio": round(residual_ratio, 5),
                            "peakResidual": round(peak_residual, 2),
                            "registrationAudit": audit,
                            "heatmapBefore": summary["heatmapBefore"],
                            "heatmapAfter": summary["heatmapAfter"],
                            "note": "Registered Channel 在安全配准并双向仿射屏蔽已解释区后仍检出局部残差，已使用逆变换精确映射坐标。",
                        },
                    )
                )
        return summary, local_diffs

    try:
        max_workers = _resolve_visual_max_workers(len(confident))
        if len(confident) >= 3 and max_workers >= 2:
            # Bounded chunked ThreadPoolExecutor: OpenCV/NumPy release the GIL while keeping peak RAM bounded.
            chunk_size = max_workers * 2
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                for start in range(0, len(confident), chunk_size):
                    for summary, local_diffs in pool.map(_compare_one_pair, confident[start : start + chunk_size]):
                        summaries.append(summary)
                        if local_diffs:
                            diffs.extend(local_diffs)
        else:
            for pair in confident:
                summary, local_diffs = _compare_one_pair(pair)
                summaries.append(summary)
                if local_diffs:
                    diffs.extend(local_diffs)
    finally:
        if own_old:
            active_old.close()
        if own_new:
            active_new.close()

    failed_items = [item for item in summaries if item.get("error") or item.get("visualStatus") == "failed"]
    degraded_items = [item for item in summaries if item.get("visualStatus") == "degraded"]
    skipped_items = [item for item in summaries if item.get("visualStatus") == "skipped_by_mode"]
    verified_items = [item for item in summaries if item.get("visualStatus") == "verified"]

    if failed_items and not verified_items and not degraded_items:
        return diffs, summaries, "failed"
    if failed_items or degraded_items:
        return diffs, summaries, "degraded"
    if skipped_items and not verified_items:
        return diffs, summaries, "skipped_by_mode"
    if skipped_items or non_one_to_one:
        return diffs, summaries, "partially_verified" if verified_items else "skipped_by_mode"
    return diffs, summaries, "verified"

"""Full 7-Stage Traceable & Reversible Coordinate Transform Chain (Phase 2, Section 6.3).

Transformation chain:
  1. Raw unrotated PDF user space (MediaBox)
  2. Visual PDF page space (CropBox + rotation 0/90/180/270)
  3. Rendered / XObject image pixel space (`scale_x`, `scale_y`, optional `xobject_ctm`)
  4. Registered image pixel space (optional bounded rigid `affine_2x3`)
  5. ROI cropped image pixel space (`roi_crop_origin_px`)
  6. Padded & resized model input space (`pad_left/top/right/bottom_px`, `model_scale_x/y`)
  7. Model output pixel space -> inverse back to visual PDF & raw unrotated PDF coordinates!

Fail-Closed invariant:
- Whenever `non_linear_transform_applied=True` (e.g., perspective / curved unwarping that cannot
  be reliably inverted), `is_reversible` MUST be `False` and inverse mapping MUST return explicit
  `CoordinateMapResult(ok=False, ...)` instead of fabricating synthetic exact PDF coordinates.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class CoordinateMapResult:
    ok: bool
    visual_pdf_bbox: list[float] | None = None
    raw_pdf_bbox: list[float] | None = None
    visual_pdf_polygon: list[list[float]] | None = None
    raw_pdf_polygon: list[list[float]] | None = None
    mapping_status: str = "OK"  # OK | UNREVERSIBLE_NONLINEAR_TRANSFORM | INVALID_INPUT | SINGULAR_MATRIX
    failure_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "visualPdfBbox": self.visual_pdf_bbox,
            "rawPdfBbox": self.raw_pdf_bbox,
            "visualPdfPolygon": self.visual_pdf_polygon,
            "rawPdfPolygon": self.raw_pdf_polygon,
            "mappingStatus": self.mapping_status,
            "failureReason": self.failure_reason,
        }


def _visual_point_to_raw_pdf(
    vx: float,
    vy: float,
    *,
    cropbox_rect: tuple[float, float, float, float],
    rotation: int,
) -> tuple[float, float]:
    """Analytic inverse of PyMuPDF visual page coords (top-left origin, rotated CropBox) -> unrotated PDF coords."""
    cx0, cy0, cx1, cy1 = cropbox_rect
    cw = max(1e-6, cx1 - cx0)
    ch = max(1e-6, cy1 - cy0)
    rot = int(rotation) % 360
    if rot == 0:
        return (cx0 + vx, cy0 + vy)
    if rot == 90:
        # Visual (0,0) corresponds to unrotated bottom-left of CropBox (cx0, cy1);
        # visual x runs along unrotated -y, visual y runs along unrotated +x.
        return (cx0 + vy, cy1 - vx)
    if rot == 180:
        return (cx1 - vx, cy1 - vy)
    if rot == 270:
        return (cx1 - vy, cy0 + vx)
    return (cx0 + vx, cy0 + vy)


def _raw_pdf_point_to_visual(
    rx: float,
    ry: float,
    *,
    cropbox_rect: tuple[float, float, float, float],
    rotation: int,
) -> tuple[float, float]:
    cx0, cy0, cx1, cy1 = cropbox_rect
    rot = int(rotation) % 360
    if rot == 0:
        return (rx - cx0, ry - cy0)
    if rot == 90:
        return (cy1 - ry, rx - cx0)
    if rot == 180:
        return (cx1 - rx, cy1 - ry)
    if rot == 270:
        return (ry - cy0, cx1 - rx)
    return (rx - cx0, ry - cy0)


def _invert_2x3_affine(mat: tuple[tuple[float, float, float], tuple[float, float, float]]) -> tuple[tuple[float, float, float], tuple[float, float, float]] | None:
    a, b, tx = mat[0]
    c, d, ty = mat[1]
    det = a * d - b * c
    if abs(det) < 1e-9:
        return None
    inv_det = 1.0 / det
    ia = d * inv_det
    ib = -b * inv_det
    ic = -c * inv_det
    id_ = a * inv_det
    itx = -(ia * tx + ib * ty)
    ity = -(ic * tx + id_ * ty)
    return ((ia, ib, itx), (ic, id_, ity))


def _apply_2x3(mat: tuple[tuple[float, float, float], tuple[float, float, float]], x: float, y: float) -> tuple[float, float]:
    return (
        mat[0][0] * x + mat[0][1] * y + mat[0][2],
        mat[1][0] * x + mat[1][1] * y + mat[1][2],
    )


@dataclass(frozen=True)
class CoordinateTransformChain:
    """Reversible & auditable 7-stage coordinate transform chain between PDF and model I/O."""

    page_rect: tuple[float, float, float, float]
    cropbox_rect: tuple[float, float, float, float]
    mediabox_rect: tuple[float, float, float, float]
    rotation: int
    pdf_crop_rect: tuple[float, float, float, float]
    scale_x: float  # image px per visual PDF pt
    scale_y: float
    pad_left_px: float = 0.0
    pad_top_px: float = 0.0
    pad_right_px: float = 0.0
    pad_bottom_px: float = 0.0
    model_scale_x: float = 1.0  # model input px per padded ROI px
    model_scale_y: float = 1.0
    affine_2x3: tuple[tuple[float, float, float], tuple[float, float, float]] | None = None
    xobject_ctm: tuple[float, float, float, float, float, float] | None = None
    non_linear_transform_applied: bool = False
    non_linear_reason: str = ""
    clamp_to_roi_bounds: bool = True

    @property
    def is_reversible(self) -> bool:
        if self.non_linear_transform_applied:
            return False
        if self.scale_x <= 0.0 or self.scale_y <= 0.0 or self.model_scale_x <= 0.0 or self.model_scale_y <= 0.0:
            return False
        if self.affine_2x3 is not None and _invert_2x3_affine(self.affine_2x3) is None:
            return False
        return True

    @property
    def mapping_status(self) -> str:
        if self.non_linear_transform_applied:
            return "UNREVERSIBLE_NONLINEAR_TRANSFORM"
        if self.scale_x <= 0.0 or self.scale_y <= 0.0 or self.model_scale_x <= 0.0 or self.model_scale_y <= 0.0:
            return "INVALID_SCALE"
        if self.affine_2x3 is not None and _invert_2x3_affine(self.affine_2x3) is None:
            return "SINGULAR_AFFINE_MATRIX"
        return "REVERSIBLE_EXACT"

    def map_visual_pdf_point_to_model(self, vx: float, vy: float) -> tuple[float, float]:
        """Forward transform: visual PDF point -> model input pixel coordinates."""
        cx0, cy0, _cx1, _cy1 = self.pdf_crop_rect
        # Step 2->3: visual PDF -> full-page image pixel
        px_page = vx * self.scale_x
        py_page = vy * self.scale_y
        # Step 3->4: optional rigid affine registration
        if self.affine_2x3 is not None:
            px_page, py_page = _apply_2x3(self.affine_2x3, px_page, py_page)
        # Step 4->5: ROI crop origin subtraction
        roi_x = px_page - (cx0 * self.scale_x)
        roi_y = py_page - (cy0 * self.scale_y)
        # Step 5->6: padding + model resize
        mx = (roi_x + self.pad_left_px) * self.model_scale_x
        my = (roi_y + self.pad_top_px) * self.model_scale_y
        return (mx, my)

    def map_model_point_to_visual_pdf(self, mx: float, my: float) -> tuple[float, float] | None:
        """Inverse transform: model output pixel -> visual PDF coordinates."""
        if not self.is_reversible:
            return None
        cx0, cy0, cx1, cy1 = self.pdf_crop_rect
        # Step 6->5: undo model resize & padding
        roi_x = (float(mx) / self.model_scale_x) - self.pad_left_px
        roi_y = (float(my) / self.model_scale_y) - self.pad_top_px
        # Step 5->4: add back ROI crop origin in image pixel space
        px_reg = roi_x + (cx0 * self.scale_x)
        py_reg = roi_y + (cy0 * self.scale_y)
        # Step 4->3: invert rigid affine registration if applied
        if self.affine_2x3 is not None:
            inv = _invert_2x3_affine(self.affine_2x3)
            if inv is None:
                return None
            px_page, py_page = _apply_2x3(inv, px_reg, py_reg)
        else:
            px_page, py_page = px_reg, py_reg
        # Step 3->2: image pixel -> visual PDF points
        vx = px_page / self.scale_x
        vy = py_page / self.scale_y
        if self.clamp_to_roi_bounds:
            vx = max(cx0, min(cx1, vx))
            vy = max(cy0, min(cy1, vy))
        return (vx, vy)

    def map_model_bbox_to_pdf(self, model_bbox: list[float] | tuple[float, float, float, float] | None) -> CoordinateMapResult:
        if self.non_linear_transform_applied:
            return CoordinateMapResult(
                ok=False,
                mapping_status="UNREVERSIBLE_NONLINEAR_TRANSFORM",
                failure_reason=self.non_linear_reason or "非线性形变无法可靠逆向映射回原始 PDF 坐标，禁止伪造精确坐标",
            )
        if not model_bbox or len(model_bbox) != 4:
            return CoordinateMapResult(ok=False, mapping_status="INVALID_INPUT", failure_reason="空或非法 bbox")
        if not self.is_reversible:
            return CoordinateMapResult(ok=False, mapping_status=self.mapping_status, failure_reason="变换链不可逆")

        x0, y0, x1, y1 = (float(model_bbox[i]) for i in range(4))
        corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        v_pts: list[tuple[float, float]] = []
        r_pts: list[tuple[float, float]] = []
        for cx, cy in corners:
            vp = self.map_model_point_to_visual_pdf(cx, cy)
            if vp is None:
                return CoordinateMapResult(ok=False, mapping_status="SINGULAR_MATRIX", failure_reason="点逆映射失败")
            v_pts.append(vp)
            r_pts.append(
                _visual_point_to_raw_pdf(vp[0], vp[1], cropbox_rect=self.cropbox_rect, rotation=self.rotation)
            )
        v_bbox = [
            round(min(p[0] for p in v_pts), 2),
            round(min(p[1] for p in v_pts), 2),
            round(max(p[0] for p in v_pts), 2),
            round(max(p[1] for p in v_pts), 2),
        ]
        r_bbox = [
            round(min(p[0] for p in r_pts), 2),
            round(min(p[1] for p in r_pts), 2),
            round(max(p[0] for p in r_pts), 2),
            round(max(p[1] for p in r_pts), 2),
        ]
        return CoordinateMapResult(
            ok=True,
            visual_pdf_bbox=v_bbox,
            raw_pdf_bbox=r_bbox,
            visual_pdf_polygon=[[round(p[0], 2), round(p[1], 2)] for p in v_pts],
            raw_pdf_polygon=[[round(p[0], 2), round(p[1], 2)] for p in r_pts],
            mapping_status="OK",
        )

    def map_model_polygon_to_pdf(self, polygon: list[list[float]] | None) -> CoordinateMapResult:
        if self.non_linear_transform_applied:
            return CoordinateMapResult(
                ok=False,
                mapping_status="UNREVERSIBLE_NONLINEAR_TRANSFORM",
                failure_reason=self.non_linear_reason or "非线性形变无法可靠逆向映射多边形坐标",
            )
        if not polygon:
            return CoordinateMapResult(ok=False, mapping_status="INVALID_INPUT", failure_reason="空多边形")
        if not self.is_reversible:
            return CoordinateMapResult(ok=False, mapping_status=self.mapping_status, failure_reason="变换链不可逆")

        v_poly: list[list[float]] = []
        r_poly: list[list[float]] = []
        for pt in polygon:
            if not isinstance(pt, (list, tuple)) or len(pt) < 2:
                continue
            vp = self.map_model_point_to_visual_pdf(float(pt[0]), float(pt[1]))
            if vp is None:
                return CoordinateMapResult(ok=False, mapping_status="SINGULAR_MATRIX", failure_reason="多边形点逆映射失败")
            rp = _visual_point_to_raw_pdf(vp[0], vp[1], cropbox_rect=self.cropbox_rect, rotation=self.rotation)
            v_poly.append([round(vp[0], 2), round(vp[1], 2)])
            r_poly.append([round(rp[0], 2), round(rp[1], 2)])
        if not v_poly:
            return CoordinateMapResult(ok=False, mapping_status="INVALID_INPUT", failure_reason="无有效多边形顶点")
        v_bbox = [
            round(min(p[0] for p in v_poly), 2),
            round(min(p[1] for p in v_poly), 2),
            round(max(p[0] for p in v_poly), 2),
            round(max(p[1] for p in v_poly), 2),
        ]
        r_bbox = [
            round(min(p[0] for p in r_poly), 2),
            round(min(p[1] for p in r_poly), 2),
            round(max(p[0] for p in r_poly), 2),
            round(max(p[1] for p in r_poly), 2),
        ]
        return CoordinateMapResult(
            ok=True,
            visual_pdf_bbox=v_bbox,
            raw_pdf_bbox=r_bbox,
            visual_pdf_polygon=v_poly,
            raw_pdf_polygon=r_poly,
            mapping_status="OK",
        )

    def map_visual_pdf_bbox_to_model(self, visual_bbox: tuple[float, float, float, float]) -> list[float]:
        x0, y0, x1, y1 = visual_bbox
        pts = [
            self.map_visual_pdf_point_to_model(x0, y0),
            self.map_visual_pdf_point_to_model(x1, y0),
            self.map_visual_pdf_point_to_model(x1, y1),
            self.map_visual_pdf_point_to_model(x0, y1),
        ]
        return [
            round(min(p[0] for p in pts), 2),
            round(min(p[1] for p in pts), 2),
            round(max(p[0] for p in pts), 2),
            round(max(p[1] for p in pts), 2),
        ]

    def verify_round_trip_error_pt(self, visual_bbox: tuple[float, float, float, float]) -> float:
        """Forward-then-inverse round-trip L-infinity error in PDF points (returns inf if uninvertible)."""
        if not self.is_reversible:
            return float("inf")
        model_bb = self.map_visual_pdf_bbox_to_model(visual_bbox)
        inv = self.map_model_bbox_to_pdf(model_bb)
        if not inv.ok or inv.visual_pdf_bbox is None:
            return float("inf")
        return max(abs(inv.visual_pdf_bbox[i] - float(visual_bbox[i])) for i in range(4))

    def to_dict(self) -> dict[str, Any]:
        return {
            "chainSpec": "pdf_raw->page_geom->image_px->reg_affine->roi_crop->pad_resize->model_io->pdf_raw",
            "isReversible": self.is_reversible,
            "mappingStatus": self.mapping_status,
            "rotation": self.rotation,
            "pageRect": [round(v, 2) for v in self.page_rect],
            "cropboxRect": [round(v, 2) for v in self.cropbox_rect],
            "mediaboxRect": [round(v, 2) for v in self.mediabox_rect],
            "pdfCropRect": [round(v, 2) for v in self.pdf_crop_rect],
            "scaleX": round(self.scale_x, 5),
            "scaleY": round(self.scale_y, 5),
            "paddingPx": [round(self.pad_left_px, 1), round(self.pad_top_px, 1), round(self.pad_right_px, 1), round(self.pad_bottom_px, 1)],
            "modelScale": [round(self.model_scale_x, 5), round(self.model_scale_y, 5)],
            "hasAffineRegistration": self.affine_2x3 is not None,
            "hasXObjectCtm": self.xobject_ctm is not None,
            "nonLinearTransformApplied": self.non_linear_transform_applied,
            "nonLinearReason": self.non_linear_reason,
        }

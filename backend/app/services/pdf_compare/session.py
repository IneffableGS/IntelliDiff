from __future__ import annotations

from collections import OrderedDict
import hashlib
import threading
from typing import Any

import cv2
import numpy as np
import pymupdf

# PDFium C API is not thread-safe even across distinct PdfDocument instances.
_PDFIUM_LOCK = threading.Lock()


class PdfReadError(Exception):
    """文件打不开或不是可解析的 PDF。调用方必须记成无法判定，不能当成一致。"""


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def open_document(data: bytes) -> pymupdf.Document:
    if not data or b"%PDF" not in data[:1024]:
        raise PdfReadError("文件头不是 %PDF，无法按 PDF 解析")
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise PdfReadError(f"PyMuPDF 无法打开文件：{type(exc).__name__}") from exc
    if doc.is_encrypted and not doc.authenticate(""):
        doc.close()
        raise PdfReadError("PDF 需要打开密码，当前阶段不解密")
    if doc.page_count < 1:
        doc.close()
        raise PdfReadError("PDF 没有页面")
    return doc


def transform_bbox(bbox: Any, rot_mat: pymupdf.Matrix | None = None) -> list[float]:
    rect = pymupdf.Rect(float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3]))
    if rot_mat is not None:
        rect = rect * rot_mat
    rect.normalize()
    return [
        round(float(rect.x0), 2),
        round(float(rect.y0), 2),
        round(float(rect.x1), 2),
        round(float(rect.y1), 2),
    ]


def bbox_norm_01(bbox: list[float] | None, width: float, height: float) -> list[float] | None:
    if not bbox or len(bbox) < 4 or width <= 0 or height <= 0:
        return None
    return [
        float(bbox[0]) / width,
        float(bbox[1]) / height,
        float(bbox[2]) / width,
        float(bbox[3]) / height,
    ]


def raw_iou(left: list[float], right: list[float]) -> float:
    x0 = max(left[0], right[0])
    y0 = max(left[1], right[1])
    x1 = min(left[2], right[2])
    y1 = min(left[3], right[3])
    inter = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    if inter <= 0:
        return 0.0
    area_left = max(0.0, left[2] - left[0]) * max(0.0, left[3] - left[1])
    area_right = max(0.0, right[2] - right[0]) * max(0.0, right[3] - right[1])
    union = area_left + area_right - inter
    return inter / union if union else 0.0


def norm_iou(
    left_bbox: list[float],
    right_bbox: list[float],
    left_size: tuple[float, float] | None = None,
    right_size: tuple[float, float] | None = None,
) -> float:
    if (
        left_size
        and right_size
        and (abs(left_size[0] - right_size[0]) > 2.0 or abs(left_size[1] - right_size[1]) > 2.0)
    ):
        left_norm = bbox_norm_01(left_bbox, left_size[0], left_size[1])
        right_norm = bbox_norm_01(right_bbox, right_size[0], right_size[1])
        if left_norm and right_norm:
            return raw_iou(left_norm, right_norm)
    return raw_iou(left_bbox, right_bbox)


class DocumentSession:
    """单次打开 PDF 会话，提供受数量与字节双重有界约束的页面渲染 LRU 缓存与轻量 dHash 指纹。"""

    def __init__(
        self,
        data: bytes,
        *,
        render_backend: str = "pymupdf",
        max_cached_renders: int = 16,
        max_cached_bytes: int = 64 * 1024 * 1024,
    ) -> None:
        self.data = data
        self.render_backend = render_backend if render_backend in {"pymupdf", "pdfium"} else "pymupdf"
        self.max_cached_renders = max(1, int(max_cached_renders))
        self.max_cached_bytes = max(1024 * 1024, int(max_cached_bytes))
        self._doc: pymupdf.Document | None = None
        self._pdfium_doc: Any = None
        self.open_count = 0
        self.pdfium_open_count = 0
        self.render_count = 0
        self.clip_render_count = 0
        self.dhash_render_count = 0
        self.cache_hits = 0
        self._lock = threading.RLock()
        self._render_cache: OrderedDict[tuple[int, int, str], np.ndarray] = OrderedDict()
        self._cached_bytes = 0
        self._dhash_cache: dict[int, str] = {}
        self.image_cache: dict[int, dict[str, Any]] = {}

    @property
    def doc(self) -> pymupdf.Document:
        with self._lock:
            if self._doc is None:
                self._doc = open_document(self.data)
                self.open_count += 1
            return self._doc

    def _pdfium(self) -> Any:
        with self._lock:
            if self._pdfium_doc is None:
                import pypdfium2 as pdfium

                with _PDFIUM_LOCK:
                    self._pdfium_doc = pdfium.PdfDocument(self.data)
                self.pdfium_open_count += 1
            return self._pdfium_doc

    def _store_render(self, key: tuple[int, int, str], arr: np.ndarray) -> None:
        arr_bytes = int(arr.nbytes)
        if arr_bytes > self.max_cached_bytes:
            return
        if key in self._render_cache:
            old = self._render_cache.pop(key)
            self._cached_bytes = max(0, self._cached_bytes - int(old.nbytes))
        self._render_cache[key] = arr
        self._cached_bytes += arr_bytes
        self._render_cache.move_to_end(key)
        while self._render_cache and (
            len(self._render_cache) > self.max_cached_renders or self._cached_bytes > self.max_cached_bytes
        ):
            _evicted_key, evicted_arr = self._render_cache.popitem(last=False)
            self._cached_bytes = max(0, self._cached_bytes - int(evicted_arr.nbytes))

    def _rasterize_bgr(self, page_number: int, target_dpi: int) -> np.ndarray:
        scale = target_dpi / 72.0
        if self.render_backend == "pdfium":
            pdf_doc = self._pdfium()
            with _PDFIUM_LOCK:
                pdf_page = pdf_doc[int(page_number) - 1]
                bitmap = pdf_page.render(scale=scale, rev_byteorder=False)
                try:
                    arr = np.ascontiguousarray(bitmap.to_numpy())
                    if arr.ndim == 3 and arr.shape[2] == 4:
                        arr = np.ascontiguousarray(arr[:, :, :3])
                    return arr
                finally:
                    if hasattr(bitmap, "close"):
                        bitmap.close()
                    if hasattr(pdf_page, "close"):
                        pdf_page.close()
        page = self.doc[int(page_number) - 1]
        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        try:
            rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
            return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        finally:
            pix = None

    def render_clip(
        self,
        page_number: int,
        clip_bbox: list[float] | tuple[float, float, float, float],
        dpi: int,
    ) -> tuple[np.ndarray, tuple[float, float]]:
        """Render only a local page ROI in BGR and return (image_bgr, (origin_x_pt, origin_y_pt))."""
        pno = int(page_number)
        target_dpi = max(1, int(dpi))
        x0, y0, x1, y1 = (
            float(clip_bbox[0]),
            float(clip_bbox[1]),
            float(clip_bbox[2]),
            float(clip_bbox[3]),
        )
        if x1 <= x0 or y1 <= y0:
            return np.empty((0, 0, 3), dtype=np.uint8), (0.0, 0.0)

        with self._lock:
            # If a full-page render at >= target_dpi is already cached, crop without re-rasterizing.
            best_key: tuple[int, int, str] | None = None
            for k in self._render_cache:
                if k[0] == pno and k[2] == self.render_backend and k[1] >= target_dpi:
                    if best_key is None or k[1] < best_key[1]:
                        best_key = k
            if best_key is not None:
                src = self._render_cache[best_key]
                src_dpi = float(best_key[1])
                src_scale = src_dpi / 72.0
                ih, iw = src.shape[:2]
                px0 = max(0, int(x0 * src_scale))
                py0 = max(0, int(y0 * src_scale))
                px1 = min(iw, int(np.ceil(x1 * src_scale)))
                py1 = min(ih, int(np.ceil(y1 * src_scale)))
                if px1 <= px0 or py1 <= py0:
                    return np.empty((0, 0, 3), dtype=np.uint8), (0.0, 0.0)
                crop = np.ascontiguousarray(src[py0:py1, px0:px1])
                if best_key[1] > target_dpi:
                    ratio = float(target_dpi) / src_dpi
                    tw = max(1, int(round(crop.shape[1] * ratio)))
                    th = max(1, int(round(crop.shape[0] * ratio)))
                    crop = cv2.resize(crop, (tw, th), interpolation=cv2.INTER_AREA)
                self.cache_hits += 1
                return crop, (px0 / src_scale, py0 / src_scale)

            page = self.doc[pno - 1]
            clip_rect = pymupdf.Rect(x0, y0, x1, y1) & page.rect
            if clip_rect.is_empty or clip_rect.width < 1.0 or clip_rect.height < 1.0:
                return np.empty((0, 0, 3), dtype=np.uint8), (0.0, 0.0)
            scale = float(target_dpi) / 72.0
            pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip_rect, alpha=False)
            try:
                rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
                bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
                ox = float(pix.x) / scale if hasattr(pix, "x") else float(clip_rect.x0)
                oy = float(pix.y) / scale if hasattr(pix, "y") else float(clip_rect.y0)
                self.clip_render_count += 1
                return bgr, (ox, oy)
            finally:
                pix = None

    @staticmethod
    def _compute_dhash_bgr(bgr: np.ndarray) -> str:
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        resized = cv2.resize(gray, (9, 8), interpolation=cv2.INTER_AREA)
        diff = resized[:, 1:] > resized[:, :-1]
        value = 0
        for bit in diff.flatten():
            value = (value << 1) | int(bool(bit))
        return f"{value:016x}"

    def render_dhash(self, page_number: int, dpi: int = 72) -> str:
        """在不占用全页渲染缓存的前提下，计算并缓存页面 64-bit dHash 指纹。"""
        pno = int(page_number)
        with self._lock:
            if pno in self._dhash_cache:
                return self._dhash_cache[pno]
            for k, cached in self._render_cache.items():
                if k[0] == pno and k[2] == self.render_backend and k[1] >= min(dpi, 48):
                    h = self._compute_dhash_bgr(cached)
                    self._dhash_cache[pno] = h
                    return h
            bgr = self._rasterize_bgr(pno, int(dpi))
            try:
                h = self._compute_dhash_bgr(bgr)
            finally:
                del bgr
            self.dhash_render_count += 1
            self._dhash_cache[pno] = h
            return h

    def render_page(
        self,
        page_number: int,
        dpi: int,
        *,
        cache: bool = True,
        copy: bool = True,
    ) -> np.ndarray:
        pno = int(page_number)
        target_dpi = int(dpi)
        key = (pno, target_dpi, self.render_backend)
        with self._lock:
            cached = self._render_cache.get(key)
            if cached is not None:
                self._render_cache.move_to_end(key)
                self.cache_hits += 1
                return cached.copy() if copy else cached

            # 若缓存中存在同页更高 DPI 图像，直接下采样复用，避免重复光栅化
            higher_key: tuple[int, int, str] | None = None
            for k in self._render_cache:
                if k[0] == pno and k[2] == self.render_backend and k[1] > target_dpi:
                    if higher_key is None or k[1] < higher_key[1]:
                        higher_key = k
            if higher_key is not None:
                src = self._render_cache[higher_key]
                ratio = target_dpi / float(higher_key[1])
                tw = max(1, int(round(src.shape[1] * ratio)))
                th = max(1, int(round(src.shape[0] * ratio)))
                arr = cv2.resize(src, (tw, th), interpolation=cv2.INTER_AREA)
                self.cache_hits += 1
                if cache:
                    self._store_render(key, arr)
                    return arr.copy() if copy else arr
                return arr

            arr = self._rasterize_bgr(pno, target_dpi)
            self.render_count += 1
            if cache:
                self._store_render(key, arr)
                return arr.copy() if copy else arr
            return arr

    def telemetry_snapshot(self) -> dict[str, Any]:
        """Return render & cache telemetry snapshot for Engine v3.1 recovery candidate."""
        with self._lock:
            page_cnt = len(self._doc) if self._doc is not None else 0
            return {
                "renderBackend": self.render_backend,
                "pageCount": int(page_cnt),
                "renderCount": int(self.render_count),
                "cacheHits": int(self.cache_hits),
                "cachedEntries": len(self._render_cache),
                "cachedBytes": int(getattr(self, "_cached_bytes", 0) or 0),
                "maxCacheBytes": int(getattr(self, "_max_cache_bytes", 0) or 0),
                "dhashEntries": len(getattr(self, "_dhash_cache", {})),
            }

    def close(self) -> None:
        with self._lock:
            if self._doc is not None:
                try:
                    self._doc.close()
                except Exception:
                    pass
                self._doc = None
            if self._pdfium_doc is not None:
                try:
                    with _PDFIUM_LOCK:
                        self._pdfium_doc.close()
                except Exception:
                    pass
                self._pdfium_doc = None
            self._render_cache.clear()
            self._cached_bytes = 0
            self._dhash_cache.clear()
            self.image_cache.clear()

    def __enter__(self) -> "DocumentSession":
        return self

    def __exit__(self, *_args: Any) -> None:
        self.close()

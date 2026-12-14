from __future__ import annotations

import gc
import hashlib
import logging
import os
import re
import sys
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pymupdf

from app.services.pdf_compare.feature_flags import resolve_feature_flags
from app.services.pdf_compare.layout import order_blocks_reading
from app.services.pdf_compare.normalize import BUSINESS_KV_LABEL_RE, normalize_text
from app.services.pdf_compare.tables import _from_blocks
from app.services.pdf_compare.text_diff import _make
from app.services.pdf_compare.visual import _render_page

logger = logging.getLogger(__name__)

_ZXING_DOC_FORMATS: Any = None
_ZXING_FORMATS_INIT = False

_OCR = None
_OCR_ERROR = ""
_OCR_FALLBACK_REASON = ""
_OCR_LOCK = threading.Lock()
_OCR_STATS_LOCK = threading.Lock()
_OCR_CALL_COUNT = 0
_OCR_CACHE_HITS = 0
_OCR_HIGHRES_RETRIES = 0
OCR_METHOD = "paddleocr"
OCR_RENDER_DPI = 200
QR_RENDER_DPI = 150
_OCR_MAX_SIDE_PX = 2400
_OCR_DEFAULT_DET_MAX_SIDE_LEN = 2000
_OCR_FALLBACK_DET_MAX_SIDE_LEN = 2000
_OCR_HIGHRES_RETRY_CONF = 0.86
_OCR_HIGHRES_RETRY_P10_CONF = 0.78
_OCR_HIGHRES_RETRY_NUMERIC_CONF = 0.90
_OCR_HIGHRES_RETRY_LOW_RATIO = 0.12
_OCR_HIGHRES_RETRY_MIN_BOX_H = 15.0
_OCR_HIGHRES_RETRY_MED_BOX_H = 20.0
_OCR_HIGHRES_RETRY_UNCOVERED_INK = 0.008
_OCR_RETRY_REASONS: dict[str, int] = {}
_OCR_NUMERIC_LINE_RE = re.compile(r"[0-9]")
_OCR_REC_BATCH_NUM = 6
_OCR_REC_BUCKETS = (8.0, 16.0, 24.0)
_OCR_MAX_CROP_WH = 24.0
_OCR_ASCII_ONLY_RE = re.compile(r"^[A-Za-z._\-]+$")
_OCR_HEADING_START_RE = re.compile(
    r"^(?:第[一二三四五六七八九十百0-9]+[条章节款项]|"
    r"\d+(?:\.\d+)*[.、）)\s]|"
    r"[（(][0-9一二三四五六七八九十]+[）)]|"
    r"[一二三四五六七八九十]+[、.])"
)
_OCR_CLAUSE_SPLIT_RE = re.compile(r"(?<=[。！？；;])")


def _vendor_paddle_dir() -> Path:
    return Path(__file__).resolve().parents[3] / "vendor" / "paddleocr"


def _apply_paddle_cpu_safety_env() -> None:
    """关闭会在部分麒麟/虚拟机 CPU 上触发 SIGILL 的 oneDNN 与 IR 融合。

    PaddleOCR 2.10 的 ``tools/infer/utility.py`` 写死 ``config.switch_ir_optim(True)``。
    预测器初始化随后进入 ``SelfAttentionFusePass`` / ``IRAttentionFusePass``，在没有
    对应 AVX2/AVX512 指令的 CPU 上由操作系统报 ``Illegal instruction``。该信号会直接
    杀死进程，Python 的 ``except`` 接不住。环境变量必须在 ``import paddle`` 之前写好。
    """
    os.environ["FLAGS_use_mkldnn"] = "0"
    os.environ["FLAGS_enable_mkldnn"] = "0"
    os.environ["FLAGS_enable_ir_optim"] = "0"


def _disable_hardcoded_ir_optim(config_cls: Any) -> None:
    """把 PaddleOCR 硬编码的 ``switch_ir_optim(True)`` 改成始终关闭。"""
    orig = getattr(config_cls, "switch_ir_optim", None)
    if not callable(orig) or getattr(orig, "_print_platform_safe", False):
        return

    def _safe_switch(self: Any, _enable: bool = False) -> Any:
        return orig(self, False)

    _safe_switch._print_platform_safe = True  # type: ignore[attr-defined]
    config_cls.switch_ir_optim = _safe_switch


def _install_paddle_cpu_safety_patch() -> None:
    try:
        import paddle.inference as paddle_infer
    except Exception as exc:  # noqa: BLE001
        logger.debug("跳过 Paddle IR 安全补丁：%s", exc)
        return
    config_cls = getattr(paddle_infer, "Config", None)
    if config_cls is not None:
        _disable_hardcoded_ir_optim(config_cls)


def _preload_bundled_runtime_libs() -> None:
    """让最小化 Linux 服务器在缺 libgomp.so.1 时也能加载 paddle。"""
    if not sys.platform.startswith("linux"):
        return
    import ctypes
    import platform

    try:
        ctypes.CDLL("libgomp.so.1", mode=ctypes.RTLD_GLOBAL)
        return
    except OSError:
        pass
    bundled = _vendor_paddle_dir().parent / "syslibs" / (platform.machine() or "x86_64") / "libgomp.so.1"
    if not bundled.is_file():
        logger.warning("系统缺少 libgomp.so.1 且离线包未携带 %s，PaddleOCR 可能无法加载", bundled)
        return
    try:
        ctypes.CDLL(str(bundled), mode=ctypes.RTLD_GLOBAL)
        logger.info("系统缺少 libgomp.so.1，已预加载离线包自带版本：%s", bundled)
    except OSError as exc:
        logger.warning("预加载自带 libgomp 失败：%s", exc)


def _infer_dir(directory: Path) -> Path | None:
    if (directory / "inference.pdmodel").is_file() and (directory / "inference.pdiparams").is_file():
        return directory
    if not directory.is_dir():
        return None
    for pdmodel in sorted(directory.rglob("inference.pdmodel")):
        cand = pdmodel.parent
        if (cand / "inference.pdiparams").is_file():
            return cand
    return None


def _find_keys_file(vendor: Path) -> Path | None:
    direct = vendor / "ppocr_keys_v1.txt"
    if direct.is_file():
        return direct
    if vendor.is_dir():
        for hit in sorted(vendor.rglob("ppocr_keys_v1.txt")):
            if hit.is_file():
                return hit
    try:
        import paddleocr as _pocr_pkg

        pkg_keys = Path(_pocr_pkg.__file__).resolve().parent / "ppocr" / "utils" / "ppocr_keys_v1.txt"
        if pkg_keys.is_file():
            return pkg_keys
    except Exception:
        pass
    return None


def _find_local_paddle_models() -> tuple[Path | None, Path | None, Path | None, Path | None]:
    """Locate offline PaddleOCR models in backend/vendor/paddleocr first, then ~/.paddleocr/whl cache."""
    roots = [_vendor_paddle_dir(), Path.home() / ".paddleocr" / "whl"]
    for root in roots:
        if not root.is_dir():
            continue
        det_dir = _infer_dir(root / "det")
        rec_dir = _infer_dir(root / "rec")
        cls_dir = _infer_dir(root / "cls")
        keys = _find_keys_file(root)
        if det_dir and rec_dir and keys:
            return det_dir, rec_dir, cls_dir, keys
    return None, None, None, None


def _resolve_ocr_det_max_side_len() -> int:
    raw = os.environ.get("OCR_DET_MAX_SIDE_LEN", "").strip()
    if raw.isdigit():
        return max(960, min(2400, int(raw)))
    try:
        from app.core.config import Settings

        val = int(getattr(Settings(), "ocr_det_max_side_len", _OCR_DEFAULT_DET_MAX_SIDE_LEN) or _OCR_DEFAULT_DET_MAX_SIDE_LEN)
        return max(960, min(2400, val))
    except Exception:
        return _OCR_DEFAULT_DET_MAX_SIDE_LEN


def get_ocr_runtime_info() -> dict[str, Any]:
    with _OCR_STATS_LOCK:
        calls = _OCR_CALL_COUNT
        hits = _OCR_CACHE_HITS
        retries = _OCR_HIGHRES_RETRIES
        retry_reasons = dict(_OCR_RETRY_REASONS)
    return {
        "preferredEngine": _resolve_ocr_engine_preference(),
        "actualEngine": OCR_METHOD if _OCR is not None else ("unavailable" if _OCR_ERROR else "uninitialized"),
        "fallbackReason": _OCR_FALLBACK_REASON,
        "error": _OCR_ERROR,
        "cpuThreads": _resolve_ocr_cpu_threads(),
        "detMaxSideLen": _resolve_ocr_det_max_side_len(),
        "callCount": calls,
        "cacheHits": hits,
        "highResRetries": retries,
        "highResRetryReasons": retry_reasons,
    }


def _image_has_nonblank_ink(image: np.ndarray) -> bool:
    """Fast subsampled check to avoid wasting a 2000px retry on genuinely blank pages."""
    if image is None or image.size == 0:
        return False
    step_y = max(1, image.shape[0] // 64)
    step_x = max(1, image.shape[1] // 64)
    sample = image[::step_y, ::step_x]
    if sample.ndim == 3:
        dark = np.any(sample < 235, axis=2)
    else:
        dark = sample < 235
    return float(np.mean(dark)) >= 0.002


def _uncovered_dark_ink_ratio(image: np.ndarray, rows: list[Any]) -> float:
    """Estimate ratio of dark-ink pixels outside detected OCR boxes on a fast downsampled grid."""
    if image is None or image.ndim < 2 or image.size == 0:
        return 0.0
    h, w = int(image.shape[0]), int(image.shape[1])
    if h < 16 or w < 16:
        return 0.0
    step_y = max(1, h // 128)
    step_x = max(1, w // 128)
    sample = image[::step_y, ::step_x]
    if sample.ndim == 3:
        dark = np.min(sample, axis=2) < 215
    else:
        dark = sample < 215
    sh, sw = dark.shape[:2]
    if not np.any(dark):
        return 0.0
    covered = np.zeros((sh, sw), dtype=bool)
    for row in rows:
        if not row or len(row) < 1:
            continue
        pts = row[0]
        if not pts:
            continue
        try:
            xs = [float(p[0]) for p in pts]
            ys = [float(p[1]) for p in pts]
        except Exception:
            continue
        x0 = max(0, int((min(xs) - 4.0) // step_x))
        y0 = max(0, int((min(ys) - 4.0) // step_y))
        x1 = min(sw, int((max(xs) + 4.0) // step_x) + 1)
        y1 = min(sh, int((max(ys) + 4.0) // step_y) + 1)
        if x1 > x0 and y1 > y0:
            covered[y0:y1, x0:x1] = True
    uncovered = dark & (~covered)
    return float(np.mean(uncovered))


def assess_ocr_retry_signals(image: np.ndarray, rows: list[Any]) -> tuple[bool, list[str]]:
    """Multi-signal OCR completeness gate (never relies on average confidence alone).

    Triggers high-res retry when any of the following holds:
    1. Empty detections on non-blank ink (`empty_on_nonblank_ink`)
    2. Low average confidence, weak p10 tail confidence, or elevated low-conf line share
    3. Any numeric/date/amount line below critical-token confidence threshold (`numeric_low_conf`)
    4. Small-font text detected (min box height < 15px or median < 20px) (`small_text_detected`)
    5. Significant dark ink outside detected boxes (`uncovered_dark_ink`)
    """
    reasons: list[str] = []
    if not rows:
        if _image_has_nonblank_ink(image):
            reasons.append("empty_on_nonblank_ink")
        return bool(reasons), reasons

    scores: list[float] = []
    numeric_scores: list[float] = []
    box_heights: list[float] = []
    for row in rows:
        if not row or len(row) < 2:
            continue
        pts = row[0]
        meta = row[1]
        if isinstance(meta, tuple) and len(meta) >= 2:
            txt = str(meta[0] or "")
            sc = float(meta[1] or 0.0)
            scores.append(sc)
            if _OCR_NUMERIC_LINE_RE.search(txt):
                numeric_scores.append(sc)
        if pts:
            try:
                ys = [float(p[1]) for p in pts]
                bh = max(ys) - min(ys)
                if bh > 0.0:
                    box_heights.append(bh)
            except Exception:
                pass

    if scores:
        avg_sc = sum(scores) / float(len(scores))
        sorted_sc = sorted(scores)
        p10_idx = max(0, int(0.10 * (len(sorted_sc) - 1)))
        p10_sc = sorted_sc[p10_idx]
        low_ratio = sum(1 for s in scores if s < 0.85) / float(len(scores))
        if avg_sc < _OCR_HIGHRES_RETRY_CONF:
            reasons.append("low_avg_conf")
        if p10_sc < _OCR_HIGHRES_RETRY_P10_CONF:
            reasons.append("low_p10_conf")
        if low_ratio > _OCR_HIGHRES_RETRY_LOW_RATIO:
            reasons.append("high_low_conf_ratio")

    if numeric_scores and min(numeric_scores) < _OCR_HIGHRES_RETRY_NUMERIC_CONF:
        reasons.append("numeric_low_conf")

    if box_heights:
        box_heights.sort()
        min_bh = box_heights[0]
        med_bh = box_heights[len(box_heights) // 2]
        if min_bh < _OCR_HIGHRES_RETRY_MIN_BOX_H or med_bh < _OCR_HIGHRES_RETRY_MED_BOX_H:
            reasons.append("small_text_detected")

    if _uncovered_dark_ink_ratio(image, rows) >= _OCR_HIGHRES_RETRY_UNCOVERED_INK:
        reasons.append("uncovered_dark_ink")

    return bool(reasons), reasons


class _RapidOCRAdapter:
    """Offline ONNX PP-OCR adapter with safe default 2000px and multi-signal adaptive retry when downscaled."""

    def __init__(self, engine: Any, *, det_max_side_len: int = _OCR_DEFAULT_DET_MAX_SIDE_LEN) -> None:
        self._engine = engine
        self._det_max_side_len = max(960, min(2400, int(det_max_side_len)))

    def _run_once(self, image: np.ndarray, *, cls: bool, max_side_len: int) -> list[Any]:
        has_msl = hasattr(self._engine, "max_side_len")
        prev_msl = getattr(self._engine, "max_side_len", None) if has_msl else None
        if has_msl:
            try:
                setattr(self._engine, "max_side_len", int(max_side_len))
            except Exception:
                has_msl = False
        try:
            try:
                res = self._engine(
                    image,
                    use_det=True,
                    use_cls=bool(cls),
                    use_rec=True,
                    max_side_len=int(max_side_len),
                )
            except TypeError:
                try:
                    res = self._engine(image, use_det=True, use_cls=bool(cls), use_rec=True)
                except TypeError:
                    res = self._engine(image)
        finally:
            if has_msl and prev_msl is not None:
                try:
                    setattr(self._engine, "max_side_len", prev_msl)
                except Exception:
                    pass
        if isinstance(res, tuple):
            items = res[0]
        else:
            boxes = getattr(res, "boxes", None)
            if boxes is not None:
                txts = getattr(res, "txts", None) or []
                scores = getattr(res, "scores", None) or []
                return [[box, (str(txt), float(sc))] for box, txt, sc in zip(boxes, txts, scores)]
            items = res
        if not items:
            return []
        rows: list[Any] = []
        for entry in items:
            if not entry or len(entry) < 3:
                continue
            box, text, score = entry[0], entry[1], entry[2]
            rows.append([box, (str(text), float(score))])
        return rows

    @staticmethod
    def _rows_quality(rows: list[Any]) -> tuple[int, int, float, float]:
        if not rows:
            return 0, 0, 0.0, 0.0
        scores: list[float] = []
        num_scores: list[float] = []
        char_count = 0
        for r in rows:
            if r and len(r) >= 2 and isinstance(r[1], tuple):
                txt = str(r[1][0] or "")
                sc = float(r[1][1] or 0.0)
                char_count += len(txt.strip())
                scores.append(sc)
                if _OCR_NUMERIC_LINE_RE.search(txt):
                    num_scores.append(sc)
        avg_sc = (sum(scores) / float(len(scores))) if scores else 0.0
        min_num_sc = min(num_scores) if num_scores else avg_sc
        return len(rows), char_count, avg_sc, min_num_sc

    def ocr(self, image: np.ndarray, cls: bool = False) -> list[Any]:
        global _OCR_HIGHRES_RETRIES
        eff_max = self._det_max_side_len
        rows = self._run_once(image, cls=cls, max_side_len=eff_max)
        # Multi-signal safety retry at 2000px whenever explicit opt-in downscaling (<2000px)
        # exhibits empty ink, small fonts, uncovered dark ink, low tail confidence, or weak numeric score.
        if (
            eff_max < _OCR_FALLBACK_DET_MAX_SIDE_LEN
            and image is not None
            and image.ndim >= 2
            and max(image.shape[:2]) > eff_max
        ):
            needs_retry, reasons = assess_ocr_retry_signals(image, rows)
            if needs_retry:
                with _OCR_STATS_LOCK:
                    _OCR_HIGHRES_RETRIES += 1
                    for rsn in reasons:
                        _OCR_RETRY_REASONS[rsn] = _OCR_RETRY_REASONS.get(rsn, 0) + 1
                retry_rows = self._run_once(image, cls=cls, max_side_len=_OCR_FALLBACK_DET_MAX_SIDE_LEN)
                cnt, chars, avg_sc, min_num = self._rows_quality(rows)
                r_cnt, r_chars, r_avg, r_min_num = self._rows_quality(retry_rows)
                if (
                    r_cnt > cnt
                    or (r_cnt == cnt and r_chars > chars)
                    or (r_cnt == cnt and r_chars == chars and (r_min_num > min_num or r_avg > avg_sc))
                ):
                    rows = retry_rows
        return [rows]


def _resolve_ocr_cpu_threads() -> int:
    """Resolve PaddleOCR / RapidOCR CPU thread count explicitly.

    Never let `OMP_NUM_THREADS=1` (injected by `import paddleocr` or test harnesses)
    choke OCR down to a single CPU thread.
    """
    raw = os.environ.get("PADDLE_OCR_CPU_THREADS", "").strip()
    if raw.isdigit() and int(raw) >= 1:
        return min(8, int(raw))
    cpu_n = os.cpu_count() or 4
    return min(4, max(2, cpu_n))


def _resolve_ocr_engine_preference() -> str:
    raw = os.environ.get("OCR_ENGINE_PREFERENCE", "").strip().lower()
    if not raw:
        try:
            from app.core.config import Settings

            raw = str(getattr(Settings(), "ocr_engine_preference", "") or "").strip().lower()
        except Exception:
            raw = ""
    if raw in {"rapidocr", "onnx", "onnxruntime"}:
        return "rapidocr"
    if raw in {"paddleocr", "paddle"}:
        return "paddleocr"
    # Default: RapidOCR on CPU hosts (faster/lighter); Paddle remains explicit opt-in.
    return "rapidocr"


def _new_rapidocr(cls: Any, kwargs: dict[str, Any]) -> Any:
    if sys.platform != "win32" or cls.__module__ != "rapidocr_onnxruntime.main":
        return cls(**kwargs)
    try:
        from rapidocr_onnxruntime.utils.infer_engine import OrtInferSession
    except ImportError:
        return cls(**kwargs)

    # RapidOCR 1.x disables the ORT CPU arena in a static factory, with no config key.
    factory = vars(OrtInferSession).get("_init_sess_opts")
    if not isinstance(factory, staticmethod):
        return cls(**kwargs)

    def cpu_arena_options(config: dict[str, Any]) -> Any:
        options = factory.__func__(config)
        options.enable_cpu_mem_arena = True
        return options

    # Construction is serialized by _OCR_LOCK. Restore the library before inference.
    OrtInferSession._init_sess_opts = staticmethod(cpu_arena_options)
    try:
        return cls(**kwargs)
    finally:
        OrtInferSession._init_sess_opts = factory


def _try_rapidocr_fallback() -> Any | None:
    """Initialize bundled-model offline RapidOCR (ONNXRuntime) with explicit CPU thread count & det cap."""
    cpu_threads = _resolve_ocr_cpu_threads()
    det_max_side = _resolve_ocr_det_max_side_len()
    for mod_name in ("rapidocr_onnxruntime", "rapidocr"):
        try:
            mod = __import__(mod_name, fromlist=["RapidOCR"])
            cls = getattr(mod, "RapidOCR", None)
            if cls is None:
                continue
            engine = None
            for init_kwargs in (
                {
                    "use_cls": False,
                    "rec_batch_num": 12,
                    "max_side_len": det_max_side,
                    "intra_op_num_threads": cpu_threads,
                    "inter_op_num_threads": 1,
                },
                {
                    "use_cls": False,
                    "rec_batch_num": 12,
                    "intra_op_num_threads": cpu_threads,
                    "inter_op_num_threads": 1,
                },
                {
                    "intra_op_num_threads": cpu_threads,
                    "inter_op_num_threads": 1,
                },
                {},
            ):
                try:
                    engine = _new_rapidocr(cls, init_kwargs)
                    break
                except TypeError:
                    continue
            if engine is None:
                continue
            return _RapidOCRAdapter(engine, det_max_side_len=det_max_side)
        except Exception as exc:
            logger.debug("RapidOCR via %s unavailable: %s: %s", mod_name, type(exc).__name__, exc)
    return None


def _ocr_engine():
    global _OCR, _OCR_ERROR, _OCR_FALLBACK_REASON, OCR_METHOD
    if _OCR is not None or _OCR_ERROR:
        return _OCR
    with _OCR_LOCK:
        if _OCR is not None or _OCR_ERROR:
            return _OCR
        pref = _resolve_ocr_engine_preference()
        if pref == "rapidocr":
            rapid = _try_rapidocr_fallback()
            if rapid is not None:
                logger.info(
                    "Using preferred offline RapidOCR (ONNXRuntime) engine (threads=%d, det_max_side=%d).",
                    _resolve_ocr_cpu_threads(),
                    _resolve_ocr_det_max_side_len(),
                )
                _OCR = rapid
                OCR_METHOD = "rapidocr_onnx"
                _OCR_FALLBACK_REASON = ""
                return _OCR
            _OCR_FALLBACK_REASON = "preferred_rapidocr_unavailable"
            logger.warning("Preferred RapidOCR unavailable; falling back to PaddleOCR.")

        vendor = _vendor_paddle_dir()
        det_dir, rec_dir, cls_dir, keys = _find_local_paddle_models()
        paddle_err = ""
        # 只用本机离线模型，避免 PaddleOCR 在离线机器上联网下载。
        if not (det_dir and rec_dir and keys):
            paddle_err = "no-local-model"
            logger.warning(
                "PaddleOCR local models missing under %s (det=%s, rec=%s, keys=%s)",
                vendor,
                bool(det_dir),
                bool(rec_dir),
                bool(keys),
            )
        else:
            # Resolve CPU threads BEFORE importing paddleocr (which sets OMP_NUM_THREADS=1 on import).
            cpu_threads = _resolve_ocr_cpu_threads()
            try:
                # SIGILL 会杀死进程，必须在首次 import/init 前关闭 IR 融合与 MKLDNN。
                _apply_paddle_cpu_safety_env()
                _preload_bundled_runtime_libs()
                from paddleocr import PaddleOCR

                _install_paddle_cpu_safety_patch()
            # paddle 在 CPU 不支持 AVX 时会在 import 阶段直接 sys.exit(1)；SystemExit 不是 Exception，
            # 必须一并捕获，否则整个 API 进程会退出而不是降级到 RapidOCR。
            except (Exception, SystemExit) as exc:
                paddle_err = f"{type(exc).__name__}:{exc}"
                logger.warning("PaddleOCR import failed: %s: %s", type(exc).__name__, exc)
                PaddleOCR = None  # type: ignore[assignment]

            if PaddleOCR is not None:
                # 先开 MKLDNN 会在 IR 融合阶段直接 SIGILL，同进程里无法再退回。
                # 只有显式打开 PADDLE_OCR_ENABLE_MKLDNN 才尝试加速核。
                enable_fast_kernels = os.environ.get("PADDLE_OCR_ENABLE_MKLDNN", "").strip().lower() in {
                    "1",
                    "true",
                    "yes",
                }
                mkldnn_attempts = (True, False) if enable_fast_kernels else (False,)
                base_kwargs: dict[str, Any] = {
                    "use_angle_cls": False,
                    "lang": "ch",
                    "show_log": False,
                    "use_gpu": False,
                    "cpu_threads": cpu_threads,
                    "rec_batch_num": _OCR_REC_BATCH_NUM,
                    "det_model_dir": str(det_dir),
                    "rec_model_dir": str(rec_dir),
                    "rec_char_dict_path": str(keys),
                }
                if cls_dir:
                    base_kwargs["cls_model_dir"] = str(cls_dir)

                last_exc: Exception | None = None
                for use_mkldnn in mkldnn_attempts:
                    try:
                        _OCR = PaddleOCR(enable_mkldnn=use_mkldnn, **base_kwargs)
                        OCR_METHOD = "paddleocr"
                        return _OCR
                    except Exception as exc:
                        last_exc = exc
                        logger.warning(
                            "PaddleOCR init failed (enable_mkldnn=%s, cpu_threads=%s): %s: %s",
                            use_mkldnn,
                            cpu_threads,
                            type(exc).__name__,
                            exc,
                        )
                paddle_err = f"{type(last_exc).__name__}:{last_exc}" if last_exc is not None else "init_failed"

        if pref != "rapidocr":
            fallback = _try_rapidocr_fallback()
            if fallback is not None:
                _OCR_FALLBACK_REASON = f"paddleocr_unavailable:{paddle_err}"
                logger.info("PaddleOCR unavailable (%s); using offline RapidOCR fallback.", paddle_err)
                _OCR = fallback
                OCR_METHOD = "rapidocr_onnx"
                return _OCR

        _OCR_ERROR = paddle_err or "ocr_unavailable"
        return None


def _image_pixel_key(image_bgr: np.ndarray, dpi: int) -> tuple[str, int, int, int]:
    """Build a strict content digest key for exact-pixel OCR/QR cache reuse."""
    arr = np.ascontiguousarray(image_bgr)
    h, w = arr.shape[:2]
    digest = hashlib.blake2b(memoryview(arr), digest_size=16).hexdigest()
    return (digest, int(h), int(w), int(dpi))


def _resolve_zxing_formats(zxingcpp: Any) -> Any:
    """Restrict zxingcpp scanning to document-relevant 2D/1D code formats for faster decoding."""
    global _ZXING_DOC_FORMATS, _ZXING_FORMATS_INIT
    if _ZXING_FORMATS_INIT:
        return _ZXING_DOC_FORMATS
    _ZXING_FORMATS_INIT = True
    bf = getattr(zxingcpp, "BarcodeFormat", None)
    if bf is None:
        return None
    bfs_cls = getattr(zxingcpp, "BarcodeFormats", None)
    vals = [
        getattr(bf, name, None)
        for name in ("QRCode", "MicroQRCode", "DataMatrix", "PDF417", "Code128", "Code39", "EAN13")
    ]
    vals = [v for v in vals if v is not None]
    if not vals:
        return None
    if bfs_cls is not None:
        try:
            _ZXING_DOC_FORMATS = bfs_cls(vals)
            return _ZXING_DOC_FORMATS
        except Exception:
            pass
    mask: Any = None
    for val in vals:
        mask = val if mask is None else (mask | val)
    _ZXING_DOC_FORMATS = mask
    return _ZXING_DOC_FORMATS


def _shift_qr_entries(
    entries: list[dict[str, Any]],
    offset_pt: tuple[float, float],
) -> list[dict[str, Any]]:
    ox, oy = float(offset_pt[0]), float(offset_pt[1])
    out: list[dict[str, Any]] = []
    for item in entries:
        bbox = item.get("bbox")
        shifted_bbox = (
            [
                round(ox + float(bbox[0]), 2),
                round(oy + float(bbox[1]), 2),
                round(ox + float(bbox[2]), 2),
                round(oy + float(bbox[3]), 2),
            ]
            if bbox and len(bbox) >= 4
            else None
        )
        out.append({"text": str(item.get("text") or ""), "bbox": shifted_bbox})
    return out


def _shift_ocr_units(
    units: list[dict[str, Any]],
    offset_pt: tuple[float, float],
) -> list[dict[str, Any]]:
    ox, oy = float(offset_pt[0]), float(offset_pt[1])
    out: list[dict[str, Any]] = []
    for u in units:
        b = u["bbox"]
        out.append(
            {
                **u,
                "bbox": [
                    round(ox + float(b[0]), 2),
                    round(oy + float(b[1]), 2),
                    round(ox + float(b[2]), 2),
                    round(oy + float(b[3]), 2),
                ],
            }
        )
    return out


def _dedupe_qr_hits(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(hits) <= 1:
        return hits
    out: list[dict[str, Any]] = []
    for item in hits:
        txt = str(item.get("text") or "")
        bbox = item.get("bbox")
        dup = False
        for prev in out:
            if str(prev.get("text") or "") != txt:
                continue
            pb = prev.get("bbox")
            if not bbox or not pb:
                dup = True
                break
            cx = (float(bbox[0]) + float(bbox[2])) / 2.0
            cy = (float(bbox[1]) + float(bbox[3])) / 2.0
            pcx = (float(pb[0]) + float(pb[2])) / 2.0
            pcy = (float(pb[1]) + float(pb[3])) / 2.0
            if abs(cx - pcx) <= 12.0 and abs(cy - pcy) <= 12.0:
                dup = True
                break
        if not dup:
            out.append(item)
    return out


def _collect_qr_candidate_boxes(
    page: dict[str, Any],
    *,
    pad_pt: float = 8.0,
) -> tuple[list[list[float]], bool]:
    """Collect and merge local candidate image ROIs for QR/barcode decoding.

    Returns (merged_roi_boxes, fallback_full_page).
    """
    pw = max(1.0, float(page.get("width") or 1.0))
    ph = max(1.0, float(page.get("height") or 1.0))
    page_area = pw * ph
    repeated_bg = set(page.get("repeatedBgXrefs") or [])
    raw_boxes: list[list[float]] = []
    for img in page.get("images") or []:
        bbox = img.get("bbox")
        if not bbox or len(bbox) < 4:
            continue
        if img.get("maskOnly"):
            continue
        if int(img.get("xref") or 0) in repeated_bg:
            continue
        x0, y0, x1, y1 = float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])
        w = max(0.0, x1 - x0)
        h = max(0.0, y1 - y0)
        if w < 12.0 or h < 12.0:
            continue
        if (w * h) / page_area >= 0.75:
            continue
        if max(w / h, h / w) > 12.0:
            continue
        px0 = max(0.0, x0 - pad_pt)
        py0 = max(0.0, y0 - pad_pt)
        px1 = min(pw, x1 + pad_pt)
        py1 = min(ph, y1 + pad_pt)
        if px1 > px0 and py1 > py0:
            raw_boxes.append([round(px0, 2), round(py0, 2), round(px1, 2), round(py1, 2)])

    if not raw_boxes:
        return [], False

    merged = list(raw_boxes)
    changed = True
    while changed:
        changed = False
        out: list[list[float]] = []
        while merged:
            cur = merged.pop(0)
            i = 0
            while i < len(merged):
                other = merged[i]
                if min(cur[2], other[2]) > max(cur[0], other[0]) and min(cur[3], other[3]) > max(cur[1], other[1]):
                    cur = [
                        min(cur[0], other[0]),
                        min(cur[1], other[1]),
                        max(cur[2], other[2]),
                        max(cur[3], other[3]),
                    ]
                    merged.pop(i)
                    changed = True
                else:
                    i += 1
            out.append(cur)
        merged = out

    union_area = sum(max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1]) for b in merged)
    if union_area / page_area >= 0.65:
        return [], True
    return merged, False


def _box_contained_in_any(box: list[float], containers: list[list[float]], tol: float = 4.0) -> bool:
    for c in containers:
        if (
            float(box[0]) >= float(c[0]) - tol
            and float(box[1]) >= float(c[1]) - tol
            and float(box[2]) <= float(c[2]) + tol
            and float(box[3]) <= float(c[3]) + tol
        ):
            return True
    return False


def _decode_qr(
    image_bgr: np.ndarray,
    dpi: int = OCR_RENDER_DPI,
    *,
    offset_pt: tuple[float, float] = (0.0, 0.0),
    pad_quiet_zone: bool = False,
    qr_cache: dict[tuple[str, int, int, int], list[dict[str, Any]]] | None = None,
    error_out: list[str] | None = None,
) -> list[dict[str, Any]]:
    if image_bgr is None or image_bgr.size == 0:
        return []
    cache_key: tuple[str, int, int, int] | None = None
    if qr_cache is not None:
        cache_key = _image_pixel_key(image_bgr, dpi)
        cached = qr_cache.get(cache_key)
        if cached is not None:
            return _shift_qr_entries(cached, offset_pt)
    try:
        import zxingcpp
    except Exception:
        if error_out is not None:
            error_out.append("zxingcpp_unavailable")
        return []

    pad_px = 12 if pad_quiet_zone else 0
    if pad_px > 0:
        scan_img = cv2.copyMakeBorder(
            image_bgr,
            pad_px,
            pad_px,
            pad_px,
            pad_px,
            cv2.BORDER_CONSTANT,
            value=(255, 255, 255),
        )
    else:
        scan_img = image_bgr

    formats = _resolve_zxing_formats(zxingcpp)
    try:
        if formats is not None:
            try:
                results = zxingcpp.read_barcodes(scan_img, formats=formats)
            except TypeError:
                results = zxingcpp.read_barcodes(scan_img)
        else:
            results = zxingcpp.read_barcodes(scan_img)
    except Exception as exc:
        if error_out is not None:
            error_out.append(f"qr_runtime_error:{type(exc).__name__}")
        return []

    found_rel: list[dict[str, Any]] = []
    scale = 72.0 / float(dpi)
    max_x_pt = image_bgr.shape[1] * scale
    max_y_pt = image_bgr.shape[0] * scale
    for item in results:
        pos = getattr(item, "position", None)
        points = []
        if pos is not None:
            for name in ("top_left", "top_right", "bottom_right", "bottom_left"):
                point = getattr(pos, name, None)
                if point is not None:
                    points.append(point)
            if not points:
                try:
                    points = list(pos)
                except TypeError:
                    points = []
        xs = [float(getattr(point, "x", 0)) - pad_px for point in points]
        ys = [float(getattr(point, "y", 0)) - pad_px for point in points]
        bbox = None
        if xs and ys:
            bbox = [
                round(max(0.0, min(xs) * scale), 2),
                round(max(0.0, min(ys) * scale), 2),
                round(min(max_x_pt, max(0.0, max(xs) * scale)), 2),
                round(min(max_y_pt, max(0.0, max(ys) * scale)), 2),
            ]
        found_rel.append({"text": str(getattr(item, "text", "") or ""), "bbox": bbox})
    if qr_cache is not None and cache_key is not None:
        qr_cache[cache_key] = found_rel
    return _shift_qr_entries(found_rel, offset_pt)


def _split_wide_crop(crop: np.ndarray, max_wh: float = _OCR_MAX_CROP_WH) -> list[np.ndarray]:
    """将长宽比超标的文本行沿最小墨迹字缝切分，避免 PP-OCRv4 SVTR 自注意力二次膨胀内存与延时。"""
    if crop is None or crop.size == 0 or crop.ndim < 2:
        return []
    h, w = crop.shape[:2]
    if h <= 0 or w <= 0 or (w / float(h)) <= max_wh:
        return [crop]
    target_w = max(int(h * max_wh), 120)
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
    ink = (255.0 - gray.astype(np.float32)).mean(axis=0)
    chunks: list[np.ndarray] = []
    start = 0
    while start < w:
        if w - start <= int(target_w * 1.05):
            chunks.append(crop[:, start:w])
            break
        lo = max(start + int(target_w * 0.65), start + 32)
        hi = min(start + target_w, w - 16)
        cut = (lo + int(np.argmin(ink[lo:hi]))) if hi > lo else min(start + target_w, w)
        if cut <= start:
            cut = min(start + target_w, w)
        chunks.append(crop[:, start:cut])
        start = cut
    return chunks


def _normalize_rec_crop(crop: np.ndarray) -> tuple[float, np.ndarray]:
    """将识别片段统一规范化至固定三档纵横比桶 (h=48, w=384/768/1152)，锁定 OneDNN 推理形状。"""
    target_h = 48
    h, w = crop.shape[:2] if crop is not None and crop.size > 0 else (0, 0)
    if h <= 0 or w <= 0:
        b = _OCR_REC_BUCKETS[0]
        return b, np.full((target_h, int(round(target_h * b)), 3), 255, dtype=np.uint8)
    wh = w / float(h)
    bucket = _OCR_REC_BUCKETS[-1]
    for cand in _OCR_REC_BUCKETS:
        if wh <= cand:
            bucket = cand
            break
    target_w = int(round(target_h * bucket))
    scaled_w = max(1, min(target_w, int(round(target_h * wh))))
    resized = cv2.resize(
        crop,
        (scaled_w, target_h),
        interpolation=cv2.INTER_AREA if h > target_h else cv2.INTER_LINEAR,
    )
    if scaled_w < target_w:
        resized = cv2.copyMakeBorder(
            resized,
            0,
            0,
            0,
            target_w - scaled_w,
            cv2.BORDER_CONSTANT,
            value=(255, 255, 255),
        )
    return bucket, resized


def _merge_uncovered_boxes(
    boxes: list[list[float]],
    page_w: float,
    page_h: float,
) -> list[list[float]]:
    """合并相交 ROI 框并在整体覆盖 >=75% 页面时回退单次整页 OCR，避免重叠全页大图重复识别。"""
    if not boxes:
        return []
    page_area = max(1.0, float(page_w) * float(page_h))
    cleaned: list[list[float]] = []
    for box in boxes:
        if not box or len(box) < 4:
            continue
        x0, y0, x1, y1 = float(box[0]), float(box[1]), float(box[2]), float(box[3])
        if x1 <= x0 or y1 <= y0:
            continue
        if ((x1 - x0) * (y1 - y0)) / page_area >= 0.75:
            return []
        cleaned.append([x0, y0, x1, y1])
    if not cleaned:
        return []

    merged = list(cleaned)
    changed = True
    while changed:
        changed = False
        out: list[list[float]] = []
        while merged:
            cur = merged.pop(0)
            i = 0
            while i < len(merged):
                other = merged[i]
                ix0 = max(cur[0], other[0])
                iy0 = max(cur[1], other[1])
                ix1 = min(cur[2], other[2])
                iy1 = min(cur[3], other[3])
                if ix1 > ix0 and iy1 > iy0:
                    cur = [
                        min(cur[0], other[0]),
                        min(cur[1], other[1]),
                        max(cur[2], other[2]),
                        max(cur[3], other[3]),
                    ]
                    merged.pop(i)
                    changed = True
                else:
                    i += 1
            out.append(cur)
        merged = out

    union_area = sum(max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1]) for b in merged)
    if union_area / page_area >= 0.75:
        return []
    return merged


def _run_bucketed_ocr(engine: Any, image: np.ndarray) -> list[Any] | None:
    """使用 text_detector + 字缝切分 + 三桶定形批处理调用 text_recognizer；不满足时返回 None 回退默认路径。"""
    if not (hasattr(engine, "text_detector") and hasattr(engine, "text_recognizer")):
        return None
    try:
        from paddleocr.tools.infer.utility import get_rotate_crop_image
    except Exception:
        return None

    dt_boxes, _ = engine.text_detector(image)
    if dt_boxes is None or len(dt_boxes) == 0:
        return []

    boxes = sorted(
        (box.astype(np.float32) for box in dt_boxes),
        key=lambda b: (round(float(np.min(b[:, 1])) / 10.0) * 10.0, float(np.min(b[:, 0]))),
    )

    by_bucket: dict[float, list[tuple[int, int, np.ndarray]]] = {}
    for bi, box in enumerate(boxes):
        crop = get_rotate_crop_image(image, box)
        parts = _split_wide_crop(crop)
        for ci, part in enumerate(parts):
            bucket, norm_crop = _normalize_rec_crop(part)
            by_bucket.setdefault(bucket, []).append((bi, ci, norm_crop))

    grouped: dict[int, list[tuple[int, str, float]]] = {}
    pad_for_mkldnn = os.environ.get("PADDLE_OCR_ENABLE_MKLDNN", "").strip().lower() in {"1", "true", "yes"}
    for bucket, items in by_bucket.items():
        if not items:
            continue
        real_n = len(items)
        batch_inputs = [it[2] for it in items]
        if pad_for_mkldnn:
            rem = real_n % _OCR_REC_BATCH_NUM
            if rem != 0:
                pad_n = _OCR_REC_BATCH_NUM - rem
                dummy = np.full(
                    (48, int(round(48 * bucket)), 3),
                    255,
                    dtype=np.uint8,
                )
                batch_inputs.extend([dummy] * pad_n)
        rec_res, _ = engine.text_recognizer(batch_inputs)
        for (bi, ci, _), payload in zip(items, (rec_res or [])[:real_n]):
            txt = str(payload[0] if isinstance(payload, (list, tuple)) else payload or "")
            sc = float(payload[1]) if isinstance(payload, (list, tuple)) and len(payload) > 1 else 0.0
            grouped.setdefault(bi, []).append((ci, txt, sc))

    rows: list[Any] = []
    for bi, box in enumerate(boxes):
        parts = grouped.get(bi)
        if not parts:
            continue
        parts.sort(key=lambda item: item[0])
        full_text = "".join(item[1] for item in parts)
        total_w = sum(max(1, len(item[1])) for item in parts)
        avg_score = sum(item[2] * max(1, len(item[1])) for item in parts) / float(max(1, total_w))
        rows.append([box, (full_text, avg_score)])
    return rows


def _ocr_image(
    image_bgr: np.ndarray,
    dpi: int = OCR_RENDER_DPI,
    *,
    offset_pt: tuple[float, float] = (0.0, 0.0),
    ocr_cache: dict[tuple[str, int, int, int], list[dict[str, Any]]] | None = None,
    error_out: list[str] | None = None,
) -> list[dict[str, Any]]:
    global _OCR_CALL_COUNT, _OCR_CACHE_HITS
    if image_bgr is None or image_bgr.size == 0:
        return []
    cache_key: tuple[str, int, int, int] | None = None
    if ocr_cache is not None:
        cache_key = _image_pixel_key(image_bgr, dpi)
        cached = ocr_cache.get(cache_key)
        if cached is not None:
            with _OCR_STATS_LOCK:
                _OCR_CACHE_HITS += 1
            return _shift_ocr_units(cached, offset_pt)
    engine = _ocr_engine()
    if engine is None:
        return []
    with _OCR_STATS_LOCK:
        _OCR_CALL_COUNT += 1
    h, w = image_bgr.shape[:2]
    max_side = max(h, w)
    eff_dpi = float(dpi)
    if max_side > _OCR_MAX_SIDE_PX:
        ratio = _OCR_MAX_SIDE_PX / float(max_side)
        resized = cv2.resize(
            image_bgr,
            (max(1, int(round(w * ratio))), max(1, int(round(h * ratio)))),
            interpolation=cv2.INTER_AREA,
        )
        eff_dpi = dpi * ratio
        image = np.ascontiguousarray(resized)
    else:
        image = np.ascontiguousarray(image_bgr)
    rows: list[Any] | None = None
    try:
        with _OCR_LOCK:
            try:
                rows = _run_bucketed_ocr(engine, image)
            except Exception as exc:
                logger.warning("Bucketed OCR failed, falling back to engine.ocr: %s: %s", type(exc).__name__, exc)
                rows = None
            if rows is None:
                pages = engine.ocr(image, cls=False)
                rows = pages[0] if pages else None
    except Exception as exc:
        logger.warning("OCR inference failed: %s: %s", type(exc).__name__, exc)
        if error_out is not None:
            error_out.append(f"ocr_runtime_error:{type(exc).__name__}:{exc}")
        return []
    units_rel: list[dict[str, Any]] = []
    scale = 72.0 / eff_dpi
    for row in rows or []:
        if not row or len(row) < 2:
            continue
        box, payload = row[0], row[1]
        text = str(payload[0] if isinstance(payload, (list, tuple)) else payload or "")
        score = float(payload[1]) if isinstance(payload, (list, tuple)) and len(payload) > 1 else 0.0
        norm = normalize_text(text)
        if not norm or score < 0.55:
            continue
        # 过滤 PaddleOCR 对纯色几何矩形产生的单符号幻觉（如 '■'、'□'）
        if len(norm) < 3 and not re.search(r"[\u4e00-\u9fffA-Za-z0-9]", norm):
            continue
        # 过滤低置信度的短英文/装饰性封面浮雕文字（如封面 3D 浮雕 RUI 误识为 RUF/RU）
        if len(norm) <= 4 and _OCR_ASCII_ONLY_RE.fullmatch(norm) and score < 0.78:
            continue
        # 过滤低置信度的单字背景噪点（保留清晰单字如 '男'/'女'/'是'/'否'）
        if len(norm) == 1 and re.search(r"[\u4e00-\u9fff]", norm) and score < 0.68:
            continue
        xs = [float(point[0]) for point in box]
        ys = [float(point[1]) for point in box]
        bbox = [
            round(min(xs) * scale, 2),
            round(min(ys) * scale, 2),
            round(max(xs) * scale, 2),
            round(max(ys) * scale, 2),
        ]
        units_rel.append(
            {
                "text": text,
                "norm": norm,
                "bbox": bbox,
                "font": "",
                "size": 0,
                "score": round(score, 4),
                "method": OCR_METHOD,
                "source": "ocr",
            }
        )
    if ocr_cache is not None and cache_key is not None:
        ocr_cache[cache_key] = units_rel
    return _shift_ocr_units(units_rel, offset_pt)


def _should_merge_ocr_lines(
    prev_lines: list[dict[str, Any]],
    curr: dict[str, Any],
    page_width: float,
) -> bool:
    if not prev_lines:
        return False
    prev = prev_lines[-1]
    pb = prev["bbox"]
    cb = curr["bbox"]
    ph = max(4.0, pb[3] - pb[1])
    ch = max(4.0, cb[3] - cb[1])
    if max(ph, ch) / min(ph, ch) > 1.65:
        return False
    v_gap = cb[1] - pb[3]
    if v_gap < -0.35 * min(ph, ch) or v_gap > max(12.0, 0.95 * max(ph, ch)):
        return False
    # Must overlap horizontally and share the same column band.
    x_overlap = min(pb[2], cb[2]) - max(pb[0], cb[0])
    min_w = max(8.0, min(pb[2] - pb[0], cb[2] - cb[0]))
    if x_overlap < 0.25 * min_w:
        return False
    col_x0 = min(item["bbox"][0] for item in prev_lines)
    if abs(cb[0] - col_x0) > max(32.0, 2.6 * ch):
        return False
    prev_text = str(prev.get("text") or "").strip()
    curr_text = str(curr.get("text") or "").strip()
    if not prev_text or not curr_text:
        return False
    prev_w = max(1.0, pb[2] - pb[0])
    curr_w = max(1.0, cb[2] - cb[0])
    prev_norm = str(prev.get("norm") or "")
    # Never merge short decorative/title lines, colon-terminated salutations/headings,
    # KV form rows, or standalone numbered headings into the following paragraph.
    if len(prev_norm) < 6 and prev_w < 0.22 * max(page_width, 1.0):
        return False
    if prev_text.endswith(("：", ":")):
        return False
    if _OCR_HEADING_START_RE.match(curr_text) or BUSINESS_KV_LABEL_RE.match(curr_text):
        return False
    if BUSINESS_KV_LABEL_RE.match(prev_text) and len(prev_norm) <= 28:
        return False
    if (
        len(prev_lines) == 1
        and _OCR_HEADING_START_RE.match(prev_text)
        and not prev_text.endswith(("，", ",", "、"))
        and prev_w < 0.78 * max(curr_w, 0.45 * max(page_width, 1.0))
    ):
        return False
    if (
        len(prev_lines) == 1
        and len(prev_norm) <= 14
        and not prev_text.endswith(("，", ",", "、"))
        and prev_w < 0.58 * curr_w
    ):
        return False
    # If previous line ended cleanly with a sentence terminator and is noticeably shorter than
    # column/next-line width, treat as paragraph boundary (even when prev_lines has only 1 line).
    col_max_x1 = max(item["bbox"][2] for item in prev_lines)
    col_w = max(1.0, col_max_x1 - col_x0, curr_w)
    prev_ratio = prev_w / col_w
    if prev_text.endswith(("。", "！", "？", "；", ";")) and prev_ratio < 0.85:
        return False
    return True


def _build_ocr_clauses(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Split a merged OCR paragraph into sentence clauses matching extract.py:_clauses_from_block."""
    if len(lines) == 1:
        line = lines[0]
        parts = [p.strip() for p in _OCR_CLAUSE_SPLIT_RE.split(line["text"]) if p and p.strip()]
        if len(parts) <= 1:
            return [line]
        out: list[dict[str, Any]] = []
        for part in parts:
            pn = normalize_text(part)
            if pn:
                out.append({**line, "text": part, "norm": pn})
        return out or [line]

    # Map each character index in joined paragraph text back to its constituent OCR line.
    joined_parts: list[str] = []
    char_line_idx: list[int] = []
    for idx, line in enumerate(lines):
        seg = str(line.get("text") or "").strip()
        if not seg:
            continue
        if joined_parts:
            prev_ch = joined_parts[-1][-1]
            cur_ch = seg[0]
            if prev_ch.isascii() and prev_ch.isalnum() and cur_ch.isascii() and cur_ch.isalnum():
                joined_parts.append(" ")
                char_line_idx.append(idx)
        joined_parts.append(seg)
        char_line_idx.extend([idx] * len(seg))
    full_text = "".join(joined_parts)
    if not full_text:
        return lines

    clauses: list[dict[str, Any]] = []
    cursor = 0
    for segment in _OCR_CLAUSE_SPLIT_RE.split(full_text):
        seg_len = len(segment)
        start = cursor
        end = cursor + seg_len
        cursor = end
        cleaned = segment.strip()
        norm = normalize_text(cleaned)
        if not norm:
            continue
        touched = sorted({char_line_idx[pos] for pos in range(start, min(end, len(char_line_idx)))})
        src_lines = [lines[i] for i in touched] if touched else lines
        bbox = [
            round(min(item["bbox"][0] for item in src_lines), 2),
            round(min(item["bbox"][1] for item in src_lines), 2),
            round(max(item["bbox"][2] for item in src_lines), 2),
            round(max(item["bbox"][3] for item in src_lines), 2),
        ]
        total_w = sum(max(1, len(item.get("norm") or "")) for item in src_lines)
        avg_score = sum(float(item.get("score") or 0.0) * max(1, len(item.get("norm") or "")) for item in src_lines) / float(max(1, total_w))
        min_score = min(float(item.get("score") or 0.0) for item in src_lines)
        clauses.append(
            {
                "text": cleaned,
                "norm": norm,
                "bbox": bbox,
                "font": "",
                "size": 0,
                "score": round(avg_score, 4),
                "minScore": round(min_score, 4),
                "method": OCR_METHOD,
                "source": "ocr",
            }
        )
    return clauses or lines


def _structure_ocr_blocks(
    units: list[dict[str, Any]],
    page_width: float,
    page_height: float,
) -> list[dict[str, Any]]:
    """Order OCR line units in multi-column reading order, merge soft-wrapped prose lines,
    and split paragraphs into sentence clauses aligned with native vector text extraction."""
    if not units:
        return []
    raw_items = [
        {
            "text": u["text"],
            "norm": u["norm"],
            "bbox": u["bbox"],
            "unit": u,
        }
        for u in units
    ]
    ordered, _cols = order_blocks_reading(raw_items, page_width or 1.0, page_height or 1.0)
    ordered_units = [item["unit"] for item in ordered]

    groups: list[list[dict[str, Any]]] = []
    for unit in ordered_units:
        if groups and _should_merge_ocr_lines(groups[-1], unit, page_width or 1.0):
            groups[-1].append(unit)
        else:
            groups.append([unit])

    blocks: list[dict[str, Any]] = []
    for grp in groups:
        clauses = _build_ocr_clauses(grp)
        text = "".join(c["text"] for c in clauses) if len(clauses) > 1 else clauses[0]["text"]
        bbox = [
            round(min(u["bbox"][0] for u in grp), 2),
            round(min(u["bbox"][1] for u in grp), 2),
            round(max(u["bbox"][2] for u in grp), 2),
            round(max(u["bbox"][3] for u in grp), 2),
        ]
        blocks.append(
            {
                "text": text,
                "norm": normalize_text(text),
                "bbox": bbox,
                "spans": [
                    {
                        "text": str(unit.get("text") or ""),
                        "bbox": unit.get("bbox"),
                        "font": "",
                        "size": float(unit.get("size") or 0),
                        "flags": 0,
                        "score": unit.get("score"),
                    }
                    for unit in grp
                ],
                "clauses": clauses,
                "source": "ocr",
            }
        )
    return blocks


def _inside_existing_blocks(bbox: list[float], blocks: list[dict[str, Any]]) -> bool:
    cx = (bbox[0] + bbox[2]) / 2.0
    cy = (bbox[1] + bbox[3]) / 2.0
    for block in blocks:
        b = block.get("bbox")
        if not b or len(b) < 4:
            continue
        if b[0] - 4.0 <= cx <= b[2] + 4.0 and b[1] - 4.0 <= cy <= b[3] + 4.0:
            return True
    return False


def _apply_hybrid_ocr_units(
    page: dict[str, Any],
    units: list[dict[str, Any]],
    ocr_errors: list[str],
) -> None:
    from app.services.pdf_compare.extract import refresh_page_features

    existing_blocks = list(page.get("blocks") or [])
    supplemental = [unit for unit in units if not _inside_existing_blocks(unit["bbox"], existing_blocks)]
    page["ocrBlocks"] = supplemental
    if ocr_errors:
        page["ocrError"] = ocr_errors[0]
    if not supplemental:
        if not ocr_errors and not units and _ocr_engine() is None:
            page["ocrError"] = _OCR_ERROR or "ocr_unavailable"
        return
    pw = float(page.get("width") or 0.0)
    ph = float(page.get("height") or 0.0)
    ocr_blocks = _structure_ocr_blocks(supplemental, pw, ph)
    merged, _cols = order_blocks_reading(existing_blocks + ocr_blocks, pw or 1.0, ph or 1.0)
    page["blocks"] = merged
    page["rawText"] = "\n".join(block["text"] for block in merged)
    page["normText"] = normalize_text(page["rawText"])
    page["charCount"] = len(page["normText"])
    if not page.get("tables"):
        page["tables"] = _from_blocks(merged)
    refresh_page_features(page)


def _apply_full_ocr_units(
    page: dict[str, Any],
    units: list[dict[str, Any]],
    ocr_errors: list[str],
) -> None:
    from app.services.pdf_compare.extract import refresh_page_features

    page["ocrBlocks"] = units
    if ocr_errors:
        page["ocrError"] = ocr_errors[0]
    if not units:
        if not ocr_errors and _ocr_engine() is None:
            page["ocrError"] = _OCR_ERROR or "ocr_unavailable"
        return
    pw = float(page.get("width") or 0.0)
    ph = float(page.get("height") or 0.0)
    blocks = _structure_ocr_blocks(units, pw, ph)
    page["textExtractable"] = True
    page["blocks"] = blocks
    page["rawText"] = "\n".join(block["text"] for block in blocks)
    page["lineText"] = page["rawText"]
    page["normText"] = normalize_text(page["rawText"])
    page["charCount"] = len(page["normText"])
    if not page.get("tables"):
        page["tables"] = _from_blocks(page["blocks"])
    refresh_page_features(page)


def _find_full_page_clean_scan_image(
    page: dict[str, Any],
    repeated_bg: set[int] | None = None,
) -> dict[str, Any] | None:
    """Detect a single near-full-page embedded bitmap eligible for SHA-256 OCR/QR cache reuse.

    Used both for pure scanned pages (no native text) and for hybrid pages whose uncovered
    image covers >=70% of the page (``_merge_uncovered_boxes`` returns [] to request one
    full-page OCR). Soft masks / hairline drawings / tiny native chrome text must not block
    reuse of identical image bytes across dozens of pages.
    """
    if page.get("garbledNativeText"):
        return None
    pw = max(1.0, float(page.get("width") or 1.0))
    ph = max(1.0, float(page.get("height") or 1.0))
    page_area = pw * ph
    bg_set = repeated_bg if repeated_bg is not None else set(page.get("repeatedBgXrefs") or [])
    # Prefer non-template images, but allow a repeated near-full-page bitmap when it is the
    # only content image (common for multi-page scanned attachments sharing xrefs).
    candidates = [
        img
        for img in (page.get("images") or [])
        if img.get("bbox")
        and len(img["bbox"]) >= 4
        and not img.get("maskOnly")
        and str(img.get("sha256") or "").strip()
    ]
    non_bg = [img for img in candidates if int(img.get("xref") or 0) not in bg_set]
    active_imgs = non_bg if non_bg else candidates
    if len(active_imgs) != 1:
        return None
    img = active_imgs[0]
    ib = img["bbox"]
    area = max(0.0, float(ib[2]) - float(ib[0])) * max(0.0, float(ib[3]) - float(ib[1]))
    if area / page_area < 0.70:
        return None
    if not _is_ocr_sha_cacheable_image(img, page, repeated_bg=bg_set):
        return None
    return img


def _has_vector_qr_candidate(page: dict[str, Any]) -> bool:
    """A tight cluster of many tiny square strokes is a vector QR, not a table rule."""
    small: list[list[float]] = []
    for item in page.get("drawings") or []:
        bbox = item.get("bbox") or []
        if len(bbox) < 4:
            continue
        width = abs(float(bbox[2]) - float(bbox[0]))
        height = abs(float(bbox[3]) - float(bbox[1]))
        if 1.5 <= width <= 8.0 and 1.5 <= height <= 8.0:
            small.append([float(v) for v in bbox[:4]])
    if len(small) < 20:
        return False
    min_x = min(box[0] for box in small)
    min_y = min(box[1] for box in small)
    max_x = max(box[2] for box in small)
    max_y = max(box[3] for box in small)
    return (max_x - min_x) <= 80 and (max_y - min_y) <= 80


def _fill_ocr(
    page: dict[str, Any],
    image: np.ndarray,
    *,
    hybrid: bool = False,
    ocr_cache: dict[tuple[str, int, int, int], list[dict[str, Any]]] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    ocr_errors: list[str] = []
    if hybrid:
        uncovered_boxes = _merge_uncovered_boxes(
            list(page.get("uncoveredImageBoxes") or []),
            float(page.get("width") or 0.0),
            float(page.get("height") or 0.0),
        )
        units: list[dict[str, Any]] = []
        if uncovered_boxes:
            ih, iw = image.shape[:2]
            px_scale = OCR_RENDER_DPI / 72.0
            pad_px = 8
            for ubox in uncovered_boxes:
                x0_px = max(0, int(float(ubox[0]) * px_scale) - pad_px)
                y0_px = max(0, int(float(ubox[1]) * px_scale) - pad_px)
                x1_px = min(iw, int(np.ceil(float(ubox[2]) * px_scale)) + pad_px)
                y1_px = min(ih, int(np.ceil(float(ubox[3]) * px_scale)) + pad_px)
                if x1_px - x0_px < 16 or y1_px - y0_px < 16:
                    continue
                roi = image[y0_px:y1_px, x0_px:x1_px]
                units.extend(
                    _ocr_image(
                        roi,
                        dpi=OCR_RENDER_DPI,
                        offset_pt=(x0_px * 72.0 / OCR_RENDER_DPI, y0_px * 72.0 / OCR_RENDER_DPI),
                        ocr_cache=ocr_cache,
                        error_out=ocr_errors,
                    )
                )
        else:
            units = _ocr_image(image, dpi=OCR_RENDER_DPI, ocr_cache=ocr_cache, error_out=ocr_errors)
        _apply_hybrid_ocr_units(page, units, ocr_errors)
        return units, ocr_errors

    units = _ocr_image(image, dpi=OCR_RENDER_DPI, ocr_cache=ocr_cache, error_out=ocr_errors)
    _apply_full_ocr_units(page, units, ocr_errors)
    return units, ocr_errors


def _downscale_for_qr(image: np.ndarray, src_dpi: int) -> tuple[np.ndarray, int]:
    if src_dpi > QR_RENDER_DPI and image.shape[0] > 0 and image.shape[1] > 0:
        qr_scale = QR_RENDER_DPI / float(src_dpi)
        qr_img = cv2.resize(
            image,
            (max(1, int(round(image.shape[1] * qr_scale))), max(1, int(round(image.shape[0] * qr_scale)))),
            interpolation=cv2.INTER_LINEAR,
        )
        return qr_img, QR_RENDER_DPI
    return image, src_dpi


def _rect_intersection_area(a: list[float], b: list[float]) -> float:
    ix = min(float(a[2]), float(b[2])) - max(float(a[0]), float(b[0]))
    iy = min(float(a[3]), float(b[3])) - max(float(a[1]), float(b[1]))
    return max(0.0, ix) * max(0.0, iy)


def _is_clean_embedded_image(
    img: dict[str, Any],
    page: dict[str, Any],
    *,
    repeated_bg: set[int] | None = None,
    ignore_native_text: bool = False,
) -> bool:
    """Return True only when an embedded image has a valid sha256 and no content occlusion.

    Soft-mask / mask-only siblings are ignored: they are compositing helpers for the same
    visual, not competing content images. When ``ignore_native_text`` is True (OCR SHA cache
    path), native text overlays are also ignored because they are already extracted into the
    text layer and hybrid OCR only needs the bitmap content.
    """
    sha = str(img.get("sha256") or "").strip()
    if not sha or img.get("maskOnly") or img.get("decodeFailed"):
        return False
    bbox = img.get("bbox")
    if not bbox or len(bbox) < 4:
        return False
    x0, y0, x1, y1 = float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])
    w, h = x1 - x0, y1 - y0
    if w < 12.0 or h < 12.0:
        return False
    bg = repeated_bg if repeated_bg is not None else set(page.get("repeatedBgXrefs") or [])

    for other in page.get("images") or []:
        if other is img:
            continue
        if other.get("maskOnly"):
            continue
        if int(other.get("xref") or 0) in bg:
            continue
        ob = other.get("bbox")
        if ob and len(ob) >= 4 and _rect_intersection_area(bbox, ob) > 4.0:
            return False

    if not ignore_native_text:
        for blk in page.get("blocks") or []:
            bb = blk.get("bbox")
            if bb and len(bb) >= 4 and _rect_intersection_area(bbox, bb) > 4.0:
                return False

    page_w = max(1.0, float(page.get("width") or w))
    page_h = max(1.0, float(page.get("height") or h))
    page_area = page_w * page_h

    inset = min(3.0, w * 0.1, h * 0.1)
    inner = [x0 + inset, y0 + inset, x1 - inset, y1 - inset]
    if inner[2] > inner[0] and inner[3] > inner[1]:
        decorative_draw_area = 0.0
        for drw in page.get("drawings") or []:
            db = drw.get("bbox") or drw.get("rect")
            if not db or len(db) < 4:
                continue
            dw = max(0.0, float(db[2]) - float(db[0]))
            dh = max(0.0, float(db[3]) - float(db[1]))
            # Zero-area strokes (hairline underlines) never occlude bitmap content for OCR reuse.
            if dw < 0.5 or dh < 0.5:
                continue
            # Allow a pure unfilled border rectangle hugging the outer frame of the image.
            if (
                not drw.get("fill")
                and abs(float(db[0]) - x0) <= 4.0
                and abs(float(db[1]) - y0) <= 4.0
                and abs(float(db[2]) - x1) <= 4.0
                and abs(float(db[3]) - y1) <= 4.0
            ):
                continue
            if _rect_intersection_area(inner, db) <= 4.0:
                continue
            # SHA-cache path: accumulate small decorative fills (sidebar chips). Dense vector
            # overlays (forms/checkboxes) still block reuse because their union area grows.
            if ignore_native_text:
                decorative_draw_area += dw * dh
                if decorative_draw_area / page_area >= 0.02:
                    return False
                continue
            return False
        if ignore_native_text and decorative_draw_area / page_area >= 0.02:
            return False

    return True


def _is_ocr_sha_cacheable_image(
    img: dict[str, Any],
    page: dict[str, Any],
    *,
    repeated_bg: set[int] | None = None,
) -> bool:
    """Eligibility for cross-page OCR/QR SHA-256 reuse of an embedded bitmap."""
    return _is_clean_embedded_image(img, page, repeated_bg=repeated_bg, ignore_native_text=True)


def _image_sha_cache_key(img: dict[str, Any]) -> tuple[str, float]:
    bbox = img["bbox"]
    w = max(1.0, float(bbox[2]) - float(bbox[0]))
    h = max(1.0, float(bbox[3]) - float(bbox[1]))
    return (str(img["sha256"]).strip(), round(w / h, 2))


def _normalize_qr_to_box(hits: list[dict[str, Any]], box: list[float]) -> list[dict[str, Any]]:
    x0, y0 = float(box[0]), float(box[1])
    w = max(1.0, float(box[2]) - x0)
    h = max(1.0, float(box[3]) - y0)
    out: list[dict[str, Any]] = []
    for item in hits:
        b = item.get("bbox")
        rel = None
        if b and len(b) >= 4:
            rel = [
                max(0.0, min(1.0, (float(b[0]) - x0) / w)),
                max(0.0, min(1.0, (float(b[1]) - y0) / h)),
                max(0.0, min(1.0, (float(b[2]) - x0) / w)),
                max(0.0, min(1.0, (float(b[3]) - y0) / h)),
            ]
        out.append({"text": str(item.get("text") or ""), "relBbox": rel})
    return out


def _remap_normalized_qr(entries: list[dict[str, Any]], box: list[float]) -> list[dict[str, Any]]:
    x0, y0 = float(box[0]), float(box[1])
    w = max(1.0, float(box[2]) - x0)
    h = max(1.0, float(box[3]) - y0)
    out: list[dict[str, Any]] = []
    for item in entries:
        rel = item.get("relBbox")
        bbox = (
            [
                round(x0 + float(rel[0]) * w, 2),
                round(y0 + float(rel[1]) * h, 2),
                round(x0 + float(rel[2]) * w, 2),
                round(y0 + float(rel[3]) * h, 2),
            ]
            if rel and len(rel) >= 4
            else None
        )
        out.append({"text": str(item.get("text") or ""), "bbox": bbox})
    return out


def _normalize_ocr_to_box(units: list[dict[str, Any]], box: list[float]) -> list[dict[str, Any]]:
    x0, y0 = float(box[0]), float(box[1])
    w = max(1.0, float(box[2]) - x0)
    h = max(1.0, float(box[3]) - y0)
    out: list[dict[str, Any]] = []
    for u in units:
        b = u["bbox"]
        rel = [
            max(0.0, min(1.0, (float(b[0]) - x0) / w)),
            max(0.0, min(1.0, (float(b[1]) - y0) / h)),
            max(0.0, min(1.0, (float(b[2]) - x0) / w)),
            max(0.0, min(1.0, (float(b[3]) - y0) / h)),
        ]
        out.append({**u, "relBbox": rel})
    return out


def _remap_normalized_ocr(entries: list[dict[str, Any]], box: list[float]) -> list[dict[str, Any]]:
    x0, y0 = float(box[0]), float(box[1])
    w = max(1.0, float(box[2]) - x0)
    h = max(1.0, float(box[3]) - y0)
    out: list[dict[str, Any]] = []
    for item in entries:
        rel = item["relBbox"]
        copied = {k: v for k, v in item.items() if k != "relBbox"}
        copied["bbox"] = [
            round(x0 + float(rel[0]) * w, 2),
            round(y0 + float(rel[1]) * h, 2),
            round(x0 + float(rel[2]) * w, 2),
            round(y0 + float(rel[3]) * h, 2),
        ]
        out.append(copied)
    return out


def _match_clean_image_for_box(
    box: list[float],
    page: dict[str, Any],
    *,
    repeated_bg: set[int] | None = None,
) -> dict[str, Any] | None:
    """Return the unique clean embedded image matching an uncovered box (within 2pt tolerance)."""
    matched: list[dict[str, Any]] = []
    for img in page.get("images") or []:
        ib = img.get("bbox")
        if not ib or len(ib) < 4:
            continue
        if (
            abs(float(ib[0]) - float(box[0])) <= 2.0
            and abs(float(ib[1]) - float(box[1])) <= 2.0
            and abs(float(ib[2]) - float(box[2])) <= 2.0
            and abs(float(ib[3]) - float(box[3])) <= 2.0
        ):
            matched.append(img)
    if len(matched) != 1:
        return None
    cand = matched[0]
    # OCR SHA reuse should ignore native text overlays (already extracted) and soft masks.
    return cand if _is_ocr_sha_cacheable_image(cand, page, repeated_bg=repeated_bg) else None


def _merge_boxes_list(raw_boxes: list[list[float]]) -> list[list[float]]:
    merged = [list(b) for b in raw_boxes]
    changed = True
    while changed:
        changed = False
        out: list[list[float]] = []
        while merged:
            cur = merged.pop(0)
            i = 0
            while i < len(merged):
                other = merged[i]
                if min(cur[2], other[2]) > max(cur[0], other[0]) and min(cur[3], other[3]) > max(cur[1], other[1]):
                    cur = [
                        min(cur[0], other[0]),
                        min(cur[1], other[1]),
                        max(cur[2], other[2]),
                        max(cur[3], other[3]),
                    ]
                    merged.pop(i)
                    changed = True
                else:
                    i += 1
            out.append(cur)
        merged = out
    return merged


def _partition_qr_candidates(
    page: dict[str, Any],
    *,
    pad_pt: float = 8.0,
) -> tuple[list[dict[str, Any]], list[list[float]], bool]:
    """Split local QR candidates into (clean_embedded_images, merged_other_roi_boxes, fallback_full_page)."""
    pw = max(1.0, float(page.get("width") or 1.0))
    ph = max(1.0, float(page.get("height") or 1.0))
    page_area = pw * ph
    repeated_bg = set(page.get("repeatedBgXrefs") or [])
    clean_imgs: list[dict[str, Any]] = []
    other_boxes: list[list[float]] = []
    all_boxes: list[list[float]] = []

    for img in page.get("images") or []:
        bbox = img.get("bbox")
        if not bbox or len(bbox) < 4:
            continue
        if img.get("maskOnly"):
            continue
        if int(img.get("xref") or 0) in repeated_bg:
            continue
        x0, y0, x1, y1 = float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])
        w = max(0.0, x1 - x0)
        h = max(0.0, y1 - y0)
        if w < 12.0 or h < 12.0:
            continue
        if (w * h) / page_area >= 0.75:
            continue
        if max(w / h, h / w) > 12.0:
            continue
        all_boxes.append([x0, y0, x1, y1])
        if _is_clean_embedded_image(img, page, repeated_bg=repeated_bg):
            clean_imgs.append(img)
        else:
            px0 = max(0.0, x0 - pad_pt)
            py0 = max(0.0, y0 - pad_pt)
            px1 = min(pw, x1 + pad_pt)
            py1 = min(ph, y1 + pad_pt)
            if px1 > px0 and py1 > py0:
                other_boxes.append([round(px0, 2), round(py0, 2), round(px1, 2), round(py1, 2)])

    if not all_boxes:
        return [], [], False

    merged_other = _merge_boxes_list(other_boxes) if other_boxes else []
    other_area = sum(max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1]) for b in merged_other)
    if other_area / page_area >= 0.65:
        return [], [], True
    return clean_imgs, merged_other, False


def _compute_unchanged_hybrid_skip_boxes(
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
    pre_pairs: list[dict[str, Any]] | None,
    *,
    policy_id: str = "general",
) -> dict[tuple[str, int], set[tuple[float, float, float, float]]]:
    """Identify clean uncovered embedded images that are byte-identical across confidently paired native pages.

    Skipping hybrid OCR on strictly unchanged clean images yields massive speedups on 50-120 page
    electronic PDFs with zero missed text diffs inside images.
    """
    if not pre_pairs:
        return {}
    old_map = {int(p["pageNumber"]): p for p in old_pages}
    new_map = {int(p["pageNumber"]): p for p in new_pages}
    skip_map: dict[tuple[str, int], set[tuple[float, float, float, float]]] = {}

    for pair in pre_pairs:
        if pair.get("relation") != "one_to_one" or not pair.get("confident"):
            continue
        op_no = int(pair.get("oldPage") or 0)
        np_no = int(pair.get("newPage") or 0)
        op = old_map.get(op_no)
        np_ = new_map.get(np_no)
        if op is None or np_ is None:
            continue
        if not (op.get("textExtractable") and np_.get("textExtractable")):
            continue
        if not (op.get("needsHybridOcr") and np_.get("needsHybridOcr")):
            continue
        if op.get("garbledNativeText") or np_.get("garbledNativeText"):
            continue
        if int(op.get("charCount") or 0) < 60 or int(np_.get("charCount") or 0) < 60:
            continue
        if policy_id == "policy_contract" and (op_no <= 2 or np_no <= 2):
            continue

        o_boxes = _merge_uncovered_boxes(
            list(op.get("uncoveredImageBoxes") or []),
            float(op.get("width") or 0.0),
            float(op.get("height") or 0.0),
        )
        n_boxes = _merge_uncovered_boxes(
            list(np_.get("uncoveredImageBoxes") or []),
            float(np_.get("width") or 0.0),
            float(np_.get("height") or 0.0),
        )
        if not o_boxes or not n_boxes:
            continue

        o_bg = set(op.get("repeatedBgXrefs") or [])
        n_bg = set(np_.get("repeatedBgXrefs") or [])
        new_buckets: dict[tuple[str, int, int], list[tuple[float, float, float, float]]] = {}
        for nb in n_boxes:
            n_img = _match_clean_image_for_box(nb, np_, repeated_bg=n_bg)
            if n_img is None:
                continue
            ib = n_img["bbox"]
            key = (
                str(n_img["sha256"]).strip(),
                int(round((float(ib[2]) - float(ib[0])) / 2.0)),
                int(round((float(ib[3]) - float(ib[1])) / 2.0)),
            )
            new_buckets.setdefault(key, []).append(
                (round(float(nb[0]), 2), round(float(nb[1]), 2), round(float(nb[2]), 2), round(float(nb[3]), 2))
            )

        for ob in o_boxes:
            o_img = _match_clean_image_for_box(ob, op, repeated_bg=o_bg)
            if o_img is None:
                continue
            ib = o_img["bbox"]
            key = (
                str(o_img["sha256"]).strip(),
                int(round((float(ib[2]) - float(ib[0])) / 2.0)),
                int(round((float(ib[3]) - float(ib[1])) / 2.0)),
            )
            candidates = new_buckets.get(key)
            if not candidates:
                continue
            matched_nb = candidates.pop(0)
            o_key = (round(float(ob[0]), 2), round(float(ob[1]), 2), round(float(ob[2]), 2), round(float(ob[3]), 2))
            skip_map.setdefault(("old", op_no), set()).add(o_key)
            skip_map.setdefault(("new", np_no), set()).add(matched_nb)

    return skip_map


def _run_qr_roi_for_page(
    page: dict[str, Any],
    sess: Any,
    pno: int,
    *,
    qr_cache: dict[tuple[str, int, int, int], list[dict[str, Any]]],
    qr_sha_cache: dict[tuple[str, float], list[dict[str, Any]]],
    exclude_boxes: list[list[float]] | None = None,
) -> tuple[list[dict[str, Any]], list[str], bool]:
    """Decode QR codes on local candidate images using sha256 dedup before clip rendering.

    Returns (qr_hits, qr_errors, fallback_full_page).
    """
    clean_imgs, other_boxes, fallback_full = _partition_qr_candidates(page)
    if fallback_full:
        return [], [], True
    if not clean_imgs and not other_boxes:
        return [], [], False

    excluded = exclude_boxes or []
    qr_hits: list[dict[str, Any]] = []
    qr_errors: list[str] = []

    for img in clean_imgs:
        ib = [float(v) for v in img["bbox"]]
        if excluded and _box_contained_in_any(ib, excluded):
            continue
        sha_key = _image_sha_cache_key(img)
        cached_norm = qr_sha_cache.get(sha_key)
        if cached_norm is not None:
            qr_hits.extend(_remap_normalized_qr(cached_norm, ib))
            continue
        roi_bgr, offset_pt = sess.render_clip(pno, ib, QR_RENDER_DPI)
        if roi_bgr.size == 0:
            continue
        local_errors: list[str] = []
        local_hits = _decode_qr(
            roi_bgr,
            dpi=QR_RENDER_DPI,
            offset_pt=offset_pt,
            pad_quiet_zone=True,
            qr_cache=qr_cache,
            error_out=local_errors,
        )
        if local_errors:
            qr_errors.extend(local_errors)
        else:
            qr_sha_cache[sha_key] = _normalize_qr_to_box(local_hits, ib)
        qr_hits.extend(local_hits)

    for qbox in other_boxes:
        if excluded and _box_contained_in_any(qbox, excluded):
            continue
        roi_bgr, offset_pt = sess.render_clip(pno, qbox, QR_RENDER_DPI)
        if roi_bgr.size == 0:
            continue
        qr_hits.extend(
            _decode_qr(
                roi_bgr,
                dpi=QR_RENDER_DPI,
                offset_pt=offset_pt,
                pad_quiet_zone=True,
                qr_cache=qr_cache,
                error_out=qr_errors,
            )
        )

    return _dedupe_qr_hits(qr_hits), qr_errors, False


def apply_ocr_and_qr(
    old_bytes: bytes,
    new_bytes: bytes,
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
    pairs: list[dict[str, Any]] | None = None,
    *,
    old_session: Any = None,
    new_session: Any = None,
    progress_callback: Any = None,
    pre_pairs: list[dict[str, Any]] | None = None,
    policy_id: str = "general",
) -> tuple[list[dict[str, Any]], str, str]:
    from app.services.pdf_compare.session import DocumentSession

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
        return [], "failed", "failed"

    flags = resolve_feature_flags()
    qr_roi_only = flags.qr_roi_only
    skip_unchanged_hybrid = flags.skip_unchanged_hybrid_ocr
    unchanged_skip_map = (
        _compute_unchanged_hybrid_skip_boxes(
            old_pages,
            new_pages,
            pre_pairs if pre_pairs is not None else pairs,
            policy_id=policy_id,
        )
        if skip_unchanged_hybrid
        else {}
    )

    ocr_cache: dict[tuple[str, int, int, int], list[dict[str, Any]]] = {}
    qr_cache: dict[tuple[str, int, int, int], list[dict[str, Any]]] = {}
    ocr_sha_cache: dict[tuple[str, float], list[dict[str, Any]]] = {}
    qr_sha_cache: dict[tuple[str, float], list[dict[str, Any]]] = {}
    ocr_ran = False
    ocr_failed = False
    rendered_pages = 0

    def _effective_hybrid_boxes(side: str, page: dict[str, Any]) -> tuple[list[list[float]], bool]:
        """Return (boxes_requiring_ocr, all_boxes_skipped_as_unchanged)."""
        pw = max(1.0, float(page.get("width") or 1.0))
        ph = max(1.0, float(page.get("height") or 1.0))
        merged = _merge_uncovered_boxes(list(page.get("uncoveredImageBoxes") or []), pw, ph)
        if not merged:
            return [], False
        skip_set = unchanged_skip_map.get((side, int(page["pageNumber"])))
        if not skip_set:
            return merged, False
        remaining = [
            b
            for b in merged
            if (round(float(b[0]), 2), round(float(b[1]), 2), round(float(b[2]), 2), round(float(b[3]), 2))
            not in skip_set
        ]
        return remaining, len(remaining) == 0

    total_ocr_pages = 0
    for side, pages in (("old", old_pages), ("new", new_pages)):
        for page in pages:
            if not page.get("textExtractable"):
                total_ocr_pages += 1
            elif bool(page.get("needsHybridOcr")):
                _rem, all_skipped = _effective_hybrid_boxes(side, page)
                if not all_skipped:
                    total_ocr_pages += 1

    done_ocr_pages = 0
    progress_lock = threading.Lock()
    if progress_callback is not None and total_ocr_pages > 0:
        try:
            progress_callback("ocr", f"正在执行 OCR 与二维码识别（0/{total_ocr_pages} 页）...", 15)
        except Exception:
            pass

    def _report_ocr_page_done() -> None:
        nonlocal done_ocr_pages
        with progress_lock:
            done_ocr_pages += 1
            current = done_ocr_pages
        if progress_callback is not None and total_ocr_pages > 0:
            pct = min(72, 15 + int(57 * current / total_ocr_pages))
            try:
                progress_callback(
                    "ocr",
                    f"正在执行 OCR 与二维码识别（{current}/{total_ocr_pages} 页）...",
                    pct,
                )
            except Exception:
                pass

    full_page_queue: list[dict[str, Any]] = []
    try:
        for side, pages, sess in (("old", old_pages, active_old), ("new", new_pages, active_new)):
            can_clip = hasattr(sess, "render_clip")
            for page in pages:
                pno = int(page["pageNumber"])
                needs_full_ocr = not page.get("textExtractable")
                needs_hybrid_ocr = bool(page.get("needsHybridOcr"))
                repeated_bg = set(page.get("repeatedBgXrefs") or [])
                pw = max(1.0, float(page.get("width") or 1.0))
                ph = max(1.0, float(page.get("height") or 1.0))
                page_area = pw * ph
                has_local_qr_candidate = any(
                    int(img.get("xref") or 0) not in repeated_bg
                    and (
                        (max(0.0, float(img["bbox"][2]) - float(img["bbox"][0]))
                         * max(0.0, float(img["bbox"][3]) - float(img["bbox"][1]))) / page_area
                        < 0.75
                    )
                    for img in (page.get("images") or [])
                    if img.get("bbox")
                )
                has_vector_qr = _has_vector_qr_candidate(page)
                needs_qr = needs_full_ocr or needs_hybrid_ocr or has_local_qr_candidate or has_vector_qr

                # If all hybrid OCR boxes on this paired native page are byte-identical unchanged clean images,
                # skip redundant hybrid OCR while still keeping QR verification intact.
                hybrid_remaining_boxes: list[list[float]] = []
                if needs_hybrid_ocr and not needs_full_ocr:
                    hybrid_remaining_boxes, all_hybrid_skipped = _effective_hybrid_boxes(side, page)
                    if all_hybrid_skipped:
                        needs_hybrid_ocr = False
                        page["ocrBlocks"] = []
                        page["hybridOcrSkippedUnchanged"] = True

                if not needs_full_ocr and not needs_hybrid_ocr and not needs_qr:
                    page["ocrBlocks"] = []
                    page["qrCodes"] = []
                    continue

                # Fast path 1: native page needing ONLY QR -> sha256 dedup + local ROI clip rendering.
                if not needs_full_ocr and not needs_hybrid_ocr and qr_roi_only and can_clip and not has_vector_qr:
                    try:
                        qr_hits, qr_errors, fallback_full = _run_qr_roi_for_page(
                            page,
                            sess,
                            pno,
                            qr_cache=qr_cache,
                            qr_sha_cache=qr_sha_cache,
                        )
                    except Exception:
                        page["qrCodes"] = []
                        page["qrError"] = "render_failed"
                        page["ocrBlocks"] = []
                        continue
                    if not fallback_full:
                        page["qrCodes"] = qr_hits
                        if qr_errors:
                            page["qrError"] = qr_errors[0]
                        page["ocrBlocks"] = []
                        rendered_pages += 1
                        if rendered_pages % 16 == 0:
                            gc.collect()
                        continue

                # Fast path 2: hybrid OCR page with bounded uncovered image ROIs -> sha256 dedup + clip-render ROIs only.
                if needs_hybrid_ocr and not needs_full_ocr and qr_roi_only and can_clip and not has_vector_qr:
                    uncovered_boxes = hybrid_remaining_boxes or _merge_uncovered_boxes(
                        list(page.get("uncoveredImageBoxes") or []),
                        pw,
                        ph,
                    )
                    _, _, qr_fallback_full = _partition_qr_candidates(page) if needs_qr else ([], [], False)
                    if uncovered_boxes and not qr_fallback_full:
                        ocr_ran = True
                        units: list[dict[str, Any]] = []
                        ocr_errors: list[str] = []
                        qr_hits = []
                        qr_errors = []
                        pad_pt = 4.0
                        padded_uncovered: list[list[float]] = []
                        try:
                            for ubox in uncovered_boxes:
                                clean_img = _match_clean_image_for_box(ubox, page, repeated_bg=repeated_bg)
                                if clean_img is not None:
                                    ib = [float(v) for v in clean_img["bbox"]]
                                    sha_key = _image_sha_cache_key(clean_img)
                                    cached_ocr = ocr_sha_cache.get(sha_key)
                                    if cached_ocr is not None:
                                        units.extend(_remap_normalized_ocr(cached_ocr, ib))
                                        if needs_qr:
                                            cached_qr = qr_sha_cache.get(sha_key)
                                            if cached_qr is not None:
                                                qr_hits.extend(_remap_normalized_qr(cached_qr, ib))
                                                padded_uncovered.append(ib)
                                        else:
                                            padded_uncovered.append(ib)
                                        continue

                                    roi_bgr, offset_pt = sess.render_clip(pno, ib, OCR_RENDER_DPI)
                                    padded_uncovered.append(ib)
                                    if roi_bgr.size == 0 or roi_bgr.shape[0] < 16 or roi_bgr.shape[1] < 16:
                                        continue
                                    local_ocr_errors: list[str] = []
                                    local_units = _ocr_image(
                                        roi_bgr,
                                        dpi=OCR_RENDER_DPI,
                                        offset_pt=offset_pt,
                                        ocr_cache=ocr_cache,
                                        error_out=local_ocr_errors,
                                    )
                                    if local_ocr_errors:
                                        ocr_errors.extend(local_ocr_errors)
                                    else:
                                        ocr_sha_cache[sha_key] = _normalize_ocr_to_box(local_units, ib)
                                    units.extend(local_units)
                                    if needs_qr:
                                        cached_qr = qr_sha_cache.get(sha_key)
                                        if cached_qr is not None:
                                            qr_hits.extend(_remap_normalized_qr(cached_qr, ib))
                                        else:
                                            qr_roi, qr_dpi = _downscale_for_qr(roi_bgr, OCR_RENDER_DPI)
                                            local_qr_errors: list[str] = []
                                            local_qr = _decode_qr(
                                                qr_roi,
                                                dpi=qr_dpi,
                                                offset_pt=offset_pt,
                                                pad_quiet_zone=True,
                                                qr_cache=qr_cache,
                                                error_out=local_qr_errors,
                                            )
                                            if local_qr_errors:
                                                qr_errors.extend(local_qr_errors)
                                            else:
                                                qr_sha_cache[sha_key] = _normalize_qr_to_box(local_qr, ib)
                                            qr_hits.extend(local_qr)
                                    continue

                                pbox = [
                                    max(0.0, float(ubox[0]) - pad_pt),
                                    max(0.0, float(ubox[1]) - pad_pt),
                                    min(pw, float(ubox[2]) + pad_pt),
                                    min(ph, float(ubox[3]) + pad_pt),
                                ]
                                padded_uncovered.append(pbox)
                                roi_bgr, offset_pt = sess.render_clip(pno, pbox, OCR_RENDER_DPI)
                                if roi_bgr.size == 0 or roi_bgr.shape[0] < 16 or roi_bgr.shape[1] < 16:
                                    continue
                                units.extend(
                                    _ocr_image(
                                        roi_bgr,
                                        dpi=OCR_RENDER_DPI,
                                        offset_pt=offset_pt,
                                        ocr_cache=ocr_cache,
                                        error_out=ocr_errors,
                                    )
                                )
                                if needs_qr:
                                    qr_roi, qr_dpi = _downscale_for_qr(roi_bgr, OCR_RENDER_DPI)
                                    qr_hits.extend(
                                        _decode_qr(
                                            qr_roi,
                                            dpi=qr_dpi,
                                            offset_pt=offset_pt,
                                            pad_quiet_zone=True,
                                            qr_cache=qr_cache,
                                            error_out=qr_errors,
                                        )
                                    )
                            if needs_qr:
                                extra_qr_hits, extra_qr_errs, _ = _run_qr_roi_for_page(
                                    page,
                                    sess,
                                    pno,
                                    qr_cache=qr_cache,
                                    qr_sha_cache=qr_sha_cache,
                                    exclude_boxes=padded_uncovered,
                                )
                                qr_hits.extend(extra_qr_hits)
                                qr_errors.extend(extra_qr_errs)
                        except Exception:
                            page["qrCodes"] = []
                            page["ocrError"] = "render_failed"
                            ocr_failed = True
                            _report_ocr_page_done()
                            continue

                        page["qrCodes"] = _dedupe_qr_hits(qr_hits)
                        if qr_errors:
                            page["qrError"] = qr_errors[0]
                        _apply_hybrid_ocr_units(page, units, ocr_errors)
                        if page.get("ocrError"):
                            ocr_failed = True
                        _report_ocr_page_done()
                        rendered_pages += 1
                        if rendered_pages % 8 == 0:
                            gc.collect()
                        continue

                # Defer full-page rasterization items so identical scanned / near-full-page hybrid
                # bitmaps share SHA-256 cache and rendering page k+1 overlaps with OCR/QR on page k.
                # Hybrid pages whose uncovered ROI covers >=75% page escalate here with empty
                # merged boxes; they MUST still resolve clean_scan_img or every repeated SHA pays
                # a full 200 DPI PaddleOCR (~10s) again.
                clean_scan_img = _find_full_page_clean_scan_image(page, repeated_bg)
                full_page_queue.append(
                    {
                        "side": side,
                        "page": page,
                        "sess": sess,
                        "pno": pno,
                        "needs_full_ocr": needs_full_ocr,
                        "needs_hybrid_ocr": needs_hybrid_ocr,
                        "needs_qr": needs_qr,
                        "target_dpi": OCR_RENDER_DPI if (needs_full_ocr or needs_hybrid_ocr) else QR_RENDER_DPI,
                        "clean_scan_img": clean_scan_img,
                        "sha_key": _image_sha_cache_key(clean_scan_img) if clean_scan_img is not None else None,
                    }
                )

        # Execute full-page OCR/QR queue with cross-side SHA-256 reuse.
        # Phase A: OCR each unique sha_key once (bounded parallel on multi-core hosts).
        # Phase B: walk the queue applying cache hits / handling non-cacheable pages.
        if full_page_queue:
            session_locks: dict[int, threading.Lock] = {
                id(active_old): threading.Lock(),
                id(active_new): threading.Lock(),
            }
            sha_cache_lock = threading.Lock()

            def _render_item(item: dict[str, Any]) -> np.ndarray:
                lock = session_locks.setdefault(id(item["sess"]), threading.Lock())
                with lock:
                    return item["sess"].render_page(item["pno"], item["target_dpi"], cache=False)

            def _apply_sha_cache_hit(item: dict[str, Any]) -> bool:
                nonlocal ocr_ran
                sha_key = item["sha_key"]
                clean_scan_img = item["clean_scan_img"]
                needs_full_ocr = bool(item["needs_full_ocr"])
                needs_hybrid_ocr = bool(item["needs_hybrid_ocr"])
                needs_qr = bool(item["needs_qr"])
                if (
                    sha_key is None
                    or clean_scan_img is None
                    or not (needs_full_ocr or needs_hybrid_ocr)
                    or sha_key not in ocr_sha_cache
                    or (needs_qr and sha_key not in qr_sha_cache)
                ):
                    return False
                page = item["page"]
                ib = [float(v) for v in clean_scan_img["bbox"]]
                remapped_units = _remap_normalized_ocr(ocr_sha_cache[sha_key], ib)
                ocr_ran = True
                if needs_full_ocr:
                    _apply_full_ocr_units(page, remapped_units, [])
                else:
                    _apply_hybrid_ocr_units(page, remapped_units, [])
                if needs_qr:
                    page["qrCodes"] = _dedupe_qr_hits(_remap_normalized_qr(qr_sha_cache[sha_key], ib))
                else:
                    page["qrCodes"] = []
                page["ocrCacheReused"] = True
                _report_ocr_page_done()
                return True

            def _ocr_unique_leader(item: dict[str, Any]) -> None:
                """Render + OCR one unique SHA leader and populate the shared SHA caches."""
                nonlocal ocr_ran, ocr_failed, rendered_pages
                with sha_cache_lock:
                    if _apply_sha_cache_hit(item):
                        return
                page = item["page"]
                needs_full_ocr = bool(item["needs_full_ocr"])
                needs_hybrid_ocr = bool(item["needs_hybrid_ocr"])
                needs_qr = bool(item["needs_qr"])
                target_dpi = int(item["target_dpi"])
                clean_scan_img = item["clean_scan_img"]
                sha_key = item["sha_key"]
                try:
                    image = _render_item(item)
                except Exception:
                    page["qrCodes"] = []
                    if needs_full_ocr or needs_hybrid_ocr:
                        page["ocrError"] = "render_failed"
                        ocr_failed = True
                        _report_ocr_page_done()
                    else:
                        page["qrError"] = "render_failed"
                    return
                try:
                    qr_errors: list[str] = []
                    if needs_qr:
                        qr_img, qr_dpi = _downscale_for_qr(image, target_dpi)
                        page["qrCodes"] = _decode_qr(
                            qr_img,
                            dpi=qr_dpi,
                            qr_cache=qr_cache,
                            error_out=qr_errors,
                        )
                    else:
                        page["qrCodes"] = []

                    if not needs_full_ocr and not needs_hybrid_ocr:
                        page["ocrBlocks"] = []
                    else:
                        ocr_ran = True
                        # Re-check cache after render: a parallel leader may have filled it.
                        with sha_cache_lock:
                            if (
                                sha_key is not None
                                and sha_key in ocr_sha_cache
                                and (not needs_qr or sha_key in qr_sha_cache)
                            ):
                                ib = [float(v) for v in clean_scan_img["bbox"]]
                                remapped = _remap_normalized_ocr(ocr_sha_cache[sha_key], ib)
                                if needs_full_ocr:
                                    _apply_full_ocr_units(page, remapped, [])
                                else:
                                    _apply_hybrid_ocr_units(page, remapped, [])
                                if needs_qr:
                                    page["qrCodes"] = _dedupe_qr_hits(
                                        _remap_normalized_qr(qr_sha_cache[sha_key], ib)
                                    )
                                page["ocrCacheReused"] = True
                                _report_ocr_page_done()
                                return
                        units_out, ocr_errors_out = _fill_ocr(
                            page,
                            image,
                            hybrid=needs_hybrid_ocr and not needs_full_ocr,
                            ocr_cache=ocr_cache,
                        )
                        if page.get("ocrError"):
                            ocr_failed = True
                        elif (
                            sha_key is not None
                            and clean_scan_img is not None
                            and (needs_full_ocr or needs_hybrid_ocr)
                            and not ocr_errors_out
                        ):
                            ib = [float(v) for v in clean_scan_img["bbox"]]
                            with sha_cache_lock:
                                ocr_sha_cache[sha_key] = _normalize_ocr_to_box(units_out, ib)
                        _report_ocr_page_done()

                    if qr_errors:
                        page["qrError"] = qr_errors[0]
                    elif (
                        needs_qr
                        and sha_key is not None
                        and clean_scan_img is not None
                        and (needs_full_ocr or needs_hybrid_ocr)
                    ):
                        ib = [float(v) for v in clean_scan_img["bbox"]]
                        with sha_cache_lock:
                            qr_sha_cache[sha_key] = _normalize_qr_to_box(page.get("qrCodes") or [], ib)
                finally:
                    del image
                    rendered_pages += 1
                    if rendered_pages % 8 == 0:
                        gc.collect()

            # Phase A: unique SHA leaders (and non-cacheable pages) first.
            seen_sha: set[tuple[str, float]] = set()
            leaders: list[dict[str, Any]] = []
            leader_page_ids: set[int] = set()
            for item in full_page_queue:
                sha_key = item["sha_key"]
                if sha_key is None:
                    leaders.append(item)
                    leader_page_ids.add(id(item["page"]))
                    continue
                if sha_key in seen_sha:
                    continue
                seen_sha.add(sha_key)
                leaders.append(item)
                leader_page_ids.add(id(item["page"]))

            # Serial unique-SHA leaders: concurrent RapidOCR/ONNX on 4C oversubscribes and
            # was measured slower than one warm engine. Fan-out still collapses duplicates.
            for item in leaders:
                _ocr_unique_leader(item)

            # Phase B: fan-out SHA cache hits onto follower pages.
            for item in full_page_queue:
                if id(item["page"]) in leader_page_ids:
                    continue
                if not _apply_sha_cache_hit(item):
                    _ocr_unique_leader(item)

        qr_diffs = diff_qr_pages(old_pages, new_pages, pairs or [])
    finally:
        if own_old:
            active_old.close()
        if own_new:
            active_new.close()

    if ocr_failed and not any(page.get("ocrBlocks") for page in old_pages + new_pages):
        ocr_state = "failed"
    elif ocr_ran:
        pending = [page for page in old_pages + new_pages if page.get("ocrError")]
        ocr_state = "degraded" if pending else "verified"
    else:
        ocr_state = "not_needed"

    if pairs:
        qr_diffs, qr_audit = diff_qr_pages_with_audit(old_pages, new_pages, pairs)
        qr_state, _ = evaluate_qr_coverage(
            old_pages,
            new_pages,
            pairs,
            verified_reflow_old_pages=qr_audit.get("verifiedReflowOldPages"),
            verified_reflow_new_pages=qr_audit.get("verifiedReflowNewPages"),
        )
    else:
        qr_state = "not_run"
    return qr_diffs, ocr_state, qr_state


def evaluate_qr_coverage(
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
    *,
    verified_reflow_old_pages: set[int] | None = None,
    verified_reflow_new_pages: set[int] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Honest QR coverage accounting: unconfident / qrError / unverified pages never report verified.

    Reflow groups (`split_candidate`, `merge_candidate`, `nm_reflow_group`) are counted as
    verified ONLY when explicitly corroborated by `diff_qr_pages_with_audit` via
    `verified_reflow_old_pages` / `verified_reflow_new_pages` and free of `qrError` /
    `qrScanSuspicious` flags.
    """
    if not pairs:
        if not old_pages and not new_pages:
            return "not_present", []
        return "skipped_by_mode", [
            {
                "side": "pair",
                "module": "qr",
                "reason": "qr_skipped_no_page_pairs",
                "blocking": False,
            }
        ]

    uninspected: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    has_qr_error = False
    for side, pages in (("old", old_pages), ("new", new_pages)):
        for page in pages:
            qr_err = str(page.get("qrError") or "").strip()
            if not qr_err and page.get("qrScanSuspicious"):
                qr_err = "qr_decode_suspicious_candidate"
            if not qr_err:
                continue
            has_qr_error = True
            pno = int(page["pageNumber"])
            key = (side, pno)
            if key not in seen:
                seen.add(key)
                uninspected.append(
                    {
                        "side": side,
                        "page": pno,
                        "module": "qr",
                        "reason": qr_err,
                        "blocking": True,
                    }
                )

    v_reflow_old = set(verified_reflow_old_pages or set())
    v_reflow_new = set(verified_reflow_new_pages or set())
    confident_count = 0
    reflow_verified_count = 0
    for pair in pairs:
        rel = str(pair.get("relation") or "uncertain")
        conf = bool(pair.get("confident"))
        if rel == "one_to_one" and conf:
            confident_count += 1
            continue
        if rel in {"missing", "added"}:
            continue

        old_pnos = [
            int(p)
            for p in (pair.get("oldPages") or ([pair["oldPage"]] if pair.get("oldPage") is not None else []))
        ]
        new_pnos = [
            int(p)
            for p in (pair.get("newPages") or ([pair["newPage"]] if pair.get("newPage") is not None else []))
        ]

        if rel in {"split_candidate", "merge_candidate", "nm_reflow_group"}:
            if (
                old_pnos
                and new_pnos
                and all(p in v_reflow_old for p in old_pnos)
                and all(p in v_reflow_new for p in new_pnos)
            ):
                reflow_verified_count += 1
                # Reflow group QR comparison verifies decoded payload multisets across pages,
                # not 1:1 spatial layout/size equivalence -> honestly record partially_verified.
                for pno in old_pnos:
                    key = ("old", int(pno))
                    if key not in seen:
                        seen.add(key)
                        uninspected.append(
                            {
                                "side": "old",
                                "page": int(pno),
                                "module": "qr",
                                "reason": f"qr_group_payload_only_on_{rel}",
                                "blocking": False,
                            }
                        )
                for pno in new_pnos:
                    key = ("new", int(pno))
                    if key not in seen:
                        seen.add(key)
                        uninspected.append(
                            {
                                "side": "new",
                                "page": int(pno),
                                "module": "qr",
                                "reason": f"qr_group_payload_only_on_{rel}",
                                "blocking": False,
                            }
                        )
                continue

        is_blk = rel in {"uncertain", "unreadable"} or (rel == "one_to_one" and not conf)
        for pno in old_pnos:
            key = ("old", int(pno))
            if key not in seen:
                seen.add(key)
                uninspected.append(
                    {
                        "side": "old",
                        "page": int(pno),
                        "module": "qr",
                        "reason": f"qr_skipped_on_{rel}",
                        "blocking": is_blk,
                    }
                )
        for pno in new_pnos:
            key = ("new", int(pno))
            if key not in seen:
                seen.add(key)
                uninspected.append(
                    {
                        "side": "new",
                        "page": int(pno),
                        "module": "qr",
                        "reason": f"qr_skipped_on_{rel}",
                        "blocking": is_blk,
                    }
                )

    if has_qr_error:
        return "failed", uninspected
    if uninspected:
        return (
            "skipped_by_mode" if (confident_count + reflow_verified_count) == 0 else "partially_verified"
        ), uninspected
    return "verified", []


def diff_qr_pages_with_audit(
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    audit: dict[str, Any] = {
        "verifiedReflowOldPages": set(),
        "verifiedReflowNewPages": set(),
        "comparedPairs": 0,
        "comparedReflowGroups": 0,
    }
    if not pairs:
        return [], audit
    old_map = {int(page["pageNumber"]): page for page in old_pages}
    new_map = {int(page["pageNumber"]): page for page in new_pages}
    qr_diffs: list[dict[str, Any]] = []
    for pair in pairs:
        rel = str(pair.get("relation") or "")
        if rel == "one_to_one" and pair.get("confident"):
            qr_diffs.extend(_diff_qr(old_map[int(pair["oldPage"])], new_map[int(pair["newPage"])]))
            audit["comparedPairs"] += 1
        elif rel in {"split_candidate", "merge_candidate", "nm_reflow_group"}:
            old_pnos = [int(p) for p in (pair.get("oldPages") or ([pair["oldPage"]] if pair.get("oldPage") is not None else []))]
            new_pnos = [int(p) for p in (pair.get("newPages") or ([pair["newPage"]] if pair.get("newPage") is not None else []))]
            old_group = [old_map[p] for p in old_pnos if p in old_map]
            new_group = [new_map[p] for p in new_pnos if p in new_map]
            if old_group and new_group:
                qr_diffs.extend(_diff_qr_group(old_group, new_group))
                audit["comparedReflowGroups"] += 1
                if not any(p.get("qrError") or p.get("qrScanSuspicious") for p in old_group + new_group):
                    audit["verifiedReflowOldPages"].update(old_pnos)
                    audit["verifiedReflowNewPages"].update(new_pnos)
    return qr_diffs, audit


def diff_qr_pages(
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    qr_diffs, _ = diff_qr_pages_with_audit(old_pages, new_pages, pairs)
    return qr_diffs


def _diff_qr_group(
    old_group: list[dict[str, Any]],
    new_group: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    left_entries = [
        (page, item)
        for page in old_group
        for item in (page.get("qrCodes") or [])
    ]
    right_entries = [
        (page, item)
        for page in new_group
        for item in (page.get("qrCodes") or [])
    ]
    if not left_entries and not right_entries:
        return []
    default_old = old_group[0]
    default_new = new_group[0]
    used_right: set[int] = set()
    diffs: list[dict[str, Any]] = []
    for lp, l_item in left_entries:
        l_text = str(l_item.get("text") or "")
        match = None
        for idx, (_rp, r_item) in enumerate(right_entries):
            if idx in used_right:
                continue
            if str(r_item.get("text") or "") == l_text:
                match = idx
                break
        if match is not None:
            used_right.add(match)
        else:
            diffs.append(
                _make(
                    "qr",
                    "high",
                    0.9,
                    True,
                    lp["pageNumber"],
                    default_new["pageNumber"],
                    l_text,
                    "",
                    l_item.get("bbox"),
                    None,
                    (float(lp["width"]), float(lp["height"])),
                    (float(default_new["width"]), float(default_new["height"])),
                    "zxing-cpp",
                    {"kind": "missing_qr", "reflowGroup": True},
                )
            )
    for idx, (rp, r_item) in enumerate(right_entries):
        if idx in used_right:
            continue
        diffs.append(
            _make(
                "qr",
                "high",
                0.9,
                True,
                default_old["pageNumber"],
                rp["pageNumber"],
                "",
                str(r_item.get("text") or ""),
                None,
                r_item.get("bbox"),
                (float(default_old["width"]), float(default_old["height"])),
                (float(rp["width"]), float(rp["height"])),
                "zxing-cpp",
                {"kind": "added_qr", "reflowGroup": True},
            )
        )
    return diffs


def _diff_qr(old_page: dict[str, Any], new_page: dict[str, Any]) -> list[dict[str, Any]]:
    left = list(old_page.get("qrCodes") or [])
    right = list(new_page.get("qrCodes") or [])
    left_texts = [item.get("text") or "" for item in left]
    right_texts = [item.get("text") or "" for item in right]
    diffs: list[dict[str, Any]] = []
    old_size = (float(old_page["width"]), float(old_page["height"]))
    new_size = (float(new_page["width"]), float(new_page["height"]))
    for index, text in enumerate(left_texts):
        if text in right_texts:
            right_texts.remove(text)
            continue
        bbox = left[index].get("bbox") if index < len(left) else None
        diffs.append(
            _make(
                "qr",
                "high",
                0.9,
                True,
                old_page["pageNumber"],
                new_page["pageNumber"],
                text,
                "",
                bbox,
                None,
                old_size,
                new_size,
                "zxing-cpp",
                {"kind": "missing_qr"},
            )
        )
    remaining = list(right_texts)
    for text in remaining:
        match = next((item for item in right if item.get("text") == text), None)
        diffs.append(
            _make(
                "qr",
                "high",
                0.9,
                True,
                old_page["pageNumber"],
                new_page["pageNumber"],
                "",
                text,
                None,
                (match or {}).get("bbox"),
                old_size,
                new_size,
                "zxing-cpp",
                {"kind": "added_qr"},
            )
        )
    return diffs

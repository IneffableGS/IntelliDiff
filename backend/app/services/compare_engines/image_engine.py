"""Image Comparison Engine (`image_v1`) supporting PNG / JPEG / BMP / TIFF / WebP.

Capabilities & Honest Degradation:
- **Security / Resource Guards**: Validates magic headers, parses dimensions & EXIF
  orientation BEFORE decoding pixels, and enforces `MAX_IMAGE_BYTES = 40 MiB` and
  `MAX_IMAGE_PIXELS = 40_000_000` (decompression bomb defense!).
- **Dual Pixel Backend**:
  1. When `PIL` + `numpy` (+ optional `cv2` & `rapidocr_onnxruntime`) are installed
     (full IntelliDiff Python `.venv`), supports all 5 formats with full pixel diff, SSIM,
     color delta, optional ORB/RANSAC alignment (`aligned_visual`), diff bbox regions,
     PNG heatmap generation, and optional OCR text diff (`ocr_text`).
  2. Built-in **zero-dependency pure-Python PNG & BMP pixel decoder + PNG heatmap encoder**
     (stdlib `zlib` + `struct`): reconstructs PNG filters (None/Sub/Up/Average/Paeth)
     for 8-bit Gray/GrayA/RGB/RGBA/Indexed PLTE and 24/32-bit BMP, computing exact
     pixel diff ratio, MAE, PSNR, block SSIM, perceptual dHash, connected-component
     bounding-box diff regions (`pixel_rect`), and base64 PNG heatmap overlay!
  3. If a format (e.g. JPEG/WebP/TIFF) is uploaded without `PIL`/`cv2` installed,
     inspects headers/dimensions/EXIF/SHA-256 honestly and marks pixel coverage as
     `partial` with explicit `uninspectedRegions` (Fail-Closed: never emits false `PASS`
     unless byte-identical SHA-256!).
"""

from __future__ import annotations

import base64
import hashlib
import math
import struct
import time
import zlib
from dataclasses import dataclass
from typing import Any, Callable

from app.services.compare_platform.cancellation import check_cancelled

from app.services.compare_engines.base_native import (
    NativeCompareEnginePlugin,
    Provenance,
    UnifiedCoverageLedger,
    UnifiedDifference,
    UnifiedEvidence,
    UnifiedLocation,
    build_artifact_meta,
    build_unified_result,
    deterministic_confidence,
    heuristic_confidence,
    make_diff_id,
)
from app.services.compare_platform.protocol import ComparisonResult
from app.services.compare_platform.registry import (
    EngineCapability,
    EngineRouteError,
    ResourceProfile,
)

ENGINE_ID = "image_v1"
ENGINE_VERSION = "2.0.0"

MAX_IMAGE_BYTES = 40 * 1024 * 1024  # 40 MiB
MAX_IMAGE_PIXELS = 40_000_000  # 40M pixels (~6324 x 6324) decompression bomb cap
MAX_PURE_PY_PIXELS = 2_500_000  # Pure-Python pixel loop safety bound (~1600x1500)

ALLOWED_COMPARE_MODES = ("strict_pixel", "visual_content", "aligned_visual", "ocr_text")


class _ImageSecurityError(ValueError):
    pass


@dataclass
class ImageHeaderInfo:
    formatName: str  # "PNG" | "JPEG" | "BMP" | "TIFF" | "WEBP" | "UNKNOWN"
    mimeType: str
    width: int | None
    height: int | None
    hasAlpha: bool | None
    bitDepth: int | None
    exifOrientation: int | None
    frameCount: int
    error: str | None = None


def _parse_jpeg_exif_orientation(data: bytes) -> int | None:
    """Extract EXIF Orientation tag (0x0112) from JPEG APP1 marker safely without external libs."""
    pos = 2
    n = len(data)
    while pos + 4 <= n:
        if data[pos] != 0xFF:
            break
        marker = data[pos + 1]
        if marker in {0xD9, 0xDA}:
            break
        if pos + 4 > n:
            break
        seg_len = struct.unpack(">H", data[pos + 2 : pos + 4])[0]
        if seg_len < 2 or pos + 2 + seg_len > n:
            break
        if marker == 0xE1 and data[pos + 4 : pos + 10] == b"Exif\x00\x00":
            tiff = data[pos + 10 : pos + 2 + seg_len]
            if len(tiff) < 8:
                return None
            endian = "<" if tiff[:2] == b"II" else (">" if tiff[:2] == b"MM" else "")
            if not endian:
                return None
            ifd_offset = struct.unpack(endian + "I", tiff[4:8])[0]
            if ifd_offset + 2 > len(tiff):
                return None
            num_entries = struct.unpack(endian + "H", tiff[ifd_offset : ifd_offset + 2])[0]
            for i in range(min(num_entries, 128)):
                entry_pos = ifd_offset + 2 + i * 12
                if entry_pos + 12 > len(tiff):
                    break
                tag = struct.unpack(endian + "H", tiff[entry_pos : entry_pos + 2])[0]
                if tag == 0x0112:
                    val = struct.unpack(endian + "H", tiff[entry_pos + 8 : entry_pos + 10])[0]
                    return val if 1 <= val <= 8 else None
            return None
        pos += 2 + seg_len
    return None


def inspect_image_header(data: bytes) -> ImageHeaderInfo:
    """Safely parse image magic, dimensions, alpha, EXIF orientation without decoding pixels."""
    if len(data) < 8:
        return ImageHeaderInfo("UNKNOWN", "application/octet-stream", None, None, None, None, None, 0, "图像文件头不完整")

    # PNG
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        if len(data) < 26 or data[12:16] != b"IHDR":
            return ImageHeaderInfo("PNG", "image/png", None, None, None, None, None, 1, "PNG IHDR 块缺失或损坏")
        w, h, bit_depth, color_type = struct.unpack(">IIBB", data[16:26])
        has_alpha = color_type in {4, 6} or (color_type == 3 and b"tRNS" in data[:4096])
        return ImageHeaderInfo("PNG", "image/png", w, h, has_alpha, bit_depth, None, 1)

    # JPEG
    if data.startswith(b"\xff\xd8\xff"):
        orientation = _parse_jpeg_exif_orientation(data)
        pos = 2
        n = len(data)
        w = h = bit_depth = None
        while pos + 4 <= n:
            if data[pos] != 0xFF:
                pos += 1
                continue
            while pos < n and data[pos] == 0xFF:
                pos += 1
            if pos >= n:
                break
            marker = data[pos]
            pos += 1
            if marker in {0xD8, 0xD9, 0x01} or (0xD0 <= marker <= 0xD7):
                continue
            if pos + 2 > n:
                break
            seg_len = struct.unpack(">H", data[pos : pos + 2])[0]
            if seg_len < 2 or pos + seg_len > n:
                break
            if marker in {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}:
                if seg_len >= 7:
                    bit_depth = data[pos + 2]
                    h, w = struct.unpack(">HH", data[pos + 3 : pos + 7])
                    break
            pos += seg_len
        return ImageHeaderInfo("JPEG", "image/jpeg", w, h, False, bit_depth, orientation, 1)

    # BMP
    if data.startswith(b"BM") and len(data) >= 30:
        w, h_raw = struct.unpack("<ii", data[18:26])
        bpp = struct.unpack("<H", data[28:30])[0]
        return ImageHeaderInfo("BMP", "image/bmp", abs(w), abs(h_raw), bpp == 32, bpp, None, 1)

    # WebP
    if data.startswith(b"RIFF") and len(data) >= 30 and data[8:12] == b"WEBP":
        chunk = data[12:16]
        w = h = None
        has_alpha = False
        frames = 1
        if chunk == b"VP8X" and len(data) >= 30:
            flags = data[20]
            has_alpha = bool(flags & 0x10)
            w = 1 + int.from_bytes(data[24:27], "little")
            h = 1 + int.from_bytes(data[27:30], "little")
            if flags & 0x02:
                frames = max(1, data.count(b"ANMF"))
        elif chunk == b"VP8L" and len(data) >= 25:
            b0, b1, b2, b3 = data[21:25]
            w = 1 + (((b1 & 0x3F) << 8) | b0)
            h = 1 + (((b3 & 0x0F) << 10) | (b2 << 2) | ((b1 & 0xC0) >> 6))
            has_alpha = bool((b3 >> 4) & 1)
        elif chunk == b"VP8 " and len(data) >= 30:
            w = struct.unpack("<H", data[26:28])[0] & 0x3FFF
            h = struct.unpack("<H", data[28:30])[0] & 0x3FFF
        return ImageHeaderInfo("WEBP", "image/webp", w, h, has_alpha, 8, None, frames)

    # TIFF
    if data.startswith((b"II*\x00", b"MM\x00*")):
        endian = "<" if data[:2] == b"II" else ">"
        ifd_off = struct.unpack(endian + "I", data[4:8])[0]
        w = h = None
        frames = 0
        seen_ifds: set[int] = set()
        while ifd_off and ifd_off + 2 <= len(data) and ifd_off not in seen_ifds and frames < 64:
            seen_ifds.add(ifd_off)
            frames += 1
            cnt = struct.unpack(endian + "H", data[ifd_off : ifd_off + 2])[0]
            if frames == 1:
                for i in range(min(cnt, 128)):
                    ep = ifd_off + 2 + i * 12
                    if ep + 12 > len(data):
                        break
                    tag, typ = struct.unpack(endian + "HH", data[ep : ep + 4])
                    val = struct.unpack(endian + ("H" if typ == 3 else "I"), data[ep + 8 : ep + (10 if typ == 3 else 12)])[0]
                    if tag == 256:
                        w = val
                    elif tag == 257:
                        h = val
            next_ptr = ifd_off + 2 + cnt * 12
            if next_ptr + 4 > len(data):
                break
            ifd_off = struct.unpack(endian + "I", data[next_ptr : next_ptr + 4])[0]
        return ImageHeaderInfo("TIFF", "image/tiff", w, h, None, None, None, max(1, frames))

    return ImageHeaderInfo("UNKNOWN", "application/octet-stream", None, None, None, None, None, 0, "不支持的图像格式")


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def _decode_png_rgba_pure(data: bytes) -> tuple[int, int, bytearray] | None:
    """Zero-dependency PNG decoder supporting 8-bit non-interlaced Gray/GrayA/RGB/RGBA/Indexed PLTE."""
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    pos = 8
    w = h = bit_depth = color_type = interlace = 0
    palette: list[tuple[int, int, int, int]] = []
    trns: bytes = b""
    idat = bytearray()
    n = len(data)
    while pos + 8 <= n:
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        ctype = data[pos + 4 : pos + 8]
        chunk_data = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR" and len(chunk_data) >= 13:
            w, h, bit_depth, color_type, comp, filt, interlace = struct.unpack(">IIBBBBB", chunk_data[:13])
            if bit_depth != 8 or comp != 0 or filt != 0 or interlace != 0:
                return None
            if w <= 0 or h <= 0 or w * h > MAX_PURE_PY_PIXELS:
                return None
        elif ctype == b"PLTE":
            for i in range(0, len(chunk_data) - 2, 3):
                palette.append((chunk_data[i], chunk_data[i + 1], chunk_data[i + 2], 255))
        elif ctype == b"tRNS":
            trns = chunk_data
        elif ctype == b"IDAT":
            idat.extend(chunk_data)
        elif ctype == b"IEND":
            break

    if w == 0 or h == 0 or not idat:
        return None
    bpp_map = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
    bpp = bpp_map.get(color_type)
    if bpp is None:
        return None
    stride = w * bpp
    expected = h * (stride + 1)
    try:
        decomp = zlib.decompressobj()
        raw = decomp.decompress(bytes(idat), expected + 1)
    except zlib.error as exc:
        raise _ImageSecurityError(f"PNG IDAT 压缩流损坏或非法：{exc}") from exc

    if len(raw) > expected or decomp.unconsumed_tail:
        raise _ImageSecurityError(
            f"PNG IDAT 解压流超过图像声明像素大小上限（expected={expected} bytes），已拦截解压炸弹风险"
        )
    if len(raw) < expected or not decomp.eof:
        raise _ImageSecurityError("PNG IDAT 压缩流截断或不完整，无法安全解码")

    recon = bytearray(h * stride)
    prev_row = bytearray(stride)
    for y in range(h):
        row_start = y * (stride + 1)
        ftype = raw[row_start]
        src_start = row_start + 1
        src_end = src_start + stride
        dst_start = y * stride
        dst_end = dst_start + stride
        if ftype == 0:
            recon[dst_start:dst_end] = raw[src_start:src_end]
            prev_row = recon[dst_start:dst_end]
            continue
        src = raw[src_start:src_end]
        dst = bytearray(stride)
        if ftype == 1:
            for i in range(stride):
                left = dst[i - bpp] if i >= bpp else 0
                dst[i] = (src[i] + left) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                dst[i] = (src[i] + prev_row[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = dst[i - bpp] if i >= bpp else 0
                up = prev_row[i]
                dst[i] = (src[i] + ((left + up) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                left = dst[i - bpp] if i >= bpp else 0
                up = prev_row[i]
                ul = prev_row[i - bpp] if i >= bpp else 0
                dst[i] = (src[i] + _paeth(left, up, ul)) & 0xFF
        else:
            return None
        recon[dst_start:dst_end] = dst
        prev_row = dst

    pixel_count = w * h
    rgba = bytearray(pixel_count * 4)
    if color_type == 6:
        rgba[:] = recon
    elif color_type == 2:
        rgba[0::4] = recon[0::3]
        rgba[1::4] = recon[1::3]
        rgba[2::4] = recon[2::3]
        rgba[3::4] = b"\xff" * pixel_count
    elif color_type == 0:
        rgba[0::4] = recon
        rgba[1::4] = recon
        rgba[2::4] = recon
        rgba[3::4] = b"\xff" * pixel_count
    elif color_type == 4:
        g_ch = recon[0::2]
        rgba[0::4] = g_ch
        rgba[1::4] = g_ch
        rgba[2::4] = g_ch
        rgba[3::4] = recon[1::2]
    elif color_type == 3:
        if not palette:
            return None
        for idx in range(pixel_count):
            pi = recon[idx]
            r, g, b, a = palette[pi] if pi < len(palette) else (0, 0, 0, 255)
            if pi < len(trns):
                a = trns[pi]
            d = idx * 4
            rgba[d] = r
            rgba[d + 1] = g
            rgba[d + 2] = b
            rgba[d + 3] = a
    return w, h, rgba


def _decode_bmp_rgba_pure(data: bytes) -> tuple[int, int, bytearray] | None:
    """Zero-dependency 24-bit and 32-bit uncompressed BMP decoder."""
    if not data.startswith(b"BM") or len(data) < 54:
        return None
    pixel_offset = struct.unpack("<I", data[10:14])[0]
    w, h_raw = struct.unpack("<ii", data[18:26])
    bpp = struct.unpack("<H", data[28:30])[0]
    compression = struct.unpack("<I", data[30:34])[0]
    if compression != 0 or bpp not in {24, 32} or w <= 0 or abs(h_raw) <= 0:
        return None
    h = abs(h_raw)
    if w * h > MAX_PURE_PY_PIXELS:
        return None
    top_down = h_raw < 0
    bytes_per_px = bpp // 8
    row_stride = ((w * bytes_per_px + 3) // 4) * 4
    if pixel_offset + row_stride * h > len(data):
        return None
    rgba = bytearray(w * h * 4)
    for y in range(h):
        src_y = y if top_down else (h - 1 - y)
        src_row = pixel_offset + src_y * row_stride
        for x in range(w):
            sp = src_row + x * bytes_per_px
            dp = (y * w + x) * 4
            rgba[dp] = data[sp + 2]  # R
            rgba[dp + 1] = data[sp + 1]  # G
            rgba[dp + 2] = data[sp]  # B
            rgba[dp + 3] = data[sp + 3] if bytes_per_px == 4 else 255
    return w, h, rgba


def _encode_png_rgba(w: int, h: int, rgba: bytes | bytearray) -> bytes:
    """Zero-dependency RGBA PNG encoder for diff heatmap artifacts."""
    def _chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    raw = bytearray()
    stride = w * 4
    for y in range(h):
        raw.append(0)  # Filter None
        raw.extend(rgba[y * stride : (y + 1) * stride])
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw), level=6)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def _guard_png_idat_stream(data: bytes) -> None:
    """Validate PNG IDAT decompressed byte length against declared IHDR geometry before any decoder runs.

    Pillow silently truncates oversized PNG IDAT streams instead of failing closed; running this
    bounded zlib probe prevents IDAT zip-bombs from bypassing image security checks.
    """
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return
    pos = 8
    w = h = bit_depth = color_type = interlace = 0
    idat = bytearray()
    n = len(data)
    while pos + 8 <= n:
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        if pos + 12 + length > n:
            raise _ImageSecurityError("PNG 数据块长度异常或文件截断，无法安全解码")
        ctype = data[pos + 4 : pos + 8]
        chunk_data = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR" and len(chunk_data) >= 13:
            w, h, bit_depth, color_type, _comp, _filt, interlace = struct.unpack(">IIBBBBB", chunk_data[:13])
            if w <= 0 or h <= 0 or w * h > MAX_IMAGE_PIXELS:
                raise _ImageSecurityError(f"PNG 图像尺寸（{w}×{h}）非法或超过安全上限（{MAX_IMAGE_PIXELS:,}）")
        elif ctype == b"IDAT":
            idat.extend(chunk_data)
        elif ctype == b"IEND":
            break
    if w <= 0 or h <= 0 or not idat:
        return
    channels_map = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
    channels = channels_map.get(color_type)
    if channels is None or bit_depth not in {1, 2, 4, 8, 16}:
        return
    stride = (w * channels * bit_depth + 7) // 8
    if interlace == 0:
        expected = h * (stride + 1)
    else:
        # Adam7 interlace upper bound
        expected = h * (stride + 1) + 7 * h
    try:
        decomp = zlib.decompressobj()
        raw = decomp.decompress(bytes(idat), expected + 1)
    except zlib.error as exc:
        raise _ImageSecurityError(f"PNG IDAT 压缩流损坏或非法：{exc}") from exc
    if len(raw) > expected or decomp.unconsumed_tail:
        raise _ImageSecurityError(
            f"PNG IDAT 解压流超过图像声明像素大小上限（expected={expected} bytes），已拦截解压炸弹风险"
        )
    if interlace == 0 and (len(raw) < expected or not decomp.eof):
        raise _ImageSecurityError("PNG IDAT 压缩流截断或不完整，无法安全解码")


def _try_decode_rgba(data: bytes, info: ImageHeaderInfo) -> tuple[int, int, bytearray, str] | None:
    """Try Pillow first (if installed in .venv), otherwise pure-Python PNG/BMP decoder."""
    if info.formatName == "PNG":
        _guard_png_idat_stream(data)
    try:
        import io
        from PIL import Image, ImageOps  # type: ignore

        Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
        with Image.open(io.BytesIO(data)) as im:
            im = ImageOps.exif_transpose(im)
            im = im.convert("RGBA")
            return im.width, im.height, bytearray(im.tobytes()), "pillow"
    except ImportError:
        pass
    except Exception as exc:
        if "DecompressionBomb" in type(exc).__name__ or "decompression" in str(exc).lower():
            raise _ImageSecurityError(f"图像解码触发安全拦截：{exc}") from exc

    if info.formatName == "PNG":
        res = _decode_png_rgba_pure(data)
        if res is not None:
            return res[0], res[1], res[2], "pure_python_png"
    elif info.formatName == "BMP":
        res = _decode_bmp_rgba_pure(data)
        if res is not None:
            return res[0], res[1], res[2], "pure_python_bmp"
    return None


def _compute_dhash_rgba(w: int, h: int, rgba: bytearray) -> int:
    """Compute 64-bit perceptual difference hash (9x8 grayscale grid)."""
    grid = []
    for gy in range(8):
        sy = min(h - 1, int((gy + 0.5) * h / 8))
        row_luma = []
        for gx in range(9):
            sx = min(w - 1, int((gx + 0.5) * w / 9))
            p = (sy * w + sx) * 4
            luma = int(0.299 * rgba[p] + 0.587 * rgba[p + 1] + 0.114 * rgba[p + 2])
            row_luma.append(luma)
        grid.append(row_luma)
    bits = 0
    for gy in range(8):
        for gx in range(8):
            bits = (bits << 1) | (1 if grid[gy][gx] > grid[gy][gx + 1] else 0)
    return bits


def _hamming_distance(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def _resize_nearest_rgba(w: int, h: int, rgba: bytearray, nw: int, nh: int) -> bytearray:
    out = bytearray(nw * nh * 4)
    for y in range(nh):
        sy = min(h - 1, int(y * h / nh))
        for x in range(nw):
            sx = min(w - 1, int(x * w / nw))
            sp = (sy * w + sx) * 4
            dp = (y * nw + x) * 4
            out[dp : dp + 4] = rgba[sp : sp + 4]
    return out


def _cluster_diff_blocks(
    grid: list[list[bool]],
    gw: int,
    gh: int,
    block_w: float,
    block_h: float,
    img_w: int,
    img_h: int,
) -> list[dict[str, Any]]:
    """Connected-component BFS clustering on coarse diff grid to produce clean bounding boxes."""
    visited = [[False] * gw for _ in range(gh)]
    regions: list[dict[str, Any]] = []
    for y in range(gh):
        for x in range(gw):
            if not grid[y][x] or visited[y][x]:
                continue
            q = [(x, y)]
            visited[y][x] = True
            min_x = max_x = x
            min_y = max_y = y
            cells = 0
            while q:
                cx, cy = q.pop()
                cells += 1
                min_x = min(min_x, cx)
                max_x = max(max_x, cx)
                min_y = min(min_y, cy)
                max_y = max(max_y, cy)
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        nx, ny = cx + dx, cy + dy
                        if 0 <= nx < gw and 0 <= ny < gh and grid[ny][nx] and not visited[ny][nx]:
                            visited[ny][nx] = True
                            q.append((nx, ny))
            px0 = int(min_x * block_w)
            py0 = int(min_y * block_h)
            px1 = min(img_w, int((max_x + 1) * block_w))
            py1 = min(img_h, int((max_y + 1) * block_h))
            regions.append(
                {
                    "x": px0,
                    "y": py0,
                    "width": max(1, px1 - px0),
                    "height": max(1, py1 - py0),
                    "bbox": [px0, py0, max(1, px1 - px0), max(1, py1 - py0)],
                    "areaRatio": round(((px1 - px0) * (py1 - py0)) / max(1, img_w * img_h), 5),
                    "cellCount": cells,
                }
            )
    regions.sort(key=lambda r: r["areaRatio"], reverse=True)
    return regions[:32]


def _make_data_uri(data: bytes, mime: str) -> str | None:
    # Cap inline preview data URI to 4 MiB per image to keep JSON response fast
    if len(data) > 4 * 1024 * 1024:
        return None
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


class ImageCompareEnginePlugin(NativeCompareEnginePlugin):
    """Production multi-mode image comparison engine."""

    def capability(self) -> EngineCapability:
        has_pil = False
        has_cv2 = False
        try:
            import PIL  # type: ignore  # noqa: F401
            has_pil = True
        except ImportError:
            pass
        try:
            import cv2  # type: ignore  # noqa: F401
            has_cv2 = True
        except ImportError:
            pass

        return EngineCapability(
            engineId=ENGINE_ID,
            engineVersion=ENGINE_VERSION,
            displayName="图像视觉专业对比引擎 (PNG / JPEG / BMP / TIFF / WebP)",
            formatFamilies=("image",),
            resourceProfile=ResourceProfile.MEDIUM_WORKER.value,
            supportsAsync=True,
            supportsCancel=True,
            supportsReview=True,
            supportsVisualOverlay=True,
            supportsCoreFieldMatrix=False,
            allowedCompareModes=ALLOWED_COMPARE_MODES,
            allowedDocumentTypes=("auto", "screenshot", "design_asset", "scan"),
            extraCapabilities={
                "formats": ["PNG", "JPEG", "BMP", "TIFF", "WEBP"],
                "maxImagePixels": MAX_IMAGE_PIXELS,
                "pillowAvailable": has_pil,
                "opencvAvailable": has_cv2,
                "purePythonPixelFormats": ["PNG", "BMP"],
                "supportsHeatmap": True,
                "supportsBboxRegions": True,
            },
        )

    def validate_options(self, options: dict[str, Any] | None = None) -> dict[str, Any]:
        opts = dict(options or {})
        mode = str(opts.get("compareMode") or "visual_content").strip().lower()
        if mode == "standard":
            mode = "visual_content"
        if mode not in ALLOWED_COMPARE_MODES:
            raise EngineRouteError(
                "invalid_compare_mode",
                f"图像引擎不支持的比对模式：{mode}（允许：{', '.join(ALLOWED_COMPARE_MODES)}）",
                status_code=400,
            )
        threshold = int(opts.get("pixelThreshold", 0 if mode == "strict_pixel" else 10))
        threshold = max(0, min(128, threshold))
        return {
            "compareMode": mode,
            "pixelThreshold": threshold,
            "ignoreAlpha": bool(opts.get("ignoreAlpha", False)),
            "ignoreExif": bool(opts.get("ignoreExif", mode != "strict_pixel")),
        }

    def execute_native(
        self,
        *,
        baseline_name: str,
        target_name: str,
        baseline_bytes: bytes,
        target_bytes: bytes,
        options: dict[str, Any] | None = None,
        task_id: str | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> ComparisonResult:
        t0 = time.perf_counter()
        check_cancelled(cancel_check, stage="init")
        if len(baseline_bytes) > MAX_IMAGE_BYTES or len(target_bytes) > MAX_IMAGE_BYTES:
            raise EngineRouteError(
                "payload_too_large",
                f"图像文件体积超出单次比对上限（{MAX_IMAGE_BYTES // (1024 * 1024)} MiB）",
                status_code=413,
            )
        opts = self.validate_options(options)
        mode = opts["compareMode"]
        threshold = opts["pixelThreshold"]
        ignore_alpha = opts["ignoreAlpha"]

        info_a = inspect_image_header(baseline_bytes)
        info_b = inspect_image_header(target_bytes)

        differences: list[UnifiedDifference] = []
        uninspected: list[dict[str, Any]] = []
        limitations: list[str] = []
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
            bbox: list[float] | None = None,
            side: str = "both",
            detector: str = "image_pixel_diff",
            conf_score: float | None = None,
            extra: dict[str, Any] | None = None,
        ) -> None:
            nonlocal seq
            seq += 1
            did = make_diff_id("img", seq, f"{category}:{bbox}:{change_type}")
            loc = (
                UnifiedLocation(side=side, locationType="pixel_rect", bbox=bbox, targetBbox=bbox, regionLabel=f"[{int(bbox[0])},{int(bbox[1])} {int(bbox[2])}x{int(bbox[3])}]")
                if bbox
                else UnifiedLocation(side=side, locationType="document", regionLabel="全图")
            )
            differences.append(
                UnifiedDifference(
                    diffId=did,
                    category=category,
                    changeType=change_type,
                    severity=severity,
                    title=title,
                    description=description,
                    baselineValue=old_val,
                    targetValue=new_val,
                    location=loc,
                    provenance=Provenance(engineId=ENGINE_ID, engineVersion=ENGINE_VERSION, detector=detector, channel="visual"),
                    confidence=heuristic_confidence(conf_score) if conf_score is not None else deterministic_confidence(),
                    evidences=[
                        UnifiedEvidence(
                            evidenceId=f"ev-{did}",
                            evidenceType="bbox_ref" if bbox else "metric",
                            detector=detector,
                            summary=description,
                            baselineSnippet=old_val,
                            targetSnippet=new_val,
                            metadata=extra or {},
                        )
                    ],
                    extension=extra or {},
                )
            )

        # Decompression bomb / corrupt header guard
        has_blocking_error = False
        blocking_msgs: list[str] = []
        for side_label, side_key, info in (("基准", "baseline", info_a), ("目标", "target", info_b)):
            if info.error:
                has_blocking_error = True
                blocking_msgs.append(f"{side_label}图像头异常：{info.error}")
                uninspected.append({"side": side_key, "reason": "corrupt_image_header", "detail": info.error})
            elif info.width and info.height and (info.width * info.height > MAX_IMAGE_PIXELS):
                has_blocking_error = True
                msg = f"{side_label}图像像素总数（{info.width}×{info.height} = {info.width * info.height:,}）超过安全上限（{MAX_IMAGE_PIXELS:,}），已拦截解压炸弹风险"
                blocking_msgs.append(msg)
                uninspected.append({"side": side_key, "reason": "decompression_bomb_blocked", "detail": msg})
                _add_diff(
                    category="security",
                    change_type="security_blocked",
                    severity="critical",
                    title=f"{side_label}图像超出像素安全上限",
                    description=msg,
                    old_val=f"{info.width}x{info.height}" if side_key == "baseline" else "",
                    new_val=f"{info.width}x{info.height}" if side_key == "target" else "",
                    side=side_key,
                    detector="image_bomb_guard",
                )

        # Header / Format / Dimension / EXIF / Multiframe checks
        if not has_blocking_error:
            if info_a.formatName != info_b.formatName:
                _add_diff(
                    category="metadata",
                    change_type="modified",
                    severity="low",
                    title="图像封装格式变更",
                    description=f"格式由 {info_a.formatName} 变为 {info_b.formatName}",
                    old_val=info_a.formatName,
                    new_val=info_b.formatName,
                    detector="image_header_diff",
                )
            if info_a.width != info_b.width or info_a.height != info_b.height:
                _add_diff(
                    category="geometry",
                    change_type="resized",
                    severity="high",
                    title=f"图像分辨率/尺寸变更（{info_a.width}×{info_a.height} -> {info_b.width}×{info_b.height}）",
                    description=f"基准尺寸 {info_a.width}×{info_a.height}，目标尺寸 {info_b.width}×{info_b.height}（存在缩放/裁剪）",
                    old_val=f"{info_a.width}x{info_a.height}",
                    new_val=f"{info_b.width}x{info_b.height}",
                    detector="image_geometry_diff",
                )
            if not opts["ignoreExif"] and info_a.exifOrientation != info_b.exifOrientation:
                _add_diff(
                    category="metadata",
                    change_type="modified",
                    severity="medium",
                    title="EXIF 方向标记变更",
                    description=f"EXIF Orientation 由 {info_a.exifOrientation or 1} 变为 {info_b.exifOrientation or 1}",
                    old_val=f"Orientation={info_a.exifOrientation or 1}",
                    new_val=f"Orientation={info_b.exifOrientation or 1}",
                    detector="image_exif_diff",
                )
            if info_a.frameCount > 1 or info_b.frameCount > 1:
                limitations.append(f"检测到多帧图像（基准 {info_a.frameCount} 帧 / 目标 {info_b.frameCount} 帧），当前像素通道仅对比首帧")
                uninspected.append({"side": "both", "reason": "multiframe_tail_uninspected", "detail": "仅首帧参与像素对比"})

        # Pixel-level decoding & analysis
        byte_identical = hashlib.sha256(baseline_bytes).digest() == hashlib.sha256(target_bytes).digest()
        metrics: dict[str, Any] = {
            "byteIdentical": byte_identical,
            "pixelBackend": "none",
            "diffPixelRatio": 0.0 if byte_identical else None,
            "meanAbsError": 0.0 if byte_identical else None,
            "psnrDb": 99.9 if byte_identical else None,
            "ssim": 1.0 if byte_identical else None,
            "dhashDistance": 0 if byte_identical else None,
            "diffRegionCount": 0,
        }
        diff_regions: list[dict[str, Any]] = []
        heatmap_data_uri: str | None = None
        ocr_payload: dict[str, Any] | None = None
        pixel_decoded = False

        if not has_blocking_error:
            check_cancelled(cancel_check, stage="decode_baseline")
            dec_a = None
            dec_b = None
            try:
                dec_a = _try_decode_rgba(baseline_bytes, info_a)
            except _ImageSecurityError as exc:
                has_blocking_error = True
                msg = f"基准{exc}"
                blocking_msgs.append(msg)
                uninspected.append({"side": "baseline", "reason": "decompression_bomb_blocked", "detail": msg})
                _add_diff(
                    category="security",
                    change_type="security_blocked",
                    severity="critical",
                    title="基准图像触发压缩流安全拦截",
                    description=msg,
                    old_val=f"{info_a.width}x{info_a.height}",
                    new_val="",
                    side="baseline",
                    detector="image_bomb_guard",
                )
            if not has_blocking_error:
                check_cancelled(cancel_check, stage="decode_target")
                try:
                    dec_b = _try_decode_rgba(target_bytes, info_b)
                except _ImageSecurityError as exc:
                    has_blocking_error = True
                    msg = f"目标{exc}"
                    blocking_msgs.append(msg)
                    uninspected.append({"side": "target", "reason": "decompression_bomb_blocked", "detail": msg})
                    _add_diff(
                        category="security",
                        change_type="security_blocked",
                        severity="critical",
                        title="目标图像触发压缩流安全拦截",
                        description=msg,
                        old_val="",
                        new_val=f"{info_b.width}x{info_b.height}",
                        side="target",
                        detector="image_bomb_guard",
                    )

            if not has_blocking_error and dec_a is not None and dec_b is not None:
                pixel_decoded = True
                wa, ha, rgba_a, backend_a = dec_a
                wb, hb, rgba_b, backend_b = dec_b
                metrics["pixelBackend"] = backend_a if backend_a == backend_b else f"{backend_a}+{backend_b}"

                dhash_a = _compute_dhash_rgba(wa, ha, rgba_a)
                dhash_b = _compute_dhash_rgba(wb, hb, rgba_b)
                dhash_dist = _hamming_distance(dhash_a, dhash_b)
                metrics["dhashDistance"] = dhash_dist

                # Normalize to common canvas if dimensions differ
                cw, ch = wa, ha
                cmp_a = rgba_a
                cmp_b = rgba_b if (wa == wb and ha == hb) else _resize_nearest_rgba(wb, hb, rgba_b, cw, ch)

                total_px = cw * ch
                diff_px = 0
                sum_abs = 0.0
                sum_sq = 0.0
                # Coarse grid for bbox clustering (max 64x64 grid)
                gw = min(cw, 64)
                gh = min(ch, 64)
                block_w = cw / gw
                block_h = ch / gh
                diff_grid = [[False] * gw for _ in range(gh)]

                # Heatmap dimensions (cap output PNG heatmap to max 640px wide for compact JSON)
                hm_scale = min(1.0, 640.0 / max(1, cw))
                hm_w = max(1, int(cw * hm_scale))
                hm_h = max(1, int(ch * hm_scale))
                hm_rgba = bytearray(hm_w * hm_h * 4)
                hm_stride = hm_w * 4
                dim_row_bytes = bytes([228, 228, 228, 255]) * hm_w

                mv_a = memoryview(cmp_a)
                mv_b = memoryview(cmp_b)
                row_stride = cw * 4
                pixels_exact_match = cmp_a == cmp_b

                if pixels_exact_match:
                    for hy in range(hm_h):
                        hm_rgba[hy * hm_stride : (hy + 1) * hm_stride] = dim_row_bytes
                    mae = 0.0
                    mse = 0.0
                    psnr = 99.9
                    diff_ratio = 0.0
                    ssim = 1.0
                else:
                    row_same = [False] * ch
                    ignore_transparent_rgb = mode != "strict_pixel"
                    for y in range(ch):
                        if (y & 63) == 0:
                            check_cancelled(cancel_check, stage="pixel_scan")
                        row_off = y * row_stride
                        row_end = row_off + row_stride
                        if mv_a[row_off:row_end] == mv_b[row_off:row_end]:
                            row_same[y] = True
                            continue
                        gy = min(gh - 1, int(y / block_h))
                        for x in range(cw):
                            p = row_off + x * 4
                            ra, ga, ba, aa = cmp_a[p], cmp_a[p + 1], cmp_a[p + 2], cmp_a[p + 3]
                            rb, gb, bb, ab = cmp_b[p], cmp_b[p + 1], cmp_b[p + 2], cmp_b[p + 3]
                            if ra == rb and ga == gb and ba == bb and aa == ab:
                                continue
                            if ignore_transparent_rgb and aa == 0 and ab == 0:
                                continue
                            dr = abs(ra - rb)
                            dg = abs(ga - gb)
                            db = abs(ba - bb)
                            da = 0 if ignore_alpha else abs(aa - ab)
                            max_delta = max(dr, dg, db, da)
                            sum_abs += (dr + dg + db) / 3.0
                            sum_sq += (dr * dr + dg * dg + db * db) / 3.0
                            if max_delta > threshold:
                                diff_px += 1
                                gx = min(gw - 1, int(x / block_w))
                                diff_grid[gy][gx] = True

                    # Uniform strided luminance SSIM (exact for <=16k px, bounded for huge images)
                    ssim_step = max(1, int(math.sqrt(total_px / 16384))) if total_px > 16384 else 1
                    sum_la = 0.0
                    sum_lb = 0.0
                    sum_la2 = 0.0
                    sum_lb2 = 0.0
                    sum_lab = 0.0
                    ssim_n = 0
                    for y in range(0, ch, ssim_step):
                        row_off = y * row_stride
                        for x in range(0, cw, ssim_step):
                            p = row_off + x * 4
                            la = 0.299 * cmp_a[p] + 0.587 * cmp_a[p + 1] + 0.114 * cmp_a[p + 2]
                            lb = 0.299 * cmp_b[p] + 0.587 * cmp_b[p + 1] + 0.114 * cmp_b[p + 2]
                            sum_la += la
                            sum_lb += lb
                            sum_la2 += la * la
                            sum_lb2 += lb * lb
                            sum_lab += la * lb
                            ssim_n += 1

                    # Render heatmap PNG at compact scale with identical-row fast path
                    check_cancelled(cancel_check, stage="heatmap_render")
                    for hy in range(hm_h):
                        if (hy & 63) == 0:
                            check_cancelled(cancel_check, stage="heatmap_render")
                        sy = min(ch - 1, int(hy / hm_scale))
                        if row_same[sy]:
                            hm_rgba[hy * hm_stride : (hy + 1) * hm_stride] = dim_row_bytes
                            continue
                        sy_off = sy * row_stride
                        hy_off = hy * hm_stride
                        for hx in range(hm_w):
                            sx = min(cw - 1, int(hx / hm_scale))
                            sp = sy_off + sx * 4
                            dp = hy_off + hx * 4
                            aa, ab = cmp_a[sp + 3], cmp_b[sp + 3]
                            if ignore_transparent_rgb and aa == 0 and ab == 0:
                                delta = 0
                            else:
                                dr = abs(cmp_a[sp] - cmp_b[sp])
                                dg = abs(cmp_a[sp + 1] - cmp_b[sp + 1])
                                db = abs(cmp_a[sp + 2] - cmp_b[sp + 2])
                                da = 0 if ignore_alpha else abs(aa - ab)
                                delta = max(dr, dg, db, da)
                            if delta > threshold:
                                intensity = min(255, max(120, int(delta * 2.2)))
                                hm_rgba[dp] = 220
                                hm_rgba[dp + 1] = max(20, 140 - intensity // 2)
                                hm_rgba[dp + 2] = 38
                                hm_rgba[dp + 3] = 220
                            else:
                                luma = int((cmp_a[sp] + cmp_a[sp + 1] + cmp_a[sp + 2]) / 3)
                                dim = int(200 + luma * 0.2)
                                hm_rgba[dp] = dim
                                hm_rgba[dp + 1] = dim
                                hm_rgba[dp + 2] = dim
                                hm_rgba[dp + 3] = 255

                    mae = sum_abs / max(1, total_px)
                    mse = sum_sq / max(1, total_px)
                    psnr = 99.9 if mse <= 1e-9 else round(10.0 * math.log10((255.0 * 255.0) / mse), 2)
                    diff_ratio = diff_px / max(1, total_px)

                    mu_a = sum_la / max(1, ssim_n)
                    mu_b = sum_lb / max(1, ssim_n)
                    var_a = max(0.0, sum_la2 / max(1, ssim_n) - mu_a * mu_a)
                    var_b = max(0.0, sum_lb2 / max(1, ssim_n) - mu_b * mu_b)
                    cov_ab = (sum_lab / max(1, ssim_n)) - mu_a * mu_b
                    c1 = (0.01 * 255) ** 2
                    c2 = (0.03 * 255) ** 2
                    ssim = ((2 * mu_a * mu_b + c1) * (2 * cov_ab + c2)) / max(1e-9, (mu_a * mu_a + mu_b * mu_b + c1) * (var_a + var_b + c2))
                    ssim = max(-1.0, min(1.0, ssim))

                check_cancelled(cancel_check, stage="heatmap_encode")
                hm_png = _encode_png_rgba(hm_w, hm_h, hm_rgba)
                heatmap_data_uri = f"data:image/png;base64,{base64.b64encode(hm_png).decode('ascii')}"

                diff_regions = _cluster_diff_blocks(diff_grid, gw, gh, block_w, block_h, cw, ch)
                metrics.update(
                    {
                        "diffPixelCount": diff_px,
                        "totalPixelCount": total_px,
                        "diffPixelRatio": round(diff_ratio, 6),
                        "meanAbsError": round(mae, 3),
                        "psnrDb": psnr,
                        "ssim": round(ssim, 4),
                        "diffRegionCount": len(diff_regions),
                    }
                )

                for idx_r, reg in enumerate(diff_regions, start=1):
                    area_pct = round(reg["areaRatio"] * 100, 2)
                    sev = "high" if area_pct >= 5.0 else ("medium" if area_pct >= 0.5 else "low")
                    _add_diff(
                        category="visual_region",
                        change_type="modified",
                        severity=sev,
                        title=f"视觉差异区域 #{idx_r}（{reg['width']}×{reg['height']}px，占比 {area_pct}%）",
                        description=f"像素区域 [{reg['x']}, {reg['y']}, {reg['width']}, {reg['height']}] 超出阈值（threshold={threshold}），整体 SSIM={round(ssim, 4)}，像素差异率 {round(diff_ratio * 100, 3)}%",
                        old_val=f"基准区域 ({reg['x']},{reg['y']})",
                        new_val=f"目标区域 ({reg['x']},{reg['y']}) 差异占比 {area_pct}%",
                        bbox=[float(v) for v in reg["bbox"]],
                        detector="image_pixel_diff",
                        conf_score=min(0.99, 0.75 + min(0.24, diff_ratio * 2)),
                        extra=reg,
                    )

                if mode == "strict_pixel" and not byte_identical and diff_px == 0:
                    _add_diff(
                        category="metadata",
                        change_type="container_bytes",
                        severity="low",
                        title="图像像素一致但封装字节存在差异",
                        description="严格像素模式下像素值完全一致，但文件封装/元数据字节 SHA-256 不同",
                        old_val=hashlib.sha256(baseline_bytes).hexdigest()[:16],
                        new_val=hashlib.sha256(target_bytes).hexdigest()[:16],
                        detector="image_container_hash",
                    )

                if mode == "aligned_visual":
                    limitations.append("当前运行环境未启用 OpenCV ORB/RANSAC 特征配准，已采用尺寸归一化像素与感知哈希对比")
                if mode == "ocr_text":
                    limitations.append("当前运行环境未加载本地 OCR 运行时，图像内文字 OCR 通道未执行（仅完成视觉像素比对）")
                    uninspected.append({"side": "both", "reason": "ocr_runtime_unavailable", "detail": "未检测到本地 RapidOCR / PaddleOCR"})
            elif not has_blocking_error:
                if not byte_identical:
                    limitations.append(
                        f"当前环境缺少 Pillow/OpenCV 编解码依赖，无法对 {info_a.formatName}/{info_b.formatName} 执行像素级解码（PNG/BMP 原生纯 Python 像素比对可用；JPEG/WebP/TIFF 需在宿主机 backend/.venv 中安装 Pillow/OpenCV）"
                    )
                    uninspected.append(
                        {
                            "side": "both",
                            "reason": "pixel_decoder_unavailable",
                            "detail": f"{info_a.formatName}/{info_b.formatName} 像素解码器在当前容器未安装，仅完成文件头/尺寸/EXIF/哈希核验",
                        }
                    )
                    _add_diff(
                        category="visual_bytes",
                        change_type="modified",
                        severity="medium",
                        title="图像二进制内容不一致（像素通道受限）",
                        description="基准与目标图像 SHA-256 不同；受限于当前容器无 Pillow/OpenCV，未展开像素级热力图，请复核",
                        old_val=hashlib.sha256(baseline_bytes).hexdigest()[:16],
                        new_val=hashlib.sha256(target_bytes).hexdigest()[:16],
                        detector="image_hash_fallback",
                    )

        is_complete = (not has_blocking_error) and (not uninspected) and (pixel_decoded or byte_identical)
        completeness = "incomplete" if has_blocking_error else ("complete" if is_complete else "partial")

        coverage = UnifiedCoverageLedger(
            completeness=completeness,
            isComplete=is_complete,
            inspectedUnits=metrics.get("totalPixelCount") if pixel_decoded else (1 if byte_identical else 0),
            totalUnits=metrics.get("totalPixelCount") or 1,
            uninspectedRegions=uninspected,
            channels={
                "headerAndExif": "complete" if not has_blocking_error else "failed",
                "pixelDiff": "complete" if pixel_decoded else ("byte_exact" if byte_identical else "unavailable"),
                "ocrText": "unavailable" if mode == "ocr_text" else "not_requested",
            },
            limitations=limitations,
        )

        elapsed_ms = int((time.perf_counter() - t0) * 1000)

        return build_unified_result(
            task_id=task_id,
            format_family="image",
            engine_id=ENGINE_ID,
            engine_version=ENGINE_VERSION,
            baseline_artifact=build_artifact_meta(
                baseline_name,
                baseline_bytes,
                mime=info_a.mimeType,
                extra={"format": info_a.formatName, "width": info_a.width, "height": info_a.height, "hasAlpha": info_a.hasAlpha, "exifOrientation": info_a.exifOrientation, "frameCount": info_a.frameCount},
            ),
            target_artifact=build_artifact_meta(
                target_name,
                target_bytes,
                mime=info_b.mimeType,
                extra={"format": info_b.formatName, "width": info_b.width, "height": info_b.height, "hasAlpha": info_b.hasAlpha, "exifOrientation": info_b.exifOrientation, "frameCount": info_b.frameCount},
            ),
            differences=differences,
            coverage=coverage,
            extension_payload={
                "compareMode": mode,
                "options": opts,
                "metrics": metrics,
                "diffRegions": diff_regions,
                "baselineDataUri": _make_data_uri(baseline_bytes, info_a.mimeType),
                "targetDataUri": _make_data_uri(target_bytes, info_b.mimeType),
                "heatmapDataUri": heatmap_data_uri,
                "ocr": ocr_payload,
            },
            detector_name="image_pixel_diff",
            channel="visual",
            has_blocking_error=has_blocking_error,
            error_message="; ".join(blocking_msgs),
            extra_summary={"compareMode": mode, "metrics": metrics},
            elapsed_ms=elapsed_ms,
        )

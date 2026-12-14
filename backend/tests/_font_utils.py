"""Cross-platform CJK font discovery helper for PDF comparison tests.

Supports Windows, Linux (offline intranet & CI containers), and macOS without
requiring hardcoded C:\\Windows\\Fonts paths.
"""

from __future__ import annotations

import os
from pathlib import Path

_CANDIDATE_FONT_PATHS: tuple[str, ...] = (
    # Windows CJK fonts
    r"C:\Windows\Fonts\simsun.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simkai.ttf",
    # Linux CJK fonts (Noto / WenQuanYi / Droid / Unifont)
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
    "/usr/share/fonts/opentype/unifont/unifont.otf",
    "/usr/share/fonts/truetype/unifont/unifont.ttf",
    # macOS CJK fonts
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/Library/Fonts/Songti.ttc",
)


def resolve_cjk_font_path(preferred: tuple[str, ...] = ()) -> str | None:
    """Return the first existing CJK font file path on the current host."""
    env_font = (os.getenv("TEST_CJK_FONT_PATH") or "").strip()
    if env_font and Path(env_font).is_file():
        return env_font

    for candidate in (*preferred, *_CANDIDATE_FONT_PATHS):
        if candidate and Path(candidate).is_file():
            return candidate

    # Last-resort scan of standard Linux font directories for any CJK/Unifont face
    for root in (Path("/usr/share/fonts"), Path("/usr/local/share/fonts")):
        if not root.is_dir():
            continue
        for pattern in ("*CJK*.ttc", "*CJK*.otf", "*CJK*.ttf", "*wqy*.tt*", "*unifont*.otf", "*unifont*.ttf"):
            for found in sorted(root.rglob(pattern)):
                if found.is_file():
                    return str(found)
    return None

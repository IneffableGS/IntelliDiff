#!/usr/bin/env python3
"""Primary CLI entry for building IntelliDiff (瑞智核芯 • 智核比对) Linux x86_64 offline packages.

Delegates to `scripts/build_civs_offline_packages.py` so both the new
`build_intellidiff_offline_packages.py` entry and the legacy
`build_civs_offline_packages.py` entry remain 100% compatible.
"""
from __future__ import annotations

import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from build_civs_offline_packages import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main())

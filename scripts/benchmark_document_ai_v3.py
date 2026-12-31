#!/usr/bin/env python3
"""CLI runner for IntelliDiff Document AI V3 Controlled A-G Comparative Benchmark (SIMULATED_MOCK)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BACKEND_DIR = _REPO_ROOT / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.services.document_ai.evaluation.perf_v3_benchmark import run_v3_ag_ablation_suite  # noqa: E402
from app.services.document_ai.protocol import DocumentAIProfile  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="IntelliDiff Document AI V3 A-G Comparative Benchmark")
    parser.add_argument("--profile", choices=("lightweight", "vl"), default="lightweight")
    parser.add_argument("--out", default="", help="Optional JSON report output path")
    args = parser.parse_args()

    prof = DocumentAIProfile.VL if args.profile == "vl" else DocumentAIProfile.LIGHTWEIGHT
    report = run_v3_ag_ablation_suite(profile=prof)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Executable CLI for IntelliDiff Phase 4A Document AI Controlled A/B/C/D/E Benchmark.

Usage (simulated pipeline verification — zero external network calls):
  python scripts/run_document_ai_benchmark.py --mode simulated --out /path/to/run_dir

Usage (real intranet model evaluation — requires approved intranet endpoint):
  python scripts/run_document_ai_benchmark.py --mode real --base-url http://APPROVED_IP:8080 \
    --allowed-hosts APPROVED_IP --profile lightweight --out /path/to/intranet_run_dir
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BACKEND_DIR = _REPO_ROOT / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.services.document_ai.evaluation import (  # noqa: E402
    ExperimentExecutionMode,
    run_controlled_ablation_suite,
    write_experiment_report,
)
from app.services.document_ai.protocol import DocumentAIProfile  # noqa: E402
from benchmarks.document_ai_benchmark.build_benchmark import (  # noqa: E402
    BENCHMARK_ROOT,
    build_benchmark_assets,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="IntelliDiff Phase 4A Document AI Benchmark CLI")
    parser.add_argument(
        "--mode",
        choices=("simulated", "recorded", "real"),
        default="simulated",
        help="Execution mode: simulated (mock), recorded (replay), or real (intranet model)",
    )
    parser.add_argument(
        "--profile-e",
        choices=("lightweight", "vl"),
        default="vl",
        help="Active remote profile assumed for Group E intelligent routing",
    )
    parser.add_argument(
        "--out",
        default="",
        help="Output directory for experiment_report.json and experiment_report.md",
    )
    parser.add_argument(
        "--refresh-metadata",
        action="store_true",
        help="Regenerate registry.json, ground_truth/*.json, and configs/experiments.json before running",
    )
    args = parser.parse_args()

    if args.mode == "real":
        print(
            "[BLOCKED] Real intranet model mode requires executing on an approved intranet host "
            "with verified contract fingerprint (`scripts/verify_document_ai_intranet.py`). "
            "Use --mode simulated for offline pipeline verification.",
            file=sys.stderr,
        )
        return 2

    exec_mode = (
        ExperimentExecutionMode.RECORDED_REPLAY
        if args.mode == "recorded"
        else ExperimentExecutionMode.SIMULATED_MOCK
    )
    prof_e = DocumentAIProfile.VL if args.profile_e == "vl" else DocumentAIProfile.LIGHTWEIGHT

    with tempfile.TemporaryDirectory(prefix="idiff_docai_bm_") as tmp_str:
        pdf_dir = Path(tmp_str) / "pdfs"
        build_benchmark_assets(
            metadata_root=BENCHMARK_ROOT,
            pdf_out_dir=pdf_dir,
            write_metadata=bool(args.refresh_metadata or not (BENCHMARK_ROOT / "registry.json").is_file()),
        )
        report = run_controlled_ablation_suite(
            benchmark_dir=BENCHMARK_ROOT,
            pdf_dir=pdf_dir,
            execution_mode=exec_mode,
            active_profile_for_e=prof_e,
        )

    if args.out:
        j_path, m_path = write_experiment_report(report, Path(args.out))
        print(f"Saved JSON report: {j_path}")
        print(f"Saved Markdown report: {m_path}")

    print(
        json.dumps(
            {
                "executionMode": report["executionMode"],
                "isRealModelEvidence": report["isRealModelEvidence"],
                "sampleCount": report["sampleCount"],
                "groups": report["groups"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

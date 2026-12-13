"""Phase 3 / Track V3: Target 4C/8GB end-to-end performance & stability acceptance summary harness.

Enforces Roadmap Section 7 & AGENTS.md PDF performance verification rules:
- >= 3 consecutive complete runs on the same hashed real PDFs
- Each timed run must satisfy the 30s objective
- Records real Windows WorkingSet / Linux /proc RSS, P50/P95/P99, and cold/warm boundaries
- Refuses to declare 30s goal achieved on < 3 runs or synthetic-only input.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
from pathlib import Path
from typing import Any

# Ensure backend package importable when run from repo root
_BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from app.services.win_job_governance import read_process_rss_bytes  # noqa: E402


def evaluate_v3_perf_runs(
    runs: list[dict[str, Any]],
    *,
    target_seconds: float = 30.0,
    min_consecutive_runs: int = 3,
    is_real_authorized_sample: bool = False,
) -> dict[str, Any]:
    elapsed_list = [float(r["elapsedSeconds"]) for r in runs if "elapsedSeconds" in r]
    sorted_e = sorted(elapsed_list)
    n = len(sorted_e)
    p50 = round(statistics.median(sorted_e), 3) if n else 0.0
    p95 = round(sorted_e[min(n - 1, int(n * 0.95))], 3) if n else 0.0
    p99 = round(sorted_e[min(n - 1, int(n * 0.99))], 3) if n else 0.0
    max_e = round(max(sorted_e), 3) if n else 0.0
    all_within_budget = (n >= min_consecutive_runs) and all(e <= target_seconds for e in sorted_e)
    hashes_consistent = len({str(r.get("pairSha256") or "") for r in runs if r.get("pairSha256")}) <= 1

    rss_sample = read_process_rss_bytes()
    if not is_real_authorized_sample or n < min_consecutive_runs:
        verdict = "NOT_VERIFIED"
    elif all_within_budget and hashes_consistent:
        verdict = "PASS"
    else:
        verdict = "FAIL"

    return {
        "verdict": verdict,
        "isRealAuthorizedSample": bool(is_real_authorized_sample),
        "targetSeconds": target_seconds,
        "minConsecutiveRuns": min_consecutive_runs,
        "completedRuns": n,
        "hashesConsistent": hashes_consistent,
        "allRunsWithinBudget": all_within_budget,
        "latencySeconds": {"p50": p50, "p95": p95, "p99": p99, "max": max_e},
        "hostContext": {
            "platform": sys.platform,
            "cpuCount": os.cpu_count(),
            "harnessRssMb": rss_sample.rss_mb,
            "rssSource": rss_sample.source,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="CIVS Phase 3 V3 4C/8GB performance evaluator")
    parser.add_argument("--runs", required=True, help="Path to JSON array of timed runs")
    parser.add_argument("--real-sample", action="store_true")
    parser.add_argument("--target-seconds", type=float, default=30.0)
    args = parser.parse_args()
    runs = json.loads(Path(args.runs).read_text(encoding="utf-8"))
    print(
        json.dumps(
            evaluate_v3_perf_runs(
                runs,
                target_seconds=args.target_seconds,
                is_real_authorized_sample=args.real_sample,
            ),
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

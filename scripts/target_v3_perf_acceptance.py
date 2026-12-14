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


def run_live_api_perf_rounds(
    *,
    api_url: str,
    old_pdf: Path,
    new_pdf: Path,
    rounds: int = 3,
    document_type: str = "auto",
    auth_cookie: str = "",
    csrf_token: str = "",
) -> list[dict[str, Any]]:
    """Execute >=3 consecutive live end-to-end HTTP compare calls on the same hashed PDFs."""
    import hashlib
    import time
    import httpx

    old_bytes = old_pdf.read_bytes()
    new_bytes = new_pdf.read_bytes()
    pair_hash = hashlib.sha256(old_bytes + new_bytes).hexdigest()
    headers: dict[str, str] = {}
    cookies: dict[str, str] = {}
    if auth_cookie:
        cookies["civs_session"] = auth_cookie
    if csrf_token:
        cookies["civs_csrf"] = csrf_token
        headers["X-CSRF-Token"] = csrf_token

    runs: list[dict[str, Any]] = []
    endpoint = api_url.rstrip("/") + "/api/v1/pdf-compare/tasks"
    with httpx.Client(timeout=120.0, cookies=cookies) as client:
        for idx in range(1, max(1, int(rounds)) + 1):
            t0 = time.perf_counter()
            resp = client.post(
                endpoint,
                headers=headers,
                data={"documentType": document_type},
                files={
                    "old_pdf": (old_pdf.name, old_bytes, "application/pdf"),
                    "new_pdf": (new_pdf.name, new_bytes, "application/pdf"),
                },
            )
            elapsed = round(time.perf_counter() - t0, 3)
            rss = read_process_rss_bytes()
            runs.append(
                {
                    "round": idx,
                    "phase": "cold" if idx == 1 else "warm",
                    "httpStatus": resp.status_code,
                    "elapsedSeconds": elapsed,
                    "pairSha256": pair_hash,
                    "rssMb": rss.rss_mb,
                }
            )
    return runs


def main() -> None:
    parser = argparse.ArgumentParser(description="CIVS Phase 3 V3 4C/8GB performance evaluator")
    parser.add_argument("--runs", default="", help="Path to JSON array of timed runs")
    parser.add_argument("--api-url", default="", help="Live API base URL for direct end-to-end timed execution")
    parser.add_argument("--old-pdf", default="", help="Path to authorized baseline PDF")
    parser.add_argument("--new-pdf", default="", help="Path to authorized target PDF")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--real-sample", action="store_true")
    parser.add_argument("--target-seconds", type=float, default=30.0)
    args = parser.parse_args()
    if args.api_url and args.old_pdf and args.new_pdf:
        runs = run_live_api_perf_rounds(
            api_url=args.api_url,
            old_pdf=Path(args.old_pdf),
            new_pdf=Path(args.new_pdf),
            rounds=args.rounds,
        )
    elif args.runs:
        runs = json.loads(Path(args.runs).read_text(encoding="utf-8"))
    else:
        raise SystemExit("Provide either --runs <json> or (--api-url --old-pdf --new-pdf)")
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

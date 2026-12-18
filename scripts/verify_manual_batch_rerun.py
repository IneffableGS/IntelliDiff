#!/usr/bin/env python3
"""Intranet acceptance script for 3x consecutive manual batch full-rerun verification.

Uses Python standard library only (zero external dependencies). Run directly on the
Linux deployment host (/idiff) after upgrading to verify real QingCloud + /home/ruiapp/rzapp
manual batch execution end-to-end.

Example:
  python3 scripts/verify_manual_batch_rerun.py \
    --base-url http://127.0.0.1:8011 \
    --username admin --password '<ADMIN_PASSWORD>' \
    --business-date 2026-12-17 --start-time 00:00 --end-time 20:00 \
    --runs 3
"""

from __future__ import annotations

import argparse
from http.cookiejar import CookieJar
import json
import sys
import time
import urllib.error
import urllib.request
from typing import Any


def _make_opener() -> tuple[urllib.request.OpenerDirector, CookieJar]:
    jar = CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    return opener, jar


def _cookie_value(jar: CookieJar, name: str) -> str:
    for cookie in jar:
        if cookie.name == name:
            return str(cookie.value or "")
    return ""


def _req_json(
    opener: urllib.request.OpenerDirector,
    jar: CookieJar,
    method: str,
    url: str,
    *,
    payload: dict[str, Any] | None = None,
    extra_headers: dict[str, str] | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    headers: dict[str, str] = {"Accept": "application/json"}
    csrf = _cookie_value(jar, "civs_csrf")
    if csrf and method.upper() not in {"GET", "HEAD", "OPTIONS"}:
        headers["X-CSRF-Token"] = csrf
    if extra_headers:
        headers.update(extra_headers)
    body: bytes | None = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method=method.upper())
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} {method} {url}: {err_body[:400]}") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify consecutive manual batch full reruns.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8011", help="API base URL")
    parser.add_argument("--username", default="", help="Admin login username (if auth enabled)")
    parser.add_argument("--password", default="", help="Admin login password (if auth enabled)")
    parser.add_argument("--business-date", required=True, help="YYYY-MM-DD")
    parser.add_argument("--start-time", default="00:00", help="HH:MM (default 00:00)")
    parser.add_argument("--end-time", required=True, help="HH:MM (00:01..24:00)")
    parser.add_argument("--runs", type=int, default=3, help="Number of consecutive manual runs (default 3)")
    parser.add_argument("--poll-interval", type=float, default=5.0, help="Poll interval seconds")
    parser.add_argument("--timeout", type=float, default=3600.0, help="Per-run timeout seconds")
    args = parser.parse_args()

    base = args.base_url.rstrip("/")
    opener, jar = _make_opener()

    if args.username:
        print(f"[auth] Logging in as {args.username} ...")
        _req_json(
            opener,
            jar,
            "POST",
            f"{base}/api/v1/auth/login",
            payload={"username": args.username, "password": args.password},
        )

    health = _req_json(opener, jar, "GET", f"{base}/api/v1/batch/health").get("data") or {}
    print(
        f"[health] pipelineMode={health.get('pipelineMode')} batchReady={health.get('batchReady')} "
        f"vendorPdfDir={health.get('vendorPdfDir')} vendorPdfDirReady={health.get('vendorPdfDirReady')}"
    )

    job_ids: list[str] = []
    total_completed = 0
    total_reused = 0
    mysql_1038_hits = 0

    for idx in range(1, args.runs + 1):
        idem_key = f"verify-manual-rerun-{int(time.time())}-{idx}"
        print(
            f"\n[run {idx}/{args.runs}] Triggering manual batch "
            f"{args.business_date} [{args.start_time}, {args.end_time}) ..."
        )
        created = _req_json(
            opener,
            jar,
            "POST",
            f"{base}/api/v1/batch/jobs",
            payload={
                "async": True,
                "force": True,
                "businessDate": args.business_date,
                "startTime": args.start_time,
                "endTime": args.end_time,
            },
            extra_headers={"Idempotency-Key": idem_key},
        )
        job = (created.get("data") or {}).get("job") or {}
        job_id = str(job.get("id") or "")
        if not job_id:
            print(f"[FAIL] No job ID returned: {created}", file=sys.stderr)
            return 1
        job_ids.append(job_id)
        print(f"[run {idx}] Created job={job_id}")

        deadline = time.monotonic() + args.timeout
        while True:
            detail_resp = _req_json(opener, jar, "GET", f"{base}/api/v1/batch/jobs/{job_id}")
            job = (detail_resp.get("data") or {}).get("job") or {}
            status = str(job.get("status") or "")
            exec_sum = job.get("executionSummary") or {}
            stage = exec_sum.get("stageLabel") or exec_sum.get("currentStage") or status
            print(
                f"  poll job={job_id} status={status} stage={stage} progress={job.get('progress')}% "
                f"queried={exec_sum.get('qingcloudQueriedCount')} matched={exec_sum.get('pdfMatchedCount')} "
                f"completed={exec_sum.get('compareCompletedCount')} failed={exec_sum.get('compareFailedCount')}"
            )
            if status not in {"PENDING", "RUNNING", "CANCELLING"}:
                break
            if time.monotonic() > deadline:
                print(f"[FAIL] Job {job_id} timed out after {args.timeout}s", file=sys.stderr)
                return 1
            time.sleep(args.poll_interval)

        items = job.get("items") or []
        exec_sum = job.get("executionSummary") or {}
        cfg = job.get("configJson") or {}
        reused = sum(1 for it in items if it.get("qingcloudReused"))
        err_blob = str(job.get("errorSummary") or "") + " ".join(str(it.get("errorMessage") or "") for it in items)
        if "1038" in err_blob or "Out of sort memory" in err_blob:
            mysql_1038_hits += 1
        total_reused += reused
        total_completed += int(exec_sum.get("compareCompletedCount") or 0)
        print(
            f"[run {idx}] DONE job={job_id} status={job.get('status')} mode={exec_sum.get('executionMode')} "
            f"unchangedSkipped={cfg.get('unchangedSkippedCount')} qingcloudReused={reused}"
        )

    print("\n================ ACCEPTANCE SUMMARY ================")
    print(f"Unique Job IDs ({len(set(job_ids))}/{args.runs}): {job_ids}")
    print(f"Cumulative Real Completed Comparisons: {total_completed}")
    print(f"Cumulative QingCloud Cache Reuse Count (expect 0): {total_reused}")
    print(f"MySQL 1038 Out-of-sort-memory Errors (expect 0): {mysql_1038_hits}")

    ok = len(set(job_ids)) == args.runs and total_reused == 0 and mysql_1038_hits == 0
    print(f"RESULT: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())

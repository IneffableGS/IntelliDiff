"""Phase 1 / Track R1: Isolated MySQL 8.0+ InnoDB synthetic benchmark & dual-replica contention harness.

Safety guard: Refuses to run unless target database name contains 'bench', 'test', or 'isolated'.
Never run against production or shared databases.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import statistics
import sys
import time
from datetime import datetime, timezone
from urllib.parse import urlparse

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.models.pdf_compare import PdfCompareTaskRow
from app.models.records import VerificationRecordRow
from app.services.schema_migrate import ensure_schema
from app.services.task_lease import claim_task_lease, guarded_finalize_task


def _assert_isolated_db(db_url: str) -> None:
    parsed = urlparse(db_url)
    db_name = (parsed.path or "").lstrip("/").lower()
    if not any(tok in db_name for tok in ("bench", "test", "isolated", "civs_r1")):
        raise SystemExit(
            f"[REFUSED] Target DB '{db_name}' does not look like an isolated test/bench database."
        )


def run_benchmark(db_url: str, *, record_count: int, concurrency: int) -> dict:
    _assert_isolated_db(db_url)
    engine = create_engine(db_url, pool_pre_ping=True, pool_size=max(4, concurrency), max_overflow=concurrency)
    ensure_schema(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    # Seed synthetic verification records in batches
    with factory() as sess:
        existing = sess.scalar(select(func.count()).select_from(VerificationRecordRow)) or 0
        to_add = max(0, record_count - int(existing))
        batch: list[VerificationRecordRow] = []
        for i in range(to_add):
            idx = int(existing) + i + 1
            batch.append(
                VerificationRecordRow(
                    id=f"VR-BENCH-{idx:08d}",
                    policy_no=f"POL-BENCH-{idx % 2000:05d}",
                    document_type="policy_contract",
                    document_key=f"POL-BENCH-{idx % 2000:05d}",
                    round_no=(idx // 2000) + 1,
                    verdict="PASS",
                    reviewer="bench",
                    source="BENCH",
                    created_at=now,
                    updated_at=now,
                )
            )
            if len(batch) >= 1000:
                sess.bulk_save_objects(batch)
                sess.commit()
                batch.clear()
        if batch:
            sess.bulk_save_objects(batch)
            sess.commit()

    # Seed queued compare tasks for dual-replica lease contention
    task_ids = [f"T-BENCH-{i:04d}" for i in range(concurrency * 2)]
    with factory() as sess:
        for tid in task_ids:
            if sess.get(PdfCompareTaskRow, tid) is None:
                sess.add(
                    PdfCompareTaskRow(
                        id=tid,
                        created_at=now,
                        updated_at=now,
                        status="QUEUED",
                        verdict="无法判定",
                    )
                )
        sess.commit()

    latencies_ms: list[float] = []
    wins = 0

    def _worker(worker_idx: int) -> int:
        local_wins = 0
        wid = f"bench-replica-{worker_idx}"
        with factory() as sess:
            for tid in task_ids:
                t0 = time.perf_counter()
                grant = claim_task_lease(sess, PdfCompareTaskRow, tid, worker_instance_id=wid, lease_ttl_seconds=30)
                sess.commit()
                if grant.acquired:
                    local_wins += 1
                    guarded_finalize_task(
                        sess,
                        PdfCompareTaskRow,
                        tid,
                        worker_instance_id=wid,
                        fencing_token=grant.fencing_token,
                        final_status="SUCCEEDED",
                    )
                    sess.commit()
                latencies_ms.append((time.perf_counter() - t0) * 1000.0)
        return local_wins

    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
        wins = sum(pool.map(_worker, range(concurrency)))

    latencies_ms.sort()
    p95 = latencies_ms[int(len(latencies_ms) * 0.95)] if latencies_ms else 0.0
    p99 = latencies_ms[int(len(latencies_ms) * 0.99)] if latencies_ms else 0.0
    engine.dispose()
    return {
        "recordCount": record_count,
        "concurrency": concurrency,
        "tasks": len(task_ids),
        "totalWins": wins,
        "exactOnceClaims": wins == len(task_ids),
        "p50Ms": round(statistics.median(latencies_ms), 2) if latencies_ms else 0.0,
        "p95Ms": round(p95, 2),
        "p99Ms": round(p99, 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="CIVS R1 isolated MySQL 8.0+ benchmark")
    parser.add_argument("--db-url", required=True, help="Isolated MySQL 8.0+ URL (db name must contain bench/test/isolated)")
    parser.add_argument("--records", type=int, default=10000)
    parser.add_argument("--concurrency", type=int, default=20)
    args = parser.parse_args()
    result = run_benchmark(args.db_url, record_count=args.records, concurrency=args.concurrency)
    print(result)
    sys.exit(0 if result["exactOnceClaims"] else 1)


if __name__ == "__main__":
    main()

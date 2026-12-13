"""Phase 1 / Track R1 tests: ADR-05 7-class lease/fencing contention, cross-replica cancel,
attempt-isolated artifacts, bounded queue 429 backpressure, pool budget & O(1) archive round_no.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, update
from sqlalchemy.orm import sessionmaker

from app.models.batch import BatchJobRow
from app.models.pdf_compare import PdfCompareTaskRow
from app.services.queue_backpressure import BoundedTaskQueueGuard, compute_replica_pool_budget
from app.services.records import ApiError, create_record
from app.services.schema_migrate import ensure_schema
from app.services.task_lease import (
    acknowledge_worker_cancel,
    acquire_scheduler_lock,
    claim_task_lease,
    commit_staged_artifact,
    guarded_finalize_task,
    reclaim_expired_lease,
    recover_only_expired_tasks,
    renew_task_lease,
    request_cross_replica_cancel,
    stage_attempt_artifact_path,
)


def _make_factory(tmp_path: Path):
    db = tmp_path / "r1_lease.db"
    engine = create_engine(
        f"sqlite+pysqlite:///{db.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    ensure_schema(engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False), engine


def _seed_compare_task(factory, task_id: str = "T-R1-001") -> None:
    now = datetime.now(timezone.utc)
    with factory() as sess:
        sess.add(
            PdfCompareTaskRow(
                id=task_id,
                created_at=now,
                updated_at=now,
                status="QUEUED",
                verdict="无法判定",
            )
        )
        sess.commit()


def test_r1_dual_replica_claim_and_stale_worker_fencing_rejection(tmp_path: Path):
    """ADR-05 Classes 1 & 2: Only one replica wins claim; expired lease takeover bumps fencing_token and blocks stale write/renew."""
    factory, engine = _make_factory(tmp_path)
    try:
        _seed_compare_task(factory, "T-R1-100")

        # 1. Dual-replica claim race -> strictly one winner
        with factory() as s1, factory() as s2:
            g1 = claim_task_lease(s1, PdfCompareTaskRow, "T-R1-100", worker_instance_id="replica-A", lease_ttl_seconds=30)
            s1.commit()
            g2 = claim_task_lease(s2, PdfCompareTaskRow, "T-R1-100", worker_instance_id="replica-B", lease_ttl_seconds=30)
            s2.commit()
        assert g1.acquired is True and g1.fencing_token == 1
        assert g2.acquired is False

        # Active lease renew succeeds for owner A, fails for B
        with factory() as s:
            assert renew_task_lease(s, PdfCompareTaskRow, "T-R1-100", worker_instance_id="replica-A", fencing_token=1) is True
            assert renew_task_lease(s, PdfCompareTaskRow, "T-R1-100", worker_instance_id="replica-B", fencing_token=1) is False
            s.commit()

        # 2. Simulate lease expiry (worker A paused/GC-stalled/network partition)
        past = datetime.now(timezone.utc) - timedelta(seconds=10)
        with factory() as s:
            s.execute(update(PdfCompareTaskRow).where(PdfCompareTaskRow.id == "T-R1-100").values(lease_expires_at=past))
            s.commit()

        # Stale worker A cannot renew an expired lease
        with factory() as s:
            assert renew_task_lease(s, PdfCompareTaskRow, "T-R1-100", worker_instance_id="replica-A", fencing_token=1) is False
            s.commit()

        # Replica B reclaims expired lease -> fencing_token monotonically increments to 2
        with factory() as s:
            g_reclaim = reclaim_expired_lease(s, PdfCompareTaskRow, "T-R1-100", new_worker_instance_id="replica-B", lease_ttl_seconds=30)
            s.commit()
        assert g_reclaim.acquired is True and g_reclaim.fencing_token == 2

        # 3. Stale worker A tries to commit artifact and finalize with fencing_token=1 -> REJECTED by 5-tuple guard
        with factory() as s:
            assert commit_staged_artifact(
                s, PdfCompareTaskRow, "T-R1-100",
                worker_instance_id="replica-A", fencing_token=1, artifact_ref="T-R1-100/attempt_1/out.json",
            ) is False
            assert guarded_finalize_task(
                s, PdfCompareTaskRow, "T-R1-100",
                worker_instance_id="replica-A", fencing_token=1, final_status="SUCCEEDED",
                extra_values={"verdict": "一致"},
            ) is False
            s.commit()

        # Replica B stages attempt_2 artifact, commits canonical ref & finalizes cleanly
        p1 = stage_attempt_artifact_path(tmp_path / "artifacts", "T-R1-100", 1, "report.json")
        p2 = stage_attempt_artifact_path(tmp_path / "artifacts", "T-R1-100", 2, "report.json")
        assert p1 != p2 and "attempt_1" in str(p1) and "attempt_2" in str(p2)

        with factory() as s:
            assert commit_staged_artifact(
                s, PdfCompareTaskRow, "T-R1-100",
                worker_instance_id="replica-B", fencing_token=2, artifact_ref="T-R1-100/attempt_2/report.json",
            ) is True
            assert guarded_finalize_task(
                s, PdfCompareTaskRow, "T-R1-100",
                worker_instance_id="replica-B", fencing_token=2, final_status="SUCCEEDED",
                extra_values={"verdict": "一致"},
            ) is True
            s.commit()

        with factory() as s:
            row = s.get(PdfCompareTaskRow, "T-R1-100")
            assert row.status == "SUCCEEDED"
            assert row.fencing_token == 2
            assert row.active_artifact_ref == "T-R1-100/attempt_2/report.json"
    finally:
        engine.dispose()


def test_r1_cross_replica_cancel_race_and_healthy_sibling_recovery(tmp_path: Path):
    """ADR-05 Classes 3, 4 & 5: Cancel vs finalize race blocks completion; startup recovery never kills healthy siblings."""
    factory, engine = _make_factory(tmp_path)
    try:
        _seed_compare_task(factory, "T-R1-CANCEL")
        _seed_compare_task(factory, "T-R1-HEALTHY")
        _seed_compare_task(factory, "T-R1-EXPIRED")

        with factory() as s:
            g_c = claim_task_lease(s, PdfCompareTaskRow, "T-R1-CANCEL", worker_instance_id="rep-1", lease_ttl_seconds=60)
            claim_task_lease(s, PdfCompareTaskRow, "T-R1-HEALTHY", worker_instance_id="rep-2", lease_ttl_seconds=60)
            claim_task_lease(s, PdfCompareTaskRow, "T-R1-EXPIRED", worker_instance_id="rep-dead", lease_ttl_seconds=60)
            past = datetime.now(timezone.utc) - timedelta(seconds=5)
            s.execute(update(PdfCompareTaskRow).where(PdfCompareTaskRow.id == "T-R1-EXPIRED").values(lease_expires_at=past))
            s.commit()

        # Cross-replica cancel marks cancel_requested_at -> worker finalize must be blocked, cooperative cancel succeeds
        with factory() as s:
            res = request_cross_replica_cancel(s, PdfCompareTaskRow, "T-R1-CANCEL")
            assert res["outcome"] == "cancel_requested"
            assert guarded_finalize_task(
                s, PdfCompareTaskRow, "T-R1-CANCEL",
                worker_instance_id="rep-1", fencing_token=g_c.fencing_token, final_status="SUCCEEDED",
            ) is False
            assert acknowledge_worker_cancel(
                s, PdfCompareTaskRow, "T-R1-CANCEL",
                worker_instance_id="rep-1", fencing_token=g_c.fencing_token,
            ) is True
            s.commit()

        # Startup/background recovery ONLY interrupts T-R1-EXPIRED; T-R1-HEALTHY stays RUNNING untouched!
        with factory() as s:
            recovered = recover_only_expired_tasks(s, PdfCompareTaskRow)
            s.commit()
            assert recovered == 1
            assert s.get(PdfCompareTaskRow, "T-R1-EXPIRED").status == "INTERRUPTED"
            assert s.get(PdfCompareTaskRow, "T-R1-HEALTHY").status == "RUNNING"
            assert s.get(PdfCompareTaskRow, "T-R1-CANCEL").status == "CANCELLED"
    finally:
        engine.dispose()


def test_r1_scheduler_distributed_lock_backpressure_pool_budget_and_round_no(tmp_path: Path):
    """ADR-05 Classes 6 & 7: Scheduler lock deduplicates replicas; bounded queue emits 429; pool budget fits max_connections; archive round_no increments O(1)."""
    factory, engine = _make_factory(tmp_path)
    try:
        # 1. Distributed scheduler lock prevents duplicate cron firing across replicas
        with factory() as s:
            ok_a, tok_a = acquire_scheduler_lock(s, "batch_cron_daily", owner_instance_id="api-1", ttl_seconds=60)
            ok_b, tok_b = acquire_scheduler_lock(s, "batch_cron_daily", owner_instance_id="api-2", ttl_seconds=60)
            s.commit()
        assert ok_a is True and tok_a == 1
        assert ok_b is False and tok_b == 0

        # 2. Bounded task queue guard -> HTTP 429 when full
        guard = BoundedTaskQueueGuard(max_in_flight=2)
        with guard.admit_or_429(), guard.admit_or_429():
            assert guard.in_flight == 2
            with pytest.raises(ApiError) as exc_429:
                with guard.admit_or_429():
                    pass
            assert exc_429.value.status_code == 429
            assert exc_429.value.code == "queue_backpressure"
        assert guard.in_flight == 0

        # 3. Multi-replica pool budget stays strictly within MySQL max_connections - reserved
        budget = compute_replica_pool_budget(max_connections=100, replica_count=4, reserved_admin_conns=20)
        assert budget.total_allocated <= 80
        assert budget.pool_size >= 1 and budget.max_overflow >= 1

        # 4. BatchJobRow also supports lease claim & guarded finalize
        now = datetime.now(timezone.utc)
        with factory() as s:
            s.add(
                BatchJobRow(
                    id="BJ-R1-001",
                    created_at=now,
                    updated_at=now,
                    trigger="MANUAL",
                    status="PENDING",
                )
            )
            s.commit()
            bg = claim_task_lease(s, BatchJobRow, "BJ-R1-001", worker_instance_id="batch-1", lease_ttl_seconds=60)
            assert bg.acquired is True and bg.fencing_token == 1
            assert guarded_finalize_task(
                s, BatchJobRow, "BJ-R1-001", worker_instance_id="batch-1", fencing_token=1, final_status="COMPLETED"
            ) is True
            s.commit()

        # 5. O(1) archive create_record increments round_no without full-table ID scan
        from app.services.records import normalize_create

        norm_payload = normalize_create(
            {
                "policyNo": "POL-R1-001",
                "documentType": "policy_contract",
                "documentKey": "POL-R1-001",
                "verdict": "PASS",
                "mode": "THREE_WAY_REAL",
                "reviewer": "admin",
                "source": "MANUAL",
                "oldFileName": "old.pdf",
                "newFileName": "new.pdf",
            }
        )
        with factory() as s:
            r1 = create_record(s, dict(norm_payload))
            r2 = create_record(s, dict(norm_payload))
            s.commit()
        assert r1["roundNo"] == 1
        assert r2["roundNo"] == 2
        assert r2["previousRecordId"] == r1["id"]
    finally:
        engine.dispose()

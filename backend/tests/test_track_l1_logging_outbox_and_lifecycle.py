"""Phase 1 / Track L1 tests: X-Request-ID, redacted rotating JSON logs, transactional Outbox
(idempotency, exponential backoff, dead-letter replay, delivery_uncertain_risk), AI observability
persistence, and Legal Hold + Four-Gate file cleanup governance.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, update
from sqlalchemy.orm import sessionmaker

from app.models.reliability import NotificationOutboxRow
from app.services.ai_observability_store import query_ai_invocation_logs, record_ai_invocation_log
from app.services.lifecycle_governance import (
    CleanupCandidate,
    execute_four_gate_cleanup,
    is_under_legal_hold,
    release_legal_hold,
    set_legal_hold,
)
from app.services.notification_outbox import (
    claim_outbox_batch,
    deliver_outbox_item,
    enqueue_notification,
    recover_interrupted_outbox_deliveries,
    replay_dead_letter,
)
from app.services.request_logging import (
    RequestIdMiddleware,
    configure_rotating_json_logger,
    get_current_request_id,
    redact_sensitive_text,
)
from app.services.schema_migrate import ensure_schema


def _make_factory(tmp_path: Path):
    db = tmp_path / "l1_test.db"
    engine = create_engine(
        f"sqlite+pysqlite:///{db.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    ensure_schema(engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False), engine


def test_l1_request_id_propagation_redaction_and_rotating_json_logs(tmp_path: Path):
    app = FastAPI()
    app.add_middleware(RequestIdMiddleware)

    @app.get("/ping")
    def _ping():
        return {"reqId": get_current_request_id()}

    with TestClient(app) as client:
        # 1. Propagate caller X-Request-ID
        r1 = client.get("/ping", headers={"X-Request-ID": "req-abc-12345"})
        assert r1.status_code == 200
        assert r1.headers["x-request-id"] == "req-abc-12345"
        assert r1.json()["reqId"] == "req-abc-12345"

        # 2. Auto-generate X-Request-ID when absent
        r2 = client.get("/ping")
        assert r2.status_code == 200
        assert len(r2.headers["x-request-id"]) >= 16
        assert r2.headers["x-request-id"] == r2.json()["reqId"]

    # 3. Redaction & rotating JSON file handler
    redacted = redact_sensitive_text(
        "SMTP password=MySecret999 mysql+pymysql://u:Pass!@10.0.0.1/db ID=110101199001011234"
    )
    assert "MySecret999" not in redacted
    assert "Pass!" not in redacted
    assert "19900101" not in redacted

    log_path = tmp_path / "logs" / "civs.jsonl"
    log = configure_rotating_json_logger("civs.l1.test", log_path, max_bytes=1024, backup_count=2)
    try:
        for i in range(15):
            log.info("event=%d token=SecretTok%d", i, i)
    finally:
        for h in list(log.handlers):
            h.close()
            log.removeHandler(h)
    lines = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert lines
    assert all("SecretTok" not in entry["message"] for entry in lines)


def test_l1_transactional_outbox_dedup_backoff_dead_letter_uncertain_risk_and_replay(tmp_path: Path):
    factory, engine = _make_factory(tmp_path)
    try:
        # 1. Idempotent enqueue (same transaction, deduplicated by idempotency_key, stable Message-ID)
        with factory() as s:
            r1, created1 = enqueue_notification(
                s,
                idempotency_key="batch:BJ-1:alert",
                event_type="BATCH_ALERT",
                target_type="batch_job",
                target_id="BJ-1",
                payload={"subject": "P1 Alert"},
                created_by="admin",
                max_attempts=2,
            )
            r2, created2 = enqueue_notification(
                s,
                idempotency_key="batch:BJ-1:alert",
                event_type="BATCH_ALERT",
                target_type="batch_job",
                target_id="BJ-1",
                payload={"subject": "P1 Alert"},
                created_by="admin",
                max_attempts=2,
            )
            s.commit()
        assert created1 is True and created2 is False
        assert r1.id == r2.id
        assert r1.message_id == r2.message_id and r1.message_id.startswith("<civs-")

        # 2. Attempt 1 fails with SMTP timeout -> RETRY_WAIT + delivery_uncertain_risk=True
        with factory() as s:
            batch = claim_outbox_batch(s, worker_id="w-1")
            assert len(batch) == 1
            res1 = deliver_outbox_item(
                s,
                batch[0].id,
                worker_id="w-1",
                sender_fn=lambda _row: (_ for _ in ()).throw(TimeoutError("SMTP timed out after DATA")),
                base_backoff_seconds=1,
            )
            s.commit()
        assert res1["status"] == "RETRY_WAIT"
        assert res1["deliveryUncertainRisk"] is True

        # Fast-forward next_retry_at so Attempt 2 executes immediately -> DEAD_LETTER
        past = datetime.now(timezone.utc) - timedelta(seconds=5)
        with factory() as s:
            s.execute(update(NotificationOutboxRow).where(NotificationOutboxRow.id == r1.id).values(next_retry_at=past))
            s.commit()
            batch2 = claim_outbox_batch(s, worker_id="w-1")
            res2 = deliver_outbox_item(
                s,
                batch2[0].id,
                worker_id="w-1",
                sender_fn=lambda _row: (_ for _ in ()).throw(RuntimeError("SMTP 550 rejected")),
            )
            s.commit()
        assert res2["status"] == "DEAD_LETTER"

        # 3. Manual dead-letter replay -> succeeds on next delivery
        with factory() as s:
            replayed = replay_dead_letter(s, r1.id, operator="admin")
            assert replayed is not None and replayed["status"] == "PENDING"
            batch3 = claim_outbox_batch(s, worker_id="w-2")
            res3 = deliver_outbox_item(s, batch3[0].id, worker_id="w-2", sender_fn=lambda _row: None)
            s.commit()
        assert res3["delivered"] is True and res3["status"] == "SENT"

        # 4. Restart recovery on expired SENDING lease -> marks delivery_uncertain_risk=True
        with factory() as s:
            stuck, _ = enqueue_notification(
                s,
                idempotency_key="batch:BJ-2:stuck",
                event_type="BATCH_ALERT",
                target_type="batch_job",
                target_id="BJ-2",
                payload={},
            )
            s.commit()
            claim_outbox_batch(s, worker_id="dead-worker")
            s.execute(
                update(NotificationOutboxRow)
                .where(NotificationOutboxRow.id == stuck.id)
                .values(lease_expires_at=past)
            )
            s.commit()
            recovered = recover_interrupted_outbox_deliveries(s)
            s.commit()
            refreshed = s.get(NotificationOutboxRow, stuck.id)
        assert recovered == 1
        assert refreshed.status == "RETRY_WAIT"
        assert refreshed.delivery_uncertain_risk is True
    finally:
        engine.dispose()


def test_l1_ai_observability_persistence_and_four_gate_legal_hold_cleanup(tmp_path: Path):
    factory, engine = _make_factory(tmp_path)
    try:
        # 1. Persistent AI observability logging & filtering
        with factory() as s:
            record_ai_invocation_log(
                s,
                trace_id="TR-1",
                task_id="T-L1-1",
                stage="llm_triage",
                model="GLM-5.3-Flash",
                status="succeeded",
                elapsed_ms=420,
                prompt_tokens=300,
                completion_tokens=80,
                total_tokens=380,
                summary={"adopted": False},
                operator="reviewer_1",
            )
            s.commit()
            queried = query_ai_invocation_logs(s, task_id="T-L1-1", stage="llm_triage")
        assert queried["total"] == 1
        assert queried["items"][0]["totalTokens"] == 380

        # 2. Legal Hold default False & Four-Gate cleanup enforcement
        old_time = datetime.now(timezone.utc) - timedelta(days=30)
        fresh_time = datetime.now(timezone.utc) - timedelta(days=1)

        f_eligible = tmp_path / "eligible.pdf"
        f_hold = tmp_path / "held.pdf"
        f_ref = tmp_path / "referenced.pdf"
        f_active = tmp_path / "active.pdf"
        f_fresh = tmp_path / "fresh.pdf"
        for f in (f_eligible, f_hold, f_ref, f_active, f_fresh):
            f.write_bytes(b"%PDF-1.7\n")

        with factory() as s:
            assert is_under_legal_hold(s, "record", "REC-HOLD") is False
            hold = set_legal_hold(s, target_type="record", target_id="REC-HOLD", reason="合规稽核保留", operator="admin")
            assert is_under_legal_hold(s, "record", "REC-HOLD") is True

            candidates = [
                CleanupCandidate(f_eligible, "record", "REC-OK", old_time),
                CleanupCandidate(f_hold, "record", "REC-HOLD", old_time),
                CleanupCandidate(f_ref, "record", "REC-REF", old_time, referenced_in_db=True),
                CleanupCandidate(f_active, "record", "REC-ACT", old_time, active_or_archiving=True),
                CleanupCandidate(f_fresh, "record", "REC-FRESH", fresh_time),
            ]

            # Unconfigured retention_days (None) -> refuses ALL deletions
            r_unconf = execute_four_gate_cleanup(s, candidates, retention_days=None, operator="admin", dry_run=False)
            assert r_unconf["status"] == "blocked_unconfigured_retention"
            assert r_unconf["deletedCount"] == 0
            assert f_eligible.is_file()

            # Dry-run -> reports 1 eligible, deletes 0
            r_dry = execute_four_gate_cleanup(s, candidates, retention_days=7, operator="admin", dry_run=True)
            assert r_dry["eligibleCount"] == 1 and r_dry["deletedCount"] == 0
            assert r_dry["blockedByHold"] == 1 and r_dry["blockedByRef"] == 1 and r_dry["blockedByActive"] == 1
            assert f_eligible.is_file()

            # Real cleanup -> ONLY deletes f_eligible; all protected/fresh files survive
            r_real = execute_four_gate_cleanup(s, candidates, retention_days=7, operator="admin", dry_run=False)
            assert r_real["deletedCount"] == 1
            assert not f_eligible.is_file()
            assert f_hold.is_file() and f_ref.is_file() and f_active.is_file() and f_fresh.is_file()

            # Release legal hold -> returns False
            rel = release_legal_hold(s, hold["id"], operator="admin")
            assert rel is not None and rel["active"] is False
            assert is_under_legal_hold(s, "record", "REC-HOLD") is False
            s.commit()
    finally:
        engine.dispose()

"""Track E0 (ADR-04) + Track D1 joint contract & archival integration tests.

Covers:
1. All 7 Engine v3.1 core business fields + 2 contract metadata fields + Layer-3 real build identity
   100% consistent across `/tasks/{id}`, `/tasks/{id}/report`, and `verification_records` archive.
2. Backward-compatible top-level `diffs[]` preserved alongside v3.1 fields.
3. Large `rawEvidences` / `evidenceRelations` externalized gzip+SHA-256 storage, verification,
   tamper rejection, and bounded pagination with explicit truncation flags (zero silent truncation).
4. Legacy archive record fallback: `legacyFallback=True`, `coverageStatus="historical_uncollected"`,
   never fabricates `passEligible=True`.
5. D1 + E0 joint invariants: `FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS`, `B0_fwd`
   (`passEligible=False` + `partially_verified` -> `REVIEW_REQUIRED` / P2, NOT `INCOMPLETE`),
   and `aiObservability.stageTimingsMs` completeness.
6. Offline Alembic `--sql` DDL export for `20261213_0003` -> `20261213_0004` Expand migration.
"""

from __future__ import annotations

import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.models.pdf_compare import PdfCompareTaskRow
from app.models.records import VerificationRecordRow
from app.services.engine_version import COVERAGE_CONTRACT_VERSION, IR_SCHEMA_VERSION, resolve_build_identity
from app.services.evidence_store import (
    EvidenceIntegrityError,
    load_and_verify_evidence_bundle,
    paginate_evidence_items,
    store_evidence_bundle,
)


def _client(tmp_path: Path):
    app = create_app(
        Settings(
            database_url=f"sqlite+pysqlite:///{(tmp_path / 'e0_contract.db').as_posix()}",
            pdf_compare_dir=str(tmp_path / "pdf-compare"),
            static_dir=str(tmp_path / "missing-dist"),
            batch_schedule_enabled=False,
        )
    )
    return TestClient(app), app


def _sample_v31_result(task_id: str, *, verdict: str = "需复核", raw_count: int = 3) -> dict:
    return {
        "id": task_id,
        "engineVersion": "engine-v3.0-perf",  # stale string in frozen engine.py must be superseded by E0
        "documentType": "product_manual",
        "verdict": verdict,
        "standardVerdict": "REVIEW_REQUIRED" if verdict == "需复核" else "FAIL",
        "statement": "B0_fwd 覆盖契约样本",
        "diffs": [
            {
                "id": "DIFF-0001",
                "diffType": "layout",
                "risk": "low",
                "needsReview": True,
                "oldPage": 1,
                "newPage": 1,
                "oldText": "跨方向重排页",
                "newText": "跨方向重排页",
            }
        ],
        "differenceEvents": [
            {"eventId": "EVT-0001", "category": "layout", "risk": "low", "diffIds": ["DIFF-0001"]}
        ],
        "diffCards": [
            {"cardId": "CARD-0001", "primaryDiffId": "DIFF-0001", "eventId": "EVT-0001", "eventIds": ["EVT-0001"]}
        ],
        "evidenceRelations": [
            {"relationId": f"REL-{i}", "sourceEventId": "EVT-0001", "kind": "corroborates"}
            for i in range(raw_count)
        ],
        "rawEvidences": [
            {"evidenceId": f"EV-{i}", "eventId": "EVT-0001", "channel": "visual", "payload": "x" * 200}
            for i in range(raw_count)
        ],
        "layoutHealth": {"status": "reflow_detected", "overlapCount": 0, "garbledPages": []},
        "unresolvedConflicts": [],
        "coreChecks": [
            {"fieldKey": "BenefitScope", "fieldLabel": "保障范围", "oldPdfValue": "A", "newPdfValue": "A", "status": "MATCH"}
        ],
        "stageTimingsMs": {"extractMs": 45.2, "matchMs": 12.1, "evidenceFusionMs": 1.1, "totalMs": 120.5},
        "aiObservability": {"enabled": False, "calls": []},
        "summary": {
            "coverage": {
                "text": "verified",
                "tables": "partially_verified",
                "vectors": "partially_verified",
                "images": "not_present",
                "visual": "partially_verified",
                "objects": "partially_verified",
                "qr": "not_present",
                "ocr": "not_needed",
                "integrity": "not_present",
            },
            "coverageCompleteness": {
                "contractVersion": "coverage-contract-v3.1",
                "overallRatio": 0.6992,
                "contentCoverageRatio": 0.8345,
                "pixelCoverageRatio": 0.175,
                "passEligible": False,
                "blockingUninspectedCount": 0,
                "uninspectedRegions": [
                    {"module": "visual", "reason": "semantic_roi_table_geometry_mismatch", "blocking": False}
                ],
            },
        },
    }


def test_e0_three_layer_contract_consistency_across_task_report_and_archive_with_d1(tmp_path):
    client, app = _client(tmp_path)
    now = datetime.now(timezone.utc)
    task_id = "PC-ABCDEF12"
    with client:
        with app.state.session_factory() as session:
            session.add(
                PdfCompareTaskRow(
                    id=task_id,
                    created_at=now,
                    updated_at=now,
                    status="completed",
                    verdict="需复核",
                    old_file_name="old.pdf",
                    new_file_name="new.pdf",
                    old_path="",
                    new_path="",
                    result_json=_sample_v31_result(task_id, verdict="需复核", raw_count=5),
                )
            )
            session.commit()

        # 1. /tasks/{id}
        t_res = client.get(f"/api/v1/pdf-compare/tasks/{task_id}")
        assert t_res.status_code == 200
        task = t_res.json()["data"]["task"]
        assert task["engineVersion"] != "engine-v3.0-perf"
        assert task["buildIdentity"]["engineVersion"] == task["engineVersion"]
        assert task["coverageContractVersion"] == COVERAGE_CONTRACT_VERSION
        assert task["irSchemaVersion"] == IR_SCHEMA_VERSION
        assert len(task["differenceEvents"]) == 1
        assert len(task["diffCards"]) == 1
        assert task["layoutHealth"]["status"] == "reflow_detected"
        assert task["rawEvidencesCount"] == 5
        assert task["evidenceRelationsCount"] == 5
        assert task["summary"]["coverageCompleteness"]["passEligible"] is False
        assert task["aiObservability"]["stageTimingsMs"]["evidenceFusionMs"] == 1.1
        # D1 + E0 joint invariant: B0_fwd passEligible=False + partially_verified -> REVIEW_REQUIRED / P2
        assert task["finalVerdict"] == "REVIEW_REQUIRED"
        assert task["alertLevel"] == "P2"
        # Backward-compatible top-level diffs[] preserved
        assert len(task["diffs"]) == 1

        # 2. /tasks/{id}/report
        r_res = client.get(f"/api/v1/pdf-compare/tasks/{task_id}/report")
        assert r_res.status_code == 200
        rep = r_res.json()["data"]["report"]
        assert rep["engineVersion"] == task["engineVersion"]
        assert rep["coverageContractVersion"] == COVERAGE_CONTRACT_VERSION
        assert rep["irSchemaVersion"] == IR_SCHEMA_VERSION
        assert rep["differenceEvents"] == task["differenceEvents"]
        assert rep["diffCards"] == task["diffCards"]
        assert rep["layoutHealth"] == task["layoutHealth"]
        assert rep["coverageCompleteness"] == task["summary"]["coverageCompleteness"]
        assert rep["finalVerdict"] == "REVIEW_REQUIRED"
        assert rep["alertLevel"] == "P2"

        # 3. On-demand paginated raw-evidences & evidence-relations with explicit truncation flag
        p_res = client.get(f"/api/v1/pdf-compare/tasks/{task_id}/raw-evidences?offset=0&limit=2&eventId=EVT-0001")
        assert p_res.status_code == 200
        pdata = p_res.json()["data"]
        assert pdata["totalCount"] == 5
        assert pdata["returnedCount"] == 2
        assert pdata["truncated"] is True

        # 4. Archival persistence (/verification-records) preserves 3-layer contract & enforces D1 floor
        # Attempting to archive B0_fwd as PASS must be blocked with 409!
        bad_arch = client.post(
            "/api/v1/verification-records",
            json={
                "policyNo": "PM-B0FWD",
                "documentType": "product_manual",
                "documentKey": "PM-B0FWD",
                "verdict": "PASS",
                "mode": "THREE_WAY_REAL",
                "compareTaskId": task_id,
                "checksSnapshot": task["coreChecks"],
            },
        )
        assert bad_arch.status_code == 409

        ok_arch = client.post(
            "/api/v1/verification-records",
            json={
                "policyNo": "PM-B0FWD",
                "documentType": "product_manual",
                "documentKey": "PM-B0FWD",
                "verdict": "REVIEW_REQUIRED",
                "mode": "THREE_WAY_REAL",
                "compareTaskId": task_id,
                "checksSnapshot": task["coreChecks"],
            },
        )
        assert ok_arch.status_code == 201
        rec = ok_arch.json()["data"]["record"]
        assert rec["legacyFallback"] is False
        assert rec["coverageStatus"] == "collected"
        assert rec["engineVersion"] == task["engineVersion"]
        assert rec["coverageContractVersion"] == COVERAGE_CONTRACT_VERSION
        assert rec["irSchemaVersion"] == IR_SCHEMA_VERSION
        assert rec["differenceEvents"] == task["differenceEvents"]
        assert rec["diffCards"] == task["diffCards"]
        assert rec["coverageCompleteness"] == task["summary"]["coverageCompleteness"]
        assert rec["finalVerdict"] == "REVIEW_REQUIRED"
        assert rec["alertLevel"] == "P2"

        # 5. Legacy archive record without v31_contract_json never fabricates complete coverage
        with app.state.session_factory() as session:
            legacy = VerificationRecordRow(
                id="VR-20261201-01D001",
                created_at=now,
                updated_at=now,
                policy_no="POL-LEGACY",
                mode="THREE_WAY_REAL",
                verdict="PASS",
                reviewer="legacy-user",
                stats={},
                vision_models_used=[],
                checks_snapshot=[],
                top_diffs_summary=[],
                v31_contract_json=None,
            )
            session.add(legacy)
            session.commit()
        leg_res = client.get("/api/v1/verification-records/VR-20261201-01D001")
        assert leg_res.status_code == 200
        leg_rec = leg_res.json()["data"]["record"]
        assert leg_rec["legacyFallback"] is True
        assert leg_rec["coverageStatus"] == "historical_uncollected"
        assert leg_rec["coverageCompleteness"] is None


def test_e0_externalized_evidence_sha256_integrity_and_tamper_detection(tmp_path):
    items = [{"evidenceId": f"EV-{i}", "text": "payload-" + str(i)} for i in range(50)]
    desc = store_evidence_bundle(tmp_path, owner_id="PC-SHA-01", kind="raw_evidences", items=items)
    assert desc["externalized"] is True
    assert desc["itemCount"] == 50
    assert len(desc["sha256"]) == 64

    loaded = load_and_verify_evidence_bundle(tmp_path, desc)
    assert loaded == items

    # Tamper compressed file -> SHA-256 verification fails closed
    bundle_path = tmp_path / "_evidence_bundles" / desc["ref"]
    raw = bytearray(bundle_path.read_bytes())
    raw[-1] ^= 0xFF
    bundle_path.write_bytes(bytes(raw))
    with pytest.raises(EvidenceIntegrityError):
        load_and_verify_evidence_bundle(tmp_path, desc)

    # Byte-budget pagination sets explicit byteLimitTruncated=True
    big_items = [{"id": i, "blob": "A" * 500} for i in range(20)]
    page = paginate_evidence_items(big_items, offset=0, limit=20, max_response_bytes=1200)
    assert page["truncated"] is True
    assert page["byteLimitTruncated"] is True
    assert page["returnedCount"] < 20


def test_e0_alembic_offline_sql_export_expand_migration():
    backend_dir = Path(__file__).resolve().parents[1]
    res = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", "upgrade", "20261116_0002:20261213_0004", "--sql"],
        cwd=str(backend_dir),
        capture_output=True,
        text=True,
        check=True,
    )
    sql = res.stdout
    assert "20261213_0003" in sql
    assert "20261213_0004" in sql
    assert "v31_contract_json" in sql
    assert "DROP " not in sql.upper()


def test_e0_build_identity_includes_deterministic_config_hash():
    from app.services.engine_version import compute_runtime_config_hash, resolve_build_identity

    resolve_build_identity.cache_clear()
    identity = resolve_build_identity()
    assert identity["engineVersion"]
    assert "gitCommitSha" in identity
    assert "buildTimestamp" in identity
    assert "dirty" in identity
    assert len(str(identity.get("configHash") or "")) == 16
    assert identity["configHash"] == compute_runtime_config_hash()

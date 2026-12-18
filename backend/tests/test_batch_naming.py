from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from app.services.batch_naming import (
    build_batch_job_name,
    format_batch_actor_label,
    format_batch_job_display_name,
    format_batch_source_label,
    format_batch_trigger_label,
    next_batch_sequence_no,
)

VECTORS_PATH = Path(__file__).resolve().parents[2] / "docs" / "naming-contract-vectors.json"


def test_cross_stack_contract_vectors_match_exactly() -> None:
    vectors = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))
    for case in vectors["legacyDisplayCases"]:
        actual = format_batch_job_display_name(
            case["rawName"],
            trigger=case.get("trigger"),
            job_type=case.get("jobType"),
        )
        assert actual == case["expected"], f"Mismatch for {case['rawName']}: {actual!r} != {case['expected']!r}"

    for code, expected in vectors["sourceCases"].items():
        assert format_batch_source_label(code) == expected

    for code, expected in vectors["triggerCases"].items():
        assert format_batch_trigger_label(code) == expected

    for code, expected in vectors["actorCases"].items():
        assert format_batch_actor_label(code) == expected


def test_build_batch_job_name_templates_and_cross_year_boundary() -> None:
    dt_2026 = datetime(2026, 12, 18, 10, 0, 0)
    # Same-year full-day window -> compact MM-DD
    assert (
        build_batch_job_name(
            job_type="CONTRACT_COMPARE",
            trigger="MANUAL",
            now_local=dt_2026,
            business_date="2026-12-18",
            start_time="00:00",
            end_time="24:00",
        )
        == "保单批量核验 · 12-18"
    )
    # Cross-year historical window -> preserves YYYY-MM-DD to avoid colliding with current-year MM-DD
    assert (
        build_batch_job_name(
            job_type="CONTRACT_COMPARE",
            trigger="MANUAL",
            now_local=dt_2026,
            business_date="2025-12-18",
            start_time="00:00",
            end_time="24:00",
        )
        == "保单批量核验 · 2025-12-18"
    )
    # Partial window -> MM-DD HH:MM–HH:MM without mathematical brackets
    assert (
        build_batch_job_name(
            job_type="CONTRACT_COMPARE",
            trigger="MANUAL",
            now_local=dt_2026,
            business_date="2026-12-18",
            start_time="09:00",
            end_time="12:00",
        )
        == "保单批量核验 · 12-18 09:00–12:00"
    )
    # Scheduled run without explicit window
    assert (
        build_batch_job_name(
            job_type="CONTRACT_COMPARE",
            trigger="SCHEDULE",
            now_local=dt_2026,
        )
        == "保单定时核验 · 12-18 10:00"
    )
    # Extensible future job types
    assert (
        build_batch_job_name(
            job_type="PRODUCT_MANUAL_COMPARE",
            trigger="MANUAL",
            now_local=dt_2026,
            business_date="2026-12-18",
            start_time="00:00",
            end_time="24:00",
        )
        == "产品说明书批量核验 · 12-18"
    )


def test_next_batch_sequence_no_monotonic_after_deletions() -> None:
    base = "保单批量核验 · 12-18"
    assert next_batch_sequence_no([], base) == 1
    assert next_batch_sequence_no([base], base) == 2
    assert next_batch_sequence_no([base, f"{base} #2"], base) == 3
    # Deletion resilience: #2 deleted while #3 remains -> next MUST be #4, never duplicate #3
    assert next_batch_sequence_no([base, f"{base} #3"], base) == 4
    # Even if #1 (base) is deleted while #5 remains -> next MUST be #6
    assert next_batch_sequence_no([f"{base} #5"], base) == 6
    # Non-numeric suffix ignored safely
    assert next_batch_sequence_no([base, f"{base} #custom"], base) == 2

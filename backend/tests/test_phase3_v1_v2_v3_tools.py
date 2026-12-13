"""Phase 3 V1 / V2 / V3 acceptance tools self-test (synthetic data only — never real Pilot/production evidence)."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.intranet_v2_drill import run_v2_readonly_drill
from scripts.pilot_v1_evaluator import clopper_pearson_ci, cohens_kappa, evaluate_pilot_predictions
from scripts.target_v3_perf_acceptance import evaluate_v3_perf_runs


def test_v1_pilot_evaluator_kappa_ci_and_false_pass_detection():
    assert cohens_kappa(["PASS", "FAIL", "FAIL", "PASS"], ["PASS", "FAIL", "FAIL", "PASS"]) == 1.0
    low, high = clopper_pearson_ci(40, 40)
    assert 0.90 <= low <= 0.92 and high == 1.0

    gt = [
        {"sampleId": "S1", "docType": "policy_contract", "expectedFinalVerdict": "FAIL", "annotatorA": "FAIL", "annotatorB": "FAIL"},
        {"sampleId": "S2", "docType": "policy_contract", "expectedFinalVerdict": "PASS", "annotatorA": "PASS", "annotatorB": "PASS"},
        {"sampleId": "S3", "docType": "product_manual", "expectedFinalVerdict": "REVIEW_REQUIRED", "annotatorA": "REVIEW_REQUIRED", "annotatorB": "REVIEW_REQUIRED"},
    ]
    preds = {
        "S1": {"finalVerdict": "FAIL"},
        "S2": {"finalVerdict": "PASS"},
        "S3": {"finalVerdict": "PASS"},  # simulated critical miss
    }
    res = evaluate_pilot_predictions(gt, preds, is_real_authorized_pilot=False)
    assert res["isRealAuthorizedPilot"] is False
    assert res["annotatorKappa"] == 1.0
    assert res["confusion"] == {"tp": 1, "fp": 0, "fn": 1, "tn": 1}
    assert res["disagreements"][0]["type"] == "CRITICAL_MISS_FALSE_PASS"


def test_v2_intranet_drill_reports_blocked_when_unconfigured_without_leaking_secrets():
    res = run_v2_readonly_drill(env={}, timeout=0.5)
    assert res["overallStatus"] == "BLOCKED"
    assert len(res["checks"]) == 6
    assert all(c["status"] == "NOT_CONFIGURED" for c in res["checks"])


def test_v3_perf_acceptance_enforces_min_3_runs_and_real_sample_flag():
    runs_2 = [{"elapsedSeconds": 12.1, "pairSha256": "abc"}, {"elapsedSeconds": 11.5, "pairSha256": "abc"}]
    r_short = evaluate_v3_perf_runs(runs_2, is_real_authorized_sample=True)
    assert r_short["verdict"] == "NOT_VERIFIED"

    runs_3 = [
        {"elapsedSeconds": 18.2, "pairSha256": "abc"},
        {"elapsedSeconds": 15.1, "pairSha256": "abc"},
        {"elapsedSeconds": 14.9, "pairSha256": "abc"},
    ]
    r_synth = evaluate_v3_perf_runs(runs_3, is_real_authorized_sample=False)
    assert r_synth["verdict"] == "NOT_VERIFIED"

    r_real = evaluate_v3_perf_runs(runs_3, is_real_authorized_sample=True)
    assert r_real["verdict"] == "PASS"
    assert r_real["allRunsWithinBudget"] is True
    assert r_real["hostContext"]["harnessRssMb"] > 0

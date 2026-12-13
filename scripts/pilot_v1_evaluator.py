"""Phase 3 / Track V1: Pilot real-sample double-blind annotation Cohen's Kappa,
adjudication merge, Precision/Recall/F1 & exact 95% Clopper-Pearson CI evaluator.

Never equates synthetic self-test runs to real authorized business accuracy.
"""

from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from pathlib import Path
from typing import Any


def cohens_kappa(labels_a: list[str], labels_b: list[str]) -> float:
    if not labels_a or len(labels_a) != len(labels_b):
        return 0.0
    n = len(labels_a)
    po = sum(1 for a, b in zip(labels_a, labels_b) if a == b) / n
    ca = Counter(labels_a)
    cb = Counter(labels_b)
    pe = sum((ca[k] / n) * (cb[k] / n) for k in set(ca) | set(cb))
    if math.isclose(1.0 - pe, 0.0):
        return 1.0 if math.isclose(po, 1.0) else 0.0
    return round((po - pe) / (1.0 - pe), 4)


def clopper_pearson_ci(k: int, n: int, alpha: float = 0.05) -> tuple[float, float]:
    """Exact two-sided (1-alpha) Clopper-Pearson binomial confidence interval."""
    if n <= 0:
        return (0.0, 0.0)
    from scipy.stats import beta

    low = 0.0 if k == 0 else float(beta.ppf(alpha / 2.0, k, n - k + 1))
    high = 1.0 if k == n else float(beta.ppf(1.0 - alpha / 2.0, k + 1, n - k))
    return (round(low, 4), round(high, 4))


def evaluate_pilot_predictions(
    ground_truth: list[dict[str, Any]],
    predictions: dict[str, dict[str, Any]],
    *,
    is_real_authorized_pilot: bool = False,
) -> dict[str, Any]:
    """Evaluate CIVS finalVerdict predictions against adjudicated Pilot ground truth."""
    tp = fp = fn = tn = 0
    stratified: dict[str, dict[str, int]] = {}
    disagreements: list[dict[str, Any]] = []
    annotator_a: list[str] = []
    annotator_b: list[str] = []

    for item in ground_truth:
        sid = str(item["sampleId"])
        stratum = str(item.get("stratum") or item.get("docType") or "unknown")
        expected = str(item["expectedFinalVerdict"]).upper()
        if "annotatorA" in item and "annotatorB" in item:
            annotator_a.append(str(item["annotatorA"]).upper())
            annotator_b.append(str(item["annotatorB"]).upper())

        pred_obj = predictions.get(sid) or {}
        predicted = str(pred_obj.get("finalVerdict") or "INCOMPLETE").upper()

        # Positive class = non-PASS (FAIL / REVIEW_REQUIRED / INCOMPLETE) so false-PASS is FN (critical miss)
        exp_pos = expected != "PASS"
        pred_pos = predicted != "PASS"
        bucket = stratified.setdefault(stratum, {"tp": 0, "fp": 0, "fn": 0, "tn": 0, "total": 0})
        bucket["total"] += 1
        if exp_pos and pred_pos:
            tp += 1
            bucket["tp"] += 1
        elif not exp_pos and pred_pos:
            fp += 1
            bucket["fp"] += 1
            disagreements.append({"sampleId": sid, "type": "FALSE_POSITIVE", "expected": expected, "predicted": predicted})
        elif exp_pos and not pred_pos:
            fn += 1
            bucket["fn"] += 1
            disagreements.append({"sampleId": sid, "type": "CRITICAL_MISS_FALSE_PASS", "expected": expected, "predicted": predicted})
        else:
            tn += 1
            bucket["tn"] += 1

    total = len(ground_truth)
    pos_total = tp + fn
    pred_pos_total = tp + fp
    recall = round(tp / pos_total, 4) if pos_total else 0.0
    precision = round(tp / pred_pos_total, 4) if pred_pos_total else 0.0
    f1 = round((2 * precision * recall) / (precision + recall), 4) if (precision + recall) else 0.0
    recall_ci = clopper_pearson_ci(tp, pos_total)

    return {
        "isRealAuthorizedPilot": bool(is_real_authorized_pilot),
        "acceptanceDisclaimer": (
            "Authorized real Pilot evaluation"
            if is_real_authorized_pilot
            else "SYNTHETIC_TOOL_SELF_TEST_ONLY — NOT real business accuracy evidence"
        ),
        "sampleCount": total,
        "annotatorKappa": cohens_kappa(annotator_a, annotator_b) if annotator_a else None,
        "confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
        "metrics": {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "recall95CI": list(recall_ci),
        },
        "stratified": stratified,
        "disagreements": disagreements,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="CIVS Phase 3 V1 Pilot evaluator")
    parser.add_argument("--gt", required=True, help="Path to adjudicated ground truth JSON")
    parser.add_argument("--pred", required=True, help="Path to CIVS predictions JSON")
    parser.add_argument("--real-authorized", action="store_true", help="Mark as formally authorized real Pilot run")
    parser.add_argument("--out", default="", help="Optional output JSON report path")
    args = parser.parse_args()

    gt = json.loads(Path(args.gt).read_text(encoding="utf-8"))
    pred = json.loads(Path(args.pred).read_text(encoding="utf-8"))
    report = evaluate_pilot_predictions(gt, pred, is_real_authorized_pilot=args.real_authorized)
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(rendered, encoding="utf-8")
    else:
        print(rendered)


if __name__ == "__main__":
    main()

"""Engine v3.1 Difference-level Evaluation Suite (isolated from frozen gt-v1.0.0)."""
from .evaluator import (
    SampleEvalResult,
    aggregate_evaluation,
    bbox_iou,
    check_coverage_overclaims,
    evaluate_sample,
    verify_perturbation_authenticity,
)
from .schema import GroundTruthDiff, SCHEMA_VERSION, SamplePairSpec

__all__ = [
    "SCHEMA_VERSION",
    "GroundTruthDiff",
    "SamplePairSpec",
    "SampleEvalResult",
    "evaluate_sample",
    "aggregate_evaluation",
    "check_coverage_overclaims",
    "verify_perturbation_authenticity",
    "bbox_iou",
]

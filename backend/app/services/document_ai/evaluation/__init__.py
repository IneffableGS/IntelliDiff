"""Document AI Quantitative Metrics & Controlled A/B/C/D/E Evaluation Harness (Phase 4A).

Strictly separates simulated/mock runs (`isRealModelEvidence=False`) from real intranet
model runs (`isRealModelEvidence=True`) so simulated outputs can NEVER be represented
as real model accuracy, latency, or business ROI evidence.
"""

from app.services.document_ai.evaluation.experiment_runner import (
    EXPERIMENT_GROUPS,
    ExperimentExecutionMode,
    run_controlled_ablation_suite,
    write_experiment_report,
)
from app.services.document_ai.evaluation.metrics import (
    compute_cer,
    compute_diff_detection_metrics,
    compute_field_accuracy,
    compute_numeric_accuracy,
    compute_routing_metrics,
    compute_table_cell_accuracy,
    levenshtein_distance,
    sample_process_resources,
)

__all__ = [
    "EXPERIMENT_GROUPS",
    "ExperimentExecutionMode",
    "compute_cer",
    "compute_diff_detection_metrics",
    "compute_field_accuracy",
    "compute_numeric_accuracy",
    "compute_routing_metrics",
    "compute_table_cell_accuracy",
    "levenshtein_distance",
    "run_controlled_ablation_suite",
    "sample_process_resources",
    "write_experiment_report",
]

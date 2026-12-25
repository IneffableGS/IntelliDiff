"""Document AI Quantitative Metrics, Strict Providers & Anti-Leakage A/B/C/D/E Harness (Phase 4-Final).

Resolves P0-1, P0-2, P0-3, and P0-4:
- Zero Ground Truth leakage: blind PDF feature extraction -> routing -> engine execution ->
  independent diff candidates -> SHA-256 frozen prediction -> separate GT scoring.
- Strict non-interchangeable providers (`RealDocumentAIProviderAdapter`,
  `RecordedReplayProvider`, `SimulatedMockProvider`) with cryptographic/structural provenance.
- Checkpoint resume, failure recording, and cross-profile report merging.
"""

from app.services.document_ai.evaluation.experiment_runner import (
    EXPERIMENT_GROUPS,
    ExperimentExecutionMode,
    extract_blind_page_features,
    generate_blind_diff_candidates,
    merge_profile_experiment_reports,
    predict_sample_blind,
    run_controlled_ablation_suite,
    score_prediction_against_gt,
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
from app.services.document_ai.evaluation.providers import (
    AuxiliaryCallReceipt,
    BenchmarkAuxiliaryProvider,
    ProviderConfigurationError,
    RealDocumentAIProviderAdapter,
    RecordedReplayProvider,
    RecordingIntegrityError,
    SimulatedMockProvider,
    compute_file_sha256,
    compute_recording_response_sha256,
    evaluate_evidence_provenance,
)

__all__ = [
    "AuxiliaryCallReceipt",
    "BenchmarkAuxiliaryProvider",
    "EXPERIMENT_GROUPS",
    "ExperimentExecutionMode",
    "ProviderConfigurationError",
    "RealDocumentAIProviderAdapter",
    "RecordedReplayProvider",
    "RecordingIntegrityError",
    "SimulatedMockProvider",
    "compute_cer",
    "compute_diff_detection_metrics",
    "compute_field_accuracy",
    "compute_file_sha256",
    "compute_numeric_accuracy",
    "compute_recording_response_sha256",
    "compute_routing_metrics",
    "compute_table_cell_accuracy",
    "evaluate_evidence_provenance",
    "extract_blind_page_features",
    "generate_blind_diff_candidates",
    "levenshtein_distance",
    "merge_profile_experiment_reports",
    "predict_sample_blind",
    "run_controlled_ablation_suite",
    "sample_process_resources",
    "score_prediction_against_gt",
    "write_experiment_report",
]

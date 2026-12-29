"""Document AI Quantitative Metrics, Strict Providers, Anti-Leakage A/B/C/D/E Harness & V2 Performance Evaluation.

Combines:
- Phase 4-Final anti-leakage A/B/C/D/E evaluation harness (`experiment_runner`, `metrics`, `providers`):
  blind PDF feature extraction -> routing -> engine execution -> independent diff candidates ->
  SHA-256 frozen prediction -> separate GT scoring, with strict non-interchangeable providers
  (`RealDocumentAIProviderAdapter`, `RecordedReplayProvider`, `SimulatedMockProvider`).
- Document AI V2 Performance Evaluation (`perf_v2_benchmark`: A-F Controlled Ablation & Honesty Provenance).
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

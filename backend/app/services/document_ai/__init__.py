"""Unified Document AI adapter layer for PaddleOCR-VL-1.8 & PP-OCRv5."""

from app.services.document_ai.api_capabilities import (
    PADDLEX_CAPABILITY_MATRIX,
    build_validated_request_params,
    compute_semantic_params_hash,
    get_capability_matrix_snapshot,
)
from app.services.document_ai.budget_telemetry import (
    GlobalTelemetryRegistry,
    JobTelemetrySummary,
    UnitStageTelemetry,
)
from app.services.document_ai.config import DocumentAIConfig, compute_contract_fingerprint
from app.services.document_ai.orchestrator import (
    PersistentDocumentAIDispatcher,
    atomic_merge_document_ai_section,
    cancel_task_document_ai,
    claim_next_queued_job,
    claim_specific_queued_job,
    compute_job_lease_seconds,
    get_document_ai_dispatcher,
    recover_interrupted_document_ai_jobs,
    trigger_task_document_ai,
)
from app.services.document_ai.paddle_client import PaddleDocumentAIProvider, PaddleTransportError
from app.services.document_ai.persistent_cache import (
    EvidenceCacheKey,
    PersistentEvidenceCache,
)
from app.services.document_ai.protocol import (
    DocumentAIHealth,
    DocumentAIMode,
    DocumentAIProfile,
    DocumentAIProvider,
    DocumentAIRequest,
    DocumentAIResult,
    DocumentAIStatus,
    PageParseEvidence,
    TableBlock,
    TextBlock,
)
from app.services.document_ai.roi_renderer import (
    RenderedRegion,
    RoiCandidate,
    RoiPlan,
    choose_adaptive_dpi,
    extract_roi_candidates_from_result,
    map_region_evidence_to_pdf_coords,
    merge_roi_candidates,
    plan_page_rois,
    render_pdf_region_png,
)
from app.services.document_ai.router_v2 import (
    AlignedPagePair,
    CostEstimate,
    DocumentExecutionPlan,
    ExecutionUnit,
    VerificationTier,
    build_document_execution_plan,
    extract_page_alignments,
)
from app.services.document_ai.service import (
    DocumentAIService,
    get_document_ai_service,
    reset_document_ai_service,
    select_difficult_pages,
)
from app.services.document_ai.single_flight import CrossProcessSingleFlight
from app.services.document_ai.state_store import (
    CrossProcessStateStore,
    StateStoreFailClosedError,
    prune_terminal_jobs,
)

__all__ = [
    "AlignedPagePair",
    "CostEstimate",
    "CrossProcessSingleFlight",
    "CrossProcessStateStore",
    "DocumentAIConfig",
    "DocumentAIHealth",
    "DocumentAIMode",
    "DocumentAIProfile",
    "DocumentAIProvider",
    "DocumentAIRequest",
    "DocumentAIResult",
    "DocumentAIStatus",
    "DocumentAIService",
    "DocumentExecutionPlan",
    "EvidenceCacheKey",
    "ExecutionUnit",
    "GlobalTelemetryRegistry",
    "JobTelemetrySummary",
    "PADDLEX_CAPABILITY_MATRIX",
    "PageParseEvidence",
    "PaddleDocumentAIProvider",
    "PaddleTransportError",
    "PersistentDocumentAIDispatcher",
    "PersistentEvidenceCache",
    "RenderedRegion",
    "RoiCandidate",
    "RoiPlan",
    "StateStoreFailClosedError",
    "TableBlock",
    "TextBlock",
    "UnitStageTelemetry",
    "VerificationTier",
    "atomic_merge_document_ai_section",
    "build_document_execution_plan",
    "build_validated_request_params",
    "cancel_task_document_ai",
    "choose_adaptive_dpi",
    "claim_next_queued_job",
    "claim_specific_queued_job",
    "compute_contract_fingerprint",
    "compute_job_lease_seconds",
    "compute_semantic_params_hash",
    "extract_page_alignments",
    "extract_roi_candidates_from_result",
    "get_capability_matrix_snapshot",
    "get_document_ai_dispatcher",
    "get_document_ai_service",
    "map_region_evidence_to_pdf_coords",
    "merge_roi_candidates",
    "plan_page_rois",
    "prune_terminal_jobs",
    "recover_interrupted_document_ai_jobs",
    "render_pdf_region_png",
    "reset_document_ai_service",
    "select_difficult_pages",
    "trigger_task_document_ai",
]

"""Unified Document AI adapter layer for PaddleOCR-VL-1.8 & PP-OCRv5."""

from app.services.document_ai.config import DocumentAIConfig, compute_contract_fingerprint
from app.services.document_ai.orchestrator import (
    atomic_merge_document_ai_section,
    recover_interrupted_document_ai_jobs,
    trigger_task_document_ai,
)
from app.services.document_ai.paddle_client import PaddleDocumentAIProvider, PaddleTransportError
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
from app.services.document_ai.service import (
    DocumentAIService,
    get_document_ai_service,
    reset_document_ai_service,
    select_difficult_pages,
)
from app.services.document_ai.state_store import CrossProcessStateStore

__all__ = [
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
    "PageParseEvidence",
    "PaddleDocumentAIProvider",
    "PaddleTransportError",
    "TableBlock",
    "TextBlock",
    "atomic_merge_document_ai_section",
    "compute_contract_fingerprint",
    "get_document_ai_service",
    "recover_interrupted_document_ai_jobs",
    "reset_document_ai_service",
    "select_difficult_pages",
    "trigger_task_document_ai",
]

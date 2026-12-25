"""Unified Document AI adapter layer for PaddleOCR-VL-1.8 & PP-OCRv5 (extensible to future VLM/OCR)."""

from app.services.document_ai.config import DocumentAIConfig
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

__all__ = [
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
    "get_document_ai_service",
    "reset_document_ai_service",
    "select_difficult_pages",
]

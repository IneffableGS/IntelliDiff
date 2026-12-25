"""Unified Document AI Provider protocol, canonical evidence models & Fail-Closed contracts.

Design invariants:
- Deterministic PDF comparison engine (`backend/app/services/pdf_compare/*`) remains
  the sole authoritative diff and verdict source (AGENTS.md frozen-engine invariant).
- Document AI is strictly additive/advisory: `OFF`, `SHADOW`, or authorized `ASSIST`.
- Fail-Closed: unavailable, timed-out, circuit-open, profile-mismatched, or partial
  outputs NEVER imply document consistency (`PASS` / `MATCH`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Protocol, runtime_checkable


class DocumentAIMode(str, Enum):
    """Execution mode governing how Document AI interacts with deterministic comparison."""

    OFF = "off"
    SHADOW = "shadow"
    ASSIST = "assist"


class DocumentAIProfile(str, Enum):
    """Mutually exclusive serving profiles on the 4C8G pure-CPU Paddle host."""

    LIGHTWEIGHT = "lightweight"  # PP-OCRv5_mobile_det + PP-OCRv5_mobile_rec (POST /ocr)
    VL = "vl"  # PP-DocLayoutV4 + PaddleOCR-VL-1.8-0.9B (POST /layout-parsing)


class DocumentAIStatus(str, Enum):
    """Normalized execution outcome codes (Fail-Closed aligned)."""

    OK = "ok"
    DISABLED = "disabled"
    BATCH_BLOCKED = "batch_blocked"
    AI_UNAVAILABLE = "ai_unavailable"
    AI_TIMEOUT = "ai_timeout"
    AI_PARTIAL = "ai_partial"
    PROFILE_MISMATCH = "profile_mismatch"
    CIRCUIT_OPEN = "circuit_open"
    QUEUE_FULL = "queue_full"
    SERVER_BUSY = "server_busy"
    INPUT_REJECTED = "input_rejected"


DEGRADED_STATUSES: frozenset[DocumentAIStatus] = frozenset(
    {
        DocumentAIStatus.AI_UNAVAILABLE,
        DocumentAIStatus.AI_TIMEOUT,
        DocumentAIStatus.AI_PARTIAL,
        DocumentAIStatus.PROFILE_MISMATCH,
        DocumentAIStatus.CIRCUIT_OPEN,
        DocumentAIStatus.QUEUE_FULL,
        DocumentAIStatus.SERVER_BUSY,
        DocumentAIStatus.INPUT_REJECTED,
    }
)


@dataclass(frozen=True)
class TextBlock:
    """Normalized OCR / layout text line or paragraph with bounding box & confidence."""

    text: str
    page_no: int
    bbox: list[float] | None = None
    polygon: list[list[float]] | None = None
    confidence: float | None = None
    block_type: str = "text"
    reading_order: int | None = None
    source: str = "document_ai"

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "pageNo": self.page_no,
            "bbox": self.bbox,
            "polygon": self.polygon,
            "confidence": self.confidence,
            "blockType": self.block_type,
            "readingOrder": self.reading_order,
            "source": self.source,
        }


@dataclass(frozen=True)
class TableBlock:
    """Normalized structured table extracted by VL layout-parsing."""

    page_no: int
    html: str = ""
    markdown: str = ""
    rows: list[list[str]] = field(default_factory=list)
    bbox: list[float] | None = None
    confidence: float | None = None
    source: str = "document_ai"

    def to_dict(self) -> dict[str, Any]:
        return {
            "pageNo": self.page_no,
            "html": self.html,
            "markdown": self.markdown,
            "rows": self.rows,
            "bbox": self.bbox,
            "confidence": self.confidence,
            "source": self.source,
        }


@dataclass(frozen=True)
class PageParseEvidence:
    """Per-page normalized evidence produced by a Document AI provider."""

    page_no: int
    text_blocks: list[TextBlock] = field(default_factory=list)
    tables: list[TableBlock] = field(default_factory=list)
    markdown: str = ""
    raw_text: str = ""
    avg_confidence: float | None = None
    layout_elements: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "pageNo": self.page_no,
            "textBlocks": [b.to_dict() for b in self.text_blocks],
            "tables": [t.to_dict() for t in self.tables],
            "markdown": self.markdown,
            "rawText": self.raw_text,
            "avgConfidence": self.avg_confidence,
            "layoutElements": self.layout_elements,
        }


@dataclass(frozen=True)
class DocumentAIRequest:
    """Standardized input request for a single page or document asset (Base64/bytes only)."""

    request_id: str
    image_bytes: bytes
    filename: str
    page_no: int = 1
    expected_pages: int = 1
    profile: DocumentAIProfile = DocumentAIProfile.LIGHTWEIGHT
    mime_type: str = "image/png"
    task_id: str | None = None
    is_batch: bool = False
    reason: str = "on_demand"
    remote_url: str | None = None


@dataclass(frozen=True)
class DocumentAIHealth:
    """Health probe response from a Document AI provider."""

    reachable: bool
    healthy: bool
    provider: str
    endpoint_configured: bool
    active_profile: str | None = None
    expected_profile: str | None = None
    profile_matches: bool | None = None
    model_version: str = ""
    latency_ms: float | None = None
    status_code: int | None = None
    error: str = ""
    checked_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "reachable": self.reachable,
            "healthy": self.healthy,
            "provider": self.provider,
            "endpointConfigured": self.endpoint_configured,
            "activeProfile": self.active_profile,
            "expectedProfile": self.expected_profile,
            "profileMatches": self.profile_matches,
            "modelVersion": self.model_version,
            "latencyMs": self.latency_ms,
            "statusCode": self.status_code,
            "error": self.error,
            "checkedAt": self.checked_at,
        }


@dataclass(frozen=True)
class DocumentAIResult:
    """Canonical result returned by DocumentAIService with Fail-Closed provenance."""

    status: DocumentAIStatus
    mode: DocumentAIMode
    provider: str
    profile: str
    request_id: str
    pages: list[PageParseEvidence] = field(default_factory=list)
    expected_pages: int = 1
    received_pages: int = 0
    model_version: str = ""
    content_sha256: str = ""
    config_hash: str = ""
    elapsed_ms: float = 0.0
    cache_hit: bool = False
    degraded: bool = False
    degrade_reason: str = ""
    error_message: str = ""
    contract_verified: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status == DocumentAIStatus.OK and not self.degraded

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "ok": self.ok,
            "mode": self.mode.value,
            "provider": self.provider,
            "profile": self.profile,
            "requestId": self.request_id,
            "pages": [p.to_dict() for p in self.pages],
            "expectedPages": self.expected_pages,
            "receivedPages": self.received_pages,
            "modelVersion": self.model_version,
            "contentSha256": self.content_sha256,
            "configHash": self.config_hash,
            "elapsedMs": round(float(self.elapsed_ms), 2),
            "cacheHit": self.cache_hit,
            "degraded": self.degraded,
            "degradeReason": self.degrade_reason,
            "errorMessage": self.error_message,
            "contractVerified": self.contract_verified,
            "metadata": self.metadata,
        }


@runtime_checkable
class DocumentAIProvider(Protocol):
    """Extensible provider contract for PaddleOCR-VL, PP-OCRv5, or future VLM/OCR engines."""

    provider_name: str

    def health_check(self, *, timeout_seconds: float) -> DocumentAIHealth:
        ...

    def parse_page(
        self,
        request: DocumentAIRequest,
        *,
        timeout_seconds: float,
    ) -> dict[str, Any]:
        ...

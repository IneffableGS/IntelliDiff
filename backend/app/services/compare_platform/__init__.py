"""IntelliDiff Unified Multi-Format Comparison Platform Core (Phase 1A).

Exports pure-Python protocol, format detection, engine registry, and task
state-machine primitives without introducing heavy external dependencies or
mutating the frozen PDF engine (`backend/app/services/pdf_compare/*`).
"""

from app.services.compare_platform.formats import (
    FormatAdapter,
    FormatDetectionError,
    FormatDetectionResult,
    FormatRegistry,
    PdfFormatAdapter,
    PlannedFormatSpec,
    PLANNED_FUTURE_FORMATS,
    get_default_format_registry,
)
from app.services.compare_platform.protocol import (
    UNIFIED_PROTOCOL_VERSION,
    ComparisonResult,
    ComparisonStatus,
    EngineExtension,
    Provenance,
    ReviewStatus,
    UnifiedConfidence,
    UnifiedCoverageLedger,
    UnifiedDifference,
    UnifiedEvidence,
    UnifiedLocation,
    map_pdf_task_to_unified_result,
    validate_unified_result,
)
from app.services.compare_platform.registry import (
    CompareEnginePlugin,
    EngineCapability,
    EngineRegistry,
    EngineRouteError,
    EngineRouter,
    EngineRouteResult,
    ResourceProfile,
    get_default_engine_registry,
)
from app.services.compare_platform.task_model import (
    CompareTaskStatus,
    LEGAL_TASK_TRANSITIONS,
    build_task_summary,
    is_terminal_status,
    normalize_task_status,
    validate_transition,
)

__all__ = [
    "UNIFIED_PROTOCOL_VERSION",
    "ComparisonResult",
    "ComparisonStatus",
    "EngineExtension",
    "Provenance",
    "ReviewStatus",
    "UnifiedConfidence",
    "UnifiedCoverageLedger",
    "UnifiedDifference",
    "UnifiedEvidence",
    "UnifiedLocation",
    "map_pdf_task_to_unified_result",
    "validate_unified_result",
    "FormatAdapter",
    "FormatDetectionError",
    "FormatDetectionResult",
    "FormatRegistry",
    "PdfFormatAdapter",
    "PlannedFormatSpec",
    "PLANNED_FUTURE_FORMATS",
    "get_default_format_registry",
    "CompareEnginePlugin",
    "EngineCapability",
    "EngineRegistry",
    "EngineRouteError",
    "EngineRouter",
    "EngineRouteResult",
    "ResourceProfile",
    "get_default_engine_registry",
    "CompareTaskStatus",
    "LEGAL_TASK_TRANSITIONS",
    "build_task_summary",
    "is_terminal_status",
    "normalize_task_status",
    "validate_transition",
]

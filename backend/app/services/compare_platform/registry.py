"""Engine Capability Declaration, Explicit Engine Registry, and Deterministic Router (Phase 1A).

Enforces:
- Explicit deterministic engine registration (no auto-magic scanning of unverified modules).
- Clean parameter validation before routing/execution.
- Resource profile classification (`HEAVY_ISOLATED_SUBPROCESS` for PDF, preparing
  `LIGHT_INLINE` / `MEDIUM_WORKER` for Phase 2-3).
- Zero fake/stub Phase 2-3 engine registrations.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class ResourceProfile(str, Enum):
    LIGHT_INLINE = "light_inline"
    MEDIUM_WORKER = "medium_worker"
    HEAVY_ISOLATED_SUBPROCESS = "heavy_isolated_subprocess"


class EngineRouteError(ValueError):
    """Structured error raised when no active engine matches or options are invalid."""

    def __init__(self, code: str, message: str, *, status_code: int = 400, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


@dataclass(frozen=True)
class EngineCapability:
    """Declarative capability metadata exposed via `GET /api/v1/compare/capabilities`."""

    engineId: str
    engineVersion: str
    displayName: str
    formatFamilies: tuple[str, ...]
    resourceProfile: str
    supportsAsync: bool = True
    supportsCancel: bool = True
    supportsReview: bool = True
    supportsVisualOverlay: bool = False
    supportsCoreFieldMatrix: bool = False
    allowedCompareModes: tuple[str, ...] = ("standard",)
    allowedDocumentTypes: tuple[str, ...] = ("auto",)
    protocolVersion: str = "unified-diff-protocol-v1.0"
    extraCapabilities: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        raw = asdict(self)
        raw["formatFamilies"] = list(self.formatFamilies)
        raw["allowedCompareModes"] = list(self.allowedCompareModes)
        raw["allowedDocumentTypes"] = list(self.allowedDocumentTypes)
        return raw


@dataclass(frozen=True)
class EngineRouteResult:
    engine: CompareEnginePlugin
    capability: EngineCapability
    validatedOptions: dict[str, Any]


class CompareEnginePlugin(ABC):
    """Unified contract for comparison engine adapters."""

    @abstractmethod
    def capability(self) -> EngineCapability:
        """Return immutable engine capability descriptor."""

    @abstractmethod
    def validate_options(self, options: dict[str, Any] | None = None) -> dict[str, Any]:
        """Validate and normalize engine-specific options; raise EngineRouteError on invalid values."""


class EngineRegistry:
    """Explicit registry mapping engine IDs and format families to active plugins."""

    def __init__(self) -> None:
        self._by_id: dict[str, CompareEnginePlugin] = {}
        self._by_format: dict[str, list[CompareEnginePlugin]] = {}

    def register(self, plugin: CompareEnginePlugin) -> None:
        cap = plugin.capability()
        eid = cap.engineId.strip()
        if not eid:
            raise ValueError("engineId must be non-empty")
        if eid in self._by_id:
            raise ValueError(f"engine already registered: {eid}")
        self._by_id[eid] = plugin
        for fmt in cap.formatFamilies:
            key = fmt.strip().lower()
            self._by_format.setdefault(key, []).append(plugin)

    def get_by_id(self, engine_id: str) -> CompareEnginePlugin | None:
        return self._by_id.get(engine_id.strip())

    def list_for_format(self, format_family: str) -> list[CompareEnginePlugin]:
        return list(self._by_format.get(format_family.strip().lower(), ()))

    def list_capabilities(self) -> list[dict[str, Any]]:
        return [plugin.capability().to_dict() for plugin in self._by_id.values()]

    def list_supported_formats(self) -> list[str]:
        return sorted(self._by_format.keys())


class EngineRouter:
    """Deterministic router selecting an active engine and validating options."""

    def __init__(self, registry: EngineRegistry) -> None:
        self.registry = registry

    def route(
        self,
        format_family: str,
        *,
        requested_engine_id: str | None = None,
        options: dict[str, Any] | None = None,
    ) -> EngineRouteResult:
        fmt = format_family.strip().lower()
        if requested_engine_id:
            plugin = self.registry.get_by_id(requested_engine_id)
            if plugin is None:
                raise EngineRouteError(
                    "engine_not_found",
                    f"未找到对比引擎：{requested_engine_id}",
                    status_code=400,
                    details={"requestedEngineId": requested_engine_id},
                )
            cap = plugin.capability()
            if fmt not in {f.lower() for f in cap.formatFamilies}:
                raise EngineRouteError(
                    "engine_format_incompatible",
                    f"引擎 {cap.engineId} 不支持格式 {fmt}",
                    status_code=400,
                    details={"engineId": cap.engineId, "formatFamily": fmt},
                )
            validated = plugin.validate_options(options)
            return EngineRouteResult(engine=plugin, capability=cap, validatedOptions=validated)

        candidates = self.registry.list_for_format(fmt)
        if not candidates:
            raise EngineRouteError(
                "unsupported_format",
                f"当前没有已启用的对比引擎支持格式：{fmt}",
                status_code=400,
                details={"formatFamily": fmt, "supportedFormats": self.registry.list_supported_formats()},
            )

        selected = candidates[0]
        cap = selected.capability()
        validated = selected.validate_options(options)
        return EngineRouteResult(engine=selected, capability=cap, validatedOptions=validated)


def get_default_engine_registry() -> EngineRegistry:
    """Return an EngineRegistry with all 6 active Phase 2-3 engines."""
    from app.services.compare_engines.code_engine import CodeCompareEnginePlugin
    from app.services.compare_engines.image_engine import ImageCompareEnginePlugin
    from app.services.compare_engines.markdown_engine import MarkdownCompareEnginePlugin
    from app.services.compare_engines.pdf_engine import PdfCompareEnginePlugin
    from app.services.compare_engines.structured_engine import StructuredDataCompareEnginePlugin
    from app.services.compare_engines.text_engine import TextCompareEnginePlugin

    registry = EngineRegistry()
    registry.register(PdfCompareEnginePlugin())
    registry.register(ImageCompareEnginePlugin())
    registry.register(TextCompareEnginePlugin())
    registry.register(MarkdownCompareEnginePlugin())
    registry.register(StructuredDataCompareEnginePlugin())
    registry.register(CodeCompareEnginePlugin())
    return registry

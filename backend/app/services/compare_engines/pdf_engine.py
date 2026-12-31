"""Lossless Thin Adapter for the Frozen PDF Comparison Engine (`engine-v3.1-recovery-rc1`).

Strict ADR-0001 invariants:
- ZERO modifications to `backend/app/services/pdf_compare/*` or
  `backend/app/services/execution_governance.py`.
- Reuses `pdf_compare_store` (`enqueue_task`, `run_task`, `get_task`,
  `cancel_task`, `set_review`) directly so subprocess isolation, warm workers,
  distributed task leases, timeouts, and Fail-Closed verdicts remain single-source.
- Produces `unified-diff-protocol-v1.0` via `map_pdf_task_to_unified_result()`
  with lossless `extensions.pdf` preservation.
"""

from __future__ import annotations

from typing import Any

from app.services.compare_platform.protocol import (
    UNIFIED_PROTOCOL_VERSION,
    ComparisonResult,
    map_pdf_task_to_unified_result,
)
from app.services.compare_platform.registry import (
    CompareEnginePlugin,
    EngineCapability,
    EngineRouteError,
    ResourceProfile,
)

PDF_ENGINE_ID = "pdf_v31"
ALLOWED_PDF_DOCUMENT_TYPES = ("auto", "generic_doc", "policy_contract", "product_manual")
ALLOWED_PDF_COMPARE_MODES = ("standard", "native_roi_fast", "strict_full_raster", "strict")
ALLOWED_PDF_VERIFICATION_MODES = ("tolerant", "strict")


def _resolve_pdf_engine_version() -> str:
    try:
        from app.services.engine_version import resolve_build_identity

        return str(resolve_build_identity().get("engineVersion") or "engine-v3.1-recovery-rc1")
    except Exception:
        return "engine-v3.1-recovery-rc1"


def _parse_bool_option(raw: Any) -> bool | None:
    if raw is None:
        return None
    if isinstance(raw, bool):
        return raw
    norm = str(raw).strip().lower()
    if not norm:
        return None
    if norm in {"1", "true", "yes", "on"}:
        return True
    if norm in {"0", "false", "no", "off"}:
        return False
    raise EngineRouteError(
        "invalid_parameters",
        f"布尔参数 llmEnabled 值无效：{raw!r}",
        status_code=400,
    )


class PdfCompareEnginePlugin(CompareEnginePlugin):
    """Thin lossless adapter delegating PDF tasks to `pdf_compare_store`."""

    def capability(self) -> EngineCapability:
        return EngineCapability(
            engineId=PDF_ENGINE_ID,
            engineVersion=_resolve_pdf_engine_version(),
            displayName="IntelliDiff 高精度 PDF 双版比对引擎 (v3.1)",
            formatFamilies=("pdf",),
            resourceProfile=ResourceProfile.HEAVY_ISOLATED_SUBPROCESS.value,
            supportsAsync=True,
            supportsCancel=True,
            supportsReview=True,
            supportsVisualOverlay=True,
            supportsCoreFieldMatrix=True,
            allowedCompareModes=ALLOWED_PDF_COMPARE_MODES,
            allowedDocumentTypes=ALLOWED_PDF_DOCUMENT_TYPES,
            protocolVersion=UNIFIED_PROTOCOL_VERSION,
            extraCapabilities={
                "channels": ["text", "table", "graphics", "visual", "ocr", "qr", "objects", "signature_sm2_sm3"],
                "failClosed": True,
                "subprocessIsolated": True,
                "documentPlugins": list(ALLOWED_PDF_DOCUMENT_TYPES),
                "compareModeNote": "visual audit mode is governed by server PDF_COMPARE_MODE env; per-request compareMode is recorded in task metadata for auditability",
            },
        )

    def validate_options(self, options: dict[str, Any] | None = None) -> dict[str, Any]:
        opts = dict(options or {})
        raw_doc_type = str(opts.get("documentType") or opts.get("document_type") or "auto").strip() or "auto"
        if raw_doc_type not in ALLOWED_PDF_DOCUMENT_TYPES:
            raise EngineRouteError(
                "invalid_parameters",
                f"documentType 必须为 {' / '.join(ALLOWED_PDF_DOCUMENT_TYPES)} 之一",
                status_code=400,
                details={"documentType": raw_doc_type, "allowed": list(ALLOWED_PDF_DOCUMENT_TYPES)},
            )

        raw_mode = str(opts.get("compareMode") or opts.get("compare_mode") or "standard").strip() or "standard"
        if raw_mode not in ALLOWED_PDF_COMPARE_MODES:
            raise EngineRouteError(
                "invalid_parameters",
                f"compareMode 必须为 {' / '.join(ALLOWED_PDF_COMPARE_MODES)} 之一",
                status_code=400,
                details={"compareMode": raw_mode, "allowed": list(ALLOWED_PDF_COMPARE_MODES)},
            )

        raw_llm = opts.get("llmEnabled") if "llmEnabled" in opts else opts.get("llm_enabled")
        llm_enabled = _parse_bool_option(raw_llm)

        raw_vmode = str(opts.get("verificationMode") or opts.get("verification_mode") or "").strip().lower()
        if not raw_vmode and raw_mode == "strict":
            raw_vmode = "strict"
        if raw_vmode and raw_vmode not in ALLOWED_PDF_VERIFICATION_MODES:
            raise EngineRouteError(
                "invalid_parameters",
                f"verificationMode 必须为 {' / '.join(ALLOWED_PDF_VERIFICATION_MODES)} 之一",
                status_code=400,
                details={"verificationMode": raw_vmode, "allowed": list(ALLOWED_PDF_VERIFICATION_MODES)},
            )
        raw_profile = str(opts.get("documentProfile") or opts.get("document_profile") or "").strip() or None
        if raw_profile is not None:
            from app.services.pdf_compare.strict_policy import validate_document_spec_profile

            try:
                raw_profile = validate_document_spec_profile(raw_profile).profile_id
            except ValueError as exc:
                raise EngineRouteError(
                    "invalid_parameters",
                    str(exc),
                    status_code=400,
                    details={"documentProfile": raw_profile},
                ) from exc

        return {
            "documentType": raw_doc_type,
            "compareMode": raw_mode,
            "llmEnabled": llm_enabled,
            "verificationMode": raw_vmode or None,
            "documentProfile": raw_profile,
        }

    def execute_sync(
        self,
        session: Any,
        settings: Any,
        *,
        baseline_name: str,
        target_name: str,
        baseline_bytes: bytes,
        target_bytes: bytes,
        options: dict[str, Any],
        operator: str = "",
    ) -> dict[str, Any]:
        from app.services.pdf_compare_store import run_task

        return run_task(
            session,
            settings,
            old_name=baseline_name,
            new_name=target_name,
            old_bytes=baseline_bytes,
            new_bytes=target_bytes,
            document_type=options.get("documentType"),
            llm_enabled=options.get("llmEnabled"),
            operator=operator,
            verification_mode=options.get("verificationMode"),
            document_profile=options.get("documentProfile"),
        )

    def execute_async(
        self,
        session: Any,
        engine: Any,
        settings: Any,
        *,
        baseline_name: str,
        target_name: str,
        baseline_bytes: bytes,
        target_bytes: bytes,
        options: dict[str, Any],
        operator: str = "",
    ) -> dict[str, Any]:
        from app.services.pdf_compare_store import enqueue_task

        return enqueue_task(
            session,
            engine,
            settings,
            old_name=baseline_name,
            new_name=target_name,
            old_bytes=baseline_bytes,
            new_bytes=target_bytes,
            document_type=options.get("documentType"),
            llm_enabled=options.get("llmEnabled"),
            operator=operator,
            verification_mode=options.get("verificationMode"),
            document_profile=options.get("documentProfile"),
        )

    def load_enriched_pdf_task(
        self,
        session: Any,
        source_task_id: str,
        *,
        include_full_evidence: bool = False,
        storage_base_dir: Any = None,
    ) -> dict[str, Any] | None:
        from app.api.v1.pdf_compare import _enrich_task_v31_response
        from app.services.pdf_compare_store import get_task

        raw = get_task(session, source_task_id)
        if raw is None:
            return None
        return _enrich_task_v31_response(
            raw,
            include_full_evidence=include_full_evidence,
            storage_base_dir=storage_base_dir,
        )

    def to_unified_result(
        self,
        pdf_task: dict[str, Any],
        *,
        unified_task_id: str | None = None,
        review_overrides: dict[str, Any] | None = None,
    ) -> ComparisonResult:
        return map_pdf_task_to_unified_result(
            pdf_task,
            unified_task_id=unified_task_id,
            review_overrides=review_overrides,
        )

    def review_diff(
        self,
        session: Any,
        source_task_id: str,
        diff_id: str,
        *,
        status: str,
        note: str,
    ) -> tuple[dict[str, Any], str, str]:
        from app.services.compare_platform.protocol import map_unified_review_status_to_pdf
        from app.services.pdf_compare_store import set_review
        from app.services.records import ApiError

        try:
            canonical_status, pdf_status = map_unified_review_status_to_pdf(status)
        except ValueError as exc:
            raise ApiError(400, "validation_error", str(exc)) from exc
        updated = set_review(session, source_task_id, diff_id, pdf_status, note)
        return updated, canonical_status, pdf_status

    def cancel_task(
        self,
        session: Any,
        source_task_id: str,
        *,
        operator: str = "",
        reason: str = "user_requested",
    ) -> tuple[dict[str, Any] | None, dict[str, Any]]:
        from app.services.pdf_compare_store import cancel_task_with_detail

        return cancel_task_with_detail(session, source_task_id, operator=operator, reason=reason)

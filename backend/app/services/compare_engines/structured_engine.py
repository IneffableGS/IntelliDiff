"""Unified Structured Data Comparison Engine (`structured_v1`) for JSON / XML / YAML / CSV.

Routes to specialized sub-engines based on file extension / content signature / explicit `subformat` option,
preventing cross-subformat confusion (e.g. comparing JSON directly against CSV) and returning canonical
`unified-diff-protocol-v1.0` results.
"""

from __future__ import annotations

import math
import time
from pathlib import PurePosixPath
from typing import Any, Callable

from app.services.compare_platform.cancellation import check_cancelled

from app.services.compare_engines.base_native import (
    NativeCompareEnginePlugin,
    build_artifact_meta,
    build_unified_result,
)
from app.services.compare_engines.csv_engine import compare_csv_bytes
from app.services.compare_engines.json_engine import compare_json_bytes
from app.services.compare_engines.text_common import MAX_TEXT_BYTES
from app.services.compare_engines.xml_engine import compare_xml_bytes
from app.services.compare_engines.yaml_engine import compare_yaml_bytes
from app.services.compare_platform.protocol import ComparisonResult
from app.services.compare_platform.registry import (
    EngineCapability,
    EngineRouteError,
    ResourceProfile,
)

ENGINE_ID = "structured_v1"
ENGINE_VERSION = "2.0.0"

ALLOWED_SUBFORMATS = ("auto", "json", "xml", "yaml", "csv")
ALLOWED_COMPARE_MODES = ("standard", "strict", "semantic")


def detect_structured_subformat(filename: str | None, data: bytes) -> str:
    """Deterministically detect subformat (`json` | `xml` | `yaml` | `csv`) from extension + content."""
    ext = PurePosixPath((filename or "").replace("\\", "/")).suffix.lower()
    if ext == ".json":
        return "json"
    if ext in {".xml", ".xsd", ".xsl", ".svg"}:
        return "xml"
    if ext in {".yaml", ".yml"}:
        return "yaml"
    if ext in {".csv", ".tsv"}:
        return "csv"

    head = data[:512].lstrip(b"\xef\xbb\xbf \t\r\n")
    if head.startswith((b"{", b"[")):
        return "json"
    if head.startswith((b"<?xml", b"<")):
        return "xml"
    if head.startswith(b"---") or b": " in head[:200]:
        return "yaml"
    return "csv"


class StructuredDataCompareEnginePlugin(NativeCompareEnginePlugin):
    """Production structured data comparison engine covering JSON, XML, YAML, and CSV/TSV."""

    def capability(self) -> EngineCapability:
        return EngineCapability(
            engineId=ENGINE_ID,
            engineVersion=ENGINE_VERSION,
            displayName="结构化数据专业对比引擎 (JSON / XML / YAML / CSV)",
            formatFamilies=("structured_data",),
            resourceProfile=ResourceProfile.LIGHT_INLINE.value,
            supportsAsync=True,
            supportsCancel=True,
            supportsReview=True,
            supportsVisualOverlay=False,
            supportsCoreFieldMatrix=False,
            allowedCompareModes=ALLOWED_COMPARE_MODES,
            allowedDocumentTypes=("auto", "json", "xml", "yaml", "csv"),
            extraCapabilities={
                "subformats": ["json", "xml", "yaml", "csv"],
                "xmlXxeProtected": True,
                "yamlSafeLoaderOnly": True,
                "csvPreservesLeadingZeros": True,
                "jsonDuplicateKeyDetection": True,
            },
        )

    def validate_options(self, options: dict[str, Any] | None = None) -> dict[str, Any]:
        opts = dict(options or {})
        mode = str(opts.get("compareMode") or "standard").strip().lower()
        if mode not in ALLOWED_COMPARE_MODES:
            raise EngineRouteError(
                "invalid_compare_mode",
                f"结构化数据引擎不支持的比对模式：{mode}（允许：{', '.join(ALLOWED_COMPARE_MODES)}）",
                status_code=400,
            )
        subformat = str(opts.get("subformat") or "auto").strip().lower()
        if subformat not in ALLOWED_SUBFORMATS:
            raise EngineRouteError(
                "invalid_option",
                f"结构化数据子格式无效：{subformat}（允许：{', '.join(ALLOWED_SUBFORMATS)}）",
                status_code=400,
            )
        array_match = str(opts.get("arrayMatchMode") or "positional").strip().lower()
        if array_match not in {"positional", "by_key", "unordered"}:
            raise EngineRouteError(
                "invalid_option",
                f"arrayMatchMode 无效：{array_match}（允许：positional / by_key / unordered）",
                status_code=400,
            )

        raw_pk = opts.get("primaryKey")
        if isinstance(raw_pk, (list, tuple)):
            pk_str = ",".join(str(x).strip() for x in raw_pk if str(x).strip())
        else:
            pk_str = str(raw_pk or "").strip()

        try:
            num_tol = float(opts.get("numericTolerance") or 0.0)
        except (TypeError, ValueError):
            raise EngineRouteError("invalid_option", "numericTolerance 必须为非负有限数值", status_code=400)
        if not math.isfinite(num_tol) or num_tol < 0.0:
            raise EngineRouteError("invalid_option", "numericTolerance 必须为非负有限数值", status_code=400)

        return {
            "compareMode": mode,
            "subformat": subformat,
            "ignoreKeyOrder": bool(opts.get("ignoreKeyOrder", mode != "strict")),
            "ignoreOrder": bool(opts.get("ignoreOrder", False)),
            "ignoreComments": bool(opts.get("ignoreComments", False)),
            "ignoreWhitespace": bool(opts.get("ignoreWhitespace", mode != "strict")),
            "ignoreColumnOrder": bool(opts.get("ignoreColumnOrder", False)),
            "trimWhitespace": bool(opts.get("trimWhitespace", False)),
            "hasHeader": bool(opts.get("hasHeader", True)),
            "delimiter": opts.get("delimiter"),
            "primaryKey": pk_str,
            "arrayMatchMode": array_match,
            "arrayKeyField": str(opts.get("arrayKeyField") or "id").strip(),
            "numericTolerance": num_tol,
        }

    def execute_native(
        self,
        *,
        baseline_name: str,
        target_name: str,
        baseline_bytes: bytes,
        target_bytes: bytes,
        options: dict[str, Any] | None = None,
        task_id: str | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> ComparisonResult:
        t0 = time.perf_counter()
        check_cancelled(cancel_check, stage="init")
        opts = self.validate_options(options)

        if len(baseline_bytes) > MAX_TEXT_BYTES or len(target_bytes) > MAX_TEXT_BYTES:
            raise EngineRouteError(
                "file_too_large",
                f"结构化数据文件超过单文件大小上限（{MAX_TEXT_BYTES // (1024 * 1024)} MiB）",
                status_code=413,
            )

        sub_override = opts["subformat"]
        if sub_override != "auto":
            subformat = sub_override
        else:
            sub_a = detect_structured_subformat(baseline_name, baseline_bytes)
            sub_b = detect_structured_subformat(target_name, target_bytes)
            if sub_a != sub_b:
                raise EngineRouteError(
                    "subformat_mismatch",
                    f"结构化数据子格式不一致：基准为 {sub_a.upper()}，目标为 {sub_b.upper()}，无法直接结构比对",
                    status_code=400,
                    details={"baselineSubformat": sub_a, "targetSubformat": sub_b},
                )
            subformat = sub_a

        check_cancelled(cancel_check, stage=f"subformat:{subformat}")

        if subformat == "json":
            sub_res = compare_json_bytes(
                baseline_bytes=baseline_bytes,
                target_bytes=target_bytes,
                options=opts,
                engine_id=ENGINE_ID,
                engine_version=ENGINE_VERSION,
            )
            mime = "application/json"
        elif subformat == "xml":
            sub_res = compare_xml_bytes(
                baseline_bytes=baseline_bytes,
                target_bytes=target_bytes,
                options=opts,
                engine_id=ENGINE_ID,
                engine_version=ENGINE_VERSION,
            )
            mime = "application/xml"
        elif subformat == "yaml":
            sub_res = compare_yaml_bytes(
                baseline_bytes=baseline_bytes,
                target_bytes=target_bytes,
                options=opts,
                engine_id=ENGINE_ID,
                engine_version=ENGINE_VERSION,
            )
            mime = "application/x-yaml"
        else:
            sub_res = compare_csv_bytes(
                baseline_bytes=baseline_bytes,
                target_bytes=target_bytes,
                options=opts,
                engine_id=ENGINE_ID,
                engine_version=ENGINE_VERSION,
            )
            mime = "text/csv"

        check_cancelled(cancel_check, stage="assemble")
        elapsed_ms = int((time.perf_counter() - t0) * 1000)

        return build_unified_result(
            task_id=task_id,
            format_family="structured_data",
            engine_id=ENGINE_ID,
            engine_version=ENGINE_VERSION,
            baseline_artifact=build_artifact_meta(baseline_name, baseline_bytes, mime=mime, extra={"subformat": subformat}),
            target_artifact=build_artifact_meta(target_name, target_bytes, mime=mime, extra={"subformat": subformat}),
            differences=sub_res["differences"],
            coverage=sub_res["coverage"],
            extension_payload={
                **sub_res["extensionPayload"],
                "options": opts,
            },
            detector_name=f"{subformat}_tree_diff",
            channel="structured_data",
            has_blocking_error=bool(sub_res.get("hasBlockingError")),
            requires_review=bool(sub_res.get("requiresReview")),
            error_message=str(sub_res.get("errorMessage") or ""),
            extra_summary={"subformat": subformat, "stats": sub_res["extensionPayload"].get("stats", {})},
            elapsed_ms=elapsed_ms,
        )

"""Governed PaddleX 3.8 API capability matrix, parameter allowlist & fingerprint binding (P1-2).

Strict invariants:
- Never assume unverified PaddleX Serving parameters are supported or safe by default.
- Only verified parameters (or explicitly contract-verified opt-ins) are emitted in HTTP payloads.
- Never silently disable layout detection on complex tables/full pages, and never lower
  `maxNewTokens` below safe bounds or mutate remote `generation_config.json`.
- Any change to active optional parameters deterministically alters `semantic_params_hash`
  and invalidates both contract verification fingerprints and persistent evidence caches.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Mapping

from app.services.document_ai.protocol import DocumentAIProfile

API_CAPABILITIES_VERSION = "paddlex-3.8-cap-v1"


@dataclass(frozen=True)
class ApiParameterSpec:
    name: str
    endpoint: str  # "/ocr" | "/layout-parsing" | "both"
    value_type: str  # "bool" | "int"
    default_value: Any
    verification_status: str  # "VERIFIED_SAFE" | "UNVERIFIED_CANDIDATE"
    min_value: int | None = None
    max_value: int | None = None
    eligible_scopes: tuple[str, ...] = ("full_page", "roi", "table_region", "single_line", "plain_text_block")
    safety_note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "endpoint": self.endpoint,
            "valueType": self.value_type,
            "defaultValue": self.default_value,
            "verificationStatus": self.verification_status,
            "minValue": self.min_value,
            "maxValue": self.max_value,
            "eligibleScopes": list(self.eligible_scopes),
            "safetyNote": self.safety_note,
        }


# Explicit PaddleX 3.8 candidate capability matrix.
# Unverified candidates are NEVER emitted unless explicitly listed in verified_capabilities.
PADDLEX_CAPABILITY_MATRIX: dict[str, ApiParameterSpec] = {
    "useDocOrientationClassify": ApiParameterSpec(
        name="useDocOrientationClassify",
        endpoint="both",
        value_type="bool",
        default_value=False,
        verification_status="VERIFIED_SAFE",
        safety_note="已在 PaddleX 3.8 Serving 基线契约验证；PDF 已通过 PyMuPDF 纠正旋转，默认关闭。",
    ),
    "useDocUnwarping": ApiParameterSpec(
        name="useDocUnwarping",
        endpoint="both",
        value_type="bool",
        default_value=False,
        verification_status="VERIFIED_SAFE",
        safety_note="已在 PaddleX 3.8 Serving 基线契约验证；关闭可避免不必要的曲面矫正耗时。",
    ),
    "useTextlineOrientation": ApiParameterSpec(
        name="useTextlineOrientation",
        endpoint="/ocr",
        value_type="bool",
        default_value=False,
        verification_status="VERIFIED_SAFE",
        safety_note="仅用于 /ocr（PP-OCRv5）；PDF 页面旋转已提前矫正，默认关闭。",
    ),
    "returnMarkdownImages": ApiParameterSpec(
        name="returnMarkdownImages",
        endpoint="/layout-parsing",
        value_type="bool",
        default_value=False,
        verification_status="VERIFIED_SAFE",
        safety_note="仅用于 /layout-parsing（VL）；关闭可避免返回冗余内嵌图片 Base64。",
    ),
    "useLayoutDetection": ApiParameterSpec(
        name="useLayoutDetection",
        endpoint="/layout-parsing",
        value_type="bool",
        default_value=None,
        verification_status="UNVERIFIED_CANDIDATE",
        eligible_scopes=("single_line", "plain_text_block"),
        safety_note=(
            "待内网真实 PaddleX 3.8 服务契约验证；仅在已可靠定位的单一文本行/纯文本块 ROI 才允许评估关闭，"
            "复杂表格、合并单元格及整页严禁关闭版面检测。"
        ),
    ),
    "minPixels": ApiParameterSpec(
        name="minPixels",
        endpoint="/layout-parsing",
        value_type="int",
        default_value=None,
        verification_status="UNVERIFIED_CANDIDATE",
        min_value=16_384,
        max_value=1_000_000,
        safety_note="待内网实测验证；视觉 Token 下限参数，须防止过低导致小数点与细字丢失。",
    ),
    "maxPixels": ApiParameterSpec(
        name="maxPixels",
        endpoint="/layout-parsing",
        value_type="int",
        default_value=None,
        verification_status="UNVERIFIED_CANDIDATE",
        min_value=65_536,
        max_value=4_000_000,
        safety_note="待内网实测验证；视觉 Token 上限参数，严禁低于安全阈值导致模糊截断。",
    ),
    "maxNewTokens": ApiParameterSpec(
        name="maxNewTokens",
        endpoint="/layout-parsing",
        value_type="int",
        default_value=None,
        verification_status="UNVERIFIED_CANDIDATE",
        min_value=512,
        max_value=8192,
        eligible_scopes=("single_line", "plain_text_block", "roi"),
        safety_note=(
            "待内网实测验证；严禁未经验证擅自调低生成上限导致表格或条款截断，也不得修改远端 generation_config.json。"
        ),
    ),
}


def get_capability_matrix_snapshot(
    verified_optional_params: tuple[str, ...] = (),
) -> dict[str, Any]:
    verified_set = {p.strip() for p in verified_optional_params if p.strip()}
    items: list[dict[str, Any]] = []
    for spec in PADDLEX_CAPABILITY_MATRIX.values():
        entry = spec.to_dict()
        entry["effectiveVerified"] = (
            spec.verification_status == "VERIFIED_SAFE" or spec.name in verified_set
        )
        items.append(entry)
    return {
        "capabilitiesVersion": API_CAPABILITIES_VERSION,
        "verifiedOptionalParams": sorted(verified_set),
        "parameters": items,
    }


def _validate_param_value(spec: ApiParameterSpec, value: Any) -> Any:
    if spec.value_type == "bool":
        if not isinstance(value, bool):
            raise ValueError(f"参数 {spec.name} 必须为布尔类型，收到 {type(value).__name__}")
        return value
    if spec.value_type == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"参数 {spec.name} 必须为整数类型，收到 {type(value).__name__}")
        if spec.min_value is not None and value < spec.min_value:
            raise ValueError(f"参数 {spec.name}={value} 低于安全下限 {spec.min_value}")
        if spec.max_value is not None and value > spec.max_value:
            raise ValueError(f"参数 {spec.name}={value} 超过安全上限 {spec.max_value}")
        return value
    raise ValueError(f"不支持的参数类型：{spec.value_type}")


def build_validated_request_params(
    *,
    profile: DocumentAIProfile,
    coverage_scope: str = "full_page",
    verified_optional_params: tuple[str, ...] = (),
    requested_overrides: Mapping[str, Any] | None = None,
    allow_skip_layout_on_single_element: bool = False,
) -> dict[str, Any]:
    """Construct allowlisted semantic parameters for PaddleX `/ocr` or `/layout-parsing`.

    Unverified parameters are strictly ignored unless explicitly declared in
    `verified_optional_params`. Complex tables and full pages NEVER disable
    `useLayoutDetection`.
    """
    endpoint = "/ocr" if profile == DocumentAIProfile.LIGHTWEIGHT else "/layout-parsing"
    scope = str(coverage_scope or "full_page").strip().lower()
    verified_set = {p.strip() for p in verified_optional_params if p.strip()}

    if profile == DocumentAIProfile.LIGHTWEIGHT:
        params: dict[str, Any] = {
            "useDocOrientationClassify": False,
            "useDocUnwarping": False,
            "useTextlineOrientation": False,
        }
    else:
        params = {
            "useDocOrientationClassify": False,
            "useDocUnwarping": False,
            "returnMarkdownImages": False,
        }

    # Optional skip of layout detection ONLY for verified single-line / plain-text-block ROI
    if (
        endpoint == "/layout-parsing"
        and allow_skip_layout_on_single_element
        and "useLayoutDetection" in verified_set
        and scope in {"single_line", "plain_text_block"}
    ):
        params["useLayoutDetection"] = False

    if requested_overrides:
        for raw_key, raw_val in requested_overrides.items():
            key = str(raw_key).strip()
            if raw_val is None:
                continue
            spec = PADDLEX_CAPABILITY_MATRIX.get(key)
            if spec is None:
                raise ValueError(f"参数 {key} 不在 Paddle API 白名单中，已拒绝")
            if spec.endpoint not in {"both", endpoint}:
                continue
            is_verified = spec.verification_status == "VERIFIED_SAFE" or key in verified_set
            if not is_verified:
                # Fail-Closed: ignore unverified candidates rather than sending unvalidated flags
                continue
            if scope not in spec.eligible_scopes:
                # Safety guard: e.g., never disable useLayoutDetection on table_region or full_page
                continue
            validated = _validate_param_value(spec, raw_val)
            if key == "useLayoutDetection" and validated is False and scope not in {"single_line", "plain_text_block"}:
                continue
            params[key] = validated

    return params


def compute_semantic_params_hash(
    *,
    profile: DocumentAIProfile,
    params: Mapping[str, Any],
) -> str:
    canonical = {
        "capabilitiesVersion": API_CAPABILITIES_VERSION,
        "profile": profile.value,
        "params": dict(params),
    }
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]

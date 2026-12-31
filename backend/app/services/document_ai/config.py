"""Configuration loader, real contract-fingerprint binding & persistent state directory governance.

P1-1 & P1-2 guarantees:
- Real contract fingerprint binds: provider, profile, model_version, request_schema_hash,
  response_schema_hash, field_mapping_version, coordinate_spec, sample_sha256, verification_record_id.
- NEVER falls back to `/tmp` when the configured persistent state directory is unavailable;
  marks state store unavailable (Fail-Closed for external Document AI, zero impact on deterministic PDF compare).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from app.services.document_ai.protocol import DocumentAIMode, DocumentAIProfile

logger = logging.getLogger(__name__)

CONTRACT_SCHEMA_VERSION = "paddlex-serving-v2"
FIELD_MAPPING_VERSION = "intellidiff-docai-map-v1"
COORDINATE_SPEC = "pixel_xyxy_top_left_v1"

REQUEST_SCHEMAS: dict[str, dict[str, Any]] = {
    "lightweight": {
        "route": "/ocr",
        "requiredFields": ["file", "fileType"],
        "fixedFlags": {
            "useDocOrientationClassify": False,
            "useDocUnwarping": False,
            "useTextlineOrientation": False,
        },
        "transport": "base64_only_no_url",
    },
    "vl": {
        "route": "/layout-parsing",
        "requiredFields": ["file", "fileType", "returnMarkdownImages"],
        "fixedFlags": {
            "useDocOrientationClassify": False,
            "useDocUnwarping": False,
            "returnMarkdownImages": False,
        },
        "transport": "base64_only_no_url",
    },
}

RESPONSE_SCHEMAS: dict[str, dict[str, Any]] = {
    "lightweight": {
        "envelope": ["errorCode", "result.ocrResults[].prunedResult"],
        "fields": ["rec_texts", "rec_scores", "rec_boxes", "rec_polys"],
    },
    "vl": {
        "envelope": ["errorCode", "result.layoutParsingResults[]"],
        "fields": ["markdown.text", "prunedResult.parsing_res_list", "prunedResult.table_res_list"],
    },
}


def _sha256_canonical(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def compute_contract_fingerprint(
    *,
    provider: str,
    profile: str,
    model_version: str,
    sample_sha256: str = "",
    verification_record_id: str = "",
    request_schema_hash: str = "",
    response_schema_hash: str = "",
    verified_optional_params: tuple[str, ...] = (),
) -> str:
    prof = profile.strip().lower()
    if request_schema_hash.strip():
        req_h = request_schema_hash.strip()
    else:
        base_req = dict(REQUEST_SCHEMAS.get(prof, {}))
        opt_clean = sorted({str(p).strip() for p in verified_optional_params if str(p).strip()})
        if opt_clean:
            base_req["verifiedOptionalParams"] = opt_clean
        req_h = _sha256_canonical(base_req)
    resp_h = response_schema_hash.strip() or _sha256_canonical(RESPONSE_SCHEMAS.get(prof, {}))
    payload = {
        "schemaVersion": CONTRACT_SCHEMA_VERSION,
        "provider": provider.strip().lower(),
        "profile": prof,
        "modelVersion": model_version.strip(),
        "requestSchemaHash": req_h,
        "responseSchemaHash": resp_h,
        "fieldMappingVersion": FIELD_MAPPING_VERSION,
        "coordinateSpec": COORDINATE_SPEC,
        "sampleSha256": sample_sha256.strip().lower(),
        "verificationRecordId": verification_record_id.strip(),
    }
    return _sha256_canonical(payload)


def _parse_bool(raw: Any, default: bool = False) -> bool:
    if isinstance(raw, bool):
        return raw
    if raw is None:
        return default
    text = str(raw).strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off", ""}:
        return False
    return default


def _parse_int(raw: Any, default: int, *, lo: int, hi: int) -> int:
    try:
        val = int(str(raw).strip())
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, val))


def _parse_float(raw: Any, default: float, *, lo: float, hi: float) -> float:
    try:
        val = float(str(raw).strip())
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, val))


def _parse_mode(raw: Any, *, enabled: bool) -> DocumentAIMode:
    if not enabled:
        return DocumentAIMode.OFF
    text = str(raw or "shadow").strip().lower()
    if text == "assist":
        return DocumentAIMode.ASSIST
    if text == "shadow":
        return DocumentAIMode.SHADOW
    return DocumentAIMode.OFF


def _parse_profile(raw: Any) -> DocumentAIProfile:
    text = str(raw or "lightweight").strip().lower()
    if text == "vl":
        return DocumentAIProfile.VL
    return DocumentAIProfile.LIGHTWEIGHT


def _parse_hosts(raw: Any) -> tuple[str, ...]:
    if not raw:
        return ()
    if isinstance(raw, (list, tuple, set)):
        items = [str(x).strip().lower() for x in raw if str(x).strip()]
    else:
        items = [part.strip().lower() for part in str(raw).split(",") if part.strip()]
    return tuple(dict.fromkeys(items))


def _default_persistent_state_file_path() -> str:
    repo_root = Path(__file__).resolve().parents[4]
    return str(repo_root / ".data" / "document_ai" / "runtime_state.json")


def _load_dotenv_fallback() -> dict[str, str]:
    """Read repo `.env` and `backend/.env` as lower-priority defaults behind `os.environ`.

    Mirrors `backend/app/core/config.py` (`_ENV_FILE = None if "pytest" in sys.modules else ...`)
    so direct `uvicorn app.main:app` startup loads `DOCUMENT_AI_*` reliably without affecting pytest.
    """
    if "pytest" in sys.modules:
        return {}
    repo_root = Path(__file__).resolve().parents[4]
    merged: dict[str, str] = {}
    for env_path in (repo_root / ".env", repo_root / "backend" / ".env"):
        if not env_path.is_file():
            continue
        try:
            text = env_path.read_text(encoding="utf-8-sig")
        except OSError:
            continue
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            if "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            if not key.startswith("DOCUMENT_AI_"):
                continue
            val = val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in {"'", '"'}:
                val = val[1:-1]
            else:
                # Strip inline comment on unquoted value
                val = val.split(" #", 1)[0].strip()
            merged[key] = val
    return merged


@dataclass(frozen=True)
class DocumentAIConfig:
    enabled: bool = False
    mode: DocumentAIMode = DocumentAIMode.OFF
    provider: str = "paddleocr_vl"
    base_url: str = ""
    allowed_hosts: tuple[str, ...] = ()
    auth_token: str = ""
    auth_header: str = "Authorization"
    profile: DocumentAIProfile = DocumentAIProfile.LIGHTWEIGHT
    model_version: str = "paddleocr-vl-1.8-offline"
    verify_ssl: bool = True
    ca_bundle: str = ""
    bypass_proxy: bool = True

    connect_timeout_seconds: float = 5.0
    write_timeout_seconds: float = 30.0
    pool_timeout_seconds: float = 10.0
    health_timeout_seconds: float = 5.0
    health_probe_min_interval_seconds: float = 3.0
    queue_timeout_seconds: float = 10.0
    lightweight_timeout_seconds: float = 30.0
    vl_timeout_seconds: float = 180.0
    # DEPRECATED (DEF-09): Retained solely for constructor compatibility. Timeout protection uses
    # Fail-Closed `remoteBusyUncertain` + audited admin `ack-idle`, never fixed-time auto-unlock.
    post_timeout_cooldown_seconds: float = 45.0
    deprecated_config_warnings: tuple[str, ...] = ()

    # DEF-07: Production concurrency is strictly capped at 1 until real capacity validation completes.
    max_concurrency: int = 1
    requested_max_concurrency: int = 1
    concurrency_clamped_warning: str = ""
    sync_total_budget_seconds: float = 45.0
    queue_maxsize: int = 4
    state_file_path: str = ""
    lock_file_path: str = ""
    batch_allowed: bool = False
    vl_allowed_in_sync: bool = False
    auto_trigger_on_pdf_complete: bool = False
    max_pages_per_task: int = 3
    max_image_pixels: int = 4_000_000
    max_payload_bytes: int = 8 * 1024 * 1024
    max_response_bytes: int = 8 * 1024 * 1024

    cb_failure_threshold: int = 3
    cb_recovery_seconds: float = 120.0
    cache_enabled: bool = True
    cache_ttl_seconds: int = 86400
    cache_max_entries: int = 256

    # Performance Optimization V2 controls (all backward-compatible & reversible via perf_opt_enabled=False)
    perf_opt_enabled: bool = True
    roi_enabled: bool = True
    max_rois_per_page: int = 4
    max_roi_area_ratio: float = 0.65
    max_calls_per_task: int = 6
    adaptive_dpi_enabled: bool = True
    base_dpi: int = 150
    max_task_extra_budget_ms: float = 0.0
    vl_diagnostic_timeout_seconds: float = 1800.0
    persistent_cache_enabled: bool = True
    cache_db_path: str = ""
    cache_l2_max_entries: int = 4096
    cache_max_disk_mb: int = 128
    single_flight_enabled: bool = True
    single_flight_wait_timeout_seconds: float = 240.0
    verified_optional_params: tuple[str, ...] = ()
    allow_skip_layout_on_single_element: bool = False
    # V3.1 live-chain toggles (gated under perf_opt_enabled; independently toggleable for Shadow/rollback)
    visual_prescreen_enabled: bool = True
    profile_prior_enabled: bool = True
    model_weight_fingerprint: str = ""
    layout_model_fingerprint: str = ""

    contract_verified: bool = False
    contract_verified_profile: str = ""
    contract_verified_model_version: str = ""
    contract_verified_sample_sha256: str = ""
    contract_verified_record_id: str = ""
    contract_verified_fingerprint: str = ""
    contract_verified_at: str = ""

    def __post_init__(self) -> None:
        req_c = max(1, int(self.requested_max_concurrency if self.requested_max_concurrency > 1 else self.max_concurrency))
        if int(self.max_concurrency) > 1:
            object.__setattr__(self, "requested_max_concurrency", req_c)
            object.__setattr__(self, "max_concurrency", 1)
            msg = (
                f"DOCUMENT_AI_MAX_CONCURRENCY={req_c} 已按单并发治理策略显式降级为 1"
                "（真实内网容量验收完成前禁止开放 >1 并发推理）"
            )
            object.__setattr__(self, "concurrency_clamped_warning", msg)
            logger.warning(msg)

    @property
    def resolved_state_file_path(self) -> str:
        if self.state_file_path.strip():
            return self.state_file_path.strip()
        if self.lock_file_path.strip():
            return str(Path(self.lock_file_path.strip()).with_suffix(".state.json"))
        return _default_persistent_state_file_path()

    @property
    def resolved_cache_db_path(self) -> str:
        if self.cache_db_path.strip():
            return self.cache_db_path.strip()
        return str(Path(self.resolved_state_file_path).with_name("evidence_cache.sqlite3"))

    @property
    def expected_contract_fingerprint(self) -> str:
        return compute_contract_fingerprint(
            provider=self.provider,
            profile=self.profile.value,
            model_version=self.model_version,
            sample_sha256=self.contract_verified_sample_sha256,
            verification_record_id=self.contract_verified_record_id,
            verified_optional_params=self.verified_optional_params,
        )

    def contract_verification_status(self) -> tuple[bool, str]:
        if not self.contract_verified:
            return False, "未完成真实内网接口契约验收（DOCUMENT_AI_CONTRACT_VERIFIED=false）"
        if self.contract_verified_profile.strip().lower() != self.profile.value:
            return (
                False,
                f"契约验收档位不匹配：已验收={self.contract_verified_profile or '空'}，当前={self.profile.value}",
            )
        if self.contract_verified_model_version.strip() != self.model_version.strip():
            return (
                False,
                f"契约验收模型版本不匹配：已验收={self.contract_verified_model_version or '空'}，当前={self.model_version}",
            )
        if len(self.contract_verified_sample_sha256.strip()) < 16:
            return False, "缺少真实内网验证样本 SHA-256（DOCUMENT_AI_CONTRACT_VERIFIED_SAMPLE_SHA256）"
        if not self.contract_verified_record_id.strip():
            return False, "缺少真实内网验收记录编号（DOCUMENT_AI_CONTRACT_VERIFIED_RECORD_ID）"
        expected_fp = self.expected_contract_fingerprint
        if self.contract_verified_fingerprint.strip() != expected_fp:
            return (
                False,
                f"接口契约指纹不匹配：已验收={self.contract_verified_fingerprint or '空'}，当前预期={expected_fp}",
            )
        return True, "verified"

    @property
    def effective_mode(self) -> DocumentAIMode:
        if not self.enabled:
            return DocumentAIMode.OFF
        if self.mode == DocumentAIMode.ASSIST:
            verified, _reason = self.contract_verification_status()
            if not verified:
                return DocumentAIMode.SHADOW
        return self.mode

    @property
    def configured(self) -> bool:
        return bool(self.base_url.strip())

    def inference_timeout_for(self, profile: DocumentAIProfile, *, diagnostic_long_run: bool = False) -> float:
        if profile == DocumentAIProfile.VL:
            if diagnostic_long_run:
                return max(self.vl_timeout_seconds, self.vl_diagnostic_timeout_seconds)
            return self.vl_timeout_seconds
        return self.lightweight_timeout_seconds

    @property
    def config_hash(self) -> str:
        payload = {
            "provider": self.provider,
            "profile": self.profile.value,
            "modelVersion": self.model_version,
            "maxImagePixels": self.max_image_pixels,
            "contractFingerprint": self.expected_contract_fingerprint,
        }
        return _sha256_canonical(payload)

    def to_public_dict(self) -> dict[str, Any]:
        c_ok, c_reason = self.contract_verification_status()
        return {
            "enabled": self.enabled,
            "configuredMode": self.mode.value,
            "mode": self.effective_mode.value,
            "modeDowngradedToShadow": bool(self.enabled and self.mode == DocumentAIMode.ASSIST and not c_ok),
            "provider": self.provider,
            "configured": self.configured,
            "baseUrlConfigured": self.configured,
            "allowedHostsConfigured": len(self.allowed_hosts) > 0,
            "authConfigured": bool(self.auth_token.strip()),
            "profile": self.profile.value,
            "modelVersion": self.model_version,
            "batchAllowed": self.batch_allowed,
            "vlAllowedInSync": self.vl_allowed_in_sync,
            "autoTriggerOnPdfComplete": self.auto_trigger_on_pdf_complete,
            "maxConcurrency": self.max_concurrency,
            "requestedMaxConcurrency": self.requested_max_concurrency,
            "concurrencyClampedWarning": self.concurrency_clamped_warning,
            "deprecatedConfigWarnings": list(self.deprecated_config_warnings),
            "connectTimeoutSeconds": self.connect_timeout_seconds,
            "writeTimeoutSeconds": self.write_timeout_seconds,
            "poolTimeoutSeconds": self.pool_timeout_seconds,
            "syncTotalBudgetSeconds": self.sync_total_budget_seconds,
            "queueMaxsize": self.queue_maxsize,
            "maxPagesPerTask": self.max_pages_per_task,
            "maxImagePixels": self.max_image_pixels,
            "maxPayloadBytes": self.max_payload_bytes,
            "maxResponseBytes": self.max_response_bytes,
            "healthTimeoutSeconds": self.health_timeout_seconds,
            "healthProbeMinIntervalSeconds": self.health_probe_min_interval_seconds,
            "queueTimeoutSeconds": self.queue_timeout_seconds,
            "lightweightTimeoutSeconds": self.lightweight_timeout_seconds,
            "vlTimeoutSeconds": self.vl_timeout_seconds,
            "cbFailureThreshold": self.cb_failure_threshold,
            "cbRecoverySeconds": self.cb_recovery_seconds,
            "cacheEnabled": self.cache_enabled,
            "cacheTtlSeconds": self.cache_ttl_seconds,
            "cacheMaxEntries": self.cache_max_entries,
            "perfOptEnabled": self.perf_opt_enabled,
            "roiEnabled": self.roi_enabled,
            "maxRoisPerPage": self.max_rois_per_page,
            "maxRoiAreaRatio": self.max_roi_area_ratio,
            "maxCallsPerTask": self.max_calls_per_task,
            "adaptiveDpiEnabled": self.adaptive_dpi_enabled,
            "baseDpi": self.base_dpi,
            "maxTaskExtraBudgetMs": self.max_task_extra_budget_ms,
            "vlDiagnosticTimeoutSeconds": self.vl_diagnostic_timeout_seconds,
            "persistentCacheEnabled": self.persistent_cache_enabled,
            "cacheL2MaxEntries": self.cache_l2_max_entries,
            "cacheMaxDiskMb": self.cache_max_disk_mb,
            "singleFlightEnabled": self.single_flight_enabled,
            "singleFlightWaitTimeoutSeconds": self.single_flight_wait_timeout_seconds,
            "verifiedOptionalParams": list(self.verified_optional_params),
            "allowSkipLayoutOnSingleElement": self.allow_skip_layout_on_single_element,
            "visualPrescreenEnabled": self.visual_prescreen_enabled,
            "profilePriorEnabled": self.profile_prior_enabled,
            "modelWeightFingerprint": self.model_weight_fingerprint,
            "layoutModelFingerprint": self.layout_model_fingerprint,
            "configHash": self.config_hash,
            "contractVerification": {
                "verified": c_ok,
                "reason": c_reason,
                "expectedFingerprint": self.expected_contract_fingerprint,
                "fieldMappingVersion": FIELD_MAPPING_VERSION,
                "coordinateSpec": COORDINATE_SPEC,
                "verifiedProfile": self.contract_verified_profile,
                "verifiedModelVersion": self.contract_verified_model_version,
                "verifiedSampleSha256": self.contract_verified_sample_sha256,
                "verifiedRecordId": self.contract_verified_record_id,
                "verifiedFingerprint": self.contract_verified_fingerprint,
                "verifiedAt": self.contract_verified_at,
            },
        }

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "DocumentAIConfig":
        if env is not None:
            src: Mapping[str, str] = env
        else:
            fallback = _load_dotenv_fallback()
            if fallback:
                merged = dict(fallback)
                merged.update(os.environ)
                src = merged
            else:
                src = os.environ
        enabled = _parse_bool(src.get("DOCUMENT_AI_ENABLED"), default=False)
        mode = _parse_mode(src.get("DOCUMENT_AI_MODE"), enabled=enabled)
        profile = _parse_profile(src.get("DOCUMENT_AI_PROFILE"))
        base_url = str(src.get("DOCUMENT_AI_BASE_URL") or "").strip().rstrip("/")
        raw_mc = _parse_int(src.get("DOCUMENT_AI_MAX_CONCURRENCY"), 1, lo=1, hi=16)
        dep_warnings: list[str] = []
        if str(src.get("DOCUMENT_AI_POST_TIMEOUT_COOLDOWN_SEC") or "").strip():
            w = (
                "DOCUMENT_AI_POST_TIMEOUT_COOLDOWN_SEC 已废弃且不会自动解除远端忙碌保护（DEF-09）；"
                "超时保护统一采用 Fail-Closed remoteBusyUncertain + 管理员 ack-idle 审计解除。"
            )
            dep_warnings.append(w)
            logger.warning(w)
        return cls(
            enabled=enabled,
            mode=mode,
            provider=str(src.get("DOCUMENT_AI_PROVIDER") or "paddleocr_vl").strip().lower(),
            base_url=base_url,
            allowed_hosts=_parse_hosts(src.get("DOCUMENT_AI_ALLOWED_HOSTS")),
            auth_token=str(src.get("DOCUMENT_AI_AUTH_TOKEN") or "").strip(),
            auth_header=str(src.get("DOCUMENT_AI_AUTH_HEADER") or "Authorization").strip() or "Authorization",
            profile=profile,
            model_version=str(src.get("DOCUMENT_AI_MODEL_VERSION") or "paddleocr-vl-1.8-offline").strip(),
            verify_ssl=_parse_bool(src.get("DOCUMENT_AI_VERIFY_SSL"), default=True),
            ca_bundle=str(src.get("DOCUMENT_AI_CA_BUNDLE") or "").strip(),
            bypass_proxy=_parse_bool(src.get("DOCUMENT_AI_BYPASS_PROXY"), default=True),
            connect_timeout_seconds=_parse_float(
                src.get("DOCUMENT_AI_CONNECT_TIMEOUT_SEC"), 5.0, lo=0.5, hi=30.0
            ),
            write_timeout_seconds=_parse_float(
                src.get("DOCUMENT_AI_WRITE_TIMEOUT_SEC"), 30.0, lo=1.0, hi=120.0
            ),
            pool_timeout_seconds=_parse_float(
                src.get("DOCUMENT_AI_POOL_TIMEOUT_SEC"), 10.0, lo=0.5, hi=60.0
            ),
            health_timeout_seconds=_parse_float(src.get("DOCUMENT_AI_HEALTH_TIMEOUT_SEC"), 5.0, lo=1.0, hi=30.0),
            health_probe_min_interval_seconds=_parse_float(
                src.get("DOCUMENT_AI_HEALTH_PROBE_MIN_INTERVAL_SEC"), 3.0, lo=0.0, hi=60.0
            ),
            queue_timeout_seconds=_parse_float(src.get("DOCUMENT_AI_QUEUE_TIMEOUT_SEC"), 10.0, lo=0.1, hi=120.0),
            lightweight_timeout_seconds=_parse_float(
                src.get("DOCUMENT_AI_LIGHTWEIGHT_TIMEOUT_SEC"), 30.0, lo=1.0, hi=300.0
            ),
            vl_timeout_seconds=_parse_float(src.get("DOCUMENT_AI_VL_TIMEOUT_SEC"), 180.0, lo=1.0, hi=1800.0),
            post_timeout_cooldown_seconds=_parse_float(
                src.get("DOCUMENT_AI_POST_TIMEOUT_SEC", src.get("DOCUMENT_AI_POST_TIMEOUT_COOLDOWN_SEC")),
                45.0,
                lo=0.0,
                hi=600.0,
            ),
            deprecated_config_warnings=tuple(dep_warnings),
            max_concurrency=raw_mc,
            requested_max_concurrency=raw_mc,
            sync_total_budget_seconds=_parse_float(
                src.get("DOCUMENT_AI_SYNC_TOTAL_BUDGET_SEC"), 45.0, lo=5.0, hi=55.0
            ),
            queue_maxsize=_parse_int(src.get("DOCUMENT_AI_QUEUE_MAXSIZE"), 4, lo=0, hi=32),
            state_file_path=str(src.get("DOCUMENT_AI_STATE_FILE") or "").strip(),
            lock_file_path=str(src.get("DOCUMENT_AI_LOCK_FILE") or "").strip(),
            batch_allowed=_parse_bool(src.get("DOCUMENT_AI_BATCH_ALLOWED"), default=False),
            vl_allowed_in_sync=_parse_bool(src.get("DOCUMENT_AI_VL_ALLOWED_IN_SYNC"), default=False),
            auto_trigger_on_pdf_complete=_parse_bool(
                src.get("DOCUMENT_AI_AUTO_TRIGGER_ON_PDF_COMPLETE"), default=False
            ),
            max_pages_per_task=_parse_int(src.get("DOCUMENT_AI_MAX_PAGES_PER_TASK"), 3, lo=0, hi=20),
            max_image_pixels=_parse_int(
                src.get("DOCUMENT_AI_MAX_IMAGE_PIXELS"), 4_000_000, lo=100_000, hi=20_000_000
            ),
            max_payload_bytes=_parse_int(
                src.get("DOCUMENT_AI_MAX_PAYLOAD_BYTES"), 8 * 1024 * 1024, lo=65_536, hi=32 * 1024 * 1024
            ),
            max_response_bytes=_parse_int(
                src.get("DOCUMENT_AI_MAX_RESPONSE_BYTES"), 8 * 1024 * 1024, lo=65_536, hi=32 * 1024 * 1024
            ),
            cb_failure_threshold=_parse_int(src.get("DOCUMENT_AI_CB_FAILURE_THRESHOLD"), 3, lo=1, hi=20),
            cb_recovery_seconds=_parse_float(src.get("DOCUMENT_AI_CB_RECOVERY_SEC"), 120.0, lo=5.0, hi=3600.0),
            cache_enabled=_parse_bool(src.get("DOCUMENT_AI_CACHE_ENABLED"), default=True),
            cache_ttl_seconds=_parse_int(src.get("DOCUMENT_AI_CACHE_TTL_SEC"), 86400, lo=60, hi=604800),
            cache_max_entries=_parse_int(src.get("DOCUMENT_AI_CACHE_MAX_ENTRIES"), 256, lo=8, hi=4096),
            perf_opt_enabled=_parse_bool(src.get("DOCUMENT_AI_PERF_OPT_ENABLED"), default=True),
            roi_enabled=_parse_bool(src.get("DOCUMENT_AI_ROI_ENABLED"), default=True),
            max_rois_per_page=_parse_int(src.get("DOCUMENT_AI_MAX_ROIS_PER_PAGE"), 4, lo=1, hi=12),
            max_roi_area_ratio=_parse_float(src.get("DOCUMENT_AI_MAX_ROI_AREA_RATIO"), 0.65, lo=0.2, hi=0.95),
            max_calls_per_task=_parse_int(src.get("DOCUMENT_AI_MAX_CALLS_PER_TASK"), 6, lo=1, hi=40),
            adaptive_dpi_enabled=_parse_bool(src.get("DOCUMENT_AI_ADAPTIVE_DPI_ENABLED"), default=True),
            base_dpi=_parse_int(src.get("DOCUMENT_AI_BASE_DPI"), 150, lo=120, hi=300),
            max_task_extra_budget_ms=_parse_float(src.get("DOCUMENT_AI_MAX_TASK_EXTRA_BUDGET_MS"), 0.0, lo=0.0, hi=7_200_000.0),
            vl_diagnostic_timeout_seconds=_parse_float(
                src.get("DOCUMENT_AI_VL_DIAGNOSTIC_TIMEOUT_SEC"), 1800.0, lo=60.0, hi=3600.0
            ),
            persistent_cache_enabled=_parse_bool(src.get("DOCUMENT_AI_PERSISTENT_CACHE_ENABLED"), default=True),
            cache_db_path=str(src.get("DOCUMENT_AI_CACHE_DB_PATH") or "").strip(),
            cache_l2_max_entries=_parse_int(src.get("DOCUMENT_AI_CACHE_L2_MAX_ENTRIES"), 4096, lo=32, hi=100_000),
            cache_max_disk_mb=_parse_int(src.get("DOCUMENT_AI_CACHE_MAX_DISK_MB"), 128, lo=4, hi=4096),
            single_flight_enabled=_parse_bool(src.get("DOCUMENT_AI_SINGLE_FLIGHT_ENABLED"), default=True),
            single_flight_wait_timeout_seconds=_parse_float(
                src.get("DOCUMENT_AI_SINGLE_FLIGHT_WAIT_TIMEOUT_SEC"), 240.0, lo=5.0, hi=3600.0
            ),
            verified_optional_params=tuple(
                dict.fromkeys(
                    part.strip()
                    for part in str(src.get("DOCUMENT_AI_VERIFIED_OPTIONAL_PARAMS") or "").split(",")
                    if part.strip()
                )
            ),
            allow_skip_layout_on_single_element=_parse_bool(
                src.get("DOCUMENT_AI_ALLOW_SKIP_LAYOUT_ON_SINGLE_ELEMENT"), default=False
            ),
            visual_prescreen_enabled=_parse_bool(
                src.get("DOCUMENT_AI_VISUAL_PRESCREEN_ENABLED"), default=True
            ),
            profile_prior_enabled=_parse_bool(
                src.get("DOCUMENT_AI_PROFILE_PRIOR_ENABLED"), default=True
            ),
            model_weight_fingerprint=str(src.get("DOCUMENT_AI_MODEL_WEIGHT_FINGERPRINT") or "").strip(),
            layout_model_fingerprint=str(src.get("DOCUMENT_AI_LAYOUT_MODEL_FINGERPRINT") or "").strip(),
            contract_verified=_parse_bool(src.get("DOCUMENT_AI_CONTRACT_VERIFIED"), default=False),
            contract_verified_profile=str(src.get("DOCUMENT_AI_CONTRACT_VERIFIED_PROFILE") or "").strip(),
            contract_verified_model_version=str(src.get("DOCUMENT_AI_CONTRACT_VERIFIED_MODEL_VERSION") or "").strip(),
            contract_verified_sample_sha256=str(src.get("DOCUMENT_AI_CONTRACT_VERIFIED_SAMPLE_SHA256") or "").strip(),
            contract_verified_record_id=str(src.get("DOCUMENT_AI_CONTRACT_VERIFIED_RECORD_ID") or "").strip(),
            contract_verified_fingerprint=str(src.get("DOCUMENT_AI_CONTRACT_VERIFIED_FINGERPRINT") or "").strip(),
            contract_verified_at=str(src.get("DOCUMENT_AI_CONTRACT_VERIFIED_AT") or "").strip(),
        )

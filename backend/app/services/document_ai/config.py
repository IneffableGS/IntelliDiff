"""Configuration loader and fingerprint builder for the Document AI adapter layer.

Safe defaults:
- `DOCUMENT_AI_ENABLED=false` and `DOCUMENT_AI_MODE=off` so production upgrades
  introduce zero external calls until explicitly enabled and verified.
- `DOCUMENT_AI_BATCH_ALLOWED=false` so batch verification jobs cannot be blocked
  by slow CPU inference on the 4C8G Paddle host.
- `DOCUMENT_AI_MAX_CONCURRENCY=1` to strictly respect single-instance CPU limits.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from typing import Any, Mapping

from app.services.document_ai.protocol import DocumentAIMode, DocumentAIProfile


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


@dataclass(frozen=True)
class DocumentAIConfig:
    """Immutable runtime configuration snapshot for Document AI."""

    enabled: bool = False
    mode: DocumentAIMode = DocumentAIMode.OFF
    provider: str = "paddleocr_vl"
    base_url: str = ""
    auth_token: str = ""
    auth_header: str = "Authorization"
    profile: DocumentAIProfile = DocumentAIProfile.LIGHTWEIGHT
    model_version: str = "paddleocr-vl-1.8-offline"
    verify_ssl: bool = True
    ca_bundle: str = ""
    bypass_proxy: bool = True

    health_timeout_seconds: float = 5.0
    queue_timeout_seconds: float = 10.0
    lightweight_timeout_seconds: float = 30.0
    vl_timeout_seconds: float = 180.0
    post_timeout_cooldown_seconds: float = 45.0

    max_concurrency: int = 1
    queue_maxsize: int = 4
    lock_file_path: str = ""
    batch_allowed: bool = False
    vl_allowed_in_sync: bool = False
    max_pages_per_task: int = 3
    max_image_pixels: int = 4_000_000
    max_payload_bytes: int = 8 * 1024 * 1024

    cb_failure_threshold: int = 3
    cb_recovery_seconds: float = 120.0
    cache_enabled: bool = True
    cache_ttl_seconds: int = 86400
    cache_max_entries: int = 256

    @property
    def effective_mode(self) -> DocumentAIMode:
        if not self.enabled:
            return DocumentAIMode.OFF
        return self.mode

    @property
    def configured(self) -> bool:
        return bool(self.base_url.strip())

    def inference_timeout_for(self, profile: DocumentAIProfile) -> float:
        if profile == DocumentAIProfile.VL:
            return self.vl_timeout_seconds
        return self.lightweight_timeout_seconds

    @property
    def config_hash(self) -> str:
        payload = {
            "provider": self.provider,
            "profile": self.profile.value,
            "modelVersion": self.model_version,
            "maxImagePixels": self.max_image_pixels,
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()[:16]

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "mode": self.effective_mode.value,
            "provider": self.provider,
            "configured": self.configured,
            "baseUrlConfigured": self.configured,
            "authConfigured": bool(self.auth_token.strip()),
            "profile": self.profile.value,
            "modelVersion": self.model_version,
            "batchAllowed": self.batch_allowed,
            "vlAllowedInSync": self.vl_allowed_in_sync,
            "maxConcurrency": self.max_concurrency,
            "queueMaxsize": self.queue_maxsize,
            "maxPagesPerTask": self.max_pages_per_task,
            "maxImagePixels": self.max_image_pixels,
            "maxPayloadBytes": self.max_payload_bytes,
            "healthTimeoutSeconds": self.health_timeout_seconds,
            "queueTimeoutSeconds": self.queue_timeout_seconds,
            "lightweightTimeoutSeconds": self.lightweight_timeout_seconds,
            "vlTimeoutSeconds": self.vl_timeout_seconds,
            "postTimeoutCooldownSeconds": self.post_timeout_cooldown_seconds,
            "cbFailureThreshold": self.cb_failure_threshold,
            "cbRecoverySeconds": self.cb_recovery_seconds,
            "cacheEnabled": self.cache_enabled,
            "cacheTtlSeconds": self.cache_ttl_seconds,
            "cacheMaxEntries": self.cache_max_entries,
            "configHash": self.config_hash,
        }

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "DocumentAIConfig":
        src = env if env is not None else os.environ
        enabled = _parse_bool(src.get("DOCUMENT_AI_ENABLED"), default=False)
        mode = _parse_mode(src.get("DOCUMENT_AI_MODE"), enabled=enabled)
        profile = _parse_profile(src.get("DOCUMENT_AI_PROFILE"))
        base_url = str(src.get("DOCUMENT_AI_BASE_URL") or "").strip().rstrip("/")
        return cls(
            enabled=enabled,
            mode=mode,
            provider=str(src.get("DOCUMENT_AI_PROVIDER") or "paddleocr_vl").strip().lower(),
            base_url=base_url,
            auth_token=str(src.get("DOCUMENT_AI_AUTH_TOKEN") or "").strip(),
            auth_header=str(src.get("DOCUMENT_AI_AUTH_HEADER") or "Authorization").strip() or "Authorization",
            profile=profile,
            model_version=str(src.get("DOCUMENT_AI_MODEL_VERSION") or "paddleocr-vl-1.8-offline").strip(),
            verify_ssl=_parse_bool(src.get("DOCUMENT_AI_VERIFY_SSL"), default=True),
            ca_bundle=str(src.get("DOCUMENT_AI_CA_BUNDLE") or "").strip(),
            bypass_proxy=_parse_bool(src.get("DOCUMENT_AI_BYPASS_PROXY"), default=True),
            health_timeout_seconds=_parse_float(src.get("DOCUMENT_AI_HEALTH_TIMEOUT_SEC"), 5.0, lo=1.0, hi=30.0),
            queue_timeout_seconds=_parse_float(src.get("DOCUMENT_AI_QUEUE_TIMEOUT_SEC"), 10.0, lo=0.1, hi=120.0),
            lightweight_timeout_seconds=_parse_float(
                src.get("DOCUMENT_AI_LIGHTWEIGHT_TIMEOUT_SEC"), 30.0, lo=1.0, hi=300.0
            ),
            vl_timeout_seconds=_parse_float(src.get("DOCUMENT_AI_VL_TIMEOUT_SEC"), 180.0, lo=1.0, hi=1800.0),
            post_timeout_cooldown_seconds=_parse_float(
                src.get("DOCUMENT_AI_POST_TIMEOUT_COOLDOWN_SEC"), 45.0, lo=0.0, hi=600.0
            ),
            max_concurrency=_parse_int(src.get("DOCUMENT_AI_MAX_CONCURRENCY"), 1, lo=1, hi=2),
            queue_maxsize=_parse_int(src.get("DOCUMENT_AI_QUEUE_MAXSIZE"), 4, lo=0, hi=32),
            lock_file_path=str(src.get("DOCUMENT_AI_LOCK_FILE") or "").strip(),
            batch_allowed=_parse_bool(src.get("DOCUMENT_AI_BATCH_ALLOWED"), default=False),
            vl_allowed_in_sync=_parse_bool(src.get("DOCUMENT_AI_VL_ALLOWED_IN_SYNC"), default=False),
            max_pages_per_task=_parse_int(src.get("DOCUMENT_AI_MAX_PAGES_PER_TASK"), 3, lo=0, hi=20),
            max_image_pixels=_parse_int(
                src.get("DOCUMENT_AI_MAX_IMAGE_PIXELS"), 4_000_000, lo=100_000, hi=20_000_000
            ),
            max_payload_bytes=_parse_int(
                src.get("DOCUMENT_AI_MAX_PAYLOAD_BYTES"), 8 * 1024 * 1024, lo=65_536, hi=32 * 1024 * 1024
            ),
            cb_failure_threshold=_parse_int(src.get("DOCUMENT_AI_CB_FAILURE_THRESHOLD"), 3, lo=1, hi=20),
            cb_recovery_seconds=_parse_float(src.get("DOCUMENT_AI_CB_RECOVERY_SEC"), 120.0, lo=5.0, hi=3600.0),
            cache_enabled=_parse_bool(src.get("DOCUMENT_AI_CACHE_ENABLED"), default=True),
            cache_ttl_seconds=_parse_int(src.get("DOCUMENT_AI_CACHE_TTL_SEC"), 86400, lo=60, hi=604800),
            cache_max_entries=_parse_int(src.get("DOCUMENT_AI_CACHE_MAX_ENTRIES"), 256, lo=8, hi=4096),
        )

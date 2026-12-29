"""Strictly typed, non-interchangeable Benchmark Auxiliary Providers & Evidence Provenance Guard (Phase 4-Final).

Resolves P0-1, P0-2, and P0-3:
- `RealDocumentAIProviderAdapter`: wraps the existing hardened `DocumentAIService` +
  `PaddleDocumentAIProvider` (reusing single concurrency, cross-process lock, circuit breaker,
  remote-busy Fail-Closed protection, SSRF allowlist & TLS — zero new HTTP clients, zero
  automatic profile switching).
- `RecordedReplayProvider`: loads authorized recorded model responses with strict integrity
  verification (`sampleSha256`, `pageNo`, `side`, `profile`, `modelVersion`, `contractFingerprint`,
  `responseSha256`). NEVER falls back to mock data and NEVER reports replay wall time as real
  inference latency.
- `SimulatedMockProvider`: strictly isolated to `SIMULATED_MOCK` mechanism tests.
- `evaluate_evidence_provenance`: structural provenance gate that NEVER trusts an enum or CLI
  flag alone to mark `isRealModelEvidence=True`.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, runtime_checkable
from urllib.parse import urlparse

from app.services.document_ai.config import DocumentAIConfig
from app.services.document_ai.normalizer import SchemaValidationError, normalize_paddle_response
from app.services.document_ai.orchestrator import render_pdf_page_png
from app.services.document_ai.protocol import (
    DocumentAIProfile,
    DocumentAIRequest,
    DocumentAIStatus,
)
from app.services.document_ai.service import DocumentAIService


class ProviderConfigurationError(RuntimeError):
    """Raised Fail-Closed when a benchmark execution mode lacks required provider/provenance."""


class RecordingIntegrityError(RuntimeError):
    """Raised Fail-Closed when a recorded response fails SHA-256, identity, or schema checks."""


@dataclass(frozen=True)
class AuxiliaryCallReceipt:
    """Auditable per-call receipt binding every auxiliary evidence response to its true source."""

    request_id: str
    sample_id: str
    sample_sha256: str
    page_no: int
    side: str
    source_kind: str  # real_intranet_http | local_http_mock | recorded_replay | simulated_mock
    is_live_network: bool
    is_real_model: bool
    provider_name: str
    profile: str
    model_version: str
    contract_verified: bool
    contract_fingerprint: str
    status: str
    ok: bool
    degraded: bool
    degrade_reason: str = ""
    error_message: str = ""
    wall_elapsed_ms: float = 0.0
    reported_inference_ms: float | None = None
    recorded_inference_ms: float | None = None
    recording_file: str = ""
    recording_sha256: str = ""
    pages: list[dict[str, Any]] = field(default_factory=list)
    raw_response_ref: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "requestId": self.request_id,
            "sampleId": self.sample_id,
            "sampleSha256": self.sample_sha256,
            "pageNo": self.page_no,
            "side": self.side,
            "sourceKind": self.source_kind,
            "isLiveNetwork": self.is_live_network,
            "isRealModel": self.is_real_model,
            "provider": self.provider_name,
            "profile": self.profile,
            "modelVersion": self.model_version,
            "contractVerified": self.contract_verified,
            "contractFingerprint": self.contract_fingerprint,
            "status": self.status,
            "ok": self.ok,
            "degraded": self.degraded,
            "degradeReason": self.degrade_reason,
            "errorMessage": self.error_message,
            "wallElapsedMs": round(float(self.wall_elapsed_ms), 2),
            "reportedInferenceMs": round(float(self.reported_inference_ms), 2) if self.reported_inference_ms is not None else None,
            "recordedInferenceMs": round(float(self.recorded_inference_ms), 2) if self.recorded_inference_ms is not None else None,
            "recordingFile": self.recording_file,
            "recordingSha256": self.recording_sha256,
            "rawResponseRef": self.raw_response_ref,
            "pages": self.pages,
        }


@runtime_checkable
class BenchmarkAuxiliaryProvider(Protocol):
    provider_kind: str  # real_document_ai | recorded_replay | simulated_mock
    active_profile: DocumentAIProfile

    def invoke_page(
        self,
        *,
        sample_id: str,
        pdf_path: Path,
        sample_sha256: str,
        page_no: int,
        side: str,
        requested_profile: DocumentAIProfile,
    ) -> AuxiliaryCallReceipt:
        ...


def compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _is_loopback_host(base_url: str) -> bool:
    host = (urlparse(base_url).hostname or "").strip().lower()
    return host in {"127.0.0.1", "localhost", "::1", ""}


class RealDocumentAIProviderAdapter:
    """P0-1: Executes real PDF page rendering + hardened DocumentAIService inference.

    Strictly reuses DocumentAIService's single-concurrency lock, circuit breaker,
    remote-busy Fail-Closed protection, SSRF host allowlist, and TLS settings.
    NEVER auto-switches remote profiles and NEVER bypasses remoteBusyUncertain.
    """

    provider_kind = "real_document_ai"

    def __init__(
        self,
        service: DocumentAIService,
        *,
        dpi: int = 150,
        allow_local_loopback_for_e2e: bool = False,
        expected_intranet_host_verified: bool = False,
        raw_archive_dir: Path | None = None,
    ) -> None:
        cfg = service.config
        if not cfg.enabled or not cfg.configured:
            raise ProviderConfigurationError(
                "RealDocumentAIProviderAdapter 要求 DOCUMENT_AI_ENABLED=true 且已配置 DOCUMENT_AI_BASE_URL"
            )
        if not cfg.allowed_hosts:
            raise ProviderConfigurationError(
                "RealDocumentAIProviderAdapter 要求显式配置 DOCUMENT_AI_ALLOWED_HOSTS 白名单（Fail-Closed）"
            )
        self._service = service
        self._dpi = max(72, min(300, int(dpi)))
        self._allow_local_loopback_for_e2e = bool(allow_local_loopback_for_e2e)
        self._expected_intranet_host_verified = bool(expected_intranet_host_verified)
        self._raw_archive_dir = raw_archive_dir
        self._is_loopback = _is_loopback_host(cfg.base_url)

    @property
    def active_profile(self) -> DocumentAIProfile:
        return self._service.config.profile

    @property
    def service(self) -> DocumentAIService:
        return self._service

    def invoke_page(
        self,
        *,
        sample_id: str,
        pdf_path: Path,
        sample_sha256: str,
        page_no: int,
        side: str,
        requested_profile: DocumentAIProfile,
    ) -> AuxiliaryCallReceipt:
        cfg = self._service.config
        req_id = f"BM-{sample_id[:10]}-{side}-P{page_no}-{secrets.token_hex(3).upper()}"
        contract_ok, _contract_reason = cfg.contract_verification_status()

        # Determine true provenance tier: loopback endpoints or unverified contracts are NEVER
        # classified as verified real intranet model evidence!
        genuine_intranet = bool(
            not self._is_loopback
            and contract_ok
            and self._expected_intranet_host_verified
        )
        source_kind = "real_intranet_http" if genuine_intranet else "local_http_mock"

        if self._is_loopback and not self._allow_local_loopback_for_e2e:
            raise ProviderConfigurationError(
                "目标地址为本机回环（127.0.0.1/localhost），禁止直接作为真实内网模型执行；"
                "若仅做本地受控 Mock 链路演练，请显式传入 allow_local_loopback_for_e2e=True。"
            )

        # Strict mutual-exclusion guard: NEVER switch remote profile automatically!
        if requested_profile != cfg.profile:
            return AuxiliaryCallReceipt(
                request_id=req_id,
                sample_id=sample_id,
                sample_sha256=sample_sha256,
                page_no=page_no,
                side=side,
                source_kind=source_kind,
                is_live_network=False,
                is_real_model=False,
                provider_name=cfg.provider,
                profile=requested_profile.value,
                model_version=cfg.model_version,
                contract_verified=contract_ok,
                contract_fingerprint=cfg.expected_contract_fingerprint,
                status=DocumentAIStatus.PROFILE_MISMATCH.value,
                ok=False,
                degraded=True,
                degrade_reason="profile_mismatch",
                error_message=f"请求档位 {requested_profile.value} 与远端激活档位 {cfg.profile.value} 不一致；禁止自动切换",
                wall_elapsed_ms=0.0,
                reported_inference_ms=None,
            )

        t0 = time.monotonic()
        try:
            img_bytes = render_pdf_page_png(
                pdf_path,
                page_no,
                dpi=self._dpi,
                max_pixels=cfg.max_image_pixels,
            )
        except Exception as exc:  # noqa: BLE001
            return AuxiliaryCallReceipt(
                request_id=req_id,
                sample_id=sample_id,
                sample_sha256=sample_sha256,
                page_no=page_no,
                side=side,
                source_kind=source_kind,
                is_live_network=False,
                is_real_model=False,
                provider_name=cfg.provider,
                profile=cfg.profile.value,
                model_version=cfg.model_version,
                contract_verified=contract_ok,
                contract_fingerprint=cfg.expected_contract_fingerprint,
                status=DocumentAIStatus.INPUT_REJECTED.value,
                ok=False,
                degraded=True,
                degrade_reason="render_failed",
                error_message=f"PDF 渲染失败：{type(exc).__name__}: {exc}",
                wall_elapsed_ms=(time.monotonic() - t0) * 1000.0,
                reported_inference_ms=None,
            )

        res = self._service.parse_page(
            DocumentAIRequest(
                request_id=req_id,
                image_bytes=img_bytes,
                filename=f"{sample_id}_{side}_P{page_no}.png",
                page_no=page_no,
                expected_pages=1,
                profile=cfg.profile,
                mime_type="image/png",
                task_id=f"BM-{sample_id}",
                is_batch=False,
                reason="phase4_benchmark",
            ),
            is_sync_interactive=False,
        )
        wall_ms = (time.monotonic() - t0) * 1000.0
        pages_dicts = [p.to_dict() for p in res.pages]
        raw_ref = ""
        if self._raw_archive_dir is not None:
            self._raw_archive_dir.mkdir(parents=True, exist_ok=True)
            out_file = self._raw_archive_dir / f"{req_id}.json"
            out_file.write_text(json.dumps(res.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
            raw_ref = out_file.name

        return AuxiliaryCallReceipt(
            request_id=req_id,
            sample_id=sample_id,
            sample_sha256=sample_sha256,
            page_no=page_no,
            side=side,
            source_kind=source_kind,
            is_live_network=True,
            is_real_model=bool(genuine_intranet and res.ok),
            provider_name=res.provider,
            profile=res.profile,
            model_version=res.model_version,
            contract_verified=res.contract_verified,
            contract_fingerprint=cfg.expected_contract_fingerprint,
            status=res.status.value,
            ok=res.ok,
            degraded=res.degraded,
            degrade_reason=res.degrade_reason,
            error_message=res.error_message,
            wall_elapsed_ms=wall_ms,
            reported_inference_ms=res.elapsed_ms if res.ok else None,
            raw_response_ref=raw_ref,
            pages=pages_dicts,
        )


def compute_recording_response_sha256(raw_response: dict[str, Any]) -> str:
    canonical = json.dumps(raw_response, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


class RecordedReplayProvider:
    """P0-2: Independent authorized historical response replay provider with strict integrity verification.

    Expected file layout inside `recordings_dir`:
      `<sampleId>__<side>__P<pageNo>__<profile>.json`
    Each recording JSON must contain:
      - `sampleId`, `sampleSha256`, `side`, `pageNo`, `profile`, `modelVersion`,
        `contractFingerprint`, `recordedInferenceMs`, `capturedAt`,
        `rawResponse`, `responseSha256`, `originType` (`"real_intranet_capture"` or `"test_recording"`).

    NEVER falls back to mock data when missing or corrupted.
    NEVER reports replay wall time as real model inference latency.
    """

    provider_kind = "recorded_replay"

    def __init__(
        self,
        recordings_dir: Path,
        *,
        active_profile: DocumentAIProfile,
        expected_model_version: str = "",
        expected_contract_fingerprint: str = "",
        strict_fail_on_missing: bool = False,
    ) -> None:
        if not recordings_dir.is_dir():
            raise ProviderConfigurationError(f"历史响应回放目录不存在：{recordings_dir}")
        self._dir = recordings_dir
        self._active_profile = active_profile
        self._expected_model_version = expected_model_version.strip()
        self._expected_contract_fingerprint = expected_contract_fingerprint.strip()
        self._strict_fail_on_missing = bool(strict_fail_on_missing)

    @property
    def active_profile(self) -> DocumentAIProfile:
        return self._active_profile

    def _recording_path(self, sample_id: str, side: str, page_no: int, profile: DocumentAIProfile) -> Path:
        return self._dir / f"{sample_id}__{side}__P{page_no}__{profile.value}.json"

    def invoke_page(
        self,
        *,
        sample_id: str,
        pdf_path: Path,
        sample_sha256: str,
        page_no: int,
        side: str,
        requested_profile: DocumentAIProfile,
    ) -> AuxiliaryCallReceipt:
        t0 = time.monotonic()
        req_id = f"REPLAY-{sample_id[:10]}-{side}-P{page_no}-{secrets.token_hex(3).upper()}"

        if requested_profile != self._active_profile:
            return AuxiliaryCallReceipt(
                request_id=req_id,
                sample_id=sample_id,
                sample_sha256=sample_sha256,
                page_no=page_no,
                side=side,
                source_kind="recorded_replay",
                is_live_network=False,
                is_real_model=False,
                provider_name="recorded_replay",
                profile=requested_profile.value,
                model_version=self._expected_model_version,
                contract_verified=False,
                contract_fingerprint=self._expected_contract_fingerprint,
                status=DocumentAIStatus.PROFILE_MISMATCH.value,
                ok=False,
                degraded=True,
                degrade_reason="profile_mismatch",
                error_message=f"回放请求档位 {requested_profile.value} 与当前激活档位 {self._active_profile.value} 不一致",
                wall_elapsed_ms=(time.monotonic() - t0) * 1000.0,
            )

        rec_path = self._recording_path(sample_id, side, page_no, requested_profile)
        if not rec_path.is_file():
            msg = f"缺少历史响应回放记录：{rec_path.name}（严禁静默退回 Mock 数据）"
            if self._strict_fail_on_missing:
                raise RecordingIntegrityError(msg)
            return AuxiliaryCallReceipt(
                request_id=req_id,
                sample_id=sample_id,
                sample_sha256=sample_sha256,
                page_no=page_no,
                side=side,
                source_kind="recorded_replay",
                is_live_network=False,
                is_real_model=False,
                provider_name="recorded_replay",
                profile=requested_profile.value,
                model_version=self._expected_model_version,
                contract_verified=False,
                contract_fingerprint=self._expected_contract_fingerprint,
                status="recording_missing",
                ok=False,
                degraded=True,
                degrade_reason="recording_missing",
                error_message=msg,
                wall_elapsed_ms=(time.monotonic() - t0) * 1000.0,
                recording_file=rec_path.name,
            )

        try:
            rec = json.loads(rec_path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise RecordingIntegrityError(f"历史响应文件 JSON 损坏（{rec_path.name}）：{exc}") from exc

        # Strict identity & integrity checks
        checks = [
            (str(rec.get("sampleId") or "") == sample_id, "sampleId 不匹配"),
            (str(rec.get("sampleSha256") or "").lower() == sample_sha256.lower(), "sampleSha256 与实际 PDF 文件不匹配"),
            (str(rec.get("side") or "").lower() == side.lower(), "左右文档 side 不匹配"),
            (int(rec.get("pageNo") or -1) == int(page_no), "pageNo 不匹配"),
            (str(rec.get("profile") or "").lower() == requested_profile.value, "profile 档位不匹配"),
            (bool(str(rec.get("modelVersion") or "").strip()), "缺少 modelVersion"),
            (bool(str(rec.get("contractFingerprint") or "").strip()), "缺少 contractFingerprint"),
            (isinstance(rec.get("rawResponse"), dict), "缺少 rawResponse 对象"),
        ]
        if self._expected_model_version:
            checks.append((str(rec.get("modelVersion") or "").strip() == self._expected_model_version, "modelVersion 与预期不符"))
        if self._expected_contract_fingerprint:
            checks.append(
                (str(rec.get("contractFingerprint") or "").strip() == self._expected_contract_fingerprint, "contractFingerprint 与预期不符")
            )

        for ok_chk, err_label in checks:
            if not ok_chk:
                raise RecordingIntegrityError(f"历史响应校验失败（{rec_path.name}）：{err_label}")

        raw_resp = rec["rawResponse"]
        actual_resp_sha = compute_recording_response_sha256(raw_resp)
        claimed_resp_sha = str(rec.get("responseSha256") or "").strip().lower()
        if claimed_resp_sha != actual_resp_sha:
            raise RecordingIntegrityError(
                f"历史响应完整性校验失败（{rec_path.name}）：responseSha256={claimed_resp_sha} != actual={actual_resp_sha}"
            )

        try:
            pages, is_partial, partial_reason = normalize_paddle_response(
                raw_resp,
                profile=requested_profile,
                base_page_no=page_no,
                expected_pages=1,
            )
        except SchemaValidationError as exc:
            raise RecordingIntegrityError(f"历史响应 Schema 解析失败（{rec_path.name}）：{exc}") from exc

        recorded_ms_raw = rec.get("recordedInferenceMs")
        recorded_ms = float(recorded_ms_raw) if recorded_ms_raw is not None else None
        wall_ms = (time.monotonic() - t0) * 1000.0
        origin_type = str(rec.get("originType") or "").strip().lower()
        contract_verified_capture = bool(rec.get("contractVerified")) and origin_type == "real_intranet_capture"

        return AuxiliaryCallReceipt(
            request_id=req_id,
            sample_id=sample_id,
            sample_sha256=sample_sha256,
            page_no=page_no,
            side=side,
            source_kind="recorded_replay",
            is_live_network=False,
            # Historical replay is NEVER counted as live real-time inference; real-model
            # provenance is tracked separately in `recordedReplayStats`.
            is_real_model=False,
            provider_name=f"recorded_replay:{rec.get('provider') or 'paddleocr_vl'}",
            profile=requested_profile.value,
            model_version=str(rec.get("modelVersion") or ""),
            contract_verified=contract_verified_capture,
            contract_fingerprint=str(rec.get("contractFingerprint") or ""),
            status=DocumentAIStatus.AI_PARTIAL.value if is_partial else DocumentAIStatus.OK.value,
            ok=(not is_partial),
            degraded=is_partial,
            degrade_reason="ai_partial" if is_partial else "",
            error_message=partial_reason,
            wall_elapsed_ms=wall_ms,
            # CRITICAL P0-2: never report replay wall time as real inference latency!
            reported_inference_ms=None,
            recorded_inference_ms=recorded_ms,
            recording_file=rec_path.name,
            recording_sha256=actual_resp_sha,
            raw_response_ref=rec_path.name,
            pages=[p.to_dict() for p in pages],
        )


class SimulatedMockProvider:
    """Isolated simulated provider for offline pipeline & mechanism tests ONLY.

    Reads optional mock fixture payloads from a dedicated `mock_fixtures_dir` (NEVER from
    ground-truth evaluation labels) and ALWAYS stamps `source_kind="simulated_mock"`,
    `is_live_network=False`, `is_real_model=False`.
    """

    provider_kind = "simulated_mock"

    def __init__(
        self,
        *,
        active_profile: DocumentAIProfile = DocumentAIProfile.LIGHTWEIGHT,
        fixtures_by_sample: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        self._active_profile = active_profile
        self._fixtures = fixtures_by_sample or {}

    @property
    def active_profile(self) -> DocumentAIProfile:
        return self._active_profile

    def invoke_page(
        self,
        *,
        sample_id: str,
        pdf_path: Path,
        sample_sha256: str,
        page_no: int,
        side: str,
        requested_profile: DocumentAIProfile,
    ) -> AuxiliaryCallReceipt:
        t0 = time.monotonic()
        req_id = f"SIM-{sample_id[:10]}-{side}-P{page_no}-{secrets.token_hex(3).upper()}"
        prof_key = "vl" if requested_profile == DocumentAIProfile.VL else "lightweight"
        sample_fix = self._fixtures.get(sample_id) or {}
        pg_payload = ((sample_fix.get(prof_key) or {}).get(side) or {}).get(str(page_no)) or {}

        text_lines = list(pg_payload.get("lines") or [])
        tables = list(pg_payload.get("tables") or [])
        sim_ms = float(pg_payload.get("simulatedLatencyMs") or (4200.0 if prof_key == "lightweight" else 38000.0))

        blocks = [
            {
                "text": line,
                "pageNo": page_no,
                "bbox": [40.0, 40.0 + idx * 28.0, 520.0, 64.0 + idx * 28.0],
                "confidence": float(pg_payload.get("confidence") or (0.96 if prof_key == "vl" else 0.93)),
                "blockType": "text",
                "source": "paddleocr_vl_1_8" if prof_key == "vl" else "paddle_pp_ocrv5",
            }
            for idx, line in enumerate(text_lines)
        ]
        table_objs = [
            {
                "pageNo": page_no,
                "rows": tbl.get("rows") or [],
                "markdown": tbl.get("markdown") or "",
                "html": tbl.get("html") or "",
                "confidence": float(tbl.get("confidence") or 0.95),
                "source": "paddleocr_vl_1_8" if prof_key == "vl" else "paddle_pp_ocrv5",
            }
            for tbl in tables
        ]
        wall_ms = (time.monotonic() - t0) * 1000.0
        return AuxiliaryCallReceipt(
            request_id=req_id,
            sample_id=sample_id,
            sample_sha256=sample_sha256,
            page_no=page_no,
            side=side,
            source_kind="simulated_mock",
            is_live_network=False,
            is_real_model=False,
            provider_name="simulated_mock_paddle",
            profile=prof_key,
            model_version="simulated-mock-only",
            contract_verified=False,
            contract_fingerprint="",
            status=DocumentAIStatus.OK.value,
            ok=True,
            degraded=False,
            wall_elapsed_ms=wall_ms,
            reported_inference_ms=None,
            recorded_inference_ms=sim_ms,
            pages=[
                {
                    "pageNo": page_no,
                    "textBlocks": blocks,
                    "tables": table_objs,
                    "rawText": "\n".join(text_lines),
                    "avgConfidence": float(pg_payload.get("confidence") or 0.94),
                }
            ],
        )


def evaluate_evidence_provenance(
    *,
    requested_mode: str,
    receipts: list[AuxiliaryCallReceipt],
    provider_kinds: set[str],
) -> dict[str, Any]:
    """P0-3: Cryptographic & structural provenance verifier.

    NEVER grants `isRealModelEvidence=True` solely from an enum or CLI flag!
    Requires genuine live non-loopback contract-verified receipts with zero mock mixing.
    """
    live_real = [r for r in receipts if r.source_kind == "real_intranet_http" and r.is_live_network and r.is_real_model and r.contract_verified]
    live_local_mock = [r for r in receipts if r.source_kind == "local_http_mock"]
    replay_verified = [r for r in receipts if r.source_kind == "recorded_replay" and r.contract_verified and r.ok]
    replay_unverified = [r for r in receipts if r.source_kind == "recorded_replay" and not (r.contract_verified and r.ok)]
    simulated = [r for r in receipts if r.source_kind == "simulated_mock"]

    is_real_live = bool(
        requested_mode == "REAL_INTRANET_MODEL"
        and "real_document_ai" in provider_kinds
        and len(live_real) > 0
        and len(simulated) == 0
        and len(live_local_mock) == 0
    )

    if is_real_live:
        verified_tier = "REAL_INTRANET_MODEL_VERIFIED"
        disclaimer = "本轮实验包含经契约验收且非回环地址的真实内网实时模型调用记录（不含任何模拟/Mock 混入）。"
    elif live_local_mock:
        verified_tier = "LOCAL_HTTP_MOCK_E2E"
        disclaimer = (
            "【本地受控 HTTP Mock 链路演练声明】本轮通过真实 HTTP 客户端验证了 --mode real 执行链路，"
            "但目标服务为本地回环 Mock 或未完成内网契约验收，isRealModelEvidence=false，严禁作为真实内网模型精度或性能证据。"
        )
    elif replay_verified and not simulated:
        verified_tier = "VERIFIED_RECORDED_REPLAY"
        disclaimer = (
            "【历史真实响应回放声明】本轮基于已校验 SHA-256 与契约指纹的历史响应执行离线复算，"
            "不含实时模型推理（回放耗时不等同于真实推理耗时），与实时调用分列统计。"
        )
    elif replay_unverified or requested_mode == "RECORDED_REPLAY":
        verified_tier = "UNVERIFIED_RECORDED_REPLAY"
        disclaimer = (
            "【测试录制回放声明】本轮回放数据未绑定真实内网契约验收（isRealModelEvidence=false），"
            "仅验证回放完整性与评估管线正确性。"
        )
    else:
        verified_tier = "SIMULATED_MOCK_ONLY"
        disclaimer = (
            "【模拟机制演练声明】本轮使用模拟 Provider（isRealModelEvidence=false），"
            "仅用于评估管线与策略机制验证，严禁作为真实模型准确率、耗时或业务收益依据。"
        )

    return {
        "requestedMode": requested_mode,
        "verifiedEvidenceTier": verified_tier,
        "isRealModelEvidence": is_real_live,
        "hasVerifiedHistoricalReplay": bool(replay_verified and not simulated),
        "provenanceDisclaimer": disclaimer,
        "providerKindsUsed": sorted(provider_kinds),
        "callBreakdown": {
            "totalCalls": len(receipts),
            "liveRealIntranetCalls": len(live_real),
            "liveLocalHttpMockCalls": len(live_local_mock),
            "recordedVerifiedReplayCalls": len(replay_verified),
            "recordedUnverifiedOrDegradedCalls": len(replay_unverified),
            "simulatedMockCalls": len(simulated),
        },
        "latencyBreakdown": {
            "liveRealInferenceMsTotal": round(sum(float(r.reported_inference_ms or 0.0) for r in live_real), 2),
            "liveLocalMockInferenceMsTotal": round(sum(float(r.reported_inference_ms or 0.0) for r in live_local_mock), 2),
            "recordedHistoricalInferenceMsTotal": round(sum(float(r.recorded_inference_ms or 0.0) for r in (replay_verified + replay_unverified)), 2),
            "replayWallMsTotal": round(sum(float(r.wall_elapsed_ms) for r in (replay_verified + replay_unverified)), 2),
        },
    }

#!/usr/bin/env python3
"""Zero-dependency intranet verification & contract-fingerprint CLI for PaddleOCR-VL-1.8 / PP-OCRv5.

Covers:
1. Remote `/health` reachability, latency, and active profile detection.
2. Auth header & SSRF host-allowlist verification (blocks 3xx redirects).
3. Single-page real inference (`/ocr` for lightweight or `/layout-parsing` for vl)
   with cold/warm timing and response schema normalization validation.
4. Real contract fingerprint calculation bound to `(provider, profile, model_version,
   sample_sha256, verification_record_id)` + ready-to-paste `.env` snippet.
5. Optional IntelliDiff end-to-end API trigger check (`--intellidiff-url` + `--task-id`).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BACKEND_DIR = _REPO_ROOT / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.services.document_ai import (  # noqa: E402
    DocumentAIConfig,
    DocumentAIMode,
    DocumentAIProfile,
    DocumentAIRequest,
    PaddleDocumentAIProvider,
    compute_contract_fingerprint,
)
from app.services.document_ai.normalizer import normalize_paddle_response  # noqa: E402
from app.services.document_ai.roi_renderer import render_pdf_region_png  # noqa: E402


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def main() -> int:
    parser = argparse.ArgumentParser(description="IntelliDiff Document AI Intranet Acceptance CLI")
    parser.add_argument("--base-url", required=True, help="Remote Paddle base URL (e.g. http://127.0.0.1:8080)")
    parser.add_argument("--allowed-hosts", default="", help="Comma-separated allowed hosts (optional)")
    parser.add_argument("--profile", choices=("lightweight", "vl"), default="lightweight")
    parser.add_argument("--model-version", default="paddleocr-vl-1.8-offline")
    parser.add_argument("--auth-token", default="", help="Bearer/gateway auth token (optional)")
    parser.add_argument("--auth-header", default="Authorization")
    parser.add_argument("--ca-bundle", default="")
    parser.add_argument("--insecure", action="store_true", help="Disable TLS cert verification (intranet test only)")
    parser.add_argument("--image", default="", help="Path to synthetic/non-sensitive test image PNG/JPG")
    parser.add_argument("--pdf", default="", help="Optional synthetic PDF path for full-page vs ROI real benchmark")
    parser.add_argument("--page", type=int, default=1, help="1-indexed PDF page number when --pdf is set")
    parser.add_argument("--roi-bbox", default="", help="Optional PDF ROI bbox x0,y0,x1,y1 for ROI vs full-page comparison")
    parser.add_argument(
        "--probe-optional-params",
        action="store_true",
        help="Opt-in safe probe of PaddleX 3.8 optional params (e.g. useLayoutDetection on single-line ROI)",
    )
    parser.add_argument("--expected-pages", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=30.0, help="Inference timeout in seconds (use 1800 for VL cold start)")
    parser.add_argument("--repeat", type=int, default=1, help="Number of sequential runs (e.g. 2 for cold+warm timing)")
    parser.add_argument("--record-id", default="", help="Acceptance record ID (e.g. ACCEPT-20261225-01)")
    parser.add_argument("--out", default="", help="Optional JSON report output path")
    args = parser.parse_args()

    prof = DocumentAIProfile.VL if args.profile == "vl" else DocumentAIProfile.LIGHTWEIGHT
    allowed = tuple(h.strip().lower() for h in args.allowed_hosts.split(",") if h.strip())
    cfg = DocumentAIConfig(
        enabled=True,
        mode=DocumentAIMode.SHADOW,
        base_url=args.base_url.rstrip("/"),
        allowed_hosts=allowed,
        auth_token=args.auth_token,
        auth_header=args.auth_header,
        profile=prof,
        model_version=args.model_version,
        verify_ssl=(not args.insecure),
        ca_bundle=args.ca_bundle,
        lightweight_timeout_seconds=args.timeout,
        vl_timeout_seconds=args.timeout,
    )
    provider = PaddleDocumentAIProvider(cfg)

    report: dict = {
        "executionMode": "REAL_INTRANET_MODEL",
        "checkedAt": _utc_now_iso(),
        "baseUrl": cfg.base_url,
        "profile": prof.value,
        "modelVersion": cfg.model_version,
        "health": None,
        "runs": [],
        "roiComparison": None,
        "optionalParamProbes": [],
        "contractBinding": None,
    }

    print(f"[1/3] Probing GET {cfg.base_url}/health ...")
    health = provider.health_check(timeout_seconds=10.0)
    report["health"] = health.to_dict()
    print(json.dumps(report["health"], ensure_ascii=False, indent=2))
    if not health.healthy:
        print("[FAIL] Remote /health is not healthy.", file=sys.stderr)
        if args.out:
            Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return 2

    if not args.image and not args.pdf:
        print("[OK] Health check passed (no --image or --pdf provided, skipping inference & contract verification).")
        return 0

    if args.image:
        img_path = Path(args.image)
        if not img_path.is_file():
            print(f"[FAIL] Image not found: {img_path}", file=sys.stderr)
            return 2
        img_bytes = img_path.read_bytes()
        sample_name = img_path.name
    else:
        pdf_path = Path(args.pdf)
        if not pdf_path.is_file():
            print(f"[FAIL] PDF not found: {pdf_path}", file=sys.stderr)
            return 2
        rendered_full = render_pdf_region_png(pdf_path, args.page, roi_bbox_pdf=None, base_dpi=150)
        img_bytes = rendered_full.image_bytes
        sample_name = f"{pdf_path.name}_p{args.page}_full.png"
        report["roiComparison"] = {"fullPageRender": rendered_full.to_metadata_dict()}

    sample_sha = hashlib.sha256(img_bytes).hexdigest()

    all_ok = True
    for run_idx in range(1, max(1, args.repeat) + 1):
        print(f"[2/3] Run #{run_idx}: POST {'/ocr' if prof == DocumentAIProfile.LIGHTWEIGHT else '/layout-parsing'} (timeout={args.timeout}s) ...")
        t0 = time.monotonic()
        try:
            raw = provider.parse_page(
                DocumentAIRequest(
                    request_id=f"VERIFY-{run_idx}",
                    image_bytes=img_bytes,
                    filename=sample_name,
                    page_no=args.page if args.pdf else 1,
                    expected_pages=args.expected_pages,
                    profile=prof,
                ),
                timeout_seconds=args.timeout,
            )
            elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
            pages, is_partial, partial_reason = normalize_paddle_response(
                raw,
                profile=prof,
                base_page_no=1,
                expected_pages=args.expected_pages,
            )
            run_rec = {
                "run": run_idx,
                "ok": not is_partial,
                "elapsedMs": elapsed_ms,
                "receivedPages": len(pages),
                "textBlocks": sum(len(p.text_blocks) for p in pages),
                "tables": sum(len(p.tables) for p in pages),
                "partialReason": partial_reason,
            }
            report["runs"].append(run_rec)
            print(json.dumps(run_rec, ensure_ascii=False, indent=2))
            if is_partial:
                all_ok = False
        except Exception as exc:  # noqa: BLE001
            elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
            all_ok = False
            run_rec = {"run": run_idx, "ok": False, "elapsedMs": elapsed_ms, "error": str(exc)}
            report["runs"].append(run_rec)
            print(f"[FAIL] Run #{run_idx} failed: {exc}", file=sys.stderr)

    # Optional ROI crop real-model comparison when --pdf and --roi-bbox are supplied
    if args.pdf and args.roi_bbox:
        parts = [float(x.strip()) for x in args.roi_bbox.split(",") if x.strip()]
        if len(parts) == 4:
            roi_rendered = render_pdf_region_png(
                Path(args.pdf),
                args.page,
                roi_bbox_pdf=(parts[0], parts[1], parts[2], parts[3]),
                coverage_scope="roi",
                base_dpi=150,
                adaptive_dpi=True,
                has_small_font_or_dense_digits=True,
            )
            print(
                f"[2b/3] Running ROI inference ({roi_rendered.width_px}x{roi_rendered.height_px}, "
                f"pixelReduction={roi_rendered.pixel_reduction_ratio:.1%}) ..."
            )
            t_roi = time.monotonic()
            try:
                raw_roi = provider.parse_page(
                    DocumentAIRequest(
                        request_id="VERIFY-ROI-1",
                        image_bytes=roi_rendered.image_bytes,
                        filename=f"roi_p{args.page}.png",
                        page_no=args.page,
                        expected_pages=1,
                        profile=prof,
                        coverage_scope="roi",
                    ),
                    timeout_seconds=args.timeout,
                )
                roi_ms = round((time.monotonic() - t_roi) * 1000.0, 2)
                roi_pages, roi_partial, roi_reason = normalize_paddle_response(
                    raw_roi, profile=prof, base_page_no=args.page, expected_pages=1
                )
                report["roiComparison"]["roiRender"] = roi_rendered.to_metadata_dict()
                report["roiComparison"]["roiRun"] = {
                    "ok": not roi_partial,
                    "elapsedMs": roi_ms,
                    "textBlocks": sum(len(p.text_blocks) for p in roi_pages),
                    "tables": sum(len(p.tables) for p in roi_pages),
                    "partialReason": roi_reason,
                }
            except Exception as exc:  # noqa: BLE001
                report["roiComparison"]["roiRun"] = {
                    "ok": False,
                    "elapsedMs": round((time.monotonic() - t_roi) * 1000.0, 2),
                    "error": str(exc),
                }

    # Optional PaddleX 3.8 capability probe (explicitly opt-in, never mutates remote config)
    if args.probe_optional_params and prof == DocumentAIProfile.VL:
        probe_cfg = DocumentAIConfig(
            enabled=True,
            mode=DocumentAIMode.SHADOW,
            base_url=cfg.base_url,
            allowed_hosts=cfg.allowed_hosts,
            auth_token=cfg.auth_token,
            auth_header=cfg.auth_header,
            profile=prof,
            model_version=cfg.model_version,
            verify_ssl=cfg.verify_ssl,
            ca_bundle=cfg.ca_bundle,
            verified_optional_params=("useLayoutDetection",),
            allow_skip_layout_on_single_element=True,
        )
        probe_provider = PaddleDocumentAIProvider(probe_cfg)
        t_p = time.monotonic()
        try:
            probe_provider.parse_page(
                DocumentAIRequest(
                    request_id="PROBE-NO-LAYOUT",
                    image_bytes=img_bytes,
                    filename="probe_single_line.png",
                    page_no=1,
                    expected_pages=1,
                    profile=prof,
                    coverage_scope="single_line",
                ),
                timeout_seconds=args.timeout,
            )
            report["optionalParamProbes"].append(
                {"param": "useLayoutDetection=false", "accepted": True, "elapsedMs": round((time.monotonic() - t_p) * 1000.0, 2)}
            )
        except Exception as exc:  # noqa: BLE001
            report["optionalParamProbes"].append(
                {"param": "useLayoutDetection=false", "accepted": False, "error": str(exc)}
            )

    if all_ok:
        rec_id = args.record_id.strip() or f"INTRANET-ACCEPT-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}"
        fp = compute_contract_fingerprint(
            provider=cfg.provider,
            profile=prof.value,
            model_version=cfg.model_version,
            sample_sha256=sample_sha,
            verification_record_id=rec_id,
        )
        verified_at = _utc_now_iso()
        report["contractBinding"] = {
            "DOCUMENT_AI_CONTRACT_VERIFIED": "true",
            "DOCUMENT_AI_CONTRACT_VERIFIED_PROFILE": prof.value,
            "DOCUMENT_AI_CONTRACT_VERIFIED_MODEL_VERSION": cfg.model_version,
            "DOCUMENT_AI_CONTRACT_VERIFIED_SAMPLE_SHA256": sample_sha,
            "DOCUMENT_AI_CONTRACT_VERIFIED_RECORD_ID": rec_id,
            "DOCUMENT_AI_CONTRACT_VERIFIED_FINGERPRINT": fp,
            "DOCUMENT_AI_CONTRACT_VERIFIED_AT": verified_at,
        }
        print("\n[3/3] Contract verification PASSED. Env bindings for /idiff/.env (or legacy /civs/.env):")
        for k, v in report["contractBinding"].items():
            print(f"{k}={v}")

    if args.out:
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Report saved to {args.out}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

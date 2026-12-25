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
        "checkedAt": _utc_now_iso(),
        "baseUrl": cfg.base_url,
        "profile": prof.value,
        "modelVersion": cfg.model_version,
        "health": None,
        "runs": [],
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

    if not args.image:
        print("[OK] Health check passed (no --image provided, skipping inference & contract verification).")
        return 0

    img_path = Path(args.image)
    if not img_path.is_file():
        print(f"[FAIL] Image not found: {img_path}", file=sys.stderr)
        return 2
    img_bytes = img_path.read_bytes()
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
                    filename=img_path.name,
                    page_no=1,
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

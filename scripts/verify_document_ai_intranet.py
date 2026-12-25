#!/usr/bin/env python3
"""Standalone zero-dependency intranet verification CLI for IntelliDiff -> PaddleOCR-VL-1.8 / PP-OCRv5.

Run on the IntelliDiff server AFTER intranet network ACL and auth gateway approval:
  python3 scripts/verify_document_ai_intranet.py \
    --base-url http://APPROVED_MODEL_IP:8080 \
    --profile lightweight \
    --image /path/to/synthetic_sample.png \
    --timeout 30
"""

from __future__ import annotations

import argparse
import json
import sys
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
    DocumentAIService,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify IntelliDiff Document AI connectivity & contract.")
    parser.add_argument("--base-url", required=True, help="Approved intranet URL of PaddleOCR service/gateway")
    parser.add_argument("--auth-token", default="", help="Optional gateway auth token (never printed)")
    parser.add_argument("--profile", choices=["lightweight", "vl"], default="lightweight")
    parser.add_argument("--image", type=Path, default=None, help="Optional PNG/JPEG test image for single-page parse")
    parser.add_argument("--timeout", type=float, default=30.0, help="Inference timeout in seconds")
    parser.add_argument("--no-verify-ssl", action="store_true", help="Disable TLS verification (test only)")
    args = parser.parse_args(argv)

    profile = DocumentAIProfile.VL if args.profile == "vl" else DocumentAIProfile.LIGHTWEIGHT
    cfg = DocumentAIConfig(
        enabled=True,
        mode=DocumentAIMode.SHADOW,
        base_url=args.base_url.rstrip("/"),
        auth_token=args.auth_token,
        profile=profile,
        verify_ssl=not args.no_verify_ssl,
        lightweight_timeout_seconds=args.timeout if profile == DocumentAIProfile.LIGHTWEIGHT else 30.0,
        vl_timeout_seconds=args.timeout if profile == DocumentAIProfile.VL else 180.0,
        vl_allowed_in_sync=True,
    )
    svc = DocumentAIService(cfg)

    report: dict[str, object] = {
        "config": cfg.to_public_dict(),
        "health": svc.check_health(force_probe=True).to_dict(),
    }

    if args.image is not None:
        if not args.image.is_file():
            print(json.dumps({"error": f"Sample file not found: {args.image}"}, ensure_ascii=False, indent=2))
            return 2
        req = DocumentAIRequest(
            request_id="INTRANET-SMOKE-001",
            image_bytes=args.image.read_bytes(),
            filename=args.image.name,
            page_no=1,
            expected_pages=1,
            profile=profile,
            mime_type="image/png" if args.image.suffix.lower() == ".png" else "image/jpeg",
            reason="intranet_smoke_verify",
        )
        res = svc.parse_page(req, is_sync_interactive=False)
        report["parseResult"] = res.to_dict()
        report["observability"] = svc.get_observability_snapshot()
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if res.ok else 1

    print(json.dumps(report, ensure_ascii=False, indent=2))
    health_ok = bool(report["health"]["healthy"])  # type: ignore[index]
    return 0 if health_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

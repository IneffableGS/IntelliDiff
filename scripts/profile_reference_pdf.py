#!/usr/bin/env python3
"""Local deterministic Reference PDF Profiler CLI (privacy-safe, zero raw PII output)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BACKEND_DIR = _REPO_ROOT / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.services.document_ai.profiler import (  # noqa: E402
    profile_pdf_document,
    render_profile_route_report_html,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="IntelliDiff Deterministic Reference PDF Profiler (Zero-PII)")
    parser.add_argument("--pdf", required=True, help="Local PDF path to analyze")
    parser.add_argument(
        "--role",
        choices=("authoritative_reference", "template_profile_reference"),
        default="template_profile_reference",
    )
    parser.add_argument("--template-id", default="", help="Optional template ID")
    parser.add_argument("--template-version", default="1.0.0")
    parser.add_argument("--dpi", type=int, default=150)
    parser.add_argument("--out-json", default="", help="Write sanitized profile JSON")
    parser.add_argument("--out-html", default="", help="Write visual SVG wireframe HTML route report")
    parser.add_argument("--compact-stdout", action="store_true", help="Print compact summary without full region list")
    args = parser.parse_args()

    profile = profile_pdf_document(
        args.pdf,
        baseline_role=args.role,
        template_id=args.template_id,
        template_version=args.template_version,
        render_dpi=args.dpi,
    )
    data = profile.to_dict()

    if args.out_json:
        out_j = Path(args.out_json)
        out_j.parent.mkdir(parents=True, exist_ok=True)
        out_j.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.out_html:
        out_h = Path(args.out_html)
        out_h.parent.mkdir(parents=True, exist_ok=True)
        out_h.write_text(render_profile_route_report_html(profile), encoding="utf-8")

    if args.compact_stdout:
        summary = {k: v for k, v in data.items() if k != "pages"}
        summary["pageSummaries"] = [
            {
                "pageNo": p["pageNo"],
                "size": f"{p['widthPt']}x{p['heightPt']}",
                "rot": p["rotation"],
                "cat": p["pageCategory"],
                "route": p["recommendedPageRoute"],
                "textHealth": p["textLayerHealth"]["score"],
                "textGrade": p["textLayerHealth"]["grade"],
                "chars": p["textLayerHealth"]["charCount"],
                "digits": p["textLayerHealth"]["digitCharCount"],
                "smallRatio": p["textLayerHealth"]["smallFontCharRatio"],
                "missCmap": p["fontSummary"]["missingToUnicodeCount"],
                "tables": p["tableSummary"]["tableCount"],
                "mergedTbl": p["tableSummary"]["mergedCellTableCount"],
                "crossTbl": p["tableSummary"]["crossPageContinuationCue"],
                "imgs": p["xobjectSummary"]["imageCount"],
                "safeImgs": p["xobjectSummary"]["safeDirectExtractCount"],
                "imgCov": p["xobjectSummary"]["totalCoverageRatio"],
                "minImgDpi": p["xobjectSummary"]["minEffectiveDpi"],
                "draws": p["vectorSummary"]["drawingCount"],
                "denseVec": p["vectorSummary"]["denseNonTableVectorClusters"],
                "redSeals": p["visualSignals"]["redSealCount"],
                "blueMasks": p["visualSignals"]["blueRedactionMaskCount"],
                "txtUnderBlue": p["visualSignals"]["textUnderBlueMaskCount"],
                "uncovInk": p["visualSignals"]["uncoveredInkRatio"],
                "tags": p["publicSectionTags"],
                "routes": p["routeDistribution"],
                "ms": p["profilingTimingsMs"]["totalMs"],
            }
            for p in data["pages"]
        ]
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

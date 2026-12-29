#!/usr/bin/env python3
"""External Authorized Sample Registration & Ground-Truth Annotation Template Generator (Phase 4-Final).

Scans an external directory outside Git (`<samples-dir>/<sampleId>/{old.pdf,new.pdf}`),
computes exact PDF SHA-256 digests and page counts, writes `<out-dir>/registry.json`,
and generates blank human annotation templates under `<out-dir>/ground_truth/<sampleId>.json`
without overwriting existing human annotations.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _page_count(path: Path) -> int:
    import pymupdf

    doc = pymupdf.open(str(path))
    try:
        return int(doc.page_count)
    finally:
        doc.close()


def import_external_samples(
    samples_dir: Path,
    out_dir: Path,
    *,
    doc_type: str = "policy_contract",
    overwrite_templates: bool = False,
) -> dict[str, Any]:
    if not samples_dir.is_dir():
        raise FileNotFoundError(f"外部样本目录不存在：{samples_dir}")

    gt_dir = out_dir / "ground_truth"
    gt_dir.mkdir(parents=True, exist_ok=True)

    entries: list[dict[str, Any]] = []
    created_templates = 0

    for sub in sorted(samples_dir.iterdir()):
        if not sub.is_dir():
            continue
        old_pdf = sub / "old.pdf"
        new_pdf = sub / "new.pdf"
        if not (old_pdf.is_file() and new_pdf.is_file()):
            continue

        sid = sub.name
        old_sha = _sha256(old_pdf)
        new_sha = _sha256(new_pdf)
        old_pages = _page_count(old_pdf)
        new_pages = _page_count(new_pdf)
        page_count = max(old_pages, new_pages)

        entries.append(
            {
                "sampleId": sid,
                "scenario": "authorized_intranet_sample",
                "title": sid,
                "docType": doc_type,
                "pageCount": page_count,
                "oldPdfSha256": old_sha,
                "newPdfSha256": new_sha,
                "oldPageCount": old_pages,
                "newPageCount": new_pages,
                "groundTruthFile": f"ground_truth/{sid}.json",
                "synthetic": False,
                "piiSanitizedConfirmedBy": "",
            }
        )

        gt_path = gt_dir / f"{sid}.json"
        if overwrite_templates or not gt_path.exists():
            tpl = {
                "sampleId": sid,
                "scenario": "authorized_intranet_sample",
                "docType": doc_type,
                "oldPdfSha256": old_sha,
                "newPdfSha256": new_sha,
                "pageCount": page_count,
                "annotatedBy": "",
                "reviewedBy": "",
                "expectedDifficultPages": [],
                "referenceNewText": "",
                "expectedNewFields": {},
                "expectedNewNumbers": [],
                "expectedNewTableRows": [],
                "expectedDiffs": [
                    {
                        "diffId": "EXAMPLE-DIFF-01",
                        "pageNo": 1,
                        "oldToken": "",
                        "newToken": "",
                        "category": "numeric_or_clause_or_table",
                    }
                ],
                "notes": "请人工核对脱敏 PDF 后填写真实标注，切勿将真实保单文件提交至 Git。",
            }
            gt_path.write_text(json.dumps(tpl, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            created_templates += 1

    registry = {
        "schemaVersion": "docai-benchmark-registry-v2.0",
        "benchmarkVersion": f"intranet-{datetime.now(timezone.utc):%Y%m%d}",
        "generatedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "protectedBaselineUntouched": True,
        "samplesRoot": str(samples_dir),
        "sampleCount": len(entries),
        "createdTemplates": created_templates,
        "samples": entries,
    }
    (out_dir / "registry.json").write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return registry


def main() -> int:
    parser = argparse.ArgumentParser(description="Register external authorized PDF samples and generate GT templates")
    parser.add_argument("--samples-dir", required=True, help="External directory containing <sampleId>/{old.pdf,new.pdf}")
    parser.add_argument("--out-dir", required=True, help="Output directory for registry.json and ground_truth/*.json")
    parser.add_argument("--doc-type", choices=("policy_contract", "product_manual", "generic_doc"), default="policy_contract")
    parser.add_argument("--overwrite-templates", action="store_true")
    args = parser.parse_args()

    reg = import_external_samples(
        Path(args.samples_dir),
        Path(args.out_dir),
        doc_type=args.doc_type,
        overwrite_templates=bool(args.overwrite_templates),
    )
    print(json.dumps({"sampleCount": reg["sampleCount"], "createdTemplates": reg["createdTemplates"], "registry": str(Path(args.out_dir) / "registry.json")}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

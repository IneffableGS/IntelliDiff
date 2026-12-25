#!/usr/bin/env python3
"""Build the standalone Phase 4-Final Intranet Acceptance Toolkit Archive (+ .sha256).

Packages all 8 intranet QA deliverables into `dist-offline/idiff-phase4-intranet-acceptance-kit.tar.gz`
with Unix LF normalization, `SHA256SUMS`, zero real PDFs, zero secrets, and zero extra dependencies.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

KIT_FILES: tuple[str, ...] = (
    # 1. Real API contract verification CLI
    "scripts/verify_document_ai_intranet.py",
    # 2. Controlled A/B/C/D/E real/recorded/simulated benchmark CLI
    "scripts/run_document_ai_benchmark.py",
    # 3. External sample registration & GT annotation template generator
    "scripts/import_benchmark_samples.py",
    # 4. Linux POSIX flock & Test MySQL concurrency verifier (IV-06)
    "scripts/verify_intranet_linux_mysql.py",
    # 5. Host CPU / Memory / Swap telemetry sampler (IV-03)
    "scripts/collect_host_telemetry.py",
    # 6. Env template (default OFF)
    "deploy/document-ai.env.example",
    # 7. Strategy, evaluation & benchmark metadata (standalone Python modules & synthetic spec)
    "backend/app/services/document_ai/strategy/__init__.py",
    "backend/app/services/document_ai/strategy/page_router.py",
    "backend/app/services/document_ai/strategy/insurance_domain.py",
    "backend/app/services/document_ai/strategy/evidence_cross_verifier.py",
    "backend/app/services/document_ai/evaluation/__init__.py",
    "backend/app/services/document_ai/evaluation/metrics.py",
    "backend/app/services/document_ai/evaluation/providers.py",
    "backend/app/services/document_ai/evaluation/experiment_runner.py",
    "backend/benchmarks/__init__.py",
    "backend/benchmarks/document_ai_benchmark/__init__.py",
    "backend/benchmarks/document_ai_benchmark/build_benchmark.py",
    "backend/benchmarks/document_ai_benchmark/registry.json",
    "backend/benchmarks/document_ai_benchmark/configs/experiments.json",
    "backend/benchmarks/document_ai_benchmark/ground_truth/DAI-BM-001.json",
    "backend/benchmarks/document_ai_benchmark/ground_truth/DAI-BM-002.json",
    "backend/benchmarks/document_ai_benchmark/ground_truth/DAI-BM-003.json",
    "backend/benchmarks/document_ai_benchmark/ground_truth/DAI-BM-004.json",
    "backend/benchmarks/document_ai_benchmark/ground_truth/DAI-BM-005.json",
    "backend/benchmarks/document_ai_benchmark/ground_truth/DAI-BM-006.json",
    "backend/benchmarks/document_ai_benchmark/ground_truth/DAI-BM-007.json",
    "backend/benchmarks/document_ai_benchmark/ground_truth/DAI-BM-008.json",
    # 8. Complete docs, templates & IV-01..IV-07 acceptance checklist
    "docs/PADDLEOCR_VL_INTEGRATION.md",
    "docs/phase4a/INTELLIGENT_VERIFICATION_STRATEGY.md",
    "docs/phase4a/DOCUMENT_AI_BENCHMARK_SPEC.md",
    "docs/phase4a/CONTROLLED_EXPERIMENT_RUNBOOK.md",
    "docs/phase4a/INTRANET_MODEL_VALIDATION_CHECKLIST.md",
    "docs/phase4a/AI_BUSINESS_VALUE_REPORT_TEMPLATE.md",
)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def build_kit(out_dir: Path | None = None) -> dict[str, object]:
    dest_root = out_dir or (REPO_ROOT / "dist-offline")
    dest_root.mkdir(parents=True, exist_ok=True)
    archive_name = "idiff-phase4-intranet-acceptance-kit.tar.gz"
    archive_path = dest_root / archive_name
    sha_path = dest_root / f"{archive_name}.sha256"

    with tempfile.TemporaryDirectory(prefix="idiff_kit_") as tmp_str:
        stage = Path(tmp_str) / "idiff-phase4-intranet-acceptance-kit"
        stage.mkdir(parents=True, exist_ok=True)

        sum_lines: list[str] = []
        for rel in KIT_FILES:
            src = REPO_ROOT / rel
            if not src.is_file():
                raise FileNotFoundError(f"Missing kit file: {rel}")
            dst = stage / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            data = src.read_bytes().replace(b"\r\n", b"\n")
            dst.write_bytes(data)
            sum_lines.append(f"{_sha256(dst)}  {rel}")

        manifest = {
            "schemaVersion": "idiff-intranet-acceptance-kit-v1.0",
            "builtAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "fileCount": len(KIT_FILES),
            "defaultDocumentAiEnabled": False,
            "files": list(KIT_FILES),
        }
        manifest_path = stage / "KIT_MANIFEST.json"
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        sum_lines.append(f"{_sha256(manifest_path)}  KIT_MANIFEST.json")
        (stage / "SHA256SUMS").write_text("\n".join(sorted(sum_lines)) + "\n", encoding="utf-8")

        with tarfile.open(archive_path, "w:gz") as tf:
            tf.add(stage, arcname=stage.name)

    digest = _sha256(archive_path)
    sha_path.write_text(f"{digest}  {archive_name}\n", encoding="utf-8")
    return {
        "archivePath": str(archive_path),
        "sha256Path": str(sha_path),
        "sizeBytes": archive_path.stat().st_size,
        "sha256": digest,
        "fileCount": len(KIT_FILES) + 2,
    }


if __name__ == "__main__":
    print(json.dumps(build_kit(), ensure_ascii=False, indent=2))

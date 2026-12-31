#!/usr/bin/env python3
"""Build self-contained air-gapped Linux x86_64 Full & Incremental Upgrade Tarballs for IntelliDiff (瑞智核芯 • 智核比对).

Strictly excludes Docker/Compose files, Windows wheels, real PDFs, secrets (.env),
local databases (.data), virtualenvs, and dev/test caches.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib

DEFAULT_ROOT = pathlib.Path(__file__).resolve().parents[1]

EXTERNAL_CDN_PATTERNS = (
    r"fonts\.googleapis\.com",
    r"fonts\.gstatic\.com",
    r"cdn\.jsdelivr\.net",
    r"fontsapi\.zeoseven\.com",
    r"unpkg\.com",
    r"cdnjs\.cloudflare\.com",
)

DOCKER_EXCLUDE_NAMES = {
    "Dockerfile.backend",
    "Dockerfile.frontend",
    "docker-compose.yml",
    "docker-compose.oracle-thick.yml",
    "docker-entrypoint.sh",
    "offline-docker-verify.sh",
    ".env",
    "__pycache__",
}

OCR_MODEL_FILES = (
    "det/inference.pdmodel",
    "det/inference.pdiparams",
    "rec/inference.pdmodel",
    "rec/inference.pdiparams",
    "cls/inference.pdmodel",
    "cls/inference.pdiparams",
    "ppocr_keys_v1.txt",
)

OCR_REQUIRED_WHEELS = (
    "paddlepaddle-",
    "paddleocr-",
    "rapidocr_onnxruntime-",
    "onnxruntime-",
    "protobuf-",
    "scipy-",
    "scikit_image-",
    "shapely-",
    "pyclipper-",
    "lmdb-",
    "albumentations-",
    "opencv_python_headless-",
    "pillow-",
    "cryptography-",
    "alembic-",
    "pymupdf-",
    "pypdfium2-",
)

FORBIDDEN_ARCHIVE_PATTERNS = (
    re.compile(r"(^|/)(\.env|\.data|oldContracts|newContracts|reference-corpus|node_modules|\.venv|__pycache__)(/|$)"),
    re.compile(r"\.pdf$", re.IGNORECASE),
    re.compile(r"(win32|win_amd64|macosx).*\.whl$", re.IGNORECASE),
    re.compile(r"(^|/)(Dockerfile\.|docker-compose|docker-entrypoint\.sh|offline-docker-verify\.sh)"),
)

DEPLOY_DOCS = (
    "DEPLOY_OFFLINE_LINUX.md",
    "INTRANET_ACCEPTANCE_1.0.0.md",
    "OFFLINE_VERIFICATION_REPORT.md",
    "core-fields-reference.md",
    "mysql-schema.sql",
    "mysql-migration-v2.sql",
    "mysql-migration-v2-rollback.sql",
    "mysql-migration-v2.1-users-org-rbac.sql",
    "mysql-migration-v2.2-users-email-report-push.sql",
    "mysql-migration-v3.sql",
    "mysql-migration-v3-rollback.sql",
    "batch-s3-layout.md",
    "ai-base-scene-prompts.md",
    "ai-matrix-audit.md",
    "PADDLEOCR_VL_INTEGRATION.md",
    "DOCUMENT_AI_PERF_V2_REPORT.md",
    "DOCUMENT_AI_V2_AUDIT_AND_INTRANET_ACCEPTANCE.md",
    "DOCUMENT_AI_V3_ARCHITECTURE_AND_BENCHMARK.md",
    "PDF_STRICT_VERIFICATION_ENGINE_REPORT.md",
    "PDF_STRICT_AUDIT_DPI_TIERED_AND_CANCEL.md",
    "PADDLE_CPU_BOTTLENECK_RESEARCH.md",
    "PADDLEOCR_VL_INTRANET_FIELD_RUNBOOK.md",
)

AUDIT_DOCS = (
    "GATE_B_EVIDENCE_AND_APPROVAL_PACKAGE.md",
    "PHASE3_V1_V2_V3_ACCEPTANCE_RUNBOOK.md",
    "OFFLINE_DEPENDENCIES_MANIFEST.json",
    "PADDLEOCR_VL_INDEPENDENT_AUDIT_AND_REMEDIATION_REPORT.md",
    "PADDLEOCR_VL_INTRANET_ACCEPTANCE_RECORD_TEMPLATE.md",
)

RUNTIME_SCRIPTS = (
    "doctor.py",
    "doctor_diagnose.py",
    "migrate_sqlite_to_mysql.py",
    "ocr_smoke_test.py",
    "generate_build_manifest.py",
    "pilot_v1_evaluator.py",
    "intranet_v2_drill.py",
    "target_v3_perf_acceptance.py",
    "verify_manual_batch_rerun.py",
    "verify_document_ai_intranet.py",
    "verify_intranet_linux_mysql.py",
    "collect_paddle_contract_evidence.py",
    "profile_reference_pdf.py",
    "profile_paddle_cpu_bottleneck.sh",
)

# Verified via AST import graph: `backend/app/services/document_ai/evaluation` has ZERO
# online `app.*` callers (only offline research/ablation CLIs). `strategy/` is RETAINED
# because `roi_renderer.py` & `router_v2.py` -> `insurance_domain.py` -> `page_router.py`.
RUNTIME_EXCLUDED_APP_SUBPATHS = (
    "services/document_ai/evaluation",
)


def _sha256(path: pathlib.Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _to_lf(path: pathlib.Path) -> None:
    data = path.read_bytes()
    normalized = data.replace(b"\r\n", b"\n")
    if normalized != data:
        path.write_bytes(normalized)


def _copy_tree(src: pathlib.Path, dst: pathlib.Path, *, ignore_names: set[str] | None = None) -> None:
    ignore_names = ignore_names or set()

    def _ignore(_dir: str, names: list[str]) -> set[str]:
        return {n for n in names if n in ignore_names}

    shutil.copytree(src, dst, ignore=_ignore, dirs_exist_ok=True)


def _verify_dist(dist_dir: pathlib.Path) -> None:
    required = [
        dist_dir / "index.html",
        dist_dir / "fonts" / "fonts.css",
        dist_dir / "fonts" / "huiwen-mincho" / "result.css",
        dist_dir / "fonts" / "genwanmin2" / "result.css",
        dist_dir / "pdfjs" / "pdf.worker.min.mjs",
        dist_dir / "tesseract" / "worker.min.js",
        dist_dir / "tesseract" / "lang-data" / "chi_sim.traineddata.gz",
        dist_dir / "tesseract" / "lang-data" / "eng.traineddata.gz",
    ]
    for req in required:
        if not req.is_file():
            raise RuntimeError(f"Missing required dist asset: {req}")
    html = (dist_dir / "index.html").read_text(encoding="utf-8")
    for pat in EXTERNAL_CDN_PATTERNS:
        if re.search(pat, html):
            raise RuntimeError(f"dist/index.html still references external CDN: {pat}")
    for css_file in (dist_dir / "fonts").rglob("*.css"):
        txt = css_file.read_text(encoding="utf-8")
        if re.search(r"url\(['\"\s]*https?://", txt):
            raise RuntimeError(f"External URL found in {css_file}")


def _verify_wheels_and_ocr(assets_root: pathlib.Path, wheels_dir: pathlib.Path) -> int:
    whls = sorted(wheels_dir.glob("*.whl"))
    if not whls:
        raise RuntimeError(f"No .whl files found in {wheels_dir}")
    bad = [w.name for w in whls if re.search(r"(win32|win_amd64|macosx)", w.name, re.IGNORECASE)]
    if bad:
        raise RuntimeError(f"Non-Linux wheels detected in wheelhouse: {bad}")
    names = [w.name.lower() for w in whls]
    missing_wheels = [p for p in OCR_REQUIRED_WHEELS if not any(n.startswith(p) for n in names)]
    if missing_wheels:
        raise RuntimeError(f"Missing required Linux wheels in {wheels_dir}: {missing_wheels}")
    model_dir = assets_root / "backend" / "vendor" / "paddleocr"
    missing_models = [n for n in OCR_MODEL_FILES if not (model_dir / n).is_file()]
    if missing_models:
        raise RuntimeError(f"Missing OCR model files in {model_dir}: {missing_models}")
    gomp = assets_root / "backend" / "vendor" / "syslibs" / "x86_64" / "libgomp.so.1"
    if not gomp.is_file():
        raise RuntimeError(f"Missing bundled libgomp.so.1: {gomp}")
    return len(whls)


def _assert_clean_stage(stage_dir: pathlib.Path) -> None:
    violations: list[str] = []
    for p in stage_dir.rglob("*"):
        rel = p.relative_to(stage_dir).as_posix()
        for pat in FORBIDDEN_ARCHIVE_PATTERNS:
            if pat.search(rel):
                violations.append(rel)
                break
    if violations:
        raise RuntimeError(f"Forbidden files detected in stage {stage_dir}: {violations[:10]}")


def _git_build_identity(src_root: pathlib.Path, engine_version: str) -> dict:
    try:
        sha = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=str(src_root), stderr=subprocess.DEVNULL
        ).decode("utf-8").strip()
        dirty = bool(
            subprocess.check_output(
                ["git", "status", "--porcelain"], cwd=str(src_root), stderr=subprocess.DEVNULL
            ).decode("utf-8").strip()
        )
    except Exception:
        sha = None
        dirty = True
    return {
        "schemaVersion": "build-manifest-v1.0",
        "engineVersion": engine_version,
        "gitCommitSha": sha,
        "dirty": dirty,
        "buildTimestamp": datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
    }


def _stage_common_runtime(src_root: pathlib.Path, dist_src: pathlib.Path, stage_dir: pathlib.Path, build_manifest: dict) -> str:
    _copy_tree(dist_src, stage_dir / "dist")
    for directory in ("app", "alembic"):
        _copy_tree(
            src_root / "backend" / directory,
            stage_dir / "backend" / directory,
            ignore_names={"__pycache__", ".env"},
        )
    # DEF-06: Exclude verified non-runtime research/evaluation packages from formal offline runtime bundles
    for rel_sub in RUNTIME_EXCLUDED_APP_SUBPATHS:
        excl_path = stage_dir / "backend" / "app" / rel_sub
        if excl_path.exists():
            shutil.rmtree(excl_path)
    for filename in ("pyproject.toml", "alembic.ini"):
        shutil.copy2(src_root / "backend" / filename, stage_dir / "backend" / filename)

    (stage_dir / "docs" / "audit").mkdir(parents=True, exist_ok=True)
    for doc_name in DEPLOY_DOCS:
        p = src_root / "docs" / doc_name
        if not p.is_file():
            raise RuntimeError(f"Missing required deploy doc: {p}")
        shutil.copy2(p, stage_dir / "docs" / doc_name)
    for doc_name in AUDIT_DOCS:
        p = src_root / "docs" / "audit" / doc_name
        if p.is_file():
            shutil.copy2(p, stage_dir / "docs" / "audit" / doc_name)
    shutil.copy2(src_root / "docs" / "DEPLOY_OFFLINE_LINUX.md", stage_dir / "DEPLOY_OFFLINE_LINUX.md")
    root_arch = src_root / "ARCHITECTURE.md"
    if root_arch.is_file():
        shutil.copy2(root_arch, stage_dir / "ARCHITECTURE.md")

    (stage_dir / "scripts").mkdir(parents=True, exist_ok=True)
    for sc in RUNTIME_SCRIPTS:
        p = src_root / "scripts" / sc
        if p.is_file():
            shutil.copy2(p, stage_dir / "scripts" / sc)

    _copy_tree(src_root / "deploy", stage_dir / "deploy", ignore_names=DOCKER_EXCLUDE_NAMES)
    shutil.copy2(src_root / "start.sh", stage_dir / "start.sh")
    shutil.copy2(src_root / ".env.example", stage_dir / ".env.example")

    for sh in [stage_dir / "start.sh", *stage_dir.glob("deploy/*.sh"), *stage_dir.glob("scripts/*.sh")]:
        if sh.is_file():
            _to_lf(sh)

    (stage_dir / "BUILD_MANIFEST.json").write_bytes(
        (json.dumps(build_manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    )

    backend_ver = tomllib.loads((stage_dir / "backend" / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    frontend_ver = json.loads((src_root / "package.json").read_text(encoding="utf-8"))["version"]
    if backend_ver != frontend_ver:
        raise RuntimeError(f"Version mismatch: backend={backend_ver} vs frontend={frontend_ver}")
    return backend_ver


def _write_checksums_and_tar(stage_dir: pathlib.Path, stage_name: str, archive_path: pathlib.Path, extra_meta: dict) -> dict:
    _assert_clean_stage(stage_dir)
    entries = [
        f"{_sha256(path)}  {path.relative_to(stage_dir).as_posix()}\n"
        for path in sorted(stage_dir.rglob("*"))
        if path.is_file()
    ]
    payload_id = hashlib.sha256("".join(entries).encode("utf-8")).hexdigest()
    release = dict(extra_meta)
    release["payloadSha256"] = payload_id
    release["bundleVersion"] = f"{extra_meta['applicationVersion']}+{payload_id[:12]}"
    rel_file = stage_dir / "RELEASE.json"
    rel_file.write_bytes((json.dumps(release, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    entries.append(f"{_sha256(rel_file)}  RELEASE.json\n")
    (stage_dir / "SHA256SUMS").write_bytes("".join(entries).encode("utf-8"))

    def _tar_filter(info: tarfile.TarInfo) -> tarfile.TarInfo:
        if info.name.endswith(".sh"):
            info.mode = 0o755
        return info

    tmp = archive_path.with_suffix(".tmp")
    with tarfile.open(tmp, "w:gz", compresslevel=6) as tf:
        tf.add(stage_dir, arcname=stage_name, filter=_tar_filter)
    digest = _sha256(tmp)
    tmp.replace(archive_path)
    sha_path = archive_path.parent / f"{archive_path.name}.sha256"
    sha_path.write_bytes(f"{digest}  {archive_path.name}\n".encode("utf-8"))
    return {
        "archivePath": str(archive_path),
        "sha256Path": str(sha_path),
        "sizeBytes": archive_path.stat().st_size,
        "sha256": digest,
        "bundleVersion": release["bundleVersion"],
        "fileCount": len(entries),
    }


def _run_release_quality_gate(src_root: pathlib.Path, *, skip_build: bool, full_tests: bool) -> dict:
    """Run mandatory frontend & backend automated test gates before formal offline packaging."""
    npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
    if skip_build:
        print("[gate] Running frontend typecheck + unit tests ...", flush=True)
        subprocess.run([npm_cmd, "run", "typecheck"], cwd=str(src_root), check=True)
        subprocess.run([npm_cmd, "test"], cwd=str(src_root), check=True)
    else:
        print("[gate] Running npm run check (typecheck + test + build) ...", flush=True)
        subprocess.run([npm_cmd, "run", "check"], cwd=str(src_root), check=True)

    backend_dir = src_root / "backend"
    venv_py = backend_dir / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    py_exe = str(venv_py) if venv_py.is_file() else sys.executable
    if full_tests:
        pytest_args = [py_exe, "-m", "pytest", "-q", "--tb=short"]
        scope = "full"
    else:
        # Fast mandatory release contract & security gate (RBAC, OpenAPI snapshot, schema/Alembic, AI boundary,
        # security bombs, offline doctor, and deploy alignment).
        pytest_args = [
            py_exe,
            "-m",
            "pytest",
            "-q",
            "--tb=short",
            "tests/test_ai_matrix_boundary.py",
            "tests/test_offline_doctor.py",
            "tests/test_schema_migrate.py",
            "tests/test_schema_migrate_critical.py",
            "tests/test_schema_migrate_safety.py",
            "tests/test_track_c1_migration_chain_and_doctor.py",
            "tests/test_track_o1_deploy_and_s3.py",
            "tests/test_track_s1_rbac_and_sessions.py",
            "tests/test_track_t1_openapi_and_e2e_contract.py",
            "tests/test_document_ai_integration.py",
            "tests/test_document_ai_phase2.py",
            "tests/test_document_ai_phase2_final.py",
            "tests/test_document_ai_perf_v2.py",
            "tests/test_document_ai_intranet_cli.py",
            "tests/test_document_ai_audit_remediation.py",
            "tests/test_document_ai_v3_profiler_and_prescreen.py",
            "tests/test_document_ai_v3_roi_and_coords.py",
            "tests/test_document_ai_v3_tiered_cache.py",
            "tests/test_document_ai_v3_router_and_fusion.py",
            "tests/test_document_ai_v3_acceptance_gates.py",
            "tests/test_document_ai_v31_audit_and_optimizations.py",
            "tests/test_document_ai_v31_final_gate.py",
            "tests/test_pdf_strict_verification.py",
            "tests/test_page_mapping_accuracy.py",
            "tests/test_unified_compare_cancellation.py",
            "tests/test_cross_process_cancellation.py",
            "tests/test_health.py",
            "tests/test_roadmap.py",
            "tests/test_compare_platform_api.py",
            "tests/test_compare_engines_phase2_3.py",
            "tests/test_multi_format_accuracy_and_security.py",
        ]
        scope = "release_contract_gate"
    print(f"[gate] Running backend pytest ({scope}) ...", flush=True)
    subprocess.run(pytest_args, cwd=str(backend_dir), check=True)
    return {"testsVerified": True, "testGateScope": scope}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-dir", default=str(DEFAULT_ROOT), help="Clean git checkout directory for source code")
    parser.add_argument("--assets-dir", default=str(DEFAULT_ROOT), help="Directory containing vendor/wheels, paddleocr, syslibs, offline_wheels")
    parser.add_argument("--dist-dir", default=str(DEFAULT_ROOT / "dist"), help="Pre-built frontend dist/ directory")
    parser.add_argument("--out-dir", default=str(DEFAULT_ROOT / "dist-offline"), help="Output directory for tarballs")
    parser.add_argument("--engine-version", default="engine-v3.1-recovery-rc1")
    parser.add_argument("--skip-build", action="store_true")
    parser.add_argument("--full-tests", action="store_true", help="Run full backend pytest suite instead of fast release contract gate")
    parser.add_argument("--skip-tests", action="store_true", help="EMERGENCY ONLY: bypass test gate and record testsVerified=false in manifests")
    args = parser.parse_args(argv)

    src_root = pathlib.Path(args.source_dir).resolve()
    assets_root = pathlib.Path(args.assets_dir).resolve()
    dist_src = pathlib.Path(args.dist_dir).resolve()
    out_dir = pathlib.Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.skip_tests:
        print("[gate] WARNING: --skip-tests specified; BUILD_MANIFEST.json/RELEASE.json will record testsVerified=false", file=sys.stderr, flush=True)
        gate_meta = {"testsVerified": False, "testGateScope": "skipped"}
        if not args.skip_build:
            npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
            subprocess.run([npm_cmd, "run", "build"], cwd=str(src_root), check=True)
            dist_src = src_root / "dist"
    else:
        gate_meta = _run_release_quality_gate(src_root, skip_build=args.skip_build, full_tests=args.full_tests)
        if not args.skip_build:
            dist_src = src_root / "dist"

    _verify_dist(dist_src)
    build_manifest = _git_build_identity(src_root, args.engine_version)
    build_manifest.update(gate_meta)

    # 1. Full Offline Deployment Tarball
    full_stage_name = "idiff-linux-x86_64-offline-full"
    full_stage = out_dir / f".stage-{full_stage_name}"
    if full_stage.exists():
        shutil.rmtree(full_stage)
    full_stage.mkdir(parents=True)

    version = _stage_common_runtime(src_root, dist_src, full_stage, build_manifest)
    for directory in ("vendor/paddleocr", "vendor/syslibs"):
        _copy_tree(assets_root / "backend" / directory, full_stage / "backend" / directory, ignore_names={"__pycache__"})

    wheel_src = assets_root / "backend" / "vendor" / "wheels"
    wheel_dst = full_stage / "backend" / "vendor" / "wheels"
    wheel_dst.mkdir(parents=True, exist_ok=True)
    for whl in sorted(wheel_src.glob("*.whl")):
        shutil.copy2(whl, wheel_dst / whl.name)
    whl_count = _verify_wheels_and_ocr(assets_root, wheel_dst)

    py_tar = assets_root / "offline_wheels" / "python-3.11.18-linux-x86_64.tar.gz"
    if not py_tar.is_file():
        py_tar = assets_root / "backend" / "vendor" / "python-3.11.18-linux-x86_64.tar.gz"
    if not py_tar.is_file():
        raise RuntimeError(f"Missing bundled Python archive: {py_tar}")
    (full_stage / "vendor").mkdir(parents=True, exist_ok=True)
    shutil.copy2(py_tar, full_stage / "vendor" / py_tar.name)

    full_archive = out_dir / f"idiff-{version}-linux-x86_64-offline-full.tar.gz"
    full_info = _write_checksums_and_tar(
        full_stage,
        full_stage_name,
        full_archive,
        {
            "packageType": "full",
            "productName": "IntelliDiff",
            "shortName": "idiff",
            "brandName": "瑞智核芯 • 智核比对",
            "serviceName": "idiff.service",
            "defaultDeployDir": "/idiff",
            "applicationVersion": version,
            "engineVersion": build_manifest["engineVersion"],
            "gitCommitSha": build_manifest["gitCommitSha"],
            "dirty": build_manifest["dirty"],
            "testsVerified": gate_meta["testsVerified"],
            "testGateScope": gate_meta["testGateScope"],
            "platform": "linux-x86_64",
            "minGlibc": "2.27",
            "pythonVersion": "3.11.18",
            "wheelCount": whl_count,
        },
    )
    shutil.rmtree(full_stage)

    # 2. Incremental Upgrade Tarball
    upg_stage_name = "idiff-linux-x86_64-offline-upgrade"
    upg_stage = out_dir / f".stage-{upg_stage_name}"
    if upg_stage.exists():
        shutil.rmtree(upg_stage)
    upg_stage.mkdir(parents=True)

    _stage_common_runtime(src_root, dist_src, upg_stage, build_manifest)
    upgrade_manifest = {
        "schemaVersion": "civs-upgrade-manifest-v1.0",
        "productName": "IntelliDiff",
        "shortName": "idiff",
        "brandName": "瑞智核芯 • 智核比对",
        "serviceName": "idiff.service",
        "defaultDeployDir": "/idiff",
        "applicationVersion": version,
        "releaseStage": "release_candidate",
        "supportedSourceVersions": ["1.0.0", "1.0.0-docai-off-rc1", "1.1.0-rc.1"],
        "engineVersion": build_manifest["engineVersion"],
        "gitCommitSha": build_manifest["gitCommitSha"],
        "dirty": build_manifest["dirty"],
        "replacedPaths": [
            "backend/app",
            "backend/alembic",
            "backend/alembic.ini",
            "backend/pyproject.toml",
            "dist",
            "deploy",
            "scripts",
            "docs",
            "start.sh",
            ".env.example",
            "DEPLOY_OFFLINE_LINUX.md",
            "ARCHITECTURE.md",
            "BUILD_MANIFEST.json",
            "UPGRADE_MANIFEST.json",
            "RELEASE.json",
        ],
        "preservedPaths": [
            ".env",
            ".data",
            "backend/.venv",
            "backend/vendor/wheels",
            "backend/vendor/paddleocr",
            "backend/vendor/syslibs",
            "vendor/python",
        ],
        "dependencyDelta": {
            "newPackagesRequired": [],
            "notes": "No new Python wheels, npm packages, OS RPMs, or MySQL DDL required for v1.1.0-rc.1 (Document AI V3.1 + Strict PDF Verification + P0 Dual-Track Page Mapping + Universal Cancel). Document AI remains strictly default OFF (DOCUMENT_AI_ENABLED=false, DOCUMENT_AI_MODE=off, DOCUMENT_AI_BATCH_ALLOWED=false, DOCUMENT_AI_VL_ALLOWED_IN_SYNC=false, DOCUMENT_AI_MAX_CONCURRENCY=1). 6/42 authorized PDF core files were updated for Strict PDF & P0 Page Mapping (36/42 unchanged). Pillow>=10.4, cryptography>=42, alembic>=1.14, httpx>=0.27, pymupdf, numpy, opencv-python-headless, scipy are already present in existing 99-wheel offline wheelhouse.",
        },
        "databaseMigrationRequired": {
            "alembicRevisions": [
                "20261213_0003",
                "20261213_0004",
                "20261213_0005",
                "20261213_0006",
                "20261213_0007",
                "20261214_0008",
                "20261217_0009",
                "20261222_0010",
                "20261222_0011",
            ],
            "recommendedSql": "docs/mysql-migration-v3.sql",
            "additionalSqls": [
                "docs/mysql-migration-v2.1-users-org-rbac.sql",
                "docs/mysql-migration-v2.2-users-email-report-push.sql",
            ],
            "rollbackSql": "docs/mysql-migration-v3-rollback.sql",
            "gateRequired": "Gate B DBA readonly SQL + approval required before executing alembic upgrade on production MySQL. Verify workbench_settings.schedule_time is VARCHAR(64) (run mysql-migration-v3.sql section 6b if still VARCHAR(5)) and verify only one active admin account exists (linbowen). For v2.1 (20261222_0010) and v2.2 (20261222_0011), prefer pre-upgrade mysqldump restore for rollback.",
            "externalDatabases": "NEVER run IntelliDiff Alembic migrations against external Oracle or external MySQL business databases.",
        },
        "newEnvVarsToReview": [
            "BATCH_PIPELINE_MODE=qingcloud_local",
            "BATCH_CRON=30 11,16 * * *",
            "BATCH_SCHEDULE_INTERVAL_MINUTES=1440",
            "BOOTSTRAP_ADMIN_EMAIL=linbowen@ruiinsurance.com",
            "BOOTSTRAP_ADMIN_ORG_NAME=总公司",
            "S3_QINGCLOUD_SCAN_ROOT=print-verify/inbound/new-pdf/",
            "VENDOR_PDF_DIR=/home/ruiapp/rzpdf",
            "MODEL_APP_ID=rizecore-aip",
            "MODEL_USER_INFO",
            "MODEL_SEND_APP_ID_HEADER=false",
            "MODEL_TIMEOUT_SECONDS=30",
            "SECRET_ENCRYPTION_KEY",
            "SECRET_ENCRYPTION_KID",
            "PDF_DOWNLOAD_ALLOWED_DOMAINS",
            "OCR_DET_MAX_SIDE_LEN=2000",
            "BATCH_ITEM_TIMEOUT_PER_SCAN_PAGE_SECONDS=8",
            "BATCH_ITEM_TIMEOUT_MAX_SECONDS=2400",
            "COMPARE_TIMEOUT_PER_SCAN_PAGE_SECONDS=8",
            "COMPARE_TIMEOUT_MAX_SECONDS=2400",
            "COOKIE_SECURE",
            "S3_BYPASS_PROXY",
            "S3_VERIFY_SSL",
            "S3_CA_BUNDLE",
            "DATABASE_POOL_RECYCLE_SECONDS=300",
            "DATABASE_AUTO_MIGRATE=false",
            "DOCUMENT_AI_ENABLED=false",
            "DOCUMENT_AI_MODE=off",
            "DOCUMENT_AI_BATCH_ALLOWED=false",
            "DOCUMENT_AI_VL_ALLOWED_IN_SYNC=false",
            "DOCUMENT_AI_MAX_CONCURRENCY=1",
        ],
    }
    (upg_stage / "UPGRADE_MANIFEST.json").write_bytes(
        (json.dumps(upgrade_manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    )
    upg_archive = out_dir / f"idiff-{version}-linux-x86_64-offline-upgrade.tar.gz"
    upg_info = _write_checksums_and_tar(
        upg_stage,
        upg_stage_name,
        upg_archive,
        {
            "packageType": "incremental_upgrade",
            "productName": "IntelliDiff",
            "shortName": "idiff",
            "brandName": "瑞智核芯 • 智核比对",
            "serviceName": "idiff.service",
            "defaultDeployDir": "/idiff",
            "applicationVersion": version,
            "engineVersion": build_manifest["engineVersion"],
            "gitCommitSha": build_manifest["gitCommitSha"],
            "dirty": build_manifest["dirty"],
            "testsVerified": gate_meta["testsVerified"],
            "testGateScope": gate_meta["testGateScope"],
            "platform": "linux-x86_64",
            "minGlibc": "2.27",
            "pythonVersion": "3.11.18",
        },
    )
    shutil.rmtree(upg_stage)

    summary = {"full": full_info, "upgrade": upg_info}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

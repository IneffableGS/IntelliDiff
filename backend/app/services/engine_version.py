"""Engine v3.1 Layer-3 real build identity & contract metadata (ADR-04 / Track E0).

Provides authoritative runtime build identity (`engineVersion`, `gitCommitSha`,
`buildTimestamp`, `dirty`, `buildManifest`) backed by `BUILD_MANIFEST.json` or
live Git metadata — never a hardcoded stale string like 'engine-v3.0-perf'.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

COVERAGE_CONTRACT_VERSION = "coverage-contract-v3.1"
IR_SCHEMA_VERSION = "diff-event-ir-v1.0"
DEFAULT_ENGINE_BASELINE = "engine-v3.1-recovery-candidate-20261214"

_REPO_ROOT = Path(__file__).resolve().parents[3]


def _manifest_candidates() -> list[Path]:
    env_path = (os.getenv("CIVS_BUILD_MANIFEST_PATH") or "").strip()
    out: list[Path] = []
    if env_path:
        out.append(Path(env_path))
    out.append(_REPO_ROOT / "BUILD_MANIFEST.json")
    out.append(_REPO_ROOT / "backend" / "BUILD_MANIFEST.json")
    return out


def _read_git_identity() -> tuple[str | None, bool | None]:
    try:
        sha = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=str(_REPO_ROOT),
            stderr=subprocess.DEVNULL,
            timeout=2.0,
        ).decode("utf-8").strip()
        dirty_out = subprocess.check_output(
            ["git", "status", "--porcelain"],
            cwd=str(_REPO_ROOT),
            stderr=subprocess.DEVNULL,
            timeout=2.0,
        ).decode("utf-8").strip()
        return sha or None, bool(dirty_out)
    except Exception:
        return None, None


def compute_runtime_config_hash(extra: dict[str, Any] | None = None) -> str:
    """Compute a deterministic non-secret SHA-256 digest (16 hex chars) of active comparison runtime config."""
    keys = (
        "PDF_COMPARE_MODE",
        "OCR_ENGINE_PREFERENCE",
        "OCR_DET_MAX_SIDE_LEN",
        "COMPARE_MAX_PAGES",
        "BATCH_PIPELINE_MODE",
        "CIVS_ENGINE_VERSION",
    )
    payload: dict[str, Any] = {k: os.getenv(k, "") for k in keys}
    payload["coverageContractVersion"] = COVERAGE_CONTRACT_VERSION
    payload["irSchemaVersion"] = IR_SCHEMA_VERSION
    if extra:
        for k, v in sorted(extra.items()):
            payload[str(k)] = v
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


@lru_cache(maxsize=4)
def resolve_build_identity(manifest_path_override: str | None = None) -> dict[str, Any]:
    """Resolve Layer-3 engine build identity from BUILD_MANIFEST.json or Git fallback."""
    cfg_hash = compute_runtime_config_hash()
    candidates = [Path(manifest_path_override)] if manifest_path_override else _manifest_candidates()
    for p in candidates:
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    engine_ver = str(data.get("engineVersion") or DEFAULT_ENGINE_BASELINE)
                    sha = data.get("gitCommitSha")
                    ts = data.get("buildTimestamp") or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
                    dirty = bool(data.get("dirty", False))
                    return {
                        "engineVersion": engine_ver,
                        "gitCommitSha": str(sha) if sha else None,
                        "buildTimestamp": str(ts),
                        "dirty": dirty,
                        "configHash": str(data.get("configHash") or cfg_hash),
                        "source": "build_manifest",
                        "manifestPath": p.name,
                        "buildManifest": data,
                    }
            except Exception:
                continue

    sha, dirty = _read_git_identity()
    now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    env_ver = (os.getenv("CIVS_ENGINE_VERSION") or DEFAULT_ENGINE_BASELINE).strip() or DEFAULT_ENGINE_BASELINE
    return {
        "engineVersion": f"{env_ver}+dev" if dirty else env_ver,
        "gitCommitSha": sha,
        "buildTimestamp": now_iso,
        "dirty": bool(dirty) if dirty is not None else True,
        "configHash": cfg_hash,
        "source": "git_runtime" if sha else "unverified_dev",
        "manifestPath": None,
        "buildManifest": None,
    }


def build_contract_metadata(summary: dict[str, Any] | None = None) -> dict[str, str]:
    cov_comp = summary.get("coverageCompleteness") if isinstance(summary, dict) else None
    cov_ver = (
        str(cov_comp.get("contractVersion"))
        if isinstance(cov_comp, dict) and cov_comp.get("contractVersion")
        else COVERAGE_CONTRACT_VERSION
    )
    return {
        "coverageContractVersion": cov_ver,
        "irSchemaVersion": IR_SCHEMA_VERSION,
    }

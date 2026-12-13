"""Generate BUILD_MANIFEST.json with real Git commit SHA, timestamp, and dirty status (ADR-04 / Track E0)."""

from __future__ import annotations

import argparse
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path


def generate_manifest(repo_root: Path, *, engine_version: str = "engine-v3.1-accuracy-rc1") -> dict:
    try:
        sha = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=str(repo_root), stderr=subprocess.DEVNULL
        ).decode("utf-8").strip()
        dirty = bool(
            subprocess.check_output(
                ["git", "status", "--porcelain"], cwd=str(repo_root), stderr=subprocess.DEVNULL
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
        "buildTimestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="BUILD_MANIFEST.json")
    parser.add_argument("--engine-version", default="engine-v3.1-accuracy-rc1")
    args = parser.parse_args(argv)
    repo_root = Path(__file__).resolve().parents[1]
    manifest = generate_manifest(repo_root, engine_version=args.engine_version)
    out_path = (repo_root / args.output).resolve()
    out_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {out_path} ({manifest['engineVersion']} @ {manifest['gitCommitSha']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

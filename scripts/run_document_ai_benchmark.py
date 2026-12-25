#!/usr/bin/env python3
"""Production-Ready CLI for IntelliDiff Phase 4 Document AI Controlled A/B/C/D/E Benchmark.

Supports all three strictly separated execution modes + cross-profile merging:
  1) --mode real      : Real PDF rendering + hardened DocumentAIService -> Paddle API
                        (reuses single-concurrency lock, circuit breaker, remote-busy Fail-Closed,
                         SSRF allowlist, TLS/CA, and contract verification; NEVER auto-switches profile).
  2) --mode recorded  : Authorized historical response replay with SHA-256 & identity verification.
  3) --mode simulated : Offline mechanism test ONLY (isRealModelEvidence=False).
  4) --merge-runs     : Combine separately run lightweight & vl reports without switching profiles mid-run.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BACKEND_DIR = _REPO_ROOT / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.services.document_ai.config import DocumentAIConfig  # noqa: E402
from app.services.document_ai.evaluation import (  # noqa: E402
    ExperimentExecutionMode,
    ProviderConfigurationError,
    RealDocumentAIProviderAdapter,
    RecordedReplayProvider,
    RecordingIntegrityError,
    merge_profile_experiment_reports,
    run_controlled_ablation_suite,
    write_experiment_report,
)
from app.services.document_ai.protocol import DocumentAIMode, DocumentAIProfile  # noqa: E402
from app.services.document_ai.service import DocumentAIService  # noqa: E402
from app.services.document_ai.strategy.page_router import RoutingBudget  # noqa: E402
from benchmarks.document_ai_benchmark.build_benchmark import (  # noqa: E402
    BENCHMARK_ROOT,
    build_benchmark_assets,
)


def _parse_groups(raw: str) -> tuple[str, ...]:
    valid = {"A", "B", "C", "D", "E"}
    parts = [p.strip().upper() for p in raw.split(",") if p.strip()]
    out = tuple(p for p in parts if p in valid)
    if not out:
        raise ValueError(f"无效分组：{raw}（须为 A,B,C,D,E 子集）")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="IntelliDiff Phase 4 Document AI Controlled Benchmark CLI")
    parser.add_argument("--mode", choices=("real", "recorded", "simulated"), default="simulated")
    parser.add_argument("--profile", choices=("lightweight", "vl"), default="lightweight", help="Active mutually-exclusive remote profile")
    parser.add_argument("--groups", default="A,B,C,D,E", help="Comma-separated groups to execute (e.g. A,B,C,E or A,B,D,E)")
    parser.add_argument("--out", required=True, help="Output directory for experiment_report.json, .md, and checkpoint")
    parser.add_argument("--resume", action="store_true", help="Resume from <out>/checkpoint.json if present")

    # External authorized sample & annotation overrides (outside Git!)
    parser.add_argument("--samples-dir", default="", help="External directory containing <sampleId>/{old.pdf,new.pdf}")
    parser.add_argument("--gt-dir", default="", help="External directory containing <sampleId>.json ground truth")
    parser.add_argument("--registry", default="", help="External registry.json path")
    parser.add_argument("--refresh-metadata", action="store_true", help="Regenerate synthetic benchmark metadata")

    # Real mode connection, security & contract verification options
    parser.add_argument("--base-url", default="", help="Remote Paddle base URL (required for --mode real)")
    parser.add_argument("--allowed-hosts", default="", help="Comma-separated allowed hosts (required for --mode real)")
    parser.add_argument("--auth-token", default="", help="Gateway auth token (optional)")
    parser.add_argument("--auth-header", default="Authorization")
    parser.add_argument("--ca-bundle", default="")
    parser.add_argument("--insecure", action="store_true", help="Disable TLS verify (intranet test only)")
    parser.add_argument("--model-version", default="paddleocr-vl-1.8-offline")
    parser.add_argument("--timeout", type=float, default=30.0, help="Per-page inference timeout seconds (use 180-1800 for VL)")
    parser.add_argument("--state-file", default="", help="Persistent cross-process state file (defaults to <out>/runtime_state.json)")
    parser.add_argument("--dpi", type=int, default=150)
    parser.add_argument("--max-pages-per-doc", type=int, default=2)
    parser.add_argument("--max-extra-latency-ms", type=float, default=120000.0)
    parser.add_argument("--contract-verified", action="store_true")
    parser.add_argument("--contract-record-id", default="")
    parser.add_argument("--contract-sample-sha256", default="")
    parser.add_argument("--contract-fingerprint", default="")
    parser.add_argument(
        "--allow-local-mock-e2e",
        action="store_true",
        help="Allow loopback 127.0.0.1 for local HTTP mock pipeline verification (provenance stays LOCAL_HTTP_MOCK_E2E)",
    )
    parser.add_argument(
        "--intranet-host-verified",
        action="store_true",
        help="Confirm target host is an approved non-loopback intranet model server",
    )

    # Recorded replay mode options
    parser.add_argument("--recordings-dir", default="", help="Directory of authorized recorded responses (required for --mode recorded)")
    parser.add_argument("--strict-recordings", action="store_true", help="Fail immediately if any recording is missing")

    # Cross-profile merger mode
    parser.add_argument("--merge-runs", nargs="*", default=[], help="Merge two or more experiment_report.json files across profiles")

    args = parser.parse_args()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.merge_runs:
        loaded = [json.loads(Path(p).read_text(encoding="utf-8")) for p in args.merge_runs]
        merged = merge_profile_experiment_reports(loaded)
        merged_path = out_dir / "merged_experiment_report.json"
        merged_path.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Saved merged cross-profile report: {merged_path}")
        print(json.dumps(merged, ensure_ascii=False, indent=2))
        return 0

    prof = DocumentAIProfile.VL if args.profile == "vl" else DocumentAIProfile.LIGHTWEIGHT
    groups = _parse_groups(args.groups)
    checkpoint_path = (out_dir / "checkpoint.json") if args.resume else None
    if not args.resume and (out_dir / "checkpoint.json").exists():
        (out_dir / "checkpoint.json").unlink()

    budget = RoutingBudget(
        max_ai_pages_per_doc=max(1, int(args.max_pages_per_doc)),
        max_extra_latency_ms=max(1000.0, float(args.max_extra_latency_ms)),
    )

    aux_provider = None
    if args.mode == "real":
        exec_mode = ExperimentExecutionMode.REAL_INTRANET_MODEL
        allowed = tuple(h.strip().lower() for h in args.allowed_hosts.split(",") if h.strip())
        state_file = args.state_file.strip() or str(out_dir / "document_ai_state" / "runtime_state.json")
        cfg = DocumentAIConfig(
            enabled=True,
            mode=DocumentAIMode.SHADOW,
            base_url=args.base_url.strip().rstrip("/"),
            allowed_hosts=allowed,
            auth_token=args.auth_token,
            auth_header=args.auth_header,
            profile=prof,
            model_version=args.model_version,
            verify_ssl=(not args.insecure),
            ca_bundle=args.ca_bundle,
            state_file_path=state_file,
            lightweight_timeout_seconds=args.timeout,
            vl_timeout_seconds=args.timeout,
            cache_enabled=False,
            contract_verified=bool(args.contract_verified),
            contract_verified_profile=prof.value if args.contract_verified else "",
            contract_verified_model_version=args.model_version if args.contract_verified else "",
            contract_verified_sample_sha256=args.contract_sample_sha256,
            contract_verified_record_id=args.contract_record_id,
            contract_verified_fingerprint=args.contract_fingerprint,
        )
        svc = DocumentAIService(cfg)
        try:
            aux_provider = RealDocumentAIProviderAdapter(
                svc,
                dpi=args.dpi,
                allow_local_loopback_for_e2e=bool(args.allow_local_mock_e2e),
                expected_intranet_host_verified=bool(args.intranet_host_verified),
                raw_archive_dir=out_dir / "raw_responses",
            )
        except ProviderConfigurationError as exc:
            print(f"[FAIL-CLOSED] {exc}", file=sys.stderr)
            return 2
    elif args.mode == "recorded":
        exec_mode = ExperimentExecutionMode.RECORDED_REPLAY
        if not args.recordings_dir.strip():
            print("[FAIL-CLOSED] --mode recorded 必须提供 --recordings-dir 目录（禁止静默回退 Mock）", file=sys.stderr)
            return 2
        try:
            aux_provider = RecordedReplayProvider(
                Path(args.recordings_dir),
                active_profile=prof,
                expected_model_version=args.model_version if args.model_version != "paddleocr-vl-1.8-offline" else "",
                expected_contract_fingerprint=args.contract_fingerprint,
                strict_fail_on_missing=bool(args.strict_recordings),
            )
        except ProviderConfigurationError as exc:
            print(f"[FAIL-CLOSED] {exc}", file=sys.stderr)
            return 2
    else:
        exec_mode = ExperimentExecutionMode.SIMULATED_MOCK

    use_external_samples = bool(args.samples_dir.strip())
    gt_dir = Path(args.gt_dir) if args.gt_dir.strip() else None
    reg_path = Path(args.registry) if args.registry.strip() else None

    try:
        if use_external_samples:
            pdf_dir = Path(args.samples_dir)
            report = run_controlled_ablation_suite(
                benchmark_dir=BENCHMARK_ROOT,
                pdf_dir=pdf_dir,
                execution_mode=exec_mode,
                aux_provider=aux_provider,
                groups=groups,
                active_profile_for_e=prof,
                routing_budget=budget,
                checkpoint_path=checkpoint_path,
                gt_dir=gt_dir,
                registry_path=reg_path,
            )
        else:
            with tempfile.TemporaryDirectory(prefix="idiff_docai_bm_") as tmp_str:
                pdf_dir = Path(tmp_str) / "pdfs"
                build_benchmark_assets(
                    metadata_root=BENCHMARK_ROOT,
                    pdf_out_dir=pdf_dir,
                    write_metadata=bool(args.refresh_metadata or not (BENCHMARK_ROOT / "registry.json").is_file()),
                )
                report = run_controlled_ablation_suite(
                    benchmark_dir=BENCHMARK_ROOT,
                    pdf_dir=pdf_dir,
                    execution_mode=exec_mode,
                    aux_provider=aux_provider,
                    groups=groups,
                    active_profile_for_e=prof,
                    routing_budget=budget,
                    checkpoint_path=checkpoint_path,
                    gt_dir=gt_dir,
                    registry_path=reg_path,
                )
    except (ProviderConfigurationError, RecordingIntegrityError) as exc:
        print(f"[FAIL-CLOSED] {exc}", file=sys.stderr)
        return 2

    j_path, m_path = write_experiment_report(report, out_dir)
    print(f"Saved JSON report: {j_path}")
    print(f"Saved Markdown report: {m_path}")
    print(
        json.dumps(
            {
                "executionMode": report["executionMode"],
                "verifiedEvidenceTier": report["verifiedEvidenceTier"],
                "isRealModelEvidence": report["isRealModelEvidence"],
                "antiLeakageEnforced": report["antiLeakageEnforced"],
                "activeProfile": report["activeProfile"],
                "sampleCount": report["sampleCount"],
                "failedSamples": len(report.get("failedSamples") or []),
                "provenance": report["provenance"],
                "groups": report["groups"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

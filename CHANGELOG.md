# Changelog

All notable releases and release candidates of **IntelliDiff（瑞智核芯 • 智核比对）** are documented in this file.

> **Release Stage Distinction**: Release Candidates (`-rc.x`) represent **R&D closeout and offline-package readiness** verified by automated local/clean-worktree regressions. Real Kylin V10 Linux intranet deployment, live PaddleOCR model-server API contract verification (`API_CONTRACT_VERIFIED`), real CPU inference latency (`REAL_MODEL_PERFORMANCE`), real business accuracy (`REAL_BUSINESS_ACCURACY`), and `PRODUCTION_READY=YES` require signed-off intranet acceptance.

## [1.1.0-rc.1] — 2026-12-31 (Release Candidate)

### Added
- **Strict PDF Verification Mode & Independent Document Spec Profiles**: Added `strict` alongside backward-compatible `tolerant` verification mode with extensible `DocumentSpecProfile` definitions (`none`, `insurance_policy_b5_landscape`, `a4_portrait`, `a4_landscape`, `product_manual`, `policy_endorsement`) across interactive PDF, unified `/api/v1/compare/tasks`, batch jobs, final verdicts, and report exports.
- **P0 Dual-Track Page Mapping & Diagnostics**: Implemented Track A (physical page order) + Track B (content association) in strict mode, rare content asset anchors (`asset:<sha16>` for `DF<=2`), shared stationery background exclusion (`repeatedBgXrefs`), bounded zero-AI deterministic fallbacks (F1 1-bit `ImageMask` XOR, F2 strict equal-multiplicity duplicate equivalence, F3 strict dual-track), and frontend per-page mapping diagnostics (`pageMappingSummary`).
- **Decoupled 600 DPI 1-bit `ImageMask` Exact Comparator**: Integrated `imagemask_comparator.py` (5-check visible semantic equivalence + Stage 0 compressed stream SHA-256 + Stage 1 256-row packed 1-bit XOR, zero RGB expansion) directly into deterministic PDF verification independent of `DOCUMENT_AI_ENABLED`.
- **Document AI V3 / V3.1 (Default OFF)**: Integrated zero-PII Reference Document Profiler (`profiler.py`), L0/L1-B visual prescreen (`visual_prescreen.py`), R1–R5 semantic ROI & 7-stage reversible coordinate chain (`coordinate_chain.py`, `roi_renderer.py`), unified SQLite WAL C0–C4 content-addressed cache (`persistent_cache.py`), Exact `Decimal` 18-field insurance evidence fusion (`evidence_fusion.py`), and 5 RBAC-protected Document Profile APIs (OpenAPI `119 → 124`), strictly defaulting to `DOCUMENT_AI_ENABLED=false` and `DOCUMENT_AI_MODE=off`.
- **Universal Active Task Cancellation & Cross-Process Governance**: Added `StopCompareButton.tsx` and `compare_platform/cancellation.py` across all 6 format families (`pdf`, `image`, `text`, `markdown`, `structured_data`, `code`) with cooperative checkpoints, cross-process DB cancellation polling, worker claim fencing (`_workerClaimId`), stale-heartbeat multi-replica recovery, and owner/admin permission enforcement.

### Changed & Hardened
- **Document AI Audit Remediation (`DEF-01`–`DEF-12` & `AUD-V31-01`–`12`)**: Enforced SSRF Fail-Closed + DNS IP binding, `httpx.Client` granular timeouts & cross-locale error classification, `norm-v3` strict schema validation, Single-Flight `try/finally` release, `max_concurrency=1` clamp, `request.state.principal` `org_scope` isolation, and 11-state frontend readiness diagnostics.
- **Dual-Mode Content Safety & 3-Tier Strict Tolerances**: Converged strict tolerances (position `0.25pt`/`1.0pt`, font size `0.05pt`/`0.25pt`), wired 1-bit `ImageMask` content safety net into tolerant mode, added honest `evidenceCoverageTier`, and enforced document-spec + object self-check on byte-identical fast paths.
- **42-File Core Protection Governance**: Under controlled unlock, modified exactly 6/42 authorized core files (`routing.py`, `extract.py`, `graphics.py`, `match.py`, `text_diff.py`, `engine.py`) plus additive `strict_policy.py` and `strict_visual.py`; 36/42 core files (including `visual.py`, `fusion.py`, `execution_governance.py`, and all 8 `ground_truth/baseline/*` fixtures) remain 0-byte unchanged vs `eb2adea`.
- **Unified Versioning & Offline Packaging**: Synchronized `1.1.0-rc.1` across `package.json`, `backend/pyproject.toml`, `backend/app/core/config.py`, manifests, and Linux x86_64 Full & Incremental Upgrade offline tarballs (`0` new Python wheels, `0` new MySQL DDL).

### Known Intranet Acceptance Gates (Deferred)
- `API_CONTRACT_VERIFIED = BLOCKED` (pending live intranet PaddleOCR model server contract capture via `scripts/collect_paddle_contract_evidence.py`)
- `LINUX_REAL_ENVIRONMENT_ACCEPTANCE = DEFERRED` (pending Kylin V10 Linux installation/upgrade, POSIX lock & MySQL concurrency check via `scripts/verify_intranet_linux_mysql.py`)
- `REAL_MODEL_PERFORMANCE = DEFERRED` & `REAL_BUSINESS_ACCURACY = DEFERRED` (pending real intranet policy samples and 4C8G model server measurements)
- `PRODUCTION_READY = NO`

## [1.0.0] — 2026-12-25 (`v1.0.0-docai-off-rc1`)

- Unified 6-family multi-format comparison workbench (`pdf`, `image`, `text`, `markdown`, `structured_data`, `code`), Engine v3.1 deterministic PDF verification, 4-role RBAC + single active admin + email report push, unified Home portal, SVG brand assets, and initial default-OFF Document AI adapter layer.

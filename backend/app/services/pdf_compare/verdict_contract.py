from __future__ import annotations

from typing import Any

# Canonical A1 5-state coverage model (+ domain-neutral non-applicable states and partial_gm for SM2 crypto notice).
COVERAGE_STATES = (
    "verified",
    "partially_verified",
    "skipped_by_mode",
    "degraded",
    "failed",
)

# Canonical A1 4-state verdict model and strict precedence: FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS.
STANDARD_VERDICTS = ("PASS", "FAIL", "REVIEW_REQUIRED", "INCOMPLETE")

VERDICT_PRIORITY: dict[str, int] = {
    "PASS": 1,
    "REVIEW_REQUIRED": 2,
    "PENDING_RETEST": 2,
    "INCOMPLETE": 3,
    "FAIL": 4,
}

ENGINE_TO_STANDARD: dict[str, str] = {
    "一致": "PASS",
    "CONSISTENT": "PASS",
    "存在异常": "FAIL",
    "HAS_DIFFERENCES": "FAIL",
    "需复核": "REVIEW_REQUIRED",
    "NEEDS_REVIEW": "REVIEW_REQUIRED",
    "无法判定": "INCOMPLETE",
    "INDETERMINATE": "INCOMPLETE",
}

STANDARD_TO_ENGINE: dict[str, tuple[str, str]] = {
    "PASS": ("一致", "CONSISTENT"),
    "FAIL": ("存在异常", "HAS_DIFFERENCES"),
    "REVIEW_REQUIRED": ("需复核", "NEEDS_REVIEW"),
    "INCOMPLETE": ("无法判定", "INDETERMINATE"),
}

SUBSTANTIVE_DIFF_TYPES = frozenset(
    {
        "business_content",
        "text",
        "numeric",
        "table_data",
        "graphic",
        "qr",
        "pdf_object",
        "page_structure",
    }
)


def normalize_coverage_state(state: str | None) -> str:
    raw = str(state or "not_run").strip()
    if raw == "partial":
        return "partially_verified"
    return raw


def to_standard_verdict(raw: str | None) -> str:
    val = str(raw or "").strip()
    upper = val.upper()
    if upper in {"PASS", "CONSISTENT"} or val == "一致":
        return "PASS"
    if upper in {"FAIL", "HAS_DIFFERENCES"} or val == "存在异常":
        return "FAIL"
    if upper in {"REVIEW_REQUIRED", "PENDING_RETEST", "NEEDS_REVIEW"} or val == "需复核":
        return "REVIEW_REQUIRED"
    if upper in {"INCOMPLETE", "INDETERMINATE"} or val == "无法判定":
        return "INCOMPLETE"
    return "INCOMPLETE"


def verdict_rank(raw: str | None) -> int:
    std = to_standard_verdict(raw)
    return VERDICT_PRIORITY[std]


def resolve_standard_verdict(
    *,
    has_confirmed_fail: bool,
    is_incomplete: bool,
    needs_review: bool,
) -> str:
    """Enforce strict precedence: FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS."""
    if has_confirmed_fail:
        return "FAIL"
    if is_incomplete:
        return "INCOMPLETE"
    if needs_review:
        return "REVIEW_REQUIRED"
    return "PASS"


def is_substantive_uninspected_region(region: dict[str, Any]) -> bool:
    if not isinstance(region, dict):
        return False
    if bool(region.get("blocking")):
        return True
    reason = str(region.get("reason") or "")
    # Very small uncovered decorative images/icons on text-verified pages do not block PASS.
    if reason == "small_uncovered_image_no_ocr":
        return False
    module = str(region.get("module") or "")
    return module in {"text", "tables", "vectors", "stamps", "visual", "objects", "qr", "alignment", "ocr"}


def is_coverage_complete_for_pass(
    coverage: dict[str, Any] | None,
    uninspected_regions: list[dict[str, Any]] | None = None,
) -> bool:
    cov = coverage if isinstance(coverage, dict) else {}
    if normalize_coverage_state(cov.get("text")) not in {"verified", "not_needed"}:
        return False
    for key in ("tables", "vectors", "images", "visual", "objects", "qr"):
        if normalize_coverage_state(cov.get(key)) not in {"verified", "not_present"}:
            return False
    if "stamps" in cov and normalize_coverage_state(cov.get("stamps")) not in {"verified", "not_present", "not_needed"}:
        return False
    if normalize_coverage_state(cov.get("ocr")) not in {"verified", "not_needed"}:
        return False
    if normalize_coverage_state(cov.get("integrity")) not in {"verified", "not_present", "partial_gm"}:
        return False
    for region in uninspected_regions or []:
        if is_substantive_uninspected_region(region):
            return False
    return True

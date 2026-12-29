"""Pluggable Multi-Engine Intelligent Verification Strategy, Read-Only Evidence Analysis & V2 Insurance Rules.

All components in this package are strictly read-only advisory layers that sit outside
the frozen `backend/app/services/pdf_compare/*` core and NEVER mutate authoritative
`verdict`, `verdictCode`, `diffs`, or `coreChecks`.
"""

from app.services.document_ai.strategy.evidence_cross_verifier import (
    AlignedEvidenceItem,
    CrossVerificationReport,
    CrossVerificationStatus,
    EngineSource,
    NormalizedEvidenceUnit,
    ReviewPriority,
    cross_verify_page_evidence,
    normalize_deterministic_page_evidence,
    normalize_document_ai_evidence,
)
from app.services.document_ai.strategy.insurance_domain import (
    HIGH_RISK_INSURANCE_FIELDS,
    INSURANCE_CRITICAL_KEYWORDS_RE,
    INSURANCE_FIELD_SPECS,
    INSURANCE_FIELD_SUITABILITY_MATRIX,
    InsuranceFieldSpec,
    InsuranceFieldV2Spec,
    NumericTokenDiff,
    assess_insurance_field_routing,
    compare_critical_numeric_tokens,
    extract_critical_numeric_tokens,
    get_insurance_field_matrix,
    get_insurance_field_spec,
    has_sensitive_numeric_or_clause_signal,
)
from app.services.document_ai.strategy.page_router import (
    ENGINE_SCENARIO_MATRIX,
    EngineTier,
    PageDifficultyAssessment,
    PageRouteDecision,
    RoutingBudget,
    RoutingPolicyConfig,
    assess_page_difficulty,
    get_engine_scenario_matrix,
    plan_document_routing,
)

__all__ = [
    "AlignedEvidenceItem",
    "CrossVerificationReport",
    "CrossVerificationStatus",
    "ENGINE_SCENARIO_MATRIX",
    "EngineSource",
    "EngineTier",
    "HIGH_RISK_INSURANCE_FIELDS",
    "INSURANCE_CRITICAL_KEYWORDS_RE",
    "INSURANCE_FIELD_SPECS",
    "INSURANCE_FIELD_SUITABILITY_MATRIX",
    "InsuranceFieldSpec",
    "InsuranceFieldV2Spec",
    "NormalizedEvidenceUnit",
    "NumericTokenDiff",
    "PageDifficultyAssessment",
    "PageRouteDecision",
    "ReviewPriority",
    "RoutingBudget",
    "RoutingPolicyConfig",
    "assess_insurance_field_routing",
    "assess_page_difficulty",
    "compare_critical_numeric_tokens",
    "cross_verify_page_evidence",
    "extract_critical_numeric_tokens",
    "get_engine_scenario_matrix",
    "get_insurance_field_matrix",
    "get_insurance_field_spec",
    "has_sensitive_numeric_or_clause_signal",
    "normalize_deterministic_page_evidence",
    "normalize_document_ai_evidence",
    "plan_document_routing",
]

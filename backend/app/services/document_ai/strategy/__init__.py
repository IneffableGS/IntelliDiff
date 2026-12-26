"""Document AI strategy package (selective integration of insurance rules & multi-tier routing)."""

from app.services.document_ai.strategy.insurance_domain import (
    HIGH_RISK_INSURANCE_FIELDS,
    INSURANCE_CRITICAL_KEYWORDS_RE,
    INSURANCE_FIELD_SPECS,
    InsuranceFieldSpec,
    NumericTokenDiff,
    compare_critical_numeric_tokens,
    extract_critical_numeric_tokens,
    get_insurance_field_spec,
    has_sensitive_numeric_or_clause_signal,
)

__all__ = [
    "HIGH_RISK_INSURANCE_FIELDS",
    "INSURANCE_CRITICAL_KEYWORDS_RE",
    "INSURANCE_FIELD_SPECS",
    "InsuranceFieldSpec",
    "NumericTokenDiff",
    "compare_critical_numeric_tokens",
    "extract_critical_numeric_tokens",
    "get_insurance_field_spec",
    "has_sensitive_numeric_or_clause_signal",
]

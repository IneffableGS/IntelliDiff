"""Insurance-domain field suitability matrix and critical numeric token comparison.

Selectively integrated from Phase 4 research (`feat/phase4a-intelligent-verification-eval`)
with zero modifications to frozen `backend/app/services/pdf_compare/*`.
Aligned with AGENTS.md rule #4 (thousands-separator normalization & short-integer preservation).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

_THOUSANDS_RE = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
_CRITICAL_NUM_RE = re.compile(
    r"(?:[-+]\s*)?(?:¥|￥|RMB|CNY)?\s*\d+(?:\.\d+)?\s*(?:%|％|‰|万元|亿元|元|人民币|周岁|岁|年|个月|月|天|日|期|倍|份)?",
    re.IGNORECASE,
)

INSURANCE_CRITICAL_KEYWORDS_RE = re.compile(
    r"保单号|合同号|基本保险金额|保险金额|首期保险费|保险费|现金价值|利益演示|责任免除|"
    r"保险责任|生效日期|交费期间|保险期间|等待期|犹豫期|受益人|给付比例|投保险种|险种名称|"
    r"SumAssured|CashValue|WaitingPeriod|FirstPremium|Exclusions|Benefit\s+Illustration",
    re.IGNORECASE,
)

# High-risk core fields that always require full KV label+value+unit context when cropped.
HIGH_RISK_INSURANCE_FIELDS: frozenset[str] = frozenset(
    {
        "PolicyNo",
        "RiskName",
        "SumAssured",
        "FirstPremium",
        "EffectiveDate",
        "InsurancePeriod",
        "PaymentPeriod",
        "WaitingPeriod",
        "CoolingOffPeriod",
        "ApplicantName",
        "InsuredName",
        "BeneficiaryInfo",
        "CashValueTable",
        "BenefitTableSummary",
        "Exclusions",
    }
)


@dataclass(frozen=True)
class InsuranceFieldSpec:
    field_key: str
    label_zh: str
    doc_type: str  # policy_contract | product_manual
    category: str  # identifier | amount | date | party | clause | table
    pii_sensitive: bool
    preferred_remote_tier: str  # L3_REMOTE_PP_OCRV5 | L4_REMOTE_PADDLE_VL
    requires_table_context: bool = False
    requires_kv_context: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "fieldKey": self.field_key,
            "labelZh": self.label_zh,
            "docType": self.doc_type,
            "category": self.category,
            "piiSensitive": self.pii_sensitive,
            "preferredRemoteTier": self.preferred_remote_tier,
            "requiresTableContext": self.requires_table_context,
            "requiresKvContext": self.requires_kv_context,
        }


INSURANCE_FIELD_SPECS: tuple[InsuranceFieldSpec, ...] = (
    InsuranceFieldSpec("PolicyNo", "保单号/合同号", "policy_contract", "identifier", True, "L3_REMOTE_PP_OCRV5"),
    InsuranceFieldSpec("RiskName", "险种名称/投保险种", "policy_contract", "identifier", False, "L3_REMOTE_PP_OCRV5"),
    InsuranceFieldSpec("SumAssured", "基本保险金额", "policy_contract", "amount", False, "L3_REMOTE_PP_OCRV5"),
    InsuranceFieldSpec("FirstPremium", "首期保险费/期交保费", "policy_contract", "amount", False, "L3_REMOTE_PP_OCRV5"),
    InsuranceFieldSpec("EffectiveDate", "合同生效日期", "policy_contract", "date", False, "L3_REMOTE_PP_OCRV5"),
    InsuranceFieldSpec("InsurancePeriod", "保险期间", "policy_contract", "date", False, "L3_REMOTE_PP_OCRV5"),
    InsuranceFieldSpec("PaymentPeriod", "交费期间", "policy_contract", "date", False, "L3_REMOTE_PP_OCRV5"),
    InsuranceFieldSpec("WaitingPeriod", "等待期", "policy_contract", "amount", False, "L3_REMOTE_PP_OCRV5"),
    InsuranceFieldSpec("CoolingOffPeriod", "犹豫期", "policy_contract", "amount", False, "L3_REMOTE_PP_OCRV5"),
    InsuranceFieldSpec("ApplicantName", "投保人姓名", "policy_contract", "party", True, "L3_REMOTE_PP_OCRV5"),
    InsuranceFieldSpec("InsuredName", "被保险人姓名", "policy_contract", "party", True, "L3_REMOTE_PP_OCRV5"),
    InsuranceFieldSpec("BeneficiaryInfo", "受益人信息", "policy_contract", "party", True, "L3_REMOTE_PP_OCRV5"),
    InsuranceFieldSpec(
        "CashValueTable",
        "现金价值表",
        "policy_contract",
        "table",
        False,
        "L4_REMOTE_PADDLE_VL",
        requires_table_context=True,
        requires_kv_context=False,
    ),
    InsuranceFieldSpec(
        "BenefitTableSummary",
        "利益演示表/现金价值表",
        "product_manual",
        "table",
        False,
        "L4_REMOTE_PADDLE_VL",
        requires_table_context=True,
        requires_kv_context=False,
    ),
    InsuranceFieldSpec("Exclusions", "责任免除条款", "product_manual", "clause", False, "L3_REMOTE_PP_OCRV5"),
)

_SPEC_BY_KEY = {spec.field_key: spec for spec in INSURANCE_FIELD_SPECS}


def get_insurance_field_spec(field_key: str) -> InsuranceFieldSpec | None:
    return _SPEC_BY_KEY.get(str(field_key or "").strip())


def _normalize_numeric_token(raw: str) -> str:
    s = raw.strip()
    s = _THOUSANDS_RE.sub("", s)
    s = re.sub(r"\s+", "", s)
    s = s.replace("￥", "¥").replace("％", "%")
    return s


def extract_critical_numeric_tokens(text: str) -> list[str]:
    """Extract normalized amounts, percentages, dates, signs & 1-5 digit short integers."""
    if not text:
        return []
    collapsed = _THOUSANDS_RE.sub("", str(text))
    tokens: list[str] = []
    for m in _CRITICAL_NUM_RE.finditer(collapsed):
        tok = _normalize_numeric_token(m.group(0))
        if tok and any(ch.isdigit() for ch in tok):
            tokens.append(tok)
    return tokens


@dataclass(frozen=True)
class NumericTokenDiff:
    only_in_a: list[str]
    only_in_b: list[str]
    shared: list[str]
    has_conflict: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "onlyInA": list(self.only_in_a),
            "onlyInB": list(self.only_in_b),
            "shared": list(self.shared),
            "hasConflict": self.has_conflict,
        }


def compare_critical_numeric_tokens(text_a: str, text_b: str) -> NumericTokenDiff:
    toks_a = extract_critical_numeric_tokens(text_a)
    toks_b = extract_critical_numeric_tokens(text_b)

    ca: dict[str, int] = {}
    for t in toks_a:
        ca[t] = ca.get(t, 0) + 1
    cb: dict[str, int] = {}
    for t in toks_b:
        cb[t] = cb.get(t, 0) + 1

    only_a: list[str] = []
    only_b: list[str] = []
    shared: list[str] = []
    for k in sorted(set(ca) | set(cb)):
        na, nb = ca.get(k, 0), cb.get(k, 0)
        common = min(na, nb)
        shared.extend([k] * common)
        if na > nb:
            only_a.extend([k] * (na - nb))
        elif nb > na:
            only_b.extend([k] * (nb - na))
    return NumericTokenDiff(
        only_in_a=only_a,
        only_in_b=only_b,
        shared=shared,
        has_conflict=bool(only_a or only_b),
    )


_NEGATION_POLARITY_RE = re.compile(
    r"不承担|不予给付|不负给付|不负责|免除|除外|不含|不包括|非因|不得|无权|不适用|终止|失效|无效|"
    r"\b(?:not|no|never|without|excluded|exclusion|except|void|terminate|forfeit)\b",
    re.IGNORECASE,
)


def has_sensitive_numeric_or_clause_signal(text: str) -> bool:
    if not text:
        return False
    if INSURANCE_CRITICAL_KEYWORDS_RE.search(text):
        return True
    if _NEGATION_POLARITY_RE.search(text):
        return True
    if re.search(r"[-+]\s*\d|\d+\.\d+|\d+\s*[%％‰]|¥|￥|万元|亿元|\d{4}[-年/.]\d{1,2}[-月/.]\d{1,2}", text):
        return True
    return False

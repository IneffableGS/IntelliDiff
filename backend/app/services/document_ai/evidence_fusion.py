"""Deterministic Evidence Fusion, Exact Decimal Insurance Verification & Tri-Dimensional Verdict Separation (Section 10).

Strict invariants:
- NEVER mutates deterministic authoritative `verdict`, `verdictCode`, `diffs`, or `coreChecks`.
- NEVER uses floating-point approximation or fuzzy text similarity to wash away monetary,
  decimal, sign, percentage, period, or unit differences — all numeric comparisons use exact
  `decimal.Decimal` arithmetic with explicit normalization audit trails.
- Strictly separates 3 orthogonal verification dimensions (NEVER collapses into a single boolean):
  1. `hasActualDifference`: whether real content/numeric/visual differences exist.
  2. `verificationCoverageComplete`: whether all required pages & regions completed verification.
  3. `aiAuxiliaryEvidenceStatus`: availability & agreement state of auxiliary Document AI evidence.
- Enforces all 7 Section 10.3 Fail-Closed rules:
  - L1 confirmed difference can NEVER be overridden to consistent by AI.
  - AI agreement alongside raw L1 visual difference is flagged as `VISUAL_VS_AI_CONFLICT` (`NEEDS_REVIEW`).
  - Any unverified necessary region prevents full `MATCH` (`verificationCoverageComplete=False`).
  - AI timeout or unavailability returns explicit `UNAVAILABLE_TIMEOUT` (0 false `MATCH`).
  - Confirmed diff + incomplete coverage retains BOTH states simultaneously.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any

from app.services.document_ai.strategy.insurance_domain import (
    _NEGATION_POLARITY_RE,
    compare_critical_numeric_tokens,
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class AiAuxiliaryEvidenceStatus(str, Enum):
    NOT_REQUIRED = "NOT_REQUIRED"
    AVAILABLE_AGREED = "AVAILABLE_AGREED"
    AVAILABLE_CONFLICTED = "AVAILABLE_CONFLICTED"
    PARTIAL_DEGRADED = "PARTIAL_DEGRADED"
    UNAVAILABLE_TIMEOUT = "UNAVAILABLE_TIMEOUT"


class EvidenceConflictType(str, Enum):
    NONE = "NONE"
    L1_VS_AI_TEXT = "L1_VS_AI_TEXT"
    VISUAL_VS_AI_TEXT = "VISUAL_VS_AI_TEXT"
    DECIMAL_NUMERIC_MISMATCH = "DECIMAL_NUMERIC_MISMATCH"
    NEGATION_POLARITY_FLIP = "NEGATION_POLARITY_FLIP"
    TABLE_ROW_COL_MISMATCH = "TABLE_ROW_COL_MISMATCH"
    COVERAGE_INCOMPLETE = "COVERAGE_INCOMPLETE"


# All 18 Section 10.2 critical insurance business field rules
INSURANCE_CRITICAL_FIELD_RULES: tuple[dict[str, Any], ...] = (
    {"key": "PolicyNo", "labelZh": "保单号", "kind": "exact_identifier", "allowApprox": False, "risk": "CRITICAL"},
    {"key": "PartyName", "labelZh": "投保人及被保险人姓名", "kind": "exact_party", "allowApprox": False, "risk": "CRITICAL"},
    {"key": "IDNumber", "labelZh": "身份证号", "kind": "exact_identifier", "allowApprox": False, "risk": "CRITICAL"},
    {"key": "Premium", "labelZh": "保费", "kind": "exact_decimal_currency", "allowApprox": False, "risk": "CRITICAL"},
    {"key": "SumAssured", "labelZh": "保险金额", "kind": "exact_decimal_currency", "allowApprox": False, "risk": "CRITICAL"},
    {"key": "CashValue", "labelZh": "现金价值", "kind": "exact_decimal_currency", "allowApprox": False, "risk": "CRITICAL"},
    {"key": "InterestRate", "labelZh": "利率", "kind": "exact_decimal_rate", "allowApprox": False, "risk": "CRITICAL"},
    {"key": "Percentage", "labelZh": "百分比", "kind": "exact_decimal_rate", "allowApprox": False, "risk": "CRITICAL"},
    {"key": "Age", "labelZh": "年龄", "kind": "exact_decimal_integer", "allowApprox": False, "risk": "HIGH"},
    {"key": "Date", "labelZh": "日期", "kind": "exact_date", "allowApprox": False, "risk": "CRITICAL"},
    {"key": "PolicyYear", "labelZh": "保单年度", "kind": "exact_decimal_integer", "allowApprox": False, "risk": "HIGH"},
    {"key": "PaymentPeriod", "labelZh": "缴费期限", "kind": "exact_period", "allowApprox": False, "risk": "CRITICAL"},
    {"key": "InsurancePeriod", "labelZh": "保险期间", "kind": "exact_period", "allowApprox": False, "risk": "CRITICAL"},
    {"key": "BenefitScope", "labelZh": "保障责任", "kind": "clause_semantics", "allowApprox": False, "risk": "CRITICAL"},
    {"key": "Exclusions", "labelZh": "免责条款", "kind": "clause_semantics", "allowApprox": False, "risk": "CRITICAL"},
    {"key": "NegationPolarity", "labelZh": "否定词", "kind": "polarity_guard", "allowApprox": False, "risk": "CRITICAL"},
    {"key": "DecimalSignUnit", "labelZh": "小数点、正负号及单位", "kind": "exact_decimal_unit", "allowApprox": False, "risk": "CRITICAL"},
    {"key": "TableRowColAlignment", "labelZh": "表格行列关联", "kind": "table_structure", "allowApprox": False, "risk": "CRITICAL"},
)


_THOUSANDS_RE = re.compile(r"(?<=\d)[,，](?=\d{3}(?!\d))")
_MALFORMED_COMMA_NUM_RE = re.compile(r"\d[,，]\d{1,2}(?!\d)|\d[,，]\d{4,}")
_DECIMAL_EXPR_RE = re.compile(
    r"(?P<sign>[-+])?\s*(?:¥|￥|RMB|CNY|人民币)?\s*(?P<num>\d+(?:\.\d+)?)\s*"
    r"(?P<unit>亿元|万元|元|人民币|%|％|‰|周岁|岁|年|个月|月|天|日|期|倍|份)?",
    re.IGNORECASE,
)
_DATE_YMD_RE = re.compile(
    r"(?<!\d)(?P<y>(?:19|20)\d{2})\s*[-/.年]\s*(?P<m>\d{1,2})\s*[-/.月]\s*(?P<d>\d{1,2})\s*日?(?!\d)"
)
_EXACT_IDENTIFIER_FIELD_KEYS: frozenset[str] = frozenset(
    {
        "PolicyNo",
        "ContNo",
        "PrtNo",
        "IDNumber",
        "AppntIDNo",
        "InsuredIDNo",
        "AppntBankAccNo",
        "VersionOrFiling",
        "BankAccount",
    }
)
_EXACT_DATE_FIELD_KEYS: frozenset[str] = frozenset(
    {
        "Date",
        "CValiDate",
        "EffectiveDate",
        "InsuredIdTypeValidDate",
        "BirthDate",
    }
)
_RULE_BY_KEY: dict[str, dict[str, Any]] = {r["key"]: r for r in INSURANCE_CRITICAL_FIELD_RULES}

_CN_DIGITS: dict[str, int] = {
    "零": 0, "〇": 0, "壹": 1, "贰": 2, "叁": 3, "肆": 4,
    "伍": 5, "陆": 6, "柒": 7, "捌": 8, "玖": 9,
}
_CN_SMALL_UNITS: dict[str, int] = {"拾": 10, "佰": 100, "仟": 1000}
_CN_BIG_UNITS: dict[str, int] = {"万": 10_000, "亿": 100_000_000}

_UNIT_CANONICAL_SCALE: dict[str, tuple[str, Decimal]] = {
    "": ("bare", Decimal("1")),
    "元": ("CNY", Decimal("1")),
    "人民币": ("CNY", Decimal("1")),
    "万元": ("CNY", Decimal("10000")),
    "亿元": ("CNY", Decimal("100000000")),
    "%": ("ratio", Decimal("0.01")),
    "％": ("ratio", Decimal("0.01")),
    "‰": ("ratio", Decimal("0.001")),
    "年": ("year", Decimal("1")),
    "个月": ("month", Decimal("1")),
    "月": ("month", Decimal("1")),
    "天": ("day", Decimal("1")),
    "日": ("day", Decimal("1")),
    "周岁": ("age", Decimal("1")),
    "岁": ("age", Decimal("1")),
    "期": ("period", Decimal("1")),
    "倍": ("multiplier", Decimal("1")),
    "份": ("share", Decimal("1")),
}


@dataclass(frozen=True)
class NormalizedDecimalQuantity:
    raw_text: str
    exact_decimal: Decimal
    unit_family: str
    raw_unit: str
    normalization_basis: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "rawText": self.raw_text,
            "exactDecimal": format(self.exact_decimal.normalize(), "f"),
            "unitFamily": self.unit_family,
            "rawUnit": self.raw_unit,
            "normalizationBasis": self.normalization_basis,
        }


def _parse_chinese_uppercase_amount(text: str) -> NormalizedDecimalQuantity | None:
    """Parse Chinese financial uppercase currency (e.g., `壹拾万元整`, `伍万叁仟元伍角`)."""
    cleaned = re.sub(r"\s+", "", str(text or ""))
    cleaned = cleaned.replace("人民币", "").replace("圆", "元").replace("整", "").replace("正", "")
    if not cleaned or not any(ch in _CN_DIGITS or ch in _CN_SMALL_UNITS for ch in cleaned):
        return None
    if "元" not in cleaned and not any(u in cleaned for u in ("万", "亿", "仟", "佰", "拾")):
        return None

    int_part_str = cleaned
    frac_dec = Decimal("0")
    if "元" in cleaned:
        int_part_str, frac_str = cleaned.split("元", 1)
        if frac_str:
            m_jiao = re.search(r"([零〇壹贰叁肆伍陆柒捌玖])角", frac_str)
            m_fen = re.search(r"([零〇壹贰叁肆伍陆柒捌玖])分", frac_str)
            if m_jiao:
                frac_dec += Decimal(_CN_DIGITS[m_jiao.group(1)]) * Decimal("0.1")
            if m_fen:
                frac_dec += Decimal(_CN_DIGITS[m_fen.group(1)]) * Decimal("0.01")

    total = Decimal("0")
    section = Decimal("0")
    num = Decimal("0")
    seen_any = False
    for ch in int_part_str:
        if ch in _CN_DIGITS:
            num = Decimal(_CN_DIGITS[ch])
            seen_any = True
        elif ch in _CN_SMALL_UNITS:
            unit = Decimal(_CN_SMALL_UNITS[ch])
            section += (num if num != 0 else Decimal("1")) * unit
            num = Decimal("0")
            seen_any = True
        elif ch in _CN_BIG_UNITS:
            section += num
            if section == 0:
                section = Decimal("1")
            total += section * Decimal(_CN_BIG_UNITS[ch])
            section = Decimal("0")
            num = Decimal("0")
            seen_any = True
        else:
            return None
    if not seen_any:
        return None
    total += section + num + frac_dec
    return NormalizedDecimalQuantity(
        raw_text=text.strip(),
        exact_decimal=total,
        unit_family="CNY",
        raw_unit="元(大写)",
        normalization_basis="chinese_uppercase_financial_decimal",
    )


def _has_malformed_thousands_separator(raw: str) -> bool:
    """Detect ambiguous/malformed thousands vs decimal commas such as `1,23` or `1,2345`."""
    return bool(_MALFORMED_COMMA_NUM_RE.search(str(raw or "")))


def _match_to_decimal_quantity(
    m: re.Match[str],
    *,
    raw_source: str,
    prefix_context: str,
) -> NormalizedDecimalQuantity | None:
    sign = m.group("sign") or ""
    num_str = m.group("num")
    raw_unit = (m.group("unit") or "").strip()
    try:
        dec_val = Decimal(f"{sign}{num_str}")
    except InvalidOperation:
        return None
    local_ctx = (prefix_context + m.group(0)).upper()
    has_currency_prefix = any(tok in local_ctx for tok in ("¥", "￥", "RMB", "CNY", "人民币"))
    if raw_unit in _UNIT_CANONICAL_SCALE:
        family, scale = _UNIT_CANONICAL_SCALE[raw_unit]
    else:
        family, scale = (raw_unit or ("CNY" if has_currency_prefix else "bare")), Decimal("1")
    if family == "bare" and has_currency_prefix:
        family = "CNY"
    scaled = dec_val * scale
    return NormalizedDecimalQuantity(
        raw_text=m.group(0).strip() or raw_source.strip(),
        exact_decimal=scaled,
        unit_family=family,
        raw_unit=raw_unit or ("CNY" if has_currency_prefix else ""),
        normalization_basis=f"exact_decimal_thousands_normalized_scale_{scale}",
    )


def extract_all_decimal_quantities(raw: str) -> list[NormalizedDecimalQuantity]:
    """Extract ALL numeric/monetary/rate/period quantities in order (never silently ignoring a 2nd number!).

    Returns an empty list on ambiguous/malformed comma grouping (`1,23`, `1,2345`) so callers Fail-Closed.
    """
    s = str(raw or "").strip()
    if not s or _has_malformed_thousands_separator(s):
        return []
    cn = _parse_chinese_uppercase_amount(s)
    if cn is not None:
        return [cn]
    collapsed = _THOUSANDS_RE.sub("", s)
    out: list[NormalizedDecimalQuantity] = []
    for m in _DECIMAL_EXPR_RE.finditer(collapsed):
        # Reject partial numeric tokens glued inside ASCII alphanumeric identifiers (e.g., `A100B`)
        st, ed = m.start(), m.end()
        if st > 0 and collapsed[st - 1].isascii() and collapsed[st - 1].isalpha():
            continue
        if ed < len(collapsed) and collapsed[ed].isascii() and collapsed[ed].isalpha():
            continue
        prefix_ctx = collapsed[max(0, st - 6) : st]
        q = _match_to_decimal_quantity(m, raw_source=s, prefix_context=prefix_ctx)
        if q is not None:
            out.append(q)
    return out


def parse_exact_decimal_quantity(raw: str) -> NormalizedDecimalQuantity | None:
    """Parse a single numeric/monetary/rate/period expression into exact `Decimal`.

    Returns `None` (Fail-Closed) if text has malformed thousands separators (`1,23`)
    or multiple distinct numbers (callers should use `extract_all_decimal_quantities` or
    `compare_exact_decimal_values` which compares EVERY quantity!).
    """
    qs = extract_all_decimal_quantities(raw)
    if len(qs) != 1:
        return None
    return qs[0]


@dataclass(frozen=True)
class ExactDecimalComparison:
    field_key: str
    old_raw: str
    new_raw: str
    old_normalized: NormalizedDecimalQuantity | None
    new_normalized: NormalizedDecimalQuantity | None
    exact_equal: bool
    conflict_reason: str
    all_old_normalized: tuple[NormalizedDecimalQuantity, ...] = ()
    all_new_normalized: tuple[NormalizedDecimalQuantity, ...] = ()
    comparison_kind: str = "exact_decimal"
    evidence_location: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "fieldKey": self.field_key,
            "comparisonKind": self.comparison_kind,
            "oldRaw": self.old_raw,
            "newRaw": self.new_raw,
            "oldNormalized": self.old_normalized.to_dict() if self.old_normalized else None,
            "newNormalized": self.new_normalized.to_dict() if self.new_normalized else None,
            "allOldNormalized": [q.to_dict() for q in self.all_old_normalized],
            "allNewNormalized": [q.to_dict() for q in self.all_new_normalized],
            "exactEqual": self.exact_equal,
            "conflictReason": self.conflict_reason,
            "evidenceLocation": dict(self.evidence_location),
        }


def compare_exact_identifier_values(
    old_text: str,
    new_text: str,
    *,
    field_key: str = "PolicyNo",
    evidence_location: dict[str, Any] | None = None,
) -> ExactDecimalComparison:
    """Strict identifier comparison (PolicyNo, IDNumber, BankAccNo): NEVER strips leading zeros or uses numeric normalization."""
    o_norm = re.sub(r"\s+", "", str(old_text or "").strip())
    n_norm = re.sub(r"\s+", "", str(new_text or "").strip())
    if not o_norm or not n_norm:
        return ExactDecimalComparison(
            field_key=field_key,
            old_raw=old_text,
            new_raw=new_text,
            old_normalized=None,
            new_normalized=None,
            exact_equal=False,
            conflict_reason="empty_identifier_fail_closed",
            comparison_kind="exact_identifier",
            evidence_location=dict(evidence_location or {}),
        )
    equal = o_norm == n_norm
    return ExactDecimalComparison(
        field_key=field_key,
        old_raw=old_text,
        new_raw=new_text,
        old_normalized=None,
        new_normalized=None,
        exact_equal=equal,
        conflict_reason="" if equal else f"exact_identifier_mismatch:{o_norm}!={n_norm}",
        comparison_kind="exact_identifier",
        evidence_location=dict(evidence_location or {}),
    )


def compare_exact_date_values(
    old_text: str,
    new_text: str,
    *,
    field_key: str = "Date",
    evidence_location: dict[str, Any] | None = None,
) -> ExactDecimalComparison:
    """Strict calendar date comparison (`YYYY-MM-DD`, `YYYY/M/D`, `YYYY年M月D日`, or `长期`)."""
    o_s = re.sub(r"\s+", "", str(old_text or "").strip())
    n_s = re.sub(r"\s+", "", str(new_text or "").strip())
    if o_s in {"长期", "长期有效"} or n_s in {"长期", "长期有效"}:
        eq = o_s == n_s
        return ExactDecimalComparison(
            field_key=field_key,
            old_raw=old_text,
            new_raw=new_text,
            old_normalized=None,
            new_normalized=None,
            exact_equal=eq,
            conflict_reason="" if eq else f"exact_date_mismatch:{o_s}!={n_s}",
            comparison_kind="exact_date",
            evidence_location=dict(evidence_location or {}),
        )
    mo = _DATE_YMD_RE.search(str(old_text or ""))
    mn = _DATE_YMD_RE.search(str(new_text or ""))
    if mo is None or mn is None:
        return ExactDecimalComparison(
            field_key=field_key,
            old_raw=old_text,
            new_raw=new_text,
            old_normalized=None,
            new_normalized=None,
            exact_equal=False,
            conflict_reason="unparseable_date_fail_closed",
            comparison_kind="exact_date",
            evidence_location=dict(evidence_location or {}),
        )
    do = (int(mo.group("y")), int(mo.group("m")), int(mo.group("d")))
    dn = (int(mn.group("y")), int(mn.group("m")), int(mn.group("d")))
    eq = do == dn
    return ExactDecimalComparison(
        field_key=field_key,
        old_raw=old_text,
        new_raw=new_text,
        old_normalized=None,
        new_normalized=None,
        exact_equal=eq,
        conflict_reason="" if eq else f"exact_date_mismatch:{do[0]:04d}-{do[1]:02d}-{do[2]:02d}!={dn[0]:04d}-{dn[1]:02d}-{dn[2]:02d}",
        comparison_kind="exact_date",
        evidence_location=dict(evidence_location or {}),
    )


def compare_exact_decimal_values(
    old_text: str,
    new_text: str,
    *,
    field_key: str = "DecimalSignUnit",
    evidence_location: dict[str, Any] | None = None,
) -> ExactDecimalComparison:
    """Compare monetary/numeric/rate/period expressions strictly via `Decimal` (zero float rounding).

    Safety guarantees (AUD-V31-02):
    - Routes exact identifier fields (`PolicyNo`, `IDNumber`, `AppntBankAccNo`, etc.) to strict
      string comparison preserving leading zeros (NEVER numeric normalization!).
    - Routes date fields (`Date`, `EffectiveDate`, `CValiDate`) to strict calendar date parsing.
    - Rejects malformed thousands/decimal comma ambiguity (`1,23`, `1,2345`) Fail-Closed.
    - Compares ALL numeric quantities & unit families in multi-number text (never stops at 1st match!).
    """
    ev_loc = dict(evidence_location or {})
    if field_key in _EXACT_IDENTIFIER_FIELD_KEYS:
        return compare_exact_identifier_values(old_text, new_text, field_key=field_key, evidence_location=ev_loc)
    if field_key in _EXACT_DATE_FIELD_KEYS:
        return compare_exact_date_values(old_text, new_text, field_key=field_key, evidence_location=ev_loc)

    if _has_malformed_thousands_separator(old_text) or _has_malformed_thousands_separator(new_text):
        return ExactDecimalComparison(
            field_key=field_key,
            old_raw=old_text,
            new_raw=new_text,
            old_normalized=None,
            new_normalized=None,
            exact_equal=False,
            conflict_reason="ambiguous_thousands_or_decimal_separator_fail_closed",
            evidence_location=ev_loc,
        )

    # Guard: if input looks like a full calendar date (`2026-01-05`), NEVER reduce it to bare year `2026`!
    if _DATE_YMD_RE.search(str(old_text or "")) or _DATE_YMD_RE.search(str(new_text or "")):
        return compare_exact_date_values(old_text, new_text, field_key=field_key, evidence_location=ev_loc)

    qs_old = extract_all_decimal_quantities(old_text)
    qs_new = extract_all_decimal_quantities(new_text)
    q_old_0 = qs_old[0] if qs_old else None
    q_new_0 = qs_new[0] if qs_new else None

    if not qs_old or not qs_new:
        return ExactDecimalComparison(
            field_key=field_key,
            old_raw=old_text,
            new_raw=new_text,
            old_normalized=q_old_0,
            new_normalized=q_new_0,
            all_old_normalized=tuple(qs_old),
            all_new_normalized=tuple(qs_new),
            exact_equal=False,
            conflict_reason="unparseable_decimal_fail_closed",
            evidence_location=ev_loc,
        )

    if len(qs_old) != len(qs_new):
        return ExactDecimalComparison(
            field_key=field_key,
            old_raw=old_text,
            new_raw=new_text,
            old_normalized=q_old_0,
            new_normalized=q_new_0,
            all_old_normalized=tuple(qs_old),
            all_new_normalized=tuple(qs_new),
            exact_equal=False,
            conflict_reason=f"numeric_quantity_count_mismatch:{len(qs_old)}!={len(qs_new)}",
            evidence_location=ev_loc,
        )

    for idx, (q_old, q_new) in enumerate(zip(qs_old, qs_new)):
        # Unit compatibility guard: bare vs CNY allowed ONLY if both have no conflicting unit family;
        # distinct explicit unit families (e.g. year vs day, CNY vs ratio) NEVER compare equal!
        compatible_units = (
            q_old.unit_family == q_new.unit_family
            or {q_old.unit_family, q_new.unit_family} == {"bare", "CNY"}
        )
        if not compatible_units:
            return ExactDecimalComparison(
                field_key=field_key,
                old_raw=old_text,
                new_raw=new_text,
                old_normalized=q_old,
                new_normalized=q_new,
                all_old_normalized=tuple(qs_old),
                all_new_normalized=tuple(qs_new),
                exact_equal=False,
                conflict_reason=f"unit_family_mismatch[{idx}]:{q_old.unit_family}!={q_new.unit_family}",
                evidence_location=ev_loc,
            )
        if q_old.exact_decimal != q_new.exact_decimal:
            return ExactDecimalComparison(
                field_key=field_key,
                old_raw=old_text,
                new_raw=new_text,
                old_normalized=q_old,
                new_normalized=q_new,
                all_old_normalized=tuple(qs_old),
                all_new_normalized=tuple(qs_new),
                exact_equal=False,
                conflict_reason=(
                    f"exact_decimal_mismatch[{idx}]:{format(q_old.exact_decimal.normalize(), 'f')}"
                    f"!={format(q_new.exact_decimal.normalize(), 'f')}"
                ),
                evidence_location=ev_loc,
            )

    return ExactDecimalComparison(
        field_key=field_key,
        old_raw=old_text,
        new_raw=new_text,
        old_normalized=q_old_0,
        new_normalized=q_new_0,
        all_old_normalized=tuple(qs_old),
        all_new_normalized=tuple(qs_new),
        exact_equal=True,
        conflict_reason="",
        evidence_location=ev_loc,
    )


def compare_insurance_field_value(
    field_key: str,
    old_raw: str,
    new_raw: str,
    *,
    evidence_location: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Unified field-rule dispatcher covering all 18 Section 10.2 insurance business field rules."""
    rule = _RULE_BY_KEY.get(field_key, {"key": field_key, "kind": "exact_decimal_unit", "risk": "HIGH"})
    kind = str(rule.get("kind") or "exact_decimal_unit")
    ev_loc = dict(evidence_location or {})

    if kind == "exact_identifier" or field_key in _EXACT_IDENTIFIER_FIELD_KEYS:
        cmp_res = compare_exact_identifier_values(old_raw, new_raw, field_key=field_key, evidence_location=ev_loc)
        return {**cmp_res.to_dict(), "ruleKind": kind, "risk": rule.get("risk", "CRITICAL")}
    if kind == "exact_date" or field_key in _EXACT_DATE_FIELD_KEYS:
        cmp_res = compare_exact_date_values(old_raw, new_raw, field_key=field_key, evidence_location=ev_loc)
        return {**cmp_res.to_dict(), "ruleKind": kind, "risk": rule.get("risk", "CRITICAL")}
    if kind == "exact_party":
        o_c = re.sub(r"\s+", "", str(old_raw or "").strip())
        n_c = re.sub(r"\s+", "", str(new_raw or "").strip())
        eq = bool(o_c) and o_c == n_c
        return {
            "fieldKey": field_key,
            "ruleKind": kind,
            "risk": rule.get("risk", "CRITICAL"),
            "oldRaw": old_raw,
            "newRaw": new_raw,
            "exactEqual": eq,
            "conflictReason": "" if eq else f"exact_party_mismatch:{o_c}!={n_c}",
            "evidenceLocation": ev_loc,
        }
    if kind in {"clause_semantics", "polarity_guard"}:
        pol = compare_negation_polarity(old_raw, new_raw)
        num_diff = compare_critical_numeric_tokens(old_raw, new_raw)
        o_c = re.sub(r"\s+", "", str(old_raw or "").strip())
        n_c = re.sub(r"\s+", "", str(new_raw or "").strip())
        eq = (o_c == n_c) and not pol["polarityChanged"] and not num_diff.has_conflict
        reason = (
            "negation_polarity_changed"
            if pol["polarityChanged"]
            else ("clause_numeric_mismatch" if num_diff.has_conflict else ("" if eq else "clause_text_mismatch"))
        )
        return {
            "fieldKey": field_key,
            "ruleKind": kind,
            "risk": rule.get("risk", "CRITICAL"),
            "oldRaw": old_raw,
            "newRaw": new_raw,
            "exactEqual": eq,
            "conflictReason": reason,
            "polarityCheck": pol,
            "numericCheck": num_diff.to_dict(),
            "evidenceLocation": ev_loc,
        }
    cmp_res = compare_exact_decimal_values(old_raw, new_raw, field_key=field_key, evidence_location=ev_loc)
    return {**cmp_res.to_dict(), "ruleKind": kind, "risk": rule.get("risk", "CRITICAL")}


def compare_negation_polarity(old_text: str, new_text: str) -> dict[str, Any]:
    """Detect negation/exclusion polarity changes between baseline and target clause text."""
    old_hits = sorted(set(m.group(0).lower() for m in _NEGATION_POLARITY_RE.finditer(str(old_text or ""))))
    new_hits = sorted(set(m.group(0).lower() for m in _NEGATION_POLARITY_RE.finditer(str(new_text or ""))))
    changed = old_hits != new_hits
    return {
        "polarityChanged": changed,
        "oldNegationTokens": old_hits,
        "newNegationTokens": new_hits,
        "onlyOld": [t for t in old_hits if t not in new_hits],
        "onlyNew": [t for t in new_hits if t not in old_hits],
    }


def compare_table_row_col_alignment(
    old_rows: list[list[str]],
    new_rows: list[list[str]],
    *,
    has_header_row: bool = True,
) -> dict[str, Any]:
    """Exact row/column cell alignment check with header-unit sensitivity & exact Decimal comparison."""
    mismatches: list[dict[str, Any]] = []
    header_changed = False
    max_r = max(len(old_rows), len(new_rows))
    for r_idx in range(max_r):
        o_row = old_rows[r_idx] if r_idx < len(old_rows) else []
        n_row = new_rows[r_idx] if r_idx < len(new_rows) else []
        max_c = max(len(o_row), len(n_row))
        for c_idx in range(max_c):
            ov = str(o_row[c_idx]).strip() if c_idx < len(o_row) else ""
            nv = str(n_row[c_idx]).strip() if c_idx < len(n_row) else ""
            if ov == nv:
                continue
            # Header row MUST match strictly (unit change in header e.g. 元 -> 万元 changes every cell below!)
            if has_header_row and r_idx == 0:
                header_changed = True
                mismatches.append(
                    {
                        "row": 1,
                        "col": c_idx + 1,
                        "oldCell": ov,
                        "newCell": nv,
                        "headerMismatch": True,
                        "numericMismatch": False,
                        "reason": "table_header_or_unit_changed",
                    }
                )
                continue
            # Guard leading-zero identifiers in table cells (e.g. "00123" vs "123")
            if (ov.isdigit() and ov.startswith("0") and len(ov) > 1) or (nv.isdigit() and nv.startswith("0") and len(nv) > 1):
                mismatches.append(
                    {
                        "row": r_idx + 1,
                        "col": c_idx + 1,
                        "oldCell": ov,
                        "newCell": nv,
                        "headerMismatch": False,
                        "numericMismatch": False,
                        "reason": "leading_zero_identifier_mismatch",
                    }
                )
                continue
            dec_cmp = compare_exact_decimal_values(ov, nv, field_key=f"TableR{r_idx + 1}C{c_idx + 1}")
            if dec_cmp.old_normalized is not None and dec_cmp.new_normalized is not None and dec_cmp.exact_equal:
                continue
            mismatches.append(
                {
                    "row": r_idx + 1,
                    "col": c_idx + 1,
                    "oldCell": ov,
                    "newCell": nv,
                    "headerMismatch": False,
                    "numericMismatch": bool(dec_cmp.conflict_reason.startswith("exact_decimal_mismatch")),
                    "reason": dec_cmp.conflict_reason or "cell_text_mismatch",
                }
            )
    return {
        "rowCountOld": len(old_rows),
        "rowCountNew": len(new_rows),
        "headerUnitOrLabelChanged": header_changed,
        "aligned": len(mismatches) == 0 and len(old_rows) == len(new_rows),
        "mismatchCount": len(mismatches),
        "mismatches": mismatches[:100],
    }


@dataclass(frozen=True)
class AuxiliaryEvidenceRecord:
    """Section 10.1 unified auxiliary evidence model (non-destructive, fully traceable)."""

    evidence_id: str
    doc_sha256: str
    page_no: int
    page_fingerprint: str
    region_id: str
    bbox_pdf: list[float] | None
    raw_output: str
    normalized_output: str
    evidence_source: str  # L1_NATIVE | L1_VISUAL | L2_OCR_PP_OCRV5 | L3_VL_PADDLE_1_8
    model_fingerprint: str
    config_fingerprint: str
    generated_at: str
    route_rationale: str
    roi_coordinate_mapping: dict[str, Any]
    cache_hit_status: str  # MISS | L1_HIT | L2_HIT | COALESCED
    coverage_scope: str
    conflict_status: str = EvidenceConflictType.NONE.value
    human_review_status: str = "PENDING"  # NOT_NEEDED | PENDING | CONFIRMED | DISMISSED

    def to_dict(self) -> dict[str, Any]:
        return {
            "evidenceId": self.evidence_id,
            "docSha256": self.doc_sha256,
            "pageNo": self.page_no,
            "pageFingerprint": self.page_fingerprint,
            "regionId": self.region_id,
            "bboxPdf": self.bbox_pdf,
            "rawOutput": self.raw_output,
            "normalizedOutput": self.normalized_output,
            "evidenceSource": self.evidence_source,
            "modelFingerprint": self.model_fingerprint,
            "configFingerprint": self.config_fingerprint,
            "generatedAt": self.generated_at,
            "routeRationale": self.route_rationale,
            "roiCoordinateMapping": dict(self.roi_coordinate_mapping),
            "cacheHitStatus": self.cache_hit_status,
            "coverageScope": self.coverage_scope,
            "conflictStatus": self.conflict_status,
            "humanReviewStatus": self.human_review_status,
        }


@dataclass(frozen=True)
class FusedEvidenceAssessment:
    """Section 10.3 tri-dimensional evidence fusion output (read-only overlay; never mutates L1 verdict)."""

    has_actual_difference: bool
    verification_coverage_complete: bool
    ai_auxiliary_evidence_status: AiAuxiliaryEvidenceStatus
    recommended_advisory_state: str  # CONSISTENT | INCONSISTENT | NEEDS_REVIEW | INCONSISTENT_PARTIAL_COVERAGE
    l1_diff_count: int
    visual_diff_count: int
    unverified_region_count: int
    conflict_count: int
    conflicts: list[dict[str, Any]]
    key_field_checks: list[dict[str, Any]]
    evidence_records: list[AuxiliaryEvidenceRecord]
    l1_diff_overridden_by_ai: bool = False  # HARD INVARIANT: ALWAYS False!
    authoritative_verdict_mutated: bool = False  # HARD INVARIANT: ALWAYS False!
    rationale: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "schemaVersion": "evidence-fusion-v1.0",
            "hasActualDifference": self.has_actual_difference,
            "verificationCoverageComplete": self.verification_coverage_complete,
            "aiAuxiliaryEvidenceStatus": self.ai_auxiliary_evidence_status.value,
            "recommendedAdvisoryState": self.recommended_advisory_state,
            "l1DiffCount": self.l1_diff_count,
            "visualDiffCount": self.visual_diff_count,
            "unverifiedRegionCount": self.unverified_region_count,
            "conflictCount": self.conflict_count,
            "conflicts": list(self.conflicts),
            "keyFieldChecks": list(self.key_field_checks),
            "evidenceRecordCount": len(self.evidence_records),
            "evidenceRecords": [r.to_dict() for r in self.evidence_records],
            "l1DiffOverriddenByAi": self.l1_diff_overridden_by_ai,
            "authoritativeVerdictMutated": self.authoritative_verdict_mutated,
            "rationale": self.rationale,
        }


def fuse_deterministic_and_ai_evidence(
    *,
    deterministic_result: dict[str, Any],
    ai_unit_results: list[dict[str, Any]] | None = None,
    visual_prescreen_results: list[dict[str, Any]] | None = None,
    manual_review_units: list[dict[str, Any]] | None = None,
    doc_sha256_old: str = "",
    doc_sha256_new: str = "",
) -> FusedEvidenceAssessment:
    """Deterministically fuse L1-A native, L1-B visual, and L2/L3 AI evidence under Section 10.3 rules.

    Guarantees:
    - NEVER overrides an L1-confirmed difference (`l1_diff_overridden_by_ai=False`).
    - Flags `VISUAL_VS_AI_TEXT` conflict whenever AI text matches across sides while raw L1 visual
      evidence still shows differences.
    - Separates `hasActualDifference`, `verificationCoverageComplete`, and `aiAuxiliaryEvidenceStatus`.
    """
    diffs = [d for d in (deterministic_result.get("diffs") or []) if isinstance(d, dict)]
    summary = deterministic_result.get("summary") if isinstance(deterministic_result.get("summary"), dict) else {}
    coverage = summary.get("coverage") if isinstance(summary.get("coverage"), dict) else {}
    uninspected = [u for u in (coverage.get("uninspectedRegions") or []) if isinstance(u, dict)]
    core_checks = [c for c in (deterministic_result.get("coreChecks") or []) if isinstance(c, dict)]

    vis_list = list(visual_prescreen_results or [])
    ai_list = list(ai_unit_results or [])
    man_list = list(manual_review_units or [])

    conflicts: list[dict[str, Any]] = []
    key_field_checks: list[dict[str, Any]] = []
    records: list[AuxiliaryEvidenceRecord] = []

    # 1. Inspect core fields & deterministic diffs with exact Decimal + Negation guardrails
    l1_substantive_diffs = 0
    for d in diffs:
        sev = str(d.get("severity") or "").lower()
        dtype = str(d.get("diffType") or d.get("category") or "text").lower()
        if dtype in {"font", "color", "style", "formatting", "whitespace", "page_geometry"}:
            continue
        l1_substantive_diffs += 1
        old_t = str(d.get("oldText") or "")
        new_t = str(d.get("newText") or "")
        num_diff = compare_critical_numeric_tokens(old_t, new_t)
        pol_diff = compare_negation_polarity(old_t, new_t)
        if num_diff.has_conflict:
            dec_cmp = compare_exact_decimal_values(old_t, new_t, field_key=str(d.get("fieldKey") or dtype))
            key_field_checks.append(
                {
                    "source": "deterministic_diff",
                    "diffId": str(d.get("id") or ""),
                    "ruleKind": "DecimalSignUnit",
                    "exactEqual": False,
                    "detail": dec_cmp.to_dict(),
                }
            )
        if pol_diff["polarityChanged"]:
            key_field_checks.append(
                {
                    "source": "deterministic_diff",
                    "diffId": str(d.get("id") or ""),
                    "ruleKind": "NegationPolarity",
                    "exactEqual": False,
                    "detail": pol_diff,
                }
            )

    core_failed = 0
    for chk in core_checks:
        st = str(chk.get("status") or chk.get("verdict") or "").strip().upper()
        if st and st not in {"PASS", "MATCH", "CONSISTENT", "OK"}:
            core_failed += 1
            old_v = str(chk.get("oldPdfValue") or chk.get("oldValue") or "")
            new_v = str(chk.get("newPdfValue") or chk.get("newValue") or "")
            fk = str(chk.get("fieldKey") or chk.get("field") or "CoreField")
            if old_v or new_v:
                dec = compare_exact_decimal_values(old_v, new_v, field_key=fk)
                key_field_checks.append(
                    {
                        "source": "core_check",
                        "fieldKey": fk,
                        "status": st,
                        "exactDecimalCheck": dec.to_dict(),
                    }
                )

    # 2. Inspect L1-B visual prescreen findings & non-overlap uncovered regions
    visual_diff_pages: set[int] = set()
    visual_diff_count = 0
    visual_uncovered_count = 0
    for vp in vis_list:
        pno = int(vp.get("newPageNo") or vp.get("oldPageNo") or 0)
        dboxes = vp.get("mergedDiffBboxesPdf") or []
        if dboxes:
            visual_diff_pages.add(pno)
            visual_diff_count += len(dboxes)
        uncov = vp.get("uncoveredRegionsPdf") or []
        visual_uncovered_count += len(uncov)

    # 3. Inspect Document AI auxiliary results, build traceable AuxiliaryEvidenceRecords & cross-check
    ai_ok = 0
    ai_degraded = 0
    ai_timeout_or_unavail = 0
    ai_text_by_page_side: dict[tuple[int, str], str] = {}

    for idx, unit in enumerate(ai_list):
        uid = str(unit.get("unitId") or f"AI-U-{idx + 1}")
        side = str(unit.get("side") or "new")
        pno = int(unit.get("pageNo") or 0)
        ok = bool(unit.get("ok", False))
        status_str = str(unit.get("status") or "").lower()
        degrade_reason = str(unit.get("degradeReason") or "").lower()

        if ok:
            ai_ok += 1
        else:
            ai_degraded += 1
            if any(tok in status_str or tok in degrade_reason for tok in ("timeout", "unavailable", "busy", "circuit", "budget", "error", "unreachable")):
                ai_timeout_or_unavail += 1

        pages_payload = unit.get("pages") or []
        extracted_text = " ".join(
            str(p.get("rawText") or p.get("markdown") or "").strip()
            for p in pages_payload
            if isinstance(p, dict)
        ).strip()
        if ok and pno > 0:
            ai_text_by_page_side[(pno, side)] = (ai_text_by_page_side.get((pno, side), "") + " " + extracted_text).strip()

        profile_str = str(unit.get("profile") or "lightweight").lower()
        src_label = "L3_VL_PADDLE_1_8" if profile_str == "vl" else "L2_OCR_PP_OCRV5"
        cache_hit = bool(unit.get("cacheHit", False))
        cache_tier = str(unit.get("cacheTier") or "")
        if bool(unit.get("coalesced")):
            cache_status = "COALESCED"
        elif cache_hit:
            cache_status = "L1_HIT" if cache_tier == "l1" else "L2_HIT"
        else:
            cache_status = "MISS"

        reg_render = unit.get("regionRender") if isinstance(unit.get("regionRender"), dict) else {}
        coord_chain = reg_render.get("coordinateChain") if isinstance(reg_render.get("coordinateChain"), dict) else {}
        if reg_render.get("mappingReversible") is False:
            conflicts.append(
                {
                    "conflictType": EvidenceConflictType.COVERAGE_INCOMPLETE.value,
                    "pageNo": pno,
                    "unitId": uid,
                    "rationale": "坐标变换链不可逆（非线性形变），拒绝伪造精确坐标并转人工复核",
                }
            )

        records.append(
            AuxiliaryEvidenceRecord(
                evidence_id=f"EV-{uid}",
                doc_sha256=doc_sha256_old if side == "old" else doc_sha256_new,
                page_no=pno,
                page_fingerprint=str(unit.get("contentSha256") or "")[:16],
                region_id=uid,
                bbox_pdf=reg_render.get("pdfCropRect") if isinstance(reg_render.get("pdfCropRect"), list) else None,
                raw_output=extracted_text[:400],
                normalized_output=re.sub(r"\s+", " ", extracted_text).strip()[:400],
                evidence_source=src_label,
                model_fingerprint=str(unit.get("modelVersion") or profile_str),
                config_fingerprint=str(unit.get("configHash") or ""),
                generated_at=_utc_now_iso(),
                route_rationale=str(unit.get("reason") or ""),
                roi_coordinate_mapping=coord_chain,
                cache_hit_status=cache_status,
                coverage_scope=str(unit.get("coverageScope") or "full_page"),
                conflict_status=EvidenceConflictType.NONE.value if ok else EvidenceConflictType.COVERAGE_INCOMPLETE.value,
                human_review_status="NOT_NEEDED" if ok else "PENDING",
            )
        )

    # 4. Cross-check AI dual-side agreement against L1 visual & native differences (Section 10.3!)
    pages_with_dual_ai = {
        pno for (pno, s) in ai_text_by_page_side if (pno, "old") in ai_text_by_page_side and (pno, "new") in ai_text_by_page_side
    }
    for pno in sorted(pages_with_dual_ai):
        t_old = re.sub(r"\s+", " ", ai_text_by_page_side[(pno, "old")]).strip()
        t_new = re.sub(r"\s+", " ", ai_text_by_page_side[(pno, "new")]).strip()
        ai_num_diff = compare_critical_numeric_tokens(t_old, t_new)
        ai_pol_diff = compare_negation_polarity(t_old, t_new)

        if ai_num_diff.has_conflict:
            conflicts.append(
                {
                    "conflictType": EvidenceConflictType.DECIMAL_NUMERIC_MISMATCH.value,
                    "pageNo": pno,
                    "rationale": f"AI 辅助识别在双侧检出关键数字差异：{ai_num_diff.only_in_source_a} vs {ai_num_diff.only_in_source_b}",
                }
            )
        if ai_pol_diff["polarityChanged"]:
            conflicts.append(
                {
                    "conflictType": EvidenceConflictType.NEGATION_POLARITY_FLIP.value,
                    "pageNo": pno,
                    "rationale": f"AI 辅助识别检出否定词/极性差异：{ai_pol_diff['onlyOld']} vs {ai_pol_diff['onlyNew']}",
                }
            )
        # Rule: AI text agrees BUT raw visual evidence still differs -> NEVER emit MATCH!
        if t_old and t_old == t_new and pno in visual_diff_pages:
            conflicts.append(
                {
                    "conflictType": EvidenceConflictType.VISUAL_VS_AI_TEXT.value,
                    "pageNo": pno,
                    "rationale": "AI 识别文本双侧一致，但原始 L1-B 视觉证据仍存在真实像素差异；严禁直接判定为一致，已转待复核",
                }
            )
        # Rule: L1 confirmed diff on this page while AI text agrees -> NEVER override L1 diff!
        l1_page_has_diff = any(
            int(d.get("oldPage") or 0) == pno or int(d.get("newPage") or 0) == pno for d in diffs
        )
        if t_old and t_old == t_new and l1_page_has_diff:
            conflicts.append(
                {
                    "conflictType": EvidenceConflictType.L1_VS_AI_TEXT.value,
                    "pageNo": pno,
                    "rationale": "L1 确定性引擎已确认该页存在差异，AI 辅助证据文本一致但绝不可覆写确定性差异，已标冲突待复核",
                }
            )

    # 5. Compute the 3 orthogonal verdict dimensions cleanly
    has_actual_diff = bool(
        l1_substantive_diffs > 0
        or core_failed > 0
        or visual_diff_count > 0
        or any(
            c["conflictType"] in {EvidenceConflictType.DECIMAL_NUMERIC_MISMATCH.value, EvidenceConflictType.NEGATION_POLARITY_FLIP.value}
            for c in conflicts
        )
    )
    unverified_count = len(uninspected) + visual_uncovered_count + len(man_list) + ai_degraded
    coverage_complete = unverified_count == 0 and not any(
        c["conflictType"] == EvidenceConflictType.COVERAGE_INCOMPLETE.value for c in conflicts
    )

    if not ai_list:
        ai_status = AiAuxiliaryEvidenceStatus.NOT_REQUIRED
    elif ai_ok == 0 and ai_timeout_or_unavail > 0:
        ai_status = AiAuxiliaryEvidenceStatus.UNAVAILABLE_TIMEOUT
    elif ai_degraded > 0:
        ai_status = AiAuxiliaryEvidenceStatus.PARTIAL_DEGRADED
    elif conflicts:
        ai_status = AiAuxiliaryEvidenceStatus.AVAILABLE_CONFLICTED
    else:
        ai_status = AiAuxiliaryEvidenceStatus.AVAILABLE_AGREED

    # Advisory state strictly respects all 7 Section 10.3 rules
    if has_actual_diff and not coverage_complete:
        advisory_state = "INCONSISTENT_PARTIAL_COVERAGE"
        rationale = (
            f"已确认实际差异（L1={l1_substantive_diffs}, 视觉={visual_diff_count}, 核心字段={core_failed}），"
            f"且存在 {unverified_count} 处未完成核验/降级区域；同步保留差异结论与覆盖不完整状态。"
        )
    elif has_actual_diff:
        advisory_state = "INCONSISTENT"
        rationale = (
            f"确定性证据已确认差异（L1={l1_substantive_diffs}, 视觉={visual_diff_count}, 核心字段={core_failed}）；"
            "AI 辅助证据不可覆写既定差异。"
        )
    elif not coverage_complete or conflicts or ai_status in {
        AiAuxiliaryEvidenceStatus.UNAVAILABLE_TIMEOUT,
        AiAuxiliaryEvidenceStatus.PARTIAL_DEGRADED,
        AiAuxiliaryEvidenceStatus.AVAILABLE_CONFLICTED,
    }:
        advisory_state = "NEEDS_REVIEW"
        rationale = (
            f"存在未完成核验区域（{unverified_count} 处）、证据冲突（{len(conflicts)} 处）或 AI 辅助证据不可用"
            f"（{ai_status.value}）；按 Fail-Closed 原则严禁返回完整一致。"
        )
    else:
        advisory_state = "CONSISTENT"
        rationale = "确定性核验与全部必要区域覆盖完整，未发现业务差异或证据冲突。"

    return FusedEvidenceAssessment(
        has_actual_difference=has_actual_diff,
        verification_coverage_complete=coverage_complete,
        ai_auxiliary_evidence_status=ai_status,
        recommended_advisory_state=advisory_state,
        l1_diff_count=l1_substantive_diffs,
        visual_diff_count=visual_diff_count,
        unverified_region_count=unverified_count,
        conflict_count=len(conflicts),
        conflicts=conflicts,
        key_field_checks=key_field_checks,
        evidence_records=records,
        l1_diff_overridden_by_ai=False,
        authoritative_verdict_mutated=False,
        rationale=rationale,
    )

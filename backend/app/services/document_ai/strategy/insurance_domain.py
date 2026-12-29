"""Insurance Document Specialized Auxiliary Verification Research, V2 ROI Signals & Numeric Guardrails.

Aligns 1:1 with `docs/core-fields-reference.md` (16 policy_contract + 10 product_manual core fields)
and `AGENTS.md` numeric guardrails (normalizing thousands separators and preserving bare short
integers 1-5 digits so waiting periods, percentages, and monetary amounts cannot be washed away).
Unified across Phase 4A/4-Final evaluation strategy and Document AI Performance V2 ROI/routing rules
with zero modifications to frozen `backend/app/services/pdf_compare/*`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.services.document_ai.strategy.page_router import EngineTier


# Critical numeric / monetary / percentage / period / unit extraction aligned with AGENTS.md rule #4.
_THOUSANDS_RE = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
_CRITICAL_NUM_RE = re.compile(
    r"(?:(?<!\d)[-+]?\s*)?(?:¥|￥|RMB|CNY)?\s*\d+(?:\.\d+)?\s*(?:%|％|‰|万元|亿元|元|人民币|周岁|岁|年|个月|月|天|日|期|倍|份)?",
    re.IGNORECASE,
)

INSURANCE_CRITICAL_KEYWORDS_RE = re.compile(
    r"保单号|合同号|基本保险金额|保险金额|首期保险费|保险费|现金价值|利益演示|责任免除|"
    r"保险责任|生效日期|交费期间|保险期间|等待期|犹豫期|受益人|给付比例|投保险种|险种名称|"
    r"SumAssured|CashValue|WaitingPeriod|FirstPremium|Exclusions|Benefit\s+Illustration",
    re.IGNORECASE,
)

# High-risk core fields that always require full KV label+value+unit context when cropped (V2 ROI).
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
    doc_type: str  # policy_contract | product_manual | shared_insurance
    category: str  # identifier | party | monetary | date_period | clause | table
    pii_sensitive: bool
    primary_engine: EngineTier
    auxiliary_engine_when_difficult: EngineTier
    trigger_conditions: tuple[str, ...]
    fail_closed_notes: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "fieldKey": self.field_key,
            "labelZh": self.label_zh,
            "docType": self.doc_type,
            "category": self.category,
            "piiSensitive": self.pii_sensitive,
            "primaryEngine": self.primary_engine.value,
            "auxiliaryEngineWhenDifficult": self.auxiliary_engine_when_difficult.value,
            "triggerConditions": list(self.trigger_conditions),
            "failClosedNotes": self.fail_closed_notes,
        }


@dataclass(frozen=True)
class InsuranceFieldV2Spec:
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


INSURANCE_FIELD_SUITABILITY_MATRIX: tuple[InsuranceFieldSpec, ...] = (
    # --- Electronic Policy Contract (16 core fields) ---
    InsuranceFieldSpec(
        "ContNo", "保单合同号", "policy_contract", "identifier", True,
        EngineTier.NATIVE_PDF, EngineTier.PADDLE_PP_OCRV5,
        ("scanned_page", "garbled_cmap", "low_ocr_conf", "missing_on_one_side"),
        "新旧保单号不一致必须硬阻断；AI 仅作辅助识别核对，严禁覆写。",
    ),
    InsuranceFieldSpec(
        "PrtNo", "投保单印刷号", "policy_contract", "identifier", True,
        EngineTier.NATIVE_PDF, EngineTier.PADDLE_PP_OCRV5,
        ("scanned_page", "low_ocr_conf", "grid_box_digits"),
        "8-25 位字母数字易在低清扫描下发生 0/O、1/I 混淆，适合轻量 OCR 交叉验证。",
    ),
    InsuranceFieldSpec(
        "AppntName", "投保人姓名", "policy_contract", "party", True,
        EngineTier.NATIVE_PDF, EngineTier.PADDLE_PP_OCRV5,
        ("scanned_page", "garbled_cmap", "rare_cjk_char"),
        "生僻字或 CMap 乱码时视觉识别可补足；严格遵守离线私有化边界。",
    ),
    InsuranceFieldSpec(
        "AppntIDNo", "投保人证件号码", "policy_contract", "party", True,
        EngineTier.NATIVE_PDF, EngineTier.PADDLE_PP_OCRV5,
        ("scanned_page", "low_ocr_conf", "masked_digit_mismatch"),
        "18 位身份证号/掩码数字单字符差异均为致命缺陷，禁止模糊匹配放行。",
    ),
    InsuranceFieldSpec(
        "InsuredName", "被保险人姓名", "policy_contract", "party", True,
        EngineTier.NATIVE_PDF, EngineTier.PADDLE_PP_OCRV5,
        ("scanned_page", "garbled_cmap", "rare_cjk_char"),
        "必须与投保人上下文严格隔离，防止跨栏错位。",
    ),
    InsuranceFieldSpec(
        "InsuredIDNo", "被保险人证件号码", "policy_contract", "party", True,
        EngineTier.NATIVE_PDF, EngineTier.PADDLE_PP_OCRV5,
        ("scanned_page", "low_ocr_conf"),
        "单字符差异即属严重差异，AI 仅提供第二视角证据。",
    ),
    InsuranceFieldSpec(
        "InsuredIdTypeValidDate", "被保险人证件有效期", "policy_contract", "date_period", True,
        EngineTier.NATIVE_PDF, EngineTier.PADDLE_PP_OCRV5,
        ("scanned_page", "vertical_sidebar", "grid_box_digits"),
        "须限定在被保险人作用域内，兼容具体日期与长期有效。",
    ),
    InsuranceFieldSpec(
        "RiskName", "主险产品名称", "policy_contract", "identifier", False,
        EngineTier.NATIVE_PDF, EngineTier.PADDLE_VL_1_8,
        ("scanned_page", "two_column_cover", "wrapped_table_header", "empty_cover_page"),
        "空封面页保持 Fail-Closed 缺失判定，不得回退至利益演示页。",
    ),
    InsuranceFieldSpec(
        "Amnt", "基本保险金额", "policy_contract", "monetary", False,
        EngineTier.NATIVE_PDF, EngineTier.PADDLE_PP_OCRV5,
        ("scanned_page", "low_ocr_conf", "decimal_or_unit_diff", "table_cell_diff"),
        "金额小数点、千分位及元/万元单位严格校验，任何数字分歧直接升级 P0 人工复核。",
    ),
    InsuranceFieldSpec(
        "PayIntv", "交费方式", "policy_contract", "date_period", False,
        EngineTier.NATIVE_PDF, EngineTier.PADDLE_VL_1_8,
        ("scanned_checkbox", "glued_columns", "low_ocr_conf"),
        "扫描件勾选框（☑/■）在矢量缺失时适合 VL/视觉交叉验证。",
    ),
    InsuranceFieldSpec(
        "PayYears", "交费期间", "policy_contract", "date_period", False,
        EngineTier.NATIVE_PDF, EngineTier.PADDLE_PP_OCRV5,
        ("scanned_page", "short_integer_diff"),
        "短整数（如 3年/5年/10年/20年）必须保留，禁止洗白。",
    ),
    InsuranceFieldSpec(
        "Years", "保险期间", "policy_contract", "date_period", False,
        EngineTier.NATIVE_PDF, EngineTier.PADDLE_PP_OCRV5,
        ("scanned_page", "table_vs_prose_ambiguity"),
        "保障表优先于正文条款，短整数与日期区间严格比对。",
    ),
    InsuranceFieldSpec(
        "ShiftPremAndPrem", "首期保险费合计", "policy_contract", "monetary", False,
        EngineTier.NATIVE_PDF, EngineTier.PADDLE_PP_OCRV5,
        ("scanned_page", "upper_lower_amount_mismatch", "low_ocr_conf"),
        "大小写保费不一致必须硬阻断（UPPER_LOWER_MISMATCH）。",
    ),
    InsuranceFieldSpec(
        "CValiDate", "合同生效日期", "policy_contract", "date_period", False,
        EngineTier.NATIVE_PDF, EngineTier.PADDLE_PP_OCRV5,
        ("scanned_page", "low_ocr_conf"),
        "日期数字精确校验，不允许近似放行。",
    ),
    InsuranceFieldSpec(
        "AppntBankAccNo", "银行账号", "policy_contract", "identifier", True,
        EngineTier.NATIVE_PDF, EngineTier.PADDLE_PP_OCRV5,
        ("scanned_page", "grid_box_digits", "baseline_shift"),
        "格线框账号基线偏移时，视觉 OCR 可用于交叉核对连写/断开数字。",
    ),
    InsuranceFieldSpec(
        "BnfNames", "身故受益人", "policy_contract", "party", True,
        EngineTier.NATIVE_PDF, EngineTier.PADDLE_VL_1_8,
        ("scanned_table", "multi_beneficiary_table", "merged_cells"),
        "多受益人比例表格在扫描件或合并单元格场景下适合 VL 表格结构复核。",
    ),
    # --- Product Manual (10 core fields) ---
    InsuranceFieldSpec(
        "InsurerName", "公司主体名称", "product_manual", "party", False,
        EngineTier.NATIVE_PDF, EngineTier.PADDLE_PP_OCRV5,
        ("scanned_cover", "garbled_cmap"),
        "机构主体名称不可错漏。",
    ),
    InsuranceFieldSpec(
        "ProductName", "产品说明书名称", "product_manual", "identifier", False,
        EngineTier.NATIVE_PDF, EngineTier.PADDLE_PP_OCRV5,
        ("scanned_cover", "stylized_font"),
        "艺术字/图片封面标题适合轻量 OCR 交叉核对。",
    ),
    InsuranceFieldSpec(
        "ClauseReference", "对应条款名称", "product_manual", "clause", False,
        EngineTier.NATIVE_PDF, EngineTier.PADDLE_PP_OCRV5,
        ("garbled_cmap", "wrapped_book_title"),
        "书名号跨行折行需保持完整条款引用一致。",
    ),
    InsuranceFieldSpec(
        "EligibilityCondition", "投保条件与计算假设", "product_manual", "clause", False,
        EngineTier.NATIVE_PDF, EngineTier.PADDLE_VL_1_8,
        ("multi_column_layout", "scanned_page", "rate_or_waiting_period_diff"),
        "等待期、犹豫期、演示利率等短整数与百分数严禁漏检。",
    ),
    InsuranceFieldSpec(
        "BenefitScope", "保险责任", "product_manual", "clause", False,
        EngineTier.NATIVE_PDF, EngineTier.PADDLE_VL_1_8,
        ("multi_column_layout", "garbled_cmap", "complex_clause_table"),
        "责任条款变更须全量覆盖，不得仅看首段。",
    ),
    InsuranceFieldSpec(
        "Exclusions", "责任免除", "product_manual", "clause", False,
        EngineTier.NATIVE_PDF, EngineTier.PADDLE_VL_1_8,
        ("multi_column_layout", "garbled_cmap", "negation_polarity_diff"),
        "否定词/免责条目差异属高风险合规项，AI 禁止折叠或消除。",
    ),
    InsuranceFieldSpec(
        "PayoutFormula", "给付比例与公式", "product_manual", "monetary", False,
        EngineTier.NATIVE_PDF, EngineTier.PADDLE_VL_1_8,
        ("formula_or_superscript", "percentage_diff", "scanned_table"),
        "公式、上下标与给付比例表是 VL 版面/公式解析的高价值边界场景。",
    ),
    InsuranceFieldSpec(
        "DisclaimerNote", "风险提示与免责声明", "product_manual", "clause", False,
        EngineTier.NATIVE_PDF, EngineTier.PADDLE_PP_OCRV5,
        ("scanned_page", "garbled_cmap"),
        "监管合规提示语须逐句一致。",
    ),
    InsuranceFieldSpec(
        "VersionOrFiling", "产品版本号或备案标识", "product_manual", "identifier", False,
        EngineTier.NATIVE_PDF, EngineTier.PADDLE_PP_OCRV5,
        ("scanned_footer", "low_ocr_conf"),
        "版本号/备案号数字差异必须检出。",
    ),
    InsuranceFieldSpec(
        "BenefitTableSummary", "利益演示表/现金价值表结构核验", "product_manual", "table", False,
        EngineTier.NATIVE_PDF, EngineTier.PADDLE_VL_1_8,
        ("table_extraction_error", "complex_or_uncertain_table", "cross_page_table_continuation", "scanned_table"),
        "利益演示表与现金价值表跨页续表、多级表头与密集数值列是 PaddleOCR-VL-1.8 最核心潜在增量场景。",
    ),
)

_FIELD_INDEX: dict[str, InsuranceFieldSpec] = {spec.field_key: spec for spec in INSURANCE_FIELD_SUITABILITY_MATRIX}


INSURANCE_FIELD_SPECS: tuple[InsuranceFieldV2Spec, ...] = (
    InsuranceFieldV2Spec("PolicyNo", "保单号/合同号", "policy_contract", "identifier", True, "L3_REMOTE_PP_OCRV5"),
    InsuranceFieldV2Spec("RiskName", "险种名称/投保险种", "policy_contract", "identifier", False, "L3_REMOTE_PP_OCRV5"),
    InsuranceFieldV2Spec("SumAssured", "基本保险金额", "policy_contract", "amount", False, "L3_REMOTE_PP_OCRV5"),
    InsuranceFieldV2Spec("FirstPremium", "首期保险费/期交保费", "policy_contract", "amount", False, "L3_REMOTE_PP_OCRV5"),
    InsuranceFieldV2Spec("EffectiveDate", "合同生效日期", "policy_contract", "date", False, "L3_REMOTE_PP_OCRV5"),
    InsuranceFieldV2Spec("InsurancePeriod", "保险期间", "policy_contract", "date", False, "L3_REMOTE_PP_OCRV5"),
    InsuranceFieldV2Spec("PaymentPeriod", "交费期间", "policy_contract", "date", False, "L3_REMOTE_PP_OCRV5"),
    InsuranceFieldV2Spec("WaitingPeriod", "等待期", "policy_contract", "amount", False, "L3_REMOTE_PP_OCRV5"),
    InsuranceFieldV2Spec("CoolingOffPeriod", "犹豫期", "policy_contract", "amount", False, "L3_REMOTE_PP_OCRV5"),
    InsuranceFieldV2Spec("ApplicantName", "投保人姓名", "policy_contract", "party", True, "L3_REMOTE_PP_OCRV5"),
    InsuranceFieldV2Spec("InsuredName", "被保险人姓名", "policy_contract", "party", True, "L3_REMOTE_PP_OCRV5"),
    InsuranceFieldV2Spec("BeneficiaryInfo", "受益人信息", "policy_contract", "party", True, "L3_REMOTE_PP_OCRV5"),
    InsuranceFieldV2Spec(
        "CashValueTable",
        "现金价值表",
        "policy_contract",
        "table",
        False,
        "L4_REMOTE_PADDLE_VL",
        requires_table_context=True,
        requires_kv_context=False,
    ),
    InsuranceFieldV2Spec(
        "BenefitTableSummary",
        "利益演示表/现金价值表",
        "product_manual",
        "table",
        False,
        "L4_REMOTE_PADDLE_VL",
        requires_table_context=True,
        requires_kv_context=False,
    ),
    InsuranceFieldV2Spec("Exclusions", "责任免除条款", "product_manual", "clause", False, "L3_REMOTE_PP_OCRV5"),
)

_SPEC_BY_KEY: dict[str, InsuranceFieldV2Spec] = {spec.field_key: spec for spec in INSURANCE_FIELD_SPECS}


def get_insurance_field_spec(field_key: str) -> InsuranceFieldV2Spec | None:
    return _SPEC_BY_KEY.get(str(field_key or "").strip())


def get_insurance_field_matrix(doc_type: str | None = None) -> list[dict[str, Any]]:
    items = INSURANCE_FIELD_SUITABILITY_MATRIX
    if doc_type:
        norm = doc_type.strip().lower()
        items = tuple(s for s in items if s.doc_type == norm)
    return [s.to_dict() for s in items]


def assess_insurance_field_routing(
    field_key: str,
    *,
    page_signals: set[str] | list[str] | tuple[str, ...],
) -> dict[str, Any]:
    """Recommend primary vs auxiliary engine for a specific insurance field given page signals."""
    spec = _FIELD_INDEX.get(field_key)
    signals = {str(s).strip().lower() for s in page_signals if str(s).strip()}
    if spec is None:
        return {
            "fieldKey": field_key,
            "known": False,
            "recommendedEngine": EngineTier.NATIVE_PDF.value,
            "auxiliaryTriggered": False,
            "matchedTriggers": [],
        }
    matched = sorted(signals.intersection(spec.trigger_conditions))
    use_aux = bool(matched)
    return {
        "fieldKey": spec.field_key,
        "labelZh": spec.label_zh,
        "docType": spec.doc_type,
        "category": spec.category,
        "piiSensitive": spec.pii_sensitive,
        "known": True,
        "recommendedEngine": (spec.auxiliary_engine_when_difficult if use_aux else spec.primary_engine).value,
        "auxiliaryTriggered": use_aux,
        "matchedTriggers": matched,
        "failClosedNotes": spec.fail_closed_notes,
    }


def _normalize_numeric_token(raw: str) -> str:
    s = raw.strip()
    s = _THOUSANDS_RE.sub("", s)
    s = re.sub(r"\s+", "", s)
    s = s.replace("￥", "¥").replace("％", "%")
    return s


def extract_critical_numeric_tokens(text: str) -> list[str]:
    """Extract normalized critical numbers/amounts/percentages/units while preserving bare 1-5 digit integers."""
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
    only_in_source_a: list[str]
    only_in_source_b: list[str]
    shared: list[str]
    has_conflict: bool

    @property
    def only_in_a(self) -> list[str]:
        return self.only_in_source_a

    @property
    def only_in_b(self) -> list[str]:
        return self.only_in_source_b

    def to_dict(self) -> dict[str, Any]:
        return {
            "onlyInSourceA": list(self.only_in_source_a),
            "onlyInSourceB": list(self.only_in_source_b),
            "onlyInA": list(self.only_in_source_a),
            "onlyInB": list(self.only_in_source_b),
            "shared": list(self.shared),
            "hasConflict": self.has_conflict,
        }


def compare_critical_numeric_tokens(text_a: str, text_b: str) -> NumericTokenDiff:
    """Multiset-aware comparison of critical numeric/amount/percentage/unit tokens."""
    toks_a = extract_critical_numeric_tokens(text_a)
    toks_b = extract_critical_numeric_tokens(text_b)

    counts_a: dict[str, int] = {}
    for t in toks_a:
        counts_a[t] = counts_a.get(t, 0) + 1
    counts_b: dict[str, int] = {}
    for t in toks_b:
        counts_b[t] = counts_b.get(t, 0) + 1

    all_keys = sorted(set(counts_a) | set(counts_b))
    only_a: list[str] = []
    only_b: list[str] = []
    shared: list[str] = []
    for k in all_keys:
        ca = counts_a.get(k, 0)
        cb = counts_b.get(k, 0)
        common = min(ca, cb)
        shared.extend([k] * common)
        if ca > cb:
            only_a.extend([k] * (ca - cb))
        elif cb > ca:
            only_b.extend([k] * (cb - ca))

    return NumericTokenDiff(
        only_in_source_a=only_a,
        only_in_source_b=only_b,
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

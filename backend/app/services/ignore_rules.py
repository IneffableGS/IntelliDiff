from __future__ import annotations

import re
import secrets
import unicodedata
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.governance import IgnoreRuleRow
from app.services.records import ApiError

RULE_TYPES = ("field", "region")
MIN_BOUNDED_PATTERN_LEN = 4
_NON_BLOCKING_CHECK_STATUSES = {
    "MATCH",
    "OLD_MATCH_XML_ONLY",
    "NEW_MATCH_XML_ONLY",
    "XML_ONLY",
}
_CORE_BLOCKERS = {"ContNo", "AppntName", "AppntIDNo", "InsuredName", "InsuredIDNo", "Amnt"}

# Protected high-risk field keys that must never be exempted via ignore rules.
_PROTECTED_HIGH_RISK_FIELD_KEYS = frozenset(
    {
        "contno",
        "policyno",
        "policy_no",
        "appntidno",
        "insuredidno",
        "amnt",
        "suminsured",
        "sum_insured",
        "shiftpremandprem",
        "totalpremium",
        "total_premium",
        "prem",
        "cvalidate",
        "effectivedate",
        "effective_date",
        "payyears",
        "years",
        "payintv",
        "appntbankaccno",
        "bnfnames",
        "riderschedule",
    }
)

_DATE_RE = re.compile(
    r"(?:\d{4}\s*[-/.年]\s*\d{1,2}\s*[-/.月]\s*\d{1,2}\s*日?"
    r"|\d{4}\s*年\s*\d{1,2}\s*月"
    r"|\d{1,2}\s*月\s*\d{1,2}\s*日"
    r"|[零〇一二三四五六七八九十壹贰叁肆伍陆柒捌玖拾]{2,4}\s*年\s*[零〇一二三四五六七八九十壹贰叁肆伍陆柒捌玖拾]{1,3}\s*月(?:\s*[零〇一二三四五六七八九十壹贰叁肆伍陆柒捌玖拾]{1,3}\s*日)?)"
)
_AMOUNT_RE = re.compile(
    r"(?:[¥￥$]\s*\d"
    r"|\d[\d,]*(?:\.\d+)?\s*(?:万元|亿元|元|圆|rmb|cny|usd|hkd)"
    r"|(?:人民币|RMB|CNY)\s*[零〇一二三四五六七八九十百千万亿两壹贰叁肆伍陆柒捌玖拾佰仟萬億\d,.]+"
    r"|[零〇一二三四五六七八九十百千万亿两壹贰叁肆伍陆柒捌玖拾佰仟萬億]+\s*(?:万元|亿元|元整|元|圆整|圆))",
    re.IGNORECASE,
)
_AMOUNT_FIELD_RE = re.compile(
    r"(?:保额|保费|金额|现金价值|给付|赔付|免赔额|保单价值|amnt|prem|amount|fee|sum_insured)",
    re.IGNORECASE,
)
_DATE_FIELD_RE = re.compile(
    r"(?:日期|生效日|起期|止期|出生日|签发日|期满日|date|validate|birthday)",
    re.IGNORECASE,
)
_RATIO_RE = re.compile(
    r"(?:\d+(?:\.\d+)?\s*[%％‰]"
    r"|(?:百分之|千分之|万分之|十分之)[\d.零〇一二三四五六七八九十百千万壹贰叁肆伍陆柒捌玖拾佰仟点]+"
    r"|[一二三四五六七八九十壹贰叁肆伍陆柒捌玖拾](?:点[一二三四五六七八九])?[成折])",
    re.IGNORECASE,
)
_RATIO_FIELD_RE = re.compile(
    r"(?:比例|费率|利率|折算|份额|比率|赔付比|rate|ratio|percent)",
    re.IGNORECASE,
)
_NEGATION_CN_TERMS = (
    "不承担",
    "不予",
    "不得",
    "不再",
    "并非",
    "绝不",
    "严禁",
    "免除",
    "除外",
    "免责",
    "免赔",
    "无权",
    "无效",
    "无需",
    "无须",
    "不必",
    "禁止",
    "不可",
    "不能",
    "不适用",
    "不负",
    "不赔",
    "不退",
    "拒绝",
    "终止",
    "解除",
    "丧失",
    "放弃",
    "仅承担",
    "仅赔付",
    "只赔付",
    "仅限",
    "必须",
    "应当",
    "不",
    "无",
    "非",
    "未",
    "免",
    "须",
    "仅",
    "只",
)
_NEGATION_EN_RE = re.compile(
    r"\b(?:not|no|never|without|exclude|excluded|exclusion|exempt|except|prohibit|forbid|must|shall|only|unless|void|invalid|waive|forfeit|terminate|cancel)\b",
    re.IGNORECASE,
)
_STAMP_KEYWORDS = ("stamp", "seal", "印章", "公章", "签章", "骑缝章")
_SIGNATURE_KEYWORDS = (
    "signature",
    "digital_signature",
    "pkcs",
    "sm2",
    "cert",
    "certificate",
    "integrity",
    "电子签名",
    "数字签名",
    "签章完整性",
)
_QR_KEYWORDS = ("qr", "qrcode", "barcode", "二维码", "条码")
_UNINSPECTED_KEYWORDS = (
    "uninspected",
    "coverage_gap",
    "ocr_failed",
    "ocr_error",
    "parse_error",
    "parse_failed",
    "cmap",
    "garbled",
    "uncovered",
    "undecodable",
    "未检查",
    "未检区域",
    "未覆盖",
    "解析失败",
    "乱码",
)
_THOUSANDS_RE = re.compile(r"(?<=\d),(?=\d{3}(?:\D|$))")
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_CN_NUMBER_RE = re.compile(
    r"[零〇一二三四五六七八九十百千万亿两壹贰叁肆伍陆柒捌玖拾佰仟萬億]+"
    r"(?:点[零〇一二三四五六七八九壹贰叁肆伍陆柒捌玖]+)?"
)
_HIGH_RISK_SUBSTANTIVE_TYPES = frozenset(
    {"business_content", "text", "numeric", "table_data", "graphic", "qr", "pdf_object", "page_structure"}
)
_HIGH_RISK_EVENT_CHANNELS = frozenset({"qr", "stamps", "objects", "integrity", "tables", "numeric"})


def _extract_cn_numbers(text: str) -> list[str]:
    norm = unicodedata.normalize("NFKC", text or "")
    return _CN_NUMBER_RE.findall(norm)


def _normalize_token(value: str | None) -> str:
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = re.sub(r"\s+", " ", text).strip().lower()
    return text


def _compact_field_key(value: str | None) -> str:
    return re.sub(r"[\s_\-:：]+", "", _normalize_token(value))


def _extract_numbers(text: str) -> list[str]:
    norm = unicodedata.normalize("NFKC", text or "")
    # Normalize thousands separators repeatedly (e.g. 1,000,000 -> 1000000).
    prev = None
    while prev != norm:
        prev = norm
        norm = _THOUSANDS_RE.sub("", norm)
    nums = _NUMBER_RE.findall(norm)
    out: list[str] = []
    for n in nums:
        if "." in n:
            stripped = n.rstrip("0").rstrip(".")
            out.append(stripped or "0")
        else:
            out.append(n.lstrip("0") or "0")
    return out


def _negation_signature(text: str) -> tuple[tuple[str, int], ...]:
    norm = _normalize_token(text)
    if not norm:
        return ()
    counts: dict[str, int] = {}
    for term in _NEGATION_CN_TERMS:
        c = norm.count(term)
        if c:
            counts[term] = c
    for m in _NEGATION_EN_RE.findall(norm):
        k = f"en:{m.lower()}"
        counts[k] = counts.get(k, 0) + 1
    return tuple(sorted(counts.items()))


def check_hard_guard_for_diff(diff: dict[str, Any]) -> str | None:
    """Return a non-empty guard reason if this diff is high-risk and non-exemptable."""
    if not isinstance(diff, dict):
        return None
    diff_type = _normalize_token(diff.get("diffType"))
    ev = diff.get("evidence") if isinstance(diff.get("evidence"), dict) else {}
    ev_kind = _normalize_token(ev.get("kind"))
    field_key = str(diff.get("fieldKey") or "")
    field_label = str(diff.get("fieldLabel") or "")
    old_text = str(diff.get("oldText") or "")
    new_text = str(diff.get("newText") or "")
    combined_meta = " ".join(
        [diff_type, ev_kind, _normalize_token(field_key), _normalize_token(field_label)]
    )
    combined_all = f"{combined_meta} {_normalize_token(old_text)} {_normalize_token(new_text)}"

    # 1. Uninspected regions / OCR or parse failures / CMap garbling
    if (
        diff_type in {"uninspected", "coverage_gap", "ocr_error", "parse_error"}
        or bool(ev.get("ocrFailed"))
        or bool(ev.get("parseFailed"))
        or bool(ev.get("garbled"))
        or any(kw in combined_meta for kw in _UNINSPECTED_KEYWORDS)
    ):
        return "hard_guard:uninspected_region"

    # 2. Electronic signature / digital signature / PKCS / SM2
    if (
        (diff_type == "pdf_object" and any(kw in combined_all for kw in _SIGNATURE_KEYWORDS))
        or any(kw in ev_kind for kw in _SIGNATURE_KEYWORDS)
        or any(kw in f"{_normalize_token(field_key)} {_normalize_token(field_label)}" for kw in _SIGNATURE_KEYWORDS)
    ):
        return "hard_guard:electronic_signature"

    # 3. QR / barcode payload
    if diff_type == "qr" or any(kw in combined_meta for kw in _QR_KEYWORDS):
        return "hard_guard:qr_payload"

    # 4. Stamp / seal
    if (
        (diff_type == "graphic" and any(kw in combined_all for kw in _STAMP_KEYWORDS))
        or any(kw in ev_kind for kw in _STAMP_KEYWORDS)
        or any(kw in f"{_normalize_token(field_key)} {_normalize_token(field_label)}" for kw in _STAMP_KEYWORDS)
    ):
        return "hard_guard:stamp"

    # 5. Protected high-risk field key
    if _compact_field_key(field_key) in _PROTECTED_HIGH_RISK_FIELD_KEYS:
        return f"hard_guard:protected_field:{field_key}"

    # 6. Negation / polarity change
    old_neg = _negation_signature(old_text)
    new_neg = _negation_signature(new_text)
    if old_neg != new_neg:
        return "hard_guard:negation_polarity"

    # 7. Date change
    old_dates = _DATE_RE.findall(unicodedata.normalize("NFKC", old_text))
    new_dates = _DATE_RE.findall(unicodedata.normalize("NFKC", new_text))
    if (old_dates or new_dates) and old_dates != new_dates:
        return "hard_guard:date"
    if _DATE_FIELD_RE.search(f"{field_key} {field_label}") and _normalize_token(old_text) != _normalize_token(new_text):
        return "hard_guard:date"

    # 8. Amount change
    if (
        _AMOUNT_RE.search(old_text)
        or _AMOUNT_RE.search(new_text)
        or _AMOUNT_FIELD_RE.search(f"{field_key} {field_label}")
    ) and _normalize_token(old_text) != _normalize_token(new_text):
        return "hard_guard:amount"

    # 9. Ratio / rate change
    old_ratios = _RATIO_RE.findall(unicodedata.normalize("NFKC", old_text))
    new_ratios = _RATIO_RE.findall(unicodedata.normalize("NFKC", new_text))
    if (old_ratios or new_ratios) and old_ratios != new_ratios:
        return "hard_guard:ratio_rate"
    if _RATIO_FIELD_RE.search(f"{field_key} {field_label}") and _normalize_token(old_text) != _normalize_token(new_text):
        return "hard_guard:ratio_rate"

    # 10. Numeric / table value change (Arabic + Chinese simplified & financial numerals)
    old_nums = _extract_numbers(old_text)
    new_nums = _extract_numbers(new_text)
    if diff_type == "numeric":
        return "hard_guard:numeric"
    if old_nums != new_nums:
        return "hard_guard:numeric"
    old_cn_nums = _extract_cn_numbers(old_text)
    new_cn_nums = _extract_cn_numbers(new_text)
    if old_cn_nums != new_cn_nums:
        return "hard_guard:numeric_cn"

    # 11. Mixed / fused event evidence or high-risk substantive diff with missing text evidence
    ev_channels = ev.get("channels") or diff.get("channels")
    if isinstance(ev_channels, (list, set, tuple)):
        norm_chs = {_normalize_token(c) for c in ev_channels}
        if norm_chs & _HIGH_RISK_EVENT_CHANNELS:
            return f"hard_guard:mixed_channel:{sorted(norm_chs & _HIGH_RISK_EVENT_CHANNELS)[0]}"

    for sub_key in ("subDiffs", "evidences", "evidenceRefs"):
        sub_list = ev.get(sub_key) or diff.get(sub_key)
        if isinstance(sub_list, list):
            for sub in sub_list:
                if isinstance(sub, dict):
                    sub_guard = check_hard_guard_for_diff(sub)
                    if sub_guard:
                        return f"hard_guard:nested:{sub_guard}"

    risk = _normalize_token(diff.get("risk"))
    if (
        risk == "high"
        and diff_type in _HIGH_RISK_SUBSTANTIVE_TYPES
        and not old_text.strip()
        and not new_text.strip()
        and not bool(ev.get("informational"))
    ):
        return "hard_guard:high_risk_missing_text_evidence"

    return None


def check_hard_guard_for_check(check: dict[str, Any]) -> str | None:
    """Return a non-empty guard reason if a core-field check is high-risk and non-exemptable."""
    if not isinstance(check, dict):
        return None
    status = str(check.get("status") or "").strip()
    if status in _NON_BLOCKING_CHECK_STATUSES:
        return None
    field_key = str(check.get("fieldKey") or "")
    field_label = str(check.get("fieldLabel") or "")
    old_val = str(check.get("oldPdfValue") or "")
    new_val = str(check.get("newPdfValue") or "")

    if _compact_field_key(field_key) in _PROTECTED_HIGH_RISK_FIELD_KEYS:
        return f"hard_guard:protected_field:{field_key}"

    return check_hard_guard_for_diff(
        {
            "diffType": "business_content",
            "fieldKey": field_key,
            "fieldLabel": field_label,
            "oldText": old_val,
            "newText": new_val,
        }
    )


def _validate_field_rule_key(field_key: str) -> None:
    norm = _normalize_token(field_key)
    compact = _compact_field_key(field_key)
    if not norm:
        raise ApiError(400, "validation_error", "字段级忽略规则必须填写 fieldKey / 关键字")
    if (
        compact in _PROTECTED_HIGH_RISK_FIELD_KEYS
        or _AMOUNT_FIELD_RE.search(field_key)
        or _DATE_FIELD_RE.search(field_key)
        or _RATIO_FIELD_RE.search(field_key)
        or any(kw in norm for kw in (*_STAMP_KEYWORDS, *_SIGNATURE_KEYWORDS, *_QR_KEYWORDS, *_UNINSPECTED_KEYWORDS))
    ):
        raise ApiError(
            400,
            "hard_guard_violation",
            f"字段 {field_key} 属于高风险受保护字段/类别，禁止配置忽略规则豁免",
        )
    if len(compact) < MIN_BOUNDED_PATTERN_LEN and not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{1,}", field_key.strip()):
        raise ApiError(
            400,
            "validation_error",
            f"忽略规则关键字长度不得少于 {MIN_BOUNDED_PATTERN_LEN} 个字符（已废除 2 字符宽泛子串匹配），或须为精确字段标识",
        )


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _new_rule_id() -> str:
    return f"IR-{secrets.token_hex(4).upper()}"


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def to_api(row: IgnoreRuleRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "ruleType": row.rule_type,
        "templatePrefix": row.template_prefix or "",
        "fieldKey": row.field_key or "",
        "page": row.page,
        "x1": row.x1,
        "y1": row.y1,
        "x2": row.x2,
        "y2": row.y2,
        "tolerance": float(row.tolerance if row.tolerance is not None else 0.0),
        "enabled": bool(row.enabled),
        "reason": row.reason or "",
        "createdBy": row.created_by or "质检复核员",
        "createdAt": _iso(row.created_at),
        "updatedAt": _iso(row.updated_at),
    }


def _parse_unit_float(value: object, label: str) -> float:
    if isinstance(value, bool):
        raise ApiError(400, "validation_error", f"{label} 须为 0.0–1.0 的数值")
    try:
        parsed = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise ApiError(400, "validation_error", f"{label} 须为 0.0–1.0 的数值") from exc
    if not (0.0 <= parsed <= 1.0):
        raise ApiError(400, "validation_error", f"{label} 必须在 0.0 与 1.0 之间")
    return round(parsed, 4)


def _normalize_region_fields(payload: dict[str, Any], *, partial: bool, existing: IgnoreRuleRow | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if not partial or "page" in payload:
        raw_page = payload.get("page")
        if raw_page is None or raw_page == "" or raw_page == 0:
            out["page"] = None
        elif isinstance(raw_page, bool):
            raise ApiError(400, "validation_error", "page 须为正整数或留空")
        else:
            try:
                page_int = int(raw_page)
            except (TypeError, ValueError) as exc:
                raise ApiError(400, "validation_error", "page 须为正整数或留空") from exc
            if page_int < 0 or page_int > 9999:
                raise ApiError(400, "validation_error", "page 超出合理范围")
            out["page"] = page_int if page_int > 0 else None

    coords_touched = any(k in payload for k in ("x1", "y1", "x2", "y2"))
    if not partial or coords_touched:
        x1 = _parse_unit_float(payload.get("x1", existing.x1 if existing else None), "x1")
        y1 = _parse_unit_float(payload.get("y1", existing.y1 if existing else None), "y1")
        x2 = _parse_unit_float(payload.get("x2", existing.x2 if existing else None), "x2")
        y2 = _parse_unit_float(payload.get("y2", existing.y2 if existing else None), "y2")
        if x1 >= x2 or y1 >= y2:
            raise ApiError(400, "validation_error", "坐标区域须满足 x1 < x2 且 y1 < y2")
        out["x1"] = x1
        out["y1"] = y1
        out["x2"] = x2
        out["y2"] = y2
    return out


def list_ignore_rules(
    session: Session,
    *,
    rule_type: str | None = None,
    template_prefix: str | None = None,
    enabled: bool | None = None,
) -> list[dict[str, Any]]:
    stmt = select(IgnoreRuleRow)
    if rule_type and rule_type.strip() and rule_type != "ALL":
        rt = rule_type.strip()
        if rt not in RULE_TYPES:
            raise ApiError(400, "validation_error", f"ruleType 必须为 {' / '.join(RULE_TYPES)}")
        stmt = stmt.where(IgnoreRuleRow.rule_type == rt)
    if enabled is not None:
        stmt = stmt.where(IgnoreRuleRow.enabled == enabled)
    rows = list(session.scalars(stmt.order_by(IgnoreRuleRow.created_at.desc())).all())
    if template_prefix and template_prefix.strip():
        needle = template_prefix.strip().lower()
        rows = [
            row
            for row in rows
            if not (row.template_prefix or "").strip()
            or needle in (row.template_prefix or "").lower()
            or (row.template_prefix or "").lower() in needle
        ]
    return [to_api(row) for row in rows]


def get_active_ignore_rules(session: Session) -> list[IgnoreRuleRow]:
    return list(
        session.scalars(
            select(IgnoreRuleRow)
            .where(IgnoreRuleRow.enabled.is_(True))
            .order_by(IgnoreRuleRow.created_at.asc())
        ).all()
    )


def create_ignore_rule(
    session: Session,
    payload: object,
    *,
    created_by: str,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ApiError(400, "validation_error", "请求体必须为 JSON 对象")
    rule_type = str(payload.get("ruleType") or "").strip()
    if rule_type not in RULE_TYPES:
        raise ApiError(400, "validation_error", "ruleType 必须为 field 或 region")

    template_prefix = str(payload.get("templatePrefix") or "").strip()[:120]
    reason = str(payload.get("reason") or "").strip()[:500]
    enabled = bool(payload.get("enabled", True))
    default_tol = 1.0 if rule_type == "region" else 0.0
    raw_tol = payload.get("tolerance")
    tolerance = (
        _parse_unit_float(raw_tol, "tolerance") if raw_tol is not None else default_tol
    )

    now = _now()
    if rule_type == "field":
        field_key = str(payload.get("fieldKey") or "").strip()[:120]
        _validate_field_rule_key(field_key)
        name = str(payload.get("name") or "").strip()[:200] or f"字段豁免 · {field_key}"
        row = IgnoreRuleRow(
            id=_new_rule_id(),
            name=name,
            rule_type="field",
            template_prefix=template_prefix,
            field_key=field_key,
            page=None,
            x1=None,
            y1=None,
            x2=None,
            y2=None,
            tolerance=tolerance,
            enabled=enabled,
            reason=reason,
            created_by=(created_by or "质检复核员").strip()[:200] or "质检复核员",
            created_at=now,
            updated_at=now,
        )
    else:
        region = _normalize_region_fields(payload, partial=False)
        field_key = str(payload.get("fieldKey") or "").strip()[:120]
        page_label = f"P.{region['page']}" if region["page"] else "全页"
        name = (
            str(payload.get("name") or "").strip()[:200]
            or f"区域豁免 · {page_label} ({region['x1']:.2f},{region['y1']:.2f})"
        )
        row = IgnoreRuleRow(
            id=_new_rule_id(),
            name=name,
            rule_type="region",
            template_prefix=template_prefix,
            field_key=field_key,
            page=region["page"],
            x1=region["x1"],
            y1=region["y1"],
            x2=region["x2"],
            y2=region["y2"],
            tolerance=tolerance,
            enabled=enabled,
            reason=reason,
            created_by=(created_by or "质检复核员").strip()[:200] or "质检复核员",
            created_at=now,
            updated_at=now,
        )
    session.add(row)
    session.flush()
    return to_api(row)


def update_ignore_rule(
    session: Session,
    rule_id: str,
    payload: object,
) -> dict[str, Any] | None:
    if not isinstance(payload, dict):
        raise ApiError(400, "validation_error", "请求体必须为 JSON 对象")
    row = session.get(IgnoreRuleRow, rule_id)
    if row is None:
        return None
    if "name" in payload:
        name = str(payload.get("name") or "").strip()[:200]
        if not name:
            raise ApiError(400, "validation_error", "规则名称不能为空")
        row.name = name
    if "templatePrefix" in payload:
        row.template_prefix = str(payload.get("templatePrefix") or "").strip()[:120]
    if "fieldKey" in payload:
        fk = str(payload.get("fieldKey") or "").strip()[:120]
        if row.rule_type == "field":
            _validate_field_rule_key(fk)
        row.field_key = fk
    if "reason" in payload:
        row.reason = str(payload.get("reason") or "").strip()[:500]
    if "enabled" in payload:
        row.enabled = bool(payload.get("enabled"))
    if "tolerance" in payload and payload.get("tolerance") is not None:
        row.tolerance = _parse_unit_float(payload.get("tolerance"), "tolerance")
    if row.rule_type == "region":
        region = _normalize_region_fields(payload, partial=True, existing=row)
        for k, v in region.items():
            setattr(row, k, v)
    row.updated_at = _now()
    session.flush()
    return to_api(row)


def delete_ignore_rule(session: Session, rule_id: str) -> dict[str, Any] | None:
    row = session.get(IgnoreRuleRow, rule_id)
    if row is None:
        return None
    snapshot = to_api(row)
    session.delete(row)
    session.flush()
    return snapshot


def _template_matches(
    rule: IgnoreRuleRow,
    *,
    policy_no: str = "",
    product_name: str = "",
    old_name: str = "",
    new_name: str = "",
) -> bool:
    prefix = (rule.template_prefix or "").strip().lower()
    if not prefix:
        return True
    haystacks = [
        (policy_no or "").strip().lower(),
        (product_name or "").strip().lower(),
        (old_name or "").strip().lower(),
        (new_name or "").strip().lower(),
    ]
    return any(h and (h.startswith(prefix) or prefix in h) for h in haystacks)


def _bounded_pattern_matches(norm_key: str, norm_text: str) -> bool:
    """Match a pattern of length >= 4 only at token/punctuation boundaries (never broad substring)."""
    if len(re.sub(r"\s+", "", norm_key)) < MIN_BOUNDED_PATTERN_LEN:
        return False
    if norm_text == norm_key:
        return True
    pattern = re.compile(
        r"(?<![0-9A-Za-z_\u4e00-\u9fff])" + re.escape(norm_key) + r"(?![0-9A-Za-z_\u4e00-\u9fff])"
    )
    return pattern.search(norm_text) is not None


def _field_rule_matches_text(
    rule: IgnoreRuleRow,
    candidates: list[str],
    *,
    field_name_candidates: list[str] | None = None,
) -> bool:
    """Match field rule using ONLY:
    1. Exact normalized field-name equality, OR
    2. Boundary-anchored pattern of compact length >= 4.
    Broad 2-character substring matching is permanently abolished (ADR-03 / D1-3).
    """
    norm_key = _normalize_token(rule.field_key)
    compact_key = _compact_field_key(rule.field_key)
    if not norm_key:
        return False

    # 1. Exact normalized field name match
    for raw_name in field_name_candidates if field_name_candidates is not None else candidates:
        norm_name = _normalize_token(raw_name)
        if not norm_name:
            continue
        if norm_name == norm_key or _compact_field_key(raw_name) == compact_key:
            return True

    # 2. Boundary-anchored match for patterns with compact length >= 4
    if len(compact_key) < MIN_BOUNDED_PATTERN_LEN:
        return False
    for raw in candidates:
        norm_text = _normalize_token(raw)
        if not norm_text:
            continue
        if _bounded_pattern_matches(norm_key, norm_text):
            return True
    return False


def _bbox_pct_to_unit(bbox: dict[str, Any] | None) -> tuple[float, float, float, float] | None:
    if not isinstance(bbox, dict):
        return None
    try:
        x = float(bbox.get("x"))  # type: ignore[arg-type]
        y = float(bbox.get("y"))  # type: ignore[arg-type]
        w = float(bbox.get("w"))  # type: ignore[arg-type]
        h = float(bbox.get("h"))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if w <= 0 and h <= 0:
        return None
    rx1 = max(0.0, min(1.0, x / 100.0))
    ry1 = max(0.0, min(1.0, y / 100.0))
    rx2 = max(rx1, min(1.0, (x + max(w, 0.2)) / 100.0))
    ry2 = max(ry1, min(1.0, (y + max(h, 0.2)) / 100.0))
    return (rx1, ry1, rx2, ry2)


def _visual_within_tolerance(diff: dict[str, Any], tolerance: float) -> bool:
    if tolerance >= 1.0:
        return True
    evidence = diff.get("evidence") if isinstance(diff.get("evidence"), dict) else {}
    raw_type = str(diff.get("diffType") or "")
    if raw_type not in {"graphic"} and "ssimBefore" not in evidence and "ssimAfter" not in evidence:
        return True
    ssim_vals = [
        float(evidence[k])
        for k in ("ssimAfter", "ssimBefore", "ssim")
        if isinstance(evidence.get(k), (int, float))
    ]
    if not ssim_vals:
        return True
    delta = max(0.0, 1.0 - max(ssim_vals))
    return delta <= tolerance


def _region_rule_matches_diff(rule: IgnoreRuleRow, diff: dict[str, Any]) -> bool:
    if None in (rule.x1, rule.y1, rule.x2, rule.y2):
        return False
    rx1, ry1, rx2, ry2 = float(rule.x1), float(rule.y1), float(rule.x2), float(rule.y2)
    tol = float(rule.tolerance if rule.tolerance is not None else 1.0)
    if not _visual_within_tolerance(diff, tol):
        return False

    sides = [
        (diff.get("oldPage"), _bbox_pct_to_unit(diff.get("oldBBox"))),
        (diff.get("newPage"), _bbox_pct_to_unit(diff.get("newBBox"))),
    ]
    for side_page, unit_box in sides:
        if rule.page is not None and rule.page > 0:
            if side_page is None or int(side_page) != int(rule.page):
                continue
        if unit_box is None:
            continue
        bx1, by1, bx2, by2 = unit_box
        cx = (bx1 + bx2) / 2.0
        cy = (by1 + by2) / 2.0
        center_inside = rx1 <= cx <= rx2 and ry1 <= cy <= ry2
        ix1 = max(rx1, bx1)
        iy1 = max(ry1, by1)
        ix2 = min(rx2, bx2)
        iy2 = min(ry2, by2)
        inter_area = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
        box_area = max((bx2 - bx1) * (by2 - by1), 1e-9)
        if center_inside or (inter_area / box_area) >= 0.5:
            return True
    return False


def _exemption_meta(rule: IgnoreRuleRow) -> dict[str, Any]:
    return {
        "exempted": True,
        "exemptRuleId": rule.id,
        "exemptRuleName": rule.name,
        "exemptReason": rule.reason or rule.name,
    }


def apply_ignore_rules(
    rules: list[IgnoreRuleRow],
    *,
    policy_no: str = "",
    product_name: str = "",
    old_name: str = "",
    new_name: str = "",
    checks: list[dict[str, Any]] | None = None,
    compare_diffs: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    """Tag checks and engine diffs matching active ignore rules without deleting audit rows."""
    applicable = [
        r
        for r in rules
        if bool(r.enabled)
        and _template_matches(
            r,
            policy_no=policy_no,
            product_name=product_name,
            old_name=old_name,
            new_name=new_name,
        )
    ]

    updated_checks: list[dict[str, Any]] = []
    exempted_count = 0
    for item in checks or []:
        row = dict(item)
        status = str(row.get("status") or "")
        already_exempt = bool(row.get("exempted"))
        if status not in _NON_BLOCKING_CHECK_STATUSES:
            guard_reason = check_hard_guard_for_check(row)
            if guard_reason is not None:
                # Hard guard: never allow high-risk checks to be exempted or remain exempted.
                for k in ("exempted", "exemptRuleId", "exemptRuleName", "exemptReason"):
                    row.pop(k, None)
                matched_attempt = any(
                    (
                        rule.rule_type == "field"
                        and _field_rule_matches_text(
                            rule,
                            [
                                str(row.get("fieldKey") or ""),
                                str(row.get("fieldLabel") or ""),
                                str(row.get("oldPdfValue") or ""),
                                str(row.get("newPdfValue") or ""),
                            ],
                            field_name_candidates=[
                                str(row.get("fieldKey") or ""),
                                str(row.get("fieldLabel") or ""),
                            ],
                        )
                    )
                    or (rule.rule_type == "region" and _region_rule_matches_diff(rule, row))
                    for rule in applicable
                )
                if matched_attempt or already_exempt:
                    row["ignoreGuardBlocked"] = True
                    row["ignoreGuardReason"] = guard_reason
            else:
                matched_rule: IgnoreRuleRow | None = None
                for rule in applicable:
                    if rule.rule_type == "field" and _field_rule_matches_text(
                        rule,
                        [
                            str(row.get("fieldKey") or ""),
                            str(row.get("fieldLabel") or ""),
                            str(row.get("oldPdfValue") or ""),
                            str(row.get("newPdfValue") or ""),
                        ],
                        field_name_candidates=[
                            str(row.get("fieldKey") or ""),
                            str(row.get("fieldLabel") or ""),
                        ],
                    ):
                        matched_rule = rule
                        break
                    if rule.rule_type == "region" and _region_rule_matches_diff(rule, row):
                        matched_rule = rule
                        break
                if matched_rule is not None:
                    row.update(_exemption_meta(matched_rule))
                    exempted_count += 1
                elif already_exempt:
                    exempted_count += 1
        updated_checks.append(row)

    updated_diffs: list[dict[str, Any]] = []
    for item in compare_diffs or []:
        diff = dict(item)
        already_exempt = bool(diff.get("exempted"))
        guard_reason = check_hard_guard_for_diff(diff)
        if guard_reason is not None:
            for k in ("exempted", "exemptRuleId", "exemptRuleName", "exemptReason"):
                diff.pop(k, None)
            ev = diff.get("evidence") if isinstance(diff.get("evidence"), dict) else {}
            matched_attempt = any(
                (
                    rule.rule_type == "field"
                    and _field_rule_matches_text(
                        rule,
                        [
                            str(diff.get("fieldKey") or ""),
                            str(diff.get("fieldLabel") or ""),
                            str(diff.get("oldText") or ""),
                            str(diff.get("newText") or ""),
                            str(ev.get("column") or ""),
                        ],
                        field_name_candidates=[
                            str(diff.get("fieldKey") or ""),
                            str(diff.get("fieldLabel") or ""),
                            str(ev.get("column") or ""),
                        ],
                    )
                )
                or (rule.rule_type == "region" and _region_rule_matches_diff(rule, diff))
                for rule in applicable
            )
            if matched_attempt or already_exempt:
                diff["ignoreGuardBlocked"] = True
                diff["ignoreGuardReason"] = guard_reason
        else:
            matched_rule = None
            for rule in applicable:
                if rule.rule_type == "field":
                    ev = diff.get("evidence") if isinstance(diff.get("evidence"), dict) else {}
                    if _field_rule_matches_text(
                        rule,
                        [
                            str(diff.get("fieldKey") or ""),
                            str(diff.get("fieldLabel") or ""),
                            str(diff.get("oldText") or ""),
                            str(diff.get("newText") or ""),
                            str(ev.get("column") or ""),
                        ],
                        field_name_candidates=[
                            str(diff.get("fieldKey") or ""),
                            str(diff.get("fieldLabel") or ""),
                            str(ev.get("column") or ""),
                        ],
                    ):
                        matched_rule = rule
                        break
                elif rule.rule_type == "region" and _region_rule_matches_diff(rule, diff):
                    matched_rule = rule
                    break
            if matched_rule is not None:
                diff.update(_exemption_meta(matched_rule))
                exempted_count += 1
            elif already_exempt:
                exempted_count += 1
        updated_diffs.append(diff)

    return updated_checks, updated_diffs, exempted_count


def is_blocking_check(check: dict[str, Any]) -> bool:
    if bool(check.get("exempted")):
        return False
    return str(check.get("status") or "") not in _NON_BLOCKING_CHECK_STATUSES


def _diff_overlaps_check(diff: dict[str, Any], check: dict[str, Any]) -> bool:
    c_pages = {
        int(p)
        for p in (check.get("oldPage"), check.get("newPage"), check.get("page"))
        if isinstance(p, (int, float)) and int(p) > 0
    }
    d_pages = {
        int(p)
        for p in (diff.get("oldPage"), diff.get("newPage"))
        if isinstance(p, (int, float)) and int(p) > 0
    }
    if c_pages and d_pages and not (c_pages & d_pages):
        return False
    d_norm = re.sub(r"\s+", "", f"{diff.get('oldText') or ''} {diff.get('newText') or ''}")
    if not d_norm:
        return False
    for raw_val in (check.get("oldPdfValue"), check.get("newPdfValue")):
        c_norm = re.sub(r"\s+", "", str(raw_val or ""))
        if len(c_norm) >= 2 and c_norm in d_norm:
            return True
    return False


def summarize_unexempted_diff_counts(
    checks: list[dict[str, Any]] | None,
    compare_diffs: list[dict[str, Any]] | None = None,
) -> dict[str, int]:
    active_checks = [
        c
        for c in (checks or [])
        if isinstance(c, dict) and is_blocking_check(c)
    ]
    exempted_checks = sum(
        1 for c in (checks or []) if isinstance(c, dict) and bool(c.get("exempted"))
    )
    active_diffs = [
        d
        for d in (compare_diffs or [])
        if isinstance(d, dict) and not bool(d.get("exempted"))
    ]
    deduped_diffs = [
        d
        for d in active_diffs
        if not any(_diff_overlaps_check(d, c) for c in active_checks)
    ]
    exempted_diffs = sum(
        1 for d in (compare_diffs or []) if isinstance(d, dict) and bool(d.get("exempted"))
    )

    blocker_count = sum(
        1 for c in active_checks if str(c.get("fieldKey") or "") in _CORE_BLOCKERS
    ) + sum(1 for d in deduped_diffs if str(d.get("risk") or "") == "high")
    major_count = sum(
        1 for c in active_checks if str(c.get("fieldKey") or "") not in _CORE_BLOCKERS
    ) + sum(1 for d in deduped_diffs if str(d.get("risk") or "") == "medium")
    minor_count = sum(1 for d in deduped_diffs if str(d.get("risk") or "low") == "low")
    return {
        "diffCount": len(active_checks) + len(deduped_diffs),
        "blockerCount": blocker_count,
        "majorCount": major_count,
        "minorCount": minor_count,
        "exemptedCount": exempted_checks + exempted_diffs,
    }

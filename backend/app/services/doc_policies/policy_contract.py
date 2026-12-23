"""PolicyContractPolicy: lossless migration of electronic insurance policy rules."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from app.services.doc_policies.base import BaseDocumentPolicy, DocumentIdentity

POLICY_CONTRACT_PATTERNS: list[tuple[str, str, list[str]]] = [
    (
        "ContNo",
        "保单合同号",
        [
            r"保险合同编号[：:][^\S\n]*([A-Za-z0-9]{8,25})",
            r"保单合同[号编码]*[：:][^\S\n]*([A-Za-z0-9]{8,25})",
            r"合同编码[：:][^\S\n]*([A-Za-z0-9]{8,25})",
            r"(?<!投)保单号[：:][^\S\n]*([A-Za-z0-9]{8,25})",
        ],
    ),
    (
        "PrtNo",
        "投保单印刷号",
        [
            r"投保单印刷号[为：:\s]*([A-Za-z0-9]{8,25})",
            r"投保单号[：:][^\S\n]*([A-Za-z0-9]{8,25})",
            r"印刷[单]*号[：:][^\S\n]*([A-Za-z0-9]{8,25})",
        ],
    ),
    (
        "AppntName",
        "投保人姓名",
        [
            r"投保人姓名\s*[：:][^\S\n]*([^\s（(：:\d][^\s（(：:]{0,20}?)(?=性别|证件|\s|$)",
            r"投保人\s*[：:][^\S\n]*([^\s（(：:\d][^\s（(：:]{0,20}?)(?=性别|证件|\s|$)",
        ],
    ),
    (
        "AppntIDNo",
        "投保人证件号码",
        [
            r"投保人[^\n]{0,45}证件(?:类型及)?号码[：:\s]*(?:身份证|护照)?[^\S\n]*([0-9Xx*]{8,22})",
            r"证件(?:类型及)?号码[：:\s]*(?:身份证|护照)?[^\S\n]*([0-9Xx*]{8,22})",
        ],
    ),
    (
        "InsuredName",
        "被保险人姓名",
        [
            r"被保险人姓名\s*[：:][^\S\n]*([^\s(（：:\d][^\s(（：:]{0,20}?)(?=性别|证件|与投保人|\s|$)",
            r"被保险人\s*[：:][^\S\n]*([^\s(（：:\d][^\s(（：:]{0,20}?)(?=性别|证件|与投保人|\s|$)",
            r"被保人\s*[：:][^\S\n]*([^\s(（：:\d][^\s(（：:]{0,20}?)(?=性别|证件|与投保人|\s|$)",
        ],
    ),
    (
        "InsuredIDNo",
        "被保险人证件号码",
        [
            r"被保险人[^\n]{0,45}证件(?:类型及)?号码[：:\s]*(?:身份证|护照)?[^\S\n]*([0-9Xx*]{8,22})",
            r"被保险人证件[：:\s]*(?:身份证|护照)?[^\S\n]*([0-9Xx*]{8,22})",
        ],
    ),
    (
        "InsuredIdTypeValidDate",
        "被保险人证件有效期",
        [
            r"证件有效(?:期限|期|日期)?[：:\s]*(?:至\s*)?([0-9]{4}\s*[-年/.]\s*[0-9]{1,2}\s*[-月/.]\s*[0-9]{1,2}\s*日?)",
            r"证件有效(?:期限|期|日期)?[：:\s]*(?:[✓✔☑√■●◆]\s*)?(长期有效|长期|永久有效|永久)(?=[\s。，、；|｜]|职业|联系|电话|性别|出生|国籍|$)",
        ],
    ),
    (
        "RiskName",
        "主险产品名称",
        [
            r"投保险种[：:\s]+(?!投保人|被保险人|被保人|保险合同编号|保单号|基本|每期|保险期间)([^\s(（\d：:。？！；，,][^\s：:。？！；，,]{2,60})",
            r"主险产品[：:\s]+(?!投保人|被保险人|被保人|保险合同编号|保单号|基本|每期|保险期间)([^\s(（\d：:。？！；，,][^\s：:。？！；，,]{2,60})",
            r"险种名称[：:\s]+(?!基本|每期|保险期间|投保人|被保险人)([^\s(（\d：:。？！；，,][^\s：:。？！；，,]{2,60})",
        ],
    ),
    (
        "Amnt",
        "基本保险金额",
        [
            r"基本保险金额(?:[（(][^）)]*[）)])?[：:][^\S\n]*([A-Za-z¥￥]*[0-9,]+\.[0-9]{2}|[A-Za-z¥￥0-9,.]+)",
        ],
    ),
    (
        "PayIntv",
        "交费方式",
        [
            r"(?:交费|缴费)(?:频率|方式)[：:\s]*(?:[□☐○▢][\u4e00-\u9fa5]+\s*)*(?:[✓✔☑√■●◆R]\s*)?(一次交清|一次性交清|一次性缴清|一次缴清|一次性交纳|一次性缴纳|一次交纳|趸交|趸缴|半年交|半年缴|按半年交纳?|年交|年缴|按年交纳?|按年缴纳|季交|季缴|按季交纳?|月交|月缴|按月交纳?|不定期交纳?)(?=[\s□☐○▢。，、；|｜]|$)",
        ],
    ),
    (
        "PayYears",
        "交费期间",
        [
            r"交费(?:期间|年期)[：:][^\S\n]*(一次交清|趸交|[0-9]{1,2}\s*年|至[0-9]{1,3}\s*周?岁)",
            r"交费(?:期间|年期)[^\S\n]+(一次交清|趸交|[0-9]{1,2}\s*年|至[0-9]{1,3}\s*周?岁)",
        ],
    ),
    (
        "Years",
        "保险期间",
        [
            r"(?:保险期间|保障期间)[：:]\s*(被保险人终身|保至终身|至被保险人终身|至终身|保终身|终身|终生|[0-9]{4}[-年/.][0-9]{1,2}[-月/.][0-9]{1,2}日?[零时起\s]*[至\-—~到][0-9]{4}[-年/.][0-9]{1,2}[-月/.][0-9]{1,2}日?(?:二十四时止|24时止|零时止)?|至被保险人年满\s*[0-9一二两三四五六七八九十]{1,3}\s*周?岁[^\s。，；]*|保?至(?:被保险人)?\s*[0-9一二两三四五六七八九十]{1,3}\s*周?岁[^\s。，；]*|[0-9]{1,3}\s*年期?|[一二两三四五六七八九十]{1,3}年期?|[0-9]{1,4}\s*[天日])(?=[\s。，、；|｜]|$)",
        ],
    ),
    (
        "ShiftPremAndPrem",
        "首期保险费合计",
        [
            r"首期保险费合计(?:[（(][^）)]*[）)])?[：:][^\S\n]*([^\n]{1,60})",
            r"首期总保费[：:][^\S\n]*([¥￥0-9,.]+(?:[^\S\n]*元)?)",
        ],
    ),
    (
        "CValiDate",
        "合同生效日期",
        [
            r"合同生效日[期]?[：:][^\S\n]*([0-9]{4}[-年/][0-9]{1,2}[-月/][0-9]{1,2}日?[零时]*)",
            r"生效日[期]?[：:][^\S\n]*([0-9]{4}[-年/][0-9]{1,2}[-月/][0-9]{1,2}日?[零时]*)",
        ],
    ),
    (
        "AppntBankAccNo",
        "银行账号",
        [
            r"(?:银行账号|银行卡号|扣款账号|转账账号|交费账号|缴费账号|账户账号)[：:\s]*([0-9*]{8,30})",
            r"账号[：:\s]*([0-9*]{8,30})",
        ],
    ),
    (
        "BnfNames",
        "身故受益人",
        [
            r"身故(?:保险金)?受益人[：:]\s*(法定(?:受益人|继承人)?|同被保险人|[\u4e00-\u9fa5·•]{2,8}(?:[、,，]\s*[\u4e00-\u9fa5·•]{2,8})*)",
        ],
    ),
]

_PATTERNS_BY_KEY: dict[str, list[str]] = {k: pats for k, _, pats in POLICY_CONTRACT_PATTERNS}
_POLICY_NO_FALLBACK_RE = re.compile(r"(20\d{10,20}|[A-Z]{2,4}\d{8,18})")

_PAY_FREQ_SOURCE = (
    r"(?:一次交清|一次性交清|一次性缴清|一次缴清|一次性交纳|一次性缴纳|一次交纳|趸交|趸缴"
    r"|半年交|半年缴|按半年交纳?|每半年交纳?|不定期交纳?"
    r"|年交|年缴|按年交纳?|按年缴纳|每年交纳?"
    r"|季交|季缴|按季交纳?|每季交纳?"
    r"|月交|月缴|按月交纳?|每月交纳?)"
)
_PAYMENT_CHANNEL_RE = re.compile(
    r"银行自动转账|银行代扣|柜面代收|委托银行|转账支付|微信支付|支付宝|银行划账"
)
_PAY_CHECKED_RE = re.compile(rf"[✓✔☑√■●◆]\s*({_PAY_FREQ_SOURCE})")
_PAY_UNCHECKED_RE = re.compile(rf"[□☐○▢]\s*(?:{_PAY_FREQ_SOURCE}|其他[_—\s]*)")
_PAY_TOKEN_RE = re.compile(
    rf"(?:^|[\s|｜:：✓✔☑√■●◆R年身清交缴岁日天期]|\d\.\d{{2}})({_PAY_FREQ_SOURCE})"
    r"(?=[\s|｜□☐○▢。，、；（）()R¥￥]|RMB|CNY|$)"
)
_PAY_FREQ_PRESENT_RE = re.compile(_PAY_FREQ_SOURCE)

_RISK_NAME_PREFIX_RE = re.compile(
    r"^.*?((?:终身寿险|养老年金保险|年金保险|重大疾病保险|两全保险|意外伤害保险|医疗保险|定期寿险|护理保险|失能收入损失保险|重大疾)(?:[（(][^）)]*[）)])*)"
)
_ORDERED_PERIOD_RE = re.compile(
    "|".join(
        [
            r"(?P<singlePay>一次交清|一次性交清|一次缴清|趸交|趸缴)",
            r"(?P<dateRange>[0-9]{4}[-年/.][0-9]{1,2}[-月/.][0-9]{1,2}日?[零时起\s]*[至\-—~到][0-9]{4}[-年/.][0-9]{1,2}[-月/.][0-9]{1,2}日?(?:二十四时止|24时止|零时止)?)",
            r"(?P<toAge>至被保险人年满\s*[0-9一二两三四五六七八九十]{1,3}\s*周?岁(?:后的首个(?:保单|保险单?)周年日(?:零时)?)?|保?至(?:被保险人)?\s*[0-9一二两三四五六七八九十]{1,3}\s*周?岁)",
            r"(?P<lifelong>(?:被保险人终身|保至终身|至被保险人终身|至终身|保终身|终身|终生)(?!寿险|保险|护理|重疾|年金|险))",
            r"(?P<years>(?<![0-9.])(?:[0-9]{1,3}|[一二两三四五六七八九十]{1,3})\s*年(?:期)?(?!(?:\s*[0-9]{1,2}\s*月|交|缴)))",
            r"(?P<days>(?<![0-9.])(?:[0-9]{1,4})\s*(?:天|日)(?!内|起))",
        ]
    )
)
_YEARS_INLINE_RE = re.compile(
    r"(?:保险期间|保障期间)[：:]\s*"
    r"(被保险人终身|保至终身|至被保险人终身|至终身|保终身|终身|终生"
    r"|[0-9]{4}[-年/.][0-9]{1,2}[-月/.][0-9]{1,2}日?[零时起\s]*[至\-—~到][0-9]{4}[-年/.][0-9]{1,2}[-月/.][0-9]{1,2}日?(?:二十四时止|24时止|零时止)?"
    r"|至被保险人年满\s*[0-9一二两三四五六七八九十]{1,3}\s*周?岁(?:后的首个(?:保单|保险单?)周年日(?:零时)?)?"
    r"|保?至(?:被保险人)?\s*[0-9一二两三四五六七八九十]{1,3}\s*周?岁"
    r"|[0-9]{1,3}\s*年(?:期)?|[一二两三四五六七八九十]{1,3}年(?:期)?|[0-9]{1,4}\s*[天日])"
    r"(?=[\s。，、；|｜]|$)"
)

_BNF_CLAUSE_NOISE_RE = re.compile(
    r"故意|杀害|丧失|可以指定|如未指定|若未指定|未指定.*法定|视为法定|则为法定|默认.*法定|作为被保险人的遗产|变更受益人|受益人的指定|填写说明"
)
_BNF_HEADER_OR_NOISE_WORDS = frozenset(
    {
        "姓名", "受益人", "受益人姓名", "身故受益人", "身故保险金受益人",
        "生存受益人", "满期受益人", "性别", "国籍", "出生日期", "证件类型",
        "证件号码", "证件有效期", "证件有效期限", "受益顺序", "受益顺位",
        "顺位", "顺序", "受益比例", "受益份额", "份额", "比例",
        "与被保险人关系", "与投保人关系", "关系", "类型", "受益类型",
        "身故", "生存", "指定", "指定表", "指定如下", "信息", "情况",
        "资料", "明细", "列表", "表", "变更", "如下", "见下表", "详见下表",
        "见附表", "同下", "无", "空白", "本栏以下空白", "以下空白",
        "男", "女", "身份证", "居民身份证", "护照", "户口簿", "出生医学证明",
        "军官证", "长期", "中国", "汉族", "配偶", "夫妻", "妻子", "丈夫",
        "父亲", "母亲", "父母", "父子", "母子", "父女", "母女", "祖孙",
        "其他亲属", "儿子", "女儿", "子女", "本人", "兄弟", "姐妹",
        "祖父", "祖母", "外祖父", "外祖母", "孙子", "孙女",
        "法定", "法定受益人", "法定继承人", "第一顺序", "第二顺序", "第三顺序",
    }
)


_NORM_WS_RE = re.compile(r"[\s\u00A0]+")


def _norm(value: str) -> str:
    return _NORM_WS_RE.sub("", value or "").strip()


_CN_UPPER_DIGIT = {
    "零": 0, "壹": 1, "贰": 2, "叁": 3, "肆": 4,
    "伍": 5, "陆": 6, "柒": 7, "捌": 8, "玖": 9,
}
_CN_UPPER_UNIT = {"拾": 10, "佰": 100, "仟": 1000}


def parse_chinese_uppercase_amount(raw: str) -> float | None:
    """Parse 人民币大写金额. Returns None when the text has no uppercase numeral."""
    text = re.sub(r"[\s人民币￥¥,，]", "", raw or "")
    text = re.sub(r"[（(].*", "", text)
    text = text.replace("整", "").replace("正", "")
    if not text or not re.search(r"[零壹贰叁肆伍陆柒捌玖]", text):
        return None
    yuan_parts = re.split(r"[圆元]", text, maxsplit=1)
    integer_src = yuan_parts[0]
    fraction_src = yuan_parts[1] if len(yuan_parts) > 1 else ""

    def _section(section: str) -> int:
        total = 0
        current = 0
        for ch in section:
            if ch in _CN_UPPER_DIGIT:
                current = _CN_UPPER_DIGIT[ch]
            elif ch in _CN_UPPER_UNIT:
                if current == 0:
                    current = 1
                total += current * _CN_UPPER_UNIT[ch]
                current = 0
        return total + current

    integer = 0
    if "亿" in integer_src:
        hi, integer_src = integer_src.split("亿", 1)
        integer += _section(hi) * 100_000_000
    if "万" in integer_src:
        hi, lo = integer_src.split("万", 1)
        integer += _section(hi) * 10_000 + _section(lo)
    else:
        integer += _section(integer_src)

    fraction = 0.0
    jiao = re.search(r"([零壹贰叁肆伍陆柒捌玖])角", fraction_src)
    fen = re.search(r"([零壹贰叁肆伍陆柒捌玖])分", fraction_src)
    if jiao:
        fraction += _CN_UPPER_DIGIT[jiao.group(1)] * 0.1
    if fen:
        fraction += _CN_UPPER_DIGIT[fen.group(1)] * 0.01
    return round(integer + fraction, 2)


def _parse_chinese_small_int(raw: str) -> int | None:
    s = (raw or "").strip()
    if s.isdigit():
        return int(s)
    digits = {
        "零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
        "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
    }
    units = {"十": 10, "百": 100, "千": 1000}
    if not s or any(ch not in digits and ch not in units for ch in s):
        return None
    total = 0
    current = 0
    seen_unit = False
    for ch in s:
        if ch in digits:
            current = digits[ch]
        else:
            if current == 0:
                current = 1
            total += current * units[ch]
            current = 0
            seen_unit = True
    if not seen_unit and len(s) == 1:
        return digits.get(s)
    return total + current


def _normalize_iso_date_token(raw: str) -> str | None:
    compact = re.sub(r"\s+", "", raw or "")
    compact = re.sub(r"^(?:自|有效期?至|截止至?|至)", "", compact)
    compact = re.sub(r"(?:零时起?|二十四时止?|24时止?|起|止)$", "", compact)
    m = re.match(r"^([0-9]{4})[-年/.]([0-9]{1,2})[-月/.]([0-9]{1,2})日?$", compact)
    if m:
        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1900 <= year <= 9999 and 1 <= month <= 12 and 1 <= day <= 31:
            return f"{m.group(1)}-{month:02d}-{day:02d}"
    m8 = re.match(r"^([0-9]{4})(0[1-9]|1[0-2])(0[1-9]|[12][0-9]|3[01])$", compact)
    if m8:
        year = int(m8.group(1))
        if 1900 <= year <= 9999:
            return f"{m8.group(1)}-{m8.group(2)}-{m8.group(3)}"
    return None


_SPACED_ID_RE = re.compile(r"(?<![0-9A-Za-z*])(?:[0-9Xx*][ \t]+){5,}[0-9Xx*](?![0-9A-Za-z*])")
_SPACED_CJK_RE = re.compile(r"(?<![\u4e00-\u9fa5])[\u4e00-\u9fa5](?:[ \t]+[\u4e00-\u9fa5](?![\u4e00-\u9fa5]))+")
_CJK_COLON_SPACE_RE = re.compile(r"([\u4e00-\u9fa5])\s+([：:])")
_HSPACE_RE = re.compile(r"[ \t]+")
_ANY_SPACE_RE = re.compile(r"\s+")
_COMPILED_PATTERN_CACHE: dict[str, re.Pattern[str]] = {}


def _compile_pat(rx: str) -> re.Pattern[str]:
    pat = _COMPILED_PATTERN_CACHE.get(rx)
    if pat is None:
        pat = re.compile(rx)
        _COMPILED_PATTERN_CACHE[rx] = pat
    return pat


def _normalize_spaced_cjk_line(line: str) -> str:
    if not line:
        return ""
    if " " not in line and "\t" not in line:
        return line.strip()
    s = _SPACED_ID_RE.sub(lambda m: _ANY_SPACE_RE.sub("", m.group(0)), line)
    s = _SPACED_CJK_RE.sub(lambda m: _ANY_SPACE_RE.sub("", m.group(0)), s)
    s = _CJK_COLON_SPACE_RE.sub(r"\1\2", s)
    return _HSPACE_RE.sub(" ", s).strip()


def _get_page_norm_lines(
    page_no: int,
    text: str,
    cache: dict[int, tuple[list[str], str]] | None,
) -> tuple[list[str], str]:
    if cache is not None:
        hit = cache.get(page_no)
        if hit is not None:
            return hit
    norm_lines = [_normalize_spaced_cjk_line(l) for l in text.splitlines()]
    norm_text = "\n".join(norm_lines)
    pair = (norm_lines, norm_text)
    if cache is not None:
        cache[page_no] = pair
    return pair


def canonicalize_policy_field_value(field_key: str, val: str) -> str:
    norm = re.sub(r"[。，、；.,;]+$", "", _norm(val))
    if not norm:
        return ""
    if field_key == "RiskName":
        cleaned = re.sub(r"^[《〈]+|[》〉]+$", "", norm)
        return cleaned.replace("(", "（").replace(")", "）").replace(",", "，")
    if field_key == "AppntBankAccNo":
        return re.sub(r"[-—–|｜·•]+", "", norm)
    if field_key in ("Amnt", "ShiftPremAndPrem"):
        upper = parse_chinese_uppercase_amount(norm)
        arabic: float | None = None
        decimal = re.search(r"([0-9,]+\.\d{2})", norm)
        wan = re.search(r"([0-9]+(?:\.[0-9]+)?)万", norm)
        if decimal:
            arabic = float(decimal.group(1).replace(",", ""))
        elif wan and upper is None:
            arabic = float(wan.group(1)) * 10000.0
        if upper is not None and arabic is not None and abs(upper - arabic) > 0.001:
            return f"UPPER_LOWER_MISMATCH:{upper:.2f}!={arabic:.2f}"
        if arabic is not None:
            return f"{arabic:.2f}"
        if upper is not None:
            return f"{upper:.2f}"
        if wan:
            return f"{float(wan.group(1)) * 10000.0:.2f}"
    if field_key == "PayIntv":
        if norm in (
            "一次交清", "趸交", "趸缴", "一次缴清", "一次性交清",
            "一次性缴清", "一次性交纳", "一次性缴纳", "一次交纳", "0",
        ):
            return "一次交清"
        if norm in ("年交", "年缴", "按年交", "按年交纳", "按年缴纳", "每年交", "每年交纳", "12"):
            return "年交"
        if norm in ("半年交", "半年缴", "按半年交", "按半年交纳", "每半年交", "6"):
            return "半年交"
        if norm in ("季交", "季缴", "按季交", "按季交纳", "每季交", "3"):
            return "季交"
        if norm in ("月交", "月缴", "按月交", "按月交纳", "每月交", "1"):
            return "月交"
        if norm in ("不定期交", "不定期交纳", "不定期", "-1"):
            return "不定期交"
    if field_key == "Years":
        if norm in ("终身", "终生", "被保险人终身", "保至终身", "至终身", "至被保险人终身", "保终身"):
            return "终身"
        range_m = re.match(
            r"^自?([0-9]{4}[-年/.][0-9]{1,2}[-月/.][0-9]{1,2}日?)[零时起]*[至\-—~到]"
            r"([0-9]{4}[-年/.][0-9]{1,2}[-月/.][0-9]{1,2}日?)[二十四24零时止]*$",
            norm,
        )
        if range_m:
            start_iso = _normalize_iso_date_token(range_m.group(1))
            end_iso = _normalize_iso_date_token(range_m.group(2))
            if start_iso and end_iso:
                return f"{start_iso}至{end_iso}"
        age_m = re.match(
            r"^(?:保?至)?(?:被保险人)?(?:年满)?([0-9]{1,3}|[一二两三四五六七八九十]{1,3})周?岁"
            r"(?:后的首个(?:保单|保险单?)周年日(?:零时)?)?$",
            norm,
        )
        if age_m:
            age_num = _parse_chinese_small_int(age_m.group(1))
            if age_num is not None:
                return f"至{age_num}周岁"
        yr_m = re.match(r"^(?:保|满)?([0-9]{1,3}|[一二两三四五六七八九十]{1,3})年(?:期)?$", norm)
        if yr_m:
            yr_num = _parse_chinese_small_int(yr_m.group(1))
            if yr_num is not None:
                return f"{yr_num}年"
        day_m = re.match(r"^([0-9]{1,4})[天日]$", norm)
        if day_m:
            return f"{int(day_m.group(1))}天"
    if field_key == "PayYears":
        if norm in ("一次交清", "趸交", "趸缴", "一次缴清", "一次性交清", "一次性交纳"):
            return "一次交清"
        yr_m = re.match(r"^([0-9]{1,2}|[一二两三四五六七八九十]{1,3})年(?:交|缴|期)?$", norm)
        if yr_m:
            yr_num = _parse_chinese_small_int(yr_m.group(1))
            if yr_num is not None:
                return f"{yr_num}年"
        age_m = re.match(
            r"^(?:交?至)?(?:被保险人)?(?:年满)?([0-9]{1,3}|[一二两三四五六七八九十]{1,3})周?岁$",
            norm,
        )
        if age_m:
            age_num = _parse_chinese_small_int(age_m.group(1))
            if age_num is not None:
                return f"至{age_num}周岁"
    if field_key == "InsuredIdTypeValidDate":
        if norm in ("长期", "长期有效", "永久", "永久有效"):
            return "长期"
        range_m = re.match(
            r"^([0-9]{4}[-年/.][0-9]{1,2}[-月/.][0-9]{1,2}日?|[0-9]{8})[至\-—~到](.+)$",
            norm,
        )
        if range_m:
            right = range_m.group(2)
            if re.fullmatch(r"(?:长期有效|长期|永久有效|永久)", right):
                return "长期"
            end_iso = _normalize_iso_date_token(right)
            if end_iso:
                if end_iso.startswith("3000-") or end_iso.startswith("9999-"):
                    return "长期"
                return end_iso
        iso = _normalize_iso_date_token(norm)
        if iso:
            if iso.startswith("3000-") or iso.startswith("9999-"):
                return "长期"
            return iso
    if field_key == "CValiDate":
        iso = _normalize_iso_date_token(norm)
        if iso:
            return iso
    if field_key == "BnfNames":
        if "顺位" in norm or "%" in norm:
            return norm
        if re.fullmatch(r"(?:按)?法定(?:受益人|继承人|继承|顺序)?(?:[（(][^）)]*[）)])?", norm):
            return "法定"
        if re.fullmatch(r"(?:同被保险人|被保险人本人|被保险人)", norm):
            return "被保险人"
        stripped = re.sub(r"[（(][^）)]*[）)]", "", val or "")
        parts = [p.strip() for p in re.split(r"[、,，;；/\s]+", stripped) if p.strip()]
        if parts:
            return "、".join(sorted(set(parts)))
    return norm


def _is_product_guide_option_list(s: str) -> bool:
    compact = _norm(s)
    if not compact:
        return False
    if re.search(r"^[一二三四五六七八九十]+、", compact):
        return True
    if re.search(r"可供选择|多种选择|任选其一|交费方式分为|保险期间分为|或分期交纳", compact):
        return True
    pay_opts = re.findall(r"(?:一次交清|趸交|[0-9]{1,2}年交|半年交|季交|月交|年交)", compact)
    if len(pay_opts) >= 2 and re.search(r"[、，,/或及]", compact):
        return True
    period_opts = re.findall(r"(?:终身|至[0-9]{1,3}周?岁|[0-9]{1,3}年期?)", compact)
    if len(period_opts) >= 2 and re.search(r"[、，,/或]", compact) and re.search(r"保险期间|保障期间", compact):
        return True
    return False


def _is_plan_table_context(lines: list[str], header_idx: int) -> bool:
    window_text = " ".join(lines[max(0, header_idx - 2) : min(len(lines), header_idx + 3)])
    return bool(
        re.search(
            r"险种名称|基本保险金额|保额|每期保险费|保险期间|保障期间|交费年期|交费期间|主附险",
            window_text,
        )
    )


def _strip_risk_name_prefix(row: str) -> str:
    return _RISK_NAME_PREFIX_RE.sub(" ", row or "", count=1)


def _extract_checked_or_single_pay_freq(raw_line: str) -> str | None:
    if not raw_line or _PAYMENT_CHANNEL_RE.search(raw_line):
        return None
    checked_m = _PAY_CHECKED_RE.search(raw_line)
    if checked_m and checked_m.group(1):
        return checked_m.group(1)
    cleaned = _PAY_UNCHECKED_RE.sub(" ", raw_line)
    hits = [m.group(1) for m in _PAY_TOKEN_RE.finditer(cleaned) if m.group(1)]
    if not hits:
        return None
    distinct_canonical = {canonicalize_policy_field_value("PayIntv", h) for h in hits}
    if len(distinct_canonical) > 1:
        return None
    return hits[-1]


def _extract_pay_intv_from_pages(pages: list[tuple[int, str]]) -> tuple[str, int] | None:
    # Pass 1: Plan-schedule table with 交费频率 / 交费方式 header
    for page_no, text in pages:
        lines = text.splitlines()
        for i, line in enumerate(lines):
            next_line = lines[i + 1] if i + 1 < len(lines) else ""
            header_pair = f"{line} {next_line}"
            has_freq_header = bool(
                re.search(r"(?:交费|缴费)(?:频率|方式)", line)
                or (re.search(r"(?:交费|缴费)\s*$", line) and re.search(r"^(?:频率|方式)", next_line))
            )
            if not has_freq_header:
                continue
            if re.search(r"[。；]", line) or _is_product_guide_option_list(line):
                continue
            if not _is_plan_table_context(lines, i):
                continue
            if _PAYMENT_CHANNEL_RE.search(line) and not re.search(r"(?:交费|缴费)频率", header_pair):
                continue
            for j in range(i, min(i + 11, len(lines))):
                cand = lines[j]
                if j > i and re.search(r"首期保险费|特别约定|本栏以下空白|投保人声明|银行代理|业务人员", cand):
                    break
                if _is_product_guide_option_list(cand):
                    continue
                if j == i and not _PAY_FREQ_PRESENT_RE.search(cand):
                    continue
                picked = _extract_checked_or_single_pay_freq(cand)
                if picked:
                    return picked, page_no

    # Pass 2: Explicit inline 交费方式： / 交费频率：
    for page_no, text in pages:
        lines = text.splitlines()
        for i, line in enumerate(lines):
            if not re.search(r"(?:交费|缴费)(?:频率|方式)[：:\s]", line):
                continue
            if _is_product_guide_option_list(line):
                continue
            if re.search(r"[。；]", line) and re.search(r"可选择|分为|按照|约定", line):
                continue
            after_label = re.sub(r"^.*?(?:交费|缴费)(?:频率|方式)[：:\s]*", "", line)
            after_label = re.split(
                r"(?:交费期间|交费年期|保险期间|保障期间|基本保险金额|每期保险费|首期|银行|开户|账号|年金|红利)",
                after_label,
                maxsplit=1,
            )[0]
            same_line_picked = _extract_checked_or_single_pay_freq(after_label)
            if same_line_picked:
                return same_line_picked, page_no
            if re.search(r"^\s*[0-9]{1,2}\s*年交(?:\s|$|[。，；|｜])", after_label):
                return "年交", page_no
            if not _PAYMENT_CHANNEL_RE.search(line) and i + 1 < len(lines):
                next_line = lines[i + 1]
                if not _is_product_guide_option_list(next_line) and not re.search(r"[。；]", next_line):
                    next_picked = _extract_checked_or_single_pay_freq(next_line)
                    if next_picked:
                        return next_picked, page_no

    # Pass 3: Safe fallback from plan-schedule table with 交费期间/交费年期
    for page_no, text in pages:
        lines = text.splitlines()
        for i, line in enumerate(lines):
            if (
                re.search(r"(?:交费|缴费)(?:期间|年期)", line)
                and not re.search(r"[。；]", line)
                and _is_plan_table_context(lines, i)
            ):
                for j in range(i + 1, min(i + 9, len(lines))):
                    cand = lines[j]
                    if re.search(r"首期保险费|特别约定|本栏以下空白", cand):
                        break
                    if _is_product_guide_option_list(cand):
                        continue
                    explicit = _extract_checked_or_single_pay_freq(cand)
                    if explicit:
                        return explicit, page_no
                    cleaned = _strip_risk_name_prefix(cand)
                    year_nums = re.findall(r"(?<![0-9.])([0-9]{1,2})\s*年(?!\s*[0-9]{1,2}\s*月)", cleaned)
                    has_lifelong_or_to_age = bool(
                        re.search(r"(?:被保险人终身|保至终身|至终身|终身|保?至\s*[0-9]{1,3}\s*周?岁)", cleaned)
                    )
                    if len(year_nums) >= 2 or (len(year_nums) == 1 and has_lifelong_or_to_age):
                        return "年交", page_no

    return None


def _extract_ordered_period_tokens(row: str) -> list[tuple[str, str]]:
    cleaned = _strip_risk_name_prefix(row)
    tokens: list[tuple[str, str]] = []
    for m in _ORDERED_PERIOD_RE.finditer(cleaned):
        if m.group("singlePay"):
            tokens.append(("singlePay", re.sub(r"\s+", "", m.group("singlePay"))))
        else:
            val = (
                m.group("dateRange")
                or m.group("toAge")
                or m.group("lifelong")
                or m.group("years")
                or m.group("days")
                or ""
            )
            val = re.sub(r"\s+", "", val)
            if val:
                tokens.append(("period", val))
    return tokens


def _extract_years_from_pages(pages: list[tuple[int, str]]) -> tuple[str, int] | None:
    # Pass 1: Plan-schedule table with 保险期间 / 保障期间 column header
    for page_no, text in pages:
        lines = text.splitlines()
        for i, line in enumerate(lines):
            next_line = lines[i + 1] if i + 1 < len(lines) else ""
            has_years_header = bool(
                re.search(r"(?:保险期间|保障期间)", line)
                or (re.search(r"(?:保险|保障)\s*$", line) and re.search(r"^期间", next_line))
            )
            if not has_years_header:
                continue
            if re.search(r"[。；]", line) or _is_product_guide_option_list(line):
                continue
            if not _is_plan_table_context(lines, i):
                continue
            header_window = f"{line} {next_line}"
            ym = re.search(r"保险期间|保障期间", header_window)
            pm = re.search(r"(?:交费|缴费)(?:年期|期间)", header_window)
            pay_before_years = bool(ym and pm and pm.start() < ym.start())

            for j in range(i + 1, min(i + 11, len(lines))):
                cand = lines[j]
                if re.search(r"首期保险费|特别约定|本栏以下空白|投保人声明|银行代理|业务人员", cand):
                    break
                if re.search(r"[。；]", cand) or _is_product_guide_option_list(cand):
                    continue
                if re.search(r"^(?:份数|档次|（元）|\(元\)|交费|每期|基本保险金额|保险期间|保障期间)", cand.strip()):
                    continue
                tokens = _extract_ordered_period_tokens(cand)
                if not tokens:
                    continue
                if pay_before_years and len(tokens) >= 2 and tokens[1][0] == "period":
                    return tokens[1][1], page_no
                for kind, val in tokens:
                    if kind == "period":
                        return val, page_no

    # Pass 2: Explicit inline 保险期间： / 保障期间：
    clause_fallback: tuple[str, int] | None = None
    for page_no, text in pages:
        is_clause_like = bool(
            re.search(r"条款目录|条款阅读指引|责任免除|我们保什么", text)
            and not re.search(r"保险合同编号|基本保险金额", text)
        )
        for line in text.splitlines():
            if _is_product_guide_option_list(line):
                continue
            m = _YEARS_INLINE_RE.search(line)
            if m and m.group(1):
                val = re.sub(r"[。，、；.,;]+$", "", re.sub(r"\s+", "", m.group(1)))
                if not is_clause_like:
                    return val, page_no
                if clause_fallback is None:
                    clause_fallback = (val, page_no)
    return clause_fallback


def _is_valid_beneficiary_person_name(token: str) -> bool:
    t = re.sub(r"[（(][^）)]*[）)]", "", token or "").strip()
    if not t or len(t) < 2 or len(t) > 20:
        return False
    if t in _BNF_HEADER_OR_NOISE_WORDS:
        return False
    if re.search(r"[0-9%：:。；，、！？|｜□☐✓✔☑√]", t):
        return False
    if re.search(r"^(?:第[一二三四五六七八九十]+|与被保险人|受益|证件|保险|合同|本栏|以下|填写|签名|签字|日期)", t):
        return False
    return bool(re.fullmatch(r"[\u4e00-\u9fa5·•]{2,8}", t) or re.fullmatch(r"[A-Za-z][A-Za-z\s.]{1,19}", t))


def _extract_names_from_beneficiary_table_row(row: str) -> list[str]:
    if not row or _BNF_CLAUSE_NOISE_RE.search(row):
        return []
    if re.search(r"^\s*(?:男\s*女|身份证\s*护照|年\s*月\s*日)", row):
        return []
    header_hits = len(
        re.findall(r"姓名|性别|证件类型|证件号码|受益顺序|受益比例|受益份额|与被保险人关系", row)
    )
    if header_hits >= 2:
        return []
    kv_names = [
        m.group(1)
        for m in re.finditer(r"(?:受益人姓名|姓名)[：:]\s*([^\s，,。；|｜/]+)", row)
        if _is_valid_beneficiary_person_name(m.group(1))
    ]
    if kv_names:
        return kv_names
    has_row_signal = bool(
        re.search(
            r"(?:^|\s|｜|\|)(?:男|女)(?:\s|$|｜|\|)|身份证|护照|户口簿|出生医学证明|军官证"
            r"|[0-9]{6,}[0-9Xx*]{2,}|[0-9]{1,3}%|第[1-9一二三]顺[序位]"
            r"|配偶|父亲|母亲|父母|父子|母子|父女|母女|祖孙|儿子|女儿|子女|丈夫|妻子|夫妻|本人",
            row,
        )
    )
    if not has_row_signal:
        return []
    tokens = [tok.strip() for tok in re.sub(r"[|｜]", " ", row).split() if tok.strip()]
    for tok in tokens:
        if _is_valid_beneficiary_person_name(tok):
            return [tok]
    return []


def _extract_bnf_names_from_pages(pages: list[tuple[int, str]]) -> tuple[str, int] | None:
    statutory_fallback: tuple[str, int] | None = None
    for page_no, text in pages:
        is_clause_only = bool(
            re.search(r"条款目录|条款阅读指引|责任免除|保险责任", text)
            and not re.search(r"保险合同编号|投保单号|基本保险金额|被保险人姓名|被保险人[：:]", text)
        )
        if is_clause_only:
            continue
        lines = text.splitlines()
        for i, line in enumerate(lines):
            is_explicit_statutory_inline = bool(re.search(r"身故(?:保险金)?受益人[：:]\s*(?:按)?法定", line))
            if not is_explicit_statutory_inline and _BNF_CLAUSE_NOISE_RE.search(line):
                continue
            is_death_bnf_line = bool(re.search(r"身故(?:保险金)?受益人", line))
            next_line = lines[i + 1] if i + 1 < len(lines) else ""
            is_generic_bnf_header = bool(
                not is_death_bnf_line
                and not re.search(r"生存(?:保险金)?受益人|满期(?:保险金)?受益人", line)
                and "受益人" in line
                and (
                    re.search(r"受益顺序|受益比例|受益份额", line)
                    or re.search(r"受益顺序|受益比例|受益份额", next_line)
                )
            )
            if not is_death_bnf_line and not is_generic_bnf_header:
                continue

            if is_death_bnf_line:
                inline_m = re.search(r"身故(?:保险金)?受益人([：:]|\s+)(.+)$", line)
                if inline_m:
                    delim, raw_rest = inline_m.group(1), inline_m.group(2)
                    cb_stat = re.search(r"[✓✔☑√■●◆]\s*((?:按)?法定(?:受益人|继承人)?)", raw_rest)
                    if cb_stat:
                        return cb_stat.group(1), page_no
                    designated_checked = bool(re.search(r"[✓✔☑√■●◆]\s*指定", raw_rest))
                    if not designated_checked:
                        cleaned_rest = re.sub(r"[□☐○▢]\s*[\u4e00-\u9fa5A-Za-z（）()]+", " ", raw_rest)
                        cleaned_rest = re.split(
                            r"(?:生存(?:保险金)?受益人|满期(?:保险金)?受益人|年金受益人|受益顺序|受益比例|受益份额"
                            r"|与被保险人关系|与投保人关系|性别|证件类型|证件号码|出生日期|国籍|职业|联系电话"
                            r"|特别约定|首期保险费|本栏以下空白|注[：:])",
                            cleaned_rest,
                            maxsplit=1,
                        )[0].strip()
                        cleaned_rest = re.sub(r"[。，、；.,;]+$", "", cleaned_rest)
                        if re.fullmatch(r"(?:按)?法定(?:受益人|继承人|继承|顺序)?(?:[（(][^）)]*[）)])?", cleaned_rest):
                            return cleaned_rest, page_no
                        if re.fullmatch(r"(?:同被保险人|被保险人本人|被保险人)", cleaned_rest):
                            return cleaned_rest, page_no
                        cand_tokens = [
                            s.strip()
                            for s in re.split(r"[、,，;；/\s]+", re.sub(r"[（(][^）)]*[）)]", "", cleaned_rest))
                            if s.strip()
                        ]
                        valid_names = [t for t in cand_tokens if _is_valid_beneficiary_person_name(t)]
                        if valid_names and (
                            "：" in delim or ":" in delim or len(valid_names) == len(cand_tokens)
                        ):
                            deduped = list(dict.fromkeys(valid_names))
                            return "、".join(deduped), page_no

            collected_names: list[str] = []
            saw_statutory_text: str | None = None
            for j in range(i + 1, min(i + 19, len(lines))):
                sub = lines[j]
                if re.search(
                    r"^(?:生存(?:保险金)?受益人|满期(?:保险金)?受益人|险种名称|保险计划|基本保险金额"
                    r"|投保人(?:信息|资料|声明)?|被保险人(?:信息|资料)|特别约定|首期保险费"
                    r"|银行代理|业务人员|销售人员|声明与授权|投保人签[名字]|客户须知|温馨提示|批注栏)",
                    sub.strip(),
                ):
                    break
                if re.search(r"^(?:注|说明|提示|温馨提示|备注)[：:]", sub.strip()) or _BNF_CLAUSE_NOISE_RE.search(sub):
                    continue
                if "本栏以下空白" in sub:
                    if collected_names or saw_statutory_text:
                        break
                    continue
                row_names = _extract_names_from_beneficiary_table_row(sub)
                if row_names:
                    for name in row_names:
                        if name not in collected_names:
                            collected_names.append(name)
                elif j == i + 1 and is_death_bnf_line:
                    direct_tokens = [
                        s.strip()
                        for s in re.split(r"[、,，;；/\s]+", re.sub(r"[（(][^）)]*[）)]", "", sub))
                        if s.strip()
                    ]
                    if direct_tokens and all(_is_valid_beneficiary_person_name(t) for t in direct_tokens):
                        for name in direct_tokens:
                            if name not in collected_names:
                                collected_names.append(name)
                without_unchecked = re.sub(r"[□☐○▢]\s*法定(?:受益人|继承人)?", " ", sub)
                stat_m = re.search(
                    r"(?:^|[\s|｜✓✔☑√■●◆：:])((?:按)?法定(?:受益人|继承人)?)(?=[\s|｜（(。，；]|$)",
                    without_unchecked,
                )
                if stat_m and saw_statutory_text is None:
                    saw_statutory_text = stat_m.group(1)

            if collected_names:
                return "、".join(collected_names), page_no
            if saw_statutory_text and statutory_fallback is None:
                statutory_fallback = (saw_statutory_text, page_no)

    return statutory_fallback


def _extract_valid_date_from_segment(raw_seg: str) -> str | None:
    seg = (raw_seg or "").strip()
    if not seg:
        return None
    range_m = re.search(
        r"([0-9]{4}\s*[-年/.]\s*[0-9]{1,2}\s*[-月/.]\s*[0-9]{1,2}\s*日?|[0-9]{8})\s*(?:至|-|—|~|到)\s*"
        r"([0-9]{4}\s*[-年/.]\s*[0-9]{1,2}\s*[-月/.]\s*[0-9]{1,2}\s*日?|[0-9]{8}|长期有效|长期|永久有效|永久)",
        seg,
    )
    if range_m:
        right = re.sub(r"\s+", "", range_m.group(2))
        if re.fullmatch(r"(?:长期有效|长期|永久有效|永久)", right):
            return "长期"
        return right
    date_m = re.search(r"(?:至\s*)?([0-9]{4}\s*[-年/.]\s*[0-9]{1,2}\s*[-月/.]\s*[0-9]{1,2}\s*日?)", seg)
    if date_m and date_m.group(1):
        return re.sub(r"\s+", "", date_m.group(1))
    compact8_m = re.search(
        r"(?<![0-9])([1239][0-9]{3}(?:0[1-9]|1[0-2])(?:0[1-9]|[12][0-9]|3[01]))(?![0-9])",
        seg,
    )
    if compact8_m and compact8_m.group(1):
        return compact8_m.group(1)
    checked_long = re.search(r"[✓✔☑√■●◆]\s*(长期有效|长期|永久有效|永久)", seg)
    if checked_long and checked_long.group(1):
        return checked_long.group(1)
    stripped = re.sub(r"[□☐○▢]\s*(?:长期有效|长期|永久有效|永久|短期)", " ", seg)
    bare_long = re.search(
        r"(?:^|[\s：:])(长期有效|长期|永久有效|永久)(?=[\s。，、；|｜]|职业|联系|电话|地址|性别|出生|国籍|婚姻|与投保人|邮箱|邮编|证件|$)",
        stripped,
    )
    if bare_long and bare_long.group(1):
        return bare_long.group(1)
    return None


def _is_prose_notice_for_person_section(line: str) -> bool:
    if re.search(r"★.*指定受益人", line):
        return False
    if re.search(
        r"(?:^|\s)[0-9]{1,2}[.、．]\s*(?:若|请|本|投保|被保|如|我公司|一切|根据)"
        r"|若您未填写|我公司将依据|《中华人民共和国保险法》|如实告知|提示书|责任免除|履行给付保险金|视为自动撤销|合同无效",
        line,
    ):
        return True
    return bool(
        re.search(r"[。；]", line)
        and len(line) > 28
        and not re.search(r"证件有效|有效期限|有效期至|姓名[：:]", line)
    )


def _extract_insured_id_valid_date_from_pages(
    pages: list[tuple[int, str]],
) -> tuple[str, int] | None:
    all_text = "\n".join(text for _, text in pages)
    appnt_name_m = re.search(
        r"投保人姓名\s*[：:\s]*([^\s（(：:\d][^\s（(：:]{0,20}?)(?=性别|证件|\s|$)", all_text
    ) or re.search(
        r"投保人\s*[：:\s]+([^\s（(：:\d][^\s（(：:]{0,20}?)(?=性别|证件|\s|$)", all_text
    )
    insured_name_m = (
        re.search(
            r"被保险人姓名\s*[：:\s]*([^\s(（：:\d][^\s(（：:]{0,20}?)(?=性别|证件|与投保人|\s|$)",
            all_text,
        )
        or re.search(
            r"被保险人\s*[：:\s]+([^\s(（：:\d][^\s(（：:]{0,20}?)(?=性别|证件|与投保人|\s|$)",
            all_text,
        )
        or re.search(
            r"被保人\s*[：:\s]+([^\s(（：:\d][^\s(（：:]{0,20}?)(?=性别|证件|与投保人|\s|$)",
            all_text,
        )
    )
    appnt_name = appnt_name_m.group(1).strip() if appnt_name_m else ""
    insured_name = insured_name_m.group(1).strip() if insured_name_m else ""

    appnt_id_m = re.search(
        r"投保人[^\n]{0,50}证件(?:类型及)?号码[：:\s]*(?:身份证|护照)?\s*([0-9Xx*]{8,22})",
        all_text,
    )
    insured_id_m = re.search(
        r"被保险人[^\n]{0,50}证件(?:类型及)?号码[：:\s]*(?:身份证|护照)?\s*([0-9Xx*]{8,22})"
        r"|被保险人证件[：:\s]*(?:身份证|护照)?\s*([0-9Xx*]{8,22})",
        all_text,
    )
    appnt_id_no = appnt_id_m.group(1) if appnt_id_m else ""
    insured_id_no = (
        (insured_id_m.group(1) or insured_id_m.group(2) or "") if insured_id_m else ""
    )

    same_person_hint = bool(
        re.search(
            r"被保险人[：:\s]*(?:同投保人|本人)|与投保人关系[：:\s]*本人"
            r"|被保(?:险)?人是投保人的[：:\s]*[✓✔☑√■●◆]\s*本人"
            r"|(?<!若)(?<!如)(?<!当)投保人与被保险人为同一人|投/被保险人",
            all_text,
        )
    )
    if same_person_hint and re.search(r"如果投保人与被保险人为同一人", all_text) and not re.search(
        r"被保险人[：:\s]*(?:同投保人|本人)|与投保人关系[：:\s]*本人|被保(?:险)?人是投保人的[：:\s]*[✓✔☑√■●◆]\s*本人|投/被保险人",
        all_text,
    ):
        same_person_hint = False

    if appnt_id_no and insured_id_no:
        same_person_hint = appnt_id_no == insured_id_no
    elif appnt_name and insured_name and appnt_name != insured_name:
        same_person_hint = False

    distinct_insured_name_rx = (
        re.compile(rf"姓名[：:\s]*{re.escape(insured_name)}(?=[\s性别出生证件国籍|｜]|$)")
        if insured_name and insured_name != appnt_name
        else None
    )
    distinct_appnt_name_rx = (
        re.compile(rf"姓名[：:\s]*{re.escape(appnt_name)}(?=[\s性别出生证件国籍|｜]|$)")
        if appnt_name and appnt_name != insured_name
        else None
    )

    insured_candidates: list[tuple[str, int]] = []
    unknown_candidates: list[tuple[str, int]] = []
    applicant_candidates: list[tuple[str, int]] = []

    for page_no, text in pages:
        lines = text.splitlines()
        section = "unknown"
        dual_col_order = "none"

        for i, line in enumerate(lines):
            if re.search(r"受益顺序|法定继承人|男女出生日期", line) or re.search(r"姓名[：:]\s*国籍", line):
                if re.search(r"受益顺序|法定继承人", line) and not _is_prose_notice_for_person_section(line):
                    section = "beneficiary"
                    dual_col_order = "none"
                continue

            if _is_prose_notice_for_person_section(line):
                continue

            next1 = lines[i + 1].strip() if i + 1 < len(lines) else ""
            next2 = lines[i + 2].strip() if i + 2 < len(lines) else ""
            next3 = lines[i + 3].strip() if i + 3 < len(lines) else ""
            is_vertical_insured = bool(
                re.search(r"^被(?:姓名|性别|出生|证件|联系|$)", line.strip())
                and next1.startswith("保")
                and next2.startswith("险")
                and (next3.startswith("人") or next2.startswith("险人"))
            )
            is_vertical_appnt = bool(
                re.search(r"^投(?:姓名|性别|出生|证件|职业|联系|$)", line.strip())
                and next1.startswith("保")
                and next2.startswith("人")
            )

            appnt_m = re.search(r"(?:^|[\s|｜])投保人(?:信息|资料|基本|姓名|[：:\s])", line)
            insured_m = re.search(r"(?:^|[\s|｜])被保(?:险)?人(?:信息|资料|基本|姓名|是投保人的|[：:\s])", line)
            appnt_hdr_idx = appnt_m.start() if appnt_m else -1
            insured_hdr_idx = insured_m.start() if insured_m else -1

            is_appnt_line = bool(
                (
                    appnt_hdr_idx >= 0
                    and not re.search(
                        r"与投保人关系|同投保人|被保(?:险)?人是投保人的|投保人声明|投保人签|投保人授权",
                        line,
                    )
                )
                or is_vertical_appnt
                or (distinct_appnt_name_rx and distinct_appnt_name_rx.search(line))
            )
            is_insured_line = bool(
                (insured_hdr_idx >= 0 and not re.search(r"与被保险人关系", line))
                or is_vertical_insured
                or (distinct_insured_name_rx and distinct_insured_name_rx.search(line))
            )

            if is_appnt_line and is_insured_line and appnt_hdr_idx >= 0 and insured_hdr_idx >= 0:
                dual_col_order = "appnt_first" if appnt_hdr_idx < insured_hdr_idx else "insured_first"
                section = "insured" if appnt_hdr_idx < insured_hdr_idx else "applicant"
            elif re.search(
                r"★.*指定受益人|身故(?:保险金)?受益人|生存(?:保险金)?受益人|受益人信息|受益人资料|监护人信息",
                line,
            ):
                section = "beneficiary"
                dual_col_order = "none"
            elif is_insured_line:
                section = "insured"
                dual_col_order = "none"
            elif is_appnt_line:
                section = "applicant"
                dual_col_order = "none"
            elif re.search(
                r"^(?:险种名称|保险计划|基本保险金额|首期保险费|特别约定|银行账号|声明与授权|投保人声明|业务人员|销售人员)",
                line.strip(),
            ):
                section = "unknown"
                dual_col_order = "none"

            has_id_context = (
                section in ("insured", "applicant")
                or "证件" in " ".join(lines[max(0, i - 2) : i + 1])
            )
            label_rx = (
                re.compile(r"(?<!合同)(?<!保单)(?<!保险)(?<!授权)(?<!银行)(?:证件有效(?:期限|期|日期|至)?|有效期限|有效期至)")
                if has_id_context
                else re.compile(r"(?<!合同)(?<!保单)(?<!保险)(?<!授权)(?<!银行)证件有效(?:期限|期|日期|至)?")
            )
            label_hits = [(lm.start(), lm.end()) for lm in label_rx.finditer(line)]
            if not label_hits:
                continue

            resolved_slots: list[tuple[int, int, str | None]] = []
            for k, (hit_start, hit_end) in enumerate(label_hits):
                next_hit_start = label_hits[k + 1][0] if k + 1 < len(label_hits) else len(line)
                raw_slice = line[hit_end:next_hit_start]
                bounded_slice = re.split(
                    r"(?:联系电话|联系地址|通讯地址|居住地址|职业代码|职业|国籍|婚姻|出生日期|性别|投保人|被保险人|被保人|受益人|邮箱|邮编|电子邮箱|E-mail|收入|身高|体重)",
                    re.sub(r"^[：:\s]+", "", raw_slice),
                    maxsplit=1,
                    flags=re.IGNORECASE,
                )[0]
                extracted = _extract_valid_date_from_segment(bounded_slice)
                if (
                    not extracted
                    and len(label_hits) == 1
                    and not re.search(r"[0-9]{4}|长期|永久", bounded_slice)
                ):
                    for j in range(i + 1, min(i + 3, len(lines))):
                        next_l = lines[j]
                        if re.search(
                            r"投保人|被保险人|受益人|险种名称|基本保险金额|特别约定|受益顺序|法定继承人",
                            next_l,
                        ):
                            break
                        next_val = _extract_valid_date_from_segment(next_l)
                        if next_val:
                            extracted = next_val
                            break
                resolved_slots.append((k, hit_start, extracted))

            if len(label_hits) >= 2 and dual_col_order != "none":
                slot0 = resolved_slots[0][2]
                slot1 = resolved_slots[1][2]
                if dual_col_order == "appnt_first":
                    if slot0:
                        applicant_candidates.append((slot0, page_no))
                    if slot1:
                        insured_candidates.append((slot1, page_no))
                else:
                    if slot0:
                        insured_candidates.append((slot0, page_no))
                    if slot1:
                        applicant_candidates.append((slot1, page_no))
                continue

            for _, hit_start, val in resolved_slots:
                if not val:
                    continue
                prefix = line[:hit_start]
                last_insured = max(prefix.rfind("被保险人"), prefix.rfind("被保人"))
                last_appnt_raw = prefix.rfind("投保人")
                last_appnt = (
                    last_appnt_raw
                    if last_appnt_raw >= 0
                    and (last_appnt_raw == 0 or prefix[last_appnt_raw - 1] not in ("与", "同"))
                    else -1
                )
                last_bnf = prefix.rfind("受益人")

                owner = section
                max_inline = max(last_insured, last_appnt, last_bnf)
                if max_inline >= 0:
                    if last_insured == max_inline:
                        owner = "insured"
                    elif last_appnt == max_inline:
                        owner = "applicant"
                    else:
                        owner = "beneficiary"
                elif insured_id_no and insured_id_no in line and insured_id_no != appnt_id_no:
                    owner = "insured"
                elif appnt_id_no and appnt_id_no in line and appnt_id_no != insured_id_no:
                    owner = "applicant"
                elif insured_id_no and insured_id_no in line:
                    owner = "insured"

                if owner == "insured":
                    insured_candidates.append((val, page_no))
                elif owner == "applicant":
                    applicant_candidates.append((val, page_no))
                elif owner == "unknown":
                    unknown_candidates.append((val, page_no))

    if insured_candidates:
        return insured_candidates[0]
    if unknown_candidates:
        return unknown_candidates[0]
    if same_person_hint and applicant_candidates:
        return applicant_candidates[0]
    return None


def extract_policy_field_from_pages(
    pages: list[tuple[int, str]],
    patterns: list[str],
    field_key: str = "",
    *,
    _norm_cache: dict[int, tuple[list[str], str]] | None = None,
) -> tuple[str, int]:
    """Extract an electronic policy core field using schedule-table heuristics and regex fallbacks."""
    if field_key == "PayIntv":
        hit = _extract_pay_intv_from_pages(pages)
        if hit:
            return hit

    if field_key == "Years":
        hit = _extract_years_from_pages(pages)
        if hit:
            return hit

    if field_key == "BnfNames":
        hit = _extract_bnf_names_from_pages(pages)
        return hit if hit else ("", 1)

    if field_key == "InsuredIdTypeValidDate":
        hit = _extract_insured_id_valid_date_from_pages(pages)
        return hit if hit else ("", 1)

    if field_key == "Amnt":
        for page_no, text in pages:
            if "基本保险金额" not in text:
                continue
            lines = text.splitlines()
            for i, line in enumerate(lines):
                if "基本保险金额" in line:
                    for j in range(i, min(i + 6, len(lines))):
                        cand = lines[j]
                        if j == i and not re.search(r"[0-9]", cand):
                            continue
                        amt_m = re.search(
                            r"(?:RMB|CNY|¥|￥)\s*[0-9,]+\.\d{2}|(?:RMB|CNY|¥|￥)\s*[0-9]+(?:\.\d{1,2})?",
                            cand,
                            re.IGNORECASE,
                        )
                        if amt_m:
                            return _ANY_SPACE_RE.sub("", amt_m.group(0)), page_no

    if field_key == "PayYears":
        for page_no, text in pages:
            if "交费" not in text:
                continue
            lines = text.splitlines()
            for i, line in enumerate(lines):
                if re.search(r"交费(?:期间|年期)", line):
                    for j in range(i + 1, min(i + 6, len(lines))):
                        cand = lines[j]
                        py_m = re.search(
                            r"(一次交清|趸交|—————————|[0-9]{1,2}\s*年(?=(?:\s*(?:年|月|季|半年)?交|\s|$))|至\s*[0-9]{1,3}\s*周?岁)",
                            cand,
                        )
                        if py_m:
                            return _ANY_SPACE_RE.sub("", py_m.group(1)), page_no

    if field_key == "RiskName":
        hit = _extract_risk_name_from_pages(pages, _norm_cache=_norm_cache)
        if hit is not None:
            return hit

    if field_key == "AppntBankAccNo":
        hit = _extract_bank_account_from_pages(pages, _norm_cache=_norm_cache)
        if hit:
            return hit

    compiled_pats = [_compile_pat(rx) for rx in patterns]
    for page_no, text in pages:
        norm_lines, norm_text = _get_page_norm_lines(page_no, text, _norm_cache)
        for line in norm_lines:
            if field_key in ("PayIntv", "Years", "PayYears") and _is_product_guide_option_list(
                line
            ):
                continue
            for pat in compiled_pats:
                match = pat.search(line)
                if match and match.group(1):
                    val = re.sub(r"[。，、；.,;]+$", "", match.group(1).strip())
                    if field_key == "RiskName":
                        val = re.sub(r"^[《〈]+|[》〉]+$", "", val).strip()
                    if val and not re.fullmatch(
                        r"[(（]?空白[)）]?|以下空白|本栏以下空白|无|[-—/]+", _norm(val)
                    ):
                        return val, page_no
        for pat in compiled_pats:
            for match in pat.finditer(norm_text):
                if not match.group(1):
                    continue
                line_start = norm_text.rfind("\n", 0, match.start()) + 1
                line_end = norm_text.find("\n", match.start())
                hit_line = norm_text[line_start : None if line_end < 0 else line_end]
                if field_key in ("PayIntv", "Years", "PayYears") and _is_product_guide_option_list(
                    hit_line
                ):
                    continue
                val = re.sub(r"[。，、；.,;]+$", "", match.group(1).strip())
                if field_key == "RiskName":
                    val = re.sub(r"^[《〈]+|[》〉]+$", "", val).strip()
                if val and not re.fullmatch(
                    r"[(（]?空白[)）]?|以下空白|本栏以下空白|无|[-—/]+", _norm(val)
                ):
                    return val, page_no

    return "", 1


_RISK_STOP_RE = re.compile(
    r"签章|有限责任公司|股份有限公司|保单验真|时空保单|合同目录|本栏以下空白|以下空白|"
    r"特别约定|投保人声明|客户须知|温馨提示"
)
_RISK_SOFT_STOP_RE = re.compile(
    r"基本保险金额|每期保险费|首期保险费|保险期间|保障期间|交费期间|交费年期|"
    r"交费方式|交费频率"
)
_LEFT_COL_KV_PREFIX_RE = re.compile(
    r"^(?:保险合同编号|保单合同号|保单号|保险单号|投保单号|投保单印刷号|投保人姓名|"
    r"投保人证件(?:类型|号码)|投保人|被保险人姓名|被保险人证件(?:类型|号码)|被保险人|"
    r"被保人姓名|被保人|合同生效日(?:期)?|生效日(?:期)?|保单生效日(?:期)?|合同成立日(?:期)?|"
    r"合同签发日(?:期)?|签发日(?:期)?|保单打印日(?:期)?|证件类型|证件号码|"
    r"证件有效(?:期限|期)?|基本保险金额|每期保险费|首期保险费(?:合计)?|保险期间|"
    r"保障期间|交费期间|交费年期|交费方式|交费频率)\s*[：:]\s*"
    r"(?:\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日?|[^\s]+)(?:\s+|$)"
)
_COMPLETE_RISK_SUFFIX_RE = re.compile(
    r"(?:保险|寿险|年金|医疗|重疾|护理|意外|两全|分红型|万能型|投资连结型|计划|条款|医疗险|重疾险|意外险|护理险)[）)]?$"
)
_RISK_KEYWORD_RE = re.compile(
    r"(?:终身寿险|定期寿险|养老年金保险|年金保险|重大疾病保险|特定疾病保险|疾病保险|"
    r"两全保险|意外伤害保险|意外保险|医疗保险|护理保险|失能收入损失保险|人寿保险|"
    r"健康保险|综合保险|保障计划|保险计划|医疗险|重疾险|意外险|护理险|寿险|"
    r"保险(?:[（(][^）)]*[）)])?)$"
)
_RISK_LEADING_TAG_RE = re.compile(
    r"^(?:(?:主险|主合同|主险名称|主险产品)\s*[：:]\s*|"
    r"(?:[（(\[【](?:主险|主合同)[）)\]】]\s*)|"
    r"(?:[0-9]{1,2}\s*[、.．]\s*|[（(][0-9]{1,2}[）)]\s*|[•·▪■●◆]\s*))"
)
_RISK_TABLE_TAIL_RE = re.compile(
    r"\s+(?:RMB|CNY|¥|￥|[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|[0-9]+\.[0-9]{2}|"
    r"被保险人终身|终身|一次交清|一次性交清|趸交|趸缴|年交|年缴|半年交|季交|月交|"
    r"至\s*[0-9一二两三四五六七八九十]{1,3}\s*周?岁|[0-9]{1,3}\s*年期?(?:\s|$)).*$"
)
_TOC_PAGE_RE = re.compile(r"(?:^|\n)\s*(?:合\s*同\s*目\s*录|目\s*录)\s*(?:\n|$)")


def _has_unclosed_paren(text: str) -> bool:
    return (text.count("（") + text.count("(")) > (text.count("）") + text.count(")"))


_DEMO_ILLUSTRATION_PAGE_RE = re.compile(
    r"【\s*利益演示\s*】|保单利益演示|投保举例|利益演示表|演示假设"
)
_CONTRACT_HEADER_ANCHOR_RE = re.compile(
    r"个人保险合同|保险合同编号|保单合同号"
)
_EXPLICIT_COVER_RISK_LABEL_RE = re.compile(
    r"(?:^|[\s|｜【\[])(?:投保险种(?:名称)?|主险产品(?:名称)?|主险名称)(?:[（(][^）)]{1,6}[）)])?(?:[：:】\]]|\s*$)"
)


def _is_demo_illustration_page(text: str) -> bool:
    return bool(
        _DEMO_ILLUSTRATION_PAGE_RE.search(text or "")
        and not _CONTRACT_HEADER_ANCHOR_RE.search(text or "")
    )


def _is_toc_page(text: str) -> bool:
    return bool(_TOC_PAGE_RE.search(text or ""))


def _clean_risk_candidate(raw: str) -> str:
    s = _normalize_spaced_cjk_line(raw)
    s = re.sub(r"^[：:\s|｜《〈]+", "", s)
    for _ in range(3):
        next_s = _RISK_LEADING_TAG_RE.sub("", s)
        if next_s == s:
            break
        s = next_s
    s = re.sub(r"^[：:\s|｜《〈]+", "", s)
    s = re.sub(r"[。，、；.,;\s|｜》〉]+$", "", s)
    s = re.sub(r"([\u4e00-\u9fa5])\s+([（(])", r"\1\2", s)
    s = re.sub(r"([）)])\s+([\u4e00-\u9fa5])", r"\1\2", s)
    return s.strip()


def _extract_risk_from_table_row(raw: str) -> str:
    s = _normalize_spaced_cjk_line(raw)
    s = re.sub(r"^(?:\d{4,8}|主险|附加险)\s+", "", s)
    s = _RISK_TABLE_TAIL_RE.sub("", s)
    return _clean_risk_candidate(s)


_PAREN_CONTENT_RE = re.compile(r"[（(][^（）()]{1,40}[）)]")


def _has_disallowed_risk_punct(text: str, *, allow_unclosed_paren_comma: bool = False) -> bool:
    if re.search(r"[：:。？！；]", text):
        return True
    if allow_unclosed_paren_comma:
        return False
    outside_parens = _PAREN_CONTENT_RE.sub("", text)
    return bool(re.search(r"[，,]", outside_parens))


def _is_plausible_risk_value(text: str) -> bool:
    if not text or len(text) < 4 or len(text) > 80:
        return False
    if re.fullmatch(r"[0-9.%¥￥\-—/]+", text):
        return False
    if _has_disallowed_risk_punct(text):
        return False
    if _RISK_STOP_RE.search(text) or _RISK_SOFT_STOP_RE.search(text):
        return False
    if re.match(
        r"^(?:投保人|被保险人|被保人|受益人|保险合同编号|保单号|基本保险金额|每期保险费|"
        r"险种名称|投保险种|为|的|是|有|可|将|应|请|如|若|您|本|该|其|并|及|与|按|由|自|经)",
        text,
    ):
        return False
    if re.search(r"(?:一览表|明细表|列表|信息|清单|说明|代码|编码|名称)$", text):
        return False
    return bool(re.search(r"[\u4e00-\u9fa5]{2,}", text))


def _is_plausible_risk_continuation(text: str, prev: str) -> bool:
    if not text or len(text) > 40:
        return False
    if re.fullmatch(r"[0-9.%¥￥\-—/]+", text):
        return False
    if _has_disallowed_risk_punct(text, allow_unclosed_paren_comma=_has_unclosed_paren(prev)):
        return False
    if _RISK_STOP_RE.search(text) or _RISK_SOFT_STOP_RE.search(text):
        return False
    if re.match(
        r"^(?:投保人|被保险人|被保人|受益人|保险合同编号|保单号|基本保险金额|每期保险费|险种名称|投保险种)",
        text,
    ):
        return False
    if _has_unclosed_paren(prev) and re.match(r"^[\u4e00-\u9fa5A-Za-z0-9.·\-，,、]{0,24}[）)]$", text):
        return True
    if re.match(r"^[）)]|^[（(][^）)]{1,20}[）)]$", text):
        return True
    if re.match(
        r"^(?:险|寿险|保险|年金|医疗|重疾|护理|意外|两全|计划|条款|分红型|万能型|投资连结型)(?:[（(][^）)]*[）)])?$",
        text,
    ):
        return True
    if not _COMPLETE_RISK_SUFFIX_RE.search(prev) and re.search(r"[\u4e00-\u9fa5]", text) and len(text) <= 24:
        return True
    return False


def _join_wrapped_risk_lines(rows: list[str]) -> list[str]:
    merged: list[str] = []
    for raw in rows:
        t = _clean_risk_candidate(raw)
        if not t:
            continue
        if merged:
            prev = merged[-1]
            looks_cont = (
                _has_unclosed_paren(prev)
                or bool(re.match(r"^[）)]|^[（(][^）)]+[）)]$", t))
                or not _COMPLETE_RISK_SUFFIX_RE.search(prev)
                or bool(re.match(r"^(?:险|寿险|保险)(?:[（(][^）)]*[）)])?$", t))
            )
            if (
                looks_cont
                and (_is_plausible_risk_value(t) or _is_plausible_risk_continuation(t, prev))
                and len(prev) + len(t) <= 80
            ):
                merged[-1] = f"{prev}{t}"
                continue
        if not _is_plausible_risk_value(t):
            continue
        merged.append(t)
    return merged


_PERSONAL_CONTRACT_PAGE_RE = re.compile(r"个\s*人\s*保\s*险\s*合\s*同")


def _extract_risk_from_single_page_lines(
    lines: list[str],
    *,
    only_toubao_label: bool = False,
) -> tuple[str | None, bool]:
    """Extract RiskName from a single page's normalized lines.

    Returns (extracted_value_or_none, saw_explicit_cover_risk_label).
    """
    label_group = (
        r"投保险种(?:名称)?(?:[（(][^）)]{1,6}[）)])?"
        if only_toubao_label
        else r"(?:投保险种(?:名称)?|主险产品(?:名称)?|主险名称|投保产品|保险产品名称)(?:[（(][^）)]{1,6}[）)])?"
    )
    label_detect_re = re.compile(
        rf"(?:^|[\s|｜【\[]){label_group}(?:[：:\s】\]]|$|[\u4e00-\u9fa5《〈])"
    )
    inline_re = re.compile(
        rf"(?:^|[\s|｜【\[]){label_group}(?:\s*[】\]]\s*)?(\s*[：:]\s*|\s+|(?=[\u4e00-\u9fa5《〈]{{2,}}))([^\n|｜]+)$"
    )
    explicit_label_re = (
        re.compile(r"(?:^|[\s|｜【\[])投保险种(?:名称)?(?:[（(][^）)]{1,6}[）)])?(?:[：:】\]]|\s*$)")
        if only_toubao_label
        else _EXPLICIT_COVER_RISK_LABEL_RE
    )

    saw_explicit = False
    for i, line in enumerate(lines):
        if not label_detect_re.search(line):
            continue
        if re.search(r"[。？！；]", line):
            continue
        if explicit_label_re.search(line):
            saw_explicit = True

        inline_m = inline_re.search(line)
        if inline_m and inline_m.group(2):
            sep = inline_m.group(1) or ""
            candidate = _clean_risk_candidate(
                re.split(
                    r"(?:保险合同编号|保单号|投保人|被保险人|基本保险金额|每期保险费|保险期间|交费)",
                    inline_m.group(2),
                )[0]
            )
            sep_explicit = bool(re.search(r"[：:\s]", sep))
            if _is_plausible_risk_value(candidate) and (
                sep_explicit or bool(_COMPLETE_RISK_SUFFIX_RE.search(candidate))
            ):
                rows = [candidate]
                for k in range(i + 1, min(i + 3, len(lines))):
                    next_clean = _clean_risk_candidate(lines[k])
                    if _is_plausible_risk_continuation(next_clean, rows[-1]) and (
                        _has_unclosed_paren(rows[-1])
                        or not _COMPLETE_RISK_SUFFIX_RE.search(rows[-1])
                        or bool(re.match(r"^(?:险|寿险|保险)(?:[（(][^）)]*[）)])?$", next_clean))
                        or bool(re.match(r"^[（(][^）)]+[）)]$", next_clean))
                    ):
                        rows.append(next_clean)
                    else:
                        break
                joined = _join_wrapped_risk_lines(rows)
                if joined:
                    return joined[0], saw_explicit

        collected: list[str] = []
        for j in range(i + 1, min(i + 15, len(lines))):
            raw_next = lines[j].strip()
            if not raw_next:
                continue
            # Check two-column left-KV + right-risk FIRST before stop-word checks
            if _LEFT_COL_KV_PREFIX_RE.match(raw_next):
                stripped = _clean_risk_candidate(_LEFT_COL_KV_PREFIX_RE.sub("", raw_next))
                if stripped and (
                    (
                        _is_plausible_risk_value(stripped)
                        and (collected or bool(_RISK_KEYWORD_RE.search(stripped)) or len(stripped) >= 6)
                    )
                    or (collected and _is_plausible_risk_continuation(stripped, collected[-1]))
                ):
                    collected.append(stripped)
                continue
            if _RISK_STOP_RE.search(raw_next):
                break
            if _RISK_SOFT_STOP_RE.search(raw_next):
                if collected:
                    break
                continue
            # Clean leading tags like "主险：" / "1、" / "《...》" before colon/plausibility check
            cleaned_next = _clean_risk_candidate(raw_next)
            if re.search(r"[：:]", cleaned_next):
                if collected:
                    break
                continue
            # If this looks like a table row with trailing numeric/currency/period columns, extract leading risk name
            if not _is_plausible_risk_value(cleaned_next) and _RISK_TABLE_TAIL_RE.search(raw_next):
                table_cand = _extract_risk_from_table_row(raw_next)
                if _is_plausible_risk_value(table_cand) and (
                    _RISK_KEYWORD_RE.search(table_cand) or _COMPLETE_RISK_SUFFIX_RE.search(table_cand)
                ):
                    cleaned_next = table_cand
            if _is_plausible_risk_value(cleaned_next) or (
                collected and _is_plausible_risk_continuation(cleaned_next, collected[-1])
            ):
                collected.append(cleaned_next)
                next_peek = _clean_risk_candidate(lines[j + 1]) if j + 1 < len(lines) else ""
                next_is_cont = bool(next_peek) and (
                    _is_plausible_risk_continuation(next_peek, collected[-1])
                    or bool(_RISK_KEYWORD_RE.search(next_peek))
                )
                combined_so_far = "".join(collected)
                if (
                    _COMPLETE_RISK_SUFFIX_RE.search(combined_so_far)
                    and not _has_unclosed_paren(combined_so_far)
                    and not next_is_cont
                ):
                    break
            elif collected:
                break
        joined = _join_wrapped_risk_lines(collected)
        if joined:
            return joined[0], saw_explicit
    return None, saw_explicit


_SCHEDULE_RISK_RE = re.compile(
    r"(?:^(?:\d{4,8}|主险|附加险|险)?\s*)"
    r"([^\s：:]+(?:终身寿险|定期寿险|养老年金保险|年金保险|重大疾病保险|特定疾病保险|疾病保险|"
    r"两全保险|意外伤害保险|意外保险|医疗保险|护理保险|失能收入损失保险|人寿保险|健康保险|"
    r"综合保险|保障计划|保险计划|医疗险|重疾险|意外险|护理险|寿险|年金|保险)(?:（[^）]+）|\([^)]+\))*)"
)
_WRAPPED_SCHEDULE_RISK_HEAD_RE = re.compile(
    r"(?:^(?:\d{4,8}|主险|附加险)?\s*)([^\s：:]{4,40}(?:年金保|终身寿|重大疾病保|养老年金保|两全保|医疗保|意外伤害保|护理保))(?:\s|$)"
)


def _extract_risk_name_from_pages(
    pages: list[tuple[int, str]],
    *,
    _norm_cache: dict[int, tuple[list[str], str]] | None = None,
) -> tuple[str, int] | None:
    # Pass 0: Prioritize "个人保险合同" page (typically PDF page 3) -> extract strictly below "投保险种"
    for page_no, text in pages:
        if _is_demo_illustration_page(text) or _is_toc_page(text):
            continue
        lines, norm_text = _get_page_norm_lines(page_no, text, _norm_cache)
        if not (_PERSONAL_CONTRACT_PAGE_RE.search(text or "") or _PERSONAL_CONTRACT_PAGE_RE.search(norm_text)):
            continue
        hit_val, saw_toubao = _extract_risk_from_single_page_lines(lines, only_toubao_label=True)
        if hit_val:
            return hit_val, page_no
        if saw_toubao:
            return "", page_no

    # Pass 1: Cover-page / two-column stacked or inline 投保险种 / 主险产品 / 投保产品
    for page_no, text in pages:
        if _is_demo_illustration_page(text) or _is_toc_page(text):
            continue
        lines, _ = _get_page_norm_lines(page_no, text, _norm_cache)
        hit_val, saw_explicit_cover_risk_label = _extract_risk_from_single_page_lines(
            lines, only_toubao_label=False
        )
        if hit_val:
            return hit_val, page_no
        if saw_explicit_cover_risk_label:
            return "", page_no

    # Pass 2: Schedule table (险种名称 / 投保险种 / 产品名称 header -> data row below)
    for page_no, text in pages:
        if _is_demo_illustration_page(text) or _is_toc_page(text):
            continue
        lines, _ = _get_page_norm_lines(page_no, text, _norm_cache)
        for i, line in enumerate(lines):
            if any(k in line for k in ("险种名称", "投保险种", "产品名称", "主险名称")):
                for j in range(i + 1, min(i + 8, len(lines))):
                    cand = lines[j]
                    # Check narrow-column mid-word wrap FIRST (e.g. "瑞众福临门（少儿3.0版）年金保" + "险（分红型）")
                    wm = _WRAPPED_SCHEDULE_RISK_HEAD_RE.search(cand)
                    if wm and j + 1 < len(lines):
                        head = _clean_risk_candidate(wm.group(1))
                        next_tok = _clean_risk_candidate(lines[j + 1].split()[0] if lines[j + 1].split() else "")
                        if re.match(r"^(?:险|保险)(?:[（(][^）)]*[）)])?$", next_tok):
                            return f"{head}{next_tok}", page_no
                    rm = _SCHEDULE_RISK_RE.search(cand)
                    if rm:
                        r_name = re.sub(r"^保险(?=瑞众|华夏)", "", _clean_risk_candidate(rm.group(1)))
                        if not r_name.endswith(("）", ")")) and j + 1 < len(lines):
                            next_m = re.search(
                                r"(?:^|\s)((?:险|保险)?(?:（[^）]+）|\([^)]+\)))",
                                lines[j + 1].strip(),
                            )
                            if next_m:
                                r_name += next_m.group(1)
                        return r_name, page_no
    return None


_BANK_ACC_LABEL_RE = re.compile(
    r"(?:银行账号|银行卡号|扣款账号|转账账号|交费账号|缴费账号|账户账号|银行账户)"
)


def _clean_bank_account_token(raw: str) -> str | None:
    cleaned = re.sub(r"[\s|｜\-—–·•]+", "", raw or "")
    if not re.fullmatch(r"[0-9*]{8,30}", cleaned):
        return None
    if len(re.findall(r"[0-9]", cleaned)) < 6:
        return None
    return cleaned


def _extract_bank_account_from_pages(
    pages: list[tuple[int, str]],
    *,
    _norm_cache: dict[int, tuple[list[str], str]] | None = None,
) -> tuple[str, int] | None:
    for page_no, text in pages:
        lines, _ = _get_page_norm_lines(page_no, text, _norm_cache)
        for i, line in enumerate(lines):
            if not _BANK_ACC_LABEL_RE.search(line):
                continue
            if re.search(r"[。？！；]", line):
                continue
            same_m = re.search(
                r"(?:银行账号|银行卡号|扣款账号|转账账号|交费账号|缴费账号|账户账号|银行账户)[：:\s|｜]*((?:[0-9*][ \t|｜\-—–·•]*){8,32})",
                line,
            )
            if same_m and same_m.group(1):
                cleaned = _clean_bank_account_token(same_m.group(1))
                if cleaned:
                    return cleaned, page_no
            for j in range(i + 1, min(i + 3, len(lines))):
                cand = lines[j].strip()
                if not cand or re.search(r"[。？！；：:]", cand):
                    break
                next_m = re.search(
                    r"(?<![0-9A-Za-z*])((?:[0-9*][ \t|｜\-—–·•]*){8,32})(?![0-9A-Za-z*])",
                    cand,
                )
                if next_m and next_m.group(1):
                    cleaned = _clean_bank_account_token(next_m.group(1))
                    if cleaned:
                        return cleaned, page_no
    return None


def extract_policy_core_checks(
    *,
    policy_no: str,
    old_pages: list[tuple[int, str]],
    new_pages: list[tuple[int, str]],
    allow_both_absent_match: bool = False,
) -> tuple[list[dict[str, Any]], str, str, str]:
    """Core policy contract extraction & comparison preserved from batch_verify (16 fields)."""
    checks: list[dict[str, Any]] = []
    product_name = ""
    applicant_name = ""
    prt_no = ""
    old_norm_cache: dict[int, tuple[list[str], str]] = {}
    new_norm_cache: dict[int, tuple[list[str], str]] = {}

    for field_key, field_label, patterns in POLICY_CONTRACT_PATTERNS:
        old_val, old_page = extract_policy_field_from_pages(
            old_pages, patterns, field_key, _norm_cache=old_norm_cache
        )
        new_val, new_page = extract_policy_field_from_pages(
            new_pages, patterns, field_key, _norm_cache=new_norm_cache
        )

        if field_key == "ContNo":
            if policy_no:
                if not old_val and any(policy_no in text for _, text in old_pages):
                    old_val = policy_no
                if not new_val and any(policy_no in text for _, text in new_pages):
                    new_val = policy_no
            if not old_val and not new_val:
                old_val = policy_no
                new_val = policy_no
                note = "按文件名合同号归集（正文未匹配保单号标签）"
            else:
                note = "核心保单号核对"
            old_norm, new_norm = _norm(old_val), _norm(new_val)
            if old_norm != new_norm:
                status = "NEW_PLATFORM_ERR"
                note = f"打印服务商({old_val or '未检出'}) 与打印平台({new_val or '未检出'}) 不一致"
            else:
                status = "MATCH"
            checks.append(
                {
                    "fieldKey": field_key,
                    "fieldLabel": field_label,
                    "xmlValue": "",
                    "oldPdfValue": old_val,
                    "newPdfValue": new_val,
                    "oldPage": old_page,
                    "newPage": new_page,
                    "status": status,
                    "note": note,
                }
            )
            continue

        if field_key == "RiskName":
            product_name = new_val or old_val
        elif field_key == "AppntName":
            applicant_name = new_val or old_val
        elif field_key == "PrtNo":
            prt_no = new_val or old_val

        if not old_val and not new_val:
            if allow_both_absent_match:
                checks.append(
                    {
                        "fieldKey": field_key,
                        "fieldLabel": field_label,
                        "xmlValue": "",
                        "oldPdfValue": "",
                        "newPdfValue": "",
                        "oldPage": 1,
                        "newPage": 1,
                        "status": "MATCH",
                        "note": "打印服务商与打印平台 PDF 均未载明该字段（全文已覆盖验证）",
                    }
                )
            else:
                checks.append(
                    {
                        "fieldKey": field_key,
                        "fieldLabel": field_label,
                        "xmlValue": "",
                        "oldPdfValue": "",
                        "newPdfValue": "",
                        "oldPage": 1,
                        "newPage": 1,
                        "status": "BOTH_DIFF",
                        "note": "打印服务商与打印平台 PDF 均未检出该字段，无法判定一致",
                    }
                )
            continue

        old_norm = canonicalize_policy_field_value(field_key, old_val)
        new_norm = canonicalize_policy_field_value(field_key, new_val)
        if old_norm.startswith("UPPER_LOWER_MISMATCH:") or new_norm.startswith("UPPER_LOWER_MISMATCH:"):
            status = "NEW_PLATFORM_ERR"
            note = "大小写金额不一致"
        elif old_norm == new_norm:
            status = "MATCH"
            note = "打印服务商与打印平台 PDF 抽取一致"
        elif old_val and not new_val:
            status = "NEW_PLATFORM_ERR"
            note = f"打印平台 PDF 未检出该字段（打印服务商：{old_val}）"
        elif not old_val and new_val:
            status = "OLD_PLATFORM_DIFF"
            note = f"打印服务商 PDF 未检出该字段（打印平台：{new_val}）"
        else:
            status = "NEW_PLATFORM_ERR"
            note = f"打印服务商({old_val}) 与打印平台({new_val}) 不一致"
        checks.append(
            {
                "fieldKey": field_key,
                "fieldLabel": field_label,
                "xmlValue": "",
                "oldPdfValue": old_val,
                "newPdfValue": new_val,
                "oldPage": old_page,
                "newPage": new_page,
                "status": status,
                "note": note,
            }
        )

    return checks, product_name, applicant_name, prt_no


def _doc_sample_text(doc: dict[str, Any], max_pages: int = 4) -> str:
    pages = (doc.get("pages") or [])[:max_pages]
    parts: list[str] = []
    for p in pages:
        txt = str(p.get("lineText") or p.get("rawText") or "")
        if txt:
            parts.append(txt)
    return "\n".join(parts)


class PolicyContractPolicy(BaseDocumentPolicy):
    """Electronic insurance policy strategy preserving 100% Track A3 parity."""

    policy_id = "policy_contract"
    policy_version = "1.0.0"
    display_name = "电子保单"
    prompt_namespace = "policy_contract"
    alignment_mode_preference = "auto"

    def detect_confidence(
        self,
        old_doc: dict[str, Any],
        new_doc: dict[str, Any],
        old_name: str = "",
        new_name: str = "",
    ) -> float:
        sample = f"{old_name} {new_name}\n{_doc_sample_text(old_doc)}\n{_doc_sample_text(new_doc)}"
        if not sample.strip():
            return 0.0
        strong_hits = sum(
            1
            for kw in (
                "保险合同编号",
                "投保单印刷号",
                "投保单号",
                "首期保险费合计",
                "身故受益人",
                "合同生效日",
                "投保人姓名",
                "被保险人姓名",
            )
            if kw in sample
        )
        medium_hits = sum(
            1
            for kw in ("保单号", "电子保单", "保险单", "投保人", "被保险人", "现金价值", "保险期间")
            if kw in sample
        )
        score = min(1.0, 0.28 * strong_hits + 0.10 * medium_hits)
        # Printed field identifiers are also used in policy exports with English labels.
        if re.search(r"(?im)^\s*(?:ContNo|PolicyNo)\s*[:：]\s*\w", sample) and re.search(
            r"(?im)^\s*(?:AppntName|InsuredName|Amnt|RiskName)\s*[:：]\s*\S", sample,
        ):
            score = max(score, 0.65)
        if "产品说明书" in sample:
            concrete_contract_hits = sum(
                1
                for kw in ("保险合同编号", "投保单印刷号", "投保人姓名：", "被保险人姓名：", "保单号：", "电子保单号：")
                if kw in sample
            )
            if concrete_contract_hits == 0:
                score = max(0.0, score - 0.50)
        return round(score, 4)

    def extract_document_identity(
        self,
        old_doc: dict[str, Any],
        new_doc: dict[str, Any],
        old_name: str = "",
        new_name: str = "",
    ) -> DocumentIdentity:
        old_pages = [
            (int(p["pageNumber"]), str(p.get("lineText") or p.get("rawText") or ""))
            for p in (old_doc.get("pages") or [])
        ]
        new_pages = [
            (int(p["pageNumber"]), str(p.get("lineText") or p.get("rawText") or ""))
            for p in (new_doc.get("pages") or [])
        ]
        cont_old, _ = extract_policy_field_from_pages(old_pages, _PATTERNS_BY_KEY["ContNo"], "ContNo")
        cont_new, _ = extract_policy_field_from_pages(new_pages, _PATTERNS_BY_KEY["ContNo"], "ContNo")
        risk_old, _ = extract_policy_field_from_pages(old_pages, _PATTERNS_BY_KEY["RiskName"], "RiskName")
        risk_new, _ = extract_policy_field_from_pages(new_pages, _PATTERNS_BY_KEY["RiskName"], "RiskName")
        prt_old, _ = extract_policy_field_from_pages(old_pages, _PATTERNS_BY_KEY["PrtNo"], "PrtNo")
        prt_new, _ = extract_policy_field_from_pages(new_pages, _PATTERNS_BY_KEY["PrtNo"], "PrtNo")

        policy_no = cont_new or cont_old
        if not policy_no:
            for candidate in (new_name, old_name):
                m = _POLICY_NO_FALLBACK_RE.search(candidate or "")
                if m:
                    policy_no = m.group(1)
                    break
        doc_key = policy_no or Path(new_name or old_name or "policy").stem[:120]
        product_name = risk_new or risk_old
        prt_no = prt_new or prt_old
        secondary = {}
        if prt_no:
            secondary["prtNo"] = prt_no
        if product_name:
            secondary["productName"] = product_name
        return DocumentIdentity(
            document_type=self.policy_id,
            document_key=doc_key,
            policy_no=policy_no,
            display_title=product_name or policy_no or doc_key,
            secondary_keys=secondary,
        )

    def extract_structured_checks(
        self,
        old_page_texts: list[tuple[int, str]],
        new_page_texts: list[tuple[int, str]],
        *,
        policy_no: str = "",
        allow_both_absent_match: bool = False,
        logical_tables: list[dict[str, Any]] | None = None,
    ) -> tuple[list[dict[str, Any]], dict[str, str]]:
        del logical_tables
        checks, product_name, applicant_name, prt_no = extract_policy_core_checks(
            policy_no=policy_no,
            old_pages=old_page_texts,
            new_pages=new_page_texts,
            allow_both_absent_match=allow_both_absent_match,
        )
        return checks, {
            "productName": product_name,
            "applicantName": applicant_name,
            "prtNo": prt_no,
        }

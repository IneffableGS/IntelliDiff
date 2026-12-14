from __future__ import annotations

import difflib
import re
import unicodedata
from typing import Any

# 只折叠空白和全半角标点。比较用规范化文本，对外仍保留原始文本。
_PUNCT = str.maketrans(
    {
        "，": ",",
        "。": ".",
        "：": ":",
        "；": ";",
        "（": "(",
        "）": ")",
        "【": "[",
        "】": "]",
        "“": '"',
        "”": '"',
        "‘": "'",
        "’": "'",
        "－": "-",
        "—": "-",
        "–": "-",
        "￥": "¥",
        "、": ",",
        "．": ".",
        "　": " ",
    }
)

# Print-platform invisible noncharacter/control padding (e.g. U+FFFF runs in new print platform PDFs)
_NONCHAR_RE = re.compile(r"[\uFFFC-\uFFFF\u200B\uFEFF\x00-\x08\x0B\x0C\x0E-\x1F\x7F]+")

# Windows legacy symbol / Wingdings PUA codepoint -> canonical Unicode symbol mapping.
# Strictly restricted to known symbol glyphs; raw text is ALWAYS preserved separately.
_PUA_BULLET_MAP: dict[str, str] = {
    "\uf0d8": "➢",
    "\uf0d9": "➣",
    "\uf0da": "➤",
    "\uf0b7": "•",
    "\uf06c": "●",
    "\uf0a7": "▪",
    "\uf06e": "■",
    "\uf071": "❑",
    "\uf075": "❖",
    "\uf076": "❖",
    "\uf0a8": "□",
    "\uf0fc": "✓",
    "\uf0fe": "☑",
    "\uf0fb": "✗",
    "\uf0e0": "☞",
}
_PUA_EXTRA_SYMBOL_MAP: dict[str, str] = {
    "\uf02d": "-",
    "\uf0b0": "°",
    "\uf0b1": "±",
    "\uf0b4": "×",
    "\uf0b8": "÷",
    "\uf0a3": "≤",
    "\uf0b3": "≥",
}
_PUA_SYMBOL_MAP: dict[str, str] = {**_PUA_BULLET_MAP, **_PUA_EXTRA_SYMBOL_MAP}
_PUA_RANGE_RE = re.compile(r"[\uE000-\uF8FF]")
_WS_RE = re.compile(r"\s+")
_OUTER_RATIO_RE = re.compile(r"\d{1,2}\s*/\s*\d{1,2}")
_PURE_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
_SIMPLE_RATIO_RE = re.compile(r"\d+\s*/\s*\d+")
_VALIDITY_PREFIX_RE = re.compile(r"证件有效期限?:至(\d{4}-\d{2}-\d{2})")
_CURRENCY_CANON_RE = re.compile(
    r"(?:RMB|CNY|¥)\s*(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)元?",
    re.IGNORECASE,
)
_CANON_THOUSANDS_RE = re.compile(r"(?<=\d),(?=\d{3}(?:\.\d+)?(?!\d))")
_FONT_CLEAN_RE = re.compile(r"[\s\-]")
_SYMBOL_FONT_RE = re.compile(r"wingding|webding|symbol|dingbat|mt-?extra|marlett", re.IGNORECASE)
_READABLE_CORE_RE = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]")
_SEMANTIC_EQUIV_GROUPS: tuple[frozenset[str], ...] = (
    frozenset({"一次交清", "趸交", "趸缴", "一次缴清", "一次性交清", "一次性缴清", "一次性交纳", "一次交纳"}),
    frozenset({"年交", "年缴", "按年交", "按年交纳", "按年缴纳", "每年交"}),
    frozenset({"半年交", "半年缴", "按半年交", "按半年交纳"}),
    frozenset({"季交", "季缴", "按季交", "按季交纳"}),
    frozenset({"月交", "月缴", "按月交", "按月交纳"}),
    frozenset({"终身", "终生", "保至终身", "至终身", "被保险人终身", "至被保险人终身"}),
    frozenset({"法定", "法定受益人", "法定继承人", "按法定", "按法定顺序"}),
    frozenset({"长期", "长期有效", "永久", "永久有效"}),
)

# Wingdings2 checked box glyph 'R' before known Chinese insurance form options
_WINGDINGS_CHECK_BEFORE_OPTION_RE = re.compile(
    r"(?<![A-Za-z0-9])R(?=\s*(?:身份证|护照|军官证|户口簿|出生医学证明|其他|男|女|已婚|未婚|离异|丧偶|"
    r"本人|配偶|父母|子女|同投保人|一次交清|趸交|年交|半年交|季交|月交|银行自动转账|柜面代收|"
    r"是|否|工资|私营|务农|累积生息|现金领取|交清增额|转入万能账户|一次性领取|分期领取|"
    r"年领|月领|被保险人年满|犹豫期满后次日|长期))"
)
_UNCHECKED_BOX_RE = re.compile(r"[□☐▢]")
_CHECKED_BOX_RE = re.compile(r"[✓✔☑]")

_AMOUNT = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+\.\d+")
_DATE = re.compile(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})日?")
_LONG_ID = re.compile(r"(?<!\d)\d{6,}(?:[Xx])?(?!\d)")
_BUSINESS = re.compile(r"保单|合同|投保|被保险|受益|保险费|保费|现金价值|证件|姓名|保险金额|保额")

# A2-5: Patterns for changed-substring entity/business/footer risk grading
INSURER_ENTITY_RE = re.compile(
    r"(?:[\u4e00-\u9fff]{2,10})?(?:人寿|财险|财产|健康|养老|再)?保险(?:股份)?有限(?:责任)?公司|[\u4e00-\u9fff]{2,12}有限公司"
)
BUSINESS_KV_LABEL_RE = re.compile(
    r"^\s*(?:投保人|被保险人|受益人|生存保险金受益人|身故保险金受益人|投保产品|险种|主险|附加险|保单号|合同号|保险合同编号|保险公司|销售人员|客户经理|营业部|代理人|姓名|性别|年龄|证件|住所|地址|生效日|保险期间|交费方式|交费频率|交费期间|交费年期|红利领取方式|年金开始领取日|保障责任|特别约定)[^：:]{0,12}[：:]"
)
SUBSTANTIVE_TERM_RE = re.compile(
    r"(?:保单|合同|险种|保费|保险费|保额|受益人|被保险人|投保人|条款|产品说明书|责任|免除|除外|等待期|犹豫期|理赔|赔付|免赔|给付|身故|全残|现金价值|到达年龄|基本保险金额|交费|退还|扣除|工本费|费率|比例|限额|每年|按年|按月|每月|免息|利息|生效|终止|解除|约定|未满|已满|不含|之前|之后|以上|以下|以内|以外|较大者|较小者|不得|应当|必须|不能|无需|无效|有效|红利|分红|执业证|签发地|waiting|coverage|beneficiary|insured|policyholder|exclusion|premium|deductible|termination|effective|claim|liability|rate|monthly|annual|interest)",
    re.IGNORECASE,
)
NEGATION_TOKEN_RE = re.compile(
    r"(?:不|非|无|免|否|除|未)|(?<![a-z])(?:not|no|never|without|unless|except|excluding|excluded|cannot|neither|nor|none)(?![a-z])",
    re.IGNORECASE,
)
PAGE_FOOTER_RE = re.compile(
    r"^(?:第\s*\d+\s*页(?:\s*(?:[,，/／]\s*)?共\s*\d+\s*页)?|共\s*\d+\s*页|page\s*\d+(?:\s*(?:of|/)\s*\d+)?|[-—–]\s*\d+\s*[-—–]|\d+\s*/\s*\d+)$",
    re.IGNORECASE,
)
# Vertical outer-margin section/page-counter ribbons on insurance contracts (e.g. "01/02保险单", "08/22电子投保单", "01/09客户服务指南")
MARGIN_SIDEBAR_RE = re.compile(
    r"^(?:"
    r"(?:电子)?投保单\d{1,3}/\d{1,3}|\d{1,3}/\d{1,3}(?:电子)?投保单|"
    r"保险单\d{1,3}/\d{1,3}|\d{1,3}/\d{1,3}保险单|"
    r"现金价值表\d{1,3}/\d{1,3}|\d{1,3}/\d{1,3}现金价值表|"
    r"客户服务指南\d{1,3}/\d{1,3}|\d{1,3}/\d{1,3}客户服务指南|"
    r"批注栏\d{1,3}/\d{1,3}|\d{1,3}/\d{1,3}批注栏|"
    r"目录\d{1,3}/\d{1,3}|\d{1,3}/\d{1,3}目录|"
    r"保险条款\d{1,3}/\d{1,3}|\d{1,3}/\d{1,3}保险条款|"
    r"产品说明书\d{1,3}/\d{1,3}|\d{1,3}/\d{1,3}产品说明书|"
    r"(?:电子)?投保单|保险单|现金价值表|客户服务指南|批注栏"
    r")$"
)


_MARGIN_COUNTER_RAW_RE = re.compile(r"(?:^|\s|[^\d/／\-])(\d{2})/(\d{2})(?:\s|$)")
_MARGIN_DATE_RE = re.compile(r"\d{4}\s*[/／\-]\s*\d{1,2}\s*[/／\-]\s*\d{1,2}")
_MARGIN_DISQUALIFIER_RE = re.compile(r"[：:。！？!?¥￥%元万元年月日]|金额|保费|保额|身份证|账号|合同号|保单号")


def strip_invisible_nonchars(value: str) -> str:
    """Remove PDF noncharacter/control padding such as U+FFFF runs without altering readable content."""
    if not value:
        return ""
    return _NONCHAR_RE.sub("", value)


def _is_product_margin_counter_ribbon(raw_value: str, norm_value: str) -> bool:
    """Recognize vertical outer-margin product/section ribbons like '. 福 0 临 版 门 少 儿 3 01/24'."""
    if (
        not norm_value
        or len(norm_value) > 28
        or _MARGIN_DISQUALIFIER_RE.search(raw_value or "")
        or _MARGIN_DATE_RE.search(raw_value or "")
    ):
        return False
    match = _MARGIN_COUNTER_RAW_RE.search((raw_value or "").strip())
    if not match:
        return False
    num, denom = int(match.group(1)), int(match.group(2))
    if not (1 <= num <= denom <= 999 and denom >= 2):
        return False
    # Strip the counter token from raw text and verify remaining text is a compact CJK section/product label.
    remainder = normalize_text((raw_value or "")[: match.start(1)] + (raw_value or "")[match.end(2) :])
    if not remainder or len(remainder) > 18:
        return False
    cjk_count = sum(1 for ch in remainder if "\u4e00" <= ch <= "\u9fff")
    return cjk_count >= 2


def is_marginal_chrome_box(
    bbox: list[float] | tuple[float, float, float, float] | None,
    page_size: tuple[float, float] | None,
) -> bool:
    """True when a box sits in the header, footer, or side margin bands used by chrome stripping."""
    if not bbox or len(bbox) < 4 or not page_size:
        return False
    pw, ph = float(page_size[0]), float(page_size[1])
    if pw <= 0 or ph <= 0:
        return False
    x0, y0, x1, y1 = float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])
    in_top = (y1 / ph) <= 0.12
    in_bottom = (y0 / ph) >= 0.88
    in_left = (x1 / pw) <= 0.10
    in_right = (x0 / pw) >= 0.90
    return in_top or in_bottom or in_left or in_right


def is_margin_sidebar_text(
    value: str,
    bbox: list[float] | dict[str, float] | None = None,
    page_size: tuple[float, float] | None = None,
) -> bool:
    norm = normalize_text(value)
    if not norm or len(norm) > 28:
        return False
    if MARGIN_SIDEBAR_RE.fullmatch(norm):
        if bbox is not None and page_size is not None and not is_marginal_chrome_box(bbox, page_size):
            return False
        return True
    return _is_product_margin_counter_ribbon(value or "", norm)


def is_outer_margin_ribbon(
    value: str,
    bbox: list[float] | dict[str, float] | None,
    page_size: tuple[float, float] | None,
) -> bool:
    """Detect narrow vertical outer-margin ribbons (left/right 8.5% edge) carrying page counters or section chrome."""
    if is_margin_sidebar_text(value):
        return True
    if not bbox or not page_size or page_size[0] <= 0 or page_size[1] <= 0:
        return False
    norm = normalize_text(value)
    if not norm or len(norm) > 32 or _MARGIN_DISQUALIFIER_RE.search(value or ""):
        return False
    if isinstance(bbox, dict):
        try:
            x0, y0, x1, y1 = float(bbox["x0"]), float(bbox["y0"]), float(bbox["x1"]), float(bbox["y1"])
        except (KeyError, TypeError, ValueError):
            return False
    elif len(bbox) >= 4:
        x0, y0, x1, y1 = float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])
    else:
        return False
    pw, ph = float(page_size[0]), float(page_size[1])
    in_outer_edge = (x1 / pw) <= 0.085 or (x0 / pw) >= 0.915
    narrow_vertical = ((x1 - x0) / pw) <= 0.065 and ((y1 - y0) / ph) >= 0.10
    if in_outer_edge and narrow_vertical and bool(_OUTER_RATIO_RE.search(value or "")):
        return True
    # Single or stacked narrow characters inside the extreme outer 6% vertical margin ribbon
    # (e.g., duplex-mirrored vertical tab labels '电/子/投/保/单', '福/临/门/./0/版').
    in_extreme_edge = (x1 / pw) <= 0.06 or (x0 / pw) >= 0.94
    very_narrow = ((x1 - x0) / pw) <= 0.045
    if in_extreme_edge and very_narrow and len(norm) <= 4 and not _PURE_NUM_RE.fullmatch(norm):
        return True
    return False


def is_page_footer(
    value: str,
    bbox: list[float] | dict[str, float] | tuple[float, float, float, float] | None = None,
    page_size: tuple[float, float] | None = None,
) -> bool:
    norm = normalize_text(value)
    if not norm:
        return False
    if PAGE_FOOTER_RE.fullmatch(norm):
        if (
            bbox is not None
            and page_size is not None
            and not is_marginal_chrome_box(bbox, page_size)
            and _SIMPLE_RATIO_RE.fullmatch(norm)
        ):
            return False
        return True
    return bool(is_margin_sidebar_text(value, bbox=bbox, page_size=page_size))


_STANDARD_BODY_FONT_RE = re.compile(
    r"simsun|simhei|nsimsun|fangsong|kaiti|stsong|stheiti|stkaiti|stfangsong|songti|heiti|kaiti|"
    r"microsoft\s*yahei|msyh|dengxian|pingfang|noto|source\s*han|arial|helvetica|times|calibri|cambria|"
    r"courier|tahoma|verdana|georgia|trebuchet|segoe|garamond|palatino|fzxbsjw|fzssjw|fzktjw|fzhtjw",
    re.IGNORECASE,
)


def normalize_pua_text(
    value: str,
    fonts: list[str] | set[str] | tuple[str, ...] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Deterministically normalize known Wingdings/Symbol PUA bullets & symbols while guarding against CMap
    corruption and custom-embedded-font business glyphs (AUD-P1-07).
    """
    text = strip_invisible_nonchars(value or "")
    if not text or not _PUA_RANGE_RE.search(text):
        return text, []

    clean_fonts = [str(f).strip() for f in (fonts or []) if str(f).strip()]
    has_explicit_fonts = bool(clean_fonts)
    matched_symbol_fonts = [f for f in clean_fonts if _SYMBOL_FONT_RE.search(f)]
    custom_non_standard_fonts = [
        f
        for f in clean_fonts
        if not _SYMBOL_FONT_RE.search(f) and not _STANDARD_BODY_FONT_RE.search(f)
    ]

    non_ws = [ch for ch in text if not ch.isspace()]
    pua_chars = [ch for ch in non_ws if 0xE000 <= ord(ch) <= 0xF8FF]
    non_symbol_pua = [ch for ch in pua_chars if ch not in _PUA_SYMBOL_MAP]

    # AUD-P1-07: If the caller supplied explicit font metadata and NO symbol font is present,
    # NEVER silently rewrite PUA codepoints belonging to an unknown/custom embedded font.
    if has_explicit_fonts and not matched_symbol_fonts and custom_non_standard_fonts:
        warnings = [
            {
                "raw": ch,
                "codepoint": f"U+{ord(ch):04X}",
                "mapped": ch,
                "mappedCodepoint": f"U+{ord(ch):04X}",
                "font": custom_non_standard_fonts[0],
                "category": "pua_custom_font_preserved",
                "status": "unmapped_custom_font",
            }
            for ch in dict.fromkeys(pua_chars)
        ]
        return text, warnings

    # Guard against ToUnicode / CMap corruption (e.g. ADV-VAL-002):
    # never normalize arbitrary PUA streams that carry damaged body text.
    if not matched_symbol_fonts:
        if non_symbol_pua:
            return text, []
        non_bullet_pua = [ch for ch in pua_chars if ch not in _PUA_BULLET_MAP]
        if len(non_bullet_pua) >= 2:
            return text, []
        if len(non_ws) >= 4 and (len(pua_chars) / float(len(non_ws))) >= 0.35:
            return text, []

    out_chars: list[str] = []
    mappings: list[dict[str, Any]] = []
    has_readable_body = bool(_READABLE_CORE_RE.search(text))
    n = len(text)

    for idx, ch in enumerate(text):
        code = ord(ch)
        if not (0xE000 <= code <= 0xF8FF):
            out_chars.append(ch)
            continue
        mapped = _PUA_SYMBOL_MAP.get(ch)
        if not mapped:
            out_chars.append(ch)
            continue

        allow = False
        if matched_symbol_fonts:
            # Allow known symbol codepoints when the block/span declares a symbol font,
            # except reject suspicious runs where the whole string is corrupted non-symbol PUA.
            if not (len(non_symbol_pua) >= 2 and not has_readable_body):
                allow = True
        elif ch in _PUA_BULLET_MAP:
            # Without font metadata (or when all declared fonts are standard CJK/Latin body fonts
            # where Word leaked a Wingdings bullet), allow a leading line/string bullet provided
            # readable body text follows (already strictly guarded against CMap & custom fonts above).
            at_line_start = (
                idx == 0
                or text[idx - 1] in "\n。；;：:，, \t"
                or all(c in " \t" for c in text[text.rfind("\n", 0, idx) + 1 : idx])
            )
            tail = text[idx + 1 :] if idx + 1 < n else ""
            if at_line_start and _READABLE_CORE_RE.search(tail):
                allow = True

        if not allow:
            out_chars.append(ch)
            continue

        out_chars.append(mapped)
        mappings.append(
            {
                "raw": ch,
                "codepoint": f"U+{code:04X}",
                "mapped": mapped,
                "mappedCodepoint": f"U+{ord(mapped):04X}",
                "font": matched_symbol_fonts[0] if matched_symbol_fonts else (clean_fonts[0] if clean_fonts else ""),
                "category": "pua_bullet" if ch in _PUA_BULLET_MAP else "pua_symbol",
                "status": "mapped_symbol_font" if matched_symbol_fonts else "mapped_fallback_bullet",
            }
        )

    return "".join(out_chars), mappings


def normalize_text(value: str) -> str:
    if not value:
        return ""
    pua_fixed, _ = normalize_pua_text(value)
    text = unicodedata.normalize("NFKC", pua_fixed)
    text = text.translate(_PUNCT)
    text = text.replace("\u00a0", " ").replace("\u200b", "")
    return _WS_RE.sub("", text)


def normalize_text_with_pua(
    value: str,
    fonts: list[str] | set[str] | tuple[str, ...] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    if not value:
        return "", []
    pua_fixed, mappings = normalize_pua_text(value, fonts=fonts)
    text = unicodedata.normalize("NFKC", pua_fixed)
    text = text.translate(_PUNCT)
    text = text.replace("\u00a0", " ").replace("\u200b", "")
    return _WS_RE.sub("", text), mappings


def normalize_checkbox_semantics(
    value: str,
    fonts: list[str] | set[str] | tuple[str, ...] | None = None,
) -> str:
    """Normalize checked/unchecked box glyphs (Wingdings2 R / ✓ / ☑ / □) into canonical semantic form."""
    text = strip_invisible_nonchars(value or "")
    text, _ = normalize_pua_text(text, fonts=fonts)
    text = unicodedata.normalize("NFKC", text)
    text = text.translate(_PUNCT)
    # Normalize Wingdings2 checked 'R' before known Chinese option labels -> '✓'
    text = _WINGDINGS_CHECK_BEFORE_OPTION_RE.sub("✓", text)
    text = _CHECKED_BOX_RE.sub("✓", text)
    # Remove unchecked box symbols (old PDF prints '□', new PDF draws vector boxes with no char)
    text = _UNCHECKED_BOX_RE.sub("", text)
    return _WS_RE.sub("", text)


def canonicalize_semantic_string(
    value: str,
    fonts: list[str] | set[str] | tuple[str, ...] | None = None,
) -> str:
    """Build a canonical semantic comparison string for detecting pure formatting/checkbox/currency/date equivalence."""
    text = normalize_checkbox_semantics(value, fonts=fonts)
    if not text:
        return ""
    # Canonicalize dates: 2028年11月21日 / 2028-11-21 / 2028/11/21 -> 2028-11-21
    text = _DATE.sub(
        lambda m: f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}",
        text,
    )
    # Canonicalize validity prefix "至2028-11-21" -> "2028-11-21"
    text = _VALIDITY_PREFIX_RE.sub(r"证件有效期限:\1", text)
    # Canonicalize currency formatting: ¥10,000.00 / ￥10000.00元 / RMB10,000.00 -> ¥10000.00
    text = _CURRENCY_CANON_RE.sub(
        lambda m: f"¥{m.group(1).replace(',', '')}",
        text,
    )
    # Remove thousands commas inside pure numbers
    text = _CANON_THOUSANDS_RE.sub("", text)
    # Strip trailing period/colon punctuation differences
    text = text.rstrip(".,;:。")
    return text


def are_semantically_equivalent_text(
    old_text: str,
    new_text: str,
    *,
    old_fonts: list[str] | set[str] | tuple[str, ...] | None = None,
    new_fonts: list[str] | set[str] | tuple[str, ...] | None = None,
) -> tuple[bool, str]:
    """Return (True, reason) if two texts express the exact same business meaning after safe normalization."""
    o_raw = strip_invisible_nonchars(old_text or "").strip()
    n_raw = strip_invisible_nonchars(new_text or "").strip()
    if not o_raw and not n_raw:
        return True, "both_empty_after_nonchar_strip"
    if not o_raw or not n_raw:
        return False, ""

    o_norm, _ = normalize_text_with_pua(o_raw, fonts=old_fonts)
    n_norm, _ = normalize_text_with_pua(n_raw, fonts=new_fonts)
    if o_norm == n_norm:
        return True, "normalized_text_equal"

    # Never equate strings whose canonical numeric/date/ID tokens actually differ
    if tokens_differ(o_raw, n_raw):
        return False, ""

    o_sem = canonicalize_semantic_string(o_raw, fonts=old_fonts)
    n_sem = canonicalize_semantic_string(n_raw, fonts=new_fonts)
    if o_sem == n_sem:
        return True, "semantic_format_or_checkbox_equivalent"

    # Equivalent Chinese insurance shorthand pairs (single-value fields only)
    for grp in _SEMANTIC_EQUIV_GROUPS:
        if o_sem in grp and n_sem in grp:
            return True, "insurance_term_synonym"

    return False, ""


def summarize_pua_mappings(mappings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    counts: dict[tuple[str, str, str, str, str], int] = {}
    for m in mappings:
        key = (
            str(m.get("raw") or ""),
            str(m.get("codepoint") or ""),
            str(m.get("mapped") or ""),
            str(m.get("mappedCodepoint") or ""),
            str(m.get("font") or ""),
        )
        counts[key] = counts.get(key, 0) + 1
    out: list[dict[str, Any]] = []
    for (raw, cp, mapped, mcp, font), cnt in counts.items():
        out.append(
            {
                "raw": raw,
                "codepoint": cp,
                "mapped": mapped,
                "mappedCodepoint": mcp,
                "font": font,
                "category": "pua_bullet" if raw in _PUA_BULLET_MAP else "pua_symbol",
                "count": cnt,
            }
        )
    return out


def extract_changed_spans(
    old_text: str,
    new_text: str,
    *,
    old_fonts: list[str] | set[str] | tuple[str, ...] | None = None,
    new_fonts: list[str] | set[str] | tuple[str, ...] | None = None,
) -> list[dict[str, Any]]:
    """Extract normalized changed substrings between two strings for substring-level risk analysis."""
    old_n, _ = normalize_text_with_pua(old_text or "", fonts=old_fonts)
    new_n, _ = normalize_text_with_pua(new_text or "", fonts=new_fonts)
    if not old_n and not new_n:
        return []
    if old_n == new_n:
        old_n = strip_invisible_nonchars(old_text or "").strip()
        new_n = strip_invisible_nonchars(new_text or "").strip()
        if old_n == new_n:
            return []
    sm = difflib.SequenceMatcher(None, old_n, new_n, autojunk=False)
    spans: list[dict[str, Any]] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        spans.append(
            {
                "op": tag,
                "old": old_n[i1:i2],
                "new": new_n[j1:j2],
                "oldSpan": [i1, i2],
                "newSpan": [j1, j2],
            }
        )
    return spans


def font_key(name: str) -> str:
    base = (name or "").split("+")[-1]
    return _FONT_CLEAN_RE.sub("", base).lower()


def _canonical_amount(tok: str) -> str:
    return tok.replace(",", "")


def _canonical_date(m: re.Match[str]) -> str:
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"


_THOUSANDS_COMMA_RE = re.compile(r"(?<=\d),(?=\d{3}(?:,\d{3})*(?!\d))")
_DECIMAL_NUM_RE = re.compile(r"\d+\.\d+")
_SHORT_INT_RE = re.compile(r"(?<!\d)\d{1,5}(?!\d)")


def critical_tokens(value: str) -> dict[str, list[str]]:
    """金额、日期、长编号与短整数。先剥离日期并归一千分位逗号再提取数值，确保等待期/比例/纯整数金额不可被洗白。"""
    text = normalize_text(value)
    dates = [_canonical_date(m) for m in _DATE.finditer(text)]
    # Remove matched dates before scanning amounts/ids/integers so date digits don't double-count inconsistently
    text_no_dates = _DATE.sub(" ", text)
    text_norm_nums = _THOUSANDS_COMMA_RE.sub("", text_no_dates)
    amounts = _DECIMAL_NUM_RE.findall(text_norm_nums)
    text_no_dec = _DECIMAL_NUM_RE.sub(" ", text_norm_nums)
    ids = _LONG_ID.findall(text_no_dec)
    text_no_ids = _LONG_ID.sub(" ", text_no_dec)
    integers = _SHORT_INT_RE.findall(text_no_ids)
    return {
        "amounts": amounts,
        "dates": dates,
        "ids": ids,
        "integers": integers,
    }


def tokens_differ(left: str, right: str) -> bool:
    return critical_tokens(left) != critical_tokens(right)


def looks_business(value: str) -> bool:
    return bool(_BUSINESS.search(value or ""))

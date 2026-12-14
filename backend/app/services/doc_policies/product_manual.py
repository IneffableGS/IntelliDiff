"""ProductManualPolicy: domain rules, structured checks, and Decision 4 risk matrix for product manuals."""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

from app.services.doc_policies.base import (
    BaseDocumentPolicy,
    DocumentIdentity,
    PolicyDiffContext,
)
from app.services.pdf_compare.normalize import (
    INSURER_ENTITY_RE,
    extract_changed_spans,
    is_page_footer,
    normalize_text,
)

_MANUAL_STRONG_KWS = ("产品说明书", "利益演示", "现金价值", "风险提示", "犹豫期")
_MANUAL_MEDIUM_KWS = ("保险责任", "责任免除", "投保举例", "演示假设", "保单年度", "累计已交保费")
_CONTRACT_ONLY_KWS = ("保险合同编号", "投保单印刷号", "投保人姓名：", "被保险人姓名：", "身故受益人：")

_PRODUCT_CODE_RE = re.compile(r"(?:产品编号|险种代码|备案编号|^|[^A-Za-z0-9])(\d{5,8})(?:[-_—]|$|[^0-9])")
_TITLE_BOOK_RE = re.compile(r"《([^》]{3,80})》")
_VERSION_RE = re.compile(
    r"(?:（([^）]{1,24}版)）|\(([^)]{1,24}版)\)|[Vv]\s*\d+(?:\.\d+)+|第\s*[0-9一二三四五六七八九十]+\s*版)"
)
_EFFECTIVE_DATE_RE = re.compile(
    r"(?:自|生效日期[：:\s]*|实施日期[：:\s]*|备案日期[：:\s]*)(\d{4}[-年/]\d{1,2}[-月/]\d{1,2}日?)"
)

_PERSONA_CONTEXT_RE = re.compile(r"(?:被保险人|投保人|示例|举例|演示|利益演示)")
_PERSONA_HONORIFIC_NAME_RE = re.compile(r"[\u4e00-\u9fff]{1,2}(?:先生|女士|小姐)")
_PERSONA_NAME_RE = re.compile(
    r"(?:[\u4e00-\u9fff]{1,2}(?:先生|女士|小姐)|[\u4e00-\u9fff]{2,4})"
)
_ENTITY_HINT_RE = re.compile(r"(?:保险|公司|集团|股份|有限|责任)")
_NON_PERSONA_STOPWORDS = re.compile(
    r"(?:公司|股份|有限|责任|条款|说明书|合同|保费|保额|周岁|年龄|年度|比例|责任|免除|犹豫|给付|身故|全残|养老|终身|寿险|男|女|岁|年|元|万|期|率)"
)
_DELIM_RE = re.compile(r"[：:，,。、；;（）()\s]")
_EXCLUSION_RE = re.compile(r"(?:责任免除|除外责任|不承担给付|免责|不予赔付|不在保障范围)")
_COVERAGE_RE = re.compile(r"(?:保险责任|保障范围|给付责任|身故保险金|全残保险金|满期保险金)")
_ASSUMPTION_RE = re.compile(
    r"(?:投保条件|投保范围|投保年龄|交费方式|交费期间|保险期间|犹豫期|等待期|演示假设|演示利率|假设|保底利率|结算利率)"
)
_PAYOUT_STRONG_RE = re.compile(
    r"(?:给付比例|计算公式|给付系数|\d+(?:\.\d+)?%)"
)
_PAYOUT_RE = re.compile(
    r"(?:给付比例|计算公式|给付系数|基本保额|已交保费|现金价值|利益演示|\d+(?:\.\d+)?%)"
)
_REGULATORY_RE = re.compile(
    r"(?:生效日期|备案号|备案编号|银保监|金监|免责声明|仅供参考|以条款为准|有效保险合同为准)"
)


def _doc_text_pages(doc: dict[str, Any]) -> list[tuple[int, str]]:
    return [
        (int(p["pageNumber"]), str(p.get("lineText") or p.get("rawText") or ""))
        for p in (doc.get("pages") or [])
    ]


def _sample_text(doc: dict[str, Any], max_pages: int = 5) -> str:
    return "\n".join(txt for _pno, txt in _doc_text_pages(doc)[:max_pages] if txt)


_CLAUSE_BOOK_RE = re.compile(r"《([^》]{2,80}条款[^》]{0,20})》")
_MANUAL_HEADING_RE = re.compile(r"([\u4e00-\u9fffA-Za-z0-9（()）·—\-]{4,60}产品说明书)")
_HARD_END_CHARS = set("。！？；;：:!?")
_NEW_LINE_ITEM_RE = re.compile(
    r"^(?:[一二三四五六七八九十百]+[、.．]|[(（][一二三四五六七八九十0-9]+[)）]|\d+[、.．]\s*|【|第[一二三四五六七八九十0-9]+[条章节款项]|注\s*[：:\d]|附\s*注|特别提示|重要提示|[➢➣➤•●▪■❑❖□✓☑✗\uf020-\uf0ff])"
)
_BARE_SECTION_STRIP_RE = re.compile(r"^[\s➢➣➤•●▪■❑❖□✓☑✗【】\[\]\uf020-\uf0ff]+|[\s：:【】\[\]]+$")


def _unwrap_manual_lines(text: str) -> list[str]:
    """Rejoin soft-wrapped prose lines (including multi-line 《...条款》 references) while preserving structure."""
    raw_lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip() and not is_page_footer(ln)]
    if not raw_lines:
        return []
    merged: list[str] = []
    last_raw = ""
    for ln in raw_lines:
        if not merged:
            merged.append(ln)
            last_raw = ln
            continue
        prev = merged[-1]
        prev_rstrip = prev.rstrip()
        last_rstrip = last_raw.rstrip()
        unclosed_book = prev.count("《") > prev.count("》")
        unclosed_paren = prev.count("（") > prev.count("）") or prev.count("(") > prev.count(")")
        is_prev_short_or_heading = (
            (last_rstrip.startswith("【") and last_rstrip.endswith("】"))
            or len(normalize_text(last_raw)) <= 14
        )
        prev_hard_end = bool(prev_rstrip) and prev_rstrip[-1] in _HARD_END_CHARS
        nxt_new_struct = bool(_NEW_LINE_ITEM_RE.match(ln))
        if unclosed_book or (
            not prev_hard_end
            and not is_prev_short_or_heading
            and (unclosed_paren or not nxt_new_struct)
        ):
            need_sp = (
                bool(prev_rstrip)
                and prev_rstrip[-1].isascii()
                and prev_rstrip[-1].isalnum()
                and ln[0].isascii()
                and ln[0].isalnum()
            )
            merged[-1] = prev_rstrip + (" " if need_sp else "") + ln
        else:
            merged.append(ln)
        last_raw = ln
    return merged


def _unwrap_manual_pages(pages: list[tuple[int, str]]) -> list[tuple[int, list[str]]]:
    return [(pno, _unwrap_manual_lines(text)) for pno, text in pages]


def _find_snippet(
    pages: list[tuple[int, str]],
    pattern: re.Pattern[str],
    *,
    capture_line: bool = False,
    unwrapped_pages: list[tuple[int, list[str]]] | None = None,
) -> tuple[str, int]:
    source = unwrapped_pages if unwrapped_pages is not None else _unwrap_manual_pages(pages)
    for pno, lines in source:
        for idx, line in enumerate(lines):
            m = pattern.search(line)
            if not m:
                continue
            if capture_line:
                # If the matched line is only a bare section heading (e.g. "➢ 保险责任", no KV value after colon),
                # attach the first substantive line below it.
                core_head = _BARE_SECTION_STRIP_RE.sub("", line)
                has_kv_value = bool(re.search(r"[：:]\s*\S", core_head))
                if not has_kv_value and len(core_head) <= 10 and idx + 1 < len(lines):
                    nxt_line = lines[idx + 1]
                    if not (nxt_line.startswith("【") and nxt_line.endswith("】")):
                        combined = f"{core_head}：{nxt_line}"
                        return normalize_text(combined)[:160], pno
                snippet = normalize_text(line)
            else:
                raw = next((g for g in m.groups() if g), m.group(0))
                snippet = (raw or "").strip()
            if snippet:
                return snippet[:160], pno
    return "", 1


def _find_sentence_snippet(
    unwrapped_pages: list[tuple[int, list[str]]],
    pattern: re.Pattern[str],
) -> tuple[str, int]:
    """Extract the full sentence matching pattern so Portrait vs Landscape line wraps produce identical canonical text."""
    for pno, lines in unwrapped_pages:
        for line in lines:
            m = pattern.search(line)
            if not m:
                continue
            # Split line into complete sentences while keeping punctuation
            sentences = [s.strip() for s in re.split(r"(?<=[。！？!?])", line) if s.strip()]
            for sent in sentences:
                if pattern.search(sent):
                    return normalize_text(sent)[:160], pno
            return normalize_text(line)[:160], pno
    return "", 1


def _issuer_code_from_text(text: str) -> str:
    m = INSURER_ENTITY_RE.search(text or "")
    if not m:
        return "INSURER"
    ent = m.group(0)
    if "瑞众" in ent:
        return "RZ"
    if "华夏" in ent:
        return "HX"
    return normalize_text(ent)[:8].upper() or "INSURER"


def _spans_overlap_pattern(
    text: str,
    span: Any,
    pattern: re.Pattern[str],
) -> bool:
    if not text or not isinstance(span, (list, tuple)) or len(span) != 2:
        return False
    s0, s1 = int(span[0]), int(span[1])
    for m in pattern.finditer(text):
        if m.start() < s1 and s0 < m.end():
            return True
    return False


def _expand_persona_token(text: str, span: Any, fallback: str) -> str:
    if not text or not isinstance(span, (list, tuple)) or len(span) != 2:
        return normalize_text(fallback)
    start, end = int(span[0]), int(span[1])
    if start < 0 or end > len(text) or start > end:
        return normalize_text(fallback)
    left = start
    while left > 0 and not _DELIM_RE.match(text[left - 1]):
        left -= 1
    right = end
    while right < len(text) and not _DELIM_RE.match(text[right]):
        right += 1
    token = normalize_text(text[left:right])
    if token:
        return token
    return normalize_text(fallback)


def _looks_pure_demo_persona_change(
    old_text: str,
    new_text: str,
    changed_spans: list[dict[str, Any]],
) -> bool:
    if not changed_spans:
        return False
    old_norm = normalize_text(old_text)
    new_norm = normalize_text(new_text)
    combined_ctx = f"{old_norm} {new_norm}"
    has_slot_ctx = bool(re.search(r"(?:被保险人|投保人|示例)[：:]", combined_ctx))
    # Never downgrade if insurer entity or formal clause title is modified
    for s in changed_spans:
        if (
            _spans_overlap_pattern(old_norm, s.get("oldSpan"), INSURER_ENTITY_RE)
            or _spans_overlap_pattern(new_norm, s.get("newSpan"), INSURER_ENTITY_RE)
            or _spans_overlap_pattern(old_norm, s.get("oldSpan"), _TITLE_BOOK_RE)
            or _spans_overlap_pattern(new_norm, s.get("newSpan"), _TITLE_BOOK_RE)
        ):
            return False

    matched_honorific_pair = False
    for s in changed_spans:
        raw_o = normalize_text(str(s.get("old") or ""))
        raw_n = normalize_text(str(s.get("new") or ""))
        if not raw_o and not raw_n:
            continue
        o_seg = _expand_persona_token(old_norm, s.get("oldSpan"), raw_o)
        n_seg = _expand_persona_token(new_norm, s.get("newSpan"), raw_n)
        if any(ch.isdigit() for ch in o_seg + n_seg + raw_o + raw_n):
            return False
        if _NON_PERSONA_STOPWORDS.search(raw_o + raw_n) or _NON_PERSONA_STOPWORDS.search(o_seg + n_seg):
            return False
        if _ENTITY_HINT_RE.search(o_seg + n_seg):
            return False
        if len(o_seg) > 6 or len(n_seg) > 6:
            return False
        both_honorific = bool(
            _PERSONA_HONORIFIC_NAME_RE.fullmatch(o_seg)
            and _PERSONA_HONORIFIC_NAME_RE.fullmatch(n_seg)
        )
        if both_honorific:
            matched_honorific_pair = True
            continue
        if has_slot_ctx and _PERSONA_NAME_RE.fullmatch(o_seg) and _PERSONA_NAME_RE.fullmatch(n_seg):
            continue
        return False
    return bool(matched_honorific_pair or (_PERSONA_CONTEXT_RE.search(combined_ctx) and has_slot_ctx))


class ProductManualPolicy(BaseDocumentPolicy):
    """Strategy for insurance product manuals (产品说明书) enforcing Decision 4 risk rules."""

    policy_id = "product_manual"
    policy_version = "1.0.0"
    display_name = "保险产品说明书"
    prompt_namespace = "product_manual"
    alignment_mode_preference = "auto"

    def detect_confidence(
        self,
        old_doc: dict[str, Any],
        new_doc: dict[str, Any],
        old_name: str = "",
        new_name: str = "",
    ) -> float:
        sample = f"{old_name} {new_name}\n{_sample_text(old_doc)}\n{_sample_text(new_doc)}"
        if not sample.strip():
            return 0.0
        strong = sum(1 for kw in _MANUAL_STRONG_KWS if kw in sample)
        med = sum(1 for kw in _MANUAL_MEDIUM_KWS if kw in sample)
        contract_hits = sum(1 for kw in _CONTRACT_ONLY_KWS if kw in sample)
        title_hit = 1 if ("产品说明书" in sample or "说明书" in f"{old_name} {new_name}") else 0
        score = 0.25 * title_hit + 0.18 * strong + 0.08 * med - 0.30 * contract_hits
        return round(max(0.0, min(1.0, score)), 4)

    def extract_document_identity(
        self,
        old_doc: dict[str, Any],
        new_doc: dict[str, Any],
        old_name: str = "",
        new_name: str = "",
    ) -> DocumentIdentity:
        old_pages = _doc_text_pages(old_doc)
        new_pages = _doc_text_pages(new_doc)
        new_full = "\n".join(txt for _p, txt in new_pages)
        old_full = "\n".join(txt for _p, txt in old_pages)
        combined = f"{new_name}\n{new_full}\n{old_name}\n{old_full}"

        issuer_code = _issuer_code_from_text(new_full or old_full)
        code_m = _PRODUCT_CODE_RE.search(f"{new_name} {old_name} {new_full[:1200]}")
        product_code = code_m.group(1) if code_m else "PM"

        title_val, _ = _find_snippet(new_pages, _TITLE_BOOK_RE)
        if not title_val:
            title_val, _ = _find_snippet(old_pages, _TITLE_BOOK_RE)
        if not title_val:
            title_val = Path(new_name or old_name or "product_manual").stem

        ver_m = _VERSION_RE.search(f"{title_val} {new_name} {new_full[:1200]}")
        version_tag = (
            next((g for g in ver_m.groups() if g), ver_m.group(0))
            if ver_m
            else "V1"
        )
        eff_val, _ = _find_snippet(new_pages, _EFFECTIVE_DATE_RE)
        document_key = f"{issuer_code}:{product_code}:{normalize_text(version_tag) or 'V1'}"
        secondary = {
            k: v
            for k, v in (
                ("productName", title_val),
                ("effectiveDate", eff_val),
            )
            if v
        }
        return DocumentIdentity(
            document_type=self.policy_id,
            document_key=document_key,
            policy_no="",
            display_title=title_val,
            issuer_code=issuer_code,
            product_code=product_code,
            version_tag=version_tag,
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
        del policy_no
        specs: list[tuple[str, str, re.Pattern[str], bool]] = [
            ("InsurerName", "公司主体名称", INSURER_ENTITY_RE, False),
            ("ProductName", "产品说明书名称", _TITLE_BOOK_RE, False),
            ("ClauseReference", "对应条款名称", _CLAUSE_BOOK_RE, False),
            ("EligibilityCondition", "投保条件与计算假设", _ASSUMPTION_RE, True),
            ("BenefitScope", "保险责任", _COVERAGE_RE, True),
            ("Exclusions", "责任免除", _EXCLUSION_RE, True),
            ("PayoutFormula", "给付比例与公式", _PAYOUT_RE, True),
            ("DisclaimerNote", "风险提示与免责声明", _REGULATORY_RE, True),
            ("VersionOrFiling", "产品版本号或备案标识", _VERSION_RE, False),
        ]
        checks: list[dict[str, Any]] = []
        meta: dict[str, str] = {}

        old_unwrapped = _unwrap_manual_pages(old_page_texts)
        new_unwrapped = _unwrap_manual_pages(new_page_texts)

        multi_clause_fields = {"EligibilityCondition", "BenefitScope", "Exclusions", "PayoutFormula"}
        _section_headers = {
            "BenefitScope": re.compile(r"(?:【\s*保险责任\s*】|^\s*[➢•·\-]?\s*保险责任\s*$)", re.M),
            "Exclusions": re.compile(r"(?:【\s*责任免除\s*】|^\s*[➢•·\-]?\s*责任免除\s*$)", re.M),
            "EligibilityCondition": re.compile(r"(?:【\s*投保须知\s*】|^\s*[➢•·\-]?\s*投保条件)", re.M),
            "PayoutFormula": _PAYOUT_STRONG_RE,
        }
        _section_stop_re = re.compile(r"^\s*(?:【[^】]{2,12}】|[➢•·]\s*(?:保险责任|责任免除|犹豫期|退保|利益演示|投保须知|产品基本特征))")

        def _collect_multi_evidence(
            unwrapped: list[tuple[int, list[str]]],
            field_key: str,
            pat: re.Pattern[str],
        ) -> list[tuple[int, str]]:
            out: list[tuple[int, str]] = []
            seen_norms: set[str] = set()
            in_section = False
            sec_re = _section_headers.get(field_key)
            for pno, lines in unwrapped:
                for line in lines:
                    s = line.strip()
                    if not s:
                        continue
                    if sec_re is not None and sec_re.search(s):
                        in_section = True
                    elif in_section and _section_stop_re.match(s):
                        in_section = False
                    if in_section or pat.search(s):
                        nm = normalize_text(s)
                        if len(nm) >= 4 and nm not in seen_norms:
                            seen_norms.add(nm)
                            out.append((pno, s[:160]))
                            if len(out) >= 40:
                                return out
            return out

        for field_key, field_label, pattern, capture_line in specs:
            if field_key == "DisclaimerNote":
                old_val, old_page = _find_sentence_snippet(old_unwrapped, pattern)
                new_val, new_page = _find_sentence_snippet(new_unwrapped, pattern)
            elif field_key == "PayoutFormula":
                old_val, old_page = _find_snippet(
                    old_page_texts,
                    _PAYOUT_STRONG_RE,
                    capture_line=capture_line,
                    unwrapped_pages=old_unwrapped,
                )
                new_val, new_page = _find_snippet(
                    new_page_texts,
                    _PAYOUT_STRONG_RE,
                    capture_line=capture_line,
                    unwrapped_pages=new_unwrapped,
                )
                if not old_val and not new_val:
                    old_val, old_page = _find_snippet(
                        old_page_texts,
                        pattern,
                        capture_line=capture_line,
                        unwrapped_pages=old_unwrapped,
                    )
                    new_val, new_page = _find_snippet(
                        new_page_texts,
                        pattern,
                        capture_line=capture_line,
                        unwrapped_pages=new_unwrapped,
                    )
            else:
                old_val, old_page = _find_snippet(
                    old_page_texts,
                    pattern,
                    capture_line=capture_line,
                    unwrapped_pages=old_unwrapped,
                )
                new_val, new_page = _find_snippet(
                    new_page_texts,
                    pattern,
                    capture_line=capture_line,
                    unwrapped_pages=new_unwrapped,
                )
            if field_key == "ProductName" and not old_val and not new_val:
                old_val, old_page = _find_snippet(
                    old_page_texts, _MANUAL_HEADING_RE, capture_line=False, unwrapped_pages=old_unwrapped
                )
                new_val, new_page = _find_snippet(
                    new_page_texts, _MANUAL_HEADING_RE, capture_line=False, unwrapped_pages=new_unwrapped
                )
            if field_key == "ClauseReference" and not old_val and not new_val:
                old_val, old_page = _find_snippet(
                    old_page_texts, _TITLE_BOOK_RE, capture_line=False, unwrapped_pages=old_unwrapped
                )
                new_val, new_page = _find_snippet(
                    new_page_texts, _TITLE_BOOK_RE, capture_line=False, unwrapped_pages=new_unwrapped
                )
            if field_key == "ProductName":
                meta["productName"] = new_val or old_val
            elif field_key == "InsurerName":
                meta["insurerName"] = new_val or old_val

            old_ev_list: list[tuple[int, str]] = []
            new_ev_list: list[tuple[int, str]] = []
            multi_mismatch_old = ""
            multi_mismatch_new = ""
            if field_key in multi_clause_fields:
                old_ev_list = _collect_multi_evidence(old_unwrapped, field_key, pattern)
                new_ev_list = _collect_multi_evidence(new_unwrapped, field_key, pattern)
                old_norm_set = {normalize_text(txt) for _p, txt in old_ev_list}
                new_norm_set = {normalize_text(txt) for _p, txt in new_ev_list}
                only_old = [txt for _p, txt in old_ev_list if normalize_text(txt) not in new_norm_set]
                only_new = [txt for _p, txt in new_ev_list if normalize_text(txt) not in old_norm_set]
                if only_old or only_new:
                    multi_mismatch_old = only_old[0] if only_old else ""
                    multi_mismatch_new = only_new[0] if only_new else ""

            if not old_val and not new_val and not old_ev_list and not new_ev_list:
                if allow_both_absent_match:
                    status = "MATCH"
                    note = "新旧产品说明书均未载明该条目"
                else:
                    status = "XML_ONLY"
                    note = "新旧产品说明书均未抽取到该特征词"
            elif (
                normalize_text(old_val) == normalize_text(new_val)
                and not multi_mismatch_old
                and not multi_mismatch_new
            ):
                status = "MATCH"
                if old_ev_list:
                    note = f"新旧产品说明书该要素全部 {len(old_ev_list)} 条关联条款证据一致"
                else:
                    note = "新旧产品说明书该要素一致"
            elif normalize_text(old_val) == normalize_text(new_val) and (multi_mismatch_old or multi_mismatch_new):
                status = "NEW_PLATFORM_ERR"
                note = (
                    f"首条一致，但后续关联条款存在差异"
                    f"（旧版：{multi_mismatch_old[:50] or '无'} vs 新版：{multi_mismatch_new[:50] or '无'}）"
                )
            elif old_val and not new_val:
                status = "NEW_PLATFORM_ERR"
                note = f"新版未检出（旧版：{old_val}）"
            elif not old_val and new_val:
                status = "OLD_PLATFORM_DIFF"
                note = f"旧版未检出（新版：{new_val}）"
            else:
                status = "NEW_PLATFORM_ERR"
                note = f"旧版({old_val}) 与新版({new_val}) 不一致"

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
                    "evidenceCountOld": len(old_ev_list) if old_ev_list else (1 if old_val else 0),
                    "evidenceCountNew": len(new_ev_list) if new_ev_list else (1 if new_val else 0),
                }
            )

        # BenefitTableSummary row — honest multi-table check (NEVER hardcode MATCH when logical_tables is empty!)
        lt_list = list(logical_tables or [])
        lt_count = len(lt_list)
        old_full_text = "\n".join(txt for _p, txt in old_page_texts)
        new_full_text = "\n".join(txt for _p, txt in new_page_texts)
        _table_mention_re = re.compile(r"(?:利益演示|现金价值|给付比例|演示表|如下表)")
        old_mentions_tbl = bool(_table_mention_re.search(old_full_text))
        new_mentions_tbl = bool(_table_mention_re.search(new_full_text))
        if lt_count > 0:
            rows_old = sum(int(t.get("rowsOld") or 0) for t in lt_list)
            rows_new = sum(int(t.get("rowsNew") or 0) for t in lt_list)
            table_diffs = sum(int(t.get("diffCount") or 0) for t in lt_list)
            old_t_page = int((lt_list[0].get("oldPages") or [1])[0])
            new_t_page = int((lt_list[0].get("newPages") or [1])[0])
            old_t_val = f"{lt_count} 张逻辑表（共 {rows_old} 行）"
            new_t_val = f"{lt_count} 张逻辑表（共 {rows_new} 行）"
            if table_diffs > 0 or rows_old != rows_new:
                t_status = "NEW_PLATFORM_ERR"
                t_note = f"利益演示/给付表核验检出 {table_diffs} 处单元格或行差异（旧版 {rows_old} 行 vs 新版 {rows_new} 行）"
            else:
                t_status = "MATCH"
                t_note = f"{lt_count} 张逻辑表（含跨页拼接表）共 {rows_old} 行逐格核验一致"
        elif old_mentions_tbl or new_mentions_tbl:
            old_t_page = 1
            new_t_page = 1
            old_t_val = "提及表格但未提取到逻辑表" if old_mentions_tbl else "未提及表格"
            new_t_val = "提及表格但未提取到逻辑表" if new_mentions_tbl else "未提及表格"
            t_status = "NEW_PLATFORM_ERR" if old_mentions_tbl and not new_mentions_tbl else (
                "OLD_PLATFORM_DIFF" if new_mentions_tbl and not old_mentions_tbl else "XML_ONLY"
            )
            t_note = "正文提及利益演示/给付表但逻辑表列表为空，无法确认表格一致（Fail-Closed）"
        else:
            old_t_page = 1
            new_t_page = 1
            old_t_val = "不适用（无表格）"
            new_t_val = "不适用（无表格）"
            t_status = "MATCH" if allow_both_absent_match else "XML_ONLY"
            t_note = "新旧产品说明书均未检出表格及利益演示表特征"

        checks.append(
            {
                "fieldKey": "BenefitTableSummary",
                "fieldLabel": "利益演示表结构核验",
                "xmlValue": "",
                "oldPdfValue": old_t_val,
                "newPdfValue": new_t_val,
                "oldPage": old_t_page,
                "newPage": new_t_page,
                "status": t_status,
                "note": t_note,
            }
        )
        return checks, meta

    def adjust_diff_risk(
        self,
        diff: dict[str, Any],
        context: PolicyDiffContext,
    ) -> dict[str, Any] | None:
        del context
        dtype = str(diff.get("diffType") or "")
        ev = copy.deepcopy(diff.get("evidence") or {})
        ev_kind = str(ev.get("kind") or "")
        method = str(diff.get("method") or "")
        orig_risk = str(diff.get("risk") or "medium")

        if (dtype == "pdf_object" and ev_kind == "metadata") or method == "pymupdf-object-metadata":
            ev.setdefault("originalRisk", orig_risk)
            ev["informational"] = True
            ev["policyCategory"] = "manual_pdf_metadata"
            ev["policyRiskReason"] = "产品说明书 PDF 元数据变更仅保留审计记录，不作为侧边差异项阻断"
            return {"risk": "low", "needsReview": False, "evidence": ev}

        if (dtype == "page_structure" and ev_kind == "page_geometry") or method == "pymupdf-object-geometry":
            ev.setdefault("originalRisk", orig_risk)
            ev["informational"] = True
            ev["policyCategory"] = "manual_page_geometry"
            ev["policyRiskReason"] = "产品说明书 PDF 页面结构（尺寸）变更仅保留审计记录，不作为侧边差异项阻断"
            return {"risk": "low", "needsReview": False, "evidence": ev}

        if dtype not in {"text", "business_content", "numeric", "table_data"}:
            return None

        old_text = str(diff.get("oldText") or "")
        new_text = str(diff.get("newText") or "")
        old_norm = normalize_text(old_text)
        new_norm = normalize_text(new_text)
        changed_spans = list(ev.get("changedSpans") or [])
        if not changed_spans and dtype in {"text", "business_content", "numeric"}:
            changed_spans = extract_changed_spans(old_text, new_text)

        changed_joined = " ".join(
            f"{s.get('old', '')} {s.get('new', '')}".strip() for s in changed_spans
        )
        full_joined = f"{old_text} {new_text}"

        # 1) High-risk protected categories (NEVER downgraded)
        if dtype == "table_data":
            ev.setdefault("originalRisk", orig_risk)
            ev["policyCategory"] = "payout_or_benefit_table"
            ev["policyRiskReason"] = "产品说明书给付/利益演示表数据变更维持高风险"
            return {"risk": "high", "needsReview": True, "evidence": ev}

        insurer_overlap = any(
            _spans_overlap_pattern(old_norm, s.get("oldSpan"), INSURER_ENTITY_RE)
            or _spans_overlap_pattern(new_norm, s.get("newSpan"), INSURER_ENTITY_RE)
            for s in changed_spans
        )
        if (
            insurer_overlap
            or INSURER_ENTITY_RE.search(changed_joined)
            or any(kw in str(ev.get("reasons") or []) for kw in ("insurer_entity_change",))
        ):
            ev.setdefault("originalRisk", orig_risk)
            ev["policyCategory"] = "insurer_entity"
            ev["policyRiskReason"] = "公司主体名称变更强制维持高风险"
            return {"risk": "high", "needsReview": True, "evidence": ev}

        title_overlap = any(
            _spans_overlap_pattern(old_norm, s.get("oldSpan"), _TITLE_BOOK_RE)
            or _spans_overlap_pattern(new_norm, s.get("newSpan"), _TITLE_BOOK_RE)
            for s in changed_spans
        )
        if _TITLE_BOOK_RE.search(full_joined) and (
            title_overlap
            or "quoted_title_change" in (ev.get("reasons") or [])
            or _TITLE_BOOK_RE.search(changed_joined)
            or any(
                s
                for s in changed_spans
                if any(kw in f"{old_text}{new_text}" for kw in ("条款", "说明书", "终身寿险", "年金保险", "疾病保险"))
            )
        ):
            ev.setdefault("originalRisk", orig_risk)
            ev["policyCategory"] = "formal_clause_title"
            ev["policyRiskReason"] = "条款或产品正式名称变更强制维持高风险"
            return {"risk": "high", "needsReview": True, "evidence": ev}

        # 2) Pure pagination footer downgrade (Decision 4) — require every non-empty side be a footer
        old_nonempty = bool(old_text.strip())
        new_nonempty = bool(new_text.strip())
        if (
            (old_nonempty or new_nonempty)
            and (not old_nonempty or is_page_footer(old_text))
            and (not new_nonempty or is_page_footer(new_text))
        ):
            ev.setdefault("originalRisk", orig_risk)
            ev["policyCategory"] = "pagination_footer"
            ev["policyRiskReason"] = "纯页码重编/删除降级为低风险提示并保留审计证据"
            ev["informational"] = True
            return {"risk": "low", "needsReview": False, "evidence": ev}

        # 3) Pure fictional demo persona name downgrade (Decision 4) before surrounding prose match
        if _looks_pure_demo_persona_change(old_text, new_text, changed_spans):
            ev.setdefault("originalRisk", orig_risk)
            ev["policyCategory"] = "demo_persona_name"
            ev["policyRiskReason"] = "纯示范案例虚构姓名变更按产品说明书策略降级为 Low / Informational"
            ev["informational"] = True
            return {"risk": "low", "needsReview": False, "evidence": ev}

        if _EXCLUSION_RE.search(full_joined) or _COVERAGE_RE.search(full_joined):
            ev.setdefault("originalRisk", orig_risk)
            ev["policyCategory"] = "coverage_or_exclusion"
            ev["policyRiskReason"] = "保险责任或责任免除条款变更强制维持高风险"
            return {"risk": "high", "needsReview": True, "evidence": ev}

        version_overlap = any(
            _spans_overlap_pattern(old_norm, s.get("oldSpan"), _VERSION_RE)
            or _spans_overlap_pattern(new_norm, s.get("newSpan"), _VERSION_RE)
            for s in changed_spans
        ) or bool(_VERSION_RE.search(changed_joined))

        if _REGULATORY_RE.search(full_joined) or dtype == "numeric" or (
            changed_spans and any(any(ch.isdigit() for ch in f"{s.get('old','')}{s.get('new','')}") for s in changed_spans)
        ):
            # Check pure version tag change (`V1.0` -> `V2.0`, `第1版` -> `第2版`) without benefit/money numbers
            if version_overlap and not _PAYOUT_RE.search(changed_joined) and not _ASSUMPTION_RE.search(changed_joined):
                ev.setdefault("originalRisk", orig_risk)
                ev["policyCategory"] = "product_version"
                ev["policyRiskReason"] = "产品版本号变更至少保留中风险复核"
                target_risk = "high" if orig_risk == "high" else "medium"
                return {"risk": target_risk, "needsReview": True, "evidence": ev}

            ev.setdefault("originalRisk", orig_risk)
            ev["policyCategory"] = "regulatory_or_assumption_or_numeric"
            ev["policyRiskReason"] = "投保条件、给付公式/数值、生效日期或正式免责声明变更维持高风险"
            return {"risk": "high", "needsReview": True, "evidence": ev}

        if _ASSUMPTION_RE.search(changed_joined) or _PAYOUT_RE.search(changed_joined):
            ev.setdefault("originalRisk", orig_risk)
            ev["policyCategory"] = "eligibility_or_assumption"
            ev["policyRiskReason"] = "投保条件或计算假设变更强制维持高风险"
            return {"risk": "high", "needsReview": True, "evidence": ev}

        # 4) Product version tag change (without other high triggers) -> at least medium
        if _VERSION_RE.search(changed_joined) or _VERSION_RE.search(full_joined):
            ev.setdefault("originalRisk", orig_risk)
            ev["policyCategory"] = "product_version"
            ev["policyRiskReason"] = "产品版本号变更至少保持 medium 风险"
            target_risk = "high" if orig_risk == "high" else "medium"
            return {"risk": target_risk, "needsReview": True, "evidence": ev}

        return None

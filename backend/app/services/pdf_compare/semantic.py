from __future__ import annotations

import json
import logging
import re
from typing import Any, Protocol

from app.services.pdf_compare.normalize import (
    are_semantically_equivalent_text,
    is_margin_sidebar_text,
    is_outer_margin_ribbon,
    normalize_text,
    tokens_differ,
)

logger = logging.getLogger(__name__)

_NUM_TOKEN = re.compile(r"(?<!\d)\d+(?:,\d{3})*(?:\.\d+)?(?!\d)")
_NEGATION_MARKERS = (
    "不承担",
    "不给付",
    "不予",
    "不负责",
    "不得",
    "不应",
    "未承担",
    "免责",
)


def _has_protected_semantic_change(old_text: str, new_text: str) -> bool:
    """Block semantic folding when polarity, numbers, or identifiers actually changed."""
    old = old_text or ""
    new = new_text or ""
    if _NUM_TOKEN.findall(old) != _NUM_TOKEN.findall(new):
        return True
    for marker in _NEGATION_MARKERS:
        if (marker in old) != (marker in new):
            return True
    # "不X" dropped or inserted next to a responsibility verb, e.g. 不承担 -> 承担
    old_polarity = len(re.findall(r"不(?=承担|给付|予赔|负责|赔偿)", old))
    new_polarity = len(re.findall(r"不(?=承担|给付|予赔|负责|赔偿)", new))
    return old_polarity != new_polarity


_PROTECTED_TYPES = {"numeric", "table_data", "qr", "page_structure"}
_RELOCATABLE_KV_RE = re.compile(r"^\s*([\u4e00-\u9fff]{2,10})\s*[：:]\s*([^\s，。；;]{1,24})\s*$")
_OCR_PUNCT_ONLY_STRIP_RE = re.compile(r"[^\u4e00-\u9fffA-Za-z0-9]+")
_TINY_ASCII_RE = re.compile(r"^[A-Za-z]{1,4}$")


class SemanticVerifier(Protocol):
    name: str

    def verify_diff(self, diff: dict[str, Any]) -> dict[str, Any]:
        ...


def apply_calibrated_confidence(
    diffs: list[dict[str, Any]],
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
) -> None:
    """
    P0-4 独立检测置信度与对齐可信度拆解：
    - detectionConfidence 仅衡量检测器本身与底层文本/视觉证据质量，诚实标注 heuristic_uncalibrated；
    - alignmentConfidence 独立记录页面与区域对齐可靠度，禁止再用 0.45/0.30/0.25 单一标量混合覆写。
    """
    old_map = {int(p["pageNumber"]): p for p in old_pages}
    new_map = {int(p["pageNumber"]): p for p in new_pages}
    pair_info_map: dict[tuple[int | None, int | None], dict[str, Any]] = {}
    old_only_map: dict[int, dict[str, Any]] = {}
    new_only_map: dict[int, dict[str, Any]] = {}

    for pair in pairs:
        op = pair.get("oldPage")
        np_no = pair.get("newPage")
        raw_score = pair.get("score")
        rel = str(pair.get("relation") or "uncertain")
        conf = bool(pair.get("confident"))
        if raw_score is not None:
            sc = float(raw_score)
        elif rel == "one_to_one" and conf:
            sc = 0.92
        elif rel in {"split_candidate", "merge_candidate", "nm_reflow_group"}:
            sc = 0.55
        else:
            sc = 0.30
        if rel in {"split_candidate", "merge_candidate", "nm_reflow_group"}:
            sc = min(sc, 0.55)
        elif rel in {"uncertain", "unreadable"} or (rel == "one_to_one" and not conf):
            sc = min(sc, 0.45)

        info = {
            "score": sc,
            "relation": rel,
            "confident": conf,
            "reason": str(pair.get("reason") or ""),
        }
        old_list = [int(p) for p in (pair.get("oldPages") or ([op] if op is not None else []))]
        new_list = [int(p) for p in (pair.get("newPages") or ([np_no] if np_no is not None else []))]
        for o_i in old_list:
            old_only_map.setdefault(o_i, info)
            for n_i in new_list:
                pair_info_map[(o_i, n_i)] = info
        for n_i in new_list:
            new_only_map.setdefault(n_i, info)
        if not old_list and new_list:
            for n_i in new_list:
                pair_info_map[(None, n_i)] = info
        if old_list and not new_list:
            for o_i in old_list:
                pair_info_map[(o_i, None)] = info
        if (op is not None or np_no is not None) and (op, np_no) not in pair_info_map:
            pair_info_map[(op, np_no)] = info

    for diff in diffs:
        old_p = old_map.get(diff.get("oldPage")) if diff.get("oldPage") else None
        new_p = new_map.get(diff.get("newPage")) if diff.get("newPage") else None
        ev = diff.setdefault("evidence", {})

        # 维度 1：独立检测质量（提取完整性 + 视觉/信号互证）
        q_extract = 1.0
        extraction_source = "native_text"
        for page in (old_p, new_p):
            if not page:
                continue
            if page.get("garbledNativeText") and not page.get("textExtractable"):
                q_extract = min(q_extract, 0.55)
                extraction_source = "garbled_cmap"
            elif page.get("ocrError"):
                q_extract = min(q_extract, 0.65)
                extraction_source = "ocr_error"
            elif page.get("ocrBlocks"):
                scores = [float(u.get("score") or 0.8) for u in page.get("ocrBlocks") or []]
                avg_ocr = sum(scores) / len(scores) if scores else 0.82
                q_extract = min(q_extract, max(0.55, min(0.95, avg_ocr)))
                extraction_source = "ocr"
        if ev.get("kind") == "undecodable_image_pair":
            q_extract = min(q_extract, 0.50)
            extraction_source = "undecodable_image"

        if "visualCorroboration" in ev:
            q_corrob = max(0.35, min(1.0, float(ev["visualCorroboration"])))
        elif diff.get("method") == "opencv-visual":
            q_corrob = 0.96
        elif diff.get("diffType") == "pdf_object":
            q_corrob = 0.98
        else:
            q_corrob = 0.90

        det_score = round(min(0.99, max(0.35, 0.55 * q_extract + 0.45 * q_corrob)), 2)
        det_bucket = "high" if det_score >= 0.85 else ("medium" if det_score >= 0.70 else "low")
        diff["confidence"] = det_score
        diff["detectionConfidence"] = {
            "score": det_score,
            "bucket": det_bucket,
            "calibrationStatus": "heuristic_uncalibrated",
            "extractionQuality": round(q_extract, 3),
            "visualCorroboration": round(q_corrob, 3),
            "source": str(diff.get("method") or "unknown"),
            "extractionSource": extraction_source,
        }

        # 维度 2：独立页面与区域对齐可信度（严禁拆分页索引漏查后误赋 pageConfident=True）
        op_no = diff.get("oldPage")
        np_no = diff.get("newPage")
        pinfo = pair_info_map.get((op_no, np_no))
        if pinfo is None and op_no is not None and np_no is None:
            pinfo = old_only_map.get(int(op_no))
        elif pinfo is None and np_no is not None and op_no is None:
            pinfo = new_only_map.get(int(np_no))

        if op_no is None and np_no is None:
            raw_align = 1.0
            page_rel = "document_level"
            page_conf = True
            pair_reason = "document_level_object_audit"
        elif pinfo is not None:
            raw_align = float(pinfo["score"])
            page_rel = str(pinfo["relation"])
            page_conf = bool(pinfo["confident"]) and page_rel == "one_to_one"
            pair_reason = str(pinfo.get("reason") or page_rel)
        else:
            # Fail-Closed: unpaired / cross-boundary fallback never pretends to be confident
            raw_align = 0.45
            page_rel = "unpaired_or_structural"
            page_conf = False
            pair_reason = "no_confident_page_pair_found"

        q_align = max(0.20, min(1.0, raw_align))
        if ev.get("kind") in {"missing_table", "added_table", "missing_image", "added_image"}:
            q_align = min(q_align, 0.90)
        region_aligned = bool(
            (page_conf and page_rel == "one_to_one")
            or (op_no is None and np_no is None)
        )
        diff["alignmentConfidence"] = {
            "pageMatchScore": round(q_align, 3),
            "pageRelation": page_rel,
            "pageConfident": page_conf,
            "regionAligned": region_aligned,
            "pairReason": pair_reason[:200],
        }

        # 保留兼容键位并明确标注 heuristic_uncalibrated
        ev["confidenceFactors"] = {
            "extractionQuality": round(q_extract, 3),
            "alignmentQuality": round(q_align, 3),
            "visualCorroboration": round(q_corrob, 3),
            "calibrationBucket": det_bucket,
            "calibrationStatus": "heuristic_uncalibrated",
        }


def build_summary_reliability_scores(
    diffs: list[dict[str, Any]],
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
    coverage: dict[str, Any],
    uninspected_regions: list[dict[str, Any]] | None = None,
    *,
    inspection_ledger: Any | None = None,
    pass_eligible: bool | None = None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """产出文档级相互独立的 Detection Confidence、Alignment Confidence 与 Coverage Completeness。"""
    from app.services.pdf_compare.coverage_contract import (
        ChannelReceipt,
        InspectionLedger,
        TEN_CHANNELS,
        deduplicate_uninspected_regions,
    )
    from app.services.pdf_compare.verdict_contract import is_coverage_complete_for_pass

    det_scores = [
        float((d.get("detectionConfidence") or {}).get("score") or d.get("confidence") or 0.0)
        for d in diffs
        if isinstance(d, dict)
    ]
    if det_scores:
        det_mean = round(sum(det_scores) / len(det_scores), 3)
        det_min = round(min(det_scores), 3)
    else:
        det_mean = 1.0
        det_min = 1.0
    detection_summary = {
        "meanScore": det_mean,
        "minScore": det_min,
        "calibrationStatus": "heuristic_uncalibrated",
        "diffCount": len(det_scores),
    }

    total_pairs = max(1, len(pairs))
    confident_pairs = sum(1 for p in pairs if p.get("relation") == "one_to_one" and p.get("confident"))
    uncertain_pairs = sum(1 for p in pairs if p.get("relation") in {"uncertain", "unreadable"})
    weighted_sum = 0.0
    total_span = 0
    confident_old_pages: set[int] = set()
    confident_new_pages: set[int] = set()
    for p in pairs:
        rel = str(p.get("relation") or "uncertain")
        conf = bool(p.get("confident"))
        raw_sc = float(p.get("score") or (1.0 if (rel == "one_to_one" and conf) else 0.0))
        if rel == "one_to_one" and conf:
            eff_sc = raw_sc
            if p.get("oldPage") is not None:
                confident_old_pages.add(int(p["oldPage"]))
            if p.get("newPage") is not None:
                confident_new_pages.add(int(p["newPage"]))
        elif rel in {"split_candidate", "merge_candidate", "nm_reflow_group"}:
            eff_sc = min(raw_sc, 0.55)
        elif rel in {"uncertain", "unreadable"} or rel == "one_to_one":
            eff_sc = min(raw_sc, 0.30)
        else:
            eff_sc = raw_sc
        span = max(
            1,
            len(p.get("oldPages") or ([p["oldPage"]] if p.get("oldPage") is not None else [])),
            len(p.get("newPages") or ([p["newPage"]] if p.get("newPage") is not None else [])),
        )
        weighted_sum += eff_sc * span
        total_span += span

    total_page_slots = max(1, len(old_pages) + len(new_pages))
    confident_page_ratio = round(
        (len(confident_old_pages) + len(confident_new_pages)) / float(total_page_slots),
        4,
    )
    alignment_summary = {
        "score": round(weighted_sum / float(total_span), 4) if total_span > 0 else 1.0,
        "confidentPairRatio": round(confident_pairs / total_pairs, 4),
        "confidentPageRatio": confident_page_ratio if (old_pages or new_pages) else 1.0,
        "confidentPairs": confident_pairs,
        "uncertainPairs": uncertain_pairs,
        "totalPairs": len(pairs),
        "scoreBasis": "page_span_weighted_relation_capped",
    }

    deduped_uninsp = deduplicate_uninspected_regions(list(uninspected_regions or []))
    eff_pass_eligible = (
        bool(pass_eligible)
        if pass_eligible is not None
        else is_coverage_complete_for_pass(coverage, deduped_uninsp)
    )
    if inspection_ledger is not None:
        coverage_summary = inspection_ledger.build_contract_report(
            uninspected_regions=deduped_uninsp,
            pass_eligible=eff_pass_eligible,
        )
    else:
        fallback_ledger = InspectionLedger()
        for ch in TEN_CHANNELS:
            st = str(coverage.get(ch) or ("not_present" if ch == "stamps" else "not_run"))
            ch_uninsp = [r for r in deduped_uninsp if str(r.get("module") or "") == ch and r.get("reason") != "small_uncovered_image_no_ocr"]
            rec = ChannelReceipt(channel=ch, legacy_hint=st)
            if st in {"not_present", "not_needed"}:
                rec.not_applicable_confirmed = True
            elif st == "verified" and not ch_uninsp:
                rec.total_units = 1
                rec.verified_consistent_units = 1
            elif st == "partial_gm":
                rec.total_units = 1
                rec.partial_units = 1
            elif st in {"partially_verified", "partial", "degraded"} or (st == "verified" and ch_uninsp):
                rec.total_units = max(2, len(ch_uninsp) + 1)
                rec.partial_units = 1
                rec.not_executed_units = max(1, len(ch_uninsp))
            elif st == "skipped_by_mode":
                rec.total_units = max(1, len(ch_uninsp))
                rec.not_executed_units = rec.total_units
            elif st in {"failed", "not_run", "not_implemented"}:
                rec.total_units = max(1, len(ch_uninsp))
                rec.failed_units = rec.total_units
            fallback_ledger.set_receipt(rec)
        coverage_summary = fallback_ledger.build_contract_report(
            uninspected_regions=deduped_uninsp,
            pass_eligible=eff_pass_eligible,
        )
    return detection_summary, alignment_summary, coverage_summary


def _numbers_grounded(explanation: str, old_text: str, new_text: str, diff: dict[str, Any]) -> bool:
    exp_nums = {tok.replace(",", "") for tok in _NUM_TOKEN.findall(explanation or "")}
    if not exp_nums:
        return True
    allowed = {
        tok.replace(",", "")
        for tok in _NUM_TOKEN.findall(f"{old_text} {new_text}")
    }
    for key in ("oldPage", "newPage"):
        if diff.get(key) is not None:
            allowed.add(str(int(diff[key])))
    return exp_nums.issubset(allowed)


def run_semantic_verification(
    diffs: list[dict[str, Any]],
    verifier: SemanticVerifier | None = None,
    *,
    max_calls: int = 6,
) -> None:
    """Optionally attach grounded semanticOverlay without mutating deterministic facts."""
    if verifier is None:
        return
    engine = verifier
    calls = 0
    for diff in diffs:
        if calls >= max_calls:
            break
        if diff.get("diffType") not in {"text", "business_content", "graphic"}:
            continue
        old_text = str(diff.get("oldText") or "")
        new_text = str(diff.get("newText") or "")
        if diff.get("diffType") in _PROTECTED_TYPES or tokens_differ(old_text, new_text):
            continue
        if _has_protected_semantic_change(old_text, new_text):
            continue
        calls += 1
        try:
            verdict_data = engine.verify_diff(diff) or {}
        except Exception as exc:  # noqa: BLE001
            logger.warning("semantic overlay skipped for page diff: %s", exc)
            continue
        if not isinstance(verdict_data, dict) or not verdict_data:
            continue
        judgment = str(verdict_data.get("judgment") or "uncertain")
        if judgment not in {"substantive_diff", "equivalent_phrasing", "chart_value_diff", "uncertain"}:
            judgment = "uncertain"
        explanation = str(verdict_data.get("explanation") or "")[:500]
        grounded = _numbers_grounded(explanation, old_text, new_text, diff)
        diff["semanticOverlay"] = {
            "model": getattr(engine, "name", "semantic-verifier"),
            "judgment": judgment,
            "explanation": explanation,
            "groundedEvidenceVerified": grounded,
        }
        # Asymmetric guardrail: never suppress or clear critical/ungrounded diffs.
        if (
            judgment == "equivalent_phrasing"
            and grounded
            and diff.get("diffType") not in _PROTECTED_TYPES
            and not tokens_differ(old_text, new_text)
        ):
            ev = diff.setdefault("evidence", {})
            ev["suggestedEquivalent"] = True


def _has_nearby_field_pair(
    pages: dict[int, dict[str, Any]], center_page: int | None, label: str, value: str
) -> bool:
    if center_page is None:
        return False
    for pno in range(max(1, int(center_page) - 1), int(center_page) + 2):
        page = pages.get(pno) or {}
        source = str(page.get("lineText") or page.get("rawText") or page.get("normText") or "")
        for line in source.splitlines():
            match = _RELOCATABLE_KV_RE.fullmatch(line)
            if match and normalize_text(match.group(1)) == label and normalize_text(match.group(2)) == value:
                return True
    return False


def refine_semantic_diffs(
    diffs: list[dict[str, Any]],
    old_pages: list[dict[str, Any]],
    new_pages: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Deterministic post-diff semantic refinement:
    1. Drop pure format/checkbox/nonchar semantically equivalent text replacements.
    2. Downgrade vertical margin sidebar chrome noise to informational low risk.
    3. Detect cross-page relocated identical business KV fields (e.g. 交费频率：年交 moving from P5 to P6)
       and reclassify them as low-risk informational layout relocations instead of false missing fields.
    """
    old_map = {int(p["pageNumber"]): p for p in old_pages}
    new_map = {int(p["pageNumber"]): p for p in new_pages}
    refined: list[dict[str, Any]] = []

    def _page_size(page_map: dict[int, dict[str, Any]], pno: int | None) -> tuple[float, float] | None:
        if pno is None or int(pno) not in page_map:
            return None
        pg = page_map[int(pno)]
        return (float(pg.get("width") or 0.0), float(pg.get("height") or 0.0))

    def _pdf_bbox(box: dict[str, float] | None) -> list[float] | None:
        return [box[key] for key in ("x0", "y0", "x1", "y1")] if box else None

    def _edit_dist_le_1(a: str, b: str) -> bool:
        if a == b:
            return True
        if abs(len(a) - len(b)) > 1:
            return False
        if len(a) == len(b):
            return sum(1 for x, y in zip(a, b) if x != y) <= 1
        short, long = (a, b) if len(a) < len(b) else (b, a)
        i = j = diff_cnt = 0
        while i < len(short) and j < len(long):
            if short[i] == long[j]:
                i += 1
                j += 1
            else:
                diff_cnt += 1
                if diff_cnt > 1:
                    return False
                j += 1
        return True

    for diff in diffs:
        diff_type = str(diff.get("diffType") or "")
        old_text = str(diff.get("oldText") or "")
        new_text = str(diff.get("newText") or "")
        ev = diff.get("evidence") or {}

        if diff_type == "layout" and ev.get("kind") == "position":
            old_sz = _page_size(old_map, diff.get("oldPage"))
            new_sz = _page_size(new_map, diff.get("newPage"))
            if (old_text and is_outer_margin_ribbon(old_text, diff.get("oldBBoxPdf"), old_sz)) or (
                new_text and is_outer_margin_ribbon(new_text, diff.get("newBBoxPdf"), new_sz)
            ):
                diff["risk"] = "low"
                diff["needsReview"] = False
                ev_mut = diff.setdefault("evidence", {})
                ev_mut["riskReason"] = "margin_sidebar_chrome"
                ev_mut["informational"] = True
                refined.append(diff)
                continue

        if diff_type in {"text", "business_content"}:
            # 1. Pure semantically equivalent replacement (checkbox glyph, currency comma, date style, etc.)
            if old_text and new_text:
                sem_eq, _reason = are_semantically_equivalent_text(old_text, new_text)
                if sem_eq:
                    continue

            # 1b. Safe OCR-only noise guard for unverified non-1:1 / reflow OCR diffs:
            # - pure OCR punctuation jitter with identical CJK/alphanumeric text & no critical token change
            # - tiny low-confidence pure-ASCII decorative fragments (e.g. cover artwork RUI vs RUF / RU)
            if ev.get("hasOcrSource") and not ev.get("visualPatchVerified") and old_text and new_text:
                if not tokens_differ(old_text, new_text):
                    old_core = _OCR_PUNCT_ONLY_STRIP_RE.sub("", normalize_text(old_text))
                    new_core = _OCR_PUNCT_ONLY_STRIP_RE.sub("", normalize_text(new_text))
                    if old_core and old_core == new_core:
                        continue
                    if (
                        _TINY_ASCII_RE.fullmatch(old_core)
                        and _TINY_ASCII_RE.fullmatch(new_core)
                        and _edit_dist_le_1(old_core.upper(), new_core.upper())
                    ):
                        scores = [
                            float(ev[k])
                            for k in ("oldOcrScore", "newOcrScore")
                            if ev.get(k) is not None
                        ]
                        if not scores or min(scores) < 0.82:
                            continue

            # 2. Vertical margin sidebar chrome (e.g. "01/02 保险单", "08/22 电子投保单", ". 福 0 临 版 门 少 儿 3 01/24")
            old_sz = _page_size(old_map, diff.get("oldPage"))
            new_sz = _page_size(new_map, diff.get("newPage"))
            old_is_margin = bool(old_text) and (
                is_margin_sidebar_text(old_text, page_size=old_sz, bbox=_pdf_bbox(diff.get("oldBBoxPdf")))
                or is_outer_margin_ribbon(old_text, diff.get("oldBBoxPdf"), old_sz)
            )
            new_is_margin = bool(new_text) and (
                is_margin_sidebar_text(new_text, page_size=new_sz, bbox=_pdf_bbox(diff.get("newBBoxPdf")))
                or is_outer_margin_ribbon(new_text, diff.get("newBBoxPdf"), new_sz)
            )
            if (old_is_margin and (not new_text or new_is_margin)) or (new_is_margin and not old_text):
                diff["diffType"] = "layout"
                diff["risk"] = "low"
                diff["needsReview"] = False
                ev_mut = diff.setdefault("evidence", {})
                ev_mut["riskReason"] = "margin_sidebar_chrome"
                ev_mut["informational"] = True
                refined.append(diff)
                continue

            # 3. Single-sided KV deletion/insertion whose exact label+value exists on an adjacent opposite-side page
            if (old_text and not new_text) or (new_text and not old_text):
                single = old_text or new_text
                m = _RELOCATABLE_KV_RE.match(single.strip())
                if m:
                    lbl_norm = normalize_text(m.group(1))
                    val_norm = normalize_text(m.group(2))
                    if old_text:
                        opposite, target_page = new_map, diff.get("newPage") or diff.get("oldPage")
                    else:
                        opposite, target_page = old_map, diff.get("oldPage") or diff.get("newPage")
                    if lbl_norm and val_norm and _has_nearby_field_pair(opposite, target_page, lbl_norm, val_norm):
                        diff["diffType"] = "layout"
                        diff["risk"] = "low"
                        diff["needsReview"] = False
                        ev_mut = diff.setdefault("evidence", {})
                        ev_mut["riskReason"] = "relocated_field_same_value"
                        ev_mut["informational"] = True
                        refined.append(diff)
                        continue

        refined.append(diff)

    return refined

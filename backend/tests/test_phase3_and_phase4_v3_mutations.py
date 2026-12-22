"""Phase 3 & Phase 4 verification suite:
- On-demand char-level BBox precision
- Layout health accidents (text overlap, clipping/overflow, red emphasis loss, benign font mapping)
- DiffCards & 5-tier noise stratification
- Controlled intranet LLM semantic fold + content-hash cache + red-line rejection
- PolicyContractPolicy domain risk matrix & uppercase/lowercase amount mismatch
- Fault injection (corrupted PDF, LLM timeout/malicious override)
"""

from __future__ import annotations

import pymupdf

from app.services.pdf_compare.engine import compare_pdf_bytes
from app.services.pdf_compare.layout_health import are_equivalent_font_families
from app.services.pdf_compare.llm_triage import (
    _SEMANTIC_FOLD_CACHE,
    annotate_controlled_semantic_hints,
    is_eligible_for_semantic_fold,
)
from app.services.doc_policies.policy_contract import extract_policy_core_checks
from app.services.pdf_compare.tables import _from_finder


def test_native_table_retry_keeps_neural_layout_disabled():
    from types import SimpleNamespace

    class Page:
        def find_tables(self, *, strategy, use_layout=True, paths=None):
            assert use_layout is False
            if paths is not None:
                raise TypeError("native paths option not accepted")
            self.retried = True
            return SimpleNamespace(tables=[])

    page = Page()
    assert _from_finder(page, "lines", raw_drawings=[]) == []
    assert page.retried


def test_m01_char_level_bbox_pinpoints_single_changed_digit():
    def _build(amt: str) -> bytes:
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        page.insert_text(
            (48, 120),
            f"Policy Contract Sum Insured Amount For Insured Person Is RMB {amt} Only.",
            fontsize=10,
        )
        data = doc.tobytes()
        doc.close()
        return data

    res = compare_pdf_bytes(
        _build("100,000.00"),
        _build("100,010.00"),
        task_id="M01-CHAR-BBOX",
        old_name="old.pdf",
        new_name="new.pdf",
    )
    assert res["verdictCode"] == "HAS_DIFFERENCES"
    num_diffs = [d for d in res["diffs"] if d.get("diffType") == "numeric"]
    assert num_diffs
    d0 = num_diffs[0]
    assert d0.get("noiseTier") == "critical"
    assert d0.get("cardId")
    assert d0.get("oldCharBBoxes") and d0.get("newCharBBoxes")
    # Character-level box for single digit '0' -> '1' must be dramatically narrower than the full clause box
    assert d0["oldCharBBoxes"][0]["w"] < d0["oldBBox"]["w"] * 0.25
    assert d0["newCharBBoxes"][0]["w"] < d0["newBBox"]["w"] * 0.25
    assert res.get("diffCards")
    assert any(op["op"] == "delete" for op in res["diffCards"][0]["inlineOps"])
    assert any(op["op"] == "insert" for op in res["diffCards"][0]["inlineOps"])


def test_m02_uppercase_lowercase_amount_mismatch_on_both_sides_never_matches():
    pages = [(1, "首期保险费合计：壹拾万元整（小写：¥10,000.00）")]
    checks, *_ = extract_policy_core_checks(
        policy_no="20260001",
        old_pages=pages,
        new_pages=pages,
        allow_both_absent_match=True,
    )
    prem = next(c for c in checks if c["fieldKey"] == "ShiftPremAndPrem")
    assert prem["status"] != "MATCH"
    assert "大小写金额不一致" in prem["note"]


def test_m08_and_m09_layout_health_detects_text_overlap_and_page_overflow():
    def _build_clean() -> bytes:
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        page.insert_text((48, 120), "Clause One Insurance Coverage Normal Line", fontsize=11)
        page.insert_text((48, 160), "Clause Two Waiting Period Normal Line", fontsize=11)
        data = doc.tobytes()
        doc.close()
        return data

    def _build_broken() -> bytes:
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        # Overlap collision: two distinct texts crashing onto y=120 and y=122
        page.insert_text((48, 120), "Clause One Insurance Coverage Normal Line", fontsize=11)
        page.insert_text((52, 122), "Clause Two Waiting Period Normal Line", fontsize=11)
        # Page edge hard overflow: starts at x=540 and protrudes past width=595
        page.insert_text((540, 220), "OverflowingLongAddressTextBeyondPageEdge", fontsize=11)
        data = doc.tobytes()
        doc.close()
        return data

    res = compare_pdf_bytes(
        _build_clean(),
        _build_broken(),
        task_id="M08-M09-HEALTH",
        old_name="old.pdf",
        new_name="new.pdf",
    )
    assert res["verdictCode"] == "HAS_DIFFERENCES"
    assert res["layoutHealth"]["newAccidentsCount"] >= 2
    kinds = {(d.get("evidence") or {}).get("kind") for d in res["diffs"]}
    assert "text_overlap_accident" in kinds
    assert "text_clipping_overflow" in kinds


def test_m10_style_degradation_red_warning_lost_vs_benign_font_family():
    assert are_equivalent_font_families(["SimSun"], ["SongtiSC-Regular"])
    assert are_equivalent_font_families(["SimHei"], ["MicrosoftYaHei"])
    assert not are_equivalent_font_families(["SimSun"], ["SimHei"])

    def _build_color(color_rgb: tuple[float, float, float]) -> bytes:
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        page.insert_text((48, 120), "Important Risk Warning Exclusion Clause", fontsize=11, color=color_rgb)
        data = doc.tobytes()
        doc.close()
        return data

    res = compare_pdf_bytes(
        _build_color((0.85, 0.05, 0.05)),  # Red warning on old
        _build_color((0.0, 0.0, 0.0)),     # Lost to black on new
        task_id="M10-RED-LOST",
        old_name="old.pdf",
        new_name="new.pdf",
    )
    # 2026-12-21 policy (AGENTS.md #12): pure font/color/style formatting diffs are excluded from business diffs
    assert res["verdict"] == "一致"
    assert [d for d in res["diffs"] if d.get("diffType") in {"technical", "layout"}] == []
    assert [d for d in res["diffs"] if d.get("diffType") in {"text", "business_content", "numeric"}] == []


def test_controlled_llm_semantic_fold_redlines_and_cache():
    _SEMANTIC_FOLD_CACHE.clear()
    neg_diff = {
        "id": "DIFF-0001",
        "diffType": "business_content",
        "risk": "medium",
        "oldText": "酒后驾驶本公司不承担保险责任",
        "newText": "酒后驾驶本公司承担保险责任",
        "evidence": {},
    }
    num_diff = {
        "id": "DIFF-0002",
        "diffType": "numeric",
        "risk": "high",
        "oldText": "保额100000元",
        "newText": "保额200000元",
        "evidence": {},
    }
    benign_diff = {
        "id": "DIFF-0003",
        "diffType": "text",
        "risk": "low",
        "oldText": "本合同自投保人签收次日起生效执行",
        "newText": "本合同自投保人签收次日起开始生效",
        "evidence": {},
    }
    assert is_eligible_for_semantic_fold(neg_diff) is False
    assert is_eligible_for_semantic_fold(num_diff) is False
    assert is_eligible_for_semantic_fold(benign_diff) is True

    diffs = [neg_diff, num_diff, benign_diff]
    cards = [{"cardId": "CARD-0003", "primaryDiffId": "DIFF-0003"}]
    fake_llm_assist = {
        "status": "completed",
        "diffNotes": {
            "DIFF-0001": "语义等价（恶意尝试折叠否定词）",
            "DIFF-0002": "语义等价（恶意尝试折叠金额）",
            "DIFF-0003": "表述等价，仅措辞微调无实质差异",
        },
    }
    annotate_controlled_semantic_hints(diffs, cards, llm_assist=fake_llm_assist, policy_id="policy_contract")
    assert "llmSemanticHint" not in neg_diff
    assert "llmSemanticHint" not in num_diff
    assert benign_diff["llmSemanticHint"]["label"] == "SEMANTIC_EQUIVALENT"
    assert benign_diff["llmSemanticHint"]["authoritative"] is False
    assert benign_diff["llmSemanticHint"]["cached"] is False
    assert cards[0]["llmSemanticHint"]["label"] == "SEMANTIC_EQUIVALENT"

    # Second run hits content-hash cache
    benign_copy = dict(benign_diff)
    benign_copy.pop("llmSemanticHint", None)
    annotate_controlled_semantic_hints([benign_copy], [], llm_assist={"status": "completed", "diffNotes": {}}, policy_id="policy_contract")
    assert benign_copy["llmSemanticHint"]["cached"] is True


def test_fault_injection_corrupted_pdf_and_generic_without_core_matrix_fail_closed():
    # 1. Corrupted PDF bytes -> INDETERMINATE (never CONSISTENT)
    res_bad = compare_pdf_bytes(
        b"NOT-A-PDF-STREAM",
        b"NOT-A-PDF-STREAM",
        task_id="FI-CORRUPT",
        old_name="old.pdf",
        new_name="new.pdf",
    )
    assert res_bad["verdictCode"] == "INDETERMINATE"
    assert res_bad["standardVerdict"] == "INCOMPLETE"

    # 2. Crashing LLM client never breaks deterministic verdict
    class _CrashingLlmClient:
        def is_available(self) -> bool:
            return True

        def run_json_task(self, *args, **kwargs):
            raise TimeoutError("intranet llm timeout")

    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((48, 100), "Sum Insured: 100000.00", fontsize=11)
    old_b = doc.tobytes()
    doc.close()

    doc2 = pymupdf.open()
    p2 = doc2.new_page()
    p2.insert_text((48, 100), "Sum Insured: 200000.00", fontsize=11)
    new_b = doc2.tobytes()
    doc2.close()

    res_llm_err = compare_pdf_bytes(
        old_b,
        new_b,
        task_id="FI-LLM-ERR",
        old_name="old.pdf",
        new_name="new.pdf",
        llm_enabled=True,
        llm_client=_CrashingLlmClient(),
    )
    assert res_llm_err["verdictCode"] == "HAS_DIFFERENCES"
    assert res_llm_err["llmAssist"]["status"] == "degraded_timeout"

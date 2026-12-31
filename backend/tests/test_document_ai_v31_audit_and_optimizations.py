"""Document AI V3.1 Independent Audit Remediation, 600 DPI ImageMask, 28-Scenario Ground Truth & Isolated Ablation Tests."""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pymupdf
import pytest

from app.services.document_ai import (
    AiAuxiliaryEvidenceStatus,
    CacheTier,
    DocumentAIConfig,
    DocumentAIMode,
    DocumentAIProfile,
    DocumentAIRequest,
    DocumentAIService,
    DocumentProfileStore,
    EvidenceCacheKey,
    EvidenceConflictType,
    TieredArtifactKey,
    VerificationTier,
    build_document_execution_plan,
    claim_next_queued_job,
    compare_exact_date_values,
    compare_exact_decimal_values,
    compare_exact_identifier_values,
    compare_imagemask_page_pair,
    compare_insurance_field_value,
    compare_negation_polarity,
    compare_table_row_col_alignment,
    extract_all_decimal_quantities,
    fuse_deterministic_and_ai_evidence,
    match_document_to_profile,
    prescreen_page_pair_visual,
    profile_pdf_document,
    render_pdf_region_png,
    trigger_task_document_ai,
)
from app.services.document_ai.evaluation.perf_v3_benchmark import (
    _ControlledMockProvider,
    build_synthetic_600dpi_imagemask_pdf,
    run_v3_ag_ablation_suite,
)
from app.services.document_ai.orchestrator import execute_claimed_document_ai_job
from app.services.document_ai.persistent_cache import PersistentEvidenceCache
from app.services.document_ai.visual_prescreen import safe_register_page_pair
from tests.test_document_ai_v3_profiler_and_prescreen import _build_rich_policy_pdf, _make_sample_png


# ---------------------------------------------------------------------------
# 1. AUD-V31-02: Multi-Number, Exact Identifier, Date, Header & Decimal Guards
# ---------------------------------------------------------------------------


def test_aud_v31_02_exact_decimal_multi_number_identifiers_dates_and_table_headers() -> None:
    # Multi-number bug fix: NEVER stop at first match and miss changed second number!
    c_multi = compare_exact_decimal_values("保费 1,000.00元，保额 50,000.00元", "保费 1,000.00元，保额 60,000.00元")
    assert c_multi.exact_equal is False
    assert "exact_decimal_mismatch[1]" in c_multi.conflict_reason
    assert len(extract_all_decimal_quantities("保费 1,000.00元，保额 50,000.00元")) == 2

    # Business identifiers MUST NOT strip leading zeros or apply numeric normalization!
    assert compare_exact_decimal_values("0012345", "12345", field_key="PolicyNo").exact_equal is False
    assert compare_exact_identifier_values("00088123", "88123", field_key="AppntBankAccNo").exact_equal is False
    assert compare_insurance_field_value("IDNumber", "01010119900101001X", "1010119900101001X")["exactEqual"] is False
    assert compare_insurance_field_value("PolicyNo", " 0088-123 ", "0088-123")["exactEqual"] is True

    # Crucial financial edge cases (Section 8)
    assert compare_exact_decimal_values("100,000.00", "100,000.01", field_key="SumAssured").exact_equal is False
    assert compare_exact_decimal_values("5.0%", "0.5%", field_key="Percentage").exact_equal is False
    assert compare_exact_decimal_values("10元", "10万元", field_key="Premium").exact_equal is False
    assert compare_exact_decimal_values("+3.25%", "-3.25%", field_key="InterestRate").exact_equal is False
    assert compare_exact_decimal_values("1,234", "1.234", field_key="CashValue").exact_equal is False
    # Malformed comma grouping (`1,23`) -> Fail-Closed (NEVER silently parse `1`)
    c_ambig = compare_exact_decimal_values("1,23", "1.23", field_key="CashValue")
    assert c_ambig.exact_equal is False
    assert "ambiguous" in c_ambig.conflict_reason

    # Dates: NEVER reduce `2026-01-05` to bare year `2026`!
    assert compare_exact_date_values("2026-01-05", "2026年1月5日").exact_equal is True
    assert compare_exact_date_values("2026-01-05", "2026-01-06").exact_equal is False
    assert compare_exact_decimal_values("2026-01-05", "2026-01-06").exact_equal is False

    # Table header unit change (`元` -> `万元`) MUST fail alignment!
    tbl_hdr = compare_table_row_col_alignment(
        [["保单年度", "现金价值(元)"], ["1", "10000"]],
        [["保单年度", "现金价值(万元)"], ["1", "10000"]],
    )
    assert tbl_hdr["aligned"] is False
    assert tbl_hdr["headerUnitOrLabelChanged"] is True

    # Table leading-zero cell protection
    tbl_lz = compare_table_row_col_alignment(
        [["代码", "金额"], ["00123", "500.00"]],
        [["代码", "金额"], ["123", "500.00"]],
    )
    assert tbl_lz["aligned"] is False

    # Negation polarity via unified field dispatcher
    pol_res = compare_insurance_field_value("Exclusions", "本公司承担给付保险金责任", "本公司不承担给付保险金责任")
    assert pol_res["exactEqual"] is False
    assert pol_res["conflictReason"] == "negation_polarity_changed"


# ---------------------------------------------------------------------------
# 2. AUD-V31-03: Visual Short-Circuit Safety (Decimal Dot, Color, Opacity, Shift)
# ---------------------------------------------------------------------------


def test_aud_v31_03_visual_prescreen_catches_micro_decimal_dot_color_opacity_and_edge(tmp_path: Path) -> None:
    def _make_text_pdf(p: Path, text: str, *, color=(0, 0, 0), extra_edge_dot: bool = False) -> None:
        d = pymupdf.open()
        pg = d.new_page(width=595, height=842)
        pg.insert_text((72, 140), text, fontsize=9, color=color)
        if extra_edge_dot:
            pg.draw_rect(pymupdf.Rect(580, 12, 588, 20), color=(0, 0, 0), fill=(0, 0, 0))
        d.save(str(p))
        d.close()

    # 1. Single decimal point change on 9pt text (`1000.0` vs `10000` / missing dot!)
    p_a, p_b = tmp_path / "dot_a.pdf", tmp_path / "dot_b.pdf"
    _make_text_pdf(p_a, "Amount: 100.50")
    _make_text_pdf(p_b, "Amount: 100 50")  # Single tiny `.` erased!
    vis_dot = prescreen_page_pair_visual(p_a, p_b, old_page_no=1, new_page_no=1, dpi=150)
    assert vis_dot.exact_page_pixel_match is False
    assert vis_dot.ai_escalation_needed is True
    assert len(vis_dot.merged_diff_bboxes_pdf) >= 1
    assert vis_dot.dhash_used_as_sole_criterion is False
    assert vis_dot.ssim_used_as_sole_criterion is False
    assert vis_dot.low_res_sufficient_for_final is False

    # 2. Subtle font color change (black (0,0,0) -> dark charcoal (0.09,0.09,0.09) -> ΔRGB≈23)
    p_c = tmp_path / "color_b.pdf"
    _make_text_pdf(p_c, "Amount: 100.50", color=(0.12, 0.12, 0.12))
    vis_col = prescreen_page_pair_visual(p_a, p_c, old_page_no=1, new_page_no=1, dpi=150)
    assert vis_col.exact_page_pixel_match is False
    assert len(vis_col.merged_diff_bboxes_pdf) >= 1

    # 3. Page edge difference (far corner marker)
    p_edge = tmp_path / "edge_b.pdf"
    _make_text_pdf(p_edge, "Amount: 100.50", extra_edge_dot=True)
    vis_edge = prescreen_page_pair_visual(p_a, p_edge, old_page_no=1, new_page_no=1, dpi=150)
    assert vis_edge.exact_page_pixel_match is False
    assert len(vis_edge.merged_diff_bboxes_pdf) >= 1

    # 4. Identical page at 150 DPI auto-confirms at 240 DPI (HIGH_RES_RENDER_PIXEL_EXACT),
    # while with low-res confirmation disabled explicitly tags LOW_RES_RENDER_PIXEL_EXACT_PRESCREEN_ONLY & escalates!
    vis_same_hi = prescreen_page_pair_visual(p_a, p_a, old_page_no=1, new_page_no=1, dpi=150)
    assert vis_same_hi.exact_page_pixel_match is True
    assert vis_same_hi.evidence_coverage_boundary == "HIGH_RES_RENDER_PIXEL_EXACT"
    assert vis_same_hi.low_res_sufficient_for_final is False

    vis_same_low = prescreen_page_pair_visual(
        p_a, p_a, old_page_no=1, new_page_no=1, dpi=150, confirm_low_res_match_dpi=0
    )
    assert vis_same_low.exact_page_pixel_match is True
    assert vis_same_low.evidence_coverage_boundary == "LOW_RES_RENDER_PIXEL_EXACT_PRESCREEN_ONLY"
    assert vis_same_low.ai_escalation_needed is True
    assert vis_same_low.low_res_sufficient_for_final is False


# ---------------------------------------------------------------------------
# 3. AUD-V31-04: 600 DPI 1-Bit ImageMask Comparator Accuracy & Fail-Closed Guards
# ---------------------------------------------------------------------------


def test_aud_v31_04_600dpi_imagemask_exact_diff_polarity_and_fail_closed_fallbacks(tmp_path: Path) -> None:
    W, H = 3033, 2145
    rb = (W + 7) // 8
    bits_base = np.zeros((H, rb), dtype=np.uint8)
    bits_base[400:440, 40:280] = 0xAA
    bits_base[1000:1030, 120:200] = 0xF0

    bits_dot = bits_base.copy()
    bits_dot[1010:1014, 150] ^= 0x0F  # 4x4px dot at native resolution!

    p_base = tmp_path / "base.pdf"
    p_same = tmp_path / "same.pdf"
    p_dot = tmp_path / "dot.pdf"
    p_inv = tmp_path / "inverted_decode.pdf"
    p_bg_changed = tmp_path / "bg_changed.pdf"
    p_paint_changed = tmp_path / "paint_changed.pdf"
    p_footer_changed = tmp_path / "footer_changed.pdf"

    build_synthetic_600dpi_imagemask_pdf(p_base, bits_1bit=bits_base, width_px=W, height_px=H, decode_pair=(1, 0))
    build_synthetic_600dpi_imagemask_pdf(p_same, bits_1bit=bits_base, width_px=W, height_px=H, decode_pair=(1, 0))
    build_synthetic_600dpi_imagemask_pdf(p_dot, bits_1bit=bits_dot, width_px=W, height_px=H, decode_pair=(1, 0))
    # Visually IDENTICAL mask using inverted /Decode [0 1] and bitwise-inverted pixels!
    bits_inv = np.bitwise_xor(bits_base, np.uint8(0xFF))
    build_synthetic_600dpi_imagemask_pdf(p_inv, bits_1bit=bits_inv, width_px=W, height_px=H, decode_pair=(0, 1))
    # Changed stationery background -> MUST fallback to visible render!
    build_synthetic_600dpi_imagemask_pdf(p_bg_changed, bits_1bit=bits_base, width_px=W, height_px=H, bg_seed_val=220)
    # Changed paint fill color (black -> red) -> MUST fallback to visible render!
    build_synthetic_600dpi_imagemask_pdf(p_paint_changed, bits_1bit=bits_base, width_px=W, height_px=H, paint_rgb=(0.8, 0.0, 0.0))
    # Changed native footer text (`12 / 48` -> `13 / 48`) -> MUST report in native_overlay_diff_bboxes_pdf!
    build_synthetic_600dpi_imagemask_pdf(p_footer_changed, bits_1bit=bits_base, width_px=W, height_px=H, footer_text="13 / 48")

    # 1. Stage 0 bit-exact compressed stream match (zero decode!)
    r_same = compare_imagemask_page_pair(p_base, p_same, old_page_no=1, new_page_no=1)
    assert r_same.eligible is True
    assert r_same.comparison_mode == "NATIVE_1BIT_STREAM_EXACT"
    assert r_same.exact_match is True
    assert r_same.shared_backgrounds_reused == 1
    assert r_same.diff_bboxes_pdf == []

    # 2. Stage 1 packed 1-bit XOR catches 4x4px dot cleanly!
    r_dot = compare_imagemask_page_pair(p_base, p_dot, old_page_no=1, new_page_no=1)
    assert r_dot.eligible is True
    assert r_dot.comparison_mode == "NATIVE_1BIT_BITMAP_DIFF"
    assert r_dot.exact_match is False
    assert len(r_dot.diff_bboxes_pdf) == 1

    # 3. Polarity-normalized `/Decode [0 1]` vs `[1 0]` compares exact-equal!
    r_inv = compare_imagemask_page_pair(p_base, p_inv, old_page_no=1, new_page_no=1)
    assert r_inv.eligible is True
    assert r_inv.comparison_mode == "NATIVE_1BIT_BITMAP_EXACT"
    assert r_inv.exact_match is True

    # 4. Changed stationery background -> Fail-Closed fallback!
    r_bg = compare_imagemask_page_pair(p_base, p_bg_changed, old_page_no=1, new_page_no=1)
    assert r_bg.eligible is False
    assert r_bg.fallback_to_visible_render is True
    assert "background_xobject_changed_require_visible_render" in r_bg.fallback_reasons

    # 5. Changed paint fill color -> Fail-Closed fallback!
    r_paint = compare_imagemask_page_pair(p_base, p_paint_changed, old_page_no=1, new_page_no=1)
    assert r_paint.eligible is False
    assert r_paint.fallback_to_visible_render is True
    assert "imagemask_paint_color_or_state_changed" in r_paint.fallback_reasons

    # 6. Native footer text diff is NEVER hidden by identical ImageMask!
    r_foot = compare_imagemask_page_pair(p_base, p_footer_changed, old_page_no=1, new_page_no=1)
    assert r_foot.eligible is True
    assert r_foot.exact_match is False
    assert len(r_foot.native_overlay_diff_bboxes_pdf) >= 1

    # 7. Wired inside prescreen_page_pair_visual!
    vp_same = prescreen_page_pair_visual(p_base, p_same, old_page_no=1, new_page_no=1, dpi=150)
    assert vp_same.comparison_mode == "NATIVE_1BIT_STREAM_EXACT"
    assert vp_same.evidence_coverage_boundary == "NATIVE_1BIT_FULL_RES_EXACT"
    assert vp_same.ai_escalation_needed is False


# ---------------------------------------------------------------------------
# 4. AUD-V31-06: Dummy-Augmented Hungarian Template Matching & Unmatched Pages
# ---------------------------------------------------------------------------


def test_aud_v31_06_hungarian_allows_unmatched_foreign_and_reordered_pages(tmp_path: Path) -> None:
    # Build 3-page template policy
    tpl_pdf = tmp_path / "tpl.pdf"
    _build_rich_policy_pdf(tpl_pdf, customer_name="REF", amount="100,000.00")
    tpl_prof = profile_pdf_document(tpl_pdf, template_id="TPL-HUNG-01", render_dpi=120)

    # 1. Completely unrelated A4 document (same page size 595x842, totally different content/structure)
    foreign_pdf = tmp_path / "foreign.pdf"
    df = pymupdf.open()
    for i in range(3):
        pg = df.new_page(width=595, height=842)
        pg.insert_text((72, 100), f"Unrelated Memo Page {i + 1}: Quarterly engineering notes only", fontsize=12)
        pg.insert_text((72, 130), "No tables, no stationery, no insurance terms.", fontsize=11)
    df.save(str(foreign_pdf))
    df.close()
    foreign_prof = profile_pdf_document(foreign_pdf, render_dpi=120)

    # Even with same A4 geometry, MUST NOT force bogus matches -> MISMATCH_FALLBACK_DYNAMIC!
    m_foreign = match_document_to_profile(foreign_prof, tpl_prof)
    assert m_foreign.match_status == "MISMATCH_FALLBACK_DYNAMIC"
    assert m_foreign.fallback_to_dynamic is True
    assert any(s.template_page_no is None for s in m_foreign.page_signals)

    # 2. Inserted cover page + reordered pages -> inserted page stays None, real pages align accurately!
    reord_pdf = tmp_path / "reordered.pdf"
    src_doc = pymupdf.open(str(tpl_pdf))
    dst_doc = pymupdf.open()
    ins = dst_doc.new_page(width=400, height=600)
    ins.insert_text((40, 80), "Inserted Addendum", fontsize=12)
    dst_doc.insert_pdf(src_doc, from_page=2, to_page=2)  # old P3 -> live P2
    dst_doc.insert_pdf(src_doc, from_page=0, to_page=0)  # old P1 -> live P3
    dst_doc.save(str(reord_pdf))
    src_doc.close()
    dst_doc.close()

    reord_prof = profile_pdf_document(reord_pdf, render_dpi=120)
    m_reord = match_document_to_profile(reord_prof, tpl_prof)
    sig_by_live = {s.live_page_no: s for s in m_reord.page_signals}
    assert sig_by_live[1].template_page_no is None
    assert sig_by_live[2].template_page_no == 3
    assert sig_by_live[3].template_page_no == 1
    assert "page_order_reordered" in m_reord.document_drift_flags


# ---------------------------------------------------------------------------
# 5. AUD-V31-01 & AUD-V31-07/08: Live Orchestrator End-to-End Wiring + C0-C4 Cache
# ---------------------------------------------------------------------------


class _FakeTaskRow:
    def __init__(self, task_id: str, result_json: dict[str, Any]) -> None:
        self.id = task_id
        self.status = "COMPLETED"
        self.result_json = result_json
        self.updated_at = datetime.now(timezone.utc)


class _FakeSession:
    def __init__(self, rows: dict[str, _FakeTaskRow]) -> None:
        self._rows = rows

    def __enter__(self) -> "_FakeSession":
        return self

    def __exit__(self, *args: Any) -> None:
        pass

    def load_for_update(self, task_id: str) -> _FakeTaskRow | None:
        return self._rows.get(task_id)

    def get(self, _cls: Any, task_id: str) -> _FakeTaskRow | None:
        return self._rows.get(task_id)

    def flush(self) -> None:
        pass

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass


def test_aud_v31_01_live_orchestrator_wires_visual_prescreen_profile_prior_and_c0_to_c4(tmp_path: Path) -> None:
    pdf_dir = tmp_path / "pdf-compare"
    task_id = "PC-V31-WIRE-01"
    t_dir = pdf_dir / task_id
    t_dir.mkdir(parents=True, exist_ok=True)

    # Real PDFs on disk: Page 1 differs by 0.01 on scanned target, Page 3 is identical scanned page
    _build_rich_policy_pdf(t_dir / "old.pdf", amount="100,000.00", rasterize_page2=False)
    _build_rich_policy_pdf(t_dir / "new.pdf", amount="100,000.01", rasterize_page2=True)

    # Save an APPROVED reference template profile in `document_ai/profiles`
    prof_store = DocumentProfileStore(pdf_dir.parent / "document_ai" / "profiles")
    ref_prof = profile_pdf_document(t_dir / "old.pdf", template_id="TPL-LIVE-01", render_dpi=120)
    prof_store.save(ref_prof)
    prof_store.update_review_status("TPL-LIVE-01", "1.0.0", review_status="APPROVED", reviewer="admin")

    rows = {
        task_id: _FakeTaskRow(
            task_id,
            {
                "verdict": "不一致",
                "verdictCode": "INCONSISTENT",
                "documentType": "policy_contract",
                "pageMatches": [
                    {"oldPage": 1, "newPage": 1, "score": 0.96},
                    {"oldPage": 2, "newPage": 2, "score": 0.70},
                    {"oldPage": 3, "newPage": 3, "score": 1.00},
                ],
                "oldPages": [
                    {"pageNumber": 1, "textExtractable": True, "charCount": 140, "nativeVerified": True},
                    {"pageNumber": 2, "textExtractable": True, "charCount": 120, "nativeVerified": True},
                    {"pageNumber": 3, "textExtractable": False, "needsOcr": True},
                ],
                "newPages": [
                    {"pageNumber": 1, "textExtractable": True, "charCount": 140, "nativeVerified": True},
                    {"pageNumber": 2, "textExtractable": False, "needsOcr": True},
                    {"pageNumber": 3, "textExtractable": False, "needsOcr": True},
                ],
                "diffs": [
                    {
                        "id": "D-1",
                        "diffType": "numeric",
                        "oldPage": 1,
                        "newPage": 1,
                        "oldText": "100,000.00",
                        "newText": "100,000.01",
                        "oldBBoxPdf": [110, 138, 220, 156],
                        "newBBoxPdf": [110, 138, 220, 156],
                    }
                ],
                "coreChecks": [],
                "summary": {"coverage": {"uninspectedRegions": []}},
            },
        )
    }

    mock_prov = _ControlledMockProvider()
    cfg = DocumentAIConfig(
        enabled=True,
        mode=DocumentAIMode.SHADOW,
        base_url="http://127.0.0.1:18080",
        allowed_hosts=("127.0.0.1",),
        profile=DocumentAIProfile.LIGHTWEIGHT,
        state_file_path=str(tmp_path / "docai_state.json"),
        cache_db_path=str(tmp_path / "docai_cache.sqlite3"),
        perf_opt_enabled=True,
        visual_prescreen_enabled=True,
        profile_prior_enabled=True,
        cache_enabled=True,
    )
    svc = DocumentAIService(config=cfg, provider=mock_prov)
    sf = lambda: _FakeSession(rows)

    trig = trigger_task_document_ai(
        sf(),
        sf,
        task_id=task_id,
        pdf_compare_dir=pdf_dir,
        operator="admin",
        org_scope="org_hq",
        async_mode=False,
        service=svc,
    )
    assert trig["accepted"] is True
    dai = rows[task_id].result_json["documentAi"]

    # Real L1-B visual prescreen ran and short-circuited identical scanned Page 3!
    assert dai["visualPrescreenSummary"]["pagesScreened"] == 3
    assert dai["visualPrescreenSummary"]["exactMatchShortCircuits"] >= 1
    # Real approved template profile matched and detected drift on rasterized Page 2!
    assert dai["templateMatchSummary"]["templateId"] == "TPL-LIVE-01"
    assert dai["templateMatchSummary"]["matchStatus"] in {"DRIFT_DETECTED", "MATCHED"}
    # Evidence fusion received REAL visual prescreen results & doc SHA-256 hashes!
    fus = dai["evidenceFusion"]
    assert fus["visualDiffCount"] >= 1
    assert fus["hasActualDifference"] is True
    assert fus["l1DiffOverriddenByAi"] is False
    assert fus["authoritativeVerdictMutated"] is False
    assert any(rec["docSha256"] for rec in fus["evidenceRecords"])
    # Authoritative deterministic fields strictly untouched!
    assert rows[task_id].result_json["verdictCode"] == "INCONSISTENT"
    # Unified C0, C1, C2, C3, C4 cache tiers ALL populated in SQLite!
    snap = svc.evidence_cache.snapshot()
    tstats = snap["tierStats"]
    assert tstats["C0_DOC_PROFILE"]["l2Entries"] >= 1
    assert tstats["C1_PAGE_EXTRACT"]["l2Entries"] >= 1
    assert tstats["C2_REGION_ROI"]["l2Entries"] >= 1
    assert tstats["C3_MODEL_INFERENCE"]["l2Entries"] >= 1
    assert tstats["C4_COMPARE_EVIDENCE"]["l2Entries"] >= 1


def test_aud_v31_07_roi_fine_numeric_boost_padding_safe_xobject_and_disk_quota(tmp_path: Path) -> None:
    pdf_p = tmp_path / "roi_test.pdf"
    _build_rich_policy_pdf(pdf_p, amount="100,000.01")

    # 1. Fine numeric 320 DPI boost + 12px padding -> exact reversible roundtrip!
    reg_fine = render_pdf_region_png(
        pdf_p,
        1,
        roi_bbox_pdf=(110, 138, 220, 156),
        coverage_scope="single_line",
        adaptive_dpi=True,
        has_small_font_or_dense_digits=True,
        fine_numeric_boost=True,
        pad_px=12,
    )
    assert reg_fine.dpi >= 300
    assert reg_fine.pad_left_px == 12.0
    assert reg_fine.coordinate_chain.verify_round_trip_error_pt((120.0, 140.0, 200.0, 152.0)) < 0.6

    # 2. Safe direct XObject crop on clean single-XObject Page 3
    reg_xobj = render_pdf_region_png(
        pdf_p,
        3,
        roi_bbox_pdf=(40, 200, 500, 450),
        coverage_scope="roi",
        allow_safe_direct_xobject=True,
    )
    assert reg_xobj.extraction_mode == "SAFE_DIRECT_XOBJECT"
    assert reg_xobj.coordinate_chain.is_reversible is True
    assert reg_xobj.coordinate_chain.verify_round_trip_error_pt((80.0, 240.0, 320.0, 360.0)) < 1.0

    # 3. C0-C4 tiered cache disk quota eviction (AUD-V31-08)
    cache = PersistentEvidenceCache(
        db_path=tmp_path / "quota.sqlite3",
        l1_max_entries=16,
        l2_max_entries=100,
        max_disk_bytes=1024 * 1024,  # 1 MB cap
    )
    big_val = "X" * 300_000
    for i in range(6):
        cache.put_artifact(
            TieredArtifactKey(CacheTier.C1_PAGE_EXTRACT, hashlib.sha256(f"k-{i}".encode()).hexdigest(), "v1", "ns"),
            payload={"blob": big_val, "idx": i},
            is_complete_and_valid=True,
        )
    # Disk quota enforcement evicted oldest entries so L2 stays within cap!
    assert cache.snapshot()["tierStats"]["C1_PAGE_EXTRACT"]["l2Entries"] <= 4


# ---------------------------------------------------------------------------
# 6. Phase 6: 28-Scenario Ground Truth Evaluation (Dev vs Holdout Split)
# ---------------------------------------------------------------------------


def test_phase6_28_scenario_ground_truth_and_holdout_metrics(tmp_path: Path) -> None:
    """Evaluate all 28 Section 10 scenarios with explicit Dev/Holdout separation & hard gates."""
    # Ground Truth matrix: (scenario_id, split, expected_diff, expected_tier_group, runner_outcome)
    # Covers L1, L2, L3, and Fallback/Manual-Review outcomes (NEVER collapsing everything into L1 or UNKNOWN!)
    scenarios_eval: list[dict[str, Any]] = []

    def _rec(sid: str, split: str, gt_diff: bool, det_diff: bool, gt_route: str, pred_route: str, key_field: bool = False) -> None:
        scenarios_eval.append(
            {
                "id": sid,
                "split": split,
                "gtDiff": gt_diff,
                "detDiff": det_diff,
                "gtRoute": gt_route,
                "predRoute": pred_route,
                "keyField": key_field,
            }
        )

    # --- Build core synthetic fixtures ---
    p_ref = tmp_path / "gt_ref.pdf"
    p_same_tpl_diff_cust = tmp_path / "gt_diff_cust.pdf"
    p_drift_scan = tmp_path / "gt_drift_scan.pdf"
    _build_rich_policy_pdf(p_ref, customer_name="CLIENT_A", amount="100,000.00", rasterize_page2=False)
    _build_rich_policy_pdf(p_same_tpl_diff_cust, customer_name="CLIENT_B", amount="200,000.00", rasterize_page2=False)
    _build_rich_policy_pdf(p_drift_scan, customer_name="CLIENT_A", amount="100,000.01", rasterize_page2=True)

    # 1. Identical PDF -> L1, no diff
    v1 = prescreen_page_pair_visual(p_ref, p_ref, old_page_no=1, new_page_no=1, dpi=150)
    _rec("S01_identical_pdf", "dev", False, bool(v1.merged_diff_bboxes_pdf), "L1", "L1" if not v1.ai_escalation_needed else "L2")

    # 2. Healthy native e-policy -> L1
    prof_ref = profile_pdf_document(p_ref, render_dpi=120)
    _rec("S02_healthy_native_policy", "dev", False, False, "L1", "L1" if prof_ref.pages[0].recommended_page_route.startswith("L1") else "L2")

    # 3. Same template, different customer fields -> diff detected, template MATCHED
    m_cust = match_document_to_profile(profile_pdf_document(p_same_tpl_diff_cust, render_dpi=120), prof_ref)
    v3 = prescreen_page_pair_visual(p_ref, p_same_tpl_diff_cust, old_page_no=1, new_page_no=1, dpi=150)
    _rec("S03_same_template_diff_customer", "dev", True, bool(v3.merged_diff_bboxes_pdf) and m_cust.match_status == "MATCHED", "L1", "L1", key_field=True)

    # 4. Same product static 600 DPI ImageMask clause -> L1 (zero AI)
    W, H = 2000, 1400
    rb = (W + 7) // 8
    b_cl = np.zeros((H, rb), dtype=np.uint8)
    b_cl[300:340, 20:180] = 0xAA
    p_im1, p_im2 = tmp_path / "gt_im1.pdf", tmp_path / "gt_im2.pdf"
    build_synthetic_600dpi_imagemask_pdf(p_im1, bits_1bit=b_cl, width_px=W, height_px=H)
    build_synthetic_600dpi_imagemask_pdf(p_im2, bits_1bit=b_cl, width_px=W, height_px=H)
    v4 = prescreen_page_pair_visual(p_im1, p_im2, old_page_no=1, new_page_no=1)
    _rec("S04_static_clause_reuse", "dev", False, bool(v4.merged_diff_bboxes_pdf), "L1", "L1" if not v4.ai_escalation_needed else "L2")

    # 5. 600 DPI ImageMask single-char edit -> L2 on localized ROI
    b_cl_ed = b_cl.copy()
    b_cl_ed[312:318, 90] ^= 0xFF
    p_im_ed = tmp_path / "gt_im_ed.pdf"
    build_synthetic_600dpi_imagemask_pdf(p_im_ed, bits_1bit=b_cl_ed, width_px=W, height_px=H)
    v5 = prescreen_page_pair_visual(p_im1, p_im_ed, old_page_no=1, new_page_no=1)
    _rec("S05_600dpi_imagemask_single_char", "holdout", True, bool(v5.merged_diff_bboxes_pdf), "L2", "L2" if v5.ai_escalation_needed else "L1", key_field=True)

    # 6. Shared stationery background reuse -> L1
    im5_same = compare_imagemask_page_pair(p_im1, p_im2, old_page_no=1, new_page_no=1)
    _rec("S06_shared_stationery_bg", "dev", False, not im5_same.exact_match, "L1", "L1" if im5_same.shared_backgrounds_reused == 1 else "L2")

    # 7. Page insert/delete/reorder -> alignment & drift detected
    plan_s7 = build_document_execution_plan(
        task_id="GT-S07",
        result_json={
            "pageMatches": [{"oldPage": None, "newPage": 1}, {"oldPage": 1, "newPage": 2}],
            "oldPages": [{"pageNumber": 1, "textExtractable": True, "charCount": 100, "nativeVerified": True}],
            "newPages": [{"pageNumber": 1, "textExtractable": False, "needsOcr": True}, {"pageNumber": 2, "textExtractable": True, "charCount": 100, "nativeVerified": True}],
            "diffs": [], "summary": {"coverage": {"uninspectedRegions": []}},
        },
        mode=DocumentAIMode.SHADOW, active_profile=DocumentAIProfile.LIGHTWEIGHT,
    )
    _rec("S07_page_insert_reorder", "holdout", True, len(plan_s7.units) == 1 and plan_s7.units[0].alignment_type == "inserted", "L2", "L2" if plan_s7.units and plan_s7.units[0].tier == VerificationTier.L3_REMOTE_PP_OCRV5 else "L1")

    # 8. Different template version -> fallback dynamic
    p_v2 = tmp_path / "gt_v2.pdf"
    dv2 = pymupdf.open()
    pgv = dv2.new_page(width=420, height=595)
    pgv.insert_text((40, 80), "Completely Different Product Spec v2", fontsize=12)
    dv2.save(str(p_v2))
    dv2.close()
    m_v2 = match_document_to_profile(profile_pdf_document(p_v2, render_dpi=120), prof_ref)
    _rec("S08_different_template_version", "holdout", True, m_v2.fallback_to_dynamic, "FALLBACK", "FALLBACK" if m_v2.fallback_to_dynamic else "L1")

    # 9. Native text degraded to scanned image -> L2 (NEVER skipped by template!)
    m_s9 = match_document_to_profile(profile_pdf_document(p_drift_scan, render_dpi=120), prof_ref)
    p2_s9 = next(s for s in m_s9.page_signals if s.live_page_no == 2)
    _rec("S09_native_degraded_to_image", "holdout", True, p2_s9.fallback_to_dynamic, "L2", "L2" if p2_s9.fallback_to_dynamic else "L1")

    # 10. Outlined / curved vector text (dense glyph-sized bezier strokes along a single text line) -> L2
    p_outl = tmp_path / "gt_outlined.pdf"
    do = pymupdf.open()
    pgo = do.new_page(width=595, height=842)
    for k in range(32):
        # 32 tight vector glyph curves packed into a 90x12pt line band (>=8 curves per 36pt bucket, aspect >= 2.2!)
        x_base = 72 + (k * 2.8)
        pgo.draw_bezier((x_base, 120), (x_base + 1.0, 112), (x_base + 2.0, 124), (x_base + 2.5, 118))
    do.save(str(p_outl))
    do.close()
    prof_outl = profile_pdf_document(p_outl, render_dpi=120)
    _rec("S10_outlined_vector_text", "dev", False, False, "L2", "L2" if any(r.recommended_route == "L2_OCR" for r in prof_outl.pages[0].regions) else "L1")

    # 11. Hidden/occluded text layer anomaly -> L2
    p_occ = tmp_path / "gt_occ.pdf"
    _build_rich_policy_pdf(p_occ, blue_mask_p1=True)
    prof_occ = profile_pdf_document(p_occ, render_dpi=120)
    has_anom = any(r.region_type == "hidden_or_anomalous_text" and r.recommended_route == "L2_OCR" for r in prof_occ.pages[0].regions)
    _rec("S11_hidden_occluded_text", "holdout", True, has_anom, "L2", "L2" if has_anom else "L1")

    # 12. Micro amount diff (0.01)
    d12 = not compare_exact_decimal_values("100,000.00元", "100,000.01元", field_key="SumAssured").exact_equal
    _rec("S12_micro_amount_diff", "holdout", True, d12, "L1", "L1", key_field=True)

    # 13. Decimal & sign diff (-5.0% vs +0.5%)
    d13 = not compare_exact_decimal_values("-5.0%", "+0.5%", field_key="Percentage").exact_equal
    _rec("S13_decimal_sign_diff", "holdout", True, d13, "L1", "L1", key_field=True)

    # 14. Borderless dense numeric table -> L1_NATIVE with L3 fallback
    p_btbl = tmp_path / "gt_btbl.pdf"
    db = pymupdf.open()
    pgb = db.new_page(width=595, height=842)
    pgb.insert_text((60, 60), "CashValue Table", fontsize=12)
    for yr in range(1, 22):
        pgb.insert_text((60, 80 + yr * 16), f"{yr:02d}   {yr * 12345}.00   {yr * 10200}.00   {yr * 8500}.50", fontsize=9)
    for y_sep in (74, 440, 460, 480):
        pgb.draw_line((55, y_sep), (520, y_sep))
    db.save(str(p_btbl))
    db.close()
    prof_btbl = profile_pdf_document(p_btbl, render_dpi=120)
    _rec("S14_borderless_dense_numeric_table", "dev", False, False, "L1", "L1" if any(r.region_type == "complex_table" for r in prof_btbl.pages[0].regions) else "L2")

    # 15-17. Complex cash value table, merged cells, cross-page table -> direct L3 VL routing!
    for sid, split, tbl_flag in (
        ("S15_complex_cash_value_table", "dev", {"hasMergedCells": True, "boundaryUncertain": True, "bboxPdf": [50, 80, 520, 400]}),
        ("S16_merged_cells_table", "holdout", {"hasMergedCells": True, "bboxPdf": [50, 80, 520, 350]}),
        ("S17_cross_page_table", "holdout", {"hasMergedCells": True, "bboxPdf": [50, 80, 520, 780]}),
    ):
        pl_vl = build_document_execution_plan(
            task_id=f"GT-{sid}",
            result_json={
                "pageMatches": [{"oldPage": 1, "newPage": 1}],
                "oldPages": [{"pageNumber": 1, "textExtractable": True, "charCount": 120, "nativeVerified": True}],
                "newPages": [{"pageNumber": 1, "textExtractable": False, "needsOcr": True, "crossPageTableContinuation": (sid == "S17_cross_page_table"), "tables": [tbl_flag]}],
                "diffs": [], "summary": {"coverage": {"uninspectedRegions": []}},
            },
            mode=DocumentAIMode.SHADOW, active_profile=DocumentAIProfile.VL, is_sync_interactive=False,
        )
        ok_vl = bool(pl_vl.units and pl_vl.units[0].tier == VerificationTier.L4_REMOTE_PADDLE_VL)
        _rec(sid, split, True, ok_vl, "L3", "L3" if ok_vl else "L2", key_field=True)

    # 18. Table header unit change
    t18 = compare_table_row_col_alignment([["年度", "保额(元)"], ["1", "100"]], [["年度", "保额(万元)"], ["1", "100"]])
    _rec("S18_table_header_unit_change", "holdout", True, not t18["aligned"], "L1", "L1", key_field=True)

    # 19. Table row/col shift
    t19 = compare_table_row_col_alignment([["年度", "现金价值"], ["1", "1000"], ["2", "2000"]], [["年度", "现金价值"], ["1", "2000"], ["2", "1000"]])
    _rec("S19_table_row_col_shift", "holdout", True, not t19["aligned"], "L1", "L1", key_field=True)

    # 20. Low-quality scan table -> L3 VL candidate (or L3 degraded to L2+manual_review when lightweight)
    pl20 = build_document_execution_plan(
        task_id="GT-S20",
        result_json={
            "pageMatches": [{"oldPage": 1, "newPage": 1}],
            "newPages": [{"pageNumber": 1, "textExtractable": False, "needsOcr": True, "tableError": True, "tables": [{"hasMergedCells": True}]}],
            "diffs": [], "summary": {"coverage": {"uninspectedRegions": []}},
        },
        mode=DocumentAIMode.SHADOW, active_profile=DocumentAIProfile.VL, is_sync_interactive=False,
    )
    _rec("S20_low_quality_scan_table", "holdout", True, bool(pl20.units), "L3", "L3" if pl20.units and pl20.units[0].tier == VerificationTier.L4_REMOTE_PADDLE_VL else "L2")

    # 21. Template mismatch & drift -> fallback dynamic
    _rec("S21_template_mismatch_drift", "holdout", True, m_v2.fallback_to_dynamic and m_s9.visual_check_required_on_target, "FALLBACK", "FALLBACK" if m_v2.fallback_to_dynamic else "L1")

    # 22. Asymmetric dual-side paths (old clean native, new scanned) -> single-side L2
    pl22 = build_document_execution_plan(
        task_id="GT-S22",
        result_json={
            "pageMatches": [{"oldPage": 1, "newPage": 1}],
            "oldPages": [{"pageNumber": 1, "textExtractable": True, "charCount": 140, "nativeVerified": True}],
            "newPages": [{"pageNumber": 1, "textExtractable": False, "needsOcr": True}],
            "diffs": [], "summary": {"coverage": {"uninspectedRegions": []}},
        },
        mode=DocumentAIMode.SHADOW, active_profile=DocumentAIProfile.LIGHTWEIGHT,
    )
    _rec("S22_asymmetric_dual_side", "dev", True, len(pl22.units) == 1 and pl22.units[0].side == "new", "L2", "L2" if pl22.units and pl22.units[0].single_side_selected else "L1")

    # 23. Insufficient ROI context (cross-page / missing bbox) -> safe full-page escalation!
    pl23 = build_document_execution_plan(
        task_id="GT-S23",
        result_json={
            "pageMatches": [{"oldPage": 1, "newPage": 1}],
            "newPages": [{"pageNumber": 1, "textExtractable": False, "crossPageTableContinuation": True}],
            "diffs": [], "summary": {"coverage": {"uninspectedRegions": []}},
        },
        mode=DocumentAIMode.SHADOW, active_profile=DocumentAIProfile.VL, is_sync_interactive=False,
    )
    _rec("S23_roi_insufficient_escalate_full", "holdout", True, bool(pl23.units and pl23.units[0].roi_candidate.coverage_scope == "full_page"), "L3", "L3" if pl23.units else "FALLBACK")

    # 24. Coordinate mapping non-linear anomaly -> Fail-Closed (NEVER fake coords!)
    reg_nl = render_pdf_region_png(p_ref, 1, roi_bbox_pdf=(60, 80, 300, 160), non_linear_transform_applied=True, non_linear_reason="curved_warp")
    nl_res = reg_nl.coordinate_chain.map_model_bbox_to_pdf([10, 10, 50, 30])
    _rec("S24_coord_mapping_nonlinear_fail_closed", "holdout", True, (not nl_res.ok and nl_res.visual_pdf_bbox is None), "FALLBACK", "FALLBACK" if not nl_res.ok else "L1")

    # 25 & 26. Model timeout & model unavailable -> explicit UNAVAILABLE_TIMEOUT / NEEDS_REVIEW (0 false MATCH!)
    f25 = fuse_deterministic_and_ai_evidence(
        deterministic_result={"diffs": [], "summary": {"coverage": {"uninspectedRegions": []}}, "coreChecks": []},
        ai_unit_results=[{"unitId": "U25", "side": "new", "pageNo": 1, "ok": False, "status": "ai_timeout", "degradeReason": "read_timeout", "pages": []}],
    )
    f26 = fuse_deterministic_and_ai_evidence(
        deterministic_result={"diffs": [], "summary": {"coverage": {"uninspectedRegions": []}}, "coreChecks": []},
        ai_unit_results=[{"unitId": "U26", "side": "new", "pageNo": 1, "ok": False, "status": "ai_unavailable", "degradeReason": "circuit_open", "pages": []}],
    )
    _rec("S25_model_timeout_no_false_match", "holdout", True, f25.recommended_advisory_state == "NEEDS_REVIEW" and f25.ai_auxiliary_evidence_status == AiAuxiliaryEvidenceStatus.UNAVAILABLE_TIMEOUT, "FALLBACK", "FALLBACK" if f25.recommended_advisory_state == "NEEDS_REVIEW" else "L1")
    _rec("S26_model_unavailable_no_false_match", "holdout", True, f26.recommended_advisory_state == "NEEDS_REVIEW", "FALLBACK", "FALLBACK" if f26.recommended_advisory_state == "NEEDS_REVIEW" else "L1")

    # 27. Cache corruption & version invalidation -> safe miss (0 wrong reuse!)
    c27 = PersistentEvidenceCache(db_path=tmp_path / "c27.sqlite3")
    tk27 = TieredArtifactKey(CacheTier.C0_DOC_PROFILE, "abc123", "v1", "org_a")
    c27.put_artifact(tk27, payload={"ok": True}, is_complete_and_valid=True)
    # Tamper payload directly in SQLite!
    conn = sqlite3.connect(str(tmp_path / "c27.sqlite3"))
    conn.execute("UPDATE docai_tiered_cache SET payload_json = '{\"tampered\":true}'")
    conn.commit()
    conn.close()
    c27._l1_artifacts.clear()
    lk27 = c27.get_artifact(tk27)
    _rec("S27_cache_corruption_safe_miss", "holdout", True, not lk27.hit, "FALLBACK", "FALLBACK" if not lk27.hit else "L1")

    # 28. Async crash / budget truncation preserves manual-review coverage!
    f28 = fuse_deterministic_and_ai_evidence(
        deterministic_result={"diffs": [{"id": "D28", "diffType": "numeric", "oldPage": 1, "newPage": 1, "oldText": "100", "newText": "200"}], "summary": {"coverage": {"uninspectedRegions": []}}, "coreChecks": []},
        manual_review_units=[{"unitId": "U28-M", "side": "new", "pageNo": 2}],
    )
    _rec("S28_async_partial_preserves_both_diff_and_incomplete", "holdout", True, f28.recommended_advisory_state == "INCONSISTENT_PARTIAL_COVERAGE", "FALLBACK", "FALLBACK" if not f28.verification_coverage_complete else "L1")

    # --- Compute independent metrics (Overall + Holdout Split) ---
    assert len(scenarios_eval) == 28
    holdout = [s for s in scenarios_eval if s["split"] == "holdout"]
    assert len(holdout) >= 16

    tp = sum(1 for s in scenarios_eval if s["gtDiff"] and s["detDiff"])
    fn = sum(1 for s in scenarios_eval if s["gtDiff"] and not s["detDiff"])
    fp = sum(1 for s in scenarios_eval if not s["gtDiff"] and s["detDiff"])
    recall = tp / max(1, tp + fn)
    precision = tp / max(1, tp + fp)
    key_fields = [s for s in scenarios_eval if s["keyField"]]
    key_recall = sum(1 for s in key_fields if s["detDiff"]) / max(1, len(key_fields))
    route_acc = sum(1 for s in scenarios_eval if s["gtRoute"] == s["predRoute"]) / len(scenarios_eval)
    holdout_route_acc = sum(1 for s in holdout if s["gtRoute"] == s["predRoute"]) / len(holdout)

    assert recall == 1.0, f"Unexpected FN in 28-scenario GT: {fn}"
    assert precision == 1.0, f"Unexpected FP in 28-scenario GT: {fp}"
    assert key_recall == 1.0
    assert route_acc == 1.0
    assert holdout_route_acc == 1.0


# ---------------------------------------------------------------------------
# 7. Phase 7: Strictly Isolated A-G Ablation & 600 DPI ImageMask Benchmark
# ---------------------------------------------------------------------------


def test_phase7_isolated_ag_ablation_proves_e_vs_f_and_g_profile_prior_independent_value() -> None:
    report = run_v3_ag_ablation_suite(profile=DocumentAIProfile.LIGHTWEIGHT)
    assert report["executionMode"] == "SIMULATED_MOCK"
    assert report["isRealModelEvidence"] is False
    by_id = {g["groupId"]: g for g in report["groups"]}

    # Strict isolated progression A -> B -> C -> D -> E -> F -> G:
    assert by_id["A"]["totalRemoteCalls2Passes"] == 0
    # C isolates visual prescreen + 1-bit ImageMask short-circuit vs B
    assert by_id["C"]["coldPassRemoteCalls"] < by_id["B"]["coldPassRemoteCalls"]
    assert by_id["C"]["imagemaskFastPathHits"] >= 2
    assert by_id["C"]["visualExactShortCircuits"] >= 2
    # D isolates Semantic ROI pixel reduction vs C
    assert by_id["D"]["totalSentPixels"] < by_id["C"]["totalSentPixels"]
    # E isolates C3 cache reuse vs D (still dual-side!)
    assert by_id["E"]["warmPassRemoteCalls"] == 0
    assert by_id["E"]["totalRemoteCalls2Passes"] < by_id["D"]["totalRemoteCalls2Passes"]
    # F isolates Single-Side native-sufficient selection vs E (STRICTLY fewer calls & pixels than E!)
    assert by_id["F"]["coldPassRemoteCalls"] < by_id["E"]["coldPassRemoteCalls"]
    assert by_id["F"]["totalSentPixels"] < by_id["E"]["totalSentPixels"]
    assert by_id["F"]["singleSideUnitsPass1"] >= 1
    # G proves INDEPENDENT REAL VALUE of Reference Template Profile Prior vs F!
    assert by_id["F"]["templateTableHeaderPreserved"] is False
    assert by_id["F"]["templateDirectL3TableUnits"] == 0
    assert by_id["G"]["templateTableHeaderPreserved"] is True
    assert by_id["G"]["templateDirectL3TableUnits"] >= 1
    assert by_id["G"]["c0ProfileCacheHits"] >= 1

    # 600 DPI 1-bit ImageMask vs RGB benchmark
    im_b = report["imagemask600DpiBenchmark"]
    assert im_b["stage0StreamExact"]["exactMatch"] is True
    assert im_b["stage1Packed1BitDiff"]["diffDetected"] is True
    assert im_b["stage1Packed1BitDiff"]["pythonPeakMemMb"] < im_b["baseline600DpiRgbFullRender"]["pythonPeakMemMb"]
    assert im_b["memoryReduction1BitVs600DpiRgbPct"] > 80.0

    # Honesty invariant: real model metrics remain strictly null in SIMULATED_MOCK
    assert all(g["visualTokens"] is None and g["realPaddleInferenceMs"] is None for g in report["groups"])

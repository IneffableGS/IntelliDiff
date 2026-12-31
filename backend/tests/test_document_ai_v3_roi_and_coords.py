"""Phase 2 Tests: 5-Level Semantic ROI, Visual-Diff Boundary Snapping & 7-Stage Coordinate Transform Chain."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from app.services.document_ai.coordinate_chain import CoordinateTransformChain
from app.services.document_ai.roi_renderer import (
    RoiCandidate,
    RoiLevel,
    build_comparable_roi_pair,
    choose_adaptive_dpi,
    classify_roi_level,
    extract_roi_candidates_from_visual_diff,
    map_pixel_bbox_to_pdf,
    render_pdf_region_png,
)


def test_five_level_roi_classification_and_semantic_snapping() -> None:
    c_r1 = RoiCandidate(side="new", page_no=1, bbox_pdf=(100, 120, 220, 142), kind="text_diff", priority=70, coverage_scope="single_line")
    assert classify_roi_level(c_r1) == RoiLevel.R1_CHAR_NUM

    c_r2 = RoiCandidate(side="new", page_no=1, bbox_pdf=(80, 120, 320, 150), kind="numeric_diff", priority=90, coverage_scope="expanded_context", preserve_kv_context=True)
    assert classify_roi_level(c_r2) == RoiLevel.R2_LINE_FIELD

    c_r3 = RoiCandidate(side="new", page_no=1, bbox_pdf=(60, 120, 480, 260), kind="text_diff", priority=75, coverage_scope="roi")
    assert classify_roi_level(c_r3) == RoiLevel.R3_PARAGRAPH_ROW

    c_r4 = RoiCandidate(side="new", page_no=1, bbox_pdf=(50, 100, 520, 360), kind="complex_table", priority=92, coverage_scope="table_region", preserve_table_context=True)
    assert classify_roi_level(c_r4) == RoiLevel.R4_FULL_TABLE_BLOCK

    c_r5 = RoiCandidate(side="new", page_no=1, bbox_pdf=None, kind="complex_table", priority=95, coverage_scope="full_page", cannot_safely_crop=True)
    assert classify_roi_level(c_r5) == RoiLevel.R5_FULL_PAGE_CROSS

    # Visual diff box intersecting a table snaps cleanly to full table boundary (never truncates header/cols!)
    profile_regions = [
        {"regionId": "P01-TBL-01", "regionType": "merged_cell_table", "bboxPdf": [50.0, 100.0, 540.0, 360.0]},
        {"regionId": "P01-KEY-01", "regionType": "key_business_field", "bboxPdf": [60.0, 400.0, 300.0, 430.0]},
    ]
    cands = extract_roi_candidates_from_visual_diff(
        [(200.0, 210.0, 250.0, 230.0), (190.0, 405.0, 230.0, 422.0)],
        side="new",
        page_no=1,
        page_profile_regions=profile_regions,
        page_rect=(0.0, 0.0, 595.0, 842.0),
    )
    assert len(cands) == 2
    assert cands[0].resolved_roi_level == RoiLevel.R4_FULL_TABLE_BLOCK
    assert cands[0].bbox_pdf is not None
    assert cands[0].bbox_pdf[0] <= 50.0 and cands[0].bbox_pdf[1] <= 100.0 and cands[0].bbox_pdf[2] >= 540.0
    assert cands[1].resolved_roi_level == RoiLevel.R2_LINE_FIELD

    # Cross-page table visual diff forces R5 full-page context
    cross_cands = extract_roi_candidates_from_visual_diff(
        [(120.0, 200.0, 240.0, 260.0)],
        side="new",
        page_no=2,
        page_profile_regions=[{"regionId": "P02-CTBL-01", "regionType": "cross_page_table", "bboxPdf": [40.0, 50.0, 550.0, 780.0]}],
    )
    assert cross_cands[0].cannot_safely_crop is True
    assert cross_cands[0].resolved_roi_level == RoiLevel.R5_FULL_PAGE_CROSS

    # Comparable ROI pair respects measured position shift without forcing identical fixed coordinates
    old_c, new_c = build_comparable_roi_pair([c_r2], [], position_shift_pt=(12.0, -5.0))
    assert len(old_c) == 1 and len(new_c) == 1
    assert new_c[0].bbox_pdf is not None and old_c[0].bbox_pdf is not None
    assert abs((new_c[0].bbox_pdf[0] - old_c[0].bbox_pdf[0]) - 12.0) < 0.01


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_coordinate_transform_chain_roundtrip_all_rotations_cropbox_padding_affine(rotation: int) -> None:
    chain = CoordinateTransformChain(
        page_rect=(0.0, 0.0, 595.0, 842.0),
        cropbox_rect=(20.0, 30.0, 575.0, 812.0),
        mediabox_rect=(0.0, 0.0, 595.0, 842.0),
        rotation=rotation,
        pdf_crop_rect=(60.0, 100.0, 460.0, 360.0),
        scale_x=200.0 / 72.0,
        scale_y=200.0 / 72.0,
        pad_left_px=16.0,
        pad_top_px=12.0,
        model_scale_x=0.75,
        model_scale_y=0.75,
        affine_2x3=((1.0, 0.0, 5.5), (0.0, 1.0, -3.25)),
    )
    assert chain.is_reversible is True
    assert chain.mapping_status == "REVERSIBLE_EXACT"

    src_bbox = (110.0, 145.0, 340.0, 220.0)
    err_pt = chain.verify_round_trip_error_pt(src_bbox)
    assert err_pt < 0.05

    model_bb = chain.map_visual_pdf_bbox_to_model(src_bbox)
    inv = chain.map_model_bbox_to_pdf(model_bb)
    assert inv.ok is True
    assert inv.visual_pdf_bbox is not None and inv.raw_pdf_bbox is not None
    assert inv.visual_pdf_polygon is not None and len(inv.visual_pdf_polygon) == 4


def test_coordinate_chain_refuses_nonlinear_uninvertible_mapping() -> None:
    chain = CoordinateTransformChain(
        page_rect=(0.0, 0.0, 595.0, 842.0),
        cropbox_rect=(0.0, 0.0, 595.0, 842.0),
        mediabox_rect=(0.0, 0.0, 595.0, 842.0),
        rotation=0,
        pdf_crop_rect=(50.0, 50.0, 400.0, 300.0),
        scale_x=2.0,
        scale_y=2.0,
        non_linear_transform_applied=True,
        non_linear_reason="curved_book_dewarp_non_invertible",
    )
    assert chain.is_reversible is False
    assert chain.mapping_status == "UNREVERSIBLE_NONLINEAR_TRANSFORM"
    res = chain.map_model_bbox_to_pdf([10.0, 10.0, 80.0, 40.0])
    assert res.ok is False
    assert res.visual_pdf_bbox is None
    assert res.raw_pdf_bbox is None
    assert res.mapping_status == "UNREVERSIBLE_NONLINEAR_TRANSFORM"


def test_render_pdf_region_rotated_cropbox_and_fine_numeric_dpi(tmp_path: Path) -> None:
    pdf_path = tmp_path / "rot_crop.pdf"
    doc = pymupdf.open()
    try:
        p = doc.new_page(width=595, height=842)
        p.set_cropbox(pymupdf.Rect(20, 30, 575, 812))
        p.set_rotation(90)
        p.insert_text((100, 120), "Amount: 100,000.50 RMB", fontsize=11)
        doc.save(str(pdf_path))
    finally:
        doc.close()

    region = render_pdf_region_png(
        pdf_path,
        1,
        roi_bbox_pdf=(60.0, 80.0, 360.0, 180.0),
        coverage_scope="expanded_context",
        has_small_font_or_dense_digits=True,
    )
    meta = region.to_metadata_dict()
    assert meta["mappingReversible"] is True
    assert meta["rotation"] == 90
    assert meta["coordinateChain"]["isReversible"] is True
    mapped = map_pixel_bbox_to_pdf([0.0, 0.0, float(region.width_px), float(region.height_px)], region)
    assert mapped is not None
    assert abs(mapped[0] - region.pdf_crop_rect[0]) < 0.5
    assert abs(mapped[2] - region.pdf_crop_rect[2]) < 0.5

    # Fine numeric boost reaches 320 DPI for compact decimal ROI while remaining pixel-budget safe
    d_boost = choose_adaptive_dpi(
        width_pt=180.0,
        height_pt=40.0,
        is_full_page=False,
        has_small_font_or_dense_digits=True,
        fine_numeric_boost=True,
    )
    assert d_boost.dpi >= 300

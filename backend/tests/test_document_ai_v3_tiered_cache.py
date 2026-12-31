"""Phase 3 Tests: Unified Multi-Level Content-Addressed Evidence Cache (C0-C4)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import cv2
import numpy as np

from app.services.document_ai.coordinate_chain import CoordinateTransformChain
from app.services.document_ai.persistent_cache import (
    CacheTier,
    EvidenceCacheKey,
    PersistentEvidenceCache,
    TieredArtifactKey,
    compute_normalized_pixel_fingerprint,
)
from app.services.document_ai.protocol import PageParseEvidence, TextBlock


def _encode_png(value: int, w: int = 80, h: int = 40) -> bytes:
    img = np.full((h, w, 3), value, dtype=np.uint8)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return buf.tobytes()


def test_c0_to_c4_unified_store_integrity_isolation_and_version_invalidation(tmp_path: Path) -> None:
    db_path = tmp_path / "evidence_cache.sqlite3"
    cache = PersistentEvidenceCache(db_path=db_path, l1_max_entries=16, l2_max_entries=64)

    # C0: Document Profile
    k_c0 = TieredArtifactKey(
        tier=CacheTier.C0_DOC_PROFILE,
        content_sha256="abc123",
        version_fingerprint="doc-profile-v1.0",
        namespace="org_hq",
    )
    assert cache.put_artifact(k_c0, payload={"templateId": "TPL-01", "pageCount": 48}) is True
    assert cache.get_artifact(k_c0).hit is True

    # C1: Page Extract & C2: Region ROI & C4: Compare Evidence
    for tier, payload in (
        (CacheTier.C1_PAGE_EXTRACT, {"pageNo": 1, "pixelSha256": "p1sha", "dpi": 150}),
        (CacheTier.C2_REGION_ROI, {"roiCount": 2, "areaRatio": 0.18}),
        (CacheTier.C4_COMPARE_EVIDENCE, {"evidenceLinks": 4, "hasConflict": False}),
    ):
        tk = TieredArtifactKey(tier=tier, content_sha256="doc999", version_fingerprint="v1", namespace="org_hq")
        assert cache.put_artifact(tk, payload=payload) is True
        # Cross-org isolation: org_branch MUST NOT see org_hq cached artifact!
        other_ns = TieredArtifactKey(tier=tier, content_sha256="doc999", version_fingerprint="v1", namespace="org_branch")
        assert cache.get_artifact(other_ns).hit is False

    # Failed / incomplete / empty payloads MUST be rejected
    assert cache.put_artifact(k_c0, payload={"partial": True}, is_complete_and_valid=False) is False
    assert cache.put_artifact(k_c0, payload={}, is_complete_and_valid=True) is False

    # Reload from SQLite WAL across process restart -> L2 hit!
    cache_restarted = PersistentEvidenceCache(db_path=db_path, l1_max_entries=16, l2_max_entries=64)
    res_l2 = cache_restarted.get_artifact(k_c0)
    assert res_l2.hit is True
    assert res_l2.cache_level == "l2"
    assert res_l2.payload["templateId"] == "TPL-01"

    # Tamper with SQLite payload -> SHA-256 corruption auto-quarantined -> safe miss!
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute("UPDATE docai_tiered_cache SET payload_json = ? WHERE cache_key = ?", ('{"tampered":true}', k_c0.digest))
        conn.commit()
    cache_corrupt_check = PersistentEvidenceCache(db_path=db_path)
    assert cache_corrupt_check.get_artifact(k_c0).hit is False
    assert cache_corrupt_check.snapshot()["corruptionRecoveries"] >= 1

    # Version invalidation wipes only targeted tier
    assert cache_corrupt_check.invalidate_tier(tier=CacheTier.C1_PAGE_EXTRACT, namespace="org_hq") >= 1
    k_c1 = TieredArtifactKey(tier=CacheTier.C1_PAGE_EXTRACT, content_sha256="doc999", version_fingerprint="v1", namespace="org_hq")
    k_c4 = TieredArtifactKey(tier=CacheTier.C4_COMPARE_EVIDENCE, content_sha256="doc999", version_fingerprint="v1", namespace="org_hq")
    assert cache_corrupt_check.get_artifact(k_c1).hit is False
    assert cache_corrupt_check.get_artifact(k_c4).hit is True

    snap = cache_corrupt_check.snapshot()
    assert "tierStats" in snap
    assert set(snap["tierStats"].keys()) == {t.value for t in CacheTier}


def test_c3_enriched_key_dimensions_and_coordinate_decoupled_rebinding(tmp_path: Path) -> None:
    png_a = _encode_png(240, 120, 48)
    pix_sha, dims, cs = compute_normalized_pixel_fingerprint(png_a)
    assert len(pix_sha) == 64
    assert dims == "120x48"
    assert cs == "RGB"

    k1 = EvidenceCacheKey(
        input_sha256="raw_sha_1",
        provider="paddleocr_vl",
        profile="lightweight",
        model_version="pp-ocrv5",
        contract_fingerprint="cf1",
        request_type="roi",
        semantic_params_hash="sp1",
        preprocessing_version="roi-render-v2",
        render_policy_version="adaptive-dpi-png-v2",
        normalized_pixel_sha256=pix_sha,
        input_dimensions=dims,
        color_space=cs,
        model_weight_fingerprint="wt-v1",
        layout_model_fingerprint="lay-v1",
        pipeline_fingerprint="pipe-v1",
        output_schema_version="norm-v3",
        extra_context_hash="ctx-a",
    )
    # Changing model weight or layout model or extra context MUST produce a distinct cache key!
    k_diff_weight = EvidenceCacheKey(**{**k1.__dict__, "model_weight_fingerprint": "wt-v2"})
    k_diff_layout = EvidenceCacheKey(**{**k1.__dict__, "layout_model_fingerprint": "lay-v2"})
    k_diff_ctx = EvidenceCacheKey(**{**k1.__dict__, "extra_context_hash": "ctx-b"})
    assert len({k1.digest, k_diff_weight.digest, k_diff_layout.digest, k_diff_ctx.digest}) == 4

    # Coordinate decoupling: store ROI-local coordinates once, independently re-map to two different PDF pages/positions!
    cache = PersistentEvidenceCache(db_path=tmp_path / "c3.sqlite3")
    ev = [PageParseEvidence(page_no=3, text_blocks=[TextBlock(text="100,000.00", page_no=3, bbox=[10.0, 10.0, 100.0, 30.0])])]
    assert cache.put(k1, pages=ev, observed_elapsed_ms=420.0) is True

    hit_doc_b = cache.get(k1, target_page_no=7)
    assert hit_doc_b.hit is True and hit_doc_b.pages is not None
    assert hit_doc_b.pages[0].page_no == 7
    local_bbox = hit_doc_b.pages[0].text_blocks[0].bbox
    assert local_bbox == [10.0, 10.0, 100.0, 30.0]  # Neutral ROI-local coordinates preserved!

    chain_doc_a = CoordinateTransformChain(
        page_rect=(0, 0, 595, 842), cropbox_rect=(0, 0, 595, 842), mediabox_rect=(0, 0, 595, 842),
        rotation=0, pdf_crop_rect=(50.0, 100.0, 170.0, 148.0), scale_x=2.0, scale_y=2.0,
    )
    chain_doc_b = CoordinateTransformChain(
        page_rect=(0, 0, 595, 842), cropbox_rect=(0, 0, 595, 842), mediabox_rect=(0, 0, 595, 842),
        rotation=0, pdf_crop_rect=(220.0, 310.0, 340.0, 358.0), scale_x=2.0, scale_y=2.0,
    )
    pdf_a = chain_doc_a.map_model_bbox_to_pdf(local_bbox)
    pdf_b = chain_doc_b.map_model_bbox_to_pdf(local_bbox)
    assert pdf_a.ok and pdf_b.ok
    assert pdf_a.visual_pdf_bbox == [55.0, 105.0, 100.0, 115.0]
    assert pdf_b.visual_pdf_bbox == [225.0, 315.0, 270.0, 325.0]

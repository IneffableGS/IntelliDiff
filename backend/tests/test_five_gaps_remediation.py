"""Comprehensive tests verifying remediation of all 5 architectural gaps (P0/P1/P2)."""

from __future__ import annotations

import io
import os
import time
from typing import Any

import cv2
import numpy as np
import pymupdf
import pytest

from app.core.config import Settings
from app.services.pdf_compare.engine import compare_pdf_bytes
from app.services.doc_policies.policy_contract import (
    _parse_chinese_small_int,
    canonicalize_policy_field_value,
    extract_policy_core_checks,
    parse_chinese_uppercase_amount,
)
from app.services.final_verify import final_verify_with_ai
from app.services.pdf_compare.fusion import _EXPLAINED_ELEMENT_KINDS
from app.services.pdf_compare.graphics import (
    _build_thin_segment_grid,
    _diff_page_stamps,
    _diff_vector_checkboxes,
    _has_table_grid_context,
    extract_images,
)
from app.services.pdf_compare.match import match_pages
from app.services.pdf_compare.normalize import critical_tokens, tokens_differ
from app.services.pdf_compare.objects import (
    _SM2_GX,
    _SM2_GY,
    _SM2_N,
    _encode_der_tlv,
    _inspect_single_signature,
    _parse_der_node,
    _sm2_compute_za,
    _sm2_scalar_mul,
    _sm2_to_affine,
    _sm2_verify,
    _sm3_digest,
    _sm3_digest_pure,
)
from app.services.pdf_compare.ocr_qr import (
    _fill_ocr,
    _has_vector_qr_candidate,
    _resolve_ocr_cpu_threads,
    evaluate_qr_coverage,
)
from app.services.pdf_compare.reflow import diff_reflow_window
from app.services.pdf_compare.semantic import apply_calibrated_confidence, refine_semantic_diffs
from app.services.pdf_compare.tables import _key_column
from app.services.pdf_compare.text_diff import _classify_with_evidence
from app.services.pdf_compare_store import _check_pdf_page_limit
from app.services.records import ApiError


def _make_blank_pdf(pages: int = 1) -> bytes:
    doc = pymupdf.open()
    for _ in range(pages):
        doc.new_page(width=595, height=842)
    raw = doc.tobytes()
    doc.close()
    return raw


# ---------------------------------------------------------------------------
# Gap 1: P0 Security & Fail-Closed Fixes
# ---------------------------------------------------------------------------
def test_gap1_relocated_kv_requires_adjacent_pairing() -> None:
    """Decoupled label + unrelated value across pages must NOT be downgraded to informational."""
    old_pages = [
        {"pageNumber": 5, "rawText": "附加险交费方式：年交"},
    ]
    # Opposite side has 交费方式：月交 on P5 and unrelated 年交 on P6
    new_pages = [
        {"pageNumber": 5, "rawText": "主险交费方式：月交"},
        {"pageNumber": 6, "rawText": "本合同按年交费说明：年交示例"},
    ]
    diffs = [
        {
            "id": "d-decoupled",
            "diffType": "business_content",
            "risk": "high",
            "needsReview": True,
            "oldPage": 5,
            "newPage": 5,
            "oldText": "交费方式：年交",
            "newText": "",
            "evidence": {"op": "delete"},
        }
    ]
    refined = refine_semantic_diffs(diffs, old_pages, new_pages)
    assert len(refined) == 1
    assert refined[0]["risk"] == "high"
    assert refined[0]["diffType"] == "business_content"
    assert not refined[0]["evidence"].get("informational")


def test_gap1_critical_tokens_catches_integers_and_equates_commas() -> None:
    assert tokens_differ("等待期90天", "等待期180天") is True
    assert tokens_differ("交费期间5年", "交费期间10年") is True
    assert tokens_differ("免赔额5000元", "免赔额50000元") is True
    assert tokens_differ("给付比例30%", "给付比例50%") is True
    assert tokens_differ("10,000元", "10000元") is False
    assert critical_tokens("10,000")["integers"] == ["10000"]

    # List prefix at boundary still low informational; mid-text numeric deletion stays high numeric
    dt_list, risk_list, ev_list = _classify_with_evidence(
        "1.瑞众福临门年金保险责任条款。",
        "瑞众福临门年金保险责任条款。",
    )
    assert dt_list == "text" and risk_list == "low" and ev_list.get("informational") is True

    dt_num, risk_num, _ = _classify_with_evidence("金额10,元", "金额元")
    assert dt_num == "numeric" and risk_num == "high"


def test_gap1_reflow_never_swallows_inverted_clause_integer_edit() -> None:
    old_map = {
        1: {
            "pageNumber": 1,
            "width": 595.0,
            "height": 842.0,
            "blocks": [
                {
                    "text": "第一条 本合同的等待期为90天，自合同生效日起计算。",
                    "bbox": [50, 100, 500, 120],
                    "clauses": [
                        {
                            "text": "第一条 本合同的等待期为90天，自合同生效日起计算。",
                            "norm": "第一条本合同的等待期为90天,自合同生效日起计算.",
                            "bbox": [50, 100, 500, 120],
                        }
                    ],
                },
                {
                    "text": "第二条 本合同的犹豫期为15天，自签收之日起计算。",
                    "bbox": [50, 140, 500, 160],
                    "clauses": [
                        {
                            "text": "第二条 本合同的犹豫期为15天，自签收之日起计算。",
                            "norm": "第二条本合同的犹豫期为15天,自签收之日起计算.",
                            "bbox": [50, 140, 500, 160],
                        }
                    ],
                },
            ],
        }
    }
    # Clauses swapped AND 90天 changed to 180天
    new_map = {
        1: {
            "pageNumber": 1,
            "width": 595.0,
            "height": 842.0,
            "blocks": [
                {
                    "text": "第二条 本合同的犹豫期为15天，自签收之日起计算。",
                    "bbox": [50, 100, 500, 120],
                    "clauses": [
                        {
                            "text": "第二条 本合同的犹豫期为15天，自签收之日起计算。",
                            "norm": "第二条本合同的犹豫期为15天,自签收之日起计算.",
                            "bbox": [50, 100, 500, 120],
                        }
                    ],
                },
                {
                    "text": "第一条 本合同的等待期为180天，自合同生效日起计算。",
                    "bbox": [50, 140, 500, 160],
                    "clauses": [
                        {
                            "text": "第一条 本合同的等待期为180天，自合同生效日起计算。",
                            "norm": "第一条本合同的等待期为180天,自合同生效日起计算.",
                            "bbox": [50, 140, 500, 160],
                        }
                    ],
                },
            ],
        }
    }
    diffs, _audit = diff_reflow_window(
        old_map,
        new_map,
        {"oldPages": [1], "newPages": [1], "splitMergeKind": None},
    )
    high_numeric = [d for d in diffs if d["diffType"] == "numeric" and d["risk"] == "high"]
    assert high_numeric, f"Expected high numeric diff for 90->180, got {diffs}"


def test_gap1_ocr_runtime_error_and_qr_error_are_fail_closed(monkeypatch) -> None:
    class _CrashingOcr:
        def ocr(self, _img, cls=False):
            raise RuntimeError("mock_onnx_crash")

    monkeypatch.setattr("app.services.pdf_compare.ocr_qr._ocr_engine", lambda: _CrashingOcr())
    page: dict[str, Any] = {
        "pageNumber": 1,
        "width": 595.0,
        "height": 842.0,
        "textExtractable": False,
        "blocks": [],
        "tables": [],
    }
    img = np.full((200, 200, 3), 255, dtype=np.uint8)
    _fill_ocr(page, img, hybrid=False)
    assert str(page.get("ocrError") or "").startswith("ocr_runtime_error:")

    # QR error must mark coverage degraded/failed with blocking uninspected region
    old_pages = [{"pageNumber": 1, "qrError": "zxingcpp_unavailable"}]
    new_pages = [{"pageNumber": 1}]
    pairs = [{"relation": "one_to_one", "confident": True, "oldPage": 1, "newPage": 1}]
    qr_state, qr_uninsp = evaluate_qr_coverage(old_pages, new_pages, pairs)
    assert qr_state == "failed"
    assert any(r.get("blocking") and r.get("module") == "qr" for r in qr_uninsp)


def test_gap1_final_verify_blocks_ai_pass_on_name_and_manual_and_empty_both_diff(monkeypatch) -> None:
    monkeypatch.setattr("app.services.model_scene.configured", lambda: True)
    monkeypatch.setattr(
        "app.services.model_scene.review_matrix",
        lambda *_a, **_kw: {"verdict": "PASS", "summary": "AI thinks OK", "fieldFindings": []},
    )
    # 1. InsuredName mismatch cannot be bypassed by AI
    res_name = final_verify_with_ai(
        checks_snapshot=[
            {
                "fieldKey": "InsuredName",
                "fieldLabel": "被保险人姓名",
                "status": "NEW_PLATFORM_ERR",
                "oldPdfValue": "张三",
                "newPdfValue": "李四",
            }
        ],
        comparison={"verdictCode": "HAS_DIFFERENCES"},
    )
    assert res_name["verdict"] == "FAIL"

    # 2. Product manual Exclusions mismatch cannot be bypassed by AI
    res_manual = final_verify_with_ai(
        checks_snapshot=[
            {
                "fieldKey": "Exclusions",
                "fieldLabel": "责任免除",
                "status": "NEW_PLATFORM_ERR",
                "oldPdfValue": "免责条款A",
                "newPdfValue": "免责条款B",
            }
        ],
        document_type="product_manual",
        comparison={"verdictCode": "HAS_DIFFERENCES"},
    )
    assert res_manual["verdict"] == "FAIL"

    # 3. Both-empty BOTH_DIFF cannot be bypassed by AI
    res_empty = final_verify_with_ai(
        checks_snapshot=[
            {
                "fieldKey": "Amnt",
                "fieldLabel": "基本保险金额",
                "status": "BOTH_DIFF",
                "oldPdfValue": "",
                "newPdfValue": "",
            }
        ],
        comparison={"verdictCode": "HAS_DIFFERENCES"},
    )
    assert res_empty["verdict"] == "FAIL"


# ---------------------------------------------------------------------------
# Gap 2: P0 Coverage Blind Spots (SMask, OCR Tables, Vector QR, Fusion Dedup)
# ---------------------------------------------------------------------------
def test_gap2_transparent_png_smask_difference_detected() -> None:
    """Identical solid-red RGB base with different /SMask alpha shapes MUST produce distinct image hashes."""
    def _build_pdf_with_rgba_stamp(shape: str) -> bytes:
        rgba = np.zeros((100, 100, 4), dtype=np.uint8)
        # Solid red RGB everywhere
        rgba[:, :, 0] = 220
        rgba[:, :, 1] = 20
        rgba[:, :, 2] = 20
        # Only alpha differs: circle vs square
        alpha = np.zeros((100, 100), dtype=np.uint8)
        if shape == "circle":
            cv2.circle(alpha, (50, 50), 38, 255, -1)
        else:
            cv2.rectangle(alpha, (12, 12), (88, 88), 255, -1)
        rgba[:, :, 3] = alpha
        ok, png_buf = cv2.imencode(".png", cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGRA))
        assert ok
        doc = pymupdf.open()
        page = doc.new_page(width=400, height=400)
        page.insert_image(pymupdf.Rect(100, 100, 200, 200), stream=png_buf.tobytes())
        raw = doc.tobytes()
        doc.close()
        return raw

    pdf_a = _build_pdf_with_rgba_stamp("circle")
    pdf_b = _build_pdf_with_rgba_stamp("square")
    doc_a = pymupdf.open(stream=pdf_a, filetype="pdf")
    doc_b = pymupdf.open(stream=pdf_b, filetype="pdf")
    try:
        imgs_a = extract_images(doc_a[0], doc_a)
        imgs_b = extract_images(doc_b[0], doc_b)
    finally:
        doc_a.close()
        doc_b.close()
    assert imgs_a and imgs_b
    assert imgs_a[0]["sha256"] != imgs_b[0]["sha256"]
    assert imgs_a[0]["dhash"] != imgs_b[0]["dhash"]

    res = compare_pdf_bytes(pdf_a, pdf_b, task_id="PC-SMASK001", old_name="a.pdf", new_name="b.pdf")
    assert res["standardVerdict"] == "FAIL"
    assert "image_content" in _EXPLAINED_ELEMENT_KINDS


def test_gap2_ocr_blocks_populate_spans_and_reconstruct_tables(monkeypatch) -> None:
    # Mock OCR returning a 3-row x 3-col cash-value table
    mock_rows = [
        [[[40, 40], [120, 40], [120, 60], [40, 60]], ("保单年度", 0.98)],
        [[[180, 40], [280, 40], [280, 60], [180, 60]], ("累计保费", 0.98)],
        [[[340, 40], [440, 40], [440, 60], [340, 60]], ("现金价值", 0.98)],
        [[[40, 90], [120, 90], [120, 110], [40, 110]], ("1", 0.98)],
        [[[180, 90], [280, 90], [280, 110], [180, 110]], ("10000", 0.98)],
        [[[340, 90], [440, 90], [440, 110], [340, 110]], ("6500", 0.98)],
        [[[40, 140], [120, 140], [120, 160], [40, 160]], ("2", 0.98)],
        [[[180, 140], [280, 140], [280, 160], [180, 160]], ("20000", 0.98)],
        [[[340, 140], [440, 140], [440, 160], [340, 160]], ("15200", 0.98)],
    ]

    class _MockOcr:
        def ocr(self, _img, cls=False):
            return [mock_rows]

    monkeypatch.setattr("app.services.pdf_compare.ocr_qr._ocr_engine", lambda: _MockOcr())
    monkeypatch.setattr("app.services.pdf_compare.ocr_qr._run_bucketed_ocr", lambda _e, _img: None)
    page: dict[str, Any] = {
        "pageNumber": 1,
        "width": 595.0,
        "height": 842.0,
        "textExtractable": False,
        "blocks": [],
        "tables": [],
    }
    _fill_ocr(page, np.full((300, 500, 3), 255, dtype=np.uint8), hybrid=False)
    assert page["blocks"] and all(b.get("spans") for b in page["blocks"])
    assert len(page["tables"]) >= 1, "OCR blocks must reconstruct tables via _from_blocks"


def test_gap2_vector_qr_candidate_detection() -> None:
    # 30 small 4x4pt square modules clustered at top-right -> detected as vector QR candidate
    drawings = [
        {"bbox": [400.0 + (i % 6) * 5.0, 40.0 + (i // 6) * 5.0, 404.0 + (i % 6) * 5.0, 44.0 + (i // 6) * 5.0]}
        for i in range(30)
    ]
    assert _has_vector_qr_candidate({"drawings": drawings}) is True
    assert _has_vector_qr_candidate({"drawings": [{"bbox": [10, 10, 500, 12]}]}) is False


# ---------------------------------------------------------------------------
# Gap 3: P1 Performance, Concurrency & Scale Guards
# ---------------------------------------------------------------------------
def test_gap3_ocr_thread_resolution_and_page_limit_and_spatial_grid(monkeypatch) -> None:
    monkeypatch.delenv("PADDLE_OCR_CPU_THREADS", raising=False)
    monkeypatch.setenv("OMP_NUM_THREADS", "1")
    assert _resolve_ocr_cpu_threads() >= 2

    monkeypatch.setenv("PADDLE_OCR_CPU_THREADS", "3")
    assert _resolve_ocr_cpu_threads() == 3

    # Page limit guard
    pdf5 = _make_blank_pdf(5)
    settings = Settings(compare_max_pages=3)
    with pytest.raises(ApiError) as exc_info:
        _check_pdf_page_limit(pdf5, pdf5, settings)
    assert exc_info.value.status_code == 413
    assert exc_info.value.code == "too_many_pages"

    # Spatial grid handles 600 table segments quickly (O(D) instead of O(D^2))
    drawings = [
        {"bbox": [50.0, 50.0 + i * 1.2, 500.0, 50.5 + i * 1.2], "width": 0.5, "fill": "0.0,0.0,0.0", "stroke": "", "items": 1, "type": "f"}
        for i in range(600)
    ]
    t0 = time.perf_counter()
    grid = _build_thin_segment_grid(drawings)
    hits = sum(1 for d in drawings if _has_table_grid_context(d, tables=[{"bbox": [45, 45, 510, 800]}], all_drawings=drawings, spatial_grid=grid))
    elapsed = time.perf_counter() - t0
    assert hits == 600
    assert elapsed < 0.5


def test_gap3_monotone_bracketing_for_repetitive_cash_value_pages() -> None:
    """A 10-page repetitive cash-value table bracketed by confident cover/end pages must stay confident 1:1."""
    pages_old = []
    pages_new = []
    for pno in range(1, 13):
        if pno == 1:
            txt = "保险合同编号：8808128327999999 投保人：张三 被保险人：张三 终身寿险首页信息"
        elif pno == 12:
            txt = "附则与公司签章页 瑞众人寿保险有限责任公司 特别约定结束页 2026年12月06日"
        else:
            # Highly repetitive cash-value pages with only integer years (no .2f rare anchors)
            rows_txt = " ".join(f"保单年度{pno*5+k} 现金价值{(pno*5+k)*1000}" for k in range(5))
            txt = f"现金价值表 险种名称终身寿险 {rows_txt}"
        for target in (pages_old, pages_new):
            target.append(
                {
                    "pageNumber": pno,
                    "width": 595.0,
                    "height": 842.0,
                    "rawText": txt,
                    "normText": txt.replace(" ", ""),
                    "lineText": txt,
                    "textExtractable": True,
                    "charCount": len(txt),
                    "imageCount": 0,
                    "drawingCount": 0,
                    "tables": [],
                    "blocks": [],
                }
            )
    pairs = match_pages(pages_old, pages_new)
    assert len(pairs) == 12
    assert all(p["relation"] == "one_to_one" and p["confident"] for p in pairs)


# ---------------------------------------------------------------------------
# Gap 4: P1 Semantics, Multi-Rider & Key Column
# ---------------------------------------------------------------------------
def test_gap4_uppercase_cny_wan_cv_date_bnf_shares_and_multi_rider() -> None:
    assert parse_chinese_uppercase_amount("壹拾万零伍仟圆伍角整") == 105000.50
    assert parse_chinese_uppercase_amount("人民币壹万元整") == 10000.00
    assert _parse_chinese_small_int("一百零五") == 105

    # Wan <-> Yuan & uppercase/lowercase mismatch detection
    assert canonicalize_policy_field_value("Amnt", "10万元") == "100000.00"
    assert canonicalize_policy_field_value("Amnt", "¥100,000.00") == "100000.00"
    assert canonicalize_policy_field_value("ShiftPremAndPrem", "壹拾万元整（100,000.00）") == "100000.00"
    mismatch_canon = canonicalize_policy_field_value("ShiftPremAndPrem", "贰拾万元整（100,000.00）")
    assert mismatch_canon.startswith("UPPER_LOWER_MISMATCH:")

    # CValiDate ISO canonicalization
    assert canonicalize_policy_field_value("CValiDate", "2026年09月18日零时") == "2026-09-18"
    assert canonicalize_policy_field_value("CValiDate", "2026-09-18") == "2026-09-18"

    # BnfNames preserves shares & order when present
    b1 = canonicalize_policy_field_value("BnfNames", "张三（第一顺位50%）、李四（第一顺位50%）")
    b2 = canonicalize_policy_field_value("BnfNames", "李四（第一顺位80%）、张三（第二顺位20%）")
    assert b1 != b2

    # RiderSchedule has been retired from the core field comparison matrix
    old_pages = [
        (
            1,
            "\n".join(
                [
                    "保险合同编号：8808128327101488",
                    "险种名称 基本保险金额 保险期间 交费年期 交费频率",
                    "瑞众传家宝终身寿险 RMB100000.00 终身 10年 年交",
                    "瑞众附加意外伤害保险 RMB50000.00 1年 1年 年交",
                ]
            ),
        )
    ]
    new_pages = [
        (
            1,
            "\n".join(
                [
                    "保险合同编号：8808128327101488",
                    "险种名称 基本保险金额 保险期间 交费年期 交费频率",
                    "瑞众传家宝终身寿险 RMB100000.00 终身 10年 年交",
                    "瑞众附加意外伤害保险 RMB80000.00 1年 1年 年交",
                ]
            ),
        )
    ]
    checks, _, _, _ = extract_policy_core_checks(policy_no="8808128327101488", old_pages=old_pages, new_pages=new_pages)
    by_key = {c["fieldKey"]: c for c in checks}
    assert "RiderSchedule" not in by_key

    # tables._key_column must NOT key a multi-rider table by 交费年期
    kc = _key_column(
        ["险种名称", "基本保险金额", "交费年期"],
        [["主险终身寿险", "100000", "20年"], ["附加医疗险", "50000", "1年"]],
    )
    assert kc is None


# ---------------------------------------------------------------------------
# Gap 5: P2 SM2/SM3 Crypto, BER Indefinite, Anti-Shadow, Checkboxes, Stamps, Calibration
# ---------------------------------------------------------------------------
def test_gap5_sm3_and_sm2_crypto_verification_and_cms_tamper_detection() -> None:
    # GM/T 0004-2012 Appendix A.1 official test vector for SM3("abc")
    expected_abc = "66c7f0f462eeedd9d1f2d46bdc10e4e24167c4875cf2f7a2297da02b8f4ba8e0"
    assert _sm3_digest(b"abc").hex() == expected_abc
    assert _sm3_digest_pure(b"abc").hex() == expected_abc

    # Deterministic SM2 keypair + real GM/T 0003.2-2012 signature
    priv_d = 0x128B2FA8BD433C6C068C8D803DFF79792A519A55171B1B650C23661D15897263
    pub_xy = _sm2_to_affine(_sm2_scalar_mul(priv_d, (_SM2_GX, _SM2_GY)))
    assert pub_xy is not None

    def _sm2_sign_test(msg: bytes) -> bytes:
        za = _sm2_compute_za(pub_xy)
        e = int.from_bytes(_sm3_digest(za + msg), "big")
        k = 0x6CB28D99385C175C94F94E934817663FC176D925DD72B727260DBAAE1FB2F96F
        pt = _sm2_to_affine(_sm2_scalar_mul(k, (_SM2_GX, _SM2_GY)))
        assert pt is not None
        r = (e + pt[0]) % _SM2_N
        s = (pow(1 + priv_d, _SM2_N - 2, _SM2_N) * (k - r * priv_d)) % _SM2_N
        r_b = r.to_bytes(32, "big").lstrip(b"\x00")
        if r_b[0] & 0x80:
            r_b = b"\x00" + r_b
        s_b = s.to_bytes(32, "big").lstrip(b"\x00")
        if s_b[0] & 0x80:
            s_b = b"\x00" + s_b
        return _encode_der_tlv(0x30, _encode_der_tlv(0x02, r_b) + _encode_der_tlv(0x02, s_b))

    payload = b"SM2-Signed-Insurance-Policy-Payload"
    sig_der = _sm2_sign_test(payload)
    assert _sm2_verify(pub_xy, payload, sig_der) is True
    assert _sm2_verify(pub_xy, payload + b"!", sig_der) is False

    # Build a synthetic CMS SignedData with SM3 digest + SM2 signature + X.509 cert carrying pub_xy
    part1 = b"%PDF-1.7\n1 0 obj << /Type /Sig /Filter /BJCA:Annot /SubFilter /BJCA.pkcs7.detached /ByteRange [0 "
    part3 = b" >> endobj\n%%EOF"
    # Construct signedData bytes for CMS
    sm3_oid = _encode_der_tlv(0x06, bytes([42, 0x81, 0x1C, 0xCF, 0x55, 0x01, 0x83, 0x11]))  # 1.2.156.10197.1.401
    sm2_oid = _encode_der_tlv(0x06, bytes([42, 0x81, 0x1C, 0xCF, 0x55, 0x01, 0x83, 0x75]))  # 1.2.156.10197.1.501
    md_oid = _encode_der_tlv(0x06, bytes([0x2A, 0x86, 0x48, 0x86, 0xF7, 0x0D, 0x01, 0x09, 0x04]))
    sd_oid = _encode_der_tlv(0x06, bytes([0x2A, 0x86, 0x48, 0x86, 0xF7, 0x0D, 0x01, 0x07, 0x02]))

    # Minimal DER cert containing uncompressed SM2 pubkey BIT STRING (0x00 0x04 || X || Y)
    pk_bitstring = _encode_der_tlv(0x03, b"\x00\x04" + pub_xy[0].to_bytes(32, "big") + pub_xy[1].to_bytes(32, "big"))
    fake_cert = _encode_der_tlv(0x30, _encode_der_tlv(0x30, pk_bitstring))

    # Build PDF with placeholder ByteRange, then compute real digest over [part1+range, part3]
    dummy_prefix = b"%PDF-1.7\n1 0 obj\n<< /Type /Sig /SubFilter /BJCA.pkcs7.detached /ByteRange [0 100 500 20] /Contents "
    # Simpler: build exact PDF layout where signed_bytes = prefix + suffix
    prefix = b"%PDF-1.7\n%GM-TEST-BODY\n"
    suffix = b"\n%%EOF"
    actual_sm3 = _sm3_digest(prefix + suffix)
    md_attr = _encode_der_tlv(0x30, md_oid + _encode_der_tlv(0x31, _encode_der_tlv(0x04, actual_sm3)))
    signed_attrs_set = _encode_der_tlv(0x31, md_attr)
    cms_sig = _sm2_sign_test(signed_attrs_set)

    signer_info = _encode_der_tlv(
        0x30,
        _encode_der_tlv(0x02, b"\x01")
        + _encode_der_tlv(0x30, b"")
        + _encode_der_tlv(0x30, sm3_oid)
        + _encode_der_tlv(0xA0, md_attr)
        + _encode_der_tlv(0x30, sm2_oid)
        + _encode_der_tlv(0x04, cms_sig),
    )
    signed_data_seq = _encode_der_tlv(
        0x30,
        _encode_der_tlv(0x02, b"\x01")
        + _encode_der_tlv(0x31, _encode_der_tlv(0x30, sm3_oid))
        + _encode_der_tlv(0x30, b"")
        + _encode_der_tlv(0xA0, fake_cert)
        + _encode_der_tlv(0x31, signer_info),
    )
    cms_der = _encode_der_tlv(0x30, sd_oid + _encode_der_tlv(0xA0, signed_data_seq))
    hex_str = cms_der.hex().upper()
    gap_bytes = f"<{hex_str}>".encode("ascii")
    full_pdf = prefix + gap_bytes + suffix
    br = [0, len(prefix), len(prefix) + len(gap_bytes), len(suffix)]
    sig_obj_str = f"<< /Type /Sig /SubFilter /BJCA.pkcs7.detached /ByteRange [{br[0]} {br[1]} {br[2]} {br[3]}] /Contents <{hex_str}> >>"

    info_ok = _inspect_single_signature(full_pdf, sig_obj_str, rect=None, page_no=1, field_name="GMSig", xref=1)
    assert info_ok["isGm"] is True
    assert info_ok["byteRangeValid"] is True
    assert info_ok["cryptoStatus"] == "CRYPTO_VALID"

    # In-place 1-byte tamper inside signed prefix MUST fail with CRYPTO_INVALID_DIGEST!
    tampered_pdf = full_pdf.replace(b"GM-TEST-BODY", b"GM-TAMP-BODY")
    info_bad = _inspect_single_signature(tampered_pdf, sig_obj_str, rect=None, page_no=1, field_name="GMSig", xref=1)
    assert info_bad["cryptoStatus"] == "CRYPTO_INVALID_DIGEST"

    # Shadow attack: /Contents hex differs from ByteRange gap bytes -> BYTERANGE_TAMPERED
    shadow_sig_obj = sig_obj_str.replace(hex_str[:8], "00000000", 1)
    info_shadow = _inspect_single_signature(full_pdf, shadow_sig_obj, rect=None, page_no=1, field_name="GMSig", xref=1)
    assert info_shadow["cryptoStatus"] == "BYTERANGE_TAMPERED"

    # BER indefinite-length decoding check
    ber_buf = b"\x30\x80\x04\x03abc\x00\x00"
    tag, val, _s, nxt = _parse_der_node(ber_buf, 0)
    assert tag == 0x30 and val == b"\x04\x03abc" and nxt == len(ber_buf)


def test_gap5_vector_checkbox_and_stamp_detection_and_confidence_calibration() -> None:
    # 1. Vector checkbox: unchecked square vs checked square (square + inner tick)
    old_page = {
        "pageNumber": 1,
        "width": 595.0,
        "height": 842.0,
        "blocks": [{"text": "同意自动续保", "bbox": [125.0, 200.0, 210.0, 214.0]}],
        "drawings": [
            {"bbox": [100.0, 200.0, 112.0, 212.0], "stroke": "0.0,0.0,0.0", "fill": "", "width": 1.0, "items": 4, "type": "s"},
            # Red circular seal on old page
            {"bbox": [400.0, 600.0, 480.0, 680.0], "stroke": "0.85,0.08,0.08", "fill": "", "width": 2.0, "items": 20, "type": "s"},
        ],
        "images": [],
    }
    new_page = {
        "pageNumber": 1,
        "width": 595.0,
        "height": 842.0,
        "blocks": [{"text": "同意自动续保", "bbox": [125.0, 200.0, 210.0, 214.0]}],
        "drawings": [
            {"bbox": [100.0, 200.0, 112.0, 212.0], "stroke": "0.0,0.0,0.0", "fill": "", "width": 1.0, "items": 4, "type": "s"},
            {"bbox": [102.0, 202.0, 110.0, 210.0], "stroke": "0.0,0.0,0.0", "fill": "", "width": 1.2, "items": 2, "type": "s"},
            # Red seal missing on new page!
        ],
        "images": [],
    }
    cb_diffs, _, _ = _diff_vector_checkboxes(old_page, new_page)
    assert len(cb_diffs) == 1
    assert cb_diffs[0]["diffType"] == "business_content"
    assert cb_diffs[0]["risk"] == "high"
    assert cb_diffs[0]["evidence"]["kind"] == "vector_checkbox_change"

    stamp_diffs = _diff_page_stamps(old_page, new_page)
    assert len(stamp_diffs) == 1
    assert stamp_diffs[0]["evidence"]["kind"] == "stamp_missing"
    assert stamp_diffs[0]["evidence"]["stampColor"] == "red"

    # 2. Signal-calibrated confidence genuinely separates high-certainty deterministic diffs from weak/hidden ones
    diffs = [
        {
            "id": "d-strong",
            "diffType": "pdf_object",
            "risk": "high",
            "oldPage": None,
            "newPage": None,
            "method": "pymupdf-object-signature",
            "evidence": {},
        },
        {
            "id": "d-weak",
            "diffType": "layout",
            "risk": "low",
            "oldPage": 1,
            "newPage": 1,
            "method": "pymupdf-text-block",
            "evidence": {"visualCorroboration": 0.4, "hiddenTextLayerCandidate": True, "informational": True},
        },
    ]
    apply_calibrated_confidence(
        diffs,
        [{"pageNumber": 1, "ocrBlocks": [{"score": 0.65}]}],
        [{"pageNumber": 1, "ocrBlocks": [{"score": 0.65}]}],
        [{"relation": "one_to_one", "confident": True, "oldPage": 1, "newPage": 1, "score": 0.95}],
    )
    assert diffs[0]["confidence"] >= 0.90
    assert diffs[1]["confidence"] <= 0.65
    assert diffs[0]["confidence"] - diffs[1]["confidence"] >= 0.25

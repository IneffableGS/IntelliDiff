"""Phase 1 tests: Inspection Ledger, 10-channel Coverage Contract, QR/Objects/Vectors honesty, and P0 ProductManual coreChecks."""
from __future__ import annotations

import io

import pymupdf

from app.services.doc_policies.product_manual import ProductManualPolicy
from app.services.pdf_compare.coverage_contract import ChannelReceipt, InspectionLedger
from app.services.pdf_compare.engine import compare_pdf_bytes
from app.services.pdf_compare.layout_health import run_layout_health_audit
from app.services.pdf_compare.ocr_qr import evaluate_qr_coverage
from app.services.pdf_compare.objects import inspect_pdf_objects
from tests.diff_eval_v31 import check_coverage_overclaims


def test_phase1_ledger_forbids_verified_when_capabilities_missing_or_uninspected() -> None:
    ledger = InspectionLedger()
    # Vectors with missing reflow capability MUST NOT derive verified
    ledger.set_receipt(
        ChannelReceipt(
            channel="vectors",
            total_units=4,
            verified_consistent_units=4,
            missing_capabilities=["reflow_vector_checkboxes"],
        )
    )
    # Visual with local ROI checks only MUST NOT derive full-page verified
    ledger.set_receipt(
        ChannelReceipt(
            channel="visual",
            total_units=4,
            roi_verified_units=4,
        )
    )
    report = ledger.build_contract_report(uninspected_regions=[], pass_eligible=False)
    assert report["channels"]["vectors"]["status"] == "partially_verified"
    assert report["channels"]["visual"]["status"] == "partially_verified"
    assert report["channels"]["visual"]["roiVerifiedUnits"] == 4
    assert report["passEligible"] is False
    assert set(report["channels"].keys()) == {
        "text",
        "tables",
        "vectors",
        "stamps",
        "images",
        "qr",
        "visual",
        "ocr",
        "objects",
        "integrity",
    }


def test_phase1_qr_coverage_synced_with_reflow_execution_and_fail_closed_on_error() -> None:
    old_pages = [
        {"pageNumber": 1, "qrCodes": [], "images": [], "drawings": []},
        {"pageNumber": 2, "qrCodes": [], "images": [], "drawings": []},
    ]
    new_pages = [
        {"pageNumber": 1, "qrCodes": [], "images": [], "drawings": []},
    ]
    pairs = [
        {
            "relation": "merge_candidate",
            "oldPages": [1, 2],
            "newPages": [1],
            "oldPage": 1,
            "newPage": 1,
            "confident": False,
        }
    ]
    # When reflow group QR diff actually ran on [1,2]->[1], it reports partially_verified
    # (payload multiset verified, spatial 1:1 layout not applicable), NOT bogus qr_skipped_on_merge_candidate!
    qr_state, qr_uninsp = evaluate_qr_coverage(
        old_pages,
        new_pages,
        pairs,
        verified_reflow_old_pages={1, 2},
        verified_reflow_new_pages={1},
    )
    assert qr_state == "partially_verified"
    assert qr_uninsp
    assert all(r.get("reason") == "qr_group_payload_only_on_merge_candidate" for r in qr_uninsp)
    assert all(r.get("blocking") is False for r in qr_uninsp)

    # When qrError occurs, must return failed + blocking uninspected
    err_new = [{"pageNumber": 1, "qrCodes": [], "qrError": "zxing_decode_crash", "images": [], "drawings": []}]
    qr_state_err, qr_uninsp_err = evaluate_qr_coverage(
        old_pages,
        err_new,
        pairs,
        verified_reflow_old_pages={1, 2},
        verified_reflow_new_pages={1},
    )
    assert qr_state_err == "failed"
    assert any(r.get("blocking") for r in qr_uninsp_err)


def test_phase1_objects_inspects_links_and_annots_on_reflow_merge_group() -> None:
    def _make_reflow_pdf(pages_text: list[str], link_uri: str, annot_text: str) -> bytes:
        doc = pymupdf.open()
        for idx, txt in enumerate(pages_text):
            pg = doc.new_page(width=595, height=842)
            pg.insert_text(pymupdf.Point(60, 100), txt, fontsize=11)
            if idx == len(pages_text) - 1:
                pg.insert_link(
                    {"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(60, 150, 260, 175), "uri": link_uri}
                )
                pg.add_text_annot(pymupdf.Point(300, 150), annot_text)
        raw = doc.tobytes()
        doc.close()
        return raw

    old_b = _make_reflow_pdf(["Part A条款内容。", "Part B补充条款。"], "https://insurer.example/v1", "旧批注A")
    new_b = _make_reflow_pdf(["Part A条款内容。Part B补充条款。"], "https://insurer.example/v2-phish", "新批注B")
    old_doc = {"ok": True, "pages": [{"pageNumber": 1, "width": 595, "height": 842}, {"pageNumber": 2, "width": 595, "height": 842}]}
    new_doc = {"ok": True, "pages": [{"pageNumber": 1, "width": 595, "height": 842}]}
    pairs = [{"relation": "merge_candidate", "oldPages": [1, 2], "newPages": [1], "oldPage": 1, "newPage": 1, "confident": False}]

    obj_diffs, obj_state, _int_state, _summary = inspect_pdf_objects(old_b, new_b, old_doc, new_doc, pairs)
    kinds = {(d.get("evidence") or {}).get("kind") for d in obj_diffs}
    assert "hyperlink" in kinds, f"Expected hyperlink diff on merge_candidate, got {kinds}"
    assert "annotation" in kinds, f"Expected annotation diff on merge_candidate, got {kinds}"
    assert obj_state in {"verified", "partially_verified"}


def test_phase1_product_manual_core_checks_fixes_empty_table_and_subsequent_clause_changes() -> None:
    policy = ProductManualPolicy()
    old_pages = [
        (
            1,
            "某某人寿保险股份有限公司\n示例终身寿险产品说明书\n"
            "【投保须知】\n投保范围：0周岁至75周岁。\n"
            "【保险责任】\n一、身故保险金：按基本保险金额给付。\n"
            "二、全残保险金：按已交保险费的160%给付。\n"
            "【责任免除】\n（一）投保人对被保险人的故意杀害；\n"
            "（二）被保险人酒后驾驶无合法有效驾驶证驾驶机动车。\n"
            "【利益演示】\n保单利益演示如下表所示。\n",
        )
    ]
    # Modify ONLY the SECOND exclusion clause and SECOND benefit clause!
    new_pages = [
        (
            1,
            "某某人寿保险股份有限公司\n示例终身寿险产品说明书\n"
            "【投保须知】\n投保范围：0周岁至75周岁。\n"
            "【保险责任】\n一、身故保险金：按基本保险金额给付。\n"
            "二、全残保险金：按已交保险费的140%给付。\n"
            "【责任免除】\n（一）投保人对被保险人的故意杀害；\n"
            "（二）被保险人吸毒或酒后驾驶无合法有效行驶证的机动车。\n"
            "【利益演示】\n保单利益演示如下表所示。\n",
        )
    ]
    # 1) Empty logical_tables when manual mentions 利益演示 MUST NOT report MATCH!
    checks, _meta = policy.extract_structured_checks(old_pages, new_pages, logical_tables=[])
    by_key = {c["fieldKey"]: c for c in checks}
    assert by_key["BenefitTableSummary"]["status"] != "MATCH"
    assert "已提取正文表" not in str(by_key["BenefitTableSummary"].get("oldPdfValue") or "")

    # 2) Subsequent clause edits in BenefitScope & Exclusions MUST NOT report MATCH!
    assert by_key["BenefitScope"]["status"] != "MATCH", by_key["BenefitScope"]
    assert by_key["Exclusions"]["status"] != "MATCH", by_key["Exclusions"]


def test_phase1_layout_health_covers_all_pages_in_split_and_merge_groups() -> None:
    # Old page 2 had preexisting overlap; merged into new page 1 -> should recognize preexisting from oldPages[1]!
    old_pages = [
        {"pageNumber": 1, "width": 595.0, "height": 842.0, "blocks": [], "tables": []},
        {
            "pageNumber": 2,
            "width": 595.0,
            "height": 842.0,
            "blocks": [
                {
                    "text": "条款甲重叠文本",
                    "bbox": [60.0, 100.0, 200.0, 118.0],
                    "spans": [{"text": "条款甲重叠文本", "bbox": [60.0, 100.0, 200.0, 118.0], "size": 11.0, "flags": 0}],
                },
                {
                    "text": "条款乙重叠文本",
                    "bbox": [60.0, 102.0, 200.0, 120.0],
                    "spans": [{"text": "条款乙重叠文本", "bbox": [60.0, 102.0, 200.0, 120.0], "size": 11.0, "flags": 0}],
                },
            ],
            "tables": [],
        },
    ]
    new_pages = [
        {
            "pageNumber": 1,
            "width": 595.0,
            "height": 842.0,
            "blocks": [
                {
                    "text": "条款甲重叠文本",
                    "bbox": [60.0, 100.0, 200.0, 118.0],
                    "spans": [{"text": "条款甲重叠文本", "bbox": [60.0, 100.0, 200.0, 118.0], "size": 11.0, "flags": 0}],
                },
                {
                    "text": "条款乙重叠文本",
                    "bbox": [60.0, 102.0, 200.0, 120.0],
                    "spans": [{"text": "条款乙重叠文本", "bbox": [60.0, 102.0, 200.0, 120.0], "size": 11.0, "flags": 0}],
                },
            ],
            "tables": [],
        }
    ]
    pairs = [{"relation": "merge_candidate", "oldPages": [1, 2], "newPages": [1], "oldPage": 1, "newPage": 1}]
    lh_diffs, _summary = run_layout_health_audit(old_pages, new_pages, pairs, [])
    assert lh_diffs, "Expected overlap finding"
    assert all((d.get("evidence") or {}).get("preexistingOnOld") is True for d in lh_diffs)


def test_phase1_zero_coverage_overclaims_on_real_reflow_manual() -> None:
    from pathlib import Path

    p1 = Path("public/assets/aistudio/111108-______45473536.pdf")
    p2 = Path("public/assets/aistudio/111108-________________25715fba.pdf")
    if not p1.exists() or not p2.exists():
        return
    res = compare_pdf_bytes(
        p1.read_bytes(),
        p2.read_bytes(),
        task_id="P1-OVERCLAIM-CHECK",
        old_name=p1.name,
        new_name=p2.name,
        document_type="product_manual",
    )
    overclaims = check_coverage_overclaims(res)
    assert overclaims == [], f"Coverage overclaims found: {overclaims}"
    comp = res["summary"]["coverageCompleteness"]
    assert comp.get("contractVersion") == "coverage-contract-v3.1"
    assert "stamps" in (comp.get("channels") or {})
    assert comp["channels"]["qr"]["status"] == "partially_verified"
    assert not any(
        r.get("reason") == "qr_skipped_on_merge_candidate"
        for r in (comp.get("uninspectedRegions") or [])
    )
    assert res["verdict"] == "需复核"  # Fail-Closed preserved!

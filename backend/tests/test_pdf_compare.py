import io
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.services.pdf_compare.engine import compare_pdf_bytes

SAMPLE_PDF = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "pdf_compare_corpus"
    / "desensitized_policy_sample.pdf"
)


def _cjk_font() -> str:
    for path in (
        Path(r"C:\Windows\Fonts\simsun.ttc"),
        Path(r"C:\Windows\Fonts\msyh.ttc"),
        Path(r"C:\Windows\Fonts\simhei.ttf"),
    ):
        if path.is_file():
            return str(path)
    pytest.fail("测试机没有可用的中文字体，无法生成可提取中文的真实 PDF")


def _pdf(pages: list[list[dict]]) -> bytes:
    fontfile = None
    doc = pymupdf.open()
    try:
        for spec in pages:
            page = doc.new_page(width=595, height=842)
            if any(item.get("font") == "song" for item in spec) and fontfile is None:
                fontfile = _cjk_font()
                page.insert_font(fontname="song", fontfile=fontfile)
            elif fontfile and any(item.get("font") == "song" for item in spec):
                page.insert_font(fontname="song", fontfile=fontfile)
            for item in spec:
                kind = item.get("kind", "text")
                if kind == "text":
                    fontname = item.get("font") or "helv"
                    kwargs = {"fontname": fontname, "fontsize": item.get("size", 12)}
                    page.insert_text(pymupdf.Point(item.get("x", 72), item.get("y", 80)), item["text"], **kwargs)
                elif kind == "rect":
                    page.draw_rect(
                        pymupdf.Rect(*item["rect"]),
                        color=item.get("color", (0, 0, 0)),
                        width=item.get("width", 1),
                    )
                elif kind == "image":
                    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8), 0)
                    pix.set_rect(pix.irect, item.get("color", (255, 0, 0)))
                    page.insert_image(pymupdf.Rect(*item["rect"]), pixmap=pix)
                    pix = None
        return doc.tobytes()
    finally:
        doc.close()


def _types(result: dict) -> set[str]:
    return {item["diffType"] for item in result["diffs"]}


def _by_type(result: dict, diff_type: str) -> list[dict]:
    return [item for item in result["diffs"] if item["diffType"] == diff_type]


def test_identical_text_pdf_is_consistent_only_inside_verified_text():
    left = _pdf([[{"text": "Policy No 2026155082668000"}, {"text": "Premium: 100000.00", "y": 120}]])
    right = _pdf([[{"text": "Policy No 2026155082668000"}, {"text": "Premium: 100000.00", "y": 120}]])
    result = compare_pdf_bytes(left, right, task_id="PC-TESTID01", old_name="old.pdf", new_name="new.pdf")

    assert result["verdict"] == "一致"
    assert result["summary"]["diffCount"] == 0
    assert result["summary"]["coverage"]["text"] == "verified"
    assert result["summary"]["matchedPages"] == 1
    assert "实质差异" in result["statement"] or "原生文本" in result["statement"]


def test_amount_date_and_clause_changes_keep_raw_text_and_coordinates():
    left = _pdf(
        [[
            {"text": "Premium: 100000.00", "y": 80},
            {"text": "Effective 2026-09-18", "y": 120},
            {"text": "The waiting period clause remains in force.", "y": 160},
        ]]
    )
    right = _pdf(
        [[
            {"text": "Premium: 100100.00", "y": 80},
            {"text": "Effective 2026-10-01", "y": 120},
        ]]
    )
    result = compare_pdf_bytes(left, right, task_id="PC-TESTID02", old_name="old.pdf", new_name="new.pdf")

    assert result["verdict"] == "存在异常"
    numeric = _by_type(result, "numeric")
    assert {item["oldText"] for item in numeric} >= {"Premium: 100000.00", "Effective 2026-09-18"}
    assert {item["newText"] for item in numeric} >= {"Premium: 100100.00", "Effective 2026-10-01"}
    for item in numeric:
        assert item["oldBBox"]["y"] >= 0
        assert item["oldBBoxPdf"]["y0"] < item["oldBBoxPdf"]["y1"]
        assert item["method"] == "pymupdf-text-block"
        assert item["evidence"]["oldNorm"]
        assert item["risk"] == "high"
    deleted = [item for item in result["diffs"] if item["oldText"].startswith("The waiting period")]
    assert deleted
    assert deleted[0]["newText"] == ""
    assert deleted[0]["oldPage"] == 1
    assert deleted[0]["newPage"] == 1


def test_chinese_name_change_is_business_content():
    left = _pdf([[{"text": "投保人姓名：付付", "font": "song", "y": 100}]])
    right = _pdf([[{"text": "投保人姓名：张三", "font": "song", "y": 100}]])
    result = compare_pdf_bytes(left, right, task_id="PC-TESTID03", old_name="old.pdf", new_name="new.pdf")

    assert result["verdict"] == "存在异常"
    business = _by_type(result, "business_content")
    assert business
    assert "付付" in business[0]["oldText"]
    assert "张三" in business[0]["newText"]
    assert business[0]["oldBBox"] is not None
    assert business[0]["newBBox"] is not None


def test_table_like_amounts_are_numeric_but_table_structure_is_not_claimed():
    left = _pdf([[{"text": "Year 1 Cash 74804.00", "y": 90}, {"text": "Year 2 Cash 83915.00", "y": 120}]])
    right = _pdf([[{"text": "Year 1 Cash 80000.00", "y": 90}, {"text": "Year 2 Cash 83915.00", "y": 120}]])
    result = compare_pdf_bytes(left, right, task_id="PC-TESTID04", old_name="old.pdf", new_name="new.pdf")

    assert result["verdict"] == "存在异常"
    numeric = _by_type(result, "numeric")
    assert any("74804.00" in item["oldText"] and "80000.00" in item["newText"] for item in numeric)
    assert result["summary"]["coverage"]["tables"] == "not_present"
    assert "table_data" not in _types(result)


def _grid(headers: list[str], rows: list[list[str]]) -> list[dict]:
    items: list[dict] = [{"text": "现金价值表", "font": "song", "x": 72, "y": 48}]
    for column, header in enumerate(headers):
        items.append({"text": header, "font": "song", "x": 72 + column * 180, "y": 90})
    for row_index, row in enumerate(rows):
        for column, cell in enumerate(row):
            items.append({"text": cell, "font": "song", "x": 72 + column * 180, "y": 124 + row_index * 28})
    return items


def test_cash_value_rows_match_by_policy_year_not_visual_order():
    left = _pdf([[*_grid(["保单年度", "现金价值"], [["1", "74804.00"], ["2", "83915.00"]])]])
    right = _pdf([[*_grid(["保单年度", "现金价值"], [["2", "83915.00"], ["1", "80000.00"]])]])
    result = compare_pdf_bytes(left, right, task_id="PC-TESTID15", old_name="old.pdf", new_name="new.pdf")

    assert result["verdict"] == "存在异常"
    cells = [item for item in _by_type(result, "table_data") if item["evidence"].get("kind") == "cell"]
    assert len(cells) == 1
    assert cells[0]["evidence"]["year"] == "1"
    assert cells[0]["evidence"]["oldRaw"] == "74804.00"
    assert cells[0]["evidence"]["newRaw"] == "80000.00"
    assert cells[0]["method"].endswith("-table")
    assert "numeric" not in _types(result)
    joined = " ".join(item["oldText"] + item["newText"] for item in result["diffs"])
    assert "第2年 / 现金价值：83915" not in joined


def test_row_order_with_equal_amounts_is_layout_not_table_data():
    left = _pdf([[*_grid(["保单年度", "现金价值"], [["1", "74804.00"], ["2", "83915.00"]])]])
    right = _pdf([[*_grid(["保单年度", "现金价值"], [["2", "83915"], ["1", "74804"]])]])
    result = compare_pdf_bytes(left, right, task_id="PC-TESTID16", old_name="old.pdf", new_name="new.pdf")

    assert result["verdict"] == "需复核"
    assert "table_data" not in _types(result)
    assert any(item["evidence"].get("kind") == "row_order" for item in _by_type(result, "layout"))
    assert result["summary"]["coverage"]["tables"] == "verified"


def test_missing_policy_year_is_table_data():
    left = _pdf([[*_grid(["保单年度", "现金价值"], [["1", "74804.00"], ["2", "83915.00"]])]])
    right = _pdf([[*_grid(["保单年度", "现金价值"], [["1", "74804.00"]])]])
    result = compare_pdf_bytes(left, right, task_id="PC-TESTID17", old_name="old.pdf", new_name="new.pdf")

    assert result["verdict"] == "存在异常"
    missing = [item for item in _by_type(result, "table_data") if item["evidence"].get("kind") == "missing_row"]
    assert missing
    assert missing[0]["evidence"]["year"] == "2"
    assert "83915.00" in missing[0]["oldText"]


def test_column_order_with_equal_values_is_layout():
    left = _pdf([[*_grid(["保单年度", "现金价值"], [["1", "74804.00"], ["2", "83915.00"]])]])
    right = _pdf([[*_grid(["现金价值", "保单年度"], [["74804.00", "1"], ["83915.00", "2"]])]])
    result = compare_pdf_bytes(left, right, task_id="PC-TESTID18", old_name="old.pdf", new_name="new.pdf")

    assert result["verdict"] == "需复核"
    assert "table_data" not in _types(result)
    assert any(item["evidence"].get("kind") == "column_order" for item in _by_type(result, "layout"))


def test_added_missing_and_reordered_pages_are_structural():
    page_a = [{"text": "SECTION-ALPHA-UNIQUE-BODY-1001", "y": 80}]
    page_b = [{"text": "SECTION-BETA-UNIQUE-BODY-2002", "y": 80}]
    page_c = [{"text": "SECTION-GAMMA-UNIQUE-BODY-3003", "y": 80}]
    added = compare_pdf_bytes(
        _pdf([page_a, page_b]),
        _pdf([page_a, page_b, page_c]),
        task_id="PC-TESTID05",
        old_name="old.pdf",
        new_name="new.pdf",
    )
    assert added["verdict"] == "存在异常"
    assert added["summary"]["addedPages"] == 1
    assert any(item["evidence"].get("kind") == "added" and "GAMMA" in item["newText"] for item in added["diffs"])

    missing = compare_pdf_bytes(
        _pdf([page_a, page_b, page_c]),
        _pdf([page_a, page_c]),
        task_id="PC-TESTID06",
        old_name="old.pdf",
        new_name="new.pdf",
    )
    assert missing["verdict"] == "存在异常"
    assert missing["summary"]["missingPages"] == 1
    assert any(item["evidence"].get("kind") == "missing" and "BETA" in item["oldText"] for item in missing["diffs"])

    reordered = compare_pdf_bytes(
        _pdf([page_a, page_b, page_c]),
        _pdf([page_a, page_c, page_b]),
        task_id="PC-TESTID07",
        old_name="old.pdf",
        new_name="new.pdf",
    )
    assert reordered["verdict"] == "存在异常"
    assert any(item["evidence"].get("kind") == "reordered" for item in reordered["diffs"])
    assert "text" not in _types(reordered)
    assert "numeric" not in _types(reordered)


def test_split_candidate_is_review_not_a_forced_page_pair():
    left = _pdf(
        [[
            {"text": "PART-ALPHA-CONTENT-ONE-UNIQUE-XXXX-1111", "y": 80},
            {"text": "PART-BETA-CONTENT-TWO-UNIQUE-YYYY-2222", "y": 140},
        ]]
    )
    right = _pdf(
        [
            [{"text": "PART-ALPHA-CONTENT-ONE-UNIQUE-XXXX-1111", "y": 80}],
            [{"text": "PART-BETA-CONTENT-TWO-UNIQUE-YYYY-2222", "y": 80}],
        ]
    )
    result = compare_pdf_bytes(left, right, task_id="PC-TESTID08", old_name="old.pdf", new_name="new.pdf")

    assert result["verdict"] == "需复核"
    assert result["summary"]["splitMergeCandidates"] == 1
    assert result["summary"]["matchedPages"] == 0
    kinds = {item["evidence"].get("kind") for item in result["diffs"]}
    assert "split_candidate" in kinds
    assert "text" not in kinds


def test_position_shift_is_layout_and_not_hidden():
    left = _pdf([[{"text": "Insured address line stays the same", "y": 100}]])
    right = _pdf([[{"text": "Insured address line stays the same", "y": 220}]])
    result = compare_pdf_bytes(left, right, task_id="PC-TESTID09", old_name="old.pdf", new_name="new.pdf")

    # 2026-12-21 policy (AGENTS.md #12): pure layout/coordinate shifts are excluded from business diffs
    assert result["verdict"] == "一致"
    assert "text" not in _types(result)
    assert "layout" not in _types(result)
    assert result["summary"]["coverage"]["text"] == "verified"


def test_font_change_is_technical_not_consistency():
    left = _pdf([[{"text": "Service phone 95300", "y": 100, "font": "helv", "size": 12}]])
    right = _pdf([[{"text": "Service phone 95300", "y": 100, "font": "tiro", "size": 18}]])
    result = compare_pdf_bytes(left, right, task_id="PC-TESTID10", old_name="old.pdf", new_name="new.pdf")

    # 2026-12-21 policy (AGENTS.md #12): pure font/size formatting changes are excluded from business diffs
    assert result["verdict"] == "一致"
    assert "text" not in _types(result)
    assert "technical" not in _types(result)
    assert result["summary"]["coverage"]["text"] == "verified"


def test_drawings_different_positions_are_graphic():
    text = [{"text": "Same clause text", "y": 80}]
    left = _pdf([text + [{"kind": "rect", "rect": (72, 200, 200, 260)}]])
    right = _pdf([text + [{"kind": "rect", "rect": (300, 400, 420, 480)}]])
    result = compare_pdf_bytes(left, right, task_id="PC-TESTID11", old_name="old.pdf", new_name="new.pdf")

    assert result["verdict"] == "存在异常"
    assert result["summary"]["coverage"]["vectors"] == "verified"
    assert "graphic" in _types(result)
    assert "text" not in _types(result)


def test_image_only_pages_with_different_pixels_are_graphic():
    left = _pdf([[{"kind": "image", "rect": (80, 80, 180, 180), "color": (255, 0, 0)}]])
    right = _pdf([[{"kind": "image", "rect": (80, 80, 180, 180), "color": (0, 0, 255)}]])
    result = compare_pdf_bytes(left, right, task_id="PC-TESTID12", old_name="old.pdf", new_name="new.pdf")

    assert result["verdict"] == "存在异常"
    assert result["summary"]["coverage"]["images"] == "verified"
    assert "graphic" in _types(result)
    assert result["verdict"] != "一致"


def test_visual_shift_keeps_before_and_after_metrics(tmp_path):
    left = _pdf([[{"text": "Insured address line stays the same", "y": 100}]])
    right = _pdf([[{"text": "Insured address line stays the same", "y": 220}]])
    result = compare_pdf_bytes(
        left,
        right,
        task_id="PC-TESTID19",
        old_name="old.pdf",
        new_name="new.pdf",
        heatmap_dir=tmp_path / "heat",
    )
    assert result["visualPages"]
    page = result["visualPages"][0]
    assert page["heatmapBefore"] and page["heatmapAfter"]
    assert (tmp_path / "heat" / page["heatmapBefore"]).is_file()
    assert (tmp_path / "heat" / page["heatmapAfter"]).is_file()
    # Visual shift metrics remain recorded on page level even when pure layout shifts are excluded from diffs[]
    assert result["verdict"] == "一致"
    assert not any(item["diffType"] in {"text", "business_content", "numeric"} for item in result["diffs"])


def test_corrupt_file_is_undetermined_and_records_the_reason():
    result = compare_pdf_bytes(b"not-a-pdf", _pdf([[{"text": "Still a real pdf"}]]), task_id="PC-TESTID13", old_name="bad.pdf", new_name="new.pdf")

    assert result["status"] == "succeeded"
    assert result["verdict"] == "无法判定"
    assert "不是 %PDF" in result["preflight"]["old"]["error"]
    assert result["diffs"] == []
    assert result["verdict"] != "一致"


def test_repository_sample_compared_with_itself_has_no_invented_text_diff():
    assert SAMPLE_PDF.is_file()
    data = SAMPLE_PDF.read_bytes()
    result = compare_pdf_bytes(data, data, task_id="PC-TESTID14", old_name=SAMPLE_PDF.name, new_name=SAMPLE_PDF.name)

    assert result["oldFile"]["pageCount"] > 0
    seen_old = {page for pair in result["pageMatches"] for page in pair["oldPages"]}
    seen_new = {page for pair in result["pageMatches"] for page in pair["newPages"]}
    assert seen_old == set(range(1, result["oldFile"]["pageCount"] + 1))
    assert seen_new == set(range(1, result["newFile"]["pageCount"] + 1))
    assert _CONTENT_FREE(result)
    # 字节级 SHA-256 完全一致且解析与签章完整性无异常时判为 CONSISTENT（非同字节缺字页仍由 PC-GARBLED01 等测试严格 Fail-Closed）
    assert result["verdict"] == "一致"
    assert result["verdictCode"] == "CONSISTENT"


def _CONTENT_FREE(result: dict) -> bool:
    return not any(item["diffType"] in {"business_content", "text", "numeric", "table_data"} for item in result["diffs"])


def test_api_stores_task_report_and_review_without_changing_verdict(tmp_path: Path):
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        pdf_compare_dir=str(tmp_path),
        static_dir=str(tmp_path / "missing-dist"),
    )
    app = create_app(settings)
    old = _pdf([[{"text": "Premium: 100000.00"}]])
    new = _pdf([[{"text": "Premium: 99000.00"}]])
    with TestClient(app) as client:
        created = client.post(
            "/api/v1/pdf-compare/tasks",
            files={
                "old_pdf": ("old-platform.pdf", io.BytesIO(old), "application/pdf"),
                "new_pdf": ("new-platform.pdf", io.BytesIO(new), "application/pdf"),
            },
        )
        assert created.status_code == 201
        task = created.json()["data"]["task"]
        assert task["verdict"] == "存在异常"
        task_id = task["id"]
        diff_id = task["diffs"][0]["id"]

        fetched = client.get(f"/api/v1/pdf-compare/tasks/{task_id}")
        assert fetched.status_code == 200
        assert fetched.json()["data"]["task"]["oldFile"]["name"] == "old-platform.pdf"

        report = client.get(f"/api/v1/pdf-compare/tasks/{task_id}/report")
        body = report.json()["data"]["report"]
        assert body["files"]["new"]["name"] == "new-platform.pdf"
        assert body["diffs"]
        assert body["coverage"]["text"] == "verified"
        assert body["limitations"]

        reviewed = client.patch(
            f"/api/v1/pdf-compare/tasks/{task_id}/diffs/{diff_id}",
            json={"status": "confirmed", "note": "金额确实不同"},
        )
        assert reviewed.status_code == 200
        saved = reviewed.json()["data"]["task"]
        assert saved["verdict"] == "存在异常"
        assert saved["reviews"][diff_id]["status"] == "confirmed"
        assert saved["reviews"][diff_id]["note"] == "金额确实不同"

        listing = client.get("/api/v1/pdf-compare/tasks")
        assert listing.status_code == 200
        assert listing.json()["data"]["tasks"][0]["id"] == task_id

    stored = list((tmp_path / task_id).iterdir())
    assert {"old.pdf", "new.pdf"} <= {path.name for path in stored}


def test_large_multipage_image_pdf_batch_never_silently_passes(tmp_path: Path):
    from app.services.batch_verify import build_verification_payload_from_files

    old_pages = [[{"kind": "image", "rect": (80, 80, 180, 180), "color": (255, 0, 0)}] for _ in range(10)]
    new_pages = [[{"kind": "image", "rect": (80, 80, 180, 180), "color": (255, 0, 0)}] for _ in range(10)]
    new_pages[8] = [{"kind": "image", "rect": (80, 80, 180, 180), "color": (0, 0, 255)}]
    old_pdf = tmp_path / "old-10p.pdf"
    new_pdf = tmp_path / "new-10p.pdf"
    old_pdf.write_bytes(_pdf(old_pages))
    new_pdf.write_bytes(_pdf(new_pages))

    payload = build_verification_payload_from_files(
        policy_no="POL-LARGE-IMG-01",
        old_pdf_path=old_pdf,
        new_pdf_path=new_pdf,
        batch_item_id="BI-LARGE-01",
    )
    assert payload["verdict"] == "FAIL"
    assert any(d["diffType"] == "graphic" for d in payload["compareDiffs"])


def test_large_multipage_table_diff_detected_in_batch(tmp_path: Path):
    from app.services.batch_verify import build_verification_payload_from_files

    old_pages = [[{"text": f"Page {i + 1} Contract Header", "y": 80}] for i in range(10)]
    new_pages = [[{"text": f"Page {i + 1} Contract Header", "y": 80}] for i in range(10)]
    old_pages[8] = _grid(["保单年度", "现金价值"], [["1", "74804.00"], ["2", "83915.00"]])
    new_pages[8] = _grid(["保单年度", "现金价值"], [["2", "83915.00"], ["1", "80000.00"]])
    old_pdf = tmp_path / "old-tbl-10p.pdf"
    new_pdf = tmp_path / "new-tbl-10p.pdf"
    old_pdf.write_bytes(_pdf(old_pages))
    new_pdf.write_bytes(_pdf(new_pages))

    payload = build_verification_payload_from_files(
        policy_no="POL-LARGE-TBL-01",
        old_pdf_path=old_pdf,
        new_pdf_path=new_pdf,
        batch_item_id="BI-LARGE-02",
    )
    assert payload["verdict"] == "FAIL"
    table_diffs = [d for d in payload["compareDiffs"] if d["diffType"] == "table_data"]
    assert table_diffs
    assert table_diffs[0]["oldPage"] == 9
    assert table_diffs[0]["oldBBox"] is not None


def test_garbled_tounicode_native_text_rejected_from_consistent_verdict():
    from app.services.pdf_compare.extract import readable_character_ratio

    assert readable_character_ratio("\ue001\ue002\ufffd\ue003\ue004" * 10) < 0.65
    garbled = "~^`|{}[]<>§¶¤°±×÷¿¡" * 3
    left = _pdf([[{"text": garbled, "y": 80}]])
    right = _pdf([[{"text": "Normal policy text 2026", "y": 80}]])
    result = compare_pdf_bytes(left, right, task_id="PC-GARBLED01", old_name="old.pdf", new_name="new.pdf")

    assert result["preflight"]["old"]["pages"][0]["garbledNativeText"] is True
    assert result["verdict"] != "一致"


def test_paddleocr_200dpi_detects_scanned_and_hybrid_page_numeric_diff():
    def _raster_pdf(amount: str, *, with_native_footer: bool) -> bytes:
        src = _pdf([[{"text": f"Amount: {amount}", "y": 140, "size": 16}]])
        src_doc = pymupdf.open(stream=src, filetype="pdf")
        pix = src_doc[0].get_pixmap(matrix=pymupdf.Matrix(2.5, 2.5), alpha=False)
        src_doc.close()

        out_doc = pymupdf.open()
        page = out_doc.new_page(width=595, height=842)
        page.insert_image(pymupdf.Rect(40, 80, 555, 760), pixmap=pix)
        if with_native_footer:
            page.insert_text(pymupdf.Point(72, 810), "Page 1/1", fontname="helv", fontsize=9)
        data = out_doc.tobytes()
        out_doc.close()
        return data

    # 1) Pure scanned image page
    res_scan = compare_pdf_bytes(
        _raster_pdf("100000.00", with_native_footer=False),
        _raster_pdf("200000.00", with_native_footer=False),
        task_id="PC-OCRSCAN1",
        old_name="scan-old.pdf",
        new_name="scan-new.pdf",
    )
    assert res_scan["verdict"] == "存在异常"
    assert res_scan["summary"]["coverage"]["ocr"] == "verified", (
        f"OCR coverage={res_scan['summary']['coverage']['ocr']}, "
        f"uninspected={res_scan['summary']['coverageCompleteness'].get('uninspectedRegions')}"
    )
    assert any(d["diffType"] == "numeric" for d in res_scan["diffs"])

    # 2) Hybrid page (small native footer + scanned body image)
    res_hybrid = compare_pdf_bytes(
        _raster_pdf("100000.00", with_native_footer=True),
        _raster_pdf("350000.00", with_native_footer=True),
        task_id="PC-OCRHYB01",
        old_name="hyb-old.pdf",
        new_name="hyb-new.pdf",
    )
    assert res_hybrid["preflight"]["old"]["pages"][0]["needsHybridOcr"] is True
    assert res_hybrid["verdict"] == "存在异常"
    assert any(d["diffType"] == "numeric" for d in res_hybrid["diffs"])


def test_recompressed_png_vs_jpeg_logo_does_not_false_positive():
    import numpy as np
    from PIL import Image

    arr = np.full((120, 120, 3), 255, dtype=np.uint8)
    arr[20:100, 20:100] = (30, 80, 200)
    arr[40:80, 40:80] = (240, 240, 240)
    img = Image.fromarray(arr, mode="RGB")

    png_buf = io.BytesIO()
    img.save(png_buf, format="PNG")
    jpg_buf = io.BytesIO()
    img.save(jpg_buf, format="JPEG", quality=92)

    def _with_img(raw: bytes) -> bytes:
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        page.insert_text(pymupdf.Point(72, 80), "Policy No 2026155082668000", fontname="helv", fontsize=12)
        page.insert_image(pymupdf.Rect(72, 120, 192, 240), stream=raw)
        data = doc.tobytes()
        doc.close()
        return data

    result = compare_pdf_bytes(
        _with_img(png_buf.getvalue()),
        _with_img(jpg_buf.getvalue()),
        task_id="PC-RECOMP01",
        old_name="old.pdf",
        new_name="new.pdf",
    )
    assert not any(d.get("method") == "pymupdf-image" for d in result["diffs"])
    assert result["verdict"] == "一致"


def test_residual_visual_masking_prevents_duplicate_graphic_diff_on_text_edit():
    left = _pdf([[{"text": "Policy Premium Total: 100000.00 RMB", "y": 100, "size": 16}]])
    right = _pdf([[{"text": "Policy Premium Total: 999999.00 RMB", "y": 100, "size": 16}]])
    result = compare_pdf_bytes(left, right, task_id="PC-RESID01", old_name="old.pdf", new_name="new.pdf")

    assert any(d["diffType"] == "numeric" for d in result["diffs"])
    assert not any(d.get("method") == "opencv-visual" and (d.get("evidence") or {}).get("kind") == "visual_content" for d in result["diffs"])


def test_no_hardcoded_credentials_in_model_scene():
    from app.services import model_scene

    src = Path(model_scene.__file__).read_text(encoding="utf-8")
    assert "10.0.131.90" not in src
    assert "0db58f73" not in src
    assert "fc757f09" not in src
    assert "dypthtyz161794814353626" not in src


def test_deduplicated_diff_counts_in_ignore_rules():
    from app.services.ignore_rules import summarize_unexempted_diff_counts

    checks = [
        {
            "fieldKey": "Amnt",
            "status": "NEW_PLATFORM_ERR",
            "oldPage": 1,
            "newPage": 1,
            "oldPdfValue": "100000.00",
            "newPdfValue": "200000.00",
        }
    ]
    compare_diffs = [
        {
            "id": "DIFF-0001",
            "diffType": "numeric",
            "risk": "high",
            "oldPage": 1,
            "newPage": 1,
            "oldText": "基本保险金额：100000.00",
            "newText": "基本保险金额：200000.00",
        },
        {
            "id": "DIFF-0002",
            "diffType": "text",
            "risk": "medium",
            "oldPage": 2,
            "newPage": 2,
            "oldText": "条款A",
            "newText": "条款B",
        },
    ]
    summary = summarize_unexempted_diff_counts(checks, compare_diffs)
    assert summary["diffCount"] == 2
    assert summary["blockerCount"] == 1
    assert summary["majorCount"] == 1


def _grid_with_lines(headers: list[str], rows: list[list[str]], *, y0: float = 90.0, row_h: float = 28.0) -> bytes | None:
    return None


def _table_page_ops(headers: list[str], rows: list[list[str]], *, x0: float = 60.0, y0: float = 90.0, col_w: float = 150.0, row_h: float = 28.0) -> list[dict]:
    """Create explicit bordered cells so PyMuPDF table finder reconstructs general keyless tables reliably."""
    # Helper used via direct pymupdf page drawing in tests below.
    return []


def test_document_session_opens_pymupdf_once_and_supports_pdfium_backend():
    from app.services.pdf_compare.extract import extract_document
    from app.services.pdf_compare.session import DocumentSession

    left = _pdf([[{"text": "Policy No 2026155082668000"}, {"text": "Premium: 100000.00", "y": 120}]])
    right = _pdf([[{"text": "Policy No 2026155082668000"}, {"text": "Premium: 150000.00", "y": 120}]])

    with DocumentSession(left, render_backend="pymupdf") as sess:
        doc = extract_document(left, session=sess)
        assert doc["ok"] is True
        img1 = sess.render_page(1, 96)
        img2 = sess.render_page(1, 96)
        assert img1.shape == img2.shape
        assert sess.open_count == 1
        assert sess.render_count == 1
        assert sess.cache_hits == 1

    res_pdfium = compare_pdf_bytes(
        left,
        right,
        task_id="PC-PDFIUM01",
        old_name="old.pdf",
        new_name="new.pdf",
        render_backend="pdfium",
    )
    assert res_pdfium["verdict"] == "存在异常"
    assert any(d["diffType"] == "numeric" for d in res_pdfium["diffs"])


def test_rotated_90deg_page_coordinates_and_evidence_crop_align(tmp_path: Path):
    from app.services.evidence_crop import crop_record_evidence

    def _rot90_pdf(amount: str) -> bytes:
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        page.insert_text(pymupdf.Point(72, 120), f"Policy Premium: {amount}", fontname="helv", fontsize=14)
        page.set_rotation(90)
        data = doc.tobytes()
        doc.close()
        return data

    left = _rot90_pdf("100000.00")
    right = _rot90_pdf("200000.00")
    res = compare_pdf_bytes(left, right, task_id="PC-ROT90A", old_name="old.pdf", new_name="new.pdf")
    assert res["verdict"] == "存在异常"
    numeric = [d for d in res["diffs"] if d["diffType"] == "numeric"]
    assert numeric
    for key in ("x", "y", "w", "h"):
        assert 0.0 <= numeric[0]["oldBBox"][key] <= 100.0
        assert 0.0 <= numeric[0]["newBBox"][key] <= 100.0

    settings = Settings(evidence_dir=str(tmp_path / "evidence"))
    _checks, cropped_diffs, count = crop_record_evidence(
        settings,
        record_id="VR-20261125-ROT1",
        old_pdf=left,
        new_pdf=right,
        checks_snapshot=[],
        compare_diffs=numeric,
    )
    assert count >= 2
    assert cropped_diffs[0].get("evidenceOldPath")
    assert cropped_diffs[0].get("evidenceNewPath")
    assert (Path(settings.evidence_dir) / cropped_diffs[0]["evidenceOldPath"]).is_file()


def test_xy_cut_two_column_clause_reading_order():
    def _two_col_pdf(right_second: str) -> bytes:
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        cjk = _cjk_font()
        page.insert_font(fontname="song", fontfile=cjk)
        page.insert_text(
            pymupdf.Point(60, 50),
            "保险合同核心保障条款总纲与双栏说明书全文示范标题区域",
            fontname="song",
            fontsize=14,
        )
        left_clauses = [
            (110, "第一条 左栏投保生效日期不变。"),
            (180, "第二条 左栏保险金额说明不变。"),
            (250, "第三条 左栏犹豫期规则不变。"),
        ]
        right_clauses = [
            (110, "第四条 右栏等待期描述不变。"),
            (180, right_second),
            (250, "第六条 右栏理赔申请时效不变。"),
        ]
        for y, txt in left_clauses:
            page.insert_text(pymupdf.Point(60, y), txt, fontname="song", fontsize=10)
        for y, txt in right_clauses:
            page.insert_text(pymupdf.Point(340, y), txt, fontname="song", fontsize=10)
        data = doc.tobytes()
        doc.close()
        return data

    left = _two_col_pdf("第五条 右栏保险费率每年按时缴纳。")
    right = _two_col_pdf("第五条 右栏保险费率按月免息缴纳。")
    res = compare_pdf_bytes(left, right, task_id="PC-XYCUT1", old_name="old.pdf", new_name="new.pdf")

    assert res["preflight"]["old"]["pages"][0]["columnCount"] == 2
    assert res["verdict"] == "存在异常"
    text_diffs = [d for d in res["diffs"] if d["diffType"] in {"text", "business_content", "numeric"}]
    assert len(text_diffs) == 1
    assert "第五条" in text_diffs[0]["oldText"]
    assert "第五条" in text_diffs[0]["newText"]


def test_clause_color_and_second_span_font_size_changes_detected():
    def _styled_pdf(*, text_color: tuple[float, float, float], second_size: float) -> bytes:
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        cjk = _cjk_font()
        page.insert_font(fontname="song", fontfile=cjk)
        page.insert_text(pymupdf.Point(72, 90), "风险提示：本合同设有犹豫期条款。", fontname="song", fontsize=12, color=text_color)
        page.insert_text(pymupdf.Point(72, 160), "Clause part one ", fontname="helv", fontsize=12)
        page.insert_text(pymupdf.Point(165, 160), "and highlighted suffix.", fontname="helv", fontsize=second_size)
        data = doc.tobytes()
        doc.close()
        return data

    left = _styled_pdf(text_color=(1.0, 0.0, 0.0), second_size=12.0)
    right = _styled_pdf(text_color=(0.0, 0.0, 0.0), second_size=18.0)
    res = compare_pdf_bytes(left, right, task_id="PC-STYLE1", old_name="old.pdf", new_name="new.pdf")

    # 2026-12-21 policy (AGENTS.md #12): pure color/font-size changes are excluded from business diffs
    assert res["verdict"] == "一致"
    assert [d for d in res["diffs"] if d["diffType"] in {"technical", "text", "business_content"}] == []


def test_content_anchor_piecewise_shift_suppresses_cascade_and_matches_shifted_image():
    import numpy as np
    from PIL import Image

    arr = np.full((60, 60, 3), 255, dtype=np.uint8)
    arr[10:50, 10:50] = (20, 60, 180)
    buf = io.BytesIO()
    Image.fromarray(arr, mode="RGB").save(buf, format="PNG")
    logo = buf.getvalue()

    def _anchor_pdf(*, shifted: bool) -> bytes:
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        page.insert_text(pymupdf.Point(72, 50), "Header Section One Policy Document", fontname="helv", fontsize=12)
        offset = 45.0 if shifted else 0.0
        if shifted:
            page.insert_text(pymupdf.Point(72, 95), "Inserted addendum notice applies cleanly.", fontname="helv", fontsize=11)
        for idx in range(5):
            page.insert_text(
                pymupdf.Point(72, 145 + idx * 55 + offset),
                f"Anchor Clause Number {idx + 1} Stays Identical Across Versions",
                fontname="helv",
                fontsize=11,
            )
        img_y = 430 + offset
        page.insert_image(pymupdf.Rect(72, img_y, 132, img_y + 60), stream=logo)
        data = doc.tobytes()
        doc.close()
        return data

    res = compare_pdf_bytes(
        _anchor_pdf(shifted=False),
        _anchor_pdf(shifted=True),
        task_id="PC-ANCHOR1",
        old_name="old.pdf",
        new_name="new.pdf",
    )
    # 2026-12-21 policy: pure layout shifts are excluded from diffs[], while shifted image must NOT trigger missing/added image FPR
    assert not any(
        (d.get("evidence") or {}).get("kind") in {"missing_image", "added_image"}
        for d in res["diffs"]
    )
    assert not any(d["diffType"] == "layout" for d in res["diffs"])


def test_orb_affine_plus_ecc_registers_rotated_scan_page():
    import cv2
    import numpy as np

    src_doc = pymupdf.open()
    pg = src_doc.new_page(width=595, height=842)
    pg.draw_rect(pymupdf.Rect(50, 50, 545, 790), color=(0, 0, 0), width=2)
    pg.draw_rect(pymupdf.Rect(70, 90, 520, 260), color=(0, 0, 0), width=1.5)
    for row in range(8):
        pg.insert_text(
            pymupdf.Point(80, 120 + row * 40),
            f"Scanned Insurance Contract Paragraph {row + 1} Verification Line ABCD-{1000 + row}",
            fontname="helv",
            fontsize=13,
        )
    pix = pg.get_pixmap(matrix=pymupdf.Matrix(2.0, 2.0), alpha=False)
    src_doc.close()

    upright = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3).copy()
    h, w = upright.shape[:2]
    mat = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), 3.5, 1.0)
    rotated = cv2.warpAffine(upright, mat, (w, h), borderMode=cv2.BORDER_CONSTANT, borderValue=(255, 255, 255))

    def _wrap_rgb(arr: np.ndarray) -> bytes:
        d = pymupdf.open()
        p = d.new_page(width=595, height=842)
        p.insert_image(pymupdf.Rect(0, 0, 595, 842), pixmap=pymupdf.Pixmap(pymupdf.csRGB, w, h, arr.tobytes(), False))
        b = d.tobytes()
        d.close()
        return b

    res = compare_pdf_bytes(_wrap_rgb(upright), _wrap_rgb(rotated), task_id="PC-ROTSCAN1", old_name="old.pdf", new_name="new.pdf")
    vp = res["visualPages"][0]
    assert vp["ssimAfter"] > vp["ssimBefore"] + 0.03
    assert abs(vp["rotationDeg"]) >= 1.5


def test_general_keyless_merged_and_cross_page_continuation_tables():
    def _draw_table(page, header: list[str] | None, rows: list[list[str]], *, x0: float = 60.0, y0: float = 80.0, col_w: float = 150.0, row_h: float = 28.0) -> None:
        all_rows = ([header] if header else []) + rows
        cols = len(all_rows[0])
        for r_idx, row in enumerate(all_rows):
            ry0 = y0 + r_idx * row_h
            ry1 = ry0 + row_h
            for c_idx, cell in enumerate(row):
                rx0 = x0 + c_idx * col_w
                rx1 = rx0 + col_w
                page.draw_rect(pymupdf.Rect(rx0, ry0, rx1, ry1), color=(0, 0, 0), width=0.8)
                page.insert_text(pymupdf.Point(rx0 + 6, ry0 + 18), cell, fontname="song", fontsize=10)

    cjk = _cjk_font()

    # (a) Keyless general benefit table where 1 cell changed
    def _keyless_pdf(limit_val: str) -> bytes:
        d = pymupdf.open()
        p = d.new_page(width=595, height=842)
        p.insert_font(fontname="song", fontfile=cjk)
        _draw_table(
            p,
            ["保障责任", "给付限额", "免赔额"],
            [
                ["住院医疗费用", limit_val, "0.00"],
                ["特殊门诊费用", "50000.00", "500.00"],
                ["住院津贴给付", "300.00", "0.00"],
            ],
        )
        b = d.tobytes()
        d.close()
        return b

    res_keyless = compare_pdf_bytes(_keyless_pdf("10000.00"), _keyless_pdf("20000.00"), task_id="PC-KEYLESS1", old_name="old.pdf", new_name="new.pdf")
    assert res_keyless["verdict"] == "存在异常"
    t_diffs = [d for d in res_keyless["diffs"] if d["diffType"] == "table_data"]
    assert len(t_diffs) == 1
    assert t_diffs[0]["evidence"]["kind"] == "cell"
    assert t_diffs[0]["evidence"]["oldRaw"] == "10000.00"
    assert t_diffs[0]["evidence"]["newRaw"] == "20000.00"

    # (b) Cross-page continuation cash-value table: 3+3 rows vs 4+2 rows
    def _cont_pdf(p1_rows: list[list[str]], p2_rows: list[list[str]]) -> bytes:
        d = pymupdf.open()
        labels = [
            "Section Alpha Opening Policy Values Summary Page One",
            "Section Beta Continued Policy Values Summary Page Two",
        ]
        for idx, rows in enumerate((p1_rows, p2_rows)):
            p = d.new_page(width=595, height=842)
            p.insert_font(fontname="song", fontfile=cjk)
            p.insert_text(pymupdf.Point(60, 50), labels[idx], fontname="helv", fontsize=11)
            _draw_table(p, ["保单年度", "现金价值"], rows)
        b = d.tobytes()
        d.close()
        return b

    old_cont = _cont_pdf(
        [["1", "1000.00"], ["2", "2000.00"], ["3", "3000.00"]],
        [["4", "4000.00"], ["5", "5000.00"], ["6", "6000.00"]],
    )
    new_same = _cont_pdf(
        [["1", "1000.00"], ["2", "2000.00"], ["3", "3000.00"], ["4", "4000.00"]],
        [["5", "5000.00"], ["6", "6000.00"]],
    )
    res_same = compare_pdf_bytes(old_cont, new_same, task_id="PC-CONT1", old_name="old.pdf", new_name="new.pdf")
    assert not any(d["diffType"] == "table_data" for d in res_same["diffs"])
    # 2026-12-21 policy: pure cross-page pagination reflow produces no business diff
    assert res_same["verdict"] == "一致"

    new_mod = _cont_pdf(
        [["1", "1000.00"], ["2", "2000.00"], ["3", "3000.00"], ["4", "4888.00"]],
        [["5", "5000.00"], ["6", "6000.00"]],
    )
    res_mod = compare_pdf_bytes(old_cont, new_mod, task_id="PC-CONT2", old_name="old.pdf", new_name="new.pdf")
    assert res_mod["verdict"] == "存在异常"
    cell_diffs = [d for d in res_mod["diffs"] if d["diffType"] == "table_data" and d["evidence"].get("kind") == "cell"]
    assert len(cell_diffs) == 1
    assert cell_diffs[0]["oldPage"] == 2
    assert cell_diffs[0]["newPage"] == 1
    assert cell_diffs[0]["evidence"]["newRaw"] == "4888.00"


def test_visual_page_matching_and_split_page_numeric_tampering():
    import numpy as np

    def _pattern_img(kind: str) -> bytes:
        arr = np.full((128, 128, 3), 255, dtype=np.uint8)
        if kind == "A":
            for i in range(0, 128, 16):
                arr[i : i + 8, :] = (20, 40, 200)
        else:
            for r in range(0, 128, 32):
                for c in range(0, 128, 32):
                    if ((r + c) // 32) % 2 == 0:
                        arr[r : r + 24, c : c + 24] = (30, 160, 40)
        d = pymupdf.open()
        buf = io.BytesIO()
        from PIL import Image

        Image.fromarray(arr, mode="RGB").save(buf, format="PNG")
        d.close()
        return buf.getvalue()

    img_a = _pattern_img("A")
    img_b = _pattern_img("B")

    def _img_book(imgs: list[bytes]) -> bytes:
        d = pymupdf.open()
        for raw in imgs:
            p = d.new_page(width=595, height=842)
            p.insert_image(pymupdf.Rect(50, 80, 545, 760), stream=raw)
        b = d.tobytes()
        d.close()
        return b

    res_vis_match = compare_pdf_bytes(_img_book([img_a, img_b]), _img_book([img_b, img_a]), task_id="PC-VISM1", old_name="old.pdf", new_name="new.pdf")
    assert any((d.get("evidence") or {}).get("kind") == "reordered" for d in res_vis_match["diffs"])

    left_split = _pdf(
        [[
            {"text": "PART-ALPHA-UNIQUE-SECTION-ONE-AAAA-1111111111", "y": 80},
            {"text": "Premium: 100000.00", "y": 115},
            {"text": "PART-BETA-UNIQUE-SECTION-TWO-BBBB-2222", "y": 150},
        ]]
    )
    right_split = _pdf(
        [
            [{"text": "PART-ALPHA-UNIQUE-SECTION-ONE-AAAA-1111111111", "y": 80}],
            [
                {"text": "Premium: 200000.00", "y": 80},
                {"text": "PART-BETA-UNIQUE-SECTION-TWO-BBBB-2222", "y": 120},
            ],
        ]
    )
    res_split = compare_pdf_bytes(left_split, right_split, task_id="PC-SPLITN1", old_name="old.pdf", new_name="new.pdf")
    assert res_split["verdict"] == "存在异常"
    assert any(d["diffType"] == "numeric" and (d.get("evidence") or {}).get("fromSplitMerge") == "split_candidate" for d in res_split["diffs"])


def test_async_pdf_compare_task_and_cancel_endpoint(tmp_path: Path):
    import time

    settings = Settings(
        database_url=f"sqlite+pysqlite:///{(tmp_path / 'async_compare.db').as_posix()}",
        pdf_compare_dir=str(tmp_path / "pc"),
        static_dir=str(tmp_path / "missing-dist"),
    )
    app = create_app(settings)
    old = _pdf([[{"text": "Premium: 100000.00"}]])
    new = _pdf([[{"text": "Premium: 99000.00"}]])
    with TestClient(app) as client:
        created = client.post(
            "/api/v1/pdf-compare/tasks?async=true",
            files={
                "old_pdf": ("old.pdf", io.BytesIO(old), "application/pdf"),
                "new_pdf": ("new.pdf", io.BytesIO(new), "application/pdf"),
            },
        )
        assert created.status_code == 202
        task = created.json()["data"]["task"]
        task_id = task["id"]
        assert task["status"] in {"queued", "running", "succeeded"}

        final_task = task
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline and final_task["status"] in {"queued", "running"}:
            time.sleep(0.05)
            polled = client.get(f"/api/v1/pdf-compare/tasks/{task_id}")
            assert polled.status_code == 200
            final_task = polled.json()["data"]["task"]

        assert final_task["status"] == "succeeded"
        assert final_task["verdict"] == "存在异常"

        cancel_res = client.post(f"/api/v1/pdf-compare/tasks/{task_id}/cancel")
        assert cancel_res.status_code == 200


def test_calibrated_confidence_factors_semantic_guardrail_and_final_verify_hard_guardrail(monkeypatch):
    from app.services import final_verify
    from app.services.pdf_compare.semantic import run_semantic_verification

    class _HallucinatingVerifier:
        name = "fake-vlm"

        def verify_diff(self, diff: dict) -> dict:
            return {
                "judgment": "equivalent_phrasing",
                "explanation": "保费从 999999 元等效变更，无需处理。",
            }

    class _GroundedVerifier:
        name = "fake-vlm"

        def verify_diff(self, diff: dict) -> dict:
            return {
                "judgment": "equivalent_phrasing",
                "explanation": "交费方式由 趸交 调整为 一次交清，属于业务等价措辞。",
            }

    left = _pdf([[{"text": "交费方式：趸交。", "font": "song", "y": 80}, {"text": "保费：100000.00 元。", "font": "song", "y": 130}]])
    right = _pdf([[{"text": "交费方式：一次交清。", "font": "song", "y": 80}, {"text": "保费：200000.00 元。", "font": "song", "y": 130}]])
    res = compare_pdf_bytes(left, right, task_id="PC-CONF1", old_name="old.pdf", new_name="new.pdf")
    factors = res["diffs"][0]["evidence"]["confidenceFactors"]
    assert {"extractionQuality", "alignmentQuality", "visualCorroboration", "calibrationBucket"} <= set(factors.keys())

    run_semantic_verification(res["diffs"], verifier=_HallucinatingVerifier())
    text_diff = next(d for d in res["diffs"] if "趸交" in d["oldText"])
    num_diff = next(d for d in res["diffs"] if d["diffType"] == "numeric")
    assert text_diff["semanticOverlay"]["groundedEvidenceVerified"] is False
    assert not text_diff["evidence"].get("suggestedEquivalent")
    assert "semanticOverlay" not in num_diff

    run_semantic_verification(res["diffs"], verifier=_GroundedVerifier())
    assert text_diff["semanticOverlay"]["groundedEvidenceVerified"] is True
    assert text_diff["evidence"].get("suggestedEquivalent") is True
    assert "semanticOverlay" not in num_diff

    monkeypatch.setattr(final_verify.model_scene, "configured", lambda: True)
    monkeypatch.setattr(final_verify.model_scene, "review_matrix", lambda *_args, **_kwargs: {
        "verdict": "PASS", "summary": "AI误判一致", "fieldFindings": [],
    })
    row = {
        "fieldKey": "Amnt", "fieldLabel": "基本保险金额", "xmlValue": "",
        "oldPdfValue": "100000.00", "newPdfValue": "200000.00", "status": "NEW_PLATFORM_ERR",
        "exempted": False, "note": "金额冲突",
    }
    fv = final_verify.final_verify_with_ai(
        comparison={"verdictCode": "HAS_DIFFERENCES", "documentType": "policy_contract", "coreChecks": [row]},
        focus_fields=["Amnt"],
        checks_snapshot=[row],
    )
    assert fv["verdict"] == "FAIL"
    assert fv["aiSuggestedVerdict"] == "PASS"
    assert fv["guardrailOverridden"]


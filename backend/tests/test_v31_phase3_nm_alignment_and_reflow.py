"""Engine v3.1 Phase 3 targeted tests: Bounded N:M Document Alignment, Content Conservation & Precision Localization.

Covers:
- AUD-P1-03: Bounded N:M alignment (3:1, 1:3, 2:3) + content consumption conservation rejecting
  duplicate redundant pages and unrelated inserted/deleted short pages from being absorbed into
  split/merge groups.
- AUD-P1-06: Column-gutter-aware `_merge_same_line_units` (tight 2-column layout must not
  cross-column concatenate) and exact source-page / bbox localization for cross-page stitched
  or reflowed single-digit edits (zero localization drift, zero spurious delete/insert shattering).
"""

from __future__ import annotations

import fitz

from app.services.pdf_compare.engine import compare_pdf_bytes
from app.services.pdf_compare.match import match_pages
from app.services.pdf_compare.normalize import normalize_text
from app.services.pdf_compare.reflow import _merge_same_line_units, diff_reflow_window


def _make_text_page(page_num: int, text: str, width: float = 595.0, height: float = 842.0) -> dict:
    norm = normalize_text(text)
    return {
        "pageNumber": page_num,
        "width": width,
        "height": height,
        "text": text,
        "normText": norm,
        "textExtractable": bool(norm),
        "imageCount": 0,
        "drawingCount": 0,
        "tables": [],
        "blocks": [
            {
                "text": text,
                "bbox": [50.0, 80.0, width - 50.0, 200.0],
                "lines": [
                    {
                        "text": text,
                        "bbox": [50.0, 80.0, width - 50.0, 100.0],
                        "spans": [
                            {
                                "text": text,
                                "bbox": [50.0, 80.0, width - 50.0, 100.0],
                                "size": 11.0,
                                "font": "SimSun",
                            }
                        ],
                    }
                ],
            }
        ],
    }


def test_phase3_rejects_duplicate_page_absorption_into_merge() -> None:
    """AUD-P1-03: A duplicate copy of page 1 appended as page 2 MUST be emitted as `missing`,
    NEVER absorbed into a 2:1 merge with new page 1.
    """
    p1_text = (
        "保险责任说明：在本合同有效期间内，若被保险人身故或全残，本公司按约定给付保险金。"
        "交费方式支持一次交清、三年交、五年交、十年交，犹豫期为十日，基本保险金额按合同约定确定。"
    )
    p3_text = (
        "责任免除条款：因投保人对被保险人的故意杀害、故意伤害或被保险人故意犯罪导致身故的，"
        "本公司不承担给付身故保险金或全残保险金的责任，本合同终止并按规定退还现金价值。"
    )
    old_pages = [
        _make_text_page(1, p1_text),
        _make_text_page(2, p1_text),  # Exact redundant duplicate page
        _make_text_page(3, p3_text),
    ]
    new_pages = [
        _make_text_page(1, p1_text),
        _make_text_page(2, p3_text),
    ]

    pairs = match_pages(old_pages, new_pages)
    relations = [p["relation"] for p in pairs]
    assert "merge_candidate" not in relations, f"Duplicate page must NOT be absorbed into merge_candidate: {pairs}"
    assert "nm_reflow_group" not in relations
    assert "missing" in relations, f"Duplicate extra page must be flagged as missing: {pairs}"


def test_phase3_rejects_unrelated_short_page_absorption() -> None:
    """AUD-P1-03: An inserted/deleted short page with unrelated content MUST NOT be absorbed into
    an adjacent 2:1 or 1:2 group even if the main page dominates combined length.
    """
    main_text = (
        "第一条 合同构成 本保险合同由保险单、保险条款、投保单以及与本合同有关的投保文件、"
        "合法有效的声明、批注、批单及其他书面协议构成。凡涉及本合同的约定，均应当采用书面形式。"
        "第二条 投保范围 本合同接受的被保险人投保年龄为出生满二十八日至七十五周岁，保险期间为终身。"
        "第三条 保险费交纳 投保人应当按照本合同约定的交费方式和交费期间按期交纳保险费。"
    )
    unrelated_short = "附加特别提示：本页为新增独立风险揭示声明，与主险条款内容无任何重叠。"
    old_pages = [
        _make_text_page(1, main_text),
        _make_text_page(2, unrelated_short),
    ]
    new_pages = [
        _make_text_page(1, main_text),
    ]

    pairs = match_pages(old_pages, new_pages)
    relations = {p["relation"] for p in pairs}
    assert "merge_candidate" not in relations, f"Unrelated short page was falsely absorbed: {pairs}"
    assert any(p["relation"] == "missing" and p["oldPage"] == 2 for p in pairs), f"Expected old page 2 missing: {pairs}"


def test_phase3_rejects_partial_duplicate_tail_page_absorption() -> None:
    """AUD-P1-03: A short redundant tail page whose text is already contained inside page 1 MUST
    be rejected by content consumption conservation (not falsely absorbed via `tail_contained`).
    """
    part_a = (
        "第一条 保险责任 本合同有效期间内，若被保险人身故，按基本保险金额、已交保费乘以对应比例、"
        "现金价值三者较大者给付身故保险金，同时本合同终止。交费方式分为一次交清、三年交、五年交、十年交。"
    )
    part_b = (
        "第二条 犹豫期及退保 自您签收本合同之日起有十日犹豫期，解除合同时扣除不超过十元工本费后退还全部保费。"
    )
    old_pages = [
        _make_text_page(1, part_a + part_b),
        _make_text_page(2, part_b),  # Duplicate excerpt already consumed by page 1!
    ]
    new_pages = [
        _make_text_page(1, part_a + part_b),
    ]

    pairs = match_pages(old_pages, new_pages)
    relations = {p["relation"] for p in pairs}
    assert "merge_candidate" not in relations, f"Partial duplicate tail page was falsely absorbed: {pairs}"
    assert any(p["relation"] == "missing" and p["oldPage"] == 2 for p in pairs), f"Expected duplicate tail page 2 missing: {pairs}"


def test_phase3_bounded_nm_3_to_1_merge_and_2_to_3_reflow() -> None:
    """AUD-P1-03: Genuine 3:1 merge and 2:3 cross-page reflow are accurately captured."""
    seg_a = (
        "【产品基本特征】一、身故保险金：若被保险人身故且未满十八周岁，按已交保险费与现金价值较大者给付。"
        "若于交费期满日之前且已满十八周岁身故，按已交保险费乘以到达年龄对应给付比例与现金价值较大者给付。"
    )
    seg_b = (
        "二、全残保险金：若被保险人全残且未满十八周岁，按已交保险费与现金价值较大者给付全残保险金。"
        "到达年龄对应给付比例为十八至四十周岁百分之一百六十、四十一至六十周岁百分之一百四十、六十一周岁及以上百分之一百二十。"
    )
    seg_c = (
        "三、犹豫期及退保：自签收本合同之日起有十日犹豫期，解除合同时扣除不超过十元工本费后退还全部已交保险费。"
        "犹豫期后解除合同的，自收到解除合同通知书之日起三十日内退还本合同现金价值，可能会遭受一定损失。"
    )

    # Case 1: 3:1 merge (3 short landscape pages -> 1 dense portrait page)
    pairs_3_1 = match_pages(
        [_make_text_page(1, seg_a), _make_text_page(2, seg_b), _make_text_page(3, seg_c)],
        [_make_text_page(1, seg_a + seg_b + seg_c)],
    )
    assert len(pairs_3_1) == 1, f"Expected single 3:1 merge group, got: {pairs_3_1}"
    assert pairs_3_1[0]["relation"] == "merge_candidate"
    assert pairs_3_1[0]["oldPages"] == [1, 2, 3]
    assert pairs_3_1[0]["newPages"] == [1]
    assert pairs_3_1[0]["confident"] is False

    # Case 2: 2:3 bounded N:M reflow (no single 1:1 / 1:2 boundary aligns cleanly)
    mid_1 = seg_b[: len(seg_b) // 2]
    mid_2 = seg_b[len(seg_b) // 2 :]
    old_2 = [
        _make_text_page(1, seg_a + mid_1),
        _make_text_page(2, mid_2 + seg_c),
    ]
    new_3 = [
        _make_text_page(1, seg_a[: int(len(seg_a) * 0.72)]),
        _make_text_page(2, seg_a[int(len(seg_a) * 0.72) :] + seg_b + seg_c[: int(len(seg_c) * 0.28)]),
        _make_text_page(3, seg_c[int(len(seg_c) * 0.28) :]),
    ]
    pairs_2_3 = match_pages(old_2, new_3)
    assert any(
        p["relation"] == "nm_reflow_group" and p["oldPages"] == [1, 2] and p["newPages"] == [1, 2, 3]
        for p in pairs_2_3
    ), f"Expected bounded 2:3 nm_reflow_group, got: {pairs_2_3}"


def test_phase3_column_gutter_blocks_cross_column_merge() -> None:
    """AUD-P1-06: Two-column layout with tight 14pt horizontal gutter across stacked rows must NOT
    merge left-column and right-column text onto the same line, while genuine inline fragments still merge.
    """
    units: list[dict] = []
    # 4 stacked two-column rows with a tight 14pt gutter between x=260 and x=274
    for row_idx in range(4):
        y0 = 100.0 + row_idx * 22.0
        y1 = y0 + 14.0
        left_txt = f"左栏第{row_idx + 1}条保险责任约定内容"
        right_txt = f"右栏第{row_idx + 1}条责任免除说明内容"
        units.append(
            {
                "text": left_txt,
                "norm": normalize_text(left_txt),
                "bbox": [40.0, y0, 260.0, y1],
                "size": 10.5,
                "font": "SimSun",
                "pageNumber": 1,
                "pageSize": (595.0, 842.0),
            }
        )
        units.append(
            {
                "text": right_txt,
                "norm": normalize_text(right_txt),
                "bbox": [274.0, y0, 520.0, y1],
                "size": 10.5,
                "font": "SimSun",
                "pageNumber": 1,
                "pageSize": (595.0, 842.0),
            }
        )
    # Also add an inline split fragment on row 5 (only 4pt gap, does NOT cross gutter x=[260, 274])
    units.append(
        {
            "text": "合计基本保额：",
            "norm": normalize_text("合计基本保额："),
            "bbox": [40.0, 210.0, 120.0, 224.0],
            "size": 10.5,
            "font": "SimSun",
            "pageNumber": 1,
            "pageSize": (595.0, 842.0),
        }
    )
    units.append(
        {
            "text": "100,000元",
            "norm": normalize_text("100,000元"),
            "bbox": [124.0, 210.0, 190.0, 224.0],
            "size": 10.5,
            "font": "SimSun",
            "pageNumber": 1,
            "pageSize": (595.0, 842.0),
        }
    )

    merged = _merge_same_line_units(units)
    merged_texts = [u["text"] for u in merged]
    for row_idx in range(4):
        assert any(t == f"左栏第{row_idx + 1}条保险责任约定内容" for t in merged_texts), (
            f"Left column row {row_idx + 1} was falsely merged across gutter: {merged_texts}"
        )
        assert any(t == f"右栏第{row_idx + 1}条责任免除说明内容" for t in merged_texts), (
            f"Right column row {row_idx + 1} was falsely merged across gutter: {merged_texts}"
        )
    assert any("合计基本保额：" in t and "100,000元" in t for t in merged_texts), (
        f"Legitimate inline fragment failed to merge: {merged_texts}"
    )


def test_phase3_cross_page_stitched_edit_localizes_to_exact_source_page() -> None:
    """AUD-P1-06: When a paragraph is stitched across old pages 6 and 7 and a digit on page 7
    changes in new page 4, the emitted diff MUST localize to oldPage=7 (not drift to oldPage=6)
    with a single cohesive replace diff and zero delete/insert shattering.
    """
    def _build_page(pno: int, lines: list[tuple[str, list[float]]]) -> dict:
        blocks = []
        full_text = "\n".join(t for t, _ in lines)
        for txt, box in lines:
            norm = normalize_text(txt)
            blocks.append(
                {
                    "text": txt,
                    "norm": norm,
                    "bbox": box,
                    "clauses": [
                        {
                            "text": txt,
                            "norm": norm,
                            "bbox": box,
                            "size": 10.5,
                            "font": "SimSun",
                            "source": "native",
                        }
                    ],
                }
            )
        return {
            "pageNumber": pno,
            "width": 595.0,
            "height": 842.0,
            "text": full_text,
            "normText": normalize_text(full_text),
            "textExtractable": True,
            "blocks": blocks,
        }

    old_p6 = _build_page(
        6,
        [
            ("注：1. 假设保费交纳发生于保单年度初，身故、全残保险金及现金价值均为保单年度末数据，", [50.0, 740.0, 540.0, 756.0]),
        ],
    )
    old_p7 = _build_page(
        7,
        [
            ("年度内的数据您可以向本公司查询，犹豫期为10日，退保手续需在30日内办理完成。", [50.0, 80.0, 540.0, 96.0]),
        ],
    )
    new_p4 = _build_page(
        4,
        [
            (
                "注：1. 假设保费交纳发生于保单年度初，身故、全残保险金及现金价值均为保单年度末数据，"
                "年度内的数据您可以向本公司查询，犹豫期为15日，退保手续需在30日内办理完成。",
                [50.0, 620.0, 540.0, 650.0],
            ),
        ],
    )

    diffs, audit = diff_reflow_window(
        {6: old_p6, 7: old_p7},
        {4: new_p4},
        {"oldPages": [6, 7], "newPages": [4], "splitMergeKind": "merge_candidate"},
        old_to_new_hint={6: 4, 7: 4},
        new_to_old_hint={4: 6},
    )
    assert len(diffs) == 1, f"Expected 1 cohesive replace diff without shattering, got: {diffs}"
    d = diffs[0]
    assert d["oldPage"] == 7, f"Expected exact source page oldPage=7 (not drifted to 6), got: {d}"
    assert d["newPage"] == 4
    assert isinstance(d["oldBBox"], dict) and abs(float(d["oldBBox"]["y"]) - (80.0 / 842.0 * 100.0)) < 1.0, d["oldBBox"]
    assert audit is not None and audit["oldCrossPageStitches"] >= 1


def test_phase3_nm_reflow_group_end_to_end_pipeline() -> None:
    """Verify an actual 3-to-1 PDF merge flows cleanly through compare_pdf_bytes with honest coverage."""
    def _pdf_from_pages(texts: list[str], rect: tuple[float, float]) -> bytes:
        doc = fitz.open()
        for t in texts:
            pg = doc.new_page(width=rect[0], height=rect[1])
            pg.insert_textbox(fitz.Rect(40, 40, rect[0] - 40, rect[1] - 40), t, fontsize=10, fontname="helv")
        data = doc.tobytes()
        doc.close()
        return data

    p1 = "Section 1 Policy Benefits: The insured is covered for life protection with annual premium 100000 USD paid for 5 years. " * 3
    p2 = "Section 2 Disability Clause: Total permanent disability payout equals maximum of paid premium times factor or cash value. " * 3
    p3 = "Section 3 Surrender Terms: Cooling off period is 10 calendar days with full premium refund minus 10 USD handling fee. " * 3

    old_pdf = _pdf_from_pages([p1, p2, p3], (595, 420))
    new_pdf = _pdf_from_pages([p1 + "\n" + p2 + "\n" + p3.replace("10 calendar days", "15 calendar days")], (595, 842))

    res = compare_pdf_bytes(
        old_pdf,
        new_pdf,
        task_id="v31-phase3-3to1",
        old_name="old_3p.pdf",
        new_name="new_1p.pdf",
        document_type="general",
    )
    pairs = res["pageMatches"]
    assert any(p["relation"] == "merge_candidate" and p["oldPages"] == [1, 2, 3] and p["newPages"] == [1] for p in pairs), pairs
    # Must detect the 10 -> 15 calendar days change!
    assert any("15" in str(d.get("newText") or "") and "10" in str(d.get("oldText") or "") for d in res["diffs"]), res["diffs"]
    # Coverage contract must remain honest (visual cannot be full verified on a 3:1 reflow)
    assert res["summary"]["coverage"]["visual"] != "verified"

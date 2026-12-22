"""第五阶段：标注样本上的 Precision / Recall / 关键字段准确率。"""

from __future__ import annotations

from dataclasses import dataclass

from app.services.pdf_compare.engine import compare_pdf_bytes
from tests.test_pdf_compare import _grid, _pdf


@dataclass
class Detection:
    key: str
    matched: bool


def _signals(result: dict) -> set[str]:
    found: set[str] = set()
    for item in result["diffs"]:
        evidence = item.get("evidence") or {}
        found.add(f"type:{item['diffType']}")
        if evidence.get("kind"):
            found.add(f"kind:{evidence['kind']}")
        if evidence.get("year"):
            found.add(f"year:{evidence['year']}")
        if evidence.get("oldRaw") and evidence.get("newRaw"):
            found.add(f"cell:{evidence['oldRaw']}->{evidence['newRaw']}")
        if item["diffType"] == "numeric":
            found.add(f"numeric:{item.get('oldText')}->{item.get('newText')}")
        if item["diffType"] == "qr":
            found.add(f"qr:{item.get('oldText')}->{item.get('newText')}")
    found.add(f"verdict:{result['verdict']}")
    return found


def _score(required: set[str], forbidden: set[str], found: set[str]) -> dict[str, float]:
    tp = len(required & found)
    fn = len(required - found)
    fp = len(forbidden & found)
    precision = tp / (tp + fp) if (tp + fp) else 1.0
    recall = tp / (tp + fn) if (tp + fn) else 1.0
    return {
        "tp": float(tp),
        "fp": float(fp),
        "fn": float(fn),
        "precision": precision,
        "recall": recall,
        "f1": (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0,
    }


CASES = [
    {
        "id": "amount-date",
        "old": lambda: _pdf(
            [[
                {"text": "Premium: 100000.00", "y": 80},
                {"text": "Effective 2026-09-18", "y": 120},
            ]]
        ),
        "new": lambda: _pdf(
            [[
                {"text": "Premium: 100100.00", "y": 80},
                {"text": "Effective 2026-10-01", "y": 120},
            ]]
        ),
        "must": {"type:numeric", "verdict:存在异常"},
        "must_not": {"type:table_data", "verdict:一致"},
        "critical": ["type:numeric"],
    },
    {
        "id": "cash-year-align",
        "old": lambda: _pdf([[*_grid(["保单年度", "现金价值"], [["1", "74804.00"], ["2", "83915.00"]])]]),
        "new": lambda: _pdf([[*_grid(["保单年度", "现金价值"], [["2", "83915.00"], ["1", "80000.00"]])]]),
        "must": {"type:table_data", "year:1", "cell:74804.00->80000.00", "verdict:存在异常"},
        "must_not": {"cell:83915.00->83915.00", "verdict:一致"},
        "critical": ["year:1", "cell:74804.00->80000.00"],
    },
    {
        "id": "row-order-only",
        "old": lambda: _pdf([[*_grid(["保单年度", "现金价值"], [["1", "74804.00"], ["2", "83915.00"]])]]),
        "new": lambda: _pdf([[*_grid(["保单年度", "现金价值"], [["2", "83915"], ["1", "74804"]])]]),
        "must": {"kind:row_order", "verdict:需复核"},
        "must_not": {"type:table_data", "verdict:存在异常", "verdict:一致"},
        "critical": ["kind:row_order"],
    },
    {
        "id": "image-content",
        "old": lambda: _pdf([[{"kind": "image", "rect": (80, 80, 180, 180), "color": (255, 0, 0)}]]),
        "new": lambda: _pdf([[{"kind": "image", "rect": (80, 80, 180, 180), "color": (0, 0, 255)}]]),
        "must": {"type:graphic", "verdict:存在异常"},
        "must_not": {"verdict:一致"},
        "critical": ["type:graphic"],
    },
]


def _identical_bytes() -> bytes:
    return _pdf([[{"text": "Policy No 2026155082668000"}, {"text": "Premium: 100000.00", "y": 120}]])


CASES.append(
    {
        "id": "identical-text",
        "old": _identical_bytes,
        "new": _identical_bytes,
        "same_bytes": True,
        "must": {"verdict:一致"},
        "must_not": {"type:numeric", "type:table_data", "type:graphic", "verdict:存在异常"},
        "critical": ["verdict:一致"],
    }
)


def _styled_color_pdf(rgb: tuple[float, float, float]) -> bytes:
    import pymupdf
    from tests.test_pdf_compare import _cjk_font

    d = pymupdf.open()
    p = d.new_page(width=595, height=842)
    p.insert_font(fontname="song", fontfile=_cjk_font())
    p.insert_text(pymupdf.Point(72, 90), "重要提示：本合同等待期为90天。", fontname="song", fontsize=12, color=rgb)
    b = d.tobytes()
    d.close()
    return b


def _recompressed_logo_pdf(fmt: str) -> bytes:
    import io
    import numpy as np
    import pymupdf
    from PIL import Image

    arr = np.full((120, 120, 3), 255, dtype=np.uint8)
    arr[20:100, 20:100] = (30, 80, 200)
    buf = io.BytesIO()
    Image.fromarray(arr, mode="RGB").save(buf, format=fmt)
    d = pymupdf.open()
    p = d.new_page(width=595, height=842)
    p.insert_text(pymupdf.Point(72, 80), "Policy No 2026155082668000", fontname="helv", fontsize=12)
    p.insert_image(pymupdf.Rect(72, 120, 192, 240), stream=buf.getvalue())
    b = d.tobytes()
    d.close()
    return b


def _scaled_dim_pdf(w: float, h: float) -> bytes:
    import pymupdf

    d = pymupdf.open()
    p = d.new_page(width=w, height=h)
    p.insert_text(pymupdf.Point(w * 0.12, h * 0.10), "Policy No 2026155082668000", fontname="helv", fontsize=12)
    b = d.tobytes()
    d.close()
    return b


def _table_doc(rows_per_page: list[list[list[str]]], header: list[str]) -> bytes:
    import pymupdf
    from tests.test_pdf_compare import _cjk_font

    d = pymupdf.open()
    cjk = _cjk_font()
    for rows in rows_per_page:
        p = d.new_page(width=595, height=842)
        p.insert_font(fontname="song", fontfile=cjk)
        all_rows = [header] + rows
        for r_idx, row in enumerate(all_rows):
            ry0 = 90 + r_idx * 28
            for c_idx, cell in enumerate(row):
                rx0 = 60 + c_idx * 150
                p.draw_rect(pymupdf.Rect(rx0, ry0, rx0 + 150, ry0 + 28), color=(0, 0, 0), width=0.8)
                p.insert_text(pymupdf.Point(rx0 + 6, ry0 + 18), cell, fontname="song", fontsize=10)
    b = d.tobytes()
    d.close()
    return b


def _two_col_pdf(right_second: str) -> bytes:
    import pymupdf
    from tests.test_pdf_compare import _cjk_font

    d = pymupdf.open()
    p = d.new_page(width=595, height=842)
    p.insert_font(fontname="song", fontfile=_cjk_font())
    p.insert_text(pymupdf.Point(60, 50), "保险合同核心条款与双栏保障说明书总纲演示标题", fontname="song", fontsize=14)
    for y, txt in [
        (110, "第一条 左栏投保生效日期不变。"),
        (180, "第二条 左栏保险金额说明不变。"),
    ]:
        p.insert_text(pymupdf.Point(60, y), txt, fontname="song", fontsize=10)
    for y, txt in [
        (110, "第三条 右栏等待期描述不变。"),
        (180, right_second),
    ]:
        p.insert_text(pymupdf.Point(340, y), txt, fontname="song", fontsize=10)
    b = d.tobytes()
    d.close()
    return b


def _anchor_shift_pdf(shifted: bool) -> bytes:
    import pymupdf

    d = pymupdf.open()
    p = d.new_page(width=595, height=842)
    p.insert_text(pymupdf.Point(72, 50), "Header Policy Notice", fontname="helv", fontsize=12)
    off = 40.0 if shifted else 0.0
    for idx in range(5):
        p.insert_text(pymupdf.Point(72, 130 + idx * 55 + off), f"Identical Benchmark Clause {idx + 1} Body Text", fontname="helv", fontsize=11)
    b = d.tobytes()
    d.close()
    return b


CASES.extend(
    [
        {
            "id": "cross-generator-recompressed-logo-zero-fpr",
            "old": lambda: _recompressed_logo_pdf("PNG"),
            "new": lambda: _recompressed_logo_pdf("JPEG"),
            "must": {"verdict:一致"},
            "must_not": {"type:graphic", "verdict:存在异常"},
            "critical": ["verdict:一致"],
        },
        {
            "id": "cross-dimension-scaled-page-zero-fpr",
            "old": lambda: _scaled_dim_pdf(595.0, 842.0),
            "new": lambda: _scaled_dim_pdf(612.0, 792.0),
            "must": {"verdict:一致"},
            "must_not": {"type:numeric", "type:layout", "verdict:存在异常"},
            "critical": ["verdict:一致"],
        },
        {
            "id": "general-keyless-table-cell",
            "old": lambda: _table_doc([[["住院医疗费用", "10000.00", "0.00"], ["特殊门诊费用", "50000.00", "500.00"]]], ["保障责任", "给付限额", "免赔额"]),
            "new": lambda: _table_doc([[["住院医疗费用", "20000.00", "0.00"], ["特殊门诊费用", "50000.00", "500.00"]]], ["保障责任", "给付限额", "免赔额"]),
            "must": {"type:table_data", "cell:10000.00->20000.00", "verdict:存在异常"},
            "must_not": {"kind:missing_row", "kind:added_row", "verdict:一致"},
            "critical": ["cell:10000.00->20000.00"],
        },
        {
            "id": "cross-page-continuation-pagination-zero-table-fpr",
            "old": lambda: _table_doc([[["1", "1000.00"], ["2", "2000.00"]], [["3", "3000.00"], ["4", "4000.00"]]], ["保单年度", "现金价值"]),
            "new": lambda: _table_doc([[["1", "1000.00"], ["2", "2000.00"], ["3", "3000.00"]], [["4", "4000.00"]]], ["保单年度", "现金价值"]),
            "must": {"verdict:一致"},
            "must_not": {"type:table_data", "verdict:存在异常"},
            "critical": ["verdict:一致"],
        },
        {
            "id": "two-column-right-clause-edit",
            "old": lambda: _two_col_pdf("第四条 右栏保险费率每年按时缴纳。"),
            "new": lambda: _two_col_pdf("第四条 右栏保险费率按月免息缴纳。"),
            "must": {"type:business_content", "verdict:存在异常"},
            "must_not": {"verdict:一致"},
            "critical": ["type:business_content"],
        },
        {
            "id": "split-page-numeric-tampering",
            "old": lambda: _pdf([[{"text": "PART-ALPHA-UNIQUE-SECTION-ONE-AAAA-1111111111", "y": 80}, {"text": "Premium: 100000.00", "y": 115}, {"text": "PART-BETA-UNIQUE-SECTION-TWO-BBBB-2222", "y": 150}]]),
            "new": lambda: _pdf([[{"text": "PART-ALPHA-UNIQUE-SECTION-ONE-AAAA-1111111111", "y": 80}], [{"text": "Premium: 200000.00", "y": 80}, {"text": "PART-BETA-UNIQUE-SECTION-TWO-BBBB-2222", "y": 120}]]),
            "must": {"kind:split_candidate", "type:numeric", "verdict:存在异常"},
            "must_not": {"verdict:一致"},
            "critical": ["type:numeric"],
        },
        {
            "id": "anchor-band-shift-zero-numeric-fpr",
            "old": lambda: _anchor_shift_pdf(False),
            "new": lambda: _anchor_shift_pdf(True),
            "must": set(),
            "must_not": {"type:numeric", "type:layout", "verdict:存在异常"},
            "critical": [],
        },
        {
            "id": "emphasis-color-change",
            "old": lambda: _styled_color_pdf((1.0, 0.0, 0.0)),
            "new": lambda: _styled_color_pdf((0.0, 0.0, 0.0)),
            "must": {"verdict:一致"},
            "must_not": {"type:technical", "verdict:存在异常"},
            "critical": ["verdict:一致"],
        },
    ]
)


def test_corpus_precision_recall_and_critical_fields():
    totals = {"tp": 0.0, "fp": 0.0, "fn": 0.0}
    critical_hits = 0
    critical_total = 0
    duplicate_items = 0
    total_diffs = 0
    reports = []
    for index, case in enumerate(CASES, start=1):
        old_bytes = case["old"]()
        new_bytes = case["new"]() if not case.get("same_bytes") else old_bytes
        result = compare_pdf_bytes(
            old_bytes,
            new_bytes,
            task_id=f"PC-C{index:07X}",
            old_name=f"{case['id']}-old.pdf",
            new_name=f"{case['id']}-new.pdf",
        )
        seen_diff_keys = set()
        for item in result["diffs"]:
            total_diffs += 1
            sig = (item["diffType"], item.get("oldPage"), item.get("newPage"), item.get("oldText"), item.get("newText"))
            if sig in seen_diff_keys:
                duplicate_items += 1
            seen_diff_keys.add(sig)
        found = _signals(result)
        score = _score(set(case["must"]), set(case["must_not"]), found)
        totals["tp"] += score["tp"]
        totals["fp"] += score["fp"]
        totals["fn"] += score["fn"]
        for key in case["critical"]:
            critical_total += 1
            if key in found:
                critical_hits += 1
        reports.append((case["id"], score, sorted(set(case["must"]) - found), sorted(set(case["must_not"]) & found)))
        assert score["fn"] == 0, f"{case['id']} missed {set(case['must']) - found}; found={sorted(found)}"
        assert score["fp"] == 0, f"{case['id']} false positives {set(case['must_not']) & found}"

    precision = totals["tp"] / (totals["tp"] + totals["fp"]) if (totals["tp"] + totals["fp"]) else 1.0
    recall = totals["tp"] / (totals["tp"] + totals["fn"]) if (totals["tp"] + totals["fn"]) else 1.0
    critical_acc = critical_hits / critical_total if critical_total else 1.0
    duplicate_rate = duplicate_items / max(1, total_diffs)
    assert precision >= 0.95
    assert recall >= 0.95
    assert critical_acc >= 0.99
    assert duplicate_rate <= 0.03
    # Keep the measured numbers visible in pytest -s output.
    print(
        {
            "caseCount": len(CASES),
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "falsePositiveRate": round(1 - precision, 4),
            "falseNegativeRate": round(1 - recall, 4),
            "criticalFieldAccuracy": round(critical_acc, 4),
            "duplicateRate": round(duplicate_rate, 4),
            "cases": reports,
        }
    )

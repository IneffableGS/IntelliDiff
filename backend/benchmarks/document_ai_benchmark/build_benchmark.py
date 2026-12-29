"""Reproducible generator for the independent IntelliDiff Document AI Benchmark (Phase 4A).

Strictly separate from protected `backend/tests/ground_truth/baseline/`.
Synthesizes 8 canonical non-sensitive insurance/document PDF pairs + machine-readable
ground truth annotations (`ground_truth/*.json`), sample registry (`registry.json`),
and reproducible experiment config (`configs/experiments.json`).
"""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pymupdf
from PIL import Image, ImageDraw

BENCHMARK_ROOT = Path(__file__).resolve().parent


def _render_image_page(lines: list[str], *, noisy: bool = False, table_box: bool = False) -> bytes:
    bg = (232, 232, 232) if noisy else (255, 255, 255)
    fg = (75, 75, 75) if noisy else (10, 10, 10)
    img = Image.new("RGB", (800, 1000), color=bg)
    draw = ImageDraw.Draw(img)
    draw.rectangle([30, 30, 770, 950], outline=fg, width=2)
    if table_box:
        draw.rectangle([50, 110, 750, 420], outline=fg, width=2)
        for y in (170, 230, 290, 350):
            draw.line([50, y, 750, y], fill=fg, width=1)
        for x in (260, 500):
            draw.line([x, 110, x, 420], fill=fg, width=1)
    y_pos = 60
    for ln in lines:
        draw.text((65, y_pos), ln, fill=fg)
        y_pos += 52
    if noisy:
        for i in range(0, 800, 23):
            draw.line([i, 30, i + 10, 950], fill=(210, 210, 210), width=1)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _save_pdf(path: Path, page_specs: list[dict[str, Any]]) -> None:
    doc = pymupdf.open()
    for spec in page_specs:
        pg = doc.new_page(width=595, height=842)
        if spec["kind"] == "native":
            y = 70
            for ln in spec.get("lines") or []:
                pg.insert_text((50, y), ln, fontsize=11)
                y += 26
        elif spec["kind"] == "image":
            img_bytes = _render_image_page(
                spec.get("lines") or [],
                noisy=bool(spec.get("noisy")),
                table_box=bool(spec.get("tableBox")),
            )
            pg.insert_image(pymupdf.Rect(20, 20, 575, 822), stream=img_bytes)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    doc.close()


def _benchmark_definitions() -> list[dict[str, Any]]:
    return [
        # 1. Clean native vector policy (control: AI NOT needed!)
        {
            "sampleId": "DAI-BM-001",
            "scenario": "native_clean_policy",
            "title": "Clean Native Electronic Policy (Control)",
            "docType": "policy_contract",
            "pageCount": 2,
            "expectedDifficultPages": [],
            "oldPages": [
                {"kind": "native", "lines": ["PolicyNo: SYNTH20260001", "Product: RuiAn Whole Life", "SumAssured: 500,000.00 RMB", "WaitingPeriod: 90 days", "EffectiveDate: 2026-01-01"]},
                {"kind": "native", "lines": ["Clause 1: Death benefit equals 100% basic sum assured.", "Clause 2: Grace period is 60 days."]},
            ],
            "newPages": [
                {"kind": "native", "lines": ["PolicyNo: SYNTH20260001", "Product: RuiAn Whole Life", "SumAssured: 500,000.00 RMB", "WaitingPeriod: 90 days", "EffectiveDate: 2026-01-01"]},
                {"kind": "native", "lines": ["Clause 1: Death benefit equals 100% basic sum assured.", "Clause 2: Grace period is 60 days."]},
            ],
            "gt": {
                "pageCount": 2,
                "expectedDifficultPages": [],
                "referenceNewText": "PolicyNo: SYNTH20260001 Product: RuiAn Whole Life SumAssured: 500,000.00 RMB WaitingPeriod: 90 days EffectiveDate: 2026-01-01 Clause 1: Death benefit equals 100% basic sum assured. Clause 2: Grace period is 60 days.",
                "expectedNewFields": {"ContNo": "SYNTH20260001", "Amnt": "500,000.00", "CValiDate": "2026-01-01"},
                "expectedNewNumbers": ["500,000.00", "90", "100%", "60"],
                "expectedNewTableRows": [],
                "expectedDiffs": [],
                "pageSignals": {"old": {}, "new": {}},
                "simulatedResponses": {
                    "lightweight": {
                        "old": {
                            "1": {"lines": ["PolicyNo: SYNTH20260001", "Product: RuiAn Whole Life", "SumAssured: 500,000.00 RMB", "WaitingPeriod: 90 days", "EffectiveDate: 2026-01-01"]},
                            "2": {"lines": ["Clause 1: Death benefit equals 100% basic sum assured.", "Clause 2: Grace period is 60 days."]},
                        },
                        "new": {
                            "1": {"lines": ["PolicyNo: SYNTH20260001", "Product: RuiAn Whole Life", "SumAssured: 500,000.00 RMB", "WaitingPeriod: 90 days", "EffectiveDate: 2026-01-01"]},
                            "2": {"lines": ["Clause 1: Death benefit equals 100% basic sum assured.", "Clause 2: Grace period is 60 days."]},
                        },
                    },
                    "vl": {
                        "old": {
                            "1": {"lines": ["PolicyNo: SYNTH20260001", "Product: RuiAn Whole Life", "SumAssured: 500,000.00 RMB", "WaitingPeriod: 90 days", "EffectiveDate: 2026-01-01"]},
                            "2": {"lines": ["Clause 1: Death benefit equals 100% basic sum assured.", "Clause 2: Grace period is 60 days."]},
                        },
                        "new": {
                            "1": {"lines": ["PolicyNo: SYNTH20260001", "Product: RuiAn Whole Life", "SumAssured: 500,000.00 RMB", "WaitingPeriod: 90 days", "EffectiveDate: 2026-01-01"]},
                            "2": {"lines": ["Clause 1: Death benefit equals 100% basic sum assured.", "Clause 2: Grace period is 60 days."]},
                        },
                    },
                },
            },
        },
        # 2. Scanned image-only schedule with critical numeric diff
        {
            "sampleId": "DAI-BM-002",
            "scenario": "scanned_policy_numeric_diff",
            "title": "Scanned Policy Schedule with Amount & Waiting Period Diff",
            "docType": "policy_contract",
            "pageCount": 2,
            "expectedDifficultPages": [2],
            "oldPages": [
                {"kind": "native", "lines": ["PolicyNo: SYNTH20260002", "Insured: Zhang San", "PayYears: 10 years"]},
                {"kind": "image", "lines": ["SCHEDULE OF BENEFITS", "SumAssured: 100,000.00 RMB", "WaitingPeriod: 90 days"], "tableBox": True},
            ],
            "newPages": [
                {"kind": "native", "lines": ["PolicyNo: SYNTH20260002", "Insured: Zhang San", "PayYears: 10 years"]},
                {"kind": "image", "lines": ["SCHEDULE OF BENEFITS", "SumAssured: 200,000.00 RMB", "WaitingPeriod: 180 days"], "tableBox": True},
            ],
            "gt": {
                "pageCount": 2,
                "expectedDifficultPages": [2],
                "referenceNewText": "PolicyNo: SYNTH20260002 Insured: Zhang San PayYears: 10 years SCHEDULE OF BENEFITS SumAssured: 200,000.00 RMB WaitingPeriod: 180 days",
                "expectedNewFields": {"ContNo": "SYNTH20260002", "Amnt": "200,000.00"},
                "expectedNewNumbers": ["10", "200,000.00", "180"],
                "expectedNewTableRows": [],
                "expectedDiffs": [
                    {"diffId": "DIFF-002-AMNT", "oldToken": "100,000.00", "newToken": "200,000.00"},
                    {"diffId": "DIFF-002-WAIT", "oldToken": "90", "newToken": "180"},
                ],
                "pageSignals": {
                    "old": {"2": {"hasInsuranceCriticalContent": True, "localOcrBlocks": [{"text": "SCHEDULE OF BENEFITS", "confidence": 0.74}, {"text": "SumAssured: 100,000.00 RMB", "confidence": 0.76}]}},
                    "new": {"2": {"hasInsuranceCriticalContent": True, "localOcrBlocks": [{"text": "SCHEDULE OF BENEFITS", "confidence": 0.73}, {"text": "SumAssured: 200,000.00 RMB", "confidence": 0.75}]}},
                },
                "simulatedResponses": {
                    "lightweight": {
                        "old": {"2": {"lines": ["SCHEDULE OF BENEFITS", "SumAssured: 100,000.00 RMB", "WaitingPeriod: 90 days"], "confidence": 0.95}},
                        "new": {"2": {"lines": ["SCHEDULE OF BENEFITS", "SumAssured: 200,000.00 RMB", "WaitingPeriod: 180 days"], "confidence": 0.95}},
                    },
                    "vl": {
                        "old": {"2": {"lines": ["SCHEDULE OF BENEFITS", "SumAssured: 100,000.00 RMB", "WaitingPeriod: 90 days"], "confidence": 0.97}},
                        "new": {"2": {"lines": ["SCHEDULE OF BENEFITS", "SumAssured: 200,000.00 RMB", "WaitingPeriod: 180 days"], "confidence": 0.97}},
                    },
                },
            },
        },
        # 3. CMap / ToUnicode garbled liability clause
        {
            "sampleId": "DAI-BM-003",
            "scenario": "cmap_garbled_clause",
            "title": "CMap / ToUnicode Garbled Key Liability Clause",
            "docType": "product_manual",
            "pageCount": 1,
            "expectedDifficultPages": [1],
            "oldPages": [
                {"kind": "native", "lines": ["ProductManual: RuiXiang Annuity", "Clause: \ufffd\ufffd\ufffd\ue001 payout ratio 120%"]},
            ],
            "newPages": [
                {"kind": "native", "lines": ["ProductManual: RuiXiang Annuity", "Clause: \ufffd\ufffd\ufffd\ue001 payout ratio 150%"]},
            ],
            "gt": {
                "pageCount": 1,
                "expectedDifficultPages": [1],
                "referenceNewText": "ProductManual: RuiXiang Annuity Benefit payout ratio 150% of paid premium",
                "expectedNewFields": {"ProductName": "RuiXiang Annuity", "PayoutFormula": "150%"},
                "expectedNewNumbers": ["150%"],
                "expectedNewTableRows": [],
                "expectedDiffs": [{"diffId": "DIFF-003-RATIO", "oldToken": "120%", "newToken": "150%"}],
                "pageSignals": {
                    "old": {"1": {"hasInsuranceCriticalContent": True, "ocrError": True}},
                    "new": {"1": {"hasInsuranceCriticalContent": True, "ocrError": True}},
                },
                "simulatedResponses": {
                    "lightweight": {
                        "old": {"1": {"lines": ["ProductManual: RuiXiang Annuity", "Benefit payout ratio 120% of paid premium"], "confidence": 0.94}},
                        "new": {"1": {"lines": ["ProductManual: RuiXiang Annuity", "Benefit payout ratio 150% of paid premium"], "confidence": 0.94}},
                    },
                    "vl": {
                        "old": {"1": {"lines": ["ProductManual: RuiXiang Annuity", "Benefit payout ratio 120% of paid premium"], "confidence": 0.96}},
                        "new": {"1": {"lines": ["ProductManual: RuiXiang Annuity", "Benefit payout ratio 150% of paid premium"], "confidence": 0.96}},
                    },
                },
            },
        },
        # 4. Complex cash value table with subtle cell diff
        {
            "sampleId": "DAI-BM-004",
            "scenario": "complex_cash_value_table",
            "title": "Complex Cash Value / Benefit Illustration Table",
            "docType": "product_manual",
            "pageCount": 2,
            "expectedDifficultPages": [2],
            "oldPages": [
                {"kind": "native", "lines": ["ProductManual: RuiFu Endowment", "Section 1: Overview of policy benefits."]},
                {"kind": "image", "lines": ["CASH VALUE TABLE", "Year 1 | Prem 10000 | CV 6200", "Year 5 | Prem 50000 | CV 48500"], "tableBox": True},
            ],
            "newPages": [
                {"kind": "native", "lines": ["ProductManual: RuiFu Endowment", "Section 1: Overview of policy benefits."]},
                {"kind": "image", "lines": ["CASH VALUE TABLE", "Year 1 | Prem 10000 | CV 6200", "Year 5 | Prem 50000 | CV 49200"], "tableBox": True},
            ],
            "gt": {
                "pageCount": 2,
                "expectedDifficultPages": [2],
                "referenceNewText": "ProductManual: RuiFu Endowment Section 1: Overview of policy benefits. CASH VALUE TABLE Year 1 10000 6200 Year 5 50000 49200",
                "expectedNewFields": {"ProductName": "RuiFu Endowment"},
                "expectedNewNumbers": ["1", "10000", "6200", "5", "50000", "49200"],
                "expectedNewTableRows": [["Year", "PaidPrem", "CashValue"], ["1", "10000", "6200"], ["5", "50000", "49200"]],
                "expectedDiffs": [{"diffId": "DIFF-004-CV5", "oldToken": "48500", "newToken": "49200"}],
                "pageSignals": {
                    "old": {"2": {"hasInsuranceCriticalContent": True, "tableError": True, "nativeTables": [{"boundaryUncertain": True, "rows": [["Year", "PaidPrem", "CashValue"], ["1", "10000", "6200"]]}]}},
                    "new": {"2": {"hasInsuranceCriticalContent": True, "tableError": True, "nativeTables": [{"boundaryUncertain": True, "rows": [["Year", "PaidPrem", "CashValue"], ["1", "10000", "6200"]]}]}},
                },
                "simulatedResponses": {
                    "lightweight": {
                        "old": {"2": {"lines": ["CASH VALUE TABLE", "Year 1 10000 6200", "Year 5 50000 48500"], "tables": []}},
                        "new": {"2": {"lines": ["CASH VALUE TABLE", "Year 1 10000 6200", "Year 5 50000 49200"], "tables": []}},
                    },
                    "vl": {
                        "old": {"2": {"lines": ["CASH VALUE TABLE"], "tables": [{"rows": [["Year", "PaidPrem", "CashValue"], ["1", "10000", "6200"], ["5", "50000", "48500"]]}]}},
                        "new": {"2": {"lines": ["CASH VALUE TABLE"], "tables": [{"rows": [["Year", "PaidPrem", "CashValue"], ["1", "10000", "6200"], ["5", "50000", "49200"]]}]}},
                    },
                },
            },
        },
        # 5. Low-quality noisy scan image
        {
            "sampleId": "DAI-BM-005",
            "scenario": "low_quality_noisy_scan",
            "title": "Low-Contrast Noisy Scan with Premium Diff",
            "docType": "policy_contract",
            "pageCount": 1,
            "expectedDifficultPages": [1],
            "oldPages": [{"kind": "image", "lines": ["PolicyNo: SYNTH20260005", "FirstPremium: 12,800.00 RMB", "BankAcc: 6222021001123456"], "noisy": True}],
            "newPages": [{"kind": "image", "lines": ["PolicyNo: SYNTH20260005", "FirstPremium: 12,850.00 RMB", "BankAcc: 6222021001123456"], "noisy": True}],
            "gt": {
                "pageCount": 1,
                "expectedDifficultPages": [1],
                "referenceNewText": "PolicyNo: SYNTH20260005 FirstPremium: 12,850.00 RMB BankAcc: 6222021001123456",
                "expectedNewFields": {"ContNo": "SYNTH20260005", "ShiftPremAndPrem": "12,850.00", "AppntBankAccNo": "6222021001123456"},
                "expectedNewNumbers": ["12,850.00", "6222021001123456"],
                "expectedNewTableRows": [],
                "expectedDiffs": [{"diffId": "DIFF-005-PREM", "oldToken": "12,800.00", "newToken": "12,850.00"}],
                "pageSignals": {
                    "old": {"1": {"hasInsuranceCriticalContent": True, "localOcrBlocks": [{"text": "PolicyNo: SYNTH20260005", "confidence": 0.68}, {"text": "FirstPremium: 12,800.00 RMB", "confidence": 0.61}]}},
                    "new": {"1": {"hasInsuranceCriticalContent": True, "localOcrBlocks": [{"text": "PolicyNo: SYNTH20260005", "confidence": 0.67}, {"text": "FirstPremium: 12,800.00 RMB", "confidence": 0.59}]}},
                },
                "simulatedResponses": {
                    "lightweight": {
                        "old": {"1": {"lines": ["PolicyNo: SYNTH20260005", "FirstPremium: 12,800.00 RMB", "BankAcc: 6222021001123456"], "confidence": 0.92}},
                        "new": {"1": {"lines": ["PolicyNo: SYNTH20260005", "FirstPremium: 12,850.00 RMB", "BankAcc: 6222021001123456"], "confidence": 0.92}},
                    },
                    "vl": {
                        "old": {"1": {"lines": ["PolicyNo: SYNTH20260005", "FirstPremium: 12,800.00 RMB", "BankAcc: 6222021001123456"], "confidence": 0.95}},
                        "new": {"1": {"lines": ["PolicyNo: SYNTH20260005", "FirstPremium: 12,850.00 RMB", "BankAcc: 6222021001123456"], "confidence": 0.95}},
                    },
                },
            },
        },
        # 6. Multi-column product manual exclusions
        {
            "sampleId": "DAI-BM-006",
            "scenario": "multi_column_manual_layout",
            "title": "Two-Column Product Manual Exclusions Layout",
            "docType": "product_manual",
            "pageCount": 1,
            "expectedDifficultPages": [1],
            "oldPages": [{"kind": "image", "lines": ["EXCLUSIONS (COL 1)", "1. Suicide within 2 years.", "2. Pre-existing condition excluded."]}],
            "newPages": [{"kind": "image", "lines": ["EXCLUSIONS (COL 1)", "1. Suicide within 3 years.", "2. Pre-existing condition excluded."]}],
            "gt": {
                "pageCount": 1,
                "expectedDifficultPages": [1],
                "referenceNewText": "EXCLUSIONS (COL 1) 1. Suicide within 3 years. 2. Pre-existing condition excluded.",
                "expectedNewFields": {"Exclusions": "Suicide within 3 years"},
                "expectedNewNumbers": ["3"],
                "expectedNewTableRows": [],
                "expectedDiffs": [{"diffId": "DIFF-006-EXCL", "oldToken": "2 years", "newToken": "3 years"}],
                "pageSignals": {
                    "old": {"1": {"multiColumn": True, "columnCount": 2, "hasInsuranceCriticalContent": True, "localOcrBlocks": [{"text": "EXCLUSIONS Suicide within 2 years", "confidence": 0.78}]}},
                    "new": {"1": {"multiColumn": True, "columnCount": 2, "hasInsuranceCriticalContent": True, "localOcrBlocks": [{"text": "EXCLUSIONS Suicide within 2 years", "confidence": 0.77}]}},
                },
                "simulatedResponses": {
                    "lightweight": {
                        "old": {"1": {"lines": ["EXCLUSIONS (COL 1)", "1. Suicide within 2 years.", "2. Pre-existing condition excluded."]}},
                        "new": {"1": {"lines": ["EXCLUSIONS (COL 1)", "1. Suicide within 3 years.", "2. Pre-existing condition excluded."]}},
                    },
                    "vl": {
                        "old": {"1": {"lines": ["EXCLUSIONS (COL 1)", "1. Suicide within 2 years.", "2. Pre-existing condition excluded."]}},
                        "new": {"1": {"lines": ["EXCLUSIONS (COL 1)", "1. Suicide within 3 years.", "2. Pre-existing condition excluded."]}},
                    },
                },
            },
        },
        # 7. Subtle decimal / percentage / unit difference (clean native -> control where deterministic catches it)
        {
            "sampleId": "DAI-BM-007",
            "scenario": "core_field_subtle_unit_diff",
            "title": "Subtle Decimal, Percentage & Unit Diff on Native Policy",
            "docType": "policy_contract",
            "pageCount": 1,
            "expectedDifficultPages": [],
            "oldPages": [{"kind": "native", "lines": ["PolicyNo: SYNTH20260007", "GuaranteedRate: 3.5%", "Amount: 100,000.00 RMB", "CoolingOff: 15 days"]}],
            "newPages": [{"kind": "native", "lines": ["PolicyNo: SYNTH20260007", "GuaranteedRate: 3.0%", "Amount: 100,000.00 RMB", "CoolingOff: 20 days"]}],
            "gt": {
                "pageCount": 1,
                "expectedDifficultPages": [],
                "referenceNewText": "PolicyNo: SYNTH20260007 GuaranteedRate: 3.0% Amount: 100,000.00 RMB CoolingOff: 20 days",
                "expectedNewFields": {"ContNo": "SYNTH20260007", "Amnt": "100,000.00"},
                "expectedNewNumbers": ["3.0%", "100,000.00", "20"],
                "expectedNewTableRows": [],
                "expectedDiffs": [
                    {"diffId": "DIFF-007-RATE", "oldToken": "3.5%", "newToken": "3.0%"},
                    {"diffId": "DIFF-007-COOL", "oldToken": "15", "newToken": "20"},
                ],
                "pageSignals": {"old": {}, "new": {}},
                "simulatedResponses": {
                    "lightweight": {
                        "old": {"1": {"lines": ["PolicyNo: SYNTH20260007", "GuaranteedRate: 3.5%", "Amount: 100,000.00 RMB", "CoolingOff: 15 days"]}},
                        "new": {"1": {"lines": ["PolicyNo: SYNTH20260007", "GuaranteedRate: 3.0%", "Amount: 100,000.00 RMB", "CoolingOff: 20 days"]}},
                    },
                    "vl": {
                        "old": {"1": {"lines": ["PolicyNo: SYNTH20260007", "GuaranteedRate: 3.5%", "Amount: 100,000.00 RMB", "CoolingOff: 15 days"]}},
                        "new": {"1": {"lines": ["PolicyNo: SYNTH20260007", "GuaranteedRate: 3.0%", "Amount: 100,000.00 RMB", "CoolingOff: 20 days"]}},
                    },
                },
            },
        },
        # 8. Cross-page continuation benefit table
        {
            "sampleId": "DAI-BM-008",
            "scenario": "cross_page_continuation_table",
            "title": "Cross-Page Continuation Benefit Table",
            "docType": "product_manual",
            "pageCount": 2,
            "expectedDifficultPages": [2],
            "oldPages": [
                {"kind": "native", "lines": ["Benefit Illustration Table (Part 1)", "Year 1: 10000 | Year 2: 20500"]},
                {"kind": "image", "lines": ["Benefit Illustration Table (Cont.)", "Year 10 | Survival 15000 | CashValue 112000"], "tableBox": True},
            ],
            "newPages": [
                {"kind": "native", "lines": ["Benefit Illustration Table (Part 1)", "Year 1: 10000 | Year 2: 20500"]},
                {"kind": "image", "lines": ["Benefit Illustration Table (Cont.)", "Year 10 | Survival 15000 | CashValue 118500"], "tableBox": True},
            ],
            "gt": {
                "pageCount": 2,
                "expectedDifficultPages": [2],
                "referenceNewText": "Benefit Illustration Table (Part 1) Year 1: 10000 Year 2: 20500 Benefit Illustration Table (Cont.) Year 10 15000 118500",
                "expectedNewFields": {"BenefitTableSummary": "118500"},
                "expectedNewNumbers": ["10000", "20500", "10", "15000", "118500"],
                "expectedNewTableRows": [["Year", "Survival", "CashValue"], ["10", "15000", "118500"]],
                "expectedDiffs": [{"diffId": "DIFF-008-CV10", "oldToken": "112000", "newToken": "118500"}],
                "pageSignals": {
                    "old": {"2": {"crossPageTableContinuation": True, "hasInsuranceCriticalContent": True, "tableError": True}},
                    "new": {"2": {"crossPageTableContinuation": True, "hasInsuranceCriticalContent": True, "tableError": True}},
                },
                "simulatedResponses": {
                    "lightweight": {
                        "old": {"2": {"lines": ["Benefit Illustration Table (Cont.)", "Year 10 15000 112000"], "tables": []}},
                        "new": {"2": {"lines": ["Benefit Illustration Table (Cont.)", "Year 10 15000 118500"], "tables": []}},
                    },
                    "vl": {
                        "old": {"2": {"lines": ["Benefit Illustration Table (Cont.)"], "tables": [{"rows": [["Year", "Survival", "CashValue"], ["10", "15000", "112000"]]}]}},
                        "new": {"2": {"lines": ["Benefit Illustration Table (Cont.)"], "tables": [{"rows": [["Year", "Survival", "CashValue"], ["10", "15000", "118500"]]}]}},
                    },
                },
            },
        },
    ]


def build_benchmark_assets(
    *,
    metadata_root: Path = BENCHMARK_ROOT,
    pdf_out_dir: Path | None = None,
    write_metadata: bool = True,
) -> dict[str, Any]:
    """Generate canonical registry/annotations/config and optional synthetic PDFs."""
    defs = _benchmark_definitions()
    registry_samples: list[dict[str, Any]] = []

    if write_metadata:
        (metadata_root / "ground_truth").mkdir(parents=True, exist_ok=True)
        (metadata_root / "configs").mkdir(parents=True, exist_ok=True)

    for item in defs:
        sid = item["sampleId"]
        registry_samples.append(
            {
                "sampleId": sid,
                "scenario": item["scenario"],
                "title": item["title"],
                "docType": item["docType"],
                "pageCount": item["pageCount"],
                "expectedDifficultPages": item["expectedDifficultPages"],
                "groundTruthFile": f"ground_truth/{sid}.json",
                "synthetic": True,
                "piiFree": True,
            }
        )
        if write_metadata:
            gt_payload = {
                "sampleId": sid,
                "scenario": item["scenario"],
                "docType": item["docType"],
                "synthetic": True,
                "piiFree": True,
                **item["gt"],
            }
            (metadata_root / "ground_truth" / f"{sid}.json").write_text(
                json.dumps(gt_payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        if pdf_out_dir is not None:
            _save_pdf(pdf_out_dir / sid / "old.pdf", item["oldPages"])
            _save_pdf(pdf_out_dir / sid / "new.pdf", item["newPages"])

    registry = {
        "schemaVersion": "docai-benchmark-registry-v1.0",
        "benchmarkVersion": "1.0.0-phase4a",
        "protectedBaselineUntouched": True,
        "notes": "Independent Document AI Benchmark covering 8 canonical insurance/document scenarios. Zero PII, zero real policies.",
        "samples": registry_samples,
    }
    experiments_cfg = {
        "schemaVersion": "docai-experiments-config-v1.0",
        "groups": [
            {"id": "A", "label": "Deterministic Native Baseline", "localOcr": False, "remoteAi": "none"},
            {"id": "B", "label": "Deterministic + Local OCR", "localOcr": True, "remoteAi": "none"},
            {"id": "C", "label": "Full Local + PP-OCRv5 (All Pages)", "localOcr": True, "remoteAi": "all_lightweight"},
            {"id": "D", "label": "Full Local + PaddleOCR-VL-1.8 (All Pages)", "localOcr": True, "remoteAi": "all_vl"},
            {"id": "E", "label": "Intelligent Difficult-Page Routing + Cost-Aware AI", "localOcr": True, "remoteAi": "intelligent_router"},
        ],
        "budget": {
            "maxAiPagesPerDoc": 2,
            "maxExtraLatencyMs": 100000.0,
            "singleConcurrencyEnforced": True,
            "batchAllowed": False,
        },
    }

    if write_metadata:
        (metadata_root / "registry.json").write_text(
            json.dumps(registry, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        (metadata_root / "configs" / "experiments.json").write_text(
            json.dumps(experiments_cfg, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return registry


if __name__ == "__main__":
    build_benchmark_assets(write_metadata=True)
    print(f"Wrote Document AI Benchmark metadata into {BENCHMARK_ROOT}")

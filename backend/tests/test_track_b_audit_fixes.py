"""Regression tests for all Track B code, contract, and security audit findings."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pymupdf
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.services.doc_policies import get_policy
from app.services.pdf_compare.engine import compare_pdf_bytes
from app.services.report_export import build_export_zip


def _build_pdf(lines: list[str]) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    font_file = Path("C:/Windows/Fonts/msyh.ttc")
    y = 70
    for line in lines:
        if font_file.exists():
            page.insert_text(
                (50, y),
                line,
                fontsize=11,
                fontname="msyh",
                fontfile=str(font_file),
            )
        else:
            page.insert_text((50, y), line, fontsize=11)
        y += 22
    return doc.tobytes()


class _HostileLlmClient:
    model_name = "mock-hostile"
    model_version = "1.0"

    def __init__(self, payload: dict[str, Any] | None = None, *, exc: Exception | None = None) -> None:
        self._payload = payload if payload is not None else {}
        self._exc = exc

    def is_available(self) -> bool:
        return True

    def run_json_task(self, *, title: str, prompt_body: str, timeout_seconds: float) -> dict[str, Any]:
        del title, prompt_body, timeout_seconds
        if self._exc is not None:
            raise self._exc
        return self._payload


def test_audit_c1_policy_contract_and_generic_doc_never_crash_with_active_llm() -> None:
    # policy_contract + generic_doc with active LLM & hostile malformed JSON types
    hostile = _HostileLlmClient(
        payload={
            "summary": 12345,
            "clusters": "invalid-list",
            "diffNotes": ["not-a-dict"],
            "conflicts": 99,
            "dismissDiffIds": "not-a-list",
            "suggestions": [
                {"claim": "short quote", "quote": "保险", "side": "new", "suggestedRisk": "bogus"},
                {"claim": "real quote", "quote": "基本保险金额：200000.00元", "side": "new", "suggestedRisk": "high"},
            ],
        }
    )
    old_pol = _build_pdf([
        "电子保单",
        "保险合同编号：POL202612030001",
        "投保人姓名：张三",
        "基本保险金额：100000.00元",
    ])
    new_pol = _build_pdf([
        "电子保单",
        "保险合同编号：POL202612030001",
        "投保人姓名：张三",
        "基本保险金额：200000.00元",
    ])
    res_pol = compare_pdf_bytes(
        old_pol,
        new_pol,
        task_id="PC-AUDIT-POL",
        old_name="old.pdf",
        new_name="new.pdf",
        document_type="policy_contract",
        include_core_checks=True,
        llm_enabled=True,
        llm_client=hostile,
    )
    assert res_pol["status"] == "succeeded"
    assert res_pol["verdict"] == "存在异常"
    assert res_pol["llmAssist"]["status"] == "degraded_error"
    assert res_pol["llmAssist"]["suggestions"] == []
    assert res_pol["llmAssist"]["aiCalls"][0]["errorCode"] == "invalid_scene_response"

    # generic_doc with active LLM must also succeed without FileNotFoundError
    res_gen = compare_pdf_bytes(
        _build_pdf(["通知公告", "条款说明：A"]),
        _build_pdf(["通知公告", "条款说明：B"]),
        task_id="PC-AUDIT-GEN",
        old_name="old.pdf",
        new_name="new.pdf",
        document_type="generic_doc",
        include_core_checks=True,
        llm_enabled=True,
        llm_client=_HostileLlmClient(payload={"summary": "ok", "clusters": [], "diffNotes": {}, "suggestions": []}),
    )
    assert res_gen["status"] == "succeeded"
    assert res_gen["verdict"] == "存在异常"
    assert res_gen["llmAssist"]["status"] == "degraded_error"


def test_audit_c3_h1_h4_h5_m5_product_manual_ascii_parens_whitespace_footer_and_routing() -> None:
    # C-3 + H-5: ASCII parentheses in version tag + manual mentioning "合同生效日" and "身故受益人"
    old_lines = [
        "111107-产品说明书",
        "瑞众人寿保险有限责任公司《瑞众传家宝(瑞众一号版)终身寿险》产品说明书",
        "风险提示：本产品说明书仅供参考，具体以合同生效日及身故受益人条款为准。",
        "投保条件：投保年龄0至70周岁，犹豫期15天。",
        "保险责任：身故保险金按基本保险金额给付。",
        "第 1 页, 共 4 页",
    ]
    new_lines = [
        "111107-产品说明书",
        "华夏人寿保险股份有限公司《瑞众传家宝(瑞众一号版)终身寿险》产品说明书",
        "风险提示：本产品说明书仅供参考，具体以合同生效日及身故受益人条款为准。",
        "投保条件：投保年龄0至75周岁，犹豫期15天。",
        "保险责任：身故保险金按基本保险金额给付。",
        "第 1 页, 共 4 页",
    ]
    res = compare_pdf_bytes(
        _build_pdf(old_lines),
        _build_pdf(new_lines),
        task_id="PC-AUDIT-PM",
        old_name="111107-产品说明书.pdf",
        new_name="111107-产品说明书-v2.pdf",
        include_core_checks=True,
    )
    assert res["status"] == "succeeded"
    assert res["documentType"] == "product_manual"
    # H-1 check: single-side page footer vs substantive body text must NOT downgrade
    policy_manual = get_policy("product_manual")
    mixed_adj = policy_manual.adjust_diff_risk(
        {
            "diffType": "text",
            "risk": "high",
            "oldText": "第1页,共4页",
            "newText": "身故保险金给付比例由160%调整为140%",
            "evidence": {},
        },
        context=None,  # type: ignore[arg-type]
    )
    assert mixed_adj is None or mixed_adj["risk"] == "high"
    # H-4 whitespace-heavy insurer entity overlap must remain high
    ws_adj = policy_manual.adjust_diff_risk(
        {
            "diffType": "business_content",
            "risk": "high",
            "oldText": "第一条   关于   华夏人寿保险股份有限公司   之释义",
            "newText": "第一条   关于   瑞众人寿保险有限责任公司   之释义",
            "evidence": {},
        },
        context=None,  # type: ignore[arg-type]
    )
    assert ws_adj is not None and ws_adj["risk"] == "high"
    assert ws_adj["evidence"]["policyCategory"] == "insurer_entity"


def test_audit_c2_m2_h2_guardrail_strips_spoof_rejects_bad_inputs_and_sanitizes_csv(tmp_path: Path) -> None:
    settings = Settings(
        database_url=f"sqlite+pysqlite:///{(tmp_path / 'audit.db').as_posix()}",
        evidence_dir=str(tmp_path / "ev"),
        pdf_compare_dir=str(tmp_path / "pc"),
    )
    app = create_app(settings)
    with TestClient(app) as client:
        # M-02: invalid documentType on pdf-compare & verification-records rejected with HTTP 400
        bad_cmp = client.post(
            "/api/v1/pdf-compare/tasks",
            files={
                "old_pdf": ("old.pdf", _build_pdf(["hello"]), "application/pdf"),
                "new_pdf": ("new.pdf", _build_pdf(["hello"]), "application/pdf"),
            },
            data={"documentType": "invalid_type"},
        )
        assert bad_cmp.status_code == 400

        bad_rec_type = client.post(
            "/api/v1/verification-records",
            json={
                "documentType": "../etc/passwd",
                "documentKey": "K-1",
                "verdict": "PASS",
                "mode": "THREE_WAY_REAL",
                "oldPdfFileName": "old.pdf",
                "newPdfFileName": "new.pdf",
                "stats": {"totalChecks": 0, "matchedCount": 0, "diffCount": 0, "blockerCount": 0, "majorCount": 0, "minorCount": 0, "recognizedPages": 1, "totalPages": 1},
            },
        )
        assert bad_rec_type.status_code == 400

        # C-02a: non-existent compareTaskId rejected with 400
        bad_task_ref = client.post(
            "/api/v1/verification-records",
            json={
                "documentType": "product_manual",
                "documentKey": "RZ:111107",
                "compareTaskId": "PC-DOES-NOT-EXIST",
                "verdict": "PASS",
                "mode": "THREE_WAY_REAL",
                "oldPdfFileName": "old.pdf",
                "newPdfFileName": "new.pdf",
                "stats": {"totalChecks": 0, "matchedCount": 0, "diffCount": 0, "blockerCount": 0, "majorCount": 0, "minorCount": 0, "recognizedPages": 1, "totalPages": 1},
            },
        )
        assert bad_task_ref.status_code == 400

        # C-02b: without compareTaskId, client CANNOT spoof evidence.informational=True on high substantive diff to pass 409
        spoof_res = client.post(
            "/api/v1/verification-records",
            json={
                "documentType": "product_manual",
                "documentKey": "RZ:111107",
                "verdict": "PASS",
                "mode": "THREE_WAY_REAL",
                "oldPdfFileName": "old.pdf",
                "newPdfFileName": "new.pdf",
                "compareDiffsSnapshot": [
                    {
                        "id": "DIFF-SPOOF",
                        "diffType": "business_content",
                        "risk": "high",
                        "needsReview": False,
                        "oldText": "100万",
                        "newText": "50万",
                        "exempted": True,
                        "evidence": {"informational": True, "kind": "undecodable_image_pair"},
                    }
                ],
                "stats": {"totalChecks": 0, "matchedCount": 0, "diffCount": 0, "blockerCount": 0, "majorCount": 0, "minorCount": 0, "recognizedPages": 1, "totalPages": 1},
            },
        )
        assert spoof_res.status_code == 409

        # H-1 Settings whitelist + canonical keys
        put_cfg = client.put(
            "/api/v1/workbench-settings",
            json={
                "focusFields": ["ContNo", "Amnt"],
                "scheduleEnabled": False,
                "scheduleTime": "08:00",
                "scanPrefix": "",
                "llmAssist": {
                    "enabled": True,
                    "maxBatchSize": 18,
                    "timeoutSeconds": 15,
                    "allowFallbackExtract": False,
                    "injectedEvilKey": "drop_table",
                },
            },
        )
        assert put_cfg.status_code == 200
        llm_cfg = put_cfg.json()["data"]["settings"]["llmAssist"]
        assert llm_cfg["maxBatchSize"] == 18
        assert llm_cfg["timeoutSeconds"] == 15
        assert llm_cfg["allowFallbackExtract"] is False
        assert "injectedEvilKey" not in llm_cfg

    # H-02 CSV formula injection neutralization
    zip_bytes = build_export_zip(
        settings,
        [
            {
                "id": "VR-CSV-1",
                "documentType": "product_manual",
                "documentKey": "=CMD|'/C calc'!A0",
                "policyNo": "",
                "roundNo": 1,
                "verdict": "FAIL",
                "verifyEngine": "rule_fallback",
                "source": "MANUAL",
                "reviewer": "@evil",
                "notes": "+1+1",
                "createdAt": "2026-12-03T00:00:00Z",
                "stats": {},
                "checksSnapshot": [],
                "compareDiffsSnapshot": [
                    {
                        "id": "D1",
                        "diffType": "text",
                        "risk": "high",
                        "oldPage": 1,
                        "newPage": 1,
                        "oldText": "=HYPERLINK(\"http://bad\")",
                        "newText": "-2+3",
                        "method": "text",
                        "evidence": {},
                    }
                ],
            }
        ],
    )
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        recs_csv = zf.read("verification_records.csv").decode("utf-8")
        diffs_csv = zf.read("compare_diffs.csv").decode("utf-8")
        assert "'=CMD" in recs_csv
        assert "'@evil" in recs_csv
        assert "'+1+1" in recs_csv
        assert "'=HYPERLINK" in diffs_csv
        assert "'-2+3" in diffs_csv

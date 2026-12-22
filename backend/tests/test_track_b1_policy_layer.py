"""Track B1 tests: document policy layer, lossless electronic policy migration, and schema evolution."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pymupdf
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import Settings
from app.main import create_app
from app.prompts import get_policy_prompt_meta, render_policy_prompt
from app.services.batch_verify import _extract_core_checks
from app.services.doc_policies import (
    DocumentIdentity,
    GenericDocPolicy,
    PolicyContractPolicy,
    get_policy,
    list_policies,
    resolve_policy,
)
from app.services.pdf_compare.engine import compare_pdf_bytes
from app.services.records import create_record, list_records, normalize_create
from app.services.schema_migrate import ensure_schema

_FONT_CANDIDATES = (
    Path("C:/Windows/Fonts/msyh.ttc"),
    Path("C:/Windows/Fonts/simsun.ttc"),
    Path("C:/Windows/Fonts/simhei.ttf"),
)


def _cjk_font() -> str:
    for cand in _FONT_CANDIDATES:
        if cand.is_file():
            return str(cand)
    raise RuntimeError("No CJK font found for Track B1 tests")


def _build_policy_pdf(lines: list[str], *, table_rows: list[list[str]] | None = None) -> bytes:
    font_path = _cjk_font()
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_font(fontname="song", fontfile=font_path)
    y = 72.0
    for line in lines:
        page.insert_text(pymupdf.Point(56, y), line, fontname="song", fontsize=11)
        y += 22.0
    if table_rows:
        y += 12.0
        for r_idx, row in enumerate(table_rows):
            ry0 = y + r_idx * 26.0
            ry1 = ry0 + 26.0
            for c_idx, cell in enumerate(row):
                rx0 = 56.0 + c_idx * 140.0
                rx1 = rx0 + 140.0
                page.draw_rect(pymupdf.Rect(rx0, ry0, rx1, ry1), color=(0, 0, 0), width=0.8)
                page.insert_text(pymupdf.Point(rx0 + 6, ry0 + 17), cell, fontname="song", fontsize=10)
    data = doc.tobytes()
    doc.close()
    return data


def test_b1_policy_registry_prompt_namespace_and_detection() -> None:
    policies = {p.policy_id for p in list_policies()}
    assert {"policy_contract", "generic_doc"}.issubset(policies)
    assert isinstance(get_policy("policy_contract"), PolicyContractPolicy)
    assert isinstance(get_policy("generic_doc"), GenericDocPolicy)

    prompt, prompt_hash = render_policy_prompt("policy_contract", "semantic_diff", version=1, payload='{"k": 1}')
    assert "电子保单" in prompt.title
    assert len(prompt_hash) == 16
    meta = get_policy_prompt_meta("policy_contract", "semantic_diff", version=1)
    assert meta["promptHash"] == prompt_hash

    old_doc = {
        "ok": True,
        "sha256": "aaa111",
        "pages": [
            {
                "pageNumber": 1,
                "rawText": "电子保单 保险合同编号：2026111800001234 投保人姓名：张三 被保险人姓名：张三 首期保险费合计：10000.00元",
            }
        ],
    }
    pol, info = resolve_policy(None, old_doc, old_doc, "old.pdf", "new.pdf")
    assert pol.policy_id == "policy_contract"
    assert info.detected_by == "auto"
    assert info.detection_confidence >= 0.45

    pol_explicit, info_explicit = resolve_policy("generic_doc", old_doc, old_doc, "old.pdf", "new.pdf")
    assert pol_explicit.policy_id == "generic_doc"
    assert info_explicit.detected_by == "explicit"


def test_b1_electronic_policy_parity_diffs_risk_evidence_coverage_confidence_verdict() -> None:
    old_lines = [
        "电子保单 保险合同编号：POL202612010001",
        "投保人姓名：张伟",
        "被保险人姓名：李敏",
        "主险产品： 瑞众传家宝终身寿险",
        "基本保险金额：100,000.00元",
        "交费方式：年交",
        "交费期间：10年",
        "保险期间：终身",
        "首期保险费合计：12,000.00元",
        "合同生效日期：2026-12-01",
        "身故受益人：张小宝",
    ]
    new_lines_diff = list(old_lines)
    new_lines_diff[4] = "基本保险金额：200,000.00元"

    tbl_old = [["保单年度", "现金价值"], ["1", "8,000.00"], ["2", "16,500.00"]]
    tbl_new = [["保单年度", "现金价值"], ["1", "8,000.00"], ["2", "18,500.00"]]

    old_pdf = _build_policy_pdf(old_lines, table_rows=tbl_old)
    new_pdf_same = _build_policy_pdf(old_lines, table_rows=tbl_old)
    new_pdf_diff = _build_policy_pdf(new_lines_diff, table_rows=tbl_new)

    for label, left_b, right_b in (
        ("consistent", old_pdf, new_pdf_same),
        ("diff", old_pdf, new_pdf_diff),
    ):
        res_auto = compare_pdf_bytes(
            left_b, right_b, task_id=f"PC-B1A-{label}", old_name="old.pdf", new_name="new.pdf", include_core_checks=True
        )
        res_explicit = compare_pdf_bytes(
            left_b,
            right_b,
            task_id=f"PC-B1E-{label}",
            old_name="old.pdf",
            new_name="new.pdf",
            document_type="policy_contract",
            include_core_checks=True,
        )
        res_generic = compare_pdf_bytes(
            left_b,
            right_b,
            task_id=f"PC-B1G-{label}",
            old_name="old.pdf",
            new_name="new.pdf",
            document_type="generic_doc",
        )
        assert res_auto["documentType"] == "policy_contract"
        assert res_auto["documentIdentity"]["policyNo"] == "POL202612010001"
        assert res_auto["verdict"] == res_explicit["verdict"] == res_generic["verdict"]
        assert res_auto["standardVerdict"] == res_explicit["standardVerdict"] == res_generic["standardVerdict"]
        assert res_auto["summary"]["coverage"] == res_explicit["summary"]["coverage"] == res_generic["summary"]["coverage"]
        assert res_auto["summary"]["detectionConfidence"] == res_generic["summary"]["detectionConfidence"]
        assert res_auto["summary"]["alignmentConfidence"] == res_generic["summary"]["alignmentConfidence"]
        assert len(res_auto["diffs"]) == len(res_generic["diffs"])
        for d_pol, d_gen in zip(res_auto["diffs"], res_generic["diffs"]):
            assert d_pol["diffType"] == d_gen["diffType"]
            assert d_pol["risk"] == d_gen["risk"]
            assert d_pol["evidence"] == d_gen["evidence"]
            assert d_pol["confidence"] == d_gen["confidence"]
            assert d_pol["detectionConfidence"] == d_gen["detectionConfidence"]
            assert d_pol["alignmentConfidence"] == d_gen["alignmentConfidence"]

        # Verify batch_verify core checks parity against engine coreChecks
        batch_checks, prod, appnt, prt = _extract_core_checks(
            policy_no="POL202612010001",
            old_bytes=left_b,
            new_bytes=right_b,
            allow_both_absent_match=True,
        )
        assert res_auto["coreChecks"] == batch_checks
        assert appnt == "张伟"
        assert "瑞众传家宝" in prod


def test_b1_schema_migration_backfill_and_generic_document_archiving(tmp_path: Path) -> None:
    # 1) Legacy DB missing document_type / document_key columns should auto-migrate and backfill
    legacy_db = tmp_path / "legacy.db"
    engine = create_engine(f"sqlite+pysqlite:///{legacy_db.as_posix()}")
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE verification_records (
                    id VARCHAR(32) PRIMARY KEY,
                    created_at DATETIME NOT NULL,
                    updated_at DATETIME NOT NULL,
                    policy_no VARCHAR(200) NOT NULL,
                    prt_no VARCHAR(200) NOT NULL DEFAULT '',
                    product_name VARCHAR(200) NOT NULL DEFAULT '',
                    applicant_name VARCHAR(200) NOT NULL DEFAULT '',
                    mode VARCHAR(32) NOT NULL,
                    xml_file_name VARCHAR(200) NOT NULL DEFAULT '',
                    old_pdf_file_name VARCHAR(200) NOT NULL DEFAULT '',
                    old_pdf_page_count INTEGER NOT NULL DEFAULT 0,
                    new_pdf_file_name VARCHAR(200) NOT NULL DEFAULT '',
                    new_pdf_page_count INTEGER NOT NULL DEFAULT 0,
                    verdict VARCHAR(32) NOT NULL,
                    reviewer VARCHAR(200) NOT NULL,
                    notes TEXT NOT NULL DEFAULT '',
                    source VARCHAR(32) NOT NULL DEFAULT 'MANUAL',
                    batch_item_id VARCHAR(32),
                    verify_engine VARCHAR(32) NOT NULL DEFAULT 'rule_fallback',
                    deleted_at DATETIME,
                    deleted_by VARCHAR(200),
                    round_no INTEGER NOT NULL DEFAULT 1,
                    previous_record_id VARCHAR(32),
                    compare_task_id VARCHAR(32),
                    compare_diffs_snapshot TEXT NOT NULL DEFAULT '[]',
                    stats TEXT NOT NULL DEFAULT '{}',
                    vision_models_used TEXT NOT NULL DEFAULT '[]',
                    checks_snapshot TEXT NOT NULL DEFAULT '[]',
                    top_diffs_summary TEXT NOT NULL DEFAULT '[]'
                )
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO verification_records (
                    id, created_at, updated_at, policy_no, mode, verdict, reviewer, stats, vision_models_used, checks_snapshot, top_diffs_summary
                ) VALUES (
                    'VR-20261201-AAA111', '2026-12-01 00:00:00', '2026-12-01 00:00:00',
                    'POL-LEGACY-001', 'THREE_WAY_REAL', 'PASS', 'tester', '{}', '[]', '[]', '[]'
                )
                """
            )
        )
    ensure_schema(engine)
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT document_type, document_key FROM verification_records WHERE id='VR-20261201-AAA111'")
        ).fetchone()
        assert row == ("policy_contract", "POL-LEGACY-001")
    engine.dispose()

    # 2) Full FastAPI archive workflow with documentType + documentKey (without policyNo) + round chain + ZIP export
    db_file = tmp_path / "b1_api.db"
    settings = Settings(
        database_url=f"sqlite+pysqlite:///{db_file.as_posix()}",
        evidence_dir=str(tmp_path / "evidence"),
        pdf_compare_dir=str(tmp_path / "pdf-compare"),
        batch_tmp_dir=str(tmp_path / "batch-tmp"),
    )
    app = create_app(settings)
    with TestClient(app) as client:
        r1 = client.post(
            "/api/v1/verification-records",
            json={
                "documentType": "product_manual",
                "documentKey": "RZ:111107:V2",
                "verdict": "FAIL",
                "mode": "THREE_WAY_REAL",
                "reviewer": "审计员",
                "stats": {"blockerCount": 1, "diffCount": 1},
            },
        )
        assert r1.status_code == 201, r1.text
        rec1 = r1.json()["data"]["record"]
        assert rec1["documentType"] == "product_manual"
        assert rec1["documentKey"] == "RZ:111107:V2"
        assert rec1["roundNo"] == 1

        r2 = client.post(
            "/api/v1/verification-records",
            json={
                "documentType": "product_manual",
                "documentKey": "RZ:111107:V2",
                "verdict": "PASS",
                "mode": "THREE_WAY_REAL",
                "reviewer": "审计员",
                "stats": {"blockerCount": 0, "diffCount": 0},
            },
        )
        assert r2.status_code == 201, r2.text
        rec2 = r2.json()["data"]["record"]
        assert rec2["roundNo"] == 2
        assert rec2["previousRecordId"] == rec1["id"]

        # Filter by documentType & latestOnly
        listed = client.get(
            "/api/v1/verification-records",
            params={"documentType": "product_manual", "latestOnly": True},
        )
        assert listed.status_code == 200
        recs = listed.json()["data"]["records"]
        assert len(recs) == 1
        assert recs[0]["id"] == rec2["id"]

        # Legacy policy_contract record using only policyNo continues working seamlessly
        rp = client.post(
            "/api/v1/verification-records",
            json={
                "policyNo": "POL-COMPAT-999",
                "verdict": "PASS",
                "mode": "THREE_WAY_REAL",
                "reviewer": "审计员",
                "stats": {},
            },
        )
        assert rp.status_code == 201
        recp = rp.json()["data"]["record"]
        assert recp["documentType"] == "policy_contract"
        assert recp["documentKey"] == "POL-COMPAT-999"

        zip_resp = client.post(
            "/api/v1/verification-records/exports",
            json={"recordIds": [rec2["id"], recp["id"]], "format": "zip"},
        )
        assert zip_resp.status_code == 200
        with zipfile.ZipFile(io.BytesIO(zip_resp.content), "r") as zf:
            csv_txt = zf.read("verification_records.csv").decode("utf-8")
            assert "产品说明书" in csv_txt
            assert "电子保单" in csv_txt
            assert "RZ:111107:V2" in csv_txt
            assert "POL-COMPAT-999" in csv_txt

"""Track D1 (ADR-03) comprehensive acceptance & negative test suite.

Covers Roadmap v2.1.1 Section 7.1 Item 5 and all 11 required D1-4 scenarios:
1. FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS full priority matrix + unknown/missing Fail-Closed.
2. Core-field vs non-core clause diffs.
3. Table numeric changes.
4. Stamp / seal changes.
5. QR payload changes.
6. Electronic signature changes (pdf_object + coverage.integrity=failed).
7. OCR failure & PDF parse failure.
8. Coverage INCOMPLETE (passEligible=False, degraded channel, uninspectedRegions).
9. Low-risk layout differences.
10. High-risk ignore rule bypass attempts (all 9 categories, 2-char substring abolition, region/field/forged).
11. Four-way consistency across batch_report, alert_notify (P1/P2/P3 & dead-condition fix),
    verification_records archival guardrail, and canonical JSON contract for frontend consumption.
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.models.batch import BatchJobFindingRow, BatchJobItemRow, BatchJobRow
from app.models.governance import IgnoreRuleRow
from app.models.pdf_compare import PdfCompareTaskRow
from app.models.records import VerificationRecordRow
from app.services.alert_notify import (
    _record_attachment_failure,
    notify_batch_job_finished,
)
from app.services.batch_report import (
    REPORT_SCOPE,
    build_batch_report,
    build_single_policy_result_payload,
)
from app.services.final_verdict import (
    alert_level_for_verdict,
    combine_verdicts,
    evaluate_core_field_verdict,
    evaluate_final_verdict,
    normalize_verdict,
)
from app.services.ignore_rules import (
    apply_ignore_rules,
    check_hard_guard_for_check,
    check_hard_guard_for_diff,
)
from app.services.records import evaluate_archive_verdict_floor, to_api
from app.services.workbench_settings import ensure_settings


def _make_client(tmp_path):
    app = create_app(
        Settings(
            database_url=f"sqlite+pysqlite:///{(tmp_path / 'd1_suite.db').as_posix()}",
            static_dir=str(tmp_path / "missing-dist"),
            batch_schedule_enabled=False,
        )
    )
    return TestClient(app), app


def _full_pass_coverage() -> tuple[dict, dict]:
    cov = {
        "text": "verified",
        "tables": "verified",
        "vectors": "verified",
        "images": "verified",
        "visual": "verified",
        "objects": "verified",
        "qr": "verified",
        "ocr": "not_needed",
        "integrity": "verified",
    }
    cov_comp = {"contractVersion": "coverage-contract-v3.1", "passEligible": True, "uninspectedRegions": []}
    return cov, cov_comp


def _core_pass_checks(policy_no: str = "POL-D1-001") -> list[dict]:
    return [
        {
            "fieldKey": "ContNo",
            "fieldLabel": "保单号",
            "oldPdfValue": policy_no,
            "newPdfValue": policy_no,
            "status": "MATCH",
        },
        {
            "fieldKey": "Amnt",
            "fieldLabel": "基本保险金额",
            "oldPdfValue": "100,000.00元",
            "newPdfValue": "100,000.00元",
            "status": "MATCH",
        },
    ]


# ---------------------------------------------------------------------------
# 1. Strict precedence matrix: FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("core_v", "doc_v", "expected_final", "expected_alert"),
    [
        ("PASS", "PASS", "PASS", "NONE"),
        ("PASS", "REVIEW_REQUIRED", "REVIEW_REQUIRED", "P2"),
        ("PASS", "INCOMPLETE", "INCOMPLETE", "P1"),
        ("PASS", "FAIL", "FAIL", "P1"),
        ("REVIEW_REQUIRED", "PASS", "REVIEW_REQUIRED", "P2"),
        ("REVIEW_REQUIRED", "REVIEW_REQUIRED", "REVIEW_REQUIRED", "P2"),
        ("REVIEW_REQUIRED", "INCOMPLETE", "INCOMPLETE", "P1"),
        ("REVIEW_REQUIRED", "FAIL", "FAIL", "P1"),
        ("INCOMPLETE", "PASS", "INCOMPLETE", "P1"),
        ("INCOMPLETE", "REVIEW_REQUIRED", "INCOMPLETE", "P1"),
        ("INCOMPLETE", "INCOMPLETE", "INCOMPLETE", "P1"),
        ("INCOMPLETE", "FAIL", "FAIL", "P1"),
        ("FAIL", "PASS", "FAIL", "P1"),
        ("FAIL", "REVIEW_REQUIRED", "FAIL", "P1"),
        ("FAIL", "INCOMPLETE", "FAIL", "P1"),
        ("FAIL", "FAIL", "FAIL", "P1"),
    ],
)
def test_d1_1_precedence_matrix_and_alert_level_mapping(core_v, doc_v, expected_final, expected_alert):
    combined = combine_verdicts(core_v, doc_v)
    assert combined == expected_final
    assert alert_level_for_verdict(combined) == expected_alert


def test_d1_1_unknown_and_missing_states_fail_closed_never_pass():
    for raw in (None, "", "UNKNOWN_STATUS", "MAYBE", "OK_ISH"):
        assert normalize_verdict(raw) == "INCOMPLETE"
        assert alert_level_for_verdict(raw) == "P1"

    assert combine_verdicts() == "INCOMPLETE"

    # No evidence at all -> INCOMPLETE, never PASS
    empty_res = evaluate_final_verdict()
    assert empty_res["finalVerdict"] == "INCOMPLETE"
    assert empty_res["alertLevel"] == "P1"
    assert empty_res["consistent"] is False

    # Required core checks missing -> coreFieldVerdict INCOMPLETE
    core_missing = evaluate_core_field_verdict([], require_core_checks=True)
    assert core_missing["coreFieldVerdict"] == "INCOMPLETE"


# ---------------------------------------------------------------------------
# 2-9. Domain scenarios: core, non-core clause, table, stamp, QR, signature,
#      OCR/parse failure, coverage INCOMPLETE, low-risk layout
# ---------------------------------------------------------------------------


def test_d1_scenarios_core_and_non_core_high_risk_diffs():
    cov, cov_comp = _full_pass_coverage()

    # 2a. Core field diff -> core FAIL, final FAIL, P1
    core_diff_checks = [
        {
            "fieldKey": "Amnt",
            "fieldLabel": "基本保险金额",
            "oldPdfValue": "100,000.00",
            "newPdfValue": "200,000.00",
            "status": "BOTH_DIFF",
        }
    ]
    res_core = evaluate_final_verdict(
        checks_snapshot=core_diff_checks,
        compare_diffs=[],
        engine_verdict="一致",
        coverage=cov,
        coverage_completeness=cov_comp,
    )
    assert res_core["coreFieldVerdict"] == "FAIL"
    assert res_core["finalVerdict"] == "FAIL"
    assert res_core["alertLevel"] == "P1"

    # 2b. Non-core exclusion clause diff (core PASS, doc FAIL -> final FAIL, P1)
    clause_diff = [
        {
            "id": "D-CLAUSE",
            "diffType": "business_content",
            "risk": "high",
            "oldText": "本公司不承担免责条款所述责任",
            "newText": "本公司承担免责条款所述责任",
        }
    ]
    res_clause = evaluate_final_verdict(
        checks_snapshot=_core_pass_checks(),
        compare_diffs=clause_diff,
        engine_verdict="存在异常",
        coverage=cov,
        coverage_completeness=cov_comp,
    )
    assert res_clause["coreFieldVerdict"] == "PASS"
    assert res_clause["documentVerdict"] == "FAIL"
    assert res_clause["finalVerdict"] == "FAIL"
    assert res_clause["alertLevel"] == "P1"

    # 3. Table numeric change -> FAIL, P1
    table_diff = [
        {
            "id": "D-TABLE",
            "diffType": "table_data",
            "risk": "high",
            "oldText": "第5保单年度现金价值 12,500元",
            "newText": "第5保单年度现金价值 11,500元",
        }
    ]
    res_table = evaluate_final_verdict(
        checks_snapshot=_core_pass_checks(),
        compare_diffs=table_diff,
        coverage=cov,
        coverage_completeness=cov_comp,
    )
    assert res_table["finalVerdict"] == "FAIL"
    assert res_table["alertLevel"] == "P1"

    # 4. Stamp change -> FAIL, P1
    stamp_diff = [
        {
            "id": "D-STAMP",
            "diffType": "graphic",
            "risk": "high",
            "fieldLabel": "承保专用印章",
            "evidence": {"kind": "stamp_changed"},
        }
    ]
    res_stamp = evaluate_final_verdict(
        checks_snapshot=_core_pass_checks(),
        compare_diffs=stamp_diff,
        coverage=cov,
        coverage_completeness=cov_comp,
    )
    assert res_stamp["finalVerdict"] == "FAIL"
    assert res_stamp["alertLevel"] == "P1"

    # 5. QR payload change -> FAIL, P1
    qr_diff = [
        {
            "id": "D-QR",
            "diffType": "qr",
            "risk": "high",
            "oldText": "https://verify.example.com/p/1001",
            "newText": "https://verify.example.com/p/9999",
        }
    ]
    res_qr = evaluate_final_verdict(
        checks_snapshot=_core_pass_checks(),
        compare_diffs=qr_diff,
        coverage=cov,
        coverage_completeness=cov_comp,
    )
    assert res_qr["finalVerdict"] == "FAIL"
    assert res_qr["alertLevel"] == "P1"

    # 6. Electronic signature change (pdf_object + coverage.integrity=failed) -> FAIL, P1
    sig_cov = dict(cov, integrity="failed")
    res_sig = evaluate_final_verdict(
        checks_snapshot=_core_pass_checks(),
        compare_diffs=[
            {
                "id": "D-SIG",
                "diffType": "pdf_object",
                "risk": "high",
                "fieldLabel": "电子签名证书",
                "evidence": {"kind": "digital_signature_tampered"},
            }
        ],
        coverage=sig_cov,
        coverage_completeness=cov_comp,
    )
    assert res_sig["finalVerdict"] == "FAIL"
    assert res_sig["alertLevel"] == "P1"


def test_d1_scenarios_ocr_parse_incomplete_and_low_risk_layout():
    cov, cov_comp = _full_pass_coverage()

    # 7. OCR failure & PDF parse failure -> INCOMPLETE, P1
    ocr_cov = dict(cov, ocr="failed")
    res_ocr = evaluate_final_verdict(
        checks_snapshot=_core_pass_checks(),
        compare_diffs=[],
        engine_verdict="无法判定",
        coverage=ocr_cov,
        coverage_completeness={"passEligible": False, "uninspectedRegions": [{"module": "ocr", "blocking": True}]},
    )
    assert res_ocr["finalVerdict"] == "INCOMPLETE"
    assert res_ocr["alertLevel"] == "P1"

    res_parse = evaluate_final_verdict(
        checks_snapshot=_core_pass_checks(),
        compare_result={"preflight": {"old": {"ok": True}, "new": {"ok": False, "error": "corrupted xref"}}},
    )
    assert res_parse["finalVerdict"] == "INCOMPLETE"
    assert res_parse["alertLevel"] == "P1"

    # 8a. Blocking coverage INCOMPLETE (blocking=True uninspected region) -> INCOMPLETE, P1
    res_cov_inc = evaluate_final_verdict(
        checks_snapshot=_core_pass_checks(),
        compare_diffs=[],
        engine_verdict="一致",
        coverage=cov,
        coverage_completeness={
            "passEligible": False,
            "blockingUninspectedCount": 1,
            "uninspectedRegions": [{"module": "tables", "reason": "table_timeout", "blocking": True}],
        },
    )
    assert res_cov_inc["finalVerdict"] == "INCOMPLETE"
    assert res_cov_inc["alertLevel"] == "P1"

    # 8b. Constructed B0_fwd product-manual coverage contract:
    #     passEligible=False + partially_verified channels + non-blocking uninspectedRegions
    #     -> MUST preserve Engine v3.1 REVIEW_REQUIRED (P2), NEVER PASS and NEVER wrongly inflate to INCOMPLETE!
    b0_fwd_cov = {
        "text": "verified",
        "tables": "partially_verified",
        "vectors": "partially_verified",
        "stamps": "not_present",
        "images": "not_present",
        "qr": "not_present",
        "visual": "partially_verified",
        "ocr": "not_needed",
        "objects": "partially_verified",
        "integrity": "not_present",
    }
    b0_fwd_cov_comp = {
        "contractVersion": "coverage-contract-v3.1",
        "overallRatio": 0.6992,
        "contentCoverageRatio": 0.8345,
        "pixelCoverageRatio": 0.175,
        "fullVerifiedRatio": 0.42,
        "partialVerifiedRatio": 0.52,
        "uninspectedRatio": 0.06,
        "passEligible": False,
        "blockingUninspectedCount": 0,
        "uninspectedRegions": [
            {"module": "visual", "reason": "semantic_roi_table_geometry_mismatch", "blocking": False},
            {"module": "visual", "reason": "semantic_roi_table_geometry_mismatch", "blocking": False},
        ],
    }
    b0_fwd_checks = [
        {"fieldKey": "BenefitScope", "status": "MATCH", "oldPdfValue": "A", "newPdfValue": "A"},
        {"fieldKey": "VersionOrFiling", "status": "XML_ONLY", "oldPdfValue": "", "newPdfValue": ""},
    ]
    res_b0 = evaluate_final_verdict(
        checks_snapshot=b0_fwd_checks,
        compare_diffs=[],
        engine_verdict="需复核",
        coverage=b0_fwd_cov,
        coverage_completeness=b0_fwd_cov_comp,
    )
    assert res_b0["coreFieldVerdict"] == "PASS"
    assert res_b0["documentVerdict"] == "REVIEW_REQUIRED"
    assert res_b0["finalVerdict"] == "REVIEW_REQUIRED"
    assert res_b0["alertLevel"] == "P2"
    assert res_b0["consistent"] is False

    # 8c. Unresolved cross-source conflict -> REVIEW_REQUIRED (P2), never PASS
    res_conflict = evaluate_final_verdict(
        checks_snapshot=_core_pass_checks(),
        compare_result={
            "verdict": "一致",
            "diffs": [],
            "unresolvedConflicts": [{"conflictId": "C-1", "reason": "table_vs_text"}],
            "summary": {"coverage": cov, "coverageCompleteness": cov_comp},
        },
    )
    assert res_conflict["finalVerdict"] == "REVIEW_REQUIRED"
    assert res_conflict["alertLevel"] == "P2"

    # 9a. Review required (uncertain reflow / medium risk) -> REVIEW_REQUIRED, P2
    res_rev = evaluate_final_verdict(
        checks_snapshot=_core_pass_checks(),
        compare_diffs=[{"id": "D-REV", "diffType": "text", "risk": "medium", "needsReview": True}],
        engine_verdict="需复核",
        coverage=cov,
        coverage_completeness=cov_comp,
    )
    assert res_rev["finalVerdict"] == "REVIEW_REQUIRED"
    assert res_rev["alertLevel"] == "P2"

    # 9b. Low-risk layout difference with complete coverage -> PASS, NONE
    res_layout = evaluate_final_verdict(
        checks_snapshot=_core_pass_checks(),
        compare_diffs=[
            {
                "id": "D-LAYOUT",
                "diffType": "layout",
                "risk": "low",
                "needsReview": False,
                "evidence": {"informational": True},
            }
        ],
        engine_verdict="一致",
        coverage=cov,
        coverage_completeness=cov_comp,
    )
    assert res_layout["finalVerdict"] == "PASS"
    assert res_layout["alertLevel"] == "NONE"
    assert res_layout["consistent"] is True


# ---------------------------------------------------------------------------
# 10. Ignore rules hard guardrails & abolition of 2-char broad substring match
# ---------------------------------------------------------------------------


def test_d1_3_abolishes_two_char_broad_substring_and_requires_bounded_pattern():
    # Broad 2-char rule must NOT match arbitrary text containing those 2 chars
    broad_2char = IgnoreRuleRow(
        id="IR-2C",
        name="旧宽泛规则",
        rule_type="field",
        template_prefix="",
        field_key="条款",
        enabled=True,
    )
    diff = {
        "id": "D-TXT",
        "diffType": "layout",
        "risk": "low",
        "fieldKey": "footer_note",
        "fieldLabel": "页脚说明",
        "oldText": "通用条款排版样式A",
        "newText": "通用条款排版样式B",
    }
    _, out_diffs, cnt = apply_ignore_rules([broad_2char], compare_diffs=[diff])
    assert cnt == 0
    assert not out_diffs[0].get("exempted")

    # Exact normalized field name match succeeds on low-risk non-guarded diff
    exact_rule = IgnoreRuleRow(
        id="IR-EXACT",
        name="精确字段名豁免",
        rule_type="field",
        template_prefix="",
        field_key="footer_note",
        enabled=True,
    )
    _, out_exact, cnt_exact = apply_ignore_rules([exact_rule], compare_diffs=[diff])
    assert cnt_exact == 1
    assert out_exact[0].get("exempted") is True

    # Bounded pattern >= 4 chars matches at token boundaries, NOT inside a longer word
    bounded_rule = IgnoreRuleRow(
        id="IR-BOUND",
        name="边界锚定规则",
        rule_type="field",
        template_prefix="",
        field_key="watermark",
        enabled=True,
    )
    inside_word = {
        "id": "D-INWORD",
        "diffType": "layout",
        "risk": "low",
        "oldText": "mywatermarklabel old",
        "newText": "mywatermarklabel new",
    }
    bounded_hit = {
        "id": "D-BOUND",
        "diffType": "layout",
        "risk": "low",
        "oldText": "page watermark: draft",
        "newText": "page watermark: final",
    }
    _, out_b, cnt_b = apply_ignore_rules([bounded_rule], compare_diffs=[inside_word, bounded_hit])
    assert cnt_b == 1
    assert not out_b[0].get("exempted")
    assert out_b[1].get("exempted") is True


def test_d1_3_all_nine_high_risk_categories_blocked_by_hard_guards():
    # Overly broad full-page region rule + exact field rules attempting to bypass hard guards
    full_page_region = IgnoreRuleRow(
        id="IR-FULL",
        name="全页区域豁免",
        rule_type="region",
        template_prefix="",
        page=1,
        x1=0.0,
        y1=0.0,
        x2=1.0,
        y2=1.0,
        tolerance=1.0,
        enabled=True,
    )
    high_risk_diffs = [
        # 1. Numeric / waiting period change
        {
            "id": "HR-NUM",
            "diffType": "text",
            "risk": "high",
            "oldPage": 1,
            "newPage": 1,
            "oldBBox": {"x": 10, "y": 10, "w": 20, "h": 5},
            "oldText": "等待期为90天",
            "newText": "等待期为180天",
            "exempted": True,  # forged client exemption must also be stripped
        },
        # 2. Amount change
        {
            "id": "HR-AMT",
            "diffType": "table_data",
            "risk": "high",
            "oldPage": 1,
            "newPage": 1,
            "oldBBox": {"x": 10, "y": 20, "w": 20, "h": 5},
            "oldText": "保险金额 ¥100,000元",
            "newText": "保险金额 ¥50,000元",
        },
        # 3. Date change
        {
            "id": "HR-DATE",
            "diffType": "text",
            "risk": "high",
            "oldPage": 1,
            "newPage": 1,
            "oldBBox": {"x": 10, "y": 30, "w": 20, "h": 5},
            "oldText": "生效日 2026-01-01",
            "newText": "生效日 2026-02-01",
        },
        # 4. Ratio / rate change
        {
            "id": "HR-RATIO",
            "diffType": "text",
            "risk": "high",
            "oldPage": 1,
            "newPage": 1,
            "oldBBox": {"x": 10, "y": 40, "w": 20, "h": 5},
            "oldText": "给付比例 80%",
            "newText": "给付比例 60%",
        },
        # 5. Negation / polarity change
        {
            "id": "HR-NEG",
            "diffType": "business_content",
            "risk": "high",
            "oldPage": 1,
            "newPage": 1,
            "oldBBox": {"x": 10, "y": 50, "w": 20, "h": 5},
            "oldText": "本公司不承担给付保险金的责任",
            "newText": "本公司承担给付保险金的责任",
        },
        # 6. Stamp
        {
            "id": "HR-STAMP",
            "diffType": "graphic",
            "risk": "high",
            "oldPage": 1,
            "newPage": 1,
            "oldBBox": {"x": 10, "y": 60, "w": 20, "h": 10},
            "fieldLabel": "合同专用印章",
            "evidence": {"kind": "stamp_missing"},
        },
        # 7. Electronic signature
        {
            "id": "HR-SIG",
            "diffType": "pdf_object",
            "risk": "high",
            "oldPage": 1,
            "newPage": 1,
            "oldBBox": {"x": 10, "y": 70, "w": 20, "h": 5},
            "fieldLabel": "电子签名",
            "evidence": {"kind": "digital_signature_invalid"},
        },
        # 8. QR payload
        {
            "id": "HR-QR",
            "diffType": "qr",
            "risk": "high",
            "oldPage": 1,
            "newPage": 1,
            "oldBBox": {"x": 70, "y": 10, "w": 15, "h": 15},
            "oldText": "https://a.example/1",
            "newText": "https://a.example/2",
        },
        # 9. Uninspected region
        {
            "id": "HR-UNINSP",
            "diffType": "uninspected",
            "risk": "high",
            "oldPage": 1,
            "newPage": 1,
            "oldBBox": {"x": 10, "y": 80, "w": 30, "h": 10},
            "evidence": {"kind": "uninspected_region", "ocrFailed": True},
        },
    ]

    for d in high_risk_diffs:
        assert check_hard_guard_for_diff(d) is not None, f"Expected hard guard for {d['id']}"

    _, out_diffs, exempted_cnt = apply_ignore_rules([full_page_region], compare_diffs=high_risk_diffs)
    assert exempted_cnt == 0
    for d in out_diffs:
        assert not d.get("exempted"), f"High-risk diff {d['id']} was bypassed!"
        assert d.get("ignoreGuardBlocked") is True
        assert str(d.get("ignoreGuardReason") or "").startswith("hard_guard:")

    # Core check with amount/protected field must also be blocked
    amt_check = {
        "fieldKey": "Amnt",
        "fieldLabel": "基本保险金额",
        "oldPdfValue": "100000",
        "newPdfValue": "200000",
        "status": "BOTH_DIFF",
        "exempted": True,
    }
    assert check_hard_guard_for_check(amt_check) is not None
    out_checks, _, chk_cnt = apply_ignore_rules([full_page_region], checks=[amt_check])
    assert chk_cnt == 0
    assert not out_checks[0].get("exempted")
    assert out_checks[0].get("ignoreGuardBlocked") is True


def test_d1_3_api_rejects_short_substring_and_protected_field_rules(tmp_path):
    client, _ = _make_client(tmp_path)
    with client:
        # 2-char Chinese substring rejected
        r_short = client.post(
            "/api/v1/ignore-rules",
            json={"ruleType": "field", "fieldKey": "条款", "reason": "尝试2字符宽泛匹配"},
        )
        assert r_short.status_code == 400

        # Protected high-risk field rejected
        r_prot = client.post(
            "/api/v1/ignore-rules",
            json={"ruleType": "field", "fieldKey": "Amnt", "reason": "尝试豁免保额"},
        )
        assert r_prot.status_code == 400
        assert r_prot.json()["error"]["code"] == "hard_guard_violation"


# ---------------------------------------------------------------------------
# 11. Four-way consistency: batch_report, alert_notify, archive records, frontend JSON
# ---------------------------------------------------------------------------


def test_d1_four_way_consistency_and_alert_dead_condition_fix(tmp_path):
    client, app = _make_client(tmp_path)
    with client:
        client.put(
            "/api/v1/workbench-settings",
            json={
                "alerts": {
                    "enabled": True,
                    "smtpHost": "smtp.example.com",
                    "smtpPort": 587,
                    "smtpUseTls": True,
                    "smtpUsername": "notify@example.com",
                    "smtpPassword": "secret",
                    "recipients": ["ops@example.com"],
                }
            },
        )
        now = datetime.now(timezone.utc)
        cov, cov_comp = _full_pass_coverage()

        with app.state.session_factory() as session:
            # Verify alert_notify._record_attachment_failure dead condition fix
            settings_row = ensure_settings(session, app.state.settings)
            err_meta = _record_attachment_failure(
                session,
                settings_row,
                job_id="job_dead_cond",
                event="batch_job",
                level="P1",
                category="批量任务告警",
                status="missing",
                error_message="源 JSON 缺失",
            )
            assert err_meta["jobMatched"] is False
            assert err_meta["status"] == "missing"

            # Seed batch job with 4 policies covering PASS, FAIL(non-core stamp), INCOMPLETE(OCR), REVIEW_REQUIRED
            job = BatchJobRow(
                id="job_d1_matrix",
                created_at=now,
                updated_at=now,
                started_at=now,
                finished_at=now,
                trigger="MANUAL",
                status="COMPLETED",
                total_items=4,
                success_items=4,
                failed_items=0,
                name="D1四方一致性矩阵",
            )
            session.add(job)
            session.flush()

            scenarios = [
                (
                    "POL-PASS",
                    "PASS",
                    "PASS",
                    "NONE",
                    "一致",
                    [],
                    cov,
                    cov_comp,
                ),
                (
                    "POL-NONCORE-STAMP",
                    "FAIL",
                    "FAIL",
                    "P1",
                    "存在异常",
                    [
                        {
                            "id": "D-S1",
                            "diffType": "graphic",
                            "risk": "high",
                            "fieldLabel": "公章",
                            "evidence": {"kind": "stamp_changed"},
                        }
                    ],
                    cov,
                    cov_comp,
                ),
                (
                    "POL-OCR-INCOMPLETE",
                    "INCOMPLETE",
                    "INCOMPLETE",
                    "P1",
                    "无法判定",
                    [],
                    dict(cov, ocr="failed"),
                    {"passEligible": False, "uninspectedRegions": [{"module": "ocr", "blocking": True}]},
                ),
                (
                    "POL-REVIEW",
                    "REVIEW_REQUIRED",
                    "REVIEW_REQUIRED",
                    "P2",
                    "需复核",
                    [{"id": "D-R1", "diffType": "text", "risk": "medium", "needsReview": True}],
                    cov,
                    cov_comp,
                ),
            ]

            items: list[BatchJobItemRow] = []
            for idx, (pno, rec_v, exp_fv, exp_al, eng_v, diffs, s_cov, s_cov_comp) in enumerate(scenarios, start=1):
                task_id = f"PC-D1-{idx}"
                rec_id = f"VR-20261213-D10{idx}"
                task = PdfCompareTaskRow(
                    id=task_id,
                    created_at=now,
                    updated_at=now,
                    status="completed",
                    verdict=eng_v,
                    old_file_name="old.pdf",
                    new_file_name="new.pdf",
                    old_path="",
                    new_path="",
                    result_json={
                        "id": task_id,
                        "verdict": eng_v,
                        "diffs": diffs,
                        "summary": {"coverage": s_cov, "coverageCompleteness": s_cov_comp},
                    },
                )
                rec = VerificationRecordRow(
                    id=rec_id,
                    created_at=now,
                    updated_at=now,
                    policy_no=pno,
                    document_type="policy_contract",
                    document_key=pno,
                    mode="THREE_WAY_REAL",
                    verdict=rec_v,
                    reviewer="batch-worker",
                    source="BATCH_S3",
                    compare_task_id=task_id,
                    compare_diffs_snapshot=diffs,
                    stats={},
                    vision_models_used=[],
                    checks_snapshot=_core_pass_checks(pno),
                    top_diffs_summary=[],
                )
                item = BatchJobItemRow(
                    id=f"item_d1_{idx}",
                    job_id=job.id,
                    policy_no=pno,
                    status="SUCCESS",
                    verification_record_id=rec_id,
                    compare_task_id=task_id,
                    outcome=rec_v,
                    created_at=now,
                    updated_at=now,
                    finished_at=now,
                )
                session.add_all([task, rec, item])
                items.append(item)
            session.commit()

            # 1. Batch report check
            report = build_batch_report(session, job, items=items, settings=app.state.settings)
            assert report["reportScope"] == REPORT_SCOPE
            assert report["summary"]["passPolicies"] == 1
            assert report["summary"]["failPolicies"] == 1
            assert report["summary"]["incompletePolicies"] == 1
            assert report["summary"]["reviewRequiredPolicies"] == 1
            assert report["summary"]["p1AlertPolicies"] == 2
            assert report["summary"]["p2AlertPolicies"] == 1
            assert report["summary"]["consistentPolicies"] == 1
            assert report["summary"]["inconsistentPolicies"] == 1
            assert report["summary"]["nonPassPolicies"] == 3

            by_pno = {p["policyNo"]: p for p in report["policies"]}
            for pno, _rv, exp_fv, exp_al, *_ in scenarios:
                p_entry = by_pno[pno]
                assert p_entry["finalVerdict"] == exp_fv
                assert p_entry["alertLevel"] == exp_al
                assert p_entry["consistent"] is (exp_fv == "PASS")

                # 2. Archive floor & record API consistency check
                rec_row = session.get(VerificationRecordRow, p_entry["verificationRecordId"])
                assert rec_row is not None
                api_rec = to_api(rec_row)
                assert api_rec["finalVerdict"] == exp_fv
                assert api_rec["alertLevel"] == exp_al

                floor = evaluate_archive_verdict_floor(
                    session,
                    compare_task_id=rec_row.compare_task_id,
                    checks_snapshot=rec_row.checks_snapshot,
                    compare_diffs_snapshot=rec_row.compare_diffs_snapshot,
                    active_ignore_rules=[],
                    policy_no=pno,
                    product_name="",
                    old_name="old.pdf",
                    new_name="new.pdf",
                )
                assert floor["finalVerdict"] == exp_fv
                assert floor["alertLevel"] == exp_al

                # Single-policy S3 payload consistency check
                single = build_single_policy_result_payload(api_rec)
                assert single["finalVerdict"] == exp_fv
                assert single["alertLevel"] == exp_al

            # 3. Alert notify check: P1 triggered with BOTH non-core FAIL and INCOMPLETE policies
            with patch("app.services.alert_notify.send_smtp_mail") as mocked_mail:
                notify_batch_job_finished(session, app.state.settings, job, items, batch_report=report)
                mocked_mail.assert_called_once()
                kwargs = mocked_mail.call_args.kwargs
                assert "[P1]" in kwargs["subject"]
                assert "POL-NONCORE-STAMP" in kwargs["body"]
                assert "POL-OCR-INCOMPLETE" in kwargs["body"]
                assert "POL-REVIEW" in kwargs["body"]
                assert "POL-PASS" not in kwargs["body"]

            # 4. P2-only batch alert check (when only REVIEW_REQUIRED exists)
            review_only_report = {
                **report,
                "policies": [by_pno["POL-PASS"], by_pno["POL-REVIEW"]],
                "summary": {
                    **report["summary"],
                    "consistentPolicies": 1,
                    "inconsistentPolicies": 1,
                    "passPolicies": 1,
                    "failPolicies": 0,
                    "incompletePolicies": 0,
                    "reviewRequiredPolicies": 1,
                    "p1AlertPolicies": 0,
                    "p2AlertPolicies": 1,
                },
            }
            with patch("app.services.alert_notify.send_smtp_mail") as mocked_p2:
                notify_batch_job_finished(session, app.state.settings, job, [items[0], items[3]], batch_report=review_only_report)
                mocked_p2.assert_called_once()
                assert "[P2]" in mocked_p2.call_args.kwargs["subject"]
                assert "POL-REVIEW" in mocked_p2.call_args.kwargs["body"]


# ---------------------------------------------------------------------------
# 12. Independent adversarial ignore-rule tests (CN numerals, full-width,
#     mixed/fused events, missing evidence, historical exemption stripping,
#     and legitimate low-risk exemption precision)
# ---------------------------------------------------------------------------


def test_d1_adversarial_ignore_rules_cn_numerals_fullwidth_polarity_and_mixed_events():
    full_region = IgnoreRuleRow(
        id="IR-ADV-REGION",
        name="全页区域规则",
        rule_type="region",
        template_prefix="",
        page=1,
        x1=0.0,
        y1=0.0,
        x2=1.0,
        y2=1.0,
        tolerance=1.0,
        enabled=True,
    )
    adversarial_diffs = [
        # Simplified Chinese numerals
        {
            "id": "ADV-CN-NUM",
            "diffType": "text",
            "risk": "high",
            "oldPage": 1,
            "oldBBox": {"x": 10, "y": 10, "w": 20, "h": 5},
            "oldText": "等待期为九十天",
            "newText": "等待期为一百八十天",
        },
        # Financial uppercase Chinese numerals & amount
        {
            "id": "ADV-CN-FIN",
            "diffType": "business_content",
            "risk": "high",
            "oldPage": 1,
            "oldBBox": {"x": 10, "y": 15, "w": 20, "h": 5},
            "oldText": "人民币壹拾万元整",
            "newText": "人民币贰拾万元整",
        },
        # Full-width digits, thousands separator & percent
        {
            "id": "ADV-FW-AMT",
            "diffType": "text",
            "risk": "high",
            "oldPage": 1,
            "oldBBox": {"x": 10, "y": 20, "w": 20, "h": 5},
            "oldText": "基本保额１００，０００元，赔付８０％",
            "newText": "基本保额１００，０００元，赔付６０％",
        },
        # Chinese date
        {
            "id": "ADV-CN-DATE",
            "diffType": "text",
            "risk": "high",
            "oldPage": 1,
            "oldBBox": {"x": 10, "y": 25, "w": 20, "h": 5},
            "oldText": "二〇二六年一月一日生效",
            "newText": "二〇二六年二月一日生效",
        },
        # Chinese ratio (成/百分之)
        {
            "id": "ADV-CN-RATIO",
            "diffType": "text",
            "risk": "high",
            "oldPage": 1,
            "oldBBox": {"x": 10, "y": 30, "w": 20, "h": 5},
            "oldText": "按百分之八十给付",
            "newText": "按百分之六十给付",
        },
        # Restrictive polarity & double negation
        {
            "id": "ADV-POLARITY-ONLY",
            "diffType": "business_content",
            "risk": "high",
            "oldPage": 1,
            "oldBBox": {"x": 10, "y": 35, "w": 20, "h": 5},
            "oldText": "本公司仅承担意外身故责任",
            "newText": "本公司承担意外身故责任",
        },
        {
            "id": "ADV-DOUBLE-NEG",
            "diffType": "business_content",
            "risk": "high",
            "oldPage": 1,
            "oldBBox": {"x": 10, "y": 40, "w": 20, "h": 5},
            "oldText": "并非不承担给付责任",
            "newText": "不承担给付责任",
        },
        # High-risk substantive diff with missing text evidence
        {
            "id": "ADV-EMPTY-HIGH",
            "diffType": "graphic",
            "risk": "high",
            "oldPage": 1,
            "oldBBox": {"x": 10, "y": 45, "w": 20, "h": 10},
            "oldText": "",
            "newText": "",
        },
        # Fused event mixing low-risk layout text with high-risk nested channel/subDiff
        {
            "id": "ADV-FUSED-MIX",
            "diffType": "layout",
            "risk": "low",
            "oldPage": 1,
            "oldBBox": {"x": 10, "y": 55, "w": 20, "h": 5},
            "oldText": "样式微调A",
            "newText": "样式微调B",
            "evidence": {
                "channels": ["visual", "stamps"],
                "subDiffs": [
                    {"diffType": "text", "oldText": "等待期90天", "newText": "等待期180天"}
                ],
            },
        },
    ]

    _, out_diffs, cnt = apply_ignore_rules([full_region], compare_diffs=adversarial_diffs)
    assert cnt == 0
    for d in out_diffs:
        assert not d.get("exempted"), f"Adversarial bypass succeeded on {d['id']}!"
        assert d.get("ignoreGuardBlocked") is True

    # Even with ZERO active ignore rules, historical/forged exempted=True on high-risk diffs MUST be stripped
    forged = [dict(adversarial_diffs[0], exempted=True, exemptRuleId="IR-LEGACY")]
    _, stripped, cnt_empty = apply_ignore_rules([], compare_diffs=forged)
    assert cnt_empty == 0
    assert not stripped[0].get("exempted")
    assert stripped[0].get("ignoreGuardBlocked") is True


def test_d1_legitimate_low_risk_exemption_still_works_without_false_positive():
    layout_rule = IgnoreRuleRow(
        id="IR-LAYOUT-OK",
        name="页眉样式微调豁免",
        rule_type="region",
        template_prefix="",
        page=1,
        x1=0.0,
        y1=0.0,
        x2=0.5,
        y2=0.2,
        tolerance=0.2,
        enabled=True,
    )
    low_risk_diffs = [
        {
            "id": "LR-STYLE",
            "diffType": "layout",
            "risk": "low",
            "oldPage": 1,
            "oldBBox": {"x": 10, "y": 5, "w": 15, "h": 4},
            "oldText": "电子保单样稿标题",
            "newText": "电子保单正式标题",
        },
        {
            "id": "LR-VIS",
            "diffType": "graphic",
            "risk": "low",
            "oldPage": 1,
            "oldBBox": {"x": 12, "y": 8, "w": 10, "h": 4},
            "evidence": {"kind": "visual_antialiasing", "ssimAfter": 0.92},
        },
    ]
    _, out, cnt = apply_ignore_rules([layout_rule], compare_diffs=low_risk_diffs)
    assert cnt == 2
    assert all(d.get("exempted") is True for d in out)

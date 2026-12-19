"""The real HTTP boundary records upstream failures from both consumers."""

from app.services.final_verify import final_verify_with_ai
from app.services.pdf_compare.llm_triage import run_batch_llm_assist
from tests.test_model_scene import business, matrix, scene_server, assert_matrix_http


def test_saved_policy_with_missing_core_rows_cannot_pass():
    only_check = {"fieldKey": "ContNo", "status": "MATCH", "oldPdfValue": "POL000001", "newPdfValue": "POL000001"}
    coverage = dict.fromkeys(("text", "tables", "vectors", "images", "visual", "objects", "qr", "ocr", "integrity"), "verified")
    final = final_verify_with_ai(
        checks_snapshot=[only_check],
        comparison={"verdictCode": "CONSISTENT", "documentType": "policy_contract",
                    "summary": {"coverage": coverage}, "coreChecks": [only_check]},
    )
    assert final["verdict"] == "PENDING_RETEST"
    assert not final["aiUsed"]


def test_comparison_and_final_verify_keep_real_failed_traces(scene_server):
    state, events = scene_server
    state["behavior"] = "500"
    row = vars(matrix().rows[0])
    result = run_batch_llm_assist([], policy_id="policy_contract", core_checks=[row])
    assert result["status"] == "degraded_error"
    assert result["aiCalls"][0]["errorCode"] == "http_500"
    assert result["aiCalls"][0]["requestAttempts"] == 2
    final = final_verify_with_ai(
        checks_snapshot=[row], comparison={
            "verdictCode": "HAS_DIFFERENCES", "documentType": "policy_contract", "coreChecks": [row],
        },
    )
    assert final["verdict"] == "FAIL"
    assert not final["aiUsed"]
    assert final["aiTrace"]["errorCode"] == "http_500"
    assert final["aiTrace"]["requestAttempts"] == 2
    assert len(business(events)) == 4
    for event in business(events):
        assert assert_matrix_http(event)["checks"] == [row]


def test_all_match_core_fields_still_trigger_matrix_ai_review(scene_server):
    from app.services.ai_matrix import FIELD_KEYS

    _state, events = scene_server
    all_match_rows = [
        {
            "fieldKey": key,
            "status": "MATCH",
            "oldPdfValue": "POL000001" if key == "ContNo" else "100000",
            "newPdfValue": "POL000001" if key == "ContNo" else "100000",
        }
        for key in sorted(FIELD_KEYS["policy_contract"])
    ]
    coverage = dict.fromkeys(
        ("text", "tables", "vectors", "images", "visual", "objects", "qr", "ocr", "integrity"),
        "verified",
    )
    # Even with legacy persisted maxBatchSize=12, all 16 MATCH core fields must trigger AI review.
    result = run_batch_llm_assist(
        [],
        policy_id="policy_contract",
        core_checks=all_match_rows,
        config={"enabled": True, "maxBatchSize": 12},
    )
    assert result["status"] == "completed"
    assert result["inputScope"]["coreFieldCount"] == len(all_match_rows)
    assert len(result["aiCalls"]) == 1
    assert result["aiCalls"][0]["status"] == "succeeded"

    final = final_verify_with_ai(
        checks_snapshot=all_match_rows,
        comparison={
            "verdictCode": "CONSISTENT",
            "documentType": "policy_contract",
            "summary": {"coverage": coverage},
            "coreChecks": all_match_rows,
        },
        llm_assist_config={"enabled": True, "maxBatchSize": 12},
    )
    assert final["verdict"] == "PASS"
    assert final["aiUsed"] is True
    assert final["aiTrace"]["status"] == "succeeded"
    assert len(business(events)) == 2


def test_generic_doc_and_empty_core_checks_still_invoke_ai_base(scene_server):
    _state, events = scene_server
    result = run_batch_llm_assist(
        [{"id": "DIFF-0001", "risk": "high", "diffType": "text"}],
        policy_id="generic_doc",
        core_checks=[],
    )
    assert result["status"] == "completed"
    assert len(result["aiCalls"]) == 1
    assert result["aiCalls"][0]["status"] == "succeeded"
    assert len(business(events)) == 1
    sent = assert_matrix_http(business(events)[0])
    assert sent["documentType"] == "generic_doc"
    assert sent["checks"][0]["fieldKey"] == "DocumentDiffSummary"
    assert sent["checks"][0]["status"] == "BOTH_DIFF"

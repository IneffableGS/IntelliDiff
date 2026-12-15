"""Phase 1A pure-Python unit test suite for CIVS Unified Comparison Platform Core.

Compatible with BOTH `python3 -m unittest` (stdlib only, runnable even in
minimal offline containers without pytest/SQLAlchemy) AND `pytest`.
"""

from __future__ import annotations

import ast
import json
import re
import sys
import unittest
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parents[1]
_REPO_ROOT = _BACKEND_DIR.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.services.compare_engines.pdf_engine import PdfCompareEnginePlugin  # noqa: E402
from app.services.compare_platform.formats import (  # noqa: E402
    PDF_MAX_FILE_BYTES,
    FormatDetectionError,
    get_default_format_registry,
)
from app.services.compare_platform.protocol import (  # noqa: E402
    UNIFIED_PROTOCOL_VERSION,
    ComparisonResult,
    Provenance,
    UnifiedConfidence,
    UnifiedCoverageLedger,
    UnifiedDifference,
    UnifiedEvidence,
    UnifiedLocation,
    map_pdf_task_to_unified_result,
    map_unified_review_status_to_pdf,
    overlay_reviews_on_unified_result,
    validate_unified_result,
)
from app.services.compare_platform.registry import (  # noqa: E402
    EngineRegistry,
    EngineRouteError,
    EngineRouter,
    get_default_engine_registry,
)
from app.services.compare_platform.task_model import (  # noqa: E402
    CompareTaskStatus,
    is_terminal_status,
    normalize_task_status,
    validate_transition,
)
from app.services.rbac_policy import match_route_policy  # noqa: E402


class TestFormatDetectionAndSecurity(unittest.TestCase):
    def setUp(self) -> None:
        self.registry = get_default_format_registry()

    def test_valid_pdf_detected_by_magic(self) -> None:
        res = self.registry.detect_file(b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n", filename="policy.pdf", content_type="application/pdf")
        self.assertEqual(res.formatFamily, "pdf")
        self.assertEqual(res.detectedBy, "magic")
        self.assertTrue(res.supported)
        self.assertFalse(res.spoofingDetected)

    def test_pdf_extension_spoofing_rejected(self) -> None:
        png_bytes = b"\x89PNG\r\n\x1a\nfake-png-content"
        with self.assertRaises(FormatDetectionError) as ctx:
            self.registry.detect_file(png_bytes, filename="disguised.pdf", content_type="application/pdf", strict=True)
        self.assertEqual(ctx.exception.code, "format_spoofing_detected")
        self.assertEqual(ctx.exception.status_code, 400)

    def test_pdf_magic_renamed_to_txt_rejected(self) -> None:
        with self.assertRaises(FormatDetectionError) as ctx:
            self.registry.detect_file(b"%PDF-1.4\nbody", filename="hidden.txt", content_type="text/plain", strict=True)
        self.assertEqual(ctx.exception.code, "format_spoofing_detected")

    def test_json_format_detected_as_active_structured_data(self) -> None:
        res = self.registry.detect_file(b'{"a": 1}', filename="config.json", content_type="application/json", strict=True)
        self.assertEqual(res.formatFamily, "structured_data")
        self.assertEqual(res.subformat, "json")
        self.assertTrue(res.supported)
        self.assertFalse(res.spoofingDetected)

    def test_non_strict_detect_reports_spoofing_without_raising(self) -> None:
        res = self.registry.detect_file(b"plain text", filename="fake.pdf", strict=False)
        self.assertFalse(res.supported)
        self.assertTrue(res.spoofingDetected)
        self.assertTrue(bool(res.spoofingReason))

    def test_empty_and_oversized_pdf_rejected(self) -> None:
        with self.assertRaises(FormatDetectionError) as empty_ctx:
            self.registry.detect_file(b"", filename="empty.pdf", strict=True)
        self.assertEqual(empty_ctx.exception.code, "empty_file")

        oversized = b"%PDF-1.7\n" + (b"0" * (PDF_MAX_FILE_BYTES + 1))
        with self.assertRaises(FormatDetectionError) as big_ctx:
            self.registry.detect_file(oversized, filename="huge.pdf", strict=True)
        self.assertEqual(big_ctx.exception.code, "payload_too_large")
        self.assertEqual(big_ctx.exception.status_code, 413)

    def test_all_6_phase2_3_formats_are_active(self) -> None:
        active = self.registry.list_active()
        self.assertEqual(
            [item["formatFamily"] for item in active],
            ["pdf", "image", "text", "markdown", "structured_data", "code"],
        )
        planned = self.registry.list_planned()
        self.assertEqual(planned, [])


class TestEngineRegistryAndRouter(unittest.TestCase):
    def setUp(self) -> None:
        self.registry = get_default_engine_registry()
        self.router = EngineRouter(self.registry)

    def test_pdf_routes_deterministically_with_option_validation(self) -> None:
        routed = self.router.route("pdf", options={"documentType": "policy_contract", "compareMode": "native_roi_fast", "llmEnabled": "true"})
        self.assertEqual(routed.capability.engineId, "pdf_v31")
        self.assertEqual(routed.validatedOptions["documentType"], "policy_contract")
        self.assertEqual(routed.validatedOptions["compareMode"], "native_roi_fast")
        self.assertIs(routed.validatedOptions["llmEnabled"], True)

    def test_invalid_document_type_rejected(self) -> None:
        with self.assertRaises(EngineRouteError) as ctx:
            self.router.route("pdf", options={"documentType": "unknown_kind"})
        self.assertEqual(ctx.exception.code, "invalid_parameters")

    def test_unsupported_format_rejected_and_all_6_active_formats_route(self) -> None:
        for fmt in ("pdf", "image", "text", "markdown", "structured_data", "code"):
            routed = self.router.route(fmt)
            self.assertIn(fmt, routed.capability.formatFamilies)
        with self.assertRaises(EngineRouteError) as ctx:
            self.router.route("video_mp4")
        self.assertEqual(ctx.exception.code, "unsupported_format")

    def test_duplicate_registration_blocked(self) -> None:
        reg = EngineRegistry()
        reg.register(PdfCompareEnginePlugin())
        with self.assertRaises(ValueError):
            reg.register(PdfCompareEnginePlugin())


class TestUnifiedProtocolAndFailClosed(unittest.TestCase):
    def _real_engine_v31_task(self, **overrides) -> dict:
        """Exact shape emitted by Engine v3.1 (`backend/app/services/pdf_compare/engine.py`)."""
        base = {
            "id": "PC-REAL-V31-001",
            "status": "completed",
            "verdict": "存在异常",
            "standardVerdict": "HAS_DIFFERENCES",
            "finalVerdict": "FAIL",
            "finalVerdictLabel": "不一致",
            "coreFieldVerdict": "FAIL",
            "documentVerdict": "FAIL",
            "alertLevel": "P1",
            "engineVersion": "engine-v3.1-recovery-rc1",
            "coverageContractVersion": "coverage-contract-v3.1",
            "irSchemaVersion": "diff-event-ir-v1.0",
            "documentType": "policy_contract",
            "statement": "检测到基本保险金额与等待期差异",
            "oldFile": {"name": "baseline.pdf", "size": 1024, "sha256": "aaa", "pageCount": 4, "pdfVersion": "1.7"},
            "newFile": {"name": "target.pdf", "size": 1048, "sha256": "bbb", "pageCount": 4, "pdfVersion": "1.7"},
            "summary": {
                "oldPageCount": 4,
                "newPageCount": 4,
                "matchedPages": 4,
                "diffCount": 2,
                "highRiskCount": 1,
                "reviewCount": 0,
                "coverage": {"text": "full", "tables": "full", "visual": "native_roi_fast", "notes": []},
                "coverageCompleteness": {
                    "contractVersion": "coverage-contract-v3.1",
                    "passEligible": True,
                    "blockingUninspectedCount": 0,
                    "unknownScopeCount": 0,
                    "byModule": {"text": "inspected", "tables": "inspected", "visual": "inspected"},
                    "uninspectedRegions": [],
                },
            },
            "diffs": [
                {
                    "id": "D-REAL-1",
                    "diffType": "numeric",
                    "risk": "high",
                    "noiseTier": "critical",
                    "confidence": 0.96,
                    "needsReview": False,
                    "oldPage": 2,
                    "newPage": 2,
                    "oldText": "100,000元",
                    "newText": "200,000元",
                    "oldBBoxPdf": {"x0": 72.5, "y0": 140.0, "x1": 210.0, "y1": 158.5},
                    "newBBoxPdf": {"x0": 72.5, "y0": 140.0, "x1": 214.0, "y1": 158.5},
                    "fieldKey": "sumInsured",
                    "fieldLabel": "基本保险金额",
                    "method": "text_diff",
                    "evidenceIds": ["EV-100"],
                    "evidence": {"reason": "关键保额数值发生变化"},
                },
                {
                    "id": "D-REAL-2",
                    "diffType": "text",
                    "risk": "low",
                    "noiseTier": "review",
                    "confidence": None,
                    "needsReview": True,
                    "oldPage": 3,
                    "newPage": 3,
                    "oldText": "备注A",
                    "newText": "备注B",
                    "oldBBoxPdf": None,
                    "newBBoxPdf": None,
                    "method": "layout_diff",
                    "evidence": {"reason": "人工标记为误报的页眉差异"},
                },
            ],
            "uninspectedRegions": [],
            "coreChecks": [{"fieldKey": "sumInsured", "fieldLabel": "基本保险金额", "status": "DIFF"}],
            "pageMatches": [{"oldPage": 1, "newPage": 1}],
            "diffCards": [{"cardId": "C-1"}],
            "differenceEvents": [{"eventId": "E-1"}],
            "rawEvidences": [{"evidenceId": "EV-100"}],
            "evidenceRelations": [{"from": "EV-100", "to": "E-1"}],
            "stageTimingsMs": {"extract": 120, "visual": 40},
            "aiObservability": {"invocations": [], "stageTimingsMs": {"extract": 120, "visual": 40}},
            "limitations": [],
            "error": "",
            "reviews": {
                "D-REAL-1": {"status": "confirmed", "note": "人工复核确认", "updatedAt": "2026-12-14T00:00:00Z"},
                "D-REAL-2": {"status": "rejected", "note": "确认为扫描噪点误报", "updatedAt": "2026-12-14T00:01:00Z"},
            },
        }
        base.update(overrides)
        return base

    def test_real_engine_v31_mapping_preserves_dict_bbox_coverage_and_reviews(self) -> None:
        task = self._real_engine_v31_task()
        unified = map_pdf_task_to_unified_result(task, unified_task_id="CMP-ABCDEF123456").to_dict()
        self.assertEqual(validate_unified_result(unified), [])
        self.assertEqual(unified["protocolVersion"], UNIFIED_PROTOCOL_VERSION)
        self.assertEqual(unified["taskId"], "CMP-ABCDEF123456")
        self.assertEqual(unified["sourceTable"], "pdf_compare_tasks")
        self.assertEqual(unified["sourceTaskId"], "PC-REAL-V31-001")
        self.assertEqual(unified["verdict"], "FAIL")
        # Real Engine v3.1 coverageCompleteness dict MUST parse cleanly to complete
        self.assertEqual(unified["coverage"]["completeness"], "complete")
        self.assertTrue(unified["coverage"]["isComplete"])
        self.assertEqual(unified["coverage"]["totalUnits"], 4)
        self.assertEqual(unified["coverage"]["inspectedUnits"], 4)

        self.assertEqual(len(unified["differences"]), 2)
        d1, d2 = unified["differences"]
        # Dict {x0,y0,x1,y1} bbox MUST be normalized to [x0,y0,x1,y1]
        self.assertEqual(d1["category"], "numeric")
        self.assertEqual(d1["severity"], "high")
        self.assertEqual(d1["title"], "基本保险金额")
        self.assertEqual(d1["description"], "关键保额数值发生变化")
        self.assertEqual(d1["location"]["locationType"], "pdf_bbox")
        self.assertEqual(d1["location"]["bbox"], [72.5, 140.0, 210.0, 158.5])
        self.assertEqual(d1["location"]["targetBbox"], [72.5, 140.0, 214.0, 158.5])
        self.assertEqual(d1["reviewStatus"], "confirmed")
        self.assertEqual(d1["confidence"]["score"], 0.96)
        self.assertEqual(d1["confidence"]["calibrationStatus"], "heuristic_uncalibrated")

        # Legacy pdf_compare_store status "rejected" MUST map to unified "false_positive"
        self.assertEqual(d2["reviewStatus"], "false_positive")
        self.assertEqual(d2["location"]["locationType"], "pdf_page")
        # Confidence must NOT be fabricated when absent in raw PDF diff
        self.assertIsNone(d2["confidence"].get("score"))
        self.assertEqual(d2["confidence"]["calibrationStatus"], "unavailable")

        # Lossless PDF extensions preserved
        pdf_ext = unified["extensions"]["pdf"]["payload"]
        self.assertEqual(pdf_ext["coreChecks"], [{"fieldKey": "sumInsured", "fieldLabel": "基本保险金额", "status": "DIFF"}])
        self.assertEqual(pdf_ext["diffCards"], [{"cardId": "C-1"}])
        self.assertEqual(pdf_ext["stageTimingsMs"], {"extract": 120, "visual": 40})

    def test_review_status_roundtrip_and_immutable_evidence_overlay(self) -> None:
        self.assertEqual(map_unified_review_status_to_pdf("pending"), ("pending", "unreviewed"))
        self.assertEqual(map_unified_review_status_to_pdf("confirmed"), ("confirmed", "confirmed"))
        self.assertEqual(map_unified_review_status_to_pdf("false_positive"), ("false_positive", "rejected"))
        self.assertEqual(map_unified_review_status_to_pdf("exempted"), ("exempted", "rejected"))
        self.assertEqual(map_unified_review_status_to_pdf("ignored"), ("ignored", "rejected"))
        with self.assertRaises(ValueError):
            map_unified_review_status_to_pdf("invalid_status")

        unified = map_pdf_task_to_unified_result(self._real_engine_v31_task()).to_dict()
        orig_evidences = json.dumps(unified["differences"][0]["evidences"], sort_keys=True)
        projected = overlay_reviews_on_unified_result(
            unified,
            {"D-REAL-1": {"status": "exempted", "note": "白名单条款豁免"}},
        )
        self.assertEqual(projected["differences"][0]["reviewStatus"], "exempted")
        self.assertEqual(projected["differences"][0]["reviewNote"], "白名单条款豁免")
        # Original evidence entries MUST remain completely immutable
        self.assertEqual(json.dumps(projected["differences"][0]["evidences"], sort_keys=True), orig_evidences)

    def test_fail_closed_forbids_pass_on_uninspected_or_unknown_coverage(self) -> None:
        # Case 1: passEligible=False with blocking uninspected region
        task_uninspected = self._real_engine_v31_task(
            verdict="一致",
            standardVerdict="CONSISTENT",
            finalVerdict="PASS",
            diffs=[],
            summary={
                "oldPageCount": 3,
                "newPageCount": 3,
                "matchedPages": 2,
                "coverage": {"notes": []},
                "coverageCompleteness": {
                    "contractVersion": "coverage-contract-v3.1",
                    "passEligible": False,
                    "blockingUninspectedCount": 1,
                    "unknownScopeCount": 0,
                    "uninspectedRegions": [{"page": 3, "reason": "ocr_timeout"}],
                },
            },
        )
        unified_1 = map_pdf_task_to_unified_result(task_uninspected).to_dict()
        self.assertEqual(unified_1["verdict"], "INCOMPLETE")
        self.assertEqual(validate_unified_result(unified_1), [])

        # Case 2: unknown coverage completeness MUST ALSO NOT emit PASS
        task_unknown = self._real_engine_v31_task(
            verdict="一致",
            standardVerdict="CONSISTENT",
            finalVerdict="PASS",
            diffs=[],
            summary={"oldPageCount": 2, "newPageCount": 2, "coverage": {}},
        )
        unified_2 = map_pdf_task_to_unified_result(task_unknown).to_dict()
        self.assertEqual(unified_2["coverage"]["completeness"], "unknown")
        self.assertNotEqual(unified_2["verdict"], "PASS")
        self.assertEqual(unified_2["verdict"], "REVIEW_REQUIRED")
        self.assertEqual(validate_unified_result(unified_2), [])

    def test_validator_catches_forced_fail_closed_violation_including_unknown(self) -> None:
        bad = map_pdf_task_to_unified_result(self._real_engine_v31_task(diffs=[])).to_dict()
        bad["verdict"] = "PASS"
        bad["coverage"]["completeness"] = "unknown"
        bad["coverage"]["isComplete"] = False
        errs = validate_unified_result(bad)
        self.assertTrue(any("fail-closed" in e for e in errs))

    def test_polymorphic_locations_cover_all_8_planned_format_families(self) -> None:
        """Contract proof: unified-diff-protocol-v1.0 cleanly represents PDF + Phase 2-3 formats."""
        locations = [
            ("pdf", UnifiedLocation(side="both", locationType="pdf_bbox", page=1, targetPage=1, bbox=[10, 20, 100, 40], targetBbox=[10, 20, 105, 40])),
            ("text", UnifiedLocation(side="both", locationType="line_range", lineStart=12, lineEnd=14, columnStart=1, columnEnd=42, charStart=310, charEnd=352)),
            ("image", UnifiedLocation(side="both", locationType="pixel_rect", bbox=[120, 240, 480, 520], regionLabel="seal_region")),
            ("markdown", UnifiedLocation(side="both", locationType="markdown_node", lineStart=20, lineEnd=25, path="heading[2]/table[1]/row[3]", nodeType="table_cell")),
            ("code", UnifiedLocation(side="both", locationType="code_ast_node", lineStart=42, lineEnd=58, columnStart=4, columnEnd=20, path="module/class:OrderService/fn:calculate_premium", nodeType="FunctionDef", symbolName="calculate_premium")),
            ("structured_data", UnifiedLocation(side="both", locationType="json_path", path="$.policy.coverage[0].sumInsured")),
            ("structured_data", UnifiedLocation(side="both", locationType="xml_xpath", path="/ns:Policy/ns:Benefit[@code='A1']/ns:Amount", namespaceUri="urn:civs:policy:v2")),
            ("structured_data", UnifiedLocation(side="both", locationType="csv_cell", rowIndex=18, columnName="annual_premium", recordKey="POL-2026-00018")),
        ]
        for idx, (fmt, loc) in enumerate(locations, start=1):
            result = ComparisonResult(
                protocolVersion=UNIFIED_PROTOCOL_VERSION,
                taskId=f"CMP-CONTRACT-{idx:02d}",
                sourceTable="compare_tasks",
                sourceTaskId=f"CMP-CONTRACT-{idx:02d}",
                formatFamily=fmt,
                engineId=f"{fmt}_contract_v1",
                engineVersion="contract-test-1.0",
                status="succeeded",
                verdict="FAIL",
                verdictLabel="不一致",
                statement=f"Contract check for {loc.locationType}",
                baselineArtifact={"name": f"base.{fmt}", "size": 128},
                targetArtifact={"name": f"target.{fmt}", "size": 132},
                summary={"diffCount": 1},
                coverage=UnifiedCoverageLedger(completeness="complete", isComplete=True, inspectedUnits=1, totalUnits=1),
                differences=[
                    UnifiedDifference(
                        diffId=f"D-FMT-{idx:02d}",
                        category=fmt,
                        changeType="modified",
                        severity="medium",
                        title=f"{loc.locationType} difference",
                        description="Contract verification fixture",
                        baselineValue="old",
                        targetValue="new",
                        location=loc,
                        provenance=Provenance(
                            engineId=f"{fmt}_contract_v1",
                            engineVersion="contract-test-1.0",
                            detector="contract_detector",
                            channel=fmt,
                        ),
                        confidence=UnifiedConfidence(score=None, calibrationStatus="not_applicable"),
                        evidences=[
                            UnifiedEvidence(
                                evidenceId=f"EV-FMT-{idx:02d}",
                                evidenceType=loc.locationType,
                                detector="contract_detector",
                                summary="fixture",
                            )
                        ],
                    )
                ],
            )
            payload = json.loads(json.dumps(result.to_dict()))
            self.assertEqual(validate_unified_result(payload), [], f"Failed for {fmt}/{loc.locationType}")
            self.assertEqual(payload["differences"][0]["location"]["locationType"], loc.locationType)


class TestTaskStateMachineRbacAndSchemaContract(unittest.TestCase):
    def test_task_lifecycle_transitions(self) -> None:
        self.assertTrue(validate_transition("queued", "running"))
        self.assertTrue(validate_transition("running", "succeeded"))
        self.assertTrue(validate_transition("running", "cancelled"))
        self.assertFalse(validate_transition("succeeded", "running"))
        self.assertFalse(validate_transition("failed", "queued"))
        self.assertEqual(normalize_task_status("completed"), CompareTaskStatus.SUCCEEDED)
        self.assertTrue(is_terminal_status("completed"))
        self.assertFalse(is_terminal_status("running"))

    def test_all_unified_compare_routes_covered_by_default_deny_rbac(self) -> None:
        expected = [
            ("GET", "/api/v1/compare/capabilities", False, False),
            ("POST", "/api/v1/compare/detect", False, True),
            ("POST", "/api/v1/compare/tasks", False, True),
            ("GET", "/api/v1/compare/tasks", False, False),
            ("GET", "/api/v1/compare/tasks/CMP-123", False, False),
            ("GET", "/api/v1/compare/tasks/CMP-123/evidences", False, False),
            ("PATCH", "/api/v1/compare/tasks/CMP-123/diffs/D-1", False, True),
            ("POST", "/api/v1/compare/tasks/CMP-123/cancel", False, True),
        ]
        for method, path, exp_public, exp_csrf in expected:
            pol = match_route_policy(method, path)
            self.assertIsNotNone(pol, f"Missing RBAC policy for {method} {path}")
            assert pol is not None
            self.assertEqual(pol.public, exp_public)
            self.assertEqual(pol.requires_csrf, exp_csrf)

    def test_mysql_schema_sql_includes_compare_tasks_matching_orm_and_contract(self) -> None:
        # 1) Parse JSON nullability contracts from schema_contract.py
        contract_path = _BACKEND_DIR / "app" / "services" / "schema_contract.py"
        contract_tree = ast.parse(contract_path.read_text(encoding="utf-8"))
        consts: dict[str, object] = {}
        for node in contract_tree.body:
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
                if node.target.id in {"JSON_NOT_NULL_COLUMNS", "JSON_NULLABLE_COLUMNS"}:
                    consts[node.target.id] = ast.literal_eval(node.value)
        not_null_cols = {c for t, c in consts.get("JSON_NOT_NULL_COLUMNS", ()) if t == "compare_tasks"}
        nullable_cols = {c for t, c in consts.get("JSON_NULLABLE_COLUMNS", ()) if t == "compare_tasks"}
        self.assertEqual(not_null_cols, {"options_json", "reviews_json"})
        self.assertEqual(nullable_cols, {"unified_result_json"})

        # 2) Parse every mapped column from backend/app/models/compare.py
        model_path = _BACKEND_DIR / "app" / "models" / "compare.py"
        model_tree = ast.parse(model_path.read_text(encoding="utf-8"))
        orm_cols: list[str] = []
        for node in model_tree.body:
            if isinstance(node, ast.ClassDef) and node.name == "CompareTaskRow":
                for item in node.body:
                    if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                        orm_cols.append(item.target.id)
        self.assertGreaterEqual(len(orm_cols), 20)

        # 3) Verify docs/mysql-schema.sql defines compare_tasks with every ORM column and matching JSON nullability
        sql_path = _REPO_ROOT / "docs" / "mysql-schema.sql"
        sql_text = sql_path.read_text(encoding="utf-8")
        m = re.search(
            r"CREATE TABLE IF NOT EXISTS\s+compare_tasks\s*\((.*?)\)\s*ENGINE=",
            sql_text,
            flags=re.IGNORECASE | re.DOTALL,
        )
        self.assertIsNotNone(m, "docs/mysql-schema.sql must define compare_tasks table")
        body = m.group(1)
        for col in orm_cols:
            self.assertRegex(
                body,
                rf"(?m)^\s*{re.escape(col)}\s+",
                f"docs/mysql-schema.sql compare_tasks missing ORM column `{col}`",
            )
        for col in not_null_cols:
            self.assertRegex(body, rf"(?mi)^\s*{re.escape(col)}\s+JSON\s+NOT\s+NULL\b")
        for col in nullable_cols:
            self.assertRegex(body, rf"(?mi)^\s*{re.escape(col)}\s+JSON\s+NULL\b")


if __name__ == "__main__":
    unittest.main()

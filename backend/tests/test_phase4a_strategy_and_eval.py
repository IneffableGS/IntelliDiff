"""Unit & integration tests for Phase 4A Intelligent Verification Strategy, Cross-Verifier & Benchmark."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.services.document_ai.evaluation import (  # noqa: E402
    ExperimentExecutionMode,
    compute_cer,
    compute_diff_detection_metrics,
    compute_field_accuracy,
    compute_numeric_accuracy,
    compute_routing_metrics,
    compute_table_cell_accuracy,
    run_controlled_ablation_suite,
    sample_process_resources,
    write_experiment_report,
)
from app.services.document_ai.protocol import DocumentAIMode, DocumentAIProfile  # noqa: E402
from app.services.document_ai.strategy import (  # noqa: E402
    CrossVerificationStatus,
    EngineSource,
    EngineTier,
    NormalizedEvidenceUnit,
    ReviewPriority,
    RoutingBudget,
    RoutingPolicyConfig,
    assess_insurance_field_routing,
    assess_page_difficulty,
    compare_critical_numeric_tokens,
    cross_verify_page_evidence,
    extract_critical_numeric_tokens,
    get_engine_scenario_matrix,
    get_insurance_field_matrix,
    normalize_deterministic_page_evidence,
    normalize_document_ai_evidence,
    plan_document_routing,
)
from benchmarks.document_ai_benchmark.build_benchmark import (  # noqa: E402
    BENCHMARK_ROOT,
    build_benchmark_assets,
)


class TestPhase4APageRouter(unittest.TestCase):
    def test_scenario_matrix_covers_core_tiers(self) -> None:
        matrix = get_engine_scenario_matrix()
        self.assertGreaterEqual(len(matrix), 6)
        ids = {m["scenarioId"] for m in matrix}
        self.assertIn("clean_native_vector", ids)
        self.assertIn("cmap_garbled_or_pua", ids)
        self.assertIn("complex_insurance_table", ids)

    def test_clean_native_page_stays_on_native_engine(self) -> None:
        a = assess_page_difficulty(
            {
                "pageNumber": 1,
                "textExtractable": True,
                "charCount": 420,
                "text": "保险合同编号：SYNTH20260001 基本保险金额：100,000.00元 等待期90天",
                "garbledNativeText": False,
                "needsOcr": False,
                "tables": [],
            }
        )
        self.assertEqual(a.priority_tier, "P3_CLEAN")
        self.assertEqual(a.ideal_engine, EngineTier.NATIVE_PDF)
        self.assertGreaterEqual(a.native_text_quality, 0.95)

    def test_cmap_garbled_and_complex_table_scoring(self) -> None:
        a_cmap = assess_page_difficulty(
            {
                "pageNumber": 2,
                "textExtractable": True,
                "charCount": 80,
                "text": "保险责任 \ufffd\ufffd\ue001 给付比例 150%",
                "garbledNativeText": True,
                "ocrError": True,
            }
        )
        self.assertTrue(a_cmap.cmap_anomaly)
        self.assertEqual(a_cmap.priority_tier, "P0_CRITICAL")
        self.assertEqual(a_cmap.ideal_engine, EngineTier.PADDLE_PP_OCRV5)

        a_tbl = assess_page_difficulty(
            {
                "pageNumber": 3,
                "textExtractable": False,
                "needsOcr": True,
                "tableError": True,
                "tables": [{"boundaryUncertain": True, "hasMergedCells": True}],
                "crossPageTableContinuation": True,
                "hasInsuranceCriticalContent": True,
            }
        )
        self.assertTrue(a_tbl.has_complex_table_or_layout)
        self.assertEqual(a_tbl.ideal_engine, EngineTier.PADDLE_VL_1_8)
        self.assertGreaterEqual(a_tbl.difficulty_score, 70.0)

    def test_routing_enforces_off_batch_profile_sync_and_budget_guards(self) -> None:
        pages = [
            {"pageNumber": 1, "textExtractable": True, "charCount": 300, "text": "正常原生条款文本内容超过二十字符。"},
            {"pageNumber": 2, "textExtractable": False, "needsOcr": True, "ocrError": True, "hasInsuranceCriticalContent": True},
            {"pageNumber": 3, "textExtractable": False, "needsOcr": True, "tableError": True, "tables": [{"boundaryUncertain": True}]},
            {"pageNumber": 4, "textExtractable": True, "garbledNativeText": True, "ocrError": True},
        ]

        # OFF mode -> zero remote calls
        plan_off = plan_document_routing(pages, policy=RoutingPolicyConfig(document_ai_mode=DocumentAIMode.OFF, remote_healthy=True))
        self.assertEqual(plan_off["remoteSelectedCount"], 0)
        self.assertEqual(plan_off["remoteGloballyBlockedReason"], "document_ai_off")

        # Batch isolation -> zero remote calls when batch_allowed=False
        plan_batch = plan_document_routing(
            pages,
            policy=RoutingPolicyConfig(
                document_ai_mode=DocumentAIMode.SHADOW,
                remote_healthy=True,
                is_batch=True,
                batch_allowed=False,
            ),
        )
        self.assertEqual(plan_batch["remoteSelectedCount"], 0)
        self.assertEqual(plan_batch["remoteGloballyBlockedReason"], "batch_isolation_blocked")

        # Sync interactive mode blocks VL even when VL is active profile
        plan_sync_vl = plan_document_routing(
            pages,
            policy=RoutingPolicyConfig(
                document_ai_mode=DocumentAIMode.SHADOW,
                active_remote_profile=DocumentAIProfile.VL,
                remote_healthy=True,
                is_sync_interactive=True,
                vl_allowed_in_sync=False,
            ),
        )
        self.assertEqual(plan_sync_vl["remoteSelectedCount"], 0)

        # Async lightweight with max_ai_pages_per_doc=2 picks top 2 difficult pages and skips clean page 1
        plan_lw = plan_document_routing(
            pages,
            policy=RoutingPolicyConfig(
                document_ai_mode=DocumentAIMode.SHADOW,
                active_remote_profile=DocumentAIProfile.LIGHTWEIGHT,
                remote_healthy=True,
                is_sync_interactive=False,
                budget=RoutingBudget(max_ai_pages_per_doc=2),
            ),
        )
        self.assertEqual(plan_lw["remoteSelectedCount"], 2)
        self.assertNotIn(1, plan_lw["remoteSelectedPages"])
        for dec in plan_lw["decisions"]:
            if dec["invokeRemoteAi"]:
                self.assertEqual(dec["remoteProfile"], "lightweight")


class TestPhase4AInsuranceAndCrossVerifier(unittest.TestCase):
    def test_insurance_matrix_covers_all_26_core_fields(self) -> None:
        policy_fields = get_insurance_field_matrix("policy_contract")
        manual_fields = get_insurance_field_matrix("product_manual")
        self.assertEqual(len(policy_fields), 16)
        self.assertEqual(len(manual_fields), 10)

        r_clean = assess_insurance_field_routing("Amnt", page_signals=[])
        self.assertEqual(r_clean["recommendedEngine"], EngineTier.NATIVE_PDF.value)
        self.assertFalse(r_clean["auxiliaryTriggered"])

        r_tbl = assess_insurance_field_routing("BenefitTableSummary", page_signals=["cross_page_table_continuation"])
        self.assertEqual(r_tbl["recommendedEngine"], EngineTier.PADDLE_VL_1_8.value)
        self.assertTrue(r_tbl["auxiliaryTriggered"])

    def test_critical_numeric_guardrails_preserve_thousands_and_short_integers(self) -> None:
        toks = extract_critical_numeric_tokens("基本保险金额：100,000.00元，等待期90天，保证利率3.5%")
        self.assertIn("100000.00元", toks)
        self.assertIn("90天", toks)
        self.assertIn("3.5%", toks)

        diff = compare_critical_numeric_tokens("等待期90天，金额100,000.00元", "等待期180天，金额100000.00元")
        self.assertTrue(diff.has_conflict)
        self.assertIn("90天", diff.only_in_source_a)
        self.assertIn("180天", diff.only_in_source_b)
        self.assertIn("100000.00元", diff.shared)

    def test_cross_verifier_classifies_four_states_and_never_mutates_authority(self) -> None:
        det_page = {
            "pageNumber": 2,
            "blocks": [
                {"text": "保单号：SYNTH20260002", "bbox": [40, 40, 300, 65]},
                {"text": "基本保险金额：100,000.00元", "bbox": [40, 80, 340, 105]},
                {"text": "仅基线存在条款备注", "bbox": [40, 120, 340, 145]},
            ],
            "tables": [{"rows": [["年度", "现金价值"], ["5", "48500"]]}],
        }
        ai_res = {
            "ok": True,
            "degraded": False,
            "profile": "vl",
            "pages": [
                {
                    "pageNo": 2,
                    "textBlocks": [
                        {"text": "保单号：SYNTH20260002", "bbox": [40, 40, 300, 65], "confidence": 0.98},
                        {"text": "基本保险金额：200,000.00元", "bbox": [40, 80, 340, 105], "confidence": 0.96},
                        {"text": "等待期：180天（辅助额外发现）", "bbox": [40, 200, 360, 225], "confidence": 0.95},
                    ],
                    "tables": [
                        {"html": "<table><tr><th>年度</th><th>现金价值</th></tr><tr><td>5</td><td>49200</td></tr></table>", "confidence": 0.94}
                    ],
                }
            ],
        }

        base_units = normalize_deterministic_page_evidence(det_page)
        aux_units = normalize_document_ai_evidence(ai_res, default_page_no=2)
        report = cross_verify_page_evidence(page_no=2, baseline_units=base_units, auxiliary_units=aux_units)

        self.assertFalse(report.authoritative_verdict_mutated)
        self.assertFalse(report.authoritative_diffs_mutated)
        self.assertFalse(report.authoritative_core_checks_mutated)
        self.assertEqual(report.overall_review_priority, ReviewPriority.P0_IMMEDIATE)
        self.assertGreaterEqual(report.summary_counts[CrossVerificationStatus.AGREED.value], 1)
        self.assertGreaterEqual(report.summary_counts[CrossVerificationStatus.CONFLICTED.value], 2)
        self.assertGreaterEqual(report.summary_counts[CrossVerificationStatus.MISSING.value], 2)
        alert_codes = {a["code"] for a in report.risk_alerts}
        self.assertIn("potential_missed_or_conflicting_numeric_diff", alert_codes)
        self.assertIn("potential_baseline_omission", alert_codes)

    def test_cross_verifier_degraded_ai_marks_uncertain(self) -> None:
        base_u = [NormalizedEvidenceUnit("n1", EngineSource.NATIVE_PDF, "text", 1, "保费1000元", confidence=0.99)]
        aux_u = [NormalizedEvidenceUnit("a1", EngineSource.PADDLE_PP_OCRV5, "text", 1, "保费1000元", confidence=0.55, garbled_or_degraded=True)]
        rep = cross_verify_page_evidence(page_no=1, baseline_units=base_u, auxiliary_units=aux_u, ai_degraded=True, ai_degrade_reason="ai_partial")
        self.assertEqual(rep.summary_counts[CrossVerificationStatus.UNCERTAIN.value], 1)
        self.assertTrue(any(a["code"] == "ai_degraded_fallback" for a in rep.risk_alerts))


class TestPhase4AMetricsAndControlledBenchmark(unittest.TestCase):
    def test_exact_metrics_formulas(self) -> None:
        self.assertEqual(compute_cer("100000", "100000"), 0.0)
        self.assertAlmostEqual(compute_cer("100000", "200000"), 1 / 6, places=4)
        self.assertEqual(compute_field_accuracy({"Amnt": "100,000"}, "基本保额 100,000 元")["accuracy"], 1.0)
        self.assertEqual(compute_numeric_accuracy(["100,000.00", "90"], "100000.00 and 90")["accuracy"], 1.0)
        t_acc = compute_table_cell_accuracy([["Y", "CV"], ["1", "500"]], [["Y", "CV"], ["1", "600"]])
        self.assertEqual(t_acc["cellAccuracy"], 0.75)
        self.assertTrue(t_acc["structureMatch"])
        d_m = compute_diff_detection_metrics({"D1", "D2"}, {"D1", "D3"})
        self.assertEqual(d_m["precision"], 0.5)
        self.assertEqual(d_m["recall"], 0.5)
        self.assertEqual(d_m["missRate"], 0.5)
        r_m = compute_routing_metrics({2, 4}, {2}, total_pages=4)
        self.assertEqual(r_m["precision"], 1.0)
        self.assertEqual(r_m["recall"], 0.5)
        self.assertEqual(r_m["wastedCallRate"], 0.0)
        res = sample_process_resources()
        self.assertGreater(res["rssMb"], 0.0)

    def test_controlled_ablation_runner_simulated_provenance_and_routing_roi(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp_dir = Path(tmp_str)
            pdf_dir = tmp_dir / "pdfs"
            out_dir = tmp_dir / "out"
            build_benchmark_assets(metadata_root=BENCHMARK_ROOT, pdf_out_dir=pdf_dir, write_metadata=False)
            report = run_controlled_ablation_suite(
                benchmark_dir=BENCHMARK_ROOT,
                pdf_dir=pdf_dir,
                execution_mode=ExperimentExecutionMode.SIMULATED_MOCK,
                active_profile_for_e=DocumentAIProfile.LIGHTWEIGHT,
            )
            self.assertEqual(report["executionMode"], "SIMULATED_MOCK")
            self.assertFalse(report["isRealModelEvidence"])
            self.assertIn("模拟", report["provenanceDisclaimer"])
            self.assertEqual(report["sampleCount"], 8)
            for gid in ("A", "B", "C", "D", "E"):
                self.assertIn(gid, report["groups"])

            # Group E eliminates wasted calls on clean native pages vs brute-force C/D
            self.assertEqual(report["groups"]["E"]["evidenceCoverage"]["wastedCallRate"], 0.0)
            self.assertGreater(report["groups"]["C"]["evidenceCoverage"]["wastedCallRate"], 0.0)
            self.assertLess(
                report["groups"]["E"]["evidenceCoverage"]["totalAiCalls"],
                report["groups"]["C"]["evidenceCoverage"]["totalAiCalls"],
            )
            self.assertTrue(report["antiLeakageEnforced"])

            j_path, m_path = write_experiment_report(report, out_dir)
            self.assertTrue(j_path.is_file() and m_path.is_file())
            reloaded = json.loads(j_path.read_text(encoding="utf-8"))
            self.assertFalse(reloaded["isRealModelEvidence"])
            self.assertIn("SIMULATED_MOCK", m_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main(verbosity=2)

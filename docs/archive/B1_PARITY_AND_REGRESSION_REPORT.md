# Track B1 Parity and Regression Report (`engine-v2.0-b1`)

## 1. 全量自动化测试回归

| 检查项 | 执行命令 | 实测结果 |
| :--- | :--- | :--- |
| Track B1 专项单测 + 契约兼容 + 迁徙测试 | `pytest -q tests/test_track_b1_policy_layer.py` | **3 passed** |
| 全量后端自动化测试集（含 A1/A2/A3/B1/批核/导出/真样测试） | `pytest -q -W ignore::DeprecationWarning` | **`187 passed, 0 failed`**（`112.03s`） |

---

## 2. 电子保单迁移前后逐项等价对照 (`PolicyContractPolicy` vs `GenericDocPolicy` vs Track A3)

### 2.1 受控电子保单专项对照（`test_b1_electronic_policy_parity_diffs_risk_evidence_coverage_confidence_verdict`）

| 对照维度 | 一致样本 (`consistent`) | 含保额与现金价值篡改样本 (`diff`) | 结论 |
| :--- | :--- | :--- | :--- |
| `diffs` 数量与条目字段 | `auto == explicit == generic` (0 差异) | `auto == explicit == generic`（逐条 `diffType` 一致） | 100% 等价 |
| `risk` 风险等级 | 完全一致 | 完全一致（`high` 数值与表格单元格差异不变） | 100% 等价 |
| `evidence` 结构化证据 | 完全一致 | 完全一致 | 100% 等价 |
| `coverage` 覆盖度状态 | `res_auto == res_explicit == res_generic` | `res_auto == res_explicit == res_generic` | 100% 等价 |
| `confidence` (`detectionConfidence` / `alignmentConfidence`) | 完全一致 | 完全一致（标量与分项结构均无漂移） | 100% 等价 |
| `verdict` / `standardVerdict` | `一致` (`CONSISTENT`) | `存在异常` (`FAIL`) | 100% 等价 |
| `coreChecks`（15 要素核验与 `batch_verify._extract_core_checks`） | 100% 相等 | 100% 相等 | 零回归 |

### 2.2 `gt-v1.0.0` (`dev + val` 29 对) 逐对无损迁移验证 (`scratch/verify_b1_a3_parity.py`)

| 指标 | Track A3 (`b37f79d`) | Track B1 (`engine-v2.0-b1`) | 差异数 |
| :--- | :---: | :---: | :---: |
| `page_matching.overall_accuracy` | `1.000` | **`1.000`** | **0** |
| `diff_detection.tp / fn / fp / dup` | `41 / 2 / 11 / 24` | **`41 / 2 / 11 / 24`** | **0** |
| `recall` | `0.9535` | **`0.9535`** | **0** |
| `critical_missed` | `0` | **`0`** | **0** |
| `verdict_evaluation.exact_match` | `29 / 29` | **`29 / 29`** | **0** |
| `fail_closed_violations` | `0` | **`0`** | **0** |
| 逐对 `(pred_verdict, tp, fn, fp)` 失配数 (`PARITY_MISMATCHES`) | — | **`0`** | **0** |

---

## 3. Schema 迁移与向后兼容性实测

- 构造缺失 `document_type` / `document_key` 的旧版 SQLite 数据库，执行 `ensure_schema()` 后自动增量建列、建索引，并将历史 `policy_no = 'POL-LEGACY-001'` 自动回填为 `document_type = 'policy_contract'`, `document_key = 'POL-LEGACY-001'`。
- 在 FastAPI 全链路上验证仅传入 `documentType="product_manual"` 与 `documentKey="RZ:111107:V2"`（不传 `policyNo`）的多轮归档、按 `(documentType, documentKey)` 自动递增 `roundNo` 串联，以及离线 ZIP 报告（`verification_records.csv`）保留完整记录。

# Track B2 Implementation Report — 产品说明书策略与护栏化 Batch LLM

**Branch**: `codex/engine-v2.0-b2` (parent: `codex/engine-v2.0-b1` @ `3bf16cd`)  
**Engine Version**: `engine-v2.0-b2`

## 1. 交付范围

严格遵循已审批架构与 Decision 3 / Decision 4 / Decision 5 约束，在保留 `engine-v2.0-b1` 全部策略抽象与电子保单兼容性基础上完成：

1. **产品说明书领域策略 (`ProductManualPolicy`)**
   - 文件：`backend/app/services/doc_policies/product_manual.py`
   - Prompt 命名空间：`backend/app/prompts/policies/product_manual/{triage.v1.txt, extract_fallback.v1.txt}`
   - 注册表接入：`backend/app/services/doc_policies/registry.py`、`backend/app/services/doc_policies/__init__.py`
   - 文档身份识别：`extract_document_identity` 从产品说明书正文中抽取 `issuerCode`（如 `RZ` / `HX`）、`productCode`（如 `111107`）与 `versionTag`（如 `瑞众一号版`），组成标准 `documentKey`（如 `RZ:111107:瑞众一号版`），无保单号时仍可唯一归档与追踪。
   - 产品说明书结构化要素核验：构建 10 项核心检查（`InsurerName`、`ProductName`、`ClauseReference`、`EligibilityCondition`、`BenefitScope`、`Exclusions`、`PayoutFormula`、`DisclaimerNote`、`VersionOrFiling`、`BenefitTableSummary`）。

2. **Decision 4 变更子串风险分类矩阵**
   - 在 `ProductManualPolicy.adjust_diff_risk` 中基于实际变更子串（`changedSpans`）进行精细分类：
     - **维持高风险（不可降级）**：利益演示/给付表数据（`table_data` -> `payout_or_benefit_table`）、公司主体名称变更（`insurer_entity`）、正式产品/条款名称变更（`formal_clause_title`）、保险责任或责任免除变更（`coverage_or_exclusion`）、监管提示/数值/假设/费率/性别条件变更（`regulatory_or_assumption_or_numeric` / `eligibility_or_assumption`）。
     - **版本号变更**：`product_version` 至少保留 `medium`（原 `high` 则维持 `high`），要求人工复核。
     - **纯示范案例虚构姓名与纯页码尾注降级**：仅变更示范案例虚构姓名（如 `被保险人：华先生，30周岁` → `被保险人：陈先生，30周岁`，单字姓氏子串通过上下文 `oldSpan`/`newSpan` 扩展校验，且排除任何数字、停用词/性别年龄词或企业主体/书名号重叠）或纯页码重编/删除（`pagination_footer`），降级为 `risk="low"`, `needsReview=False`, `evidence.informational=True`，同时完整保留 `evidence.originalRisk` 供审计追踪。
   - **Substantive 裁定联动**：
     - `backend/app/services/pdf_compare/engine.py` `_substantive` 判定排除 `risk == "low" and evidence.get("informational")`。
     - `backend/app/services/records.py` `evaluate_archive_verdict_floor` 对仅含 `low + informational` 差异不强制拉低为 `不通过`，维持未降级实质高/中风险的 HTTP `409` 护栏拦截。

3. **Decision 3 默认启用（Default-On）护栏化 Batch LLM**
   - 核心模块：`backend/app/services/pdf_compare/llm_triage.py`（`DEFAULT_LLM_ASSIST_CONFIG` 默认 `enabled=True`、`BatchLlmClient` / `ModelSceneBatchLlmClient`、`run_batch_llm_assist`）。
   - 双层 Kill Switch：
     - **系统级设置**：`backend/app/models/workbench_settings.py`、`backend/app/services/schema_migrate.py`（SQLite 与 MySQL 同步迁移 `llm_assist_json`）、`backend/app/services/workbench_settings.py`（`public_llm_assist` / `get_llm_assist_config` / `llmAssist` 校验更新）。
     - **单任务级开关**：`backend/app/api/v1/pdf_compare.py`（`llmEnabled` 表单字段）、`backend/app/services/pdf_compare_store.py`、`backend/app/services/batch_verify.py`、`backend/app/services/batch_pipeline.py`。
   - **严格职责隔离与降级契约**：
     - 确定性引擎先行运行；Batch LLM 仅作为独立只读辅助分析层运行，不得删除、合并或降级任何确定性 `diffs`，不得修改 `verdict`、`coverage` 或 `confidence`。
     - LLM 输出建议须经逐字原文引用校验并标记 `LLM_SUGGESTION`；若建议与确定性结论冲突，记入 `conflicts` 并标注 `deterministic_authoritative`。
     - 无可用大模型场景配置、超时或异常时平滑降级为对应状态（`disabled_by_setting`、`disabled_by_task`、`degraded_unconfigured`、`degraded_timeout`、`degraded_error`），绝不阻断或拖垮确定性核验流程。

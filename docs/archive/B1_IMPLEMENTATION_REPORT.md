# Track B1 Implementation Report (`engine-v2.0-b1`)

## 1. 基线、分支与改造范围

- **隔离工作区**：`D:\Print-Platform-engine-v2-a1`
- **分支基线**：由 Track A3 封板分支 `codex/engine-v2.0-a3` (`b37f79d`) 分出 `codex/engine-v2.0-b1`
- **引擎版本标识**：`engineVersion = "engine-v2.0-b1"`
- **核心设计原则**：抽离文档类型策略层并无损迁移电子保单 15 要素核验规则，严格保持与 Track A3 100% 一致的差异检出、风险定级、Evidence、Coverage、Confidence 与 Verdict 裁定行为。

---

## 2. 核心交付模块

### 2.1 文档类型策略包 (`backend/app/services/doc_policies/`)
- `base.py`：定义 `DocumentIdentity`、`PolicyInfo`、`PolicyDiffContext` 及策略抽象基类 `BaseDocumentPolicy`。
- `policy_contract.py`：实现 `PolicyContractPolicy`（`policy_id="policy_contract"`），将原 `batch_verify.py` 中 15 项电子保单核验正则、选单行屏蔽逻辑、选项字典归一化及 `extract_policy_core_checks` 完整迁移至策略类；`adjust_diff_risk` 保持严格无侵入（返回 `None`）。
- `generic_doc.py`：实现 `GenericDocPolicy`（`policy_id="generic_doc"`）通用文档兜底策略，不篡改引擎底层差异与裁定。
- `registry.py` / `detector.py`：实现策略注册表及 `resolve_policy` 自动/显式路由（`auto` 模式下依据文书特征评分，也可通过 API 传入 `documentType` 显式指定）。

### 2.2 提示词命名空间与主链路接入
- `backend/app/prompts/__init__.py`：保留既有 `render`、`prompt_revision`、`scene_shell` 不变，新增 `render_policy_prompt` 与 `get_policy_prompt_meta`（支持 `policies/<doc_type>/<task>.v<N>.txt` 与 SHA-256 哈希回溯）；新增 `policies/policy_contract/semantic_diff.v1.txt` 与 `final_verify.v1.txt`。
- `backend/app/services/batch_verify.py`：复用 `doc_policies.policy_contract`，消除双份正则重复定义。
- `backend/app/services/pdf_compare/engine.py`、`pdf_compare_store.py`、`api/v1/pdf_compare.py`：支持可选 `documentType` 入参并附加只读策略元数据（`documentType`、`policyInfo`、`documentIdentity`、`coreChecks`、`summary.policy`），电子保单全部差异/风险/覆盖度/置信度/裁定与 A3 保持逐项一致。

### 2.3 归档 Schema 演化（Decision 5 向后兼容）
- `backend/app/models/records.py` & `backend/app/services/schema_migrate.py`：为 `verification_records` 在 SQLite 与 MySQL 同步增加可幂等升级列 `document_type`（默认 `'policy_contract'`）与 `document_key`（含索引），并通过 `_backfill_document_identity` 自动将历史记录 `policy_no` 回填至 `document_key`。
- `backend/app/services/records.py` & `api/v1/records.py` & `report_export.py`：支持基于 `(documentType, documentKey)` 创建、分轮关联（`roundNo` / `previousRecordId`）、列表筛选及 HTML/Markdown/CSV/ZIP 导出；同时完全兼容只传 `policyNo` 的电子保单既有契约。

---

## 3. 验收结论

**`PASS`**（所有 187 项后端单测与 29 对 `gt-v1.0.0` 对照零偏差通过）。

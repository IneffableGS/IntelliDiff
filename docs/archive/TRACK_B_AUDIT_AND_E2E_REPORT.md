# Track B 独立审计、缺陷修复与浏览器端到端走查报告

**Repository**: `D:\Print-Platform-engine-v2-a1`  
**Audited Range**: `b37f79d..62700f0` (`codex/engine-v2.0-b1` / `b2` / `b3`)  
**Completion Date**: 2026-12-03

---

## 1. 独立只读审计汇总与逐项修复

针对 Track B 全量变更（43 个文件），分别从**代码/契约/逻辑**与**安全/护栏/规范**两个维度开展独立只读审查，所有确认缺陷已全部在 `codex/engine-v2.0-b3` 修复并通过回归验证：

| 严重级 | 发现问题 | 修复位置与措施 |
| :--- | :--- | :--- |
| **CRITICAL** | **缺失 `policy_contract`/`generic_doc` 聚类提示词且 LLM 异常未隔离**：`render_policy_prompt(..., "triage")` 在 `try/except` 外部执行且缺 `policy_contract/triage.v1.txt` 与通用兜底，一旦开启默认 Batch LLM 且配置大模型，非产品说明书比对直接抛 `FileNotFoundError`；恶意/异形 LLM JSON（如 `diffNotes: []`）亦可导致崩溃 | 新增 `backend/app/prompts/policies/policy_contract/triage.v1.txt` 与 `backend/app/prompts/tasks/triage.txt`；将 `render_policy_prompt` 移入 `try/except` 并提供 `tasks/triage.txt` 兜底；对 `run_batch_llm_assist` 主体及 `engine.py` 调用点加全捕获平滑降级；严格校验各 JSON 字段容器类型与条目上限 |
| **CRITICAL** | **前端完全忽略 `engineTask.coreChecks`，非电子保单无法通过核心矩阵与终验**：`App.tsx` 与 `final-verifications` 始终运行 15 项电子保单规则并将空白项判为 `BOTH_DIFF / blocker`，导致完全一致的产品说明书被判为 `严禁上线 · 致命` 并被 HTTP 409 拦截 | 在 `src/utils/pdfCompareHelpers.ts` 新增 `mapEngineCoreChecksToThreeWay`，`src/App.tsx` 对非 `policy_contract` 任务切换使用 `engineTask.coreChecks` 驱动矩阵、统计与归档；`api/v1/pdf.py` 与 `final_verify.py` 适配 `documentType`/`documentKey` 且不强塞 15 项电子保单字段 |
| **CRITICAL** | **归档 HTTP 409 护栏可被客户端伪造字段绕过，且未校验 `compareTaskId` 存在性**：缺少/伪造 `compareTaskId` 时信任客户端 `evidence.informational`/`kind`；无忽略规则时直接落盘客户端伪造的 `exempted=True`；有 `compareTaskId` 时未用后端任务差异覆盖客户端 `compareDiffsSnapshot` | `api/v1/records.py` 强制校验 `compareTaskId` 存在性（不存在返回 HTTP 400）、始终先剥离客户端伪造豁免标记，并在关联任务存在时用后端 `result_json.diffs` 权威覆盖持久化快照；`records.py` `_inspect_diffs` 区分 `trust_informational` 开关，防止无关联任务时伪造低风险/豁免字段绕过 409 |
| **CRITICAL** | **`ProductManualPolicy._find_snippet` 在英文括号版本号 `(xxx版)` 处 `AttributeError` 崩溃** | `product_manual.py` 改为 `next((g for g in m.groups() if g), m.group(0))` |
| **HIGH** | **单边页码尾注 `or` 逻辑误降级实质文本 & 坐标空间错位**：`is_page_footer(old_text) or is_page_footer(new_text)` 会在单边页码变化时将另一侧正文降为 `low`；`normalize_text` 索引错位传给原始文本 | `product_manual.py` 改为所有非空侧均满足 `is_page_footer` 才降级；`old_norm`/`new_norm` 统一对齐 `changedSpans` 偏移 |
| **HIGH** | **CSV 公式注入风险（CWE-1236）及 `compare_diffs.csv` 缺文档标识列** | `report_export.py` 新增 `_safe_csv_cell` 中和 `=`/`+`/`-`/`@`/`\t`/`\r`，补齐 `compare_diffs.csv` 的文档类型/标识列，并强化 HTML 数值与 Markdown 表格单元转义 |
| **HIGH** | **`ModelSceneBatchLlmClient` 超时退出阻塞 & 返回列表无上限**：`with ThreadPoolExecutor` 退出时 `wait=True` 导致超时仍阻塞；列表字段未截断 | 改用 `finally: pool.shutdown(wait=False, cancel_futures=True)`，补充 `maxConcurrency` 信号量限流，限制列表上限并收紧引用长度阈值（`suggestions >= 6`，兜底抽取 `>= 4` 或模式匹配且校验 `fieldKey`） |
| **HIGH** | **MySQL 增量迁移缺少 `document_type`/`document_key` 索引与历史回填** | `schema_migrate.py` MySQL 分支补全两列索引与 `_backfill_document_identity(conn)` |
| **HIGH** | **`ProductManualPolicy` 自动路由平局误判 & `batch_verify.py` 丢弃策略检查与 `documentKey`** | `policy_contract.py` 对含 `产品说明书` 且无保单核心号样张施加 `-0.50` 惩罚；`batch_verify.py` 保留非保单 `coreChecks`、输出 `documentKey` 并排除 `low + informational` |
| **HIGH** | **前后端 `llmAssist` 设置、`llmAssist` 响应、`logicalTables` 与覆盖度词汇多处契约漂移** | 统一 `WorkbenchSettingsPanel.tsx` 与 `llm_triage.py` `llmAssist` 白名单键（`maxBatchSize`、`timeoutSeconds`、`allowFallbackExtract` 等）；同步 `RealPdfDualViewer.tsx`、`pdfCompare.ts`、`pdfCompareHelpers.ts` 读取 `elapsedMs`、`claim`、`quoteVerified`、`matchedLogicalCount` 与规范覆盖度状态枚举 |
| **MEDIUM / LOW** | **`VerificationRecordsPanel` & `analytics.py` 按 `policyNo` 分组折叠 Bug；紧凑上传栏隐藏类型开关；`documentType` 缺枚举校验；`DESIGN.md` 主正文与更新日志不一致** | 台账列表、详情、检索、导出文件名与 `analytics.py` 统一采用 `(documentType, documentKey \|\| policyNo)` 复合键；紧凑上传条保留类型切换与 AI 开关；`pdf_compare.py` 与 `records.py` 强制 `documentType` 白名单；同步更新 `DESIGN.md` 主正文 |

---

## 2. 修复后全量自动化与回归验证

所有检查均在最终修复提交后、无并发负载干扰下完整重跑通过：

1. **前端静态检查、单测与构建（`npm run check`）**：
   - `tsc --noEmit`：**0 errors**
   - `tsx --test "src/**/*.test.ts"`：**37 passed, 0 failed**（`470.70ms`，含 `src/utils/pdfCompareHelpers.test.ts` 6 项测试）
   - `vite build`：**成功**（`1718 modules transformed`，`672ms`）
2. **后端全量测试套件（`pytest -q -W ignore::DeprecationWarning`）**：
   - **192 passed, 0 failed**（`121.95s`，含新增 [test_track_b_audit_fixes.py](file:///D:/Print-Platform-engine-v2-a1/backend/tests/test_track_b_audit_fixes.py)）
3. **历史电子保单无损回归（`gt-v1.0.0` `dev + val` 29 组）**：
   - **`PARITY_MISMATCHES = 0`**（29/29 与 `engine-v2.0-a3` 裁定与差异计数完全等价）
4. **真实产品说明书端到端正式 API 复核**：
   - Task `PC-C10737FF`（`1984.0ms`）：`docType=product_manual`、`docKey=RZ:111107:瑞众一号版`、`diffs=14`、`high=4`、`tables=verified`、`llm=degraded_unconfigured`、HTTP `409` 护栏拦截、`compare_diffs.csv` 保留 `14` 条差异。

---

## 3. 真实浏览器端到端走查（`http://127.0.0.1:8011`）

以宿主隔离库 + 已构建 `dist/` 启动服务端，在浏览器中上传两份真实产品说明书 PDF（`old_111107.pdf` 4 页 vs `new_111107.pdf` 7 页）完成全流程实测：

- **登录与上传比对**：账号 `17018690` 登录（`POST /api/v1/sessions` `201`），双版上传自动触发比对（`POST /api/v1/pdf-compare/tasks` `201`，耗时 `3.2s`，`PC-B11AB897`）。
- **紧凑条与双模结果展示**：
  - 紧凑上传条保留「文档类型」选择与「AI 辅助」开关。
  - 顶部标识条正确显示 `文档类型：产品说明书`、`文档标识：RZ:111107:瑞众一号版` 及各通道覆盖状态（`表格：已核验`、`正文：部分核验`、`矢量：部分核验`、`图像：无该对象`、`视觉：按模式跳过`、`OCR：无需执行`、`二维码：部分核验`、`PDF对象：部分核验`）。
  - 差异区准确列出 4 项实体/条款高风险变更及 `华先生 -> 陈先生`（`轻微` + `提示项`）差异；核心字段对照矩阵展示 10 项产品说明书指标（`一致 6 · 差异 4`，含 `5 张逻辑表`）。
- **跨页重排流、热力图 V-10 空态与只读 AI 抽屉**：
  - 「跨页重排流」展示页间拓扑（`旧 P.1 → 新 P.1+2 · 待复核`、`旧 P.2 → 新 P.3` 等）及 `已匹配逻辑表 5 张（基准 5 / 新版 5）· 状态 已核验`。
  - 「视觉热力图」在无配对页（`P.1 / 7` 与 `P.4 / 7`）均正确展示 `无可配准热力图` 空态提示，未回退至第 1 页错图。
  - 「AI 辅助分析」抽屉可展开并清晰提示 `AI 辅助分析（只读建议，不改裁定）` 与 `未配置大模型（已平滑降级）`。
- **通用归档、台账弹窗与设置面板**：
  - 归档抽屉正确带出 `RZ:111107:瑞众一号版` 与 `产品说明书` 徽标，成功归档为 `VR-20261203-F395AF`（`201 Created`）；验收台账列表与详情弹窗正常展示 10 项核对快照及 14 条差异截图。
  - 系统设置页面正常渲染 `Batch LLM 辅助分析` 分区及各权威参数控件。
- **控制台与已知轻量视觉瑕疵记录**：浏览器控制台零报错；仅观察到紧凑上传栏右侧「更换 / 展开上传区」按钮与归档抽屉下拉框长选项文本存在轻度边框溢出/折行视觉瑕疵，未影响功能链路。

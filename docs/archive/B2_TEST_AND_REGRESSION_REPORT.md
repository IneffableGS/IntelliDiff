# Track B2 Test & Regression Report

**Branch**: `codex/engine-v2.0-b2`  
**Verification Date**: 2026-12-03

## 1. 针对性单元测试 (`test_track_b2_product_manual_and_llm.py`)

执行命令（`D:\Print-Platform-engine-v2-a1\backend`）：
```powershell
D:\Print-Platform\backend\.venv\Scripts\python.exe -m pytest -q -W ignore::DeprecationWarning tests/test_track_b2_product_manual_and_llm.py tests/test_track_b1_policy_layer.py tests/test_track_a3_reliability.py tests/test_batch_verify.py
```
- **结果**：**11 passed, 0 failed** (22.99s)
- 覆盖要点：
  1. `ProductManualPolicy` 自动路由、`RZ:111107` 身份识别、Decision 4 纯示范案例虚构姓名（`华先生` -> `陈先生`）与页码尾注降级为 `low` + `informational=True` + `originalRisk` 留痕；给付金额/比例/性别条件（`男` -> `女`）维持 `high` 且不误降级。
  2. Batch LLM Default-On 默认启用、系统设置开关与单任务 `llmEnabled=false` 开关、未配置/超时/异常平滑降级（`degraded_unconfigured` / `degraded_timeout` / `degraded_error`）。
  3. Batch LLM 护栏验证：严格引用校验（伪造引用被剔除，合法引用保留为 `LLM_SUGGESTION`）、冲突记录 `conflicts` 标注 `deterministic_authoritative`、确定性 `diffs` 与 `verdict` 零篡改。
  4. `ProductManualPolicy` 结构化 10 项核验与 `documentType` / `documentKey` 归档及 HTTP 409 护栏校验。

## 2. 真实产品说明书样本端到端 API 验证

通过正式入口 `POST /api/v1/pdf-compare/tasks` 对用户上传的真实新旧产品说明书（`111107-瑞众传家宝（瑞众一号版）终身寿险.pdf` vs `111107-产品说明书.pdf`）完成全链路验证：

- **耗时**：`1922.0 ms`
- **识别文档类型**：`docType=product_manual`
- **抽取身份标识**：`docKey=RZ:111107:瑞众一号版`
- **最终裁定**：`verdict=存在异常`
- **逻辑表核验**：`tables=verified`（5/5 逻辑表完整核验）
- **差异总数与高风险分层（共 14 条）**：
  - 实质性高风险（`high=4`）：
    - `[2]` `business_content` (`insurer_entity`)：`华夏人寿保险股份有限公司` -> `瑞众人寿保险有限责任公司`
    - `[3]` `business_content` (`insurer_entity`)：`在本产品说明书中…华夏人寿保险股份有限公司。` -> `…瑞众人寿保险有限责任公司。`
    - `[5]` `business_content` (`formal_clause_title`)：`投保产品：《华夏传家宝（瑞众一号版）终身寿险》` -> `《瑞众传家宝…》`
    - `[6]` `business_content` (`formal_clause_title`)：`2.上述利益演示仅供参考，具体的保险责任、责任免除等事项以《华夏传家宝…》` -> `《瑞众传家宝…》`
  - Decision 4 诚实降级与提示项：
    - `[4]` `business_content` `risk=low` (`originalRisk=high`, `category=demo_persona_name`, `informational=True`)：`被保险人：华先生，30 周岁` -> `被保险人：陈先生，30 周岁`
    - `[7]..[10]` `text` `risk=low` (`originalRisk=low`, `category=pagination_footer`, `informational=True`)：`第1..4页,共4页` -> `''`
  - 其余结构与对象差异：`[1], [11], [12], [14]` (`page_structure`, `medium`)，`[13]` (`pdf_object`, `low`)
- **Batch LLM 状态**：`llmAssist.status=degraded_unconfigured`（未配置模型场景下平滑降级，未影响确定性结果）
- **归档与导出**：强制通过返回 HTTP `409`（护栏生效）；归档导出 ZIP 内 `compare_diffs.csv` 保留全部 `14` 条差异及 `documentType` / `documentKey`。

## 3. 全量后端测试套件与历史 Ground Truth (`gt-v1.0.0`) 回归

- **完整后端 `pytest` 套件**（无并发 CPU 抢占环境下独立运行 `pytest -q -W ignore::DeprecationWarning`）：
  - **结果**：**189 passed, 0 failed** in `112.92s`
- **`gt-v1.0.0` `dev + val` (29 组电子保单对) 对照回归**：
  - **`PARITY_MISMATCHES = 0`**（与 `engine-v2.0-a3` 行为完全一致：所有 29 组电子保单均未误路由至 `product_manual`，`tp=41, fn=2, fp=11, dup=24`，`verdict=29/29` 完全匹配）。

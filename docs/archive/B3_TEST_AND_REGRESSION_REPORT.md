# Track B3 Test & Regression Report

**Branch**: `codex/engine-v2.0-b3`  
**Verification Date**: 2026-12-03

## 1. 前端类型检查、单元测试与生产构建 (`npm run check`)

在 `D:\Print-Platform-engine-v2-a1` 执行完整 `npm run check`（`tsc --noEmit && tsx --test "src/**/*.test.ts" && vite build`）：

- **TypeScript 静态检查 (`tsc --noEmit`)**：**0 errors**
- **前端单元测试 (`tsx --test "src/**/*.test.ts"`)**：**36 passed, 0 failed** (638.99 ms)
  - 其中新增 `src/utils/pdfCompareHelpers.test.ts` 5 项测试全部通过：
    - `V-10: resolveHeatmapPair returns null instead of falling back to visualPages[0]`
    - `V-13: shouldIncludeLocalComparisonDiffs is false when authoritative backend succeeded`
    - `pdf_object label, informational pill, coverage & LLM status helpers`
    - `hasReflowOrMultiPageMatches detects reflow windows or non-1:1 matches`
    - `resolveArchiveIdentityPayload supports product manuals without policyNo`
- **Vite 生产构建 (`vite build`)**：**通过** (`1718 modules transformed`, `built in 759ms`)

## 2. 后端全量测试套件与真实产品说明书端到端 API 复核

- **独立后端全量 `pytest`**（`pytest -q -W ignore::DeprecationWarning`，无并发干扰）：
  - **结果**：**189 passed, 0 failed** (`108.18s`)
- **真实产品说明书端到端 API 验证**（`POST /api/v1/pdf-compare/tasks`）：
  - **Task ID**：`PC-C4F2B377` (`elapsed=2094.0ms`)
  - **`docType` / `docKey`**：`product_manual` / `RZ:111107:瑞众一号版`
  - **裁定与表核验**：`verdict=存在异常`，`tables=verified`（5/5 逻辑表）
  - **差异分层**：`diffs=14`，`high=4`（4 处实质性主体与条款名称变更全部保持 `high`；`华先生 -> 陈先生` 与 4 处页码尾注降级为 `low + informational` 且保留 `originalRisk`）
  - **LLM 与归档护栏**：`llm=degraded_unconfigured`，强制通过返回 HTTP `409`，导出 ZIP `compare_diffs.csv` 保留 `14` 行差异

## 3. 工作区与封板资产隔离检查

- 隔离工作区 `main` 分支仍保持在封板提交 `42d5268`。
- `D:\Print-Platform-engine-v2-a1` 下 `backend/tests/gt/` 及 `A1_*` / `A2_*` / `A3_*` / `B1_*` / `B2_*` 报告文件均零修改。
- 原工作区 `D:\Print-Platform` 保持完全未触碰（HEAD `42d5268`，既有 23 项未提交变更保持原状）。

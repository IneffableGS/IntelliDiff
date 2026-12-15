# Track A3 Test and Regression Report (`engine-v2.0-a3`)

## 1. 测试与静态检查总览

| 检查项目 | 执行位置与命令 | 实测结果 | 状态 |
| :--- | :--- | :--- | :--- |
| 前端 TypeScript 类型检查 | `D:\Print-Platform-engine-v2-a1`: `npx tsc --noEmit` | 退出码 `0`，无类型错误 | PASS |
| Track A1–A3 专项测试集 | `pytest -q tests/test_track_a3_reliability.py tests/test_track_a2_reliability.py tests/test_track_a1_reliability.py` | `22 passed`（`18.40s`） | PASS |
| 后端全量自动化测试集 | `pytest -q -W ignore::DeprecationWarning` | **`184 passed, 0 failed`**（`102.56s`） | PASS |
| 真实业务样本正式 API 端到端 | `scratch/run_a3_real_sample.py` (`POST /api/v1/pdf-compare/tasks`) | 任务 `PC-75F1B9AD` 正常完成并校验归档/导出闭环 | PASS |
| `gt-v1.0.0` (`dev + val`) 全量回归 | `scratch/run_a3_gt_eval.py`（无并发独立运行） | `29/29` 裁定完全命中，`0` 关键漏检，`0` Fail-Closed 违规 | PASS |

---

## 2. 真实业务样本正式入口端到端验证（Round 2 → A1 → A2 → A3）

验证样本：旧版《111107-瑞众传家宝（瑞众一号版）终身寿险.pdf》 vs 新版《111107-产品说明书.pdf》（通过 FastAPI `TestClient` 调用正式入口 `POST /api/v1/pdf-compare/tasks`）。

### 2.1 全阶段准确率、误报率与覆盖度演化对照

| 指标 | Round 2 (`42d5268`) | Track A1 | Track A2 | Track A3 (`PC-75F1B9AD`) | 变化摘要 |
| :--- | :---: | :---: | :---: | :---: | :--- |
| 总差异条数 | 119 | 97 | 53 | **14** | 较 R2 下降 **88.2%**，较 A2 下降 **73.6%** |
| 误报数 (FP) / 真阳数 (TP) | FP=107 / TP=12 | FP=83 / TP=14 | FP=39 / TP=14 | **FP=0 / TP=14** | 39 条剩余 A3 根因误报清零 |
| 总体精确率 Precision = `TP/(TP+FP)` | 10.08% | 14.43% | 26.42% | **100.00%** | — |
| 发现误报率 FDP = `FP/(TP+FP)` | 89.92% | 85.57% | 73.58% | **0.00%** | — |
| 高风险差异数 / 高风险误报数 | 50 / 47 | 53 / — | 29 / 24 | **5 / 0** | 100% 为真实实质变更 |
| 高风险 FDP | 94.00% | — | 82.76% | **0.00%** | — |
| 正文实质差异召回率 (`GT-TEXT-1..5`) | 4/5 (80.0%) | 5/5 (100.0%) | 5/5 (100.0%) | **5/5 (100.0%)** | 关键差异漏检率 **0.00%** |
| 逻辑表格有效配对与覆盖状态 | 1/5 (`verified` 虚标) | `partially_verified` (4/11 跳过→后修正为 7/11) | `partially_verified` (7/11 未逐格) | **5/5 逻辑表全匹配 (`score=1.0`, `tables="verified"`)** | 含 `OLD[1,2]->NEW[2]` 续尾及 `OLD[4]->NEW[6,7]` 102 格利益表 |
| 接口耗时 / 进程内存 RSS | — | `2109.0 ms` | `1656.0 ms` (`152.75->181.33 MB`) | **`1969.0 ms` (`153.39->221.38 MB`)** | `< 2s` 完成全链路对比 |
| 归档防绕过 & ZIP 保留 | — | `HTTP 409` / `csv=97` | `HTTP 409` / `csv=53` | **`HTTP 409` / `csv=14`** | 全部闭环留痕无失真 |

### 2.2 Track A3 输出的全部 14 条差异核验明细

1. **5/5 条高风险 `business_content` 实质差异**（`GT-TEXT-1..5` 全召回，`0` 误报）：
   - `P1->P1`: `华夏人寿保险股份有限公司 ` → `瑞众人寿保险有限责任公司 `
   - `P1->P1`: `在本产品说明书中，“您”指投保人，“我们”、“本公司”均指华夏人寿保险股份有限公司。` → `...瑞众人寿保险有限责任公司。`
   - `P4->P6`: `被保险人：华先生，30 周岁 ` → `被保险人：陈先生，30 周岁 `
   - `P4->P6`: `投保产品：《华夏传家宝（瑞众一号版）终身寿险》 ` → `投保产品：《瑞众传家宝（瑞众一号版）终身寿险》 `
   - `P4->P7`: `2.上述利益演示仅供参考，具体的保险责任、责任免除等事项以《华夏传家宝（瑞众一号版）终身寿险条款》及其有效保险合同为准。` → `...《瑞众传家宝...`
2. **4 条低风险页脚缺失差异 (`text`, `low`)**：`第1页,共4页` ~ `第4页,共4页` 在新版 PDF 中真实删除（`P1->P1`, `P2->P3`, `P3->P4`, `P4->P6`）。
3. **3 条分页结构标记 (`page_structure`, `medium`, `split_candidate`)**：`P1->P1` (`[1]->[1,2]`), `P3->P4` (`[3]->[4,5]`), `P4->P6` (`[4]->[6,7]`)。
4. **1 条版式几何差异 (`page_structure`, `medium`, `page_geometry`)**：`P2->P3` `595.32x841.92` → `728.5x515.91`（真实横竖版变更）。
5. **1 条 PDF 元数据差异 (`pdf_object`, `low`, `metadata`)**：`Microsoft® Word 2019` → `Acrobat PDFMaker 19 Word 版`。

### 2.3 A3-1 / A3-2 内部审计指标 (`PC-75F1B9AD`)

- **`summary.logicalTables`**：`logicalMode=True`, `oldLogicalCount=5`, `newLogicalCount=5`, `matchedLogicalCount=5`, `stitchedLogicalCount=2`, `diffCount=0`（全部 5 张逻辑表格相似度均为 `1.0`，含 `102` 个利益表金额格零误报核验）。
- **`summary.globalReflow`**：`windowCount=1` (`oldPages=[1,2,3,4]`, `newPages=[1,2,3,4,5,6,7]`), `oldBodyUnits=70`, `newBodyUnits=70`, `matchedBodyUnits=65`, `diffCount=9`（5 条正文修改 + 4 条页脚删减）。
- **PUA 归一化证据**：`puaNormalizations.totalCount = 5`。
- **Coverage 诚实性**：`tables="verified"`, `text="partially_verified"`, `vectors="partially_verified"`, `qr="partially_verified"`, `objects="partially_verified"`, `visual="skipped_by_mode"`, `uninspectedRegions=25`（非 1:1 拆合页未配对图像/矢量/对象核验诚实标示，无虚报）。

---

## 3. `gt-v1.0.0` (`dev + val`) 隔离基线回归对照

> 本次回归严格在无并发环境下执行，未修改 `gt-v1.0.0`、`manifest.json` 及历史基线资产，完整输出见 `scratch/a3_gt_regression_results.json`。

### 3.1 `dev + val` (29 对文档) 汇总对照

| 指标口径 | Track A1 (`dev+val`) | Track A2 (`dev+val`) | Track A3 (`dev+val`) | 回归状态 |
| :--- | :---: | :---: | :---: | :--- |
| 页面配对总体准确率 (`overall_accuracy`) | 0.958 | **1.000** | **1.000** | 无退化（`dev=1.0`, `val=1.0`） |
| 差异检出 TP / FN / FP / Dup | 39 / 4 / 11 / 14 | 41 / 2 / 11 / 24 | **41 / 2 / 11 / 24** | 与 A2 完全持平 |
| `precision_strict` / `precision_dedup_compat` | 0.6094 / 0.7800 | 0.5395 / 0.7885 | **0.5395 / 0.7885** | 无退化 |
| `recall` | 0.9070 | 0.9535 | **0.9535** | 无退化 |
| 关键差异漏检率 (`critical_missed / total`) | 0/24 (0.0%) | 0/24 (0.0%) | **0/24 (0.0%)** | 0 关键漏检 |
| 负向对照组零误报 (`zero_fp / total`) | 6/6 (100%) | 6/6 (100%) | **6/6 (100%)** | 零误报保持 |
| 裁定精确命中 (`exact_match / graded`) | 28/29 (96.6%) | 29/29 (100%) | **29/29 (100%)** | 全命中 (`dev=16/16`, `val=13/13`) |
| Fail-Closed 违规 (`fail_closed_violations`) | 0 | 0 | **0** | 零违规 |
| 29 对总耗时 / `REAL-VAL-PAIR` 单对耗时 | 574.55s / 494.40s | 276.48s / 224.22s | **269.89s / 218.45s** | `0` 超时 / `>300s` |

### 3.2 `REAL-VAL-PAIR-2026509234238988` 说明

- `REAL-VAL-PAIR-2026509234238988`（54p vs 56p 纯扫描/OCR 真实合同对）耗时 `218.45s`，峰值 RSS `2413.36 MB`，`gt=HAS_DIFFERENCES`, `pred=HAS_DIFFERENCES`, `tp=2, fn=2, fp=0`（与 Track A2 表现完全一致；A3 未改变扫描 OCR 文本识别上限）。

---

## 4. 不可变资产与工作区卫生核验

1. **主工作区**：`D:\Print-Platform` `git status --short` 为原状 23 项（含 `.claude/`），本次任务未作任何读取/写入改动。
2. **封板资产完整性**：`gt-v1.0.0`、Round 1/2 历史资产、`manifest.json`、`A1_*.md`、`A2_*.md`、`A2_READONLY_AUDIT_REPORT.md` 与 `codex/engine-v2.0-a2` 完全一致，未发生任何修改。
3. **最终验收状态**：**`PASS`**（所有既定 A3-1 / A3-2 目标、184 项后端单测、前端类型检查、真实样本端到端核验及 `gt-v1.0.0` 回归门槛全部通过）。

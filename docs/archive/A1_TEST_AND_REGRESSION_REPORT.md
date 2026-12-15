# Track A1 测试与回归验收报告（`A1_TEST_AND_REGRESSION_REPORT.md`）

- **引擎版本**：`engine-v2.0-a1`
- **工作分支 / 工作区**：`codex/engine-v2.0-a1` @ `D:\Print-Platform-engine-v2-a1`
- **正式验收结论**：**`PASS WITH KNOWN LIMITATIONS`**
  > **核心定性**：Track A1 已达成全部 12 项安全性止血、覆盖度诚实化与下游裁定护栏验收门禁（0 Fail-Closed 违规、真实样本 `GT-TEXT-5` 关键漏检率 `20%→0%`、`gt-v1.0.0` `dev/val` 零回归且 `ADV-VAL-002` 误报 `13→5`）。同时，**系统当前尚未达到生产级通用 PDF 比对认证标准**：跨版面流式重排、双倍行距跨 block 段落、跨页逻辑表缝合、PUA 字体与零相似强制替换去噪均按授权边界留待 **Track A2 / A3** 实施。

---

## 一、自动化测试与类型检查结果

| 测试范围 | 执行环境与工作区 | 通过 / 失败 | 说明 |
| :--- | :--- | :---: | :--- |
| 新增 Track A1 专项套件 `tests/test_track_a1_reliability.py` | `D:\Print-Platform-engine-v2-a1\backend` (`.venv` Python 3.11.9, pytest 9.2.0) | **10 passed, 0 failed** | 完整覆盖第 1~12 项强制验收场景 |
| 全量后端单元测试与集成测试 `pytest -q` | `D:\Print-Platform-engine-v2-a1\backend` | **171 passed, 1 failed** *(见右)* | 唯一失败为既有的 `test_process_pool_executor_runs_contracts_in_isolated_subprocesses_and_hard_kills_timeout` |
| 进程池超时专项复测 `-k test_process_pool_executor -v` | `D:\Print-Platform-engine-v2-a1\backend` 单独运行 | **1 passed, 0 failed (5.63s)** | 全量并发跑测时，Windows `spawn` 模式下冷启两份子进程加载依赖略超该测试紧配置的 `batch_item_timeout_seconds=2`；独立运行稳定通过 |
| 前端 TypeScript 类型检查 `tsc --noEmit` | `D:\Print-Platform-engine-v2-a1` | **0 errors** | 验证 `src/App.tsx` 的 A1-6 最小护栏改动无类型或编译错误 |

> 注：工作区通过 NTFS 目录联接（`mklink /J`，均位于 `.gitignore` 忽略目录内）只读复用原工作区二进制模型与样本目录（`backend/vendor`、`oldContracts`、`newContracts`、`node_modules`），未触碰 `D:\Print-Platform` 任何文件。

### 1.1 `tests/test_track_a1_reliability.py` 12 项验收场景对照

| 验收编号 | 测试用例名 | 验证结论 |
| :---: | :--- | :---: |
| 1 | `test_a1_1_non_one_to_one_table_never_reports_verified_and_blocks_pass` | **PASSED**：`split_candidate` 表格返回 `skipped_by_mode`，显式写入 `uninspectedRegions`（含页码/模块/原因） |
| 2 | `test_a1_1_trailing_footnote_stripped_from_table_and_detected_on_split_and_1to1` | **PASSED**：表尾 `注：2.` 附注从 `table.bbox` 剥离，且 `split_candidate` 不再扣减表内文本，附注改名成功检出 |
| 3 | `test_a1_2_cross_orientation_pages_blocked_by_geometry_gate` | **PASSED**：A4 竖版 vs B5 横版被几何门控拦截，`visualStatus="skipped_by_mode"`，零虚假拉伸像素差 |
| 4 & 5 | `test_a1_2_ecc_zero_inliers_rejected_and_registration_failure_marks_degraded` | **PASSED**：`inlierRatio == 0.0` 时 `accepted=False` 且保留 `fallbackReason`，配准失败页面诚实标注 `degraded` |
| 6 & 7 | `test_a1_4_split_pages_honest_coverage_and_confidence_alignment_indexing` | **PASSED**：拆分页 `visual`/`objects`/`qr` 不报 `verified`；拆分页第 2 页 `1→2` `pageConfident=False`、`pageMatchScore <= 0.55`、`alignmentConfidence.score <= 0.55` |
| 8 | `test_a1_5_pdf_object_and_graphic_high_risk_trigger_batch_fail_and_blocker` | **PASSED**：高风险 `pdf_object` / `graphic` 在 `batch_verify` 判定 `FAIL`，在 `batch_audit` 映射为 `blocker` 与 `isRuleException=True` |
| 9 | `test_a1_5_document_level_diffs_preserved_in_html_markdown_and_zip_exports` | **PASSED**：无截图的 `digital_signature`、`attachment`、`missing` 页、`page_geometry` 100% 保留于 HTML、MD 与 ZIP（含 `compare_diffs.csv`） |
| 10 | `test_a1_6_client_cannot_bypass_backend_verdict_floor_or_forge_exemptions` | **PASSED**：客户端伪造 `exempted=True` 并提交 `PASS`（`POST`/`PATCH`）被 `409 verdict_guardrail_violation` 拦截并落盘 `VERDICT_GUARDRAIL_BLOCKED` 审计；经服务端审计白名单豁免后方可转 `PASS` |
| 11 | `test_a1_3_word_filled_table_borders_filtered_while_real_filled_graphics_detected` | **PASSED**：Word 0.48pt 填充表框与描边表框对照零误报；真实红色填充圆章及彩色警示矩形 100% 检出 |
| 12 | `test_a1_unified_four_state_verdict_precedence_and_combinations` | **PASSED**：严格验证 `FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS` 组合与优先级 |

---

## 二、`gt-v1.0.0` 只读回归评测（对比 Round 2 封板基线）

> **基线保护**：全程未修改 `gt-v1.0.0`、`manifest.json`、Round 1/2 封板报告或 `baseline/` 目录内任何历史文件；评测输出全部写入会话临时目录（`scratch/a1_gt_regression_results.json`、`scratch/a1_real_val_pair.json`）；严格遵守盲测防泄漏原则，未在开发中查看或调优 `blind_test` 逐样本明细。

### 2.1 `dev`（n=16）与 `val`（n=13）指标对比

| 评测集 | 核心指标 | Round 2 封板 (`42d5268`) | Track A1 (`engine-v2.0-a1`) | 变化与归因说明 |
| :--- | :--- | :--- | :--- | :--- |
| **`dev` (n=16)** | 页面匹配准确率 | `1.0000 (188/188)` | **`1.0000 (188/188)`** | 零退化 |
| | 四态裁定精确匹配率 | `1.0000 (16/16)` | **`1.0000 (16/16)`** | 零退化 |
| | 差异召回率 / 高危漏检率 | `1.0000` / `0.0% (0/13)` | **`1.0000` / `0.0% (0/13)`** | 零退化 |
| | `precision_strict` / `precision_dedup_compat` | `0.6667` / `0.9091` | **`0.6667` / `0.9091`** | 零退化 |
| | Fail-Closed 违规数 | `0` | **`0`** | 零违规 |
| **`val` (n=13)** | 页面匹配准确率 | `1.0000 (98/98)` | **`1.0000 (98/98)`** | 零退化 |
| | 四态裁定精确匹配率 | `1.0000 (13/13)` | **`1.0000 (13/13)`** | 零退化 |
| | 差异召回率 / 高危漏检率 | `0.9130 (21/23)` / `0.0% (0/11)` | **`0.9130 (21/23)` / `0.0% (0/11)`** | 零退化 |
| | 误报数 (`fp`) | `17` | **`9` (`-8`, `-47.1%`)** | **`ADV-VAL-002` 误报由 `13` 降至 `5`（`tp` 保持 `3/3`）** |
| | `precision_strict` / `precision_dedup_compat` | `0.3818` / `0.5526` | **`0.4565` / `0.7000`** | **`+7.47 pp` / `+14.74 pp`（正向净提升）** |
| | Fail-Closed 违规数 | `0` | **`0`** | 零违规 |

### 2.2 真实跨版本扫描样本 `REAL-VAL-PAIR-2026509234238988`（54p vs 56p）说明

1. **运行环境注记**：在全量 29 对联合串行执行脚本中，`REAL-VAL-PAIR` 子进程曾遇宿主机长时间挂起/节流导致触发 `420s` 超时保护（`494.4s`）；随后在无额外后台并发下以独立子进程（`task-547`）完整复测验证，实际在 **`234.10s`**（`<300s` 预算）与 **`2324.93 MB`**（低于 Round 2 的 `2412.45 MB`）内正常完成。
2. **行为变化（符合 A1 预期且完全可解释）**：
   - `pred_verdict` 保持 **`HAS_DIFFERENCES`**，`tp=2, fn=2, fp=0` 与 Round 2 完全一致；
   - `ungraded_real_world_preds` 由 `1495` 增至 `1805`（`+310`）：原因为 A1-1 在 `split_candidate`/`merge_candidate` 页面解除盲扣表区正文文本，把原本被静默吞没的跨页表文本变化暴露出来（将在 A3 跨页逻辑表缝合阶段彻底对齐）；
   - `engine_coverage` 从 Round 2 虚假 `"verified"` 诚实纠正为：`visual: "degraded"`、`tables: "partially_verified"`（明确记录 `3/27` 张表格在非 1:1 页未核验）、`objects: "partially_verified"`、`qr: "partially_verified"`、`integrity: "partial_gm"`。

---

## 三、真实业务样本 `PC-814F1B5D` 正式接口独立复测结果

使用系统正式 API 入口 `POST /api/v1/pdf-compare/tasks`（隔离 SQLite 与临时存储，只读读取原始上传的两份 PDF：`111107-瑞众传家宝（瑞众一号版）终身寿险.pdf` vs `111107-产品说明书.pdf`，原库与历史任务 `PC-814F1B5D` 零改动），产生新任务 **`PC-6EC6E638`**（端到端耗时 **`2109.0 ms`**，较 `PC-814F1B5D` 的 `7480 ms` 提速 **3.55x**）。

### 3.1 统计口径声明
严格按工程规范区分如下指标，**绝不在缺乏可靠真阴性（TN）总体定义时将误报发现占比称为 FPR**：
- `Recall = TP / (TP + FN)`
- `Precision = TP / (TP + FP)`
- `False Discovery Proportion (FDP) = FP / (TP + FP)`

### 3.2 前后对比九维量化指标（`PC-814F1B5D` vs `PC-6EC6E638`）

| 序号 | 评估指标 | Round 2 基准 (`PC-814F1B5D`) | Track A1 实测 (`PC-6EC6E638`) | 变化与结论 |
| :---: | :--- | :--- | :--- | :--- |
| 1 | **关键实质差异漏检率** *(GT-TEXT-1..5)* | `20.0% (1/5)` *(漏 `GT-TEXT-5`)* | **`0.0% (0/5)`** *(`DIFF-0085` 完整检出)* | **清零（-20.0 pp）** |
| 2 | **实质差异召回率 (`Recall`)** | `80.0% (4/5)` | **`100.0% (5/5)`** | **+20.0 pp（全召回）** |
| 3 | **总体误报发现占比 (`FDP`)** | `89.92% (107/119)` | **`86.60% (84/97)`** *(Precision `10.08%→13.40%`)* | **误报数 `107→84`；视觉与表框去噪显著，但重排断行/幽灵文本属 A2/A3 范围** |
| 4 | **高风险误报发现占比 (`High-Risk FDP`)** | `94.00% (47/50)` | **`92.45% (49/53)`** | 8 条拉伸视觉高危误报已清零；新增 3 条系解除拆分页表区盲扣后暴露的跨页表/断行片段（属 A2/A3 治理对象） |
| 5 | **页面与视觉对齐诚实覆盖** | `visual="verified"` *(实跳 3/4 旧页)*，`alignmentConfidence=0.9073` | **`visual="skipped_by_mode"`** *(`orientation_mismatch`)*，**`alignmentConfidence=0.5890`** *(`confidentPageRatio=0.1818`)* | **虚假视觉 diffs `9→0`；对齐分诚实降级** |
| 6 | **表格单元格覆盖状态** | `tables="partial"`，未检表未入 `uninspectedRegions` | **`tables="partially_verified"`** *(`7/11` 页表未核验全部入账)* | **覆盖诚实化达成** |
| 7 | **PDF 对象与二维码覆盖状态** | `objects="verified"`、`qr="verified"` *(实跳 9 页)* | **`objects="partially_verified"`**、**`qr="partially_verified"`** *(9 个拆分页全入 `uninspectedRegions`)* | **彻底消除虚假 `verified`** |
| 8 | **Fail-Closed 违规数** | `3` 类模块谎报 `verified`、`uninspectedRegions=[]`、可客户端绕过 | **`0`** *(`uninspectedRegions=32` 完整上账；客户端 POST `PASS` 被 `409` 实时拦截)* | **清零** |
| 9 | **文档级证据离线导出保留率** | `metadata`、`page_geometry` 等无图项被导出过滤丢弃 | **`100.0% (97/97)`** *(HTML/MD/ZIP `compare_diffs.csv` 全量保留)* | **全量保真** |

### 3.3 `PC-6EC6E638` 全部 97 条差异主次根因归属（不重复叠加计数）

| 分类 | 数量（高风险数） | 主因归属（Stage Scope） | 说明 |
| :--- | :---: | :--- | :--- |
| 实质正文修改 (`TP_substantive_text`) | **5 (4 高 / 1 中)** | 正确检出（A1 修复 `GT-TEXT-5`） | `DIFF-0002`（中风险待 A2 改变更子串提级）, `0003`, `0081`, `0082`, **`0085`** |
| 页脚删除 (`TP_footer_delete`) | **3 (0 高)** | 正确检出 | `DIFF-0049/0079/0086`（P2/P3/P4 页脚；P1 页脚被 `DIFF-0023` 强替吞没，属 A2） |
| 拆分页结构候选 (`Valid_split_candidate`) | **3 (0 高)** | 正确结构标记 | `DIFF-0001/0050/0080` |
| 元数据 & 页面几何 (`Valid_metadata/geometry`) | **2 (0 高)** | 正确对象检出 | `DIFF-0096` (`metadata`), `DIFF-0097` (`page_geometry`) |
| 软换行断行撕裂 (`FP_soft_wrap_reflow_tear`) | **36 (29 高)** | **主因：A2** (`extract.py` 0.6x 固定行距阈值)；**次因：A3** | 因 A1-1 解除旧 P4 盲扣，多暴露出 2 条表尾周边换行片段 |
| 跨页幽灵增删 (`FP_cross_page_ghost_text`) | **27 (16 高)** | **主因：A3** (`match.py` 误锁 `Old P2→New P3` + 流式对齐)；**次因：A1-1** | 解锁表区文本后包含表 2 跨页单元格文本，属 A3 全局流式重排与跨页表缝合范围 |
| 重排绝对位移 (`FP_reflow_position_shift`) | **6 (0 高)** | **主因：A3**（`text_diff` 绝对坐标差） | — |
| Word 未成表尾边框 (`FP_word_border_unrecognized_1row_table`) | **7 (0 高)** | **主因：A3**（`tables.py:129` 丢弃单行续表导致无表 bbox） | A1 已将表内 Word 填充边框从 **41 条压减至 7 条（-82.9%）** |
| Wingdings PUA 编码差 (`FP_wingdings_pua_bullet`) | **5 (2 高)** | **主因：A2**（`normalize.py` `\uf0d8` PUA 映射） | — |
| 跨页幽灵缺表 (`FP_ghost_missing_table_split_reflow`) | **2 (2 高)** | **主因：A3**（跨页逻辑表缝合） | — |
| 零相似强行替换 (`FP_zero_sim_forced_replace`) | **1 (0 高)** | **主因：A2**（`text_diff._align` 无相似度下限） | `DIFF-0023` (`第1页,共4页` → `100%`) |

---

## 四、已知残余限制与后续阶段依赖

1. **高误报率仍未清除（A2/A3 职责）**：在跨尺寸横竖版重排说明书上，总体 `FDP` 仍达 `86.60%`（主要来自 36 条软换行断行、27 条跨页幽灵文本、5 条 Wingdings PUA 符号、7 条单行续表边框），因此 **当前绝对不可直接放行此类跨版面文档用于无人值守自动批过**。
2. **拆分页内部逻辑表与页级对象仍属盲区（诚实降级）**：如 `PC-6EC6E638` 所示，引擎现已如实将 `7/11` 逻辑表、9 个拆分页的 `objects`/`qr` 与 `visual` 列入 `uninspectedRegions` 并拒绝 `PASS`，但逐格数值自动核对与全页对象集合比对需在 **A3** 实现。
3. **122 页重型全扫描性能债**：百页全扫描单进程 CPU OCR 超 `420s` 属于既定算力优化项（`REM-02`），不在 A1 修复范围。
4. **多文档策略隔离与归档主键**：产品说明书无 `policyNo` 的归档兼容、15 要素正则替换、以及护栏式 Batch LLM 接入严格按授权保留至 **Track B1/B2/B3**。

---

## 五、最终工作区与 Git 状态检查

- **`D:\Print-Platform`（原工作区）**：`git status --porcelain=v1 -uall` 与改造前 **100% 逐行一致**，22 个 WIP 文件与 `.claude/launch.json` 零改动、零清理、零合并。
- **`D:\Print-Platform-engine-v2-a1`（分支 `codex/engine-v2.0-a1`）**：
  - `git diff -- backend/tests/ground_truth/` **为空**（`gt-v1.0.0` 及 Round 1/2 封板报告完全未修改）。
  - 变更总计：`14 modified + 5 untracked`（含 `verdict_contract.py`、`test_track_a1_reliability.py` 及三份 A1 报告 `A1_WIP_INVENTORY.md`、`A1_IMPLEMENTATION_REPORT.md`、`A1_TEST_AND_REGRESSION_REPORT.md`），无敏感信息、无调试遗留代码。

---

## 六、下一阶段建议（需人工审批进入 A2）

建议 **批准关闭 Track A1 并启动 Track A2（段落重建、表格边界精度、序列对齐下限与变更子串风险分级）**：
1. **`extract.py` 自适应段落重组**：基于页内正文行距中位数动态合并跨 `block` 软换行，直接消除当前 36 条断行误报。
2. **`tables.py` 表格提取精细化**：巩固复杂附注/表底灰底识别与单行续表候选保留（配合 A3 缝合），压降 `7` 条残余表框误报。
3. **`text_diff.py` & `normalize.py` 精度重构**：增加 `_align` 最小相似度门控（消除零相似强替）、引入 Wingdings/Symbol PUA 字符映射（消除 5 条项目符号误报）、改为仅对实际变更子串执行关键词与实体风险定级（恢复公司更名 `DIFF-0002` 为 `high` 风险并压低整句误判）。
4. **`objects.py` & `fusion.py`**：将 `page_geometry` 升格为文档级连续几何比较，并将坐标聚类改为页面归一化尺度聚类。

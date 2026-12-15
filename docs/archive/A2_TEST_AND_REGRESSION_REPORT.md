# Track A2 测试与回归验收报告（`A2_TEST_AND_REGRESSION_REPORT.md`）

- **引擎版本**：`engine-v2.0-a2`
- **工作分支 / 工作区**：`codex/engine-v2.0-a2`（派生自 `codex/engine-v2.0-a1` `f867e04`）@ `D:\Print-Platform-engine-v2-a1`
- **正式验收结论**：**`PASS WITH KNOWN LIMITATIONS`**
  > **核心定性**：Track A2 五项授权改造（自适应段落重组、文本对齐门控、PUA 字体归一化与证据保留、单行续表与表尾注记边界、变更子串风险重分级）全部达成验收要求，经最后一次代码修改后重跑：新增 A2 专项测试 `7/7` 通过、全量后端测试 `179 passed, 0 failed`（`98.54s`）、前端 `npx tsc --noEmit` `0 errors`；`gt-v1.0.0` `dev(n=16)+val(n=13)` 页面匹配 `100%`、四态裁定 `100% (29/29)`、关键高危漏检率 `0.0% (0/24)`、`Fail-Closed` 违规 `0`，真实 54p vs 56p 跨版本长样本未标注杂散预测降低 `15.6%`（`1805 → 1524`）；真实保险产品说明书正式 API 复测（`PC-129A9972`）在保持 **5/5 实质正文差异 100% 召回**（含 `GT-TEXT-1` 公司更名准确提级为 `business_content/high`）与全部 A1 护栏完整生效的前提下，总差异数由 Round 2 `119` / A1 `97` 大幅压降至 **`53`** 条，**Precision 由 `10.08%` / `13.40%` 提升至 `26.42%`，整体 FDP 由 `89.92%` / `86.60%` 降至 `73.58%`（`-13.02 pp` vs A1），高风险 FDP 由 `94.00%` / `92.45%` 降至 `82.76%`（高危误报 `49 → 24`，`-51.0%`）**。全部 **39 条残余误报均严格归属于 Track A3（Global Reflow 与跨页逻辑表缝合）**，引擎在 A3 完工前仍不适用于跨版面产品说明书的全自动无人工复核放行。

---

## 一、自动化测试与类型检查结果（最终代码版本全量实测）

| 测试范围 | 执行目录与环境 | 结果 | 说明 |
| :--- | :--- | :---: | :--- |
| 新增 Track A2 专项测试 `tests/test_track_a2_reliability.py` | `D:\Print-Platform-engine-v2-a1\backend` (`.venv` Python 3.11.9, pytest 9.2.0) | **7 passed, 0 failed** | 覆盖 A2-1 ~ A2-5 全场景及 `KV` 防粘连、损坏 CMap 保护等负向用例 |
| 全量后端单元测试与集成测试 `pytest -q` *(最终编辑后重跑)* | `D:\Print-Platform-engine-v2-a1\backend` | **179 passed, 0 failed (98.54s)** | 含 `test_pdf_compare.py`、`test_pdf_compare_metrics.py`、`test_track_a1_reliability.py`（10 项全过）、`test_process_pool_executor` 一次全部通过 |
| 前端 TypeScript 类型检查 `npx tsc --noEmit` | `D:\Print-Platform-engine-v2-a1` | **0 errors** | 确认未破坏前后端数据结构契约 |

### 1.1 `tests/test_track_a2_reliability.py` 专项用例明细

1. `test_a2_1_double_spaced_cross_block_wrap_produces_zero_false_positives_and_catches_real_edit`：双倍行距（`dy=24pt`）跨 `block` 跨纸宽重排达成 **0 误报**，且同段内部实改（`较大者 → 较小者`）**0 漏检**。
2. `test_a2_1_guard_does_not_merge_numbered_clauses_kv_fields_or_footers`：验证 `保单合同号：...`、`年领年金标准：18,000.00元`、条款序号 `1./2.` 及页脚绝不误合并（含 `CTL-VAL-001` 回归守卫）。
3. `test_a2_2_align_blocks_footer_to_value_forced_replace_and_keeps_colocated_short_edit`：验证页脚 `'第1页,共4页 '` 与 `'100% '` 拆分为独立 `delete` + `insert`；跨页不相关句不强制配对且不丢失内容；1:1 同位短字段 `张三 → 李四` 仍正常合并为 `replace`。
4. `test_a2_3_pua_bullet_normalization_preserves_raw_text_and_audit_trail_and_guards_garbled_cmap`：构造真实 `/Wingdings-Regular` + `<F0D8>` PDF，验证等价项目符号 `➢` 与 `\uf0d8` 零内容误报、同句内容实改保留 raw `\uf0d8` 与 `evidence.puaNormalizations`、摘要记录 `summary.puaNormalizations`；无符号字体多字符 PUA 乱码流原样返回不被错误清洗。
5. `test_a2_4_single_row_continuation_filters_word_borders_only_and_detects_cell_edit`：构造 1 行 2 列 Word 填充框续表（`61 周岁及以上 | 120%`）+ 独立红色图形章，验证中性表框零误报、红章 100% 检出，且续表内数值变更（`120% → 130%`）100% 检出。
6. `test_a2_4_trailing_multi_row_and_ghost_duplicate_footnote_trimmed_cleanly`：验证含幽灵跨列子串及断尾注记的多行表尾完整从 `table.bbox` 剥离且 `boundaryUncertain=False`。
7. `test_a2_5_changed_substring_risk_reclassification`：验证公司更名（`insurer_entity_change`）与 `《...》` 标题变更（`quoted_title_change`）均准确判定 `business_content / high`；40 字业务长句中 1 字非实质修饰（`按照 → 按`）准确降为 `text / low`；同句极性词变更（`承担 → 不承担`）仍判 `business_content / high`；纯页码页脚判 `text / low`。

---

## 二、`gt-v1.0.0` 只读回归评测（Round 2 vs Track A1 vs Track A2）

> **基线隔离确认**：未改动 `backend/tests/ground_truth/`、`manifest.json`、`baseline/` 或任何 `A1_*.md` 报告；评测仅输出至会话 `scratch/a2_gt_regression_results.json`；严格遵守 `blind_test` 盲测隔离原则，未对 `blind_test` 调优。

### 2.1 `dev`（n=16）与 `val`（n=13）汇总对比

| 评测集 | 核心指标 | Round 2 (`42d5268`) | Track A1 (`engine-v2.0-a1`) | Track A2 (`engine-v2.0-a2`) | 变化说明 |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **`dev` (n=16)** | 页面匹配准确率 | `1.0000 (188/188)` | `1.0000 (188/188)` | **`1.0000 (188/188)`** | 零退化 |
| | 四态裁定精确匹配 | `1.0000 (16/16)` | `1.0000 (16/16)` | **`1.0000 (16/16)`** | 零退化 |
| | 召回率 / 高危漏检率 | `1.0000` / `0.0% (0/13)` | `1.0000` / `0.0% (0/13)` | **`1.0000` / `0.0% (0/13)`** | 零退化 |
| | `fp` / `precision_dedup_compat` | `2` / `0.9091` | `2` / `0.9091` | **`2` / `0.9091`** | 零退化 |
| | Fail-Closed 违规 | `0` | `0` | **`0`** | 零违规 |
| **`val` (n=13)** | 页面匹配准确率 | `1.0000 (98/98)` | `1.0000 (98/98)` | **`1.0000 (98/98)`** | 零退化 |
| | 四态裁定精确匹配 | `1.0000 (13/13)` | `1.0000 (13/13)` | **`1.0000 (13/13)`** | 零退化 |
| | 召回率 / 高危漏检率 | `0.9130 (21/23)` / `0.0% (0/11)` | `0.9130 (21/23)` / `0.0% (0/11)` | **`0.9130 (21/23)` / `0.0% (0/11)`** | 零退化 *(中间发现 `CTL-VAL-001` 粘连并即时修复至 `3/3`)* |
| | 误报数 (`fp`) | `17` | `9` (`ADV-VAL-002` `13→5`) | **`9`** (`ADV-VAL-002=5`, `ADV-VAL-003=4`) | 稳态保持 |
| | `precision_strict` / `precision_dedup_compat` | `0.3818` / `0.5526` | `0.4565` / `0.7000` | **`0.4565` / `0.7000`** | 稳态保持 |
| | Fail-Closed 违规 | `0` | `0` | **`0`** | 零违规 |

> **过程中发现与修复记录**：初次运行 `gt-v1.0.0 val` 捕获 `CTL-VAL-001` 第 1 页出现 `fn=1`（`年领年金标准：18,000.00元` 因窄正则 `BUSINESS_KV_LABEL_RE` 未收录通用中文标签而与前一行 `保单合同号：...` 合并）。在 `extract.py` 增加通用 `_KV_FIELD_LINE_RE` 守卫后，最终完整重跑（`task-785`）`CTL-VAL-001` 恢复 `tp=3, fn=0, fp=0, critical_missed=0`。

### 2.2 `REAL-VAL-PAIR-2026509234238988`（54p vs 56p 真实跨版本件）表现对照

| 指标 | Round 2 | Track A1（独立子进程 `task-547`） | Track A2（完整重跑 `task-785`） | 变化说明 |
| :--- | :---: | :---: | :---: | :--- |
| `pred_verdict` / `tp` / `fn` / `fp` | `HAS_DIFFERENCES` / `2` / `2` / `0` | `HAS_DIFFERENCES` / `2` / `2` / `0` | **`HAS_DIFFERENCES` / `2` / `2` / `0`** | 零退化（其余 2 项为扫描件 OCR 坏字与底层 CMap `U+FFFF`，按既定设计由非 1:1 诚实覆盖说明） |
| `ungraded_real_world_preds` | `1495` | `1805` | **`1524` (`-281`, `-15.6%` vs A1)** | A2-1 段落重组 + A2-2 对齐门控对真实 54p/56p 合同同样消除 281 条断行与错配噪声 |
| 耗时 (`compare_elapsed_sec`) | `~230s` 级 | `234.10s` | **`224.22s` (`-9.88s`)** | 远低于 `300s` 预算，无超时 |
| 峰值内存 (`peak_rss_mb`) | `2412.45 MB` | `2324.93 MB` | **`2413.75 MB`** | 与基线基本持平（+0.05% vs Round 2） |
| 覆盖度诚实度 (`engine_coverage`) | 多项虚报 | `visual=degraded`, `tables/objects/qr=partially_verified`, `integrity=partial_gm` | **完全继承 A1 诚实覆盖度** | `3/24` 张非 1:1 表如实入账 |

---

## 三、真实业务样本 `PC-814F1B5D` 正式接口复测（Round 2 vs Track A1 vs Track A2）

通过正式 FastAPI 入口 `POST /api/v1/pdf-compare/tasks` 对原始上传样本 `111107-瑞众传家宝（瑞众一号版）终身寿险.pdf` vs `111107-产品说明书.pdf` 进行最终验证，生成任务 **`PC-129A9972`**。

> **指标口径**：严格区分 `Recall = TP / (TP + FN)`、`Precision = TP / (TP + FP)` 与 `False Discovery Proportion (FDP) = FP / (TP + FP)`；不在缺乏真阴性总体定义时将 FDP 称为 FPR。

### 3.1 核心量化对照表

| 评估指标 | Round 2 (`PC-814F1B5D`) | Track A1 (`PC-6EC6E638`) | Track A2 (`PC-129A9972`) | A1 → A2 改进幅度 |
| :--- | :---: | :---: | :---: | :--- |
| **总差异输出数** | `119` | `97` | **`53`** | **`-44` 条 (`-45.4%`)** *(较 Round 2 `-55.5%`)* |
| **有效/真阳差异数 (`TP`)** | `12` | `13` | **`14`** | **+1 条**（收回被 `DIFF-0023` 吞没的 `第1页,共4页` 页脚） |
| **误报总数 (`FP`)** | `107` | `84` | **`39`** | **`-45` 条 (`-53.6%`)** *(较 Round 2 `-63.6%`)* |
| **实质正文召回率 (`Recall`)** | `80.0% (4/5)` *(漏 `GT-TEXT-5`)* | `100.0% (5/5)` | **`100.0% (5/5)`** | 维持 **0% 关键漏检率**；`GT-TEXT-1` 由 `medium` 精准提级为 `business_content / high` |
| **精确率 (`Precision`)** | `10.08% (12/119)` | `13.40% (13/97)` | **`26.42% (14/53)`** | **`+13.02 pp`** *(较 Round 2 提升 `2.62x`)* |
| **总体误报发现占比 (`FDP`)** | `89.92% (107/119)` | `86.60% (84/97)` | **`73.58% (39/53)`** | **`-13.02 pp`** *(较 Round 2 `-16.34 pp`)* |
| **高风险差异总数 (`high`)** | `50` | `53` | **`29`** | **`-24` 条 (`-45.3%`)** |
| **高风险误报数 (`High-Risk FP`)** | `47` | `49` | **`24`** | **`-25` 条 (`-51.0%`)**，且 **5/5 GT 实质差异全部正确判 `high`** |
| **高风险误报发现占比 (`High-Risk FDP`)** | `94.00% (47/50)` | `92.45% (49/53)` | **`82.76% (24/29)`** | **`-9.69 pp`** *(较 Round 2 `-11.24 pp`)* |
| **PUA 归一化证据记录数** | `0`（无记录） | `0`（无记录） | **`5`** *(新 P1 4 次 + 新 P4 1 次)* | `\uf0d8 → ➢` 完整入账审计，raw 字符原样保留 |
| **覆盖度诚实度 (`uninspectedRegions`)** | 虚报（`0` 条记录） | `32` 条诚实入账 | **`32` 条诚实入账** | `text/tables/vectors/objects/qr=partially_verified`, `visual=skipped_by_mode` |
| **客户端绕过拦截 & ZIP 导出保真** | 可绕过 / 丢文档级差异 | `409` 拦截 / `97/97` 保留 | **`409` 拦截 / `53/53 (100%)` 保留** | 完整继承 A1 护栏 |
| **端到端 API 耗时 / 进程 RSS** | `7480 ms` / — | `2109.0 ms` / — | **`1656.0 ms`** / `152.75 → 181.33 MB` | 较 A1 快 **`-21.5%`**（较 Round 2 快 `4.52x`），内存增量仅 `+28.58 MB` |

### 3.2 `PC-129A9972` 全量 53 条差异逐项归因清单（无重复计数）

| 类别 | A1 数量 (高危) | A2 数量 (高危) | 差异 ID 与归属明细 | 阶段责任归属 |
| :--- | :---: | :---: | :--- | :--- |
| 实质正文改写 (`TP_substantive_text`) | 5 (4 高 / 1 中) | **5 (5 高 / 0 中)** | `DIFF-0002`（`GT-TEXT-1` 公司更名，**提级为 `business_content/high`**）、`DIFF-0003`（`GT-TEXT-2`）、`DIFF-0046`（`GT-TEXT-3` 华→陈先生）、`DIFF-0047`（`GT-TEXT-4`）、`DIFF-0048`（`GT-TEXT-5`） | 正确检出（A1 修复漏检，A2 完成实体提级） |
| 页脚页码删除 (`TP_footer_delete`) | 3 (0 高) | **4 (0 高)** | `DIFF-0017`（P1，A2 收回）、`DIFF-0033`（P2）、`DIFF-0044`（P3）、`DIFF-0049`（P4），全部精确判为 `text/low` | 正确检出 |
| 拆分页结构标记 (`Valid_split_candidate`) | 3 (0 高) | **3 (0 高)** | `DIFF-0001`（`1→1,2`）、`DIFF-0034`（`3→4,5`）、`DIFF-0045`（`4→6,7`） | 正确结构标记 |
| 元数据 & 页面几何 (`Valid_doc_meta_geom`) | 2 (0 高) | **2 (0 高)** | `DIFF-0052`（Word→Acrobat 元数据）、`DIFF-0053`（`595.32x841.92 → 728.5x515.91`） | 正确对象检出 |
| 软换行断行撕裂 (`FP_soft_wrap_reflow_tear`) | 36 (29 高) | **0 (0 高)** | **全部 36 条彻底清零（-100%）** | **A2-1 已解决** |
| Wingdings PUA 项目符号 (`FP_wingdings_pua`) | 5 (2 高) | **0 (0 高)** | **全部 5 条彻底清零（-100%）** | **A2-3 已解决** |
| 零相似强行替换 (`FP_zero_sim_forced_replace`) | 1 (0 高) | **0 (0 高)** | **彻底清零（`第1页,共4页 => 100%` 已消解）** | **A2-2 已解决** |
| 单行续表 Word 边框 (`FP_word_border_1row_table`) | 7 (0 高) | **0 (0 高)** | **全部 7 条彻底清零（旧 P2 `DIFF-0089..0095`）** | **A2-4 已解决** |
| 跨页幽灵文本增删 (`FP_cross_page_ghost_text`) | 27 (16 高) | **28 (22 高)** | `DIFF-0004..0016`（新 P2 跨出）、`DIFF-0018..0022, 0032`（旧 P2→新 P3 错配缺失）、`DIFF-0035..0043`（新 P4 表 3 跨入 `3→4,5`） | **待 Track A3**（Global Reflow 与多页流匹配） |
| 跨版面绝对位置偏移 (`FP_reflow_position_shift`) | 6 (0 高) | **9 (0 高)** | `DIFF-0023..0031`（旧 P2 竖版 vs 新 P3 横版重排位移 `layout/medium`；因原 3 条撕裂正文合并后重新对齐文本故暴露其位移） | **待 Track A3**（版式流式重排） |
| 跨页幽灵缺表 (`FP_ghost_missing_table`) | 2 (2 高) | **2 (2 高)** | `DIFF-0050`、`DIFF-0051`（旧 P2 表 1/表 2 因页面边界漂移未被匹配至新 P2/P4） | **待 Track A3**（跨页逻辑表缝合） |

> **关键发现**：Track A2 目标治理的 4 类误报（`36 + 5 + 1 + 7 = 49` 条）已实现 **100.0%（49/49）清零**；所有剩余 `39` 条误报全部清晰聚焦在跨页分页飘移引发的 **Track A3 范畴**，验证 A2 与 A3 的工程边界划分完全准确。

---

## 四、工作区、基线保护与 Git 卫生检查

1. **`D:\Print-Platform`（原工作区）**：`git -C D:\Print-Platform status --porcelain=v1 -uall` 为 23 行（与进入 A1/A2 前完全一致），未发生任何写操作、清理或合并。
2. **保护资产（`D:\Print-Platform-engine-v2-a1`）**：`git diff -- A1_WIP_INVENTORY.md A1_IMPLEMENTATION_REPORT.md A1_TEST_AND_REGRESSION_REPORT.md backend/tests/ground_truth/` 为空。
3. **本阶段交付范围合规**：未修改数据库 Schema、未接入 LLM/VLM、未修改 Round 2 封板基线 `42d5268` 与 Track A1 封板提交 `f867e04`，无临时调试代码残留。

---

## 五、正式验收裁定与后续建议

- **Track A2 正式验收结论**：**`PASS WITH KNOWN LIMITATIONS`**。
- **按授权指令即时暂停**：当前停留在 Track A2 验收完成点，**未启动 Track A3、B1/B2/B3 或 LLM 接入**。
- **下一步人工审批建议**：批准启动 **Track A3（分层页面匹配、Global Reflow 跨页文本流对齐与跨页逻辑表缝合）**，重点消除当前 `PC-129A9972` 残余 39 条跨页边界幽灵误报，并打通跨页利益演示表（102 组金额）的逐格确定性核验。

# Track A3 Implementation Report (`engine-v2.0-a3`)

## 1. 基线、分支与指纹信息

- **隔离工作区**：`D:\Print-Platform-engine-v2-a1`
- **分支基线**：由 Track A2 封板分支 `codex/engine-v2.0-a2` (`6af5110`) 分出 `codex/engine-v2.0-a3`
- **主工作区隔离**：`D:\Print-Platform` 保持完全未修改状态
- **引擎版本标识**：`engineVersion = "engine-v2.0-a3"`
- **引擎代码指纹**（`backend/app/services/pdf_compare/*.py`，共 19 个文件，`tests.ground_truth.baseline_eval.compute_engine_fingerprint()`）：
  - `aggregate_sha256`: `b8744700dc5aca42549edda7b38b30fc5120b5821f69bbdab77f92fb67422b12`
- **相对 `codex/engine-v2.0-a2` 变更清单**（严格限定在 A3-1 / A3-2 与验证测试范围内）：
  - `backend/app/services/pdf_compare/reflow.py`（新增：A3-1 Global Reflow 引擎）
  - `backend/app/services/pdf_compare/tables.py`（修改：A3-2 跨页逻辑表缝合、稀疏列压实、块间距隔离、分页位移解释与覆盖度回传）
  - `backend/app/services/pdf_compare/match.py`（修改：放宽 1:2 / 2:1 拆合页尾页最短文本阈值并修正 0.84 分数封顶）
  - `backend/app/services/pdf_compare/text_diff.py`（修改：接入 `reflow.py` 窗口调度并在 `covered_pairs` 保护下消除旧逐页误报）
  - `backend/app/services/pdf_compare/engine.py`（修改：串联 `diff_tables_with_audit` -> `diff_matched_pages`、透传 `verified_old_tables`/`verified_new_tables`、输出 `summary.logicalTables` 与 `summary.globalReflow`、版本升至 `engine-v2.0-a3`）
  - `backend/tests/test_track_a3_reliability.py`（新增：A3-1 / A3-2 专项自动化测试）

---

## 2. A3-1：Global Reflow 实现机制

### 2.1 Reflow 窗口划分与页图连接 (`reflow.py: select_reflow_windows`)

1. **窗口种子来源**：
   - 所有 `split_candidate` 与 `merge_candidate` 配对关系；
   - N:M 溢出导致的 `added` / `missing` 单页：通过 `_unit_overlap_stats` 对相邻对侧候选页正文单元进行严格重叠判定（需满足标准化字符 `>= 18` 且占比 `>= 0.25`，单句需子串命中或满足 `not tokens_differ(...)` 且 `fuzz.ratio >= 90`），将跨页迁移页连同重叠对侧页一并拉入 Reflow 窗口，同时确保纯新增/删除独立页（如 `SECTION-GAMMA`）保持原有 `added` / `missing` 结构裁定不被吞并。
2. **邻页扩张与连通归并**：
   - 在页码 `±1` 邻接图上扩展：仅当相邻 `one_to_one` / `uncertain` 页存在横竖版幅面变化（`_page_aspect_differs >= 0.20`）、跨页逻辑表格桥接（`bridged_old_pages` / `bridged_new_pages`）、非确信匹配（`not confident`）或 `>= 14` 字符文本跨页溢出时才吸纳进窗口，避免吞并无关前后页。
   - 对活跃页按旧/新页码 `±1` 连通分量聚类（兼容 `match.py` 将 `added`/`missing` 放在列表末尾的排序场景）。

### 2.2 文档级文本流与跨页段落缝合 (`reflow.py: build_reflow_stream`, `_stitch_cross_page_units`)

1. **与表格区域解耦**：接收 `diff_tables_with_audit` 产出的 `verifiedOldBoxes` / `verifiedNewBoxes`，通过 `_inside_boxes` 剔除已由逻辑表格模块接管的单元，根除表格数字与正文双重比对或错位幽灵文本。
2. **页脚与正文分离**：依据 `is_page_footer` 将页码页脚抽离至独立页脚流并单独对齐（保留真实验签如 `第1..4页,共4页` 缺失差异，防止页脚混入正文）。
3. **跨页断句安全缝合**：仅在前后单元位于连续页（`nxt_page == cur_end_page + 1`）、前句不以硬终止符结尾（`not _ends_hard_terminator`）、后句不开启新条款结构（`not _starts_new_structure`）、前句标准化长度 `>= 14` 且字号差 `<= 1.2pt` 时执行缝合；若任意单元已在对侧原文中完整存在（`opposite_norms` 守卫），则拒绝误合并，完整保留 `oldCrossPageStitched` / `newCrossPageStitched` 与 PUA 映射证据。

### 2.3 全局序列对齐、条款乱序识别与算力护栏 (`reflow.py: diff_reflow_window`)

1. **序列对齐与局部页码提示**：执行跨页单元 `_align`，在保留 `old_to_new_hint` / `new_to_old_hint` 映射与 `fromSplitMerge` / `fromGlobalReflow` 证据前提下，基于 A2 子串精准差异与风险定级构造差异项。
2. **乱序重排识别（`_find_order_inversions`）**：在 `delete` + `insert` 集合中配对一致或仅空白标点等价的条款，若其相对于周围锚点发生顺序倒置，归类为 `layout` (`kind="relocated_clause"`, `risk="low"`)，而非两条高风险正文删增误报。
3. **算力预算与诚实回退**：设置 `_MAX_REFLOW_DP_CELLS = 250_000`；超出预算时返回 `None`，退回基础流程处理，不静默丢弃或虚标 `verified`。

---

## 3. A3-2：跨页逻辑表格缝合与匹配稳定性

### 3.1 表格提取与稀疏合并单元格规整 (`tables.py`)

- **稀疏合并列压实（`_compact_sparse_columns`）**：清理因合并单元格或空白列产生的幽灵空列，统一表头与数据行列对齐基数。
- **单元格级定位 Box 提取（`_from_finder`）**：兼容 `table.rows[].cells` 结构，精准保存跨页单元格坐标用于高亮与像素解释遮罩。
- **跨块虚表隔离（`_from_blocks` 与 `collect_page_tables_with_continuations`）**：在无框线 `text-grid` 聚类中增加连续行垂直间距 `> 48.0pt` 截断规则，阻止页首单行续表与页底另一表格跨 650pt 空白误合并；同时过滤与 `singleRowTableRegions` 重叠的伪 `text-grid`。

### 3.2 跨页匹配与逻辑表格重建 (`match.py`, `tables.py`)

- **页面配对阈值修正（`match.py` 第 450–499 行）**：解除 DP 分裂/合并判断中硬编码 `0.84` 上限阻断（允许 `comb >= max(s_a, s_b) + 0.05` 且满足最小增量条件时触发 `split`/`merge`），并将 1:2 / 2:1 尾页最短标准化文本下限由 `12` 字符放宽至 `6` 字符（支持短小单行无表头续表尾页准确匹配）。
- **全局逻辑表缝合（`build_logical_tables`）**：覆盖三类跨页模式：
  1. 带边框单行续表尾（`singleRowTableRegions`）；
  2. 跨页重复表头续表（表头相似度 `>= 0.85`）；
  3. 页首无表头纯数据续表（无前置正文阻隔 `_table_has_preceding_body == False`，且关键列或近顶部位置特征吻合）。
- **逻辑表格全量匹配与分页移位解释（`diff_tables_with_audit`）**：采用全文档预建 `build_logical_tables` 判断跨页存在性，经匈牙利算法（`linear_sum_assignment`）逐格比对。对于行数不变、跨页折行位置变化的 1:1 续表，继续发出 `table_pagination_shift` 与 `explainedContinuationBoxes` 供视觉比对模块消噪；仅将真正完成匹配验证的逻辑表格片段写入 `verifiedOldTables` / `verifiedNewTables`，未匹配表格诚实保留为 `missing_table` / `added_table` 且不得计入 `verified`。

---

## 4. 守卫保留、已知边界与验收结论

- **A1 / A2 全部守卫完整保留**：
  - 五态覆蓋度契约与 `coverageCompleteness.uninspectedRegions` 诚实透传；
  - 四态裁定（`CONSISTENT` / `HAS_DIFFERENCES` / `NEEDS_REVIEW` / `INDETERMINATE`）与归档强校验 `HTTP 409`；
  - A2 自适应文本重组、`_align` 门控、PUA 归一化映射保留与变更子串精准风险定级。
- **边界声明（仅限 A3 范围）**：
  - 未引入 LLM/VLM，未执行数据库 Schema 迁移，未提前启动 Track B（文档类型策略层或前端双模工作台改造）。
  - 在非 1:1 拆合页上，`coverage.tables` 已提升至 `verified`，而 `coverage.text`、`coverage.vectors`、`coverage.qr`、`coverage.objects` 及 `coverage.visual`（`skipped_by_mode`）仍如实标注 `partially_verified` / 未确信区域（真实样本 `uninspectedRegions = 25` 项均已诚实记录，不虚标为 `verified`）。
- **正式验收结论**：**`PASS`**

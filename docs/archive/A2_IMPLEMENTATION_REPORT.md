# Track A2 工程实施报告（`A2_IMPLEMENTATION_REPORT.md`）

- **目标版本**：`engine-v2.0-a2`
- **基准提交 / 分支**：基于 Track A1 封板提交 `f867e04`（分支 `codex/engine-v2.0-a1`）派生独立分支 `codex/engine-v2.0-a2`
- **隔离工作区**：`D:\Print-Platform-engine-v2-a1`（原工作区 `D:\Print-Platform`、历史资产 `gt-v1.0.0` 及 `A1_*.md` 零修改）
- **正式交付范围**：仅限于授权的 Track A2 五项改造（**A2-1** 自适应段落重组、**A2-2** 文本对齐门控、**A2-3** PUA 字体归一化与证据保留、**A2-4** 表尾与单行续表边界、**A2-5** 基于实际变更子串的风险重分级），**未介入 LLM/VLM、数据库迁移、A3 Global Reflow/跨页逻辑表缝合及 B1/B2 文档策略层**。

---

## 一、变更文件清单与版本指纹

### 1.1 Git Diff 统计（相对 `codex/engine-v2.0-a1` `f867e04`）

| 文件 | 变更类型 | 变更行数 | 核心职责 |
| :--- | :---: | :---: | :--- |
| `backend/app/services/pdf_compare/normalize.py` | Modified | `+207 / -1` | PUA 符号安全映射与乱码保护、变更子串提取 (`extract_changed_spans`)、保险实体/KV/页脚正则 |
| `backend/app/services/pdf_compare/tables.py` | Modified | `+170 / -...` | 多行合并幽灵注记剥离、`table.rows[].cells` 物理边界修剪、单行续表边框区域识别 (`singleRowTableRegions`) |
| `backend/app/services/pdf_compare/graphics.py` | Modified | `+16 / -...` | `_diff_page_drawings` 将 `singleRowTableRegions` 纳入表内中性细框线过滤集合（印章/彩框全保留） |
| `backend/app/services/pdf_compare/extract.py` | Modified | `+518 / -...` | 页级行距估计与跨 `Block` 自适应软换行重组（含 `KV` 字段防粘连）、PUA 审计汇总、续表标记 |
| `backend/app/services/pdf_compare/text_diff.py` | Modified | `+399 / -...` | `_align` 相似度门控与角色互斥（保留 1:1 同位短值替换）、基于实际变更子串的 `_classify_with_evidence` |
| `backend/app/services/pdf_compare/engine.py` | Modified | `+23 / -...` | `engineVersion` 升级为 `engine-v2.0-a2`、汇总输出 `summary.puaNormalizations` |
| `backend/tests/test_track_a2_reliability.py` | Added | 新建（7 个用例） | A2-1 ~ A2-5 专项单元测试与端到端 PDF 回归守卫 |

`git diff --stat` 汇总：`6 files changed, 1180 insertions(+), 153 deletions(-)` + `1 untracked`（`backend/tests/test_track_a2_reliability.py`），保护路径 `A1_*.md` 与 `backend/tests/ground_truth/` 的 `git diff` 均为空。

### 1.2 `engine-v2.0-a2` SHA-256 指纹（`backend/app/services/pdf_compare/*.py`，共 18 个文件）

- **Raw Bytes SHA-256**：`48ffc23804bac37ee35c4270ffc7a6a0fc938bc0dfeb7fc60f44d898eabd3dbb`
- **LF-Normalized SHA-256**：`acb4fb06e8101d1fae48058d8c3d1b1de440adbfee8d26d41cd15d870ace7319`
- **`baseline_eval` Aggregate SHA-256**：`480983150fcf93dfade7d328f7d07565522ab8007c59053e000481f5fbc7fcff`

---

## 二、五项核心改造机制、调用链与适用边界

### A2-1：自适应段落重组（解决双倍行距软换行与跨 Block 撕裂）

1. **改造前真实机制与问题证据**
   - 原 `extract._join_block_lines` 仅处理**单个 PyMuPDF block 内部**换行，且采用固定小阈值 `v_gap <= max(6.0, 0.6 * line_size)`；对真实说明书中正文字体 `10.5~10.56pt`、行距 `12.05~12.91pt`（约 1.2x 字号的双倍行距效果），PyMuPDF 将每行各自拆成独立 `block`，`extract_page` 直接对未合并 `blocks` 逐个运行 `_clauses_from_block`。
   - 导致跨版面重排（A4 竖版 `595×842` vs B5 横版 `728.5×515.9`）在同一条句未结束前于不同汉字处折行，在 `PC-6EC6E638` 产生 **36 条 `FP_soft_wrap_reflow_tear` 误报**（其中 29 条被误抬为 `high`）。
2. **改造后实际调用链**
   - `extract_page` → `_estimate_page_line_gap(raw_blocks, rot_mat)` 先预估计全页正文自适应行距上限 → `_join_block_lines(..., adaptive_max_gap=...)` 执行块内软换行合并 → `order_blocks_reading(...)` 排序 → `collect_page_tables_with_continuations(...)` 先识别表格与单行续表（确保表格提取永远接收原始未合并 spans）→ `_merge_wrapped_prose_blocks(..., tables=..., single_row_tables=..., page_width=..., page_height=...)` → `_clauses_from_block(...)` 重建完整句读单元。
   - **合并门控（`_should_join_wrapped_lines` + `_starts_new_structure` + `_is_eligible_prose_block`）**：
     - 自适应间距：`adaptive_max_gap = min(2.4 * base_size, max(1.65 * base_size, 1.35 * median_v_gap))`，覆写 1.2x~2x 正文行距同时阻断段落间大空白/页脚。
     - 触右边界证据：前一行末 span 宽度需达 `min_wrap_w = max(165.0, 0.32 * page_width, 0.58 * col_span)` 且 `prev_x1 >= content_right - max(2.8 * size, 32.0)`；无宽行正文页（如全为短字段表单）完全不触发合并。
     - 终止符与新结构保护：前一行末非 `。！？；;：:!?)]】）` 及句末英文句点；后一行不以条款序号/项目符号（`_NEW_ITEM_OR_HEADING_RE`）或通用 `Key: Value` 表单字段（`_KV_FIELD_LINE_RE = r"^\s*[\u4e00-\u9fffA-Za-z0-9（()）]{2,14}\s*[：:]\s*\S"`）开头；左右同栏单调纵向且首尾水平缩进、字号与颜色边界兼容（`_spans_compatible`）。
     - ASCII 词间换行按需补单空格并同步维护最后 span `text`，保证 `"".join(s["text"] for s in spans) == block["text"]` 严格不变，CMap 坐标映射零错位。
3. **验证期间发现的边界修正（`CTL-VAL-001`）**
   - 初次跑 `gt-v1.0.0 val` 发现 `CTL-VAL-001` 第 1 页连续两条字段行（`保单合同号：8809110001 被保险人：周校验` 与 `年领年金标准：18,000.00元`）在同一 block 内因 `年领年金标准：` 未列入窄正则 `BUSINESS_KV_LABEL_RE` 而被错误粘连，导致 `fn=1`。补充通用 `_KV_FIELD_LINE_RE`（要求冒号后带非空值 `\S` 以区别于句尾跨行冒号）后，`CTL-VAL-001` 立即恢复 **`tp=3/3, fn=0, critical_missed=0`**。
4. **适用边界**
   - 仅处理**同页同栏**内因软换行折断的连续正文与表尾附注；**跨页跨栏断句重排**（如 `OLD P1 b19 -> OLD P2 b01`、`OLD P3 -> NEW P4/P5` 页边界处）属于 **Track A3（Global Reflow）** 范畴。

---

### A2-2：文本对齐门控（消除零相似跨角色强行替换，兼顾 1:1 同位短 edit）

1. **改造前真实机制与问题证据**
   - `text_diff._align` 原先在 DP 矩阵中计算 `match_gain = 0.55 - dist`（`dist ∈ [0, 1]`）。当相似度为 `0%`（`dist = 1.0`）时，`match_gain = -0.45` 仍严格优于 `delete(-0.6) + insert(-0.6) = -1.20`。
   - 导致 `PC-6EC6E638` 的 `DIFF-0023` 将旧 P1 页脚 `'第1页,共4页 '` 与新 P2 表格数字 `'100% '` 强行配为一条 `replace`，既制造误报又吞没 P1 页脚删除事实。
2. **改造后实际调用链**
   - `diff_matched_pages`（`one_to_one` 与 `split_candidate/merge_candidate` 双路径）→ `_align(old_units, new_units, old_size=..., new_size=..., is_one_to_one=...)`：
     - **角色互斥门控**：若一侧为纯页码页脚（`is_page_footer`）而另一侧不是，强制 `match_gain = -1.35`（`< -1.20`），DP 必然拆为独立的 `delete` + `insert`。
     - **非同位 / 拆分页最低相似度下限**：若非 1:1 紧密同位，短文本（`< 6` 字符）要求 `sim >= 0.45`、其余要求 `sim >= 0.35`，低于下限赋 `match_gain = -1.35`，拆分为 `delete` + `insert`（**不丢弃任一侧内容，避免因门控制造漏检**）。
     - **1:1 紧密同位及同 KV 前缀兜底**：仅在 `is_one_to_one=True` 且归一化纵向偏移 `dy <= max(14.0, 0.02 * page_h)`、横向重叠/齐头（`x_ov > 0 or abs(lx0_n - rx0_n) <= 0.05`）且长度比 `<= 4.0`，或双方共有相同 `BUSINESS_KV_LABEL_RE` 前缀时，保留较高配对激励（`max(-0.40, 0.15 + 0.45 * sim)`），确保 1:1 电子保单中同位置短字段变更（如 `张三 -> 李四`）仍合成单条 `replace`。
3. **适用边界**
   - 本门控防止不相关单元错误配对为 `replace`，不会消除跨页页码错配本身引入的多余页面级 `delete/insert`（后者依赖 **A3 全局页面与段落重排**）。

---

### A2-3：PUA 字体归一化与双轨证据保留（消除 Wingdings 符号误报，严防损坏 CMap 误清洗）

1. **改造前真实机制与问题证据**
   - `normalize.normalize_text` 原先仅做 `NFKC + _PUNCT`，未识别 Windows `Wingdings / Symbol / Webdings / ZapfDingbats` 私用区码位（如新说明书 `NEW P1`/`NEW P4` 中 `Wingdings-Regular` 的 `\uf0d8` `U+F0D8`，视觉等同标准 `➢` `U+27A2`），导致 `PC-6EC6E638` 产生 **5 条项目符号误报**（`DIFF-0004..0007`、`DIFF-0060`，2 条误判 `high`）。
2. **改造后实际调用链**
   - `extract_page` 先在**完全未归一化的原始 `raw_text`** 上运行 `_is_garbled_native_text`（保证乱码识别零受干扰）；原始 `text` 始终保留原字形（含 `\uf0d8`）。
   - `extract_page` / `_clauses_from_block` / `_merge_two_prose_blocks` 调用 `normalize_text_with_pua(text, fonts=...)` 生成比对用 `norm` 并记录 `puaMappings`；`extract_page` 汇总写入 `page["puaNormalizations"]`；`text_diff._build_text_op_diff` 在产生差异时写入 `evidence["puaNormalizations"]`；`engine.compare_pdf_bytes` 全量汇总至 `result["summary"]["puaNormalizations"]`。
   - **CMap 损坏保护（`normalize_pua_text`）**：仅映射已知符号字体常用项目符号/数学符号表（`_PUA_BULLET_MAP` / `_PUA_EXTRA_SYMBOL_MAP`）。若文本**未声明** `Wingdings/Webdings/Symbol/ZapfDingbats` 字体，且存在非表内 PUA 字符、或 PUA 占比 `>= 0.35`，直接原样返回、拒绝清洗（确保 `ADV-VAL-002` 等 ToUnicode 损坏样本继续触发乱码阻断 + OCR 兜底）。
3. **适用边界**
   - 目前内置 22 个高频 Wingdings/Symbol 项目符号与运算符号映射；若未来遇生僻非标准私用区字形需在审计后审慎扩展映射表，严禁泛化映射未知 PUA 区间。

---

### A2-4：表尾附注与单行续表边界精细化（消除旧 P2 7 条单行续表 Word 边框误报，清理表尾残碎注记行）

1. **改造前真实机制与问题证据**
   - 旧 P2 顶部存在表 1 的 **1 行 2 列续表尾**（`'61 周岁及以上 | 120%'`），`tables._as_table` 因 `len(kept_rows) < 2` 丢弃该表，导致 `old_page["tables"]` 无 bbox 覆盖 `[120.68, 71.16, 464.3, 87.26]`，进而使 `graphics._diff_page_drawings` 将构成其表框的 **7 条 Word 细长黑矩形**报为 `missing_drawing` 误报（`DIFF-0089..0095`）。
   - 此外，`tables._from_finder` 对存在跨列合并单元格的 PyMuPDF 表格（如 `OLD P4` 20 列、`NEW P7` 19 列）因 `len(table.cells) < len(rows) * width` 放弃填充 `cellBoxes`，导致 `_trim_table_bottom_and_footnotes` 无法取得最后数据行（第 75 年度）的真实 `max_cell_y1`，`OLD P4` 表格 `bbox[3]` 停留在 `541.99`（覆盖了下方注 1、注 2）；且幽灵跨列重复子串行未被 `_is_trailing_footnote_row` 剥离。
2. **改造后实际调用链**
   - `tables._from_finder`：当 `len(raw_cells) < len(extracted) * width` 时回退读取 `table.rows[r].cells` 获取真实物理单元格坐标（将 `OLD P4` 表底准确回缩至 `480.22`，`NEW P7` 表底回缩至 `106.06`，并恢复 `boundaryUncertain=False`）。
   - `tables._is_trailing_footnote_row`：新增“幽灵跨列子串折叠”（全部非空单元均为最长单元子串时折合为单跨列注记）、“分栏注脚行”（`注：` + 非数值正文）、及“长合并 prose 续行尾片段”（剥离 `NEW P7` `['同为准。']` 等断片）。
   - `tables.collect_page_tables_with_continuations` + `_extract_single_row_continuation`：复用单次 `find_tables("lines")` 结果，对宽 `>= 80pt`、高 `8~96pt`、列数 `>= 2` 的 1 行有线续表独立记入 `page["singleRowTableRegions"]`（并在 `extract_document` 标注 `precededByTable`）。**不写入 `page["tables"]`**：既不破坏既有 2 行表逻辑及单元格文本覆盖，又供 `graphics._diff_page_drawings` 将 `singleRowTableRegions` 与 `tables` 共同作为 `_inside_tables` + `_is_table_grid_line` 的上下文边界。
   - **真实变更零漏检保障**：单行续表内部文本不因 `singleRowTableRegions` 被扣减（单测验证 `120% -> 130%` 100% 检出），且同页红色印章/彩色警示框因不满足 `_is_table_grid_line` 仍 100% 检出。
3. **适用边界**
   - 在 A2 仅将单行续表识别为视觉边框边界及 `singleRowTableRegions` 结构元信息，**尚未将其单元格反向拼回上一页主表的 `table_data` 结构对齐**（该项跨页逻辑表缝合属于 **Track A3**）。

---

### A2-5：基于实际变更子串的风险重分级（纠正企业更名低估与长句微改虚高）

1. **改造前真实机制与问题证据**
   - `text_diff._classify(old_text, new_text)` 原先对**整段/整句文本**做 `looks_business` 和长度阈值（`longer >= 24`）判断：
     - 40 字包含 `“保单”`/`“保险金”` 的句子即使仅改 1 个非实质助词或换行残片也会被抬升为 `business_content / high`；
     - 纯数字页脚（`第3页,共4页`）只要不在含关键词整句里才算 `low`；
     - 真实投保主体更名（`DIFF-0002`: `'华夏人寿保险股份有限公司 '` → `'瑞众人寿保险有限责任公司 '`）因不含 `_BUSINESS` 旧词表关键字且长度仅 12 字符，被低估为 **`text / medium`**。
2. **改造后实际调用链**
   - `normalize.extract_changed_spans`（基于归一化字符串 `difflib.SequenceMatcher` 输出 `oldSpan` / `newSpan` / `changedChars`）→ `text_diff._classify_with_evidence` → `_build_text_op_diff` 将 `changedSpans`、`changedChars`、`riskReason` 写入每条文本类差异的 `evidence`。
   - **四级精准裁定规则**：
     1. **纯页码页脚**（`is_page_footer`）→ `text / low`（`page_number_footer`）；
     2. **关键数值/日期/编号变更**（`tokens_differ`）→ `numeric / high`（`numeric_token_change`）；
     3. **实质子串与上下文实体精确交叉判定** → `business_content / high`：
        - 实际变更子串含否定/极性词（`NEGATION_TOKEN_RE`：`不/非/无/免/否/除`）或实质业务词（`SUBSTANTIVE_TERM_RE`），或变化区间与句中 `SUBSTANTIVE_TERM_RE` **存在精确下标交集**（`_span_overlaps_substantive_term`，防止 `"按照"` 改 `"按"` 误碰相邻未改的 `"以下约定"`）；
        - 变化区间落在保险法律实体名（`INSURER_ENTITY_RE`，将 `DIFF-0002` **`华夏人寿保险股份有限公司 -> 瑞众人寿保险有限责任公司`** 准确提级为 **`business_content / high`**）、`《...》` 引用产品/条款标题（`_QUOTED_TITLE_RE`）、或 `BUSINESS_KV_LABEL_RE` 字段值之后；
        - 整句新增/删除且包含实质业务词，或同一业务句内实质改写字符数 `changedChars >= 12`。
     4. **非实质文本变更仅按实际变更长度 `changedChars` 分级**：`>= 24` 为 `high`，`>= 6` 为 `medium`，`< 6` 为 `low`（长业务句内 1~5 字非实质修饰不再整体升危）。
3. **适用边界**
   - `tokens_differ` 沿用现有金额/日期/长编号规则，百分比或小数点以外纯文字内口语数字增删仍结合子串及上下文规则判定；对整页错配引起的跨页幽灵整句增删（如 `split_candidate` 下多出一段实质条款），系统如实按 `substantive_addition_or_deletion` 判高，其根治依赖 **A3** 全局流式对齐而非降级隐瞒。

---

## 三、A1 护栏保留与 A3 后续依赖清单

1. **A1 安全护栏完整保留**：5 态覆盖度契约（`verified / partially_verified / skipped_by_mode / degraded / failed`）、统一四态裁定优先级（`FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS`）、`verdict_contract.py`、`batch_verify` / `batch_audit` / `report_export` 与后端归档 `409 verdict_guardrail_violation` 拦截 **100% 保持原样并经实测通过**。
2. **明确留待 Track A3 解决的遗留依赖**（未在 A2 越界实现）：
   - **Global Reflow（全局跨页文本流重构与跨页句子缝合）**：消除 `PC-129A9972` 残余 28 条跨页幽灵增删与 9 条跨版面绝对位置偏移提示（共 37 条 A3 类误报）。
   - **跨页逻辑表与单行续表结构缝合**：消除 `PC-129A9972` 残余 2 条 `missing_table` 误报（`DIFF-0050/0051`），并让利益演示表（跨 `Old P4 -> New P6,7`）与给付比例跨页表完成逐格数值核对（当前仍诚实标为 `tables="partially_verified"` 入账 `uninspectedRegions`）。
   - **非 1:1 页面的 PDF 对象与二维码页级集合对齐**（解决 9 个拆分页 `objects/qr` 覆盖降级）。
   - **大页全扫描算力优化（`REM-02`）** 及 **多文档类型策略/LLM 辅助（Track B1/B2/B3）**。

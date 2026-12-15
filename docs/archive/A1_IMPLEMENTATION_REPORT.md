# Track A1 实施报告（`A1_IMPLEMENTATION_REPORT.md`）

- **引擎版本**：`engine-v2.0-a1`
- **工作分支 / 隔离工作区**：`codex/engine-v2.0-a1` @ `D:\Print-Platform-engine-v2-a1`（基于 Round 2 封板 commit `42d5268` 创建）
- **原工作区状态**：`D:\Print-Platform` 保持 **100% 原始未修改**（22 个已修改文件 + 1 个未跟踪文件 `.claude/launch.json` 完整保留；详见 `A1_WIP_INVENTORY.md`）
- **历史封板资产状态**：`gt-v1.0.0`、`manifest.json`、Round 1/2 验收报告及基线 JSON **0 字节修改**
- **引擎目录 SHA-256 指纹（18 个 `.py` 模块）**：
  - Windows 工作区（CRLF）聚合指纹：`0e2c71a1e6030083059eff87fad84583f304fd196dd98faf0345b56016debe8a`
  - LF 规范化聚合指纹：`faa1b16989c839a0298f38b8d5e6d382bcf012c8beec5aef6ccd17ef1e32cbf4`
  - （注：Round 2 基线 `42d5268` 在 Git 对象库 LF 规范化聚合指纹为 `128688d2f5eeaf9d0e0e84c5fe941a1f1fa0e2bf8501395a03d6d9212ce0fab0`；已证实 `42d5268` 与新建 worktree LF 规范化逐字节一致。）

---

## 一、实际修改与新增文件清单（共 16 个受控源码/测试文件 + 3 份 A1 报告）

| 序号 | 文件路径 | 变更规模 | 所属子项 | 核心职责 |
| :---: | :--- | :--- | :--- | :--- |
| 1 | `backend/app/services/pdf_compare/verdict_contract.py` *(新增)* | `+105` | 统一裁定与覆盖契约 | 定义 5 态覆盖模型、4 态裁定及 `FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS` 优先级 |
| 2 | `backend/app/services/pdf_compare/tables.py` | `+149 / -...` | A1-1 | 剥离表尾误吞附注行与多余底框；标记不确定边界；新增 `collect_table_coverage` |
| 3 | `backend/app/services/pdf_compare/text_diff.py` | `+11 / -4` | A1-1 | `split_candidate`/`merge_candidate` 及 `boundaryUncertain` 表格不再扣减正文文本 |
| 4 | `backend/app/services/pdf_compare/visual.py` | `+170 / -38` | A1-2 | 跨方向/长宽比/尺寸几何门控；ECC 须先满足粗配准内点与象限覆盖硬门槛；诚实 `skipped_by_mode`/`degraded` |
| 5 | `backend/app/services/pdf_compare/graphics.py` | `+112 / -18` | A1-3 | 有边界的 Word 细长中性填充矩形表框识别（色度 + 几何长宽比 + 网格上下文），单侧表内过滤并保留红章/彩色框 |
| 6 | `backend/app/services/pdf_compare/objects.py` | `+45 / -...` | A1-4 | 记录非 1:1 跳过页至 `summary["uninspectedPages"]`，诚实输出 `partially_verified` / `skipped_by_mode` |
| 7 | `backend/app/services/pdf_compare/ocr_qr.py` | `+68 / -2` | A1-4 | 新增 `evaluate_qr_coverage`，禁止跳页却返回 `"verified"`；OCR 降级统一输出 `degraded` |
| 8 | `backend/app/services/pdf_compare/semantic.py` | `+120 / -23` | A1-4 | 全组合映射 `oldPages × newPages` 消除拆分页索引错位；消除 fallback 假 `pageConfident=True`；按页跨度加权 `alignmentConfidence.score` |
| 9 | `backend/app/services/pdf_compare/engine.py` | `+170 / -66` | A1-1 / A1-4 | 聚合全模块 `uninspectedRegions`；统一 5 态覆盖与 4 态优先裁定；输出 `standardVerdict` 与 `engineVersion="engine-v2.0-a1"` |
| 10 | `backend/app/services/batch_verify.py` | `+40 / -28` | A1-5 | 纳管 `pdf_object` 高风险阻断、完整覆盖门禁与统一 4 态裁定护栏 |
| 11 | `backend/app/services/batch_audit.py` | `+26 / -4` | A1-5 | `pdf_object` 与 `graphic` 高风险映射为 `blocker` 及 `isRuleException=True`，补充对象可读标签 |
| 12 | `backend/app/services/report_export.py` | `+120 / -24` | A1-5 | 移除“无截图即丢弃”过滤，HTML/MD 保留结构化文档级证据卡，ZIP 新增全量 `compare_diffs.csv` |
| 13 | `backend/app/services/records.py` | `+145 / -4` | A1-6 | 实现 `evaluate_archive_verdict_floor`（剥离客户端伪造 `exempted`，仅信服务端规则与关联比对任务） |
| 14 | `backend/app/api/v1/records.py` | `+73` | A1-6 | `POST` 与 `PATCH /api/v1/verification-records` 强制校验后端权威裁定底线，违规返回 `409 verdict_guardrail_violation` 并持久化审计日志 |
| 15 | `src/App.tsx` | `+9` | A1-6 | 人工归档前同步钳制 `finalVerdict` 不低于后端 `engineTask.verdict` |
| 16 | `backend/tests/test_track_a1_reliability.py` *(新增)* | `+590` | 测试验收 | 10 组独立单元测试与集成测试，完整覆盖 A1 全部 12 项强制验收场景 |

> 注：未对数据库 DDL / `VerificationRecordRow` 表结构执行任何 Schema 迁移，未引入任何 LLM/VLM 调用，未实现 Global Reflow、跨页逻辑表缝合、自适应行距段落重建、PUA 归一化、文档策略层或前端双模工作台重构。

---

## 二、每项问题修复前后的真实机制变化

### A1-1：表格与文本检测双盲止血（`tables.py` / `text_diff.py` / `engine.py`）
- **修复前**：
  1. PyMuPDF `find_tables()` 常将紧贴表底的灰底附注（如 `注：2. ...以《华夏…条款》及…`）吸进 `table.bbox`，且 `text_diff._units()` 无论当前页是否做过表格比对均按 `table.bbox` 扣除正文；
  2. `tables.diff_tables()` 仅比对 `one_to_one & confident` 页面，跳过 `split_candidate` / `merge_candidate` 页中的全部表格，却在 `engine._table_coverage()` 外无结构化 `uninspectedRegions` 记录，导致“表格未检 + 正文被扣”双盲漏检（即真实样本 `GT-TEXT-5`）。
- **修复后**：
  1. `tables._as_table()` 新增 `_trim_table_bottom_and_footnotes()`：自底向上剥离孤立/单列跨宽附注行（匹配 `注：/附注/说明/备注/特别提示` 或长跨列无数值文本），并按剩余数据单元格最大 `y1` 收缩 `table.bbox[3]`；若缺乏完整单元格坐标框，显式标记 `boundaryUncertain=True`；
  2. `text_diff._units(..., exclude_tables=...)` 对 `boundaryUncertain` 表格停止扣除正文，且 `diff_matched_pages()` 在 `split_candidate` / `merge_candidate` 路径显式传 `exclude_tables=False`；
  3. 新增 `tables.collect_table_coverage()`：对每张落在非确信 1:1 页上的逻辑表及 `tableError` 产出含页码、表索引、行数、边界框及原因的 `uninspectedRegions` 条目，并按实际执行情况诚实返回 `verified` / `partially_verified` / `skipped_by_mode` / `degraded` / `failed`。

### A1-2：视觉配准安全门控（`visual.py`）
- **修复前**：
  1. `_ssim`、`_mean_abs`、`_register_with_audit` 无条件调用 `cv2.resize` 将横版页面强行非等比拉伸到竖版尺寸；
  2. `_select_registration_policy` 对尺寸差 >2% 页面直接派发 `advanced`；
  3. `_register_with_audit` 即使粗配准 `inlierRatio == 0.0, quadrantCoverage == 0.0`，仍运行 ECC 并在 SSIM 仅微升 0.002（如 `0.6577 -> 0.6721`）时接受变换并清空 `fallbackReason`，且默认返回 `"verified"`。
- **修复后**：
  1. 新增 `_check_geometry_compatibility()`：在渲染与 resize 前强制校验方向翻转（`orientation_mismatch`）、纵横比差异 `>1.15`（`aspect_ratio_mismatch`）与宽高比 `>1.25`（`dimension_mismatch`）。命中即拦截配准与像素差，记录 `visualStatus="skipped_by_mode"` 与 `skippedReason`，绝不做非等比拉伸；
  2. `_register_with_audit()` 新增硬门槛：`feature_quality_ok` 要求粗配准 `inlierRatio >= 0.18 (>0)` 且 `quadrantCoverage >= 0.50` 才允许执行与接受 ECC，且 ECC 接受需同时满足 `ssim_ecc >= 0.75`；配准未接受时永久保留真实 `fallbackReason`；
  3. `compare_visual()` 基于每页真实状态输出 `verified` / `partially_verified` / `skipped_by_mode` / `degraded` / `failed`（`non_one_to_one` 存在而无 1:1 视觉对比时返回 `skipped_by_mode`，不再返回 `not_present` 或 `verified`）。

### A1-3：Word 填充矩形表格边框识别（`graphics.py`）
- **修复前**：`_is_table_grid_line()` 一刀切拒绝所有 `fill_str` 非空路径，同时 `_diff_page_drawings()` 仅当 `old_tables and new_tables` 均非空时才过滤表框，导致 Word 导出的 `type='f', fill='0.000,0.000,0.000', h=0.48pt` 黑色细长填充表框全部沦为 `missing_drawing` 误报。
- **修复后**：新增 `_is_achromatic_color()`、`_is_thin_neutral_segment()` 与 `_has_table_grid_context()`，仅同时满足“低饱和度中性灰黑（`chroma < 0.15`）+ 正交细长条（`thickness <= 1.8pt, length >= 6.0pt, 长宽比 >= 8`）+ 处于已识别表内且具网格邻接端点”的填充矩形才按表格边框过滤，并在单侧存在已识别表格时即可安全生效，从而完整保留红章、彩色警示框与有意义的厚实填充块。

### A1-4：覆盖度与置信度诚实化（`engine.py` / `semantic.py` / `objects.py` / `ocr_qr.py` / `verdict_contract.py`）
- **修复前**：`objects.py` 与 `ocr_qr.py` 跳过非 `one_to_one & confident` 页面却硬编码返回 `"verified"`；`engine._collect_uninspected_regions()` 遗漏 `split_candidate` / `merge_candidate` 及 `tables`/`visual`/`objects`/`qr` 模块；`semantic.apply_calibrated_confidence()` 的 `pair_info_map` 仅以主对 `(oldPage, newPage)` 建键，导致拆分页第 2 页查表未命中而落入 `else` 分支并误判 `pageConfident = bool(op_no and np_no) = True`。
- **修复后**：
  1. 全引擎统一采用 `verdict_contract.py` 的 5 态覆盖模型与 4 态优先裁定 `FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS`；
  2. `objects.py` 与 `ocr_qr.py` 均精确记录未检页至 `uninspectedRegions` 并如实返回 `partially_verified` / `skipped_by_mode`；
  3. `semantic.py` 建立 `oldPages × newPages` 及单侧页索引，修复 `else` 分支强制降为 `pageConfident=False, regionAligned=False, raw_align=0.45`，文档级 `alignmentConfidence.score` 按页跨度加权并对未确信 split/merge 上限封顶 `0.55`（补充 `confidentPageRatio` 与 `scoreBasis`）。

### A1-5：下游高风险护栏与离线证据保真（`batch_verify.py` / `batch_audit.py` / `report_export.py`）
- **修复前**：`batch_verify.py` `active_substantive` 遗漏 `pdf_object` 且 `coverage_complete` 未检查 `objects`/`qr`/`uninspectedRegions`；`batch_audit.py` `_map_compare_severity` 与 `is_rule_exc` 遗漏 `pdf_object`（及 `graphic`）；`report_export.py` 直接丢弃无 `evidenceOldPath`/`evidenceNewPath` 的非豁免差异。
- **修复后**：补齐 `pdf_object`/`graphic` 高风险阻断与审计映射；`batch_verify` 接入统一 4 态优先级与 AI 终验禁降级护栏；`report_export` 移除无截图丢弃过滤，HTML 与 Markdown 全量渲染结构化文档级证据卡，ZIP 新增全量 `compare_diffs.csv`。

### A1-6：人工归档权威裁定护栏闭环确认与加固（`records.py` / `api/v1/records.py` / `App.tsx`）
- **调用链追查实证**：`App.tsx:handleArchiveRecord` → `POST /api/v1/verification-records` → `normalize_create` → `apply_ignore_rules`（原逻辑直接信任客户端传入的 `exempted: True`）→ `create_record` → SQLite `verification_records`。确认绕过真实存在：客户端即便关联了 `FAIL` 的 `compareTaskId` 或高风险差异，只要直接提交 `verdict: "PASS"` 即可落库。
- **最小化权威校验修复**：
  1. 在 `services/records.py` 新增 `evaluate_archive_verdict_floor()`：**强制剥离客户端自带的 `exempted` 字段**，仅以服务端 DB 中激活的 `ignore_rules`、关联 `PdfCompareTaskRow.result_json` 及其 `coverage`/`uninspectedRegions`、和校验快照重新计算后端权威最低裁定底线；
  2. 在 `POST` 与 `PATCH /api/v1/verification-records` 校验 `verdict_rank(requested) < verdict_rank(floor)` 时，先写入不可回滚的 `VERDICT_GUARDRAIL_BLOCKED` 审计日志再返回 **HTTP `409 verdict_guardrail_violation`**；合法人工豁免须通过 `ignore-rules` 审计登记后再复核放行；
  3. 前端 `App.tsx` 仅新增 9 行客户端防误操作钳制，不改动视图或归档数据结构。

---

## 三、引擎版本与指纹变更对比

| 版本标识 | Aggregate SHA-256（原始工作区口径） | LF 规范化聚合 SHA-256 | 说明 |
| :--- | :--- | :--- | :--- |
| Round 2 封板 (`42d5268`) | `932d4d79f06b1cfbf58a534659b4ddba5f04666b3bb9d539a7bd3a9fb8a95433` | `128688d2f5eeaf9d0e0e84c5fe941a1f1fa0e2bf8501395a03d6d9212ce0fab0` | 永久冻结基线 |
| **Track A1 (`engine-v2.0-a1`)** | `0e2c71a1e6030083059eff87fad84583f304fd196dd98faf0345b56016debe8a` | `faa1b16989c839a0298f38b8d5e6d382bcf012c8beec5aef6ccd17ef1e32cbf4` | 18 个核心文件（含新增 `verdict_contract.py`） |

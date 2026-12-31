# IntelliDiff 核心 PDF 严格合同核验引擎、P0 双轨页面映射收敛、双模内容安全、全分辨率证据门禁与跨进程任务取消权威交付报告

> **合入基线**：已通过 PR `#11` 正式合入 `main` 主干（发布候选版本 **`v1.1.0-rc.1`**，历史专项分支 `feat/pdf-strict-verification-engine`）  
> **核心授权范围**：42 个受保护核心文件中仅受控修改 **6 个直接相关文件**（`routing.py`、`extract.py`、`graphics.py`、`match.py`、`text_diff.py`、`engine.py`），其余 **36 / 42 文件保持 0 字节不变**（含 `visual.py`、`fusion.py`、`execution_governance.py`、`chrome_stripper.py`、`session.py`、`ocr_qr.py` 及全部 8 个冻结 `ground_truth/baseline/*` 文件）  
> **检测精度与诚实边界说明**：严格模式三层容差将位置检出阈定为 `0.25pt`（中危 `1.0pt`）、字号检出阈定为 `0.05pt`（中危 `0.25pt`）；`0.10–0.25pt` 极微小位置偏移可能受 PDF 浮点舍入与渲染抗锯齿噪声影响，不在自动检出承诺范围内。  
> **诚实发布边界**：`RELEASE_CANDIDATE_READY = YES` · `LINUX_REAL_ENVIRONMENT_ACCEPTANCE = DEFERRED` · `API_CONTRACT_VERIFIED = BLOCKED` · `REAL_MODEL_PERFORMANCE = DEFERRED` · `REAL_BUSINESS_ACCURACY = DEFERRED` · `PRODUCTION_READY = NO`

---

## 一、核心保护文件有限解锁审计与双口径指纹追踪

> **口径严正声明**：严格区分 **Git Blob 哈希**、**工作区原始字节 SHA-256（含 CRLF）** 与 **LF 归一化 SHA-256**，绝不将 LF 归一化哈希一致等同于原始字节一致。全部 6 个已授权修改的核心文件已重新纳入候选保护基线，其余 36/42 文件由 `backend/tests/test_document_ai_v3_acceptance_gates.py` 强制门禁锁死零修改。

- **原始 42 文件聚合 LF SHA-256（基线 `eb2adea` / `77be2eb`）**：`1885443B97ED2631CE4687B9FCCF5E05B794538C8A9356204E1364B468890BE6`
- **候选 42 文件聚合原始字节 SHA-256（`v1.1.0-rc.1`）**：`B49464CB50AE4D593EF6B3C32D25DEB9FCD379D9A7676D79E6FD7C2694A53839`
- **候选 42 文件聚合 LF 归一化 SHA-256（`v1.1.0-rc.1`）**：`83BC6EAAA55BD6D2768E3FC4B999155E2F592171CF5C7A9B8599BCD7CB3B9EF3`
- **未修改保持字节级不变**：**36 / 42**

| 授权核心文件 (6/42) | Git Blob (`eb2adea` → 候选) | 原始字节 SHA-256 前 16 位（大小 B） | LF 归一化 SHA-256 前 16 位（大小 B） | 必要性与兼容性说明 |
|---|---|---|---|---|
| `pdf_compare/routing.py` | `e90544555471` → `2f565c65618c` | `773208792b8d972c` (9,933) → `dbab0cbf09e3839e` (11,167) | `773208792b8d972c` (9,933) → `d96329990ddba23a` (10,909) | 新增 `VerificationMode(TOLERANT/STRICT)`；默认 `tolerant` 100% 兼容 |
| `pdf_compare/extract.py` | `7d97be20a350` → `07296720d524` | `0a818c520c5c84c6` (68,483) → `255aa50ce6592f85` (74,221) | `0a818c520c5c84c6` (68,483) → `4b43aa20fd747d60` (72,362) | 提取五盒、`/UserUnit`、有效旋转、`italic`；`_page_visual_hash` 排除共享底图 `repeatedBgXrefs`；`pageFeatures["assets"]` 导出非底图主体指纹与 `chromeOnlyText` |
| `pdf_compare/graphics.py` | `3f87ef506caf` → `db1c4fd6a43f` | `00bb882c6d021d17` (112,683) → `44f57c713e861403` (119,598) | `00bb882c6d021d17` (112,683) → `b4d6af9873c9cba0` (116,695) | 严格模式禁 128–256px 缩略图放行并报 `>1.5pt` 图位偏移；为全部图像（含 >4MP 与 ≤4MP 1-bit `/ImageMask`）补齐 `rawStreamSha256` 与 `isImageMask` |
| `pdf_compare/match.py` | `99bbab6dc3d5` → `dcfcf0a02004` | `b12e6bf9f81e638a` (77,015) → `835a593abd3da467` (109,353) | `b12e6bf9f81e638a` (77,015) → `e84b68439ba890bf` (106,974) | **有限授权**：非底图稀有主体资产指纹（`DF≤2`）、光栅条款页降权页眉、跨表示懒算 dHash、相邻页交换唯一锚点释放、防不等重数重复页强配、F2 精确重复页 `rawContentHash`/`rawText` 守卫（防裁切溢出文本误折叠）、损坏页禁判空白页、F1/F2/F3 零 AI 有界确定性消歧与严格双轨（Track A + Track B） |
| `pdf_compare/text_diff.py` | `49a28ae8319a` → `6e948016abaf` | `67402413ce7c2396` (50,064) → `729b1a90ec6434e0` (59,283) | `67402413ce7c2396` (50,064) → `4d3be1ccede48d9d` (57,904) | 严格三层容差（位置 `0.25pt` 检出 / `1.0pt` 中危；字号 `0.05pt` 检出 / `0.25pt` 中危）、斜体、原始/归一化双轨；`uncertain`/`unreadable` 携带 `topCandidates`/`fallbackAttempted`/`mappingStatus` |
| `pdf_compare/engine.py` | `d4b888cdb77d` → `d505f8bf9c5b` | `fa08757ca6c15a86` (103,641) → `b2919a3b0445b1dc` (120,491) | `fa08757ca6c15a86` (103,641) → `58fb931e369d5efb` (117,953) | 接入双策略、严格视觉与容错 1-bit `ImageMask` 内容安全网（零改 `visual.py`）、防 `fusion.py` 降级严格排版/字号、快路径强制执行文档规范与对象检查、输出 `pageMappingSummary`/`fastPathAudit`/`rawDiffCount`/`distinctEventCount` |

**独立外围模块（零入侵 `visual.py` / `fusion.py` / `chrome_stripper.py` / `session.py`）**：
- [`backend/app/services/pdf_compare/strict_policy.py`](../backend/app/services/pdf_compare/strict_policy.py)：三层容差定义（`numeric_epsilon_pt=0.01`、`position_pt=0.25/1.0`、`font_size_pt=0.05/0.25`）、可扩展 `DocumentSpecProfile` 注册表、`validate_document_spec_profile()`（拒绝非法 profile 静默降级）、五盒/`/UserUnit`/排版/矢量下划线核验。
- [`backend/app/services/pdf_compare/strict_visual.py`](../backend/app/services/pdf_compare/strict_visual.py)：与 `DOCUMENT_AI_ENABLED` 完全解耦的确定性 V0–V3 视觉主链（`evidenceCoverageTier` 诚实分级：无 V3 精确证明的高分降采样页显式输出 `screened_only_downsampled` 与 `uninspectedRegions` 拒发 `PASS`）+ 容错模式 1-bit `ImageMask` 内容安全网 `run_tolerant_imagemask_content_safety_check()`。

---

## 二、P0 专项根因修复：「页码映射置信度不足，需人工复核」全链路治理

### 2.1 五处源码级根因定位

1. **共享信笺底图污染视觉哈希与缩略图（`graphics.py` + `extract.py` + `match.py`）**：原 `_page_visual_hash()` 与 `_asset_thumb_score()` 未排除跨页复用的信笺底图 `repeatedBgXrefs`，且 `graphics.py` 对 `≤4MP` 1-bit `/ImageMask` 置空 `sha256`、对 `>4MP` 1-bit `/ImageMask` 未标记 `isImageMask`，导致 34 页光栅条款页共享相同底图 `dhash`（两两得分 `0.92–1.00`，差值 `< 0.06`）批量落入 `uncertain`。
2. **光栅条款页短页眉主导 74% 文本权重（`match.py`）**：条款页仅含约 15 字原生页眉页脚时，`isNoTextAssetPair=False`，文本得分占 74% 权重，相邻条款页页眉相似度高达 `0.93`（分差 `< RIVAL_GAP=0.08`），且 `48×48=2304 > 225` 长文档剪枝矩阵未索引稀有主体资产指纹。
3. **缺少零 AI 确定性消歧与严格模式双轨机制（`match.py`）**：暂挂对未尝试 1-bit `ImageMask` XOR 消歧、未区分等重数完全一致重复页与真实歧义重复页，也未建立严格模式 Track A 物理页序 + Track B 内容关联双轨。
4. **相邻页交换、不等重数重复页、跨表示退化与损坏页四处边界缺陷（独立 GT 实测发现并根治）**：
   - `stronger_cross` 原门槛 `> sc + 0.05` 过严，相邻交换页（`0.9597` vs `1.0000` 带唯一锚点）未释放至重排恢复；
   - `bracketed_strong` 在页数不等且精确打平时曾放行 1 旧页 vs 2 相同新页的歧义；
   - `_is_blank_page()` 未检查 `page["error"]` / `garbledNativeText`，曾将双侧损坏页误配为空白页；
   - `skip_native_dhash=True` 导致原生页退化为扫描页时 `pageVisualHash` 为空无法跨表示匹配。
5. **前端仅展示笼统文案（`text_diff.py` + `pdfCompareHelpers.ts` + `RealPdfDualViewer.tsx`）**：缺少涉及页码、Top-K 候选页得分、已执行回退路径与触发原因展示。

### 2.2 根治方案与 19 场景 Ground Truth 验收结果

- **多维非底图主体资产指纹**：提取并倒排索引 `bodyDigests`（`DF ≤ 2` 注入 `asset:<sha16>` 唯一锚点），降权 `repeatedBgXrefs` 共享底图但不免除其下游核验义务；对 `chromeOnlyText` 光栅条款页主干权重切换至非底图资产/视觉（58%）。
- **零 AI 有界确定性回退（Stage C-Fallback）**：**F1** 有界 1-bit `ImageMask` XOR 消歧（最多 3 个竞争页）→ **F2** 严格等重数完全一致重复页等价消歧（重数不等或仅相似模板继续 Fail-Closed `uncertain`）→ **F3** 严格模式 Track A 物理页序回退（保留 Track B 候选证据且仅在双侧可读、无更强跨页竞争时生效）。
- **前端结构化状态**：`summary.pageMappingSummary` 与 `formatPageMappingDiagnostic()` / `summarizePageMappingBadge()` 明确区分「已确认 / 确定性回退确认 / 页序结构变更 / 页码映射复核（附具体页码、候选分值与已尝试回退路径）」。
- **19 场景页面映射 GT（`backend/tests/test_page_mapping_accuracy.py`）**：48 页 B5 保单（字节一致、重序列化非字节一致、客户字段变更 + P25 `6×6 px` 小数点微变、页眉变更、关闭 AI）**48/48 全部精确映射，错误配对 `0`，无意义人工复核 `0`，AI 调用 `0`**；插页、删页、相邻交换、跨带大范围重排、等重数/不等重数重复页、原生转扫描、图像偏移、模板漂移、损坏不可读页与无匹配页 **19/19 全部通过**。

---

## 三、双模内容安全、三层严格精度、快路径合规与取消治理收敛

1. **三层严格容差分离（`strict_policy.py` + `text_diff.py` + `engine.py`）**：
   - **位置扫描（`0.001..2.0 pt`）**：`≤0.10 pt` 浮点噪声不误报；`≥0.25 pt` 检出（`0.25–0.50 pt` 记 `low` / `micro_detect_shift`，`≥1.00 pt` 记 `medium` / `major_business_shift`）；
   - **字号扫描（`9.0` vs `8.99..8.50 pt`）**：`8.99 pt` 舍入噪声不误报；`8.95–8.80 pt` 记 `low` / `micro_font_size_change`，`≤8.75 pt`（`Δ≥0.25 pt`）记 `medium` / `major_typography_change`，并在 `engine.py` 防止 `fusion.py` 容错逻辑将其回降为 `informational`；
2. **双模内容安全（零改 `visual.py`）**：`run_tolerant_imagemask_content_safety_check()` 为容错模式补齐 1-bit `ImageMask` 原生分辨率安全网，同时修复 `graphics.py` `>4MP` 1-bit `ImageMask` 的 `isImageMask` 标识。实测 **容错与严格双模式 100% 检出** 全部 9 类业务内容差异（小数点、单数字、负号、百分号、单位、保单号、日期、否定极性、单字符）及 6 组 1-bit `ImageMask` 对抗样本（`1×1 / 2×2 / 4×4 / 6×6 px` 微点、非 8 位对齐宽度 `1203×848`、255/256 条带边界及 `<256` 行尾部）。
3. **全分辨率视觉证据诚实门禁**：`strict_visual.py` 显式区分 `verified_exact_1bit_native` / `verified_exact_xobject_pixels` / `verified_high_dpi_rendered` / `screened_only_downsampled`；对包含 `≥350 DPI` 图像且因透明/裁剪回退至降采样渲染的无差异页，显式写入 `uninspectedRegions` 拒绝输出 `PASS`；同时在 `summary` 独立暴露 `rawDiffCount` 与 `distinctEventCount` 并为重叠视觉差异标注 `corroboratesStructuralDiff`。
4. **字节一致快路径 6 场景合规与防静默降级**：
   - `identical_bytes` 快路径在严格模式或显式指定 `documentProfile != "none"` 时强制执行 `inspect_document_spec_and_geometry()` 与 `inspect_pdf_objects()`，输出 `summary.fastPathAudit`（6 项测试全绿：合法 B5 `PASS`、A4 对 B5 `FAIL`、损坏件 `INCOMPLETE`、加密件 `INCOMPLETE`、超页数 `413`、对象/签章非 `not_run`）。
   - `/api/v1/pdf-compare/tasks`、`/api/v1/compare/tasks`（含 `optionsJson` 与直传表单）及 `/api/v1/batch/run` 对非法 `verificationMode`/`documentProfile` 统一返回 **HTTP `400`**（零静默降级）；批量指纹 `_compute_intake_fingerprint` / `_local_vendor_pair_fingerprint` / `_oracle_pair_fingerprint` 在 `strict:` 策略下并入 `strategyVersion`，杜绝严格跑批误跳过历史容错通过的保单。
5. **跨进程取消性能优化与原子 Worker Fencing**：
   - `compute_line_diff()` 补齐每 256 行协作取消检查点；`TaskCancellationToken.is_cancelled()` 增加轻量调用步长守卫；
   - `_execute_native_async_task()` 在 `queued → running` 写入唯一 `_workerClaimId` 并在心跳与终态提交（`WHERE status='running'`）双重校验 claim 令牌，防止暂停越过心跳超时的陈旧 worker 复苏后覆写已恢复为 `failed` 或 `cancelled` 的任务行。

---

## 四、历史测试失败追溯、可复现 1/10/48 页基准与干净 Worktree 全量回归

### 4.1 上一轮历史测试失败追溯（Section 3.2 透明审计）

上一轮（`08c839b`）开发期曾出现 7 处阶段性 `Exited with code 1`，已逐一核验根因与修复真实性（零弱化断言、零修改冻结真值）：
1. 测试脚本导入路径笔误（`app.db.base` → `app.models.records.Base`、`sqlite:///` → `sqlite+pysqlite:///`、`/api/v1/admin/users` → `/api/v1/auth/users`）；
2. 测试辅助函数间接 `Resources/XObject` 写入语法修正；
3. 捕获真实实现缺陷 #1：`strict_visual.py` 传入内存句柄但旧函数期望路径 → 抽取零重开 `compare_imagemask_open_docs()`；
4. 捕获真实实现缺陷 #2：Helvetica 字体降部 box 导致下划线被过滤 → 校准基线下划线带 `[sy1 - max(2.5, 0.24*sh), sy1 + 4.5]`；
5. `test_document_ai_v3_acceptance_gates.py` 原硬编码 `0` 核心改动检查 → 更新为显式白名单仅允许授权核心文件（现为 6/42），同时对未授权的 36/42 文件继续严格 0 字节门禁失败。

### 4.2 可复现本地基准（1 页 / 10 页 / 48 页全结构保单 + 交错 20 轮 A/B 取消开销）

> **环境口径**：`LOCAL_WINDOWS_SYNTHETIC`（Windows 10 / Python 3.11.9 / `DOCUMENT_AI_ENABLED=false`），完整原始数据见 [`docs/benchmarks/strict_pdf_and_cancel_local_windows.json`](benchmarks/strict_pdf_and_cancel_local_windows.json)。**真实内网银河麒麟 V10 4C8G 模型机推理性能与业务精度保持 `null / DEFERRED`。**

| 实验组 | 结论 | 映射确认 / 回退 / 歧义 | 原始差异 / 独立事件 | 匹配 P50 (ms) | 总耗时 P50 / P95 (ms) | tracemalloc 峰值 (MB) | OS RSS 峰值 (MB) | ImageMask 命中 / 回退 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `S1_1p_strict_b5_diff`（1 页） | `FAIL` | `1 / 0 / 0` | `5 / 5` | `0.0` | `431.11 / 541.87` | `23.64` | `154.51` | `0 / 1` |
| `A_10p_tolerant_content_safety_diff`（10 页） | **`FAIL`**（已补齐微点安全网） | `10 / 0 / 0` | `8 / 8` | `187.0` | `7,813.94 / 9,113.30` | `150.31` | `1,322.30` | `—` |
| `B_10p_strict_b5_imagemask_and_adaptive_dpi`（10 页） | **`FAIL`** | `10 / 0 / 0` | `5 / 5` | `203.0` | `8,739.90 / 9,114.56` | `146.36` | `1,398.93` | **`6 / 4`** |
| `C_10p_strict_identical_bytes_b5_spec_fastpath`（10 页） | `PASS` | `10 / 0 / 0` | `0 / 0` | `0.0` | `461.17 / 534.58` | `0.21` | `1,075.61` | `—` |
| `D_48p_tolerant_b5_full_policy_diff`（48 页全结构） | **`FAIL`** | **`48 / 0 / 0`** | `4 / 4` | `5,500.0` | `21,991.89 / 23,599.26` | `147.65` | `950.48` | `—` |
| `E_48p_strict_b5_full_policy_diff`（48 页全结构） | **`FAIL`** | **`48 / 0 / 0`** | `6 / 6` | `5,000.0` | **`19,632.52 / 19,823.67`** | `147.65` | `861.02` | **`34 / 14`**（100% 34 条款页直走 1-bit） |

**交错 A/B 20 轮取消开销复测（热身 2 轮 + AB/BA 交替消除热漂移与 GC 抖动）**：
- `text_v1`（10,000 行，20 轮交错，已接入 `compute_line_diff` 每 256 行检查点）：无检查 `243.64 ms` vs 开启检查 `248.99 ms` → **`+2.20%`**（证实上轮 5 轮非交错 `+12.81%` 主因系 OS/GC 抖动，且现已获得真正循环内中止能力）；
- `image_v1`（1024×1024 PNG，10 轮交错）：无检查 `101.53 ms` vs 开启检查 `100.05 ms` → **`-1.46%`**（测量噪声内）；
- 协作式取消到退出延迟：**`1.241 ms`**。

### 4.3 独立干净 `git worktree` 全量回归实证（`HEAD = 6d2ce63`）

在完全隔离于工作区未提交用户文件的独立检出目录 `D:\IntelliDiff-clean-verify`（验证 `app.__file__ = D:\IntelliDiff-clean-verify\backend\app\__init__.py`）执行全量回归后清理临时目录：
- **后端 36 套件核心+严核+映射+取消+DocAI+多格式+RBAC+OpenAPI+V3.1 回归**：**`395 passed, 0 failed`**（`361.42s`，exit code `0`）；
- **后端 6 套件冻结基线 GT (`test_baseline_evaluation.py`) + 保单字段 + Track A1–A3 回归**：**`37 passed, 0 failed`**（`20.33s`，exit code `0`）；
- **后端合计**：**42 个测试套件 `432 passed, 0 failed`（exit code `0`）**；
- **前端干净 Worktree 全量校验（`npm run check`）**：`tsc --noEmit` **0 错误**、**`124/124` 单元测试 PASS**、`vite build` **2.02s**（exit code `0`）；
- **历史离线部署包完整性核验（原样未动）**：
  - `idiff-1.0.0-linux-x86_64-offline-full.tar.gz`：`534,043,747 B`，SHA-256 `21BE301BDDBA0670186CCFADDB0663F58DD4079D15D9F1CE334D1444A0B4B704`
  - `idiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz`：`66,446,910 B`，SHA-256 `815969006A3C2F4FEE3228B5D6F967813CD5F0A49712BCC2AE5976271A731C24`

---

## 五、12 项最终研发门禁状态表

| 门禁项 | 状态 | 实证依据 |
|---|---|---|
| `PAGE_MAPPING_ACCURACY_GATE` | `PASS` | 19 场景 GT 全绿；48 页全结构保单 `48/48` 精确映射，错误配对 `0`，无意义人工复核 `0`，AI 调用 `0` |
| `STRICT_PRECISION_THRESHOLD_GATE` | `PASS` | 位置 `0.001..2.0pt`、字号 `8.99..8.50pt` 三层分离扫描全绿，防 `fusion.py` 严格降级保护生效 |
| `DUAL_MODE_CONTENT_SAFETY_GATE` | `PASS` | 容错与严格双模 100% 检出 9 类业务内容差异与 6 组 1-bit `ImageMask` 微点/非对齐/条带边界 |
| `VISUAL_RESOLUTION_EVIDENCE_GATE` | `PASS` | `evidenceCoverageTier` 诚实分级生效；高分降采样无 V3 精确证明拒发 `PASS`；独立披露 `rawDiffCount`/`distinctEventCount` |
| `FAST_PATH_COMPLIANCE_GATE` | `PASS` | 字节一致快路径 6 场景合规全绿（B5 规范、A4 拒判、损坏/加密 `INCOMPLETE`、超页 `413`、对象自检） |
| `STRICT_POLICY_NON_DEGRADATION_GATE` | `PASS` | 三入口非法参数统一 `400`；批量 `strict:` 指纹隔离；策略全链路透传无静默降级 |
| `CROSS_PROCESS_CANCEL_CREDIBILITY_GATE` | `PASS` | 跨 OS 进程取消、最小权限 `403/200`、心跳孤儿恢复、原子 `_workerClaimId` Fencing、交错 20 轮取消开销 `+2.2%` 全绿 |
| `CORE_PROTECTION_BASELINE_GATE` | `PASS` | 6/42 授权核心双口径指纹（Blob / 原始 / LF）建档，36/42 零字节修改门禁通过 |
| `CLEAN_WORKTREE_REGRESSION_GATE` | `PASS` | 干净 `git worktree` 后端 42 套件 `432/432` PASS + 前端 `124/124` PASS + `tsc` + `vite build` |
| `STRICT_PDF_CODE_FREEZE_READINESS` | `PASS WITH CONDITIONS` | 研发代码已达冻结就绪，待内网真实模型机契约核验与真实授权脱敏保单验收后统一打包发布 |
| `OFFLINE_PACKAGE_BUILD` | `DEFERRED_BY_OWNER` | 按要求继续冻结，历史离线包原样保留为 `HISTORICAL_ARTIFACT` |
| `API_CONTRACT_VERIFIED` | `BLOCKED` | 未直连公司内网真实 PaddleOCR 模型服务器 |
| `REAL_MODEL_PERFORMANCE` | `DEFERRED` | 未在银河麒麟 V10 4C8G 实机测得真实推理耗时与 cgroup/Swap 峰值 |
| `REAL_BUSINESS_ACCURACY` | `DEFERRED` | 未在公司内网使用真实完整授权保单集完成人工双盲核验 |
| `PRODUCTION_READY` | `NO` | 须待内网契约与真机验收完成后由负责人批准发布与统一离线打包 |

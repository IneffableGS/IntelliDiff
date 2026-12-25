# IntelliDiff Phase 4A：多引擎智能核验策略与保险文档适用边界设计

> **状态**：`[研究与策略代码已实现 · 真实内网模型待验证]`  
> **所属分支**：`feat/phase4a-intelligent-verification-eval`（基于 Phase 2-QA 已验收基线 `dba8cad`）  
> **核心保护红线**：冻结目录 `backend/app/services/pdf_compare/*`、`backend/app/services/execution_governance.py` 与 `backend/tests/ground_truth/baseline/*` 保持 **0 字节修改**；AI 辅助证据严格只读旁路，严禁修改确定性 `verdict`、`verdictCode`、`diffs` 或 `coreChecks`。

---

## 一、现有能力独立审查结论

| 模块 | 既有成熟能力（直接复用，不重复建设） | Phase 4A 识别的空白与痛点 | 本轮建设落点 |
|---|---|---|---|
| 确定性 PDF 引擎（`pdf_compare/*`） | 5 层流水线、字符级 BBox、矢量建表、CMap 检测、`CompareMode` 相同页指纹短路（`routing.py`） | 面向全文档确定性对比，不包含外部模型 ROI 路由与跨引擎证据对齐 | **零侵入**，仅只读消费其输出结构 |
| 本地 OCR（RapidOCR / PP-OCRv4） | 离线免外网、4C8G 低内存运行、无 AVX 兜底 | 模糊扫描件、生僻字、合并单元格/跨页续表在低置信度下缺少独立第二视角 | 作为所有远端异常时的强制本地兜底 |
| Document AI 适配层（`document_ai/*`） | SSRF/重定向/单并发/跨进程锁/熔断/远端忙碌 Fail-Closed/持久化调度器/7 处宿主挂载 | `select_difficult_pages()` 仅看 5 个粗粒度布尔标志；辅助结果仅原始存储，缺乏对齐、冲突分级与人工复核优先级 | 新增独立可插拔包 `backend/app/services/document_ai/strategy/` |
| 保险核心字段策略（`doc_policies/*`） | 电子保单 16 项 + 产品说明书 10 项确定性抽取与 `final_verify.py` 终验护栏 | 缺乏字段级多引擎适用边界模型（何时原生足够、何时 PP-OCRv5 划算、何时仅 VL 有增量） | `strategy/insurance_domain.py`（26 项全覆盖） |
| 基准体系（`tests/ground_truth/*`） | 确定性引擎受保护基线与盲测集（不可修改） | 缺乏面向 Document AI 的 CER、字段/数字/表格格准、路由 F1、无效调用率与单次调用增量评估体系 | 独立基准 `backend/benchmarks/document_ai_benchmark/` + `evaluation/` |

---

## 二、多引擎适用场景矩阵（SSOT：`page_router.py::ENGINE_SCENARIO_MATRIX`）

| 场景类别 | 首选引擎 | 兜底引擎 | 远端辅助推荐 | 预期增量收益 | 4C8G 资源成本 | 策略依据 |
|---|---|---|---|---|---|---|
| 健康原生矢量文本页（保单正文/常规条款） | `native_pdf` | `native_pdf` | **不调用（None）** | 无 | 极低 | PyMuPDF 原生文本接近 100% 字符保真，调外部模型纯增延迟且浪费单并发槽位 |
| 常规清晰扫描页 / 纯图文本页 | `local_ocr` | `local_ocr` | `paddle_pp_ocrv5`（按需） | 中 | 低～中 | 本地 OCR 覆盖常规清晰件；仅当存在关键数字差异或低置信度时按需触发 PP-OCRv5 |
| CMap / ToUnicode 乱码、替换符或 PUA 异常页 | `local_ocr` | `local_ocr` | `paddle_pp_ocrv5` | **高** | 中 | 原生文本层编码损坏不可信，需独立视觉识别交叉验证 |
| 低置信度 OCR（`< 0.82`）/ 模糊低对比度扫描页 | `local_ocr` | `local_ocr` | `paddle_pp_ocrv5` | **高** | 中 | 本地识别报错或置信度低时，独立第二视角可有效暴露潜在漏检 |
| 复杂表格（现金价值表 / 利益演示表 / 合并单元格 / 跨页续表） | `native_pdf` | `local_ocr` | `paddleocr_vl_1_8`（仅异步） | **不确定时高** | **高** | 矢量健康表格原生已足够；仅在 `tableError` / `boundaryUncertain` / 扫描表格时 VL 才具显著表格结构增量 |
| 多栏排版、图文混排、密集矢量遮挡页 | `native_pdf` | `local_ocr` | `paddleocr_vl_1_8`（仅异步） | 中～高 | **高** | 存在阅读顺序错乱或大面积未覆盖图像时，用于版面归属辅助核验 |

---

## 三、智能困难页评分与成本约束路由策略（`strategy/page_router.py`）

### 1. 五维困难度评分（`0 ~ 100`）
1. **原生文本质量评估（`0.0 ~ 1.0`）**：检查 `textExtractable`、字符数、替换符 `\ufffd`/控制字符占比、PUA 私用区字符、有效中英文数字比例及稀疏文本+大图特征。
2. **CMap / ToUnicode 异常（`+45`）**：最高风险因子，原生文本层可能主动误导。
3. **扫描/纯图/本地 OCR 异常与低置信度（`+18 ~ +40`）**：区分 `ocrError`（+40）、纯扫描页（+32）、混排/未覆盖图区（+24）及按与阈值 `0.82` 差距动态加权（+18～+30）。
4. **复杂表格与异常版面（`+12 ~ +35`）**：涵盖 `tableError`、`boundaryUncertain`、合并单元格、跨页续表、多栏排版、密集矢量（`drawingCount >= 250`）与版面健康异常。
5. **覆盖缺口与保险关键域放大（`+10 ~ +30`）**：`uninspectedRegions`（+30）、困难页数字/表格差异（+18）、保险关键条款/金额/表页（+10，仅放大已有非平凡困难页，绝不导致健康原生页误触发）。

### 2. 优先级分层与硬约束护栏
- **分层**：`P0_CRITICAL (≥70)`、`P1_HIGH (≥45)`、`P2_MODERATE (≥25)`、`P3_CLEAN (<25)`。
- **互斥档位红线（严禁自动切换远端模型）**：
  - 远端为 `lightweight` 时，VL 候选页若兼具扫描/乱码特征且达轻量阈值则安全降级调用 `lightweight` 文本交叉核验，否则回退本地引擎。
  - 远端为 `vl` 时，仅高分困难页（`≥ 55`）且非同步交互链路才允许调用，避免昂贵 VL 浪费在普通页。
- **单并发、预算与批量隔离硬闸**：
  - `DOCUMENT_AI_MODE=off`、`is_batch=True`（默认 `batch_allowed=False`）、`remote_busy_uncertain=True`、`circuit_open=True` 或 `remote_healthy=False` → **0 次远端调用，全部安全降级**。
  - 受 `max_ai_pages_per_doc`、`max_extra_latency_ms` 与 `roi_ratio = difficulty_score / cost_units`（轻量成本 10、VL 成本 80）双重预算约束，超限页自动回退本地引擎。

---

## 四、多引擎证据交叉验证体系（`strategy/evidence_cross_verifier.py`）

- **标准化对齐**：将 `native_pdf`、`local_ocr`、`paddle_pp_ocrv5`、`paddleocr_vl_1_8` 统一归一化为 `NormalizedEvidenceUnit`（支持 HTML `<table>` 与 Markdown 表格自动拆格），按页码、行列索引（表格单元格）、BBox IoU 及文本相似度配对，并叠加关键数字/金额/百分号/单位多重集精确比对。
- **四态证据分类**：
  - `AGREED`（一致）：文本相似度 `≥ 0.92`、无关键数字冲突且双源无乱码/降级。
  - `CONFLICTED`（冲突）：存在关键数字/单位冲突（直接升级 `P0_IMMEDIATE`）或明显文本分歧（`< 0.78`）。
  - `MISSING`（缺失）：单侧存在而另一侧未对齐；若仅辅助模型检出（`auxiliary_only_evidence`）则发出 `potential_baseline_omission` 潜在漏检风险预警。
  - `UNCERTAIN`（不确定）：存在 CMap 乱码、低置信度或辅助模型降级（`ai_degraded_fallback`），绝不将不确定项归为一致。
- **权威隔离硬断言**：输出 `CrossVerificationReport` 强制携带 `authoritativeVerdictMutated=false`、`authoritativeDiffsMutated=false`、`authoritativeCoreChecksMutated=false`。

---

## 五、保险文档 26 项核心字段专项适用边界（`strategy/insurance_domain.py`）

完整覆盖 `docs/core-fields-reference.md` 中的 **16 项电子保单核心字段**与 **10 项产品说明书核心字段**：

| 字段类别 | 典型字段 | 健康原生首选 | 困难场景辅助推荐 | 触发边界与 Fail-Closed 要点 |
|---|---|---|---|---|
| 标识与账号类（PII） | `ContNo`、`PrtNo`、`AppntBankAccNo`、`VersionOrFiling` | `native_pdf` | `paddle_pp_ocrv5` | 格线框基线偏移、0/O 与 1/I 混淆、扫描件缺失时触发；新旧保单号不一致硬阻断 |
| 当事人与主体类（PII） | `AppntName`、`AppntIDNo`、`InsuredName`、`InsuredIDNo`、`BnfNames`、`InsurerName` | `native_pdf` | `paddle_pp_ocrv5`（多受益人表用 `vl`） | 生僻字/CMap 乱码/多受益人比例合并单元格触发；身份证单字符差异即致命 |
| 金额、保费与公式类 | `Amnt`、`ShiftPremAndPrem`、`PayoutFormula` | `native_pdf` | `paddle_pp_ocrv5` / 公式表用 `vl` | 千分位归一化且严格保留 1–5 位短整数、小数点、百分号与元/万元单位；大小写金额不符硬阻断 |
| 日期与期间类 | `CValiDate`、`PayYears`、`Years`、`PayIntv`、`InsuredIdTypeValidDate` | `native_pdf` | `paddle_pp_ocrv5`（扫描勾选框用 `vl`） | 保障表优先于正文条款；等待期/交费年期短整数严禁洗白 |
| 关键条款与复杂表格类 | `RiskName`、`EligibilityCondition`、`BenefitScope`、`Exclusions`、`BenefitTableSummary` | `native_pdf` | `paddleocr_vl_1_8` | 利益演示表/现金价值表跨页续表、多栏免责条款与否定词极性差异禁止 AI 折叠消除 |

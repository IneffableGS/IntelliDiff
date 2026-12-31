# IntelliDiff 基准文档画像、确定性双轨核验、语义 ROI、多级证据复用与异步文档智能 V3 / V3.1 权威技术手册

> **版本与分支**：`feat/docai-v3-profiler-precision-verification`（严格基于 `fix/docai-audit-remediation` `f3a72b7` / `main` `eb2adea` 衍生；不合并 `main`，保持 Draft PR #9 与 Draft PR #10 依赖关系清晰）  
> **受保护核心零侵入核验**：`backend/app/services/pdf_compare/*`（33 文件）、`backend/app/services/execution_governance.py`（1 文件）、`backend/tests/ground_truth/baseline/*`（8 文件）共计 **42 个受保护核心文件 0 字节修改**（聚合校验 SHA-256：`E40A944EF72CA9969B9B5B19E9ABD7307CA5C1B3662031DD2CE073CAB74BACEE`）。  
> **默认安全边界**：`DOCUMENT_AI_ENABLED=false`、`DOCUMENT_AI_MODE=off`、`DOCUMENT_AI_BATCH_ALLOWED=false`、`DOCUMENT_AI_VL_ALLOWED_IN_SYNC=false`、`DOCUMENT_AI_MAX_CONCURRENCY=1`；0 新增数据库表/DDL；0 新增第三方 Python/npm/RPM 依赖。  
> **离线部署包状态**：**`OFFLINE_PACKAGE_BUILD = DEFERRED_BY_OWNER`**（V3.1 阶段遵循项目负责人冻结要求不重建离线包；此前基于 `8c59198` 生成的离线包仅保留为 `HISTORICAL_ARTIFACT / NOT_CURRENT_HEAD`，不得作为当前 HEAD 交付包）。  
> **验证状态诚实声明**：本地研发代码、V3.1 独立审计 12 项缺陷修复、600 DPI `ImageMask` 精确低资源算法、28 场景合成 GT 评估、严格隔离 A–G 消融、权限安全与 42 核心零侵入全部 **`[已实现]` / `[已验证]`**；公司内网真实模型服务端契约（`API_CONTRACT_VERIFIED = BLOCKED`）、真实推理耗时、真实业务准确率与银河麒麟 V10 实机资源指标保持 **`[待真实模型测试]` / `[待内网验收 DEFERRED]`**，**`PRODUCTION_READY = NO`**。  
> **延伸专项审查与全格式任务取消手册**：PDF 全链路 DPI 策略审查、48 页基准保单 L1/L2/L3 页面与区域映射表、11 维度 B5 严格核验能力矩阵及全格式对比任务主动停止/取消架构契约，请同时参阅 [`docs/PDF_STRICT_AUDIT_DPI_TIERED_AND_CANCEL.md`](PDF_STRICT_AUDIT_DPI_TIERED_AND_CANCEL.md)。

---

## 目录

1. [总体架构、重大设计决策与 V3.1 独立事实审计矩阵](#1-总体架构重大设计决策与-v31-独立事实审计矩阵)
2. [基准文档画像 Schema 与隐私边界](#2-基准文档画像-schema-与隐私边界)
3. [基准保单样本（REF-POLICY-001）结构画像与人为蓝色遮盖事实修正](#3-基准保单样本ref-policy-001结构画像与人为蓝色遮盖事实修正)
4. [模板匹配（伪列增广匈牙利算法）、动态纠偏与独立价值证明](#4-模板匹配伪列增广匈牙利算法动态纠偏与独立价值证明)
5. [L1 / L2 / L3 动态路由决策矩阵与 600 DPI 1-bit ImageMask 低资源专项](#5-l1--l2--l3-动态路由决策矩阵与-600-dpi-1-bit-imagemask-低资源专项)
6. [文本层健康度评估算法说明](#6-文本层健康度评估算法说明)
7. [XObject 原图安全提取与可见页面渲染规范](#7-xobject-原图安全提取与可见页面渲染规范)
8. [多分辨率自适应渲染策略](#8-多分辨率自适应渲染策略)
9. [安全图像配准、微墨迹小数点防线与确定性视觉短接边界](#9-安全图像配准微墨迹小数点防线与确定性视觉短接边界)
10. [五级语义 ROI 构建、同类行合并与双侧漂移补偿](#10-五级语义-roi-构建同类行合并与双侧漂移补偿)
11. [七阶段完整坐标变换与可逆映射规范](#11-七阶段完整坐标变换与可逆映射规范)
12. [统一多级内容寻址缓存（C0–C4）、版本指纹与磁盘配额治理](#12-统一多级内容寻址缓存c0c4版本指纹与磁盘配额治理)
13. [异步任务编排、五类超时治理与 4C8G 硬件适配](#13-异步任务编排五类超时治理与-4c8g-硬件适配)
14. [确定性证据融合与三维状态分离门禁](#14-确定性证据融合与三维状态分离门禁)
15. [金融保险 18 项关键字段精确核验规则（V3.1 全面加固）](#15-金融保险-18-项关键字段精确核验规则v31-全面加固)
16. [API 契约与调用示例](#16-api-契约与调用示例)
17. [V3.1 严格隔离 A–G 消融、600 DPI ImageMask 基准与 28 场景 GT 评测](#17-v31-严格隔离-ag-消融600-dpi-imagemask-基准与-28-场景-gt-评测)
18. [Linux 离线部署冻结状态、最终打包前待办与内网 T0–T4 验收命令](#18-linux-离线部署冻结状态最终打包前待办与内网-t0t4-验收命令)
19. [故障、独立审计缺陷、根因、解决方案与验证记录](#19-故障独立审计缺陷根因解决方案与验证记录)
20. [能力边界、未解决问题与后续演进路线](#20-能力边界未解决问题与后续演进路线)

---

## 1. 总体架构、重大设计决策与 V3.1 独立事实审计矩阵

`[已实现][已验证]`

IntelliDiff V3 / V3.1 文档智能升级不替换、不修改 42 个受保护核心引擎文件，而是在 `backend/app/services/document_ai/` 内建设完整的旁路精准核验分层执行链，并在 V3.1 将先前仅单独存在的能力全面接线至 `orchestrator.py` 在线执行路径：

```text
[基准文档 / 目标文档 PDF]
   ├─ L0 文档预检 & 在线模板先验 (orchestrator.py::_run_live_prescreen_and_template_prior)
   │     ├─ SHA-256 / 完整性 / 页序几何
   │     ├─ DocumentProfileStore 已批准模板检索 + C0 画像缓存
   │     └─ 伪列增广匈牙利全局匹配与模板漂移检测 (profiler.py)
   ├─ L1-A 原生确定性核验 (冻结核心 pdf_compare/* — 唯一权威裁决源)
   ├─ L1-B 确定性视觉预筛 & 600 DPI 1-bit ImageMask 低资源引擎 (visual_prescreen.py + imagemask_comparator.py + C1 缓存)
   │     ├─ ImageMask 可见语义等价验证 -> Stage 0 压缩流 SHA-256 / Stage 1 256 行分条 1-bit XOR (零 RGB 展开)
   │     ├─ XObject 安全直提判定 vs 真实可见页面渲染
   │     ├─ 刚体安全配准 (<=25px，保留配准前后差异、变换矩阵、置信度、非重叠带)
   │     └─ 双通道差异检测 (微墨迹 2px 捕获小数点/负号 + 常规阈值 + 6×8 分块精确 SHA-256 + SSIM/dHash 仅辅筛)
   ├─ Phase 2 五级语义 ROI + 七阶段可逆坐标链 (roi_renderer.py + coordinate_chain.py + C2 缓存)
   │     └─ R1~R5 语义边界吸附 / 紧凑单行数字 320 DPI 增强 / 同行水平合并 / 双侧刚体位移补偿 / 非线性 Fail-Closed
   ├─ Phase 3 统一 C0–C4 内容寻址缓存 (persistent_cache.py — 单一 SQLite WAL + 磁盘配额驱逐)
   ├─ Phase 4/5 动态路由器 + 单并发异步编排 (router_v2.py + orchestrator.py + single_flight.py)
   │     └─ L1 确定性 -> L2 PP-OCRv5 (/ocr) -> L3 PaddleOCR-VL-1.8 (/layout-parsing 异步专属) -> L5 人工复核
   └─ Phase 5 确定性证据融合 + 三维状态分离 (evidence_fusion.py + C4 缓存)
         └─ Exact Decimal 多数值逐项引擎 + 精确标识符零前导保护 + 日期防截断 + 表头单位强检 + 不可覆写 L1 差异护栏
```

### 1.1 重大架构决策
1. **零侵入冻结核心**：全部 42 个核心文件 0 字节修改，确定性 PDF 对比引擎始终保持唯一权威裁决源。
2. **零新增依赖**：复用既有离线 wheel（`pymupdf`、`opencv-python-headless`、`numpy`、`scipy`、`httpx`、Python 标准库 `sqlite3`/`decimal`），不引入 Redis/Kafka/Docker/外网依赖。
3. **单一 SQLite WAL 承载 C0–C4**：在 `evidence_cache.sqlite3` 内以 `docai_evidence_cache`（C3）+ `docai_tiered_cache`（C0/C1/C2/C4）统一治理权限、磁盘配额、SHA-256 完整性校验与版本失效。
4. **隐私零落盘与人为遮盖去业务化**：基准画像严禁持久化原始客户文本/PII/截图；人为蓝色隐私遮盖不再作为产品功能或正常保单业务特征。

### 1.2 V3.1 独立事实审计缺陷收敛矩阵（`AUD-V31-01` ~ `AUD-V31-12`）

V3.1 阶段对 V3 完整在线执行链开展了零信任代码级审计，确认并全量修复了 12 项真实缺陷：

| 缺陷编号 | 严重度 | 审计初判状态 | 根因与核心代码位置 | V3.1 修复方案与验证状态 |
|---|---|---|---|---|
| `AUD-V31-01` | **P0** | `UNWIRED` | `orchestrator.py` 未在真实 `trigger_task_document_ai` 路径接入 `visual_prescreen`、已批准 `DocumentProfileStore` 模板先验、C1/C2/C4 缓存及 `manualReviewUnits`/`visualPrescreenResults`/`docSha256` 融合回填 | 新增 `_run_live_prescreen_and_template_prior()` 贯通 L1-B/ImageMask/C0/C1/C2、透传完整上下文至 `fuse_deterministic_and_ai_evidence()`、落盘 C4 并在 `result_json["documentAi"]` 输出 `visualPrescreenSummary` / `templateMatchSummary` **`[已验证]`** |
| `AUD-V31-02` | **P0** | `DEFECTIVE` | `evidence_fusion.py` 多数值文本仅取首数、保单号/身份证号/银行账号遭数值化丢前导零、非法千分位 `1,23` 未拒、日期 `2026-01-05` 被截成 `2026`、表头单位 `元→万元` 变更盲区 | 新增 `extract_all_decimal_quantities`、`compare_exact_identifier_values`、`compare_exact_date_values`、`compare_insurance_field_value` 及表头单位/前导零单元格强检 **`[已验证]`** |
| `AUD-V31-03` | **P0** | `DEFECTIVE` | `visual_prescreen.py` `min_area_px=24` / `pixel_threshold=18` 漏检 150 DPI 单小数点/负号微墨迹，且缺少 SSIM 辅助守卫与低分辨率证据覆盖边界声明 | 新增双通道微墨迹检测（`high_contrast_threshold=28, min_micro_ink_px=2` + 常规 `pixel_threshold=12`）、辅筛 `_compute_tile_ssim`（`ssimUsedAsSoleCriterion=False`）与 `evidenceCoverageBoundary` **`[已验证]`** |
| `AUD-V31-04` | **P0** | `MISSING` | 缺乏 600 DPI 1-bit `ImageMask` 专用低资源比较器，34/48 页标准光栅条款仍强制全页 RGB 渲染 | 新建 `imagemask_comparator.py`（可见语义等价验证 → Stage 0 压缩流 SHA-256 → Stage 1 256 行 1-bit 打包 XOR → 不可证明即 Fail-Closed 回退可见渲染），实测提速 `2.28×`、峰值内存降 `95.85%` **`[已验证]`** |
| `AUD-V31-05` | **P1** | `DEFECTIVE` | `profiler.py`、HTML 报告及前端抽屉将用户人为蓝色隐私遮盖视为内建产品特征与异常识别目标 | 彻底移除蓝色遮盖产品逻辑与 UI 文案，保留通用颜色无关的不透明矢量盖字检测（`occludedTextDetected`），兼容字段恒归零，历史 27 区域单列披露 **`[已验证]`** |
| `AUD-V31-06` | **P1** | `DEFECTIVE` | `profiler.py` 匈牙利匹配缺未匹配伪列且对空标签/0 表格普通 A4 文档虚高给出 `0.70` 相似度致跨模板误配；`templateReusePotential` 未明确标注启发式 | 升级为 `(n_live, n_tpl + n_live)` 伪列增广匈牙利算法（`unmatched_floor=0.48` + 内容指纹平局打破 + 重加权页面结构相似度），显式标注 `isHeuristic=True, metricKind="HEURISTIC_STRUCTURAL_INDEX"` **`[已验证]`** |
| `AUD-V31-07` | **P1** | `UNWIRED` | `roi_renderer.py` 与 `router_v2.py` 未真实接线 `fine_numeric_boost`、`pad_px`、`allow_safe_direct_xobject`、`affine_2x3` 与 `build_comparable_roi_pair` | 全量接线至 `RenderedRegion` / `CoordinateTransformChain` 与路由规划，限定 320 DPI 增强仅作用于紧凑 `single_line` R1 数字 ROI，并新增 `same_line_horiz_gap_pt=64.0` 同行合并 **`[已验证]`** |
| `AUD-V31-08` | **P1** | `PARTIAL` | `service.py` 缓存键权重/版面/上下文指纹留空；`persistent_cache.py::put_artifact` 缺少 `max_disk_bytes` 磁盘配额驱逐 | 补齐 `model_weight_fingerprint` / `layout_model_fingerprint` / `pipeline_fingerprint` / `output_schema_version` / `extra_context_hash` 及 `put_artifact` 磁盘配额驱逐 **`[已验证]`** |
| `AUD-V31-09` | **P1** | `DEFECTIVE` | `perf_v3_benchmark.py` 单侧优化泄漏至 C/D/E 组致 E 与 F 组未隔离，且未证明 G 组模板先验的独立语义价值、缺少 600 DPI `ImageMask` 对比基准 | 增设 `single_side_enabled` 彻底隔离 E（6 次调用）与 F（5 次调用），构造合并单元格表头保护场景证明 G 组独立语义精度价值（表头保留 + 直达 L3），并新增 600 DPI `ImageMask` 基准 **`[已验证]`** |
| `AUD-V31-10` | **P1** | `DEFECTIVE` | `DocumentAiEvidenceDrawer.tsx` 缺少跨任务切换 `activeTaskIdRef` 竞态防线，且未展示视觉预筛、模板匹配与单元 ROI 坐标 | 补齐 `activeTaskIdRef` 防过期任务覆盖、替换「遮盖」为「矢量遮挡」、展示 `visualPrescreenSummary` / `templateMatchSummary` / 单元 `ROI[x0,y0,x1,y1]` **`[已验证]`** |
| `AUD-V31-11` | **P2** | `PARTIAL` | `scripts/build_civs_offline_packages.py` 质量门禁遗漏 V3/V3.1 套件，升级清单未声明 Document AI OFF 变量 | 静态审计补全 V3/V3.1 回归门禁与 `UPGRADE_MANIFEST.json` 说明（本轮冻结未重建离线包） **`[已验证·静态]`** |
| `AUD-V31-12` | **P2** | `PARTIAL` | `profile_reference_pdf.py` 输出 `blueMasks`；`collect_paddle_contract_evidence.py` 缺 T1 可选 `--probe-use-layout-false` 探针 | 替换为 `occludedText`；新增可选只读 `--probe-use-layout-false` 参数用于后续现场 T1 契约取证 **`[已验证]`** |

---

## 2. 基准文档画像 Schema 与隐私边界

`[已实现][已验证]` · 核心代码：[`backend/app/services/document_ai/profiler.py`](../backend/app/services/document_ai/profiler.py)、[`scripts/profile_reference_pdf.py`](../scripts/profile_reference_pdf.py)

- **两类基准角色**：
  - `authoritative_reference`（权威比对基准）：特定业务文档正确版本核验。
  - `template_profile_reference`（模板画像基准）：仅学习版面结构与识别路径先验，**严禁将动态保单字段值作为模板常量**。
- **三层结构化 Schema（`profileVersion = "doc-profile-v1.0"`）**：
  - **文档级（`DocumentProfile`）**：`templateId`、`templateVersion`、`baselineRole`、`productType`、`documentSha256`、`fileSizeBytes`、`pdfVersion`、`pageCount`、`pageOrderHash`、`integrityStatus`、`pageSizeDistribution`、`rotationDistribution`、`mediaCropAnomalies`、`documentTextHealthScore`、`pageCategoryDistribution`、`routeDistribution`、`fontInventorySummary`、`xobjectInventorySummary`、`vectorInventorySummary`、`tableInventorySummary`、`highRiskPages`、`redactionMaskPages`（V3.1 兼容保留且恒为 `[]`）、`resourceDifficultyProfile`、`templateReusePotential`（显式标注 `isHeuristic=True`、`metricKind="HEURISTIC_STRUCTURAL_INDEX"` 及 `formulaWeights`）、`reviewStatus`（`DRAFT | REVIEWED | APPROVED | SUPERSEDED`）。
  - **页面级（`PageProfile`）**：几何/旋转/CropBox、内容与结构双指纹、`pageCategory`（`native_healthy | native_with_stationery_bg | raster_body_native_chrome | hybrid_mixed | scanned_image | outlined_vector | anomalous_text | blank`）、公开结构标签白名单（`publicSectionTags`）、文本健康度、字体/CMap、XObject、矢量、表格、视觉信号（红章、通用不透明矢量盖字 `occludedTextCount`、未覆盖墨迹比）。
  - **区域级（`RegionProfile`）**：覆盖 13 类区域（`native_text`、`scanned_text`、`outlined_text`、`hidden_or_anomalous_text`、`simple_table`、`complex_table`、`merged_cell_table`、`cross_page_table`、`image_or_chart`、`seal_or_stamp`、`vector_graphic`、`key_business_field`、`unknown_or_unreliable`），完整记录坐标、多边形、健康度、复杂度、业务风险、推荐路径、回退路径、路由依据、适用条件与运行时复核要求。
- **本地样本隔离目录**：`reference-corpus/` 已纳入 `.gitignore` 与离线打包禁用清单 `FORBIDDEN_ARCHIVE_PATTERNS`，确保真实样本与敏感数据 0 入库、0 打包外泄。需明确：`.gitignore` 与打包排除规则仅控制仓库/归档边界，**不能单独作为「敏感数据从未外传至云端服务」的充分证明**；数据不出境与防泄密依靠本地零 PII 剖析、严禁读取/还原人为遮盖下层内容及严格本地隔离执行共同保障。

---

## 3. 基准保单样本（REF-POLICY-001）结构画像与人为蓝色遮盖事实修正

`[已实测·历史脱敏结构统计保留 · V3.1 业务口径已修正]` · 样本 SHA-256 前 16 位：`eb1839a5eaf7b32e`（8.84 MB，48 页，横版 `708.65×498.90 pt`，PDF 1.4）

### 3.1 真实三类页面构成（全 48 页）
1. **`native_with_stationery_bg`（9 页：P03–P11，核心保单信息页）**：全部文本层健康（`textHealth=1.0`，`0` 缺失 ToUnicode，`0` 非嵌入字体，`0` Type3 字体），叠加在跨页复用的 300 DPI `2953×2079 px` 信笺装饰底图 XObject 之上；含 P03 签章/红章、P07 无线框高密度数字现金价值表（`715` 字中 `552` 位数字 = `77.2%`）、P09/P10 合并单元格结构化表格。
2. **`raster_body_native_chrome`（34 页：P12–P35、P37–P46，占比 70.8%）**：仅 `8–13` 个原生页码/页眉字符 + 共享信笺底图 + **全页 600 DPI 1-bit `ImageMask`（`6066×4291 px` ≈ 2,600 万像素）光栅化标准保险条款正文**。
3. **`scanned_image`（5 页：P01、P02、P36、P47、P48）**：封面、内封、隔页与封底纯图页。

### 3.2 人为蓝色隐私遮盖区域的事实修正与统计重评（V3.1 强制修正）

> **明确事实**：`REF-POLICY-001` 中出现于 7 个页面（P01/P02/P03/P05/P07/P09/P48）的蓝色涂覆区域，是用户为防止大模型接触真实保单客户隐私信息而**人为添加的隐私保护遮盖**，并非真实生产电子保单自身的内容、版面或业务特征。V3.1 全过程严禁移除遮盖、严禁读取或恢复遮盖下方敏感文本，且不再重新解析该原始隐私样本文件。

经只读核查既有零 PII 历史画像 JSON，**上一轮全部 27 个 `MANUAL_REVIEW` 区域均为 `regionType == "redaction_mask_overlay"`（`manual_blue_redaction_mask_detected`），无一例外源于用户人为蓝色隐私遮盖，非遮盖原因导致的 `MANUAL_REVIEW` 区域为 `0` 个**：

| 路由类别 | 上一轮历史原始计数（含人为隐私遮盖，208 区域） | V3.1 剔除人为遮盖后的有效非遮盖结构计数（181 区域） | 说明与评估边界 |
|---|---:|---:|---|
| `L1_NATIVE` | 75（36.1%） | **75（41.4%）** | 健康原生文本、原生表格与无线框数字表 |
| `L1_VISUAL` | 67（32.2%） | **67（37.0%）** | 共享信笺底图、视觉图像与签章候选 |
| `L2_OCR` | 39（18.8%） | **39（21.5%）** | 34 页 600 DPI 1-bit `ImageMask` 条款正文与 5 页纯图页 |
| `L3_VL_CANDIDATE` | 0（0.0%） | **0（0.0%）** | 该样本无复杂低清扫描合并表 |
| `MANUAL_REVIEW`（正常业务） | — | **0（0.0%）** | 正常业务非遮盖区域复核候选 |
| `UNVERIFIABLE_PRIVACY_MASKED`（单列排除） | 27（13.0%，原标 `MANUAL_REVIEW`） | **27（排除出正常评价分母，保持不可验证态）** | 人为蓝色隐私遮盖，**绝不强行改标为 L1/L2/L3**，亦不计入生产人工复核率或准确率分母 |

**三项严格统计学声明**：
1. 上述**区域数量占比**不等同于页面面积覆盖率、关键业务字段覆盖率、实际核验成功率或生产环境人工复核率。
2. `templateReusePotential = 0.8527 (HIGH)` 是基于确定性结构特征加权计算的**启发式结构复用指数（`HEURISTIC_STRUCTURAL_INDEX`，`isHeuristic=True`）**，公式为 `0.45 × l1Share + 0.35 × rasterClauseShare + 0.20 × stationeryReuseRatio`（再乘以健康度系数），**绝不等同于真实生产环境的实际缓存/模板复用成功概率**。
3. V3.1 已彻底移除蓝色遮盖专项产品逻辑与 UI 文案，仅保留通用、颜色无关的 PDF「不透明矢量盖字」安全检测（`occludedTextDetected` → `hidden_or_anomalous_text`），并用合成样本独立测试。

---

## 4. 模板匹配（伪列增广匈牙利算法）、动态纠偏与独立价值证明

`[已实现][已验证]` · 核心代码：`profiler.py::match_document_to_profile`、`orchestrator.py::_run_live_prescreen_and_template_prior`

- **伪列增广全局最优匹配（V3.1 加固）**：
  - 构建 `(n_live, n_tpl + n_live)` 代价矩阵，右侧 `n_live` 列作为未匹配吸收伪列（代价恒为 `1.0 - unmatched_floor`，`unmatched_floor = 0.48`），使任何真实结构相似度低于 `0.48` 的页面自动进入 `unmatched` 而非为了数学指派强行错误配对，同时输出 `unmatchedTemplatePages`。
  - 重加权 `_page_structural_similarity`：引入页面类别一致度（`0.25`）、几何方向一致度（`0.15`）、图像/信笺覆盖率一致度（`0.15`）、字体/矢量骨架一致度（`0.15`）、公开标签 Jaccard（`0.15`，空标签仅同类别给分）与表格骨架（`0.15`，0 表仅同类别给分），并按 `page_content_fingerprint` 完全一致给予平局打破加分——彻底根除 V3 中两份无关 A4 纯文本文档仅因空标签/0 表即获 `0.70` 误配的缺陷。
- **动态漂移与防跳过红线**：
  - 每次实际比对均对基准 PDF 与目标 PDF **分别执行实时健康检查**；识别插页、删页、页序重排、几何/旋转变化、原生文本退化/光栅化（`native_text_degraded_or_rasterized`）、图像替换、CMap 异常与未知新增区域。
  - `TemplateMatchResult.visual_check_required_on_target` 恒为 `True`；任何匹配失败或漂移均自动回退通用动态路径，**模板先验导致错误跳过 = 0**。
- **模板先验独立业务价值（V3.1 G 组实证）**：
  - 当目标页因扫描/光栅化丢失原生合并表格线框、局部视觉差异仅落在表体单单元格时，无先验的 F 组仅按视觉差异框裁剪表体（遗漏表头与合并单元格列上下文，路由至普通 L2）；接入已批准基准模板先验的 G 组自动吸附至模板完整合并表格区域（`templateTableHeaderPreserved = True`），直接将结构化难点路由至 `L4_REMOTE_PADDLE_VL`（`templateDirectL3TableUnits = 2` vs F 组 `0`），在不跳过实时核验的前提下避免关键表头截断与 L2 误判。

---

## 5. L1 / L2 / L3 动态路由决策矩阵与 600 DPI 1-bit ImageMask 低资源专项

`[已实现][已验证]` · 核心代码：[`backend/app/services/document_ai/router_v2.py`](../backend/app/services/document_ai/router_v2.py)、[`backend/app/services/document_ai/imagemask_comparator.py`](../backend/app/services/document_ai/imagemask_comparator.py)

### 5.1 动态路由决策矩阵与业务/代码分层映射

> **业务分层与代码内部 `VerificationTier` 枚举严格 1:1 映射**（定义于 `router_v2.py::BUSINESS_TO_INTERNAL_TIER_MAP` / `INTERNAL_TO_BUSINESS_TIER_MAP`，消除口径歧义）：
> - `L0_CACHE` ↔ `L0_CACHE_REUSE`（内容寻址证据复用）
> - `L1_NATIVE_OR_VISUAL` ↔ `L1_DETERMINISTIC_ENGINE` / `L2_LOCAL_OCR`（零远端模型调用）
> - `L2_OCR` ↔ `L3_REMOTE_PP_OCRV5`（远端轻量 `/ocr`）
> - `L3_VL_CANDIDATE` ↔ `L4_REMOTE_PADDLE_VL`（远端复杂版面 `/layout-parsing`，仅异步）
> - `MANUAL_REVIEW` ↔ `L5_MANUAL_REVIEW`（Fail-Closed 人工复核）

| 区域 / 页面特征 | L1-B 视觉 / ImageMask 结论 | 推荐路径（业务分层） | 代码内部枚举 | 回退路径 | 约束与理由 |
|---|---|---|---|---|---|
| 健康原生文本 / 简单表格 / 原生数值 | 一致或 L1-A 已定位 | **L1 确定性引擎** | `L1_DETERMINISTIC_ENGINE` | L2 OCR | 0 外部模型调用 |
| 600 DPI 1-bit `ImageMask` 光栅条款页 | 五重可见等价 + 抽样外全分条 1-bit 一致 | **L1-B 1-bit 精确短接（0 AI）** | `L1_DETERMINISTIC_ENGINE` | 局部差异 ROI → L2 OCR | 原始 600 DPI 逐像素精确证明 |
| 600 DPI 1-bit `ImageMask` 局部像素变动 | Stage 1 1-bit XOR 定位差异 BBox（含 0.48pt 小数点） | **局部语义 ROI → L2 PP-OCRv5** | `L3_REMOTE_PP_OCRV5` | L3 VL / 人工复核 | 仅裁剪差异行上下文，不整页解析 |
| 签章（位置/颜色/尺寸/形态） | 检出红章/矢量章 | **L1 视觉核验** | `L1_DETERMINISTIC_ENGINE` | 人工复核 | 视觉色块与几何精确对比 |
| 扫描文字 / 转曲文字 / 图片内文字 / 简单表格 | 检出局部视觉差异 ROI | **L2 PP-OCRv5（`/ocr`）** | `L3_REMOTE_PP_OCRV5` | L3 VL / 人工复核 | 仅传语义 ROI，保留标签/小数点/单位 |
| 复杂合并单元格表 / 跨页续表 / 低清疑难扫描 | 结构不确定或模板吸附命中合并表 | **L3 PaddleOCR-VL-1.8（异步）** | `L4_REMOTE_PADDLE_VL` | L2 文本 + 人工复核 | 支持直达 L3，受单任务预算上限约束 |
| 矢量遮挡 / 非线性不可逆 / 档位错配 / 超预算 / 超时 | 任何未覆盖或不确定 | **人工复核（Fail-Closed）** | `L5_MANUAL_REVIEW` | — | 绝不返回完整一致 |

### 5.2 600 DPI 1-bit `ImageMask` 高精度低资源处理架构（V3.1 新增 + 最终门禁加固 `GATE-V31-01`）

针对真实保单中 34/48 页（70.8%）采用 `6066×4291`、600 DPI、1-bit `ImageMask` 叠加共享信笺底图与页眉页脚文本的结构，`imagemask_comparator.py` 实现严格 Fail-Closed 的五层处理管线：

```text
对象及绘制语义指纹
  → 可见语义等价验证（全流 q/Q 图形状态栈 + 六重门禁：页面几何/CropBox/旋转 + Form XObject/批注/透明 Group 拦截 + 图像与图层绘制 z-order 顺序一致性及背景严禁覆盖 Mask + 共享信笺背景 XObject 原始 SHA-256/CTM/ColorSpace/Decode/SMask/裁剪/ExtGState + 矢量绘图与不透明遮挡 + 全流继承填色/ExtGState/裁剪路径（含 W/W* n/f/S）与原生文本叠加逐行核对）
    ├─ 任一项无法证明等价 ──▶ FAIL-CLOSED 回退至实际可见页面 RGB 渲染（绝不伪判一致）
    └─ 全部证明等价：
         ├─ Stage 0：零解码压缩流 SHA-256（含 Filter/DecodeParms/二值 Decode/Width/Height/CTM）一致 ──▶ NATIVE_1BIT_STREAM_EXACT
         └─ Stage 1：256 行分条打包 1-bit XOR（按 /Decode 极性规范化、末字节冗余位屏蔽、跨条带边界与不足 256 行尾条带全覆盖、全程不展开 RGB/RGBA）
               ├─ 0 差异位 ──▶ NATIVE_1BIT_BITMAP_EXACT（100% 原始 600 DPI 精确证明）
               └─ 存在差异位 ──▶ NATIVE_1BIT_BITMAP_DIFF（精确反算非翻转 PDF 点坐标 BBox，直入局部 L2 语义 ROI）
```

---

## 6. 文本层健康度评估算法说明

`[已实现][已验证]` · 核心代码：`profiler.py::profile_pdf_document`、`router_v2.py::assess_side_evidence`

- 以页面与文本块为粒度综合评估：`charCount`、`\ufffd` 替换符占比、PUA 私用区字符（`\ue000-\uf8ff`）、控制字符、字体 `/ToUnicode` 缺失数、Type3 字体数、隐形文本（字号 `<=0.5pt` 或纯白字体）、重叠重复伪层文本行数、不透明矢量遮挡下层文本（`occludedTextDetected`）及极小字号（`<5pt`）占比。
- 输出连续健康分 `score ∈ [0, 1]` 与四级分类：`HEALTHY (≥0.80)`、`DEGRADED (0.45~0.80)`、`GARBLED (<0.45 或乱码率 ≥2%)`、`EMPTY_OR_SCANNED (0 字)`；结合 `raster_body_native_chrome` 规则防止「少量原生页码 + 全页 600 DPI 光栅正文」被误判为健康原生页。

---

## 7. XObject 原图安全提取与可见页面渲染规范

`[已实现][已验证]` · 核心代码：`profiler.py::_analyze_page_xobjects`、`visual_prescreen.py::extract_or_render_page_visual`、`roi_renderer.py`

- **仅当同时满足以下全部条件**，才允许 `SAFE_DIRECT_XOBJECT` 直接提取原图：
  1. 页面仅含单一有效 `xref > 0` 的全页覆盖 XObject（覆盖率 `≥96%`）；
  2. 无 `/SMask` / `/Mask` / `/ImageMask`；
  3. 页面旋转 `0°` 且 CTM 无旋转、错切、镜像翻转；
  4. 无页面边界裁切；
  5. 无任何原生文本、矢量绘图或其他图像重叠在其上。
- 其余情况强制走 `RENDERED_VISIBLE_PAGE` 渲染真实可见像素（或走经五重可见语义等价验证的 1-bit `ImageMask` 精确路径），绝不用原始 XObject 字节一致替代可见页面内容核验。

---

## 8. 多分辨率自适应渲染策略

`[已实现][已验证]` · 核心代码：`visual_prescreen.py::choose_visual_prescreen_dpi`、`roi_renderer.py::choose_adaptive_dpi`

| 用途档位 | DPI 范围 | 默认值 | 说明与门禁 |
|---|---|---|---|
| `page_match` | `96–150 DPI` | `120 DPI` | 页面候选匹配与 L0 预检 |
| `visual_prescreen` | `150–200 DPI` | `150–165 DPI` | 初步视觉预筛与分块精确 SHA-256 |
| `standard_ocr` | `200–300 DPI` | `200–240 DPI` | 常规 ROI 视觉与 OCR 核验（仅无损 PNG） |
| `fine_numeric` | `300–400 DPI` | `320 DPI` | V3.1 限定仅对紧凑 `single_line` R1 小数点/金额/否定词 ROI 自动启用（`≤48pt` 高、`≤22,000 pt²`），受 `max_image_pixels` 预算硬钳制，防止大块上下文像素膨胀 |

**红线**：`lowResSufficientForFinal` 恒为 `False`，低分辨率一致绝不直接作为最终一致性依据。

---

## 9. 安全图像配准、微墨迹小数点防线与确定性视觉短接边界

`[已实现][已验证]` · 核心代码：`visual_prescreen.py::safe_register_page_pair`、`prescreen_page_pair_visual`

- **刚体平移配准上限**：基于倒置墨迹相位相关（`cv2.phaseCorrelate`）仅允许 `≤ 25 px` 的受限刚体平移（禁止透视/非刚性形变擦除真实差异）；仅当配准后差异比显著下降（`< 0.85 × pre`）才采用。
- **7 项配准审计证据完整保留**：配准前差异比/框、配准后差异比/框、2×3 变换矩阵、配准置信度、原始像素与点偏移量、有效重叠区、非重叠未覆盖带（`nonOverlapRegionsPdf` 显式纳入未核验区域）。即使配准后残差降低，若存在有效位移或非重叠带，仍拒绝静默短接。
- **双通道微墨迹与低对比度检测（V3.1 + 最终门禁 `GATE-V31-02`）**：
  - 常规通道：`pixel_threshold = 8`、`min_area_px = 6`（捕捉低对比度细小浅灰文字、彩色细线、底纹及透明度变化）；
  - 高对比度微墨迹通道：`high_contrast_threshold = 20`、`min_micro_ink_px = 1`（即使仅 1 像素级小数点 `.`、负号 `-` 或极细笔画改动亦绝不被膨胀/面积阈值丢弃）。
- **低分辨率零独立短接门禁与自动 240 DPI 复核（`GATE-V31-02`）**：
  - 当 `< 200 DPI` 渲染图像像素 SHA-256 碰巧一致（可能因低 DPI 采样丢失极细小数点或笔画）且非 `SAFE_DIRECT_XOBJECT` 原图直提时，自动以 `confirm_low_res_match_dpi = 240` 执行单次高分辨率复核确认；若复核仍一致才标记 `HIGH_RES_RENDER_PIXEL_EXACT`，若未达 `≥ 200 DPI` 则保持 `LOW_RES_RENDER_PIXEL_EXACT_PRESCREEN_ONLY` 且 `ai_escalation_needed = True`，**`router_v2.py` 严禁仅凭低分辨率一致短接跳过核验**。
  - **隐藏文本 / 图文冲突守卫**：即使两侧文本层均判定 `is_clean_native` 且 L1-A 文本比对报告 0 差异，只要 L1-B 视觉预筛检出可见像素差异或配准非重叠带，`router_v2.py` 强制升级视觉核验而不静默跳过。
  - dHash 与分块 SSIM（`_compute_tile_ssim`）均显式标记 `dhashUsedAsSoleCriterion = False`、`ssimUsedAsSoleCriterion = False`，**绝不作为关键保险字段一致性的唯一判据**。

---

## 10. 五级语义 ROI 构建、同类行合并与双侧漂移补偿

`[已实现][已验证]` · 核心代码：[`backend/app/services/document_ai/roi_renderer.py`](../backend/app/services/document_ai/roi_renderer.py)、[`backend/app/services/document_ai/router_v2.py`](../backend/app/services/document_ai/router_v2.py)

- **五级 ROI 枚举（`RoiLevel`）**：
  - `R1_CHAR_NUM`：完整字符组/数字/金额/小数点/单位（紧凑单行触发 320 DPI `fine_numeric_boost`）
  - `R2_LINE_FIELD`：完整文本行与业务 KV 字段（左扩标签、右扩单位/符号、上下扩折行）
  - `R3_PARAGRAPH_ROW`：段落/表格行列与单元格组
  - `R4_FULL_TABLE_BLOCK`：完整表格或语义结构块（吸附完整表头与行列边界）
  - `R5_FULL_PAGE_CROSS`：整页及跨页续表上下文（`cannot_safely_crop=True`）
- **去重、同行水平合并与无重复注入（V3.1 优化）**：
  - `_boxes_should_merge` 增加同行水平带合并（垂直重叠 `≥55%` 且水平间距 `≤64pt`），防止同行相邻数值/标签被拆成多个重叠 ROI；
  - 确定性 `diffs[]` 已给出明确锚定坐标时不再盲目叠插重复的视觉框（保留纯图/未锚定页与 `NATIVE_1BIT_*` 差异框注入）；
  - 接线 `build_comparable_roi_pair`：双端 ROI 按实测刚体位移同步语义范围，不强行用固定几何坐标掩盖目标侧真实漂移；
  - 接线 `pad_px` 留白与 `allow_safe_direct_xobject` 安全直裁参数至 `RenderedRegion` 与 `CoordinateTransformChain`。

---

## 11. 七阶段完整坐标变换与可逆映射规范

`[已实现][已验证]` · 核心代码：[`backend/app/services/document_ai/coordinate_chain.py`](../backend/app/services/document_ai/coordinate_chain.py)

完整变换链：`pdf_raw(MediaBox)` → `pdf_visual(CropBox + 0°/90°/180°/270° 旋转)` → `image_px(scale + XObject CTM)` → `registered_px(rigid affine 2×3)` → `roi_crop_px` → `pad_resize(model_input)` → `model_output` → 逆映射回 `visualPdfBbox` 与 `rawPdfBbox`（同时支持 bbox 与多边形）。

- **PyMuPDF 几何等价实测**：0°/90°/180°/270° + 非零 CropBox `(20, 30, 560, 750)` 与 PyMuPDF `derotation_matrix` 误差 `0.00 pt`；含留白 + 模型缩放 + 刚体仿射全组合往返误差 `< 0.05 pt`。
- **非线性形变 Fail-Closed**：当 `non_linear_transform_applied=True` 时，`is_reversible=False`、`mappingStatus="UNREVERSIBLE_NONLINEAR_TRANSFORM"`，逆映射返回显式失败状态并转人工复核，**绝不伪造精确 PDF 坐标**。

---

## 12. 统一多级内容寻址缓存（C0–C4）、版本指纹与磁盘配额治理

`[已实现][已验证]` · 核心代码：[`backend/app/services/document_ai/persistent_cache.py`](../backend/app/services/document_ai/persistent_cache.py)、[`backend/app/services/document_ai/service.py`](../backend/app/services/document_ai/service.py)

单一 SQLite WAL 存储（`evidence_cache.sqlite3`，目录 `0700`、DB/`-wal`/`-shm` 权限 `0600`）+ 进程内 L1 LRU，统一覆盖：
- **`C0_DOC_PROFILE`**：脱敏文档结构画像缓存（已接入在线 `orchestrator.py` 与 `GET /tasks/{id}/profile`）
- **`C1_PAGE_EXTRACT`**：页面视觉预筛与 `ImageMask` 结果指纹缓存（已接入在线 `orchestrator.py`）
- **`C2_REGION_ROI`**：区域内容与 ROI 规划缓存（已接入在线 `orchestrator.py`）
- **`C3_MODEL_INFERENCE`**：模型推理结果缓存（`docai_evidence_cache`，ROI 局部坐标中性存储，命中时按当前文档独立逆映射；V3.1 完整填充原始输入 SHA-256、规范化像素 SHA-256、输入尺寸、颜色空间、provider/profile、模型版本与 `model_weight_fingerprint`、`layout_model_fingerprint`、`pipeline_fingerprint`、预处理/渲染/`output_schema_version`、任务类型、参数哈希、`extra_context_hash` 及机构命名空间 `namespace`）
- **`C4_COMPARE_EVIDENCE`**：融合比对证据关联缓存（已接入在线 `orchestrator.py`，按 `docSha256Old`/`docSha256New` 与 `org_scope` 严格隔离）

**一致性、磁盘配额与安全治理**：`BEGIN IMMEDIATE` 原子写、全读取 SHA-256 完整性校验、损坏自动隔离并降级 miss、拒绝缓存失败/空/部分输出、V3.1 为 `put_artifact()` 补齐 `max_disk_bytes` 磁盘配额 LRU 驱逐、启动期清过期与旧 Schema 行 + `PRAGMA wal_checkpoint(TRUNCATE)`、跨机构 `org_scope` 严格隔离、跨进程 Single-Flight 合并。

---

## 13. 异步任务编排、五类超时治理与 4C8G 硬件适配

`[已实现][已验证·内网实机资源待验证 DEFERRED]` · 核心代码：`orchestrator.py`、`config.py`、`state_store.py`、`single_flight.py`、`paddle_client.py`

- **4C8G 纯 CPU 保护默认值**：L3 VL 强制异步（`vl_allowed_in_sync=False`）、最大并发硬钳制 `1`（`>1` 自动降级告警）、禁止双模型驻留与自动切换远端 profile、批量任务默认禁用（`batch_allowed=False`）、路由器按模型档位亲和分组避免逐 ROI 切换。
- **V3.1 新增细粒度治理开关（全部受 `DOCUMENT_AI_ENABLED=false` 与 `DOCUMENT_AI_PERF_OPT_ENABLED` 约束，无重复冲突键）**：`visual_prescreen_enabled=True`、`profile_prior_enabled=True`、`model_weight_fingerprint=""`、`layout_model_fingerprint=""`。
- **五类超时显式分离（`job.timeoutTaxonomy`）**：`queueTimeoutSeconds`、`connectTimeoutSeconds`、`requestReadTimeoutSeconds`、`serverExecutionCeilingSeconds`、`e2eTaskDeadlineSeconds`；客户端超时保持 `remoteBusyUncertain=True` Fail-Closed 不盲重试，仅管理员核实模型机空闲后经审计接口 `POST /remote-busy/ack-idle` 解除。

---

## 14. 确定性证据融合与三维状态分离门禁

`[已实现][已验证]` · 核心代码：[`backend/app/services/document_ai/evidence_fusion.py`](../backend/app/services/document_ai/evidence_fusion.py)、[`backend/app/services/document_ai/orchestrator.py`](../backend/app/services/document_ai/orchestrator.py)

- **统一辅助证据模型（`AuxiliaryEvidenceRecord`）**：记录文档/页面指纹、区域 ID、PDF 坐标、原始与归一化输出、来源、模型/配置指纹、生成时间、路由理由、ROI 坐标链、缓存状态、覆盖范围、冲突状态与人工复核状态。
- **三维独立状态（严禁合并为单布尔值）**：
  1. `hasActualDifference`（是否发现实际差异）
  2. `verificationCoverageComplete`（是否完成全部必要范围核验）
  3. `aiAuxiliaryEvidenceStatus`（`NOT_REQUIRED | AVAILABLE_AGREED | AVAILABLE_CONFLICTED | PARTIAL_DEGRADED | UNAVAILABLE_TIMEOUT`）
- **7 条铁律全部代码强制断言并在在线 `orchestrator.py` 贯通**：`l1DiffOverriddenByAi=False`、`authoritativeVerdictMutated=False`；AI 文本一致但视觉有差（`visualPrescreenResults` 真实传入）→ `VISUAL_VS_AI_TEXT` 转 `NEEDS_REVIEW`；存在未核验区（`manualReviewUnits` 真实传入）或超时 → 禁止 `CONSISTENT`；已确认差异且覆盖不全 → `INCONSISTENT_PARTIAL_COVERAGE` 同时保留两项事实。

---

## 15. 金融保险 18 项关键字段精确核验规则（V3.1 全面加固）

`[已实现][已验证]` · 核心代码：`evidence_fusion.py`（`INSURANCE_CRITICAL_FIELD_RULES`、`extract_all_decimal_quantities`、`compare_exact_identifier_values`、`compare_exact_date_values`、`compare_insurance_field_value`、`compare_exact_decimal_values`、`compare_negation_polarity`、`compare_table_row_col_alignment`）

全覆盖 18 项关键字段：保单号、投保人/被保险人姓名、身份证号、保费、保险金额、现金价值、利率、百分比、年龄、日期、保单年度、缴费期限、保险期间、保障责任、免责条款、否定词、小数点/正负号/单位、表格行列关联。

**V3.1 五项核心精确度加固**：
1. **精确标识符保护（`compare_exact_identifier_values`）**：保单号（`PolicyNo`）、身份证号（`IDNumber`）、银行账号（`AppntBankAccNo`）等标识字段**严禁使用普通数值归一化**，完整保留前导零（如 `000123456` ≠ `123456`）与校验位（如末位 `X`）。
2. **多数值逐项比较（`extract_all_decimal_quantities`）**：当一段文本含多个金额/利率/期限数值时（如 `保费 10,000.00 元，保额 100,000.00 元` vs `保费 10,000.00 元，保额 100,000.01 元`），逐一提取并 1:1 精确比对全部 `Decimal` 数值，杜绝仅比较首个数字而漏检后续数值差异。
3. **非法千分位歧义拦截**：严格验证标准 3 位逗号分组，拒绝将畸形串 `1,23` 或 `1,2345` 误清洗为普通整数/小数，进入显式 Fail-Closed 差异/复核。
4. **日历日期独立规范化（`compare_exact_date_values`）**：防止 `2026-01-05` 被正则误抽取为首整数 `2026` 导致日期比较退化为年份比较，支持 `YYYY-MM-DD` / `YYYY/MM/DD` / `YYYY年M月D日` 精确三元组比对。
5. **表头单位强检与表格前导零保护（`compare_table_row_col_alignment`）**：检测表头单位变更（如 `现金价值（元）` → `现金价值（万元）`）即使表体数字相同仍强制报 `HEADER_UNIT_MISMATCH`；表格单元格含前导零编号时禁止数值等价洗白。

---

## 16. API 契约与调用示例

`[已实现][已验证]` · OpenAPI v1 路由总数：`124`（含 5 条文档画像路由，全部纳入 4 角色 RBAC/CSRF 与 `openapi_v1_contract.json`）：

| 方法与路径 | RBAC 角色 | 说明 |
|---|---|---|
| `GET /api/v1/document-ai/profiles` | `AUDITOR_PLUS` | 列出已归档脱敏基准文档画像（零 PII） |
| `GET /api/v1/document-ai/profiles/{template_id}?version=1.0.0` | `AUDITOR_PLUS` | 获取指定基准画像完整页面与区域路由矩阵 |
| `POST /api/v1/document-ai/profiles/from-task/{task_id}` | `REVIEWER_PLUS` | 基于已有对比任务生成并保存脱敏基准画像（写审计日志） |
| `PATCH /api/v1/document-ai/profiles/{template_id}/review` | `REVIEWER_PLUS` | 人工审核/批准画像及可选区域路由修订（写审计日志） |
| `GET /api/v1/document-ai/tasks/{task_id}/profile?side=old\|new` | `ALL_ROLES` | 只读获取任务文档画像（走 C0 内容寻址缓存，零外部 AI 调用） |

```bash
# 本地零 PII 剖析任意基准保单并生成可视化线框路由报告
backend/.venv/bin/python scripts/profile_reference_pdf.py \
  --pdf /path/to/desensitized_policy.pdf \
  --role template_profile_reference \
  --template-id REF-POLICY-001 \
  --out-json reference-corpus/profiles/ref_policy_001.profile.json \
  --out-html reference-corpus/reports/ref_policy_001_route_report.html \
  --compact-stdout
```

---

## 17. V3.1 严格隔离 A–G 消融、600 DPI ImageMask 基准与 28 场景 GT 评测

`[已验证 · executionMode=SIMULATED_MOCK, isRealModelEvidence=false]` · 执行命令：`backend/.venv/bin/python scripts/benchmark_document_ai_v3.py --profile lightweight`

### 17.1 V3.1 严格隔离 A–G 七组消融实测结果（5 场景 × 2 轮：Pass 1 冷缓存 + Pass 2 热缓存）

> V3.1 修复了上一轮单侧优化泄漏至 C/D/E 组导致 E/F 无区分、以及 G 组未验证语义精度独立贡献的问题。

| 实验组 | 冷轮调用 | 热轮调用 | 2 轮总调用 | C3 缓存命中 | C0 画像命中 | ImageMask / 视觉短接 | 发送总像素 | 合并表表头保留 | 模板直达 L3 表单元 | 权威裁决不可变 |
|---|---:|---:|---:|---:|---:|---:|---:|:---:|---:|---|
| **Baseline A**（确定性 OFF） | 0 | 0 | **0** | 0 | 0 | 0 / 0 | 0 | — | 0 | 100% 不变 |
| **Baseline B**（整页双侧冷启动） | 10 | 10 | **20** | 0 | 0 | 0 / 0 | 40,963,520 | — | 0 | 100% 不变 |
| **Candidate C**（+ L1-B 视觉预筛 & 1-bit ImageMask） | 8 | 8 | **16（-20.0%）** | 0 | 0 | **2 / 2** | 34,819,200（-15.0%） | False | 0 | 100% 不变 |
| **Candidate D**（+ 五级语义 ROI，双侧冷） | 8 | 8 | **16（-20.0%）** | 0 | 0 | 2 / 2 | 26,508,720（-35.3%，较 C -23.9%） | False | 0 | 100% 不变 |
| **Candidate E**（+ 统一 C0–C4 缓存，双侧） | 6 | **0** | **6（-70.0%，较 D -62.5%）** | **10** | 0 | 2 / 2 | 8,901,960（-78.3%，较 D -66.4%） | False | 0 | 100% 不变 |
| **Candidate F**（+ 单侧路由与 Single-Flight） | 5 | **0** | **5（-75.0%，较 E -16.7%）** | 7 | 0 | 2 / 2 | **6,725,760（-83.6%，较 E -24.4%）** | False | 0 | 100% 不变 |
| **Candidate G**（+ 基准文档画像先验与漂移守卫） | 5 | **0** | **5（-75.0%）** | 7 | **2** | 2 / 2 | 8,353,958（-79.6%，主动扩表头） | **True** | **2** | 100% 不变 |

> **关键发现与诚实声明**：
> 1. **G 组独立语义精度价值**：相对 F 组，G 组刻意将合并单元格表差异 ROI 扩展以囊括完整表头（`6.73M → 8.35M px`）并直接路由至 `L4_REMOTE_PADDLE_VL`（`2` 单元 vs F 组 `0`），证明模板先验的核心价值在于**复杂结构上下文保真与精准直达 L3**，而非盲目压减像素导致表头截断。
> 2. **不可获得指标声明**：`visualTokens`、`outputTokens`、真实 Paddle VLM/OCR 推理耗时、真实模型机 cgroup 内存峰值与 Swap 速率在本地 `SIMULATED_MOCK` 模式下均为 `null`（不可获得），**严禁由像素降幅直接推算真实 VLM 推理加速比**。

### 17.2 600 DPI `6066×4291` 1-Bit `ImageMask` 低资源专项实测（独立子进程 OS 进程 RSS 与 Python `tracemalloc` 分别披露）

> **内存口径诚实声明（Section VII）**：Python `tracemalloc` 仅统计 Python 堆分配，无法观测 MuPDF (`libmupdf`) 与 OpenCV 等原生 C/C++ 扩展内存。下表在一致 600 DPI `6066×4291` 合成样本（含 `4×4px = 0.48pt` 单小数点变动）上，对 5 种路径分别执行 **3 次全新隔离 Python 子进程**，同时采集 `tracemalloc` 峰值与操作系统进程级 `PeakWorkingSetSize`（OS Peak RSS / ΔPeak RSS，中位数）：

| 对比路径（每项 3 次独立子进程中位数） | 本地耗时 | Python `tracemalloc` 峰值 | 进程基线 Pre-RSS | **OS 进程 Peak RSS** | **OS ΔPeak RSS（含原生 C 扩展）** | `4×4px` 小数点检出 | 证据覆盖边界 |
|---|---:|---:|---:|---:|---:|:---:|---|
| **ImageMask Stage 0（相同流零解码 SHA-256）** | **391 ms** | **0.06 MB** | 93.61 MB | **147.61 MB** | **+53.97 MB** | N/A（相同） | `NATIVE_1BIT_FULL_RES_EXACT` |
| **ImageMask Stage 1（256 行分条 1-bit XOR）** | **469 ms** | **9.74 MB** | 93.80 MB | **157.84 MB** | **+64.08 MB** | **100%（1 精确 BBox）** | `NATIVE_1BIT_FULL_RES_EXACT` |
| **ImageMask 门禁不通过 → 150 DPI 可见渲染回退（变色）** | 1,109 ms | 32.28 MB | 93.69 MB | 293.41 MB | +199.77 MB | 回退检出（3 框） | `LOCALIZED_VISUAL_DIFF` |
| 150 DPI 常规 RGB 视觉预筛基线 | 687 ms | 32.26 MB | 93.50 MB | 243.44 MB | +149.84 MB | 检出 | `LOCALIZED_VISUAL_DIFF` |
| 600 DPI 整页 RGB 渲染基线 | 1,063 ms | 234.22 MB | 93.68 MB | **522.47 MB** | **+428.77 MB** | 检出（25 px） | 全页 600 DPI RGB |

- **严格分层收益结论（vs 600 DPI 整页 RGB 渲染基线）**：
  - Stage 1 1-bit 打包 XOR：本地耗时提速 **`2.27×`**（`469 ms` vs `1,063 ms`）；**Python `tracemalloc` 峰值降 `95.84%`**（`9.74 MB` vs `234.22 MB`）；**OS 进程 Peak RSS 降 `69.79%`**（`157.84 MB` vs `522.47 MB`）；**OS 增量 ΔPeak RSS（含原生 C 扩展）降 `85.05%`**（`+64.08 MB` vs `+428.77 MB`，单页净省约 `365 MB` 物理内存）。
  - 严禁将 Python `tracemalloc` 的 `95.84%` 直接表述为服务器总体内存降幅；真实 Linux cgroup 峰值与模型机 Swap 仍为 `DEFERRED`（`null`）。
  - 回退代价透明披露：当页面触发可见语义不等价回退（如 Mask 改用红墨绘制）时，较直接 150 DPI RGB 多耗约 `422 ms` 与 `+50 MB` OS Peak RSS，换取 100% Fail-Closed 安全保证。

### 17.3 28 场景独立合成 Ground Truth 评测（Dev / Holdout 严格隔离）

核心测试套件：[`backend/tests/test_document_ai_v31_audit_and_optimizations.py`](../backend/tests/test_document_ai_v31_audit_and_optimizations.py)（全部 28 个覆盖 L1 / L2 / L3 候选 / 人工复核与异常恢复的合成业务场景，排除人为隐私遮盖干扰，明确划分 **Dev 12 场景** 与 **Holdout 16 场景**）：

| 统计指标 | 全部 28 场景 | Dev 集（12 场景） | 独立 Holdout 集（16 场景） | 适用口径边界 |
|---|---:|---:|---:|---|
| 差异召回率（Recall） | **1.000** | **1.000** | **1.000** | 仅限该 28 场景合成 GT 集 |
| 差异精确率（Precision） | **1.000** | **1.000** | **1.000** | 仅限该 28 场景合成 GT 集 |
| 误报率 / 漏报率（FPR / FNR） | **0.000 / 0.000** | **0.000 / 0.000** | **0.000 / 0.000** | 仅限该 28 场景合成 GT 集 |
| 关键金融字段差异检出率 | **1.000** | **1.000** | **1.000** | 金额/小数点/符号/前导零/否定词/表头单位 |
| 路由正确率 / 漏路由 / 过度路由 | **1.000 / 0.000 / 0.000** | **1.000 / 0.000 / 0.000** | **1.000 / 0.000 / 0.000** | L1 / L2 / L3 候选 / 人工复核分层覆盖 |
| 7 阶段坐标往返映射准确率 | **1.000** | — | — | 0/90/180/270° + 非零 CropBox 误差 `<0.05pt` |

> **诚实边界**：上述 `1.000` 仅指明确建立的 28 场景独立合成 Ground Truth 集，**严禁外推为全部真实生产保险文档 100% 准确**；真实业务精度须在公司授权内网经 30–50 对脱敏真实保单双盲人工 GT 验收（T3）。

---

## 18. Linux 离线部署冻结状态、最终打包前待办与内网 T0–T4 验收命令

`[OFFLINE_PACKAGE_BUILD = DEFERRED_BY_OWNER · 内网实机验收 DEFERRED]`

### 18.1 历史离线包状态与当前冻结纪律
- **当前 HEAD 离线打包状态**：`OFFLINE_PACKAGE_BUILD = DEFERRED_BY_OWNER`（本轮 V3.1 严格冻结不构建任何全量/增量离线压缩包，不重写 wheelhouse）。
- **历史离线包（原样保留，0 修改）**：位于 `dist-offline/docai-v3-rc/`、基于历史提交 `8c59198` 构建的离线包现明确标注为 **`HISTORICAL_ARTIFACT` / `NOT_CURRENT_HEAD`**：
  - `idiff-1.0.0-linux-x86_64-offline-full.tar.gz`（534,043,747 B）：`21BE301BDDBA0670186CCFADDB0663F58DD4079D15D9F1CE334D1444A0B4B704`
  - `idiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz`（66,446,910 B）：`815969006A3C2F4FEE3228B5D6F967813CD5F0A49712BCC2AE5976271A731C24`
- **依赖与 ABI 静态审计结论**：V3.1 保持 **0 新增 Python wheel、0 新增 npm 依赖、0 新增系统 RPM、0 新增 DB DDL**；与海光 x86_64 / 银河麒麟 V10 既有离线 wheelhouse 完全兼容。

### 18.2 后续获批统一构建最终离线包前的待办清单（`[待最终离线打包]`）
1. 完成全部研发迭代与审计收口，确认工作区干净（`dirty=false`）且 42 个核心保护文件零变更；
2. 审核合并 Draft PR #9 与 Draft PR #10（由项目负责人决定合并顺序与发布分支）；
3. 执行 `scripts/build_civs_offline_packages.py`（已内置 V3/V3.1 回归门禁、`reference-corpus` 禁打校验与 OFF 环境变量说明），生成全新全量/增量包与 SHA-256 清单；
4. 在脱离源码仓库的独立目录执行离线解包与 `offline-verify.sh --enforce-docai-off` 校验。

### 18.3 内网现场验收分阶段工具与命令（`T0 ~ T4`，`[待内网验收 DEFERRED]`）

> **主机职责严格分离**：`T0-Model` 与资源采样在 **Paddle 模型服务器**执行；`T0-App`、`T1`、`T2`、`T3`、`T4` 跨机调用在 **IntelliDiff 应用服务器**执行。零推理只读取证与显式授权推理探测严格分步执行。

1. **T0（环境与版本取证）**：
   - **Paddle 模型服务器**：执行 `python3 collect_paddle_contract_evidence.py --host-only --port <实测端口> --out /tmp/paddle_host_t0.json` 与 `bash profile_paddle_cpu_bottleneck.sh --out /tmp/paddle_idle_t0.txt`，核验 OS/内核/4C8G cgroup/Swap/运行档位。
   - **IntelliDiff 应用服务器**：执行 `./deploy/offline-verify.sh http://127.0.0.1:<APP_PORT>` 核验全源 OFF 与基础接口健康。
2. **T1（真实模型接口契约取证 — 严格区分零推理只读 vs 显式授权推理）**：
   - **T1-A（零推理只读取证 — 在 IntelliDiff 应用服务器执行，0 次模型推理）**：
     ```bash
     backend/.venv/bin/python scripts/collect_paddle_contract_evidence.py \
       --base-url http://<APPROVED_MODEL_HOST>:<PORT> \
       --allowed-hosts <APPROVED_MODEL_HOST> \
       --out /tmp/paddle_contract_t1a_readonly.json
     ```
   - **T1-B（可选·显式授权单次脱敏样本 `/layout-parsing` 参数探测 — 仅当模型机空闲且处于 `vl` 档位时由人工显式启用，脚本已强制 Fail-Closed 禁止将其混入零推理流程）**：
     ```bash
     backend/.venv/bin/python scripts/collect_paddle_contract_evidence.py \
       --base-url http://<APPROVED_MODEL_HOST>:<PORT> \
       --allowed-hosts <APPROVED_MODEL_HOST> \
       --with-sample-inference \
       --sample-image /path/to/sanitized_non_pii_sample.png \
       --inference-route /layout-parsing \
       --inference-timeout 1800 \
       --probe-use-layout-false \
       --out /tmp/paddle_contract_t1b_vl_probe.json
     ```
   详见 [`docs/PADDLEOCR_VL_INTRANET_FIELD_RUNBOOK.md`](PADDLEOCR_VL_INTRANET_FIELD_RUNBOOK.md)。
3. **T2（真实推理性能分层实测 — 在 IntelliDiff 应用服务器执行，同步在模型机运行 `profile_paddle_cpu_bottleneck.sh`）**：执行 `scripts/verify_document_ai_intranet.py`（必须先 `--dry-run` 预览调用次数并绑定共享 `--state-file`，分步执行 `health` → `ocr-smoke` → `vl-single` → `roi-compare` → `cache-lifecycle`，遇超时或 `remoteBusyUncertain` 自动停机不盲重提），真实采集冷/热推理耗时、视觉/输出 Token、cgroup 内存峰值与 Swap 速率。详见 [`docs/DOCUMENT_AI_V2_AUDIT_AND_INTRANET_ACCEPTANCE.md`](DOCUMENT_AI_V2_AUDIT_AND_INTRANET_ACCEPTANCE.md)。
4. **T3（30–50 对脱敏保单真实业务精度双盲验证）**：在公司授权内网使用 `scripts/profile_reference_pdf.py` 生成零 PII 基准画像，并对照双人盲标人工 GT 统计召回率、精确率、人工复核率与模板漂移检出率（注：`scripts/benchmark_document_ai_v3.py` 属本地模拟研究脚本，不进入正式离线运行包）。
5. **T4（Shadow 灰度验收）**：前置门禁全绿并获授权后，以 `DOCUMENT_AI_MODE=shadow`（权威裁决 100% 不变）验证端到端稳定性，并在隔离测试 MySQL 8.0 上运行 `scripts/verify_intranet_linux_mysql.py`。

---

## 19. 故障、独立审计缺陷、根因、解决方案与验证记录

- **V3 阶段实测 5 项工程故障**：沉淀于 [`ENGINEERING_KNOWLEDGE.md`](../ENGINEERING_KNOWLEDGE.md) `EK-AI-09`（`TEXT_PRESERVE_IMAGES` 210× 提速、共享信笺底图分类、稀疏白底页对比度、全局匈牙利匹配、无框 `coreChecks` 视觉 ROI 优先级）。
- **V3.1 独立事实审计 12 项缺陷（`AUD-V31-01` ~ `AUD-V31-12`）与接线回归 4 项根因**：同步沉淀于 [`ENGINEERING_KNOWLEDGE.md`](../ENGINEERING_KNOWLEDGE.md) `EK-AI-10`（含在线执行链未接线、多数值/前导零/日期/表头单位 Decimal 漏检、150 DPI 小数点微墨迹漏检、600 DPI 1-bit `ImageMask` 分条打包 XOR、V2 旋转页视觉框重复注入、320 DPI 盲目加码大上下文致像素膨胀、以及空标签/0 表 0.70 相似度虚高误配）。

---

## 20. 能力边界、未解决问题与后续演进路线

- **当前明确停靠的门禁（`DEFERRED` / `BLOCKED`）**：
  1. `API_CONTRACT_VERIFIED = BLOCKED`：尚未连入公司内网真实模型机获取真实 `/health`、`/openapi.json`、`/ocr`、`/layout-parsing` 及 `useLayoutDetection=false` 响应契约。
  2. `OFFLINE_PACKAGE_BUILD = DEFERRED_BY_OWNER`：等待全部开发与审计收口后由项目负责人授权统一打包。
  3. 真实 4C8G 纯 CPU 银河麒麟 V10 推理耗时、视觉/输出 Token、cgroup/Swap 实测、30–50 对脱敏真保单双盲 GT 验收（T2/T3）与 MySQL 8.0 双副本并发长稳验证（T4）均保持 `DEFERRED`，`PRODUCTION_READY = NO`。
- **未来研究方向（`[未来研究]`）**：
  - PaddleOCR-VL-1.8 纯 CPU 推理算子级 Profiling 与 C++/量化导出独立研究；
  - 结合真实内网 `RECORDED_REPLAY` 语料进一步校准动态路由耗时区间与超长跨页现金价值表结构化解析。

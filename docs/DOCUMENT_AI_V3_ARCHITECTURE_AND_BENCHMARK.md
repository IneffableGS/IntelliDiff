# IntelliDiff 基准文档画像、确定性双轨核验、语义 ROI、多级证据复用与异步文档智能 V3 权威技术手册

> **版本与分支**：`feat/docai-v3-profiler-precision-verification`（严格基于 `fix/docai-audit-remediation` `f3a72b7` / `main` `eb2adea` 衍生；不合并 `main`，保持 Draft PR #9 独立清晰）  
> **受保护核心零侵入核验**：`backend/app/services/pdf_compare/*`（33 文件）、`backend/app/services/execution_governance.py`（1 文件）、`backend/tests/ground_truth/baseline/*`（8 文件）共计 **42 个受保护核心文件 0 字节修改**。  
> **默认安全边界**：`DOCUMENT_AI_ENABLED=false`、`DOCUMENT_AI_MODE=off`、`DOCUMENT_AI_BATCH_ALLOWED=false`、`DOCUMENT_AI_VL_ALLOWED_IN_SYNC=false`、`DOCUMENT_AI_MAX_CONCURRENCY=1`；0 新增数据库表/DDL；0 新增第三方 Python/npm/RPM 依赖。  
> **验证状态诚实声明**：本地离线工程、算法机制、权限安全与 42 项核心零侵入全部 **`[已实现]` / `[已测试]`**；真实公司内网模型服务端契约、真实推理耗时、真实业务准确率与麒麟 V10 实机资源指标保持 **`[待内网实机验证 DEFERRED]`**，`PRODUCTION_READY = NO`。

---

## 目录

1. [总体架构与重大设计决策](#1-总体架构与重大设计决策)
2. [基准文档画像 Schema 与隐私边界](#2-基准文档画像-schema-与隐私边界)
3. [真实基准保单样本（REF-POLICY-001）脱敏结构画像与架构修正](#3-真实基准保单样本ref-policy-001脱敏结构画像与架构修正)
4. [模板匹配、动态纠偏与路由规范](#4-模板匹配动态纠偏与路由规范)
5. [L1 / L2 / L3 动态路由决策矩阵](#5-l1--l2--l3-动态路由决策矩阵)
6. [文本层健康度评估算法说明](#6-文本层健康度评估算法说明)
7. [XObject 原图安全提取与可见页面渲染规范](#7-xobject-原图安全提取与可见页面渲染规范)
8. [多分辨率自适应渲染策略](#8-多分辨率自适应渲染策略)
9. [安全图像配准与确定性视觉差异规则](#9-安全图像配准与确定性视觉差异规则)
10. [五级语义 ROI 构建与边界补齐算法](#10-五级语义-roi-构建与边界补齐算法)
11. [七阶段完整坐标变换与可逆映射规范](#11-七阶段完整坐标变换与可逆映射规范)
12. [统一多级内容寻址缓存（C0–C4）与版本指纹规范](#12-统一多级内容寻址缓存c0c4与版本指纹规范)
13. [异步任务编排、五类超时治理与 4C8G 硬件适配](#13-异步任务编排五类超时治理与-4c8g-硬件适配)
14. [确定性证据融合与三维状态分离门禁](#14-确定性证据融合与三维状态分离门禁)
15. [金融保险 18 项关键字段精确核验规则](#15-金融保险-18-项关键字段精确核验规则)
16. [API 契约与调用示例](#16-api-契约与调用示例)
17. [A–G 受控对照实验、精准推理输入对比与硬性门禁](#17-ag-受控对照实验精准推理输入对比与硬性门禁)
18. [Linux 完全离线部署、打包校验与内网实机验收命令](#18-linux-完全离线部署打包校验与内网实机验收命令)
19. [故障、根因、解决方案与验证记录](#19-故障根因解决方案与验证记录)
20. [能力边界、未解决问题与后续演进路线](#20-能力边界未解决问题与后续演进路线)

---

## 1. 总体架构与重大设计决策

`[已实现][已测试]`

IntelliDiff V3 文档智能升级不替换、不修改冻结核心比对引擎，而是在 `backend/app/services/document_ai/` 内建设完整的旁路精准核验分层链路：

```text
[基准文档 / 目标文档 PDF]
   ├─ L0 文档预检 (visual_prescreen.py::run_l0_document_preflight)
   │     └─ SHA-256 / 完整性 / 页序几何 / 模板匹配与漂移检测 (profiler.py) / C0 画像缓存
   ├─ L1-A 原生确定性核验 (冻结核心 pdf_compare/* — 唯一权威裁决源)
   ├─ L1-B 自适应视觉预筛 (visual_prescreen.py)
   │     └─ XObject 安全提取判定 / 刚体安全配准 / 分块精确 SHA-256 + dHash 预筛 / 差异聚簇
   ├─ Phase 2 五级语义 ROI + 七阶段可逆坐标链 (roi_renderer.py + coordinate_chain.py)
   │     └─ R1~R5 语义边界吸附（表头/KV/单位/小数点/否定词保护）+ 非线性不可逆 Fail-Closed
   ├─ Phase 3 统一 C0–C4 内容寻址缓存 (persistent_cache.py — 单一 SQLite WAL 落盘)
   ├─ Phase 4/5 动态路由器 + 单并发异步编排 (router_v2.py + orchestrator.py + single_flight.py)
   │     └─ L1 确定性 -> L2 PP-OCRv5 (/ocr) -> L3 PaddleOCR-VL-1.8 (/layout-parsing 异步专属) -> 人工复核
   └─ Phase 5 确定性证据融合 + 三维状态分离 (evidence_fusion.py)
         └─ Exact Decimal 数值引擎 + 18 项保险字段规则 + 不可覆写 L1 差异护栏
```

**重大架构决策**：
1. **零侵入冻结核心**：全部 42 个核心文件 0 字节修改，确定性 PDF 对比引擎始终保持唯一权威裁决源。
2. **零新增依赖**：复用既有离线 wheel（`pymupdf`、`opencv-python-headless`、`numpy`、`scipy`、`httpx`、Python 标准库 `sqlite3`/`decimal`），不引入 Redis/Kafka/Docker/外网依赖。
3. **单一 SQLite WAL 承载 C0–C4**：避免为形式完整拆分 5 套异构存储，在现有 `evidence_cache.sqlite3` 内以 `docai_evidence_cache`（C3）+ `docai_tiered_cache`（C0/C1/C2/C4）统一治理权限、配额、完整性与版本失效。
4. **隐私零落盘**：基准文档画像严格禁止持久化原始客户正文、姓名、身份证号、银行账号、保单号、金额或原始页面截图，仅保留几何/字体/表格/视觉结构与公开结构标签白名单。

---

## 2. 基准文档画像 Schema 与隐私边界

`[已实现][已测试]` · 核心代码：[`backend/app/services/document_ai/profiler.py`](../backend/app/services/document_ai/profiler.py)、[`scripts/profile_reference_pdf.py`](../scripts/profile_reference_pdf.py)

- **两类基准角色**：
  - `authoritative_reference`（权威比对基准）：特定业务文档正确版本核验。
  - `template_profile_reference`（模板画像基准）：仅学习版面结构与识别路径先验，**严禁将动态保单字段值作为模板常量**。
- **三层结构化 Schema（`profileVersion = "doc-profile-v1.0"`）**：
  - **文档级（`DocumentProfile`）**：`templateId`、`templateVersion`、`baselineRole`、`productType`、`documentSha256`、`fileSizeBytes`、`pdfVersion`、`pageCount`、`pageOrderHash`、`integrityStatus`、`pageSizeDistribution`、`rotationDistribution`、`mediaCropAnomalies`、`documentTextHealthScore`、`pageCategoryDistribution`、`routeDistribution`、`fontInventorySummary`、`xobjectInventorySummary`、`vectorInventorySummary`、`tableInventorySummary`、`highRiskPages`、`redactionMaskPages`、`resourceDifficultyProfile`、`templateReusePotential`、`reviewStatus`（`DRAFT | REVIEWED | APPROVED | SUPERSEDED`）。
  - **页面级（`PageProfile`）**：几何/旋转/CropBox、内容与结构双指纹、`pageCategory`（`native_healthy | native_with_stationery_bg | raster_body_native_chrome | hybrid_mixed | scanned_image | outlined_vector | anomalous_text | blank`）、公开结构标签白名单（`publicSectionTags`）、文本健康度、字体/CMap、XObject、矢量、表格、视觉信号（红章、蓝遮盖及下层文本检测、未覆盖墨迹比）。
  - **区域级（`RegionProfile`）**：覆盖 13+ 类区域（`native_text`、`scanned_text`、`outlined_text`、`hidden_or_anomalous_text`、`simple_table`、`complex_table`、`merged_cell_table`、`cross_page_table`、`image_or_chart`、`seal_or_stamp`、`vector_graphic`、`key_business_field`、`redaction_mask_overlay`、`unknown_or_unreliable`），完整记录坐标、多边形、健康度、复杂度、业务风险、推荐路径、回退路径、路由依据、适用条件与运行时复核要求。
- **本地样本隔离目录**：`reference-corpus/`（含 `manifest.json`、`baseline/`、`paired/`、`synthetic/`、`annotations/`、`profiles/`、`reports/`）已纳入 `.gitignore` 与离线打包禁用清单 `FORBIDDEN_ARCHIVE_PATTERNS`，确保真实样本与敏感数据 0 入库、0 打包外泄。

---

## 3. 真实基准保单样本（REF-POLICY-001）脱敏结构画像与架构修正

`[已实测·本地纯确定性零外传分析]` · 样本 SHA-256 前 16 位：`eb1839a5eaf7b32e`（8.84 MB，48 页，横版 `708.65×498.90 pt`，PDF 1.4，存放于本地 gitignored `reference-corpus/baseline/`）

通过对脱敏基准保单执行纯本地确定性解析（零正文输出、零截图外传），取得以下决定性工程事实并据此直接修正算法：

1. **三类真实页面构成（全 48 页）**：
   - **`native_with_stationery_bg`（9 页：P03–P11，核心保单信息页）**：全部文本层健康（`textHealth=1.0`，`0` 缺失 ToUnicode，`0` 非嵌入字体，`0` Type3 字体），叠加在跨页复用的 300 DPI `2953×2079 px` 信笺装饰底图 XObject 之上；含 P03 签章/红章、P07 无线框高密度数字现金价值表（`715` 字中 `552` 位数字 = `77.2%`）、P09/P10 合并单元格结构化表格。
   - **`raster_body_native_chrome`（34 页：P12–P35、P37–P46，占比 70.8%）**：仅 `8–13` 个原生页码/页眉字符 + 共享信笺底图 + **全页 600 DPI 1-bit `ImageMask`（`6066×4291 px` ≈ 2,600 万像素）光栅化标准保险条款正文**！
   - **`scanned_image`（5 页：P01、P02、P36、P47、P48）**：封面、内封、隔页与封底纯图页。
2. **人工蓝色遮盖与下层文本检测验证**：检出 7 个页面（P01/P02/P03/P05/P07/P09/P48）共 27 处蓝色颜料遮盖区（全部隔离为 `redaction_mask_overlay → MANUAL_REVIEW`）；在 P03/P05/P07/P09 证实遮盖下方仍存在原生文本层（`textUnderBlueMaskCount > 0`），直接印证了「原生文本与可见视觉双轨核验」的必要性。
3. **基于真实样本完成 4 项核心架构校准**：
   - **消除 `TEXT_PRESERVE_IMAGES` 解码瓶颈**：PyMuPDF `get_text("dict")` 剔除图像提取标志后，48 页文本提取总耗时由 **`12,816 ms` 降至 `61 ms`（210× 加速）**，总剖析耗时由 `20.6s` 降至 **`7.73s`（161 ms/页）**。
   - **区分共享信笺底图与扫描正文**：通过跨页 XObject `xref` 复用统计，避免将 P09/P10 健康原生表格误判为扫描件而触发昂贵 L3 VL。
   - **无线框高密数字表识别**：补齐 P07 现金价值表等无竖线表格的识别与保护。
   - **600 DPI 1-bit `ImageMask` 条款页 L1-B 视觉短接**：同产品保单的 34 页标准光栅条款经 L1-B 分块精确 SHA-256 视觉预筛后完全一致即可 **0 次 AI 调用**，仅对真实发生像素变更的局部段落触发 L2 ROI 识别（`templateReusePotential = 0.8527 / HIGH`）。

---

## 4. 模板匹配、动态纠偏与路由规范

`[已实现][已测试]` · 核心代码：`profiler.py::match_document_to_profile`、`router_v2.py::build_document_execution_plan`

- **全局最优页面匹配**：基于 `scipy.optimize.linear_sum_assignment`（匈牙利算法）按几何尺寸、旋转、公开结构标签 Jaccard、表格骨架与文本健康度执行全局对齐，避免局部贪心在单页退化时误匹配后续页面。
- **动态漂移识别**：自动识别插页、删页、页序重排、几何/旋转变化、原生文本退化/光栅化（`native_text_degraded_or_rasterized`）、图像替换、CMap/字体异常与未知新增区域。
- **强制防跳过红线**：`TemplateMatchResult.visual_check_required_on_target` 恒为 `True`；任何匹配失败、页面级漂移或文本健康度下降均自动设置 `fallbackToDynamic=True` 回退通用动态核验路径，**模板先验导致错误跳过率 = 0**。

---

## 5. L1 / L2 / L3 动态路由决策矩阵

`[已实现][已测试]` · 核心代码：[`backend/app/services/document_ai/router_v2.py`](../backend/app/services/document_ai/router_v2.py)

| 区域 / 页面特征 | L1-B 视觉预筛结论 | 推荐路径 | 回退路径 | 约束与理由 |
|---|---|---|---|---|
| 健康原生文本 / 简单表格 / 原生数值 | 一致或 L1-A 已定位 | **L1 确定性引擎** | L2 OCR | 0 外部模型调用 |
| 600 DPI 光栅条款页 / 扫描页 | 像素 SHA-256 完全一致且无异常 | **L1-B 视觉短接（0 AI）** | L2 OCR | 避免对 34 页相同条款重复推理 |
| 签章（位置/颜色/尺寸/形态） | 检出红章/矢量章 | **L1 视觉核验** | 人工复核 | 视觉色块与几何精确对比 |
| 扫描文字 / 转曲文字 / 局部变更光栅条款 / 简单表格 | 检出局部视觉差异 ROI | **L2 PP-OCRv5（`/ocr`）** | L3 VL / 人工复核 | 仅传语义 ROI，保留标签/小数点/单位 |
| 复杂合并单元格表 / 跨页续表 / 低清疑难扫描 | 存在结构不确定性或视觉差异 | **L3 PaddleOCR-VL-1.8（异步）** | L2 文本 + 人工复核 | 支持直达 L3，禁止同步阻塞与普通 OCR 误升 VL |
| 蓝色遮盖 / 非线性不可逆 / 档位错配 / 超预算 / 超时 | 任何未覆盖或不确定 | **L5 人工复核（Fail-Closed）** | — | 绝不返回完整一致 |

---

## 6. 文本层健康度评估算法说明

`[已实现][已测试]` · 核心代码：`profiler.py::profile_pdf_document`、`router_v2.py::assess_side_evidence`

- 以页面与文本块为粒度综合评估：`charCount`、`\ufffd` 替换符占比、PUA 私用区字符（`\ue000-\uf8ff`）、控制字符、字体 `/ToUnicode` 缺失数、Type3 字体数、隐形文本（字号 `<=0.5pt` 或纯白字体）、重叠重复伪层文本行数及极小字号（`<5pt`）占比。
- 输出连续健康分 `score ∈ [0, 1]` 与四级分类：`HEALTHY (≥0.80)`、`DEGRADED (0.45~0.80)`、`GARBLED (<0.45 或乱码率 ≥2%)`、`EMPTY_OR_SCANNED (0 字)`；同时结合 `raster_body_native_chrome` 规则防止「10 字页脚原生文本 + 全页 600 DPI 光栅正文」被误判为健康原生页。

---

## 7. XObject 原图安全提取与可见页面渲染规范

`[已实现][已测试]` · 核心代码：`profiler.py::_analyze_page_xobjects`、`visual_prescreen.py::extract_or_render_page_visual`

- **仅当同时满足以下全部条件**，才允许 `SAFE_DIRECT_XOBJECT` 直接提取原图：
  1. 页面仅含单一有效 `xref > 0` 的全页覆盖 XObject（覆盖率 `≥96%`）；
  2. 无 `/SMask` / `/Mask` / `/ImageMask`；
  3. 页面旋转 `0°` 且 CTM 无旋转、错切、镜像翻转；
  4. 无页面边界裁切；
  5. 无任何原生文本、矢量绘图或其他图像重叠在其上。
- 其余情况（如 `REF-POLICY-001` 的 P03–P46 含信笺叠加、`ImageMask` 或页码文本）强制走 `RENDERED_VISIBLE_PAGE` 渲染真实可见像素，绝不用原始 XObject 哈希替代可见内容核验。

---

## 8. 多分辨率自适应渲染策略

`[已实现][已测试]` · 核心代码：`visual_prescreen.py::choose_visual_prescreen_dpi`、`roi_renderer.py::choose_adaptive_dpi`

| 用途档位 | DPI 范围 | 默认值 | 说明与门禁 |
|---|---|---|---|
| `page_match` | `96–150 DPI` | `120 DPI` | 页面候选匹配与 L0 预检 |
| `visual_prescreen` | `150–200 DPI` | `150–165 DPI` | 初步视觉预筛与分块 SHA-256 |
| `standard_ocr` | `200–300 DPI` | `200–240 DPI` | 常规 ROI 视觉与 OCR 核验（仅无损 PNG） |
| `fine_numeric` | `300–400 DPI` | `320–360 DPI` | 仅限紧凑局部小数点/细小数字 ROI，严格受 `max_image_pixels` 预算钳制 |

**红线**：`lowResSufficientForFinal` 恒为 `False`，低分辨率一致绝不直接作为最终一致性依据。

---

## 9. 安全图像配准与确定性视觉差异规则

`[已实现][已测试]` · 核心代码：`visual_prescreen.py::safe_register_page_pair`、`prescreen_page_pair_visual`

- **刚体平移配准上限**：基于倒置墨迹相位相关（`cv2.phaseCorrelate`）仅允许 `≤ 25 px` 的受限刚体平移（禁止透视/非刚性形变擦除真实差异）；仅当配准后差异比显著下降（`< 0.85 × pre`）才采用。
- **7 项配准审计证据完整保留**：配准前差异比/框、配准后差异比/框、2×3 变换矩阵、配准置信度、原始像素与点偏移量、有效重叠区、非重叠未覆盖带（`nonOverlapRegionsPdf` 显式纳入未核验区域）。
- **分块精确哈希 + dHash 预筛**：全页切分 `6×8` 块，精确像素 SHA-256 证明无差异块；感知 dHash 仅作候选筛选，严禁作为关键保险字段一致性的唯一判据（`dhashUsedAsSoleCriterion = False`）。

---

## 10. 五级语义 ROI 构建与边界补齐算法

`[已实现][已测试]` · 核心代码：[`backend/app/services/document_ai/roi_renderer.py`](../backend/app/services/document_ai/roi_renderer.py)

- **五级 ROI 枚举（`RoiLevel`）**：
  - `R1_CHAR_NUM`：完整字符组/数字/金额/小数点/单位
  - `R2_LINE_FIELD`：完整文本行与业务 KV 字段（左扩标签、右扩单位/符号、上下扩折行）
  - `R3_PARAGRAPH_ROW`：段落/表格行列与单元格组
  - `R4_FULL_TABLE_BLOCK`：完整表格或语义结构块（吸附完整表头与行列边界）
  - `R5_FULL_PAGE_CROSS`：整页及跨页续表上下文（`cannot_safely_crop=True`）
- **视觉差异语义吸附（`extract_roi_candidates_from_visual_diff`）**：将 L1-B 视觉差异框与文档画像区域求交，命中表格或关键业务字段时自动扩展至完整语义边界；命中跨页表时升级 R5 整页防截断；当 L1-B 已证明 `≥50%` 精确无差异块且无非重叠区时，消除无框通用全页回退，释放真实 ROI 像素缩减（实测 `-91.4% ~ -98.3%`）。
- **双端可比 ROI（`build_comparable_roi_pair`）**：按实测刚体位移同步语义范围，不强行用基准固定坐标覆盖目标位移。

---

## 11. 七阶段完整坐标变换与可逆映射规范

`[已实现][已测试]` · 核心代码：[`backend/app/services/document_ai/coordinate_chain.py`](../backend/app/services/document_ai/coordinate_chain.py)

完整变换链：`pdf_raw(MediaBox)` → `pdf_visual(CropBox + 0°/90°/180°/270° 旋转)` → `image_px(scale + XObject CTM)` → `registered_px(rigid affine 2×3)` → `roi_crop_px` → `pad_resize(model_input)` → `model_output` → 逆映射回 `visualPdfBbox` 与 `rawPdfBbox`（同时支持 bbox 与多边形）。

- **往返精度实测**：0°/90°/180°/270° + 非零 CropBox + 留白 + 模型缩放 + 刚体仿射全组合往返 L∞ 误差 `< 0.05 pt`。
- **非线性形变 Fail-Closed**：当 `non_linear_transform_applied=True` 时，`is_reversible=False`、`mappingStatus="UNREVERSIBLE_NONLINEAR_TRANSFORM"`，逆映射返回显式失败状态并转人工复核，**绝不伪造精确 PDF 坐标**。

---

## 12. 统一多级内容寻址缓存（C0–C4）与版本指纹规范

`[已实现][已测试]` · 核心代码：[`backend/app/services/document_ai/persistent_cache.py`](../backend/app/services/document_ai/persistent_cache.py)

单一 SQLite WAL 存储（`evidence_cache.sqlite3`，目录 `0700`、DB/`-wal`/`-shm` 权限 `0600`）+ 进程内 L1 LRU，统一覆盖：
- **`C0_DOC_PROFILE`**：脱敏文档结构画像缓存
- **`C1_PAGE_EXTRACT`**：页面提取与渲染指纹缓存
- **`C2_REGION_ROI`**：区域内容与 ROI 规划缓存
- **`C3_MODEL_INFERENCE`**：模型推理结果缓存（`docai_evidence_cache`，ROI 局部坐标中性存储，命中时按当前文档独立逆映射；键包含原始输入 SHA-256、规范化像素 SHA-256、输入尺寸、颜色空间、provider/profile、模型版本与权重指纹、版面模型指纹、产线指纹、预处理/渲染/Schema 版本、任务类型、参数哈希、额外上下文哈希及机构命名空间 `namespace`）
- **`C4_COMPARE_EVIDENCE`**：比对证据关联缓存

**一致性与安全治理**：`BEGIN IMMEDIATE` 原子写、全读取 SHA-256 完整性校验、损坏自动隔离并降级 miss、拒绝缓存失败/空/部分输出、启动期清过期与旧 Schema 行 + `PRAGMA wal_checkpoint(TRUNCATE)`、跨机构 `org_scope` 严格隔离、跨进程 Single-Flight 合并。

---

## 13. 异步任务编排、五类超时治理与 4C8G 硬件适配

`[已实现][已测试·内网实机资源待验证 DEFERRED]` · 核心代码：`orchestrator.py`、`config.py`、`state_store.py`、`single_flight.py`、`paddle_client.py`

- **4C8G 纯 CPU 保护默认值**：L3 VL 强制异步（`vl_allowed_in_sync=False`）、最大并发硬钳制 `1`（`>1` 自动降级告警）、禁止双模型驻留与自动切换远端 profile、批量任务默认禁用（`batch_allowed=False`）、路由器按模型档位亲和分组避免逐 ROI 切换。
- **五类超时显式分离（`job.timeoutTaxonomy`）**：`queueTimeoutSeconds`、`connectTimeoutSeconds`、`requestReadTimeoutSeconds`、`serverExecutionCeilingSeconds`、`e2eTaskDeadlineSeconds`；客户端超时保持 `remoteBusyUncertain=True` Fail-Closed 不盲重试，仅管理员核实模型机空闲后经审计接口 `POST /remote-busy/ack-idle` 解除。
- **配置全量可开关与回滚**：`DOCUMENT_AI_ENABLED=false` 秒级关闭；`DOCUMENT_AI_PERF_OPT_ENABLED=false` 回退 V1 策略。

---

## 14. 确定性证据融合与三维状态分离门禁

`[已实现][已测试]` · 核心代码：[`backend/app/services/document_ai/evidence_fusion.py`](../backend/app/services/document_ai/evidence_fusion.py)

- **统一辅助证据模型（`AuxiliaryEvidenceRecord`）**：记录文档/页面指纹、区域 ID、PDF 坐标、原始与归一化输出、来源、模型/配置指纹、生成时间、路由理由、ROI 坐标链、缓存状态、覆盖范围、冲突状态与人工复核状态。
- **三维独立状态（严禁合并为单布尔值）**：
  1. `hasActualDifference`（是否发现实际差异）
  2. `verificationCoverageComplete`（是否完成全部必要范围核验）
  3. `aiAuxiliaryEvidenceStatus`（`NOT_REQUIRED | AVAILABLE_AGREED | AVAILABLE_CONFLICTED | PARTIAL_DEGRADED | UNAVAILABLE_TIMEOUT`）
- **7 条铁律全部代码强制断言**：`l1DiffOverriddenByAi=False`、`authoritativeVerdictMutated=False`；AI 文本一致但视觉有差 → `VISUAL_VS_AI_TEXT` 转 `NEEDS_REVIEW`；存在未核验区或超时 → 禁止 `CONSISTENT`；已确认差异且覆盖不全 → `INCONSISTENT_PARTIAL_COVERAGE` 同时保留两项事实。

---

## 15. 金融保险 18 项关键字段精确核验规则

`[已实现][已测试]` · 核心代码：`evidence_fusion.py`（`INSURANCE_CRITICAL_FIELD_RULES`、`compare_exact_decimal_values`、`compare_negation_polarity`、`compare_table_row_col_alignment`）

全覆盖 18 项关键字段：保单号、投保人/被保险人姓名、身份证号、保费、保险金额、现金价值、利率、百分比、年龄、日期、保单年度、缴费期限、保险期间、保障责任、免责条款、否定词、小数点/正负号/单位、表格行列关联。

- **严格 `Decimal` 精确比较**：支持千分位、币种、万元/亿元/元缩放、`%`/`‰` 及中文金融大写金额（如 `壹拾万元整 == 100,000.00元`），严禁浮点近似或语义相似度洗白 `0.01` 元、符号翻转、单位错位或短整数等待期变化。

---

## 16. API 契约与调用示例

`[已实现][已测试]` · OpenAPI v1 路由总数：`124`（新增 5 条文档画像路由，全部纳入 4 角色 RBAC/CSRF 与 `openapi_v1_contract.json`）：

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

## 17. A–G 受控对照实验、精准推理输入对比与硬性门禁

`[已测试 · executionMode=SIMULATED_MOCK, isRealModelEvidence=false]` · 执行命令：`backend/.venv/bin/python scripts/benchmark_document_ai_v3.py --profile lightweight`

### 17.1 A–G 七组受控消融实测结果（2 轮：Pass 1 冷缓存 + Pass 2 热缓存）

| 实验组 | 冷轮调用 | 热轮调用 | 2 轮总调用 | C3 缓存命中 | C0 画像命中 | L1-B 视觉短接 | Pass 1 ROI/整页 | 发送总像素 | 发送总字节 | 权威裁决不可变 |
|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---|
| **Baseline A**（确定性 OFF） | 0 | 0 | **0** | 0 | 0 | 0 | 0 / 0 | 0 | 0 B | 100% 不变 |
| **Baseline B**（整页双侧冷启动） | 10 | 10 | **20** | 0 | 0 | 0 | 0 / 10 | 38,411,360 | 443,374 B | 100% 不变 |
| **Candidate C**（+ L1-B 视觉预筛） | 5 | 5 | **10**（-50.0%） | 0 | 0 | **4** | 0 / 5 | 21,762,000（-43.3%） | 180,022 B | 100% 不变 |
| **Candidate D**（+ 五级语义 ROI） | 5 | 5 | **10**（-50.0%） | 0 | 0 | 4 | **5 / 0** | **2,099,592（-94.5%）** | 129,228 B | 100% 不变 |
| **Candidate E**（+ 统一 C0–C4 缓存） | 3 | **0** | **3**（-85.0%） | **7** | 0 | 4 | 5 / 0 | **653,598（-98.3%）** | 43,550 B | 100% 不变 |
| **Candidate F**（+ 动态路由与单侧治理） | 3 | **0** | **3**（-85.0%） | 7 | 0 | 4 | 5 / 0 | 653,598（-98.3%） | 43,550 B | 100% 不变 |
| **Candidate G**（+ 基准文档画像先验） | 3 | **0** | **3**（-85.0%） | 7 | **1** | 4 | 5 / 0 | 653,598（-98.3%） | 43,550 B | 100% 不变 |

> **不可获得指标诚实声明**：`visualTokens`、`outputTokens`、真实 Paddle VLM/OCR 推理耗时、真实模型机 cgroup 内存/Swap 峰值在本地 `SIMULATED_MOCK` 模式下均为 `null`（不可获得），绝不使用估算值冒充实测值；须在公司内网实机验收阶段采集。

### 17.2 精准推理输入形态实测对比（Section 8.4）

| 输入形态 | 像素数 | PNG 字节 | DPI | 本地构建耗时 | 说明 |
|---|---:|---:|---:|---:|---|
| `A_full_page_150dpi` | 2,176,200 | 24,099 B | 150 | 125 ms | 整页基线 |
| `B_tight_geometric_roi_150dpi` | 13,303 | 4,019 B | 150 | 15 ms | 仅实验对照：紧缩裁剪存在截断标签/小数点高风险 |
| `C_semantic_roi_adaptive_200dpi` | **186,900（-91.4%）** | 15,643 B | 200 | 31 ms | 推荐方案：完整保留 KV/小数点/单位上下文且像素降 91.4% |
| `D_safe_xobject_direct` | 2,003,960 | — | 原图 | 157 ms | 仅单一无遮罩无重叠纯图页安全直提 |

### 17.3 硬性验收门禁（`test_document_ai_v3_acceptance_gates.py`）

- 42 个受保护核心文件未授权改动：**0**（PASS）
- 敏感基准样本进入 Git 索引：**0**（PASS）
- 已知关键金额 / 小数点 / 符号 / 单位 / 否定词差异测试集检出率：**100%**（PASS）
- AI 超时 / 未覆盖区 / 模板先验导致错误 `MATCH` 或错误跳过：**0**（PASS）
- 未授权同步 L3 VL 调用 / 未授权 `max_concurrency > 1`：**0**（PASS）
- 缓存跨机构 / 篡改 / 失败污染错误复用：**0**（PASS）

---

## 18. Linux 完全离线部署、打包校验与内网实机验收命令

`[已实现][本地打包验证完成 · 内网实机验收 DEFERRED]`

- 离线依赖变更：**0 新增 Python wheel、0 新增 npm 依赖、0 新增系统 RPM、0 新增 DB DDL**。
- 打包安全门禁：`scripts/build_civs_offline_packages.py` 已将 `reference-corpus` 加入 `FORBIDDEN_ARCHIVE_PATTERNS`，排除 `services/document_ai/evaluation/`，纳入 `scripts/profile_reference_pdf.py` 及本手册。
- 详细银河麒麟 V10 无网升级、全源 OFF 校验、只读契约采集与分阶段真机实测命令请延续执行：
  1. 现场契约只读取证：[`docs/PADDLEOCR_VL_INTRANET_FIELD_RUNBOOK.md`](PADDLEOCR_VL_INTRANET_FIELD_RUNBOOK.md)
  2. 分阶段实机验收与回滚：[`docs/DOCUMENT_AI_V2_AUDIT_AND_INTRANET_ACCEPTANCE.md`](DOCUMENT_AI_V2_AUDIT_AND_INTRANET_ACCEPTANCE.md)
  3. 脱敏样本本地画像生成：`scripts/profile_reference_pdf.py --pdf /data/authorized_sample.pdf ...`

---

## 19. 故障、根因、解决方案与验证记录

本轮专项开发过程中实测暴露并根治的 5 项真实工程缺陷已同步沉淀至 [`ENGINEERING_KNOWLEDGE.md`](../ENGINEERING_KNOWLEDGE.md)（`EK-AI-09`）：
1. **PyMuPDF `get_text("dict")` 默认解码 26MP `ImageMask` 导致剖析耗时飙升 210×** → 显式剥离 `TEXT_PRESERVE_IMAGES`，`extractMs` 从 `12,816 ms` 降至 `61 ms`。
2. **共享信笺底图 XObject 误判为全页扫描导致健康原生表误升 L3** → 引入 Pass 0 跨页 `xref` 复用识别与 `native_with_stationery_bg` 分类。
3. **稀疏白纸黑字扫描页 `p95-p5` 对比度归零导致误判低画质** → 改为前景墨迹百分位对比度与前景局部拉普拉斯清晰度评估。
4. **模板页贪心顺序匹配在单页光栅化漂移时错配后续同类页** → 升级为 `scipy.optimize.linear_sum_assignment` 全局最优指派。
5. **无框 `coreChecks` 全页候选覆盖 L1-B 视觉精准差异 ROI** → 在 L1-B 已证明 `≥50%` 精确一致块且无非重叠区时，保留精确视觉语义 ROI 而仅对跨页表/CMap 乱码维持整页保护。

---

## 20. 能力边界、未解决问题与后续演进路线

- **当前明确停靠的内网真机验收门禁（`DEFERRED`）**：
  1. 公司内网真实模型机（`<APPROVED_MODEL_HOST>`）真实 `/health`、`/openapi.json`、`/ocr`、`/layout-parsing` 契约实采核对（`API_CONTRACT_VERIFIED=BLOCKED`）。
  2. 真实 4C8G / 8C16G 银河麒麟 V10 硬件上的冷/热推理耗时、cgroup 内存峰值、Swap、视觉/输出 Token 及 `useLayoutDetection=false` 实测影响。
  3. 30–50 对脱敏真实保单双盲人工 GT 精度对照（召回率、误报率、人工复核率、路由覆盖率）。
  4. MySQL 8.0 双副本高并发下的真实锁争用与进程强杀断点续跑长稳验证。
- **未来研究方向（`[未来研究]`）**：
  - PaddleOCR-VL-1.8 纯 CPU 推理加速（OneDNN/OpenMP 算子级 Profiling、`llama.cpp`/OpenVINO/FastDeploy C++ 导出与量化独立研究）；
  - 结合真实内网 `RECORDED_REPLAY` 语料进一步校准 `router_v2.py` 耗时先验区间与跨页现金价值表结构化单元格矩阵解析。

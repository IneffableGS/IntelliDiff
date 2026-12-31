# IntelliDiff PDF 渲染 DPI 策略、保单分层识别、B5 严格核验能力审查与全格式任务取消架构手册

> **适用范围**：IntelliDiff（瑞智核芯 • 智核比对）`feat/docai-v3-profiler-precision-verification`  
> **审计日期**：2026-12-31  
> **事实基线**：所有结论均基于真实源码、零 PII 结构画像（`reference-corpus/profiles/ref_policy_001.profile.json`）及可执行测试证据；严格区分 **`[已实现]`**、**`[默认关闭 / 待内网契约验证]`** 与 **`[规划整改 / 需解锁核心边界]`**。  
> **保护红线**：42 个受保护核心文件（`backend/app/services/pdf_compare/*`、`backend/app/services/execution_governance.py`、`backend/tests/ground_truth/baseline/*`）在本轮保持 **0 字节修改**；离线部署包构建维持 `OFFLINE_PACKAGE_BUILD = DEFERRED_BY_OWNER`；`API_CONTRACT_VERIFIED = BLOCKED`；`PRODUCTION_READY = NO`。

## 目录

1. [专项一：PDF 渲染分辨率与 DPI 策略审查](#1-专项一pdf-渲染分辨率与-dpi-策略审查)
2. [专项二：保单合同 PDF 分层识别逻辑（L1 / L2 / L3）审查与 48 页映射表](#2-专项二保单合同-pdf-分层识别逻辑l1--l2--l3审查与-48-页映射表)
3. [专项三：基于基准 PDF 的 B5 严格保单合同核验能力矩阵与差距整改方案](#3-专项三基于基准-pdf-的-b5-严格保单合同核验能力矩阵与差距整改方案)
4. [专项四：全格式对比任务主动停止与取消机制架构与接口契约](#4-专项四全格式对比任务主动停止与取消机制架构与接口契约)
5. [验证矩阵、性能评估与剩余风险清单](#5-验证矩阵性能评估与剩余风险清单)

---

## 1. 专项一：PDF 渲染分辨率与 DPI 策略审查

### 1.1 基准保单合同 PDF（`REF-POLICY-001`）物理规格与元素构成

基于零敏感信息结构画像 [`reference-corpus/profiles/ref_policy_001.profile.json`](../reference-corpus/profiles/ref_policy_001.profile.json) 实测结果（严格不读取、不还原任何用户人为蓝色遮盖层下方的隐私正文）：

| 维度 | 实测事实 |
|---|---|
| 文档标识与格式 | `REF-POLICY-001`（PDF 1.4，体积 `8,840,122 B`，共 **48 页**） |
| 物理页面规格 | 全部 48 页统一为 **`708.65 × 498.90 pt`**（**`250.0 × 176.0 mm` = ISO B5 横版 / Landscape**），`rotation = 0°`，`hasCropBoxOffset = False`，`MediaBox == CropBox` |
| 页面原型分布 | ① **`scanned_image`（5 页）**：P01、P02、P36、P47、P48（原生字符 `0`，P01/P02/P47/P48 为整页 `300 DPI` 图像，P36 为 `600 DPI` 图像，P01 含 9 处红章/视觉印记 ROI、P48 含 5 处）<br>② **`native_with_stationery_bg`（9 页）**：P03–P11（健康原生文本层 `textHealthScore = 1.00`、`0` 缺失 ToUnicode、`0` 非嵌入、`0` Type3；8 种字体 `Calibri` / `Calibri-Bold` / `DotumChe` / `KaiTi` / `SimHei` / `SimSun` / `TimesNewRomanPSMT` / `Wingdings2`；600 处矢量绘制，其中 P09=`269`、P10=`273`；3 个矢量表格含 P09/P10 合并单元格表，另含 P07 无线框高密现金价值数字表 `715` 字符；共享 `300 DPI` 信笺背景 `2953×2079 px` + 内嵌印章/Logo/二维码 `192–3163 DPI`）<br>③ **`raster_body_native_chrome`（34 页，占比 70.8%）**：P12–P35、P37–P46（仅 `8–13` 个原生页眉/页脚/页码字符 `score=1.00` + 共享 `300 DPI` 信笺底图 + **整页 `600–616 DPI`（约 `6066×4291 px`）1-bit `ImageMask` 光栅条款正文**；另 P38 含 `1875 DPI` 内联图标、P45 含 `2168 DPI` 内嵌图） |
| 隐私遮盖隔离 | 27 处 `redaction_mask_overlay`（P01:3、P02:6、P03:1、P05:2、P07:1、P09:10、P48:4）均属用户脱敏添加的人为遮盖，非真实保单特征，已从正常业务统计分母中单列剔除 |

### 1.2 系统全链路实际 DPI 清单（非固定单一 DPI，存在多档位与局部降采样）

当前系统**并非全局采用固定 DPI**，而是在三大子系统、11 个具体环节分别采用不同 DPI 与缩放策略：

| 子系统 | 代码位置与常量 | 实际 DPI / 像素尺度 | 动态调整 / 缩放 / 压缩机制 |
|---|---|---|---|
| 核心引擎：页面对齐视觉指纹 | `backend/app/services/pdf_compare/extract.py:470`, `session.py:255` | **`72 DPI`**（B5: `709×499 px`） | 缩放至 `9×8` 灰度计算 64-bit `dHash`；仅用于页面对齐辅助，不作一致性裁定 |
| 核心引擎：全页视觉差异与热力图 | `backend/app/services/pdf_compare/visual.py:18, 2134` | **`RENDER_DPI = 96`**（B5: **`945×665 px`**） | **重要风险**：相对 600 DPI 条款光栅线性降采样 **6.25×**；ORB 特征配准限长边 `_FEATURE_MAX_SIDE_PX = 960`；当两页尺寸差 `<= 1.25×` 且纵横比差 `<= 1.15×` 时用 `cv2.INTER_AREA` 强制缩放对齐；`native_roi_fast` 模式下健康原生页对跳过全页 96 DPI 渲染 |
| 核心引擎：OCR 像素视觉复核 & 二维码 | `visual.py:19, 834`, `ocr_qr.py:40` | **`OCR_VERIFY_DPI = 150`** / **`QR_RENDER_DPI = 150`**（B5: `1476×1039 px`） | 配准仍降采样回 `96 DPI` 计算平移后放回 `150 DPI`；QR 将 `200 DPI` 渲染图下采样至 `150 DPI` |
| 核心引擎：矢量红章 ROI 裁剪 | `backend/app/services/pdf_compare/graphics.py:1654, 1723` | **`144 DPI`**（2.0×） | 仅针对聚类的红色矢量签章局部裁剪区域渲染 |
| 核心引擎：内嵌图像比对 | `backend/app/services/pdf_compare/graphics.py:55-58` | 缩略图 **`_THUMB_SIZE = 128 px`**；超过 `4M px` 大图限 **`_LARGE_IMAGE_MAX_THUMB_PX = 256 px`** | **存在严重降采样**：600 DPI `6066×4291` 条款图被压缩至 `256 px` 缩略图 + `9×8` `dHash` + 局部模糊峰值，难以靠单通道检出细微单字/标点改动 |
| 核心引擎：本地 RapidOCR / PaddleOCR | `backend/app/services/pdf_compare/ocr_qr.py:39` | **`OCR_RENDER_DPI = 200`**（B5: `1968×1386 px`） | 无损 BGR 内存数组；检测器长边上限 `_OCR_DEFAULT_DET_MAX_SIDE_LEN = 2000`（失败时自适应重试） |
| Document AI V3.1：基准文档画像 | `backend/app/services/document_ai/profiler.py`, `orchestrator.py:926` | 离线建档 **`150 DPI`**；在线模板匹配 **`120 DPI`** | 仅用于结构特征与视觉信号统计，不参与最终差异裁定 |
| Document AI V3.1：600 DPI 1-bit `ImageMask` 精确比较 | `backend/app/services/document_ai/imagemask_comparator.py` | **原生 `600 DPI` 零降采样**（1-bit 位图按 256 行分条 XOR） | 无 RGB 展开、无压缩损失；可精确检出 `4×4 px`（`0.48 pt`）单小数点；五重可见语义门禁不通过时 Fail-Closed 回退可见渲染 |
| Document AI V3.1：确定性视觉预筛 | `backend/app/services/document_ai/visual_prescreen.py` | 默认 **`150 DPI`**，低分匹配自动升级 **`240 DPI` 复核**（`confirm_low_res_match_dpi = 240`） | 内嵌原生无遮挡整页图支持 `SAFE_DIRECT_XOBJECT` 保留原分辨率（超 `4M px` 时按比例缩放，不静默丢弃）；微墨迹双通道捕捉 `>= 2 px` 高对比度细小改动 |
| Document AI V3.1：语义 ROI 渲染（L2 PP-OCRv5 / L3 PaddleOCR-VL-1.8） | `backend/app/services/document_ai/roi_renderer.py` | 基础 **`150 DPI`** → 表格/扫描/数字 **`180–200 DPI`** → 紧凑单行细小数字 **`320 DPI`**（`fine_numeric_boost`） | **严格无损 PNG（零 JPEG 有损压缩）**；受 `max_image_pixels`（默认 `4M px`）与 `max_payload_bytes`（默认 `6 MB`）门禁约束，超限时等比缩放并如实记录 `scale_x / scale_y` 供 7 阶段逆映射 |
| 前端浏览器预览 & `jsQR` / Tesseract 兜底 | `src/utils/pdfBrowser.ts:310-355` | 画布随缩放动态渲染 `fitScale × (zoom/100) × dpr`（`zoom <= 200%`）；识别链路 **`RECOGNITION_RENDER_SCALE = 3`（`216 DPI`）** | 识别链路强制无损 PNG，单边上限 `4096 px` |

### 1.3 现有 DPI 策略漏检风险评估

| 细微差异类型 | 核心引擎现状（`pdf_compare/*`） | Document AI V3.1 层现状（`document_ai/*`） | 风险评级与根因 |
|---|---|---|---|
| **600 DPI 光栅条款中的小数点 / 标点（`0.5pt–1.5pt`）** | **高风险**：`visual.py` `96 DPI` 下 `1pt` 仅 `1.33 px`，经 `3×3` 开运算/灰度阈值 `22` 易被平滑湮灭；`graphics.py` `256 px` 缩略图稀释 24× | **已显著缓解（启用后）**：34 页 1-bit `ImageMask` 走原生 600 DPI 零降采样 XOR；非 `ImageMask` 页走 `150→240 DPI` + 微墨迹双通道 | **高**（因 `DOCUMENT_AI_ENABLED=false` 默认关闭，且核心引擎处于冻结态） |
| **细小字号（5–7pt）单字/数字变更** | 原生文本层可 100% 字符级检出；但**光栅/扫描页**在 `96 DPI` 视觉对比与 `200 DPI` OCR 均存在细小笔画混淆风险 | ROI 局部 `200–320 DPI` 无损 PNG 显著提升细小数字信噪比 | **中–高**（仅限扫描/光栅/转曲页） |
| **线条偏移（`0.5–2pt`）与表格边框位移** | `visual.py` 在 `96 DPI` 下 `1pt = 1.33 px`，加上 `±8px` 局部微对齐与 ORB+ECC 仿射配准，**`< 4–6pt` 的轻微线条/边距偏移会被配准吸收** | `visual_prescreen.py` 强制保留**配准前原始差异**与位移矩阵（绝不用配准抹除真实位移） | **高**（严格 B5 场景核心差距） |
| **字体、字重、颜色、下划线、字距/行距微变** | 原生文本可提取字体/字号/颜色属性，但 **`engine.py` 当前策略主动将 `font / color / style / formatting / position` 归类过滤**；视觉通道 96 DPI 对浅灰/细微字重变化不敏感 | `profiler.py` 记录字体健康度；视觉预筛仅作辅助证据 | **高**（属于策略冲突而非单纯 DPI 不足，详见第 3 节） |

### 1.4 精度–性能–资源平衡的 DPI 优化建议

1. **禁止“一刀切全局 300/600 DPI 整页 RGB 渲染”**：B5 单页 600 DPI RGB 展开需 `6066×4291×3 ≈ 78 MB`，48 页单侧即超 `3.7 GB`，在 4C8G 纯 CPU 服务器会直接触发 OOM/Swap 抖动。
2. **推荐三级自适应分辨率策略（精度优先、按需升采样）**：
   - **L0/对齐初筛**：保留 `72–96 DPI` 仅作候选排序，**严禁将 `< 200 DPI` 视觉一致作为最终 `PASS` 依据**。
   - **L1-B 确定性视觉核验**：
     - 1-bit 光栅条款页（占 `REF-POLICY-001` 的 **70.8%**）：优先走 **600 DPI 原生 1-bit `ImageMask` 分条 XOR**（实测 Python 峰值内存仅 `9.71 MB`、单页 `438 ms`，较 600 DPI RGB 降内存 `95.85%`、提速 `2.28×`）。
     - 严格保单核验模式下的其余页面：建议将核心视觉渲染由 `96 DPI` 提升至 **`150 DPI` 粗检 + 无差页/关键区 `240–300 DPI` 局部或全页复核**，并关闭 `cv2.resize` 强制缩放和 `±8px` 微对齐吸收（解锁核心引擎后按开关 `compareMode=strict_b5_policy` 启用）。
   - **L2 / L3 AI 精准识别**：坚持 **语义 ROI 局部无损 PNG**（常规文本 `180–200 DPI`、密集数字/小数点/金额行 `300–320 DPI`），严禁整页高 DPI 喂给 4C8G CPU 上的 PaddleOCR-VL-1.8。

---

## 2. 专项二：保单合同 PDF 分层识别逻辑（L1 / L2 / L3）审查与 48 页映射表

### 2.1 分层定位、技术实现、代码映射与状态真相

系统在 `backend/app/services/document_ai/router_v2.py` 中明确建立了**业务三层（L1 / L2 / L3）**与**内部技术六级（`VerificationTier` L0–L5）**的 1:1 映射：

| 业务分层 | 内部技术层级 (`VerificationTier`) | 技术实现与接口 | 职责边界与适用元素 | 实现状态 |
|---|---|---|---|---|
| **L0 快速路径 / 缓存** | `L0_CACHE_REUSE` | SHA-256 文件/页面/区块指纹 + C0–C4 SQLite WAL 内容寻址缓存（`persistent_cache.py`） | 完全相同文档、静态不变条款页、已推理 ROI 跨文档/跨页复用（严禁跳过目标页实际可见检查） | **`[已实现]`**（C0–C4 贯通在线链） |
| **L1 确定性核验** | `L1_DETERMINISTIC_ENGINE`（原生 + 视觉双轨）<br>`L2_LOCAL_OCR`（核心引擎内置本地 OCR） | ① 原生轨道：`pdf_compare/{extract,text_diff,tables,vector_table,objects,graphics,layout_health}.py`<br>② 视觉轨道：`pdf_compare/visual.py` + `document_ai/{visual_prescreen,imagemask_comparator}.py` | 健康原生文本（`score >= 0.85`）、原生数值/日期、普通/矢量原生表格、PDF 内部对象与国密 SM2/SM3 签章、矢量线条/印章位置颜色、600 DPI 1-bit `ImageMask` 精确像素比对、页眉页脚原生存量 | **`[已实现]`**（核心引擎默认启用；`ImageMask` 与 L1-B 预筛随 `DOCUMENT_AI_ENABLED` 开关受控启用） |
| **L2 轻量 OCR** | `L3_REMOTE_PP_OCRV5` | 远端模型机 `PP-OCRv5 Mobile`（`POST /ocr`，`paddle_client.py` + `roi_renderer.py` 语义 ROI 无损 PNG） | 扫描页文字、转曲文字、光栅化 600 DPI 条款差异区、普通图像内文字、常规数字/金额/日期/编号、简单表格单元格 | **`[代码已实现 / 默认关闭]`**（`DOCUMENT_AI_ENABLED=false`；真实内网契约 `API_CONTRACT_VERIFIED=BLOCKED`） |
| **L3 视觉语言大模型** | `L4_REMOTE_PADDLE_VL` | 远端模型机 `PaddleOCR-VL-1.8`（`POST /layout-parsing`，**仅异步**、最大并发 `1`、禁止与 L2 同时驻留） | 复杂合并单元格表（非健康原生或存在视觉失真）、复杂跨页续表、无线框高密现金价值表扫描失真、低清晰度困难版面、L1/L2 证据不足区（支持直达 L3，不强制先跑 L2） | **`[代码已实现 / 默认关闭]`**（4C8G 真实推理耗时与契约待内网 T1/T2 实机验收） |
| **兜底人工复核** | `L5_MANUAL_REVIEW` | `evidence_fusion.py` 三维状态分离 + 前端 `DocumentAiEvidenceDrawer` / 人工复核台账 | 证据冲突（AI 一致但视觉存在差异）、未覆盖区域、模型超时/熔断/`remoteBusyUncertain`、非线性不可逆坐标、人为隐私遮盖区 | **`[已实现]`**（Fail-Closed 强制生效） |

### 2.2 各类保单内容元素的识别路径矩阵

| 内容元素 | 首选路径 | 升级 / 交叉验证 / 兜底机制 |
|---|---|---|
| 健康原生文本 & 数字 | **L1 原生字符级** | 目标页同步校验文本健康度（ToUnicode/CID/乱码/覆盖）；健康度退化或被图像覆盖时立即升级 **L1-B 视觉 → L2 OCR** |
| 扫描页 / 转曲文字 / 600 DPI 光栅条款 | **L1-B 视觉预筛（含 600 DPI ImageMask XOR）→ 有差异才送 L2** | 视觉零差异且五重可见语义等价通过 → **L1 直接短接（0 次模型调用）**；检出差异区域 → 裁剪语义 ROI 送 **L2 PP-OCRv5**；低置信或复杂混排 → 升级 **L3** |
| 普通表格 / 健康矢量表 | **L1 原生表格拓扑** | 出现单元格合并错位、无线框高密对齐歧义、扫描畸变或跨页续表断裂 → 直达 **L3 PaddleOCR-VL-1.8 候选** |
| 印章 / 签名 / Logo / 插图 | **L1 视觉核验（位置/尺寸/颜色/像素 + 144 DPI 红章裁剪 + 对象 SHA-256）** | **严禁用 OCR 文本一致替代印章/图像视觉核验**；电子签章额外执行国密 SM2/SM3 与 RSA/ECDSA 密码学验签（`objects.py`） |
| 二维码 / 条形码 | **L1 本地解码（`ocr_qr.py` 150 DPI + 浏览器 `jsQR` 216 DPI）+ 图像位置/像素核验** | 解码失败强制触发 Fail-Closed（绝不静默判一致） |
| 矢量图形 / 线条 / 边框 | **L1 矢量绘制抽取（`graphics.py` / `vector_table.py`）+ L1-B 像素核验** | 密集非表格矢量自动退出 `native_roi_fast` 升级全页光栅核验 |
| 页眉 / 页脚 / 页码 | **L1 原生文本**（注：核心引擎默认经 `chrome_stripper.py` 剥离重复边栏，严格 B5 核验需关闭该豁免，见第 3 节） | 归入文档固定模板区域，纳入页面结构与漂移校验 |

### 2.3 协同、升级、降级、防重复与防盲区机制

1. **避免重复识别与无效模型调用**：L0 相同文件哈希短接 → L1-B 600 DPI `ImageMask` 压缩流 SHA-256 / 1-bit XOR 与 6×8 块精确哈希短接 → C0–C4 内容寻址缓存（11 维指纹）→ 跨线程/跨进程 `SingleFlight` 在途合并 → 仅对**实际差异区域**裁剪 R1–R5 语义 ROI。
2. **避免识别盲区与模板误导**：`match_document_to_profile()` 使用伪列增广匈牙利匹配检测模板漂移，任何漂移自动回退动态分析；`visualCheckRequiredOnTarget` 恒为 `True`，严禁仅因基准画像为 L1 就跳过目标页可见检查。
3. **避免 AI 覆盖确定性差异（不可违背红线）**：`evidence_fusion.py` 强制分离三维状态——`deterministicDiffPresent`（是否发现差异）、`coverageComplete`（覆盖是否完整）、`aiAssistStatus`（AI 辅助是否可用）。**L1 已确认差异，AI 绝不可覆盖为一致；两侧 OCR 一致但原始视觉有差异，强制进入 `CONFLICT / MANUAL_REVIEW`；AI 超时/不可用时，保留确定性结论并标注辅助不可用，绝不伪造 `PASS`**。

### 2.4 基准保单 `REF-POLICY-001` 48 页页面级与区域级识别路径映射表

以下数据全部实测自 [`reference-corpus/profiles/ref_policy_001.profile.json`](../reference-corpus/profiles/ref_policy_001.profile.json)（全部 48 页尺寸均为 `708.65 × 498.90 pt` / ISO B5 横版、`0°` 旋转；`MR(遮盖)` 列全部为人造蓝色隐私遮盖，独立于正常业务路由）：

| 页码 | 页面类型 (`pageCategory`) | 原生字符 / 健康度 | 矢量 / 表格 / 图像数 | 内嵌图 DPI 范围 | 页面主路由 | 区域分布 (`L1原生 / L1视觉 / L2_OCR / L3 / MR遮盖`) | 区域类型明细 |
|---|---|---|---|---|---|---|---|
| **P01** | `scanned_image` | 0 / 0.00 | 0 / 0 / 1 | `300` | `L2_OCR` | `0 / 9 / 1 / 0 / 3` | `scanned_text:1`, `seal_or_stamp:9`, `redaction:3` |
| **P02** | `scanned_image` | 0 / 0.00 | 0 / 0 / 1 | `300` | `L2_OCR` | `0 / 0 / 1 / 0 / 6` | `scanned_text:1`, `redaction:6` |
| **P03** | `native_with_stationery_bg` | 83 / 1.00 | 2 / 0 / 6 | `204–3163` | `L1_NATIVE` | `5 / 5 / 0 / 0 / 1` | `native_text:3`, `key_business_field:2`, `image_or_chart:4`, `seal_or_stamp:1`, `redaction:1` |
| **P04** | `native_with_stationery_bg` | 81 / 1.00 | 0 / 0 / 1 | `300` | `L1_NATIVE` | `6 / 1 / 0 / 0 / 0` | `native_text:5`, `key_business_field:1`, `image_or_chart:1` |
| **P05** | `native_with_stationery_bg` | 211 / 1.00 | 5 / 0 / 2 | `216–300` | `L1_NATIVE` | `6 / 2 / 0 / 0 / 2` | `native_text:4`, `key_business_field:2`, `image_or_chart:2`, `redaction:2` |
| **P06** | `native_with_stationery_bg` | 402 / 1.00 | 1 / 0 / 1 | `300` | `L1_NATIVE` | `7 / 1 / 0 / 0 / 0` | `native_text:5`, `key_business_field:2`, `image_or_chart:1` |
| **P07** | `native_with_stationery_bg` | 715 / 1.00 | 18 / 0 / 3 | `192–300` | `L1_NATIVE` | `3 / 3 / 0 / 0 / 1` | `complex_table:1`（无线框高密现金价值表，健康原生走 L1；退化/失真时直达 L3）, `key_business_field:1`, `native_text:1`, `image_or_chart:3`, `redaction:1` |
| **P08** | `native_with_stationery_bg` | 318 / 1.00 | 19 / 0 / 2 | `194–300` | `L1_NATIVE` | `3 / 2 / 0 / 0 / 0` | `native_text:2`, `key_business_field:1`, `image_or_chart:2` |
| **P09** | `native_with_stationery_bg` | 1495 / 1.00 | 269 / 1 / 1 | `300` | `L1_NATIVE` | `4 / 1 / 0 / 0 / 10` | `merged_cell_table:1`（健康原生走 L1；结构失真直达 L3）, `native_text:3`, `image_or_chart:1`, `redaction:10` |
| **P10** | `native_with_stationery_bg` | 513 / 1.00 | 273 / 1 / 1 | `300` | `L1_NATIVE` | `2 / 1 / 0 / 0 / 0` | `merged_cell_table:1`（健康原生走 L1；跨页断裂直达 L3）, `native_text:1`, `image_or_chart:1` |
| **P11** | `native_with_stationery_bg` | 1276 / 1.00 | 14 / 1 / 1 | `300` | `L1_NATIVE` | `4 / 1 / 0 / 0 / 0` | `simple_table:1`, `key_business_field:1`, `native_text:2`, `image_or_chart:1` |
| **P12–P20**（9 页） | `raster_body_native_chrome` | 每页 10 / 1.00 | 每页 1 / 0 / 2 | `300–616` | `L2_OCR`（无视觉差异时 **L1 600 DPI ImageMask 短接**） | 每页 `1 / 1 / 1 / 0 / 0` | `native_text:1`（页眉页脚）, `image_or_chart:1`（共享信笺底图）, `scanned_text:1`（600 DPI 1-bit 条款正文） |
| **P21–P35**（15 页） | `raster_body_native_chrome` | 每页 13 / 1.00 | 每页 1 / 0 / 2 | `300–616` | `L2_OCR`（无差异走 **L1 ImageMask 短接**） | 每页 `1 / 1 / 1 / 0 / 0` | `native_text:1`, `image_or_chart:1`, `scanned_text:1` |
| **P36** | `scanned_image` | 0 / 0.00 | 0 / 0 / 1 | `600` | `L2_OCR` | `0 / 0 / 1 / 0 / 0` | `scanned_text:1`（600 DPI 纯图像页） |
| **P37** | `raster_body_native_chrome` | 11 / 1.00 | 1 / 0 / 2 | `300–616` | `L2_OCR`（无差异走 L1 短接） | `1 / 1 / 1 / 0 / 0` | `native_text:1`, `image_or_chart:1`, `scanned_text:1` |
| **P38** | `raster_body_native_chrome` | 11 / 1.00 | 1 / 0 / 2 | `300–1875` | `L2_OCR`（无差异走 L1 短接） | `1 / 1 / 1 / 0 / 0` | `native_text:1`, `image_or_chart:1`, `scanned_text:1`（含 1875 DPI 细图） |
| **P39–P44**（6 页） | `raster_body_native_chrome` | 每页 11 / 1.00 | 每页 1 / 0 / 2 | `300–616` | `L2_OCR`（无差异走 L1 短接） | 每页 `1 / 1 / 1 / 0 / 0` | `native_text:1`, `image_or_chart:1`, `scanned_text:1` |
| **P45** | `raster_body_native_chrome` | 11 / 1.00 | 1 / 0 / 4 | `300–2168` | `L2_OCR`（无差异走 L1 短接） | `1 / 3 / 1 / 0 / 0` | `native_text:1`, `image_or_chart:3`（含 2168 DPI 细图）, `scanned_text:1` |
| **P46** | `raster_body_native_chrome` | 8 / 1.00 | 1 / 0 / 2 | `300–600` | `L2_OCR`（无差异走 L1 短接） | `2 / 1 / 1 / 0 / 0` | `native_text:2`, `image_or_chart:1`, `scanned_text:1` |
| **P47** | `scanned_image` | 0 / 0.00 | 0 / 0 / 1 | `300` | `L2_OCR` | `0 / 0 / 1 / 0 / 0` | `scanned_text:1` |
| **P48** | `scanned_image` | 0 / 0.00 | 0 / 0 / 1 | `300` | `L2_OCR` | `0 / 5 / 1 / 0 / 4` | `scanned_text:1`, `seal_or_stamp:5`, `redaction:4` |
| **合计（48 页）** | **9 原生 / 34 光栅条款 / 5 扫描** | **5,497 原生字符** | **635 矢量 / 3 原生表 / 101 图像** | **`192–3163 DPI`** | **9 页 L1 + 39 页 L1-B/L2 协同** | **非遮盖 181 区域：`75 L1原生 (41.4%)` / `67 L1视觉 (37.0%)` / `39 L2_OCR (21.5%)` / `0 L3`；另单列 `27` 人为遮盖** | 模板漂移或表结构退化时动态升入 L3 候选 |

### 2.5 保单合同分层识别决策流程图

```mermaid
flowchart TD
    Start["输入：基准 PDF × 目标 PDF"] --> L0["L0 预检：SHA-256 / 完整性 / 页数页序 / B5几何 / 模板匹配(C0)"]
    L0 --> SameFile{"整文件 SHA-256 完全相同?"}
    SameFile -- "是" --> FastPass["L0 快速一致 (需满足完整性门禁)"]
    SameFile -- "否" --> PageMatch["页面对齐 + 双侧独立文本层健康检查 (不信任单侧模板先验)"]

    PageMatch --> L1A["L1-A 原生确定性轨道<br/>字符级文本 / 表格拓扑 / 矢量图形 / 国密SM2·SM3对象"]
    PageMatch --> L1B["L1-B 确定性视觉轨道<br/>600 DPI 1-bit ImageMask 五重门禁XOR 或 150→240 DPI 视觉预筛"]

    L1A --> NativeDiff{"L1 已确认确定性差异?"}
    L1B --> VisDiff{"L1-B 视觉存在差异或未通过等价门禁?"}

    NativeDiff -- "是" --> LockDiff["锁定确定性差异 (AI 绝不可覆盖为一致)"]
    VisDiff -- "否（精确像素一致且全覆盖）" --> CheckCoverage["检查区域文本/对象/签章覆盖是否完整"]
    CheckCoverage -- "完整且无L1差异" --> L1Pass["L1 确定性短接一致 (0 次 AI 调用)"]

    VisDiff -- "是（差异ROI / 低健康度 / 退化扫描）" --> ROI["R1–R5 语义 ROI 构建 + 7阶段可逆坐标链 + C2/C3 缓存查询"]
    ROI --> CacheHit{"C3 内容寻址缓存命中且指纹一致?"}
    CacheHit -- "是" --> Remap["按当前文档独立逆映射至原始 PDF 坐标"]
    CacheHit -- "否" --> Route{"动态路由决策 (router_v2.py)"}

    Route -- "印章/图形/位置颜色变化" --> L1VisFinal["L1 视觉证据归档 (不调用 OCR)"]
    Route -- "扫描文字/转曲/光栅条款差异/常规金额" --> L2["L2 轻量 OCR：PP-OCRv5 (/ocr, 180–320 DPI 无损PNG)"]
    Route -- "复杂合并表/跨页续表/无线框失真/低清困难区" --> L3Gate{"异步模式 + 并发=1 + 预算与健康门禁通过?"}

    L3Gate -- "是" --> L3["L3 视觉大模型：PaddleOCR-VL-1.8 (/layout-parsing, 仅异步)"]
    L3Gate -- "否（同步/熔断/远端忙碌/超预算）" --> Manual["L5 人工复核 / 明确标注 AI 辅助不可用 (Fail-Closed)"]

    L2 --> LowConf{"置信度低或结构未恢复?"}
    LowConf -- "是" --> L3Gate
    LowConf -- "否" --> Remap
    L3 --> Remap

    LockDiff --> Fusion["证据融合层 (evidence_fusion.py)<br/>18项金融字段 Exact Decimal + 三维状态分离"]
    Remap --> Fusion
    L1VisFinal --> Fusion
    Manual --> Fusion

    Fusion --> Conflict{"AI 一致但视觉存在差异，或存在未覆盖区域?"}
    Conflict -- "是" --> Review["输出 REVIEW_REQUIRED / 保留冲突与未检区 (绝不输出 PASS)"]
    Conflict -- "否" --> Verdict["输出最终裁定 + 原始 PDF 坐标高亮 + 完整可追溯证据链"]
```

---

## 3. 专项三：基于基准 PDF 的 B5 严格保单合同核验能力矩阵与差距整改方案

### 3.1 核心发现：当前默认“业务语义容错策略”与“B5 严格保单核验标准”存在 6 处显式策略冲突

经过逐行代码审计，当前生产默认引擎（`backend/app/services/pdf_compare/*`，基于 `AGENTS.md` 规则 #12 针对跨平台打印兼容场景设计）**主动过滤或容忍了多项版式与格式差异**，与本次审查要求的**“B5 唯一基准、不得因差异较小或业务语义相同而忽略”**存在实质性冲突：

1. **版式位移与字体/颜色/格式差异被主动剔除与隐藏（高危）**：
   - `backend/app/services/pdf_compare/engine.py:545-590` 中 `_LAYOUT_SHIFT_KINDS`（`position`、`visual_shift`、`global_margin_shift`、`anchor_band_shift`、`image_shift`、`table_pagination_shift`）及 `_FORMAT_DIFF_KINDS`（`font`、`color`、`style`、`formatting`、`whitespace`、`page_geometry`）被 `is_layout_shift_diff()` 排除出业务差异；前端 `src/utils/pdfCompareHelpers.ts:100-376` 的 `filterSidebarEngineDiffs()` 同步隐藏。
2. **页数减少 `1–2` 页被排布重排容差放过（高危）**：
   - `engine.py` 中 `LAYOUT_REFLOW_PAGE_TOLERANCE = 2`（`tolerant_reflow`）仅对缺失 `>= 3` 页判定 `blocker`，而严格 B5 保单核验要求**任何 1 页增删/错页/重复页均必须阻断检出**。
3. **固定页眉/页脚/页码与语义等价清洗被降级或剥离（高危）**：
   - `chrome_stripper.py` 默认剥离上下 `11%`、左右 `10%` 重复边栏（页眉、页脚、页码、侧边栏）；`text_diff.py` 将 `are_semantically_equivalent_text()`（日期/货币/全半角标点/勾选符号规范化）和列表前缀差异降级为 `low / informational`。
4. **视觉通道低 DPI + 尺寸缩放归一化 + 仿射配准掩盖真实位移与规格偏差（高危）**：
   - `visual.py` 在 `RENDER_DPI = 96` 下运行，使用 `SSIM_CONTENT = 0.97`、`MEAN_ABS_CONTENT = 4.0`、`pixel_threshold = 22`、`_BORDER_IGNORE_PX = 4`、`ssim_id >= 0.992` 早退；当两页尺寸差 `<= 1.25×` 且纵横比差 `<= 1.15×` 时用 `cv2.resize` 强制拉伸对齐；使用 ORB+RANSAC+ECC `warpAffine` 与 `0.82–1.22` 内容边界缩放归一化；`native_roi_fast` 对健康原生页对跳过全页视觉检查。
5. **跨页面尺寸差异时坐标按比例归一化（中–高危）**：
   - `text_diff.py::_normalized_shift()` 在页面宽高差 `> 2.0 pt` 时将 `(x, y)` 按页面宽高归一化，掩盖了真实绝对位置偏移。
6. **内嵌大图 `128–256 px` 缩略图比对（高危）**：
   - `graphics.py` 对 `> 4M px` 内嵌图压缩至 `256 px` 缩略图 + `dHash` 比对，会稀释 600 DPI 条款光栅或印章中的局部细微差异。

### 3.2 11 项严格核验维度能力矩阵（代码依据与真实边界）

| # | 核验维度 | 当前能力状态 | 代码依据 | 实际能力边界 / 漏检风险 | 风险评级 |
|---|---|---|---|---|---|
| 1 | **页面规格**（B5 尺寸、五盒、方向、旋转） | **`PARTIAL`** | `objects.py` 检查 MediaBox/CropBox/TrimBox/BleedBox/ArtBox 与旋转 | 无专门 **ISO B5（`708.65×498.90 pt` / `498.90×708.65 pt`，允许 `±1.5pt` 浮点误差）** 合规校验器；`page_geometry` 差异在 `engine.py` 与前端被隐藏；`visual.py` 强制 `cv2.resize` 对齐 | **P0 严重** |
| 2 | **文档结构**（页数、页序、缺/多/错/重页） | **`PARTIAL`** | `match.py` 全局 DP 对齐 + `engine.py::evaluate_page_count_integrity` | `LAYOUT_REFLOW_PAGE_TOLERANCE = 2` 容忍重排少 `1–2` 页；页序重排在 `reflow.py` 中若文字一致易被折叠为非实质差异 | **P0 严重** |
| 3 | **文本内容**（汉字、字母、数字、标点、特殊字符、空格） | **`PARTIAL`** | `text_diff.py` 字符级 diff + `normalize.py` 关键数字保护 | `whitespace` 被排除；`are_semantically_equivalent_text()` 会将全半角标点、日期格式、列表编号差异降级为 `informational`；光栅页 600 DPI 单字依赖 OCR 或 V3.1 `ImageMask` | **P0 严重** |
| 4 | **字体样式**（字体、字号、字重、颜色、加粗、倾斜、下划线） | **`DEFECTIVE`（策略过滤）** | `extract.py` 提取 `font / size / color / flags`；`layout_health.py` 仅检红字/免责加粗丢失与字号跳变 | **`engine.py` 主动过滤 `font / color / style / formatting`**；`layout_health.py` 将宋体/黑体等同族字体互换视作噪声；**缺少原生下划线矢量-文本绑定比对** | **P0 严重** |
| 5 | **排版布局**（字距、行距、段距、对齐、缩进、换行） | **`MISSING / PARTIAL`** | `layout_health.py` 检重叠与裁切溢出；`text_diff.py` 仅按行比对 | 无确定性**字间距（char spacing）、行间距（leading）、段距、对齐方式、首行缩进、强制换行点**逐项对比器；`whitespace`/`formatting` 被过滤 | **P1 高** |
| 6 | **空间位置**（文本、表格、图片位置/尺寸/偏移） | **`DEFECTIVE`（策略过滤）** | `text_diff.py` 计算偏移；`graphics.py` 记录图像 bbox | **`position / visual_shift / global_margin_shift / image_shift` 全部被 `engine.py` 与前端隐藏**；页面尺寸不同时 `_normalized_shift` 比例归一化掩盖真实偏移 | **P0 严重** |
| 7 | **表格结构**（行列数、单元格、边框、线条、合并关系） | **`EXISTING / PARTIAL`** | `tables.py` + `vector_table.py`（单元格与矢量拓扑）+ `document_ai/evidence_fusion.py` | 单元格数值与内容覆盖完整；但 `table_pagination_shift` 被隐藏、表格边框线宽/颜色变化归入 `formatting`/`style` 易被过滤、无线框高密表（如 P07）依赖矢量对齐启发式 | **P1 高** |
| 8 | **图像元素**（Logo、印章、签名、插图、二维码、条码） | **`EXISTING / PARTIAL`** | `graphics.py`（SHA-256 + 128/256px 缩略图 + 144 DPI 红章）+ `ocr_qr.py`（QR）+ `objects.py`（SM2/SM3 签章） | `>4M px` 大图缩略图降采样至 `256 px` 易漏细微修改；无专门一维条形码（Code128/EAN）解码器（仅视觉比对） | **P1 高** |
| 9 | **矢量元素**（图形、线条、边框、颜色、几何形状） | **`PARTIAL`** | `graphics.py` 抽取矢量路径与颜色/填充 | 受 `visual.py` `96 DPI` 与 `native_roi_fast` 跳过全页光栅限制，细微 `0.5pt` 线条位置/线宽/灰阶变化可能漏检 | **P1 高** |
| 10 | **固定区域**（页眉、页脚、页码、合同编号、固定模板） | **`DEFECTIVE`（主动剥离）** | `chrome_stripper.py` 识别页眉/页脚/页码 | **`chrome_stripper.py` 主动剔除重复页眉/页脚/页码**，导致固定模板边栏、页码错乱或合同编号页眉改动可能被降噪吞掉 | **P0 严重** |
| 11 | **视觉表现**（遮挡、重叠、裁切、缺失、新增、变形、异常留白） | **`PARTIAL`** | `layout_health.py`（重叠/裁切溢出）+ `visual.py`（96 DPI 热力图）+ `visual_prescreen.py`（150→240 DPI + 600 DPI ImageMask） | 核心引擎 `96 DPI` + 仿射配准 + `border_ignore=4px` + `native_roi_fast` 存在细微变形/边缘裁切/异常留白漏检风险；V3.1 视觉预筛未成为核心默认主链 | **P0 严重** |

### 3.3 坐标映射与前端可视化核验结论

- **原生文本/表格/字符级坐标（`[已实现]`）**：`char_bbox.py` 与 `RealPdfDualViewer.tsx` 已实现精确 PDF pt → 归一化百分比 → Canvas 双栏同步高亮框，支持五级低噪分层框（`2px` 实线樱桃红/品牌蓝、`1px` 虚线中性灰）。
- **Document AI ROI 坐标逆映射（`[已实现]`）**：`coordinate_chain.py` 已通过 0°/90°/180°/270° 旋转、非零 CropBox、留白/缩放与刚体仿射往返测试（误差 `< 0.05 pt`），非线性不可逆变换显式标记 Fail-Closed，并在 `DocumentAiEvidenceDrawer.tsx` 展示。
- **缺口**：核心引擎 `visual.py` 在仿射配准且未触发回退时，部分残差框坐标按 `96 DPI` 反推且与 `native_roi_fast` 跳过页存在覆盖空档。

### 3.4 针对性整改方案（分阶段执行，严守 42 核心文件保护边界）

> **重要工程边界声明**：由于上述 6 项核心过滤/容差全部位于 42 个冻结受保护文件（`backend/app/services/pdf_compare/*`）内，本轮严格遵守保护红线**未擅自修改**。建议按以下三步经授权解锁后实施：

1. **阶段 A（P0 · 新增显式模式 `compareMode = strict_b5_policy`，不影响普通通用文档兼容模式）**：
   - 在 `pdf_compare/engine.py` 引入显式严格开关 `strict_policy_baseline=True`（当 `documentType == "policy_contract"` 且 `compareMode == "strict_b5_policy"` 启用）：
     - 禁用 `_LAYOUT_SHIFT_KINDS` 与 `_FORMAT_DIFF_KINDS` 过滤，原样输出字体、字号、字重、颜色、位置偏移与页面几何差异；
     - 将 `LAYOUT_REFLOW_PAGE_TOLERANCE` 归零（任何 1 页增删/重排/重复立即报 `blocker`）；
     - 禁用 `chrome_stripper.py` 页眉/页脚/页码剥离与 `are_semantically_equivalent_text()` 语义清洗（全半角、空格、标点、编号变更一律检出）；
     - 禁用 `native_roi_fast` 跳页、禁用 `cv2.resize` 页面拉伸归一化与 ORB/ECC 仿射消除偏移，强制输出配准前原始视觉差异；
     - 新增 **ISO B5 规格强制核验器**（校验基准与目标页均符合 `708.65×498.90 pt` / `498.90×708.65 pt` ± `1.0 pt`、`rotation`、`MediaBox/CropBox` 一致性）。
2. **阶段 B（P1 · 精度升采样与排版细粒度检测器）**：
   - 将 `strict_b5_policy` 下的视觉主通道接入 V3.1 **`imagemask_comparator.py`（600 DPI 1-bit 零降采样 XOR）** 与 **`visual_prescreen.py`（150 DPI 预筛 + 240/300 DPI 复核 + 微墨迹双通道）**；
   - 新增确定性 **排版度量检测器**（基于 PyMuPDF `rawdict` 字符坐标比对字间距、行距、段距、对齐/缩进、换行点及文本下方 `0.3–2.0 pt` 矢量下划线）；
   - 补齐离线轻量一维条形码解码与校验。
3. **阶段 C（P1 · 前端严格模式透出）**：
   - 在 `pdfCompareHelpers.ts` 中依据任务 `compareMode === "strict_b5_policy"` 放行全部字体/样式/位置/页眉页脚差异卡片，并在 `RealPdfDualViewer.tsx` 侧边栏增加「版式/样式」独立筛选维度。

---

## 4. 专项四：全格式对比任务主动停止与取消机制架构与接口契约

本轮已**完整编码落地并验证通过**覆盖全系统所有格式（**PDF、图片 PNG/JPEG/BMP/TIFF/WebP、TXT/LOG、Markdown、JSON、XML、YAML、CSV、多语言代码**）的统一前后端真实任务取消机制。

### 4.1 统一架构设计（零新增 DB 表、零新增依赖、零修改 42 核心文件）

```mermaid
flowchart LR
    UI["前端统一停止组件<br/>StopCompareButton.tsx<br/>(PDF工作台 / 保单门禁 / 多格式工作台 / 任务中心 / 最近抽屉)"]
    API1["POST /api/v1/compare/tasks/{id}/cancel<br/>(统一多格式入口)"]
    API2["POST /api/v1/pdf-compare/tasks/{id}/cancel<br/>(PDF 专有入口)"]
    Auth["RBAC + CSRF + 任务归属权校验<br/>enforce_cancel_permission()"]
    Reg["通用取消协调中心<br/>compare_platform/cancellation.py<br/>TASK_CANCELLATION_REGISTRY"]
    Native["原生多格式异步池 (_NATIVE_EXECUTOR)<br/>future.cancel() + TaskCancellationToken<br/>协作检查点 (text/image/md/structured/code)"]
    Pdf["PDF 隔离子进程池 (pdf_compare_store)<br/>future.cancel() + terminate_process_tree + kill<br/>临时文件清理 + CompareTaskRow 同步"]
    DocAI["Document AI 伴随任务取消传播<br/>cancel_task_document_ai()<br/>远端不可中断调用标记 CANCEL_REQUESTED + 迟到隔离"]
    DB["原子终态守卫 (SQLite / MySQL)<br/>status='cancelled' / verdict='INCOMPLETE'<br/>绝不覆写已取消或已完成任务"]
    Audit["结构化审计落库<br/>COMPARE_TASK_CANCELLED / UNIFIED_COMPARE_TASK_CANCELLED"]

    UI --> API1
    UI --> API2
    API1 --> Auth
    API2 --> Auth
    Auth --> Reg
    Reg --> Native
    Reg --> Pdf
    Pdf --> DocAI
    Native --> DB
    Pdf --> DB
    DB --> Audit
```

### 4.2 核心模块与代码位置

| 层次 | 文件 | 核心能力 |
|---|---|---|
| **后端通用取消核心** | [`backend/app/services/compare_platform/cancellation.py`](../backend/app/services/compare_platform/cancellation.py) | `TaskCancelledError`、`TaskCancellationToken`、`CompareTaskCancellationRegistry`（含 `future.cancel()` 排队撤销、子进程树终止、有界墓碑防先取消后启动竞态、临时文件与清理钩子回收）、`enforce_cancel_permission()`（管理员任意取消，非管理员仅可取消本人发起或遗留无主任务，越权 `403`） |
| **原生多格式协作取消** | `backend/app/services/compare_engines/{base_native,text_engine,structured_engine,image_engine,markdown_engine,code_engine}.py` | 全部 5 套原生引擎能力声明升级为 `supportsAsync=True, supportsCancel=True`；新增向后兼容参数 `cancel_check`，在解码、行比对、结构解析、图像逐 64 行像素扫描、热力图编码等阶段执行零开销协作检查 |
| **统一多格式异步调度与恢复** | [`backend/app/services/compare_platform/service.py`](../backend/app/services/compare_platform/service.py)、[`backend/app/main.py`](../backend/app/main.py) | `POST /api/v1/compare/tasks?async=true` 对全部原生引擎真实异步入队并返回 `202`；Worker 原子抢占 `queued → running`，`finally` 必然释放 `acquire_execution_slot()` 并发配额与注册表句柄；终态原子守卫杜绝迟到结果覆写 `cancelled`；`recover_interrupted_unified_compare_tasks()` 在服务启动时自动收敛重启中断的孤儿任务 |
| **PDF 取消加固与 Document AI 传播** | [`backend/app/services/pdf_compare_store.py`](../backend/app/services/pdf_compare_store.py)、[`backend/app/services/compare_engines/pdf_engine.py`](../backend/app/services/compare_engines/pdf_engine.py)、[`backend/app/api/v1/pdf_compare.py`](../backend/app/api/v1/pdf_compare.py) | 修复原 `task_lease.request_cross_replica_cancel` 大小写状态不匹配导致 MySQL 下跳过本地子进程清理的缺陷；支持排队 `Future` 撤销 + 子进程树强杀 + 临时文件（`_compare_*.tmp.*`）清理 + **向伴随 Document AI 任务传播 `cancel_task_document_ai()`**（对在途远端模型 HTTP 请求标记 `CANCEL_REQUESTED` 并返回透明说明 `externalCancelNote`，避免远端叠加推理）+ 同步更新关联 `compare_tasks` 行 |
| **前端统一交互组件** | [`src/components/StopCompareButton.tsx`](../src/components/StopCompareButton.tsx)、[`src/utils/compareApi.ts`](../src/utils/compareApi.ts) | 遵循 `DESIGN.md`（`.wb-btn-danger-ghost`、`3px` 微倒角、樱桃红 `#D2042D`、`≥12px`、防连点 `cancelling` 态），全格式共享同一按钮与交互语义 |
| **多格式 & PDF 工作台接入** | [`src/components/MultiFormatWorkbench.tsx`](../src/components/MultiFormatWorkbench.tsx)、[`src/App.tsx`](../src/App.tsx)、[`src/components/RealPdfDualViewer.tsx`](../src/components/RealPdfDualViewer.tsx)、[`src/components/PolicyReleaseGateBanner.tsx`](../src/components/PolicyReleaseGateBanner.tsx)、[`src/components/GenericPdfOverviewStrip.tsx`](../src/components/GenericPdfOverviewStrip.tsx)、[`src/utils/pdfCompareHelpers.ts`](../src/utils/pdfCompareHelpers.ts) | 非 PDF 工作台全面切换 `?async=true` + 实时轮询 + `AbortController` + 序号围栏；PDF 与多格式工作台运行期间均展示「停止对比」按钮；停止后前端/后端/DB/任务中心/最近抽屉状态统一为 `cancelled`（Fail-Closed 判定 `INCOMPLETE / 已停止`，绝不误判一致）；支持一键「重新比对」且处理提交在途停止竞态与已完成竞态 |

### 4.3 边界场景与数据完整性保障

| 边界场景 | 实际处理策略 |
|---|---|
| **重复点击取消** | 前端 `cancelling` 态立即置灰防连点；后端严格幂等，返回 `200` + `outcome: "already_cancelled"` |
| **任务完成与取消竞态** | 数据库采用条件更新 `WHERE status IN ('queued','running')`；若任务已先落库 `succeeded`，取消返回 `outcome: "already_terminal"` 并如实保留已完成结果；若取消先落库 `cancelled`，后台迟到结果被丢弃，**绝不覆写为 `succeeded`** |
| **提交在途即点击停止** | 前端中止 HTTP 请求并记录 `cancelRequested`；若后端实际已受理并返回 `taskId`，前端收到响应后自动补发 `POST .../cancel` |
| **无法立即中断的外部模型调用** | Document AI 伴随任务正在远端模型机执行 HTTP 推理时，标记 `CANCEL_REQUESTED`、记录 `externalCancelNote`、保持 `remoteBusyUncertain` 保护防叠加提交，并在回包时经 fencing token 丢弃迟到证据 |
| **服务重启 / 异常崩溃** | 启动 lifespan 同时执行 `recover_interrupted_compare_tasks()`（PDF）与 `recover_interrupted_unified_compare_tasks()`（全部原生多格式），将残留 `queued`/`running` 任务收敛为 `failed / INCOMPLETE` |
| **越权取消 / 无 CSRF** | `viewer` 被路由 RBAC 拒绝（`403`）；非管理员跨账号取消他人任务被 `enforce_cancel_permission()` 拒绝（`403`）；Cookie 会话缺失 `X-CSRF-Token` 被拒绝（`403`）；合法取消记录 `COMPARE_TASK_CANCELLED` / `UNIFIED_COMPARE_TASK_CANCELLED` 审计日志 |

---

## 5. 验证矩阵、性能评估与剩余风险清单

### 5.1 本轮自动化验证结果（100% 本地实测）

- **新增后端取消专项测试**（[`backend/tests/test_unified_compare_cancellation.py`](../backend/tests/test_unified_compare_cancellation.py)，`7/7 PASS`）：覆盖全 6 引擎能力声明、8 类原生格式 `?async=true` 异步全流程、待执行队列 `Future` 撤销、协作式执行中取消 + 槽位释放 + 防迟到覆写、重复取消幂等、完成-取消竞态、4 角色 RBAC/CSRF/跨用户 `403` + 审计日志、PDF 取消传播 Document AI + 临时文件清理 + `CompareTaskRow` 同步、服务重启恢复。
- **后端多维度全量回归（`252 passed, 0 failed`）**：
  - 套件 A（取消专项 + 多格式平台 + 5 套原生引擎 + RBAC/CSRF + OpenAPI 124 路由 + 耗时一致性 + PDF 可靠性 + 首页聚合）：**`80 passed, 0 failed`**（`51.54s`）
  - 套件 B（Document AI V2/V3/V3.1 全量 + V3.1 最终门禁 + 600 DPI ImageMask RSS 对照 + 内网验收工具）：**`91 passed, 0 failed`**（`169.41s`）
  - 套件 C（核心 PDF 比对 + 视觉/大图精度 + 保单字段 + 语义差异 + D1 终裁护栏）：**`81 passed, 0 failed`**（`45.17s`）
- **前端全量校验（`npm run check`）**：`tsc --noEmit` **0 错误**；**`122/122` 单元测试 PASS**（含新增 [`src/utils/compareCancel.test.ts`](../src/utils/compareCancel.test.ts) 与 `u1DesignGovernance.test.ts`）；`vite build` 生产构建通过（`4.64s`）。
- **核心保护与安全核验**：42 个受保护核心文件 **`0` 字节修改**（`git ls-tree` 聚合 SHA-256 `E40A944EF72CA9969B9B5B19E9ABD7307CA5C1B3662031DD2CE073CAB74BACEE`）；历史离线部署包（`dist-offline/docai-v3-rc/`）保持原样未改动。

### 5.2 性能影响评估（含 2026-12-31 后续实测纠偏）

> **实测数据纠偏说明**：本节原初版给出“每 64 行检查 `< 0.05%` 理论开销”估算。在后续专项分支 `feat/pdf-strict-verification-engine` 通过 [`scripts/benchmark_strict_pdf_and_cancel.py`](../scripts/benchmark_strict_pdf_and_cancel.py) 开展 5 次重复实测（`LOCAL_WINDOWS_SYNTHETIC`，归档于 [`docs/benchmarks/strict_pdf_and_cancel_local_windows.json`](benchmarks/strict_pdf_and_cancel_local_windows.json)），真实数据如下：
> - **`image_v1`（1024×1024 PNG，每 64 行检查）**：`106.98 ms → 102.18 ms`（`-4.48%`，在调度抖动范围内，开销可忽略）；
> - **`text_v1`（10,000 行文本逐行循环检查）**：`227.63 ms → 256.78 ms`（**`+12.81%`** 实测开销，取代原 `<0.05%` 理论估算）；
> - **协作式停止延迟**：线程内 `cancel() → 退出` 为 **`1.33 ms`**；真实跨 OS 进程（共享 SQLite WAL 轮询）实测 `<1.5s` 停止。
> - **核心严格核验落地**：原 5.3 第 1 项待授权解锁的 6 项容错冲突已在有限授权（仅改 5/42 核心文件）下完成严格模式专项落地，详见 [`docs/PDF_STRICT_VERIFICATION_ENGINE_REPORT.md`](PDF_STRICT_VERIFICATION_ENGINE_REPORT.md)。

- **异步响应与资源释放**：非 PDF 大图/大文件不再阻塞 FastAPI HTTP Worker 线程；任务取消后立即释放 `BoundedSemaphore` 执行槽位与子进程内存，有效避免 4C8G 主机因无效后台任务堆积产生资源耗尽。

### 5.3 剩余风险与待授权事项

1. **严格 B5 保单核验策略冲突待授权解锁**：6 项过滤/容差机制（版式/字体/颜色过滤、页数容差、页眉页脚剥离、`96 DPI` 与仿射配准、`256 px` 大图缩略图、语义等价清洗）位于 42 个受保护核心文件内，本轮严格未改，需在评审确认后解锁按 `strict_b5_policy` 专项实施。
2. **真实内网 PaddleOCR-VL-1.8 / PP-OCRv5 契约与性能未实测**：维持 `API_CONTRACT_VERIFIED = BLOCKED`、`REAL_MODEL_PERFORMANCE = DEFERRED`、`PRODUCTION_READY = NO`。
3. **离线部署包按要求继续冻结**：维持 `OFFLINE_PACKAGE_BUILD = DEFERRED_BY_OWNER`，待全部改造与内网门禁收敛后统一重新打包。

# IntelliDiff 核心 PDF 严格合同核验引擎、全分辨率确定性视觉治理与跨进程任务取消专项交付报告

> **专项分支**：`feat/pdf-strict-verification-engine`（基于 `feat/docai-v3-profiler-precision-verification` `77be2eb4faadc198d9af5530a59945866775c618`）  
> **核心授权范围**：42 个受保护核心文件中仅受控修改 **5 个直接相关文件**，其余 **37 / 42 文件保持字节级不变**（含 `execution_governance.py`、`visual.py`、`chrome_stripper.py`、`session.py`、`ocr_qr.py` 及全部 8 个 `ground_truth/baseline/*` 文件）  
> **停靠状态**：`OFFLINE_PACKAGE_BUILD = DEFERRED_BY_OWNER` · `API_CONTRACT_VERIFIED = BLOCKED` · `REAL_MODEL_PERFORMANCE = DEFERRED` · `REAL_BUSINESS_ACCURACY = DEFERRED` · `PRODUCTION_READY = NO`

---

## 一、核心保护文件有限解锁审计与指纹追踪

### 1.1 修改前后指纹对照（LF 归一化 SHA-256）

- **原始 42 文件聚合 SHA-256（基线 `77be2eb`）**：`1885443B97ED2631CE4687B9FCCF5E05B794538C8A9356204E1364B468890BE6`
- **候选 42 文件聚合 SHA-256（仅 5 文件受控修改）**：`EB5FA3B806389A0B83972C2557F248C4DDC46CB8E92F808F446ED4B64B7095E7`
- **未修改保持字节级不变**：**37 / 42**（`backend/tests/test_document_ai_v3_acceptance_gates.py` 强制门禁校验 37 个未授权文件零字节修改）

| 授权修改文件 | 修改前 SHA-256（前 16 位） | 修改后 SHA-256（前 16 位） | 变更规模 | 必要性与容错模式兼容性 |
|---|---|---|---|---|
| `backend/app/services/pdf_compare/routing.py` | `773208792b8d972c` (9,933 B) | `d96329990ddba23a` (10,909 B) | +25 行 | 新增 `VerificationMode(TOLERANT/STRICT)` 与 `normalize_verification_mode()`；默认 `tolerant` 完全兼容既有 `CompareMode` |
| `backend/app/services/pdf_compare/extract.py` | `0a818c520c5c84c6` (68,483 B) | `89357e2c61d977d9` (70,658 B) | +48 行 | 提取 `pageBoxes`（`MediaBox`/`CropBox` 及显式 `TrimBox`/`BleedBox`/`ArtBox`、`/UserUnit`、有效旋转）与 `italic` 标志；不影响 `fp_v2` 与容错路径 |
| `backend/app/services/pdf_compare/text_diff.py` | `67402413ce7c2396` (50,064 B) | `2a2e4e820a4e60b1` (54,670 B) | +163/-62 行 | 新增 `strict_mode: bool = False`（默认关闭）；严格模式下禁用 `_normalized_shift`、页脚降级、语义等价清洗、列表前缀降级与跨页重排掩盖，引入 `1.5 pt` 绝对位移、`0.25 pt` 字号、斜体及原始/归一化双轨显示差异检查 |
| `backend/app/services/pdf_compare/graphics.py` | `00bb882c6d021d17` (112,683 B) | `57ed5748ce9da7a8` (114,905 B) | +49/-5 行 | 新增 `strict_mode: bool = False`；严格模式下 `_images_perceptually_similar` 禁用 `128–256 px` 缩略图/dHash/SSIM 放行、禁用锚点带位移掩盖并记录 `>1.5 pt` 图片位置/尺寸偏移 |
| `backend/app/services/pdf_compare/engine.py` | `fa08757ca6c15a86` (103,641 B) | `c5aa649b86bb79e3` (111,655 B) | +197/-37 行 | 接入 `verification_mode`/`document_profile`、策略指纹、`strict_policy.py`、`strict_visual.py`；严格模式关闭 `is_layout_shift_diff` 过滤、`LAYOUT_REFLOW_PAGE_TOLERANCE=0`、禁用 `ADAPTIVE_COMPARE` 短路与 `refine_semantic_diffs` 清洗，容错模式 100% 保持原行为 |

**新增独立外围模块（避免修改 `visual.py` / `chrome_stripper.py` / `session.py`）**：
- [`backend/app/services/pdf_compare/strict_policy.py`](../backend/app/services/pdf_compare/strict_policy.py)：独立可扩展 `DocumentSpecProfile` 注册表、五盒与 `/UserUnit` 规范核验、确定性字体/下划线/删除线/排版/边距/表框核验、原始与归一化双轨比对及策略缓存指纹 `build_strategy_fingerprint()`。
- [`backend/app/services/pdf_compare/strict_visual.py`](../backend/app/services/pdf_compare/strict_visual.py)：与 `DOCUMENT_AI_ENABLED` 完全解耦的确定性 V0–V3 视觉核验主链（复用 `document_ai.imagemask_comparator.compare_imagemask_open_docs()` 600 DPI 1-bit `ImageMask` + `150 DPI → 240/300 DPI` 防低分误判升级 + 配准前微墨迹双通道 + 大图原生解码像素校验 + 完整逐页 `dpiTelemetry`）。

---

## 二、双核验策略与独立文档规范体系（Phase 1–5）

### 2.1 双策略隔离与可扩展规范

- **策略隔离**：`verificationMode = tolerant`（历史默认兼容）与 `verificationMode = strict`（严格基准核验），由策略指纹 `build_strategy_fingerprint(mode, profile)` 贯通 Document AI 缓存命名空间（`orchestrator.py`），**严格模式绝不复用容错模式历史缓存结论**。
- **不与 B5 硬编码耦合**：独立 `DocumentSpecProfile` 注册表支持：
  - `none`（通用严格规范，无固定纸型约束）
  - `insurance_policy_b5_landscape`（ISO B5 横版 `250×176 mm` ≈ `708.66×498.90 pt`）
  - `a4_portrait`（`210×297 mm`）与 `a4_landscape`（`297×210 mm`）
  - `product_manual`（产品说明书规范）与 `policy_endorsement`（保险批单规范）
- **规格偏离非阻断**：目标或基准文档偏离目标规格（如 A4 误按 B5 核验）时明确输出 `page_geometry (document_spec_mismatch)` 证据并判 `FAIL`，同时**继续执行全部内容、版式与视觉核验**。

### 2.2 全链路策略贯通

- 手工 PDF 比对 API（`POST /api/v1/pdf-compare/tasks`）与 `pdf_compare_store.py`（同步、异步、暖子进程、一次性子进程全路径透传）。
- 统一多格式平台 PDF 引擎（`POST /api/v1/compare/tasks` 支持 `compareMode=strict` 或 `options.verificationMode/documentProfile`）。
- 批量核验链路（`POST /api/v1/batch/run` → `batch_runner.py` 写入 `job.config_json` → `batch_pipeline.py` / `batch_verify.py` / `batch_audit.py` 保留严格差异，不被 `is_layout_shift_diff` 过滤）。
- 统一终裁 `final_verdict.py` 与导出报告 `report_export.py`（严格模式任务保留全部 `layout`/`technical`/`page_geometry` 差异并输出策略标识，不改变历史容错任务语义）。
- 前端工作台（`ThreeWayUploadPanel.tsx` 新增「容错兼容 | 严格核验」与文档规范选择器，`RealPdfDualViewer.tsx` 与 `pdfCompareHelpers.ts` 在严格模式放行全部版式/字体/几何差异并渲染规格偏离徽章，遵循 `DESIGN.md` 零圆角/微倒角/樱桃红规范）。

---

## 三、跨进程任务取消与安全治理加固（Phase 7）

1. **真实跨进程取消（OS 进程 A ↔ 进程 B）**：
   - `TaskCancellationToken.set_db_cancel_probe()` 在原生异步执行器（`compare_platform/service.py`）中每 `0.25s` 轻量轮询共享 DB `compare_tasks.status == 'cancelled'`（同时每 `5s` 刷新 `updated_at` 存活心跳）。
   - `pdf_compare_store.py` 新增 `_is_cancelled_cross_process(db_engine, task_id)`，在暖子进程与一次性子进程等待循环中每 `0.5s` 检查共享 DB 取消标记，实现进程 B 写库即可终止进程 A 中的运行中 PDF 子进程。
2. **最小权限任务取消授权**：收紧 `enforce_cancel_permission()` —— 认证态下无主/历史遗留任务（`owner in {"", "legacy", "未署名复核人", "system", "compare"}`）**仅限 `admin` 管理员取消**，非管理员 `reviewer` / Service Account 返回 `403 forbidden`。
3. **多副本安全启动孤儿恢复**：修复 `main.py` 在 MySQL 环境下启动时无条件将其他存活副本正在运行的原生任务标为 `failed` 的缺陷；`recover_interrupted_unified_compare_tasks(session, stale_seconds=...)` 在 MySQL 下仅回收超过心跳超时的陈旧任务。
4. **严格目录边界与状态模型**：`_cleanup_task_temp_files()` 强制校验目录名匹配 `^PC-[0-9A-F]{8}$`；返回显式 `cancelState`（`stopped` / `terminating` / `cancel_requested` / `already_completed` / `remote_still_running`）与 `crossProcessSignalPersisted: true`，前端完整透出 `externalCancelNote`。

---

## 四、可复现本地基准实测与回归验证（Phase 8）

> **环境口径声明**：以下基准均在 `LOCAL_WINDOWS_SYNTHETIC`（Windows 10 / Python 3.11.9 / `DOCUMENT_AI_ENABLED=false`）下基于零 PII 合成 10 页 ISO B5 保单（4 页原生 + 6 页 1-bit `ImageMask` 条款页，含 P2 `+4 pt` 位移与 P10 `6×6 px` 小数点墨迹变更）实测生成，原始 JSON 归档于 [`docs/benchmarks/strict_pdf_and_cancel_local_windows.json`](benchmarks/strict_pdf_and_cancel_local_windows.json)。**真实内网银河麒麟 V10 4C8G 模型机推理性能与业务精度保持 `DEFERRED`，不以本地合成数据冒充。**

### 4.1 PDF 严格模式 vs 容错模式对比实测（3 次重复，零远程 AI）

| 实验组 | 结论 | 检出差异 | P50 耗时 (ms) | P95 耗时 (ms) | Python tracemalloc 峰值 (MB) | OS 进程 RSS 峰值 (MB) | ImageMask 命中 / 回退 | 高 DPI 复核升级 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **A · 容错兼容基线（有差异样本）** | `PASS`（漏检位移与微点） | `0` | `1,942.27` | `3,760.23` | `150.09` | `1,199.36` | `—` | `—` |
| **B · 严格模式 + ISO B5 规范（有差异样本）** | **`FAIL`（全检出）** | **`5`** | `2,807.79` | `3,102.33` | **`146.06`** | `1,246.27` | **`6 / 4`**（100% 条款页直走 1-bit） | **`3`**（所有一致原生页均升 240 DPI 确认） |
| **C · 严格模式 + ISO B5 规范（字节一致快路径）** | `PASS` | `0` | `294.69` | `297.09` | `0.19` | `937.30` | `—` | `—` |
| **D · 严格模式 + 通用无固定纸型（有差异样本）** | **`FAIL`（全检出）** | **`5`** | `2,675.05` | `2,702.96` | `146.06` | `992.50` | `6 / 4` | `3` |

### 4.2 协作式任务取消实测开销（纠偏早期 `<0.05%` 理论估计）

| 测试项 | 无 `cancel_check` P50 (ms) | 开启 `cancel_check` P50 (ms) | 实测开销 | 说明 |
|---|---:|---:|---:|---|
| `text_v1`（10,000 行文本逐行比对，5 次重复） | `227.63` | `256.78` | **`+12.81%`** | 密集循环内高频调用检查点存在可测开销，已如实披露替代旧文档 `<0.05%` 理论估算 |
| `image_v1`（1024×1024 PNG 像素比对，5 次重复） | `106.98` | `102.18` | **`-4.48%`** | 在操作系统调度抖动误差范围内，每 64 行检查开销可忽略 |
| 协作式取消响应延迟（`cancel()` → 线程退出） | — | — | **`1.33 ms`** | 本地线程内停止延迟；跨 OS 进程（`multiprocessing.spawn` 共享 SQLite WAL）实测 `<1.5s` 停止 |

### 4.3 全量自动化回归证据

- **后端新增严格模式专项测试**（`tests/test_pdf_strict_verification.py`）：**13/13 PASS**（覆盖规范注册表、B5/A4 规格、规格偏离不阻断内容检查、CropBox/旋转/`/UserUnit`、零页数容差增删重排、双模位移/字体/字号/斜体/颜色/矢量下划线与删除线/行距/原始空格与标点/页脚、解耦 `DOCUMENT_AI_ENABLED=false` 的 600 DPI 1-bit `ImageMask` 微点、大图拒绝缩略图放行、`final_verdict`/`batch_audit` 保留及手工/统一 API 贯通）。
- **后端新增跨进程与安全取消专项测试**（`tests/test_cross_process_cancellation.py`）：**4/4 PASS**（覆盖真实双 OS 进程 `multiprocessing.spawn` 跨进程取消、历史无主任务仅管理员可取消 `403/200`、多副本陈旧心跳孤儿恢复及 `PC-XXXXXXXX` 临时目录作用域边界）。
- **后端全量多套件回归（31 个测试文件）**：**`303 passed, 0 failed`**（22 套件 `234 passed` + 9 核心/RBAC/OpenAPI/视觉/保单/终裁套件 `69 passed`）。
- **前端全量校验（`npm run check`）**：`tsc --noEmit` **0 错误**；**`123/123` 单元测试 PASS**（含新增严格模式侧栏差异放行断言与 `u1DesignGovernance.test.ts`）；`vite build` 生产构建通过（`2.52s`）。
- **离线包与核心边界**：历史离线包 `dist-offline/docai-v3-rc/`（`full` `21BE301B...`、`upgrade` `81596900...`）原样未动；未新增数据库表/DDL、未新增第三方依赖。

---

## 五、最终停靠门禁状态表

| 门禁项 | 状态 | 依据 |
|---|---|---|
| `STRICT_PDF_CORE_UNLOCK_AUDIT` | `PASS` | 5/42 授权核心文件最小受控修改，37/42 字节级不变且受自动化门禁保护 |
| `DUAL_STRATEGY_AND_DOC_SPECS` | `PASS` | `tolerant`/`strict` 策略与 6 种独立文档规范贯通全链路与缓存指纹 |
| `STRICT_VISUAL_AND_IMAGEMASK_DECOUPLED` | `PASS` | `DOCUMENT_AI_ENABLED=false` 独立执行 600 DPI 1-bit `ImageMask` 与 V1/V2 防低分误判升级 |
| `STRICT_TYPOGRAPHY_AND_LAYOUT` | `PASS` | 字体/字号/斜体/颜色/矢量下划线与删除线/行距/边距/表框/原始双轨全绿 |
| `CROSS_PROCESS_CANCEL_CREDIBILITY` | `PASS` | 真实双 OS 进程取消、最小权限 `403/200`、多副本心跳孤儿恢复与目录安全边界全绿 |
| `CORE_ENGINE_REGRESSION` | `PASS` | 后端 31 套件 **303/303 PASS**，前端 **123/123 PASS** + `tsc` + `vite build` |
| `OFFLINE_PACKAGE_BUILD` | `DEFERRED_BY_OWNER` | 按要求继续冻结，历史离线包原样保留为 `HISTORICAL_ARTIFACT` |
| `API_CONTRACT_VERIFIED` | `BLOCKED` | 未直连内网真实 PaddleOCR 模型服务器 |
| `REAL_MODEL_PERFORMANCE` | `DEFERRED` | 未在公司内网银河麒麟 V10 4C8G 实机测得真实推理耗时 |
| `REAL_BUSINESS_ACCURACY` | `DEFERRED` | 未在公司内网使用真实完整授权保单集完成人工双盲核验 |
| `PRODUCTION_READY` | `NO` | 须待内网契约与真机验收完成后由负责人批准发布与统一离线打包 |

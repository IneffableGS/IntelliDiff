# IntelliDiff 开发日志（DEVLOG）

瑞智核芯 • 智核比对（RZCore · IntelliDiff / IDiff）

> **归档范围**：2026 年 11 月 13 日项目初始化至 2026 年 12 月 29 日，按上海时间**逐日倒序**排列（最新日期置顶）。  
> **单一权威说明**：本文件（DEVLOG.md）已将历史根目录 development-log.md、docs/development-log.md 及 `docs/devlog/2026-12-19.md` ~ `2026-12-22.md` 全部无损合并为唯一受 Git 版本控制的逐日工程流水；旧版功能和实测数据沿用当时版本与验证口径。  
> **状态标识**：已完成 · 已知限制通过（PASS WITH KNOWN LIMITATIONS） · 进行中 · 待验收/阻塞（BLOCKED） · 规划中 · 方案归档。

---

## 2026-12-31（周四）

### 全系统研发收口、PR #9/#10/#11 整合、`v1.1.0-rc.1` 主干发布候选基线确立与 Linux 离线部署候选包交付（`RELEASE_CANDIDATE_READY=YES · PRODUCTION_READY=NO · 42 核心 6 授权/36 零改`）

> 完成当前阶段全系统研发收口与多分支整合：将 PR #9（`fix/docai-audit-remediation`）、PR #10（`feat/docai-v3-profiler-precision-verification`）与 PR #11（`feat/pdf-strict-verification-engine`）按依赖关系自底向上通过 Merge Commit 无冲突合入 `main`（保留 `ai-studio-import` 为 `SUPERSEDED/ARCHIVE_ONLY` 不合并、不删除）。统一升级发布候选版本号至 `1.1.0-rc.1`（`package.json`、`backend/pyproject.toml`、`backend/app/core/config.py`、manifests 及 Git Tag `v1.1.0-rc.1`）；全面收敛 `AGENTS.md`、新增根目录 `CHANGELOG.md`、同步 `README.md` / `ROADMAP.md` / `ARCHITECTURE.md` / `ENGINEERING_KNOWLEDGE.md` / `docs/DEPLOY_OFFLINE_LINUX.md`（明确区分应用服务器与 PaddleOCR 模型服务器双机操作边界）及前后端「更新日志」条目 `RM-20261231-03`；在干净 `main` worktree 执行全量前后端回归并正式解除此前离线打包冻结限制，产出 `dirty=false`、`testsVerified=true` 的最新 Linux x86_64 全量包与增量升级包（保存至独立目录 `dist-offline/v1.1.0-rc.1/`，完整保留历史离线包字节不变）。明确停靠门禁：`INTELLIDIFF_CURRENT_RND=CLOSED`、`RELEASE_CANDIDATE_READY=YES`，而 `LINUX_REAL_ENVIRONMENT_ACCEPTANCE=DEFERRED`、`API_CONTRACT_VERIFIED=BLOCKED`、`REAL_MODEL_PERFORMANCE=DEFERRED`、`REAL_BUSINESS_ACCURACY=DEFERRED`、`PRODUCTION_READY=NO`。

### Strict PDF 核验精度收敛、P0 双轨页面映射修复、双模内容安全、全分辨率证据门禁与独立干净 Worktree 全量回归（`干净 Worktree 后端 42 套件 432/432 + 前端 124/124 全绿 · 6/42 授权核心 · 36/42 零字节不变 · 离线包继续冻结`）

> 在 `feat/pdf-strict-verification-engine`（承接 `08c839b`，Draft PR `#11`）上完成 P0「页码映射置信度不足，需人工复核」全链路根因修复与 10 项严格核验精度/安全性收敛。本轮新增 `match.py` 最小有限授权，**42 个受保护核心文件共受控修改 6 个**（`routing.py`、`extract.py`、`graphics.py`、`match.py`、`text_diff.py`、`engine.py`），**36/42 文件保持 0 字节不变**（含 `visual.py`、`fusion.py`、`execution_governance.py` 及全部 8 个冻结 `ground_truth/baseline/*` 基线），双口径指纹（Git Blob + 原始字节 SHA-256 + LF 归一化 SHA-256）完整建档；继续冻结离线包构建（`OFFLINE_PACKAGE_BUILD=DEFERRED_BY_OWNER`、`API_CONTRACT_VERIFIED=BLOCKED`、`REAL_MODEL_PERFORMANCE=DEFERRED`、`REAL_BUSINESS_ACCURACY=DEFERRED`、`PRODUCTION_READY=NO`）。详见 [`docs/PDF_STRICT_VERIFICATION_ENGINE_REPORT.md`](docs/PDF_STRICT_VERIFICATION_ENGINE_REPORT.md) 与 `ENGINEERING_KNOWLEDGE.md`（`EK-AI-12`）。

- **P0 页面映射准确性与严格双轨修复（`graphics.py`、`extract.py`、`match.py`、`text_diff.py`、`engine.py`、`RealPdfDualViewer.tsx`、`pdfCompareHelpers.ts`）**：修复 5 处造成不必要 `uncertain` 的根因——排除 `repeatedBgXrefs` 共享信笺底图对 `_page_visual_hash()`/`_asset_thumb_score()` 的污染；为全部图像（含 `>4MP` 与 `≤4MP` 1-bit `/ImageMask`）补齐 `rawStreamSha256`/`isImageMask` 与稀有主体资产锚点（`DF≤2` 注入 `asset:<sha16>`）及长文档倒排索引；为光栅条款页降权通用页眉权重；新增零 AI 有界确定性回退（F1 1-bit `ImageMask` XOR、F2 严格等重数重复页等价、F3 严格模式 Track A 物理页序 + Track B 内容关联双轨）；同步根治相邻页交换未释放、不等重数重复页打平强配、损坏页误判空白页与原生→扫描跨表示缺 dHash 4 处边界缺陷；前端透出 `pageMappingSummary` 徽章与具体页码/候选分值/回退路径诊断。
- **三层严格精度、双模内容安全、全分辨率证据诚实与快路径合规（`strict_policy.py`、`strict_visual.py`、`text_diff.py`、`engine.py`、`api/v1/*`、`batch_runner.py`）**：将严格容差收敛为三层分离（位置 `0.25pt` 检出 / `1.0pt` 中危；字号 `0.05pt` 检出 / `0.25pt` 中危，并防止 `fusion.py` 降级严格字号差异）；在零改 `visual.py` 前提下为容错模式接入 1-bit `ImageMask` 内容安全网（双模 100% 检出 9 类业务内容及 `1×1..6×6px` 微点/非字节对齐 `1203×848`/255-256 条带边界）；新增 `evidenceCoverageTier` 诚实分级（高分降采样无 V3 精确证明拒发 `PASS`）及 `rawDiffCount`/`distinctEventCount` 独立指标；快路径强制执行文档规范与对象自检；三 API 入口非法 `documentProfile` 统一返回 HTTP `400`，批量 `strict:` 指纹与历史容错隔离。
- **取消性能优化与原子 Worker Fencing（`cancellation.py`、`service.py`、`text_common.py`、`text_engine.py`）**：`compute_line_diff()` 接入每 256 行协作检查点；`_execute_native_async_task()` 引入 `_workerClaimId` 原子声明与条件更新，杜绝陈旧暂停 worker 覆写已恢复/取消任务；20 轮交错 A/B 复测 `text_v1` 取消开销收敛至 `+2.20%`（`image_v1 -1.46%`、协作停止 `1.241 ms`）。
- **干净 Worktree 独立全量回归与 48 页基准**：在独立隔离检出 `D:\IntelliDiff-clean-verify`（已验证清理）执行全量回归——后端 **42 套件 `432 passed, 0 failed`**（`395 + 37`, exit 0，含新增 19 场景页码映射 GT、阈值扫描、快路径 6 场景与 worker fencing）；前端 `npm run check` **`tsc` 0 错误、`124/124` PASS、`vite build 2.02s`**；48 页全结构合成保单（9 原生 + 34 1-bit `ImageMask` + 5 扫描 + 共享信笺）双模 **`48/48` 精确映射、0 误配、0 无意义复核**，严格模式 34/34 条款页 100% 命中 `ImageMask`（`19.63s` 优于容错 `21.99s`）。

### 核心 PDF 严格合同核验引擎、全分辨率确定性视觉主链、独立文档规范与跨进程任务取消安全加固（`303 后端测试 + 123 前端测试全绿 · 5/42 授权核心受控修改 · 37/42 字节级不变 · 离线包继续冻结`）

> 在基于 `feat/docai-v3-profiler-precision-verification`（`77be2eb`）创建的独立专项分支 `feat/pdf-strict-verification-engine` 上完成有限核心解锁授权下的严格核验引擎重构与跨进程任务取消加固。**42 个受保护核心文件仅受控修改 5 个直接相关文件**（`routing.py`、`extract.py`、`text_diff.py`、`graphics.py`、`engine.py`），**37/42 文件保持字节级不变**（含 `execution_governance.py`、`visual.py`、`chrome_stripper.py`、`session.py`、`ocr_qr.py` 及全部 8 个 `ground_truth/baseline/*` 基线，由自动化门禁校验）；0 新增 DB 表/DDL、0 新增依赖、继续冻结离线包（`OFFLINE_PACKAGE_BUILD=DEFERRED_BY_OWNER`、`API_CONTRACT_VERIFIED=BLOCKED`、`REAL_MODEL_PERFORMANCE=DEFERRED`、`PRODUCTION_READY=NO`）。完整交付报告与本地基准数据归档于 [`docs/PDF_STRICT_VERIFICATION_ENGINE_REPORT.md`](docs/PDF_STRICT_VERIFICATION_ENGINE_REPORT.md) 与 [`docs/benchmarks/strict_pdf_and_cancel_local_windows.json`](docs/benchmarks/strict_pdf_and_cancel_local_windows.json)，同步更新 [`DESIGN.md`](DESIGN.md) 与 [`ENGINEERING_KNOWLEDGE.md`](ENGINEERING_KNOWLEDGE.md)（`EK-AI-11`）。

- **双策略隔离与独立可扩展文档规范（`routing.py`、`extract.py`、`strict_policy.py`）**：新增 `VerificationMode(tolerant | strict)` 与独立可扩展 `DocumentSpecProfile` 注册表（`none` / `insurance_policy_b5_landscape` / `a4_portrait` / `a4_landscape` / `product_manual` / `policy_endorsement`，不与 B5 硬编码耦合），完整提取 `MediaBox`/`CropBox` 及显式 `TrimBox`/`BleedBox`/`ArtBox`、`/UserUnit` 与有效旋转，规格偏离非阻断并继续内容核验；策略指纹 `build_strategy_fingerprint()` 注入 Document AI 缓存命名空间防止严格模式误复用容错缓存。
- **全分辨率确定性视觉主链与严格排版/原始双轨核验（`strict_visual.py`、`imagemask_comparator.py`、`text_diff.py`、`graphics.py`、`engine.py`）**：抽取零重开 `compare_imagemask_open_docs()` 将 600 DPI 1-bit `ImageMask` 比较器与 V1（150 DPI）→ V2（240/300 DPI）防低分误判升级、配准前微墨迹双通道、大图原生解码像素核验直接接入严格主链，完全解耦 `DOCUMENT_AI_ENABLED=false` 独立运行并输出逐页 `dpiTelemetry`；严格模式关闭 `is_layout_shift_diff()` 过滤、`LAYOUT_REFLOW_PAGE_TOLERANCE=0` 零页数容差、禁用缩略图近似与语义等价清洗，覆盖 `1.5 pt` 绝对位移、`0.25 pt` 字号、斜体、矢量下划线/删除线、行距/段距/边距/表框及原始全半角空格标点差异。
- **全链路后端、批量与前端产品化（`final_verdict.py`、`batch_*`、`pdf_compare_store.py`、`pdf_engine.py`、`report_export.py`、`ThreeWayUploadPanel.tsx`、`RealPdfDualViewer.tsx`、`pdfCompareHelpers.ts`）**：严格模式与文档规范全链路贯通手工 PDF、统一 `/api/v1/compare/tasks`、批量任务 `config_json`、终裁、报告导出与前端工作台，严格模式下侧栏放行全部版式/字体/几何差异且绝不重标历史容错任务。
- **跨进程任务取消与安全治理（`cancellation.py`、`service.py`、`pdf_compare_store.py`、`main.py`）**：落地共享 DB 节流轮询取消探测实现真实跨 OS 进程取消（`multiprocessing.spawn` 实测进程 B 取消进程 A 运行任务）、收紧无主/历史任务仅管理员可取消（非管理员 `403`）、修复 MySQL 多副本启动恢复误杀存活副本任务缺陷（`stale_seconds` 心跳过滤）、限定临时文件清理于 `^PC-[0-9A-F]{8}$` 目录边界，并新增显式 `cancelState` 状态契约。
- **全量验证与本地实测基准**：后端 31 个测试套件 **`303 passed, 0 failed`**（含新增 13 项严格模式 GT 测试与 4 项跨进程/安全取消测试）；前端 `npm run check` **`tsc` 0 错误、`123/123` 单元测试 PASS、`vite build` 通过**；实测 10 页 B5 合成样本严格模式 `FAIL` 全检出（容错漏检）、6/6 `ImageMask` 页直走 1-bit（Python 峰值内存 `146.06 MB` 低于容错 `150.09 MB`），并实测取消开销（`image_v1 -4.48%`、`text_v1 10k 行 +12.81%`、停止延迟 `1.33 ms`）纠偏旧文档理论估算。

### PDF DPI 策略审查、L1/L2/L3 48 页识别路径映射、B5 严格核验能力审查与全格式对比任务主动停止/取消机制落地（`252 后端测试 + 122 前端测试全通过 · 42 核心文件零侵入 · 离线包继续冻结`）

> 在 `feat/docai-v3-profiler-precision-verification`（承接 `bc1ac5d`）上完成四项专项审查与全格式真实任务取消机制全栈落地。**42 个受保护核心文件 0 字节修改**（`E40A944EF72CA9969B9B5B19E9ABD7307CA5C1B3662031DD2CE073CAB74BACEE`）、0 新增 DB 表/DDL、0 新增依赖、继续冻结离线部署包构建（`OFFLINE_PACKAGE_BUILD = DEFERRED_BY_OWNER`、`API_CONTRACT_VERIFIED = BLOCKED`、`PRODUCTION_READY = NO`）。权威技术手册沉淀于 [`docs/PDF_STRICT_AUDIT_DPI_TIERED_AND_CANCEL.md`](docs/PDF_STRICT_AUDIT_DPI_TIERED_AND_CANCEL.md) 并同步更新 [`DESIGN.md`](DESIGN.md)。

- **三项专项代码与基准保单审查**：① 完整盘点核心引擎、Document AI V3.1 与前端 PDF.js 共 11 处渲染/识别 DPI（`72 / 96 / 120 / 144 / 150 / 180–200 / 216 / 240 / 320 / 600 DPI`）及降采样风险（核心 `visual.py` `96 DPI`、`graphics.py` `256 px` 缩略图）；② 输出基于零 PII 结构画像（`REF-POLICY-001`）的 48 页完整页面/区域识别路径映射表与 Mermaid 决策流程图，明确区分 `[已实现]` 与 `[默认关闭 / 待内网验证]`；③ 逐项审查 ISO B5 严格保单核验 11 个维度，定位核心引擎内 6 处“默认业务语义容错/过滤”与严格基准核验标准的策略冲突，形成分级差距清单与 `strict_b5_policy` 三阶段整改方案（严守 42 核心文件保护边界未擅自修改）。
- **全格式统一真实任务取消机制（后端 + 前端）**：新增通用取消协调模块 [`backend/app/services/compare_platform/cancellation.py`](backend/app/services/compare_platform/cancellation.py)（`TaskCancellationToken`、`CompareTaskCancellationRegistry`、排队 `Future` 撤销、子进程树终止、有界墓碑、临时文件清理及 `enforce_cancel_permission()` 任务归属/管理员权限校验）；全部 5 套原生引擎（`text_v1`、`structured_v1`、`image_v1`、`markdown_v1`、`code_v1`）升级支持 `supportsAsync=True / supportsCancel=True` 与阶段协作取消检查点；`UnifiedCompareService` 支持全格式 `?async=true` 真实后台执行、并发槽位释放、原子终态守卫（防止迟到结果覆写 `cancelled`）与服务重启孤儿恢复（`main.py` lifespan）；修复 `pdf_compare_store.py` 取消链路并新增伴随 Document AI 取消传播（`cancel_task_document_ai` + 远端不可中断调用透明说明）、临时文件清理与关联 `CompareTaskRow` 同步；前端新增 `DESIGN.md` 统一 `StopCompareButton.tsx` 挂载至 PDF 工作台（侧栏进度头、保单准出横幅、通用概览条、历史恢复卡）与全格式工作台（`MultiFormatWorkbench.tsx` 全面切换 `?async=true` 轮询与停止）。
- **全量验证与回归**：后端三组回归（取消 7 项专项 + 多格式平台 + RBAC/CSRF + OpenAPI 124 路由 + PDF 可靠性 + Document AI V2/V3/V3.1 + 核心 PDF/视觉/保单字段/终裁护栏）共计 **`252 passed, 0 failed`**；前端 `npm run check` **`tsc` 0 错误、`122/122` 单元测试 PASS（含 `compareCancel.test.ts` 与 `u1DesignGovernance.test.ts`）、`vite build` 通过**。

### IntelliDiff Document AI V3.1：独立可信性审计（`AUD-V31-01`~`12`）、600 DPI 1-bit `ImageMask` 精确低资源引擎、人为隐私遮盖事实修正与研发质量收敛（`PASS WITH CONDITIONS · OFFLINE_PACKAGE_BUILD=DEFERRED_BY_OWNER · API_CONTRACT_VERIFIED=BLOCKED · PRODUCTION_READY=NO`）

> 在 `feat/docai-v3-profiler-precision-verification`（承接 `8c59198`）上开展零信任独立事实审计、确定性算法加固与研发质量收敛。**42 个受保护核心文件 0 字节修改**（`E40A944EF72CA9969B9B5B19E9ABD7307CA5C1B3662031DD2CE073CAB74BACEE`）、0 新增 DB 表/DDL、0 新增第三方依赖、默认全量保持关闭；**严格遵循本轮冻结要求未重建任何 Linux 离线部署包**（历史 `8c59198` 离线包原样保留并标记为 `HISTORICAL_ARTIFACT / NOT_CURRENT_HEAD`）。同步更新权威手册 [`docs/DOCUMENT_AI_V3_ARCHITECTURE_AND_BENCHMARK.md`](docs/DOCUMENT_AI_V3_ARCHITECTURE_AND_BENCHMARK.md)、工程知识库 `EK-AI-10`、`ROADMAP.md` 与更新日志 `RM-20261231-02`。

- **在线执行链贯通与 12 项审计缺陷收敛（`AUD-V31-01`~`12`）**：在 `orchestrator.py` 补齐 `_run_live_prescreen_and_template_prior()`，将 L1-B 视觉预筛、600 DPI `ImageMask` 比较器、已批准 `DocumentProfileStore` 模板先验、C0/C1/C2/C4 缓存以及 `manualReviewUnits` / `visualPrescreenResults` / `docSha256` 全量贯通至在线执行与 `fuse_deterministic_and_ai_evidence()`；补齐 `service.py` 模型权重/版面/产线/上下文缓存指纹与 `persistent_cache.py` 磁盘配额 LRU 驱逐；接线 `roi_renderer.py` / `router_v2.py` 的紧凑单行 `fine_numeric_boost`（320 DPI）、`pad_px`、`allow_safe_direct_xobject`、`affine_2x3`、`build_comparable_roi_pair` 与同行水平合并（`64pt`）；前端 `DocumentAiEvidenceDrawer.tsx` 补齐 `activeTaskIdRef` 跨任务防竞态与视觉预筛/模板匹配/ROI 坐标展示；静态加固离线打包门禁并完善 T1 只读契约脚本 `--probe-use-layout-false`。
- **600 DPI 1-bit `ImageMask` 高精度低资源引擎与微墨迹防线（`imagemask_comparator.py`、`visual_prescreen.py`）**：针对 34/48 页 600 DPI `6066×4291` 1-bit 光栅条款页，落地五重可见语义等价验证（几何/CropBox/旋转、共享信笺底图原始流与 CTM/SMask、矢量遮挡、内容流填色/ExtGState/裁剪、原生叠加文本）→ Stage 0 压缩流 SHA-256 → Stage 1 256 行分条打包 1-bit XOR（极性规范化，零 RGB 展开，不可证明即 Fail-Closed 回退可见渲染），实测捕 `4×4px`（0.48pt）单小数点较 600 DPI RGB 提速 **`2.28×`**（`438ms` vs `1,000ms`）、峰值内存降 **`95.85%`**（`9.71 MB` vs `234.20 MB`）；`visual_prescreen.py` 新增高对比度微墨迹双通道（`min_micro_ink_px=2`）、辅筛 SSIM（`ssimUsedAsSoleCriterion=False`）与显式分辨率覆盖边界。
- **人为蓝色遮盖事实修正、伪列增广匈牙利匹配与精确 Decimal/标识符加固（`profiler.py`、`evidence_fusion.py`）**：明确用户人为蓝色隐私遮盖非正常生产业务特征，移除蓝色遮盖产品逻辑与 UI 文案（保留通用颜色无关的不透明矢量盖字检测），澄清历史 27/27 `MANUAL_REVIEW` 均属人为遮盖（排除后 181 非遮盖区域为 `75 L1_NATIVE / 67 L1_VISUAL / 39 L2_OCR / 0 L3 / 0 非遮盖复核`，27 区域单列保持 `UNVERIFIABLE_PRIVACY_MASKED`），显式标注 `templateReusePotential` 为启发式指数；升级 `(n_live, n_tpl + n_live)` 伪列增广匈牙利算法消除普通 A4 文档 `0.70` 误配；`evidence_fusion.py` 修复多数值文本逐项 `Decimal` 比较、精确标识符前导零保护、非法千分位拦截、日期防年份截断及表头单位变更强检。
- **28 场景 Dev/Holdout GT 套件、严格隔离 A–G 消融与全量回归（`perf_v3_benchmark.py`、`test_document_ai_v31_audit_and_optimizations.py`）**：28 场景合成 GT（Dev 12 / Holdout 16，覆盖 L1/L2/L3 候选/复核）召回率/精确率/关键字段/路由均为 `1.000`；严格隔离 A–G 消融（`SIMULATED_MOCK`）分离 E（6 次调用）与 F（5 次调用，较 B `-75.0%`、像素 `-83.6%`）并实证 G 组模板先验独立价值（`templateTableHeaderPreserved=True`、`templateDirectL3TableUnits=2` vs F 组 `False / 0`）；后端 23 套件全量回归 **`223 passed, 0 failed`**、前端 `npm run check` **`119/119 PASS`** + `tsc` 0 错误 + `vite build` 通过；真实内网模型契约、推理耗时与业务精度继续严格停靠 `DEFERRED`。

### IntelliDiff Document AI V3：基准文档画像、确定性双轨核验、五级语义 ROI、C0–C4 多级缓存与 Decimal 证据融合（`PASS WITH CONDITIONS · 内网实机与契约门禁 DEFERRED`）

> 在基于 `fix/docai-audit-remediation`（`f3a72b7`，继承 `main` `eb2adea` + 12 项审计修复 `DEF-01`~`DEF-12`）衍生的独立专项分支 `feat/docai-v3-profiler-precision-verification` 上，完成 Document AI V3 文档智能精准核验全链路升级。**42 个受保护核心文件 0 字节修改**，0 新增数据库表/DDL，0 新增第三方 Python/npm/RPM 依赖，默认全量保持关闭（`DOCUMENT_AI_ENABLED=false`、`MODE=off`、`BATCH_ALLOWED=false`、`VL_ALLOWED_IN_SYNC=false`）。同步新增权威技术手册 [`docs/DOCUMENT_AI_V3_ARCHITECTURE_AND_BENCHMARK.md`](docs/DOCUMENT_AI_V3_ARCHITECTURE_AND_BENCHMARK.md)、工程知识库条目 `EK-AI-09` 及前后端「更新日志」条目 `RM-20261231-01`。

- **Phase 0/1 · 零 PII 基准文档画像、真实脱敏样本校准与 L0/L1-B 确定性视觉预筛（`profiler.py`、`visual_prescreen.py`、`scripts/profile_reference_pdf.py`）**：建立 gitignored `reference-corpus/` 隔离语料目录；对 48 页真实脱敏横版基准保单样本执行纯本地确定性剖析（零客户正文与截图外传），实证识别 9 页信笺底图叠加健康原生核心页、34 页 600 DPI 1-bit `ImageMask` 光栅条款页与 5 页纯图封面/隔页，据此修复 `TEXT_PRESERVE_IMAGES` 解码瓶颈（文本提取 `12,816ms → 61ms` 提速 **210×**，全文档 `20.6s → 7.73s`）、补齐无线框高密现金价值表与蓝颜料遮盖下层文本检测；建设基于 `linear_sum_assignment` 的模板匹配与漂移回退（`visualCheckRequiredOnTarget` 恒为 `True`）、XObject 安全直提与可见渲染分离、受限刚体平移配准（保留配准前后差异、矩阵、置信度与非重叠区）及 6×8 分块精确 SHA-256 视觉短接。
- **Phase 2/3 · 五级语义 ROI、七阶段可逆坐标链与统一 C0–C4 内容寻址缓存（`coordinate_chain.py`、`roi_renderer.py`、`persistent_cache.py`、`service.py`）**：升级 `R1_CHAR_NUM`~`R5_FULL_PAGE_CROSS` 五级语义 ROI 与视觉差异-表格/KV 边界吸附，实现 0°/90°/180°/270° 旋转、非零 CropBox、留白/缩放与刚体仿射的 7 阶段往返坐标链（误差 `<0.05pt`）及非线性不可逆显式 Fail-Closed；在单一 SQLite WAL 存储上扩展 `C0_DOC_PROFILE` / `C1_PAGE_EXTRACT` / `C2_REGION_ROI` / `C3_MODEL_INFERENCE` / `C4_COMPARE_EVIDENCE` 统一多级内容寻址缓存（含规范化像素指纹、尺寸/色彩空间、模型/版面/产线指纹、跨机构 `org_scope` 隔离与损坏自愈）。
- **Phase 4/5 · 动态路由集成、Exact `Decimal` 18 项保险关键字段融合与前后端产品化（`router_v2.py`、`evidence_fusion.py`、`orchestrator.py`、`api/v1/document_ai.py`、`rbac_policy.py`、`DocumentAiEvidenceDrawer.tsx`、`DocumentAiStatusPanel.tsx`）**：路由器支持 L1-B 像素一致短接、视觉差异语义 ROI、模板先验+漂移回退、复杂表直达 L3 与模型档位亲和排序；新增 `evidence_fusion.py` 严格基于 `Decimal` 精确比较 18 项金融保险字段（含中文大写金额、正负号、千分位、单位缩放、否定词极性与表格行列关联）并强制分离「实际差异 / 覆盖完整度 / AI 辅助可用性」三维状态；新增 5 条 RBAC 保护文档画像 API（OpenAPI 路由 `119 → 124`）及前端 `DESIGN.md` 直角风格画像与融合证据面板。
- **Phase 6 · A–G 受控消融实验、硬性门禁与离线打包安全加固（`perf_v3_benchmark.py`、`test_document_ai_v3_*.py`、`build_civs_offline_packages.py`）**：A–G 消融实测（`SIMULATED_MOCK`）相对全页双侧基线 B（20 次调用、`38,411,360 px`），候选 G 降至 **3 次调用（-85.0%，热缓存轮 0 次调用）**、**`653,598 px`（-98.3%）**，单页语义 ROI 相对整页降像素 **91.4%**，全部硬门禁与前后端回归 100% 通过；离线打包清单将 `reference-corpus` 列入禁止归档红线并纳入 `profile_reference_pdf.py`。真实内网模型契约、推理耗时与业务精度继续严格停靠 `DEFERRED` 门禁。

---

## 2026-12-29（周二）

### IntelliDiff × PaddleOCR-VL-1.8 独立全链路审计缺陷全量收敛（`DEF-01` ~ `DEF-12`）与候选离线包重构（`LOCAL_REMEDIATION_PASS / INTRANET_CONTRACT_GATE_BLOCKED`）

> 在基于 `main`（`eb2adea`）建立的独立隔离修复分支 `fix/docai-audit-remediation` 中完成独立审计检出的全部 12 项缺陷收敛（1 项升格 P0 安全阻断项、5 项 P1、5 项 P2、1 项 P3），严格保持 42 个受保护核心文件（`pdf_compare/*`、`execution_governance.py`、`ground_truth/baseline/*`）**0 字节修改**（聚合 SHA-256 `ECE8F46C662D018032DAE1403D14B7092A238C572F7D9329D10B7360BC7B453A`）、0 新增数据库表/DDL、0 新增第三方离线 wheel、生产默认全量关闭；同步沉淀工程知识库条目 `EK-AI-08`。

- **响应契约、错误码、缓存污染与 Single-Flight 租约加固（`DEF-01`、`DEF-02`、`DEF-10`）**：`normalizer.py` 强制校验 OCR/VL 必需与嵌套字段类型、数值范围与几何合法性，`_parse_error_code()` 严格拒绝布尔值/浮点/非法字符串并保留显式 `0.0` 置信度；`persistent_cache.py` 升级协议版本至 `norm-v3`，启动期清理历史污染缓存与 WAL 残留并拒绝写入空解析结果；`service.py` 用 `try/finally` 保证 Single-Flight 领导者全路径释放，修复 Schema 失败 `remote_invoked` 漏计，将 HTTP 400/422 归类 `INPUT_REJECTED`（不误触发全局熔断）并将 HTTP 429 归类 `SERVER_BUSY` 解析建议性 `Retry-After`。
- **P0 SSRF Fail-Closed 与传输层/跨语言网络异常治理（`DEF-04`、`DEF-03`、`DEF-09`、`DEF-07`）**：`security.py` 强制 `DOCUMENT_AI_ALLOWED_HOSTS` 为空时 Fail-Closed，拦截八进制/十六进制/整数 IPv4、内嵌凭据、公网及元数据地址，并执行 DNS 解析校验与 IP 连接绑定防 DNS Rebinding；`paddle_client.py` 迁移至既有离线 wheel `httpx.Client` 实现独立 Connect/Read/Write/Pool 超时、连接复用、有界流式响应读取与跨语言 `classify_network_exception()`（严格区分建连前失败与发送后超时/断连，不弱化 `remoteBusyUncertain`）；`config.py` 对 `DOCUMENT_AI_MAX_CONCURRENCY > 1` 显式降级为 `1` 并告警，同时废弃死配置 `DOCUMENT_AI_POST_TIMEOUT_COOLDOWN_SEC`。
- **同步孤儿治理、RBAC 探活统一与机构隔离闭环（`DEF-05`、`DEF-11`）**：`orchestrator.py` 新增 `claim_specific_queued_job()` 定向领取与同步准入预检，防止同步触发产生 `QUEUED` 孤儿占位或误领旧任务，并在启动恢复补扫 DB 历史孤儿；`api/v1/document_ai.py` 增加低于 Nginx 60s 的同步预算守卫与调用前释放 DB Session；统一 `GET /status?probe=true` 与 `POST /health-check` 为 `ADMIN_ONLY`；修复 `request.state.principal` 真实取值，贯通手工与自动触发 `org_scope` 并在缺失机构时回退 `task:<id>` 命名空间。
- **前端真实诊断态、能力边界诚实声明与离线打包收口（`DEF-08`、`DEF-12`、`DEF-06`）**：新增 `src/utils/documentAiReadiness.ts`（11 态就绪解析），`DocumentAiStatusPanel.tsx` / `DocumentAiEvidenceDrawer.tsx` 显式区分 HTTP 可达、档位未知/不匹配、远端不确定与 `TableBlock.rows` 边界并清除硬编码服务器路径与冲突规格口径；新增只读契约取证脚本 [`scripts/collect_paddle_contract_evidence.py`](scripts/collect_paddle_contract_evidence.py)；更新离线打包清单纳入 `verify_intranet_linux_mysql.py` 与取证脚本，同时从正式运行包排除纯研究目录 `services/document_ai/evaluation/`（保留在线依赖 `strategy/`），由干净提交构建 `dirty=false` 全量/升级候选包。
- **验证与门禁边界**：独立 HTTP Mock 38 项复测 **38/38 PASS**、Document AI 专项 **80/80 PASS**、前端 **119/119 PASS** + `tsc` 0 错误 + `vite build` 通过；因真实 `10.154.0.54` 服务端契约尚未取得，`API_CONTRACT_VERIFIED=BLOCKED`、真实内网/模型/精度/性能保持 `DEFERRED`、`PRODUCTION_READY=NO`。

---

## 2026-12-26（周六）

### IntelliDiff × Paddle Document AI 性能优化 V2 专项重构（`已知限制通过 / PASS WITH CONDITIONS · 内网实机性能验收 DEFERRED`）

> 独立专项分支 `feat/document-ai-performance-optimization`（基于 `main` `42b4e7a` / `v1.0.0-docai-off-rc1`），冻结核心目录 `backend/app/services/pdf_compare/*`、`backend/app/services/execution_governance.py` 与 `backend/tests/ground_truth/baseline/*` 保持 **0 字节修改**，零新增数据库表/DDL、零新增第三方离线 wheel；全量默认保持关闭（`DOCUMENT_AI_ENABLED=false`、`MODE=off`、`BATCH_ALLOWED=false`、`VL_ALLOWED_IN_SYNC=false`），并支持 `DOCUMENT_AI_PERF_OPT_ENABLED=false` 一键回退至 V1 策略。同步新增专项技术报告 [`docs/DOCUMENT_AI_PERF_V2_REPORT.md`](docs/DOCUMENT_AI_PERF_V2_REPORT.md)、工程知识库条目 `EK-AI-07` 与前后端「更新日志」条目 `RM-20261226-01`。

#### 1. 核心能力落地与缺陷根治
- **P0-1 & P1-1 ROI 局部精准识别与自适应分辨率（`roi_renderer.py`）**：基于确定性引擎已有证据（差异 BBox、`uninspectedRegions`、低置信 OCR、核心字段、表格）生成 ROI，按保险语义自动扩展 KV 标签/数值/单位与表头上下文边距，合并相邻/重叠区域，针对跨页续表/不可安全裁剪页自动回退整页；按内容复杂度（小数点/金额/数字/表格/扫描质量）自适应提升 ROI 分辨率至 180–200 DPI（仅无损 PNG），正确处理 PDF CropBox/MediaBox 与页面旋转，并将模型返回坐标精确反映射至原始 PDF 页坐标系。
- **P0-2 & P0-3 多级路由与真实页面对齐单/双侧规划（`router_v2.py`、`strategy/insurance_domain.py`）**：落地 L0–L5 六级核验路由（缓存复用 → 确定性引擎 → 本地 OCR → PP-OCRv5 → PaddleOCR-VL-1.8 → 人工复核），严格遵守互斥运行档位且禁止普通 OCR 无条件升级至 VL；基于 `pageMatches` 支持插页、删页、错位、重排对齐，单侧原生证据充足时仅对困难侧发起辅助调用，并修复共享差异 `hasOcrSource` 误染干净原生侧的缺陷；耗时成本采用保守不确定性区间（样本 `<5` 绝不虚构 P50/P95）。
- **P0-4 & P0-5 持久化内容寻址缓存与跨进程 Single-Flight（`persistent_cache.py`、`single_flight.py`）**：建设 L1 内存 LRU + L2 SQLite WAL 持久化内容寻址缓存（零 Redis/Kafka 依赖、11 维完整键、页码/任务中性存储与命中重绑定、SHA-256 完整性校验、损坏安全降级、TTL/容量/磁盘配额、严禁缓存失败/截断输出、严禁视觉相似度复用），根治旧 `DocumentAICache` 跨任务 `page_no` 串染缺陷；建设跨线程/跨进程 Single-Flight 在途合并（等待者取消隔离、超时保持 `remoteBusyUncertain` Fail-Closed 不重提）。
- **P1-2 ~ P1-4 受控 API 能力矩阵、预算遥测与断点续跑（`api_capabilities.py`、`budget_telemetry.py`、`orchestrator.py`、`document_ai.py`）**：建立 PaddleX 3.8 参数白名单（未验证候选参数默认拦截、复杂表格/整页严禁关版面检测、变更联动契约指纹与缓存失效）；落地 11 阶段遥测与 6 类耗时分离、区域级渐进式 DB 落盘与确定性 `unitId` 断点续跑、管理员专属 `diagnosticLongRun` 与 `POST /api/v1/document-ai/cache/clear`（OpenAPI 路由 `118 → 119`，纳入 4 角色 RBAC/CSRF）；前端 `DocumentAiEvidenceDrawer` 与 `DocumentAiStatusPanel` 遵循 `DESIGN.md` 展示真实区域进度、ROI 像素缩减、L1/L2 缓存与在途合并及断点续跑按钮。

#### 2. 全量验证与 A–F 受控消融实测
- **后端全量回归（`pytest backend/tests`）**：**`619 passed, 4 skipped, 0 failed`**（5m 06s，含新增 11 项 V2 专项测试、既有 27 项 Document AI 测试、119 路由 OpenAPI 快照与 4 角色 RBAC/CSRF 矩阵）。
- **前端检查与构建（`npm run check`）**：`tsc --noEmit` 0 错误、**`117/117`** 单测通过（含 `u1DesignGovernance.test.ts`）、`vite build` 通过。
- **A–F 受控消融实验（`SIMULATED_MOCK`，`scripts/benchmark_document_ai_v2.py`）**：
  - `lightweight` 档位：A 组 OFF 模式 `0` 次外调；相对改造前 B 组基线（`10` 次整页双侧调用、`21,762,000 px`），F 组降至 **`4` 次调用（-60.0%）**、**`3,089,789 px`（-85.8%）**；
  - `vl` 异步档位：A 组 OFF 模式 `0` 次外调；相对改造前 B 组基线（`7` 次调用、`15,233,400 px`），F 组降至 **`2` 次调用（-71.43%）**、**`2,759,156 px`（-81.89%）**，常规 OCR 绝不误升 VL；
  - 全部实验权威确定性裁决/差异/核心字段 100% 不变，严格标注 `isRealModelEvidence=false`。

#### 3. 独立事实审计、8 项残余缺陷收敛、实机工具可信性收口与部署安全门禁加固
- **残余缺陷收敛（`AUD-V2-01` ~ `AUD-V2-07`）**：独立逐行审计并修复 8 项经代码实证的 P0/P1 隐患——否定/极性词上下文与 200 DPI 保护、缺失侧页面元数据时 Fail-Closed 禁止错误信任单侧及消除重复伪插页对齐、横版宽页 ROI 取消竖版预截断并统一整页/ROI 返回 `pdf_points_top_left_v1` 坐标系、`renew_in_flight_lease()` 同步原子续租 `singleFlight` 领导者租约、`remoteInvoked` 精准远端调用计数与 `requestBuildMs` 实测、L2 SQLite `-wal`/`-shm` `0600` 加固与 `PRAGMA wal_checkpoint(TRUNCATE)`、启动期过期缓存清理与 `org_scope` 跨机构隔离、以及异步 VL 消融跑通。
- **内网实机验收工具可信性收敛与部署安全门禁**：
  - [`scripts/verify_document_ai_intranet.py`](scripts/verify_document_ai_intranet.py)：修复全子项统一判定聚合（整页/ROI/DPI/单双侧/缓存/韧性/长稳/可选参数任一失败或 Fail-Closed 中止均强制 `overallStatus=FAIL` 且不生成契约指纹）；所有真实模型调用统一经由 `DocumentAIService` + 共享 `CrossProcessStateStore`（并发=1、超时或远端状态不明立即中止后续全部请求）；拆分为独立分阶段（`health`/`ocr-smoke`/`vl-single`/`roi-compare`/`cache-lifecycle`/`resilience-sim`/`soak`）、提供 `--dry-run` 计划调用数预览与 VL `>2` 次防误触门禁；严格区分 `REAL_INTRANET_MODEL`、`SIMULATED_FAULT_INJECTION`、`NEW_SERVICE_INSTANCE_RELOAD` 与真实进程重启/MySQL 并发/人工 GT 验收。
  - [`scripts/profile_paddle_cpu_bottleneck.sh`](scripts/profile_paddle_cpu_bottleneck.sh) 与 [`docs/PADDLE_CPU_BOTTLENECK_RESEARCH.md`](docs/PADDLE_CPU_BOTTLENECK_RESEARCH.md)：优先识别 `/app/paddleocr-vl/current/.venv/bin/python`、准确发现监听端口 PID 与进程真实子 cgroup（memory/cpu quota/cpuset）、支持 `--samples N --interval S` 连续瞬时线程 CPU% 采样（与 `ps -L` 累计值严格区分）、白名单环境变量防凭据泄漏，并严格划清 Layer 1（系统资源）/ Layer 2（进程线程采样）/ Layer 3（离线算子级 Profiling）归因边界。
  - [`deploy/offline-upgrade.sh`](deploy/offline-upgrade.sh)、[`deploy/offline-verify.sh`](deploy/offline-verify.sh)、[`docs/DOCUMENT_AI_V2_AUDIT_AND_INTRANET_ACCEPTANCE.md`](docs/DOCUMENT_AI_V2_AUDIT_AND_INTRANET_ACCEPTANCE.md) 与 [`docs/DEPLOY_OFFLINE_LINUX.md`](docs/DEPLOY_OFFLINE_LINUX.md)：内置 `.env` / `systemd` / 运行进程 `/proc/<pid>/environ` 全来源 Document AI 实际关闭安全门禁（`--enforce-docai-off`、`ALLOW_DOCAI_ENABLED` 授权放行口）、敏感备份 `0700`/`0600` 权限、停服/`sqlite3.backup()` 一致性备份与回滚后复验清单；新增 [`backend/tests/test_document_ai_intranet_cli.py`](backend/tests/test_document_ai_intranet_cli.py) 专项回归（Document AI 5 套件 **50/50 PASS**）。

---

## 2026-12-25（周五）

### IntelliDiff × PaddleOCR-VL-1.8 最终主干合并、版本封存（`v1.0.0-docai-off-rc1`）与 Git 分支收口（`本地研发收口完成 · 默认关闭 · IV-01~IV-07 内网真机验收 DEFERRED`）

> 按经批准的**方案 A（路径 A1）**完成最终主干集成与版本治理：PR #7（`feat/paddleocr-vl-document-ai` → `main`）以 Merge Commit（`bed59f4`）正式合并至 `main` 并打主干附注标签 `v1.0.0-docai-off-rc1`；Phase 4 智能核验策略与无泄漏评估基准于封存期独立保存在 `feat/phase4a-intelligent-verification-eval`（`0e65e96`，Tag：`phase4-final-eval-20261225`）及自包含验收工具包 `idiff-phase4-intranet-acceptance-kit.tar.gz`（v1.1），后经分支收口统一合入 `main`（生产仍全量默认关闭）。前端「更新日志」（`src/data/roadmapSeed20261225.ts`、`src/components/RoadmapPanel.tsx`）与后端种子（`backend/app/services/roadmap_seed_20261225.py`、`backend/app/services/roadmap.py`）同步新增 `RM-20261225-01` ~ `RM-20261225-02`，并同步更新 `README.md`、`ARCHITECTURE.md`、`ROADMAP.md`、`docs/PADDLEOCR_VL_INTEGRATION.md`、`docs/DEPLOY_OFFLINE_LINUX.md` 与 `ENGINEERING_KNOWLEDGE.md`。

- **主干安全与默认关闭核验**：`main` 全量保持 `DOCUMENT_AI_ENABLED=false`、`DOCUMENT_AI_MODE=off`、`DOCUMENT_AI_BATCH_ALLOWED=false`、`DOCUMENT_AI_AUTO_TRIGGER_ON_PDF_COMPLETE=false`、`DOCUMENT_AI_VL_ALLOWED_IN_SYNC=false`；冻结核心目录（`backend/app/services/pdf_compare/*`、`execution_governance.py`、`ground_truth/baseline/*`）**0 字节修改**；0 新增 DB 表/DDL；OFF 模式活体陷阱服务实测 `0` 次外发请求。
- **纯净离线打包与历史归档**：上一版 RC 离线包归档至 `dist-offline/archive/pre-merge-rc-dba8cad/`；基于 `v1.0.0-docai-off-rc1` 干净 `main` 检出目录重新构建全量离线包与增量升级包（`dirty=false`、`testsVerified=true`），与 `idiff-phase4-intranet-acceptance-kit.tar.gz` 严格隔离存放。
- **Git 分支治理与停止门禁**：清理已合并的本地及远端 `feat/paddleocr-vl-document-ai`；保留 `main`、`ai-studio-import` 及历史 Tag（`phase4-final-eval-20261225`、`v1.0.0-docai-off-rc1`）。**`IV-01 ~ IV-07` 内网真机验收继续标记为 `DEFERRED`，本地验收通过不等同于生产模型正式可用，严禁未经授权在生产开启外部模型调用。**

### IntelliDiff Phase 4A / Phase 4-Final：多引擎智能核验策略、无泄漏评估基准、独立验收工具包核验与本地研发最终封存（`本地研发封存完成 · IV-01~IV-07 内网真机验收 DEFERRED`）

> 位于独立研究分支 `feat/phase4a-intelligent-verification-eval`（封存标签 `phase4-final-eval-20261225`，基于 Phase 2-QA 稳定候选基线 `dba8cad`，完全保护 `main` `8dae2a8`、`feat/paddleocr-vl-document-ai` `dba8cad`、Draft PR #7 及冻结核心目录 0 字节修改）；同步沉淀 `EK-AI-06` 至 `ENGINEERING_KNOWLEDGE.md`。

- **策略与交叉验证建设**：新增独立可插拔包 `backend/app/services/document_ai/strategy/`（`page_router.py` 5 维盲困难页评估与成本路由、`evidence_cross_verifier.py` 四态交叉对齐与潜在漏检告警、`insurance_domain.py` 26 项保险核心字段适用边界与数字护栏）。
- **评估真实性 P0-1 ~ P0-4 集中治理**：
  1. **P0-1（真实模式全链路）**：实现 `RealDocumentAIProviderAdapter` 与 `scripts/run_document_ai_benchmark.py --mode real`，复用 `DocumentAIService` 单并发/跨进程锁/远端忙碌 Fail-Closed/TLS/SSRF 保护，支持仓库外样本目录、断点续跑与跨档位汇总。
  2. **P0-2（独立回放 Provider）**：实现 `RecordedReplayProvider`，严格校验 `sampleSha256`、`pageNo`、`side`、`profile`、`modelVersion`、`contractFingerprint` 与 `responseSha256`，禁止缺失退回 Mock、禁止回放耗时充当真实推理耗时。
  3. **P0-3（不可伪造证据溯源）**：`evaluate_evidence_provenance()` 基于实际调用回执核验真实性，本地回环 Mock 自动归类 `LOCAL_HTTP_MOCK_E2E`（`isRealModelEvidence=false`），缺有效 Provider 强制 Fail-Closed。
  4. **P0-4（彻底消除真值泄漏）**：建立「盲特征提取 → 冻结路由 → 实际本地/辅助引擎执行 → 独立盲差异候选生成 → `predictionSha256` 冻结 → 独立 GT 评分」双阶段架构与 4 层分列指标；通过真值全量篡改零影响专项单测验证。
- **最终验收与隔离工具包审计收敛的 4 项实际缺陷**：
  1. `metrics.py` 改用独立 `ctypes.WinDLL("psapi", use_last_error=True)` 消除全局 `argtypes` 污染（修复全量回归中 `test_win_job_governance.py` 冲突）。
  2. `scripts/build_intranet_acceptance_kit.py` 升级至 `v1.1`（49 文件），打包全部 12 个 `backend/app/services/document_ai/*.py` 核心模块及解耦命名空间包标记（避免加载 `backend/app/services/__init__.py` 拖入冻结引擎），实现脱离源码仓库 100% 自包含执行（仅复用 `/idiff/backend/.venv/bin/python` 既有离线依赖 `pymupdf`/`Pillow`/`rapidocr-onnxruntime`/`sqlalchemy`/`pymysql`，零新增 wheel）。
  3. `scripts/verify_intranet_linux_mysql.py` 补充标准 `Column(...)` 独立 ORM 回退模型，在隔离目录脱离主仓库时仍可完整执行 `IV-06` 并发事务验证。
  4. `experiment_runner.py` 修复 `run_controlled_ablation_suite` 吞噬 `RecordingIntegrityError` 的 Fail-Closed 缺口，确保历史回放 SHA-256 篡改立即中断并返回退出码 `2`（补充专项回归断言）。
- **最终非拼接全量实测结果**：
  - **后端完整回归（`pytest backend/tests -q --tb=short -rs`）**：**`623 passed, 4 skipped, 0 failed`**（`379.47s` / `6m19s`；4 skipped 均为既有环境受限项：1 项本地脱敏合同缺省 + 3 项 Linux `/proc` 专用测试；0 项 Document AI 跳过）。
  - **前端全检与生产构建（`npm run check`）**：`tsc --noEmit` 0 错误、**`117/117`** 单测通过、`vite build` 成功（`7.55s`）。
  - **独立验收工具包隔离 E2E 实测（OS 临时目录、`PYTHONPATH=""`）**：`SHA256SUMS` 48/48 校验通过、5 个 CLI 入口全通、5 进程锁（2 占位/3 拒收）与模块隔离通过、`--mode simulated`、`--mode recorded`（合法回放 PASS + 篡改 SHA-256 Fail-Closed 退出码 2）、`--mode real`（缺地址/无 opt-in 回环 Fail-Closed + 本地 HTTP Mock 实测 11 次 `/ocr` 请求且强制标为 `LOCAL_HTTP_MOCK_E2E` / `isRealModelEvidence=false`）全部通过。
  - **交付停靠**：本地 IntelliDiff × Paddle 研发阶段正式结束，内网真机 `IV-01 ~ IV-07` 保持 `DEFERRED`，不部署生产、不开启生产外部模型调用。

### IntelliDiff × PaddleOCR-VL-1.8 Phase 2-QA：全系统回归、缺陷收敛、真实浏览器 E2E 与内网离线 RC 候选验收（`已知限制通过 / PASS WITH CONDITIONS`）

> 分支 `feat/paddleocr-vl-document-ai`（Draft PR #7，基于 `main` `8dae2a8`），冻结核心目录 `backend/app/services/pdf_compare/*`、`backend/app/services/execution_governance.py` 与 `backend/tests/ground_truth/baseline/*` 保持 **0 字节修改**；同步沉淀 `EK-AI-05` 至 `ENGINEERING_KNOWLEDGE.md`，更新 `docs/PADDLEOCR_VL_INTEGRATION.md`、`docs/DEPLOY_OFFLINE_LINUX.md`、`deploy/document-ai.env.example` 与 `.env.example`。

#### 1. 独立源码审计与 8 类缺陷收敛
- **D1（P0 · Windows 致命崩溃）**：修复 `state_store.py::_pid_alive()` 在 Windows 下调用 `os.kill(pid, 0)` 触发 `CTRL_C_EVENT` 中断父控制台进程组的隐患，Windows 改为 Win32 `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION) + GetExitCodeProcess`，Linux 严格保留 `os.kill(pid, 0)`。
- **D2（P0 · 跨平台文件锁）**：提取 `acquire_cross_process_file_lock` / `release_cross_process_file_lock`，Windows 补齐 `msvcrt.locking` 跨进程互斥与原子替换重试，Linux 完整保留 `fcntl.flock(..., LOCK_EX)`。
- **D3（P0 · 批量隔离绕过封堵）**：在 `orchestrator.py` 新增服务端 `_is_batch_compare_task()`（核查 `BatchJobItemRow.compare_task_id` 与任务结果元数据），阻断通过人工触发接口 `POST /api/v1/document-ai/tasks/{task_id}/run` 或伪造请求体绕过 `DOCUMENT_AI_BATCH_ALLOWED=false`；`/cancel` 路由补齐任务不存在 404 校验。
- **D4（P0 · 观测日志事务污染与孤儿恢复）**：修复原跳过 SQLAlchemy 用例暴露的 `_persist_ai_invocation_best_effort()` 异常后外层 `sess.commit()` 抛出 `PendingRollbackError` 致作业误标 `FAILED` 的真实缺陷；`recover_interrupted_document_ai_jobs()` 补充扫描 DB 侧孤儿 `RUNNING` 行；`test_document_ai_integration.py` 全量隔离临时 `state_file_path` 杜绝污染仓库 `.data/document_ai/`；补齐并运行原跳过用例 `test_p0_2_3_4_persistent_queue_fencing_and_lease_aware_recovery`。
- **D5（P1 · `.env` 加载一致性）**：`DocumentAIConfig.from_env()` 在非 `pytest` 环境下合并仓库 `.env` / `backend/.env` 作为 `os.environ` 的低优先级回退，确保直接 `uvicorn` 与 `start.sh`/`systemd` 启动行为一致。
- **D6（P1 · 已审计 HTTP 边界门禁）**：将 `backend/app/services/document_ai/paddle_client.py` 登记为 `test_ai_matrix_boundary.py` 受控离线适配客户端，移除 `scripts/verify_document_ai_intranet.py` 未使用 `urllib.request` 导入。
- **D7（P1 · 前端刷新恢复、角色门禁与视觉规范）**：在 `src/App.tsx` 历史 PDF 任务恢复视图挂载 `<DocumentAiEvidenceDrawer>`，修复页面刷新与 `/compare/pdf?taskId=PC-...` 无法展示辅助证据的真实缺陷；按 `reviewer`/`admin` 透传 `canTriggerDocumentAi`（默认 `false`）；增加任务快速切换竞态保护；清理组件内非徽章 `rounded-[3px]` / `rounded-[2px]` 对齐 `DESIGN.md`。
- **D8（P1 · 离线打包与路径对齐）**：`scripts/build_civs_offline_packages.py` 纳入 `PADDLEOCR_VL_INTEGRATION.md` 与 `verify_document_ai_intranet.py`；配置模板与集成手册统一对齐 `/idiff` / `idiff.service`（兼顾非 root `/home/ruiapp/idiff` 与存量 `/civs` 兼容）。

#### 2. 实测验证结果
- **后端专项（Document AI 3 套件）**：`27 passed, 0 failed, 0 skipped`（3.17s），含原跳过 SQLAlchemy 用例与 5 进程并发队列实测。
- **后端全量回归（`pytest backend/tests`）**：**`608 passed, 4 skipped, 0 failed`**（4m 53s，零忽略；4 skipped 为既有环境受限项：1 项脱敏样本缺省 + 3 项 Linux `pidfd`/POSIX 专用用例）。
- **前端检查与构建（`npm run check`）**：`tsc --noEmit` 0 错误、**`117/117`** 单测通过、`vite build` 正常（1.95s）。
- **真实本地进程 + Mock Paddle + 浏览器 E2E（场景 A–F）**：**6/6 场景 PASS**（OFF 零外调、SHADOW 自动触发且主裁决/差异/核心字段与 OFF 100% 一致、人工触发/去重/取消/左右页映射、503/畸形 JSON/404/超时 Fail-Closed 忙碌保护与管理员审计解除、服务重启 `QUEUED`/`RUNNING`/`COMPLETED`/`INTERRUPTED` 恢复、批量隔离与 4 角色/CSRF 边界），浏览器实测覆盖系统诊断探活、证据抽屉展开/刷新恢复/人工触发/切换任务及 `viewer` 只读按钮隐藏。
- **离线 RC 候选包（`dist-offline/` 不入 Git，默认关闭 Document AI）**：
  - 全量包 `idiff-1.0.0-linux-x86_64-offline-full.tar.gz`（`533,800,279 B`，`1,918` 文件，SHA-256 `c1e52c57d4fa55775afcad2f71d8cc1f7f9940412c852711722d5806964015e9`）
  - 增量包 `idiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz`（`66,200,509 B`，`1,808` 文件，含全部 17 项 Document AI 文件，SHA-256 `b1cb5f794068046680e5aa063a9310020da1795846b317886c00f15f53b1a391`）
- **内网待验收（`DEFERRED`）**：真实内网 PaddleOCR-VL-1.8 / PP-OCRv5 接口契约指纹与耗时精度、实机 MySQL 并发事务、目标银河麒麟 Linux `fcntl.flock` 与 `0700` 服务权限。本阶段停靠于内网联调门禁，不合并 `main`、不开启生产外部模型调用。

---

## 2026-12-24（周四）

### 全面收尾总结、更新日志同步、数据库审查改造及离线部署包复核重建（`已完成` · 傍晚）

> 前端「更新日志」页（`src/data/roadmapSeed20261224.ts`、`src/components/RoadmapPanel.tsx`）与后端种子数据（`backend/app/services/roadmap_seed_20261224.py`、`backend/app/services/roadmap.py`）同步新增 `RM-20261224-01` ~ `RM-20261224-05`，与本文件 `2026-12-24` 条目保持 1:1 一致；同步更新 `AGENTS.md`（新增第 15 条长期治理不变量）与 `PRODUCT.md`。

#### 1. 数据库全面审查与改造
- **审查范围**：全部 21 张业务 ORM 表（含 `pp_schema_meta` 共 22 张表）、`docs/mysql-schema.sql`、`docs/mysql-migration-v3.sql`、`schema_migrate.py`、`scripts/migrate_sqlite_to_mysql.py` 及本地真实库 `.data/print_platform.db`（`37.71 MB`）只读体检与 `EXPLAIN QUERY PLAN` 审计。
- **体检基线**：`PRAGMA integrity_check = ok`；`PRAGMA foreign_key_check` **0 违规**；`sessions=9`（9/9 已过期）、`batch_jobs=31`（全为 `FAILED`）、`batch_job_items=0`（0 孤儿）、`pdf_compare_tasks=7`（`result_json` 占 `33.58 MB` = 库容 **89%**，单行最高 `4.83 MB`）、`compare_tasks=0`、`verification_records=1`（`FAIL`，0 重复）、`users=1`（`admin`，0 空邮箱）、`roadmap_entries=110`、`audit_logs=29`。
- **问题清单与修复**：
  1. **[中] 首页聚合查询排序缺少索引（`EXPLAIN QUERY PLAN` 检出）**：`batch_jobs` 按 `updated_at DESC, created_at DESC` 排序触发 `SCAN + TEMP B-TREE`；`compare_tasks` 按 `source_table='compare_tasks' ORDER BY created_at DESC` 仅命中 `ix_compare_tasks_source_ref` 并触发 `TEMP B-TREE`。→ 新增 `ix_batch_jobs_updated_at`（`BatchJobRow.updated_at`）与 `ix_compare_tasks_source_created`（`source_table, created_at`），同步写入 `backend/app/models/batch.py`、`backend/app/models/compare.py`、`backend/app/services/schema_migrate.py`（`REQUIRED_INDEXES`）、`docs/mysql-schema.sql` 与 `docs/mysql-migration-v3.sql`（第 `6d` 节幂等 `CALL pp_v3_add_index_if_missing`）。
  2. **[低] 迁移脚本 SQLAlchemy 2.1 弃用警告**：`scripts/migrate_sqlite_to_mysql.py:137` 使用已标记弃用的 `Result.tuples()`。→ 改为 `{tuple(r) for r in destination.execute(select(*keys)).all()}`，消除 `SADeprecationWarning`。
  3. **[低 / 运行运维观察] 过期会话与大 JSON 列容量**：本地 `sessions` 9/9 已过期（不影响生产逻辑，建议定期清理）；`pdf_compare_tasks.result_json` 占库容 89% 印证首页聚合层必须严格采用轻列投影（严禁加载 `result_json`）。
- **验证**：`pytest backend/tests/test_schema_migrate.py backend/tests/test_schema_migrate_safety.py backend/tests/test_schema_migrate_critical.py backend/tests/test_roadmap.py backend/tests/test_home_summary.py -q` → **19 passed, 0 failed**（`test_mysql_schema_sql_matches_orm_tables_columns_and_indexes` 确认 ORM 与 `docs/mysql-schema.sql` 零表/列/空值/索引漂移，仅 1 条上游 Starlette `httpx2` 弃用提示）。

#### 2. 离线部署包复核与重建（全量 + 增量升级 + 回滚）
- **配置与文档对齐**：更新 `scripts/build_civs_offline_packages.py` 中 `UPGRADE_MANIFEST.json` `dependencyDelta.notes` 至 `2026-12-24`；在 `docs/DEPLOY_OFFLINE_LINUX.md` 新增 `### 2026-12-24 离线升级影响说明`（零新增离线依赖、纯矢量 SVG 与 Nginx `image/svg+xml` MIME 校验、`GET /api/v1/home/summary` 路由变化、`mysql-migration-v3.sql` `6d` 节索引及全量/增量/回滚兼容性）。确认 `deploy/offline-upgrade.sh` 与 `deploy/offline-rollback.sh` 替换/备份清单完全一致。
- **构建门禁**：`npm run check`（`tsc --noEmit` 0 错误、**117/117** 单测通过、`vite build` 正常）+ 后端 `release_contract_gate`（**78 passed, 0 failed**，1 条上游 Starlette 提示）。
- **重构产物与独立校验结果**（`dist-offline/` 不入 Git）：
  - **全量离线包**：`idiff-1.0.0-linux-x86_64-offline-full.tar.gz`（`1.0.0+c4cf54960d51`，`533,587,540 B`，`SHA256SUMS` 含 `1,901` 文件 / 归档 `1,902` 文件，含 `99` 个 Linux wheel、`python-3.11.18-linux-x86_64.tar.gz`、`libgomp.so.1` 与 PP-OCRv4 模型，SHA-256 `88138fa46858f118b9ffbbc51fd543a2e1d441e8d452b71e7ae025eb7036707e`）。
  - **增量升级包**：`idiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz`（`1.0.0+ac146997ea1d`，`65,995,007 B`，`SHA256SUMS` 含 `1,791` 文件 / 归档 `1,792` 文件，SHA-256 `b1a0ab3c7840f3268540b454c8ecd84dff7b87e0cc4884269533eafe740c4a36`）。
  - **内容复核**：`.sha256` 一致；均含 `rui-insurance-logo.svg`（`44,980 B`）、`rui-insurance-mark.svg`（`9,847 B`）、PNG 兼容资产、`home.py`、`home_summary.py`、`roadmap_seed_20261224.py`、`mysql-migration-v3.sql`（含 `6d` 索引）与 `2026-12-24` 部署说明；`testsVerified=true`；**0** 个禁用文件（`.env`/`.data`/`*.pdf`/`win_*.whl`/`Dockerfile*`/`__pycache__`）。
  - **说明**：因基于当前工作区构建（含本轮提交前改动及用户既有未提交 `RUI_wallpaper_*` 壁纸素材），`BUILD_MANIFEST.json` 如实标记 `dirty=true` 且 `gitCommitSha=c2cee63...`；生产发版建议在干净检出目录按目标标签重新打包以固化纯净提交号。
- **核心引擎保护核验**：对比 `72` 个受保护核心引擎与可信基线文件 SHA-256 指纹，`changed=0, missing=0`。

### 第二轮独立事实审计、SVG 品牌资产升级、PDF 历史恢复与全量回归验收（`已完成` · 午后）

- **SVG 资产审计与上线**：审计用户新增 `public/assets/rui-insurance-logo.svg`（`44,980 B`，`663×145`，填充率 `99.3%×95.9%`）与 `public/assets/rui-insurance-mark.svg`（`9,847 B`，`256×145`，填充率 `97.9%×95.9%`），确认为 100% 纯离线安全矢量（零 `<image>`/`<script>`/`<foreignObject>`/外链/事件处理器）；迁移至 `SidebarNav.tsx`（展开 `211×46.1px`、折叠 `44×24.9px`、移动抽屉 `219×47.9px`）与 `index.html` Favicon；保留 PNG/JPG 兼容回退资产。
- **收起按钮与浮层可读性**：`.wb-sidebar-collapse-btn` 分离视觉 `28×28px`（`::before`）与实际点击热区（桌面 `36×36px`，触控 `44×44px`），与两行品牌文字居中偏差 `0.00px`；提升 `--glass-bg-modal` 至 `0.94 → 0.90` 消除账号菜单文字透出。
- **PDF 历史任务只读深层恢复与 stale 路由修复**：新增 `/compare/pdf?taskId=PC-...` 只读恢复、刷新持久及登录后带 query 恢复（兼容 `SUCCEEDED`/`succeeded` 大小写状态，绝不自动重跑比对），接入 `HomeWorkspace`、`RecentCompareDrawer` 与 `TaskCenterPanel`；修复 `RecentCompareDrawer.tsx` 与 `HelpCenterPanel.tsx` 中旧 `pdf: '/'` 死链及 `LandscapeLiquidGlassRenderer.ts` 中 `RUI_wallpaper_clean_4k.webp` 404 候选路径。
- **权限零噪声与聚合缓存单飞防击穿**：`App.tsx` 按 RBAC 门控 `audit-logs?limit=1` 与 `ai-invocations?limit=50`，消除 `viewer` 首页 403 噪声；`home_summary.py` 升级为 8s 身份隔离主缓存 + 15s 脱敏共享健康信号缓存 + `_INFLIGHT_EVENTS` 单飞合并；`useHomeSummary.ts` 增加 ±15% 随机轮询抖动与 `2.5s` 手动刷新防连点冷却。
- **全量回归与本地并发实测**：
  - 前端 `npm run check`：`tsc --noEmit` 0 错误、**117/117** 单测通过（含 SVG 离线安全测试）、`vite build` 正常产出 SVG/PNG 资产。
  - 后端全量 `pytest backend/tests`：**581 passed, 4 skipped, 0 failed**（4 skipped 为环境受限项：1 个本地脱敏 PDF 样本缺省 + 3 个 Linux `pidfd`/POSIX 专用测试）。
  - 本地 SQLite 并发压测（冷缓存）：`n=100` 并发请求合并为 **1 次 DB 聚合**（`217.4 rps`，`p50=364.0ms`，`p99=409.1ms`，`err=0`）。
  - 真实浏览器（`http://127.0.0.1:8013`）完成 `/login` 零 404、深层恢复与刷新持久化、`PC-00000000` 404 提示、展开/折叠/移动抽屉 SVG 渲染、`admin`/`viewer`/`auditor` 隔离验证。

### 品牌导航重构、LOGO 资产无损清晰度治理与统一工作门户「首页」建设（`已完成`）

#### 1. 瑞众保险官方 LOGO 根因修复与侧边栏三行品牌区重构
- **根因审计**：原 `public/assets/rui-insurance-logo.jpg` 实为 `1024×389` RGBA 透明 PNG（有效内容仅 `659×140`，垂直留白 `64%`、水平留白 `36%`，不透明像素占比仅 `14.14%`）；且 `.wb-sidebar-logo` 叠加 `mix-blend-mode: multiply` 与 `filter: contrast(1.04)` 导致蓝色徽标内白色 `RUI` 字母发暗，展开态悬停触发整区遮罩并淡化品牌。
- **资产与渲染修复**：逐像素无损裁切（零重绘、零缩放、保留 `2px` 透明安全边）导出 `public/assets/rui-insurance-logo.png`（`663×145`，展开态渲染 `208×45.5px`）与 `public/assets/rui-insurance-mark.png`（`256×145`，`64px` 折叠态渲染 `42×23.8px`），保留原 `.jpg` 兼容既有 showcase 引用；移除混合模式、对比度滤镜与悬停透明淡化。
- **三行交互重构（`SidebarNav.tsx`、`src/index.css`）**：保持 `240px` 展开宽度，第一行全宽公司官方 LOGO（点击返回首页 `/`），第二行单行 `瑞智核芯·智核比对`（实测 `129.5×18.6px` 零换行/零截断），第三行 `IntelliDiff`，右侧 `28×28px` 直角独立收起图标按钮与两行文字垂直居中对齐误差 `<0.01px`；移除展开态整区点击收起及悬停「收起边栏」胶囊浮层，折叠态保留悬停切换展开图标；同步更新移动抽屉（`248px`）。

#### 2. 独立「首页」统一工作门户、路由治理与后端聚合 API
- **路由与权限守卫（`workbenchRoutes.ts`、`navigationRegistry.ts`、`App.tsx`）**：新增 `首页` 位于 `＋ 新建对比` 下方、`内容对比` 上方并接入动态垂直光轨；`/` 迁移为首页，`/compare/pdf` 为 PDF 对比工作台，`/home` 与 `/overview` 自动重定向至 `/`；未登录访问受保护路径时安全暂存并在登录后恢复（严格校验内部相对路径防开放重定向）；合并原规划「工作总览」消除重复入口。
- **后端聚合 API（`backend/app/api/v1/home.py`、`backend/app/services/home_summary.py`、`rbac_policy.py`）**：新增 `GET /api/v1/home/summary`（同步登记 OpenAPI 快照 `109 → 110` 路由），复用现有 ORM 与 `public_workbench_settings()`（兼容 zero-DDL `scheduleTimeOverride`），采用北京时间（`Asia/Shanghai`）半开区间、与 `analytics.py` 一致的文档去重口径，排除 `compare_tasks` 中委托给 `pdf_compare_tasks` 的重复计数，按 `(actorType, subject, role, scopes)` 隔离 5 秒缓存并支持 `?refresh=1` 绕过；局部异常通过 `sectionStatus` 隔离且不伪装为 `0`；严禁泄露服务器本地路径、DSN 或跨角色敏感信息，且不触发 OCR/PDF 初始化、S3 扫描、Oracle 查询或 AI 实时探针。
- **首页前端与自适应刷新（`HomeWorkspace.tsx`、`useHomeSummary.ts`、`src/types/home.ts`）**：落实 6 区域 Cut-Glass 直角布局（4 格 KPI 与行动收件箱总数严格 1:1 对齐、按后端权限动态装配的快速入口、5 阶段真实作业进度与 `<LiveTaskDuration />` 后端锚定计时、轻量缓存系统健康及 AI 可选态隔离）；自适应轮询（活跃 `9s` / 空闲 `45s` / 后台暂停 / 聚焦即刷 / 错误指数退避 `10s–60s`）。
- **关联收口**：`BatchJobsPanel` 支持 `initialJobId` 直达批次详情工作区；`OperatorIdentityBar` 桌面端用户名宽限放宽至 `sm:max-w-[10rem]`；新建 [ADR-0004](docs/adr/ADR-0004-unified-workspace-home-and-brand-refactor.md)，同步更新 `DESIGN.md`、`PRODUCT.md`。

#### 3. 自动化测试与真实浏览器视觉验收
- **前端**：`npm test` **116/116** 通过，`vite build` 生产构建成功（`2.20s`）。
- **后端**：`test_home_summary.py`、`test_health.py`、`test_analytics_overview.py`、`test_track_s1_rbac_and_sessions.py`、`test_track_t1_openapi_and_e2e_contract.py`、`test_schema_migrate.py` 共 **24/24** 通过（修复了初始编写中 `AuditLogRow.created_at` 与 `ensure_settings(session, settings)` 调用签名及 `POST /api/v1/sessions` `201` 状态码问题）。
- **真实浏览器验收（`http://127.0.0.1:8012` 临时隔离库）**：实测验证未登录 `/tasks/batch → /login` 重定向及登录后恢复、1440×900 / 1366×768 展开态、悬停无浮层无淡化、64px 折叠态 `RUI` 徽标、`/overview → /` 重定向、`/compare/pdf` 路由切换与 390×844 移动抽屉零横向溢出。
- **已知非本次范围观察项**：登录页既有未提交壁纸资产更新存在 `/assets/RUI_wallpaper_clean_4k.webp` 404 回退至 `RUI_wallpaper_4k.webp` 及左上角壁纸构图贴边现象（未触碰用户已有未提交修改）。

---

## 2026-12-23（周三）

### 远程/本地分支治理、主险名括号逗号修复、报告推送富文本邮件、数据库全面审查改造及离线部署包复核重建（`已完成` · 午后会话）

> 前端「更新日志」页（`src/data/roadmapSeed20261223.ts`）与后端种子数据（`backend/app/services/roadmap_seed_20261223.py`）同步新增 `RM-20261223-05` ~ `RM-20261223-08`。

#### 1. Git 远程与本地分支全面审计治理（仅保留 `main` 与 `ai-studio-import`）
- 对 `origin` 全部 **16 个远程分支**完成祖先拓扑、`git cherry` 等价补丁、`patch-id` 与逐文件代码差异审计：确认 10 个为 `main` 严格祖先，3 个（`feat/login-4k-enhancement`、`feat/sidebar-logo-expand`、`fix/risk-name-extraction`）已被 `main` 覆盖/为空增量分支，1 个（`archive/round2-42d5268`）为 2026-12-03 过时 WIP 快照（仅记录 `vite.config.ts` `watch.ignored` 与实验性 `_diff_highlight` 供未来参考）；确认 `ai-studio-import`（`c95594e`）与 `main` 补丁等价且绑定 Codex worktree，严禁合回 `main`。
- 先创建仓库外全量备份 `D:\IntelliDiff-backups\intellidiff-pre-branch-cleanup-20261223.bundle`（`96,101,243 B`，33 refs，`git bundle verify` 通过）及本地附注归档 Tag `archive/round2-42d5268-20261203`（`69cacbb`），再清理 **14 个远程旧分支**与 **10 个本地旧分支**（含 9 个已合并分支及已归档 `archive/round2-42d5268`），最终远程与本地均仅保留 `main` 与 `ai-studio-import`。
- 同步远程 `main` 最新提交 `f45e3ef`、`f8fbef5`、`d741524`、`b8ac9ff`（含 zero-DDL `alerts_json.scheduleTimeOverride`、MySQL `errno 1406` 列名精准诊断、排队/待处理任务停止跳秒、北京时间格式化、核心矩阵一致性口径及 Layout A `multipart/alternative` HTML 富文本推送邮件），核验本地与远程 Commit SHA / Tree SHA 完全一致。

#### 2. 「主险产品名称」（`RiskName`）括号内逗号提取与归一化修复
- 执行补丁脚本修复 `backend/app/services/doc_policies/policy_contract.py`、`src/utils/pageElements.ts` 与 `src/utils/pdfReconciler.ts`：
  - `RiskName` 归一化新增 `,` → `，`（与 `(`/`）` 全角归一化保持一致）。
  - 新增 `_PAREN_CONTENT_RE` + `_has_disallowed_risk_punct()`（前端 `PAREN_CONTENT_RE` + `hasDisallowedRiskPunct()`），放行括号内或未闭合括号续行中的逗号，继续严格拦截括号外逗号及句读符。
  - 更新 `_is_plausible_risk_continuation` / `isPlausibleRiskContinuation`，支持续行尾片段含 `，,、`（长度上限 `20` → `24`）。
- 在 `backend/tests/test_policy_contract_fields.py` 新增回归测试 `test_risk_name_with_comma_inside_parentheses()`，验证 `瑞众红上红终身寿险(分红型,鑫瑞版)` 与 `瑞众红上红终身寿险（分红型，鑫瑞版）` 判定 `MATCH`（保留原文展示）。

#### 3. 数据库结构、模型、SQL 与真实数据全面审查与改造
- **审查范围**：全部 21 张 ORM 表、11 个 Alembic 迁移、`docs/mysql-schema.sql`、`docs/mysql-migration-v2.2 / v3.sql`、`schema_migrate.py`、高频查询 SQL 及本地 `.data/print_platform.db` / `.data/verify_pdf.db`。
- **关键问题清单与修复**：
  1. **[高] ORM 与 `docs/mysql-schema.sql` 索引漂移（13 项）**：补齐 `notification_outbox`（`event_type`、`created_at`）、`ai_invocation_logs`（`stage`、`status`）、`legal_holds`（`target_type, target_id, active` 复合索引）；统一 `batch_job_items`（`ix_batch_job_items_record_id`、`ix_batch_job_items_qc_identity`）与 `qingcloud_pdf_downloads`（`ix_qingcloud_pdf_downloads_key_hash`）显式 `Index(...)` 命名并补入 `REQUIRED_INDEXES`。
  2. **[中] 高频排序/清理缺失索引**：新增 `ix_sessions_expires_at`、`ix_pdf_compare_tasks_created_at`（规避 5MB `result_json` 行 filesort）、`ix_qingcloud_pdf_downloads_created_at` 与 `ix_legal_holds_created_at`，同步写入 `docs/mysql-schema.sql`、`docs/mysql-migration-v3.sql`（6c 节幂等 `pp_v3_add_index_if_missing`）与 `schema_migrate.py`。
  3. **[中] 冗余重复索引**：移除 `NotificationOutboxRow.idempotency_key` 重复 `index=True`（保留 `unique=True`），以及与 `(status, next_retry_at)` 复合索引重叠的 `status` / `next_retry_at` 单列索引。
  4. **[中] `report_push_logs` 列精度与注释漂移**：`created_at` 由 `DATETIME` 统一升至 `DATETIME(6)`；`report_format` 注释对齐为 `html/json/none，兼容旧值 summary`。
  5. **[低 / 已知现状] 本地库卫生与安全确认**：`.data/print_platform.db` 已通过 `ensure_schema()` 零漂移收敛（`0 ORM diff / 0 JSON nullability diff`），记录 `sessions` 9/9 已过期与 `pdf_compare_tasks.result_json` 占库容 89%（35.2MB/39.4MB）；确认 `.data/verify_pdf.db` 为零引用历史遗留库（含 13 项漂移，未擅自删除）；确认 `smtpPassword` 已通过 `crypto_aead` 加密存储且 API 脱敏。
- **同步修复拉取测试缺陷**：修复 `backend/tests/test_report_push.py` 中 `test_push_email_consistency_core_matrix_only_except_missing_pages` 的 `TestClient` 生命周期顺序与非十六进制测试 `record_id`（`VR-20261223-00AA01` / `00BB02`）。
- **新增自动化防漂移门禁**：`backend/tests/test_schema_migrate.py` 新增 `test_mysql_schema_sql_matches_orm_tables_columns_and_indexes()`，锁定 `docs/mysql-schema.sql` 与 ORM 表、列、空值及索引 100% 一致。

#### 4. 离线部署包全面复核与重建（全量 + 增量升级 + 回滚）
- 对齐 `.env.example`、`deploy/env.example` 与 `scripts/build_civs_offline_packages.py`（`DATABASE_POOL_RECYCLE_SECONDS=300`、更新 `UPGRADE_MANIFEST.json` 2026-12-23 说明），同步更新 `docs/DEPLOY_OFFLINE_LINUX.md`（补充 2026-12-23 升级说明与 6c 索引迁移指引）。
- 经发布前质量门禁校验（前端 `npm run check`：`tsc --noEmit` 0 错误、**114/114** 单测通过、`vite build` 成功；后端 `release_contract_gate`：**78 passed, 0 failed**；专项回归 `test_report_push.py` **2 passed**、`test_batch_db_resilience.py` **3 passed**、`test_policy_contract_fields.py` **7 passed**）后重新构建并校验：
  - 全量离线包：`idiff-1.0.0-linux-x86_64-offline-full.tar.gz`（`1.0.0+d8ca68d70f4d`，`533,508,337 B`，`1,894` 文件，SHA-256 `5594687cd09fe7c231ee0b2008622e4e220bebe4d7766f1bb11fe5f3779457c6`）。
  - 增量升级包：`idiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz`（`1.0.0+e90d9881e543`，`65,914,135 B`，`1,784` 文件，SHA-256 `0f62c21efcaa370033c0cae05f6b34c41370eaa744af4f87d5375ad907a1b0e2`）。

---

### 报告推送邮箱配置化与多格式附件、主险产品名称识别加固、每日两次调度收敛及全系统实时耗时统一改造（`已完成`）

> 前端「更新日志」页（`src/data/roadmapSeed20261223.ts`、`src/components/RoadmapPanel.tsx`）与后端种子数据（`backend/app/services/roadmap_seed_20261223.py`、`backend/app/api/v1/roadmap.py`）同步新增 `RM-20261223-01` ~ `RM-20261223-04`。

#### 1. 报告推送体系升级：移除「临时邮箱」、新增「报告推送邮箱」配置项与 HTML / JSON / 无 附件格式
- **系统设置新增配置项**：
  - `backend/app/services/workbench_settings.py`：`DEFAULT_ALERTS` / `public_alerts()` / `_normalize_alerts_update()` 新增 `pushEmails` 字段（复用 `alerts_json` 持久化、自动小写去重、邮箱格式校验、最多 50 个，零表结构变更）。
  - `src/components/WorkbenchSettingsPanel.tsx`：在「系统设置 → 告警与通知 → 告警与推送」新增「报告推送邮箱」增删配置区与徽章计数，完整接入未保存变更计数、保存同步与还原流程。
- **推送弹窗与服务统一重构**：
  - `backend/app/services/report_push.py`、`backend/app/api/v1/report_push.py`、`src/components/ReportPushModal.tsx`：彻底移除「临时邮箱 / 临时企业邮箱 / 临时推送」表述；`GET /api/v1/report-pushes/recipients` 返回 `configuredPushEmails`，`POST /api/v1/report-pushes` 支持传入 `pushEmails`（任意有推送权限用户可直接勾选系统已配置推送邮箱；管理员仍可手动补充 `@ruiinsurance.com` 企业推送邮箱，保持 `extraEmails` 接口向后兼容）。
- **附件格式全类型统一可选（HTML / JSON / 无）**：
  - 单份核验报告（`verification_record`）与批量任务报告（`batch_job`）统一支持 `html`（单份走 `build_export_html`，批量走 `build_batch_ledger_html`）、`json`（UTF-8 标准 JSON 源数据）、`none`（仅正文无附件，兼容旧值 `summary`），推送历史同步展示中文格式标签。

#### 2. 「主险产品名称」（`RiskName`）全链路识别加固
- 同步排查并修复 `backend/app/services/doc_policies/policy_contract.py`、`src/utils/pageElements.ts` 与 `src/utils/pdfReconciler.ts` 中 6 类导致「文档明确存在产品名称但识别为空或截断」的根因（严格保留空封面 Fail-Closed 护栏与书名号 `《》` 清洗）：
  1. **双栏交错与停用词误中断**：先剥离左栏 KV（含 `基本保险金额`、带空格日期如 `2026 年 12 月 02 日`）再判断硬停用词，向下扫描窗口由 6 行扩大至 15 行。
  2. **折行短尾被过滤**：新增 `_is_plausible_risk_continuation` / `isPlausibleRiskContinuation`，完整保留折行后的短尾（如 `寿险`、`保险`、`（A款）`、`型）`）。
  3. **前导标记与尾部标点未先清洗**：循环剥离前导序号/标签（`1、`、`主险：`、`•`、`《》`）与尾部标点，消除中文与括号间多余空格。
  4. **标签变体与表头含金额行**：支持 `投保险种名称`、`投保险种（主险）`、`【投保险种】`、`主险名称`、`主险产品名称`；`投保险种` 作为表头且数据行含千分位金额（如 `100,000.00元`）时自动截断右侧金额/期间列。
  5. **目录页误触发 Fail-Closed**：Pass 0/1/2 跳过 `合同目录` / `目录` 页，防止目录提及 `个人保险合同` 与 `投保险种` 提前拦截第 3 页正文抽取。
  6. **2D 坐标边界与 Pass 2 险种后缀扩展**：前端 2D 抽取放宽居中标题左边界与首行纵间距；前后端 Pass 2 扩充险种后缀（`医疗险/重疾险/意外险/护理险/特定疾病保险/失能收入损失保险/保障计划` 等）并优先拼接窄列断字折行（如 `年金保` + `险（分红型）`）。

#### 3. 批量任务定时调度全面收敛至每日 `11:30`、`16:30` 两次
- 更新 `.env` 中 `BATCH_CRON="30 11,16 * * *"` 与 `BATCH_SCHEDULE_INTERVAL_MINUTES="1440"`（替代旧版 `0 8 * * *` / `60` 每小时一次）。
- `backend/app/services/workbench_settings.py`：`_interval_minutes()` 缺省兜底由 `60` 改为 `MAX_INTERVAL_MINUTES`（`1440`）。
- 直接更新本地 SQLite 数据库（`.data/print_platform.db`、`.data/verify_pdf.db`）的 `workbench_settings` 行至 `11:30,16:30` / `1440`。
- `docs/mysql-migration-v3.sql` 在 6b 节扩列之后新增幂等 `UPDATE`，自动将 MySQL 存量旧默认行（`08:00` / `60`）平滑升级为 `11:30,16:30` / `1440`。

#### 4. 全系统对比时间与任务执行耗时统一口径与实时动态计时改造
- **后端权威耗时与报表格式对齐**：
  - `backend/app/services/pdf_compare_store.py`：`_public()` 与 `_summary()` 统一输出带 `Z` 后缀的 UTC ISO 时间戳（`createdAt` / `finishedAt`）与权威 `durationMs`（运行中为 `null`，终态精确计算 `finished_at - created_at`）。
  - `backend/app/services/batch_pipeline.py` & `backend/app/services/batch_runner.py`：补齐取消与异常中断路径下子项 `item.duration_ms` 落库；`backend/app/services/batch_report.py` 新增 `_resolve_duration_ms()` 兜底终态耗时。
  - `backend/app/services/report_export.py`：`_format_duration_ms()` 统一与前端 `formatTaskDuration` 100% 一致（修复 `119.6s → 1m 60s` 四舍五入边界缺陷并支持小时级格式）。
- **前端全模块实时动态计时与 SSOT 收敛**：
  - 清除所有分散的重复 `formatDuration` / `formatDurationMs` 与客户端 `performance.now()` 秒表；`multiFormatHelpers.ts` 与 `AiObservabilityPanel.tsx` 统一委托 `taskDuration.ts`。
  - `src/App.tsx`、`src/components/RealPdfDualViewer.tsx`、`src/components/ComparisonJsonPanel.tsx`：PDF 工作台顶栏 KPI、通用 PDF 概览、底部状态栏、侧边执行进度头与进行中阶段步骤全部锚定后端时间戳实时每秒递增，任务完成/失败/取消立即停表并与后端 `durationMs`、`RecentCompareDrawer` 保持一致。
  - `src/components/BatchJobsPanel.tsx`、`src/components/BatchJobDetailWorkspace.tsx`、`src/components/BatchLedgerReportsSection.tsx`、`src/components/MultiFormatWorkbench.tsx`：全面接入 `<LiveTaskDuration>` / `useLiveNow`，彻底消除运行中任务静态显示 `—` 或计时停滞的问题。

#### 5. 批量任务页 MySQL 503 根治与数据库抗并发加固（`1038` / `1205/1213` / 连接池 / 精准分类诊断）
- `backend/app/api/v1/batch.py`：`GET /api/v1/batch/jobs`、`GET /api/v1/batch/jobs/{job_id}/items`、`GET /api/v1/batch/ledger-reports` 全面改造为两阶段 ID 分页，`batch_job_detail` 子项移至内存排序，彻底消除 MySQL `errno 1038 (Out of sort memory)`；`POST /api/v1/batch/jobs` 持久层异常补充底层 `errno` 日志。
- `backend/app/services/workbench_settings.py`：`ensure_settings()` 全部自动升级写入纳入 `begin_nested()` 保存点并兜底全部 `SQLAlchemyError`，首行 `INSERT` 增补 `IntegrityError` 并发重读，杜绝重部署冷启动并行只读请求互相锁死报 503。
- `backend/app/core/config.py` 与 `backend/app/main.py`：`database_pool_recycle_seconds` 默认值由 `1800` 调整为 `300` 秒降低死连接概率；全局 `SQLAlchemyError` 处理器新增 `_classify_db_error()` 按 `errno`（`1038` / `1406` / `1146` / `1054` / `1205` / `1213` / `2006` / `2013`）输出明确中文诊断与结构化 `details`。
- 新增回归测试 `backend/tests/test_batch_db_resilience.py`。

#### 6. 回归验证与离线部署包复核
- 新增后端回归测试 `backend/tests/test_report_push.py` 与 `backend/tests/test_duration_consistency.py`，补充 `backend/tests/test_policy_contract_fields.py`、`src/utils/pageElements.test.ts` 与 `src/utils/taskDuration.test.ts` 边界用例。
- 全链路质量门禁与离线部署包复核重建通过：
  - 前端 `npm run check`：`tsc --noEmit` 0 错误、**113/113** 单测通过、`vite build` 成功。
  - 后端发布契约门禁 `release_contract_gate`：**77 passed, 0 failed**；本轮新增/变更专项回归 **15 passed**。
  - 全量离线包：`idiff-1.0.0-linux-x86_64-offline-full.tar.gz`（`1.0.0+32dd6d024558`，`533,494,828 B`，`1,894` 文件，SHA-256 `704b19bcf4bd4e29fb77e4907566a775d8de2f9cb926dc2cabf4e8cf83f91c37`）。
  - 增量升级包：`idiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz`（`1.0.0+f23a34e2591e`，`65,898,865 B`，`1,784` 文件，SHA-256 `057976cdbd869d85feb42f75af742b04198651b9e087a1bc316506fc6651d443`）。

---

## 2026-12-22（周二）

### 4K 登录页画质升级、导航精简、4 角色 RBAC、账号与邮箱体系、对比报告推送、离线包全面复核及全系统测试契约收敛（`已完成` · `main` `f6c94f7`..`1d56531` + 本地收敛修复）

> 关联 PR：PR `#4`（`9262cc5`）、PR `#5`（`8726a2b`）、PR `#6`（`1d56531`）。
> 前端「更新日志」页（`src/data/roadmapSeed20261221.ts`、`src/data/roadmapSeed20261222.ts`）与后端种子数据（`backend/app/services/roadmap_seed_20261221.py`、`backend/app/services/roadmap_seed_20261222.py`）同步补齐 `RM-20261221-01` ~ `RM-20261221-03` 及 `RM-20261222-01` ~ `RM-20261222-07`。

#### 1. 登录页 4K WebGL2 渲染管线与画质升级（PR `#4` · `f6c94f7` / `9262cc5`）
- `src/components/login/sceneMath.ts`：原生画布坐标基准由 `1024×576` 升级为 `3840×2160`（4K UHD）。
- `src/components/login/craneSprites.ts`：飞鹤/远鸟精灵图集由 `96×84` 单元升级至 `256×224`（总图集 `4096×448`）。
- `src/components/login/LandscapeLiquidGlassRenderer.ts`：优先 WebGL2，启用 NPOT 三线性 Mipmap 与最高 8x 各向异性过滤；DPR 上限 `2.0`；5 层 FBM、羽化遮罩、5 分量 4K 水纹与 IGN 抖动消除 8-bit 色带；60fps ↔ 30fps 整数步进；支持 4K 素材多候选渐进回退（缺失时自动回落至 `RUI_wallpaper_clean.jpg` 等）；Canvas 2D 回退提升至 `1920×1080`。
- `src/components/login/LoginSceneCanvas.tsx`：新增 `opacity` 平滑淡入过渡。

#### 2. 导航精简与侧边栏交互清理（PR `#5` · `8726a2b`）
- 删除已退役「实施指南」（`/guides`、`MethodologyGuide.tsx`）与「关于系统」（`/help/about`），精简 `HelpCenterPanel.tsx` 为纯「使用指南」，同步清理 `workbenchRoutes.ts`、`navigationRegistry.ts`、`DirectoryPrimitives.tsx`、`App.tsx` 及治理单测。
- 移除 `SidebarNav.tsx` 展开/收起按钮的原生 `title` 及悬停快捷键气泡（`打开边栏 (快捷键 [)` / `收起边栏 (快捷键 [)`）。

#### 3. 4 角色 RBAC 权限体系、所属单位与「用户与权限」控制台（PR `#5` · `8726a2b`）
- 权限模型升级为 **4 角色 RBAC（`admin` / `reviewer` / `auditor` / `viewer`）+ 最小权限 Service Account**，新增独立正交只读角色 `auditor`。
- `users` 表新增 `org_name`（默认 `总公司`，附索引 `ix_users_org_name`）与 `is_active`；新增 Alembic 迁移 `20261222_0010_users_org_and_rbac_v2.py` 与幂等 SQL `docs/mysql-migration-v2.1-users-org-rbac.sql`。
- 后端 `auth.py`、`api/v1/auth.py`、`rbac_policy.py` 新增 `GET /api/v1/auth/users`、`PATCH /api/v1/auth/users/{username}`，内置「至少保留一名启用管理员」保护，停用或重置密码自动吊销会话。
- 前端上线 `src/components/UsersManagementPanel.tsx`（`/settings/users`），`navPolicy.ts` 与 `navigationRegistry.ts` 支持 `allowedRoles` 正交鉴权，`OperatorIdentityBar.tsx` 展示所属单位与角色。

#### 4. 全系统「工号」统一改为「账号」（PR `#5` · `8726a2b`）
- 登录页、右上角账号栏、用户管理、验收台账、后端认证报错文案、数据库表列注释及术语文档（`NAMING_AND_TERMINOLOGY.md`、`PRODUCT.md`、`DESIGN.md`）统一改为「账号」，严格保留电子保单业务字段（如 `网点销售人员工号`）。

#### 5. 用户强制绑定唯一邮箱与对比报告可选择推送（PR `#6` · `1d56531`）
- `users` 表新增必填唯一列 `email` 及唯一索引 `ux_users_email`；登录支持账号或绑定邮箱；创建/编辑强制校验格式与唯一性并写入审计日志。新增迁移 `20261222_0011_users_email_and_report_push.py` 与幂等 SQL `docs/mysql-migration-v2.2-users-email-report-push.sql`。
- 新增 `report_push_logs` 表（`ReportPushLogRow`）、推送服务 `backend/app/services/report_push.py` 及接口 `backend/app/api/v1/report_push.py`（`GET /recipients`、`GET/POST /report-pushes`），支持单份核验报告（HTML/Markdown/摘要）与批量报告（JSON/摘要）按角色或指定人员叠加推送、邮箱去重并复用 SMTP + `notification_outbox` 与 `REPORT_PUSH` 审计。
- 前端新建 `src/components/ReportPushModal.tsx` 并接入 `VerificationRecordsPanel.tsx` 与 `BatchLedgerReportsSection.tsx`。

#### 6. 离线部署包全面复核与加固（全量 + 增量升级 + 回滚）
- `scripts/build_civs_offline_packages.py`：`DEPLOY_DOCS` 补齐 `v2.1`/`v2.2` SQL 并改为缺失即中止；`UPGRADE_MANIFEST.json` 补齐 `20261222_0010`/`20261222_0011`、`additionalSqls`、`RELEASE.json`、`DEPLOY_OFFLINE_LINUX.md`、`ARCHITECTURE.md` 及新配置项。
- `docs/mysql-schema.sql` 补齐 `pp_schema_meta`（`2026.12.09.h1`）与 `alembic_version=20261222_0011` 初始化；`v2.1`/`v2.2` 新增条件式 `alembic_version` 同步；`v3` 防止重跑回退高版本；`schema_contract.py` 显式导入 `ReportPushLogRow`。
- `deploy/offline-install.sh` 补齐新 SQL 与运维脚本校验；`deploy/offline-upgrade.sh` 新增同目录自升级防误删守卫并同步更新 `RELEASE.json` 与根目录手册/架构文档（不覆盖目标机 `SHA256SUMS`）；`deploy/offline-rollback.sh` 同步恢复并清理新增清单，完善破坏性 DB 回滚告警。
- 对齐 `.env.example`、`deploy/env.example`（`BATCH_CRON="30 11,16 * * *"`、`1440`、`BOOTSTRAP_ADMIN_EMAIL`/`ORG_NAME`）与 `docs/DEPLOY_OFFLINE_LINUX.md`（修正场景 A 首装指引，新增 2026-12-22 离线升级说明）。
- 完成 Git Bash 沙箱实测：自升级拦截、保留 `.env`/`.data`/`vendor`/`SHA256SUMS`、升级文件更新及 `STAMP` 一键回滚全部通过。

#### 7. 全系统测试契约一致性审计、缺陷收敛与发布门禁
- **启动阻断与安全/逻辑修复**：
  - 补齐 `backend/app/api/deps.py` 缺失的 `get_settings`，解决 `report_push.py` 引起的 `ImportError` 启动阻断。
  - 移除 `auth.py` 与 `schema_migrate.py` 中所有 `username == "linbowen"` 硬编码提权/覆盖分支及 `DEFAULT_ADMIN_EMAIL` 默认绑定；`ensure_bootstrap_admin` 改为基于配置与「零启用管理员（`is_active=True`）」判定恢复并返回审计元数据（`main.py` 记录 `BOOTSTRAP_ADMIN_CREATED` / `BOOTSTRAP_ADMIN_RECOVERED`）。同步收紧 `0010`/`0011` 与 `v2.1`/`v2.2` 为非重升权/不覆盖既有邮箱的幂等迁移。
  - 修复 `governance.py`（`GET outbox/ai-logs/legal-holds`、`POST audit-logs*`）与 `records.py`（`POST/PATCH/exports/evidence`）硬编码 `require_admin_access` 导致 `auditor`/`reviewer` 误拦 `403` 的真实权限缺陷，抽离 `require_auditor_or_admin_access` / `require_reviewer_or_admin_access`；收紧 `GET /api/v1/report-pushes` 为 `REVIEWER_OR_AUDITOR_PLUS`。
  - `api/v1/auth.py` 拦截 `PATCH` `{"email": null}`（`400`）；`rbac_policy.py` 修正 `pub_email_db_host` → `pub_email_mysql_host`。
  - `yaml_engine.py` 在构造前通过 `yaml.compose_all` 无缓存递归遍历 AST 拦截 YAML 别名炸弹（`YAML-05`）；`image_engine.py` 在调用 Pillow 前前置有界 `zlib` PNG IDAT 流校验拦截解压炸弹（`IMG-05`）。
  - 恢复 `pdf_compare/engine.py` `_substantive()` 中 `risk="low" and informational=True` 优先返回 `False`，修复 `ProductManualPolicy` 降级演示人物姓名误判 `存在异常` 的回归。
- **契约对齐、动态测试与质量门禁**：
  - 同步 `backend/tests/snapshots/openapi_v1_contract.json` 至实测 **109** 条 `/api/v1/*` 路由（补齐漏记的 11 条 Phase 1A / 台账报表 / AI 探针路由）。
  - 重构 `test_track_s1_rbac_and_sessions.py`、`test_track_t1_openapi_and_e2e_contract.py`、`test_track_c1_migration_chain_and_doctor.py`、`test_schema_migrate.py`，移除硬编码路由数量断言，覆盖 4 角色 + 多 Service Account 动态矩阵、邮箱约束/登录、末位管理员保护、无硬编码提权、旧用户邮箱回填迁移及报告推送去重/审计/失败处理。
  - 对齐 2026-12-21 已批准策略下的既有测试断言（`test_pdf_compare.py`、`test_pdf_compare_metrics.py`、`test_phase3_and_phase4_v3_mutations.py`、`test_batch_pipeline.py`、`test_qingcloud_mysql_interval_pipeline.py`、`test_track_b1_policy_layer.py`、`test_phase2_features.py`、`test_compare_platform_api.py`、`test_ai_matrix_boundary.py`）。
  - `scripts/build_civs_offline_packages.py` 接入强制发布前质量门禁（默认前端 `check`/`typecheck+test` 与后端契约门禁，支持 `--full-tests` 全量回归；紧急 `--skip-tests` 标记 `testsVerified=false`）。
- **验证与产物**：
  - 前端 `npm run check`：`tsc --noEmit` 0 错误、`113/113` 单测通过、`vite build` 成功。
  - 后端全量 `pytest`：**`564 passed, 0 failed, 4 skipped`**（1 本地真实合同未在盘 + 3 Linux `/proc`）。
  - Alembic 实库迁移演练（`20261217_0009 → 20261222_0010 → 20261222_0011`）：通过，无重提权且 `ux_users_email` / `report_push_logs` 就绪。
  - 离线包通过 `--full-tests` 门禁签发（`testsVerified: true, testGateScope: "full"`）：全量包 `1.0.0+fad8544f8ccd`（533,471,520 B）、增量包 `1.0.0+9c1d26b0c346`（65,879,276 B）。

#### 8. 生产离线升级排障记录（`VM-0-73-kylin` · MySQL 迁移漏跑与 `schedule_time` `1406` 超长）
- **故障 1（启动拦截）**：执行 `./start.sh` 时 `validate_deployed_schema`（`backend/app/services/schema_migrate.py:381`）报错 `RuntimeError: 数据库结构缺少运行所需对象，请联系 DBA: users.email, users.org_name, users.is_active, report_push_logs`。
  - **原因**：`DATABASE_AUTO_MIGRATE=false` 下目标 MySQL 库仍停留在 `v3` / `20261217_0009`，缺少 `v2.1`（`20261222_0010`）与 `v2.2`（`20261222_0011`）新增对象；同时 `./start.sh --check` 仅运行 `doctor post`（依赖与导入检查），未预检 MySQL 表结构。
  - **处置**：备份后按序执行幂等脚本 `docs/mysql-migration-v2.1-users-org-rbac.sql` → `docs/mysql-migration-v2.2-users-email-report-push.sql`（两脚本均不含 `USE <db>;`，CLI 需显式传入库名）。
- **故障 2（运行期 503：`报告中心` / `工作台设置` 不可用）**：补跑 `v2.1`/`v2.2` 启动后，登录查看「报告中心」提示 `数据库暂不可用，请稍后重试或联系管理员`（`main.py:478` 全局 `SQLAlchemyError` 兜底）。
  - **实测日志定位**：`/idiff/.data/diagnostics/server.log` 与 `journalctl -u idiff` 均命中同一根因：
    - `GET /api/v1/workbench-settings` → `503`：`DataError(1406, "Data too long for column 'schedule_time' at row 1")`
    - `GET /api/v1/batch/ledger-reports?limit=50` → `503`：`DataError(1406, "Data too long for column 'schedule_time' at row 1")`
    - （同期 `GET /api/v1/verification-records`、`GET /api/v1/sessions/current`、`GET /api/v1/ignore-rules` 均为 `200 OK`。）
  - **根因**：存量库 `workbench_settings.schedule_time` 仍为旧版 `docs/mysql-migration-v2.sql` 定义的 `VARCHAR(5)`；`ensure_settings()`（`backend/app/services/workbench_settings.py:327-345`）在默认 `batch_cron="30 11,16 * * *"` 且 `schedule_interval_minutes=1440` 时会自动将旧默认值 `08:00 / 60m` 升级写入 `11:30,16:30`（11 字符）并 `flush()`，而启动校验 `validate_deployed_schema` 仅校验列名存在性、未校验列长度，且漏跑了新版 `docs/mysql-migration-v3.sql` 的 `6b` 扩列段。
  - **修复与应急方案**（已沉淀至 `docs/DEPLOY_OFFLINE_LINUX.md` 第十节）：
    - **根治（推荐）**：执行 `docs/mysql-migration-v3.sql`（`6b` 段，保留 `20261222_0010`/`20261222_0011` 版本号），或直接执行 `ALTER TABLE workbench_settings MODIFY COLUMN schedule_time VARCHAR(64) NOT NULL DEFAULT '11:30,16:30'` 与 `schedule_interval_minutes INT NOT NULL DEFAULT 1440`（无 `mysql` CLI 但应用账号有 DDL 权限时，可通过 `/idiff/backend/.venv/bin/python` 读取 `.env` 执行）。
    - **零 DDL 应急**：若无权限执行任何 SQL，可在 `/idiff/.env` 临时将 `BATCH_CRON` 改为非默认 `30 11,16 * * *` 值（如 `30 11 * * *`）并重启，跳过自动写入 `11:30,16:30`（不改已有调度行），待 DBA 扩列后再改回。
  - **后续改进项（待办）**：
    - `validate_deployed_schema` 补齐 `workbench_settings.schedule_time` 列长度 `>= 64` 校验（已于第 9 节完成落地）；
    - 评估让 `GET /api/v1/batch/ledger-reports` 只读路径进一步解耦 `ensure_settings()` 写入（已于第 9 节通过 `SAVEPOINT` 防御性回滚兜底，确保不击穿读路径）；
    - 评估为 `./start.sh --check` 增加可选/自动 MySQL 只读表结构预检。

#### 9. `schedule_time` `1406` 代码根治、SMTP 报告推送增强、单管理员与企业临时邮箱及离线包重签发
- **需求与背景**：针对 `VM-0-73-kylin` 生产升级中暴露的「报告中心」`503 数据库暂不可用`（`DataError 1406`）、报告推送 `gaierror [Errno -2]` DNS 解析失败、`STARTTLS` 握手不匹配，以及「仅限唯一管理员（`linbowen`）临时填写 `@ruiinsurance.com` 企业邮箱推送」业务需求，完成代码级根治、回归验证与离线包重签发。
- **架构设计与代码实现**：
  - **`schedule_time` 兼容与非阻断双层加固（`22d7fe9` 后热修）**：
    - `backend/app/services/schema_migrate.py`：`validate_deployed_schema()` 在 MySQL 方言下检测到 `workbench_settings.schedule_time` 列长度 `< 64` 时输出醒目 `WARNING`（**不再阻断启动**；此前 `22d7fe9` 的硬抛 `RuntimeError` 在无法立即执行 DDL 的 `VM-0-73-kylin` 上阻断了服务启动）；
    - `backend/app/services/workbench_settings.py`：`ensure_settings()` 将历史 `08:00 / 60m → 11:30,16:30 / 1440` 自动升级包裹于 `session.begin_nested()` `SAVEPOINT` 中；若仍遇 `DataError`（如旧库 `VARCHAR(5)`），仅回滚该自动升级、保留原值并记录清晰 `WARNING`，避免击穿 `/api/v1/workbench-settings` 与 `/api/v1/batch/ledger-reports`；同时 `update_settings()` 拦截 `schedule_time` `DataError` 并转为明确 `400 validation_error`（提示暂仅支持单时刻）。
  - **SMTP 主机清洗与 DNS 错误可诊断化**：
    - `backend/app/services/alert_notify.py`：新增 `normalize_smtp_host()`，自动剥离普通/全角/零宽空格、`smtp://` / `smtps://` / `http(s)://` 协议头、尾部路径与单冒号 `:port` 后缀（保留合法域名、IPv4 与 IPv6 字面量）；`send_smtp_mail()` 捕获 `socket.gaierror` 并转为含具体 `host:port` 与排查指引的 `ApiError(502, "smtp_dns_error", ...)`；
    - `backend/app/services/workbench_settings.py`：保存 `smtpHost` 时复用 `normalize_smtp_host()`；
    - `backend/app/services/report_push.py`：在 `deliver_outbox_item` 回调中捕获并原样透传 `ApiError`，消除 `RuntimeError: ApiError: ...` 二次包装。
    - 同步明确 `SMTPNotSupportedError: STARTTLS extension not supported by server` 排障口径：端口 `25` 明文中继切换「`STARTTLS 关`」，加密端口改用 `465`（隐式 SSL）或 `587`（STARTTLS）。
  - **管理员专属 `@ruiinsurance.com` 临时邮箱推送 + 严格单管理员约束**：
    - `backend/app/services/report_push.py` & `backend/app/api/v1/report_push.py`：新增 `validate_extra_emails()`（`^[a-z0-9._%+-]+@ruiinsurance\.com$`，大小写不敏感、单次上限 50 个，严格拒绝外部域名/子域/后缀伪造并返回 `400`，Fail-Closed）；仅真实管理员会话（`actorType == "user"` 且 `role == "admin"`）可传 `extraEmails`（否则 `403`）；`GET /api/v1/report-pushes/recipients` 返回 `canUseExtraEmails` 与 `allowedExtraEmailDomain` 作为前后端单一权威口径；合法临时邮箱自动与已选角色/账号去重，并以 `username="临时邮箱"`、`matchedBy="extra_email"` 落盘 `report_push_logs` 与 `REPORT_PUSH` 审计；
    - `src/components/ReportPushModal.tsx`：仅管理员展示「临时企业邮箱（仅管理员可用，仅限 `@ruiinsurance.com`）」输入框，实时校验与去重预览，存在任一无效/非企业域名时红字提示并禁用推送按钮；
    - `backend/app/services/auth.py` & `src/components/UsersManagementPanel.tsx`：保留「禁止降级/停用最后一名启用管理员」，新增「禁止新增/提权/启用第二名管理员」硬护栏（`409 conflict`；生产环境继续由 `BOOTSTRAP_ADMIN_USERNAME=linbowen` 指定唯一管理员，无硬编码提权分支），用户管理界面角色下拉同步锁定 `admin` 选项。
- **文档与工程知识库同步**：
  - 更新 `DEVLOG.md`、`docs/devlog/2026-12-22.md`、`docs/DEPLOY_OFFLINE_LINUX.md`（第十节新增 2 条离线排障记录）、`ENGINEERING_KNOWLEDGE.md`（新增 `EK-DB-06`）、`AGENTS.md`、`PRODUCT.md` 及前后端「更新日志」种子 `RM-20261222-08`。
- **测试验证与离线包状态**：
  - 新增并覆盖单测：`test_schema_migrate.py`（`validate_deployed_schema` 列长度拦截 + `ensure_settings` `DataError` savepoint 存活）、`test_alert_email.py`（SMTP 主机清洗 + `smtp_dns_error`）、`test_track_s1_rbac_and_sessions.py`（单管理员 `409`、非管理员 `extraEmails` `403`、外部域名/子域/伪造后缀 `400`、合法企业邮箱去重推送 `201`、`smtp_dns_error` 透传）。
  - 最终回归与离线包重签发结果：前端 `npm run check`（`tsc --noEmit` 0 错误、`113/113` 单测通过、`vite build` 成功）；后端全量 `pytest`：**`568 passed, 4 skipped, 0 failed`**（285.28s）；离线包经 `--full-tests` 门禁重签发并完成 SHA-256 与内容校验（`testsVerified: true, testGateScope: "full"`）：全量包 `1.0.0+e5cac821d443`（533,488,838 B，`1893` 文件，SHA-256 `592443bd00e5130aa079b5e9d8c43755f0383e7f06ade100194f5e54cdd83982`）、增量包 `1.0.0+3d19c9992e9d`（65,893,080 B，`1783` 文件，SHA-256 `2609753b2448d4f390006ef0ef3bb980ff90b70d594571dada998fcd2988d03c`）。

---

## 2026-12-21（周一）

### 界面精修、任务中心收敛、实时耗时统一与电子保单比对/调度核心规则升级（`已完成` · `main` `e737f26`..`1d84993` + 后续规则补丁）

#### 1. 登录页玻璃态精修与全局蓝角标加深（`e737f26`）
- **登录卡片零白条与高阶玻璃态**：修复登录卡片边缘细白条/隔断问题，在保持透明通透感的前提下增强高阶玻璃折射层次与边缘收敛。
- **全局方框四角折线加深**：在 `src/styles/visual-refinements.css` 与 `DESIGN.md` 中将全局方框四角折线（蓝色角标）调深并保持清晰美观的冷白纯蓝对比度。

#### 2. 任务中心架构收敛：执行方案 A（`7a1978b` / `8365171` / `fcbf2ed`）
- **精简左侧任务中心导航**：从侧边栏隐藏冗余的独立「单次任务」页面（`/tasks` 保留直达路由兼容），使「任务中心」聚焦于「批量任务」与「调度管理」两页。
- **顶栏轻量抽屉承接单次任务历史**：新增 `src/components/RecentCompareDrawer.tsx` 并接入 `AppShell.tsx` 顶栏，就地展示近期单次对比任务、实时进度与取消操作，避免用户频繁切换主导航。

#### 3. 侧边栏品牌区悬停切换与全系统任务耗时实时统一（`2c01687` / `1d84993`）
- **侧边栏悬停交互**：展开状态下悬停左上角「瑞智核芯 智核对比 IntelliDiff」品牌区提示「收起边栏」，点击收起；收起状态下悬停左上角 LOGO 提示「打开边栏」，点击完整展开（`SidebarNav.tsx`）。
- **统一后端锚定实时耗时机制**：新增 `src/utils/taskDuration.ts`、`src/hooks/useLiveNow.ts`、`src/components/LiveTaskDuration.tsx` 及单元测试 `src/utils/taskDuration.test.ts`。所有执行中任务均以后端真实启动时间为基准按秒实时动态刷新，跨刷新/路由切换保持连续准确，任务终态后自动停表并展示真实总耗时，确保前后端统计口径一致。

#### 4. 前端隐私路径清理与「主险产品名称」抽取重构
- **前端禁止展示服务器路径**：清理并过滤 `BatchJobDetailWorkspace.tsx`、`BatchJobsPanel.tsx`、`roadmapSeed.ts` 等前端展示中的 `/home/ruiapp` 等服务器绝对路径，防止泄露宿主机目录结构。
- **核心字段 `RiskName`（主险产品名称）精准抽取**：重构 `backend/app/services/doc_policies/policy_contract.py` 与前端 `src/utils/pageElements.ts`、`src/utils/pdfReconciler.ts`，优先定位「个人保险合同」页（通常为 PDF 第 3 页）右侧「投保险种」标题正下方的完整险种名称（支持多行拼接与书名号剥离），并保持空值 Fail-Closed 护栏。

#### 5. 批量任务基准/目标文档方向严格固化
- **青云对象存储 = 目标文档，服务器本地 = 基准文档**：全链路核查并固化 `backend/app/services/batch_pipeline.py`、`backend/app/services/batch_runner.py`、`backend/tests/test_vendor_local_pdf_pipeline.py` 中 `qingcloud_local` 流水线的配对方向，确保青云对象存储（S3）PDF 始终作为目标文档（`new_*` / `new_source_kind="S3"`），服务器本地 PDF（`VENDOR_PDF_DIR`）始终作为基准文档（`old_*` / `old_source_kind="LOCAL_VENDOR"`），杜绝角色混淆。

#### 6. 批量任务默认定时策略改为每日两次（11:30 / 16:30）
- **默认调度升级**：将默认批量定时策略从每小时一次（`0 8 * * *` + `60` 分钟）调整为**每天中午 11:30 与下午 16:30 自动执行两次**（`30 11,16 * * *`、`schedule_time="11:30,16:30"`、`schedule_interval_minutes=1440`），涉及 `backend/app/core/config.py`、`backend/app/models/workbench_settings.py`（`schedule_time` 扩列至 `String(64)`）、`backend/app/services/schema_migrate.py`（MySQL 幂等扩列迁移）、`backend/app/services/batch_scheduler.py`、`backend/app/services/workbench_settings.py`（自动升级未自定义旧默认记录）、`backend/app/api/v1/batch.py`、`backend/app/api/v1/workbench_settings.py`、`backend/app/main.py` 及 `backend/tests/test_config_batch_settings.py`。
- **前端多时刻调度面板**：升级 `src/components/BatchSchedulesPanel.tsx`、`src/components/WorkbenchSettingsPanel.tsx`、`src/components/SystemSettingsHub.tsx`，支持多固定时刻增删编辑、未来 5 次触发窗口实时推演及一键恢复默认（11:30 / 16:30）。

#### 7. 差异判定规则升级：排除版式与字体格式差异、内容不同必判严重、新增页数完整性校验
- **版式位移与字体格式不计为差异**：在 `backend/app/services/pdf_compare/engine.py`、`backend/app/services/final_verdict.py`、`backend/app/services/batch_audit.py`、`src/utils/pdfCompareHelpers.ts`、`src/components/BatchJobDetailWorkspace.tsx` 中统一过滤纯版式位移及 `layout`/`technical` 下的 `font`/`color`/`style`/`formatting`/`whitespace`/`page_geometry` 差异，前端不展示且不影响一致性裁决；同时严格保留 `pdf_object`（如 `font_encoding_cmap` 乱码损坏、数字签章、附件、超链接、表单域与图层）。
- **内容不同必判严重差异**：确保 `_CONTENT_TYPES`（`text`、`business_content`、`numeric`、`table_data`、`graphic`、`qr`）不被 `informational` 标记吞没；批量审计 `_map_compare_severity` 将内容类差异统一提升至至少 `major`（严重），高风险为 `blocker`（致命），并将 `text` 纳入 `isRuleException`。
- **目标文档页数完整性检查（1–2 页排版容差）**：在 `engine.py` 新增 `evaluate_page_count_integrity` 并在 `summary.pageCountIntegrity` 输出检查结果。目标文档比基准文档少 **3 页及以上**时强制产出高风险/致命级 `page_count_shortage` 差异（标签「严重缺页」）；因跨页排版重排引起的少 **1–2 页**（存在重排窗口 `reflow_windows > 0`）标记为 `tolerant_reflow` 并剔除对应缺页差异，不计为异常。

---

### 启动失败根因修复与全量质量门禁恢复（`已完成` · `main` `91f319b`）

#### 1. P0 启动阻断修复
- **`src/components/MultiFormatWorkbench.tsx`**：删除第 1265 行多余的闭合括号 `)`（引入于 `ac493ee6`），恢复 `vite build` 与 `tsc --noEmit` 正常编译。
- **隐藏的类型错误清理**（`MultiFormatWorkbench.tsx` 语法错误修复后由 `tsc --noEmit` 检出）：
  - `src/App.tsx`：对齐 `PdfCompareDiffType`（`'table'` → `'table_data'`）、`PdfLlmSemanticHint`（`reason` → `rationale`），移除已退役的 `onVerifySinglePage` / `onOneClickVerify` props。
  - `src/components/BatchJobsPanel.tsx`：对 `manualTimeValidation` 增加 `valid` 分支窄化后再访问 `startTime` / `endTime`。
  - `src/components/SystemSettingsHub.tsx`：对齐 `PlatformCapabilitiesResponse`（`formats` → `activeFormats` + `plannedFormats`）。
  - `src/components/TaskCenterPanel.tsx`：对齐 `UnifiedVerdict`（`PASS`/`FAIL`/`REVIEW_REQUIRED`/`INCOMPLETE`）、`UnifiedTaskStatus`（`succeeded`）与 `finishedAt`。
  - `src/components/VerificationRecordsPanel.tsx`：将不存在的 `evidenceImages` 统计改为基于 `checksSnapshot` 的 `evidenceOldPath` / `evidenceNewPath`。

#### 2. P1 测试体系统一
- 将 `src/utils/codeDiffHelpers.test.ts`、`src/utils/multiFormatHelpers.test.ts`、`src/utils/stage3DiffHelpers.test.ts` 由未安装的 `vitest` 迁移为项目统一的 `node:test` + `node:assert/strict`。
- 更新 `src/config/navigationRegistry.test.ts` 中过期断言：`CONTRACTS_ALIAS_PATH` 与 `EVIDENCE_PATH` 均指向规范路由 `VERIFICATION_RECORDS_PATH`（`/verification-records`）。
- 修复 `backend/tests/test_batch_ledger_report.py` 中 `test_batch_report_api_redacted_json_and_ledger_html` 的夹具字段、外键插入顺序与 `with TestClient(app)` 上下文管理器。

#### 3. P2 启动脚本与 UTF-8 诊断优化
- `start.ps1`（保持 UTF-8 BOM）：将 `*> $log` 与 `Tee-Object` 替换为 UTF-8 显式写入（`Out-File -Encoding utf8 -Width 4096` 与 `File::AppendAllText`），兼容 Windows PowerShell 5.1。
- `scripts/doctor.py`：新增 `_read_log_text`，自动兼容 UTF-16 BOM / UTF-8 BOM / UTF-8 / GB18030 日志并清除 ANSI 转义序列，确保 `.data/diagnostics/latest.txt` 可读。

#### 4. 提交前质量门禁
- 新增零依赖 `.githooks/pre-commit`（通过 `git config core.hooksPath .githooks` 启用）：变更涉及前端时自动运行 `npm run check`，涉及 Python 文件时自动运行 `py_compile`。兼容 Windows Git Bash 与 Linux 环境。

#### 5. 验证结果
- `npm run check`：`tsc --noEmit` 0 错误、`tsx --test` 108/108 通过、`vite build` 成功（1.50s）。
- 后端回归测试（`test_policy_contract_fields.py`、`test_batch_ledger_report.py`、`test_llm_triage_failed_trace.py`）：17/17 通过。
- `start.ps1 -CheckOnly`：通过（`可启动`，阻断 0、警告 0；内网 MySQL 不可达时自动回退至本地 SQLite）。
- 实机服务：`http://127.0.0.1:8011` 启动成功；真实浏览器验证 `/login` 正常渲染 WebGL 动态背景与登录表单，零控制台报错。
- 端口核查：`127.0.0.1:3000` 由 PID `53172`（`S:\nodejs\node.exe node_modules/vite/bin/vite.js`）占用，未作终止。

---

## 2026-12-20（周日）

### 2026-12-20 全量重构汇总：PDF 对比与保单核验彻底解耦、五大格式对比工作台差异化专精升级（`已完成` · `main` & `ai-studio-import`）

> 前端「更新日志」页（`src/data/roadmapSeed20261220.ts`）与后端种子数据（`backend/app/services/roadmap_seed_20261220.py`）同步新增 `RM-20261220-01` ~ `RM-20261220-06`。

#### 一、阶段一：通用「PDF 对比」与业务「保单核验」架构解耦（`d7c7282`、`7790197`、`487ef74`）

- **需求与设计**：解决内容对比「PDF 对比」与业务核验「保单核验」功能高度重叠的问题；借鉴 Adobe Acrobat Compare / Draftable，按 `generic_pdf` 与 `policy_verification` 双工作区模式隔离上传引导、结果摘要与合规门禁语义。
- **代码实现**：
  - 新增 `src/utils/pdfWorkspaceHelpers.ts` 与 `src/utils/pdfWorkspaceHelpers.test.ts`：封装双工作区模式定义、页面差异密度计算、通用版面统计与保单发版门禁汇总逻辑。
  - 新增 `src/components/GenericPdfOverviewStrip.tsx`（通用 PDF 4 格版面/文本变动摘要条）与 `src/components/PolicyReleaseGateBanner.tsx`（保单核验放行门禁横幅）。
  - 改造 `src/components/ThreeWayUploadPanel.tsx`、`src/components/RealPdfDualViewer.tsx` 与 `src/App.tsx`：按工作区模式自适应上传面板与双屏结果视图，并在 `RealPdfDualViewer` 顶部新增整卷「页面差异热力条（Page Heat Strip）」支持按页一键跳转。
- **审计结果**：7 个文件通过 UTF-8、导入导出与 Props 契约静态审计（0 问题）。

#### 二、阶段二：代码与图片对比工作台专精化及多格式全宽画布解放（`28a8d4f`、`a5ecbb6`、`ac493ee`）

- **需求与设计**：打破多格式对比工作台的窄侧栏同质化布局，借鉴 VS Code / GitHub Split Diff 与 Kaleidoscope / Percy 暗房视觉 QA 体验，为代码与图片打造差异化专精视图。
- **代码实现**：
  - 新增 `src/utils/codeDiffHelpers.ts` 与 `src/utils/codeDiffHelpers.test.ts`：提供 Hunk 上下文折叠、Unified Patch 生成与热力采样纯函数及单测。
  - 升级 `src/components/viewers/CodeDiffViewer.tsx`：支持 Split / Unified 双视图、未变更代码块折叠展开、右侧变更缩略热力标尺（Minimap）、Hunk 步进导航与一键复制标准补丁。
  - 升级 `src/components/viewers/ImageDiffViewer.tsx`：升级为暗房级视觉 QA 工作台，提供并排、卷帘滑块、洋葱皮叠印、像素差值高亮、闪烁对比 5 种模式，并配备同步十字准星（Crosshair）与局部放大镜（Loupe）。
  - 重构 `src/components/MultiFormatWorkbench.tsx`：解放主对比区为全宽画布，将统一差异检查器与 JSON 对比结果改造为按需滑出抽屉。
- **审计结果**：5 个文件静态审计 0 问题，推送后复核 `main` 分支 `public/fonts/` 离线字体目录 100% 完好。

#### 三、阶段三：结构化数据 / Markdown / 纯文本对比工作台专精化升级（`已完成` · `main` & `ai-studio-import`）

- **需求与设计**：分别借鉴 DataGrip / Beyond Compare Data Compare、GitHub Rich Diff / Notion 与 Kaleidoscope Prose Diff，补齐三类文本与结构化文档的领域专精交互与安全导出能力。
- **代码实现**：
  - 新增 `src/utils/stage3DiffHelpers.ts` 与 `src/utils/stage3DiffHelpers.test.ts`：通过索引访问类型复用 `StructuredExtensionPayload` / `MarkdownExtensionPayload` 契约，导出防公式注入 CSV 转义（`escapeSafeCsvCell`）、结构状态统计、宽表变更列筛选、结构/CSV 差异导出、Markdown 章节大纲提取与变更摘要生成函数及单测。
  - 升级 `src/components/viewers/StructuredDataViewer.tsx`：新增可点击状态筛选胶囊（新增/删除/修改/类型变更）、内联类型迁移徽章（`number → string`）、宽表 CSV **「仅变更列」** 切换与列结构 `+N / -M` 变更汇总、树节点悬停 **Copy Path** 及防公式注入 **导出差异 CSV**。
  - 升级 `src/components/viewers/MarkdownDiffViewer.tsx`：新增可折叠左侧 **文档章节大纲（TOC）**（含各章变更状态点与块计数）、**文档流卡片** vs **结构表** 双视图切换、**隐藏仅格式差异**（`source_only_changed`）开关与一键 **复制变更摘要**，保留预览 `iframe` 的 `sandbox=""` 与严格 CSP 隔离。
  - 升级 `src/components/viewers/TextDiffViewer.tsx`：新增 **Hunk Stepper**（`k/N 块`）、未变更上下文行折叠与行内展开、右侧 12px **Diff Overview Minimap** 热力标尺、**条款阅读排版 / 等宽文本** 切换与一键 **复制差异** 补丁，同时完整保留 `renderTextWithInlineSpans` 与 `AlignedLinesView` 对外导出。
- **审计与说明**：5 个文件静态源码、导出契约与 UTF-8 审计 0 问题（首轮拦截并修复了 3 处内联类型导入偏差）；沙箱未安装 `node_modules`，待本地/CI 执行 `tsc --noEmit`、`vitest` 与 `vite build` 终验。

#### 四、电子保单批量任务报告新增「脱敏版」模式（`37355a3` ~ `7f225b4` · `main` & `ai-studio-import`）

- **需求与设计**：满足电子保单批量报告脱敏外发需求，新增「脱敏版（`redacted=true`）」模式——隐藏所有核心字段提取数值，仅展示核心字段一致性结论与每个差异页的差异说明。
- **代码实现**：后端 `batch_report.py`、`report_export.py`、`batch.py` 支持 `redacted` 参数与逐页差异说明聚合；前端 `BatchLedgerReportsSection.tsx`、`BatchJobDetailWorkspace.tsx` 提供标准版/脱敏版切换与预览导出；`test_batch_ledger_report.py` 补齐单测覆盖。

#### 五、「任务中心」全局重构：单次任务 / 批量任务 / 调度管理职责解耦（`已完成` · `main` & `ai-studio-import`）

- **需求与设计**：重塑「任务中心」三页信息架构，消除视图重叠与 2,500+ 行单体组件负担。
- **代码实现**：`navigationRegistry.ts` 将 `/tasks` 更名为「单次任务」；`TaskCenterPanel.tsx` 去重视图切换器与跨区按钮；新建 `BatchJobDetailWorkspace.tsx` 承接 4 标签详情工作区（合同明细 / 异常与差异 / 报告与导出 / 执行日志）；`BatchJobsPanel.tsx` 瘦身为队列 + 折叠式手动跑批 + 4 格 KPI 筛选；`BatchSchedulesPanel.tsx` 修复健康状态解包与定时触发历史筛选。

#### 六、「数据源管理」「系统诊断」「操作审计」全局重构与职责去重（`已完成` · `main` & `ai-studio-import`）

- **需求与设计**：建立系统管理三大运维页的零重叠边界，补齐数据源实测连通性、诊断双标签可展开追踪与审计 CSV 合规导出能力。
- **代码实现**：新建 `DatasourcesPanel.tsx`（4 格实时接入状态条 + 按需连通性实测 + 扫描路径与 `..` 校验）并挂载至 `WorkbenchSettingsPanel.tsx`；重构 `SystemDiagnosticsSection.tsx`（3 格健康条 + 可收起 AI 实测面板 + AI 调用追踪/引擎双标签工作区与行内展开/复制 Trace ID）；重构 `AuditLogsView.tsx`（4 格可点击业务域 KPI 筛选条 + 单行搜索与精确操作下拉框 + 展开完整 JSON 载荷 + UTF-8 BOM CSV 导出）。

---

## 2026-12-19（周六）

### 2026-12-19 全量会话开发汇总：AI 基座默认兜底核对、多格式对比工作台统一升级、核验规则/系统设置/任务中心/质量与证据全局重构（`已完成` · `ai-studio-import` & `main`）

#### 一、主题一：封面险种名（`RiskName`）Fail-Closed 抽取与书名号清洗修复（`8bce555`、`95c66b0`、`0a7f577`、`dd94644`、`7edf553`）

- **需求与问题**：当电子保单封面页「险种名称」字段为空时，旧逻辑会跨页误抓取正文条款或样例/示例页（Demo Page）中的险种名，导致本应判定缺失的字段被错误填充；同时带中文书名号（`《...》`）的险种名与无书名号版本比对时易产生伪差异。
- **架构与代码实现**：
  - 后端 `backend/app/services/doc_policies/policy_contract.py`：强化封面页标签定位与空值 Fail-Closed 守卫，跳过演示/样例页，并在归一化阶段统一剥离书名号 `《》`。
  - 前端 `src/utils/pageElements.ts`、`src/utils/pdfReconciler.ts`：同步补齐封面标签识别、示例页过滤助手与书名号剥离逻辑，保持前后端口径一致。
- **测试与验收**：在 `backend/tests/test_policy_contract_fields.py` 与 `src/utils/pdfReconciler.test.ts` 新增封面空值 Fail-Closed、示例页跳过与书名号清洗回归用例，全部通过。

#### 二、主题二：PDF 对比默认调用 AI 基座兜底核对与交互链路收口（`9c4f27c`、`99fd970`、`3012e63`、`23b3521`、`53263bb`、`4b4bc51`、`06166ed`）

- **需求与设计**：删除对比工作台中的手工「本页核对」「全部页核对」两个按钮；默认所有双版对比在确定性引擎比对后均自动调用 AI 基座接口进行兜底核对，待 AI 兜底核对进入终态（成功、失败或显式跳过）后，侧边差异栏才完整展示全部差异结果，避免中间态误读。
- **技术改造与代码实现**：
  - 后端 `backend/app/services/ai_matrix.py`、`backend/app/services/pdf_compare/engine.py`、`backend/app/services/pdf_compare/llm_triage.py`、`backend/app/services/pdf_compare_store.py`：
    - 强制所有文档类型默认触发 AI 基座兜底核对，并在 `progress.steps[]` 新增 `llm_assist` 真实阶段进度标签与耗时上报；
    - 保留完整调用与失败追踪至 `ai_invocation_logs`（严禁静默吞错或虚构结果），并在未配置/异常时诚实降级终态。
  - 前端 `src/components/RealPdfDualViewer.tsx`、`src/components/PageElementsInspector.tsx`、`src/components/ThreeWayUploadPanel.tsx`、`src/components/AiObservabilityPanel.tsx`、`src/utils/compareApi.ts`、`src/utils/pdfCompareHelpers.ts`：
    - 移除 `RealPdfDualViewer` 与 `PageElementsInspector` 中的「本页核对」「全部页核对」按钮及对应手工核对处理函数；
    - 将 `verifyDone` 与侧边差异栏放行守卫 `shouldShowSidebarDiffPanel` 严格绑定至后端任务完成且 AI 基座兜底核对已落定（settled）；同步更新上传区 AI 开关与可观测面板文案。
- **测试与验收**：更新 `backend/tests/test_llm_triage_failed_trace.py`、`backend/tests/test_track_b_audit_fixes.py` 与 `src/utils/pdfCompareHelpers.test.ts`，验证 AI 阶段进度、失败追踪与侧边栏门控逻辑均符合预期。

#### 三、主题三：多格式内容对比工作台全面升级（对齐 `DESIGN.md` 与 PDF 对比页）（`1ceb29e`、`c94e19d`、`1dbd43b`）

- **需求与架构设计**：参照 `DESIGN.md` 切割玻璃规范与 PDF 对比页面，对代码（Code）、图片（Image）、纯文本（Text）、Markdown 与结构化数据（JSON/XML/YAML/CSV）5 类对比工作台进行系统级一致性与鲁棒性升级。
- **代码实现**：
  - 新增 `src/utils/multiFormatHelpers.ts` 与 `src/utils/multiFormatHelpers.test.ts`，统一多格式裁定标签、差异严重度映射、导出格式化与边界保护工具函数；
  - 重构 `src/components/MultiFormatWorkbench.tsx`：统一页头、双栏输入区（支持拖拽/粘贴/互换/常用模板）、4 格发丝线 KPI 摘要带、局部 `ErrorBoundary` 故障隔离边界与默认折叠的「JSON 对比结果」面板；
  - 全面升级 5 大查看器与统一侧栏：`CodeDiffViewer.tsx`、`TextDiffViewer.tsx`、`ImageDiffViewer.tsx`（含像素差异滑块/热力图/缩放联动）、`MarkdownDiffViewer.tsx`（源码 + 沙箱零 XSS 预览）、`StructuredDataViewer.tsx`（路径检索与类型高亮）及 `UnifiedDiffInspector.tsx`（搜索、严重度/分类筛选、上一处/下一处键盘导航与定位联动）。
- **测试与验收**：新增 `multiFormatHelpers.test.ts` 单元测试通过，全量查看器通过 TypeScript 静态检查与 `DESIGN.md` 规范复核（0px 直角容器、樱桃红 `#D2042D` 差异语义、无装饰性标题图标）。

#### 四、主题四：「核验规则」页面重构与“容差与忽略白名单”治理升级（`28e5b09`、`23794a9`）

- **需求与设计**：深度梳理「容差与忽略白名单」的业务价值（针对已知非实质性版式偏移、固定水印/页眉坐标或低风险格式差异提供受控豁免，同时保留全链路审计留痕），并对 `/settings/rules` 进行信息架构与安全护栏升级。
- **代码实现**：
  - `src/utils/ignoreRules.ts` & `src/utils/ignoreRules.test.ts`：与后端硬护栏（Hard Guards）全面对齐，明确将核心财务/法律强校验字段（保额、保费、证件号、签章等）纳入不可豁免保护清单，新增白名单规则命中模拟器与冲突校验。
  - 新增独立组件 `src/components/IgnoreRulesSection.tsx`，并在 `src/components/WorkbenchSettingsPanel.tsx` 集成：顶部新增规则健康度 KPI 发丝条、默认关注字段分组新增硬护栏徽标标识、白名单表单按需折叠展开、支持字段级/归一化坐标区域双模式、实时试算命中效果与两步防误删确认。
- **测试与验收**：`src/utils/ignoreRules.test.ts` 全量单测通过，硬护栏不可豁免边界与前后端契约一致。

#### 五、主题五：「系统设置」全局配置枢纽（SSOT Hub）重构与数据源去重（`e1f2f3c`、`09f8cff`）

- **需求与架构设计**：清理原「系统设置」页内与其余二级菜单严重重复的 7 标签大杂烩，借鉴 Linear / Vercel / GitHub Settings 的单一事实来源（SSOT）分层理念，将 `/settings` 重构为真正的「全局配置枢纽」。
- **代码实现**：
  - 新增 `src/components/SystemSettingsHub.tsx`：提供全域配置健康总览卡片（带一键直达核验规则、数据源、告警通知、操作审计、系统诊断的快捷入口）、AI 辅助护栏参数配置（默认启用、单次超时、最大入参差异条数、兜底抽取开关）、受控存储生命周期清理概览及本地工作台偏好设置（侧栏折叠记忆、默认缩放、高亮偏好等）。
  - 更新 `src/components/WorkbenchSettingsPanel.tsx`：移除冗余的 7 标签堆叠，将「数据源管理」（`/settings/datasources`）与「调度管理」（`/tasks/schedules`）清晰分离，仅在数据源页承接青云对象存储/基准源前缀与连通性配置，彻底消除跨页重复表单。
- **测试与验收**：所有配置项保持与 `/api/v1/workbench-settings` 完整兼容，底栏脏状态保存条与 `Ctrl+S / ⌘+S` 快捷键工作正常。

#### 六、主题六：「任务中心」3 页面（全部任务 / 批量任务 / 调度管理）职责解耦重构（`83bf7a0`、`b21751d`、`2c9a127`）

- **需求与架构设计**：重新划分「任务中心」下 3 个页面的边界，彻底消除「批量任务」与「调度管理」重复展示定时表单、以及「全部任务」与「批量任务」职责模糊的问题：
  - **全部任务（`/tasks`）**：全平台多格式对比任务（PDF / 代码 / 图片 / 文本 / Markdown / 结构化）统一监控列表与状态检索；
  - **批量任务（`/tasks/batch`）**：专注批量跑批执行、文档队列明细监控、断点续跑与批量报告 JSON 导出；
  - **调度管理（`/tasks/schedules`）**：独立承接自动跑批定时策略配置、下次触发倒计时、窗口规则与触发历史。
- **代码实现**：
  - 重构 `src/components/TaskCenterPanel.tsx`：增强多格式类型筛选、状态分布 KPI 与任务快速定位；
  - 新增 `src/components/BatchSchedulesPanel.tsx` 并在 `WorkbenchSettingsPanel.tsx` 中将 `/tasks/schedules` 路由委托给该独立组件；
  - 优化 `src/components/BatchJobsPanel.tsx`：将手动跑批日期时间范围栏升级为默认紧凑可折叠条，将原重复的定时调度配置卡精简为轻量状态摘要丝带（附一键跳转「调度管理」）。
- **测试与验收**：3 个页面职责清晰、零重复配置表单，兼容 `/batch-jobs` 历史路径。

#### 七、主题七：「质量与证据」全局精简重构（4 页→3 页：质量分析 / 验收台账 / 报告中心）（`8af21e7`、`14fac33`、`bc000d1`、`bd07286`）

- **需求与架构设计**：从全局系统视角重构「质量与证据」域，消除「质量分析」「验收台账」「证据与归档」之间的视图重叠，将左侧导航从 4 项精简为 **3 项**（`质量分析` / `验收台账` / `报告中心`），并保留 `/evidence`、`/contracts` 兼容路由重定向至验收台账对应视图。
- **代码实现**：
  - `src/config/navigationRegistry.ts`：移除独立导航项「证据与归档」，保留 `/evidence`、`/contracts` 别名与完整 RBAC 路由守卫。
  - `src/components/AcceptanceAnalyticsSection.tsx`：支持 `standalone` 纯洞察看板模式（`/quality/analytics`）——聚焦双轨通过率、风险分布、终验引擎占比、Top 缺陷排行与趋势图，点击任意指标或排行行可携带筛选条件跨页下钻至「验收台账」。
  - `src/components/VerificationRecordsPanel.tsx` + 新拆分的 `src/components/verificationRecordHelpers.tsx` 与 `src/components/VerificationRecordDetailModal.tsx`：
    - 解耦质量分析大看板，在「验收台账」顶部改用轻量 4 格可点击 KPI 筛选条；
    - 统一承载「核验明细」与「归档文件」双视图，补齐归档截图徽标与一键图文 ZIP/HTML 导出；将辅助格式化函数与详情/灯箱弹窗模块化拆分，显著提升可维护性。
  - `src/components/ArchivedEvidenceReportPreview.tsx`（报告中心 `/reports`）：新增单案报告实时关键词检索、结论筛选胶囊与「一键全选差异项」快捷操作，同步修复 `DESIGN.md` 视觉合规项（`0px` 直角面板、无标题装饰图标）。
- **测试与验收**：所有重构组件通过静态语法与类型校验，跨页下钻、批量导出、回收站与详情弹窗链路完整可用。

#### 八、本会话验收总览

- **分支与交付**：全部 7 大主题代码变更已按主题分批提交至 `ai-studio-import`（共 22 个原子提交，涵盖 41 个前后端源码与测试文件），并同步完成开发日志（`DEVLOG.md` / `docs/devlog/2026-12-19.md`）、核心规范文档（`DESIGN.md`、`PRODUCT.md`、`AGENTS.md`）与前后端应用内「更新日志」的同步更新，同时将本会话全部变更文件同步推送至 `main` 分支（严格保留 `main` 分支的 `public/fonts` 自托管字体资产）。

---

## 2026-12-18（周五）

### Google AI Studio 新版前端整合、企业级 7 域导航治理、报告中心与统一开发日志收敛（已完成 · main 7823845 / i-studio-import d053ac7）

#### 一、核心工作与修复内容

1. **前端编译与启动故障根因修复**：
   - 补齐 `src/App.tsx` 在 `/reports` 路由缺失的 `src/components/ArchivedEvidenceReportPreview.tsx`（报告中心），有机整合原有 `BatchLedgerReportsSection.tsx`（按批次验收台账报告）与后端 `POST /api/v1/verification-records/exports` 单案归档 HTML 报告在线沙箱预览及 HTML/Markdown/ZIP 导出；在 `src/utils/api.ts` 新增 `fetchRecordsExportHtml()`。
   - 修复登录页动态东方山水与 Clear Liquid Glass 折射引擎（`src/components/login/LandscapeLiquidGlassRenderer.ts`）因缺失 `/assets/RUI_wallpaper_brand_mask.png` 导致的 404 静默降级，补充 1×1 画布兜底逻辑并落盘占位资源 `public/assets/RUI_wallpaper_brand_mask.png`。
   - 修复 `package.json` 中 `dev`/`start`/`preview` 脚本与 `vite.config.ts` 的 Vite 8 `import.meta.dirname` 兼容问题。
2. **核心文档同步与双分支推送核验**：
   - 同步更新 `DESIGN.md`、`PRODUCT.md` 及前后端应用内更新日志（`src/data/roadmapSeed.ts`、`backend/app/services/roadmap.py`，条目 `RM-20261218-01`）。
   - 完成 `main` 分支提交推送（`7823845`）与 `ai-studio-import` 分支同步推送（`d053ac7`，严格排除 `public/fonts/`），核验本地与远端 Commit SHA 完全一致。
3. **单一权威逐日工程流水收敛（`DEVLOG.md`）**：
   - 将原本地忽略的 `development-log.md`（2026-11-13 至 2026-12-17 全量逐日流水）与原 `docs/development-log.md`（含 2026-12-17 专项二 `e483904`）无损合并为根目录单一受版本控制的 `DEVLOG.md`，消除双头维护冲突。
4. **全系统命名规范治理、独立事实审计与缺陷收敛**：
   - 建立前后端统一命名权威模块（`backend/app/services/batch_naming.py`、`src/utils/displayNaming.ts`）、跨端契约校验向量（`docs/naming-contract-vectors.json`）与规范文档（`docs/NAMING_AND_TERMINOLOGY.md`）。
   - 重构批量任务自动命名（`{业务场景} · {日期}[ {起止时间}][ #{序号}]`），支持历史记录展示层无损兼容、跨年日期保留 `YYYY-MM-DD` 与删除后单调递增序号（`next_batch_sequence_no()`），不改动底层数据库字段与枚举。
   - 独立审计并修复 `INCOMPLETE`（`覆盖不全`）vs `INDETERMINATE`（`无法判定`）、`rule_fallback`（`规则降级终验`）、`AcceptanceAnalyticsSection` 残留旧轨名、`BatchJobsPanel` 的 `EDOR_URL` / 原始英文日志级别及运行事件分层展示（主行简洁业务摘要 + 可展开原始技术详情）。

#### 二、验证结果

- `npm run typecheck`（0 错误）、`npm test`（85/85 通过，含跨端命名契约一致性测试）、`npm run build`（通过）、后端 `pytest` 25/25 通过及真实本地 FastAPI（`127.0.0.1:8012`）9 路 SPA/静态资源 + 6 路业务 API + 文本比对实机联调全通过。

---

## 2026-12-17（周四）

### 手动跑批全链路重构、归档 MySQL 1038 根治、历史日期与打印商本地目录递归配对修复及离线包全量复核（`已完成`）

#### 一、需求背景与全链路审计发现

1. **生产归档报错 `MySQL errno 1038 (Out of sort memory)` 双重根因**：
   - `backend/app/services/records.py:create_record()` 与 `get_record_round_comparison()` 在查询历史轮次时执行 `SELECT verification_records.* ... ORDER BY round_no DESC, created_at DESC, id DESC LIMIT 1 FOR UPDATE`，将 5 个多 MB JSON/TEXT 列（`compare_diffs_snapshot`、`checks_snapshot`、`v31_contract_json`、`top_diffs_summary`、`stats`）载入 MySQL `sort_buffer_size`（默认 256KB），导致已有历史记录的保单在重复跑批归档时必然崩溃。
   - `backend/app/services/batch_verify.py` 将批量工作目录临时文件名 `old-platform.pdf` 透传给引擎后，`documentKey` 回退为 `old-platform`，导致不同保单跨单串联轮次并放大排序溢出。
2. **手动跑批强制重跑语义与终态失真**：
   - `batch_runner.py` 在 `force=True` 时仍读取 `qingcloud_pdf_downloads` 复用本地旧缓存文件（`qingcloud_reused=1`，0 次 S3 下载），且 `POST /api/v1/batch/jobs` 未传时间窗口时未默认强制重跑。
   - `batch_audit.py:summarize_job()` 将全败标为 `COMPLETED_WITH_ERRORS` 而非 `FAILED`，将青云有保单但零匹配或空窗口笼统标为 `COMPLETED`（「已完成」），缺少实时阶段与细粒度执行统计。
3. **历史日期扫描返回「无符合条件保单」**：
   - `s3_client.py:collect_qingcloud_date_pdfs()` 在 `date_layout == "day"` 全天窗口 `[00:00, 24:00)` 下仍强制要求对象 `LastModified` 落在当日，导致跨午夜或次日同步入库的历史日期目录（如 `12/16/` 中 `LastModified` 为 `12/17` 的文件）被静默过滤。
   - `BatchJobsPanel.tsx` 切换为历史业务日期时未自动将结束时间切为 `24:00`，沿用今日当前时刻导致历史目录保单被截断。
4. **打印商本地目录 `/home/ruiapp/rzpdf` 误报未找到保单、留待配对**：
   - `vendor_pdf_loader.py` 原仅检索平铺根目录 `{VENDOR_PDF_DIR}/{policyNo}.pdf`，未递归扫描日期/业务子目录，也未兼容大小写 `.PDF` 及标准化保单号配对；`s3_client.py` 时间窗口模式用原始文件名覆盖了已提取的标准化保单号，且缺少不可读子目录异常与文件缺失的区分。
5. **离线部署包复核发现遗漏**：
   - `build_civs_offline_packages.py` 漏打 `docs/mysql-migration-v3.sql`、`docs/mysql-migration-v3-rollback.sql`、`scripts/verify_manual_batch_rerun.py`，`UPGRADE_MANIFEST.json` 漏列 `20261217_0009`。

#### 二、架构设计、技术改造与代码实现

1. **MySQL 1038 根治与批量归档隔离**
   - `backend/app/services/records.py`：`create_record()` 改为仅投影 `(id, round_no)` 轻列排序加锁；`get_record_round_comparison()` 改用轻列排序 + 按主键回查 `stats`，彻底消除多 MB JSON 列进入 MySQL `sort_buffer_size`。
   - `backend/app/services/batch_verify.py`：批量 `policy_contract` 强制以权威 `policy_no` 作为 `documentKey`，拦截 `old-platform`/`new-platform` 临时文件名污染。
2. **手动跑批独立强制全量重跑与真实阶段指标**
   - `backend/app/services/batch_runner.py`、`backend/app/api/v1/batch.py`：手动跑批默认 `force=True`（`executionMode="MANUAL_FULL"`），禁用历史指纹跳过与青云本地缓存复用，每次强制实时查青云、重新拉取 PDF 并调用真实对比引擎；定时跑批（`trigger="SCHEDULE"`）完整保留原有增量去重与缓存复用机制；`qingcloud_local` 补齐 `s3QingcloudScanRoot` 持久化。
   - `backend/app/services/batch_audit.py`、`src/types/batch.ts`、`src/components/BatchJobsPanel.tsx`：重构 `summarize_job()` 终态规则（全败 → `FAILED`、青云有单零匹配 → `COMPLETED_WITH_ERRORS` 绝不误报正常「已完成」），新增 `build_execution_summary()` 输出实时阶段与 10 项权威指标。
3. **历史日期全天扫描与前端日期联动修复**
   - `backend/app/services/s3_client.py`：在 `date_layout == "day"` 全天窗口 `[00:00, 24:00)` 下，以日期目录路径作为权威业务日分桶，兼容跨午夜/次日同步上传与年末跨年缓冲，同时继续拦截往年残留文件；部分时段窗口保持严格左闭右开 `[start, end)` 过滤并补充 `qingcloud_scan_all_filtered_by_window` 诊断日志。
   - `src/components/BatchJobsPanel.tsx`：切换为任意历史/非当日业务日期时自动将扫描窗口设为全天 `[00:00, 24:00)`（支持手动点击修改自定义时段），切回今日恢复 `[00:00, 当前时刻)`。
4. **打印商本地目录递归索引、标准化配对与精准错误分类**
   - `backend/app/services/vendor_pdf_loader.py`：新增单次只读递归索引 `scan_vendor_pdf_index()`，支持根目录平铺及任意日期/业务子目录递归扫描（拦截符号链接越界、跳过系统归档子目录），建立精确主干与标准化保单号双索引（杜绝短号子串跨单碰撞）；多文件按业务日期精准消歧，无法消歧时返回 `MATCH_CONFLICT`；精准区分 `NOT_FOUND`（附生效目录/扫描目录数/总 PDF 数）、`DIR_NOT_FOUND`、`DIR_PERMISSION_DENIED`、`SCAN_ERROR`（不可读子目录绝不误判为文件缺失）、`PERMISSION_DENIED`、`CORRUPTED_PDF`、`INVALID_PATH`。
   - `backend/app/services/s3_client.py`、`backend/app/services/batch_runner.py`、`backend/app/services/batch_pipeline.py`：青云时间窗口扫描统一采用 `extract_policy_no_from_filename()` 标准化保单号；批量扫描阶段整批构建一次 `VendorPdfIndex` 并向执行阶段透传 `target_date` 与 `direct_path`，落盘 `vendorPdfDir`、`vendorScannedDirs`、`vendorTotalPdfFiles`、`vendorScanErrorCount`。
5. **离线部署包复核修复与内网验收交付**
   - `scripts/build_civs_offline_packages.py`、`deploy/offline-install.sh`、`scripts/verify_manual_batch_rerun.py`、`docs/DEPLOY_OFFLINE_LINUX.md`：补齐 `docs/mysql-migration-v3.sql`、`docs/mysql-migration-v3-rollback.sql`、`scripts/verify_manual_batch_rerun.py` 及 `UPGRADE_MANIFEST.json` 的 `20261217_0009` 迁移清单；统一内网验收脚本默认端口为 `8011`；更新部署文档中 `VENDOR_PDF_DIR` 递归检索与 3 连跑验收说明。

#### 三、测试验证与验收结果

- **后端自动化与 E2E 测试**：
  - `backend/tests/test_manual_batch_full_rerun_e2e.py`：验证同时间窗口连续 3 次手动跑批生成 3 个独立任务、3 次查青云、9 次新鲜 S3 下载、9 次真实对比引擎调用（`round_no=[1,2,3]`）、定时跑批增量无回归及 MySQL 1038 SQL 零大 JSON 排序审计。
  - `backend/tests/test_batch_time_window_boundaries.py`：验证历史目录跨日上传纳入、往年文件排除、年末跨年缓冲及部分时段严格左闭右开边界。
  - `backend/tests/test_vendor_local_pdf_pipeline.py`：验证多层嵌套子目录、大小写 `.PDF`、标准化文件名配对、跨日消歧、冲突拦截、子串免疫、不可读子目录不误判及端到端批量核验。
  - 全量批量回归套件 `59 passed`，专项回归套件 `28 passed`。
- **前端构建与测试**：`npm run build` 构建通过，`npm test` 全量 `72 passed, 0 failed`。
- **离线部署包构建与校验**：全量包（`idiff-1.0.0-linux-x86_64-offline-full.tar.gz`，1,874 文件，SHA256 `32f24b5cc70bbb4fcc125f82e582972aed00a808893f13d47b73672d50a5df70`）与增量升级包（`idiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz`，1,764 文件，SHA256 `2256b09f297b2c1e1e913a5c122bf14737c1f50b5aabbc4ba17761ff77af5541`）均通过外层 `.sha256`、包内 `SHA256SUMS` 逐文件校验、全 `.sh` 纯 LF 与 `0755` 权限校验及零敏感/禁止文件校验。


---

### 核心字段值渲染修复、台账报告核心矩阵口径收敛与验收台账 MySQL 503 根治（已完成 · main e483904）

#### 一、根因定位
1. **核心字段在台账报告显示为空（`— | —`）**：`final_verdict.py:evaluate_core_field_verdict()` 输出字段键为 `oldValue`/`newValue`，而 `report_export.py:build_batch_ledger_html()` 仅读取 `oldPdfValue`/`newPdfValue`（且旧单测夹具手工写了 `oldPdfValue`），导致生产环境所有批次 HTML 台账报告核心字段基准值/目标值恒显示为 `—`。
2. **台账报告混入非核心信息**：`build_batch_ledger_html()` 及 `GET /api/v1/batch/ledger-reports` 使用全量 `evaluate_final_verdict()` 裁决并渲染了全文档 10 通道覆盖状态（`text=partially_verified, visual=degraded`）、非阻断未检查区域、跨源冲突、全文 200+ 差异计数、全链路 `notes` 及引擎差异卡片，未严格限定于核心核验矩阵。
3. **核验通道完整性分析与批量契约补齐**：`pdf_compare` 引擎在真实 52 页含大量差异的保单上对非 1:1 确信页及配准拒绝低 SSIM 页如实上报 `partially_verified`/`degraded`（符合 Fail-Closed 铁律，严禁降标掩盖）；同时排查发现 `batch_pipeline.py` 归档批量 `VerificationRecordRow` 时漏写了 `v31_contract_json`，导致批量台账缺失 v3.1 覆盖度契约。
4. **验收台账页面报「数据库暂不可用（HTTP 503）」**：定位到四重叠加根因——(a) `verification_records` 缺少 `created_at` / `(deleted_at, created_at)` 索引，MySQL 8.0 对含多 MB JSON 列执行 `ORDER BY created_at DESC` 触发 `errno 1038 (Out of sort memory)`；(b) `GET /api/v1/batch/ledger-reports` N+1 循环加载 `pdf_compare_tasks.result_json` 与 `v31_contract_json` 触发 MySQL 读取超时；(c) `docs/mysql-migration-v2.sql` 与 `docs/mysql-schema.sql` 滞后于 Alembic `0004`–`0008`，且 `ensure_schema()` 漏调 `register_all_models(Base)`、Alembic `0006`/`0007` 非幂等；(d) `batch_pipeline.py:_commit_with_retry()` 未覆盖 MySQL `1205`/`1213` 瞬时锁重试。

#### 二、修复与交付
- **`backend/app/services/final_verdict.py`、`backend/app/services/report_export.py`**：双键兼容输出并读取 `oldPdfValue`/`oldValue`、`newPdfValue`/`newValue` 与 `exemptReason`；将批次台账 HTML 报告及含核心矩阵的单笔导出严格限定为核心核验矩阵字段、对比结论与统计口径，彻底移除非核心通道状态与全文差异噪声。
- **`backend/app/services/batch_report.py`、`backend/app/api/v1/batch.py`**：新增 `build_batch_report(..., core_matrix_only=True)` 轻量通道供 `/batch/ledger-reports` 与 `/batch/jobs/{id}/ledger-report` 使用，跳过 `pdf_compare_tasks.result_json` 及延迟加载 `compare_diffs_snapshot`/`v31_contract_json`。
- **`backend/app/services/records.py`、`backend/app/services/analytics.py`、`backend/app/services/batch_pipeline.py`、`backend/app/models/records.py`**：`list_records()` 改为两阶段 ID-first 分页杜绝 MySQL `1038`；`analytics` 延迟加载 `v31_contract_json`；批量归档补齐 `v31_contract_json` 与 MySQL `1205`/`1213` 提交重试；为 `verification_records` 新增 `ix_verification_records_created_at` 与 `ix_verification_records_deleted_created`。
- **`backend/app/services/schema_migrate.py`、`backend/alembic/versions/`、`docs/mysql-schema.sql`、`docs/mysql-migration-v3.sql`、`docs/mysql-migration-v3-rollback.sql`、`deploy/offline-upgrade.sh`、`docs/DEPLOY_OFFLINE_LINUX.md`**：补全 `register_all_models(Base)`，将 Alembic `0006`/`0007` 幂等化，新增 `20261217_0009_ledger_sort_indexes.py` 与适用于内网存量 `ppf` 库的幂等增量升级脚本 `mysql-migration-v3.sql` 及回滚脚本。

---

### 批量任务数据库瞬时 503 修复、80+ 页 PDF OCR 动态超时预算重构、手动跑批全量重跑与离线部署包重建校验（`已完成` · `main` `2ee0f5d` · 已推送远端）

#### 一、需求背景与问题清单

1. **内网 Linux 触发批量任务瞬时报错「数据库暂不可用」**：前端点击「立即执行跑批」后弹出 `数据库暂不可用，请稍后重试或联系管理员`，约 3 秒后自动消失且后台任务实际正常执行。
2. **52 页及 80+ 页长文档 OCR 单阶段超时误杀**：52 页合同（双端共 57 页需 OCR）在稳定推进至 `39/57 页`（约 `6.3s/页`、无卡死）时，于 `246.7s > 246s` 被 `stage_timeout` 强杀；生产环境后续还将出现超过 80 页的扫描/混排 PDF，亟需系统性治理。
3. **手动「立即执行跑批」全量重跑语义**：用户手动触发指定时间窗口跑批时，应对窗口内全部保单重新执行 PDF 对比，不受历史对比记录、任务状态与指纹去重限制；同时保持定时跑批的增量去重与跨批补齐机制不变，并完整保留历次历史记录以便独立查询追溯。
4. **离线部署包复核重建与 Git 远端一致性同步**：复核并重新构建、校验最新 Linux x86_64 全量/增量离线部署包，确保代码、配置、依赖与部署文档完全一致，并将本地全部未推送提交同步至 `origin/main` 完成 SHA 与代码内容一致性核验。

#### 二、架构设计与技术改造

1. **批量任务数据库锁竞争与瞬时 503 治理**
   - **两阶段无锁僵尸任务回收**：将 `recover_stale_running_jobs()` 改为先执行无锁只读查询检测是否存在 `updated_at < cutoff` 的候选项（正常轮询 99.99% 直接返回 `0`，彻底消除 `GET /api/v1/batch/jobs` 在 InnoDB `REPEATABLE READ` 下对活跃 `RUNNING` 任务加 `FOR UPDATE` 排他/间隙锁导致的锁等待或死锁）；仅在确有超时候选时，按主键 `id IN (...)` + `FOR UPDATE SKIP LOCKED`（非 SQLite 方言）定向收口。
   - **读接口降级与触发后审计容错**：`GET /batch/jobs` 与 `GET /batch/ledger-reports` 通过 `_safe_recover_stale_running_jobs()` 包装机会性回收，遇瞬时锁异常仅告警回滚而不返回 `503`；`POST /batch/jobs` 在 `run_batch()` 已落库并拉起后台线程后，将 `record_audit_log()` 纳入 `_sqlite_write_guard` + `_commit_with_retry` 及容错捕获，避免审计提交瞬时争用把已运行的跑批误报为 `503`。
   - **前端消除并发请求风暴**：`BatchJobsPanel.tsx` 在 `runBatch()` 乐观合入新建任务并避免 `setSelectedId` effect 与显式 `loadDetail()` 重复发出 8+ 并发查询；`loadDetail()` 在单个子请求瞬时失败时保留已有详情状态避免界面闪烁。
2. **80+ 页长文档 OCR 遥测打通与动态超时治理**
   - **打通 OCR 页数遥测与跨阶段粘性保留**：新增 `parse_ocr_progress_counts()`，在 `batch_pipeline.py`、`pdf_compare_store.py` 与 `ProgressStallTracker.observe()` 中统一提取并粘性保留 `ocrPagesTotal` 与 `completedPages`（修复此前 `scan_pages` 恒为 `0`、`per_scan_page_seconds` 实际失效及 OCR 结束切入 `match` 阶段后预算回缩的缺陷）。
   - **OCR 阶段与总预算按页弹性伸缩**：`ocr` / `ocr_qr` 阶段 `stage_limit` 改为按 `stage_base + max(0, max_pages - 30) * per_extra_page_seconds + scan_pages * per_scan_page_seconds` 动态计算（受 `dyn_task_limit` 约束），同步修复 `batch_runner.py` 中 `compute_effective_batch_item_timeout()` 与 `_effective_timeout_for()` 计入粘性 `scan_pages`；将 `per_scan_page_seconds` 默认值由 `4.0s` 提升至 `8.0s`、硬上限 `hard_cap` 由 `900s` 提升至 `2400s`（40 分钟），同时保留 `progress_stall_timeout = 120s` 确保真正卡死进程 2 分钟内快速止损。
   - **诊断文案去重**：修复 `_format_timeout_diagnostics()` 重复拼接 `单阶段执行超时（单阶段执行超时（...））` 的问题，并在超时详情中补充 `OCR页数`。
3. **手动「立即执行跑批」全量重跑与定时增量隔离**
   - **前后端契约**：前端 `BatchJobsPanel.tsx` 在「立即执行跑批」提交 `POST /api/v1/batch/jobs` 时显式携带 `force: true` 并更新提示语；后端 `_batch_run_admitted` 对手动时间窗口触发在未显式传入 `force=false` 时默认 `force=True`，定时任务（`trigger="SCHEDULE"`）及旧版无时间窗口调用维持 `force=False` 增量去重语义。
   - **四条管道严格独立执行**：在 `qingcloud_local`、`qingcloud_oracle`、`qingcloud_mysql` 与 `legacy_s3_local` 扫描路径中，`force=True` 时跳过历史指纹去重且不混入/改写跨批 `WAITING_PAIR` 历史记录；每次重跑均独立新建 `BatchJobRow`、`BatchJobItemRow`、`PdfCompareTaskRow` 与 `VerificationRecordRow`，历史记录完整保留、独立可查。
4. **Linux 离线部署包配置与文档对齐**
   - 同步更新 `.env.example`、`deploy/env.example`、`docs/DEPLOY_OFFLINE_LINUX.md` 与 `scripts/build_civs_offline_packages.py`（`UPGRADE_MANIFEST.json` 的 `newEnvVarsToReview` 新增 `BATCH_ITEM_TIMEOUT_PER_SCAN_PAGE_SECONDS=8`、`BATCH_ITEM_TIMEOUT_MAX_SECONDS=2400`、`COMPARE_TIMEOUT_PER_SCAN_PAGE_SECONDS=8`、`COMPARE_TIMEOUT_MAX_SECONDS=2400`），核验 `deploy/offline-upgrade.sh` 与 `deploy/offline-rollback.sh` 备份替换清单与清单文件完全一致。

#### 三、关键代码变更清单

- `backend/app/services/batch_audit.py`：两阶段无锁 + `FOR UPDATE SKIP LOCKED` 僵尸任务回收。
- `backend/app/api/v1/batch.py`：读接口机会性回收降级、触发后审计日志重试与容错、手动时间窗口默认 `force=True`。
- `backend/app/services/execution_governance.py`：`parse_ocr_progress_counts()`、`ProgressStallTracker` OCR 进度识别与 `stage_limit` / `per_scan_page_seconds=8.0` / `hard_cap=2400.0` 动态预算。
- `backend/app/services/batch_pipeline.py`、`backend/app/services/pdf_compare_store.py`：进度快照写入并粘性保留 `ocrPagesTotal` / `completedPages`。
- `backend/app/services/batch_runner.py`：弹性超时计入粘性 `scan_pages`、修复超时文案重复前缀、四条管道 `force=True` 严格隔离跨批历史项。
- `backend/app/core/config.py`、`.env.example`、`deploy/env.example`、`docs/DEPLOY_OFFLINE_LINUX.md`、`scripts/build_civs_offline_packages.py`：显式暴露并对齐长文档超时环境变量与离线升级清单。
- `src/components/BatchJobsPanel.tsx`：手动跑批显式传 `force: true`、消除重复并发拉取与详情闪烁、更新交互说明。
- `backend/tests/test_batch_db_resilience_and_ocr_timeout.py`：新增 8 项端到端与单元回归测试。

#### 四、测试验证、离线包产物与远端同步验收结果

| 验证项 | 实测结果 |
|---|---|
| 新增与核心治理测试（`test_batch_db_resilience_and_ocr_timeout.py` 等 4 套件） | **26 passed, 0 failed**（覆盖无锁 stale 回收、瞬时 DB 锁降级、`POST /batch/jobs` 审计容错、52 页/57 OCR 页原场景、80+ 页/160 OCR 页弹性预算、120s 真卡死止损、手动全量重跑与定时增量隔离） |
| 扩展批量与可靠性回归套件（`test_batch_api.py` / `test_batch_pipeline.py` / `test_pdf_compare_and_batch_reliability.py` / `test_batch_time_window_boundaries.py` / `test_vendor_local_pdf_pipeline.py`） | **全部通过（0 failed）** |
| 前端类型检查与生产构建 | `npx tsc --noEmit` **0 错误**；`npm run build` **PASS**（2.18s） |
| Linux 离线全量包（基于干净提交 `2ee0f5d`，`dirty=False`） | `dist-offline/idiff-1.0.0-linux-x86_64-offline-full.tar.gz`（`529,680,525` B，1,870 文件，Bundle `1.0.0+04bc55e1c6c7`，SHA-256 `c14c5627af961613381c4fae09f8519ca0c295959fe62a84cd7c3fc9b91084cf`，`.sha256` 校验通过） |
| Linux 离线增量升级包（基于干净提交 `2ee0f5d`，`dirty=False`） | `dist-offline/idiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz`（`62,083,334` B，1,760 文件，Bundle `1.0.0+8f92f57a5cd9`，SHA-256 `a44f2d4492dcff7d0c2321dfe0d3631c26c58ae75231662793e14acef61316e0`，`.sha256` 校验通过） |
| Git 提交与远端一致性核验 | `main` 推送 `380d564..2ee0f5d` 至 `origin/main`；`LOCAL_HEAD == ORIGIN_MAIN == ls-remote = 2ee0f5d4929f7d82d2e33d998402ec9ba723d3ad`，`git diff HEAD..origin/main` 为 `0` 行差异 |

---

## 2026-12-16（周三）

### 对比报告核心证据恢复、结论中文化、DESIGN.md 视觉统一与验收台账按批次重构

#### 一、背景与改造目标

1. 恢复对比报告中的「引擎差异与结构化证据」模块，仅统计和展示与核心对比矩阵字段直接相关的差异及结构化证据，排除无关噪声。
2. 统一对比报告中「结论」与状态字段的中文表述（如 `match` → `一致`、`BOTH_DIFF` → `双端差异`、`PASS` → `一致`、`FAIL` → `不一致` 等），不改动底层状态定义。
3. 将单笔与批量 HTML 对比报告视觉样式统一收口至 `DESIGN.md`（直角 `0px` 主容器与表格/KPI/差异框、仅徽章 `2px` 微倒角、四角建筑刻度、樱桃红 `#D2042D` 语义色、`≥ 12px` 字号底线）。
4. 重构批量任务报告与验收台账展示逻辑：以批次为最小报告生成、归档与展示单位；前端验收台账新增「批量任务报告」主视图，支持按单日及日期范围检索、筛选、在线预览与导出完整批次报告，同时不影响单笔对比与核验明细功能。

#### 二、关键代码变更

- `backend/app/services/report_export.py`：新增 `filter_core_matrix_diffs`（按核心对比矩阵 `fieldKey` / `fieldLabel` / 差异值关联过滤并按 ID 去重）、`format_check_status_zh` / `format_verdict_zh` / `format_risk_zh` / `format_diff_type_zh` / `format_doc_type_zh` / `format_exec_status_zh` 统一中文化映射；抽取共享 `_SHARED_REPORT_CSS` 对齐 `DESIGN.md`；在单笔与批次报告中恢复核心矩阵相关的「引擎差异与结构化证据」并修正 `diffCoreFields` 统计口径。
- `backend/app/services/batch_report.py`：在批次报告摘要中补充互不重叠的 `abnormalPolicies`、`passRate` 与 `totalCoreFieldsDiff` 对齐字段，确保统计口径与展示层完全一致。
- `backend/app/api/v1/batch.py`、`backend/app/services/rbac_policy.py`：新增 `GET /api/v1/batch/ledger-reports`（支持 `date`、`dateFrom`、`dateTo`、`status`、`q` 及业务时区边界校验）与 `GET /api/v1/batch/jobs/{job_id}/ledger-report?inline=true` 在线预览支持，并纳入 RBAC 显式路由策略。
- `src/components/BatchLedgerReportsSection.tsx`、`src/components/VerificationRecordsPanel.tsx`、`src/App.tsx`：新增验收台账「批量任务报告」主视图，按批次展示保单总数、一致数、差异数、异常数、通过率与核心差异数，支持单日/日期范围检索与 `z-50` 弹窗在线预览/导出完整报告，完整保留单笔核验明细与归档文件。

#### 三、回归验证结果

- 后端测试：`pytest backend/tests/test_batch_ledger_report.py backend/tests/test_track_s1_rbac_and_sessions.py backend/tests/test_track_a1_reliability.py backend/tests/test_track_b_audit_fixes.py backend/tests/test_batch_report.py`（29 passed），及全量 `batch_report / batch_ledger / report_export / rbac` 回归（19 passed）。
- 前端校验：`npx tsc --noEmit` 通过，`npm test` 72/72 通过（含 `u1DesignGovernance.test.ts`），`npm run build` 生产构建通过。

#### 四、同日补充修复（核心矩阵证据收紧、隔离子进程槽位泄漏与 AI 基座 HTTP 401 自愈）

1. **核心矩阵证据严格收口（`backend/app/services/report_export.py`）**：收紧 `filter_core_matrix_diffs`，当核心对比矩阵存在时，未带 `fieldKey`/`fieldLabel` 的引擎差异仅关联到存在实际差异的核心矩阵字段，彻底避免全一致或正文偶然提及核心字段名时的无关差异混入。
2. **PDF 隔离子进程启动握手与队列槽位防泄漏（`backend/app/services/pdf_compare_store.py`）**：
   - 在 `_warm_compare_worker_loop` 与 `_WarmCompareSlot.ensure_started` 增加显式就绪握手与 30s 启动超时，子进程启动异常时快速失败并清理进程树，不再长期占满槽位。
   - `_WarmComparePool.acquire` 增加超时与预热让出机制（真实对比任务到达时立即中止后台预热释放槽位），并将 `_WARM_POOL.acquire` 纳入 `GLOBAL_RESOURCE_GOVERNOR` 的 `try...finally` 保护，彻底消除 `当前活跃槽位 1/1` 泄漏引发的 120s 排队超时。
3. **AI 基座场景调用 HTTP 401 自愈与诊断（`backend/app/services/model_scene.py`）**：
   - 为 Token 缓存增加凭证指纹校验（`.env` 凭证变更自动失效旧 Token）。
   - 正式场景调用（`matrix_review` / `final_verify`）在 `scene_call` 返回 HTTP 401 且刷新 Token 后仍被拒时，自动降级为仅携带 `token` Header（省略 `appId` Header）重试，成功即缓存该凭证的免 `appId` Header 偏好；若双模式均 401，输出包含 `getToken` 返回 `appId` 比对与平台授权检查的诊断提示。
   - 回归验证：`pytest backend/tests/test_batch_ledger_report.py backend/tests/test_model_scene.py -k "core_matrix or 401 or ai_invocations_persist"`（7 passed）及 Windows 实机 `spawn` 隔离子进程握手验证通过。

#### 五、同日 AI 401 复核、文档治理与 Linux 离线部署包重建校验

1. **AI 基座 401 令牌过期与直调请求头对齐（`backend/app/services/model_scene.py`、`.env.example`、`deploy/env.example`、`docs/DEPLOY_OFFLINE_LINUX.md`）**：
   - 核验 `scene_call` 返回 HTTP 401 或业务 `code=401` 时，由 `_review_locally` 触发 `_ensure_token(..., failed_generation=generation)` 清理旧令牌并以 `autoFlush=True` 重新调用 `/api/getToken` 刷新令牌后重试；排除 `token_fetch` 阶段无效循环；若刷新后因携带 `appId` Header 仍 401 则自动降级仅携带 `token` Header 并记住该凭证偏好。
   - 对齐直调场景接口规范（仅需 `token` Header，无需附带 `appId` Header），将 `.env.example`、`deploy/env.example`、`docs/DEPLOY_OFFLINE_LINUX.md` 与 `scripts/build_civs_offline_packages.py` 中的推荐配置统一更新为 `MODEL_SEND_APP_ID_HEADER=false`。
   - 全量 `pytest backend/tests/test_model_scene.py` 通过（37 passed）。
2. **核心文档与前端更新日志同步**：同步更新 `DESIGN.md`、`PRODUCT.md`、`AGENTS.md`、`docs/development-log.md`，以及前端/后端「更新日志」种子 `src/data/roadmapSeed.ts`、`backend/app/services/roadmap.py`（`RM-20261216-01`）。
3. **Linux x86_64 离线部署包重建与全量校验**：执行 `python scripts/build_idiff_offline_packages.py` 重新构建全量包与增量升级包，逐项校验外层 `.sha256`、内层 `SHA256SUMS`、`.sh` LF 行尾与 `0755` 权限、无 `.env/.data/.venv/.pdf/Docker` 泄漏、99 个 Linux wheels + Python 3.11.18 + PP-OCRv4 + `libgomp.so.1`（全量包）、`UPGRADE_MANIFEST.json` 与 `offline-upgrade.sh`/`offline-rollback.sh` 路径一致性，以及最新前后端产物完整性：

| 包 | bundleVersion | 文件数 | 体积 | 归档 SHA-256 |
|---|---|---:|---:|---|
| full | `1.0.0+281c37c9725b` | 1870 | 505.1 MB | `994984e3bab017957b6b3cd38f96646d751461b391f0dbb9bdcede33c031bcee` |
| upgrade | `1.0.0+74381a462f6b` | 1760 | 59.2 MB | `031fd058c5c05ffe0c591898a8d697659d39100e82b38bb564ab2d01eb6a826e` |

#### 六、同日修复 AI 基座 `code=400` 场景参数个数不匹配

1. **根因定位**：已发布场景提示词模板（`backend/app/prompts/scenes/audit.txt` 及 `docs/ai-base-scene-prompts.md`）仅定义了 **3** 个占位符（`{taskType}`、`{title}`、`{articleContent}`），但 `backend/app/services/model_scene.py` 的 `_matrix_params()` 默认发送了 **4** 个参数（多传了历史遗留的 `articleRefineContentLength`），导致 AI 基座平台参数个数校验不通过并返回 `code=400`（`【scene_rejected/scene_call】AI 基座场景业务失败（code=400）`）。
2. **代码与文档修复**：
   - `backend/app/services/model_scene.py`：默认 `promptParams` 严格收敛为与 `scenes/audit.txt` 一致的 3 个参数（`taskType`、`title`、`articleContent`），并保留可选环境变量 `MODEL_INCLUDE_CONTENT_LENGTH_PARAM=true` 兼容历史 4 参数场景；同时在 `code=400` 时输出明确的参数变量排查提示。
   - `docs/ai-base-scene-prompts.md`：同步将参数表收敛为 3 项并注明对齐规则。
   - `backend/tests/test_model_scene.py`：新增 `test_prompt_params_strictly_match_scene_audit_template_placeholders` 自动校验代码发送参数集合与 `scenes/audit.txt` 占位符集合完全一致，全量 `test_model_scene.py` 通过（38 passed）。

#### 七、同日调整打印商 PDF 获取路径为部署服务器本地目录（`VENDOR_PDF_DIR`）

1. **需求与改造范围**：
   - **打印商 PDF**：不再通过 Oracle 查询获取，默认切换为 `BATCH_PIPELINE_MODE=qingcloud_local`，直接从可配置的部署服务器本地只读目录 `VENDOR_PDF_DIR`（`10.154.0.73` 默认 `/home/ruiapp/rzpdf/`）读取 `{保单号}.pdf`。
   - **打印平台 PDF**：保持现有青云对象存储扫描、下载与缓存逻辑完全不变。
   - **原有逻辑保留**：将原 Oracle 查询及获取逻辑注释停用，不删除代码以便后续随时恢复。
2. **代码实现与异常处理**：
   - 新增 `backend/app/services/vendor_pdf_loader.py`：实现 `check_vendor_pdf_dir`、`resolve_vendor_pdf_path`、`lookup_vendor_local_pdf`，覆盖目录不存在（`DIR_NOT_FOUND`）、目录/文件读取权限不足（`DIR_PERMISSION_DENIED` / `PERMISSION_DENIED`）、文件不存在（`NOT_FOUND` -> 标记 `SKIPPED` + `WAITING_PAIR` 支持补齐后跨批重配）、非法保单号与路径越界/符号链接逃逸（`INVALID_PATH`）、空文件/非 `%PDF-` 魔数/超限/损坏文件（`CORRUPTED_PDF`）的结构化异常处理与日志记录，严格只读不改动源文件。
   - 更新 `backend/app/core/config.py`、`backend/app/services/batch_runner.py`、`backend/app/services/batch_pipeline.py`、`backend/app/api/v1/batch.py`、`src/types/batch.ts`、`src/components/BatchJobsPanel.tsx` 与 `.env.example` / `deploy/env.example` / `docs/DEPLOY_OFFLINE_LINUX.md`。
3. **测试与交付**：新增 `backend/tests/test_vendor_local_pdf_pipeline.py`，全量回归 `test_vendor_local_pdf_pipeline.py` + `test_config_batch_settings.py` + `test_qingcloud_oracle_pipeline.py` + `test_oracle_batch_daily.py` + `test_batch_ledger_report.py`（35 passed）及前端 `tsc --noEmit` + `npm test`（72/72 passed），并重新构建校验 Linux 离线全量/增量部署包。

---

## 2026-12-15（周二）

### 离线部署包重建校验：对齐 HEAD `51b670f`、增量清单与升级/回滚脚本

#### 一、背景与目标

上一轮 `dist-offline` 产物 `RELEASE.gitCommitSha` 仍为 `c94431d`（且 `dirty=true`），未覆盖后续工作台 UI 收口提交；增量包 `UPGRADE_MANIFEST.replacedPaths` 亦未列出升级脚本实际替换的 `docs` / `.env.example`。本轮按 `docs/DEPLOY_OFFLINE_LINUX.md` 全量重建并校验全量安装、增量升级与回滚路径。

#### 二、已完成动作

1. **打包脚本**：`scripts/build_civs_offline_packages.py`（经 `build_idiff_offline_packages.py` 入口）将 `UPGRADE_MANIFEST.replacedPaths` 与 `deploy/offline-upgrade.sh` / `offline-rollback.sh` 对齐，补入 `docs`、`.env.example`。
2. **重建**：`python scripts/build_idiff_offline_packages.py`（含 `npm run build`），产物写入 `dist-offline/`。
3. **文档**：`docs/DEPLOY_OFFLINE_LINUX.md` 明确增量包含 `.env.example`，并要求 `replacedPaths` 与升级/回滚脚本一致。
4. **校验**：外层 `.sha256`、内层 `SHA256SUMS` 全量通过；`gitCommitSha=51b670f…`；99 wheels；无 `.env`/`.data`；升级包不含 wheels/OCR/Python 归档；前端含「高亮显示」与品牌栈、无「跨页重排流」。

#### 三、产物指纹（最终包）

| 包 | bundleVersion | 归档 SHA-256 |
|---|---|---|
| full | `1.0.0+970b40d3811b` | `56bf4d4742da86572ec515acd7c4826094c26af481399ccc248e9d62787d31ed` |
| upgrade | `1.0.0+f845a54752d1` | `dc2c87b0983f00b973b661f4ca60ce135a3fa06a673e10e3821bdd539383a0a3` |

> 说明：本轮工作区含未提交的打包/文档修正，故 `RELEASE.dirty=true`；`gitCommitSha` 已对齐 `51b670f5da379491990c161bd4529aa9e8ddcd6e`。内网正式冻结前可先提交修正再于干净检出重打一版。

### 三栏 PDF 对比工作台顶栏收口：移除跨页重排流、高亮开关归位、缩放上限与按钮去图标

#### 一、需求背景与改造目标

针对双版 PDF 三栏语义对比工作台（`RealPdfDualViewer`）顶栏控件做一轮交互收口，降低视图切换噪音、把画布联动开关统一靠右，并补回可关闭的画布高亮控制：

1. 删除视图态「跨页重排流」，视图模式收敛为「双栏页对照 | 视觉热力图」。
2. 在「同步滚动」旁增加「高亮显示」开关（默认开启，仅双栏对照画布生效）。
3. 画布放大比例上限由 `145%` 提升至 `200%`（下限仍为 `70%`）。
4. 「同步缩放 / 同步滚动 / 高亮显示」三枚开关统一置于顶栏容器最右侧。
5. 「本页核对 / 全部页核对 / 归档至验收台账」去掉装饰性前置图标（加载中仍保留旋转指示）。

#### 二、技术改造与代码实现

1. **视图态收敛（`src/components/RealPdfDualViewer.tsx`、`src/utils/viewerRegistry.ts`）**：
   - `viewMode` 类型由 `'side' | 'reflow' | 'heatmap'` 收敛为 `'side' | 'heatmap'`；移除 `renderReflowPane`、`reflowAvailable` / `hasReflowOrMultiPageMatches` 前端引用及相关 lucide 装饰图标导入。
   - `viewerRegistry` 中 PDF 双屏查看器 `supportedModes` 同步去掉 `'reflow'`。
   - 热力图空态文案去掉「切回跨页重排流」引导，仅提示切回「双栏页对照」。
2. **顶栏联动开关与缩放（`RealPdfDualViewer.tsx`、`src/index.css`）**：
   - 新增本地状态 `highlightsOn`（默认 `true`），画布 `highlightsVisible = viewMode === 'side' && highlightsOn`。
   - `setPaneZoom` 钳制范围改为 `Math.max(70, Math.min(200, …))`。
   - 顶栏右侧 `.wb-bench-toolbar-sync`（`margin-left: auto`）并列「同步缩放 / 同步滚动 / 高亮显示」三枚 `GlassSwitch`；`.wb-bench-toolbar` 去掉仅靠 `space-between` 的隐式分栏，改为明确靠右钉住联动开关组。
3. **核对 / 归档按钮去图标**：三枚主操作按钮改为纯文字；「本页核对 / 全部页核对」仅在 loading 时保留 `Loader2` 旋转指示。
4. **规范同步（`DESIGN.md`、`AGENTS.md`）**：
   - `DESIGN.md` 模块 4 与画布缩放契约、Change Log 同步记录：无「跨页重排流」、顶栏右侧三开关、缩放 `70%–200%`、核对/归档无装饰图标；侧栏继续不放「高亮差异」开关。
   - `AGENTS.md` 通用文档 / 侧栏 UX 不变量同步：高亮由工作台顶栏「高亮显示」控制；双屏视图仅 `双栏页对照 | 视觉热力图`。

#### 三、变更文件与验证说明

| 路径 | 变更要点 |
|---|---|
| `src/components/RealPdfDualViewer.tsx` | 删 reflow 视图；加高亮开关；缩放上限 200%；三开关靠右；核对/归档去图标 |
| `src/utils/viewerRegistry.ts` | PDF viewer `supportedModes` 去掉 `reflow` |
| `src/index.css` | `.wb-bench-toolbar` / `.wb-bench-toolbar-sync` 靠右布局 |
| `DESIGN.md` | 模块 4、缩放契约与当日 Change Log |
| `AGENTS.md` | 侧栏高亮与视图态不变量 |

本轮为前端工作台顶栏 UI/UX 收口，未改动 `backend/app/services/pdf_compare/*` 冻结引擎、协议或任务表；后端 Ground Truth / 多格式引擎回归未纳入本轮范围。前端以既有类型与设计规范对齐为准，待工作台实机点验：视图切换仅两态、高亮可关可开、缩放可达 200%、三开关靠右、三按钮无装饰图标。

### 内网 AI 基座全链路修复与可观测性持久化、工作台 Agent 过程式进度、核心字段矩阵收敛及离线部署包复核重构

#### 一、需求背景与改造目标

1. **内网 AI 基座调用失败与监控空白排查修复**：公司内网 Linux 服务器（`/civs`，`deploy/offline-nohup.sh` 启动）部署后，调用公司瑞博士 AI 基座（`http://10.0.131.90`）在场景接口阶段返回 `HTTP 401`，且前端「AI 调用情况」无任何记录、「系统诊断」误判未配置，无法有效定位故障。需端到端审查配置加载、URL 归一化、鉴权请求头大小写、超时上限、异常捕获、数据库持久化及前端诊断展示，确保所有成功、失败及降级调用均可追溯，严禁使用模拟数据或测试桩。
2. **双版文档对比工作台精简与 Agent 过程式实时进度**：
   - 删除画布上方运行中进度文案；工作台元信息条仅保留「文档类型」与「文档标识」；删除顶部状态栏重复展示的「文档标识」。
   - 在右侧「差异清单」区域，比对进行中以类似 AI Agent 的中文过程式时间线动态呈现任务读取、解析、分析、比对与结果生成各阶段的真实执行状态与操作摘要，严禁虚构进度。
   - 切换公司 AI 基座应用标识为 `rizecore-aip`（真实密钥仅保存在本地/服务器 `.env`，绝不入库 Git）。
3. **核心字段对照矩阵收敛与规范落盘**：从核心字段对照矩阵中移除「附加险保障表（`RiderSchedule`）」；完整梳理电子保单（16 项）与产品说明书（10 项）核心字段清单并形成 `docs/core-fields-reference.md`。
4. **Linux 离线部署手册与离线包全面复核重构**：全面核对 `docs/DEPLOY_OFFLINE_LINUX.md`、打包脚本与运维脚本（全量安装、增量升级、版本回滚、`nohup` 与 `/civs → /idiff` 迁移），修正过时项并重新构建、校验全量与增量离线压缩包。

#### 二、架构设计与技术改造

1. **AI 基座协议对齐与精确请求头通道（`backend/app/services/model_scene.py`）**：
   - 补齐 `.env` 兜底加载（测试环境自动禁用防污染）、`AI_*` 兼容环境变量别名，以及裸地址 `MODEL_BASE_URL` 自动补全 `/api/domain/call/` 与推导 `MODEL_TOKEN_URL`（`/api/getToken`）。
   - 针对 Python `urllib.request` 会将自定义 HTTP 头自动 Title-Case（导致 `token` → `Token`、`appId` → `Appid` 触发内网网关 `401`）的问题，实现 `_ExactHeaderHTTPConnection` / `_ExactHeaderHTTPSConnection` 保留原始大小写线缆请求头，同时不破坏既有 `_HTTP.open` 测试钩子；新增 `MODEL_SEND_APP_ID_HEADER` 开关与 `MODEL_USER_INFO` 独立 `appId` 支持。
   - 将 AI 场景调用默认超时由 `8s` 提升至 `30s`（环境变量上限 `120s`），并在 `workbench_settings.py` 自动升级历史默认值 `8.0 → 30.0`。
   - 新增 `config_diagnostics()` 与 `diagnose_ai_base()`（含 DNS/TCP/getToken/场景调用分段探针，遇 `HTTP 401` 时自动执行携带与不携带 `appId` 头 A/B 诊断并输出脱敏排障建议）。
2. **AI 调用全链路持久化与实时诊断（`ai_observability_store.py`、`main.py`、`governance.py`、`doctor_diagnose.py`）**：
   - 在 `backend/app/main.py` 显式导入 `app.models.reliability` 确保 `ai_invocation_logs` 等表随 ORM 元数据注册。
   - 在 `ai_observability_store.py` 新增幂等落库 `persist_ai_traces()`（按 `traceId` 去重、带 savepoint 防缺表崩溃）与 `list_persistent_ai_invocations()`，并接入同步/异步 PDF 比对（`pdf_compare_store.py`）、批量流水线（`batch_pipeline.py`）与终验接口（`api/v1/pdf.py`）；`llm_triage.py` 与 `final_verify.py` 在未配置、禁用、跳过、策略冲突等路径均补齐真实事件记录。
   - `GET /api/v1/pdf-compare/ai-invocations` 融合数据库持久化台账与内存环形缓冲，同时返回 `invocations` 与 `items` 字段；新增 `POST /api/v1/governance/ai-probe`（管理员权限，已纳入 `rbac_policy.py`）供「系统设置 → 系统诊断」一键实测连通性与 401 排查；升级 `scripts/doctor_diagnose.py` 的 `--check ai` 分段输出。
3. **工作台精简与真实 Agent 过程式进度（`pdf_compare_store.py`、`RealPdfDualViewer.tsx`、`App.tsx`、`AiObservabilityPanel.tsx`、`SystemDiagnosticsSection.tsx`）**：
   - `pdf_compare_store.py` 的 `_write_progress` 与 `_public` 真实记录按时间顺序推进的 `progress.steps[]`（阶段名称、状态、百分比、耗时 `elapsedMs` 及真实操作明细 `updates[]`）。
   - `RealPdfDualViewer.tsx` 删除画布上方进度文本、将元信息条收敛为仅保留「文档类型 / 文档标识」，并在右侧「差异清单」侧栏实现基于 `progress.steps[]` 的中文 Agent 过程式执行时间线；`App.tsx` 删除顶部状态栏重复的「文档标识」并修复登录态下自动拉取 `invocations ?? items`。
   - `AiObservabilityPanel.tsx` 与 `SystemDiagnosticsSection.tsx` 修复状态计数与配置判断，展示 HTTP 状态码、重试次数、上游错误码、平台 traceId、接口路径、失败阶段与诊断提示，并集成「实测 AI 基座连通性」按钮与持久化调用日志检索表。
4. **核心字段对照矩阵收敛与规范文档（`policy_contract.py`、`ai_matrix.py`、`final_verify.py`、`docs/core-fields-reference.md`）**：
   - 移除电子保单核心字段矩阵中的 `RiderSchedule`（附加险保障表），保单核心字段收敛为 16 项、产品说明书保持 10 项；多附险明细差异继续由正文/表格比对层完整承载。
   - 新建 `docs/core-fields-reference.md`，完整记录电子保单 16 项与产品说明书 10 项核心字段的 `fieldKey`、中文名称、默认关注状态、AI 出站脱敏标记、抽取归一化规则及 Fail-Closed 终验护栏。
5. **Linux 离线部署手册、运维脚本与离线包复核重构（`docs/DEPLOY_OFFLINE_LINUX.md`、`scripts/build_civs_offline_packages.py`、`deploy/offline-upgrade.sh`、`deploy/offline-nohup.sh`）**：
   - 修正部署手册中残留的 `civs` 服务名、`MODEL_APP_ID="aikb"`、`build_offline_bundle.py` 旧脚本名、缺失的 `20261214_0008` 迁移链及不存在的 `m0_intranet_readonly_checks.sql` 引用；补充 `MODEL_APP_ID="rizecore-aip"` / `MODEL_USER_INFO` / `MODEL_SEND_APP_ID_HEADER` / `MODEL_TIMEOUT_SECONDS` 配置示例、目录树中 `offline-nohup.sh` / `offline-upgrade.sh` / `offline-rollback.sh` / `core-fields-reference.md` 说明及 AI 401/超时/无日志排障条目。
   - 打包脚本 `DEPLOY_DOCS` 纳入 `core-fields-reference.md`，`UPGRADE_MANIFEST.json` 纳入新增 AI 环境变量提示；`deploy/offline-nohup.sh` 兼容识别历史 `civs.pid`；`deploy/offline-upgrade.sh` 同步迁移范围提示至 `20261214_0008`。

#### 三、测试验证与验收结果

| 验证项 | 命令 / 范围 | 实测结果 |
|---|---|---|
| 后端 AI 基座、可观测性、RBAC、终验与核心矩阵回归 | `pytest`（`test_model_scene.py`、`test_ai_matrix_boundary.py`、`test_llm_triage_failed_trace.py`、`test_vision.py`、`test_track_s1_rbac_and_sessions.py`、`test_track_l1_logging_outbox_and_lifecycle.py`、`test_track_b_audit_fixes.py`、`test_track_b2_product_manual_and_llm.py`、`test_batch_verify.py`、`test_five_gaps_remediation.py`） | **PASS**（首批 66/66 + `RiderSchedule` 移除后 60/60 全部通过） |
| 前端类型检查、单测、设计治理与生产构建 | `npm run check`（`tsc --noEmit` + `tsx --test` + `vite build`） | **PASS**（0 TS 错误，**72/72** 单测通过，`dist/` 构建成功） |
| Linux x86_64 离线全量包 & 增量升级包构建与校验 | `scripts/build_idiff_offline_packages.py --skip-build` + 压缩包完整校验脚本 | **PASS**：全量包 `idiff-1.0.0-linux-x86_64-offline-full.tar.gz`（`1869` 文件 / 99 wheels / Python 3.11.18 / `bundleVersion=1.0.0+dc73e8c3ad01`）与增量包 `idiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz`（`1759` 文件 / `bundleVersion=1.0.0+af019e9a2052`）的 `.sha256`、`SHA256SUMS`、零违禁文件、`.sh` LF+`0755` 及最新源码校验全部通过 |
| 公司内网 Linux 实机 AI 基座（`http://10.0.131.90`，`rizecore-aip`）联调与离线包实机安装验收 | 目标内网服务器 `/civs` 或 `/idiff` | **NOT VERIFIED**（待将新版离线增量包或全量包部署至公司内网 Linux 服务器后执行 `doctor.py diagnose --check ai --env-file .env` 及 Web「实测 AI 基座连通性」现场实测） |

### IntelliDiff 信息架构、全局导航、工作台 UI/UX 系统化升级与运行环境问题修复

#### 一、需求背景与改造目标

- 基于 IntelliDiff 现有 6 大格式对比引擎（PDF、图片、纯文本、结构化数据 JSON/XML/YAML/CSV、Markdown、代码）与保险电子保单专项核验能力，全面重构信息架构、左侧全局导航与工作台交互，解决分组职责模糊、专业工作台格式选择冗余、标题装饰性图标干扰、大型网站式页脚占屏及跨任务恢复不便等问题。
- 在严格保留既有品牌体系、六字体排版、Cut-Glass 视觉规范、冻结 PDF 引擎与单源任务/协议底座的前提下，提升桌面端复杂比对场景的操作效率、信息密度与长期可扩展性。

#### 二、架构与信息架构设计

1. **五组一体化导航与职责分层**：
   - 独立主入口：**＋ 新建对比**（`/compare/new`），统一承接多格式上传、自动格式识别、兼容性校验与直接粘贴比对。
   - **内容对比**：`PDF 对比`（`/`、`/compare/pdf`）、`图片对比`（`/compare/image`）、`文本对比`（`/compare/text`）、`结构化数据`（`/compare/structured`，统一覆盖 JSON/XML/YAML/CSV）、`Markdown 对比`（`/compare/markdown`）、`代码对比`（`/compare/code`）。
   - **业务核验**：`保单核验`（`/verify/policy`，复用现有 PDF 引擎并自动锁定 `policy_contract` 策略）与 `批量核验`（`/batch-jobs`）。
   - **任务中心**：`任务管理`（`/tasks`）、`历史记录`（`/tasks/history`）与保留独立双轨核算、回收站、审计与图文报告导出职责的 `验收台账`（`/verification-records`，兼容 `/analytics` 与 `/contracts`）。
   - **系统管理**：`系统设置`（`/settings`，采用内部标签页收口配置与实时「系统诊断」）。
   - **帮助与文档**：`使用指南`（`/help/guide`）、`实施指南`（`/guides`）、`更新日志`（`/roadmap`）、`关于系统`（`/help/about`）。
2. **RBAC 权限联动与单一事实来源**：
   - 通过 `src/utils/navPolicy.ts` 按 `viewer / reviewer / admin` 角色动态过滤新建入口与菜单分组（非 `admin` 隐藏系统管理，`viewer` 隐藏写入创建入口）。
   - 「任务中心」直接读取统一任务接口 `/api/v1/compare/tasks`，「系统诊断」直接探测 `/api/v1/health`、`/api/v1/compare/capabilities` 与 `/api/v1/pdf/vision-health`，不新增重复任务表、引擎或接口。

#### 三、技术改造与代码实现

1. **左侧非覆盖式伸缩导航与五区壳层（`src/workbenchRoutes.ts`、`src/utils/navPolicy.ts`、`src/components/SidebarNav.tsx`、`src/components/AppShell.tsx`、`src/index.css`）**：
   - 桌面端（`≥1024px`）采用非覆盖式 Flex 布局，展开 `240px` / 折叠 `64px`，`220ms cubic-bezier(0.22, 1, 0.36, 1)` 平滑过渡，并在过渡结束后自动派发 `resize` 事件通知画布、图表及查看器重算；折叠态仅展示图标与完整悬停提示；支持分组折叠状态持久化（`localStorage`）、`[` 键快捷切换侧栏与专注模式；窄屏（`<1024px`）保留 `248px` 抽屉导航并优化抽屉头品牌标题字号避免截断。
   - 移除侧边栏底部的引擎状态文案，迁至「系统设置 → 系统诊断」集中展示真实探测状态。
   - 新增全局快速跳转面板 `src/components/CommandPaletteModal.tsx`（`Ctrl+K` / `⌘+K` 触发，支持关键字检索、方向键与回车跳转）。
2. **统一对比工作台与 P0/P1 实用功能（`src/components/MultiFormatWorkbench.tsx`、`src/utils/compareWorkbenchPrefs.ts`）**：
   - 专业格式路由默认锁定对应引擎，移除冗余「格式路由」下拉（仅 `/compare/new` 保留路由选择；结构化数据工作台保留 JSON/XML/YAML/CSV 子格式选择）。
   - 落地 **直接粘贴对比**（覆盖纯文本、JSON/XML/YAML/CSV、Markdown、代码，前端构造标准 `File` 复用同一 `/api/v1/compare/tasks` 引擎、安全守卫与证据协议）、**一键互换基准/目标**、**各格式参数自动记忆**（`intellidiff_compare_params_v1`）、**常用对比模板预设**、**最近对比恢复**与**一键重新比对**。
3. **统一任务中心、系统诊断与帮助中心（`src/components/TaskCenterPanel.tsx`、`src/components/SystemDiagnosticsSection.tsx`、`src/components/HelpCenterPanel.tsx`、`src/components/WorkbenchSettingsPanel.tsx`）**：
   - `TaskCenterPanel.tsx` 承接「任务管理」「历史记录」「待复核与差异」三态切换、格式/状态/关键字筛选，支持一键恢复结果至专业工作台与重新发起对比。
   - `WorkbenchSettingsPanel.tsx` 升级为 7 个内部标签页（全部配置 / 核验字段 / 批量调度 / 忽略白名单 / 告警与推送 / AI 辅助 / 系统诊断），接入 `SystemDiagnosticsSection.tsx` 实时呈现后端 API、6 大格式引擎注册表与 AI 基座只读状态。
   - `HelpCenterPanel.tsx` 提供实用型「使用指南」（三步上手、支持格式表、快捷键）与真实能力清单驱动的「关于系统」。
4. **视觉精简与设计治理固化（`src/App.tsx`、各工作台与面板、`src/utils/u1DesignGovernance.test.ts`）**：
   - 移除工作台页面大型网站式 `DirectoryFooter`，仅保留 `AppShell` 底部紧凑状态栏；移除 `MethodologyGuide` 遗留 `.dir-tray` 嵌套。
   - 全站清除页面主标题、工作台标题及内容区章节标题前的装饰性图标 / `GlassIconBadge`（覆盖 `MultiFormatWorkbench`、`ComparisonJsonPanel`、`AiObservabilityPanel`、`EngineV31AuditPanel`、`AuditLogsModal`、`PageElementsInspector`、`MethodologyGuide` 及 `App.tsx`），并在 `u1DesignGovernance.test.ts` 固化防回归断言。

#### 四、问题定位与修复

1. **隔离子进程 PDF 比对报错 `AttributeError: 'DocumentSession' object has no attribute 'telemetry_snapshot'`**：
   - **根因**：项目目录从 `Print-Platform` 重命名为 `IntelliDiff` 后，本地虚拟环境可编辑安装映射文件 `backend/.venv/Lib/site-packages/__editable___print_platform_api_1_0_0_finder.py` 与 `print_platform_api-1.0.0.dist-info/direct_url.json` 仍指向旧路径；当 `multiprocessing.get_context("spawn")` 启动隔离子进程时加载了旧路径的历史 `DocumentSession` 类，触发 Fail-Closed 报错拦截。
   - **修复**：修正 `.venv` 可编辑映射与包元数据路径指向当前仓库 `backend/app`（不改动任何受保护 PDF 引擎源码），热池 `spawn` 子进程实测恢复正常。
2. **浏览器提示 `Setting up fake worker failed: Failed to fetch dynamically imported module: .../pdfjs/pdf.worker.min.mjs`**：
   - **根因**：自动化验证后临时服务停止导致已打开页面拉取 Worker 失败；同时核验确认 `dist/pdfjs/pdf.worker.min.mjs` 产物完整且后端 `main.py` 正确以 `application/javascript` 托管 `/pdfjs/`。
   - **修复**：重启本地服务并完成双 PDF 上传、PDF.js Worker 客户端渲染与后端隔离子进程比对全链路实测。

#### 五、测试验证与验收结果

| 验证项 | 实测结果 |
|---|---|
| TypeScript 类型检查 / 前端单测 / 生产构建 | `tsc --noEmit` 0 错误；`npm test` **72/72 PASS**（含 RBAC 过滤、直接粘贴构造、模板预设、无装饰标题 Icon 与无大型 Footer 守卫）；`vite build` **PASS**（1.80s） |
| 实机浏览器 4 视口布局与功能验收（`1920×1080` / `1440×900` / `1280×800` / `768×900`） | 全部 **PASS**：侧栏 `240px ↔ 64px` 非覆盖同步伸缩、0 横向溢出、0 控制台错误、0 失败请求；文本直接粘贴比对（`90 → 180` 检出 `FAIL`）、基准/目标互换、任务中心恢复、保单核验、系统诊断（6 大引擎在线）、帮助页及 `248px` 窄屏抽屉全部通过 |
| 双 PDF 上传与隔离子进程端到端验收（`http://127.0.0.1:18011/`） | **PASS**：`/pdfjs/pdf.worker.min.mjs` 返回 `HTTP 200`、双屏 `<canvas>` 完整渲染无 Worker 报错；异步任务 `PC-71701ED0`（`spawn` 隔离子进程）1.4s 完成，准确输出裁定 `不一致 (FAIL)` 与差异标记 `DIFF-0001`（`90 days` vs `180 days`），无 `telemetry_snapshot` 异常 |
| 核心文档与站内更新日志同步 | 同步更新 `DESIGN.md`、`PRODUCT.md`、`ARCHITECTURE.md`、`AGENTS.md`、`README.md`、`ROADMAP.md`、`docs/development-log.md` 及 `src/data/roadmapSeed.ts` / `backend/app/services/roadmap.py`，受保护冻结文件零改动 |

### IntelliDiff 全系统品牌更名、离线双包重打、GitHub 仓库重命名与更新日志收口（`已完成` · `main` `05febae` · 远程仓库 `IneffableGS/IntelliDiff`）

- **统一品牌命名规范**：全系统旧称（「瑞智核芯 • 通用文档比对」「瑞智核芯 • 电子保单核验」「CIVS」「Print-Platform」）统一规范为：中文全称 **瑞智核芯 • 智核比对**（品牌前缀 `瑞智核芯`，中文简称 `智核比对`）、英文全称 **IntelliDiff**（英文简称 `IDiff`，英文品牌全称 `RZCore · IntelliDiff`）、远程仓库 `IneffableGS/IntelliDiff`、目标本地目录 `D:\IntelliDiff`。
- **全系统品牌改造与兼容保护**：
  - **前端与治理单测**：更新 `index.html`、`metadata.json`、`package.json`、`LoginPage.tsx`、`SidebarNav.tsx`、`DirectoryPrimitives.tsx`、`MultiFormatWorkbench.tsx`、`UnifiedDiffInspector.tsx`（报告标题及 `intellidiff-` 导出文件前缀）、`unifiedCompare.ts`、`AppShell.tsx`；在 `u1DesignGovernance.test.ts` 新增品牌命名治理单测防止旧品牌文案回流；同步清理前端「更新日志」中无工作内容的空日期占位（移除 `ROADMAP_ARCHIVE_GAP_DATES` 渲染逻辑与「资料待补」空日提示，仅展示有实际工作记录的日期）。
  - **后端展示、通知与导出**：更新 `main.py` OpenAPI 标题、`alert_notify.py` 邮件主题前缀 `[IntelliDiff]` 与系统署名、`report_export.py` HTML 证据报告标题、`pdf_engine.py` 引擎展示名、`backend/pyproject.toml`、`prompts/scenes/{audit,recognize}.txt`、`docs/ai-base-scene-prompts.md` 及 `test_alert_email.py`；修复原工作区错名文件 `backend/app/models/compare (1).py` → `compare.py`。
  - **工程脚本与 Linux 离线部署（统一至 `/idiff` 与 `idiff`）**：更新 `start.{bat,ps1,sh}`、`scripts/doctor.py`、`deploy/offline-*.sh`、`deploy/service-port.py`、`deploy/install-oracle-thick.py`、`.env.example`、`deploy/env.example`，新增 `deploy/idiff.service`（`/idiff` + `idiff.service` + `idiff.pid`）与主打包入口 `scripts/build_idiff_offline_packages.py`（保留 `build_intellidiff_offline_packages.py` 与 `build_civs_offline_packages.py` 兼容委托），离线包统一命名为 `idiff-1.0.0-linux-x86_64-offline-{full,upgrade}.tar.gz`，并在 `docs/DEPLOY_OFFLINE_LINUX.md` 补齐 `/civs` → `/idiff` 完整迁移方案；完整保留 `civs_session`/`civs_csrf` Cookie、`civs_svc_` 令牌、`civs-aead-v1` 加密上下文、`civs_sidebar_collapsed` 键及既有环境变量/数据库结构。
  - **核心文档同步**：更新 `README.md`、`PRODUCT.md`、`DESIGN.md`、`ARCHITECTURE.md`、`AGENTS.md`、`ROADMAP.md`、`docs/DEPLOY_OFFLINE_LINUX.md`、`docs/development-log.md`、`src/data/roadmapSeed.ts` 与 `backend/app/services/roadmap.py`；不创建 `CLAUDE.md`，保留 `.claude/launch.json`，不追溯篡改历史归档与 ADR。
- **验证与验收结果**：
  - **受保护冻结资产零改动**：改造前后对 `backend/app/services/pdf_compare/`、`backend/app/services/execution_governance.py`、`backend/tests/ground_truth/baseline/` 共 **96 个文件**逐一比对 SHA-256，确认 **0 字节改动**。
  - **前端与构建**：`npm run typecheck` **0 错误**、`npm test` **70/70 PASS**、`npm run build` **PASS**（1.73s）。
  - **后端测试**：品牌相关套件（`test_prompts` / `test_alert_email` / `test_linux_service_port` / `test_startup_doctor` / `test_roadmap`）**21 passed, 3 skipped, 0 failed**；全量 `pytest backend/tests` **514 passed, 4 skipped**（其余 9 项为改造前未提交 Phase 1–4 演进引入的宿主机 `.venv` 既有差异，与本次更名无关）。
  - **实时浏览器界面核验（`http://127.0.0.1:8019`）**：`/login` 标题与技术支持弹窗、登录后侧边栏与页脚、`/roadmap` 2026-12-15 条目、`/docs` OpenAPI 标题全部 **5/5 实机核验通过**。
  - **新版离线部署双包（基于提交 `05febae`，已清理废弃 `civs-1.0.0-*` 旧包）**：
    - 全量包：`dist-offline/intellidiff-1.0.0-linux-x86_64-offline-full.tar.gz`（`529,629,369` B，1,866 文件，Bundle `1.0.0+628331d5cb03`，SHA-256 `686afbcc547dcec3a598bf057b62eb8fa7ee1c47e71f9bc81b7b1ef4e642f39d`）。
    - 增量包：`dist-offline/intellidiff-1.0.0-linux-x86_64-offline-upgrade.tar.gz`（`62,033,911` B，1,756 文件，Bundle `1.0.0+aedd48c720ea`，SHA-256 `d32d2d142ba505571ade475581f8a6eb1fe1a0acc5253f973877746ec8a3ba44`）。
- **Git 同步与本地目录**：远程仓库已重命名为 `IneffableGS/IntelliDiff`，`origin` 已切换至 `https://github.com/IneffableGS/IntelliDiff.git` 并推送 `main`（`05febae`）；本地 `.env` 路径已预先更新至 `D:/IntelliDiff/...`（待关闭当前 IDE 工作区后执行目录重命名与 `git worktree repair`）。

---

## 2026-12-14（周一）

### Phase 4 全系统独立事实审计、准确性评估、性能优化、安全治理与 RC 发布候选建设

#### 一、实际完成范围与核心度量

1. **多格式 Ground Truth 基准体系与准确性提升**：
   - 新增版本化多格式 Ground Truth 清单 `backend/tests/ground_truth/multi_format/manifest.json` 与自动化评测套件 `backend/tests/test_multi_format_accuracy_and_security.py`（覆盖全部 8 种非 PDF 格式共 **48 组确定性用例**，涵盖正常语义、边界容错、Fail-Closed 与安全攻击 PoC）。
   - **修复前 vs 修复后实测对比**：通过用例 `29/48 → 48/48`（0 崩溃），Precision `0.8696 → 1.0000`，Recall `0.7692 → 1.0000`，F1 `0.8163 → 1.0000`，FPR `0.2727 → 0.0000`，FNR `0.2308 → 0.0000`，Verdict Agreement `0.7500 → 1.0000`，Coverage Accuracy `0.8958 → 1.0000`，Location Accuracy `0.7692 → 1.0000`，Evidence Completeness `0.7692 → 1.0000`，Fail-Closed Effectiveness `0.5455 → 1.0000`。
2. **全引擎算法缺陷、安全漏洞与架构治理收敛（16 个后端与服务端文件）**：
   - **纯文本（`text_common.py`、`text_engine.py`）**：二进制伪装 Fail-Closed `INCOMPLETE`、严格模式末尾换行与 `"NONE"` 行尾符差异、段落模式空白规范化、行移动检测规范化、$O(N)$ 首尾剪枝与 `413` 体积预算守卫。
   - **结构化数据（`structured_engine.py`、`json_engine.py`、`xml_engine.py`、`yaml_engine.py`、`csv_engine.py`）**：JSON 64 位整数 `Decimal` 精确对比、`MAX_JSON_DEPTH = 128` 与 `by_key` 重复键告警；XML 全量 `DOCTYPE|ENTITY|ELEMENT|ATTLIST|NOTATION` 拦截、完整子树 SHA-256 与混合内容 `.tail` 差异、`MAX_XML_DEPTH = 128`；YAML 引号感知流式解析、PyYAML `_StrictSafeLoader` 与回退解析器统一 `MAX_YAML_DEPTH=64`/`MAX_YAML_NODES=20000` 炸弹守卫、补齐 `ignoreKeyOrder`/`numericTolerance`/`unordered` 选项；CSV 重复表头消歧、参差行溢出列检测、重复主键跳过行记入 `uninspected` 与公式前缀注入检测（`stats.formulaCellCount` + `security/formula_risk`）。
   - **图像视觉（`image_engine.py`）**：PNG IDAT 有界流式解压拦截压缩炸弹（Fail-Closed `INCOMPLETE`）、`bytearray` 切片 RGB/Gray 转 RGBA、同行字节快路、大图步进 SSIM、全透明像素视觉等价与 `strict_pixel` 容器字节差异说明。
   - **Markdown（`markdown_engine.py`）**：剔除控制字符的白名单 URL 校验、GFM 表格单元格内联安全扫描、预转义拦截 `<script|iframe|svg|math|object|embed|style|form>` 与 `on*`/`srcdoc`/`formaction` 属性、标题层级与代码块语言键、真实链接/图片行号与 $O(N)$ 剪枝。
   - **多语言代码（`code_engine.py`、`base_native.py`）**：Python 三引号多行字符串注释剔除、AST 默认参数/装饰器/模块常量捕获与确定性 SHA-256 `bodyDigest`、语法降级强制 `REVIEW_REQUIRED`、`O(T)` Token 首尾剪枝。
   - **平台解耦与资源背压（`resource_guard.py`、`formats.py`、`task_model.py`、`service.py`、`cli_runner.py`、`server.ts`）**：新增 `resource_guard.py` 按 `ResourceProfile` 执行体积/超时/并发槽位控制；解除 `formats.py` 对 `code_engine.py` 的反向依赖；`server.ts` 补齐 3 项安全响应头、13 处 RBAC 角色守卫、4 类接口字段白名单（防批量赋值）、并发上限 `4`（`429`）与 `504` 超时处理。
3. **性能优化实测（`backend/scripts/benchmark_multi_format.py`，5 轮独立计时 + 峰值内存分离测量）**：
   - 图像 Large P50：`912.67ms → 62.75ms`（**14.54×**），Medium P50：`267.71ms → 31.58ms`（**8.48×**）；
   - 代码 Large P50：`874.48ms → 125.75ms`（**6.95×**），Medium P50：`96.76ms → 30.37ms`（**3.19×**）；
   - Markdown Large P50：`474.13ms → 179.14ms`（**2.65×**）；
   - 文本/JSON/YAML/CSV 同步提速 **1.02×–1.94×**，所有 24 组规模组合 P95 均低于 `185ms`、峰值内存低于 `6.9 MiB`。
4. **前端 UI/UX 优化与 6 个零引用死文件清理**：
   - `MultiFormatWorkbench.tsx` 补齐 `REVIEW_REQUIRED` 样式与双槽拖拽上传反馈；`TextDiffViewer.tsx` / `StructuredDataViewer.tsx` / `MarkdownDiffViewer.tsx` / `UnifiedDiffInspector.tsx` 落地差异点击居中滚动、大文件渐进窗口渲染与 CSV 公式风险中性警示条。
   - 删除 6 个经全库检索零引用的历史死文件（`BatchSimulator.tsx`、`ContractViewer.tsx`、`DiagnosticWorkbench.tsx`、`DiffTable.tsx`、`XmlInspectorModal.tsx`、`workspacePanelState.ts`）并同步更新 `DESIGN.md`。
5. **文档同步、更新日志对齐与 20 章节 RC 验收报告**：
   - 同步更新 8 份核心文档（`PRODUCT.md`、`DESIGN.md`、`ARCHITECTURE.md`、`AGENTS.md`、`README.md`、`ROADMAP.md`、`docs/DEPLOY_OFFLINE_LINUX.md`、`docs/development-log.md`），产出 20 章节独立审计与 RC 报告 `docs/proposals/multi-format-platform/PHASE_4_AUDIT_AND_RC_ACCEPTANCE_REPORT.md`，并同步更新前端「更新日志」`src/data/roadmapSeed.ts` 与后端 `backend/app/services/roadmap.py`（补齐 `RM-20261214-01` 至 `RM-20261214-05`，确保前端页面与开发日志一致）。

#### 二、本轮实际验证结果

| 验证项 | 命令 / 方式 | 实测结果 |
|---|---|---|
| 后端语法编译与全部单元测试（协议 + 引擎 + 48 用例 Ground Truth & 安全 PoC） | `python3 -m py_compile ...` + `python3 -m unittest ... -v` | **PASS**（43/43 测试、48/48 GT 用例，2.581s，0 崩溃） |
| 依赖安全审计 | `bun audit` | **PASS**（239 包，0 漏洞） |
| 隔离 SQLite DDL / CRUD / 回滚验证 | 内存 SQLite 复现 `compare_tasks`（`20261214_0008`） | **PASS**（`SQLITE_DDL_CRUD_ROLLBACK=OK`） |
| 前端单测与 Cut-Glass 设计治理测试 | `npm test` | **PASS**（69/69，0 失败） |
| 前端 TypeScript 检查与 Vite 生产构建 | `tsc --noEmit` (`lint_applet`) + Vite build (`compile_applet`) | **PASS**（0 错误） |
| 实机运行中 HTTP E2E（含安全头 / 401 / CSRF 403 / 5 格式对比 / 复核 / 防批量赋值） | 实测 `http://localhost:3000/api/v1/*` | **PASS**（全项断言通过并恢复预览存储） |
| 受保护 42 文件（PDF 引擎 + 治理 + Baseline GT）零字节校验 | 42 文件联合哈希与原始时间戳核验 | **PASS**（42 文件 0 字节改动，无 `CLAUDE.md`，保留 `.claude/launch.json`） |

#### 三、诚实披露的 Phase 5 宿主机/内网阻塞项

- 因当前容器为无 `.git`、无 `backend/.venv`（无 FastAPI/SQLAlchemy/Pillow/OpenCV/PyYAML/PyMuPDF 轮子）、无 Chromium 与无 `public/fonts`/`backend/vendor/paddleocr` 的受限预览沙箱，**Offline Deployment Readiness**（宿主机离线 `.tar.gz` 组装与目标机安装）与 **Production Release Readiness**（真实 Git 仓库 `D:\Print-Platform` 血缘、宿主 `.venv` 全量 `pytest`、MySQL Alembic 实库升降级与 4C/8G/30s 真实保单内网实测）严格标记为 **`BLOCKED`**，已附完整 Phase 5 可执行命令清单。

### Phase 2–3 全量多格式对比引擎与专业前端工作台建设

#### 一、实际完成范围

1. **Phase 2A：纯文本与结构化数据对比引擎（`text_v1` + `structured_v1`）**
   - 新增 `backend/app/services/compare_engines/base_native.py`、`text_common.py`、`text_engine.py`、`json_engine.py`、`xml_engine.py`、`yaml_engine.py`、`csv_engine.py`、`structured_engine.py`。
   - **TXT（`text_v1`）**：支持 UTF-8/BOM/GB18030/Latin-1 编码检测、行尾符识别、行级对齐与行内字符级 diff、空白/空行/大小写/行尾符过滤、文件截断与二进制 Fail-Closed 保护。
   - **JSON / XML / YAML / CSV（`structured_v1`）**：覆盖 JSON 路径级递归语义树与数值精度/数组对齐、XML 安全解析（显式拒绝 `<!DOCTYPE`/`<!ENTITY` 防 XXE）、YAML 安全解析（优先 `PyYAML SafeLoader`，无 PyYAML 时走纯 Python 安全子集并内置流式/块级别名展开节点上限 `MAX_YAML_NODES=60000` 防 Billion Laughs 炸弹）、CSV/TSV 表格按表头与主键列对齐。
2. **Phase 2B：图片对比引擎（`image_v1`）**
   - 新增 `backend/app/services/compare_engines/image_engine.py`：支持 PNG/JPEG/BMP/TIFF/WebP 魔数校验与尺寸/模式解析；零依赖纯 Python 原生解码 PNG/BMP，已装 Pillow/OpenCV 时自动启用全格式像素分析；输出像素差异占比、容差掩码、差异包围框与可视化差异高亮图（base64 data URI，严格无外链）；对无法完整像素解码的退化场景严格执行 Fail-Closed（绝不静默返回 `PASS`）。
3. **Phase 3A：Markdown 文档对比引擎（`markdown_v1`）**
   - 新增 `backend/app/services/compare_engines/markdown_engine.py`：同步输出源码行级差异、Markdown 结构区块树（标题/段落/列表/表格/围栏代码块/引用/分隔线）与严格白名单 XSS 清洗后的安全 HTML（过滤 `<script>`、`<iframe>`、`on*` 事件与 `javascript:` / `data:` 危险协议）。
4. **Phase 3B：多语言代码对比引擎（`code_v1`）**
   - 新增 `backend/app/services/compare_engines/code_engine.py`：纯静态只读分析（绝不执行待对比代码），支持 Python 原生 `ast` 符号提取（类/函数/签名/装饰器/导入）以及 Java / TypeScript / JavaScript / SQL / Go / Shell / HTML / CSS / C / C++ 的轻量结构化符号与注释/空白感知对比。
5. **平台统一执行桥接与安全边界**
   - 更新 `backend/app/services/compare_platform/{formats,registry,service}.py` 与 `backend/app/api/v1/compare.py`，新增 `backend/app/services/compare_platform/cli_runner.py` 供 `server.ts`（嵌入节点 API 模式，配合 `multer` 与隔离临时目录 `.data/tmp`）通过 `execFile('python3', ...)` 真实调用 5 个 Python 原生引擎，实现开发与预览环境下 100% 真实引擎端到端运行（非前端 Mock）。
6. **前端 5 套 Cut-Glass 专业查看器与统一工作台**
   - 新增 `src/utils/compareApi.ts`、`src/components/MultiFormatWorkbench.tsx` 以及 `src/components/viewers/{UnifiedDiffInspector,TextDiffViewer,StructuredDataViewer,ImageDiffViewer,MarkdownDiffViewer,CodeDiffViewer}.tsx`。
   - 更新 `src/types/unifiedCompare.ts`、`src/utils/viewerRegistry.ts`、`src/workbenchRoutes.ts`、`src/components/SidebarNav.tsx`、`src/App.tsx`：启用全部 6 个格式路由与查看器（`pdf` / `image` / `text` / `markdown` / `structured_data` / `code`），保留 `RealPdfDualViewer` 与既有 PDF 保险/产品说明书工作台 100% 无损；为所有非 PDF 格式内置纯离线示例生成（含客户端零依赖合法 PNG 生成器）、动态格式参数面板、实时任务历史与统一差异侧栏联动。
7. **测试中发现并即时修复的真实缺陷**
   - 修复 `structured_engine.py` 中 `primaryKey` 为字符串数组（如 `["id"]`）时被 `str()` 拼接为 `"['id']"` 导致主键匹配失效的缺陷。
   - 修复 `yaml_engine.py` 纯 Python 回退解析器未展开流式容器（`[*prev, *prev]`）别名且未计入节点上限的 Billion Laughs 防护漏检，现确定性拦截并返回 `INCOMPLETE`。
   - 修复 `StructuredDataViewer`、`CodeDiffViewer`、`MarkdownDiffViewer` 中 `useMemo` 位于提前 `return` 之后违反 React Hooks 规则的问题。
8. **核心文档同步与交付报告**
   - 同步更新 `PRODUCT.md`、`DESIGN.md`、`ARCHITECTURE.md`、`AGENTS.md`、`ROADMAP.md`、`README.md`、`docs/DEPLOY_OFFLINE_LINUX.md` 与 `docs/development-log.md`，并产出 11 章节交付报告 `docs/proposals/multi-format-platform/PHASE_2_3_IMPLEMENTATION_REPORT.md`。

#### 二、本轮容器内实际验证结果

| 验证项 | 命令 / 方式 | 实测结果 |
|---|---|---|
| 后端全部引擎/平台/API 语法编译 | `python3 -m py_compile backend/app/services/compare_engines/*.py backend/app/services/compare_platform/*.py backend/app/api/v1/compare.py` | **PASS**（退出码 0） |
| 后端协议与 Phase 2–3 全引擎单测（含 XXE/YAML 炸弹/XSS/PNG 像素/Python AST/CLI 端到端） | `python3 -m unittest backend/tests/test_compare_platform_protocol.py backend/tests/test_compare_engines_phase2_3.py -v` | **PASS**（40/40，0.434s） |
| 前端单测与 Cut-Glass 设计治理测试 | `npm test` | **PASS**（69/69，0 失败） |
| 前端类型检查与生产构建 | `tsc --noEmit` (`lint_applet`) + Vite build (`compile_applet`) | **PASS**（0 错误） |
| 实机开发服务器 HTTP 联调探针 | `GET /`、`GET /api/v1/health`、`GET /api/v1/auth/bootstrap-status`、未登录 `GET /api/v1/compare/capabilities` | **PASS**（200 / 200 / 200 / 401 默认拒绝 RBAC 生效） |
| 受保护 PDF 引擎、治理模块与 Frozen Ground Truth 0 字节校验 | 42 个受保护文件联合 SHA-256 核对 | **PASS**（`PROTECTED_COUNT=42 MANIFEST_SHA256=35076a272d4befa2cfd288a7bff97aa9aa84f02f8fda9a37d9bab626bc7b9ed2`，0 字节改动） |

#### 三、保留的未验证边界（留待 Phase 4–5 集中验收）

- Phase 0–1 既有的生产发布门禁（Gate 0–3：真实 Git 仓库 `D:\Print-Platform` 提交与 `1bce595` 血缘核验、宿主机完整 `backend/.venv` 全量 `pytest` 与 Pillow/OpenCV/PyYAML 实测、Alembic 实库升降级、离线压缩包重构与内网实机/4C8G30s 保单性能验收）**全部如实保留为 `BLOCKED`**，不在本阶段越权放行。

### Phase 0–1 独立事实审计、P0/P1 缺陷收敛与跨语言契约核验

#### 一、独立审计与缺陷修复摘要

针对 `docs/proposals/multi-format-platform/PHASE_0_1_IMPLEMENTATION_AND_ACCEPTANCE_REPORT.md` 开展不预设信任的源码级独立事实审计，完整保留原报告不覆盖，并产出 20 章节独立审计与验收报告 `docs/proposals/multi-format-platform/PHASE_0_1_INDEPENDENT_AUDIT_AND_ACCEPTANCE_REPORT.md`。本轮共定位并修复 **3 项 P0、4 项 P1、3 项 P2 缺陷**：

1. **P0 缺陷收敛（后端协议、复核闭环与 RBAC 路由矩阵）**：
   - **P0-01**：修复 `backend/tests/test_track_s1_rbac_and_sessions.py` 中硬编码路由总数 `93` 与实际 `101`（`79 + 2 E0 + 5 S1 + 7 L1 + 8 P1A`）的必挂回归，同步更新 `rbac_policy.py` 与 `docs/audit/API_ROUTE_PERMISSION_MATRIX.md`。
   - **P0-02**：修复 `PATCH /api/v1/compare/tasks/{id}/diffs/{diffId}` 将统一复核状态直传 `pdf_compare_store.set_review()` 导致的 HTTP 400 崩溃与 `"rejected"` 读回静默变 `"pending"` 缺陷；在 `protocol.py` / `pdf_engine.py` / `service.py` 补齐双向状态映射、严格入参校验及不改写不可变证据的复核投影。
   - **P0-03**：修复 `protocol.py` 与 `src/types/unifiedCompare.ts` 未按真实 Engine v3.1 输出（`{x0,y0,x1,y1}` 坐标字典、`diffType`/`risk`/`method`/`fieldLabel`/`evidence.reason`、`coverage-contract-v3.1` 结构化 `coverageCompleteness` 字典）解析导致坐标丢失与 `completeness == "unknown"` 漏放 `PASS` 的 Fail-Closed 漏洞；同步将 `UnifiedLocation` 扩展覆盖全部 8 类规划格式（PDF/TXT/Markdown/JSON/XML/CSV/Image/Code）。
2. **P1 缺陷收敛（DDL、打包脚本、服务编排与前端诚实状态）**：
   - **P1-01**：在 `docs/mysql-schema.sql` 补齐 `compare_tasks` 建表 DDL 与索引，并通过 AST 自动化测试与 `models/compare.py`、`schema_contract.py` 绑定一致。
   - **P1-02**：修复 `scripts/build_civs_offline_packages.py` 移除已归档失效的 `docs/architecture.md`、改为打包根目录 `ARCHITECTURE.md` 并在 `UPGRADE_MANIFEST.json` 补全 `20261214_0008` 迁移版本。
   - **P1-03**：优化 `compare_platform/service.py`：消除 `list_tasks()` N+1 查询并统一 verdict 归一化、为 `create_task()` 增加异常回滚与孤儿 PDF 任务异步取消补偿、为 `cancel_task()` 与元数据同步补齐状态机终态守卫。
   - **P1-04**：在 `src/App.tsx` 引入显式 `capabilitiesStatus`（`'loading' | 'live' | 'fallback_offline' | 'denied'`）并透传至 `AppShell` / `SidebarNav`，移除侧栏硬编码“PDF 引擎 v3.1 已就绪”；将移动端抽屉宽度由 `w-[256px]` 对齐至 `DESIGN.md` 的 `w-[248px]`；将 `adaptPdfTaskToUnifiedResult()` 展示投影接入底栏状态条（同时纠偏上一条日志中桌面侧栏宽度 `220px / 60px` 误写，实际规范与代码均为 `240px / 64px`）。
3. **P2 文档口径收敛**：
   - 修正 `docs/DEPLOY_OFFLINE_LINUX.md` 第 109 行 `92 → 99` wheel 口径并补充 `alembic downgrade` 破坏性删除 `compare_tasks` 警告与 Oracle 只读边界；明确 `PRODUCT.md` 第 15 行 Phase 2 与 Phase 3 格式顺序。

#### 二、本轮容器内实际验证结果

| 验证项 | 命令 / 方式 | 实测结果 |
|---|---|---|
| 后端 15 个核心与测试文件语法编译 | `python3 -m py_compile ...` | **PASS**（15/15） |
| 后端统一协议 / 真实 Engine v3.1 / 8 格式锚点 / MySQL DDL 单测 | `python3 -m unittest backend/tests/test_compare_platform_protocol.py -v` | **PASS**（19/19，0.125s） |
| Python vs TypeScript 跨语言协议一致性对比 | 同一真实 Engine v3.1 JSON 样本双端对比 | **PASS**（100% 等价） |
| 前端单测与设计治理守护 | `npm test` | **PASS**（69/69，0 失败） |
| 前端类型检查与生产构建 | `tsc --noEmit` (`lint_applet`) + Vite build (`compile_applet`) | **PASS**（0 错误） |
| 受保护 PDF 引擎与 Frozen Ground Truth 校验 | 独立 SHA-256 核验 | **PASS**（33 个 `pdf_compare/*.py` 与 8 个基准文件 0 改动；`ENGINE_V3_1_RECOVERY_MANIFEST.json` 9/10 `CRLF_MATCH`，`engine_version.py` 15B 既有差异维持 Gate 0 `BLOCKED` 待真实 Git 仓库 `git diff 1bce595` 核验） |

#### 三、分门禁结论（未执行项严格标记 `BLOCKED`）

- **工程代码就绪度**：**PASS**（P0/P1/P2 已全部收敛）。
- **Gate 0 / Gate 1 / Gate 2 / Gate 3 宿主待补齐项**：因沙箱缺少 `.git`、`backend/.venv`、Chromium 与离线 wheel/字体资源，真实 Git 血缘、`engine_version.py` 15B 溯源、宿主全量 `pytest`、Alembic 实库升降级、浏览器 E2E、离线压缩包构建及 4C/8G/30s 真实保单性能验收维持 **`BLOCKED`**，完整命令清单已写入独立审计报告第十九节。

### Phase 0 & Phase 1（Phase 1A 统一后端底座 + Phase 1B 左侧折叠导航与五区工作台）正式实施与验收

#### 一、实际完成范围

1. **Phase 0：基线核验、决策收敛、ADR 与文档治理**
   - **可信引擎指纹核验**：针对 `docs/audit/ENGINE_V3_1_RECOVERY_MANIFEST.json` 完成实施前后双次 SHA-256 校验，10 项核心文件中 9 项完全一致（全部 8 个 `backend/app/services/pdf_compare/*.py` 核心模块 + `backend/app/services/execution_governance.py` 零字节改动；仅 `engine_version.py` 存在既有 15 字节 CRLF/元数据差异且保持 `DEFAULT_ENGINE_BASELINE = "engine-v3.1-recovery-rc1"`）。
   - **设计决策与 ADR**：收敛 DEC-01 至 DEC-07，新建 `docs/adr/ADR-0001-unified-diff-protocol-and-task-authority.md` 与 `docs/adr/ADR-0002-left-sidebar-and-five-zone-shell.md`。
   - **历史报告归档与文档权威收敛**：将根目录 16 份历史报告及过期的 `docs/architecture.md`（共 17 份）归档至 `docs/archive/2026-reports/` 并新增 `docs/archive/README.md`；正式修订 `PRODUCT.md`、`DESIGN.md`、`ARCHITECTURE.md`、`AGENTS.md`、`README.md`、`ROADMAP.md` 与 `docs/DEPLOY_OFFLINE_LINUX.md` 共 7 份核心权威文档；未创建 `CLAUDE.md`，保留 `.claude/launch.json`。
2. **Phase 1A：统一对比平台后端底座与无损 PDF 适配（零新增 Python 依赖）**
   - 新增 `backend/app/services/compare_platform/`（`protocol.py`、`formats.py`、`registry.py`、`task_model.py`、`service.py`）：落地 `unified-diff-protocol-v1.0`、Fail-Closed 契约校验、魔数/内容优先的格式识别与伪装拦截、引擎注册/路由机制与显式状态机。
   - 新增 `backend/app/services/compare_engines/pdf_engine.py`：以只读薄封装方式无损复用既有 `pdf_compare_store` 与 `_enrich_task_v31_response`，未修改 `backend/app/services/pdf_compare/*` 或 `execution_governance.py` 的任何字节。
   - 新增 `backend/app/models/compare.py`（`compare_tasks` 单一权威表，PDF 任务 `unified_result_json=NULL` 避免双写）与增量迁移 `backend/alembic/versions/20261214_0008_p1a_unified_compare_tasks.py`（`down_revision = "20261213_0007"`）。
   - 新增 `/api/v1/compare/*` 8 个统一端点（`backend/app/api/v1/compare.py`），并完整接入 `router.py`、`rbac_policy.py`（默认拒绝 RBAC + CSRF + Service Account 作用域）、`upload_guard.py`（90 MB 流式体积限制）、`schema_contract.py` 与 `main.py`；既有 `/api/v1/pdf-compare/*` 保持 100% 兼容。
   - 新增后端协议单元测试 `backend/tests/test_compare_platform_protocol.py` 与 API 集成测试 `backend/tests/test_compare_platform_api.py`。
3. **Phase 1B：前端左侧可折叠导航、五区 AppShell 与前端统一协议（零新增 npm 依赖）**
   - 新增 `src/types/unifiedCompare.ts`、`src/utils/viewerRegistry.ts`、`src/components/SidebarNav.tsx`、`src/components/AppShell.tsx`、`src/utils/unifiedCompare.test.ts`。
   - 改造 `src/App.tsx`、`src/workbenchRoutes.ts`、`src/components/ThreeWayUploadPanel.tsx`、`src/index.css` 与 `src/utils/u1DesignGovernance.test.ts`：落地左侧可折叠全局导航（`220px` / `60px` + 移动端抽屉）、五区 `AppShell`（含专注模式与底栏状态条）、`/compare/new` 与 `/compare/pdf` 路由、前端 `ViewerRegistry`（仅启用真实 PDF 视图器）以及 `/api/v1/compare/capabilities` 能力查询与诚实降级展示；完整保留既有双栏 PDF 对比、核验矩阵、忽略规则、可折叠可观测性面板、批次任务、核验记录、系统设置、审计日志与 Cut-Glass 设计规范。
4. **阶段实施与验收报告**：
   - 产出完整 20 章节交付报告 `docs/proposals/multi-format-platform/PHASE_0_1_IMPLEMENTATION_AND_ACCEPTANCE_REPORT.md`。

#### 二、容器内实际验证结果

| 验证项 | 命令 / 方式 | 实际结果 |
|---|---|---|
| 后端 18 个新增/修改 Python 文件语法编译 | `python3 -m py_compile ...` | **PASS**（18/18 通过） |
| 统一协议与格式识别单元测试 | `python3 -m unittest backend/tests/test_compare_platform_protocol.py -v` | **PASS**（16/16 通过，0.503s） |
| 可信 PDF 引擎指纹校验（实施后） | SHA-256 核对 `ENGINE_V3_1_RECOVERY_MANIFEST.json` | **PASS**（9/10 完全一致，8 个 `pdf_compare/*.py` + `execution_governance.py` 0 字节改动） |
| 治理文件校验 | 核验无 `CLAUDE.md`、保留 `.claude/launch.json` | **PASS**（`GOVERNANCE_FILES_OK`） |
| 前端单测与设计治理守护 | `npm test` | **PASS**（67/67 通过，0 失败，2.33s） |
| 前端生产构建 | Vite build (`compile_applet`) | **PASS** |
| 前端 TypeScript 类型检查 | `tsc --noEmit` (`lint_applet`) | **PASS**（0 错误） |

#### 三、容器环境未执行项（需在真实 Git 仓库与 Windows/Linux 目标 venv 补跑）

- 当前容器无 `.git` 目录：真实 Git 分支、`candidate/engine-v3.1-recovery-win` / `1bce595` 历史核验及本地 Git 提交需在真实 Git 宿主仓库执行。
- 当前容器 Python 3.11.2 仅含标准库（无 `pytest`/`fastapi`/`sqlalchemy`/`pymupdf`/`alembic`）：`backend/tests/test_compare_platform_api.py`、后端全量 `pytest`、Alembic `upgrade head` / `downgrade -1` 及真实 MySQL/Oracle/青云 S3/4 核 8 GiB 真实保单 PDF 30 秒性能验收需在完整 `backend/.venv` 或离线 Linux 目标环境执行。

### 多格式内容对比与差异验证平台专项审计、架构/UIUX 设计与文档治理

#### 本次实际完成范围（纯审计、设计与文档治理，零业务源码/引擎/数据库/依赖改动）

1. **全量事实审计**：
   - 核验当前工作区代码基线与 `engine-v3.1-recovery-rc1`（`coverage-contract-v3.1`、`diff-event-ir-v1.0`）一致；确认 `backend/app/services/pdf_compare/` 实际包含 33 个 Python 模块（28,541 LOC）、`doc_policies/` 7 个模块（2,833 LOC）、数据库 19 张 ORM 表与 7 个 Alembic 迁移、前端 29 个组件（17,728 LOC）+ `src/App.tsx`（2,109 LOC）+ `src/index.css`（3,552 LOC）、离线 Linux x86_64 清单含 99 个 wheel（408.7 MB）与独立 Python 3.11.18。
   - 核验当前容器内缺少 `.git` 目录，已将本地 Git 分支/提交实测与内网真实宿主机/数据库/Linux 原生测试明确登记为 `[待确认环境项]`。
2. **产出 20 章节专项设计总报告**：
   - 新增 `docs/proposals/multi-format-platform/CIVS_MULTI_FORMAT_PLATFORM_DESIGN_REPORT.md`，完整涵盖现有系统事实审计、技术债务、产品重定位、目标五段式多格式架构、六大专业引擎方案（PDF 保护封装 / 图片 / 纯文本 / Markdown / 代码 / 结构化数据）、统一四层协议与多态锚点、左侧可折叠导航与五区工作台 UI/UX 设计、核心页面 ASCII 低保真原型、开源选型对比、新旧模块映射、目录结构、安全/性能/资源治理、内网离线部署增量评估、文档治理、分阶段路线、测试回滚与决策清单。
3. **产出核心文档修订草案与 ADR 模板（待评审，不覆盖现行权威文档）**：
   - `docs/proposals/multi-format-platform/drafts/PRODUCT.draft.md`
   - `docs/proposals/multi-format-platform/drafts/DESIGN.draft.md`
   - `docs/proposals/multi-format-platform/drafts/ARCHITECTURE.draft.md`
   - `docs/proposals/multi-format-platform/drafts/AGENTS.draft.md`
   - `docs/proposals/multi-format-platform/drafts/README.draft.md`
   - `docs/proposals/multi-format-platform/drafts/DEPLOY_OFFLINE_LINUX.draft.md`
   - `docs/proposals/multi-format-platform/drafts/ADR_TEMPLATE.md`
4. **`CLAUDE.md` 存在性与引用全仓核验**：
   - 实测确认全仓已不存在 `CLAUDE.md`，且全仓零处引用 `CLAUDE.md`；`AGENTS.md` 当前已是唯一 AI Coding Agent 工程规范文件；`.claude/launch.json` 仅为 12 行本地开发启动器配置，无规则冲突。核验结论与后续兼容策略已写入专项报告第 15 节。
5. **现行文档纯事实性修复（不注入未评审目标架构）**：
   - 修复 `ARCHITECTURE.md` 与 `ROADMAP.md` 中失效的 Windows 本地绝对路径链接（`file:///d:/Print-Platform/...`）为可移植相对路径，并在 `ARCHITECTURE.md` 顶部补充截至 `engine-v3.1-recovery-rc1` 的精确规模事实提示；
   - 在过期副本 `docs/architecture.md` 顶部添加防误导弃用提示，明确以根目录 `ARCHITECTURE.md` 与实际源码为准，消除双权威文档混淆。

### 【指令二】CIVS 引擎基线恢复、最终集成、Linux 离线部署及版本封版（`已完成（离线）` · `main` `6043c81` + 候选分支 `708bf85` · 已推送远端）

- **目标与范围**：以冻结版 `CIVS_IMPROVEMENT_ROADMAP.md` v2.1.1 为唯一基准，完成三方源码基线核查、Engine v3.1 独立恢复候选基线验证与受控整合、Linux 原生离线运行依赖全量核查、全量/增量离线部署压缩包制作、离线部署手册全面更新及 Git 远端推送（零 Docker/Compose/CI-CD，保护全部既有 WIP 与原始冻结资产）。
- **源码基线核查与测试差额溯源**：
  - 查明 `main` 无 `resource` 测试桩即可 447/447 通过的原因：`main` 未合入工作区未跟踪的 `execution_governance.py` 及 Engine v3.1 WIP（`pdf_compare/*` 与 29 项 `test_v31_*` 测试），因此 `main` 收集 451 项（447 passed + 4 skipped），而完整候选分支收集 481 项。
  - 完整保留原始 `docs/audit/M0_BASELINE_INTEGRITY_MANIFEST.json`、冻结真值集、历史 Alembic `0001/0002` 及本地工作区既有 WIP，零覆盖、零强推。
- **Engine v3.1 独立恢复候选基线（`engine-v3.1-recovery-rc1`，分支 `candidate/engine-v3.1-recovery-win` `708bf85`）**：
  - 在干净 worktree 中零冲突合并最新 `main`（`ef27f11`），并将候选引擎版本规范标识为 `engine-v3.1-recovery-rc1`（不冒充原始冻结 `engine-v3.1-accuracy-rc1`）。
  - 生成独立恢复指纹清单 [docs/audit/ENGINE_V3_1_RECOVERY_MANIFEST.json](docs/audit/ENGINE_V3_1_RECOVERY_MANIFEST.json) 与独立验收报告 [docs/audit/ENGINE_V3_1_RECOVERY_ACCEPTANCE_REPORT.md](docs/audit/ENGINE_V3_1_RECOVERY_ACCEPTANCE_REPORT.md)。
  - 零测试桩、零 `--ignore`、零 `-k` 实测回归：后端全量 **`477 / 477 passed, 0 failed, 4 skipped`**（1 项缺本地真实保单 PDF，3 项需 Linux `/proc`）；`test_v31_*` **`29 / 29 passed`**；Phase 5 受控扰动评测 **Recall 19/19、Event Precision 19/19、F1 100%、fragmentationRate 0%**；前端 **`63 / 63 passed`** + Vite 构建 PASS。
- **Linux x86_64 离线运行依赖全量核查与 Manifest（`6043c81`）**：
  - 自动化解析 `backend/pyproject.toml`（core + `mysql,s3,oracle,batch,pdf,dev`）、`uvicorn[standard]`、`ocr-requirements-linux.txt`、`rapidocr-requirements-linux.txt`、`backend/app/` 全量 AST 导入及全部 99 个 wheel 内部 `METADATA` 传递依赖。
  - 核验结果：**99 个 Linux x86_64 (`cp311`/`abi3`/`py3`) wheel（389.77 MB）**、内置 `offline_wheels/python-3.11.18-linux-x86_64.tar.gz`（49.24 MB，SHA-256 `ac0b758b...`）、10 个 PP-OCRv4 模型（17.1 MB）、`backend/vendor/syslibs/x86_64/libgomp.so.1`（234.6 KB）、RapidOCR 内置 ONNX 模型（14.9 MB）及 7 套自托管字体/PDF.js/Tesseract 全部就位；**零 Windows wheel、零损坏压缩包、零缺失直接/传递依赖、最低 glibc 要求 2.27（兼容麒麟 V10 glibc 2.28）**。
  - 生成完整依赖清单 [docs/audit/OFFLINE_DEPENDENCIES_MANIFEST.json](docs/audit/OFFLINE_DEPENDENCIES_MANIFEST.json)。
- **Linux 原生离线部署文档与运维脚本升级（`6043c81`）**：
  - 全面更新 [docs/DEPLOY_OFFLINE_LINUX.md](docs/DEPLOY_OFFLINE_LINUX.md)（纯原生离线部署，移除 Docker 推荐并覆盖 `systemd` + 非 root `nohup` 双模式、Phase 0–3 新环境变量、`OCR_DET_MAX_SIDE_LEN=2000`、Alembic `0001–0007` Gate B 审批流程、增量升级/回滚及 V1/V2/V3 验收，修复 SQLite 示例笔误）。
  - 新增运行与打包脚本：[deploy/offline-nohup.sh](deploy/offline-nohup.sh)（非 root 后台启停/状态/日志）、[deploy/offline-upgrade.sh](deploy/offline-upgrade.sh)（安全增量升级，自动备份并保留 `.env`/`.data`/模型/`.venv`）、[deploy/offline-rollback.sh](deploy/offline-rollback.sh)（一键回滚运行文件）及 [scripts/build_civs_offline_packages.py](scripts/build_civs_offline_packages.py)（全量+增量双包构建器，硬拦截 Docker/Windows wheel/外网 CDN/敏感文件）。
- **双 Linux 离线部署压缩包实产与逐文件解压校验（基于干净树 `708bf85`，`dirty=false`，不入 Git）**：
  - **完整离线部署包**：`dist-offline/civs-1.0.0-linux-x86_64-offline-full.tar.gz`（`529,411,806` B / 504.89 MiB，Bundle `1.0.0+4eeabbf224b5`，SHA-256 `8bdff84d0bc1ff6ff71132b108973f53b8314674bac7742dc4c60faecc0494f7`，1,842 条 `SHA256SUMS` 解压 100% 校验通过）。
  - **增量升级包**：`dist-offline/civs-1.0.0-linux-x86_64-offline-upgrade.tar.gz`（`61,815,613` B / 58.95 MiB，Bundle `1.0.0+4bf1b66ae18f`，SHA-256 `8ebd702c572ec8d72318dfb86cfa3a1a6054d7e4b6f29092d3cc5e162c2a0bd8`，1,732 条 `SHA256SUMS` 解压 100% 校验通过，含 `UPGRADE_MANIFEST.json`）。
- **Git 远端推送与九项门禁最终认定**：
  - 零 Force Push 推送至 `origin`：`main` 与 `origin/main` 对齐于 `6043c81333f0ae0859abd6063bb383d11d4af3f0`；`candidate/engine-v3.1-recovery-win` 与 `origin/candidate/engine-v3.1-recovery-win` 对齐于 `708bf85feb36b7ccd8f4906e607a172c29fcc822`。
  - 门禁状态：`SOFTWARE_IMPLEMENTATION_COMPLETE=PASS`、`INTEGRATION_VERIFIED=PASS`、`RELEASE_CANDIDATE=PASS`、`OFFLINE_DEPENDENCIES_READY=PASS`、`OFFLINE_PACKAGE_READY=PASS`；因宿主机无原生 Linux 环境及内网未联通，`ENGINE_BASELINE_VERIFIED`、`LINUX_OFFLINE_DEPLOYMENT_VERIFIED`、`ENVIRONMENT_ACCEPTANCE_VERIFIED` 保持 `BLOCKED / NOT VERIFIED`，`PRODUCTION_READY=NO`。
  - **同步区分**：**需同步至内网 Linux 运行环境**的文件已全部打入上述全量/增量离线压缩包；纯审计报告、测试文件与本地 WIP 无需同步至运行目录。

### 【指令一】CIVS 最终事实审计、全量缺陷收敛与发布候选版本构建（`已完成（离线）` · `main` `b600386` → `c99200f` + 隔离恢复分支 `1bce595`）

- **目标与范围**：以冻结版 `CIVS_IMPROVEMENT_ROADMAP.md` v2.1.1、ADR-01～06 及 `FINAL_CANDIDATE_RELEASE_AUDIT.md` 为依据，开展独立事实审计（在零 WIP 独立 worktree 验证已提交代码可独立构建运行），彻底打通 R1/L1/O1/U1/T1/V3 真实业务调用链，并在隔离分支建设 Engine v3.1 可信恢复候选基线。
- **真实业务调用链贯通与 O1 部署收敛（`b600386`）**：
  - **L1 告警与生命周期实链接入**：将事务性 `notification_outbox`（去重 + 稳定 `Message-ID`）贯通至 `alert_notify.py::_dispatch_alert` 消除同步告警重复发送；将 Legal Hold 四重清理准入与追加审计贯通至 `file_cleanup.py` 与 `POST /api/v1/system/file-cleanups`。
  - **R1 分布式调度与背压实链接入**：将分布式调度锁 `acquire_scheduler_lock` 与过期租约恢复贯通至 `main.py`；将有界队列 `429` 背压与跨副本取消贯通至 `batch.py`。
  - **O1 与诊断工具收敛**：通过精准 hunk 暂存将 `OCR_DET_MAX_SIDE_LEN: ${OCR_DET_MAX_SIDE_LEN:-2000}` 落入正式 `deploy/docker-compose.yml` 提交（零污染既有 WIP）；更新 `scripts/doctor.py` 必需运行依赖检查清单。
- **U1/T1/V3 深度收口与历史测试契约对齐（`8521956`, `0a089cd`, `39e4595`）**：
  - **U1 前端规范守卫**：扩展 [src/utils/u1DesignGovernance.test.ts](src/utils/u1DesignGovernance.test.ts) 守护零退役「严禁上线」文案、零主面板非零圆角与零越权内联大圆角。
  - **T1 契约快照门禁**：锁定全站 93 个 `/api/v1/*` 端点的 OpenAPI 契约快照 `backend/tests/snapshots/openapi_v1_contract.json` 与权限矩阵一致性。
  - **V3 实测计时器**：在 [scripts/target_v3_perf_acceptance.py](scripts/target_v3_perf_acceptance.py) 新增真实 HTTP 3 轮端到端提交-轮询计时执行器。
  - **ADR 契约对齐**：按 ADR-01（废除 `ADMIN_ACCESS_TOKEN` 绕过）、ADR-02（SSRF 拦截环回地址）与 ADR-03（高风险数值/日期不可豁免）最小化对齐 4 处历史测试断言。
- **独立 Engine v3.1 恢复候选分支建设（`candidate/engine-v3.1-recovery-win` `1bce595`）**：
  - 在不触碰 `main` 冻结资产与原始 Manifest 的独立分支中，恢复 `session.py` `DocumentSession.telemetry_snapshot()`（消除 8 项回归）、恢复 `extract.py` PyMuPDF `page.get_texttrace()` `textZOrderSpans`（修复 `vector_occlusion` 白框遮挡检测），并为 `execution_governance.py` 完成 Windows 原生条件导入 `resource` + Win32 Job Object 适配（保留 Linux 原生逻辑）；原生 Windows 零桩实测 `test_v31_*` **`29 / 29 passed`（3.42s）**。
- **干净主分支全量回归与审计报告更新（`c99200f`）**：
  - 在独立零 WIP worktree 上**零 `resource` 测试桩**全量执行 `pytest backend/tests`：**`447 / 447 passed, 0 failed, 4 skipped`**；前端 `npm test` **`63 / 63 passed`**，Vite 构建 PASS。
  - 更新最终候选审计报告 [docs/audit/FINAL_CANDIDATE_RELEASE_AUDIT.md](docs/audit/FINAL_CANDIDATE_RELEASE_AUDIT.md)，如实记录离线已完成项与 Gate B / 真实环境外部阻塞项。
  - **同步区分**：`backend/app/`、`deploy/`、`scripts/doctor.py`、`src/` 构建产物属于**需同步至运行环境**的变更；`backend/tests/`、OpenAPI 快照及 `docs/audit/` 属于**无需同步至运行目录**的开发与审计资产。

### Phase 1 真实调用链贯通、Phase 2（U1 / C1 / T1）全量收敛与 Phase 3（V1 / V2 / V3）验收工具链交付（`已知限制通过` · 新增 4 个独立本地提交 `7a0de53` → `6bca2a5`）

- **R1 / L1 真实 API 全链路贯通与 T1 93 端点契约门禁（`7a0de53`）**：将 R1 有界队列 `429` 背压与跨副本取消接入 `POST /api/v1/pdf-compare/tasks` 及 `/cancel`；在 [backend/app/api/v1/governance.py](backend/app/api/v1/governance.py) 正式上线 7 个 L1 治理端点（Outbox 查询/死信重投/过期恢复、AI 持久化日志查询、Legal Hold 查询/启用/解除）并登记至 [backend/app/services/rbac_policy.py](backend/app/services/rbac_policy.py)（全站 OpenAPI 去重精确覆盖 **93 / 93** 端点）；新增真实 HTTP E2E 集成测试 [backend/tests/test_track_t1_openapi_and_e2e_contract.py](backend/tests/test_track_t1_openapi_and_e2e_contract.py) 全线打通。
- **Phase 2 / U1 前端工程规范收敛（`e0f1a43`）**：清零 `src/` 生产代码中残留的 7 处退役「严禁上线」文案并新增守护测试 [src/utils/u1DesignGovernance.test.ts](src/utils/u1DesignGovernance.test.ts)（零退役文案、零越权 `rounded-xl/2xl/3xl`）；前端 `npm test` **`63 / 63 passed`**，Vite 生产构建 **`PASS`**（1.72s）。
- **Phase 2 / C1 数据库迁移收口与 Windows 原生 Job Object 治理（`8acae5c`）**：新增 [backend/tests/test_track_c1_migration_chain_and_doctor.py](backend/tests/test_track_c1_migration_chain_and_doctor.py) 验证单一 Alembic head `20261213_0007`、`0003→0007` 增量 DDL 与 19 表一致及必需运行依赖；新增零触碰冻结文件的独立 Windows 原生适配器 [backend/app/services/win_job_governance.py](backend/app/services/win_job_governance.py)（Win32 `CreateJobObjectW` + `GetProcessMemoryInfo` 真实 WorkingSet RSS，零 Unix `resource` 桩原生实测 PASS）。
- **Phase 3（V1 / V2 / V3）验收工具链与操作手册（`6bca2a5`）**：交付 [scripts/pilot_v1_evaluator.py](scripts/pilot_v1_evaluator.py)（双盲 Cohen's Kappa + 95% Clopper-Pearson CI）、[scripts/intranet_v2_drill.py](scripts/intranet_v2_drill.py)（6 大内网依赖只读脱敏演练）、[scripts/target_v3_perf_acceptance.py](scripts/target_v3_perf_acceptance.py)（4C/8GB 同哈希 ≥ 3 轮性能汇总）、[docs/audit/PHASE3_V1_V2_V3_ACCEPTANCE_RUNBOOK.md](docs/audit/PHASE3_V1_V2_V3_ACCEPTANCE_RUNBOOK.md) 与合成数据自测 [backend/tests/test_phase3_v1_v2_v3_tools.py](backend/tests/test_phase3_v1_v2_v3_tools.py)（3/3 PASS）。
- **最终候选版本审计**：发布 [docs/audit/FINAL_CANDIDATE_RELEASE_AUDIT.md](docs/audit/FINAL_CANDIDATE_RELEASE_AUDIT.md)，停止于真实环境验收与正式发布审批门禁。

---

## 2026-12-13（周日）

### Phase 1 全量核心开发（E1 / R1 / L1）与 Phase 0 最终收敛（`已知限制通过` · 新增 5 个独立本地提交 `ea3d39b` → `dcb615e`）

- **Phase 0 A1/A3 收尾（`ea3d39b`）**：新增 `validate_baseline_13_tables_and_role_mapping()`（防止 `0003` 空锚点替代 13 表历史基线预检并审计遗留 `users.role` 映射）及独立 RC1 恢复审批方案 [docs/audit/RC1_BASELINE_RECOVERY_PROPOSAL.md](docs/audit/RC1_BASELINE_RECOVERY_PROPOSAL.md)。
- **Phase 1 统一单链数据库模型与 Alembic 迁移（`ad0ac9a`）**：基于 `20261213_0005` 顺序扩展 `20261213_0006`（R1 租约/Fencing 字段、`distributed_locks` 表与归档联合索引）与 `20261213_0007`（L1 `notification_outbox`、`ai_invocation_logs`、`legal_holds`、`file_cleanup_audits`），保持全局单一 head `20261213_0007`（离线 MySQL `--sql` 164 行 DDL 导出 `rc=0`）。
- **Phase 1 / R1 分布式租约与并发治理（`b7c7e90`）**：实现 [backend/app/services/task_lease.py](backend/app/services/task_lease.py)（MySQL `UTC_TIMESTAMP(6)`、原子领取、严格续租、过期接管、单调 `fencing_token`、五元组写入守卫、跨副本取消、按尝试隔离外部产物、`recover_only_expired_tasks` 防误杀健康副本与调度锁）、[backend/app/services/queue_backpressure.py](backend/app/services/queue_backpressure.py)（有界队列 429 背压 + 多副本连接池预算）、[backend/app/api/deps.py](backend/app/api/deps.py)（统一复用 `SessionFactory`）、[backend/app/services/records.py](backend/app/services/records.py)（消除 `create_record` 全表拉取 ID，`with_for_update()` + 冲突重试保护 `round_no`）及独立 MySQL 8.0+ 压测脚本 [backend/scripts/r1_mysql_benchmark.py](backend/scripts/r1_mysql_benchmark.py)。
- **Phase 1 / L1 可靠性与合规治理（`1858a08`）**：实现 [backend/app/services/request_logging.py](backend/app/services/request_logging.py)（`X-Request-ID` 中间件挂载至 `main.py`、脱敏 JSON 结构化日志与轮转）、[backend/app/services/notification_outbox.py](backend/app/services/notification_outbox.py)（事务性 Outbox、唯一 `idempotency_key`、稳定 `Message-ID`、租约投递、指数退避、死信重投、`delivery_uncertain_risk` 与重启恢复）、[backend/app/services/ai_observability_store.py](backend/app/services/ai_observability_store.py)（AI 观测持久化与查询）及 [backend/app/services/lifecycle_governance.py](backend/app/services/lifecycle_governance.py)（默认 `False` Legal Hold + 四重文件清理准入 + `dry-run` + 追加审计）。
- **Phase 1 / E1 异常交互收尾（`dcb615e`）**：补齐 401/403/SHA-256 证据损坏（Fail-Closed）/网络可重试错误分类与重试按钮，以及差异事件卡片人工复核状态展示。
- **联合回归与验收报告**：Phase 0 + Phase 1 全量 12 套件后端联合回归 **`78 passed, 0 failed`**（Windows + 最小 `resource` 测试桩）；前端 `npm test` **`62 / 62 passed`**，Vite 构建 **`PASS`**；发布 `PHASE1_R1/L1/E1/INTEGRATED_ACCEPTANCE_REPORT.md`。

### Phase 0 全 Track 离线实施收敛、验收交付与 Phase 1 / Track E1 启动（`已知限制通过` · 12 个独立本地提交 `86b7f1d` → `b097d00`）

> **会话范围与门禁结论**：依据冻结版 `docs/audit/CIVS_IMPROVEMENT_ROADMAP.md` (v2.1.1 / ADR-01～ADR-06) 与 `Gate A = PASS` 授权，完成 Phase 0 全部离线可实施 Track（**D1 / S2 / E0 / S1 / O1 / P0-Prep**）的编码、缺陷收敛、独立提交与验收文档交付，并顺畅启动不依赖 Gate B 的 **Phase 1 / Track E1** 前端三层契约集成。全部 12 个提交均为独立本地 Commit（未执行 `git push`），100% 保留工作区既有 WIP 且对全部 Engine v3.1 冻结资产实现零新增漂移。因 **Gate B（内网真实数据库证据）**、**2 个权威 RC1 制品**、**Linux/Docker Daemon 实测**及 **7 项安全合规签批**尚未到位，当前严守红线**未标记 `PHASE0_CLOSED`**。

#### 1. 核心开发成果（按 Track 汇总）

- **Track D1 — 统一最终裁决与高风险忽略规则硬守卫（`86b7f1d`）**：
  - 新建全局唯一权威裁决模块 [backend/app/services/final_verdict.py](backend/app/services/final_verdict.py)，统一输出 `coreFieldVerdict`、`documentVerdict`、`finalVerdict`，严格执行 `FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS` 优先级，准确区分 `passEligible=false` / 非阻断 `partially_verified` 与真正阻断型 `INCOMPLETE`。
  - 统一 [backend/app/services/batch_report.py](backend/app/services/batch_report.py)、[backend/app/services/batch_verify.py](backend/app/services/batch_verify.py)、[backend/app/services/alert_notify.py](backend/app/services/alert_notify.py)（同步修复死条件）、[backend/app/services/records.py](backend/app/services/records.py) 与前端 [src/utils/batchReport.ts](src/utils/batchReport.ts) / [src/components/BatchJobsPanel.tsx](src/components/BatchJobsPanel.tsx) 五处裁决与告警口径。
  - 重构 [backend/app/services/ignore_rules.py](backend/app/services/ignore_rules.py)，废除 2 字符宽泛子串匹配，改为精确归一化字段名或最小长度 ≥ 4 的边界锚定模式，并对数字/金额/日期/比例/否定词极性/印章/电子签名/QR 载荷/未检区域实施不可绕过硬守卫。
- **Track S2 — AEAD 凭据加密、SSRF IP 绑定、4 层上传防护与 M0-B 外部数据源加固（`bc187fb`, `e42f243`）**：
  - 新增 [backend/app/services/crypto_aead.py](backend/app/services/crypto_aead.py)（AES-256-GCM、HKDF、AAD 绑定与 `kid` 多密钥轮换）、[backend/scripts/migrate_smtp_credentials.py](backend/scripts/migrate_smtp_credentials.py)（幂等脱机加密迁移），接入 [backend/app/services/workbench_settings.py](backend/app/services/workbench_settings.py) 与 [backend/app/services/alert_notify.py](backend/app/services/alert_notify.py) 实现 SMTP 密码密文存储、出参脱敏与发信即时解密。
  - 强化 [backend/app/services/pdf_downloader.py](backend/app/services/pdf_downloader.py)（不可覆盖硬黑名单、DNS A/AAAA 解析后 IP 绑定防 Rebinding、重定向逐跳校验与禁隐式代理）及新增 [backend/app/services/upload_guard.py](backend/app/services/upload_guard.py)（ASGI 流式体积限制中间件 `StreamingUploadLimitMiddleware`，抵御 chunked 与伪造小 `Content-Length` 返回 `413`）。
  - 补齐 M0-B 外部数据源风险：[backend/app/services/pub_email_client.py](backend/app/services/pub_email_client.py) 实现进程级单例连接池复用与 `dispose_cached_pub_email_providers()` 防泄漏、补齐 `read_timeout` / `write_timeout`、无可靠排序列或并列时不同 `EDOR_URL` 改为 Fail-Closed `DUPLICATE_CONFLICT`、增加主库隔离检查与凭据错误脱敏；[backend/app/services/oracle_client.py](backend/app/services/oracle_client.py) 补齐瞬态故障有界只读重试与异常脱敏。
- **Track E0 — Engine v3.1 三层契约、真实构建身份与 SHA-256 证据外置库（`c04dd0d`, `b2d9107`）**：
  - 新增 [backend/app/services/engine_version.py](backend/app/services/engine_version.py) 与 [scripts/generate_build_manifest.py](scripts/generate_build_manifest.py)（真实输出 `engineVersion` / `gitCommitSha` / `buildTimestamp` / `dirty` / 16 位确定性 `configHash` / `coverageContractVersion` / `irSchemaVersion`）。
  - 新增 [backend/app/services/evidence_store.py](backend/app/services/evidence_store.py)（压缩外置存储 + SHA-256 完整性校验，篡改时 Fail-Closed）；在 [backend/app/api/v1/pdf_compare.py](backend/app/api/v1/pdf_compare.py) 新增 `raw-evidences` / `evidence-relations` 分页接口；在 [backend/app/models/records.py](backend/app/models/records.py) / [backend/app/services/records.py](backend/app/services/records.py) 新增 `v31_contract_json` 与历史归档 `historical_uncollected` 安全回退。
  - 新增纯增量 Alembic Expand 迁移 [backend/alembic/versions/20261213_0003_baseline_2026_12_09_h1.py](backend/alembic/versions/20261213_0003_baseline_2026_12_09_h1.py) 与 [backend/alembic/versions/20261213_0004_e0_records_v31_contract.py](backend/alembic/versions/20261213_0004_e0_records_v31_contract.py)（历史 `0001/0002` 零改动）。
- **Track S1 — 全量 86 端点 RBAC、Service Account、Cookie/CSRF 与审计身份防伪造（`efff2ed`, `915f25b`）**：
  - 新增 [backend/app/services/rbac_policy.py](backend/app/services/rbac_policy.py) 与 [backend/app/services/rbac_middleware.py](backend/app/services/rbac_middleware.py)，覆盖 OpenAPI 实测去重全部 **86 个 `/api/v1/*` 端点**（79 原始基线 + 2 E0 + 5 S1），默认拒绝 `401`、越权/未登记 `403`、仅 3 个公开白名单，强制 Cookie 双提交 CSRF + 同源 `Origin/Referer` 校验，内置 `M0-DEF-12` 生产安全配置守卫。
  - 新增独立 `service_accounts` 表与迁移 [backend/alembic/versions/20261213_0005_s1_service_accounts.py](backend/alembic/versions/20261213_0005_s1_service_accounts.py)（SHA-256 哈希存 Token、禁止 `admin:*`）；在 [backend/app/services/auth.py](backend/app/services/auth.py) / [backend/app/api/v1/auth.py](backend/app/api/v1/auth.py) / [backend/app/api/deps.py](backend/app/api/deps.py) 实现三级角色（默认 `viewer`）、滑动窗口登录限流 `429`、`HttpOnly; SameSite=Lax` Cookie、登出 `401` 校验与会话撤销、废除静态 `ADMIN_ACCESS_TOKEN` 通用绕过、`get_operator()` 防 `X-Operator-Name` 伪造，并修复 [backend/app/api/v1/batch.py](backend/app/api/v1/batch.py) 第 653 行 `AUD-SYS-P1-01` 及非 admin `workbench-settings` 脱敏。
  - 更新 [src/utils/api.ts](src/utils/api.ts) 彻底移除 `localStorage` 认证 Token 持久化，统一使用 `credentials: 'include'` 与自动注入 `X-CSRF-Token`；挂载中间件至 [backend/app/main.py](backend/app/main.py)（精确暂存中间件 hunk，完整保留既有 WIP）。
- **Track O1 — 容器非 root、Nginx 分层超时、Entrypoint 只读守卫与 S3 代理/TLS 修复（`f4447ee`, `2f5fb1d`）**：
  - [deploy/Dockerfile.backend](deploy/Dockerfile.backend) 切换非 root 用户 `civs`；[deploy/nginx.conf](deploy/nginx.conf) 区分长耗时比对/批量/导出路由 `900s` 与标准 `/api/` `60s` 并补全 `X-Real-IP` / `X-Forwarded-*` 头；[deploy/docker-entrypoint.sh](deploy/docker-entrypoint.sh) 彻底移除隐式 `alembic stamp/upgrade head`（关闭 `M0-DEF-01`），改为只读 `alembic_version` Fail-Closed 校验；[backend/pyproject.toml](backend/pyproject.toml) 补齐 `Pillow>=10.4`；[backend/app/core/config.py](backend/app/core/config.py) 与 [backend/app/services/s3_client.py](backend/app/services/s3_client.py) 使 `S3_BYPASS_PROXY` 与 `S3_VERIFY_SSL` / `S3_CA_BUNDLE` 真实生效；工作区 [deploy/docker-compose.yml](deploy/docker-compose.yml) WIP 中将 `OCR_DET_MAX_SIDE_LEN` 恢复为 `2000`。
- **Track P0-Prep 与 Phase 0 验收归档（`56e6fde`, `6d9733e`）**：
  - 交付 [docs/pilot/PILOT_REDACTION_AND_AUTH_SPEC.md](docs/pilot/PILOT_REDACTION_AND_AUTH_SPEC.md)、[docs/pilot/PILOT_SAMPLING_AND_ANNOTATION_GUIDE.md](docs/pilot/PILOT_SAMPLING_AND_ANNOTATION_GUIDE.md)（零真实 PDF 入库），以及 [docs/audit/GATE_B_EVIDENCE_AND_APPROVAL_PACKAGE.md](docs/audit/GATE_B_EVIDENCE_AND_APPROVAL_PACKAGE.md)、[docs/audit/PHASE0_GAP_AND_GATE_REGISTER.md](docs/audit/PHASE0_GAP_AND_GATE_REGISTER.md)、[docs/audit/PHASE0_FINAL_ACCEPTANCE_REPORT.md](docs/audit/PHASE0_FINAL_ACCEPTANCE_REPORT.md)。
- **Phase 1 / Track E1 — Engine v3.1 前端三层契约与审计面板集成（`b097d00`）**：
  - 扩展 [src/types/pdfCompare.ts](src/types/pdfCompare.ts)，新增 [src/utils/engineV31Contract.ts](src/utils/engineV31Contract.ts) 与严格遵循 `DESIGN.md` 直角切割玻璃规范的 [src/components/EngineV31AuditPanel.tsx](src/components/EngineV31AuditPanel.tsx) 并挂载至 [src/App.tsx](src/App.tsx)，支持 `differenceEvents` 主展示、`evidenceRelations` 溯源、`rawEvidences` 显式截断提示与按需分页拉取、`coverageCompleteness` / `layoutHealth` / `unresolvedConflicts` / 真实构建身份展示及历史 `diffs[]` 无缝兼容；同步在 [src/components/AiObservabilityPanel.tsx](src/components/AiObservabilityPanel.tsx) 补齐 `evidenceFusionMs` 与 `policyMs` 阶段耗时。

#### 2. 本会话测试、构建与合规验证汇总

- **后端自动化测试（Windows + 最小 `resource` 测试桩，非原生 Linux 验收）**：
  - Phase 0 综合 10 套件（D1 + S2 + E0 + S1 + O1 + `schema_migrate` + `workbench_settings` + `records` + `alert_email` + `batch_report`）：**`68 passed, 0 failed`**。
  - S2(M0-B) + E0(`configHash`) + S1(86 端点 × 5 主体) + D1 + Oracle 关联 8 套件：**`84 passed, 2 failed`**（2 个失败均为既有环境/基线阻塞：`execution_governance.py:16` Windows `import resource` 与 RC1 `session.py` 缺失 `telemetry_snapshot()`）。
  - Track O1 专项：**`6 passed, 0 failed`**；`docker compose -f deploy/docker-compose.yml config --quiet`：**`rc = 0`**。
- **前端全量测试与生产构建**：`npm test` **`61 / 61 passed`**（含 2 项 E1 契约单测）；`npm run build`（Vite 8.3.8）**`PASS`**（1.74s）。
- **Alembic 离线 MySQL SQL 迁移链**：`alembic heads` 为单一 head `20261213_0005`；`alembic upgrade 20261116_0002:head --sql` **`rc = 0`**（干净输出 `0003 → 0004 → 0005` 增量 DDL，零触碰真实数据库）。
- **冻结资产复核**：`M0_BASELINE_INTEGRITY_MANIFEST.json` 33 项历史文件复核 **`28 / 33` 一致**（仅存本轮前既有的 4 个文本 CRLF 差异与 `extract.py` 既有漂移），**零新增漂移**。

#### 3. 遗留阻塞事项与 Phase 1 后续入口

1. **权威 RC1 制品缺失（`BLOCKED`）**：本地全量 Git 对象与离线目录未找到精确匹配 SHA-256 的 `session.py` (`456c23a7cabe...`) 与 `extract.py` (`451224de749c...`)，需人工从原始 Linux RC1 包提供并审批后恢复。
2. **Gate B 真实数据库证据（`BLOCKED`）**：需内网 DBA 执行 `docs/audit/m0_intranet_readonly_checks.sql` 并回填 `M0-A/B-BLK-01～05`（未启用外部 MySQL 时签署书面豁免）；生产库执行 `0003～0005` DDL 须待 Gate B 与变更审批。
3. **Linux 原生全量回归与 Docker 构建（`NOT VERIFIED`）**：当前宿主机 Docker Desktop Daemon 未启动且无独立 WSL Linux 发行版，需在 Linux / 启动 Docker 后完成前后端 `docker build` 与无桩 `pytest backend/tests -rs --tb=line -q`。
4. **7 项安全与合规签批（`NOT VERIFIED`）**：详见 [docs/audit/GATE_B_EVIDENCE_AND_APPROVAL_PACKAGE.md](docs/audit/GATE_B_EVIDENCE_AND_APPROVAL_PACKAGE.md) 第三节。
5. **Phase 1 后续**：E1 离线部分已交付（`b097d00`）；R1（远程 MySQL 8.0+ Lease/Fencing/并发治理）与 L1（结构化日志/Outbox/AI 观测持久化/Legal Hold）待 Gate B 放行或隔离 MySQL 8.0 环境就绪后按单一 Alembic 链（`20261213_0006+`）并行推进。

#### 4. 本会话文件变更与本地运行环境同步区分

> **同步原则**：若通过 Git 拉取/cherry-pick 本会话 12 个本地 Commit（`86b7f1d`～`b097d00`），或按文件同步至本地运行环境，请严格按下方两类区分执行；同步后端后需安装新增声明依赖 `Pillow`（如本地尚未安装），同步前端后执行 `npm run build` 并重启服务；**严禁在未获 Gate B 与 DBA 审批前对生产库直接执行 Alembic DDL**。

##### （A）需要同步至本地运行环境的文件（运行态代码、迁移脚本与部署配置，共 49 个）

- **后端核心业务与安全模块（31 个）**：
  - D1：`backend/app/services/final_verdict.py`（新增）、`backend/app/services/ignore_rules.py`、`backend/app/services/batch_report.py`、`backend/app/services/batch_verify.py`、`backend/app/services/alert_notify.py`、`backend/app/services/records.py`
  - S2：`backend/app/services/crypto_aead.py`（新增）、`backend/app/services/upload_guard.py`（新增）、`backend/app/services/pdf_downloader.py`、`backend/app/services/workbench_settings.py`、`backend/app/api/v1/records.py`、`backend/app/services/pub_email_client.py`、`backend/app/services/oracle_client.py`
  - E0：`backend/app/services/engine_version.py`（新增）、`backend/app/services/evidence_store.py`（新增）、`backend/app/api/v1/pdf_compare.py`、`backend/app/models/records.py`、`backend/app/services/schema_migrate.py`、`backend/app/services/schema_contract.py`
  - S1：`backend/app/services/rbac_policy.py`（新增）、`backend/app/services/rbac_middleware.py`（新增）、`backend/app/models/identity.py`、`backend/app/services/auth.py`、`backend/app/api/deps.py`、`backend/app/api/v1/auth.py`、`backend/app/api/v1/batch.py`、`backend/app/api/v1/workbench_settings.py`、`backend/app/main.py`（仅中间件挂载段）
  - O1：`backend/app/core/config.py`（`s3_bypass_proxy` / `s3_verify_ssl`）、`backend/app/services/s3_client.py`、`backend/pyproject.toml`
- **Alembic 增量迁移与运维工具脚本（5 个，*数据库 DDL 仅限隔离测试库或经 Gate B + DBA 审批后执行*）**：
  - `backend/alembic/versions/20261213_0003_baseline_2026_12_09_h1.py`（新增）
  - `backend/alembic/versions/20261213_0004_e0_records_v31_contract.py`（新增）
  - `backend/alembic/versions/20261213_0005_s1_service_accounts.py`（新增）
  - `backend/scripts/migrate_smtp_credentials.py`（新增，脱机加密迁移工具）
  - `scripts/generate_build_manifest.py`（新增，CI/构建阶段生成 `BUILD_MANIFEST.json`）
- **部署契约文件（3 个，容器/网关部署时同步）**：
  - `deploy/Dockerfile.backend`、`deploy/nginx.conf`、`deploy/docker-entrypoint.sh`（注：`deploy/docker-compose.yml` 仅工作区 WIP 中将 `OCR_DET_MAX_SIDE_LEN` 恢复为 `2000`，尚未随无关 WIP 一起提交）
- **前端运行源码（10 个，同步后需执行 `npm run build`）**：
  - D1：`src/types/batch.ts`、`src/utils/batchReport.ts`、`src/utils/pdfCompareHelpers.ts`、`src/components/BatchJobsPanel.tsx`
  - S1：`src/utils/api.ts`
  - E1：`src/types/pdfCompare.ts`、`src/utils/engineV31Contract.ts`（新增）、`src/components/EngineV31AuditPanel.tsx`（新增）、`src/components/AiObservabilityPanel.tsx`、`src/App.tsx`

##### （B）无需同步至运行环境的文件（自动化测试、治理文档与构建缓存）

- **前后端自动化测试（11 个，仅用于开发/CI 回归）**：
  - 后端：`backend/tests/test_track_d1_final_verdict_and_guards.py`、`backend/tests/test_track_s2_security.py`、`backend/tests/test_track_e0_contract_and_d1_integration.py`、`backend/tests/test_track_s1_rbac_and_sessions.py`、`backend/tests/test_track_o1_deploy_and_s3.py`、`backend/tests/test_batch_report.py`、`backend/tests/test_track_a1_reliability.py`、`backend/tests/test_schema_migrate.py`
  - 前端：`src/utils/batchReport.test.ts`、`src/utils/pdfCompareHelpers.test.ts`、`src/utils/engineV31Contract.test.ts`
- **审计、验收、规范与日志文档（9 个，仅用于治理归档与审批流转）**：
  - `development-log.md`、`DESIGN.md`、`docs/audit/API_ROUTE_PERMISSION_MATRIX.md`、`docs/audit/GATE_B_EVIDENCE_AND_APPROVAL_PACKAGE.md`、`docs/audit/PHASE0_GAP_AND_GATE_REGISTER.md`、`docs/audit/PHASE0_FINAL_ACCEPTANCE_REPORT.md`、`docs/audit/PHASE1_E1_ACCEPTANCE_REPORT.md`、`docs/pilot/PILOT_REDACTION_AND_AUTH_SPEC.md`、`docs/pilot/PILOT_SAMPLING_AND_ANNOTATION_GUIDE.md`
- **本地构建产物与缓存目录（严禁同步）**：`dist/`、`data/`、`.data/`、`backend/.venv/`、`backend/.pytest_cache/` 及各级 `__pycache__/`。

---

### 需求背景与架构约束（早期会话 · Engine v3.1 与 Track M0）

- **Engine v3.1 文档对比精度与语义核验改造**：基于 `engine-v3.0-perf-rc2` 底座及真实产品说明书（7 页横版 vs 4 页竖版）独立技术审计报告暴露的 14 项缺陷（`AUD-P0-01` 至 `AUD-P2-04`），将多通道 PDF 对比引擎升级为具备文档结构感知、渲染语义感知、跨版式局部视觉核验及多通道证据融合裁决能力的通用文档核验引擎；严守五层单向架构（L5 → L4 → L3 → L2 → L1）、主链路零重型视觉神经网络、零样本硬编码、零虚报覆盖度及 RC2 资源治理基线零退化。
- **CIVS 全系统端到端综合审计与 Phase 0 / Track M0 只读数据库核查**：在保护 `engine-v3.1-accuracy-rc1` 候选基线且暂不启动 Engine v3.2 的前提下，开展全系统只读审计、架构路线图评审修订（`v2.0 → v2.1 → v2.1.1` 冻结）及 Phase 0 / Track M0（M0-A 主库 + M0-B 外部 Oracle/MySQL 业务源）只读核查与双门禁准备。

### Engine v3.1 精度改造与 14 项审计缺陷闭环（`已完成` · 模块：PDF 引擎 / 文档策略）

- **10 通道覆盖度合同与证据账本（L2）**：新增 [backend/app/services/pdf_compare/coverage_contract.py](../backend/app/services/pdf_compare/coverage_contract.py)（`coverage-contract-v3.1`），汇总 `text / tables / vectors / stamps / images / qr / visual / ocr / objects / integrity` 10 通道收据，强制存在 `missingCapabilities`、`uninspectedUnits > 0`、`failedUnits > 0` 或 `partialUnits > 0` 时禁止标记 `verified`，并将 `not_applicable` 通道排除出汇总分母；同步补齐 [backend/app/services/pdf_compare/objects.py](../backend/app/services/pdf_compare/objects.py)、[backend/app/services/pdf_compare/ocr_qr.py](../backend/app/services/pdf_compare/ocr_qr.py)（`diff_qr_pages_with_audit` 支持 `nm_reflow_group` 与解码失败 Fail-Closed）及 [backend/app/services/pdf_compare/layout_health.py](../backend/app/services/pdf_compare/layout_health.py) 对拆合/重排组的覆盖缺口（闭环 `AUD-P0-04`、`AUD-P1-01`、`AUD-P2-01`、`AUD-P2-03`）。
- **渲染语义与跨版式局部视觉核验（L4）**：[backend/app/services/pdf_compare/extract.py](../backend/app/services/pdf_compare/extract.py) 接入 PyMuPDF `get_texttrace()` 文本 Z-order；[backend/app/services/pdf_compare/graphics.py](../backend/app/services/pdf_compare/graphics.py) 实现后绘不透明白框/色块遮挡检出（`vector_occlusion`）、重排组矢量勾选框核验、同心印章簇聚合 + 144 DPI 局部渲染、字符级精准底纹（支持 240pt 警示框与 ≥2 字高危关键词）及线宽/虚线/透明度 3pt 阈值；新增 [backend/app/services/pdf_compare/semantic_roi_visual.py](../backend/app/services/pdf_compare/semantic_roi_visual.py) 对重排与跨方向页执行 144 DPI 局部语义 ROI 视觉核验（±3px 位移对齐、SSIM/NCC/Lab $\Delta E_{95}$/Canny Chamfer、24 ROI / 12 MP 预算、严格表几何门控与显式跳过收据）（闭环 `AUD-P0-01`、`AUD-P0-02`、`AUD-P0-03`、`AUD-P1-02`）。
- **有界 N:M 对齐、栏沟保护、公式 IR、表格与字体归一化（L3/L4）**：
  - [backend/app/services/pdf_compare/match.py](../backend/app/services/pdf_compare/match.py) 扩展有界 N:M（`1≤a,b≤3, a+b≤5`）页面对齐，施加内容消费守恒（`_check_group_content_conservation`）、正边际贡献与对角 1:1 溢出主宰保护（闭环 `AUD-P1-03`）。
  - [backend/app/services/pdf_compare/reflow.py](../backend/app/services/pdf_compare/reflow.py) 新增垂直栏沟检测（`_detect_page_column_gutters`）防双栏串接，并精确追踪跨页拼接切片来源回溯源页码与坐标（`_resolve_edited_origin`）（闭环 `AUD-P1-06`）。
  - 新增 [backend/app/services/pdf_compare/formula_ir.py](../backend/app/services/pdf_compare/formula_ir.py) 确定性解析上标/下标/分式/复杂 2D 公式（含 CJK 全角括号字距容差），并在 [backend/app/services/pdf_compare/tables.py](../backend/app/services/pdf_compare/tables.py) 检出 `formula_structure_change` 高危差异及增强 `headerPaths`/`columnDataTypes`/`columnUnits`；[backend/app/services/pdf_compare/vector_table.py](../backend/app/services/pdf_compare/vector_table.py) 保留双列宽描述斑马纹表并新增保守无线对齐表（`source="borderless-aligned"`）（闭环 `AUD-P1-05`、`AUD-P2-02`）。
  - [backend/app/services/pdf_compare/normalize.py](../backend/app/services/pdf_compare/normalize.py) 升级严格字体感知 `normalize_pua_text`（未知私有嵌入字体原样保留并记录 `unmapped_custom_font` 审计项）；[backend/app/services/pdf_compare/text_diff.py](../backend/app/services/pdf_compare/text_diff.py) 与 [backend/app/services/pdf_compare/semantic.py](../backend/app/services/pdf_compare/semantic.py) 强化边界列表前缀过滤、三维置信度分离与双语法律极性词保护（闭环 `AUD-P1-07`）。
  - [backend/app/services/doc_policies/product_manual.py](../backend/app/services/doc_policies/product_manual.py) 改为多条款结构证据校验、移除空表判 `MATCH` 与样本硬编码词，并修复 `_unwrap_manual_lines` 短公式行误吞下一句导致 `BenefitScope` / `PayoutFormula` 误判缺陷（`B0_fwd` 核心字段实测 `9 MATCH + 1 诚实 XML_ONLY`）（闭环 `AUD-P1-04`）。

### 多通道证据融合收敛、双层评测与候选基线冻结（`已知限制通过` · `engine-v3.1-accuracy-rc1`）

- **L2 确定性多通道证据融合（Track A）**：逐项独立复核受控扰动集全部 7 条额外差异，证实均为多通道印证、同心印章子环、跨重排视觉桥接或超链接删增配对（0 无关误报）；新增 [backend/app/services/pdf_compare/difference_events.py](../backend/app/services/pdf_compare/difference_events.py) 建立 `DetectionEvidence → AtomicDifference → DifferenceEvent → DiffCard` 链路，在 100% 保留原始顶层 `diffs[]` 与最高风险单调性（0 次风险降级）的前提下消除多通道碎片化，并在 [backend/app/services/pdf_compare/diff_cards.py](../backend/app/services/pdf_compare/diff_cards.py) 增量透出 `eventId` / `eventIds`（闭环 `AUD-P2-04`）。
- **双层差异与事件评测验证（Track B/C）**：新建 [backend/tests/diff_eval_v31/evaluator.py](../backend/tests/diff_eval_v31/evaluator.py)（`pm-diff-gt-v1.0.0` 匈牙利 1:1 匹配，强制 `0/0` 真阴性标为 `N/A` 禁止虚标 `100%`）及独立多变化对抗测试 [backend/tests/test_v31_convergence_fusion_and_adversarial.py](../backend/tests/test_v31_convergence_fusion_and_adversarial.py)。
  - `controlled_perturbation`（20 样本 / 13 根）：原始差异层 `P=73.08% / R=100.0% / F1=84.45% / Frag=36.84%` → 差异事件层 **`P=100.0% / R=100.0% / F1=100.0% / Frag=0.0% / Over-merge=0.0%`**，原始证据保留 `31/31 (100%)`，高风险独立保留 `16/16 (100%)`，真阴性误报 `0/2`。
  - `independent_adversarial`（`ADV01–ADV07`，7 样本 / 7 根）：原始差异层 `P=72.22% / R=100.0% / F1=83.87%` → 差异事件层 **`P=100.0% / R=100.0% / F1=100.0% / Over-merge=0.0%`**，原始证据保留 `19/19 (100%)`，高风险独立保留 `13/13 (100%)`。
  - 真实产品说明书 `B0_fwd`（`N=1`，`generalizationValid=false`）：10 通道 6 项比率 100% 精确可复算（`overallRatio=0.6992`、`contentCoverageRatio=0.8345`、`pixelCoverageRatio=0.175`、`full=0.42 + partial=0.52 + uninspected=0.06 = 1.00`、`passEligible=false`、`verdict=REVIEW_REQUIRED`），3 轮均值 `1512.17 ms`（热跑 `1044.76–1051.17 ms`，`evidenceFusionMs=0.79–1.27 ms`）。
- **性能与单次全量回归（Track C/D）**：
  - 合成原生 `10p–200p` 呈近线性增长，200 页原生文档耗时 `1950.54 ms`（`9.75 ms/页`、`evidenceFusionMs=0.43 ms`），全程峰值 RSS **`270.43 MB`**。
  - 单次全量后端回归（零 `--ignore`、零 `-k`）：`440 passed, 8 failed, 5 skipped, 0 errors`（**代码逻辑失败 `0` 项**；8 项失败全为外部资产/依赖 `BLOCKED`：5 项缺 `backend/tests/ground_truth/pdfs/`、2 项缺本地 RapidOCR/PaddleOCR 模型返回 Fail-Closed `ocr_error:no-local-model`、1 项缺 `oracledb` 驱动）；前端 `npm test` `59/59 passed`、`tsc --noEmit` 与 Vite 构建全部通过。
  - 冻结候选基线 `engine-v3.1-accuracy-rc1`（总体结论 **`PASS WITH KNOWN LIMITATIONS`**，**不构成 `PRODUCTION_READY`**；冻结资产 `gt-v1.0.0`、`docs/mysql-*.sql` 与 `execution_governance.py` 100% 字节零改动；未执行任何 `git commit / tag / push`），同步更新 [ENGINE_V3_1_CANDIDATE_BASELINE.md](ENGINE_V3_1_CANDIDATE_BASELINE.md)、[ENGINE_V3_1_ACCURACY_AND_VERIFICATION.md](ENGINE_V3_1_ACCURACY_AND_VERIFICATION.md)、[ARCHITECTURE.md](../ARCHITECTURE.md)、[ROADMAP.md](../ROADMAP.md) 及前后端「更新日志」种子 [src/data/roadmapSeed.ts](../src/data/roadmapSeed.ts) / [backend/app/services/roadmap.py](../backend/app/services/roadmap.py)。

### CIVS 全系统端到端综合审计与改善路线图 v2.1.1（`已完成` · 架构冻结）

- 完成全系统只读综合审计，输出 [audit/CIVS_SYSTEM_AUDIT_REPORT.md](audit/CIVS_SYSTEM_AUDIT_REPORT.md)，系统识别启动初始化、身份与权限、敏感信息与 SSRF 防护、数据库多轨迁移漂移、外部 Oracle/MySQL 数据源可靠性及异步任务治理等 P0/P1/P2 缺陷（`AUD-SYS-P0-01`～`P2-04`）。
- 按多轮架构评审意见完成改善路线图迭代 `v2.0 → v2.1 → v2.1.1` 并正式冻结 [audit/CIVS_IMPROVEMENT_ROADMAP.md](audit/CIVS_IMPROVEMENT_ROADMAP.md)：确立 ADR-01～ADR-06（`viewer / reviewer / admin` 三级 RBAC + 独立 Service Account + HttpOnly Cookie/CSRF + 废除前端 `localStorage` Token、SSRF 与敏感信息脱敏、权威 Alembic + 离线 SQL + DBA 审批 + Expand-Contract 治理、任务租约与 Outbox 投递）及 Phase 0～Phase 3 分阶段实施顺序。
- 明确生产部署架构红线：CIVS 部署于公司内网应用服务器，通过内网远程访问独立 MySQL 主库与外部 Oracle/MySQL 业务库，**生产及多副本环境严禁使用 SQLite**。

### Phase 0 / Track M0 只读数据库核查与验收门禁准备（`待验收/阻塞` · Gate A `PASS` / Gate B `BLOCKED`）

- **M0-A 主库与迁移核查**：输出 [audit/M0_A_CIVS_DB_AUDIT_AND_MIGRATION_REPORT.md](audit/M0_A_CIVS_DB_AUDIT_AND_MIGRATION_REPORT.md)，查明三轨迁移冲突（Alembic / `docs/mysql-*.sql` / 运行期 `schema_migrate.py`）、默认库名分裂（`ppf` vs `print_platform`）、4 处 ORM/DDL 漂移、`main.py` 5 处启动隐式写库行为及 4 层连接预算模型，原则批准 Alembic 作为唯一权威增量迁移源（`20261213_0003` + 离线 SQL 导出 + DBA 审批执行 + Expand-Contract）。
- **M0-B 外部业务数据源核查**：输出 [audit/M0_B_EXTERNAL_DATASOURCES_AUDIT_REPORT.md](audit/M0_B_EXTERNAL_DATASOURCES_AUDIT_REPORT.md)，完整梳理外部 Oracle `PUBDATA.PUB_EMAIL_SEND` 与外部 MySQL `pub_email_send` 调用链，定位外部 MySQL 每次查询 `dispose()` 引发的连接池泄漏、缺少 `read_timeout / write_timeout`、`require_business_order` Fail-Closed 缺口、`PUB_EMAIL_USE_APP_DB` 混部风险及 `oracledb` 可选依赖缺口。
- **M0 人工验收补充、DBA 只读脚本与 79 接口权限矩阵**：
  - 复核并升级 [audit/M0_BASELINE_INTEGRITY_MANIFEST.json](audit/M0_BASELINE_INTEGRITY_MANIFEST.json)（v1.1.0，校验 33/33 历史 RC1 文件 SHA-256 + M0 工作区快照 + 7 棵目录树）。
  - 加固严格只读 SQL 核查包 [audit/m0_intranet_readonly_checks.sql](audit/m0_intranet_readonly_checks.sql)（v1.1，零写操作/零 `EXPLAIN PLAN`、兼容 MySQL 5.7/8.0、Oracle 最小权限回退、大表 Tier 0/1/2 防护与单遍 JSON 扫描）并配套 [audit/M0_DBA_EXECUTION_GUIDE.md](audit/M0_DBA_EXECUTION_GUIDE.md)。
  - 输出 [audit/M0_ACCEPTANCE_SUPPLEMENT_AND_GATES.md](audit/M0_ACCEPTANCE_SUPPLEMENT_AND_GATES.md)（登记 `M0-DEF-01`～`M0-DEF-12`，确立 **Gate A = `PASS`**、**Gate B = `BLOCKED / NOT VERIFIED`**，未解除前禁止启动 S1 代码实施）及覆盖全部 79/79 FastAPI v1 路由的 [audit/API_ROUTE_PERMISSION_MATRIX_DRAFT.md](audit/API_ROUTE_PERMISSION_MATRIX_DRAFT.md)。

### 本会话文件变更清单与本地开发同步指南

> **核查说明**：当前工作区不含 `.git` 目录，无法执行 `git diff`；下表依据 [PHASE8_CANDIDATE_BASELINE.md](PHASE8_CANDIDATE_BASELINE.md)、[ENGINE_V3_1_CANDIDATE_BASELINE.md](ENGINE_V3_1_CANDIDATE_BASELINE.md)、[audit/M0_BASELINE_INTEGRITY_MANIFEST.json](audit/M0_BASELINE_INTEGRITY_MANIFEST.json) 及工作区核验结果完整汇总。本会话**删除文件数：`0`**，且未修改 `package.json`、`backend/pyproject.toml`、`.env.example`、`deploy/*`、`docs/mysql-*.sql`、`backend/app/services/execution_governance.py` 及冻结 GT 资产（同步至本地无需额外安装第三方依赖或执行数据库变更）。

#### 1. 需要同步 / 替换到本地开发与运行环境的文件（共 24 个）

> **本地同步操作**：按原相对路径覆盖/复制到本地仓库对应目录；同步完成后在本地执行 `npm run build` 重新编译前端并重启前后端服务即可。

| 变更类型 | 相对路径（点击跳转） | 变更内容与用途 | 本地操作 |
|---|---|---|---|
| **新增** | [backend/app/services/pdf_compare/coverage_contract.py](../backend/app/services/pdf_compare/coverage_contract.py) | L2 10 通道覆盖合同与证据账本（`coverage-contract-v3.1`），消除 `verified` 虚报 | 复制至同路径 |
| **新增** | [backend/app/services/pdf_compare/semantic_roi_visual.py](../backend/app/services/pdf_compare/semantic_roi_visual.py) | L4 跨版式/跨方向 144 DPI 局部语义 ROI 视觉核验、表几何门控与显式跳过收据 | 复制至同路径 |
| **新增** | [backend/app/services/pdf_compare/formula_ir.py](../backend/app/services/pdf_compare/formula_ir.py) | L3 确定性上下标/分式/复杂 2D 公式结构 IR 解析 | 复制至同路径 |
| **新增** | [backend/app/services/pdf_compare/difference_events.py](../backend/app/services/pdf_compare/difference_events.py) | L2 多通道证据融合与 Difference Event IR（保留原始 `diffs[]`，消除碎片化） | 复制至同路径 |
| **修改** | [backend/app/services/pdf_compare/engine.py](../backend/app/services/pdf_compare/engine.py) | 主编排接入 10 通道覆盖合同、重排组全通道审计、Semantic ROI 与事件融合 | 替换同路径 |
| **修改** | [backend/app/services/pdf_compare/\_\_init\_\_.py](../backend/app/services/pdf_compare/__init__.py) | 包导出改为懒加载，避免新增模块循环导入 | 替换同路径 |
| **修改** | [backend/app/services/pdf_compare/verdict_contract.py](../backend/app/services/pdf_compare/verdict_contract.py) | 对接 `coverage-contract-v3.1`，维持 `FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS` | 替换同路径 |
| **修改** | [backend/app/services/pdf_compare/extract.py](../backend/app/services/pdf_compare/extract.py) | 接入 PyMuPDF `get_texttrace()` 文本 Z-order 渲染顺序采集 | 替换同路径 |
| **修改** | [backend/app/services/pdf_compare/normalize.py](../backend/app/services/pdf_compare/normalize.py) | 严格字体感知 PUA 映射，保护自定义私用字体编码并记审计项 | 替换同路径 |
| **修改** | [backend/app/services/pdf_compare/graphics.py](../backend/app/services/pdf_compare/graphics.py) | 白框遮挡、重排组勾选框、同心印章簇局部渲染、字符级精准底纹与 3pt 线型阈值 | 替换同路径 |
| **修改** | [backend/app/services/pdf_compare/objects.py](../backend/app/services/pdf_compare/objects.py) | 重排组表单/超链接/批注/CMap 核验与诚实部分收据回填 | 替换同路径 |
| **修改** | [backend/app/services/pdf_compare/ocr_qr.py](../backend/app/services/pdf_compare/ocr_qr.py) | 新增 `diff_qr_pages_with_audit()` 支持 `nm_reflow_group` 与解码失败 Fail-Closed | 替换同路径 |
| **修改** | [backend/app/services/pdf_compare/visual.py](../backend/app/services/pdf_compare/visual.py) | 衔接 `native_roi_fast` / `strict_full_raster` 与重排组视觉覆盖账本边界 | 替换同路径 |
| **修改** | [backend/app/services/pdf_compare/match.py](../backend/app/services/pdf_compare/match.py) | 有界 N:M 页面对齐、内容消费守恒与对角 1:1 溢出主宰保护 | 替换同路径 |
| **修改** | [backend/app/services/pdf_compare/reflow.py](../backend/app/services/pdf_compare/reflow.py) | 垂直栏沟检测防跨栏串接及跨页拼接编辑源页码/坐标精确回溯 | 替换同路径 |
| **修改** | [backend/app/services/pdf_compare/vector_table.py](../backend/app/services/pdf_compare/vector_table.py) | 双列宽描述斑马纹表与保守无线对齐表（`borderless-aligned`）提取 | 替换同路径 |
| **修改** | [backend/app/services/pdf_compare/tables.py](../backend/app/services/pdf_compare/tables.py) | 增强 `headerPaths`/`columnDataTypes`/`columnUnits` 与公式结构差异检出 | 替换同路径 |
| **修改** | [backend/app/services/pdf_compare/text_diff.py](../backend/app/services/pdf_compare/text_diff.py) | 严格边界列表前缀噪声过滤与 Patience/LIS 对齐加固 | 替换同路径 |
| **修改** | [backend/app/services/pdf_compare/layout_health.py](../backend/app/services/pdf_compare/layout_health.py) | 补全拆合/重排组页排版健康覆盖并接入证据账本 | 替换同路径 |
| **修改** | [backend/app/services/pdf_compare/semantic.py](../backend/app/services/pdf_compare/semantic.py) | 三维置信度分离与双语法律极性词保护 | 替换同路径 |
| **修改** | [backend/app/services/pdf_compare/diff_cards.py](../backend/app/services/pdf_compare/diff_cards.py) | 增量透出 `eventId`/`eventIds`，中危图形底纹归入 `substantive` | 替换同路径 |
| **修改** | [backend/app/services/doc_policies/product_manual.py](../backend/app/services/doc_policies/product_manual.py) | 多条款结构校验、去硬编码与空表判 `MATCH`，修复 `_unwrap_manual_lines` 换行误吞 | 替换同路径 |
| **修改** | [src/data/roadmapSeed.ts](../src/data/roadmapSeed.ts) | 前端「更新日志」静态合并与离线回退数据（同步 `2026-12-12` 与 `2026-12-13` 条目） | 替换同路径并重编前端 |
| **修改** | [backend/app/services/roadmap.py](../backend/app/services/roadmap.py) | 后端 `/api/v1/roadmap-entries` 种子数据，与前端 100% 同步（启动/访问自动增量补齐） | 替换同路径并重启后端 |

#### 2. 无需同步 / 替换至运行环境的辅助文件（共 24 个 + 临时缓存目录）

> 以下文件不参与应用构建或线上运行，本地最小运行环境**无需同步**；若需在本地执行 Engine v3.1 回归测试、查阅架构规范或由内网 DBA 执行 M0 现场核查，可按需选择性同步至开发/文档仓库。

- **自动化测试与双层评测套件（10 个，均新增，仅用于开发回归验证）**：
  - [backend/tests/diff_eval_v31/\_\_init\_\_.py](../backend/tests/diff_eval_v31/__init__.py) · [backend/tests/diff_eval_v31/schema.py](../backend/tests/diff_eval_v31/schema.py) · [backend/tests/diff_eval_v31/evaluator.py](../backend/tests/diff_eval_v31/evaluator.py)（`pm-diff-gt-v1.0.0` 双层评测框架与匈牙利 1:1 匹配器）
  - [backend/tests/test_v31_phase0_diff_eval.py](../backend/tests/test_v31_phase0_diff_eval.py) · [backend/tests/test_v31_phase1_ledger_and_contracts.py](../backend/tests/test_v31_phase1_ledger_and_contracts.py) · [backend/tests/test_v31_phase2_rendering_and_roi.py](../backend/tests/test_v31_phase2_rendering_and_roi.py) · [backend/tests/test_v31_phase3_nm_alignment_and_reflow.py](../backend/tests/test_v31_phase3_nm_alignment_and_reflow.py) · [backend/tests/test_v31_phase4_table_formula_font.py](../backend/tests/test_v31_phase4_table_formula_font.py) · [backend/tests/test_v31_phase5_end_to_end_eval.py](../backend/tests/test_v31_phase5_end_to_end_eval.py) · [backend/tests/test_v31_convergence_fusion_and_adversarial.py](../backend/tests/test_v31_convergence_fusion_and_adversarial.py)
- **项目文档、候选基线、系统审计与 Track M0 交付物（14 个：修改 3 个 + 新增 11 个，仅用于归档与治理）**：
  - 修改（3 个）：[docs/development-log.md](development-log.md) · [ARCHITECTURE.md](../ARCHITECTURE.md) · [ROADMAP.md](../ROADMAP.md)
  - 新增 Engine v3.1 文档（2 个）：[docs/ENGINE_V3_1_ACCURACY_AND_VERIFICATION.md](ENGINE_V3_1_ACCURACY_AND_VERIFICATION.md) · [docs/ENGINE_V3_1_CANDIDATE_BASELINE.md](ENGINE_V3_1_CANDIDATE_BASELINE.md)
  - 新增全系统审计、冻结路线图与 M0 核查文档（9 个）：[docs/audit/CIVS_SYSTEM_AUDIT_REPORT.md](audit/CIVS_SYSTEM_AUDIT_REPORT.md) · [docs/audit/CIVS_IMPROVEMENT_ROADMAP.md](audit/CIVS_IMPROVEMENT_ROADMAP.md) · [docs/audit/M0_A_CIVS_DB_AUDIT_AND_MIGRATION_REPORT.md](audit/M0_A_CIVS_DB_AUDIT_AND_MIGRATION_REPORT.md) · [docs/audit/M0_B_EXTERNAL_DATASOURCES_AUDIT_REPORT.md](audit/M0_B_EXTERNAL_DATASOURCES_AUDIT_REPORT.md) · [docs/audit/M0_BASELINE_INTEGRITY_MANIFEST.json](audit/M0_BASELINE_INTEGRITY_MANIFEST.json) · [docs/audit/m0_intranet_readonly_checks.sql](audit/m0_intranet_readonly_checks.sql)（*内网 DBA 执行 Gate B 核查时按需带入*） · [docs/audit/M0_DBA_EXECUTION_GUIDE.md](audit/M0_DBA_EXECUTION_GUIDE.md) · [docs/audit/M0_ACCEPTANCE_SUPPLEMENT_AND_GATES.md](audit/M0_ACCEPTANCE_SUPPLEMENT_AND_GATES.md) · [docs/audit/API_ROUTE_PERMISSION_MATRIX_DRAFT.md](audit/API_ROUTE_PERMISSION_MATRIX_DRAFT.md)
- **构建产物与运行缓存（严禁同步）**：`dist/`（本地运行 `npm run build` 重新生成）、`data/`、`.data/`、`backend/.pytest_cache/`、`backend/print_platform_api.egg-info/` 及各级 `__pycache__/`。

**来源** [Engine v3.1 候选基线](ENGINE_V3_1_CANDIDATE_BASELINE.md) · [Engine v3.1 技术验收](ENGINE_V3_1_ACCURACY_AND_VERIFICATION.md) · [全系统审计报告](audit/CIVS_SYSTEM_AUDIT_REPORT.md) · [改善路线图 v2.1.1](audit/CIVS_IMPROVEMENT_ROADMAP.md) · [M0-A 主库核查](audit/M0_A_CIVS_DB_AUDIT_AND_MIGRATION_REPORT.md) · [M0-B 外部数据源](audit/M0_B_EXTERNAL_DATASOURCES_AUDIT_REPORT.md) · [M0 验收补充与门禁](audit/M0_ACCEPTANCE_SUPPLEMENT_AND_GATES.md) · [79 接口权限矩阵初稿](audit/API_ROUTE_PERMISSION_MATRIX_DRAFT.md)。

---

## 2026-12-12（周六）

### 性能工程与引擎加固（`已完成` · 模块：PDF 引擎）

- 落地 `PDF_COMPARE_MODE` 三模式路由（默认 `FULL_COMPARE`，按需启用 `ADAPTIVE_COMPARE` 与 `CORE_FIELDS_COMPARE`），升级版本化 `fp_v2` 页面内容指纹（覆盖文本、逐 span 样式/坐标、表格、图像 `/SMask` 与解码状态、矢量透明度/裁剪/`seqno`、XObject 与 PUA），修复重排文档 `page_structure` 全量序列对拍及损坏 PDF 的 Fail-Closed 保护。
- 优化 `match.py` 长文档页面匹配（`N×M > 400` 倒排粗排、稀有锚点直入与低分离行全量回退），并将唯一锚点免扩展阈值收紧至 `0.95`；在 5 类高风险场景及 60 页端到端比对中与无剪枝全量 DP 保持 100% 差分一致，50–200 页受控原生样本呈近线性增长（200 页耗时 `16.2s → 4.14s`）。
- 维持 `OCR_DET_MAX_SIDE_LEN=2000` 安全默认值并新增 7 信号自适应高分辨率复检门控；收紧 `text_diff.py` Patience/LIS 锚点分段条件，同步优化 `extract.py`、`graphics.py`、`tables.py`、`visual.py`、`normalize.py`、`layout_health.py` 与 `policy_contract.py` 计算热点，补齐 `llm_triage.py` AI 单次超时上限与批量 `progress_callback` 跨进程实时进度透传。

### 跨进程执行治理（`已完成` · 模块：执行治理 / 批量任务）

- 新增统一执行治理层 [backend/app/services/execution_governance.py](../backend/app/services/execution_governance.py)（Schema v3 跨进程文件锁 `GLOBAL_RESOURCE_GOVERNOR`），打通手动比对（`pdf_compare_store.py`）与批量跑批（`batch_runner.py` / `batch_worker.py` / `batch_pipeline.py`）的宿主机/cgroup 动态并发收敛、父子进程线程预算强透传、跨进程 FIFO 队列、Linux `/proc/<pid>/stat` 启动时间防 PID 重用、心跳续约、六类细粒度超时（`resource_wait` 与停滞超时解耦）、进程树强杀及终态幂等保护，并将批量证据裁剪移出 SQLite 写锁临界区。
- 收敛 RC1 发布阻断项：未知页数批量任务改为 `phase="fetch"` 下载并在获知真实页数后经 `acquire_compute_permit()` 原地晋升二次重计算准入（3 进程 110 页实测严格维持 `maxLargeDocs=1`、零死锁零超配，拆分记录 `downloadMs` / `resourceWaitMs` / `engineComputeMs`）；租约注册表改用独立稳定 `.lock` inode、SHA-256 校验与 `.bak` 原子恢复，不可恢复损坏进入 Fail-Closed `quarantined` 隔离态阻断新准入并保活运行中 Worker；`main.py` 启动与准入双点阻断多 Worker / 多进程批处理误配 `RESOURCE_GOVERNOR_LEASE_FILE=memory`。

### 验收工具与候选基线冻结（`已知限制通过` · `engine-v3.0-perf-rc2`）

- 新增性能治理、Phase 7 语义差分/运行时治理、Phase 8 故障隔离及 `match.py` 全量 DP 差分测试，补齐跨平台中文字体测试辅助（`backend/tests/_font_utils.py`）。最终单次全量回归结果：`pytest backend/tests` 为 `424 collected: 418 passed, 5 failed（缺失外部 GT 源 PDF）, 1 skipped, 0 errors`，前端 `npm test` `59/59 passed`、`tsc --noEmit` 与构建均通过。
- 交付内网离线性能验收 CLI `scripts/intranet_perf_acceptance.py`（v2.1，支持四档 `--doc-profile`、`300s` 基线对照与真实 OCR 回退检测）与 `backend/scripts/perf_stage_profile.py`，加固 `scripts/ocr_smoke_test.py` 严格 `--require-engine` 断言，并同步离线打包清单与部署模板（`.env.example`、`deploy/env.example`、`deploy/docker-compose.yml`）。
- 冻结候选基线 `engine-v3.0-perf-rc2`（结论维持 `PASS WITH KNOWN LIMITATIONS`），新增性能工程手册与候选基线 SHA-256 指纹及离线资产恢复清单，同步 [ARCHITECTURE.md](../ARCHITECTURE.md)、[ROADMAP.md](../ROADMAP.md) 与 [INTRANET_ACCEPTANCE_1.0.0.md](INTRANET_ACCEPTANCE_1.0.0.md)。完整冻结 GT 源 PDF、离线大件安装包、原生 PaddleOCR 及真实内网百页保单/业务/AI/长稳验收待内网现场执行。

**来源** [性能工程手册](PERFORMANCE_ENGINEERING.md) · [候选基线冻结清单](PHASE8_CANDIDATE_BASELINE.md) · [执行治理](../backend/app/services/execution_governance.py) · [治理审计回归](../backend/tests/test_phase8_governance_audit.py) · [匹配差分回归](../backend/tests/test_phase8_match_differential.py) · [内网验收](INTRANET_ACCEPTANCE_1.0.0.md)。

---

## 2026-12-11（周五）

### 功能迭代（`已完成` · 模块：批量任务）

- 手动跑批接入业务时区的起止时间，使用左闭右开区间。起始时间可省略为 `00:00`，结束时间可选 `24:00`。续跑恢复原窗口及来源，兼容按日和按小时目录及缺少 `pipelineMode` 的历史任务。
- 对象时间缺失且无法判断是否落在部分时段时明确失败。仓库已有边界回归用例，真实青云和数据库全链路待现场验收。

### 归档维护（`已完成` · 模块：更新日志）

- 合并附件、现有归档、工程报告、前端条目与 Git 历史，并同步工作台「更新日志」。

**来源** [产品说明](../PRODUCT.md) · [扫描窗口回归](../backend/tests/test_batch_time_window_boundaries.py) · [内网验收](INTRANET_ACCEPTANCE_1.0.0.md)。

---

## 2026-12-10（周四）

### 双数据源审查、连接排查与电子保单模拟验收（`已完成` · 内网实连 `待验收/阻塞`）

- 核对根目录 `.env` 和运行时路由。主库由 `DATABASE_URL` 经 SQLAlchemy / PyMySQL 连接，负责应用持久化。默认跑批通过独立的 `ORACLE_*` 配置，从 `PUBDATA.PUB_EMAIL_SEND` 按 `BUSINESS_NO` 绑定查询 `EDOR_URL`。本机配置已显式补齐 Oracle 连接目标及表字段，原有凭据保留。
- 修复 Compose 插值默认值覆盖服务环境文件的问题。兼容 MySQL 回传源默认使用独立配置，仅在显式启用时复用主库。历史批次缺少 `pipelineMode` 时从已保存的来源恢复路由。
- Oracle 重复记录出现不同 URL，且业务顺序缺失或并列时，返回 `DUPLICATE_CONFLICT` 并停止配对。真实版本排序列仍待内网核实。
- 真实连接排查显示，本机 TUN 对两台数据库的出站 TCP 拨号均超时，直接绑定 WLAN 也在建连阶段超时。MySQL 在首个协议握手包前报 `2013`，Oracle 发出连接数据后在握手中报 `DPY-6005` / `DPY-4011`。失败位置已定位到网络路径，真实数据库认证和 SQL 尚未执行。
- 相关改动通过 33 项后端回归。合成测试中，主库只读 `SELECT 1` 返回 1，生产查询代码按保单号命中 1 条记录，并正确区分无结果和 URL 冲突。生产下载器收到 HTTP 200，下载的单页 PDF 为 853 字节，SHA-256 与源文件一致，PDF 内的合成保单号匹配。真实保单下载仍待内网验收（见 [内网验收交接清单](INTRANET_ACCEPTANCE_1.0.0.md)）。

### Matrix-Only 收尾、离线验收与内网交接（`已完成` · 内网验收 `待验收/阻塞`）

- 手动比对、手动跑批、定时触发和失败续跑使用同一核心矩阵文本客户端。终验读取已保存的后端矩阵，AI 建议保持只读。移除前端旧页图上传和逐页 AI 分支，页预审继续使用矢量文字与本地 OCR。
- 增补敏感字段脱敏、双侧保单号冲突拦截、按调用校验 `matrixRef` 及拒绝重复 JSON 键。各 API 进程集中 Token 刷新、并发、限流及熔断，比较与批量子进程经回环网关复用。鉴权、文本场景预算与响应契约纳入 `doctor.py diagnose --check ai`。
- 修复字符框与分层呈现、重叠与裁切检测、红色警示退化、调度启动失败误报、跑批持久化错误码及青云跨年筛选共六项遗留问题。补齐旧数据库设置字段，保留原有业务断言和 Fail-Closed 回归。
- 完整工作区离线验收记录为后端 343 项通过、1 项因缺少本地真实保单样本跳过，前端 59 项测试、类型检查和生产构建通过。浏览器确认金额差异及独立结果面板。断网 Rocky Linux 8 容器验证 RapidOCR、静态资源、SQLite、8011 健康检查、PDF 上传及持久化终验。
- 发布包版本 `1.0.0+5a0f05a5e338`，整包 SHA-256 为 `075dcf2da1c2d0a7bab49833fb61bf641155af0a62bf609458f965b3f56515e0`。保留端口 8011、初始审核员 `linbowen` 和既定内网数据源设置。
- 内网状态仍待执行，已交接青云、Oracle、MySQL、AI 基座、真实保单及跑批回归的命令、通过标准、取证和回滚条件。AI Studio 源码导入分支延续现有字体及样本排除范围；目标分支复跑后端 343 项通过、1 项真实样本跳过，前端 59 项测试、类型检查与生产构建通过（见 [内网验收交接清单](INTRANET_ACCEPTANCE_1.0.0.md)）。

### 差异侧边栏交互与 LLM 分诊失败记录（`已完成` · 模块：对比验证）

#### 比对未完成时侧边栏仍保留搜索与分类

- **改动**：`RealPdfDualViewer` 差异侧边栏在 OCR/比对未完成时仍展示「搜索差异」输入框与「全部 / 文本 / 表格 / 印章」分类；仅差异卡片列表延后到任务成功后再渲染。同步移除侧边栏「高亮差异」开关，双栏对照模式下画布高亮保持默认开启。
- **规范同步**：更新 [DESIGN.md](../DESIGN.md)、[PRODUCT.md](../PRODUCT.md)、`AGENTS.md` 及 `shouldShowSidebarDiffPanel` 注释/测试口径——该门控只约束具体差异卡片，不再整栏留白。

#### LLM 辅助分诊失败时写回 `errorCode` / `errorMessage`

- **根因**：`ModelSceneBatchLlmClient` 在 `ThreadPoolExecutor` 子线程内抛出 `ModelSceneError` 时，失败 trace 未回到主线程，导致任务 JSON 的 `llmAssist.aiCalls` / `aiObservability.calls` 为空，前端「AI 调用情况」看不出基座接口错误。
- **改动**：子线程无论成败都回传 `sub_traces`；`fallbackReason` 附带最多 200 字具体错误信息。新增 [backend/tests/test_llm_triage_failed_trace.py](../backend/tests/test_llm_triage_failed_trace.py)（2/2 通过）。

### 四核 PDF 比对两轮性能实测（`待验收/阻塞` · 30 秒目标未达标）

#### 验收口径

- 用户确认以打印商旧版 66 页、打印平台新版 68 页真实 PDF 为验收样本，预检由 PyMuPDF 与 PDFium 交叉核对页数并记录 SHA-256。Windows 工作站的后端与隔离工作进程受同一 Job Object 限制，使用 4 个 CPU、8 GiB 提交内存及独立同构 SQLite 库。
- 路径为 HTTP 上传 → 校验与落盘 → 入队 → 隔离进程执行解析、OCR/QR、匹配、结构与视觉检测 → 裁决 → 写库 → 轮询取得完整终态 JSON。客户端单调时钟覆盖整条 HTTP 链路，阶段耗时另行记录。外部模型未执行，浏览器渲染与生产代理、数据库环境待单独测量。

#### 第一轮保留改造

- `ocr_qr.py` 在 Windows 上为旧版 RapidOCR 的 ONNX Runtime 会话启用 CPU 内存池。`pdf_compare_store.py` 改用 Windows 原生工作集计数，恢复既有 2 GiB RSS 回收阈值。`backend/scripts/perf_e2e.py` 记录进程树、Job Object 成员、阶段耗时与完整结果。
- 初始三次耗时为 141.522、122.708、138.374 秒，优化后三次为 117.316、120.183、132.057 秒。均值由 134.201 降至 123.185 秒，下降 8.21%，加速 1.089 倍。49 批文字识别推理的独立剖析由 90.80 降至 39.32 秒。采样进程树峰值工作集由 1,288.0 升至 2,521.1 MiB，工作进程回收及重启计入实测。
- 13 个标注案例的精度和召回率前后均为 100%。扩展测试中 5 项失败在基线中已存在。专项对照的逐页 OCR 文本与二维码指纹一致，目标第 65 页的 OCR 文本块完整指纹有变化。真实样本中的原始证据存在波动，缺少全量人工真值。损坏 PDF、OCR/QR 失败、对齐不确定与超时的 Fail-Closed 用例通过。

#### 第二轮实验与回退

- 共享 OCR 内存池、共享池关闭线程自旋、仅识别会话保留内存池在全量剖析中均变慢。较小识别批次改变 30 页 OCR 文本指纹，因此排除。保持第一轮的模型、识别配置与资源阈值。
- `session.py`、`graphics.py` 与 `visual.py` 的零拷贝像素访问实验在 72、96、150、200 DPI 共核对 536 组等像素输出，转换累计耗时由 1.676 降至 0.902 秒，31 项对应回归通过。同期重跑第一轮代码得到 80.331、85.420、86.453 秒，候选为 89.203、97.706、97.759 秒。候选均值为 94.889 秒，较同期 84.068 秒慢 12.87%。倒序补测为候选 106.153 秒、第一轮 95.007 秒。实验文件已按第一轮快照回退，110 个源码哈希核对一致。
- 同期实验的 CPU 平均利用率为 73.8% / 71.5%，峰值工作集为 2,554.7 / 2,524.5 MiB，OCR、二维码与预匹配平均耗时为 64.516 / 74.536 秒。六次任务均返回 757 条最终差异及 98 条未检查区域。原始证据差异在冻结的第一轮代码重跑中也可复现。
- **当前状态**：30 秒端到端门槛未通过，真实样本全量识别与差异召回验收仍待人工真值，OCR 推理仍是主要耗时。原始 PDF、任务结果与本地实测留痕（`.data/perf_runs/验收报告.md`、`round2-before/report.json`、`round2-after/report.json`、`round2-order-after/report.json`、`round2-order-before/report.json`、`round2-audit.json`、`round2-probes/changes.patch`）仅保留在本地 Windows 工作区，未纳入 Git 仓库。

**来源** 提交 `97b938d`、`03dacd0`、`a62365b` · [内网验收交接清单](INTRANET_ACCEPTANCE_1.0.0.md)。

---

## 2026-12-09（周三）

### 功能迭代（`已完成` · 模块：对比验证 / 批量任务）

- 新增独立折叠的「JSON 对比结果」和「AI 调用情况」面板。后者展示实际执行、耗时、可用的 Token 数据及裁决时间线。传统 OCR 和确定性规则分别记录。
- 批量邮件支持可选附加后端完整源 JSON，默认关闭。开启后先展示附件摘要，校验 UTF-8 文件、批次标识和生成状态。缺失、生成失败或不匹配时阻断发送并写审计。

### PDF 引擎与部署（`已完成` · 模块：PDF 引擎 / 数据库）

- 排查 PyMuPDF 查表隐式 ONNX 布局推理、重复矢量扫描、视觉配准与 OCR/QR 开销。显式关闭查表布局推理，对 PDFium C 层调用加互斥，减少无效渲染与图像拷贝。
- 当日专项记录中，40 页合成样本从 31.43 秒降至 4.56 秒，70 页合成样本为 8.20 秒。专项记录为 65 项后端回归通过。真实 66/68 页样本、4 核 8 GiB 完整 HTTP 端到端口径见 12 月 10 日。
- 加固旧 CPU 上 PaddleOCR 的启动兼容路径及旧库增量迁移。Git 记录包含一次回退，应用树恢复到 12 月 8 日基线，保留数据库迁移栈及 OCR 兼容路径。

**来源** 提交 `252b871`、`806b2c5`、`8699fe5`、`d442749` · [AI 矩阵审计](ai-matrix-audit.md)。

---

## 2026-12-08（周二）

### 批量任务与离线交付（`已完成` · 模块：批量任务 / 离线交付）

- 新增青云对象存储与 MySQL 回传源配对模式，生成核心字段批量报告，支持间隔调度。审计对象存储超时、异常状态流转和续跑，并记录连接重试与状态恢复改进。
- 完善隔离比对进程预热、复用、主机并发预算与内存回收。离线 Linux 增补 RapidOCR 回退和安装检查，启动脚本提前载入环境并处理 OCR 运行库依赖。

### PDF 引擎与可观测性（`已完成` · 模块：PDF 引擎）

- 对文本对齐、矢量表格、OCR 缓存、QR 和视觉路径做阶段剖析与等价性回归。保留扫描页和不确定页面的升级审查，专项结果按样本与测试口径记录。
- 本地归档记载了手工与批量比对的脱敏 AI 请求响应追踪及预览环境调整。正式运行和验收范围随后由 12 月 10 日的 Matrix-Only 交接记录确认。

**来源** 提交 `8b71dd6`、`3cd9a4e` · [离线部署](DEPLOY_OFFLINE_LINUX.md)。

---

## 2026-12-07（周一）

### PDF 引擎与界面（`已完成` · Phase 5 压测 `规划中`）

- 落地 Engine v3.0 五层轻量化演进、原生 ROI 快速路径与需复核时的回退保护，保持结构检测和原始证据。专项提速为工程记录，真实长保单对拍及并发长稳属 Phase 5 待办。
- 统一「瑞智核芯 • 通用文档比对」、「双版文档对比」及基准、目标文档命名，保留电子保单和产品说明书策略。裁定 KPI 使用文档一致性状态。
- 双屏画布支持字符级定位和分层高亮，避免整页红底覆盖。加固大图差异复核、视觉配准、OCR 定位和长任务异步进度。

**来源** 提交 `cd3386b`、`9e8db58` · [Engine v3 实施计划](superpowers/plans/2026-12-07-insurance-pdf-diff-engine-v3-plan.md) · [工程路线图](../ROADMAP.md)。

---

## 2026-12-06（周日）

### 引擎审计与补强（`已完成` · 模块：PDF 引擎）

- 归档比对覆盖、算法、可信度、资源与能力分级五维只读评估，定位跨页降噪、关键数值、视觉覆盖、并发隔离和签章等短板。
- 收紧相邻页标签值配对与短整数归一化。补齐透明图像、印章、勾选框、矢量二维码及扫描表格覆盖。OCR/QR 检测失败时保留未检范围并升级复核。
- 记录单文档子进程、批量槽位隔离和 SM2/SM3 数学验签的实现。证书链信任与校准仍按各自证据确认。

**来源** 更新日志 `RM-20261206-01`、`RM-20261206-02` · [工程路线图](../ROADMAP.md)。

---

## 2026-12-05（周六）

### 规划登记（`规划中` · 模块：评测与架构）

- 登记五项后续工作：长文档提取与二维码候选区提速、退化表格逐行对齐、多节点外部队列、历史数据迁入 MySQL 验证、扫描 OCR 与国密签章能力演进。当天资料记录的是待办登记。

**来源** 更新日志 `RM-20261205-01` 至 `RM-20261205-05` · [工程路线图](../ROADMAP.md)。

---

## 2026-12-04（周五）

### 批量任务与离线交付（`已完成` · 模块：批量任务 / 离线交付）

- 交付字段级比对准确性修复、青云与 Oracle 批量配对，以及复用现有数据库与本地配置的离线重部署工具。
- 离线包复验记录覆盖解包、安装、自检与启动，12 月 4 日复验止于 OCR 推理冒烟前。

**来源** 提交 `dd82249` · [离线验证报告](OFFLINE_VERIFICATION_REPORT.md)。

---

## 2026-12-03（周四）

### PDF 引擎与工作台（`已完成` · 模块：产品说明书 / 双版比对）

- Track B1 落地文档策略层、数据结构演进和 A3 等价验证。Track B2 新增产品说明书矩阵和批量 AI 的确定性护栏。Track B3 补齐双模式工作台、通用归档与审计缺陷修复，记录浏览器端到端走查。
- 完善章节对齐、跨页逻辑表及勾选状态比对，修复核心字段精度和双端规则对齐。
- 在无网 Linux 容器完成离线包解包、安装、启动与自检。

**来源** 提交 `3bf16cd`、`fd2d91c`、`62700f0`、`d43c3d7` · [B1 等价验证](../B1_PARITY_AND_REGRESSION_REPORT.md) · [B2 回归](../B2_TEST_AND_REGRESSION_REPORT.md) · [B3 独立审计](../TRACK_B_AUDIT_AND_E2E_REPORT.md) · [离线验证报告](OFFLINE_VERIFICATION_REPORT.md)。

---

## 2026-12-02（周三）

### 引擎可靠性与回归（`已完成` · 模块：PDF 引擎）

- 落地 P0 可靠性升级，完成 A1 与 A2 基线和验收归档。A3 增加全局文段回流、跨页逻辑表与配套测试。
- 将提示词移出代码，修正 PDF 核对器边界，并更新评测和工作台日志。

**来源** 提交 `f56de03`、`42d5268`、`f867e04`、`6af5110`、`b37f79d` · [A1 回归](../A1_TEST_AND_REGRESSION_REPORT.md) · [A2 只读复核](../A2_READONLY_AUDIT_REPORT.md) · [A3 回归](../A3_TEST_AND_REGRESSION_REPORT.md)。

---

## 2026-12-01（周二）

### 工作台与工程归档（`已完成` · 模块：对比验证 / 评测与架构）

- 提交三栏对比工作台与 PDF 画布交互改进，修复同步 PDF 比对长期占用 SQLite 写锁导致登录受阻的问题，收口画布和页码交互。
- 建设标准化评测语料和架构演进文档。项目开发日志改为本地保留。

**来源** 提交 `861fd69`、`bbd431d`、`85d44da` · [工程路线图](../ROADMAP.md)。

---

## 2026-11-30（周一）

### 界面与交互

- **对比验证（`/`）升级为三栏语义对比工作台**（`已完成` · 模块：对比验证）
  - 概述：在不破坏后端 API 契约、`X-Admin-Token`、`audit_logs`、画布缩放公式与上传文件遮罩的前提下，将原「双屏 PDF + 下方逐页检查器」重构为「左基准 PDF | 中候选 PDF | 右差异清单」三栏语义工作台；工作态移除顶部扇形卡，全页贯彻单一主操作原则，并同步更新 `DESIGN.md`。
  - 具体改动：
    - 页头改为无外框单行：左侧源云明体「双版电子保单核验」+ 实时裁定 / 终验引擎徽标与合同号；右侧未核对时仅「全部页核对」为纯蓝主按钮，「本页核对」为次级；核对完成后两者降为 `.wb-btn-secondary`，「归档至验收台账」升为唯一主按钮；删除页内重复核对按钮。
    - `ThreeWayUploadPanel.tsx` 双态自适应：未上传 / 单边展开直角双栏拖拽区（保留 `h-2` 进度条与绝对定位 `<input type="file">`）；双版就绪自动收拢为紧凑文件条（文件名 / 页数 / 大小，页数差居中警示），可随时「更换 / 展开上传区」。
    - 4 格 KPI 摘要带：最终裁定（副标「全页版式/内容裁定」）、全页差异统计（可滚动至工作台）、核心字段一致率（副标「核心字段口径」，可滚动至矩阵）、终验引擎与耗时（`Xm Ys` 中性降权）。
    - `RealPdfDualViewer.tsx` 重写为三栏工作台（`.wb-bench`：`1fr | 22px | 1fr | 22px | 340px`，`<1024px` 自动折叠）：顶栏 `GlassRadioGroup`（双屏并排 | 热力叠加）、页码步进与上一/下一差异页、独立「同步缩放 / 同步滚动」开关；左右栏独立缩放工具条与聚焦态边框；右栏 340px 差异清单含搜索、分类快筛、全局「高亮差异」开关、Old/New 上下对照 Diff 卡片、行内 `QuickExemptControl`，以及 BBox ↔ 卡片双向定位脉冲。
    - 核心字段对照矩阵保留归档前勾选、行点击定位画布、行内快捷豁免与 `GlassRadioGroup` 快筛；底部终端审计条回显最近操作并以次级玻璃按钮打开既有 `z-50` `AuditLogsModal`。
    - 完整保留：单边 `local_ocr_preview`、热力叠加、快捷豁免、操作审计、画布 `(compact ? 1.15 : 1.35) * (zoom / 100)` 与 `ContractViewer` `transform: scale(...)` 契约；`PageElementsInspector` 组件文件保留（导出 `AiPageAuditState`），工作态不再挂载；主模块严格 `border-radius: 0` + L 型建筑刻度，禁止编号英文装饰眉标。
  - 涉及路径：`src/App.tsx`, `src/components/RealPdfDualViewer.tsx`, `src/components/ThreeWayUploadPanel.tsx`, `src/index.css`, `DESIGN.md`

### 缺陷修复

- **对比验证 PDF 画布并发 `render()` 冲突修复**（`已完成` · 模块：对比验证 / PDF 画布）
  - 概述：修复翻页、缩放或组件重绘时，同一张 HTMLCanvas 上多次叠加 `pdf.js page.render()` 抛出 `Cannot use the same canvas during multiple render() operations` 的问题；缩放与画布尺寸公式保持不变。
  - 具体改动：
    - `pdfBrowser.ts` 的 `renderPdfPageToCanvas` 按 canvas 串行：新绘制先取消上一笔 `RenderTask`，等其释放 `#canvasInUse` 后再调用下一次 `render()`；支持可选 `AbortSignal`，并导出 `isPdfRenderCancelled` 识别取消态。
    - `RealPdfDualViewer.tsx` 的 `PdfCanvasView` 在 effect 清理时通过 `AbortController` 取消进行中的绘制，被取消的渲染不再写入错误态。
  - 涉及路径：`src/utils/pdfBrowser.ts`, `src/components/RealPdfDualViewer.tsx`

**来源** 历史归档 · 更新日志 `RM-20261130-01` · 后续提交 `861fd69`。

---

## 2026-11-29（周日）

### 界面与交互

- **全站统一三段式单行顶栏、导航字体强化与账号姓名映射**（`已完成` · 模块：工作台壳层 / 导航与身份）
  - 概述：将原先独立占位的品牌大标题移入固定顶栏左列，与 5 项主导航和右侧工号芯片合并为单一水平顶栏，提升首屏空间利用率与导航层级识别度，并完善工号姓名展示。
  - 具体改动：
    - `App.tsx`、`DirectoryPrimitives.tsx`、`src/index.css` 新增 `.wb-topbar` 固定顶栏（`fixed top-0 inset-x-0 z-40`、`max-w-[1440px]`）：桌面端（`≥ 1024px`）采用 `grid-cols-[1fr_auto_1fr] items-center h-16`，左列紧凑品牌锁区 `.wb-topbar-brand`（Logo 视觉高约 `26px` + `16px` 竖线 + 汇文明朝体 `18px` 不换行，点击返回 `/`），中列保持方案 01 悬空发丝轨道与蓝光游标，右列常驻 `OperatorIdentityBar`（`embedded` 模式、`h-10`）；静息态完全透明、向下滚动超 `24px` 平滑切换轻透磨砂玻璃底；`< 1024px` 自动折为紧凑两行（上行品牌+工号、下行 5 列等分导航）确保 `390px` 零裁切；正文顶部移除独立品牌行并将 `<main>` 上内边距收紧为 `pt-28 lg:pt-24`。
    - 顶部主导航 `.wb-nav-tab` 升级为源云明体（`--font-serif`）`16px / 500`（激活态 `600`）+ `0.06em` 字距、高 `44px`，与无衬线正文及按钮形成清晰视觉区分。
    - `OperatorIdentityBar.tsx` 新增工号姓名映射（`17018690 → Lyn`），登录后工号下方直接展示对应姓名。
  - 涉及路径：`src/App.tsx`, `src/components/DirectoryPrimitives.tsx`, `src/components/OperatorIdentityBar.tsx`, `src/index.css`, `DESIGN.md`

- **验收台账（`/verification-records`）系统级 UI/UX 重构**（`已完成` · 模块：验收台账 / 质量分析）
  - 概述：在不改变后端 API 契约、权限校验与 `/analytics`、`/contracts` 路由兼容的前提下，全面重构验收台账 4 大模块，消除多组准星框扎堆与 0% 进度条误导显示，并统一次级玻璃按钮体系。
  - 具体改动：
    - `AcceptanceAnalyticsSection.tsx` 与 `VerificationRecordsPanel.tsx` 将「操作审计」「前往批量任务」「展开/收起深度分析」统一更换为微倒角高通透次级玻璃按钮 `.wb-btn-secondary`（展开态新增 `.wb-btn-secondary.is-active` 轻品牌蓝激活态 + `180deg` Chevron），并清理验收台账页所有大小标题前置图标符号。
    - 4 格 KPI 摘要带新增激活态顶部 `2px` 品牌蓝联动指示条（`.wb-kpi-cell.is-active`），第 4 格取消嵌套白底小盒改用 `1px` 竖向发丝线并排呈现「严重 / 轻微」数值；修复双轨 `0%` 进度条误导性蓝色短块，严格渲染纯空轨道；深度分析区接入 `.wb-collapse-panel` CSS Grid 平滑展开。
    - 主工作区重构为「方案 03 主视图准星切换（核验明细 | 归档文件）+ 轻量 `.wb-seg` 回收站开关 + 单行搜索与 4 枚带前缀标签玻璃下拉框（`.wb-filter-select-wrap`：来源 / 风险等级 / 核验结论 / 终验引擎）+ 动态重置筛选按钮」；明细列表升级为 `.wb-ledger-grid-row` CSS Grid 6 列严格对齐，表头内置全选/半选复选框与「导出图文 ZIP / 导出离线 HTML」，保留 `local_ocr_preview` 警告、行内平滑展开 `历史(N)`、软删除/恢复及 `z-50` 详情弹窗与 `z-[60]` 灯箱。
  - 涉及路径：`src/components/VerificationRecordsPanel.tsx`, `src/components/AcceptanceAnalyticsSection.tsx`, `src/index.css`, `DESIGN.md`

- **系统设置（`/settings`）系统级 UI/UX 重构**（`已完成` · 模块：系统设置）
  - 概述：在严守安全底线（不暴露服务端环境变量密钥、不提供本地原件 TTL 清理）与后端契约不变的前提下，重构系统设置 4 大分区与全局脏状态保存交互。
  - 具体改动：
    - `WorkbenchSettingsPanel.tsx` 与 `src/index.css` 新增底部常驻直角切割玻璃脏状态保存条（`.wb-settings-savebar`，实时对比服务端快照统计变更项、提供「放弃更改」一键还原与 `Ctrl+S / ⌘+S` 快捷保存）。
    - 「默认关注字段」重构为 2×2 发丝线语义网格（基础单证 / 人名与证件 / 险种与保费 / 银行与受益人）+ 纯文本搜索 + 快捷预设与至少保留 1 项保护；新增严格无对勾符号的 `.wb-field-chip`（已选实线蓝框浅蓝底、未选虚线透明底）。
    - 「批量任务」精简为定时开关联动与下次自动触发时刻预览；「容差与忽略白名单」改为已生效规则前置 + 按需展开新增表单 + 两步确认防误删；「告警与推送」增加关闭态视觉降噪、`.wb-input-with-action` SMTP 密码明暗文显隐、「待配对积压阈值」与「值班收件人」同行水平并排、邮箱校验标签及 `.wb-collapse-inner` 安全留白防裁切。
  - 涉及路径：`src/components/WorkbenchSettingsPanel.tsx`, `src/index.css`, `DESIGN.md`

**来源** 历史归档 · 提交 `084e0c8`。

---

## 2026-11-28（周六）

### 界面与交互

- **全站建筑级切割玻璃（Cut-Glass）、三层光学景深网格与纵向舒展工作台重构**（`已完成` · 模块：全局设计系统 / 对比验证 / 批量任务）
  - 概述：确立「建筑级高通透切割玻璃 × 严格直角主模块 × 局部微倒角控件」视觉体系，引入三层光学景深虚实网格衬底，并完成对比验证主页面与批量任务页面的系统级重构，全站清除编号大写英文装饰眉标并同步更新 `DESIGN.md`。
  - 具体改动：
    - `src/index.css` 与 `DirectoryPrimitives.tsx` 新增 `OpticalDepthBackdrop` 三层光学景深折射衬底（冷白柔光底 + 2 处弥散蓝光斑 + `2%` 噪点 + `80px` 清晰焦点十字准星网格 + `blur(3.2px)` 失焦散景网格）；所有主模块强制 `border-radius: 0` + `135deg` 高通透切割玻璃 + 四角 `8×8px` `1px` 品牌蓝 L 型建筑刻度线，仅局部按钮/输入框/徽章/浮层保留 `2px–4px` 微倒角。
    - 顶部主导航升级为方案 01 无外框悬空发丝轨道 + Uiverse `june7011/kind-donkey-56`（MIT）纯蓝弹性光束游标；`GlassRadioGroup` 升级为方案 03 无外框四角 `7×7px` 纯蓝准星聚焦框并支持垂直轨道（`orientation="vertical"`）；新增无底框下划线右滑箭头 `CtaArrowButton`（Uiverse `alexmaracinaru/empty-moose-12` MIT）。
    - 对比验证主页面（`/`）重构为纵向 5 大模块（无外框实时结论页头、单层发丝双栏上传面板、4 格核验遥测摘要带、带垂直页码索引轨的双屏 PDF 画布、独立直角逐页要素检查器与 4 列核心字段矩阵及底部 `Geist Mono` 终端审计条）；批量任务页（`/batch-jobs`）重构为 4 大直角模块并明确「源 PDF 原位只读、结果写入青云 `pdf-verify/`」契约提示。
  - 涉及路径：`DESIGN.md`, `src/index.css`, `src/App.tsx`, `src/components/DirectoryPrimitives.tsx`, `src/components/CtaArrowButton.tsx`, `src/components/GlassRadioGroup.tsx`, `src/components/ThreeWayUploadPanel.tsx`, `src/components/RealPdfDualViewer.tsx`, `src/components/PageElementsInspector.tsx`, `src/components/BatchJobsPanel.tsx`, `src/components/StudioAnalytics.tsx`, `src/components/LoginPage.tsx`, `src/components/MethodologyGuide.tsx`, `src/components/AuditLogsModal.tsx`

### 规划中

- **多险种回归基线库与模板版本对比**（`规划中` · 模块：验收台账）
  - 概述：规划按险种模板维度沉淀历史回归基线，支持新旧模板迭代前后的差异回归率横向对照。
  - 具体改动：
    - 按险种与模板号聚合近 30 天回归通过率与高频退化字段。
    - 支持导出版本发布前签核报告并关联历史复测轮次。
  - 涉及路径：`/analytics`, `backend/app/services/analytics.py`

**来源** 历史归档 · 提交 `8e34056`。

---

## 2026-11-27（周五）

### 功能迭代

- **登录与账号身份精简及系统设置「告警与推送」平滑折叠交互**（`已完成` · 模块：登录门禁 / 系统设置）
  - 概述：删除登录页与顶栏账号菜单中的「复核人姓名」及选填工号输入项，保持后端会话认证契约不变；同时为系统设置「告警与推送」区块增加默认展开的平滑折叠能力。
  - 具体改动：
    - `LoginPage.tsx` 仅保留「工号」与「密码」双字段及统一认证入口；`OperatorIdentityBar.tsx` 移除姓名/工号编辑框，保留当前工号角色展示、访问口令配置与退出登录；`api.ts` 与 `App.tsx` 清理默认复核人姓名冗余依赖。
    - `WorkbenchSettingsPanel.tsx` 与 `src/index.css` 新增 `.wb-collapse-panel`（CSS Grid `0fr -> 1fr` 过渡并兼容 `prefers-reduced-motion`），点击「告警与推送」页头按钮可平滑收起/展开，收起态保留 `Bell` 玻璃图标、说明及自动告警状态、收件人数、最近发送结果徽章。
    - `RoadmapPanel.tsx` 与 `roadmap.py` 支持服务端持久化记录与前端内置里程碑种子按 ID 自动合并补齐，确保新增交付日志无需等待手工录库即可实时呈现。
  - 涉及路径：`src/components/LoginPage.tsx`, `src/components/OperatorIdentityBar.tsx`, `src/utils/api.ts`, `src/App.tsx`, `src/components/WorkbenchSettingsPanel.tsx`, `src/components/RoadmapPanel.tsx`, `backend/app/services/roadmap.py`

### 架构调整

- **切换默认主数据库至 MySQL 并落地独立子进程池（ProcessPoolExecutor）批量隔离架构**（`已完成` · 模块：数据库底座 / 批量任务）
  - 概述：按架构升级决策将系统默认主库全面切换至 MySQL 8.0+（`utf8mb4`），并将批量单合同核验由进程内线程池迁移至 `ProcessPoolExecutor` 独立子进程池，补齐单合同卡死硬终止、子进程内存定额回收与历史数据迁移工具。
  - 具体改动：
    - `backend/app/core/config.py`、`.env.example`、`deploy/env.example`、`deploy/docker-compose.yml`（由 PostgreSQL 替换为 `mysql:8.0` 并挂载 `docs/mysql-schema.sql`）、`deploy/Dockerfile.backend`、`start.ps1`、`start.sh`、`scripts/doctor.py` 统一将 `mysql+pymysql` 设为默认主库，并将 `pymysql` 与 `cryptography` 纳入核心依赖。
    - `backend/app/main.py` 新增 `_ensure_mysql_database_exists()` 启动自动建库（`utf8mb4_unicode_ci`）及 MySQL 连接池参数（`pool_pre_ping=True`、`pool_size=10`、`max_overflow=20`、`pool_recycle=1800`）。
    - 新增 `scripts/migrate_sqlite_to_mysql.py`：支持 `--dry-run` 预览与十二张核心业务表外键安全顺序幂等 `merge` 迁入 MySQL。
    - 新增 `backend/app/services/batch_worker.py` 与 `DiskS3Storage`，重构 `batch_runner.py`：默认采用 `ProcessPoolExecutor`（`spawn` 上下文，`max_tasks_per_child=8` 自动回收 PyMuPDF/OpenCV/OCR 内存池，子进程紧凑连接池防连接风暴）；单合同超过 `BATCH_ITEM_TIMEOUT_SECONDS` 时直接 `proc.kill()` 强杀卡死子进程、将 `work/` 归档至 `failed/`、无损重排同池未超时合同并重建进程池继续完成剩余批次；MySQL 下叠加 `GET_LOCK` 跨实例分布式触发互斥锁。
  - 涉及路径：`backend/app/core/config.py`, `backend/app/main.py`, `backend/app/services/batch_worker.py`, `backend/app/services/batch_runner.py`, `backend/app/services/s3_client.py`, `scripts/migrate_sqlite_to_mysql.py`, `deploy/docker-compose.yml`, `.env.example`, `start.ps1`, `start.sh`, `scripts/doctor.py`

### 比对引擎

- **PDF 对比引擎与多合同并发跑批深度审计及全链路修复**（`已完成` · 模块：PDF 引擎 / 批量任务）
  - 概述：基于 `oldContracts/` 真实 60–128 页保险合同完成端到端实测与代码级审计，针对已证实的误报、漏报、性能退化与并发锁缺陷逐一修复并通过 120+ 项自动化回归验证。
  - 具体改动：
    - **零宽细线误报清零**：修复 `graphics.py` 对 0 宽/0 高水平垂直矢量细线（hairline）IoU 计算恒为 0 的缺陷，12 页真实保单重存误报由 `174` 条降至 `0` 条。
    - **图文混排三层漏报修复**：修复 `extract.py` 原生字数 `>=120` 即跳过大面积未覆盖图片页混合 OCR 的门控缺陷；升级 `graphics.py` 嵌入图为 `128×128` 缩略图 + `8×8` 分块峰值差校验；在 `visual.py` 增加同尺寸未位移页 `9×9` 高斯局部高对比度残差检测，精准检出大白页嵌入扫描图内的局部金额篡改（`100,000 -> 500,000`）。
    - **表格对齐与跨页续表屏蔽加固**：修复 `tables.py` 单列改名即退化为整列位置硬比的问题，并在跨页续表中完整收集所有续表页坐标框供视觉残差屏蔽。
    - **大幅性能优化**：`engine.py` 新增多页同字节快检路径（60 页合同耗时 `57.87s -> 0.49s`）；`session.py` 新增同 `xref` 嵌入图像解码缓存（消除 128 页合同 2,224 次重复解码）与 `200 DPI -> 96 DPI` 渲染缓存降采样复用；`visual.py` 像素一致页跳过 ORB+ECC 配准（12 页视觉耗时 `17.25s -> 0.14s`）。
    - **批量全链路可靠性修复**：`batch_pipeline.py` 在耗时计算前立即提交事务并补齐锁重试；`batch_verify.py` 修复双侧未载明可选核心字段（如 `PrtNo`）误判 `BOTH_DIFF` 导致真实合同自身比对 60% 误败的问题；`s3_client.py` 自动排除嵌套在新件前缀下的旧件子前缀（`pdf/old/`）；补齐运行中取消实时查库与 `work/` 文件回滚、同前缀 `409` 防重入、明细与台账差异计数去重对齐，以及服务重启 `pdf_compare_tasks` 孤儿任务回收。
  - 涉及路径：`backend/app/services/pdf_compare/session.py`, `backend/app/services/pdf_compare/extract.py`, `backend/app/services/pdf_compare/graphics.py`, `backend/app/services/pdf_compare/tables.py`, `backend/app/services/pdf_compare/visual.py`, `backend/app/services/pdf_compare/fusion.py`, `backend/app/services/pdf_compare/engine.py`, `backend/app/services/batch_pipeline.py`, `backend/app/services/batch_verify.py`, `backend/app/services/batch_audit.py`, `backend/app/services/pdf_compare_store.py`, `backend/tests/test_pdf_compare_and_batch_reliability.py`, `PDF_COMPARISON_ARCHITECTURE_REASSESSMENT.md`, `docs/architecture.md`

### 界面与交互

- **全局高通透玻璃拟态（Glassmorphism）视觉升级与水平滑块单选组件全站统一**（`已完成` · 模块：全局设计系统 / 全部前端页面）
  - 概述：基于 `DESIGN.md` 冷白纯蓝与六字体规范完成全站高通透玻璃拟态重构，并将基于 Uiverse `june7011/kind-donkey-56`（MIT）适配的高通透水平滑块单选组件 `GlassRadioGroup` 扩展至全站所有单选筛选与视图切换场景。
  - 具体改动：
    - 大幅降低 `src/index.css` 四级玻璃表面不透明度（主面板 `0.36->0.22`、子卡片/KPI `0.30->0.18`、凹陷玻璃井 `0.24->0.14`、玻璃按钮 `0.42->0.24`、悬浮顶栏 `0.44->0.28`、弹窗 `0.72->0.58`、登录卡 `0.34->0.20`、输入框 `0.34`、首屏扇形卡 `0.44->0.26`），增强 `80px` 品牌蓝网格（`11.5%` / `0.28` 蒙版）透景感，清理各业务组件高不透明实色底块并补齐 `@supports not (backdrop-filter)` 优雅降级。
    - 新增并完善 `src/components/GlassRadioGroup.tsx`（保留原生 `<input type="radio">` 键盘可访问性、`ResizeObserver` 动态项宽对齐、底部 `2px` 品牌蓝发光 `.wb-glider` 及 `cubic-bezier(0.22, 1.08, 0.36, 1)` 无邻格越界过渡，支持 `disabled`、`fullWidth`、`tall`、`numeric`）。
    - 全站接入验收台账（7 处）、批量任务、双屏比对工具栏与页码筛选、逐页要素检查器、快速白名单豁免、操作审计弹窗、系统设置与更新日志；同步更新 `DESIGN.md`。
  - 涉及路径：`DESIGN.md`, `src/index.css`, `src/components/GlassRadioGroup.tsx`, `src/components/DirectoryPrimitives.tsx`, `src/components/VerificationRecordsPanel.tsx`, `src/components/AcceptanceAnalyticsSection.tsx`, `src/components/BatchJobsPanel.tsx`, `src/components/RealPdfDualViewer.tsx`, `src/components/PageElementsInspector.tsx`, `src/components/QuickExemptControl.tsx`, `src/components/AuditLogsModal.tsx`, `src/components/WorkbenchSettingsPanel.tsx`, `src/components/MethodologyGuide.tsx`, `src/components/RoadmapPanel.tsx`

- **批量任务执行底座状态透出与更新日志「后续待办提醒」切换**（`已完成` · 模块：批量任务 / 更新日志）
  - 概述：同步更新前后端健康检查与页面展示，让运维与质检人员直观查看当前主数据库类型、子进程隔离并发配置，并在工作台随时查阅后续待办风险提醒。
  - 具体改动：
    - `/api/v1/health` 与 `/api/v1/batch/health` 暴露 `databaseDialect`、`workerMode`、`concurrency`、`itemTimeoutSeconds`、`maxTasksPerChild`。
    - `BatchJobsPanel.tsx` 在调度与执行底座栏新增 `主库 · MySQL` 与 `独立子进程池 · N 并发 · Ts 超时隔离` 状态徽章。
    - `RoadmapPanel.tsx`、`RoadmapFileTree.tsx`、`roadmap.py` 与 `roadmapSeed.ts` 修复增量种子幂等补齐逻辑，并新增 `已交付变更 | 后续待办提醒` 分段切换，同步更新 `DESIGN.md`。
  - 涉及路径：`src/components/BatchJobsPanel.tsx`, `src/types/batch.ts`, `src/components/RoadmapPanel.tsx`, `src/components/RoadmapFileTree.tsx`, `src/data/roadmapSeed.ts`, `backend/app/services/roadmap.py`, `backend/app/api/v1/batch.py`, `backend/app/api/v1/health.py`, `DESIGN.md`

### 提交补记

- 将跑批源 PDF 保持为只读输入，核验结果写入独立归档路径，整理调度说明。提交 `0f1d647`。

**来源** 历史归档 · 提交 `e3baf46`、`7b4e4da`、`0f1d647`。

---

## 2026-11-26（周四）

### 界面与交互

- **参考 Kobra Systems 与 Nucleo Glass 完成全站审美升级与 UI/UX 优化**（`已完成` · 模块：全局设计系统 / 全部前端页面）
  - 概述：在不改变既有业务逻辑、API 契约及冷白纯蓝六字体体系的前提下，重构全局四级光学玻璃层次、磨砂玻璃图标原语、字号行高与空间留白，覆盖全站所有页面、弹窗与移动端响应式断点。
  - 具体改动：
    - 升级 `src/index.css` 四级校准磨砂表面、发丝外环、顶部 `1px` 镜面内高光与多段漫反射阴影；新增 `GlassIconBadge`（`.wb-glass-icon`）四层光学图标容器。
    - 清零全站活跃组件 `< 12px` 极小字号，正文放大至 `15.5px / 1.72`，元信息 `13.5px / 1.62`，主内容柱扩至 `1220px`，下拉框统一自定义垂直居中箭头，修复 SPA 切页回顶与 `ScrollReveal` 超高面板显隐。
    - 完成登录页、上传面板、双屏预览与逐页要素检查器、核心字段矩阵、快捷白名单浮层、批量任务、验收台账与深度分析、系统设置、操作审计弹窗、实施指南及更新日志全量视觉对齐并完整记录至 `DESIGN.md`。
  - 涉及路径：`DESIGN.md`, `src/index.css`, `src/App.tsx`, `src/components/DirectoryPrimitives.tsx`, `src/components/OperatorIdentityBar.tsx`, `src/components/LoginPage.tsx`, `src/components/ThreeWayUploadPanel.tsx`, `src/components/RealPdfDualViewer.tsx`, `src/components/PageElementsInspector.tsx`, `src/components/QuickExemptControl.tsx`, `src/components/VerificationRecordsPanel.tsx`, `src/components/AcceptanceAnalyticsSection.tsx`, `src/components/BatchJobsPanel.tsx`, `src/components/WorkbenchSettingsPanel.tsx`, `src/components/AuditLogsModal.tsx`, `src/components/MethodologyGuide.tsx`, `src/components/RoadmapPanel.tsx`

### 功能迭代

- **合同文件并入验收台账并收敛主导航**（`已完成` · 模块：验收台账 / 工作台壳层）
  - 概述：下线独立「合同文件」页，将归档 PDF 溯源并入验收台账主工作区；`/contracts` 兼容重定向至台账「归档文件」视图。
  - 具体改动：
    - 台账新增 `核验明细 | 归档文件` 分段；核验明细行内展示双端文件摘要；归档文件为宽表并共用详情抽屉。
    - 主导航移除「合同文件」；扇形卡「保单合同」改跳归档文件，「上传」改跳对比验证上传区。
  - 涉及路径：`src/components/VerificationRecordsPanel.tsx`, `src/App.tsx`, `src/workbenchRoutes.ts`, `PRODUCT.md`

- **P1/P2/P3 值班告警邮件分级推送落地**（`已完成` · 模块：批量任务 / 值班告警）
  - 概述：按已批准方案实现恢复通知、WAITING_PAIR 超阈、任务中断与终验失败等分级邮件，并写入审计与设置项。
  - 具体改动：
    - P1 恢复通知、P2 `WAITING_PAIR` 达到阈值 10 与 `INTERRUPTED`、P3 `lastResult`/终验失败联动 `ALERT_EMAIL`。
    - `workbench_settings` 与审计日志贯通告警事件；补齐邮件相关单测。
  - 涉及路径：`backend/app/services/alert_notify.py`, `backend/app/services/workbench_settings.py`, `backend/app/services/batch_audit.py`, `backend/tests/test_alert_email.py`

### 比对引擎

- **AI Base model_scene 调用链加固**（`已完成` · 模块：AI 终验 / 视觉识别）
  - 概述：在正式配置密钥前先修调用契约：域名校验、正文裁剪、图片参数与失败重试，避免空参泄漏与误触未配置场景。
  - 具体改动：
    - `configured()` 校验域名与凭证；文章正文裁剪；`IMAGE_PARAM` 空值兜底为 `pageImage`。
    - vision / semantic / final_verify 路径统一重试与内容组装；补齐 model_scene 单测。
  - 涉及路径：`backend/app/services/model_scene.py`, `backend/app/services/vision.py`, `backend/app/services/final_verify.py`, `backend/app/services/pdf_compare/semantic.py`, `backend/tests/test_model_scene.py`

- **批量任务差异自动归因与厂商整改单导出**（`进行中` · 模块：批量任务）
  - 概述：正在将高频缺陷字段与模板定位规则联动，自动按外采模板归类生成限期整改清单。
  - 具体改动：
    - 聚合批量跑批中的同源版式错位与 XPath 映射缺陷。
    - 一键打包带坐标截图的供应商定责清单。
  - 涉及路径：`/batch-jobs`, `backend/app/services/batch_pipeline.py`

### 架构调整

- **青云对象存储路径、健康探测与入口脚本加固**（`已完成` · 模块：批量任务 / 运维入口）
  - 概述：新合同根目录改为 `pdf/`，兼容旧本地 `/tmp/pdf` 扁平扫描；补齐 endpoint 与缺配字段探测；启动脚本自动回收占用的 8001。
  - 具体改动：
    - `s3_layout` / `config` 切换至 `pdf/`，保留 `/tmp/pdf` 旧件扫描；endpoint 规范化为 `https`。
    - health / doctor 暴露 `s3_config_gaps`（如缺 `S3_BUCKET`）；`start.ps1` / `start.sh` / `start.bat` 先释放占用端口再拉起。
  - 涉及路径：`backend/app/services/s3_layout.py`, `backend/app/services/s3_client.py`, `backend/app/core/config.py`, `backend/app/api/v1/batch.py`, `scripts/doctor.py`, `start.ps1`, `start.sh`, `start.bat`

- **批量核对全链路加固与文档/Schema 对齐**（`已完成` · 模块：批量任务）
  - 概述：全面审查批量扫描→配对→比对→台账→告警衔接，修复取消/续跑/异步与看板口径问题，并补齐生产 DDL 缺口。
  - 具体改动：
    - 前端跑批/续跑支持 `async`；取消在开跑前与下载后中止未完成合同；续跑优先沿用任务旧件来源快照，并支持「含跳过项」。
    - 验收看板「待续跑」排除 `CANCELLED`，新增 `cancelledJobs`；`GET /batch/jobs/{id}` 返回 items；health 校验本地旧合同目录。
    - 批量页定时改为只读并跳转设置；异常合同筛选走服务端 `issuesOnly`；报告链接改用 `apiUrl`。
    - `docs/mysql-schema.sql` 补齐 `roadmap_entries`；更新 `batch-s3-layout.md` 双端旧件约定。
  - 涉及路径：`backend/app/services/batch_runner.py`, `backend/app/services/batch_pipeline.py`, `backend/app/api/v1/batch.py`, `backend/app/services/analytics.py`, `src/components/BatchJobsPanel.tsx`, `docs/mysql-schema.sql`, `docs/batch-s3-layout.md`

### 工作台与术语

- **登录壁纸、导航层级与对象存储对外文案收敛**（`已完成` · 模块：登录门禁 / 工作台壳层）
  - 概述：更换登录壁纸并居中标题；主导航下移并加大字号；用户可见文案退役「S3」，统一为「青云对象存储」（环境变量键名保留）。
  - 具体改动：
    - 更新 `RUI_wallpaper.jpg`；登录卡标题居中、去除返回、直立 or 分隔并上调一级字号。
    - 顶栏导航下移与字号加大；设置/台账/文档/路线图种子中对外「S3」改写为对象存储表述。
  - 涉及路径：`src/components/LoginPage.tsx`, `src/App.tsx`, `public/assets/RUI_wallpaper.jpg`, `DESIGN.md`, `PRODUCT.md`, `src/components/WorkbenchSettingsPanel.tsx`

- **术语收敛为「打印服务商」并精修更新日志字体**（`已完成` · 模块：比对工作台 / 更新日志）
  - 概述：全站将「打印服务提供商」统一为「打印服务商」，并同步修正后端遗留「旧平台/新平台」对外文案；更新日志日期改衬线、相对时间改无衬线正体并略增间距。
  - 具体改动：
    - UI、API 备注、文档、roadmap 种子与导出报告统一术语。
    - `.wb-filetree-date` 使用 `--font-serif-en`，`.wb-filetree-relative-date` 使用 `--font-sans` 正体，间距调至 `0.875rem`。
  - 涉及路径：`src/index.css`, `DESIGN.md`, `PRODUCT.md`, `src/utils/pdfReconciler.ts`, `backend/app/services/batch_verify.py`, `src/components/RoadmapFileTree.tsx`

**来源** 历史归档 · 提交 `db8a0f7`、`fed9b84`、`012715f`（PPf-modify 合入以 11 月 25 日提交为准）。

---

## 2026-11-25（周三）

### 功能迭代

- **合并偏差清单与验收看板为统一「验收台账」**（`已完成` · 模块：验收台账）
  - 概述：按方案 A 合并原「偏差清单」与「验收看板」为单一「验收台账」视图（`/verification-records`），主导航收敛为 7 项并保留 `/analytics` 兼容别名。
  - 具体改动：
    - 顶栏统一「最新合同口径（去重）/ 全部流水」与「近 7 天 / 近 30 天 / 全部」联动驱动上方统计与下方台账明细。
    - 保留 4 张放行 KPI 卡、双轨健康摘要条与可折叠深度分析区（双轨 4 格风险矩阵、终验引擎占比、Top 8 高频缺陷分轨排行、每日双轨通过率趋势、`batch_jobs` 配对汇总）。
    - 完整保留归档抽屉、回收站、多轮复测对比、缺陷截图灯箱、快捷白名单豁免及图文 ZIP / 离线 HTML 批量导出。
  - 涉及路径：`/verification-records`, `src/components/VerificationRecordsPanel.tsx`, `src/components/AcceptanceAnalyticsSection.tsx`, `src/workbenchRoutes.ts`

- **新增开发路线图与每日变更日志页**（`已完成` · 模块：工作台壳层）
  - 概述：在工作台主导航新增「路线图」页面（`/roadmap`），以纯树形目录结构按日逐级展示系统历次更改与后续迭代规划。
  - 具体改动：
    - 新增 `roadmap_entries` 数据表与 `/api/v1/roadmap-entries` 接口及内置演进记录兜底。
    - 采用无图标纯连接线多层级文件树展示每日变更（日期 → 变更分类 → 变更条目 → 具体改动与涉及路径）。
    - 新增 Markdown 开发文档同步沉淀每日研发进展。
  - 涉及路径：`/roadmap`, `src/components/RoadmapPanel.tsx`, `src/components/RoadmapFileTree.tsx`, `backend/app/api/v1/roadmap.py`, `docs/development-log.md`

### 界面与交互

- **统一业务术语、品牌命名与设置项精简**（`已完成` · 模块：比对工作台）
  - 概述：全站将「旧平台 / 新平台」统一规范为「打印服务商 / 打印平台」，品牌名定为「瑞智核芯•电子保单核验」，并精简界面冗余元素。
  - 具体改动：
    - 统一核心字段矩阵、上传区、台账与文档中的双端术语与品牌锁区间距。
    - 原件画面预览标题与双屏画布合并为单块玻璃卡片，要素页去除冗余识别引擎说明。
    - 设置页移除本地保单原件 TTL 清理配置分区及相关前端状态。
  - 涉及路径：`src/components/ThreeWayUploadPanel.tsx`, `src/components/RealPdfDualViewer.tsx`, `src/components/WorkbenchSettingsPanel.tsx`

- **高通透单层光学玻璃体系与上传解析进度条**（`已完成` · 模块：设计系统）
  - 概述：重构全局玻璃拟态表面，退役嵌套双框，升级 80px 径向蒙版光学网格背景，并为双端 PDF 上传增加实时解析进度反馈。
  - 具体改动：
    - 建立面板 25% / 子卡片 20% / 按钮 30% 无描边高通透玻璃层级与顶部内高光。
    - 背景网格升级为 80px 多层径向蒙版，页脚移除水印并收敛主内容呼吸节奏。
    - 打印服务商与打印平台 PDF 上传槽新增无描边玻璃进度条，绑定读取与逐页解析百分比。
  - 涉及路径：`src/index.css`, `DESIGN.md`, `src/components/ThreeWayUploadPanel.tsx`

### 架构调整

- **全屏壁纸登录门禁与 RESTful 资源路径改造**（`已完成` · 模块：认证与治理）
  - 概述：默认入口收敛至 `/login` 会话门禁，采用瑞众主题全屏壁纸与居中玻璃登录卡片，并将业务视图与 API 统一为资源路径。
  - 具体改动：
    - 未登录访问业务路径自动重定向至 `/login`，接口返回 401 时清除会话并回退登录页。
    - 登录页重构为 `RUI_wallpaper` 全屏壁纸 + 居中 25% 通透玻璃卡，支持统一认证与工号密码。
    - 工作台路由切换为 `/`、`/contracts`、`/verification-records`、`/analytics`、`/batch-jobs` 等资源路径。
  - 涉及路径：`src/components/LoginPage.tsx`, `src/workbenchRoutes.ts`, `backend/app/api/v1/auth.py`

### 提交补记

- 升级多引擎 PDF 比对架构，完成 P0–P3 修复。合入 PPf-modify 并隐藏「实施指南」主导航入口。提交 `a1a6d03`、`2af2d01`。

**来源** 历史归档 · 提交 `a1a6d03`、`2af2d01`、`16e2a74`、`3936a7d`、`f1afa24`。

---

## 2026-11-24（周二）

### 功能迭代

- **双轨验收看板上线与台账一键下钻**（`已完成` · 模块：验收看板）
  - 概述：新增 `/analytics`「验收看板」视图，分轨道核算手工上传与批量对象存储的通过率、风险等级与高频缺陷字段，并支持点击指标直达偏差清单。
  - 具体改动：
    - 新增 `GET /api/v1/analytics/overview`，支持最新合同去重口径与近 7/30 天/全部历史切换。
    - 左右 1:1 对照呈现手工上传轨道与批量对象存储轨道通过率进度条、终验引擎占比与最近动态。
    - Top 8 高频缺陷字段与每日双轨趋势支持点击一键下钻并预填偏差清单筛选条件。
  - 涉及路径：`backend/app/api/v1/analytics.py`, `backend/app/services/analytics.py`

- **误报白名单、缺陷截图固化与多轮复测对比**（`已完成` · 模块：偏差清单）
  - 概述：围绕上线验收痛点落地字段/区域容差白名单、缺陷现场局部截图持久化、多轮复测演化对比及批量中断断点续跑。
  - 具体改动：
    - 新增 `ignore_rules` 字段与归一化坐标区域白名单，支持就地快捷豁免并折叠留痕审计。
    - 自动裁剪固化缺陷局部截图至 `.data/evidence`，支持台账放大灯箱与带图 ZIP / 离线 HTML 导出。
    - 台账新增上线质量评估概览条、同合同多轮复测对比（已复测关闭 / 仍未修复 / 本轮新增）。
    - 批量任务支持旧合同本地目录 / 青云对象存储双模配置、跨批补齐配对与失败断点续跑。
  - 涉及路径：`src/components/QuickExemptControl.tsx`, `src/components/VerificationRecordsPanel.tsx`, `backend/app/services/ignore_rules.py`, `backend/app/services/evidence_crop.py`

- **值班邮件告警推送与四字体视觉基线确立**（`已完成` · 模块：批量任务）
  - 概述：实现批量失败、致命阻断与定时调度异常的 SMTP 邮件告警通道，并确立「汇文明朝体 + 思源宋体 + 思源黑体 + Inter」四字体排版体系。
  - 具体改动：
    - `workbench_settings` 扩展 `alerts_json` 配置，支持 STARTTLS、多值班收件人与测试邮件发送。
    - 告警发送失败与批处理主流程隔离，避免网络异常阻断批量任务结算。
    - 确立冷白纯蓝四字体规范与 `StudioAnalytics` 零依赖 SVG 趋势图表组件。
  - 涉及路径：`backend/app/services/alert_notify.py`, `src/components/StudioAnalytics.tsx`, `src/components/WorkbenchSettingsPanel.tsx`

### 架构调整

- **合规治理加固：操作审计日志、回收站与终验引擎标识**（`已完成` · 模块：认证与治理）
  - 概述：补齐台账软删除回收站与恢复、全链路操作审计日志弹窗，并显式标注每份记录的终验引擎来源（AI 终验 / 规则降级 / 本地 OCR 预览）。
  - 具体改动：
    - 新增 `audit_logs` 审计表与 `AuditLogsModal` 查看器，记录归档、编辑、删改、导出与跑批动作。
    - 台账支持软删除进入回收站与一键恢复，并对 `local_ocr_preview` 展示琥珀风险提示横幅。
    - 引入 `OperatorIdentityBar` 维护复核人姓名/工号并随 `X-Operator-Name` 请求头上报。
  - 涉及路径：`src/components/AuditLogsModal.tsx`, `src/components/OperatorIdentityBar.tsx`, `backend/app/api/v1/governance.py`

**来源** 历史归档 · 提交 `a6f00ec`、`6fd920d` · [告警邮件工程归档](superpowers/plans/2026-11-24-alert-email-push.md)。

---

## 2026-11-23（周一）

- **`资料待补`**：现有附件、项目归档、更新日志及 Git 历史均无可定位到该日的工作记录。

---

## 2026-11-22（周日）

- **`资料待补`**：现有附件、项目归档、更新日志及 Git 历史均无可定位到该日的工作记录。

---

## 2026-11-21（周六）

- **`资料待补`**：现有附件、项目归档、更新日志及 Git 历史均无可定位到该日的工作记录。

---

## 2026-11-20（周五）

### 架构调整

- **批量任务全链路审计与中断自愈体系重构**（`已完成` · 模块：批量任务）
  - 概述：重构批量任务持久化链路：任务在扫描前落库，每份合同独立事务提交，新增执行事件与字段差异表，服务重启自动标识中断任务。
  - 具体改动：
    - 新增 `batch_job_events` 与 `batch_job_findings` 表，实现任务→合同→字段三级差异溯源。
    - 缺侧未配对合同保留为 `SKIPPED` 待补齐态，不再静默消失。
    - 服务重启时自动将遗留 `RUNNING` 任务置为 `INTERRUPTED`，避免误判成功。
  - 涉及路径：`backend/app/services/batch_audit.py`, `backend/app/services/batch_runner.py`, `src/components/BatchJobsPanel.tsx`

**来源** 历史归档 · [批量审计工程归档](superpowers/plans/2026-11-20-batch-audit-trail.md)。

---

## 2026-11-19（周四）

### 比对引擎

- **PDF 深度比对引擎 Phases 3–5 交付**（`已完成` · 模块：PDF 引擎）
  - 概述：补齐矢量图元与嵌入图片比对、ECC 配准视觉热力图、扫描页 OCR 与二维码解码能力，并建立标注语料库精确率/召回率评测。
  - 具体改动：
    - 实现 `graphics.py` 矢量绘图与图片几何特征提取和差异比对。
    - 实现 `visual.py` 渲染配准、SSIM 前后指标计算与差异热力图接口。
    - 实现 `ocr_qr.py` 无矢量文字页 OCR 补充与二维码内容解码，建立语料库自动化回归测试。
  - 涉及路径：`backend/app/services/pdf_compare/graphics.py`, `backend/app/services/pdf_compare/visual.py`, `backend/app/services/pdf_compare/ocr_qr.py`

**来源** 历史归档 · [PDF 比对阶段归档](superpowers/plans/2026-11-19-pdf-compare-phases-3-5.md)。

---

## 2026-11-18（周三）

### 批量任务（`已完成`）

- 提交青云对象存储分流来件批量核验及 MySQL 兼容台账。承接 11 月 17 日的流水线设计与准备，固化来件配对、核验和结果持久化。

**来源** 提交 `15a5263` · [分流及结果布局](batch-s3-layout.md)。

---

## 2026-11-17（周二）

### 架构调整

- **青云对象存储批量验证流水线与 MySQL 设计**（`方案归档` · 模块：批量任务）
  - 概述：新增服务端青云对象存储批量拉取、并发比对与定时调度能力，支持 SQLite 本地与 MySQL 生产双模式平滑切换。
  - 具体改动：
    - 建立 `batch_jobs` / `batch_job_items` 任务表与 `incoming/processing/done/failed` 对象生命周期。
    - 集成 APScheduler 每日定时跑批与进程内并发控制。
    - 支持通过 `DATABASE_URL` 切换生产 MySQL（PyMySQL）持久化。
  - 涉及路径：`backend/app/services/s3_client.py`, `backend/app/services/batch_scheduler.py`, `backend/app/api/v1/batch.py`
  - 说明：流水线方案日期为 11 月 17 日，分流来件实现见 11 月 18 日提交。

### 提交补记（`已完成`）

- 将三个 AI 基座场景接入工作台，完善整页 OCR、台账详情和导出。提交 `be8dfbe`、`c5af4fa`。

**来源** 历史归档 · 提交 `be8dfbe`、`c5af4fa` · [S3 与 MySQL 工程归档](superpowers/plans/2026-11-17-s3-batch-mysql.md)。

---

## 2026-11-16（周一）

### 功能迭代

- **初始化电子保单核验工作台与核心数据表**（`已完成` · 模块：比对工作台）
  - 概述：完成 FastAPI + React/Vite 全栈骨架、Alembic 初始迁移（验证记录与认证会话表）及双版本 PDF 浏览器预览与核心字段比对原型。
  - 具体改动：
    - 创建 `verification_records`、`users`、`sessions` 初始数据库表结构与迁移脚本。
    - 落地浏览器端 PDF 双屏渲染、核心字段抽取对账矩阵与验证台账归档能力。
  - 涉及路径：`backend/alembic/versions/20261116_0001_verification_records.py`, `backend/alembic/versions/20261116_0002_users_and_sessions.py`, `src/App.tsx`

### 提交补记（`已完成`）

- 提交 FastAPI、SQLite 和 AI 基座视觉接入，并重构工作台界面。提交 `7b708f1`、`85692de`。

**来源** 历史归档 · 提交 `7b708f1`、`85692de`。

---

## 2026-11-15（周日）

- **`资料待补`**：现有附件、项目归档、更新日志及 Git 历史均无可定位到该日的工作记录。

---

## 2026-11-14（周六）

- **`资料待补`**：现有附件、项目归档、更新日志及 Git 历史均无可定位到该日的工作记录。

---

## 2026-11-13（周五）

### 项目初始化（`已完成`）

- 建立 Git 仓库并提交电子保单诊断工作台的初始实现，形成后续双版比对与核验流程的工程起点。

**来源** 提交 `76ca7d9`、`a10c7de`。

---

## 后续待办与验收门禁汇总

- **Engine v3.1 外部阻塞门禁收口**（`待验收/阻塞`）：`engine-v3.1-accuracy-rc1` 当前结论为 `PASS WITH KNOWN LIMITATIONS`（非 `PRODUCTION_READY`），需在内网挂载冻结盲测集 `backend/tests/ground_truth/pdfs/`、离线 PaddleOCR / RapidOCR 本地模型与 `oracledb` 驱动以消除 8 项回归阻塞，补充 `≥10` 份跨险种真实产品说明书双盲标注评测，并在 Windows 4 核 8 GiB 与内网 Linux 实机完成连续压测（详见 [Engine v3.1 候选基线](ENGINE_V3_1_CANDIDATE_BASELINE.md)）。
- **Phase 0 / Track M0 Gate B 内网实库核查与 S1 放行**（`待验收/阻塞`）：Gate A 离线核查已通过，Gate B 仍待 DBA 在真实内网执行 [m0_intranet_readonly_checks.sql](audit/m0_intranet_readonly_checks.sql) 核实远程 MySQL 主库与外部 Oracle/MySQL 业务库实态；Gate B 解除前暂不启动 Phase 0 Track S1（RBAC/HttpOnly Cookie/CSRF/Service Account）、S2/D1/E0 及 Phase 1～3 代码改造，亦不启动 Engine v3.2（详见 [M0 验收补充与门禁](audit/M0_ACCEPTANCE_SUPPLEMENT_AND_GATES.md) 与 [改善路线图 v2.1.1](audit/CIVS_IMPROVEMENT_ROADMAP.md)）。
- **历史延续待办**（`进行中` / `规划中`）：
  - 11 月 26 日登记批量差异归因与厂商整改单导出（`进行中`）。
  - 11 月 28 日登记多险种回归基线与模板版本对比（`规划中`；保留 PyMuPDF 商业分发许可评估背景）。
  - 12 月 5 日登记数据库迁移核验、集群任务队列、退化表格逐行对齐、非同源长文档加速、扫描 OCR 与国密 CA 证书链演进（`规划中`；12 月 6 日 SM2/SM3 数学验签不代表已验证 CA 证书链）。
  - 12 月 7 日登记 Engine v3 Phase 5 真实业务长保单双轨对拍、并发长稳与灰度回滚；12 月 10 日真实 66/68 页样本四核 8 GiB 端到端 30 秒目标未达标；1.0.0 真实内网数据源、AI 基座、保单及跑批依照 [内网验收交接清单](INTRANET_ACCEPTANCE_1.0.0.md) 另行验收（详见 [工程路线图](../ROADMAP.md)）。

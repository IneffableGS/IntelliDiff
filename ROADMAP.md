# IntelliDiff（瑞智核芯 • 智核比对）— 技术架构演进路线（ROADMAP）

> **定位与原则**：本文档基于 [ARCHITECTURE.md](ARCHITECTURE.md) 确立的代码事实，规划系统在**不推倒重建、保持接口与台账向后兼容**前提下的渐进式技术演进路径。  
> **状态标签约定**：每项举措严格标注 **`[已完成]`**（已代码落地并通过验收）、**`[已确认]`**（已明确批准确定的改造方向）、**`[建议]`**（工程架构收敛建议）或 **`[待评估]`**（需满足前置触发条件与实测证据后再决定是否引入）。
>
> > **进展同步（2026-12-09）**：
> > 1. Phase 0-B 至 Phase 6 双 PDF 比对可靠性升级（`2026-12-02` 封板）及 5 项架构体检短板修复（`2026-12-06` 验收）均已闭环；
> > 2. **Engine v3.0 五层轻量化高精度演进（`2026-12-07` Phase 0–4 & Phase 6 落地）**：完成 `LogicalDocument` IR、零模型页眉/页脚/边栏高频聚类剥离、章节锚点跨页逻辑流、`get_drawings()` 矢量拓扑/斑马纹建表、表头单位强检、对象级 ROI QR 解码、矢量印章 150 DPI 局部 ROI、`seqno` 矢量遮挡、`native_roi_fast` / `strict_full_raster` 双视觉模式、按需字符级 BBox、排版健康度体检、同句修订卡片（`diffCards[]`）+ 五级低噪分层（`noiseTier`）与受控内网 LLM 语义折叠缓存，并配备 10 项环境变量回滚开关；
> > 3. **AI 调用全链路可观测性与批量邮件源 JSON 附件（`2026-12-09` 落地）**：打通后端真实执行追踪（`model_scene.py` 调用环形审计、耗时与 Token 解析、`aiObservability` 与 `stageTimingsMs`、`GET /api/v1/pdf-compare/ai-invocations`），前端对比工作台新增默认折叠、独立展开的「JSON 对比结果」与「AI 调用情况」双面板；批量任务邮件推送新增独立开关 `attachSourceJson`（默认关闭）及发送前 5 格源 JSON 附件摘要校验（`GET /api/v1/batch/jobs/{job_id}/email-attachment-summary`、`POST /api/v1/batch/jobs/{job_id}/email-notifications`），缺失或任务 ID 不匹配时明确阻断并记录审计错误；
> > 4. **本地部署单页耗时过长与超时根治（`2026-12-09` 端到端压测闭环）**：针对 PyMuPDF 1.27+/2.x `find_tables()` 默认触发隐式 ONNX 神经网络布局分析（+250–370ms/页）、重复矢量建表、视觉比对串行与 `int16` 大数组冗余分配、RapidOCR 误跑 `ch_ppocr_cls` 及 `pypdfium2` 并发渲染线程安全缺陷实施全链路治理。4 核 CPU 端到端实测：40 页密集表格合同 `31.43s → 4.56s`（**6.89×**，114.0 ms/页）、70 页合同 **`8.20s`**（117.2 ms/页）、20 页真实脱敏保单 `5.21s → 1.41s`（**3.70×**，70.3 ms/页）、20 页混排图表合同 `18.43s → 6.22s`（**2.96×**），全量植入差异 100% 检出且 65 项核心回归测试全部通过。**Phase 5（目标生产环境并发长稳与灰度回滚演练）** 留作下一阶段生产准入执行。
> > 5. **信息架构、全局导航与工作台 UI/UX 系统化升级（`2026-12-15` `[已完成]`）**：重构左侧导航为独立主入口「＋ 新建对比」与 5 大可折叠 RBAC 分组（内容对比 / 业务核验 / 任务中心 / 系统管理 / 帮助与文档），桌面端落地 `240px ↔ 64px` / `220ms` 非覆盖式同步伸缩；引擎连接状态迁至「系统设置 → 系统诊断」实时探测；专业工作台锁定对应引擎并补齐直接粘贴对比、基准/目标互换、参数记忆、常用模板、统一任务中心恢复/重比与 `Ctrl+K` 快速跳转；全站清除标题前装饰性 Icon 与大型网站式页脚，并在 4 种视口下完成实机浏览器全链路验收。
> > 6. **PaddleOCR-VL-1.8 / PP-OCRv5 Document AI 适配层主干收敛与默认关闭治理（`2026-12-25` `[本地工程验收通过·默认关闭·内网真机验收 DEFERRED]`）**：独立适配层通过 PR #7 正式合并至 `main`（封存标签 `v1.0.0-docai-off-rc1`），完整通过主干全量回归、OFF 零外调实测及冻结核心零侵入核验；全量默认关闭（`DOCUMENT_AI_ENABLED=false`、`MODE=off`、`BATCH_ALLOWED=false`、`AUTO_TRIGGER=false`、`VL_ALLOWED_IN_SYNC=false`）。Phase 4 智能核验策略与无泄漏评估基准独立封存于研究分支 `feat/phase4a-intelligent-verification-eval`（Tag：`phase4-final-eval-20261225`）及独立验收工具包，不进入正式生产运行目录。`IV-01 ~ IV-07` 内网真实模型契约、耗时精度与实机 Linux/MySQL 验收保持 `DEFERRED`，未签字通过前严禁在生产环境开启外部模型调用。
> > 7. **Document AI 性能优化 V2：精准 ROI 调用、多级路由、持久化证据缓存与跨任务在途合并（`2026-12-26` `[专项分支已实现·本地验证通过·内网实机验收 DEFERRED]`）**：基于公司内网 8C16G 纯 CPU 无 Swap 真实推理观测（`512×256` 单行 `52.12s`、`1524×1368` 复杂页 `~1560s`、单线程瓶颈），在独立分支 `feat/document-ai-performance-optimization` 落地 ROI 局部裁剪与逆坐标映射、内容感知自适应 DPI、L0–L5 成本感知路由、真实 `pageMatches` 页面对齐与左右侧单/双侧按需调用、L1/L2 SQLite WAL 持久化内容寻址缓存、跨进程 Single-Flight 在途合并、区域级渐进式落盘与断点续跑、受控 PaddleX 3.8 参数能力矩阵及 11 阶段性能遥测（`DOCUMENT_AI_PERF_OPT_ENABLED=false` 可一键回退至 V1）。本地 A–F 受控消融（`SIMULATED_MOCK`）验证相对改造前调用次数降 60.0%、发送像素降 85.8%、OFF 零外调且确定性裁决 100% 不变；真实内网模型性能与业务价值验收（`IV-V2-01 ~ IV-V2-05`）保持 `DEFERRED`。详文见 [DOCUMENT_AI_PERF_V2_REPORT.md](docs/DOCUMENT_AI_PERF_V2_REPORT.md)。
> > 8. **IntelliDiff × PaddleOCR-VL-1.8 独立全链路审计缺陷收敛与离线候选包重构（`2026-12-29` `[LOCAL_REMEDIATION_PASS / INTRANET_CONTRACT_GATE_BLOCKED]`）**：针对独立审计检出的 12 项缺陷（含 P0 `DEF-04` SSRF Fail-Closed + DNS IP 绑定、`DEF-01`/`DEF-02` Schema 强校验与 `norm-v3` 缓存清洗及 Single-Flight `try/finally` 释放、`DEF-03`/`DEF-09` `httpx.Client` 分离超时与跨语言网络异常分类、`DEF-05` 同步定向领取与孤儿治理、`DEF-06` 运行包剔除纯研究 `evaluation/` 并补齐 `verify_intranet_linux_mysql.py` 与只读契约取证脚本、`DEF-07` 单并发显式收敛、`DEF-08`/`DEF-12` 11 态就绪诊断与 `TableBlock.rows` 边界披露、`DEF-10`/`DEF-11` 状态码分层与 `request.state.principal` RBAC/机构隔离修复），在隔离分支 `fix/docai-audit-remediation` 完成全量修复、38/38 独立 Mock 复测与 `dirty=false` Linux 离线候选包重构建（42 受保护核心文件 0 改动）。因 `10.154.0.54` 真实服务端契约仍未核实，保持 `API_CONTRACT_VERIFIED=BLOCKED`、真机验收项 `DEFERRED` 与 `PRODUCTION_READY=NO`。
> > 9. **Document AI V3：基准文档画像、L0/L1-B 确定性视觉预筛、五级语义 ROI、C0–C4 多级缓存与 Decimal 证据融合（`2026-12-31` `[专项分支已实现·本地硬门禁全过·内网实机验收 DEFERRED]`）**：基于 `fix/docai-audit-remediation`（`f3a72b7`）在专项分支 `feat/docai-v3-profiler-precision-verification` 交付零 PII 基准文档画像与模板漂移检测（经 48 页真实脱敏保单校准并优化文本剖析 210×）、L0/L1-B 视觉预筛（XObject 安全直提/可见渲染、刚体安全配准、分块精确 SHA-256 短接）、R1–R5 五级语义 ROI 与 7 阶段可逆坐标链、统一 SQLite WAL C0–C4 多级内容寻址缓存、精确 Decimal 18 项保险字段融合与三维状态分离、5 条 RBAC 文档画像 API（OpenAPI `119 → 124`）、前端画像/融合面板及 A–G 消融基准，42 受保护核心文件 0 字节改动，0 新增离线依赖，默认全量关闭。
> > 10. **Document AI V3.1：独立可信性审计（`AUD-V31-01`~`12`）、600 DPI 1-bit `ImageMask` 精确低资源优化与研发质量收敛（`2026-12-31` `[已完成·研发收口]`）**：承接 `8c59198` 对 V3 执行链开展零信任代码级审计并收敛全部 12 项缺陷，落地 600 DPI 1-bit `ImageMask` 分条打包 XOR 引擎、伪列增广匈牙利模板匹配与多数值 `Decimal` 强检，详文见 [DOCUMENT_AI_V3_ARCHITECTURE_AND_BENCHMARK.md](docs/DOCUMENT_AI_V3_ARCHITECTURE_AND_BENCHMARK.md)。
> > 11. **全系统研发收口与 `v1.1.0-rc.1` 发布候选基线确立（`2026-12-31` `[已完成·研发收口 / RELEASE_CANDIDATE_READY=YES / PRODUCTION_READY=NO]`）**：完成 PR #9（审计安全修复）、PR #10（Document AI V3/V3.1）与 PR #11（Strict PDF 严格双模式、独立文档规范、P0 双轨页面映射、600 DPI `ImageMask` 解耦主链、双模内容安全与全格式跨进程任务取消/Worker Fencing）自底向上合入 `main` 主干；42 核心受保护文件仅 6 个有限授权修改（36/42 零字节不变）；同步统一 `1.1.0-rc.1` 版本、更新 `AGENTS.md` 与全套权威文档及前端「更新日志」，并基于干净 `main` 提交构建最新 Linux x86_64 全量与增量离线部署候选包。**下一阶段工作完全收敛于公司内网实机验收**：① 最新离线包应用服务器部署/升级与双机联调；② PaddleOCR 模型服务器真实 API 契约只读取证（`API_CONTRACT_VERIFIED`）；③ 真实脱敏/授权保单准确率与召回率验收（`REAL_BUSINESS_ACCURACY`）；④ 4C8G 纯 CPU 真实推理性能与 cgroup/Swap 稳态观测（`REAL_MODEL_PERFORMANCE`）；⑤ MySQL 多进程并发、Linux POSIX `flock` 与 0700 权限实机验收（`verify_intranet_linux_mysql.py`）；⑥ `SHADOW` 灰度观察与负责人签字后正式生产发布。

---

## 1. 演进目标与工程原则

### 1.1 技术演进目标

在保留现有业务台账、白名单治理、对象存储子进程跑批与前后端主体框架的前提下，将双 PDF 比对核心系统升级为**页面全局对齐可靠、配准不吞噬真实差异、原始证据不可变可追溯、置信度与覆盖度严格分离、支持 PDF 对象与签章完整性核验，并经独立 Ground Truth 数据集量化验证**的质检平台。

### 1.2 核心工程原则

1. **Evidence First & No Silent Suppression**：所有差异检测与最终裁定必须锚定可追溯原始证据；Fusion 仅做关联、聚合、解释与冲突标记，严禁静默删除任一检测器结果。
2. **Fail Closed & Explicit Uncertainty**：解析异常、页面匹配不可靠、必要检查未执行或覆盖不完整时，严禁输出「一致」，必须显式输出 `NEEDS_REVIEW` 或 `INDETERMINATE`。
3. **Ground Truth Driven & Measurable Improvement**：先建数据集与基线评估器，再改算法；每次改造必须在相同可复现评测集上提供改造前后对比数据，禁止以代码量或主观感受替代指标。
4. **Minimal Necessary Change & Backward Compatibility**：优先复用 `DocumentSession`、`PaddleOCR`、`tables.py`、`ignore_rules` 等成熟资产；保持现有 REST API、前端结构与数据库表结构向后兼容。

---

## 2. 架构改进规划

### 2.1 `[已确认]` 建立 Ground Truth 数据集与基线评测体系（P0-6）

- **解决的问题**：消除当前评测仅依赖 13 个合成玩具样本导致的能力失真问题，为 P0-1 至 P0-5 提供统一、可防泄漏的量化验收标尺。
- **演进内容**：在 `backend/tests/` 下建立轻量 Manifest 驱动的三层评估数据体系——**Controlled Dataset**（基于脱敏模板的可控 15 类变异）、**Real-world Dataset**（通过哈希索引本地只读引用受控目录 `oldContracts/` 与 `newContracts/` 真实样本，绝不复制敏感原件进 Git 仓库）与 **Adversarial Dataset**（针对错配、掩盖、局部微改、CMap 损坏、国密签章失效的 13 类对抗集）；按同源模板组间隔离划分 `dev / val / blind_test`，落地按差异类型、BBox IoU、页面对齐、四态裁定与耗时/内存分项统计的评测脚本。
- **预期收益**：形成改造前真实 Baseline，防止调参过拟合与指标虚高，确保后续每阶段提升可度量。
- **潜在成本**：需投入一次性样本标注、仲裁与基线评测脚本维护成本；真实样本脱敏边界需持续人工把关。

### 2.2 `[已确认]` 多维页面特征与全局序列对齐（P0-1）

- **解决的问题**：解决 `match.py` 多轮局部贪心导致的 1:2 拆页被 1:1 提前吞噬、60–128 页长保单插页后相似模板页错配、以及无字/低 dHash 资产页按同下标盲配的问题。
- **演进内容**：在 `extract.py` 为全量页面计算独立的多模态轻量特征（字符 n-gram、唯一文本/业务锚点、表格指纹、几何属性、72 DPI `dHash` 等，保持各特征独立打分）；在 `match.py` 实现支持 `1:1 / 1:0 / 0:1 / 1:2 / 2:1` 转移的全局动态规划对齐主路径，辅以受唯一锚点二次验证的非单调重排匹配；保留现有 `Mutual Best Match` 作为高置信快速预筛或并行对照路径，取消无字资产页同下标硬配对，模糊竞争页保留多候选并标记 `uncertain`。
- **预期收益**：消除插删页引发的大范围后续页连环错配，显著提升拆页、合页、重排与纯图扫描页对齐准确率。
- **潜在成本**：百页文档若无预筛剪枝将增加全局特征计算与 DP 矩阵构建耗时，需通过分桶候选剪枝控制 P95 延迟。

### 2.3 `[已确认]` 安全双通道图像配准与质量审计（P0-2）

- **解决的问题**：解决 `visual.py` 单一配准通道可能抹除整页位移/局部元素移动、有偏移页关闭 `localized_high_contrast` 导致小数字篡改漏检，以及旋转/缩放下屏蔽框与输出框坐标失准的问题。
- **演进内容**：拆分 **Original Comparison**（未配准原始图，独立检测位置偏移、布局变动与色块变化）与 **Registered Comparison**（ORB/SIFT+RANSAC 与受限 ECC，独立检测配准后局部内容残差）双通道；按页面画像引入 `Strict / Conservative / Advanced` 分级策略（默认限制原生页不做大尺度变形，暂不启用高风险 Homography）；记录完整配准审计上下文（变换类型、矩阵、内点率、空间象限分布、前后相关性与回退原因），并用正逆仿射矩阵修正屏蔽框与坐标回映，配准失败安全回退至原始通道。
- **预期收益**：彻底防止配准吞噬真实位移，消除偏移叠加局部篡改场景下的高危漏报，使所有配准决策可审计。
- **潜在成本**：双通道指标与矩阵变换增加约 10%–25% 视觉阶段 CPU 开销（像素相同快路页面不受影响）。

### 2.4 `[已确认]` 不可变原始证据模型与安全融合（P0-3）

- **解决的问题**：解决 `fusion.py` 原地覆写销毁原始证据、单侧退化表格词袋判据洗白行列错位、以及位移聚类并集大框涂黑掩盖印章/图形残差的问题。
- **演进内容**：定义统一不可变 `DifferenceEvidence` 数据模型（包含 `evidence_id`、来源、检测器版本、原/新页码与坐标、原始内容、检测分、校准状态、参数与哈希引用，不冗余存储大二进制）；重构 `fusion.py` 为关联聚合层，建立 `DUPLICATE_OF / CORROBORATES / EXPLAINS / CONFLICTS_WITH / UNRESOLVED` 关系边并保留 `evidenceIds` 追溯链；废除整页并集大框与无序词袋掩盖规则，仅允许紧致逐元素小框作解释标记并保留未解释残差；同步更新 `records.py:_compare_diffs` 放行溯源扩展字段。
- **预期收益**：达成零静默证据丢失，保护表格行列错位与图章叠加文本位移等高危场景，支持任意差异回溯至原始检测器输出。
- **潜在成本**：单任务结果 JSON 体积会随不可变原始证据增加而上升（需控制仅保留文本/元数据与引用指针，确保数据库 JSON 列与 500 条快照策略平稳兼容）。

### 2.5 `[已确认]` 三维可信度分离与可解释四态裁定（P0-4）

- **解决的问题**：解决 `semantic.py` 将检测、对齐、覆盖三维度混算为单一未校准 `confidence`，以及 `engine.py` 存在覆盖缺口仍可能误输出「一致」的问题。
- **演进内容**：将 `Detection Confidence`、`Coverage Completeness` 与 `Alignment Confidence` 彻底解耦；仅在 Validation Set 样本充足时评估 Platt Scaling / Isotonic Regression 校准（严禁盲测集参与，样本不足时诚实标为 `heuristic_uncalibrated`）；堵死纯图页增删降级、解码失败图像及混排小图跳过 OCR 的覆盖破口；在保持中文 `verdict` 向后兼容基础上，输出标准 `verdictCode`（`CONSISTENT / HAS_DIFFERENCES / NEEDS_REVIEW / INDETERMINATE`）、覆盖率明细、未检查区域、未解决冲突与结构化裁定原因。
- **预期收益**：实现覆盖不全「零误判一致」，前端与跑批可明确区分“真正一致”、“确认异常”、“局部冲突需复核”与“覆盖不足无法判定”。
- **潜在成本**：初期严格 Fail-Closed 后，存在覆盖瑕疵或低质量扫描件的 `NEEDS_REVIEW` / `INDETERMINATE` 人工复核率（Abstention Rate）可能上升，需要通过前端明确引导人工处置。

### 2.6 `[已确认]` PDF 内部对象与电子签章完整性检查（P0-5）

- **解决的问题**：补齐批注、表单、超链接、嵌入附件、图层、印刷五盒几何与数字签名校验的完全空白，特别应对生产真实样本中的无 `/AcroForm` 国密 `/BJCA:Annot` + `/BJCA.pkcs7.detached` 签章。
- **演进内容**：在共享 `DocumentSession` 内新增语义级对象检查模块（忽略 xref 编号、对象排序、流重压缩与字体子集前缀等无业务意义底层差异）；拆分 **Content & Visual Comparison** 与 **PDF Object & Integrity Comparison** 两套独立覆盖度与裁定维度；针对数字签名实施分层校验（全 xref 扫描 `/Type /Sig` 与 `/FT /Sig`、确定性校验 `ByteRange` 与签后增量更新边界、标准 CMS 用 `cryptography` 校验、国密 OID 显式标注 `UNSUPPORTED_GM_ALGORITHM` 而不伪装通过）。
- **预期收益**：及时发现隐蔽表单值篡改、验真链接替换、印刷裁切框偏移与签后非法篡改/漏签章问题，同时避免跨生成器重存产生海量对象号误报。
- **潜在成本**：全 xref 扫描在大文档（千级对象）上需做惰性字典键过滤以控制耗时；国密 SM2 完整证书链验签若仅靠现有 `cryptography` 尚无法独立完成密码学验算。

### 2.7 `[已完成·持续演进]` 双轨核心字段单源化与异步护栏对齐

- **解决的问题**：消除 `batch_verify.py`、`pdfReconciler.ts`、`pageElements.ts` 三套正则重复维护导致的规则漂移，缓解前端大合同同步 HTTP 超时风险，统一手工与批量归档的结论护栏。
- **当前落地（2026-12-07）**：`policy_contract` 与 `product_manual` 均已收敛为优先复用后端权威 `engineTask.coreChecks`（含 16 项保单核心字段与多附险 `RiderSchedule`）；交互式单文档比对已切换为前端 `POST /api/v1/pdf-compare/tasks?async=true` 异步轮询（实时展示阶段与 OCR 页数/已用时，切换或卸载自动调用 `/cancel` 终止旧子进程）+ 后端独立 `spawn` 子进程隔离、`480s` 超时抢占强杀与失败原因透传、`300` 页上限保护及 Nginx `100MB / 540s` 对齐；`final_verify.py` 确定性护栏已覆盖全量核心字段。后续仅按需继续简化前端离线回退抽取路径。

### 2.8 `[已完成·Phase 0–4 / 待执行·Phase 5]` Engine v3.0 五层轻量化高精度演进

- **最终定位**：面向保险 PDF 的高精度、低资源、可审计、Fail-Closed PDF 差异检测引擎（自底向上单向五层：L5 运行时 → L4 原生检测 → L3 逻辑文档理解 → L2 确定性裁决 → L1 只读解释审计；主链路 0 重型视觉神经网络）。
- **已落地能力（Phase 0–4 & Phase 6，2026-12-07）**：
  1. **P0 漏报清零**：表头单位强制比对、无主键回退保留主键列、页脚/边栏边缘带几何门控（根治 `1/2→1/3` 与标题误杀）、`reflow` `uncertain` 分支与 DP 预算阻塞区上报、子集字体级 CMap 坏码检出、语义层否定词/极性/实体硬拦截、`PolicyContractPolicy` 双侧大小写背离拒判 `MATCH`。
  2. **核心架构与性能飞跃**：`LogicalDocument` IR + 零模型页眉/页脚/100+页边栏频率聚类剥离、章节锚点跨页逻辑流、`get_drawings()` 矢量拓扑/斑马纹建表、对象级 ROI QR 解码（`9,617ms → 23.4ms`）、跳过纯正文 `find_tables("text")` 与原生页 72 DPI dHash、灰度 SSIM、矢量印章 150 DPI 局部 ROI、`seqno` 矢量盖字遮挡、`native_roi_fast` / `strict_full_raster` 双视觉模式与分阶段内存释放。
  3. **精确定位与智能展示**：按需局部 `rawdict(clip=...)` 字符级 BBox、打印模板排版健康度体检（重叠撞车/截断溢出/红字与加粗退化/等价字体族归一）、增量 `diffCards[]` + 五级 `noiseTier`、受控内网 LLM 语义折叠缓存，以及前端 `RealPdfDualViewer` 分级着色高亮与 `ignoreRules` 对齐。
- **待执行（Phase 5）**：在目标 Linux 离线/预发环境开展真实脱敏长保单 `native_roi_fast` vs `strict_full_raster` 双轨对拍、并发长稳压测与灰度回滚演练。

---

## 3. 技术栈演进评估

| 评估对象 | 状态标记 | 演进策略与选型依据 | 解决的问题 | 潜在成本与约束 |
|---|---|---|---|---|
| 现有核心底座（`PyMuPDF`、`pdfplumber`、`OpenCV`、`RapidFuzz`、`SciPy`、`PaddleOCR`、`zxing-cpp`、`MySQL 8.0`） | **`[已确认]`** | **保持稳定复用**，不引入 PaddleOCR-VL / MinerU / Docling 等重型多模态框架替代现有 CPU 离线管线；`scipy>=1.11` 已补入 `backend/pyproject.toml` 顶层依赖（`Pillow` 按离线轮子清单同步维护） | 避免内网 CPU 环境部署复杂度失控与离线 Wheel 链路断裂 | 需严格维护 `offline_wheels/` 与 `backend/vendor/wheels/` 双端平台同步 |
| PDF 对象检查库（`PyMuPDF` 底层 `xref` + `cryptography` vs 新增 `pikepdf`/`pypdf`） | **`[已完成]`** 复用现有；**`[待评估]`** 新增 | **已基于 `PyMuPDF` + `cryptography` 完整落地 P0-5**（含 `/BJCA:Annot`、五盒、OCG、附件、链接、`/Perms /DocMDP` 与 CMS/BER 不定长解析）；仅当确认存在 `PyMuPDF` 无法覆盖的底层解析缺陷时才评估引入 `pikepdf` | 零新增第三方离线依赖完成对象与签章检查，消除离线交付阻断风险 | PyMuPDF 底层 `xref_get_key` 代码相对偏底层，需持续维护语义适配层单测 |
| 国密 SM2 电子签章密码学验签（零依赖 SM2/SM3 + 外接 PKI/时间戳） | **`[已完成·基础验签]`** / **`[待评估·全链PKI]`** | 已零第三方依赖内置 GM/T 0004-2012 SM3 与 GM/T 0003.2-2012 SM2 密码学验签、多 `SignerInfo` 遍历与防阴影攻击 `ByteRange` 空洞核查；**CA 证书链、CRL/OCSP/LTV 吊销与可信时间戳**视行内签章中台接入需求按需立项 | 离线零依赖即可验证签章摘要与签名数学有效性，避免被伪造签章蒙混 | 离线模式无法独立核验外部 CA 吊销列表与可信时间戳，需在报告中诚实标注边界 |
| 跨机分布式任务队列（`Celery / RQ + Redis`） | **`[待评估]`** | 当前单机 `ProcessPoolExecutor` + MySQL `GET_LOCK` 已满足中小规模并发；仅当跑批规模达到多台服务器万份/日级别时，将 `batch_worker.py:run_policy_bundle_in_subprocess` 挂载至 Celery/RQ | 避免在单机阶段过早引入 Redis 与 Broker 运维复杂度 | 引入额外中间件与跨机共享临时目录/对象存储配置 |
| `PyMuPDF` 商业协议解耦（`pypdfium2` 扩展替代） | **`[待评估]`** | 仅当项目由内部质检平台转为对外商业分发时，评估将原生流解析从 AGPL-3.0 `PyMuPDF` 迁至 Apache-2.0/BSD 生态（当前 `DocumentSession` 已抽象渲染层 `pdfium` 接口） | 规避潜在 AGPL-3.0 商业分发传染风险 | 需重做文本框、绘图路径与底层字典解析适配，工程量较大 |

---

## 4. 技术债治理清单与优先级

| 优先级 | 债务项与代码定位 | 治理方案 | 预期收益 | 预计成本 |
|---|---|---|---|---|
| **P0** | ~~页面匹配贪心错配、视觉单通道抹除位移、Fusion 原地抑制与大框掩盖、置信度混算及覆盖破口、PDF 对象/签章缺失、无 Ground Truth 基线~~（**已于 2026-12-02 & 2026-12-06 闭环**） | 已完成 Phase 0-B → Phase 6 封板及 5 项短板深度补漏（含相邻 KV 移位约束、短整数 `critical_tokens`、OCR/QR Fail-Closed、`/SMask`、矢量勾选/印章与 SM2/SM3 验签） | 已达成 `gt-v1.0.0` `dev+val` 零关键漏报与零 Fail-Closed 违规 | 已完成 |
| **P1** | ~~`records.py:_compare_diffs` 丢弃扩展字段；`pyproject.toml` 漏声明 `scipy`~~（**已闭环**）；`Pillow` 显式声明待按离线轮子清单补齐 | `records.py` 已放行扩展字段；`scipy>=1.11` 已声明入 `backend/pyproject.toml` | 保障台账溯源链与核心依赖声明一致 | 低 |
| **P1** | ~~核心 16 字段三处重复、单文档比对进程未隔离、批量共享池超时误杀健康任务~~（**已于 2026-12-06 闭环**） | `policy_contract` 与 `product_manual` 已统一消费后端权威 `coreChecks`；单文档子进程隔离 + 批量单槽位 PID 隔离 + `PADDLE_OCR_CPU_THREADS` 解耦均已落地 | 消除前后端口径漂移与超时/崩溃雪崩 | 已完成 |
| **P2** | ~~`README.md` 存在过期描述；二维码整页 150 DPI 扫描耗时较长~~（**已于 2026-12-07 Engine v3.0 闭环**）；百页纯扫描保单串行 OCR 及 `match.py` 剩余粗排耗时可按需继续优化 | QR 已落地按 `xref` 缓存 + 局部矢量 ROI 裁切解码（提速 >400x）；`README.md` 已同步为双 PDF + MySQL 主库 + Engine v3.0 口径；后续在 Phase 5 压测后按需优化 `match.py` 粗排 | 缩短百页文档端到端延迟并消除文档口径漂移 | 低 |
| **P2** | 遗留 XML 三方比对死代码（`batch_xml.py`、`diffEngine.ts`） | 确认无外部测试或兼容脚本引用后逐步归档/下线 | 降低代码阅读混淆与维护面 | 低 |

---

## 5. 分阶段演进计划与验收门禁

### 5.1 近期计划（`[已完成]` — 双 PDF 比对可靠性升级与五大短板闭环工程）

严格执行**单阶段独立启动、独立验收、人工确认后推进**，绝不跳测推进（以下 Phase 0-A 至 Phase 6 已于 `2026-12-02` 封板，五大短板补漏于 `2026-12-06` 完成回归验收）：

| 阶段 | 范围与核心交付物 | 退出验收门禁（关键实测依据） |
|---|---|---|
| **Phase 0-A** | 只读架构审计与问题代码级定位（**已完成**） | 确认 P0-1 至 P0-5 根因边界及 `oldContracts`/`newContracts` 样本路径 |
| **Phase 0-B** | 建立 Ground Truth 标注规范、`manifest.json`、Controlled / 本地只读引用 Real-world / Adversarial 三层样本与 `dev/val/blind_test` 隔离划分（**已完成**） | 样本哈希可追溯、无同源模板跨集泄漏、真实样本缺口与局限如实披露 |
| **Phase 0-C** | 对当前基线运行完整评测，输出《Baseline Evaluation Report》（**已完成**） | 分差异类型记录 Recall/Precision/FPR、定位 IoU、页面匹配率、四态裁定与百页耗时/内存基线 |
| **Phase 1 (P0-1)** | 多维独立页面特征 + 全局 DP 序列对齐 + 受约束重排 + 不确定匹配显式标记（**已完成**，2026-12-06 补齐长文档剪枝与跨重复页段单调锚定） | 单页插入不引发后续大面积错配；拆合页与重排明确可识别；相较 Phase 0 基线有可复现提升 |
| **Phase 2 (P0-2)** | 原始未配准 vs 配准双独立视觉通道 + 分级配准策略 + 配准审计 + 仿射正逆映射（**已完成**，2026-12-06 补齐等比微缩放局部高对比与 `crisp_micro_edit` 通道） | 真实整体位移与偏移页内局部数字/印章篡改不被抹除；配准失败安全回退 |
| **Phase 3 (P0-3)** | 不可变 `DifferenceEvidence` 模型 + 安全 Fusion 关联关系 + 重构局部区域解释机制（**已完成**，2026-12-06 补齐 `/SMask`、印章与矢量勾选解释种类） | 原始证据零删除、每条聚合差异可回溯原始 `evidence_id`、大框屏蔽不再掩盖真实残差 |
| **Phase 4 (P0-4)** | 三维可信度彻底分离 + 诚实校准标注 + 可解释标准四态裁定与覆盖完整性护栏（**已完成**，2026-12-06 补齐 OCR/QR Fail-Closed 与 `platt_signal_v1` 评分模型） | 覆盖不完整/匹配不可靠/高危冲突未决时**零次误输出「一致」**；前端展示清晰解释 |
| **Phase 5 (P0-5)** | 语义级 PDF 对象检查与分层数字签名/国密签章校验（**已完成**，2026-12-06 落地零依赖 SM2/SM3 密码学验签、多 `SignerInfo` 与防阴影攻击校验） | 识别约定的表单/链接/批注/附件/图层/几何/签章变化，无底层重存误报风暴 |
| **Phase 6** | 五项改造全链路集成与回归验收（**已完成**，2026-12-06 `dev+val` 25 组样本 `page_acc=1.0 / verdict_acc=1.0 / recall=1.0 / fail_closed=0`；下一轮冻结 `blind_test` 待按需安排） | 达成或如实汇报初期验收目标（标准场景页面匹配 `≥99%`、高风险差异 Recall `≥99.5%` / FNR `≤0.5%`、表格单元格 Recall `≥99%`、定位准确度 `≥98%`、覆盖不足误判一致 `0` 次） |

### 5.2 中期计划（`[进行中 / 建议]` — 契约收口、纯扫描 OCR 加速与生产准入）

- **前后端提取收敛、可观测与单页性能治理（已完成主体，2026-12-09）**：`policy_contract` 与 `product_manual` 已统一消费后端 `engineTask.coreChecks`，单文档子进程隔离与批量单槽位 PID 隔离已上线；AI 调用全链路可观测、批量邮件源 JSON 附件校验与原生/混排文档全页性能优化（70 页 8.20s）均已落地；后续按需清理前端旧离线正则回退分支。
- **百页重型纯扫描保单 CPU OCR 持续提速**：已完成 RapidOCR 关闭多余 `cls`、线程与批处理透传及同图缓存复用（单页扫描提速 14%–36%）；百页纯扫描全量 OCR 若需进一步缩短至秒级，可结合硬件条件评估多进程按页分片 OCR 或轻量 GPU/INT8 量化加速。
- **Windows 4 核、8 GiB 真实 PDF 验收（未通过，2026-12-10）**：66/68 页样本的第一轮均值由 134.201 降至 123.185 秒，仍超过 30 秒。第二轮候选在同期对照中由 84.068 升至 94.889 秒，已回退。同期第一轮 OCR/QR 与预匹配平均 64.516 秒，后续以保持现有识别配置、完整检测和 Fail-Closed 为约束，继续核验 OCR 推理与真实样本证据稳定性。
- **Phase 5 生产准入与遗留代码清理**：在目标 Linux 预发环境完成并发长稳与灰度回滚演练，并逐步下线 `batch_xml.py`、`diffEngine.ts` 等无引用 XML 遗留模块。

### 5.3 长期计划（`[待评估]` — 国密全链 PKI 验签与集群化扩展）

- **国密电子签章全链 PKI / 时间戳核验**：在已落地零依赖 SM2/SM3 数学验签的基础上，视内网签章中台与合规要求评估接入 CA 证书链校验、CRL/OCSP/LTV 吊销状态与可信时间戳核验。
- **多险种模板回归基线治理**：按险种与模板版本沉淀历史回归通过率与高频退化字段趋势，并在独立验证集样本扩充后执行 Platt 参数重拟合。
- **分布式批量计算集群**：当单机进程池接近硬件上限时，复用 `batch_worker.py` 接口平滑接入 Celery/RQ 多机 Worker 集群。

### 5.4 多格式内容对比与验证平台演进路线（2026-12-14 起）

基于《[CIVS 多格式内容对比与验证平台架构演进设计报告](docs/proposals/multi-format-platform/CIVS_MULTI_FORMAT_PLATFORM_DESIGN_REPORT.md)》与 [ADR-0001](docs/adr/ADR-0001-unified-diff-protocol-and-task-authority.md) / [ADR-0002](docs/adr/ADR-0002-left-sidebar-and-five-zone-shell.md)，分阶段推进：

| 阶段 | 状态 | 核心范围与验收边界 |
|---|---|---|
| **Phase 0（基线核验与文档治理）** | **`[已完成·工程落地]`**（真 Git/内网环境核验单独记录） | 校验 `engine-v3.1-recovery-rc1` 核心源码指纹（SHA-256）、收敛 DEC-01–DEC-07、建立 `docs/adr/`、归档历史根目录报告至 `docs/archive/`、全面更新 7 份核心权威文档 |
| **Phase 1A（后端统一对比平台底座）** | **`[已完成·代码与单测落地]`** | 落地 `compare_platform/`（`protocol.py` / `formats.py` / `registry.py` / `task_model.py` / `service.py`）、`compare_engines/pdf_engine.py` 无损薄适配、`compare_tasks`（`20261214_0008`）与 `/api/v1/compare/*`（RBAC+CSRF+上传守卫对齐），PDF 核心引擎零改动 |
| **Phase 1B（左侧可折叠导航与五区工作台）** | **`[已完成·代码与单测落地]`** | 落地 `SidebarNav`（`240px/64px`、`[` 快捷键、`<1024px` 抽屉）、`AppShell` 五区工作台与专注模式、`unifiedCompare.ts` 与 `viewerRegistry.ts`，无缝保留既有 PDF 双屏对比与台账/批量/设置全功能 |
| **Phase 2（TXT / 结构化数据 / 图片引擎与查看器）** | **`[已完成·代码与单测落地]`** | 落地纯文本引擎（`text_v1`）、结构化数据引擎（`structured_v1`：JSON/XML/YAML/CSV + XXE/YAML 安全防护/CSV 字符串保真）、图片视觉引擎（`image_v1`：解压炸弹防护/纯 Python PNG+BMP 像素与热力图/SSIM+PSNR+dHash）及前端 `TextDiffViewer` / `StructuredDataViewer` / `ImageDiffViewer` |
| **Phase 3（Markdown / 多语言代码引擎与统一工作台）** | **`[已完成·代码与单测落地]`** | 落地 Markdown 三层引擎（`markdown_v1` + 零 XSS 沙箱渲染）、多语言静态代码引擎（`code_v1`：11+ 语言，Python 原生 AST + 结构/Token 解析）、前端 `MarkdownDiffViewer` / `CodeDiffViewer` / `UnifiedDiffInspector` / `MultiFormatWorkbench`、左侧 6 大格式导航与 `cli_runner.py` 单源执行桥接 |
| **Phase 4（全系统审计、精度评测、性能优化、安全治理与 RC 建设）** | **`[已完成·RC 候选建设]`**（见 [PHASE_4_AUDIT_AND_RC_ACCEPTANCE_REPORT.md](docs/proposals/multi-format-platform/PHASE_4_AUDIT_AND_RC_ACCEPTANCE_REPORT.md)） | 完成 48 用例多格式 Ground Truth 评测体系（修复前 29/48 → 修复后 48/48，Precision/Recall/F1/Verdict/Coverage/Fail-Closed 均为 100%）、全引擎与 `server.ts` 安全 PoC 修复、资源预算与背压守卫（`resource_guard.py`）、核心性能跃升（图片 14.54×、代码 6.95×、Markdown 2.65×）、前端大差异渐进渲染/滚动定位/拖拽上传优化及 6 个零引用死组件清理；受保护 42 个 PDF/治理/基线文件 0 字节改动 |
| **Phase 5（宿主机实库、离线打包与真实内网生产发布验收）** | **`[待执行·生产发布门禁]`** | 在真实宿主机与目标内网执行：Git 基线与 `1bce595` 血缘核验、完整 `backend/.venv` 全量 `pytest`（含 Pillow/OpenCV/PyYAML/FastAPI）与 Alembic 实库升降级、Linux 离线全量/增量 `.tar.gz` 组装与零外链复验、浏览器视觉实拍及 4C/8G/30s 真实保单生产验收；未完成前维持既有生产发布限制 |


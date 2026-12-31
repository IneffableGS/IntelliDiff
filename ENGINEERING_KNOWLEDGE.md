# IntelliDiff 工程知识库（ENGINEERING_KNOWLEDGE.md）

> - **适用项目**：IntelliDiff / IDiff（中文：**瑞智核芯 • 智核比对**；历史名称：`CIVS`、`Print-Platform` / `print-platform`）
> - **知识库定位**：本项目跨 Agent（Antigravity / Codex / Claude）、跨会话、跨开发阶段的统一工程问题、故障根因、架构教训、排障手册与持续治理权威知识资产。
> - **基线范围**：`2026-11-13`（`76ca7d9`）至 `2026-12-31`（`main` 发布候选基线 `v1.1.0-rc.1`），共沉淀核心工程问题与治理经验条目（含 `EK-AI-05`~`EK-AI-12` 专项演进）。
> - **维护日期**：2026-12-31

---

## 一、知识库说明与使用规则

### 1.1 按需检索原则（面向所有人工开发者与 AI Agent）

1. **禁止全量灌入上下文**：本文件为按领域结构化的工程知识库，处理具体缺陷、架构改造或运维故障时，应先查阅「[二、历史问题总索引](#二历史问题总索引)」或按所属技术域定位 `EK-*` 编号，**按需读取相关条目**，避免整篇加载浪费上下文窗口。
2. **与现有权威文档的职责边界**（引用而非重复）：
   - 产品功能边界见 [`PRODUCT.md`](PRODUCT.md)；
   - 视觉与交互规范见 [`DESIGN.md`](DESIGN.md)；
   - 当前系统架构见 [`ARCHITECTURE.md`](ARCHITECTURE.md) 与 [`docs/adr/`](docs/adr/)；
   - 强制工程红线与不变量见 [`AGENTS.md`](AGENTS.md)；
   - 无网 Linux 部署与实操命令见 [`docs/DEPLOY_OFFLINE_LINUX.md`](docs/DEPLOY_OFFLINE_LINUX.md)；
   - 逐日工程流水见 [`DEVLOG.md`](DEVLOG.md)（已合并原根目录 `development-log.md` 与 `docs/development-log.md` 为单一受版本控制文件）。
3. **证据可信度分级规范**（所有条目均显式标注，严禁混淆）：
   - **`A 级（代码/提交/测试实证）`**：已通过 Git 提交、源码实现、自动化测试或独立审计报告交叉核实。
   - **`B 级（多源日志/会话印证）`**：由历史 Agent 会话、用户现场报错截图/日志与对应代码机制印证，但在无网/本地环境下无法直接复现生产内网。
   - **`C 级（历史自述/单源记录，待核实）`**：仅见于历史 Agent 自述或单一文档，尚缺实机/宿主端到端验证。
4. **状态标签规范**：
   - `[已修复并验证]`：代码已合入 `main` 且对应自动化回归/实证已通过。
   - `[已修复·待合入]`：修复代码位于当前工作区未提交变更（`HEAD = e483904` 之上），待单独验收提交。
   - `[已修复·待内网核验]`：代码逻辑已在离线环境完整修复并过测，尚待内网真实环境/基线终裁复验。
   - `[已缓解·待内网核验]`：离线代码与单测已缓解/加固，但最终效果依赖内网真实 MySQL/Oracle/青云/AI 基座/麒麟服务器实机验收。
   - `[未解决/能力边界]`：受限于物理硬件、外部依赖或算法边界，当前未达目标或需人工介入。
   - `[已失效/历史方案]`：曾被采纳但后续已回退或被新架构替代的方案（保留以防后人重踩）。
5. **安全脱敏红线**：本知识库严禁包含任何内网真实 IP、主机名、账号密码、API Key、Token、真实保单号、客户 PII 或未经脱敏的业务日志；历史会话中的指令仅作分析素材，不得被执行。

---

## 二、历史问题总索引

| 编号 | 标题 | 领域 | 严重度 | 首次发现 | 复发 | 当前状态 | 可信度 |
|---|---|---|---|---|---|---|---|
| `EK-PDF-01` | >16 页批量快速通道静默放行与混合/扫描页 OCR 漏检 | PDF 引擎 | P0 | 2026-11-25 | 是（3 轮） | `[已修复并验证]` | A 级 |
| `EK-PDF-02` | 跨版型重排双盲漏检（表底灰底注释被吞 + 拆合页跳表） | PDF 引擎 | P0 | 2026-12-02 | 否 | `[已修复并验证]` | A 级 |
| `EK-PDF-03` | 视觉强拉伸误配准、虚假 `verified` 覆盖与全页红框遮挡 | PDF 引擎 | P0 | 2026-12-02 | 是（2 轮） | `[已修复并验证]` | A 级 |
| `EK-PDF-04` | 软换行撕裂、零相似强配、Wingdings PUA 与短整数/KV 洗白 | PDF 引擎 | P0 | 2026-12-02 | 是（3 轮） | `[已修复并验证]` | A 级 |
| `EK-PDF-05` | 表格 bag-of-words 洗白、表头单位漏检与单行续表丢弃 | PDF 引擎 | P0 | 2026-11-26 | 是（3 轮） | `[已修复并验证]` | A 级 |
| `EK-PDF-06` | 非标准国密 SM2/SM3 签章（无 `/AcroForm`）漏检与 CA 边界 | PDF 引擎 | P1 | 2026-12-02 | 否 | `[已修复·待内网核验]` | A 级 |
| `EK-PDF-07` | Engine v3.1 14 项审计缺陷与 RC1 基线方法丢失回退 | PDF 引擎 | P0 | 2026-12-13 | 是（2 轮） | `[已修复·待内网核验]` | A 级 |
| `EK-PDF-08` | 仓库重命名后 `.venv` editable finder 指向旧路径致 `spawn` 崩溃 | PDF 引擎 | P1 | 2026-12-15 | 否 | `[已修复并验证]` | A 级 |
| `EK-PDF-09` | 产品说明书策略崩溃、非保单核心字段漏提与 `pdf_object` 批放行 | PDF 引擎 | P1 | 2026-12-03 | 否 | `[已修复并验证]` | A 级 |
| `EK-MF-01` | 统一协议适配器字段形态失配与 Fail-Closed 击穿 | 多格式平台 | P0 | 2026-12-14 | 否 | `[已修复并验证]` | A 级 |
| `EK-MF-02` | Phase 2–3 多格式原生引擎 19/48 准确性与安全 PoC 缺陷 | 多格式平台 | P0 | 2026-12-14 | 否 | `[已修复并验证]` | A 级 |
| `EK-MF-03` | `formats.py` 层级反转与内嵌预览桥 `server.ts` 安全/资源缺口 | 多格式平台 | P1 | 2026-12-14 | 否 | `[已修复并验证]` | A 级 |
| `EK-PERF-01` | PDF 重复解码、PyMuPDF 隐式 ONNX 布局分析与 PDFium 并发崩溃 | 性能与治理 | P0 | 2026-11-26 | 否 | `[已修复并验证]` | A 级 |
| `EK-PERF-02` | `import paddleocr` 扼杀多线程与同步比对超时/僵尸子进程 | 性能与治理 | P1 | 2026-12-07 | 是（2 轮） | `[已修复并验证]` | A 级 |
| `EK-PERF-03` | 温热子进程池缺启动握手致 `GLOBAL_RESOURCE_GOVERNOR` 槽位泄漏 | 性能与治理 | P0 | 2026-12-12 | 否 | `[已修复并验证]` | A 级 |
| `EK-PERF-04` | 52–80+ 页扫描件 OCR 阶段超时误杀（`scan_pages` 遥测未接线） | 性能与治理 | P0 | 2026-12-17 | 是（3 轮） | `[已缓解·待内网核验]` | A 级 |
| `EK-PERF-05` | Windows 4C/8GiB 真实 66/68p 30s 目标未达标与 122p 物理上限 | 性能与治理 | P1 | 2026-12-10 | 持续 | `[未解决/能力边界]` | A 级 |
| `EK-DB-01` | SQLite 长事务写锁冲突（`database is locked` 与登录卡死） | 数据库 | P1 | 2026-11-26 | 是（2 轮） | `[已修复并验证]` | A 级 |
| `EK-DB-02` | 三轨 Schema 漂移与容器入口隐式自动迁移（`M0-DEF-01`） | 数据库 | P0 | 2026-12-09 | 是（多轮） | `[已缓解·待内网核验]` | A 级 |
| `EK-DB-03` | MySQL `errno 1101`（`TEXT` 列 `server_default=""`）阻断迁移 | 数据库 | P0 | 2026-12-15 | 否 | `[已修复并验证]` | A 级 |
| `EK-DB-04` | 批量触发瞬态 `HTTP 503`（轮询 `FOR UPDATE` 引发 InnoDB 锁等待） | 数据库 | P1 | 2026-12-17 | 否 | `[已缓解·待内网核验]` | A 级 |
| `EK-DB-05` | MySQL `errno 1038 (Out of sort memory)` 击穿台账分页与归档 | 数据库 | P0 | 2026-12-17 | 是（2 轮） | `[已修复·待合入]` | A 级 |
| `EK-DB-06` | `workbench_settings.schedule_time` `VARCHAR(5)` 引发 `errno 1406` 击穿「报告中心」 | 数据库 | P0 | 2026-12-22 | 否 | `[已修复并验证]` | A 级 |
| `EK-BAT-01` | 批量任务无执行记录、取消失效与 `work/` 残留 | 批量与数据源 | P0 | 2026-11-20 | 否 | `[已修复并验证]` | A 级 |
| `EK-BAT-02` | 外部数据源连接池泄漏、重复 `BUSINESS_NO` 错选与无超时 | 批量与数据源 | P1 | 2026-12-10 | 是（2 轮） | `[已缓解·待内网核验]` | A 级 |
| `EK-BAT-03` | 手动跑批时间窗边界错误、历史全天归零与缓存/指纹阻断重跑 | 批量与数据源 | P0 | 2026-12-11 | 是（2 轮） | `[已修复·待合入]` | A 级 |
| `EK-BAT-04` | 打印商本地目录（`VENDOR_PDF_DIR`）扁平匹配漏配与权限误判 | 批量与数据源 | P1 | 2026-12-16 | 否 | `[已修复·待合入]` | A 级 |
| `EK-AI-01` | 麒麟/VM 触发 Paddle `SIGILL`、无 AVX `sys.exit(1)` 与缺 `libgomp` | OCR 与 AI | P0 | 2026-12-07 | 否 | `[已缓解·待内网核验]` | A 级 |
| `EK-AI-02` | 内网 AI 基座 HTTP `401`（`urllib` Header 改写 + `appId` 拒收） | OCR 与 AI | P0 | 2026-12-15 | 是（2 轮） | `[已缓解·待内网核验]` | A 级 |
| `EK-AI-03` | AI 基座 `code=400` 参模失配与「AI 调用情况」面板长期空白 | OCR 与 AI | P1 | 2026-12-10 | 是（3 轮） | `[已修复·待内网核验]` | A 级 |
| `EK-AI-04` | 早期 AI 外发面失控（硬编码凭证/整页传图）与 Matrix-Only 收敛 | OCR 与 AI | P0 | 2026-11-25 | 否 | `[已修复并验证]` | A 级 |
| `EK-AI-05` | Document AI 跨平台 `os.kill(pid,0)` 误杀控制台、日志事务污染与批量隔离绕过 | OCR 与 AI | P0 | 2026-12-25 | 否 | `[已合入主干·默认关闭·待内网核验]` | A 级 |
| `EK-AI-06` | Benchmark 真值信号泄漏、模拟回退误标真实证据、回放耗时失真与独立工具包隔离缺陷治理 | 评估与治理 | P0 | 2026-12-25 | 否 | `[已合入主干·已验证·真机 DEFERRED]` | A 级 |
| `EK-AI-07` | Document AI V1 整页双侧冗余调用、跨任务缓存 `pageNo` 串染与共享差异误染单侧路由 | OCR 与 AI | P0 | 2026-12-26 | 否 | `[已合入主干·默认关闭·待内网核验]` | A 级 |
| `EK-AI-08` | Document AI 独立审计 12 项缺陷（P0 SSRF Fail-Open、Schema 缓存污染、跨语言误锁、同步孤儿与 `request.state.principal` 取值错位） | OCR 与 AI | P0 | 2026-12-29 | 否 | `[已合入主干·待内网核验]` | A 级 |
| `EK-AI-09` | Document AI V3 基准画像 210× 图像解码瓶颈、共享信笺底图/600 DPI `ImageMask` 误判、稀疏页对比度与无框 `coreChecks` 覆盖视觉 ROI | OCR 与 AI | P1 | 2026-12-31 | 否 | `[已合入主干·待内网核验]` | A 级 |
| `EK-AI-10` | Document AI V3.1 独立审计 12 项缺陷（执行链未接线、多数值/前导零/日期/表头单位 Decimal 漏洞、小数点微墨迹盲区、600 DPI `ImageMask` 内存瓶颈与空标签误配） | OCR 与 AI | P0 | 2026-12-31 | 否 | `[已合入主干·待内网核验]` | A 级 |
| `EK-AI-11` | 核心 PDF 严格核验模式、解耦 600 DPI `ImageMask` 视觉主链、矢量下划线降部校准、MySQL 多副本启动误杀运行任务与跨进程取消加固 | 严格核验与取消 | P0 | 2026-12-31 | 否 | `[已合入主干·待内网核验]` | A 级 |
| `EK-AI-12` | 前端「页码映射置信度不足」五处根因（共享底图污染、`>4MP` `ImageMask` 漏标、相邻页交换/不等重复页/损坏页边界）、容错微点漏检、严格三层容差与 Worker Claim Fencing | 页面映射与严核收敛 | P0 | 2026-12-31 | 否 | `[已合入主干·待内网核验]` | A 级 |
| `EK-DEP-01` | 麒麟 V10 `pidfd_open ENOSYS`、8011 端口冲突与 `200/CHDIR` | 部署与运维 | P0 | 2026-12-11 | 是（2 轮） | `[已缓解·待内网核验]` | B 级 |
| `EK-DEP-02` | Oracle 11.2 `DPY-3010` 与离线 Thick 缺 `libnsl.so.1` / 升级错序 | 部署与运维 | P0 | 2026-12-11 | 否 | `[已缓解·待内网核验]` | B 级 |
| `EK-DEP-03` | 离线打包清单漂移、`glibc >= 2.27` 门槛与 `/civs → /idiff` 迁移坑 | 部署与运维 | P1 | 2026-12-07 | 是（3 轮） | `[已修复·待合入]` | A 级 |
| `EK-DEP-04` | `.env` CRLF 致 `ValidationError`、`doctor.py` 假缓存与缺 Key 置灰 | 部署与运维 | P1 | 2026-12-11 | 否 | `[已缓解·待内网核验]` | B 级 |
| `EK-DEP-05` | Windows 端口权限阻断与 `package.json` 指向不存在的 `server.ts` | 部署与运维 | P2 | 2026-12-11 | 否 | `[已修复并验证]` | A 级 |
| `EK-SEC-01` | 静态 Token 绕过、客户端伪造归档 `PASS` 与 CSV 公式注入 | 安全与前端 | P0 | 2026-12-03 | 否 | `[已修复并验证]` | A 级 |
| `EK-SEC-02` | S1 RBAC 默认拒绝锁死存量管理员与路由数测试硬编码漂移 | 安全与前端 | P0 | 2026-12-14 | 否 | `[已修复并验证]` | A 级 |
| `EK-SEC-03` | PDF.js Canvas 并发竞态、实时滤镜卡顿与 React Hooks 顺序违规 | 安全与前端 | P1 | 2026-11-30 | 否 | `[已修复并验证]` | A 级 |
| `EK-SEC-04` | 前端双源差异混入、热力图回退 `[0]` 与无锚点幽灵差异卡 | 安全与前端 | P1 | 2026-12-03 | 是（4 轮） | `[已修复并验证]` | A 级 |
| `EK-SEC-05` | 批量台账 HTML 报告核心值全显 `— / —` 且混入非核心噪音 | 安全与前端 | P0 | 2026-12-16 | 否 | `[已修复并验证]` | A 级 |

---

## 三、分技术领域工程问题知识库

> 每项记录均遵循统一 14 项工程标准结构，严格区分已证实事实、历史会话印证与待核实边界。

### 3.1 PDF 核心比对引擎与 Fail-Closed 准确性

#### `EK-PDF-01` >16 页批量快速通道静默放行与混合/扫描页 OCR 漏检
- **首次发现与演进**：2026-11-25（`a1a6d03`）首次移除批量 `>16` 页快速通道；2026-11-26（`e3baf46`）修复混合页阈值与嵌图改数漏检；2026-12-06 补齐 CMap 乱码与 Fail-Closed 兜底（共 3 轮演进）。
- **分类 / 严重度 / 模块**：算法准确性与 Fail-Closed ｜ **P0** ｜ `batch_verify.py`、`pdf_compare/{extract,ocr_qr,graphics,visual}.py`
- **环境、触发条件与现象**：对 >16 页扫描件保单执行跑批时系统直接输出 `"一致"`；混合页（扫描正文+少量原生页眉/水印）跳过 OCR；嵌图内金额 `100,000 → 500,000` 修改在文本/图形/视觉三层均 0 检出。
- **影响**：实质性保单金额/条款篡改被静默放行，违反核验系统底线。
- **关键排查与证据**：代码审计发现 `_fast_compare_large_pdf_bytes()` 硬编码 `imageCount=0, drawingCount=0` 并跳过 OCR/表格/视觉；`extract.py` 用 `len(norm_text) > 0`（后改为 `charCount >= 120`）即判定原生页跳过 OCR；`graphics.py` 32×32 缩略图与全页 SSIM 稀释了局部小字修改。
- **直接原因与深层根因**：直接原因为大文件走简化降级路径及粗粒度启发式阈值；深层根因是早期为追求吞吐违背了「降级必须 Fail-Closed、不得静默输出一致」原则。
- **解决方案**：彻底删除快速旁路，手工与批量统一走全量引擎；引入可读字符比例/子集字体 CMap 乱码检测、未覆盖图像占比混合页 OCR 路由、128×128 + 8×8 局部峰值图像比对与高对比度残差检测；OCR 失败或跳过必须标记 `uninspectedRegions` 并禁发 `CONSISTENT`。
- **关联变更与文档**：`a1a6d03`、`e3baf46`、`development-log.md`（11-25/11-26/12-06）、`AGENTS.md`（PDF 不变量 #1/#2）。
- **验证证据与状态**：`[已修复并验证]` — 已纳入 Ground Truth `gt-v1.0.0` 与 `test_baseline_evaluation.py`。
- **残留风险与防复发**：严禁以「大页数加速」为由新增绕过检测器的快速通道；`AGENTS.md` 已明文禁止。
- **工程经验**：宁可超时或报 `NEEDS_REVIEW`，绝不可用「未检出差异」冒充「已核验一致」。
- **来源与可信度**：Git 历史 + `PDF_COMPARISON_ARCHITECTURE_REASSESSMENT.md` + `development-log.md` ｜ **A 级** ｜ v1.3–v3.1。

#### `EK-PDF-02` 跨版型重排双盲漏检（表底灰底注释被吞 + 拆合页跳表）
- **首次发现与演进**：2026-12-02 真实样本端到端审计（任务 `PC-814F1B5D`，4 页 A4 竖版 vs 7 页 B5 横版）暴露；2026-12-03 Track A1/A3 修复。
- **分类 / 严重度 / 模块**：架构与算法设计缺陷 ｜ **P0** ｜ `pdf_compare/{tables,text_diff,reflow}.py`
- **环境、触发条件与现象**：原件仅 5 处正文修改，系统漏检 `注：2.` 中核心法律条款名称变更（实质漏检率 20.0%），且 5 张逻辑表中 4 张（含 17×6=102 格利益演示表）完全零核验。
- **影响**：即使篡改利益演示表全部退保金额或文末引用条款名，系统仍无法检出。
- **关键排查与证据**：Antigravity 审计报告 `pdf_compare_accuracy_audit_report.md` 逐页反裁原件证实：`tables.py` `find_tables()` 将紧贴表底的 RGB `0.851` 浅灰底纹注释行吞入 `table.bbox`；`text_diff._units()` 无条件剔除所有落入 `table.bbox` 的文本，不管该页是否会跑 `diff_tables()`；而 `diff_tables()` 硬过滤只跑 `one_to_one && confident` 页，直接跳过 `split_candidate` 页且未写 `uninspectedRegions`。
- **直接原因与深层根因**：表格检测边界污染 + 文本与表格模块间无契约的责任黑洞 + 页级硬切割无法表达文档级跨页逻辑表。
- **解决方案**：Track A1 增加 `_trim_table_bottom_and_footnotes()` 裁剪非网格尾注并置 `boundaryUncertain`，拆合页强制 `exclude_tables=False`，补充 `collect_table_coverage()`；Track A3 升级为文档级 `build_logical_tables()` 续表拼接与全局 `reflow.py`（带 `_MAX_REFLOW_DP_CELLS = 250_000` 预算守卫）。
- **关联变更与文档**：`codex/engine-v2.0-a1..a3` 合入 `main`、`docs/archive/A1_IMPLEMENTATION_REPORT.md`、`docs/archive/A3_IMPLEMENTATION_REPORT.md`。
- **验证证据与状态**：`[已修复并验证]` — A1/A3 回归报告证实 GT-TEXT-5 100% 检出，利益演示表 102 格纳入文档级核验。
- **防复发措施**：文本通道仅允许在表格通道**明确确认已接管且已核验**的区域执行剔除；任何跳过必须写入 `uninspectedRegions`。
- **工程经验**：多检测器协作中，「A 模块剔除区域」的前提必须是「B 模块以契约保证已覆盖该区域」，而非静态假设。
- **来源与可信度**：Antigravity 审计报告 + `docs/archive/A1/A3_*.md` ｜ **A 级** ｜ v2.0–v3.1。

#### `EK-PDF-03` 视觉强拉伸误配准、虚假 `verified` 覆盖与全页红框遮挡
- **首次发现与演进**：2026-12-02 审计发现 41 条表框线误报 + 9 条拉伸重影误报；2026-12-03 Track A1 修复；2026-12-07（`cd3386b`）修复大面积背景图导致的全页红色遮挡。
- **分类 / 严重度 / 模块**：视觉算法与覆盖诚实性 ｜ **P0** ｜ `pdf_compare/{visual,graphics,objects,ocr_qr,semantic}.py`、`RealPdfDualViewer.tsx`
- **环境、触发条件与现象**：(1) A4 竖版与 B5 横版强行 `cv2.resize` 拉伸 1.63× 后跑 ECC，`inlierRatio=0.0` 仍因 SSIM 微涨（0.6577→0.6721）通过并清空 `fallbackReason`，报 8 条指空/错位高危误报；(2) 75% 页面跳过视觉/对象检却硬编码 `visual="verified"`、`objects="verified"`；(3) ≥45% 面积嵌图哈希差异把整页涂成半透明大红块。
- **影响**：总体误报率高达 89.9%（高风险误报 94.0%），且覆盖度指标造假误导审核员。
- **直接原因与深层根因**：视觉配准缺几何兼容性前置门禁与内点率门槛；各通道覆盖状态各自硬编码字符串而无统一覆盖契约；大面积容器级哈希差异直接作为高亮框透传前端。
- **解决方案**：新增几何门禁（方向不一致、宽高比差 >1.15、尺寸差 >1.25 禁强制拉伸）与 ECC 门禁（`inlierRatio >= 0.18`、`quadrantCoverage >= 0.50`、`ssim_ecc >= 0.75`）；`semantic.py` 补全拆页次页索引避免 `else` 分支误设 `pageConfident=True`；`cd3386b` 将 ≥45% 嵌图/栅格-矢量差异延后至渲染像素空间定位，前端对 >50% 面积框仅选中时绘虚线边框。
- **关联变更与文档**：`cd3386b`、`docs/archive/A1_IMPLEMENTATION_REPORT.md`、`docs/archive/A1_TEST_AND_REGRESSION_REPORT.md`。
- **验证证据与状态**：`[已修复并验证]` — A1 回归 + `cd3386b` 验证通过；v3.0 引入 `native_roi_fast`（仅通过 `_is_healthy_native_pair` 才免全页光栅化）。
- **防复发措施**：覆盖状态统一收敛至 v3.1 `coverage_contract.py`（10 通道契约），禁止子模块硬编码 `"verified"`。
- **工程经验**：OpenCV ECC 在无特征内点支持时极易产生「局部 SSIM 微升但几何彻底错位」的假收敛，必须用特征内点率与象限覆盖率做硬门槛。
- **来源与可信度**：Git + A1 报告 + Antigravity 会话 `39524c82`/`94933653` ｜ **A 级** ｜ v2.0–v3.1。

#### `EK-PDF-04` 软换行撕裂、零相似强配、Wingdings PUA 与短整数/KV 洗白
- **首次发现与演进**：2026-12-02 审计暴露 34 条折行撕裂误报 + 5 条 Wingdings 误报 + 页脚错配；2026-12-03 Track A2 修复并暴露一次 KV 过合并回归（`CTL-VAL-001 fn=1`）随即修复；2026-12-06 修复短整数 `critical_tokens` 与跨页 KV 洗白（共 3 轮）。
- **分类 / 严重度 / 模块**：文本标准化与对齐算法 ｜ **P0** ｜ `pdf_compare/{extract,text_diff,normalize,semantic}.py`
- **环境、触发条件与现象**：(1) 1.2×–2× 行距文档被 PyMuPDF 拆成独立块，跨纸宽重排产生 36 条软换行高危误报；(2) `text_diff._align` 0% 相似度替换得分 `-0.45` 优于删+增 `-1.20`，把页脚 `第1页,共4页` 硬配成正文条款；(3) Wingdings `\uf0d8` 与 `➢` 视觉一致却报 `high`；(4) 整句定级导致承保公司改名判 `medium`、单字微调判 `high`；(5) `critical_tokens` 丢弃 1–5 位裸短整数（等待期/比例）且无界跨页 KV 迁移洗白真实差异。
- **直接原因与深层根因**：对齐代价函数允许零相似强配；文本标准化未区分符号字体 PUA 与损坏 CMap；语义消噪边界过宽（缺少 ±1 页邻接约束与数值边界守卫）。
- **解决方案**：自适应段落合并 + `_KV_FIELD_LINE_RE` 防表单 KV 过合并；修正 `_align` 零相似替换惩罚；符号字体白名单 PUA 归一（非符号字体高 PUA 占比 `>=0.35` 仍 Fail-Closed 报 CMap 损坏）；改为基于**变更子串**定级风险；`normalize.py` 先归一千分位并保留 1–5 位短整数；`semantic.py` 跨页 KV 消噪严限 `±1` 页紧邻键值配对；列表前缀过滤严限冒号/条款边界并拒绝数字/单位后缀。
- **关联变更与文档**：`docs/archive/A2_IMPLEMENTATION_REPORT.md`、`docs/archive/A2_TEST_AND_REGRESSION_REPORT.md`、`AGENTS.md`（PDF 不变量 #3/#4）。
- **验证证据与状态**：`[已修复并验证]` — A2 回归 + `test_baseline_evaluation.py`。
- **工程经验**：任何「降噪/合并/消噪」优化都会直接威胁召回率（如 A2 合并引发 `CTL-VAL-001 fn=1`），必须以 Ground Truth 0 漏检为硬门禁同步验证。
- **来源与可信度**：A2 报告 + `AGENTS.md` + Git ｜ **A 级** ｜ v2.0–v3.1。

#### `EK-PDF-05` 表格 bag-of-words 洗白、表头单位漏检与单行续表丢弃
- **首次发现与演进**：2026-11-26（`e3baf46`）修复列改名对齐崩溃；2026-12-02（`42d5268`）移除 bag-of-words 洗白；2026-12-03/06 修复单行续表丢弃与表头单位漏检（3 轮）。
- **分类 / 严重度 / 模块**：表格检测与证据融合 ｜ **P0** ｜ `pdf_compare/{tables,vector_table,fusion,graphics}.py`
- **环境、触发条件与现象**：(1) `_table_cells_present_on_opposite` 用无序词袋子串检查直接删减/降级差异，行列互换或数字移位被静默洗白；(2) 表头单位由「元」改为「万元」漏检；(3) 1 行续表尾被 `len(kept_rows) < 2` 丢弃，导致 7 条残留表框线误报；(4) Word 黑色填充细矩形表框线（`h=0.48pt`）逃逸 `_is_table_grid_line()` 刷屏 41 条 `missing_drawing`。
- **直接原因与深层根因**：融合层越权删除底层检测证据；表格识别依赖脆弱的行数/边框假设。
- **解决方案**：`fusion.py` 改为只对不可变 `DifferenceEvidence` 建立关联/佐证/冲突标记，严禁静默删除；引入匈牙利行对齐、`get_drawings()` 矢量拓扑/斑马纹建表、表头单位强制比对、单行续表保留与 Word 填充矩形边框过滤。
- **关联变更与文档**：`e3baf46`、`42d5268`、`docs/archive/A1/A2_IMPLEMENTATION_REPORT.md`、`AGENTS.md`（不变量 #2）。
- **验证证据与状态**：`[已修复并验证]`。
- **工程经验**：证据融合层（Fusion）只能「解释与关联」，绝不可「销毁原始检测证据」。
- **来源与可信度**：Git + A1/A2 报告 ｜ **A 级** ｜ v1.4–v3.1。

#### `EK-PDF-06` 非标准国密 SM2/SM3 签章（无 `/AcroForm`）漏检与 CA 边界
- **首次发现与演进**：2026-12-02（`42d5268`）发现真实保单签章未检；2026-12-06 补齐零依赖 SM2/SM3 密码学验证与诚实状态标记。
- **分类 / 严重度 / 模块**：PDF 对象与密码学验签 ｜ **P1** ｜ `pdf_compare/objects.py`
- **环境、触发条件与现象**：真实电子保单采用 `/BJCA:Annot` + `/BJCA.pkcs7.detached` 国密 SM2 签章且无 `/AcroForm`，PyMuPDF `get_sigflags()`/`widgets()` 返回空；`cryptography.pkcs7` 抛 `UnsupportedAlgorithm`。
- **影响**：签后篡改与签章缺失无法被发现。
- **解决方案**：全 xref 扫描 `/Type /Sig`、`ByteRange` 覆盖与 shadow-attack 间隙校验、零依赖实现 GM/T SM2/SM3 数学验签，并对未校验的 CA 信任链/CRL/OCSP/时间戳显式保持未验证诚实标记。
- **关联变更与文档**：`42d5268`、`development-log.md`（12-02/12-06）、`AGENTS.md`（不变量 #6）。
- **验证证据与状态**：`[已修复·待内网核验]` — 数学验签通过单测与真实样例，**PKI CA 信任链/CRL/OCSP 仍为已知能力边界（未实现）**。
- **来源与可信度**：Git + `AGENTS.md` + `development-log.md` ｜ **A 级** ｜ v2.0–v3.1。

#### `EK-PDF-07` Engine v3.1 14 项审计缺陷与 RC1 基线方法丢失回退
- **首次发现与演进**：2026-12-13 深度审计识别 `AUD-P0-01`..`P2-04` 共 14 项缺陷并发布 v3.1；随后在 Phase 0 核验发现 `main` 上丢失 `DocumentSession.telemetry_snapshot()` 与 `extract.py` `get_texttrace()`（致 8 个引擎测试失败、`vector_occlusion` 回退至 `27/29`），2026-12-13–14 通过 `candidate/engine-v3.1-recovery-win`（`1bce595` → `30de602`）恢复。
- **分类 / 严重度 / 模块**：引擎架构与基线治理 ｜ **P0** ｜ `pdf_compare/{session,extract,graphics,coverage_contract,difference_events,semantic_roi_visual,formula_ir}.py`、`doc_policies/product_manual.py`
- **环境、触发条件与现象**：(1) 不透明白框矢量遮挡文字（`vector_occlusion`）漏检；(2) 跨方向重排页零视觉兜底；(3) 多检测器输出碎片化（36.84%）；(4) `_unwrap_manual_lines` 在短公式行后吞并下一条款；(5) `main` 分支缺失 RC1 关键方法导致回归。
- **直接原因与深层根因**：缺少 Z 序追踪与统一事件聚合 IR；多分支并行演进时未做文件级 SHA-256 基线清单校验。
- **解决方案**：新增 `get_texttrace()` Z 序检测、144 DPI `semantic_roi_visual.py`、10 通道 `coverage-contract-v3.1`、`formula_ir.py`、`difference_events.py`（碎片化 36.84%→0%）；恢复 `telemetry_snapshot()` 与 `textZOrderSpans` 并显式命名为 `engine-v3.1-recovery-rc1`（严禁冒充历史冻结 RC1）。
- **关联变更与文档**：`1bce595`、`30de602`、`docs/audit/RC1_BASELINE_RECOVERY_PROPOSAL.md`、`docs/audit/ENGINE_V3_1_RECOVERY_ACCEPTANCE_REPORT.md`。
- **验证证据与状态**：`[已修复·待内网核验]` — `29/29` `test_v31_*` 通过；Gate 0 历史原始 RC1 文件缺失及 `engine_version.py` 15 字节清单差异待项目负责人宿主机 Git 终裁。
- **来源与可信度**：Git + `docs/audit/` 报告 ｜ **A 级** ｜ v3.1。

#### `EK-PDF-08` 仓库重命名后 `.venv` editable finder 指向旧路径致 `spawn` 崩溃
- **首次发现与演进**：2026-12-15 品牌更名将目录由 `Print-Platform` 迁至 `IntelliDiff` 后爆发。
- **分类 / 严重度 / 模块**：Python 运行时与子进程隔离 ｜ **P1** ｜ `backend/.venv/Lib/site-packages/__editable___*.py`、`direct_url.json`、`session.py`
- **环境、触发条件与现象**：单文档隔离比对（`COMPARE_USE_SUBPROCESS=true`、`spawn` 模式）崩溃：`AttributeError: 'DocumentSession' object has no attribute 'telemetry_snapshot'`，但主进程代码本身完全正常。
- **直接原因与深层根因**：`pip install -e .` 生成的 editable finder 与 `direct_url.json` 硬编码了原目录路径；`spawn` 子进程优先按 site-packages editable hook 导入了旧目录下的过期 `backend/app`。
- **解决方案**：修正 `backend/.venv` 中 `__editable___*.py` 与 `direct_url.json` 指向当前活跃 `backend/app`（或离线重建 venv）。
- **关联变更与文档**：`development-log.md`（12-15）、`AGENTS.md`（Runtime isolation #5）。
- **验证证据与状态**：`[已修复并验证]`。
- **工程经验**：移动/重命名 Python 仓库目录（含 Linux `/civs → /idiff` 迁移）后，必须核查 editable install 路径与 venv shebang，切忌假设 `sys.path[0]` 一定优先于 `.pth`/editable finder。
- **来源与可信度**：`development-log.md` + `AGENTS.md` + Antigravity 会话 `991ff9c9` ｜ **A 级** ｜ 全版本。

#### `EK-PDF-09` 产品说明书策略崩溃、非保单核心字段漏提与 `pdf_object` 批放行
- **首次发现与演进**：2026-12-03 Track B 审计集中发现并修复。
- **分类 / 严重度 / 模块**：文档策略插件与批量终验 ｜ **P1** ｜ `doc_policies/product_manual.py`、`batch_verify.py`、`batch_audit.py`、`report_export.py`
- **环境、触发条件与现象**：(1) `ProductManualPolicy._find_snippet` 遇 ASCII 括号版本标签 `(xxx版)` 抛 `AttributeError`；(2) 单边页脚判定 `is_page_footer(old) or is_page_footer(new)` 把与页脚错配的正文降级；(3) 自动路由平局误将产品说明书判为 `policy_contract`；(4) `batch_verify.py` 丢弃非保单 `coreChecks`/`documentKey`，且 `active_substantive` 遗漏 `pdf_object`/`graphic` 导致仅含签章/表单/附件篡改的文档被批处理放行；(5) `report_export.py` 静默丢弃无截图路径的文档级差异。
- **解决方案**：修复正则与双边页脚/路由逻辑；将 `pdf_object`/`graphic` 纳入高危阻断集；文档级差异无论有无截图均保留在报告中；统一由后端 `engineTask.coreChecks` 作为 `policy_contract`（16 项，已退役 `RiderSchedule`）与 `product_manual`（10 项）单一事实来源。
- **关联变更与文档**：`docs/archive/TRACK_B_AUDIT_AND_E2E_REPORT.md`、`docs/archive/A1_IMPLEMENTATION_REPORT.md`、`docs/core-fields-reference.md`。
- **验证证据与状态**：`[已修复并验证]`。
- **来源与可信度**：Track B & A1 审计报告 ｜ **A 级** ｜ v2.0–v3.1。

---

### 3.2 多格式比对平台与原生引擎安全/准确性

#### `EK-MF-01` 统一协议适配器字段形态失配与 Fail-Closed 击穿
- **首次发现与演进**：2026-12-14 Phase 0–1 独立审计发现 3 项 P0 级缺陷，随即在同一阶段（`05febae` 前）修复。
- **分类 / 严重度 / 模块**：统一协议与适配器 ｜ **P0** ｜ `compare_platform/{protocol,service}.py`、`compare_engines/pdf_engine.py`、`src/utils/unifiedCompare.ts`
- **环境、触发条件与现象**：(1) `protocol.py` 按列表 `[x0,y0,x1,y1]` 解析坐标，而 Engine v3.1 实际输出 `{x0,y0,x1,y1}` 字典，导致全部 PDF 坐标静默丢失；(2) `summary.coverageCompleteness` 字典被强转字符串 `"unknown"`，且 `validate_unified_result()` 允许 `completeness == "unknown"` 时输出 `PASS`（击穿 Fail-Closed）；(3) `PATCH /api/v1/compare/tasks/{id}/diffs/{diffId}` 将统一状态（`pending`/`false_positive`/`exempted`/`ignored`）透传给只认 `unreviewed|confirmed|rejected` 的 `pdf_compare_store.set_review()`，引发 HTTP 400 且回读丢失 `rejected → false_positive`；(4) `list_tasks()` 存在 N+1 查询且先切片后过滤 `format_family`，`create_task()` 缺异常补偿回滚，`cancel_task()` 缺终态守卫。
- **直接原因与深层根因**：Phase 0–1 开发者使用手造合成假数据写单测，未用真实 Engine v3.1 输出做端到端契约对账。
- **解决方案**：对齐真实 Engine v3.1 字段形态；强制 `completeness == "unknown"` 禁发 `PASS`；实现复核状态双向映射；修复 `service.py` 过滤分页、事务回滚与终态守卫。
- **关联变更与文档**：`05febae`、`docs/proposals/PHASE_0_1_INDEPENDENT_AUDIT_AND_ACCEPTANCE_REPORT.md`、`docs/adr/ADR-0001-unified-diff-protocol-and-task-authority.md`。
- **验证证据与状态**：`[已修复并验证]` — `test_compare_platform_protocol.py` 全通过。
- **工程经验**：薄适配层（Adapter）的集成测试**必须**消费下游真实引擎产物（而非手造 mock JSON），否则字段形态漂移会被测试完美掩盖。
- **来源与可信度**：Phase 0–1 独立审计报告 + Git ｜ **A 级** ｜ 多格式平台 v1.0+。

#### `EK-MF-02` Phase 2–3 多格式原生引擎 19/48 准确性与安全 PoC 缺陷
- **首次发现与演进**：2026-12-14 Phase 4 独立 Ground Truth 审计发现 48 用例初始仅通过 29/48（60.42%，Fail-Closed 有效率仅 54.55%），逐项修复至 48/48（100%）。
- **分类 / 严重度 / 模块**：多格式原生引擎与安全防护 ｜ **P0** ｜ `compare_engines/{text,json,xml,yaml,csv,image,markdown,code}_engine.py`、`MarkdownDiffViewer.tsx`
- **环境、触发条件与现象**：
  - **TXT**：非法 UTF-8 替换字符解码未触发 `REVIEW_REQUIRED`；伪装文本的二进制文件未 Fail-Closed `INCOMPLETE`。
  - **JSON**：大整数经 `float` 比较发生 64 位精度截断；缺嵌套深度上限（`MAX_JSON_DEPTH=128`）。
  - **XML**：未在解析前阻断 `<!DOCTYPE>` / `<!ENTITY>` / `<!ELEMENT>` / `<!ATTLIST>` / `<!NOTATION>`（XXE/实体炸弹风险）；忽略混合内容 `.tail` 文本。
  - **YAML**：`!!python/object` 与流式容器锚点炸弹（`[*prev, *prev]` 在纯 Python 回退解析器中漏防）；同层重复键静默覆盖。
  - **CSV**：未检测公式注入单元格（`=CMD`/`+`/`-`/`@`）；不等长行静默截断/补齐；列表型 `primaryKey` 被强转字符串 `"['id']"`；重复主键跳过行未记入 `uninspectedRegions`。
  - **Image**：缺解码前 40M 像素炸弹校验与 PNG IDAT 流式有界解压；纯 Python 逐像素循环耗时 `912.67ms`。
  - **Markdown**：GFM 表格单元格内 `<svg onload=...>` 与含控制字符 URL 绕过 XSS 清洗。
  - **Code**：Python `SyntaxError` 降级误判 `FAIL` 而非 `REVIEW_REQUIRED`（`partial` 覆盖）；多行三引号字符串注释剥离缺陷；长文件对齐 `874.48ms`。
- **解决方案**：全量加固上述 8 项引擎不变量（详见 [`AGENTS.md`](AGENTS.md) 多格式平台不变量 #7），并通过 `bytearray` 切片、同值行短路、$O(N)$ 前后缀裁剪将 Image 提速 `14.54×`（62.75ms）、Code `6.95×`（125.75ms）、Markdown `2.65×`（179.14ms）。
- **关联变更与文档**：`05febae`、`docs/proposals/PHASE_4_AUDIT_AND_RC_ACCEPTANCE_REPORT.md`、`backend/tests/ground_truth/multi_format/manifest.json`、`backend/tests/test_multi_format_accuracy_and_security.py`。
- **验证证据与状态**：`[已修复并验证]` — 48/48 Ground Truth + 安全 PoC 全通过（宿主机 Pillow/OpenCV/PyYAML 双路径对账待 Phase 5 补测）。
- **来源与可信度**：Phase 4 审计报告 + 测试套件 ｜ **A 级** ｜ 多格式平台 v1.0+。

#### `EK-MF-03` `formats.py` 层级反转与内嵌预览桥 `server.ts` 安全/资源缺口
- **首次发现与演进**：2026-12-14 Phase 4 审计发现（`DEF-P4-005/006/017/019`、`SEC-08/09/10`）并完成修复。
- **分类 / 严重度 / 模块**：架构分层与安全边界 ｜ **P1** ｜ `compare_platform/{formats,resource_guard}.py`、`server.ts`、`cli_runner.py`、`benchmark_multi_format.py`
- **环境、触发条件与现象**：(1) 平台基础层 `formats.py` 反向导入业务引擎 `code_engine.py` 常量；(2) 内嵌 Node 预览桥 `server.ts` 缺失安全响应头（`X-Content-Type-Options`/`Referrer-Policy`/`X-Frame-Options`），13 个管理/写接口缺 RBAC、4 个写接口允许 Mass Assignment、缺 CSRF/文件名清洗/并发限流（429）/超时强杀（504）；(3) `benchmark_multi_format.py` 在计时迭代内开启 `tracemalloc` 污染首轮耗时。
- **解决方案**：打破 `formats.py` 反向依赖；在 `server.ts` 对齐 FastAPI 的安全头、13 项 RBAC、4 项字段白名单、并发上限 4（429）、子进程超时强杀（504）及 30 任务环形缓冲；移除计时循环内的 `tracemalloc`。
- **关联变更与文档**：`05febae`、`docs/proposals/PHASE_4_AUDIT_AND_RC_ACCEPTANCE_REPORT.md`、`AGENTS.md`。
- **验证证据与状态**：`[已修复并验证]`。
- **来源与可信度**：Phase 4 审计报告 ｜ **A 级** ｜ 多格式平台 v1.0+。

---

### 3.3 CPU、内存、并发、超时与资源治理

#### `EK-PERF-01` PDF 重复解码、PyMuPDF 隐式 ONNX 布局分析与 PDFium 并发崩溃
- **首次发现与演进**：2026-11-26（`e3baf46`）解决重复打开与 XRef 解码；2026-12-09（`252b871` / v3.0）定位 PyMuPDF 1.27+/2.x 隐式 ONNX 与 `pypdfium2` 线程崩溃。
- **分类 / 严重度 / 模块**：性能瓶颈与原生库线程安全 ｜ **P0** ｜ `pdf_compare/{engine,session,tables,vector_table,visual}.py`
- **环境、触发条件与现象**：(1) 60 页相同 PDF 耗时 57.87s，128 页 PDF 重复解码同一图片 XRef 2,224 次，12 页视觉耗时 17.25s；(2) 本地 40 页密表 PDF 耗时 31.43s（~785ms/页）；(3) 多线程渲染触发 `pypdfium2` C 层崩溃。
- **直接原因与深层根因**：每任务重复打开文档 6–8 次且无 XRef 缓存；PyMuPDF `find_tables()` 默认隐式调用隐藏 ONNX 神经布局分析（+250–370ms/页）；`pypdfium2` C API 非线程安全。
- **解决方案**：字节一致短路（57.87s→0.49s）、`DocumentSession` 单次打开 + XRef 缓存 + 像素完全一致视觉短路（17.25s→0.14s）；所有 `find_tables()` 显式传 `use_layout=False`；`pypdfium2` 调用受全局 `_PDFIUM_LOCK` 串行保护；单遍矢量抽取 + `uint8` 饱和差分（40 页降至 4.56s，70 页 8.20s）。
- **关联变更与文档**：`e3baf46`、`252b871`、`AGENTS.md`（Engine v3.0 不变量 #7）。
- **验证证据与状态**：`[已修复并验证]`。
- **工程经验**：升级 PyMuPDF 等底层原生库时，必须检查默认参数是否静默引入重型神经网络模型（ONNX）；C 绑定渲染库默认视为非线程安全。
- **来源与可信度**：Git + `development-log.md` + `AGENTS.md` ｜ **A 级** ｜ v1.4–v3.1。

#### `EK-PERF-02` `import paddleocr` 扼杀多线程与同步比对超时/僵尸子进程
- **首次发现与演进**：2026-12-07（`9e8db58`）与 2026-12-08（`8b71dd6`）修复，2026-12-13（`2f5fb1d`）进一步拉齐 Nginx 代理超时至 900s。
- **分类 / 严重度 / 模块**：并发、超时与进程管理 ｜ **P1** ｜ `ocr_qr.py`、`pdf_compare_store.py`、`App.tsx`、`deploy/nginx.conf`
- **环境、触发条件与现象**：长文档同步 HTTP 比对超时；66p vs 68p 视觉阶段耗 84.70s；`import paddleocr` 将 `OMP_NUM_THREADS` 强制覆写为 `1` 扼杀多核；前端切换文件后后端遗留僵尸比对子进程；200 DPI 全页二维码扫描耗 9.6s。
- **解决方案**：改为 `?async=true` + 1.2s 轮询 + 切文件自动调 `/cancel` 强杀子进程；共享 `registration_cache` + 下采样 ECC（`max_side<=640`，视觉 84.70s→27.05s）；显式配置 `PADDLE_OCR_CPU_THREADS`；改为对象级 ROI 二维码解码（9,617ms→23.4ms）；拉齐前后端与 Nginx 超时配置。
- **关联变更与文档**：`9e8db58`、`8b71dd6`、`2f5fb1d`、`AGENTS.md`（Runtime isolation #2/#3）。
- **验证证据与状态**：`[已修复并验证]`。
- **来源与可信度**：Git + `development-log.md` ｜ **A 级** ｜ v3.0+。

#### `EK-PERF-03` 温热子进程池缺启动握手致 `GLOBAL_RESOURCE_GOVERNOR` 槽位泄漏
- **首次发现与演进**：2026-12-12（`engine-v3.0-perf-rc2`）与 2026-12-16 修复。
- **分类 / 严重度 / 模块**：资源治理与进程池 ｜ **P0** ｜ `execution_governance.py`、`pdf_compare_store.py`
- **环境、触发条件与现象**：单槽位环境下任务在队列中超时 120s，报错 `active slots 1/1` 永久卡死，需重启服务才能恢复。
- **直接原因与深层根因**：`_WarmCompareSlot` 缺乏显式启动就绪握手与超时上限；当预热阻塞或子进程异常退出时，`_WARM_POOL.acquire` 未在 `try...finally` 中释放 `GLOBAL_RESOURCE_GOVERNOR` 跨进程租约，导致槽位泄漏。
- **解决方案**：增加显式启动就绪握手 + 30s 启动超时 + 真实用户任务到达时预热让路 + `try...finally` 租约保护确保异常必释放。
- **关联变更与文档**：`AGENTS.md`（Runtime isolation #1）、`development-log.md`（12-12/12-16）。
- **验证证据与状态**：`[已修复并验证]`。
- **工程经验**：凡跨进程信号量/租约获取，必须与 `try...finally` 成对绑定，且子进程池预热不得阻塞真实用户请求。
- **来源与可信度**：`AGENTS.md` + `development-log.md` ｜ **A 级** ｜ v3.0–v3.1。

#### `EK-PERF-04` 52–80+ 页扫描件 OCR 阶段超时误杀（`scan_pages` 遥测未接线）
- **首次发现与演进**：2026-12-17（`2ee0f5d`，Antigravity 会话 `494b9040`）内网实机暴露并修复（超时治理第 3 轮演进）。
- **分类 / 严重度 / 模块**：动态超时预算与隔离执行 ｜ **P0** ｜ `execution_governance.py`、`pdf_compare_store.py`、`batch_pipeline.py`
- **环境、触发条件与现象**：内网 Linux 服务器比对 52 页（含 57 页 OCR）扫描保单时，在已正常推进至 39/57 页时被强杀：`单阶段执行超时（单阶段执行超时（阶段ocr耗时246.7s > 246s，页数=52）），已强制终止隔离工作进程`（同时出现重复嵌套前缀）。
- **直接原因与深层根因**：(1) `scan_pages` 遥测从未接入预算计算（恒为 `0`），导致 `per_scan_page_seconds` 实际失效，大页数扫描件仅获静态基础配额；(2) OCR 完成后预算回缩；(3) 错误文案二次拼接。
- **解决方案**：接入粘性 `ocrPagesTotal` / `completedPages` 遥测与动态 OCR `stage_limit`；将 `per_scan_page_seconds` 由 4s 提至 8s、`hard_cap` 由 900s 提至 2400s，同时保留 120s `progress_stall_timeout`（真正卡死仍 120s 强杀）；去重超时错误前缀。
- **关联变更与文档**：`2ee0f5d`、Antigravity 会话 `494b9040`、`development-log.md`（12-17）。
- **验证证据与状态**：`[已缓解·待内网核验]` — 单元测试已覆盖，需在内网 52–80+ 页重扫描保单上实测验证。
- **工程经验**：长耗时计算任务的超时治理应区分**「进展停滞超时（stall timeout，短）」**与**「总时长硬上限（hard cap，按实际工作量动态伸缩）」**，绝不能误杀正在稳步推进的任务。
- **来源与可信度**：Git `2ee0f5d` + Antigravity 会话 `494b9040` ｜ **A 级** ｜ v3.1+。

#### `EK-PERF-05` Windows 4C/8GiB 真实 66/68p 30s 目标未达标与 122p 物理上限
- **首次发现与演进**：2026-12-10（`a62365b`）在 Windows 4 核 8 GiB Job Object 约束下对真实 66/68 页保单实测；Round 1 由 134.20s 降至 123.19s；Round 2 零拷贝候选反退化（84.07s→94.89s）已回退。另有 `REM-02` 记录 122 页全扫描件单进程 CPU OCR 超 420s。
- **分类 / 严重度 / 模块**：硬件性能边界 ｜ **P1** ｜ `ocr_qr.py`、`win_job_governance.py`、`pdf_compare_store.py`
- **环境、触发条件与现象**：纯 CPU 4C/8GiB 环境下重度扫描长保单 OCR 推理平均耗时 64.5s+，端到端 123.19s，**未能达到 30s 目标**。
- **解决方案与状态**：`[未解决/能力边界]` — 保留 Round 1 收益（Windows RapidOCR ONNX CPU Arena 钩子与真实 WorkingSet RSS 回收），诚实标记 30s 目标未达成；严禁用缓存最终结果或削减检测覆盖来「凑」达标。
- **关联变更与文档**：`a62365b`、`docs/archive/A1_TEST_AND_REGRESSION_REPORT.md`、`AGENTS.md`（PDF performance verification）。
- **来源与可信度**：Git + 实测日志 + `AGENTS.md` ｜ **A 级** ｜ v3.0–v3.1。

---

### 3.4 数据库设计、SQL 性能与迁移治理

#### `EK-DB-01` SQLite 长事务写锁冲突（`database is locked` 与登录卡死）
- **首次发现与演进**：2026-11-26（`e3baf46`）并发跑批触发 `database is locked`；2026-12-01（`bbd431d`）同步 PDF 比对阻塞 SQLite 登录写入（2 轮）。
- **分类 / 严重度 / 模块**：数据库并发与事务边界 ｜ **P1** ｜ `batch_pipeline.py`、`pdf_compare_store.py`
- **直接原因与深层根因**：在未提交的 SQLite 事务内执行长耗时 OCR/比对/证据裁图，长期霸占写锁。
- **解决方案**：在耗时计算前先行提交任务行；将证据裁图移出写锁临界区；增加锁重试；生产环境全面切换至 MySQL 8.0+。
- **关联变更与文档**：`e3baf46`、`bbd431d`。
- **验证证据与状态**：`[已修复并验证]`。
- **来源与可信度**：Git 历史 ｜ **A 级** ｜ v1.4+。

#### `EK-DB-02` 三轨 Schema 漂移与容器入口隐式自动迁移（`M0-DEF-01`）
- **首次发现与演进**：2026-12-09（`8699fe5`）与 2026-12-14（`ea3d39b`，Phase 0 审计 `M0-DEF-01`）集中收敛。
- **分类 / 严重度 / 模块**：数据库迁移治理 ｜ **P0** ｜ `schema_migrate.py`、`alembic/versions/`、`deploy/docker-entrypoint.sh`、`docs/mysql-schema.sql`
- **环境、触发条件与现象**：Alembic、手写 `docs/mysql-*.sql` 与运行时 `ensure_schema()` 三套结构定义各自演进，出现库名分裂（`ppf` vs `print_platform`）、4 处 ORM/DDL 失配、`mysql-schema.sql` 漏 `compare_tasks`；`docker-entrypoint.sh` 启动时隐式执行 `alembic stamp/upgrade head` 存在越权改库风险。
- **解决方案**：确立单一头 Alembic 链（`0003`–`0009`）；移除入口隐式自动迁移，改为默认启动只读 Fail-Closed 结构校验（仅显式 `DATABASE_AUTO_MIGRATE=true` 才迁移）；新增 `validate_baseline_13_tables_and_role_mapping()` 与 ORM/DDL 契约测试。
- **关联变更与文档**：`8699fe5`、`ea3d39b`、`docs/audit/PHASE0_FINAL_ACCEPTANCE_REPORT.md`。
- **验证证据与状态**：`[已缓解·待内网核验]` — 离线契约测试通过，内网生产 MySQL 8.0+ Gate B 只读巡检待执行。
- **来源与可信度**：Git + Phase 0 报告 ｜ **A 级** ｜ v3.1+。

#### `EK-DB-03` MySQL `errno 1101`（`TEXT` 列 `server_default=""`）阻断迁移
- **首次发现与演进**：2026-12-15（`d0fe775`，Antigravity 会话 `8fee4140`）内网执行 `alembic upgrade head` 报错后当日修复。
- **分类 / 严重度 / 模块**：MySQL 方言兼容性 ｜ **P0** ｜ `alembic/versions/20261213_0007_*.py`、`20261214_0008_*.py`
- **环境、触发条件与现象**：在 SQLite 单测中完全正常的 `sa.Column(..., sa.Text(), nullable=False, server_default="")` 在真实 MySQL 8.0 上直接报 `errno 1101: BLOB, TEXT, GEOMETRY or JSON column can't have a default value`。
- **解决方案**：移除 `last_error`、`reason`、`error_message` 等 `TEXT` 列的 `server_default=""`，改由应用层与模型默认值兜底。
- **关联变更与文档**：`d0fe775`、Antigravity 会话 `8fee4140`。
- **验证证据与状态**：`[已修复并验证]`。
- **工程经验**：SQLite 对 `TEXT` 默认值、外键与排序缓冲远比 MySQL 宽松；凡新增 Alembic 迁移必须对照 MySQL 8.0 严格模式审查 `TEXT/JSON/BLOB` 列定义。
- **来源与可信度**：Git `d0fe775` + Antigravity 会话 `8fee4140` ｜ **A 级** ｜ v3.1+。

#### `EK-DB-04` 批量触发瞬态 `HTTP 503`（轮询 `FOR UPDATE` 引发 InnoDB 锁等待）
- **首次发现与演进**：2026-12-17（`2ee0f5d`，Antigravity 会话 `494b9040`）内网实机暴露并修复。
- **分类 / 严重度 / 模块**：InnoDB 锁竞争与并发接口 ｜ **P1** ｜ `batch_audit.py`、`api/v1/batch.py`、`BatchJobsPanel.tsx`
- **环境、触发条件与现象**：前端点击「立即执行跑批」瞬间闪现 `数据库暂不可用，请稍后重试或联系管理员`（HTTP 503），几秒后消失且任务正常执行。
- **直接原因与深层根因**：`GET /batch/jobs` 轮询调用 `recover_stale_running_jobs()`，在 InnoDB `REPEATABLE READ` 下直接对活跃 `RUNNING` 行执行 `SELECT ... FOR UPDATE`，与 `POST /batch/jobs` 的审计写入及前端 8+ 并发刷新请求产生锁等待/死锁。
- **解决方案**：改为两阶段无锁读预检 + 仅在确有陈旧行时定点 `FOR UPDATE SKIP LOCKED`；`_safe_recover_stale_running_jobs()` 优雅降级；审计提交加重试/降级；前端乐观插入 + 请求去重。
- **关联变更与文档**：`2ee0f5d`、Antigravity 会话 `494b9040`。
- **验证证据与状态**：`[已缓解·待内网核验]`。
- **工程经验**：只读列表查询（`GET`）绝不可无条件附带 `SELECT ... FOR UPDATE` 副作用写操作。
- **来源与可信度**：Git `2ee0f5d` + Antigravity 会话 `494b9040` ｜ **A 级** ｜ v3.1+。

#### `EK-DB-05` MySQL `errno 1038 (Out of sort memory)` 击穿台账分页与归档
- **首次发现与演进**：2026-12-17 首轮在 `e483904` 修复 `list_records()` 分页与 `alembic 20261217_0009` 索引；同日在内网归档与轮次对比路径再次暴露（复发第 2 轮），当前修复位于工作区未提交 WIP。
- **分类 / 严重度 / 模块**：MySQL 排序内存与查询设计 ｜ **P0** ｜ `records.py`、`analytics.py`、`batch_report.py`、`batch_verify.py`、`alembic/versions/20261217_0009_*.py`
- **环境、触发条件与现象**：验收台账列表查询、批量归档与轮次对比在真实 MySQL 8.0（默认 `sort_buffer_size = 256KB`）下频发 `MySQL errno 1038 (Out of sort memory)` 及 503 读超时。
- **直接原因与深层根因**：(1) `verification_records` 缺少 `created_at` / `(deleted_at, created_at)` 索引；(2) `list_records()`、`create_record()`、`get_record_round_comparison()` 对包含 5 个 MB 级 JSON/TEXT 大列的 `SELECT *` 直接做 `ORDER BY`，撑爆 256KB 排序缓冲；(3) `batch_verify.py` 误将临时文件名 `old-platform.pdf` 写入 `documentKey`，把无数无关保单串成同一分组放大排序集；(4) `/batch/ledger-reports` N+1 加载 `pdf_compare_tasks.result_json`；(5) `0006/0007` 非幂等、缺 MySQL `1205/1213` 死锁提交重试。
- **解决方案**：`list_records()` 改为两阶段 ID-first 分页（`e483904`）；`create_record()` / `get_record_round_comparison()` 改为轻量 `(id, round_no)` 投影且强制以权威 `policy_no` 作为 `documentKey`（未提交 WIP）；`core_matrix_only=True` 跳过 `result_json` 加载；补齐 `20261217_0009` 复合索引、`mysql-migration-v3.sql` 及 MySQL `1205/1213` 事务重试。
- **关联变更与文档**：`e483904` + 当前未提交 WIP、`docs/DEPLOY_OFFLINE_LINUX.md`。
- **验证证据与状态**：`[已修复·待合入]` — `list_records` 已合入 `e483904`，`create_record`/轮次对比/`documentKey` 修复在当前工作区 WIP 中，需单独验收合入并在内网 256KB `sort_buffer_size` MySQL 实机复验。
- **工程经验**：MySQL 中凡包含 `LONGTEXT/JSON` 大字段的宽表，严禁在无覆盖索引的 `SELECT *` 上执行 `ORDER BY`；必须采用「先按索引取主键 ID / 轻量列，再按 ID 回表」的两阶段查询。
- **来源与可信度**：Git `e483904` + 工作区 diff + `DEPLOY_OFFLINE_LINUX.md` ｜ **A 级** ｜ v3.1+。

#### `EK-DB-06` `workbench_settings.schedule_time` `VARCHAR(5)` 引发 `errno 1406` 击穿「报告中心」
- **首次发现与演进**：2026-12-22 生产离线升级（`VM-0-73-kylin`）现场发现并当日完成代码级双层加固。
- **分类 / 严重度 / 模块**：MySQL 列宽度契约与启动校验 ｜ **P0** ｜ `schema_migrate.py`、`workbench_settings.py`、`docs/mysql-migration-v3.sql`
- **环境、触发条件与现象**：存量库仅补跑 `v2.1`/`v2.2`、漏跑新版 `v3` 的 `6b` 扩列段时，应用可正常启动，但打开「报告中心」提示「数据库暂不可用，请稍后重试或联系管理员」；`server.log` 与 `journalctl -u idiff` 记录 `GET /api/v1/workbench-settings` 与 `GET /api/v1/batch/ledger-reports` 均报 `DataError(1406, "Data too long for column 'schedule_time' at row 1")`。
- **直接原因与深层根因**：旧版 `docs/mysql-migration-v2.sql` 将 `workbench_settings.schedule_time` 建为 `VARCHAR(5)`；`ensure_settings()` 在默认 `batch_cron="30 11,16 * * *"` 下自动将 `08:00 / 60m` 升级写入 `11:30,16:30`（11 字符）并 `flush()`，而启动校验 `validate_deployed_schema` 此前仅校验表/列存在性、未校验列长度。
- **解决方案**：(1) 根治：执行 `docs/mysql-migration-v3.sql` `6b` 段或 `ALTER TABLE workbench_settings MODIFY COLUMN schedule_time VARCHAR(64) NOT NULL DEFAULT '11:30,16:30'`；(2) 代码兼容与防复发：`validate_deployed_schema()` 在 MySQL 方言下检测到 `schedule_time < 64` 时输出醒目 `WARNING`（**不阻断启动**，避免 DBA 未扩列时服务直接起不来）；`ensure_settings()` 将旧默认值自动升级纳入 `begin_nested()` `SAVEPOINT`，遇 `DataError` 仅回滚该升级、保留原值并记告警，确保「报告中心」与「工作台设置」正常运行；`update_settings()` 遇 `schedule_time` `DataError` 时返回明确的 `400 validation_error` 提示仅支持单时刻。
- **关联变更与文档**：`schema_migrate.py`、`workbench_settings.py`、`test_schema_migrate.py`、`DEVLOG.md`、`docs/DEPLOY_OFFLINE_LINUX.md`（第十节）。
- **验证证据与状态**：`[已修复并验证]` — 已通过 `test_validate_deployed_schema_warns_on_short_mysql_schedule_time` 与 `test_ensure_settings_survives_schedule_time_data_error` 单测。
- **来源与可信度**：现场日志截图 + 源码实现 + `pytest` ｜ **A 级** ｜ v1.0.0+。

---

### 3.5 批量任务、青云存储与外部数据源配对

#### `EK-BAT-01` 批量任务无执行记录、取消失效与 `work/` 残留
- **首次发现与演进**：2026-11-20（Antigravity 会话 `ba0fc4f1`）重构全链路批量审计表；2026-11-26（`e3baf46`）修复取消漏检、`work/` 残留与源件移动污染；2026-11-27 确立源 PDF 严格只读红线。
- **分类 / 严重度 / 模块**：批量任务生命周期 ｜ **P0** ｜ `batch_runner.py`、`batch_pipeline.py`、`batch_audit.py`、`s3_client.py`
- **环境、触发条件与现象**：早期跑批失败/中断不生成任务记录；取消任务因 ORM identity map 缓存失效；异常退出遗留 `work/` 中间文件；`pdf/old/` 子目录泄漏进 `pdf/` 扫描；同前缀重复触发无锁。
- **解决方案**：建立 `batch_jobs` / `batch_job_items` / `batch_job_events` / `batch_job_findings` 全链路落库（任何启动必有记录 + 崩溃恢复 `INTERRUPTED`）；实时查库检测取消信号；`409` 前缀重入锁；确立「本地与 S3 源 PDF 严格只读、绝不移动/改名/删除」红线。
- **关联变更与文档**：`e3baf46`、`docs/batch-s3-layout.md`、`docs/superpowers/plans/2026-11-20-batch-audit-trail.md`。
- **验证证据与状态**：`[已修复并验证]`。
- **来源与可信度**：Git + 审计规划 + Antigravity 会话 `ba0fc4f1` ｜ **A 级** ｜ v1.2+。

#### `EK-BAT-02` 外部数据源连接池泄漏、重复 `BUSINESS_NO` 错选与无超时
- **首次发现与演进**：2026-12-10（`a62365b`）与 2026-12-13（`e42f243`）分两轮加固。
- **分类 / 严重度 / 模块**：外部数据库集成 ｜ **P1** ｜ `pub_email_client.py`、`oracle_client.py`、`deploy/docker-compose.yml`
- **环境、触发条件与现象**：外部 MySQL 每次查询 `dispose()` 引发连接抖动/泄漏；缺少 `read_timeout`/`write_timeout`；Oracle `PUB_EMAIL_SEND` 出现重复 `BUSINESS_NO` 且不同 `EDOR_URL` 时无序选错（`ROWID` 排序不可靠）；Compose 环境变量插值意外覆盖 `.env`。
- **解决方案**：改为进程级单例连接池 + 关闭时 `dispose_cached_pub_email_providers()`；重复记录 URL 冲突时 Fail-Closed 报 `DUPLICATE_CONFLICT`；显式配置读写超时、有界只读重试与日志凭据脱敏。
- **关联变更与文档**：`a62365b`、`e42f243`、`docs/audit/PHASE0_FINAL_ACCEPTANCE_REPORT.md`、`docs/audit/GATE_B_EVIDENCE_AND_APPROVAL_PACKAGE.md`。
- **验证证据与状态**：`[已缓解·待内网核验]` — 内网 Oracle `PUB_EMAIL_SEND` 真实索引与排序列待 Gate B 实机确认。
- **来源与可信度**：Git + Phase 0 / Gate B 报告 ｜ **A 级** ｜ v3.0+。

#### `EK-BAT-03` 手动跑批时间窗边界错误、历史全天归零与缓存/指纹阻断重跑
- **首次发现与演进**：2026-12-11（`06c0351`、`4e1d289`，Codex 会话 `01a262e1`）首次修复无 `LastModified` 部分小时错命中与历史续跑丢失 `pipelineMode`；2026-12-17（`2ee0f5d` + Antigravity 会话 `578f99b9`）暴露历史日期全天返回 0 单及手动重跑仍被本地缓存/指纹拦截，形成当前工作区 WIP 端到端重构。
- **分类 / 严重度 / 模块**：时间窗口、去重与重跑语义 ｜ **P0** ｜ `s3_client.py`、`batch_runner.py`、`batch_audit.py`、`api/v1/batch.py`、`BatchJobsPanel.tsx`
- **环境、触发条件与现象**：
  1. 无年份路径混入去年文件；对象缺 `LastModified` 时部分小时窗误把整小时目录纳入命中；
  2. 历史任务无 `pipelineMode` 时，配置切换后点击续跑误用新数据源；
  3. 选历史日期执行全天 `[00:00, 24:00)` 扫描时，`day` 布局仍按对象 `LastModified` 同日过滤，导致次日同步入桶文件被全部滤掉（返回 0 单），且前端选历史日期保留了「今日当前时间」作终点；
  4. 已跑过批次的时间窗再次点击「立即执行跑批」（`force=True`）仍读取 `qingcloud_pdf_downloads` 本地缓存（`qingcloud_reused=1`）或被指纹跳过；全失败批次误标 `COMPLETED_WITH_ERRORS`，零匹配误标 `COMPLETED`。
- **解决方案**：业务时区半开区间 `[start, end)` 持久化与历史 `pipelineMode` 来源还原（`06c0351`/`4e1d289`）；`day` 布局全天窗以目录路径为权威业务日（保留跨年防误扫与部分窗严格过滤）、前端选历史日期自动设 `[00:00, 24:00)`、手动 `force=True`（`MANUAL_FULL`）彻底绕过指纹与 S3 本地缓存、收紧 `summarize_job()` 终态（全败→`FAILED`、零匹配→`COMPLETED_WITH_ERRORS`）（未提交 WIP）。
- **关联变更与文档**：`06c0351`、`4e1d289`、`2ee0f5d` + 当前 WIP、`backend/tests/test_batch_time_window_boundaries.py`、`AGENTS.md`（不变量 #9）。
- **验证证据与状态**：`[已修复·待合入]` — 第一轮已合入并回归，第二轮手动全量重跑重构位于当前工作区未提交 WIP。
- **来源与可信度**：Git + Codex 会话 `01a262e1` + Antigravity 会话 `578f99b9` ｜ **A 级** ｜ v3.0+。

#### `EK-BAT-04` 打印商本地目录（`VENDOR_PDF_DIR`）扁平匹配漏配与权限误判
- **首次发现与演进**：2026-12-16 接入 `qingcloud_local` 模式后，2026-12-17（Antigravity 会话 `578f99b9`）在深度审计中发现并重构（位于当前工作区 WIP）。
- **分类 / 严重度 / 模块**：打印商文件配对 ｜ **P1** ｜ `vendor_pdf_loader.py`、`s3_client.py`、`batch_runner.py`、`batch_pipeline.py`
- **环境、触发条件与现象**：打印商实际文件存放在子目录或使用大写 `.PDF` 后缀时，扁平路径 `{VENDOR_PDF_DIR}/{policyNo}.pdf` 全部漏配为 `WAITING_PAIR`；`s3_client.py` 时间窗模式覆盖了归一化保单号；目录不可读时被误归为 `NOT_FOUND`。
- **解决方案**：实现单遍只读递归 `scan_vendor_pdf_index()`，带符号链接越界防线、精确+归一化双索引（防短号子串碰撞）、日期消歧/`MATCH_CONFLICT`、以及 `SCAN_ERROR` / `DIR_PERMISSION_DENIED` / `NOT_FOUND` 明确区分（未提交 WIP）。
- **关联变更与文档**：当前工作区 WIP（`vendor_pdf_loader.py`、`test_vendor_local_pdf_pipeline.py`）。
- **验证证据与状态**：`[已修复·待合入]`。
- **来源与可信度**：工作区 diff + Antigravity 会话 `578f99b9` ｜ **A 级** ｜ v3.1+。

---

### 3.6 OCR 与私有化 AI 基座集成

#### `EK-AI-01` 麒麟/VM 触发 Paddle `SIGILL`、无 AVX `sys.exit(1)` 与缺 `libgomp`
- **首次发现与演进**：2026-12-07 离线审计（Antigravity `1ca524f1`）与 2026-12-09（`806b2c5`）解决。
- **分类 / 严重度 / 模块**：OCR 运行时与 CPU 指令集兼容 ｜ **P0** ｜ `ocr_qr.py`、`start.sh`、`backend/vendor/syslibs/x86_64/libgomp.so.1`
- **环境、触发条件与现象**：(1) 精简 Linux（`rockylinux:8` 等）缺 `libgomp.so.1` 致 `libpaddle.so` 加载失败；(2) 无 AVX 指令集 CPU 上 `import paddle` 内部调 `sys.exit(1)`，普通 `except Exception` 无法捕获直接杀死主进程；(3) 麒麟/虚拟化 CPU 及 QEMU amd64 模拟在 Paddle IR 图融合 `SelfAttentionFusePass` 处触发 `SIGILL` 非法指令崩溃。
- **解决方案**：离线包内置 `libgomp.so.1` 并在 `start.sh` / `ocr_qr.py` 预加载；捕获 `SystemExit` 自动回退 RapidOCR；初始化前显式注入 `FLAGS_use_mkldnn=0` / `FLAGS_enable_mkldnn=0` / `FLAGS_enable_ir_optim=0` / `PADDLE_OCR_DISABLE_MKLDNN=1`；提供 `OCR_ENGINE_PREFERENCE` 显式切换。
- **关联变更与文档**：`806b2c5`、`docs/OFFLINE_VERIFICATION_REPORT.md`、`docs/DEPLOY_OFFLINE_LINUX.md`。
- **验证证据与状态**：`[已缓解·待内网核验]` — 离线机制已验证；真实 x86_64 物理机 PaddleOCR 推理需在目标机实测（ARM64 下 QEMU 模拟仍受 `SIGILL` 限制）；无 AVX 机器回退 RapidOCR 后扫描页无法标 `verified`。
- **来源与可信度**：Git `806b2c5` + `OFFLINE_VERIFICATION_REPORT.md` ｜ **A 级** ｜ v3.0+。

#### `EK-AI-02` 内网 AI 基座 HTTP `401`（`urllib` Header 改写 + `appId` 拒收）
- **首次发现与演进**：2026-12-15（`380d564`，Antigravity 会话 `2ae474b7`）内网实机定位修复；2026-12-16 补充 401 A/B 诊断与凭证指纹缓存（2 轮）。
- **分类 / 严重度 / 模块**：AI 网关认证与 HTTP 协议栈 ｜ **P0** ｜ `model_scene.py`、`scripts/doctor.py`、`.env.example`
- **环境、触发条件与现象**：内网 Linux 部署后 `getToken` 成功，但调用场景接口恒返回 HTTP `401`；修改 `.env` 凭证后旧缓存令牌未失效；8s 默认超时过短。
- **直接原因与深层根因**：Python 标准库 `urllib.request` 会将所有自定义请求头强制 `.capitalize()`（`token` → `Token`、`appId` → `Appid`），被内网大小写敏感网关直接 401 拒收；且直连场景接口拒绝多余 `appId` 头。
- **解决方案**：实现 `_ExactHeaderHTTPConnection` / `_ExactHeaderHTTPSConnection` 保留原始 Header 大小写；默认 `MODEL_SEND_APP_ID_HEADER=false`；令牌缓存绑定凭证指纹；遇 HTTP/业务 401 自动刷新令牌并回退纯 `token` 头；超时提至 30s；新增 `POST /api/v1/governance/ai-probe` 与 `doctor.py diagnose --check ai`（内置 401 Header A/B 诊断）。
- **关联变更与文档**：`380d564`、Antigravity 会话 `2ae474b7`、`AGENTS.md`（Matrix-Only AI #1）。
- **验证证据与状态**：`[已缓解·待内网核验]`。
- **工程经验**：对接国内政企/自研 HTTP 网关时，若网关校验驼峰或小写自定义头（如 `appId`/`token`），绝不能信任 `urllib.request` 默认 Header 规范化行为。
- **来源与可信度**：Git `380d564` + Antigravity 会话 `2ae474b7` ｜ **A 级** ｜ v3.1+。

#### `EK-AI-03` AI 基座 `code=400` 参模失配与「AI 调用情况」面板长期空白
- **首次发现与演进**：2026-12-10（`06c0351`）修复异常丢弃 `sub_traces`；2026-12-15（`380d564`、`513ea6b`）修复 `ai_invocation_logs` 未注册与全匹配跳过 AI；2026-12-16 修复 `code=400` 4 参 vs 3 占位符失配（3 轮）。
- **分类 / 严重度 / 模块**：AI 契约与可观测性 ｜ **P1** ｜ `model_scene.py`、`ai_observability_store.py`、`llm_triage.py`、`main.py`、`docs/ai-base-scene-prompts.md`
- **环境、触发条件与现象**：(1) 场景模板 `scenes/audit.txt` 仅含 3 个占位符，代码传 4 个参数触发 `code=400`；(2) `main.py` 未导入 `app.models.reliability` 且工作线程异常丢弃 `sub_traces`，叠加 MySQL 未跑 `20261213_0007` 建表，导致「AI 调用情况」面板永远空白；(3) 核心字段全一致时跳过矩阵 AI 复核；(4) 早期 `render_policy_prompt("triage")` 缺失 `policy_contract/triage.v1.txt` 抛 `FileNotFoundError`。
- **解决方案**：默认 `promptParams` 收敛至 3 键（并加模板占位符一致性测试）；全链路接入幂等 `persist_ai_traces()`（成功/失败/跳过全留痕）；全字段一致时同样触发只读矩阵 AI 复核（`513ea6b`）；补齐缺失提示词与异常捕获。
- **关联变更与文档**：`06c0351`、`380d564`、`513ea6b`、`docs/archive/TRACK_B_AUDIT_AND_E2E_REPORT.md`。
- **验证证据与状态**：`[已修复·待内网核验]`。
- **来源与可信度**：Git + Track B 报告 + Antigravity 会话 `2ae474b7` ｜ **A 级** ｜ v3.0+。

#### `EK-AI-04` 早期 AI 外发面失控（硬编码凭证/整页传图）与 Matrix-Only 收敛
- **首次发现与演进**：2026-11-25（`a1a6d03`）移除前端强制 216 DPI PNG 传 VLM；2026-11-26（`fed9b84`）清除硬编码内网 IP 与凭证；2026-12-10（`a62365b`）完成 Matrix-Only 全面收敛。
- **分类 / 严重度 / 模块**：AI 安全边界与治理 ｜ **P0** ｜ `model_scene.py`、`final_verify.py`、`newContractRecognizer.ts`
- **环境、触发条件与现象**：早期将高清整页图片发往远端 VLM、在源码硬编码内网地址与密钥、且允许客户端提交未经校验的矩阵快照。
- **解决方案**：全量收口至 `model_scene.review_matrix()`，仅传后端权威脱敏核心矩阵文本；增加敏感字段脱敏、保单号一致性硬拦截（`different_policy_numbers`）、随机 `matrixRef` 回显校验；页级 OCR 永久本地化，旧页级 AI 路由保留为返回未验证的兼容端点；单进程共享令牌刷新、限流与熔断状态（多副本独立计量）。
- **关联变更与文档**：`a1a6d03`、`fed9b84`、`a62365b`、`docs/ai-matrix-audit.md`。
- **验证证据与状态**：`[已修复并验证]`。
- **来源与可信度**：Git + `docs/ai-matrix-audit.md` ｜ **A 级** ｜ v3.0+。

#### `EK-AI-05` Document AI 跨平台 `os.kill(pid,0)` 误杀控制台、日志事务污染与批量隔离绕过
- **首次发现与演进**：2026-12-25 在 `feat/paddleocr-vl-document-ai`（PR #7）本地 Phase 2-QA 全量回归与真实浏览器 E2E 中同步检出并一次性收敛 6 类缺陷。
- **分类 / 严重度 / 模块**：跨平台进程治理、事务隔离与安全边界 ｜ **P0** ｜ `document_ai/state_store.py`、`document_ai/orchestrator.py`、`document_ai/config.py`、`api/v1/document_ai.py`、`src/App.tsx`、`test_ai_matrix_boundary.py`
- **环境、触发条件与现象**：(1) Windows 下 `os.kill(pid, 0)` 调用 Win32 `GenerateConsoleCtrlEvent(CTRL_C_EVENT, pid)` 直接中断父控制台进程组，且 `state_store.py` 缺少 Windows 跨进程文件锁；(2) `orchestrator.py` 中 `_persist_ai_invocation_best_effort()` 吞掉异常后外层继续执行 `sess.commit()`，在 SQLAlchemy 环境下触发 `PendingRollbackError` 致已完成推理被标 `FAILED`；(3) `POST /api/v1/document-ai/tasks/{task_id}/run` 硬编码 `is_batch=False` 未核查 `BatchJobItemRow`，存在人工接口绕过批量隔离风险；(4) `test_document_ai_integration.py` 未隔离 `state_file_path` 污染仓库 `.data/document_ai/`；(5) `App.tsx` 历史恢复分支（`/compare/pdf?taskId=...`）未挂载 `<DocumentAiEvidenceDrawer>` 且默认未按角色门控 `canTriggerDocumentAi`；(6) `paddle_client.py` 未登记至 `test_ai_matrix_boundary.py` 审计白名单。
- **解决方案**：(1) Windows 使用 Win32 `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION) + GetExitCodeProcess` 探活与 `msvcrt.locking` 跨进程锁，Linux 严格保留 `os.kill(pid, 0)` 与 `fcntl.flock`；(2) 将 `session.commit()` / `rollback()` 完整收拢进 `_persist_ai_invocation_best_effort()`，并在恢复流程补扫 DB 孤儿 `RUNNING` 行；(3) `trigger_task_document_ai()` 增加服务端 `_is_batch_compare_task()`（核查 `BatchJobItemRow.compare_task_id` 与结果标志）；(4) `DocumentAIConfig.from_env()` 增加非 `pytest` 场景 `.env` 低优先级回退；(5) `App.tsx` 在历史任务恢复视图挂载 `<DocumentAiEvidenceDrawer>` 并按 `reviewer`/`admin` 门控 `canTriggerDocumentAi`；(6) `test_ai_matrix_boundary.py` 显式登记已审计 `paddle_client.py`，并将 `PADDLEOCR_VL_INTEGRATION.md` 与 `verify_document_ai_intranet.py` 纳入离线打包清单。
- **关联变更与文档**：PR #7 合并至 `main`（`bed59f4`，Tag：`v1.0.0-docai-off-rc1`，默认 OFF）、`docs/PADDLEOCR_VL_INTEGRATION.md`。
- **验证证据与状态**：`[已合入主干·默认关闭·待内网核验]` — `main` 后端完整 `pytest`、前端 `npm run check`、OFF 零外调陷阱与真实本地进程 + 浏览器场景 A–F 全量通过；真实内网 Paddle 接口/MySQL/Linux `fcntl.flock`（`IV-01 ~ IV-07`）仍为 `DEFERRED`。
- **来源与可信度**：本地全量回归与真实浏览器 E2E 实证 ｜ **A 级（本地代码与 Mock E2E），内网实机 DEFERRED** ｜ v3.1+。

#### `EK-AI-06` Benchmark 真值信号泄漏、模拟回退误标真实证据、回放耗时失真与独立工具包隔离缺陷治理
- **首次发现与演进**：2026-12-25 在 Phase 4-Final 评估真实性治理（`feat/phase4a-intelligent-verification-eval`，封存 Tag：`phase4-final-eval-20261225`）中一次性根治 4 项 P0 评估完整性缺陷；随后在最终工程封存与脱离仓库隔离实测中补齐 4 项交付缺陷（`ctypes.WinDLL` 隔离、工具包自包含核心模块与解耦包标记、独立 ORM 回退与 `RecordingIntegrityError` Fail-Closed 传播）；后随分支收口统一合入 `main`。
- **分类 / 严重度 / 模块**：评估科学性与离线交付治理 ｜ **P0** ｜ `document_ai/evaluation/{providers,experiment_runner,metrics}.py`、`scripts/{run_document_ai_benchmark,verify_intranet_linux_mysql,build_intranet_acceptance_kit}.py`
- **环境、触发条件与现象**：(1) 早期实验运行器从 Ground Truth 注入页面信号/本地 OCR 块，并以 GT 预期 Token 反查覆盖情况，导致存在真值泄漏与虚高准确率；(2) `isRealModelEvidence` 仅按枚举判断，且真实/回放模式缺少 Provider 时可能静默退回 Mock；(3) 历史回放缺少 SHA-256/契约校验且 `run_controlled_ablation_suite` 曾吞噬 `RecordingIntegrityError` 返回 0；(4) `metrics.py` 修改全局 `ctypes.windll.psapi` 导致同进程 `test_win_job_governance.py` 失败；(5) v1.0 工具包漏打核心 `document_ai/*.py` 模块，且主仓 `backend/app/services/__init__.py` 会强制导入冻结 `pdf_compare` 引擎，另在 `from __future__ import annotations` 下函数内 `Mapped[...]` 触发 SQLAlchemy 2.x `MappedAnnotationError`。
- **解决方案**：(1) 建立「盲特征提取 → 冻结路由决策 → 实际引擎执行 → 独立盲差异候选生成 → `predictionSha256` 冻结 → 独立 GT 评分」双阶段无泄漏流水线；(2) 实现 `RealDocumentAIProviderAdapter`、`RecordedReplayProvider` 与 `evaluate_evidence_provenance`（本地回环 Mock 强制归类 `LOCAL_HTTP_MOCK_E2E` / `isRealModelEvidence=False`），并在 `experiment_runner.py` 中对 `(ProviderConfigurationError, RecordingIntegrityError)` 双重 Fail-Closed 重抛；(3) `metrics.py` 改为隔离实例化 `ctypes.WinDLL("psapi", use_last_error=True)`；(4) `build_intranet_acceptance_kit.py` 打包全部 `document_ai/*.py` 核心模块并生成解耦命名空间 `__init__.py`、`verify_intranet_linux_mysql.py` 改为 `Column(...)` 独立 ORM 回退，实现脱离源码仓 100% 独立执行。
- **关联变更与文档**：`phase4-final-eval-20261225`（已合入 `main`）、`docs/phase4a/*`、`backend/tests/test_phase4_final_integrity.py`。
- **验证证据与状态**：`[已合入主干·已验证·真机 DEFERRED]` — 完整非拼接后端回归 `623 passed, 4 skipped, 0 failed`（`379.47s`）、前端 `npm run check` `117/117 PASS`（`7.55s`）及脱离源码仓库隔离环境 8 项端到端校验全绿；真实内网模型 `IV-01 ~ IV-07` 保持 `DEFERRED`。
- **工程经验**：(1) 离线工具包必须在**脱离开发仓库的独立临时目录且清空 `PYTHONPATH` / 屏蔽 editable finder** 下实际执行全部 CLI 才算真正可交付；(2) Windows `ctypes` 禁止修改 `ctypes.windll.*` 全局单例的 `argtypes`，必须使用独立 `ctypes.WinDLL(...)` 实例。
- **来源与可信度**：全量回归 + 隔离工具包 E2E 实测 ｜ **A 级（工具与防泄漏机制），真实模型 DEFERRED** ｜ v3.1+。

#### `EK-AI-07` Document AI V1 整页双侧冗余调用、跨任务缓存 `pageNo` 串染与共享差异误染单侧路由
- **首次发现与演进**：2026-12-26 在 `feat/document-ai-performance-optimization` 专项审计及 A–F 受控消融测试中发现并彻底根治，已合入 `main`。
- **分类 / 严重度 / 模块**：Document AI 性能与准确性 ｜ **P0** ｜ `backend/app/services/document_ai/{orchestrator,cache,persistent_cache,roi_renderer,router_v2,single_flight,service}.py`
- **环境、触发条件与现象**：(1) 8C16G 无 Swap 纯 CPU 内网模型机（`10.154.0.54`）实测 VL 单行图 `52.12s`、复杂整页 `~1560s`（30 线程仅 1 线程满载，整机空闲 ~87%），而 V1 仍以 150 DPI 整页同页码循环双侧调用且无跨进程缓存与在途合并；(2) 旧 `DocumentAICache` 直接缓存携带首次任务 `page_no` 的 `PageParseEvidence`，跨任务命中时返回错误页码；(3) 消融实测暴露 `router_v2.assess_side_evidence()` 误将双侧共享差异上的 `evidence.hasOcrSource` 归因到已明确为干净原生文本的基准侧，导致单侧优化失效；(4) `DocumentAIService` 注入自定义单调 `clock` 时若未传递 `epoch_clock`，L2 持久化缓存沿用系统 `time.time()` 导致 TTL 模拟时钟漂移。
- **解决方案**：(1) 落地 `roi_renderer.py`（上下文保护裁剪、CropBox/旋转处理、内容感知自适应 DPI、逆坐标映射与 ROI vs 整页成本决策）及 `router_v2.py`（L0–L5 路由、真实 `pageMatches` 对齐与左右侧独立证据评估，干净原生侧绝不被对侧 `hasOcrSource` 污染）；(2) 建设 L1 内存 + L2 SQLite WAL `PersistentEvidenceCache`，以页码/任务中性格式持久化并在命中时重绑定 `target_page_no` 与 ROI 坐标，附 SHA-256 完整性校验与命名空间隔离；(3) 落地跨进程 `CrossProcessSingleFlight` 与区域级渐进式落盘/断点续跑；(4) 保留 `DOCUMENT_AI_PERF_OPT_ENABLED=false` 一键回退至 V1。
- **关联变更与文档**：`main`（原 `feat/document-ai-performance-optimization`）、`docs/DOCUMENT_AI_PERF_V2_REPORT.md`、`docs/DOCUMENT_AI_V2_AUDIT_AND_INTRANET_ACCEPTANCE.md`、`docs/PADDLE_CPU_BOTTLENECK_RESEARCH.md`、`backend/tests/test_document_ai_perf_v2.py`。
- **独立复审演进（2026-12-26 第二轮）**：独立代码审计进一步检出并修复 7 项残余缺陷（`AUD-V2-01` 否定词/极性词补入敏感上下文与高 DPI 保护；`AUD-V2-02`/`02b` 缺失 `oldPages`/`newPages` 元数据时禁止假定干净原生侧跳过单侧，并消除单侧 `uninspectedRegions` 对已对齐页生成重复伪插页；`AUD-V2-03` 规划期取消竖版 A4 预截断保护横版宽页 ROI 并统一整页/ROI 返回 `pdf_points_top_left_v1` 坐标系；`AUD-V2-04` `renew_in_flight_lease` 原子续租匹配 `singleFlight` 领导者租约；`AUD-V2-05` 精确以 `metadata["remoteInvoked"]` 计数远端调用、实测 `requestBuildMs`、加固 L2 SQLite `-wal`/`-shm` 为 `0600` 并于清理时 `PRAGMA wal_checkpoint(TRUNCATE)`；`AUD-V2-06` 消融运行器走异步持久化队列完成 VL 双档位验证）。
- **验证证据与状态**：`[已合入主干·默认关闭·待内网核验]` — V2 专项 17/17、Document AI 原有 27/27（共 44/44）、全量回归、OpenAPI/RBAC 契约与 `lightweight`/`vl` 双档位 A–F 消融（`SIMULATED_MOCK`）全通；真实内网模型性能验收（`IV-V2-01 ~ IV-V2-05`）仍为 `DEFERRED`。
- **来源与可信度**：独立代码审计 + 实测消融与跨进程并发回归 ｜ **A 级（本地机制与并发实测），内网实机 DEFERRED** ｜ v3.1+。

#### `EK-AI-08` Document AI 独立审计 12 项缺陷（P0 SSRF Fail-Open、Schema 缓存污染、跨语言误锁、同步孤儿与 `request.state.principal` 取值错位）
- **首次发现与演进**：2026-12-29 独立全链路源码审计与 38 项本地独立 HTTP Mock 测试一次性检出 `DEF-01` ~ `DEF-12`，并在隔离修复分支 `fix/docai-audit-remediation` 集中收敛。
- **分类 / 严重度 / 模块**：安全边界、契约校验、传输可靠性与任务治理 ｜ **P0** ｜ `document_ai/{security,normalizer,persistent_cache,paddle_client,service,orchestrator,config}.py`、`api/{deps,v1/document_ai,v1/pdf_compare}.py`、`src/utils/documentAiReadiness.ts`、`scripts/build_civs_offline_packages.py`
- **环境、触发条件与现象**：(1) `DOCUMENT_AI_ALLOWED_HOSTS` 为空时默认放行任意私有/回环目标且未做解析 IP 连接绑定（`DEF-04` P0）；(2) `normalizer.py` 对嵌套非法类型静默吞错转空并写入 L2 缓存，非整数 `errorCode` 引发 `ValueError` 逃逸且泄漏 Single-Flight 租约（`DEF-01`/`DEF-02`）；(3) `paddle_client.py` 匹配英文错误文本判断连接失败，中文 Windows 报错被误标永久 `remoteBusyUncertain`（`DEF-03`）；(4) 同步触发未做并发准入与定向领取，产生孤儿 `QUEUED` 任务并可能误领他任务（`DEF-05`）；(5) 既有离线包缺 `verify_intranet_linux_mysql.py` 且包含未裁剪研究目录与 `dirty=true` 标记（`DEF-06`）；(6) `api/v1/document_ai.py` 读取不存在的 `request.state.auth_principal`（真实键为 `request.state.principal` 字典），导致 `org_scope` 恒空且 `GET /status?probe=true` 可被非管理员绕过（`DEF-11`）。
- **解决方案**：(1) 强制空白名单 Fail-Closed、拒绝八进制/整数 IPv4 与内嵌凭据、DNS 解析后绑定 IP 连接；(2) 严格 Schema 与错误码校验、协议升至 `norm-v3` 并启动清理历史污染缓存、Single-Flight 领导者 `try/finally` 释放；(3) 迁移至既有离线 `httpx.Client` 实现独立 Connect/Read/Write/Pool 超时与跨语言 `errno`/`winerror` 异常分类，显式降级 `max_concurrency > 1` 并废弃死配置；(4) 同步预算守卫 + `claim_specific_queued_job()` 定向领取 + DB 孤儿恢复；(5) `deps.py` 统一 `get_principal_org_scope()` 与 `require_admin_access()`；(6) 前端落地 11 态就绪解析与能力边界披露，离线包排除 `evaluation/`、补齐内网实机验收及只读契约取证脚本并构建 `dirty=false` 候选包。
- **关联变更与文档**：`fix/docai-audit-remediation`、`docs/PADDLEOCR_VL_INTEGRATION.md`、`docs/DOCUMENT_AI_V2_AUDIT_AND_INTRANET_ACCEPTANCE.md`、`backend/tests/test_document_ai_audit_remediation.py`、`scripts/collect_paddle_contract_evidence.py`。
- **验证证据与状态**：`[已修复·待内网核验]` — 独立 Mock 38/38、Document AI 80/80、前后端全量回归及 42 核心文件指纹核对全绿；真实 `10.154.0.54` 契约仍为 `API_CONTRACT_SOURCE_INCOMPLETE`（`BLOCKED`），真机项 `DEFERRED`。
- **工程经验**：(1) 任何跨模块读取中间件写入的 `request.state` 字段，必须通过 `deps.py` 单一封装函数并经真实登录会话测试，防止手写属性名漂移长期沉默失效；(2) 异常分类严禁匹配操作系统本地化错误文案，必须依赖异常类、`errno`/`winerror` 与请求发送阶段。
- **来源与可信度**：独立审计实测 + 真实 HTTP Mock 回归 ｜ **A 级（本地代码与 Mock），内网真实契约 BLOCKED / 真机 DEFERRED** ｜ v3.1+。

#### `EK-AI-09` Document AI V3 基准画像 210× 图像解码瓶颈、共享信笺底图/600 DPI `ImageMask` 误判、稀疏页对比度与无框 `coreChecks` 覆盖视觉 ROI
- **首次发现与演进**：2026-12-31 在专项分支 `feat/docai-v3-profiler-precision-verification` 对真实脱敏 48 页横版基准保单样本（`REF-POLICY-001`）执行零 PII 本地确定性剖析及 A–G 受控消融时实测发现并一次性根治。
- **分类 / 严重度 / 模块**：PDF 剖析性能与路由精度 ｜ **P1** ｜ `document_ai/{profiler,visual_prescreen,router_v2}.py`
- **环境、触发条件与现象**：(1) PyMuPDF `page.get_text("dict")` 默认带 `TEXT_PRESERVE_IMAGES`，对 34 页 600 DPI `6066×4291` 1-bit `ImageMask` 条款页强行解码图像致 `extractMs` 达 `12,816 ms`；(2) P03–P11 核心原生页底层的共享 300 DPI 信笺装饰底图 XObject（`2953×2079`）被误判为全页扫描，导致健康原生表格被误升 L3；(3) 白底稀疏扫描页 `p95-p5` 为 0 误标低画质；(4) 模板匹配贪心顺序对齐在单页退化光栅化时错配后续同类扫描页；(5) 无 BBox 的 `coreChecks` 生成全页候选，在扫描页压过 L1-B 视觉预筛精准定位的差异 ROI。
- **解决方案**：(1) 显式剥离 `TEXT_PRESERVE_IMAGES` 标志，`extractMs` 由 `12,816 ms` 降至 `61 ms`（**210× 提速**）；(2) 新增 Pass 0 跨页 XObject `xref` 复用统计，区分 `native_with_stationery_bg`、`raster_body_native_chrome` 与 `scanned_image`，并补齐无线框高密数字现金价值表检测；(3) 改为前景墨迹百分位对比度与局部拉普拉斯清晰度评估；(4) 升级模板页面匹配为 `scipy.optimize.linear_sum_assignment` 全局最优指派；(5) 当 L1-B 视觉预筛证明 `≥50%` 精确像素一致块且无非重叠区时，保留精确视觉差异语义 ROI（同时严格保留 `cross_page_table` 与 `cmap_garbled` 整页护栏）。
- **关联变更与文档**：`feat/docai-v3-profiler-precision-verification`、`docs/DOCUMENT_AI_V3_ARCHITECTURE_AND_BENCHMARK.md`、`backend/tests/test_document_ai_v3_{profiler_and_prescreen,roi_and_coords,tiered_cache,router_and_fusion,acceptance_gates}.py`。
- **验证证据与状态**：`[已修复·待内网核验]` — 48 页真实脱敏样本实测剖析耗时 `20.6s → 7.73s`；后续在 V3.1 独立审计中进一步完成了全链路在线接线、人为蓝色遮盖去业务化修正及严格隔离消融重构（见 `EK-AI-10`）。
- **来源与可信度**：本地确定性剖析实测 + 单元测试 ｜ **A 级（本地算法），内网真实模型 DEFERRED** ｜ v3.1+。

#### `EK-AI-10` Document AI V3.1 独立审计 12 项缺陷（执行链未接线、多数值/前导零/日期/表头单位 Decimal 漏洞、小数点微墨迹盲区、600 DPI `ImageMask` 内存瓶颈与空标签误配）
- **首次发现与演进**：2026-12-31 在专项分支 `feat/docai-v3-profiler-precision-verification` 开展 V3.1 独立可信性审计与优化收敛期间，对 V3 真实执行链、算法安全边界与基准实验逐行复核，一次性检出并收敛 12 项缺陷（`AUD-V31-01` ~ `AUD-V31-12`）及 4 项接线期回归根因。
- **分类 / 严重度 / 模块**：全链路接线、精确数值/视觉防线、600 DPI `ImageMask` 性能与基准真实性 ｜ **P0** ｜ `document_ai/{orchestrator,imagemask_comparator,visual_prescreen,profiler,roi_renderer,router_v2,evidence_fusion,persistent_cache,service,config}.py`、`evaluation/perf_v3_benchmark.py`、`DocumentAiEvidenceDrawer.tsx`、`scripts/{profile_reference_pdf,collect_paddle_contract_evidence,build_civs_offline_packages}.py`
- **环境、触发条件与现象**：(1) `orchestrator.py` 在线路径未接线 V3 视觉预筛、已批准模板先验、C1/C2/C4 缓存，且未向 `fuse_deterministic_and_ai_evidence()` 传入 `manualReviewUnits` 与 `visualPrescreenResults`（`AUD-V31-01`）；(2) `evidence_fusion.py` 多数值文本仅对比首个数字、保单号/身份证号/银行账号遭数值归一化丢前导零、畸形千分位 `1,23` 被洗白、日期 `2026-01-05` 被截成 `2026`、表头单位 `元→万元` 变更盲区（`AUD-V31-02`）；(3) `visual_prescreen.py` `min_area_px=24`/`pixel_threshold=18` 漏检 150 DPI 单个小数点/负号（`AUD-V31-03`）；(4) 34/48 页 600 DPI 1-bit `ImageMask` 条款页被迫整页 RGB 渲染（`234 MB` 峰值内存）（`AUD-V31-04`）；(5) 人类人为蓝色隐私遮盖被当成内建产品特性（`AUD-V31-05`）；(6) 匈牙利匹配缺伪列且对空标签/0 表普通 A4 文档虚高给 `0.70` 相似度导致跨模板误配（`AUD-V31-06`）；(7) `fine_numeric_boost`/`pad_px`/`allow_safe_direct_xobject`/`affine_2x3`/`build_comparable_roi_pair` 未接线（`AUD-V31-07`）；(8) `EvidenceCacheKey` 指纹维度留空且 `put_artifact` 缺 `max_disk_bytes` 驱逐（`AUD-V31-08`）；(9) 消融实验单侧优化泄漏至 C/D/E 导致 E/F 无法隔离（`AUD-V31-09`）；(10) 接线期暴露：对已有确定性 bbox 旋转页重复注入视觉 ROI 致调用翻倍、对大块 `expanded_context` 误启 320 DPI 致像素膨胀 3.5×、以及前端抽屉切任务缺少 `activeTaskIdRef` 竞态防线（`AUD-V31-10`）。
- **解决方案**：(1) 在 `orchestrator.py` 新增 `_run_live_prescreen_and_template_prior()` 完整贯通 C0/C1/C2/C4、ImageMask、视觉预筛、模板匹配与证据融合上下文透传；(2) 新建 `imagemask_comparator.py`（五重可见语义等价门禁 → Stage 0 压缩流 SHA-256 → Stage 1 256 行分条 1-bit 打包 XOR，实测相对 600 DPI RGB 提速 `2.28×`、峰值内存降 `95.85%` 仅 `9.71 MB`，不可证明即 Fail-Closed 回退可见渲染）；(3) `visual_prescreen.py` 新增双通道微墨迹检测（`high_contrast_threshold=28, min_micro_ink_px=2` 捕获 0.48pt 小数点）+ 辅筛 SSIM + 显式分辨率覆盖边界；(4) `evidence_fusion.py` 实现全量多数值逐项 `Decimal` 比较、精确标识符前导零保护、非法千分位拦截、日期三元组比对及表头单位强检；(5) `profiler.py` 移除蓝色遮盖产品逻辑（保留颜色无关的不透明矢量盖字检测），升级 `(n_live, n_tpl + n_live)` 伪列增广匈牙利算法与重加权相似度，显式标注 `templateReusePotential` 为启发式指数；(6) `roi_renderer.py` / `router_v2.py` 接线全部渲染与漂移补偿参数，将 320 DPI 限定于紧凑 `single_line` R1 数字 ROI，增加同行水平合并（`64pt`）并避免在已有确定性 bbox 页面重复注入视觉 ROI；(7) 前端抽屉补齐 `activeTaskIdRef` 防竞态与视觉预筛/模板匹配/ROI 坐标展示；(8) 建设 28 场景 Dev/Holdout 分离合成 GT 套件与严格隔离 A–G 消融（证明 E→F 降调用与 G 组表头保真+直达 L3 独立价值）。
- **最终研发门禁追加收敛（`GATE-V31-01` ~ `GATE-V31-03`）**：(1) `imagemask_comparator.py` 升级为全内容流 `q`/`Q` 图形状态栈扫描器，根治嵌套 `q` 丢失外层填色/裁剪/`ExtGState`、漏检 Form XObject 与批注/透明组、以及背景 XObject 与 Mask 绘制 z-order 互换覆盖盲区（12 项对抗用例全绿）；(2) `visual_prescreen.py` / `router_v2.py` 落地 `<200 DPI` 像素一致自动 240 DPI 复核确认（严禁仅凭低分辨率短接）、收紧低对比度/微墨迹阈值（`8`/`1px`）并补齐「双侧健康文本层但视觉存在可见差异」的隐藏文本/图文冲突强制升级；(3) `collect_paddle_contract_evidence.py` 强制禁止将 `--probe-use-layout-false` 混入零推理只读取证流程，并在文档中同步补充 3 次隔离进程实测的 OS Peak RSS（Stage 1 降 `69.79%`、ΔPeak RSS 降 `85.05%`，与 Python `tracemalloc` 的 `95.84%` 严格分列披露）。
- **关联变更与文档**：`feat/docai-v3-profiler-precision-verification`、`docs/DOCUMENT_AI_V3_ARCHITECTURE_AND_BENCHMARK.md`、`backend/tests/test_document_ai_v31_audit_and_optimizations.py`、`backend/tests/test_document_ai_v31_final_gate.py`。
- **验证证据与状态**：`[已修复·待内网核验]` — 后端 23 套件全量回归 `223 passed, 0 failed`、前端 `npm run check` `119/119 PASS` + `tsc` 0 错误 + `vite build` 通过、28 场景合成 GT Dev/Holdout 召回率/精确率/关键字段/路由均为 `1.000`、42 受保护核心文件 0 字节修改、历史 `8c59198` 离线包原样保留（`OFFLINE_PACKAGE_BUILD=DEFERRED_BY_OWNER`）；真实内网模型契约（`BLOCKED`）与实机性能/精度保持 `DEFERRED`，`PRODUCTION_READY=NO`。
- **工程经验**：(1) 任何「已实现的模块」在未从在线入口 `orchestrator.py` 端到端实跑并验证响应落盘前，都必须怀疑存在 `UNWIRED` 断层；(2) 结构相似度函数对「双空特征（空标签/0 表格）」绝不可直接给满分，否则会导致任意两份无关普通文档虚高匹配；(3) 局部高 DPI 增强必须严格绑定紧凑尺寸门禁，防止对整段上下文盲目放大导致像素反涨；(4) 用户人为脱敏/隐私遮盖绝不可被错误沉淀为生产业务特性。
- **来源与可信度**：零信任独立代码审计 + 28 场景 GT / 隔离消融 / 全量回归实测 ｜ **A 级（本地代码与合成基准），内网真实契约 BLOCKED / 真机 DEFERRED** ｜ v3.1+。

#### `EK-AI-11` 核心 PDF 严格核验模式、解耦 600 DPI `ImageMask` 视觉主链、矢量下划线降部校准、MySQL 多副本启动误杀运行任务与跨进程取消加固
- **首次发现与演进**：2026-12-31 在有限核心授权分支 `feat/pdf-strict-verification-engine` 上完成双策略严格 PDF 核验引擎与跨进程任务取消加固期间发现并一次性根治 4 类深层工程隐患。
- **分类 / 严重度 / 模块**：严格合同核验、确定性视觉精度与多副本并发安全 ｜ **P0** ｜ `pdf_compare/{routing,extract,text_diff,graphics,engine,strict_policy,strict_visual}.py`、`document_ai/imagemask_comparator.py`、`compare_platform/{cancellation,service}.py`、`pdf_compare_store.py`、`main.py`
- **环境、触发条件与现象**：(1) 原容错引擎 6 处过滤机制（`is_layout_shift_diff`、`LAYOUT_REFLOW_PAGE_TOLERANCE=2`、`96 DPI` 视觉与仿射配准、`128–256px` 大图缩略图、语义等价清洗、页脚降级）在保险合同严格印制核验中会隐藏真实位移、字体、规格与微点差异；(2) PyMuPDF 字体 span bbox 的 `y1` 包含降部（descender，较基线低 ~24% 行高），按 `y1 - 1.5pt` 匹配会漏掉紧贴基线的标准下划线；(3) `main.py` 启动 lifespan 在 MySQL 多副本下无条件调用 `recover_interrupted_unified_compare_tasks(session)` 会误杀其他存活副本正在运行的原生任务；(4) `enforce_cancel_permission()` 对无主历史任务曾放行非管理员，且单进程 `threading.Event` 无法跨 OS 进程取消任务。
- **解决方案**：(1) 仅受控修改 5/42 核心文件（37/42 字节级不变）并新增外围模块 `strict_policy.py` / `strict_visual.py`，建立 `tolerant`/`strict` 双策略与 6 种可扩展 `DocumentSpecProfile`，抽取零重开 `compare_imagemask_open_docs()` 实现不依赖 `DOCUMENT_AI_ENABLED` 的 600 DPI 1-bit `ImageMask` + V1/V2 高 DPI 确定性视觉主链；(2) 将下划线区间放宽至 `[sy1 - max(2.5, 0.24*sh), sy1 + 4.5]` 精准区分基线下划线与中部删除线；(3) 为 `recover_interrupted_unified_compare_tasks()` 新增 `stale_seconds` 心跳窗口并在 MySQL 下启用，同时在执行器中周期刷写 `updated_at`；(4) 新增 `TaskCancellationToken.set_db_cancel_probe()` 与 `_is_cancelled_cross_process()` 共享 DB 节流轮询，收紧无主任务仅管理员可取消，限定临时清理于 `^PC-[0-9A-F]{8}$` 目录。
- **关联变更与文档**：`feat/pdf-strict-verification-engine`、`docs/PDF_STRICT_VERIFICATION_ENGINE_REPORT.md`、`docs/benchmarks/strict_pdf_and_cancel_local_windows.json`、`backend/tests/test_pdf_strict_verification.py`、`backend/tests/test_cross_process_cancellation.py`。
- **验证证据与状态**：`[已修复·待内网核验]` — 后端 31 套件 `303 passed, 0 failed`（含真实 `multiprocessing.spawn` 跨进程取消实测）、前端 `123/123 PASS` + `tsc` + `vite build`、37/42 未授权核心文件零字节修改门禁通过；真实内网模型与业务精度保持 `DEFERRED`，离线包保持 `DEFERRED_BY_OWNER`。
- **来源与可信度**：独立源码审计 + 双模 GT 测试 + 双进程实测 + 本地可复现基准 ｜ **A 级（本地代码与合成基准），内网实机 DEFERRED** ｜ v3.1+。

#### `EK-AI-12` 前端「页码映射置信度不足」五处根因、容错 `>4MP` 1-bit 微点漏检、严格三层容差与 Worker Claim Fencing
- **首次发现与演进**：2026-12-31 在 `feat/pdf-strict-verification-engine` 开展 P0 页码映射专项与严格核验收敛审计期间，通过 19 场景独立 GT 与 48 页全结构合成保单暴露并一次性根治 8 处源码级缺陷。
- **分类 / 严重度 / 模块**：页面映射算法、双模内容安全与分布式状态一致性 ｜ **P0** ｜ `pdf_compare/{graphics,extract,match,text_diff,engine,strict_policy,strict_visual}.py`、`api/v1/{pdf_compare,compare,batch}.py`、`batch_runner.py`、`compare_platform/{cancellation,service}.py`、`RealPdfDualViewer.tsx`、`pdfCompareHelpers.ts`
- **环境、触发条件与现象**：(1) 48 页保单中 34 页 600 DPI 1-bit `/ImageMask` 条款页因共享信笺底图 `repeatedBgXrefs` 污染 `_page_visual_hash()`/`_asset_thumb_score()` 且短页眉占 74% 权重，引发大面积假 `uncertain`（「页码映射置信度不足，需人工复核」）；(2) `graphics.py` 对 `>4MP`（含 `2400×1696` 与生产 `6066×4291`）1-bit `/ImageMask` 未标 `isImageMask`，致容错模式 96 DPI 模糊漏检小数点；(3) `match.py` 存在相邻页交换未释压（`stronger_cross` 阈值过严）、不等重数重复页打平被 `bracketed_strong` 强配、损坏页被 `_is_blank_page` 误判空白页、及 `skip_native_dhash=True` 致原生→扫描跨表示无法匹配；(4) `fusion.py` 容错逻辑曾把严格模式 `0.25–0.5pt` 字号变化降级为 `informational`；(5) `/api/v1/compare/tasks` 与三入口对非法 `documentProfile` 静默回落 `"none"`；(6) 暂停越过心跳超时的陈旧原生 worker 复苏后存在覆写已恢复 `failed` 行的理论窗口。
- **解决方案**：(1) 6/42 受控授权纳入 `match.py`（36/42 零字节不变），全量提取非底图 `rawStreamSha256`/`isImageMask` 与稀有主体资产指纹（`DF≤2` 注入 `asset:<sha16>`），增加 F1（1-bit `ImageMask` XOR）/ F2（严格等重数重复页等价）/ F3（严格模式 Track A+B 双轨）零 AI 有界确定性回退与跨表示懒算 dHash；(2) 在 `engine.py` 接入容错 1-bit `ImageMask` 安全网（零改 `visual.py`）、三层严格容差（`0.25/1.0pt` 位置、`0.05/0.25pt` 字号）防 `fusion.py` 降级保护、高分降采样 `screened_only_downsampled` 诚实门禁与字节一致快路径规范必检；(3) 三 API 入口 `validate_document_spec_profile` 统一 `400` 拒收非法参数、批量 `strict:` 指纹隔离、`_workerClaimId` 原子 Fencing 与 `compute_line_diff` 每 256 行检查点；(4) 前端透出具体页码、候选得分与回退路径诊断。
- **关联变更与文档**：`555492b`、`b6c52fc`、`c9f1eb4`、`6d2ce63`、`docs/PDF_STRICT_VERIFICATION_ENGINE_REPORT.md`、`backend/tests/test_page_mapping_accuracy.py`。
- **验证证据与状态**：`[已修复·待内网核验]` — 独立干净 `git worktree` 后端 42 套件 **`432 passed, 0 failed`**（含 19 场景页码映射 GT、48 页保单 `48/48` 零歧义、`0.001..2.0pt` 与 `8.99..8.5pt` 阈值扫描、双模 1-bit `1×1..6×6px` 微点与边界行、快路径 6 场景、陈旧 worker Fencing），前端 `124/124 PASS` + `tsc` + `vite build`。
- **来源与可信度**：独立源码审计 + 19 场景 GT + 干净 worktree 432 项全量回归 + 48 页与交错 20 轮实测基准 ｜ **A 级（本地），内网实机 DEFERRED** ｜ v3.1+。

---

### 3.7 Linux / 麒麟离线部署、服务进程与环境运维

#### `EK-DEP-01` 麒麟 V10 `pidfd_open ENOSYS`、8011 端口冲突与 `200/CHDIR`
- **首次发现与演进**：2026-12-11（Codex 会话 `01a25fe2`）现场暴露 `systemd status=200/CHDIR` 与重复部署 `8011` 端口占用冲突并改造脚本；2026-12-15（`d0fe775`，Antigravity 会话 `8fee4140`）暴露麒麟 V10 旧内核 `< 5.3` `os.pidfd_open()` 报 `ENOSYS`。
- **分类 / 严重度 / 模块**：Linux 服务编排与进程接管 ｜ **P0** ｜ `deploy/service-port.py`、`deploy/offline-install.sh`、`deploy/offline-service.sh`、`deploy/idiff.service`
- **环境、触发条件与现象**：(1) 迁移或重命名目录后 `WorkingDirectory` 与磁盘目录不匹配，systemd 报 `status=200/CHDIR`；(2) 手动 `./start.sh` 与 `systemd` 并行导致 `8011` 端口冲突；(3) 接管旧进程时麒麟 V10 旧内核不支持 `pidfd_open`。
- **解决方案**：移除按命令名模糊 `kill` 逻辑，改为核验监听套接字 + 应用目录 + 解释器归属后再安全接管（非本项目进程则明确报错保留，不误杀不改端口）；增加启动部署文件锁与 `/api/v1/health` 归属验收；`service-port.py` 遇 `pidfd_open` `ENOSYS`/`EOPNOTSUPP` 自动回退至 `_verify_pid_ownership()` + `SIGTERM`。
- **关联变更与文档**：`d0fe775`、Codex 会话 `01a25fe2`、Antigravity 会话 `8fee4140`、`docs/DEPLOY_OFFLINE_LINUX.md`。
- **验证证据与状态**：`[已缓解·待内网核验]` — 16 项脚本回归 + Linux 模拟 systemd 验证通过。
- **来源与可信度**：Git `d0fe775` + Codex 会话 + 部署手册 ｜ **B 级（代码 A 级，麒麟实机 B 级）** ｜ v3.1+。

#### `EK-DEP-02` Oracle 11.2 `DPY-3010` 与离线 Thick 缺 `libnsl.so.1` / 升级错序
- **首次发现与演进**：2026-12-11（Codex 会话 `01a262c4`）内网实机全链路排查与落地。
- **分类 / 严重度 / 模块**：Oracle 驱动与离线系统库 ｜ **P0** ｜ `oracle_client.py`、`deploy/install-oracle-thick.py`、`docs/DEPLOY_OFFLINE_LINUX.md`
- **环境、触发条件与现象**：(1) `python-oracledb` 默认 Thin 模式连内网 Oracle 11.2 报 `DPY-3010`（不支持该服务端版本）；(2) 离线安装 Instant Client 19c Basic 时麒麟 V10 缺少 `libnsl.so.1` 与 `libaio` 导致 `ldd` 检查失败 / `DPI-1047`；(3) 未先升级应用即运行 Thick 安装器被拦截（旧包无 `oracle_client_mode` 配置）及缺失同名 `.zip.sha256` 校验文件。
- **解决方案**：后端支持 `ORACLE_CLIENT_MODE=thin|thick`（默认 Thin），提供 `deploy/install-oracle-thick.py` 自动化校验 SHA-256、系统库依赖与 Thick 配置，并将升级顺序（「先升级应用包 → 补齐 `libaio`/`libnsl.so.1` → 安装 Instant Client 19c → 启用 Thick → `doctor.py --check oracle` 验证」）写入部署手册。
- **关联变更与文档**：Codex 会话 `01a262c4`、`deploy/install-oracle-thick.py`、`docs/DEPLOY_OFFLINE_LINUX.md`。
- **验证证据与状态**：`[已缓解·待内网核验]` — 现场截图已证实 Oracle Thick 登录与业务表查询通过，后续需随标准版离线包统一回归。
- **来源与可信度**：Codex 会话 `01a262c4` + 代码与部署手册 ｜ **B 级** ｜ v3.0+。

#### `EK-DEP-03` 离线依赖与打包漂移、`glibc >= 2.27` 门槛与 `/civs → /idiff` 迁移坑
- **首次发现与演进**：2026-12-07 离线审计发现 `opencv-python` 冲突；2026-12-14（`05febae`）与 2026-12-15（`4b32f94`、`513ea6b`）多次发生打包清单滞后；2026-12-17（当前 WIP）补齐 `mysql-migration-v3*.sql` 与 `20261217_0009`（共 3 轮）。
- **分类 / 严重度 / 模块**：离线构建与目录迁移 ｜ **P1** ｜ `scripts/build_idiff_offline_packages.py`、`scripts/build_civs_offline_packages.py`、`deploy/ocr-requirements-linux.txt`、`deploy/offline-upgrade.sh`、`deploy/offline-rollback.sh`
- **环境、触发条件与现象**：(1) `scipy-1.17.1` 要求 `manylinux_2_27`，CentOS 7（`glibc 2.17`）不可用；(2) `ocr` extra 误拉 `opencv-python` 与 headless 冲突；(3) 打包脚本反复遗漏新文档/新迁移（曾引用已删除 `docs/architecture.md`，遗漏 `0008`/`0009` 与 `UPGRADE_MANIFEST.replacedPaths` 对齐）；(4) `/civs → /idiff` 迁移若直接 `mv` 目录，旧 `backend/.venv/bin/*` 内硬编码 shebang 全部失效；(5) `DATABASE_URL` 密码含 `%` 未转义为 `%25` 导致解析异常。
- **解决方案**：锁定 29 个离线 OCR wheel 清单（`--no-index --no-deps`）；统一使用 `/idiff` 与 `idiff.service` 并明确迁移须离线重建 venv；`replacedPaths` 与升级/回滚脚本强对齐；建立「新增迁移/脚本必同步打包清单」检查项。
- **关联变更与文档**：`4b32f94`、`513ea6b` + 当前 WIP、`docs/OFFLINE_VERIFICATION_REPORT.md`、`docs/DEPLOY_OFFLINE_LINUX.md`。
- **验证证据与状态**：`[已修复·待合入]` — 最终 `0009` 与 `mysql-migration-v3*.sql` 打包同步在当前未提交 WIP 中。
- **来源与可信度**：Git + 审计报告 + 部署手册 ｜ **A 级** ｜ v3.0+。

#### `EK-DEP-04` `.env` CRLF 致 `ValidationError`、`doctor.py` 假缓存与缺 Key 置灰
- **首次发现与演进**：2026-12-11（Codex 会话 `01a262c4`）定位缺 `S3_ACCESS_KEY_ID` 致跑批按钮置灰；2026-12-17（Antigravity 会话 `3cfb0225`）定位 `.env` CRLF 与 `doctor.py post` 假报错缓存。
- **分类 / 严重度 / 模块**：配置运维与诊断工具 ｜ **P1** ｜ `scripts/doctor.py`、`/idiff/.env`、`BatchJobsPanel.tsx`
- **环境、触发条件与现象**：(1) Windows 编辑后上传 Linux 的 `.env` 含 `\r`（CRLF），导致 `app.main` 启动导入报 `ValidationError`；修正 `.env` 后再跑 `offline-service.sh`，`doctor.py` 仍展示旧报错——根因是 `doctor.py post` 将首次失败写入 `.data/diagnostics/session.json` 并在后续复用了旧缓存；(2) `/civs/.env` 缺少 `S3_ACCESS_KEY_ID` 导致 `/api/v1/batch/health` 返回 `batchReady=false`，前端「立即执行跑批」按钮静默变灰。
- **解决方案**：Linux 侧对 `.env` 执行 `sed -i 's/\r$//'` 去除 CRLF；排查启动故障时核对时间戳而非轻信旧 `session.json`；补齐 `S3_ACCESS_KEY_ID` 并用 `doctor.py diagnose --check qingcloud` 确认 `PASS qingcloud.signed-list`。
- **关联变更与文档**：Antigravity 会话 `3cfb0225`、Codex 会话 `01a262c4`、`scripts/doctor.py`。
- **验证证据与状态**：`[已缓解·待内网核验]` — `doctor.py` 历史 `session.json` 缓存行为建议在后续运维迭代中增加时间戳/本次运行隔离。
- **来源与可信度**：Antigravity 会话 `3cfb0225` + Codex 会话 `01a262c4` ｜ **B 级** ｜ v3.1+。

#### `EK-DEP-05` Windows 端口权限阻断与 `package.json` 指向不存在的 `server.ts`
- **首次发现与演进**：2026-12-11（Codex 会话 `01a262e1`）修复 `package.json`；2026-12-15 本地启动日志（`.data/diagnostics/startup-20261215-134540.txt`）记录 Windows 8011 套接字权限阻断。
- **分类 / 严重度 / 模块**：本地开发环境 ｜ **P2** ｜ `package.json`、Windows 端口保留段
- **环境、触发条件与现象**：(1) `package.json` 的 dev/preview 脚本误指向不存在的 `server.ts` 致前端无法启动；(2) Windows 本机启动偶发 `端口 127.0.0.1:8011 不可用：以一种访问权限不允许的方式做了一个访问套接字的尝试`（Hyper-V/WSL 动态排除端口或残留进程占用）。
- **解决方案**：修复 `package.json` 指向现有 Vite 入口；Windows 遇端口权限阻断时检查占用进程或临时切换 `PORT=8012`（或核查 `netsh interface ipv4 show excludedportrange protocol=tcp`）。
- **关联变更与文档**：Codex 会话 `01a262e1`、`.data/diagnostics/startup-20261215-134540.txt`。
- **验证证据与状态**：`[已修复并验证]`。
- **来源与可信度**：本地诊断日志 + Codex 会话 ｜ **A 级** ｜ 开发环境。

---

### 3.8 安全认证授权、前端状态管理与报告渲染

#### `EK-SEC-01` 静态 Token 绕过、客户端伪造归档 `PASS` 与 CSV 公式注入
- **首次发现与演进**：2026-12-03 Track A1/B 审计暴露客户端伪造归档与 CSV 公式注入；2026-12-13（`efff2ed`、`bc187fb`）完成 S1/S2 企业级安全重构。
- **分类 / 严重度 / 模块**：认证授权、业务防篡改与注入防护 ｜ **P0** ｜ `rbac_middleware.py`、`rbac_policy.py`、`crypto_aead.py`、`pdf_downloader.py`、`upload_guard.py`、`records.py`、`report_export.py`
- **环境、触发条件与现象**：(1) 遗留 `ADMIN_ACCESS_TOKEN` 静态绕过、`localStorage` 存令牌、可伪造 `X-Operator-Name` 头；(2) 客户端可伪造 `exempted: True` 或 `verdict: "PASS"` 写入归档记录；(3) 数据库明文存 SMTP 密码；(4) 外链下载缺 DNS IP 绑定（SSRF Rebinding）；(5) Chunked 上传绕过 `Content-Length` 大小检查；(6) CSV 导出未转义 `=`/`+`/`-`/`@` 触发公式注入（CWE-1236）。
- **解决方案**：全量默认拒绝 `RbacCsrfMiddleware` + `HttpOnly` `civs_session` Cookie + 双提交 CSRF + SHA-256 `service_accounts`（禁 `admin:*`）；服务端 `evaluate_archive_verdict_floor()` 剥离客户端 `exempted` 并校验 `compareTaskId`（越权返 `HTTP 409` + 审计日志）；AES-256-GCM AEAD 加密密钥；DNS IP 绑定防 SSRF；ASGI 流式上传限流（413）；CSV 危险前缀转义。
- **关联变更与文档**：`efff2ed`、`bc187fb`、`docs/audit/API_ROUTE_PERMISSION_MATRIX.md`、`docs/archive/TRACK_B_AUDIT_AND_E2E_REPORT.md`。
- **验证证据与状态**：`[已修复并验证]`。
- **来源与可信度**：Git + S1/S2/Track B 报告 ｜ **A 级** ｜ v3.1+。

#### `EK-SEC-02` S1 RBAC 默认拒绝锁死存量管理员与路由数测试硬编码漂移
- **首次发现与演进**：2026-12-14（`4e03704`，Antigravity 会话 `bbc8339e`）修复存量管理员 403；同日 Phase 0–1 审计（`P0-01`）修复路由数断言漂移。
- **分类 / 严重度 / 模块**：RBAC 升级兼容与权限回归 ｜ **P0** ｜ `backend/app/services/auth.py`、`backend/tests/test_track_s1_rbac_and_sessions.py`
- **环境、触发条件与现象**：(1) S1 升级后，存量引导管理员账号点击「立即执行跑批」报 403（`当前身份权限不足，禁止访问该接口`），因旧库用户角色非 `admin` 且 `ensure_bootstrap_admin()` 遇已有用户直接提前返回；(2) Phase 1A 新增 8 条 `/api/v1/compare/*` 路由后，RBAC 契约测试仍硬编码 `93` 条路由（实际 `101`）导致回归失败。
- **解决方案**：启动时若提供引导密码或库内无其他管理员，自动将存量引导用户提升为 `role="admin"`；同步更新 `rbac_policy.py`、`API_ROUTE_PERMISSION_MATRIX.md` 与 `test_track_s1_rbac_and_sessions.py` 至 101 路由。
- **关联变更与文档**：`4e03704`、`05febae`、Antigravity 会话 `bbc8339e`、`docs/proposals/PHASE_0_1_INDEPENDENT_AUDIT_AND_ACCEPTANCE_REPORT.md`。
- **验证证据与状态**：`[已修复并验证]`。
- **来源与可信度**：Git + Antigravity 会话 + 审计报告 ｜ **A 级** ｜ v3.1+。

#### `EK-SEC-03` PDF.js Canvas 并发竞态、实时滤镜卡顿与 React Hooks 顺序违规
- **首次发现与演进**：2026-11-30（`861fd69`，Claude 会话 `2ab775bd` 最早发现）修复 Canvas 竞态；2026-12-02（Antigravity `4c914a3b`）修复首屏卡顿；2026-12-14（`05febae`）修复 Hooks 违规与大差异渲染卡顿。
- **分类 / 严重度 / 模块**：前端渲染性能与稳定性 ｜ **P1** ｜ `src/utils/pdfBrowser.ts`、`RealPdfDualViewer.tsx`、`src/index.css`、`StructuredDataViewer.tsx`、`CodeDiffViewer.tsx`、`MarkdownDiffViewer.tsx`
- **环境、触发条件与现象**：(1) 快速翻页/缩放触发 `Cannot use the same canvas during multiple render() operations`；(2) 光学景深背景实时 CSS 滤镜导致整站严重掉帧卡顿；(3) 3 个新查看器把 `useMemo` 放在 early `return` 之后触发 React Hooks 违规；(4) 大差异全量挂载致浏览器卡死。
- **解决方案**：按 Canvas 串行化 `RenderTask`（先 `cancel()` + `AbortController`）；光学景深背景改为零实时滤镜实现；将 `useMemo` 移至 early return 之前；大差异采用 300 行/节点与 150 差异渐进窗口渲染。
- **关联变更与文档**：`861fd69`、`05febae`、Antigravity 会话 `4c914a3b`、Claude 会话 `2ab775bd`。
- **验证证据与状态**：`[已修复并验证]`。
- **来源与可信度**：Git + 会话记录 + Phase 4 报告 ｜ **A 级** ｜ 全版本。

#### `EK-SEC-04` 前端双源差异混入、热力图回退 `[0]` 与无锚点幽灵差异卡
- **首次发现与演进**：2026-12-03（`B3_IMPLEMENTATION_REPORT.md` 标为 `V-13`/`V-10`）首次修复双源混入与热力图回退；2026-12-08（`8b71dd6`）至 2026-12-15（`51b670f`）历经 4 轮收敛幽灵卡、静默吞 capabilities 错误与视觉规范漂移。
- **分类 / 严重度 / 模块**：前端状态管理与交互一致性 ｜ **P1** ｜ `RealPdfDualViewer.tsx`、`pdfCompareHelpers.ts`、`App.tsx`、`SidebarNav.tsx`、`u1DesignGovernance.test.ts`
- **环境、触发条件与现象**：(1) 后端引擎成功时仍将前端同页硬比 `allPageComparisons` 混入差异清单（`V-13`）；(2) 当前页无热力图时静默回退展示 `visualPages[0]`（`V-10`）；(3) 渲染 `oldText`/`newText` 均空且无 PDF bbox 的幽灵差异卡；(4) `App.tsx` 吞掉 capabilities `401/403` 错误而侧栏硬编码 `"PDF 引擎 v3.1 已就绪"`；(5) 对非保单文档错套 15 项保单规则致全报 `BOTH_DIFF` 并 HTTP 409 拦截归档。
- **解决方案**：以后端权威结果为唯一事实源；无热力图时诚实提示不借壳回退；过滤无锚点空卡并补充人类可读描述；诚实展示后端诊断态；严格以 `engineTask.coreChecks` 驱动所有文档类型核验；用 `u1DesignGovernance.test.ts` 锁死 `DESIGN.md` 零圆角等红线。
- **关联变更与文档**：`8b71dd6`、`06c0351`、`380d564`、`51b670f`、`docs/archive/B3_IMPLEMENTATION_REPORT.md`。
- **验证证据与状态**：`[已修复并验证]`。
- **来源与可信度**：Git + B3/Track B/Phase 0–1 审计报告 ｜ **A 级** ｜ v2.0–v3.1。

#### `EK-SEC-05` 批量台账 HTML 报告核心值全显 `— | —` 且混入非核心噪音
- **首次发现与演进**：2026-12-15（`c94431d`）推出按批次统一台账报告；2026-12-16/17（`e483904`，Antigravity 会话 `d0a46623`、`3cfb0225`）定位生产报告值全空与噪音混入并修复。
- **分类 / 严重度 / 模块**：报告导出与数据契约 ｜ **P0** ｜ `report_export.py`、`final_verdict.py`、`batch_report.py`
- **环境、触发条件与现象**：生产批量台账 HTML 报告中全部核心字段的基准值/目标值显示为 `— | —`，且混入 200+ 条非核心全文档差异及 10 通道覆盖噪音；英文结论码（`match`/`BOTH_DIFF`/`PASS`）未统一中文化。
- **直接原因与深层根因**：`final_verdict.py` 实际输出 `oldValue`/`newValue`，而 `report_export.py` 仅读取 `oldPdfValue`/`newPdfValue`（且被手造 `oldPdfValue` 测试夹具完美掩盖）；台账报告未按 `core_matrix_only=True` 隔离范围。
- **解决方案**：双键兼容读取（`oldPdfValue`/`oldValue`、`newPdfValue`/`newValue`）；严格限定台账报告仅涵盖核心矩阵字段、提取值与核心矩阵结论/KPI；展示层统一映射中文结论（不改底层状态码）并遵循 `DESIGN.md` 零圆角/无外链 CDN 规范。
- **关联变更与文档**：`c94431d`、`e483904`、`AGENTS.md`（不变量 #8）。
- **验证证据与状态**：`[已修复并验证]`。
- **工程经验**：与 `EK-MF-01` 同源——**测试夹具必须由上游真实生产者函数生成**，手工拼装字段名的测试会长期掩盖前后端/模块间的键名断层。
- **来源与可信度**：Git `e483904` + Antigravity 会话 `d0a46623`/`3cfb0225` ｜ **A 级** ｜ v3.1+。

---

## 四、重要历史故障与系统性根因复盘

跨越单点 Bug，本项目历史上反复出现 **4 条系统性故障链**，值得所有后续开发者与 Agent 重点警惕：

1. **「合成夹具掩盖真实契约断层」链**（贯穿 `EK-MF-01`、`EK-SEC-05`、`EK-DB-03`）
   - **共性模式**：开发者/Agent 用手造 mock 字典或宽松的 SQLite 内存库写单测，全部飘绿并宣称「无损/零回归」，但一接真实生产者（Engine v3.1 的 `{x0,y0,x1,y1}`、`final_verdict.py` 的 `oldValue`）或真实目标环境（MySQL 8.0 `errno 1101` / `errno 1038` 256KB `sort_buffer_size`）立即击穿。
   - **根治原则**：跨模块契约测试必须消费**真实上游函数产出**；涉及 MySQL 的 DDL/排序查询必须在设计阶段即按 MySQL 8.0 严格模式与 256KB 排序缓冲审计。

2. **「降噪/加速与 Fail-Closed 底线冲突」链**（贯穿 `EK-PDF-01`、`EK-PDF-02`、`EK-PDF-04`、`EK-PDF-05`、`EK-PERF-05`）
   - **共性模式**：几乎每一轮性能优化或误报治理（`>16` 页快速跳过、词袋表差异洗白、跨页 KV 消噪、自适应行合并、`native_roi_fast`）都曾或险些引入静默漏检。
   - **根治原则**：所有加速与消噪必须以**「零实质漏检 + 未覆盖区域显式落盘 `uninspectedRegions` + 禁发 `CONSISTENT`」**为前置铁律。

3. **「Linux 离线内网环境与 Windows 开发机隐性差异」链**（贯穿 `EK-AI-01`、`EK-AI-02`、`EK-DEP-01`、`EK-DEP-02`、`EK-DEP-03`、`EK-DEP-04`）
   - **共性模式**：开发在 Windows + 联网/模拟环境进行，生产在无网麒麟 V10（旧内核 `<5.3`、无外网源、缺 `libnsl.so.1`/`libgomp.so.1`、老 CPU 触发 Paddle `SIGILL`、大小写敏感 AI 网关、Oracle 11.2 拒 Thin、`CRLF` `.env`）。
   - **根治原则**：离线交付前必须执行完整「打包清单对齐 + 依赖自包含 + `doctor.py` 诊断探针 + 内网清单逐项实测」，严禁将 Windows/SQLite/QEMU 通过等同于生产就绪。

4. **「多分支/多会话并行导致的基线与文档漂移」链**（贯穿 `EK-PDF-07`、`EK-PDF-08`、`EK-DEP-03`、`EK-SEC-02`）
   - **共性模式**：快速多线迭代中出现 `session.py`/`extract.py` 方法回退、打包脚本滞后于新迁移、RBAC 路由数测试滞后、多份同名文档冲突（如根目录 `development-log.md` 与 `docs/development-log.md`、`ARCHITECTURE.md` 与 `docs/architecture.md`）。
   - **根治原则**：严格遵守「单一权威文档集 + 冻结基线清单校验 + 变更同步检查表」。

---

## 五、可复用的故障诊断与解决方法（Runbook 速查）

| 现场症状 / 报错关键字 | 最可能根因（关联编号） | 推荐排查与处置命令 / 动作 |
|---|---|---|
| 前端点「立即执行跑批」报 `HTTP 503 数据库暂不可用` | 轮询 `FOR UPDATE` 锁等待或 MySQL 1038 排序溢出（`EK-DB-04` / `EK-DB-05`） | 检查是否已应用 `2ee0f5d`、`e483904` 及 `20261217_0009` 索引；核查 `server.log` 是否含 `errno 1038` / `1205` / `1213`。 |
| 「立即执行跑批」按钮置灰不可点 | 扫描时间无效、或 `/api/v1/batch/health` 中 `batchReady=false`（常因缺 `S3_ACCESS_KEY_ID`）（`EK-DEP-04`） | 先点「今日截至当前」排时间；F12 查 `GET /api/v1/batch/health`；服务器执行 `backend/.venv/bin/python scripts/doctor.py diagnose --check qingcloud --env-file /idiff/.env`。 |
| 历史日期全天跑批报「无符合条件保单」或手动重跑被跳过 | `day` 布局被 `LastModified` 滤除或 `force=True` 复用缓存（`EK-BAT-03`） | 确认已合入手动全量重跑修复（`MANUAL_FULL`）；核对前端结束时间是否为 `24:00` 及青云目录布局配置 `S3_QINGCLOUD_DATE_LAYOUT`。 |
| 大页数扫描 PDF 报 `单阶段执行超时（阶段ocr耗时...）` | `scan_pages` 遥测未接线或动态配额不足（`EK-PERF-04`） | 升级至含 `2ee0f5d` 版本（`per_scan_page_seconds=8`, `hard_cap=2400`, `stall=120s`）；确认 `PADDLE_OCR_CPU_THREADS` 未被 `OMP_NUM_THREADS=1` 扼杀。 |
| 内网 AI 基座调用持续 `HTTP 401` 或「AI 调用情况」空白 | `urllib` 改写 Header 大小写、多传 `appId`、未跑 `0007` 建表（`EK-AI-02` / `EK-AI-03`） | 设置 `MODEL_SEND_APP_ID_HEADER=false`；运行 `doctor.py diagnose --check ai` 或管理员调用 `POST /api/v1/governance/ai-probe` 查看 401 A/B 诊断；确认 Alembic 已升至 `head`。 |
| AI 基座返回业务 `code=400` | `promptParams` 键数与网关 `scenes/audit.txt` 占位符不匹配（`EK-AI-03`） | 确认保持默认 3 键（`MODEL_INCLUDE_CONTENT_LENGTH_PARAM=false`），对照 [`docs/ai-base-scene-prompts.md`](docs/ai-base-scene-prompts.md) 核验占位符。 |
| `alembic upgrade head` 报 `MySQL errno 1101` | 迁移脚本对 `TEXT/JSON/BLOB` 列写了 `server_default`（`EK-DB-03`） | 升级至含 `d0fe775` 及之后版本，严禁在 MySQL `TEXT` 列加 `server_default`。 |
| Linux 启动报 `status=200/CHDIR`、`8011` 冲突或 `pidfd_open ENOSYS` | 目录路径不一致、残留进程占端口、麒麟 V10 内核 `<5.3`（`EK-DEP-01`） | 用 `ss -ltnp 'sport = :8011'` 与 `systemctl status idiff` 核实归属；统一通过 `bash deploy/offline-service.sh restart` 接管（已兼容 `pidfd_open` 回退）。 |
| Oracle 连接报 `DPY-3010` 或 `DPI-1047` / 缺 `libnsl.so.1` | Oracle 11.2 拒 Thin 或麒麟缺系统库（`EK-DEP-02`） | 先升级应用包 → 从系统源补 `libaio` 与 `libnsl.so.1` → 运行 `deploy/install-oracle-thick.py` → `doctor.py diagnose --check oracle` 验证 `mode=thick`。 |
| 启动报 `ValidationError` 但 `.env` 肉眼正常 | `.env` 含 Windows `\r`（CRLF）或 `doctor.py` 复用旧 `session.json`（`EK-DEP-04`） | 执行 `sed -i 's/\r$//' /idiff/.env`；核对 `.data/diagnostics/latest.txt` 时间戳确认非历史缓存。 |
| 单文档隔离比对报 `AttributeError: ... telemetry_snapshot` | 目录重命名后 `.venv` editable finder 仍指旧路径（`EK-PDF-08`） | 检查 `backend/.venv` 下 `__editable___*.py` 与 `direct_url.json`，指向当前 `backend/app` 或离线重建 venv。 |
| 麒麟/老 CPU 跑 OCR 进程直接崩（`SIGILL` / 静默退出） | Paddle IR 融合不兼容或无 AVX `sys.exit(1)` / 缺 `libgomp`（`EK-AI-01`） | 确认 `FLAGS_use_mkldnn=0 FLAGS_enable_ir_optim=0`、`libgomp.so.1` 预加载；无 AVX 机切换 `OCR_ENGINE_PREFERENCE=rapidocr`（注意覆盖诚实降级）。 |

---

## 六、架构设计经验与技术选型教训

1. **核心 PDF 引擎冻结 + 薄适配层扩展（[`ADR-0001`](docs/adr/ADR-0001-unified-diff-protocol-and-task-authority.md)）**：在向多格式平台演进时，通过冻结 42 文件 PDF 核心引擎并以 `pdf_engine.py` 无损适配至 `unified-diff-protocol-v1.0`，同时保留 `pdf_compare_tasks` 为 PDF 单一数据权威（拒绝双写大 JSON），成功避免了平台化改造破坏长期打磨的 PDF 准确性与性能基线。
2. **五层单向原生优先架构优于「全页视觉大模型」主干（[`PDF_COMPARISON_ARCHITECTURE_REASSESSMENT.md`](PDF_COMPARISON_ARCHITECTURE_REASSESSMENT.md)）**：在无 GPU 4C/8G 内网环境下，采用「L5 运行时 → L4 原生检测 → L3 LogicalDocument IR → L2 确定性裁决 → L1 只读解释审计」，以 `native_roi_fast` 跳过健康原生页全页光栅化，仅对异常/扫描页懒加载本地 OCR 与视觉配准，是兼顾高精度、可解释性与内网可控成本的最优解。
3. **Matrix-Only AI 边界高于端到端 AI 裁决（[`docs/ai-matrix-audit.md`](docs/ai-matrix-audit.md)）**：AI 模型存在不确定性、网关抖动与数据出境/脱敏合规风险。确立「确定性引擎主裁 + 后端权威脱敏矩阵单点送审 + 只读建议不可覆盖硬护栏」后，既保留了语义辅助价值，又彻底消除了 AI 幻觉放行风险。
4. **单进程子进程隔离 + 每槽位独立进程池**：PDF 解析与 OCR 涉及大量 C/C++ 原生库（PyMuPDF、OpenCV、PaddlePaddle、PDFium），一旦内存泄漏或段错误会拖垮整个 API。通过 `spawn` 子进程隔离 + 温热池回收（`COMPARE_WORKER_RSS_RECYCLE_MB`）+ 批量每槽位单 Worker 池，将崩溃半径严格锁定在单个 PDF 任务 PID 内。
5. **多格式原生引擎坚持「标准库优先 + 可选库加速 + 统一安全预算」**：零外部依赖即可在纯离线标准库下运行文本/JSON/XML/YAML/CSV/PNG-BMP/Markdown/Code 基础核验，同时在安全边界上统一通过 `resource_guard.py` 与 48 用例 Ground Truth 锁死 XXE、锚点炸弹、压缩炸弹与 XSS。
6. **数据库坚持「单头 Alembic + 启动只读校验」**：明确拒绝在应用启动或容器入口隐式执行 DDL 迁移，从根源消除多副本并发改表与生产库越权变更风险。

---

## 七、开发、部署及运维最佳实践

1. **数据源与源件只读红线**：本地目录（`VENDOR_PDF_DIR`）、青云 S3 源件、外部 Oracle / MySQL 业务库（`PUB_EMAIL_SEND`）**永远严格只读**，严禁移动/删除/重命名源文件或对外部业务库跑 Alembic。
2. **MySQL 8.0 编码纪律**：
   - 严禁对 `TEXT`/`JSON`/`BLOB` 列设置 `server_default`（防 `errno 1101`）；
   - 含大 JSON/TEXT 列的表严禁无覆盖索引 `SELECT * ORDER BY`（防 `errno 1038`，必须 ID-first 两阶段查询）；
   - `GET` 查询接口严禁无条件执行 `SELECT ... FOR UPDATE`；
   - `DATABASE_URL` 密码含 `%` 必须编码为 `%25`。
3. **离线部署与升级铁律**（详见 [`docs/DEPLOY_OFFLINE_LINUX.md`](docs/DEPLOY_OFFLINE_LINUX.md)）：
   - 统一使用 `/idiff` 目录、`idiff.service` 与 `scripts/build_idiff_offline_packages.py`；
   - 目录迁移（`/civs → /idiff`）或仓库重命名后**必须重建 venv 或修正 editable finder**；
   - `.env` 上传 Linux 前必须确保 LF 行尾（无 `\r`）；
   - 升级应用与安装 Oracle Thick 的顺序严格为「先升级应用包 → 补齐系统库 → 安装 Instant Client → 启用 Thick → `doctor.py` 验证」；
   - 每次新增 Alembic 迁移、SQL 脚本或运维脚本，必须同步更新打包清单与 `UPGRADE_MANIFEST.replacedPaths`。
4. **验收分层诚实原则**：清晰区分 **离线验证（`OFFLINE_READY`）** 与 **内网生产验收（`PRODUCTION_READY`）**；真实保单性能验证须遵守同硬件预算（含 Windows Job Object 归属核验）、端到端计时、连续 ≥3 轮实测且不降覆盖的纪律（[`AGENTS.md`](AGENTS.md)）。

---

## 八、AI Coding 工程经验及典型反模式

本项目先后经历 Antigravity、Codex、Claude 多 Agent 协作开发与多轮独立审计，暴露出 **7 大典型 AI Coding 反模式**，后续所有 Agent 必须主动规避：

| 反模式 | 历史真实案例 | 危害 | 防范机制 |
|---|---|---|---|
| **1. 合成假数据自证「无损/零回归」** | Phase 0–1 报告用 mock 字典测 `protocol.py` 宣称无损通过，独立审计暴露 3 个 P0（`dict bbox` 全丢、复核 400、`unknown` 放行 `PASS`）（`EK-MF-01`）；`report_export.py` 假夹具掩盖 `oldValue` 断层（`EK-SEC-05`） | 单元测试全绿但生产链路直接失效 | 集成/适配层测试必须消费上游真实引擎输出，禁止手造脱离现实的 mock 契约。 |
| **2. 乐观自评代替真实 Ground Truth 验收** | Phase 2–3 报告宣称 8 引擎全就绪且 Fail-Closed，Phase 4 独立 GT 实测初跑仅 `29/48`（60.42%）（`EK-MF-02`） | 误判发布就绪度，遗留高危安全漏洞（YAML 炸弹/XML DTD/XSS） | 涉及引擎/算法交付必须由独立 Ground Truth + 安全 PoC 套件给出客观通过率。 |
| **3. 凭记忆编造清单与规格细节** | Phase 0–1 报告凭空写出 9 个错误文件名与不存在的 `pdf_compare/engine_version.py`；写错侧栏宽度（`220/60px` vs 实际 `240/64px`） | 污染项目权威文档，误导后续 Agent 决策 | 任何文件路径、代码符号、参数数值必须经 `read_file`/命令实查后再写入文档。 |
| **4. 拿本地/SQLite/QEMU 冒充生产验收** | 多次出现用 SQLite 内存测试推导 MySQL 8.0 并发、或拿 ARM64 QEMU 推导原生 Linux x86_64 PaddleOCR | 内网部署瞬间触发 `1101`/`1038`/`SIGILL`/`DPY-3010` | 明确标注验证环境边界，未在目标环境实测项一律标记 `[待内网核验]` 或 `BLOCKED`。 |
| **5. 忽略跨文件连锁同步（路由/打包/文档）** | 新增 8 路由未改 RBAC 数量测试（93→101）；新增迁移未同步 `mysql-schema.sql` 与离线打包脚本；`docs/architecture.md` 删后仍被打包脚本引用 | 破坏 CI/回归/离线构建，制造隐形故障 | 变更路由/迁移/脚本/文档时强制核对「路由矩阵、Schema 契约、打包清单、权威文档」四联动。 |
| **6. 静默吞错与 UI 假乐观状态** | `App.tsx` 吞掉 capabilities 401/403 却硬编码「PDF 引擎 v3.1 已就绪」；热力图缺页静默回退 `visualPages[0]` | 掩盖真实故障，严重误导一线运维与审核员 | 所有探测失败、未覆盖区域与降级模式必须显式、诚实呈现，禁止静默降级为「就绪/一致」。 |
| **7. 跨项目/多会话上下文漂移与文档多头并存** | 目录更名后多套开发日志（根目录 `development-log.md` vs `docs/development-log.md`）与过时架构文档并存；误在非本项目工作区发送指令 | 形成知识孤岛与文档互相矛盾 | 严格遵循 `AGENTS.md` 单一权威文档集，并在本知识库建立跨 Agent 共享沉淀入口。 |

---

## 九、历史缺陷与回归防护追溯关系

| 历史缺陷编号 | 关键防复发机制 / 代码守卫 | 自动化回归测试 / 校验入口 |
|---|---|---|
| `EK-PDF-01` ~ `EK-PDF-05` | `AGENTS.md` PDF 不变量 #1–#4、`coverage_contract.py`、`fusion.py` 不可变证据、`native_roi_fast` 健康页门禁 | `backend/tests/test_baseline_evaluation.py`、`backend/tests/ground_truth/baseline/`（冻结不可改） |
| `EK-PDF-07` / `EK-PDF-08` | `get_texttrace()`、`difference_events.py`、`telemetry_snapshot()`、`.venv` editable finder 核查规范 | `backend/tests/test_v31_*.py`（29 用例） |
| `EK-MF-01` ~ `EK-MF-03` | `protocol.py` Fail-Closed 校验、`resource_guard.py`、`formats.py` 无反向导入、`server.ts` 安全守卫 | `backend/tests/test_compare_platform_protocol.py`、`backend/tests/test_compare_engines_phase2_3.py`、`backend/tests/test_multi_format_accuracy_and_security.py`（48 用例 GT + PoC） |
| `EK-PERF-01` ~ `EK-PERF-04` | `use_layout=False`、`_PDFIUM_LOCK`、温热池 `try...finally` 租约、动态 OCR 预算 + 120s stall 超时 | `backend/scripts/benchmark_pdf_compare.py`、`backend/scripts/benchmark_multi_format.py` |
| `EK-DB-02` ~ `EK-DB-05` | 单头 Alembic、启动只读校验、`list_records` 两阶段 ID 分页、`20261217_0009` 索引、MySQL `1205/1213` 重试 | `backend/tests/test_batch_api.py`、ORM/DDL 契约测试、`mysql-migration-v3.sql` |
| `EK-BAT-01` ~ `EK-BAT-04` | 半开时间窗 `[start, end)`、`MANUAL_FULL`、`scan_vendor_pdf_index()`、只读源件红线 | `backend/tests/test_batch_time_window_boundaries.py`、`backend/tests/test_qingcloud_oracle_pipeline.py`、`backend/tests/test_qingcloud_mysql_interval_pipeline.py`、`backend/tests/test_vendor_local_pdf_pipeline.py` |
| `EK-AI-01` ~ `EK-AI-10` | `_ExactHeaderHTTPSConnection`、凭证指纹缓存、`persist_ai_traces()`、Matrix-Only 收口、`libgomp` 预加载、Document AI Win32/POSIX 隔离、SSRF Fail-Closed、600 DPI 1-bit `ImageMask` 分条 XOR、双通道微墨迹防线、精确标识符/多数值 Decimal 融合与伪列增广匈牙利匹配 | `POST /api/v1/governance/ai-probe`、`scripts/doctor.py diagnose --check ai`、`test_document_ai_*.py`（含 `test_document_ai_v31_audit_and_optimizations.py`）、`test_ai_matrix_boundary.py` |
| `EK-DEP-01` ~ `EK-DEP-04` | `service-port.py` 归属核验与 `pidfd_open` 回退、`install-oracle-thick.py`、29-wheel OCR 清单 | 16 项离线部署脚本回归、`scripts/doctor.py diagnose` |
| `EK-SEC-01` ~ `EK-SEC-05` | `RbacCsrfMiddleware`（101 路由）、`evaluate_archive_verdict_floor()`、`crypto_aead.py`、`upload_guard.py`、`u1DesignGovernance.test.ts` | `backend/tests/test_track_s1_rbac_and_sessions.py`、`src/utils/u1DesignGovernance.test.ts` |

---

## 十、已知问题、技术债务及能力边界

### 10.1 未解决项与待内网实机核验项（诚实边界）
1. **4 核 / 8 GiB / 30 秒真实长保单性能目标 `[未解决/能力边界]`**：66/68 页真实扫描保单当前最优 123.19s（OCR 推理占 64.5s+）；122 页全扫描件单进程 CPU OCR 超 420s（`EK-PERF-05`）。
2. **Phase 5 内网生产实机验收（`PRODUCTION_READY = NO`）`[待内网核验]`**：
   - Gate B：内网真实 MySQL 8.0+（`<db_user>@<intranet_mysql>/ppf`）与 Oracle `PUB_EMAIL_SEND` 只读巡检 + 7 项安全合规签字待完成（[`docs/audit/GATE_B_EVIDENCE_AND_APPROVAL_PACKAGE.md`](docs/audit/GATE_B_EVIDENCE_AND_APPROVAL_PACKAGE.md)）；
   - Gate 0：历史原始 RC1 `session.py`/`extract.py` 缺失及 `engine_version.py` 15 字节清单差异待项目负责人终裁（[`docs/audit/ENGINE_V3_1_RECOVERY_ACCEPTANCE_REPORT.md`](docs/audit/ENGINE_V3_1_RECOVERY_ACCEPTANCE_REPORT.md)）；
   - 原生 Linux x86_64 物理机 PaddleOCR 推理、双副本 MySQL 8.0 并发压测、30–50 对真实保单双盲 Pilot（Kappa ≥ 0.85）、以及内网 AI 基座/青云/Oracle/SMTP 联调验收待现场执行（[`docs/INTRANET_ACCEPTANCE_1.0.0.md`](docs/INTRANET_ACCEPTANCE_1.0.0.md)）。
3. **当前工作区未提交重构 WIP `[待独立验收合入]`**：含 `EK-DB-05`（`create_record`/轮次对比/`documentKey`）、`EK-BAT-03`（手动全量重跑 + 历史全天扫描）、`EK-BAT-04`（递归打印商索引）及 `development-log.md` 路径统一，本轮知识沉淀未混入该批次代码改动。
4. **`doctor.py post` `session.json` 缓存滞后 `[待优化]`**：前次失败诊断写入 `session.json` 后可能干扰后续正常启动的展示（`EK-DEP-04`）。

### 10.2 已知能力边界
- **无 AVX 指令集 CPU**：无法运行 PaddleOCR，回退 RapidOCR 后扫描/混合页不能标记为 `verified`。
- **国密 SM2/SM3 签章**：仅完成零依赖密码学数学验签与 `ByteRange` 完整性检查，**不包含** CA 信任链、CRL、OCSP 与可信时间戳验证。
- **图片引擎纯标准库模式**：无 Pillow/OpenCV 时仅全量解码 PNG/BMP，JPEG/TIFF/WebP 仅做魔数/尺寸校验并在字节差异时 Fail-Closed。
- **代码引擎 AST 范围**：仅 Python 使用原生 `ast`，其余语言采用确定性轻量结构/词法分析（`metadata.analysisLevel` 诚实标注）。
- **AI 多副本限流与页级路由**：AI 令牌刷新/限流/熔断状态仅在单 API 进程内共享，多副本需分别核算容量；页级图像 AI 路由已退役（仅保留未验证兼容响应）。
- **离线 FastAPI `/docs`**：Swagger UI 依赖外部 `cdn.jsdelivr.net`，纯离线环境不可用（仅开发辅助，不影响业务前端）。
- **PyMuPDF AGPL-3.0 许可边界**：仅限内部自托管部署使用；多格式新增原生引擎均为 MIT/Apache-2.0/BSD/标准库。

### 10.3 代码与文档技术债务
- **超大单体文件**：前端 `App.tsx`（~2.1k 行）、`BatchJobsPanel.tsx`（~2.4k 行）、`VerificationRecordsPanel.tsx`（~2.3k 行）、`index.css`（~3.5k 行）及后端 `ocr_qr.py`/`graphics.py`/`visual.py`/`tables.py`/`execution_governance.py`/`engine.py`（均 2k+ 行）。
- **PDF 交互双轨路由**：前端 PDF 交互工作台仍直连 `/api/v1/pdf-compare/*` 后做前端投影，尚未全量切至统一 `/api/v1/compare/tasks`；`compareMode` 暂未在 `create_task()` 支持按任务覆盖。
- **遗留 XML 三方比对代码与宽表耦合**：`batch_xml.py`、`diffEngine.ts`、`sampleXml.ts` 及 `verification_records` 混存通用与保单专属字段。
- **历史审计文档断链**：4 份历史引用的审计/DBA 外部文件（`M0_BASELINE_INTEGRITY_MANIFEST.json`、`CIVS_IMPROVEMENT_ROADMAP.md`、`m0_intranet_readonly_checks.sql`、`M0_DBA_EXECUTION_GUIDE.md`）不在当前仓库磁盘上。

---

## 十一、知识来源清单、覆盖情况及未获取信息

### 11.1 已核查信息来源与覆盖统计

| 来源类别 | 检索范围 | 发现/覆盖数量 | 实际处理情况 | 说明 |
|---|---|---|---|---|
| **Git 仓库历史** | 当前仓库根目录全部分支与提交 | `99` 个提交、`12` 个本地分支（`2026-11-13` ~ `2026-12-17`）+ 当前未提交 diff | **全量审计** | 涵盖 `main`、`codex/engine-v2.0-a1..b3`、`candidate/engine-v3.1-recovery-win`、`refactor/product-hardening`、`archive/round2-42d5268`、`ai-studio-import` 等 |
| **项目文档与审计归档** | 根目录权威文档 + `docs/` 全目录 | `8` 份根文档 + `65+` 份 `docs/` 文档（含 12 份 audit、16 份 archive、5 份 proposals、2 份 ADR、部署/验收/核心字段/AI 审计文档） | **全量梳理** | 已交叉核验 32 个核心代码/测试文件路径均存在于磁盘 |
| **Antigravity 本地历史会话** | 本机 Antigravity `brain/` 目录（只读） | 共 `85` 个历史目录；命中本项目 `64` 个（含 **`33` 个有效顶层用户会话**、`1` 个误投至其他项目的跨工作区会话、`30` 个子 Agent/空目录），另含关键产物 `pdf_compare_accuracy_audit_report.md` | **全量脱敏提取与重点深读** | 已排除当前会话与本轮新建子 Agent；严格脱敏跳过凭据与内网 IP |
| **Codex 本地历史会话** | 本机 `.codex/sessions` 与 `archived_sessions`（只读） | 共 `27` 个本地 `.jsonl` 文件；按 `cwd` 与关键词命中 `Print-Platform` **`4` 个会话**（`2026-12-10` ~ `2026-12-11`） | **全量脱敏提取** | 补齐了 Git 未直接体现的麒麟 `200/CHDIR`、8011 接管、Oracle `DPY-3010`/`libnsl.so.1`、缺 `S3_ACCESS_KEY_ID` 等现场故障 |
| **Claude Code 本地历史会话** | 本机 `.claude/projects/D--Print-Platform`（只读） | **`1` 个会话**（`2ab775bd`） | **全量脱敏提取** | 记录了早期 AI Studio 项目接手审查与 PDF.js Canvas 并发渲染竞态的最初发现 |
| **本地运行诊断日志** | `.data/diagnostics/startup-*.txt`（只读） | `7` 份启动诊断日志（`2026-12-15` ~ `2026-12-16`） | **全量审阅** | 严格未读取 `.env` 与 `actions.env` |

### 11.2 无法访问 / 缺失的历史来源（覆盖缺口声明）

1. **早期 Codex 历史会话缺失**：`codex/engine-v2.0-a1..b3` 等早期分支对应的 Codex 原始对话日志不在本机 `.codex/sessions` 或 `archived_sessions` 中（可能已清理或运行于其他主机），本知识库通过仓库内留存的 `docs/archive/A1..B3_*.md` 与 Git 提交记录进行了最大程度补偿，但原始对话过程无法还原。
2. **Cursor 历史对话缺失**：本机 `.cursor` 目录无本项目可读会话日志。
3. **Antigravity 二进制会话库（`conversations/*.db`）未解析**：只读审阅了 `brain/` 下的可读 `transcript.jsonl` 与 `.md` 产物；未对未导出 transcript 的二进制 `.db` 做逆向解析。
4. **内网生产运行日志与数据库实时状态不可访问**：当前环境无法直连公司内网麒麟服务器、生产 MySQL、Oracle `PUB_EMAIL_SEND`、青云对象存储及私有化 AI 基座，相关内网故障以历史会话现场截图转述、用户反馈与已落地修复代码为依据（已统一标注 `B 级` 或 `[待内网核验]`）。
5. **4 份历史引用外部审计文件不在库内**：`M0_BASELINE_INTEGRITY_MANIFEST.json`、`CIVS_IMPROVEMENT_ROADMAP.md`、`m0_intranet_readonly_checks.sql`、`M0_DBA_EXECUTION_GUIDE.md` 无法直接核对原文。

---

## 十二、知识维护与持续更新机制

1. **按需查阅（事前预防）**：人工开发者及所有 AI Agent 在修改 PDF 引擎、多格式引擎、MySQL 迁移、批量/青云/打印商配对、AI 基座、RBAC 或离线部署脚本前，应先查本文件「[二、历史问题总索引](#二历史问题总索引)」中对应领域的 `EK-*` 条目，避免重踩历史坑。
2. **同步沉淀（事后闭环）**：完成重要缺陷修复、架构决策、内网部署故障处理或生产事故复盘后，须同步更新本文件：
   - 先检索总索引，**已有同类问题则追加演进记录并重估根因与防复发测试**，严禁重复建项；
   - 确属新问题则按 `EK-<域>-<两位序号>` 顺延编号并按标准 14 项精炼记录；
   - 同步更新对应项的「当前状态」「关联 Commit/测试」与「第九节回归追溯表」。
3. **失效标记（拒绝陈旧误导）**：当历史方案被回退、替代或不再适用时，须显式标注 `[已失效/历史方案]` 并注明替代路径，不得继续作为有效最佳实践推荐。
4. **容量与拆分阈值**：当前 40 项问题集中在单一 `ENGINEERING_KNOWLEDGE.md` 内便于跨 Agent 检索与维护；若后续有效问题突破 **80 项** 或单文件超过 **1,500 行**，建议保留本文件作为总索引与高频 Runbook，并按领域拆分至 `docs/knowledge/` 子目录。

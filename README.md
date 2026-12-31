# 瑞智核芯 • 智核比对（IntelliDiff）

**RZCore · IntelliDiff**（中文简称：**智核比对**，英文简称：**IDiff**，当前发布候选版本：**`v1.1.0-rc.1`**）是面向多格式内容对比与金融保险高精度 PDF 核验的企业级统一 Web 工作台。当前 `main` 主分支已完成本阶段全量研发收口，完整整合：

- **核心 PDF 双模式核验引擎（`engine-v3.1-recovery-rc1` + Strict PDF）**：保留向后兼容的**容错模式（`tolerant`）**，新增**严格核验模式（`strict`）**与独立可扩展文档规范（ISO B5 横版保单、A4、产品说明书、批单等），支持三层精度位置/字号/样式/版式差异留痕、P0 严格双轨页面映射（Track A 物理页序 + Track B 内容关联 + 稀有资产锚点 + 确定性有界回退）及解耦于 AI 开关的 600 DPI 1-bit `ImageMask` 原生低资源精确比较主链。
- **统一多格式对比平台与全格式主动取消（`unified-diff-protocol-v1.0`）**：覆盖 **PDF（`pdf_v31`）、图片（`image_v1`）、纯文本 TXT（`text_v1`）、Markdown（`markdown_v1`）、结构化数据 JSON/XML/YAML/CSV（`structured_v1`）与多语言代码（`code_v1`）** 共 6 大格式家族，全格式统一支持运行中「停止对比」、协作式/跨进程真实后台取消、Worker Claim Fencing 与资源释放。
- **Document AI V3.1 独立适配层（默认强制关闭）**：整合零 PII 基准文档画像（`profiler.py`）、L0/L1-B 确定性视觉预筛、R1–R5 五级语义 ROI 与 7 阶段可逆坐标链、单一 SQLite WAL C0–C4 多级内容寻址缓存、精确 `Decimal` 18 项保险关键字段证据融合、SSRF Fail-Closed 与单并发资源治理（OpenAPI 共 124 条路由，零新增数据库表/DDL、零新增离线依赖）。

默认主库为 **MySQL 8.0+（`DATABASE_URL=mysql+pymysql://...`）**，默认启动校验已部署的 MySQL 架构，显式开启 `DATABASE_AUTO_MIGRATE` 时才自动迁移；无 MySQL 的本地离线调试环境可显式指定 SQLite（`DATABASE_URL=sqlite+pysqlite:///../.data/print_platform.db`），API 与构建后的前端静态页由同一进程托管。公司内网统一采用**双机独立、无网 Linux 原生离线压缩包部署**（应用服务器 `/idiff` + 独立 PaddleOCR 模型服务器，**不使用 Docker / Kubernetes / 外网依赖下载**）。

> **核心权威文档导航**：[PRODUCT.md](PRODUCT.md)（产品边界）· [ARCHITECTURE.md](ARCHITECTURE.md)（技术架构）· [DESIGN.md](DESIGN.md)（前端视觉与交互规范）· [NAMING_AND_TERMINOLOGY.md](docs/NAMING_AND_TERMINOLOGY.md)（命名规范与业务术语表）· [AGENTS.md](AGENTS.md)（工程不变量与编码红线）· [CHANGELOG.md](CHANGELOG.md)（版本变更说明）· [ENGINEERING_KNOWLEDGE.md](ENGINEERING_KNOWLEDGE.md)（工程知识库与排障手册）· [ROADMAP.md](ROADMAP.md)（演进路线）· [PDF_STRICT_VERIFICATION_ENGINE_REPORT.md](docs/PDF_STRICT_VERIFICATION_ENGINE_REPORT.md)（严格核验与页码映射报告）· [DOCUMENT_AI_V3_ARCHITECTURE_AND_BENCHMARK.md](docs/DOCUMENT_AI_V3_ARCHITECTURE_AND_BENCHMARK.md)（Document AI V3/V3.1 架构与基准）· [DEPLOY_OFFLINE_LINUX.md](docs/DEPLOY_OFFLINE_LINUX.md)（双机无网离线部署手册）· [PADDLEOCR_VL_INTRANET_FIELD_RUNBOOK.md](docs/PADDLEOCR_VL_INTRANET_FIELD_RUNBOOK.md)（模型机内网验收手册）· [ADR 决策目录](docs/adr/) · [DEVLOG.md](DEVLOG.md)（逐日工程流水）

> **发布候选（`v1.1.0-rc.1`）安全默认与内网门禁边界说明**：
> - `main` 已整合 PR #9（审计安全修复）、PR #10（Document AI V3/V3.1）与 PR #11（Strict PDF 严格核验、P0 双轨页面映射与全格式跨进程取消），**Document AI 默认全量关闭**（`DOCUMENT_AI_ENABLED=false`、`DOCUMENT_AI_MODE=off`、`DOCUMENT_AI_BATCH_ALLOWED=false`、`DOCUMENT_AI_AUTO_TRIGGER_ON_PDF_COMPLETE=false`、`DOCUMENT_AI_VL_ALLOWED_IN_SYNC=false`、`DOCUMENT_AI_MAX_CONCURRENCY=1`），零外部模型调用、零数据库 DDL 变更。
> - 42 个受保护 PDF 核心文件中，严格核验专项仅在有限授权下受控修改 6 个文件（`routing.py`、`extract.py`、`graphics.py`、`match.py`、`text_diff.py`、`engine.py`，另新增独立伴生模块 `strict_policy.py`、`strict_visual.py`），其余 36 个核心文件（含 `visual.py`、`fusion.py`、`execution_governance.py` 与全部 8 份冻结基线 Ground Truth）保持 0 字节不变。
> - **明确区分研发收口与生产可用**：当前为**发布候选版本（`RELEASE_CANDIDATE_READY=YES`）**；真实银河麒麟 V10 内网部署、模型服务器契约取证（`API_CONTRACT_VERIFIED=BLOCKED`）、真实 CPU 推理耗时（`REAL_MODEL_PERFORMANCE=DEFERRED`）与真实业务准确率（`REAL_BUSINESS_ACCURACY=DEFERRED`）尚未完成实机验收，**`PRODUCTION_READY=NO`**，未经内网实测签字严禁在生产环境开启重型外部模型调用。

## Linux 服务器

目标机器安装：

- Python 3.11 或更高，以及 `python3-venv`
- 构建页面时还要 Node.js 22 或更高。如果已经带了 `dist/`，可以不装 Node
- OCR（PaddlePaddle 2.6.2）要求 CPU 支持 AVX。离线部署包已自带 `libgomp.so.1`，系统缺失时自动使用；联网源码部署若想用系统库：Debian/Ubuntu `apt install libgomp1`

拷贝源码时不要带 `backend/.venv`、`node_modules`。密钥放在仓库根目录 `.env`（从 `.env.example` 复制），不要写进仓库。

```bash
chmod +x start.sh
./start.sh
```

只检测、不启动：

```bash
./start.sh --check
```

浏览器打开 `http://127.0.0.1:8011`。生产环境通过 `DATABASE_URL` 注入 `verify@10.0.141.83:3306/ppf` 的完整连接串。开发环境可显式设置 SQLite。首次启动通过 `BOOTSTRAP_ADMIN_PASSWORD` 为初始审核员 `linbowen` 设置密码。

默认批量模式 `qingcloud_oracle` 按北京时间从青云桶 `dispatchdiffservice` 累计扫描当日回传件。配置 `S3_QINGCLOUD_DATE_LAYOUT=day` 时，扫描 `ppf/new/YYYY/MM/DD/` 和 `ppf/new/MM/DD/`，覆盖当前时点前的小时子目录。实际布局为 `ppf/new/YYYY/MM/HH/` 时，设置 `year_month_hour`，系统按对象的 `LastModified` 划分日期。跑批按文件名中的保单号查询 Oracle `PUBDATA.PUB_EMAIL_SEND.EDOR_URL`，下载打印平台原件，结果写入 MySQL。两个来源原件均只读。

主库连接由 `DATABASE_URL` 配置，Oracle 查询使用独立的 `ORACLE_*` 配置。兼容模式 `qingcloud_mysql` 默认需要专用 `PUB_EMAIL_MYSQL_*` 配置，仅在显式设置 `PUB_EMAIL_USE_APP_DB=true` 时允许复用主库。管理员可通过 `POST /api/v1/batch/connections/check` 实测当前业务数据源，应用健康检查只验证主库。

Oracle 默认使用 Thin。连接兼容的 Oracle 11.2 实例时，在后端运行环境部署 **Oracle Instant Client 19c Basic**，然后启用 Thick 并重启后端。Linux 和 Docker 的步骤见 [Oracle Thick 部署与验证](docs/DEPLOY_OFFLINE_LINUX.md#oracle-thick-部署与验证)。

`BATCH_SCHEDULE_ENABLED`、`BATCH_CRON` 和 `BATCH_SCHEDULE_INTERVAL_MINUTES` 初始化工作台调度设置。已有数据库以已保存的工作台设置为准。默认调度时区为 `Asia/Shanghai`。

用 systemd 常驻时，单元文件见 `deploy/idiff.service`（默认目录 `/idiff`，或用 `bash deploy/offline-service.sh deploy` 自动注册为 `idiff.service`）：

```bash
sudo cp deploy/idiff.service /etc/systemd/system/idiff.service
sudo systemctl daemon-reload
sudo systemctl enable --now idiff
```

也可以用 Docker。镜像会安装批量依赖；OCR 扩展装不上时镜像仍然能构建，扫描页识别不可用：

```bash
docker compose --env-file .env -f deploy/docker-compose.yml up --build
```

页面和 API 共用 `http://127.0.0.1:8011`。需要本地容器数据库时可启用 `local-db` profile，并在 `.env` 中设置 `MYSQL_ROOT_PASSWORD`、`MYSQL_PASSWORD` 和指向 `mysql` 的 `DATABASE_URL`。

### 启动失败时

不要只截黑窗口。把下面这个文件带回来：

`.data/diagnostics/latest.txt`

同目录还有带时间的副本，以及进程输出 `server.log`。报告里只有「已填写 / 未填写」，没有密钥内容。

离线安装包在 `backend/vendor/wheels`，PaddleOCR 中文模型在 `backend/vendor/paddleocr`。虚拟环境里还没有这些包时，启动会优先用这两处本地文件安装，不再访问 PyPI。拷到不联网的机器时，请把 `backend/vendor` 一起带走。

已构建过、跳过前端构建：

```bash
SKIP_BUILD=1 ./start.sh
```

端口被占用：

```bash
PORT=8012 ./start.sh
```

## Windows 开发机

```bat
start.bat
```

或只检测：

```powershell
powershell -File .\start.ps1 -CheckOnly
```

Oracle Thick 部署使用与后端 Python 架构一致的 [Instant Client 19c Basic](https://www.oracle.com/cn/database/technologies/instant-client/winx64-64-downloads.html)。安装下载页列出的 Visual C++ Redistributable，把客户端解压到固定目录，并确认 `oci.dll` 位于该目录。手工管理虚拟环境时，安装后端的 `[oracle]` 扩展。

在根目录 `.env` 配置以下两项，然后重启后端。

```dotenv
ORACLE_CLIENT_MODE=thick
ORACLE_LIB_DIR=C:/oracle/instantclient_19
```

用后端虚拟环境执行只读诊断，确认 `oracle.login` 显示 `mode=thick`，并且 `oracle.table` 通过。

```powershell
.\backend\.venv\Scripts\python.exe scripts\doctor.py diagnose --check oracle --env-file .env
```

## 开发模式（热更新）

另开两个终端：

```bash
# 终端 1：API（SQLite）
cd backend
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev,s3,batch,pdf,ocr]"   # Windows
# python -m pip install -e ".[dev,s3,batch,pdf,ocr]"  # Linux
set DATABASE_URL=sqlite+pysqlite:///../.data/print_platform.db
.\.venv\Scripts\uvicorn app.main:app --host 127.0.0.1 --port 8011

# 终端 2：Vite
npm ci
npm run dev
```

Vite 在 `http://127.0.0.1:3000`，并把 `/api` 转到 `8011`。

## AI 基座（可选）

私有化 AI 基座接收后端脱敏的核心矩阵文本，并返回只读建议。页级预审使用矢量文字及本地 OCR，差异和终验由确定性引擎裁决。配置见 `.env.example`，场景发布见 [文本契约](docs/ai-base-scene-prompts.md)。

离线安装和内网验收分别见 [部署手册](docs/DEPLOY_OFFLINE_LINUX.md) 与 [内网交接清单](docs/INTRANET_ACCEPTANCE_1.0.0.md)。

## 统一多格式对比平台与 PDF 核心引擎（`engine-v3.1-recovery-rc1`）

所有格式均通过统一接口 `POST /api/v1/compare/tasks`（输出 `unified-diff-protocol-v1.0`）提交与管理，前端左侧导航提供「新建对比」「PDF 对比」「图片对比」「文本对比」「Markdown」「结构化数据」「代码对比」等专业入口：
- **PDF 专业引擎（`pdf_v31` / `engine-v3.1-recovery-rc1`）**：继续支持统一接口与兼容接口 `POST /api/v1/pdf-compare/tasks`，两者复用同一底层 PDF 引擎、同一任务表（`pdf_compare_tasks`）与同一并发准入守卫（`compare_queue_guard`）。底层承载 `coverage-contract-v3.1`、`diff-event-ir-v1.0` 与 `final_verdict.py`，采用五层确定性架构（L5 运行时 → L4 原生检测 → L3 逻辑文档理解 → L2 确定性裁决 → L1 只读解释审计）：
  - **零模型原生主干**：`LogicalDocument` IR + 多页高频聚类页眉/页脚/边栏剥离、章节锚点跨页逻辑流、基于 `get_drawings()` 的矢量拓扑/斑马纹建表（含表头单位强制比对）、矢量印章 150 DPI 局部 ROI、`seqno` 矢量遮挡、局部 ROI `zxing-cpp` 二维码解码、PDF 内部对象与国密 SM2/SM3 签章校验；离线 `PaddleOCR` / `RapidOCR` 仅对损坏 CMap/纯图/未覆盖扫描 ROI 懒加载兜底。
  - **精确定位与排版体检**：按需局部 `rawdict(clip=...)` 字符级精确高亮框、打印模板排版健康度体检（文字重叠、页边/单元格截断溢出、红字/免责加粗样式退化）、同句修订卡片（`diffCards[]`）与五级低噪分层（`noiseTier`）。
  - **双视觉模式与特性回滚开关**：默认 `PDF_COMPARE_VISUAL_MODE=native_roi_fast`（100% 健康原生页免全页光栅化，异常/扫描/遮挡/位移页自动升格 96 DPI 全页视觉与热力图），可随时通过环境变量切换回 `strict_full_raster` 或单独关闭任意 `PDF_COMPARE_*` 特性开关（详见 `backend/app/core/config.py`）。
- **Phase 2–3 新增五大原生引擎（全离线标准库优先、可选库自动增强）**：
  - **TXT 纯文本（`text_v1`）**：编码自动检测（BOM / UTF-8 / GB18030 / Latin-1）、行尾符识别、行级对齐与行内字符级修订高亮、忽略空白/空行/大小写/行尾符配置。
  - **结构化数据（`structured_v1`）**：覆盖 JSON（JSONPath 路径级语义树、数值精度与数组对齐）、XML（禁用 DTD/实体展开防 XXE、属性与命名空间对比）、YAML（纯 Python 安全子集防 Billion Laughs 锚点炸弹，已装 PyYAML 时自动优先 `SafeLoader`）、CSV/TSV（表头/主键行对齐、列增删改与单元格精确定位）。
  - **图片对比（`image_v1`）**：支持 PNG / JPEG / BMP / TIFF / WebP 魔数识别、尺寸与颜色模式校验、像素差异掩码与差异占比计算、热力图 / 差异框标注（纯 Python 零依赖解码 PNG/BMP，已装 Pillow/OpenCV 时全格式加速与高分辨率分析）。
  - **Markdown 文档（`markdown_v1`）**：同时提供源码行级对比、结构化区块树（标题/列表/代码块/表格/链接/公式）与严格 XSS 清洗后的安全渲染对照预览。
  - **多语言代码（`code_v1`）**：纯静态离线分析（绝不执行待对比代码），支持 Python 原生 `ast`（函数/类/签名/导入/装饰器变更）及 Java / TypeScript / JavaScript / SQL / Go / Shell / HTML / CSS / C / C++ 的轻量结构化与词法注释过滤对比。

所有引擎结论统一分四档：一致（`PASS`）、存在差异（`FAIL`）、需复核（`REVIEW_REQUIRED`）、无法判定（`INCOMPLETE`），严格遵循 `FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS` Fail-Closed 优先级。PDF 基准剖析见 `backend/scripts/benchmark_pdf_compare.py` 与 `backend/tests/test_baseline_evaluation.py`；多格式 Ground Truth 准确性/安全评测与性能基准见 `backend/tests/test_multi_format_accuracy_and_security.py` 与 `backend/scripts/benchmark_multi_format.py`。

## 检查

```bash
npm run check
npm test
```

后端（多格式协议、引擎与 Ground Truth 评测无需外部依赖；全量 `pytest` 默认注入内存 SQLite）：

```bash
python3 -m unittest backend/tests/test_compare_platform_protocol.py backend/tests/test_compare_engines_phase2_3.py backend/tests/test_multi_format_accuracy_and_security.py -v
python3 backend/tests/test_multi_format_accuracy_and_security.py --report
python3 backend/scripts/benchmark_multi_format.py --iterations 5
cd backend && .\.venv\Scripts\python.exe -m pytest
```

## 工作台里要分清的两种手工状态

- **单边预核对**：只上传了一侧文档，仅做单侧要素与字段检查，不能判定基准文档与目标文档一致。
- **双版本比对**：基准文档与目标文档两侧均已就绪，顶部一致性裁定（一致 / 不一致 / 需复核 / 无法判定）与核心字段核对矩阵（`coreChecks`）针对本次双版文档。

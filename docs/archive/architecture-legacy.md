# 架构与运行方式（历史旧版快照 — 已过期）

> **权威提示（2026-12-14 事实审计注记）**：本文件为早期历史快照，其中多项描述已与当前代码事实不符（包括：`ppf/new/` 移动源 PDF 归档、`RapidOCR` 未使用、`X-Operator-Name` 与 `ADMIN_ACCESS_TOKEN` 等均已在后续版本中废止或替代）。请以仓库根目录 [ARCHITECTURE.md](../ARCHITECTURE.md)、[AGENTS.md](../AGENTS.md) 及 `docs/audit/` 下最新审计报告为准，后续将随文档治理正式归档至 `docs/archive/`。

已确认的边界：

- 前端是现有 React 应用。PDF 预览、双屏和可选的本地 OCR 留在浏览器。
- 打印服务商与打印平台 PDF 的预检、页面匹配、文本/表格/矢量/图片/视觉/OCR/二维码差异在 API 进程里计算，结果写入数据库表 `pdf_compare_tasks`，原件和热力图写在 `.data/pdf-compare/{任务号}/`。
- 本平台聚焦打印服务商与打印平台双版本 PDF 核对（单边预核对 `SINGLE_PDF` / 双版本比对 `DUAL_PDF`）、验证台账与对象存储批量任务，**不涉及 XML 三方对比**。浏览器不再把写死坐标的页面要素差异当成 PDF 结论。
- 后端是 `backend/` 里的一个 FastAPI 进程，前缀 `/api/v1`。
- 默认主数据库为 **MySQL 8.0+**（`mysql+pymysql://...`，`utf8mb4`，配置 `pool_pre_ping`、`pool_size`、`max_overflow` 与 `pool_recycle`）；离线单测或无数据库环境仍可通过 `DATABASE_URL=sqlite+pysqlite:///...` 切换至嵌入式 SQLite，本地历史 SQLite 数据可通过 `scripts/migrate_sqlite_to_mysql.py` 一键幂等迁入 MySQL。默认启动校验已部署的 MySQL 架构，显式启用 `DATABASE_AUTO_MIGRATE` 或使用 SQLite 时运行幂等建表与字段补齐。生产 DDL 与验收见 [离线部署手册](DEPLOY_OFFLINE_LINUX.md)。
- 手工：服务端归档复核人确认过的快照（经 `/api/v1/pdf-compare` 或本地字段快照归档），同时自动按 BBox 裁剪旧/新 PDF 局部对比图固化至独立证据目录 `.data/evidence/{record_id}/`（WebP/PNG，与原件 TTL 清理隔离），并持久化 `verify_engine`（`ai_final` / `rule_fallback` / `local_ocr_preview`）、`round_no` 与 `previous_record_id`（同合同保留全部历史轮次并提供 `GET /api/v1/verification-records/{id}/round-diff` 与 `POST /api/v1/records/export` 图文 ZIP/HTML 导出）；当仅走本地 OCR 预览时前端与明细明确提示「仅本地 OCR 预览，不作为双版本一致结论」。
- 批量：API 扫描青云新合同 `ppf/new/{yyyy}/{MM}/{dd}/{HH}/`，旧合同支持双模来源（`LOCAL_DIR` 本地 `oldContracts/` 或 `S3_PREFIX` 青云 `OLD_S3_PREFIX`）。**新旧合同都必须有，不读取 XML**。缺单跳过项标为 `pairing_state=WAITING_PAIR`，下一轮定时/手动 `POST /api/v1/batch/jobs` 自动跨日补齐重配并标记 `REPAIRED`；针对中断/失败任务支持 `POST /api/v1/batch/jobs/{id}/runs`（跳过已成功合同）。新合同与对象存储旧合同归档至对象存储 `print-verify/work|done|failed/`；本地旧合同移入 `oldContracts/done|failed/`。规则核对 + 白名单过滤 + **核心字段 AI 终验**后写台账与批量截图固化。
- 误报治理（差异白名单）：`ignore_rules` 表（`GET/POST/PATCH/DELETE /api/v1/ignore-rules`）在不改动 `/api/v1/pdf-compare` 核心算法的前提下，支持全局/模板前缀绑定的字段级豁免与页码+归一化区域容差豁免，命中后标为 `exempted`（前端折叠留存审计，不计入 `FAIL`/阻断指标）。
- 验收看板与分轨聚合统计：`GET /api/v1/analytics/overview`（支持 `days` 时间窗口与 `dedup_by_contract` 最新合同去重/全部流水口径切换）在排除已软删除记录（`deleted_at IS NULL`）后，以兼容 SQLite 与 MySQL 的统一聚合逻辑返回全局汇总（`overall`）、手工与批量对象存储分轨道明细（`by_source.manual` / `by_source.batch`，含通过率、风险等级四分桶与终验引擎占比）、高频缺陷字段排行 Top 8（`top_defect_fields`）、按日趋势（`trends`）及批量任务与配对自愈汇总（`batch_summary`）。
- 手工保存台账前调用 `POST /api/v1/pdf/final-verifications`（自动带入 `ignore_rules` 过滤与可选关注字段）。默认关注字段、批量定时、旧合同源模式/前缀与告警通道写在表 `workbench_settings`，接口 `GET/PUT /api/v1/workbench-settings`。前端设置页不再暴露本地原件 TTL 清理配置。
- 登录是默认入口：页面 `/login`，会话接口 `POST /api/v1/sessions`、`GET /api/v1/sessions/current`、`DELETE /api/v1/sessions/current`。未登录不能进入业务路由；接口 `401`（`admin_token_required` 除外）由前端清会话并回到 `/login`。`/auth/login` 与 `/auth/me` 仍是别名。顶部栏在登录后维护复核人姓名/工号（`localStorage` + 请求头 `X-Operator-Name`）。服务端 `ADMIN_ACCESS_TOKEN` 继续校验写/删/调参/白名单接口（`X-Admin-Token` / `Bearer`）。关键操作写入 `audit_logs`（`GET /api/v1/audit-logs`、`POST /api/v1/audit-logs`）；台账删除改为软删除（`deleted_at` / `deleted_by`），支持回收站查询与 `POST /api/v1/verification-records/{id}/restorations` 恢复。
- 保单原件和识别用的页面图不入库；归档记录保存文件名与字段快照。视觉识别密钥、青云对象存储密钥与 `ADMIN_ACCESS_TOKEN` 仅从 FastAPI 环境变量读取。
- 生产/单机模式：构建前端到 `dist/` 后，由 API 进程托管静态页与接口。
- 开发模式：Vite 把 `/api` 转到 `http://127.0.0.1:8011`。

## 双版本 PDF 比对

`POST /api/v1/pdf-compare/tasks` 接收 `old_pdf` 与 `new_pdf`。服务提取原生文字、表格、矢量、图片，按页面特征配对后比较；无原生文字的页用 PaddleOCR 补充（RapidOCR 仍在依赖中但当前不调用）；页面渲染后算配准前/后 SSIM 与热力图；二维码用 zxing-cpp 解码。结论只有四种：一致、存在异常、需复核、无法判定。

已落地的边界：

- 一致只表示已核对范围内没有实质差异（文本/表格/矢量/图片/视觉/OCR/二维码覆盖为 verified 或 not_present/not_needed）。
- 字节完全相同的多页 PDF（>8 页）在进入全量提取前即走 `extract_identical_fast()` 轻量预检路径（实测 60 页合同耗时由 `57.87s` 降至 `0.49s`）；`DocumentSession` 对同一 `xref` 嵌入图像做文档级解码/哈希缓存（避免 128 页合同 2,224 次重复解码仅 51 个唯一图像对象）并支持从高 DPI（200 DPI）缓存降采样复用于 96 DPI 视觉比对。
- 解析失败或覆盖不足时结论是无法判定，不会当成一致。服务重启时 `lifespan` 自动回收遗留的 `queued`/`running` 异步比对任务（`recover_interrupted_compare_tasks`），不静默留滞。
- 视觉比较同时保留配准前和配准后指标；像素相同页直接跳过 ORB+ECC 配准（12 页视觉阶段由 `17.25s` 降至 `0.14s`）；未偏移的同尺寸页引入 9×9 高斯模糊局部残差检测，防止大白页上的红章/局部数字改动被整页 SSIM 稀释；对 0 宽/0 高细矢量线（hairline）按最小厚度补齐 IoU 匹配，消除重存 PDF 时的 174 条细线误报；跨页续表在视觉残差屏蔽中覆盖全部续表页坐标框。
- 表格按保单年度对齐，列头模糊匹配命中多数列时保留列名对齐（不再因单列改名退化为位置硬比）；仅行序/列序或分页变化记为版式差异。
- 图文混排页即使包含 >120 字符原生页眉/条款，只要存在大面积未覆盖嵌入图像（未覆盖占比 ≥28% 且单图 ≥18%）仍自动触发混合 PaddleOCR，同时嵌入图相似度升级为 128×128 缩略图 + 局部块峰值差校验，避免大嵌入图内局部数字篡改漏报。
- OCR 不是唯一依据；有原生文字时仍以原生层为准。
- 人工确认或驳回只写回复核标记，不改写机器结论。
- 验收样本与 Precision/Recall：`backend/tests/test_pdf_compare_metrics.py`、`backend/tests/test_pdf_compare_and_batch_reliability.py`。

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/v1/pdf-compare/tasks` | multipart：`old_pdf`、`new_pdf`。同步跑完并返回任务 |
| GET | `/api/v1/pdf-compare/tasks` | 最近任务摘要 |
| GET | `/api/v1/pdf-compare/tasks/{id}` | 任务、预检、页面配对、差异和坐标 |
| GET | `/api/v1/pdf-compare/tasks/{id}/heatmaps/{name}` | 配准前/后热力图 PNG |
| GET | `/api/v1/pdf-compare/tasks/{id}/report` | 结构化报告 |
| PATCH | `/api/v1/pdf-compare/tasks/{id}/diffs/{diffId}` | body：`status` 为 `unreviewed` / `confirmed` / `rejected`，可选 `note` |

依赖在 API 主依赖里：`pymupdf`（1.x）、`pdfplumber`、`rapidfuzz`、`opencv-python-headless`、`zxing-cpp`。PaddleOCR、PaddlePaddle 和 RapidOCR 在可选扩展 `ocr`；扩展未装上时服务仍能启动，扫描页不补文字。RapidOCR 当前不调用。不调用外部大模型。启动诊断写在 `.data/diagnostics/latest.txt`。

## 推荐启动

仓库根目录：

```bat
start.bat
```

或：

```bash
./start.sh
```

- 打开 `http://127.0.0.1:8011`
- 健康检查：`GET /api/v1/health`
- 接口文档：`/docs`

## AI 基座

对接瑞博士场景接口：先 `POST MODEL_TOKEN_URL`（`clientKey` / `clientSec` / `autoFlush: true`）取 token，再 `POST MODEL_BASE_URL/{domainCode}`（Header：`token`、`appId`）。

共用：`MODEL_BASE_URL`（须以 `/api/domain/call/` 结尾）、`MODEL_TOKEN_URL`、`MODEL_APP_ID`、`MODEL_CLIENT_KEY`、`MODEL_CLIENT_SEC`。默认回落：`MODEL_DOMAIN`、`MODEL_VERSION`。

文本复核统一走 `model_scene.review_matrix`。手动对比与批量槽位生成后端 `coreChecks`，子进程经仅绑定回环地址的鉴权通道交给 API 进程发送。手动终验使用 `compareTaskId` 读取已持久化任务。定时与恢复复用批量处理链路。API 进程统一持有 Token 生命周期、并发槽、限流、HTTP 重试和熔断。独立 API 副本分别计配额。响应须回显当前调用的随机矩阵引用和完整字段状态，建议进入只读审计记录。

逐页 AI 核对、页图识别、差异原文分诊及缺字段远程补抽已暂停。原有页级路由返回待复核或未验证。核心矩阵结构、文本场景发布和响应校验见 [AI 基座文本契约](ai-base-scene-prompts.md)。真实服务的通过标准与回滚见 [内网验收交接清单](INTRANET_ACCEPTANCE_1.0.0.md)。

## 批量验证

目录约定见 `docs/batch-s3-layout.md`。MySQL 建表见 `docs/mysql-schema.sql`。

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/v1/batch/run` | 手动触发；body 可选 `{ "prefix": "ppf/new/2026/11/18/" }`，只影响新合同扫描日 |
| GET | `/api/v1/batch/jobs` | 任务列表 |
| GET | `/api/v1/batch/jobs/{id}` | 任务详情（含 `items` 全量列表） |
| GET | `/api/v1/batch/jobs/{id}/items` | 合同明细分页/筛选（支持 `issuesOnly`） |
| GET | `/api/v1/batch/health` | 青云是否配置、本地旧合同目录、调度开关、最近调度时间 |

环境变量：`S3_*`、`OLD_CONTRACT_DIR`（默认仓库 `old-contracts/`）、`BATCH_SCHEDULE_ENABLED`、`BATCH_CRON`（默认 `0 8 * * *`）、`BATCH_TIMEZONE=Asia/Shanghai`、`BATCH_CONCURRENCY`（默认 `0`，按宿主机资源选择 1 或 2 槽）、`BATCH_ITEM_STALE_MINUTES`（默认 `120`）。单合同基础超时 `BATCH_ITEM_TIMEOUT_SECONDS` 默认 480 秒，超过 50 页时按 `BATCH_ITEM_TIMEOUT_PER_EXTRA_PAGE_SECONDS` 每页增加 3 秒，累计上限默认取 `BATCH_ITEM_TIMEOUT_MAX_SECONDS=900`。本地默认关闭调度。

批量执行可靠性保障（已落地并经真实多合同并发 E2E 验证）：

- **独立子进程池隔离与锁治理**：默认 `BATCH_EXECUTOR_MODE=process`，每份合同在 `ProcessPoolExecutor`（`spawn` 上下文，`BATCH_WORKER_MAX_TASKS_PER_CHILD=8` 自动重建工作进程回收 PyMuPDF/OpenCV/OCR 内存池，每个子进程使用紧凑连接池避免连接风暴）中独立运行；单合同超过 `BATCH_ITEM_TIMEOUT_SECONDS` 时主控直接 `kill()` 终止卡死子进程、将 `work/` 归档至 `failed/`、无损重排同池未超时合同并拉起新子进程池继续执行后续队列。触发跑批时在 MySQL 上叠加 `GET_LOCK` 跨实例分布式互斥锁，`batch_pipeline.py` 在耗时计算前立即提交释放事务。
- **防重入与双端前缀隔离**：`run_batch` / `resume_batch_job` 在幂等键检查后校验同前缀活动任务（`PENDING`/`RUNNING`/`CANCELLING`），冲突时返回 `409 batch_already_running`；`collect_day_artifacts` 自动排除嵌套在新合同根前缀下的旧合同前缀（如 `pdf/` 下排除 `pdf/old/`），避免旧合同被误扫为新合同。
- **核心字段抽检与台账口径一致**：当全量 PDF 比对完整覆盖且非 `无法判定` 时，两侧均未载明的可选核心字段（如电子投保单无 `PrtNo`）记为 `MATCH`（透明标注「两侧均未载明该字段」），消除真实样本合同 60% 的自身比对误报；`batch_audit.findings_from_checks` 复用 `_diff_overlaps_check` 对齐 `VerificationRecordRow.stats.diffCount` 统计口径，消除同一差异在明细与台账中的双计。
- **运行中取消、心跳超时与后台异常兜底**：取消检测绕过 SQLAlchemy 身份映射缓存实时查库，允许 `RUNNING -> SKIPPED` 并在取消中止时将 `work/` 对象最佳努力回滚回原始入站键；并发执行器每 5 秒刷新 `updated_at` 心跳并按 `BATCH_ITEM_TIMEOUT_SECONDS` 拦截单合同超时；后台线程未捕获异常兜底将开放批次标为 `FAILED`，避免任务永久滞留 `RUNNING`。

可选依赖：`pip install -e ".[dev,mysql,s3,batch,pdf,ocr]"`。Linux 启动脚本默认安装 `dev,s3,batch,pdf`，再单独尝试 `ocr`。

## 本机测试

```bash
cd backend
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev,s3,batch,pdf,ocr]"
.venv\Scripts\python -m pytest
```

测试默认使用内存 SQLite + 模拟对象存储，不需要启动数据库或对象存储。

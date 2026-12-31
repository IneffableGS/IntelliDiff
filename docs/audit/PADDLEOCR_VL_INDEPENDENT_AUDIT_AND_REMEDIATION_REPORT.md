# IntelliDiff × PaddleOCR-VL-1.8 独立全链路审计、全量缺陷收敛与内网联调候选版本归档报告

> **归档定位**：本文档为 IntelliDiff × PaddleOCR-VL-1.8 独立全链路源码审计、38 项独立 HTTP Mock 模拟联调、12 项审计缺陷（`DEF-01` ~ `DEF-12`）与超时预算语义收口、42 个受保护核心文件指纹核验及 Linux 离线候选包构建的统一权威归档（已按项目文档治理规范清理所有个人工作区路径、凭据与原始运行日志）。  
> **归档日期**：2026-12-29  
> **候选分支**：`fix/docai-audit-remediation`（基于 `main` `eb2adea067cc9cf442f9abc62f049e1635e3c3ab`）  
> **总体状态**：`LOCAL_REMEDIATION_PASS / INTRANET_CONTRACT_GATE_BLOCKED`  
> **配套文档**：
> - 现场分步联调操作手册：[`docs/PADDLEOCR_VL_INTRANET_FIELD_RUNBOOK.md`](../PADDLEOCR_VL_INTRANET_FIELD_RUNBOOK.md)
> - 空白现场验收与契约核验记录表：[`docs/audit/PADDLEOCR_VL_INTRANET_ACCEPTANCE_RECORD_TEMPLATE.md`](PADDLEOCR_VL_INTRANET_ACCEPTANCE_RECORD_TEMPLATE.md)
> - 离线集成与运维手册：[`docs/PADDLEOCR_VL_INTEGRATION.md`](../PADDLEOCR_VL_INTEGRATION.md)
> - V2 审计与内网实机操作手册：[`docs/DOCUMENT_AI_V2_AUDIT_AND_INTRANET_ACCEPTANCE.md`](../DOCUMENT_AI_V2_AUDIT_AND_INTRANET_ACCEPTANCE.md)

---

## 一、19 项验收门禁状态总表（严格停靠内网真实契约门禁）

| 门禁项 | 状态 | 客观证据与验证边界 |
|---|---|---|
| `LOCAL_CODE_AUDIT` | **PASS** | 全链路源码审计、AST 依赖图、超时预算矩阵与 `DEF-01` ~ `DEF-12` 闭环复核完成 |
| `DEFECT_REMEDIATION_VERIFIED` | **PASS** | 12/12 项审计缺陷 + 超时/租约语义对齐 + 取证脚本纯标准库独立化全部修复并经回归验证 |
| `API_CONTRACT_VERIFIED` | **BLOCKED** | 缺少目标模型机真实服务端源码、OpenAPI Schema 与脱敏实测响应（`API_CONTRACT_SOURCE_INCOMPLETE`） |
| `MOCK_HTTP_INTEGRATION_VERIFIED` | **PASS** | 独立子进程回环 HTTP Mock（`TENTATIVE_CONTRACT_LOCAL_MOCK`，零 `app.*` 代码共享）**38/38 PASS（0 FAIL）** |
| `END_TO_END_SIMULATION_VERIFIED` | **PASS** | FastAPI + Cookie/CSRF + SQLite + 跨进程锁 + 独立子进程 Mock 端到端模拟全通 |
| `FAILURE_RECOVERY_VERIFIED` | **PASS** | 建连拒绝/连接超时/读取超时/中途断连/400/401/403/429/500/503/畸形 JSON/Single-Flight 异常/服务重启恢复全通 |
| `RESOURCE_GOVERNANCE_VERIFIED` | **PASS** | 单并发显式收敛、跨进程互斥锁、同步 `<45s` 硬截止时间、有界流式响应读取、`remoteBusyUncertain` Fail-Closed 全通 |
| `SECURITY_VERIFIED` | **PASS** | P0 `DEF-04` 空白名单 Fail-Closed + DNS 解析 IP 绑定防 Rebinding、4 角色 RBAC/CSRF、探活 `ADMIN_ONLY`、`org_scope` 隔离全通 |
| `REGRESSION_VERIFIED` | **PASS** | 后端全量回归（0 failed）、Document AI 专项全通、AI 外发边界全通、前端 **119/119 passed**、`tsc` 0 错误、`vite build` PASS |
| `CORE_PROTECTION_VERIFIED` | **PASS** | 42 个核心保护文件与 `eb2adea` 相比 0 字节改动（Git Tree 聚合 SHA-256 `1BAA84C04D53B477AD60D6AE611D6445AC7CF9C02B82F36C70D35F7F4A108888`） |
| `OFFLINE_DEPLOYMENT_PACKAGE_VERIFIED` | **PASS** | Linux x86_64 全量包与升级包均 `dirty=false`、`testsVerified=true`，实测全量解包 `SHA256SUMS` 与脱离源码仓隔离导入通过 |
| `INTRANET_ACCEPTANCE_TOOL_READY` | **PASS** | `verify_document_ai_intranet.py`、`verify_intranet_linux_mysql.py`、`profile_paddle_cpu_bottleneck.sh` 纳入离线包且本地冒烟通过 |
| `PADDLE_CONTRACT_COLLECTION_TOOL_READY` | **PASS** | `scripts/collect_paddle_contract_evidence.py`（纯 Python >= 3.8 标准库，零三方依赖）及独立内网取证工具包构建与本地实测通过 |
| `INTRANET_NETWORK_VERIFIED` | **DEFERRED** | 本地不访问、不探测公司内网服务器，须在内网现场执行 |
| `REAL_PADDLE_INFERENCE_VERIFIED` | **DEFERRED** | 须在真实 API 契约核对通过后于内网实机执行 |
| `REAL_BUSINESS_ACCURACY_VERIFIED` | **DEFERRED** | 须使用内网授权脱敏样本与人工双盲 GT 实测 |
| `REAL_INFERENCE_PERFORMANCE_VERIFIED` | **DEFERRED** | 须在模型机真实硬件（4C8G vs 8C16G 待现场核实）实测；Mock 耗时绝不代表模型性能 |
| `INTRANET_INTEGRATION_READINESS` | **BLOCKED** | 本地已达 `LOCAL_REMEDIATION_AND_PACKAGE_READY`，受 `API_CONTRACT_VERIFIED=BLOCKED` 门禁阻断，须先完成真实契约取证核对 |
| `PRODUCTION_READY` | **NO** | 未完成内网契约核验、实机验收、脱敏双盲 GT 验收及 14 天 SHADOW 观察前恒为 `NO` |

---

## 二、真实 Paddle API 契约核查状态（`API_CONTRACT_SOURCE_INCOMPLETE`）

客户端当前基于 PaddleX Serving V2 暂定契约实现（`backend/app/services/document_ai/paddle_client.py`、`normalizer.py`、`config.py`），**所有维度均须经现场只读取证工具采集真实服务端证据后逐项签字确认**：

| 核查维度 | 客户端当前实现（暂定契约） | 本地验证结果（Mock） | 真实内网服务端证据 | 现场验证要求 |
|---|---|---|---|---|
| Base URL / 监听端口 | 可配置 `DOCUMENT_AI_BASE_URL` + 强制 `DOCUMENT_AI_ALLOWED_HOSTS` | PASS（Fail-Closed + DNS IP 绑定） | 缺失（预期 `8080` 未实测） | **必须现场 `ss -ltnp` 确认** |
| Health 路由与档位字段 | `GET /health`，兼容 `activeProfile` / `active_profile` / `profile` / `pipeline` | PASS（区分匹配/不匹配/未知） | 缺失 | **必须现场采集 `/health` JSON** |
| OCR / VL 端点路径 | `POST /ocr`（lightweight）；`POST /layout-parsing`（vl） | PASS（含 404 档位错配识别） | 缺失 | **必须现场采集 `/openapi.json`** |
| Content-Type 与传输形态 | `application/json`，Base64 `file` + `fileType`（`0=PDF, 1=Image`），禁 URL/路径 | PASS（跨进程字节/宽高核验） | 缺失（需确认是否 multipart） | **必须核对 OpenAPI `requestBody`** |
| 业务状态码与响应结构 | `errorCode == 0`（严格整数，拒 `bool`/非法串）；`ocrResults` / `layoutParsingResults` | PASS（严格 Schema + 禁脏缓存） | 缺失 | **必须核对真实脱敏响应结构** |
| 坐标与表格结构 | 像素 `[x0,y0,x1,y1]` 逆映射至 `pdf_points_top_left_v1`；表格透出 HTML/Markdown，`TableBlock.rows` 如实留空 | PASS | 缺失 | **必须核对坐标系与表格格式** |
| 鉴权方式与限流 | 可选 `DOCUMENT_AI_AUTH_TOKEN` + `DOCUMENT_AI_AUTH_HEADER`；HTTP 429 映射 `SERVER_BUSY` + `Retry-After` | PASS | 缺失 | **必须确认是否启用鉴权（不导出凭据）** |

---

## 三、端到端超时预算、租约与绝对截止时间矩阵（复核对齐结果）

经逐文件源码核查（`config.py`、`paddle_client.py`、`service.py`、`orchestrator.py`、`api/v1/document_ai.py`、`deploy/document-ai.env.example`），本轮同步收敛了 3 项超时/租约语义缺口（① `claim_next_queued_job` / `claim_specific_queued_job` 领取 `diagnosticLongRun` 任务时初始租约即按 `vl_diagnostic_timeout + 60s = 1860s` 计算；② `_httpx_request` 对 `pool` 超时同步钳制 `<= read_timeout`；③ `execute_claimed_document_ai_job` 落地真实墙钟 `hard_deadline_mono` 并通过 `parse_page(..., timeout_override_seconds=...)` 将剩余预算向下透传至同步与多区域请求）：

| 层级 / 参数 | 配置项 / 代码位置 | 默认值与范围 | 实际语义与冲突检查 |
|---|---|---|---|
| **反向代理 Nginx** | `deploy/nginx.conf` / 现场 Nginx | `proxy_read_timeout 60s`（常规） | 同步接口总预算上限被硬钳制在 `55s`（默认 `45s`），严格低于 `60s`；VL 与长耗时任务强制异步队列（`async=true`），不占用 Web 请求线程 |
| **HTTP 分阶段超时** | `DOCUMENT_AI_CONNECT_TIMEOUT_SEC` / `WRITE` / `POOL`（`paddle_client.py`） | Connect `5s` / Write `30s` / Pool `10s` | 全部钳制为 `<= 当前单次 read_timeout`；建连/连接池超时证明请求未送达（`remoteBusyUncertain=False`），写/读超时保守置 `remoteBusyUncertain=True` |
| **轻量 PP-OCRv5 推理超时** | `DOCUMENT_AI_LIGHTWEIGHT_TIMEOUT_SEC` | 默认 `30s`（范围 `1–300s`） | 单区域 `/ocr` 读超时，无自动盲重试 |
| **普通 VL 推理超时** | `DOCUMENT_AI_VL_TIMEOUT_SEC` | 默认 `180s`（范围 `1–1800s`） | `diagnosticLongRun=False` 时的单区域 `/layout-parsing` 读超时；普通用户不可突破；超时后进入 Fail-Closed `remoteBusyUncertain` |
| **管理员长耗时诊断超时** | `DOCUMENT_AI_VL_DIAGNOSTIC_TIMEOUT_SEC`（仅 `admin` 显式传 `diagnosticLongRun=true`） | 默认 `1800s`（范围 `60–3600s`） | 针对纯 CPU 复杂页历史 ~26 分钟观测；`inference_timeout_for()` 返回 `max(vl_timeout, vl_diagnostic_timeout)`，且领取初始租约与心跳租约均为 `max(120, timeout + 60) = 1860s`，Single-Flight 领导者租约同步为 `1860s` |
| **同步任务总预算** | `DOCUMENT_AI_SYNC_TOTAL_BUDGET_SEC`（`api/v1/document_ai.py` + `orchestrator.py`） | 默认 `45s`（范围 `5–55s`） | ① 同步接口永久禁止 VL；② API 层拒收明显超预算请求；③ 执行器按 `t_job_start + sync_total_budget_seconds` 强制墙钟截止，实时钳制每单元 `timeout_override_seconds` 并停止后续单元 |
| **单任务额外预算与绝对截止时间** | `DOCUMENT_AI_MAX_TASK_EXTRA_BUDGET_MS` & `taskDeadlineAt`（`orchestrator.py`） | 默认 `0`（不设额外紧缩，采用绝对上限 `<= 7200s`） | 显式设置 `>0` 时超出预算停止后续单元并保留已完成证据；未设置时按 `min(7200s, units*(unit_timeout+connect+write)+60s)` 设绝对墙钟上限并持久化 `job.taskDeadlineAt` |
| **已废弃冷却配置** | `DOCUMENT_AI_POST_TIMEOUT_COOLDOWN_SEC` | 已废弃（`DEF-09` 显式告警） | **绝不**在固定时间后自动解除 `remoteBusyUncertain`，解除仅允许管理员核实模型机空闲后走审计接口 `POST /remote-busy/ack-idle` |

---

## 四、全量缺陷关闭矩阵（`DEF-01` ~ `DEF-12` + 发布前复核收敛项）

| 编号 | 严重度 | 定位模块 | 根因摘要 | 修复方案与回归测试 | 修复前 → 修复后状态 |
|---|---|---|---|---|---|
| **`DEF-01`** | P1 | `normalizer.py`, `persistent_cache.py`, `service.py` | 嵌套字段类型错误被静默转空并入 L2 缓存；缺协议版本隔离 | 严格校验 OCR/VL 嵌套字段/置信度/几何框；升级 `norm-v3` 启动清旧缓存并 `wal_checkpoint(TRUNCATE)`；空解析不入缓存（`T16`, `test_def01_*`） | FAIL → **本地已关闭** |
| **`DEF-02`** | P1 | `normalizer.py`, `service.py` | 非整数 `errorCode` 抛 `ValueError` 逃逸并泄漏 Single-Flight 租约 | `_parse_error_code()` 严格拒 `bool`/`float`/非法串；Single-Flight 领导者释放纳入 `try/finally`（`T17`, `test_def02_*`） | FAIL → **本地已关闭** |
| **`DEF-03`** | P1 | `paddle_client.py` | 依赖英文文案分类连接错误，中文 Windows 拒连误锁 `remoteBusyUncertain` | 跨语言 `classify_network_exception()` 基于异常类/`errno`/`winerror`/阶段严格区分建连前与发送后失败（`T07`, `T26`, `test_def03_*`） | FAIL → **本地已关闭** |
| **`DEF-04`** | **P0** | `security.py`, `paddle_client.py` | `DOCUMENT_AI_ALLOWED_HOSTS` 为空时 Fail-Open；缺编码绕过与 DNS IP 绑定 | 空白名单强制 Fail-Closed；拦截公网/元数据/八进制与整数 IPv4/内嵌凭据；DNS 解析后绑定 `resolved_ip` 建连（`E01`, `test_def04_*`） | FAIL → **本地已关闭** |
| **`DEF-05`** | P1 | `orchestrator.py`, `api/v1/document_ai.py` | 同步模式遗留 `QUEUED` 孤儿或误领他任务；缺低于 Nginx 60s 预算 | API 层同步预算预检 + 释放 DB Session；`claim_specific_queued_job(job_id)` 定向领取与原子回滚；启动恢复补扫 DB 孤儿 `QUEUED`（`E02`, `test_def05_*`） | FAIL → **本地已关闭** |
| **`DEF-06`** | P1 | `scripts/build_civs_offline_packages.py` | 旧离线包 `dirty=true`、缺 `verify_intranet_linux_mysql.py`、未裁剪研究评估目录 | AST 实证 `strategy/` 在线必需、`evaluation/` 零在线调用；运行包剔除 `evaluation/` 并纳入全部内网验收/取证脚本；干净提交构建 `dirty=false` 全量/升级包 | FAIL → **本地已关闭** |
| **`DEF-07`** | P2 | `config.py` | 配置支持 `max_concurrency=2` 但实际单槽执行无提示 | `max_concurrency > 1` 显式降级为 `1` 并打告警/透出诊断接口（`T23`, `test_def07_*`） | 语义冲突 → **本地已关闭** |
| **`DEF-08`** | P2 | `documentAiReadiness.ts`, `DocumentAiStatusPanel.tsx`, `paddle_client.py` | 前端未区分 HTTP 可达与模型档位匹配/未知；后端缺 `active_profile` 兼容 | 前端 11 态就绪解析清晰区分档位不匹配/未知/契约未验/远端不确定；后端兼容 `activeProfile` 与 `active_profile`（`documentAiReadiness.test.ts`） | 诊断模糊 → **本地已关闭** |
| **`DEF-09`** | P2 | `paddle_client.py`, `config.py` | `urllib` 单超时无连接复用；死配置未标废弃 | 复用既有离线 wheel `httpx.Client` 实现分阶段超时与有界流式读取；显式废弃 `DOCUMENT_AI_POST_TIMEOUT_COOLDOWN_SEC`（`test_def09_*`） | 能力缺口 → **本地已关闭** |
| **`DEF-10`** | P2 | `service.py`, `normalizer.py`, `paddle_client.py` | Schema 失败遥测漏计；400 误熔断；429 分类不清；`0.0` 置信度丢失 | 修正 `remote_invoked`；400/422 → `INPUT_REJECTED` 不熔断；429 → `SERVER_BUSY` + `Retry-After`；保留 `0.0` 置信度（`T11/T12/T15/T18`, `test_def10_*`） | 多项瑕疵 → **本地已关闭** |
| **`DEF-11`** | P2 | `api/deps.py`, `api/v1/{document_ai,pdf_compare}.py`, `pdf_compare_store.py`, `orchestrator.py` | `GET /status?probe=true` 非管理员可触发；读取不存在的 `request.state.auth_principal` 致 `org_scope` 恒空 | 统一 `require_admin_access` 与 `get_principal_org_scope` 读取 `request.state.principal`；贯通手工/自动 `org_scope`，缺失时隔离至 `task:<id>`（`test_def11_*`） | 越权/隔离缺陷 → **本地已关闭** |
| **`DEF-12`** | P3 | `DocumentAiStatusPanel.tsx`, `DocumentAiEvidenceDrawer.tsx`, `docs/*` | 前端暴露未经确认服务器路径与 `4C8G`；未明示 `TableBlock.rows` 边界 | 清除前端硬编码绝对路径与冲突硬件口径；如实区分 Markdown/HTML 与 `TableBlock.rows` 未解析状态（`documentAiReadiness.test.ts`） | 文案/边界问题 → **本地已关闭** |
| **`T-ALIGN`** | P2 | `orchestrator.py`, `service.py`, `paddle_client.py` | `diagnosticLongRun` 领取初始租约未对齐 `1860s`；同步预算未做运行时墙钟钳制；`pool` 超时未随 `read` 钳制 | 对齐 `compute_job_lease_seconds(svc, diagnostic_long_run=...)`、落地 `hard_deadline_mono` + `timeout_override_seconds` 与 `pool` 钳制（`test_timeout_alignment_*`） | 语义缺口 → **本地已关闭** |
| **`PORT-01`** | P2 | `scripts/collect_paddle_contract_evidence.py` | 初版取证脚本顶层 `import httpx`，在未装 `httpx` 的模型机无法独立运行 | 重构为 **100% Python >= 3.8 标准库**（零三方依赖），补充全量监听端口与进程只读发现（`test_collect_paddle_contract_evidence_is_stdlib_only_and_standalone`） | 不可独立运行 → **本地已关闭** |

---

## 五、脱敏本地测试证据汇总

> **说明**：所有本地测试均使用合成 PNG/PDF 与独立本地回环 Mock 服务（`backend/tests/helpers/mock_paddle_server.py`，标记 `TENTATIVE_CONTRACT_LOCAL_MOCK`），未触碰任何真实客户保单、未访问任何公司内网服务器。

1. **独立 HTTP Mock 38 项端到端复测（`T01–T36` + `E01–E02`）**：**38/38 PASS，0 FAIL**（原审计基线 `32/38 PASS, 6 FAIL` 全部清零）。
2. **Document AI 后端专项回归（6 套测试文件）**：覆盖 Schema 强校验、`norm-v3` 缓存隔离、Single-Flight 异常释放、跨语言网络异常、P0 SSRF 与 DNS IP 绑定、同步定向领取与孤儿恢复、单并发告警、超时/租约对齐、400/429/503 分层、置信度 `0.0`、`active_profile`、探活 RBAC、机构命名空间与纯标准库取证脚本。
3. **全量后端回归（`pytest backend/tests`）**：零失败通过（仅 4 项正当环境边界跳过：1 项本地 gitignored 真实保单样本缺失、3 项 Windows 环境缺少 Linux `/proc`）。
4. **前端全量校验**：`npm test -- --run` **119/119 PASS**、`npx tsc --noEmit` **0 错误**、`npm run build` 生产构建通过（`dist/` 零外链 CDN）。
5. **42 个受保护核心文件零改动核对**：`backend/app/services/pdf_compare/*.py`（33）+ `backend/app/services/execution_governance.py`（1）+ `backend/tests/ground_truth/baseline/*`（8），与基线 `eb2adea` 的 Git Tree 聚合 SHA-256 均为 `1BAA84C04D53B477AD60D6AE611D6445AC7CF9C02B82F36C70D35F7F4A108888`（`git diff` 0 字节）。
6. **Linux x86_64 离线候选包与独立取证工具包核验**：全量包、升级包与独立取证工具包均从干净提交（`dirty=false`、`testsVerified=true`）构建，实测解包全量 `SHA256SUMS` 校验 100% 通过、9 个 `.sh` 均为 LF、剔除 `evaluation/` 后脱离源码仓隔离导入 `app.main` / `document_ai` / `router_v2` / `roi_renderer` 全部通过。

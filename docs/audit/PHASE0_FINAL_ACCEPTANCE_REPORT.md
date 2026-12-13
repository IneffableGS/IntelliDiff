# CIVS Phase 0 最终验收报告（Final Acceptance Report）

> **日期**：2026-12-13｜**分支**：`main`｜**架构基准**：`docs/audit/CIVS_IMPROVEMENT_ROADMAP.md` (v2.1.1)
> **最终门禁结论**：**`BLOCKED`（离线实现与自动化验证全部 PASS；未满足 `PHASE0_CLOSED` 真实环境门禁，严禁虚标关闭）**

---

## 1. 各 Track 验收结论汇总

| Track | 离线开发与测试 | 真实环境验收 | 综合结论 |
|---|---|---|---|
| **D1**（统一最终裁决与忽略规则硬守卫） | PASS | BLOCKED（缺权威 RC1 + Linux 原生测试） | `PASS WITH LIMITATIONS` |
| **S1**（86 端点 RBAC / SA / Cookie & CSRF / 审计身份） | PASS | NOT VERIFIED（待 4 项口径签批 + Gate B） | `PASS WITH LIMITATIONS` |
| **S2**（AEAD / SSRF / 4层上传 / 外部 MySQL & Oracle 加固） | PASS | NOT VERIFIED（待白名单/主密钥审批 + 内网联调） | `PASS WITH LIMITATIONS` |
| **E0**（Engine v3.1 三层契约 / `configHash` / SHA-256 证据外置） | PASS | BLOCKED（待 Gate B 放行 0003/0004） | `PASS WITH LIMITATIONS` |
| **O1**（容器非 root / Nginx 900s&60s / Entrypoint / Pillow / S3） | PASS | NOT VERIFIED（宿主机 Docker Daemon 未启动） | `PASS WITH LIMITATIONS` |
| **P0-Prep**（样本授权、脱敏规范与双盲标注协议） | PASS | NOT VERIFIED（待业务/合规签批） | `PASS WITH LIMITATIONS` |
| **M0-A / M0-B（Gate B 真实数据库核查）** | PASS（只读套件与回收包就绪） | BLOCKED（离线环境不可连内网库） | `BLOCKED` |

---

## 2. Phase 0 全部独立本地 Git 提交清单（均未 Push）

| 顺序 | Commit SHA | Track | 核心内容 |
|---|---|---|---|
| 1 | `86b7f1d` | D1 | 统一最终裁决 `final_verdict.py`、高风险忽略规则硬守卫、四端口径统一 |
| 2 | `bc187fb` | S2 | AES-256-GCM AEAD 凭据加密与轮换、SSRF IP 绑定、4 层流式上传防护 |
| 3 | `c04dd0d` | E0 | Engine v3.1 三层契约、真实构建身份、SHA-256 外置证据库、Alembic `0003/0004` |
| 4 | `efff2ed` | S1 | 全量 RBAC 中间件、Service Account (`0005`)、Cookie/CSRF、限流、防伪造、`batch.py:653` 修复 |
| 5 | `f4447ee` | O1 | 非 root `Dockerfile.backend`、Nginx 代理头与分层超时、Entrypoint 只读守卫、Pillow、S3 代理/TLS |
| 6 | `56e6fde` | P0-Prep | Pilot 样本授权审批模板、PII 脱敏规范、30–50 对分层抽样与双盲标注协议 |
| 7 | `e42f243` | S2 (M0-B) | 外部 MySQL 单例连接池复用与 dispose、`read_timeout`/`write_timeout`、无排序列 Fail-Closed、Oracle 重试与异常脱敏 |
| 8 | `b2d9107` | E0 | 构建身份补齐确定性 16 位 `configHash` |
| 9 | `915f25b` | S1 | 精确文档与测试断言 `86` 个去重 `/api/v1/*` 端点（79 基线 + 2 E0 + 5 S1） |
| 10 | `2f5fb1d` | O1 | Nginx 长耗时比对/批量/导出路由对齐 `900s`（普通 `/api/` 保持 `60s`），`docker-compose.yml` WIP 恢复 `OCR_DET_MAX_SIDE_LEN=2000` |
| 11 | `ea3d39b` | Phase 0 A1/A3 | 13 表基线预检（防止 `0003` 空锚点冒充空库初始化）、`users.role` 遗留角色审计、`RC1_BASELINE_RECOVERY_PROPOSAL.md` |

### WIP 与冻结资产保护核查
- 全部既有用户 WIP（`main.py:165`、`config.py:82`、`docker-compose.yml` 其余行、`pdf_compare/*` WIP、`execution_governance.py` 等）**100% 保留在工作区，零覆盖、零误提交**。
- `M0_BASELINE_INTEGRITY_MANIFEST.json` 33 项 `historical_rc1_verified_files` 复核：**28/33 精确一致**，其余 5 项均为本轮启动前既有状态（4 个文本 CRLF 差异 + `extract.py` 既有漂移），**零新增漂移**。

---

## 3. 测试、构建与离线迁移验证证据

1. **后端专项与集成回归（Windows + `resource` 最小测试桩）**：
   - D1 + S2（含 M0-B 外部源）+ E0（含 `configHash`）+ S1（86 端点×5 主体）+ O1 + `schema_migrate` + `workbench_settings` + `records` + `alert_email` + `batch_report` + Oracle 单元套件：**全部 PASS**（其中 10 套件综合回归 `68/68 PASS`，S2/E0/S1/D1/Oracle 关联回归中除 2 个已知基线阻塞项外全部通过）。
   - **已知既有阻塞失败（非本轮回归）**：
     - `test_qingcloud_oracle_pipeline.py::test_process_pool_worker_downloads_via_http_and_compares`：Windows 子进程导入冻结的 `execution_governance.py:16 import resource` 失败。
     - `test_qingcloud_oracle_pipeline.py::test_qingcloud_oracle_e2e_api_healing_and_resume`：真实 PDF 比对调用受既有 RC1 `session.py` 缺失 `telemetry_snapshot()` 阻塞。
2. **前端全量测试与生产构建**：
   - `npm test`：**`59 / 59 passed`**。
   - `npm run build`（Vite 8.3.8）：**`PASS`**。
3. **部署与 Alembic 离线迁移**：
   - `docker compose -f deploy/docker-compose.yml config --quiet`：**`rc = 0`**。
   - `alembic heads`：单一 head **`20261213_0005 (head)`**（无多 head 分叉）。
   - `alembic upgrade 20261116_0002:head --sql`（MySQL 方言）：**`rc = 0`**，干净生成 `verification_records.v31_contract_json` 与 `CREATE TABLE service_accounts` 增量 DDL。
   - **Linux Docker Build 与原生 Linux `pytest backend/tests -rs --tb=line -q`**：当前 Windows 宿主机 Docker Desktop Daemon 未启动且无独立 WSL Linux 发行版，标记为 **`NOT VERIFIED`**（需在启动 Docker Desktop 或内网 Linux 机执行）。

---

## 4. 未关闭阻塞项与责任方清单

| 阻塞项 | 影响范围 | 责任方 | 所需动作 |
|---|---|---|---|
| **权威 RC1 制品缺失**（`session.py` / `extract.py`） | D1 正式关闭、真实 PDF 端到端回归 | 项目负责人 / 历史构建归档 | 提供与 Manifest SHA-256 严格一致的 2 个文件并批准恢复 |
| **Gate B 真实数据库证据**（M0-A/B-BLK-01~05） | E0/S1 实库迁移、Phase 0 关闭、R1/L1 生产验收 | 内网 DBA | 执行 `m0_intranet_readonly_checks.sql` 并回填 `GATE_B_EVIDENCE_AND_APPROVAL_PACKAGE.md` |
| **Linux 原生全量测试与 Docker Build** | O1 与 Phase 0 正式关闭 | 运维 / 开发（Linux 环境） | 启动 Docker / Linux 机执行 `docker build` 与无桩 `pytest backend/tests -rs --tb=line -q` |
| **7 项安全与合规审批** | S1/S2/P0-Prep 生产参数定稿 | 业务 / 安全 / 法务 / 运维 | 签批 `GATE_B_EVIDENCE_AND_APPROVAL_PACKAGE.md` 第三节全部 7 项 |

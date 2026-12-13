# CIVS 候选版本最终工程审计与发布门禁报告（Phase 0 ～ Phase 3）

> **日期**：2026-12-14｜**分支**：`main`｜**架构基准**：`docs/audit/CIVS_IMPROVEMENT_ROADMAP.md` (v2.1.1 / ADR-01～ADR-06)
> **最终门禁结论**：
> - **离线工程开发是否完成**：**`YES`（Phase 0 / Phase 1 / Phase 2 全部可实施工程代码与 Phase 3 V1/V2/V3 验收工具链已 100% 离线落地并通过集成回归）**
> - **各 Phase 正式关闭状态**：**Phase 0 `BLOCKED` · Phase 1 `BLOCKED` · Phase 2 `BLOCKED` · Phase 3 `NOT VERIFIED`**（均受制于外部真实环境门禁，严禁以离线通过冒充正式关闭）
> - **Engine v3.1 候选基线是否可信**：**`BLOCKED`（缺 2 个权威 RC1 文件 `session.py`/`extract.py`；已交付独立 Windows Job Object 适配器 `win_job_governance.py` 与恢复审批方案，冻结资产零新增漂移）**
> - **真实环境验收是否通过**：**`NO`（Gate B、Linux/Docker 构建、分离式 MySQL 8.0+ 压测与真实 30–50 对 Pilot 盲测尚未执行）**
> - **是否具备 `PRODUCTION_READY` 条件**：**`NO`（停止于最终事实审计、真实环境验收及正式发布审批门禁）**

---

## 一、Phase 0 ～ Phase 3 全 Track 实施与验收矩阵

| 阶段 | Track | 核心 Commit | 离线工程实现 | 离线自动化验收 | 真实环境验收 | 正式关闭状态 |
|---|---|---|---|---|---|---|
| **Phase 0** | **D1** 统一裁决与忽略硬守卫 | `86b7f1d` | PASS | PASS | BLOCKED（缺 RC1 + Linux 回归） | **BLOCKED** |
| **Phase 0** | **S2** AEAD / SSRF / 上传 / M0-B 外部源 | `bc187fb`, `e42f243` | PASS | PASS | NOT VERIFIED（待白名单/主密钥审批） | **BLOCKED** |
| **Phase 0** | **E0** 三层契约 / `configHash` / SHA-256 证据 | `c04dd0d`, `b2d9107` | PASS | PASS | BLOCKED（Gate B） | **BLOCKED** |
| **Phase 0** | **S1** 全量 93 端点 RBAC / SA / Cookie & CSRF | `efff2ed`, `915f25b`, `7a0de53` | PASS | PASS | NOT VERIFIED（待签批 + Gate B） | **BLOCKED** |
| **Phase 0** | **O1** 非 root / Nginx 900s&60s / Entrypoint / S3 | `f4447ee`, `2f5fb1d` | PASS | PASS | NOT VERIFIED（Docker Daemon 未启） | **BLOCKED** |
| **Phase 0** | **P0-Prep & A1/A3** 样本规范 / 13 表预检 / RC1 方案 | `56e6fde`, `6d9733e`, `ea3d39b` | PASS | PASS | BLOCKED（缺样本审批与 RC1 文件） | **BLOCKED** |
| **Phase 1** | **E1** Engine v3.1 前端三层审计与异常交互 | `b097d00`, `dcb615e` | PASS | PASS（`63/63` 前端 + Vite 构建） | NOT VERIFIED（待真实 PDF 联调） | **BLOCKED** |
| **Phase 1** | **R1** MySQL Lease / Fencing / 429 / O(1) 归档 | `ad0ac9a`, `b7c7e90`, `7a0de53` | PASS | PASS（7 类竞争/429/取消实测） | NOT VERIFIED（待隔离 MySQL 8.0 压测） | **BLOCKED** |
| **Phase 1** | **L1** X-Request-ID / Outbox / AI 日志 / Legal Hold | `ad0ac9a`, `1858a08`, `7a0de53` | PASS | PASS（故障注入/重启恢复/四重清理） | NOT VERIFIED（待保留期审批 + Gate B） | **BLOCKED** |
| **Phase 2** | **U1** DESIGN.md 零违规文案与圆角治理 | `e0f1a43` | PASS | PASS（0 退役文案、0 越权大圆角） | PASS（静态+构建验证） | **PASS WITH LIMITATIONS** |
| **Phase 2** | **C1** Alembic 单链 `0003→0007` 与依赖收口 | `8acae5c` | PASS | PASS（单一 head `20261213_0007`） | BLOCKED（待独立 MySQL 实库升级） | **BLOCKED** |
| **Phase 2** | **T1** 93 端点 OpenAPI 契约与全链路门禁 | `7a0de53` | PASS | PASS（真实 HTTP E2E 贯通） | NOT VERIFIED（待浏览器 E2E） | **BLOCKED** |
| **跨平台** | **Windows 原生 Job Object 治理适配** | `8acae5c` | PASS | PASS（零测试桩原生 Win32 实测） | PASS（本机 Windows 原生验证） | **PASS**（独立模块，零触碰冻结文件） |
| **Phase 3** | **V1 / V2 / V3** 验收评测、联调与 4C/8G 工具链 | `6bca2a5` | PASS | PASS（合成数据工具自测 3/3） | NOT VERIFIED（待真实样本与目标机） | **NOT VERIFIED** |

---

## 二、待外部提供的最终发布审批与真实环境证据清单

1. **项目负责人**：提供与 `M0_BASELINE_INTEGRITY_MANIFEST.json` SHA-256 严格一致的 2 个权威 RC1 文件（`session.py` / `extract.py`）并批准按 `RC1_BASELINE_RECOVERY_PROPOSAL.md` 执行精确恢复。
2. **内网 DBA（Gate B）**：在公司内网执行 `docs/audit/m0_intranet_readonly_checks.sql`，回填 `GATE_B_EVIDENCE_AND_APPROVAL_PACKAGE.md`（`M0-A/B-BLK-01～05`），并审阅/执行离线生成的 `20261213_0003 → 20261213_0007` MySQL DDL。
3. **运维 / Linux 环境**：在 Linux 宿主机或启动 Docker Desktop 后执行前后端 `docker build`、无桩 `pytest backend/tests -rs --tb=line -q`、`scripts/intranet_v2_drill.py`、`scripts/target_v3_perf_acceptance.py` 及独立 MySQL 8.0+ `backend/scripts/r1_mysql_benchmark.py`。
4. **业务 / 安全 / 法务**：签批 `GATE_B_EVIDENCE_AND_APPROVAL_PACKAGE.md` 第三节全部 7 项审批单（权限矩阵 4 待定口径、`/sessions` 下线期、`ADMIN_ACCESS_TOKEN` 退役窗口、SSRF 白名单、AEAD 主密钥托管与轮换、保留期与 Legal Hold 角色、30–50 对脱敏 Pilot 样本授权）后执行 `scripts/pilot_v1_evaluator.py --real-authorized`。

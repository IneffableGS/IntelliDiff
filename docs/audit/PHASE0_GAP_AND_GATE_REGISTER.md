# CIVS Phase 0 缺口与门禁登记册（Gap & Gate Register）

> **更新时间**：2026-12-13｜**架构基准**：`docs/audit/CIVS_IMPROVEMENT_ROADMAP.md` (v2.1.1)
> **状态取值规范**：仅使用 `PASS` / `PASS WITH LIMITATIONS` / `BLOCKED` / `NOT VERIFIED`

| 编号 | M0-DEF / 阻塞 ID | Track | 代码修改与 Commit | 自动化测试 | 真实环境证据 | 人工审批 | 当前状态 | 关闭条件 |
|---|---|---|---|---|---|---|---|---|
| P0-1 | — | **D1** | `86b7f1d`（`final_verdict.py`、`ignore_rules.py`、四端统一） | 57 后端 + 59 前端 PASS（Windows stub） | 缺权威 RC1 + Linux 原生回归 | 已批阶段提交 | **PASS WITH LIMITATIONS** | 恢复权威 RC1 `session.py`/`extract.py` 并在 Linux 原生运行全量 `pytest` 通过 |
| P0-2 | M0-DEF-11, M0-DEF-12, AUD-SYS-P1-01 | **S1** | `efff2ed`, `915f25b`（86 端点 RBAC/SA/Cookie/CSRF/限流/防伪造/0005） | 7/7 S1 专项（含 86 端点×5 主体）+ 关联回归 PASS | 待内网联调与 `0005` 实库迁移 | 待签批 4 项待定口径与 3 项退役窗口 | **PASS WITH LIMITATIONS** | 完成安全审批项 #1~#3 + Gate B 放行 `20261213_0005` |
| P0-3 | M0-B 外部数据源风险 | **S2** | `bc187fb`, `e42f243`（AEAD/SSRF/4层上传/外部 MySQL 连接池与 Fail-Closed/Oracle 重试与脱敏） | 14/14 S2 专项 + 外部数据源单测 PASS | 待生产白名单/主密钥与内网实测 | 待审批项 #4、#5 及外部 MySQL 豁免或实测 | **PASS WITH LIMITATIONS** | 完成安全审批项 #4~#5 + 生产凭据迁移验证 |
| P0-4 | — | **E0** | `c04dd0d`, `b2d9107`（三层契约、`configHash`、SHA-256 证据外置、0003/0004） | 4/4 E0+D1 联合测试 + Alembic `--sql` PASS | 待 Gate B 放行 `0003/0004` 实库迁移 | 待 DBA 审阅离线 SQL | **PASS WITH LIMITATIONS** | Gate B 通过 + 隔离 MySQL 8.0 及生产受控执行 `0003/0004` |
| P0-5 | M0-DEF-01 | **O1** | `f4447ee`, `2f5fb1d`（非 root、Nginx 分层 900s/60s、Entrypoint 只读守卫、Pillow、S3 代理/TLS、`docker-compose` OCR=2000） | 6/6 O1 专项 + `docker compose config` PASS | 当前宿主机 Docker Desktop Daemon 未启动，未做 Linux Docker Build | 需合并 `docker-compose.yml` 既有 WIP | **PASS WITH LIMITATIONS** | 在已启动 Docker/Linux 环境完成前后端 `docker build` 与非 root 容器实测 |
| P0-6 | — | **P0-Prep** | `56e6fde`（`docs/pilot/` 授权审批单、PII 脱敏、分层抽样与双盲协议） | 文档完备性人工核验 PASS（零真实 PDF 入 Git） | 待内网真实样本授权与双盲标注执行 | 待审批项 #7 | **PASS WITH LIMITATIONS** | 业务与合规签批审批项 #7 并完成 30–50 对脱敏样本入库 |
| M0-A | M0-DEF-02～05, M0-A-BLK-01～05 | **M0-A / Gate B** | `m0_intranet_readonly_checks.sql` + `GATE_B_EVIDENCE_AND_APPROVAL_PACKAGE.md` | SQL 套件零写关键字扫描 PASS | **BLOCKED**（无法直连公司内网库） | 待 DBA 回传证据与变更授权 | **BLOCKED** | DBA 执行只读 SQL 并回传 M0-A-BLK-01~05 真实证据 |
| M0-B | M0-DEF-06～10, M0-B-BLK-01～05 | **M0-B / Gate B** | `m0_intranet_readonly_checks.sql` + 外部数据源离线加固 (`e42f243`) | SQL 套件 + S2 外部源单测 PASS | **BLOCKED**（无法直连外部 Oracle/MySQL） | 待 DBA 证据或外部 MySQL 书面豁免 | **BLOCKED** | DBA 回传 M0-B-BLK-01~05 真实证据（或签署外部 MySQL 豁免） |
| RC1 | 冻结基线漂移 | **Engine v3.1** | 只读全量排查 Git 对象与工作区，确认缺失权威制品 | Manifest 33 项复核 28/33（零新增漂移） | **BLOCKED**（缺 2 个权威 RC1 文件） | 需人工提供权威 RC1 文件并批准覆盖 | **BLOCKED** | 人工提供准确 SHA-256 的 `session.py` / `extract.py` 并批准恢复 |

> **Phase 0 总门禁判定**：由于 **Gate B（M0-A / M0-B 真实数据库证据）**、**权威 RC1 制品恢复 + Linux 全量原生测试**、**Docker Daemon 构建实测** 及 **7 项安全合规人工签批** 尚未完成，按红线要求**不得标记 `PHASE0_CLOSED`**，当前总状态为 **`PASS WITH LIMITATIONS（离线工程开发与测试已全部闭环，外部真实环境门禁 BLOCKED）`**。

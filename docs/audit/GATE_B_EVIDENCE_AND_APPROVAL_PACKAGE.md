# CIVS Gate B 数据库证据回收包与安全合规审批清单

> **生成日期**：2026-12-13｜**架构基准**：`docs/audit/CIVS_IMPROVEMENT_ROADMAP.md` (v2.1.1)
> **当前门禁**：`Gate B = BLOCKED / NOT VERIFIED`（离线环境未连接、未探测、未修改任何公司内网或生产数据库）

---

## 一、三类数据库严格边界与 DBA 只读核查材料

| 数据库类别 | 所属范围 | 是否纳入 CIVS Alembic 迁移 / Lease | 对应只读 SQL 套件 |
|---|---|---|---|
| **1. CIVS 自身远程 MySQL 运行库** | M0-A | **是**（仅限 Gate B 审批后由 DBA 执行离线 DDL） | `docs/audit/m0_intranet_readonly_checks.sql`（Section A） |
| **2. 外部 Oracle 业务数据库** | M0-B | **否**（严禁 DDL/DML，仅只读查询 `PUB_EMAIL_SEND`） | `docs/audit/m0_intranet_readonly_checks.sql`（Section B1） |
| **3. 外部 MySQL 业务数据源（可选）** | M0-B | **否**（严禁 DDL/DML；若不启用需签署下述书面豁免） | `docs/audit/m0_intranet_readonly_checks.sql`（Section B2） |

### M0-A-BLK-01～05 证据回收表（CIVS 远程 MySQL 运行库）

| 阻塞编号 | 需核查项 | DBA 脱敏回填结果 | 状态 |
|---|---|---|---|
| `M0-A-BLK-01` | MySQL 版本（需 `>= 8.0` InnoDB）、库名、默认字符集/排序规则 | `版本: ___ / 库名: ___ / charset: ___` | NOT VERIFIED |
| `M0-A-BLK-02` | `alembic_version` 与 `pp_schema_meta` 存在性及当前版本号 | `alembic_version: ___ / pp_schema_meta: ___` | NOT VERIFIED |
| `M0-A-BLK-03` | 全量表、列、索引、约束及 `verification_records` / `batch_jobs` 存量行数 | `表数: ___ / verification_records 行数: ___` | NOT VERIFIED |
| `M0-A-BLK-04` | `max_connections`、`max_user_connections`、当前活跃连接数 | `max_conn: ___ / max_user_conn: ___ / active: ___` | NOT VERIFIED |
| `M0-A-BLK-05` | 应用账号（仅 DML）与 DBA 账号（DDL）权限分离核验 | `app_user grants: ___ / dba_user grants: ___` | NOT VERIFIED |

### M0-B-BLK-01～05 证据回收表（外部 Oracle / MySQL 业务数据源）

| 阻塞编号 | 需核查项 | DBA 脱敏回填结果 | 状态 |
|---|---|---|---|
| `M0-B-BLK-01` | Oracle 服务端版本（判断 Thin 还是 19c Thick 客户端） | `Oracle 版本: ___ / 驱动模式: Thin/Thick` | NOT VERIFIED |
| `M0-B-BLK-02` | Oracle 应用账号只读权限与 `BUSINESS_NO` 索引存在性（执行计划无全表扫描） | `grants: ___ / index: ___` | NOT VERIFIED |
| `M0-B-BLK-03` | Oracle `PUB_EMAIL_SEND` 可靠单调排序列确认（替代不可靠 `ROWID`） | `排序列名: ___ / 非空与唯一性确认: ___` | NOT VERIFIED |
| `M0-B-BLK-04` | 外部 MySQL 业务数据源是否启用；若启用，拓扑隔离、独立只读账号与排序列 | `是否启用: 是/否（若否，见下方书面豁免）` | NOT VERIFIED |
| `M0-B-BLK-05` | 外部数据库网络连通、TLS/CA 策略、连接与查询超时实测 | `TLS: ___ / RTT: ___ms` | NOT VERIFIED |

### 外部 MySQL 业务数据源不启用书面豁免模板（可选）

> 若生产环境仅使用 `qingcloud_oracle` 模式且**不启用**外部 MySQL `pub_email_send` 数据源，请由业务与架构负责人签字确认：
> - 豁免声明：确认生产环境 `BATCH_PIPELINE_MODE=qingcloud_oracle`，`PUB_EMAIL_USE_APP_DB=false`，未配置外部 MySQL 业务库，豁免 `M0-B-BLK-04` 外部 MySQL 真实库核查（注：代码层连接池复用、超时与 Fail-Closed 已在 `e42f243` 完成离线加固）。
> - 签批人 / 角色 / 日期：`____________________`

---

## 二、Engine v3.1 RC1 权威制品人工提供清单

本地全量 Git 对象与工作区检索确认缺失以下 2 个权威 RC1 冻结文件（禁止自行拼接重建）：

| 文件路径 | 预期完整 SHA-256 | 当前工作区状态 | 获取要求 |
|---|---|---|---|
| `backend/app/services/pdf_compare/session.py` | `456c23a7cabeebeb845110c3fa6766f898713e79e49fcd99b41a284869e99026` | Git HEAD `4e1d289`（`6924ef2b720f`，缺 `telemetry_snapshot()`） | 从原始 Linux RC1 归档包提供精确原始文件 |
| `backend/app/services/pdf_compare/extract.py` | `451224de749cb3d75c02dac879eceb45b6aa0afe7dfbd51cd374352412ca772d` | 工作区 WIP（`148c6c50d7d9`，缺 2,283 B） | 从原始 Linux RC1 归档包提供精确原始文件（恢复前先备份既有 WIP） |

---

## 三、七项独立安全与合规审批清单

以下参数在未获人工签批前均保持 **Fail-Closed 保守默认**，禁止硬编码假设替代审批：

| 序号 | 审批项 | 当前保守默认值 | 待签批决策内容 | 责任人 |
|---|---|---|---|---|
| 1 | **API 权限矩阵最终签批**（`API_ROUTE_PERMISSION_MATRIX.md` 86 端点） | 4 项待定口径均已按最小权限保守默认 | 签批 4 项待定口径角色分配 | 业务负责人 + 安全 |
| 2 | **`POST /api/v1/sessions` 兼容期限及下线日期** | 受控兼容别名（同享限流、Cookie/CSRF 与审计） | 明确正式下线日期与调用方迁移窗口 | 产品 + 运维 |
| 3 | **`ADMIN_ACCESS_TOKEN` 退役与 Service Account 迁移窗口** | 通用绕过已废除；仅允许最小权限 SA（禁 `admin:*`） | 确认存量脚本切换 SA 的截止窗口 | 运维 + 安全 |
| 4 | **PDF 下载域名/IP 白名单与代理策略** | SSRF 不可覆盖硬黑名单 + 默认拒绝未授权主机 + 禁隐式代理 | 提供生产允许的下载域名/IP 白名单清单 | 网络安全 + 运维 |
| 5 | **SMTP AEAD 主密钥托管方式与轮换周期** | AES-256-GCM + `kid` 多密钥轮换就绪，未硬编码密钥 | 确认 KMS/环境变量托管方式与轮换周期（如 90/180 天） | 安全 + 运维 |
| 6 | **数据保留期限、Legal Hold 审批角色与审计存储等级** | 保留期可配置，不自动销毁受保护证据 | 明确保留天数、Legal Hold 解锁角色、审计日志归档等级 | 法务 / 合规 |
| 7 | **真实 PDF 样本授权、脱敏及双盲标注审批** | `docs/pilot/` 规范已就绪，零真实 PDF 入 Git | 签批 `PILOT-AUTH` 审批单并组织 30–50 对双盲标注 | 业务 + 合规 |

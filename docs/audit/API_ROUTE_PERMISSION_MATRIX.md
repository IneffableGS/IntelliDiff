# CIVS API 端点权限矩阵（Track S1 实施定稿版）

> **依据**：`docs/audit/CIVS_IMPROVEMENT_ROADMAP.md` (v2.1.1 / ADR-01) 与 `docs/audit/API_ROUTE_PERMISSION_MATRIX_DRAFT.md`
> **权威代码实现**：`backend/app/services/rbac_policy.py`（`ROUTE_POLICIES`） + `backend/app/services/rbac_middleware.py`（`RbacCsrfMiddleware`）

## 1. 安全基线原则

1. **默认拒绝（Default-Deny）**：除显式公开白名单外，全部 `/api/v1/*` 端点要求已认证主体（HTTP Cookie `civs_session` 或最小权限 `Service Account Bearer`）；未认证一律返回 `401 unauthenticated`，未登记路由或权限不足一律返回 `403 forbidden`。
2. **废除静态口令通用绕过**：`ADMIN_ACCESS_TOKEN` 不再提供管理员绕过能力；管理员操作必须使用 `admin` 角色登录会话。
3. **审计操作人防伪造**：`get_operator()` 在已认证请求下只信任经认证的主体身份（`request.state.actor_name`），完全忽略客户端 `X-Operator-Name` 伪造头。
4. **Cookie + CSRF 双提交**：浏览器会话使用 `HttpOnly; SameSite=Lax`（HTTPS 下追加 `Secure`）`civs_session` Cookie；前端不再将 Bearer Token 写入 `localStorage`；全部写操作（`POST/PUT/PATCH/DELETE`）在 Cookie 认证路径强制校验 `X-CSRF-Token == civs_csrf` 与同源 `Origin/Referer`。
5. **Service Account 最小权限**：独立 `service_accounts` 表（SHA-256 哈希存储，禁止 `admin:*` 通配符），仅允许显式授权的细粒度 Scope（`health:read` / `report:read` / `compare:run` / `batch:trigger` / `batch:notify` / `cleanup:run` / `audit:read`）。

## 2. 公开白名单（仅限 3 个端点）

| Method | Path | 说明 |
|---|---|---|
| `GET` | `/api/v1/health` | 存活探测（脱敏基础状态） |
| `POST` | `/api/v1/auth/login` | 用户名密码登录（受滑动窗口限流 `429` 保护） |
| `POST` | `/api/v1/sessions` | 历史兼容登录别名（受控兼容，正式下线窗口待人工审批） |

## 3. 四项待定口径的保守默认实现（Gate A 离线冻结）

| 待定项 | 路径 | 本轮保守默认值 | 说明 |
|---|---|---|---|
| 待定 1 | `GET /api/v1/workbench-settings` | `viewer / reviewer / admin` 分级脱敏 | `viewer/reviewer` 仅返回非敏感显示偏好（`focusFields`、`scheduleEnabled`、`llmAssist`），剥离 `alerts`（含 SMTP/收件人）；`admin` 返回完整脱敏配置 |
| 待定 2 | `GET /api/v1/audit-logs` | `admin` + `audit:read` SA | 保守默认仅限 `admin` 与具备 `audit:read` Scope 的审计 Service Account |
| 待定 3 | `GET /api/v1/roadmap` | `viewer / reviewer / admin` | 需登录查看；写操作（`POST/PATCH/DELETE`）仅限 `admin` |
| 待定 4 | `GET /api/v1/batch/jobs/{job_id}/email-attachments/summary`、`POST /api/v1/batch/jobs/{job_id}/email-notifications` | `admin`（通知额外支持 `batch:notify` SA） | 保守默认收紧为 `admin`，并修复 `batch.py:653` `AUD-SYS-P1-01` |

## 4. 端点精确计数与分组摘要（共 101 个去重 `/api/v1/*` 端点）

- **原始 M0 基线端点**：`79` 个
- **Track E0 新增证据分页端点**：`2` 个（`GET /api/v1/pdf-compare/tasks/{task_id}/raw-evidences`、`GET /api/v1/pdf-compare/tasks/{task_id}/evidence-relations`）
- **Track S1 新增身份治理端点**：`5` 个（`POST /api/v1/auth/users`、`POST /api/v1/auth/users/{username}/revoke-sessions`、`GET /api/v1/auth/service-accounts`、`POST /api/v1/auth/service-accounts`、`POST /api/v1/auth/service-accounts/{account_id}/revoke`）
- **Track L1 新增事件投递与治理端点**：`7` 个（`/api/v1/governance/outbox/*`、`/api/v1/governance/ai-observability/*`、`/api/v1/governance/legal-holds/*` 等）
- **Phase 1A 新增统一多格式对比平台端点**：`8` 个（`GET /api/v1/compare/capabilities`、`POST /api/v1/compare/detect`、`GET/POST /api/v1/compare/tasks`、`GET /api/v1/compare/tasks/{task_id}`、`GET /api/v1/compare/tasks/{task_id}/evidences`、`PATCH /api/v1/compare/tasks/{task_id}/diffs/{diff_id}`、`POST /api/v1/compare/tasks/{task_id}/cancel`）
- **当前总计**：`79 + 2 + 5 + 7 + 8 = 101` 个（`3` 个公开白名单 + `98` 个默认拒绝受保护路由，零未登记路由）

| 分组 | 端点数量 | 角色 / Scope 策略 |
|---|---|---|
| 公开白名单 | 3 | 匿名可访问（限流保护） |
| 认证与会话 | 3（原始）+ 5（S1 新增） | `/auth/me`, `/sessions/current` 需登录；`/auth/users*`, `/auth/service-accounts*` 仅 `admin` |
| 系统监控与存储清理 | 6 | `health` 公开；`system/status` 仅 `admin` + `health:read` SA；`system/cleanup-files` & `file-cleanups` 仅 `admin` + `cleanup:run` SA |
| 忽略规则 | 4 | `GET` 为 `viewer/reviewer/admin`；`POST/PATCH/DELETE` 仅 `admin` |
| 传统 PDF 比对与单任务 | 12（原始）+ 2（E0 新增） | 读类 `viewer/reviewer/admin` + `report:read`；`raw-evidences` 为 `reviewer/admin` + `report:read`；创建/取消/确认写类 `reviewer/admin` + `compare:run` |
| 统一多格式对比平台（Phase 1A） | 8 | `GET /capabilities`、`/tasks`、`/tasks/{id}` 为 `viewer/reviewer/admin` + `report:read`；`GET /tasks/{id}/evidences` 为 `reviewer/admin` + `report:read`；`POST /detect`、`/tasks`、`/cancel`、`PATCH /diffs/{diff_id}` 为 `reviewer/admin` + `compare:run`（Cookie 路径全部强制 CSRF 校验） |
| 批量任务与报告 | 22 | 读类 `viewer/reviewer/admin` + `report:read`；触发/续跑/重试/取消 `admin` + `batch:trigger`；邮件通知与附件摘要 `admin` + `batch:notify` |
| 复核记录与导出 | 9 | 读类 `viewer/reviewer/admin` + `report:read`；提交/更新/导出 `reviewer/admin`；恢复记录仅 `admin` |
| 证据图片与工作台配置 | 6 | 证据图片需登录；`workbench-settings` 读按角色脱敏，写与测试邮件仅 `admin` |
| 治理中心（Track L1） | 7 | Outbox / Legal Hold / AI 观测审计，按角色与最小权限 Scope 管控 |
| 审计日志、路线图、AI 兼容端点 | 14 | 审计日志 `admin` + `audit:read`；`POST /audit-logs` 为 `reviewer/admin`；路线图读需登录、写仅 `admin`；退役 AI 兼容端点需 `reviewer/admin` |

> 全量 101 个实际挂载端点（79 原始 + 2 E0 + 5 S1 + 7 L1 + 8 P1A）× 5 类主体（`anonymous` / `viewer` / `reviewer` / `admin` / `Service Account`）的自动化矩阵验证位于 `backend/tests/test_track_s1_rbac_and_sessions.py`。

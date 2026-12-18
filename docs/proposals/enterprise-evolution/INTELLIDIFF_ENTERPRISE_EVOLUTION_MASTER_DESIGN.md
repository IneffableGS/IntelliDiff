# IntelliDiff 企业级产品架构演进、信息架构重构与全系统能力规划总方案

> **文档状态**：权威设计交付物（含 Phase A 事实审查、Phase B 目标架构、Phase C 集中重构映射、Phase D P0–P3 分阶段能力详设）  
> **版本基线**：IntelliDiff `v3.1.0`（6 大引擎已实现；Phase 5 生产发布门禁独立管理，当前未通过）  
> **平台品牌**：瑞智核芯 • 智核比对（IntelliDiff）  
> **编制原则**：事实优先、零虚构能力、保护核心引擎零字节修改、目标架构一次性设计、现有功能集中重构、新增能力分阶段建设。

---

## 一、Phase A：全系统产品与技术能力事实审查

### 1.1 运行环境、代码基线与受保护核心核验

| 核验维度 | 真实核验结果 | 证据与说明 |
| --- | --- | --- |
| **工作区 Git 基线** | `[待核验 / 阻塞项]` 当前容器工作区不含 `.git` 目录（`git status` 返回 `not a git repository`） | 无法在容器内直接核对 `1bce595` 提交谱系与远程分支差异；须在宿主机 Git 仓库作为 Phase 5 独立门禁核验。 |
| **受保护核心资产指纹** | `[已锁定 · 零修改]` 共 **42 个受保护文件**（`backend/app/services/pdf_compare/**/*.py`、`backend/app/services/execution_governance.py`、`backend/tests/ground_truth/baseline/**/*`） | 聚合 SHA-256（排序路径+内容）：`87f161b57324c323c418c9d98f2773d00fb1c3968e7bb22cfeca4443eaa0b65b` |
| **后端测试基线（Phase 1–4 协议与引擎）** | `[通过]` `PYTHONPATH=backend python3 -m unittest backend/tests/test_compare_platform_protocol.py backend/tests/test_compare_engines_phase2_3.py backend/tests/test_multi_format_accuracy_and_security.py` | **43 tests in 0.662s, OK**（注：宿主机 `.venv` 全量 `pytest` 含 PyMuPDF/OCR 集成测试属于 Phase 5 门禁） |
| **前端单测基线** | `[通过]` `npm test`（重组后 **82 tests / 0 fail** 全通过，含 `navigationRegistry.test.ts` 与 `u1DesignGovernance.test.ts`） | 覆盖七域导航注册表、历史路由兼容、前端直达 URL RBAC 守卫、设计治理、PDF 辅助解析与动态光轨几何计算 |
| **后端 API 与数据表盘点** | 12 个路由模块共 **101 条** `/api/v1/*` 声明路由（全部登记在 `backend/app/services/rbac_policy.py` 默认拒绝白名单）；11 个 ORM 模型文件共 **19+ 张**数据表 | 包含 `compare_tasks`、`pdf_compare_tasks`、`verification_records`、`batch_jobs`、`batch_job_items`、`batch_findings`、`batch_events`、`ignore_rules`、`workbench_settings`、`audit_logs`、`ai_invocation_logs`、`notification_outbox`、`legal_holds`、`user_accounts`、`user_sessions`、`service_accounts`、`roadmap_entries` 等 |

### 1.2 全系统产品能力矩阵（真实状态盘点）

> 状态口径：`[已实现]` = 完整前后端闭环且可运行；`[部分实现]` = 核心路径可用但缺少独立治理面或跨任务视图；`[仅有底层能力]` = 后端已有接口或表但无独立前端控制台；`[待建设]` = 尚未开发；`[待现场验收]` = 需内网环境与授权样本核验。

| 功能模块 | 业务职责 | 当前页面 / 路由 / 源码位置 | 后端接口与数据来源 | 实现状态 | 权限要求 | 现存问题 | 目标能力域归属 | 处置建议 | 成本 / 风险 | 验收要求 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **统一新建对比** | 跨格式上传/粘贴/拖拽自动识别并分发至 6 大引擎 | `/compare/new` · `MultiFormatWorkbench.tsx` | `POST /api/v1/compare/detect`、`POST /api/v1/compare/tasks` · `compare_tasks` | `[已实现]` | `reviewer+` | 与 PDF 独立路由并行，入口关系需在导航中作为唯一主 CTA 强化 | 全局主操作 (`+ 新建对比`) | **保留并强化** | 低 / 低 | 自动识别 6 格式，viewer 角色不可见 CTA |
| **PDF 双版对比工作台** | 通用 PDF 与业务 PDF 文本/表格/印章/图形/视觉热力图比对 | `/`、`/compare/pdf` · `App.tsx` + `PdfVisualViewer.tsx` + `PdfDiffSidebar.tsx` | `POST /api/v1/pdf-compare/tasks`、`GET /api/v1/pdf-compare/tasks/{id}` · `pdf_compare_tasks` | `[已实现]` | `reviewer+`（viewer 可只读查看） | 默认工作台同时承担通用 PDF、保单与产品说明书三种策略入口 | `02 内容对比 / PDF 对比` | **保留默认入口**，剥离专用策略快捷入口至 `03 业务核验` | 低 / 低 | 受保护 PDF 引擎零字节改动，原有全链路不变 |
| **图片对比** | PNG/JPEG/BMP/TIFF/WebP 像素差异、SSIM 与缩放对照 | `/compare/image` · `ImageDiffViewer.tsx` | `/api/v1/compare/tasks` · `image_engine.py` | `[已实现]` | `reviewer+` | 40M 像素与 PNG IDAT 炸弹防护已落地 | `02 内容对比 / 图片对比` | **保留** | 低 / 低 | 路由与引擎无损 |
| **文本对比** | 纯文本/日志行内精细 diff、空白规范化、直接粘贴 | `/compare/text` · `TextDiffViewer.tsx` | `/api/v1/compare/tasks` · `text_engine.py` | `[已实现]` | `reviewer+` | 二进制伪装 Fail-Closed 已落地 | `02 内容对比 / 文本对比` | **保留** | 低 / 低 | 路由与引擎无损 |
| **结构化数据对比** | JSON/XML/YAML/CSV 语义树/主键表/公式注入风险对比 | `/compare/structured` · `StructuredDiffViewer.tsx` | `/api/v1/compare/tasks` · `json/xml/yaml/csv_engine.py` | `[已实现]` | `reviewer+` | XXE、YAML 别名炸弹、CSV 公式触发均已防护 | `02 内容对比 / 结构化数据` | **保留** | 低 / 低 | 路由与引擎无损 |
| **Markdown 对比** | 源码 + AST 结构 + `<iframe sandbox>` 渲染三层比对 | `/compare/markdown` · `MarkdownDiffViewer.tsx` | `/api/v1/compare/tasks` · `markdown_engine.py` | `[已实现]` | `reviewer+` | XSS 净化与沙箱预览已落地 | `02 内容对比 / Markdown 对比` | **保留** | 低 / 低 | 路由与引擎无损 |
| **代码对比** | 11+ 语言静态语法/AST/Token 对比与降级标记 | `/compare/code` · `CodeDiffViewer.tsx` | `/api/v1/compare/tasks` · `code_engine.py` | `[已实现]` | `reviewer+` | 静态分析零执行已落地 | `02 内容对比 / 代码对比` | **保留** | 低 / 低 | 路由与引擎无损 |
| **电子保单核验** | 电子保单 16 核心字段矩阵、确定性终验与 AI 辅助校验 | `/verify/policy` · `App.tsx` (`selectedDocumentType='policy_contract'`) | `/api/v1/pdf-compare/tasks` + `model_scene.review_matrix()` | `[已实现]`（真实样本验收 `[待现场验收]`） | `reviewer+` | 曾与 `批量核验` 同列于业务核验，职责混淆 | `03 业务核验 / 保单核验` | **保留并增加跳转批量任务快捷入口** | 低 / 低 | 锁定 `policy_contract` 策略，不改核心字段逻辑 |
| **产品说明书核验** | 产品说明书 10 核心字段校验、上下标/续表/跨页条款保护 | 当前仅通过工作台下拉框选择 `product_manual`，无独立导航入口 | `/api/v1/pdf-compare/tasks` (`documentType='product_manual'`) | `[部分实现]`（后端 10 核心字段完整，缺独立导航入口与专题汇总） | `reviewer+` | 用户难以直接发现产品说明书专项核验能力 | `03 业务核验 / 产品说明书核验` | **Phase C 提升为 `/verify/manual` 真实入口**（复用 `product_manual` 策略），P1 扩展专业视图 | 低 / 低 | 锁定 `product_manual`，自动隐藏 `metadata`/`page_geometry` |
| **统一任务管理与历史记录** | 多格式任务列表、筛选、状态查看、恢复与重跑 | `/tasks` & `/tasks/history` · `TaskCenterPanel.tsx` | `GET /api/v1/compare/tasks`、`GET /api/v1/compare/tasks/{id}` · `compare_tasks` | `[已实现]` | `viewer+` | 两个菜单渲染同一组件，造成导航冗余 | `04 任务中心 / 全部任务` | **合并收敛**：导航保留 `全部任务` (`/tasks`)，`/tasks/history` 兼容别名直达历史视图 | 低 / 低 | `/tasks` 与 `/tasks/history` 均可用且无重复菜单 |
| **批量核验任务** | 对象存储/本地目录批量扫描、配对、手动窗口、断点续跑、批次报告与邮件推送 | `/batch-jobs` · `BatchJobsPanel.tsx` | `/api/v1/batch/*` · `batch_jobs / batch_job_items / batch_findings / batch_events` | `[已实现]` | `viewer+`（触发/续跑需 `reviewer+`） | 误置于 `业务核验` 下，与任务中心割裂 | `04 任务中心 / 批量任务` (`/tasks/batch`) | **迁移归位**至 `任务中心`，保留 `/batch-jobs` 完全兼容 | 低 / 低 | 新旧路由双通，批次详情/续跑/报告不变 |
| **定时调度管理** | 批量定时开关、起始时间、执行间隔、下次执行时间预览 | 深埋在 `WorkbenchSettingsPanel.tsx` 的 `batch` 标签内 | `GET/PUT /api/v1/workbench-settings` (`batchSchedule`) | `[部分实现]`（单全局计划已实现，多规则 Cron/日历待 P1） | `admin` | 用户在任务中心找不到调度配置 | `04 任务中心 / 调度管理` (`/tasks/schedules`) | **Phase C 路由化复用真实配置表单**，P1 扩展多任务调度模型 | 低 / 低 | 仅 `admin` 可见与访问，读写同一真实后端接口 |
| **质量分析** | 双轨验收 KPI、时间趋势、高频差异字段与风险分布下钻 | 折叠嵌入 `VerificationRecordsPanel.tsx` 顶部（`/analytics` 别名） | `GET /api/v1/analytics/overview` | `[部分实现]`（依赖 `verification_records`，缺全格式任务聚合） | `viewer+` | 混在验收台账顶部，口径与任务执行混叠 | `06 质量与证据 / 质量分析` (`/quality/analytics`) | **Phase C 拆出独立入口**并兼容 `/analytics`，P1 扩展多格式质量分析与真实准确率抽检口径 | 低 / 低 | 展开分析视图并保留下钻联动 |
| **验收台账** | 核验记录归档、多轮次对比、去重口径、软删除/回收站 | `/verification-records` · `VerificationRecordsPanel.tsx` | `/api/v1/verification-records/*` · `verification_records` | `[已实现]` | `viewer+`（写操作 `reviewer+`） | 此前误归属 `任务中心`，与任务执行概念混淆 | `06 质量与证据 / 验收台账` | **迁移归位**至 `质量与证据` | 低 / 低 | 原路径 `/verification-records` 零破坏 |
| **报告中心（归档证据报告）** | 多记录 HTML 证据报告预览、ZIP/HTML/Markdown 导出 | `/report-preview` · `ArchivedEvidenceReportPreview.tsx` | `/api/v1/verification-records/export`、`POST /api/v1/batch/jobs/{id}/report` | `[部分实现]`（支持多记录预览导出，缺历史报告目录与模板管理） | `viewer+` | 此前命名为 `证据报告预览` 挂在任务中心 | `06 质量与证据 / 报告中心` (`/reports`) | **迁移归位**并兼容 `/report-preview`，P2 升级报告目录与签章导出 | 低 / 低 | `/reports` 与 `/report-preview` 均可正常预览 |
| **证据与归档溯源** | 归档源文件、差异截图固化、法务保留（Legal Hold）与 TTL 清理 | `/contracts` 别名切至 `VerificationRecordsPanel` 的 `files` 视图 | `/api/v1/verification-records` + `/api/v1/governance/legal-holds` | `[部分实现]`（归档文件视图已实现，Legal Hold 仅后端 API） | `viewer+`（Legal Hold 需 `admin`） | 仅有隐藏别名 `/contracts`，缺少清晰导航入口 | `06 质量与证据 / 证据与归档` (`/evidence`) | **Phase C 提升为独立入口**并兼容 `/contracts`，P2 补齐 Legal Hold UI 与证据包校验 | 低 / 低 | `/evidence` 与 `/contracts` 均进入归档文件溯源视图 |
| **核验规则（关注字段 + 白名单）** | 16 核心关注字段勾选 + 字段/坐标区域忽略白名单管理 | `WorkbenchSettingsPanel.tsx` (`fields` + `whitelist` 标签) | `GET/PUT /api/v1/workbench-settings` + `/api/v1/ignore-rules` | `[部分实现]`（单全局配置，缺版本化规则集与适用范围） | `admin`（快捷豁免 `reviewer+`） | 深藏在系统设置内，无独立路由 | `07 系统管理 / 核验规则` (`/settings/rules`) | **Phase C 路由化复用**，P1 建设版本化核验规则中心 | 低 / 低 | 仅 `admin` 可访问，真实 CRUD 生效 |
| **数据源管理** | 新/旧平台 S3/OBS 对象存储、本地目录与 Oracle 连接检测 | `WorkbenchSettingsPanel.tsx` (`batch` 标签) + `BatchJobsPanel` 连接探测 | `GET/PUT /api/v1/workbench-settings` + `POST /api/v1/batch/connections/check` | `[部分实现]`（单套环境配置，缺多数据源注册与密钥轮换） | `admin` | 与调度参数混在一起，凭证脱敏需持续保障 | `07 系统管理 / 数据源管理` (`/settings/datasources`) | **Phase C 路由化复用**，P1 升级多数据源注册中心 | 低 / 低 | 绝不回显明文密钥，真实连接探活 |
| **告警与通知** | SMTP 配置、收件人白名单、配对等待阈值、批量源 JSON 附件策略、测试邮件 | `WorkbenchSettingsPanel.tsx` (`alerts` 标签) | `GET/PUT /api/v1/workbench-settings` + `POST /api/v1/workbench-settings/email-tests` + `/api/v1/governance/outbox` | `[部分实现]`（邮件与发件箱底层已实现，Webhook/站内通知待扩展） | `admin` | 隐藏在系统设置内部，缺少独立路由 | `07 系统管理 / 告警与通知` (`/settings/alerts`) | **Phase C 路由化复用** | 低 / 低 | 保持 `attachSourceJson` 默认关闭与发前核验不变量 |
| **操作审计** | 归档、删除、恢复、跑批、规则变更、设置修改、登录等全量审计追溯 | 此前仅有 `AuditLogsModal.tsx` 弹窗，无独立页面路由 | `GET /api/v1/audit-logs` · `audit_logs` | `[部分实现]`（后端完整，前端缺独立管理页） | `admin` | 只能从弹窗打开，不便大屏检索与审计导出 | `07 系统管理 / 操作审计` (`/settings/audit`) | **Phase C 提取共享组件**同时支撑 `/settings/audit` 页面与原快捷弹窗 | 低 / 低 | 仅 `admin` 访问，复用真实 `/api/v1/audit-logs` |
| **系统诊断** | 6 大活跃引擎探针、能力契约、AI 模型连通性探测（401 A/B 诊断）与 AI 调用记录 | `WorkbenchSettingsPanel.tsx` (`diagnostics` 标签) + `SystemDiagnosticsSection.tsx` | `GET /api/v1/compare/capabilities`、`POST /api/v1/governance/ai-probe`、`GET /api/v1/governance/ai-logs` | `[已实现]` | `admin` | 嵌套在系统设置标签页末位 | `07 系统管理 / 系统诊断` (`/settings/diagnostics`) | **Phase C 提升为独立路由入口** | 低 / 低 | 真实后端诊断，零虚构状态 |
| **系统设置（通用与 AI 辅助）** | AI 矩阵终验开关、超时/批量上限与全部配置总览 | `/settings` · `WorkbenchSettingsPanel.tsx` | `GET/PUT /api/v1/workbench-settings` | `[已实现]` | `admin` | 承担过多异构子域导致单页过长 | `07 系统管理 / 系统设置` (`/settings`) | **收敛并支持子路由联动** | 低 / 低 | `/settings` 保持向后兼容，支持按子路由聚焦 |
| **帮助与文档（4 项）** | 使用指南、实施指南（方法论）、更新日志、关于系统 | `/help/guide`、`/guides`、`/roadmap`、`/help/about` | `/api/v1/roadmap`（更新日志）+ 静态/能力接口 | `[已实现]` | `viewer+` | `实施指南` 曾脱离侧边栏；帮助区未默认折叠占用首屏空间 | 侧边栏底部 `帮助与文档`（默认折叠） | **统一收口到底部默认折叠组**，恢复 `实施指南` | 低 / 低 | 4 项路由全通，默认折叠减少主区噪音 |
| **工作总览** | 跨模块工作态势、待复核/待配对/异常待办、近期质量与健康摘要 | 尚无 | 缺统一聚合接口 | `[待建设]` | `viewer+` | 缺聚合视角；不得在无真实聚合数据时冒充首页 | `01 工作总览` (`/overview`) | **Phase D (P1) 详设，当前特性开关关闭** | 中 / 中 | 具备真实聚合接口后开放，再评估替代 `/` |
| **差异复核闭环（待复核/复核记录/异常与风险）** | 跨任务待复核队列、人工认领/分配、复审闭环、误报反馈与风险处置 | 仅单任务内存在 `PATCH /api/v1/compare/tasks/{id}/diffs/{diff_id}` | 缺跨任务复核队列与工单状态表 | `[仅有底层能力]`（仅单任务级 diff review） | `reviewer+` | 批量与手工发现的差异缺少统一处置工作台 | `05 差异复核` (`/review/*`) | **Phase D (P0 最高优先级) 详设，当前特性开关关闭** | 高 / 中 | P0 落地后开放，严格执行四维状态解耦 |
| **对比模板中心** | 多格式对比参数、忽略规则、主键列与容差组合的后端共享模板 | 仅浏览器 `localStorage` 预设（`compareWorkbenchPrefs.ts`） | 缺后端持久化 CRUD 与团队共享 | `[待建设]` | `admin`（使用 `reviewer+`） | 仅本地保存无法团队复用与审计 | `07 系统管理 / 对比模板` (`/settings/templates`) | **Phase D (P1) 详设，特性开关关闭** | 中 / 低 | 禁止用 localStorage 伪装全局管理页 |
| **用户与权限管理** | 用户账号列表、角色调整、会话吊销、服务账号密钥治理 | 无前端管理页 | 已有 `POST /api/v1/auth/users`、`/sessions/revoke`、`/service-accounts` | `[仅有底层能力]` | `admin` | 缺用户列表查询/禁用/改角色完整闭环 UI | `07 系统管理 / 用户与权限` (`/settings/users`) | **Phase D (P1) 详设，特性开关关闭** | 中 / 高 | 需补齐安全审计与防自锁保护后再开放 |
| **保险条款 / 通用业务核验 / Office 对比** | 保险条款专项校验、通用业务规则核验、Word/Excel/PPTX 对比 | 尚无 | 尚无 | `[待建设]` | `reviewer+` | 需遵循纯静态/无宏执行安全边界 | `03 业务核验` / `02 内容对比` | **Phase D (P2) 详设，特性开关关闭** | 高 / 中 | 按格式安全门禁逐一接入 |
| **跨格式对比 / 异构语义对齐 / 多模态核验** | PDF ↔ Word / HTML / XML / 扫描件跨模态内容一致性核验 | 尚无（仅 PDF+XML 三方核验局部能力） | 尚无统一跨格式 IR | `[待建设]` | `reviewer+` | 需跨格式结构对齐与置信度诚实机制 | `02 内容对比 / 跨格式内容对比` | **Phase D (P3) 详设，特性开关关闭** | 极高 / 高 | 必须继承 Fail-Closed 与覆盖诚实契约 |
| **Phase 5 生产发布门禁** | 宿主机 `.venv` 全量 pytest、Git 谱系核验、离线包构建、4C/8G/30s 内网实测 | `docs/INTRANET_ACCEPTANCE_1.0.0.md` | 真实内网环境与授权样本 | `[待现场验收]` | 运维 / 验收 | 不可被前端重构或单测通过替代 | 独立发布门禁 | **独立阻塞管理，不混入 Phase C 结论** | — | 全部实测证据留存 Git 外后方可放行 |

### 1.3 文档漂移核查结果

1. **`ARCHITECTURE.md` 内部前后矛盾**：第 1–7 节仍保留旧版 `084e0c8` 快照描述（"15 个文件"、"12 张表"、"仅注册 pdf"、"PDF 内部对象尚未实现"），与文档顶部摘要及第 8–10 节（33 个 PDF 模块、19+ 张表、6 大引擎）直接冲突。需在 Phase E 统一校准。
2. **`PRODUCT.md` 与 `README.md` 导航描述滞后**：仍记载旧 5 组菜单结构（`任务中心` 混含 `验收台账`，`业务核验` 混含 `批量核验`）。需与 Phase C 重构后的真实导航同步。
3. **`DESIGN.md` 业务侧边栏视觉规则冲突**：此前为侧边栏定义了 `.wb-sidebar-landscape` 底图山水与持续漂移雾气动画；本次企业级规范明确要求「不将登录页面的大面积山水装饰、复杂折射及持续背景动画无差别引入业务工作台」，需同步移除并更新 `DESIGN.md`。

---

## 二、Phase B：目标产品架构与信息架构蓝图

### 2.1 完整目标导航树（七大能力域 + 全局 CTA + 底部帮助域）

```text
[全局主操作] ＋ 新建对比 (/compare/new)  [已实现 · reviewer+]
├── 01 工作总览 (/overview)                         [P1 规划 · 特性开关关闭]
├── 02 内容对比 (compare)                           [已实现 · 默认展开]
│   ├── PDF 对比 (/, /compare/pdf)                  [已实现]
│   ├── 图片对比 (/compare/image)                   [已实现]
│   ├── 文本对比 (/compare/text)                    [已实现]
│   ├── 结构化数据 (/compare/structured)            [已实现]
│   ├── Markdown 对比 (/compare/markdown)           [已实现]
│   ├── 代码对比 (/compare/code)                    [已实现]
│   ├── Office 文档对比 (/compare/office)           [P2 规划 · 关闭]
│   └── 跨格式内容对比 (/compare/cross-format)      [P3 规划 · 关闭]
├── 03 业务核验 (verify)                            [已实现]
│   ├── 保单核验 (/verify/policy)                   [已实现]
│   ├── 产品说明书核验 (/verify/manual)             [已实现 · Phase C 新增独立入口]
│   ├── 保险条款核验 (/verify/clauses)              [P2 规划 · 关闭]
│   └── 通用业务核验 (/verify/general)              [P2 规划 · 关闭]
├── 04 任务中心 (tasks)                             [已实现]
│   ├── 全部任务 (/tasks · 兼容 /tasks/history)     [已实现 · 合并原任务管理+历史记录]
│   ├── 批量任务 (/tasks/batch · 兼容 /batch-jobs)  [已实现 · 从业务核验迁入]
│   └── 调度管理 (/tasks/schedules)                 [已实现 · admin · 路由化复用真实配置]
├── 05 差异复核 (review)                            [P0 规划 · 特性开关关闭]
│   ├── 待复核 (/review/queue)                      [P0 规划 · 关闭]
│   ├── 复核记录 (/review/history)                  [P0 规划 · 关闭]
│   └── 异常与风险 (/review/exceptions)             [P0 规划 · 关闭]
├── 06 质量与证据 (quality)                         [已实现]
│   ├── 质量分析 (/quality/analytics · 兼容 /analytics) [已实现]
│   ├── 验收台账 (/verification-records)            [已实现 · 从任务中心迁入]
│   ├── 报告中心 (/reports · 兼容 /report-preview)  [已实现 · 从任务中心迁入]
│   └── 证据与归档 (/evidence · 兼容 /contracts)    [已实现 · 独立路由入口]
├── 07 系统管理 (system · admin)                    [已实现]
│   ├── 核验规则 (/settings/rules)                  [已实现 · 关注字段+白名单]
│   ├── 对比模板 (/settings/templates)              [P1 规划 · 关闭]
│   ├── 数据源管理 (/settings/datasources)          [已实现 · 对象存储/本地/连接探活]
│   ├── 告警与通知 (/settings/alerts)               [已实现 · SMTP/收件人/附件策略]
│   ├── 操作审计 (/settings/audit)                  [已实现 · 独立页面复用 audit_logs]
│   ├── 用户与权限 (/settings/users)                [P1 规划 · 关闭]
│   ├── 系统诊断 (/settings/diagnostics)            [已实现 · 引擎契约+AI 探针]
│   └── 系统设置 (/settings)                        [已实现 · AI 辅助与全局总览]
└── [底部辅助 · 默认折叠] 帮助与文档 (help)          [已实现]
    ├── 使用指南 (/help/guide)                      [已实现]
    ├── 实施指南 (/guides)                          [已实现 · 恢复导航入口]
    ├── 更新日志 (/roadmap)                         [已实现]
    └── 关于系统 (/help/about)                      [已实现]
```

### 2.2 旧→新路由与菜单迁移映射表

| 旧路由 / 菜单位置 | 新规范路由 / 所属域 | 兼容策略 | 说明 |
| --- | --- | --- | --- |
| `/` (`内容对比 / PDF 对比`) | `/` (`内容对比 / PDF 对比`) | 保持默认登录首页 | 零破坏 |
| `/verify/policy` (`业务核验 / 保单核验`) | `/verify/policy` (`业务核验 / 保单核验`) | 保持不变 | 补充跳转 `批量任务` 快捷按钮 |
| 无独立入口（下拉选择 `product_manual`） | `/verify/manual` (`业务核验 / 产品说明书核验`) | 新增规范路由 | 直接锁定 `product_manual` 10 核心字段策略 |
| `/batch-jobs` (`业务核验 / 批量核验`) | `/tasks/batch` (`任务中心 / 批量任务`) | `/batch-jobs` 永久兼容映射 | 批量跑批归位任务执行域 |
| `/tasks` + `/tasks/history`（双菜单） | `/tasks` (`任务中心 / 全部任务`) | `/tasks/history` 兼容直达历史视图 | 消除重复菜单，收口为统一任务中心 |
| `/settings` 内部 `batch` 标签 | `/tasks/schedules` (`任务中心 / 调度管理`) | `/settings` 仍保留总览入口 | 调度能力回归任务中心（仅 `admin`） |
| `/analytics`（隐藏别名） | `/quality/analytics` (`质量与证据 / 质量分析`) | `/analytics` 永久兼容映射 | 自动展开双轨质量分析区 |
| `/verification-records` (`任务中心 / 验收台账`) | `/verification-records` (`质量与证据 / 验收台账`) | 原路径保持 | 归位质量与证据域 |
| `/report-preview` (`任务中心 / 证据报告预览`) | `/reports` (`质量与证据 / 报告中心`) | `/report-preview` 永久兼容映射 | 统一归档证据报告预览与导出 |
| `/contracts`（隐藏别名） | `/evidence` (`质量与证据 / 证据与归档`) | `/contracts` 永久兼容映射 | 直达归档文件与证据溯源视图 |
| `/settings`（全量折叠单页） | `/settings/rules`、`/settings/datasources`、`/settings/alerts`、`/settings/audit`、`/settings/diagnostics`、`/settings` | `/settings` 保持总览兼容 | 按治理职责拆分独立路由，共用同一后端配置 |
| 弹窗 `AuditLogsModal` | `/settings/audit` (`系统管理 / 操作审计`) | 保留弹窗快捷触发 + 新增独立页面 | 复用同一 `AuditLogsView` 零重复 |
| `/guides`（脱离侧边栏） | `/guides` (`帮助与文档 / 实施指南`) | 恢复至底部折叠帮助区 | 完整补齐 4 项帮助文档 |

### 2.3 端到端企业级业务闭环与四维状态解耦模型

```text
[02 内容对比 / 03 业务核验 / 04 批量任务]
        │  产生 CompareTask / PdfCompareTask / BatchJobItem
        ▼  状态轴 1：Task Execution (QUEUED → RUNNING → COMPLETED / PARTIAL / FAILED / TIMEOUT)
        ▼  状态轴 2：Document Pairing (MATCHED / WAITING_OLD / WAITING_NEW / AMBIGUOUS / UNMATCHED)
        ▼  状态轴 3：Automated Verdict (PASS / DIFFERENCES_FOUND / REVIEW_REQUIRED / INCOMPLETE / ERROR)
[05 差异复核 (P0)]  ← 仅针对 DIFFERENCES_FOUND / REVIEW_REQUIRED / INCOMPLETE / 异常配对入队
        │  产生 ReviewCase + ReviewDecision（含误报/豁免/确认缺陷/升级）
        ▼  状态轴 4：Human Review (PENDING_REVIEW → IN_REVIEW → CONFIRMED_DIFF / ACCEPTED_EXCEPTION / FALSE_POSITIVE / ESCALATED → CLOSED)
[06 质量与证据]
        ├── 验收台账（终态归档记录 + 多轮次回归）
        ├── 质量分析（严格区分“文档一致率”与“人工复核抽检误报率”）
        ├── 报告中心（可追溯 HTML / ZIP / Markdown 证据包）
        └── 证据与归档（原始文件快照 + 坐标截图 + Legal Hold + TTL）
        │  反哺规则优化与误报收敛
        ▼
[07 系统管理]  核验规则（白名单/核心字段） · 对比模板 · 数据源 · 告警 · 审计 · 用户权限 · 诊断
```

### 2.4 诚实指标口径规范

| 指标类别 | 指标名称 | 权威计算口径 | 严禁混淆项 |
| --- | --- | --- | --- |
| **文档一致性指标** | 业务文档一致率 | `PASS 记录数 / 已完成有效覆盖比对数` | 严禁表述为“模型/算法准确率” |
| **覆盖完整性指标** | Fail-Closed 未覆盖率 | `含 uninspectedRegions 或 INCOMPLETE/REVIEW_REQUIRED 任务占比` | 严禁将 `INCOMPLETE` 计入 `PASS` |
| **人工复核效率指标** | 待复核积压量 / 平均处置时长 | 基于 P0 `review_cases` 的 `created_at → closed_at` 计算 | 严禁将自动化完成时间冒充人工复核耗时 |
| **算法质量指标（P0/P1 后置）** | 人工抽检误报率 / 确认缺陷率 | 基于闭环复核标记 `FALSE_POSITIVE / (CONFIRMED_DIFF + FALSE_POSITIVE)` 或独立盲测标注集 | 无标注或复核样本时必须显示“样本不足/未标定” |

---

## 三、Phase D：新增能力分阶段产品与技术详细设计（P0–P3）

> 以下设计严格面向后续按阶段审批实施；Phase C **不提前写未批准的后端表与空壳页面**。每项均完整覆盖 12 项设计维度。

### 3.1 P0 阶段：差异复核闭环（最高优先级 · 解决“发现差异后无人闭环处置”核心痛点）

#### D1. `05 差异复核`（`待复核 /review/queue`、`复核记录 /review/history`、`异常与风险 /review/exceptions`）

1. **业务背景与价值**：当前手工比对与批量跑批已能精准输出差异证据（`DifferenceEvidence` / `BatchFinding` / `UnifiedDiffItem`），但复核动作分散在单个任务或单个台账记录中，缺少跨任务的待办队列、责任指派、复审流转与误报回流机制。
2. **用户角色与权限**：`viewer`（只读看复核记录与统计）、`reviewer`（认领、初审裁定、提交快捷豁免建议、导出单案证据）、`admin`（强制改派、二级复审批准、高危阻断解锁、SLA 策略配置）。
3. **信息架构与页面交互**：
   - `待复核`：左侧队列筛选条（来源：手工/批量；格式家族；严重等级 `CRITICAL/HIGH/MEDIUM/LOW`；指派人：我的待办/未认领/全部；超时 SLA 标记）+ 主工作表（文档标识、来源任务、自动裁定、覆盖状态、关键差异摘要、进入队列时长）+ 右侧直通原生查看器（PDF 双栏坐标高亮 / 多格式 UnifiedDiffInspector）进行逐条裁定。
   - `复核记录`：已结案复核历史，支持按复核人、终审结论、误报原因分类检索，一键回溯原对比快照与变更前后审计轨迹。
   - `异常与风险`：集中收纳 `INCOMPLETE`（解析错误/CMap 乱码/OCR 全低置信/受限载荷 Fail-Closed）、`TIMEOUT/FAILED` 任务与批量配对失败（`WAITING_OLD/AMBIGUOUS/UNMATCHED`）项，支持一键重试、人工补传配对或转交运维。
4. **核心流程与状态机**：
   - 触发入队：`Automated Verdict ∈ {DIFFERENCES_FOUND, REVIEW_REQUIRED, INCOMPLETE}` 或 `Task Execution ∈ {FAILED, TIMEOUT}` 或 `Pairing ≠ MATCHED` 时由服务端事务幂等生成 `review_cases`。
   - 状态迁移：`PENDING_REVIEW → IN_REVIEW`（认领）→ `{CONFIRMED_DIFF | ACCEPTED_EXCEPTION | FALSE_POSITIVE | ESCALATED}`；若命中高危核心字段（如保额、证件号、保单号）且操作者选择 `ACCEPTED_EXCEPTION / FALSE_POSITIVE`，强制进入 `PENDING_SECOND_REVIEW`（双人四眼复核）后方可 `CLOSED`。
5. **数据模型与字段设计**：
   - `review_cases`：`id` (PK), `source_type` (`COMPARE_TASK | PDF_TASK | BATCH_ITEM`), `source_task_id`, `format_family`, `document_key`, `auto_verdict`, `coverage_status`, `risk_tier`, `review_status`, `assignee_id`, `sla_due_at`, `created_at`, `closed_at`, `version`（乐观锁）。
   - `review_decisions`：`id` (PK), `case_id` (FK), `diff_id` (可空，支持整案或逐条), `actor_id`, `stage` (`PRIMARY | SECONDARY`), `decision` (`CONFIRMED_DIFF | ACCEPTED_EXCEPTION | FALSE_POSITIVE | ESCALATED | REOPEN`), `reason_code`, `comment`, `linked_ignore_rule_id`, `created_at`（不可变追加表）。
6. **后端接口设计**：
   - `GET /api/v1/review/cases`（分页/筛选/SLA 排序）
   - `POST /api/v1/review/cases/{id}/claim`、`POST /api/v1/review/cases/{id}/assign`（admin）
   - `POST /api/v1/review/cases/{id}/decisions`（写入不可变裁定 + 事务更新状态 + 可选生成 `verification_records` 归档）
   - `GET /api/v1/review/exceptions`（统一聚合未覆盖、运行异常与配对异常）
7. **前端组件与状态流**：新增 `src/features/review/`（`ReviewQueuePanel.tsx`、`ReviewHistoryPanel.tsx`、`ExceptionsRiskPanel.tsx`、`ReviewActionDrawer.tsx`），复核详情抽屉直接复用现有 `PdfVisualViewer` 与 `UnifiedDiffInspector`，零复制渲染引擎。
8. **依赖与复用关系**：100% 复用 `compare_tasks`、`pdf_compare_tasks`、`batch_job_items`、`ignore_rules`、`audit_logs`，只读引用 PDF 引擎输出，零入侵受保护目录。
9. **安全、权限、审计与 Fail-Closed 规则**：所有裁定强制校验 CSRF + 角色权限 + 乐观锁 `version`；`INCOMPLETE` 案件禁止标记 `PASS` 或 `FALSE_POSITIVE`（仅允许 `RETRY / MANUAL_OVERRIDE_WITH_EVIDENCE` 且必须写明证据与触发二级审批）；每次决策同步落 `audit_logs`。
10. **性能与资源预算**：队列查询必须覆盖复合索引 `(review_status, risk_tier, sla_due_at)`，单页查询 P95 < 150ms；10 万条案件下分页稳定。
11. **分阶段落地计划与里程碑**：P0.1 建表与迁移 + 入队钩子 → P0.2 队列/复核 API + 并发单测 → P0.3 前端三页落地 + 开启 `navigationRegistry` 中 `review` 域开关 → P0.4 端到端复核闭环验收。
12. **风险与回滚**：若批量单次产生数万条差异导致队列膨胀，采用**按任务/文档聚合为单条 `review_case`**（而非按单条 diff 建案）控制行规模；特性开关可一键关闭前端入口并保留底层数据。

---

### 3.2 P1 阶段：企业级运营治理与工作台深化

#### D2. `01 工作总览`（`/overview`）
- **业务价值**：为核验员与管理员提供统一晨会/日常态势视图，一眼看清待复核、待配对、异常任务与系统健康，而不复制质量分析深钻图表。
- **角色权限**：`viewer+`（按角色动态裁剪卡片：管理员可见系统健康与调度预警，复核员突出“我的待复核”与最近任务）。
- **核心模块**：① 4 格精密切割玻璃态势条（今日任务数 / 待复核数 / 待配对与异常数 / 最近 7 日业务一致率）② 我的待办列表（来自 P0 `review_cases` + 运行中任务）③ 快捷发起区（新建对比 / 保单核验 / 产品说明书核验 / 批量任务）④ 系统健康摘要（复用真实 `/api/v1/compare/capabilities` 与调度心跳）。
- **接口与性能**：`GET /api/v1/overview/summary`（单聚合只读查询，带 10s 内存短缓存或物化计数，P95 < 200ms）。
- **入口迁移策略**：待 P0 复核队列与 `overview/summary` 真实接口均验收通过后，再通过独立 ADR 评估是否将默认登录首页由 `/` 迁移至 `/overview`。

#### D3. `07 系统管理 / 核验规则`（升级版 · `/settings/rules`）
- **演进目标**：在 Phase C 已路由化的「关注字段 + 忽略白名单」基础上，演进为支持**版本化规则集（RuleSet）**的治理中心：按业务线/文档类型（电子保单 / 产品说明书 / 通用文档 / CSV 主键）绑定规则，支持草稿 → 试运行影响评估（Dry-Run 统计历史命中率）→ 发布生效 → 一键回滚。
- **数据模型**：`verification_rule_sets`、`verification_rule_versions`（JSON 不可变快照 + SHA-256 摘要），每次对比任务记录 `rule_set_version_id` 实现绝对可复现。
- **安全与 Fail-Closed**：高危核心字段（保单号、证件号、保额）白名单豁免需 `admin` 显式授权与有效期 `expires_at`，到期自动失效，严禁永久静默屏蔽。

#### D4. `07 系统管理 / 对比模板`（`/settings/templates`）
- **演进目标**：将当前仅存浏览器 `localStorage` 的预设（`compareWorkbenchPrefs.ts`）升级为后端持久化、可跨团队共享的对比模板（覆盖 PDF 策略、文本空白/换行选项、CSV 主键列与分隔符、JSON 忽略路径、图片容差阈值、代码注释开关）。
- **数据模型**：`compare_templates`（`id`, `name`, `format_family`, `scope: PERSONAL | TEAM | GLOBAL`, `options_json`, `owner_id`, `is_default`, `updated_at`）。
- **接口与权限**：`GET/POST/PATCH/DELETE /api/v1/compare/templates`；`reviewer` 管理个人模板，`admin` 管理全局默认模板。

#### D5. `06 质量与证据 / 质量分析`（深化版 · `/quality/analytics`）
- **演进目标**：在 Phase C 已拆分的双轨验收分析基础上，扩展至**全 6 大格式任务维度的质量趋势** + **基于 P0 复核闭环的误报率/高频误报规则看板** + **业务口径与算法口径双面板物理隔离**，支持按日期、文档类型、引擎、来源导出 CSV/Excel 分析明细。

#### D6. `04 任务中心 / 调度管理`（深化版 · `/tasks/schedules`）
- **演进目标**：从当前单全局定时配置演进为**多调度计划（`batch_schedules`）**，支持多个数据源/目录/业务线独立 Cron 或间隔调度、节假日静默窗、失败重试退避、并发槽位配额与单计划启停历史。

#### D7. `07 系统管理 / 数据源管理`（深化版 · `/settings/datasources`）
- **演进目标**：升级为多数据源注册中心（`data_sources`：`S3_OBS / LOCAL_DIR / ORACLE_DB / SFTP`），引入环境变量/KMS 凭证引用（绝不落明文密码至普通配置表）、实时连通性与只读权限校验、前缀白名单防目录穿越。

#### D8. `07 系统管理 / 操作审计`（深化版 · `/settings/audit`）
- **演进目标**：在 Phase C 独立审计页面基础上，增加时间区间筛选、全量 CSV/JSON 脱敏导出、链式哈希防篡改校验（`prev_hash / entry_hash`）与高危操作告警联动。

#### D9. `07 系统管理 / 用户与权限`（`/settings/users`）
- **演进目标**：基于已有 `user_accounts / user_sessions / service_accounts` 表与后端接口，补齐 `GET /api/v1/auth/users`、`PATCH /api/v1/auth/users/{id}/role`、`POST /api/v1/auth/users/{id}/disable` 与前端管理台（账号列表、角色变更、强制下线、服务账号 Token 轮换），强制防自锁（禁止禁用/降级最后一个活跃 `admin`）。

#### D10. `03 业务核验 / 产品说明书核验`（深化版 · `/verify/manual`）
- **演进目标**：在 Phase C 独立路由复用 `product_manual`（10 核心字段）基础上，P1 增加产品说明书专属**条款结构目录树、上下标/费率表专项核对卡、跨页续表完整性摘要**（零修改底层 PDF 引擎核心，基于已有引擎 JSON 证据做前端专业视图呈现）。

---

### 3.3 P2 阶段：证据治理深化、扩展行业核验与 Office 引擎

| 能力模块 | 核心业务价值与技术方案 | 安全、Fail-Closed 与资源边界 |
| --- | --- | --- |
| **报告中心升级** (`/reports`) | 新增 `generated_reports` 持久化目录、批量/单案报告模板选择、SHA-256 内容摘要与水印/签章元信息，支持历史报告重下载 | 报告 HTML 严格转义无内联脚本，导出操作全量写审计 |
| **证据与归档升级** (`/evidence`) | 对接已有 `/api/v1/governance/legal-holds` 提供法务保留锁定 UI、防 TTL 误删校验、证据 ZIP 完整性清单（`manifest.sha256`） | 锁定中证据严禁软删或 TTL 清理；仅 `admin` 可解除 Legal Hold |
| **保险条款核验** (`/verify/clauses`) | 面向保险条款文档的章节号连续性、免责条款加粗/高亮变更检测、等待期/宽限期/犹豫期数值敏感守卫 | 复用 `pdf_compare` 底层输出 + 新增条款域插件，严禁修改冻结基线 |
| **通用业务核验** (`/verify/general`) | 可配置字段提取规则 + 模板绑定，支持合同/协议/公告/标书的通用关键信息核验 | 绑定 P1 `verification_rule_sets`，无核心规则时退化为通用比对并诚实标注 |
| **Office 文档对比** (`/compare/office`) | 支持 `.docx` / `.xlsx` / `.pptx` 纯静态 OOXML 解析（段落/样式/修订/工作表公式与值/幻灯片文本）+ 可选 LibreOffice 沙箱渲染对照 | 严禁执行 VBA 宏与外部实体（XXE）；强制 ZIP 膨胀比防护（防 zip bomb）；单文件大小与页/表上限纳入 `resource_guard.py` |

---

### 3.4 P3 阶段：跨格式内容对比与多模态语义对齐

- **目标能力**：`/compare/cross-format`（例如 Word 定稿 ↔ 签发 PDF、HTML 官网披露 ↔ PDF 产品说明书、XML 核心数据 ↔ 电子保单/通知书）。
- **架构方案**：构建统一的**跨格式逻辑文档中间表示（Cross-Format Logical IR）**，将异构源文件归一化为章节树、段落块、规范化数值/日期实体与二维表模型；文本/数值对比保持 100% 确定性算法主导，仅在结构映射歧义时允许只读 AI 辅助对齐并显式标注 `alignmentConfidence`。
- **不可妥协底线**：严格继承 Fail-Closed（对齐不确定或存在未提取图片/表格区域时强制 `REVIEW_REQUIRED / INCOMPLETE`，永不输出 `PASS`）；所有 AI 调用继续受 `ai_invocation_logs` 全链路可观测与企业内网离线回退约束。

---

## 四、实施顺序、门禁与退出准则

1. **当前阶段（Phase C · 本次已执行）**：统一导航注册表、前端 RBAC 路由守卫、现有真实能力重组归位、精密切割玻璃动态光轨侧边栏优化、全量测试与真浏览器多分辨率验收、核心文档同步。
2. **下一里程碑（需独立启动审批）**：
   - **生产发布门禁（Phase 5，独立并行）**：在宿主机真实 Git 仓库与 `.venv` 中完成全量 pytest、Linux x86_64 离线包构建及 4C/8G/30s 内网实测。
   - **P0 差异复核闭环建设**：按第 3.1 节详设落地数据库迁移、后端复核 API 与前端复核工作台。
   - **P1 → P2 → P3**：按业务优先级与容量验收逐阶段开启 `navigationRegistry` 对应能力开关。

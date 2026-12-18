# ADR-0003: 企业级信息架构、七域能力体系与导航路由治理

- **状态**：已批准（Phase C 集中重构已落地，P0–P3 新增能力按特性开关分阶段演进）
- **日期**：2026-04-17
- **决策范围**：IntelliDiff（瑞智核芯 • 智核比对）全系统信息架构、能力域边界、全局导航注册表、路由兼容与前端 RBAC 守卫、状态解耦模型与模块化单体边界
- **关联决策**：[ADR-0001: 统一对比协议与任务权威边界](./ADR-0001-unified-diff-protocol-and-task-authority.md)、[ADR-0002: 左侧非覆盖折叠导航与 5-Zone 工作台壳](./ADR-0002-left-sidebar-and-five-zone-shell.md)

---

## 1. 背景与驱动力

在 Phase 1–4 完成了 6 大格式引擎（PDF / 图片 / 文本 / Markdown / 结构化数据 / 代码）、统一比对协议 `unified-diff-protocol-v1.0`、批量核验跑批、电子保单与产品说明书策略、验收台账与 AI 观测能力后，全系统事实审查暴露出以下架构与信息架构问题：

1. **职责交叉与页面过载**：
   - `批量核验`（`/batch-jobs`）归属在 `业务核验` 下，但实质承担批量任务队列、配对与断点续跑，与 `任务中心` 割裂；定时调度配置又深埋在 `WorkbenchSettingsPanel` 内部，缺乏清晰入口。
   - `任务中心` 混放了 `任务管理`、`历史记录`（两者渲染同一 `TaskCenterPanel` 组件）、`验收台账` 与 `证据报告预览`，把「任务执行」与「质量分析、验收台账、归档证据与报告」混在同一层级。
   - `验收台账`（`VerificationRecordsPanel.tsx`）单页承载双轨质量分析、核验明细台账、归档文件溯源、导出报告四类职责。
   - `系统设置`（`WorkbenchSettingsPanel.tsx`）将核验字段、白名单、批量调度、告警推送、AI 辅助、系统诊断 6 类治理能力折叠在单一路由 `/settings` 的内部标签中，而 `操作审计` 仅通过弹窗触发，无法直达。
   - `实施指南`（`/guides`）在 Phase 2 重构中从侧边栏消失，与 `使用指南 / 更新日志 / 关于系统` 割裂。
2. **导航配置与路由权限分散**：
   - 路由常量在 `src/workbenchRoutes.ts`、菜单项在 `src/components/SidebarNav.tsx`、角色过滤在 `src/utils/navPolicy.ts`、面包屑在 `src/App.tsx` 多处硬编码。
   - 前端路由缺少直达 URL 的 RBAC 守卫：非管理员手动输入 `/settings` 虽会被后端 `RbacCsrfMiddleware` 拒绝写入，但前端仍渲染管理设置壳层。
3. **企业级闭环演进缺少统一挂接骨架**：
   - 面向企业级内容对比、行业核验、差异复核、质量管理与证据治理平台的演进（`01 工作总览`、`05 差异复核`、核验规则中心、对比模板中心、用户与权限等），需要一次性定义清晰的能力域骨架与开关机制，避免未来每增一个模块就重排导航。

---

## 2. 核心架构决策

### 决策 1：确立「全局主操作 + 七大业务能力域 + 底部辅助帮助域」目标信息架构

| 序号 | 能力域 ID | 能力域名称 | 核心业务职责边界 | 当前激活状态（Phase C） |
| --- | --- | --- | --- | --- |
| CTA | — | **＋ 新建对比** | 跨格式统一创建入口，支持自动识别格式与快速切换引擎 | `[已实现]` 激活 |
| 01 | `overview` | **工作总览** | 当前工作状态、待办队列、待复核/待配对/异常摘要与系统健康概览 | `[已批准未来规划 · P1]` 注册表占位，开关关闭 |
| 02 | `compare` | **内容对比** | 单次/多格式内容比对工作台（PDF / 图片 / 文本 / 结构化 / Markdown / 代码；远期 Office / 跨格式） | `[已实现]` 6 引擎激活；Office/跨格式规划 |
| 03 | `verify` | **业务核验** | 行业/场景特化核验工作台（电子保单核验、产品说明书核验；远期保险条款 / 通用业务核验） | `[已实现]` 保单 + 产品说明书激活 |
| 04 | `tasks` | **任务中心** | 统一任务生命周期管理（全部任务 / 批量任务 / 调度管理），收敛原任务管理与历史记录 | `[已实现]` 全部任务 + 批量任务 + 调度管理激活 |
| 05 | `review` | **差异复核** | 跨任务待复核队列、人工复核与复审闭环、异常与风险处置 | `[已批准未来规划 · P0]` 注册表占位，开关关闭 |
| 06 | `quality` | **质量与证据** | 质量分析、验收台账、报告中心、证据与归档（与任务执行解耦） | `[已实现]` 4 项基于真实后端重组激活 |
| 07 | `system` | **系统管理** | 核验规则、数据源管理、告警与通知、操作审计、系统诊断、系统设置（远期对比模板、用户与权限） | `[已实现]` 6 项基于真实后端路由化激活 |
| 辅助 | `help` | **帮助与文档** | 侧边栏底部默认折叠：使用指南、实施指南、更新日志、关于系统 | `[已实现]` 全部激活，默认折叠 |

### 决策 2：单一权威导航与路由注册表（Single Navigation & Route Registry）

新增 `src/config/navigationRegistry.ts` 作为全系统唯一导航与路由权威定义源：
- 同时声明全部目标 7 域 + 底部帮助域的完整结构、每个模块的 `status: 'active' | 'planned'`、`phase`、`minRole`（`viewer | reviewer | admin`）、规范路径 `path`、历史兼容路径 `aliases`、对应 `WorkbenchTab` 与视图聚焦模式。
- **诚实门禁规则**：只有 `status === 'active'`（有真实后端能力与页面支撑）的条目才会渲染在左侧导航与 `Ctrl+K` 命令面板中；`status === 'planned'` 的 P0–P3 规划能力严格受能力开关门控，**绝不在生产导航中暴露空壳占位页或模拟数据**。
- **向后兼容规则**：历史路由（`/analytics`、`/contracts`、`/batch-jobs`、`/tasks/history`、`/report-preview`、`/guides`、`/compare/*`、`/verify/policy`、`/`）全部在注册表与 `workbenchRoutes.ts` 中无损映射，不破坏已有书签、文档链接与测试。
- **默认登录入口保持不变**：保持 `/`（PDF 对比工作台）作为当前默认登录首页，待 P1 `工作总览` 具备真实跨模块聚合接口后再评估默认入口迁移。

### 决策 3：前后端双层 RBAC 路由守卫

- 后端 `backend/app/services/rbac_policy.py` 与 `RbacCsrfMiddleware` 保持为不可绕过的唯一权威权限边界。
- 前端新增基于注册表的 `canAccessRoute(path, role)` 守卫：当 `viewer` 或 `reviewer` 手动在地址栏输入管理员路由（如 `/settings/*`、`/tasks/schedules`）或无权路由时，阻止加载受限面板并展示明确的权限受限提示与安全返回入口，杜绝前端壳层越权展示。

### 决策 4：四维状态解耦与诚实指标口径

严格拆分长期演进中的四类正交状态，禁止单字段混载：
1. **任务执行状态（Task Execution）**：`QUEUED / RUNNING / COMPLETED / PARTIAL / FAILED / CANCELLED / TIMEOUT`
2. **文档配对状态（Pairing）**：`MATCHED / WAITING_OLD / WAITING_NEW / AMBIGUOUS / UNMATCHED`
3. **自动比对裁定（Automated Verdict）**：`PASS / DIFFERENCES_FOUND / REVIEW_REQUIRED / INCOMPLETE / ERROR`（遵循 Fail-Closed，严禁静默覆盖）
4. **人工复核状态（Human Review）**：`PENDING_REVIEW / IN_REVIEW / CONFIRMED_DIFF / ACCEPTED_EXCEPTION / FALSE_POSITIVE / ESCALATED / CLOSED`

同步明确**指标口径边界**：`文档一致率 / 差异分布` 反映被检文档的实际内容差异情况，**不得**与 `算法准确率 / 漏报率 / 误报率`（需独立人工标注集或复核闭环抽检得出）混为一谈。

### 决策 5：业务工作台侧边栏视觉克制边界

- 遵循 `Precision Glass × Geometric Minimalism × Dynamic Light Rail` 设计语言，保持 `240px / 64px` 非覆盖式左栏、`220ms` 平滑过渡、`[` 快捷键、`Ctrl+K` 命令面板、专注模式及 `<1024px` `248px` 抽屉。
- **严格隔离登录页视觉效果**：登录页的东方山水动态渲染与 Clear Liquid Glass 折射属于品牌仪式感入口；业务工作台侧边栏**移除**底图山水壁纸与持续背景漂移动画（`.wb-sidebar-landscape`），保持纯净通透的蓝白精密切割玻璃、右侧细微光学边缘高光与开放式垂直光轨（MIT 署名保留），并将当前路由所属分组自动展开、`帮助与文档` 默认折叠。

### 决策 6：受保护核心资产与模块化单体边界

- 严禁因信息架构与导航重构修改 `backend/app/services/pdf_compare/*`、`backend/app/services/execution_governance.py`、`backend/tests/ground_truth/baseline/*` 与 6 大比对引擎核心。
- 未来 P0–P3 新增能力继续遵循模块化单体架构（FastAPI 业务域 Router/Service + SQLite/PostgreSQL 迁移演进 + 受保护 PDF 引擎零入侵适配器），暂不提前拆分微服务。

---

## 3. 后果与影响

- **正面收益**：消除菜单重复与页面过载，让业务核验、任务调度、质量分析、证据归档与系统治理各归其位；为 P0–P3 能力预留稳定注册表与路由挂载点；补齐前端直达 URL 权限守卫；降低业务侧边栏合成层开销。
- **需持续维护的约束**：后续任何新增页面或能力开关开启时，必须同步更新 `src/config/navigationRegistry.ts`、`rbac_policy.py`、`navigationRegistry.test.ts` 与 `PRODUCT.md` / `DESIGN.md` / `ARCHITECTURE.md`。
- **发布门禁独立**：本 ADR 的落地不改变 Phase 5 生产发布门禁状态；宿主机 `.venv` 全量 pytest、真实 Git 谱系核验、Linux x86_64 离线包构建及 4C/8G/30s 内网压测仍独立阻塞最终生产发布。

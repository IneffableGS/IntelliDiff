# ADR-0004: 统一工作门户（首页）、品牌导航重构与无损 LOGO 资产治理

- **状态**：已实施并通过本地自动化与真实浏览器验收
- **日期**：2026-12-24
- **决策范围**：左侧导航栏三行品牌区重构、瑞众保险官方 LOGO 资产无损裁切治理、独立「首页」（`/`）路由迁移与 PDF 工作台迁移至 `/compare/pdf`、轻量首页聚合接口 `GET /api/v1/home/summary`
- **关联决策**：[ADR-0001](./ADR-0001-unified-diff-protocol-and-task-authority.md)、[ADR-0002](./ADR-0002-left-sidebar-and-five-zone-shell.md)、[ADR-0003](./ADR-0003-enterprise-ia-and-navigation-governance.md)

## 1. 背景与根因

1. **LOGO 清晰度与有效展示面积缺陷**：既有 `public/assets/rui-insurance-logo.jpg` 实际为 `1024×389` RGBA 透明 PNG，其有效内容仅 `659×140`（`4.71:1`），垂直留白 `64%`、水平留白 `36%`（仅 `14.14%` 像素不透明）；且 `.wb-sidebar-logo` 叠加了 `mix-blend-mode: multiply` 与 `filter: contrast(1.04)`，使蓝色徽标内的白色 `RUI` 字母发灰暗淡。展开态悬停触发整区遮罩并淡化品牌至 `opacity-65`。
2. **默认入口从工具导向向工作台门户演进**：原 `/` 直接承载 PDF 对比工作台，用户登录后缺乏跨模块态势感知、待处理事项聚合、异常预警、作业阶段进度与系统健康概览入口。

## 2. 核心决策

1. **无损纯裁切双规格官方 PNG 资产**：
   - 从原官方素材逐像素无损裁切（零重绘、零缩放、零 AI 生成、零改色，保留 `2px` 透明安全边）导出 `public/assets/rui-insurance-logo.png`（`663×145`，展开态与移动抽屉使用，渲染 `208×45.5px`）与 `public/assets/rui-insurance-mark.png`（`256×145`，`64px` 折叠态使用，渲染 `42×23.8px`）。
   - 移除 `mix-blend-mode: multiply`、`filter: contrast(1.04)` 与悬停透明度淡化，保留原 `public/assets/rui-insurance-logo.jpg` 以兼容 `docs/showcase/brand-spec.md`。
2. **三行展开态品牌区与独立收起按钮**：
   - 保持 `240px` 展开宽度：第一行全宽公司官方 LOGO（点击返回首页 `/`）；第二行单行 `瑞智核芯·智核比对`（无换行、无截断、无省略号），第三行 `IntelliDiff`；右侧设置 `28×28px` 直角独立收起图标按钮，与两行文字整体垂直居中对齐。移除展开态整区点击收起及悬停「收起边栏」胶囊浮层；保留折叠态悬停切换展开图标交互。
3. **统一工作门户「首页」与路由兼容**：
   - 激活 `navigationRegistry` 中的 `overview` 域为 `首页`（不重复保留「工作总览」入口），位于 `＋ 新建对比` 下方、`内容对比` 上方，接入动态垂直蓝光导轨。
   - 路由映射调整：`/` → 首页，`/compare/pdf` → PDF 对比工作台，`/home` 与 `/overview` 自动 `replace` 重定向至 `/`。
   - 登录守卫：未登录访问受保护路径时安全校验后暂存至 `sessionStorage`，登录成功后恢复原始合法目标路径（拦截外部/协议相对地址防止开放重定向）。
4. **轻量只读聚合接口 `GET /api/v1/home/summary`**：
   - 复用现有 SQLAlchemy ORM 模型与 `rbac_policy.py`（全人类角色 + `report:read` 范围，同步更新 OpenAPI 快照 `109 → 110` 路由），零新增数据库表，零自调用 HTTP，零重型 JSON 列读取。
   - 严禁触发 OCR 模型加载、PDF 引擎初始化、S3 全量扫描、Oracle 查询或 AI 实时探针；AI 辅助异常标为 `optional: true`，绝不误报确定性核验系统不可用。
   - 统一采用北京时间（`Asia/Shanghai`）半开区间 `[00:00, 24:00)`；核验记录与 `analytics.py` 同口径按 `(document_type, document_key or policy_no or id)` 去重；排除 `compare_tasks` 中委托给 `pdf_compare_tasks` 的重复统计。
   - `待处理事项` KPI 严格与行动收件箱总数一致（去重未通过核验记录 + 失败/中断批量作业 + 失败/超时单次对比任务）；运行中任务归口 `作业动态` 并通过 `<LiveTaskDuration />` 锚定后端时间戳每秒跳秒。
   - 按 `(actorType, subject, role, scopes)` 隔离 5 秒内存 TTL 缓存（`?refresh=1` 绕过缓存），并通过 `sectionStatus` 隔离局部故障（不将查询失败渲染为 `0`）。
   - 前端 `useHomeSummary` 采用自适应轮询（有运行中任务 `9s`，空闲 `45s`，后台暂停，聚焦即刷，错误指数退避 `10s–60s`）。

## 4. 第二轮独立审计与 SVG 升级补记（2026-12-24）

- **正式迁移纯矢量 SVG 品牌资产**：经 XML 安全与坐标包围盒审计确认 `public/assets/rui-insurance-logo.svg`（`663×145`，填充率 `99.3%×95.9%`）与 `public/assets/rui-insurance-mark.svg`（`256×145`，填充率 `97.9%×95.9%`）均为纯离线安全矢量（零位图嵌入、零脚本、零外链），现为侧边栏（展开/折叠/移动抽屉）与 Favicon 首选资产，无损 PNG 保留作兼容回退。
- **PDF 历史任务只读深层恢复**：支持 `/compare/pdf?taskId=PC-...` 深层链接、浏览器刷新与登录后带 query 恢复（兼容大小写终态，绝不自动重跑对比）；修复 `RecentCompareDrawer` 与 `HelpCenterPanel` 旧 `pdf: '/'` 路由。
- **聚合缓存单飞防击穿与前端抖动治理**：`home_summary.py` 引入 8s 身份隔离主缓存 + 15s 脱敏共享健康信号缓存 + `_INFLIGHT_EVENTS` 单飞合并（本地 SQLite 压测 100 并发冷启动仅触发 1 次 DB 聚合）；`useHomeSummary.ts` 引入 ±15% 轮询抖动与 2.5s 手动刷新防连点冷却。
- **权限零噪声收敛**：`App.tsx` 将后台 `audit-logs?limit=1` 与 `ai-invocations?limit=50` 拉取严格按 RBAC 角色门控，消除 `viewer` 首页 403 噪声。
- **登录页资源修复**：移除不存在的 `/assets/RUI_wallpaper_clean_4k.webp` 候选路径，消除 `/login` 404 请求（未触碰用户既有未提交壁纸文件）。

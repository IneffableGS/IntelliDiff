import { RoadmapEntry } from '../types/roadmap';

/**
 * 2026-12-24 会话开发更新日志条目，与 DEVLOG.md 保持完全一致。
 */
export const ROADMAP_SEED_20261224: RoadmapEntry[] = [
  {
    id: 'RM-20261224-05',
    entryDate: '2026-12-24',
    title: '离线部署包复核重建（SVG 品牌资产、首页模块与 6d 索引同步）',
    summary:
      '复核 Linux x86_64 离线打包脚本、构建产物与部署文档，确认两个纯矢量 SVG 与 PNG 兼容资产、首页聚合接口及新增数据库迁移脚本完整入包，同步更新 DEPLOY_OFFLINE_LINUX.md 与 UPGRADE_MANIFEST.json，并重建校验全量包与增量升级包。',
    category: 'infra',
    status: 'done',
    module: '离线部署 / 运维手册',
    highlights: [
      '更新 build_civs_offline_packages.py UPGRADE_MANIFEST 说明至 2026-12-24，明确无需新增 Python wheel 或 npm 依赖',
      '校验 dist/assets/ 下 rui-insurance-logo.svg、rui-insurance-mark.svg 及 PNG 兼容回退资产完整纳入全量与增量升级包，零外部 CDN 依赖',
      '更新 DEPLOY_OFFLINE_LINUX.md 补充 2026-12-24 升级说明（SVG MIME image/svg+xml 核查、首页聚合接口及 mysql-migration-v3.sql 6d 节索引补齐）',
    ],
    affectedPaths: [
      'scripts/build_civs_offline_packages.py',
      'docs/DEPLOY_OFFLINE_LINUX.md',
    ],
    author: '研发团队',
  },
  {
    id: 'RM-20261224-04',
    entryDate: '2026-12-24',
    title: '数据库全面审查、首页查询索引补齐与 SQLAlchemy 2.1 弃用警告清理',
    summary:
      '对全部 21 张业务 ORM 表、迁移 SQL 及本地真实库（37.71 MB，integrity_check=ok，外键零冲突）开展审查与 EXPLAIN QUERY PLAN 分析，补齐 batch_jobs.updated_at 与 compare_tasks(source_table, created_at) 索引并清理迁移脚本 SQLAlchemy 2.1 弃用警告。',
    category: 'infra',
    status: 'done',
    module: '数据库 / 性能优化 / 质量门禁',
    highlights: [
      '新增 ix_batch_jobs_updated_at 与 ix_compare_tasks_source_created，同步至 ORM 模型、schema_migrate.py、docs/mysql-schema.sql 与 docs/mysql-migration-v3.sql（第 6d 节幂等补齐）',
      '修复 scripts/migrate_sqlite_to_mysql.py 中 .tuples() 弃用调用，消除全量测试 39 条 SADeprecationWarning',
      '核实 local print_platform.db 中 pdf_compare_tasks.result_json 占库容 89%（33.58 MB），印证首页聚合层严格采用轻列投影设计的必要性；test_schema_migrate 系列 16/16 零警告通过',
    ],
    affectedPaths: [
      'backend/app/models/batch.py',
      'backend/app/models/compare.py',
      'backend/app/services/schema_migrate.py',
      'docs/mysql-schema.sql',
      'docs/mysql-migration-v3.sql',
      'scripts/migrate_sqlite_to_mysql.py',
    ],
    author: '研发团队',
  },
  {
    id: 'RM-20261224-03',
    entryDate: '2026-12-24',
    title: '首页聚合 API 单飞防击穿、分层缓存、轮询抖动与权限零噪声治理',
    summary:
      '新增并持续加固 GET /api/v1/home/summary 轻量只读聚合接口（OpenAPI 路由 109 → 110），引入 8s 身份隔离主缓存、15s 脱敏共享健康缓存与单飞请求合并，前端补充 ±15% 轮询抖动与 2.5s 手动刷新冷却，并收敛后台审计/AI 调用消除 viewer 403 噪声。',
    category: 'feature',
    status: 'done',
    module: '统一工作门户 / 后端聚合 / 权限安全',
    highlights: [
      '严格遵循北京时间（Asia/Shanghai）半开区间、与 analytics.py 一致的文档去重口径及委托 PDF 任务零重复计数；KPI 待处理事项与行动收件箱总数严格 1:1',
      '单飞防击穿本地 SQLite 压测：100 并发冷缓存请求仅触发 1 次 DB 聚合（217.4 rps，err=0）；AI 辅助状态标注可选，绝不误判确定性核验系统不可用',
      'App.tsx 后台 audit-logs 与 ai-invocations 拉取严格按 RBAC 角色门控，实机浏览器验证 admin / viewer / auditor 零越权、零 403 噪声',
    ],
    affectedPaths: [
      'backend/app/api/v1/home.py',
      'backend/app/services/home_summary.py',
      'backend/app/services/rbac_policy.py',
      'backend/tests/snapshots/openapi_v1_contract.json',
      'backend/tests/test_home_summary.py',
      'src/hooks/useHomeSummary.ts',
      'src/components/HomeWorkspace.tsx',
      'src/types/home.ts',
    ],
    author: '研发团队',
  },
  {
    id: 'RM-20261224-02',
    entryDate: '2026-12-24',
    title: '统一工作门户「首页」（/）上线与历史 PDF 任务只读深层恢复闭环',
    summary:
      '将默认入口 / 演进为 6 区域建筑级 Cut-Glass 统一工作门户「首页」（PDF 对比工作台迁至 /compare/pdf，兼容 /home 与 /overview 重定向），补齐登录后原合法目标路径恢复与 /compare/pdf?taskId=PC-... 只读历史任务深层恢复，并修复多处历史死链与 404 请求。',
    category: 'feature',
    status: 'done',
    module: '导航路由 / 工作门户 / PDF 工作台',
    highlights: [
      '首页位于「＋ 新建对比」与「内容对比」之间并接入动态垂直蓝光导轨；合并原规划「工作总览」消除重复入口',
      '首页最近工作、最近对比抽屉与任务中心统一接入只读 GET /api/v1/pdf-compare/tasks/{id} 恢复（兼容大小写终态、不自动重跑比对、刷新持久及 404/403 诚实反馈）',
      '修复 RecentCompareDrawer 与 HelpCenterPanel 中旧 pdf: "/" 路由，移除登录页不存在的 RUI_wallpaper_clean_4k.webp 404 候选路径',
    ],
    affectedPaths: [
      'src/workbenchRoutes.ts',
      'src/config/navigationRegistry.ts',
      'src/App.tsx',
      'src/components/AppShell.tsx',
      'src/components/RecentCompareDrawer.tsx',
      'src/components/HelpCenterPanel.tsx',
      'src/components/BatchJobsPanel.tsx',
      'src/components/login/LandscapeLiquidGlassRenderer.ts',
      'src/utils/homeWorkspace.test.ts',
    ],
    author: '研发团队',
  },
  {
    id: 'RM-20261224-01',
    entryDate: '2026-12-24',
    title: '侧边栏三行品牌区重构、纯矢量 SVG 官方 LOGO 升级与收起热区优化',
    summary:
      '根治原 rui-insurance-logo.jpg（实为 1024×389 RGBA PNG、垂直留白 64%）与 mix-blend-mode 导致的 LOGO 模糊发暗问题，先导出无损纯裁切 PNG 过渡，再正式升级为通过安全审计的纯矢量 SVG 资产，并重构三行展开态品牌区、分离收起按钮点击热区及提升浮层可读性。',
    category: 'ui',
    status: 'done',
    module: '品牌视觉 / 侧边栏 / 设计规范',
    highlights: [
      '完成 rui-insurance-logo.svg（663×145，填充率 99.3%×95.9%）与 rui-insurance-mark.svg（256×145，填充率 97.9%×95.9%）XML 安全与纯矢量审计，零脚本/位图嵌入/外链，同步配置为 Favicon 并保留 PNG 兼容资产',
      '保持 240px 展开宽度落地三行结构：独立全宽 SVG LOGO（点击回首页）+ 单行「瑞智核芯·智核比对」/ IntelliDiff + 右侧垂直居中独立收起按钮（视觉 28×28、热区 36×36 / 触控 44×44），移除悬停遮罩与品牌淡化',
      '提升 --glass-bg-modal 不透明度至 0.94→0.90 消除顶部账号菜单透字，桌面端账号宽限放宽至 sm:max-w-[10rem]；新建 ADR-0004 并更新 DESIGN.md / brand-spec.md',
    ],
    affectedPaths: [
      'public/assets/rui-insurance-logo.svg',
      'public/assets/rui-insurance-mark.svg',
      'public/assets/rui-insurance-logo.png',
      'public/assets/rui-insurance-mark.png',
      'src/components/SidebarNav.tsx',
      'src/components/OperatorIdentityBar.tsx',
      'src/index.css',
      'index.html',
      'docs/adr/ADR-0004-unified-workspace-home-and-brand-refactor.md',
      'docs/showcase/brand-spec.md',
      'DESIGN.md',
    ],
    author: '研发团队',
  },
];

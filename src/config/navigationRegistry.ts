/**
 * Single authoritative Navigation & Route Registry for IntelliDiff (ADR-0003).
 *
 * Declares the complete 7-domain enterprise target taxonomy + bottom Help domain,
 * separating active implemented capabilities (`status: 'active'`) from planned
 * future modules (`status: 'planned'`, feature-flagged off by default so unbuilt
 * modules never leak into production navigation as empty shells).
 */

import {
  ANALYTICS_ALIAS_PATH,
  BATCH_JOBS_PATH,
  COMPARE_CODE_PATH,
  COMPARE_IMAGE_PATH,
  COMPARE_MARKDOWN_PATH,
  COMPARE_NEW_PATH,
  COMPARE_PDF_PATH,
  COMPARE_STRUCTURED_PATH,
  COMPARE_TEXT_PATH,
  CONTRACTS_ALIAS_PATH,
  EVIDENCE_PATH,
  HELP_ABOUT_PATH,
  HELP_GUIDE_PATH,
  HELP_GUIDES_PATH,
  QUALITY_ANALYTICS_PATH,
  REPORT_PREVIEW_PATH,
  REPORTS_PATH,
  ROADMAP_PATH,
  SETTINGS_ALERTS_PATH,
  SETTINGS_AUDIT_PATH,
  SETTINGS_DATASOURCES_PATH,
  SETTINGS_DIAGNOSTICS_PATH,
  SETTINGS_PATH,
  SETTINGS_RULES_PATH,
  TASKS_BATCH_PATH,
  TASKS_HISTORY_PATH,
  TASKS_PATH,
  TASKS_SCHEDULES_PATH,
  VERIFICATION_RECORDS_PATH,
  VERIFY_MANUAL_PATH,
  VERIFY_POLICY_PATH,
  normalizePath,
  type WorkbenchTab,
} from '../workbenchRoutes';
import {
  hasMinRole,
  type NavRole,
  type SidebarNavGroupId,
  type TargetCapabilityDomainId,
} from '../utils/navPolicy';

export type CapabilityStatus = 'active' | 'planned';
export type DeliveryPhase = 'implemented' | 'P0' | 'P1' | 'P2' | 'P3';

export type NavIconKey =
  | 'plus'
  | 'layout-dashboard'
  | 'file-diff'
  | 'image'
  | 'file-text'
  | 'braces'
  | 'book-text'
  | 'code'
  | 'file-spreadsheet'
  | 'git-compare'
  | 'shield-check'
  | 'book-open-check'
  | 'scale'
  | 'briefcase'
  | 'list-checks'
  | 'layers'
  | 'calendar-clock'
  | 'inbox'
  | 'check-square'
  | 'alert-triangle'
  | 'bar-chart'
  | 'clipboard-check'
  | 'file-code'
  | 'archive'
  | 'sliders'
  | 'layout-template'
  | 'database'
  | 'bell'
  | 'scroll-text'
  | 'users'
  | 'activity'
  | 'settings'
  | 'compass'
  | 'book-marked'
  | 'history'
  | 'info';

export interface CapabilityDomainDescriptor {
  id: TargetCapabilityDomainId;
  code: string;
  label: string;
  description: string;
  status: CapabilityStatus;
  phase: DeliveryPhase;
  defaultCollapsed: boolean;
  isAuxiliary?: boolean;
}

export interface NavigationRegistryEntry {
  id: string;
  domain: TargetCapabilityDomainId;
  /** Sidebar group when `status === 'active'`. */
  group?: SidebarNavGroupId;
  tab?: WorkbenchTab;
  path: string;
  aliases: readonly string[];
  label: string;
  shortHint: string;
  iconKey: NavIconKey;
  minRole: NavRole;
  status: CapabilityStatus;
  phase: DeliveryPhase;
  /** Feature flag key for planned capabilities (all default to false). */
  featureFlag?: string;
  /** When true, route remains active & deep-linkable but is omitted from the left sidebar rail (e.g. folded into a topbar drawer). */
  hiddenInSidebar?: boolean;
}

/**
 * Full 7-domain enterprise capability taxonomy + auxiliary Help group.
 * Planned domains (`overview`, `review`) are registered here for governance
 * traceability and future rollout without rendering broken empty sections today.
 */
export const TARGET_CAPABILITY_DOMAINS: readonly CapabilityDomainDescriptor[] = [
  {
    id: 'overview',
    code: '01',
    label: '工作总览',
    description: '任务态势、待办事项、待复核/待配对/异常摘要与系统健康概览',
    status: 'planned',
    phase: 'P1',
    defaultCollapsed: false,
  },
  {
    id: 'compare',
    code: '02',
    label: '内容对比',
    description: '多格式专业对比工作台（PDF、图片、文本、结构化数据、Markdown、代码）',
    status: 'active',
    phase: 'implemented',
    defaultCollapsed: false,
  },
  {
    id: 'verify',
    code: '03',
    label: '业务核验',
    description: '行业场景专用核验策略与核心字段矩阵终验工作台',
    status: 'active',
    phase: 'implemented',
    defaultCollapsed: false,
  },
  {
    id: 'tasks',
    code: '04',
    label: '任务中心',
    description: '批量跑批队列监控、断点续跑与定时调度管理（单次对比记录收纳至顶栏「最近对比」抽屉）',
    status: 'active',
    phase: 'implemented',
    defaultCollapsed: false,
  },
  {
    id: 'review',
    code: '05',
    label: '差异复核',
    description: '跨任务待复核队列、人工裁定复审闭环与异常风险处置',
    status: 'planned',
    phase: 'P0',
    defaultCollapsed: false,
  },
  {
    id: 'quality',
    code: '06',
    label: '质量与证据',
    description: '双轨质量分析、验收台账、证据报告中心与归档溯源',
    status: 'active',
    phase: 'implemented',
    defaultCollapsed: false,
  },
  {
    id: 'system',
    code: '07',
    label: '系统管理',
    description: '核验规则、数据源、告警通知、操作审计、系统诊断与全局配置',
    status: 'active',
    phase: 'implemented',
    defaultCollapsed: false,
  },
  {
    id: 'help',
    code: '99',
    label: '帮助与文档',
    description: '使用指南、实施指南、更新日志与系统能力契约说明',
    status: 'active',
    phase: 'implemented',
    defaultCollapsed: true,
    isAuxiliary: true,
  },
];

export const PRIMARY_CTA_ENTRY: NavigationRegistryEntry = {
  id: 'compare-new',
  domain: 'compare',
  group: 'compare',
  tab: 'visual',
  path: COMPARE_NEW_PATH,
  aliases: [],
  label: '新建对比',
  shortHint: '自动识别格式、直接粘贴或拖拽发起对比',
  iconKey: 'plus',
  minRole: 'reviewer',
  status: 'active',
  phase: 'implemented',
};

/**
 * Complete enterprise navigation registry (active + planned modules).
 * Production sidebar & Command Palette filter strictly to `status === 'active'`.
 */
export const NAVIGATION_REGISTRY: readonly NavigationRegistryEntry[] = [
  // 01 工作总览 (P1 Planned)
  {
    id: 'overview-dashboard',
    domain: 'overview',
    path: '/overview',
    aliases: [],
    label: '工作总览',
    shortHint: '当前工作态势、待复核待办与系统健康摘要',
    iconKey: 'layout-dashboard',
    minRole: 'viewer',
    status: 'planned',
    phase: 'P1',
    featureFlag: 'FEATURE_OVERVIEW_DASHBOARD',
  },

  // 02 内容对比
  {
    id: 'compare-workspace',
    domain: 'compare',
    group: 'compare',
    tab: 'visual',
    path: '/',
    aliases: [COMPARE_PDF_PATH],
    label: 'PDF 对比',
    shortHint: '双版 PDF 文本、表格、印章与视觉坐标比对',
    iconKey: 'file-diff',
    minRole: 'viewer',
    status: 'active',
    phase: 'implemented',
  },
  {
    id: 'compare-image',
    domain: 'compare',
    group: 'compare',
    tab: 'visual',
    path: COMPARE_IMAGE_PATH,
    aliases: [],
    label: '图片对比',
    shortHint: 'PNG / JPEG / BMP / TIFF / WebP 视觉差异对比',
    iconKey: 'image',
    minRole: 'reviewer',
    status: 'active',
    phase: 'implemented',
  },
  {
    id: 'compare-text',
    domain: 'compare',
    group: 'compare',
    tab: 'visual',
    path: COMPARE_TEXT_PATH,
    aliases: [],
    label: '文本对比',
    shortHint: '纯文本行内差异、直接粘贴与空白规范化',
    iconKey: 'file-text',
    minRole: 'reviewer',
    status: 'active',
    phase: 'implemented',
  },
  {
    id: 'compare-structured',
    domain: 'compare',
    group: 'compare',
    tab: 'visual',
    path: COMPARE_STRUCTURED_PATH,
    aliases: [],
    label: '结构化数据',
    shortHint: 'JSON / XML / YAML / CSV 语义节点与主键对比',
    iconKey: 'braces',
    minRole: 'reviewer',
    status: 'active',
    phase: 'implemented',
  },
  {
    id: 'compare-markdown',
    domain: 'compare',
    group: 'compare',
    tab: 'visual',
    path: COMPARE_MARKDOWN_PATH,
    aliases: [],
    label: 'Markdown 对比',
    shortHint: '源码 + AST 结构 + 安全沙箱渲染三层对比',
    iconKey: 'book-text',
    minRole: 'reviewer',
    status: 'active',
    phase: 'implemented',
  },
  {
    id: 'compare-code',
    domain: 'compare',
    group: 'compare',
    tab: 'visual',
    path: COMPARE_CODE_PATH,
    aliases: [],
    label: '代码对比',
    shortHint: '11+ 编程语言 AST / 结构与 Token 静态对比',
    iconKey: 'code',
    minRole: 'reviewer',
    status: 'active',
    phase: 'implemented',
  },
  {
    id: 'compare-office',
    domain: 'compare',
    path: '/compare/office',
    aliases: [],
    label: 'Office 文档对比',
    shortHint: 'Word / Excel / PPTX 静态解析与结构比对',
    iconKey: 'file-spreadsheet',
    minRole: 'reviewer',
    status: 'planned',
    phase: 'P2',
    featureFlag: 'FEATURE_OFFICE_COMPARE',
  },
  {
    id: 'compare-cross-format',
    domain: 'compare',
    path: '/compare/cross-format',
    aliases: [],
    label: '跨格式内容对比',
    shortHint: '异构文档语义对齐与跨模态一致性核验',
    iconKey: 'git-compare',
    minRole: 'reviewer',
    status: 'planned',
    phase: 'P3',
    featureFlag: 'FEATURE_CROSS_FORMAT_COMPARE',
  },

  // 03 业务核验
  {
    id: 'verify-policy',
    domain: 'verify',
    group: 'verify',
    tab: 'visual',
    path: VERIFY_POLICY_PATH,
    aliases: [],
    label: '保单核验',
    shortHint: '电子保单 16 核心字段矩阵、保障表与 AI 终验',
    iconKey: 'shield-check',
    minRole: 'reviewer',
    status: 'active',
    phase: 'implemented',
  },
  {
    id: 'verify-manual',
    domain: 'verify',
    group: 'verify',
    tab: 'visual',
    path: VERIFY_MANUAL_PATH,
    aliases: [],
    label: '产品说明书核验',
    shortHint: '产品说明书 10 核心字段、上下标与跨页续表专项核验',
    iconKey: 'book-open-check',
    minRole: 'reviewer',
    status: 'active',
    phase: 'implemented',
  },
  {
    id: 'verify-clauses',
    domain: 'verify',
    path: '/verify/clauses',
    aliases: [],
    label: '保险条款核验',
    shortHint: '保险条款章节连续性、免责项与关键数值核验',
    iconKey: 'scale',
    minRole: 'reviewer',
    status: 'planned',
    phase: 'P2',
    featureFlag: 'FEATURE_INSURANCE_CLAUSES',
  },
  {
    id: 'verify-general',
    domain: 'verify',
    path: '/verify/general',
    aliases: [],
    label: '通用业务核验',
    shortHint: '基于自定义规则集与模板的通用业务文档核验',
    iconKey: 'briefcase',
    minRole: 'reviewer',
    status: 'planned',
    phase: 'P2',
    featureFlag: 'FEATURE_GENERAL_BUSINESS_VERIFY',
  },

  // 04 任务中心（精简为 2 项后台作业页：批量任务 / 调度管理；单次对比记录收纳至顶栏「最近对比」抽屉，/tasks 路由保持向后兼容）
  {
    id: 'tasks-all',
    domain: 'tasks',
    group: 'tasks',
    tab: 'tasks',
    path: TASKS_PATH,
    aliases: [TASKS_HISTORY_PATH],
    label: '最近对比',
    shortHint: '多格式单次对比记录、执行中任务取消与一键重比（顶栏抽屉入口）',
    iconKey: 'list-checks',
    minRole: 'viewer',
    status: 'active',
    phase: 'implemented',
    hiddenInSidebar: true,
  },
  {
    id: 'tasks-batch',
    domain: 'tasks',
    group: 'tasks',
    tab: 'batch',
    path: TASKS_BATCH_PATH,
    aliases: [BATCH_JOBS_PATH],
    label: '批量任务',
    shortHint: '手动跑批触发、批次队列监控、断点续跑与分栏明细/报告导出',
    iconKey: 'layers',
    minRole: 'viewer',
    status: 'active',
    phase: 'implemented',
  },
  {
    id: 'tasks-schedules',
    domain: 'tasks',
    group: 'tasks',
    tab: 'settings',
    path: TASKS_SCHEDULES_PATH,
    aliases: [],
    label: '调度管理',
    shortHint: '批量定时扫描计划、首次时刻与滚动间隔及未来触发推演',
    iconKey: 'calendar-clock',
    minRole: 'admin',
    status: 'active',
    phase: 'implemented',
  },

  // 05 差异复核 (P0 Planned)
  {
    id: 'review-queue',
    domain: 'review',
    path: '/review/queue',
    aliases: [],
    label: '待复核',
    shortHint: '跨任务待人工复核差异队列与认领处置',
    iconKey: 'inbox',
    minRole: 'reviewer',
    status: 'planned',
    phase: 'P0',
    featureFlag: 'FEATURE_DIFF_REVIEW_WORKFLOW',
  },
  {
    id: 'review-history',
    domain: 'review',
    path: '/review/history',
    aliases: [],
    label: '复核记录',
    shortHint: '已结案复核决策历史与复审追溯记录',
    iconKey: 'check-square',
    minRole: 'viewer',
    status: 'planned',
    phase: 'P0',
    featureFlag: 'FEATURE_DIFF_REVIEW_WORKFLOW',
  },
  {
    id: 'review-exceptions',
    domain: 'review',
    path: '/review/exceptions',
    aliases: [],
    label: '异常与风险',
    shortHint: 'Fail-Closed 未覆盖项、失败任务与配对异常集中处置',
    iconKey: 'alert-triangle',
    minRole: 'reviewer',
    status: 'planned',
    phase: 'P0',
    featureFlag: 'FEATURE_DIFF_REVIEW_WORKFLOW',
  },

  // 06 质量与证据（精简为 3 项零重叠核心页面：质量分析 / 验收台账（含归档文件与证据溯源） / 报告中心）
  {
    id: 'quality-analytics',
    domain: 'quality',
    group: 'quality',
    tab: 'reconciliation',
    path: QUALITY_ANALYTICS_PATH,
    aliases: [ANALYTICS_ALIAS_PATH],
    label: '质量分析',
    shortHint: '双轨业务一致率趋势、高频差异字段与风险分布下钻',
    iconKey: 'bar-chart',
    minRole: 'viewer',
    status: 'active',
    phase: 'implemented',
  },
  {
    id: 'verification-records',
    domain: 'quality',
    group: 'quality',
    tab: 'reconciliation',
    path: VERIFICATION_RECORDS_PATH,
    aliases: [EVIDENCE_PATH, CONTRACTS_ALIAS_PATH],
    label: '验收台账',
    shortHint: '核验明细台账、归档文件证据溯源、多轮次回归与回收站治理',
    iconKey: 'clipboard-check',
    minRole: 'viewer',
    status: 'active',
    phase: 'implemented',
  },
  {
    id: 'reports-center',
    domain: 'quality',
    group: 'quality',
    tab: 'report_preview',
    path: REPORTS_PATH,
    aliases: [REPORT_PREVIEW_PATH],
    label: '报告中心',
    shortHint: '批次验收报告与单案归档证据 HTML 在线预览及打包导出',
    iconKey: 'file-code',
    minRole: 'viewer',
    status: 'active',
    phase: 'implemented',
  },

  // 07 系统管理
  {
    id: 'settings-rules',
    domain: 'system',
    group: 'system',
    tab: 'settings',
    path: SETTINGS_RULES_PATH,
    aliases: [],
    label: '核验规则',
    shortHint: '默认关注核心字段与字段/区域忽略白名单治理',
    iconKey: 'sliders',
    minRole: 'admin',
    status: 'active',
    phase: 'implemented',
  },
  {
    id: 'settings-templates',
    domain: 'system',
    path: '/settings/templates',
    aliases: [],
    label: '对比模板',
    shortHint: '跨团队共享的多格式对比参数与忽略规则模板',
    iconKey: 'layout-template',
    minRole: 'admin',
    status: 'planned',
    phase: 'P1',
    featureFlag: 'FEATURE_COMPARE_TEMPLATES',
  },
  {
    id: 'settings-datasources',
    domain: 'system',
    group: 'system',
    tab: 'settings',
    path: SETTINGS_DATASOURCES_PATH,
    aliases: [],
    label: '数据源管理',
    shortHint: '对象存储、本地目录与数据库连接前缀配置',
    iconKey: 'database',
    minRole: 'admin',
    status: 'active',
    phase: 'implemented',
  },
  {
    id: 'settings-alerts',
    domain: 'system',
    group: 'system',
    tab: 'settings',
    path: SETTINGS_ALERTS_PATH,
    aliases: [],
    label: '告警与通知',
    shortHint: 'SMTP 邮件通道、收件人白名单、阈值告警与批量源 JSON 附件',
    iconKey: 'bell',
    minRole: 'admin',
    status: 'active',
    phase: 'implemented',
  },
  {
    id: 'settings-audit',
    domain: 'system',
    group: 'system',
    tab: 'audit',
    path: SETTINGS_AUDIT_PATH,
    aliases: [],
    label: '操作审计',
    shortHint: '全量归档、跑批、规则与配置变更不可篡改审计轨迹',
    iconKey: 'scroll-text',
    minRole: 'admin',
    status: 'active',
    phase: 'implemented',
  },
  {
    id: 'settings-users',
    domain: 'system',
    path: '/settings/users',
    aliases: [],
    label: '用户与权限',
    shortHint: '用户账号、RBAC 角色与服务账号凭证生命周期管理',
    iconKey: 'users',
    minRole: 'admin',
    status: 'planned',
    phase: 'P1',
    featureFlag: 'FEATURE_USER_ADMIN_CONSOLE',
  },
  {
    id: 'settings-diagnostics',
    domain: 'system',
    group: 'system',
    tab: 'settings',
    path: SETTINGS_DIAGNOSTICS_PATH,
    aliases: [],
    label: '系统诊断',
    shortHint: '活跃对比引擎契约、AI 模型连通性探测与系统状态',
    iconKey: 'activity',
    minRole: 'admin',
    status: 'active',
    phase: 'implemented',
  },
  {
    id: 'settings-general',
    domain: 'system',
    group: 'system',
    tab: 'settings',
    path: SETTINGS_PATH,
    aliases: [],
    label: '系统设置',
    shortHint: 'AI 推理护栏、文件留存清理、工作台默认偏好与全局配置枢纽',
    iconKey: 'settings',
    minRole: 'admin',
    status: 'active',
    phase: 'implemented',
  },

  // 底部辅助：帮助与文档（默认折叠）
  {
    id: 'help-guide',
    domain: 'help',
    group: 'help',
    tab: 'help_guide',
    path: HELP_GUIDE_PATH,
    aliases: [],
    label: '使用指南',
    shortHint: '快速上手、支持格式与键盘快捷键说明',
    iconKey: 'compass',
    minRole: 'viewer',
    status: 'active',
    phase: 'implemented',
  },
  {
    id: 'help-guides',
    domain: 'help',
    group: 'help',
    tab: 'methodology',
    path: HELP_GUIDES_PATH,
    aliases: [],
    label: '实施指南',
    shortHint: '电子保单与文档比对验收方法论及标准操作规程',
    iconKey: 'book-marked',
    minRole: 'viewer',
    status: 'active',
    phase: 'implemented',
  },
  {
    id: 'help-roadmap',
    domain: 'help',
    group: 'help',
    tab: 'roadmap',
    path: ROADMAP_PATH,
    aliases: [],
    label: '更新日志',
    shortHint: '系统版本演进记录与阶段交付清单',
    iconKey: 'history',
    minRole: 'viewer',
    status: 'active',
    phase: 'implemented',
  },
  {
    id: 'help-about',
    domain: 'help',
    group: 'help',
    tab: 'help_about',
    path: HELP_ABOUT_PATH,
    aliases: [],
    label: '关于系统',
    shortHint: '平台版本、协议契约与活跃引擎能力清单',
    iconKey: 'info',
    minRole: 'viewer',
    status: 'active',
    phase: 'implemented',
  },
];

export const ACTIVE_NAVIGATION_ENTRIES: readonly NavigationRegistryEntry[] =
  NAVIGATION_REGISTRY.filter((entry) => entry.status === 'active');

export const PLANNED_NAVIGATION_ENTRIES: readonly NavigationRegistryEntry[] =
  NAVIGATION_REGISTRY.filter((entry) => entry.status === 'planned');

export const ACTIVE_MAIN_GROUPS: readonly SidebarNavGroupId[] = [
  'compare',
  'verify',
  'tasks',
  'quality',
  'system',
];

export const SIDEBAR_GROUP_LABELS: Record<SidebarNavGroupId, string> = {
  compare: '内容对比',
  verify: '业务核验',
  tasks: '任务中心',
  quality: '质量与证据',
  system: '系统管理',
  help: '帮助与文档',
};

export const DEFAULT_SIDEBAR_GROUP_COLLAPSE: Record<SidebarNavGroupId, boolean> = {
  compare: false,
  verify: false,
  tasks: false,
  quality: false,
  system: false,
  help: true, // 帮助与文档默认折叠，保持主导航聚焦高频业务
};

export function resolveNavigationEntryByPath(pathname: string): NavigationRegistryEntry | null {
  const normalized = normalizePath(pathname);
  if (normalized === PRIMARY_CTA_ENTRY.path) {
    return PRIMARY_CTA_ENTRY;
  }
  for (const entry of NAVIGATION_REGISTRY) {
    if (entry.path === normalized || entry.aliases.includes(normalized)) {
      return entry;
    }
  }
  return null;
}

export interface RouteAccessDecision {
  allowed: boolean;
  reason: 'ok' | 'forbidden_role' | 'planned_capability' | 'unknown';
  entry: NavigationRegistryEntry | null;
  requiredRole: NavRole;
}

/**
 * Authoritative client-side route RBAC & capability guard (paired with backend RbacCsrfMiddleware).
 * Prevents non-admin or viewer roles from bypassing sidebar hiding by typing restricted URLs directly.
 */
export function checkRouteAccess(
  pathname: string,
  userRole?: string | null
): RouteAccessDecision {
  const entry = resolveNavigationEntryByPath(pathname);
  if (!entry) {
    return {
      allowed: false,
      reason: 'unknown',
      entry: null,
      requiredRole: 'viewer',
    };
  }
  if (entry.status === 'planned') {
    return {
      allowed: false,
      reason: 'planned_capability',
      entry,
      requiredRole: entry.minRole,
    };
  }
  if (!hasMinRole(userRole, entry.minRole)) {
    return {
      allowed: false,
      reason: 'forbidden_role',
      entry,
      requiredRole: entry.minRole,
    };
  }
  return {
    allowed: true,
    reason: 'ok',
    entry,
    requiredRole: entry.minRole,
  };
}

export function getRouteBreadcrumb(pathname: string): {
  domainLabel: string;
  itemLabel: string;
  description: string;
} {
  const normalized = normalizePath(pathname);
  const entry = resolveNavigationEntryByPath(normalized);
  if (!entry) {
    return {
      domainLabel: '内容对比',
      itemLabel: 'PDF 对比',
      description: '双版 PDF 文本、表格、印章与视觉坐标比对',
    };
  }
  const domain = TARGET_CAPABILITY_DOMAINS.find((d) => d.id === entry.domain);
  const itemLabel =
    normalized === TASKS_HISTORY_PATH ? '最近对比 · 历史记录' : entry.label;
  return {
    domainLabel: domain?.label ?? '工作台',
    itemLabel,
    description: entry.shortHint,
  };
}

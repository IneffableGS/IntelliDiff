import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  FileDiff,
  Plus,
  Image as ImageIcon,
  FileText,
  BookText,
  Code2,
  Braces,
  ShieldCheck,
  Layers,
  ListChecks,
  Clock,
  ClipboardCheck,
  Settings,
  Compass,
  History,
  Info,
  ChevronDown,
  ChevronRight,
  PanelLeftClose,
  PanelLeftOpen,
  X,
} from 'lucide-react';
import {
  COMPARE_CODE_PATH,
  COMPARE_IMAGE_PATH,
  COMPARE_MARKDOWN_PATH,
  COMPARE_NEW_PATH,
  COMPARE_PDF_PATH,
  COMPARE_STRUCTURED_PATH,
  COMPARE_TEXT_PATH,
  HELP_ABOUT_PATH,
  HELP_GUIDE_PATH,
  TASKS_HISTORY_PATH,
  TASKS_PATH,
  VERIFY_POLICY_PATH,
  type WorkbenchTab,
} from '../workbenchRoutes';
import {
  canRoleCreateCompare,
  filterNavItemsByRole,
  type NavRole,
  type SidebarNavGroupId,
} from '../utils/navPolicy';

export interface SidebarNavItem {
  id: string;
  tab: WorkbenchTab;
  path: string;
  label: string;
  shortHint: string;
  icon: React.ComponentType<{ className?: string; strokeWidth?: number }>;
  group: SidebarNavGroupId;
  minRole?: NavRole;
}

export const SIDEBAR_PRIMARY_CTA: SidebarNavItem = {
  id: 'compare-new',
  tab: 'visual',
  path: '/compare/new',
  label: '新建对比',
  shortHint: '自动识别格式、直接粘贴或拖拽对比',
  icon: Plus,
  group: 'compare',
  minRole: 'reviewer',
};

/**
 * Global IntelliDiff navigation inventory.
 * Every menu item maps directly to an active, runnable workspace, engine, or governance module.
 */
export const SIDEBAR_NAV_ITEMS: readonly SidebarNavItem[] = [
  // 内容对比
  {
    id: 'compare-workspace',
    tab: 'visual',
    path: '/',
    label: 'PDF 对比',
    shortHint: '双版 PDF 文本、表格、印章与视觉坐标比对',
    icon: FileDiff,
    group: 'compare',
    minRole: 'reviewer',
  },
  {
    id: 'compare-image',
    tab: 'visual',
    path: '/compare/image',
    label: '图片对比',
    shortHint: 'PNG / JPEG / BMP / TIFF / WebP 视觉差异对比',
    icon: ImageIcon,
    group: 'compare',
    minRole: 'reviewer',
  },
  {
    id: 'compare-text',
    tab: 'visual',
    path: '/compare/text',
    label: '文本对比',
    shortHint: '纯文本行内差异、直接粘贴与空白规范化',
    icon: FileText,
    group: 'compare',
    minRole: 'reviewer',
  },
  {
    id: 'compare-structured',
    tab: 'visual',
    path: '/compare/structured',
    label: '结构化数据',
    shortHint: 'JSON / XML / YAML / CSV 语义节点与主键对比',
    icon: Braces,
    group: 'compare',
    minRole: 'reviewer',
  },
  {
    id: 'compare-markdown',
    tab: 'visual',
    path: '/compare/markdown',
    label: 'Markdown 对比',
    shortHint: '源码 + AST 结构 + 安全沙箱渲染三层对比',
    icon: BookText,
    group: 'compare',
    minRole: 'reviewer',
  },
  {
    id: 'compare-code',
    tab: 'visual',
    path: '/compare/code',
    label: '代码对比',
    shortHint: '11+ 编程语言 AST / 结构与 Token 静态对比',
    icon: Code2,
    group: 'compare',
    minRole: 'reviewer',
  },

  // 业务核验
  {
    id: 'verify-policy',
    tab: 'visual',
    path: '/verify/policy',
    label: '保单核验',
    shortHint: '电子保单核心字段矩阵、附险保障表与 AI 终验',
    icon: ShieldCheck,
    group: 'verify',
    minRole: 'reviewer',
  },
  {
    id: 'batch-jobs',
    tab: 'batch',
    path: '/batch-jobs',
    label: '批量核验',
    shortHint: '对象存储与数据库批量定时/手动跑批核验',
    icon: Layers,
    group: 'verify',
    minRole: 'viewer',
  },

  // 任务中心
  {
    id: 'tasks-manage',
    tab: 'tasks',
    path: '/tasks',
    label: '任务管理',
    shortHint: '统一对比任务检索、状态筛选、恢复与重新比对',
    icon: ListChecks,
    group: 'tasks',
    minRole: 'viewer',
  },
  {
    id: 'tasks-history',
    tab: 'tasks',
    path: '/tasks/history',
    label: '历史记录',
    shortHint: '最近对比历史与待复核任务快速回溯',
    icon: Clock,
    group: 'tasks',
    minRole: 'viewer',
  },
  {
    id: 'verification-records',
    tab: 'reconciliation',
    path: '/verification-records',
    label: '验收台账',
    shortHint: '双轨质量核算、核验明细、归档溯源与报告导出',
    icon: ClipboardCheck,
    group: 'tasks',
    minRole: 'viewer',
  },

  // 系统管理
  {
    id: 'settings',
    tab: 'settings',
    path: '/settings',
    label: '系统设置',
    shortHint: '关注字段、白名单、调度、告警与系统诊断',
    icon: Settings,
    group: 'system',
    minRole: 'admin',
  },

  // 帮助与文档
  {
    id: 'help-guide',
    tab: 'help_guide',
    path: '/help/guide',
    label: '使用指南',
    shortHint: '快速上手、支持格式与键盘快捷键说明',
    icon: Compass,
    group: 'help',
    minRole: 'viewer',
  },
  {
    id: 'roadmap',
    tab: 'roadmap',
    path: '/roadmap',
    label: '更新日志',
    shortHint: '系统版本演进记录与交付清单',
    icon: History,
    group: 'help',
    minRole: 'viewer',
  },
  {
    id: 'help-about',
    tab: 'help_about',
    path: '/help/about',
    label: '关于系统',
    shortHint: '平台版本、协议契约与活跃引擎能力清单',
    icon: Info,
    group: 'help',
    minRole: 'viewer',
  },
];

const GROUP_LABELS: Record<SidebarNavGroupId, string> = {
  compare: '内容对比',
  verify: '业务核验',
  tasks: '任务中心',
  system: '系统管理',
  help: '帮助与文档',
};

const MAIN_GROUPS: readonly SidebarNavGroupId[] = ['compare', 'verify', 'tasks', 'system'];
const GROUPS_STORAGE_KEY = 'intellidiff_sidebar_groups_v1';

function readInitialGroupCollapse(): Record<SidebarNavGroupId, boolean> {
  const defaults: Record<SidebarNavGroupId, boolean> = {
    compare: false,
    verify: false,
    tasks: false,
    system: false,
    help: false,
  };
  if (typeof window === 'undefined') return defaults;
  try {
    const raw = window.localStorage.getItem(GROUPS_STORAGE_KEY);
    if (!raw) return defaults;
    const parsed = JSON.parse(raw) as Partial<Record<SidebarNavGroupId, boolean>>;
    return { ...defaults, ...parsed };
  } catch {
    return defaults;
  }
}

interface SidebarNavProps {
  activeTab: WorkbenchTab;
  routePath: string;
  collapsed: boolean;
  mobileOpen: boolean;
  userRole?: string;
  onToggleCollapsed: () => void;
  onCloseMobile: () => void;
  onNavigate: (item: SidebarNavItem) => void;
}

export const SidebarNav: React.FC<SidebarNavProps> = ({
  activeTab,
  routePath,
  collapsed,
  mobileOpen,
  userRole,
  onToggleCollapsed,
  onCloseMobile,
  onNavigate,
}) => {
  const closeBtnRef = useRef<HTMLButtonElement | null>(null);
  const [groupCollapsed, setGroupCollapsed] = useState<Record<SidebarNavGroupId, boolean>>(
    readInitialGroupCollapse
  );

  const visibleItems = useMemo(
    () => filterNavItemsByRole(SIDEBAR_NAV_ITEMS, userRole),
    [userRole]
  );
  const showPrimaryCta = useMemo(() => canRoleCreateCompare(userRole), [userRole]);

  useEffect(() => {
    if (!mobileOpen) return;
    closeBtnRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onCloseMobile();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [mobileOpen, onCloseMobile]);

  const toggleGroup = (group: SidebarNavGroupId) => {
    setGroupCollapsed((prev) => {
      const next = { ...prev, [group]: !prev[group] };
      try {
        window.localStorage.setItem(GROUPS_STORAGE_KEY, JSON.stringify(next));
      } catch {
        // ignore storage errors
      }
      return next;
    });
  };

  const isItemActive = (item: SidebarNavItem): boolean => {
    if (item.id === 'compare-new') {
      return routePath === COMPARE_NEW_PATH;
    }
    if (item.id === 'compare-workspace') {
      return routePath === '/' || routePath === COMPARE_PDF_PATH;
    }
    if (item.id === 'verify-policy') {
      return routePath === VERIFY_POLICY_PATH;
    }
    if (item.id === 'tasks-manage') {
      return routePath === TASKS_PATH;
    }
    if (item.id === 'tasks-history') {
      return routePath === TASKS_HISTORY_PATH;
    }
    if (item.group === 'compare' || item.group === 'help') {
      return routePath === item.path;
    }
    return activeTab === item.tab;
  };

  const handleSelectItem = (item: SidebarNavItem) => {
    onNavigate(item);
    if (mobileOpen) onCloseMobile();
  };

  const renderGroupSection = (group: SidebarNavGroupId, isCompact: boolean) => {
    const items = visibleItems.filter((it) => it.group === group);
    if (items.length === 0) return null;
    const isGroupClosed = !isCompact && Boolean(groupCollapsed[group]);

    return (
      <div key={group} className="space-y-0.5">
        {!isCompact ? (
          <button
            type="button"
            onClick={() => toggleGroup(group)}
            aria-expanded={!isGroupClosed}
            className="w-full flex items-center justify-between px-2.5 py-1 text-[12px] font-medium tracking-[0.04em] text-ink-400 hover:text-ink-700 transition-colors select-none rounded-[2px]"
          >
            <span className="truncate whitespace-nowrap">{GROUP_LABELS[group]}</span>
            {isGroupClosed ? (
              <ChevronRight className="w-3.5 h-3.5 shrink-0 opacity-75" />
            ) : (
              <ChevronDown className="w-3.5 h-3.5 shrink-0 opacity-75" />
            )}
          </button>
        ) : (
          <div className="mx-2 my-1.5 border-t border-border-subtle/80" aria-hidden="true" />
        )}

        {!isGroupClosed &&
          items.map((item) => {
            const Icon = item.icon;
            const active = isItemActive(item);
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => handleSelectItem(item)}
                aria-current={active ? 'page' : undefined}
                title={isCompact ? `${item.label} — ${item.shortHint}` : item.shortHint}
                className={`wb-sidebar-item ${active ? 'is-active' : ''} ${
                  isCompact ? 'justify-center px-0' : 'px-2.5'
                }`}
              >
                <Icon className="w-[17px] h-[17px] shrink-0" strokeWidth={active ? 2 : 1.75} />
                {!isCompact && (
                  <span className="truncate whitespace-nowrap text-[13.5px] leading-snug">
                    {item.label}
                  </span>
                )}
              </button>
            );
          })}
      </div>
    );
  };

  const renderNavigationBody = (isCompact: boolean) => {
    const ctaActive = isItemActive(SIDEBAR_PRIMARY_CTA);
    const helpItems = visibleItems.filter((it) => it.group === 'help');

    return (
      <div className="flex-1 flex flex-col min-h-0 overflow-hidden">
        {/* Standalone Primary CTA: + 新建对比 */}
        {showPrimaryCta && (
          <div className={`px-2 pt-3 pb-2 shrink-0 ${isCompact ? 'flex justify-center' : ''}`}>
            <button
              type="button"
              onClick={() => handleSelectItem(SIDEBAR_PRIMARY_CTA)}
              aria-current={ctaActive ? 'page' : undefined}
              title={isCompact ? '新建对比 — 自动识别格式、直接粘贴或拖拽对比' : undefined}
              className={`wb-sidebar-cta ${ctaActive ? 'is-active' : ''} ${
                isCompact ? 'w-10 px-0 justify-center' : 'w-full px-3 justify-center'
              }`}
            >
              <Plus className="w-4 h-4 shrink-0" strokeWidth={2.2} />
              {!isCompact && (
                <span className="whitespace-nowrap text-[13.5px] font-medium">新建对比</span>
              )}
            </button>
          </div>
        )}

        {/* Scrollable Primary Groups + Divider + Help Group */}
        <nav
          aria-label="主导航"
          className="wb-sidebar-nav flex-1 overflow-y-auto overflow-x-hidden py-1.5 px-2 space-y-3.5"
        >
          {MAIN_GROUPS.map((group) => renderGroupSection(group, isCompact))}

          {helpItems.length > 0 && (
            <div className="pt-2 border-t border-border-strong/65">
              {renderGroupSection('help', isCompact)}
            </div>
          )}
        </nav>
      </div>
    );
  };

  return (
    <>
      {/* Desktop Non-Overlay Collapsible Sidebar (>= 1024px) */}
      <aside
        aria-label="左侧全局导航"
        data-collapsed={collapsed ? 'true' : 'false'}
        className={`wb-sidebar hidden lg:flex flex-col shrink-0 overflow-x-hidden ${
          collapsed ? 'wb-sidebar-collapsed' : 'wb-sidebar-expanded'
        }`}
      >
        <div
          className={`border-b border-border-strong/75 flex items-center shrink-0 overflow-hidden ${
            collapsed ? 'h-14 justify-center px-2' : 'min-h-[4.75rem] py-2.5 justify-between px-3'
          }`}
        >
          <button
            type="button"
            onClick={() => handleSelectItem(SIDEBAR_NAV_ITEMS[0])}
            className="flex items-center gap-2.5 min-w-0 text-left focus-visible:outline-none rounded-[3px]"
            title="瑞智核芯 • 智核比对（IntelliDiff）多格式内容比对平台"
          >
            <img
              src="/assets/rui-insurance-logo.jpg"
              alt="瑞智核芯"
              className={`w-auto object-contain shrink-0 rounded-[2px] ${
                collapsed ? 'h-10 max-w-[2.75rem]' : 'h-12'
              }`}
            />
            {!collapsed && (
              <span className="wb-sidebar-brand-stack min-w-0 overflow-hidden" aria-label="瑞智核芯 • 智核比对">
                <span className="wb-sidebar-brand-title">瑞智核芯</span>
                <span className="wb-sidebar-brand-line">智核比对</span>
                <span className="wb-sidebar-brand-line wb-sidebar-brand-en">IntelliDiff</span>
              </span>
            )}
          </button>
        </div>

        {renderNavigationBody(collapsed)}

        <div className="border-t border-border-strong/75 p-2 shrink-0">
          <button
            type="button"
            onClick={onToggleCollapsed}
            className={`wb-sidebar-toggle ${collapsed ? 'justify-center px-0' : 'justify-start px-2.5'}`}
            aria-label={collapsed ? '展开左侧导航' : '收起左侧导航'}
            aria-expanded={!collapsed}
            title={collapsed ? '展开导航栏 (快捷键 [)' : '收起导航栏 (快捷键 [)'}
          >
            {collapsed ? (
              <PanelLeftOpen className="w-4 h-4 shrink-0" />
            ) : (
              <span className="inline-flex items-center gap-2 min-w-0">
                <PanelLeftClose className="w-4 h-4 shrink-0" />
                <span className="text-[13px] font-medium whitespace-nowrap truncate">收起导航栏</span>
              </span>
            )}
          </button>
        </div>
      </aside>

      {/* Mobile / Tablet Slide-Over Drawer (< 1024px) */}
      {mobileOpen && (
        <div
          className="fixed inset-0 z-50 lg:hidden flex"
          role="dialog"
          aria-modal="true"
          aria-label="移动导航抽屉"
        >
          <div
            className="fixed inset-0 wb-glass-backdrop"
            onClick={onCloseMobile}
            aria-hidden="true"
          />
          <div className="relative z-10 w-[248px] max-w-[85vw] h-full wb-sidebar flex flex-col shadow-lg">
            <div className="min-h-[4.75rem] py-2.5 border-b border-border-strong/75 px-3 flex items-center justify-between gap-2 shrink-0">
              <div className="flex items-center gap-2.5 min-w-0" aria-label="瑞智核芯 • 智核比对">
                <img
                  src="/assets/rui-insurance-logo.jpg"
                  alt="瑞智核芯"
                  className="h-12 w-auto object-contain shrink-0 rounded-[2px]"
                />
                <span className="wb-sidebar-brand-stack min-w-0 overflow-hidden">
                  <span className="wb-sidebar-brand-title">瑞智核芯</span>
                  <span className="wb-sidebar-brand-line">智核比对</span>
                  <span className="wb-sidebar-brand-line wb-sidebar-brand-en">IntelliDiff</span>
                </span>
              </div>
              <button
                ref={closeBtnRef}
                type="button"
                onClick={onCloseMobile}
                className="p-1.5 rounded-[3px] text-ink-600 hover:text-ink-900 hover:bg-surface-3/70 shrink-0"
                aria-label="关闭导航抽屉"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            {renderNavigationBody(false)}
          </div>
        </div>
      )}
    </>
  );
};

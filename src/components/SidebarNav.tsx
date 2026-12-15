import React, { useEffect, useRef } from 'react';
import {
  FileDiff,
  FilePlus2,
  Image as ImageIcon,
  FileText,
  BookText,
  Code2,
  Braces,
  Layers,
  ClipboardCheck,
  Settings,
  BookOpen,
  History,
  PanelLeftClose,
  PanelLeftOpen,
  X,
} from 'lucide-react';
import type { WorkbenchTab } from '../workbenchRoutes';

export interface SidebarNavItem {
  id: string;
  tab: WorkbenchTab;
  path: string;
  label: string;
  shortHint: string;
  icon: React.ComponentType<{ className?: string; strokeWidth?: number }>;
  group: 'compare' | 'operations' | 'system';
}

/**
 * Phase 2–3 Multi-Format navigation inventory:
 * Every menu item maps directly to an active, runnable comparison engine and viewer.
 */
export const SIDEBAR_NAV_ITEMS: readonly SidebarNavItem[] = [
  {
    id: 'compare-new',
    tab: 'visual',
    path: '/compare/new',
    label: '新建多格式对比',
    shortHint: '自动识别格式并路由至对应引擎',
    icon: FilePlus2,
    group: 'compare',
  },
  {
    id: 'compare-workspace',
    tab: 'visual',
    path: '/',
    label: 'PDF 对比',
    shortHint: '双版 PDF 坐标、表格与印章核验',
    icon: FileDiff,
    group: 'compare',
  },
  {
    id: 'compare-image',
    tab: 'visual',
    path: '/compare/image',
    label: '图片对比',
    shortHint: 'PNG / JPEG / BMP / TIFF / WebP 视觉对比',
    icon: ImageIcon,
    group: 'compare',
  },
  {
    id: 'compare-text',
    tab: 'visual',
    path: '/compare/text',
    label: '文本对比',
    shortHint: '纯文本行内差异、编码与移动块分析',
    icon: FileText,
    group: 'compare',
  },
  {
    id: 'compare-markdown',
    tab: 'visual',
    path: '/compare/markdown',
    label: 'Markdown 对比',
    shortHint: '源码 + AST 结构 + 安全渲染三层对比',
    icon: BookText,
    group: 'compare',
  },
  {
    id: 'compare-code',
    tab: 'visual',
    path: '/compare/code',
    label: '代码对比',
    shortHint: '11+ 编程语言 AST / 结构与 Token 静态对比',
    icon: Code2,
    group: 'compare',
  },
  {
    id: 'compare-structured',
    tab: 'visual',
    path: '/compare/structured',
    label: '结构化数据',
    shortHint: 'JSON / XML / YAML / CSV 语义与主键对比',
    icon: Braces,
    group: 'compare',
  },
  {
    id: 'batch-jobs',
    tab: 'batch',
    path: '/batch-jobs',
    label: '批量任务',
    shortHint: '对象存储定时与手动跑批',
    icon: Layers,
    group: 'operations',
  },
  {
    id: 'verification-records',
    tab: 'reconciliation',
    path: '/verification-records',
    label: '验收台账',
    shortHint: '核验明细、归档文件与分析',
    icon: ClipboardCheck,
    group: 'operations',
  },
  {
    id: 'settings',
    tab: 'settings',
    path: '/settings',
    label: '系统设置',
    shortHint: '关注字段、白名单、调度与告警',
    icon: Settings,
    group: 'system',
  },
  {
    id: 'guides',
    tab: 'methodology',
    path: '/guides',
    label: '实施指南',
    shortHint: '对比方法论与复核操作规范',
    icon: BookOpen,
    group: 'system',
  },
  {
    id: 'roadmap',
    tab: 'roadmap',
    path: '/roadmap',
    label: '更新日志',
    shortHint: '架构演进记录与版本路线',
    icon: History,
    group: 'system',
  },
];

const GROUP_LABELS: Record<SidebarNavItem['group'], string> = {
  compare: '对比工作区',
  operations: '质量与运维',
  system: '系统与文档',
};

interface SidebarNavProps {
  activeTab: WorkbenchTab;
  routePath: string;
  collapsed: boolean;
  mobileOpen: boolean;
  engineStatusText?: string;
  onToggleCollapsed: () => void;
  onCloseMobile: () => void;
  onNavigate: (item: SidebarNavItem) => void;
}

export const SidebarNav: React.FC<SidebarNavProps> = ({
  activeTab,
  routePath,
  collapsed,
  mobileOpen,
  engineStatusText = '引擎能力检查中…',
  onToggleCollapsed,
  onCloseMobile,
  onNavigate,
}) => {
  const closeBtnRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!mobileOpen) return;
    closeBtnRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onCloseMobile();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [mobileOpen, onCloseMobile]);

  const isItemActive = (item: SidebarNavItem): boolean => {
    if (item.group === 'compare') {
      if (item.id === 'compare-workspace') {
        return routePath === '/' || routePath === '/compare/pdf';
      }
      return routePath === item.path;
    }
    return activeTab === item.tab;
  };

  const renderGroups = (isCompact: boolean) => {
    const groups: SidebarNavItem['group'][] = ['compare', 'operations', 'system'];
    return (
      <nav aria-label="主导航" className="flex-1 overflow-y-auto py-3 px-2 space-y-4">
        {groups.map((group) => {
          const items = SIDEBAR_NAV_ITEMS.filter((it) => it.group === group);
          return (
            <div key={group} className="space-y-1">
              {!isCompact ? (
                <div className="px-2.5 pb-1 text-[12px] font-medium tracking-[0.04em] text-ink-400 select-none">
                  {GROUP_LABELS[group]}
                </div>
              ) : (
                <div className="mx-2 my-1.5 border-t border-border-subtle/80" aria-hidden="true" />
              )}
              {items.map((item) => {
                const Icon = item.icon;
                const active = isItemActive(item);
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => {
                      onNavigate(item);
                      if (mobileOpen) onCloseMobile();
                    }}
                    aria-current={active ? 'page' : undefined}
                    title={isCompact ? `${item.label} — ${item.shortHint}` : undefined}
                    className={`wb-sidebar-item ${active ? 'is-active' : ''} ${
                      isCompact ? 'justify-center px-0' : 'px-2.5'
                    }`}
                  >
                    <Icon className="w-[18px] h-[18px] shrink-0" strokeWidth={active ? 2 : 1.75} />
                    {!isCompact && (
                      <span className="truncate text-[14px] leading-snug">{item.label}</span>
                    )}
                  </button>
                );
              })}
            </div>
          );
        })}
      </nav>
    );
  };

  return (
    <>
      {/* Desktop Fixed/Sticky Collapsible Sidebar (>= 1024px) */}
      <aside
        aria-label="左侧全局导航"
        className={`wb-sidebar hidden lg:flex flex-col shrink-0 ${
          collapsed ? 'wb-sidebar-collapsed' : 'wb-sidebar-expanded'
        }`}
      >
        <div
          className={`h-14 border-b border-border-strong/75 flex items-center shrink-0 ${
            collapsed ? 'justify-center px-2' : 'justify-between px-3.5'
          }`}
        >
          <button
            type="button"
            onClick={() => onNavigate(SIDEBAR_NAV_ITEMS[0])}
            className="flex items-center gap-2.5 min-w-0 text-left focus-visible:outline-none rounded-[3px]"
            title="瑞智核芯 • 智核比对（IntelliDiff）多格式内容比对平台"
          >
            <img
              src="/assets/rui-insurance-logo.jpg"
              alt="瑞智核芯"
              className="h-6 w-auto object-contain shrink-0 rounded-[2px]"
            />
            {!collapsed && (
              <span className="min-w-0 flex flex-col">
                <span className="wb-sidebar-brand-title truncate">瑞智核芯</span>
                <span className="text-[12px] text-ink-500 leading-tight truncate">
                  智核比对 · IntelliDiff
                </span>
              </span>
            )}
          </button>
        </div>

        {renderGroups(collapsed)}

        <div className="border-t border-border-strong/75 p-2 shrink-0">
          {!collapsed && (
            <div className="px-2.5 pb-2 text-[12px] text-ink-500 flex items-center justify-between gap-2">
              <span className="truncate" title={engineStatusText}>{engineStatusText}</span>
              <kbd className="wb-kbd text-[12px]" title="按 [ 键折叠/展开左侧导航">
                [
              </kbd>
            </div>
          )}
          <button
            type="button"
            onClick={onToggleCollapsed}
            className={`wb-sidebar-toggle ${collapsed ? 'justify-center px-0' : 'justify-between px-2.5'}`}
            aria-label={collapsed ? '展开左侧导航' : '折叠左侧导航'}
            aria-expanded={!collapsed}
            title={collapsed ? '展开导航 (快捷键 [)' : '折叠导航 (快捷键 [)'}
          >
            {collapsed ? (
              <PanelLeftOpen className="w-4 h-4 shrink-0" />
            ) : (
              <>
                <span className="text-[13px] font-medium">收起导航栏</span>
                <PanelLeftClose className="w-4 h-4 shrink-0" />
              </>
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
            <div className="h-14 border-b border-border-strong/75 px-3.5 flex items-center justify-between gap-2 shrink-0">
              <div className="flex items-center gap-2.5 min-w-0">
                <img
                  src="/assets/rui-insurance-logo.jpg"
                  alt="瑞智核芯"
                  className="h-6 w-auto object-contain shrink-0 rounded-[2px]"
                />
                <span className="wb-sidebar-brand-title truncate">瑞智核芯 • 智核比对</span>
              </div>
              <button
                ref={closeBtnRef}
                type="button"
                onClick={onCloseMobile}
                className="p-1.5 rounded-[3px] text-ink-600 hover:text-ink-900 hover:bg-surface-3/70"
                aria-label="关闭导航抽屉"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            {renderGroups(false)}
          </div>
        </div>
      )}
    </>
  );
};

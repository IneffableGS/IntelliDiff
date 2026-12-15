import React, { useEffect, useState } from 'react';
import { Menu, Maximize2, Minimize2, Search } from 'lucide-react';
import { OpticalDepthBackdrop } from './DirectoryPrimitives';
import { SidebarNav, type SidebarNavItem } from './SidebarNav';
import type { WorkbenchTab } from '../workbenchRoutes';

const SIDEBAR_STORAGE_KEY = 'civs_sidebar_collapsed';

function readInitialCollapsed(): boolean {
  if (typeof window === 'undefined') return false;
  try {
    return window.localStorage.getItem(SIDEBAR_STORAGE_KEY) === '1';
  } catch {
    return false;
  }
}

export interface AppShellStatusBarInfo {
  engineLabel: string;
  formatLabel: string;
  statusText: string;
  durationText?: string;
}

interface AppShellProps {
  activeTab: WorkbenchTab;
  routePath: string;
  breadcrumbGroup: string;
  pageTitle: string;
  userRole?: string;
  fullWidthContent?: boolean;
  showFocusToggle?: boolean;
  focusMode?: boolean;
  onToggleFocusMode?: () => void;
  onOpenCommandPalette?: () => void;
  onNavigate: (item: SidebarNavItem) => void;
  topRightSlot: React.ReactNode;
  statusBar?: AppShellStatusBarInfo | null;
  children: React.ReactNode;
}

/**
 * Reusable 5-Zone IntelliDiff Application Shell (ADR-0002):
 * Zone 1: Left non-overlay collapsible global navigation (`SidebarNav`, 240px / 64px, 220ms smooth transition, `[` shortcut, `<1024px` drawer)
 * Zone 2: Compact 56px sticky contextual top bar (breadcrumb, command palette, focus-mode toggle, operator identity)
 * Zone 3/4: Adaptive center workspace + integrated diff/evidence inspector (synchronized width resize, zero horizontal overflow)
 * Zone 5: Compact bottom status bar
 */
export const AppShell: React.FC<AppShellProps> = ({
  activeTab,
  routePath,
  breadcrumbGroup,
  pageTitle,
  userRole,
  fullWidthContent = false,
  showFocusToggle = false,
  focusMode = false,
  onToggleFocusMode,
  onOpenCommandPalette,
  onNavigate,
  topRightSlot,
  statusBar,
  children,
}) => {
  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(readInitialCollapsed);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const effectiveCollapsed = focusMode || sidebarCollapsed;

  // Notify responsive canvases/charts/viewers after sidebar width transition completes
  useEffect(() => {
    if (typeof window === 'undefined') return;
    const timer = window.setTimeout(() => {
      window.dispatchEvent(new Event('resize'));
    }, 235);
    return () => window.clearTimeout(timer);
  }, [effectiveCollapsed]);

  const toggleSidebar = () => {
    if (focusMode && onToggleFocusMode) {
      onToggleFocusMode();
      setSidebarCollapsed(false);
      try {
        window.localStorage.setItem(SIDEBAR_STORAGE_KEY, '0');
      } catch {
        // ignore storage restrictions
      }
      return;
    }
    setSidebarCollapsed((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem(SIDEBAR_STORAGE_KEY, next ? '1' : '0');
      } catch {
        // ignore storage restrictions
      }
      return next;
    });
  };

  // Global `[` keyboard shortcut to collapse/expand left sidebar & Ctrl/Cmd+K for command palette
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        if (onOpenCommandPalette) {
          e.preventDefault();
          onOpenCommandPalette();
        }
        return;
      }
      if (e.key !== '[' || e.metaKey || e.ctrlKey || e.altKey) return;
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === 'INPUT' ||
          target.tagName === 'TEXTAREA' ||
          target.tagName === 'SELECT' ||
          target.isContentEditable)
      ) {
        return;
      }
      e.preventDefault();
      toggleSidebar();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  });

  return (
    <div
      className={`wb-shell min-h-screen w-full max-w-full overflow-x-clip bg-transparent relative text-ink-700 font-sans antialiased flex ${
        focusMode ? 'wb-focus-mode' : ''
      }`}
    >
      <OpticalDepthBackdrop />

      {/* Zone 1: Left Non-Overlay Collapsible Global Navigation */}
      <SidebarNav
        activeTab={activeTab}
        routePath={routePath}
        collapsed={effectiveCollapsed}
        mobileOpen={mobileMenuOpen}
        userRole={userRole}
        onToggleCollapsed={toggleSidebar}
        onCloseMobile={() => setMobileMenuOpen(false)}
        onNavigate={onNavigate}
      />

      {/* Right Column: Zone 2 (Topbar) + Zone 3/4 (Main Workspace) + Zone 5 (Status Bar) */}
      <div className="wb-shell-main flex-1 min-w-0 flex flex-col min-h-screen">
        {/* Zone 2: Compact Sticky Contextual Top Bar */}
        <header className="wb-shell-topbar sticky top-0 z-30 h-14 px-4 sm:px-6 flex items-center justify-between gap-3 shrink-0">
          <div className="flex items-center gap-2.5 min-w-0">
            <button
              type="button"
              onClick={() => setMobileMenuOpen(true)}
              className="lg:hidden p-1.5 rounded-[3px] text-ink-700 hover:text-ink-900 hover:bg-surface-3/70"
              aria-label="打开导航菜单"
            >
              <Menu className="w-5 h-5" />
            </button>
            <div className="flex items-center gap-2 min-w-0 text-[13.5px]">
              <span className="hidden sm:inline text-ink-500 shrink-0">{breadcrumbGroup}</span>
              <span className="hidden sm:inline text-ink-400 shrink-0" aria-hidden="true">/</span>
              <span className="font-semibold text-ink-900 truncate">{pageTitle}</span>
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {onOpenCommandPalette && (
              <button
                type="button"
                onClick={onOpenCommandPalette}
                className="wb-btn-secondary h-9 px-2.5 text-[12.5px] hidden md:inline-flex items-center gap-2 text-ink-600"
                title="快速跳转功能或工作台 (Ctrl+K)"
              >
                <Search className="w-3.5 h-3.5 text-ink-500" />
                <span>快速跳转</span>
                <kbd className="wb-kbd text-[11px]">Ctrl+K</kbd>
              </button>
            )}
            {showFocusToggle && onToggleFocusMode && (
              <button
                type="button"
                onClick={onToggleFocusMode}
                className={`wb-btn-secondary h-9 px-3 text-[13px] hidden lg:inline-flex items-center gap-1.5 ${
                  focusMode ? 'is-active' : ''
                }`}
                aria-pressed={focusMode}
                title={focusMode ? '退出专注模式并恢复侧栏' : '收起侧栏以最大化对比视口'}
              >
                {focusMode ? <Minimize2 className="w-3.5 h-3.5" /> : <Maximize2 className="w-3.5 h-3.5" />}
                <span>{focusMode ? '退出专注' : '专注模式'}</span>
              </button>
            )}
            {topRightSlot}
          </div>
        </header>

        {/* Zone 3 & 4: Adaptive Main Workspace */}
        <main
          className={`relative flex-1 w-full min-w-0 mx-auto px-4 sm:px-6 lg:px-7 pt-5 pb-12 space-y-6 sm:space-y-7 ${
            fullWidthContent ? 'max-w-[1720px]' : 'max-w-[var(--layout-max-w)]'
          }`}
        >
          {children}
        </main>

        {/* Zone 5: Compact Bottom Status Bar */}
        {statusBar && (
          <footer
            aria-label="工作台状态栏"
            className="wb-shell-statusbar sticky bottom-0 z-20 px-4 sm:px-6 py-2 flex flex-wrap items-center justify-between gap-x-4 gap-y-1 text-[12.5px] text-ink-600 shrink-0"
          >
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 min-w-0">
              <span className="wb-mono text-ink-800 font-medium">{statusBar.formatLabel}</span>
              <span className="text-ink-400" aria-hidden="true">·</span>
              <span className="wb-mono text-ink-600 truncate">{statusBar.engineLabel}</span>
              <span className="text-ink-400" aria-hidden="true">·</span>
              <span className="truncate">{statusBar.statusText}</span>
            </div>
            <div className="flex items-center gap-3 shrink-0">
              {statusBar.durationText && (
                <span className="wb-num text-ink-700">耗时 {statusBar.durationText}</span>
              )}
              <span className="hidden lg:inline text-ink-500">
                <kbd className="wb-kbd">[</kbd> 侧栏 · <kbd className="wb-kbd">Ctrl+K</kbd> 跳转
              </span>
            </div>
          </footer>
        )}
      </div>
    </div>
  );
};

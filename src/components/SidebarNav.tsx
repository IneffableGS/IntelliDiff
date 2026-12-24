import React, {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import {
  Activity,
  Archive,
  BarChart3,
  Bell,
  BookMarked,
  BookOpenCheck,
  BookText,
  Braces,
  CalendarClock,
  ChevronDown,
  ChevronRight,
  ClipboardCheck,
  Code2,
  Compass,
  Database,
  FileCode2,
  FileDiff,
  FileText,
  History,
  Home,
  Image as ImageIcon,
  Info,
  Layers,
  ListChecks,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  ScrollText,
  Settings,
  ShieldCheck,
  SlidersHorizontal,
  X,
} from 'lucide-react';
import {
  COMPARE_CODE_PATH,
  COMPARE_IMAGE_PATH,
  COMPARE_MARKDOWN_PATH,
  COMPARE_NEW_PATH,
  COMPARE_STRUCTURED_PATH,
  COMPARE_TEXT_PATH,
  normalizePath,
  type WorkbenchTab,
} from '../workbenchRoutes';
import {
  ACTIVE_MAIN_GROUPS,
  ACTIVE_NAVIGATION_ENTRIES,
  DEFAULT_SIDEBAR_GROUP_COLLAPSE,
  HOME_ENTRY,
  PRIMARY_CTA_ENTRY,
  SIDEBAR_GROUP_LABELS,
  type NavIconKey,
  type NavigationRegistryEntry,
} from '../config/navigationRegistry';
import {
  canRoleCreateCompare,
  filterNavItemsByRole,
  type NavRole,
  type SidebarNavGroupId,
} from '../utils/navPolicy';
import {
  computeRailMetricsFromRects,
  resolveRailTargetKey,
  type RailMetrics,
} from '../utils/sidebarRailMath';

export interface SidebarNavItem {
  id: string;
  tab: WorkbenchTab;
  path: string;
  aliases?: readonly string[];
  label: string;
  shortHint: string;
  icon: React.ComponentType<{ className?: string; strokeWidth?: number }>;
  group: SidebarNavGroupId;
  minRole?: NavRole;
  allowedRoles?: readonly NavRole[];
}

const ICON_MAP: Record<NavIconKey, React.ComponentType<{ className?: string; strokeWidth?: number }>> = {
  plus: Plus,
  home: Home,
  'layout-dashboard': BarChart3,
  'file-diff': FileDiff,
  image: ImageIcon,
  'file-text': FileText,
  braces: Braces,
  'book-text': BookText,
  code: Code2,
  'file-spreadsheet': FileText,
  'git-compare': FileDiff,
  'shield-check': ShieldCheck,
  'book-open-check': BookOpenCheck,
  scale: ShieldCheck,
  briefcase: ShieldCheck,
  'list-checks': ListChecks,
  layers: Layers,
  'calendar-clock': CalendarClock,
  inbox: ListChecks,
  'check-square': ClipboardCheck,
  'alert-triangle': Activity,
  'bar-chart': BarChart3,
  'clipboard-check': ClipboardCheck,
  'file-code': FileCode2,
  archive: Archive,
  sliders: SlidersHorizontal,
  'layout-template': SlidersHorizontal,
  database: Database,
  bell: Bell,
  'scroll-text': ScrollText,
  users: Settings,
  activity: Activity,
  settings: Settings,
  compass: Compass,
  'book-marked': BookMarked,
  history: History,
  info: Info,
};

/** Explicit active multi-format route manifest aligned with Phase 2–3 governance contract. */
export const ACTIVE_FORMAT_ROUTES = [
  COMPARE_NEW_PATH,
  '/compare/new',
  COMPARE_IMAGE_PATH,
  '/compare/image',
  COMPARE_TEXT_PATH,
  '/compare/text',
  COMPARE_MARKDOWN_PATH,
  '/compare/markdown',
  COMPARE_CODE_PATH,
  '/compare/code',
  COMPARE_STRUCTURED_PATH,
  '/compare/structured',
] as const;

function toSidebarItem(entry: NavigationRegistryEntry): SidebarNavItem {
  return {
    id: entry.id,
    tab: entry.tab ?? 'visual',
    path: entry.path,
    aliases: entry.aliases,
    label: entry.label,
    shortHint: entry.shortHint,
    icon: ICON_MAP[entry.iconKey] ?? FileDiff,
    group: entry.group ?? 'compare',
    minRole: entry.minRole,
    allowedRoles: entry.allowedRoles,
  };
}

export const SIDEBAR_PRIMARY_CTA: SidebarNavItem = toSidebarItem(PRIMARY_CTA_ENTRY);
export const SIDEBAR_HOME_ITEM: SidebarNavItem = toSidebarItem(HOME_ENTRY);

/**
 * Global IntelliDiff navigation inventory derived directly from the single
 * authoritative `navigationRegistry.ts` (strictly active, real-backed items;
 * omits entries marked `hiddenInSidebar` such as `/tasks` folded into topbar drawer).
 */
export const SIDEBAR_NAV_ITEMS: readonly SidebarNavItem[] = ACTIVE_NAVIGATION_ENTRIES.filter(
  (entry) => !entry.hiddenInSidebar
).map(toSidebarItem);

const GROUPS_STORAGE_KEY = 'intellidiff_sidebar_groups_v2';

function readInitialGroupCollapse(): Record<SidebarNavGroupId, boolean> {
  const defaults: Record<SidebarNavGroupId, boolean> = { ...DEFAULT_SIDEBAR_GROUP_COLLAPSE };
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

interface CompactTooltipState {
  label: string;
  hint?: string;
  top: number;
  left: number;
}

interface SidebarNavRailBodyProps {
  visibleItems: readonly SidebarNavItem[];
  showPrimaryCta: boolean;
  isCompact: boolean;
  groupCollapsed: Record<SidebarNavGroupId, boolean>;
  isItemActive: (item: SidebarNavItem) => boolean;
  onToggleGroup: (group: SidebarNavGroupId) => void;
  onSelectItem: (item: SidebarNavItem) => void;
  onShowTooltip?: (el: HTMLElement, label: string, hint?: string) => void;
  onHideTooltip?: () => void;
}

/**
 * Scrollable sidebar navigation body hosting the Dynamic Vertical Light Rail
 * (adapted from Uiverse.io by june7011 - https://uiverse.io/june7011/kind-donkey-56,
 * MIT License, Copyright (c) Smit-Prajapati (Smit Prajapati), june7011 (Qihai)).
 *
 * The rail track & luminous glider live inside the scrollable inner container so
 * scroll movement stays 100% locked at native compositor speed with zero JS scroll listeners.
 */
const SidebarNavRailBody: React.FC<SidebarNavRailBodyProps> = ({
  visibleItems,
  showPrimaryCta,
  isCompact,
  groupCollapsed,
  isItemActive,
  onToggleGroup,
  onSelectItem,
  onShowTooltip,
  onHideTooltip,
}) => {
  const innerRef = useRef<HTMLDivElement | null>(null);
  const nodeMapRef = useRef<Map<string, HTMLButtonElement>>(new Map());
  const hasMeasuredRef = useRef(false);

  const [railAnimated, setRailAnimated] = useState(false);
  const [railMetrics, setRailMetrics] = useState<RailMetrics>({
    top: 0,
    height: 0,
    visible: false,
    targetKey: null,
  });

  const ctaActive = isItemActive(SIDEBAR_PRIMARY_CTA);
  const activeItem = useMemo(
    () => visibleItems.find((it) => isItemActive(it)) ?? null,
    [visibleItems, isItemActive]
  );

  const targetKey = useMemo(
    () =>
      resolveRailTargetKey({
        activeItem,
        ctaActive,
        isCompact,
        groupCollapsed,
      }),
    [activeItem, ctaActive, isCompact, groupCollapsed]
  );

  const registerNode = useCallback(
    (key: string) => (el: HTMLButtonElement | null) => {
      if (el) {
        nodeMapRef.current.set(key, el);
      } else {
        nodeMapRef.current.delete(key);
      }
    },
    []
  );

  const measureRail = useCallback(() => {
    const containerEl = innerRef.current;
    const targetEl = targetKey ? nodeMapRef.current.get(targetKey) ?? null : null;
    const next = computeRailMetricsFromRects(
      containerEl ? containerEl.getBoundingClientRect() : null,
      targetEl ? targetEl.getBoundingClientRect() : null,
      targetKey
    );
    setRailMetrics((prev) => {
      if (
        prev.top === next.top &&
        prev.height === next.height &&
        prev.visible === next.visible &&
        prev.targetKey === next.targetKey
      ) {
        return prev;
      }
      return next;
    });
  }, [targetKey]);

  // Synchronously recalculate rail coordinates on route, collapse, or group fold changes
  useLayoutEffect(() => {
    measureRail();
    if (!hasMeasuredRef.current) {
      hasMeasuredRef.current = true;
      const raf = window.requestAnimationFrame(() => setRailAnimated(true));
      return () => window.cancelAnimationFrame(raf);
    }
    return undefined;
  }, [measureRail, isCompact, groupCollapsed, visibleItems]);

  // Keep rail locked during sidebar width transitions, font reflow, or viewport resize
  useEffect(() => {
    const innerEl = innerRef.current;
    if (!innerEl) return;

    const handleResize = () => measureRail();
    window.addEventListener('resize', handleResize, { passive: true });

    let ro: ResizeObserver | null = null;
    if (typeof ResizeObserver !== 'undefined') {
      ro = new ResizeObserver(handleResize);
      ro.observe(innerEl);
    }

    // Re-measure right after the 220ms desktop sidebar width transition settles
    const settleTimer = window.setTimeout(handleResize, 240);

    return () => {
      window.removeEventListener('resize', handleResize);
      ro?.disconnect();
      window.clearTimeout(settleTimer);
    };
  }, [measureRail, isCompact]);

  const homeItem = useMemo(
    () => visibleItems.find((it) => it.id === SIDEBAR_HOME_ITEM.id) ?? null,
    [visibleItems]
  );
  const helpItems = useMemo(
    () => visibleItems.filter((it) => it.group === 'help'),
    [visibleItems]
  );

  const renderGroupSection = (group: SidebarNavGroupId) => {
    const items = visibleItems.filter((it) => it.group === group);
    if (items.length === 0) return null;
    const isGroupClosed = !isCompact && Boolean(groupCollapsed[group]);
    const groupHasActive = activeItem?.group === group && !ctaActive;

    return (
      <div key={group} className="wb-sidebar-group" data-nav-group={group}>
        {!isCompact ? (
          <button
            ref={registerNode(`group:${group}`)}
            type="button"
            onClick={() => onToggleGroup(group)}
            aria-expanded={!isGroupClosed}
            data-group-active={isGroupClosed && groupHasActive ? 'true' : 'false'}
            className={`wb-sidebar-group-btn ${
              isGroupClosed && groupHasActive ? 'is-collapsed-active' : ''
            }`}
          >
            <span className="truncate whitespace-nowrap">{SIDEBAR_GROUP_LABELS[group]}</span>
            {isGroupClosed ? (
              <ChevronRight className="w-3.5 h-3.5 shrink-0 opacity-70" strokeWidth={1.8} />
            ) : (
              <ChevronDown className="w-3.5 h-3.5 shrink-0 opacity-70" strokeWidth={1.8} />
            )}
          </button>
        ) : (
          <div className="wb-sidebar-compact-divider" aria-hidden="true" />
        )}

        {!isGroupClosed && (
          <div className="wb-sidebar-group-list">
            {items.map((item) => {
              const Icon = item.icon;
              const active = isItemActive(item);
              return (
                <button
                  key={item.id}
                  ref={registerNode(`item:${item.id}`)}
                  type="button"
                  onClick={() => onSelectItem(item)}
                  onMouseEnter={(e) =>
                    isCompact && onShowTooltip?.(e.currentTarget, item.label, item.shortHint)
                  }
                  onMouseLeave={() => isCompact && onHideTooltip?.()}
                  onFocus={(e) =>
                    isCompact && onShowTooltip?.(e.currentTarget, item.label, item.shortHint)
                  }
                  onBlur={() => isCompact && onHideTooltip?.()}
                  aria-current={active ? 'page' : undefined}
                  title={isCompact ? item.label : item.shortHint}
                  data-nav-id={item.id}
                  className={`wb-sidebar-item ${active ? 'is-active' : ''} ${
                    isCompact ? 'wb-sidebar-item-compact' : ''
                  }`}
                >
                  <Icon
                    className="wb-sidebar-item-icon w-[16.5px] h-[16.5px] shrink-0"
                    strokeWidth={active ? 2.05 : 1.7}
                  />
                  {!isCompact && (
                    <span className="wb-sidebar-item-label truncate whitespace-nowrap">
                      {item.label}
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="relative z-10 flex-1 flex flex-col min-h-0 overflow-hidden">
      {/* Standalone Primary CTA: + 新建对比 */}
      {showPrimaryCta && (
        <div className={`wb-sidebar-cta-wrap shrink-0 ${isCompact ? 'is-compact' : ''}`}>
          <button
            type="button"
            onClick={() => onSelectItem(SIDEBAR_PRIMARY_CTA)}
            onMouseEnter={(e) =>
              isCompact &&
              onShowTooltip?.(
                e.currentTarget,
                SIDEBAR_PRIMARY_CTA.label,
                SIDEBAR_PRIMARY_CTA.shortHint
              )
            }
            onMouseLeave={() => isCompact && onHideTooltip?.()}
            onFocus={(e) =>
              isCompact &&
              onShowTooltip?.(
                e.currentTarget,
                SIDEBAR_PRIMARY_CTA.label,
                SIDEBAR_PRIMARY_CTA.shortHint
              )
            }
            onBlur={() => isCompact && onHideTooltip?.()}
            aria-current={ctaActive ? 'page' : undefined}
            title={isCompact ? '新建对比 — 自动识别格式、直接粘贴或拖拽对比' : undefined}
            className={`wb-sidebar-cta ${ctaActive ? 'is-active' : ''} ${
              isCompact ? 'is-compact' : ''
            }`}
          >
            <Plus className="w-4 h-4 shrink-0" strokeWidth={2.2} />
            {!isCompact && (
              <span className="whitespace-nowrap text-[13.5px] font-medium tracking-[0.02em]">
                新建对比
              </span>
            )}
          </button>
        </div>
      )}

      {/* Scrollable Navigation Groups + Continuous Vertical Light Rail */}
      <nav
        aria-label="主导航"
        className="wb-sidebar-nav flex-1 overflow-y-auto overflow-x-hidden"
      >
        <div
          ref={innerRef}
          className={`wb-sidebar-nav-inner ${isCompact ? 'is-compact' : ''} ${
            railAnimated ? 'is-rail-animated' : ''
          }`}
        >
          {/* Baseline Vertical Guide Track + Dynamic Luminous Glider */}
          <div className="wb-sidebar-rail-track" aria-hidden="true">
            <div
              className={`wb-sidebar-rail-glider ${railMetrics.visible ? 'is-visible' : ''}`}
              data-rail-target={railMetrics.targetKey ?? ''}
              data-rail-visible={railMetrics.visible ? 'true' : 'false'}
              data-rail-y={railMetrics.top}
              data-rail-h={railMetrics.height}
              style={{
                transform: `translate3d(0, ${railMetrics.top}px, 0)`,
                height: `${railMetrics.height}px`,
              }}
            />
          </div>

          <div className="wb-sidebar-groups">
            {/* Standalone top-level Home entry (directly below + 新建对比, above 内容对比) */}
            {homeItem && (() => {
              const HomeIcon = homeItem.icon;
              const homeActive = isItemActive(homeItem);
              return (
                <div className="wb-sidebar-home-section">
                  <button
                    ref={registerNode(`item:${homeItem.id}`)}
                    type="button"
                    onClick={() => onSelectItem(homeItem)}
                    onMouseEnter={(e) =>
                      isCompact && onShowTooltip?.(e.currentTarget, homeItem.label, homeItem.shortHint)
                    }
                    onMouseLeave={() => isCompact && onHideTooltip?.()}
                    onFocus={(e) =>
                      isCompact && onShowTooltip?.(e.currentTarget, homeItem.label, homeItem.shortHint)
                    }
                    onBlur={() => isCompact && onHideTooltip?.()}
                    aria-current={homeActive ? 'page' : undefined}
                    title={isCompact ? homeItem.label : homeItem.shortHint}
                    data-nav-id={homeItem.id}
                    className={`wb-sidebar-item wb-sidebar-item-home ${homeActive ? 'is-active' : ''} ${
                      isCompact ? 'wb-sidebar-item-compact' : ''
                    }`}
                  >
                    <HomeIcon
                      className="wb-sidebar-item-icon w-[16.5px] h-[16.5px] shrink-0"
                      strokeWidth={homeActive ? 2.05 : 1.7}
                    />
                    {!isCompact && (
                      <span className="wb-sidebar-item-label truncate whitespace-nowrap font-medium">
                        {homeItem.label}
                      </span>
                    )}
                  </button>
                  {isCompact && <div className="wb-sidebar-compact-divider" aria-hidden="true" />}
                </div>
              );
            })()}

            {ACTIVE_MAIN_GROUPS.map((group) => renderGroupSection(group))}

            {helpItems.length > 0 && (
              <div className="wb-sidebar-help-section">{renderGroupSection('help')}</div>
            )}
          </div>
        </div>
      </nav>
    </div>
  );
};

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
  const [compactTooltip, setCompactTooltip] = useState<CompactTooltipState | null>(null);
  const [brandHovered, setBrandHovered] = useState(false);

  const visibleItems = useMemo(
    () => filterNavItemsByRole(SIDEBAR_NAV_ITEMS, userRole),
    [userRole]
  );
  const showPrimaryCta = useMemo(() => canRoleCreateCompare(userRole), [userRole]);

  const normalizedRoute = useMemo(() => normalizePath(routePath), [routePath]);

  const isItemActive = useCallback(
    (item: SidebarNavItem): boolean => {
      if (item.path === normalizedRoute) return true;
      if (item.aliases?.includes(normalizedRoute)) return true;
      return false;
    },
    [normalizedRoute]
  );

  // Auto-expand the domain group containing the newly navigated route (e.g. via Ctrl+K or deep link)
  useEffect(() => {
    const matched = visibleItems.find((it) => isItemActive(it));
    if (!matched) return;
    setGroupCollapsed((prev) => {
      if (!prev[matched.group]) return prev;
      const next = { ...prev, [matched.group]: false };
      try {
        window.localStorage.setItem(GROUPS_STORAGE_KEY, JSON.stringify(next));
      } catch {
        // ignore storage errors
      }
      return next;
    });
  }, [normalizedRoute, visibleItems, isItemActive]);

  // Dismiss compact tooltip & hover state whenever sidebar expands/collapses
  useEffect(() => {
    setBrandHovered(false);
    if (!collapsed) {
      setCompactTooltip(null);
    }
  }, [collapsed]);

  useEffect(() => {
    if (!mobileOpen) return;
    closeBtnRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onCloseMobile();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [mobileOpen, onCloseMobile]);

  const toggleGroup = useCallback((group: SidebarNavGroupId) => {
    setGroupCollapsed((prev) => {
      const next = { ...prev, [group]: !prev[group] };
      try {
        window.localStorage.setItem(GROUPS_STORAGE_KEY, JSON.stringify(next));
      } catch {
        // ignore storage errors
      }
      return next;
    });
  }, []);

  const handleSelectItem = useCallback(
    (item: SidebarNavItem) => {
      setCompactTooltip(null);
      onNavigate(item);
      if (mobileOpen) onCloseMobile();
    },
    [mobileOpen, onCloseMobile, onNavigate]
  );

  const handleShowTooltip = useCallback(
    (el: HTMLElement, label: string, hint?: string) => {
      const rect = el.getBoundingClientRect();
      setCompactTooltip({
        label,
        hint,
        top: Math.round(rect.top + rect.height * 0.5),
        left: Math.round(rect.right + 10),
      });
    },
    []
  );

  const handleHideTooltip = useCallback(() => {
    setCompactTooltip(null);
  }, []);

  // Keep activeTab referenced cleanly for callers passing it
  void activeTab;

  return (
    <>
      {/* Desktop Non-Overlay Collapsible Precision Glass Sidebar (>= 1024px) */}
      <aside
        aria-label="左侧全局导航"
        data-collapsed={collapsed ? 'true' : 'false'}
        className={`wb-sidebar hidden lg:flex flex-col shrink-0 overflow-x-hidden ${
          collapsed ? 'wb-sidebar-collapsed' : 'wb-sidebar-expanded'
        }`}
      >
        {/* Top Brand Lockup — Expanded 3-row architectural layout; Collapsed hover-to-expand */}
        <div
          className={`wb-sidebar-brand relative z-10 shrink-0 ${
            collapsed
              ? 'h-14 flex items-center justify-center px-1.5'
              : 'px-3.5 pt-3.5 pb-3 flex flex-col gap-2.5'
          }`}
        >
          {collapsed ? (
            <button
              type="button"
              onClick={() => {
                setBrandHovered(false);
                handleHideTooltip();
                onToggleCollapsed();
              }}
              onMouseEnter={() => {
                setBrandHovered(true);
              }}
              onMouseLeave={() => {
                setBrandHovered(false);
              }}
              onFocus={() => {
                setBrandHovered(true);
              }}
              onBlur={() => {
                setBrandHovered(false);
              }}
              className={`wb-sidebar-brand-btn w-11 h-10 flex items-center justify-center text-ink-700 hover:text-brand-700 hover:bg-brand-600/8 transition-colors focus-visible:outline-none ${
                brandHovered ? 'bg-brand-600/8 text-brand-700' : ''
              }`}
              aria-label="打开边栏"
              aria-expanded={false}
            >
              {brandHovered ? (
                <PanelLeftOpen className="w-[18px] h-[18px] shrink-0" strokeWidth={1.8} />
              ) : (
                <img
                  src="/assets/rui-insurance-mark.svg"
                  width={256}
                  height={145}
                  alt="瑞众保险"
                  className="wb-sidebar-logo w-[44px] h-auto object-contain shrink-0"
                />
              )}
            </button>
          ) : (
            <>
              {/* Row 1: Official full-width horizontal company logo (click navigates to Home) */}
              <button
                type="button"
                onClick={() => handleSelectItem(SIDEBAR_HOME_ITEM)}
                className="wb-sidebar-logo-btn block w-full text-left focus-visible:outline-none"
                aria-label="瑞智核芯 • 智核比对 — 返回首页"
                title="返回首页"
              >
                <img
                  src="/assets/rui-insurance-logo.svg"
                  width={663}
                  height={145}
                  alt="瑞众保险"
                  className="wb-sidebar-logo block w-full h-auto max-w-[212px] object-contain"
                />
              </button>

              {/* Row 2 & 3: Brand wordmark stack on left + standalone collapse icon button vertically centered on right */}
              <div className="flex items-center justify-between gap-1.5 min-w-0">
                <div className="wb-sidebar-brand-stack min-w-0">
                  <span className="wb-sidebar-brand-title">瑞智核芯·智核比对</span>
                  <span className="wb-sidebar-brand-line wb-sidebar-brand-en">IntelliDiff</span>
                </div>
                <button
                  type="button"
                  onClick={onToggleCollapsed}
                  aria-label="收起侧边栏"
                  aria-expanded={true}
                  title="收起侧边栏"
                  className="wb-sidebar-collapse-btn shrink-0"
                >
                  <PanelLeftClose className="w-[15px] h-[15px] shrink-0" strokeWidth={1.75} />
                </button>
              </div>
            </>
          )}
        </div>

        <SidebarNavRailBody
          visibleItems={visibleItems}
          showPrimaryCta={showPrimaryCta}
          isCompact={collapsed}
          groupCollapsed={groupCollapsed}
          isItemActive={isItemActive}
          onToggleGroup={toggleGroup}
          onSelectItem={handleSelectItem}
          onShowTooltip={handleShowTooltip}
          onHideTooltip={handleHideTooltip}
        />

      </aside>

      {/* Fixed Right-Angle Architectural Tooltip for Collapsed Icon Rail (never clipped by overflow) */}
      {collapsed && compactTooltip && (
        <div
          role="tooltip"
          className="wb-sidebar-tooltip fixed z-[60] pointer-events-none hidden lg:block"
          style={{
            top: `${compactTooltip.top}px`,
            left: `${compactTooltip.left}px`,
          }}
        >
          <div className="text-[13px] font-medium text-ink-900 whitespace-nowrap">
            {compactTooltip.label}
          </div>
          {compactTooltip.hint && (
            <div className="text-[11.5px] text-ink-600 mt-0.5 max-w-[220px] leading-snug">
              {compactTooltip.hint}
            </div>
          )}
        </div>
      )}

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
          <div className="relative z-10 w-[248px] max-w-[85vw] h-full wb-sidebar wb-sidebar-drawer flex flex-col">
            <div className="wb-sidebar-brand relative z-10 px-3.5 pt-3.5 pb-3 flex flex-col gap-2.5 shrink-0">
              <button
                type="button"
                onClick={() => handleSelectItem(SIDEBAR_HOME_ITEM)}
                className="wb-sidebar-logo-btn block w-full text-left focus-visible:outline-none"
                aria-label="瑞智核芯 • 智核比对 — 返回首页"
              >
                <img
                  src="/assets/rui-insurance-logo.svg"
                  width={663}
                  height={145}
                  alt="瑞众保险"
                  className="wb-sidebar-logo block w-full h-auto max-w-[220px] object-contain"
                />
              </button>
              <div className="flex items-center justify-between gap-2 min-w-0">
                <div className="wb-sidebar-brand-stack min-w-0">
                  <span className="wb-sidebar-brand-title">瑞智核芯·智核比对</span>
                  <span className="wb-sidebar-brand-line wb-sidebar-brand-en">IntelliDiff</span>
                </div>
                <button
                  ref={closeBtnRef}
                  type="button"
                  onClick={onCloseMobile}
                  className="wb-sidebar-close-btn w-7 h-7 flex items-center justify-center text-ink-600 hover:text-ink-900 shrink-0"
                  aria-label="关闭导航抽屉"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </div>
            <SidebarNavRailBody
              visibleItems={visibleItems}
              showPrimaryCta={showPrimaryCta}
              isCompact={false}
              groupCollapsed={groupCollapsed}
              isItemActive={isItemActive}
              onToggleGroup={toggleGroup}
              onSelectItem={handleSelectItem}
            />
          </div>
        </div>
      )}
    </>
  );
};

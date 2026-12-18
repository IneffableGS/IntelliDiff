/**
 * Pure geometry & active-target resolution for the IntelliDiff vertical
 * Dynamic Light Rail sidebar navigation system.
 *
 * Keeps rail positioning 100% data-driven (zero hardcoded menu counts or
 * nth-of-type CSS selectors), supporting cross-group switches, group folding,
 * sidebar collapse/expand, RBAC-filtered lists, and standalone CTA activation.
 */

import type { SidebarNavGroupId } from './navPolicy';

export interface RailNavItemDescriptor {
  id: string;
  group: SidebarNavGroupId;
}

export interface RailMetrics {
  /** Top offset in px relative to the scrollable nav inner container. */
  top: number;
  /** Height in px matching the active menu button (or collapsed group header). */
  height: number;
  /** Whether the luminous rail glider should be visible. */
  visible: boolean;
  /** Key of the DOM element currently tracked (e.g., 'item:compare-workspace' or 'group:tasks'). */
  targetKey: string | null;
}

/**
 * Resolves which DOM key the vertical light rail should anchor to.
 *
 * - If the standalone primary CTA (`compare-new`) is active, returns `null` so
 *   the rail softly fades out instead of showing a stale item highlight.
 * - If the active item lives inside a currently collapsed group (in expanded
 *   sidebar mode), anchors smoothly onto that group's header button so the user
 *   always retains clear orientation.
 * - Otherwise anchors directly to the active item button.
 */
export function resolveRailTargetKey(params: {
  activeItem: RailNavItemDescriptor | null;
  ctaActive: boolean;
  isCompact: boolean;
  groupCollapsed: Readonly<Partial<Record<SidebarNavGroupId, boolean>>>;
}): string | null {
  const { activeItem, ctaActive, isCompact, groupCollapsed } = params;
  if (ctaActive || !activeItem) {
    return null;
  }
  if (!isCompact && Boolean(groupCollapsed[activeItem.group])) {
    return `group:${activeItem.group}`;
  }
  return `item:${activeItem.id}`;
}

export interface RectLike {
  top: number;
  height: number;
}

/**
 * Computes exact vertical rail offset & height from container and target rects.
 * Clamps invalid or zero-height rects cleanly to `visible: false`.
 */
export function computeRailMetricsFromRects(
  containerRect: RectLike | null,
  targetRect: RectLike | null,
  targetKey: string | null
): RailMetrics {
  if (!containerRect || !targetRect || !targetKey || targetRect.height <= 0) {
    return {
      top: 0,
      height: 0,
      visible: false,
      targetKey: null,
    };
  }

  const top = Math.max(0, Math.round((targetRect.top - containerRect.top) * 100) / 100);
  const height = Math.max(20, Math.round(targetRect.height * 100) / 100);

  return {
    top,
    height,
    visible: true,
    targetKey,
  };
}

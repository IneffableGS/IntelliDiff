export type NavRole = 'viewer' | 'reviewer' | 'admin';

export type SidebarNavGroupId = 'compare' | 'verify' | 'tasks' | 'system' | 'help';

export interface RoleGatedNavItem {
  id: string;
  group: SidebarNavGroupId;
  minRole?: NavRole;
}

const ROLE_RANK: Record<NavRole, number> = {
  viewer: 1,
  reviewer: 2,
  admin: 3,
};

export function normalizeNavRole(role?: string | null): NavRole {
  const r = (role || '').trim().toLowerCase();
  if (r === 'admin') return 'admin';
  if (r === 'viewer') return 'viewer';
  return 'reviewer';
}

export function hasMinRole(userRole: string | null | undefined, minRole: NavRole = 'viewer'): boolean {
  const current = normalizeNavRole(userRole);
  return ROLE_RANK[current] >= ROLE_RANK[minRole];
}

export function canRoleCreateCompare(userRole?: string | null): boolean {
  return hasMinRole(userRole, 'reviewer');
}

export function filterNavItemsByRole<T extends RoleGatedNavItem>(
  items: readonly T[],
  userRole?: string | null
): T[] {
  return items.filter((item) => hasMinRole(userRole, item.minRole ?? 'viewer'));
}

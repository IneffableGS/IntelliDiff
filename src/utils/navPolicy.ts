export type NavRole = 'viewer' | 'reviewer' | 'auditor' | 'admin';

/** Active sidebar navigation groups currently backed by real implemented capabilities. */
export type SidebarNavGroupId = 'home' | 'compare' | 'verify' | 'tasks' | 'quality' | 'system' | 'help';

/** Full enterprise 7-domain + auxiliary Help taxonomy (ADR-0003). */
export type TargetCapabilityDomainId =
  | 'overview'
  | 'compare'
  | 'verify'
  | 'tasks'
  | 'review'
  | 'quality'
  | 'system'
  | 'help';

export interface RoleGatedNavItem {
  id: string;
  group: SidebarNavGroupId;
  minRole?: NavRole;
  /** Optional explicit role whitelist for orthogonal roles (e.g. auditor + admin). */
  allowedRoles?: readonly NavRole[];
}

export function normalizeNavRole(role?: string | null): NavRole {
  const r = (role || '').trim().toLowerCase();
  if (r === 'admin') return 'admin';
  if (r === 'reviewer') return 'reviewer';
  if (r === 'auditor') return 'auditor';
  return 'viewer';
}

export function hasMinRole(userRole: string | null | undefined, minRole: NavRole = 'viewer'): boolean {
  const current = normalizeNavRole(userRole);
  if (current === 'admin') return true;
  if (minRole === 'viewer') return true;
  if (minRole === 'reviewer') return current === 'reviewer';
  if (minRole === 'auditor') return current === 'auditor';
  return false;
}

export function hasRoleAccess(
  userRole: string | null | undefined,
  minRole: NavRole = 'viewer',
  allowedRoles?: readonly NavRole[]
): boolean {
  const current = normalizeNavRole(userRole);
  if (allowedRoles && allowedRoles.length > 0) {
    return allowedRoles.includes(current);
  }
  return hasMinRole(current, minRole);
}

export function canRoleCreateCompare(userRole?: string | null): boolean {
  return hasMinRole(userRole, 'reviewer');
}

export function filterNavItemsByRole<T extends RoleGatedNavItem>(
  items: readonly T[],
  userRole?: string | null
): T[] {
  return items.filter((item) => hasRoleAccess(userRole, item.minRole ?? 'viewer', item.allowedRoles));
}

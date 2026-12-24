import type { FormatFamily } from './types/unifiedCompare';

export const LOGIN_PATH = '/login';

// 01 首页（统一工作门户）
export const HOME_PATH = '/';
export const HOME_ALIAS_PATH = '/home';
export const OVERVIEW_ALIAS_PATH = '/overview';

// 02 内容对比
export const COMPARE_NEW_PATH = '/compare/new';
export const COMPARE_PDF_PATH = '/compare/pdf';
export const COMPARE_IMAGE_PATH = '/compare/image';
export const COMPARE_TEXT_PATH = '/compare/text';
export const COMPARE_MARKDOWN_PATH = '/compare/markdown';
export const COMPARE_CODE_PATH = '/compare/code';
export const COMPARE_STRUCTURED_PATH = '/compare/structured';

// 03 业务核验
export const VERIFY_POLICY_PATH = '/verify/policy';
export const VERIFY_MANUAL_PATH = '/verify/manual';

// 04 任务中心
export const TASKS_PATH = '/tasks';
export const TASKS_HISTORY_PATH = '/tasks/history';
export const TASKS_BATCH_PATH = '/tasks/batch';
export const BATCH_JOBS_PATH = '/batch-jobs';
export const TASKS_SCHEDULES_PATH = '/tasks/schedules';

// 06 质量与证据
export const QUALITY_ANALYTICS_PATH = '/quality/analytics';
export const ANALYTICS_ALIAS_PATH = '/analytics';
export const VERIFICATION_RECORDS_PATH = '/verification-records';
export const REPORTS_PATH = '/reports';
/** 多份归档证据导出报告前端 HTML 预览页（兼容旧路径）。 */
export const REPORT_PREVIEW_PATH = '/report-preview';
export const EVIDENCE_PATH = '/evidence';
/** Legacy「合同文件」入口；兼容映射到证据与归档文件视图。 */
export const CONTRACTS_ALIAS_PATH = '/contracts';

// 07 系统管理
export const SETTINGS_PATH = '/settings';
export const SETTINGS_RULES_PATH = '/settings/rules';
export const SETTINGS_DATASOURCES_PATH = '/settings/datasources';
export const SETTINGS_ALERTS_PATH = '/settings/alerts';
export const SETTINGS_AUDIT_PATH = '/settings/audit';
export const SETTINGS_USERS_PATH = '/settings/users';
export const SETTINGS_DIAGNOSTICS_PATH = '/settings/diagnostics';

// 底部辅助：帮助与文档
export const HELP_GUIDE_PATH = '/help/guide';
export const ROADMAP_PATH = '/roadmap';

export type WorkbenchTab =
  | 'home'
  | 'visual'
  | 'tasks'
  | 'reconciliation'
  | 'report_preview'
  | 'batch'
  | 'settings'
  | 'audit'
  | 'users'
  | 'roadmap'
  | 'help_guide';

export type SettingsRouteSection =
  | 'all'
  | 'rules'
  | 'datasources'
  | 'alerts'
  | 'diagnostics'
  | 'schedules';

/** Canonical resource paths for workbench views. `/` is the Unified Workspace Home; PDF compare lives at `/compare/pdf`. */
export const TAB_PATH: Record<WorkbenchTab, string> = {
  home: HOME_PATH,
  visual: COMPARE_PDF_PATH,
  tasks: TASKS_PATH,
  reconciliation: VERIFICATION_RECORDS_PATH,
  report_preview: REPORTS_PATH,
  batch: TASKS_BATCH_PATH,
  settings: SETTINGS_PATH,
  audit: SETTINGS_AUDIT_PATH,
  users: SETTINGS_USERS_PATH,
  roadmap: ROADMAP_PATH,
  help_guide: HELP_GUIDE_PATH,
};

const PATH_TAB = new Map<string, WorkbenchTab>([
  ...(Object.entries(TAB_PATH) as [WorkbenchTab, string][]).map(
    ([tab, path]): [string, WorkbenchTab] => [path, tab]
  ),
  // 01 首页（含历史兼容重定向入口）
  [HOME_ALIAS_PATH, 'home'],
  [OVERVIEW_ALIAS_PATH, 'home'],
  // 02 内容对比
  [COMPARE_NEW_PATH, 'visual'],
  [COMPARE_PDF_PATH, 'visual'],
  [COMPARE_IMAGE_PATH, 'visual'],
  [COMPARE_TEXT_PATH, 'visual'],
  [COMPARE_MARKDOWN_PATH, 'visual'],
  [COMPARE_CODE_PATH, 'visual'],
  [COMPARE_STRUCTURED_PATH, 'visual'],
  // 03 业务核验
  [VERIFY_POLICY_PATH, 'visual'],
  [VERIFY_MANUAL_PATH, 'visual'],
  // 04 任务中心（含旧路径兼容）
  [TASKS_PATH, 'tasks'],
  [TASKS_HISTORY_PATH, 'tasks'],
  [TASKS_BATCH_PATH, 'batch'],
  [BATCH_JOBS_PATH, 'batch'],
  [TASKS_SCHEDULES_PATH, 'settings'],
  // 06 质量与证据（含旧路径兼容）
  [QUALITY_ANALYTICS_PATH, 'reconciliation'],
  [ANALYTICS_ALIAS_PATH, 'reconciliation'],
  [VERIFICATION_RECORDS_PATH, 'reconciliation'],
  [REPORTS_PATH, 'report_preview'],
  [REPORT_PREVIEW_PATH, 'report_preview'],
  [EVIDENCE_PATH, 'reconciliation'],
  [CONTRACTS_ALIAS_PATH, 'reconciliation'],
  // 07 系统管理
  [SETTINGS_PATH, 'settings'],
  [SETTINGS_RULES_PATH, 'settings'],
  [SETTINGS_DATASOURCES_PATH, 'settings'],
  [SETTINGS_ALERTS_PATH, 'settings'],
  [SETTINGS_AUDIT_PATH, 'audit'],
  [SETTINGS_USERS_PATH, 'users'],
  [SETTINGS_DIAGNOSTICS_PATH, 'settings'],
  // 帮助与文档
  [HELP_GUIDE_PATH, 'help_guide'],
  [ROADMAP_PATH, 'roadmap'],
]);

const MULTI_FORMAT_ROUTE_MAP = new Map<string, FormatFamily | 'auto'>([
  [COMPARE_NEW_PATH, 'auto'],
  [COMPARE_IMAGE_PATH, 'image'],
  [COMPARE_TEXT_PATH, 'text'],
  [COMPARE_MARKDOWN_PATH, 'markdown'],
  [COMPARE_CODE_PATH, 'code'],
  [COMPARE_STRUCTURED_PATH, 'structured_data'],
]);

const SETTINGS_SECTION_MAP = new Map<string, SettingsRouteSection>([
  [SETTINGS_PATH, 'all'],
  [SETTINGS_RULES_PATH, 'rules'],
  [SETTINGS_DATASOURCES_PATH, 'datasources'],
  [SETTINGS_ALERTS_PATH, 'alerts'],
  [SETTINGS_DIAGNOSTICS_PATH, 'diagnostics'],
  [TASKS_SCHEDULES_PATH, 'schedules'],
]);

export function normalizePath(pathname: string): string {
  const raw = (pathname || '/').split('?')[0].split('#')[0];
  if (raw.length > 1 && raw.endsWith('/')) return raw.slice(0, -1);
  return raw || '/';
}

export function tabFromPath(pathname: string): WorkbenchTab | null {
  return PATH_TAB.get(normalizePath(pathname)) ?? null;
}

export function isHomePath(pathname: string): boolean {
  const p = normalizePath(pathname);
  return p === HOME_PATH || p === HOME_ALIAS_PATH || p === OVERVIEW_ALIAS_PATH;
}

export function isHomeAliasPath(pathname: string): boolean {
  const p = normalizePath(pathname);
  return p === HOME_ALIAS_PATH || p === OVERVIEW_ALIAS_PATH;
}

const POST_LOGIN_REDIRECT_KEY = 'intellidiff_post_login_redirect';

/** Strict same-origin internal path guard preventing open redirects. */
export function isSafeInternalPath(rawPath?: string | null): boolean {
  if (!rawPath) return false;
  const trimmed = rawPath.trim();
  if (!trimmed.startsWith('/') || trimmed.startsWith('//') || trimmed.includes('\\')) {
    return false;
  }
  const clean = normalizePath(trimmed);
  if (clean === LOGIN_PATH) return false;
  return tabFromPath(clean) !== null;
}

function sanitizeSafeQuery(rawSearch?: string | null): string {
  if (!rawSearch) return '';
  const s = rawSearch.startsWith('?') ? rawSearch.slice(1) : rawSearch;
  if (!s || s.length > 200) return '';
  const params = new URLSearchParams(s);
  const safe = new URLSearchParams();
  for (const [k, v] of params.entries()) {
    if (k === 'taskId' && /^[A-Za-z0-9_-]{3,64}$/.test(v)) {
      safe.set('taskId', v);
    }
  }
  const out = safe.toString();
  return out ? `?${out}` : '';
}

export function savePostLoginRedirect(path: string, search?: string): void {
  if (typeof window === 'undefined') return;
  if (!isSafeInternalPath(path)) return;
  const clean = normalizePath(path);
  const safeQuery = sanitizeSafeQuery(search ?? (path.includes('?') ? path.split('?')[1] : ''));
  try {
    if ((clean === HOME_PATH || isHomeAliasPath(clean)) && !safeQuery) {
      window.sessionStorage.removeItem(POST_LOGIN_REDIRECT_KEY);
    } else {
      window.sessionStorage.setItem(POST_LOGIN_REDIRECT_KEY, `${clean}${safeQuery}`);
    }
  } catch {
    // ignore storage errors
  }
}

export function consumePostLoginRedirect(): string {
  if (typeof window === 'undefined') return HOME_PATH;
  try {
    const saved = window.sessionStorage.getItem(POST_LOGIN_REDIRECT_KEY);
    window.sessionStorage.removeItem(POST_LOGIN_REDIRECT_KEY);
    if (saved && isSafeInternalPath(saved)) {
      const [rawPathname, rawSearch] = saved.split('?');
      const clean = normalizePath(rawPathname);
      const safeQuery = sanitizeSafeQuery(rawSearch);
      return isHomeAliasPath(clean) ? HOME_PATH : `${clean}${safeQuery}`;
    }
  } catch {
    // ignore storage errors
  }
  return HOME_PATH;
}

export function isCompareNewPath(pathname: string): boolean {
  return normalizePath(pathname) === COMPARE_NEW_PATH;
}

export function isPolicyVerifyPath(pathname: string): boolean {
  return normalizePath(pathname) === VERIFY_POLICY_PATH;
}

export function isManualVerifyPath(pathname: string): boolean {
  return normalizePath(pathname) === VERIFY_MANUAL_PATH;
}

export function isTasksHistoryPath(pathname: string): boolean {
  return normalizePath(pathname) === TASKS_HISTORY_PATH;
}

/**
 * Returns the active multi-format workbench mode for `/compare/new` and the 5 non-PDF format routes.
 * Returns `null` for `/`, `/compare/pdf`, `/verify/policy`, and `/verify/manual`, which render the dedicated PDF dual workbench.
 */
export function multiFormatRouteFromPath(pathname: string): FormatFamily | 'auto' | null {
  return MULTI_FORMAT_ROUTE_MAP.get(normalizePath(pathname)) ?? null;
}

export function settingsSectionFromPath(pathname: string): SettingsRouteSection | null {
  return SETTINGS_SECTION_MAP.get(normalizePath(pathname)) ?? null;
}

export function isQualityAnalyticsPath(pathname: string): boolean {
  const p = normalizePath(pathname);
  return p === QUALITY_ANALYTICS_PATH || p === ANALYTICS_ALIAS_PATH;
}

export function isAnalyticsAliasPath(pathname: string): boolean {
  return isQualityAnalyticsPath(pathname);
}

export function isEvidencePath(pathname: string): boolean {
  const p = normalizePath(pathname);
  return p === EVIDENCE_PATH || p === CONTRACTS_ALIAS_PATH;
}

export function isContractsAliasPath(pathname: string): boolean {
  return isEvidencePath(pathname);
}

export function routeForFormatFamily(formatFamily: FormatFamily): string {
  switch (formatFamily) {
    case 'pdf':
      return COMPARE_PDF_PATH;
    case 'image':
      return COMPARE_IMAGE_PATH;
    case 'text':
      return COMPARE_TEXT_PATH;
    case 'markdown':
      return COMPARE_MARKDOWN_PATH;
    case 'code':
      return COMPARE_CODE_PATH;
    case 'structured_data':
      return COMPARE_STRUCTURED_PATH;
    default:
      return COMPARE_NEW_PATH;
  }
}

/**
 * Unauthenticated entry is `/login` (with `/report-preview` & `/reports` allowed for client-side HTML report preview).
 * Saves any protected target route in sessionStorage so login restores the user's original destination safely.
 */
export function initialWorkbenchPath(hasSession: boolean): string {
  if (typeof window === 'undefined') return hasSession ? HOME_PATH : LOGIN_PATH;
  const path = normalizePath(window.location.pathname);
  if (!hasSession) {
    if (path === REPORT_PREVIEW_PATH || path === REPORTS_PATH) {
      return path;
    }
    if (path !== LOGIN_PATH) {
      if (isSafeInternalPath(path)) {
        savePostLoginRedirect(path, window.location.search);
      }
      window.history.replaceState({ path: LOGIN_PATH }, '', LOGIN_PATH);
    }
    return LOGIN_PATH;
  }
  if (isHomeAliasPath(path)) {
    window.history.replaceState({ path: HOME_PATH }, '', HOME_PATH);
    return HOME_PATH;
  }
  if (path === LOGIN_PATH || tabFromPath(path) === null) {
    window.history.replaceState({ path: HOME_PATH }, '', HOME_PATH);
    return HOME_PATH;
  }
  return path;
}

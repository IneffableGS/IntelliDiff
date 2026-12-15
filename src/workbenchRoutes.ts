import type { FormatFamily } from './types/unifiedCompare';

export const LOGIN_PATH = '/login';
export const COMPARE_NEW_PATH = '/compare/new';
export const COMPARE_PDF_PATH = '/compare/pdf';
export const COMPARE_IMAGE_PATH = '/compare/image';
export const COMPARE_TEXT_PATH = '/compare/text';
export const COMPARE_MARKDOWN_PATH = '/compare/markdown';
export const COMPARE_CODE_PATH = '/compare/code';
export const COMPARE_STRUCTURED_PATH = '/compare/structured';
export const VERIFY_POLICY_PATH = '/verify/policy';
export const TASKS_PATH = '/tasks';
export const TASKS_HISTORY_PATH = '/tasks/history';
export const HELP_GUIDE_PATH = '/help/guide';
export const HELP_ABOUT_PATH = '/help/about';
export const ANALYTICS_ALIAS_PATH = '/analytics';
/** Legacy「合同文件」入口；重定向到验收台账归档文件视图。 */
export const CONTRACTS_ALIAS_PATH = '/contracts';

export type WorkbenchTab =
  | 'visual'
  | 'tasks'
  | 'reconciliation'
  | 'batch'
  | 'settings'
  | 'methodology'
  | 'roadmap'
  | 'help_guide'
  | 'help_about';

/** Resource paths for workbench views. `/` is the PDF comparison workspace. */
export const TAB_PATH: Record<WorkbenchTab, string> = {
  visual: '/',
  tasks: TASKS_PATH,
  reconciliation: '/verification-records',
  batch: '/batch-jobs',
  settings: '/settings',
  methodology: '/guides',
  roadmap: '/roadmap',
  help_guide: HELP_GUIDE_PATH,
  help_about: HELP_ABOUT_PATH,
};

const PATH_TAB = new Map<string, WorkbenchTab>([
  ...(Object.entries(TAB_PATH) as [WorkbenchTab, string][]).map(
    ([tab, path]): [string, WorkbenchTab] => [path, tab]
  ),
  [COMPARE_NEW_PATH, 'visual'],
  [COMPARE_PDF_PATH, 'visual'],
  [COMPARE_IMAGE_PATH, 'visual'],
  [COMPARE_TEXT_PATH, 'visual'],
  [COMPARE_MARKDOWN_PATH, 'visual'],
  [COMPARE_CODE_PATH, 'visual'],
  [COMPARE_STRUCTURED_PATH, 'visual'],
  [VERIFY_POLICY_PATH, 'visual'],
  [TASKS_PATH, 'tasks'],
  [TASKS_HISTORY_PATH, 'tasks'],
  [HELP_GUIDE_PATH, 'help_guide'],
  [HELP_ABOUT_PATH, 'help_about'],
  [ANALYTICS_ALIAS_PATH, 'reconciliation'],
  [CONTRACTS_ALIAS_PATH, 'reconciliation'],
]);

const MULTI_FORMAT_ROUTE_MAP = new Map<string, FormatFamily | 'auto'>([
  [COMPARE_NEW_PATH, 'auto'],
  [COMPARE_IMAGE_PATH, 'image'],
  [COMPARE_TEXT_PATH, 'text'],
  [COMPARE_MARKDOWN_PATH, 'markdown'],
  [COMPARE_CODE_PATH, 'code'],
  [COMPARE_STRUCTURED_PATH, 'structured_data'],
]);

export function normalizePath(pathname: string): string {
  const raw = (pathname || '/').split('?')[0].split('#')[0];
  if (raw.length > 1 && raw.endsWith('/')) return raw.slice(0, -1);
  return raw || '/';
}

export function tabFromPath(pathname: string): WorkbenchTab | null {
  return PATH_TAB.get(normalizePath(pathname)) ?? null;
}

export function isCompareNewPath(pathname: string): boolean {
  return normalizePath(pathname) === COMPARE_NEW_PATH;
}

export function isPolicyVerifyPath(pathname: string): boolean {
  return normalizePath(pathname) === VERIFY_POLICY_PATH;
}

export function isTasksHistoryPath(pathname: string): boolean {
  return normalizePath(pathname) === TASKS_HISTORY_PATH;
}

/**
 * Returns the active multi-format workbench mode for `/compare/new` and the 5 non-PDF format routes.
 * Returns `null` for `/`, `/compare/pdf`, and `/verify/policy`, which render the dedicated PDF dual workbench.
 */
export function multiFormatRouteFromPath(pathname: string): FormatFamily | 'auto' | null {
  return MULTI_FORMAT_ROUTE_MAP.get(normalizePath(pathname)) ?? null;
}

export function isAnalyticsAliasPath(pathname: string): boolean {
  return normalizePath(pathname) === ANALYTICS_ALIAS_PATH;
}

export function isContractsAliasPath(pathname: string): boolean {
  return normalizePath(pathname) === CONTRACTS_ALIAS_PATH;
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

/** Unauthenticated entry is always `/login`. Unknown paths fall back to `/` after login. */
export function initialWorkbenchPath(hasSession: boolean): string {
  if (typeof window === 'undefined') return hasSession ? '/' : LOGIN_PATH;
  const path = normalizePath(window.location.pathname);
  if (!hasSession) {
    if (path !== LOGIN_PATH) {
      window.history.replaceState({ path: LOGIN_PATH }, '', LOGIN_PATH);
    }
    return LOGIN_PATH;
  }
  if (path === LOGIN_PATH || tabFromPath(path) === null) {
    window.history.replaceState({ path: '/' }, '', '/');
    return '/';
  }
  return path;
}

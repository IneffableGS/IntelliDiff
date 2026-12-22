const API_BASE = ((import.meta as { env?: Record<string, string | undefined> }).env?.VITE_API_BASE)?.replace(/\/$/, '') ?? '';

export const AUTH_TOKEN_KEY = 'wb.auth.token';
export const AUTH_USER_KEY = 'wb.auth.user';
export const OPERATOR_IDENTITY_KEY = 'wb.operator.identity';
export const ADMIN_TOKEN_KEY = 'wb.admin.token';

// Held strictly in JS memory (never written to localStorage/sessionStorage) as an
// iframe-safe fallback alongside HttpOnly civs_session + civs_csrf cookies.
let inMemoryAuthToken = '';

export interface AuthSession {
  token: string;
  username: string;
  email?: string;
  role: string;
  orgName?: string;
}

export interface OperatorIdentity {
  name: string;
  account: string;
  /** @deprecated 兼容历史本地缓存字段，新代码请使用 account */
  employeeId?: string;
}

const DEFAULT_OPERATOR: OperatorIdentity = {
  name: '',
  account: '',
};

export function getStoredOperatorIdentity(): OperatorIdentity {
  try {
    const auth = getStoredAuthSession();
    const raw = localStorage.getItem(OPERATOR_IDENTITY_KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as Partial<OperatorIdentity> & { employeeId?: string };
      const account = (parsed.account || parsed.employeeId || auth?.username || '').trim();
      const name = (parsed.name || '').trim();
      if (account || (name && name !== '质检复核员')) {
        return {
          name: name && name !== '质检复核员' ? name : '',
          account,
        };
      }
    }
    if (auth?.username) {
      return { name: '', account: auth.username };
    }
  } catch {
    // ignore storage errors
  }
  return { ...DEFAULT_OPERATOR };
}

export function saveOperatorIdentity(
  identity: Partial<OperatorIdentity> & { name: string }
): OperatorIdentity {
  const cleanName = identity.name.trim();
  const clean: OperatorIdentity = {
    name: cleanName && cleanName !== '质检复核员' ? cleanName : '',
    account: (identity.account || identity.employeeId || '').trim(),
  };
  try {
    localStorage.setItem(OPERATOR_IDENTITY_KEY, JSON.stringify(clean));
  } catch {
    // ignore storage errors
  }
  return clean;
}

export function formatOperatorDisplay(identity?: OperatorIdentity): string {
  const resolved = identity || getStoredOperatorIdentity();
  const name = resolved.name.trim();
  const account = resolved.account.trim();
  if (name && account && name !== account) return `${name} (${account})`;
  return account || getStoredAuthSession()?.username || name || '质检复核员';
}

export function getStoredAdminToken(): string {
  return '';
}

export function saveAdminToken(_token: string): void {
  try {
    sessionStorage.removeItem(ADMIN_TOKEN_KEY);
  } catch {
    // ignore storage errors
  }
}

export function getStoredAuthToken(): string {
  // Track S1 / ADR-01: Never persist bearer session tokens in localStorage.
  // Authentication uses HttpOnly civs_session Cookie + civs_csrf double-submit header.
  try {
    if (localStorage.getItem(AUTH_TOKEN_KEY)) {
      localStorage.removeItem(AUTH_TOKEN_KEY);
    }
  } catch {
    // ignore storage errors
  }
  return '';
}

export function getCsrfCookieToken(): string {
  if (typeof document === 'undefined' || !document.cookie) return '';
  const pairs = document.cookie.split(';');
  for (const raw of pairs) {
    const idx = raw.indexOf('=');
    if (idx <= 0) continue;
    const key = raw.slice(0, idx).trim();
    if (key === 'civs_csrf') {
      return decodeURIComponent(raw.slice(idx + 1).trim());
    }
  }
  return '';
}

export function getStoredAuthSession(): AuthSession | null {
  try {
    // Clean up any legacy persisted bearer token on read
    if (localStorage.getItem(AUTH_TOKEN_KEY)) {
      localStorage.removeItem(AUTH_TOKEN_KEY);
    }
    const rawUser = localStorage.getItem(AUTH_USER_KEY);
    if (!rawUser) return null;
    const parsed = JSON.parse(rawUser) as Partial<AuthSession>;
    if (!parsed.username) return null;
    return {
      token: '',
      username: parsed.username,
      email: parsed.email || '',
      role: parsed.role || 'viewer',
      orgName: parsed.orgName || '总公司',
    };
  } catch {
    return null;
  }
}

export function saveAuthSession(session: AuthSession): void {
  if (session.token) {
    inMemoryAuthToken = session.token;
  }
  try {
    // Never write session.token into localStorage (XSS protection); HttpOnly cookie holds session.
    localStorage.removeItem(AUTH_TOKEN_KEY);
    localStorage.setItem(
      AUTH_USER_KEY,
      JSON.stringify({ username: session.username, email: session.email || '', role: session.role, orgName: session.orgName || '总公司' })
    );
  } catch {
    // ignore storage errors
  }
}

export function clearAuthSession(): void {
  inMemoryAuthToken = '';
  try {
    localStorage.removeItem(AUTH_TOKEN_KEY);
    localStorage.removeItem(AUTH_USER_KEY);
    sessionStorage.removeItem(ADMIN_TOKEN_KEY);
  } catch {
    // ignore storage errors
  }
}

export function apiUrl(path: string): string {
  const normalized = path.startsWith('/') ? path : `/${path}`;
  return `${API_BASE}${normalized}`;
}

const MUTATING_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);

export async function apiJson<T = unknown>(
  path: string,
  init?: RequestInit
): Promise<{ response: Response; data: T }> {
  const headers = new Headers(init?.headers);
  const method = (init?.method || 'GET').toUpperCase();
  if (inMemoryAuthToken && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${inMemoryAuthToken}`);
  }
  if (MUTATING_METHODS.has(method) && !headers.has('X-CSRF-Token')) {
    const csrf = getCsrfCookieToken();
    if (csrf) {
      headers.set('X-CSRF-Token', csrf);
    }
  }

  const response = await fetch(apiUrl(path), {
    ...init,
    credentials: init?.credentials ?? 'include',
    headers,
  });
  const contentType = response.headers.get('content-type') || '';
  const raw = await response.text();

  if (response.status === 204 || (response.ok && raw.trim() === '')) {
    return { response, data: {} as T };
  }

  if (!contentType.includes('application/json')) {
    throw new Error(
      response.ok
        ? '接口返回了非 JSON 内容，请确认后端 API 已启动且代理配置正确'
        : `接口不可用 (HTTP ${response.status})，请确认后端已在 8011 端口运行`
    );
  }

  let data: T;
  try {
    data = JSON.parse(raw) as T;
  } catch {
    throw new Error('接口返回了无效 JSON');
  }

  if (response.status === 401 && typeof window !== 'undefined') {
    const errorCode = (data as { error?: { code?: string } })?.error?.code;
    const method = (init?.method || 'GET').toUpperCase();
    const isCredentialAttempt =
      method === 'POST' &&
      (path === '/api/v1/sessions' || path === '/api/v1/auth/login');
    if (errorCode === 'admin_token_required') {
      window.dispatchEvent(new CustomEvent('wb-admin-token-required'));
    } else if (!isCredentialAttempt) {
      clearAuthSession();
      window.dispatchEvent(new CustomEvent('wb-auth-expired'));
    }
  }

  return { response, data };
}

export function recordExportAuditEvent(payload: {
  count: number;
  policyNos: string[];
  format?: string;
}): void {
  void apiJson('/api/v1/audit-logs', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      count: payload.count,
      policyNos: payload.policyNos,
      format: payload.format || 'markdown',
    }),
  }).catch(() => {
    // 审计留痕请求失败不阻断本地文件下载
  });
}

export function evidenceImageUrl(relPath?: string | null): string | null {
  const clean = (relPath || '').trim().replace(/^\/+/, '');
  if (!clean) return null;
  return apiUrl(`/api/v1/evidence/${clean}`);
}

export async function fetchRecordsExportHtml(recordIds: string[]): Promise<string> {
  if (!recordIds.length) {
    throw new Error('请至少选择一条验证记录');
  }
  const headers = new Headers({ 'Content-Type': 'application/json' });
  if (inMemoryAuthToken) headers.set('Authorization', `Bearer ${inMemoryAuthToken}`);
  const csrf = getCsrfCookieToken();
  if (csrf) headers.set('X-CSRF-Token', csrf);

  const response = await fetch(apiUrl('/api/v1/verification-records/exports'), {
    method: 'POST',
    credentials: 'include',
    headers,
    body: JSON.stringify({ recordIds, format: 'html' }),
  });

  if (response.status === 401 && typeof window !== 'undefined') {
    let errorCode = '';
    try {
      const errJson = (await response.clone().json()) as { error?: { code?: string } };
      errorCode = errJson?.error?.code || '';
    } catch {
      errorCode = '';
    }
    if (errorCode === 'admin_token_required') {
      window.dispatchEvent(new CustomEvent('wb-admin-token-required'));
    } else {
      clearAuthSession();
      window.dispatchEvent(new CustomEvent('wb-auth-expired'));
    }
  }

  if (!response.ok) {
    let msg = `生成预览报告失败 (HTTP ${response.status})`;
    try {
      const errJson = (await response.json()) as { error?: { message?: string } };
      if (errJson?.error?.message) msg = errJson.error.message;
    } catch {
      // ignore non-json error body
    }
    throw new Error(msg);
  }

  return response.text();
}

export async function downloadRecordsExport(
  recordIds: string[],
  format: 'zip' | 'html' | 'markdown' = 'zip'
): Promise<void> {
  if (!recordIds.length) return;
  const headers = new Headers({ 'Content-Type': 'application/json' });
  if (inMemoryAuthToken) headers.set('Authorization', `Bearer ${inMemoryAuthToken}`);
  const csrf = getCsrfCookieToken();
  if (csrf) headers.set('X-CSRF-Token', csrf);

  const response = await fetch(apiUrl('/api/v1/verification-records/exports'), {
    method: 'POST',
    credentials: 'include',
    headers,
    body: JSON.stringify({ recordIds, format }),
  });

  if (response.status === 401 && typeof window !== 'undefined') {
    let errorCode = '';
    try {
      const errJson = (await response.clone().json()) as { error?: { code?: string } };
      errorCode = errJson?.error?.code || '';
    } catch {
      errorCode = '';
    }
    if (errorCode === 'admin_token_required') {
      window.dispatchEvent(new CustomEvent('wb-admin-token-required'));
    } else {
      clearAuthSession();
      window.dispatchEvent(new CustomEvent('wb-auth-expired'));
    }
  }

  if (!response.ok) {
    let msg = `导出失败 (HTTP ${response.status})`;
    try {
      const errJson = (await response.json()) as { error?: { message?: string } };
      if (errJson?.error?.message) msg = errJson.error.message;
    } catch {
      // ignore non-json error body
    }
    throw new Error(msg);
  }

  const blob = await response.blob();
  const stamp = new Date().toISOString().slice(0, 10);
  const ext = format === 'zip' ? 'zip' : format === 'html' ? 'html' : 'md';
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `文档对比证据_${recordIds.length}份_${stamp}.${ext}`;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

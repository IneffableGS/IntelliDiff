import React, { useEffect, useRef, useState } from 'react';
import { Check, ChevronDown, KeyRound, LogIn, LogOut, User, X } from 'lucide-react';
import {
  OperatorIdentity,
  getStoredAdminToken,
  getStoredAuthSession,
  saveAdminToken,
} from '../utils/api';

interface OperatorIdentityBarProps {
  identity: OperatorIdentity;
  onChangeIdentity?: (next: OperatorIdentity) => void;
  adminTokenRequired: boolean;
  onLogout?: () => void;
  onOpenLogin?: () => void;
  authUsername?: string | null;
  authEmail?: string | null;
  authRole?: string | null;
  authOrgName?: string | null;
  /** When embedded inside the unified fixed topbar, stays docked without scroll-away hiding */
  embedded?: boolean;
}

function roleLabel(role?: string | null): string {
  if (role === 'admin') return '管理员';
  if (role === 'reviewer') return '复核员';
  if (role === 'auditor') return '审计员';
  if (role === 'viewer') return '只读用户';
  return role?.trim() || '已登录';
}

export const OperatorIdentityBar: React.FC<OperatorIdentityBarProps> = ({
  identity,
  adminTokenRequired,
  onLogout,
  onOpenLogin,
  authUsername,
  authEmail,
  authRole,
  authOrgName,
  embedded = false,
}) => {
  const [open, setOpen] = useState(false);
  const [tokenDraft, setTokenDraft] = useState(() => getStoredAdminToken());
  const [tokenNotice, setTokenNotice] = useState<string | null>(null);
  const [savedToast, setSavedToast] = useState(false);
  const [scrolledAway, setScrolledAway] = useState(false);
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const loggedIn = Boolean(authUsername);

  useEffect(() => {
    if (embedded) {
      setScrolledAway(false);
      return;
    }
    const onScroll = () => {
      const threshold = window.innerWidth < 640 ? 20 : 44;
      const away = window.scrollY > threshold;
      setScrolledAway(away);
      if (away) setOpen(false);
    };
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('resize', onScroll, { passive: true });
    return () => {
      window.removeEventListener('scroll', onScroll);
      window.removeEventListener('resize', onScroll);
    };
  }, [embedded]);

  useEffect(() => {
    const onRequired = () => {
      setTokenNotice('服务端已启用写操作口令校验，请填写访问口令后重试。');
      setOpen(true);
    };
    window.addEventListener('wb-admin-token-required', onRequired);
    return () => window.removeEventListener('wb-admin-token-required', onRequired);
  }, []);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    const onClickOutside = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    document.addEventListener('mousedown', onClickOutside);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      document.removeEventListener('mousedown', onClickOutside);
    };
  }, [open]);

  const handleSaveToken = (e: React.FormEvent) => {
    e.preventDefault();
    saveAdminToken(tokenDraft);
    setTokenNotice(null);
    setSavedToast(true);
    window.setTimeout(() => setSavedToast(false), 1200);
  };

  const hasAdminToken = Boolean(getStoredAdminToken());
  const accountLabel = authUsername || identity.account || '已登录';
  const resolvedEmail = authEmail || getStoredAuthSession()?.email || '';

  const menu = open ? (
    <div
      role="menu"
      aria-label={loggedIn ? '账号菜单' : '访问口令'}
      className="wb-glass-modal absolute right-0 top-full z-50 mt-2.5 w-[240px] space-y-3.5 p-3.5 sm:w-[256px] sm:p-4"
    >
      {loggedIn && (
        <div className="flex items-center gap-3 px-0.5 py-0.5">
          <span className="grid size-10 shrink-0 place-items-center rounded-[3px] bg-gradient-to-b from-brand-400 to-brand-600 text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.45),0_3px_10px_-2px_rgba(37,99,235,0.34)]">
            <User className="size-4" strokeWidth={1.8} />
          </span>
          <div className="min-w-0">
            <div className="wb-data truncate text-[15px] font-semibold text-ink-900">
              {accountLabel}
            </div>
            <p className="wb-meta truncate text-[13px]">
              {`${authOrgName || '总公司'} · ${roleLabel(authRole)}`}
            </p>
            {resolvedEmail && (
              <p className="wb-mono truncate text-[11.5px] text-ink-500 mt-0.5" title={resolvedEmail}>
                {resolvedEmail}
              </p>
            )}
          </div>
        </div>
      )}

      {tokenNotice && (
        <div
          role="alert"
          className="rounded-[3px] border border-warning-line bg-warning-soft/65 backdrop-blur-sm px-3.5 py-2.5 text-[13px] font-medium leading-relaxed text-warning"
        >
          {tokenNotice}
        </div>
      )}

      {(adminTokenRequired || tokenNotice || hasAdminToken) ? (
        <form onSubmit={handleSaveToken} className="space-y-3">
          <label className="block space-y-1.5">
            <span className="wb-meta flex items-center justify-between font-medium text-ink-900">
              <span>访问口令</span>
              {hasAdminToken && (
                <span className="text-[12px] font-medium text-brand-700">已填写</span>
              )}
            </span>
            <input
              type="password"
              value={tokenDraft}
              onChange={(e) => setTokenDraft(e.target.value)}
              placeholder="服务端开启校验时填写"
              autoComplete="off"
              className="wb-input w-full"
            />
          </label>

          <div className="flex items-center justify-between gap-2 pt-0.5">
            <span className="wb-meta text-[13px] text-ink-500">
              {adminTokenRequired ? '口令校验已开启' : '口令为可选项'}
            </span>
            <button type="submit" className="wb-btn-primary h-9 px-4 text-[13.5px]">
              {savedToast ? (
                <>
                  <Check className="size-3.5" />
                  <span>已保存</span>
                </>
              ) : (
                <span>保存口令</span>
              )}
            </button>
          </div>
        </form>
      ) : (
        <div className="flex items-center justify-between gap-2">
          <button
            type="button"
            onClick={() => setTokenNotice('若后端配置了 ADMIN_ACCESS_TOKEN，可在此输入访问口令。')}
            className="wb-meta text-left text-[13px] text-ink-500 underline underline-offset-4 hover:text-brand-600"
          >
            配置访问口令
          </button>
        </div>
      )}

      {loggedIn && onLogout && (
        <>
          <div className="wb-divider" />
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setOpen(false);
              onLogout();
            }}
            className="wb-btn-danger-ghost h-9 w-full justify-start px-3.5 text-[13.5px]"
          >
            <LogOut className="size-3.5" />
            <span>退出登录</span>
          </button>
        </>
      )}

      {!loggedIn && (
        <button
          type="button"
          onClick={() => setOpen(false)}
          className="wb-btn-ghost h-9 w-full text-[13.5px]"
        >
          <X className="size-3.5" />
          <span>关闭</span>
        </button>
      )}
    </div>
  ) : null;

  const wrapClass = `wb-account-chip-host relative ${scrolledAway && !open ? 'is-away' : ''}`;

  if (!loggedIn) {
    return (
      <div ref={wrapRef} className={wrapClass} aria-hidden={scrolledAway || undefined}>
        <button
          type="button"
          onClick={() => onOpenLogin?.()}
          className="wb-btn-primary h-9 px-4 text-[13px]"
          title="登录"
          tabIndex={scrolledAway ? -1 : undefined}
        >
          <LogIn className="size-3.5" />
          <span>登录</span>
        </button>
        {menu}
      </div>
    );
  }

  return (
    <div ref={wrapRef} className={wrapClass} aria-hidden={scrolledAway || undefined}>
      <button
        type="button"
        onClick={() => {
          if (scrolledAway) return;
          setTokenDraft(getStoredAdminToken());
          setOpen((prev) => !prev);
        }}
        aria-expanded={open}
        aria-haspopup="menu"
        aria-label={`账号 ${accountLabel}`}
        title="账号菜单"
        tabIndex={scrolledAway ? -1 : undefined}
        className="wb-account-chip inline-flex h-10 items-center gap-2 py-1 pl-1.5 pr-3 text-[13.5px] font-medium text-ink-900 outline-none transition-all focus-visible:shadow-[var(--wb-focus)]"
      >
        <span className="grid size-7 shrink-0 place-items-center rounded-[2px] bg-gradient-to-b from-brand-400 to-brand-600 text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.42),0_2px_6px_-1px_rgba(37,99,235,0.38)]">
          <User className="size-3.5" strokeWidth={1.8} />
        </span>
        <span className="max-w-[6.5rem] sm:max-w-[10rem] truncate">{accountLabel}</span>
        {(adminTokenRequired || hasAdminToken) && (
          <KeyRound
            className={`size-3 shrink-0 ${hasAdminToken ? 'text-brand-600' : 'text-warning'}`}
            aria-hidden="true"
          />
        )}
        <ChevronDown
          className={`size-3.5 shrink-0 text-ink-500 transition-transform ${open ? 'rotate-180' : ''}`}
          aria-hidden="true"
        />
      </button>
      {menu}
    </div>
  );
};

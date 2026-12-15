import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  Eye,
  EyeOff,
  HelpCircle,
  Loader2,
  ShieldCheck,
} from 'lucide-react';
import { AuthSession, apiJson, saveAuthSession } from '../utils/api';

interface LoginPageProps {
  onLoginSuccess: (session: AuthSession) => void;
}

/**
 * 统一认证平台（SSO / OIDC / OAuth2）接入预留配置。
 * 若环境变量 VITE_SSO_AUTH_URL 已配置真实统一认证地址，点击快捷认证按钮将跳转至该认证入口；
 * 尚未配置真实服务时，展示明确提示，不伪造登录成功。
 */
const SSO_AUTH_URL =
  (import.meta.env.VITE_SSO_AUTH_URL as string | undefined)?.trim() || '';

export const LoginPage: React.FC<LoginPageProps> = ({
  onLoginSuccess,
}) => {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [needsBootstrap, setNeedsBootstrap] = useState(false);

  const [usernameError, setUsernameError] = useState<string | null>(null);
  const [passwordError, setPasswordError] = useState<string | null>(null);
  const [confirmPasswordError, setConfirmPasswordError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [ssoNotice, setSsoNotice] = useState<string | null>(null);
  const [supportOpen, setSupportOpen] = useState(false);

  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isSsoRedirecting, setIsSsoRedirecting] = useState(false);

  const isBusy = isSubmitting || isSsoRedirecting;

  useEffect(() => {
    let cancelled = false;
    void apiJson<{
      data?: {
        needsSetup?: boolean;
        defaultUsername?: string;
      };
    }>('/api/v1/auth/bootstrap-status')
      .then(({ response, data }) => {
        if (cancelled || !response.ok) return;
        if (data?.data?.needsSetup) {
          setNeedsBootstrap(true);
          if (data.data.defaultUsername) {
            setUsername((prev) => prev || data.data?.defaultUsername || '');
          }
        }
      })
      .catch(() => {
        // 标准后端未提供该探测接口时保持普通登录模式
      });
    return () => {
      cancelled = true;
    };
  }, []);

  /**
   * 第三方 / 企业快捷认证入口
   * 与工号密码表单解耦，未配置 VITE_SSO_AUTH_URL 时给出清晰内网认证提示。
   */
  const handleThirdPartyAuthClick = (providerLabel: string) => {
    if (isBusy) return;
    setSubmitError(null);
    setUsernameError(null);
    setPasswordError(null);

    if (SSO_AUTH_URL) {
      setIsSsoRedirecting(true);
      setSsoNotice(null);
      window.location.assign(SSO_AUTH_URL);
      return;
    }

    setSsoNotice(
      `${providerLabel} 尚未绑定企业统一认证网关（待配置 VITE_SSO_AUTH_URL 与单点登录回调），请使用下方工号与密码登录。`
    );
  };

  /**
   * 工号与密码登录
   * 对接后端 POST /api/v1/sessions，与数据库 users 及 sessions 表保持一致。
   */
  const handleFormSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (isBusy) return;

    setSsoNotice(null);
    setSubmitError(null);

    const trimmedUsername = username.trim();
    let hasValidationError = false;

    if (!trimmedUsername) {
      setUsernameError('请输入工号');
      hasValidationError = true;
    } else {
      setUsernameError(null);
    }

    if (!password) {
      setPasswordError(needsBootstrap ? '请设置管理员密码（至少 8 位）' : '请输入密码');
      hasValidationError = true;
    } else if (needsBootstrap && password.length < 8) {
      setPasswordError('管理员密码长度至少为 8 位');
      hasValidationError = true;
    } else {
      setPasswordError(null);
    }

    if (needsBootstrap) {
      if (confirmPassword !== password) {
        setConfirmPasswordError('两次输入的密码不一致');
        hasValidationError = true;
      } else {
        setConfirmPasswordError(null);
      }
    }

    if (hasValidationError) {
      return;
    }

    setIsSubmitting(true);
    try {
      const endpoint = needsBootstrap ? '/api/v1/auth/bootstrap' : '/api/v1/sessions';
      const { response, data } = await apiJson<{
        data?: {
          token?: string;
          username?: string;
          role?: string;
        };
        error?: {
          code?: string;
          message?: string;
        };
      }>(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          username: trimmedUsername,
          password,
        }),
      });

      if (!response.ok || !data?.data?.token) {
        const rawMsg = data?.error?.message || '';
        if (data?.error?.code === 'bootstrap_required') {
          setNeedsBootstrap(true);
          setSubmitError(rawMsg || '请先初始化管理员账号密码');
          return;
        }
        const friendlyMsg =
          response.status === 401 || rawMsg.includes('用户名或密码不正确')
            ? '工号或密码不正确，请核对后重试'
            : rawMsg || (needsBootstrap ? '初始化失败，请稍后重试' : '登录失败，请稍后重试');
        setSubmitError(friendlyMsg);
        return;
      }

      const session: AuthSession = {
        token: data.data.token,
        username: data.data.username || trimmedUsername,
        role: data.data.role || (needsBootstrap ? 'admin' : 'reviewer'),
      };
      setNeedsBootstrap(false);
      saveAuthSession(session);
      onLoginSuccess(session);
    } catch (err) {
      setSubmitError(
        err instanceof Error
          ? err.message
          : '无法连接认证服务，请确认后端服务已启动'
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="wb-login-stage text-ink-700 font-sans antialiased">
      {/* 顶栏仅保留技术支持入口 */}
      <header
        aria-label="登录页顶部导航"
        className="wb-login-topbar wb-enter-nav fixed inset-x-0 top-0 z-30"
      >
        <div className="relative mx-auto flex h-16 max-w-[1440px] items-center justify-end px-4 sm:px-8">
          <div className="relative">
            <button
              type="button"
              onClick={() => setSupportOpen((prev) => !prev)}
              disabled={isBusy}
              aria-expanded={supportOpen}
              className="wb-btn-secondary h-9 px-3.5 text-[13.5px] font-medium"
            >
              <span>Contact support</span>
            </button>

            {supportOpen && (
              <div
                role="dialog"
                aria-label="联系技术支持"
                className="wb-glass-modal absolute right-0 top-full mt-2.5 z-40 w-[300px] sm:w-[336px] p-4 sm:p-5 text-left space-y-2"
              >
                <div className="flex items-center gap-2 text-[14.5px] font-semibold text-ink-900">
                  <HelpCircle className="w-4 h-4 text-brand-600 shrink-0" />
                  <span>智核比对（IntelliDiff）技术支持</span>
                </div>
                <p className="wb-meta text-[13.5px] text-ink-600 leading-[1.68]">
                  单机默认账号由服务端环境变量 <code className="wb-kbd">BOOTSTRAP_ADMIN_USERNAME</code> 初始化；如需重置口令或配置值班告警，请联系平台运维工程组。
                </p>
              </div>
            )}
          </div>
        </div>
      </header>

      {/* 居中核心玻璃拟态登录卡片 */}
      <main className="relative z-10 flex min-h-screen w-full items-center justify-center px-4 pt-20 pb-12">
        <section
          aria-label="登录表单卡片"
          className="wb-studio-frame wb-login-card wb-enter-card w-full max-w-[448px] p-7 sm:p-9 space-y-6"
        >
          <header className="text-center">
            <h1 className="wb-display text-[28px] sm:text-[31px] leading-[1.24] text-ink-900">
              瑞智核芯 • 智核比对
            </h1>
          </header>

          <div className="space-y-3">
            <button
              type="button"
              onClick={() => handleThirdPartyAuthClick('统一认证平台登录')}
              disabled={isBusy}
              className="wb-btn-raised h-12 w-full text-[15px]"
            >
              {isSsoRedirecting && (
                <Loader2 className="w-4 h-4 animate-spin text-brand-600" />
              )}
              <span>统一认证平台登录</span>
            </button>

            {ssoNotice && (
              <div
                role="status"
                className="flex items-start gap-2.5 rounded-[3px] border border-warning-line/70 bg-warning-soft/65 backdrop-blur-sm px-3.5 py-3 text-warning wb-meta text-[13.5px] leading-relaxed"
              >
                <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                <span>{ssoNotice}</span>
              </div>
            )}
          </div>

          {/* 分割线：居中的 or 文本 + 两侧半透明细线 */}
          <div
            className="flex items-center gap-3.5"
            role="separator"
            aria-orientation="horizontal"
          >
            <div className="h-px flex-1 bg-ink-900/12" />
            <span className="wb-serif-en not-italic text-[15px] text-ink-600 select-none">
              or
            </span>
            <div className="h-px flex-1 bg-ink-900/12" />
          </div>

          <form onSubmit={handleFormSubmit} noValidate className="space-y-5">
            {needsBootstrap && (
              <div
                role="status"
                className="flex items-start gap-2.5 rounded-[3px] border border-brand-500/35 bg-brand-50/75 px-4 py-3 text-brand-800 wb-meta text-[13.5px] leading-relaxed"
              >
                <ShieldCheck className="w-4 h-4 shrink-0 mt-0.5 text-brand-600" />
                <span>
                  首次启动初始化：请设置管理员账号与密码（至少 8 位），保存后将自动登录工作台。
                </span>
              </div>
            )}

            {submitError && (
              <div
                role="alert"
                className="flex items-start gap-2.5 rounded-[3px] border border-danger-line/75 bg-danger-soft/68 backdrop-blur-sm px-4 py-3 text-danger wb-meta text-[13.5px] leading-relaxed"
              >
                <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                <span>{submitError}</span>
              </div>
            )}

            <div className="space-y-2">
              <label
                htmlFor="login-employee-id"
                className="block text-[14.5px] font-medium text-ink-800"
              >
                工号
              </label>
              <input
                id="login-employee-id"
                name="username"
                type="text"
                autoComplete="username"
                value={username}
                onChange={(e) => {
                  setUsername(e.target.value);
                  if (usernameError) setUsernameError(null);
                  if (submitError) setSubmitError(null);
                }}
                placeholder="请输入工号"
                disabled={isBusy}
                aria-invalid={Boolean(usernameError)}
                aria-describedby={
                  usernameError ? 'login-employee-id-error' : undefined
                }
                className={`wb-input wb-num h-12 w-full text-[15px] ${
                  usernameError ? 'wb-input-error' : ''
                }`}
              />
              {usernameError && (
                <p
                  id="login-employee-id-error"
                  role="alert"
                  className="wb-meta text-[13.5px] text-danger"
                >
                  {usernameError}
                </p>
              )}
            </div>

            <div className="space-y-2">
              <label
                htmlFor="login-password"
                className="block text-[14.5px] font-medium text-ink-800"
              >
                {needsBootstrap ? '设置管理员密码' : '密码'}
              </label>
              <div className="relative">
                <input
                  id="login-password"
                  name="password"
                  type={showPassword ? 'text' : 'password'}
                  autoComplete={needsBootstrap ? 'new-password' : 'current-password'}
                  value={password}
                  onChange={(e) => {
                    setPassword(e.target.value);
                    if (passwordError) setPasswordError(null);
                    if (submitError) setSubmitError(null);
                  }}
                  placeholder={needsBootstrap ? '请设置至少 8 位密码' : '请输入密码'}
                  disabled={isBusy}
                  aria-invalid={Boolean(passwordError)}
                  aria-describedby={
                    passwordError ? 'login-password-error' : undefined
                  }
                  className={`wb-input h-12 w-full pr-11 text-[15px] ${
                    passwordError ? 'wb-input-error' : ''
                  }`}
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((prev) => !prev)}
                  disabled={isBusy}
                  aria-label={showPassword ? '隐藏密码' : '显示密码'}
                  title={showPassword ? '隐藏密码' : '显示密码'}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 grid size-8 place-items-center rounded-[3px] text-ink-600 transition-colors duration-150 hover:bg-surface-0/45 hover:text-ink-900 focus-visible:shadow-[var(--wb-focus)] outline-none disabled:opacity-50"
                >
                  {showPassword ? (
                    <EyeOff className="w-4 h-4" />
                  ) : (
                    <Eye className="w-4 h-4" />
                  )}
                </button>
              </div>
              {passwordError && (
                <p
                  id="login-password-error"
                  role="alert"
                  className="wb-meta text-[13.5px] text-danger"
                >
                  {passwordError}
                </p>
              )}
            </div>

            {needsBootstrap && (
              <div className="space-y-2">
                <label
                  htmlFor="login-confirm-password"
                  className="block text-[14.5px] font-medium text-ink-800"
                >
                  确认密码
                </label>
                <input
                  id="login-confirm-password"
                  name="confirmPassword"
                  type={showPassword ? 'text' : 'password'}
                  autoComplete="new-password"
                  value={confirmPassword}
                  onChange={(e) => {
                    setConfirmPassword(e.target.value);
                    if (confirmPasswordError) setConfirmPasswordError(null);
                    if (submitError) setSubmitError(null);
                  }}
                  placeholder="请再次输入密码"
                  disabled={isBusy}
                  aria-invalid={Boolean(confirmPasswordError)}
                  aria-describedby={
                    confirmPasswordError ? 'login-confirm-password-error' : undefined
                  }
                  className={`wb-input h-12 w-full text-[15px] ${
                    confirmPasswordError ? 'wb-input-error' : ''
                  }`}
                />
                {confirmPasswordError && (
                  <p
                    id="login-confirm-password-error"
                    role="alert"
                    className="wb-meta text-[13.5px] text-danger"
                  >
                    {confirmPasswordError}
                  </p>
                )}
              </div>
            )}

            <div className="pt-1.5">
              <button
                type="submit"
                disabled={isBusy}
                className="wb-btn-primary h-12 w-full justify-center text-[15px] font-semibold"
              >
                {isSubmitting && (
                  <Loader2 className="w-4 h-4 animate-spin text-white" />
                )}
                <span>
                  {isSubmitting
                    ? needsBootstrap
                      ? '初始化中...'
                      : '登录中...'
                    : needsBootstrap
                      ? '设置密码并进入工作台'
                      : '登录'}
                </span>
              </button>
            </div>
          </form>
        </section>
      </main>
    </div>
  );
};

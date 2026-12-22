import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Building2,
  KeyRound,
  Mail,
  Plus,
  RefreshCw,
  Shield,
  ShieldCheck,
  UserCheck,
  UserX,
} from 'lucide-react';
import { apiJson } from '../utils/api';
import type { NavRole } from '../utils/navPolicy';

interface UserAccountItem {
  id: number;
  username: string;
  email: string;
  role: NavRole;
  orgName: string;
  isActive: boolean;
}

interface ServiceAccountItem {
  id: string;
  name: string;
  principal: string;
  scopes: string[];
  enabled: boolean;
  expiresAt: string | null;
  createdBy: string;
  revokedAt: string | null;
}

const ROLE_OPTIONS: { value: NavRole; label: string; hint: string }[] = [
  { value: 'admin', label: '管理员 (Admin)', hint: '系统配置、用户权限、规则与跑批治理' },
  { value: 'reviewer', label: '复核员 (Reviewer)', hint: '发起比对、编辑台账与导出证据' },
  { value: 'auditor', label: '审计员 (Auditor)', hint: '只读审计日志、AI 追踪与合规证据' },
  { value: 'viewer', label: '只读用户 (Viewer)', hint: '仅查看台账、质量分析与报告' },
];

const SERVICE_SCOPES = [
  'health:read',
  'report:read',
  'compare:run',
  'batch:trigger',
  'batch:notify',
  'cleanup:run',
  'audit:read',
] as const;

const ORG_PRESETS = [
  '总公司',
  '北京分公司',
  '上海分公司',
  '广东分公司',
  '江苏分公司',
  '浙江分公司',
  '山东分公司',
  '四川分公司',
  '河南分公司',
];

function roleBadgeClass(role: string): string {
  if (role === 'admin') return 'bg-brand-600/12 text-brand-700 border-brand-600/25';
  if (role === 'auditor') return 'bg-amber-500/12 text-amber-800 border-amber-500/25';
  if (role === 'reviewer') return 'bg-emerald-600/10 text-emerald-700 border-emerald-600/25';
  return 'bg-surface-2 text-ink-600 border-border-strong';
}

function roleShortLabel(role: string): string {
  if (role === 'admin') return '管理员';
  if (role === 'reviewer') return '复核员';
  if (role === 'auditor') return '审计员';
  return '只读用户';
}

export const UsersManagementPanel: React.FC = () => {
  const [activeTab, setActiveTab] = useState<'users' | 'service'>('users');
  const [users, setUsers] = useState<UserAccountItem[]>([]);
  const [serviceAccounts, setServiceAccounts] = useState<ServiceAccountItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Filter
  const [searchQuery, setSearchQuery] = useState('');
  const [orgFilter, setOrgFilter] = useState('ALL');

  // Create user form
  const [newUsername, setNewUsername] = useState('');
  const [newEmail, setNewEmail] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [newRole, setNewRole] = useState<NavRole>('reviewer');
  const [newOrgName, setNewOrgName] = useState('总公司');
  const [creating, setCreating] = useState(false);

  // Inline edit state
  const [editingUsername, setEditingUsername] = useState<string | null>(null);
  const [editEmail, setEditEmail] = useState('');
  const [editRole, setEditRole] = useState<NavRole>('viewer');
  const [editOrgName, setEditOrgName] = useState('总公司');
  const [editPassword, setEditPassword] = useState('');
  const [savingUser, setSavingUser] = useState(false);

  // Create service account form
  const [svcName, setSvcName] = useState('');
  const [svcScopes, setSvcScopes] = useState<string[]>(['report:read']);
  const [svcExpiresDays, setSvcExpiresDays] = useState('90');
  const [issuedToken, setIssuedToken] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [uRes, sRes] = await Promise.all([
        apiJson<{ data?: { items?: UserAccountItem[] }; error?: { message?: string } }>(
          '/api/v1/auth/users'
        ),
        apiJson<{ data?: { items?: ServiceAccountItem[] }; error?: { message?: string } }>(
          '/api/v1/auth/service-accounts'
        ),
      ]);
      if (uRes.response.ok) {
        setUsers(uRes.data?.data?.items ?? []);
      } else {
        setError(uRes.data?.error?.message || '加载用户列表失败');
      }
      if (sRes.response.ok) {
        setServiceAccounts(sRes.data?.data?.items ?? []);
      }
    } catch {
      setError('无法连接服务端加载账号与权限信息');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const orgOptions = useMemo(() => {
    const set = new Set<string>(['总公司']);
    users.forEach((u) => {
      if (u.orgName) set.add(u.orgName);
    });
    return Array.from(set);
  }, [users]);

  const filteredUsers = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return users.filter((u) => {
      if (orgFilter !== 'ALL' && u.orgName !== orgFilter) return false;
      if (!q) return true;
      return (
        u.username.toLowerCase().includes(q) ||
        (u.email || '').toLowerCase().includes(q) ||
        u.orgName.toLowerCase().includes(q) ||
        u.role.toLowerCase().includes(q)
      );
    });
  }, [users, searchQuery, orgFilter]);

  const activeAdminUsername = useMemo(() => {
    const found = users.find((u) => u.role === 'admin' && u.isActive);
    return found ? found.username : null;
  }, [users]);

  const handleCreateUser = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setNotice(null);
    if (!newUsername.trim() || newPassword.length < 8) {
      setError('请填写账号，且初始密码长度不少于 8 位');
      return;
    }
    const cleanedEmail = newEmail.trim().toLowerCase();
    if (!cleanedEmail || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(cleanedEmail)) {
      setError('请填写有效的绑定邮箱（用于接收对比报告推送）');
      return;
    }
    setCreating(true);
    try {
      const { response, data } = await apiJson<{
        data?: UserAccountItem;
        error?: { message?: string };
      }>('/api/v1/auth/users', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          username: newUsername.trim(),
          email: cleanedEmail,
          password: newPassword,
          role: newRole,
          orgName: newOrgName.trim() || '总公司',
        }),
      });
      if (!response.ok) {
        setError(data?.error?.message || '创建账号失败');
        return;
      }
      setNotice(`已创建账号「${newUsername.trim()}」（${cleanedEmail} · ${newOrgName.trim() || '总公司'} · ${roleShortLabel(newRole)}）`);
      setNewUsername('');
      setNewEmail('');
      setNewPassword('');
      setNewRole('reviewer');
      setNewOrgName('总公司');
      await loadData();
    } finally {
      setCreating(false);
    }
  };

  const startEdit = (u: UserAccountItem) => {
    setEditingUsername(u.username);
    setEditEmail(u.email || '');
    setEditRole(u.role);
    setEditOrgName(u.orgName || '总公司');
    setEditPassword('');
    setError(null);
    setNotice(null);
  };

  const handleSaveEdit = async (username: string) => {
    const cleanedEmail = editEmail.trim().toLowerCase();
    if (!cleanedEmail || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(cleanedEmail)) {
      setError('请填写有效的绑定邮箱');
      return;
    }
    setSavingUser(true);
    setError(null);
    setNotice(null);
    try {
      const payload: Record<string, unknown> = {
        email: cleanedEmail,
        role: editRole,
        orgName: editOrgName.trim() || '总公司',
      };
      if (editPassword.trim()) {
        payload.password = editPassword.trim();
      }
      const { response, data } = await apiJson<{
        data?: UserAccountItem;
        error?: { message?: string };
      }>(`/api/v1/auth/users/${encodeURIComponent(username)}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!response.ok) {
        setError(data?.error?.message || '更新账号失败');
        return;
      }
      setEditingUsername(null);
      setEditPassword('');
      setNotice(`已更新账号「${username}」的角色与所属单位`);
      await loadData();
    } finally {
      setSavingUser(false);
    }
  };

  const handleToggleActive = async (u: UserAccountItem) => {
    setError(null);
    setNotice(null);
    const { response, data } = await apiJson<{ error?: { message?: string } }>(
      `/api/v1/auth/users/${encodeURIComponent(u.username)}`,
      {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ isActive: !u.isActive }),
      }
    );
    if (!response.ok) {
      setError(data?.error?.message || '切换账号状态失败');
      return;
    }
    setNotice(`账号「${u.username}」已${u.isActive ? '停用并强制下线' : '重新启用'}`);
    await loadData();
  };

  const handleRevokeSessions = async (username: string) => {
    setError(null);
    setNotice(null);
    const { response, data } = await apiJson<{
      data?: { revokedCount?: number };
      error?: { message?: string };
    }>(`/api/v1/auth/users/${encodeURIComponent(username)}/revoke-sessions`, {
      method: 'POST',
    });
    if (!response.ok) {
      setError(data?.error?.message || '吊销会话失败');
      return;
    }
    setNotice(`已强制下线「${username}」（吊销 ${data?.data?.revokedCount ?? 0} 个会话）`);
  };

  const handleCreateServiceAccount = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setNotice(null);
    setIssuedToken(null);
    if (!svcName.trim() || svcScopes.length === 0) {
      setError('请填写服务账号名称并至少勾选一个 Scope');
      return;
    }
    const { response, data } = await apiJson<{
      data?: { name: string; token: string };
      error?: { message?: string };
    }>('/api/v1/auth/service-accounts', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        name: svcName.trim(),
        scopes: svcScopes,
        expiresDays: Number(svcExpiresDays) > 0 ? Number(svcExpiresDays) : null,
      }),
    });
    if (!response.ok) {
      setError(data?.error?.message || '创建服务账号失败');
      return;
    }
    setIssuedToken(data?.data?.token || null);
    setNotice(`服务账号「${svcName.trim()}」已签发，请立即复制下方 Token（仅展示一次）`);
    setSvcName('');
    await loadData();
  };

  const handleRevokeServiceAccount = async (id: string, name: string) => {
    setError(null);
    setNotice(null);
    const { response, data } = await apiJson<{ error?: { message?: string } }>(
      `/api/v1/auth/service-accounts/${encodeURIComponent(id)}/revoke`,
      { method: 'POST' }
    );
    if (!response.ok) {
      setError(data?.error?.message || '吊销服务账号失败');
      return;
    }
    setNotice(`已吊销服务账号「${name}」`);
    await loadData();
  };

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-1">
          <h2 className="wb-title">用户与权限</h2>
          <p className="text-[13px] text-ink-600">
            管理 4 角色 RBAC（Admin / Reviewer / Auditor / Viewer）、账号所属单位（总公司 / 分公司）及 Service Account 最小权限凭证。
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadData()}
          disabled={loading}
          className="wb-btn-secondary text-[13px] inline-flex items-center gap-1.5"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          <span>刷新</span>
        </button>
      </section>

      {/* Role matrix summary strip */}
      <section className="glass-panel rounded-none p-4">
        <div className="wb-hairline-grid grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4">
          {ROLE_OPTIONS.map((r) => (
            <div key={r.value} className="wb-hairline-cell space-y-1">
              <div className="flex items-center gap-1.5 text-[13px] font-semibold text-ink-900">
                <Shield className="w-3.5 h-3.5 text-brand-600" />
                <span>{r.label}</span>
              </div>
              <p className="wb-meta text-[12px]">{r.hint}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Tab switch */}
      <div className="flex items-center gap-2 border-b border-border-subtle pb-2">
        <button
          type="button"
          onClick={() => setActiveTab('users')}
          className={`px-3.5 py-1.5 text-[13px] font-medium border transition-colors ${
            activeTab === 'users'
              ? 'bg-brand-600 text-white border-brand-600'
              : 'bg-white text-ink-700 border-border-strong hover:bg-surface-2'
          }`}
        >
          用户账号（{users.length}）
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('service')}
          className={`px-3.5 py-1.5 text-[13px] font-medium border transition-colors ${
            activeTab === 'service'
              ? 'bg-brand-600 text-white border-brand-600'
              : 'bg-white text-ink-700 border-border-strong hover:bg-surface-2'
          }`}
        >
          Service Account（{serviceAccounts.length}）
        </button>
      </div>

      {error && (
        <div
          role="alert"
          className="border border-danger-line bg-danger-soft/70 px-4 py-2.5 text-[13px] text-danger"
        >
          {error}
        </div>
      )}
      {notice && (
        <div
          role="status"
          className="border border-brand-600/25 bg-brand-50/70 px-4 py-2.5 text-[13px] text-brand-700"
        >
          {notice}
        </div>
      )}

      {activeTab === 'users' ? (
        <>
          {/* Create user form */}
          <section className="glass-panel rounded-none p-5 space-y-4">
            <h3 className="wb-subtitle flex items-center gap-1.5">
              <Plus className="w-4 h-4 text-brand-600" />
              <span>新增用户账号</span>
            </h3>
            <form
              onSubmit={handleCreateUser}
              className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-6 gap-3 items-end"
            >
              <label className="block space-y-1">
                <span className="wb-meta text-[12px]">账号</span>
                <input
                  type="text"
                  value={newUsername}
                  onChange={(e) => setNewUsername(e.target.value)}
                  placeholder="例如：zhangsan"
                  className="wb-input w-full text-[13px]"
                  required
                />
              </label>
              <label className="block space-y-1">
                <span className="wb-meta text-[12px]">绑定邮箱（必填）</span>
                <input
                  type="email"
                  value={newEmail}
                  onChange={(e) => setNewEmail(e.target.value)}
                  placeholder="例如：zhangsan@ruiinsurance.com"
                  className="wb-input w-full text-[13px]"
                  required
                />
              </label>
              <label className="block space-y-1">
                <span className="wb-meta text-[12px]">初始密码（不少于 8 位）</span>
                <input
                  type="password"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  placeholder="至少 8 位密码"
                  className="wb-input w-full text-[13px]"
                  required
                  minLength={8}
                />
              </label>
              <label className="block space-y-1">
                <span className="wb-meta text-[12px]">RBAC 角色</span>
                <select
                  value={newRole}
                  onChange={(e) => setNewRole(e.target.value as NavRole)}
                  className="wb-input w-full text-[13px]"
                >
                  {ROLE_OPTIONS.map((r) => {
                    const adminLocked = r.value === 'admin' && activeAdminUsername !== null;
                    return (
                      <option key={r.value} value={r.value} disabled={adminLocked}>
                        {adminLocked ? `${r.label}（仅允许一名，当前：${activeAdminUsername}）` : r.label}
                      </option>
                    );
                  })}
                </select>
              </label>
              <label className="block space-y-1">
                <span className="wb-meta text-[12px]">所属单位（总公司 / 分公司）</span>
                <input
                  type="text"
                  list="org-unit-presets"
                  value={newOrgName}
                  onChange={(e) => setNewOrgName(e.target.value)}
                  placeholder="总公司 或 xx分公司"
                  className="wb-input w-full text-[13px]"
                />
                <datalist id="org-unit-presets">
                  {ORG_PRESETS.map((org) => (
                    <option key={org} value={org} />
                  ))}
                </datalist>
              </label>
              <button
                type="submit"
                disabled={creating}
                className="wb-btn-primary text-[13px] h-[38px] justify-center"
              >
                {creating ? '创建中…' : '创建账号'}
              </button>
            </form>
          </section>

          {/* Users table */}
          <section className="glass-panel rounded-none p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h3 className="wb-subtitle">账号列表</h3>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  value={orgFilter}
                  onChange={(e) => setOrgFilter(e.target.value)}
                  className="wb-input text-[12.5px] py-1.5"
                >
                  <option value="ALL">全部单位</option>
                  {orgOptions.map((org) => (
                    <option key={org} value={org}>
                      {org}
                    </option>
                  ))}
                </select>
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="搜索账号 / 邮箱 / 单位 / 角色"
                  className="wb-input text-[12.5px] py-1.5 w-52"
                />
              </div>
            </div>

            <div className="overflow-x-auto border border-border-subtle">
              <table className="wb-table w-full text-left border-collapse text-[13px]">
                <thead>
                  <tr className="border-b border-border-strong bg-surface-2/70 text-[12.5px] text-ink-600">
                    <th className="py-2.5 px-3.5 font-semibold">账号</th>
                    <th className="py-2.5 px-3.5 font-semibold">绑定邮箱</th>
                    <th className="py-2.5 px-3.5 font-semibold">角色</th>
                    <th className="py-2.5 px-3.5 font-semibold">所属单位</th>
                    <th className="py-2.5 px-3.5 font-semibold">状态</th>
                    <th className="py-2.5 px-3.5 font-semibold text-right">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border-subtle">
                  {filteredUsers.map((u) => {
                    const isEditing = editingUsername === u.username;
                    return (
                      <tr key={u.id} className="hover:bg-brand-50/25">
                        <td className="py-2.5 px-3.5 font-medium text-ink-900 wb-mono">
                          {u.username}
                        </td>
                        <td className="py-2.5 px-3.5">
                          {isEditing ? (
                            <input
                              type="email"
                              value={editEmail}
                              onChange={(e) => setEditEmail(e.target.value)}
                              placeholder="绑定邮箱"
                              className="wb-input text-[12.5px] py-1 w-52"
                              required
                            />
                          ) : (
                            <span className="inline-flex items-center gap-1.5 text-ink-700 wb-mono text-[12.5px]">
                              <Mail className="w-3.5 h-3.5 text-ink-400 shrink-0" />
                              <span>{u.email || '未绑定'}</span>
                            </span>
                          )}
                        </td>
                        <td className="py-2.5 px-3.5">
                          {isEditing ? (
                            <select
                              value={editRole}
                              onChange={(e) => setEditRole(e.target.value as NavRole)}
                              className="wb-input text-[12.5px] py-1"
                            >
                              {ROLE_OPTIONS.map((r) => {
                                const adminLocked =
                                  r.value === 'admin' &&
                                  activeAdminUsername !== null &&
                                  u.username !== activeAdminUsername;
                                return (
                                  <option key={r.value} value={r.value} disabled={adminLocked}>
                                    {adminLocked ? `${r.label}（已存在唯一管理员）` : r.label}
                                  </option>
                                );
                              })}
                            </select>
                          ) : (
                            <span
                              className={`inline-flex items-center px-2 py-0.5 text-[12px] font-medium border ${roleBadgeClass(
                                u.role
                              )}`}
                            >
                              {roleShortLabel(u.role)} ({u.role})
                            </span>
                          )}
                        </td>
                        <td className="py-2.5 px-3.5">
                          {isEditing ? (
                            <input
                              type="text"
                              list="org-unit-presets"
                              value={editOrgName}
                              onChange={(e) => setEditOrgName(e.target.value)}
                              className="wb-input text-[12.5px] py-1 w-40"
                            />
                          ) : (
                            <span className="inline-flex items-center gap-1.5 text-ink-700">
                              <Building2 className="w-3.5 h-3.5 text-ink-400" />
                              <span>{u.orgName || '总公司'}</span>
                            </span>
                          )}
                        </td>
                        <td className="py-2.5 px-3.5">
                          {u.isActive ? (
                            <span className="inline-flex items-center gap-1 text-[12px] text-emerald-700">
                              <UserCheck className="w-3.5 h-3.5" />
                              启用
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 text-[12px] text-ink-500">
                              <UserX className="w-3.5 h-3.5" />
                              已停用
                            </span>
                          )}
                        </td>
                        <td className="py-2.5 px-3.5 text-right whitespace-nowrap space-x-2">
                          {isEditing ? (
                            <div className="inline-flex items-center gap-2">
                              <input
                                type="password"
                                value={editPassword}
                                onChange={(e) => setEditPassword(e.target.value)}
                                placeholder="可选：重置密码(≥8位)"
                                className="wb-input text-[12px] py-1 w-40"
                              />
                              <button
                                type="button"
                                disabled={savingUser}
                                onClick={() => void handleSaveEdit(u.username)}
                                className="text-brand-700 hover:underline text-[12.5px] font-medium"
                              >
                                保存
                              </button>
                              <button
                                type="button"
                                onClick={() => setEditingUsername(null)}
                                className="text-ink-500 hover:underline text-[12.5px]"
                              >
                                取消
                              </button>
                            </div>
                          ) : (
                            <>
                              <button
                                type="button"
                                onClick={() => startEdit(u)}
                                className="text-brand-700 hover:underline text-[12.5px] font-medium"
                              >
                                编辑
                              </button>
                              <button
                                type="button"
                                onClick={() => void handleToggleActive(u)}
                                className="text-ink-700 hover:underline text-[12.5px]"
                              >
                                {u.isActive ? '停用' : '启用'}
                              </button>
                              <button
                                type="button"
                                onClick={() => void handleRevokeSessions(u.username)}
                                className="text-amber-700 hover:underline text-[12.5px]"
                              >
                                强制下线
                              </button>
                            </>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                  {filteredUsers.length === 0 && (
                    <tr>
                      <td colSpan={6} className="py-8 text-center text-ink-500 text-[13px]">
                        暂无匹配的用户账号
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </>
      ) : (
        <section className="glass-panel rounded-none p-5 space-y-5">
          <form onSubmit={handleCreateServiceAccount} className="space-y-3">
            <h3 className="wb-subtitle flex items-center gap-1.5">
              <KeyRound className="w-4 h-4 text-brand-600" />
              <span>签发最小权限 Service Account</span>
            </h3>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3 items-end">
              <label className="block space-y-1">
                <span className="wb-meta text-[12px]">服务账号名称</span>
                <input
                  type="text"
                  value={svcName}
                  onChange={(e) => setSvcName(e.target.value)}
                  placeholder="例如：nightly-batch-bot"
                  className="wb-input w-full text-[13px]"
                />
              </label>
              <label className="block space-y-1">
                <span className="wb-meta text-[12px]">有效天数（留空则不过期）</span>
                <input
                  type="number"
                  min={0}
                  value={svcExpiresDays}
                  onChange={(e) => setSvcExpiresDays(e.target.value)}
                  className="wb-input w-full text-[13px]"
                />
              </label>
              <button type="submit" className="wb-btn-primary text-[13px] h-[38px] justify-center">
                签发凭证
              </button>
            </div>
            <div className="flex flex-wrap gap-2 pt-1">
              {SERVICE_SCOPES.map((sc) => {
                const checked = svcScopes.includes(sc);
                return (
                  <label
                    key={sc}
                    className={`inline-flex items-center gap-1.5 px-2.5 py-1 text-[12px] border cursor-pointer ${
                      checked
                        ? 'bg-brand-50 border-brand-600/35 text-brand-700'
                        : 'bg-white border-border-strong text-ink-600'
                    }`}
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() =>
                        setSvcScopes((prev) =>
                          prev.includes(sc) ? prev.filter((x) => x !== sc) : [...prev, sc]
                        )
                      }
                    />
                    <span className="wb-mono">{sc}</span>
                  </label>
                );
              })}
            </div>
          </form>

          {issuedToken && (
            <div className="border border-amber-500/40 bg-amber-50/70 p-3.5 space-y-1">
              <div className="text-[12.5px] font-semibold text-amber-900">
                新签发 Bearer Token（仅展示一次，请妥善保存）
              </div>
              <code className="block wb-mono text-[12px] break-all select-all text-ink-900">
                {issuedToken}
              </code>
            </div>
          )}

          <div className="overflow-x-auto border border-border-subtle">
            <table className="wb-table w-full text-left border-collapse text-[13px]">
              <thead>
                <tr className="border-b border-border-strong bg-surface-2/70 text-[12.5px] text-ink-600">
                  <th className="py-2.5 px-3.5 font-semibold">名称 / Principal</th>
                  <th className="py-2.5 px-3.5 font-semibold">Scopes</th>
                  <th className="py-2.5 px-3.5 font-semibold">状态</th>
                  <th className="py-2.5 px-3.5 font-semibold text-right">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-subtle">
                {serviceAccounts.map((sa) => (
                  <tr key={sa.id}>
                    <td className="py-2.5 px-3.5">
                      <div className="font-medium text-ink-900">{sa.name}</div>
                      <div className="wb-mono text-[11.5px] text-ink-500">{sa.principal}</div>
                    </td>
                    <td className="py-2.5 px-3.5">
                      <div className="flex flex-wrap gap-1">
                        {sa.scopes.map((s) => (
                          <span
                            key={s}
                            className="wb-mono text-[11.5px] px-1.5 py-0.5 bg-surface-2 border border-border-subtle"
                          >
                            {s}
                          </span>
                        ))}
                      </div>
                    </td>
                    <td className="py-2.5 px-3.5">
                      {sa.enabled ? (
                        <span className="inline-flex items-center gap-1 text-[12px] text-emerald-700">
                          <ShieldCheck className="w-3.5 h-3.5" />
                          有效
                        </span>
                      ) : (
                        <span className="text-[12px] text-ink-500">已吊销</span>
                      )}
                    </td>
                    <td className="py-2.5 px-3.5 text-right">
                      {sa.enabled && (
                        <button
                          type="button"
                          onClick={() => void handleRevokeServiceAccount(sa.id, sa.name)}
                          className="text-danger hover:underline text-[12.5px]"
                        >
                          吊销
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
                {serviceAccounts.length === 0 && (
                  <tr>
                    <td colSpan={4} className="py-8 text-center text-ink-500 text-[13px]">
                      暂无 Service Account
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
};

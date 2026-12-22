import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  Building2,
  Check,
  CheckCircle2,
  Clock,
  FileText,
  History,
  Loader2,
  Mail,
  Send,
  Shield,
  Users,
  X,
  AlertTriangle,
} from 'lucide-react';
import { apiJson } from '../utils/api';
import type { NavRole } from '../utils/navPolicy';

export type PushReportType = 'verification_record' | 'batch_job';

export interface PushableReportItem {
  id: string;
  title: string;
  subtitle?: string;
  badge?: string;
}

interface PushRecipientUser {
  username: string;
  email: string;
  role: NavRole;
  roleLabel: string;
  orgName: string;
}

interface PushRecipientRole {
  role: NavRole;
  label: string;
  count: number;
  usernames: string[];
}

interface ReportPushLogEntry {
  id: string;
  reportType: PushReportType;
  reportIds: string[];
  reportTitles: string[];
  targetRoles: string[];
  targetUsernames: string[];
  resolvedRecipients: {
    username: string;
    email: string;
    role: string;
    orgName: string;
  }[];
  reportFormat: string;
  subject: string;
  note: string;
  status: 'SENT' | 'FAILED';
  errorMessage: string;
  operator: string;
  createdAt: string | null;
}

interface ReportPushModalProps {
  open: boolean;
  onClose: () => void;
  reportType: PushReportType;
  availableReports: PushableReportItem[];
  initialSelectedIds: string[];
}

const ROLE_SHORT_LABELS: Record<string, string> = {
  admin: '管理员',
  reviewer: '复核员',
  auditor: '审计员',
  viewer: '只读用户',
};

function formatDateTime(iso: string | null): string {
  if (!iso) return '—';
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  return dt.toLocaleString();
}

export const ReportPushModal: React.FC<ReportPushModalProps> = ({
  open,
  onClose,
  reportType,
  availableReports,
  initialSelectedIds,
}) => {
  const [activeTab, setActiveTab] = useState<'compose' | 'history'>('compose');
  const [selectedReportIds, setSelectedReportIds] = useState<string[]>([]);
  const [selectedRoles, setSelectedRoles] = useState<NavRole[]>([]);
  const [selectedUsernames, setSelectedUsernames] = useState<string[]>([]);
  const [reportFormat, setReportFormat] = useState<string>(
    reportType === 'verification_record' ? 'html' : 'json'
  );
  const [customSubject, setCustomSubject] = useState('');
  const [note, setNote] = useState('');
  const [userSearch, setUserSearch] = useState('');
  const [extraEmailsInput, setExtraEmailsInput] = useState('');
  const [canUseExtraEmails, setCanUseExtraEmails] = useState(false);
  const [allowedExtraDomain, setAllowedExtraDomain] = useState('@ruiinsurance.com');

  const [users, setUsers] = useState<PushRecipientUser[]>([]);
  const [roles, setRoles] = useState<PushRecipientRole[]>([]);
  const [logs, setLogs] = useState<ReportPushLogEntry[]>([]);
  const [loadingRecipients, setLoadingRecipients] = useState(false);
  const [loadingLogs, setLoadingLogs] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setActiveTab('compose');
    setError(null);
    setSuccessMsg(null);
    setCustomSubject('');
    setNote('');
    setExtraEmailsInput('');
    setReportFormat(reportType === 'verification_record' ? 'html' : 'json');
    const validAvailable = new Set(availableReports.map((r) => r.id));
    const initial = initialSelectedIds.filter((id) => validAvailable.has(id));
    setSelectedReportIds(
      initial.length > 0 ? initial : availableReports.slice(0, 1).map((r) => r.id)
    );
  }, [open, reportType, availableReports, initialSelectedIds]);

  const loadRecipients = useCallback(async () => {
    setLoadingRecipients(true);
    setError(null);
    try {
      const { response, data } = await apiJson<{
        data?: {
          users?: PushRecipientUser[];
          roles?: PushRecipientRole[];
          canUseExtraEmails?: boolean;
          allowedExtraEmailDomain?: string;
        };
        error?: { message?: string };
      }>('/api/v1/report-pushes/recipients');
      if (!response.ok) {
        setError(data?.error?.message || '加载可推送人员与角色失败');
        return;
      }
      setUsers(data?.data?.users ?? []);
      setRoles(data?.data?.roles ?? []);
      setCanUseExtraEmails(Boolean(data?.data?.canUseExtraEmails));
      if (data?.data?.allowedExtraEmailDomain) {
        setAllowedExtraDomain(data.data.allowedExtraEmailDomain);
      }
    } catch {
      setError('无法连接服务端加载可推送人员与角色');
    } finally {
      setLoadingRecipients(false);
    }
  }, []);

  const loadHistory = useCallback(async () => {
    setLoadingLogs(true);
    try {
      const { response, data } = await apiJson<{
        data?: { items?: ReportPushLogEntry[] };
      }>(`/api/v1/report-pushes?reportType=${encodeURIComponent(reportType)}&limit=30`);
      if (response.ok) {
        setLogs(data?.data?.items ?? []);
      }
    } finally {
      setLoadingLogs(false);
    }
  }, [reportType]);

  useEffect(() => {
    if (!open) return;
    void loadRecipients();
    void loadHistory();
  }, [open, loadRecipients, loadHistory]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  const filteredUsers = useMemo(() => {
    const q = userSearch.trim().toLowerCase();
    if (!q) return users;
    return users.filter(
      (u) =>
        u.username.toLowerCase().includes(q) ||
        u.email.toLowerCase().includes(q) ||
        u.orgName.toLowerCase().includes(q) ||
        u.roleLabel.toLowerCase().includes(q)
    );
  }, [users, userSearch]);

  const parsedExtraEmails = useMemo(() => {
    if (!canUseExtraEmails) {
      return { valid: [] as string[], invalid: [] as string[] };
    }
    const tokens = extraEmailsInput
      .split(/[,;，；\s]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    const valid: string[] = [];
    const invalid: string[] = [];
    const seen = new Set<string>();
    const domainLower = allowedExtraDomain.toLowerCase();
    const corpRe = new RegExp(`^[a-z0-9._%+-]+${domainLower.replace('.', '\\.')}$`);
    for (const raw of tokens) {
      const em = raw.toLowerCase();
      if (em.length > 200 || !corpRe.test(em)) {
        invalid.push(raw);
      } else if (!seen.has(em)) {
        seen.add(em);
        valid.push(em);
      }
    }
    return { valid, invalid };
  }, [canUseExtraEmails, extraEmailsInput, allowedExtraDomain]);

  const resolvedRecipients = useMemo(() => {
    const roleSet = new Set<string>(selectedRoles);
    const userSet = new Set<string>(selectedUsernames);
    const seen = new Set<string>();
    const list: PushRecipientUser[] = [];
    for (const u of users) {
      if (roleSet.has(u.role) || userSet.has(u.username)) {
        const key = u.email.toLowerCase();
        if (!seen.has(key)) {
          seen.add(key);
          list.push(u);
        }
      }
    }
    for (const em of parsedExtraEmails.valid) {
      if (!seen.has(em)) {
        seen.add(em);
        list.push({
          username: '临时邮箱',
          email: em,
          role: 'viewer',
          roleLabel: '临时企业邮箱',
          orgName: '企业邮箱（临时）',
        });
      }
    }
    return list;
  }, [users, selectedRoles, selectedUsernames, parsedExtraEmails.valid]);

  const toggleReport = (id: string) => {
    setSelectedReportIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  };

  const toggleRole = (role: NavRole) => {
    setSelectedRoles((prev) =>
      prev.includes(role) ? prev.filter((x) => x !== role) : [...prev, role]
    );
  };

  const toggleUser = (username: string) => {
    setSelectedUsernames((prev) =>
      prev.includes(username) ? prev.filter((x) => x !== username) : [...prev, username]
    );
  };

  const handleSubmitPush = async () => {
    setError(null);
    setSuccessMsg(null);
    if (selectedReportIds.length === 0) {
      setError('请至少勾选一份要推送的对比报告');
      return;
    }
    if (parsedExtraEmails.invalid.length > 0) {
      setError(
        `仅支持企业邮箱（${allowedExtraDomain}）临时推送，以下地址无效或非企业域名：${parsedExtraEmails.invalid.join('、')}`
      );
      return;
    }
    if (selectedRoles.length === 0 && selectedUsernames.length === 0 && parsedExtraEmails.valid.length === 0) {
      setError(
        canUseExtraEmails
          ? '请至少选择一个目标角色、指定接收人员或填写临时企业邮箱'
          : '请至少选择一个目标角色或指定接收人员'
      );
      return;
    }
    if (resolvedRecipients.length === 0) {
      setError('所选角色或人员下暂无已绑定有效邮箱的启用账号');
      return;
    }
    setSubmitting(true);
    try {
      const { response, data } = await apiJson<{
        data?: { reportCount?: number; recipientCount?: number };
        error?: { message?: string };
      }>('/api/v1/report-pushes', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          reportType,
          reportIds: selectedReportIds,
          targetRoles: selectedRoles,
          targetUsernames: selectedUsernames,
          extraEmails: canUseExtraEmails && parsedExtraEmails.valid.length > 0 ? parsedExtraEmails.valid : undefined,
          reportFormat,
          subject: customSubject.trim() || undefined,
          note: note.trim() || undefined,
        }),
      });
      if (!response.ok) {
        setError(data?.error?.message || `推送失败 (HTTP ${response.status})`);
        void loadHistory();
        return;
      }
      const rptCnt = data?.data?.reportCount ?? selectedReportIds.length;
      const recCnt = data?.data?.recipientCount ?? resolvedRecipients.length;
      setSuccessMsg(`已成功将 ${rptCnt} 份对比报告推送至 ${recCnt} 位接收人的绑定邮箱`);
      void loadHistory();
    } catch {
      setError('网络异常，对比报告推送未完成');
    } finally {
      setSubmitting(false);
    }
  };

  if (!open) return null;

  const formatOptions =
    reportType === 'verification_record'
      ? [
          { value: 'html', label: 'HTML 离线对比报告（推荐）' },
          { value: 'markdown', label: 'Markdown 对比报告' },
          { value: 'summary', label: '仅发送邮件摘要正文（无附件）' },
        ]
      : [
          { value: 'json', label: '附带批次标准 JSON 源报告' },
          { value: 'summary', label: '仅发送批次汇总正文（无附件）' },
        ];

  return createPortal(
    <div
      className="wb-glass-backdrop fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-5"
      role="dialog"
      aria-modal="true"
      aria-label="选择推送对比报告"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="wb-glass-modal w-full max-w-[920px] max-h-[90vh] flex flex-col overflow-hidden">
        {/* Header */}
        <div className="px-5 py-3.5 border-b border-border-strong/75 flex items-center justify-between gap-3">
          <div className="min-w-0">
            <h3 className="wb-subtitle text-ink-900 flex items-center gap-2">
              <Send className="w-4 h-4 text-brand-600 shrink-0" />
              <span>
                推送对比报告（
                {reportType === 'verification_record' ? '核验台账报告' : '批量任务报告'}）
              </span>
            </h3>
            <p className="wb-meta text-[12.5px] mt-0.5">
              自由勾选要推送的对比报告，并按角色或指定人员发送至对应账号的绑定邮箱。
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="wb-btn-ghost h-8 w-8 p-0 justify-center shrink-0"
            aria-label="关闭弹窗"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Tab switch */}
        <div className="px-5 pt-3 flex items-center gap-2 border-b border-border-subtle pb-2.5">
          <button
            type="button"
            onClick={() => setActiveTab('compose')}
            className={`px-3 py-1.5 text-[12.5px] font-medium border transition-colors inline-flex items-center gap-1.5 ${
              activeTab === 'compose'
                ? 'bg-brand-600 text-white border-brand-600'
                : 'bg-white text-ink-700 border-border-strong hover:bg-surface-2'
            }`}
          >
            <Send className="w-3.5 h-3.5" />
            <span>选择报告与接收方</span>
          </button>
          <button
            type="button"
            onClick={() => {
              setActiveTab('history');
              void loadHistory();
            }}
            className={`px-3 py-1.5 text-[12.5px] font-medium border transition-colors inline-flex items-center gap-1.5 ${
              activeTab === 'history'
                ? 'bg-brand-600 text-white border-brand-600'
                : 'bg-white text-ink-700 border-border-strong hover:bg-surface-2'
            }`}
          >
            <History className="w-3.5 h-3.5" />
            <span>推送记录（{logs.length}）</span>
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto px-5 py-4 space-y-4">
          {error && (
            <div
              role="alert"
              className="px-3.5 py-2.5 border border-danger-line bg-danger-soft/80 text-[13px] text-danger flex items-center gap-2"
            >
              <AlertTriangle className="w-4 h-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}
          {successMsg && (
            <div
              role="status"
              className="px-3.5 py-2.5 border border-emerald-600/30 bg-emerald-50/80 text-[13px] text-emerald-800 flex items-center gap-2"
            >
              <CheckCircle2 className="w-4 h-4 shrink-0 text-emerald-600" />
              <span>{successMsg}</span>
            </div>
          )}

          {activeTab === 'compose' ? (
            <>
              {/* Step 1: Select Reports */}
              <section className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <h4 className="text-[13px] font-semibold text-ink-900 flex items-center gap-1.5">
                    <FileText className="w-3.5 h-3.5 text-brand-600" />
                    <span>
                      1. 选择要推送的对比报告（已选 {selectedReportIds.length} /{' '}
                      {availableReports.length}）
                    </span>
                  </h4>
                  <div className="flex items-center gap-2 text-[12px]">
                    <button
                      type="button"
                      onClick={() => setSelectedReportIds(availableReports.map((r) => r.id))}
                      className="text-brand-700 hover:underline"
                    >
                      全选
                    </button>
                    <span className="text-ink-300">|</span>
                    <button
                      type="button"
                      onClick={() => setSelectedReportIds([])}
                      className="text-ink-500 hover:underline"
                    >
                      清空
                    </button>
                  </div>
                </div>
                <div className="max-h-40 overflow-y-auto border border-border-strong/75 divide-y divide-border-subtle bg-white/80">
                  {availableReports.length === 0 ? (
                    <div className="p-4 text-center wb-meta text-[12.5px]">
                      当前列表暂无可推送的对比报告
                    </div>
                  ) : (
                    availableReports.map((item) => {
                      const checked = selectedReportIds.includes(item.id);
                      return (
                        <label
                          key={item.id}
                          className={`flex items-center justify-between gap-3 px-3 py-2 cursor-pointer text-[12.5px] transition-colors ${
                            checked ? 'bg-brand-50/60' : 'hover:bg-surface-2/60'
                          }`}
                        >
                          <div className="flex items-center gap-2.5 min-w-0">
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={() => toggleReport(item.id)}
                              className="shrink-0"
                            />
                            <div className="min-w-0">
                              <div className="font-medium text-ink-900 truncate">
                                {item.title}
                              </div>
                              {item.subtitle && (
                                <div className="wb-meta text-[11.5px] truncate">
                                  {item.subtitle}
                                </div>
                              )}
                            </div>
                          </div>
                          {item.badge && (
                            <span className="wb-badge shrink-0 text-[11.5px]">{item.badge}</span>
                          )}
                        </label>
                      );
                    })
                  )}
                </div>
              </section>

              {/* Step 2: Select Target Roles */}
              <section className="space-y-2">
                <h4 className="text-[13px] font-semibold text-ink-900 flex items-center gap-1.5">
                  <Shield className="w-3.5 h-3.5 text-brand-600" />
                  <span>2. 按角色推送（自动匹配该角色下所有启用账号的绑定邮箱）</span>
                </h4>
                {loadingRecipients ? (
                  <div className="py-4 text-center wb-meta text-[12.5px] flex items-center justify-center gap-2">
                    <Loader2 className="w-3.5 h-3.5 animate-spin text-brand-600" />
                    <span>正在加载角色与人员名单…</span>
                  </div>
                ) : (
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                    {roles.map((r) => {
                      const active = selectedRoles.includes(r.role);
                      return (
                        <button
                          key={r.role}
                          type="button"
                          onClick={() => toggleRole(r.role)}
                          className={`p-2.5 text-left border transition-colors ${
                            active
                              ? 'border-brand-600 bg-brand-50/75 text-brand-800'
                              : 'border-border-strong bg-white hover:bg-surface-2/60 text-ink-800'
                          }`}
                        >
                          <div className="flex items-center justify-between gap-1">
                            <span className="text-[12.5px] font-semibold">{r.label}</span>
                            {active && <Check className="w-3.5 h-3.5 text-brand-600 shrink-0" />}
                          </div>
                          <div className="wb-meta text-[11.5px] mt-0.5">
                            已绑邮箱 {r.count} 人
                          </div>
                        </button>
                      );
                    })}
                  </div>
                )}
              </section>

              {/* Step 3: Select Specific Users */}
              <section className="space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h4 className="text-[13px] font-semibold text-ink-900 flex items-center gap-1.5">
                    <Users className="w-3.5 h-3.5 text-brand-600" />
                    <span>3. 按指定人员推送（可与上方角色叠加，自动去重）</span>
                  </h4>
                  <input
                    type="text"
                    value={userSearch}
                    onChange={(e) => setUserSearch(e.target.value)}
                    placeholder="搜索账号 / 邮箱 / 单位"
                    className="wb-input text-[12px] py-1 px-2.5 w-48"
                  />
                </div>
                <div className="max-h-40 overflow-y-auto border border-border-strong/75 divide-y divide-border-subtle bg-white/80">
                  {filteredUsers.length === 0 ? (
                    <div className="p-4 text-center wb-meta text-[12.5px]">
                      暂无匹配的启用账号
                    </div>
                  ) : (
                    filteredUsers.map((u) => {
                      const directChecked = selectedUsernames.includes(u.username);
                      const coveredByRole = selectedRoles.includes(u.role);
                      return (
                        <label
                          key={u.username}
                          className={`flex items-center justify-between gap-3 px-3 py-2 cursor-pointer text-[12.5px] ${
                            directChecked || coveredByRole
                              ? 'bg-brand-50/45'
                              : 'hover:bg-surface-2/60'
                          }`}
                        >
                          <div className="flex items-center gap-2.5 min-w-0">
                            <input
                              type="checkbox"
                              checked={directChecked}
                              onChange={() => toggleUser(u.username)}
                              className="shrink-0"
                            />
                            <div className="min-w-0">
                              <div className="flex items-center gap-2 flex-wrap">
                                <span className="font-medium text-ink-900 wb-mono">
                                  {u.username}
                                </span>
                                <span className="text-[11.5px] text-ink-500 inline-flex items-center gap-1">
                                  <Building2 className="w-3 h-3" />
                                  {u.orgName}
                                </span>
                                <span className="wb-badge text-[11px]">
                                  {ROLE_SHORT_LABELS[u.role] || u.role}
                                </span>
                                {coveredByRole && !directChecked && (
                                  <span className="text-[11px] text-brand-700">（已按角色覆盖）</span>
                                )}
                              </div>
                              <div className="wb-mono text-[11.5px] text-ink-600 flex items-center gap-1 mt-0.5">
                                <Mail className="w-3 h-3 text-ink-400" />
                                <span>{u.email}</span>
                              </div>
                            </div>
                          </div>
                        </label>
                      );
                    })
                  )}
                </div>
              </section>

              {/* Step 3b: Admin-only temporary corporate emails */}
              {canUseExtraEmails && (
                <section className="space-y-2">
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <h4 className="text-[13px] font-semibold text-ink-900 flex items-center gap-1.5">
                      <Mail className="w-3.5 h-3.5 text-brand-600" />
                      <span>临时企业邮箱（仅管理员可用，仅限 {allowedExtraDomain}）</span>
                    </h4>
                    <span className="wb-meta text-[11.5px]">支持逗号 / 分号 / 换行分隔，自动去重</span>
                  </div>
                  <textarea
                    value={extraEmailsInput}
                    onChange={(e) => setExtraEmailsInput(e.target.value)}
                    rows={2}
                    placeholder={`例如：zhangsan${allowedExtraDomain}, lisi${allowedExtraDomain}`}
                    className={`wb-input w-full text-[12.5px] wb-mono py-2 ${
                      parsedExtraEmails.invalid.length > 0 ? 'border-danger focus:border-danger' : ''
                    }`}
                  />
                  {parsedExtraEmails.invalid.length > 0 && (
                    <p className="text-[12px] text-danger flex items-center gap-1">
                      <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                      <span>
                        仅支持 {allowedExtraDomain} 企业邮箱，以下地址无效或非企业域名：
                        {parsedExtraEmails.invalid.join('、')}
                      </span>
                    </p>
                  )}
                </section>
              )}

              {/* Resolved Recipients Preview */}
              <section className="border border-brand-600/20 bg-brand-50/40 px-3.5 py-2.5 space-y-1.5">
                <div className="text-[12.5px] font-semibold text-ink-900">
                  实际推送收件人预览（共 {resolvedRecipients.length} 人，按邮箱自动去重）
                </div>
                {resolvedRecipients.length === 0 ? (
                  <p className="wb-meta text-[12px]">
                    {canUseExtraEmails
                      ? `请在上方勾选至少一个角色、接收人员，或填写 ${allowedExtraDomain} 临时企业邮箱。`
                      : '请在上方勾选至少一个角色或接收人员。'}
                  </p>
                ) : (
                  <div className="flex flex-wrap gap-1.5">
                    {resolvedRecipients.map((r) => (
                      <span
                        key={r.email}
                        className="inline-flex items-center gap-1 px-2 py-0.5 bg-white border border-border-strong text-[11.5px] text-ink-800"
                      >
                        <span className="font-medium">{r.username}</span>
                        <span className="wb-mono text-ink-500">&lt;{r.email}&gt;</span>
                      </span>
                    ))}
                  </div>
                )}
              </section>

              {/* Step 4: Format, Subject & Note */}
              <section className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <label className="block space-y-1">
                  <span className="wb-meta text-[12px]">附件与推送格式</span>
                  <select
                    value={reportFormat}
                    onChange={(e) => setReportFormat(e.target.value)}
                    className="wb-input w-full text-[13px]"
                  >
                    {formatOptions.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="block space-y-1">
                  <span className="wb-meta text-[12px]">邮件主题（可选，留空自动生成）</span>
                  <input
                    type="text"
                    value={customSubject}
                    onChange={(e) => setCustomSubject(e.target.value)}
                    placeholder="例如：[IntelliDiff] 本周重点保单比对报告"
                    className="wb-input w-full text-[13px]"
                  />
                </label>
                <label className="block space-y-1 sm:col-span-2">
                  <span className="wb-meta text-[12px]">推送附言（可选）</span>
                  <textarea
                    rows={2}
                    value={note}
                    onChange={(e) => setNote(e.target.value)}
                    placeholder="补充核验重点或需要接收人关注的差异说明…"
                    className="wb-input w-full text-[13px] py-1.5"
                  />
                </label>
              </section>
            </>
          ) : (
            /* History Tab */
            <div className="space-y-2.5">
              {loadingLogs ? (
                <div className="py-8 text-center wb-meta text-[13px] flex items-center justify-center gap-2">
                  <Loader2 className="w-4 h-4 animate-spin text-brand-600" />
                  <span>正在加载推送历史…</span>
                </div>
              ) : logs.length === 0 ? (
                <div className="py-8 text-center wb-meta text-[13px]">暂无对比报告推送记录</div>
              ) : (
                logs.map((log) => (
                  <div
                    key={log.id}
                    className="border border-border-strong/75 bg-white/85 p-3.5 space-y-1.5 text-[12.5px]"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="font-semibold text-ink-900">{log.subject || log.id}</div>
                      <div className="flex items-center gap-2">
                        <span
                          className={`wb-badge ${
                            log.status === 'SENT' ? 'wb-badge-success' : 'wb-badge-danger'
                          }`}
                        >
                          {log.status === 'SENT' ? '已推送' : '推送失败'}
                        </span>
                        <span className="wb-meta text-[11.5px] inline-flex items-center gap-1">
                          <Clock className="w-3 h-3" />
                          {formatDateTime(log.createdAt)}
                        </span>
                      </div>
                    </div>
                    <div className="wb-meta text-[12px]">
                      报告（{log.reportIds.length} 份）：{log.reportTitles.slice(0, 4).join('、')}
                      {log.reportTitles.length > 4 ? ` 等 ${log.reportTitles.length} 份` : ''}
                    </div>
                    <div className="wb-meta text-[12px]">
                      接收方（{log.resolvedRecipients.length} 人）：
                      {log.resolvedRecipients
                        .slice(0, 6)
                        .map((r) => `${r.username}<${r.email}>`)
                        .join('、')}
                      {log.resolvedRecipients.length > 6
                        ? ` 等 ${log.resolvedRecipients.length} 人`
                        : ''}
                    </div>
                    <div className="wb-meta text-[11.5px] flex flex-wrap gap-x-3">
                      <span>操作人：{log.operator}</span>
                      <span>格式：{log.reportFormat}</span>
                      {log.targetRoles.length > 0 && (
                        <span>
                          目标角色：
                          {log.targetRoles.map((r) => ROLE_SHORT_LABELS[r] || r).join('、')}
                        </span>
                      )}
                    </div>
                    {log.errorMessage && (
                      <div className="text-[12px] text-danger">失败原因：{log.errorMessage}</div>
                    )}
                  </div>
                ))
              )}
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="px-5 py-3 border-t border-border-strong/75 bg-surface-0/35 flex items-center justify-between gap-3">
          <span className="wb-meta text-[12px]">
            {activeTab === 'compose'
              ? `已选 ${selectedReportIds.length} 份报告 · 将推送至 ${resolvedRecipients.length} 个绑定邮箱`
              : `共展示最近 ${logs.length} 条推送记录`}
          </span>
          <div className="flex items-center gap-2">
            <button type="button" onClick={onClose} className="wb-btn-secondary h-9 px-3.5 text-[13px]">
              关闭
            </button>
            {activeTab === 'compose' && (
              <button
                type="button"
                disabled={
                  submitting ||
                  selectedReportIds.length === 0 ||
                  resolvedRecipients.length === 0 ||
                  parsedExtraEmails.invalid.length > 0
                }
                onClick={() => void handleSubmitPush()}
                className="wb-btn-primary h-9 px-4 text-[13px]"
              >
                {submitting ? (
                  <>
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    <span>推送中…</span>
                  </>
                ) : (
                  <>
                    <Send className="w-3.5 h-3.5" />
                    <span>确认推送</span>
                  </>
                )}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>,
    document.body
  );
};

import React, { useCallback, useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { History, Loader2, RefreshCw, X } from 'lucide-react';
import { AuditLogEntry } from '../types/contract';
import { apiJson } from '../utils/api';
import { GlassRadioGroup } from './GlassRadioGroup';

const ACTION_OPTIONS = [
  { id: 'ALL', label: '全部操作' },
  { id: 'ARCHIVE_RECORD', label: '归档记录' },
  { id: 'SOFT_DELETE_RECORD', label: '软删除' },
  { id: 'RESTORE_RECORD', label: '恢复记录' },
  { id: 'TRIGGER_BATCH', label: '触发批量' },
  { id: 'RESUME_BATCH', label: '断点续跑' },
  { id: 'CREATE_IGNORE_RULE', label: '白名单' },
  { id: 'UPDATE_SETTINGS', label: '修改设置' },
  { id: 'EXPORT_RECORDS', label: '导出清单' },
  { id: 'CLEANUP_FILES', label: 'TTL 清理' },
  { id: 'ALERT_EMAIL', label: '告警邮件' },
] as const;

function actionBadge(action: string) {
  switch (action) {
    case 'ARCHIVE_RECORD':
      return <span className="wb-badge wb-badge-brand">归档记录</span>;
    case 'UPDATE_RECORD':
      return <span className="wb-badge wb-badge-brand">更新结论</span>;
    case 'SOFT_DELETE_RECORD':
      return <span className="wb-badge wb-badge-danger">软删除</span>;
    case 'RESTORE_RECORD':
      return <span className="wb-badge wb-badge-success">恢复记录</span>;
    case 'TRIGGER_BATCH':
      return <span className="wb-badge wb-badge-brand">触发批量</span>;
    case 'RESUME_BATCH':
      return <span className="wb-badge wb-badge-brand">断点续跑</span>;
    case 'CANCEL_BATCH':
      return <span className="wb-badge wb-badge-warning">取消批量</span>;
    case 'CREATE_IGNORE_RULE':
      return <span className="wb-badge wb-badge-brand">新增白名单</span>;
    case 'UPDATE_IGNORE_RULE':
      return <span className="wb-badge">调整白名单</span>;
    case 'DELETE_IGNORE_RULE':
      return <span className="wb-badge wb-badge-warning">删除白名单</span>;
    case 'UPDATE_SETTINGS':
      return <span className="wb-badge">修改设置</span>;
    case 'EXPORT_RECORDS':
      return <span className="wb-badge">导出清单</span>;
    case 'CLEANUP_FILES':
      return <span className="wb-badge wb-badge-warning">TTL 清理</span>;
    case 'ALERT_EMAIL':
      return <span className="wb-badge wb-badge-warning">告警邮件</span>;
    case 'CREATE_ROADMAP_ENTRY':
      return <span className="wb-badge wb-badge-brand">新增路线图</span>;
    case 'UPDATE_ROADMAP_ENTRY':
      return <span className="wb-badge">更新路线图</span>;
    case 'DELETE_ROADMAP_ENTRY':
      return <span className="wb-badge wb-badge-warning">删除路线图</span>;
    default:
      return <span className="wb-badge">{action}</span>;
  }
}

function summarizeDetail(detail: Record<string, unknown>): string {
  if (!detail || Object.keys(detail).length === 0) return '—';
  const parts: string[] = [];
  if (detail.recordId) parts.push(`记录 ${String(detail.recordId)}`);
  if (detail.verdict) parts.push(`结论 ${String(detail.verdict)}`);
  if (detail.verifyEngine) parts.push(`引擎 ${String(detail.verifyEngine)}`);
  if (typeof detail.deletedFiles === 'number') {
    parts.push(`清理文件 ${detail.deletedFiles} 个 / 释放 ${detail.freedBytes ?? 0} B`);
  }
  if (typeof detail.count === 'number') {
    parts.push(`导出 ${detail.count} 份 (${String(detail.format || 'markdown')})`);
  }
  if (Array.isArray(detail.updatedKeys) && detail.updatedKeys.length > 0) {
    parts.push(`变更项：${detail.updatedKeys.join(', ')}`);
  }
  if (typeof detail.totalItems === 'number') {
    parts.push(`合同数 ${detail.totalItems}`);
  }
  if (parts.length === 0) {
    return JSON.stringify(detail);
  }
  return parts.join(' · ');
}

export const AuditLogsModal: React.FC<{
  open: boolean;
  onClose: () => void;
}> = ({ open, onClose }) => {
  const [logs, setLogs] = useState<AuditLogEntry[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [actionFilter, setActionFilter] = useState<string>('ALL');
  const [query, setQuery] = useState('');

  const fetchLogs = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (actionFilter !== 'ALL') params.set('action', actionFilter);
      if (query.trim()) params.set('q', query.trim());
      params.set('limit', '80');
      const { response, data } = await apiJson<{
        data?: { logs?: AuditLogEntry[]; total?: number };
        error?: { message?: string };
      }>(`/api/v1/audit-logs?${params.toString()}`);
      if (!response.ok || !data?.data?.logs) {
        throw new Error(data?.error?.message || '读取操作审计日志失败');
      }
      setLogs(data.data.logs);
      setTotal(data.data.total ?? data.data.logs.length);
    } catch (err) {
      setError(err instanceof Error ? err.message : '读取操作审计日志失败');
    } finally {
      setLoading(false);
    }
  }, [actionFilter, query]);

  useEffect(() => {
    if (!open) return;
    void fetchLogs();
  }, [open, fetchLogs]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open || typeof document === 'undefined') return null;

  return createPortal(
    <div
      className="fixed inset-0 z-50 wb-glass-backdrop flex items-center justify-center p-4"
      role="dialog"
      aria-modal="true"
      aria-label="操作审计日志"
      onClick={onClose}
    >
      <div
        className="wb-glass-modal text-ink-800 w-full max-w-5xl max-h-[86vh] flex flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="px-6 sm:px-7 py-5 border-b border-border-strong/75 flex items-start justify-between gap-3">
          <div className="min-w-0 flex-1 space-y-0.5">
            <h3 className="wb-subtitle text-ink-900">操作审计日志 (audit_logs)</h3>
            <p className="wb-meta text-[13px]">
              记录归档、软删除、恢复、导出清单、批量跑批、配置变更及本地保单文件清理轨迹 · 共{' '}
              <span className="wb-num font-semibold text-ink-900">{total}</span> 条
            </p>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => void fetchLogs()}
              disabled={loading}
              className="wb-btn-secondary"
            >
              {loading ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : (
                <RefreshCw className="w-4 h-4" />
              )}
              <span>刷新</span>
            </button>
            <button
              type="button"
              onClick={onClose}
              className="wb-btn-ghost"
              aria-label="关闭操作审计日志"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        <div className="p-5 sm:p-6 border-b border-border-subtle space-y-3.5">
          <div className="flex flex-wrap items-center gap-3">
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="按复核人、合同号或任务 ID 检索..."
              aria-label="搜索审计日志"
              className="wb-input min-w-[220px] flex-1"
            />
            <GlassRadioGroup
              ariaLabel="审计操作类型筛选"
              value={actionFilter}
              onChange={(val) => setActionFilter(val)}
              options={ACTION_OPTIONS.map((opt) => ({
                value: opt.id,
                label: opt.label,
              }))}
            />
          </div>
        </div>

        <div className="flex-1 overflow-auto p-5 sm:p-6">
          {error && (
            <div
              role="alert"
              className="mb-3 rounded-[3px] border border-danger-line bg-danger-soft px-3.5 py-2.5 text-[13px] font-medium text-danger"
            >
              {error}
            </div>
          )}

          {loading ? (
            <div className="py-12 text-center wb-meta flex items-center justify-center gap-2">
              <Loader2 className="w-4 h-4 animate-spin text-brand-600" />
              <span>正在加载审计日志...</span>
            </div>
          ) : logs.length === 0 ? (
            <div className="wb-glass-well py-10 px-4 text-center wb-meta">
              暂无符合条件的审计日志记录。
            </div>
          ) : (
            <div className="wb-glass-card overflow-x-auto">
              <table className="wb-table w-full text-left">
                <thead>
                  <tr>
                    <th>时间</th>
                    <th>复核人 / 操作方</th>
                    <th>操作类型</th>
                    <th>目标对象</th>
                    <th>详情摘要</th>
                  </tr>
                </thead>
                <tbody>
                  {logs.map((item) => (
                    <tr key={item.id}>
                      <td className="wb-data text-ink-600 whitespace-nowrap">
                        {new Date(item.createdAt).toLocaleString('zh-CN')}
                      </td>
                      <td>
                        <span className="wb-badge wb-badge-brand">{item.operator}</span>
                      </td>
                      <td>{actionBadge(item.action)}</td>
                      <td className="wb-mono font-medium text-ink-900 break-all max-w-[200px]">
                        {item.targetId}
                      </td>
                      <td className="wb-meta text-ink-700 break-all">
                        {summarizeDetail(item.detail)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>,
    document.body
  );
};

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  Download,
  Loader2,
  RefreshCw,
  RotateCcw,
} from 'lucide-react';
import { AuditLogEntry } from '../types/contract';
import { apiJson } from '../utils/api';
import { formatVerdictLabel, formatVerifyEngineLabel } from '../utils/displayNaming';

type AuditCategory = 'ALL' | 'RECORDS' | 'BATCH' | 'CONFIG';

const ACTION_OPTIONS = [
  { id: 'ALL', label: '全部操作类型' },
  { id: 'ARCHIVE_RECORD', label: '归档记录' },
  { id: 'UPDATE_RECORD', label: '更新结论' },
  { id: 'SOFT_DELETE_RECORD', label: '软删除' },
  { id: 'RESTORE_RECORD', label: '恢复记录' },
  { id: 'EXPORT_RECORDS', label: '导出清单' },
  { id: 'TRIGGER_BATCH', label: '触发批量' },
  { id: 'RESUME_BATCH', label: '断点续跑' },
  { id: 'CANCEL_BATCH', label: '取消批量' },
  { id: 'CREATE_IGNORE_RULE', label: '新增白名单' },
  { id: 'UPDATE_IGNORE_RULE', label: '调整白名单' },
  { id: 'DELETE_IGNORE_RULE', label: '删除白名单' },
  { id: 'UPDATE_SETTINGS', label: '修改设置' },
  { id: 'CLEANUP_FILES', label: '过期文件清理' },
  { id: 'ALERT_EMAIL', label: '告警邮件' },
  { id: 'CREATE_ROADMAP_ENTRY', label: '新增更新日志' },
  { id: 'UPDATE_ROADMAP_ENTRY', label: '编辑更新日志' },
  { id: 'DELETE_ROADMAP_ENTRY', label: '删除更新日志' },
] as const;

const RECORD_ACTIONS = new Set([
  'ARCHIVE_RECORD',
  'UPDATE_RECORD',
  'SOFT_DELETE_RECORD',
  'RESTORE_RECORD',
  'EXPORT_RECORDS',
]);

const BATCH_ACTIONS = new Set(['TRIGGER_BATCH', 'RESUME_BATCH', 'CANCEL_BATCH']);

function classifyAction(action: string): Exclude<AuditCategory, 'ALL'> {
  if (RECORD_ACTIONS.has(action)) return 'RECORDS';
  if (BATCH_ACTIONS.has(action)) return 'BATCH';
  return 'CONFIG';
}

function actionLabelText(action: string): string {
  const matched = ACTION_OPTIONS.find((item) => item.id === action);
  return matched ? matched.label : action;
}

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
      return <span className="wb-badge wb-badge-warning">过期文件清理</span>;
    case 'ALERT_EMAIL':
      return <span className="wb-badge wb-badge-warning">告警邮件</span>;
    case 'CREATE_ROADMAP_ENTRY':
      return <span className="wb-badge wb-badge-brand">新增更新日志</span>;
    case 'UPDATE_ROADMAP_ENTRY':
      return <span className="wb-badge">编辑更新日志</span>;
    case 'DELETE_ROADMAP_ENTRY':
      return <span className="wb-badge wb-badge-warning">删除更新日志</span>;
    default:
      return <span className="wb-badge">{action}</span>;
  }
}

function summarizeDetail(detail: Record<string, unknown>): string {
  if (!detail || Object.keys(detail).length === 0) return '—';
  const parts: string[] = [];
  if (detail.recordId) parts.push(`记录 ${String(detail.recordId)}`);
  if (detail.verdict) parts.push(`结论 ${formatVerdictLabel(String(detail.verdict))}`);
  if (detail.verifyEngine) parts.push(`引擎 ${formatVerifyEngineLabel(String(detail.verifyEngine))}`);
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

function escapeCsvCell(value: string): string {
  const safe = value.replace(/"/g, '""');
  return `"${safe}"`;
}

export interface AuditLogsViewProps {
  /** 'page' renders standalone full-page view at /settings/audit; 'modal' fits inside AuditLogsModal. */
  variant?: 'page' | 'modal';
  active?: boolean;
  headerRightSlot?: React.ReactNode;
}

export const AuditLogsView: React.FC<AuditLogsViewProps> = ({
  variant = 'page',
  active = true,
  headerRightSlot,
}) => {
  const [logs, setLogs] = useState<AuditLogEntry[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [categoryFilter, setCategoryFilter] = useState<AuditCategory>('ALL');
  const [actionFilter, setActionFilter] = useState<string>('ALL');
  const [query, setQuery] = useState('');
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [copiedTargetId, setCopiedTargetId] = useState<string | null>(null);

  const fetchLogs = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (actionFilter !== 'ALL') params.set('action', actionFilter);
      if (query.trim()) params.set('q', query.trim());
      params.set('limit', variant === 'page' ? '150' : '80');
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
  }, [actionFilter, query, variant]);

  useEffect(() => {
    if (!active) return;
    void fetchLogs();
  }, [active, fetchLogs]);

  const categoryCounts = useMemo(() => {
    let records = 0;
    let batch = 0;
    let config = 0;
    for (const item of logs) {
      const cat = classifyAction(item.action);
      if (cat === 'RECORDS') records += 1;
      else if (cat === 'BATCH') batch += 1;
      else config += 1;
    }
    return {
      ALL: logs.length,
      RECORDS: records,
      BATCH: batch,
      CONFIG: config,
    };
  }, [logs]);

  const visibleLogs = useMemo(() => {
    if (categoryFilter === 'ALL') return logs;
    return logs.filter((item) => classifyAction(item.action) === categoryFilter);
  }, [logs, categoryFilter]);

  const hasActiveFilter =
    categoryFilter !== 'ALL' || actionFilter !== 'ALL' || query.trim().length > 0;

  const handleResetFilters = useCallback(() => {
    setCategoryFilter('ALL');
    setActionFilter('ALL');
    setQuery('');
  }, []);

  const handleCopyTarget = useCallback((targetId: string) => {
    if (!targetId || typeof navigator === 'undefined' || !navigator.clipboard) return;
    void navigator.clipboard.writeText(targetId).then(() => {
      setCopiedTargetId(targetId);
      window.setTimeout(() => {
        setCopiedTargetId((prev) => (prev === targetId ? null : prev));
      }, 1500);
    });
  }, []);

  const handleExportCsv = useCallback(() => {
    if (visibleLogs.length === 0) return;
    const headers = ['时间', '操作方', '操作类型', '操作码', '目标对象', '详情摘要', '原始JSON'];
    const rows = visibleLogs.map((item) => [
      new Date(item.createdAt).toLocaleString('zh-CN', { hour12: false }),
      item.operator,
      actionLabelText(item.action),
      item.action,
      item.targetId,
      summarizeDetail(item.detail),
      JSON.stringify(item.detail ?? {}),
    ]);
    const csvContent =
      '\uFEFF' +
      [headers, ...rows].map((row) => row.map((cell) => escapeCsvCell(String(cell))).join(',')).join('\n');
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `audit-logs-${new Date().toISOString().slice(0, 10)}.csv`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  }, [visibleLogs]);

  const filterBar = (
    <div className="flex flex-wrap items-center gap-2.5">
      <input
        type="text"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        placeholder="按复核人、合同号或任务 ID 检索..."
        aria-label="搜索审计日志"
        className="wb-input h-9 min-w-[220px] flex-1 px-3 text-[13px]"
      />
      <select
        aria-label="精确筛选操作类型"
        value={actionFilter}
        onChange={(e) => {
          setActionFilter(e.target.value);
          if (e.target.value !== 'ALL') {
            setCategoryFilter('ALL');
          }
        }}
        className="wb-input h-9 w-full sm:w-[190px] px-3 text-[13px] bg-white"
      >
        {ACTION_OPTIONS.map((opt) => (
          <option key={opt.id} value={opt.id}>
            {opt.label}
          </option>
        ))}
      </select>
      {hasActiveFilter && (
        <button
          type="button"
          onClick={handleResetFilters}
          className="wb-btn-secondary h-9 px-3 text-[13px] inline-flex items-center gap-1.5"
        >
          <RotateCcw className="w-3.5 h-3.5" />
          <span>重置</span>
        </button>
      )}
    </div>
  );

  const tableContent = (
    <>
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
      ) : visibleLogs.length === 0 ? (
        <div className="wb-glass-well py-10 px-4 text-center wb-meta">
          暂无符合条件的审计日志记录。
        </div>
      ) : (
        <div className="overflow-x-auto border border-border-subtle rounded-[3px]">
          <table className="wb-table w-full text-left border-collapse">
            <thead>
              <tr className="border-b border-border-strong bg-surface-2/70 text-ink-600">
                <th className="py-2 px-2.5 w-8" aria-label="展开明细" />
                <th className="py-2 px-3 font-semibold">时间</th>
                <th className="py-2 px-3 font-semibold">操作方</th>
                <th className="py-2 px-3 font-semibold">操作类型</th>
                <th className="py-2 px-3 font-semibold">目标对象</th>
                <th className="py-2 px-3 font-semibold">详情摘要</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border-subtle">
              {visibleLogs.map((item) => {
                const isExpanded = expandedId === item.id;
                return (
                  <React.Fragment key={item.id}>
                    <tr
                      onClick={() => setExpandedId((prev) => (prev === item.id ? null : item.id))}
                      className="hover:bg-brand-50/20 cursor-pointer align-top"
                    >
                      <td className="py-2.5 px-2.5 text-ink-400">
                        {isExpanded ? (
                          <ChevronDown className="w-4 h-4 text-brand-600" />
                        ) : (
                          <ChevronRight className="w-4 h-4" />
                        )}
                      </td>
                      <td className="py-2.5 px-3 wb-data text-ink-600 whitespace-nowrap">
                        {new Date(item.createdAt).toLocaleString('zh-CN', { hour12: false })}
                      </td>
                      <td className="py-2.5 px-3 whitespace-nowrap">
                        <span className="wb-badge wb-badge-brand">{item.operator}</span>
                      </td>
                      <td className="py-2.5 px-3 whitespace-nowrap">{actionBadge(item.action)}</td>
                      <td className="py-2.5 px-3 wb-mono font-medium text-ink-900 break-all max-w-[220px]">
                        <div className="flex items-center gap-1.5">
                          <span className="truncate" title={item.targetId}>
                            {item.targetId}
                          </span>
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              handleCopyTarget(item.targetId);
                            }}
                            title="复制目标 ID"
                            aria-label={`复制目标对象 ${item.targetId}`}
                            className="text-ink-400 hover:text-brand-600 shrink-0"
                          >
                            {copiedTargetId === item.targetId ? (
                              <Check className="w-3.5 h-3.5 text-success" />
                            ) : (
                              <Copy className="w-3.5 h-3.5" />
                            )}
                          </button>
                        </div>
                      </td>
                      <td className="py-2.5 px-3 wb-meta text-ink-700 break-all">
                        {summarizeDetail(item.detail)}
                      </td>
                    </tr>
                    {isExpanded && (
                      <tr className="bg-surface-1/80">
                        <td colSpan={6} className="px-5 py-3.5 space-y-2">
                          <div className="flex flex-wrap items-center justify-between gap-2 text-[12px] wb-mono text-ink-600">
                            <span>
                              Action: {item.action} · Target: {item.targetId}
                            </span>
                            <span>Audit ID: {item.id}</span>
                          </div>
                          <pre className="bg-white border border-border-subtle rounded-[3px] p-3 text-[12px] wb-mono text-ink-800 overflow-x-auto max-h-64">
                            {JSON.stringify(item.detail ?? {}, null, 2)}
                          </pre>
                        </td>
                      </tr>
                    )}
                  </React.Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </>
  );

  if (variant === 'modal') {
    return (
      <>
        <div className="px-6 sm:px-7 py-5 border-b border-border-strong/75 flex items-start justify-between gap-3">
          <div className="min-w-0 flex-1 space-y-0.5">
            <h3 className="wb-subtitle text-ink-900">操作审计日志</h3>
            <p className="wb-meta text-[13px]">
              追溯台账归档、批量任务、白名单及系统配置变更记录 · 共{' '}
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
            {headerRightSlot}
          </div>
        </div>

        <div className="p-5 sm:p-6 border-b border-border-subtle">{filterBar}</div>
        <div className="flex-1 overflow-auto p-5 sm:p-6">{tableContent}</div>
      </>
    );
  }

  return (
    <div className="space-y-5">
      {/* Module 1: Header & Compliance Export */}
      <header className="flex flex-wrap items-start justify-between gap-4 pt-1">
        <div className="space-y-1 min-w-0">
          <h2 className="wb-title">操作审计</h2>
          <p className="wb-body text-ink-600">
            不可篡改的合规审计流水，支持按业务域分类检索、展开完整变更载荷与一键导出 CSV · 共{' '}
            <span className="wb-num font-semibold text-ink-900">{total}</span> 条
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={handleExportCsv}
            disabled={visibleLogs.length === 0}
            className="wb-btn-secondary h-9 px-3 text-[13px] inline-flex items-center gap-1.5"
          >
            <Download className="w-3.5 h-3.5" />
            <span>导出 CSV ({visibleLogs.length})</span>
          </button>
          <button
            type="button"
            onClick={() => void fetchLogs()}
            disabled={loading}
            className="wb-btn-secondary h-9 px-3 text-[13px] inline-flex items-center gap-1.5"
          >
            {loading ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <RefreshCw className="w-3.5 h-3.5" />
            )}
            <span>刷新日志</span>
          </button>
          {headerRightSlot}
        </div>
      </header>

      {/* Module 2: 4-Cell Clickable Category Filter Strip */}
      <div
        className="glass-panel rounded-none wb-hairline-grid grid grid-cols-2 lg:grid-cols-4"
        role="group"
        aria-label="按业务域筛选审计记录"
      >
        {(
          [
            { key: 'ALL', label: '全部审计记录', hint: '当前拉取全量流水' },
            { key: 'RECORDS', label: '台账与归档', hint: '归档 / 软删 / 恢复 / 导出' },
            { key: 'BATCH', label: '批量任务', hint: '触发 / 续跑 / 取消' },
            { key: 'CONFIG', label: '规则与系统配置', hint: '白名单 / 设置 / 清理 / 告警' },
          ] as const
        ).map((cell) => {
          const activeCell = categoryFilter === cell.key;
          return (
            <button
              key={cell.key}
              type="button"
              onClick={() => {
                setCategoryFilter(cell.key);
                if (actionFilter !== 'ALL') setActionFilter('ALL');
              }}
              className={`wb-hairline-cell p-4 text-left transition-colors ${
                activeCell ? 'bg-brand-50/70' : 'hover:bg-surface-1/80'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span
                  className={`text-[13px] font-medium ${
                    activeCell ? 'text-brand-700' : 'text-ink-600'
                  }`}
                >
                  {cell.label}
                </span>
                {activeCell && <span className="wb-badge wb-badge-brand">当前</span>}
              </div>
              <div className="mt-1.5 text-[22px] font-semibold wb-num text-ink-900">
                {categoryCounts[cell.key]}
              </div>
              <div className="mt-0.5 wb-meta text-[12px]">{cell.hint}</div>
            </button>
          );
        })}
      </div>

      {/* Module 3 & 4: Precision Search Bar & Expandable Audit Table */}
      <section className="glass-panel rounded-none p-5 sm:p-6 space-y-4" aria-label="操作审计查询与列表">
        {filterBar}
        <div>{tableContent}</div>
      </section>
    </div>
  );
};

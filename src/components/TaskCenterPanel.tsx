import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowUpRight,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  ExternalLink,
  Loader2,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  Square,
  X,
} from 'lucide-react';
import type { FormatFamily, UnifiedTaskSummaryItem } from '../types/unifiedCompare';
import { cancelCompareTask, listCompareTasks } from '../utils/compareApi';
import { FORMAT_FAMILY_LABELS } from '../utils/displayNaming';
import { GlassRadioGroup } from './GlassRadioGroup';

export type TaskCenterMode = 'all' | 'history' | 'pending_review' | 'active' | 'passed';

export interface TaskCenterPanelProps {
  initialMode?: TaskCenterMode;
  onCreateNew: () => void;
  onRestoreTask: (task: UnifiedTaskSummaryItem) => void;
  onRecompareFormat: (formatFamily: FormatFamily) => void;
  onOpenLedger: () => void;
  onOpenBatchJobs?: () => void;
}

const FORMAT_LABELS: Record<string, string> = FORMAT_FAMILY_LABELS;

const FORMAT_FAMILIES: Array<{ id: string; label: string }> = [
  { id: 'all', label: '全部格式' },
  { id: 'pdf', label: 'PDF' },
  { id: 'image', label: '图片' },
  { id: 'text', label: '纯文本' },
  { id: 'markdown', label: 'Markdown' },
  { id: 'code', label: '代码' },
  { id: 'structured_data', label: '结构化数据' },
];

const VERDICT_META: Record<string, { label: string; badgeClass: string }> = {
  PASS: { label: '一致', badgeClass: 'wb-badge-success' },
  CONSISTENT: { label: '一致', badgeClass: 'wb-badge-success' },
  FAIL: { label: '不一致', badgeClass: 'wb-badge-danger' },
  HAS_DIFFERENCES: { label: '不一致', badgeClass: 'wb-badge-danger' },
  REVIEW_REQUIRED: { label: '需复核', badgeClass: 'wb-badge-warning' },
  NEEDS_REVIEW: { label: '需复核', badgeClass: 'wb-badge-warning' },
  INCOMPLETE: { label: '覆盖不全', badgeClass: 'wb-badge-warning' },
  INDETERMINATE: { label: '无法判定', badgeClass: 'wb-badge-warning' },
  ERROR: { label: '执行异常', badgeClass: 'wb-badge-danger' },
};

const STATUS_LABELS: Record<string, string> = {
  queued: '排队中',
  running: '执行中',
  succeeded: '已完成',
  completed: '已完成',
  failed: '执行失败',
  cancelled: '已取消',
};

function formatDateTime(iso?: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

function isActiveStatus(status: string): boolean {
  return status === 'queued' || status === 'running';
}

function isAttentionTask(task: UnifiedTaskSummaryItem): boolean {
  return (
    task.verdict === 'FAIL' ||
    task.verdict === 'HAS_DIFFERENCES' ||
    task.verdict === 'REVIEW_REQUIRED' ||
    task.verdict === 'NEEDS_REVIEW' ||
    task.verdict === 'INCOMPLETE' ||
    task.verdict === 'ERROR' ||
    task.status === 'failed'
  );
}

export const TaskCenterPanel: React.FC<TaskCenterPanelProps> = ({
  initialMode = 'all',
  onCreateNew,
  onRestoreTask,
  onRecompareFormat,
  onOpenLedger,
  onOpenBatchJobs,
}) => {
  const [mode, setMode] = useState<TaskCenterMode>(initialMode);
  const [tasks, setTasks] = useState<UnifiedTaskSummaryItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const [formatFilter, setFormatFilter] = useState<string>('all');
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [expandedTaskId, setExpandedTaskId] = useState<string | null>(null);
  const [cancellingId, setCancellingId] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  useEffect(() => {
    setMode(initialMode);
  }, [initialMode]);

  const fetchTasks = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    setError(null);
    try {
      const list = await listCompareTasks({ limit: 100 });
      setTasks(list);
    } catch (err) {
      setError(err instanceof Error ? err.message : '获取对比任务列表失败');
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void fetchTasks();
  }, [fetchTasks]);

  const stats = useMemo(() => {
    const total = tasks.length;
    const active = tasks.filter((t) => isActiveStatus(t.status)).length;
    const attention = tasks.filter((t) => isAttentionTask(t)).length;
    const passed = tasks.filter((t) => t.verdict === 'PASS' || t.verdict === 'CONSISTENT').length;
    const byFormat: Record<string, number> = { all: total };
    for (const t of tasks) {
      byFormat[t.formatFamily] = (byFormat[t.formatFamily] || 0) + 1;
    }
    return { total, active, attention, passed, byFormat };
  }, [tasks]);

  // Live auto-refresh every 3.5s while any run is queued/running (GitHub Actions / Linear live queue pattern)
  useEffect(() => {
    if (stats.active === 0) return;
    const timer = window.setInterval(() => {
      void fetchTasks(true);
    }, 3500);
    return () => window.clearInterval(timer);
  }, [stats.active, fetchTasks]);

  const handleCancelTask = async (taskId: string) => {
    if (cancellingId) return;
    setCancellingId(taskId);
    setError(null);
    try {
      await cancelCompareTask(taskId);
      await fetchTasks(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : '取消任务失败');
    } finally {
      setCancellingId(null);
    }
  };

  const handleCopyId = async (taskId: string) => {
    try {
      await navigator.clipboard.writeText(taskId);
      setCopiedId(taskId);
      window.setTimeout(() => setCopiedId((prev) => (prev === taskId ? null : prev)), 1500);
    } catch {
      // ignore clipboard errors
    }
  };

  const filteredTasks = useMemo(() => {
    const q = query.trim().toLowerCase();
    return tasks.filter((t) => {
      if (mode === 'active' && !isActiveStatus(t.status)) return false;
      if (mode === 'history' && t.status !== 'succeeded' && t.status !== 'completed') return false;
      if (mode === 'pending_review' && !isAttentionTask(t)) return false;
      if (mode === 'passed' && t.verdict !== 'PASS' && t.verdict !== 'CONSISTENT') return false;
      if (formatFilter !== 'all' && t.formatFamily !== formatFilter) return false;
      if (statusFilter !== 'all' && t.status !== statusFilter) return false;
      if (q) {
        const hay = `${t.taskId} ${t.baselineFileName} ${t.targetFileName} ${t.engineId} ${t.formatFamily} ${t.compareMode || ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [tasks, mode, formatFilter, statusFilter, query]);

  const hasActiveFilters =
    mode !== 'all' || formatFilter !== 'all' || statusFilter !== 'all' || query.trim().length > 0;

  const clearAllFilters = () => {
    setMode('all');
    setFormatFilter('all');
    setStatusFilter('all');
    setQuery('');
  };

  return (
    <div className="space-y-7">
      {/* Frameless Page Header — No decorative icon */}
      <header className="flex flex-wrap items-end justify-between gap-4 pt-1">
        <div className="space-y-1 min-w-0">
          <div className="flex flex-wrap items-center gap-2.5">
            <h2 className="wb-title">全部任务</h2>
            {stats.active > 0 && (
              <span className="wb-badge wb-badge-brand wb-num inline-flex items-center gap-1.5">
                <Loader2 className="w-3 h-3 animate-spin" />
                <span>{stats.active} 个执行中 · 自动刷新</span>
              </span>
            )}
          </div>
          <p className="wb-body text-ink-600">
            统一追踪单次多格式交互对比任务（PDF、图片、文本、Markdown、代码与结构化数据），支持实时状态监控、结果恢复与一键重比；批量跑批请前往「批量任务」。
          </p>
        </div>

        <div className="flex items-center gap-2 flex-wrap shrink-0">
          <button
            type="button"
            onClick={() => void fetchTasks()}
            disabled={loading}
            className="wb-btn-secondary inline-flex items-center gap-1.5 text-[13px]"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            <span>刷新</span>
          </button>
          {onOpenBatchJobs && (
            <button
              type="button"
              onClick={onOpenBatchJobs}
              className="wb-btn-secondary inline-flex items-center gap-1.5 text-[13px]"
            >
              <span>批量任务</span>
              <ArrowUpRight className="w-3.5 h-3.5" />
            </button>
          )}
          <button
            type="button"
            onClick={onOpenLedger}
            className="wb-btn-secondary inline-flex items-center gap-1.5 text-[13px]"
          >
            <span>验收台账</span>
            <ArrowUpRight className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={onCreateNew}
            className="wb-btn-primary inline-flex items-center gap-1.5 text-[13px]"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>新建对比</span>
          </button>
        </div>
      </header>

      {/* Clickable 4-Cell KPI Filter Strip (Linear / GitHub Actions pattern) */}
      <section className="glass-panel rounded-none" aria-label="单次对比任务指标筛选">
        <div className="wb-hairline-grid grid-cols-2 lg:grid-cols-4">
          <button
            type="button"
            onClick={() => setMode('all')}
            className={`wb-hairline-cell wb-kpi-hit text-left px-5 py-4 space-y-1 transition-colors ${
              mode === 'all' ? 'is-active' : ''
            }`}
          >
            <div className="wb-meta">全部任务</div>
            <div className="wb-kpi-value wb-num text-[24px] text-ink-900">{stats.total}</div>
            <div className="wb-meta text-[12px]">最近 100 条多格式对比记录</div>
          </button>

          <button
            type="button"
            onClick={() => setMode((prev) => (prev === 'active' ? 'all' : 'active'))}
            className={`wb-hairline-cell wb-kpi-hit text-left px-5 py-4 space-y-1 transition-colors ${
              mode === 'active' ? 'is-active' : ''
            }`}
          >
            <div className="wb-meta">排队 / 执行中</div>
            <div className="wb-kpi-value wb-num text-[24px] text-brand-700">{stats.active}</div>
            <div className="wb-meta text-[12px]">支持在线取消与状态轮询</div>
          </button>

          <button
            type="button"
            onClick={() => setMode((prev) => (prev === 'pending_review' ? 'all' : 'pending_review'))}
            className={`wb-hairline-cell wb-kpi-hit text-left px-5 py-4 space-y-1 transition-colors ${
              mode === 'pending_review' ? 'is-active' : ''
            }`}
          >
            <div className="wb-meta">待复核与差异</div>
            <div className="wb-kpi-value wb-num text-[24px] text-danger">{stats.attention}</div>
            <div className="wb-meta text-[12px]">不一致、需复核或执行异常</div>
          </button>

          <button
            type="button"
            onClick={() => setMode((prev) => (prev === 'passed' ? 'all' : 'passed'))}
            className={`wb-hairline-cell wb-kpi-hit text-left px-5 py-4 space-y-1 transition-colors ${
              mode === 'passed' ? 'is-active' : ''
            }`}
          >
            <div className="wb-meta">一致通过</div>
            <div className="wb-kpi-value wb-num text-[24px] text-success">{stats.passed}</div>
            <div className="wb-meta text-[12px]">完整覆盖且零实质差异</div>
          </button>
        </div>
      </section>

      {/* Main Queue Workspace */}
      <section className="glass-panel rounded-none p-5 sm:p-6 space-y-4" aria-label="对比任务队列">
        {/* Row 1: View Mode + Search + Status Filter */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <GlassRadioGroup
            ariaLabel="任务视图筛选"
            value={mode === 'history' ? 'all' : mode}
            onChange={(v) => setMode(v as TaskCenterMode)}
            options={[
              { value: 'all', label: '全部' },
              { value: 'active', label: `进行中 (${stats.active})` },
              { value: 'pending_review', label: `需关注 (${stats.attention})` },
              { value: 'passed', label: `一致 (${stats.passed})` },
            ]}
          />

          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-ink-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="搜索文件名、任务 ID 或引擎…"
                aria-label="搜索对比任务"
                className="wb-input h-9 pl-8 pr-3 text-[13px] w-60"
              />
            </div>

            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="wb-input h-9 px-2.5 pr-7 text-[13px]"
              aria-label="按执行状态筛选"
            >
              <option value="all">全部状态</option>
              <option value="succeeded">已完成</option>
              <option value="running">执行中</option>
              <option value="queued">排队中</option>
              <option value="failed">执行失败</option>
              <option value="cancelled">已取消</option>
            </select>

            {hasActiveFilters && (
              <button
                type="button"
                onClick={clearAllFilters}
                className="wb-btn-ghost h-9 px-2.5 text-[12.5px] inline-flex items-center gap-1"
              >
                <X className="w-3.5 h-3.5" />
                <span>重置筛选</span>
              </button>
            )}
          </div>
        </div>

        {/* Row 2: Format Family Facet Strip with live counts */}
        <div className="flex flex-wrap items-center gap-1.5 pt-1 border-t border-border-subtle">
          {FORMAT_FAMILIES.map((fmt) => {
            const count = stats.byFormat[fmt.id] || 0;
            const active = formatFilter === fmt.id;
            return (
              <button
                key={fmt.id}
                type="button"
                onClick={() => setFormatFilter(fmt.id)}
                className={`wb-field-chip h-8 px-3 text-[12.5px] inline-flex items-center gap-1.5 ${
                  active ? 'is-selected' : ''
                }`}
              >
                <span>{fmt.label}</span>
                <span className="wb-num text-[12px] opacity-70">{count}</span>
              </button>
            );
          })}
        </div>

        {error && (
          <div
            role="alert"
            className="px-3.5 py-2.5 border border-danger-line bg-danger-soft/80 text-danger text-[13px] flex items-center gap-2"
          >
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {loading ? (
          <div className="py-12 flex items-center justify-center gap-2 text-ink-500 text-[13.5px]">
            <Loader2 className="w-4 h-4 animate-spin text-brand-600" />
            <span>正在加载任务列表…</span>
          </div>
        ) : filteredTasks.length === 0 ? (
          <div className="py-12 text-center space-y-2.5">
            <p className="wb-card-title text-ink-800">暂无符合条件的对比任务</p>
            <p className="wb-meta text-ink-500">
              {hasActiveFilters
                ? '当前筛选条件下未命中任务，可清空筛选条件查看全部记录。'
                : '通过左侧「新建对比」或各专业格式工作台发起对比，任务记录将自动沉淀至此。'}
            </p>
            <div className="pt-1 flex items-center justify-center gap-2">
              {hasActiveFilters && (
                <button type="button" onClick={clearAllFilters} className="wb-btn-secondary text-[13px]">
                  清空筛选
                </button>
              )}
              <button type="button" onClick={onCreateNew} className="wb-btn-primary text-[13px]">
                <Plus className="w-3.5 h-3.5" />
                <span>立即新建对比</span>
              </button>
            </div>
          </div>
        ) : (
          <div className="overflow-x-auto border border-border-subtle">
            <table className="wb-table w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-border-strong bg-surface-2/70 text-[12.5px] text-ink-600">
                  <th className="py-2.5 px-3.5 font-semibold">任务 ID / 创建时间</th>
                  <th className="py-2.5 px-3.5 font-semibold">对比文档（基准 → 目标）</th>
                  <th className="py-2.5 px-3.5 font-semibold">格式与引擎</th>
                  <th className="py-2.5 px-3.5 font-semibold">状态 / 裁定</th>
                  <th className="py-2.5 px-3.5 font-semibold text-right">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-subtle text-[13px]">
                {filteredTasks.map((task) => {
                  const vMeta = VERDICT_META[task.verdict] || {
                    label: task.verdict || '—',
                    badgeClass: '',
                  };
                  const statusLabel = STATUS_LABELS[task.status] || task.status;
                  const activeRun = isActiveStatus(task.status);
                  const expanded = expandedTaskId === task.taskId;
                  return (
                    <React.Fragment key={task.taskId}>
                      <tr className="hover:bg-brand-50/35 transition-colors">
                        <td className="py-3 px-3.5 align-top whitespace-nowrap">
                          <div className="flex items-center gap-1.5">
                            <button
                              type="button"
                              onClick={() => setExpandedTaskId(expanded ? null : task.taskId)}
                              aria-expanded={expanded}
                              aria-label={expanded ? '收起任务摘要' : '展开任务摘要'}
                              className="p-0.5 text-ink-500 hover:text-ink-900"
                            >
                              {expanded ? (
                                <ChevronDown className="w-3.5 h-3.5" />
                              ) : (
                                <ChevronRight className="w-3.5 h-3.5" />
                              )}
                            </button>
                            <span className="wb-mono text-[12.5px] text-ink-900 font-medium">
                              {task.taskId}
                            </span>
                            <button
                              type="button"
                              onClick={() => void handleCopyId(task.taskId)}
                              title="复制任务 ID"
                              className="p-0.5 text-ink-400 hover:text-brand-600"
                            >
                              {copiedId === task.taskId ? (
                                <Check className="w-3 h-3 text-success" />
                              ) : (
                                <Copy className="w-3 h-3" />
                              )}
                            </button>
                          </div>
                          <div className="wb-mono text-[12px] text-ink-500 mt-0.5 pl-5">
                            {formatDateTime(task.createdAt)}
                          </div>
                        </td>
                        <td className="py-3 px-3.5 align-top max-w-[360px]">
                          <div className="text-ink-900 font-medium truncate" title={task.baselineFileName}>
                            基准：{task.baselineFileName}
                          </div>
                          <div className="text-ink-600 text-[12.5px] truncate mt-0.5" title={task.targetFileName}>
                            目标：{task.targetFileName}
                          </div>
                        </td>
                        <td className="py-3 px-3.5 align-top whitespace-nowrap">
                          <span className="wb-badge wb-badge-brand">
                            {FORMAT_LABELS[task.formatFamily] || task.formatFamily}
                          </span>
                          <div className="wb-mono text-[12px] text-ink-500 mt-1">
                            {task.engineId} · {task.compareMode || 'default'}
                          </div>
                        </td>
                        <td className="py-3 px-3.5 align-top whitespace-nowrap">
                          <div className="flex items-center gap-1.5">
                            {activeRun ? (
                              <span className="wb-badge wb-badge-brand inline-flex items-center gap-1">
                                <Loader2 className="w-3 h-3 animate-spin" />
                                <span>{statusLabel}</span>
                              </span>
                            ) : (
                              <>
                                <span className={`wb-badge ${vMeta.badgeClass}`}>{vMeta.label}</span>
                                <span className="text-[12px] text-ink-500">{statusLabel}</span>
                              </>
                            )}
                          </div>
                        </td>
                        <td className="py-3 px-3.5 align-top text-right whitespace-nowrap">
                          <div className="inline-flex items-center gap-1.5">
                            {activeRun ? (
                              <button
                                type="button"
                                disabled={cancellingId === task.taskId}
                                onClick={() => void handleCancelTask(task.taskId)}
                                className="wb-btn-secondary h-8 px-2.5 text-[12px] text-danger border-danger-line inline-flex items-center gap-1"
                              >
                                {cancellingId === task.taskId ? (
                                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                                ) : (
                                  <Square className="w-3 h-3" />
                                )}
                                <span>取消</span>
                              </button>
                            ) : (
                              <button
                                type="button"
                                onClick={() => onRestoreTask(task)}
                                className="wb-btn-secondary h-8 px-2.5 text-[12px] inline-flex items-center gap-1"
                                title="在对应专业工作台恢复本次对比结果"
                              >
                                <ExternalLink className="w-3.5 h-3.5" />
                                <span>恢复结果</span>
                              </button>
                            )}
                            <button
                              type="button"
                              onClick={() => onRecompareFormat(task.formatFamily)}
                              className="wb-btn-secondary h-8 px-2.5 text-[12px] inline-flex items-center gap-1"
                              title="前往对应格式工作台发起新一轮对比"
                            >
                              <RotateCcw className="w-3.5 h-3.5" />
                              <span>重新对比</span>
                            </button>
                          </div>
                        </td>
                      </tr>
                      {expanded && (
                        <tr className="bg-surface-1/60">
                          <td colSpan={5} className="px-6 py-3">
                            <div className="flex flex-wrap items-center gap-x-6 gap-y-1.5 text-[12.5px] text-ink-600">
                              <span>
                                引擎标识：<span className="wb-mono text-ink-900">{task.engineId}</span>
                              </span>
                              <span>
                                比对模式：<span className="wb-mono text-ink-900">{task.compareMode || 'default'}</span>
                              </span>
                              <span>
                                创建时间：<span className="wb-mono text-ink-900">{formatDateTime(task.createdAt)}</span>
                              </span>
                              {task.completedAt && (
                                <span>
                                  完成时间：<span className="wb-mono text-ink-900">{formatDateTime(task.completedAt)}</span>
                                </span>
                              )}
                              <span>
                                执行状态：<span className="text-ink-900 font-medium">{statusLabel}</span>
                              </span>
                            </div>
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
      </section>
    </div>
  );
};

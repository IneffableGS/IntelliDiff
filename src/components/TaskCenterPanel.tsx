import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowUpRight,
  ExternalLink,
  Loader2,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
} from 'lucide-react';
import type { FormatFamily, UnifiedTaskSummaryItem } from '../types/unifiedCompare';
import { listCompareTasks } from '../utils/compareApi';
import { GlassRadioGroup } from './GlassRadioGroup';

export type TaskCenterMode = 'all' | 'history' | 'pending_review';

export interface TaskCenterPanelProps {
  initialMode?: TaskCenterMode;
  onCreateNew: () => void;
  onRestoreTask: (task: UnifiedTaskSummaryItem) => void;
  onRecompareFormat: (formatFamily: FormatFamily) => void;
  onOpenLedger: () => void;
  onOpenBatchJobs?: () => void;
}

const FORMAT_LABELS: Record<string, string> = {
  pdf: 'PDF 文档',
  image: '图片视觉',
  text: '纯文本',
  structured_data: '结构化数据',
  markdown: 'Markdown',
  code: '代码',
};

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
  failed: '失败',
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

  useEffect(() => {
    setMode(initialMode);
  }, [initialMode]);

  const fetchTasks = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await listCompareTasks({ limit: 100 });
      setTasks(list);
    } catch (err) {
      setError(err instanceof Error ? err.message : '获取对比任务列表失败');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void fetchTasks();
  }, [fetchTasks]);

  const stats = useMemo(() => {
    const total = tasks.length;
    const pendingReview = tasks.filter(
      (t) => t.verdict === 'REVIEW_REQUIRED' || t.verdict === 'INCOMPLETE'
    ).length;
    const withDiffs = tasks.filter((t) => t.verdict === 'FAIL').length;
    const passed = tasks.filter((t) => t.verdict === 'PASS').length;
    return { total, pendingReview, withDiffs, passed };
  }, [tasks]);

  const filteredTasks = useMemo(() => {
    const q = query.trim().toLowerCase();
    return tasks.filter((t) => {
      if (mode === 'history' && t.status !== 'succeeded') {
        return false;
      }
      if (mode === 'pending_review') {
        const needsRev =
          t.verdict === 'REVIEW_REQUIRED' ||
          t.verdict === 'INCOMPLETE' ||
          t.verdict === 'FAIL';
        if (!needsRev) return false;
      }
      if (formatFilter !== 'all' && t.formatFamily !== formatFilter) return false;
      if (statusFilter !== 'all' && t.status !== statusFilter) return false;
      if (q) {
        const hay = `${t.taskId} ${t.baselineFileName} ${t.targetFileName} ${t.engineId} ${t.formatFamily}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [tasks, mode, formatFilter, statusFilter, query]);

  const pageHeading = mode === 'history' ? '全部任务 · 历史记录' : '全部任务';
  const pageDesc =
    mode === 'history'
      ? '按时间回溯已完成的多格式对比历史，一键恢复结果视图或重新发起对比'
      : '统一检索、筛选与恢复各格式对比任务，并可快速切换至批量任务与验收台账';

  return (
    <div className="space-y-6">
      {/* Page Header — No decorative icon */}
      <section className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <h2 className="wb-title">{pageHeading}</h2>
          <p className="text-[13px] text-ink-600 mt-0.5">{pageDesc}</p>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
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
      </section>

      {/* 4-Cell KPI Strip */}
      <section className="glass-panel rounded-none">
        <div className="grid grid-cols-2 lg:grid-cols-4 divide-y lg:divide-y-0 lg:divide-x divide-border-strong/75">
          <div className="px-5 py-4 space-y-1">
            <div className="wb-meta">任务总数</div>
            <div className="wb-kpi-value text-[24px] text-ink-900">{stats.total}</div>
            <div className="wb-meta text-[12px]">统一任务表最近 100 条</div>
          </div>
          <div className="px-5 py-4 space-y-1">
            <div className="wb-meta">需复核 / 覆盖不全</div>
            <div className="wb-kpi-value text-[24px] text-warning">{stats.pendingReview}</div>
            <div className="wb-meta text-[12px]">Fail-Closed 需人工确认</div>
          </div>
          <div className="px-5 py-4 space-y-1">
            <div className="wb-meta">检出实质差异</div>
            <div className="wb-kpi-value text-[24px] text-danger">{stats.withDiffs}</div>
            <div className="wb-meta text-[12px]">裁定为不一致（FAIL）</div>
          </div>
          <div className="px-5 py-4 space-y-1">
            <div className="wb-meta">一致通过</div>
            <div className="wb-kpi-value text-[24px] text-success">{stats.passed}</div>
            <div className="wb-meta text-[12px]">完整覆盖且零实质差异</div>
          </div>
        </div>
      </section>

      {/* Main Task Table Workspace */}
      <section className="glass-panel rounded-none p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <GlassRadioGroup
            ariaLabel="任务中心视图切换"
            value={mode}
            onChange={(v) => setMode(v as TaskCenterMode)}
            options={[
              { value: 'all', label: '全部任务' },
              { value: 'history', label: '历史记录' },
              { value: 'pending_review', label: '待复核与差异' },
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
                className="wb-input h-9 pl-8 pr-3 text-[13px] w-56"
              />
            </div>

            <select
              value={formatFilter}
              onChange={(e) => setFormatFilter(e.target.value)}
              className="wb-input h-9 px-2.5 text-[13px]"
              aria-label="按格式筛选"
            >
              <option value="all">全部格式</option>
              <option value="pdf">PDF 文档</option>
              <option value="image">图片视觉</option>
              <option value="text">纯文本</option>
              <option value="structured_data">结构化数据</option>
              <option value="markdown">Markdown</option>
              <option value="code">代码</option>
            </select>

            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="wb-input h-9 px-2.5 text-[13px]"
              aria-label="按状态筛选"
            >
              <option value="all">全部状态</option>
              <option value="succeeded">已完成</option>
              <option value="running">执行中</option>
              <option value="queued">排队中</option>
              <option value="failed">失败</option>
              <option value="cancelled">已取消</option>
            </select>
          </div>
        </div>

        {error && (
          <div className="px-3.5 py-2.5 bg-red-50 border border-red-200 text-red-800 text-[13px] flex items-center gap-2">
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
              可通过左侧「新建对比」或各专业格式工作台发起对比，任务结果将自动沉淀至此
            </p>
            <div className="pt-1">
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
                  <th className="py-2.5 px-3.5 font-semibold">任务 ID / 时间</th>
                  <th className="py-2.5 px-3.5 font-semibold">对比文件（基准 vs 目标）</th>
                  <th className="py-2.5 px-3.5 font-semibold">格式与引擎</th>
                  <th className="py-2.5 px-3.5 font-semibold">状态 / 裁定</th>
                  <th className="py-2.5 px-3.5 font-semibold text-right">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-subtle text-[13px]">
                {filteredTasks.map((task) => {
                  const vMeta = VERDICT_META[task.verdict] || {
                    label: task.verdict || '—',
                    badgeClass: 'wb-badge-neutral',
                  };
                  const statusLabel = STATUS_LABELS[task.status] || task.status;
                  return (
                    <tr key={task.taskId} className="hover:bg-brand-50/35 transition-colors">
                      <td className="py-3 px-3.5 align-top whitespace-nowrap">
                        <div className="wb-mono text-[12.5px] text-ink-900 font-medium">
                          {task.taskId}
                        </div>
                        <div className="wb-mono text-[12px] text-ink-500 mt-0.5">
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
                          <span className={`wb-badge ${vMeta.badgeClass}`}>{vMeta.label}</span>
                          <span className="text-[12px] text-ink-500">{statusLabel}</span>
                        </div>
                      </td>
                      <td className="py-3 px-3.5 align-top text-right whitespace-nowrap">
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => onRestoreTask(task)}
                            className="wb-btn-secondary h-8 px-2.5 text-[12px] inline-flex items-center gap-1"
                            title="在对应专业工作台恢复本次对比结果"
                          >
                            <ExternalLink className="w-3.5 h-3.5" />
                            <span>恢复结果</span>
                          </button>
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

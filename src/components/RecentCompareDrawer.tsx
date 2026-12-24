import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  Ban,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  History,
  Loader2,
  RefreshCw,
  RotateCcw,
  Search,
  X,
} from 'lucide-react';
import type {
  FormatFamily,
  UnifiedTaskStatus,
  UnifiedTaskSummaryItem,
  UnifiedVerdict,
} from '../types/unifiedCompare';
import { cancelCompareTask, listCompareTasks } from '../utils/compareApi';
import {
  COMPARE_CODE_PATH,
  COMPARE_IMAGE_PATH,
  COMPARE_MARKDOWN_PATH,
  COMPARE_PDF_PATH,
  COMPARE_STRUCTURED_PATH,
  COMPARE_TEXT_PATH,
} from '../workbenchRoutes';
import { LiveTaskDuration } from './LiveTaskDuration';
import { SIDEBAR_NAV_ITEMS, type SidebarNavItem } from './SidebarNav';

type DrawerFilterMode = 'all' | 'active' | 'review' | 'passed';

interface RecentCompareDrawerProps {
  open: boolean;
  onClose: () => void;
  onNavigate: (item: SidebarNavItem) => void;
  onRestoreTask?: (task: UnifiedTaskSummaryItem) => void;
}

const FORMAT_LABELS: Record<FormatFamily, string> = {
  pdf: 'PDF',
  image: '图片',
  text: '纯文本',
  markdown: 'Markdown',
  code: '代码',
  structured_data: '结构化数据',
};

const FORMAT_ROUTE_MAP: Record<FormatFamily, string> = {
  pdf: COMPARE_PDF_PATH,
  image: COMPARE_IMAGE_PATH,
  text: COMPARE_TEXT_PATH,
  markdown: COMPARE_MARKDOWN_PATH,
  code: COMPARE_CODE_PATH,
  structured_data: COMPARE_STRUCTURED_PATH,
};

function isActiveStatus(status: UnifiedTaskStatus): boolean {
  return status === 'queued' || status === 'running';
}

function formatTimestamp(ts?: string | null): string {
  if (!ts) return '—';
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts;
  return d.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  });
}

function renderStatusBadge(status: UnifiedTaskStatus, verdict: UnifiedVerdict): React.ReactNode {
  if (status === 'running' || status === 'queued') {
    return (
      <span className="wb-badge wb-badge-brand inline-flex items-center gap-1">
        <Loader2 className="w-3 h-3 animate-spin" />
        <span>{status === 'queued' ? '排队中' : '执行中'}</span>
      </span>
    );
  }
  if (status === 'cancelled') {
    return (
      <span className="wb-badge wb-badge-neutral inline-flex items-center gap-1">
        <Ban className="w-3 h-3" />
        <span>已取消</span>
      </span>
    );
  }
  if (status === 'failed') {
    return (
      <span className="wb-badge wb-badge-danger inline-flex items-center gap-1">
        <AlertTriangle className="w-3 h-3" />
        <span>执行失败</span>
      </span>
    );
  }
  if (verdict === 'PASS') {
    return (
      <span className="wb-badge wb-badge-success inline-flex items-center gap-1">
        <CheckCircle2 className="w-3 h-3" />
        <span>一致通过</span>
      </span>
    );
  }
  if (verdict === 'FAIL') {
    return (
      <span className="wb-badge wb-badge-danger inline-flex items-center gap-1">
        <AlertTriangle className="w-3 h-3" />
        <span>存在差异</span>
      </span>
    );
  }
  if (verdict === 'REVIEW_REQUIRED') {
    return (
      <span className="wb-badge wb-badge-warning inline-flex items-center gap-1">
        <Clock className="w-3 h-3" />
        <span>待复核</span>
      </span>
    );
  }
  return (
    <span className="wb-badge wb-badge-neutral inline-flex items-center gap-1">
      <AlertTriangle className="w-3 h-3" />
      <span>覆盖不全</span>
    </span>
  );
}

/**
 * Lightweight right-side slide-over drawer hosting recent multi-format single-run
 * comparisons with unified backend-anchored live elapsed-time tracking.
 */
export const RecentCompareDrawer: React.FC<RecentCompareDrawerProps> = ({
  open,
  onClose,
  onNavigate,
  onRestoreTask,
}) => {
  const [tasks, setTasks] = useState<UnifiedTaskSummaryItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [filterMode, setFilterMode] = useState<DrawerFilterMode>('all');
  const [formatFilter, setFormatFilter] = useState<string>('all');
  const [query, setQuery] = useState('');
  const [cancellingId, setCancellingId] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);

  const fetchTasks = useCallback(async (silent = false) => {
    if (!silent) {
      setLoading(true);
      setError(null);
    }
    try {
      const items = await listCompareTasks({ limit: 60 });
      setTasks(items);
    } catch (err) {
      if (!silent) {
        setError(err instanceof Error ? err.message : '获取最近对比记录失败');
      }
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!open) return;
    void fetchTasks();
  }, [open, fetchTasks]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  const stats = useMemo(() => {
    let active = 0;
    let review = 0;
    let passed = 0;
    for (const t of tasks) {
      if (isActiveStatus(t.status)) active += 1;
      if (t.status === 'succeeded' && (t.verdict === 'REVIEW_REQUIRED' || t.verdict === 'FAIL' || t.verdict === 'INCOMPLETE')) {
        review += 1;
      }
      if (t.status === 'succeeded' && t.verdict === 'PASS') passed += 1;
    }
    return { all: tasks.length, active, review, passed };
  }, [tasks]);

  useEffect(() => {
    if (!open || stats.active === 0) return;
    const timer = window.setInterval(() => {
      void fetchTasks(true);
    }, 4000);
    return () => window.clearInterval(timer);
  }, [open, stats.active, fetchTasks]);

  const filteredTasks = useMemo(() => {
    const q = query.trim().toLowerCase();
    return tasks.filter((t) => {
      if (filterMode === 'active' && !isActiveStatus(t.status)) return false;
      if (
        filterMode === 'review' &&
        !(t.status === 'succeeded' && (t.verdict === 'REVIEW_REQUIRED' || t.verdict === 'FAIL' || t.verdict === 'INCOMPLETE'))
      ) {
        return false;
      }
      if (filterMode === 'passed' && !(t.status === 'succeeded' && t.verdict === 'PASS')) {
        return false;
      }
      if (formatFilter !== 'all' && t.formatFamily !== formatFilter) return false;
      if (q) {
        const hay = `${t.taskId} ${t.baselineFileName} ${t.targetFileName} ${t.engineId} ${t.formatFamily} ${t.compareMode || ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [tasks, filterMode, formatFilter, query]);

  const handleCancel = async (taskId: string) => {
    setCancellingId(taskId);
    try {
      await cancelCompareTask(taskId);
      await fetchTasks(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : '取消任务失败');
    } finally {
      setCancellingId(null);
    }
  };

  const handleRecompare = (formatFamily: FormatFamily) => {
    const targetPath = FORMAT_ROUTE_MAP[formatFamily] || '/';
    const matched = SIDEBAR_NAV_ITEMS.find((item) => item.path === targetPath) ?? SIDEBAR_NAV_ITEMS[0];
    if (matched) {
      onNavigate(matched);
    }
    onClose();
  };

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end"
      role="dialog"
      aria-modal="true"
      aria-label="最近单次对比记录"
    >
      <div
        className="fixed inset-0 wb-glass-backdrop"
        onClick={onClose}
        aria-hidden="true"
      />
      <aside className="relative z-10 w-full max-w-[540px] h-full wb-glass-panel flex flex-col overflow-hidden">
        {/* Drawer Header */}
        <div className="px-5 py-4 border-b border-ink-900/10 flex items-center justify-between gap-3 shrink-0">
          <div className="flex items-center gap-2.5 min-w-0">
            <History className="w-4 h-4 text-brand-700 shrink-0" />
            <div className="min-w-0">
              <h2 className="font-serif font-semibold text-[16px] text-ink-900 truncate">
                最近对比
              </h2>
              <p className="text-[12px] text-ink-500 truncate">
                多格式单次对比记录与执行中任务控制
              </p>
            </div>
          </div>
          <div className="flex items-center gap-1.5 shrink-0">
            <button
              type="button"
              onClick={() => void fetchTasks()}
              disabled={loading}
              className="wb-btn-subtle h-8 px-2.5 text-[12.5px] inline-flex items-center gap-1.5"
              title="刷新最近对比记录"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
              <span>刷新</span>
            </button>
            <button
              type="button"
              onClick={onClose}
              className="p-1.5 text-ink-500 hover:text-ink-900 transition-colors"
              aria-label="关闭最近对比抽屉"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* 4-Cell Clickable Hairline KPI Filter Strip */}
        <div className="px-5 pt-4 shrink-0">
          <div className="wb-hairline-grid grid-cols-4">
            {(
              [
                { id: 'all', label: '全部', count: stats.all },
                { id: 'active', label: '执行中', count: stats.active },
                { id: 'review', label: '待复核/差异', count: stats.review },
                { id: 'passed', label: '一致通过', count: stats.passed },
              ] as const
            ).map((cell) => {
              const active = filterMode === cell.id;
              return (
                <button
                  key={cell.id}
                  type="button"
                  onClick={() => setFilterMode(cell.id)}
                  className={`wb-hairline-cell px-3 py-2.5 text-left transition-colors ${
                    active ? 'bg-brand-600/8 text-brand-700' : 'hover:bg-brand-600/4'
                  }`}
                >
                  <div className="text-[11.5px] text-ink-500 truncate">{cell.label}</div>
                  <div className={`wb-num text-[18px] font-semibold mt-0.5 ${active ? 'text-brand-700' : 'text-ink-900'}`}>
                    {cell.count}
                  </div>
                </button>
              );
            })}
          </div>
        </div>

        {/* Single-Row Search & Format Filter */}
        <div className="px-5 py-3 flex items-center gap-2 shrink-0">
          <div className="relative flex-1 min-w-0">
            <Search className="w-3.5 h-3.5 text-ink-400 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="搜索文件名、任务 ID 或引擎…"
              className="wb-input w-full h-8 pl-8 pr-2.5 text-[12.5px]"
            />
          </div>
          <select
            value={formatFilter}
            onChange={(e) => setFormatFilter(e.target.value)}
            aria-label="按格式筛选"
            className="wb-input h-8 px-2.5 text-[12.5px] shrink-0"
          >
            <option value="all">全部格式</option>
            <option value="pdf">PDF</option>
            <option value="image">图片</option>
            <option value="text">纯文本</option>
            <option value="markdown">Markdown</option>
            <option value="code">代码</option>
            <option value="structured_data">结构化数据</option>
          </select>
        </div>

        {/* Error Banner */}
        {error && (
          <div className="mx-5 mb-3 px-3 py-2 border border-danger/25 bg-danger/5 text-danger text-[12.5px] flex items-center justify-between gap-2 shrink-0">
            <span className="truncate">{error}</span>
            <button
              type="button"
              onClick={() => setError(null)}
              className="text-danger/70 hover:text-danger shrink-0"
              aria-label="关闭错误提示"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        )}

        {/* Task List */}
        <div className="flex-1 overflow-y-auto px-5 pb-5 space-y-2.5">
          {loading && tasks.length === 0 ? (
            <div className="py-16 flex flex-col items-center justify-center text-ink-500 gap-2 text-[13px]">
              <Loader2 className="w-5 h-5 animate-spin text-brand-600" />
              <span>正在加载最近对比记录…</span>
            </div>
          ) : filteredTasks.length === 0 ? (
            <div className="py-16 text-center space-y-1.5">
              <p className="text-[14px] font-medium text-ink-800">暂无符合条件的对比记录</p>
              <p className="text-[12.5px] text-ink-500">
                发起任意格式的单次对比后，执行进度与记录将自动汇总在此。
              </p>
            </div>
          ) : (
            filteredTasks.map((task) => {
              const active = isActiveStatus(task.status);
              const expanded = expandedId === task.taskId;
              return (
                <div
                  key={task.taskId}
                  className="border border-ink-900/10 bg-white/65 px-3.5 py-3 space-y-2 rounded-[3px]"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0 space-y-1">
                      <div className="flex items-center gap-1.5 flex-wrap">
                        <span className="wb-badge wb-badge-neutral text-[11px]">
                          {FORMAT_LABELS[task.formatFamily] || task.formatFamily}
                        </span>
                        {renderStatusBadge(task.status, task.verdict)}
                      </div>
                      <div className="text-[13px] font-medium text-ink-900 break-all leading-snug">
                        {task.baselineFileName || '基线文件'}{' '}
                        <span className="text-ink-400">→</span>{' '}
                        {task.targetFileName || '目标文件'}
                      </div>
                    </div>

                    <div className="flex items-center gap-1 shrink-0">
                      {active ? (
                        <button
                          type="button"
                          onClick={() => void handleCancel(task.taskId)}
                          disabled={cancellingId === task.taskId}
                          className="wb-btn-subtle h-7 px-2 text-[12px] text-danger border-danger/25 inline-flex items-center gap-1"
                        >
                          {cancellingId === task.taskId ? (
                            <Loader2 className="w-3 h-3 animate-spin" />
                          ) : (
                            <Ban className="w-3 h-3" />
                          )}
                          <span>取消</span>
                        </button>
                      ) : (
                        <>
                          {onRestoreTask && (
                            <button
                              type="button"
                              onClick={() => {
                                onRestoreTask(task);
                                onClose();
                              }}
                              className="wb-btn-subtle h-7 px-2 text-[12px] text-brand-700 border-brand-600/25 inline-flex items-center gap-1"
                              title="恢复查看该历史任务详情"
                            >
                              <span>查看结果</span>
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => handleRecompare(task.formatFamily)}
                            className="wb-btn-subtle h-7 px-2 text-[12px] inline-flex items-center gap-1"
                            title="跳转至对应工作台发起新对比"
                          >
                            <RotateCcw className="w-3 h-3" />
                            <span>再次对比</span>
                          </button>
                        </>
                      )}
                      <button
                        type="button"
                        onClick={() => setExpandedId(expanded ? null : task.taskId)}
                        className="p-1 text-ink-500 hover:text-ink-900"
                        aria-label={expanded ? '收起技术详情' : '展开技术详情'}
                      >
                        {expanded ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                      </button>
                    </div>
                  </div>

                  <div className="flex items-center justify-between gap-2 text-[11.5px] text-ink-500">
                    <span className="wb-mono truncate">
                      {task.engineId} · {task.compareMode || 'default'}
                    </span>
                    <div className="flex items-center gap-2 shrink-0">
                      <LiveTaskDuration
                        status={task.status}
                        createdAt={task.createdAt}
                        finishedAt={task.finishedAt}
                        prefix={active ? '已运行 ' : '耗时 '}
                      />
                      <span className="text-ink-300" aria-hidden="true">·</span>
                      <span className="wb-num">
                        {formatTimestamp(task.finishedAt || task.createdAt)}
                      </span>
                    </div>
                  </div>

                  {task.errorMessage && (
                    <div className="text-[12px] text-danger bg-danger/5 px-2.5 py-1.5 border border-danger/20 break-words">
                      {task.errorMessage}
                    </div>
                  )}

                  {expanded && (
                    <div className="pt-2 border-t border-ink-900/8 grid grid-cols-2 gap-x-3 gap-y-1 text-[11.5px] text-ink-600">
                      <div className="col-span-2 truncate">
                        任务编号：<span className="wb-mono text-ink-900">{task.taskId}</span>
                      </div>
                      <div>
                        引擎版本：<span className="wb-mono text-ink-900">{task.engineVersion || '—'}</span>
                      </div>
                      <div>
                        发起人：<span className="text-ink-900">{task.createdBy || '—'}</span>
                      </div>
                      <div>
                        创建时间：<span className="wb-num text-ink-900">{formatTimestamp(task.createdAt)}</span>
                      </div>
                      <div>
                        完成时间：<span className="wb-num text-ink-900">{formatTimestamp(task.finishedAt)}</span>
                      </div>
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      </aside>
    </div>
  );
};

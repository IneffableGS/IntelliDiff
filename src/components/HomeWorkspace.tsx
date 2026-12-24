import React, { useMemo, useState } from 'react';
import {
  AlertCircle,
  ArrowUpRight,
  Clock,
  Loader2,
  RefreshCw,
} from 'lucide-react';
import { useHomeSummary } from '../hooks/useHomeSummary';
import { useLiveNow } from '../hooks/useLiveNow';
import { LiveTaskDuration } from './LiveTaskDuration';
import { parseUtcTimestampMs } from '../utils/taskDuration';
import { GlassRadioGroup } from './GlassRadioGroup';
import type {
  HomeActionInboxItem,
  HomeBatchJobItem,
  HomeCapabilities,
  HomeServiceHealthStatus,
} from '../types/home';
import {
  COMPARE_NEW_PATH,
  COMPARE_PDF_PATH,
  REPORTS_PATH,
  SETTINGS_AUDIT_PATH,
  SETTINGS_DIAGNOSTICS_PATH,
  TASKS_BATCH_PATH,
  TASKS_SCHEDULES_PATH,
  VERIFICATION_RECORDS_PATH,
  VERIFY_MANUAL_PATH,
  VERIFY_POLICY_PATH,
} from '../workbenchRoutes';

export interface HomeNavigateOptions {
  recordId?: string;
  jobId?: string;
  taskId?: string;
  formatFamily?: string;
}

export interface HomeWorkspaceProps {
  userRole?: string;
  onNavigatePath: (path: string, options?: HomeNavigateOptions) => void;
}

type InboxFilter = 'all' | 'batch_job' | 'verification_record' | 'compare_task';

const PIPELINE_STAGES: ReadonlyArray<{ key: HomeBatchJobItem['stage']; label: string }> = [
  { key: 'fetch', label: '数据获取' },
  { key: 'pair', label: '文件配对' },
  { key: 'compare', label: '内容对比' },
  { key: 'verdict', label: '结果裁定' },
  { key: 'archived', label: '证据归档' },
];

const STAGE_ORDER: Record<HomeBatchJobItem['stage'], number> = {
  fetch: 0,
  pair: 1,
  compare: 2,
  verdict: 3,
  archived: 4,
  failed: 2,
};

function formatBeijingTime(iso?: string | null, withDate = false): string {
  const ms = parseUtcTimestampMs(iso);
  if (ms === null) return '—';
  const d = new Date(ms);
  const parts = new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).formatToParts(d);
  const get = (t: string) => parts.find((p) => p.type === t)?.value ?? '';
  if (withDate) return `${get('month')}-${get('day')} ${get('hour')}:${get('minute')}`;
  return `${get('hour')}:${get('minute')}`;
}

function formatBeijingClock(ms: number | null): string {
  if (!ms) return '—';
  const d = new Date(ms);
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).format(d);
}

function formatCountdown(targetIso: string | null | undefined, nowMs: number): string {
  const targetMs = parseUtcTimestampMs(targetIso);
  if (targetMs === null) return '未排期';
  const diffSec = Math.round((targetMs - nowMs) / 1000);
  if (diffSec <= 0) return '即将触发';
  const hours = Math.floor(diffSec / 3600);
  const mins = Math.floor((diffSec % 3600) / 60);
  const secs = diffSec % 60;
  if (hours > 24) {
    const days = Math.floor(hours / 24);
    return `${days} 天 ${hours % 24} 小时后`;
  }
  if (hours > 0) return `${hours} 小时 ${String(mins).padStart(2, '0')} 分后`;
  if (mins > 0) return `${mins} 分 ${String(secs).padStart(2, '0')} 秒后`;
  return `${secs} 秒后`;
}

function healthBadgeClass(status: HomeServiceHealthStatus): string {
  if (status === 'healthy') return 'wb-badge-success';
  if (status === 'error' || status === 'degraded') return 'wb-badge-danger';
  return '';
}

function statusBadgeClass(status: string): string {
  const s = (status || '').toUpperCase();
  if (s === 'PASS' || s === 'COMPLETED' || s === 'SUCCEEDED' || s === 'SUCCESS') {
    return 'wb-badge-success';
  }
  if (s === 'FAIL' || s === 'FAILED' || s === 'INTERRUPTED' || s === 'TIMEOUT' || s === 'COMPLETED_WITH_ERRORS') {
    return 'wb-badge-danger';
  }
  if (s === 'RUNNING' || s === 'PENDING' || s === 'QUEUED' || s === 'CANCELLING' || s === 'REVIEW_REQUIRED' || s === 'PENDING_RETEST') {
    return 'wb-badge-brand';
  }
  return '';
}

interface QuickEntry {
  id: string;
  label: string;
  hint: string;
  path: string;
  visible: boolean;
}

function buildQuickEntries(caps: HomeCapabilities | null): QuickEntry[] {
  const entries: QuickEntry[] = [
    {
      id: 'verify-policy',
      label: '保单核验',
      hint: '核心字段与保障表核验',
      path: VERIFY_POLICY_PATH,
      visible: Boolean(caps?.canVerifyPolicy),
    },
    {
      id: 'verify-manual',
      label: '说明书核验',
      hint: '跨页续表与条款核验',
      path: VERIFY_MANUAL_PATH,
      visible: Boolean(caps?.canVerifyPolicy),
    },
    {
      id: 'compare-pdf',
      label: 'PDF 对比',
      hint: '双版文档精准坐标比对',
      path: COMPARE_PDF_PATH,
      visible: true,
    },
    {
      id: 'compare-new',
      label: '多格式对比',
      hint: '图片 / 文本 / 代码 / 数据',
      path: COMPARE_NEW_PATH,
      visible: Boolean(caps?.canCreateCompare),
    },
    {
      id: 'tasks-batch',
      label: '批量任务',
      hint: '批次队列与断点续跑',
      path: TASKS_BATCH_PATH,
      visible: true,
    },
    {
      id: 'verification-records',
      label: '验收台账',
      hint: '核验明细与证据归档',
      path: VERIFICATION_RECORDS_PATH,
      visible: true,
    },
    {
      id: 'reports',
      label: '报告中心',
      hint: '批次与单案报告导出',
      path: REPORTS_PATH,
      visible: caps ? caps.canViewReports : true,
    },
    {
      id: 'audit',
      label: '操作审计',
      hint: '全链路变更留痕追溯',
      path: SETTINGS_AUDIT_PATH,
      visible: Boolean(caps?.canViewAudit),
    },
  ];
  return entries.filter((e) => e.visible);
}

const StageTrack: React.FC<{ stage: HomeBatchJobItem['stage']; status: string }> = ({
  stage,
  status,
}) => {
  const currentIdx = STAGE_ORDER[stage] ?? 0;
  const isFailed = stage === 'failed' || status === 'FAILED' || status === 'INTERRUPTED';
  const isRunning = status === 'RUNNING' || status === 'CANCELLING';
  return (
    <div className="flex items-center gap-1 flex-wrap pt-1.5" aria-label="作业阶段">
      {PIPELINE_STAGES.map((st, idx) => {
        const done = !isFailed && (stage === 'archived' || idx < currentIdx);
        const active = idx === currentIdx && (isRunning || isFailed || stage !== 'archived');
        return (
          <React.Fragment key={st.key}>
            <span
              className={`text-[12px] leading-none px-1.5 py-0.5 border transition-colors ${
                isFailed && active
                  ? 'border-danger/45 text-danger bg-danger-soft/70 font-medium'
                  : done
                    ? 'border-brand-600/25 text-brand-700 bg-brand-50/70'
                    : active
                      ? 'border-brand-600 text-brand-700 bg-brand-50 font-semibold'
                      : 'border-border-subtle text-ink-400 bg-surface-0/30'
              }`}
            >
              {st.label}
            </span>
            {idx < PIPELINE_STAGES.length - 1 && (
              <span className="text-[12px] text-ink-400 select-none" aria-hidden="true">
                →
              </span>
            )}
          </React.Fragment>
        );
      })}
    </div>
  );
};

export const HomeWorkspace: React.FC<HomeWorkspaceProps> = ({ onNavigatePath }) => {
  const { data, loading, refreshing, error, isStale, lastFetchedAt, refresh } = useHomeSummary();
  const [inboxFilter, setInboxFilter] = useState<InboxFilter>('all');

  const hasScheduleCountdown = Boolean(
    data?.scheduledOperations?.scheduleEnabled && data?.scheduledOperations?.nextScheduledAt
  );
  const liveClockMs = useLiveNow(hasScheduleCountdown, 1000);

  const quickEntries = useMemo(
    () => buildQuickEntries(data?.capabilities ?? null),
    [data?.capabilities]
  );

  const inboxItems = useMemo(() => {
    const all = data?.actionInbox?.items ?? [];
    if (inboxFilter === 'all') return all;
    return all.filter((item) => item.kind === inboxFilter);
  }, [data?.actionInbox?.items, inboxFilter]);

  const handleInboxClick = (item: HomeActionInboxItem) => {
    if (item.kind === 'verification_record') {
      onNavigatePath(VERIFICATION_RECORDS_PATH, { recordId: item.entityId });
      return;
    }
    if (item.kind === 'batch_job') {
      onNavigatePath(TASKS_BATCH_PATH, { jobId: item.entityId });
      return;
    }
    onNavigatePath(item.targetPath, {
      taskId: item.entityId,
      formatFamily: item.filterParams?.formatFamily,
    });
  };

  const overall = data?.serviceHealth;
  const businessDateText = data?.businessDate
    ? `${data.businessDate}（北京时间）`
    : '加载中…';

  const kpiCards = [
    {
      key: 'pending',
      label: '待处理事项',
      entry: data?.metrics?.pendingActions,
      sub: data?.metrics?.pendingActions?.available
        ? `复核 ${data.metrics.pendingActions.breakdown.reviewRecords ?? 0} · 批异常 ${data.metrics.pendingActions.breakdown.abnormalBatchJobs ?? 0} · 单次异常 ${data.metrics.pendingActions.breakdown.failedCompareTasks ?? 0}`
        : data?.metrics?.pendingActions
          ? '数据暂不可用'
          : '—',
      tone:
        (data?.metrics?.pendingActions?.value ?? 0) > 0
          ? 'wb-hairline-cell-danger'
          : '',
      valueClass:
        (data?.metrics?.pendingActions?.value ?? 0) > 0 ? 'text-danger' : 'text-ink-900',
      onClick: () => {
        const abnJobs = data?.metrics?.pendingActions?.breakdown.abnormalBatchJobs ?? 0;
        const revRecs = data?.metrics?.pendingActions?.breakdown.reviewRecords ?? 0;
        onNavigatePath(abnJobs > 0 && revRecs === 0 ? TASKS_BATCH_PATH : VERIFICATION_RECORDS_PATH);
      },
    },
    {
      key: 'running',
      label: '运行中任务',
      entry: data?.metrics?.runningTasks,
      sub: data?.metrics?.runningTasks?.available
        ? `批量作业 ${data.metrics.runningTasks.breakdown.batchJobs ?? 0} · 单次对比 ${data.metrics.runningTasks.breakdown.compareTasks ?? 0}`
        : data?.metrics?.runningTasks
          ? '数据暂不可用'
          : '—',
      tone:
        (data?.metrics?.runningTasks?.value ?? 0) > 0
          ? 'wb-hairline-cell-brand'
          : '',
      valueClass:
        (data?.metrics?.runningTasks?.value ?? 0) > 0 ? 'text-brand-700' : 'text-ink-900',
      onClick: () => onNavigatePath(TASKS_BATCH_PATH),
    },
    {
      key: 'completed',
      label: '今日已完成核验',
      entry: data?.metrics?.completedToday,
      sub: data?.metrics?.completedToday?.available
        ? `一致 ${data.metrics.completedToday.breakdown.passDocumentsToday ?? 0} · 总执行 ${data.metrics.completedToday.breakdown.rawExecutionsToday ?? 0} 次`
        : data?.metrics?.completedToday
          ? '数据暂不可用'
          : '—',
      tone: '',
      valueClass: 'text-ink-900',
      onClick: () => onNavigatePath(VERIFICATION_RECORDS_PATH),
    },
    {
      key: 'exceptions',
      label: '异常与失败',
      entry: data?.metrics?.exceptionsAndFailures,
      sub: data?.metrics?.exceptionsAndFailures?.available
        ? `批次 ${((data.metrics.exceptionsAndFailures.breakdown.failedBatchJobs ?? 0) + (data.metrics.exceptionsAndFailures.breakdown.interruptedBatchJobs ?? 0))} · 单次 ${data.metrics.exceptionsAndFailures.breakdown.failedCompareTasks ?? 0}`
        : data?.metrics?.exceptionsAndFailures
          ? '数据暂不可用'
          : '—',
      tone:
        (data?.metrics?.exceptionsAndFailures?.value ?? 0) > 0
          ? 'wb-hairline-cell-danger'
          : '',
      valueClass:
        (data?.metrics?.exceptionsAndFailures?.value ?? 0) > 0 ? 'text-danger' : 'text-ink-900',
      onClick: () => onNavigatePath(TASKS_BATCH_PATH),
    },
  ];

  const runningBatchJobs = data?.activeOperations?.runningBatchJobs ?? [];
  const runningCompareTasks = data?.activeOperations?.runningCompareTasks ?? [];
  const recentBatchJobs = data?.activeOperations?.recentBatchJobs ?? [];
  const recentWorkspaceItems = data?.recentWorkspace?.items ?? [];

  return (
    <div className="space-y-6 sm:space-y-7">
      {/* Area 1: Frameless Header (zero decorative icon before title, no duplicate + 新建对比 CTA) */}
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div className="space-y-1 min-w-0">
          <h2 className="wb-title text-ink-900">首页</h2>
          <p className="wb-meta text-ink-600">
            统一工作门户 · {businessDateText}
            {data?.capabilities?.canViewAudit && typeof data.metrics?.auditActivityToday === 'number' && (
              <span className="ml-1.5 text-ink-500">
                · 今日审计记录 <span className="wb-num text-ink-800">{data.metrics.auditActivityToday}</span> 条
              </span>
            )}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          {overall && (
            <span
              className={`wb-badge ${
                overall.overallStatus === 'healthy'
                  ? 'wb-badge-success'
                  : overall.overallStatus === 'error'
                    ? 'wb-badge-danger'
                    : 'wb-badge-danger'
              }`}
              title={`最近检测：${formatBeijingTime(overall.checkedAt, true)}`}
            >
              {overall.overallLabel}
            </span>
          )}
          {lastFetchedAt && (
            <span className={`wb-meta text-[12.5px] wb-num hidden sm:inline ${isStale ? 'text-danger' : 'text-ink-500'}`}>
              {isStale ? '数据过期 · 上次 ' : '更新于 '}
              {formatBeijingClock(lastFetchedAt)}
            </span>
          )}
          <button
            type="button"
            onClick={() => refresh(true)}
            disabled={refreshing}
            className="wb-btn-secondary h-9 px-3.5 text-[13px]"
          >
            {refreshing ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <RefreshCw className="w-3.5 h-3.5" />
            )}
            <span>刷新</span>
          </button>
        </div>
      </header>

      {/* Non-blocking error/stale banner */}
      {error && (
        <div
          role="alert"
          className="glass-panel px-4 py-3 flex items-center justify-between gap-3 border-danger/30 text-[13.5px] text-danger"
        >
          <div className="flex items-center gap-2 min-w-0">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span className="truncate">
              {isStale ? `实时刷新失败，当前保留上次快照：${error}` : `加载首页态势失败：${error}`}
            </span>
          </div>
          <button
            type="button"
            onClick={() => refresh(true)}
            className="wb-btn-secondary h-8 px-3 text-[12.5px] shrink-0"
          >
            重试
          </button>
        </div>
      )}

      {/* Area 2: 4-Cell Live Operational KPI Hairline Strip */}
      <section aria-label="实时作业态势" className="glass-panel overflow-hidden">
        <div className="wb-hairline-grid grid grid-cols-2 lg:grid-cols-4">
          {kpiCards.map((kpi) => {
            const displayVal = loading && !data
              ? '…'
              : kpi.entry?.available && typeof kpi.entry.value === 'number'
                ? String(kpi.entry.value)
                : '—';
            return (
              <button
                key={kpi.key}
                type="button"
                onClick={kpi.onClick}
                title={kpi.entry?.definition || kpi.label}
                className={`wb-hairline-cell ${kpi.tone} text-left flex flex-col justify-between gap-2.5 px-5 py-4.5 sm:px-6 sm:py-5 hover:bg-brand-50/45 transition-colors focus-visible:outline-none focus-visible:shadow-[inset_0_0_0_1px_var(--color-brand-600)] cursor-pointer`}
              >
                <div className="flex items-center justify-between gap-2 w-full">
                  <span className="wb-meta font-medium text-ink-700">{kpi.label}</span>
                  <ArrowUpRight className="w-3.5 h-3.5 text-ink-400 shrink-0" />
                </div>
                <div className={`wb-kpi-value wb-num transition-colors ${kpi.valueClass}`}>
                  {displayVal}
                </div>
                <div className="wb-meta text-[12.5px] text-ink-500 truncate w-full">
                  {kpi.sub}
                </div>
              </button>
            );
          })}
        </div>
      </section>

      {/* Main 2-Column Workspace Grid */}
      <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1.65fr)_minmax(310px,1fr)] gap-6 items-start">
        {/* Left Column: Action Inbox + Operations Feed */}
        <div className="space-y-6 min-w-0">
          {/* Area 3: Action Inbox (待处理事项) */}
          <section aria-label="待处理事项" className="glass-panel">
            <div className="px-5 sm:px-6 py-4 border-b border-border-subtle flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2.5 min-w-0">
                <h3 className="wb-subtitle text-ink-900">待处理事项</h3>
                <span className="wb-badge wb-num">
                  {data?.actionInbox?.totalCount ?? '—'}
                </span>
              </div>

              <GlassRadioGroup<InboxFilter>
                ariaLabel="待处理事项分类"
                value={inboxFilter}
                onChange={setInboxFilter}
                options={[
                  { value: 'all', label: '全部' },
                  { value: 'batch_job', label: `异常批次 ${data?.actionInbox?.countsByKind.batch_job ?? 0}` },
                  { value: 'verification_record', label: `核验单据 ${data?.actionInbox?.countsByKind.verification_record ?? 0}` },
                  { value: 'compare_task', label: `异常任务 ${data?.actionInbox?.countsByKind.compare_task ?? 0}` },
                ]}
              />
            </div>

            {loading && !data ? (
              <div className="px-6 py-10 text-center wb-meta text-ink-500 flex items-center justify-center gap-2">
                <Loader2 className="w-4 h-4 animate-spin text-brand-600" />
                <span>正在汇总待处理事项…</span>
              </div>
            ) : data?.sectionStatus?.actionInbox?.status === 'unavailable' ? (
              <div className="px-6 py-10 text-center wb-meta text-danger">
                待处理事项查询暂时不可用，请稍后刷新重试。
              </div>
            ) : inboxItems.length === 0 ? (
              <div className="px-6 py-10 text-center space-y-1">
                <div className="text-[14px] font-medium text-ink-800">当前无待处理事项</div>
                <p className="wb-meta text-ink-500">
                  {inboxFilter === 'all'
                    ? '所有已归档核验记录均已通过，且无失败或中断的批量作业。'
                    : '当前筛选分类下暂无需要人工介入的事项。'}
                </p>
              </div>
            ) : (
              <div className="divide-y divide-border-subtle/80">
                {inboxItems.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => handleInboxClick(item)}
                    className="w-full px-5 sm:px-6 py-3.5 text-left flex items-start justify-between gap-3 hover:bg-brand-50/40 transition-colors cursor-pointer group focus-visible:outline-none focus-visible:shadow-[inset_0_0_0_1px_var(--color-brand-600)]"
                  >
                    <div className="flex items-start gap-3 min-w-0">
                      <span
                        className={`mt-1.5 w-1.5 h-1.5 shrink-0 ${
                          item.urgency === 'high'
                            ? 'bg-danger'
                            : item.urgency === 'medium'
                              ? 'bg-brand-600'
                              : 'bg-ink-400'
                        }`}
                        aria-hidden="true"
                      />
                      <div className="min-w-0 space-y-0.5">
                        <div className="flex flex-wrap items-center gap-2 min-w-0">
                          <span className="text-[14px] font-medium text-ink-900 truncate max-w-[360px] group-hover:text-brand-700 transition-colors">
                            {item.title}
                          </span>
                          <span className={`wb-badge ${statusBadgeClass(item.status)}`}>
                            {item.statusLabel}
                          </span>
                        </div>
                        <p className="wb-meta text-[12.5px] text-ink-500 truncate max-w-[560px]">
                          {item.subtitle}
                        </p>
                      </div>
                    </div>

                    <div className="flex flex-col items-end gap-1 shrink-0 text-right">
                      <span className="wb-meta text-[12px] text-ink-500 wb-num">
                        {formatBeijingTime(item.occurredAt, true)}
                      </span>
                      <span className="text-[12px] text-brand-600 inline-flex items-center gap-0.5 opacity-80 group-hover:opacity-100">
                        <span>查看</span>
                        <ArrowUpRight className="w-3 h-3" />
                      </span>
                    </div>
                  </button>
                ))}
              </div>
            )}
          </section>

          {/* Area 4: Active Operations & Activity Feed (作业动态) */}
          <section aria-label="作业动态" className="glass-panel">
            <div className="px-5 sm:px-6 py-4 border-b border-border-subtle flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2.5">
                <h3 className="wb-subtitle text-ink-900">作业动态</h3>
                {(runningBatchJobs.length + runningCompareTasks.length) > 0 && (
                  <span className="wb-badge wb-badge-brand wb-num">
                    进行中 {runningBatchJobs.length + runningCompareTasks.length}
                  </span>
                )}
              </div>
              <button
                type="button"
                onClick={() => onNavigatePath(TASKS_BATCH_PATH)}
                className="text-[13px] text-brand-700 hover:text-brand-800 inline-flex items-center gap-1 cursor-pointer"
              >
                <span>进入批量任务</span>
                <ArrowUpRight className="w-3.5 h-3.5" />
              </button>
            </div>

            {/* Schedule Next Trigger Strip */}
            {data?.scheduledOperations && (
              <div className="px-5 sm:px-6 py-3 bg-surface-1/55 border-b border-border-subtle flex flex-wrap items-center justify-between gap-2 text-[13px]">
                <div className="flex items-center gap-2 min-w-0 text-ink-700">
                  <Clock className="w-3.5 h-3.5 text-brand-600 shrink-0" />
                  <span className="font-medium text-ink-900">计划调度：</span>
                  <span className="truncate">{data.scheduledOperations.summary}</span>
                </div>
                <div className="flex items-center gap-2.5 shrink-0">
                  {data.scheduledOperations.scheduleEnabled && data.scheduledOperations.nextScheduledAt ? (
                    <span className="wb-badge wb-badge-brand wb-num">
                      下次 {formatBeijingTime(data.scheduledOperations.nextScheduledAt, true)} · {formatCountdown(data.scheduledOperations.nextScheduledAt, liveClockMs)}
                    </span>
                  ) : (
                    <span className="wb-badge">
                      {data.scheduledOperations.scheduleEnabled ? '等待调度器就绪' : '已暂停'}
                    </span>
                  )}
                  {data.capabilities.canManageSchedules && (
                    <button
                      type="button"
                      onClick={() => onNavigatePath(TASKS_SCHEDULES_PATH)}
                      className="text-[12.5px] text-brand-700 hover:underline cursor-pointer"
                    >
                      调度设置
                    </button>
                  )}
                </div>
              </div>
            )}

            <div className="divide-y divide-border-subtle/80">
              {/* Active Running Batch Jobs */}
              {runningBatchJobs.map((job) => (
                <div key={job.id} className="px-5 sm:px-6 py-4 space-y-2 bg-brand-50/25">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <button
                      type="button"
                      onClick={() => onNavigatePath(TASKS_BATCH_PATH, { jobId: job.id })}
                      className="text-[14px] font-semibold text-ink-900 hover:text-brand-700 text-left truncate max-w-[420px] cursor-pointer"
                    >
                      {job.title}
                    </button>
                    <div className="flex items-center gap-2 shrink-0">
                      <LiveTaskDuration
                        status={job.status}
                        startedAt={job.startedAt}
                        createdAt={job.createdAt}
                        finishedAt={job.finishedAt}
                        durationMs={job.durationMs}
                        className="text-[12.5px]"
                      />
                      <span className={`wb-badge ${statusBadgeClass(job.status)}`}>
                        {job.statusLabel}
                      </span>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[12.5px] text-ink-600 wb-num">
                    <span>批次号 <span className="wb-mono text-ink-800">{job.id}</span></span>
                    {job.totalItems > 0 ? (
                      <span>
                        已处理 {job.successItems + job.failedItems + job.skippedItems + job.interruptedItems}/{job.totalItems}
                        {job.failedItems > 0 && <span className="text-danger ml-1.5">失败 {job.failedItems}</span>}
                      </span>
                    ) : (
                      <span>正在扫描与配对文件…</span>
                    )}
                  </div>
                  {/* Honest progress bar: deterministic when total > 0, indeterminate otherwise */}
                  <div className="h-1.5 w-full bg-surface-3 overflow-hidden" role="progressbar" aria-valuenow={job.progress ?? undefined} aria-valuemin={0} aria-valuemax={100}>
                    {job.totalItems > 0 && job.progress !== null ? (
                      <div
                        className="h-full bg-brand-600 transition-[width] duration-500 ease-out"
                        style={{ width: `${Math.max(2, Math.min(100, job.progress))}%` }}
                      />
                    ) : (
                      <div className="h-full w-1/3 bg-brand-600/75 animate-pulse motion-reduce:animate-none" />
                    )}
                  </div>
                  <StageTrack stage={job.stage} status={job.status} />
                </div>
              ))}

              {/* Active Running Single Compare Tasks */}
              {runningCompareTasks.map((task) => (
                <div key={task.id} className="px-5 sm:px-6 py-3.5 flex flex-wrap items-center justify-between gap-2 bg-brand-50/20">
                  <div className="min-w-0 space-y-0.5">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="wb-badge wb-badge-brand">{task.formatLabel}</span>
                      <button
                        type="button"
                        onClick={() => onNavigatePath(task.targetPath, { taskId: task.id, formatFamily: task.formatFamily })}
                        className="text-[13.5px] font-medium text-ink-900 hover:text-brand-700 truncate max-w-[380px] cursor-pointer"
                      >
                        {task.title}
                      </button>
                    </div>
                    <div className="wb-mono text-[12px] text-ink-500">{task.id}</div>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <LiveTaskDuration
                      status={task.status}
                      startedAt={task.startedAt}
                      createdAt={task.createdAt}
                      finishedAt={task.finishedAt}
                      durationMs={task.durationMs}
                      className="text-[12.5px]"
                    />
                    <span className={`wb-badge ${statusBadgeClass(task.status)}`}>
                      {task.statusLabel}
                    </span>
                  </div>
                </div>
              ))}

              {/* Recent Completed / Abnormal Batch Jobs */}
              {recentBatchJobs.slice(0, 5).map((job) => (
                <button
                  key={job.id}
                  type="button"
                  onClick={() => onNavigatePath(TASKS_BATCH_PATH, { jobId: job.id })}
                  className="w-full px-5 sm:px-6 py-3 text-left flex flex-wrap items-center justify-between gap-2 hover:bg-brand-50/35 transition-colors cursor-pointer"
                >
                  <div className="min-w-0 space-y-0.5">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="text-[13.5px] font-medium text-ink-900 truncate max-w-[340px]">
                        {job.title}
                      </span>
                      <span className={`wb-badge ${statusBadgeClass(job.status)}`}>
                        {job.statusLabel}
                      </span>
                    </div>
                    <div className="wb-meta text-[12.5px] text-ink-500 wb-num">
                      <span className="wb-mono">{job.id}</span> · 共 {job.totalItems} 份 · 成功 {job.successItems}
                      {job.failedItems > 0 && <span className="text-danger"> · 失败 {job.failedItems}</span>}
                    </div>
                  </div>
                  <div className="flex items-center gap-3 shrink-0 text-[12.5px] text-ink-500">
                    <LiveTaskDuration
                      status={job.status}
                      startedAt={job.startedAt}
                      createdAt={job.createdAt}
                      finishedAt={job.finishedAt}
                      durationMs={job.durationMs}
                    />
                    <span className="wb-num">{formatBeijingTime(job.finishedAt || job.updatedAt || job.createdAt, true)}</span>
                  </div>
                </button>
              ))}

              {!loading &&
                runningBatchJobs.length === 0 &&
                runningCompareTasks.length === 0 &&
                recentBatchJobs.length === 0 && (
                  <div className="px-6 py-9 text-center wb-meta text-ink-500">
                    暂无近期作业记录，可通过左侧「新建对比」或「批量任务」启动核验。
                  </div>
                )}
            </div>
          </section>

          {/* Recent Workspace Continuity Strip */}
          {recentWorkspaceItems.length > 0 && (
            <section aria-label="近期对比续作" className="glass-panel">
              <div className="px-5 sm:px-6 py-3.5 border-b border-border-subtle flex items-center justify-between gap-2">
                <h3 className="wb-subtitle text-ink-900">最近工作</h3>
                <span className="wb-meta text-[12.5px] text-ink-500">点击快速恢复对应工作台</span>
              </div>
              <div className="divide-y divide-border-subtle/75">
                {recentWorkspaceItems.slice(0, 5).map((task) => (
                  <button
                    key={task.id}
                    type="button"
                    onClick={() =>
                      onNavigatePath(task.targetPath, {
                        taskId: task.id,
                        formatFamily: task.formatFamily,
                      })
                    }
                    className="w-full px-5 sm:px-6 py-2.5 text-left flex items-center justify-between gap-3 hover:bg-brand-50/35 transition-colors cursor-pointer"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <span className="wb-badge shrink-0">{task.formatLabel}</span>
                      <span className="text-[13.5px] text-ink-800 truncate">{task.title}</span>
                    </div>
                    <div className="flex items-center gap-2.5 shrink-0">
                      {task.verdictLabel && (
                        <span className={`wb-badge ${statusBadgeClass(task.verdict)}`}>
                          {task.verdictLabel}
                        </span>
                      )}
                      <span className="wb-meta text-[12px] text-ink-500 wb-num hidden sm:inline">
                        {formatBeijingTime(task.createdAt, true)}
                      </span>
                    </div>
                  </button>
                ))}
              </div>
            </section>
          )}
        </div>

        {/* Right Column: Quick Entries + System Service Health */}
        <div className="space-y-6 min-w-0">
          {/* Area 5: Quick Work Entries Matrix */}
          <section aria-label="快速工作入口" className="glass-panel overflow-hidden">
            <div className="px-5 py-4 border-b border-border-subtle flex items-center justify-between gap-2">
              <h3 className="wb-subtitle text-ink-900">快速工作入口</h3>
              <span className="wb-meta text-[12px] text-ink-500">按权限动态装配</span>
            </div>
            <div className="wb-hairline-grid grid grid-cols-2">
              {quickEntries.map((entry) => (
                <button
                  key={entry.id}
                  type="button"
                  onClick={() => onNavigatePath(entry.path)}
                  className="wb-hairline-cell text-left px-4 py-3.5 flex flex-col justify-between gap-1 hover:bg-brand-50/50 transition-colors cursor-pointer group focus-visible:outline-none focus-visible:shadow-[inset_0_0_0_1px_var(--color-brand-600)]"
                >
                  <div className="flex items-center justify-between gap-1 w-full">
                    <span className="text-[14px] font-medium text-ink-900 group-hover:text-brand-700 transition-colors">
                      {entry.label}
                    </span>
                    <ArrowUpRight className="w-3.5 h-3.5 text-ink-400 group-hover:text-brand-600 shrink-0" />
                  </div>
                  <span className="wb-meta text-[12px] text-ink-500 leading-snug">
                    {entry.hint}
                  </span>
                </button>
              ))}
            </div>
          </section>

          {/* Area 6: System Service Health (lightweight cached/config status ONLY) */}
          <section aria-label="系统运行状态" className="glass-panel">
            <div className="px-5 py-4 border-b border-border-subtle flex items-center justify-between gap-2">
              <h3 className="wb-subtitle text-ink-900">系统运行状态</h3>
              {data?.capabilities?.canViewDiagnostics && (
                <button
                  type="button"
                  onClick={() => onNavigatePath(SETTINGS_DIAGNOSTICS_PATH)}
                  className="text-[12.5px] text-brand-700 hover:text-brand-800 inline-flex items-center gap-0.5 cursor-pointer"
                >
                  <span>系统诊断</span>
                  <ArrowUpRight className="w-3.5 h-3.5" />
                </button>
              )}
            </div>

            {loading && !data ? (
              <div className="px-5 py-8 text-center wb-meta text-ink-500 flex items-center justify-center gap-2">
                <Loader2 className="w-4 h-4 animate-spin text-brand-600" />
                <span>正在读取缓存健康态…</span>
              </div>
            ) : !overall ? (
              <div className="px-5 py-8 text-center wb-meta text-danger">
                暂无法获取系统运行状态
              </div>
            ) : (
              <>
                <div className="divide-y divide-border-subtle/80">
                  {overall.services.map((svc) => (
                    <div key={svc.id} className="px-5 py-3.5 space-y-1">
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-1.5 min-w-0">
                          <span className="text-[13.5px] font-medium text-ink-900 truncate">
                            {svc.label}
                          </span>
                          {svc.optional && (
                            <span className="text-[12px] text-ink-400 shrink-0">可选</span>
                          )}
                        </div>
                        <span className={`wb-badge shrink-0 ${healthBadgeClass(svc.status)}`}>
                          {svc.statusLabel}
                        </span>
                      </div>
                      <p className="wb-meta text-[12.5px] text-ink-500 leading-relaxed">
                        {svc.summary}
                      </p>
                    </div>
                  ))}
                </div>
                <div className="px-5 py-2.5 border-t border-border-subtle bg-surface-1/45 flex items-center justify-between text-[12px] text-ink-500">
                  <span>轻量缓存状态 · 不触发模型/扫描探测</span>
                  <span className="wb-num">{formatBeijingTime(overall.checkedAt, false)}</span>
                </div>
              </>
            )}
          </section>
        </div>
      </div>
    </div>
  );
};

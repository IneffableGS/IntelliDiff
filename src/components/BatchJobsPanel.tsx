import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowDownUp,
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  Download,
  ExternalLink,
  FileJson,
  FileText,
  Loader2,
  Play,
  RefreshCw,
  Square,
  X,
} from 'lucide-react';
import { apiJson, apiUrl } from '../utils/api';
import {
  alertLevelForFinalVerdict,
  BatchReportFilterMode,
  buildFallbackBatchReport,
  combineFinalVerdicts,
  evaluateCoreFieldsConsistency,
  filterBatchReportPolicies,
  formatBatchReportJson,
  redactBatchReport,
  getFinalVerdictLabel,
  normalizeFinalVerdict,
} from '../utils/batchReport';
import {
  extractJobTimeWindowLabel,
  getDefaultEndTimeInTimezone,
  getTodayInTimezone,
  validateBatchTimeRange,
} from '../utils/batchTimeRange';
import { LiveStatusChip } from './DirectoryPrimitives';
import { GlassRadioGroup } from './GlassRadioGroup';
import { CtaArrowButton } from './CtaArrowButton';
import {
  StudioDistributionBars,
  StudioDualTrendChart,
  StudioSparkline,
} from './StudioAnalytics';
import {
  BatchEmailAttachmentSummary,
  BatchEvent,
  BatchFinding,
  BatchHealth,
  BatchItemDetail,
  BatchJob,
  BatchJobItem,
  BatchJobReport,
  BatchReportMode,
  BatchJobStatus,
} from '../types/batch';
import { BatchEmailAttachmentSummaryCard } from './BatchEmailAttachmentSummaryCard';
import {
  BATCH_STATUS_LABELS,
  SKIP_REASON_LABELS,
  formatBatchActorLabel,
  formatBatchEventDisplay,
  formatBatchJobDisplayName,
  formatBatchSourceLabel,
  formatBatchTriggerLabel,
  formatEventLevelLabel,
  formatJobTypeLabel,
} from '../utils/displayNaming';

function jsonHeaders(): Record<string, string> {
  return { 'Content-Type': 'application/json' };
}

const STATUS_LABEL: Record<string, string> = BATCH_STATUS_LABELS;

const SEVERITY_LABEL: Record<string, string> = {
  blocker: '致命',
  major: '严重',
  minor: '轻微',
  none: '无问题',
};

const DIFF_TYPE_LABEL: Record<string, string> = {
  modified: '修改',
  added: '新增',
  deleted: '删除',
  missing: '缺失',
  format: '格式变化',
  structure: '结构变化',
};

const OUTCOME_LABEL: Record<string, string> = {
  PASS: '一致',
  FAIL: '不一致',
  PENDING_RETEST: '待复测',
};

const SKIP_REASON_LABEL: Record<string, string> = SKIP_REASON_LABELS;

const STAGE_LABEL: Record<string, string> = {
  create: '创建',
  scan: '青云查询',
  vendor_local: '本地 PDF 匹配',
  oracle: 'Oracle 查询',
  mysql: 'MySQL 查询',
  download: '文件拉取与下载',
  validate: '文件校验',
  compare: 'PDF 比对',
  item: '合同执行',
  finish: '汇总完成',
  recover: '中断恢复',
};

/** Compact list filters; terminal cancelled/interrupted remain visible on rows via badges. */
const JOB_FILTERS = [
  '',
  'RUNNING',
  'COMPLETED',
  'COMPLETED_WITH_ERRORS',
  'FAILED',
] as const;

const JOB_FILTER_LABEL: Record<string, string> = {
  RUNNING: '执行中',
  COMPLETED: '已完成',
  COMPLETED_WITH_ERRORS: '含异常',
  FAILED: '执行失败',
};

const ITEM_FILTERS = ['', 'SUCCESS', 'FAILED', 'SKIPPED', 'INTERRUPTED', 'RUNNING', 'PENDING'] as const;

function statusBadge(status: BatchJobStatus | string) {
  const label = STATUS_LABEL[status] || status;
  if (status === 'COMPLETED' || status === 'SUCCESS') {
    return <span className="wb-badge wb-badge-success">{label}</span>;
  }
  if (status === 'FAILED' || status === 'INTERRUPTED') {
    return <span className="wb-badge wb-badge-danger">{label}</span>;
  }
  if (
    status === 'COMPLETED_WITH_ERRORS' ||
    status === 'PARTIAL' ||
    status === 'RUNNING' ||
    status === 'PENDING' ||
    status === 'CANCELLING' ||
    status === 'SKIPPED'
  ) {
    return <span className="wb-badge wb-badge-warning">{label}</span>;
  }
  if (status === 'CANCELLED') {
    return <span className="wb-badge">{label}</span>;
  }
  return <span className="wb-badge">{label}</span>;
}

function jobStatusBadge(status: BatchJobStatus | string, job?: BatchJob) {
  const exec = job?.executionSummary;
  if (exec) {
    if (exec.currentStage === 'EMPTY_NO_POLICIES') {
      return <span className="wb-badge">无符合条件保单</span>;
    }
    if (exec.currentStage === 'NO_MATCHED_POLICIES') {
      return <span className="wb-badge wb-badge-warning">未匹配到可对比 PDF</span>;
    }
    if (exec.currentStage === 'PARTIAL_SUCCESS') {
      return <span className="wb-badge wb-badge-warning">部分成功</span>;
    }
    if (
      status === 'RUNNING' &&
      (exec.currentStage === 'QUERYING_QINGCLOUD' ||
        exec.currentStage === 'MATCHING_PDF' ||
        exec.currentStage === 'COMPARING')
    ) {
      return <span className="wb-badge wb-badge-warning">{exec.stageLabel}</span>;
    }
  }
  return statusBadge(status === 'PENDING' ? 'RUNNING' : status);
}

function severityBadge(severity?: string) {
  const sev = severity || 'none';
  const label = SEVERITY_LABEL[sev] || sev;
  if (sev === 'blocker') return <span className="wb-badge wb-badge-danger">{label}</span>;
  if (sev === 'major') return <span className="wb-badge wb-badge-warning">{label}</span>;
  if (sev === 'minor') return <span className="wb-badge wb-badge-brand">{label}</span>;
  return <span className="wb-badge wb-badge-success">{label}</span>;
}

function outcomeBadge(outcome?: string) {
  if (!outcome) return null;
  const label = OUTCOME_LABEL[outcome] || outcome;
  if (outcome === 'PASS') return <span className="wb-badge wb-badge-success">{label}</span>;
  if (outcome === 'FAIL') return <span className="wb-badge wb-badge-danger">{label}</span>;
  return <span className="wb-badge wb-badge-warning">{label}</span>;
}

function formatDuration(ms?: number): string {
  if (!ms) return '—';
  if (ms < 1000) return `${ms} 毫秒`;
  const seconds = Math.round(ms / 1000);
  if (seconds < 60) return `${seconds} 秒`;
  return `${Math.floor(seconds / 60)} 分 ${seconds % 60} 秒`;
}

function formatTime(iso?: string | null): string {
  if (!iso) return '—';
  return new Date(iso).toLocaleString('zh-CN');
}

function formatNextScheduledLabel(nextIso?: string | null, scheduleTime?: string): string | null {
  if (nextIso) {
    const dt = new Date(nextIso);
    if (!Number.isNaN(dt.getTime())) {
      const dateFmt = new Intl.DateTimeFormat('zh-CN', {
        timeZone: 'Asia/Shanghai',
        year: 'numeric',
        month: '2-digit',
        day: '2-digit',
      });
      const hmFmt = new Intl.DateTimeFormat('zh-CN', {
        timeZone: 'Asia/Shanghai',
        hour: '2-digit',
        minute: '2-digit',
        hour12: false,
      });
      const now = new Date();
      const tomorrow = new Date(now.getTime() + 86400 * 1000);
      const targetDay = dateFmt.format(dt);
      const hm = hmFmt.format(dt);
      if (targetDay === dateFmt.format(now)) return `今日 ${hm}`;
      if (targetDay === dateFmt.format(tomorrow)) return `明日 ${hm}`;
      return `${targetDay} ${hm}`;
    }
  }
  const hhmm = (scheduleTime || '').trim();
  if (/^\d{2}:\d{2}$/.test(hhmm)) {
    const [h, m] = hhmm.split(':').map(Number);
    const now = new Date();
    const candidate = new Date(now);
    candidate.setHours(h, m, 0, 0);
    return candidate > now ? `今日 ${hhmm}` : `明日 ${hhmm}`;
  }
  return null;
}

function isOpen(status: string | undefined): boolean {
  return status === 'PENDING' || status === 'RUNNING' || status === 'CANCELLING';
}

export function BatchJobsPanel({
  onOpenRecord,
  onGoToSettings,
}: {
  onOpenRecord?: (recordId: string) => void;
  onGoToSettings?: () => void;
}) {
  const [health, setHealth] = useState<BatchHealth | null>(null);
  const [jobs, setJobs] = useState<BatchJob[]>([]);
  const [total, setTotal] = useState(0);

  // Job list filters, sorting, pagination
  const [statusFilter, setStatusFilter] = useState('');
  const [sourceFilter, setSourceFilter] = useState('');
  const [triggerFilter, setTriggerFilter] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [sortBy, setSortBy] = useState<'createdAt' | 'durationMs' | 'totalItems' | 'diffCount' | 'issueCount'>('createdAt');
  const [sortOrder, setSortOrder] = useState<'desc' | 'asc'>('desc');
  const [query, setQuery] = useState('');
  const [page, setPage] = useState(0);
  const pageSize = 20;

  // Selected job & 4 detail areas
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<BatchJob | null>(null);
  const [items, setItems] = useState<BatchJobItem[]>([]);
  const [itemsTotal, setItemsTotal] = useState(0);
  const [itemStatusFilter, setItemStatusFilter] = useState('');
  const [itemSeverityFilter, setItemSeverityFilter] = useState('');
  const [itemIssuesOnly, setItemIssuesOnly] = useState(false);
  const [itemSortBy, setItemSortBy] = useState<'policyNo' | 'diffCount' | 'issueCount' | 'durationMs' | 'status'>('policyNo');
  const [itemSortOrder, setItemSortOrder] = useState<'asc' | 'desc'>('asc');
  const [itemQuery, setItemQuery] = useState('');
  const [itemPage, setItemPage] = useState(0);
  const itemPageSize = 50;

  const [findings, setFindings] = useState<BatchFinding[]>([]);
  const [findingPolicyFilter, setFindingPolicyFilter] = useState('');
  const [findingTypeFilter, setFindingTypeFilter] = useState('');
  const [findingSeverityFilter, setFindingSeverityFilter] = useState('');
  const [findingReviewOnly, setFindingReviewOnly] = useState(false);

  const [events, setEvents] = useState<BatchEvent[]>([]);
  const [eventLevelFilter, setEventLevelFilter] = useState('');
  const [eventStageFilter, setEventStageFilter] = useState('');
  const [expandedEventIds, setExpandedEventIds] = useState<Record<string, boolean>>({});

  // Single contract detail panel
  const [selectedItemId, setSelectedItemId] = useState<string | null>(null);
  const [itemDetail, setItemDetail] = useState<BatchItemDetail | null>(null);
  const [itemDetailLoading, setItemDetailLoading] = useState(false);
  const [highlightedFindingId, setHighlightedFindingId] = useState<string | null>(null);
  const itemDetailRef = useRef<HTMLDivElement | null>(null);

  // Batch processing JSON report panel (core-fields-only)
  const [jobReport, setJobReport] = useState<BatchJobReport | null>(null);
  const [reportOpen, setReportOpen] = useState(false);
  const [reportLoading, setReportLoading] = useState(false);
  const [reportError, setReportError] = useState<string | null>(null);
  const [exportingLedger, setExportingLedger] = useState(false);
  const [reportFilter, setReportFilter] = useState<BatchReportFilterMode>('all');
  const [reportMode, setReportMode] = useState<BatchReportMode>('standard');
  const [reportCopied, setReportCopied] = useState(false);
  const reportCopyTimerRef = useRef<number | null>(null);

  // Batch email source JSON attachment summary (shown ONLY when attachSourceJson toggle is ON)
  const [attachSourceJsonEnabled, setAttachSourceJsonEnabled] = useState(false);
  const [attachmentSummary, setAttachmentSummary] = useState<BatchEmailAttachmentSummary | null>(null);
  const [attachmentSummaryLoading, setAttachmentSummaryLoading] = useState(false);
  const [attachmentSummaryError, setAttachmentSummaryError] = useState<string | null>(null);
  const [batchEmailSending, setBatchEmailSending] = useState(false);
  const [batchEmailNote, setBatchEmailNote] = useState<string | null>(null);
  const [batchEmailError, setBatchEmailError] = useState<string | null>(null);
  const attachmentSummarySeqRef = useRef(0);

  const [loading, setLoading] = useState(false);
  const [hasLoadedOnce, setHasLoadedOnce] = useState(false);
  const loadSeqRef = useRef(0);
  const [running, setRunning] = useState(false);
  const [resumingId, setResumingId] = useState<string | null>(null);
  const [cancellingId, setCancellingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Manual batch trigger time-range configuration (unified with backend Asia/Shanghai half-open rules)
  const [manualBusinessDate, setManualBusinessDate] = useState<string>(() =>
    getTodayInTimezone('Asia/Shanghai')
  );
  const [manualStartTime, setManualStartTime] = useState<string>('');
  const [manualEndTime, setManualEndTime] = useState<string>(() =>
    getDefaultEndTimeInTimezone('Asia/Shanghai')
  );
  const [manualEndIs24, setManualEndIs24] = useState<boolean>(false);
  const [manualRangeExpanded, setManualRangeExpanded] = useState<boolean>(false);


  const load = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    setError(null);
    try {
      const params = new URLSearchParams();
      if (statusFilter) params.set('status', statusFilter);
      if (sourceFilter) params.set('source', sourceFilter);
      if (triggerFilter) params.set('trigger', triggerFilter);
      if (dateFrom) params.set('dateFrom', dateFrom);
      if (dateTo) params.set('dateTo', dateTo);
      if (query.trim()) params.set('q', query.trim());
      params.set('sortBy', sortBy);
      params.set('sortOrder', sortOrder);
      params.set('limit', String(pageSize));
      params.set('offset', String(page * pageSize));

      const [healthRes, jobsRes] = await Promise.all([
        apiJson<{ data?: BatchHealth; error?: { message?: string } }>('/api/v1/batch/health'),
        apiJson<{
          data?: { jobs?: BatchJob[]; total?: number };
          error?: { message?: string };
        }>(`/api/v1/batch/jobs?${params.toString()}`),
      ]);
      if (seq !== loadSeqRef.current) return;
      if (!healthRes.response.ok) {
        throw new Error(healthRes.data?.error?.message || '读取批量健康状态失败');
      }
      if (!jobsRes.response.ok) {
        throw new Error(jobsRes.data?.error?.message || '读取批量任务失败');
      }
      const healthData = healthRes.data?.data ?? null;
      setHealth(healthData);
      setJobs(jobsRes.data?.data?.jobs ?? []);
      setTotal(jobsRes.data?.data?.total ?? 0);
      setHasLoadedOnce(true);
    } catch (err) {
      if (seq !== loadSeqRef.current) return;
      setError(err instanceof Error ? err.message : '加载批量任务失败');
      setHasLoadedOnce(true);
    }
  }, [dateFrom, dateTo, page, query, sortBy, sortOrder, sourceFilter, statusFilter, triggerFilter]);

  const loadDetail = useCallback(
    async (jobId: string) => {
      const itemParams = new URLSearchParams();
      if (itemStatusFilter) itemParams.set('status', itemStatusFilter);
      if (itemSeverityFilter) itemParams.set('severity', itemSeverityFilter);
      if (itemIssuesOnly) itemParams.set('issuesOnly', 'true');
      if (itemQuery.trim()) itemParams.set('q', itemQuery.trim());
      itemParams.set('sortBy', itemSortBy);
      itemParams.set('sortOrder', itemSortOrder);
      itemParams.set('limit', String(itemPageSize));
      itemParams.set('offset', String(itemPage * itemPageSize));

      const findingParams = new URLSearchParams();
      if (findingPolicyFilter.trim()) findingParams.set('policyNo', findingPolicyFilter.trim());
      if (findingTypeFilter) findingParams.set('diffType', findingTypeFilter);
      if (findingSeverityFilter) findingParams.set('severity', findingSeverityFilter);
      if (findingReviewOnly) findingParams.set('needsReview', 'true');

      const eventParams = new URLSearchParams();
      if (eventLevelFilter) eventParams.set('level', eventLevelFilter);
      if (eventStageFilter) eventParams.set('stage', eventStageFilter);

      const [jobRes, itemRes, findingRes, eventRes] = await Promise.all([
        apiJson<{ data?: { job?: BatchJob } }>(`/api/v1/batch/jobs/${jobId}`),
        apiJson<{ data?: { items?: BatchJobItem[]; total?: number } }>(
          `/api/v1/batch/jobs/${jobId}/items?${itemParams.toString()}`
        ),
        apiJson<{ data?: { findings?: BatchFinding[] } }>(
          `/api/v1/batch/jobs/${jobId}/findings?${findingParams.toString()}`
        ),
        apiJson<{ data?: { events?: BatchEvent[] } }>(
          `/api/v1/batch/jobs/${jobId}/events?${eventParams.toString()}`
        ),
      ]);
      if (jobRes.response.ok && jobRes.data?.data?.job) {
        setDetail(jobRes.data.data.job);
      }
      if (itemRes.response.ok && itemRes.data?.data) {
        setItems(itemRes.data.data.items ?? []);
        setItemsTotal(itemRes.data.data.total ?? 0);
      }
      if (findingRes.response.ok && findingRes.data?.data) {
        setFindings(findingRes.data.data.findings ?? []);
      }
      if (eventRes.response.ok && eventRes.data?.data) {
        setEvents(eventRes.data.data.events ?? []);
      }
    },
    [
      eventLevelFilter,
      eventStageFilter,
      findingPolicyFilter,
      findingReviewOnly,
      findingSeverityFilter,
      findingTypeFilter,
      itemIssuesOnly,
      itemPage,
      itemQuery,
      itemSeverityFilter,
      itemSortBy,
      itemSortOrder,
      itemStatusFilter,
    ]
  );

  const openItemDetail = useCallback(async (itemId: string, focusFindingId: string | null = null) => {
    setSelectedItemId(itemId);
    setHighlightedFindingId(focusFindingId);
    setItemDetailLoading(true);
    try {
      const { response, data } = await apiJson<{
        data?: BatchItemDetail;
        error?: { message?: string };
      }>(`/api/v1/batch/items/${itemId}`);
      if (!response.ok || !data?.data?.item) {
        throw new Error(data?.error?.message || '读取合同对比详情失败');
      }
      setItemDetail(data.data);
      window.setTimeout(() => {
        itemDetailRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }, 60);
    } catch (err) {
      setError(err instanceof Error ? err.message : '读取合同对比详情失败');
    } finally {
      setItemDetailLoading(false);
    }
  }, []);

  const loadJobReport = useCallback(
    async (jobId: string, modeOverride?: BatchReportMode): Promise<BatchJobReport | null> => {
      const activeMode = modeOverride ?? reportMode;
      const isRedacted = activeMode === 'redacted';
      setReportLoading(true);
      setReportError(null);
      try {
        const { response, data } = await apiJson<{
          data?: { report?: BatchJobReport };
          error?: { message?: string };
        }>(`/api/v1/batch/jobs/${jobId}/report${isRedacted ? '?redacted=true' : ''}`);
        if (response.ok && data?.data?.report) {
          setJobReport(data.data.report);
          return data.data.report;
        }
        if (detail && detail.id === jobId) {
          const base = buildFallbackBatchReport(detail, items, findings);
          const fallback = isRedacted ? redactBatchReport(base) : base;
          setJobReport(fallback);
          return fallback;
        }
        throw new Error(data?.error?.message || '读取批量处理 JSON 报告失败');
      } catch (err) {
        if (detail && detail.id === jobId) {
          const base = buildFallbackBatchReport(detail, items, findings);
          const fallback = isRedacted ? redactBatchReport(base) : base;
          setJobReport(fallback);
          return fallback;
        }
        setReportError(err instanceof Error ? err.message : '读取批量处理 JSON 报告失败');
        return null;
      } finally {
        setReportLoading(false);
      }
    },
    [detail, findings, items, reportMode]
  );

  const loadAttachmentSummary = useCallback(async (jobId: string) => {
    const seq = ++attachmentSummarySeqRef.current;
    setAttachmentSummaryLoading(true);
    setAttachmentSummaryError(null);
    setBatchEmailNote(null);
    setBatchEmailError(null);
    try {
      const { response, data } = await apiJson<{
        data?: { summary?: BatchEmailAttachmentSummary };
        error?: { message?: string };
      }>(`/api/v1/batch/jobs/${encodeURIComponent(jobId)}/email-attachment-summary`);
      if (seq !== attachmentSummarySeqRef.current) return;
      if (!response.ok || !data?.data?.summary) {
        setAttachmentSummary(null);
        setAttachmentSummaryError(data?.error?.message || '读取源 JSON 附件摘要失败');
        return;
      }
      setAttachmentSummary(data.data.summary);
      if (typeof data.data.summary.attachSourceJsonEnabled === 'boolean') {
        setAttachSourceJsonEnabled(data.data.summary.attachSourceJsonEnabled);
      }
    } catch (err) {
      if (seq !== attachmentSummarySeqRef.current) return;
      setAttachmentSummary(null);
      setAttachmentSummaryError(err instanceof Error ? err.message : '读取源 JSON 附件摘要失败');
    } finally {
      if (seq === attachmentSummarySeqRef.current) {
        setAttachmentSummaryLoading(false);
      }
    }
  }, []);

  const pushBatchEmailNotification = useCallback(
    async (jobId: string) => {
      if (batchEmailSending) return;
      setBatchEmailSending(true);
      setBatchEmailNote(null);
      setBatchEmailError(null);
      try {
        const { response, data } = await apiJson<{
          data?: {
            ok?: boolean;
            attachedSourceJson?: boolean;
            attachment?: { filename?: string };
          };
          error?: { message?: string };
        }>(`/api/v1/batch/jobs/${encodeURIComponent(jobId)}/email-notifications`, {
          method: 'POST',
          headers: jsonHeaders(),
          body: JSON.stringify({ attachSourceJson: attachSourceJsonEnabled }),
        });
        if (!response.ok || !data?.data?.ok) {
          setBatchEmailError(data?.error?.message || '批量任务邮件推送失败');
          return;
        }
        setBatchEmailNote(
          data.data.attachedSourceJson && data.data.attachment?.filename
            ? `已发送批量任务 ${jobId} 邮件并附带完整源 JSON（${data.data.attachment.filename}）。`
            : `已发送批量任务 ${jobId} 邮件。`
        );
      } catch (err) {
        setBatchEmailError(err instanceof Error ? err.message : '批量任务邮件推送失败');
      } finally {
        setBatchEmailSending(false);
      }
    },
    [attachSourceJsonEnabled, batchEmailSending]
  );

  useEffect(() => {
    setLoading(true);
    void load().finally(() => setLoading(false));
  }, [load]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const { response, data } = await apiJson<{
          data?: { settings?: { alerts?: { attachSourceJson?: boolean } } };
        }>('/api/v1/workbench-settings');
        if (!cancelled && response.ok) {
          setAttachSourceJsonEnabled(Boolean(data?.data?.settings?.alerts?.attachSourceJson));
        }
      } catch {
        // Non-blocking: default remains false
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!selectedId) return;
    void loadDetail(selectedId);
  }, [loadDetail, selectedId]);

  useEffect(() => {
    setJobReport(null);
    setReportOpen(false);
    setReportError(null);
    setReportFilter('all');
    setReportCopied(false);
    setAttachmentSummary(null);
    setAttachmentSummaryError(null);
    setBatchEmailNote(null);
    setBatchEmailError(null);
  }, [selectedId]);

  useEffect(() => {
    if (!selectedId || !attachSourceJsonEnabled) return;
    void loadAttachmentSummary(selectedId);
  }, [attachSourceJsonEnabled, loadAttachmentSummary, selectedId]);

  useEffect(() => {
    return () => {
      if (reportCopyTimerRef.current !== null) {
        window.clearTimeout(reportCopyTimerRef.current);
      }
    };
  }, []);

  const live = jobs.some((job) => isOpen(job.status)) || isOpen(detail?.status);
  useEffect(() => {
    if (!live) return;
    const timer = window.setInterval(() => {
      void load();
      if (selectedId) {
        void loadDetail(selectedId);
        if (reportOpen) void loadJobReport(selectedId);
      }
    }, 3000);
    return () => window.clearInterval(timer);
  }, [live, load, loadDetail, loadJobReport, reportOpen, selectedId]);

  const batchTimezone = health?.batchTimezone || 'Asia/Shanghai';
  const effectiveManualEndTime = manualEndIs24 ? '24:00' : manualEndTime;
  const manualTimeValidation = useMemo(
    () =>
      validateBatchTimeRange({
        businessDate: manualBusinessDate,
        startTime: manualStartTime,
        endTime: effectiveManualEndTime,
        timezone: batchTimezone,
      }),
    [batchTimezone, effectiveManualEndTime, manualBusinessDate, manualStartTime]
  );

  const runBatch = async () => {
    if (!manualTimeValidation.valid) {
      setError(manualTimeValidation.error);
      return;
    }
    setRunning(true);
    setError(null);
    const idempotencyKey = `ui-manual-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
    try {
      const { response, data } = await apiJson<{
        data?: { job?: BatchJob };
        error?: { message?: string };
      }>('/api/v1/batch/jobs', {
        method: 'POST',
        headers: { ...jsonHeaders(), 'Idempotency-Key': idempotencyKey },
        body: JSON.stringify({
          async: true,
          force: true,
          businessDate: manualTimeValidation.businessDate,
          startTime: manualTimeValidation.startTime,
          endTime: manualTimeValidation.endTime,
        }),
      });
      if (!response.ok || !data?.data?.job) {
        throw new Error(data?.error?.message || '触发批量任务失败');
      }
      const createdJob = data.data.job;
      const selectionChanged = selectedId !== createdJob.id;
      setJobs((prev) => [createdJob, ...prev.filter((j) => j.id !== createdJob.id)]);
      setDetail(createdJob);
      setSelectedId(createdJob.id);
      setSelectedItemId(null);
      setItemDetail(null);
      await load();
      // When selectedId changed, the selectedId effect triggers loadDetail(createdJob.id) once;
      // avoid firing a duplicate burst of 4 concurrent detail queries at the exact same instant.
      if (!selectionChanged) {
        await loadDetail(createdJob.id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '触发批量任务失败');
    } finally {
      setRunning(false);
    }
  };

  const cancelBatch = async (jobId: string) => {
    setCancellingId(jobId);
    setError(null);
    try {
      const { response, data } = await apiJson<{
        data?: { job?: BatchJob };
        error?: { message?: string };
      }>(`/api/v1/batch/jobs/${jobId}/cancellations`, {
        method: 'POST',
      });
      if (!response.ok || !data?.data?.job) {
        throw new Error(data?.error?.message || '取消批量任务失败');
      }
      await load();
      if (selectedId === jobId) await loadDetail(jobId);
    } catch (err) {
      setError(err instanceof Error ? err.message : '取消批量任务失败');
    } finally {
      setCancellingId(null);
    }
  };

  const resumeBatch = async (jobId: string, includeSkipped = false) => {
    setResumingId(jobId);
    setError(null);
    try {
      const { response, data } = await apiJson<{
        data?: { job?: BatchJob };
        error?: { message?: string };
      }>(`/api/v1/batch/jobs/${jobId}/runs`, {
        method: 'POST',
        headers: jsonHeaders(),
        body: JSON.stringify({ includeSkipped, async: true }),
      });
      if (!response.ok || !data?.data?.job) {
        throw new Error(data?.error?.message || '断点续跑失败');
      }
      setSelectedId(jobId);
      await load();
      await loadDetail(jobId);
    } catch (err) {
      setError(err instanceof Error ? err.message : '断点续跑失败');
    } finally {
      setResumingId(null);
    }
  };

  const downloadContractReport = (detailObj: BatchItemDetail) => {
    const blob = new Blob([JSON.stringify(detailObj, null, 2)], {
      type: 'application/json;charset=utf-8',
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `contract-compare-${detailObj.item.policyNo}-${detailObj.item.id}.json`;
    link.click();
    URL.revokeObjectURL(url);
  };

  const handleReportModeChange = (nextMode: BatchReportMode, jobId?: string) => {
    setReportMode(nextMode);
    if (reportOpen && jobId) {
      void loadJobReport(jobId, nextMode);
    }
  };

  const toggleBatchReportPanel = async (jobId: string) => {
    if (reportOpen) {
      setReportOpen(false);
      return;
    }
    setReportOpen(true);
    const modeMatches = (jobReport?.reportMode || 'standard') === reportMode;
    if (!jobReport || jobReport.job.id !== jobId || !modeMatches) {
      await loadJobReport(jobId, reportMode);
    }
  };

  const downloadBatchLedgerReport = async (jobId: string) => {
    const isRedacted = reportMode === 'redacted';
    setExportingLedger(true);
    setError(null);
    try {
      const response = await fetch(
        apiUrl(
          `/api/v1/batch/jobs/${encodeURIComponent(jobId)}/ledger-report${isRedacted ? '?redacted=true' : ''}`
        ),
        { credentials: 'include' }
      );
      if (!response.ok) {
        let msg = `导出批量验收台账报告失败 (HTTP ${response.status})`;
        try {
          const payload = (await response.json()) as { error?: { message?: string } };
          if (payload?.error?.message) msg = payload.error.message;
        } catch {
          // ignore non-JSON error body
        }
        throw new Error(msg);
      }
      const blob = await response.blob();
      const safeId = jobId.replace(/[^A-Za-z0-9_.-]+/g, '_');
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `batch_ledger_report_${safeId}${isRedacted ? '_redacted' : ''}.html`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : '导出批量验收台账报告失败');
    } finally {
      setExportingLedger(false);
    }
  };

  const downloadBatchReportJson = async (jobId: string) => {
    const isRedacted = reportMode === 'redacted';
    const modeMatches = (jobReport?.reportMode || 'standard') === reportMode;
    const report =
      jobReport && jobReport.job.id === jobId && modeMatches
        ? jobReport
        : await loadJobReport(jobId, reportMode);
    if (!report) return;
    const target = filterBatchReportPolicies(report, reportFilter);
    const safeId = jobId.replace(/[^A-Za-z0-9_.-]+/g, '_');
    const filterSuffix = reportFilter === 'all' ? '' : `-${reportFilter}`;
    const redactSuffix = isRedacted ? '-redacted' : '';
    const blob = new Blob([formatBatchReportJson(target)], {
      type: 'application/json;charset=utf-8',
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `batch-report-${safeId}${redactSuffix}${filterSuffix}.json`;
    link.click();
    URL.revokeObjectURL(url);
  };

  const copyBatchReportJson = async () => {
    if (!jobReport) return;
    const formatted = formatBatchReportJson(filterBatchReportPolicies(jobReport, reportFilter));
    try {
      await navigator.clipboard.writeText(formatted);
      setReportCopied(true);
      if (reportCopyTimerRef.current !== null) {
        window.clearTimeout(reportCopyTimerRef.current);
      }
      reportCopyTimerRef.current = window.setTimeout(() => {
        setReportCopied(false);
      }, 1800);
    } catch {
      setReportError('复制失败，请使用「下载 JSON」保存报告文件');
    }
  };

  const filteredBatchReport = useMemo(
    () => (jobReport ? filterBatchReportPolicies(jobReport, reportFilter) : null),
    [jobReport, reportFilter]
  );

  const formattedBatchReportJson = useMemo(
    () => (filteredBatchReport ? formatBatchReportJson(filteredBatchReport) : ''),
    [filteredBatchReport]
  );

  const itemUnifiedVerdict = useMemo(() => {
    if (!itemDetail) return null;
    const rec = itemDetail.verificationRecord as
      | (typeof itemDetail.verificationRecord & { finalVerdict?: string; alertLevel?: string })
      | null
      | undefined;
    const checks = rec?.checksSnapshot;
    const coreEval =
      Array.isArray(checks) && checks.length > 0
        ? evaluateCoreFieldsConsistency(checks)
        : null;
    const candidates: Array<string | null | undefined> = [];
    if (rec?.finalVerdict) candidates.push(rec.finalVerdict);
    else if (rec?.verdict) candidates.push(rec.verdict);
    if (itemDetail.item.outcome) candidates.push(itemDetail.item.outcome);
    if (coreEval) candidates.push(coreEval.coreFieldVerdict);
    if (candidates.length === 0) return null;
    const finalVerdict = combineFinalVerdicts(...candidates);
    return {
      finalVerdict,
      label: getFinalVerdictLabel(finalVerdict),
      alertLevel: alertLevelForFinalVerdict(finalVerdict),
      coreDiffCount: coreEval?.coreFieldSummary.diff ?? 0,
    };
  }, [itemDetail]);

  const batchReady = health ? (health.batchReady ?? health.s3Configured) : true;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const itemTotalPages = Math.max(1, Math.ceil(itemsTotal / itemPageSize));

  const failedOrInterruptedItems = useMemo(
    () => items.filter((item) => item.status === 'FAILED' || item.status === 'INTERRUPTED'),
    [items]
  );

  const batchSummary = useMemo(() => {
    const completed = jobs.filter((j) => j.status === 'COMPLETED').length;
    const withErrors = jobs.filter((j) => j.status === 'COMPLETED_WITH_ERRORS').length;
    const failedOrInterrupted = jobs.filter(
      (j) => j.status === 'FAILED' || j.status === 'INTERRUPTED'
    ).length;
    const activeJobs = jobs.filter(
      (j) => j.status === 'RUNNING' || j.status === 'PENDING' || j.status === 'CANCELLING'
    ).length;
    const contracts = jobs.reduce((acc, j) => acc + (j.totalItems ?? 0), 0);
    const totalDiffs = jobs.reduce((acc, j) => acc + (j.diffCount ?? 0), 0);
    const failedItemsCount = jobs.reduce((acc, j) => acc + (j.failedItems ?? 0), 0);
    const ordered = [...jobs]
      .sort((a, b) => new Date(a.createdAt).getTime() - new Date(b.createdAt).getTime())
      .slice(-16);

    return {
      completed,
      withErrors,
      failedOrInterrupted,
      activeJobs,
      contracts,
      totalDiffs,
      failedItemsCount,
      contractSeries: ordered.map((j) => j.totalItems ?? 0),
      successSeries: ordered.map((j) => j.successItems ?? 0),
      diffSeries: ordered.map((j) => j.diffCount ?? 0),
      labels: ordered.map((j) =>
        formatBatchJobDisplayName(j.name, {
          trigger: j.trigger,
          jobType: j.jobType,
          fallbackId: j.id.slice(0, 8),
        })
      ),
    };
  }, [jobs]);

  const jobsDenominator = Math.max(1, jobs.length);
  const completedJobPct =
    jobs.length > 0 ? Math.round((batchSummary.completed / jobsDenominator) * 100) : 0;
  const nextScheduledLabel = health?.scheduleEnabled
    ? formatNextScheduledLabel(health.nextScheduledAt, health.scheduleTime)
    : null;

  return (
    <div className="space-y-8 sm:space-y-9">
      {/* Module 1: Frameless Top Title & Primary Action Bar directly on optical canvas */}
      <header className="flex flex-wrap items-end justify-between gap-4 pt-1">
        <div className="space-y-2 min-w-0">
          <h2 className="wb-title">批量任务</h2>
          <p className="wb-body text-ink-600">
            每次启动均先创建持久化任务记录并逐份落库执行明细，无论成功、失败、部分成功、取消或中断均可完整追溯。
          </p>
        </div>
        <div className="flex items-center gap-2.5 flex-wrap">
          <button
            type="button"
            className="wb-btn-secondary"
            onClick={() => {
              void load();
              if (selectedId) void loadDetail(selectedId);
            }}
            disabled={loading || running}
          >
            {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <RefreshCw className="w-4 h-4" />}
            刷新
          </button>
          <button
            type="button"
            className="wb-btn-primary"
            onClick={() => void runBatch()}
            disabled={running || !batchReady || !manualTimeValidation.valid}
            title={
              !batchReady
                ? health?.pipelineMode === 'QINGCLOUD_LOCAL'
                  ? '青云对象存储未配置或本地打印商 PDF 目录不可访问，点击不会产生任务'
                  : health?.pipelineMode === 'QINGCLOUD_ORACLE'
                    ? '青云对象存储或 Oracle 数据库未配置完整，点击不会产生任务'
                    : '青云对象存储未配置，点击不会产生任务'
                : !manualTimeValidation.valid
                  ? manualTimeValidation.error
                  : `立即触发手动全量跑批（重新对比时间范围内全部保单，不跳过历史已核对记录）：${manualTimeValidation.summary}`
            }
          >
            {running ? <Loader2 className="w-4 h-4 animate-spin" /> : <Play className="w-4 h-4" />}
            立即执行跑批
          </button>
        </div>
      </header>

      {/* Manual Batch Scan Time-Range Configuration Bar (Collapsible so KPI + Queue stay above the fold) */}
      <section aria-label="手动跑批时间范围配置" className="glass-panel rounded-none px-5 sm:px-6 py-4 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2.5 min-w-0">
            <span className="wb-card-title text-[14.5px] text-ink-900">手动跑批扫描窗口</span>
            <span className={`wb-badge wb-num ${manualTimeValidation.valid ? 'wb-badge-brand' : 'wb-badge-danger'}`}>
              {manualTimeValidation.valid ? manualTimeValidation.summary : manualTimeValidation.error}
            </span>
            <span className="wb-meta text-[12.5px] hidden md:inline">
              全量重比范围内保单并独立归档
            </span>
          </div>
          <button
            type="button"
            onClick={() => setManualRangeExpanded((prev) => !prev)}
            aria-expanded={manualRangeExpanded || !manualTimeValidation.valid}
            className="wb-btn-secondary h-8 px-3 text-[12.5px] inline-flex items-center gap-1.5 shrink-0"
          >
            <span>{manualRangeExpanded || !manualTimeValidation.valid ? '收起时间范围' : '自定义时间范围'}</span>
            {manualRangeExpanded || !manualTimeValidation.valid ? (
              <ChevronUp className="w-3.5 h-3.5" />
            ) : (
              <ChevronDown className="w-3.5 h-3.5" />
            )}
          </button>
        </div>

        {(manualRangeExpanded || !manualTimeValidation.valid) && (
        <div className="space-y-4 pt-3 border-t border-border-subtle">
          <p className="wb-meta text-ink-600">
            按业务日期与左闭右开时间窗口精准扫描青云对象存储文件，手动执行将强制重新对比范围内全部保单（不跳过历史已核对记录），并独立归档新记录；定时跑批的增量去重与跨批补齐机制保持不变。
          </p>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <label className="space-y-1.5 block">
            <span className="wb-meta font-medium text-ink-800 flex items-center gap-1">
              业务日期
              <span className="text-danger" aria-hidden="true">*</span>
            </span>
            <input
              type="date"
              className="wb-input w-full"
              value={manualBusinessDate}
              onChange={(e) => {
                const nextDate = e.target.value;
                setManualBusinessDate(nextDate);
                const todayStr = getTodayInTimezone(batchTimezone);
                if (nextDate && nextDate !== todayStr) {
                  // 选择历史/非当日日期时，默认扫描全天 [00:00, 24:00)，避免沿用今日当前时刻截断历史目录保单
                  setManualStartTime('');
                  setManualEndIs24(true);
                } else if (nextDate === todayStr) {
                  setManualEndIs24(false);
                  setManualEndTime(getDefaultEndTimeInTimezone(batchTimezone));
                }
              }}
              aria-label="业务日期"
              required
            />
          </label>

          <label className="space-y-1.5 block">
            <span className="wb-meta font-medium text-ink-800 flex items-center justify-between gap-2">
              <span>起始时间（选填，默认 00:00）</span>
              {manualStartTime && (
                <button
                  type="button"
                  className="text-xs text-brand-700 hover:underline"
                  onClick={() => setManualStartTime('')}
                >
                  重置为 00:00
                </button>
              )}
            </span>
            <input
              type="time"
              className="wb-input w-full"
              value={manualStartTime}
              onChange={(e) => setManualStartTime(e.target.value)}
              aria-label="起始时间"
            />
          </label>

          <div className="space-y-1.5">
            <span className="wb-meta font-medium text-ink-800 flex items-center justify-between gap-2">
              <span className="flex items-center gap-1">
                结束时间
                <span className="text-danger" aria-hidden="true">*</span>
              </span>
              <button
                type="button"
                className={`text-xs ${manualEndIs24 ? 'text-brand-700 font-medium' : 'text-ink-600 hover:text-brand-700'}`}
                onClick={() => {
                  setManualEndIs24((prev) => {
                    const next = !prev;
                    if (!next && !manualEndTime) {
                      setManualEndTime('09:00');
                    }
                    return next;
                  });
                }}
              >
                {manualEndIs24 ? '已选 24:00（点击自定义）' : '设为当日 24:00'}
              </button>
            </span>
            {manualEndIs24 ? (
              <div className="wb-input w-full flex items-center justify-between text-ink-800 wb-num">
                <span>24:00（当日截止，含至 23:59:59）</span>
                <button
                  type="button"
                  className="text-xs text-brand-700 hover:underline"
                  onClick={() => setManualEndIs24(false)}
                >
                  修改
                </button>
              </div>
            ) : (
              <input
                type="time"
                className="wb-input w-full"
                value={manualEndTime}
                onChange={(e) => setManualEndTime(e.target.value)}
                aria-label="结束时间"
                required
              />
            )}
          </div>
        </div>

        <div className="wb-glass-well px-4 py-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2 min-w-0">
            {manualTimeValidation.valid ? (
              <>
                <span className="wb-badge wb-badge-brand wb-num">
                  扫描窗口：{manualTimeValidation.summary}
                </span>
                <span className="wb-meta text-ink-600">
                  仅扫描对象修改时间落入 [{manualTimeValidation.startTime}, {manualTimeValidation.endTime}) 区间的文件
                </span>
              </>
            ) : (
              <span className="inline-flex items-center gap-1.5 text-sm font-medium text-danger" role="alert">
                <AlertTriangle className="w-4 h-4 shrink-0" />
                {manualTimeValidation.error}
              </span>
            )}
          </div>
          <div className="flex items-center gap-1.5 flex-wrap">
            <button
              type="button"
              className="wb-btn-ghost text-xs"
              onClick={() => {
                setManualStartTime('');
                setManualEndIs24(true);
              }}
            >
              全天 00:00–24:00
            </button>
            <button
              type="button"
              className="wb-btn-ghost text-xs"
              onClick={() => {
                setManualBusinessDate(getTodayInTimezone(batchTimezone));
                setManualStartTime('');
                setManualEndIs24(false);
                setManualEndTime(getDefaultEndTimeInTimezone(batchTimezone));
              }}
            >
              今日截至当前
            </button>
          </div>
        </div>
        </div>
        )}
      </section>

      {/* Module 2: 4-Cell Running KPI Strip + 1.75fr / 1fr Trend & Distribution Row */}
      <section aria-label="批量运行指标与趋势" className="space-y-5">
        <div className="glass-panel">
          <div className="grid grid-cols-2 lg:grid-cols-4 divide-y lg:divide-y-0 lg:divide-x divide-border-strong/75">
            <div className="p-5 sm:p-6 flex flex-col justify-between gap-3.5">
              <div className="flex items-center justify-between gap-2">
                <span className="wb-meta font-medium text-ink-700">任务总数</span>
                <span className="wb-badge wb-badge-brand wb-num">分页 {jobs.length}</span>
              </div>
              <div className="wb-kpi-value">{total}</div>
              <StudioSparkline values={batchSummary.contractSeries} tone="brand" />
            </div>
            <div className="p-5 sm:p-6 flex flex-col justify-between gap-3.5">
              <div className="flex items-center justify-between gap-2">
                <span className="wb-meta font-medium text-ink-700">当前列表已完成</span>
                <span className="wb-badge wb-badge-success wb-num">{completedJobPct}%</span>
              </div>
              <div className="wb-kpi-value text-success">{batchSummary.completed}</div>
              <StudioSparkline values={batchSummary.successSeries} tone="success" />
            </div>
            <div className="p-5 sm:p-6 flex flex-col justify-between gap-3.5">
              <div className="flex items-center justify-between gap-2">
                <span className="wb-meta font-medium text-ink-700">当前列表合同数</span>
                <span className="wb-badge wb-num">筛选命中 {total} 批</span>
              </div>
              <div className="wb-kpi-value">{batchSummary.contracts}</div>
              <StudioSparkline values={batchSummary.contractSeries} tone="neutral" />
            </div>
            <div className="p-5 sm:p-6 flex flex-col justify-between gap-3.5">
              <div className="flex items-center justify-between gap-2">
                <span className="wb-meta font-medium text-ink-700">累计差异项</span>
                <span className="wb-badge wb-badge-warning wb-num">
                  失败 {batchSummary.failedItemsCount}
                </span>
              </div>
              <div className="wb-kpi-value text-warning">{batchSummary.totalDiffs}</div>
              <StudioSparkline values={batchSummary.diffSeries} tone="warning" />
            </div>
          </div>
        </div>

        <div className="grid grid-cols-1 min-[821px]:grid-cols-[1.75fr_1fr] gap-5 items-stretch">
          <StudioDualTrendChart
            title="批次合同处理与差异趋势"
            subtitle="按近期批次创建顺序展示扫描合同数与检出差异数量"
            primaryLabel="扫描合同数"
            primaryValues={batchSummary.contractSeries}
            primaryTone="brand"
            secondaryLabel="检出差异项"
            secondaryValues={batchSummary.diffSeries}
            secondaryTone="warning"
            labels={batchSummary.labels}
            emptyText="暂无批量任务记录，触发跑批或配置定时调度后将显示执行趋势。"
          />
          <StudioDistributionBars
            title="当前列表批次状态分布"
            headerBadge={
              live ? (
                <LiveStatusChip label="准实时轮询中" />
              ) : (
                <span className="wb-badge wb-num">本页 {jobs.length} / 共 {total} 批</span>
              )
            }
            items={[
              {
                label: '已完成',
                count: batchSummary.completed,
                pct: completedJobPct,
                tone: 'success',
              },
              {
                label: '已完成 (有异常)',
                count: batchSummary.withErrors,
                pct: jobs.length > 0 ? Math.round((batchSummary.withErrors / jobsDenominator) * 100) : 0,
                tone: 'warning',
              },
              {
                label: '失败 / 中断',
                count: batchSummary.failedOrInterrupted,
                pct: jobs.length > 0 ? Math.round((batchSummary.failedOrInterrupted / jobsDenominator) * 100) : 0,
                tone: 'danger',
              },
              {
                label: '执行中',
                count: batchSummary.activeJobs,
                pct: jobs.length > 0 ? Math.round((batchSummary.activeJobs / jobsDenominator) * 100) : 0,
                tone: 'brand',
              },
            ]}
          />
        </div>
      </section>

      {/* Module 3: Compact Orchestration Status Ribbon (Full schedule console lives in /tasks/schedules) */}
      {health && (
        <section
          aria-label="定时调度与执行底座"
          className="glass-panel rounded-none px-5 sm:px-6 py-3.5 flex flex-wrap items-center justify-between gap-3"
        >
          <div className="flex flex-wrap items-center gap-2.5 min-w-0">
            <span className="wb-meta font-medium text-ink-800">定时调度</span>
            <span className={`wb-badge ${health.scheduleEnabled ? 'wb-badge-success' : ''}`}>
              {health.scheduleEnabled ? `已开启 · ${health.scheduleTime || health.cron || '—'}` : '已暂停'}
            </span>
            {health.scheduleEnabled && nextScheduledLabel && (
              <span className="wb-badge wb-badge-brand wb-num">
                下次触发 · {nextScheduledLabel}
              </span>
            )}
            <span className={`wb-badge ${batchReady ? 'wb-badge-success' : 'wb-badge-warning'}`}>
              {batchReady ? '执行底座就绪' : '执行底座待检查'}
            </span>
            {health.workerMode && (
              <span className="wb-meta text-[12.5px] hidden sm:inline">
                {health.workerMode === 'process_pool'
                  ? `进程池 ${health.concurrency ?? 2} 并发`
                  : `线程池 ${health.concurrency ?? 2} 并发`}
              </span>
            )}
          </div>
          {onGoToSettings ? (
            <CtaArrowButton label="管理定时调度" onClick={onGoToSettings} />
          ) : (
            <span className="wb-meta text-[12.5px]">前往「调度管理」调整定时策略</span>
          )}
        </section>
      )}

      {!batchReady && (
        <p className="wb-meta">
          {!health?.s3Configured
            ? '青云对象存储未配置时，立即执行跑批保持禁用，点击不会创建空任务。'
            : health?.pipelineMode === 'QINGCLOUD_LOCAL' && health?.vendorPdfDirReady === false
              ? health.vendorPdfDirError || '打印商本地 PDF 目录不可用，立即执行跑批保持禁用。'
              : health?.pipelineMode === 'QINGCLOUD_ORACLE' && !health?.oracleDriverAvailable
              ? 'Oracle 驱动（oracledb）未安装，立即执行跑批保持禁用。'
              : health?.pipelineMode === 'QINGCLOUD_ORACLE' && !health?.oracleConfigured
                ? `Oracle 数据库未配置完整（缺失：${(health.oracleMissingFields || []).join('、') || 'ORACLE_USER / ORACLE_PASSWORD'}），立即执行跑批保持禁用。`
                : health?.oldContractDirReady === false
                  ? `本地基准目录不可用（${health.oldContractDir || '未配置'}），请检查目录或改用青云基准源模式。`
                  : '批量任务尚未就绪，立即执行跑批保持禁用。'}
        </p>
      )}

      {/* Module 4: Filter Bar & Batch / Document Queue Panel */}
      <section aria-label="批量任务筛选与队列" className="glass-panel wb-sheet-pad space-y-6">
        <div className="space-y-4">
          <GlassRadioGroup
            ariaLabel="批量任务状态筛选"
            value={statusFilter}
            onChange={(value) => {
              setStatusFilter(value);
              setPage(0);
            }}
            options={JOB_FILTERS.map((value) => ({
              value,
              label: value ? JOB_FILTER_LABEL[value] || STATUS_LABEL[value] : '全部',
            }))}
          />

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-2.5">
            <div className="lg:col-span-2">
              <input
                className="wb-input w-full"
                value={query}
                placeholder="搜索任务ID、文档标识"
                onChange={(event) => {
                  setQuery(event.target.value);
                  setPage(0);
                }}
                aria-label="搜索批量任务"
              />
            </div>
            <select
              className="wb-input"
              aria-label="筛选触发方式"
              value={triggerFilter}
              onChange={(e) => {
                setTriggerFilter(e.target.value);
                setPage(0);
              }}
            >
              <option value="">全部方式</option>
              <option value="MANUAL">手动触发</option>
              <option value="SCHEDULE">定时调度</option>
            </select>
            <input
              type="date"
              className="wb-input"
              aria-label="开始日期"
              value={dateFrom}
              onChange={(e) => {
                setDateFrom(e.target.value);
                setPage(0);
              }}
            />
            <div className="flex items-center gap-1.5">
              <select
                className="wb-input flex-1 min-w-0"
                aria-label="任务排序字段"
                value={sortBy}
                onChange={(e) => setSortBy(e.target.value as typeof sortBy)}
              >
                <option value="createdAt">按创建时间</option>
                <option value="durationMs">按执行耗时</option>
                <option value="totalItems">按合同总数</option>
                <option value="diffCount">按差异数量</option>
                <option value="issueCount">按问题数量</option>
              </select>
              <button
                type="button"
                className="wb-btn-secondary px-2.5"
                title={sortOrder === 'desc' ? '当前降序，点击切换升序' : '当前升序，点击切换降序'}
                onClick={() => setSortOrder((prev) => (prev === 'desc' ? 'asc' : 'desc'))}
              >
                <ArrowDownUp className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
          {dateFrom && (
            <div className="flex items-center gap-2">
              <span className="wb-meta">结束日期</span>
              <input
                type="date"
                className="wb-input"
                aria-label="结束日期"
                value={dateTo}
                onChange={(e) => {
                  setDateTo(e.target.value);
                  setPage(0);
                }}
              />
              <button
                type="button"
                className="wb-btn-ghost"
                onClick={() => {
                  setDateFrom('');
                  setDateTo('');
                  setPage(0);
                }}
              >
                清除日期
              </button>
            </div>
          )}
        </div>

      {error && (
        <div
          role="alert"
          className="px-3.5 py-2.5 rounded-[3px] bg-danger-soft border border-danger-line text-[13px] font-medium text-danger flex items-center gap-2"
        >
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* 任务列表 */}
      <div className="space-y-3">
        {!hasLoadedOnce && loading ? (
          <div className="wb-glass-well px-6 py-14 text-center wb-meta">
            正在加载批量任务...
          </div>
        ) : jobs.length === 0 ? (
          <div className="wb-glass-well px-6 py-14 text-center space-y-2.5">
            <p className="wb-subtitle">
              {statusFilter || triggerFilter || dateFrom || query.trim()
                ? '当前筛选条件下暂无批量任务'
                : '还没有启动过批量任务'}
            </p>
            <p className="wb-body text-ink-600">
              任务在点击「手动跑批」或到达设定定时时刻后自动生成并持久化（未到触发时刻前不会预生成任务记录）。
            </p>
          </div>
        ) : (
          jobs.map((job) => {
            const active = selectedId === job.id;
            const progress = Math.max(0, Math.min(100, job.progress ?? 0));
            return (
              <div
                key={job.id}
                className={`wb-row wb-glass-card flex flex-wrap items-center gap-3 ${active ? 'ring-2 ring-brand-600/40 bg-surface-0/44' : ''}`}
              >
                <button
                  type="button"
                  className="min-w-0 flex-1 flex flex-wrap items-center gap-3 text-left"
                  onClick={() => {
                    setSelectedId(job.id);
                    setSelectedItemId(null);
                    setItemDetail(null);
                    setItemPage(0);
                  }}
                >
                  <div className="min-w-[200px] flex-1">
                    <span className={`block wb-card-title truncate ${active ? 'text-brand-700' : 'text-ink-900'}`}>
                      {formatBatchJobDisplayName(job.name, {
                        trigger: job.trigger,
                        jobType: job.jobType,
                        fallbackId: job.id,
                      })}
                    </span>
                    <span className="wb-meta block">
                      <span className="wb-data">{job.id}</span> · <span className="wb-num">{formatTime(job.createdAt)}</span> · {formatBatchActorLabel(job.actor)} · {formatBatchSourceLabel(job.source)}
                    </span>
                  </div>

                  {jobStatusBadge(job.status, job)}

                  <div className="flex items-center gap-2 min-w-[110px]">
                    <div className="w-16 h-1.5 rounded-none bg-surface-3 overflow-hidden">
                      <div className="wb-bar-grow-x h-full bg-brand-600" style={{ width: `${progress}%` }} />
                    </div>
                    <span className="wb-data">{progress}%</span>
                  </div>

                  <span className="wb-data shrink-0 text-ink-600">
                    共 {job.totalItems} · 成 {job.successItems} · 败 {job.failedItems} · 跳 {job.skippedItems ?? 0}
                    {(job.interruptedItems ?? 0) > 0 ? ` · 断 ${job.interruptedItems}` : ''}
                  </span>
                  <span className="wb-data shrink-0">
                    差异 {job.diffCount ?? 0} · 问题 {job.issueCount ?? 0}
                  </span>
                  <span className="wb-meta shrink-0">{formatDuration(job.durationMs)}</span>
                </button>

                {(job.status === 'INTERRUPTED' ||
                  job.status === 'FAILED' ||
                  job.status === 'COMPLETED_WITH_ERRORS') && (
                  <div className="flex items-center gap-1.5 shrink-0">
                    <button
                      type="button"
                      className="wb-btn-secondary"
                      disabled={resumingId === job.id || running}
                      onClick={() => void resumeBatch(job.id, false)}
                      title="跳过已成功与跳过项，仅重跑失败/中断合同"
                    >
                      {resumingId === job.id ? (
                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      ) : (
                        <RefreshCw className="w-3.5 h-3.5" />
                      )}
                      {resumingId === job.id ? '续跑中' : '断点续跑'}
                    </button>
                    {(job.skippedItems ?? 0) > 0 && (
                      <button
                        type="button"
                        className="wb-btn-ghost"
                        disabled={resumingId === job.id || running}
                        onClick={() => void resumeBatch(job.id, true)}
                        title="同时重试跳过项（含取消未跑、缺侧待配对等）"
                      >
                        含跳过项
                      </button>
                    )}
                  </div>
                )}
                {isOpen(job.status) && (
                  <button
                    type="button"
                    className="wb-btn-danger-ghost"
                    disabled={cancellingId === job.id}
                    onClick={() => void cancelBatch(job.id)}
                  >
                    <Square className="w-3.5 h-3.5" />
                    {cancellingId === job.id ? '取消中' : '取消'}
                  </button>
                )}
              </div>
            );
          })
        )}

        {total > pageSize && (
          <div className="flex items-center justify-between pt-2">
            <span className="wb-meta">
              第 {page + 1} / {totalPages} 页（共 {total} 条）
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                className="wb-btn-secondary"
                disabled={page === 0}
                onClick={() => setPage((p) => Math.max(0, p - 1))}
              >
                上一页
              </button>
              <button
                type="button"
                className="wb-btn-secondary"
                disabled={page + 1 >= totalPages}
                onClick={() => setPage((p) => p + 1)}
              >
                下一页
              </button>
            </div>
          </div>
        )}
      </div>

      {/* 批量任务详情（页内四大区域） */}
      {detail && selectedId === detail.id && (
        <div className="space-y-7 border-t border-border-strong pt-7" aria-label="批量任务详情">
          {/* 1. 任务概览 */}
          <section className="space-y-4" aria-label="任务概览">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="wb-subtitle">任务概览</h3>
                <span className="wb-data">
                  {formatBatchJobDisplayName(detail.name, {
                    trigger: detail.trigger,
                    jobType: detail.jobType,
                    fallbackId: detail.id,
                  })}
                </span>
                {jobStatusBadge(detail.status, detail)}
                {detail.executionSummary?.executionMode === 'MANUAL_FULL' && (
                  <span className="wb-badge wb-badge-brand">全量重跑</span>
                )}
                <span className="wb-badge">{formatJobTypeLabel(detail.jobType)}</span>
                <span className="wb-badge">{formatBatchTriggerLabel(detail.trigger)}</span>
                <span className="wb-badge" title={detail.source || undefined}>
                  {formatBatchSourceLabel(detail.source)}
                </span>
                <span className="wb-badge">发起人：{formatBatchActorLabel(detail.actor)}</span>
                {extractJobTimeWindowLabel(detail.configJson) && (
                  <span className="wb-badge wb-badge-brand wb-num">
                    扫描窗口：{extractJobTimeWindowLabel(detail.configJson)}
                  </span>
                )}
              </div>
              <div className="flex items-center gap-2 flex-wrap">
                <GlassRadioGroup
                  ariaLabel="批量任务报告版本"
                  value={reportMode}
                  onChange={(value) => handleReportModeChange(value as BatchReportMode, detail.id)}
                  options={[
                    { value: 'standard', label: '标准版' },
                    { value: 'redacted', label: '脱敏版（不含数值）' },
                  ]}
                />
                <button
                  type="button"
                  className={`wb-btn-secondary ${reportOpen ? 'is-active' : ''}`}
                  disabled={reportLoading}
                  onClick={() => void toggleBatchReportPanel(detail.id)}
                  title="查看统一最终裁决口径的批量处理 JSON 报告（FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS）"
                >
                  {reportLoading && !reportOpen ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  ) : (
                    <FileJson className="w-3.5 h-3.5" />
                  )}
                  {reportOpen ? '收起报告 JSON' : '批量报告 JSON'}
                </button>
                <button
                  type="button"
                  className="wb-btn-secondary"
                  disabled={exportingLedger}
                  onClick={() => void downloadBatchLedgerReport(detail.id)}
                  title="导出本批次统一验收台账报告（单份离线 HTML，含批次总览与核心字段明细）"
                >
                  {exportingLedger ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  ) : (
                    <FileText className="w-3.5 h-3.5" />
                  )}
                  {exportingLedger ? '生成台账报告…' : '导出验收台账报告'}
                </button>
                <button
                  type="button"
                  className="wb-btn-secondary"
                  disabled={reportLoading}
                  onClick={() => void downloadBatchReportJson(detail.id)}
                  title="导出本批次核心字段一致性报告（JSON 格式）"
                >
                  <Download className="w-3.5 h-3.5" />
                  导出报告 JSON
                </button>
                {(detail.status === 'INTERRUPTED' ||
                  detail.status === 'FAILED' ||
                  detail.status === 'COMPLETED_WITH_ERRORS') && (
                  <>
                    <button
                      type="button"
                      className="wb-btn-primary"
                      disabled={resumingId === detail.id || running}
                      onClick={() => void resumeBatch(detail.id, false)}
                      title="仅重试失败与中断合同"
                    >
                      {resumingId === detail.id ? (
                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      ) : (
                        <RefreshCw className="w-3.5 h-3.5" />
                      )}
                      断点续跑
                    </button>
                    {(detail.skippedItems ?? 0) > 0 && (
                      <button
                        type="button"
                        className="wb-btn-secondary"
                        disabled={resumingId === detail.id || running}
                        onClick={() => void resumeBatch(detail.id, true)}
                        title="同时重试跳过项（含取消未跑、缺侧待配对等）"
                      >
                        含跳过项续跑
                      </button>
                    )}
                  </>
                )}
                {isOpen(detail.status) && (
                  <button
                    type="button"
                    className="wb-btn-danger-ghost"
                    disabled={cancellingId === detail.id}
                    onClick={() => void cancelBatch(detail.id)}
                  >
                    <Square className="w-3.5 h-3.5" />
                    取消任务
                  </button>
                )}
              </div>
            </div>

            <dl className="wb-hairline-grid grid-cols-2 sm:grid-cols-5">
              {[
                ['青云查询保单数', detail.executionSummary?.qingcloudQueriedCount ?? detail.totalItems],
                ['PDF 成功匹配', detail.executionSummary?.pdfMatchedCount ?? Math.max(0, detail.totalItems - (detail.skippedItems ?? 0))],
                ['实际启动对比', detail.executionSummary?.compareStartedCount ?? (detail.successItems + detail.failedItems + (detail.runningItems ?? 0))],
                ['已完成对比', detail.executionSummary?.compareCompletedCount ?? detail.successItems],
                ['无差异保单', detail.executionSummary?.consistentCount ?? 0],
                ['存在差异保单', detail.executionSummary?.diffPolicyCount ?? 0],
                ['缺失/匹配失败', detail.executionSummary?.missingOrMismatchCount ?? (detail.skippedItems ?? 0)],
                ['对比执行失败', detail.executionSummary?.compareFailedCount ?? detail.failedItems],
                ['差异明细总数', detail.diffCount ?? 0],
                ['总体进度', `${detail.progress ?? 0}%`],
              ].map(([label, val]) => (
                <div key={String(label)} className="wb-hairline-cell px-4 py-3">
                  <dt className="wb-meta">{label}</dt>
                  <dd className="wb-data text-[16px] font-semibold text-ink-900 mt-1">{val}</dd>
                </div>
              ))}
            </dl>

            {detail.executionSummary?.noPoliciesFound && (
              <div role="status" className="rounded-[3px] bg-surface-1 border border-border-strong px-3 py-2 text-[13px] font-medium text-ink-700">
                所选时间范围内无符合条件的保单（青云实时查询返回 0 份）。
              </div>
            )}

            <div className="flex flex-wrap gap-x-6 gap-y-1 wb-meta">
              <span>任务 ID：<span className="wb-mono text-ink-800">{detail.id}</span></span>
              <span>创建：{formatTime(detail.createdAt)}</span>
              <span>开始：{formatTime(detail.startedAt)}</span>
              <span>结束：{formatTime(detail.finishedAt)}</span>
              <span>耗时：{formatDuration(detail.durationMs)}</span>
              <span>规则版本：<span className="wb-mono text-ink-800">{detail.rulesVersion || '—'}</span></span>
              <span>执行版本：<span className="wb-mono text-ink-800">{detail.execVersion || '1.0.0'}</span></span>
              <span>扫描前缀：<span className="wb-mono text-ink-800">{detail.s3Prefix || '—'}</span></span>
            </div>

            {detail.errorSummary && (
              <div role="alert" className="rounded-[3px] bg-danger-soft border border-danger-line px-3 py-2 text-[13px] font-medium text-danger">
                整体异常摘要：{detail.errorSummary}
              </div>
            )}

            {attachSourceJsonEnabled && (
              <BatchEmailAttachmentSummaryCard
                attachSourceJson={attachSourceJsonEnabled}
                expectedJobId={detail.id}
                summary={attachmentSummary}
                loading={attachmentSummaryLoading}
                error={attachmentSummaryError}
                onRefresh={() => void loadAttachmentSummary(detail.id)}
                onSendBatchEmail={() => void pushBatchEmailNotification(detail.id)}
                sending={batchEmailSending}
                sendNote={batchEmailNote}
                sendError={batchEmailError}
              />
            )}
          </section>

          {/* 1.5 批量处理报告（JSON，全局统一最终裁决口径） */}
          {reportOpen && (
            <section
              className="wb-glass-panel p-4 sm:p-5 space-y-4"
              aria-label="批量处理报告（JSON）"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2 min-w-0">
                  <h3 className="wb-subtitle">批量处理报告（JSON）</h3>
                  <span className="wb-badge wb-badge-brand">
                    统一最终裁决 · FAIL &gt; INCOMPLETE &gt; REVIEW_REQUIRED &gt; PASS
                  </span>
                  {jobReport && (
                    <span className="wb-badge wb-num">v{jobReport.reportVersion}</span>
                  )}
                  {(reportMode === 'redacted' || jobReport?.redacted) && (
                    <span className="wb-badge wb-badge-brand">脱敏版 · 不含数值</span>
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    className="wb-btn-ghost"
                    disabled={reportLoading}
                    onClick={() => void loadJobReport(detail.id)}
                  >
                    {reportLoading ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    ) : (
                      <RefreshCw className="w-3.5 h-3.5" />
                    )}
                    刷新
                  </button>
                  <button
                    type="button"
                    className="wb-btn-secondary"
                    disabled={!jobReport || reportLoading}
                    onClick={() => void copyBatchReportJson()}
                  >
                    {reportCopied ? (
                      <Check className="w-3.5 h-3.5 text-success" />
                    ) : (
                      <Copy className="w-3.5 h-3.5" />
                    )}
                    {reportCopied ? '已复制 JSON' : '复制 JSON'}
                  </button>
                  <button
                    type="button"
                    className="wb-btn-secondary"
                    disabled={!jobReport || reportLoading}
                    onClick={() => void downloadBatchReportJson(detail.id)}
                  >
                    <Download className="w-3.5 h-3.5" />
                    下载 JSON
                  </button>
                  <button
                    type="button"
                    className="wb-btn-ghost"
                    onClick={() => setReportOpen(false)}
                  >
                    <X className="w-4 h-4" />
                    收起
                  </button>
                </div>
              </div>

              {reportError && (
                <div
                  role="alert"
                  className="rounded-[3px] bg-danger-soft border border-danger-line px-3 py-2 text-[13px] font-medium text-danger"
                >
                  {reportError}
                </div>
              )}

              {reportLoading && !jobReport ? (
                <p className="inline-flex items-center gap-2 wb-meta text-brand-700">
                  <Loader2 className="w-4 h-4 animate-spin" />
                  正在生成批量处理 JSON 报告...
                </p>
              ) : (
                jobReport && (
                  <div className="space-y-4">
                    <dl className="wb-hairline-grid grid-cols-2 sm:grid-cols-4">
                      <div className="wb-hairline-cell px-4 py-3">
                        <dt className="wb-meta">已比对保单</dt>
                        <dd className="wb-data text-[16px] font-semibold text-ink-900 mt-1">
                          {jobReport.summary.comparedPolicies}
                          <span className="wb-meta font-normal"> / {jobReport.summary.totalPolicies}</span>
                        </dd>
                      </div>
                      <div className="wb-hairline-cell px-4 py-3">
                        <dt className="wb-meta">最终裁决一致</dt>
                        <dd className="wb-data text-[16px] font-semibold text-success mt-1">
                          {jobReport.summary.consistentPolicies}
                        </dd>
                      </div>
                      <div className="wb-hairline-cell px-4 py-3">
                        <dt className="wb-meta">异常 / 待复核 / 无法判定</dt>
                        <dd
                          className={`wb-data text-[16px] font-semibold mt-1 ${
                            (jobReport.summary.nonPassPolicies ?? jobReport.summary.inconsistentPolicies) > 0
                              ? 'text-danger'
                              : 'text-ink-900'
                          }`}
                        >
                          {jobReport.summary.nonPassPolicies ?? jobReport.summary.inconsistentPolicies}
                        </dd>
                      </div>
                      <div className="wb-hairline-cell px-4 py-3">
                        <dt className="wb-meta">最终一致率</dt>
                        <dd className="wb-data text-[16px] font-semibold text-brand-700 mt-1">
                          {jobReport.summary.consistencyRate}%
                        </dd>
                      </div>
                    </dl>

                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <GlassRadioGroup
                        ariaLabel="批量处理 JSON 报告保单筛选"
                        value={reportFilter}
                        onChange={(value) => setReportFilter(value as BatchReportFilterMode)}
                        options={[
                          {
                            value: 'all',
                            label: `全部保单 (${jobReport.policies.length})`,
                          },
                          {
                            value: 'inconsistent',
                            label: `非一致 / 需处理 (${jobReport.summary.nonPassPolicies ?? jobReport.summary.inconsistentPolicies})`,
                          },
                          {
                            value: 'consistent',
                            label: `仅最终一致 (${jobReport.summary.consistentPolicies})`,
                          },
                        ]}
                      />
                      <span className="wb-meta">
                        核心关注字段 <span className="wb-num text-ink-800">{jobReport.focusFields.length}</span> 项 ·
                        已校验字段 <span className="wb-num text-ink-800">{jobReport.summary.totalCoreFieldsChecked}</span> 项（差异{' '}
                        <span className="wb-num text-ink-800">{jobReport.summary.diffCoreFields}</span> / 豁免{' '}
                        <span className="wb-num text-ink-800">{jobReport.summary.exemptedCoreFields}</span>）·
                        生成于 <span className="wb-num">{formatTime(jobReport.generatedAt)}</span>
                      </span>
                    </div>

                    <div className="wb-code">
                      <pre className="p-4 text-[13px] leading-[1.6] max-h-[460px] overflow-auto whitespace-pre">
                        {formattedBatchReportJson}
                      </pre>
                    </div>
                  </div>
                )
              )}
            </section>
          )}

          {/* 2. 文档处理明细 */}
          <section className="space-y-3 border-t border-border-strong pt-5" aria-label="文档处理明细">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="space-y-0.5">
                <h3 className="wb-subtitle">
                  文档处理明细 (<span className="wb-num">{itemsTotal}</span>)
                </h3>
                <p className="wb-meta text-[12px]">
                  快速定位本批次中存在差异、执行失败或缺件跳过的文档；已归档记录可一键直达「验收台账」查看截图与终验矩阵
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  className={itemIssuesOnly ? 'wb-chip wb-chip-active' : 'wb-chip'}
                  onClick={() => setItemIssuesOnly((v) => !v)}
                  title="仅展示存在差异、失败、中断或缺件跳过的文档"
                >
                  仅看异常/差异
                </button>
                <div>
                  <input
                    className="wb-input"
                    value={itemQuery}
                    placeholder="搜索文档标识 / 名称 / 文件名"
                    aria-label="搜索文档"
                    onChange={(event) => {
                      setItemQuery(event.target.value);
                      setItemPage(0);
                    }}
                  />
                </div>
                <select
                  className="wb-input"
                  aria-label="筛选文档状态"
                  value={itemStatusFilter}
                  onChange={(e) => {
                    setItemStatusFilter(e.target.value);
                    setItemPage(0);
                  }}
                >
                  {ITEM_FILTERS.map((st) => (
                    <option key={st || 'all'} value={st}>
                      {st ? STATUS_LABEL[st] || st : '全部处理状态'}
                    </option>
                  ))}
                </select>
                <select
                  className="wb-input"
                  aria-label="筛选差异严重程度"
                  value={itemSeverityFilter}
                  onChange={(e) => {
                    setItemSeverityFilter(e.target.value);
                    setItemPage(0);
                  }}
                >
                  <option value="">全部严重程度</option>
                  <option value="blocker">致命</option>
                  <option value="major">严重</option>
                  <option value="minor">轻微</option>
                  <option value="none">无问题</option>
                </select>
                <select
                  className="wb-input"
                  aria-label="文档排序"
                  value={itemSortBy}
                  onChange={(e) => setItemSortBy(e.target.value as typeof itemSortBy)}
                >
                  <option value="policyNo">按文档标识</option>
                  <option value="diffCount">按差异数</option>
                  <option value="issueCount">按问题数</option>
                  <option value="durationMs">按耗时</option>
                  <option value="status">按状态</option>
                </select>
                <button
                  type="button"
                  className="wb-btn-secondary px-2.5"
                  onClick={() => setItemSortOrder((o) => (o === 'asc' ? 'desc' : 'asc'))}
                  title="切换升降序"
                >
                  <ArrowDownUp className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>

            {(() => {
              if (items.length === 0) {
                return (
                  <p className="wb-meta">
                    {itemIssuesOnly
                      ? '当前筛选下没有异常或差异文档（可关闭「仅看异常/差异」查看全部文档）。'
                      : '本次扫描或筛选条件下没有文档明细。'}
                  </p>
                );
              }

              return (
                <div className="space-y-1.5">
                  {items.map((item) => {
                    const activeItem = selectedItemId === item.id;
                    const hasIssue =
                      item.status !== 'SUCCESS' ||
                      item.outcome === 'FAIL' ||
                      (item.diffCount ?? 0) > 0 ||
                      (item.issueCount ?? 0) > 0;
                    return (
                      <div
                        key={item.id}
                        className={`wb-row flex flex-wrap items-center gap-2 ${activeItem ? 'bg-surface-2' : ''}`}
                      >
                        <div className="min-w-[200px] flex-1">
                          <span className={`wb-data block ${activeItem ? 'text-brand-700' : 'text-ink-900'}`}>
                            {item.policyNo}
                            {item.contractName && item.contractName !== item.policyNo
                              ? ` · ${item.contractName}`
                              : ''}
                          </span>
                          <span className="wb-meta block">
                            旧：{item.oldPdfName || '—'} ({item.oldPageCount ?? 0}页) · 新：{item.newPdfName || '—'} ({item.newPageCount ?? 0}页)
                            {item.contractVersion ? ` · 版本 ${item.contractVersion}` : ''}
                          </span>
                        </div>

                        {statusBadge(item.status)}
                        {item.oldSourceKind === 'S3' && (
                          <span className="wb-badge wb-badge-brand">对象存储旧件</span>
                        )}
                        {item.pairingState === 'WAITING_PAIR' && (
                          <span className="wb-badge wb-badge-warning">待补齐配对</span>
                        )}
                        {item.pairingState === 'REPAIRED' && (
                          <span className="wb-badge wb-badge-success">
                            已重配{item.repairedByJobId ? ` (${item.repairedByJobId})` : ''}
                          </span>
                        )}
                        {outcomeBadge(item.outcome)}
                        {severityBadge(item.severity)}

                        <span className="wb-data shrink-0">
                          差异 {item.diffCount ?? 0} · 问题 {item.issueCount ?? 0}
                        </span>
                        <span className="wb-meta shrink-0">{formatDuration(item.durationMs)}</span>

                        {item.verificationRecordId && onOpenRecord && (
                          <button
                            type="button"
                            className={hasIssue ? 'wb-btn-primary' : 'wb-btn-secondary'}
                            onClick={() => onOpenRecord(item.verificationRecordId!)}
                            title="前往验收台账打开完整字段矩阵、局部缺陷截图、白名单豁免与导出"
                          >
                            <ExternalLink className="w-3.5 h-3.5" />
                            验收台账详情
                          </button>
                        )}

                        <button
                          type="button"
                          className={item.verificationRecordId && onOpenRecord ? 'wb-btn-ghost' : 'wb-btn-secondary'}
                          onClick={() => void openItemDetail(item.id)}
                          title="在当前页快速预览该合同检出问题、文件哈希与执行诊断"
                        >
                          <FileText className="w-3.5 h-3.5" />
                          问题速览 / 诊断
                        </button>

                        {(item.errorMessage || item.skipReason) && (
                          <span
                            className={`wb-meta w-full ${
                              item.status === 'FAILED' || item.status === 'INTERRUPTED'
                                ? 'text-danger'
                                : 'text-warning'
                            }`}
                          >
                            {item.skipReason ? `[${SKIP_REASON_LABEL[item.skipReason] || item.skipReason}] ` : ''}
                            {item.errorMessage}
                          </span>
                        )}
                      </div>
                    );
                  })}
                </div>
              );
            })()}

            {itemsTotal > itemPageSize && (
              <div className="flex items-center justify-between">
                <span className="wb-meta">
                  第 {itemPage + 1} / {itemTotalPages} 页（共 {itemsTotal} 份合同）
                </span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    className="wb-btn-secondary"
                    disabled={itemPage === 0}
                    onClick={() => setItemPage((p) => Math.max(0, p - 1))}
                  >
                    上一页
                  </button>
                  <button
                    type="button"
                    className="wb-btn-secondary"
                    disabled={itemPage + 1 >= itemTotalPages}
                    onClick={() => setItemPage((p) => p + 1)}
                  >
                    下一页
                  </button>
                </div>
              </div>
            )}
          </section>

          {/* 单份合同问题速览与执行诊断（轻量页内展开；完整字段矩阵、截图与裁定在验收台账） */}
          {(selectedItemId || itemDetailLoading) && (
            <section
              ref={itemDetailRef}
              className="wb-glass-panel space-y-4 p-4 sm:p-5"
              aria-label="单份合同问题速览与执行诊断"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="wb-subtitle">
                  单份合同问题速览与执行诊断
                  {itemDetail ? ` · ${itemDetail.item.policyNo}` : ''}
                </h3>
                <div className="flex flex-wrap items-center gap-2">
                  {itemDetail?.item.verificationRecordId && onOpenRecord && (
                    <button
                      type="button"
                      className="wb-btn-primary"
                      onClick={() => onOpenRecord(itemDetail.item.verificationRecordId!)}
                    >
                      <ExternalLink className="w-3.5 h-3.5" />
                      在验收台账打开完整详情
                    </button>
                  )}
                  {itemDetail && (
                    <button
                      type="button"
                      className="wb-btn-secondary"
                      onClick={() => downloadContractReport(itemDetail)}
                    >
                      <Download className="w-3.5 h-3.5" />
                      导出诊断 JSON
                    </button>
                  )}
                  <button
                    type="button"
                    className="wb-btn-ghost"
                    onClick={() => {
                      setSelectedItemId(null);
                      setItemDetail(null);
                      setHighlightedFindingId(null);
                    }}
                  >
                    <X className="w-4 h-4" />
                    收起
                  </button>
                </div>
              </div>

              {itemDetailLoading && !itemDetail ? (
                <p className="inline-flex items-center gap-2 wb-meta text-brand-700">
                  <Loader2 className="w-4 h-4 animate-spin" />
                  正在加载合同问题与执行诊断...
                </p>
              ) : (
                itemDetail && (
                  <div className="space-y-4">
                    <div className="flex flex-wrap items-center gap-2">
                      {statusBadge(itemDetail.item.status)}
                      {itemUnifiedVerdict && (
                        <span
                          className={`wb-badge ${
                            itemUnifiedVerdict.finalVerdict === 'PASS'
                              ? 'wb-badge-success'
                              : itemUnifiedVerdict.finalVerdict === 'REVIEW_REQUIRED'
                                ? 'wb-badge-warning'
                                : 'wb-badge-danger'
                          }`}
                        >
                          最终裁决：{itemUnifiedVerdict.label}（{itemUnifiedVerdict.finalVerdict}
                          {itemUnifiedVerdict.alertLevel !== 'NONE'
                            ? ` · ${itemUnifiedVerdict.alertLevel}`
                            : ''}
                          ）
                        </span>
                      )}
                      {outcomeBadge(itemDetail.item.outcome)}
                      {severityBadge(itemDetail.item.severity)}
                      <span className="wb-badge">文档名：{itemDetail.item.contractName || itemDetail.item.policyNo}</span>
                      {itemDetail.item.contractVersion && (
                        <span className="wb-badge">版本：{itemDetail.item.contractVersion}</span>
                      )}
                      <span className="wb-badge">耗时：{formatDuration(itemDetail.item.durationMs)}</span>
                    </div>

                    {itemDetail.item.verificationRecordId && onOpenRecord && (
                      <div className="wb-glass-well px-4 py-3 flex flex-wrap items-center justify-between gap-3">
                        <span className="wb-meta text-ink-800">
                          已归档至「验收台账」（<span className="wb-mono text-ink-900">{itemDetail.item.verificationRecordId}</span>）：完整 4 列核心字段矩阵、缺陷现场截图、白名单豁免、多轮复测对比及图文报告导出均在验收台账中统一处理。
                        </span>
                        <CtaArrowButton
                          label="下钻验收台账"
                          onClick={() => onOpenRecord(itemDetail.item.verificationRecordId!)}
                        />
                      </div>
                    )}

                    <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                      <div className="wb-glass-well p-3.5 space-y-1">
                        <div className="wb-meta text-ink-900 font-medium">基准文档</div>
                        <div className="wb-data">{itemDetail.item.oldPdfName || '—'}</div>
                        <div className="wb-meta">页数：<span className="wb-num">{itemDetail.item.oldPageCount ?? 0}</span> · 路径：<span className="wb-mono text-ink-700 break-all">{itemDetail.item.oldPdfKey || '—'}</span></div>
                        <div className="wb-meta break-all">SHA256：<span className="wb-mono text-ink-800">{itemDetail.item.oldSha256 || '—'}</span></div>
                      </div>
                      <div className="wb-glass-well p-3.5 space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="wb-meta text-ink-900 font-medium">目标文档</span>
                          {itemDetail.item.newSourceKind === 'ORACLE_URL' && (
                            <span className="wb-badge wb-badge-brand" title="Oracle EDOR_URL">
                              Oracle 目标文档
                            </span>
                          )}
                          {(itemDetail.item.oracleMatchCount ?? 0) > 1 && (
                            <span className="wb-badge wb-badge-warning">
                              Oracle 命中 {itemDetail.item.oracleMatchCount} 条
                            </span>
                          )}
                        </div>
                        <div className="wb-data">{itemDetail.item.newPdfName || '—'}</div>
                        <div className="wb-meta">
                          页数：<span className="wb-num">{itemDetail.item.newPageCount ?? 0}</span> · 路径：
                          <span className="wb-mono text-ink-700 break-all">
                            {itemDetail.item.newPdfLocalPath || itemDetail.item.newPdfKey || '—'}
                          </span>
                        </div>
                        {itemDetail.item.newPdfUrl && (
                          <div className="wb-meta break-all" title="原始字段：EDOR_URL">
                            目标文档链接：<span className="wb-mono text-ink-700">{itemDetail.item.newPdfUrl}</span>
                            {(itemDetail.item.downloadAttempts ?? 0) > 0 && (
                              <>
                                {' '}· HTTP <span className="wb-num">{itemDetail.item.downloadHttpStatus ?? '—'}</span>（尝试{' '}
                                <span className="wb-num">{itemDetail.item.downloadAttempts}</span> 次）
                              </>
                            )}
                          </div>
                        )}
                        <div className="wb-meta break-all">SHA256：<span className="wb-mono text-ink-800">{itemDetail.item.newSha256 || '—'}</span></div>
                      </div>
                    </div>

                    {itemDetail.item.errorMessage && (
                      <div role="alert" className="rounded-[3px] bg-danger-soft border border-danger-line px-3 py-2 text-[13px] font-medium text-danger">
                        处理异常 / 原因：{itemDetail.item.errorMessage}
                      </div>
                    )}

                    {/* 本文档检出问题速览 */}
                    <div className="space-y-2">
                      <h4 className="wb-meta text-ink-900">
                        本文档检出差异与问题速览 ({itemDetail.findings.length})
                      </h4>
                      {itemDetail.findings.length === 0 ? (
                        <p className="wb-meta">该文档未检出字段或内容差异。</p>
                      ) : (
                        <div className="space-y-1.5 max-h-[340px] overflow-y-auto">
                          {itemDetail.findings.map((f) => {
                            const focused = highlightedFindingId === f.id;
                            return (
                              <div
                                key={f.id}
                                className={`wb-row space-y-1 bg-surface-0/32 backdrop-blur-sm ${focused ? 'bg-brand-50/55 ring-1 ring-brand-600/25' : ''}`}
                              >
                                <div className="flex flex-wrap items-center gap-2">
                                  <span className={`wb-data ${focused ? 'text-brand-700' : 'text-ink-900'}`}>
                                    {f.fieldLabel}
                                  </span>
                                  <span className="wb-badge">{f.section || '文档正文'}</span>
                                  <span className="wb-badge">{DIFF_TYPE_LABEL[f.diffType] || f.diffType}</span>
                                  {severityBadge(f.severity)}
                                  {f.isRuleException && <span className="wb-badge wb-badge-danger">规则异常</span>}
                                  {f.needsReview && <span className="wb-badge wb-badge-warning">待人工复核</span>}
                                  {(f.oldPage || f.newPage) && (
                                    <span className="wb-meta">
                                      页码：基准P.{f.oldPage ?? '—'} / 对比P.{f.newPage ?? '—'}
                                    </span>
                                  )}
                                </div>
                                <p className="wb-meta text-ink-800 break-all">
                                  基准文档：{f.oldValue || '（空）'} → 目标文档：{f.newValue || '（空）'}
                                </p>
                                <p className="wb-meta">判断依据：{f.basis || '—'}</p>
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </div>

                    {/* 原始 PDF 比对引擎报告摘要 */}
                    {itemDetail.compareTask && (
                      <div className="wb-glass-card p-3.5 space-y-1.5">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="wb-meta text-ink-900">
                            原始 PDF 比对引擎报告：<span className="wb-mono text-ink-800">{itemDetail.compareTask.id}</span> · 结论 <span className="wb-mono text-ink-800">{itemDetail.compareTask.verdict}</span>
                          </span>
                          <a
                            href={apiUrl(`/api/v1/pdf-compare/tasks/${itemDetail.compareTask.id}/report`)}
                            target="_blank"
                            rel="noreferrer"
                            className="wb-btn-ghost"
                          >
                            <ExternalLink className="w-3.5 h-3.5" />
                            查看原始引擎 JSON 报告
                          </a>
                        </div>
                        <p className="wb-meta">{itemDetail.compareTask.statement}</p>
                        <p className="wb-meta">
                          旧版 {itemDetail.compareTask.summary.oldPageCount} 页 / 新版 {itemDetail.compareTask.summary.newPageCount} 页 · 确信配对 {itemDetail.compareTask.summary.matchedPages} 页 · 新增 {itemDetail.compareTask.summary.addedPages} 页 · 缺失 {itemDetail.compareTask.summary.missingPages} 页 · 覆盖(文本:{itemDetail.compareTask.summary.coverage.text}, 表格:{itemDetail.compareTask.summary.coverage.tables}, 视觉:{itemDetail.compareTask.summary.coverage.visual}, OCR:{itemDetail.compareTask.summary.coverage.ocr})
                        </p>
                      </div>
                    )}

                    {/* 单份合同执行事件 */}
                    {itemDetail.events.length > 0 && (
                      <div className="space-y-1.5">
                        <h4 className="wb-meta text-ink-900">该合同执行事件 ({itemDetail.events.length})</h4>
                        {itemDetail.events.map((ev) => {
                          const display = formatBatchEventDisplay(ev.message);
                          return (
                            <div key={ev.id} className="wb-row bg-surface-0/30 backdrop-blur-sm space-y-1">
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="wb-meta">{formatTime(ev.at)}</span>
                                <span className="wb-badge">{STAGE_LABEL[ev.stage] || ev.stage}</span>
                                <span className="wb-data flex-1 min-w-0">{display.summary}</span>
                              </div>
                              {display.hasTechnicalDiff && (
                                <details className="text-[12px] text-ink-500">
                                  <summary className="cursor-pointer hover:text-ink-800">查看原始技术信息</summary>
                                  <div className="wb-mono mt-1 text-ink-600 break-all">{display.raw}</div>
                                </details>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                )
              )}
            </section>
          )}

          {/* 3. 本批次执行异常与问题汇总 */}
          <section className="space-y-3 border-t border-border-strong pt-5" aria-label="本批次执行异常与问题汇总">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="space-y-0.5">
                <h3 className="wb-subtitle">本批次执行异常与问题汇总 (<span className="wb-num">{findings.length}</span>)</h3>
                <p className="wb-meta text-[12px]">
                  汇总本批次全部执行报错与字段/内容差异；点击任意问题可定位合同诊断，或直接跳转「验收台账」复核裁定
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <input
                  className="wb-input"
                  value={findingPolicyFilter}
                  placeholder="按保单号筛选问题"
                  aria-label="按保单号筛选问题"
                  onChange={(e) => setFindingPolicyFilter(e.target.value)}
                />
                <select
                  className="wb-input"
                  aria-label="筛选问题类型"
                  value={findingTypeFilter}
                  onChange={(e) => setFindingTypeFilter(e.target.value)}
                >
                  <option value="">全部差异类型</option>
                  <option value="modified">修改</option>
                  <option value="added">新增</option>
                  <option value="deleted">删除</option>
                  <option value="missing">缺失</option>
                  <option value="format">格式变化</option>
                  <option value="structure">结构变化</option>
                </select>
                <select
                  className="wb-input"
                  aria-label="筛选问题严重程度"
                  value={findingSeverityFilter}
                  onChange={(e) => setFindingSeverityFilter(e.target.value)}
                >
                  <option value="">全部严重程度</option>
                  <option value="blocker">致命</option>
                  <option value="major">严重</option>
                  <option value="minor">轻微</option>
                </select>
                <button
                  type="button"
                  className={findingReviewOnly ? 'wb-chip wb-chip-active' : 'wb-chip'}
                  onClick={() => setFindingReviewOnly((v) => !v)}
                >
                  仅看需人工复核
                </button>
              </div>
            </div>

            {failedOrInterruptedItems.length > 0 && (
              <div className="space-y-1.5">
                {failedOrInterruptedItems.map((item) => (
                  <button
                    key={`err-${item.id}`}
                    type="button"
                    className="wb-row w-full flex flex-wrap items-center gap-2 text-left bg-danger-soft"
                    onClick={() => void openItemDetail(item.id)}
                  >
                    <span className="wb-data text-danger">{item.policyNo}</span>
                    {statusBadge(item.status)}
                    <span className="wb-meta text-danger flex-1 min-w-0">{item.errorMessage || '执行异常'}</span>
                    <span className="wb-meta text-brand-700">查看诊断</span>
                  </button>
                ))}
              </div>
            )}

            {findings.length === 0 ? (
              <p className="wb-meta">当前筛选条件下没有字段或内容差异问题。</p>
            ) : (
              <div className="space-y-1.5 max-h-[360px] overflow-y-auto">
                {findings.map((finding) => {
                  const matchedItem = items.find((it) => it.id === finding.itemId);
                  const linkedRecordId = matchedItem?.verificationRecordId;
                  return (
                    <div
                      key={finding.id}
                      className="wb-row w-full flex flex-wrap items-start gap-2"
                    >
                      <button
                        type="button"
                        className="flex-1 min-w-[240px] flex flex-wrap items-start gap-2 text-left outline-none"
                        onClick={() => void openItemDetail(finding.itemId, finding.id)}
                      >
                        {finding.policyNo && <span className="wb-data text-brand-700">{finding.policyNo}</span>}
                        <span className="wb-data text-ink-900">{finding.fieldLabel}</span>
                        <span className="wb-badge">{finding.section || '合同正文'}</span>
                        <span className="wb-badge">{DIFF_TYPE_LABEL[finding.diffType] || finding.diffType}</span>
                        {finding.status === 'exempted' ? (
                          <span className="wb-badge">已白名单豁免</span>
                        ) : (
                          severityBadge(finding.severity)
                        )}
                        {finding.status !== 'exempted' && finding.isRuleException && (
                          <span className="wb-badge wb-badge-danger">规则异常</span>
                        )}
                        {finding.status !== 'exempted' && finding.needsReview && (
                          <span className="wb-badge wb-badge-warning">待复核</span>
                        )}
                        {(finding.oldPage || finding.newPage) && (
                          <span className="wb-meta">
                            旧P.{finding.oldPage ?? '—'} / 新P.{finding.newPage ?? '—'}
                          </span>
                        )}
                        <span className="wb-meta w-full break-all">
                          旧：{finding.oldValue || '（空）'} · 新：{finding.newValue || '（空）'}
                        </span>
                        <span className="wb-meta w-full">{finding.basis}</span>
                      </button>

                      {linkedRecordId && onOpenRecord && (
                        <button
                          type="button"
                          className="wb-btn-ghost h-8 px-2.5 text-[12px] text-brand-700 shrink-0"
                          onClick={() => onOpenRecord(linkedRecordId)}
                        >
                          <ExternalLink className="w-3.5 h-3.5" />
                          验收台账
                        </button>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          {/* 4. 执行日志 */}
          <section className="space-y-3 border-t border-border-strong pt-5" aria-label="执行日志">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="wb-subtitle">执行日志 (<span className="wb-num">{events.length}</span>)</h3>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  className="wb-input"
                  aria-label="筛选日志级别"
                  value={eventLevelFilter}
                  onChange={(e) => setEventLevelFilter(e.target.value)}
                >
                  <option value="">全部级别</option>
                  <option value="info">info</option>
                  <option value="warning">warning</option>
                  <option value="error">error</option>
                </select>
                <select
                  className="wb-input"
                  aria-label="筛选日志阶段"
                  value={eventStageFilter}
                  onChange={(e) => setEventStageFilter(e.target.value)}
                >
                  <option value="">全部阶段</option>
                  <option value="create">create（创建）</option>
                  <option value="scan">scan（扫描）</option>
                  <option value="oracle">oracle（Oracle 查询）</option>
                  <option value="download">download（下载与校验）</option>
                  <option value="compare">compare（比对）</option>
                  <option value="item">item（合同）</option>
                  <option value="finish">finish（结束）</option>
                  <option value="recover">recover（恢复）</option>
                </select>
              </div>
            </div>

            {events.length === 0 ? (
              <p className="wb-meta">没有匹配的日志事件。</p>
            ) : (
              <div className="space-y-1.5 max-h-[360px] overflow-y-auto">
                {events.map((event) => {
                  const display = formatBatchEventDisplay(event.message);
                  const hasRawDetail = Boolean(event.detail && event.detail.trim());
                  const hasExpandable = hasRawDetail || display.hasTechnicalDiff;
                  const expanded = Boolean(expandedEventIds[event.id]);
                  return (
                    <div key={event.id} className="wb-row space-y-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="wb-meta shrink-0">{formatTime(event.at)}</span>
                        <span className="wb-badge">{STAGE_LABEL[event.stage] || event.stage}</span>
                        <span
                          className={`wb-badge ${
                            event.level === 'error'
                              ? 'wb-badge-danger'
                              : event.level === 'warning'
                                ? 'wb-badge-warning'
                                : ''
                          }`}
                        >
                          {formatEventLevelLabel(event.level)}
                        </span>
                        <span className="wb-data min-w-0 flex-1">{display.summary}</span>
                        {hasExpandable && (
                          <button
                            type="button"
                            className="wb-btn-ghost"
                            onClick={() =>
                              setExpandedEventIds((prev) => ({
                                ...prev,
                                [event.id]: !prev[event.id],
                              }))
                            }
                          >
                            {expanded ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                            技术详情
                          </button>
                        )}
                      </div>
                      {hasExpandable && expanded && (
                        <div className="wb-code">
                          <pre className="p-3 text-[13px] overflow-x-auto whitespace-pre-wrap break-all">
                            {display.hasTechnicalDiff ? `[原始日志] ${display.raw}${hasRawDetail ? `\n\n${event.detail}` : ''}` : event.detail}
                          </pre>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </section>
        </div>
      )}
      </section>
    </div>
  );
}

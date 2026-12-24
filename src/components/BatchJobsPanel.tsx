import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowDownUp,
  ChevronDown,
  ChevronRight,
  ChevronUp,
  Loader2,
  Play,
  RefreshCw,
  Square,
  X,
} from 'lucide-react';
import { apiJson, apiUrl } from '../utils/api';
import {
  BatchReportFilterMode,
  buildFallbackBatchReport,
  filterBatchReportPolicies,
  formatBatchReportJson,
  redactBatchReport,
} from '../utils/batchReport';
import {
  getDefaultEndTimeInTimezone,
  getTodayInTimezone,
  validateBatchTimeRange,
} from '../utils/batchTimeRange';
import { LiveStatusChip } from './DirectoryPrimitives';
import { LiveTaskDuration } from './LiveTaskDuration';
import { BatchDetailTab, BatchJobDetailWorkspace } from './BatchJobDetailWorkspace';
import {
  BATCH_STATUS_LABELS,
  formatBatchActorLabel,
  formatBatchJobDisplayName,
  formatBatchSourceLabel,
  formatBatchTriggerLabel,
} from '../utils/displayNaming';
import type {
  BatchEmailAttachmentSummary,
  BatchEvent,
  BatchFinding,
  BatchHealth,
  BatchItemDetail,
  BatchJob,
  BatchJobItem,
  BatchJobReport,
  BatchJobStatus,
  BatchReportMode,
} from '../types/batch';

function jsonHeaders(): Record<string, string> {
  return { 'Content-Type': 'application/json' };
}

const STATUS_LABEL: Record<string, string> = BATCH_STATUS_LABELS;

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

function formatTime(iso?: string | null): string {
  if (!iso) return '—';
  return new Date(iso).toLocaleString('zh-CN');
}

function isOpen(status: string | undefined): boolean {
  return status === 'PENDING' || status === 'RUNNING' || status === 'CANCELLING';
}

export function BatchJobsPanel({
  onOpenRecord,
  onGoToSettings,
  initialJobId,
  onClearInitialJobId,
}: {
  onOpenRecord?: (recordId: string) => void;
  onGoToSettings?: () => void;
  initialJobId?: string | null;
  onClearInitialJobId?: () => void;
}) {
  const [health, setHealth] = useState<BatchHealth | null>(null);
  const [jobs, setJobs] = useState<BatchJob[]>([]);
  const [total, setTotal] = useState(0);

  // Job list filters, sorting, pagination
  const [statusFilter, setStatusFilter] = useState('');
  const [triggerFilter, setTriggerFilter] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [sortBy, setSortBy] = useState<'createdAt' | 'durationMs' | 'totalItems' | 'diffCount' | 'issueCount'>('createdAt');
  const [sortOrder, setSortOrder] = useState<'desc' | 'asc'>('desc');
  const [query, setQuery] = useState('');
  const [page, setPage] = useState(0);
  const pageSize = 20;

  // Selected job & focused detail workspace
  const [selectedId, setSelectedId] = useState<string | null>(null);

  useEffect(() => {
    if (!initialJobId) return;
    setSelectedId(initialJobId);
    setDetailTab('items');
    onClearInitialJobId?.();
  }, [initialJobId, onClearInitialJobId]);
  const [detailTab, setDetailTab] = useState<BatchDetailTab>('items');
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

  // Single contract diagnosis drawer
  const [selectedItemId, setSelectedItemId] = useState<string | null>(null);
  const [itemDetail, setItemDetail] = useState<BatchItemDetail | null>(null);
  const [itemDetailLoading, setItemDetailLoading] = useState(false);
  const [highlightedFindingId, setHighlightedFindingId] = useState<string | null>(null);

  // Batch report & export state (standard / redacted)
  const [jobReport, setJobReport] = useState<BatchJobReport | null>(null);
  const [reportLoading, setReportLoading] = useState(false);
  const [reportError, setReportError] = useState<string | null>(null);
  const [exportingLedger, setExportingLedger] = useState(false);
  const [reportFilter, setReportFilter] = useState<BatchReportFilterMode>('all');
  const [reportMode, setReportMode] = useState<BatchReportMode>('standard');
  const [reportCopied, setReportCopied] = useState(false);
  const reportCopyTimerRef = useRef<number | null>(null);

  // Optional source JSON email attachment state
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

  // Collapsible manual batch trigger panel
  const [manualTriggerOpen, setManualTriggerOpen] = useState(false);
  const [manualBusinessDate, setManualBusinessDate] = useState<string>(() =>
    getTodayInTimezone('Asia/Shanghai')
  );
  const [manualStartTime, setManualStartTime] = useState<string>('');
  const [manualEndTime, setManualEndTime] = useState<string>(() =>
    getDefaultEndTimeInTimezone('Asia/Shanghai')
  );
  const [manualEndIs24, setManualEndIs24] = useState<boolean>(false);

  const load = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    setError(null);
    try {
      const params = new URLSearchParams();
      if (statusFilter) params.set('status', statusFilter);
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
      setHealth(healthRes.data?.data ?? null);
      setJobs(jobsRes.data?.data?.jobs ?? []);
      setTotal(jobsRes.data?.data?.total ?? 0);
      setHasLoadedOnce(true);
    } catch (err) {
      if (seq !== loadSeqRef.current) return;
      setError(err instanceof Error ? err.message : '加载批量任务失败');
      setHasLoadedOnce(true);
    }
  }, [dateFrom, dateTo, page, query, sortBy, sortOrder, statusFilter, triggerFilter]);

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
        // Non-blocking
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
    setReportError(null);
    setReportFilter('all');
    setReportCopied(false);
    setAttachmentSummary(null);
    setAttachmentSummaryError(null);
    setBatchEmailNote(null);
    setBatchEmailError(null);
    setDetailTab('items');
  }, [selectedId]);

  // Auto-load JSON report when user opens the Reports tab
  useEffect(() => {
    if (!selectedId || detailTab !== 'reports') return;
    const modeMatches = (jobReport?.reportMode || 'standard') === reportMode;
    if (!jobReport || jobReport.job.id !== selectedId || !modeMatches) {
      void loadJobReport(selectedId, reportMode);
    }
  }, [detailTab, jobReport, loadJobReport, reportMode, selectedId]);

  useEffect(() => {
    if (!selectedId || !attachSourceJsonEnabled || detailTab !== 'reports') return;
    void loadAttachmentSummary(selectedId);
  }, [attachSourceJsonEnabled, detailTab, loadAttachmentSummary, selectedId]);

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
        if (detailTab === 'reports') void loadJobReport(selectedId);
      }
    }, 3000);
    return () => window.clearInterval(timer);
  }, [detailTab, live, load, loadDetail, loadJobReport, selectedId]);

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
      setManualTriggerOpen(false);
      await load();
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
      }>(`/api/v1/batch/jobs/${jobId}/cancellations`, { method: 'POST' });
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

  const handleReportModeChange = (nextMode: BatchReportMode) => {
    setReportMode(nextMode);
    if (selectedId && detailTab === 'reports') {
      void loadJobReport(selectedId, nextMode);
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
          // ignore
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

  const batchReady = health ? (health.batchReady ?? health.s3Configured) : true;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const itemTotalPages = Math.max(1, Math.ceil(itemsTotal / itemPageSize));

  const batchSummary = useMemo(() => {
    const completed = jobs.filter((j) => j.status === 'COMPLETED').length;
    const attention = jobs.filter(
      (j) =>
        j.status === 'COMPLETED_WITH_ERRORS' ||
        j.status === 'FAILED' ||
        j.status === 'INTERRUPTED'
    ).length;
    const activeJobs = jobs.filter((j) => isOpen(j.status)).length;
    const totalDiffs = jobs.reduce((acc, j) => acc + (j.diffCount ?? 0), 0);
    return { completed, attention, activeJobs, totalDiffs };
  }, [jobs]);

  const hasListFilters = Boolean(statusFilter || triggerFilter || dateFrom || dateTo || query.trim());

  const clearListFilters = () => {
    setStatusFilter('');
    setTriggerFilter('');
    setDateFrom('');
    setDateTo('');
    setQuery('');
    setPage(0);
  };

  return (
    <div className="space-y-6">
      {/* Module 1: Focused Header + Collapsible Manual Run Trigger */}
      <header className="flex flex-wrap items-end justify-between gap-4 pt-1">
        <div className="space-y-1 min-w-0">
          <div className="flex flex-wrap items-center gap-2.5">
            <h2 className="wb-title">批量任务</h2>
            {live && <LiveStatusChip label="准实时轮询中" />}
          </div>
          <p className="wb-body text-ink-600">
            发起手动全量跑批、监控批量比对进度、断点续跑异常合同，并按批次查看明细与导出标准/脱敏报告。
          </p>
        </div>

        <div className="flex items-center gap-2 flex-wrap shrink-0">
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
            onClick={() => setManualTriggerOpen((prev) => !prev)}
            disabled={!batchReady}
            aria-expanded={manualTriggerOpen}
            title={
              !batchReady
                ? '执行底座未就绪，请先检查对象存储或基准源配置'
                : '配置业务日期与扫描窗口并发起手动跑批'
            }
          >
            <Play className="w-4 h-4" />
            <span>{manualTriggerOpen ? '收起跑批窗口' : '发起手动跑批'}</span>
            {manualTriggerOpen ? (
              <ChevronUp className="w-3.5 h-3.5" />
            ) : (
              <ChevronDown className="w-3.5 h-3.5" />
            )}
          </button>
        </div>
      </header>

      {/* Readiness Alert (only rendered when not ready) */}
      {!batchReady && (
        <div
          role="status"
          className="glass-panel rounded-none px-5 py-3.5 flex flex-wrap items-center justify-between gap-3 border-l-2 border-warning"
        >
          <div className="flex items-center gap-2 text-[13px] text-ink-800">
            <AlertTriangle className="w-4 h-4 text-warning shrink-0" />
            <span>
              {!health?.s3Configured
                ? '青云对象存储未配置，手动跑批暂不可用。'
                : health?.pipelineMode === 'QINGCLOUD_LOCAL' && health?.vendorPdfDirReady === false
                  ? (health.vendorPdfDirError ? health.vendorPdfDirError.replace(/\/(?:home|var|opt|srv|data|tmp|mnt|usr)\/[^\s，,。)）;；]+/g, '服务器基准目录') : '服务器基准文档目录不可用，手动跑批暂不可用。')
                  : health?.pipelineMode === 'QINGCLOUD_ORACLE' && !health?.oracleConfigured
                    ? `Oracle 未配置完整（缺失：${(health.oracleMissingFields || []).join('、') || 'ORACLE_USER / ORACLE_PASSWORD'}）。`
                    : '批量执行底座尚未就绪，请检查数据源配置。'}
            </span>
          </div>
          {onGoToSettings && (
            <button type="button" onClick={onGoToSettings} className="wb-btn-secondary h-8 px-3 text-[12.5px]">
              前往调度与底座检查
            </button>
          )}
        </div>
      )}

      {/* Collapsible Manual Batch Trigger Panel */}
      {(manualTriggerOpen || !manualTimeValidation.valid) && (
        <section
          aria-label="手动跑批时间窗口配置"
          className="glass-panel rounded-none px-5 sm:px-6 py-5 space-y-4 border-l-2 border-brand-600"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="space-y-0.5">
              <h3 className="wb-subtitle text-[15px]">配置手动全量跑批窗口</h3>
              <p className="wb-meta text-[12.5px]">
                {manualTimeValidation.valid
                  ? `左闭右开区间 [${manualTimeValidation.startTime}, ${manualTimeValidation.endTime}) 强制全量重比并独立归档，不影响定时增量去重。`
                  : manualTimeValidation.error}
              </p>
            </div>
            <div className="flex items-center gap-1.5">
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

          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <label className="space-y-1.5 block">
              <span className="wb-meta font-medium text-ink-800">业务日期 *</span>
              <input
                type="date"
                className="wb-input w-full"
                value={manualBusinessDate}
                onChange={(e) => {
                  const nextDate = e.target.value;
                  setManualBusinessDate(nextDate);
                  const todayStr = getTodayInTimezone(batchTimezone);
                  if (nextDate && nextDate !== todayStr) {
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
              <span className="wb-meta font-medium text-ink-800 flex items-center justify-between">
                <span>起始时间（默认 00:00）</span>
                {manualStartTime && (
                  <button
                    type="button"
                    className="text-xs text-brand-700 hover:underline"
                    onClick={() => setManualStartTime('')}
                  >
                    重置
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
              <span className="wb-meta font-medium text-ink-800 flex items-center justify-between">
                <span>结束时间 *</span>
                <button
                  type="button"
                  className={`text-xs ${manualEndIs24 ? 'text-brand-700 font-medium' : 'text-ink-600 hover:text-brand-700'}`}
                  onClick={() => {
                    setManualEndIs24((prev) => {
                      const next = !prev;
                      if (!next && !manualEndTime) setManualEndTime('09:00');
                      return next;
                    });
                  }}
                >
                  {manualEndIs24 ? '已选 24:00' : '设为 24:00'}
                </button>
              </span>
              {manualEndIs24 ? (
                <div className="wb-input w-full flex items-center justify-between text-ink-800 wb-num">
                  <span>24:00（当日截止）</span>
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

          <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-border-subtle">
            <div>
              {manualTimeValidation.valid ? (
                <span className="wb-badge wb-badge-brand wb-num">
                  扫描窗口：{manualTimeValidation.summary}
                </span>
              ) : (
                <span className="inline-flex items-center gap-1.5 text-sm font-medium text-danger" role="alert">
                  <AlertTriangle className="w-4 h-4 shrink-0" />
                  {manualTimeValidation.error}
                </span>
              )}
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                className="wb-btn-ghost text-[13px]"
                onClick={() => setManualTriggerOpen(false)}
              >
                取消
              </button>
              <button
                type="button"
                className="wb-btn-primary text-[13px]"
                onClick={() => void runBatch()}
                disabled={running || !batchReady || !manualTimeValidation.valid}
              >
                {running ? <Loader2 className="w-4 h-4 animate-spin" /> : <Play className="w-4 h-4" />}
                {running ? '正在启动…' : '确认立即执行'}
              </button>
            </div>
          </div>
        </section>
      )}

      {error && (
        <div
          role="alert"
          className="px-3.5 py-2.5 rounded-[3px] bg-danger-soft border border-danger-line text-[13px] font-medium text-danger flex items-center gap-2"
        >
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Module 2 & 3: Focused Switch between Batch Queue and Batch Detail Workspace */}
      {selectedId && detail && detail.id === selectedId ? (
        <BatchJobDetailWorkspace
          detail={detail}
          activeTab={detailTab}
          onTabChange={setDetailTab}
          onBack={() => {
            setSelectedId(null);
            setSelectedItemId(null);
            setItemDetail(null);
          }}
          onRefresh={() => {
            void loadDetail(detail.id);
            if (detailTab === 'reports') void loadJobReport(detail.id);
          }}
          onOpenRecord={onOpenRecord}
          running={running}
          resumingId={resumingId}
          cancellingId={cancellingId}
          onResumeBatch={(id, includeSkipped) => void resumeBatch(id, includeSkipped)}
          onCancelBatch={(id) => void cancelBatch(id)}
          items={items}
          itemsTotal={itemsTotal}
          itemPage={itemPage}
          itemTotalPages={itemTotalPages}
          itemPageSize={itemPageSize}
          itemStatusFilter={itemStatusFilter}
          itemSeverityFilter={itemSeverityFilter}
          itemIssuesOnly={itemIssuesOnly}
          itemSortBy={itemSortBy}
          itemSortOrder={itemSortOrder}
          itemQuery={itemQuery}
          onItemStatusFilterChange={(v) => {
            setItemStatusFilter(v);
            setItemPage(0);
          }}
          onItemSeverityFilterChange={(v) => {
            setItemSeverityFilter(v);
            setItemPage(0);
          }}
          onItemIssuesOnlyChange={(v) => {
            setItemIssuesOnly(v);
            setItemPage(0);
          }}
          onItemSortByChange={setItemSortBy}
          onItemSortOrderToggle={() => setItemSortOrder((o) => (o === 'asc' ? 'desc' : 'asc'))}
          onItemQueryChange={(v) => {
            setItemQuery(v);
            setItemPage(0);
          }}
          onItemPageChange={setItemPage}
          selectedItemId={selectedItemId}
          itemDetail={itemDetail}
          itemDetailLoading={itemDetailLoading}
          highlightedFindingId={highlightedFindingId}
          onOpenItemDetail={(itemId, focusId) => void openItemDetail(itemId, focusId ?? null)}
          onCloseItemDetail={() => {
            setSelectedItemId(null);
            setItemDetail(null);
            setHighlightedFindingId(null);
          }}
          onDownloadContractReport={downloadContractReport}
          findings={findings}
          findingPolicyFilter={findingPolicyFilter}
          findingTypeFilter={findingTypeFilter}
          findingSeverityFilter={findingSeverityFilter}
          findingReviewOnly={findingReviewOnly}
          onFindingPolicyFilterChange={setFindingPolicyFilter}
          onFindingTypeFilterChange={setFindingTypeFilter}
          onFindingSeverityFilterChange={setFindingSeverityFilter}
          onFindingReviewOnlyChange={setFindingReviewOnly}
          reportMode={reportMode}
          onReportModeChange={handleReportModeChange}
          jobReport={jobReport}
          reportLoading={reportLoading}
          reportError={reportError}
          reportFilter={reportFilter}
          onReportFilterChange={setReportFilter}
          reportCopied={reportCopied}
          exportingLedger={exportingLedger}
          onRefreshJobReport={() => void loadJobReport(detail.id)}
          onCopyBatchReportJson={() => void copyBatchReportJson()}
          onDownloadBatchReportJson={() => void downloadBatchReportJson(detail.id)}
          onDownloadBatchLedgerReport={() => void downloadBatchLedgerReport(detail.id)}
          attachSourceJsonEnabled={attachSourceJsonEnabled}
          attachmentSummary={attachmentSummary}
          attachmentSummaryLoading={attachmentSummaryLoading}
          attachmentSummaryError={attachmentSummaryError}
          batchEmailSending={batchEmailSending}
          batchEmailNote={batchEmailNote}
          batchEmailError={batchEmailError}
          onRefreshAttachmentSummary={() => void loadAttachmentSummary(detail.id)}
          onSendBatchEmail={() => void pushBatchEmailNotification(detail.id)}
          events={events}
          eventLevelFilter={eventLevelFilter}
          eventStageFilter={eventStageFilter}
          onEventLevelFilterChange={setEventLevelFilter}
          onEventStageFilterChange={setEventStageFilter}
        />
      ) : (
        <>
          {/* Clickable 4-Cell KPI Filter Strip (Single source of truth for status filtering) */}
          <section className="glass-panel rounded-none" aria-label="批量任务指标筛选">
            <div className="wb-hairline-grid grid-cols-2 lg:grid-cols-4">
              <button
                type="button"
                onClick={() => {
                  setStatusFilter('');
                  setPage(0);
                }}
                aria-pressed={statusFilter === ''}
                className={`wb-hairline-cell wb-kpi-hit text-left px-5 py-4 space-y-1 transition-colors ${
                  statusFilter === '' ? 'is-active' : ''
                }`}
              >
                <div className="wb-meta">全部批次</div>
                <div className="wb-kpi-value wb-num text-[24px] text-ink-900">{total}</div>
                <div className="wb-meta text-[12px]">当前页展示 {jobs.length} 批</div>
              </button>

              <button
                type="button"
                onClick={() => {
                  setStatusFilter((prev) => (prev === 'RUNNING' ? '' : 'RUNNING'));
                  setPage(0);
                }}
                aria-pressed={statusFilter === 'RUNNING'}
                className={`wb-hairline-cell wb-kpi-hit text-left px-5 py-4 space-y-1 transition-colors ${
                  statusFilter === 'RUNNING' ? 'is-active' : ''
                }`}
              >
                <div className="wb-meta">执行中</div>
                <div className="wb-kpi-value wb-num text-[24px] text-brand-700">{batchSummary.activeJobs}</div>
                <div className="wb-meta text-[12px]">运行中自动每 3 秒刷新</div>
              </button>

              <button
                type="button"
                onClick={() => {
                  setStatusFilter((prev) => (prev === 'COMPLETED_WITH_ERRORS' ? '' : 'COMPLETED_WITH_ERRORS'));
                  setPage(0);
                }}
                aria-pressed={statusFilter === 'COMPLETED_WITH_ERRORS' || statusFilter === 'FAILED'}
                className={`wb-hairline-cell wb-kpi-hit text-left px-5 py-4 space-y-1 transition-colors ${
                  statusFilter === 'COMPLETED_WITH_ERRORS' || statusFilter === 'FAILED' ? 'is-active' : ''
                }`}
              >
                <div className="wb-meta">含异常 / 失败</div>
                <div className="wb-kpi-value wb-num text-[24px] text-danger">{batchSummary.attention}</div>
                <div className="wb-meta text-[12px]">当前页累计差异 {batchSummary.totalDiffs} 项</div>
              </button>

              <button
                type="button"
                onClick={() => {
                  setStatusFilter((prev) => (prev === 'COMPLETED' ? '' : 'COMPLETED'));
                  setPage(0);
                }}
                aria-pressed={statusFilter === 'COMPLETED'}
                className={`wb-hairline-cell wb-kpi-hit text-left px-5 py-4 space-y-1 transition-colors ${
                  statusFilter === 'COMPLETED' ? 'is-active' : ''
                }`}
              >
                <div className="wb-meta">已完成</div>
                <div className="wb-kpi-value wb-num text-[24px] text-success">{batchSummary.completed}</div>
                <div className="wb-meta text-[12px]">点击任意批次进入明细与报告</div>
              </button>
            </div>
          </section>

          {/* Batch Queue Panel */}
          <section aria-label="批量任务队列" className="glass-panel rounded-none p-5 sm:p-6 space-y-4">
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-2.5">
              <div className="lg:col-span-2">
                <input
                  className="wb-input w-full h-9 text-[13px]"
                  value={query}
                  placeholder="搜索批次 ID、任务名称或文档标识…"
                  onChange={(event) => {
                    setQuery(event.target.value);
                    setPage(0);
                  }}
                  aria-label="搜索批量任务"
                />
              </div>
              <select
                className="wb-input h-9 text-[13px]"
                aria-label="筛选触发方式"
                value={triggerFilter}
                onChange={(e) => {
                  setTriggerFilter(e.target.value);
                  setPage(0);
                }}
              >
                <option value="">全部触发方式</option>
                <option value="MANUAL">手动触发</option>
                <option value="SCHEDULE">定时调度</option>
              </select>
              <input
                type="date"
                className="wb-input h-9 text-[13px]"
                aria-label="开始日期"
                value={dateFrom}
                onChange={(e) => {
                  setDateFrom(e.target.value);
                  setPage(0);
                }}
              />
              <div className="flex items-center gap-1.5">
                <select
                  className="wb-input h-9 text-[13px] flex-1 min-w-0"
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
                  className="wb-btn-secondary h-9 px-2.5"
                  title={sortOrder === 'desc' ? '当前降序，点击切换升序' : '当前升序，点击切换降序'}
                  onClick={() => setSortOrder((prev) => (prev === 'desc' ? 'asc' : 'desc'))}
                >
                  <ArrowDownUp className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>

            {(dateFrom || hasListFilters) && (
              <div className="flex flex-wrap items-center justify-between gap-2 text-[12.5px]">
                <div className="flex items-center gap-2">
                  {dateFrom && (
                    <>
                      <span className="wb-meta">结束日期</span>
                      <input
                        type="date"
                        className="wb-input h-8 text-[12.5px]"
                        aria-label="结束日期"
                        value={dateTo}
                        onChange={(e) => {
                          setDateTo(e.target.value);
                          setPage(0);
                        }}
                      />
                    </>
                  )}
                </div>
                {hasListFilters && (
                  <button
                    type="button"
                    className="wb-btn-ghost h-8 px-2.5 text-[12.5px] inline-flex items-center gap-1"
                    onClick={clearListFilters}
                  >
                    <X className="w-3.5 h-3.5" />
                    <span>重置筛选</span>
                  </button>
                )}
              </div>
            )}

            <div className="space-y-2.5">
              {!hasLoadedOnce && loading ? (
                <div className="wb-glass-well px-6 py-12 text-center wb-meta">
                  正在加载批量任务…
                </div>
              ) : jobs.length === 0 ? (
                <div className="wb-glass-well px-6 py-12 text-center space-y-2">
                  <p className="wb-subtitle">
                    {hasListFilters ? '当前筛选条件下暂无批量任务' : '还没有批量任务记录'}
                  </p>
                  <p className="wb-meta text-ink-600">
                    点击右上角「发起手动跑批」或在「调度管理」开启定时扫描后，批次记录将自动落库展示。
                  </p>
                </div>
              ) : (
                jobs.map((job) => {
                  const progress = Math.max(0, Math.min(100, job.progress ?? 0));
                  return (
                    <div
                      key={job.id}
                      className="wb-row wb-glass-card flex flex-wrap items-center gap-3 hover:bg-surface-0/45 transition-colors"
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
                        <div className="min-w-[210px] flex-1">
                          <div className="flex items-center gap-2">
                            <span className="wb-card-title truncate text-ink-900">
                              {formatBatchJobDisplayName(job.name, {
                                trigger: job.trigger,
                                jobType: job.jobType,
                                fallbackId: job.id,
                              })}
                            </span>
                            <span className="wb-badge text-[11px] shrink-0">
                              {formatBatchTriggerLabel(job.trigger)}
                            </span>
                          </div>
                          <span className="wb-meta block mt-0.5">
                            <span className="wb-data">{job.id}</span> · <span className="wb-num">{formatTime(job.createdAt)}</span> · {formatBatchActorLabel(job.actor)} · {formatBatchSourceLabel(job.source)}
                          </span>
                        </div>

                        {jobStatusBadge(job.status, job)}

                        <div className="flex items-center gap-2 min-w-[100px]">
                          <div className="w-14 h-1.5 rounded-none bg-surface-3 overflow-hidden">
                            <div className="wb-bar-grow-x h-full bg-brand-600" style={{ width: `${progress}%` }} />
                          </div>
                          <span className="wb-data">{progress}%</span>
                        </div>

                        <span className="wb-data shrink-0 text-ink-600">
                          共 {job.totalItems} · 成 {job.successItems} · 败 {job.failedItems} · 跳 {job.skippedItems ?? 0}
                        </span>
                        <span className={`wb-data shrink-0 ${(job.diffCount ?? 0) > 0 ? 'text-danger font-medium' : ''}`}>
                          差异 {job.diffCount ?? 0}
                        </span>
                        <LiveTaskDuration
                          status={job.status}
                          startedAt={job.startedAt}
                          createdAt={job.createdAt}
                          finishedAt={job.finishedAt}
                          durationMs={job.durationMs}
                          className="wb-meta shrink-0"
                        />
                        <ChevronRight className="w-4 h-4 text-ink-400 shrink-0" />
                      </button>

                      {(job.status === 'INTERRUPTED' ||
                        job.status === 'FAILED' ||
                        job.status === 'COMPLETED_WITH_ERRORS') && (
                        <button
                          type="button"
                          className="wb-btn-secondary h-8 px-2.5 text-[12px] shrink-0"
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
                      )}
                      {isOpen(job.status) && (
                        <button
                          type="button"
                          className="wb-btn-danger-ghost h-8 px-2.5 text-[12px] shrink-0"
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
          </section>
        </>
      )}
    </div>
  );
}

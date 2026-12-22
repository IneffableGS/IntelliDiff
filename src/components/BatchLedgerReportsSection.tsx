import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  AlertTriangle,
  Download,
  ExternalLink,
  Eye,
  FileJson,
  Loader2,
  RefreshCw,
  RotateCcw,
  Send,
  X,
} from 'lucide-react';
import { apiJson, apiUrl } from '../utils/api';
import {
  formatBatchJobDisplayName,
  formatBatchStatusLabel,
  formatBatchTriggerLabel,
} from '../utils/displayNaming';
import { GlassRadioGroup } from './GlassRadioGroup';
import { LiveTaskDuration } from './LiveTaskDuration';
import { ReportPushModal } from './ReportPushModal';
import type { BatchReportMode } from '../types/batch';

export interface BatchLedgerReportSummary {
  totalPolicies: number;
  comparedPolicies: number;
  consistentPolicies: number;
  diffPolicies: number;
  abnormalPolicies: number;
  reviewRequiredPolicies: number;
  incompletePolicies: number;
  failedPolicies: number;
  interruptedPolicies: number;
  skippedPolicies: number;
  pendingPolicies: number;
  passRate: number;
  totalCoreFieldsChecked: number;
  diffCoreFields: number;
}

export interface BatchLedgerReportEntry {
  jobId: string;
  name: string;
  status: string;
  trigger: string;
  actor: string;
  businessDate: string;
  createdAt: string | null;
  startedAt: string | null;
  finishedAt: string | null;
  durationMs: number;
  errorSummary: string;
  summary: BatchLedgerReportSummary;
  reportUrl: string;
  jsonReportUrl: string;
}

interface BatchLedgerReportsPayload {
  reports: BatchLedgerReportEntry[];
  total: number;
  limit: number;
  offset: number;
  overview: {
    batchCount: number;
    totalPolicies: number;
    comparedPolicies: number;
    consistentPolicies: number;
    diffPolicies: number;
    abnormalPolicies: number;
    passRate: number;
  };
}

interface BatchLedgerReportsSectionProps {
  refreshTrigger?: number;
  onGoToBatchJobs?: () => void;
}

const BATCH_STATUS_META: Record<string, { label: string; cls: string }> = {
  COMPLETED: { label: '已完成', cls: 'wb-badge-success' },
  COMPLETED_WITH_ERRORS: { label: '完成（含异常）', cls: 'wb-badge-danger' },
  FAILED: { label: '执行失败', cls: 'wb-badge-danger' },
  INTERRUPTED: { label: '已中断', cls: 'wb-badge-danger' },
  CANCELLED: { label: '已取消', cls: '' },
  RUNNING: { label: '执行中', cls: 'wb-badge-brand' },
  PENDING: { label: '排队中', cls: '' },
};

function formatLocalDateInput(date: Date): string {
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, '0');
  const d = String(date.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

function formatDateTime(iso: string | null): string {
  if (!iso) return '—';
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  return dt.toLocaleString();
}

export const BatchLedgerReportsSection: React.FC<BatchLedgerReportsSectionProps> = ({
  refreshTrigger = 0,
  onGoToBatchJobs,
}) => {
  const [dateMode, setDateMode] = useState<'range' | 'single'>('range');
  const [singleDate, setSingleDate] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [searchQuery, setSearchQuery] = useState('');

  const [reports, setReports] = useState<BatchLedgerReportEntry[]>([]);
  const [total, setTotal] = useState(0);
  const [overview, setOverview] = useState<BatchLedgerReportsPayload['overview']>({
    batchCount: 0,
    totalPolicies: 0,
    comparedPolicies: 0,
    consistentPolicies: 0,
    diffPolicies: 0,
    abnormalPolicies: 0,
    passRate: 0,
  });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [previewEntry, setPreviewEntry] = useState<BatchLedgerReportEntry | null>(null);
  const [previewHtml, setPreviewHtml] = useState<string | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [downloadingId, setDownloadingId] = useState<string | null>(null);
  const [reportMode, setReportMode] = useState<BatchReportMode>('standard');
  const [selectedJobIds, setSelectedJobIds] = useState<string[]>([]);
  const [pushModalOpen, setPushModalOpen] = useState(false);
  const [pushSeedIds, setPushSeedIds] = useState<string[]>([]);

  const dateRangeInvalid = useMemo(() => {
    return dateMode === 'range' && Boolean(dateFrom && dateTo && dateFrom > dateTo);
  }, [dateMode, dateFrom, dateTo]);

  const fetchBatchReports = useCallback(async () => {
    if (dateRangeInvalid) {
      setError('开始日期不能晚于结束日期');
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      params.set('limit', '50');
      if (dateMode === 'single' && singleDate) {
        params.set('date', singleDate);
      } else if (dateMode === 'range') {
        if (dateFrom) params.set('dateFrom', dateFrom);
        if (dateTo) params.set('dateTo', dateTo);
      }
      if (statusFilter !== 'ALL') {
        params.set('status', statusFilter);
      }
      if (searchQuery.trim()) {
        params.set('q', searchQuery.trim());
      }
      const { response, data } = await apiJson<{
        data?: BatchLedgerReportsPayload;
        error?: { message?: string };
      }>(`/api/v1/batch/ledger-reports?${params.toString()}`);
      if (!response.ok || !data?.data) {
        throw new Error(
          data?.error?.message || `加载批量任务报告失败 (HTTP ${response.status})`
        );
      }
      const payload = data.data;
      setReports(payload.reports || []);
      setTotal(payload.total || 0);
      if (payload.overview) {
        setOverview(payload.overview);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载批量任务报告失败');
    } finally {
      setLoading(false);
    }
  }, [dateMode, singleDate, dateFrom, dateTo, statusFilter, searchQuery, dateRangeInvalid]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void fetchBatchReports();
    }, 120);
    return () => window.clearTimeout(timer);
  }, [fetchBatchReports, refreshTrigger]);

  useEffect(() => {
    if (!previewEntry) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setPreviewEntry(null);
        setPreviewHtml(null);
        setPreviewError(null);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [previewEntry]);

  const applyDatePreset = (preset: 'all' | 'today' | '7d' | '30d') => {
    if (preset === 'all') {
      setSingleDate('');
      setDateFrom('');
      setDateTo('');
      return;
    }
    const today = new Date();
    const todayStr = formatLocalDateInput(today);
    if (preset === 'today') {
      setDateMode('single');
      setSingleDate(todayStr);
      setDateFrom(todayStr);
      setDateTo(todayStr);
      return;
    }
    const start = new Date(today);
    start.setDate(today.getDate() - (preset === '7d' ? 6 : 29));
    setDateMode('range');
    setSingleDate('');
    setDateFrom(formatLocalDateInput(start));
    setDateTo(todayStr);
  };

  const resetFilters = () => {
    setDateMode('range');
    setSingleDate('');
    setDateFrom('');
    setDateTo('');
    setStatusFilter('ALL');
    setSearchQuery('');
  };

  const hasAnyFilter = Boolean(
    singleDate || dateFrom || dateTo || statusFilter !== 'ALL' || searchQuery.trim()
  );

  const openReportPreview = async (
    entry: BatchLedgerReportEntry,
    modeOverride?: BatchReportMode
  ) => {
    const activeMode = modeOverride ?? reportMode;
    const redactedParam = activeMode === 'redacted' ? '&redacted=true' : '';
    setPreviewEntry(entry);
    setPreviewHtml(null);
    setPreviewError(null);
    setPreviewLoading(true);
    try {
      const resp = await fetch(
        apiUrl(`/api/v1/batch/jobs/${encodeURIComponent(entry.jobId)}/ledger-report?inline=true${redactedParam}`),
        { credentials: 'include' }
      );
      if (!resp.ok) {
        let msg = `加载批次对比报告失败 (HTTP ${resp.status})`;
        try {
          const payload = (await resp.json()) as { error?: { message?: string } };
          if (payload?.error?.message) msg = payload.error.message;
        } catch {
          // ignore non-JSON body
        }
        throw new Error(msg);
      }
      const htmlText = await resp.text();
      setPreviewHtml(htmlText);
    } catch (err) {
      setPreviewError(err instanceof Error ? err.message : '加载批次对比报告失败');
    } finally {
      setPreviewLoading(false);
    }
  };

  const downloadBatchHtml = async (jobId: string, modeOverride?: BatchReportMode) => {
    const activeMode = modeOverride ?? reportMode;
    const isRedacted = activeMode === 'redacted';
    setDownloadingId(`${jobId}:html`);
    setError(null);
    try {
      const resp = await fetch(
        apiUrl(
          `/api/v1/batch/jobs/${encodeURIComponent(jobId)}/ledger-report${isRedacted ? '?redacted=true' : ''}`
        ),
        { credentials: 'include' }
      );
      if (!resp.ok) {
        throw new Error(`导出批次对比报告失败 (HTTP ${resp.status})`);
      }
      const blob = await resp.blob();
      const safeId = jobId.replace(/[^A-Za-z0-9_.-]+/g, '_');
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `batch_ledger_report_${safeId}${isRedacted ? '_redacted' : ''}.html`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : '导出批次对比报告失败');
    } finally {
      setDownloadingId(null);
    }
  };

  const downloadBatchJson = async (jobId: string, modeOverride?: BatchReportMode) => {
    const activeMode = modeOverride ?? reportMode;
    const isRedacted = activeMode === 'redacted';
    setDownloadingId(`${jobId}:json`);
    setError(null);
    try {
      const resp = await fetch(
        apiUrl(
          `/api/v1/batch/jobs/${encodeURIComponent(jobId)}/report?download=true${isRedacted ? '&redacted=true' : ''}`
        ),
        { credentials: 'include' }
      );
      if (!resp.ok) {
        throw new Error(`导出批次 JSON 报告失败 (HTTP ${resp.status})`);
      }
      const blob = await resp.blob();
      const safeId = jobId.replace(/[^A-Za-z0-9_.-]+/g, '_');
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `batch-report-${safeId}${isRedacted ? '-redacted' : ''}.json`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : '导出批次 JSON 报告失败');
    } finally {
      setDownloadingId(null);
    }
  };

  const openInNewTab = (jobId: string, modeOverride?: BatchReportMode) => {
    const activeMode = modeOverride ?? reportMode;
    const redactedParam = activeMode === 'redacted' ? '&redacted=true' : '';
    window.open(
      apiUrl(`/api/v1/batch/jobs/${encodeURIComponent(jobId)}/ledger-report?inline=true${redactedParam}`),
      '_blank',
      'noopener,noreferrer'
    );
  };

  return (
    <div className="space-y-5">
      {/* Filter Well: Date / Date Range + Keyword + Status */}
      <div className="wb-glass-well p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-3">
            <GlassRadioGroup
              ariaLabel="批次报告日期检索模式"
              value={dateMode}
              options={[
                { value: 'range', label: '按日期范围' },
                { value: 'single', label: '按单日检索' },
              ]}
              onChange={(mode) => {
                setDateMode(mode);
                if (mode === 'single') {
                  setSingleDate(dateFrom || dateTo || formatLocalDateInput(new Date()));
                }
              }}
            />

            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                onClick={() => applyDatePreset('all')}
                className={`wb-chip h-7 px-2.5 text-[12px] ${
                  !singleDate && !dateFrom && !dateTo ? 'wb-chip-active' : ''
                }`}
              >
                全部日期
              </button>
              <button
                type="button"
                onClick={() => applyDatePreset('today')}
                className="wb-chip h-7 px-2.5 text-[12px]"
              >
                今日
              </button>
              <button
                type="button"
                onClick={() => applyDatePreset('7d')}
                className="wb-chip h-7 px-2.5 text-[12px]"
              >
                近 7 天
              </button>
              <button
                type="button"
                onClick={() => applyDatePreset('30d')}
                className="wb-chip h-7 px-2.5 text-[12px]"
              >
                近 30 天
              </button>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <GlassRadioGroup
              ariaLabel="批量任务报告版本"
              value={reportMode}
              options={[
                { value: 'standard', label: '标准版' },
                { value: 'redacted', label: '脱敏版（不含数值）' },
              ]}
              onChange={(mode) => setReportMode(mode as BatchReportMode)}
            />
            {hasAnyFilter && (
              <button
                type="button"
                onClick={resetFilters}
                className="wb-btn-ghost h-8 px-2.5 text-[12.5px] text-brand-700"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                <span>重置筛选</span>
              </button>
            )}
            <button
              type="button"
              onClick={() => void fetchBatchReports()}
              disabled={loading}
              className="wb-btn-secondary h-8 px-3 text-[12.5px]"
            >
              {loading ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <RefreshCw className="w-3.5 h-3.5" />
              )}
              <span>刷新批次</span>
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-12 gap-2.5 items-center">
          {dateMode === 'single' ? (
            <div className="md:col-span-4 flex items-center gap-2">
              <span className="wb-meta shrink-0 text-[12.5px]">批次日期</span>
              <input
                type="date"
                aria-label="按单日筛选批次报告"
                value={singleDate}
                onChange={(e) => setSingleDate(e.target.value)}
                className="wb-input h-[38px] w-full text-[13px]"
              />
            </div>
          ) : (
            <div className="md:col-span-5 flex flex-wrap sm:flex-nowrap items-center gap-2">
              <span className="wb-meta shrink-0 text-[12.5px]">日期范围</span>
              <input
                type="date"
                aria-label="开始日期"
                value={dateFrom}
                onChange={(e) => setDateFrom(e.target.value)}
                className="wb-input h-[38px] min-w-0 flex-1 text-[13px]"
              />
              <span className="wb-meta text-ink-500">至</span>
              <input
                type="date"
                aria-label="结束日期"
                value={dateTo}
                onChange={(e) => setDateTo(e.target.value)}
                className="wb-input h-[38px] min-w-0 flex-1 text-[13px]"
              />
            </div>
          )}

          <div className={dateMode === 'single' ? 'md:col-span-5' : 'md:col-span-4'}>
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="按批次编号、任务名称、操作人或保单号检索..."
              aria-label="检索批量任务报告"
              className="wb-input h-[38px] w-full text-[13px]"
            />
          </div>

          <div className="md:col-span-3">
            <label
              className={`wb-filter-select-wrap w-full ${
                statusFilter !== 'ALL' ? 'is-filtered' : ''
              }`}
            >
              <span className="wb-filter-select-label">状态</span>
              <select
                aria-label="批次状态筛选"
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                className="wb-filter-select w-full"
              >
                <option value="ALL">全部</option>
                <option value="COMPLETED">已完成</option>
                <option value="COMPLETED_WITH_ERRORS">完成（含异常）</option>
                <option value="FAILED">执行失败</option>
                <option value="RUNNING">执行中</option>
                <option value="INTERRUPTED">已中断</option>
                <option value="CANCELLED">已取消</option>
              </select>
            </label>
          </div>
        </div>
      </div>

      {/* Aggregate KPI Hairline Grid for Current Batch Filter */}
      <div
        aria-label="当前筛选批次统计摘要"
        className="wb-hairline-grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 border border-border-strong/75"
      >
        <div className="wb-hairline-cell px-4 py-3.5">
          <div className="wb-meta text-[12px]">批次报告数</div>
          <div className="wb-kpi-value text-[22px] text-ink-900 mt-1">{total}</div>
          <div className="wb-meta text-[12px] mt-0.5">当前展示 {reports.length} 批</div>
        </div>
        <div className="wb-hairline-cell px-4 py-3.5">
          <div className="wb-meta text-[12px]">保单总数</div>
          <div className="wb-kpi-value text-[22px] text-ink-900 mt-1">
            {overview.totalPolicies}
          </div>
          <div className="wb-meta text-[12px] mt-0.5">
            已比对 {overview.comparedPolicies} 份
          </div>
        </div>
        <div className="wb-hairline-cell wb-hairline-cell-success px-4 py-3.5">
          <div className="wb-meta text-[12px]">一致数</div>
          <div className="wb-kpi-value text-[22px] text-success mt-1">
            {overview.consistentPolicies}
          </div>
          <div className="wb-meta text-[12px] mt-0.5">核验通过保单</div>
        </div>
        <div className="wb-hairline-cell wb-hairline-cell-danger px-4 py-3.5">
          <div className="wb-meta text-[12px]">差异数</div>
          <div
            className={`wb-kpi-value text-[22px] mt-1 ${
              overview.diffPolicies > 0 ? 'text-danger' : 'text-ink-900'
            }`}
          >
            {overview.diffPolicies}
          </div>
          <div className="wb-meta text-[12px] mt-0.5">存在实质差异</div>
        </div>
        <div className="wb-hairline-cell wb-hairline-cell-warning px-4 py-3.5">
          <div className="wb-meta text-[12px]">异常数</div>
          <div
            className={`wb-kpi-value text-[22px] mt-1 ${
              overview.abnormalPolicies > 0 ? 'text-danger' : 'text-ink-900'
            }`}
          >
            {overview.abnormalPolicies}
          </div>
          <div className="wb-meta text-[12px] mt-0.5">复核 / 无法判定 / 失败</div>
        </div>
        <div className="wb-hairline-cell wb-hairline-cell-brand px-4 py-3.5">
          <div className="wb-meta text-[12px]">综合通过率</div>
          <div className="wb-kpi-value text-[22px] text-brand-700 mt-1">
            {overview.comparedPolicies > 0 ? `${overview.passRate.toFixed(1)}%` : '—'}
          </div>
          <div className="wb-meta text-[12px] mt-0.5">一致数 / 已比对数</div>
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="px-3.5 py-2.5 rounded-[3px] bg-danger-soft border border-danger-line text-[13px] text-danger flex items-center gap-2"
        >
          <AlertTriangle className="w-4 h-4 text-danger shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Per-Batch Report Table */}
      {loading && reports.length === 0 ? (
        <div className="wb-glass-well p-10 text-center wb-meta flex items-center justify-center gap-2">
          <Loader2 className="w-4 h-4 animate-spin text-brand-600" />
          <span>正在按批次汇总批量任务对比报告...</span>
        </div>
      ) : reports.length === 0 ? (
        <div className="wb-glass-well p-8 text-center space-y-3">
          <div className="wb-card-title text-ink-900">暂无符合条件的批量任务报告</div>
          <p className="wb-meta">
            每个批量任务会自动按批次生成一份完整对比报告；可调整日期筛选或前往批量任务执行跑批。
          </p>
          {onGoToBatchJobs && (
            <div>
              <button
                type="button"
                onClick={onGoToBatchJobs}
                className="wb-btn-secondary"
              >
                前往批量任务
              </button>
            </div>
          )}
        </div>
      ) : (
        <div className="border border-border-strong/75 overflow-hidden">
          <div className="px-4 py-3 border-b border-border-strong/75 bg-surface-0/26 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2.5">
              <span className="wb-card-title text-[14px] text-ink-900">
                按批次归档的批量任务对比报告
              </span>
              <span className="wb-badge wb-num">共 {total} 个批次</span>
            </div>
            <button
              type="button"
              onClick={() => {
                setPushSeedIds(selectedJobIds);
                setPushModalOpen(true);
              }}
              className="wb-btn-primary h-8 px-3 text-[12.5px]"
              title="选择批次对比报告并推送给指定人员或角色"
            >
              <Send className="w-3.5 h-3.5" />
              <span>
                {selectedJobIds.length > 0
                  ? `推送所选报告 (${selectedJobIds.length})`
                  : '推送对比报告'}
              </span>
            </button>
          </div>
          <div className="overflow-x-auto">
            <table className="wb-table">
              <thead>
                <tr>
                  <th style={{ width: '36px' }}>
                    <input
                      type="checkbox"
                      aria-label="全选当前批次报告"
                      checked={
                        reports.length > 0 &&
                        reports.every((r) => selectedJobIds.includes(r.jobId))
                      }
                      onChange={(e) => {
                        if (e.target.checked) {
                          setSelectedJobIds(reports.map((r) => r.jobId));
                        } else {
                          setSelectedJobIds([]);
                        }
                      }}
                    />
                  </th>
                  <th style={{ width: '12%' }}>批次日期</th>
                  <th style={{ width: '24%' }}>批次名称 / 编号</th>
                  <th style={{ width: '11%' }}>批次状态</th>
                  <th style={{ width: '9%' }}>保单总数</th>
                  <th style={{ width: '16%' }}>一致 / 差异 / 异常</th>
                  <th style={{ width: '9%' }}>通过率</th>
                  <th style={{ width: '19%' }}>报告操作</th>
                </tr>
              </thead>
              <tbody>
                {reports.map((entry) => {
                  const stMeta = BATCH_STATUS_META[entry.status] || {
                    label: formatBatchStatusLabel(entry.status),
                    cls: '',
                  };
                  const s = entry.summary;
                  const trigLabel = formatBatchTriggerLabel(entry.trigger);
                  const displayName = formatBatchJobDisplayName(entry.name, {
                    trigger: entry.trigger,
                    fallbackId: entry.jobId,
                  });
                  const passRateText =
                    s.comparedPolicies > 0 ? `${s.passRate.toFixed(1)}%` : '—';
                  const checked = selectedJobIds.includes(entry.jobId);
                  return (
                    <tr key={entry.jobId}>
                      <td className="whitespace-nowrap">
                        <input
                          type="checkbox"
                          aria-label={`选择批次报告 ${entry.jobId}`}
                          checked={checked}
                          onChange={() =>
                            setSelectedJobIds((prev) =>
                              prev.includes(entry.jobId)
                                ? prev.filter((id) => id !== entry.jobId)
                                : [...prev, entry.jobId]
                            )
                          }
                        />
                      </td>
                      <td className="wb-data whitespace-nowrap text-ink-800">
                        <div>{entry.businessDate || '—'}</div>
                        <div className="wb-meta text-[12px]">
                          <LiveTaskDuration
                            status={entry.status}
                            startedAt={entry.startedAt}
                            createdAt={entry.createdAt}
                            finishedAt={entry.finishedAt}
                            durationMs={entry.durationMs}
                          />
                        </div>
                      </td>
                      <td>
                        <div className="wb-data font-semibold text-ink-900" title={entry.name}>
                          {displayName}
                        </div>
                        <div className="wb-mono text-[12px] text-ink-600 mt-0.5">
                          {entry.jobId} · {trigLabel}
                        </div>
                        {entry.errorSummary && (
                          <div className="text-[12px] text-danger mt-0.5 line-clamp-1">
                            {entry.errorSummary}
                          </div>
                        )}
                      </td>
                      <td className="whitespace-nowrap">
                        <span className={`wb-badge ${stMeta.cls}`}>{stMeta.label}</span>
                      </td>
                      <td className="wb-num whitespace-nowrap">
                        <span className="font-semibold text-ink-900">
                          {s.totalPolicies}
                        </span>
                        <div className="wb-meta text-[12px]">
                          已比对 {s.comparedPolicies}
                        </div>
                      </td>
                      <td className="wb-num whitespace-nowrap">
                        <span className="text-success font-semibold">
                          {s.consistentPolicies}
                        </span>
                        <span className="text-ink-400 mx-1">/</span>
                        <span
                          className={
                            s.diffPolicies > 0
                              ? 'text-danger font-semibold'
                              : 'text-ink-600'
                          }
                        >
                          {s.diffPolicies}
                        </span>
                        <span className="text-ink-400 mx-1">/</span>
                        <span
                          className={
                            s.abnormalPolicies > 0
                              ? 'text-danger font-semibold'
                              : 'text-ink-600'
                          }
                        >
                          {s.abnormalPolicies}
                        </span>
                        <div className="wb-meta text-[12px]">
                          核心差异 {s.diffCoreFields} 项
                        </div>
                      </td>
                      <td className="wb-num whitespace-nowrap font-semibold text-brand-700">
                        {passRateText}
                      </td>
                      <td className="whitespace-nowrap">
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <button
                            type="button"
                            onClick={() => void openReportPreview(entry)}
                            className="wb-btn-primary h-8 px-2.5 text-[12.5px]"
                          >
                            <Eye className="w-3.5 h-3.5" />
                            <span>查看报告</span>
                          </button>
                          <button
                            type="button"
                            onClick={() => void downloadBatchHtml(entry.jobId)}
                            disabled={downloadingId === `${entry.jobId}:html`}
                            className="wb-btn-secondary h-8 px-2.5 text-[12.5px]"
                            title="导出完整批次离线 HTML 对比报告"
                          >
                            {downloadingId === `${entry.jobId}:html` ? (
                              <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            ) : (
                              <Download className="w-3.5 h-3.5" />
                            )}
                            <span>HTML</span>
                          </button>
                          <button
                            type="button"
                            onClick={() => void downloadBatchJson(entry.jobId)}
                            disabled={downloadingId === `${entry.jobId}:json`}
                            className="wb-btn-secondary h-8 px-2.5 text-[12.5px]"
                            title="导出批次标准 JSON 报告"
                          >
                            {downloadingId === `${entry.jobId}:json` ? (
                              <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            ) : (
                              <FileJson className="w-3.5 h-3.5" />
                            )}
                            <span>JSON</span>
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setPushSeedIds([entry.jobId]);
                              setPushModalOpen(true);
                            }}
                            className="wb-btn-secondary h-8 px-2.5 text-[12.5px]"
                            title="推送该批次对比报告给指定人员或角色"
                          >
                            <Send className="w-3.5 h-3.5" />
                            <span>推送</span>
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Full-Batch HTML Report Preview Modal (z-50 per DESIGN.md) */}
      {previewEntry &&
        createPortal(
          <div
            className="wb-glass-backdrop fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-6"
            role="dialog"
            aria-modal="true"
            aria-label={`批次对比报告预览 ${previewEntry.jobId}`}
            onClick={(e) => {
              if (e.target === e.currentTarget) {
                setPreviewEntry(null);
                setPreviewHtml(null);
                setPreviewError(null);
              }
            }}
          >
            <div className="wb-glass-modal w-full max-w-[1260px] h-[90vh] flex flex-col overflow-hidden">
              <div className="px-5 py-3.5 border-b border-border-strong/75 flex flex-wrap items-center justify-between gap-3">
                <div className="min-w-0">
                  <h3 className="wb-subtitle text-ink-900 truncate">
                    批次对比报告 ·{' '}
                    {formatBatchJobDisplayName(previewEntry.name, {
                      trigger: previewEntry.trigger,
                      fallbackId: previewEntry.jobId,
                    })}
                  </h3>
                  <div className="wb-meta text-[12.5px] mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-0.5">
                    <span className="wb-mono">{previewEntry.jobId}</span>
                    <span>日期：{previewEntry.businessDate || '—'}</span>
                    <span>
                      执行时间：{formatDateTime(previewEntry.startedAt || previewEntry.createdAt)}
                    </span>
                    <span className="wb-num">
                      共 {previewEntry.summary.totalPolicies} 份 · 一致{' '}
                      {previewEntry.summary.consistentPolicies} · 差异{' '}
                      {previewEntry.summary.diffPolicies} · 异常{' '}
                      {previewEntry.summary.abnormalPolicies}
                    </span>
                  </div>
                </div>

                <div className="flex items-center gap-2 shrink-0 flex-wrap">
                  <GlassRadioGroup
                    ariaLabel="预览报告版本切换"
                    value={reportMode}
                    options={[
                      { value: 'standard', label: '标准版' },
                      { value: 'redacted', label: '脱敏版' },
                    ]}
                    onChange={(mode) => {
                      const next = mode as BatchReportMode;
                      setReportMode(next);
                      void openReportPreview(previewEntry, next);
                    }}
                  />
                  <button
                    type="button"
                    onClick={() => openInNewTab(previewEntry.jobId)}
                    className="wb-btn-secondary h-8 px-3 text-[12.5px]"
                  >
                    <ExternalLink className="w-3.5 h-3.5" />
                    <span>新窗口查看</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => void downloadBatchHtml(previewEntry.jobId)}
                    className="wb-btn-secondary h-8 px-3 text-[12.5px]"
                  >
                    <Download className="w-3.5 h-3.5" />
                    <span>导出 HTML</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => void downloadBatchJson(previewEntry.jobId)}
                    className="wb-btn-secondary h-8 px-3 text-[12.5px]"
                  >
                    <FileJson className="w-3.5 h-3.5" />
                    <span>导出 JSON</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setPreviewEntry(null);
                      setPreviewHtml(null);
                      setPreviewError(null);
                    }}
                    className="wb-btn-ghost h-8 w-8 p-0 justify-center"
                    aria-label="关闭报告预览"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>
              </div>

              <div className="flex-1 min-h-0 bg-surface-1 relative">
                {previewLoading ? (
                  <div className="h-full flex items-center justify-center gap-2 wb-meta">
                    <Loader2 className="w-5 h-5 animate-spin text-brand-600" />
                    <span>正在生成该批次完整对比报告...</span>
                  </div>
                ) : previewError ? (
                  <div className="p-6">
                    <div
                      role="alert"
                      className="px-4 py-3 bg-danger-soft border border-danger-line text-[13.5px] text-danger flex items-center gap-2"
                    >
                      <AlertTriangle className="w-4 h-4 shrink-0" />
                      <span>{previewError}</span>
                    </div>
                  </div>
                ) : previewHtml ? (
                  <iframe
                    title={`批次对比报告 ${previewEntry.jobId}`}
                    sandbox="allow-same-origin"
                    srcDoc={previewHtml}
                    className="w-full h-full border-0 bg-white"
                  />
                ) : null}
              </div>
            </div>
          </div>,
          document.body
        )}
      <ReportPushModal
        open={pushModalOpen}
        onClose={() => setPushModalOpen(false)}
        reportType="batch_job"
        availableReports={reports.map((entry) => ({
          id: entry.jobId,
          title: formatBatchJobDisplayName(entry.name, {
            trigger: entry.trigger,
            fallbackId: entry.jobId,
          }),
          subtitle: `${entry.jobId} · ${entry.businessDate || '—'} · 保单 ${entry.summary.totalPolicies} 份`,
          badge: (BATCH_STATUS_META[entry.status]?.label || entry.status),
        }))}
        initialSelectedIds={pushSeedIds}
      />
    </div>
  );
};

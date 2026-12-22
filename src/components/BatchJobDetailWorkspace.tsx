import React, { useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowDownUp,
  ArrowLeft,
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  Download,
  ExternalLink,
  FileJson,
  FileText,
  Loader2,
  RefreshCw,
  Square,
  X,
} from 'lucide-react';
import { apiUrl } from '../utils/api';
import {
  alertLevelForFinalVerdict,
  BatchReportFilterMode,
  combineFinalVerdicts,
  evaluateCoreFieldsConsistency,
  filterBatchReportPolicies,
  formatBatchReportJson,
  getFinalVerdictLabel,
} from '../utils/batchReport';
import { extractJobTimeWindowLabel } from '../utils/batchTimeRange';
import { GlassRadioGroup } from './GlassRadioGroup';
import { LiveTaskDuration } from './LiveTaskDuration';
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
import type {
  BatchEmailAttachmentSummary,
  BatchEvent,
  BatchFinding,
  BatchItemDetail,
  BatchJob,
  BatchJobItem,
  BatchJobReport,
  BatchJobStatus,
  BatchReportMode,
} from '../types/batch';

export type BatchDetailTab = 'items' | 'findings' | 'reports' | 'events';

const STATUS_LABEL: Record<string, string> = BATCH_STATUS_LABELS;
const SKIP_REASON_LABEL: Record<string, string> = SKIP_REASON_LABELS;

const SEVERITY_LABEL: Record<string, string> = {
  blocker: '致命',
  major: '严重',
  minor: '轻微',
  none: '无问题',
};

const LAYOUT_SHIFT_FINDING_KINDS = new Set([
  'position',
  'visual_shift',
  'global_margin_shift',
  'anchor_band_shift',
  'image_shift',
  'table_pagination_shift',
  'font',
  'color',
  'style',
  'formatting',
  'whitespace',
  'page_geometry',
]);

function isLayoutShiftFinding(f: BatchFinding): boolean {
  const section = String(f.section || '').trim();
  const label = String(f.fieldLabel || '').trim();
  if (
    section === '版式与字体格式' ||
    label.startsWith('版式位移') ||
    label.startsWith('版面位置差异') ||
    label.startsWith('字体/字号变化')
  ) {
    return true;
  }
  const pos = (f.positionJson && typeof f.positionJson === 'object' ? f.positionJson : {}) as Record<string, unknown>;
  const engineDiffType = String(pos.engineDiffType || '').trim().toLowerCase();
  const ev = (pos.evidence && typeof pos.evidence === 'object' ? pos.evidence : {}) as Record<string, unknown>;
  const kind = String(ev.kind || '').trim().toLowerCase();
  return (engineDiffType === 'layout' || engineDiffType === 'technical') && LAYOUT_SHIFT_FINDING_KINDS.has(kind);
}

function sanitizeDisplayText(text: string | null | undefined): string {
  if (!text) return '';
  return text
    .replace(/(?:生效目录|路径|目录|Dir|Path)[：:]\s*\/(?:home|var|opt|srv|data|tmp|mnt|usr)\/[^\s，,。)）;；\n]+/gi, '')
    .replace(/\/(?:home|var|opt|srv|data|tmp|mnt|usr)\/[^\s，,。)）;；\n]+/g, '（服务器目录）')
    .replace(/[（(]\s*[，,]?\s*[）)]/g, '')
    .trim();
}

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

function formatTime(iso?: string | null): string {
  if (!iso) return '—';
  return new Date(iso).toLocaleString('zh-CN');
}

function isOpenStatus(status?: string): boolean {
  return status === 'PENDING' || status === 'RUNNING' || status === 'CANCELLING';
}

export interface BatchJobDetailWorkspaceProps {
  detail: BatchJob;
  activeTab: BatchDetailTab;
  onTabChange: (tab: BatchDetailTab) => void;
  onBack: () => void;
  onRefresh: () => void;
  onOpenRecord?: (recordId: string) => void;

  // Job actions
  running: boolean;
  resumingId: string | null;
  cancellingId: string | null;
  onResumeBatch: (jobId: string, includeSkipped: boolean) => void;
  onCancelBatch: (jobId: string) => void;

  // Items tab state
  items: BatchJobItem[];
  itemsTotal: number;
  itemPage: number;
  itemTotalPages: number;
  itemPageSize: number;
  itemStatusFilter: string;
  itemSeverityFilter: string;
  itemIssuesOnly: boolean;
  itemSortBy: 'policyNo' | 'diffCount' | 'issueCount' | 'durationMs' | 'status';
  itemSortOrder: 'asc' | 'desc';
  itemQuery: string;
  onItemStatusFilterChange: (v: string) => void;
  onItemSeverityFilterChange: (v: string) => void;
  onItemIssuesOnlyChange: (v: boolean) => void;
  onItemSortByChange: (v: 'policyNo' | 'diffCount' | 'issueCount' | 'durationMs' | 'status') => void;
  onItemSortOrderToggle: () => void;
  onItemQueryChange: (v: string) => void;
  onItemPageChange: (p: number) => void;

  // Single item diagnosis
  selectedItemId: string | null;
  itemDetail: BatchItemDetail | null;
  itemDetailLoading: boolean;
  highlightedFindingId: string | null;
  onOpenItemDetail: (itemId: string, focusFindingId?: string | null) => void;
  onCloseItemDetail: () => void;
  onDownloadContractReport: (detailObj: BatchItemDetail) => void;

  // Findings tab state
  findings: BatchFinding[];
  findingPolicyFilter: string;
  findingTypeFilter: string;
  findingSeverityFilter: string;
  findingReviewOnly: boolean;
  onFindingPolicyFilterChange: (v: string) => void;
  onFindingTypeFilterChange: (v: string) => void;
  onFindingSeverityFilterChange: (v: string) => void;
  onFindingReviewOnlyChange: (v: boolean) => void;

  // Reports tab state
  reportMode: BatchReportMode;
  onReportModeChange: (mode: BatchReportMode) => void;
  jobReport: BatchJobReport | null;
  reportLoading: boolean;
  reportError: string | null;
  reportFilter: BatchReportFilterMode;
  onReportFilterChange: (filter: BatchReportFilterMode) => void;
  reportCopied: boolean;
  exportingLedger: boolean;
  onRefreshJobReport: () => void;
  onCopyBatchReportJson: () => void;
  onDownloadBatchReportJson: () => void;
  onDownloadBatchLedgerReport: () => void;
  attachSourceJsonEnabled: boolean;
  attachmentSummary: BatchEmailAttachmentSummary | null;
  attachmentSummaryLoading: boolean;
  attachmentSummaryError: string | null;
  batchEmailSending: boolean;
  batchEmailNote: string | null;
  batchEmailError: string | null;
  onRefreshAttachmentSummary: () => void;
  onSendBatchEmail: () => void;

  // Events tab state
  events: BatchEvent[];
  eventLevelFilter: string;
  eventStageFilter: string;
  onEventLevelFilterChange: (v: string) => void;
  onEventStageFilterChange: (v: string) => void;
}

export const BatchJobDetailWorkspace: React.FC<BatchJobDetailWorkspaceProps> = ({
  detail,
  activeTab,
  onTabChange,
  onBack,
  onRefresh,
  onOpenRecord,
  running,
  resumingId,
  cancellingId,
  onResumeBatch,
  onCancelBatch,
  items,
  itemsTotal,
  itemPage,
  itemTotalPages,
  itemPageSize,
  itemStatusFilter,
  itemSeverityFilter,
  itemIssuesOnly,
  itemSortBy,
  itemSortOrder,
  itemQuery,
  onItemStatusFilterChange,
  onItemSeverityFilterChange,
  onItemIssuesOnlyChange,
  onItemSortByChange,
  onItemSortOrderToggle,
  onItemQueryChange,
  onItemPageChange,
  selectedItemId,
  itemDetail,
  itemDetailLoading,
  highlightedFindingId,
  onOpenItemDetail,
  onCloseItemDetail,
  onDownloadContractReport,
  findings,
  findingPolicyFilter,
  findingTypeFilter,
  findingSeverityFilter,
  findingReviewOnly,
  onFindingPolicyFilterChange,
  onFindingTypeFilterChange,
  onFindingSeverityFilterChange,
  onFindingReviewOnlyChange,
  reportMode,
  onReportModeChange,
  jobReport,
  reportLoading,
  reportError,
  reportFilter,
  onReportFilterChange,
  reportCopied,
  exportingLedger,
  onRefreshJobReport,
  onCopyBatchReportJson,
  onDownloadBatchReportJson,
  onDownloadBatchLedgerReport,
  attachSourceJsonEnabled,
  attachmentSummary,
  attachmentSummaryLoading,
  attachmentSummaryError,
  batchEmailSending,
  batchEmailNote,
  batchEmailError,
  onRefreshAttachmentSummary,
  onSendBatchEmail,
  events,
  eventLevelFilter,
  eventStageFilter,
  onEventLevelFilterChange,
  onEventStageFilterChange,
}) => {
  const [metaExpanded, setMetaExpanded] = useState(false);
  const [expandedEventIds, setExpandedEventIds] = useState<Record<string, boolean>>({});
  const itemDetailRef = useRef<HTMLDivElement | null>(null);

  const failedOrInterruptedItems = useMemo(
    () => items.filter((item) => item.status === 'FAILED' || item.status === 'INTERRUPTED'),
    [items]
  );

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

  const timeWindowLabel = extractJobTimeWindowLabel(detail.configJson);
  const failedOrSkippedTotal =
    (detail.executionSummary?.compareFailedCount ?? detail.failedItems) +
    (detail.executionSummary?.missingOrMismatchCount ?? (detail.skippedItems ?? 0));

  const openDiagnosisAndScroll = (itemId: string, focusFindingId: string | null = null) => {
    onOpenItemDetail(itemId, focusFindingId);
    if (activeTab !== 'items') {
      onTabChange('items');
    }
    window.setTimeout(() => {
      itemDetailRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }, 80);
  };

  return (
    <div className="space-y-5" aria-label="批量任务详情工作台">
      {/* Top Bar: Back + Job Identity + Lifecycle Actions */}
      <section className="glass-panel rounded-none p-5 sm:p-6 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1.5 min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={onBack}
                className="wb-btn-secondary h-8 px-2.5 text-[12.5px] inline-flex items-center gap-1"
              >
                <ArrowLeft className="w-3.5 h-3.5" />
                <span>返回批次列表</span>
              </button>
              <h3 className="wb-subtitle text-ink-900">
                {formatBatchJobDisplayName(detail.name, {
                  trigger: detail.trigger,
                  jobType: detail.jobType,
                  fallbackId: detail.id,
                })}
              </h3>
              {jobStatusBadge(detail.status, detail)}
              {detail.executionSummary?.executionMode === 'MANUAL_FULL' && (
                <span className="wb-badge wb-badge-brand">全量重跑</span>
              )}
              <span className="wb-badge">{formatBatchTriggerLabel(detail.trigger)}</span>
              {timeWindowLabel && (
                <span className="wb-badge wb-badge-brand wb-num">窗口：{timeWindowLabel}</span>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 wb-meta text-[12.5px]">
              <span>任务 ID：<span className="wb-mono text-ink-800">{detail.id}</span></span>
              <span>发起人：{formatBatchActorLabel(detail.actor)}</span>
              <span>创建时间：<span className="wb-num">{formatTime(detail.createdAt)}</span></span>
              <span>
                耗时：
                <LiveTaskDuration
                  status={detail.status}
                  startedAt={detail.startedAt}
                  createdAt={detail.createdAt}
                  finishedAt={detail.finishedAt}
                  durationMs={detail.durationMs}
                />
              </span>
              <button
                type="button"
                onClick={() => setMetaExpanded((v) => !v)}
                className="text-brand-700 hover:underline inline-flex items-center gap-0.5"
              >
                <span>{metaExpanded ? '收起技术信息' : '更多技术信息'}</span>
                {metaExpanded ? <ChevronUp className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
              </button>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <button
              type="button"
              className="wb-btn-secondary h-8 px-3 text-[12.5px]"
              onClick={onRefresh}
            >
              <RefreshCw className="w-3.5 h-3.5" />
              刷新
            </button>
            {(detail.status === 'INTERRUPTED' ||
              detail.status === 'FAILED' ||
              detail.status === 'COMPLETED_WITH_ERRORS') && (
              <>
                <button
                  type="button"
                  className="wb-btn-primary h-8 px-3 text-[12.5px]"
                  disabled={resumingId === detail.id || running}
                  onClick={() => onResumeBatch(detail.id, false)}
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
                    className="wb-btn-secondary h-8 px-3 text-[12.5px]"
                    disabled={resumingId === detail.id || running}
                    onClick={() => onResumeBatch(detail.id, true)}
                    title="同时重试跳过项（含取消未跑、缺侧待配对等）"
                  >
                    含跳过项续跑
                  </button>
                )}
              </>
            )}
            {isOpenStatus(detail.status) && (
              <button
                type="button"
                className="wb-btn-danger-ghost h-8 px-3 text-[12.5px]"
                disabled={cancellingId === detail.id}
                onClick={() => onCancelBatch(detail.id)}
              >
                <Square className="w-3.5 h-3.5" />
                {cancellingId === detail.id ? '取消中' : '取消任务'}
              </button>
            )}
          </div>
        </div>

        {/* Collapsible Technical Metadata */}
        {metaExpanded && (
          <div className="wb-glass-well px-4 py-2.5 flex flex-wrap gap-x-6 gap-y-1 wb-meta text-[12.5px]">
            <span>任务类型：{formatJobTypeLabel(detail.jobType)}</span>
            <span>来源：{formatBatchSourceLabel(detail.source)}</span>
            <span>开始：{formatTime(detail.startedAt)}</span>
            <span>结束：{formatTime(detail.finishedAt)}</span>
            <span>规则版本：<span className="wb-mono text-ink-800">{detail.rulesVersion || '—'}</span></span>
            <span>执行版本：<span className="wb-mono text-ink-800">{detail.execVersion || '1.0.0'}</span></span>
            <span>扫描前缀：<span className="wb-mono text-ink-800">{detail.s3Prefix || '—'}</span></span>
          </div>
        )}

        {/* Compact 6-Metric Execution Strip */}
        <dl className="wb-hairline-grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6">
          {[
            ['查询保单', detail.executionSummary?.qingcloudQueriedCount ?? detail.totalItems, 'text-ink-900'],
            [
              'PDF 匹配',
              detail.executionSummary?.pdfMatchedCount ??
                Math.max(0, detail.totalItems - (detail.skippedItems ?? 0)),
              'text-ink-900',
            ],
            [
              '已完成对比',
              detail.executionSummary?.compareCompletedCount ?? detail.successItems,
              'text-ink-900',
            ],
            ['无差异保单', detail.executionSummary?.consistentCount ?? 0, 'text-success'],
            [
              '存在差异保单',
              detail.executionSummary?.diffPolicyCount ?? 0,
              (detail.executionSummary?.diffPolicyCount ?? 0) > 0 ? 'text-danger' : 'text-ink-900',
            ],
            [
              '失败 / 跳过',
              failedOrSkippedTotal,
              failedOrSkippedTotal > 0 ? 'text-warning' : 'text-ink-900',
            ],
          ].map(([label, val, tone]) => (
            <div key={String(label)} className="wb-hairline-cell px-4 py-3">
              <dt className="wb-meta">{label}</dt>
              <dd className={`wb-data text-[17px] font-semibold mt-1 ${tone}`}>{val}</dd>
            </div>
          ))}
        </dl>

        {detail.executionSummary?.noPoliciesFound && (
          <div
            role="status"
            className="rounded-[3px] bg-surface-1 border border-border-strong px-3 py-2 text-[13px] font-medium text-ink-700"
          >
            所选时间范围内无符合条件的保单（青云实时查询返回 0 份）。
          </div>
        )}

        {detail.errorSummary && (
          <div
            role="alert"
            className="rounded-[3px] bg-danger-soft border border-danger-line px-3 py-2 text-[13px] font-medium text-danger"
          >
            整体异常摘要：{detail.errorSummary}
          </div>
        )}
      </section>

      {/* 4 Independent Functional Tabs */}
      <section className="glass-panel rounded-none p-5 sm:p-6 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border-subtle pb-4">
          <GlassRadioGroup
            ariaLabel="批次详情视图切换"
            value={activeTab}
            onChange={(value) => onTabChange(value as BatchDetailTab)}
            options={[
              { value: 'items', label: `合同明细 (${itemsTotal})` },
              {
                value: 'findings',
                label: `异常与差异 (${findings.length + failedOrInterruptedItems.length})`,
              },
              { value: 'reports', label: '报告与导出' },
              { value: 'events', label: `执行日志 (${events.length})` },
            ]}
          />
          <span className="wb-meta text-[12.5px]">
            总体进度 <span className="wb-num text-ink-900 font-medium">{detail.progress ?? 0}%</span> · 差异明细{' '}
            <span className="wb-num text-ink-900 font-medium">{detail.diffCount ?? 0}</span> 项
          </span>
        </div>

        {/* Tab 1: 合同明细 */}
        {activeTab === 'items' && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  className={itemIssuesOnly ? 'wb-chip wb-chip-active' : 'wb-chip'}
                  onClick={() => onItemIssuesOnlyChange(!itemIssuesOnly)}
                  title="仅展示存在差异、失败、中断或缺件跳过的文档"
                >
                  仅看异常/差异
                </button>
                <input
                  className="wb-input h-9 text-[13px]"
                  value={itemQuery}
                  placeholder="搜索保单号 / 名称 / 文件名"
                  aria-label="搜索文档"
                  onChange={(event) => onItemQueryChange(event.target.value)}
                />
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  className="wb-input h-9 text-[13px]"
                  aria-label="筛选文档状态"
                  value={itemStatusFilter}
                  onChange={(e) => onItemStatusFilterChange(e.target.value)}
                >
                  {ITEM_FILTERS.map((st) => (
                    <option key={st || 'all'} value={st}>
                      {st ? STATUS_LABEL[st] || st : '全部状态'}
                    </option>
                  ))}
                </select>
                <select
                  className="wb-input h-9 text-[13px]"
                  aria-label="筛选差异严重程度"
                  value={itemSeverityFilter}
                  onChange={(e) => onItemSeverityFilterChange(e.target.value)}
                >
                  <option value="">全部严重度</option>
                  <option value="blocker">致命</option>
                  <option value="major">严重</option>
                  <option value="minor">轻微</option>
                  <option value="none">无问题</option>
                </select>
                <select
                  className="wb-input h-9 text-[13px]"
                  aria-label="文档排序"
                  value={itemSortBy}
                  onChange={(e) => onItemSortByChange(e.target.value as typeof itemSortBy)}
                >
                  <option value="policyNo">按文档标识</option>
                  <option value="diffCount">按差异数</option>
                  <option value="issueCount">按问题数</option>
                  <option value="durationMs">按耗时</option>
                  <option value="status">按状态</option>
                </select>
                <button
                  type="button"
                  className="wb-btn-secondary h-9 px-2.5"
                  onClick={onItemSortOrderToggle}
                  title="切换升降序"
                >
                  <ArrowDownUp className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>

            {items.length === 0 ? (
              <p className="wb-meta py-8 text-center">
                {itemIssuesOnly
                  ? '当前筛选下没有异常或差异文档（可关闭「仅看异常/差异」查看全部文档）。'
                  : '本次扫描或筛选条件下没有文档明细。'}
              </p>
            ) : (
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
                      className={`wb-row flex flex-wrap items-center gap-2 ${activeItem ? 'bg-surface-2 ring-1 ring-brand-600/30' : ''}`}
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
                      {item.pairingState === 'WAITING_PAIR' && (
                        <span className="wb-badge wb-badge-warning">待补齐配对</span>
                      )}
                      {item.pairingState === 'REPAIRED' && (
                        <span className="wb-badge wb-badge-success">已重配</span>
                      )}
                      {outcomeBadge(item.outcome)}
                      {severityBadge(item.severity)}

                      <span className="wb-data shrink-0">
                        差异 {item.diffCount ?? 0} · 问题 {item.issueCount ?? 0}
                      </span>
                      <LiveTaskDuration
                        status={item.status}
                        startedAt={item.startedAt}
                        createdAt={item.createdAt}
                        finishedAt={item.finishedAt}
                        durationMs={item.durationMs}
                        className="wb-meta shrink-0"
                      />

                      {item.verificationRecordId && onOpenRecord && (
                        <button
                          type="button"
                          className={hasIssue ? 'wb-btn-primary h-8 px-2.5 text-[12px]' : 'wb-btn-secondary h-8 px-2.5 text-[12px]'}
                          onClick={() => onOpenRecord(item.verificationRecordId!)}
                          title="前往验收台账打开完整字段矩阵、缺陷截图与白名单豁免"
                        >
                          <ExternalLink className="w-3.5 h-3.5" />
                          验收台账
                        </button>
                      )}

                      <button
                        type="button"
                        className="wb-btn-ghost h-8 px-2.5 text-[12px]"
                        onClick={() => openDiagnosisAndScroll(item.id)}
                      >
                        <FileText className="w-3.5 h-3.5" />
                        诊断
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
            )}

            {itemsTotal > itemPageSize && (
              <div className="flex items-center justify-between pt-2">
                <span className="wb-meta">
                  第 {itemPage + 1} / {itemTotalPages} 页（共 {itemsTotal} 份合同）
                </span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    className="wb-btn-secondary"
                    disabled={itemPage === 0}
                    onClick={() => onItemPageChange(Math.max(0, itemPage - 1))}
                  >
                    上一页
                  </button>
                  <button
                    type="button"
                    className="wb-btn-secondary"
                    disabled={itemPage + 1 >= itemTotalPages}
                    onClick={() => onItemPageChange(itemPage + 1)}
                  >
                    下一页
                  </button>
                </div>
              </div>
            )}

            {/* Inline Single-Contract Diagnosis Drawer */}
            {(selectedItemId || itemDetailLoading) && (
              <div
                ref={itemDetailRef}
                className="wb-glass-well space-y-4 p-4 sm:p-5 border border-border-strong"
                aria-label="单份合同执行诊断"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h4 className="wb-subtitle text-[15px]">
                    单份合同执行诊断{itemDetail ? ` · ${itemDetail.item.policyNo}` : ''}
                  </h4>
                  <div className="flex flex-wrap items-center gap-2">
                    {itemDetail?.item.verificationRecordId && onOpenRecord && (
                      <button
                        type="button"
                        className="wb-btn-primary h-8 px-2.5 text-[12px]"
                        onClick={() => onOpenRecord(itemDetail.item.verificationRecordId!)}
                      >
                        <ExternalLink className="w-3.5 h-3.5" />
                        验收台账完整详情
                      </button>
                    )}
                    {itemDetail && (
                      <button
                        type="button"
                        className="wb-btn-secondary h-8 px-2.5 text-[12px]"
                        onClick={() => onDownloadContractReport(itemDetail)}
                      >
                        <Download className="w-3.5 h-3.5" />
                        导出诊断 JSON
                      </button>
                    )}
                    <button
                      type="button"
                      className="wb-btn-ghost h-8 px-2.5 text-[12px]"
                      onClick={onCloseItemDetail}
                    >
                      <X className="w-4 h-4" />
                      关闭
                    </button>
                  </div>
                </div>

                {itemDetailLoading && !itemDetail ? (
                  <p className="inline-flex items-center gap-2 wb-meta text-brand-700">
                    <Loader2 className="w-4 h-4 animate-spin" />
                    正在加载合同诊断信息…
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
                            最终裁决：{itemUnifiedVerdict.label}（{itemUnifiedVerdict.finalVerdict}）
                          </span>
                        )}
                        {severityBadge(itemDetail.item.severity)}
                        <span className="wb-badge">
                          耗时：
                          <LiveTaskDuration
                            status={itemDetail.item.status}
                            startedAt={itemDetail.item.startedAt}
                            createdAt={itemDetail.item.createdAt}
                            finishedAt={itemDetail.item.finishedAt}
                            durationMs={itemDetail.item.durationMs}
                          />
                        </span>
                      </div>

                      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                        <div className="wb-glass-card p-3 space-y-1">
                          <div className="wb-meta text-ink-900 font-medium">基准文档</div>
                          <div className="wb-data">{itemDetail.item.oldPdfName || '—'}</div>
                          <div className="wb-meta">
                            页数：<span className="wb-num">{itemDetail.item.oldPageCount ?? 0}</span>
                          </div>
                          <div className="wb-meta break-all">
                            SHA256：<span className="wb-mono text-ink-800">{itemDetail.item.oldSha256 || '—'}</span>
                          </div>
                        </div>
                        <div className="wb-glass-card p-3 space-y-1">
                          <div className="wb-meta text-ink-900 font-medium">目标文档</div>
                          <div className="wb-data">{itemDetail.item.newPdfName || '—'}</div>
                          <div className="wb-meta">
                            页数：<span className="wb-num">{itemDetail.item.newPageCount ?? 0}</span>
                          </div>
                          <div className="wb-meta break-all">
                            SHA256：<span className="wb-mono text-ink-800">{itemDetail.item.newSha256 || '—'}</span>
                          </div>
                        </div>
                      </div>

                      {itemDetail.item.errorMessage && (
                        <div
                          role="alert"
                          className="rounded-[3px] bg-danger-soft border border-danger-line px-3 py-2 text-[13px] font-medium text-danger"
                        >
                          处理异常：{sanitizeDisplayText(itemDetail.item.errorMessage)}
                        </div>
                      )}

                      {itemDetail.findings.filter((f) => !isLayoutShiftFinding(f)).length > 0 && (
                        <div className="space-y-1.5 max-h-[280px] overflow-y-auto">
                          <h5 className="wb-meta text-ink-900 font-medium">
                            检出差异 ({itemDetail.findings.filter((f) => !isLayoutShiftFinding(f)).length})
                          </h5>
                          {itemDetail.findings.filter((f) => !isLayoutShiftFinding(f)).map((f) => {
                            const focused = highlightedFindingId === f.id;
                            return (
                              <div
                                key={f.id}
                                className={`wb-row space-y-1 bg-surface-0/40 ${focused ? 'bg-brand-50/55 ring-1 ring-brand-600/25' : ''}`}
                              >
                                <div className="flex flex-wrap items-center gap-2">
                                  <span className={`wb-data ${focused ? 'text-brand-700' : 'text-ink-900'}`}>
                                    {f.fieldLabel}
                                  </span>
                                  <span className="wb-badge">{DIFF_TYPE_LABEL[f.diffType] || f.diffType}</span>
                                  {severityBadge(f.severity)}
                                  {(f.oldPage || f.newPage) && (
                                    <span className="wb-meta">
                                      页码：基准P.{f.oldPage ?? '—'} / 目标P.{f.newPage ?? '—'}
                                    </span>
                                  )}
                                </div>
                                <p className="wb-meta text-ink-800 break-all">
                                  基准：{f.oldValue || '（空）'} → 目标：{f.newValue || '（空）'}
                                </p>
                                {f.basis && <p className="wb-meta">依据：{f.basis}</p>}
                              </div>
                            );
                          })}
                        </div>
                      )}

                      {itemDetail.compareTask && (
                        <div className="wb-glass-card p-3 flex flex-wrap items-center justify-between gap-2">
                          <span className="wb-meta text-ink-800">
                            原始引擎报告：<span className="wb-mono">{itemDetail.compareTask.id}</span> · 结论{' '}
                            <span className="wb-mono">{itemDetail.compareTask.verdict}</span> · 旧{' '}
                            {itemDetail.compareTask.summary.oldPageCount} 页 / 新{' '}
                            {itemDetail.compareTask.summary.newPageCount} 页
                          </span>
                          <a
                            href={apiUrl(`/api/v1/pdf-compare/tasks/${itemDetail.compareTask.id}/report`)}
                            target="_blank"
                            rel="noreferrer"
                            className="wb-btn-ghost text-[12px]"
                          >
                            <ExternalLink className="w-3.5 h-3.5" />
                            原始引擎 JSON
                          </a>
                        </div>
                      )}
                    </div>
                  )
                )}
              </div>
            )}
          </div>
        )}

        {/* Tab 2: 异常与差异 */}
        {activeTab === 'findings' && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <input
                  className="wb-input h-9 text-[13px]"
                  value={findingPolicyFilter}
                  placeholder="按保单号筛选"
                  aria-label="按保单号筛选问题"
                  onChange={(e) => onFindingPolicyFilterChange(e.target.value)}
                />
                <select
                  className="wb-input h-9 text-[13px]"
                  aria-label="筛选问题类型"
                  value={findingTypeFilter}
                  onChange={(e) => onFindingTypeFilterChange(e.target.value)}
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
                  className="wb-input h-9 text-[13px]"
                  aria-label="筛选问题严重程度"
                  value={findingSeverityFilter}
                  onChange={(e) => onFindingSeverityFilterChange(e.target.value)}
                >
                  <option value="">全部严重度</option>
                  <option value="blocker">致命</option>
                  <option value="major">严重</option>
                  <option value="minor">轻微</option>
                </select>
              </div>
              <button
                type="button"
                className={findingReviewOnly ? 'wb-chip wb-chip-active' : 'wb-chip'}
                onClick={() => onFindingReviewOnlyChange(!findingReviewOnly)}
              >
                仅看需人工复核
              </button>
            </div>

            {failedOrInterruptedItems.length > 0 && (
              <div className="space-y-1.5">
                <div className="wb-meta font-medium text-danger">
                  执行失败 / 中断合同 ({failedOrInterruptedItems.length})
                </div>
                {failedOrInterruptedItems.map((item) => (
                  <button
                    key={`err-${item.id}`}
                    type="button"
                    className="wb-row w-full flex flex-wrap items-center gap-2 text-left bg-danger-soft"
                    onClick={() => openDiagnosisAndScroll(item.id)}
                  >
                    <span className="wb-data text-danger">{item.policyNo}</span>
                    {statusBadge(item.status)}
                    <span className="wb-meta text-danger flex-1 min-w-0">{sanitizeDisplayText(item.errorMessage) || '执行异常'}</span>
                    <span className="wb-meta text-brand-700">查看诊断</span>
                  </button>
                ))}
              </div>
            )}

            {findings.filter((f) => !isLayoutShiftFinding(f)).length === 0 ? (
              <p className="wb-meta py-8 text-center">当前筛选条件下没有字段或内容差异问题。</p>
            ) : (
              <div className="space-y-1.5 max-h-[480px] overflow-y-auto">
                {findings.filter((f) => !isLayoutShiftFinding(f)).map((finding) => {
                  const matchedItem = items.find((it) => it.id === finding.itemId);
                  const linkedRecordId = matchedItem?.verificationRecordId;
                  return (
                    <div key={finding.id} className="wb-row w-full flex flex-wrap items-start gap-2">
                      <button
                        type="button"
                        className="flex-1 min-w-[240px] flex flex-wrap items-start gap-2 text-left outline-none"
                        onClick={() => openDiagnosisAndScroll(finding.itemId, finding.id)}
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
                        {finding.basis && <span className="wb-meta w-full">{finding.basis}</span>}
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
          </div>
        )}

        {/* Tab 3: 报告与导出（标准版 / 脱敏版统一入口） */}
        {activeTab === 'reports' && (
          <div className="space-y-5">
            {/* Report Mode & Export Actions Bar */}
            <div className="wb-glass-well p-4 flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-3">
                <span className="wb-meta font-medium text-ink-900">报告版本</span>
                <GlassRadioGroup
                  ariaLabel="批量任务报告版本"
                  value={reportMode}
                  onChange={(value) => onReportModeChange(value as BatchReportMode)}
                  options={[
                    { value: 'standard', label: '标准版' },
                    { value: 'redacted', label: '脱敏版（不含数值）' },
                  ]}
                />
                {reportMode === 'redacted' && (
                  <span className="wb-badge wb-badge-brand">
                    仅展示核心字段一致结论 + 每差异页说明
                  </span>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  className="wb-btn-primary h-9 px-3.5 text-[13px]"
                  disabled={exportingLedger}
                  onClick={onDownloadBatchLedgerReport}
                >
                  {exportingLedger ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  ) : (
                    <FileText className="w-3.5 h-3.5" />
                  )}
                  {exportingLedger
                    ? '生成报告中…'
                    : reportMode === 'redacted'
                      ? '导出脱敏 HTML 台账'
                      : '导出 HTML 验收台账'}
                </button>
                <button
                  type="button"
                  className="wb-btn-secondary h-9 px-3 text-[13px]"
                  disabled={!jobReport || reportLoading}
                  onClick={onDownloadBatchReportJson}
                >
                  <Download className="w-3.5 h-3.5" />
                  下载 JSON
                </button>
                <button
                  type="button"
                  className="wb-btn-secondary h-9 px-3 text-[13px]"
                  disabled={!jobReport || reportLoading}
                  onClick={onCopyBatchReportJson}
                >
                  {reportCopied ? (
                    <Check className="w-3.5 h-3.5 text-success" />
                  ) : (
                    <Copy className="w-3.5 h-3.5" />
                  )}
                  {reportCopied ? '已复制' : '复制 JSON'}
                </button>
                <button
                  type="button"
                  className="wb-btn-ghost h-9 px-2.5 text-[13px]"
                  disabled={reportLoading}
                  onClick={onRefreshJobReport}
                >
                  {reportLoading ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  ) : (
                    <RefreshCw className="w-3.5 h-3.5" />
                  )}
                </button>
              </div>
            </div>

            {reportError && (
              <div
                role="alert"
                className="rounded-[3px] bg-danger-soft border border-danger-line px-3 py-2 text-[13px] font-medium text-danger flex items-center gap-2"
              >
                <AlertTriangle className="w-4 h-4 shrink-0" />
                <span>{reportError}</span>
              </div>
            )}

            {reportLoading && !jobReport ? (
              <p className="inline-flex items-center gap-2 wb-meta text-brand-700 py-8">
                <Loader2 className="w-4 h-4 animate-spin" />
                正在生成批量处理 JSON 报告…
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
                      onChange={(value) => onReportFilterChange(value as BatchReportFilterMode)}
                      options={[
                        { value: 'all', label: `全部保单 (${jobReport.policies.length})` },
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
                    <span className="wb-meta text-[12px]">
                      <FileJson className="w-3.5 h-3.5 inline mr-1" />
                      v{jobReport.reportVersion} · 核心字段 {jobReport.focusFields.length} 项 · 生成于{' '}
                      <span className="wb-num">{formatTime(jobReport.generatedAt)}</span>
                    </span>
                  </div>

                  <div className="wb-code">
                    <pre className="p-4 text-[13px] leading-[1.6] max-h-[440px] overflow-auto whitespace-pre">
                      {formattedBatchReportJson}
                    </pre>
                  </div>
                </div>
              )
            )}

            {attachSourceJsonEnabled && (
              <BatchEmailAttachmentSummaryCard
                attachSourceJson={attachSourceJsonEnabled}
                expectedJobId={detail.id}
                summary={attachmentSummary}
                loading={attachmentSummaryLoading}
                error={attachmentSummaryError}
                onRefresh={onRefreshAttachmentSummary}
                onSendBatchEmail={onSendBatchEmail}
                sending={batchEmailSending}
                sendNote={batchEmailNote}
                sendError={batchEmailError}
              />
            )}
          </div>
        )}

        {/* Tab 4: 执行日志 */}
        {activeTab === 'events' && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center gap-2">
              <select
                className="wb-input h-9 text-[13px]"
                aria-label="筛选日志级别"
                value={eventLevelFilter}
                onChange={(e) => onEventLevelFilterChange(e.target.value)}
              >
                <option value="">全部级别</option>
                <option value="info">info</option>
                <option value="warning">warning</option>
                <option value="error">error</option>
              </select>
              <select
                className="wb-input h-9 text-[13px]"
                aria-label="筛选日志阶段"
                value={eventStageFilter}
                onChange={(e) => onEventStageFilterChange(e.target.value)}
              >
                <option value="">全部阶段</option>
                <option value="create">创建 (create)</option>
                <option value="scan">青云扫描 (scan)</option>
                <option value="oracle">Oracle 查询 (oracle)</option>
                <option value="download">下载与校验 (download)</option>
                <option value="compare">PDF 比对 (compare)</option>
                <option value="item">合同执行 (item)</option>
                <option value="finish">汇总完成 (finish)</option>
                <option value="recover">中断恢复 (recover)</option>
              </select>
            </div>

            {events.length === 0 ? (
              <p className="wb-meta py-8 text-center">没有匹配的日志事件。</p>
            ) : (
              <div className="space-y-1.5 max-h-[480px] overflow-y-auto">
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
                            className="wb-btn-ghost h-7 px-2 text-[12px]"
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
                          <pre className="p-3 text-[12.5px] overflow-x-auto whitespace-pre-wrap break-all">
                            {display.hasTechnicalDiff
                              ? `[原始日志] ${display.raw}${hasRawDetail ? `\n\n${event.detail}` : ''}`
                              : event.detail}
                          </pre>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </section>
    </div>
  );
};

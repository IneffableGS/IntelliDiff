import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  ArrowUpRight,
  CheckCircle2,
  ChevronDown,
  Layers,
  XCircle,
} from 'lucide-react';
import {
  AnalyticsOverviewPayload,
  AnalyticsTrackSummary,
  RecordSeverityTier,
  VerificationSource,
  VerifyEngineSource,
} from '../types/contract';
import { apiJson } from '../utils/api';
import { StudioDualTrendChart } from './StudioAnalytics';

export interface LedgerInPlaceFilterPatch {
  source?: 'ALL' | VerificationSource;
  severityTier?: 'ALL' | RecordSeverityTier;
  verdict?: string;
  verifyEngine?: 'ALL' | VerifyEngineSource;
  fieldLabel?: string | null;
  resetOthers?: boolean;
}

export interface LedgerActiveFilterState {
  source: 'ALL' | VerificationSource;
  severityTier: 'ALL' | RecordSeverityTier;
  verdict: string;
  verifyEngine: 'ALL' | VerifyEngineSource;
  fieldLabel: string | null;
}

interface AcceptanceAnalyticsSectionProps {
  dedupByContract: boolean;
  days: number | null;
  refreshTrigger: number;
  expanded: boolean;
  onToggleExpanded: () => void;
  activeFilter: LedgerActiveFilterState;
  onApplyFilter: (patch: LedgerInPlaceFilterPatch) => void;
  onGoToBatchJobs?: () => void;
  onGoToLedger?: () => void;
  standalone?: boolean;
  onLoadingChange?: (loading: boolean) => void;
}

const EMPTY_TRACK: AnalyticsTrackSummary = {
  totalCount: 0,
  passCount: 0,
  passRate: 0,
  blockerCount: 0,
  majorCount: 0,
  minorCount: 0,
  pendingRetestCount: 0,
  defectItems: { blocker: 0, major: 0, minor: 0 },
  engineBreakdown: {
    aiFinalCount: 0,
    aiFinalRate: 0,
    ruleFallbackCount: 0,
    ruleFallbackRate: 0,
    localOcrCount: 0,
    localOcrRate: 0,
  },
  recentRecords: [],
};

function formatRate(total: number, rate: number): string {
  if (total <= 0) return '—';
  return `${Number.isInteger(rate) ? rate : rate.toFixed(1)}%`;
}

export const AcceptanceAnalyticsSection: React.FC<AcceptanceAnalyticsSectionProps> = ({
  dedupByContract,
  days,
  refreshTrigger,
  expanded,
  onToggleExpanded,
  activeFilter,
  onApplyFilter,
  onGoToBatchJobs,
  onGoToLedger,
  standalone = false,
  onLoadingChange,
}) => {
  const isExpanded = standalone ? true : expanded;
  const [overview, setOverview] = useState<AnalyticsOverviewPayload | null>(null);
  const [error, setError] = useState<string | null>(null);

  const fetchOverview = useCallback(async () => {
    onLoadingChange?.(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      params.set('dedup_by_contract', dedupByContract ? 'true' : 'false');
      if (days !== null && days > 0) {
        params.set('days', String(days));
      }
      const { response, data } = await apiJson<{
        data?: AnalyticsOverviewPayload;
        error?: { message?: string };
      }>(`/api/v1/analytics/overview?${params.toString()}`);
      if (!response.ok || !data?.data) {
        throw new Error(data?.error?.message || '获取验收统计概览失败');
      }
      setOverview(data.data);
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载验收统计概览失败');
    } finally {
      onLoadingChange?.(false);
    }
  }, [days, dedupByContract, onLoadingChange]);

  useEffect(() => {
    void fetchOverview();
  }, [fetchOverview, refreshTrigger]);

  const overall = overview?.overall ?? EMPTY_TRACK;
  const manualTrack = overview?.by_source?.manual ?? EMPTY_TRACK;
  const batchTrack = overview?.by_source?.batch ?? EMPTY_TRACK;
  const topDefects = overview?.top_defect_fields ?? [];
  const trends = overview?.trends ?? [];
  const batchSummary = overview?.batch_summary ?? {
    totalJobs: 0,
    completedJobs: 0,
    interruptedJobs: 0,
    cancelledJobs: 0,
    failedJobs: 0,
    runningJobs: 0,
    pairedSuccessItems: 0,
    skippedUnpairedItems: 0,
    waitingPairItems: 0,
    repairedItems: 0,
    failedItems: 0,
  };

  const scopeUnit = dedupByContract ? '份' : '次';
  const maxDefectCount = Math.max(1, ...topDefects.map((d) => d.totalCount));

  const isNoFilterActive =
    activeFilter.source === 'ALL' &&
    activeFilter.severityTier === 'ALL' &&
    activeFilter.verdict === 'ALL' &&
    activeFilter.verifyEngine === 'ALL' &&
    activeFilter.fieldLabel === null;

  const isPassActive =
    activeFilter.source === 'ALL' &&
    activeFilter.severityTier === 'PASS' &&
    activeFilter.verifyEngine === 'ALL' &&
    activeFilter.fieldLabel === null;

  const isBlockerActive =
    activeFilter.source === 'ALL' &&
    activeFilter.severityTier === 'BLOCKER' &&
    activeFilter.verifyEngine === 'ALL' &&
    activeFilter.fieldLabel === null;

  const isMajorActive =
    activeFilter.source === 'ALL' &&
    activeFilter.severityTier === 'MAJOR' &&
    activeFilter.verifyEngine === 'ALL' &&
    activeFilter.fieldLabel === null;

  const isMinorActive =
    activeFilter.source === 'ALL' &&
    activeFilter.severityTier === 'MINOR' &&
    activeFilter.verifyEngine === 'ALL' &&
    activeFilter.fieldLabel === null;

  const isPendingActive =
    activeFilter.verdict === 'PENDING_RETEST' &&
    activeFilter.severityTier === 'ALL';

  const renderTrackCard = (
    source: VerificationSource,
    title: string,
    subtitle: string,
    track: AnalyticsTrackSummary
  ) => {
    const engine = track.engineBreakdown ?? EMPTY_TRACK.engineBreakdown!;
    const hasData = track.totalCount > 0;
    const trackSelected = activeFilter.source === source;

    const buckets: Array<{
      tier: RecordSeverityTier;
      label: string;
      sublabel: string;
      count: number;
      toneCls: string;
      valueCls: string;
      dotCls: string;
    }> = [
      {
        tier: 'PASS',
        label: '验收通过',
        sublabel: '零未豁免阻断',
        count: track.passCount,
        toneCls: 'hover:border-success-line hover:bg-success-soft/45',
        valueCls: 'text-success',
        dotCls: 'bg-success',
      },
      {
        tier: 'BLOCKER',
        label: '存在差异 (严重)',
        sublabel: `${track.defectItems?.blocker ?? 0} 项致命差异`,
        count: track.blockerCount,
        toneCls: 'hover:border-danger-line hover:bg-danger-soft/45',
        valueCls: track.blockerCount > 0 ? 'text-danger' : 'text-ink-900',
        dotCls: 'bg-danger',
      },
      {
        tier: 'MAJOR',
        label: '严重缺陷',
        sublabel: `${track.defectItems?.major ?? 0} 项严重差异`,
        count: track.majorCount,
        toneCls: 'hover:border-warning-line hover:bg-warning-soft/45',
        valueCls: track.majorCount > 0 ? 'text-warning' : 'text-ink-900',
        dotCls: 'bg-warning',
      },
      {
        tier: 'MINOR',
        label: '轻微缺陷',
        sublabel: `${track.defectItems?.minor ?? 0} 项轻微/待复核`,
        count: track.minorCount,
        toneCls: 'hover:border-brand-200 hover:bg-brand-50/55',
        valueCls: 'text-ink-900',
        dotCls: 'bg-brand-600',
      },
    ];

    const engines: Array<{
      key: VerifyEngineSource;
      label: string;
      count: number;
      rate: number;
    }> = [
      {
        key: 'ai_final',
        label: 'AI 终验',
        count: engine.aiFinalCount,
        rate: engine.aiFinalRate,
      },
      {
        key: 'rule_fallback',
        label: '规则降级终验',
        count: engine.ruleFallbackCount,
        rate: engine.ruleFallbackRate,
      },
      {
        key: 'local_ocr_preview',
        label: '本地 OCR 预览',
        count: engine.localOcrCount,
        rate: engine.localOcrRate,
      },
    ];

    return (
      <section
        aria-label={title}
        className="wb-glass-card p-5 sm:p-6 flex flex-col justify-between gap-5"
      >
        <div className="space-y-4">
          {/* Track Header */}
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0 flex-1 space-y-1">
              <div className="flex items-center gap-2.5 flex-wrap">
                <h3 className="wb-subtitle text-ink-900">{title}</h3>
                <span className="wb-badge wb-num">
                  {track.totalCount} {scopeUnit}
                </span>
              </div>
              <p className="wb-meta">{subtitle}</p>
            </div>

            <button
              type="button"
              onClick={() =>
                onApplyFilter({
                  source: trackSelected && activeFilter.severityTier === 'ALL' && activeFilter.verifyEngine === 'ALL' && !activeFilter.fieldLabel ? 'ALL' : source,
                  resetOthers: true,
                })
              }
              className={`wb-btn-ghost h-8 px-3 text-[13px] inline-flex items-center gap-1 shrink-0 ${
                trackSelected ? 'text-brand-700 font-semibold' : 'text-brand-700'
              }`}
              title={standalone ? `下钻至验收台账查看${title}记录` : `在下方台账中筛选${title}记录`}
            >
              <span>{standalone ? '下钻查看明细' : trackSelected ? '已筛选此轨道' : '筛选此轨道'}</span>
              <ArrowUpRight className="w-3.5 h-3.5" />
            </button>
          </div>

          {/* Pass Rate Progress Strip */}
          <div className="wb-glass-well p-3.5 space-y-2.5">
            <div className="flex items-baseline justify-between gap-2">
              <span className="wb-meta font-medium text-ink-700">轨道验收通过率</span>
              <div className="flex items-baseline gap-2.5">
                <span className="wb-meta wb-num">
                  通过 {track.passCount} / {track.totalCount} {scopeUnit}
                </span>
                <span
                  className={`wb-data text-[17px] font-semibold ${
                    !hasData
                      ? 'text-ink-500'
                      : track.passRate >= 90
                        ? 'text-success'
                        : track.blockerCount > 0
                          ? 'text-danger'
                          : 'text-brand-700'
                  }`}
                >
                  {formatRate(track.totalCount, track.passRate)}
                </span>
              </div>
            </div>
            <div className="h-2 w-full overflow-hidden rounded-[2px] bg-surface-3/90">
              <div
                className="wb-bar-fill h-full rounded-[2px]"
                style={{
                  width:
                    hasData && track.passRate > 0
                      ? `${Math.min(100, track.passRate)}%`
                      : '0%',
                  background:
                    track.passRate >= 90
                      ? 'linear-gradient(90deg, var(--color-success), color-mix(in srgb, var(--color-success) 72%, #ffffff))'
                      : 'linear-gradient(90deg, var(--color-brand-600), var(--color-brand-400))',
                }}
              />
            </div>
          </div>

          {/* 4-Cell Clickable Conclusion & Severity Distribution */}
          <div className="wb-hairline-grid grid-cols-2">
            {buckets.map((b) => {
              const active =
                activeFilter.source === source && activeFilter.severityTier === b.tier;
              return (
                <button
                  key={b.tier}
                  type="button"
                  onClick={() =>
                    onApplyFilter(
                      active
                        ? { resetOthers: true }
                        : { source, severityTier: b.tier, resetOthers: true }
                    )
                  }
                  aria-label={`${title} - ${b.label} ${b.count} ${scopeUnit}`}
                  className={`group text-left wb-hairline-cell px-3.5 py-3 transition-all duration-150 outline-none focus-visible:shadow-[var(--wb-focus)] ${
                    active
                      ? 'bg-brand-50/58 ring-1 ring-inset ring-brand-600/60'
                      : `${b.toneCls}`
                  }`}
                >
                  <div className="flex items-center justify-between gap-1.5">
                    <span className="wb-meta text-[13px] font-medium text-ink-700">
                      {b.label}
                    </span>
                    <ArrowUpRight className="w-3.5 h-3.5 text-ink-400 opacity-70 group-hover:text-brand-600 group-hover:translate-x-0.5 group-hover:-translate-y-0.5 transition-transform" />
                  </div>
                  <div className="mt-1.5 flex items-baseline justify-between gap-2">
                    <span className={`wb-kpi-value text-[22px] ${b.valueCls}`}>
                      {b.count}
                      <span className="wb-meta font-normal ml-1">{scopeUnit}</span>
                    </span>
                    <span className="wb-meta text-[12px] truncate">{b.sublabel}</span>
                  </div>
                </button>
              );
            })}
          </div>
        </div>

        {/* Verify Engine Breakdown */}
        <div className="space-y-2 pt-3 border-t border-border-subtle/75">
          <div className="flex items-center justify-between text-[13px] text-ink-600">
            <span className="font-medium">终验引擎构成（点击就地过滤）</span>
            <span className="wb-meta wb-num text-[13px]">
              AI 占比 {formatRate(track.totalCount, engine.aiFinalRate)}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {engines.map((eng) => {
              const active =
                activeFilter.source === source && activeFilter.verifyEngine === eng.key;
              return (
                <button
                  key={eng.key}
                  type="button"
                  onClick={() =>
                    onApplyFilter(
                      active
                        ? { resetOthers: true }
                        : { source, verifyEngine: eng.key, resetOthers: true }
                    )
                  }
                  className={`wb-chip wb-num text-[12.5px] h-8 px-3 ${
                    active
                      ? 'wb-chip-active'
                      : eng.count > 0
                        ? 'text-ink-900'
                        : 'text-ink-500'
                  }`}
                  title={`筛选 ${title} · ${eng.label}`}
                >
                  <span>{eng.label}</span>
                  <span className="font-semibold">{eng.count}</span>
                  <span className="text-ink-500">
                    ({hasData ? `${eng.rate}%` : '0%'})
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      </section>
    );
  };

  return (
    <div className="space-y-4 sm:space-y-5">
      {error && (
        <div
          role="alert"
          className="px-4 py-3 rounded-[3px] bg-danger-soft border border-danger-line text-[13.5px] text-danger flex items-center gap-2.5"
        >
          <AlertTriangle className="w-4 h-4 text-danger shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Layer 1A: 4 Gatekeeper KPI Strip (Single-Layer Cut-Glass Panel with 1px Hairline Dividers) */}
      <div className="glass-panel">
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 divide-y sm:divide-y-0 sm:divide-x divide-border-strong/75 sm:max-lg:[&>*:nth-child(n+3)]:border-t sm:max-lg:[&>*:nth-child(n+3)]:border-border-strong/75">
          <button
            type="button"
            onClick={() => onApplyFilter({ resetOthers: true })}
            className={`wb-kpi-cell p-5 sm:p-6 text-left flex flex-col justify-between gap-3 group outline-none hover:bg-surface-0/30 focus-visible:shadow-[var(--wb-focus)] ${
              isNoFilterActive ? 'is-active' : ''
            }`}
            title="显示当前口径下的全部记录"
          >
            <div className="flex items-center justify-between gap-2 w-full">
              <span className="wb-meta font-medium text-ink-700">
                {dedupByContract ? '已验证总文档' : '总验证流水'}
              </span>
              <span className="wb-badge wb-badge-brand wb-num">
                {isNoFilterActive ? '全部显示' : '查看全部'}
              </span>
            </div>
            <div className="wb-kpi-value">
              {overall.totalCount}
              <span className="wb-meta font-normal ml-1.5">{scopeUnit}</span>
            </div>
            <div className="wb-meta wb-num text-[13px] flex items-center gap-2">
              <span>手工 {manualTrack.totalCount}</span>
              <span className="text-ink-400">·</span>
              <span>批量 {batchTrack.totalCount}</span>
            </div>
          </button>

          <button
            type="button"
            onClick={() =>
              onApplyFilter(
                isPassActive ? { resetOthers: true } : { severityTier: 'PASS', resetOthers: true }
              )
            }
            className={`wb-kpi-cell p-5 sm:p-6 text-left flex flex-col justify-between gap-3 group outline-none hover:bg-surface-0/30 focus-visible:shadow-[var(--wb-focus)] ${
              isPassActive ? 'is-active' : ''
            }`}
            title="点击筛选验收通过文档"
          >
            <div className="flex items-center justify-between gap-2 w-full">
              <span className="wb-meta font-medium text-ink-700">综合验收通过率</span>
              <span className="wb-badge wb-badge-success wb-num inline-flex items-center gap-1">
                <CheckCircle2 className="w-3.5 h-3.5" />
                <span>通过 {overall.passCount}</span>
              </span>
            </div>
            <div className="wb-kpi-value text-success">
              {formatRate(overall.totalCount, overall.passRate)}
            </div>
            <div className="wb-meta wb-num text-[13px] flex items-center gap-2">
              <span>手工 {formatRate(manualTrack.totalCount, manualTrack.passRate)}</span>
              <span className="text-ink-400">·</span>
              <span>批量 {formatRate(batchTrack.totalCount, batchTrack.passRate)}</span>
            </div>
          </button>

          <button
            type="button"
            onClick={() =>
              onApplyFilter(
                isBlockerActive
                  ? { resetOthers: true }
                  : { severityTier: 'BLOCKER', resetOthers: true }
              )
            }
            className={`wb-kpi-cell p-5 sm:p-6 text-left flex flex-col justify-between gap-3 group outline-none hover:bg-surface-0/30 focus-visible:shadow-[var(--wb-focus)] ${
              isBlockerActive ? 'is-active' : ''
            }`}
            title="点击筛选存在严重差异（不一致）文档"
          >
            <div className="flex items-center justify-between gap-2 w-full">
              <span className="wb-meta font-medium text-ink-700">存在差异 (严重)</span>
              <span className="wb-badge wb-badge-danger wb-num inline-flex items-center gap-1">
                <XCircle className="w-3.5 h-3.5" />
                <span>{overall.defectItems?.blocker ?? 0} 项阻断</span>
              </span>
            </div>
            <div className="wb-kpi-value text-danger">
              {overall.blockerCount}
              <span className="wb-meta font-normal ml-1.5">{scopeUnit}</span>
            </div>
            <div className="wb-meta wb-num text-[13px] flex items-center gap-2">
              <span>手工 {manualTrack.blockerCount}</span>
              <span className="text-ink-400">·</span>
              <span>批量 {batchTrack.blockerCount}</span>
            </div>
          </button>

          <div
            className={`wb-kpi-cell p-5 sm:p-6 flex flex-col justify-between gap-3 ${
              isMajorActive || isMinorActive || isPendingActive ? 'is-active' : ''
            }`}
          >
            <div className="flex items-center justify-between gap-2 w-full">
              <span className="wb-meta font-medium text-ink-700">严重 / 轻微缺陷</span>
              <button
                type="button"
                onClick={() =>
                  onApplyFilter(
                    isPendingActive
                      ? { resetOthers: true }
                      : { verdict: 'PENDING_RETEST', resetOthers: true }
                  )
                }
                className={`wb-badge wb-badge-warning wb-num cursor-pointer transition-opacity hover:opacity-85 ${
                  isPendingActive ? 'ring-1 ring-warning/60' : ''
                }`}
                title="点击筛选待复测文档"
              >
                待复测 {overall.pendingRetestCount}
              </button>
            </div>
            <div className="grid grid-cols-2 divide-x divide-border-strong/75 pt-0.5">
              <button
                type="button"
                onClick={() =>
                  onApplyFilter(
                    isMajorActive
                      ? { resetOthers: true }
                      : { severityTier: 'MAJOR', resetOthers: true }
                  )
                }
                className={`text-left pr-3 py-1 transition-colors outline-none focus-visible:shadow-[var(--wb-focus)] ${
                  isMajorActive ? 'text-brand-700' : 'hover:text-brand-700'
                }`}
                title="点击筛选严重缺陷文档"
              >
                <span className="wb-meta block text-[12px]">严重</span>
                <span className="wb-kpi-value text-[22px] text-warning block mt-0.5">
                  {overall.majorCount}
                  <span className="wb-meta font-normal ml-1">{scopeUnit}</span>
                </span>
              </button>
              <button
                type="button"
                onClick={() =>
                  onApplyFilter(
                    isMinorActive
                      ? { resetOthers: true }
                      : { severityTier: 'MINOR', resetOthers: true }
                  )
                }
                className={`text-left pl-3 py-1 transition-colors outline-none focus-visible:shadow-[var(--wb-focus)] ${
                  isMinorActive ? 'text-brand-700' : 'hover:text-brand-700'
                }`}
                title="点击筛选轻微缺陷文档"
              >
                <span className="wb-meta block text-[12px]">轻微</span>
                <span className="wb-kpi-value text-[22px] text-ink-900 block mt-0.5">
                  {overall.minorCount}
                  <span className="wb-meta font-normal ml-1">{scopeUnit}</span>
                </span>
              </button>
            </div>
            <div className="wb-meta wb-num text-[13px] flex items-center gap-2">
              <span>严重差异 {overall.defectItems?.major ?? 0}</span>
              <span className="text-ink-400">·</span>
              <span>轻微 {overall.defectItems?.minor ?? 0}</span>
            </div>
          </div>
        </div>
      </div>

      {/* Layer 1B: Compact Dual-Track Health Summary Bar + Deep Analytics Toggle */}
      <div
        aria-label="双轨验收健康摘要"
        className="glass-panel px-4 sm:px-6 py-4 flex flex-col lg:flex-row lg:items-center justify-between gap-4"
      >
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5 flex-1 min-w-0">
          {/* Manual Track Compact Strip */}
          <button
            type="button"
            onClick={() =>
              onApplyFilter(
                activeFilter.source === 'MANUAL' && activeFilter.severityTier === 'ALL'
                  ? { resetOthers: true }
                  : { source: 'MANUAL', resetOthers: true }
              )
            }
            className={`text-left rounded-[3px] px-3.5 py-2.5 transition-colors backdrop-blur-sm outline-none focus-visible:shadow-[var(--wb-focus)] ${
              activeFilter.source === 'MANUAL'
                ? 'bg-brand-50/52 ring-1 ring-brand-600/35'
                : 'bg-surface-0/32 hover:bg-surface-0/48'
            }`}
            title="点击仅看手工核验轨道记录"
          >
            <div className="flex items-center justify-between gap-2 text-[13px]">
              <span className="inline-flex items-center gap-2 font-medium text-ink-900">
                <span>手工核验轨道</span>
                <span className="wb-meta wb-num text-[12.5px]">
                  {manualTrack.passCount}/{manualTrack.totalCount} {scopeUnit}
                </span>
              </span>
              <span className="inline-flex items-center gap-2 wb-num">
                {manualTrack.blockerCount > 0 && (
                  <span className="text-danger font-medium">
                    致命 {manualTrack.blockerCount}
                  </span>
                )}
                <strong
                  className={
                    manualTrack.totalCount <= 0
                      ? 'text-ink-500'
                      : manualTrack.passRate >= 90
                        ? 'text-success'
                        : 'text-brand-700'
                  }
                >
                  {formatRate(manualTrack.totalCount, manualTrack.passRate)}
                </strong>
              </span>
            </div>
            <div className="mt-2 h-2 w-full overflow-hidden rounded-[2px] bg-surface-3/90">
              <div
                className="wb-bar-fill h-full rounded-[2px]"
                style={{
                  width:
                    manualTrack.totalCount > 0 && manualTrack.passRate > 0
                      ? `${Math.min(100, manualTrack.passRate)}%`
                      : '0%',
                  background:
                    manualTrack.passRate >= 90
                      ? 'var(--color-success)'
                      : 'var(--color-brand-600)',
                }}
              />
            </div>
          </button>

          {/* Batch object-storage track compact strip */}
          <button
            type="button"
            onClick={() =>
              onApplyFilter(
                activeFilter.source === 'BATCH_S3' && activeFilter.severityTier === 'ALL'
                  ? { resetOthers: true }
                  : { source: 'BATCH_S3', resetOthers: true }
              )
            }
            className={`text-left rounded-[3px] px-3.5 py-2.5 transition-colors backdrop-blur-sm outline-none focus-visible:shadow-[var(--wb-focus)] ${
              activeFilter.source === 'BATCH_S3'
                ? 'bg-brand-50/52 ring-1 ring-brand-600/35'
                : 'bg-surface-0/32 hover:bg-surface-0/48'
            }`}
            title="点击仅看批量核验轨道记录"
          >
            <div className="flex items-center justify-between gap-2 text-[13px]">
              <span className="inline-flex items-center gap-2 font-medium text-ink-900">
                <span>批量核验轨道</span>
                <span className="wb-meta wb-num text-[12.5px]">
                  {batchTrack.passCount}/{batchTrack.totalCount} {scopeUnit}
                </span>
              </span>
              <span className="inline-flex items-center gap-2 wb-num">
                {batchSummary.waitingPairItems > 0 && (
                  <span className="text-warning font-medium">
                    待配对 {batchSummary.waitingPairItems}
                  </span>
                )}
                {batchTrack.blockerCount > 0 && (
                  <span className="text-danger font-medium">
                    致命 {batchTrack.blockerCount}
                  </span>
                )}
                <strong
                  className={
                    batchTrack.totalCount <= 0
                      ? 'text-ink-500'
                      : batchTrack.passRate >= 90
                        ? 'text-success'
                        : 'text-brand-700'
                  }
                >
                  {formatRate(batchTrack.totalCount, batchTrack.passRate)}
                </strong>
              </span>
            </div>
            <div className="mt-2 h-2 w-full overflow-hidden rounded-[2px] bg-surface-3/90">
              <div
                className="wb-bar-fill h-full rounded-[2px]"
                style={{
                  width:
                    batchTrack.totalCount > 0 && batchTrack.passRate > 0
                      ? `${Math.min(100, batchTrack.passRate)}%`
                      : '0%',
                  background:
                    batchTrack.passRate >= 90
                      ? 'var(--color-success)'
                      : 'var(--color-brand-600)',
                }}
              />
            </div>
          </button>
        </div>

        <div className="flex flex-wrap items-center justify-end gap-2.5 shrink-0 pt-2 lg:pt-0 border-t lg:border-t-0 lg:border-l border-border-subtle/75 lg:pl-4">
          {onGoToLedger && standalone && (
            <button
              type="button"
              onClick={onGoToLedger}
              className="wb-btn-secondary"
            >
              <span>前往验收台账</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          )}
          {onGoToBatchJobs && (
            <button
              type="button"
              onClick={onGoToBatchJobs}
              className="wb-btn-secondary"
            >
              <span>前往批量任务</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          )}
          {!standalone && (
            <button
              type="button"
              onClick={onToggleExpanded}
              aria-expanded={isExpanded}
              aria-controls="ledger-deep-analytics-panel"
              className={`wb-btn-secondary ${isExpanded ? 'is-active' : ''}`}
            >
              <span>{isExpanded ? '收起深度分析' : '展开深度分析'}</span>
              <ChevronDown
                className={`w-4 h-4 transition-transform duration-200 ${
                  isExpanded ? 'rotate-180' : ''
                }`}
              />
            </button>
          )}
        </div>
      </div>

      {/* Layer 2: Smooth CSS Grid Collapsible Deep Analytics Area */}
      <div
        id="ledger-deep-analytics-panel"
        aria-label="深度质量分析区"
        aria-hidden={!isExpanded}
        className={`wb-collapse-panel ${isExpanded ? 'is-open' : ''}`}
      >
        <div className="wb-collapse-inner space-y-5 pt-1">
          {/* Row A: Left Manual Track vs Right Batch object-storage Track */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-5 items-stretch">
            {renderTrackCard(
              'MANUAL',
              '手工核验轨道',
              '工作台双屏比对确认后人工归档记录',
              manualTrack
            )}
            {renderTrackCard(
              'BATCH_S3',
              '批量核验轨道',
              '服务端定时或手动批量任务自动配对归档记录',
              batchTrack
            )}
          </div>

          {/* Row B: Top 8 Defect Fields (Left) + Daily Trends & Batch Job Summary (Right) */}
          <div className="grid grid-cols-1 lg:grid-cols-[1.15fr_1fr] gap-5 items-stretch">
            {/* Top 8 Defect Fields Ranking */}
            <section
              aria-label="高频缺陷字段排行 Top 8"
              className="wb-glass-card p-5 sm:p-6 flex flex-col justify-between gap-4"
            >
              <div className="flex flex-wrap items-start justify-between gap-2.5">
                <div>
                  <h3 className="wb-card-title text-ink-900">
                    高频缺陷字段排行（Top 8 · 分轨分布）
                  </h3>
                  <p className="wb-meta mt-1">
                    统计未豁免差异命中频次最高的 8 个字段；点击字段或轨道计数就地筛选下方台账。
                  </p>
                </div>
                <div className="flex items-center gap-3.5 text-[13px] text-ink-600">
                  <span className="inline-flex items-center gap-1.5">
                    <span className="size-2.5 rounded-[3px] bg-brand-600" />
                    <span>手工轨道</span>
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <span className="size-2.5 rounded-[3px] bg-warning" />
                    <span>批量核验</span>
                  </span>
                </div>
              </div>

              {topDefects.length === 0 ? (
                <div className="flex-1 min-h-[200px] flex flex-col items-center justify-center rounded-[3px] border border-dashed border-border-strong bg-surface-1/55 px-5 py-9 text-center gap-2">
                  <Layers className="w-5 h-5 text-ink-400" />
                  <span className="wb-meta font-medium text-ink-700">
                    当前统计范围暂无未豁免缺陷字段记录（0 项）
                  </span>
                  <span className="wb-meta text-[13px]">
                    当归档记录检出核心字段或版式差异后，此处自动生成手工与批量分轨排行。
                  </span>
                </div>
              ) : (
                <div className="space-y-3">
                  {topDefects.map((item, idx) => {
                    const manualWidth = Math.round((item.manualCount / maxDefectCount) * 100);
                    const batchWidth = Math.round((item.batchCount / maxDefectCount) * 100);
                    const fieldActive = activeFilter.fieldLabel === item.fieldLabel;
                    return (
                      <div
                        key={item.fieldLabel}
                        className={`rounded-[3px] border px-3.5 py-3 space-y-2 transition-colors backdrop-blur-sm ${
                          fieldActive
                            ? 'border-brand-600 bg-brand-50/50'
                            : 'border-border-subtle/80 bg-surface-0/32'
                        }`}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <button
                            type="button"
                            onClick={() =>
                              onApplyFilter(
                                fieldActive && activeFilter.source === 'ALL'
                                  ? { resetOthers: true }
                                  : { fieldLabel: item.fieldLabel, resetOthers: true }
                              )
                            }
                            className="group inline-flex items-center gap-2 text-left outline-none focus-visible:shadow-[var(--wb-focus)] rounded"
                            title={`点击筛选命中字段「${item.fieldLabel}」的文档`}
                          >
                            <span className="wb-eyebrow text-ink-400">
                              {String(idx + 1).padStart(2, '0')}
                            </span>
                            <span className="text-[14px] font-semibold text-ink-900 group-hover:text-brand-600 transition-colors">
                              {item.fieldLabel}
                            </span>
                            {item.fieldKey && item.fieldKey !== item.fieldLabel && (
                              <span className="wb-mono text-[12px] text-ink-500">
                                {item.fieldKey}
                              </span>
                            )}
                            <span
                              className={`wb-badge ${
                                item.severity === 'blocker'
                                  ? 'wb-badge-danger'
                                  : item.severity === 'major'
                                    ? 'wb-badge-warning'
                                    : ''
                              }`}
                            >
                              {item.severity === 'blocker'
                                ? '致命'
                                : item.severity === 'major'
                                  ? '严重'
                                  : '轻微'}
                            </span>
                          </button>

                          <div className="flex items-center gap-1.5">
                            <button
                              type="button"
                              onClick={() =>
                                onApplyFilter({
                                  source: 'MANUAL',
                                  fieldLabel: item.fieldLabel,
                                  resetOthers: true,
                                })
                              }
                              className={`wb-chip wb-num h-7 px-2.5 text-[12px] ${
                                fieldActive && activeFilter.source === 'MANUAL'
                                  ? 'wb-chip-active'
                                  : ''
                              }`}
                              title={`筛选手工轨道中的「${item.fieldLabel}」缺陷`}
                            >
                              <span>手工</span>
                              <strong className="text-brand-700">{item.manualCount}</strong>
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                onApplyFilter({
                                  source: 'BATCH_S3',
                                  fieldLabel: item.fieldLabel,
                                  resetOthers: true,
                                })
                              }
                              className={`wb-chip wb-num h-7 px-2.5 text-[12px] ${
                                fieldActive && activeFilter.source === 'BATCH_S3'
                                  ? 'wb-chip-active'
                                  : ''
                              }`}
                              title={`筛选批量核验轨道中的「${item.fieldLabel}」缺陷`}
                            >
                              <span>批量</span>
                              <strong className="text-warning">{item.batchCount}</strong>
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                onApplyFilter({
                                  fieldLabel: item.fieldLabel,
                                  resetOthers: true,
                                })
                              }
                              className="wb-badge wb-badge-brand wb-num cursor-pointer"
                              title={`筛选全部「${item.fieldLabel}」缺陷`}
                            >
                              共 {item.totalCount} {scopeUnit}
                            </button>
                          </div>
                        </div>

                        <div className="h-2 w-full overflow-hidden rounded-[2px] bg-surface-3/90 flex">
                          {item.manualCount > 0 && (
                            <div
                              className="h-full bg-brand-600 transition-all duration-300"
                              style={{ width: `${Math.max(4, manualWidth)}%` }}
                            />
                          )}
                          {item.batchCount > 0 && (
                            <div
                              className="h-full bg-warning transition-all duration-300"
                              style={{ width: `${Math.max(4, batchWidth)}%` }}
                            />
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>

            {/* Right Column: Daily Trends (pure acceptance quality metrics; batch run ops live in 批量任务) */}
            <div className="flex flex-col justify-between gap-4">
              <div className="space-y-3 flex-1 flex flex-col justify-between">
                <StudioDualTrendChart
                  title="每日手工 vs 批量验收通过率趋势 (%)"
                  subtitle="按日期对比双轨道每日通过率变化，底部标注每日新增致命阻断文档数"
                  primaryLabel="手工通过率%"
                  primaryValues={trends.map((t) => t.manualPassRate)}
                  primaryTone="brand"
                  secondaryLabel="批量通过率%"
                  secondaryValues={trends.map((t) => t.batchPassRate)}
                  secondaryTone="success"
                  labels={trends.map((t) => t.date)}
                  emptyText="当前时间范围暂无按日验收趋势数据（0 条记录）。"
                />
                {trends.length > 0 && (
                  <div className="wb-glass-well px-4 py-3 flex flex-wrap items-center justify-between gap-2 text-[13px]">
                    <span className="wb-meta font-medium text-ink-700">
                      每日新增致命缺陷分布：
                    </span>
                    <div className="flex flex-wrap items-center gap-1.5">
                      {trends.slice(-6).map((pt) => (
                        <button
                          key={pt.date}
                          type="button"
                          onClick={() =>
                            onApplyFilter({
                              severityTier: 'BLOCKER',
                              resetOthers: true,
                            })
                          }
                          className={`wb-chip wb-num h-7 px-2.5 text-[12px] ${
                            pt.newBlockerCount > 0
                              ? 'text-danger font-semibold'
                              : 'text-ink-500'
                          }`}
                          title={`${pt.date}：手工 ${pt.manualPass}/${pt.manualTotal} (${pt.manualPassRate}%)，批量 ${pt.batchPass}/${pt.batchTotal} (${pt.batchPassRate}%)，新增致命 ${pt.newBlockerCount}`}
                        >
                          <span>{pt.date.slice(5)}</span>
                          <span>致命 {pt.newBlockerCount}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </div>

              {onGoToBatchJobs && (
                <div className="wb-glass-well px-4 py-3 flex flex-wrap items-center justify-between gap-2.5">
                  <div className="wb-meta text-[13px] text-ink-700 flex flex-wrap items-center gap-x-2 gap-y-1">
                    <span>跑批调度、失败重试与缺单配对状态请前往「批量任务」查看</span>
                    {batchSummary.waitingPairItems > 0 && (
                      <span className="wb-badge wb-badge-warning wb-num">
                        待配对 {batchSummary.waitingPairItems} 份
                      </span>
                    )}
                    {batchSummary.interruptedJobs > 0 && (
                      <span className="wb-badge wb-badge-warning wb-num">
                        待续跑 {batchSummary.interruptedJobs} 批
                      </span>
                    )}
                    {(batchSummary.cancelledJobs ?? 0) > 0 && (
                      <span className="wb-badge wb-num">
                        已取消 {batchSummary.cancelledJobs} 批
                      </span>
                    )}
                  </div>
                  <button
                    type="button"
                    onClick={onGoToBatchJobs}
                    className="wb-btn-secondary h-8 px-3 text-[13px]"
                  >
                    <span>前往批量任务</span>
                    <ArrowRight className="w-3.5 h-3.5" />
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

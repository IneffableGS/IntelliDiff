import React, { useMemo, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Cpu,
  RefreshCw,
  ShieldCheck,
  UserCheck,
  XCircle,
} from 'lucide-react';
import {
  AiInvocationRecord,
  AiObservability,
  AiTimelineEvent,
  PdfCompareTask,
  StageTimingsMs,
} from '../types/pdfCompare';
import { GlassRadioGroup } from './GlassRadioGroup';

type ObsTab = 'overview' | 'calls' | 'timeline';

export interface AiObservabilityPanelProps {
  engineTask: PdfCompareTask | null;
  liveInvocations: AiInvocationRecord[];
  liveTimelineEvents: AiTimelineEvent[];
  modelPlatformConfigured: boolean;
  modelPlatformModel: string;
  localOcrPagesCount: number;
  onRefreshInvocations?: () => void;
  refreshing?: boolean;
  defaultExpanded?: boolean;
}

const STATUS_META: Record<
  string,
  { label: string; badgeClass: string; icon: React.ReactNode }
> = {
  succeeded: {
    label: '调用成功',
    badgeClass: 'wb-badge-success',
    icon: <CheckCircle2 className="w-3.5 h-3.5 text-success" />,
  },
  failed: {
    label: '调用失败',
    badgeClass: 'wb-badge-danger',
    icon: <XCircle className="w-3.5 h-3.5 text-danger" />,
  },
  degraded_error: {
    label: '调用异常 · 已降级',
    badgeClass: 'wb-badge-danger',
    icon: <XCircle className="w-3.5 h-3.5 text-danger" />,
  },
  timeout: {
    label: '请求超时',
    badgeClass: 'wb-badge-danger',
    icon: <Clock className="w-3.5 h-3.5 text-danger" />,
  },
  degraded_timeout: {
    label: '请求超时 · 已降级',
    badgeClass: 'wb-badge-danger',
    icon: <Clock className="w-3.5 h-3.5 text-danger" />,
  },
  degraded_unconfigured: {
    label: '未配置凭证 · 已降级',
    badgeClass: 'wb-badge-warning',
    icon: <AlertTriangle className="w-3.5 h-3.5 text-warning" />,
  },
  skipped: {
    label: '已跳过（未触发）',
    badgeClass: 'wb-badge-neutral',
    icon: <Activity className="w-3.5 h-3.5 text-ink-500" />,
  },
};

const ROLE_META: Record<
  string,
  { label: string; badgeClass: string; icon: React.ReactNode }
> = {
  deterministic_engine: {
    label: '确定性规则引擎',
    badgeClass: 'wb-badge-brand',
    icon: <Cpu className="w-3.5 h-3.5 text-brand-700" />,
  },
  traditional_ocr: {
    label: '传统 OCR 识别',
    badgeClass: 'wb-badge-neutral',
    icon: <Activity className="w-3.5 h-3.5 text-ink-700" />,
  },
  ai_suggestion: {
    label: 'AI 基座建议',
    badgeClass: 'wb-badge-brand',
    icon: <CheckCircle2 className="w-3.5 h-3.5 text-brand-700" />,
  },
  ai_lifecycle: {
    label: 'AI 调用链路',
    badgeClass: 'wb-badge-warning',
    icon: <AlertTriangle className="w-3.5 h-3.5 text-warning" />,
  },
  system_verdict: {
    label: '系统最终裁决',
    badgeClass: 'wb-badge-success',
    icon: <ShieldCheck className="w-3.5 h-3.5 text-success" />,
  },
  manual_confirmation: {
    label: '人工复核确认',
    badgeClass: 'wb-badge-brand',
    icon: <UserCheck className="w-3.5 h-3.5 text-brand-700" />,
  },
};

const STAGE_TIMING_LABELS: Array<{ key: keyof StageTimingsMs; label: string }> = [
  { key: 'extractMs', label: 'PDF 解析提取' },
  { key: 'ocrQrMs', label: 'OCR / 二维码' },
  { key: 'matchMs', label: '页面对齐匹配' },
  { key: 'structuralDiffMs', label: '文本/表格/图形比对' },
  { key: 'visualMs', label: '视觉残差核验' },
  { key: 'evidenceFusionMs', label: '证据融合与溯源' },
  { key: 'policyMs', label: '策略与最终裁决' },
  { key: 'llmAssistMs', label: 'AI 辅助分析' },
  { key: 'totalMs', label: '总耗时' },
];

function formatTime(iso: string | undefined): string {
  if (!iso) return '—';
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  return dt.toLocaleTimeString('zh-CN', { hour12: false });
}

function formatMs(ms: number | undefined | null): string {
  if (typeof ms !== 'number' || Number.isNaN(ms)) return '—';
  if (ms >= 1000) return `${(ms / 1000).toFixed(2)} s (${Math.round(ms)} ms)`;
  return `${Math.round(ms)} ms`;
}

function renderAdoptionBadge(adopted: boolean | null | undefined, status?: string): React.ReactNode {
  if (adopted === true) {
    return <span className="wb-badge wb-badge-success">已采纳</span>;
  }
  if (adopted === false) {
    return (
      <span className="wb-badge wb-badge-danger">
        {status === 'degraded_unconfigured' || status === 'skipped'
          ? '未采纳（降级/未执行）'
          : '未采纳 / 已驳回'}
      </span>
    );
  }
  return <span className="wb-badge wb-badge-neutral">只读参考（不覆盖主裁决）</span>;
}

export const AiObservabilityPanel: React.FC<AiObservabilityPanelProps> = ({
  engineTask,
  liveInvocations,
  liveTimelineEvents,
  modelPlatformConfigured,
  modelPlatformModel,
  localOcrPagesCount,
  onRefreshInvocations,
  refreshing = false,
  defaultExpanded = false,
}) => {
  const [panelExpanded, setPanelExpanded] = useState(defaultExpanded);
  const [activeTab, setActiveTab] = useState<ObsTab>('overview');
  const [expandedCalls, setExpandedCalls] = useState<Record<string, boolean>>({});

  const mergedObs = useMemo((): AiObservability => {
    const base = engineTask?.aiObservability;

    // Merge backend task calls + live endpoint invocations deduplicated by traceId
    const callMap = new Map<string, AiInvocationRecord>();
    for (const c of base?.calls || []) {
      callMap.set(c.traceId || `base-${callMap.size}`, c);
    }
    for (const c of liveInvocations) {
      const key = c.traceId || `live-${callMap.size}`;
      if (!callMap.has(key)) {
        callMap.set(key, c);
      }
    }
    const calls = Array.from(callMap.values());

    // Merge timeline events deduplicated by id
    const tlMap = new Map<string, AiTimelineEvent>();
    for (const ev of base?.timeline || []) {
      tlMap.set(ev.id, ev);
    }
    for (const ev of liveTimelineEvents) {
      if (!tlMap.has(ev.id)) {
        tlMap.set(ev.id, ev);
      }
    }
    // Include client-side manual review confirmations if not already present in backend timeline
    for (const [diffId, rev] of Object.entries(engineTask?.reviews || {})) {
      const tlId = `tl-manual-${diffId}`;
      if (!tlMap.has(tlId)) {
        tlMap.set(tlId, {
          id: tlId,
          timestamp: rev.updatedAt || new Date().toISOString(),
          stage: 'manual_review',
          stageLabel: '人工复核确认',
          role: 'manual_confirmation',
          engine: 'human_reviewer',
          verdict: rev.status,
          summary: `人工将差异 ${diffId} 标记为 ${rev.status}${rev.note ? `（备注：${rev.note}）` : ''}`,
          adopted: true,
          adoptionReason: '人工复核结论已写入台账与审核记录',
        });
      }
    }
    const timeline = Array.from(tlMap.values());

    const executedCalls = calls.filter((c) =>
      (c.requestAttempts ?? (c.httpStatus != null ? 1 : 0)) > 0
    );
    const succeededCalls = calls.filter((c) => c.status === 'succeeded');
    const failedCalls = calls.filter((c) =>
      ['failed', 'timeout', 'degraded_error', 'degraded_timeout'].includes(c.status)
    );
    const totalElapsedMs = Math.round(
      calls
        .filter((c) => (c.requestAttempts ?? (c.httpStatus != null ? 1 : 0)) > 0 || ['failed', 'timeout'].includes(c.status))
        .reduce((acc, c) => acc + (Number(c.elapsedMs) || 0), 0) * 100
    ) / 100;

    // Aggregate real token usage without fabricating any counts
    const supportedTokens = executedCalls
      .map((c) => c.tokenUsage)
      .filter((t): t is NonNullable<typeof t> => Boolean(t && t.supported));

    const tokenSummary =
      supportedTokens.length > 0
        ? {
            supported: true,
            promptTokens: supportedTokens.reduce((a, t) => a + (t.promptTokens || 0), 0),
            completionTokens: supportedTokens.reduce((a, t) => a + (t.completionTokens || 0), 0),
            totalTokens: supportedTokens.reduce((a, t) => a + (t.totalTokens || 0), 0),
            note: '',
          }
        : base?.tokenSummary ?? {
            supported: false,
            promptTokens: null,
            completionTokens: null,
            totalTokens: null,
            note:
              executedCalls.length === 0
                ? '本次比对未发起远程 AI 模型请求'
                : '当前 AI 基座响应未返回 Token 统计字段',
          };

    const baseEngines = base?.processingEngines;
    const traditionalOcrPages = Math.max(
      baseEngines?.traditionalOcrPages ?? 0,
      localOcrPagesCount
    );
    const traditionalOcrUsed =
      Boolean(baseEngines?.traditionalOcrUsed) || localOcrPagesCount > 0;
    const traditionalOcrEngine = baseEngines?.traditionalOcrUsed
      ? baseEngines.traditionalOcrEngine
      : localOcrPagesCount > 0
        ? 'browser-tesseract'
        : 'none';

    return {
      configured: base?.configured ?? modelPlatformConfigured,
      executed: executedCalls.length > 0,
      succeededCount: succeededCalls.length,
      failedCount: failedCalls.length,
      totalCallsRecorded: calls.length,
      totalElapsedMs,
      provider: base?.provider || 'AI 基座平台',
      model: base?.model || modelPlatformModel || 'GLM-5.3-Flash',
      processingEngines: {
        aiBaseUsed: succeededCalls.length > 0,
        aiBaseAttempted: executedCalls.length > 0,
        traditionalOcrUsed,
        traditionalOcrEngine,
        traditionalOcrPages,
        ruleEngineUsed: baseEngines?.ruleEngineUsed ?? true,
        visualEngineUsed: baseEngines?.visualEngineUsed ?? false,
        visualAuditMode: baseEngines?.visualAuditMode ?? engineTask?.visualAuditMode ?? 'native_roi_fast',
        nativeFastPathPages: baseEngines?.nativeFastPathPages ?? 0,
        fullRasterPages: baseEngines?.fullRasterPages ?? 0,
        runtimeMode: baseEngines?.runtimeMode,
      },
      tokenSummary,
      adoptionSummary: {
        adoptedCount: calls.filter((c) => c.adopted === true).length,
        rejectedOrOverriddenCount: calls.filter((c) => c.adopted === false).length,
        readOnlySuggestionCount: calls.filter(
          (c) => c.status === 'succeeded' && (c.adopted === null || c.adopted === undefined)
        ).length,
        skippedOrDegradedCount: calls.filter((c) =>
          ['skipped', 'degraded_unconfigured', 'failed', 'timeout'].includes(c.status)
        ).length,
      },
      calls,
      timeline,
    };
  }, [
    engineTask,
    liveInvocations,
    liveTimelineEvents,
    modelPlatformConfigured,
    modelPlatformModel,
    localOcrPagesCount,
  ]);

  const stageTimings = engineTask?.stageTimingsMs;
  const hasStageTimings = Boolean(
    stageTimings && Object.values(stageTimings).some((v) => typeof v === 'number')
  );

  const toggleCall = (traceId: string) => {
    setExpandedCalls((prev) => ({ ...prev, [traceId]: !prev[traceId] }));
  };

  return (
    <section
      id="ai-observability-panel"
      aria-label="AI 调用情况"
      data-expanded={panelExpanded ? 'true' : 'false'}
      className="glass-panel p-5 sm:p-6"
    >
      {/* Header & Collapse Toggle */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <button
          type="button"
          onClick={() => setPanelExpanded((v) => !v)}
          aria-expanded={panelExpanded}
          aria-controls="ai-observability-panel-body"
          data-panel-toggle="ai-observability"
          className="flex flex-1 min-w-0 items-start justify-between gap-4 text-left cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-500/40 rounded-[3px]"
        >
          <div className="space-y-1 min-w-0">
            <div className="flex flex-wrap items-center gap-2.5">
              <h2 className="wb-title">AI 调用情况</h2>
                <span
                  className={`wb-badge ${
                    mergedObs.processingEngines.aiBaseUsed
                      ? 'wb-badge-success'
                      : mergedObs.failedCount > 0
                        ? 'wb-badge-danger'
                        : mergedObs.configured
                          ? 'wb-badge-brand'
                          : 'wb-badge-warning'
                  }`}
                >
                  {mergedObs.processingEngines.aiBaseUsed
                    ? 'AI 基座已实际执行'
                    : mergedObs.failedCount > 0
                      ? `AI 调用异常 (${mergedObs.failedCount} 次失败/超时)`
                      : mergedObs.configured
                        ? '已配置 · 本次未触发 AI'
                        : '未配置模型凭证 · 规则/本地引擎降级'}
                </span>
                <span className="wb-badge wb-num text-[12px]">
                  {mergedObs.calls.length} 条调用 · {mergedObs.timeline.length} 条时间线
                </span>
                {mergedObs.processingEngines.runtimeMode === 'node_preview_fallback' && (
                  <span className="wb-badge wb-badge-neutral">Node 预览降级链路</span>
                )}
              </div>
              <p className="wb-meta text-ink-600">
                全部记录均来自真实后端执行追踪与接口响应，严格区分 AI 基座、传统 OCR 与确定性规则引擎，严禁虚构调用或 Token 数据。
              </p>
            </div>

          <span className="wb-btn-secondary h-8 px-2.5 text-[12px] inline-flex items-center gap-1 shrink-0 pointer-events-none">
            <span>{panelExpanded ? '收起' : '展开详情'}</span>
            <ChevronDown
              className={`w-3.5 h-3.5 transition-transform duration-200 ${
                panelExpanded ? 'rotate-180' : ''
              }`}
            />
          </span>
        </button>
      </div>

      {panelExpanded && (
        <div
          id="ai-observability-panel-body"
          className="mt-5 pt-5 border-t border-border-subtle space-y-5"
        >
          <div className="flex flex-wrap items-center justify-end gap-2">
            <GlassRadioGroup<ObsTab>
              ariaLabel="AI 调用情况视图切换"
              value={activeTab}
              onChange={setActiveTab}
              options={[
                { value: 'overview', label: '全量概览' },
                { value: 'calls', label: `调用明细 (${mergedObs.calls.length})` },
                { value: 'timeline', label: `裁决时间线 (${mergedObs.timeline.length})` },
              ]}
            />
            {onRefreshInvocations && (
              <button
                type="button"
                className="wb-btn-secondary"
                disabled={refreshing}
                onClick={onRefreshInvocations}
              >
                <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? 'animate-spin' : ''}`} />
                <span>刷新追踪</span>
              </button>
            )}
          </div>

          {/* 4-cell KPI strip */}
          <div className="wb-hairline-grid grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4">
        <div className="wb-hairline-cell px-4 py-3.5 space-y-1">
          <div className="wb-meta">AI 基座状态与模型</div>
          <div className="wb-kpi-value text-[18px] text-ink-900 truncate">
            {mergedObs.model}
          </div>
          <div className="wb-meta text-ink-600">
            凭证配置：{mergedObs.configured ? '已配置' : '未配置'} · 实际执行：
            {mergedObs.executed ? '是' : '否'}
          </div>
        </div>

        <div className="wb-hairline-cell px-4 py-3.5 space-y-1">
          <div className="wb-meta">请求次数与累计耗时</div>
          <div className="wb-kpi-value text-[18px] text-ink-900">
            {mergedObs.succeededCount} 成功 / {mergedObs.totalCallsRecorded} 记录
          </div>
          <div className="wb-meta wb-num text-ink-600">
            失败/超时 {mergedObs.failedCount} · AI 累计耗时 {formatMs(mergedObs.totalElapsedMs)}
          </div>
        </div>

        <div className="wb-hairline-cell px-4 py-3.5 space-y-1">
          <div className="wb-meta">Token 用量统计</div>
          <div className="wb-kpi-value text-[18px] text-ink-900">
            {mergedObs.tokenSummary.supported
              ? `${mergedObs.tokenSummary.totalTokens ?? 0} tok`
              : '未返回 / 无消耗'}
          </div>
          <div className="wb-meta wb-num text-ink-600 truncate" title={mergedObs.tokenSummary.note || ''}>
            {mergedObs.tokenSummary.supported
              ? `输入 ${mergedObs.tokenSummary.promptTokens ?? 0} · 输出 ${mergedObs.tokenSummary.completionTokens ?? 0}`
              : mergedObs.tokenSummary.note || '未发起远程 AI 请求'}
          </div>
        </div>

        <div className="wb-hairline-cell px-4 py-3.5 space-y-1">
          <div className="wb-meta">处理引擎分工核验</div>
          <div className="wb-card-title text-ink-900 text-[15px]">
            {mergedObs.processingEngines.aiBaseUsed
              ? '规则引擎 + AI 辅助'
              : '确定性规则引擎主裁'}
          </div>
          <div className="wb-meta text-ink-600">
            传统 OCR：
            {mergedObs.processingEngines.traditionalOcrUsed
              ? `${mergedObs.processingEngines.traditionalOcrEngine} (${mergedObs.processingEngines.traditionalOcrPages}页)`
              : '未触发'}
          </div>
        </div>
      </div>

      {/* Stage Performance Timing Strip */}
      {hasStageTimings && (
        <div className="wb-glass-well border border-surface-200/90 p-4 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-[13px] font-semibold text-ink-900">
              比对流水线阶段耗时（真实服务端测量）
            </span>
            <span className="wb-meta wb-mono text-ink-600">
              视觉模式：{mergedObs.processingEngines.visualAuditMode}
              {mergedObs.processingEngines.nativeFastPathPages > 0
                ? ` · 原生快速通道 ${mergedObs.processingEngines.nativeFastPathPages} 页`
                : ''}
              {mergedObs.processingEngines.fullRasterPages > 0
                ? ` · 全页栅格 ${mergedObs.processingEngines.fullRasterPages} 页`
                : ''}
            </span>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-2.5">
            {STAGE_TIMING_LABELS.map(({ key, label }) => {
              const val = stageTimings?.[key];
              return (
                <div
                  key={String(key)}
                  className="bg-white/90 border border-surface-200/80 px-3 py-2 space-y-0.5"
                >
                  <div className="text-[12px] text-ink-500">{label}</div>
                  <div className="wb-mono wb-num text-[13px] font-semibold text-ink-900">
                    {typeof val === 'number' ? formatMs(val) : '—'}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Detailed Invocation Records */}
      {(activeTab === 'overview' || activeTab === 'calls') && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="wb-subtitle text-[15px]">AI 模型调用与降级明细</h3>
            <span className="wb-meta wb-num text-ink-600">
              采纳 {mergedObs.adoptionSummary.adoptedCount} · 只读参考{' '}
              {mergedObs.adoptionSummary.readOnlySuggestionCount} · 驳回/未采纳{' '}
              {mergedObs.adoptionSummary.rejectedOrOverriddenCount} · 跳过/降级{' '}
              {mergedObs.adoptionSummary.skippedOrDegradedCount}
            </span>
          </div>

          {mergedObs.calls.length === 0 ? (
            <div className="wb-glass-well border border-surface-200/90 p-4 text-[13px] text-ink-600">
              当前比对任务暂无 AI 模型调用记录。上传双版 PDF 完成比对（含 AI 基座兜底核对）或触发「终验归档」后，所有真实模型请求与降级事件将自动记录于此。
            </div>
          ) : (
            <div className="space-y-2.5">
              {mergedObs.calls.map((rec, idx) => {
                const key = rec.traceId || `call-${idx}`;
                const stMeta = STATUS_META[rec.status] || {
                  label: rec.status,
                  badgeClass: 'wb-badge-neutral',
                  icon: <Activity className="w-3.5 h-3.5 text-ink-500" />,
                };
                const open = Boolean(expandedCalls[key]) || mergedObs.calls.length <= 3;

                return (
                  <div
                    key={key}
                    className="wb-glass-well border border-surface-200/90 bg-white/85"
                  >
                    <button
                      type="button"
                      onClick={() => toggleCall(key)}
                      className="w-full px-4 py-3 text-left flex flex-wrap items-center justify-between gap-3 hover:bg-surface-50/80 transition-colors"
                    >
                      <div className="flex flex-wrap items-center gap-2.5 min-w-0">
                        {open ? (
                          <ChevronDown className="w-4 h-4 text-ink-400 shrink-0" />
                        ) : (
                          <ChevronRight className="w-4 h-4 text-ink-400 shrink-0" />
                        )}
                        {stMeta.icon}
                        <span className="font-semibold text-[13.5px] text-ink-900">
                          {rec.stageLabel || rec.stage}
                        </span>
                        <span className={`wb-badge ${stMeta.badgeClass}`}>
                          {stMeta.label}
                        </span>
                        {renderAdoptionBadge(rec.adopted, rec.status)}
                      </div>

                      <div className="flex flex-wrap items-center gap-3 wb-mono text-[12px] text-ink-600">
                        <span>模型：{rec.model}</span>
                        <span>时间：{formatTime(rec.startedAt)}</span>
                        <span className="wb-num">耗时：{formatMs(rec.elapsedMs)}</span>
                        <span className="text-ink-400">Trace: {rec.traceId || '—'}</span>
                      </div>
                    </button>

                    {open && (
                      <div className="border-t border-surface-200/80 px-4 py-3.5 grid grid-cols-1 md:grid-cols-2 gap-3 text-[13px]">
                        <div className="space-y-1">
                          <div className="text-[12px] font-medium text-ink-500">输入摘要</div>
                          <div className="text-ink-800 break-words leading-relaxed">
                            {rec.inputSummary || '无输入摘要'}
                          </div>
                        </div>
                        <div className="space-y-1">
                          <div className="text-[12px] font-medium text-ink-500">输出摘要 / 识别结果</div>
                          <div className="text-ink-800 break-words leading-relaxed">
                            {rec.recognitionResult || rec.outputSummary || '无模型输出（未执行或已降级）'}
                          </div>
                        </div>
                        <div className="space-y-1">
                          <div className="text-[12px] font-medium text-ink-500">裁决结论与采纳说明</div>
                          <div className="text-ink-800 break-words leading-relaxed">
                            {rec.verdictConclusion ? `${rec.verdictConclusion} · ` : ''}
                            {rec.adoptionReason || '无额外采纳说明'}
                          </div>
                        </div>
                        <div className="space-y-1">
                          <div className="text-[12px] font-medium text-ink-500">协议链路与异常审计</div>
                          <div className="wb-mono text-[12px] text-ink-700 space-y-1">
                            <div>
                              HTTP：{rec.httpStatus != null ? `HTTP ${rec.httpStatus}` : '未发起'} · 尝试 {rec.requestAttempts ?? 0} 次 · 重试 {rec.retryCount ?? 0} 次
                              {rec.upstreamCode ? ` · 业务码 ${rec.upstreamCode}` : ''}
                            </div>
                            {(rec.domainCode || rec.endpointPath || rec.requestId) && (
                              <div className="text-ink-600 break-all">
                                {rec.domainCode ? `场景 ${rec.domainCode}${rec.sceneVersion ? ` v${rec.sceneVersion}` : ''}` : ''}
                                {rec.endpointPath ? ` · ${rec.endpointPath}` : ''}
                                {rec.requestId ? ` · 平台 TraceId: ${rec.requestId}` : ''}
                              </div>
                            )}
                            <div>
                              Token：
                              {rec.tokenUsage?.supported
                                ? `prompt=${rec.tokenUsage.promptTokens ?? 0}, completion=${rec.tokenUsage.completionTokens ?? 0}, total=${rec.tokenUsage.totalTokens ?? 0}`
                                : rec.tokenUsage?.note || '不支持 / 未消耗'}
                            </div>
                            {(rec.errorCode || rec.errorMessage) && (
                              <div className="text-danger break-words">
                                异常：[{rec.errorCode || 'error'}{rec.failureStage ? `/${rec.failureStage}` : ''}] {rec.errorMessage}
                              </div>
                            )}
                            {rec.diagnosticHint && (
                              <div className="text-ink-800 bg-surface-1 border border-border-subtle px-2.5 py-1.5 font-sans text-[12.5px] leading-relaxed">
                                <span className="font-semibold text-brand-700">排查建议：</span>
                                {rec.diagnosticHint}
                              </div>
                            )}
                          </div>
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* Complete AI Invocation & Verdict Timeline */}
      {(activeTab === 'overview' || activeTab === 'timeline') && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="wb-subtitle text-[15px]">AI 调用与裁决时间线</h3>
            <span className="wb-meta text-ink-600">
              明确区分确定性引擎、传统 OCR、AI 建议、系统最终裁决与人工复核确认
            </span>
          </div>

          {mergedObs.timeline.length === 0 ? (
            <div className="wb-glass-well border border-surface-200/90 p-4 text-[13px] text-ink-600">
              上传双版 PDF 并执行比对后，系统将按执行顺序生成完整裁决时间线。
            </div>
          ) : (
            <ol className="relative border-l border-surface-200 ml-3 pl-5 space-y-4">
              {mergedObs.timeline.map((ev) => {
                const roleMeta = ROLE_META[ev.role] || {
                  label: ev.role,
                  badgeClass: 'wb-badge-neutral',
                  icon: <Activity className="w-3.5 h-3.5 text-ink-500" />,
                };
                return (
                  <li key={ev.id} className="relative">
                    <span
                      aria-hidden="true"
                      className="absolute -left-[25px] top-3 w-2.5 h-2.5 bg-brand-600 border-2 border-white"
                    />
                    <div className="wb-glass-well border border-surface-200/90 bg-white/85 px-4 py-3 space-y-2">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          {roleMeta.icon}
                          <span className="font-semibold text-[13.5px] text-ink-900">
                            {ev.stageLabel}
                          </span>
                          <span className={`wb-badge ${roleMeta.badgeClass}`}>
                            {roleMeta.label}
                          </span>
                          {renderAdoptionBadge(ev.adopted, ev.verdict)}
                        </div>
                        <div className="flex flex-wrap items-center gap-2.5 wb-mono text-[12px] text-ink-500">
                          <span>{ev.model ? `${ev.engine} · ${ev.model}` : ev.engine}</span>
                          <span>{formatTime(ev.timestamp)}</span>
                          {ev.traceId && <span>Trace: {ev.traceId}</span>}
                        </div>
                      </div>

                      <p className="text-[13px] text-ink-800 leading-relaxed">{ev.summary}</p>

                      {ev.adoptionReason && (
                        <div className="text-[12.5px] text-ink-600 border-t border-surface-200/70 pt-2">
                          <span className="font-medium text-ink-700">采纳与裁决说明：</span>
                          {ev.adoptionReason}
                        </div>
                      )}
                    </div>
                  </li>
                );
              })}
            </ol>
          )}
        </div>
      )}
        </div>
      )}
    </section>
  );
};

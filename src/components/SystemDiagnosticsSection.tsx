import React, { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, AlertTriangle, RefreshCw, Loader2, Activity, XCircle } from 'lucide-react';
import { apiJson } from '../utils/api';
import type { AiInvocationRecord } from '../types/pdfCompare';
import type { PlatformCapabilitiesResponse } from '../types/unifiedCompare';

interface HealthPayload {
  status?: string;
  database?: string;
  databaseDialect?: string;
  dialect?: string;
  version?: string;
}

interface VisionHealthPayload {
  configured?: boolean;
  modelPlatformConfigured?: boolean;
  modelPlatformModel?: string;
  model?: string;
  provider?: string;
  missingKeys?: string[];
  invalidReason?: string;
  resolvedTokenUrl?: string;
  resolvedCallUrl?: string;
  sendAppIdHeader?: boolean;
  timeoutSeconds?: number;
  circuitOpen?: boolean;
  circuitRemainingSeconds?: number;
  scenes?: Record<string, { domain?: string; version?: string }>;
}

interface AiProbeStep {
  id: string;
  label: string;
  status: 'pass' | 'fail' | string;
  httpStatus?: number | null;
  errorCode?: string;
  upstreamCode?: string;
  traceId?: string;
  latencyMs?: number;
  detail: string;
  hint?: string;
}

interface AiProbeReport {
  ok: boolean;
  steps: AiProbeStep[];
  persistedTraces?: number;
}

export interface SystemDiagnosticsSectionProps {
  initialCapabilities?: PlatformCapabilitiesResponse;
  capabilitiesStatus?: 'loading' | 'live' | 'fallback_offline' | 'denied';
}

export const SystemDiagnosticsSection: React.FC<SystemDiagnosticsSectionProps> = ({
  initialCapabilities,
  capabilitiesStatus = 'loading',
}) => {
  const [loading, setLoading] = useState(false);
  const [checkedAt, setCheckedAt] = useState<string>('');
  const [apiHealth, setApiHealth] = useState<{ ok: boolean; detail: string; statusCode?: number }>({
    ok: false,
    detail: '尚未探测',
  });
  const [visionHealth, setVisionHealth] = useState<{
    ok: boolean;
    configured: boolean;
    detail: string;
    meta?: string;
    missingKeys?: string[];
    circuitOpen?: boolean;
  }>({
    ok: false,
    configured: false,
    detail: '尚未探测',
  });
  const [capabilities, setCapabilities] = useState<PlatformCapabilitiesResponse | null>(
    initialCapabilities ?? null
  );
  const [capState, setCapState] = useState<'loading' | 'live' | 'fallback_offline' | 'denied'>(
    capabilitiesStatus
  );
  const [probingAi, setProbingAi] = useState(false);
  const [aiProbeReport, setAiProbeReport] = useState<AiProbeReport | null>(null);
  const [aiProbeError, setAiProbeError] = useState<string | null>(null);
  const [aiLogs, setAiLogs] = useState<AiInvocationRecord[]>([]);
  const [aiLogFilter, setAiLogFilter] = useState<'all' | 'succeeded' | 'failed' | 'degraded'>('all');

  const fetchRecentAiLogs = useCallback(async () => {
    try {
      const { response, data } = await apiJson<{
        data?: { invocations?: AiInvocationRecord[]; items?: AiInvocationRecord[] };
      }>('/api/v1/pdf-compare/ai-invocations?limit=30');
      if (response.ok) {
        const list = Array.isArray(data?.data?.invocations)
          ? data.data.invocations
          : Array.isArray(data?.data?.items)
            ? data.data.items
            : [];
        setAiLogs(list);
      }
    } catch {
      // keep existing real records
    }
  }, []);

  const runDiagnostics = useCallback(async () => {
    setLoading(true);
    try {
      const [healthRes, capRes, visionRes] = await Promise.allSettled([
        apiJson<{ data?: HealthPayload } & HealthPayload>('/api/v1/health'),
        apiJson<{ data?: PlatformCapabilitiesResponse }>('/api/v1/compare/capabilities'),
        apiJson<{ data?: VisionHealthPayload }>('/api/v1/pdf/vision-health'),
      ]);

      if (healthRes.status === 'fulfilled') {
        const { response, data } = healthRes.value;
        const payload = (data?.data || data || {}) as HealthPayload;
        const dialect = payload.databaseDialect || payload.dialect;
        setApiHealth({
          ok: response.ok,
          statusCode: response.status,
          detail: response.ok
            ? `运行正常${dialect ? ` · 数据库 ${dialect}` : ''}`
            : `异常响应 (HTTP ${response.status})`,
        });
      } else {
        setApiHealth({ ok: false, detail: '无法连接后端 API 服务' });
      }

      if (capRes.status === 'fulfilled') {
        const { response, data } = capRes.value;
        if (response.ok && data?.data?.engines?.length) {
          setCapabilities(data.data);
          setCapState('live');
        } else if (response.status === 401 || response.status === 403) {
          setCapState('denied');
        } else {
          setCapState('fallback_offline');
        }
      } else {
        setCapState('fallback_offline');
      }

      if (visionRes.status === 'fulfilled') {
        const { response, data } = visionRes.value;
        const v = data?.data;
        if (response.ok && v) {
          const isConfigured = Boolean(v.modelPlatformConfigured ?? v.configured);
          const modelLabel = v.modelPlatformModel || v.model || '';
          const auditScene = v.scenes?.audit;
          const missing = Array.isArray(v.missingKeys) ? v.missingKeys : [];
          setVisionHealth({
            ok: true,
            configured: isConfigured,
            missingKeys: missing,
            circuitOpen: Boolean(v.circuitOpen),
            detail: isConfigured
              ? `已配置只读辅助模型${modelLabel ? ` (${modelLabel})` : ''}${auditScene?.domain ? ` · 场景 ${auditScene.domain}` : ''}`
              : missing.length > 0
                ? `配置不完整（缺少：${missing.join('、')}）`
                : v.invalidReason || '未配置远程 AI 基座（使用确定性引擎 + 本地 OCR）',
            meta: v.resolvedCallUrl
              ? `入口 ${v.resolvedCallUrl}${v.timeoutSeconds ? ` · 超时 ${v.timeoutSeconds}s` : ''}${v.circuitOpen ? ` · 熔断剩余 ${v.circuitRemainingSeconds ?? 0}s` : ''}`
              : undefined,
          });
        } else {
          setVisionHealth({
            ok: false,
            configured: false,
            detail: `探测受限或未就绪 (HTTP ${response.status})`,
          });
        }
      } else {
        setVisionHealth({ ok: false, configured: false, detail: '无法探测 AI 辅助状态' });
      }
      await fetchRecentAiLogs();
    } finally {
      setCheckedAt(new Date().toLocaleTimeString('zh-CN'));
      setLoading(false);
    }
  }, [fetchRecentAiLogs]);

  const runLiveAiProbe = useCallback(async () => {
    setProbingAi(true);
    setAiProbeError(null);
    try {
      const { response, data } = await apiJson<{
        data?: AiProbeReport;
        error?: { message?: string };
      }>('/api/v1/governance/ai-probe', { method: 'POST' });
      if (response.ok && data?.data) {
        setAiProbeReport(data.data);
        await fetchRecentAiLogs();
      } else {
        setAiProbeError(data?.error?.message || `AI 基座探测请求失败 (HTTP ${response.status})`);
      }
    } catch (err) {
      setAiProbeError(err instanceof Error ? err.message : 'AI 基座探测请求异常');
    } finally {
      setProbingAi(false);
    }
  }, [fetchRecentAiLogs]);

  useEffect(() => {
    void runDiagnostics();
  }, [runDiagnostics]);

  const engines = capabilities?.engines || [];
  const filteredAiLogs = aiLogs.filter((item) => {
    if (aiLogFilter === 'succeeded') return item.status === 'succeeded';
    if (aiLogFilter === 'failed') {
      return ['failed', 'timeout', 'degraded_error', 'degraded_timeout'].includes(item.status);
    }
    if (aiLogFilter === 'degraded') {
      return ['degraded_unconfigured', 'skipped'].includes(item.status);
    }
    return true;
  });

  return (
    <section className="glass-panel rounded-none p-5 sm:p-6 space-y-5" aria-label="系统诊断与引擎状态">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <h3 className="wb-subtitle">系统诊断与引擎连接状态</h3>
          <p className="wb-meta">
            实时读取后端健康检查、多格式引擎注册表与 AI 基座配置状态，并支持对内网 AI 基座发起真实连通性与鉴权探测。
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {checkedAt && (
            <span className="wb-mono text-[12px] text-ink-500">最近探测 {checkedAt}</span>
          )}
          <button
            type="button"
            onClick={() => void runLiveAiProbe()}
            disabled={probingAi}
            className="wb-btn-primary h-9 px-3 text-[13px] inline-flex items-center gap-1.5"
          >
            {probingAi ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <Activity className="w-3.5 h-3.5" />
            )}
            <span>{probingAi ? '正在探测 AI 基座…' : '实测 AI 基座连通性'}</span>
          </button>
          <button
            type="button"
            onClick={() => void runDiagnostics()}
            disabled={loading}
            className="wb-btn-secondary h-9 px-3 text-[13px] inline-flex items-center gap-1.5"
          >
            {loading ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <RefreshCw className="w-3.5 h-3.5" />
            )}
            <span>重新探测</span>
          </button>
        </div>
      </div>

      {/* 3-Column Live Health Summary */}
      <div className="wb-hairline-grid grid grid-cols-1 md:grid-cols-3">
        <div className="wb-hairline-cell p-4 sm:p-5 space-y-1.5">
          <div className="wb-meta">后端 API 服务</div>
          <div className="flex items-center gap-1.5 text-[14px] font-semibold text-ink-900">
            {apiHealth.ok ? (
              <CheckCircle2 className="w-4 h-4 text-success shrink-0" />
            ) : (
              <AlertTriangle className="w-4 h-4 text-warning shrink-0" />
            )}
            <span>{apiHealth.ok ? '已连通' : '未连通'}</span>
          </div>
          <div className="wb-meta text-[12.5px]">{apiHealth.detail}</div>
        </div>

        <div className="wb-hairline-cell p-4 sm:p-5 space-y-1.5">
          <div className="wb-meta">多格式引擎注册表</div>
          <div className="flex items-center gap-1.5 text-[14px] font-semibold text-ink-900">
            {capState === 'live' ? (
              <CheckCircle2 className="w-4 h-4 text-success shrink-0" />
            ) : (
              <AlertTriangle className="w-4 h-4 text-warning shrink-0" />
            )}
            <span>
              {capState === 'live'
                ? `${engines.length} 大格式引擎在线`
                : capState === 'denied'
                  ? '权限受限 (403)'
                  : capState === 'loading'
                    ? '探测中…'
                    : '未连通（本地默认声明）'}
            </span>
          </div>
          <div className="wb-meta wb-mono text-[12px]">
            协议：{capabilities?.protocolVersion || 'unified-diff-protocol-v1.0'}
          </div>
        </div>

        <div className="wb-hairline-cell p-4 sm:p-5 space-y-1.5">
          <div className="wb-meta">只读 AI 辅助基座</div>
          <div className="flex items-center gap-1.5 text-[14px] font-semibold text-ink-900">
            {visionHealth.configured && !visionHealth.circuitOpen ? (
              <CheckCircle2 className="w-4 h-4 text-success shrink-0" />
            ) : (
              <AlertTriangle className="w-4 h-4 text-warning shrink-0" />
            )}
            <span>
              {visionHealth.circuitOpen
                ? '熔断保护中'
                : visionHealth.configured
                  ? '已配置'
                  : '未配置 / 离线模式'}
            </span>
          </div>
          <div className="wb-meta text-[12.5px] break-words">{visionHealth.detail}</div>
          {visionHealth.meta && (
            <div className="wb-mono text-[12px] text-ink-500 break-all">{visionHealth.meta}</div>
          )}
        </div>
      </div>

      {/* Live AI Probe Result */}
      {(aiProbeError || aiProbeReport) && (
        <div className="wb-glass-well border border-border-subtle p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-[13.5px] font-semibold text-ink-900">
              AI 基座逐层实测诊断结果（合成金额行，不含真实保单数据）
            </span>
            {aiProbeReport && (
              <span className={`wb-badge ${aiProbeReport.ok ? 'wb-badge-success' : 'wb-badge-danger'}`}>
                {aiProbeReport.ok ? '全链路实测通过' : '存在故障环节'}
              </span>
            )}
          </div>
          {aiProbeError && (
            <div className="text-[13px] text-danger">{aiProbeError}</div>
          )}
          {aiProbeReport && (
            <div className="space-y-2">
              {aiProbeReport.steps.map((step) => (
                <div
                  key={step.id}
                  className="bg-white/90 border border-border-subtle rounded-[3px] px-3.5 py-2.5 space-y-1"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 text-[13px] font-semibold text-ink-900">
                      {step.status === 'pass' ? (
                        <CheckCircle2 className="w-4 h-4 text-success shrink-0" />
                      ) : (
                        <XCircle className="w-4 h-4 text-danger shrink-0" />
                      )}
                      <span>{step.label}</span>
                      {step.httpStatus != null && (
                        <span className="wb-badge wb-mono">HTTP {step.httpStatus}</span>
                      )}
                      {step.errorCode && (
                        <span className="wb-badge wb-badge-danger wb-mono">{step.errorCode}</span>
                      )}
                    </div>
                    <div className="wb-mono text-[12px] text-ink-500 flex items-center gap-2.5">
                      {typeof step.latencyMs === 'number' && <span>{step.latencyMs} ms</span>}
                      {step.traceId && <span>Trace: {step.traceId}</span>}
                    </div>
                  </div>
                  <div className="text-[12.5px] text-ink-700 break-words">{step.detail}</div>
                  {step.hint && (
                    <div className="text-[12.5px] text-ink-800 bg-surface-1 border border-border-subtle rounded-[2px] px-2.5 py-1.5 leading-relaxed">
                      <span className="font-semibold text-brand-700">排查建议：</span>
                      {step.hint}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Persistent AI Invocation Logs */}
      <div className="space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="text-[13px] font-semibold text-ink-800">
            AI 调用情况追踪（数据库持久化，最近 {filteredAiLogs.length} 条）
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            {(
              [
                ['all', '全部'],
                ['succeeded', '成功'],
                ['failed', '失败/超时'],
                ['degraded', '降级/跳过'],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                onClick={() => setAiLogFilter(key)}
                className={`h-7 px-2.5 text-[12px] rounded-[3px] border transition-colors ${
                  aiLogFilter === key
                    ? 'bg-brand-50 text-brand-700 border-brand-200 font-semibold'
                    : 'bg-white/70 text-ink-600 border-border-subtle hover:text-ink-900'
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
        {filteredAiLogs.length === 0 ? (
          <div className="wb-glass-well p-4 text-[13px] text-ink-600">
            暂无符合条件的 AI 调用记录。点击上方「实测 AI 基座连通性」或执行一次双版对比/终验后，所有成功、失败与降级记录将持久化展示于此。
          </div>
        ) : (
          <div className="overflow-x-auto border border-border-subtle rounded-[3px]">
            <table className="wb-table w-full text-left border-collapse text-[12.5px]">
              <thead>
                <tr className="border-b border-border-strong bg-surface-2/70 text-ink-600">
                  <th className="py-2 px-3 font-semibold">时间</th>
                  <th className="py-2 px-3 font-semibold">阶段 / 场景</th>
                  <th className="py-2 px-3 font-semibold">状态 / HTTP</th>
                  <th className="py-2 px-3 font-semibold">耗时</th>
                  <th className="py-2 px-3 font-semibold">异常与排查建议</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-subtle">
                {filteredAiLogs.slice(0, 15).map((rec) => {
                  const isOk = rec.status === 'succeeded';
                  const isFail = ['failed', 'timeout', 'degraded_error', 'degraded_timeout'].includes(rec.status);
                  return (
                    <tr key={rec.traceId} className="hover:bg-brand-50/20 align-top">
                      <td className="py-2 px-3 wb-mono text-ink-600 whitespace-nowrap">
                        {rec.startedAt ? new Date(rec.startedAt).toLocaleString('zh-CN', { hour12: false }) : '—'}
                      </td>
                      <td className="py-2 px-3">
                        <div className="font-medium text-ink-900">{rec.stageLabel || rec.stage}</div>
                        <div className="wb-mono text-[12px] text-ink-500">
                          {rec.domainCode || '未配场景'}
                          {rec.taskId ? ` · ${rec.taskId}` : ''}
                        </div>
                      </td>
                      <td className="py-2 px-3 whitespace-nowrap space-y-1">
                        <div>
                          <span
                            className={`wb-badge ${
                              isOk
                                ? 'wb-badge-success'
                                : isFail
                                  ? 'wb-badge-danger'
                                  : 'wb-badge-warning'
                            }`}
                          >
                            {rec.status}
                          </span>
                        </div>
                        <div className="wb-mono text-[12px] text-ink-600">
                          {rec.httpStatus != null ? `HTTP ${rec.httpStatus}` : '未发起'}
                          {rec.upstreamCode ? ` · code=${rec.upstreamCode}` : ''}
                        </div>
                      </td>
                      <td className="py-2 px-3 wb-mono wb-num text-ink-700 whitespace-nowrap">
                        {Math.round(rec.elapsedMs || 0)} ms
                      </td>
                      <td className="py-2 px-3 space-y-1 max-w-[420px]">
                        {(rec.errorCode || rec.errorMessage) ? (
                          <div className="text-danger break-words">
                            [{rec.errorCode || 'error'}{rec.failureStage ? `/${rec.failureStage}` : ''}] {rec.errorMessage}
                          </div>
                        ) : (
                          <div className="text-ink-700 break-words">
                            {rec.verdictConclusion || rec.outputSummary || rec.adoptionReason || '正常完成'}
                          </div>
                        )}
                        {rec.diagnosticHint && (
                          <div className="text-[12px] text-ink-600 break-words">
                            建议：{rec.diagnosticHint}
                          </div>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Engine Capability Matrix */}
      <div className="space-y-2.5">
        <div className="text-[13px] font-semibold text-ink-800">已注册比对引擎清单</div>
        {engines.length === 0 ? (
          <div className="wb-glass-well p-4 text-[13px] text-ink-600">
            暂未获取到引擎注册表数据，请确认后端服务已启动并点击「重新探测」。
          </div>
        ) : (
          <div className="overflow-x-auto border border-border-subtle rounded-[3px]">
            <table className="wb-table w-full text-left border-collapse text-[13px]">
              <thead>
                <tr className="border-b border-border-strong bg-surface-2/70 text-[12.5px] text-ink-600">
                  <th className="py-2 px-3.5 font-semibold">引擎 ID</th>
                  <th className="py-2 px-3.5 font-semibold">版本</th>
                  <th className="py-2 px-3.5 font-semibold">支持格式家族</th>
                  <th className="py-2 px-3.5 font-semibold">资源档位</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-subtle">
                {engines.map((eng) => (
                  <tr key={eng.engineId} className="hover:bg-brand-50/30">
                    <td className="py-2.5 px-3.5 wb-mono font-medium text-ink-900">
                      {eng.engineId}
                    </td>
                    <td className="py-2.5 px-3.5 wb-mono text-ink-600">{eng.engineVersion}</td>
                    <td className="py-2.5 px-3.5">
                      <div className="flex flex-wrap gap-1.5">
                        {eng.formatFamilies.map((f) => (
                          <span key={f} className="wb-badge wb-badge-brand">
                            {f}
                          </span>
                        ))}
                      </div>
                    </td>
                    <td className="py-2.5 px-3.5 wb-mono text-[12px] text-ink-600">
                      {eng.resourceProfile || 'standard'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </section>
  );
};

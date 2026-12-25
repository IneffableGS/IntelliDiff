import React, { useCallback, useEffect, useState } from 'react';
import { AlertCircle, Loader2, RefreshCw, RotateCcw } from 'lucide-react';
import { apiJson } from '../utils/api';
import type { DocumentAIDiagnosticsSnapshot } from '../types/documentAi';

const MODE_LABELS: Record<string, string> = {
  off: '已关闭 (OFF)',
  shadow: '影子验证 (SHADOW)',
  assist: '辅助复核 (ASSIST)',
};

const PROFILE_LABELS: Record<string, string> = {
  lightweight: 'PP-OCRv5 轻量 OCR (/ocr)',
  vl: 'PaddleOCR-VL-1.8 版面解析 (/layout-parsing)',
};

const CB_LABELS: Record<string, string> = {
  closed: '正常闭合',
  open: '冷却熔断',
  half_open: '半开探活',
};

function formatMs(val: number | null | undefined): string {
  if (val == null || !Number.isFinite(val)) return '—';
  if (val < 1000) return `${Math.round(val)} ms`;
  return `${(val / 1000).toFixed(2)} s`;
}

export interface DocumentAiStatusPanelProps {
  canAdminReset?: boolean;
}

/**
 * Cut-Glass diagnostics & observability panel for external PaddleOCR-VL-1.8 / PP-OCRv5 Document AI.
 * Ready to mount inside SystemDiagnosticsSection, AiObservabilityPanel, or WorkbenchSettingsPanel.
 */
export const DocumentAiStatusPanel: React.FC<DocumentAiStatusPanelProps> = ({
  canAdminReset = false,
}) => {
  const [snapshot, setSnapshot] = useState<DocumentAIDiagnosticsSnapshot | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [probing, setProbing] = useState<boolean>(false);
  const [resetting, setResetting] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const loadStatus = useCallback(async (probe = false) => {
    if (probe) setProbing(true);
    else setLoading(true);
    setError(null);
    try {
      const url = probe ? '/api/v1/document-ai/status?probe=true' : '/api/v1/document-ai/status';
      const { response, data } = await apiJson<{
        data?: DocumentAIDiagnosticsSnapshot;
        error?: { message?: string };
      }>(url);
      if (!response.ok || !data?.data) {
        throw new Error(data?.error?.message || `读取 Document AI 状态失败（HTTP ${response.status}）`);
      }
      setSnapshot(data.data);
    } catch (err) {
      setError(err instanceof Error ? err.message : '无法读取 Document AI 状态');
    } finally {
      setLoading(false);
      setProbing(false);
    }
  }, []);

  useEffect(() => {
    void loadStatus(false);
  }, [loadStatus]);

  const handleResetBreaker = async () => {
    setResetting(true);
    setError(null);
    try {
      const { response, data } = await apiJson<{ error?: { message?: string } }>(
        '/api/v1/document-ai/circuit-breaker/reset',
        { method: 'POST' }
      );
      if (!response.ok) {
        throw new Error(data?.error?.message || `重置熔断器失败（HTTP ${response.status}）`);
      }
      await loadStatus(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : '重置熔断器失败');
    } finally {
      setResetting(false);
    }
  };

  const cfg = snapshot?.config;
  const health = snapshot?.health;
  const cb = snapshot?.circuitBreaker;
  const limiter = snapshot?.limiter;
  const obs = snapshot?.observability;

  const healthBadge = !cfg?.enabled
    ? { cls: '', label: '默认关闭' }
    : health?.healthy
      ? { cls: 'wb-badge-success', label: '服务健康' }
      : { cls: 'wb-badge-danger', label: health?.reachable ? '状态异常' : '不可达 / 已降级' };

  return (
    <section aria-label="外部文档解析服务状态" className="glass-panel">
      <div className="px-5 py-4 border-b border-border-subtle flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-0.5 min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="wb-subtitle m-0 text-ink-900">外部文档解析服务（PaddleOCR-VL / PP-OCRv5）</h3>
            <span className={`wb-badge ${healthBadge.cls}`}>{healthBadge.label}</span>
            {cfg && <span className="wb-badge wb-badge-brand">{MODE_LABELS[cfg.mode] || cfg.mode}</span>}
          </div>
          <p className="wb-meta m-0 text-[12.5px] text-ink-500">
            4C8G 纯 CPU 离线单并发隔离治理 · 不可用或超时自动降级至确定性比对引擎（Fail-Closed）
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <button
            type="button"
            className="wb-btn-secondary h-8 px-3 text-[12.5px]"
            disabled={probing}
            onClick={() => void loadStatus(true)}
          >
            {probing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
            <span>实时探活</span>
          </button>
          {canAdminReset && cb && cb.state !== 'closed' && (
            <button
              type="button"
              className="wb-btn-secondary h-8 px-3 text-[12.5px]"
              disabled={resetting}
              onClick={() => void handleResetBreaker()}
            >
              {resetting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RotateCcw className="w-3.5 h-3.5" />}
              <span>重置熔断</span>
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="px-5 py-3 border-b border-danger-border bg-danger-soft text-[13px] text-danger flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {loading && !snapshot ? (
        <div className="px-5 py-8 text-center wb-meta text-ink-500 flex items-center justify-center gap-2">
          <Loader2 className="w-4 h-4 animate-spin text-brand-600" />
          <span>正在加载 Document AI 诊断状态…</span>
        </div>
      ) : snapshot ? (
        <div className="divide-y divide-border-subtle">
          <div className="wb-hairline-grid grid grid-cols-2 lg:grid-cols-4">
            <div className="wb-hairline-cell px-5 py-3.5">
              <div className="wb-meta text-[12px]">当前配置档位</div>
              <div className="mt-1 text-[13.5px] font-medium text-ink-900">
                {PROFILE_LABELS[cfg?.profile || 'lightweight']}
              </div>
              <div className="wb-meta text-[12px] text-ink-500 mt-0.5">
                批量隔离：{cfg?.batchAllowed ? '允许' : '禁止（默认保护）'}
              </div>
            </div>

            <div className="wb-hairline-cell px-5 py-3.5">
              <div className="wb-meta text-[12px]">熔断与冷却状态</div>
              <div className="mt-1 flex items-center gap-2">
                <span className={`wb-badge ${cb?.state === 'closed' ? 'wb-badge-success' : 'wb-badge-danger'}`}>
                  {CB_LABELS[cb?.state || 'closed']}
                </span>
                {cb && cb.remainingSeconds > 0 && (
                  <span className="wb-num text-[12px] text-danger">剩余 {cb.remainingSeconds}s</span>
                )}
              </div>
              <div className="wb-meta text-[12px] text-ink-500 mt-0.5 wb-num">
                连续失败 {cb?.consecutiveFailures ?? 0}/{cb?.failureThreshold ?? 3} · 累计熔断 {cb?.tripCount ?? 0} 次
              </div>
            </div>

            <div className="wb-hairline-cell px-5 py-3.5">
              <div className="wb-meta text-[12px]">单并发与排队</div>
              <div className="mt-1 wb-num text-[16px] font-semibold text-ink-900">
                执行 {limiter?.inFlight ?? 0}/{limiter?.maxConcurrency ?? 1} · 排队 {limiter?.queueSize ?? 0}/{limiter?.queueMaxsize ?? 4}
              </div>
              <div className="wb-meta text-[12px] text-ink-500 mt-0.5 wb-num">
                满队降级 {limiter?.rejectedQueueFull ?? 0} · 冷却拦截 {limiter?.rejectedServerBusy ?? 0}
              </div>
            </div>

            <div className="wb-hairline-cell px-5 py-3.5">
              <div className="wb-meta text-[12px]">调用统计与缓存</div>
              <div className="mt-1 wb-num text-[16px] font-semibold text-ink-900">
                {obs?.totalCalls ?? 0} 次
                {obs?.successRatePct != null ? ` · 成功 ${obs.successRatePct}%` : ''}
              </div>
              <div className="wb-meta text-[12px] text-ink-500 mt-0.5 wb-num">
                P95 {formatMs(obs?.latencyMs.p95)} · 缓存命中 {obs?.cache.hitRatePct ?? 0}%
              </div>
            </div>
          </div>

          {health?.error && (
            <div className="px-5 py-3 text-[12.5px] text-ink-600 bg-surface-1/50">
              最近探活说明：<span className="wb-mono text-ink-800">{health.error}</span>
            </div>
          )}

          {obs && Object.keys(obs.degradeReasons).length > 0 && (
            <div className="px-5 py-3 flex flex-wrap items-center gap-2 text-[12.5px]">
              <span className="wb-meta text-ink-600">降级分布：</span>
              {Object.entries(obs.degradeReasons).map(([reason, count]) => (
                <span key={reason} className="wb-badge wb-badge-danger wb-num">
                  {reason}: {count}
                </span>
              ))}
            </div>
          )}
        </div>
      ) : null}
    </section>
  );
};

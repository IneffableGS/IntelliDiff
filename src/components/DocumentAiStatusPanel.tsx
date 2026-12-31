import React, { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Loader2,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import { apiJson } from '../utils/api';
import {
  formatDocumentAiProfileLabel as formatProfileLabel,
  resolveDocumentAiReadiness,
} from '../utils/documentAiReadiness';
import type { DocumentAIDiagnosticsSnapshot, DocumentProfileSummary } from '../types/documentAi';

export interface DocumentAiStatusPanelProps {
  canAdmin?: boolean;
}

function formatModeLabel(mode?: string): string {
  if (mode === 'assist') return 'ASSIST（受控辅助复核）';
  if (mode === 'shadow') return 'SHADOW（影子旁路）';
  return 'OFF（已关闭）';
}

export const DocumentAiStatusPanel: React.FC<DocumentAiStatusPanelProps> = ({
  canAdmin = false,
}) => {
  const [snapshot, setSnapshot] = useState<DocumentAIDiagnosticsSnapshot | null>(null);
  const [loading, setLoading] = useState(false);
  const [probing, setProbing] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [clearingCache, setClearingCache] = useState(false);
  const [acking, setAcking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [ackReason, setAckReason] = useState('');
  const [ackEvidence, setAckEvidence] = useState('');
  const [profiles, setProfiles] = useState<DocumentProfileSummary[]>([]);
  const [approvingId, setApprovingId] = useState<string | null>(null);

  const fetchProfiles = useCallback(async () => {
    try {
      const { response, data } = await apiJson<{ data?: { items?: DocumentProfileSummary[] } }>(
        '/api/v1/document-ai/profiles'
      );
      if (response.ok && Array.isArray(data?.data?.items)) {
        setProfiles(data.data.items);
      }
    } catch {
      // non-fatal for roles without profile read scope
    }
  }, []);

  const handleApproveProfile = useCallback(
    async (tpl: DocumentProfileSummary) => {
      setApprovingId(`${tpl.templateId}@${tpl.templateVersion}`);
      setError(null);
      setNotice(null);
      try {
        const { response, data } = await apiJson<{ error?: { message?: string } }>(
          `/api/v1/document-ai/profiles/${encodeURIComponent(tpl.templateId)}/review`,
          {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              templateVersion: tpl.templateVersion,
              reviewStatus: 'APPROVED',
              note: '管理员在系统诊断面板复核确认模板路由先验',
            }),
          }
        );
        if (response.ok) {
          setNotice(`基准文档画像 ${tpl.templateId}@${tpl.templateVersion} 已标记为 APPROVED（仍强制实时核验目标文档）。`);
          await fetchProfiles();
        } else {
          setError(data?.error?.message || `审核画像失败 (HTTP ${response.status})`);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : '审核画像请求异常');
      } finally {
        setApprovingId(null);
      }
    },
    [fetchProfiles]
  );

  const fetchStatus = useCallback(async (probe = false) => {
    if (probe) setProbing(true);
    else setLoading(true);
    setError(null);
    try {
      const { response, data } = await apiJson<{
        data?: DocumentAIDiagnosticsSnapshot;
        error?: { message?: string };
      }>(`/api/v1/document-ai/status${probe ? '?probe=true' : ''}`);
      if (response.ok && data?.data) {
        setSnapshot(data.data);
      } else {
        setError(data?.error?.message || `读取 Document AI 状态失败 (HTTP ${response.status})`);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '无法读取 Document AI 状态');
    } finally {
      setLoading(false);
      setProbing(false);
    }
  }, []);

  const handleResetBreaker = useCallback(async () => {
    setResetting(true);
    setError(null);
    setNotice(null);
    try {
      const { response, data } = await apiJson<{
        data?: { remoteBusyUncertain?: boolean };
        error?: { message?: string };
      }>('/api/v1/document-ai/circuit-breaker/reset', { method: 'POST' });
      if (response.ok) {
        setNotice(
          data?.data?.remoteBusyUncertain
            ? '熔断器已重置；远端推理状态不确定保护（Fail-Closed）仍保持开启，须核验模型服务空闲后单独确认。'
            : '熔断器已重置为 closed 状态。'
        );
        await fetchStatus(false);
      } else {
        setError(data?.error?.message || `重置熔断器失败 (HTTP ${response.status})`);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '重置熔断器请求异常');
    } finally {
      setResetting(false);
    }
  }, [fetchStatus]);

  const handleClearCache = useCallback(async () => {
    setClearingCache(true);
    setError(null);
    setNotice(null);
    try {
      const { response, data } = await apiJson<{
        data?: { removedEntries?: number };
        error?: { message?: string };
      }>('/api/v1/document-ai/cache/clear', { method: 'POST' });
      if (response.ok) {
        setNotice(`已清理 L1/L2 证据缓存（移除 ${data?.data?.removedEntries ?? 0} 条记录）并写入审计日志。`);
        await fetchStatus(false);
      } else {
        setError(data?.error?.message || `清理缓存失败 (HTTP ${response.status})`);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '清理缓存请求异常');
    } finally {
      setClearingCache(false);
    }
  }, [fetchStatus]);

  const handleAckRemoteIdle = useCallback(
    async (e: React.FormEvent) => {
      e.preventDefault();
      setAcking(true);
      setError(null);
      setNotice(null);
      try {
        const { response, data } = await apiJson<{
          data?: { ack?: { operator?: string; ackedAt?: string } };
          error?: { message?: string };
        }>('/api/v1/document-ai/remote-busy/ack-idle', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            reason: ackReason.trim(),
            evidence: ackEvidence.trim(),
          }),
        });
        if (response.ok) {
          setNotice(
            `已记录管理员空闲确认（操作人：${data?.data?.ack?.operator || 'admin'}），远端忙碌保护已解除并写入审计日志。`
          );
          setAckReason('');
          setAckEvidence('');
          await fetchStatus(false);
        } else {
          setError(data?.error?.message || `提交空闲确认失败 (HTTP ${response.status})`);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : '提交空闲确认请求异常');
      } finally {
        setAcking(false);
      }
    },
    [ackEvidence, ackReason, fetchStatus]
  );

  useEffect(() => {
    void fetchStatus(false);
    void fetchProfiles();
  }, [fetchProfiles, fetchStatus]);

  const cfg = snapshot?.config;
  const health = snapshot?.health;
  const cb = snapshot?.circuitBreaker;
  const limiter = snapshot?.limiter;
  const cache = snapshot?.cache;
  const sf = snapshot?.singleFlight;
  const obs = snapshot?.observability;
  const telTotals = obs?.telemetry?.totals;
  const contract = cfg?.contractVerification;
  const needsIdleAck = Boolean(limiter?.remoteBusyUncertain || limiter?.stateIntegrityError);
  const readiness = resolveDocumentAiReadiness(cfg, health, cb, limiter);
  const configWarnings = [
    ...(cfg?.concurrencyClampedWarning ? [cfg.concurrencyClampedWarning] : []),
    ...(cfg?.deprecatedConfigWarnings || []),
  ];

  return (
    <section className="glass-panel rounded-none p-5 sm:p-6 space-y-5" aria-label="外部文档解析引擎诊断">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="wb-subtitle">外部文档解析引擎（PaddleOCR-VL-1.8 / PP-OCRv5）</h3>
            <span className={`wb-badge ${cfg?.enabled ? 'wb-badge-brand' : ''}`}>
              {formatModeLabel(cfg?.mode)}
            </span>
            {cfg?.modeDowngradedToShadow && (
              <span className="wb-badge wb-badge-warning">契约未验收 · 已自动降级 SHADOW</span>
            )}
            {contract?.verified ? (
              <span className="wb-badge wb-badge-success">契约已验收</span>
            ) : (
              <span className="wb-badge wb-badge-warning">真实契约待内网验证</span>
            )}
            {health?.reachable && health?.profileMatches === false && (
              <span className="wb-badge wb-badge-danger">档位不匹配</span>
            )}
            {health?.reachable && health?.healthy && health?.profileMatches == null && (
              <span className="wb-badge wb-badge-warning">远端档位未知</span>
            )}
          </div>
          <p className="wb-meta">
            单并发跨进程治理与 Fail-Closed 保护：确定性 PDF 对比引擎保持唯一权威裁决，外部模型仅作为可关闭的按需辅助增强。
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {canAdmin && (
            <button
              type="button"
              onClick={() => void fetchStatus(true)}
              disabled={probing || loading}
              className="wb-btn-primary h-9 px-3 text-[13px] inline-flex items-center gap-1.5"
            >
              {probing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Activity className="w-3.5 h-3.5" />}
              <span>{probing ? '探测中…' : '实时探活 /health'}</span>
            </button>
          )}
          <button
            type="button"
            onClick={() => void fetchStatus(false)}
            disabled={loading}
            className="wb-btn-secondary h-9 px-3 text-[13px] inline-flex items-center gap-1.5"
          >
            {loading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
            <span>刷新状态</span>
          </button>
          {canAdmin && cb && cb.state !== 'closed' && (
            <button
              type="button"
              onClick={() => void handleResetBreaker()}
              disabled={resetting}
              className="wb-btn-secondary h-9 px-3 text-[13px] inline-flex items-center gap-1.5"
              title="仅重置熔断器，不会绕过远端忙碌 Fail-Closed 保护"
            >
              {resetting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RotateCcw className="w-3.5 h-3.5" />}
              <span>重置熔断器</span>
            </button>
          )}
          {canAdmin && ((cache?.entries ?? 0) > 0 || (cache?.l2Entries ?? 0) > 0) && (
            <button
              type="button"
              onClick={() => void handleClearCache()}
              disabled={clearingCache}
              className="wb-btn-secondary h-9 px-3 text-[13px] inline-flex items-center gap-1.5"
            >
              {clearingCache ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RotateCcw className="w-3.5 h-3.5" />}
              <span>清空证据缓存</span>
            </button>
          )}
        </div>
      </div>

      {error && (
        <div role="alert" className="rounded-none border border-danger-line bg-danger-soft px-3.5 py-2.5 text-[13px] text-danger">
          {error}
        </div>
      )}
      {notice && (
        <div className="rounded-none border border-brand-200 bg-brand-50/70 px-3.5 py-2.5 text-[13px] text-brand-800">
          {notice}
        </div>
      )}
      {configWarnings.length > 0 && (
        <div className="rounded-none border border-warning-line bg-warning-soft px-3.5 py-2.5 text-[12.5px] text-warning space-y-1">
          {configWarnings.map((w, idx) => (
            <div key={idx}>{w}</div>
          ))}
        </div>
      )}

      {/* 4-Cell Hairline Status Grid */}
      <div className="wb-hairline-grid grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4">
        <div className="wb-hairline-cell p-4 space-y-1.5">
          <div className="wb-meta">服务可用性与档位核验</div>
          <div className="flex items-center gap-1.5 text-[14px] font-semibold text-ink-900">
            {readiness.tone === 'success' ? (
              <CheckCircle2 className="w-4 h-4 text-success shrink-0" />
            ) : readiness.tone === 'danger' ? (
              <ShieldAlert className="w-4 h-4 text-danger shrink-0" />
            ) : (
              <AlertTriangle className="w-4 h-4 text-warning shrink-0" />
            )}
            <span>{readiness.label}</span>
          </div>
          <div className="wb-meta wb-mono text-[12px] truncate" title={formatProfileLabel(cfg?.profile)}>
            配置档位：{formatProfileLabel(cfg?.profile)}
          </div>
          <div className="wb-meta text-[12px] break-words">
            远端上报：{health?.activeProfile ? formatProfileLabel(health.activeProfile) : '未知（未返回或未探活）'}
          </div>
          {readiness.detail && (
            <div
              className={`text-[12px] break-words ${
                readiness.tone === 'danger' ? 'text-danger' : 'text-ink-600'
              }`}
            >
              {readiness.detail}
            </div>
          )}
        </div>

        <div className="wb-hairline-cell p-4 space-y-1.5">
          <div className="wb-meta">全局并发与远端状态保护</div>
          <div className="flex items-center gap-1.5 text-[14px] font-semibold text-ink-900">
            {needsIdleAck ? (
              <ShieldAlert className="w-4 h-4 text-danger shrink-0" />
            ) : (
              <ShieldCheck className="w-4 h-4 text-success shrink-0" />
            )}
            <span>
              {limiter?.stateIntegrityError
                ? '状态文件异常（Fail-Closed）'
                : limiter?.remoteBusyUncertain
                  ? '远端推理状态不确定（已阻断）'
                  : `单并发槽位 ${limiter?.inFlight ?? 0}/${limiter?.maxConcurrency ?? 1}`}
            </span>
          </div>
          <div className="wb-meta wb-mono text-[12px]">
            排队 {limiter?.queueSize ?? 0}/{limiter?.queueMaxsize ?? 4} · 跨进程锁已启用
          </div>
        </div>

        <div className="wb-hairline-cell p-4 space-y-1.5">
          <div className="wb-meta">熔断器与契约门禁</div>
          <div className="text-[14px] font-semibold text-ink-900 wb-mono">
            CB: {cb?.state ?? 'closed'}
            {cb?.state === 'open' ? ` (${cb.remainingSeconds}s)` : ''}
          </div>
          <div className="wb-meta wb-mono text-[12px] truncate" title={contract?.expectedFingerprint || ''}>
            指纹：{contract?.expectedFingerprint || '—'} · 批量：{cfg?.batchAllowed ? '允许' : '禁止'}
          </div>
        </div>

        <div className="wb-hairline-cell p-4 space-y-1.5">
          <div className="wb-meta">调用观测、持久化缓存与在途合并</div>
          <div className="text-[14px] font-semibold text-ink-900 wb-num">
            {obs?.totalCalls ?? 0} 次调用 · 成功率 {obs?.successRatePct != null ? `${obs.successRatePct}%` : '—'}
          </div>
          <div className="wb-meta wb-mono text-[12px]">
            L1/L2 缓存 {cache?.entries ?? 0}/{cache?.l2Entries ?? 0}（命中 {cache?.hitRatePct ?? 0}%）· 合并 {sf?.coalescedSuccess ?? 0}
          </div>
          {cache?.tierStats && (
            <div className="wb-meta wb-mono text-[12px]">
              多级 C0–C4：画像 {cache.tierStats.C0_DOC_PROFILE?.l2Entries ?? 0} · 页面 {cache.tierStats.C1_PAGE_EXTRACT?.l2Entries ?? 0} · ROI {cache.tierStats.C2_REGION_ROI?.l2Entries ?? 0} · 模型 {cache.tierStats.C3_MODEL_INFERENCE?.l2Entries ?? 0} · 证据 {cache.tierStats.C4_COMPARE_EVIDENCE?.l2Entries ?? 0}
            </div>
          )}
          {telTotals && telTotals.plannedCalls > 0 && (
            <div className="wb-meta wb-mono text-[12px]">
              ROI 占比 {Math.round((telTotals.roiCalls / Math.max(1, telTotals.plannedCalls)) * 100)}% · 像素降 {telTotals.inputPixelReductionPct}%
            </div>
          )}
        </div>
      </div>

      {/* Reference Document Profiles Management Table (Zero-PII structural priors) */}
      {profiles.length > 0 && (
        <div className="wb-glass-well border border-border-subtle p-4 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="text-[13.5px] font-semibold text-ink-900">
              基准文档模板画像管理（仅路径先验，禁止作为业务字段常量）
            </div>
            <span className="wb-meta text-[12px]">共 {profiles.length} 份已归档脱敏画像</span>
          </div>
          <div className="overflow-x-auto border border-border-subtle bg-white">
            <table className="w-full text-left border-collapse text-[12px]">
              <thead>
                <tr className="bg-surface-2 border-b border-border-subtle text-ink-600">
                  <th className="px-2.5 py-2 font-medium">模板 ID</th>
                  <th className="px-2.5 py-2 font-medium">角色 / 类型</th>
                  <th className="px-2.5 py-2 font-medium">页数 / 文本健康度</th>
                  <th className="px-2.5 py-2 font-medium">L1 / L2 / L3 区域</th>
                  <th className="px-2.5 py-2 font-medium">审核状态</th>
                  {canAdmin && <th className="px-2.5 py-2 font-medium text-right">操作</th>}
                </tr>
              </thead>
              <tbody>
                {profiles.map((p) => {
                  const key = `${p.templateId}@${p.templateVersion}`;
                  const l1 = (p.routeDistribution?.L1_NATIVE || 0) + (p.routeDistribution?.L1_VISUAL || 0);
                  const l2 = p.routeDistribution?.L2_OCR || 0;
                  const l3 = p.routeDistribution?.L3_VL_CANDIDATE || 0;
                  return (
                    <tr key={key} className="border-b border-border-subtle last:border-b-0">
                      <td className="px-2.5 py-1.5 wb-mono font-medium text-ink-900">{key}</td>
                      <td className="px-2.5 py-1.5">{p.baselineRole} · {p.productType}</td>
                      <td className="px-2.5 py-1.5 wb-num">
                        {p.pageCount} 页 · {Math.round((p.documentTextHealthScore || 0) * 100)}%
                      </td>
                      <td className="px-2.5 py-1.5 wb-mono">{l1} / {l2} / {l3}</td>
                      <td className="px-2.5 py-1.5">
                        <span className={`wb-badge wb-mono ${p.reviewStatus === 'APPROVED' ? 'wb-badge-success' : ''}`}>
                          {p.reviewStatus}
                        </span>
                      </td>
                      {canAdmin && (
                        <td className="px-2.5 py-1.5 text-right">
                          {p.reviewStatus !== 'APPROVED' ? (
                            <button
                              type="button"
                              disabled={approvingId === key}
                              onClick={() => void handleApproveProfile(p)}
                              className="wb-btn-secondary h-7 px-2 text-[12px]"
                            >
                              {approvingId === key ? '处理中…' : '批准先验'}
                            </button>
                          ) : (
                            <span className="wb-meta text-[12px]">已批准</span>
                          )}
                        </td>
                      )}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Fail-Closed Remote Busy / State Integrity Alert + Audited Admin Ack Form */}
      {needsIdleAck && (
        <div className="wb-glass-well border border-danger-line p-4 space-y-3">
          <div className="space-y-1">
            <div className="text-[13.5px] font-semibold text-danger">
              Fail-Closed 资源保护已触发：禁止向纯 CPU 模型服务叠加提交推理请求
            </div>
            <p className="text-[12.5px] text-ink-700 break-words">
              {limiter?.stateIntegrityError || limiter?.remoteBusyReason}
            </p>
            <p className="wb-meta text-[12px]">
              普通 /health 探活与重置熔断器均不会解除本保护。请先在远端模型服务器核查模型进程状态与推理日志，确认无残留计算任务后再由管理员提交审计确认。
            </p>
          </div>

          {canAdmin && (
            <form onSubmit={(e) => void handleAckRemoteIdle(e)} className="grid grid-cols-1 md:grid-cols-2 gap-3 pt-1">
              <input
                type="text"
                value={ackReason}
                onChange={(e) => setAckReason(e.target.value)}
                placeholder="空闲确认原因（至少 6 字，如：已在模型服务器确认超时请求已结束）"
                className="wb-input h-9 px-3 text-[12.5px]"
                required
                minLength={6}
              />
              <div className="flex gap-2">
                <input
                  type="text"
                  value={ackEvidence}
                  onChange={(e) => setAckEvidence(e.target.value)}
                  placeholder="核验依据（至少 8 字，如：远端进程状态与服务日志核查摘要）"
                  className="wb-input h-9 px-3 text-[12.5px] flex-1"
                  required
                  minLength={8}
                />
                <button
                  type="submit"
                  disabled={acking || ackReason.trim().length < 6 || ackEvidence.trim().length < 8}
                  className="wb-btn-primary h-9 px-3.5 text-[12.5px] shrink-0"
                >
                  {acking ? '提交中…' : '确认远端空闲'}
                </button>
              </div>
            </form>
          )}
        </div>
      )}
    </section>
  );
};

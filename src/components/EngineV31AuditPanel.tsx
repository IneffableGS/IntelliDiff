import React, { useMemo, useState } from 'react';
import {
  AlertTriangle,
  ChevronDown,
  ChevronRight,
  Database,
  GitBranch,
  Layers,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import type { PdfCompareTask, RawEvidenceItem } from '../types/pdfCompare';
import {
  fetchPagedRawEvidences,
  normalizeEngineV31ViewModel,
} from '../utils/engineV31Contract';
import { GlassIconBadge } from './DirectoryPrimitives';

export interface EngineV31AuditPanelProps {
  engineTask: PdfCompareTask | null;
  defaultExpanded?: boolean;
}

function formatPct(ratio: unknown): string {
  if (typeof ratio !== 'number' || Number.isNaN(ratio)) return '—';
  return `${(ratio * 100).toFixed(1)}%`;
}

export const EngineV31AuditPanel: React.FC<EngineV31AuditPanelProps> = ({
  engineTask,
  defaultExpanded = false,
}) => {
  const [expanded, setExpanded] = useState(defaultExpanded);
  const [selectedEventId, setSelectedEventId] = useState<string | null>(null);
  const [loadedRaw, setLoadedRaw] = useState<RawEvidenceItem[]>([]);
  const [rawNextOffset, setRawNextOffset] = useState<number | null>(null);
  const [rawHasMore, setRawHasMore] = useState<boolean>(false);
  const [rawTotal, setRawTotal] = useState<number | null>(null);
  const [loadingRaw, setLoadingRaw] = useState(false);
  const [rawError, setRawError] = useState('');

  const vm = useMemo(() => normalizeEngineV31ViewModel(engineTask), [engineTask]);

  if (!engineTask || !vm) return null;

  const effectiveRawItems = loadedRaw.length > 0 ? loadedRaw : vm.rawEvidences;
  const effectiveRawTotal = rawTotal ?? vm.rawEvidencesMeta.total;
  const effectiveTruncated =
    loadedRaw.length > 0 ? rawHasMore : vm.rawEvidencesMeta.truncated;

  const handleLoadMoreRaw = async () => {
    if (!engineTask.id || loadingRaw) return;
    setLoadingRaw(true);
    setRawError('');
    try {
      const offset = loadedRaw.length > 0 ? (rawNextOffset ?? loadedRaw.length) : 0;
      const res = await fetchPagedRawEvidences(engineTask.id, offset, 50);
      setLoadedRaw((prev) => (offset === 0 ? res.items : [...prev, ...res.items]));
      setRawTotal(res.total);
      setRawHasMore(res.hasMore);
      setRawNextOffset(offset + res.items.length);
    } catch (err) {
      setRawError(err instanceof Error ? err.message : '加载原始证据失败');
    } finally {
      setLoadingRaw(false);
    }
  };

  const cov = vm.coverageCompleteness;
  const lh = vm.layoutHealth;

  return (
    <section className="wb-glass-panel p-5 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <button
          type="button"
          onClick={() => setExpanded((prev) => !prev)}
          className="flex items-center gap-3 text-left group"
          aria-expanded={expanded}
        >
          <GlassIconBadge tone="brand" size="sm">
            <Layers className="w-4 h-4 text-brand-700" />
          </GlassIconBadge>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-base font-semibold text-ink-900">
                引擎证据契约与覆检审计
              </h3>
              {vm.usingLegacyFallback ? (
                <span className="wb-badge wb-badge-neutral">兼容模式（diffs[]）</span>
              ) : (
                <span className="wb-badge wb-badge-brand">三层证据契约</span>
              )}
              {vm.finalVerdict && (
                <span
                  className={`wb-badge ${
                    vm.finalVerdict === 'PASS'
                      ? 'wb-badge-success'
                      : vm.finalVerdict === 'FAIL'
                        ? 'wb-badge-danger'
                        : 'wb-badge-warning'
                  }`}
                >
                  最终裁决：{vm.finalVerdict}
                </span>
              )}
              {vm.evidenceIntegrity?.verified === false && (
                <span className="wb-badge wb-badge-danger">证据完整性异常（Fail-Closed）</span>
              )}
              {vm.unresolvedConflicts.length > 0 && (
                <span className="wb-badge wb-badge-danger">
                  未解冲突 {vm.unresolvedConflicts.length}
                </span>
              )}
            </div>
            <p className="text-xs text-ink-600 mt-0.5">
              差异事件 {vm.differenceEvents.length} 条 · 证据关联 {vm.relationsMeta.total} 条 ·
              原始证据 {effectiveRawTotal} 条
              {vm.buildIdentity?.engineVersion
                ? ` · 构建 ${vm.buildIdentity.engineVersion}`
                : ''}
              {vm.buildIdentity?.configHash ? ` (${vm.buildIdentity.configHash})` : ''}
            </p>
          </div>
          <span className="ml-1 text-ink-500 group-hover:text-brand-600 transition-colors">
            {expanded ? <ChevronDown className="w-4 h-4" /> : <ChevronRight className="w-4 h-4" />}
          </span>
        </button>
      </div>

      {expanded && (
        <div className="mt-5 space-y-5">
          {/* 1. 发丝网格 KPI 概览：覆盖度 / 版面健康 / 冲突 / 构建身份 */}
          <div className="wb-hairline-grid grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4">
            <div className="wb-hairline-cell p-4">
              <div className="text-xs text-ink-600">覆盖完整度</div>
              <div className="mt-1 flex items-baseline gap-2">
                <span className="wb-kpi-value text-xl font-semibold text-ink-900">
                  {formatPct(cov?.overallRatio)}
                </span>
                {cov && (
                  <span
                    className={`wb-badge ${
                      cov.passEligible ? 'wb-badge-success' : 'wb-badge-warning'
                    }`}
                  >
                    {cov.passEligible ? '可判一致' : '不可直接判一致'}
                  </span>
                )}
              </div>
              <div className="mt-1 text-xs text-ink-600">
                阻断未检区：{cov?.blockingUninspectedCount ?? 0} · 契约{' '}
                {vm.coverageContractVersion || '未声明'}
              </div>
            </div>

            <div className="wb-hairline-cell p-4">
              <div className="text-xs text-ink-600">版面健康检测</div>
              <div className="mt-1 flex items-baseline gap-2">
                <span className="wb-kpi-value text-xl font-semibold text-ink-900">
                  {lh ? lh.newAccidentsCount : '—'}
                </span>
                <span className="text-xs text-ink-600">项新增版面事故</span>
              </div>
              <div className="mt-1 text-xs text-ink-600">
                基准 {lh?.oldCount ?? 0} · 目标 {lh?.newCount ?? 0}
              </div>
            </div>

            <div className="wb-hairline-cell p-4">
              <div className="text-xs text-ink-600">未解检测冲突</div>
              <div className="mt-1 flex items-baseline gap-2">
                <span
                  className={`wb-kpi-value text-xl font-semibold ${
                    vm.unresolvedConflicts.length > 0 ? 'text-danger' : 'text-ink-900'
                  }`}
                >
                  {vm.unresolvedConflicts.length}
                </span>
                <span className="text-xs text-ink-600">项需复核</span>
              </div>
              <div className="mt-1 text-xs text-ink-600">
                IR 契约：{vm.irSchemaVersion || '历史兼容'}
              </div>
            </div>

            <div className="wb-hairline-cell p-4">
              <div className="text-xs text-ink-600">真实构建身份</div>
              <div className="mt-1 text-sm font-medium text-ink-900 truncate">
                {vm.buildIdentity?.engineVersion || '未采集'}
              </div>
              <div className="mt-1 text-xs text-ink-600 font-mono truncate">
                {vm.buildIdentity?.gitCommitSha
                  ? `sha:${vm.buildIdentity.gitCommitSha.slice(0, 10)}`
                  : 'sha:未采集'}
                {vm.buildIdentity?.configHash ? ` · cfg:${vm.buildIdentity.configHash}` : ''}
                {vm.buildIdentity?.dirty ? ' · dirty' : ''}
              </div>
            </div>
          </div>

          {/* 2. 差异事件与证据关联溯源 */}
          <div className="wb-glass-well p-4 space-y-3">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-sm font-semibold text-ink-900">
                <GitBranch className="w-4 h-4 text-brand-600" />
                <span>差异事件主视图与证据溯源（{vm.differenceEvents.length}）</span>
              </div>
              {vm.evidenceIntegrity?.sha256 && (
                <span className="inline-flex items-center gap-1 text-xs text-ink-600 font-mono">
                  <ShieldCheck className="w-3.5 h-3.5 text-success" />
                  SHA-256:{vm.evidenceIntegrity.sha256.slice(0, 12)}
                </span>
              )}
            </div>

            {vm.differenceEvents.length === 0 ? (
              <p className="text-sm text-ink-600">当前任务无差异事件。</p>
            ) : (
              <div className="divide-y divide-border-subtle border border-border-subtle bg-surface-0/70">
                {vm.differenceEvents.slice(0, 30).map((evt) => {
                  const rels = vm.relationsByEventId[evt.eventId] || [];
                  const isOpen = selectedEventId === evt.eventId;
                  const reviewEntry = (evt.diffIds || [])
                    .map((did) => engineTask.reviews?.[did])
                    .find((r) => Boolean(r));
                  return (
                    <div key={evt.eventId} className="p-3">
                      <button
                        type="button"
                        onClick={() => setSelectedEventId(isOpen ? null : evt.eventId)}
                        className="w-full flex flex-wrap items-center justify-between gap-2 text-left"
                      >
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono text-xs text-brand-700">{evt.eventId}</span>
                          <span className="wb-badge wb-badge-neutral">
                            {evt.category || evt.diffType || 'event'}
                          </span>
                          {evt.risk && (
                            <span
                              className={`wb-badge ${
                                evt.risk === 'high' ? 'wb-badge-danger' : 'wb-badge-neutral'
                              }`}
                            >
                              {evt.risk}
                            </span>
                          )}
                          {reviewEntry && (
                            <span className="wb-badge wb-badge-brand">
                              人工复核：{reviewEntry.status}
                            </span>
                          )}
                          <span className="text-sm text-ink-800">
                            {evt.summary || evt.title || evt.oldText || '结构化差异事件'}
                          </span>
                        </div>
                        <span className="text-xs text-ink-600">
                          关联证据 {rels.length} 条 {isOpen ? '▲' : '▼'}
                        </span>
                      </button>

                      {isOpen && (
                        <div className="mt-2 pt-2 border-t border-border-subtle text-xs text-ink-700 space-y-1">
                          <div>
                            页码：基准 P{evt.oldPage ?? '—'} → 目标 P{evt.newPage ?? '—'}
                            {Array.isArray(evt.diffIds) && evt.diffIds.length > 0
                              ? ` · 关联 Diff: ${evt.diffIds.join(', ')}`
                              : ''}
                          </div>
                          {rels.length > 0 ? (
                            <ul className="space-y-1 pl-3 list-disc">
                              {rels.map((r, idx) => (
                                <li key={r.relationId || `${evt.eventId}-rel-${idx}`}>
                                  <span className="font-mono">{r.kind || r.relation || 'link'}</span>
                                  ：{r.sourceEventId || r.sourceId} → {r.targetEventId || r.targetId || '—'}
                                  {r.reason ? `（${r.reason}）` : ''}
                                </li>
                              ))}
                            </ul>
                          ) : (
                            <div className="text-ink-500">该事件无跨检测器关联记录。</div>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {/* 3. 未解冲突提示 */}
          {vm.unresolvedConflicts.length > 0 && (
            <div className="wb-glass-well p-4 border-l-2 border-danger space-y-2">
              <div className="flex items-center gap-2 text-sm font-semibold text-danger">
                <ShieldAlert className="w-4 h-4" />
                <span>未解检测冲突（需人工复核，禁止自动消解）</span>
              </div>
              <ul className="space-y-1 text-xs text-ink-700">
                {vm.unresolvedConflicts.map((c, idx) => (
                  <li key={c.conflictId || `conflict-${idx}`}>
                    <span className="font-mono">{c.conflictId || `CONF-${idx + 1}`}</span> · 事件{' '}
                    {c.eventId || c.diffId || '—'}：{c.reason || c.kind || '检测器存在冲突'}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* 4. 原始证据按需分页加载与显式截断提示 */}
          <div className="wb-glass-well p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-sm font-semibold text-ink-900">
                <Database className="w-4 h-4 text-brand-600" />
                <span>
                  原始证据通道（已加载 {effectiveRawItems.length} / 总计 {effectiveRawTotal}）
                </span>
              </div>
              {(effectiveTruncated || vm.rawEvidencesMeta.externalized) && (
                <button
                  type="button"
                  onClick={handleLoadMoreRaw}
                  disabled={loadingRaw}
                  className="wb-btn-secondary text-xs px-3 py-1.5"
                >
                  {loadingRaw
                    ? '加载中...'
                    : loadedRaw.length === 0
                      ? '按需拉取分页原始证据'
                      : '继续加载下一页'}
                </button>
              )}
            </div>

            {effectiveTruncated && (
              <div className="flex items-center gap-2 text-xs text-warning">
                <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                <span>
                  原始证据已按大小外置/分页截断（当前显示 {effectiveRawItems.length} 条，共{' '}
                  {effectiveRawTotal} 条），点击右上按钮按需分页拉取完整证据（带 SHA-256 校验）。
                </span>
              </div>
            )}

            {rawError && (
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-danger">
                <span>{rawError}</span>
                <button
                  type="button"
                  onClick={handleLoadMoreRaw}
                  disabled={loadingRaw}
                  className="wb-btn-secondary text-xs px-2.5 py-1"
                >
                  重试加载
                </button>
              </div>
            )}

            {effectiveRawItems.length > 0 && (
              <div className="max-h-56 overflow-y-auto border border-border-subtle bg-surface-0/70 divide-y divide-border-subtle text-xs">
                {effectiveRawItems.slice(0, 100).map((ev, idx) => (
                  <div key={ev.evidenceId || `raw-${idx}`} className="px-3 py-2 flex flex-wrap gap-2">
                    <span className="font-mono text-brand-700">{ev.evidenceId || `EV-${idx + 1}`}</span>
                    <span className="wb-badge wb-badge-neutral">{ev.channel || ev.detector || 'raw'}</span>
                    {ev.eventId && <span className="text-ink-600">事件 {ev.eventId}</span>}
                    {ev.summary && <span className="text-ink-800">{ev.summary}</span>}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  );
};

/**
 * Phase 1 / Track E1: Engine v3.1 three-layer contract normalization,
 * evidence relation tracing, on-demand rawEvidences pagination, and legacy diffs[] fallback.
 */
import type {
  CoverageCompleteness,
  DifferenceEvent,
  EngineBuildIdentity,
  EvidenceCollectionMeta,
  EvidenceIntegrityRef,
  EvidenceRelation,
  PdfCompareDiff,
  PdfCompareTask,
  PdfDiffCard,
  PdfLayoutHealthSummary,
  RawEvidenceItem,
  UnresolvedConflict,
} from '../types/pdfCompare';
import { apiJson } from './api';

export interface EngineV31ViewModel {
  usingLegacyFallback: boolean;
  finalVerdict: string;
  coreFieldVerdict: string;
  documentVerdict: string;
  coverageContractVersion: string;
  irSchemaVersion: string;
  buildIdentity: EngineBuildIdentity | null;
  differenceEvents: DifferenceEvent[];
  diffCards: PdfDiffCard[];
  relationsByEventId: Record<string, EvidenceRelation[]>;
  evidenceRelations: EvidenceRelation[];
  rawEvidences: RawEvidenceItem[];
  rawEvidencesMeta: Required<EvidenceCollectionMeta>;
  relationsMeta: Required<EvidenceCollectionMeta>;
  evidenceIntegrity: EvidenceIntegrityRef | null;
  coverageCompleteness: CoverageCompleteness | null;
  layoutHealth: PdfLayoutHealthSummary | null;
  unresolvedConflicts: UnresolvedConflict[];
}

function normalizeCollectionMeta(
  items: unknown[],
  rawMeta?: EvidenceCollectionMeta
): Required<EvidenceCollectionMeta> {
  const inlineCount = typeof rawMeta?.inlineCount === 'number' ? rawMeta.inlineCount : items.length;
  const total = typeof rawMeta?.total === 'number' ? Math.max(rawMeta.total, inlineCount) : inlineCount;
  const truncated = Boolean(rawMeta?.truncated || total > inlineCount);
  const nextOffset =
    typeof rawMeta?.nextOffset === 'number'
      ? rawMeta.nextOffset
      : truncated
        ? inlineCount
        : null;
  return {
    total,
    inlineCount,
    truncated,
    nextOffset,
    externalized: Boolean(rawMeta?.externalized),
  };
}

function legacyDiffsToEvents(diffs: PdfCompareDiff[]): DifferenceEvent[] {
  return diffs.map((d, idx) => ({
    eventId: d.id || `LEGACY-DIFF-${idx + 1}`,
    category: d.diffType,
    diffType: d.diffType,
    risk: d.risk,
    noiseTier: d.noiseTier,
    oldPage: d.oldPage,
    newPage: d.newPage,
    oldText: d.oldText,
    newText: d.newText,
    diffIds: [d.id],
    evidenceIds: d.evidenceIds || [],
    needsReview: d.needsReview,
    summary: d.fieldLabel || d.method || d.diffType,
  }));
}

export function normalizeEngineV31ViewModel(task: PdfCompareTask | null): EngineV31ViewModel | null {
  if (!task) return null;

  const nativeEvents = Array.isArray(task.differenceEvents) ? task.differenceEvents : [];
  const legacyDiffs = Array.isArray(task.diffs) ? task.diffs : [];
  const usingLegacyFallback = nativeEvents.length === 0 && legacyDiffs.length > 0;
  const differenceEvents = usingLegacyFallback ? legacyDiffsToEvents(legacyDiffs) : nativeEvents;
  const diffCards = Array.isArray(task.diffCards) ? task.diffCards : [];

  const evidenceRelations = Array.isArray(task.evidenceRelations) ? task.evidenceRelations : [];
  const relationsByEventId: Record<string, EvidenceRelation[]> = {};
  for (const rel of evidenceRelations) {
    const src = String(rel.sourceEventId || rel.sourceId || '').trim();
    const dst = String(rel.targetEventId || rel.targetId || '').trim();
    if (src) {
      (relationsByEventId[src] ||= []).push(rel);
    }
    if (dst && dst !== src) {
      (relationsByEventId[dst] ||= []).push(rel);
    }
  }

  const rawEvidences = Array.isArray(task.rawEvidences) ? task.rawEvidences : [];
  const rawEvidencesMeta = normalizeCollectionMeta(rawEvidences, task.evidenceMeta?.rawEvidences);
  const relationsMeta = normalizeCollectionMeta(evidenceRelations, task.evidenceMeta?.evidenceRelations);

  const rawCov = task.summary?.coverageCompleteness;
  const coverageCompleteness: CoverageCompleteness | null =
    rawCov && typeof rawCov === 'object' ? (rawCov as CoverageCompleteness) : null;

  const layoutHealth: PdfLayoutHealthSummary | null =
    task.layoutHealth ||
    (task.summary?.layoutHealth
      ? {
          oldCount: task.summary.layoutHealth.oldCount,
          newCount: task.summary.layoutHealth.newCount,
          newAccidentsCount: task.summary.layoutHealth.newAccidentsCount,
        }
      : null);

  const unresolvedConflicts = Array.isArray(task.unresolvedConflicts) ? task.unresolvedConflicts : [];

  const buildIdentity: EngineBuildIdentity | null = task.buildIdentity
    ? task.buildIdentity
    : task.engineVersion
      ? { engineVersion: task.engineVersion }
      : null;

  return {
    usingLegacyFallback,
    finalVerdict: String(task.finalVerdict || task.standardVerdict || task.verdictCode || task.verdict || ''),
    coreFieldVerdict: String(task.coreFieldVerdict || ''),
    documentVerdict: String(task.documentVerdict || ''),
    coverageContractVersion: String(
      task.coverageContractVersion || coverageCompleteness?.contractVersion || ''
    ),
    irSchemaVersion: String(task.irSchemaVersion || ''),
    buildIdentity,
    differenceEvents,
    diffCards,
    relationsByEventId,
    evidenceRelations,
    rawEvidences,
    rawEvidencesMeta,
    relationsMeta,
    evidenceIntegrity: task.evidenceIntegrity ?? null,
    coverageCompleteness,
    layoutHealth,
    unresolvedConflicts,
  };
}

export interface PagedEvidenceResponse<T> {
  items: T[];
  total: number;
  offset: number;
  limit: number;
  hasMore: boolean;
  integrityVerified?: boolean;
}

export interface EvidenceLoadErrorInfo {
  kind: 'unauthenticated' | 'forbidden' | 'integrity_corrupted' | 'network';
  message: string;
  retryable: boolean;
}

export function classifyEvidenceLoadError(
  status: number,
  code?: string,
  fallbackMessage?: string
): EvidenceLoadErrorInfo {
  const normCode = String(code || '').toLowerCase();
  if (status === 401 || normCode === 'unauthenticated') {
    return { kind: 'unauthenticated', message: '会话已失效或未登录，请重新登录后查看原始证据', retryable: false };
  }
  if (status === 403 || normCode === 'forbidden') {
    return { kind: 'forbidden', message: '当前角色权限不足，仅复核员/管理员可拉取分页原始证据', retryable: false };
  }
  if (normCode.includes('integrity') || normCode.includes('sha256') || normCode.includes('corrupt')) {
    return {
      kind: 'integrity_corrupted',
      message: '证据完整性校验失败（SHA-256 不匹配或证据已损坏），已触发 Fail-Closed 阻断展示',
      retryable: false,
    };
  }
  return {
    kind: 'network',
    message: fallbackMessage || `拉取分页原始证据失败 (HTTP ${status || 'NETWORK'})，请稍后重试`,
    retryable: true,
  };
}

export async function fetchPagedRawEvidences(
  taskId: string,
  offset = 0,
  limit = 50
): Promise<PagedEvidenceResponse<RawEvidenceItem>> {
  const { response, data } = await apiJson<{
    data?: {
      items?: RawEvidenceItem[];
      total?: number;
      offset?: number;
      limit?: number;
      hasMore?: boolean;
      integrityVerified?: boolean;
    };
    error?: { code?: string; message?: string };
  }>(`/api/v1/pdf-compare/tasks/${encodeURIComponent(taskId)}/raw-evidences?offset=${offset}&limit=${limit}`);
  if (!response.ok || !data?.data) {
    const info = classifyEvidenceLoadError(response.status, data?.error?.code, data?.error?.message);
    throw Object.assign(new Error(info.message), { errorInfo: info });
  }
  const d = data.data;
  if (d.integrityVerified === false) {
    const info = classifyEvidenceLoadError(500, 'evidence_integrity_corrupted');
    throw Object.assign(new Error(info.message), { errorInfo: info });
  }
  return {
    items: Array.isArray(d.items) ? d.items : [],
    total: Number(d.total ?? 0),
    offset: Number(d.offset ?? offset),
    limit: Number(d.limit ?? limit),
    hasMore: Boolean(d.hasMore),
    integrityVerified: d.integrityVerified,
  };
}

export async function fetchPagedEvidenceRelations(
  taskId: string,
  offset = 0,
  limit = 50
): Promise<PagedEvidenceResponse<EvidenceRelation>> {
  const { response, data } = await apiJson<{
    data?: {
      items?: EvidenceRelation[];
      total?: number;
      offset?: number;
      limit?: number;
      hasMore?: boolean;
      integrityVerified?: boolean;
    };
    error?: { message?: string };
  }>(
    `/api/v1/pdf-compare/tasks/${encodeURIComponent(taskId)}/evidence-relations?offset=${offset}&limit=${limit}`
  );
  if (!response.ok || !data?.data) {
    throw new Error(data?.error?.message || `加载证据关联失败 (HTTP ${response.status})`);
  }
  const d = data.data;
  return {
    items: Array.isArray(d.items) ? d.items : [],
    total: Number(d.total ?? 0),
    offset: Number(d.offset ?? offset),
    limit: Number(d.limit ?? limit),
    hasMore: Boolean(d.hasMore),
    integrityVerified: d.integrityVerified,
  };
}

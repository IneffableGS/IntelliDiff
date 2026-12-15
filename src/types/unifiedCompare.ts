/**
 * Unified Multi-Format Comparison Protocol (`unified-diff-protocol-v1.0`) — Frontend Types & Compatibility Adapter.
 *
 * Mirrors `backend/app/services/compare_platform/protocol.py` so the frontend
 * workbench and future Phase 2-3 viewers share one deterministic result contract
 * without losing any PDF v3.1 engine fields.
 *
 * Authority note:
 * - Backend `backend/app/services/compare_platform/protocol.py` is the SINGLE
 *   authoritative protocol producer for `/api/v1/compare/*`.
 * - `adaptPdfTaskToUnifiedResult()` below is a display-only compatibility
 *   projection for legacy `/api/v1/pdf-compare/*` task payloads; it enforces
 *   the exact same Fail-Closed and review-status semantics as `protocol.py`.
 */

import type { PdfCompareTask } from './pdfCompare';

export const UNIFIED_PROTOCOL_VERSION = 'unified-diff-protocol-v1.0' as const;

export type FormatFamily = 'pdf' | 'text' | 'markdown' | 'structured_data' | 'image' | 'code';

export type UnifiedTaskStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';

export type UnifiedVerdict = 'PASS' | 'FAIL' | 'REVIEW_REQUIRED' | 'INCOMPLETE';

export type UnifiedSeverity = 'critical' | 'high' | 'medium' | 'low' | 'info';

export type UnifiedReviewStatus =
  | 'pending'
  | 'confirmed'
  | 'exempted'
  | 'false_positive'
  | 'ignored';

export type UnifiedLocationType =
  | 'pdf_bbox'
  | 'pdf_page'
  | 'line_range'
  | 'json_path'
  | 'xml_xpath'
  | 'csv_cell'
  | 'pixel_rect'
  | 'markdown_node'
  | 'code_ast_node'
  | 'document';

export interface UnifiedProvenance {
  engineId: string;
  engineVersion: string;
  detector: string;
  channel: string;
  ruleId?: string | null;
  evidenceIds?: string[];
}

export interface UnifiedLocation {
  side: 'baseline' | 'target' | 'both';
  locationType: UnifiedLocationType;
  page?: number;
  targetPage?: number;
  bbox?: number[];
  targetBbox?: number[];
  lineStart?: number;
  lineEnd?: number;
  columnStart?: number;
  columnEnd?: number;
  charStart?: number;
  charEnd?: number;
  path?: string;
  nodeType?: string;
  symbolName?: string;
  namespaceUri?: string;
  rowIndex?: number;
  columnName?: string;
  recordKey?: string;
  regionLabel?: string;
}

export interface UnifiedConfidence {
  score: number | null;
  calibrationStatus: 'calibrated' | 'heuristic_uncalibrated' | 'not_applicable' | 'unavailable';
  detectionScore?: number | null;
  alignmentScore?: number | null;
  visualCorroboration?: string | null;
}

export interface UnifiedEvidence {
  evidenceId: string;
  evidenceType: string;
  detector: string;
  summary: string;
  baselineSnippet?: string;
  targetSnippet?: string;
  artifactRef?: string;
}

export interface UnifiedDifference {
  diffId: string;
  category: string;
  changeType: string;
  severity: UnifiedSeverity;
  title: string;
  description: string;
  baselineValue: string;
  targetValue: string;
  location: UnifiedLocation;
  provenance: UnifiedProvenance;
  confidence: UnifiedConfidence;
  reviewStatus: UnifiedReviewStatus;
  reviewNote: string;
  noiseTier?: string;
  evidences: UnifiedEvidence[];
}

export interface UnifiedCoverageLedger {
  completeness: 'complete' | 'partial' | 'incomplete' | 'unknown';
  isComplete: boolean;
  inspectedUnits?: number;
  totalUnits?: number;
  uninspectedRegions: Array<Record<string, unknown>>;
  channels: Record<string, unknown>;
  limitations: string[];
}

export interface AlignedLineRow {
  type: 'equal' | 'delete' | 'insert' | 'replace';
  baselineLine: number | null;
  targetLine: number | null;
  baselineText: string;
  targetText: string;
  baselineSpans?: Array<{ start: number; end: number; type: string }>;
  targetSpans?: Array<{ start: number; end: number; type: string }>;
  movedToLine?: number;
  movedFromLine?: number;
}

export interface TextExtensionPayload {
  compareMode: string;
  options: Record<string, unknown>;
  encoding: {
    baseline: string;
    target: string;
    baselineBom: boolean;
    targetBom: boolean;
    baselineNewline: string;
    targetNewline: string;
  };
  stats: Record<string, number>;
  moves: Array<{ baselineLine: number; targetLine: number; text: string }>;
  alignedRows: AlignedLineRow[];
  previewTruncated?: boolean;
  totalAlignedRows?: number;
}

export interface StructuredExtensionPayload {
  subformat: 'json' | 'xml' | 'yaml' | 'csv';
  options?: Record<string, unknown>;
  treeNodes?: Array<{
    path: string;
    pointer?: string;
    depth: number;
    status: string;
    baselineType?: string;
    targetType?: string;
    baselineValue: string;
    targetValue: string;
    namespaceUri?: string;
  }>;
  columns?: string[];
  baselineColumns?: string[];
  targetColumns?: string[];
  delimiter?: { baseline: string; target: string };
  matchStrategy?: string;
  primaryKey?: string[];
  previewRows?: Array<{
    status: string;
    recordKey: string;
    baselineRow: number | null;
    targetRow: number | null;
    baseline: Record<string, string>;
    target: Record<string, string>;
    changedColumns: string[];
  }>;
  previewTruncated?: boolean;
  declaration?: { baseline: Record<string, string>; target: Record<string, string> };
  documentCount?: { baseline: number; target: number };
  duplicateKeys?: { baseline: Array<Record<string, unknown>>; target: Array<Record<string, unknown>> };
  stats: Record<string, unknown>;
  rawAlignedRows: AlignedLineRow[];
}

export interface ImageExtensionPayload {
  compareMode: string;
  options: Record<string, unknown>;
  metrics: {
    byteIdentical: boolean;
    pixelBackend: string;
    diffPixelCount?: number;
    totalPixelCount?: number;
    diffPixelRatio: number | null;
    meanAbsError: number | null;
    psnrDb: number | null;
    ssim: number | null;
    dhashDistance: number | null;
    diffRegionCount: number;
  };
  diffRegions: Array<{
    x: number;
    y: number;
    width: number;
    height: number;
    bbox: number[];
    areaRatio: number;
    cellCount: number;
  }>;
  baselineDataUri?: string | null;
  targetDataUri?: string | null;
  heatmapDataUri?: string | null;
  ocr?: Record<string, unknown> | null;
}

export interface MarkdownExtensionPayload {
  compareMode: string;
  options: Record<string, unknown>;
  sourceIdentical: boolean;
  renderedIdentical: boolean;
  sourceStats: Record<string, number>;
  sourceAlignedRows: AlignedLineRow[];
  structuralNodes: Array<{
    status: string;
    nodeType: string;
    sectionPath: string;
    baselineLine: number | null;
    targetLine: number | null;
    baselineText: string;
    targetText: string;
  }>;
  headings: {
    baseline: Array<{ level: number; renderedText: string; lineStart: number; sectionPath: string }>;
    target: Array<{ level: number; renderedText: string; lineStart: number; sectionPath: string }>;
  };
  safeHtml: { baseline: string; target: string };
  sanitization: {
    baselineBlockedXss: number;
    targetBlockedXss: number;
    externalImagesBlocked: boolean;
  };
}

export interface CodeExtensionPayload {
  language: string;
  analysisCapability: 'native_ast' | 'structural_parser' | 'token_text_only';
  syntaxDegraded: boolean;
  compareMode: string;
  options: Record<string, unknown>;
  stats: Record<string, number>;
  astOutline: Array<{
    status: string;
    kind: string;
    name: string;
    baselineLine: number | null;
    targetLine: number | null;
    signature: string;
    logicChanged?: boolean;
    controlFlowChanged?: boolean;
  }>;
  alignedRows: AlignedLineRow[];
  previewTruncated?: boolean;
}

export interface UnifiedComparisonResult {
  protocolVersion: typeof UNIFIED_PROTOCOL_VERSION;
  taskId: string;
  sourceTable: string;
  sourceTaskId: string;
  formatFamily: FormatFamily;
  engineId: string;
  engineVersion: string;
  status: UnifiedTaskStatus;
  verdict: UnifiedVerdict;
  verdictLabel: string;
  statement: string;
  baselineArtifact?: Record<string, unknown>;
  targetArtifact?: Record<string, unknown>;
  summary?: Record<string, unknown>;
  coverage: UnifiedCoverageLedger;
  differences: UnifiedDifference[];
  reviews?: Record<string, { status: UnifiedReviewStatus; note?: string; updatedAt?: string }>;
  createdAt?: string | null;
  updatedAt?: string | null;
  finishedAt?: string | null;
  errorMessage?: string;
  extensions: {
    pdf?: { formatFamily: 'pdf'; schemaVersion: string; payload: PdfCompareTask };
    text?: { formatFamily: 'text'; schemaVersion: string; payload: TextExtensionPayload };
    structured_data?: { formatFamily: 'structured_data'; schemaVersion: string; payload: StructuredExtensionPayload };
    image?: { formatFamily: 'image'; schemaVersion: string; payload: ImageExtensionPayload };
    markdown?: { formatFamily: 'markdown'; schemaVersion: string; payload: MarkdownExtensionPayload };
    code?: { formatFamily: 'code'; schemaVersion: string; payload: CodeExtensionPayload };
  };
}

export interface UnifiedTaskSummaryItem {
  taskId: string;
  sourceTable: string;
  sourceTaskId: string;
  formatFamily: FormatFamily;
  engineId: string;
  engineVersion: string;
  compareMode: string;
  status: UnifiedTaskStatus;
  verdict: UnifiedVerdict;
  baselineFileName: string;
  targetFileName: string;
  createdBy: string;
  createdAt?: string | null;
  updatedAt?: string | null;
  finishedAt?: string | null;
  errorMessage?: string;
}

export interface FormatDetectionFileResult {
  formatFamily: string;
  subformat?: string | null;
  mimeType: string;
  extension: string;
  detectedBy: string;
  confidence: string;
  sizeBytes: number;
  supported: boolean;
  warnings: string[];
  spoofingDetected: boolean;
  spoofingReason?: string | null;
}

export interface FormatDetectResponse {
  protocolVersion: string;
  baseline: FormatDetectionFileResult;
  target: FormatDetectionFileResult | null;
  compatible: boolean;
  matchedEngine: EngineCapabilityDescriptor | null;
}

export interface FormatCapabilityDescriptor {
  formatFamily: string;
  displayName: string;
  extensions: string[];
  mimeTypes?: string[];
  maxFileBytes?: number;
  plannedPhase?: string;
  active: boolean;
}

export interface EngineCapabilityDescriptor {
  engineId: string;
  engineVersion: string;
  displayName: string;
  formatFamilies: string[];
  resourceProfile: string;
  supportsAsync: boolean;
  supportsCancel: boolean;
  supportsReview: boolean;
  supportsVisualOverlay: boolean;
  supportsCoreFieldMatrix: boolean;
  allowedCompareModes: string[];
  allowedDocumentTypes: string[];
  protocolVersion: string;
  extraCapabilities?: Record<string, unknown>;
}

export interface PlatformCapabilitiesResponse {
  protocolVersion: string;
  activeFormats: FormatCapabilityDescriptor[];
  plannedFormats: FormatCapabilityDescriptor[];
  engines: EngineCapabilityDescriptor[];
}

export const DEFAULT_PHASE1_CAPABILITIES: PlatformCapabilitiesResponse = {
  protocolVersion: UNIFIED_PROTOCOL_VERSION,
  activeFormats: [
    { formatFamily: 'pdf', displayName: 'PDF 文档', extensions: ['.pdf'], mimeTypes: ['application/pdf'], maxFileBytes: 40 * 1024 * 1024, active: true },
    { formatFamily: 'image', displayName: '图像文件 (PNG / JPEG / BMP / TIFF / WebP)', extensions: ['.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff', '.webp'], maxFileBytes: 40 * 1024 * 1024, active: true },
    { formatFamily: 'text', displayName: '纯文本 (TXT / LOG)', extensions: ['.txt', '.log'], maxFileBytes: 20 * 1024 * 1024, active: true },
    { formatFamily: 'markdown', displayName: 'Markdown 文档', extensions: ['.md', '.markdown'], maxFileBytes: 20 * 1024 * 1024, active: true },
    { formatFamily: 'structured_data', displayName: '结构化数据 (JSON / XML / YAML / CSV)', extensions: ['.json', '.xml', '.yaml', '.yml', '.csv', '.tsv'], maxFileBytes: 20 * 1024 * 1024, active: true },
    { formatFamily: 'code', displayName: '多语言源代码', extensions: ['.py', '.java', '.js', '.ts', '.tsx', '.sql', '.html', '.css', '.sh', '.c', '.cpp', '.go', '.rs'], maxFileBytes: 20 * 1024 * 1024, active: true },
  ],
  plannedFormats: [],
  engines: [
    { engineId: 'pdf_v31', engineVersion: 'engine-v3.1-recovery-rc1', displayName: 'IntelliDiff 高精度 PDF 双版比对引擎 (v3.1)', formatFamilies: ['pdf'], resourceProfile: 'heavy_isolated_subprocess', supportsAsync: true, supportsCancel: true, supportsReview: true, supportsVisualOverlay: true, supportsCoreFieldMatrix: true, allowedCompareModes: ['standard', 'native_roi_fast', 'strict_full_raster'], allowedDocumentTypes: ['auto', 'generic_doc', 'policy_contract', 'product_manual'], protocolVersion: UNIFIED_PROTOCOL_VERSION },
    { engineId: 'image_v1', engineVersion: '2.0.0', displayName: '图像视觉专业对比引擎', formatFamilies: ['image'], resourceProfile: 'medium_worker', supportsAsync: false, supportsCancel: false, supportsReview: true, supportsVisualOverlay: true, supportsCoreFieldMatrix: false, allowedCompareModes: ['strict_pixel', 'visual_content', 'aligned_visual', 'ocr_text'], allowedDocumentTypes: ['auto'], protocolVersion: UNIFIED_PROTOCOL_VERSION },
    { engineId: 'text_v1', engineVersion: '2.0.0', displayName: '纯文本专业对比引擎 (TXT / LOG)', formatFamilies: ['text'], resourceProfile: 'light_inline', supportsAsync: false, supportsCancel: false, supportsReview: true, supportsVisualOverlay: false, supportsCoreFieldMatrix: false, allowedCompareModes: ['strict', 'normalized', 'paragraph'], allowedDocumentTypes: ['auto'], protocolVersion: UNIFIED_PROTOCOL_VERSION },
    { engineId: 'markdown_v1', engineVersion: '2.0.0', displayName: 'Markdown 文档专业对比引擎', formatFamilies: ['markdown'], resourceProfile: 'light_inline', supportsAsync: false, supportsCancel: false, supportsReview: true, supportsVisualOverlay: false, supportsCoreFieldMatrix: false, allowedCompareModes: ['comprehensive', 'source_only', 'structural', 'rendered'], allowedDocumentTypes: ['auto'], protocolVersion: UNIFIED_PROTOCOL_VERSION },
    { engineId: 'structured_v1', engineVersion: '2.0.0', displayName: '结构化数据专业对比引擎 (JSON / XML / YAML / CSV)', formatFamilies: ['structured_data'], resourceProfile: 'light_inline', supportsAsync: false, supportsCancel: false, supportsReview: true, supportsVisualOverlay: false, supportsCoreFieldMatrix: false, allowedCompareModes: ['standard', 'strict', 'semantic'], allowedDocumentTypes: ['auto', 'json', 'xml', 'yaml', 'csv'], protocolVersion: UNIFIED_PROTOCOL_VERSION },
    { engineId: 'code_v1', engineVersion: '2.0.0', displayName: '多语言源代码专业对比引擎', formatFamilies: ['code'], resourceProfile: 'light_inline', supportsAsync: false, supportsCancel: false, supportsReview: true, supportsVisualOverlay: false, supportsCoreFieldMatrix: false, allowedCompareModes: ['standard', 'ignore_comments', 'ignore_format', 'ast_structural'], allowedDocumentTypes: ['auto'], protocolVersion: UNIFIED_PROTOCOL_VERSION },
  ],
};

function normalizeStatus(raw: string | undefined): UnifiedTaskStatus {
  const s = (raw || '').trim().toLowerCase();
  if (s === 'completed' || s === 'done' || s === 'succeeded') return 'succeeded';
  if (s === 'running' || s === 'processing') return 'running';
  if (s === 'cancelled' || s === 'canceled') return 'cancelled';
  if (s === 'failed' || s === 'error') return 'failed';
  return 'queued';
}

function normalizeSeverity(raw: string | undefined): UnifiedSeverity {
  const s = (raw || '').trim().toLowerCase();
  if (s === 'critical' || s === 'fatal') return 'critical';
  if (s === 'high') return 'high';
  if (s === 'medium' || s === 'major') return 'medium';
  if (s === 'low' || s === 'minor') return 'low';
  if (s === 'info') return 'info';
  return 'medium';
}

export function normalizeUnifiedReviewStatus(raw: string | undefined): UnifiedReviewStatus {
  const s = (raw || '').trim().toLowerCase();
  if (s === 'confirmed') return 'confirmed';
  if (s === 'exempted') return 'exempted';
  if (s === 'false_positive' || s === 'rejected') return 'false_positive';
  if (s === 'ignored') return 'ignored';
  return 'pending';
}

function normalizeVerdict(task: PdfCompareTask, status: UnifiedTaskStatus): { verdict: UnifiedVerdict; label: string } {
  if (status === 'failed') return { verdict: 'INCOMPLETE', label: '无法判定' };
  if (status === 'cancelled') return { verdict: 'INCOMPLETE', label: '已取消' };
  if (status === 'queued' || status === 'running') return { verdict: 'INCOMPLETE', label: '比对中' };

  const candidates = [task.finalVerdict, task.standardVerdict, task.verdict];
  for (const c of candidates) {
    const text = (c || '').trim();
    if (!text) continue;
    const upper = text.toUpperCase();
    if (upper === 'PASS' || upper === 'CONSISTENT' || text === '一致') {
      return { verdict: 'PASS', label: '一致' };
    }
    if (upper === 'FAIL' || upper === 'HAS_DIFFERENCES' || text === '不一致' || text === '存在差异' || text === '存在异常') {
      return { verdict: 'FAIL', label: '不一致' };
    }
    if (upper === 'REVIEW_REQUIRED' || upper === 'NEEDS_REVIEW' || text === '需复核' || text === '待复核') {
      return { verdict: 'REVIEW_REQUIRED', label: '需复核' };
    }
    if (upper === 'INCOMPLETE' || upper === 'INDETERMINATE' || text === '无法判定') {
      return { verdict: 'INCOMPLETE', label: '无法判定' };
    }
  }
  return { verdict: 'INCOMPLETE', label: '无法判定' };
}

function normalizeBbox(
  box:
    | { x0: number; y0: number; x1: number; y1: number }
    | number[]
    | null
    | undefined
): number[] | undefined {
  if (!box) return undefined;
  if (Array.isArray(box)) {
    if (box.length === 4 && box.every((v) => typeof v === 'number' && Number.isFinite(v))) {
      return [box[0], box[1], box[2], box[3]];
    }
    return undefined;
  }
  if (
    typeof box === 'object' &&
    typeof box.x0 === 'number' &&
    typeof box.y0 === 'number' &&
    typeof box.x1 === 'number' &&
    typeof box.y1 === 'number' &&
    Number.isFinite(box.x0) &&
    Number.isFinite(box.y0) &&
    Number.isFinite(box.x1) &&
    Number.isFinite(box.y1)
  ) {
    return [box.x0, box.y0, box.x1, box.y1];
  }
  return undefined;
}

function extractCoverageLedger(task: PdfCompareTask, status: UnifiedTaskStatus): UnifiedCoverageLedger {
  const summary = task.summary as Record<string, unknown> | undefined;
  const rawCov = (summary?.coverage ?? {}) as Record<string, unknown>;
  const rawCovComp = summary?.coverageCompleteness;

  const uninspected: Array<Record<string, unknown>> = [];
  const seen = new Set<string>();
  const appendRegion = (item: unknown) => {
    if (!item || typeof item !== 'object') return;
    const rec = item as Record<string, unknown>;
    const key = JSON.stringify(rec);
    if (!seen.has(key)) {
      seen.add(key);
      uninspected.push(rec);
    }
  };
  if (Array.isArray(task.uninspectedRegions)) {
    task.uninspectedRegions.forEach(appendRegion);
  }
  if (Array.isArray(rawCov.uninspectedRegions)) {
    rawCov.uninspectedRegions.forEach(appendRegion);
  }
  if (rawCovComp && typeof rawCovComp === 'object' && !Array.isArray(rawCovComp)) {
    const compObj = rawCovComp as Record<string, unknown>;
    if (Array.isArray(compObj.uninspectedRegions)) {
      compObj.uninspectedRegions.forEach(appendRegion);
    }
  }

  let completeness: UnifiedCoverageLedger['completeness'] = 'unknown';
  let isComplete = false;

  if (status !== 'succeeded' || Boolean((task.error || '').trim())) {
    completeness = 'incomplete';
    isComplete = false;
  } else if (rawCovComp && typeof rawCovComp === 'object' && !Array.isArray(rawCovComp)) {
    const compObj = rawCovComp as Record<string, unknown>;
    const passEligible = compObj.passEligible;
    const blockingCount = Number(compObj.blockingUninspectedCount ?? 0) || 0;
    const unknownCount = Number(compObj.unknownScopeCount ?? 0) || 0;
    const rawState = String(compObj.completeness || compObj.status || '').trim().toLowerCase();

    if (passEligible === true && blockingCount === 0 && unknownCount === 0 && uninspected.length === 0) {
      completeness = 'complete';
      isComplete = true;
    } else if (blockingCount > 0 || rawState === 'incomplete') {
      completeness = 'incomplete';
      isComplete = false;
    } else if (passEligible === false || unknownCount > 0 || uninspected.length > 0 || rawState === 'partial') {
      completeness = uninspected.length > 0 && blockingCount > 0 ? 'incomplete' : 'partial';
      isComplete = false;
    } else if (rawState === 'complete' && uninspected.length === 0) {
      completeness = 'complete';
      isComplete = true;
    }
  } else {
    const rawStr = String(
      typeof rawCovComp === 'string' ? rawCovComp : rawCov.completeness || ''
    )
      .trim()
      .toLowerCase();
    if ((rawStr === 'complete' || rawStr === 'full' || rawStr === 'ok') && uninspected.length === 0) {
      completeness = 'complete';
      isComplete = true;
    } else if (rawStr === 'partial') {
      completeness = 'partial';
      isComplete = false;
    } else if (rawStr === 'incomplete' || uninspected.length > 0) {
      completeness = 'incomplete';
      isComplete = false;
    }
  }

  const totalPages = Math.max(
    Number(summary?.oldPageCount ?? 0) || 0,
    Number(summary?.newPageCount ?? 0) || 0
  );
  const matchedPages = Number(summary?.matchedPages ?? 0) || 0;
  const inspectedUnits =
    totalPages > 0 ? Math.min(totalPages, matchedPages || totalPages) : undefined;

  const channels: Record<string, unknown> = { ...rawCov };
  if (rawCovComp && typeof rawCovComp === 'object' && !Array.isArray(rawCovComp)) {
    const compObj = rawCovComp as Record<string, unknown>;
    if (compObj.byModule && typeof compObj.byModule === 'object') {
      channels.byModule = compObj.byModule;
    }
  }

  return {
    completeness,
    isComplete,
    inspectedUnits,
    totalUnits: totalPages > 0 ? totalPages : undefined,
    uninspectedRegions: uninspected,
    channels,
    limitations: Array.isArray(task.limitations) ? task.limitations : [],
  };
}

/**
 * Display-only lossless frontend adapter mapping an existing `PdfCompareTask` to `UnifiedComparisonResult`.
 * Mirrors `backend/app/services/compare_platform/protocol.py`, preserves Fail-Closed invariants,
 * and never fabricates missing confidence scores.
 */
export function adaptPdfTaskToUnifiedResult(task: PdfCompareTask): UnifiedComparisonResult {
  const status = normalizeStatus(task.status);
  const engineVersion = task.engineVersion || 'engine-v3.1-recovery-rc1';
  const coverage = extractCoverageLedger(task, status);
  const hasError = Boolean((task.error || '').trim());

  let { verdict, label } = normalizeVerdict(task, status);
  // Strict Fail-Closed guard (mirrors protocol.py):
  // PASS is forbidden unless status === 'succeeded', no error, coverage is explicitly complete,
  // and no uninspected regions exist.
  if (
    verdict === 'PASS' &&
    (status !== 'succeeded' ||
      hasError ||
      !coverage.isComplete ||
      coverage.completeness !== 'complete' ||
      coverage.uninspectedRegions.length > 0)
  ) {
    if (status !== 'succeeded' || hasError || coverage.completeness === 'incomplete') {
      verdict = 'INCOMPLETE';
      label = '无法判定';
    } else {
      verdict = 'REVIEW_REQUIRED';
      label = '需复核';
    }
  }

  const differences: UnifiedDifference[] = (task.diffs || []).map((d, idx) => {
    const diffId = d.id || `pdf-diff-${idx + 1}`;
    const normOldBbox = normalizeBbox(d.oldBBoxPdf as Parameters<typeof normalizeBbox>[0]);
    const normNewBbox = normalizeBbox(d.newBBoxPdf as Parameters<typeof normalizeBbox>[0]);
    const hasBbox = Boolean(normOldBbox || normNewBbox);
    const side: UnifiedLocation['side'] =
      d.oldPage != null && d.newPage != null ? 'both' : d.oldPage != null ? 'baseline' : 'target';
    const rawScore = typeof d.confidence === 'number' && Number.isFinite(d.confidence) ? d.confidence : null;
    const reviewEntry = task.reviews?.[diffId];
    const reviewStatus = normalizeUnifiedReviewStatus(reviewEntry?.status);
    const desc = typeof d.evidence?.reason === 'string' ? d.evidence.reason : '';

    return {
      diffId,
      category: d.diffType || 'text',
      changeType: d.method || d.diffType || 'modified',
      severity: normalizeSeverity(d.risk),
      title: d.fieldLabel || d.diffType || '差异项',
      description: desc,
      baselineValue: d.oldText || '',
      targetValue: d.newText || '',
      location: {
        side,
        locationType: hasBbox ? 'pdf_bbox' : d.oldPage || d.newPage ? 'pdf_page' : 'document',
        page: d.oldPage ?? undefined,
        targetPage: d.newPage ?? undefined,
        bbox: normOldBbox,
        targetBbox: normNewBbox,
      },
      provenance: {
        engineId: 'pdf_v31',
        engineVersion,
        detector: d.method || 'pdf_v31',
        channel: d.diffType || 'pdf',
        evidenceIds: d.evidenceIds,
      },
      confidence: {
        score: rawScore,
        calibrationStatus: rawScore != null ? 'heuristic_uncalibrated' : 'unavailable',
      },
      reviewStatus,
      reviewNote: reviewEntry?.note || '',
      noiseTier: d.noiseTier,
      evidences: [
        {
          evidenceId: `ev-${diffId}`,
          evidenceType: hasBbox ? 'bbox_ref' : 'text_snippet',
          detector: d.method || 'pdf_v31',
          summary: desc || d.fieldLabel || d.diffType || '',
          baselineSnippet: d.oldText || undefined,
          targetSnippet: d.newText || undefined,
        },
      ],
    };
  });

  return {
    protocolVersion: UNIFIED_PROTOCOL_VERSION,
    taskId: task.id,
    sourceTable: 'pdf_compare_tasks',
    sourceTaskId: task.id,
    formatFamily: 'pdf',
    engineId: 'pdf_v31',
    engineVersion,
    status,
    verdict,
    verdictLabel: label,
    statement: task.statement || '',
    coverage,
    differences,
    extensions: {
      pdf: {
        formatFamily: 'pdf',
        schemaVersion: task.coverageContractVersion || 'coverage-contract-v3.1',
        payload: task,
      },
    },
  };
}

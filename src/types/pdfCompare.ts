export type PdfCompareVerdict = '一致' | '存在异常' | '需复核' | '无法判定';

export type PdfCompareDiffType =
  | 'business_content'
  | 'text'
  | 'numeric'
  | 'table_data'
  | 'graphic'
  | 'qr'
  | 'page_structure'
  | 'layout'
  | 'technical'
  | 'pdf_object'
  | 'undetermined';

export type DocumentTypeOption = 'auto' | 'policy_contract' | 'product_manual' | 'generic_doc';

export type PdfVerificationMode = 'tolerant' | 'strict';

export type PdfDocumentProfileOption =
  | 'none'
  | 'insurance_policy_b5_landscape'
  | 'a4_portrait'
  | 'a4_landscape'
  | 'product_manual'
  | 'policy_endorsement';

export interface PdfBBoxPct {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface PdfBBoxPdf {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

export interface PdfCompareFile {
  name: string;
  size: number;
  sha256: string;
  pageCount: number;
  pdfVersion: string;
}

export interface PdfCompareCoverage {
  text: string;
  tables: string;
  vectors: string;
  images: string;
  visual: string;
  ocr: string;
  qr: string;
  objects?: string;
  integrity?: string;
  notes: string[];
}

export interface PdfPageMatchCandidate {
  oldPage?: number | null;
  newPage?: number | null;
  score?: number | null;
  textScore?: number | null;
  anchorScore?: number | null;
  visualScore?: number | null;
}

export interface PdfPageMatch {
  relation: string;
  oldPages: number[];
  newPages: number[];
  oldPage: number | null;
  newPage: number | null;
  score: number | null;
  confident: boolean;
  needsReview: boolean;
  reason: string;
  mappingStatus?:
    | 'confirmed'
    | 'confirmed_via_fallback'
    | 'page_added'
    | 'page_missing'
    | 'page_reordered'
    | 'split_or_merge'
    | 'ambiguous_manual_review'
    | 'unreadable'
    | string;
  mappingTrack?: string;
  fallbackAttempted?: string;
  topCandidates?: PdfPageMatchCandidate[];
  crossRepresentation?: boolean;
}

export interface PdfPageMappingSummary {
  totalPairs: number;
  confirmedCount: number;
  fallbackConfirmedCount: number;
  reorderedCount: number;
  addedCount: number;
  missingCount: number;
  splitMergeCount: number;
  ambiguousCount: number;
  unreadableCount: number;
  fallbackTracks?: Record<string, number>;
  uncertainDetails?: Array<{
    oldPages?: number[];
    newPages?: number[];
    score?: number | null;
    mappingStatus?: string;
    fallbackAttempted?: string;
    reason?: string;
    topCandidates?: PdfPageMatchCandidate[];
  }>;
}

export type PdfDiffNoiseTier =
  | 'critical'
  | 'substantive'
  | 'review'
  | 'informational'
  | 'noise';

export interface PdfLlmSemanticHint {
  label: 'SUBSTANTIVE' | 'SEMANTIC_EQUIVALENT' | 'UNCERTAIN';
  rationale: string;
  authoritative: false;
  cached?: boolean;
}

export interface PdfExtraBoxRef {
  page: number;
  bbox: PdfBBoxPct | null;
  bboxPdf: PdfBBoxPdf | null;
}

export interface PdfCompareDiff {
  id: string;
  diffType: PdfCompareDiffType;
  risk: 'high' | 'medium' | 'low';
  noiseTier?: PdfDiffNoiseTier;
  cardId?: string;
  confidence: number;
  needsReview: boolean;
  oldPage: number | null;
  newPage: number | null;
  oldText: string;
  newText: string;
  oldBBox: PdfBBoxPct | null;
  newBBox: PdfBBoxPct | null;
  oldBBoxPdf: PdfBBoxPdf | null;
  newBBoxPdf: PdfBBoxPdf | null;
  oldCharBBoxes?: PdfBBoxPct[];
  newCharBBoxes?: PdfBBoxPct[];
  oldCharBBoxesPdf?: PdfBBoxPdf[];
  newCharBBoxesPdf?: PdfBBoxPdf[];
  oldExtraBoxes?: PdfExtraBoxRef[];
  newExtraBoxes?: PdfExtraBoxRef[];
  llmSemanticHint?: PdfLlmSemanticHint;
  evidenceIds?: string[];
  fieldKey?: string;
  fieldLabel?: string;
  method: string;
  evidence: Record<string, unknown>;
}

export interface PdfDiffCardInlineOp {
  op: 'equal' | 'delete' | 'insert';
  text: string;
}

export interface PdfDiffCard {
  cardId: string;
  diffIds: string[];
  primaryDiffId: string;
  diffType: PdfCompareDiffType;
  risk: 'high' | 'medium' | 'low';
  noiseTier: PdfDiffNoiseTier;
  needsReview: boolean;
  oldPage: number | null;
  newPage: number | null;
  oldText: string;
  newText: string;
  oldBBox: PdfBBoxPct | null;
  newBBox: PdfBBoxPct | null;
  oldCharBBoxes?: PdfBBoxPct[];
  newCharBBoxes?: PdfBBoxPct[];
  inlineOps?: PdfDiffCardInlineOp[];
  memberCount: number;
  llmSemanticHint?: PdfLlmSemanticHint;
}

export interface PdfLayoutHealthFinding {
  kind: string;
  subkind?: string;
  page: number;
  bbox: number[];
  text: string;
  overlapRatio?: number;
  overflowPt?: number;
}

export interface PdfLayoutHealthSummary {
  oldCount: number;
  newCount: number;
  newAccidentsCount: number;
  findings?: PdfLayoutHealthFinding[];
}

export interface PdfVisualPage {
  oldPage: number;
  newPage: number;
  ssimBefore?: number;
  ssimAfter?: number;
  meanAbsDiffBefore?: number;
  meanAbsDiffAfter?: number;
  shiftDx?: number;
  shiftDy?: number;
  heatmapBefore?: string;
  heatmapAfter?: string;
  error?: string;
}

export interface PdfPolicyInfo {
  policyId: string;
  policyVersion?: string;
  displayName?: string;
  detectionConfidence?: number;
  detectedBy?: string;
}

export interface PdfDocumentIdentity {
  documentType: string;
  documentKey: string;
  displayTitle?: string;
  policyNo?: string | null;
  issuerCode?: string;
  productCode?: string;
  versionTag?: string;
  confidence?: number;
}

export interface PdfLlmCluster {
  clusterId?: string;
  theme?: string;
  diffIds?: string[];
  explanation?: string;
}

export interface PdfLlmSuggestion {
  status?: string;
  claim?: string;
  quote?: string;
  side?: string;
  suggestedRisk?: string;
  quoteVerified?: boolean;
  authoritative?: boolean;
}

export interface PdfLlmConflict {
  diffId?: string;
  llmClaim?: string;
  deterministicRisk?: string;
  resolution?: string;
}

export interface PdfLlmAssistResult {
  enabled: boolean;
  status: string;
  mode?: string;
  model?: string;
  modelVersion?: string;
  calledAt?: string;
  elapsedMs?: number;
  summary?: string;
  clusters?: PdfLlmCluster[];
  diffNotes?: Record<string, string>;
  suggestions?: PdfLlmSuggestion[];
  extractedCheckCandidates?: Array<Record<string, unknown>>;
  conflicts?: PdfLlmConflict[];
  warnings?: string[];
  fallbackReason?: string;
}

export interface AiTokenUsage {
  supported: boolean;
  promptTokens: number | null;
  completionTokens: number | null;
  totalTokens: number | null;
  note?: string;
}

export interface AiInvocationRecord {
  id?: string;
  traceId: string;
  taskId?: string | null;
  requestId?: string;
  stage: string;
  stageLabel: string;
  provider?: string;
  model: string;
  domainCode?: string;
  sceneVersion?: string;
  endpoint?: string;
  endpointPath?: string;
  startedAt: string;
  finishedAt: string;
  elapsedMs: number;
  status: 'succeeded' | 'failed' | 'timeout' | 'skipped' | 'degraded_unconfigured' | string;
  httpStatus?: number | null;
  retryCount?: number;
  requestAttempts?: number;
  failureStage?: string;
  upstreamCode?: string;
  diagnosticHint?: string;
  tokenUsage?: AiTokenUsage;
  inputSummary?: string;
  outputSummary?: string;
  recognitionResult?: string;
  verdictConclusion?: string;
  adopted?: boolean | null;
  adoptionReason?: string;
  errorCode?: string;
  errorMessage?: string;
  operator?: string;
  persisted?: boolean;
  metadata?: Record<string, unknown>;
}

export interface AiTimelineEvent {
  id: string;
  timestamp: string;
  stage: string;
  stageLabel: string;
  role:
    | 'deterministic_engine'
    | 'traditional_ocr'
    | 'ai_suggestion'
    | 'ai_lifecycle'
    | 'system_verdict'
    | 'manual_confirmation'
    | string;
  engine: string;
  model?: string;
  verdict?: string;
  verdictCode?: string;
  summary: string;
  adopted?: boolean | null;
  adoptionReason?: string;
  traceId?: string;
}

export interface AiProcessingEngines {
  aiBaseUsed: boolean;
  aiBaseAttempted: boolean;
  traditionalOcrUsed: boolean;
  traditionalOcrEngine: string;
  traditionalOcrPages: number;
  ruleEngineUsed: boolean;
  visualEngineUsed: boolean;
  visualAuditMode: string;
  nativeFastPathPages: number;
  fullRasterPages: number;
  runtimeMode?: string;
}

export interface AiAdoptionSummary {
  adoptedCount: number;
  rejectedOrOverriddenCount: number;
  readOnlySuggestionCount: number;
  skippedOrDegradedCount: number;
}

export interface AiObservability {
  configured: boolean;
  executed: boolean;
  succeededCount: number;
  failedCount: number;
  totalCallsRecorded: number;
  totalElapsedMs: number;
  provider?: string;
  model: string;
  processingEngines: AiProcessingEngines;
  tokenSummary: AiTokenUsage;
  adoptionSummary: AiAdoptionSummary;
  calls: AiInvocationRecord[];
  timeline: AiTimelineEvent[];
}

export interface StageTimingsMs {
  extractMs?: number;
  ocrQrMs?: number;
  matchMs?: number;
  structuralDiffMs?: number;
  textDiffMs?: number;
  tableDiffMs?: number;
  graphicsDiffMs?: number;
  visualMs?: number;
  evidenceFusionMs?: number;
  policyMs?: number;
  llmAssistMs?: number;
  totalMs?: number;
  [key: string]: number | undefined;
}

export interface DifferenceEvent {
  eventId: string;
  category?: string;
  diffType?: string;
  risk?: 'high' | 'medium' | 'low' | string;
  noiseTier?: PdfDiffNoiseTier | string;
  title?: string;
  summary?: string;
  oldPage?: number | null;
  newPage?: number | null;
  oldText?: string;
  newText?: string;
  diffIds?: string[];
  evidenceIds?: string[];
  needsReview?: boolean;
  [key: string]: unknown;
}

export interface EvidenceRelation {
  relationId?: string;
  sourceEventId?: string;
  targetEventId?: string;
  sourceId?: string;
  targetId?: string;
  kind?: string;
  relation?: string;
  reason?: string;
  [key: string]: unknown;
}

export interface RawEvidenceItem {
  evidenceId?: string;
  eventId?: string;
  channel?: string;
  detector?: string;
  page?: number | null;
  summary?: string;
  payload?: unknown;
  [key: string]: unknown;
}

export interface UnresolvedConflict {
  conflictId?: string;
  eventId?: string;
  diffId?: string;
  kind?: string;
  reason?: string;
  detectors?: string[];
  [key: string]: unknown;
}

export interface CoverageCompleteness {
  contractVersion?: string;
  overallRatio?: number;
  contentCoverageRatio?: number;
  pixelCoverageRatio?: number;
  passEligible?: boolean;
  blockingUninspectedCount?: number;
  uninspectedRegions?: Array<Record<string, unknown>>;
  [key: string]: unknown;
}

export interface EngineBuildIdentity {
  engineVersion?: string;
  gitCommitSha?: string | null;
  buildTimestamp?: string;
  dirty?: boolean;
  configHash?: string;
  source?: string;
  manifestPath?: string | null;
  buildManifest?: Record<string, unknown> | null;
}

export interface EvidenceCollectionMeta {
  total?: number;
  inlineCount?: number;
  truncated?: boolean;
  nextOffset?: number | null;
  externalized?: boolean;
}

export interface EvidenceIntegrityRef {
  storage?: string;
  sha256?: string;
  compressedBytes?: number;
  rawBytes?: number;
  verified?: boolean;
}

export interface PdfCompareProgressStep {
  stage: string;
  label: string;
  status: 'running' | 'completed' | 'failed' | 'cancelled';
  message: string;
  percent: number;
  startedAt: string;
  updatedAt?: string;
  finishedAt?: string | null;
  elapsedMs?: number;
  updates?: string[];
}

export interface PdfCompareProgress {
  stage: string;
  label?: string;
  message: string;
  percent: number;
  progressSeq?: number;
  startedAt?: string;
  updatedAt?: string;
  elapsedMs?: number;
  steps?: PdfCompareProgressStep[];
}

export interface PdfCompareTask {
  id: string;
  status: string;
  verdict: PdfCompareVerdict;
  verdictCode?: string;
  standardVerdict?: string;
  finalVerdict?: 'PASS' | 'FAIL' | 'REVIEW_REQUIRED' | 'INCOMPLETE' | string;
  coreFieldVerdict?: string;
  documentVerdict?: string;
  verdictReasons?: string[];
  engineVersion?: string;
  coverageContractVersion?: string;
  irSchemaVersion?: string;
  buildIdentity?: EngineBuildIdentity;
  visualAuditMode?: 'native_roi_fast' | 'strict_full_raster' | 'strict_deterministic_v0_v3' | string;
  verificationMode?: PdfVerificationMode | string;
  documentProfile?: PdfDocumentProfileOption | string;
  strategyVersion?: string;
  documentSpecReport?: {
    profile?: Record<string, unknown>;
    compliant?: boolean;
    specViolationCount?: number;
    geometryMismatchPages?: number;
    [key: string]: unknown;
  };
  visualPrecisionTelemetry?: Record<string, unknown>;
  documentType?: string;
  policyInfo?: PdfPolicyInfo;
  documentIdentity?: PdfDocumentIdentity;
  coreChecks?: Array<{
    fieldKey: string;
    fieldLabel: string;
    xmlValue?: string;
    oldPdfValue: string;
    newPdfValue: string;
    oldPage?: number | null;
    newPage?: number | null;
    status: string;
    note?: string;
  }>;
  llmAssist?: PdfLlmAssistResult;
  aiObservability?: AiObservability;
  stageTimingsMs?: StageTimingsMs;
  statement: string;
  progress?: PdfCompareProgress;
  createdAt: string;
  finishedAt: string | null;
  durationMs?: number | null;
  oldFile: PdfCompareFile;
  newFile: PdfCompareFile;
  summary: {
    oldPageCount: number;
    newPageCount: number;
    matchedPages: number;
    addedPages: number;
    missingPages: number;
    splitMergeCandidates: number;
    diffCount: number;
    rawDiffCount?: number;
    eventCount?: number;
    distinctEventCount?: number;
    highRiskCount: number;
    reviewCount: number;
    pageMappingSummary?: PdfPageMappingSummary;
    fastPathAudit?: {
      fileByteIdentical?: boolean;
      specChecked?: boolean;
      specCompliant?: boolean;
      integrityStatus?: string;
      objectsStatus?: string;
    };
    coverage: PdfCompareCoverage;
    coverageCompleteness?: CoverageCompleteness | Record<string, unknown> | string;
    logicalTables?: {
      logicalMode?: boolean;
      oldLogicalCount?: number;
      newLogicalCount?: number;
      stitchedLogicalCount?: number;
      matchedLogicalCount?: number;
      matchedPairs?: Array<Record<string, unknown>>;
    };
    globalReflow?: {
      windowCount?: number;
      windows?: Array<Record<string, unknown>>;
    };
    visualAudit?: {
      mode?: string;
      nativeRoiVerifiedPages?: number;
      fullRasterPages?: number;
    };
    noiseBreakdown?: Record<string, number>;
    layoutHealth?: {
      oldCount: number;
      newCount: number;
      newAccidentsCount: number;
    };
  };
  pageMatches: PdfPageMatch[];
  diffs: PdfCompareDiff[];
  diffCards?: PdfDiffCard[];
  differenceEvents?: DifferenceEvent[];
  evidenceRelations?: EvidenceRelation[];
  rawEvidences?: RawEvidenceItem[];
  unresolvedConflicts?: UnresolvedConflict[];
  evidenceMeta?: {
    rawEvidences?: EvidenceCollectionMeta;
    evidenceRelations?: EvidenceCollectionMeta;
  };
  evidenceIntegrity?: EvidenceIntegrityRef | null;
  layoutHealth?: PdfLayoutHealthSummary;
  uninspectedRegions?: Array<Record<string, unknown>>;
  visualPages?: PdfVisualPage[];
  limitations: string[];
  error: string;
  reviews: Record<string, { status: string; note: string; updatedAt: string }>;
}

export const DIFF_TYPE_LABEL: Record<PdfCompareDiffType, string> = {
  business_content: '业务内容差异',
  text: '文字差异',
  numeric: '数值差异',
  table_data: '表格数据差异',
  graphic: '图形差异',
  qr: '二维码差异',
  page_structure: '页面结构差异',
  layout: '版面差异',
  technical: '技术性差异',
  pdf_object: 'PDF 对象差异',
  undetermined: '无法判定',
};

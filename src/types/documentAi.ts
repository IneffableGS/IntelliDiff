export type DocumentAIMode = 'off' | 'shadow' | 'assist';
export type DocumentAIProfile = 'lightweight' | 'vl';
export type DocumentAIStatusCode =
  | 'ok'
  | 'disabled'
  | 'batch_blocked'
  | 'ai_unavailable'
  | 'ai_timeout'
  | 'ai_partial'
  | 'profile_mismatch'
  | 'circuit_open'
  | 'queue_full'
  | 'server_busy'
  | 'state_store_error'
  | 'input_rejected';

export interface DocumentAIContractVerification {
  verified: boolean;
  reason: string;
  expectedFingerprint: string;
  fieldMappingVersion?: string;
  coordinateSpec?: string;
  verifiedProfile?: string;
  verifiedModelVersion?: string;
  verifiedSampleSha256?: string;
  verifiedRecordId?: string;
  verifiedFingerprint?: string;
  verifiedAt?: string;
}

export interface DocumentAIConfigPublic {
  enabled: boolean;
  configuredMode?: DocumentAIMode;
  mode: DocumentAIMode;
  modeDowngradedToShadow?: boolean;
  provider: string;
  configured: boolean;
  baseUrlConfigured: boolean;
  allowedHostsConfigured?: boolean;
  authConfigured: boolean;
  profile: DocumentAIProfile;
  modelVersion: string;
  batchAllowed: boolean;
  vlAllowedInSync: boolean;
  autoTriggerOnPdfComplete?: boolean;
  maxConcurrency: number;
  requestedMaxConcurrency?: number;
  concurrencyClampedWarning?: string;
  deprecatedConfigWarnings?: string[];
  connectTimeoutSeconds?: number;
  writeTimeoutSeconds?: number;
  poolTimeoutSeconds?: number;
  syncTotalBudgetSeconds?: number;
  queueMaxsize: number;
  maxPagesPerTask: number;
  maxImagePixels: number;
  maxPayloadBytes: number;
  maxResponseBytes?: number;
  healthTimeoutSeconds: number;
  healthProbeMinIntervalSeconds?: number;
  queueTimeoutSeconds: number;
  lightweightTimeoutSeconds: number;
  vlTimeoutSeconds: number;
  cbFailureThreshold: number;
  cbRecoverySeconds: number;
  cacheEnabled: boolean;
  cacheTtlSeconds: number;
  cacheMaxEntries: number;
  perfOptEnabled?: boolean;
  roiEnabled?: boolean;
  maxRoisPerPage?: number;
  maxRoiAreaRatio?: number;
  maxCallsPerTask?: number;
  adaptiveDpiEnabled?: boolean;
  baseDpi?: number;
  maxTaskExtraBudgetMs?: number;
  vlDiagnosticTimeoutSeconds?: number;
  persistentCacheEnabled?: boolean;
  cacheL2MaxEntries?: number;
  cacheMaxDiskMb?: number;
  singleFlightEnabled?: boolean;
  singleFlightWaitTimeoutSeconds?: number;
  verifiedOptionalParams?: string[];
  allowSkipLayoutOnSingleElement?: boolean;
  configHash: string;
  contractVerification?: DocumentAIContractVerification;
}

export interface DocumentAIHealthSnapshot {
  reachable: boolean;
  healthy: boolean;
  provider: string;
  endpointConfigured: boolean;
  activeProfile: string | null;
  expectedProfile: string | null;
  profileMatches: boolean | null;
  modelVersion: string;
  latencyMs: number | null;
  statusCode: number | null;
  error: string;
  checkedAt: string;
}

export interface DocumentAICircuitBreakerSnapshot {
  state: 'closed' | 'open' | 'half_open' | string;
  consecutiveFailures: number;
  failureThreshold: number;
  recoverySeconds: number;
  remainingSeconds: number;
  tripCount: number;
  lastFailureReason: string;
}

export interface DocumentAIAckIdleRecord {
  operator: string;
  reason: string;
  evidence: string;
  taskId?: string;
  ackedAt: string;
  wasUncertain?: boolean;
  previousReason?: string;
  previousRequestId?: string;
  previousIntegrityError?: string;
}

export interface DocumentAILimiterSnapshot {
  maxConcurrency: number;
  inFlight: number;
  inFlightDetail?: Record<string, unknown> | null;
  queueSize: number;
  queueMaxsize: number;
  remoteBusyUncertain: boolean;
  remoteBusyReason: string;
  remoteBusyRequestId?: string;
  remoteBusySince?: string;
  stateIntegrityError?: string;
  lastAckIdle?: DocumentAIAckIdleRecord | null;
  rejectedQueueFull: number;
  rejectedQueueTimeout: number;
  rejectedServerBusy: number;
  crossProcessLockConfigured: boolean;
}

export interface DocumentAICacheSnapshot {
  persistentEnabled?: boolean;
  l2Degraded?: boolean;
  l2Error?: string;
  entries: number;
  maxEntries: number;
  l2Entries?: number;
  l2MaxEntries?: number;
  l2PayloadBytes?: number;
  maxDiskBytes?: number;
  ttlSeconds: number;
  hits: number;
  l1Hits?: number;
  l2Hits?: number;
  misses: number;
  evictions: number;
  l1Evictions?: number;
  l2Evictions?: number;
  corruptionRecoveries?: number;
  estimatedSavedMs?: number;
  hitRatePct: number;
  tieredL2Entries?: number;
  tierStats?: Record<
    string,
    {
      hits: number;
      misses: number;
      l2Entries: number;
    }
  >;
}

export interface DocumentAISingleFlightSnapshot {
  activeFlights: number;
  activeFlightDetails?: Array<{
    flightId?: string;
    leaderRequestId?: string;
    waiterCount?: number;
    startedAt?: string;
  }>;
  leadersStarted: number;
  waitersJoined: number;
  coalescedSuccess: number;
  coalescedFailed: number;
  waitTimeouts: number;
}

export interface DocumentAIApiCapabilityParam {
  name: string;
  endpoint: string;
  valueType: string;
  defaultValue: unknown;
  verificationStatus: string;
  effectiveVerified?: boolean;
  safetyNote: string;
}

export interface DocumentAIApiCapabilitiesSnapshot {
  capabilitiesVersion: string;
  verifiedOptionalParams: string[];
  parameters: DocumentAIApiCapabilityParam[];
}

export interface DocumentAITelemetryAggregate {
  totals: {
    plannedNaiveCalls: number;
    plannedCalls: number;
    actualRemoteCalls: number;
    roiCalls: number;
    fullPageCalls: number;
    singleSideCalls: number;
    dualSideCalls: number;
    cacheHits: number;
    singleFlightCoalesced: number;
    checkpointResumedUnits: number;
    inputPixelsOriginal: number;
    inputPixelsSent: number;
    inputPixelReductionPct: number;
    remoteCallReductionFromPlannedPct: number;
    degradedUnits: number;
    usefulEvidenceBlocks: number;
  };
  latencyCalibrationByBucket?: Record<
    string,
    {
      sampleCount: number;
      minMs: number | null;
      maxMs: number | null;
      avgMs: number | null;
      p50Ms: number | null;
      p95Ms: number | null;
      uncertaintyNote: string;
    }
  >;
}

export interface DocumentAITraceEntry {
  requestId: string;
  taskId?: string | null;
  provider: string;
  profile: string;
  mode: string;
  status: string;
  ok: boolean;
  cacheHit: boolean;
  degraded: boolean;
  degradeReason: string;
  elapsedMs: number;
  receivedPages: number;
  expectedPages: number;
  at: string;
}

export interface DocumentAIObservabilitySnapshot {
  totalCalls: number;
  successCalls: number;
  failedCalls: number;
  successRatePct: number | null;
  latencyMs: {
    avg: number | null;
    p50: number | null;
    p95: number | null;
  };
  degradeReasons: Record<string, number>;
  cache: DocumentAICacheSnapshot;
  singleFlight?: DocumentAISingleFlightSnapshot;
  telemetry?: DocumentAITelemetryAggregate;
  recentTraces: DocumentAITraceEntry[];
}

export interface DocumentAIDiagnosticsSnapshot {
  config: DocumentAIConfigPublic;
  health: DocumentAIHealthSnapshot;
  circuitBreaker: DocumentAICircuitBreakerSnapshot;
  limiter: DocumentAILimiterSnapshot;
  cache: DocumentAICacheSnapshot;
  singleFlight?: DocumentAISingleFlightSnapshot;
  apiCapabilities?: DocumentAIApiCapabilitiesSnapshot;
  observability: DocumentAIObservabilitySnapshot;
  generatedAt: string;
}

export interface DocumentAITextBlock {
  text: string;
  pageNo: number;
  bbox: number[] | null;
  polygon: number[][] | null;
  confidence: number | null;
  blockType: string;
  readingOrder: number | null;
  source: string;
}

export interface DocumentAITableBlock {
  pageNo: number;
  html: string;
  markdown: string;
  rows: string[][];
  bbox: number[] | null;
  confidence: number | null;
  source: string;
}

export interface DocumentAIPageEvidence {
  pageNo: number;
  textBlocks: DocumentAITextBlock[];
  tables: DocumentAITableBlock[];
  markdown: string;
  rawText: string;
  avgConfidence: number | null;
  layoutElements: Array<{
    order: number;
    label: string;
    bbox: number[] | null;
    confidence: number | null;
    preview: string;
  }>;
}

export interface DocumentAIResultItem {
  status: DocumentAIStatusCode;
  ok: boolean;
  mode: DocumentAIMode;
  provider: string;
  profile: string;
  requestId: string;
  unitId?: string;
  side?: 'old' | 'new' | string;
  docRole?: 'baseline' | 'target' | string;
  pageNo?: number;
  counterpartPageNo?: number | null;
  alignmentType?: string;
  coverageScope?: string;
  singleSideSelected?: boolean;
  resumedFromCheckpoint?: boolean;
  reason?: string;
  pages: DocumentAIPageEvidence[];
  expectedPages: number;
  receivedPages: number;
  modelVersion: string;
  contentSha256: string;
  configHash: string;
  elapsedMs: number;
  cacheHit: boolean;
  cacheTier?: 'none' | 'l1' | 'l2' | string;
  coalesced?: boolean;
  degraded: boolean;
  degradeReason: string;
  errorMessage: string;
  contractVerified: boolean;
  stageTimingsMs?: Record<string, number>;
  regionRender?: {
    widthPx: number;
    heightPx: number;
    dpi: number;
    dpiReason?: string;
    pdfCropRect?: number[];
    coverageScope: string;
    isFullPage: boolean;
    pixelCount: number;
    fullPagePixelEstimate: number;
    pixelReductionRatio: number;
    renderMs: number;
    mappingReversible?: boolean;
    mappingStatus?: string;
  };
}

export interface DocumentProfileRegion {
  regionId: string;
  pageNo: number;
  bboxPdf: number[];
  regionType: string;
  textHealthScore: number;
  imageQualityScore: number;
  structuralComplexity: string;
  businessRiskLevel: string;
  recommendedRoute: string;
  fallbackRoute: string;
  routeReasons: string[];
  routeConfidence: number;
  generationBasis?: string;
}

export interface DocumentProfilePageSummary {
  pageNo: number;
  widthPt: number;
  heightPt: number;
  rotation: number;
  pageCategory: string;
  publicSectionTags: string[];
  textLayerHealth: {
    score: number;
    grade: string;
    charCount: number;
    digitCharCount?: number;
  };
  tableSummary: {
    tableCount: number;
    mergedCellTableCount?: number;
    crossPageContinuationCue?: boolean;
  };
  visualSignals: {
    redSealCount: number;
    occludedTextDetected?: boolean;
    occludedTextCount?: number;
    blueRedactionMaskCount: number;
    textUnderBlueMaskCount: number;
  };
  recommendedPageRoute: string;
  routeDistribution: Record<string, number>;
  regions: DocumentProfileRegion[];
}

export interface DocumentProfileSummary {
  templateId: string;
  templateVersion: string;
  baselineRole: string;
  productType: string;
  documentSha256: string;
  pageCount: number;
  documentTextHealthScore: number;
  pageCategoryDistribution?: Record<string, number>;
  routeDistribution: Record<string, number>;
  highRiskPages?: number[];
  redactionMaskPages?: number[];
  reviewStatus: string;
  generatedAt: string;
  pages?: DocumentProfilePageSummary[];
}

export interface DocumentAIEvidenceFusion {
  schemaVersion: string;
  hasActualDifference: boolean;
  verificationCoverageComplete: boolean;
  aiAuxiliaryEvidenceStatus: string;
  recommendedAdvisoryState: string;
  l1DiffCount: number;
  visualDiffCount: number;
  unverifiedRegionCount: number;
  conflictCount: number;
  conflicts: Array<{
    conflictType: string;
    pageNo?: number;
    unitId?: string;
    rationale: string;
  }>;
  keyFieldChecks: Array<Record<string, unknown>>;
  l1DiffOverriddenByAi: boolean;
  authoritativeVerdictMutated: boolean;
  rationale: string;
}

export interface DocumentAIJobTelemetry {
  taskId: string;
  jobId: string;
  timingSeparation?: {
    userInteractiveWaitMs: number;
    deterministicBaselineMs: number | null;
    taskExtraElapsedMs: number;
    queueAndSingleFlightWaitMs: number;
    totalRemoteNetworkApiMs: number;
  };
  stagesMs?: Record<string, number>;
  costAttribution?: {
    plannedNaiveCalls: number;
    plannedCalls: number;
    actualRemoteCalls: number;
    fullPageCalls: number;
    roiCalls: number;
    roiCallPct: number;
    singleSideCalls: number;
    dualSideCalls: number;
    singleSideCallPct: number;
    cacheHits: number;
    l1CacheHits: number;
    l2CacheHits: number;
    singleFlightCoalesced: number;
    checkpointResumedUnits: number;
    dedupEliminationRatePct: number;
    cacheHitRatePct: number;
    inputPixelsOriginal: number;
    inputPixelsSent: number;
    inputPixelReductionPct: number;
    degradedUnits: number;
    manualReviewUnits: number;
  };
}

export interface DocumentAIJobState {
  jobId: string;
  status: 'QUEUED' | 'RUNNING' | 'COMPLETED' | 'PARTIAL' | 'DEGRADED' | 'FAILED' | 'CANCELLED' | 'INTERRUPTED' | string;
  trigger?: string;
  operator?: string;
  fencingToken?: number;
  requestedPages?: number[];
  side?: string;
  strategy?: string;
  totalUnits?: number;
  completedUnits?: number;
  resumedUnits?: number;
  degradedUnits?: number;
  pendingUnits?: number;
  budgetExhausted?: boolean;
  queuedAt?: string;
  startedAt?: string | null;
  finishedAt?: string | null;
  updatedAt?: string;
  errorMessage?: string;
}

export interface DocumentAIOverlayPayload {
  enabled: boolean;
  mode: DocumentAIMode;
  profile?: DocumentAIProfile | string;
  applied: boolean;
  authoritativeSource: string;
  verdictMutated?: boolean;
  diffsMutated?: boolean;
  coreChecksMutated?: boolean;
  okCount?: number;
  degradedCount?: number;
  advisoryNotes?: string[];
  results: DocumentAIResultItem[];
  telemetry?: DocumentAIJobTelemetry;
  evidenceFusion?: DocumentAIEvidenceFusion;
  visualPrescreenSummary?: {
    pagesScreened: number;
    exactMatchShortCircuits: number;
    imagemaskFastPages: number;
    diffPagesDetected: number;
    c1CacheHits: number;
  } | null;
  templateMatchSummary?: {
    templateId: string;
    templateVersion: string;
    matchStatus: string;
    matchScore: number;
    fallbackToDynamic: boolean;
    c0CacheHit: boolean;
    documentDriftFlags: string[];
  } | null;
  job?: DocumentAIJobState;
}

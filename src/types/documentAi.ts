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
  entries: number;
  maxEntries: number;
  ttlSeconds: number;
  hits: number;
  misses: number;
  evictions: number;
  hitRatePct: number;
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
  recentTraces: DocumentAITraceEntry[];
}

export interface DocumentAIDiagnosticsSnapshot {
  config: DocumentAIConfigPublic;
  health: DocumentAIHealthSnapshot;
  circuitBreaker: DocumentAICircuitBreakerSnapshot;
  limiter: DocumentAILimiterSnapshot;
  cache: DocumentAICacheSnapshot;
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
  side?: 'old' | 'new' | string;
  pageNo?: number;
  reason?: string;
  pages: DocumentAIPageEvidence[];
  expectedPages: number;
  receivedPages: number;
  modelVersion: string;
  contentSha256: string;
  configHash: string;
  elapsedMs: number;
  cacheHit: boolean;
  degraded: boolean;
  degradeReason: string;
  errorMessage: string;
  contractVerified: boolean;
}

export interface DocumentAIJobState {
  jobId: string;
  status: 'QUEUED' | 'RUNNING' | 'COMPLETED' | 'PARTIAL' | 'DEGRADED' | 'FAILED' | 'CANCELLED' | 'INTERRUPTED' | string;
  trigger?: string;
  operator?: string;
  fencingToken?: number;
  requestedPages?: number[];
  side?: string;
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
  job?: DocumentAIJobState;
}

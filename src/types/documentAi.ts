export type DocumentAIMode = 'off' | 'shadow' | 'assist';
export type DocumentAIProfile = 'lightweight' | 'vl';

export interface DocumentAIConfigPublic {
  enabled: boolean;
  mode: DocumentAIMode;
  provider: string;
  configured: boolean;
  baseUrlConfigured: boolean;
  authConfigured: boolean;
  profile: DocumentAIProfile;
  modelVersion: string;
  batchAllowed: boolean;
  vlAllowedInSync: boolean;
  maxConcurrency: number;
  queueMaxsize: number;
  maxPagesPerTask: number;
  maxImagePixels: number;
  maxPayloadBytes: number;
  healthTimeoutSeconds: number;
  queueTimeoutSeconds: number;
  lightweightTimeoutSeconds: number;
  vlTimeoutSeconds: number;
  postTimeoutCooldownSeconds: number;
  cbFailureThreshold: number;
  cbRecoverySeconds: number;
  cacheEnabled: boolean;
  cacheTtlSeconds: number;
  cacheMaxEntries: number;
  configHash: string;
}

export interface DocumentAIHealth {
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

export interface DocumentAICircuitBreaker {
  state: 'closed' | 'open' | 'half_open';
  consecutiveFailures: number;
  failureThreshold: number;
  recoverySeconds: number;
  remainingSeconds: number;
  tripCount: number;
  lastFailureReason: string;
}

export interface DocumentAILimiter {
  maxConcurrency: number;
  inFlight: number;
  queueSize: number;
  queueMaxsize: number;
  serverBusyCooldownRemainingSeconds: number;
  rejectedQueueFull: number;
  rejectedQueueTimeout: number;
  rejectedServerBusy: number;
  crossProcessLockConfigured: boolean;
}

export interface DocumentAICacheStats {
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
  taskId: string | null;
  provider: string;
  profile: string;
  mode: DocumentAIMode;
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

export interface DocumentAIObservability {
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
  cache: DocumentAICacheStats;
  recentTraces: DocumentAITraceEntry[];
}

export interface DocumentAIDiagnosticsSnapshot {
  config: DocumentAIConfigPublic;
  health: DocumentAIHealth;
  circuitBreaker: DocumentAICircuitBreaker;
  limiter: DocumentAILimiter;
  cache: DocumentAICacheStats;
  observability: DocumentAIObservability;
  generatedAt: string;
}

export interface DocumentAITextBlock {
  text: string;
  pageNo: number;
  bbox: number[] | null;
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
  status: string;
  ok: boolean;
  mode: DocumentAIMode;
  provider: string;
  profile: string;
  requestId: string;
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

export interface DocumentAIOverlay {
  enabled: boolean;
  mode: DocumentAIMode;
  applied: boolean;
  authoritativeSource: 'deterministic_engine';
  verdictMutated?: boolean;
  diffsMutated?: boolean;
  coreChecksMutated?: boolean;
  okCount?: number;
  degradedCount?: number;
  advisoryNotes?: string[];
  results: DocumentAIResultItem[];
}

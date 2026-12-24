export interface HomeCapabilities {
  actorType: string;
  role: string;
  canCreateCompare: boolean;
  canVerifyPolicy: boolean;
  canViewReports: boolean;
  canViewAudit: boolean;
  canManageBatch: boolean;
  canManageSchedules: boolean;
  canViewDiagnostics: boolean;
  canManageUsers: boolean;
  canViewSystemDetails: boolean;
}

export interface HomeMetricEntry {
  value: number | null;
  available: boolean;
  breakdown: Record<string, number | null>;
  definition: string;
  targetPath: string;
}

export interface HomeMetrics {
  pendingActions: HomeMetricEntry;
  runningTasks: HomeMetricEntry;
  completedToday: HomeMetricEntry;
  exceptionsAndFailures: HomeMetricEntry;
  auditActivityToday?: number;
}

export interface HomeActionInboxItem {
  id: string;
  kind: 'batch_job' | 'verification_record' | 'compare_task';
  entityId: string;
  title: string;
  subtitle: string;
  urgency: 'high' | 'medium' | 'low';
  urgencyScore: number;
  status: string;
  statusLabel: string;
  occurredAt: string | null;
  targetPath: string;
  filterParams?: {
    verdict?: string;
    recordId?: string;
    jobId?: string;
    status?: string;
    taskId?: string;
    formatFamily?: string;
  };
}

export interface HomeBatchJobItem {
  id: string;
  kind: 'batch_job';
  title: string;
  status: string;
  statusLabel: string;
  stage: 'fetch' | 'pair' | 'compare' | 'verdict' | 'archived' | 'failed';
  trigger: string;
  totalItems: number;
  successItems: number;
  failedItems: number;
  skippedItems: number;
  runningItems: number;
  pendingItems: number;
  interruptedItems: number;
  diffCount: number;
  progress: number | null;
  createdAt: string | null;
  startedAt: string | null;
  finishedAt: string | null;
  updatedAt: string | null;
  durationMs: number | null;
  errorSummary: string;
  targetPath: string;
}

export interface HomeCompareTaskItem {
  id: string;
  kind: 'compare_task';
  formatFamily: string;
  formatLabel: string;
  baselineName: string;
  targetName: string;
  title: string;
  status: string;
  statusLabel: string;
  verdict: string;
  verdictLabel: string;
  createdAt: string | null;
  startedAt: string | null;
  finishedAt: string | null;
  updatedAt: string | null;
  durationMs: number | null;
  errorSummary: string;
  targetPath: string;
}

export interface HomeScheduledOperations {
  scheduleEnabled: boolean;
  schedulerRunning: boolean;
  scheduleTime?: string;
  scheduleIntervalMinutes?: number;
  summary: string;
  nextScheduledAt: string | null;
  lastScheduledAt: string | null;
  lastFailureCode: string | null;
}

export type HomeServiceHealthStatus =
  | 'healthy'
  | 'degraded'
  | 'error'
  | 'unconfigured'
  | 'paused'
  | 'unknown';

export interface HomeServiceHealthItem {
  id: string;
  label: string;
  status: HomeServiceHealthStatus;
  statusLabel: string;
  optional: boolean;
  summary: string;
  checkedAt: string;
}

export interface HomeServiceHealth {
  overallStatus: 'healthy' | 'degraded' | 'error';
  overallLabel: string;
  services: HomeServiceHealthItem[];
  checkedAt: string;
}

export interface HomeSectionStatus {
  status: 'ok' | 'degraded' | 'unavailable' | 'forbidden';
  updatedAt: string;
  message?: string;
}

export interface HomeSummaryPayload {
  schemaVersion: string;
  generatedAt: string;
  timezone: string;
  businessDate: string;
  cacheTtlSeconds: number;
  capabilities: HomeCapabilities;
  metrics: HomeMetrics;
  actionInbox: {
    items: HomeActionInboxItem[];
    totalCount: number;
    countsByKind: {
      batch_job: number;
      verification_record: number;
      compare_task: number;
    };
  };
  activeOperations: {
    runningBatchJobs: HomeBatchJobItem[];
    runningCompareTasks: HomeCompareTaskItem[];
    recentBatchJobs: HomeBatchJobItem[];
    hasActiveTasks: boolean;
  };
  recentWorkspace: {
    items: HomeCompareTaskItem[];
  };
  scheduledOperations: HomeScheduledOperations;
  serviceHealth: HomeServiceHealth;
  sectionStatus: Record<string, HomeSectionStatus>;
}

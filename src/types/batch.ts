import { PdfCompareTask } from './pdfCompare';
import { VerificationRecord } from './contract';

export type BatchJobStatus =
  | 'PENDING'
  | 'RUNNING'
  | 'COMPLETED'
  | 'COMPLETED_WITH_ERRORS'
  | 'FAILED'
  | 'CANCELLING'
  | 'CANCELLED'
  | 'INTERRUPTED'
  | 'SUCCESS'
  | 'PARTIAL';

export type BatchItemStatus =
  | 'PENDING'
  | 'RUNNING'
  | 'SUCCESS'
  | 'FAILED'
  | 'SKIPPED'
  | 'INTERRUPTED';

export interface BatchJobItem {
  id: string;
  jobId: string;
  policyNo: string;
  status: BatchItemStatus;
  s3Uri: string;
  xmlKey: string;
  oldPdfKey: string;
  newPdfKey: string;
  mode: string;
  verificationRecordId: string | null;
  compareTaskId?: string | null;
  errorMessage: string;
  createdAt: string;
  updatedAt: string;
  finishedAt: string | null;
  startedAt?: string | null;
  durationMs?: number;
  contractName?: string;
  contractVersion?: string;
  oldPdfName?: string;
  newPdfName?: string;
  oldSha256?: string;
  newSha256?: string;
  oldPageCount?: number;
  newPageCount?: number;
  diffCount?: number;
  issueCount?: number;
  blockerCount?: number;
  majorCount?: number;
  minorCount?: number;
  severity?: string;
  skipReason?: string;
  outcome?: string;
  oldSourceKind?: 'LOCAL' | 'S3' | string;
  newSourceKind?: 'S3' | 'ORACLE_URL' | string;
  newPdfUrl?: string;
  newPdfLocalPath?: string;
  oracleMatchCount?: number;
  downloadAttempts?: number;
  downloadHttpStatus?: number | null;
  pairingState?: 'PAIRED' | 'WAITING_PAIR' | 'REPAIRED' | string;
  repairedByJobId?: string | null;
}

export interface BatchFinding {
  id: string;
  jobId: string;
  itemId: string;
  policyNo?: string;
  contractName?: string;
  verificationRecordId: string | null;
  compareDiffId?: string;
  fieldKey: string;
  fieldLabel: string;
  section: string;
  oldValue: string;
  newValue: string;
  xmlValue: string;
  diffType: string;
  severity: string;
  oldPage?: number | null;
  newPage?: number | null;
  positionJson?: Record<string, unknown>;
  isRuleException?: boolean;
  needsReview: boolean;
  basis: string;
  status: string;
}

export interface BatchEvent {
  id: string;
  jobId: string;
  itemId: string | null;
  at: string;
  level: string;
  stage: string;
  message: string;
  detail: string;
}

export type BatchExecutionStage =
  | 'QUEUED'
  | 'QUERYING_QINGCLOUD'
  | 'MATCHING_PDF'
  | 'COMPARING'
  | 'COMPLETED'
  | 'PARTIAL_SUCCESS'
  | 'FAILED'
  | 'EMPTY_NO_POLICIES'
  | 'NO_MATCHED_POLICIES'
  | 'CANCELLED'
  | 'INTERRUPTED'
  | string;

export interface BatchExecutionSummary {
  executionMode: 'MANUAL_FULL' | 'SCHEDULE_INCREMENTAL' | string;
  currentStage: BatchExecutionStage;
  stageLabel: string;
  qingcloudQueriedCount: number;
  pdfMatchedCount: number;
  compareStartedCount: number;
  compareCompletedCount: number;
  consistentCount: number;
  diffPolicyCount: number;
  missingOrMismatchCount: number;
  compareFailedCount: number;
  unchangedSkippedCount: number;
  noPoliciesFound: boolean;
}

export interface BatchJob {
  id: string;
  createdAt: string;
  updatedAt: string;
  startedAt: string | null;
  finishedAt: string | null;
  trigger: 'SCHEDULE' | 'MANUAL' | string;
  status: BatchJobStatus;
  s3Prefix: string;
  totalItems: number;
  successItems: number;
  failedItems: number;
  errorSummary: string;
  name?: string;
  jobType?: string;
  actor?: string;
  source?: string;
  pendingItems?: number;
  runningItems?: number;
  skippedItems?: number;
  interruptedItems?: number;
  diffCount?: number;
  issueCount?: number;
  progress?: number;
  durationMs?: number;
  rulesVersion?: string;
  execVersion?: string;
  configJson?: Record<string, unknown>;
  executionSummary?: BatchExecutionSummary;
  items?: BatchJobItem[];
}

export interface BatchItemDetail {
  item: BatchJobItem;
  job: BatchJob | null;
  findings: BatchFinding[];
  events: BatchEvent[];
  verificationRecord: VerificationRecord | null;
  compareTask: PdfCompareTask | null;
}

export interface BatchHealth {
  pipelineMode?: 'QINGCLOUD_LOCAL' | 'QINGCLOUD_MYSQL' | 'QINGCLOUD_ORACLE' | 'LEGACY_S3_LOCAL' | string;
  s3Configured: boolean;
  s3MissingFields?: string[];
  s3QingcloudScanRoot?: string;
  s3QingcloudDateLayout?: 'day' | 'year_month_hour' | string;
  batchTimezone?: string;
  s3OldPdfRoot?: string;
  s3VerifyPrefix?: string;
  oracleConfigured?: boolean;
  oracleDriverAvailable?: boolean;
  oracleMissingFields?: string[];
  oracleTarget?: string;
  vendorPdfDir?: string;
  vendorPdfDirReady?: boolean;
  vendorPdfDirError?: string;
  downloadedNewPdfDir?: string;
  batchReady?: boolean;
  oldContractDirReady?: boolean;
  databaseDialect?: string;
  workerMode?: 'process_pool' | 'thread_pool' | string;
  concurrency?: number;
  itemTimeoutSeconds?: number;
  maxTasksPerChild?: number;
  scheduleEnabled: boolean;
  scheduleTime?: string;
  nextScheduledAt?: string | null;
  cron: string;
  scanPrefix?: string;
  oldSourceMode?: 'LOCAL_DIR' | 'S3_PREFIX' | string;
  oldScanPrefix?: string;
  oldContractDir?: string;
  lastScheduledAt: string | null;
  lastJobId: string | null;
}

export type BatchReportMode = 'standard' | 'redacted';

export interface BatchReportPageDiffSummary {
  pageLabel: string;
  oldPage: number | null;
  newPage: number | null;
  diffCount: number;
  highRiskCount: number;
  categories: string[];
  affectedFields: string[];
  description: string;
}

export interface BatchReportCoreField {
  fieldKey: string;
  fieldLabel: string;
  oldValue?: string;
  newValue?: string;
  consistent: boolean;
  status: string;
  statusLabel?: string;
  rawStatus: string;
  exempted: boolean;
  oldPage?: number | null;
  newPage?: number | null;
  note: string;
}

export interface BatchReportCoreFieldSummary {
  total: number;
  matched: number;
  exempted: number;
  diff: number;
}

export type CanonicalFinalVerdict = 'PASS' | 'FAIL' | 'REVIEW_REQUIRED' | 'INCOMPLETE';
export type CanonicalAlertLevel = 'P1' | 'P2' | 'NONE';

export interface BatchReportPolicyItem {
  policyNo: string;
  itemId: string;
  verificationRecordId: string | null;
  compareTaskId?: string | null;
  contractName: string;
  executionStatus: string;
  coreFieldVerdict?: CanonicalFinalVerdict | null;
  documentVerdict?: CanonicalFinalVerdict | null;
  finalVerdict?: CanonicalFinalVerdict | null;
  finalVerdictLabel?: string;
  alertLevel?: CanonicalAlertLevel;
  verdictReasons?: string[];
  consistent: boolean | null;
  verdict:
    | 'CONSISTENT'
    | 'INCONSISTENT'
    | 'REVIEW_REQUIRED'
    | 'INCOMPLETE'
    | 'FAILED'
    | 'INTERRUPTED'
    | 'SKIPPED'
    | 'PENDING'
    | 'RUNNING'
    | string;
  verdictLabel: string;
  coreFieldSummary: BatchReportCoreFieldSummary;
  coreFields: BatchReportCoreField[];
  diffCoreFields: BatchReportCoreField[];
  diffPageCount?: number;
  pageDiffSummaries?: BatchReportPageDiffSummary[];
  oldPdfName: string;
  newPdfName: string;
  oldPageCount: number;
  newPageCount: number;
  durationMs: number;
  pairingState: string;
  skipReason: string;
  errorMessage: string;
}

export interface BatchReportJobMeta {
  id: string;
  name: string;
  status: string;
  trigger: string;
  source: string;
  actor: string;
  createdAt: string | null;
  startedAt: string | null;
  finishedAt: string | null;
  durationMs: number;
  rulesVersion: string;
  execVersion: string;
  s3Prefix: string;
}

export interface BatchReportSummary {
  totalPolicies: number;
  comparedPolicies: number;
  consistentPolicies: number;
  inconsistentPolicies: number;
  nonPassPolicies?: number;
  passPolicies?: number;
  failPolicies?: number;
  incompletePolicies?: number;
  reviewRequiredPolicies?: number;
  p1AlertPolicies?: number;
  p2AlertPolicies?: number;
  failedPolicies: number;
  interruptedPolicies: number;
  skippedPolicies: number;
  pendingPolicies: number;
  consistencyRate: number;
  totalCoreFieldsChecked: number;
  matchedCoreFields: number;
  exemptedCoreFields: number;
  diffCoreFields: number;
}

export interface BatchJobReport {
  reportVersion: string;
  reportMode?: BatchReportMode;
  redacted?: boolean;
  redactionNotice?: string;
  reportScope: 'unified_final_verdict' | 'core_fields_only' | string;
  scopeRule: string;
  generatedAt: string;
  job: BatchReportJobMeta;
  focusFields: string[];
  summary: BatchReportSummary;
  policies: BatchReportPolicyItem[];
}

export type BatchEmailAttachmentStatus = 'ready' | 'missing' | 'job_mismatch' | 'error';

export interface BatchEmailAttachmentSummary {
  jobId: string;
  jobName: string;
  jobMatched: boolean;
  filename: string;
  mimeType: string;
  contentType: string;
  encoding: string;
  sizeBytes: number;
  sha256: string;
  taskCount: number;
  comparedTaskCount: number;
  status: BatchEmailAttachmentStatus;
  statusLabel: string;
  errorMessage: string;
  generatedAt: string | null;
  sourceScope: string;
  attachSourceJsonEnabled?: boolean;
}

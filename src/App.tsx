import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  parseInsuranceXml,
  calculateDiffStats,
} from './utils/diffEngine';
import { reconcileThreeWay } from './utils/pdfReconciler';
import {
  comparePageElements,
  mergeVisionOcrIntoPageElements,
  pageHasReliableVectorText,
} from './utils/pageElements';
import { recognizePdfPageLocally } from './utils/localOcr';
import {
  AuthSession,
  OperatorIdentity,
  apiJson,
  clearAuthSession,
  downloadRecordsExport,
  formatOperatorDisplay,
  getStoredAuthSession,
  getStoredOperatorIdentity,
  saveAuthSession,
  saveOperatorIdentity,
} from './utils/api';
import { applyIgnoreRulesClient } from './utils/ignoreRules';
import { resolvePolicyContractNo } from './utils/policyContractNo';
import {
  ContractFieldDiff,
  DomesticVisionProviderInfo,
  IgnoreRule,
  PageComparableElements,
  QuickExemptDraft,
  UploadedPdfDoc,
  VerificationMode,
  VerificationRecord,
  VerificationVerdict,
  VerifyEngineSource,
  VisionPageRecognitionResult,
} from './types/contract';
import { useLiveNow } from './hooks/useLiveNow';
import { computeTaskElapsedMs, formatTaskDuration } from './utils/taskDuration';
import { PdfSlotProgress, ThreeWayUploadPanel } from './components/ThreeWayUploadPanel';
import {
  COMPARE_NEW_PATH,
  COMPARE_PDF_PATH,
  CONTRACTS_ALIAS_PATH,
  EVIDENCE_PATH,
  HOME_PATH,
  LOGIN_PATH,
  REPORTS_PATH,
  SETTINGS_AUDIT_PATH,
  TAB_PATH,
  TASKS_BATCH_PATH,
  WorkbenchTab,
  consumePostLoginRedirect,
  initialWorkbenchPath,
  isCompareNewPath,
  isContractsAliasPath,
  isEvidencePath,
  isHomeAliasPath,
  isManualVerifyPath,
  isPolicyVerifyPath,
  isQualityAnalyticsPath,
  isSafeInternalPath,
  isTasksHistoryPath,
  multiFormatRouteFromPath,
  normalizePath,
  routeForFormatFamily,
  savePostLoginRedirect,
  settingsSectionFromPath,
  tabFromPath,
  VERIFY_POLICY_PATH,
} from './workbenchRoutes';
import {
  checkRouteAccess,
  getRouteBreadcrumb,
} from './config/navigationRegistry';
import { hasRoleAccess } from './utils/navPolicy';
import {
  AiInvocationRecord,
  AiTimelineEvent,
  DocumentTypeOption,
  PdfCompareProgress,
  PdfCompareProgressStep,
  PdfCompareTask,
  PdfDocumentProfileOption,
  PdfVerificationMode,
} from './types/pdfCompare';
import {
  DEFAULT_PHASE1_CAPABILITIES,
  PlatformCapabilitiesResponse,
  UnifiedComparisonResult,
  adaptPdfTaskToUnifiedResult,
} from './types/unifiedCompare';
import { viewerRegistry } from './utils/viewerRegistry';
import {
  type EnginePhase,
  filterSidebarEngineDiffs,
  mapEngineCoreChecksToThreeWay,
  resolveArchiveIdentityPayload,
  resolveCompareVerdictDisplay,
} from './utils/pdfCompareHelpers';
import { cancelPdfCompareTask } from './utils/compareApi';
import { StopCompareButton } from './components/StopCompareButton';
import { RealPdfDualViewer } from './components/RealPdfDualViewer';
import { DocumentAiEvidenceDrawer } from './components/DocumentAiEvidenceDrawer';
import type { DocumentAIOverlayPayload } from './types/documentAi';
import { GenericPdfOverviewStrip } from './components/GenericPdfOverviewStrip';
import { PolicyReleaseGateBanner } from './components/PolicyReleaseGateBanner';
import {
  buildGenericPdfHtmlReport,
  buildPageHeatOverview,
  isBusinessVerifyMode,
  resolvePdfWorkspaceMode,
} from './utils/pdfWorkspaceHelpers';
import { MultiFormatWorkbench } from './components/MultiFormatWorkbench';
import { HomeWorkspace, type HomeNavigateOptions } from './components/HomeWorkspace';
import { TaskCenterPanel } from './components/TaskCenterPanel';
import { HelpCenterPanel } from './components/HelpCenterPanel';
import { CommandPaletteModal } from './components/CommandPaletteModal';
import { ComparisonJsonPanel } from './components/ComparisonJsonPanel';
import { AiObservabilityPanel } from './components/AiObservabilityPanel';
import { AiPageAuditState } from './components/PageElementsInspector';
import { UsersManagementPanel } from './components/UsersManagementPanel';
import { RoadmapPanel } from './components/RoadmapPanel';
import { VerificationRecordsPanel } from './components/VerificationRecordsPanel';
import { ArchivedEvidenceReportPreview } from './components/ArchivedEvidenceReportPreview';
import { BatchJobsPanel } from './components/BatchJobsPanel';
import { WorkbenchSettings, WorkbenchSettingsPanel } from './components/WorkbenchSettingsPanel';
import { defaultCoreFieldKeys } from './utils/coreFields';
import { LoginPage } from './components/LoginPage';
import { OperatorIdentityBar } from './components/OperatorIdentityBar';
import { AuditLogsModal } from './components/AuditLogsModal';
import { AuditLogsView } from './components/AuditLogsView';
import { AppShell, AppShellStatusBarInfo } from './components/AppShell';
import type { SidebarNavItem } from './components/SidebarNav';
import { Loader2, ScrollText, Terminal } from 'lucide-react';
import {
  OpticalDepthBackdrop,
  ScrollReveal,
  WorkbenchStepsStrip,
} from './components/DirectoryPrimitives';
import { CtaArrowButton } from './components/CtaArrowButton';

function applyVisionResultToDoc(
  doc: UploadedPdfDoc,
  pageNumber: number,
  ocrResult: VisionPageRecognitionResult
): UploadedPdfDoc {
  const nextPages = doc.pages.map((pg) => {
    if (pg.pageNumber !== pageNumber || !pg.elements) return pg;
    const mergedEl = mergeVisionOcrIntoPageElements(pg.elements, ocrResult);
    const mergedLines = mergedEl.fullText
      .split('\n')
      .map((l) => l.trim())
      .filter(Boolean);
    return {
      ...pg,
      lines: mergedLines.length > pg.lines.length ? mergedLines : pg.lines,
      fullText: mergedEl.fullText || pg.fullText,
      elements: mergedEl,
    };
  });

  return {
    ...doc,
    pages: nextPages,
    fullText: nextPages
      .map((p) => p.elements?.fullText || p.fullText)
      .join('\n\n'),
  };
}

function jsonHeaders(): Record<string, string> {
  return { 'Content-Type': 'application/json' };
}

export default function App() {
  const [authSession, setAuthSession] = useState<AuthSession | null>(() =>
    getStoredAuthSession()
  );
  const [routePath, setRoutePath] = useState(() =>
    initialWorkbenchPath(Boolean(getStoredAuthSession()))
  );
  const go = useCallback((path: string, mode: 'push' | 'replace' = 'push') => {
    const qIdx = (path || '').indexOf('?');
    const rawPathname = qIdx >= 0 ? path.slice(0, qIdx) : path;
    const rawQuery = qIdx >= 0 ? path.slice(qIdx) : '';
    const next = normalizePath(rawPathname);
    const fullNext = `${next}${rawQuery}`;
    const currentFull = `${normalizePath(window.location.pathname)}${window.location.search}`;
    if (currentFull !== fullNext) {
      const method = mode === 'replace' ? 'replaceState' : 'pushState';
      window.history[method]({ path: fullNext }, '', fullNext);
      if (normalizePath(window.location.pathname) !== next) {
        window.scrollTo({ top: 0, behavior: 'auto' });
      }
    }
    setRoutePath((prev) => (normalizePath(prev) === next ? prev : next));
  }, []);
  const [operatorIdentity, setOperatorIdentity] = useState<OperatorIdentity>(() =>
    getStoredOperatorIdentity()
  );
  const [adminTokenRequired, setAdminTokenRequired] = useState<boolean>(false);
  const [auditModalOpen, setAuditModalOpen] = useState<boolean>(false);
  const activeTab: WorkbenchTab = tabFromPath(routePath) ?? 'home';
  const setActiveTab = (tab: WorkbenchTab) => go(TAB_PATH[tab]);
  const openLedger = (view: 'records' | 'files' = 'records') => {
    setLedgerView(view);
    go(view === 'files' ? EVIDENCE_PATH : TAB_PATH.reconciliation);
  };

  useEffect(() => {
    const onPop = () => setRoutePath(normalizePath(window.location.pathname));
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, []);

  useEffect(() => {
    const onExpired = () => {
      const current = normalizePath(window.location.pathname);
      if (isSafeInternalPath(current)) {
        savePostLoginRedirect(current, window.location.search);
      }
      setAuthSession(null);
      go(LOGIN_PATH, 'replace');
    };
    window.addEventListener('wb-auth-expired', onExpired);
    return () => window.removeEventListener('wb-auth-expired', onExpired);
  }, [go]);

  useEffect(() => {
    const path = normalizePath(routePath);
    if (!authSession) {
      if (path !== LOGIN_PATH) {
        if (isSafeInternalPath(path)) {
          savePostLoginRedirect(path, window.location.search);
        }
        go(LOGIN_PATH, 'replace');
      }
      return;
    }
    if (isHomeAliasPath(path)) {
      go(HOME_PATH, 'replace');
      return;
    }
    if (path === CONTRACTS_ALIAS_PATH) {
      setLedgerView('files');
      go(EVIDENCE_PATH, 'replace');
      return;
    }
    if (path === EVIDENCE_PATH) {
      setLedgerView('files');
    } else if (path === TAB_PATH.reconciliation) {
      setLedgerView('records');
    }
    if (path === LOGIN_PATH || tabFromPath(path) === null) go(HOME_PATH, 'replace');
  }, [authSession, routePath, go]);
  const [recordFocusId, setRecordFocusId] = useState<string | null>(null);
  const [batchFocusJobId, setBatchFocusJobId] = useState<string | null>(null);
  const [ledgerView, setLedgerView] = useState<'records' | 'files'>(() =>
    isContractsAliasPath(
      typeof window !== 'undefined' ? window.location.pathname : '/'
    )
      ? 'files'
      : 'records'
  );
  const [analyticsRefreshTrigger, setAnalyticsRefreshTrigger] = useState<number>(0);
  const [defaultFocusKeys, setDefaultFocusKeys] = useState<string[]>(() => defaultCoreFieldKeys());
  const [ignoreRules, setIgnoreRules] = useState<IgnoreRule[]>([]);
  const [selectedDiffId, setSelectedDiffId] = useState<string | null>(null);

  // Backend health / Chinese Domestic Vision OCR failover capability
  const [modelPlatformConfigured, setModelPlatformConfigured] =
    useState<boolean>(false);
  const [modelPlatformModel, setModelPlatformModel] =
    useState<string>('GLM-5.3-Flash');
  const [visionProviders, setVisionProviders] = useState<
    DomesticVisionProviderInfo[]
  >([]);
  const [usedVisionModels, setUsedVisionModels] = useState<string[]>([]);

  // Verification Records backend-persisted state
  const [verificationRecords, setVerificationRecords] = useState<
    VerificationRecord[]
  >([]);
  const [recordsScope, setRecordsScope] = useState<'exclude' | 'only'>('exclude');
  const [trashedCount, setTrashedCount] = useState<number>(0);
  const [, setActiveSummary] = useState<{ total: number; pass: number }>({
    total: 0,
    pass: 0,
  });
  const [recordsLoading, setRecordsLoading] = useState<boolean>(false);
  const [recordsError, setRecordsError] = useState<string | null>(null);
  const [savingRecord, setSavingRecord] = useState<boolean>(false);
  const [saveRecordFormOpen, setSaveRecordFormOpen] = useState<boolean>(false);
  const [focusMode, setFocusMode] = useState<boolean>(false);
  const [platformCapabilities, setPlatformCapabilities] =
    useState<PlatformCapabilitiesResponse>(DEFAULT_PHASE1_CAPABILITIES);
  const [capabilitiesStatus, setCapabilitiesStatus] = useState<
    'loading' | 'live' | 'fallback_offline' | 'denied'
  >('loading');

  useEffect(() => {
    if (!authSession) return;
    let cancelled = false;
    setCapabilitiesStatus('loading');
    void apiJson<{ data?: PlatformCapabilitiesResponse }>('/api/v1/compare/capabilities')
      .then(({ response, data }) => {
        if (cancelled) return;
        if (response.ok && data?.data?.engines?.length) {
          setPlatformCapabilities(data.data);
          setCapabilitiesStatus('live');
        } else if (response.status === 401 || response.status === 403) {
          setCapabilitiesStatus('denied');
        } else {
          setCapabilitiesStatus('fallback_offline');
        }
      })
      .catch(() => {
        if (!cancelled) {
          setCapabilitiesStatus('fallback_offline');
        }
      });
    return () => {
      cancelled = true;
    };
  }, [authSession]);

  const [oldPdf, setOldPdf] = useState<UploadedPdfDoc | null>(null);
  const [newPdf, setNewPdf] = useState<UploadedPdfDoc | null>(null);
  const [oldFile, setOldFile] = useState<File | null>(null);
  const [newFile, setNewFile] = useState<File | null>(null);
  const [engineTask, setEngineTask] = useState<PdfCompareTask | null>(null);
  const [enginePhase, setEnginePhase] = useState<EnginePhase>('idle');
  const [engineError, setEngineError] = useState<string | null>(null);
  const [cancellingCompare, setCancellingCompare] = useState(false);
  const [compareRunNonce, setCompareRunNonce] = useState(0);
  const [engineStartedAtIso, setEngineStartedAtIso] = useState<string | null>(null);
  const [engineProgressText, setEngineProgressText] = useState<string>('');
  const [engineProgress, setEngineProgress] = useState<PdfCompareProgress | null>(null);
  const [selectedDocumentType, setSelectedDocumentType] = useState<DocumentTypeOption>('auto');
  const [selectedVerificationMode, setSelectedVerificationMode] = useState<PdfVerificationMode>('tolerant');
  const [selectedDocumentProfile, setSelectedDocumentProfile] = useState<PdfDocumentProfileOption>('none');
  const [taskLlmEnabled, setTaskLlmEnabled] = useState<boolean>(true);
  const engineToken = useRef(0);
  const activePdfTaskIdRef = useRef<string | null>(null);
  const pdfRunCancelRef = useRef<(() => Promise<void>) | null>(null);
  const [parseError, setParseError] = useState<string | null>(null);
  const [oldUpload, setOldUpload] = useState<PdfSlotProgress | null>(null);
  const [newUpload, setNewUpload] = useState<PdfSlotProgress | null>(null);
  const oldUploadFile = useRef<File | null>(null);
  const newUploadFile = useRef<File | null>(null);

  // Vision OCR & per-page AI audit state
  const [ocrInProgress, setOcrInProgress] = useState<{
    active: boolean;
    current: number;
    total: number;
    label: string;
  }>({ active: false, current: 0, total: 0, label: '' });
  const [ocrError, setOcrError] = useState<string | null>(null);
  const [aiAuditMap, setAiAuditMap] = useState<
    Record<number, AiPageAuditState>
  >({});
  const [selectedExportIds, setSelectedExportIds] = useState<string[]>([]);
  const [activeComparePage, setActiveComparePage] = useState<number>(1);
  const [compareDurationMs, setCompareDurationMs] = useState<number | null>(null);
  const [verifySettled, setVerifySettled] = useState(false);
  const [restoringPdfTaskId, setRestoringPdfTaskId] = useState<string | null>(null);
  const [restoredPdfTaskNotice, setRestoredPdfTaskNotice] = useState<{
    kind: 'info' | 'warning' | 'error';
    message: string;
    taskId?: string;
  } | null>(null);
  const lastRestoredUrlTaskRef = useRef<string | null>(null);
  const restorePollTimerRef = useRef<number | null>(null);
  const [latestAuditLog, setLatestAuditLog] = useState<{
    action: string;
    actor: string;
    at: string;
    summary: string;
  } | null>(null);
  const [liveAiInvocations, setLiveAiInvocations] = useState<AiInvocationRecord[]>([]);
  const [liveAiTimeline, setLiveAiTimeline] = useState<AiTimelineEvent[]>([]);
  const [refreshingAiInvocations, setRefreshingAiInvocations] = useState<boolean>(false);

  const fetchAiInvocations = useCallback(async () => {
    if (!hasRoleAccess(authSession?.role, 'reviewer', ['reviewer', 'auditor', 'admin'])) {
      setLiveAiInvocations([]);
      return;
    }
    setRefreshingAiInvocations(true);
    try {
      const { response, data } = await apiJson<{
        data?: {
          invocations?: AiInvocationRecord[];
          items?: AiInvocationRecord[];
          platform?: { configured?: boolean; model?: string };
        };
      }>('/api/v1/pdf-compare/ai-invocations?limit=50');
      if (response.ok) {
        const list = Array.isArray(data?.data?.invocations)
          ? data.data.invocations
          : Array.isArray(data?.data?.items)
            ? data.data.items
            : null;
        if (list) {
          setLiveAiInvocations(list);
        }
        if (typeof data?.data?.platform?.configured === 'boolean') {
          setModelPlatformConfigured(data.data.platform.configured);
        }
        if (typeof data?.data?.platform?.model === 'string' && data.data.platform.model) {
          setModelPlatformModel(data.data.platform.model);
        }
      }
    } catch {
      // keep existing real traces without fabricating data
    } finally {
      setRefreshingAiInvocations(false);
    }
  }, [authSession?.role]);

  const oldPdfRef = useRef(oldPdf);
  const newPdfRef = useRef(newPdf);
  oldPdfRef.current = oldPdf;
  newPdfRef.current = newPdf;

  const fetchIgnoreRules = async () => {
    try {
      const { response, data } = await apiJson<{
        data?: { items?: IgnoreRule[] };
      }>('/api/v1/ignore-rules');
      if (response.ok && data?.data?.items) {
        setIgnoreRules(data.data.items);
      }
    } catch {
      // ignore initial load errors cleanly
    }
  };

  const fetchLatestAuditLog = useCallback(async () => {
    if (!hasRoleAccess(authSession?.role, 'auditor', ['auditor', 'admin'])) {
      setLatestAuditLog(null);
      return;
    }
    try {
      const { response, data } = await apiJson<{
        data?: {
          items?: Array<{
            action?: string;
            actor?: string;
            createdAt?: string;
            targetId?: string;
            detail?: Record<string, unknown>;
          }>;
        };
      }>('/api/v1/audit-logs?limit=1');
      const item = response.ok ? data?.data?.items?.[0] : undefined;
      if (item) {
        const detail = item.detail || {};
        const detailHint = detail.verdict
          ? `结论 ${String(detail.verdict)}`
          : detail.fieldKey
            ? `字段 ${String(detail.fieldKey)}`
            : item.targetId
              ? `目标 ${item.targetId}`
              : '';
        setLatestAuditLog({
          action: item.action || 'AUDIT',
          actor: item.actor || 'system',
          at: item.createdAt || '',
          summary: detailHint,
        });
      }
    } catch {
      // keep silent when offline
    }
  }, [authSession?.role]);

  const handleToggleCompareFocusField = useCallback((fieldKey: string) => {
    setDefaultFocusKeys((prev) =>
      prev.includes(fieldKey)
        ? prev.filter((k) => k !== fieldKey)
        : [...prev, fieldKey]
    );
  }, []);

  const handleQuickExempt = async (draft: QuickExemptDraft) => {
    const { response, data } = await apiJson<{ error?: { message?: string } }>(
      '/api/v1/ignore-rules',
      {
        method: 'POST',
        headers: jsonHeaders(),
        body: JSON.stringify(draft),
      }
    );
    if (!response.ok) {
      throw new Error(data?.error?.message || '加入白名单失败');
    }
    await fetchIgnoreRules();
    void fetchLatestAuditLog();
    setLiveAiTimeline((prev) => [
      ...prev,
      {
        id: `tl-manual-exempt-${Date.now()}-${draft.fieldKey || draft.name}`,
        timestamp: new Date().toISOString(),
        stage: 'manual_exempt',
        stageLabel: '人工豁免确认',
        role: 'manual_confirmation',
        engine: `human_reviewer (${formatOperatorDisplay(operatorIdentity)})`,
        verdict: 'EXEMPTED',
        summary: `人工将「${draft.name}」加入白名单豁免（理由：${draft.reason || '已人工确认合理差异'}）`,
        adopted: true,
        adoptionReason: '人工白名单豁免生效，已写入规则库与操作审计日志',
      },
    ]);
  };

  const fetchVerificationRecords = async (scope: 'exclude' | 'only' = recordsScope) => {
    setRecordsLoading(true);
    setRecordsError(null);
    try {
      const { response, data } = await apiJson<{
        data?: { records?: VerificationRecord[]; trashedCount?: number };
        error?: { message?: string };
      }>(`/api/v1/verification-records?deleted=${scope}&limit=200`);
      if (!response.ok || !data?.data?.records) {
        throw new Error(data?.error?.message || '获取对比验证记录失败');
      }
      const rows = data.data.records || [];
      setVerificationRecords(rows);
      if (typeof data.data.trashedCount === 'number') {
        setTrashedCount(data.data.trashedCount);
      }
      if (scope === 'exclude') {
        setActiveSummary({
          total: rows.length,
          pass: rows.filter((r) => r.verdict === 'PASS').length,
        });
      }
    } catch (err) {
      setRecordsError(
        err instanceof Error ? err.message : '加载验证记录失败'
      );
    } finally {
      setRecordsLoading(false);
    }
  };

  useEffect(() => {
    if (!authSession) return;
    apiJson<{ data?: { username?: string; role?: string; orgName?: string } }>('/api/v1/sessions/current')
      .then(({ response, data }) => {
        if (response.status === 401) {
          clearAuthSession();
          setAuthSession(null);
          return;
        }
        if (response.ok && data?.data?.username) {
          const next: AuthSession = {
            token: authSession.token,
            username: data.data.username,
            role: data.data.role || authSession.role,
            orgName: data.data.orgName || authSession.orgName || '总公司',
          };
          saveAuthSession(next);
          if (
            next.username !== authSession.username ||
            next.role !== authSession.role ||
            next.orgName !== authSession.orgName
          ) {
            setAuthSession(next);
          }
        }
      })
      .catch(() => {
        // 离线或后端未就绪时保留本地已存会话
      });
  }, [authSession]);

  useEffect(() => {
    if (!authSession) return;
    apiJson<{
      data?: { settings?: WorkbenchSettings; adminTokenRequired?: boolean };
    }>('/api/v1/workbench-settings')
      .then(({ data }) => {
        const fields = data?.data?.settings?.focusFields;
        if (fields && fields.length > 0) setDefaultFocusKeys(fields);
        if (typeof data?.data?.settings?.llmAssist?.enabled === 'boolean') {
          setTaskLlmEnabled(data.data.settings.llmAssist.enabled);
        }
        if (typeof data?.data?.adminTokenRequired === 'boolean') {
          setAdminTokenRequired(data.data.adminTokenRequired);
        }
      })
      .catch(() => {});
  }, [authSession]);

  useEffect(() => {
    if (!authSession) return;
    apiJson<{
      data?: {
        modelPlatformConfigured?: boolean;
        modelPlatformModel?: string;
        providers?: DomesticVisionProviderInfo[];
      };
    }>('/api/v1/pdf/vision-health')
      .then(({ data }) => {
        const health = data?.data;
        if (typeof health?.modelPlatformConfigured === 'boolean') {
          setModelPlatformConfigured(health.modelPlatformConfigured);
        }
        if (
          typeof health?.modelPlatformModel === 'string' &&
          health.modelPlatformModel
        ) {
          setModelPlatformModel(health.modelPlatformModel);
        }
        if (Array.isArray(health?.providers)) {
          setVisionProviders(health.providers);
        }
      })
      .catch(() => {
        // 视觉服务未启动时保持未配置，页面仍可使用本地 OCR。
      });

    void fetchVerificationRecords('exclude');
    void fetchIgnoreRules();
    void fetchLatestAuditLog();
    void fetchAiInvocations();
  }, [authSession, fetchLatestAuditLog, fetchAiInvocations]);

  const parsedData = useMemo(() => parseInsuranceXml(''), []);

  const hasUploadedPdf = Boolean(oldPdf || newPdf);

  // Compute diffs & dual-PDF core field checks + per-page elements
  const threeWayResult = useMemo(() => {
    if (!hasUploadedPdf) {
      return {
        checks: [],
        diffs: [] as ContractFieldDiff[],
        lineDiffs: [],
      };
    }

    return reconcileThreeWay(
      parsedData,
      '',
      oldPdf?.pages || [],
      newPdf?.pages || []
    );
  }, [hasUploadedPdf, parsedData, oldPdf, newPdf]);

  const usingEngineCoreChecks = Boolean(
    enginePhase === 'succeeded' &&
      engineTask &&
      (
        (Array.isArray(engineTask.coreChecks) && engineTask.coreChecks.length > 0) ||
        (engineTask.documentType && engineTask.documentType !== 'policy_contract')
      )
  );

  const activeSourceChecks = useMemo(
    () =>
      usingEngineCoreChecks && engineTask
        ? mapEngineCoreChecksToThreeWay(engineTask)
        : threeWayResult.checks,
    [usingEngineCoreChecks, engineTask, threeWayResult.checks]
  );

  const activePolicyNo = useMemo(() => {
    if (engineTask?.documentIdentity) {
      return engineTask.documentIdentity.policyNo || '';
    }
    return resolvePolicyContractNo({
      oldPdf,
      newPdf,
      checks: activeSourceChecks,
    });
  }, [engineTask, oldPdf, newPdf, activeSourceChecks]);

  const activeProductName = useMemo(() => {
    const riskCheck = activeSourceChecks.find(
      (c) => c.fieldKey === 'RiskName' || c.fieldKey === 'ProductName'
    );
    return (
      engineTask?.documentIdentity?.displayTitle ||
      riskCheck?.newPdfValue ||
      riskCheck?.oldPdfValue ||
      ''
    );
  }, [engineTask, activeSourceChecks]);

  const exemptApplied = useMemo(
    () =>
      applyIgnoreRulesClient(
        ignoreRules,
        {
          policyNo: activePolicyNo,
          productName: activeProductName,
          oldFileName: oldPdf?.fileName,
          newFileName: newPdf?.fileName,
        },
        activeSourceChecks,
        engineTask?.diffs || []
      ),
    [
      ignoreRules,
      activePolicyNo,
      activeProductName,
      oldPdf?.fileName,
      newPdf?.fileName,
      activeSourceChecks,
      engineTask?.diffs,
    ]
  );

  const effectiveEngineTask = useMemo(() => {
    if (!engineTask) return null;
    const activeEngineDiffs = exemptApplied.engineDiffs.filter((d) => !d.exempted);
    const highRiskCount = activeEngineDiffs.filter((d) => d.risk === 'high').length;
    const reviewCount = activeEngineDiffs.filter((d) => d.needsReview).length;
    return {
      ...engineTask,
      diffs: exemptApplied.engineDiffs,
      summary: {
        ...engineTask.summary,
        diffCount: activeEngineDiffs.length,
        highRiskCount,
        reviewCount,
      },
    };
  }, [engineTask, exemptApplied.engineDiffs]);

  const exemptedFieldKeys = useMemo(
    () =>
      new Set(
        exemptApplied.checks.filter((c) => c.exempted).map((c) => c.fieldKey)
      ),
    [exemptApplied.checks]
  );

  const diffs = useMemo(() => {
    if (usingEngineCoreChecks) {
      return exemptApplied.checks
        .filter(
          (chk) =>
            !chk.exempted &&
            (chk.status === 'NEW_PLATFORM_ERR' ||
              chk.status === 'BOTH_DIFF' ||
              chk.status === 'OLD_PLATFORM_DIFF')
        )
        .map((chk): ContractFieldDiff => ({
          id: `diff-${chk.fieldKey}`,
          fieldKey: chk.fieldKey,
          fieldLabel: chk.fieldLabel,
          page: chk.page,
          xmlXPath: chk.xmlXPath,
          severity: chk.status === 'OLD_PLATFORM_DIFF' ? 'major' : 'blocker',
          category: 'FALLBACK_EMPTY_FIELD',
          xmlValue: chk.xmlValue,
          oldPlatformValue: chk.oldPdfValue,
          newPlatformValue: chk.newPdfValue,
          bbox: { x: 0, y: 0, w: 0, h: 0 },
          rootCause: chk.note || '核对字段存在差异',
          fixRecommendation: '请人工复核双版文档字段差异',
          impactAnalysis: '文档关键字段差异',
          vtsPatch: '',
          xslfoPatch: '',
          javaPatch: '',
        }));
    }
    return threeWayResult.diffs.filter((d) => !exemptedFieldKeys.has(d.fieldKey));
  }, [usingEngineCoreChecks, exemptApplied.checks, threeWayResult.diffs, exemptedFieldKeys]);
  const stats = useMemo(() => calculateDiffStats(diffs), [diffs]);
  const activeEngineDocType =
    effectiveEngineTask?.documentType ||
    effectiveEngineTask?.documentIdentity?.documentType ||
    (selectedDocumentType !== 'auto' ? selectedDocumentType : undefined);
  const headlineDiffCount = useMemo(() => {
    if (enginePhase === 'succeeded' && effectiveEngineTask) {
      return filterSidebarEngineDiffs(
        effectiveEngineTask.diffs.filter((d) => !d.exempted),
        activeEngineDocType,
        effectiveEngineTask.verificationMode,
      ).length;
    }
    return diffs.length;
  }, [enginePhase, effectiveEngineTask, activeEngineDocType, diffs.length]);

  useEffect(() => {
    if (!oldFile || !newFile) {
      activePdfTaskIdRef.current = null;
      pdfRunCancelRef.current = null;
      setCancellingCompare(false);
      setEngineTask(null);
      setEnginePhase('idle');
      setEngineError(null);
      setEngineStartedAtIso(null);
      setEngineProgressText('');
      setEngineProgress(null);
      setVerifySettled(false);
      return;
    }
    setVerifySettled(false);
    setCancellingCompare(false);
    const token = engineToken.current + 1;
    engineToken.current = token;
    activePdfTaskIdRef.current = null;
    setEnginePhase('running');
    setEngineError(null);
    setEngineProgressText('正在提交全量比对任务...');
    setCompareDurationMs(null);
    const startedAt = performance.now();
    const submitStartedIso = new Date().toISOString();
    setEngineStartedAtIso(submitStartedIso);
    const oldKb = Math.max(1, Math.round(oldFile.size / 1024));
    const newKb = Math.max(1, Math.round(newFile.size / 1024));
    const initialSubmitStep: PdfCompareProgressStep = {
      stage: 'submit',
      label: '提交双版对比任务',
      status: 'running',
      message: `正在上传基准文档「${oldFile.name}」(${oldKb} KB) 与目标文档「${newFile.name}」(${newKb} KB)...`,
      percent: 0,
      startedAt: submitStartedIso,
      updatedAt: submitStartedIso,
      finishedAt: null,
      elapsedMs: 0,
      updates: [`上传基准文档「${oldFile.name}」(${oldKb} KB) 与目标文档「${newFile.name}」(${newKb} KB)`],
    };
    setEngineProgress({
      stage: 'submit',
      label: initialSubmitStep.label,
      message: initialSubmitStep.message,
      percent: 0,
      startedAt: submitStartedIso,
      updatedAt: submitStartedIso,
      elapsedMs: 0,
      steps: [initialSubmitStep],
    });
    let submitDoneStep: PdfCompareProgressStep | null = null;
    const syncBackendProgress = (task: PdfCompareTask) => {
      const nowIso = new Date().toISOString();
      if (task.createdAt) {
        setEngineStartedAtIso(task.createdAt);
      }
      if (!submitDoneStep) {
        submitDoneStep = {
          ...initialSubmitStep,
          status: 'completed',
          message: `任务 ${task.id} 已受理，已交由后端引擎处理`,
          finishedAt: nowIso,
          updatedAt: nowIso,
          elapsedMs: Math.max(1, Math.round(performance.now() - startedAt)),
          updates: [`已提交至后端比对引擎（任务编号 ${task.id}）`],
        };
      }
      const backendProg = task.progress;
      const backendSteps = Array.isArray(backendProg?.steps) && backendProg.steps.length > 0
        ? backendProg.steps
        : [
            {
              stage: backendProg?.stage || task.status,
              label: backendProg?.label || (task.status === 'queued' ? '任务排队调度' : '全量引擎比对中'),
              status: 'running' as const,
              message:
                backendProg?.message ||
                (task.status === 'queued' ? '比对任务排队执行中...' : '全量对比引擎扫描中...'),
              percent: backendProg?.percent ?? 0,
              startedAt: task.createdAt || nowIso,
              updatedAt: nowIso,
              finishedAt: null,
              elapsedMs: Math.max(0, Math.round(performance.now() - startedAt)),
            },
          ];
      const msg =
        backendProg?.message ||
        (task.status === 'queued' ? '比对任务排队执行中...' : '全量对比引擎扫描中...');
      setEngineProgressText(msg);
      setEngineProgress({
        stage: backendProg?.stage || task.status,
        label: backendProg?.label || backendSteps[backendSteps.length - 1]?.label,
        message: msg,
        percent: backendProg?.percent ?? 0,
        progressSeq: backendProg?.progressSeq,
        startedAt: submitStartedIso,
        updatedAt: backendProg?.updatedAt || nowIso,
        elapsedMs: Math.max(0, Math.round(performance.now() - startedAt)),
        steps: [submitDoneStep, ...backendSteps],
      });
    };
    const form = new FormData();
    form.append('old_pdf', oldFile, oldFile.name);
    form.append('new_pdf', newFile, newFile.name);
    form.append('documentType', selectedDocumentType);
    form.append('verificationMode', selectedVerificationMode);
    if (selectedVerificationMode === 'strict' && selectedDocumentProfile && selectedDocumentProfile !== 'none') {
      form.append('documentProfile', selectedDocumentProfile);
    }
    form.append('llmEnabled', String(selectedDocumentType === 'generic_doc' ? false : taskLlmEnabled));
    const controller = new AbortController();
    let active = true;
    let activeTaskId: string | null = null;
    let settled = false;
    let cancelRequested = false;
    let pollTimer: number | null = null;

    const markCancelledUi = (cancelledTask: PdfCompareTask | null, note: string) => {
      settled = true;
      activePdfTaskIdRef.current = null;
      pdfRunCancelRef.current = null;
      setCancellingCompare(false);
      const authoritativeMs =
        (cancelledTask
          ? computeTaskElapsedMs({
              status: 'cancelled',
              createdAt: cancelledTask.createdAt,
              finishedAt: cancelledTask.finishedAt,
              durationMs: cancelledTask.durationMs,
            })
          : null) ?? Math.max(1, Math.round(performance.now() - startedAt));
      setCompareDurationMs(authoritativeMs);
      if (cancelledTask) {
        setEngineTask(cancelledTask);
      }
      setEnginePhase('cancelled');
      setEngineError(null);
      setEngineProgressText('');
      setEngineProgress((prev) => {
        const nowIso = cancelledTask?.finishedAt || new Date().toISOString();
        const prevSteps = [...(prev?.steps || [initialSubmitStep])];
        if (prevSteps.length > 0) {
          const last = prevSteps[prevSteps.length - 1];
          prevSteps[prevSteps.length - 1] = {
            ...last,
            status: 'cancelled',
            message: note,
            finishedAt: nowIso,
            updatedAt: nowIso,
          };
        }
        return {
          ...(prev || { stage: 'cancelled', percent: 0 }),
          stage: 'cancelled',
          label: '已停止',
          message: note,
          updatedAt: nowIso,
          steps: prevSteps,
        };
      });
      void fetchLatestAuditLog();
    };

    const finalizeTask = (task: PdfCompareTask) => {
      settled = true;
      activePdfTaskIdRef.current = null;
      pdfRunCancelRef.current = null;
      setCancellingCompare(false);
      const authoritativeMs =
        computeTaskElapsedMs({
          status: task.status,
          createdAt: task.createdAt,
          finishedAt: task.finishedAt,
          durationMs: task.durationMs,
        }) ?? Math.max(1, Math.round(performance.now() - startedAt));
      setCompareDurationMs(authoritativeMs);
      setEngineTask(task);
      const normSt = String(task.status || '').toLowerCase();
      if (normSt === 'cancelled') {
        markCancelledUi(
          task,
          task.statement || '任务已由操作人主动停止，后端计算资源已释放，未写入最终比对结论。'
        );
        return;
      }
      const ok = normSt === 'succeeded';
      setEnginePhase(ok ? 'succeeded' : 'failed');
      if (!ok) {
        const failMsg = task.statement || task.error || '后端比对失败，结论为无法判定';
        setEngineError(failMsg);
        setEngineProgress((prev) => {
          if (!prev) return prev;
          const prevSteps = [...(prev.steps || [])];
          if (prevSteps.length > 0) {
            const last = prevSteps[prevSteps.length - 1];
            prevSteps[prevSteps.length - 1] = {
              ...last,
              status: 'failed',
              message: failMsg,
              finishedAt: task.finishedAt || new Date().toISOString(),
            };
          }
          return { ...prev, message: failMsg, steps: prevSteps };
        });
      } else {
        setEngineProgress(null);
      }
      void fetchLatestAuditLog();
      void fetchAiInvocations();
    };

    const failRun = (message: string) => {
      settled = true;
      activePdfTaskIdRef.current = null;
      pdfRunCancelRef.current = null;
      setCancellingCompare(false);
      setCompareDurationMs(Math.max(1, Math.round(performance.now() - startedAt)));
      setEnginePhase('failed');
      setEngineTask(null);
      setEngineError(message);
      setEngineProgress((prev) => {
        const nowIso = new Date().toISOString();
        const prevSteps = [...(prev?.steps || [initialSubmitStep])];
        const last = prevSteps[prevSteps.length - 1];
        prevSteps[prevSteps.length - 1] = {
          ...last,
          status: 'failed',
          message,
          finishedAt: nowIso,
          updatedAt: nowIso,
        };
        return {
          ...(prev || { stage: 'submit', percent: 0 }),
          message,
          updatedAt: nowIso,
          steps: prevSteps,
        };
      });
    };

    const pollTask = async (taskId: string) => {
      if (!active || token !== engineToken.current || settled || cancelRequested) return;
      try {
        const { response, data } = await apiJson<{
          data?: { task?: PdfCompareTask };
          error?: { message?: string };
        }>(`/api/v1/pdf-compare/tasks/${encodeURIComponent(taskId)}`, {
          method: 'GET',
          signal: controller.signal,
        });
        if (!active || token !== engineToken.current || settled || cancelRequested) return;
        if (!response.ok || !data.data?.task) {
          failRun(data.error?.message || '获取比对任务状态失败，结论为无法判定');
          return;
        }
        const task = data.data.task;
        if (task.status === 'queued' || task.status === 'running') {
          syncBackendProgress(task);
          pollTimer = window.setTimeout(() => void pollTask(taskId), 1200);
          return;
        }
        setEngineProgressText('');
        finalizeTask(task);
      } catch (err: unknown) {
        if (!active || token !== engineToken.current || settled || cancelRequested) return;
        if (err instanceof DOMException && err.name === 'AbortError') return;
        failRun(err instanceof Error ? err.message : '后端比对失败，结论为无法判定');
      }
    };

    // Expose real backend cancellation callback for the "停止对比" buttons
    pdfRunCancelRef.current = async () => {
      if (settled || cancelRequested) return;
      cancelRequested = true;
      setCancellingCompare(true);
      if (pollTimer !== null) {
        window.clearTimeout(pollTimer);
        pollTimer = null;
      }
      const tid = activeTaskId;
      if (!tid) {
        controller.abort();
        markCancelledUi(null, '已停止正在提交的双版 PDF 对比任务。');
        return;
      }
      controller.abort();
      try {
        const resp = await cancelPdfCompareTask(tid);
        if (!active || token !== engineToken.current) return;
        const cancelledTask = resp.task || null;
        if (cancelledTask && String(cancelledTask.status || '').toLowerCase() === 'succeeded') {
          // Task finished just before cancel reached the backend — reflect honest server outcome
          finalizeTask(cancelledTask);
          return;
        }
        const extNote =
          typeof resp.leaseCancel?.externalCancelNote === 'string' && resp.leaseCancel.externalCancelNote
            ? ` ${resp.leaseCancel.externalCancelNote}`
            : '';
        markCancelledUi(
          cancelledTask,
          `任务 ${tid} 已由操作人主动停止，后端子进程与计算资源已释放，未写入最终比对结论。${extNote}`
        );
      } catch (err) {
        if (!active || token !== engineToken.current) return;
        cancelRequested = false;
        setCancellingCompare(false);
        setEngineError(err instanceof Error ? err.message : '停止对比任务失败，请重试');
        // Keep polling so UI stays consistent with backend state
        pollTimer = window.setTimeout(() => void pollTask(tid), 800);
      }
    };

    apiJson<{ data?: { task?: PdfCompareTask }; error?: { message?: string } }>(
      '/api/v1/pdf-compare/tasks?async=true',
      { method: 'POST', body: form, signal: controller.signal }
    )
      .then(({ response, data }) => {
        if (!active || token !== engineToken.current) return;
        if (cancelRequested) {
          const orphanId = data.data?.task?.id;
          if (orphanId) {
            void cancelPdfCompareTask(orphanId).catch(() => undefined);
          }
          return;
        }
        if (!response.ok || !data.data?.task) {
          failRun(data.error?.message || '后端比对失败，结论为无法判定');
          return;
        }
        const task = data.data.task;
        activeTaskId = task.id;
        activePdfTaskIdRef.current = task.id;
        if (task.status === 'queued' || task.status === 'running') {
          syncBackendProgress(task);
          pollTimer = window.setTimeout(() => void pollTask(task.id), 1000);
          return;
        }
        setEngineProgressText('');
        finalizeTask(task);
      })
      .catch((err: unknown) => {
        if (!active || token !== engineToken.current || cancelRequested) return;
        if (err instanceof DOMException && err.name === 'AbortError') return;
        failRun(err instanceof Error ? err.message : '后端比对失败，结论为无法判定');
      });

    return () => {
      active = false;
      pdfRunCancelRef.current = null;
      if (pollTimer !== null) {
        window.clearTimeout(pollTimer);
      }
      controller.abort();
      if (activeTaskId && !settled && !cancelRequested) {
        void cancelPdfCompareTask(activeTaskId).catch(() => {
          // best-effort cancel to avoid zombie comparison subprocesses
        });
      }
    };
  }, [oldFile, newFile, selectedDocumentType, selectedVerificationMode, selectedDocumentProfile, taskLlmEnabled, compareRunNonce]);

  const handleStopPdfCompare = useCallback(async () => {
    if (cancellingCompare) return;
    if (pdfRunCancelRef.current) {
      await pdfRunCancelRef.current();
      return;
    }
    // Restored running PDF task (via `/compare/pdf?taskId=PC-...`)
    const restoredId = engineTask?.id || activePdfTaskIdRef.current;
    if (!restoredId || enginePhase !== 'running') return;
    setCancellingCompare(true);
    if (restorePollTimerRef.current !== null) {
      window.clearTimeout(restorePollTimerRef.current);
      restorePollTimerRef.current = null;
    }
    try {
      const resp = await cancelPdfCompareTask(restoredId);
      const updated = resp.task;
      if (updated) {
        setEngineTask(updated);
        const normSt = String(updated.status || '').toLowerCase();
        if (normSt === 'succeeded') {
          setEnginePhase('succeeded');
          setVerifySettled(true);
        } else {
          setEnginePhase('cancelled');
          setVerifySettled(true);
          setRestoredPdfTaskNotice({
            kind: 'warning',
            taskId: updated.id,
            message: `任务 ${updated.id} 已主动停止（状态：已取消），后端计算资源已释放。`,
          });
        }
        setCompareDurationMs(
          computeTaskElapsedMs({
            status: normSt,
            createdAt: updated.createdAt,
            finishedAt: updated.finishedAt,
            durationMs: updated.durationMs,
          })
        );
      } else {
        setEnginePhase('cancelled');
      }
      void fetchLatestAuditLog();
    } catch (err) {
      setEngineError(err instanceof Error ? err.message : '停止对比任务失败，请重试');
    } finally {
      setCancellingCompare(false);
    }
  }, [cancellingCompare, enginePhase, engineTask?.id, fetchLatestAuditLog]);

  const handleRetryPdfCompare = useCallback(() => {
    if (!oldFile || !newFile) return;
    setCompareRunNonce((n) => n + 1);
  }, [oldFile, newFile]);

  const ingestPdf = async (side: 'old' | 'new', file: File) => {
    const setFile = side === 'old' ? setOldFile : setNewFile;
    const setDoc = side === 'old' ? setOldPdf : setNewPdf;
    const setSlot = side === 'old' ? setOldUpload : setNewUpload;
    const fileRef = side === 'old' ? oldUploadFile : newUploadFile;
    const failureLabel = side === 'old' ? '基准文档解析失败' : '目标文档解析失败';
    fileRef.current = file;
    setFile(file);
    setParseError(null);
    setOcrError(null);
    setSlot({ phase: 'uploading', percent: 4 });
    try {
      const { parsePdfArrayBuffer, readFileWithProgress } = await import('./utils/pdfBrowser');
      const buffer = await readFileWithProgress(file, (loaded, total) => {
        const ratio = total > 0 ? loaded / total : 0;
        setSlot({ phase: 'uploading', percent: Math.round(ratio * 35) });
      });
      setSlot({ phase: 'uploading', percent: 35 });
      const parsed = await parsePdfArrayBuffer(
        buffer,
        file.name,
        file.size,
        (current, total) => {
          const ratio = total > 0 ? current / total : 1;
          setSlot({
            phase: 'uploading',
            percent: Math.min(99, 35 + Math.round(ratio * 64)),
          });
        }
      );
      setDoc(parsed);
      setSlot({ phase: 'done', percent: 100 });
      // 上传后不做自动 OCR：PRODUCT.md 仅允许纯图片页“可走”浏览器 Tesseract，
      // 识别由「本页核对 / 全部页核对 / 识别本页图像」显式触发。
    } catch (err) {
      const message =
        err instanceof Error ? `${failureLabel}: ${err.message}` : failureLabel;
      setParseError(message);
      setSlot((prev) => ({
        phase: 'failed',
        percent: prev?.percent ?? 0,
        message,
      }));
    }
  };

  const handleUploadOldPdf = (file: File) => ingestPdf('old', file);
  const handleUploadNewPdf = (file: File) => ingestPdf('new', file);

  const handleRecognizeSinglePage = async (pageNumber: number) => {
    setOcrError(null);
    const targets: Array<{ side: 'old' | 'new'; doc: UploadedPdfDoc }> = [];
    if (oldPdf && pageNumber <= oldPdf.pageCount) {
      targets.push({ side: 'old', doc: oldPdf });
    }
    if (newPdf && pageNumber <= newPdf.pageCount) {
      targets.push({ side: 'new', doc: newPdf });
    }
    if (targets.length === 0) return;

    setOcrInProgress({
      active: true,
      current: 0,
      total: targets.length,
      label: `本地 OCR 识别第 ${pageNumber} 页`,
    });

    try {
      for (let i = 0; i < targets.length; i++) {
        const t = targets[i];
        const ocrRes = await recognizePdfPageLocally(t.doc, pageNumber, (statusText) =>
          setOcrInProgress((st) => ({ ...st, label: `第 ${pageNumber} 页: ${statusText}` }))
        );

        if (ocrRes.modelUsed) {
          const tag = ocrRes.providerUsed
            ? `${ocrRes.providerUsed} (${ocrRes.modelUsed})`
            : ocrRes.modelUsed;
          setUsedVisionModels((prev) => (prev.includes(tag) ? prev : [...prev, tag]));
        }

        if (t.side === 'old') {
          setOldPdf((prev) =>
            prev ? applyVisionResultToDoc(prev, pageNumber, ocrRes) : prev
          );
        } else {
          setNewPdf((prev) =>
            prev ? applyVisionResultToDoc(prev, pageNumber, ocrRes) : prev
          );
        }
        setOcrInProgress((st) => ({ ...st, current: i + 1 }));
      }
    } catch (err) {
      setOcrError(
        err instanceof Error ? err.message : '页面本地 OCR 识别失败'
      );
    } finally {
      setOcrInProgress({ active: false, current: 0, total: 0, label: '' });
    }
  };

  const handleBatchRecognizePending = async () => {
    setOcrError(null);
    const queue: Array<{
      side: 'old' | 'new';
      pageNumber: number;
      doc: UploadedPdfDoc;
    }> = [];

    // Force all contract pages (vector + image), not image-only pending pages.
    if (oldPdf) {
      for (const pg of oldPdf.pages) {
        queue.push({ side: 'old', pageNumber: pg.pageNumber, doc: oldPdf });
      }
    }
    if (newPdf) {
      for (const pg of newPdf.pages) {
        queue.push({ side: 'new', pageNumber: pg.pageNumber, doc: newPdf });
      }
    }

    if (queue.length === 0) return;

    const batchTotal = queue.length;
    let completedCount = 0;
    const failedPages: string[] = [];
    const dedupResultsByImage = new Map<string, VisionPageRecognitionResult>();

    setOcrInProgress({
      active: true,
      current: 0,
      total: batchTotal,
      label: '正在启动内置本地 OCR 全页识别',
    });

    try {
      const { renderPdfPageToBase64Image } = await import('./utils/pdfBrowser');

      // 复用可靠的原生文字层，仅为缺失或乱码的页面运行本地 OCR。
      for (let index = queue.length - 1; index >= 0; index -= 1) {
        const item = queue[index];
        const pageEl = item.doc.pages.find((p) => p.pageNumber === item.pageNumber)?.elements;
        if (pageHasReliableVectorText(pageEl)) {
          const vectorRes = await recognizePdfPageLocally(item.doc, item.pageNumber);
          if (item.side === 'old') {
            setOldPdf((prev) =>
              prev ? applyVisionResultToDoc(prev, item.pageNumber, vectorRes) : prev
            );
          } else {
            setNewPdf((prev) =>
              prev ? applyVisionResultToDoc(prev, item.pageNumber, vectorRes) : prev
            );
          }
          completedCount += 1;
          setOcrInProgress((st) => ({ ...st, current: completedCount }));
          queue.splice(index, 1);
        }
      }
      if (queue.length === 0) {
        return;
      }

      for (const item of queue) {
        try {
          setOcrInProgress({
            active: true,
            current: completedCount,
            total: batchTotal,
            label: `本地 OCR 识别 ${item.side === 'old' ? '旧' : '新'}P.${item.pageNumber}`,
          });

          const { base64 } = await renderPdfPageToBase64Image(
            item.doc.arrayBuffer,
            item.pageNumber
          );
          let ocrRes = dedupResultsByImage.get(base64);
          if (ocrRes) {
            ocrRes = { ...ocrRes, pageNumber: item.pageNumber };
          } else {
            ocrRes = await recognizePdfPageLocally(
              item.doc,
              item.pageNumber,
              (statusText) =>
                setOcrInProgress({
                  active: true,
                  current: completedCount,
                  total: batchTotal,
                  label: `${item.side === 'old' ? '旧' : '新'}P.${item.pageNumber}: ${statusText}`,
                })
            );
            dedupResultsByImage.set(base64, ocrRes);
          }

          if (ocrRes.modelUsed) {
            const tag = ocrRes.providerUsed
              ? `${ocrRes.providerUsed} (${ocrRes.modelUsed})`
              : ocrRes.modelUsed;
            setUsedVisionModels((prev) =>
              prev.includes(tag) ? prev : [...prev, tag]
            );
          }

          if (item.side === 'old') {
            setOldPdf((prev) =>
              prev
                ? applyVisionResultToDoc(prev, item.pageNumber, ocrRes!)
                : prev
            );
          } else {
            setNewPdf((prev) =>
              prev
                ? applyVisionResultToDoc(prev, item.pageNumber, ocrRes!)
                : prev
            );
          }
          completedCount += 1;
          setOcrInProgress((st) => ({ ...st, current: completedCount }));
        } catch (localErr) {
          failedPages.push(
            `${item.side === 'old' ? '旧' : '新'}第${item.pageNumber}页`
          );
          if (failedPages.length === 1) {
            setOcrError(
              localErr instanceof Error ? localErr.message : String(localErr)
            );
          }
        }
      }

      if (failedPages.length > 0) {
        setOcrError(
          `已完成 ${completedCount}/${batchTotal} 页本地 OCR 识别；以下页面未完成：${failedPages.join('、')}`
        );
      }
    } catch (err) {
      const msg =
        err instanceof Error ? err.message : '批量本地 OCR 识别中途发生异常';
      setOcrError(
        completedCount > 0
          ? `已成功识别 ${completedCount}/${batchTotal} 页，后续暂停：${msg}`
          : msg
      );
    } finally {
      setOcrInProgress({ active: false, current: 0, total: 0, label: '' });
    }
  };

  const runLocalPageAuditWithElements = (
    pageNumber: number,
    oldEl: PageComparableElements,
    newEl: PageComparableElements
  ) => {
    const cmp = comparePageElements(pageNumber, oldEl, newEl, parsedData);
    const hasBlocker = cmp.diffs.some((d) => d.severity === 'blocker');
    const verdict = hasBlocker ? 'CRITICAL_DIFF' : 'NEEDS_REVIEW';
    setAiAuditMap((prev) => ({
      ...prev,
      [pageNumber]: {
        loading: false,
        result: {
          pageNumber,
          verdict,
          summary:
            cmp.diffCount === 0
              ? `本地规则预审完成：第 ${pageNumber} 页（${cmp.sectionName}）共比对 ${cmp.comparableCount} 个结构化要素。整页图像待复核。`
              : `本地规则预审发现第 ${pageNumber} 页（${cmp.sectionName}）存在 ${cmp.diffCount} 项要素级差异，请重点核查目标文档对应内容。`,
          keyFindings:
            cmp.diffs.length > 0
              ? cmp.diffs
                  .slice(0, 8)
                  .map(
                    (d) =>
                      `[${d.category}] ${d.elementLabel}：基准「${d.oldValue}」vs 目标「${d.newValue}」`
                  )
              : [
                  `已核对键值对 ${Math.max(oldEl.keyValues.length, newEl.keyValues.length)} 项、表格 ${Math.max(oldEl.tables.length, newEl.tables.length)} 张，未发现异常。`,
                ],
          templateFixSuggestion:
            cmp.diffs.length > 0
              ? `核对目标文档第 ${pageNumber} 页（${cmp.sectionName}）涉及差异内容的排版、数据映射或导出配置。`
              : '页图 AI 能力已关闭，未覆盖的图像要素待复核。',
          providerUsed: '本地规则预审引擎',
          modelUsed: 'Rule Audit',
        },
      },
    }));
    setLiveAiTimeline((prev) => [
      ...prev,
      {
        id: `tl-local-page-audit-${pageNumber}-${Date.now()}`,
        timestamp: new Date().toISOString(),
        stage: 'page_audit',
        stageLabel: `第 ${pageNumber} 页规则预审`,
        role: 'deterministic_engine',
        engine: 'browser_rule_audit',
        verdict,
        summary:
          cmp.diffCount === 0
            ? `第 ${pageNumber} 页本地规则预审完成（共 ${cmp.comparableCount} 项结构化要素，页图待复核）`
            : `第 ${pageNumber} 页本地规则预审发现 ${cmp.diffCount} 项要素差异，页图待复核`,
        adopted: true,
        adoptionReason: '页级 AI 复核已暂停，由前端规则执行结构化要素预审',
      },
    ]);
  };

  const handleVerifySinglePage = async (pageNumber: number) => {
    await handleRecognizeSinglePage(pageNumber);
    await new Promise<void>((resolve) => {
      requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
    });
    const oldEl = oldPdfRef.current?.pages.find((p) => p.pageNumber === pageNumber)?.elements;
    const newEl = newPdfRef.current?.pages.find((p) => p.pageNumber === pageNumber)?.elements;
    if (!oldEl || !newEl) return;
    runLocalPageAuditWithElements(pageNumber, oldEl, newEl);
    setVerifySettled(true);
  };

  const handleOneClickVerify = async () => {
    // 全部页核对 = 全页识别后逐页 audit，与本页核对同一编排；不再走合包 one_click 场景。
    setOcrError(null);
    await handleBatchRecognizePending();
    await new Promise<void>((resolve) => {
      requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
    });
    const latestOld = oldPdfRef.current;
    const latestNew = newPdfRef.current;
    const maxPages = Math.max(
      latestOld?.pageCount ?? 0,
      latestNew?.pageCount ?? 0,
      0
    );
    if (maxPages === 0) return;
    setOcrInProgress({
      active: true,
      current: 0,
      total: maxPages,
      label: '正在逐页语义核对',
    });
    try {
      for (let page = 1; page <= maxPages; page += 1) {
        const oldEl = latestOld?.pages.find((p) => p.pageNumber === page)
          ?.elements;
        const newEl = latestNew?.pages.find((p) => p.pageNumber === page)
          ?.elements;
        setOcrInProgress({
          active: true,
          current: page,
          total: maxPages,
          label: `正在语义核对第 ${page} 页`,
        });
        if (oldEl && newEl) {
          runLocalPageAuditWithElements(page, oldEl, newEl);
        }
      }
      setVerifySettled(true);
    } catch (err) {
      setOcrError(err instanceof Error ? err.message : '全部页核对失败');
    } finally {
      setOcrInProgress({ active: false, current: 0, total: 0, label: '' });
    }
  };

  const handleResetWorkspace = () => {
    setOldPdf(null);
    setNewPdf(null);
    setOldFile(null);
    setNewFile(null);
    setEngineTask(null);
    setEnginePhase('idle');
    setEngineError(null);
    setParseError(null);
    setOcrError(null);
    setOldUpload(null);
    setNewUpload(null);
    oldUploadFile.current = null;
    newUploadFile.current = null;
    setAiAuditMap({});
    setUsedVisionModels([]);
    setSelectedDiffId(null);
    setLiveAiInvocations([]);
    setLiveAiTimeline([]);
  };

  const exportSelectedVerificationRecords = async (
    format: 'zip' | 'html' | 'markdown' = 'zip'
  ) => {
    if (selectedExportIds.length === 0) return;
    try {
      await downloadRecordsExport(selectedExportIds, format);
    } catch (err) {
      setRecordsError(err instanceof Error ? err.message : '批量导出验证记录失败');
    }
  };

  // Compute current verification record preview from active workspace state
  const currentVerificationMode: VerificationMode =
    oldPdf && newPdf
      ? 'THREE_WAY_REAL'
      : oldPdf
      ? 'OLD_PDF_ONLY'
      : newPdf
      ? 'NEW_PDF_ONLY'
      : 'DEMO_BASELINE';

  const currentSnapshotPreview = useMemo(() => {
    const allPages = [...(oldPdf?.pages || []), ...(newPdf?.pages || [])];
    const pendingCount = allPages.filter(
      (p) => p.elements?.needsVisionOcr
    ).length;

    const checks = exemptApplied.checks;
    const matchedCount = checks.filter(
      (c) =>
        c.status === 'MATCH' ||
        c.status === 'OLD_MATCH_XML_ONLY' ||
        c.status === 'NEW_MATCH_XML_ONLY'
    ).length;

    const singleSideDiffCount = checks.filter(
      (c) =>
        !c.exempted &&
        (c.status === 'NEW_PLATFORM_ERR' ||
          c.status === 'OLD_PLATFORM_DIFF' ||
          c.status === 'BOTH_DIFF')
    ).length;

    const diffCount =
      currentVerificationMode === 'THREE_WAY_REAL' ||
      currentVerificationMode === 'DEMO_BASELINE'
        ? diffs.length
        : Math.max(diffs.length, singleSideDiffCount);

    const hasLocalOcrPreview = allPages.some(
      (p) =>
        p.elements?.recognitionMode === 'LOCAL_OCR' ||
        p.elements?.ocrEngineType === 'local-tesseract'
    );

    const suggestedVerdict: VerificationVerdict =
      currentVerificationMode === 'OLD_PDF_ONLY' ||
      currentVerificationMode === 'NEW_PDF_ONLY'
        ? diffCount > 0
          ? 'FAIL'
          : 'PENDING_RETEST'
        : hasLocalOcrPreview
          ? diffCount > 0
            ? 'FAIL'
            : 'PENDING_RETEST'
          : diffCount === 0
            ? 'PASS'
            : 'FAIL';

    const fallbackPolicyNo = resolvePolicyContractNo({
      oldPdf,
      newPdf,
      checks,
    });
    const archiveIdentity = resolveArchiveIdentityPayload({
      engineTask: effectiveEngineTask,
      fallbackPolicyNo,
      selectedDocumentType,
    });
    const prtCheck = checks.find((c) => c.fieldKey === 'PrtNo');
    const riskCheck = checks.find((c) => c.fieldKey === 'RiskName' || c.fieldKey === 'ProductName');
    const appntCheck = checks.find((c) => c.fieldKey === 'AppntName' || c.fieldKey === 'InsurerName');

    return {
      documentType: archiveIdentity.documentType,
      documentKey: archiveIdentity.documentKey,
      policyNo: archiveIdentity.policyNo,
      prtNo: prtCheck?.newPdfValue || prtCheck?.oldPdfValue || '',
      productName:
        effectiveEngineTask?.documentIdentity?.displayTitle ||
        riskCheck?.newPdfValue ||
        riskCheck?.oldPdfValue ||
        '',
      applicantName: appntCheck?.newPdfValue || appntCheck?.oldPdfValue || '',
      mode: currentVerificationMode,
      xmlFileName: '',
      oldPdfFileName: oldPdf?.fileName || '',
      oldPdfPageCount: oldPdf?.pageCount || 0,
      newPdfFileName: newPdf?.fileName || '',
      newPdfPageCount: newPdf?.pageCount || 0,
      hasLocalOcrPreview,
      suggestedVerdict,
      stats: {
        totalChecks: checks.length,
        matchedCount,
        diffCount,
        blockerCount: stats.blocker,
        majorCount: stats.major,
        minorCount: stats.minor,
        exemptedCount: exemptApplied.exemptedCount,
        recognizedPages: allPages.length - pendingCount,
        totalPages: allPages.length,
      },
      visionModelsUsed: usedVisionModels,
    };
  }, [
    oldPdf,
    newPdf,
    exemptApplied.checks,
    exemptApplied.exemptedCount,
    diffs.length,
    currentVerificationMode,
    stats,
    usedVisionModels,
  ]);

  const handleCreateVerificationRecord = async (input: {
    verdict: VerificationVerdict;
    reviewer: string;
    notes: string;
    focusFields: string[];
  }) => {
    setSavingRecord(true);
    setRecordsError(null);
    try {
      const fallbackPolicyNo = resolvePolicyContractNo({
        oldPdf,
        newPdf,
        checks: threeWayResult.checks,
      });
      const archiveIdentity = resolveArchiveIdentityPayload({
        engineTask,
        fallbackPolicyNo,
        selectedDocumentType,
      });
      const { documentType, documentKey, policyNo } = archiveIdentity;
      if (!documentKey) {
        throw new Error(
          '未能解析文档标识。请确认上传的 PDF 内容或文件名完整。'
        );
      }
      const checksSnapshot = exemptApplied.checks.map((c) => ({
        fieldKey: c.fieldKey,
        fieldLabel: c.fieldLabel,
        xmlValue: c.xmlValue,
        oldPdfValue: c.oldPdfValue,
        newPdfValue: c.newPdfValue,
        status: c.status,
        note: c.note,
        oldPage: c.oldPage ?? c.page,
        newPage: c.newPage ?? c.page,
        exempted: c.exempted,
        exemptRuleId: c.exemptRuleId,
        exemptRuleName: c.exemptRuleName,
        exemptReason: c.exemptReason,
      }));

      // 保存前：核心字段 AI 终验（未配置基座时服务端降级规则终验，并应用白名单）
      const finalRes = await apiJson<{
        data?: {
          finalVerify?: {
            verdict?: VerificationVerdict;
            summary?: string;
            engine?: string;
            verifyEngine?: VerifyEngineSource;
            aiUsed?: boolean;
            aiTrace?: AiInvocationRecord;
            aiTimeline?: AiTimelineEvent[];
          };
        };
        error?: { message?: string };
      }>('/api/v1/pdf/final-verifications', {
        method: 'POST',
        headers: jsonHeaders(),
        body: JSON.stringify({
          documentType,
          documentKey,
          policyNo,
          productName:
            engineTask?.documentIdentity?.displayTitle ||
            currentSnapshotPreview.productName,
          oldPdfFileName: currentSnapshotPreview.oldPdfFileName,
          newPdfFileName: currentSnapshotPreview.newPdfFileName,
          focusFields: input.focusFields,
          compareTaskId: engineTask?.id,
          ...(!engineTask?.id ? { checksSnapshot } : {}),
        }),
      });
      if (!finalRes.response.ok || !finalRes.data?.data?.finalVerify) {
        throw new Error(
          finalRes.data?.error?.message || '核心字段终验失败，未写入台账'
        );
      }
      const finalVerify = finalRes.data.data.finalVerify;
      if (finalVerify.aiTrace) {
        const trace = finalVerify.aiTrace;
        setLiveAiInvocations((prev) =>
          prev.some((c) => c.traceId === trace.traceId) ? prev : [trace, ...prev]
        );
      }
      if (Array.isArray(finalVerify.aiTimeline) && finalVerify.aiTimeline.length > 0) {
        const nextEvents = finalVerify.aiTimeline;
        setLiveAiTimeline((prev) => [...prev, ...nextEvents]);
      }
      const resolvedVerifyEngine: VerifyEngineSource =
        currentSnapshotPreview.hasLocalOcrPreview
          ? 'local_ocr_preview'
          : finalVerify.verifyEngine || (finalVerify.aiUsed ? 'ai_final' : 'rule_fallback');

      let finalVerdict: VerificationVerdict =
        finalVerify.verdict &&
        ['PASS', 'FAIL', 'PENDING_RETEST'].includes(finalVerify.verdict)
          ? finalVerify.verdict
          : input.verdict;
      if (resolvedVerifyEngine === 'local_ocr_preview' && finalVerdict === 'PASS') {
        finalVerdict = 'PENDING_RETEST';
      }
      // A1-6: 客户端不得绕过后端引擎权威裁定写入 PASS
      if (engineTask?.verdict === '存在异常') {
        finalVerdict = 'FAIL';
      } else if (
        (engineTask?.verdict === '无法判定' || engineTask?.verdict === '需复核') &&
        finalVerdict === 'PASS'
      ) {
        finalVerdict = 'PENDING_RETEST';
      }

      const finalNotes = [
        input.notes,
        resolvedVerifyEngine === 'local_ocr_preview'
          ? '[OCR提示] 仅本地 OCR 预览，不作为双版本一致结论'
          : '',
        `[终验/${finalVerify.engine || 'unknown'}] ${finalVerify.summary || ''}`,
        `[关注字段] ${input.focusFields.join(', ')}`,
      ]
        .filter(Boolean)
        .join('\n');

      const payload = {
        ...currentSnapshotPreview,
        documentType,
        documentKey,
        policyNo,
        productName:
          engineTask?.documentIdentity?.displayTitle ||
          currentSnapshotPreview.productName,
        verdict: finalVerdict,
        reviewer: input.reviewer || formatOperatorDisplay(operatorIdentity),
        notes: finalNotes,
        source: 'MANUAL',
        verifyEngine: resolvedVerifyEngine,
        compareTaskId: engineTask?.id || null,
        compareDiffsSnapshot: exemptApplied.engineDiffs,
        checksSnapshot,
        topDiffsSummary: [
          `[focus] ${input.focusFields.join(', ')}`,
          `[final] ${finalVerify.summary || ''}`,
          ...diffs
            .slice(0, 8)
            .map((d) => `[${d.severity}] ${d.fieldLabel}: ${d.rootCause}`),
        ],
        visionModelsUsed: finalVerify.aiUsed
          ? [...(currentSnapshotPreview.visionModelsUsed || []), 'AI 基座终验']
          : currentSnapshotPreview.visionModelsUsed,
      };
      const { response, data } = await apiJson<{
        data?: { record?: VerificationRecord };
        error?: { message?: string };
      }>('/api/v1/verification-records', {
        method: 'POST',
        headers: jsonHeaders(),
        body: JSON.stringify(payload),
      });
      let created = data?.data?.record;
      if (!response.ok || !created) {
        throw new Error(data?.error?.message || '保存对比验证记录失败');
      }
      // Single-side PDF fallback without engineTask: upload PDF(s) to crop context evidence
      if (!engineTask?.id && (oldFile || newFile)) {
        try {
          const evForm = new FormData();
          if (oldFile) evForm.append('old_pdf', oldFile, oldFile.name);
          if (newFile) evForm.append('new_pdf', newFile, newFile.name);
          const evRes = await apiJson<{ data?: { record?: VerificationRecord } }>(
            `/api/v1/verification-records/${created.id}/evidence`,
            { method: 'POST', body: evForm }
          );
          if (evRes.response.ok && evRes.data?.data?.record) {
            created = evRes.data.data.record;
          }
        } catch {
          // evidence upload failure must not block ledger archive
        }
      }
      if (recordsScope === 'exclude') {
        setVerificationRecords((prev) => [created, ...prev]);
      } else {
        setRecordsScope('exclude');
        await fetchVerificationRecords('exclude');
      }
      setActiveSummary((prev) => ({
        total: prev.total + 1,
        pass: prev.pass + (created.verdict === 'PASS' ? 1 : 0),
      }));
      setAnalyticsRefreshTrigger((n) => n + 1);
      void fetchLatestAuditLog();
      setLiveAiTimeline((prev) => [
        ...prev,
        {
          id: `tl-manual-archive-${created.id}`,
          timestamp: created.createdAt || new Date().toISOString(),
          stage: 'manual_archive',
          stageLabel: '人工确认并归档台账',
          role: 'manual_confirmation',
          engine: `human_reviewer (${created.reviewer})`,
          verdict: created.verdict,
          summary: `复核人「${created.reviewer}」已确认最终结论 ${created.verdict} 并归档台账（记录 ID：${created.id}）`,
          adopted: true,
          adoptionReason: '人工复核归档结论已落库并写入操作审计日志',
        },
      ]);
    } catch (err) {
      setRecordsError(
        err instanceof Error ? err.message : '保存对比验证记录失败'
      );
      throw err;
    } finally {
      setSavingRecord(false);
    }
  };

  const handleUpdateVerificationRecord = async (
    id: string,
    patch: {
      verdict?: VerificationVerdict;
      reviewer?: string;
      notes?: string;
    }
  ) => {
    setRecordsError(null);
    const { response, data } = await apiJson<{
      data?: { record?: VerificationRecord };
      error?: { message?: string };
    }>(`/api/v1/verification-records/${id}`, {
      method: 'PATCH',
      headers: jsonHeaders(),
      body: JSON.stringify(patch),
    });
    if (!response.ok || !data?.data?.record) {
      const msg = data?.error?.message || '更新验证记录失败';
      setRecordsError(msg);
      throw new Error(msg);
    }
    setVerificationRecords((prev) =>
      prev.map((r) => (r.id === id ? data.data!.record! : r))
    );
    setAnalyticsRefreshTrigger((n) => n + 1);
  };

  const handleDeleteVerificationRecord = async (id: string) => {
    setRecordsError(null);
    const target = verificationRecords.find((r) => r.id === id);
    const { response, data } = await apiJson<{
      data?: { deleted?: boolean };
      error?: { message?: string };
    }>(`/api/v1/verification-records/${id}`, {
      method: 'DELETE',
    });
    if (!response.ok || !data?.data?.deleted) {
      const msg = data?.error?.message || '删除验证记录失败';
      setRecordsError(msg);
      throw new Error(msg);
    }
    setVerificationRecords((prev) => prev.filter((r) => r.id !== id));
    setSelectedExportIds((prev) => prev.filter((eid) => eid !== id));
    setTrashedCount((prev) => prev + 1);
    setActiveSummary((prev) => ({
      total: Math.max(0, prev.total - 1),
      pass: Math.max(0, prev.pass - (target?.verdict === 'PASS' ? 1 : 0)),
    }));
    setAnalyticsRefreshTrigger((n) => n + 1);
  };

  const handleRestoreVerificationRecord = async (id: string) => {
    setRecordsError(null);
    const { response, data } = await apiJson<{
      data?: { restored?: boolean; record?: VerificationRecord };
      error?: { message?: string };
    }>(`/api/v1/verification-records/${id}/restorations`, {
      method: 'POST',
    });
    if (!response.ok || !data?.data?.restored) {
      const msg = data?.error?.message || '恢复验证记录失败';
      setRecordsError(msg);
      throw new Error(msg);
    }
    const restoredRec = data.data.record;
    setTrashedCount((prev) => Math.max(0, prev - 1));
    setActiveSummary((prev) => ({
      total: prev.total + 1,
      pass: prev.pass + (restoredRec?.verdict === 'PASS' ? 1 : 0),
    }));
    if (recordsScope === 'only') {
      setVerificationRecords((prev) => prev.filter((r) => r.id !== id));
    } else {
      await fetchVerificationRecords(recordsScope);
    }
    setAnalyticsRefreshTrigger((n) => n + 1);
  };

  const handleChangeRecordsScope = (nextScope: 'exclude' | 'only') => {
    setRecordsScope(nextScope);
    setSelectedExportIds([]);
    void fetchVerificationRecords(nextScope);
  };

  const handleQuickSaveRecordClick = () => {
    openLedger('records');
    setSaveRecordFormOpen(true);
  };

  const [multiFormatResult, setMultiFormatResult] = useState<UnifiedComparisonResult | null>(null);
  const [commandPaletteOpen, setCommandPaletteOpen] = useState<boolean>(false);
  const [restoreMultiTaskId, setRestoreMultiTaskId] = useState<string | null>(null);

  // Lock domain strategy automatically by workspace mode:
  // generic PDF Compare uses 'generic_doc', while Business Verification locks policy/manual strategies.
  useEffect(() => {
    if (isPolicyVerifyPath(routePath)) {
      setSelectedDocumentType('policy_contract');
    } else if (isManualVerifyPath(routePath)) {
      setSelectedDocumentType('product_manual');
    } else if (multiFormatRouteFromPath(routePath) === null && tabFromPath(routePath) === 'visual') {
      setSelectedDocumentType('generic_doc');
    }
  }, [routePath]);

  const handleSidebarNavigate = (item: SidebarNavItem) => {
    if (item.tab !== 'visual' && focusMode) {
      setFocusMode(false);
    }
    if (item.path === EVIDENCE_PATH) {
      setLedgerView('files');
    } else if (item.path === TAB_PATH.reconciliation) {
      setLedgerView('records');
    }
    go(item.path);
  };

  const activeMultiFormatMode = multiFormatRouteFromPath(routePath);
  const pdfWorkspaceMode = resolvePdfWorkspaceMode(routePath);
  const isBusinessVerify = isBusinessVerifyMode(pdfWorkspaceMode);
  const isPolicyVerifyMode = pdfWorkspaceMode === 'policy-verify';
  const isManualVerifyMode = pdfWorkspaceMode === 'manual-verify';
  const activeSettingsSection = settingsSectionFromPath(routePath);
  const routeAccess = useMemo(
    () => checkRouteAccess(routePath, authSession?.role),
    [routePath, authSession?.role]
  );
  const activePdfViewer = viewerRegistry.get('pdf');

  // Display-only projection of legacy `/api/v1/pdf-compare/*` task into unified-diff-protocol-v1.0
  const unifiedEngineProjection = useMemo(
    () => (effectiveEngineTask ? adaptPdfTaskToUnifiedResult(effectiveEngineTask) : null),
    [effectiveEngineTask]
  );

  const restorePdfTaskById = useCallback(
    async (taskId: string, opts?: { updateUrl?: boolean }) => {
      const cleaned = (taskId || '').trim();
      if (!cleaned) return;
      if (restorePollTimerRef.current !== null) {
        window.clearTimeout(restorePollTimerRef.current);
        restorePollTimerRef.current = null;
      }
      if (opts?.updateUrl) {
        go(`${COMPARE_PDF_PATH}?taskId=${encodeURIComponent(cleaned)}`);
      }
      lastRestoredUrlTaskRef.current = cleaned;
      setRestoringPdfTaskId(cleaned);
      setRestoredPdfTaskNotice(null);
      setEngineError(null);
      try {
        const { response, data } = await apiJson<{
          data?: { task?: PdfCompareTask };
          error?: { code?: string; message?: string };
        }>(`/api/v1/pdf-compare/tasks/${encodeURIComponent(cleaned)}`, {
          method: 'GET',
        });
        if (!response.ok || !data?.data?.task) {
          const msg =
            response.status === 404
              ? `未找到历史 PDF 比对任务（${cleaned}），可能已被清理或编号不存在。`
              : response.status === 403
                ? `当前账号无权查看任务 ${cleaned}。`
                : data?.error?.message || `无法恢复历史 PDF 任务（HTTP ${response.status}）。`;
          setEngineTask(null);
          setEnginePhase('idle');
          setVerifySettled(false);
          setRestoredPdfTaskNotice({ kind: 'error', message: msg, taskId: cleaned });
          return;
        }
        const task = data.data.task;
        const normStatus = String(task.status || '').toLowerCase();
        setEngineTask(task);
        if (normStatus === 'queued' || normStatus === 'running') {
          setEnginePhase('running');
          setEngineProgress(task.progress ?? null);
          setEngineProgressText(task.progress?.message || '正在执行双版 PDF 比对…');
          setVerifySettled(false);
          setRestoredPdfTaskNotice({
            kind: 'info',
            taskId: task.id,
            message: `已连接进行中的任务 ${task.id}（${task.oldFile?.name || '基准文档'} × ${task.newFile?.name || '目标文档'}），正在实时同步状态。`,
          });
          restorePollTimerRef.current = window.setTimeout(() => {
            void restorePdfTaskById(task.id);
          }, 1500);
          return;
        }
        const ok = normStatus === 'succeeded' || normStatus === 'completed';
        setEnginePhase(ok ? 'succeeded' : normStatus === 'cancelled' ? 'cancelled' : 'failed');
        setEngineProgress(null);
        setEngineProgressText('');
        setVerifySettled(true);
        setCompareDurationMs(
          computeTaskElapsedMs({
            status: normStatus,
            createdAt: task.createdAt,
            finishedAt: task.finishedAt,
            durationMs: task.durationMs,
          })
        );
        if (!ok) {
          setEngineError(task.statement || task.error || '历史比对任务未成功完成');
          setRestoredPdfTaskNotice({
            kind: 'warning',
            taskId: task.id,
            message: `已恢复历史任务 ${task.id}（${task.oldFile?.name || '基准文档'} × ${task.newFile?.name || '目标文档'}）：该任务终态为「${normStatus === 'cancelled' ? '已取消' : '执行失败'}」，不会自动重新发起比对。`,
          });
        } else {
          setRestoredPdfTaskNotice({
            kind: 'info',
            taskId: task.id,
            message: `已从服务端只读恢复历史任务 ${task.id}（${task.oldFile?.name || '基准文档'} × ${task.newFile?.name || '目标文档'}），未自动重跑对比。如需双屏预览原件页面，请在上方重新载入对应 PDF 文件。`,
          });
        }
        void fetchAiInvocations();
      } catch (err) {
        setRestoredPdfTaskNotice({
          kind: 'error',
          taskId: cleaned,
          message: err instanceof Error ? err.message : '恢复历史 PDF 任务时发生网络异常',
        });
      } finally {
        setRestoringPdfTaskId(null);
      }
    },
    [go, fetchAiInvocations]
  );

  useEffect(() => {
    return () => {
      if (restorePollTimerRef.current !== null) {
        window.clearTimeout(restorePollTimerRef.current);
      }
    };
  }, []);

  // Auto-restore PDF historical task when visiting `/compare/pdf?taskId=PC-...` (refresh / deep-link / post-login)
  useEffect(() => {
    if (!authSession) return;
    if (normalizePath(routePath) !== COMPARE_PDF_PATH) return;
    const params = new URLSearchParams(window.location.search);
    const tid = (params.get('taskId') || '').trim();
    if (!tid) {
      lastRestoredUrlTaskRef.current = null;
      return;
    }
    if (lastRestoredUrlTaskRef.current === tid) return;
    if (engineTask?.id === tid) {
      lastRestoredUrlTaskRef.current = tid;
      return;
    }
    void restorePdfTaskById(tid);
  }, [authSession, routePath, engineTask?.id, restorePdfTaskById]);

  const handleClearRestoredPdfTask = useCallback(() => {
    if (restorePollTimerRef.current !== null) {
      window.clearTimeout(restorePollTimerRef.current);
      restorePollTimerRef.current = null;
    }
    lastRestoredUrlTaskRef.current = null;
    setRestoredPdfTaskNotice(null);
    setEngineTask(null);
    setEnginePhase('idle');
    setEngineError(null);
    setEngineProgress(null);
    setEngineProgressText('');
    setVerifySettled(false);
    setCompareDurationMs(null);
    if (window.location.search.includes('taskId=')) {
      go(COMPARE_PDF_PATH, 'replace');
    }
  }, [go]);

  const handleHomeNavigate = useCallback(
    (path: string, options?: HomeNavigateOptions) => {
      if (options?.recordId) {
        if (recordsScope !== 'exclude') {
          setRecordsScope('exclude');
        }
        void fetchVerificationRecords('exclude');
        setRecordFocusId(options.recordId);
        openLedger('records');
        return;
      }
      if (options?.jobId) {
        setBatchFocusJobId(options.jobId);
        go(TASKS_BATCH_PATH);
        return;
      }
      if (options?.taskId) {
        if (options.formatFamily && options.formatFamily !== 'pdf') {
          setRestoreMultiTaskId(options.taskId);
          go(path);
          return;
        }
        void restorePdfTaskById(options.taskId, { updateUrl: true });
        return;
      }
      go(path);
    },
    [recordsScope, fetchVerificationRecords, go, restorePdfTaskById]
  );

  const routeBreadcrumb: { group: string; title: string } = (() => {
    const resolved = getRouteBreadcrumb(routePath);
    if (normalizePath(routePath) === COMPARE_PDF_PATH && activePdfViewer?.displayName) {
      return { group: resolved.domainLabel, title: activePdfViewer.displayName };
    }
    return { group: resolved.domainLabel, title: resolved.itemLabel };
  })();

  const liveCompareNowMs = useLiveNow(enginePhase === 'running', 1000);
  const effectiveCompareDurationMs = useMemo(() => {
    if (enginePhase === 'running') {
      return computeTaskElapsedMs({
        status: 'running',
        startedAt: engineTask?.createdAt || engineStartedAtIso || engineProgress?.startedAt,
        nowMs: liveCompareNowMs,
      });
    }
    return computeTaskElapsedMs({
      status: engineTask?.status || enginePhase,
      createdAt: engineTask?.createdAt || engineStartedAtIso,
      finishedAt: engineTask?.finishedAt,
      durationMs: engineTask?.durationMs ?? compareDurationMs,
    });
  }, [enginePhase, engineTask, engineStartedAtIso, engineProgress?.startedAt, compareDurationMs, liveCompareNowMs]);

  const multiFormatDurationMs =
    typeof multiFormatResult?.summary?.elapsedMs === 'number'
      ? multiFormatResult.summary.elapsedMs
      : null;
  const shellStatusBar: AppShellStatusBarInfo | null =
    activeTab === 'visual'
      ? activeMultiFormatMode !== null
        ? {
            formatLabel: routeBreadcrumb.title,
            statusText: multiFormatResult
              ? `最新裁定：${multiFormatResult.verdictLabel} (${multiFormatResult.verdict}) · 差异 ${multiFormatResult.differences.length} 项`
              : '就绪 · 上传基准与目标文件或加载内置示例',
            durationText:
              multiFormatDurationMs != null
                ? formatTaskDuration(multiFormatDurationMs, { live: false })
                : undefined,
          }
        : {
            formatLabel: isPolicyVerifyMode
              ? '保单核验'
              : isManualVerifyMode
                ? '产品说明书核验'
                : 'PDF 内容对比',
            statusText:
              enginePhase === 'running'
                ? engineProgressText || '双版引擎比对中…'
                : enginePhase === 'cancelled'
                  ? '比对已停止（已取消）'
                  : enginePhase === 'failed'
                    ? '比对异常（Fail-Closed）'
                    : unifiedEngineProjection
                      ? `最新裁定：${unifiedEngineProjection.verdictLabel} (${unifiedEngineProjection.verdict})`
                      : hasUploadedPdf
                        ? '文档已加载，等待双版比对'
                        : '就绪 · 等待上传基准与目标文档',
            durationText:
              effectiveCompareDurationMs != null
                ? formatTaskDuration(effectiveCompareDurationMs, { live: enginePhase === 'running' })
                : undefined,
          }
      : null;

  const handleLogout = () => {
    void apiJson('/api/v1/sessions/current', { method: 'DELETE' }).catch(() => {});
    clearAuthSession();
    setAuthSession(null);
    go(LOGIN_PATH, 'replace');
  };

  if (!authSession) {
    return (
      <LoginPage
        onLoginSuccess={(session) => {
          setAuthSession(session);
          const synced = saveOperatorIdentity({
            name: '',
            employeeId: session.username,
          });
          setOperatorIdentity(synced);
          const target = consumePostLoginRedirect();
          go(target, 'replace');
        }}
      />
    );
  }

  return (
    <>
      <AppShell
        activeTab={activeTab}
        routePath={routePath}
        breadcrumbGroup={routeBreadcrumb.group}
        pageTitle={routeBreadcrumb.title}
        userRole={authSession?.role}
        fullWidthContent={activeTab === 'visual'}
        showFocusToggle={activeTab === 'visual'}
        focusMode={focusMode}
        onToggleFocusMode={() => setFocusMode((v) => !v)}
        onOpenCommandPalette={() => setCommandPaletteOpen(true)}
        onNavigate={handleSidebarNavigate}
        onRestoreTask={(task) => {
          if (task.formatFamily === 'pdf') {
            void restorePdfTaskById(task.taskId, { updateUrl: true });
            return;
          }
          setRestoreMultiTaskId(task.taskId);
          go(routeForFormatFamily(task.formatFamily));
        }}
        statusBar={shellStatusBar}
        topRightSlot={
          <OperatorIdentityBar
            embedded
            identity={operatorIdentity}
            onChangeIdentity={setOperatorIdentity}
            adminTokenRequired={adminTokenRequired}
            onLogout={handleLogout}
            authUsername={authSession?.username}
            authRole={authSession?.role}
            authOrgName={authSession?.orgName}
          />
        }
      >
        {!routeAccess.allowed && (
          <section
            role="alert"
            aria-label="路由权限守卫"
            className="glass-panel p-6 sm:p-8 max-w-2xl space-y-4"
          >
            <div className="space-y-1.5">
              <div className="text-[12px] font-medium tracking-[0.02em] text-brand-700">
                访问权限受限
              </div>
              <h2 className="wb-title">当前账号无权访问此功能模块</h2>
              <p className="wb-body text-ink-600">
                {routeAccess.reason === 'planned_capability'
                  ? '该能力属于已批准分阶段建设计划，当前版本特性开关处于关闭状态。'
                  : `页面「${routeAccess.entry?.label ?? routePath}」要求角色达到 ${routeAccess.requiredRole} 及以上权限，当前账号角色为 ${authSession?.role ?? 'viewer'}。`}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2.5 pt-1">
              <button type="button" className="wb-btn-primary" onClick={() => go('/')}>
                返回工作台首页
              </button>
              <button type="button" className="wb-btn-secondary" onClick={() => go('/tasks')}>
                前往全部任务
              </button>
            </div>
          </section>
        )}

        {routeAccess.allowed && activeTab === 'home' && (
          <HomeWorkspace
            key={`${authSession?.username ?? 'anon'}:${authSession?.role ?? 'viewer'}`}
            userRole={authSession?.role}
            onNavigatePath={handleHomeNavigate}
          />
        )}

        {routeAccess.allowed && activeTab === 'visual' && activeMultiFormatMode !== null && (
          <MultiFormatWorkbench
            initialFormat={activeMultiFormatMode}
            initialTaskId={restoreMultiTaskId}
            onClearInitialTaskId={() => setRestoreMultiTaskId(null)}
            onResultChange={setMultiFormatResult}
            onSwitchToPdf={(baseFile, targFile) => {
              go(COMPARE_PDF_PATH);
              if (baseFile) void handleUploadOldPdf(baseFile);
              if (targFile) void handleUploadNewPdf(targFile);
            }}
          />
        )}

        {routeAccess.allowed && activeTab === 'visual' && activeMultiFormatMode === null && (() => {
          const isDualReady = Boolean(oldPdf && newPdf);
          const compareEngineLabel = currentSnapshotPreview.hasLocalOcrPreview
            ? '本地 OCR 预览'
            : modelPlatformConfigured
              ? 'AI 辅助终验'
              : '规则降级终验';

          const blockerTotal =
            enginePhase === 'succeeded' && effectiveEngineTask
              ? usingEngineCoreChecks
                ? effectiveEngineTask.summary.highRiskCount
                : Math.max(stats.blocker, effectiveEngineTask.summary.highRiskCount)
              : stats.blocker;
          const majorAndSealCount =
            enginePhase === 'succeeded' && effectiveEngineTask && usingEngineCoreChecks
              ? effectiveEngineTask.diffs.filter((d) => !d.exempted && d.risk === 'medium').length
              : stats.major +
                [...(oldPdf?.pages || []), ...(newPdf?.pages || [])].filter(
                  (p) =>
                    p.elements?.recognitionMode === 'SEAL_PAGE' ||
                    p.elements?.recognitionMode === 'HYBRID_PENDING'
                ).length;

          const verdictBadge = resolveCompareVerdictDisplay({
            hasUploadedPdf,
            isDualReady,
            enginePhase,
            taskVerdict: effectiveEngineTask?.verdict,
            blockerTotal,
            headlineDiffCount,
            hasLocalOcrPreview: currentSnapshotPreview.hasLocalOcrPreview,
          });

          const coreMatchRate =
            currentSnapshotPreview.stats.totalChecks > 0
              ? Math.round(
                  (currentSnapshotPreview.stats.matchedCount /
                    currentSnapshotPreview.stats.totalChecks) *
                    100
                )
              : 0;

          const durationLabel =
            enginePhase === 'running'
              ? effectiveCompareDurationMs != null
                ? `已用时 ${formatTaskDuration(effectiveCompareDurationMs, { live: true })}`
                : '比对中…'
              : formatTaskDuration(effectiveCompareDurationMs, { live: false });
          const verifyDone = verifySettled && !ocrInProgress.active;
          const scrollTo = (id: string) => {
            document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
          };

          const rawEngineDiffs = effectiveEngineTask?.diffs || [];
          const activeGenericDiffs = rawEngineDiffs.filter((d) => !d.exempted);
          const genericTextDiffCount = activeGenericDiffs.filter(
            (d) => d.diffType !== 'table_data' && d.diffType !== 'graphic' && d.diffType !== 'qr'
          ).length;
          const genericTableDiffCount = activeGenericDiffs.filter((d) => d.diffType === 'table_data').length;
          const genericVisualDiffCount = activeGenericDiffs.filter(
            (d) => d.diffType === 'graphic' || d.diffType === 'qr'
          ).length;

          const totalPdfPages = Math.max(oldPdf?.pageCount ?? 0, newPdf?.pageCount ?? 0, 0);
          const genericPageHeat = buildPageHeatOverview(
            Array.from({ length: totalPdfPages }, (_, idx) => {
              const pageNo = idx + 1;
              const pageDiffs = activeGenericDiffs.filter(
                (d) => (d.oldPage || d.newPage || 1) === pageNo
              ).length;
              return { pageNumber: pageNo, diffCount: pageDiffs };
            })
          );
          const genericPageDelta =
            oldPdf && newPdf ? newPdf.pageCount - oldPdf.pageCount : 0;

          const handleExportGenericPdfReport = () => {
            if (!oldPdf || !newPdf) return;
            const html = buildGenericPdfHtmlReport({
              oldFileName: oldPdf.fileName,
              newFileName: newPdf.fileName,
              oldPageCount: oldPdf.pageCount,
              newPageCount: newPdf.pageCount,
              verdictLabel: verdictBadge.label,
              durationLabel,
              pageSummary: genericPageHeat,
              diffs: activeGenericDiffs.map((d) => ({
                id: d.id,
                pageNumber: d.oldPage || d.newPage || 1,
                kindLabel:
                  d.diffType === 'table_data'
                    ? '表格'
                    : d.diffType === 'graphic' || d.diffType === 'qr'
                      ? '图像/版式'
                      : '文本',
                title:
                  d.fieldLabel ||
                  (d.diffType === 'table_data'
                    ? '表格差异'
                    : d.diffType === 'graphic' || d.diffType === 'qr'
                      ? '图像/版式差异'
                      : '文本差异'),
                oldValue: d.oldText || '',
                newValue: d.newText || '',
                detail: d.llmSemanticHint?.rationale || d.method || '',
                severity: d.risk,
              })),
            });
            const blob = new Blob([html], { type: 'text/html;charset=utf-8' });
            const url = URL.createObjectURL(blob);
            const link = document.createElement('a');
            link.href = url;
            link.download = `pdf-compare-report-${Date.now()}.html`;
            link.click();
            URL.revokeObjectURL(url);
          };

          return (
          <div className="space-y-8 sm:space-y-9">
            {/* Module 1: Frameless Top Title & Mode-Specific Header */}
            <section
              aria-label={isBusinessVerify ? '业务核验状态栏' : 'PDF 内容对比状态栏'}
              className="flex flex-wrap items-center justify-between gap-x-5 gap-y-2"
            >
              <div className="space-y-0.5 min-w-0">
                <div className="flex flex-wrap items-center gap-2.5 min-w-0">
                  <h2 className="wb-title">
                    {isPolicyVerifyMode
                      ? '保单核验'
                      : isManualVerifyMode
                        ? '产品说明书核验'
                        : 'PDF 内容对比'}
                  </h2>
                  {isPolicyVerifyMode && (
                    <span className="wb-badge wb-badge-brand">电子保单合规终验</span>
                  )}
                  {isManualVerifyMode && (
                    <span className="wb-badge wb-badge-brand">产品说明书专项核验</span>
                  )}
                  {!isBusinessVerify && (
                    <span className="wb-badge">通用双版 PDF 阅读与差异定位</span>
                  )}
                </div>
                {isPolicyVerifyMode ? (
                  <p className="text-[12.5px] text-ink-500">
                    已锁定「电子保单」合规准出策略：聚焦 16 项核心字段、附险保障表、现金价值表、国密 SM2/SM3 签章与 AI 只读终验。
                  </p>
                ) : isManualVerifyMode ? (
                  <p className="text-[12.5px] text-ink-500">
                    已锁定「产品说明书」准出策略：聚焦 10 项核心字段、上下标公式、跨页条款与续表完整性校验（自动隐藏页几何噪音）。
                  </p>
                ) : (
                  <p className="text-[12.5px] text-ink-500">
                    面向合同、标书、论文、手册与设计稿的通用双版 PDF 对比：逐页文本、表格与视觉图层定位，支持导出离线 HTML 变更报告。
                  </p>
                )}
              </div>
              {isPolicyVerifyMode ? (
                <button
                  type="button"
                  onClick={() => go(TASKS_BATCH_PATH)}
                  className="wb-btn-secondary shrink-0"
                >
                  <span>前往批量任务</span>
                </button>
              ) : !isBusinessVerify ? (
                <button
                  type="button"
                  onClick={() => go(VERIFY_POLICY_PATH)}
                  className="wb-btn-ghost shrink-0 text-[13px]"
                >
                  <span>需要保单合规核验？前往保单核验 →</span>
                </button>
              ) : null}
            </section>

            {/* Historical PDF Task Read-Only Restore Banner & Summary */}
            {(restoringPdfTaskId || restoredPdfTaskNotice) && (
              <section
                aria-label="历史 PDF 任务恢复状态"
                className={`glass-panel px-5 py-3.5 flex flex-wrap items-center justify-between gap-3 text-[13px] ${
                  restoredPdfTaskNotice?.kind === 'error'
                    ? 'border-danger/35 text-danger'
                    : restoredPdfTaskNotice?.kind === 'warning'
                      ? 'border-warning/35 text-warning'
                      : 'border-brand-600/25 text-ink-800'
                }`}
              >
                <div className="flex items-center gap-2 min-w-0">
                  {restoringPdfTaskId && <Loader2 className="w-4 h-4 animate-spin text-brand-600 shrink-0" />}
                  <span>
                    {restoringPdfTaskId
                      ? `正在读取历史 PDF 比对任务 ${restoringPdfTaskId}…`
                      : restoredPdfTaskNotice?.message}
                  </span>
                </div>
                {!restoringPdfTaskId && (
                  <button
                    type="button"
                    onClick={handleClearRestoredPdfTask}
                    className="wb-btn-secondary h-8 px-3 text-[12.5px] shrink-0"
                  >
                    退出历史查看
                  </button>
                )}
              </section>
            )}

            {!hasUploadedPdf && effectiveEngineTask && !restoringPdfTaskId && (
              <section aria-label="已恢复的历史 PDF 任务详情" className="glass-panel p-5 sm:p-6 space-y-5">
                <div className="flex flex-wrap items-start justify-between gap-3 border-b border-border-subtle pb-4">
                  <div className="space-y-1 min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="wb-mono text-[12.5px] text-ink-500">{effectiveEngineTask.id}</span>
                      <span
                        className={`wb-badge ${
                          effectiveEngineTask.verdict === '一致' || effectiveEngineTask.finalVerdict === 'PASS'
                            ? 'wb-badge-success'
                            : effectiveEngineTask.verdict === '存在异常' || effectiveEngineTask.finalVerdict === 'FAIL'
                              ? 'wb-badge-danger'
                              : 'wb-badge-brand'
                        }`}
                      >
                        {effectiveEngineTask.verdict || effectiveEngineTask.status}
                      </span>
                    </div>
                    <h3 className="wb-subtitle text-ink-900 break-all">
                      {effectiveEngineTask.oldFile?.name || '基准文档'} × {effectiveEngineTask.newFile?.name || '目标文档'}
                    </h3>
                    <p className="wb-meta text-[12.5px] text-ink-500">
                      共检出 {effectiveEngineTask.diffs?.length ?? 0} 条差异 · 耗时 {formatTaskDuration(effectiveCompareDurationMs, { live: enginePhase === 'running' })}
                    </p>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    {enginePhase === 'running' && (
                      <StopCompareButton
                        onStop={() => void handleStopPdfCompare()}
                        cancelling={cancellingCompare}
                        size="sm"
                      />
                    )}
                    <button
                      type="button"
                      onClick={handleClearRestoredPdfTask}
                      className="wb-btn-secondary h-8 px-3 text-[12.5px] shrink-0"
                    >
                      新建空白对比
                    </button>
                  </div>
                </div>

                {Array.isArray(effectiveEngineTask.diffs) && effectiveEngineTask.diffs.length > 0 ? (
                  <div className="divide-y divide-border-subtle/80 max-h-[420px] overflow-y-auto">
                    {effectiveEngineTask.diffs.slice(0, 100).map((d) => (
                      <div key={d.id} className="py-3 space-y-1">
                        <div className="flex flex-wrap items-center gap-2 text-[13px]">
                          <span className={`wb-badge ${d.risk === 'high' ? 'wb-badge-danger' : 'wb-badge-brand'}`}>
                            {d.risk === 'high' ? '严重' : d.risk === 'medium' ? '中风险' : '轻微'}
                          </span>
                          <span className="font-medium text-ink-900">
                            {d.oldPage || d.newPage ? `第 ${d.oldPage || d.newPage} 页` : '全局'}
                          </span>
                          <span className="text-ink-500">{d.diffType || '差异'}</span>
                        </div>
                        {(d.oldText || d.newText) && (
                          <div className="grid grid-cols-1 md:grid-cols-2 gap-2 text-[12.5px] pt-1">
                            <div className="px-2.5 py-1.5 bg-surface-2/70 text-ink-700 break-words">
                              <span className="text-ink-400 mr-1.5">基准:</span>
                              {d.oldText || '（空）'}
                            </div>
                            <div className="px-2.5 py-1.5 bg-surface-2/70 text-ink-800 break-words">
                              <span className="text-ink-400 mr-1.5">目标:</span>
                              {d.newText || '（空）'}
                            </div>
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="py-6 text-center wb-meta text-ink-500">
                    {String(effectiveEngineTask.status || '').toLowerCase() === 'succeeded'
                      ? '该历史任务未记录差异项。'
                      : effectiveEngineTask.error || '暂无可展示的差异详情。'}
                  </div>
                )}

                {String(effectiveEngineTask.status || '').toLowerCase() === 'succeeded' && effectiveEngineTask.id && (
                  <div className="pt-3 border-t border-border-subtle/80">
                    <DocumentAiEvidenceDrawer
                      taskId={effectiveEngineTask.id}
                      currentPage={1}
                      initialOverlay={
                        ((effectiveEngineTask as unknown as { documentAi?: DocumentAIOverlayPayload | null }).documentAi ?? null)
                      }
                      canTrigger={authSession?.role === 'reviewer' || authSession?.role === 'admin'}
                    />
                  </div>
                )}
              </section>
            )}

            {/* Module 2: Single-Layer Dual-Source Upload Panel */}
            <ScrollReveal>
              <ThreeWayUploadPanel
                oldPdf={oldPdf}
                newPdf={newPdf}
                parseError={parseError}
                oldProgress={oldUpload}
                newProgress={newUpload}
                workspaceMode={pdfWorkspaceMode}
                documentType={selectedDocumentType}
                onChangeDocumentType={isBusinessVerify ? undefined : setSelectedDocumentType}
                verificationMode={selectedVerificationMode}
                onChangeVerificationMode={(nextMode) => {
                  setSelectedVerificationMode(nextMode);
                  if (nextMode === 'strict' && pdfWorkspaceMode === 'policy-verify' && selectedDocumentProfile === 'none') {
                    setSelectedDocumentProfile('insurance_policy_b5_landscape');
                  }
                }}
                documentProfile={selectedDocumentProfile}
                onChangeDocumentProfile={setSelectedDocumentProfile}
                llmEnabled={taskLlmEnabled}
                onToggleLlmEnabled={setTaskLlmEnabled}
                forceExpanded={isCompareNewPath(routePath)}
                onUploadOldPdf={handleUploadOldPdf}
                onUploadNewPdf={handleUploadNewPdf}
                onRetryOldPdf={() => {
                  const file = oldUploadFile.current;
                  if (file) void ingestPdf('old', file);
                }}
                onRetryNewPdf={() => {
                  const file = newUploadFile.current;
                  if (file) void ingestPdf('new', file);
                }}
                onClearOldPdf={() => {
                  setOldPdf(null);
                  setOldFile(null);
                  setOldUpload(null);
                  oldUploadFile.current = null;
                }}
                onClearNewPdf={() => {
                  setNewPdf(null);
                  setNewFile(null);
                  setNewUpload(null);
                  newUploadFile.current = null;
                }}
                onResetWorkspace={handleResetWorkspace}
              />
            </ScrollReveal>

            {/* Module 3: Mode-Specific Summary (Generic PDF Overview vs Business Compliance Gate Cockpit) */}
            {hasUploadedPdf && (
              <ScrollReveal delayMs={40}>
                {isBusinessVerify ? (
                  <div className="space-y-5">
                    {isDualReady && (
                      <PolicyReleaseGateBanner
                        workspaceMode={pdfWorkspaceMode === 'manual-verify' ? 'manual-verify' : 'policy-verify'}
                        enginePhase={enginePhase}
                        verdictLabel={verdictBadge.label}
                        blockerTotal={blockerTotal}
                        majorAndSealCount={majorAndSealCount}
                        matchedCoreCount={currentSnapshotPreview.stats.matchedCount}
                        totalCoreCount={currentSnapshotPreview.stats.totalChecks}
                        exemptedCount={exemptApplied.exemptedCount}
                        verifyDone={verifyDone}
                        cancellingCompare={cancellingCompare}
                        onStopCompare={() => void handleStopPdfCompare()}
                        onRetryCompare={handleRetryPdfCompare}
                        onScrollToMatrix={() => scrollTo('core-field-matrix')}
                        onScrollToWorkbench={() => scrollTo('compare-workbench')}
                        onSaveVerificationRecord={handleQuickSaveRecordClick}
                        onGoToRecords={() => openLedger('records')}
                        onGoToBatch={() => go(TASKS_BATCH_PATH)}
                      />
                    )}
                    <section aria-label="核验遥测摘要带" className="glass-panel">
                      <div className="grid grid-cols-2 lg:grid-cols-4 divide-y lg:divide-y-0 lg:divide-x divide-border-strong/75">
                        <div className="px-5 sm:px-6 py-5 space-y-1.5">
                          <div className="wb-meta">最终裁定</div>
                          <div className={`wb-kpi-value text-[22px] sm:text-[24px] ${verdictBadge.toneText}`}>
                            {verdictBadge.label}
                          </div>
                          <div className="wb-meta text-[12.5px]">双版合规一致性裁定</div>
                        </div>

                        <button
                          type="button"
                          className="wb-kpi-hit px-5 sm:px-6 py-5 space-y-1.5"
                          onClick={() => scrollTo('compare-workbench')}
                        >
                          <div className="wb-meta">全页差异统计</div>
                          <div className="wb-kpi-value text-[22px] sm:text-[24px] text-ink-900">
                            {headlineDiffCount}
                            <span className="wb-meta font-normal ml-1.5">项有效</span>
                          </div>
                          <div className="wb-meta wb-num text-[12.5px] flex flex-wrap gap-x-2 gap-y-0.5">
                            <span className={blockerTotal > 0 ? 'text-danger font-medium' : ''}>致命 {blockerTotal}</span>
                            <span>·</span>
                            <span className={majorAndSealCount > 0 ? 'text-warning font-medium' : ''}>严重·印章 {majorAndSealCount}</span>
                            <span>·</span>
                            <span>轻微 {stats.minor}</span>
                            <span>·</span>
                            <span className="text-brand-700 font-medium">已豁免 {exemptApplied.exemptedCount}</span>
                          </div>
                        </button>

                        <button
                          type="button"
                          className="wb-kpi-hit px-5 sm:px-6 py-5 space-y-1.5"
                          onClick={() => scrollTo('core-field-matrix')}
                        >
                          <div className="wb-meta">核心结构化字段一致率</div>
                          <div className="wb-kpi-value text-[22px] sm:text-[24px] text-ink-900">
                            {coreMatchRate}%
                          </div>
                          <div className="wb-meta wb-num text-[12.5px]">
                            核心字段口径 · 一致 {currentSnapshotPreview.stats.matchedCount}/{currentSnapshotPreview.stats.totalChecks} 项
                          </div>
                        </button>

                        <div className="px-5 sm:px-6 py-5 space-y-1.5">
                          <div className="wb-meta">终验引擎与核对耗时</div>
                          <div className="wb-card-title text-ink-900 truncate">{compareEngineLabel}</div>
                          <div className="wb-meta wb-num text-ink-600">{durationLabel}</div>
                        </div>
                      </div>
                    </section>
                  </div>
                ) : (
                  <GenericPdfOverviewStrip
                    verdictLabel={verdictBadge.label}
                    verdictToneText={verdictBadge.toneText}
                    enginePhase={enginePhase}
                    cancellingCompare={cancellingCompare}
                    totalDiffs={activeGenericDiffs.length}
                    textDiffCount={genericTextDiffCount}
                    tableDiffCount={genericTableDiffCount}
                    visualDiffCount={genericVisualDiffCount}
                    changedPages={genericPageHeat.changedPageCount}
                    totalPages={genericPageHeat.totalPages}
                    pageDelta={genericPageDelta}
                    durationLabel={durationLabel}
                    canExport={Boolean(oldPdf && newPdf)}
                    onStopCompare={() => void handleStopPdfCompare()}
                    onRetryCompare={handleRetryPdfCompare}
                    onJumpToWorkbench={() => scrollTo('compare-workbench')}
                    onExportHtmlReport={handleExportGenericPdfReport}
                  />
                )}
              </ScrollReveal>
            )}

            {hasUploadedPdf ? (
              <ScrollReveal delayMs={60}>
                <RealPdfDualViewer
                  parsedXml={parsedData}
                  oldPdf={oldPdf}
                  newPdf={newPdf}
                  checks={exemptApplied.checks}
                  diffs={diffs}
                  lineDiffs={threeWayResult.lineDiffs}
                  selectedDiffId={selectedDiffId}
                  engineTask={effectiveEngineTask}
                  enginePhase={enginePhase}
                  engineError={engineError}
                  cancellingCompare={cancellingCompare}
                  onStopCompare={() => void handleStopPdfCompare()}
                  onRetryCompare={handleRetryPdfCompare}
                  engineElapsedMs={effectiveCompareDurationMs}
                  engineProgressText={engineProgressText}
                  engineProgress={engineProgress}
                  modelPlatformConfigured={modelPlatformConfigured}
                  modelPlatformModel={modelPlatformModel}
                  visionProviders={visionProviders}
                  ocrInProgress={ocrInProgress}
                  ocrError={ocrError}
                  aiAuditMap={aiAuditMap}
                  focusFields={defaultFocusKeys}
                  onToggleFocusField={handleToggleCompareFocusField}
                  onActivePageChange={setActiveComparePage}
                  onSelectDiff={(id) => setSelectedDiffId(id)}
                  onRecognizeSinglePage={handleRecognizeSinglePage}
                  onSaveVerificationRecord={handleQuickSaveRecordClick}
                  onGoToRecords={() => openLedger('records')}
                  onQuickExempt={handleQuickExempt}
                  selectedDocumentType={selectedDocumentType}
                  workspaceMode={pdfWorkspaceMode}
                  onExportHtmlReport={handleExportGenericPdfReport}
                  verifyDone={verifyDone}
                  canTriggerDocumentAi={authSession?.role === 'reviewer' || authSession?.role === 'admin'}
                />
              </ScrollReveal>
            ) : (
              <ScrollReveal delayMs={60}>
                <section aria-label="验证对比展示">
                  <div className="dir-sheet wb-studio-frame px-6 sm:px-10 py-10 sm:py-12 space-y-9">
                    <div className="text-center space-y-3">
                      <div className="space-y-2 max-w-2xl mx-auto">
                        <p className="wb-subtitle">
                          {isPolicyVerifyMode
                            ? '尚未上传待核验电子保单'
                            : isManualVerifyMode
                              ? '尚未上传待核验产品说明书'
                              : '尚未上传双版 PDF 文档'}
                        </p>
                        <p className="wb-body text-ink-600">
                          {isBusinessVerify
                            ? '请先在上方载入基准与目标文档。双版就绪后，系统将自动展开合规准出横幅、三栏原件取证视口、核心字段矩阵与 AI 只读终验审计流。'
                            : '请先在上方载入基准与目标 PDF。双版就绪后，上传区自动收起，呈现页变更热力导航、同步双页阅读画布与离线 HTML 对比报告导出。'}
                        </p>
                      </div>
                      <div className="pt-1 flex justify-center">
                        {isBusinessVerify ? (
                          <CtaArrowButton
                            label="前往批量核验"
                            onClick={() => go(TASKS_BATCH_PATH)}
                          />
                        ) : (
                          <CtaArrowButton
                            label="前往保单专项核验"
                            onClick={() => go(VERIFY_POLICY_PATH)}
                          />
                        )}
                      </div>
                    </div>

                    <WorkbenchStepsStrip
                      steps={
                        isBusinessVerify
                          ? [
                              {
                                index: '01',
                                title: '载入基线与待验单证',
                                description: '拖入基准版与新版 PDF，自动锁定对应险种/说明书核验策略与规则版本。',
                              },
                              {
                                index: '02',
                                title: '核心字段与签章合规终验',
                                description: '自动校验核心结构化字段、附险保障表、现价表、国密签章与 AI 只读复核。',
                              },
                              {
                                index: '03',
                                title: '准出裁决与验收台账归档',
                                description: '确认放行/阻断结论并一键归档至验收台账，支持白名单豁免与多轮复测追踪。',
                              },
                            ]
                          : [
                              {
                                index: '01',
                                title: '拖入任意两份 PDF',
                                description: '支持合同、标书、论文、技术手册与设计稿，原样保留页面坐标、表格与文本图层。',
                              },
                              {
                                index: '02',
                                title: '页热力条与双页同步定位',
                                description: '通过页变更热力导航与「上一处/下一处」快速步进文本、表格与图像版式差异。',
                              },
                              {
                                index: '03',
                                title: '导出离线 HTML 对比报告',
                                description: '一键生成结构化可打印的双版 PDF 变更报告，便于审阅、分享与留档。',
                              },
                            ]
                      }
                    />
                  </div>
                </section>
              </ScrollReveal>
            )}

            {hasUploadedPdf && (
              <>
                {isBusinessVerify ? (
                  <>
                    <ScrollReveal delayMs={80}>
                      <ComparisonJsonPanel
                        engineTask={effectiveEngineTask}
                        oldPdf={oldPdf}
                        newPdf={newPdf}
                        checks={exemptApplied.checks}
                        diffs={diffs}
                        lineDiffs={threeWayResult.lineDiffs}
                        compareDurationMs={compareDurationMs}
                      />
                    </ScrollReveal>

                    <ScrollReveal delayMs={100}>
                      <AiObservabilityPanel
                        engineTask={effectiveEngineTask}
                        liveInvocations={liveAiInvocations}
                        liveTimelineEvents={liveAiTimeline}
                        modelPlatformConfigured={modelPlatformConfigured}
                        modelPlatformModel={modelPlatformModel}
                        localOcrPagesCount={
                          [...(oldPdf?.pages || []), ...(newPdf?.pages || [])].filter(
                            (p) =>
                              p.elements?.recognitionMode === 'LOCAL_OCR' ||
                              p.elements?.ocrEngineType === 'local-tesseract'
                          ).length
                        }
                        onRefreshInvocations={() => void fetchAiInvocations()}
                        refreshing={refreshingAiInvocations}
                      />
                    </ScrollReveal>
                  </>
                ) : (
                  <details className="glass-panel px-5 sm:px-6 py-4">
                    <summary className="cursor-pointer wb-meta font-medium text-ink-700 hover:text-ink-900 select-none">
                      展开底层比对 JSON 协议数据（可选）
                    </summary>
                    <div className="pt-4">
                      <ComparisonJsonPanel
                        engineTask={effectiveEngineTask}
                        oldPdf={oldPdf}
                        newPdf={newPdf}
                        checks={exemptApplied.checks}
                        diffs={diffs}
                        lineDiffs={threeWayResult.lineDiffs}
                        compareDurationMs={compareDurationMs}
                      />
                    </div>
                  </details>
                )}
              </>
            )}

            {/* Module 5C: Bottom Terminal Telemetry & Audit Strip (Business Verification only) */}
            {isBusinessVerify && (
            <section
              aria-label="底部终端遥测与审计条"
              className="glass-panel px-5 sm:px-6 py-4 flex flex-wrap items-center justify-between gap-3.5"
            >
              <div className="flex flex-wrap items-center gap-3 min-w-0 wb-mono text-[12.5px] text-ink-700">
                <span className="inline-flex items-center gap-1.5 text-brand-700 font-semibold shrink-0">
                  <Terminal className="w-3.5 h-3.5" />
                  <span>最近操作审计</span>
                </span>
                {latestAuditLog ? (
                  <span className="truncate">
                    [{latestAuditLog.action}] {latestAuditLog.actor}
                    {latestAuditLog.summary ? ` · ${latestAuditLog.summary}` : ''}
                    {latestAuditLog.at
                      ? ` · ${new Date(latestAuditLog.at).toLocaleString('zh-CN')}`
                      : ''}
                  </span>
                ) : (
                  <span className="truncate">
                    双端比对、规则豁免与台账写入操作均实时写入操作审计表
                  </span>
                )}
              </div>
              <button type="button" className="wb-btn-secondary" onClick={() => setAuditModalOpen(true)}>
                <ScrollText className="w-3.5 h-3.5" />
                <span>查看操作审计</span>
              </button>
            </section>
            )}
          </div>
          );
        })()}

        {routeAccess.allowed && activeTab === 'tasks' && (
          <ScrollReveal key="tasks">
            <TaskCenterPanel
              initialMode={isTasksHistoryPath(routePath) ? 'history' : 'all'}
              onCreateNew={() => go(COMPARE_NEW_PATH)}
              onRestoreTask={(task) => {
                if (task.formatFamily === 'pdf') {
                  void restorePdfTaskById(task.taskId, { updateUrl: true });
                  return;
                }
                setRestoreMultiTaskId(task.taskId);
                go(routeForFormatFamily(task.formatFamily));
              }}
              onRecompareFormat={(formatFamily) => {
                go(routeForFormatFamily(formatFamily));
              }}
              onOpenLedger={() => openLedger('records')}
              onOpenBatchJobs={() => go(TASKS_BATCH_PATH)}
            />
          </ScrollReveal>
        )}

        {routeAccess.allowed && activeTab === 'reconciliation' && (
          <ScrollReveal key={`reconciliation-${isQualityAnalyticsPath(routePath) ? 'analytics' : isEvidencePath(routePath) ? 'evidence' : 'ledger'}`}>
            <VerificationRecordsPanel
              initialRecordId={recordFocusId}
              onClearInitialRecord={() => setRecordFocusId(null)}
              records={verificationRecords}
              trashedCount={trashedCount}
              recordsScope={recordsScope}
              onChangeRecordsScope={handleChangeRecordsScope}
              loading={recordsLoading}
              error={recordsError}
              saving={savingRecord}
              saveFormOpen={saveRecordFormOpen}
              onToggleSaveForm={setSaveRecordFormOpen}
              defaultFocusKeys={defaultFocusKeys}
              defaultReviewerName={formatOperatorDisplay(operatorIdentity)}
              currentSnapshotPreview={currentSnapshotPreview}
              visionProviders={visionProviders}
              selectedExportIds={selectedExportIds}
              onChangeSelectedExportIds={setSelectedExportIds}
              onExportSelected={exportSelectedVerificationRecords}
              onPreviewHtmlReport={() => go(REPORTS_PATH)}
              onQuickExempt={handleQuickExempt}
              onCreateRecord={handleCreateVerificationRecord}
              onUpdateRecord={handleUpdateVerificationRecord}
              onDeleteRecord={handleDeleteVerificationRecord}
              onRestoreRecord={handleRestoreVerificationRecord}
              onOpenAuditLogs={() =>
                (authSession?.role === 'admin' || authSession?.role === 'auditor') ? go(SETTINGS_AUDIT_PATH) : setAuditModalOpen(true)
              }
              onGoToBatchJobs={() => go(TASKS_BATCH_PATH)}
              onRefresh={() => void fetchVerificationRecords(recordsScope)}
              analyticsRefreshTrigger={analyticsRefreshTrigger}
              defaultAnalyticsExpanded={isQualityAnalyticsPath(routePath)}
              ledgerView={isEvidencePath(routePath) ? 'files' : ledgerView}
              onLedgerViewChange={setLedgerView}
              viewFocus={
                isQualityAnalyticsPath(routePath)
                  ? 'analytics'
                  : isEvidencePath(routePath)
                    ? 'evidence'
                    : 'ledger'
              }
            />
          </ScrollReveal>
        )}

        {routeAccess.allowed && activeTab === 'report_preview' && (
          <ScrollReveal key="report_preview">
            <ArchivedEvidenceReportPreview
              records={verificationRecords}
              selectedRecordIds={selectedExportIds}
              onBack={() => openLedger('records')}
              backLabel="返回验收台账"
              onGoToBatchJobs={() => go(TASKS_BATCH_PATH)}
            />
          </ScrollReveal>
        )}

        {routeAccess.allowed && activeTab === 'batch' && (
          <ScrollReveal key="batch">
            <BatchJobsPanel
              initialJobId={batchFocusJobId}
              onClearInitialJobId={() => setBatchFocusJobId(null)}
              onOpenRecord={(recordId) => {
                if (recordsScope !== 'exclude') {
                  setRecordsScope('exclude');
                }
                void fetchVerificationRecords('exclude');
                setRecordFocusId(recordId);
                openLedger('records');
              }}
              onGoToSettings={() => go('/tasks/schedules')}
            />
          </ScrollReveal>
        )}

        {routeAccess.allowed && activeTab === 'settings' && (
          <ScrollReveal key={`settings-${activeSettingsSection ?? 'all'}`}>
            <WorkbenchSettingsPanel
              routeSection={activeSettingsSection}
              onSaved={(settings) => {
                setDefaultFocusKeys(settings.focusFields);
                if (settings.llmAssist) {
                  setTaskLlmEnabled(settings.llmAssist.enabled);
                }
              }}
              onAdminTokenStatus={setAdminTokenRequired}
              onOpenAuditLogs={() => go(SETTINGS_AUDIT_PATH)}
              onGoToBatchJobs={() => go(TASKS_BATCH_PATH)}
              onIgnoreRulesChanged={() => void fetchIgnoreRules()}
              capabilities={platformCapabilities}
              capabilitiesStatus={capabilitiesStatus}
            />
          </ScrollReveal>
        )}

        {routeAccess.allowed && activeTab === 'audit' && (
          <ScrollReveal key="audit">
            <AuditLogsView variant="page" />
          </ScrollReveal>
        )}

        {routeAccess.allowed && activeTab === 'users' && (
          <ScrollReveal key="users">
            <UsersManagementPanel />
          </ScrollReveal>
        )}

        {routeAccess.allowed && activeTab === 'help_guide' && (
          <ScrollReveal key="help_guide">
            <HelpCenterPanel onNavigatePath={(p) => go(p)} />
          </ScrollReveal>
        )}

        {routeAccess.allowed && activeTab === 'roadmap' && (
          <ScrollReveal key="roadmap">
            <RoadmapPanel defaultAuthor={formatOperatorDisplay(operatorIdentity)} />
          </ScrollReveal>
        )}
      </AppShell>

      <AuditLogsModal open={auditModalOpen} onClose={() => setAuditModalOpen(false)} />
      <CommandPaletteModal
        open={commandPaletteOpen}
        userRole={authSession?.role}
        onClose={() => setCommandPaletteOpen(false)}
        onSelectItem={handleSidebarNavigate}
      />
    </>
  );
}

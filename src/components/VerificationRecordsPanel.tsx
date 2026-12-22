import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  DomesticVisionProviderInfo,
  QuickExemptDraft,
  RecordSeverityTier,
  RoundComparisonResult,
  VerificationMode,
  VerificationRecord,
  VerificationSource,
  VerificationVerdict,
  VerifyEngineSource,
} from '../types/contract';
import { DOCUMENT_TYPE_LABELS, recordGroupKey } from '../utils/pdfCompareHelpers';
import {
  ArrowRight,
  BarChart3,
  BookmarkCheck,
  FileCode2,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Download,
  History,
  Image as ImageIcon,
  Loader2,
  Plus,
  RefreshCw,
  RotateCcw,
  Send,
  Trash2,
  XCircle,
  Edit3,
  Cpu,
  AlertTriangle,
  X,
} from 'lucide-react';
import {
  apiJson,
  downloadRecordsExport,
} from '../utils/api';
import {
  CORE_FIELD_OPTIONS,
  defaultCoreFieldKeys,
} from '../utils/coreFields';
import { GlassRadioGroup } from './GlassRadioGroup';
import {
  AcceptanceAnalyticsSection,
  LedgerInPlaceFilterPatch,
} from './AcceptanceAnalyticsSection';

import { VerificationRecordDetailModal } from './VerificationRecordDetailModal';
import { ReportPushModal } from './ReportPushModal';
import {
  briefPdfName,
  classifyRecordSeverityTier,
  getModeLabel,
  getSourceBadge,
  getVerdictBadge,
  getVerifyEngineBadge,
  resolveRecordEngine,
} from './verificationRecordHelpers';

const ANALYTICS_EXPANDED_STORAGE_KEY = 'wb.ledger.analyticsExpanded.v1';
const DRILLDOWN_FILTER_STORAGE_KEY = 'wb.quality.drillDownFilter.v1';

function navigateWorkbenchPath(path: string) {
  if (typeof window === 'undefined') return;
  window.history.pushState({}, '', path);
  window.dispatchEvent(new PopStateEvent('popstate'));
}

interface VerificationRecordsPanelProps {
  defaultFocusKeys?: string[];
  defaultReviewerName?: string;
  records: VerificationRecord[];
  trashedCount?: number;
  recordsScope?: 'exclude' | 'only';
  onChangeRecordsScope?: (scope: 'exclude' | 'only') => void;
  loading: boolean;
  error: string | null;
  saving: boolean;
  saveFormOpen: boolean;
  onToggleSaveForm: (open: boolean) => void;
  currentSnapshotPreview: {
    documentType?: string;
    documentKey?: string;
    policyNo: string;
    prtNo: string;
    productName: string;
    applicantName: string;
    mode: VerificationMode;
    xmlFileName: string;
    oldPdfFileName: string;
    oldPdfPageCount: number;
    newPdfFileName: string;
    newPdfPageCount: number;
    hasLocalOcrPreview?: boolean;
    suggestedVerdict: VerificationVerdict;
    stats: VerificationRecord['stats'];
    visionModelsUsed: string[];
  };
  visionProviders: DomesticVisionProviderInfo[];
  selectedExportIds: string[];
  onChangeSelectedExportIds: (ids: string[]) => void;
  onExportSelected?: (format?: 'zip' | 'html' | 'markdown') => void;
  onPreviewHtmlReport?: () => void;
  onQuickExempt?: (draft: QuickExemptDraft) => Promise<void>;
  onCreateRecord: (input: {
    verdict: VerificationVerdict;
    reviewer: string;
    notes: string;
    focusFields: string[];
  }) => Promise<void>;
  onUpdateRecord: (
    id: string,
    patch: {
      verdict?: VerificationVerdict;
      reviewer?: string;
      notes?: string;
    }
  ) => Promise<void>;
  onDeleteRecord: (id: string) => Promise<void>;
  onRestoreRecord?: (id: string) => Promise<void>;
  onOpenAuditLogs?: () => void;
  onGoToBatchJobs?: () => void;
  onRefresh: () => void;
  initialRecordId?: string | null;
  onClearInitialRecord?: () => void;
  analyticsRefreshTrigger?: number;
  defaultAnalyticsExpanded?: boolean;
  /** 主工作区：核验明细（默认）或归档文件溯源 */
  ledgerView?: 'records' | 'files';
  onLedgerViewChange?: (view: 'records' | 'files') => void;
  /** 质量与证据域路由聚焦模式：质量分析（独立看板） / 验收台账（明细+归档证据） */
  viewFocus?: 'analytics' | 'ledger' | 'evidence';
  /** 从质量分析跨页下钻带入的初始筛选条件 */
  initialFilterPatch?: LedgerInPlaceFilterPatch | null;
  onClearInitialFilterPatch?: () => void;
  /** 在质量分析独立页点击指标/轨道/高频字段时下钻到验收台账 */
  onDrillDownToLedger?: (patch: LedgerInPlaceFilterPatch) => void;
  onGoToAnalytics?: () => void;
  onGoToLedger?: () => void;
}

export const VerificationRecordsPanel: React.FC<VerificationRecordsPanelProps> = ({
  records,
  trashedCount = 0,
  recordsScope = 'exclude',
  onChangeRecordsScope,
  loading,
  error,
  saving,
  saveFormOpen,
  onToggleSaveForm,
  currentSnapshotPreview,
  visionProviders,
  defaultFocusKeys,
  defaultReviewerName,
  selectedExportIds,
  onChangeSelectedExportIds,
  onExportSelected,
  onPreviewHtmlReport,
  onQuickExempt,
  onCreateRecord,
  onUpdateRecord,
  onDeleteRecord,
  onRestoreRecord,
  onOpenAuditLogs,
  onGoToBatchJobs,
  onRefresh,
  initialRecordId,
  onClearInitialRecord,
  analyticsRefreshTrigger = 0,
  defaultAnalyticsExpanded = false,
  ledgerView: ledgerViewProp,
  onLedgerViewChange,
  viewFocus = 'ledger',
  initialFilterPatch,
  onClearInitialFilterPatch,
  onDrillDownToLedger,
  onGoToAnalytics,
  onGoToLedger,
}) => {
  const isAnalyticsPage = viewFocus === 'analytics';
  const navigateToLedger = useCallback(() => {
    if (onGoToLedger) {
      onGoToLedger();
    } else {
      navigateWorkbenchPath('/verification-records');
    }
  }, [onGoToLedger]);
  const navigateToAnalytics = useCallback(() => {
    if (onGoToAnalytics) {
      onGoToAnalytics();
    } else {
      navigateWorkbenchPath('/quality/analytics');
    }
  }, [onGoToAnalytics]);
  const drillDownToLedger = useCallback(
    (patch: LedgerInPlaceFilterPatch) => {
      if (onDrillDownToLedger) {
        onDrillDownToLedger(patch);
        return;
      }
      try {
        window.sessionStorage.setItem(DRILLDOWN_FILTER_STORAGE_KEY, JSON.stringify(patch));
      } catch {
        // ignore storage quota errors
      }
      navigateWorkbenchPath('/verification-records');
    },
    [onDrillDownToLedger]
  );
  const [internalLedgerView, setInternalLedgerView] = useState<'records' | 'files'>(
    ledgerViewProp ?? 'records'
  );
  useEffect(() => {
    if (ledgerViewProp) setInternalLedgerView(ledgerViewProp);
  }, [ledgerViewProp]);
  const ledgerView = ledgerViewProp ?? internalLedgerView;
  const setLedgerView = (view: 'records' | 'files') => {
    if (ledgerViewProp === undefined) setInternalLedgerView(view);
    onLedgerViewChange?.(view);
  };
  const [dedupByContract, setDedupByContract] = useState<boolean>(true);
  const [days, setDays] = useState<number | null>(null);
  const [analyticsExpanded, setAnalyticsExpanded] = useState<boolean>(() => {
    if (defaultAnalyticsExpanded) return true;
    try {
      return window.localStorage.getItem(ANALYTICS_EXPANDED_STORAGE_KEY) === '1';
    } catch {
      return false;
    }
  });
  const [localAnalyticsTick, setLocalAnalyticsTick] = useState<number>(0);
  const [analyticsLoading, setAnalyticsLoading] = useState<boolean>(false);
  const ledgerToolbarRef = useRef<HTMLDivElement | null>(null);

  const [searchQuery, setSearchQuery] = useState('');
  const [verdictFilter, setVerdictFilter] = useState<string>('ALL');
  const [sourceFilter, setSourceFilter] = useState<'ALL' | VerificationSource>('ALL');
  const [severityTierFilter, setSeverityTierFilter] = useState<'ALL' | RecordSeverityTier>('ALL');
  const [engineFilter, setEngineFilter] = useState<'ALL' | VerifyEngineSource>('ALL');
  const [topFieldFilter, setTopFieldFilter] = useState<string | null>(null);
  const [expandedPolicies, setExpandedPolicies] = useState<Record<string, boolean>>({});
  const [selectedId, setSelectedId] = useState<string | null>(initialRecordId ?? null);
  const [roundDiff, setRoundDiff] = useState<RoundComparisonResult | null>(null);
  const [roundDiffLoading, setRoundDiffLoading] = useState(false);
  const [lightboxImage, setLightboxImage] = useState<{ src: string; title: string } | null>(null);
  const [showExemptedDetail, setShowExemptedDetail] = useState(false);
  const [exportingFormat, setExportingFormat] = useState<string | null>(null);
  const [pushModalOpen, setPushModalOpen] = useState(false);

  const showAllRounds = !dedupByContract;

  useEffect(() => {
    if (initialRecordId) setSelectedId(initialRecordId);
  }, [initialRecordId]);

  useEffect(() => {
    if (defaultAnalyticsExpanded) {
      setAnalyticsExpanded(true);
    }
  }, [defaultAnalyticsExpanded]);

  const handleToggleAnalytics = useCallback(() => {
    setAnalyticsExpanded((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem(ANALYTICS_EXPANDED_STORAGE_KEY, next ? '1' : '0');
      } catch {
        // ignore storage quota errors
      }
      return next;
    });
  }, []);

  const handleApplyAnalyticsFilter = useCallback(
    (patch: LedgerInPlaceFilterPatch) => {
      if (recordsScope !== 'exclude') {
        onChangeRecordsScope?.('exclude');
      }
      if (patch.resetOthers) {
        setSourceFilter(patch.source ?? 'ALL');
        setSeverityTierFilter(patch.severityTier ?? 'ALL');
        setVerdictFilter(patch.verdict ?? 'ALL');
        setEngineFilter(patch.verifyEngine ?? 'ALL');
        setTopFieldFilter(patch.fieldLabel ?? null);
      } else {
        if (patch.source !== undefined) setSourceFilter(patch.source);
        if (patch.severityTier !== undefined) setSeverityTierFilter(patch.severityTier);
        if (patch.verdict !== undefined) setVerdictFilter(patch.verdict);
        if (patch.verifyEngine !== undefined) setEngineFilter(patch.verifyEngine);
        if (patch.fieldLabel !== undefined) setTopFieldFilter(patch.fieldLabel);
      }
      if (ledgerToolbarRef.current) {
        const rect = ledgerToolbarRef.current.getBoundingClientRect();
        if (rect.top > window.innerHeight - 120 || rect.bottom < 80) {
          ledgerToolbarRef.current.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      }
    },
    [onChangeRecordsScope, recordsScope]
  );

  useEffect(() => {
    if (isAnalyticsPage) return;
    if (initialFilterPatch) {
      handleApplyAnalyticsFilter(initialFilterPatch);
      onClearInitialFilterPatch?.();
      return;
    }
    try {
      const raw = window.sessionStorage.getItem(DRILLDOWN_FILTER_STORAGE_KEY);
      if (raw) {
        window.sessionStorage.removeItem(DRILLDOWN_FILTER_STORAGE_KEY);
        const parsed = JSON.parse(raw) as LedgerInPlaceFilterPatch;
        if (parsed && typeof parsed === 'object') {
          handleApplyAnalyticsFilter(parsed);
        }
      }
    } catch {
      // ignore storage parse errors
    }
  }, [initialFilterPatch, isAnalyticsPage, handleApplyAnalyticsFilter, onClearInitialFilterPatch]);

  const handleRefreshAll = useCallback(() => {
    setLocalAnalyticsTick((n) => n + 1);
    onRefresh();
  }, [onRefresh]);

  const handleQuickExemptWithRefresh = useCallback(
    async (draft: QuickExemptDraft) => {
      if (!onQuickExempt) return;
      await onQuickExempt(draft);
      setLocalAnalyticsTick((n) => n + 1);
    },
    [onQuickExempt]
  );

  // Create form local state
  const [newVerdict, setNewVerdict] = useState<VerificationVerdict>(
    currentSnapshotPreview.suggestedVerdict
  );
  const [newReviewer, setNewReviewer] = useState<string>(
    defaultReviewerName || '质检复核员'
  );
  const [newNotes, setNewNotes] = useState<string>('');
  const fallbackFocus = defaultFocusKeys?.length ? defaultFocusKeys : defaultCoreFieldKeys();
  const [focusFields, setFocusFields] = useState<string[]>(fallbackFocus);

  useEffect(() => {
    if (defaultReviewerName && !saveFormOpen) {
      setNewReviewer(defaultReviewerName);
    }
  }, [defaultReviewerName, saveFormOpen]);

  // Edit detail local state
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editVerdict, setEditVerdict] =
    useState<VerificationVerdict>('PENDING_RETEST');
  const [editReviewer, setEditReviewer] = useState<string>('');
  const [editNotes, setEditNotes] = useState<string>('');
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [restoringId, setRestoringId] = useState<string | null>(null);

  const roundsByPolicy = useMemo(() => {
    const map = new Map<string, VerificationRecord[]>();
    for (const rec of records) {
      const key = recordGroupKey(rec);
      const arr = map.get(key) || [];
      arr.push(rec);
      map.set(key, arr);
    }
    for (const arr of map.values()) {
      arr.sort((a, b) => {
        const roundDiffNum = (b.roundNo || 1) - (a.roundNo || 1);
        if (roundDiffNum !== 0) return roundDiffNum;
        return new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime();
      });
    }
    return map;
  }, [records]);

  const baseScopeRecords = useMemo(() => {
    if (recordsScope === 'only') {
      return records;
    }
    const cutoffMs =
      days !== null && days > 0 ? Date.now() - days * 24 * 60 * 60 * 1000 : null;
    const windowRows =
      cutoffMs !== null
        ? records.filter((rec) => {
            const ts = new Date(rec.createdAt).getTime();
            return Number.isFinite(ts) && ts >= cutoffMs;
          })
        : records;

    if (!dedupByContract) {
      return [...windowRows].sort(
        (a, b) => new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime()
      );
    }
    const sortedForDedup = [...windowRows].sort((a, b) => {
      const roundDiffNum = (b.roundNo || 1) - (a.roundNo || 1);
      if (roundDiffNum !== 0) return roundDiffNum;
      const timeDiff = new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime();
      if (timeDiff !== 0) return timeDiff;
      return b.id.localeCompare(a.id);
    });
    const seen = new Set<string>();
    const latest: VerificationRecord[] = [];
    for (const rec of sortedForDedup) {
      const key = recordGroupKey(rec);
      if (seen.has(key)) continue;
      seen.add(key);
      latest.push(rec);
    }
    return latest.sort(
      (a, b) => new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime()
    );
  }, [records, recordsScope, days, dedupByContract]);

  const matchesRecordQuery = (rec: VerificationRecord, needleRaw: string) => {
    const needle = needleRaw.trim().toLowerCase();
    if (!needle) return true;
    const hay = [
      rec.id,
      rec.documentType,
      rec.documentKey,
      rec.policyNo,
      rec.prtNo,
      rec.productName,
      rec.applicantName,
      rec.xmlFileName,
      rec.oldPdfFileName,
      rec.newPdfFileName,
      rec.reviewer,
      rec.notes,
    ]
      .join(' ')
      .toLowerCase();
    return hay.includes(needle);
  };

  const recordHasDefectKey = (rec: VerificationRecord, key: string) => {
    const nonBlock = new Set([
      'MATCH',
      'OLD_MATCH_XML_ONLY',
      'NEW_MATCH_XML_ONLY',
      'XML_ONLY',
    ]);
    for (const chk of rec.checksSnapshot || []) {
      if (
        !chk.exempted &&
        !nonBlock.has(chk.status) &&
        ((chk.fieldLabel || chk.fieldKey) === key || chk.fieldKey === key)
      ) {
        return true;
      }
    }
    for (const diff of rec.compareDiffsSnapshot || []) {
      if (
        !diff.exempted &&
        ((diff.fieldLabel || diff.diffType) === key ||
          diff.fieldKey === key ||
          diff.diffType === key)
      ) {
        return true;
      }
    }
    return false;
  };

  const matchesActiveFilters = (rec: VerificationRecord) => {
    const recSource: VerificationSource = rec.source === 'BATCH_S3' ? 'BATCH_S3' : 'MANUAL';
    if (sourceFilter !== 'ALL' && recSource !== sourceFilter) return false;
    if (severityTierFilter !== 'ALL' && classifyRecordSeverityTier(rec) !== severityTierFilter) {
      return false;
    }
    if (engineFilter !== 'ALL' && resolveRecordEngine(rec) !== engineFilter) return false;
    if (verdictFilter !== 'ALL' && rec.verdict !== verdictFilter) return false;
    if (searchQuery.trim() !== '' && !matchesRecordQuery(rec, searchQuery)) return false;
    if (topFieldFilter && !recordHasDefectKey(rec, topFieldFilter)) return false;
    return true;
  };

  const filteredRecords = useMemo(() => {
    return baseScopeRecords.filter(matchesActiveFilters);
  }, [
    baseScopeRecords,
    sourceFilter,
    severityTierFilter,
    engineFilter,
    verdictFilter,
    searchQuery,
    topFieldFilter,
  ]);

  const ledgerSummary = useMemo(() => {
    let passCount = 0;
    let failCount = 0;
    let pendingCount = 0;
    let evidenceCount = 0;
    for (const r of baseScopeRecords) {
      if (r.verdict === 'PASS') passCount += 1;
      else if (r.verdict === 'FAIL') failCount += 1;
      else pendingCount += 1;
      evidenceCount += (r.checksSnapshot || []).reduce(
        (acc, c) => acc + (c.evidenceOldPath ? 1 : 0) + (c.evidenceNewPath ? 1 : 0),
        0
      );
    }
    return {
      total: baseScopeRecords.length,
      passCount,
      failCount,
      pendingCount,
      evidenceCount,
    };
  }, [baseScopeRecords]);

  const selectedRecord = useMemo(
    () =>
      selectedId
        ? records.find((r) => r.id === selectedId) || null
        : null,
    [records, selectedId]
  );

  useEffect(() => {
    if (!selectedRecord || selectedRecord.deletedAt) {
      setRoundDiff(null);
      return;
    }
    let cancelled = false;
    setRoundDiffLoading(true);
    apiJson<{ data?: { comparison?: RoundComparisonResult } }>(
      `/api/v1/verification-records/${selectedRecord.id}/round-diff`
    )
      .then(({ response, data }) => {
        if (!cancelled && response.ok && data?.data?.comparison) {
          setRoundDiff(data.data.comparison);
        }
      })
      .catch(() => {
        if (!cancelled) setRoundDiff(null);
      })
      .finally(() => {
        if (!cancelled) setRoundDiffLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedRecord]);

  const closeDetail = () => {
    setSelectedId(null);
    setEditingId(null);
    setRoundDiff(null);
    setLightboxImage(null);
    setShowExemptedDetail(false);
    onClearInitialRecord?.();
  };

  useEffect(() => {
    if (!saveFormOpen && defaultFocusKeys && defaultFocusKeys.length > 0) {
      setFocusFields(defaultFocusKeys);
    }
  }, [defaultFocusKeys, saveFormOpen]);

  const handleOpenCreateForm = () => {
    setNewVerdict(currentSnapshotPreview.suggestedVerdict);
    setNewReviewer(defaultReviewerName || '质检复核员');
    setFocusFields(defaultFocusKeys?.length ? defaultFocusKeys : defaultCoreFieldKeys());
    onToggleSaveForm(true);
  };

  const toggleFocusField = (fieldKey: string) => {
    setFocusFields((prev) =>
      prev.includes(fieldKey)
        ? prev.filter((k) => k !== fieldKey)
        : [...prev, fieldKey]
    );
  };

  const handleSubmitCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (focusFields.length === 0) {
      return;
    }
    await onCreateRecord({
      verdict: newVerdict,
      reviewer: newReviewer.trim() || '保单质检工程师',
      notes: newNotes.trim(),
      focusFields,
    });
    setNewNotes('');
    onToggleSaveForm(false);
  };

  const startEditing = (rec: VerificationRecord) => {
    setEditingId(rec.id);
    setEditVerdict(rec.verdict);
    setEditReviewer(rec.reviewer);
    setEditNotes(rec.notes);
  };

  const handleSaveEdit = async (id: string) => {
    await onUpdateRecord(id, {
      verdict: editVerdict,
      reviewer: editReviewer,
      notes: editNotes,
    });
    setEditingId(null);
  };

  const handleDelete = async (id: string) => {
    setDeletingId(id);
    try {
      await onDeleteRecord(id);
      if (selectedId === id) setSelectedId(null);
    } finally {
      setDeletingId(null);
    }
  };

  const handleRestore = async (id: string) => {
    if (!onRestoreRecord) return;
    setRestoringId(id);
    try {
      await onRestoreRecord(id);
      if (selectedId === id) setSelectedId(null);
    } finally {
      setRestoringId(null);
    }
  };


  const armedVisionCount = visionProviders.filter((p) => p.configured).length;

  const viewHeader = (() => {
    if (isAnalyticsPage) {
      return {
        title: '质量分析',
        description:
          '实时洞察双轨业务文档一致率、趋势波动与高频差异字段；点击任意指标或缺陷字段可下钻至验收台账明细。',
      };
    }
    return {
      title: '验收台账',
      description:
        '统一管理核验明细台账、归档文件与固化截图证据，支持多轮次回归对照、快捷豁免与图文包导出。',
    };
  })();

  return (
    <div className="space-y-6 sm:space-y-7">
      {/* Module 1: Frameless Top Title & Unified Scope Control Bar directly on optical canvas */}
      <header className="space-y-4 pt-1">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="space-y-1.5 min-w-0">
            <h2 className="wb-title">{viewHeader.title}</h2>
            <p className="wb-body text-ink-600">{viewHeader.description}</p>
          </div>

          <div className="flex items-center gap-2.5 flex-wrap shrink-0">
            {isAnalyticsPage ? (
              <>
                <button
                  type="button"
                  onClick={handleRefreshAll}
                  disabled={loading || analyticsLoading}
                  className="wb-btn-secondary"
                >
                  {loading || analyticsLoading ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <RefreshCw className="w-4 h-4" />
                  )}
                  <span>刷新数据</span>
                </button>
                {onPreviewHtmlReport && (
                  <button
                    type="button"
                    onClick={onPreviewHtmlReport}
                    className="wb-btn-secondary"
                  >
                    <FileCode2 className="w-4 h-4" />
                    <span>报告中心</span>
                  </button>
                )}
                {(
                  <button
                    type="button"
                    onClick={navigateToLedger}
                    className="wb-btn-primary"
                  >
                    <span>前往验收台账</span>
                    <ArrowRight className="w-4 h-4" />
                  </button>
                )}
              </>
            ) : (
              <>
                {onPreviewHtmlReport && (
                  <button
                    type="button"
                    onClick={onPreviewHtmlReport}
                    className="wb-btn-secondary"
                  >
                    <FileCode2 className="w-4 h-4" />
                    <span>报告中心</span>
                  </button>
                )}
                {onOpenAuditLogs && (
                  <button
                    type="button"
                    onClick={onOpenAuditLogs}
                    className="wb-btn-secondary"
                  >
                    <History className="w-4 h-4" />
                    <span>操作审计</span>
                  </button>
                )}
                <button
                  type="button"
                  onClick={handleRefreshAll}
                  disabled={loading || analyticsLoading}
                  className="wb-btn-secondary"
                >
                  {loading || analyticsLoading ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <RefreshCw className="w-4 h-4" />
                  )}
                  <span>刷新</span>
                </button>
                <button
                  type="button"
                  onClick={handleOpenCreateForm}
                  className="wb-btn-primary"
                >
                  <Plus className="w-4 h-4" />
                  <span>保存当前对比为验证记录</span>
                </button>
              </>
            )}
          </div>
        </div>

        {recordsScope === 'exclude' && (
          <div className="flex flex-wrap items-center justify-between gap-3">
            <GlassRadioGroup
              ariaLabel="统计与列表去重口径切换"
              value={dedupByContract ? 'dedup' : 'all'}
              options={[
                { value: 'dedup', label: '最新文档口径（去重）' },
                { value: 'all', label: '全部流水' },
              ]}
              onChange={(val) => setDedupByContract(val === 'dedup')}
            />

            <div className="flex flex-wrap items-center gap-3">
              {isAnalyticsPage ? (
                <span className="hidden xl:inline wb-meta text-[12.5px] text-ink-500">
                  点击下方任意指标、轨道或高频差异字段可下钻至验收台账
                </span>
              ) : (
                (
                  <button
                    type="button"
                    onClick={navigateToAnalytics}
                    className="wb-btn-ghost h-8 px-2.5 text-[12.5px] text-brand-700"
                  >
                    <BarChart3 className="w-3.5 h-3.5" />
                    <span>查看深度质量分析</span>
                    <ArrowRight className="w-3.5 h-3.5" />
                  </button>
                )
              )}

              <GlassRadioGroup
                ariaLabel="统计与列表时间范围切换"
                value={days === 7 ? '7' : days === 30 ? '30' : 'all'}
                options={[
                  { value: '7', label: '近 7 天', numeric: true },
                  { value: '30', label: '近 30 天', numeric: true },
                  { value: 'all', label: '全部', numeric: true },
                ]}
                onChange={(val) =>
                  setDays(val === '7' ? 7 : val === '30' ? 30 : null)
                }
              />
            </div>
          </div>
        )}
      </header>

      {/* Save Current Comparison Form Drawer */}
      {saveFormOpen && (
        <form
          onSubmit={handleSubmitCreate}
          className="wb-glass-panel p-6 space-y-5 text-[14px]"
        >
          <div className="flex items-center justify-between gap-2">
            <div className="wb-subtitle text-ink-900">归档当前文档对比快照</div>
            <span
              className={`wb-badge ${
                getModeLabel(currentSnapshotPreview.mode).className
              }`}
            >
              {getModeLabel(currentSnapshotPreview.mode).label}
            </span>
          </div>

          {currentSnapshotPreview.hasLocalOcrPreview && (
            <div
              role="status"
              className="flex items-start gap-2.5 rounded-[3px] border border-warning-line bg-warning-soft/90 px-4 py-3 text-[13.5px] font-medium leading-relaxed text-warning"
            >
              <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
              <span>
                检测到当前页面使用了浏览器本地 Tesseract OCR：<strong>仅本地 OCR 预览，不作为双版本一致结论</strong>，归档将标记为「本地 OCR 预览」并建议复核。
              </span>
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 wb-glass-well p-4">
            <div className="space-y-1">
              <span className="wb-meta block">文档标识 / 产品或投保人</span>
              <span className="wb-data font-semibold text-ink-900">
                {currentSnapshotPreview.documentKey || currentSnapshotPreview.policyNo || '待命名'}
              </span>{' '}
              {currentSnapshotPreview.documentType && (
                <span className="wb-badge wb-badge-brand mr-1">
                  {DOCUMENT_TYPE_LABELS[currentSnapshotPreview.documentType] || currentSnapshotPreview.documentType}
                </span>
              )}
              <span className="text-ink-500">
                ({currentSnapshotPreview.productName || currentSnapshotPreview.applicantName || '-'})
              </span>
            </div>
            <div className="space-y-1">
              <span className="wb-meta block">输入样本覆盖情况</span>
              <span className="wb-num text-ink-800">
                旧PDF:{' '}
                {currentSnapshotPreview.oldPdfFileName
                  ? `${currentSnapshotPreview.oldPdfPageCount}P`
                  : '未上传'}{' '}
                | 新PDF:{' '}
                {currentSnapshotPreview.newPdfFileName
                  ? `${currentSnapshotPreview.newPdfPageCount}P`
                  : '未上传'}
              </span>
            </div>
            <div className="space-y-1">
              <span className="wb-meta block">核心字段核对统计</span>
              <span className="wb-num">
                共 {currentSnapshotPreview.stats.totalChecks} 项 · 一致{' '}
                <strong className="text-success">
                  {currentSnapshotPreview.stats.matchedCount}
                </strong>{' '}
                · 差异{' '}
                <strong className="text-danger">
                  {currentSnapshotPreview.stats.diffCount}
                </strong>
              </span>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <div className="space-y-1.5">
              <label className="wb-meta block font-medium text-ink-900">
                验收结论判定
              </label>
              <select
                value={newVerdict}
                onChange={(e) =>
                  setNewVerdict(e.target.value as VerificationVerdict)
                }
                className="wb-input w-full"
              >
                <option value="PASS">校验通过 (PASS)</option>
                <option value="FAIL">存在差异 / 退回模板组修复 (FAIL)</option>
                <option value="PENDING_RETEST">
                  单边预核对 / 待上传对侧PDF复测 (PENDING_RETEST)
                </option>
              </select>
            </div>

            <div className="space-y-1.5">
              <label className="wb-meta block font-medium text-ink-900">
                审核 / 验证工程师
              </label>
              <input
                type="text"
                value={newReviewer}
                onChange={(e) => setNewReviewer(e.target.value)}
                placeholder="输入姓名或账号"
                className="wb-input w-full"
              />
            </div>

            <div className="space-y-1.5">
              <label className="wb-meta block font-medium text-ink-900">
                国产视觉模型参与情况
              </label>
              <div className="wb-glass-well wb-data px-3.5 py-2.5 text-ink-700 truncate">
                {currentSnapshotPreview.visionModelsUsed.length > 0
                  ? currentSnapshotPreview.visionModelsUsed.join(', ')
                  : `矢量解析 (${armedVisionCount} 级国产视觉模型待命)`}
              </div>
            </div>
          </div>

          <div className="space-y-2">
            <label className="wb-meta block font-medium text-ink-900">
              重点关注核心字段（将传给 AI 终验）
            </label>
            <div className="flex flex-wrap gap-2">
              {CORE_FIELD_OPTIONS.map((opt) => {
                const on = focusFields.includes(opt.fieldKey);
                return (
                  <button
                    key={opt.fieldKey}
                    type="button"
                    onClick={() => toggleFocusField(opt.fieldKey)}
                    className={on ? 'wb-chip wb-chip-active' : 'wb-chip'}
                    title={opt.fieldKey}
                  >
                    {opt.fieldLabel}
                  </button>
                );
              })}
            </div>
            <p className="wb-meta">
              已选 {focusFields.length} 项。保存前会先做 AI 终验（未配置基座时降级为规则终验）。
            </p>
          </div>

          <div className="space-y-1.5">
            <label className="wb-meta block font-medium text-ink-900">
              排障记录 / 备注说明
            </label>
            <textarea
              rows={2}
              value={newNotes}
              onChange={(e) => setNewNotes(e.target.value)}
              placeholder="例如：首轮比对归档，已核实正文与关键表格差异，待修正后上传新版本复测..."
              className="wb-input w-full"
            />
          </div>

          <div className="flex items-center justify-end gap-2.5">
            <button
              type="button"
              onClick={() => onToggleSaveForm(false)}
              className="wb-btn-secondary"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={
                saving ||
                ((!currentSnapshotPreview.documentType ||
                  currentSnapshotPreview.documentType === 'policy_contract') &&
                  focusFields.length === 0)
              }
              className="wb-btn-primary"
            >
              {saving ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : (
                <BookmarkCheck className="w-4 h-4" />
              )}
              <span>确认保存到后端台账</span>
            </button>
          </div>
        </form>
      )}

      {error && (
        <div
          role="alert"
          className="px-3.5 py-2.5 rounded-[3px] bg-danger-soft border border-danger-line text-xs text-danger flex items-center gap-2"
        >
          <AlertTriangle className="w-4 h-4 text-danger shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Analytics Standalone Page: Pure Deep Analytics Dashboard (no duplicate ledger below) */}
      {isAnalyticsPage && (
        <AcceptanceAnalyticsSection
          dedupByContract={dedupByContract}
          days={days}
          refreshTrigger={analyticsRefreshTrigger + localAnalyticsTick}
          expanded={true}
          standalone={true}
          onToggleExpanded={handleToggleAnalytics}
          activeFilter={{
            source: sourceFilter,
            severityTier: severityTierFilter,
            verdict: verdictFilter,
            verifyEngine: engineFilter,
            fieldLabel: topFieldFilter,
          }}
          onApplyFilter={(patch) => {
            drillDownToLedger(patch);
          }}
          onGoToBatchJobs={onGoToBatchJobs}
          onGoToLedger={navigateToLedger}
          onLoadingChange={setAnalyticsLoading}
        />
      )}

      {/* Ledger Page: Compact 4-Cell Clickable KPI Filter Strip */}
      {!isAnalyticsPage && recordsScope === 'exclude' && (
        <div
          aria-label="验收台账快速筛选指标"
          className="glass-panel rounded-none"
        >
          <div className="grid grid-cols-2 lg:grid-cols-4 divide-y lg:divide-y-0 lg:divide-x divide-border-strong/75 max-lg:[&>*:nth-child(even)]:border-l max-lg:[&>*:nth-child(even)]:border-border-strong/75">
            <button
              type="button"
              onClick={() => {
                setVerdictFilter('ALL');
                setSeverityTierFilter('ALL');
              }}
              className={`wb-kpi-cell px-4 py-3.5 text-left transition-colors hover:bg-surface-0/35 ${
                verdictFilter === 'ALL' && severityTierFilter === 'ALL' ? 'is-active' : ''
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="wb-meta font-medium text-ink-700">
                  {dedupByContract ? '当前口径文档' : '全部归档流水'}
                </span>
                <span className="wb-badge wb-num">截图 {ledgerSummary.evidenceCount}</span>
              </div>
              <div className="mt-1.5 wb-data text-[22px] font-semibold text-ink-900">
                {ledgerSummary.total}
              </div>
            </button>

            <button
              type="button"
              onClick={() => {
                setSeverityTierFilter('ALL');
                setVerdictFilter(verdictFilter === 'PASS' ? 'ALL' : 'PASS');
              }}
              className={`wb-kpi-cell px-4 py-3.5 text-left transition-colors hover:bg-surface-0/35 ${
                verdictFilter === 'PASS' ? 'is-active' : ''
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="wb-meta font-medium text-ink-700">校验通过</span>
                <CheckCircle2 className="w-4 h-4 text-success shrink-0" />
              </div>
              <div className="mt-1.5 wb-data text-[22px] font-semibold text-success">
                {ledgerSummary.passCount}
              </div>
            </button>

            <button
              type="button"
              onClick={() => {
                setSeverityTierFilter('ALL');
                setVerdictFilter(verdictFilter === 'FAIL' ? 'ALL' : 'FAIL');
              }}
              className={`wb-kpi-cell px-4 py-3.5 text-left transition-colors hover:bg-surface-0/35 ${
                verdictFilter === 'FAIL' ? 'is-active' : ''
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="wb-meta font-medium text-ink-700">存在差异</span>
                <XCircle className="w-4 h-4 text-danger shrink-0" />
              </div>
              <div className="mt-1.5 wb-data text-[22px] font-semibold text-danger">
                {ledgerSummary.failCount}
              </div>
            </button>

            <button
              type="button"
              onClick={() => {
                setSeverityTierFilter('ALL');
                setVerdictFilter(
                  verdictFilter === 'PENDING_RETEST' ? 'ALL' : 'PENDING_RETEST'
                );
              }}
              className={`wb-kpi-cell px-4 py-3.5 text-left transition-colors hover:bg-surface-0/35 ${
                verdictFilter === 'PENDING_RETEST' ? 'is-active' : ''
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="wb-meta font-medium text-ink-700">待复测</span>
                <Clock className="w-4 h-4 text-warning shrink-0" />
              </div>
              <div className="mt-1.5 wb-data text-[22px] font-semibold text-warning">
                {ledgerSummary.pendingCount}
              </div>
            </button>
          </div>
        </div>
      )}

      {/* Module 4: Independent Cut-Glass Core Ledger Workspace (only on ledger/evidence page) */}
      {!isAnalyticsPage && (
      <section aria-label="验收台账主工作区" className="glass-panel wb-sheet-pad space-y-5">
      {/* Panel Top Bar: Primary View (Scheme 03) Left + Recycle Bin Segmented Switch Right */}
      <div
        ref={ledgerToolbarRef}
        className="flex flex-wrap items-center justify-between gap-3 pb-4 border-b border-border-strong/75 scroll-mt-24"
      >
        <GlassRadioGroup
          ariaLabel="验收台账主工作区切换"
          value={ledgerView}
          options={[
            { value: 'records', label: '核验明细' },
            { value: 'files', label: '归档文件' },
          ]}
          onChange={(view) => setLedgerView(view)}
        />

        {onChangeRecordsScope && (
          <div className="wb-seg" role="group" aria-label="台账与回收站切换">
            <button
              type="button"
              onClick={() => onChangeRecordsScope('exclude')}
              aria-pressed={recordsScope === 'exclude'}
              className={`wb-chip h-7 px-3 text-[12.5px] ${
                recordsScope === 'exclude' ? 'wb-chip-active' : ''
              }`}
            >
              正常台账
            </button>
            <button
              type="button"
              onClick={() => onChangeRecordsScope('only')}
              aria-pressed={recordsScope === 'only'}
              className={`wb-chip h-7 px-3 text-[12.5px] ${
                recordsScope === 'only' ? 'wb-chip-active' : ''
              }`}
            >
              <span>回收站</span>
              <span className="wb-num text-[12px] opacity-80">({trashedCount})</span>
            </button>
          </div>
        )}
      </div>

      {/* Compact Single-Row Search & Glass Dropdown Filter Bar */}
      {(() => {
        const hasAnyFilter =
          sourceFilter !== 'ALL' ||
          severityTierFilter !== 'ALL' ||
          verdictFilter !== 'ALL' ||
          engineFilter !== 'ALL' ||
          topFieldFilter !== null ||
          days !== null ||
          searchQuery.trim() !== '';
        const resetAllFilters = () => {
          setSourceFilter('ALL');
          setSeverityTierFilter('ALL');
          setVerdictFilter('ALL');
          setEngineFilter('ALL');
          setTopFieldFilter(null);
          setDays(null);
          setSearchQuery('');
        };
        return (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2.5">
              <div className="flex-1 min-w-[200px]">
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="按文档标识、文件名、审核人或备注检索..."
                  aria-label="检索验收台账记录"
                  className="wb-input h-[38px] w-full box-border text-[13px]"
                />
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <label
                  className={`wb-filter-select-wrap ${
                    sourceFilter !== 'ALL' ? 'is-filtered' : ''
                  }`}
                >
                  <span className="wb-filter-select-label">来源</span>
                  <select
                    aria-label="来源轨道筛选"
                    value={sourceFilter}
                    onChange={(e) =>
                      setSourceFilter(e.target.value as 'ALL' | VerificationSource)
                    }
                    className="wb-filter-select"
                  >
                    <option value="ALL">全部</option>
                    <option value="MANUAL">手工</option>
                    <option value="BATCH_S3">批量核验</option>
                  </select>
                </label>

                <label
                  className={`wb-filter-select-wrap ${
                    severityTierFilter !== 'ALL' ? 'is-filtered' : ''
                  }`}
                >
                  <span className="wb-filter-select-label">风险等级</span>
                  <select
                    aria-label="风险等级筛选"
                    value={severityTierFilter}
                    onChange={(e) => {
                      setSeverityTierFilter(e.target.value as 'ALL' | RecordSeverityTier);
                      setVerdictFilter('ALL');
                    }}
                    className="wb-filter-select"
                  >
                    <option value="ALL">全部</option>
                    <option value="PASS">通过</option>
                    <option value="BLOCKER">存在差异（不一致）</option>
                    <option value="MAJOR">严重</option>
                    <option value="MINOR">轻微</option>
                  </select>
                </label>

                <label
                  className={`wb-filter-select-wrap ${
                    verdictFilter !== 'ALL' ? 'is-filtered' : ''
                  }`}
                >
                  <span className="wb-filter-select-label">核验结论</span>
                  <select
                    aria-label="核验结论筛选"
                    value={verdictFilter}
                    onChange={(e) => {
                      setVerdictFilter(e.target.value);
                      setSeverityTierFilter('ALL');
                    }}
                    className="wb-filter-select"
                  >
                    <option value="ALL">全部</option>
                    <option value="PASS">通过</option>
                    <option value="FAIL">存在差异</option>
                    <option value="PENDING_RETEST">待复测</option>
                  </select>
                </label>

                <label
                  className={`wb-filter-select-wrap ${
                    engineFilter !== 'ALL' ? 'is-filtered' : ''
                  }`}
                >
                  <span className="wb-filter-select-label">终验引擎</span>
                  <select
                    aria-label="终验引擎筛选"
                    value={engineFilter}
                    onChange={(e) =>
                      setEngineFilter(e.target.value as 'ALL' | VerifyEngineSource)
                    }
                    className="wb-filter-select"
                  >
                    <option value="ALL">全部</option>
                    <option value="ai_final">AI 终验</option>
                    <option value="rule_fallback">规则降级终验</option>
                    <option value="local_ocr_preview">本地 OCR 预览</option>
                  </select>
                </label>

                {hasAnyFilter && (
                  <button
                    type="button"
                    onClick={resetAllFilters}
                    className="wb-btn-ghost h-[38px] px-3 text-[13px] text-brand-700"
                  >
                    <RotateCcw className="w-3.5 h-3.5" />
                    <span>重置筛选</span>
                  </button>
                )}
              </div>
            </div>

            {topFieldFilter && (
              <div
                aria-label="当前生效的缺陷字段筛选"
                className="wb-glass-well px-3.5 py-2 flex flex-wrap items-center justify-between gap-2 text-[12px]"
              >
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="wb-meta font-medium text-ink-700">缺陷字段联动筛选：</span>
                  <button
                    type="button"
                    onClick={() => setTopFieldFilter(null)}
                    className="wb-badge wb-badge-brand cursor-pointer"
                    title="点击清除缺陷字段筛选"
                  >
                    {topFieldFilter} ×
                  </button>
                </div>
                <button
                  type="button"
                  onClick={() => setTopFieldFilter(null)}
                  className="wb-btn-ghost h-7 px-2 text-[12px] text-brand-700"
                >
                  清除字段筛选
                </button>
              </div>
            )}
          </div>
        );
      })()}

      {recordsScope === 'only' && (
        <div className="wb-glass-well px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-[12.5px] text-ink-700">
          <span>
            当前处于<strong>回收站</strong>视图，展示已软删除的验证记录；点击「恢复记录」可放回正常台账。
          </span>
          <button
            type="button"
            onClick={() => onChangeRecordsScope?.('exclude')}
            className="wb-btn-ghost h-7 px-2 text-[12.5px] text-brand-700"
          >
            返回正常台账
          </button>
        </div>
      )}

      {/* Main Master-Detail Area */}
      {loading ? (
        <div className="wb-glass-well p-10 text-center wb-meta flex items-center justify-center gap-2">
          <Loader2 className="w-4 h-4 animate-spin text-brand-600" />
          <span>正在从后端持久化台账加载验证记录...</span>
        </div>
      ) : filteredRecords.length === 0 ? (
        <div className="wb-glass-well p-8 text-center space-y-2.5">
          <BookmarkCheck className="w-8 h-8 text-brand-400 mx-auto" />
          <div className="wb-card-title text-ink-900">
            暂无符合条件的对比验证记录
          </div>
          <p className="wb-meta">
            点击「保存当前对比为验证记录」，将核对快照写入台账。
          </p>
        </div>
      ) : ledgerView === 'files' ? (
        <div className="border border-border-strong/75 overflow-hidden">
          <div className="px-4 py-3 border-b border-border-strong/75 bg-surface-0/26 flex flex-wrap items-center justify-between gap-2">
            <span className="wb-card-title text-[14px] text-ink-900">归档文件溯源</span>
            <span className="wb-badge wb-num">共 {filteredRecords.length} 条</span>
          </div>
          <div className="overflow-x-auto max-h-[540px] overflow-y-auto">
            <table className="wb-table">
              <thead>
                <tr>
                  <th>文档标识</th>
                  <th>基准文档</th>
                  <th>目标文档</th>
                  <th>固化截图</th>
                  <th>结论</th>
                  <th>归档时间</th>
                  <th className="text-right">证据导出</th>
                </tr>
              </thead>
              <tbody>
                {filteredRecords.map((rec) => {
                  const evCount = (rec.checksSnapshot || []).reduce(
                    (acc, c) => acc + (c.evidenceOldPath ? 1 : 0) + (c.evidenceNewPath ? 1 : 0),
                    0
                  );
                  return (
                    <tr
                      key={rec.id}
                      className="cursor-pointer hover:bg-brand-50/50"
                      onClick={() => setSelectedId(rec.id)}
                    >
                      <td className="wb-data font-medium text-ink-900 whitespace-nowrap">
                        <span>{rec.documentKey || rec.policyNo || '—'}</span>
                        {rec.documentType && rec.documentType !== 'policy_contract' && (
                          <span className="wb-badge wb-badge-brand ml-1.5">
                            {DOCUMENT_TYPE_LABELS[rec.documentType] || rec.documentType}
                          </span>
                        )}
                      </td>
                      <td className="break-all wb-data text-[13px] text-ink-700">
                        {rec.oldPdfFileName
                          ? `${rec.oldPdfFileName}（${rec.oldPdfPageCount} 页）`
                          : '—'}
                      </td>
                      <td className="break-all wb-data text-[13px] text-ink-700">
                        {rec.newPdfFileName
                          ? `${rec.newPdfFileName}（${rec.newPdfPageCount} 页）`
                          : '—'}
                      </td>
                      <td className="whitespace-nowrap">
                        <span className={`wb-badge wb-num ${evCount > 0 ? 'wb-badge-brand' : ''}`}>
                          <ImageIcon className="w-3 h-3" />
                          <span>{evCount} 张</span>
                        </span>
                      </td>
                      <td className="whitespace-nowrap">{getVerdictBadge(rec.verdict)}</td>
                      <td className="wb-data text-ink-600 whitespace-nowrap">
                        {new Date(rec.createdAt).toLocaleString('zh-CN', {
                          month: '2-digit',
                          day: '2-digit',
                          hour: '2-digit',
                          minute: '2-digit',
                        })}
                      </td>
                      <td
                        className="text-right whitespace-nowrap"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <button
                          type="button"
                          onClick={() => void downloadRecordsExport([rec.id], 'zip')}
                          className="wb-btn-ghost h-7 px-2.5 text-[12px] text-brand-700"
                          title="导出该文档的图文 ZIP 证据包"
                        >
                          <Download className="w-3.5 h-3.5" />
                          <span>图文 ZIP</span>
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      ) : (() => {
        const visibleIds = filteredRecords.map((r) => r.id);
        const selectedVisibleCount = visibleIds.filter((id) =>
          selectedExportIds.includes(id)
        ).length;
        const allVisibleSelected =
          visibleIds.length > 0 && selectedVisibleCount === visibleIds.length;
        const someVisibleSelected =
          selectedVisibleCount > 0 && selectedVisibleCount < visibleIds.length;
        const toggleSelectAllVisible = () => {
          if (allVisibleSelected) {
            onChangeSelectedExportIds(
              selectedExportIds.filter((id) => !visibleIds.includes(id))
            );
          } else {
            onChangeSelectedExportIds(
              Array.from(new Set([...selectedExportIds, ...visibleIds]))
            );
          }
        };
        return (
          <div className="border border-border-strong/75 overflow-hidden">
            {/* List Action Bar: Standard Select-All Checkbox Left + Export Buttons Right */}
            <div className="px-4 py-3 border-b border-border-strong/75 bg-surface-0/26 flex flex-wrap items-center justify-between gap-3">
              <label className="inline-flex items-center gap-2.5 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={allVisibleSelected}
                  ref={(el) => {
                    if (el) el.indeterminate = someVisibleSelected;
                  }}
                  onChange={toggleSelectAllVisible}
                  aria-label="全选当前列表记录"
                  className="h-4 w-4 shrink-0 accent-[var(--color-brand-600)]"
                />
                <span className="wb-num text-[13.5px] font-medium text-ink-900">
                  共 {filteredRecords.length} 条核验明细
                </span>
                {selectedExportIds.length > 0 && (
                  <span className="wb-badge wb-badge-brand wb-num">
                    已选 {selectedExportIds.length} 份
                  </span>
                )}
              </label>

              {onExportSelected && (
                <div className="flex items-center gap-2 flex-wrap">
                  <button
                    type="button"
                    disabled={selectedExportIds.length === 0 || exportingFormat !== null}
                    onClick={() => {
                      setExportingFormat('zip');
                      Promise.resolve(onExportSelected('zip')).finally(() =>
                        setExportingFormat(null)
                      );
                    }}
                    className={`wb-btn-secondary h-8 px-3 text-[13px] ${
                      selectedExportIds.length > 0 ? 'is-active' : ''
                    }`}
                    title={
                      selectedExportIds.length === 0
                        ? '请先勾选待导出的文档记录'
                        : `导出含截图 ZIP 证据包 (${selectedExportIds.length} 份)`
                    }
                  >
                    <Download className="w-3.5 h-3.5" />
                    <span>
                      {exportingFormat === 'zip'
                        ? '打包中…'
                        : `导出图文 ZIP (${selectedExportIds.length})`}
                    </span>
                  </button>
                  <button
                    type="button"
                    disabled={selectedExportIds.length === 0 || exportingFormat !== null}
                    onClick={() => {
                      setExportingFormat('html');
                      Promise.resolve(onExportSelected('html')).finally(() =>
                        setExportingFormat(null)
                      );
                    }}
                    className="wb-btn-secondary h-8 px-3 text-[13px]"
                    title="导出可离线浏览的带图 HTML 报告"
                  >
                    {exportingFormat === 'html' ? '生成中…' : '导出离线 HTML'}
                  </button>
                  {onPreviewHtmlReport && (
                    <button
                      type="button"
                      onClick={onPreviewHtmlReport}
                      className="wb-btn-secondary h-8 px-3 text-[13px]"
                      title="前端在线预览多份归档证据导出报告 HTML 页面（无数据时自动展示模拟样例）"
                    >
                      在线预览 HTML
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={filteredRecords.length === 0}
                    onClick={() => setPushModalOpen(true)}
                    className={`wb-btn-primary h-8 px-3 text-[13px] ${
                      selectedExportIds.length > 0 ? '' : 'opacity-90'
                    }`}
                    title="选择对比报告并推送给指定人员或角色"
                  >
                    <Send className="w-3.5 h-3.5" />
                    <span>
                      {selectedExportIds.length > 0
                        ? `推送报告 (${selectedExportIds.length})`
                        : '推送报告'}
                    </span>
                  </button>
                </div>
              )}
            </div>

            {/* Strict CSS Grid Column Header (Desktop lg+) */}
            <div className="hidden lg:grid wb-ledger-grid-head px-4 py-2.5 border-b border-border-subtle bg-surface-0/18 text-[12px] font-medium text-ink-500">
              <span />
              <span>文档标识与双端 PDF</span>
              <span>轮次与来源</span>
              <span>终验引擎与结论</span>
              <span>一致与差异</span>
              <span className="text-right">时间与操作</span>
            </div>

            <div className="divide-y divide-border-subtle max-h-[540px] overflow-y-auto">
              {filteredRecords.map((rec) => {
                const checked = selectedExportIds.includes(rec.id);
                const groupKey = recordGroupKey(rec);
                const policyRounds = roundsByPolicy.get(groupKey) || [rec];
                const hasMultiRound = policyRounds.length > 1 || (rec.roundNo ?? 1) > 1;
                const isExpanded = Boolean(expandedPolicies[groupKey]);
                const olderRounds = policyRounds.filter((item) => item.id !== rec.id);
                const isLocalOcr = resolveRecordEngine(rec) === 'local_ocr_preview';

                return (
                  <React.Fragment key={rec.id}>
                    <div
                      onClick={() => setSelectedId(rec.id)}
                      className="wb-ledger-grid-row px-4 py-3 cursor-pointer bg-surface-0/20 hover:bg-brand-50/42 transition-colors"
                    >
                      {/* Col 1: Checkbox */}
                      <div
                        className="flex items-center"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          aria-label={`选择文档 ${rec.documentKey || rec.policyNo || rec.id}`}
                          className="h-4 w-4 shrink-0 accent-[var(--color-brand-600)]"
                          onChange={(e) => {
                            if (e.target.checked) {
                              onChangeSelectedExportIds([
                                ...selectedExportIds,
                                rec.id,
                              ]);
                            } else {
                              onChangeSelectedExportIds(
                                selectedExportIds.filter((id) => id !== rec.id)
                              );
                            }
                          }}
                        />
                      </div>

                      {/* Col 2: Document Key / Policy No + Dual PDF Summary + Local OCR Warning */}
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="wb-data font-semibold text-[14px] text-ink-900 truncate">
                            {rec.documentKey || rec.policyNo || rec.id}
                          </span>
                          {rec.documentType && rec.documentType !== 'policy_contract' && (
                            <span className="wb-badge wb-badge-brand">
                              {DOCUMENT_TYPE_LABELS[rec.documentType] || rec.documentType}
                            </span>
                          )}
                        </div>
                        <div
                          className="mt-0.5 truncate wb-meta text-[12.5px] leading-snug"
                          title={`${rec.oldPdfFileName || '—'} / ${rec.newPdfFileName || '—'}`}
                        >
                          {briefPdfName(rec.oldPdfFileName, rec.oldPdfPageCount)}
                          <span className="text-ink-400"> · </span>
                          {briefPdfName(rec.newPdfFileName, rec.newPdfPageCount)}
                        </div>
                        {isLocalOcr && (
                          <div className="mt-1 inline-flex items-center gap-1 text-[12px] font-medium text-warning">
                            <AlertTriangle className="w-3 h-3 shrink-0" />
                            <span>仅本地 OCR 预览，不作为双版本一致结论</span>
                          </div>
                        )}
                      </div>

                      {/* Col 3: Round + Source */}
                      <div className="flex flex-wrap items-center gap-1.5 max-lg:col-start-2">
                        <span
                          className={`wb-badge wb-num ${
                            (rec.roundNo ?? 1) > 1 ? 'wb-badge-brand' : ''
                          }`}
                        >
                          第 {rec.roundNo ?? 1} 轮
                        </span>
                        {getSourceBadge(rec.source)}
                      </div>

                      {/* Col 4: Verify Engine + Verdict */}
                      <div className="flex flex-wrap items-center gap-1.5 max-lg:col-start-2">
                        {getVerifyEngineBadge(rec.verifyEngine)}
                        {getVerdictBadge(rec.verdict)}
                      </div>

                      {/* Col 5: Matched / Diff / Exempted */}
                      <div className="wb-data text-[13px] text-ink-600 whitespace-nowrap max-lg:col-start-2">
                        一致{' '}
                        <strong className="text-success">
                          {rec.stats.matchedCount}
                        </strong>
                        {' · '}
                        差异{' '}
                        <strong className="text-danger">
                          {rec.stats.diffCount}
                        </strong>
                        {(rec.stats.exemptedCount ?? 0) > 0 && (
                          <span className="text-ink-500 ml-1">
                            (豁免 {rec.stats.exemptedCount})
                          </span>
                        )}
                      </div>

                      {/* Col 6: Time + Inline History Expand + Soft Delete / Restore */}
                      <div
                        className="flex flex-wrap items-center lg:justify-end gap-2 max-lg:col-start-2"
                        onClick={(e) => e.stopPropagation()}
                      >
                        {recordsScope === 'only' && rec.deletedBy && (
                          <span className="wb-meta text-[12px]">
                            {rec.deletedBy}
                          </span>
                        )}
                        <span className="wb-meta wb-num text-[12.5px] whitespace-nowrap">
                          {new Date(rec.deletedAt || rec.createdAt).toLocaleString('zh-CN', {
                            month: '2-digit',
                            day: '2-digit',
                            hour: '2-digit',
                            minute: '2-digit',
                          })}
                        </span>

                        {!showAllRounds &&
                          recordsScope === 'exclude' &&
                          hasMultiRound &&
                          olderRounds.length > 0 && (
                            <button
                              type="button"
                              onClick={() =>
                                setExpandedPolicies((prev) => ({
                                  ...prev,
                                  [groupKey]: !prev[groupKey],
                                }))
                              }
                              aria-expanded={isExpanded}
                              className="wb-btn-ghost h-7 px-2 text-[12px] text-brand-700 shrink-0"
                              title="展开该合同全部历史复测轮次"
                            >
                              {isExpanded ? (
                                <ChevronDown className="w-3.5 h-3.5" />
                              ) : (
                                <ChevronRight className="w-3.5 h-3.5" />
                              )}
                              <span className="wb-num">历史({policyRounds.length})</span>
                            </button>
                          )}

                        {recordsScope === 'exclude' ? (
                          <button
                            type="button"
                            disabled={deletingId === rec.id}
                            onClick={() => void handleDelete(rec.id)}
                            className="wb-btn-danger-ghost h-7 px-2 text-[12px] shrink-0"
                            title="移入回收站"
                            aria-label={`移入回收站 ${rec.documentKey || rec.policyNo || rec.id}`}
                          >
                            {deletingId === rec.id ? (
                              <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            ) : (
                              <Trash2 className="w-3.5 h-3.5" />
                            )}
                          </button>
                        ) : (
                          onRestoreRecord && (
                            <button
                              type="button"
                              disabled={restoringId === rec.id}
                              onClick={() => void handleRestore(rec.id)}
                              className="wb-btn-secondary h-7 px-2.5 text-[12px] shrink-0"
                            >
                              <RotateCcw className="w-3 h-3" />
                              <span>{restoringId === rec.id ? '恢复中…' : '恢复记录'}</span>
                            </button>
                          )
                        )}
                      </div>
                    </div>

                    {!showAllRounds && olderRounds.length > 0 && (
                      <div
                        className={`wb-collapse-panel ${isExpanded ? 'is-open' : ''}`}
                        aria-hidden={!isExpanded}
                      >
                        <div className="wb-collapse-inner">
                          <div className="ml-8 mr-4 mb-2 border border-border-subtle bg-surface-0/36 backdrop-blur-sm divide-y divide-border-subtle">
                            {olderRounds.map((hist) => (
                              <button
                                key={hist.id}
                                type="button"
                                onClick={() => setSelectedId(hist.id)}
                                className="w-full px-3.5 py-2 flex flex-wrap items-center justify-between gap-2 text-left hover:bg-brand-50/60 text-[12.5px] transition-colors"
                              >
                                <div className="flex items-center gap-2 flex-wrap">
                                  <span className="wb-badge wb-num">
                                    第 {hist.roundNo ?? 1} 轮
                                  </span>
                                  {getVerdictBadge(hist.verdict)}
                                  <span className="wb-mono text-ink-600">{hist.id}</span>
                                </div>
                                <div className="flex items-center gap-3 wb-meta wb-num">
                                  <span>
                                    一致 {hist.stats.matchedCount} / 差异 {hist.stats.diffCount}
                                  </span>
                                  <span>{new Date(hist.createdAt).toLocaleString('zh-CN')}</span>
                                </div>
                              </button>
                            ))}
                          </div>
                        </div>
                      </div>
                    )}
                  </React.Fragment>
                );
              })}
            </div>
          </div>
        );
      })()}
      </section>
      )}

      <VerificationRecordDetailModal
        selectedRecord={selectedRecord}
        closeDetail={closeDetail}
        editingId={editingId}
        setEditingId={setEditingId}
        startEditing={startEditing}
        editVerdict={editVerdict}
        setEditVerdict={setEditVerdict}
        editReviewer={editReviewer}
        setEditReviewer={setEditReviewer}
        editNotes={editNotes}
        setEditNotes={setEditNotes}
        handleSaveEdit={handleSaveEdit}
        saving={saving}
        deletingId={deletingId}
        handleDelete={handleDelete}
        restoringId={restoringId}
        handleRestore={handleRestore}
        onRestoreRecord={onRestoreRecord}
        roundDiff={roundDiff}
        roundDiffLoading={roundDiffLoading}
        showExemptedDetail={showExemptedDetail}
        setShowExemptedDetail={setShowExemptedDetail}
        onQuickExempt={onQuickExempt}
        handleQuickExemptWithRefresh={handleQuickExemptWithRefresh}
        lightboxImage={lightboxImage}
        setLightboxImage={setLightboxImage}
        setSelectedId={setSelectedId}
      />
      <ReportPushModal
        open={pushModalOpen}
        onClose={() => setPushModalOpen(false)}
        reportType="verification_record"
        availableReports={filteredRecords.map((rec) => ({
          id: rec.id,
          title: rec.policyNo || rec.documentKey || rec.id,
          subtitle: [rec.productName, rec.oldPdfFileName].filter(Boolean).join(' · '),
          badge: rec.verdict,
        }))}
        initialSelectedIds={selectedExportIds}
      />
    </div>
  );
};

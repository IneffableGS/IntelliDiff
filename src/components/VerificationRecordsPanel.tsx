import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  DomesticVisionProviderInfo,
  QuickExemptDraft,
  RecordSeverityTier,
  RoundComparisonResult,
  ThreeWayStatus,
  VerificationMode,
  VerificationRecord,
  VerificationSource,
  VerificationVerdict,
  VerifyEngineSource,
} from '../types/contract';
import { DOCUMENT_TYPE_LABELS, recordGroupKey } from '../utils/pdfCompareHelpers';
import {
  BookmarkCheck,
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
  evidenceImageUrl,
  recordExportAuditEvent,
} from '../utils/api';
import {
  CORE_FIELD_OPTIONS,
  defaultCoreFieldKeys,
} from '../utils/coreFields';
import { CtaArrowButton } from './CtaArrowButton';
import { QuickExemptControl } from './QuickExemptControl';
import { GlassRadioGroup } from './GlassRadioGroup';
import {
  AcceptanceAnalyticsSection,
  LedgerInPlaceFilterPatch,
} from './AcceptanceAnalyticsSection';

const ANALYTICS_EXPANDED_STORAGE_KEY = 'wb.ledger.analyticsExpanded.v1';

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
  /** 质量与证据域路由聚焦模式：质量分析 / 验收台账 / 证据与归档 */
  viewFocus?: 'analytics' | 'ledger' | 'evidence';
}

function briefPdfName(fileName: string | undefined, pageCount: number | undefined): string {
  if (!fileName) return '—';
  const pages = typeof pageCount === 'number' && pageCount > 0 ? ` · ${pageCount}P` : '';
  if (fileName.length <= 32) return `${fileName}${pages}`;
  return `${fileName.slice(0, 16)}…${fileName.slice(-10)}${pages}`;
}

const CORE_BLOCKER_KEYS = new Set([
  'ContNo',
  'AppntName',
  'AppntIDNo',
  'InsuredName',
  'InsuredIDNo',
  'Amnt',
]);

export function classifyRecordSeverityTier(rec: VerificationRecord): RecordSeverityTier {
  if (rec.verdict === 'PASS') return 'PASS';
  const nonBlock = new Set([
    'MATCH',
    'OLD_MATCH_XML_ONLY',
    'NEW_MATCH_XML_ONLY',
    'XML_ONLY',
  ]);
  let fbBlocker = 0;
  let fbMajor = 0;
  let fbMinor = 0;
  for (const chk of rec.checksSnapshot || []) {
    if (chk.exempted || nonBlock.has(chk.status)) continue;
    if (CORE_BLOCKER_KEYS.has(chk.fieldKey)) fbBlocker += 1;
    else fbMajor += 1;
  }
  for (const diff of rec.compareDiffsSnapshot || []) {
    if (diff.exempted) continue;
    const risk = String(diff.risk || 'low').toLowerCase();
    if (risk === 'high' || (diff.fieldKey && CORE_BLOCKER_KEYS.has(diff.fieldKey))) {
      fbBlocker += 1;
    } else if (risk === 'medium') {
      fbMajor += 1;
    } else {
      fbMinor += 1;
    }
  }
  const blocker = Math.max(rec.stats?.blockerCount ?? 0, fbBlocker);
  const major = Math.max(rec.stats?.majorCount ?? 0, fbMajor);
  const minor = Math.max(rec.stats?.minorCount ?? 0, fbMinor);
  if (blocker > 0 || (major === 0 && minor === 0 && rec.verdict === 'FAIL')) {
    return 'BLOCKER';
  }
  if (major > 0) return 'MAJOR';
  return 'MINOR';
}

function resolveRecordEngine(rec: VerificationRecord): VerifyEngineSource {
  if (rec.verifyEngine) return rec.verifyEngine;
  if ((rec.visionModelsUsed || []).includes('AI 基座终验')) return 'ai_final';
  return 'rule_fallback';
}

function getModeLabel(mode: VerificationMode): {
  label: string;
  className: string;
} {
  switch (mode) {
    case 'THREE_WAY_REAL':
      return {
        label: '双版本对比',
        className: 'bg-brand-100 text-brand-800 border-brand-200',
      };
    case 'OLD_PDF_ONLY':
      return {
        label: '仅基准文档',
        className: 'bg-brand-50 text-brand-800 border-brand-100',
      };
    case 'NEW_PDF_ONLY':
      return {
        label: '仅目标文档',
        className: 'bg-brand-50 text-brand-800 border-brand-100',
      };
    default:
      return {
        label: '演示基线核对',
        className: 'bg-surface-2 text-ink-700 border-border-subtle',
      };
  }
}

function getVerdictBadge(verdict: VerificationVerdict) {
  if (verdict === 'PASS') {
    return (
      <span className="wb-badge wb-badge-success">
        <CheckCircle2 className="w-3.5 h-3.5" />
        校验通过
      </span>
    );
  }
  if (verdict === 'FAIL') {
    return (
      <span className="wb-badge wb-badge-danger">
        <XCircle className="w-3.5 h-3.5" />
        存在差异
      </span>
    );
  }
  return (
    <span className="wb-badge wb-badge-warning">
      <Clock className="w-3.5 h-3.5" />
      待复测
    </span>
  );
}

function getSourceBadge(source?: string) {
  if (source === 'BATCH_S3') {
    return <span className="wb-badge">批量对象存储</span>;
  }
  return <span className="wb-badge">手工</span>;
}

function getVerifyEngineBadge(engine?: VerifyEngineSource) {
  if (engine === 'ai_final') {
    return <span className="wb-badge wb-badge-brand">AI 终验</span>;
  }
  if (engine === 'local_ocr_preview') {
    return <span className="wb-badge wb-badge-warning">本地 OCR 预览</span>;
  }
  return <span className="wb-badge">规则降级终验</span>;
}

function renderStatusLabel(
  status: ThreeWayStatus,
  oldVal?: string,
  newVal?: string
): {
  text: string;
  cls: string;
} {
  switch (status) {
    case 'MATCH':
      return { text: '双方一致', cls: 'bg-success-soft text-success' };
    case 'OLD_MATCH_XML_ONLY':
      return {
        text: '基准文档已提取 (待传目标文档)',
        cls: 'bg-brand-50 text-brand-800 border border-brand-100',
      };
    case 'NEW_MATCH_XML_ONLY':
      return {
        text: '目标文档已提取 (待传基准文档)',
        cls: 'bg-brand-50 text-brand-800 border border-brand-100',
      };
    case 'NEW_PLATFORM_ERR':
      return { text: '目标文档差异/异常', cls: 'bg-danger-soft text-danger' };
    case 'OLD_PLATFORM_DIFF':
      return { text: '格式/字典差异', cls: 'bg-warning-soft text-warning' };
    case 'BOTH_DIFF':
      if (!oldVal && !newVal) {
        return { text: '均未检出', cls: 'bg-warning-soft text-warning' };
      }
      return { text: '存在差异', cls: 'bg-danger-soft text-danger' };
    default:
      return { text: '存在差异', cls: 'bg-danger-soft text-danger' };
  }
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
}) => {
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

  const exportRecordMarkdown = (rec: VerificationRecord) => {
    const modeInfo = getModeLabel(rec.mode);
    const engineText =
      rec.verifyEngine === 'ai_final'
        ? 'AI 终验'
        : rec.verifyEngine === 'local_ocr_preview'
          ? '本地 OCR 预览（仅本地 OCR 预览，不作为双版本一致结论）'
          : '规则降级终验';
    const docLabel = DOCUMENT_TYPE_LABELS[rec.documentType || 'generic_doc'] || rec.documentType || '通用文档';
    const displayKey = rec.documentKey || rec.policyNo || rec.id;
    const safeFileKey = displayKey.replace(/[\\/:*?"<>|]/g, '_');
    const lines = [
      `# 文档双版比对归档记录 (${rec.id})`,
      '',
      `- **验证时间**: ${new Date(rec.createdAt).toLocaleString('zh-CN')}`,
      `- **文档类型**: ${docLabel} | **文档标识**: ${displayKey}${rec.policyNo ? ` | **保单号**: ${rec.policyNo}` : ''}`,
      `- **比对模式**: ${modeInfo.label}`,
      `- **最终结论**: ${rec.verdict} | **终验引擎**: ${engineText} | **审核人**: ${rec.reviewer}`,
      `- **基准文档**: ${rec.oldPdfFileName || '(未上传)'} (${rec.oldPdfPageCount} 页)`,
      `- **目标文档**: ${rec.newPdfFileName || '(未上传)'} (${rec.newPdfPageCount} 页)`,
      `- **视觉大模型**: ${rec.visionModelsUsed.join(' / ') || '纯矢量解析 (未调用视觉OCR)'}`,
      `- **审核备注**: ${rec.notes || '无'}`,
      '',
      '## 核心字段快照',
      '| 字段名 | 基准文档值 | 目标文档值 | 比对结论 | 说明 |',
      '| --- | --- | --- | --- | --- |',
      ...rec.checksSnapshot.map(
        (c) =>
          `| ${c.fieldLabel} | ${c.oldPdfValue || '-'} | ${c.newPdfValue || '-'} | ${renderStatusLabel(c.status, c.oldPdfValue, c.newPdfValue).text} | ${c.note} |`
      ),
    ];

    const blob = new Blob([lines.join('\n')], {
      type: 'text/markdown;charset=utf-8',
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `验证记录_${safeFileKey}_${rec.id}.md`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
    recordExportAuditEvent({
      count: 1,
      policyNos: [displayKey],
      format: 'markdown',
    });
  };

  const armedVisionCount = visionProviders.filter((p) => p.configured).length;

  const viewHeader = (() => {
    if (viewFocus === 'analytics') {
      return {
        title: '质量分析',
        description:
          '基于验收台账实时统计双轨业务文档一致率、高频差异字段与风险分布（反映业务文档内容一致性，不等同于算法识别准确率）。',
      };
    }
    if (viewFocus === 'evidence') {
      return {
        title: '证据与归档',
        description:
          '集中管理已归档原件、固化差异截图与多轮次核验溯源记录，支持单案证据下载与 HTML/ZIP 归档包导出。',
      };
    }
    return {
      title: '验收台账',
      description:
        '核验明细台账、多轮次回归对比与归档文件溯源，点击记录行可查看完整核对详情与固化截图证据。',
    };
  })();

  return (
    <div className="space-y-8 sm:space-y-9">
      {/* Module 1: Frameless Top Title & Unified Scope Control Bar directly on optical canvas */}
      <header className="space-y-4 pt-1">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="space-y-1.5 min-w-0">
            <h2 className="wb-title">{viewHeader.title}</h2>
            <p className="wb-body text-ink-600">{viewHeader.description}</p>
          </div>

          <div className="flex items-center gap-2.5 flex-wrap shrink-0">
            {onPreviewHtmlReport && (
              <button
                type="button"
                onClick={onPreviewHtmlReport}
                className="wb-btn-secondary"
              >
                <span>预览 HTML 报告</span>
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

            <span className="hidden xl:inline wb-meta text-[12.5px] text-ink-500">
              点击下方指标卡或缺陷字段可就地筛选台账
            </span>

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
                placeholder="输入姓名或工号"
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

      {/* Layer 1 + Collapsible Layer 2: Gatekeeper KPIs, Dual-Track Summary & Deep Analytics */}
      {recordsScope === 'exclude' && (
        <AcceptanceAnalyticsSection
          dedupByContract={dedupByContract}
          days={days}
          refreshTrigger={analyticsRefreshTrigger + localAnalyticsTick}
          expanded={analyticsExpanded}
          onToggleExpanded={handleToggleAnalytics}
          activeFilter={{
            source: sourceFilter,
            severityTier: severityTierFilter,
            verdict: verdictFilter,
            verifyEngine: engineFilter,
            fieldLabel: topFieldFilter,
          }}
          onApplyFilter={handleApplyAnalyticsFilter}
          onGoToBatchJobs={onGoToBatchJobs}
          onLoadingChange={setAnalyticsLoading}
        />
      )}

      {/* Module 4: Independent Cut-Glass Core Ledger Workspace */}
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
                    <option value="BATCH_S3">批量对象存储</option>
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
                  <th>结论</th>
                  <th>归档时间</th>
                </tr>
              </thead>
              <tbody>
                {filteredRecords.map((rec) => (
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
                    <td className="break-all wb-data text-[13.5px] text-ink-700">
                      {rec.oldPdfFileName
                        ? `${rec.oldPdfFileName}（${rec.oldPdfPageCount} 页）`
                        : '—'}
                    </td>
                    <td className="break-all wb-data text-[13.5px] text-ink-700">
                      {rec.newPdfFileName
                        ? `${rec.newPdfFileName}（${rec.newPdfPageCount} 页）`
                        : '—'}
                    </td>
                    <td className="whitespace-nowrap">{getVerdictBadge(rec.verdict)}</td>
                    <td className="wb-data text-ink-600 whitespace-nowrap">
                      {new Date(rec.createdAt).toLocaleString()}
                    </td>
                  </tr>
                ))}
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

      {selectedRecord &&
        typeof document !== 'undefined' &&
        createPortal(
          <div
            className="fixed inset-0 z-50 wb-glass-backdrop flex items-center justify-center p-4"
            role="dialog"
            aria-modal="true"
            aria-label="验证记录详情"
            onClick={closeDetail}
          >
          <div
            className="wb-glass-modal text-ink-800 w-full max-w-4xl max-h-[85vh] flex flex-col overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="px-6 sm:px-7 py-5 border-b border-border-strong/75 flex flex-wrap items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="flex items-center gap-2.5 flex-wrap">
                  <span className="wb-data text-[17px] font-semibold text-ink-900">
                    {selectedRecord.documentKey || selectedRecord.policyNo || selectedRecord.id}
                  </span>
                  {selectedRecord.documentType && (
                    <span className="wb-badge wb-badge-brand">
                      {DOCUMENT_TYPE_LABELS[selectedRecord.documentType] || selectedRecord.documentType}
                    </span>
                  )}
                  <span className="wb-badge wb-badge-brand wb-num">
                    第 {selectedRecord.roundNo ?? 1} 轮复测
                  </span>
                  <span className="wb-mono text-ink-500 truncate">{selectedRecord.id}</span>
                  {getSourceBadge(selectedRecord.source)}
                  {getVerifyEngineBadge(selectedRecord.verifyEngine)}
                  {getVerdictBadge(selectedRecord.verdict)}
                  <span className="wb-badge wb-badge-brand">
                    {getModeLabel(selectedRecord.mode).label}
                  </span>
                </div>
                <p className="wb-meta wb-num mt-1">
                  创建: {new Date(selectedRecord.createdAt).toLocaleString('zh-CN')} ·
                  更新: {new Date(selectedRecord.updatedAt).toLocaleString('zh-CN')}
                  {selectedRecord.deletedAt
                    ? ` · 已软删除 (${selectedRecord.deletedBy || '未署名'})`
                    : ''}
                </p>
              </div>

              <div className="flex items-center gap-1.5 flex-wrap">
                <button
                  type="button"
                  onClick={() => void downloadRecordsExport([selectedRecord.id], 'zip')}
                  className="wb-btn-secondary"
                  title="下载带局部截图与明细表的 ZIP 归档包"
                >
                  <Download className="w-3.5 h-3.5" />
                  <span>图文 ZIP</span>
                </button>
                <button
                  type="button"
                  onClick={() => void downloadRecordsExport([selectedRecord.id], 'html')}
                  className="wb-btn-ghost"
                  title="下载可离线浏览的带图 HTML 报告"
                >
                  <span>HTML 报告</span>
                </button>
                <button
                  type="button"
                  onClick={() => exportRecordMarkdown(selectedRecord)}
                  className="wb-btn-ghost"
                >
                  <span>MD</span>
                </button>
                {selectedRecord.deletedAt && onRestoreRecord ? (
                  <button
                    type="button"
                    disabled={restoringId === selectedRecord.id}
                    onClick={() => void handleRestore(selectedRecord.id)}
                    className="wb-btn-primary"
                  >
                    <RotateCcw className="w-3.5 h-3.5" />
                    <span>{restoringId === selectedRecord.id ? '恢复中…' : '恢复记录'}</span>
                  </button>
                ) : (
                  <>
                    <button
                      type="button"
                      onClick={() => startEditing(selectedRecord)}
                      className="wb-btn-secondary"
                    >
                      <Edit3 className="w-3.5 h-3.5" />
                      <span>更新结论</span>
                    </button>
                    <button
                      type="button"
                      disabled={deletingId === selectedRecord.id}
                      onClick={() => handleDelete(selectedRecord.id)}
                      className="wb-btn-danger"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                      <span>删除</span>
                    </button>
                  </>
                )}
                <button
                  type="button"
                  onClick={closeDetail}
                  className="wb-btn-ghost"
                  aria-label="关闭详情"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </div>

            {selectedRecord.verifyEngine === 'local_ocr_preview' && (
              <div
                role="alert"
                className="mx-5 sm:mx-6 mt-4 flex items-start gap-2 rounded-[3px] border border-warning-line bg-warning-soft px-3.5 py-2.5 text-[13px] font-medium text-warning"
              >
                <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                <span>
                  <strong>仅本地 OCR 预览，不作为双版本一致结论</strong>
                  ：该记录包含纯图片页在浏览器内执行的 Tesseract 本地 OCR 结果，请结合人工核验或配置 AI 基座平台复核后再作上线裁定。
                </span>
              </div>
            )}

            <div className="p-6 sm:p-7 space-y-6 overflow-y-auto">
              {editingId === selectedRecord.id && (
                <div className="wb-glass-well p-4 space-y-3">
                  <div className="wb-subtitle">编辑审核结论与备注</div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    <select
                      value={editVerdict}
                      onChange={(e) =>
                        setEditVerdict(e.target.value as VerificationVerdict)
                      }
                      className="wb-input"
                    >
                      <option value="PASS">PASS (校验通过)</option>
                      <option value="FAIL">FAIL (存在差异)</option>
                      <option value="PENDING_RETEST">
                        PENDING_RETEST (待复测)
                      </option>
                    </select>
                    <input
                      type="text"
                      value={editReviewer}
                      onChange={(e) => setEditReviewer(e.target.value)}
                      placeholder="审核人"
                      className="wb-input"
                    />
                  </div>
                  <textarea
                    rows={2}
                    value={editNotes}
                    onChange={(e) => setEditNotes(e.target.value)}
                    className="wb-input w-full"
                    placeholder="审核备注..."
                  />
                  <div className="flex justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => setEditingId(null)}
                      className="wb-btn-secondary"
                    >
                      取消
                    </button>
                    <button
                      type="button"
                      onClick={() => handleSaveEdit(selectedRecord.id)}
                      className="wb-btn-primary"
                    >
                      保存更新
                    </button>
                  </div>
                </div>
              )}

              <div className="wb-glass-well grid grid-cols-1 sm:grid-cols-2 gap-3 p-4 wb-meta">
                <div>
                  <span className="text-ink-600">审核人员: </span>
                  <span className="text-ink-900">{selectedRecord.reviewer}</span>
                </div>
                <div>
                  <span className="text-ink-600">数据来源: </span>
                  <span className="text-ink-900">{selectedRecord.source === 'BATCH_S3' ? '批量青云对象存储' : '手工上传'}</span>
                </div>
                <div>
                  <span className="text-ink-600">基准文档: </span>
                  <span className="wb-data text-ink-900 break-all">
                    {selectedRecord.oldPdfFileName
                      ? `${selectedRecord.oldPdfFileName} (${selectedRecord.oldPdfPageCount}P)`
                      : '未上传'}
                  </span>
                </div>
                <div>
                  <span className="text-ink-600">目标文档: </span>
                  <span className="wb-data text-ink-900 break-all">
                    {selectedRecord.newPdfFileName
                      ? `${selectedRecord.newPdfFileName} (${selectedRecord.newPdfPageCount}P)`
                      : '未上传'}
                  </span>
                </div>
                <div className="sm:col-span-2 flex items-center gap-1.5 flex-wrap">
                  <Cpu className="w-3.5 h-3.5 text-brand-600" />
                  <span className="text-ink-600">国产视觉大模型记录:</span>
                  {selectedRecord.visionModelsUsed.length > 0 ? (
                    selectedRecord.visionModelsUsed.map((m) => (
                      <span key={m} className="wb-badge wb-badge-brand wb-data">
                        {m}
                      </span>
                    ))
                  ) : (
                    <span>仅PDF矢量层全量解析（未触发图片OCR）</span>
                  )}
                </div>
                {selectedRecord.notes && (
                  <div className="sm:col-span-2 rounded-none bg-surface-0/36 backdrop-blur-sm border border-border-subtle p-2.5 text-ink-700">
                    <strong className="text-ink-900">备注说明：</strong>
                    {selectedRecord.notes}
                  </div>
                )}
              </div>

              {/* 多轮复测追踪与上一轮差异闭合对比 */}
              {roundDiffLoading ? (
                <div className="wb-glass-well px-3.5 py-2 text-[12px] text-ink-600 flex items-center gap-2">
                  <Loader2 className="w-3.5 h-3.5 animate-spin text-brand-600" />
                  <span>正在比对历史复测轮次变化…</span>
                </div>
              ) : (
                roundDiff &&
                roundDiff.historyRounds.length > 1 && (
                  <div className="wb-glass-well p-4 space-y-3" aria-label="多轮复测对比">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="wb-subtitle text-[14px]">
                        同文档多轮复测串联（共 {roundDiff.historyRounds.length} 轮）
                      </span>
                      <div className="flex flex-wrap items-center gap-1.5">
                        {roundDiff.historyRounds.map((hr) => (
                          <button
                            key={hr.id}
                            type="button"
                            onClick={() => setSelectedId(hr.id)}
                            className={
                              hr.id === selectedRecord.id
                                ? 'wb-chip wb-chip-active wb-num'
                                : 'wb-chip wb-num'
                            }
                          >
                            第 {hr.roundNo} 轮 ({hr.verdict})
                          </button>
                        ))}
                      </div>
                    </div>

                    {roundDiff.previousRoundNo != null && (
                      <div className="space-y-2 border-t border-border-subtle pt-2.5 text-[12px]">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="wb-meta">
                            相对第 <strong className="wb-num">{roundDiff.previousRoundNo}</strong> 轮演化：
                          </span>
                          <span className="wb-badge wb-badge-success wb-num">
                            已复测关闭 {roundDiff.fixed.length}
                          </span>
                          <span className="wb-badge wb-badge-danger wb-num">
                            仍未修复 {roundDiff.persisting.length}
                          </span>
                          <span className="wb-badge wb-badge-warning wb-num">
                            本轮新增 {roundDiff.new.length}
                          </span>
                          {roundDiff.exempted.length > 0 && (
                            <span className="wb-badge wb-num">
                              已豁免 {roundDiff.exempted.length}
                            </span>
                          )}
                        </div>
                        <div className="flex flex-wrap gap-1.5">
                          {roundDiff.fixed.map((d) => (
                            <span key={`fix-${d.signature}`} className="wb-badge wb-badge-success">
                              ✓ 已复测关闭：{d.label}
                            </span>
                          ))}
                          {roundDiff.persisting.map((d) => (
                            <span key={`per-${d.signature}`} className="wb-badge wb-badge-danger">
                              • 仍未修复：{d.label}
                            </span>
                          ))}
                          {roundDiff.new.map((d) => (
                            <span key={`new-${d.signature}`} className="wb-badge wb-badge-warning">
                              + 本轮新增：{d.label}
                            </span>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                )
              )}

              <div className="wb-glass-card overflow-hidden">
                <div className="px-4 py-3 border-b border-border-subtle flex items-center justify-between gap-2">
                  <span className="wb-subtitle">
                    核对快照字段明细 (<span className="wb-num">{selectedRecord.checksSnapshot.length}</span> 项)
                  </span>
                  <span className="wb-data text-ink-600">
                    页覆盖: {selectedRecord.stats.recognizedPages} /{' '}
                    {selectedRecord.stats.totalPages} 页
                  </span>
                </div>
                <div className="overflow-x-auto max-h-96">
                  <table className="wb-table w-full text-left">
                    <thead>
                      <tr>
                        <th>字段</th>
                        <th>旧 PDF</th>
                        <th>新 PDF</th>
                        <th>状态与操作</th>
                        <th>缺陷现场截图</th>
                      </tr>
                    </thead>
                    <tbody>
                      {selectedRecord.checksSnapshot.map((chk) => {
                        const badge = renderStatusLabel(
                          chk.status,
                          chk.oldPdfValue,
                          chk.newPdfValue
                        );
                        const isExempt = Boolean(chk.exempted);
                        const isDiff = !isExempt && chk.status !== 'MATCH';
                        const oldUrl = evidenceImageUrl(chk.evidenceOldPath);
                        const newUrl = evidenceImageUrl(chk.evidenceNewPath);
                        return (
                          <tr key={chk.fieldKey}>
                            <td className="font-medium text-ink-900">
                              {chk.fieldLabel}
                            </td>
                            <td className="wb-data text-ink-900 break-all max-w-[160px]">
                              {chk.oldPdfValue || '-'}
                            </td>
                            <td className={`wb-data break-all max-w-[160px] ${isDiff ? 'text-danger font-semibold' : 'text-ink-900'}`}>
                              {chk.newPdfValue || '-'}
                            </td>
                            <td>
                              <div className="flex flex-wrap items-center gap-1.5">
                                {isExempt ? (
                                  <span className="wb-badge" title={chk.exemptReason || ''}>
                                    已豁免 · {chk.exemptRuleName || '白名单'}
                                  </span>
                                ) : (
                                  <span
                                    className={`inline-block rounded px-1.5 py-0.5 text-[13px] font-medium ${badge.cls}`}
                                  >
                                    {badge.text}
                                  </span>
                                )}
                                {isDiff && onQuickExempt && (
                                  <QuickExemptControl
                                    draft={{
                                      name: `字段豁免 · ${chk.fieldLabel}`,
                                      ruleType: 'field',
                                      templatePrefix: selectedRecord.productName || '',
                                      fieldKey: chk.fieldKey,
                                      reason: `忽略字段 ${chk.fieldLabel} (${chk.fieldKey}) 差异`,
                                    }}
                                    onSubmit={handleQuickExemptWithRefresh}
                                    compact
                                  />
                                )}
                              </div>
                            </td>
                            <td>
                              {oldUrl || newUrl ? (
                                <div className="flex items-center gap-1.5">
                                  {oldUrl && (
                                    <button
                                      type="button"
                                      onClick={() =>
                                        setLightboxImage({
                                          src: oldUrl,
                                          title: `${selectedRecord.policyNo} · ${chk.fieldLabel}（旧版现场）`,
                                        })
                                      }
                                      className="rounded border border-border-strong overflow-hidden hover:ring-2 hover:ring-brand-600"
                                      title="点击放大查看旧版截图"
                                    >
                                      <img
                                        src={oldUrl}
                                        alt={`${chk.fieldLabel}旧版局部`}
                                        className="h-10 w-16 object-cover"
                                      />
                                    </button>
                                  )}
                                  {newUrl && (
                                    <button
                                      type="button"
                                      onClick={() =>
                                        setLightboxImage({
                                          src: newUrl,
                                          title: `${selectedRecord.policyNo} · ${chk.fieldLabel}（新版现场）`,
                                        })
                                      }
                                      className="rounded border border-danger-line overflow-hidden hover:ring-2 hover:ring-brand-600"
                                      title="点击放大查看新版截图"
                                    >
                                      <img
                                        src={newUrl}
                                        alt={`${chk.fieldLabel}新版局部`}
                                        className="h-10 w-16 object-cover"
                                      />
                                    </button>
                                  )}
                                </div>
                              ) : (
                                <span className="wb-meta">—</span>
                              )}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>

              {(selectedRecord.compareDiffsSnapshot?.length ?? 0) > 0 && (() => {
                const allEngineDiffs = selectedRecord.compareDiffsSnapshot || [];
                const activeDiffs = allEngineDiffs.filter((d) => !d.exempted);
                const exemptDiffs = allEngineDiffs.filter((d) => Boolean(d.exempted));
                return (
                  <div className="space-y-2.5">
                    <div className="wb-glass-card overflow-hidden">
                      <div className="px-4 py-3 border-b border-border-subtle flex items-center justify-between gap-2">
                        <span className="wb-subtitle flex items-center gap-1.5">
                          <ImageIcon className="w-4 h-4 text-brand-600" />
                          <span>
                            引擎缺陷与固化局部截图（有效 <span className="wb-num">{activeDiffs.length}</span> 项）
                          </span>
                        </span>
                        <span className="wb-meta">缺陷截图长期留存</span>
                      </div>
                      {activeDiffs.length === 0 ? (
                        <div className="p-4 wb-meta">有效引擎差异已全部通过白名单豁免或清零。</div>
                      ) : (
                        <div className="divide-y divide-border-subtle">
                          {activeDiffs.map((ed) => {
                            const oldUrl = evidenceImageUrl(ed.evidenceOldPath);
                            const newUrl = evidenceImageUrl(ed.evidenceNewPath);
                            const box = ed.newBBox || ed.oldBBox;
                            const page = ed.newPage ?? ed.oldPage ?? 1;
                            return (
                              <div key={ed.id} className="p-4 space-y-2.5 text-[13px]">
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                  <div className="flex items-center gap-2 flex-wrap">
                                    <span className="wb-badge wb-badge-danger">{ed.diffType}</span>
                                    <span className="wb-data text-ink-900">
                                      {ed.fieldLabel || `旧P.${ed.oldPage ?? '-'} / 新P.${ed.newPage ?? '-'}`}
                                    </span>
                                  </div>
                                  {onQuickExempt && (
                                    <QuickExemptControl
                                      draft={
                                        box
                                          ? {
                                              name: `P.${page} 区域豁免`,
                                              ruleType: 'region',
                                              templatePrefix: selectedRecord.productName || '',
                                              page,
                                              x1: Number(Math.max(0, box.x / 100).toFixed(4)),
                                              y1: Number(Math.max(0, box.y / 100).toFixed(4)),
                                              x2: Number(Math.min(1, (box.x + Math.max(box.w, 1)) / 100).toFixed(4)),
                                              y2: Number(Math.min(1, (box.y + Math.max(box.h, 1)) / 100).toFixed(4)),
                                              tolerance: 1,
                                              reason: `台账详情快捷豁免 (${ed.diffType})`,
                                            }
                                          : {
                                              name: `字段/文本豁免`,
                                              ruleType: 'field',
                                              templatePrefix: selectedRecord.productName || '',
                                              fieldKey: (ed.oldText || ed.newText || ed.diffType).slice(0, 60),
                                              reason: `台账详情快捷豁免`,
                                            }
                                      }
                                      onSubmit={handleQuickExemptWithRefresh}
                                      compact
                                    />
                                  )}
                                </div>
                                {(ed.oldText || ed.newText) && (
                                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-[13px]">
                                    <div className="wb-glass-well px-3.5 py-2.5 break-all">
                                      <span className="wb-meta text-[12.5px] block mb-0.5">旧版内容</span>
                                      <span className="wb-data">{ed.oldText || '—'}</span>
                                    </div>
                                    <div className="rounded-none border border-danger-line bg-danger-soft/80 px-3.5 py-2.5 break-all text-danger">
                                      <span className="text-[12.5px] block mb-0.5">新版内容</span>
                                      <span className="wb-data">{ed.newText || '—'}</span>
                                    </div>
                                  </div>
                                )}
                                {(oldUrl || newUrl) && (
                                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                                    <div className="space-y-1">
                                      <span className="wb-meta block">旧版局部对比截图 (P.{ed.oldPage ?? '-'})</span>
                                      {oldUrl ? (
                                        <button
                                          type="button"
                                          onClick={() =>
                                            setLightboxImage({
                                              src: oldUrl,
                                              title: `${selectedRecord.policyNo} · 旧版局部截图 (P.${ed.oldPage ?? '-'})`,
                                            })
                                          }
                                          className="block w-full rounded-none border border-border-strong overflow-hidden hover:ring-2 hover:ring-brand-600 bg-surface-0"
                                        >
                                          <img src={oldUrl} alt="旧版局部缺陷截图" className="w-full max-h-44 object-contain" />
                                        </button>
                                      ) : (
                                        <div className="wb-glass-well px-3 py-4 text-center wb-meta">无旧版局部截图</div>
                                      )}
                                    </div>
                                    <div className="space-y-1">
                                      <span className="wb-meta block">新版局部对比截图 (P.{ed.newPage ?? '-'})</span>
                                      {newUrl ? (
                                        <button
                                          type="button"
                                          onClick={() =>
                                            setLightboxImage({
                                              src: newUrl,
                                              title: `${selectedRecord.policyNo} · 新版局部截图 (P.${ed.newPage ?? '-'})`,
                                            })
                                          }
                                          className="block w-full rounded-none border border-danger-line overflow-hidden hover:ring-2 hover:ring-brand-600 bg-surface-0"
                                        >
                                          <img src={newUrl} alt="新版局部缺陷截图" className="w-full max-h-44 object-contain" />
                                        </button>
                                      ) : (
                                        <div className="wb-glass-well px-3 py-4 text-center wb-meta">无新版局部截图</div>
                                      )}
                                    </div>
                                  </div>
                                )}
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </div>

                    {exemptDiffs.length > 0 && (
                      <div className="wb-glass-well overflow-hidden">
                        <button
                          type="button"
                          onClick={() => setShowExemptedDetail((s) => !s)}
                          className="w-full px-4 py-2.5 flex items-center justify-between text-[13px] text-ink-700"
                        >
                          <span>已豁免差异（{exemptDiffs.length} 项，不计入阻断裁定）</span>
                          <span className="wb-meta text-brand-700">
                            {showExemptedDetail ? '收起' : '展开审计'}
                          </span>
                        </button>
                        {showExemptedDetail && (
                          <div className="border-t border-border-subtle divide-y divide-border-subtle p-3 space-y-2 text-[12px]">
                            {exemptDiffs.map((ed) => (
                              <div key={ed.id} className="pt-2 first:pt-0">
                                <span className="wb-badge mr-2">已豁免 · {ed.exemptRuleName || '白名单'}</span>
                                <span className="wb-meta">{ed.exemptReason}</span>
                                <div className="wb-data text-ink-600 mt-0.5">
                                  旧：{ed.oldText || '—'} ｜ 新：{ed.newText || '—'}
                                </div>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                );
              })()}
            </div>

            <div className="px-6 sm:px-7 py-3.5 border-t border-border-strong/75 flex flex-wrap items-center justify-between gap-3 bg-surface-0/22">
              <span className="wb-meta wb-num text-[12.5px]">
                记录 ID：{selectedRecord.id} · 可导出带内嵌截图的离线 HTML 报告归档
              </span>
              <CtaArrowButton
                label="导出离线报告"
                onClick={() => void downloadRecordsExport([selectedRecord.id], 'html')}
              />
            </div>
          </div>
        </div>,
          document.body
        )}

      {lightboxImage &&
        typeof document !== 'undefined' &&
        createPortal(
          <div
            className="fixed inset-0 z-[60] wb-glass-backdrop flex items-center justify-center p-4"
            role="dialog"
            aria-modal="true"
            aria-label="局部截图放大预览"
            onClick={() => setLightboxImage(null)}
          >
            <div
              className="wb-glass-modal max-w-3xl w-full p-4 space-y-3"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="wb-subtitle text-[15px]">{lightboxImage.title}</span>
                <button
                  type="button"
                  onClick={() => setLightboxImage(null)}
                  className="wb-btn-ghost"
                  aria-label="关闭预览"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
              <div className="rounded-none border border-border-subtle bg-surface-0 p-2 max-h-[75vh] overflow-auto">
                <img
                  src={lightboxImage.src}
                  alt={lightboxImage.title}
                  className="w-full h-auto object-contain mx-auto"
                />
              </div>
            </div>
          </div>,
          document.body
        )}
    </div>
  );
};

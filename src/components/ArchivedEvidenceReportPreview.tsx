import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  BarChart3,
  CheckCircle2,
  Clock,
  Download,
  ExternalLink,
  FileArchive,
  FileCode2,
  FileText,
  Loader2,
  RefreshCw,
  Search,
  X,
  XCircle,
} from 'lucide-react';
import { VerificationRecord } from '../types/contract';
import { downloadRecordsExport, fetchRecordsExportHtml } from '../utils/api';
import { BatchLedgerReportsSection } from './BatchLedgerReportsSection';
import { GlassRadioGroup } from './GlassRadioGroup';

export interface ArchivedEvidenceReportPreviewProps {
  records: VerificationRecord[];
  selectedRecordIds: string[];
  onBack?: () => void;
  backLabel?: string;
  onGoToBatchJobs?: () => void;
  onGoToAnalytics?: () => void;
}

type ReportCenterMode = 'batch' | 'records';
type VerdictFilter = 'ALL' | 'FAIL' | 'PASS' | 'PENDING_RETEST';

const VERDICT_LABEL: Record<string, { label: string; cls: string }> = {
  PASS: { label: '一致通过', cls: 'wb-badge-success' },
  FAIL: { label: '存在差异', cls: 'wb-badge-danger' },
  PENDING_RETEST: { label: '待复测', cls: 'wb-badge-warning' },
};

export const ArchivedEvidenceReportPreview: React.FC<ArchivedEvidenceReportPreviewProps> = ({
  records,
  selectedRecordIds,
  onBack,
  backLabel = '返回验收台账',
  onGoToBatchJobs,
  onGoToAnalytics,
}) => {
  const [mode, setMode] = useState<ReportCenterMode>(() =>
    selectedRecordIds.length > 0 ? 'records' : 'batch'
  );
  const [activeIds, setActiveIds] = useState<string[]>(() => {
    if (selectedRecordIds.length > 0) return selectedRecordIds;
    return records.slice(0, 5).map((r) => r.id);
  });
  const [searchQuery, setSearchQuery] = useState('');
  const [verdictFilter, setVerdictFilter] = useState<VerdictFilter>('ALL');

  useEffect(() => {
    if (selectedRecordIds.length > 0) {
      setActiveIds(selectedRecordIds);
      setMode('records');
    } else if (activeIds.length === 0 && records.length > 0) {
      setActiveIds(records.slice(0, 5).map((r) => r.id));
    }
  }, [selectedRecordIds, records]);

  const validActiveIds = useMemo(() => {
    const known = new Set(records.map((r) => r.id));
    return activeIds.filter((id) => known.has(id));
  }, [activeIds, records]);

  const recordSummary = useMemo(() => {
    let passCount = 0;
    let failCount = 0;
    let pendingCount = 0;
    for (const r of records) {
      if (r.verdict === 'PASS') passCount += 1;
      else if (r.verdict === 'FAIL') failCount += 1;
      else pendingCount += 1;
    }
    return { total: records.length, passCount, failCount, pendingCount };
  }, [records]);

  const filteredRecords = useMemo(() => {
    const needle = searchQuery.trim().toLowerCase();
    return records.filter((rec) => {
      if (verdictFilter !== 'ALL' && rec.verdict !== verdictFilter) return false;
      if (!needle) return true;
      const hay = [
        rec.id,
        rec.policyNo,
        rec.documentKey,
        rec.productName,
        rec.applicantName,
        rec.oldPdfFileName,
        rec.newPdfFileName,
        rec.reviewer,
      ]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();
      return hay.includes(needle);
    });
  }, [records, searchQuery, verdictFilter]);

  const [htmlContent, setHtmlContent] = useState<string>('');
  const [loading, setLoading] = useState<boolean>(false);
  const [exportingFormat, setExportingFormat] = useState<'html' | 'zip' | 'markdown' | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadHtmlPreview = useCallback(async (ids: string[]) => {
    if (!ids.length) {
      setHtmlContent('');
      setError(null);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const html = await fetchRecordsExportHtml(ids);
      setHtmlContent(html);
    } catch (err) {
      setHtmlContent('');
      setError(err instanceof Error ? err.message : '加载 HTML 报告预览失败');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (mode !== 'records') return;
    void loadHtmlPreview(validActiveIds);
  }, [mode, validActiveIds, loadHtmlPreview]);

  const toggleRecordId = (id: string) => {
    setActiveIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
    );
  };

  const handleSelectFiltered = () => {
    const ids = filteredRecords.slice(0, 20).map((r) => r.id);
    setActiveIds(ids);
  };

  const handleSelectDiffsOnly = () => {
    const diffIds = records
      .filter((r) => r.verdict === 'FAIL')
      .slice(0, 20)
      .map((r) => r.id);
    setVerdictFilter('FAIL');
    setActiveIds(diffIds);
  };

  const handleClearSelection = () => {
    setActiveIds([]);
  };

  const handleExport = async (format: 'html' | 'zip' | 'markdown') => {
    if (!validActiveIds.length || exportingFormat) return;
    setExportingFormat(format);
    setError(null);
    try {
      await downloadRecordsExport(validActiveIds, format);
    } catch (err) {
      setError(err instanceof Error ? err.message : '导出报告失败');
    } finally {
      setExportingFormat(null);
    }
  };

  const handleOpenNewTab = () => {
    if (!htmlContent) return;
    const blob = new Blob([htmlContent], { type: 'text/html;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    window.open(url, '_blank', 'noopener,noreferrer');
    window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
  };

  return (
    <div className="space-y-6">
      <header className="space-y-4 pt-1">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="space-y-1.5 min-w-0">
            <h2 className="wb-title">报告中心</h2>
            <p className="wb-body text-ink-600">
              统一交付按批次生成的验收台账报告，以及多份单案归档记录的在线 HTML 报告预览与图文 ZIP 证据包导出。
            </p>
          </div>
          <div className="flex items-center gap-2.5 flex-wrap shrink-0">
            {onGoToAnalytics && (
              <button type="button" onClick={onGoToAnalytics} className="wb-btn-secondary">
                <BarChart3 className="w-4 h-4" />
                <span>质量分析</span>
              </button>
            )}
            {onBack && (
              <button type="button" onClick={onBack} className="wb-btn-secondary">
                <ArrowLeft className="w-4 h-4" />
                <span>{backLabel}</span>
              </button>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3">
          <GlassRadioGroup
            ariaLabel="报告中心视图切换"
            value={mode}
            onChange={(val) => setMode(val as ReportCenterMode)}
            options={[
              { value: 'batch', label: '批次验收报告' },
              {
                value: 'records',
                label: `单案归档证据报告${validActiveIds.length > 0 ? ` (${validActiveIds.length})` : ''}`,
              },
            ]}
          />
          <div className="flex items-center gap-3 wb-meta wb-num text-[12.5px]">
            <span>已归档 {recordSummary.total} 份</span>
            <span className="text-ink-300">·</span>
            <span className="text-success">通过 {recordSummary.passCount}</span>
            <span className="text-ink-300">·</span>
            <span className={recordSummary.failCount > 0 ? 'text-danger font-medium' : ''}>
              差异 {recordSummary.failCount}
            </span>
          </div>
        </div>
      </header>

      {mode === 'batch' ? (
        <BatchLedgerReportsSection onGoToBatchJobs={onGoToBatchJobs} />
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
          {/* Left selector panel */}
          <aside className="lg:col-span-4 glass-panel rounded-none p-4 space-y-3.5">
            <div className="flex items-center justify-between gap-2">
              <div className="text-[14px] font-semibold text-ink-900">
                归档记录选择
                <span className="wb-num text-[12.5px] font-normal text-ink-500 ml-1.5">
                  ({validActiveIds.length} / {records.length})
                </span>
              </div>
              <div className="flex items-center gap-2 text-[12px]">
                <button
                  type="button"
                  onClick={handleSelectFiltered}
                  disabled={filteredRecords.length === 0}
                  className="text-brand-700 hover:underline disabled:opacity-40"
                >
                  选当前前 20
                </button>
                <span className="text-ink-300">|</span>
                <button
                  type="button"
                  onClick={handleSelectDiffsOnly}
                  disabled={recordSummary.failCount === 0}
                  className="text-danger hover:underline disabled:opacity-40"
                >
                  仅选差异
                </button>
                <span className="text-ink-300">|</span>
                <button
                  type="button"
                  onClick={handleClearSelection}
                  disabled={validActiveIds.length === 0}
                  className="text-ink-500 hover:underline disabled:opacity-40"
                >
                  清空
                </button>
              </div>
            </div>

            {/* Search & verdict filter controls */}
            <div className="space-y-2.5">
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-ink-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="检索文档标识、险种或文件名..."
                  aria-label="检索归档记录"
                  className="wb-input h-9 w-full pl-8 pr-8 text-[13px]"
                />
                {searchQuery && (
                  <button
                    type="button"
                    onClick={() => setSearchQuery('')}
                    aria-label="清空检索"
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 text-ink-400 hover:text-ink-700"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="按结论筛选记录">
                {(
                  [
                    { value: 'ALL', label: `全部 (${recordSummary.total})` },
                    { value: 'FAIL', label: `差异 (${recordSummary.failCount})`, icon: XCircle },
                    { value: 'PASS', label: `通过 (${recordSummary.passCount})`, icon: CheckCircle2 },
                    { value: 'PENDING_RETEST', label: `待复测 (${recordSummary.pendingCount})`, icon: Clock },
                  ] as const
                ).map((item) => {
                  const active = verdictFilter === item.value;
                  return (
                    <button
                      key={item.value}
                      type="button"
                      onClick={() => setVerdictFilter(item.value)}
                      className={`wb-chip h-7 px-2.5 text-[12px] wb-num ${
                        active ? 'wb-chip-active' : ''
                      }`}
                    >
                      {item.label}
                    </button>
                  );
                })}
              </div>
            </div>

            {records.length === 0 ? (
              <div className="py-10 text-center text-[13px] text-ink-500 border border-border-subtle bg-surface-0/40">
                暂无已归档的验证记录，请先在比对工作台保存核验结果。
              </div>
            ) : filteredRecords.length === 0 ? (
              <div className="py-10 text-center text-[13px] text-ink-500 border border-border-subtle bg-surface-0/40 space-y-2">
                <div>当前筛选条件下暂无匹配记录</div>
                <button
                  type="button"
                  onClick={() => {
                    setSearchQuery('');
                    setVerdictFilter('ALL');
                  }}
                  className="wb-btn-ghost h-7 px-2.5 text-[12px] text-brand-700"
                >
                  重置筛选条件
                </button>
              </div>
            ) : (
              <div className="max-h-[540px] overflow-y-auto divide-y divide-border-subtle border border-border-strong/75 bg-surface-0/40">
                {filteredRecords.map((rec) => {
                  const checked = validActiveIds.includes(rec.id);
                  const meta = VERDICT_LABEL[rec.verdict] ?? { label: rec.verdict, cls: '' };
                  return (
                    <label
                      key={rec.id}
                      className={`flex items-start gap-2.5 p-2.5 cursor-pointer transition-colors ${
                        checked ? 'bg-brand-50/55' : 'hover:bg-surface-2/60'
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleRecordId(rec.id)}
                        className="mt-0.5 h-4 w-4 shrink-0 accent-[var(--color-brand-600)]"
                      />
                      <div className="min-w-0 flex-1 space-y-1">
                        <div className="flex items-center justify-between gap-2">
                          <span className="wb-data text-[12.5px] font-semibold text-ink-900 truncate">
                            {rec.documentKey || rec.policyNo || rec.id}
                          </span>
                          <span className={`wb-badge ${meta.cls} shrink-0`}>{meta.label}</span>
                        </div>
                        <div className="text-[12px] text-ink-600 truncate">
                          {rec.productName || rec.newPdfFileName || '未命名文档'}
                        </div>
                        <div className="flex items-center justify-between gap-2 text-[12px] text-ink-400 wb-num">
                          <span>
                            {rec.createdAt
                              ? new Date(rec.createdAt).toLocaleString('zh-CN', {
                                  month: '2-digit',
                                  day: '2-digit',
                                  hour: '2-digit',
                                  minute: '2-digit',
                                })
                              : '—'}
                          </span>
                          <span>
                            差异 {rec.stats?.diffCount ?? 0}
                          </span>
                        </div>
                      </div>
                    </label>
                  );
                })}
              </div>
            )}
          </aside>

          {/* Right HTML report preview */}
          <section className="lg:col-span-8 glass-panel rounded-none p-4 sm:p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2.5 border-b border-border-strong/75 pb-3.5">
              <div className="space-y-0.5">
                <div className="text-[14px] font-semibold text-ink-900">
                  单案归档证据 HTML 报告预览
                </div>
                <div className="text-[12px] text-ink-500 wb-num">
                  当前已选中 {validActiveIds.length} 份归档记录 · 支持离线 HTML / Markdown / 带图 ZIP 打包交付
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => void loadHtmlPreview(validActiveIds)}
                  disabled={loading || validActiveIds.length === 0}
                  className="wb-btn-secondary"
                >
                  {loading ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  ) : (
                    <RefreshCw className="w-3.5 h-3.5" />
                  )}
                  <span>刷新预览</span>
                </button>
                <button
                  type="button"
                  onClick={handleOpenNewTab}
                  disabled={!htmlContent}
                  className="wb-btn-secondary"
                >
                  <ExternalLink className="w-3.5 h-3.5" />
                  <span>新窗口打开</span>
                </button>
                <button
                  type="button"
                  onClick={() => void handleExport('html')}
                  disabled={validActiveIds.length === 0 || exportingFormat !== null}
                  className="wb-btn-secondary"
                >
                  {exportingFormat === 'html' ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  ) : (
                    <FileCode2 className="w-3.5 h-3.5" />
                  )}
                  <span>下载 HTML</span>
                </button>
                <button
                  type="button"
                  onClick={() => void handleExport('markdown')}
                  disabled={validActiveIds.length === 0 || exportingFormat !== null}
                  className="wb-btn-secondary"
                >
                  {exportingFormat === 'markdown' ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  ) : (
                    <FileText className="w-3.5 h-3.5" />
                  )}
                  <span>Markdown</span>
                </button>
                <button
                  type="button"
                  onClick={() => void handleExport('zip')}
                  disabled={validActiveIds.length === 0 || exportingFormat !== null}
                  className="wb-btn-primary"
                >
                  {exportingFormat === 'zip' ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  ) : (
                    <FileArchive className="w-3.5 h-3.5" />
                  )}
                  <span>导出 ZIP 证据包</span>
                </button>
              </div>
            </div>

            {error && (
              <div
                role="alert"
                className="flex items-start gap-2 border border-danger-line bg-danger-soft px-3.5 py-2.5 text-[12.5px] text-danger"
              >
                <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                <span>{error}</span>
              </div>
            )}

            {validActiveIds.length === 0 ? (
              <div className="py-16 text-center text-[13.5px] text-ink-500 border border-dashed border-border-strong bg-surface-0/35">
                请在左侧勾选至少一条归档验证记录，即可在线预览并导出 HTML / ZIP / Markdown 证据报告。
              </div>
            ) : loading ? (
              <div className="py-20 flex flex-col items-center justify-center gap-3 text-[13.5px] text-ink-500 border border-border-subtle bg-surface-0/40">
                <Loader2 className="w-6 h-6 animate-spin text-brand-600" />
                <span>正在从后端生成实时 HTML 报告预览…</span>
              </div>
            ) : htmlContent ? (
              <div className="border border-border-strong/75 bg-white overflow-hidden">
                <iframe
                  title="归档证据 HTML 报告预览"
                  sandbox="allow-same-origin"
                  srcDoc={htmlContent}
                  className="w-full h-[640px] border-0 bg-white"
                />
              </div>
            ) : (
              <div className="py-16 flex flex-col items-center justify-center gap-2 text-[13.5px] text-ink-500 border border-border-subtle bg-surface-0/40">
                <Download className="w-5 h-5 text-ink-400" />
                <span>点击「刷新预览」重新加载 HTML 报告内容。</span>
              </div>
            )}
          </section>
        </div>
      )}
    </div>
  );
};

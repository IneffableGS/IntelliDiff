import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  Download,
  ExternalLink,
  FileArchive,
  FileCode2,
  FileText,
  Loader2,
  RefreshCw,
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
}

type ReportCenterMode = 'batch' | 'records';

const VERDICT_LABEL: Record<string, { label: string; cls: string }> = {
  PASS: { label: '一致', cls: 'wb-badge-success' },
  FAIL: { label: '不一致', cls: 'wb-badge-danger' },
  PENDING_RETEST: { label: '待复测', cls: 'wb-badge-brand' },
};

export const ArchivedEvidenceReportPreview: React.FC<ArchivedEvidenceReportPreviewProps> = ({
  records,
  selectedRecordIds,
  onBack,
  backLabel = '返回验收台账',
  onGoToBatchJobs,
}) => {
  const [mode, setMode] = useState<ReportCenterMode>(() =>
    selectedRecordIds.length > 0 ? 'records' : 'batch'
  );
  const [activeIds, setActiveIds] = useState<string[]>(() => {
    if (selectedRecordIds.length > 0) return selectedRecordIds;
    return records.slice(0, 5).map((r) => r.id);
  });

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

  const handleSelectAllRecent = () => {
    setActiveIds(records.slice(0, 20).map((r) => r.id));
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
              集中查看按批次生成的验收台账 HTML 报告，以及多份单案归档核验记录的在线 HTML 报告预览与证据打包导出。
            </p>
          </div>
          <div className="flex items-center gap-2.5 flex-wrap shrink-0">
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
                label: `单案归档 HTML 报告${validActiveIds.length > 0 ? ` (${validActiveIds.length})` : ''}`,
              },
            ]}
          />
        </div>
      </header>

      {mode === 'batch' ? (
        <BatchLedgerReportsSection onGoToBatchJobs={onGoToBatchJobs} />
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
          {/* Left selector panel */}
          <aside className="lg:col-span-4 wb-glass-panel p-4 space-y-3">
            <div className="flex items-center justify-between gap-2">
              <div className="text-sm font-semibold text-ink-900">
                归档记录选择（已选 {validActiveIds.length} / {records.length}）
              </div>
              <div className="flex items-center gap-2 text-xs">
                <button
                  type="button"
                  onClick={handleSelectAllRecent}
                  disabled={records.length === 0}
                  className="text-brand-700 hover:underline disabled:opacity-40"
                >
                  选前 20 条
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

            {records.length === 0 ? (
              <div className="py-8 text-center text-sm text-ink-500">
                暂无已归档的验证记录，请先在比对工作台保存核验结果。
              </div>
            ) : (
              <div className="max-h-[560px] overflow-y-auto divide-y divide-ink-200/60 border border-ink-200/70 bg-white/60">
                {records.map((rec) => {
                  const checked = validActiveIds.includes(rec.id);
                  const meta = VERDICT_LABEL[rec.verdict] ?? { label: rec.verdict, cls: '' };
                  return (
                    <label
                      key={rec.id}
                      className={`flex items-start gap-2.5 p-2.5 cursor-pointer transition-colors ${
                        checked ? 'bg-brand-50/50' : 'hover:bg-ink-50/70'
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleRecordId(rec.id)}
                        className="mt-0.5 accent-[#D2042D]"
                      />
                      <div className="min-w-0 flex-1 space-y-0.5">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-mono font-semibold text-ink-900 truncate">
                            {rec.policyNo || rec.documentKey || rec.id}
                          </span>
                          <span className={`wb-badge ${meta.cls} shrink-0`}>{meta.label}</span>
                        </div>
                        <div className="text-xs text-ink-500 truncate">
                          {rec.productName || rec.newPdfFileName || '未命名文档'}
                        </div>
                        <div className="text-[11px] text-ink-400">
                          {rec.createdAt ? new Date(rec.createdAt).toLocaleString() : '—'}
                        </div>
                      </div>
                    </label>
                  );
                })}
              </div>
            )}
          </aside>

          {/* Right HTML report preview */}
          <section className="lg:col-span-8 wb-glass-panel p-4 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2.5 border-b border-ink-200/70 pb-3">
              <div className="text-sm font-semibold text-ink-900">
                后端权威 HTML 证据报告预览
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
              <div className="flex items-start gap-2 border border-red-200 bg-red-50/80 px-3 py-2.5 text-xs text-red-800">
                <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                <span>{error}</span>
              </div>
            )}

            {validActiveIds.length === 0 ? (
              <div className="py-16 text-center text-sm text-ink-500 border border-dashed border-ink-200 bg-white/50">
                请在左侧勾选至少一条归档验证记录，即可在线预览并导出 HTML / ZIP / Markdown 证据报告。
              </div>
            ) : loading ? (
              <div className="py-20 flex flex-col items-center justify-center gap-3 text-sm text-ink-500 border border-ink-200/70 bg-white/60">
                <Loader2 className="w-6 h-6 animate-spin text-brand-600" />
                <span>正在从后端生成实时 HTML 报告预览…</span>
              </div>
            ) : htmlContent ? (
              <div className="border border-ink-200/80 bg-white overflow-hidden">
                <iframe
                  title="归档证据 HTML 报告预览"
                  sandbox="allow-same-origin"
                  srcDoc={htmlContent}
                  className="w-full h-[640px] border-0 bg-white"
                />
              </div>
            ) : (
              <div className="py-16 flex flex-col items-center justify-center gap-2 text-sm text-ink-500 border border-ink-200/70 bg-white/50">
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

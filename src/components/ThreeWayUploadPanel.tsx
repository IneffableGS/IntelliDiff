import React, { useEffect, useState } from 'react';
import { UploadedPdfDoc } from '../types/contract';
import { DocumentTypeOption } from '../types/pdfCompare';
import { GlassRadioGroup } from './GlassRadioGroup';
import {
  Upload,
  AlertCircle,
  Trash2,
} from 'lucide-react';

export type PdfSlotProgress = {
  phase: 'uploading' | 'done' | 'failed';
  percent: number;
  message?: string;
};

interface ThreeWayUploadPanelProps {
  oldPdf: UploadedPdfDoc | null;
  newPdf: UploadedPdfDoc | null;
  parseError: string | null;
  oldProgress?: PdfSlotProgress | null;
  newProgress?: PdfSlotProgress | null;
  onUploadOldPdf: (file: File) => void;
  onUploadNewPdf: (file: File) => void;
  onRetryOldPdf?: () => void;
  onRetryNewPdf?: () => void;
  onClearOldPdf: () => void;
  onClearNewPdf: () => void;
  onResetWorkspace: () => void;
  documentType?: DocumentTypeOption;
  onChangeDocumentType?: (next: DocumentTypeOption) => void;
  llmEnabled?: boolean;
  onToggleLlmEnabled?: (next: boolean) => void;
  forceExpanded?: boolean;
  activeEngineLabel?: string;
}

function UploadProgress({
  progress,
  onRetry,
}: {
  progress: PdfSlotProgress;
  onRetry?: () => void;
}) {
  const label =
    progress.phase === 'done'
      ? '上传完成'
      : progress.phase === 'failed'
        ? '上传失败'
        : '正在上传';
  const percent = Math.max(0, Math.min(100, Math.round(progress.percent)));

  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between gap-3">
        <span className="wb-meta">{label}</span>
        <span className="wb-num text-[12px] font-medium text-ink-900">{percent}%</span>
      </div>
      <div
        className="wb-upload-track h-2 overflow-hidden rounded-none"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
        aria-label={label}
      >
        <span
          className="wb-upload-fill block h-full rounded-none transition-[width] duration-200"
          style={{ width: `${percent}%` }}
        />
      </div>
      {progress.phase === 'failed' && (
        <div className="flex items-center justify-between gap-2">
          <span className="wb-meta text-danger">{progress.message || '上传失败，请重试'}</span>
          {onRetry && (
            <button type="button" onClick={onRetry} className="wb-btn-ghost">
              重试
            </button>
          )}
        </div>
      )}
    </div>
  );
}

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export const ThreeWayUploadPanel: React.FC<ThreeWayUploadPanelProps> = ({
  oldPdf,
  newPdf,
  parseError,
  oldProgress,
  newProgress,
  onUploadOldPdf,
  onUploadNewPdf,
  onRetryOldPdf,
  onRetryNewPdf,
  onClearOldPdf,
  onClearNewPdf,
  onResetWorkspace,
  documentType = 'auto',
  onChangeDocumentType,
  llmEnabled = true,
  onToggleLlmEnabled,
  forceExpanded = false,
  activeEngineLabel = 'pdf_v31 · engine-v3.1-recovery-rc1',
}) => {
  const [expanded, setExpanded] = useState(true);
  const [dragTarget, setDragTarget] = useState<'old' | 'new' | null>(null);

  const isDualReady = Boolean(oldPdf && newPdf);
  const hasAnyCustomPdf = Boolean(oldPdf || newPdf);
  const pageDelta = isDualReady && oldPdf && newPdf ? newPdf.pageCount - oldPdf.pageCount : 0;

  useEffect(() => {
    setExpanded(forceExpanded || !isDualReady);
  }, [forceExpanded, isDualReady, oldPdf?.fileName, oldPdf?.pageCount, newPdf?.fileName, newPdf?.pageCount]);

  const handleDrop = (
    e: React.DragEvent<HTMLLabelElement>,
    target: 'old' | 'new'
  ) => {
    e.preventDefault();
    setDragTarget(null);
    const file = e.dataTransfer.files?.[0];
    if (!file) return;
    if (target === 'old') onUploadOldPdf(file);
    else onUploadNewPdf(file);
  };

  return (
    <section aria-label="数据源上传">
      <div className="glass-panel">
        {!expanded && isDualReady && oldPdf && newPdf ? (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 sm:px-5 py-3">
            <p className="min-w-0 flex-1 truncate wb-data text-ink-900" title={oldPdf.fileName}>
              <span className="wb-meta mr-2">基准文档</span>
              {oldPdf.fileName} · {oldPdf.pageCount} 页 · {formatFileSize(oldPdf.fileSize)}
            </p>
            {pageDelta !== 0 && (
              <span className="wb-badge wb-badge-warning shrink-0">
                {oldPdf.pageCount} 页 vs {newPdf.pageCount} 页 · 页数差 {pageDelta > 0 ? `+${pageDelta}` : pageDelta}
              </span>
            )}
            <p className="min-w-0 flex-1 truncate wb-data text-ink-900" title={newPdf.fileName}>
              <span className="wb-meta mr-2">目标文档</span>
              {newPdf.fileName} · {newPdf.pageCount} 页 · {formatFileSize(newPdf.fileSize)}
            </p>
            <div className="flex items-center gap-2 flex-wrap shrink-0">
              {onChangeDocumentType && (
                <GlassRadioGroup
                  ariaLabel="紧凑模式文档类型切换"
                  value={documentType}
                  onChange={onChangeDocumentType}
                  options={[
                    { value: 'auto', label: '自动识别' },
                    { value: 'generic_doc', label: '通用文档' },
                    { value: 'policy_contract', label: '电子保单' },
                    { value: 'product_manual', label: '产品说明书' },
                  ]}
                />
              )}
              {onToggleLlmEnabled && (
                <button
                  type="button"
                  role="switch"
                  aria-checked={llmEnabled}
                  onClick={() => onToggleLlmEnabled(!llmEnabled)}
                  className={`wb-switch ${llmEnabled ? 'is-on' : ''}`}
                  title="开启后由 Batch LLM 生成只读辅助分析，绝不改写确定性差异与裁定"
                >
                  <span className="wb-switch-knob" aria-hidden="true" />
                  <span>AI 辅助</span>
                </button>
              )}
              <button type="button" className="wb-btn-secondary" onClick={() => setExpanded(true)}>
                更换 / 展开上传区
              </button>
              <button type="button" className="wb-btn-secondary" onClick={onResetWorkspace}>
                清空
              </button>
            </div>
          </div>
        ) : (
        <div className="px-6 sm:px-8 py-5 flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="wb-subtitle">双版对比文件</h2>
              <span className="wb-badge wb-badge-brand">已启用：PDF</span>
              <span className="wb-mono text-[12px] text-ink-500">引擎 {activeEngineLabel}</span>
            </div>
            <p className="wb-meta text-ink-600">
              {isDualReady
                ? '两版 PDF 已就绪。可收起为文件条，或在此更换文件。'
                : hasAnyCustomPdf
                  ? '目前只有一侧 PDF，已进入单边预览态；上传另一侧 PDF 后即可开始双版本比对。'
                  : '请分别拖入或选择基准文档与目标文档（按文件内容签名严格校验 %PDF；TXT / Markdown / 结构化数据 / 图片 / 代码将在 Phase 2–3 分阶段接入）。'}
            </p>
          </div>

          <div className="flex items-center gap-2.5 flex-wrap">
            {onChangeDocumentType && (
              <GlassRadioGroup
                ariaLabel="文档类型选择"
                value={documentType}
                onChange={onChangeDocumentType}
                options={[
                  { value: 'auto', label: '自动识别' },
                  { value: 'generic_doc', label: '通用文档' },
                  { value: 'policy_contract', label: '电子保单' },
                  { value: 'product_manual', label: '产品说明书' },
                ]}
              />
            )}
            {onToggleLlmEnabled && (
              <button
                type="button"
                role="switch"
                aria-checked={llmEnabled}
                onClick={() => onToggleLlmEnabled(!llmEnabled)}
                className={`wb-switch ${llmEnabled ? 'is-on' : ''}`}
                title="开启后由 Batch LLM 生成只读辅助分析，绝不改写确定性差异与裁定"
              >
                <span className="wb-switch-knob" aria-hidden="true" />
                <span>AI 辅助</span>
              </button>
            )}
            {hasAnyCustomPdf && (
              <button type="button" onClick={onResetWorkspace} className="wb-btn-secondary">
                清空
              </button>
            )}
            {isDualReady && (
              <button type="button" onClick={() => setExpanded(false)} className="wb-btn-secondary">
                收起为文件条
              </button>
            )}
          </div>
        </div>
        )}

        {parseError && (
          <div
            role="alert"
            className="mx-6 sm:mx-8 mb-5 px-4 py-3 rounded-[3px] border border-danger-line bg-danger-soft/85 text-[14px] font-medium text-danger flex items-center gap-2.5"
          >
            <AlertCircle className="w-4 h-4 text-danger shrink-0" />
            <span>{parseError}</span>
          </div>
        )}

        {expanded && (
          <div className="grid grid-cols-1 md:grid-cols-2 border-t border-border-strong/75 max-md:divide-y md:divide-x divide-border-strong/75">
            <div className={`px-6 sm:px-8 py-6 flex flex-col justify-between gap-6 min-h-[188px] transition-colors ${dragTarget === 'old' ? 'bg-brand-50/48' : ''}`}>
              <div className="space-y-3">
                <div className="flex items-center justify-between gap-2.5">
                  <div className="min-w-0 wb-card-title text-ink-900 truncate">
                    基准文档
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    {oldPdf ? (
                      <>
                        <span className="wb-badge wb-badge-brand">已上传</span>
                        <button
                          type="button"
                          onClick={onClearOldPdf}
                          className="p-1.5 text-ink-400 hover:text-danger rounded-[3px] hover:bg-danger-soft transition-colors"
                          aria-label="移除基准文档"
                          title="移除基准文档"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </>
                    ) : (
                      <span className="wb-badge">待上传</span>
                    )}
                  </div>
                </div>
                {oldPdf ? (
                  <p
                    className="wb-data text-[13.5px] text-ink-700 truncate"
                    title={oldPdf.fileName}
                  >
                    {oldPdf.fileName} · {oldPdf.pageCount} 页 · {formatFileSize(oldPdf.fileSize)}
                  </p>
                ) : (
                  <p className="wb-meta">尚未上传，支持点击选择或直接拖拽 PDF 文件至此</p>
                )}
              </div>
              {oldProgress && <UploadProgress progress={oldProgress} onRetry={onRetryOldPdf} />}
              <label
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragTarget('old');
                }}
                onDragLeave={() => setDragTarget(null)}
                onDrop={(e) => handleDrop(e, 'old')}
                className={`glass-button wb-drop ${dragTarget === 'old' ? 'is-hot' : ''}`}
              >
                <Upload className="w-4 h-4 text-brand-600" />
                <span>{oldPdf ? '替换基准文档' : '上传基准文档 (.pdf)'}</span>
                <input
                  type="file"
                  accept=".pdf,application/pdf"
                  aria-label="上传基准文档"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) onUploadOldPdf(f);
                    e.target.value = '';
                  }}
                  className="absolute inset-0 z-10 h-full w-full cursor-pointer opacity-0"
                />
              </label>
            </div>

            <div className={`px-6 sm:px-8 py-6 flex flex-col justify-between gap-6 min-h-[188px] transition-colors ${dragTarget === 'new' ? 'bg-brand-50/48' : ''}`}>
              <div className="space-y-3">
                <div className="flex items-center justify-between gap-2.5">
                  <div className="min-w-0 wb-card-title text-ink-900 truncate">
                    目标文档
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    {newPdf ? (
                      <>
                        <span className="wb-badge wb-badge-brand">已上传</span>
                        <button
                          type="button"
                          onClick={onClearNewPdf}
                          className="p-1.5 text-ink-400 hover:text-danger rounded-[3px] hover:bg-danger-soft transition-colors"
                          aria-label="移除目标文档"
                          title="移除目标文档"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </>
                    ) : (
                      <span className="wb-badge">待上传</span>
                    )}
                  </div>
                </div>
                {newPdf ? (
                  <p
                    className="wb-data text-[13.5px] text-ink-700 truncate"
                    title={newPdf.fileName}
                  >
                    {newPdf.fileName} · {newPdf.pageCount} 页 · {formatFileSize(newPdf.fileSize)}
                  </p>
                ) : (
                  <p className="wb-meta">尚未上传，支持点击选择或直接拖拽 PDF 文件至此</p>
                )}
              </div>
              {newProgress && <UploadProgress progress={newProgress} onRetry={onRetryNewPdf} />}
              <label
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragTarget('new');
                }}
                onDragLeave={() => setDragTarget(null)}
                onDrop={(e) => handleDrop(e, 'new')}
                className={`glass-button wb-drop ${dragTarget === 'new' ? 'is-hot' : ''}`}
              >
                <Upload className="w-4 h-4 text-brand-600" />
                <span>{newPdf ? '替换目标文档' : '上传目标文档 (.pdf)'}</span>
                <input
                  type="file"
                  accept=".pdf,application/pdf"
                  aria-label="上传目标文档"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) onUploadNewPdf(f);
                    e.target.value = '';
                  }}
                  className="absolute inset-0 z-10 h-full w-full cursor-pointer opacity-0"
                />
              </label>
            </div>
          </div>
        )}
      </div>
    </section>
  );
};

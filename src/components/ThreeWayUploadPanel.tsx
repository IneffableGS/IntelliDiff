import React, { useEffect, useState } from 'react';
import { UploadedPdfDoc } from '../types/contract';
import {
  DocumentTypeOption,
  PdfDocumentProfileOption,
  PdfVerificationMode,
} from '../types/pdfCompare';
import { PdfWorkspaceMode } from '../utils/pdfWorkspaceHelpers';
import { GlassRadioGroup } from './GlassRadioGroup';
import {
  Upload,
  AlertCircle,
  Trash2,
  Lock,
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
  workspaceMode?: PdfWorkspaceMode;
  documentType?: DocumentTypeOption;
  onChangeDocumentType?: (next: DocumentTypeOption) => void;
  verificationMode?: PdfVerificationMode;
  onChangeVerificationMode?: (next: PdfVerificationMode) => void;
  documentProfile?: PdfDocumentProfileOption;
  onChangeDocumentProfile?: (next: PdfDocumentProfileOption) => void;
  llmEnabled?: boolean;
  onToggleLlmEnabled?: (next: boolean) => void;
  forceExpanded?: boolean;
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
        className="wb-upload-track h-2 overflow-hidden rounded-[2px]"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
        aria-label={label}
      >
        <span
          className="wb-upload-fill block h-full rounded-[2px] transition-[width] duration-200"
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
  workspaceMode = 'generic-pdf',
  documentType = 'auto',
  onChangeDocumentType,
  verificationMode = 'tolerant',
  onChangeVerificationMode,
  documentProfile = 'none',
  onChangeDocumentProfile,
  llmEnabled = true,
  onToggleLlmEnabled,
  forceExpanded = false,
}) => {
  const [expanded, setExpanded] = useState(true);
  const [dragTarget, setDragTarget] = useState<'old' | 'new' | null>(null);

  const isDualReady = Boolean(oldPdf && newPdf);
  const hasAnyCustomPdf = Boolean(oldPdf || newPdf);
  const pageDelta = isDualReady && oldPdf && newPdf ? newPdf.pageCount - oldPdf.pageCount : 0;

  const isGenericPdf = workspaceMode === 'generic-pdf';
  const isPolicyVerify = workspaceMode === 'policy-verify';
  const isManualVerify = workspaceMode === 'manual-verify';

  const panelTitle = isPolicyVerify
    ? '待核验电子保单文件'
    : isManualVerify
      ? '待核验产品说明书文件'
      : '双版 PDF 对比文件';

  const lockedStrategyLabel = isPolicyVerify
    ? '已锁定策略：电子保单（16 项核心字段 + 国密签章）'
    : isManualVerify
      ? '已锁定策略：产品说明书（10 项核心字段 + 跨页续表）'
      : null;

  const oldSlotLabel = isPolicyVerify
    ? '基准保单（旧版 / 生产基线）'
    : isManualVerify
      ? '基准说明书（旧版）'
      : '基准文档（旧版 PDF）';

  const newSlotLabel = isPolicyVerify
    ? '目标保单（新版 / 待终验）'
    : isManualVerify
      ? '目标说明书（新版）'
      : '目标文档（新版 PDF）';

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
    <section aria-label={isGenericPdf ? 'PDF 对比文件上传' : '业务核验文件上传'}>
      <div className="glass-panel">
        {!expanded && isDualReady && oldPdf && newPdf ? (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 sm:px-5 py-3">
            <p className="min-w-0 flex-1 truncate wb-data text-ink-900" title={oldPdf.fileName}>
              <span className="wb-meta mr-2">{isPolicyVerify ? '基准保单' : '基准文档'}</span>
              {oldPdf.fileName} · {oldPdf.pageCount} 页 · {formatFileSize(oldPdf.fileSize)}
            </p>
            {pageDelta !== 0 && (
              <span className="wb-badge wb-badge-warning shrink-0">
                {oldPdf.pageCount} 页 vs {newPdf.pageCount} 页 · 页数差 {pageDelta > 0 ? `+${pageDelta}` : pageDelta}
              </span>
            )}
            <p className="min-w-0 flex-1 truncate wb-data text-ink-900" title={newPdf.fileName}>
              <span className="wb-meta mr-2">{isPolicyVerify ? '目标保单' : '目标文档'}</span>
              {newPdf.fileName} · {newPdf.pageCount} 页 · {formatFileSize(newPdf.fileSize)}
            </p>
            <div className="flex items-center gap-2 flex-wrap shrink-0">
              {lockedStrategyLabel && (
                <span className="wb-badge wb-badge-brand inline-flex items-center gap-1">
                  <Lock className="w-3 h-3" />
                  <span>{isPolicyVerify ? '电子保单策略' : '产品说明书策略'}</span>
                </span>
              )}
              {onChangeVerificationMode && (
                <GlassRadioGroup
                  ariaLabel="紧凑模式核验策略切换"
                  value={verificationMode}
                  onChange={onChangeVerificationMode}
                  options={[
                    { value: 'tolerant', label: '容错兼容' },
                    { value: 'strict', label: '严格核验' },
                  ]}
                />
              )}
              {verificationMode === 'strict' && onChangeDocumentProfile && (
                <select
                  aria-label="严格核验文档规范"
                  value={documentProfile}
                  onChange={(e) => onChangeDocumentProfile(e.target.value as PdfDocumentProfileOption)}
                  className="wb-input h-8 px-2.5 text-[12px] text-ink-900"
                >
                  <option value="none">通用严格（无固定纸型）</option>
                  <option value="insurance_policy_b5_landscape">ISO B5 横版保单 (250×176mm)</option>
                  <option value="a4_portrait">ISO A4 竖版 (210×297mm)</option>
                  <option value="a4_landscape">ISO A4 横版 (297×210mm)</option>
                  <option value="product_manual">产品说明书规范</option>
                  <option value="policy_endorsement">保险批单规范</option>
                </select>
              )}
              {!isGenericPdf && !lockedStrategyLabel && onChangeDocumentType && (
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
              {!isGenericPdf && onToggleLlmEnabled && (
                <button
                  type="button"
                  role="switch"
                  aria-checked={llmEnabled}
                  onClick={() => onToggleLlmEnabled(!llmEnabled)}
                  className={`wb-switch ${llmEnabled ? 'is-on' : ''}`}
                  title="默认开启：业务核验调用 AI 基座进行只读终验兜底，完成后侧边栏展示全部差异结果"
                >
                  <span className="wb-switch-knob" aria-hidden="true" />
                  <span>AI 只读终验</span>
                </button>
              )}
              <button type="button" className="wb-btn-secondary" onClick={() => setExpanded(true)}>
                更换文件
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
              <h2 className="wb-subtitle">{panelTitle}</h2>
              {isGenericPdf ? (
                <span className="wb-badge wb-badge-brand">通用 PDF 引擎 · 文本 / 表格 / 视觉图层</span>
              ) : lockedStrategyLabel ? (
                <span className="wb-badge wb-badge-brand inline-flex items-center gap-1">
                  <Lock className="w-3 h-3" />
                  <span>{lockedStrategyLabel}</span>
                </span>
              ) : (
                <span className="wb-badge wb-badge-brand">已启用：PDF</span>
              )}
            </div>
          </div>

          <div className="flex items-center gap-2.5 flex-wrap">
            {onChangeVerificationMode && (
              <GlassRadioGroup
                ariaLabel="核验模式选择"
                value={verificationMode}
                onChange={onChangeVerificationMode}
                options={[
                  { value: 'tolerant', label: '容错兼容' },
                  { value: 'strict', label: '严格核验' },
                ]}
              />
            )}
            {verificationMode === 'strict' && onChangeDocumentProfile && (
              <select
                aria-label="严格模式文档规范选择"
                value={documentProfile}
                onChange={(e) => onChangeDocumentProfile(e.target.value as PdfDocumentProfileOption)}
                className="wb-input h-9 px-3 text-[12.5px] text-ink-900"
              >
                <option value="none">通用严格（无固定纸型）</option>
                <option value="insurance_policy_b5_landscape">ISO B5 横版保单 (250×176mm)</option>
                <option value="a4_portrait">ISO A4 竖版 (210×297mm)</option>
                <option value="a4_landscape">ISO A4 横版 (297×210mm)</option>
                <option value="product_manual">产品说明书规范</option>
                <option value="policy_endorsement">保险批单规范</option>
              </select>
            )}
            {!isGenericPdf && !lockedStrategyLabel && onChangeDocumentType && (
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
            {!isGenericPdf && onToggleLlmEnabled && (
              <button
                type="button"
                role="switch"
                aria-checked={llmEnabled}
                onClick={() => onToggleLlmEnabled(!llmEnabled)}
                className={`wb-switch ${llmEnabled ? 'is-on' : ''}`}
                title="默认开启：业务核验调用 AI 基座进行只读终验兜底，完成后侧边栏展示全部差异结果"
              >
                <span className="wb-switch-knob" aria-hidden="true" />
                <span>AI 只读终验</span>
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
                    {oldSlotLabel}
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
                  <p className="wb-meta">
                    {isPolicyVerify
                      ? '拖入旧版/基线电子保单 PDF，作为核验比对基准'
                      : isManualVerify
                        ? '拖入旧版产品说明书 PDF，作为条款与续表基准'
                        : '拖入任意基准 PDF（合同、标书、论文、设计稿、手册等）'}
                  </p>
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
                    {newSlotLabel}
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
                  <p className="wb-meta">
                    {isPolicyVerify
                      ? '拖入新版/待出单电子保单 PDF，自动执行字段、表格与国密签章核验'
                      : isManualVerify
                        ? '拖入新版产品说明书 PDF，自动校验上下标、条款与跨页续表'
                        : '拖入新版/修订版 PDF，自动执行逐页文本、表格与视觉差异定位'}
                  </p>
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

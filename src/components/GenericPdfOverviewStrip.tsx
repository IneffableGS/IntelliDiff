import React from 'react';
import { Download, FileDiff, RefreshCw } from 'lucide-react';
import type { EnginePhase } from '../utils/pdfCompareHelpers';
import { StopCompareButton } from './StopCompareButton';

export interface GenericPdfOverviewStripProps {
  verdictLabel: string;
  verdictToneText: string;
  enginePhase?: EnginePhase;
  cancellingCompare?: boolean;
  totalDiffs: number;
  textDiffCount: number;
  tableDiffCount: number;
  visualDiffCount: number;
  changedPages: number;
  totalPages: number;
  pageDelta: number;
  durationLabel: string;
  canExport: boolean;
  onStopCompare?: () => void;
  onRetryCompare?: () => void;
  onJumpToWorkbench: () => void;
  onExportHtmlReport: () => void;
}

export const GenericPdfOverviewStrip: React.FC<GenericPdfOverviewStripProps> = ({
  verdictLabel,
  verdictToneText,
  enginePhase = 'idle',
  cancellingCompare = false,
  totalDiffs,
  textDiffCount,
  tableDiffCount,
  visualDiffCount,
  changedPages,
  totalPages,
  pageDelta,
  durationLabel,
  canExport,
  onStopCompare,
  onRetryCompare,
  onJumpToWorkbench,
  onExportHtmlReport,
}) => {
  const deltaLabel =
    pageDelta === 0
      ? '双版页数一致'
      : pageDelta > 0
        ? `新版增加 ${pageDelta} 页`
        : `新版减少 ${Math.abs(pageDelta)} 页`;

  return (
    <section aria-label="PDF 内容对比概览" className="glass-panel">
      <div className="grid grid-cols-2 lg:grid-cols-4 divide-y lg:divide-y-0 lg:divide-x divide-border-strong/75">
        <div className="px-5 sm:px-6 py-5 space-y-1.5">
          <div className="wb-meta flex items-center gap-1.5">
            <FileDiff className="w-3.5 h-3.5 text-brand-600" />
            <span>对比结果</span>
          </div>
          <div className={`wb-kpi-value text-[22px] sm:text-[24px] ${verdictToneText}`}>
            {verdictLabel}
          </div>
          <div className="wb-meta text-[12.5px]">通用双版 PDF 内容与版式对比</div>
        </div>

        <button
          type="button"
          className="wb-kpi-hit px-5 sm:px-6 py-5 space-y-1.5"
          onClick={onJumpToWorkbench}
        >
          <div className="wb-meta">页面变更覆盖</div>
          <div className="wb-kpi-value text-[22px] sm:text-[24px] text-ink-900 wb-num">
            {changedPages}
            <span className="wb-meta font-normal ml-1.5">/ {totalPages} 页有变更</span>
          </div>
          <div className="wb-meta wb-num text-[12.5px]">{deltaLabel}</div>
        </button>

        <button
          type="button"
          className="wb-kpi-hit px-5 sm:px-6 py-5 space-y-1.5"
          onClick={onJumpToWorkbench}
        >
          <div className="wb-meta">变更类型分布</div>
          <div className="wb-kpi-value text-[22px] sm:text-[24px] text-ink-900 wb-num">
            {totalDiffs}
            <span className="wb-meta font-normal ml-1.5">处差异</span>
          </div>
          <div className="wb-meta wb-num text-[12.5px] flex flex-wrap gap-x-2 gap-y-0.5">
            <span>文本 {textDiffCount}</span>
            <span>·</span>
            <span>表格 {tableDiffCount}</span>
            <span>·</span>
            <span>图像/版式 {visualDiffCount}</span>
          </div>
        </button>

        <div className="px-5 sm:px-6 py-5 flex flex-col justify-between gap-2.5">
          <div className="space-y-1">
            <div className="wb-meta">对比耗时与导出</div>
            <div className="wb-card-title text-ink-900 wb-num">{durationLabel}</div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {enginePhase === 'running' && onStopCompare ? (
              <StopCompareButton
                onStop={onStopCompare}
                cancelling={cancellingCompare}
                size="sm"
              />
            ) : enginePhase === 'cancelled' && onRetryCompare ? (
              <button
                type="button"
                onClick={onRetryCompare}
                className="wb-btn-primary h-8 px-3 text-[12.5px]"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                <span>重新比对</span>
              </button>
            ) : null}
            <button
              type="button"
              onClick={onExportHtmlReport}
              disabled={!canExport}
              className="wb-btn-secondary h-8 px-3 text-[12.5px]"
            >
              <Download className="w-3.5 h-3.5" />
              <span>导出 HTML 对比报告</span>
            </button>
          </div>
        </div>
      </div>
    </section>
  );
};

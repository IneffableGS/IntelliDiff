import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Columns2, AlignJustify, ArrowRightLeft } from 'lucide-react';
import type { AlignedLineRow, UnifiedComparisonResult } from '../../types/unifiedCompare';

export function renderTextWithInlineSpans(
  text: string,
  spans: Array<{ start: number; end: number; type: string }> | undefined,
  side: 'baseline' | 'target'
): React.ReactNode {
  if (!text) return '\u00a0';
  if (!spans || spans.length === 0) return text;
  const sorted = [...spans].sort((a, b) => a.start - b.start);
  const parts: React.ReactNode[] = [];
  let cursor = 0;
  sorted.forEach((sp, idx) => {
    const start = Math.max(cursor, Math.min(text.length, sp.start));
    const end = Math.max(start, Math.min(text.length, sp.end));
    if (start > cursor) {
      parts.push(<span key={`p-${idx}`}>{text.slice(cursor, start)}</span>);
    }
    if (end > start) {
      const cls =
        side === 'baseline'
          ? 'bg-red-200/80 text-red-950 font-medium'
          : 'bg-emerald-200/80 text-emerald-950 font-medium';
      parts.push(
        <mark key={`m-${idx}`} className={`${cls} px-0.5 rounded-[1px]`}>
          {text.slice(start, end)}
        </mark>
      );
    }
    cursor = end;
  });
  if (cursor < text.length) {
    parts.push(<span key="tail">{text.slice(cursor)}</span>);
  }
  return parts;
}

interface AlignedLinesViewProps {
  rows: AlignedLineRow[];
  baselineLabel?: string;
  targetLabel?: string;
  highlightLine?: number | null;
  previewTruncated?: boolean;
  totalRows?: number;
  renderCodeText?: (text: string, spans: AlignedLineRow['baselineSpans'], side: 'baseline' | 'target') => React.ReactNode;
}

export const AlignedLinesView: React.FC<AlignedLinesViewProps> = ({
  rows,
  baselineLabel = '基准文档',
  targetLabel = '目标文档',
  highlightLine = null,
  previewTruncated = false,
  totalRows,
  renderCodeText,
}) => {
  const [viewMode, setViewMode] = useState<'side-by-side' | 'unified'>('side-by-side');
  const [onlyDiffs, setOnlyDiffs] = useState(false);
  const [renderLimit, setRenderLimit] = useState(300);
  const containerRef = useRef<HTMLDivElement | null>(null);

  const visibleRows = useMemo(
    () => (onlyDiffs ? rows.filter((r) => r.type !== 'equal') : rows),
    [rows, onlyDiffs]
  );

  useEffect(() => {
    setRenderLimit(300);
  }, [rows, onlyDiffs]);

  useEffect(() => {
    if (highlightLine == null) return;
    const matchIdx = visibleRows.findIndex(
      (r) => r.baselineLine === highlightLine || r.targetLine === highlightLine
    );
    if (matchIdx >= renderLimit) {
      setRenderLimit(Math.min(visibleRows.length, matchIdx + 120));
    }
    const raf = window.requestAnimationFrame(() => {
      const el = containerRef.current?.querySelector<HTMLElement>('[data-focused-row="true"]');
      el?.scrollIntoView({ block: 'center', behavior: 'smooth' });
    });
    return () => window.cancelAnimationFrame(raf);
  }, [highlightLine, visibleRows, renderLimit, viewMode]);

  const renderedRows = useMemo(
    () => visibleRows.slice(0, renderLimit),
    [visibleRows, renderLimit]
  );

  const renderCell = (
    text: string,
    spans: AlignedLineRow['baselineSpans'],
    side: 'baseline' | 'target'
  ) =>
    renderCodeText
      ? renderCodeText(text, spans, side)
      : renderTextWithInlineSpans(text, spans, side);

  return (
    <div className="flex flex-col h-full bg-white rounded-none">
      {/* Toolbar */}
      <div className="flex items-center justify-between px-3 py-2 border-b border-slate-200 bg-slate-50/70 gap-2 flex-wrap">
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => setViewMode('side-by-side')}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 text-[12px] font-medium border rounded-[3px] transition-colors ${
              viewMode === 'side-by-side'
                ? 'bg-[#2563eb] text-white border-[#2563eb]'
                : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-100'
            }`}
          >
            <Columns2 className="w-3.5 h-3.5" />
            并排视图
          </button>
          <button
            type="button"
            onClick={() => setViewMode('unified')}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 text-[12px] font-medium border rounded-[3px] transition-colors ${
              viewMode === 'unified'
                ? 'bg-[#2563eb] text-white border-[#2563eb]'
                : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-100'
            }`}
          >
            <AlignJustify className="w-3.5 h-3.5" />
            统一视图
          </button>
        </div>

        <label className="inline-flex items-center gap-1.5 text-[12px] text-slate-700 cursor-pointer select-none">
          <input
            type="checkbox"
            checked={onlyDiffs}
            onChange={(e) => setOnlyDiffs(e.target.checked)}
            className="accent-[#2563eb]"
          />
          仅显示差异行（{rows.filter((r) => r.type !== 'equal').length} / {rows.length}）
        </label>
      </div>

      {previewTruncated && (
        <div className="px-3 py-1.5 text-[12px] bg-amber-50 border-b border-amber-200 text-amber-900">
          预览仅展示前 {rows.length} 行（总计 {totalRows ?? rows.length} 行），完整差异均已在右侧差异面板统计。
        </div>
      )}

      {/* Content */}
      <div ref={containerRef} className="flex-1 overflow-auto font-mono text-[12px] leading-[1.55]">
        {viewMode === 'side-by-side' ? (
          <table className="w-full border-collapse table-fixed">
            <thead className="sticky top-0 z-10 bg-slate-100 border-b border-slate-200 text-[12px] font-sans text-slate-600">
              <tr>
                <th className="w-12 px-2 py-1.5 text-right border-r border-slate-200 font-medium">#</th>
                <th className="px-3 py-1.5 text-left border-r border-slate-300 font-medium truncate">
                  {baselineLabel}
                </th>
                <th className="w-12 px-2 py-1.5 text-right border-r border-slate-200 font-medium">#</th>
                <th className="px-3 py-1.5 text-left font-medium truncate">{targetLabel}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {renderedRows.map((row, idx) => {
                const isFocused =
                  highlightLine != null &&
                  (row.baselineLine === highlightLine || row.targetLine === highlightLine);
                const leftBg =
                  row.type === 'delete' || row.type === 'replace'
                    ? 'bg-red-50/75'
                    : row.type === 'insert'
                      ? 'bg-slate-50/80'
                      : 'bg-white';
                const rightBg =
                  row.type === 'insert' || row.type === 'replace'
                    ? 'bg-emerald-50/75'
                    : row.type === 'delete'
                      ? 'bg-slate-50/80'
                      : 'bg-white';
                return (
                  <tr
                    key={idx}
                    data-focused-row={isFocused ? 'true' : undefined}
                    className={isFocused ? 'outline outline-2 outline-[#2563eb] -outline-offset-2' : ''}
                  >
                    <td className={`w-12 px-2 py-0.5 text-right text-[12px] tabular-nums text-slate-400 select-none border-r border-slate-200 ${leftBg}`}>
                      {row.baselineLine ?? ''}
                    </td>
                    <td className={`px-3 py-0.5 whitespace-pre-wrap break-all border-r border-slate-300 text-slate-800 ${leftBg}`}>
                      {row.movedToLine && (
                        <span className="inline-flex items-center gap-0.5 mr-1.5 px-1 text-[12px] font-sans bg-blue-50 text-blue-700 border border-blue-200 rounded-[2px]">
                          <ArrowRightLeft className="w-2.5 h-2.5" />
                          移至 L{row.movedToLine}
                        </span>
                      )}
                      {renderCell(row.baselineText, row.baselineSpans, 'baseline')}
                    </td>
                    <td className={`w-12 px-2 py-0.5 text-right text-[12px] tabular-nums text-slate-400 select-none border-r border-slate-200 ${rightBg}`}>
                      {row.targetLine ?? ''}
                    </td>
                    <td className={`px-3 py-0.5 whitespace-pre-wrap break-all text-slate-800 ${rightBg}`}>
                      {row.movedFromLine && (
                        <span className="inline-flex items-center gap-0.5 mr-1.5 px-1 text-[12px] font-sans bg-blue-50 text-blue-700 border border-blue-200 rounded-[2px]">
                          <ArrowRightLeft className="w-2.5 h-2.5" />
                          来自 L{row.movedFromLine}
                        </span>
                      )}
                      {renderCell(row.targetText, row.targetSpans, 'target')}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        ) : (
          <table className="w-full border-collapse">
            <thead className="sticky top-0 z-10 bg-slate-100 border-b border-slate-200 text-[12px] font-sans text-slate-600">
              <tr>
                <th className="w-12 px-2 py-1.5 text-right border-r border-slate-200 font-medium">基准</th>
                <th className="w-12 px-2 py-1.5 text-right border-r border-slate-200 font-medium">目标</th>
                <th className="w-6 px-1 py-1.5 text-center border-r border-slate-200 font-medium">±</th>
                <th className="px-3 py-1.5 text-left font-medium">内容</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {renderedRows.flatMap((row, idx) => {
                const isFocused =
                  highlightLine != null &&
                  (row.baselineLine === highlightLine || row.targetLine === highlightLine);
                if (row.type === 'equal') {
                  return [
                    <tr
                      key={`eq-${idx}`}
                      data-focused-row={isFocused ? 'true' : undefined}
                      className={`bg-white ${isFocused ? 'outline outline-2 outline-[#2563eb] -outline-offset-2' : ''}`}
                    >
                      <td className="px-2 py-0.5 text-right text-[12px] tabular-nums text-slate-400 border-r border-slate-200">{row.baselineLine}</td>
                      <td className="px-2 py-0.5 text-right text-[12px] tabular-nums text-slate-400 border-r border-slate-200">{row.targetLine}</td>
                      <td className="px-1 py-0.5 text-center text-slate-300 border-r border-slate-200"> </td>
                      <td className="px-3 py-0.5 whitespace-pre-wrap break-all text-slate-800">{renderCell(row.baselineText, [], 'baseline')}</td>
                    </tr>,
                  ];
                }
                const out: React.ReactElement[] = [];
                if (row.type === 'delete' || row.type === 'replace') {
                  out.push(
                    <tr
                      key={`del-${idx}`}
                      data-focused-row={isFocused ? 'true' : undefined}
                      className={`bg-red-50/80 ${isFocused ? 'outline outline-2 outline-[#2563eb] -outline-offset-2' : ''}`}
                    >
                      <td className="px-2 py-0.5 text-right text-[12px] tabular-nums text-red-700 border-r border-red-200">{row.baselineLine}</td>
                      <td className="px-2 py-0.5 text-right text-[12px] text-slate-300 border-r border-red-200"> </td>
                      <td className="px-1 py-0.5 text-center font-bold text-red-700 border-r border-red-200">-</td>
                      <td className="px-3 py-0.5 whitespace-pre-wrap break-all text-slate-900">{renderCell(row.baselineText, row.baselineSpans, 'baseline')}</td>
                    </tr>
                  );
                }
                if (row.type === 'insert' || row.type === 'replace') {
                  out.push(
                    <tr
                      key={`ins-${idx}`}
                      data-focused-row={isFocused && row.type === 'insert' ? 'true' : undefined}
                      className={`bg-emerald-50/80 ${isFocused && row.type === 'insert' ? 'outline outline-2 outline-[#2563eb] -outline-offset-2' : ''}`}
                    >
                      <td className="px-2 py-0.5 text-right text-[12px] text-slate-300 border-r border-emerald-200"> </td>
                      <td className="px-2 py-0.5 text-right text-[12px] tabular-nums text-emerald-700 border-r border-emerald-200">{row.targetLine}</td>
                      <td className="px-1 py-0.5 text-center font-bold text-emerald-700 border-r border-emerald-200">+</td>
                      <td className="px-3 py-0.5 whitespace-pre-wrap break-all text-slate-900">{renderCell(row.targetText, row.targetSpans, 'target')}</td>
                    </tr>
                  );
                }
                return out;
              })}
            </tbody>
          </table>
        )}
        {visibleRows.length > renderLimit && (
          <div className="px-3 py-2 border-t border-slate-200 bg-slate-50 flex items-center justify-between text-[12px] font-sans text-slate-600">
            <span>
              已渐进渲染前 {renderLimit} / {visibleRows.length} 行，以保持大文件流畅滚动
            </span>
            <button
              type="button"
              onClick={() => setRenderLimit((n) => Math.min(visibleRows.length, n + 300))}
              className="px-2.5 py-1 border border-slate-300 bg-white hover:border-[#2563eb] hover:text-[#2563eb] rounded-[3px] font-medium transition-colors"
            >
              加载更多 (+{Math.min(300, visibleRows.length - renderLimit)} 行)
            </button>
          </div>
        )}
      </div>
    </div>
  );
};

interface TextDiffViewerProps {
  result: UnifiedComparisonResult;
  highlightLine?: number | null;
}

export const TextDiffViewer: React.FC<TextDiffViewerProps> = ({ result, highlightLine }) => {
  const payload = result.extensions.text?.payload;
  if (!payload) {
    return <div className="p-6 text-[13px] text-slate-500">缺少文本比对扩展数据</div>;
  }

  const { encoding, stats } = payload;

  return (
    <div className="flex flex-col h-full bg-white rounded-none">
      {/* Compact Metadata Strip */}
      <div className="px-3.5 py-2 border-b border-slate-200 bg-slate-50 flex items-center justify-between flex-wrap gap-3 text-[12px] text-slate-600">
        <div className="flex items-center gap-4 flex-wrap font-mono tabular-nums">
          <span>编码: {encoding.baseline} / {encoding.target}</span>
          <span>换行: {encoding.baselineNewline} / {encoding.targetNewline}</span>
          <span>相似度: {Math.round((stats.similarityRatio ?? 0) * 1000) / 10}%</span>
        </div>
        <div className="flex items-center gap-3 font-mono tabular-nums">
          <span className="text-emerald-700">+{stats.addedLines ?? 0} 新增</span>
          <span className="text-red-700">-{stats.removedLines ?? 0} 删除</span>
          <span className="text-blue-700">~{stats.modifiedLines ?? 0} 修改</span>
          {(stats.movedLines ?? 0) > 0 && <span className="text-slate-700">⇄{stats.movedLines} 移动</span>}
        </div>
      </div>

      <div className="flex-1 min-h-0">
        <AlignedLinesView
          rows={payload.alignedRows}
          baselineLabel={`基准文档 · ${String(result.baselineArtifact?.name || 'baseline')}`}
          targetLabel={`目标文档 · ${String(result.targetArtifact?.name || 'target')}`}
          highlightLine={highlightLine}
          previewTruncated={payload.previewTruncated}
          totalRows={payload.totalAlignedRows}
        />
      </div>
    </div>
  );
};

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowRightLeft, ChevronDown, ChevronUp, Search } from 'lucide-react';
import type { AlignedLineRow, UnifiedComparisonResult } from '../../types/unifiedCompare';
import { GlassRadioGroup } from '../GlassRadioGroup';

export function renderTextWithInlineSpans(
  text: string,
  spans: Array<{ start: number; end: number; type: string }> | undefined,
  side: 'baseline' | 'target',
  showHighlight = true
): React.ReactNode {
  if (!text) return '\u00a0';
  if (!showHighlight || !spans || spans.length === 0) return text;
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
          ? 'bg-danger-soft text-danger font-medium border-b border-danger-line'
          : 'bg-success-soft text-success font-medium border-b border-success-line';
      parts.push(
        <mark key={`m-${idx}`} className={`${cls} px-0.5 rounded-[2px]`}>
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
  onSelectLine?: (line: number) => void;
  renderCodeText?: (
    text: string,
    spans: AlignedLineRow['baselineSpans'],
    side: 'baseline' | 'target',
    showHighlight: boolean
  ) => React.ReactNode;
}

export const AlignedLinesView: React.FC<AlignedLinesViewProps> = ({
  rows,
  baselineLabel = '基准文档',
  targetLabel = '目标文档',
  highlightLine = null,
  previewTruncated = false,
  totalRows,
  onSelectLine,
  renderCodeText,
}) => {
  const [viewMode, setViewMode] = useState<'side-by-side' | 'unified'>('side-by-side');
  const [onlyDiffs, setOnlyDiffs] = useState(false);
  const [showHighlight, setShowHighlight] = useState(true);
  const [wrapLines, setWrapLines] = useState(true);
  const [searchQuery, setSearchQuery] = useState('');
  const [searchHitIdx, setSearchHitIdx] = useState(0);
  const [renderLimit, setRenderLimit] = useState(300);
  const containerRef = useRef<HTMLDivElement | null>(null);

  const diffRowCount = useMemo(() => rows.filter((r) => r.type !== 'equal').length, [rows]);

  const visibleRows = useMemo(
    () => (onlyDiffs ? rows.filter((r) => r.type !== 'equal') : rows),
    [rows, onlyDiffs]
  );

  const searchMatches = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return [];
    const hits: number[] = [];
    visibleRows.forEach((row, idx) => {
      if (
        (row.baselineText && row.baselineText.toLowerCase().includes(q)) ||
        (row.targetText && row.targetText.toLowerCase().includes(q))
      ) {
        hits.push(idx);
      }
    });
    return hits;
  }, [visibleRows, searchQuery]);

  useEffect(() => {
    setRenderLimit(300);
    setSearchHitIdx(0);
  }, [rows, onlyDiffs]);

  useEffect(() => {
    setSearchHitIdx(0);
  }, [searchQuery]);

  const activeSearchRowIdx =
    searchMatches.length > 0 ? searchMatches[searchHitIdx % searchMatches.length] : null;

  useEffect(() => {
    if (activeSearchRowIdx == null) return;
    if (activeSearchRowIdx >= renderLimit) {
      setRenderLimit(Math.min(visibleRows.length, activeSearchRowIdx + 120));
    }
    const raf = window.requestAnimationFrame(() => {
      const el = containerRef.current?.querySelector<HTMLElement>('[data-search-hit="true"]');
      el?.scrollIntoView({ block: 'center', behavior: 'smooth' });
    });
    return () => window.cancelAnimationFrame(raf);
  }, [activeSearchRowIdx, visibleRows.length, renderLimit, viewMode]);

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
      ? renderCodeText(text, spans, side, showHighlight)
      : renderTextWithInlineSpans(text, spans, side, showHighlight);

  const cellWrapCls = wrapLines ? 'whitespace-pre-wrap break-all' : 'whitespace-pre';

  const jumpSearch = (delta: number) => {
    if (!searchMatches.length) return;
    setSearchHitIdx((prev) => (prev + delta + searchMatches.length) % searchMatches.length);
  };

  return (
    <div className="flex flex-col h-full bg-surface-0/90 rounded-none">
      {/* Unified Toolbar (DESIGN.md Scheme 03 GlassRadioGroup + .wb-switch) */}
      <div className="px-3.5 py-2 border-b border-border-subtle bg-surface-1/90 flex items-center justify-between gap-2.5 flex-wrap">
        <div className="flex items-center gap-3 flex-wrap">
          <GlassRadioGroup
            ariaLabel="行级视图模式"
            value={viewMode}
            onChange={(v) => setViewMode(v as 'side-by-side' | 'unified')}
            options={[
              { value: 'side-by-side', label: '并排视图' },
              { value: 'unified', label: '统一视图' },
            ]}
          />

          <div className="relative flex items-center">
            <Search className="w-3.5 h-3.5 text-ink-400 absolute left-2.5 pointer-events-none" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault();
                  jumpSearch(e.shiftKey ? -1 : 1);
                }
              }}
              placeholder="行内检索..."
              className="wb-input h-8 w-40 pl-8 pr-2 text-[12px]"
            />
            {searchQuery.trim() && (
              <div className="ml-1.5 flex items-center gap-1 text-[12px] wb-num text-ink-600">
                <span>
                  {searchMatches.length > 0
                    ? `${(searchHitIdx % searchMatches.length) + 1}/${searchMatches.length}`
                    : '0/0'}
                </span>
                <button
                  type="button"
                  disabled={!searchMatches.length}
                  onClick={() => jumpSearch(-1)}
                  className="p-0.5 border border-border-subtle bg-surface-0 hover:border-brand-600 rounded-[2px] disabled:opacity-40"
                  title="上一处匹配"
                >
                  <ChevronUp className="w-3 h-3" />
                </button>
                <button
                  type="button"
                  disabled={!searchMatches.length}
                  onClick={() => jumpSearch(1)}
                  className="p-0.5 border border-border-subtle bg-surface-0 hover:border-brand-600 rounded-[2px] disabled:opacity-40"
                  title="下一处匹配"
                >
                  <ChevronDown className="w-3 h-3" />
                </button>
              </div>
            )}
          </div>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          <button
            type="button"
            role="switch"
            aria-checked={onlyDiffs}
            onClick={() => setOnlyDiffs((v) => !v)}
            className={`wb-switch ${onlyDiffs ? 'is-on' : ''}`}
            title="仅显示有差异的行"
          >
            <span className="wb-switch-knob" aria-hidden="true" />
            <span>仅差异行 ({diffRowCount}/{rows.length})</span>
          </button>
          <button
            type="button"
            role="switch"
            aria-checked={showHighlight}
            onClick={() => setShowHighlight((v) => !v)}
            className={`wb-switch ${showHighlight ? 'is-on' : ''}`}
            title="开关差异行底色与行内变更高亮"
          >
            <span className="wb-switch-knob" aria-hidden="true" />
            <span>高亮显示</span>
          </button>
          <button
            type="button"
            role="switch"
            aria-checked={wrapLines}
            onClick={() => setWrapLines((v) => !v)}
            className={`wb-switch ${wrapLines ? 'is-on' : ''}`}
            title="长行自动折行显示"
          >
            <span className="wb-switch-knob" aria-hidden="true" />
            <span>自动换行</span>
          </button>
        </div>
      </div>

      {previewTruncated && (
        <div className="px-3.5 py-1.5 text-[12px] bg-danger-soft/55 border-b border-danger-line text-danger">
          预览仅展示前 {rows.length} 行（总计 {totalRows ?? rows.length} 行），完整差异均已在右侧差异面板统计。
        </div>
      )}

      {/* Content */}
      <div ref={containerRef} className="flex-1 overflow-auto wb-mono text-[12.5px] leading-[1.6]">
        {renderedRows.length === 0 ? (
          <div className="p-8 text-center font-sans text-[13px] text-ink-600">
            {onlyDiffs ? '当前文档未检测到差异行，关闭「仅差异行」可浏览完整内容。' : '暂无可展示的行内容。'}
          </div>
        ) : viewMode === 'side-by-side' ? (
          <table className="w-full border-collapse table-fixed">
            <thead className="sticky top-0 z-10 bg-surface-2 border-b border-border-strong text-[12px] font-sans text-ink-700">
              <tr>
                <th className="w-12 px-2 py-2 text-right border-r border-border-subtle font-semibold">#</th>
                <th className="px-3 py-2 text-left border-r border-border-strong font-semibold truncate">
                  {baselineLabel}
                </th>
                <th className="w-12 px-2 py-2 text-right border-r border-border-subtle font-semibold">#</th>
                <th className="px-3 py-2 text-left font-semibold truncate">{targetLabel}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border-subtle/70">
              {renderedRows.map((row, idx) => {
                const isFocused =
                  highlightLine != null &&
                  (row.baselineLine === highlightLine || row.targetLine === highlightLine);
                const isSearchHit = activeSearchRowIdx === idx;
                const leftBg = !showHighlight
                  ? 'bg-surface-0'
                  : row.type === 'delete' || row.type === 'replace'
                    ? 'bg-danger-soft/75'
                    : row.type === 'insert'
                      ? 'bg-surface-2/65'
                      : 'bg-surface-0';
                const rightBg = !showHighlight
                  ? 'bg-surface-0'
                  : row.type === 'insert' || row.type === 'replace'
                    ? 'bg-success-soft/75'
                    : row.type === 'delete'
                      ? 'bg-surface-2/65'
                      : 'bg-surface-0';
                const clickable = Boolean(onSelectLine && row.type !== 'equal');
                const handleRowClick = () => {
                  if (!clickable || !onSelectLine) return;
                  const targetLine = row.baselineLine ?? row.targetLine;
                  if (targetLine != null) onSelectLine(targetLine);
                };
                return (
                  <tr
                    key={idx}
                    data-focused-row={isFocused ? 'true' : undefined}
                    data-search-hit={isSearchHit ? 'true' : undefined}
                    onClick={handleRowClick}
                    className={`${clickable ? 'cursor-pointer hover:brightness-[0.985]' : ''} ${
                      isFocused
                        ? 'outline outline-2 outline-brand-600 -outline-offset-2'
                        : isSearchHit
                          ? 'outline outline-1 outline-brand-400 -outline-offset-1'
                          : ''
                    }`}
                  >
                    <td className={`w-12 px-2 py-0.5 text-right text-[12px] wb-num text-ink-400 select-none border-r border-border-subtle ${leftBg}`}>
                      {row.baselineLine ?? ''}
                    </td>
                    <td className={`px-3 py-0.5 ${cellWrapCls} border-r border-border-strong text-ink-900 ${leftBg}`}>
                      {row.movedToLine && (
                        <span className="inline-flex items-center gap-0.5 mr-1.5 px-1.5 text-[12px] font-sans bg-brand-50 text-brand-700 border border-brand-200 rounded-[2px]">
                          <ArrowRightLeft className="w-3 h-3" />
                          移至 L{row.movedToLine}
                        </span>
                      )}
                      {renderCell(row.baselineText, row.baselineSpans, 'baseline')}
                    </td>
                    <td className={`w-12 px-2 py-0.5 text-right text-[12px] wb-num text-ink-400 select-none border-r border-border-subtle ${rightBg}`}>
                      {row.targetLine ?? ''}
                    </td>
                    <td className={`px-3 py-0.5 ${cellWrapCls} text-ink-900 ${rightBg}`}>
                      {row.movedFromLine && (
                        <span className="inline-flex items-center gap-0.5 mr-1.5 px-1.5 text-[12px] font-sans bg-brand-50 text-brand-700 border border-brand-200 rounded-[2px]">
                          <ArrowRightLeft className="w-3 h-3" />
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
            <thead className="sticky top-0 z-10 bg-surface-2 border-b border-border-strong text-[12px] font-sans text-ink-700">
              <tr>
                <th className="w-12 px-2 py-2 text-right border-r border-border-subtle font-semibold">基准</th>
                <th className="w-12 px-2 py-2 text-right border-r border-border-subtle font-semibold">目标</th>
                <th className="w-7 px-1 py-2 text-center border-r border-border-subtle font-semibold">±</th>
                <th className="px-3 py-2 text-left font-semibold">内容</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border-subtle/70">
              {renderedRows.flatMap((row, idx) => {
                const isFocused =
                  highlightLine != null &&
                  (row.baselineLine === highlightLine || row.targetLine === highlightLine);
                const isSearchHit = activeSearchRowIdx === idx;
                const clickable = Boolean(onSelectLine && row.type !== 'equal');
                const handleRowClick = () => {
                  if (!clickable || !onSelectLine) return;
                  const targetLine = row.baselineLine ?? row.targetLine;
                  if (targetLine != null) onSelectLine(targetLine);
                };
                if (row.type === 'equal') {
                  return [
                    <tr
                      key={`eq-${idx}`}
                      data-focused-row={isFocused ? 'true' : undefined}
                      data-search-hit={isSearchHit ? 'true' : undefined}
                      className={`bg-surface-0 ${
                        isFocused
                          ? 'outline outline-2 outline-brand-600 -outline-offset-2'
                          : isSearchHit
                            ? 'outline outline-1 outline-brand-400 -outline-offset-1'
                            : ''
                      }`}
                    >
                      <td className="px-2 py-0.5 text-right text-[12px] wb-num text-ink-400 border-r border-border-subtle">{row.baselineLine}</td>
                      <td className="px-2 py-0.5 text-right text-[12px] wb-num text-ink-400 border-r border-border-subtle">{row.targetLine}</td>
                      <td className="px-1 py-0.5 text-center text-ink-400 border-r border-border-subtle"> </td>
                      <td className={`px-3 py-0.5 ${cellWrapCls} text-ink-800`}>{renderCell(row.baselineText, [], 'baseline')}</td>
                    </tr>,
                  ];
                }
                const out: React.ReactElement[] = [];
                if (row.type === 'delete' || row.type === 'replace') {
                  out.push(
                    <tr
                      key={`del-${idx}`}
                      data-focused-row={isFocused ? 'true' : undefined}
                      data-search-hit={isSearchHit ? 'true' : undefined}
                      onClick={handleRowClick}
                      className={`${showHighlight ? 'bg-danger-soft/80' : 'bg-surface-0'} ${clickable ? 'cursor-pointer' : ''} ${
                        isFocused ? 'outline outline-2 outline-brand-600 -outline-offset-2' : ''
                      }`}
                    >
                      <td className="px-2 py-0.5 text-right text-[12px] wb-num text-danger border-r border-danger-line">{row.baselineLine}</td>
                      <td className="px-2 py-0.5 text-right text-[12px] text-ink-400 border-r border-danger-line"> </td>
                      <td className="px-1 py-0.5 text-center font-bold text-danger border-r border-danger-line">-</td>
                      <td className={`px-3 py-0.5 ${cellWrapCls} text-ink-900`}>{renderCell(row.baselineText, row.baselineSpans, 'baseline')}</td>
                    </tr>
                  );
                }
                if (row.type === 'insert' || row.type === 'replace') {
                  out.push(
                    <tr
                      key={`ins-${idx}`}
                      data-focused-row={isFocused && row.type === 'insert' ? 'true' : undefined}
                      data-search-hit={isSearchHit && row.type === 'insert' ? 'true' : undefined}
                      onClick={handleRowClick}
                      className={`${showHighlight ? 'bg-success-soft/80' : 'bg-surface-0'} ${clickable ? 'cursor-pointer' : ''} ${
                        isFocused && row.type === 'insert' ? 'outline outline-2 outline-brand-600 -outline-offset-2' : ''
                      }`}
                    >
                      <td className="px-2 py-0.5 text-right text-[12px] text-ink-400 border-r border-success-line"> </td>
                      <td className="px-2 py-0.5 text-right text-[12px] wb-num text-success border-r border-success-line">{row.targetLine}</td>
                      <td className="px-1 py-0.5 text-center font-bold text-success border-r border-success-line">+</td>
                      <td className={`px-3 py-0.5 ${cellWrapCls} text-ink-900`}>{renderCell(row.targetText, row.targetSpans, 'target')}</td>
                    </tr>
                  );
                }
                return out;
              })}
            </tbody>
          </table>
        )}
        {visibleRows.length > renderLimit && (
          <div className="px-3.5 py-2 border-t border-border-subtle bg-surface-1 flex items-center justify-between text-[12px] font-sans text-ink-600">
            <span>
              已渐进渲染前 {renderLimit} / {visibleRows.length} 行，以保持大文件流畅滚动
            </span>
            <button
              type="button"
              onClick={() => setRenderLimit((n) => Math.min(visibleRows.length, n + 300))}
              className="wb-btn-secondary h-7 px-2.5 text-[12px]"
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
  onSelectLine?: (line: number) => void;
}

export const TextDiffViewer: React.FC<TextDiffViewerProps> = ({
  result,
  highlightLine,
  onSelectLine,
}) => {
  const payload = result.extensions.text?.payload;
  if (!payload) {
    return <div className="p-6 text-[13px] text-ink-600">缺少文本比对扩展数据</div>;
  }

  const { encoding, stats } = payload;

  return (
    <div className="flex flex-col h-full bg-surface-0/90 rounded-none">
      {/* Compact Metadata Strip */}
      <div className="px-3.5 py-2 border-b border-border-subtle bg-surface-2/75 flex items-center justify-between flex-wrap gap-3 text-[12px] text-ink-600">
        <div className="flex items-center gap-4 flex-wrap wb-mono">
          <span>编码: {encoding.baseline} / {encoding.target}</span>
          <span>换行: {encoding.baselineNewline} / {encoding.targetNewline}</span>
          <span className="wb-num">相似度: {Math.round((stats.similarityRatio ?? 0) * 1000) / 10}%</span>
        </div>
        <div className="flex items-center gap-3 wb-num">
          <span className="text-success font-medium">+{stats.addedLines ?? 0} 新增</span>
          <span className="text-danger font-medium">-{stats.removedLines ?? 0} 删除</span>
          <span className="text-brand-700 font-medium">~{stats.modifiedLines ?? 0} 修改</span>
          {(stats.movedLines ?? 0) > 0 && (
            <span className="text-ink-700 font-medium">⇄{stats.movedLines} 移动</span>
          )}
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
          onSelectLine={onSelectLine}
        />
      </div>
    </div>
  );
};

import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlignLeft,
  ArrowRightLeft,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  Copy,
  FoldVertical,
  Search,
  Type,
  UnfoldVertical,
} from 'lucide-react';
import type { AlignedLineRow, UnifiedComparisonResult } from '../../types/unifiedCompare';
import {
  buildCodeMinimapSegments,
  buildUnifiedDiffPatch,
  collectCodeDiffHunks,
  foldUnchangedCodeRows,
} from '../../utils/codeDiffHelpers';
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
  proseMode?: boolean;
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
  proseMode = false,
  onSelectLine,
  renderCodeText,
}) => {
  const [viewMode, setViewMode] = useState<'side-by-side' | 'unified'>('side-by-side');
  const [onlyDiffs, setOnlyDiffs] = useState(false);
  const [foldUnchanged, setFoldUnchanged] = useState(false);
  const [expandedRegions, setExpandedRegions] = useState<Set<string>>(() => new Set());
  const [showHighlight, setShowHighlight] = useState(true);
  const [wrapLines, setWrapLines] = useState(true);
  const [searchQuery, setSearchQuery] = useState('');
  const [searchHitIdx, setSearchHitIdx] = useState(0);
  const [focusedLine, setFocusedLine] = useState<number | null>(null);
  const [renderLimit, setRenderLimit] = useState(300);
  const containerRef = useRef<HTMLDivElement | null>(null);

  const effectiveHighlight = highlightLine ?? focusedLine;
  const diffRowCount = useMemo(() => rows.filter((r) => r.type !== 'equal').length, [rows]);
  const hunks = useMemo(() => collectCodeDiffHunks(rows, false), [rows]);
  const minimapSegments = useMemo(() => buildCodeMinimapSegments(rows, 100, false), [rows]);

  const baseRows = useMemo(
    () => (onlyDiffs ? rows.filter((r) => r.type !== 'equal') : rows),
    [rows, onlyDiffs]
  );

  const displayItems = useMemo(
    () =>
      foldUnchangedCodeRows(baseRows, {
        enabled: foldUnchanged && !onlyDiffs && !searchQuery.trim(),
        contextLines: 2,
        ignoreWhitespace: false,
        expandedRegionIds: expandedRegions,
      }),
    [baseRows, foldUnchanged, onlyDiffs, searchQuery, expandedRegions]
  );

  const searchMatches = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return [];
    const hits: number[] = [];
    displayItems.forEach((item, idx) => {
      if (item.kind !== 'row') return;
      if (
        (item.row.baselineText && item.row.baselineText.toLowerCase().includes(q)) ||
        (item.row.targetText && item.row.targetText.toLowerCase().includes(q))
      ) {
        hits.push(idx);
      }
    });
    return hits;
  }, [displayItems, searchQuery]);

  useEffect(() => {
    setRenderLimit(300);
    setSearchHitIdx(0);
    setExpandedRegions(new Set());
  }, [rows, onlyDiffs]);

  useEffect(() => {
    setSearchHitIdx(0);
  }, [searchQuery]);

  const activeSearchIdx =
    searchMatches.length > 0 ? searchMatches[searchHitIdx % searchMatches.length] : null;

  const activeHunkIdx = useMemo(() => {
    if (effectiveHighlight == null || hunks.length === 0) return -1;
    let best = -1;
    let bestDist = Infinity;
    hunks.forEach((h, idx) => {
      if (h.lineNumber != null) {
        const dist = Math.abs(h.lineNumber - effectiveHighlight);
        if (dist < bestDist) {
          bestDist = dist;
          best = idx;
        }
      }
    });
    return bestDist <= 3 ? best : -1;
  }, [effectiveHighlight, hunks]);

  useEffect(() => {
    if (activeSearchIdx == null) return;
    if (activeSearchIdx >= renderLimit) {
      setRenderLimit(Math.min(displayItems.length, activeSearchIdx + 120));
    }
    const raf = window.requestAnimationFrame(() => {
      const el = containerRef.current?.querySelector<HTMLElement>('[data-search-hit="true"]');
      el?.scrollIntoView({ block: 'center', behavior: 'smooth' });
    });
    return () => window.cancelAnimationFrame(raf);
  }, [activeSearchIdx, displayItems.length, renderLimit, viewMode]);

  useEffect(() => {
    if (effectiveHighlight == null) return;
    const matchIdx = displayItems.findIndex(
      (item) =>
        item.kind === 'row' &&
        (item.row.baselineLine === effectiveHighlight || item.row.targetLine === effectiveHighlight)
    );
    if (matchIdx >= renderLimit) {
      setRenderLimit(Math.min(displayItems.length, matchIdx + 120));
    }
    const raf = window.requestAnimationFrame(() => {
      const el = containerRef.current?.querySelector<HTMLElement>('[data-focused-row="true"]');
      el?.scrollIntoView({ block: 'center', behavior: 'smooth' });
    });
    return () => window.cancelAnimationFrame(raf);
  }, [effectiveHighlight, displayItems, renderLimit, viewMode]);

  const renderedItems = useMemo(
    () => displayItems.slice(0, renderLimit),
    [displayItems, renderLimit]
  );

  const jumpToLine = (line: number | null) => {
    if (line == null) return;
    setFocusedLine(line);
    onSelectLine?.(line);
    const containingRegion = displayItems.find(
      (item) =>
        item.kind === 'folded' &&
        baseRows
          .slice(item.startIndex, item.endIndex + 1)
          .some((r) => r.targetLine === line || r.baselineLine === line)
    );
    if (containingRegion && containingRegion.kind === 'folded') {
      setExpandedRegions((prev) => new Set(prev).add(containingRegion.id));
    }
  };

  const stepHunk = (delta: -1 | 1) => {
    if (hunks.length === 0) return;
    const nextIdx =
      activeHunkIdx < 0
        ? delta > 0
          ? 0
          : hunks.length - 1
        : (activeHunkIdx + delta + hunks.length) % hunks.length;
    jumpToLine(hunks[nextIdx].lineNumber);
  };

  const renderCell = (
    text: string,
    spans: AlignedLineRow['baselineSpans'],
    side: 'baseline' | 'target'
  ) =>
    renderCodeText
      ? renderCodeText(text, spans, side, showHighlight)
      : renderTextWithInlineSpans(text, spans, side, showHighlight);

  const cellWrapCls = wrapLines ? 'whitespace-pre-wrap break-all' : 'whitespace-pre';
  const bodyFontCls = proseMode
    ? 'font-sans text-[13.5px] leading-[1.78]'
    : 'wb-mono text-[12.5px] leading-[1.6]';

  const jumpSearch = (delta: number) => {
    if (!searchMatches.length) return;
    setSearchHitIdx((prev) => (prev + delta + searchMatches.length) % searchMatches.length);
  };

  return (
    <div className="flex flex-col h-full bg-surface-0/90 rounded-none">
      {/* Unified Toolbar */}
      <div className="px-3.5 py-2 border-b border-border-subtle bg-surface-1/90 flex items-center justify-between gap-2.5 flex-wrap">
        <div className="flex items-center gap-2.5 flex-wrap">
          <GlassRadioGroup
            ariaLabel="行级视图模式"
            value={viewMode}
            onChange={(v) => setViewMode(v as 'side-by-side' | 'unified')}
            options={[
              { value: 'side-by-side', label: '并排视图' },
              { value: 'unified', label: '统一视图' },
            ]}
          />

          {/* Hunk Stepper */}
          <div className="inline-flex items-center border border-border-subtle bg-surface-0 rounded-[3px] overflow-hidden">
            <button
              type="button"
              disabled={hunks.length === 0}
              onClick={() => stepHunk(-1)}
              className="px-1.5 py-1 hover:bg-surface-2 disabled:opacity-40"
              title="上一处差异块"
              aria-label="上一处差异块"
            >
              <ChevronLeft className="w-3.5 h-3.5 text-ink-700" />
            </button>
            <span className="px-2 wb-mono wb-num text-[11.5px] text-ink-700 border-x border-border-subtle">
              {hunks.length > 0 ? `${activeHunkIdx >= 0 ? activeHunkIdx + 1 : 0}/${hunks.length} 块` : '0 差异'}
            </span>
            <button
              type="button"
              disabled={hunks.length === 0}
              onClick={() => stepHunk(1)}
              className="px-1.5 py-1 hover:bg-surface-2 disabled:opacity-40"
              title="下一处差异块"
              aria-label="下一处差异块"
            >
              <ChevronRight className="w-3.5 h-3.5 text-ink-700" />
            </button>
          </div>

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
              className="wb-input h-8 w-36 pl-8 pr-2 text-[12px]"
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
          {!onlyDiffs && (
            <button
              type="button"
              onClick={() => {
                setFoldUnchanged((v) => !v);
                setExpandedRegions(new Set());
              }}
              className={`wb-btn-secondary h-7 px-2 text-[11.5px] inline-flex items-center gap-1 ${
                foldUnchanged ? 'is-active' : ''
              }`}
              title="折叠未变更段落与上下文"
            >
              {foldUnchanged ? (
                <UnfoldVertical className="w-3.5 h-3.5" />
              ) : (
                <FoldVertical className="w-3.5 h-3.5" />
              )}
              <span>{foldUnchanged ? '已折叠未变更' : '折叠未变更'}</span>
            </button>
          )}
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
            <span>高亮</span>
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
            <span>换行</span>
          </button>
        </div>
      </div>

      {previewTruncated && (
        <div className="px-3.5 py-1.5 text-[12px] bg-danger-soft/55 border-b border-danger-line text-danger">
          预览仅展示前 {rows.length} 行（总计 {totalRows ?? rows.length} 行），完整差异均已在差异检视抽屉统计。
        </div>
      )}

      {/* Content + Right-Edge Overview Minimap */}
      <div className="flex-1 min-h-0 flex">
        <div ref={containerRef} className={`flex-1 min-w-0 overflow-auto ${bodyFontCls}`}>
          {renderedItems.length === 0 ? (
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
                {renderedItems.map((item, idx) => {
                  if (item.kind === 'folded') {
                    return (
                      <tr key={item.id}>
                        <td colSpan={4} className="p-0">
                          <button
                            type="button"
                            onClick={() =>
                              setExpandedRegions((prev) => new Set(prev).add(item.id))
                            }
                            className="w-full px-3 py-1.5 bg-brand-50/55 hover:bg-brand-50 border-y border-border-subtle text-[11.5px] font-sans text-brand-700 flex items-center justify-center gap-2 transition-colors"
                          >
                            <UnfoldVertical className="w-3.5 h-3.5 shrink-0" />
                            <span>
                              展开 {item.hiddenCount} 行未变更文本
                              {item.targetStart != null ? `（第 ${item.targetStart} 行起）` : ''}
                            </span>
                          </button>
                        </td>
                      </tr>
                    );
                  }

                  const { row } = item;
                  const isFocused =
                    effectiveHighlight != null &&
                    (row.baselineLine === effectiveHighlight || row.targetLine === effectiveHighlight);
                  const isSearchHit = activeSearchIdx === idx;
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
                    const targetLine = row.baselineLine ?? row.targetLine;
                    if (targetLine != null) setFocusedLine(targetLine);
                    if (!clickable || !onSelectLine || targetLine == null) return;
                    onSelectLine(targetLine);
                  };
                  return (
                    <tr
                      key={`s-${item.rowIndex}`}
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
                      <td className={`w-12 px-2 py-0.5 text-right text-[12px] wb-mono wb-num text-ink-400 select-none border-r border-border-subtle ${leftBg}`}>
                        {row.baselineLine ?? ''}
                      </td>
                      <td className={`px-3 py-1 ${cellWrapCls} border-r border-border-strong text-ink-900 ${leftBg}`}>
                        {row.movedToLine && (
                          <span className="inline-flex items-center gap-0.5 mr-1.5 px-1.5 text-[11.5px] font-sans bg-brand-50 text-brand-700 border border-brand-200 rounded-[2px]">
                            <ArrowRightLeft className="w-3 h-3" />
                            移至 L{row.movedToLine}
                          </span>
                        )}
                        {renderCell(row.baselineText, row.baselineSpans, 'baseline')}
                      </td>
                      <td className={`w-12 px-2 py-0.5 text-right text-[12px] wb-mono wb-num text-ink-400 select-none border-r border-border-subtle ${rightBg}`}>
                        {row.targetLine ?? ''}
                      </td>
                      <td className={`px-3 py-1 ${cellWrapCls} text-ink-900 ${rightBg}`}>
                        {row.movedFromLine && (
                          <span className="inline-flex items-center gap-0.5 mr-1.5 px-1.5 text-[11.5px] font-sans bg-brand-50 text-brand-700 border border-brand-200 rounded-[2px]">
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
                {renderedItems.flatMap((item, idx) => {
                  if (item.kind === 'folded') {
                    return [
                      <tr key={item.id}>
                        <td colSpan={4} className="p-0">
                          <button
                            type="button"
                            onClick={() =>
                              setExpandedRegions((prev) => new Set(prev).add(item.id))
                            }
                            className="w-full px-3 py-1.5 bg-brand-50/55 hover:bg-brand-50 border-y border-border-subtle text-[11.5px] font-sans text-brand-700 flex items-center justify-center gap-2 transition-colors"
                          >
                            <UnfoldVertical className="w-3.5 h-3.5 shrink-0" />
                            <span>
                              展开 {item.hiddenCount} 行未变更文本
                              {item.targetStart != null ? `（第 ${item.targetStart} 行起）` : ''}
                            </span>
                          </button>
                        </td>
                      </tr>,
                    ];
                  }

                  const { row } = item;
                  const isFocused =
                    effectiveHighlight != null &&
                    (row.baselineLine === effectiveHighlight || row.targetLine === effectiveHighlight);
                  const isSearchHit = activeSearchIdx === idx;
                  const clickable = Boolean(onSelectLine && row.type !== 'equal');
                  const handleRowClick = () => {
                    const targetLine = row.baselineLine ?? row.targetLine;
                    if (targetLine != null) setFocusedLine(targetLine);
                    if (!clickable || !onSelectLine || targetLine == null) return;
                    onSelectLine(targetLine);
                  };
                  if (row.type === 'equal') {
                    return [
                      <tr
                        key={`eq-${item.rowIndex}`}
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
                        <td className="px-2 py-0.5 text-right text-[12px] wb-mono wb-num text-ink-400 border-r border-border-subtle">{row.baselineLine}</td>
                        <td className="px-2 py-0.5 text-right text-[12px] wb-mono wb-num text-ink-400 border-r border-border-subtle">{row.targetLine}</td>
                        <td className="px-1 py-0.5 text-center text-ink-400 border-r border-border-subtle"> </td>
                        <td className={`px-3 py-1 ${cellWrapCls} text-ink-800`}>{renderCell(row.baselineText, [], 'baseline')}</td>
                      </tr>,
                    ];
                  }
                  const out: React.ReactElement[] = [];
                  if (row.type === 'delete' || row.type === 'replace') {
                    out.push(
                      <tr
                        key={`del-${item.rowIndex}`}
                        data-focused-row={isFocused ? 'true' : undefined}
                        data-search-hit={isSearchHit ? 'true' : undefined}
                        onClick={handleRowClick}
                        className={`${showHighlight ? 'bg-danger-soft/80' : 'bg-surface-0'} ${clickable ? 'cursor-pointer' : ''} ${
                          isFocused ? 'outline outline-2 outline-brand-600 -outline-offset-2' : ''
                        }`}
                      >
                        <td className="px-2 py-0.5 text-right text-[12px] wb-mono wb-num text-danger border-r border-danger-line">{row.baselineLine}</td>
                        <td className="px-2 py-0.5 text-right text-[12px] text-ink-400 border-r border-danger-line"> </td>
                        <td className="px-1 py-0.5 text-center font-bold text-danger border-r border-danger-line">-</td>
                        <td className={`px-3 py-1 ${cellWrapCls} text-ink-900`}>{renderCell(row.baselineText, row.baselineSpans, 'baseline')}</td>
                      </tr>
                    );
                  }
                  if (row.type === 'insert' || row.type === 'replace') {
                    out.push(
                      <tr
                        key={`ins-${item.rowIndex}`}
                        data-focused-row={isFocused && row.type === 'insert' ? 'true' : undefined}
                        data-search-hit={isSearchHit && row.type === 'insert' ? 'true' : undefined}
                        onClick={handleRowClick}
                        className={`${showHighlight ? 'bg-success-soft/80' : 'bg-surface-0'} ${clickable ? 'cursor-pointer' : ''} ${
                          isFocused && row.type === 'insert' ? 'outline outline-2 outline-brand-600 -outline-offset-2' : ''
                        }`}
                      >
                        <td className="px-2 py-0.5 text-right text-[12px] text-ink-400 border-r border-success-line"> </td>
                        <td className="px-2 py-0.5 text-right text-[12px] wb-mono wb-num text-success border-r border-success-line">{row.targetLine}</td>
                        <td className="px-1 py-0.5 text-center font-bold text-success border-r border-success-line">+</td>
                        <td className={`px-3 py-1 ${cellWrapCls} text-ink-900`}>{renderCell(row.targetText, row.targetSpans, 'target')}</td>
                      </tr>
                    );
                  }
                  return out;
                })}
              </tbody>
            </table>
          )}
          {displayItems.length > renderLimit && (
            <div className="px-3.5 py-2 border-t border-border-subtle bg-surface-1 flex items-center justify-between text-[12px] font-sans text-ink-600">
              <span>
                已渐进渲染前 {renderLimit} / {displayItems.length} 项，以保持大文件流畅滚动
              </span>
              <button
                type="button"
                onClick={() => setRenderLimit((n) => Math.min(displayItems.length, n + 300))}
                className="wb-btn-secondary h-7 px-2.5 text-[12px]"
              >
                加载更多 (+{Math.min(300, displayItems.length - renderLimit)} 项)
              </button>
            </div>
          )}
        </div>

        {/* Right-Edge Diff Overview Minimap */}
        {minimapSegments.length > 0 && (
          <div
            aria-label="文本差异概览缩略图"
            className="w-3 shrink-0 border-l border-border-subtle bg-surface-1 flex flex-col py-0.5 select-none"
            title="点击快速跳转至对应行"
          >
            {minimapSegments.map((seg) => {
              const colorCls =
                seg.type === 'insert'
                  ? 'bg-success/80 hover:bg-success'
                  : seg.type === 'delete'
                    ? 'bg-danger/80 hover:bg-danger'
                    : seg.type === 'replace'
                      ? 'bg-brand-600/80 hover:bg-brand-600'
                      : 'bg-transparent hover:bg-ink-300/40';
              return (
                <button
                  key={seg.bucketIndex}
                  type="button"
                  onClick={() => jumpToLine(seg.jumpLine)}
                  title={
                    seg.type === 'equal'
                      ? `跳转至第 ${seg.jumpLine ?? 1} 行`
                      : `跳转至差异行 L${seg.jumpLine ?? 1}`
                  }
                  className={`flex-1 w-full min-h-[2px] transition-colors ${colorCls}`}
                />
              );
            })}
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
  const [proseMode, setProseMode] = useState(false);
  const [copiedPatch, setCopiedPatch] = useState(false);

  if (!payload) {
    return <div className="p-6 text-[13px] text-ink-600">缺少文本比对扩展数据</div>;
  }

  const { encoding, stats } = payload;
  const baselineName = String(result.baselineArtifact?.name || 'baseline.txt');
  const targetName = String(result.targetArtifact?.name || 'target.txt');

  const handleCopyDiff = async () => {
    const patch = buildUnifiedDiffPatch(payload.alignedRows, baselineName, targetName, 2);
    try {
      await navigator.clipboard.writeText(patch);
      setCopiedPatch(true);
      window.setTimeout(() => setCopiedPatch(false), 1800);
    } catch {
      // Clipboard denied
    }
  };

  return (
    <div className="flex flex-col h-full bg-surface-0/90 rounded-none">
      {/* Compact Metadata & Reading Style Strip */}
      <div className="px-3.5 py-2 border-b border-border-subtle bg-surface-2/75 flex items-center justify-between flex-wrap gap-3 text-[12px] text-ink-600">
        <div className="flex items-center gap-3.5 flex-wrap wb-mono">
          <span>编码: {encoding.baseline} / {encoding.target}</span>
          <span>换行: {encoding.baselineNewline} / {encoding.targetNewline}</span>
          <span className="wb-num">相似度: {Math.round((stats.similarityRatio ?? 0) * 1000) / 10}%</span>
        </div>
        <div className="flex items-center gap-2.5 flex-wrap">
          <div className="flex items-center gap-2.5 wb-num">
            <span className="text-success font-medium">+{stats.addedLines ?? 0}</span>
            <span className="text-danger font-medium">-{stats.removedLines ?? 0}</span>
            <span className="text-brand-700 font-medium">~{stats.modifiedLines ?? 0}</span>
            {(stats.movedLines ?? 0) > 0 && (
              <span className="text-ink-700 font-medium">⇄{stats.movedLines}</span>
            )}
          </div>
          <span className="text-border-strong hidden sm:inline">|</span>
          <button
            type="button"
            onClick={() => setProseMode((v) => !v)}
            className={`wb-btn-secondary h-7 px-2 text-[11.5px] inline-flex items-center gap-1 ${
              proseMode ? 'is-active' : ''
            }`}
            title="在等宽日志排版与散文条款阅读排版之间切换"
          >
            {proseMode ? <AlignLeft className="w-3.5 h-3.5" /> : <Type className="w-3.5 h-3.5" />}
            <span>{proseMode ? '条款阅读排版' : '等宽文本'}</span>
          </button>
          <button
            type="button"
            onClick={() => void handleCopyDiff()}
            className="wb-btn-secondary h-7 px-2 text-[11.5px] inline-flex items-center gap-1"
            title="复制文本差异补丁"
          >
            {copiedPatch ? (
              <>
                <Check className="w-3.5 h-3.5 text-success" />
                <span>已复制</span>
              </>
            ) : (
              <>
                <Copy className="w-3.5 h-3.5" />
                <span>复制差异</span>
              </>
            )}
          </button>
        </div>
      </div>

      <div className="flex-1 min-h-0">
        <AlignedLinesView
          rows={payload.alignedRows}
          baselineLabel={`基准文档 · ${baselineName}`}
          targetLabel={`目标文档 · ${targetName}`}
          highlightLine={highlightLine}
          previewTruncated={payload.previewTruncated}
          totalRows={payload.totalAlignedRows}
          proseMode={proseMode}
          onSelectLine={onSelectLine}
        />
      </div>
    </div>
  );
};

import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Code2,
  Columns2,
  Copy,
  Download,
  FoldVertical,
  GitBranch,
  Rows3,
  Search,
  UnfoldVertical,
  WrapText,
} from 'lucide-react';
import type { AlignedLineRow, UnifiedComparisonResult } from '../../types/unifiedCompare';
import { tokenizeCodeLine } from '../../utils/multiFormatHelpers';
import {
  buildCodeMinimapSegments,
  buildUnifiedDiffPatch,
  collectCodeDiffHunks,
  foldUnchangedCodeRows,
} from '../../utils/codeDiffHelpers';
import { GlassRadioGroup, type GlassRadioOption } from '../GlassRadioGroup';
import { renderTextWithInlineSpans } from './TextDiffViewer';

function highlightCodeLine(text: string, language: string): React.ReactNode {
  if (!text) return '\u00a0';
  const tokens = tokenizeCodeLine(text, language);
  return tokens.map((tok, idx) => {
    let cls = '';
    if (tok.kind === 'comment') cls = 'text-ink-400 italic';
    else if (tok.kind === 'string') cls = 'text-success';
    else if (tok.kind === 'number') cls = 'text-danger';
    else if (tok.kind === 'keyword') cls = 'text-brand-700 font-semibold';
    return (
      <span key={idx} className={cls}>
        {tok.text}
      </span>
    );
  });
}

const CAPABILITY_BADGE: Record<string, { label: string; cls: string }> = {
  native_ast: { label: '原生 AST 语义', cls: 'wb-badge wb-badge-success' },
  structural_parser: { label: '静态结构 + Token', cls: 'wb-badge wb-badge-brand' },
  token_text_only: { label: 'Token 语法比对', cls: 'wb-badge wb-badge-warning' },
};

const SYMBOL_STATUS_LABEL: Record<string, { badge: string; label: string; cls: string }> = {
  added: { badge: '+', label: '新增', cls: 'text-success bg-success-soft/75' },
  removed: { badge: '-', label: '删除', cls: 'text-danger bg-danger-soft/75' },
  modified: { badge: '~', label: '修改', cls: 'text-brand-700 bg-brand-50/80' },
  renamed: { badge: 'R', label: '重命名', cls: 'text-brand-700 bg-brand-50/80' },
  equal: { badge: '=', label: '一致', cls: 'text-ink-600 bg-surface-0' },
};

type CodeLayoutMode = 'split' | 'unified';

interface CodeDiffViewerProps {
  result: UnifiedComparisonResult;
  highlightLine?: number | null;
  onSelectLine?: (line: number) => void;
}

export const CodeDiffViewer: React.FC<CodeDiffViewerProps> = ({
  result,
  highlightLine,
  onSelectLine,
}) => {
  const payload = result.extensions.code?.payload;
  const rows = payload?.alignedRows || [];
  const [layoutMode, setLayoutMode] = useState<CodeLayoutMode>('split');
  const [showOutline, setShowOutline] = useState(true);
  const [onlyChangedSymbols, setOnlyChangedSymbols] = useState(false);
  const [symbolQuery, setSymbolQuery] = useState('');
  const [foldUnchanged, setFoldUnchanged] = useState(() => rows.length > 20);
  const [expandedRegions, setExpandedRegions] = useState<Set<string>>(() => new Set());
  const [ignoreWs, setIgnoreWs] = useState(false);
  const [wrapLines, setWrapLines] = useState(false);
  const [focusedLine, setFocusedLine] = useState<number | null>(null);
  const [copiedPatch, setCopiedPatch] = useState(false);

  const codeScrollRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    setFoldUnchanged((payload?.alignedRows?.length || 0) > 20);
    setExpandedRegions(new Set());
    setFocusedLine(null);
  }, [result.taskId, payload?.alignedRows?.length]);

  const effectiveHighlight = highlightLine ?? focusedLine;

  useEffect(() => {
    if (effectiveHighlight == null) return;
    const raf = window.requestAnimationFrame(() => {
      const el = codeScrollRef.current?.querySelector<HTMLElement>(
        `[data-code-line="${effectiveHighlight}"]`
      );
      el?.scrollIntoView({ block: 'center', behavior: 'smooth' });
    });
    return () => window.cancelAnimationFrame(raf);
  }, [effectiveHighlight, layoutMode, foldUnchanged, expandedRegions]);

  const changedOutlineCount = useMemo(
    () => (payload?.astOutline || []).filter((s) => s.status !== 'equal').length,
    [payload?.astOutline]
  );

  const visibleOutline = useMemo(() => {
    const list = payload?.astOutline || [];
    const q = symbolQuery.trim().toLowerCase();
    return list.filter((sym) => {
      if (onlyChangedSymbols && sym.status === 'equal') return false;
      if (!q) return true;
      return (
        sym.name.toLowerCase().includes(q) ||
        sym.kind.toLowerCase().includes(q) ||
        (sym.signature || '').toLowerCase().includes(q)
      );
    });
  }, [payload?.astOutline, onlyChangedSymbols, symbolQuery]);

  const displayItems = useMemo(
    () =>
      foldUnchangedCodeRows(rows, {
        enabled: foldUnchanged,
        contextLines: 3,
        ignoreWhitespace: ignoreWs,
        expandedRegionIds: expandedRegions,
      }),
    [rows, foldUnchanged, ignoreWs, expandedRegions]
  );

  const hunks = useMemo(() => collectCodeDiffHunks(rows, ignoreWs), [rows, ignoreWs]);
  const minimapSegments = useMemo(
    () => buildCodeMinimapSegments(rows, 100, ignoreWs),
    [rows, ignoreWs]
  );

  const lineStats = useMemo(() => {
    let added = 0;
    let removed = 0;
    let modified = 0;
    for (const r of rows) {
      if (r.type === 'insert') added += 1;
      else if (r.type === 'delete') removed += 1;
      else if (r.type === 'replace') modified += 1;
    }
    return { added, removed, modified };
  }, [rows]);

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

  if (!payload) {
    return <div className="p-6 text-[13px] text-ink-600">缺少代码比对扩展数据</div>;
  }

  const cap = CAPABILITY_BADGE[payload.analysisCapability] || CAPABILITY_BADGE.token_text_only;
  const baselineName = String(result.baselineArtifact?.name || 'baseline');
  const targetName = String(result.targetArtifact?.name || 'target');

  const jumpToLine = (line: number | null) => {
    if (line == null) return;
    setFocusedLine(line);
    onSelectLine?.(line);
    // If target line is inside a folded region, expand that region automatically.
    const containingRegion = displayItems.find(
      (item) =>
        item.kind === 'folded' &&
        rows.slice(item.startIndex, item.endIndex + 1).some(
          (r) => r.targetLine === line || r.baselineLine === line
        )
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

  const handleCopyPatch = async () => {
    const patch = buildUnifiedDiffPatch(rows, baselineName, targetName, 3);
    try {
      await navigator.clipboard.writeText(patch);
      setCopiedPatch(true);
      window.setTimeout(() => setCopiedPatch(false), 1800);
    } catch {
      // Clipboard denied
    }
  };

  const handleDownloadPatch = () => {
    const patch = buildUnifiedDiffPatch(rows, baselineName, targetName, 3);
    const blob = new Blob([patch], { type: 'text/x-diff;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${targetName.replace(/\.[^.]+$/, '') || 'changes'}.diff`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  const renderSyntaxOrSpans = (
    text: string,
    spans: AlignedLineRow['baselineSpans'],
    side: 'baseline' | 'target',
    showInlineDiff: boolean
  ) => {
    if (showInlineDiff && spans && spans.length > 0) {
      return renderTextWithInlineSpans(text, spans, side, true);
    }
    return highlightCodeLine(text, payload.language);
  };

  const layoutOptions: GlassRadioOption<CodeLayoutMode>[] = [
    {
      value: 'split',
      label: (
        <span className="inline-flex items-center gap-1">
          <Columns2 className="w-3.5 h-3.5" />
          并排
        </span>
      ),
    },
    {
      value: 'unified',
      label: (
        <span className="inline-flex items-center gap-1">
          <Rows3 className="w-3.5 h-3.5" />
          统一 Patch
        </span>
      ),
    },
  ];

  const whitespaceCls = wrapLines ? 'whitespace-pre-wrap break-all' : 'whitespace-pre';
  const hasFoldedBlocks = displayItems.some((item) => item.kind === 'folded');

  return (
    <div className="flex flex-col h-full bg-surface-0 rounded-none">
      {/* IDE Header Toolbar */}
      <div className="px-3.5 py-2 border-b border-border-subtle bg-surface-1 flex items-center justify-between flex-wrap gap-2 text-[12px]">
        <div className="flex items-center gap-2.5 flex-wrap">
          <span className="inline-flex items-center gap-1 wb-mono font-semibold uppercase text-ink-900">
            <Code2 className="w-3.5 h-3.5 text-brand-600" />
            {payload.language}
          </span>
          <span className={cap.cls}>{cap.label}</span>
          <span className="wb-mono wb-num text-[11.5px] flex items-center gap-1.5">
            <span className="text-success font-semibold">+{lineStats.added}</span>
            <span className="text-danger font-semibold">-{lineStats.removed}</span>
            {lineStats.modified > 0 && (
              <span className="text-brand-700 font-semibold">~{lineStats.modified}</span>
            )}
          </span>
          <span className="text-ink-400 hidden sm:inline">|</span>
          <GlassRadioGroup
            ariaLabel="代码对比布局"
            value={layoutMode}
            options={layoutOptions}
            onChange={setLayoutMode}
          />
        </div>

        <div className="flex items-center gap-1.5 flex-wrap">
          {/* Hunk Stepper */}
          <div className="inline-flex items-center border border-border-subtle bg-surface-0 rounded-[3px] overflow-hidden">
            <button
              type="button"
              disabled={hunks.length === 0}
              onClick={() => stepHunk(-1)}
              className="px-1.5 py-1 hover:bg-surface-2 disabled:opacity-40"
              title="上一处代码变更块"
              aria-label="上一处变更块"
            >
              <ChevronLeft className="w-3.5 h-3.5 text-ink-700" />
            </button>
            <span className="px-2 wb-mono wb-num text-[11.5px] text-ink-700 border-x border-border-subtle">
              {hunks.length > 0 ? `${activeHunkIdx >= 0 ? activeHunkIdx + 1 : 0}/${hunks.length} 块` : '0 变更'}
            </span>
            <button
              type="button"
              disabled={hunks.length === 0}
              onClick={() => stepHunk(1)}
              className="px-1.5 py-1 hover:bg-surface-2 disabled:opacity-40"
              title="下一处代码变更块"
              aria-label="下一处变更块"
            >
              <ChevronRight className="w-3.5 h-3.5 text-ink-700" />
            </button>
          </div>

          <button
            type="button"
            onClick={() => {
              setFoldUnchanged((v) => !v);
              setExpandedRegions(new Set());
            }}
            className={`wb-btn-secondary h-7 px-2 text-[11.5px] inline-flex items-center gap-1 ${
              foldUnchanged ? 'is-active' : ''
            }`}
            title="折叠未变更上下文代码行"
          >
            {foldUnchanged ? (
              <UnfoldVertical className="w-3.5 h-3.5" />
            ) : (
              <FoldVertical className="w-3.5 h-3.5" />
            )}
            <span>{foldUnchanged ? '已折叠未变更' : '折叠未变更'}</span>
          </button>

          <button
            type="button"
            role="switch"
            aria-checked={ignoreWs}
            onClick={() => setIgnoreWs((v) => !v)}
            className={`wb-switch ${ignoreWs ? 'is-on' : ''}`}
            title="视觉忽略纯空白/缩进变更"
          >
            <span className="wb-switch-knob" aria-hidden="true" />
            <span>忽略空白</span>
          </button>

          <button
            type="button"
            onClick={() => setWrapLines((v) => !v)}
            className={`wb-btn-secondary h-7 px-2 text-[11.5px] inline-flex items-center gap-1 ${
              wrapLines ? 'is-active' : ''
            }`}
            title="自动换行"
          >
            <WrapText className="w-3.5 h-3.5" />
            <span className="hidden md:inline">换行</span>
          </button>

          {payload.astOutline.length > 0 && (
            <button
              type="button"
              onClick={() => setShowOutline((v) => !v)}
              className={`wb-btn-secondary h-7 px-2 text-[11.5px] inline-flex items-center gap-1 ${
                showOutline ? 'is-active' : ''
              }`}
            >
              <GitBranch className="w-3.5 h-3.5" />
              <span>符号 ({changedOutlineCount}/{payload.astOutline.length})</span>
            </button>
          )}

          <button
            type="button"
            onClick={() => void handleCopyPatch()}
            className="wb-btn-secondary h-7 px-2 text-[11.5px] inline-flex items-center gap-1"
            title="复制标准 Git Unified Patch (.diff)"
          >
            {copiedPatch ? (
              <>
                <Check className="w-3.5 h-3.5 text-success" />
                <span>已复制</span>
              </>
            ) : (
              <>
                <Copy className="w-3.5 h-3.5" />
                <span>复制 Patch</span>
              </>
            )}
          </button>

          <button
            type="button"
            onClick={handleDownloadPatch}
            className="wb-btn-secondary h-7 px-2 text-[11.5px] inline-flex items-center gap-1"
            title="下载 .diff 补丁文件"
          >
            <Download className="w-3.5 h-3.5" />
            <span className="hidden lg:inline">.diff</span>
          </button>
        </div>
      </div>

      {payload.syntaxDegraded && (
        <div className="px-3.5 py-1.5 bg-danger-soft/65 border-b border-danger-line text-[12px] text-danger flex items-center gap-1.5">
          <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
          源码存在语法错误，AST 结构比对已按 Fail-Closed 策略降级为行/Token 比对（纯静态只读分析）。
        </div>
      )}

      {/* Body: Collapsible AST Outline + Code Diff Canvas + Right-Edge Minimap */}
      <div className="flex-1 min-h-0 flex">
        {showOutline && payload.astOutline.length > 0 && (
          <aside className="w-60 shrink-0 border-r border-border-subtle bg-surface-1/75 flex flex-col">
            <div className="p-2.5 border-b border-border-subtle space-y-2">
              <div className="flex items-center justify-between text-[12px] font-semibold text-ink-800">
                <span>AST / 符号变更大纲</span>
                <button
                  type="button"
                  role="switch"
                  aria-checked={onlyChangedSymbols}
                  onClick={() => setOnlyChangedSymbols((v) => !v)}
                  className={`wb-switch ${onlyChangedSymbols ? 'is-on' : ''}`}
                  title="仅展示有变更的符号"
                >
                  <span className="wb-switch-knob" aria-hidden="true" />
                  <span>仅变更</span>
                </button>
              </div>
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-ink-400 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                <input
                  type="text"
                  value={symbolQuery}
                  onChange={(e) => setSymbolQuery(e.target.value)}
                  placeholder="过滤函数/类/签名..."
                  className="wb-input h-7 w-full pl-8 pr-2 text-[12px]"
                />
              </div>
            </div>

            <div className="flex-1 overflow-y-auto divide-y divide-border-subtle/70">
              {visibleOutline.length === 0 ? (
                <div className="p-4 text-center text-[12px] text-ink-500">
                  当前筛选下无匹配符号
                </div>
              ) : (
                visibleOutline.map((sym, idx) => {
                  const st = SYMBOL_STATUS_LABEL[sym.status] || SYMBOL_STATUS_LABEL.equal;
                  const targetLine = sym.targetLine ?? sym.baselineLine ?? null;
                  const isActive =
                    effectiveHighlight != null &&
                    (sym.targetLine === effectiveHighlight || sym.baselineLine === effectiveHighlight);
                  return (
                    <button
                      key={`${sym.name}-${idx}`}
                      type="button"
                      title={sym.signature || sym.name}
                      onClick={() => jumpToLine(targetLine)}
                      className={`w-full text-left px-2.5 py-2 transition-colors border-l-2 ${
                        isActive
                          ? 'bg-brand-50/95 border-l-brand-600'
                          : `${st.cls} border-l-transparent hover:bg-surface-2/80`
                      }`}
                    >
                      <div className="flex items-center justify-between gap-1 text-[12px]">
                        <span className="inline-flex items-center gap-1.5 min-w-0">
                          <span className="wb-mono font-bold text-[11px] w-3.5 text-center shrink-0">
                            {st.badge}
                          </span>
                          <span className="wb-mono font-medium text-ink-900 truncate">{sym.name}</span>
                        </span>
                        <span className="wb-num text-[11.5px] text-ink-500 shrink-0">
                          L{targetLine ?? '-'}
                        </span>
                      </div>
                      {sym.signature && (
                        <div className="mt-0.5 pl-5 wb-mono text-[11.5px] text-ink-600 truncate">
                          {sym.signature}
                        </div>
                      )}
                      <div className="mt-1 pl-5 flex items-center justify-between gap-1 text-[11.5px]">
                        <span className="text-ink-500">{sym.kind} · {st.label}</span>
                        <div className="flex items-center gap-1 shrink-0">
                          {sym.controlFlowChanged && (
                            <span className="wb-badge wb-badge-danger">控制流</span>
                          )}
                          {sym.logicChanged ? (
                            <span className="wb-badge wb-badge-warning">逻辑</span>
                          ) : sym.status === 'equal' ? (
                            <CheckCircle2 className="w-3.5 h-3.5 text-success" />
                          ) : null}
                        </div>
                      </div>
                    </button>
                  );
                })
              )}
            </div>
          </aside>
        )}

        {/* Central Syntax-Highlighted Code Diff Viewport */}
        <div className="flex-1 min-w-0 flex flex-col">
          {/* File Column Header */}
          {layoutMode === 'split' ? (
            <div className="grid grid-cols-2 border-b border-border-subtle bg-surface-1/90 text-[11.5px] wb-mono text-ink-600 shrink-0">
              <div className="px-3 py-1.5 border-r border-border-subtle truncate">
                基准 · {baselineName}
              </div>
              <div className="px-3 py-1.5 truncate flex items-center justify-between gap-2">
                <span className="truncate">目标 · {targetName}</span>
                {hasFoldedBlocks && (
                  <button
                    type="button"
                    onClick={() => setFoldUnchanged(false)}
                    className="text-brand-700 hover:underline shrink-0"
                  >
                    展开全部未变更
                  </button>
                )}
              </div>
            </div>
          ) : (
            <div className="px-3 py-1.5 border-b border-border-subtle bg-surface-1/90 text-[11.5px] wb-mono text-ink-600 flex items-center justify-between gap-2 shrink-0">
              <span className="truncate">
                --- a/{baselineName} &nbsp; +++ b/{targetName}
              </span>
              {hasFoldedBlocks && (
                <button
                  type="button"
                  onClick={() => setFoldUnchanged(false)}
                  className="text-brand-700 hover:underline shrink-0"
                >
                  展开全部未变更
                </button>
              )}
            </div>
          )}

          {/* Code Rows + Right-Edge Minimap */}
          <div className="flex-1 min-h-0 flex">
            <div
              ref={codeScrollRef}
              className="flex-1 min-w-0 overflow-auto bg-surface-0 wb-mono text-[12.5px] leading-[1.6]"
            >
              {rows.length === 0 ? (
                <div className="p-8 text-center text-[12.5px] text-ink-500">
                  无可展示的代码行数据
                </div>
              ) : (
                <div className="min-w-max w-full">
                  {displayItems.map((item) => {
                    if (item.kind === 'folded') {
                      return (
                        <button
                          key={item.id}
                          type="button"
                          onClick={() =>
                            setExpandedRegions((prev) => new Set(prev).add(item.id))
                          }
                          className="w-full px-3 py-1.5 bg-brand-50/55 hover:bg-brand-50 border-y border-border-subtle text-[11.5px] text-brand-700 flex items-center justify-center gap-2 transition-colors"
                        >
                          <UnfoldVertical className="w-3.5 h-3.5 shrink-0" />
                          <span>
                            展开 {item.hiddenCount} 行未变更代码
                            {item.targetStart != null ? `（第 ${item.targetStart} 行起）` : ''}
                          </span>
                        </button>
                      );
                    }

                    const { row, effectiveType, rowIndex } = item;
                    const primaryLine = row.targetLine ?? row.baselineLine ?? rowIndex + 1;
                    const isFocused =
                      effectiveHighlight != null &&
                      (row.targetLine === effectiveHighlight ||
                        row.baselineLine === effectiveHighlight);

                    if (layoutMode === 'unified') {
                      if (effectiveType === 'replace') {
                        return (
                          <React.Fragment key={rowIndex}>
                            <div
                              data-code-line={row.baselineLine ?? undefined}
                              onClick={() => jumpToLine(primaryLine)}
                              className={`flex cursor-pointer border-l-2 bg-danger-soft/50 hover:bg-danger-soft/75 ${
                                isFocused ? 'border-l-brand-600' : 'border-l-danger'
                              }`}
                            >
                              <span className="w-11 shrink-0 px-2 text-right text-ink-400 select-none border-r border-border-subtle/60 wb-num">
                                {row.baselineLine ?? ''}
                              </span>
                              <span className="w-11 shrink-0 px-2 text-right text-ink-300 select-none border-r border-border-subtle/60 wb-num" />
                              <span className="w-5 shrink-0 text-center text-danger font-bold select-none">-</span>
                              <div className={`flex-1 px-2 text-ink-900 ${whitespaceCls}`}>
                                {renderSyntaxOrSpans(row.baselineText, row.baselineSpans, 'baseline', true)}
                              </div>
                            </div>
                            <div
                              data-code-line={row.targetLine ?? undefined}
                              onClick={() => jumpToLine(primaryLine)}
                              className={`flex cursor-pointer border-l-2 bg-success-soft/50 hover:bg-success-soft/75 ${
                                isFocused ? 'border-l-brand-600' : 'border-l-success'
                              }`}
                            >
                              <span className="w-11 shrink-0 px-2 text-right text-ink-300 select-none border-r border-border-subtle/60 wb-num" />
                              <span className="w-11 shrink-0 px-2 text-right text-ink-400 select-none border-r border-border-subtle/60 wb-num">
                                {row.targetLine ?? ''}
                              </span>
                              <span className="w-5 shrink-0 text-center text-success font-bold select-none">+</span>
                              <div className={`flex-1 px-2 text-ink-900 ${whitespaceCls}`}>
                                {renderSyntaxOrSpans(row.targetText, row.targetSpans, 'target', true)}
                              </div>
                            </div>
                          </React.Fragment>
                        );
                      }

                      const rowBg =
                        effectiveType === 'delete'
                          ? 'bg-danger-soft/50 border-l-danger'
                          : effectiveType === 'insert'
                            ? 'bg-success-soft/50 border-l-success'
                            : 'bg-surface-0 border-l-transparent';
                      const marker =
                        effectiveType === 'delete' ? '-' : effectiveType === 'insert' ? '+' : ' ';
                      const markerCls =
                        effectiveType === 'delete'
                          ? 'text-danger font-bold'
                          : effectiveType === 'insert'
                            ? 'text-success font-bold'
                            : 'text-ink-300';
                      const textToShow =
                        effectiveType === 'delete' ? row.baselineText : row.targetText;
                      const spansToShow =
                        effectiveType === 'delete' ? row.baselineSpans : row.targetSpans;
                      const side = effectiveType === 'delete' ? 'baseline' : 'target';

                      return (
                        <div
                          key={rowIndex}
                          data-code-line={primaryLine}
                          onClick={() => jumpToLine(primaryLine)}
                          className={`flex cursor-pointer border-l-2 hover:brightness-[0.98] ${
                            isFocused ? 'ring-1 ring-inset ring-brand-500 bg-brand-50/40' : rowBg
                          }`}
                        >
                          <span className="w-11 shrink-0 px-2 text-right text-ink-400 select-none border-r border-border-subtle/60 wb-num">
                            {row.baselineLine ?? ''}
                          </span>
                          <span className="w-11 shrink-0 px-2 text-right text-ink-400 select-none border-r border-border-subtle/60 wb-num">
                            {row.targetLine ?? ''}
                          </span>
                          <span className={`w-5 shrink-0 text-center select-none ${markerCls}`}>
                            {marker}
                          </span>
                          <div className={`flex-1 px-2 text-ink-900 ${whitespaceCls}`}>
                            {renderSyntaxOrSpans(
                              textToShow,
                              spansToShow,
                              side,
                              effectiveType !== 'equal'
                            )}
                          </div>
                        </div>
                      );
                    }

                    // Split View
                    const leftBg =
                      effectiveType === 'delete' || effectiveType === 'replace'
                        ? 'bg-danger-soft/50'
                        : effectiveType === 'insert'
                          ? 'bg-surface-1/70'
                          : 'bg-surface-0';
                    const rightBg =
                      effectiveType === 'insert' || effectiveType === 'replace'
                        ? 'bg-success-soft/50'
                        : effectiveType === 'delete'
                          ? 'bg-surface-1/70'
                          : 'bg-surface-0';

                    return (
                      <div
                        key={rowIndex}
                        data-code-line={primaryLine}
                        onClick={() => jumpToLine(primaryLine)}
                        className={`grid grid-cols-2 border-b border-border-subtle/35 cursor-pointer ${
                          isFocused ? 'ring-1 ring-inset ring-brand-600' : ''
                        }`}
                      >
                        <div className={`flex min-w-0 border-r border-border-subtle ${leftBg}`}>
                          <span className="w-11 shrink-0 px-2 text-right text-ink-400 select-none border-r border-border-subtle/60 wb-num">
                            {row.baselineLine ?? ''}
                          </span>
                          <span className="w-4 shrink-0 text-center select-none text-danger font-bold">
                            {effectiveType === 'delete' || effectiveType === 'replace' ? '-' : ''}
                          </span>
                          <div className={`flex-1 min-w-0 px-2 text-ink-900 ${whitespaceCls}`}>
                            {effectiveType === 'insert'
                              ? '\u00a0'
                              : renderSyntaxOrSpans(
                                  row.baselineText,
                                  row.baselineSpans,
                                  'baseline',
                                  effectiveType === 'replace'
                                )}
                          </div>
                        </div>

                        <div className={`flex min-w-0 ${rightBg}`}>
                          <span className="w-11 shrink-0 px-2 text-right text-ink-400 select-none border-r border-border-subtle/60 wb-num">
                            {row.targetLine ?? ''}
                          </span>
                          <span className="w-4 shrink-0 text-center select-none text-success font-bold">
                            {effectiveType === 'insert' || effectiveType === 'replace' ? '+' : ''}
                          </span>
                          <div className={`flex-1 min-w-0 px-2 text-ink-900 ${whitespaceCls}`}>
                            {effectiveType === 'delete'
                              ? '\u00a0'
                              : renderSyntaxOrSpans(
                                  row.targetText,
                                  row.targetSpans,
                                  'target',
                                  effectiveType === 'replace'
                                )}
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}

              {payload.previewTruncated && (
                <div className="px-4 py-2 bg-warning-soft/60 border-t border-warning-line text-[12px] text-warning text-center">
                  代码文件较大，当前仅渲染前段预览行；完整差异与 Patch 仍可在右侧检视抽屉查看。
                </div>
              )}
            </div>

            {/* Right-Edge VS Code-Style Minimap Diff Heat Ruler */}
            {minimapSegments.length > 0 && (
              <div
                aria-label="代码差异热力缩略图"
                className="w-3.5 shrink-0 border-l border-border-subtle bg-surface-1 flex flex-col py-0.5 select-none"
                title="点击快速跳转至对应代码行"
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
                          : `跳转至变更行 L${seg.jumpLine ?? 1}`
                      }
                      className={`flex-1 w-full min-h-[2px] transition-colors ${colorCls}`}
                    />
                  );
                })}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

import React, { useMemo, useState } from 'react';
import { AlertTriangle, CheckCircle2, Code2, GitBranch, Search } from 'lucide-react';
import type { AlignedLineRow, UnifiedComparisonResult } from '../../types/unifiedCompare';
import { tokenizeCodeLine } from '../../utils/multiFormatHelpers';
import { AlignedLinesView, renderTextWithInlineSpans } from './TextDiffViewer';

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
  native_ast: { label: '原生 AST 语义比对', cls: 'wb-badge wb-badge-success' },
  structural_parser: { label: '静态结构 + Token 比对', cls: 'wb-badge wb-badge-brand' },
  token_text_only: { label: 'Token + 语法高亮文本比对', cls: 'wb-badge wb-badge-warning' },
};

const SYMBOL_STATUS_LABEL: Record<string, { label: string; cls: string }> = {
  added: { label: '新增', cls: 'text-success bg-success-soft/75' },
  removed: { label: '删除', cls: 'text-danger bg-danger-soft/75' },
  modified: { label: '修改', cls: 'text-brand-700 bg-brand-50/80' },
  renamed: { label: '重命名', cls: 'text-brand-700 bg-brand-50/80' },
  equal: { label: '一致', cls: 'text-ink-600 bg-surface-0' },
};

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
  const [showOutline, setShowOutline] = useState(true);
  const [onlyChangedSymbols, setOnlyChangedSymbols] = useState(false);
  const [symbolQuery, setSymbolQuery] = useState('');
  const [focusedLine, setFocusedLine] = useState<number | null>(null);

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

  if (!payload) {
    return <div className="p-6 text-[13px] text-ink-600">缺少代码比对扩展数据</div>;
  }

  const cap = CAPABILITY_BADGE[payload.analysisCapability] || CAPABILITY_BADGE.token_text_only;
  const effectiveHighlight = highlightLine ?? focusedLine;

  const renderSyntaxOrSpans = (
    text: string,
    spans: AlignedLineRow['baselineSpans'],
    side: 'baseline' | 'target',
    showHighlight: boolean
  ) => {
    if (showHighlight && spans && spans.length > 0) {
      return renderTextWithInlineSpans(text, spans, side, showHighlight);
    }
    return highlightCodeLine(text, payload.language);
  };

  return (
    <div className="flex flex-col h-full bg-surface-0/90 rounded-none">
      {/* Code Header Strip */}
      <div className="px-3.5 py-2 border-b border-border-subtle bg-surface-2/75 flex items-center justify-between flex-wrap gap-2 text-[12px]">
        <div className="flex items-center gap-2.5 flex-wrap">
          <span className="inline-flex items-center gap-1 wb-mono font-semibold uppercase text-ink-900">
            <Code2 className="w-3.5 h-3.5 text-brand-600" />
            {payload.language}
          </span>
          <span className={cap.cls}>{cap.label}</span>
          <span className="wb-num text-ink-600">
            Token 差异: {payload.stats.tokenChanges ?? 0} · 符号: {payload.stats.baselineSymbols ?? 0}/{payload.stats.targetSymbols ?? 0}
          </span>
        </div>

        <button
          type="button"
          onClick={() => setShowOutline((v) => !v)}
          className={`wb-btn-secondary h-7 px-2.5 text-[12px] inline-flex items-center gap-1.5 ${
            showOutline ? 'is-active' : ''
          }`}
        >
          <GitBranch className="w-3.5 h-3.5" />
          <span>符号大纲 ({changedOutlineCount}/{payload.astOutline.length})</span>
        </button>
      </div>

      {payload.syntaxDegraded && (
        <div className="px-3.5 py-1.5 bg-danger-soft/65 border-b border-danger-line text-[12px] text-danger flex items-center gap-1.5">
          <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
          源码存在语法错误，AST 结构比对已按 Fail-Closed 策略降级为行/Token 比对（静态只读分析，不会执行上传代码）。
        </div>
      )}

      {/* Body: Optional Symbol Outline + Syntax Highlighted Diff */}
      <div className="flex-1 min-h-0 flex">
        {showOutline && payload.astOutline.length > 0 && (
          <div className="w-64 shrink-0 border-r border-border-subtle bg-surface-1/70 flex flex-col">
            <div className="p-2.5 border-b border-border-subtle space-y-2">
              <div className="flex items-center justify-between text-[12px] font-semibold text-ink-800">
                <span>AST / 结构符号</span>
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
                  className="wb-input h-8 w-full pl-8 pr-2 text-[12px]"
                />
              </div>
            </div>

            <div className="flex-1 overflow-y-auto divide-y divide-border-subtle/70">
              {visibleOutline.length === 0 ? (
                <div className="p-4 text-center text-[12px] text-ink-600">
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
                      onClick={() => {
                        setFocusedLine(targetLine);
                        if (targetLine != null) onSelectLine?.(targetLine);
                      }}
                      className={`w-full text-left px-2.5 py-2 transition-colors border-l-2 ${
                        isActive
                          ? 'bg-brand-50/90 border-l-brand-600'
                          : `${st.cls} border-l-transparent hover:bg-surface-2/80`
                      }`}
                    >
                      <div className="flex items-center justify-between gap-1 text-[12px]">
                        <span className="wb-mono font-medium text-ink-900 truncate">{sym.name}</span>
                        <span className="wb-num text-[12px] text-ink-600 shrink-0">
                          L{targetLine ?? '-'}
                        </span>
                      </div>
                      {sym.signature && (
                        <div className="mt-0.5 wb-mono text-[12px] text-ink-600 truncate">
                          {sym.signature}
                        </div>
                      )}
                      <div className="mt-1 flex items-center justify-between gap-1 text-[12px]">
                        <span className="text-ink-600">{sym.kind} · {st.label}</span>
                        <div className="flex items-center gap-1 shrink-0">
                          {sym.controlFlowChanged && (
                            <span className="wb-badge wb-badge-danger">控制流</span>
                          )}
                          {sym.logicChanged ? (
                            <span className="wb-badge wb-badge-warning">逻辑变更</span>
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
          </div>
        )}

        <div className="flex-1 min-w-0">
          <AlignedLinesView
            rows={payload.alignedRows}
            baselineLabel={`基准代码 · ${String(result.baselineArtifact?.name || 'baseline')}`}
            targetLabel={`目标代码 · ${String(result.targetArtifact?.name || 'target')}`}
            highlightLine={effectiveHighlight}
            previewTruncated={payload.previewTruncated}
            onSelectLine={(line) => {
              setFocusedLine(line);
              onSelectLine?.(line);
            }}
            renderCodeText={renderSyntaxOrSpans}
          />
        </div>
      </div>
    </div>
  );
};

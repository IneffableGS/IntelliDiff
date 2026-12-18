import React, { useMemo, useState } from 'react';
import { Code2, GitBranch, AlertTriangle, CheckCircle2 } from 'lucide-react';
import type { AlignedLineRow, UnifiedComparisonResult } from '../../types/unifiedCompare';
import { AlignedLinesView, renderTextWithInlineSpans } from './TextDiffViewer';

const KEYWORDS = new Set([
  'def', 'async', 'await', 'class', 'return', 'if', 'elif', 'else', 'for', 'while', 'try', 'except', 'finally', 'import', 'from', 'as', 'with', 'pass', 'raise', 'yield', 'lambda', 'None', 'True', 'False',
  'function', 'const', 'let', 'var', 'export', 'default', 'interface', 'type', 'enum', 'extends', 'implements', 'new', 'throw', 'catch', 'switch', 'case', 'break', 'continue', 'public', 'private', 'protected', 'static', 'final', 'void', 'int', 'string', 'boolean', 'struct', 'fn', 'pub', 'impl', 'match', 'use', 'mod', 'func', 'package', 'defer', 'go',
  'SELECT', 'FROM', 'WHERE', 'JOIN', 'LEFT', 'RIGHT', 'INNER', 'ON', 'GROUP', 'BY', 'ORDER', 'HAVING', 'INSERT', 'INTO', 'VALUES', 'UPDATE', 'SET', 'DELETE', 'CREATE', 'ALTER', 'DROP', 'TABLE', 'INDEX', 'VIEW', 'AND', 'OR', 'NOT', 'AS', 'CASE', 'WHEN', 'THEN', 'END',
]);

const HIGHLIGHT_RE = /("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|\/\/.*$|#.*$|--.*$|\b\d+(?:\.\d+)?\b|\b[A-Za-z_][A-Za-z0-9_]*\b)/g;

function highlightCodeLine(text: string): React.ReactNode {
  if (!text) return '\u00a0';
  const nodes: React.ReactNode[] = [];
  let last = 0;
  let m: RegExpExecArray | null;
  HIGHLIGHT_RE.lastIndex = 0;
  let idx = 0;
  while ((m = HIGHLIGHT_RE.exec(text)) !== null) {
    if (m.index > last) {
      nodes.push(<span key={`t-${idx++}`}>{text.slice(last, m.index)}</span>);
    }
    const tok = m[0];
    let cls = '';
    if (tok.startsWith('//') || tok.startsWith('#') || tok.startsWith('--')) {
      cls = 'text-slate-400 italic';
    } else if (tok.startsWith('"') || tok.startsWith("'") || tok.startsWith('`')) {
      cls = 'text-emerald-700';
    } else if (/^\d/.test(tok)) {
      cls = 'text-amber-700';
    } else if (KEYWORDS.has(tok) || KEYWORDS.has(tok.toUpperCase())) {
      cls = 'text-[#2563eb] font-semibold';
    }
    nodes.push(
      <span key={`k-${idx++}`} className={cls}>
        {tok}
      </span>
    );
    last = m.index + tok.length;
  }
  if (last < text.length) {
    nodes.push(<span key={`tail-${idx}`}>{text.slice(last)}</span>);
  }
  return nodes;
}

const CAPABILITY_BADGE: Record<string, { label: string; cls: string }> = {
  native_ast: { label: '原生 AST 语义比对', cls: 'text-emerald-800 bg-emerald-50 border-emerald-200' },
  structural_parser: { label: '静态结构 + Token 比对', cls: 'text-blue-800 bg-blue-50 border-blue-200' },
  token_text_only: { label: 'Token + 语法高亮文本比对', cls: 'text-amber-900 bg-amber-50 border-amber-200' },
};

interface CodeDiffViewerProps {
  result: UnifiedComparisonResult;
  highlightLine?: number | null;
}

export const CodeDiffViewer: React.FC<CodeDiffViewerProps> = ({ result, highlightLine }) => {
  const payload = result.extensions.code?.payload;
  const [showOutline, setShowOutline] = useState(true);
  const [focusedLine, setFocusedLine] = useState<number | null>(null);

  const changedOutlineCount = useMemo(
    () => (payload?.astOutline || []).filter((s) => s.status !== 'equal').length,
    [payload?.astOutline]
  );

  if (!payload) {
    return <div className="p-6 text-[13px] text-slate-500">缺少代码比对扩展数据</div>;
  }

  const cap = CAPABILITY_BADGE[payload.analysisCapability] || CAPABILITY_BADGE.token_text_only;
  const effectiveHighlight = highlightLine ?? focusedLine;

  const renderSyntaxOrSpans = (
    text: string,
    spans: AlignedLineRow['baselineSpans'],
    side: 'baseline' | 'target'
  ) => {
    if (spans && spans.length > 0) {
      return renderTextWithInlineSpans(text, spans, side);
    }
    return highlightCodeLine(text);
  };

  return (
    <div className="flex flex-col h-full bg-white rounded-none">
      {/* Code Header Strip */}
      <div className="px-3.5 py-2 border-b border-slate-200 bg-slate-50 flex items-center justify-between flex-wrap gap-2 text-[12px]">
        <div className="flex items-center gap-2.5 flex-wrap">
          <span className="inline-flex items-center gap-1 font-mono font-semibold uppercase text-slate-800">
            <Code2 className="w-3.5 h-3.5 text-[#2563eb]" />
            {payload.language}
          </span>
          <span className={`px-1.5 py-0.5 border rounded-[2px] font-medium ${cap.cls}`}>
            {cap.label}
          </span>
          <span className="font-mono tabular-nums text-slate-600">
            Token 差异: {payload.stats.tokenChanges ?? 0} · 符号: {payload.stats.baselineSymbols ?? 0}/{payload.stats.targetSymbols ?? 0}
          </span>
        </div>

        <button
          type="button"
          onClick={() => setShowOutline((v) => !v)}
          className="inline-flex items-center gap-1.5 px-2.5 py-1 border border-slate-200 bg-white hover:bg-slate-100 text-slate-700 rounded-[3px] transition-colors"
        >
          <GitBranch className="w-3.5 h-3.5" />
          符号大纲 ({changedOutlineCount}/{payload.astOutline.length})
        </button>
      </div>

      {payload.syntaxDegraded && (
        <div className="px-3.5 py-1.5 bg-amber-50 border-b border-amber-200 text-[12px] text-amber-900 flex items-center gap-1.5">
          <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
          源码存在语法错误，AST 结构比对已按 Fail-Closed 策略降级为行/Token 比对（静态只读分析，不会执行上传代码）。
        </div>
      )}

      {/* Body: Optional Symbol Outline + Syntax Highlighted Diff */}
      <div className="flex-1 min-h-0 flex">
        {showOutline && payload.astOutline.length > 0 && (
          <div className="w-64 shrink-0 border-r border-slate-200 bg-slate-50/40 overflow-y-auto">
            <div className="px-3 py-2 border-b border-slate-200 text-[12px] font-semibold text-slate-700">
              AST / 结构符号变更
            </div>
            <div className="divide-y divide-slate-100">
              {payload.astOutline.map((sym, idx) => {
                const statusColor =
                  sym.status === 'added'
                    ? 'text-emerald-700 bg-emerald-50'
                    : sym.status === 'removed'
                      ? 'text-red-700 bg-red-50'
                      : sym.status === 'modified' || sym.status === 'renamed'
                        ? 'text-blue-700 bg-blue-50'
                        : 'text-slate-500 bg-white';
                return (
                  <button
                    key={idx}
                    type="button"
                    onClick={() => setFocusedLine(sym.targetLine ?? sym.baselineLine ?? null)}
                    className={`w-full text-left px-2.5 py-2 hover:bg-slate-100/70 transition-colors ${statusColor}`}
                  >
                    <div className="flex items-center justify-between gap-1 text-[12px]">
                      <span className="font-mono font-medium truncate">{sym.name}</span>
                      <span className="font-mono text-[12px] opacity-75 shrink-0">
                        L{sym.targetLine ?? sym.baselineLine ?? '-'}
                      </span>
                    </div>
                    <div className="mt-0.5 flex items-center justify-between text-[12px] opacity-80">
                      <span>{sym.kind} · {sym.status}</span>
                      {sym.logicChanged ? (
                        <span className="text-amber-800 font-semibold">逻辑变更</span>
                      ) : (
                        <CheckCircle2 className="w-3 h-3 text-emerald-600" />
                      )}
                    </div>
                  </button>
                );
              })}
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
            renderCodeText={renderSyntaxOrSpans}
          />
        </div>
      </div>
    </div>
  );
};

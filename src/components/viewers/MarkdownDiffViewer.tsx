import React, { useEffect, useMemo, useRef, useState } from 'react';
import { FileText, ListTree, Eye, ShieldCheck } from 'lucide-react';
import type { UnifiedComparisonResult } from '../../types/unifiedCompare';
import { AlignedLinesView } from './TextDiffViewer';

interface MarkdownDiffViewerProps {
  result: UnifiedComparisonResult;
  highlightLine?: number | null;
}

function wrapSandboxedHtml(bodyHtml: string): string {
  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline';" />
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; font-size: 13px; line-height: 1.65; color: #0f172a; margin: 0; padding: 14px 16px; background: #ffffff; }
  h1,h2,h3,h4,h5,h6 { color: #0f172a; margin: 14px 0 8px; line-height: 1.35; border-bottom: 1px solid #e2e8f0; padding-bottom: 4px; }
  h1 { font-size: 19px; } h2 { font-size: 16px; } h3 { font-size: 14px; }
  p { margin: 8px 0; }
  pre { background: #f8fafc; border: 1px solid #e2e8f0; padding: 10px; overflow-x: auto; font-family: ui-monospace, monospace; font-size: 12px; }
  code { background: #f1f5f9; padding: 1px 4px; font-family: ui-monospace, monospace; font-size: 12px; }
  pre code { background: transparent; padding: 0; }
  blockquote { border-left: 3px solid #2563eb; margin: 8px 0; padding: 4px 12px; background: #f8fafc; color: #334155; }
  table { border-collapse: collapse; width: 100%; margin: 10px 0; font-size: 12px; }
  th, td { border: 1px solid #cbd5e1; padding: 5px 8px; text-align: left; }
  th { background: #f1f5f9; font-weight: 600; }
  ul, ol { padding-left: 20px; margin: 6px 0; }
  .md-blocked-asset, .md-blocked-link { display: inline-block; background: #fef2f2; color: #991b1b; border: 1px solid #fecaca; padding: 1px 5px; font-size: 11px; }
  .md-ext-img, .md-local-img { display: inline-block; background: #f8fafc; color: #475569; border: 1px solid #cbd5e1; padding: 2px 6px; font-size: 11px; }
</style>
</head>
<body>${bodyHtml}</body>
</html>`;
}

const NODE_STATUS_STYLE: Record<string, { label: string; cls: string }> = {
  added: { label: '新增', cls: 'bg-emerald-50/70 text-emerald-900' },
  removed: { label: '删除', cls: 'bg-red-50/70 text-red-900' },
  modified: { label: '内容变更', cls: 'bg-blue-50/60 text-blue-900' },
  moved: { label: '移动', cls: 'bg-slate-100 text-slate-800' },
  source_only_changed: { label: '仅源码格式变更', cls: 'bg-amber-50/70 text-amber-900' },
  equal: { label: '一致', cls: 'bg-white text-slate-700' },
};

export const MarkdownDiffViewer: React.FC<MarkdownDiffViewerProps> = ({ result, highlightLine }) => {
  const payload = result.extensions.markdown?.payload;
  const [tab, setTab] = useState<'structural' | 'rendered' | 'source'>('structural');
  const [onlyDiffNodes, setOnlyDiffNodes] = useState(false);
  const contentRef = useRef<HTMLDivElement | null>(null);

  const visibleNodes = useMemo(() => {
    const nodes = payload?.structuralNodes || [];
    return onlyDiffNodes ? nodes.filter((n) => n.status !== 'equal') : nodes;
  }, [payload?.structuralNodes, onlyDiffNodes]);

  useEffect(() => {
    if (highlightLine == null || tab !== 'structural') return;
    const raf = window.requestAnimationFrame(() => {
      const el = contentRef.current?.querySelector<HTMLElement>('[data-focused-node="true"]');
      el?.scrollIntoView({ block: 'center', behavior: 'smooth' });
    });
    return () => window.cancelAnimationFrame(raf);
  }, [highlightLine, tab, visibleNodes]);

  const baselineDoc = useMemo(() => wrapSandboxedHtml(payload?.safeHtml?.baseline || ''), [payload?.safeHtml?.baseline]);
  const targetDoc = useMemo(() => wrapSandboxedHtml(payload?.safeHtml?.target || ''), [payload?.safeHtml?.target]);

  if (!payload) {
    return <div className="p-6 text-[13px] text-slate-500">缺少 Markdown 比对扩展数据</div>;
  }

  return (
    <div className="flex flex-col h-full bg-white rounded-none">
      {/* Mode Tabs & Layer Distinction Banner */}
      <div className="px-3.5 py-2 border-b border-slate-200 bg-slate-50 flex items-center justify-between flex-wrap gap-2">
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => setTab('structural')}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 text-[12px] font-medium border rounded-[3px] transition-colors ${
              tab === 'structural'
                ? 'bg-[#2563eb] text-white border-[#2563eb]'
                : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-100'
            }`}
          >
            <ListTree className="w-3.5 h-3.5" />
            AST 结构对比 ({payload.structuralNodes.length})
          </button>
          <button
            type="button"
            onClick={() => setTab('rendered')}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 text-[12px] font-medium border rounded-[3px] transition-colors ${
              tab === 'rendered'
                ? 'bg-[#2563eb] text-white border-[#2563eb]'
                : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-100'
            }`}
          >
            <Eye className="w-3.5 h-3.5" />
            安全渲染预览
          </button>
          <button
            type="button"
            onClick={() => setTab('source')}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 text-[12px] font-medium border rounded-[3px] transition-colors ${
              tab === 'source'
                ? 'bg-[#2563eb] text-white border-[#2563eb]'
                : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-100'
            }`}
          >
            <FileText className="w-3.5 h-3.5" />
            源码行级对比
          </button>
        </div>

        <div className="flex items-center gap-3 text-[12px] text-slate-600">
          <span className="font-mono">
            源码: {payload.sourceIdentical ? '一致' : '有差异'} · 渲染文本: {payload.renderedIdentical ? '一致' : '有差异'}
          </span>
          <span className="inline-flex items-center gap-1 text-emerald-700 font-medium">
            <ShieldCheck className="w-3.5 h-3.5" />
            沙箱防 XSS
          </span>
        </div>
      </div>

      {tab === 'structural' && (
        <div className="px-3.5 py-1.5 border-b border-slate-200 bg-white flex items-center justify-between text-[12px] text-slate-600">
          <span>
            已过滤危险脚本/事件: {payload.sanitization.baselineBlockedXss + payload.sanitization.targetBlockedXss} 处 · 外链图片默认不自动加载
          </span>
          <label className="inline-flex items-center gap-1.5 cursor-pointer select-none">
            <input
              type="checkbox"
              checked={onlyDiffNodes}
              onChange={(e) => setOnlyDiffNodes(e.target.checked)}
              className="accent-[#2563eb]"
            />
            仅显示变更块
          </label>
        </div>
      )}

      {/* Main Content */}
      <div ref={contentRef} className="flex-1 min-h-0 overflow-auto">
        {tab === 'source' ? (
          <AlignedLinesView
            rows={payload.sourceAlignedRows}
            baselineLabel={`基准 Markdown · ${String(result.baselineArtifact?.name || 'baseline.md')}`}
            targetLabel={`目标 Markdown · ${String(result.targetArtifact?.name || 'target.md')}`}
            highlightLine={highlightLine}
          />
        ) : tab === 'rendered' ? (
          <div className="grid grid-cols-1 xl:grid-cols-2 h-full divide-y xl:divide-y-0 xl:divide-x divide-slate-200">
            <div className="flex flex-col h-full min-h-[420px]">
              <div className="px-3 py-1.5 bg-slate-100 border-b border-slate-200 text-[12px] font-medium text-slate-700">
                基准安全渲染 · {String(result.baselineArtifact?.name || 'baseline.md')}
              </div>
              <iframe
                title="基准 Markdown 安全渲染"
                sandbox=""
                srcDoc={baselineDoc}
                className="flex-1 w-full border-0 bg-white"
              />
            </div>
            <div className="flex flex-col h-full min-h-[420px]">
              <div className="px-3 py-1.5 bg-slate-100 border-b border-slate-200 text-[12px] font-medium text-slate-700">
                目标安全渲染 · {String(result.targetArtifact?.name || 'target.md')}
              </div>
              <iframe
                title="目标 Markdown 安全渲染"
                sandbox=""
                srcDoc={targetDoc}
                className="flex-1 w-full border-0 bg-white"
              />
            </div>
          </div>
        ) : (
          <table className="w-full border-collapse text-[12px]">
            <thead className="sticky top-0 z-10 bg-slate-100 border-b border-slate-200 text-[12px] text-slate-600">
              <tr>
                <th className="px-3 py-2 text-left border-r border-slate-200 w-28">状态</th>
                <th className="px-3 py-2 text-left border-r border-slate-200 w-28">块类型</th>
                <th className="px-3 py-2 text-left border-r border-slate-200 w-1/5">章节路径 / 行号</th>
                <th className="px-3 py-2 text-left border-r border-slate-200">基准内容</th>
                <th className="px-3 py-2 text-left">目标内容</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {visibleNodes.map((node, idx) => {
                const st = NODE_STATUS_STYLE[node.status] || NODE_STATUS_STYLE.equal;
                const isHl =
                  highlightLine != null &&
                  (node.baselineLine === highlightLine || node.targetLine === highlightLine);
                return (
                  <tr
                    key={idx}
                    data-focused-node={isHl ? 'true' : undefined}
                    className={`${st.cls} ${isHl ? 'outline outline-2 outline-[#2563eb] -outline-offset-2' : ''}`}
                  >
                    <td className="px-3 py-1.5 border-r border-slate-200 text-[12px] font-medium whitespace-nowrap">
                      {st.label}
                    </td>
                    <td className="px-3 py-1.5 border-r border-slate-200 font-mono text-[12px] whitespace-nowrap">
                      {node.nodeType}
                    </td>
                    <td className="px-3 py-1.5 border-r border-slate-200 text-[12px]">
                      <div className="font-medium text-slate-800">{node.sectionPath}</div>
                      <div className="font-mono text-[12px] text-slate-500 tabular-nums">
                        L{node.baselineLine ?? '-'} → L{node.targetLine ?? '-'}
                      </div>
                    </td>
                    <td className="px-3 py-1.5 border-r border-slate-200 whitespace-pre-wrap break-words text-slate-800">
                      {node.baselineText || '—'}
                    </td>
                    <td className="px-3 py-1.5 whitespace-pre-wrap break-words text-slate-800">
                      {node.targetText || '—'}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
};

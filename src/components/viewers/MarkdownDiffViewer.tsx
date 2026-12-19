import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Eye, FileText, ListTree, Search, ShieldCheck } from 'lucide-react';
import type { UnifiedComparisonResult } from '../../types/unifiedCompare';
import { GlassRadioGroup, type GlassRadioOption } from '../GlassRadioGroup';
import { AlignedLinesView } from './TextDiffViewer';

interface MarkdownDiffViewerProps {
  result: UnifiedComparisonResult;
  highlightLine?: number | null;
  onSelectLine?: (line: number) => void;
}

type MarkdownTab = 'structural' | 'rendered' | 'source';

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
  .md-blocked-asset, .md-blocked-link { display: inline-block; background: #fef2f2; color: #b91c1c; border: 1px solid #fecaca; padding: 1px 5px; font-size: 12px; }
  .md-ext-img, .md-local-img { display: inline-block; background: #f8fafc; color: #475569; border: 1px solid #cbd5e1; padding: 2px 6px; font-size: 12px; }
</style>
</head>
<body>${bodyHtml}</body>
</html>`;
}

const NODE_STATUS_STYLE: Record<string, { label: string; rowCls: string; badgeCls: string }> = {
  added: {
    label: '新增',
    rowCls: 'bg-success-soft/55 text-ink-900',
    badgeCls: 'wb-badge wb-badge-success',
  },
  removed: {
    label: '删除',
    rowCls: 'bg-danger-soft/60 text-ink-900',
    badgeCls: 'wb-badge wb-badge-danger',
  },
  modified: {
    label: '内容变更',
    rowCls: 'bg-brand-50/60 text-ink-900',
    badgeCls: 'wb-badge wb-badge-brand',
  },
  moved: {
    label: '移动',
    rowCls: 'bg-surface-1 text-ink-800',
    badgeCls: 'wb-badge',
  },
  source_only_changed: {
    label: '仅源码格式',
    rowCls: 'bg-surface-1/80 text-ink-800',
    badgeCls: 'wb-badge wb-badge-warning',
  },
  equal: {
    label: '一致',
    rowCls: 'bg-surface-0 text-ink-700',
    badgeCls: 'wb-badge',
  },
};

export const MarkdownDiffViewer: React.FC<MarkdownDiffViewerProps> = ({
  result,
  highlightLine,
  onSelectLine,
}) => {
  const payload = result.extensions.markdown?.payload;
  const [tab, setTab] = useState<MarkdownTab>('structural');
  const [onlyDiffNodes, setOnlyDiffNodes] = useState(false);
  const [nodeSearch, setNodeSearch] = useState('');
  const contentRef = useRef<HTMLDivElement | null>(null);

  const visibleNodes = useMemo(() => {
    const nodes = payload?.structuralNodes || [];
    const q = nodeSearch.trim().toLowerCase();
    return nodes.filter((n) => {
      if (onlyDiffNodes && n.status === 'equal') return false;
      if (!q) return true;
      return (
        n.sectionPath.toLowerCase().includes(q) ||
        n.nodeType.toLowerCase().includes(q) ||
        n.baselineText.toLowerCase().includes(q) ||
        n.targetText.toLowerCase().includes(q)
      );
    });
  }, [payload?.structuralNodes, onlyDiffNodes, nodeSearch]);

  useEffect(() => {
    if (highlightLine == null || tab !== 'structural') return;
    const raf = window.requestAnimationFrame(() => {
      const el = contentRef.current?.querySelector<HTMLElement>('[data-focused-node="true"]');
      el?.scrollIntoView({ block: 'center', behavior: 'smooth' });
    });
    return () => window.cancelAnimationFrame(raf);
  }, [highlightLine, tab, visibleNodes]);

  const baselineDoc = useMemo(
    () => wrapSandboxedHtml(payload?.safeHtml?.baseline || ''),
    [payload?.safeHtml?.baseline]
  );
  const targetDoc = useMemo(
    () => wrapSandboxedHtml(payload?.safeHtml?.target || ''),
    [payload?.safeHtml?.target]
  );

  if (!payload) {
    return <div className="p-6 text-[13px] text-ink-500">缺少 Markdown 比对扩展数据</div>;
  }

  const tabOptions: GlassRadioOption<MarkdownTab>[] = [
    {
      value: 'structural',
      label: (
        <span className="inline-flex items-center gap-1.5">
          <ListTree className="w-3.5 h-3.5" />
          AST 结构对比 ({payload.structuralNodes.length})
        </span>
      ),
    },
    {
      value: 'rendered',
      label: (
        <span className="inline-flex items-center gap-1.5">
          <Eye className="w-3.5 h-3.5" />
          安全渲染预览
        </span>
      ),
    },
    {
      value: 'source',
      label: (
        <span className="inline-flex items-center gap-1.5">
          <FileText className="w-3.5 h-3.5" />
          源码行级对比
        </span>
      ),
    },
  ];

  const baseHeadingsCount = payload.headings?.baseline?.length ?? 0;
  const targHeadingsCount = payload.headings?.target?.length ?? 0;
  const blockedXssCount =
    (payload.sanitization?.baselineBlockedXss ?? 0) + (payload.sanitization?.targetBlockedXss ?? 0);

  return (
    <div className="flex flex-col h-full bg-surface-0 rounded-none">
      {/* Mode Tabs & Layer Distinction Banner */}
      <div className="px-3.5 py-2 border-b border-border-subtle bg-surface-1 flex items-center justify-between flex-wrap gap-2.5">
        <GlassRadioGroup
          ariaLabel="Markdown 对比视图切换"
          value={tab}
          options={tabOptions}
          onChange={setTab}
        />

        <div className="flex items-center gap-3 flex-wrap text-[12px] text-ink-600">
          <span className="wb-mono wb-num">
            源码:{' '}
            <strong className={payload.sourceIdentical ? 'text-success' : 'text-danger'}>
              {payload.sourceIdentical ? '一致' : '有差异'}
            </strong>
            {' · '}渲染文本:{' '}
            <strong className={payload.renderedIdentical ? 'text-success' : 'text-danger'}>
              {payload.renderedIdentical ? '一致' : '有差异'}
            </strong>
          </span>
          <span className="wb-badge wb-badge-success inline-flex items-center gap-1">
            <ShieldCheck className="w-3.5 h-3.5" />
            沙箱防 XSS
          </span>
        </div>
      </div>

      {tab === 'structural' && (
        <div className="px-3.5 py-2 border-b border-border-subtle bg-surface-0 flex items-center justify-between flex-wrap gap-2.5 text-[12px] text-ink-600">
          <div className="flex items-center gap-3 flex-wrap">
            <span className="wb-mono wb-num">
              标题层级: {baseHeadingsCount} / {targHeadingsCount}
            </span>
            <span>
              已过滤危险脚本/事件:{' '}
              <strong className="wb-mono wb-num text-ink-900">{blockedXssCount}</strong> 处 · 外链图片默认拦截
            </span>
          </div>

          <div className="flex items-center gap-3 flex-wrap">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-ink-400 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                type="text"
                value={nodeSearch}
                onChange={(e) => setNodeSearch(e.target.value)}
                placeholder="筛选章节或块内容..."
                className="wb-input h-7 pl-8 pr-2.5 text-[12px] w-48"
              />
            </div>

            <button
                type="button"
                role="switch"
                aria-checked={onlyDiffNodes}
                onClick={() => setOnlyDiffNodes((v) => !v)}
                className={`wb-switch ${onlyDiffNodes ? 'is-on' : ''}`}
              >
                <span className="wb-switch-knob" aria-hidden="true" />
                <span>仅变更块</span>
              </button>
          </div>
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
            onSelectLine={onSelectLine}
          />
        ) : tab === 'rendered' ? (
          <div className="grid grid-cols-1 xl:grid-cols-2 h-full divide-y xl:divide-y-0 xl:divide-x divide-border-subtle">
            <div className="flex flex-col h-full min-h-[420px]">
              <div className="px-3 py-1.5 bg-surface-1 border-b border-border-subtle text-[12px] font-medium text-ink-800 truncate">
                基准安全渲染 · {String(result.baselineArtifact?.name || 'baseline.md')}
              </div>
              <iframe
                title="基准 Markdown 安全渲染"
                sandbox=""
                srcDoc={baselineDoc}
                className="flex-1 w-full border-0 bg-surface-0"
              />
            </div>
            <div className="flex flex-col h-full min-h-[420px]">
              <div className="px-3 py-1.5 bg-surface-1 border-b border-border-subtle text-[12px] font-medium text-ink-800 truncate">
                目标安全渲染 · {String(result.targetArtifact?.name || 'target.md')}
              </div>
              <iframe
                title="目标 Markdown 安全渲染"
                sandbox=""
                srcDoc={targetDoc}
                className="flex-1 w-full border-0 bg-surface-0"
              />
            </div>
          </div>
        ) : (
          <table className="w-full border-collapse text-[12px]">
            <thead className="sticky top-0 z-10 bg-surface-1 border-b border-border-subtle text-[12px] text-ink-600">
              <tr>
                <th className="px-3 py-2 text-left border-r border-border-subtle w-28">状态</th>
                <th className="px-3 py-2 text-left border-r border-border-subtle w-28">块类型</th>
                <th className="px-3 py-2 text-left border-r border-border-subtle w-1/5">章节路径 / 行号</th>
                <th className="px-3 py-2 text-left border-r border-border-subtle">基准内容</th>
                <th className="px-3 py-2 text-left">目标内容</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border-subtle/60">
              {visibleNodes.length === 0 ? (
                <tr>
                  <td colSpan={5} className="p-8 text-center text-[12px] text-ink-500">
                    当前筛选条件下无匹配的 Markdown 结构块
                  </td>
                </tr>
              ) : (
                visibleNodes.map((node, idx) => {
                  const st = NODE_STATUS_STYLE[node.status] || NODE_STATUS_STYLE.equal;
                  const isHl =
                    highlightLine != null &&
                    (node.baselineLine === highlightLine || node.targetLine === highlightLine);
                  const clickLine = node.baselineLine ?? node.targetLine;
                  return (
                    <tr
                      key={idx}
                      data-focused-node={isHl ? 'true' : undefined}
                      onClick={() => {
                        if (onSelectLine && clickLine != null && node.status !== 'equal') {
                          onSelectLine(clickLine);
                        }
                      }}
                      className={`${st.rowCls} ${
                        onSelectLine && clickLine != null && node.status !== 'equal'
                          ? 'cursor-pointer hover:brightness-[0.98]'
                          : ''
                      } ${isHl ? 'outline outline-2 outline-brand-600 -outline-offset-2' : ''}`}
                    >
                      <td className="px-3 py-1.5 border-r border-border-subtle whitespace-nowrap">
                        <span className={st.badgeCls}>{st.label}</span>
                      </td>
                      <td className="px-3 py-1.5 border-r border-border-subtle wb-mono text-[12px] whitespace-nowrap text-ink-700">
                        {node.nodeType}
                      </td>
                      <td className="px-3 py-1.5 border-r border-border-subtle text-[12px]">
                        <div className="font-medium text-ink-900">{node.sectionPath}</div>
                        <div className="wb-mono wb-num text-[12px] text-ink-500">
                          L{node.baselineLine ?? '-'} → L{node.targetLine ?? '-'}
                        </div>
                      </td>
                      <td className="px-3 py-1.5 border-r border-border-subtle whitespace-pre-wrap break-words text-ink-800">
                        {node.baselineText || '—'}
                      </td>
                      <td className="px-3 py-1.5 whitespace-pre-wrap break-words text-ink-800">
                        {node.targetText || '—'}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
};

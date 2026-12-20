import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  BookOpen,
  Check,
  Copy,
  Eye,
  FileText,
  LayoutList,
  ListTree,
  Search,
  ShieldCheck,
  Table2,
} from 'lucide-react';
import type { UnifiedComparisonResult } from '../../types/unifiedCompare';
import {
  buildMarkdownChangeDigest,
  buildMarkdownSectionOutline,
} from '../../utils/stage3DiffHelpers';
import { GlassRadioGroup, type GlassRadioOption } from '../GlassRadioGroup';
import { AlignedLinesView } from './TextDiffViewer';

interface MarkdownDiffViewerProps {
  result: UnifiedComparisonResult;
  highlightLine?: number | null;
  onSelectLine?: (line: number) => void;
}

type MarkdownTab = 'structural' | 'rendered' | 'source';
type StructuralStyle = 'stream' | 'table';

function wrapSandboxedHtml(bodyHtml: string): string {
  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline';" />
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; font-size: 13.5px; line-height: 1.7; color: #0f172a; margin: 0; padding: 18px 22px; background: #ffffff; max-width: 78ch; }
  h1,h2,h3,h4,h5,h6 { color: #0f172a; margin: 16px 0 8px; line-height: 1.35; border-bottom: 1px solid #e2e8f0; padding-bottom: 4px; }
  h1 { font-size: 20px; } h2 { font-size: 16.5px; } h3 { font-size: 14.5px; }
  p { margin: 8px 0; }
  pre { background: #f8fafc; border: 1px solid #e2e8f0; padding: 10px 12px; overflow-x: auto; font-family: ui-monospace, monospace; font-size: 12px; border-radius: 3px; }
  code { background: #f1f5f9; padding: 1px 4px; font-family: ui-monospace, monospace; font-size: 12px; border-radius: 2px; }
  pre code { background: transparent; padding: 0; }
  blockquote { border-left: 3px solid #2563eb; margin: 10px 0; padding: 6px 12px; background: #f8fafc; color: #334155; }
  table { border-collapse: collapse; width: 100%; margin: 10px 0; font-size: 12px; }
  th, td { border: 1px solid #cbd5e1; padding: 6px 8px; text-align: left; }
  th { background: #f1f5f9; font-weight: 600; }
  ul, ol { padding-left: 20px; margin: 6px 0; }
  .md-blocked-asset, .md-blocked-link { display: inline-block; background: #fef2f2; color: #b91c1c; border: 1px solid #fecaca; padding: 1px 5px; font-size: 12px; }
  .md-ext-img, .md-local-img { display: inline-block; background: #f8fafc; color: #475569; border: 1px solid #cbd5e1; padding: 2px 6px; font-size: 12px; }
</style>
</head>
<body>${bodyHtml}</body>
</html>`;
}

const NODE_STATUS_STYLE: Record<string, { label: string; rowCls: string; borderCls: string; badgeCls: string }> = {
  added: {
    label: '新增',
    rowCls: 'bg-success-soft/50 text-ink-900',
    borderCls: 'border-l-success',
    badgeCls: 'wb-badge wb-badge-success',
  },
  removed: {
    label: '删除',
    rowCls: 'bg-danger-soft/55 text-ink-900',
    borderCls: 'border-l-danger',
    badgeCls: 'wb-badge wb-badge-danger',
  },
  modified: {
    label: '内容变更',
    rowCls: 'bg-brand-50/55 text-ink-900',
    borderCls: 'border-l-brand-600',
    badgeCls: 'wb-badge wb-badge-brand',
  },
  moved: {
    label: '移动',
    rowCls: 'bg-surface-1 text-ink-800',
    borderCls: 'border-l-ink-400',
    badgeCls: 'wb-badge',
  },
  source_only_changed: {
    label: '仅源码格式',
    rowCls: 'bg-surface-1/80 text-ink-800',
    borderCls: 'border-l-warning',
    badgeCls: 'wb-badge wb-badge-warning',
  },
  equal: {
    label: '一致',
    rowCls: 'bg-surface-0 text-ink-700',
    borderCls: 'border-l-transparent',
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
  const [structuralStyle, setStructuralStyle] = useState<StructuralStyle>('stream');
  const [showToc, setShowToc] = useState(true);
  const [activeSection, setActiveSection] = useState<string | null>(null);
  const [onlyDiffNodes, setOnlyDiffNodes] = useState(false);
  const [hideFormatOnly, setHideFormatOnly] = useState(false);
  const [nodeSearch, setNodeSearch] = useState('');
  const [copiedDigest, setCopiedDigest] = useState(false);
  const contentRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    setActiveSection(null);
  }, [result.taskId]);

  const sectionOutline = useMemo(
    () => buildMarkdownSectionOutline(payload?.structuralNodes || []),
    [payload?.structuralNodes]
  );

  const visibleNodes = useMemo(() => {
    const nodes = payload?.structuralNodes || [];
    const q = nodeSearch.trim().toLowerCase();
    return nodes.filter((n) => {
      if (onlyDiffNodes && n.status === 'equal') return false;
      if (hideFormatOnly && n.status === 'source_only_changed') return false;
      if (activeSection && (n.sectionPath?.trim() || '文档根目录') !== activeSection) return false;
      if (!q) return true;
      return (
        n.sectionPath.toLowerCase().includes(q) ||
        n.nodeType.toLowerCase().includes(q) ||
        n.baselineText.toLowerCase().includes(q) ||
        n.targetText.toLowerCase().includes(q)
      );
    });
  }, [payload?.structuralNodes, onlyDiffNodes, hideFormatOnly, activeSection, nodeSearch]);

  useEffect(() => {
    if (highlightLine == null || tab !== 'structural') return;
    const raf = window.requestAnimationFrame(() => {
      const el = contentRef.current?.querySelector<HTMLElement>('[data-focused-node="true"]');
      el?.scrollIntoView({ block: 'center', behavior: 'smooth' });
    });
    return () => window.cancelAnimationFrame(raf);
  }, [highlightLine, tab, structuralStyle, visibleNodes]);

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

  const baselineName = String(result.baselineArtifact?.name || 'baseline.md');
  const targetName = String(result.targetArtifact?.name || 'target.md');
  const formatOnlyCount = payload.structuralNodes.filter((n) => n.status === 'source_only_changed').length;

  const handleCopyDigest = async () => {
    const digest = buildMarkdownChangeDigest(payload.structuralNodes, baselineName, targetName);
    try {
      await navigator.clipboard.writeText(digest);
      setCopiedDigest(true);
      window.setTimeout(() => setCopiedDigest(false), 1800);
    } catch {
      // Clipboard denied
    }
  };

  const tabOptions: GlassRadioOption<MarkdownTab>[] = [
    {
      value: 'structural',
      label: (
        <span className="inline-flex items-center gap-1.5">
          <ListTree className="w-3.5 h-3.5" />
          文档块比对 ({payload.structuralNodes.length})
        </span>
      ),
    },
    {
      value: 'rendered',
      label: (
        <span className="inline-flex items-center gap-1.5">
          <Eye className="w-3.5 h-3.5" />
          安全渲染双栏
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

        <div className="flex items-center gap-2.5 flex-wrap text-[12px] text-ink-600">
          <span className="wb-mono wb-num">
            源码:{' '}
            <strong className={payload.sourceIdentical ? 'text-success' : 'text-danger'}>
              {payload.sourceIdentical ? '一致' : '有差异'}
            </strong>
            {' · '}渲染语义:{' '}
            <strong className={payload.renderedIdentical ? 'text-success' : 'text-danger'}>
              {payload.renderedIdentical ? '一致' : '有差异'}
            </strong>
          </span>
          <span className="wb-badge wb-badge-success inline-flex items-center gap-1">
            <ShieldCheck className="w-3.5 h-3.5" />
            沙箱防 XSS
          </span>
          <button
            type="button"
            onClick={() => void handleCopyDigest()}
            className="wb-btn-secondary h-7 px-2 text-[11.5px] inline-flex items-center gap-1"
            title="复制 Markdown 变更摘要用于 PR 评论或审阅记录"
          >
            {copiedDigest ? (
              <>
                <Check className="w-3.5 h-3.5 text-success" />
                <span>已复制摘要</span>
              </>
            ) : (
              <>
                <Copy className="w-3.5 h-3.5" />
                <span>复制变更摘要</span>
              </>
            )}
          </button>
        </div>
      </div>

      {tab === 'structural' && (
        <div className="px-3.5 py-2 border-b border-border-subtle bg-surface-0 flex items-center justify-between flex-wrap gap-2.5 text-[12px] text-ink-600">
          <div className="flex items-center gap-2.5 flex-wrap">
            {sectionOutline.length > 0 && (
              <button
                type="button"
                onClick={() => setShowToc((v) => !v)}
                className={`wb-btn-secondary h-7 px-2 text-[11.5px] inline-flex items-center gap-1 ${
                  showToc ? 'is-active' : ''
                }`}
              >
                <BookOpen className="w-3.5 h-3.5" />
                <span>章节大纲 ({sectionOutline.length})</span>
              </button>
            )}
            <div className="inline-flex items-center border border-border-subtle bg-surface-1 rounded-[3px] overflow-hidden">
              <button
                type="button"
                onClick={() => setStructuralStyle('stream')}
                className={`px-2 py-1 text-[11.5px] inline-flex items-center gap-1 transition-colors ${
                  structuralStyle === 'stream'
                    ? 'bg-brand-600 text-white font-medium'
                    : 'text-ink-600 hover:bg-surface-2'
                }`}
              >
                <LayoutList className="w-3 h-3" />
                <span>文档流</span>
              </button>
              <button
                type="button"
                onClick={() => setStructuralStyle('table')}
                className={`px-2 py-1 text-[11.5px] inline-flex items-center gap-1 transition-colors ${
                  structuralStyle === 'table'
                    ? 'bg-brand-600 text-white font-medium'
                    : 'text-ink-600 hover:bg-surface-2'
                }`}
              >
                <Table2 className="w-3 h-3" />
                <span>结构表</span>
              </button>
            </div>
            <span className="wb-mono wb-num text-[11.5px] hidden lg:inline">
              标题: {baseHeadingsCount}/{targHeadingsCount} · 已拦截脚本 {blockedXssCount} 处
            </span>
          </div>

          <div className="flex items-center gap-2.5 flex-wrap">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-ink-400 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                type="text"
                value={nodeSearch}
                onChange={(e) => setNodeSearch(e.target.value)}
                placeholder="筛选章节或块内容..."
                className="wb-input h-7 pl-8 pr-2.5 text-[12px] w-44"
              />
            </div>

            {formatOnlyCount > 0 && (
              <button
                type="button"
                role="switch"
                aria-checked={hideFormatOnly}
                onClick={() => setHideFormatOnly((v) => !v)}
                className={`wb-switch ${hideFormatOnly ? 'is-on' : ''}`}
                title="隐藏仅 Markdown 语法符号不同但渲染结果一致的块"
              >
                <span className="wb-switch-knob" aria-hidden="true" />
                <span>隐藏仅格式 ({formatOnlyCount})</span>
              </button>
            )}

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
      <div className="flex-1 min-h-0 flex">
        {/* Document Section TOC Sidebar in Structural Mode */}
        {tab === 'structural' && showToc && sectionOutline.length > 0 && (
          <aside className="w-56 shrink-0 border-r border-border-subtle bg-surface-1/75 flex flex-col">
            <div className="px-3 py-2 border-b border-border-subtle flex items-center justify-between text-[12px] font-semibold text-ink-800">
              <span>文档章节大纲</span>
              {activeSection && (
                <button
                  type="button"
                  onClick={() => setActiveSection(null)}
                  className="text-[11.5px] font-normal text-brand-700 hover:underline"
                >
                  全部章节
                </button>
              )}
            </div>
            <div className="flex-1 overflow-y-auto divide-y divide-border-subtle/60">
              {sectionOutline.map((sec) => {
                const isSelected = activeSection === sec.sectionPath;
                const dotCls =
                  sec.status === 'added'
                    ? 'bg-success'
                    : sec.status === 'removed'
                      ? 'bg-danger'
                      : sec.status === 'modified'
                        ? 'bg-brand-600'
                        : sec.status === 'source_only_changed'
                          ? 'bg-warning'
                          : 'bg-ink-300';
                return (
                  <button
                    key={sec.sectionPath}
                    type="button"
                    onClick={() =>
                      setActiveSection((prev) => (prev === sec.sectionPath ? null : sec.sectionPath))
                    }
                    className={`w-full text-left px-3 py-2 transition-colors border-l-2 ${
                      isSelected
                        ? 'bg-brand-50/90 border-l-brand-600'
                        : 'border-l-transparent hover:bg-surface-2/70'
                    }`}
                  >
                    <div className="flex items-center gap-2 text-[12px]">
                      <span className={`w-2 h-2 rounded-full shrink-0 ${dotCls}`} />
                      <span className="font-medium text-ink-900 truncate flex-1">
                        {sec.sectionPath}
                      </span>
                    </div>
                    <div className="mt-0.5 pl-4 flex items-center justify-between text-[11px] wb-mono wb-num text-ink-500">
                      <span>{sec.totalBlocks} 块</span>
                      {sec.changedBlocks > 0 ? (
                        <span className="text-brand-700 font-medium">{sec.changedBlocks} 处变更</span>
                      ) : sec.formatOnlyBlocks > 0 ? (
                        <span className="text-warning">{sec.formatOnlyBlocks} 格式</span>
                      ) : (
                        <span>一致</span>
                      )}
                    </div>
                  </button>
                );
              })}
            </div>
          </aside>
        )}

        <div ref={contentRef} className="flex-1 min-w-0 overflow-auto">
          {tab === 'source' ? (
            <AlignedLinesView
              rows={payload.sourceAlignedRows}
              baselineLabel={`基准 Markdown · ${baselineName}`}
              targetLabel={`目标 Markdown · ${targetName}`}
              highlightLine={highlightLine}
              onSelectLine={onSelectLine}
            />
          ) : tab === 'rendered' ? (
            <div className="grid grid-cols-1 xl:grid-cols-2 h-full divide-y xl:divide-y-0 xl:divide-x divide-border-subtle">
              <div className="flex flex-col h-full min-h-[420px]">
                <div className="px-3 py-1.5 bg-surface-1 border-b border-border-subtle text-[12px] font-medium text-ink-800 truncate">
                  基准安全渲染 · {baselineName}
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
                  目标安全渲染 · {targetName}
                </div>
                <iframe
                  title="目标 Markdown 安全渲染"
                  sandbox=""
                  srcDoc={targetDoc}
                  className="flex-1 w-full border-0 bg-surface-0"
                />
              </div>
            </div>
          ) : structuralStyle === 'stream' ? (
            /* Editorial Document Diff Stream */
            <div className="p-4 space-y-2.5 max-w-5xl mx-auto">
              {visibleNodes.length === 0 ? (
                <div className="p-8 text-center text-[12.5px] text-ink-500 border border-border-subtle bg-surface-1/50">
                  当前筛选条件下无匹配的 Markdown 文档块
                </div>
              ) : (
                visibleNodes.map((node, idx) => {
                  const st = NODE_STATUS_STYLE[node.status] || NODE_STATUS_STYLE.equal;
                  const isHl =
                    highlightLine != null &&
                    (node.baselineLine === highlightLine || node.targetLine === highlightLine);
                  const clickLine = node.baselineLine ?? node.targetLine;
                  const isHeading = node.nodeType.toLowerCase().includes('heading');
                  return (
                    <article
                      key={idx}
                      data-focused-node={isHl ? 'true' : undefined}
                      onClick={() => {
                        if (onSelectLine && clickLine != null && node.status !== 'equal') {
                          onSelectLine(clickLine);
                        }
                      }}
                      className={`border border-border-subtle border-l-[3px] ${st.borderCls} ${st.rowCls} ${
                        onSelectLine && clickLine != null && node.status !== 'equal'
                          ? 'cursor-pointer hover:brightness-[0.985]'
                          : ''
                      } ${isHl ? 'ring-2 ring-brand-600' : ''}`}
                    >
                      <div className="px-3 py-1.5 border-b border-border-subtle/70 bg-surface-0/65 flex items-center justify-between gap-2 text-[11.5px]">
                        <div className="flex items-center gap-2 min-w-0">
                          <span className={st.badgeCls}>{st.label}</span>
                          <span className="wb-mono uppercase text-ink-600 px-1.5 py-0.5 bg-surface-1 border border-border-subtle rounded-[2px]">
                            {node.nodeType}
                          </span>
                          <span className="text-ink-700 font-medium truncate">{node.sectionPath}</span>
                        </div>
                        <span className="wb-mono wb-num text-ink-500 shrink-0">
                          L{node.baselineLine ?? '-'} → L{node.targetLine ?? '-'}
                        </span>
                      </div>

                      {node.status === 'equal' ? (
                        <div
                          className={`px-3.5 py-2.5 whitespace-pre-wrap break-words text-ink-800 ${
                            isHeading ? 'text-[14px] font-semibold' : 'text-[13px] leading-relaxed'
                          }`}
                        >
                          {node.targetText || node.baselineText || '—'}
                        </div>
                      ) : (
                        <div className="grid grid-cols-1 md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-border-subtle/70">
                          <div className="px-3.5 py-2.5 space-y-1">
                            <div className="text-[11px] wb-mono text-ink-500">基准版本</div>
                            <div
                              className={`whitespace-pre-wrap break-words ${
                                node.status === 'removed' ? 'text-danger line-through' : 'text-ink-800'
                              } ${isHeading ? 'text-[14px] font-semibold' : 'text-[13px] leading-relaxed'}`}
                            >
                              {node.baselineText || '—'}
                            </div>
                          </div>
                          <div className="px-3.5 py-2.5 space-y-1">
                            <div className="text-[11px] wb-mono text-ink-500">目标版本</div>
                            <div
                              className={`whitespace-pre-wrap break-words ${
                                node.status === 'added' ? 'text-success font-medium' : 'text-ink-900'
                              } ${isHeading ? 'text-[14px] font-semibold' : 'text-[13px] leading-relaxed'}`}
                            >
                              {node.targetText || '—'}
                            </div>
                          </div>
                        </div>
                      )}
                    </article>
                  );
                })
              )}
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
    </div>
  );
};
